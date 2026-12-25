# SPDX-License-Identifier: GPL-2.0-or-later
"""Attach objects to each other, detach polygons, and split an object into its loose pieces."""

from __future__ import annotations

import copy
import uuid

import numpy as np

from .groups import contents_of, drop_empty, relink
from .line_models import is_flat, to_editable_poly
from .scene import MeshData, Scene, SceneError, SceneObject, _vector
from .soft_selection import world_points
from .splines import join_lines, parts_of, single

MAX_PIECES = 500


def _check(obj: SceneObject) -> None:
    if obj.skin_binding is not None or obj.unresolved_skin is not None or obj.collada_skin_controller is not None:
        raise SceneError(f"{obj.name} is attached to a skeleton. Joining or splitting it would lose its weights")
    if obj.cloth_settings is not None:
        raise SceneError(f"{obj.name} is cloth. Join or split objects before turning them into cloth")
    if is_flat(obj):
        raise SceneError(f"{obj.name} is a line. Attach and Detach work on objects with a surface")
    if obj.group:
        raise SceneError("Open the group and select an object in it first")
    if obj.light is not None:
        raise SceneError(f"{obj.name} is a light. Use Group to keep it with a model")


def attach(scene: Scene, target_id: str, object_ids) -> int:
    """Make other objects part of one object. They stay in place and keep materials, UVs and smoothing."""
    from .viewport_render import _world_matrices

    target = scene._object(target_id)
    others = [scene._object(item) for item in contents_of(scene, object_ids) if item != target_id]
    if target.spline is not None and others and all(
            other.spline is not None and (is_flat(other) or is_flat(target)) for other in others):
        join_lines(scene, target_id, [other.id for other in others])
        _take_in(scene, target_id, others)
        return len(others)
    _check(target)
    sources = [other for other in others if not is_flat(other)]
    if not sources:
        raise SceneError("A line can only be attached to another line. Use Extrude on it first"
                         if others else "Select at least one other object to attach")
    for source in sources:
        _check(source)
    if target.spline is not None:
        to_editable_poly(scene, target_id)
    matrices = _world_matrices(scene)
    inverse = np.linalg.inv(np.array(matrices[target_id]))
    parts = [(target.mesh, None, False)]
    for source in sources:
        mesh = source.shown_mesh()
        relative = inverse @ np.array(matrices[source.id])
        points = list(map(tuple, world_points(relative, mesh.vertices).tolist()))
        parts.append((mesh, (source, points), bool(np.linalg.det(relative[:3, :3]) < 0.0)))
    names = list(target.mesh.uv_maps)
    renamed = []
    for mesh, source, _flipped in parts:
        # The texture layout in use lands in the layout the target uses, whatever its name.
        own = {name: name for name in mesh.uv_maps}
        if source and names and target.mesh.active_uv_map and mesh.active_uv_map \
                and target.mesh.active_uv_map not in own:
            own[target.mesh.active_uv_map] = own.pop(mesh.active_uv_map)
        renamed.append(own)
        names += [name for name in own if name not in names]
    vertices, faces, uv_maps, materials, smoothing = [], [], {name: [] for name in names}, [], []
    for (mesh, source, flipped), own in zip(parts, renamed):
        start, way = len(vertices), -1 if flipped else 1
        vertices += source[1] if source else mesh.vertices
        faces += [tuple(index + start for index in face[::way]) for face in mesh.faces]
        for name in names:
            if name in own:
                uv_maps[name] += [list(corners)[::way] for corners in mesh.uv_maps[own[name]]]
            else:
                uv_maps[name] += [[(0.0, 0.0)] * len(face) for face in mesh.faces]
        fallback = source[0].material_id if source else target.material_id
        ids = [item or fallback for item in mesh.face_material_ids] or [fallback] * len(mesh.faces)
        materials += [None if item == target.material_id else item for item in ids]
        smoothing += mesh.face_smoothing or [0] * len(mesh.faces)
    if target.material_id is not None and any(
            not (source[0].material_id or any(mesh.face_material_ids)) for mesh, source, _ in parts[1:]):
        # Polygons without any material would silently take the target's. Spell the target's out instead.
        materials = []
        for mesh, source, _flipped in parts:
            fallback = source[0].material_id if source else target.material_id
            materials += [item or fallback for item in mesh.face_material_ids] or [fallback] * len(mesh.faces)
        target.material_id = None
    candidate = MeshData(vertices, faces, uv_maps, target.mesh.active_uv_map or next(
        (mesh.active_uv_map for mesh, _source, _flipped in parts if mesh.active_uv_map), None),
        materials if any(materials) else [],
        smoothing if any(mesh.face_smoothing for mesh, _source, _flipped in parts) else [])
    candidate.validate()
    target.mesh = candidate
    _take_in(scene, target_id, sources)
    return len(sources)


def _take_in(scene: Scene, target_id: str, sources) -> None:
    """Remove objects that became part of another one, and pass on what was linked to them."""
    target = scene.objects[target_id]
    gone = {source.id for source in sources}
    # An object linked below something that disappears moves up to the target.
    if _above(scene, target_id) & gone:
        outside = target.parent_id
        while outside in gone:
            outside = scene.objects[outside].parent_id
        relink(scene, target_id, outside)
    for child in [obj.id for obj in scene.objects.values() if obj.parent_id in gone and obj.id not in gone]:
        relink(scene, child, target_id)
    scene.set_object_selection([target_id], target_id)
    for item in gone:
        scene.protected_components.pop(item, None)
        del scene.objects[item]
    drop_empty(scene)


def _above(scene: Scene, object_id: str) -> set[str]:
    found, current = set(), scene.objects[object_id].parent_id
    while current is not None and current not in found:
        found.add(current)
        current = scene.objects[current].parent_id
    return found


def used_points(mesh: MeshData, indices) -> list[int]:
    """The points of these polygons, in the order ``_part`` puts them."""
    return list(dict.fromkeys(index for item in indices for index in mesh.faces[item]))


def _part(mesh: MeshData, indices) -> MeshData:
    """A mesh of its own with only these polygons."""
    used: dict[int, int] = {}
    faces = [tuple(used.setdefault(index, len(used)) for index in mesh.faces[item]) for item in indices]
    return MeshData([mesh.vertices[index] for index in used], faces,
                    {name: [list(corners[item]) for item in indices] for name, corners in mesh.uv_maps.items()},
                    mesh.active_uv_map,
                    [mesh.face_material_ids[item] for item in indices] if mesh.face_material_ids else [],
                    [mesh.face_smoothing[item] for item in indices] if mesh.face_smoothing else [])


def _new_object(scene: Scene, source: SceneObject, mesh: MeshData, name: str) -> SceneObject:
    obj = SceneObject(str(uuid.uuid4()), name, mesh, source.position, source.rotation_degrees, source.scale,
                      source.material_id, source.parent_id, modifiers=copy.deepcopy(source.modifiers),
                      pivot=copy.deepcopy(source.pivot), layer=source.layer)
    scene.objects[obj.id] = obj
    return obj


def _free_name(scene: Scene, base: str) -> str:
    names, number = {obj.name for obj in scene.objects.values()}, 1
    while f"{base[:500]}_{number:03}" in names:
        number += 1
    return f"{base[:500]}_{number:03}"


def detach(scene: Scene, object_id: str, face_indices, name: str | None = None, *,
           keep_original: bool = False, to_element: bool = False, positions=None) -> str | None:
    """Split polygons off. Returns the new object's ID, or ``None`` when they stay as a loose element.

    ``positions`` places the split-off points: {their number in the original: where they go}.
    """
    obj = scene._object(object_id)
    _check(obj)
    mesh, chosen = obj.mesh, sorted(set(face_indices))
    if not chosen or any(type(index) is not int or not 0 <= index < len(mesh.faces) for index in chosen):
        raise SceneError("Select the polygons to detach first")
    if len(chosen) == len(mesh.faces) and not keep_original:
        raise SceneError("Everything is selected. Leave at least one polygon, or keep the original")
    part = _part(mesh, chosen)
    if positions is not None:
        own = used_points(mesh, chosen)
        if set(positions) != set(own):
            raise SceneError("The new places do not match the points of these polygons")
        part.vertices = [_vector(positions[index], 3, "Copied point") for index in own]
        part.validate()
    if to_element:
        if keep_original:
            rest = mesh
        else:
            taken = set(chosen)
            rest = _part(mesh, [index for index in range(len(mesh.faces)) if index not in taken])
        start = len(rest.vertices)
        obj.mesh = MeshData(
            rest.vertices + part.vertices,
            rest.faces + [tuple(index + start for index in face) for face in part.faces],
            {key: rest.uv_maps[key] + part.uv_maps[key] for key in rest.uv_maps}, rest.active_uv_map,
            rest.face_material_ids + part.face_material_ids, rest.face_smoothing + part.face_smoothing)
        obj.mesh.validate()
        scene.set_component_selection(object_id, "face", list(range(len(rest.faces), len(obj.mesh.faces))))
        return None
    if name is not None and (not isinstance(name, str) or len(name.strip()) > 512):
        raise SceneError("Object name must contain 1-512 characters")
    made = _new_object(scene, obj, part, (name or "").strip() or _free_name(scene, f"{obj.name}_Part"))
    scene.set_object_selection([made.id], made.id)
    if not keep_original:
        scene.delete_faces(object_id, chosen)
    return made.id


def pieces(mesh: MeshData) -> list[list[int]]:
    """Polygon numbers of every part that shares no points with the rest, biggest first."""
    parent = list(range(len(mesh.vertices)))

    def find(index):
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    for face in mesh.faces:
        first = find(face[0])
        for index in face[1:]:
            parent[find(index)] = first
    found: dict[int, list[int]] = {}
    for number, face in enumerate(mesh.faces):
        found.setdefault(find(face[0]), []).append(number)
    return sorted(found.values(), key=len, reverse=True)


def separate(scene: Scene, object_id: str) -> list[str]:
    """Turn every loose piece into its own object. The biggest one stays in the original."""
    obj = scene._object(object_id)
    if obj.spline is not None and len(parts_of(obj.spline)) > 1:
        return _separate_lines(scene, obj)
    _check(obj)
    parts = pieces(obj.mesh)
    if len(parts) < 2:
        raise SceneError(f"{obj.name} is one connected piece. To split it, select polygons and use Detach")
    if len(parts) > MAX_PIECES:
        raise SceneError(f"{obj.name} has {len(parts):,} loose pieces, more than the limit of {MAX_PIECES}")
    whole, made = obj.mesh, []
    base = obj.name
    for part in parts[1:]:
        made.append(_new_object(scene, obj, _part(whole, part), _free_name(scene, base)).id)
    obj.mesh = _part(whole, parts[0])
    scene.set_object_selection([object_id, *made], object_id)
    return made


def _separate_lines(scene: Scene, obj: SceneObject) -> list[str]:
    """Give every line of an object an object of its own. The first one stays."""
    vertices, spline, made = obj.mesh.vertices, obj.spline, []
    obj.shape = None
    for number, part in enumerate(parts_of(spline)):
        mesh = MeshData(vertices[3 * part[0]:3 * part[1]], [])
        if number:
            new = _new_object(scene, obj, mesh, _free_name(scene, obj.name))
            new.spline = single(spline, part)
            made.append(new.id)
        else:
            obj.mesh, obj.spline = mesh, single(spline, part)
    scene.set_object_selection([obj.id, *made], obj.id)
    return made
