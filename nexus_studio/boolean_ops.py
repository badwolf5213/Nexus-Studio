# SPDX-License-Identifier: GPL-2.0-or-later
"""Recovery-first mesh Booleans backed by the optional Apache-2.0 Manifold kernel."""

from __future__ import annotations

from typing import Any

from .scene import MeshData, Scene, SceneError
from .smoothing import auto_groups


def _multiply(left, right):
    return tuple(tuple(sum(left[row][k] * right[k][column] for k in range(4))
                       for column in range(4)) for row in range(4))


def _inverse_affine(matrix):
    a, b, c = (matrix[row][:3] for row in range(3))
    determinant = (a[0] * (b[1] * c[2] - b[2] * c[1])
                   - a[1] * (b[0] * c[2] - b[2] * c[0])
                   + a[2] * (b[0] * c[1] - b[1] * c[0]))
    if abs(determinant) <= 1e-15:
        raise SceneError("Cannot Boolean objects with a singular world transform")
    inverse = (
        ((b[1] * c[2] - b[2] * c[1]) / determinant,
         (a[2] * c[1] - a[1] * c[2]) / determinant,
         (a[1] * b[2] - a[2] * b[1]) / determinant),
        ((b[2] * c[0] - b[0] * c[2]) / determinant,
         (a[0] * c[2] - a[2] * c[0]) / determinant,
         (a[2] * b[0] - a[0] * b[2]) / determinant),
        ((b[0] * c[1] - b[1] * c[0]) / determinant,
         (a[1] * c[0] - a[0] * c[1]) / determinant,
         (a[0] * b[1] - a[1] * b[0]) / determinant),
    )
    translation = tuple(matrix[row][3] for row in range(3))
    return inverse, translation, determinant


def _point(matrix, point):
    return tuple(sum(matrix[row][column] * point[column] for column in range(3)) + matrix[row][3]
                 for row in range(3))


def _point_to_target_local(point, target_inverse, target_translation):
    relative = tuple(point[axis] - target_translation[axis] for axis in range(3))
    return tuple(sum(target_inverse[row][column] * relative[column] for column in range(3))
                 for row in range(3))


def _triangles(mesh: MeshData, material_slots: list[int]):
    triangulated = MeshData.from_dict(mesh.to_dict())
    triangulated.face_material_ids = [str(slot) for slot in material_slots]
    if triangulated.faces:
        triangulated.triangulate_faces(list(range(len(triangulated.faces))))
    return triangulated


def _material_slots(target, cutter):
    """Number the materials of both objects: None means the target object's own material."""
    slots: dict[str | None, int] = {None: 0}

    def number(mesh, own_material):
        ids = [item or own_material for item in mesh.face_material_ids] or [own_material] * len(mesh.faces)
        return [slots.setdefault(None if item == target.material_id else item, len(slots)) for item in ids]

    target_slots = number(target.mesh, None)
    return target_slots, number(cutter.mesh, cutter.material_id), list(slots)


def _to_manifold(mesh: MeshData, map_names: list[str], position_transform, reverse_winding: bool,
                 material_slots: list[int]):
    try:
        import manifold3d
        import numpy
    except ImportError as exc:
        raise SceneError(
            "Mesh Boolean support requires the pinned manifold3d dependency. "
            "Install requirements-standalone-ui.txt and restart Nexus Studio."
        ) from exc

    source = _triangles(mesh, material_slots)
    if not source.faces:
        raise SceneError("Boolean inputs must contain closed polygon meshes")
    properties = []
    property_indices = {}
    vertex_representatives = {}
    merge_from = []
    merge_to = []
    triangles = []
    for face_index, face in enumerate(source.faces):
        if len(face) != 3:
            raise SceneError("Internal Boolean triangulation did not produce triangles")
        uv_faces = [source.uv_maps[name][face_index] if name in source.uv_maps else None
                    for name in map_names]
        triangle = []
        for corner, vertex_index in enumerate(face):
            position = position_transform(source.vertices[vertex_index])
            uv_values = []
            for uv_face in uv_faces:
                if uv_face is None:
                    fallback = source.uv_maps.get(source.active_uv_map or "")
                    uv = fallback[face_index][corner] if fallback else (0.0, 0.0)
                else:
                    uv = uv_face[corner]
                uv_values.extend(uv)
            # The material travels as one more value on every corner, so it survives the cut.
            uv_values.append(float(source.face_material_ids[face_index]))
            key = (vertex_index, *uv_values)
            vertex_id = property_indices.get(key)
            if vertex_id is None:
                vertex_id = len(properties)
                property_indices[key] = vertex_id
                properties.append((*position, *uv_values))
                representative = vertex_representatives.setdefault(vertex_index, vertex_id)
                if representative != vertex_id:
                    merge_from.append(vertex_id)
                    merge_to.append(representative)
            triangle.append(vertex_id)
        if reverse_winding:
            triangle.reverse()
        triangles.append(triangle)

    try:
        mesh_gl = manifold3d.Mesh64(
            numpy.asarray(properties, dtype=numpy.float64),
            numpy.asarray(triangles, dtype=numpy.uint64),
            numpy.asarray(merge_from, dtype=numpy.uint64),
            numpy.asarray(merge_to, dtype=numpy.uint64),
        )
        solid = manifold3d.Manifold(mesh_gl)
        if solid.status() != manifold3d.Error.NoError:
            raise SceneError(f"Boolean input is not a valid closed manifold: {solid.status()}")
        return solid
    except SceneError:
        raise
    except Exception as exc:
        raise SceneError(f"Could not prepare mesh for Boolean operation: {exc}") from exc


def boolean_mesh(
    scene: Scene,
    target_id: str,
    cutter_id: str,
    operation: str,
    *,
    remove_cutter: bool = False,
) -> dict[str, Any]:
    """Apply a closed-manifold Boolean to target in place; preserve cutter by default."""
    if target_id == cutter_id:
        raise SceneError("Choose two different mesh objects for a Boolean operation")
    target = scene._object(target_id)
    cutter = scene._object(cutter_id)
    if operation not in {"union", "difference", "intersection"}:
        raise SceneError("Boolean operation must be union, difference, or intersection")
    if type(remove_cutter) is not bool:
        raise SceneError("Boolean cutter removal setting must be a boolean")

    try:
        import manifold3d
    except ImportError as exc:
        raise SceneError(
            "Mesh Boolean support requires the pinned manifold3d dependency. "
            "Install requirements-standalone-ui.txt and restart Nexus Studio."
        ) from exc

    from .viewport_render import _world_matrices

    matrices = _world_matrices(scene)
    target_world = matrices[target_id]
    cutter_world = matrices[cutter_id]
    target_inverse, target_translation, target_determinant = _inverse_affine(target_world)
    relative = _multiply(tuple((*target_inverse[row],
                                -sum(target_inverse[row][column] * target_translation[column]
                                     for column in range(3))) for row in range(3)) +
                         ((0.0, 0.0, 0.0, 1.0),), cutter_world)
    relative_det = (relative[0][0] * (relative[1][1] * relative[2][2] - relative[1][2] * relative[2][1])
                    - relative[0][1] * (relative[1][0] * relative[2][2] - relative[1][2] * relative[2][0])
                    + relative[0][2] * (relative[1][0] * relative[2][1] - relative[1][1] * relative[2][0]))

    map_names = sorted(set(target.mesh.uv_maps) | set(cutter.mesh.uv_maps))
    target_slots, cutter_slots, materials = _material_slots(target, cutter)
    target_manifold = _to_manifold(target.mesh, map_names, lambda value: value, False, target_slots)
    cutter_manifold = _to_manifold(
        cutter.mesh, map_names, lambda value: _point(relative, value), relative_det < 0.0,
        cutter_slots,
    )
    try:
        if operation == "union":
            result = target_manifold + cutter_manifold
        elif operation == "difference":
            result = target_manifold - cutter_manifold
        else:
            result = target_manifold ^ cutter_manifold
        if result.status() != manifold3d.Error.NoError:
            raise SceneError(f"Boolean operation failed: {result.status()}")
        if result.is_empty():
            raise SceneError("Boolean result is empty; the scene was left unchanged")
        result_mesh = result.to_mesh64()
    except SceneError:
        raise
    except Exception as exc:
        raise SceneError(f"Boolean operation failed: {exc}") from exc

    properties = result_mesh.vert_properties
    triangles = result_mesh.tri_verts
    vertices = []
    vertex_indices = {}
    faces = []
    uv_maps = {name: [] for name in map_names}
    material_offset = 3 + len(map_names) * 2
    face_materials = []
    for triangle in triangles:
        face = []
        face_uvs = {name: [] for name in map_names}
        for raw_index in triangle:
            index = int(raw_index)
            row = properties[index]
            position = tuple(float(row[axis]) for axis in range(3))
            vertex_id = vertex_indices.get(position)
            if vertex_id is None:
                vertex_id = len(vertices)
                vertex_indices[position] = vertex_id
                vertices.append(position)
            face.append(vertex_id)
            for map_index, name in enumerate(map_names):
                offset = 3 + map_index * 2
                face_uvs[name].append((float(row[offset]), float(row[offset + 1])))
        faces.append(tuple(face))
        face_materials.append(materials[round(float(properties[int(triangle[0])][material_offset]))])
        for name in map_names:
            uv_maps[name].append(face_uvs[name])

    active_uv_map = target.mesh.active_uv_map if target.mesh.active_uv_map in uv_maps else (
        cutter.mesh.active_uv_map if cutter.mesh.active_uv_map in uv_maps else
        (map_names[0] if map_names else None)
    )
    candidate = MeshData(vertices, faces, uv_maps, active_uv_map,
                         face_materials if any(face_materials) else [])
    candidate.validate()
    if target.mesh.face_smoothing or cutter.mesh.face_smoothing:
        candidate.face_smoothing = auto_groups(vertices, faces)
    target.mesh = candidate
    if remove_cutter:
        scene.delete_object(cutter_id)
    scene.set_object_selection([target_id], target_id)
    return {"target_id": target_id, "cutter_id": cutter_id,
            "operation": operation, "removed_cutter": remove_cutter,
            "vertices": len(candidate.vertices), "faces": len(candidate.faces),
            "volume": abs(result.volume() * target_determinant),
            "material_policy": "Each surface keeps the material it had before."}
