# SPDX-License-Identifier: GPL-2.0-or-later
"""CPU-side preparation for Aurora's OpenGL viewport buffers.

Mesh projection and rasterization stay on the GPU.  This module only expands
the editable scene into flat-shaded triangle, edge and component-point streams
when scene geometry or selection changes.
"""

from __future__ import annotations

from array import array
from dataclasses import dataclass
import math
from struct import iter_unpack, pack
from typing import Mapping

from .rigging import weight_color
from .scene import Scene, Vec3
from .viewport_render import _face_normal, _transform_point, _world_matrices, hidden_object_ids
from .viewport import ViewportState


@dataclass(frozen=True)
class GpuMeshGeometry:
    triangles: bytes
    triangle_vertices: int
    textured_triangles: dict[str, bytes]
    textured_vertex_counts: dict[str, int]
    selected_edges: bytes
    regular_edges: bytes
    edge_vertices: int
    points: bytes
    point_vertices: int

    @property
    def edges(self) -> bytes:
        """Return the legacy interleaved edge stream for external callers.

        The interactive renderer uses position-only streams and uniform colors
        to avoid storing the same edge color for every endpoint.
        """
        if not self.edge_vertices:
            return b""
        result = bytearray(self.edge_vertices * 7 * 4)
        offset = 0
        for stream, color in ((self.regular_edges, (0.10, 0.13, 0.17, 1.0)),
                              (self.selected_edges, (0.14, 0.82, 0.76, 1.0))):
            for (x, y, z) in iter_unpack("<3f", stream):
                result[offset:offset + 28] = pack("<7f", x, y, z, *color)
                offset += 28
        return bytes(result)


@dataclass(frozen=True)
class GpuMeshBuffers:
    grid: bytes
    grid_vertices: int
    geometry: GpuMeshGeometry

    @property
    def triangles(self) -> bytes:
        return self.geometry.triangles

    @property
    def triangle_vertices(self) -> int:
        return self.geometry.triangle_vertices

    @property
    def edges(self) -> bytes:
        return self.geometry.edges

    @property
    def edge_vertices(self) -> int:
        return self.geometry.edge_vertices

    @property
    def points(self) -> bytes:
        return self.geometry.points

    @property
    def point_vertices(self) -> int:
        return self.geometry.point_vertices


def _cross2(a, b, c) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _triangulate(points: list[Vec3]) -> list[tuple[int, int, int]]:
    """Ear-clip a simple planar polygon after dropping its dominant normal axis."""
    if len(points) == 3:
        return [(0, 1, 2)]
    normal = _face_normal(points)
    axis = max(range(3), key=lambda index: abs(normal[index]))
    projected = [tuple(point[index] for index in range(3) if index != axis) for point in points]
    area = sum(projected[index][0] * projected[(index + 1) % len(points)][1]
               - projected[(index + 1) % len(points)][0] * projected[index][1]
               for index in range(len(points)))
    if abs(area) <= 1e-14:
        return [(0, index, index + 1) for index in range(1, len(points) - 1)]
    winding = 1.0 if area > 0 else -1.0
    remaining = list(range(len(points)))
    result = []
    guard = len(points) * len(points)
    while len(remaining) > 3 and guard:
        guard -= 1
        clipped = False
        for cursor, current in enumerate(remaining):
            previous = remaining[cursor - 1]
            following = remaining[(cursor + 1) % len(remaining)]
            if winding * _cross2(projected[previous], projected[current], projected[following]) <= 1e-12:
                continue
            inside = False
            for candidate in remaining:
                if candidate in (previous, current, following):
                    continue
                signs = (winding * _cross2(projected[previous], projected[current], projected[candidate]),
                         winding * _cross2(projected[current], projected[following], projected[candidate]),
                         winding * _cross2(projected[following], projected[previous], projected[candidate]))
                if min(signs) >= -1e-12:
                    inside = True
                    break
            if inside:
                continue
            result.append((previous, current, following))
            del remaining[cursor]
            clipped = True
            break
        if not clipped:
            # Malformed/self-intersecting polygons are still shown; validation
            # tools can report their topology without hiding the whole object.
            return [(0, index, index + 1) for index in range(1, len(points) - 1)]
    if len(remaining) == 3:
        result.append(tuple(remaining))
    return result


def _triangle_normal(first: Vec3, second: Vec3, third: Vec3) -> Vec3:
    """Return the normalized face normal without allocating a polygon list."""
    ab_x, ab_y, ab_z = second[0] - first[0], second[1] - first[1], second[2] - first[2]
    ac_x, ac_y, ac_z = third[0] - first[0], third[1] - first[1], third[2] - first[2]
    nx = ab_y * ac_z - ab_z * ac_y
    ny = ab_z * ac_x - ab_x * ac_z
    nz = ab_x * ac_y - ab_y * ac_x
    length = math.sqrt(nx * nx + ny * ny + nz * nz)
    if length <= 1e-15 or not math.isfinite(length):
        return (0.0, 0.0, 1.0)
    return (nx / length, ny / length, nz / length)


def build_mesh_geometry(
    scene: Scene, viewport: ViewportState, *, validate_scene: bool = True,
    assets: Mapping[str, bytes] | None = None,
    weight_visualization: tuple[str, str] | None = None,
    weight_values: Mapping[int, float] | None = None,
    fit_visualization: tuple[str, Mapping[int, str]] | None = None,
) -> GpuMeshGeometry:
    """Prepare world-space geometry streams independently from viewport grids.

    Public callers validate by default. The interactive renderer may skip that
    full-scene pass because scene loads and edits are validated at their
    transaction boundaries; repeating it for every viewport style would walk
    every high-poly vertex, face, and UV before building the display buffers.
    """
    if validate_scene:
        scene.validate()
    viewport.validate()
    triangles = array("f")
    textured_triangles: dict[str, array] = {}
    selected_edges = array("f")
    regular_edges = array("f")
    points = array("f")
    matrices = _world_matrices(scene)
    hidden = hidden_object_ids(scene)
    selected_ids = set(scene.selected_object_ids)
    if scene.active_object_id:
        selected_ids.add(scene.active_object_id)
    selection = (0.14, 0.82, 0.76, 1.0)
    edge_color = (0.10, 0.13, 0.17, 1.0)

    def put_vertex(target: array, position: Vec3, normal: Vec3, color):
        target.extend((*position, *normal, *color))

    def put_edge(target: array, first: Vec3, second: Vec3):
        target.extend((*first, *second))

    for obj in scene.objects.values():
        if obj.id in hidden:
            continue
        mesh = (obj.mesh.evaluated(obj.modifiers)
                if obj.modifiers and not (scene.component_object_id == obj.id
                                          and scene.selection_mode in {"vertex", "edge", "face"})
                else obj.mesh)
        world = [_transform_point(matrices[obj.id], vertex) for vertex in mesh.vertices]
        material = scene.materials.get(obj.material_id) if obj.material_id else None
        base = material.diffuse_color if material else (0.58, 0.64, 0.72, 1.0)
        uv_name = mesh.active_uv_map or next(iter(mesh.uv_maps), None)
        uv_faces = mesh.uv_maps.get(uv_name, []) if uv_name else []
        selected = viewport.overlays_visible and obj.id in selected_ids
        active_weight_view = (weight_visualization is not None
                              and weight_visualization[0] == obj.id
                              and (obj.skin_binding is not None or weight_values is not None))
        active_fit_view = fit_visualization is not None and fit_visualization[0] == obj.id
        weight_bone_id = weight_visualization[1] if active_weight_view else None
        if viewport.shading != "wireframe":
            for face_index, face in enumerate(mesh.faces):
                face_material_id = (
                    mesh.face_material_ids[face_index]
                    if mesh.face_material_ids else None
                ) or obj.material_id
                face_material = scene.materials.get(face_material_id) if face_material_id else None
                face_base = face_material.diffuse_color if face_material else base
                asset_id = face_material.texture_maps.get("diffuse") if face_material else None
                texture_available = (
                    bool(asset_id and assets and asset_id in assets)
                    and face_index < len(uv_faces)
                    and not active_weight_view and not active_fit_view
                    and not (viewport.overlays_visible
                             and scene.component_object_id == obj.id
                             and face_index in scene.selected_face_indices)
                )
                texture_stream = textured_triangles.setdefault(asset_id, array("f")) if texture_available else None
                face_uvs = uv_faces[face_index] if texture_available else ()
                tint = (selection if not active_weight_view and viewport.overlays_visible
                        and scene.component_object_id == obj.id
                        and face_index in scene.selected_face_indices else face_base)
                tint_by_vertex = ({index: weight_color(
                    weight_values[index] if weight_values is not None and index in weight_values
                    else (obj.skin_binding.weights[index].get(weight_bone_id, 0.0)
                          if obj.skin_binding is not None else 0.0)
                ) for index in face} if active_weight_view else None)
                if active_fit_view:
                    states = fit_visualization[1]
                    ramp = {"crossing": (0.95, 0.12, 0.10, 1.0),
                            "inside_candidate": (1.0, 0.38, 0.08, 1.0),
                            "insufficient": (1.0, 0.38, 0.08, 1.0),
                            "near": (1.0, 0.82, 0.12, 1.0),
                            "clear": (0.18, 0.72, 0.30, 1.0),
                            "unknown": (0.48, 0.52, 0.56, 1.0)}
                    tint_by_vertex = {index: ramp.get(states.get(index, "unknown"), ramp["unknown"])
                                      for index in face}
                if len(face) == 3:
                    first, second, third = (world[index] for index in face)
                    normal = _triangle_normal(first, second, third)
                    # Most imported high-poly meshes are already triangulated.
                    # Avoid allocating a polygon list, triangulation tuple list,
                    # and three per-vertex intermediate tuples for every face.
                    if texture_stream is None:
                        if tint_by_vertex is None:
                            triangles.extend((*first, *normal, *tint,
                                              *second, *normal, *tint,
                                              *third, *normal, *tint))
                        else:
                            triangles.extend((*first, *normal, *tint_by_vertex[face[0]],
                                              *second, *normal, *tint_by_vertex[face[1]],
                                              *third, *normal, *tint_by_vertex[face[2]]))
                    else:
                        for corner, vertex_index in enumerate(face):
                            texture_stream.extend((*world[vertex_index], *normal, *face_base,
                                                   *face_uvs[corner]))
                    continue
                polygon = [world[index] for index in face]
                normal = _face_normal(polygon)
                for tri in _triangulate(polygon):
                    for index in tri:
                        if texture_stream is None:
                            source_index = face[index]
                            put_vertex(triangles, polygon[index], normal,
                                       tint_by_vertex[source_index] if tint_by_vertex is not None else tint)
                        else:
                            texture_stream.extend((*polygon[index], *normal, *face_base,
                                                   *face_uvs[index]))
        if viewport.shading == "wireframe" or selected:
            edge_stream = selected_edges if selected else regular_edges
            for start, end in mesh.edges:
                put_edge(edge_stream, world[start], world[end])
        if scene.selection_mode == "vertex" and scene.component_object_id == obj.id:
            for index, point in enumerate(world):
                tint = selection if index in scene.selected_vertex_indices else (0.88, 0.94, 0.96, 1.0)
                points.extend((*point, *tint))

    edge_vertices = (len(selected_edges) + len(regular_edges)) // 3
    texture_bytes = {asset_id: stream.tobytes()
                     for asset_id, stream in textured_triangles.items()}
    return GpuMeshGeometry(triangles.tobytes(), len(triangles) // 10,
                           texture_bytes,
                           {asset_id: len(payload) // (12 * 4)
                            for asset_id, payload in texture_bytes.items()},
                           selected_edges.tobytes(), regular_edges.tobytes(), edge_vertices,
                           points.tobytes(), len(points) // 7)


def build_grid_buffer(viewport: ViewportState) -> tuple[bytes, int]:
    """Prepare only the per-view grid; model geometry can be shared by views."""
    viewport.validate()
    grid = array("f")

    def put_edge(target: array, first: Vec3, second: Vec3, color):
        target.extend((*first, *color, *second, *color))

    if viewport.grid_visible:
        span = max(1.0, min(50.0, viewport.distance * 0.5))
        divisions = min(50, max(4, math.ceil(span * 2.0)))
        step = max(0.1, math.ceil((span * 2.0 / divisions) * 10.0) / 10.0)
        count = min(100, math.ceil(span / step))
        for index in range(-count, count + 1):
            offset = index * step
            if viewport.view_type in ("top", "bottom", "perspective"):
                first = ((viewport.target[0] - span, viewport.target[1] + offset, viewport.target[2]),
                         (viewport.target[0] + offset, viewport.target[1] - span, viewport.target[2]))
                second = ((viewport.target[0] + span, viewport.target[1] + offset, viewport.target[2]),
                          (viewport.target[0] + offset, viewport.target[1] + span, viewport.target[2]))
                colors = ((0.68, 0.29, 0.31, 1.0) if index == 0 else (0.23, 0.27, 0.32, 1.0),
                          (0.25, 0.59, 0.40, 1.0) if index == 0 else (0.23, 0.27, 0.32, 1.0))
            elif viewport.view_type in ("front", "back"):
                first = ((viewport.target[0] - span, viewport.target[1], viewport.target[2] + offset),
                         (viewport.target[0] + offset, viewport.target[1], viewport.target[2] - span))
                second = ((viewport.target[0] + span, viewport.target[1], viewport.target[2] + offset),
                          (viewport.target[0] + offset, viewport.target[1], viewport.target[2] + span))
                colors = ((0.68, 0.29, 0.31, 1.0) if index == 0 else (0.23, 0.27, 0.32, 1.0),
                          (0.32, 0.53, 0.75, 1.0) if index == 0 else (0.23, 0.27, 0.32, 1.0))
            else:
                first = ((viewport.target[0], viewport.target[1] - span, viewport.target[2] + offset),
                         (viewport.target[0], viewport.target[1] + offset, viewport.target[2] - span))
                second = ((viewport.target[0], viewport.target[1] + span, viewport.target[2] + offset),
                          (viewport.target[0], viewport.target[1] + offset, viewport.target[2] + span))
                colors = ((0.25, 0.59, 0.40, 1.0) if index == 0 else (0.23, 0.27, 0.32, 1.0),
                          (0.32, 0.53, 0.75, 1.0) if index == 0 else (0.23, 0.27, 0.32, 1.0))
            put_edge(grid, first[0], second[0], colors[0])
            put_edge(grid, first[1], second[1], colors[1])
    return grid.tobytes(), len(grid) // 7


def build_mesh_buffers(scene: Scene, viewport: ViewportState) -> GpuMeshBuffers:
    """Convenience builder for callers that need a complete per-view snapshot."""
    grid, grid_vertices = build_grid_buffer(viewport)
    return GpuMeshBuffers(grid, grid_vertices, build_mesh_geometry(scene, viewport))


def view_projection(viewport: ViewportState, width: int, height: int):
    """Return a row-major 4x4 clip matrix matching the standalone CPU view."""
    from .viewport_render import _camera, _dot

    camera = _camera(viewport, width, height)
    right, up, forward, position = camera.right, camera.up, camera.forward, camera.position
    view = (
        (*right, -_dot(right, position)),
        (*up, -_dot(up, position)),
        (*tuple(-value for value in forward), _dot(forward, position)),
        (0.0, 0.0, 0.0, 1.0),
    )
    near, far = 0.01, max(100_000.0, viewport.distance * 1000.0)
    if camera.perspective:
        f = 1.0 / math.tan(math.radians(45.0) * 0.5)
        aspect = max(1, width) / max(1, height)
        projection = (
            (f / aspect, 0.0, 0.0, 0.0),
            (0.0, f, 0.0, 0.0),
            (0.0, 0.0, -(far + near) / (far - near), -(2.0 * far * near) / (far - near)),
            (0.0, 0.0, -1.0, 0.0),
        )
    else:
        scale = min(width, height) / viewport.distance
        half_width, half_height = width / (2.0 * scale), height / (2.0 * scale)
        projection = (
            (1.0 / half_width, 0.0, 0.0, 0.0),
            (0.0, 1.0 / half_height, 0.0, 0.0),
            (0.0, 0.0, -2.0 / (far - near), -(far + near) / (far - near)),
            (0.0, 0.0, 0.0, 1.0),
        )
    return tuple(tuple(sum(projection[row][k] * view[k][col] for k in range(4))
                       for col in range(4)) for row in range(4))
