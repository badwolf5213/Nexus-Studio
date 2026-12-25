# SPDX-License-Identifier: GPL-2.0-or-later
"""LOD models, the physics shape and the land impact of an object that goes to a virtual world.

A viewer takes one file for each: ``Chair.dae`` with ``_LOD2`` (Medium), ``_LOD1`` (Low), ``_LOD0``
(Lowest) and ``_PHYS`` behind the name. The project only keeps the settings; the models are made
from the object as it is at that moment, so they never lag behind it.

Land impact follows the published viewer source (LLMeshCostData in llmeshrepository.cpp) and the
upload code of OpenSim (MeshCost.cs). It is an estimate: the grid has the last word.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
import math
import struct
import zlib

import numpy as np

from .simplify import Simplifier, SimplifyError, triangles_of
from .smoothing import FaceLayout, face_normals, mesh_corner_normals

LEVELS = ("medium", "low", "lowest")
NAMES = {"high": "High", "medium": "Medium", "low": "Low", "lowest": "Lowest", "physics": "Physics"}
SUFFIXES = {"medium": "_LOD2", "low": "_LOD1", "lowest": "_LOD0", "physics": "_PHYS"}
SHAPES = {"hull": "Wrap", "box": "Box", "pieces": "Wrap Each Piece", "surface": "Follow the Model"}
DEFAULTS = {"medium": 50.0, "low": 25.0, "lowest": 10.0, "physics": "hull"}
# How far the form may change, and which loose pieces may go, as shares of the size of the model.
_BEND = {"medium": 0.01, "low": 0.03, "lowest": 0.06}
_SMALL = {"medium": 0.02, "low": 0.05, "lowest": 0.12}
_HULL_POINTS, _PIECES, _SURFACE = 32, 40, 1000


def problem(settings) -> str | None:
    """What is wrong with stored settings, or ``None``."""
    if not isinstance(settings, dict) or set(settings) != set(DEFAULTS):
        return "The LOD settings are incomplete"
    for level in LEVELS:
        value = settings[level]
        if type(value) not in (int, float) or not math.isfinite(value) or not 0.1 <= value <= 100.0:
            return f"{NAMES[level]} must be from 0.1 to 100 percent"
    return None if settings["physics"] in SHAPES else "Unknown physics shape"


def refusal(obj) -> str | None:
    """Why an object cannot get LOD models, or ``None``."""
    from .line_models import is_flat
    if obj.group is not None or is_flat(obj):
        return f"{obj.name} has no surface"
    if obj.skin_binding is None:
        return f"{obj.name}: finish its bone weights first" if obj.unresolved_skin is not None else None
    if obj.skin_binding.controller_bind_globals is not None:
        return f"{obj.name} keeps the skeleton of the file it came from. Let the Viewer make its LOD models"
    if obj.modifiers:
        return f"{obj.name} is attached to a skeleton and has modifiers. Collapse them first"
    return None


def set_upload(scene, object_ids, settings) -> None:
    from .scene import SceneError
    if not isinstance(object_ids, (list, tuple)) or not object_ids:
        raise SceneError("Select a model first")
    for object_id in object_ids:
        obj = scene._object(object_id)
        wrong = None if settings is None else refusal(obj) or problem(settings)
        if wrong:
            raise SceneError(wrong)
        obj.upload = None if settings is None else dict(settings)


@dataclass
class Made:
    """Everything that goes to the grid for one object, in the space of the object."""
    meshes: dict  # high, medium, low, lowest and physics
    origins: dict = field(default_factory=dict)  # for each LOD vertex, the vertex of the full model
    size: tuple = (0.0, 0.0, 0.0)  # in the world
    bytes: dict = field(default_factory=dict)
    hull_points: int = 8

    def triangles(self, level: str) -> int:
        mesh = self.meshes[level]
        return sum(map(len, mesh.faces)) - 2 * len(mesh.faces)


def full_model(obj):
    """What an export writes: the finished model, at the rest pose of a rigged one."""
    if obj.skin_binding is not None:
        return replace(obj.mesh, vertices=list(obj.skin_binding.rest_vertices))
    return obj.shown_mesh()


def _box(low, high):
    from .scene import MeshData
    (a, b, c), (d, e, f) = low.tolist(), high.tolist()
    return MeshData([(a, b, c), (d, b, c), (d, e, c), (a, e, c), (a, b, f), (d, b, f), (d, e, f), (a, e, f)],
                    [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)])


def bounding_box(points):
    low, high = points.min(axis=0), points.max(axis=0)
    thin = np.maximum(0.01 - (high - low), 0.0) / 2.0  # physics needs some thickness
    return _box(low - thin, high + thin)


def _wrapped(points):
    import manifold3d
    from .scene import MeshData
    solid = manifold3d.Manifold.hull_points(np.asarray(points, dtype=np.float64))
    if solid.is_empty() or solid.volume() <= 1e-10 * float(np.ptp(points, axis=0).max()) ** 3:
        return None
    made = solid.to_mesh64()
    return MeshData([tuple(point) for point in np.asarray(made.vert_properties)[:, :3].tolist()],
                    [tuple(face) for face in np.asarray(made.tri_verts).astype(int).tolist()])


def wrapped(points, most: int = _HULL_POINTS):
    """The tightest shape without dents around some points, as if it was gift-wrapped."""
    middle = points.mean(axis=0)
    _one, stretch, ways = np.linalg.svd(points - middle, full_matrices=False)
    if len(stretch) == 3 and stretch[2] <= 1e-4 * stretch[0]:  # flat: physics needs some thickness
        points = np.concatenate((points - 0.005 * ways[2], points + 0.005 * ways[2]))
    hull = _wrapped(points)
    if hull is not None and len(hull.vertices) > most:
        simple = Simplifier(hull)
        simple.reduce(2 * most - 4)
        hull = _wrapped(np.array(simple.result()[0].vertices)) or hull
    return hull or bounding_box(points)


def _joined(meshes):
    from .scene import MeshData
    vertices, faces = [], []
    for mesh in meshes:
        faces += [tuple(index + len(vertices) for index in face) for face in mesh.faces]
        vertices += mesh.vertices
    return MeshData(vertices, faces)


def physics_shape(kind: str, mesh, points, cancelled=None):
    """The shape avatars bump into, around ``points``: the vertices of the model in the world."""
    from .scene import MeshData
    used = points[np.unique(np.concatenate([np.asarray(face) for face in mesh.faces]))]
    if kind == "box":
        return bounding_box(used)
    if kind == "hull":
        return wrapped(used)
    simple = Simplifier(mesh, points, cancelled)
    if kind == "surface":
        simple.reduce(min(_SURFACE, max(12, simple.count // 4)), _SMALL["low"], _BEND["low"])
        found, origins = simple.result()
        return MeshData([tuple(point) for point in points[origins].tolist()], found.faces)
    piece = simple.piece[simple.tri[:, 0]]
    held = set(simple.piece[simple.fixed].tolist())
    whole = np.linalg.norm(np.ptp(used, axis=0))
    parts = []
    for name in np.unique(piece).tolist():
        corners = points[simple.first[np.unique(simple.tri[piece == name])]]
        parts.append((name in held, float(np.linalg.norm(np.ptp(corners, axis=0))), corners))
    parts.sort(key=lambda part: part[:2], reverse=True)
    return _joined([wrapped(corners, 16) for index, (outer, size, corners) in enumerate(parts)
                    if outer or index < _PIECES and size > 0.03 * whole])


def make(scene, object_id: str, settings=None, progress=None, cancelled=None) -> Made:
    """Make the LOD models and the physics shape, and measure what they cost."""
    from .viewport_render import object_world_matrix
    obj = scene.objects[object_id]
    wrong = refusal(obj)
    if wrong:
        raise SimplifyError(wrong)
    settings = {**DEFAULTS, **(settings or obj.upload or {})}
    tell = progress or (lambda _share, _text: None)
    mesh = full_model(obj)
    world = np.array(object_world_matrix(scene, object_id), dtype=float)
    points = np.array(mesh.vertices, dtype=float).reshape(-1, 3) @ world[:3, :3].T + world[:3, 3]
    simple = Simplifier(mesh, points, cancelled)
    made = Made({"high": mesh}, {}, tuple(np.ptp(points, axis=0).tolist()))
    full, share = simple.count, 100.0
    for index, level in enumerate(LEVELS):
        tell(0.1 + 0.2 * index, f"Making the {NAMES[level]} model")
        share = min(share, settings[level])
        if share < 100.0:
            simple.reduce(round(full * share / 100.0), _SMALL[level], _BEND[level])
        made.meshes[level], made.origins[level] = simple.result()
    tell(0.7, "Making the physics shape")
    shape = physics_shape(settings["physics"], mesh, points, cancelled)
    back = np.linalg.inv(world)
    local = np.array(shape.vertices) @ back[:3, :3].T + back[:3, 3]
    # Wraps and boxes are made in the world; the others already face the way the model does.
    turned = np.linalg.det(world[:3, :3]) < 0.0 and settings["physics"] != "surface"
    shape.vertices = [tuple(point) for point in local.tolist()]
    shape.faces = [tuple(reversed(face)) if turned else face for face in shape.faces]
    made.meshes["physics"] = shape
    # A viewer sends one wrap around the physics shape along, and that is what counts at first.
    made.hull_points = len(wrapped(np.array(shape.vertices), 256).vertices)
    weights = obj.skin_binding.weights if obj.skin_binding is not None else None
    for index, level in enumerate(("high", *LEVELS)):
        tell(0.75 + 0.06 * index, "Working out the land impact")
        origins = made.origins.get(level)
        rows = weights if weights is None or origins is None else [weights[item] for item in origins]
        made.bytes[level] = packed_size(made.meshes[level], world, rows)
    return made


# -- land impact -------------------------------------------------------------

def _binary(value) -> bytes:
    """The compact form in which mesh assets are stored (binary LLSD)."""
    if isinstance(value, dict):
        return b"{" + struct.pack(">i", len(value)) + b"".join(
            b"k" + struct.pack(">i", len(key)) + key.encode("ascii") + _binary(item)
            for key, item in sorted(value.items())) + b"}"
    if isinstance(value, list):
        return b"[" + struct.pack(">i", len(value)) + b"".join(map(_binary, value)) + b"]"
    if isinstance(value, bytes):
        return b"b" + struct.pack(">i", len(value)) + value
    return b"r" + struct.pack(">d", value)


def _steps(values, low, high):
    room = np.where(high > low, high - low, 1.0)
    return ((values - low) / room * 65535.0).astype("<u2")


def packed_size(mesh, world, weights=None) -> int:
    """How many bytes one version of a model takes in a mesh asset."""
    points = np.array(mesh.vertices, dtype=float).reshape(-1, 3) @ world[:3, :3].T + world[:3, 3]
    triangles, owner, corners = triangles_of(mesh, points)
    if mesh.face_smoothing:
        shading = mesh_corner_normals(mesh, points)
    else:
        layout = FaceLayout(mesh.faces)
        shading = np.repeat(face_normals(points, layout), layout.counts, axis=0)
    uv_faces = mesh.uv_maps.get(mesh.active_uv_map or "")
    uvs = None if uv_faces is None else np.array([spot for face in uv_faces for spot in face], dtype=float).reshape(-1, 2)
    low, high = points.min(axis=0), points.max(axis=0)
    places = _steps(points, low, high)
    turns = ((np.clip(shading, -1.0, 1.0) + 1.0) * 0.5 * 65535.0).astype("<u2")
    names = mesh.face_material_ids or [None] * len(mesh.faces)
    slots = {name: slot for slot, name in enumerate(dict.fromkeys(names))}
    slot = np.array([slots[name] for name in names])[owner]
    sections = []
    for number in range(len(slots)):
        mine = slot == number
        if not mine.any():
            continue
        spots, where = triangles[mine].reshape(-1), corners[mine].reshape(-1)
        parts = [places[spots], turns[where]]
        section = {"PositionDomain": {"Min": low.tolist(), "Max": high.tolist()}, "NormalizedScale": (high - low).tolist()}
        if uvs is not None:
            start, end = uvs[where].min(axis=0), uvs[where].max(axis=0)
            parts.append(_steps(uvs[where], start, end))
            section["TexCoord0Domain"] = {"Min": start.tolist(), "Max": end.tolist()}
        joints = spots[:, None] if weights is not None else np.zeros((len(spots), 0), dtype=np.intp)
        rows, first, index = np.unique(np.column_stack((*parts, joints)).astype(np.int64), axis=0,
                                       return_index=True, return_inverse=True)
        # Number the corners in the order they are used, as viewers do; that packs better.
        order = np.argsort(first)
        place = np.empty(len(order), dtype=np.intp)
        place[order] = np.arange(len(order))
        rows, index = rows[order], place[index.reshape(-1)]
        section["Position"] = rows[:, :3].astype("<u2").tobytes()
        section["Normal"] = rows[:, 3:6].astype("<u2").tobytes()
        if uvs is not None:
            section["TexCoord0"] = rows[:, 6:8].astype("<u2").tobytes()
        section["TriangleList"] = index.astype("<u2").tobytes()
        if weights is not None:
            section["Weights"] = _packed_weights(weights, spots[first[order]].tolist())
        sections.append(section)
    return len(zlib.compress(_binary(sections), 9))


def _packed_weights(weights, spots) -> bytes:
    bones = {name: number for number, name in enumerate(dict.fromkeys(name for row in weights for name in row))}
    data = bytearray()
    for spot in spots:
        row = sorted(weights[spot].items(), key=lambda item: -item[1])[:4]
        for name, value in row:
            data += struct.pack("<BH", bones[name] & 255, int(max(0.0, min(1.0, value)) * 65535))
        if len(row) < 4:
            data.append(255)
    return bytes(data)


def download_weight(sizes, radius: float) -> float:
    """What a viewer has to download, weighted by how often each version is seen."""
    lowest, low, medium, high = (max(sizes[level] - 384.0, 16.0) / 16.0 for level in ("lowest", "low", "medium", "high"))
    most = 102_944.0  # a circle around a whole region
    areas = [min(math.pi * min(radius / share, 512.0) ** 2, most) for share in (0.24, 0.06, 0.03)]
    rings = [areas[0], areas[1] - areas[0], areas[2] - areas[1], most - areas[2]]
    rings = [min(max(ring, 1.0), most) for ring in rings]
    seen = sum(ring * count for ring, count in zip(rings, (high, medium, low, lowest))) / sum(rings)
    return seen / 250_000.0 * 15_000.0


def land_impact(made) -> dict:
    """For one or more objects linked together: the three weights, and the land impact on both kinds of grid."""
    made = list(made)
    download = sum(download_weight(item.bytes, 0.5 * math.hypot(*item.size)) for item in made)
    physics = sum(0.04 * (item.hull_points + 1) for item in made)  # a fresh upload uses one convex hull
    server = 0.5 * len(made)
    weighted = max(1, math.floor(max(download, physics, server) + 0.5)) if made else 0
    return {"download": download, "physics": physics, "server": server, "weighted": weighted, "opensim": len(made)}


def remarks(made: Made) -> list[str]:
    """What a grid may trip over."""
    found, high = [], made.meshes["high"]
    slots = len(set(high.face_material_ids)) or 1
    if slots > 8:
        found.append(f"It has {slots} materials. One object can hold 8, so the Viewer will split it.")
    longest, shortest = max(made.size), min(made.size)
    if longest > 256.0:
        found.append("It is longer than 256 m. Most grids refuse that.")
    elif longest > 64.0:
        found.append("It is longer than 64 m. That is fine on most OpenSim grids, but too large for Second Life.")
    if longest < 0.01 or shortest < 0.0001 and longest < 0.05:
        found.append("It is tiny. Check its size before you upload it.")
    return found


# -- files -------------------------------------------------------------------

def companions(path):
    """The files that go with an exported model: {level: path}."""
    return {level: path.with_name(f"{path.stem}{suffix}{path.suffix}") for level, suffix in SUFFIXES.items()}


def version_scene(scene, made: dict, level: str):
    """A copy of a scene in which every object of ``made`` is replaced by one of its versions."""
    from .scene import Scene
    shown = Scene.from_dict(scene.to_dict())
    for object_id, versions in made.items():
        obj, mesh = shown.objects[object_id], versions.meshes[level]
        binding = obj.skin_binding
        obj.mesh, obj.modifiers, obj.spline, obj.shape, obj.below, obj.ao_map, obj.uvw_map = (
            mesh, [], None, None, None, None, None)
        obj.cloth_settings = obj.unresolved_skin = obj.collada_skin_controller = obj.source_metadata = None
        if level == "physics":
            obj.skin_binding = obj.material_id = None
            for rig in shown.skeletons.values():
                rig.mesh_object_ids = [item for item in rig.mesh_object_ids if item != object_id]
                rig.mesh_object_id = None if rig.mesh_object_id == object_id else rig.mesh_object_id
        elif binding is not None:
            obj.skin_binding = replace(binding, rest_vertices=list(mesh.vertices), source_weights=None,
                                       weights=[dict(binding.weights[index]) for index in versions.origins[level]])
    return shown


def export_versions(path, scene, object_ids, *, target_profile="sl_classic", cancel_event=None, progress=None) -> list:
    """Write the LOD and physics files next to ``path``. Pictures stay with the full model."""
    from .collada_export import export_collada
    from .groups import surfaces_of
    from .uv_unwrap import Cancelled
    stopped = cancel_event.is_set if cancel_event is not None else (lambda: False)
    items = surfaces_of(scene, object_ids)
    made, written = {}, []
    for index, item in enumerate(items):
        if progress is not None:
            progress(index, len(items), "Making LOD models")
        made[item] = make(scene, item, cancelled=stopped)
    order = {}
    for item in items:
        obj, high = scene.objects[item], made[item].meshes["high"]
        order[item] = list(dict.fromkeys(name or obj.material_id for name in high.face_material_ids or [None]))
    for level, target in companions(path).items():
        if stopped():
            raise Cancelled
        shown = version_scene(scene, made, level)
        joints = {}
        for item in items if level != "physics" else ():
            binding = scene.objects[item].skin_binding
            if binding is not None:  # every version must list the same bones
                used = {bone for row in binding.weights for bone, weight in row.items() if weight > 0.0}
                joints[item] = [bone.name for bone in scene.skeletons[binding.skeleton_id].bones if bone.id in used]
        for material in shown.materials.values():
            material.texture_maps = {}
        written.append(export_collada(target, shown, tuple(items), target_profile=target_profile,
                                      cancel_event=cancel_event, joint_names=joints,
                                      material_order=order if level != "physics" else None))
    return written
