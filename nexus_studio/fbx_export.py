# SPDX-License-Identifier: GPL-2.0-or-later
"""Write FBX files for 3ds Max, Maya, Blender, Unity and Unreal.

Models keep their name, place, size, pivot, links and groups, their polygons with smoothing groups
and all UV maps, and their materials with pictures. Skeletons go along with the skin weights and the
animations made for them. Sizes are written in centimeters, the unit FBX itself counts in.
"""

from __future__ import annotations

from collections import defaultdict
import hashlib
import math
import os
from pathlib import Path
import tempfile

import numpy as np

from . import __version__, fbx_file
from .collada_export import ColladaExportError, _texture_extension
from .fbx_file import FbxError, Long, Node
from .fbx_import import FRAME_RATES, MAX_FRAMES, TICKS, _pure_turns, _turned
from .groups import surfaces_of
from .main_prim import main_first
from .live_mesh import LiveMeshError, _triangulate_face
from .scene import Scene
from .smoothing import mesh_corner_normals
from .task_control import check_cancelled, report_progress
from .viewport_render import ViewportRenderError, _rotation_degrees, _world_matrices, closest_transform

UP_AXES = ("Z", "Y")
_WIRES = {"diffuse": "DiffuseColor", "normal": "NormalMap", "bump": "Bump", "specular": "SpecularColor",
          "alpha": "TransparentColor"}


def _named(name: str, kind: str) -> str:
    return name.replace("\x00", "") + "\x00\x01" + kind


def _props(node: Node, rows) -> None:
    block = node.add("Properties70")
    for row in rows:
        block.add("P", *row)


def _vector(name: str, kind: str, values) -> tuple:
    return (name, kind, "", "A", *(float(value) + 0.0 for value in values))


class _Writer:
    def __init__(self):
        self.objects, self.links = Node("Objects"), Node("Connections")
        self.counts: dict[str, int] = defaultdict(int)
        self._last = 1_000_000

    def new(self, kind: str, name: str, group: str, subtype: str) -> tuple[int, Node]:
        self._last += 1
        self.counts[kind] += 1
        return self._last, self.objects.add(kind, Long(self._last), _named(name, group), subtype)

    def link(self, child: int, parent: int, wire: str | None = None) -> None:
        if wire is None:
            self.links.add("C", "OO", Long(child), Long(parent))
        else:
            self.links.add("C", "OP", Long(child), Long(parent), wire)

    def model(self, name: str, kind: str, parent: int, position, rotation, scale, hidden=False) -> int:
        key, node = self.new("Model", name, "Model", kind)
        node.add("Version", 232)
        rows = [("InheritType", "enum", "", "", 1), ("DefaultAttributeIndex", "int", "Integer", "", 0),
                _vector("Lcl Translation", "Lcl Translation", position),
                _vector("Lcl Rotation", "Lcl Rotation", rotation), _vector("Lcl Scaling", "Lcl Scaling", scale)]
        if hidden:
            rows.append(("Visibility", "Visibility", "", "A", 0.0))
        _props(node, rows)
        node.add("Shading", True)
        node.add("Culling", "CullingOff")
        self.link(key, parent)
        return key

    def attribute(self, model: int, name: str, kind: str, flags: str, rows=()) -> None:
        key, node = self.new("NodeAttribute", name, "NodeAttribute", kind)
        if rows:
            _props(node, rows)
        node.add("TypeFlags", flags)
        self.link(key, model)


def _split(matrix, name: str):
    """Position, rotation, scale, and the matrix those three really give."""
    try:
        position, rotation, scale, _exact = closest_transform(matrix, (1.0,) * 3, name)
    except ViewportRenderError as exc:
        raise FbxError(str(exc)) from exc
    actual = _turned(rotation)[0]
    actual[:3, :3] = actual[:3, :3] * scale
    actual[:3, 3] = position
    return position, rotation, scale, actual


def _layer(geometry: Node, kind: str, number: int, name: str, mapping: str, reference: str, version: int = 101) -> Node:
    node = geometry.add(kind, number)
    node.add("Version", version)
    node.add("Name", name)
    node.add("MappingInformationType", mapping)
    node.add("ReferenceInformationType", reference)
    return node


def _triangles(mesh, name: str) -> tuple[list, list]:
    """Corner numbers of the triangles, and the polygon each one is part of."""
    starts, corners, owners = 0, [], []
    for index, face in enumerate(mesh.faces):
        try:
            parts = _triangulate_face(mesh, face, index)
        except LiveMeshError as exc:
            raise FbxError(f"{name}: {exc}") from exc
        corners += [starts + corner for part in parts for corner in part]
        owners += [index] * len(parts)
        starts += len(face)
    return corners, owners


def _geometry(writer: _Writer, name: str, mesh, points, slots, triangulate: bool) -> int:
    key, node = writer.new("Geometry", name, "Geometry", "Mesh")
    node.add("GeometryVersion", 124)
    counts = np.fromiter(map(len, mesh.faces), np.int64, len(mesh.faces))
    corners = np.array([index for face in mesh.faces for index in face], dtype=np.int32)
    groups = np.array(mesh.face_smoothing or [0] * len(mesh.faces), dtype=np.int64)
    slots = np.array(slots, dtype=np.int32)
    normals = mesh_corner_normals(mesh, points)
    picked = np.arange(len(corners))
    if triangulate:
        chosen, owners = _triangles(mesh, name)
        picked, owners = np.array(chosen, dtype=np.int64), np.array(owners, dtype=np.int64)
        counts, groups, slots = np.full(len(owners), 3), groups[owners], slots[owners]
    codes = corners[picked]
    ends = np.cumsum(counts) - 1
    codes[ends] = ~codes[ends]
    node.add("Vertices", np.asarray(points, dtype=np.float64).reshape(-1))
    node.add("PolygonVertexIndex", codes)
    layer = _layer(node, "LayerElementNormal", 0, "", "ByPolygonVertex", "Direct")
    layer.add("Normals", normals[picked].reshape(-1))
    layer = _layer(node, "LayerElementSmoothing", 0, "", "ByPolygon", "Direct", 102)
    layer.add("Smoothing", groups.astype(np.uint32).view(np.int32))
    names = sorted(mesh.uv_maps, key=lambda item: item != mesh.active_uv_map)  # the one in use comes first
    for number, title in enumerate(names):
        rows = np.array([uv for face in mesh.uv_maps[title] for uv in face], dtype=np.float64)[picked]
        values, index = np.unique(rows, axis=0, return_inverse=True)
        layer = _layer(node, "LayerElementUV", number, title, "ByPolygonVertex", "IndexToDirect")
        layer.add("UV", values.reshape(-1))
        layer.add("UVIndex", index.reshape(-1).astype(np.int32))
    single = len(set(slots.tolist())) <= 1
    layer = _layer(node, "LayerElementMaterial", 0, "", "AllSame" if single else "ByPolygon", "IndexToDirect")
    layer.add("Materials", slots[:1] if single else slots)
    for number in range(max(1, len(names))):
        block = node.add("Layer", number)
        block.add("Version", 100)
        kinds = ["LayerElementNormal", "LayerElementSmoothing", "LayerElementMaterial"] if number == 0 else []
        for kind in kinds + (["LayerElementUV"] if number < len(names) else []):
            element = block.add("LayerElement")
            element.add("Type", kind)
            element.add("TypedIndex", number)
    return key


class _Materials:
    def __init__(self, writer: _Writer, scene: Scene, assets, media_types, embed: bool):
        self.writer, self.scene, self.embed = writer, scene, embed
        self.assets, self.media_types = assets or {}, media_types or {}
        self.made: dict[str | None, int] = {}
        self.videos: dict[str, tuple[int, str]] = {}
        self.files: dict[str, bytes] = {}  # pictures to write next to the model

    def of(self, material_id: str | None) -> int:
        if material_id not in self.made:
            self.made[material_id] = self._material(self.scene.materials.get(material_id))
        return self.made[material_id]

    def _material(self, material) -> int:
        name = material.name if material is not None else "Default"
        red, green, blue, alpha = material.diffuse_color if material is not None else (0.8, 0.8, 0.8, 1.0)
        key, node = self.writer.new("Material", name, "Material", "")
        node.add("Version", 102)
        node.add("ShadingModel", "phong")
        node.add("MultiLayer", 0)
        _props(node, [
            _vector("DiffuseColor", "Color", (red, green, blue)), ("DiffuseFactor", "Number", "", "A", 1.0),
            _vector("AmbientColor", "Color", (red, green, blue)), ("AmbientFactor", "Number", "", "A", 0.0),
            _vector("SpecularColor", "Color", (0.2, 0.2, 0.2)), ("SpecularFactor", "Number", "", "A", 0.0),
            ("ShininessExponent", "Number", "", "A", 10.0), _vector("TransparentColor", "Color", (1.0, 1.0, 1.0)),
            ("TransparencyFactor", "Number", "", "A", 1.0 - alpha), ("Opacity", "double", "Number", "", float(alpha)),
        ])
        for role, asset in material.texture_maps.items() if material is not None else ():
            self._texture(key, name, role, asset)
        return key

    def _texture(self, material: int, name: str, role: str, asset: str) -> None:
        video, filename = self._video(asset, name)
        title = f"{name} {role}"
        key, node = self.writer.new("Texture", title, "Texture", "")
        node.add("Type", "TextureVideoClip")
        node.add("Version", 202)
        node.add("TextureName", _named(title, "Texture"))
        node.add("Media", _named(filename, "Video"))
        node.add("FileName", filename)
        node.add("RelativeFilename", filename)
        _props(node, [("UseMaterial", "bool", "", "", 1)])
        self.writer.link(key, material, _WIRES[role])
        self.writer.link(video, key)

    def _video(self, asset: str, name: str) -> tuple[int, str]:
        if asset not in self.videos:
            payload = self.assets.get(asset)
            if not isinstance(payload, bytes) or not payload:
                raise FbxError(f"The picture of the material {name} is missing from the project")
            try:
                extension = _texture_extension(payload, self.media_types.get(asset))
            except ColladaExportError as exc:
                raise FbxError(f"The picture of the material {name} is of a kind other programs cannot open. "
                               "Use PNG or JPG") from exc
            filename = f"NexusTexture_{hashlib.sha256(payload).hexdigest()}.{extension}"
            key, node = self.writer.new("Video", filename, "Video", "Clip")
            node.add("Type", "Clip")
            _props(node, [("Path", "KString", "XRefUrl", "", filename)])
            node.add("UseMipMap", 0)
            node.add("Filename", filename)
            node.add("RelativeFilename", filename)
            if self.embed:
                node.add("Content", payload)
            else:
                self.files[filename] = payload
            self.videos[asset] = key, filename
        return self.videos[asset]


# Skeletons and animation -----------------------------------------------------------------------

def _rest(bone) -> np.ndarray:
    if bone.rest_matrix is not None:
        return np.array(bone.rest_matrix, dtype=float)
    result = np.eye(4)
    result[:3, 3] = bone.head
    return result


class _Rig:
    """The bones of one skeleton in the file."""

    def __init__(self, writer: _Writer, skeleton, basis, placement):
        back = np.linalg.inv(basis)
        self.skeleton, self.keys, self.world, self.local = skeleton, {}, {}, {}
        self.rest = {bone.id: _rest(bone) for bone in skeleton.bones}
        waiting = list(skeleton.bones)
        self.order = []
        while waiting:
            ready = [bone for bone in waiting if bone.parent_id is None or bone.parent_id in self.keys]
            for bone in ready:
                own = basis @ placement @ self.rest[bone.id] @ back
                under = self.world.get(bone.parent_id, np.eye(4))
                position, rotation, scale, actual = _split(np.linalg.solve(under, own), bone.name)
                key = writer.model(bone.name, "LimbNode", self.keys.get(bone.parent_id, 0), position, rotation, scale)
                length = float(np.linalg.norm(np.subtract(bone.tail, bone.head)) * basis_size(basis))
                writer.attribute(key, bone.name, "LimbNode", "Skeleton",
                                 [("Size", "double", "Number", "", max(length, 0.01))])
                self.keys[bone.id], self.local[bone.id] = key, actual
                self.world[bone.id] = under @ actual
                self.order.append(bone)
            waiting = [bone for bone in waiting if bone.id not in self.keys]
        self.placement, self.basis = placement, basis


def basis_size(basis) -> float:
    return float(np.linalg.norm(basis[:3, 0]))


def _skin(writer: _Writer, rig: _Rig, name: str, geometry: int, model: int, world, binding) -> None:
    skin, node = writer.new("Deformer", name, "Deformer", "Skin")
    node.add("Version", 101)
    node.add("Link_DeformAcuracy", 50.0)
    writer.link(skin, geometry)
    held = defaultdict(lambda: ([], []))
    for index, row in enumerate(binding.weights):
        for bone_id, weight in row.items():
            if weight > 0.0:
                held[bone_id][0].append(index)
                held[bone_id][1].append(weight)
    back = np.linalg.inv(rig.basis)
    for bone in rig.order:
        if bone.id not in held:
            continue
        # Normally the bone is joined exactly where it rests. Some imported skeletons say otherwise.
        rest = np.array((binding.controller_bind_globals or {}).get(bone.id) or rig.rest[bone.id], dtype=float)
        inverse = (binding.inverse_bind_overrides or {}).get(bone.id) or bone.inverse_bind_matrix
        joined = np.linalg.inv(np.array(inverse, dtype=float)) if inverse is not None else rest
        off = np.linalg.solve(rest, joined)
        place = rig.world[bone.id]
        if np.abs(off - np.eye(4)).max() > 1e-6:
            place = place @ rig.basis @ off @ back
        cluster, node = writer.new("Deformer", bone.name, "SubDeformer", "Cluster")
        node.add("Version", 100)
        node.add("UserData", "", "")
        points, weights = held[bone.id]
        node.add("Indexes", np.array(points, dtype=np.int32))
        node.add("Weights", np.array(weights, dtype=np.float64))
        node.add("Transform", np.linalg.solve(place, world).T.reshape(-1))
        node.add("TransformLink", place.T.reshape(-1))
        writer.link(cluster, skin)
        writer.link(rig.keys[bone.id], cluster)
    key, pose = writer.new("Pose", name, "Pose", "BindPose")
    pose.add("Type", "BindPose")
    pose.add("Version", 100)
    pose.add("NbPoseNodes", 1 + len(rig.order))
    for item, matrix in ((model, world), *((rig.keys[bone.id], rig.world[bone.id]) for bone in rig.order)):
        entry = pose.add("PoseNode")
        entry.add("Node", Long(item))
        entry.add("Matrix", matrix.T.reshape(-1))


def _ticks(frames, rate: float) -> np.ndarray:
    return np.rint(np.asarray(frames, dtype=float) / rate * TICKS).astype(np.int64)


def _curve(writer: _Writer, wire: int, letter: str, times, values, most_off: float) -> None:
    if len(values) > 2 and np.ptp(values) <= most_off:  # standing still needs only the two ends
        times, values = times[[0, -1]], values[[0, -1]]
    key, node = writer.new("AnimationCurve", "", "AnimCurve", "")
    node.add("Default", float(values[0]))
    node.add("KeyVer", 4008)
    node.add("KeyTime", times)
    node.add("KeyValueFloat", values.astype(np.float32))
    node.add("KeyAttrFlags", np.array([4 | 1 << 8 | 1 << 13 | 1 << 14], dtype=np.int32))  # straight lines between keys
    node.add("KeyAttrDataFloat", np.array([0.0, 0.0, 9.419963346924634e-30, 0.0], dtype=np.float32))
    node.add("KeyAttrRefCount", np.array([len(times)], dtype=np.int32))
    writer.link(key, wire, f"d|{letter}")


def _bone_moves(curves, frames) -> np.ndarray:
    """What an animation adds to the rest place of a bone at every frame."""
    values = {path: np.zeros((len(frames), 3)) for path in ("translation", "rotation_euler")}
    quaternion = None
    for curve in curves:
        sampled = np.array([curve.sample(frame) for frame in frames])
        if curve.path == "rotation_quaternion":
            if quaternion is None:
                quaternion = np.tile((1.0, 0.0, 0.0, 0.0), (len(frames), 1))
            quaternion[:, curve.component] = sampled
        else:
            values[curve.path][:, curve.component] = sampled
    if quaternion is None:
        result = _turned(values["rotation_euler"])
    else:
        lengths = np.linalg.norm(quaternion, axis=1)
        if (lengths < 1e-9).any():
            raise FbxError("An animation holds a turn without a direction")
        w, x, y, z = (quaternion / lengths[:, None]).T
        result = np.tile(np.eye(4), (len(frames), 1, 1))
        rows = ((1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)),
                (2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)),
                (2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)))
        for row in range(3):
            for column in range(3):
                result[:, row, column] = rows[row][column]
    result[:, :3, 3] = values["translation"]
    return result


def _clip(writer: _Writer, clip, rigs: dict[str, _Rig], cancel_event) -> tuple[str, int, int] | None:
    by_bone = defaultdict(list)
    for curve in clip.curves:
        if curve.skeleton_id in rigs:
            by_bone[curve.skeleton_id, curve.bone_id].append(curve)
    if not by_bone:
        return None
    first, last = math.floor(clip.frame_start + 1e-6), math.ceil(clip.frame_end - 1e-6)
    if last - first + 1 > MAX_FRAMES:
        raise FbxError(f"The animation {clip.name} is longer than {MAX_FRAMES:,} frames")
    frames = np.arange(first, max(first, last) + 1, dtype=float)
    times = _ticks(frames, clip.frame_rate)
    start, stop = Long(times[0]), Long(times[-1])
    stack, node = writer.new("AnimationStack", clip.name, "AnimStack", "")
    _props(node, [(name, "KTime", "Time", "", value) for name, value in
                  (("LocalStart", start), ("LocalStop", stop), ("ReferenceStart", start), ("ReferenceStop", stop))])
    layer, _node = writer.new("AnimationLayer", "BaseLayer", "AnimLayer", "")
    writer.link(layer, stack)
    for (skeleton_id, bone_id), curves in by_bone.items():
        check_cancelled(cancel_event)
        rig = rigs[skeleton_id]
        if bone_id not in rig.keys:
            continue
        back = np.linalg.inv(rig.basis)
        local = rig.local[bone_id] @ (rig.basis @ _bone_moves(curves, frames) @ back)
        sizes = np.linalg.norm(rig.local[bone_id][:3, :3], axis=0)
        turned = local[:, :3, :3] / np.linalg.norm(local[:, :3, :3], axis=1)[:, None, :]
        if np.linalg.det(rig.local[bone_id][:3, :3] / sizes) < 0.0:
            turned[:, :, 0] *= -1.0  # the size below zero stays on X, see closest_transform
        angles = np.array([_rotation_degrees(turn) for turn in _pure_turns(turned)])
        for kind, short, values, most_off in (("Lcl Translation", "T", local[:, :3, 3], 1e-6),
                                              ("Lcl Rotation", "R", np.unwrap(angles, axis=0, period=360.0), 1e-6)):
            wire, node = writer.new("AnimationCurveNode", short, "AnimCurveNode", "")
            _props(node, [(f"d|{letter}", "Number", "", "A", float(values[0, axis]))
                          for axis, letter in enumerate("XYZ")])
            writer.link(wire, layer)
            writer.link(wire, rig.keys[bone_id], kind)
            for axis, letter in enumerate("XYZ"):
                _curve(writer, wire, letter, times, values[:, axis], most_off)
    return clip.name, start, stop


# The whole file ----------------------------------------------------------------------------------

def _basis(up_axis: str) -> np.ndarray:
    result = np.eye(4)
    if up_axis == "Y":
        result[:3, :3] = ((1.0, 0.0, 0.0), (0.0, 0.0, 1.0), (0.0, -1.0, 0.0))
    result[:3, :3] *= 100.0
    return result


def _groups_around(scene: Scene, ids) -> set[str]:
    """Group heads that hold two or more of these objects."""
    inside = defaultdict(set)
    for item in ids:
        branch, current, seen = item, scene.objects[item].parent_id, set()
        while current in scene.objects and current not in seen:
            seen.add(current)
            if scene.objects[current].group:
                inside[current].add(branch)
            branch, current = current, scene.objects[current].parent_id
    return {head for head, branches in inside.items() if len(branches) > 1}


def _checked(scene: Scene, ids):
    for item in ids:
        obj = scene.objects[item]
        if obj.unresolved_skin is not None and obj.skin_binding is None:
            raise FbxError(f"{obj.name} came in with bone weights that are not connected to a skeleton yet. "
                           "Use Resolve Imported Skin in the Avatar tab first, or the weights would be lost")
        if obj.collada_skin_controller is not None and obj.skin_binding is None:
            raise FbxError(f"{obj.name} came in with a skin from a DAE file that is not approved yet. "
                           "Approve it in the Avatar tab first, or the weights would be lost")


def _mesh_of(obj):
    """The mesh to write: at rest for a mesh on a skeleton, otherwise as it is shown."""
    if obj.skin_binding is None:
        return obj.shown_mesh()
    from dataclasses import replace
    mesh = replace(obj.mesh, vertices=list(obj.skin_binding.rest_vertices))
    shown = mesh.evaluated(obj.modifiers) if obj.modifiers else mesh
    if len(shown.vertices) != len(obj.skin_binding.weights):
        raise FbxError(f"{obj.name} has modifiers that change its points, so its bone weights no longer fit. "
                       "Turn those modifiers off or collapse them first")
    return shown


def export_fbx(path: str | os.PathLike[str], scene: Scene, object_ids: tuple[str, ...] | None = None, *,
               assets=None, media_types=None, embed: bool = True, triangulate: bool = False, animation: bool = True,
               up_axis: str = "Z", cancel_event=None, progress=None) -> Path:
    """Write objects to a binary FBX 2014 file and return its path.

    ``embed`` puts the pictures inside the file, otherwise they are written next to it.
    """
    if up_axis not in UP_AXES:
        raise FbxError("The up axis must be Z or Y")
    scene.validate()
    selected = tuple(scene.objects) if object_ids is None else tuple(object_ids)
    if len(set(selected)) != len(selected) or any(item not in scene.objects for item in selected):
        raise FbxError("Select the objects to export")
    ids = main_first(scene, surfaces_of(scene, selected))
    ids = [item for item in ids if scene.objects[item].shown_mesh().faces]
    if not ids:
        raise FbxError("Lines and empty groups have no surface to export")
    _checked(scene, ids)
    try:
        worlds = {key: np.array(value) for key, value in _world_matrices(scene).items()}
        writer = _Writer()
        materials = _Materials(writer, scene, assets, media_types, embed)
        rigs = _write_objects(writer, scene, ids, worlds, materials, _basis(up_axis), triangulate, cancel_event, progress)
        clips = []
        if animation and rigs:
            for clip in scene.animation_clips.values():
                report_progress(progress, len(clips), len(scene.animation_clips), "Writing animations")
                made = _clip(writer, clip, rigs, cancel_event)
                clips += [made] if made is not None else []
    except (ViewportRenderError, np.linalg.LinAlgError) as exc:
        raise FbxError(f"The objects cannot be exported: {exc}") from exc
    sections = _sections(writer, scene, clips, up_axis)
    return _save(Path(path).expanduser().resolve(), sections, materials.files, cancel_event, progress)


def _write_objects(writer, scene, ids, worlds, materials, basis, triangulate, cancel_event, progress) -> dict[str, _Rig]:
    back = np.linalg.inv(basis)
    heads = _groups_around(scene, ids)
    chosen = set(ids) | heads
    rigs: dict[str, _Rig] = {}
    keys, actual = {}, {}

    def parent_of(item):
        current = scene.objects[item].parent_id
        while current is not None and current not in chosen:
            current = scene.objects[current].parent_id
        return current

    order, placed = [], set()

    def visit(item):
        line = []
        while item is not None and item not in placed:
            line.append(item)
            item = parent_of(item)
        for entry in reversed(line):
            placed.add(entry)
            order.append(entry)

    for item in ids:
        visit(item)
    for number, item in enumerate(order):
        check_cancelled(cancel_event)
        report_progress(progress, number, len(order), "Writing models")
        obj = scene.objects[item]
        parent = parent_of(item)
        world = basis @ worlds[item] @ back
        under = actual[parent] if parent is not None else np.eye(4)
        position, rotation, scale, local = _split(np.linalg.solve(under, world), obj.name)
        if basis[2, 2] and parent == obj.parent_id:  # the same directions, so the same numbers as in Nexus
            position = tuple(value * 100.0 for value in obj.position)
            rotation, scale = obj.rotation_degrees, obj.scale
            local = _turned(rotation)[0]
            local[:3, :3] = local[:3, :3] * scale
            local[:3, 3] = position
        actual[item] = under @ local
        kind = "Null" if item in heads else "Mesh"
        key = keys[item] = writer.model(obj.name, kind, keys.get(parent, 0), position, rotation, scale, obj.hidden)
        if item in heads:
            writer.attribute(key, obj.name, "Null", "Null")
            continue
        mesh = _mesh_of(obj)
        rest = np.linalg.solve(actual[item], world)  # what a place, turn and size cannot express
        if np.abs(rest - np.eye(4)).max() < 1e-9 * max(1.0, float(np.abs(world).max())):
            rest = np.eye(4)
        change = rest @ basis
        points = np.array(mesh.vertices, dtype=float).reshape(-1, 3) @ change[:3, :3].T + change[:3, 3]
        own = mesh.face_material_ids or [None] * len(mesh.faces)
        used = [face or obj.material_id for face in own]
        names = list(dict.fromkeys(used))
        slots = [names.index(name) for name in used] if len(names) > 1 else [0] * len(used)
        geometry = _geometry(writer, obj.name, mesh, points, slots, triangulate)
        writer.link(geometry, key)
        if names != [None]:
            for name in names:
                writer.link(materials.of(name), key)
        binding = obj.skin_binding
        if binding is not None:
            joined = np.array(binding.mesh_to_skeleton_matrix or np.eye(4), dtype=float)
            if binding.skeleton_id not in rigs:
                rigs[binding.skeleton_id] = _Rig(writer, scene.skeletons[binding.skeleton_id], basis,
                                                 worlds[item] @ np.linalg.inv(joined))
            _skin(writer, rigs[binding.skeleton_id], obj.name, geometry, key, actual[item], binding)
    return rigs


def _sections(writer: _Writer, scene: Scene, clips, up_axis: str) -> list[Node]:
    active = scene.animation_clips.get(scene.active_animation_clip_id) or next(
        (clip for clip in scene.animation_clips.values() if clips and clip.name == clips[0][0]), None)
    rate = active.frame_rate if active is not None else 30.0
    mode = next((key for key, value in FRAME_RATES.items() if abs(value - rate) < 1e-3), 14)
    start = min((clip[1] for clip in clips), default=0)
    stop = max((clip[2] for clip in clips), default=TICKS)
    settings = Node("GlobalSettings")
    settings.add("Version", 1000)
    axes = (("UpAxis", 2, 1), ("FrontAxis", 1, -1)) if up_axis == "Z" else (("UpAxis", 1, 1), ("FrontAxis", 2, 1))
    rows = [(name + end, "int", "Integer", "", value) for name, axis, sign in (*axes, ("CoordAxis", 0, 1))
            for end, value in (("", axis), ("Sign", sign))]
    rows += [("OriginalUpAxis", "int", "Integer", "", 2), ("OriginalUpAxisSign", "int", "Integer", "", 1),
             ("UnitScaleFactor", "double", "Number", "", 1.0), ("OriginalUnitScaleFactor", "double", "Number", "", 1.0),
             ("AmbientColor", "ColorRGB", "Color", "", 0.0, 0.0, 0.0),
             ("DefaultCamera", "KString", "", "", "Producer Perspective"), ("TimeMode", "enum", "", "", mode),
             ("TimeSpanStart", "KTime", "Time", "", Long(start)), ("TimeSpanStop", "KTime", "Time", "", Long(stop)),
             ("CustomFrameRate", "double", "Number", "", float(rate))]
    _props(settings, rows)
    documents = Node("Documents")
    documents.add("Count", 1)
    document = documents.add("Document", Long(900_000), "Scene", "Scene")
    current = active.name if active is not None and any(clip[0] == active.name for clip in clips) else (
        clips[0][0] if clips else "")
    _props(document, [("SourceObject", "object", "", ""), ("ActiveAnimStackName", "KString", "", "", current)])
    document.add("RootNode", Long(0))
    definitions = Node("Definitions")
    definitions.add("Version", 100)
    definitions.add("Count", 1 + sum(writer.counts.values()))
    definitions.add("ObjectType", "GlobalSettings").add("Count", 1)
    for kind, count in writer.counts.items():
        definitions.add("ObjectType", kind).add("Count", count)
    takes = Node("Takes")
    takes.add("Current", current)
    for name, start, stop in clips:
        take = takes.add("Take", name)
        take.add("FileName", name + ".tak")
        take.add("LocalTime", start, stop)
        take.add("ReferenceTime", start, stop)
    return [settings, documents, Node("References"), definitions, writer.objects, writer.links, takes]


def _save(target: Path, sections, files, cancel_event, progress) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    report_progress(progress, 0, 0, "Saving the FBX file")
    waiting = []
    try:
        for name, content in (*files.items(), (target.name, None)):
            with tempfile.NamedTemporaryFile("wb", prefix=".nexus-fbx-", suffix=".tmp", dir=target.parent,
                                             delete=False) as stream:
                waiting.append((stream.name, target.parent / name))
                if content is None:
                    fbx_file.write(stream, sections, f"Nexus Studio {__version__}", cancel_event=cancel_event)
                else:
                    stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
        check_cancelled(cancel_event)
        while waiting:
            os.replace(*waiting[0])
            waiting.pop(0)
        return target
    except OSError as exc:
        raise FbxError(f"Could not write the FBX file: {exc}") from exc
    finally:
        for name, _final in waiting:
            Path(name).unlink(missing_ok=True)
