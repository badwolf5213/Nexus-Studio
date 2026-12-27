# SPDX-License-Identifier: GPL-2.0-or-later
"""CPU-side preparation for Nexus's OpenGL viewport buffers.

Mesh projection and rasterization stay on the GPU.  This module only expands
the editable scene into shaded triangle, edge and component-point streams
when scene geometry or selection changes.
"""

from __future__ import annotations

from array import array
from dataclasses import dataclass
from functools import lru_cache
from itertools import chain
import math
from operator import is_
from struct import iter_unpack, pack
from typing import Mapping

import numpy as np

from .layers import frozen_object_ids
from .lights import is_painted
from .line_models import is_flat
from .rigging import weight_color
from .scene import Scene, Vec3
from .smoothing import corner_normals
from .symmetry import other_half
from .viewport_render import (
    FROZEN_COLOR, ViewportRenderError, _face_normal, _world_matrices, hidden_object_ids, mesh_edge_array, turned_inside_out,
)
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


_MANY_CORNERS = 32


@lru_cache(maxsize=128)
def _known_triangles(corners: bytes) -> tuple[tuple[int, int, int], ...]:
    return tuple(_triangulate(list(map(tuple, np.frombuffer(corners).reshape(-1, 3).tolist()))))


def _polygon_triangles(points):
    """``_triangulate`` that remembers large polygons, which are slow to cut, wherever they are moved."""
    if len(points) < _MANY_CORNERS:
        return _triangulate([tuple(point) for point in points.tolist()])
    away = points - points[0]
    size = float(np.abs(away).max())
    return _known_triangles((np.round(away / size, 10) + 0.0 if size > 0.0 else away).tobytes())


def _same_items(first: list, second: list) -> bool:
    """True when both lists hold the very same immutable items; far cheaper than comparing values."""
    return len(first) == len(second) and all(map(is_, first, second))


class _Topology:
    """How a mesh's corners form triangles and edges; reusable until its faces change."""

    def __init__(self, faces: list):
        # A tuple cannot change in place, so holding the same tuples proves the faces are unchanged.
        self.faces = list(faces) if all(type(face) is tuple for face in faces) else None
        counts = np.fromiter(map(len, faces), np.intp, len(faces))
        self.corners = np.fromiter(chain.from_iterable(faces), np.intp, int(counts.sum()))
        self.starts = np.concatenate(([0], np.cumsum(counts)[:-1])).astype(np.intp)
        self.triangle_faces = np.flatnonzero(counts == 3)
        self.quad_faces = np.flatnonzero(counts == 4)
        self.other_faces = np.flatnonzero((counts != 3) & (counts != 4))
        self.counts = counts
        self._edges = None

    def matches(self, faces: list) -> bool:
        return self.faces is not None and _same_items(self.faces, faces)

    @property
    def edges(self):
        if self._edges is None:
            self._edges = mesh_edge_array(self.corners, self.starts, self.counts)
        return self._edges


class MeshDisplayCache:
    """Remembers face layouts and modifier results between redraws, one entry per object.

    Every entry is checked against the mesh before use, so a stale entry is never drawn.
    """

    def __init__(self):
        self._topology: dict[tuple[str, bool], _Topology] = {}
        self._evaluated: dict[str, tuple] = {}
        self._shading: dict[str, tuple] = {}

    def keep_only(self, object_ids) -> None:
        for key in [key for key in self._topology if key[0].partition(":")[0] not in object_ids]:
            del self._topology[key]
        for key in [key for key in self._evaluated if key not in object_ids]:
            del self._evaluated[key]
        for key in [key for key in self._shading if key.partition(":")[0] not in object_ids]:
            del self._shading[key]

    def topology(self, object_id: str, faces: list, evaluated: bool) -> _Topology:
        key = (object_id, evaluated)
        found = self._topology.get(key)
        if found is None or not found.matches(faces):
            found = self._topology[key] = _Topology(faces)
        return found

    def shading(self, object_id: str, topology: _Topology, world, normals, masks: list):
        """Return the corner normals, reworked only when the object moved or changed."""
        found = self._shading.get(object_id)
        if (found is None or found[0] is not topology or found[2] != masks
                or not np.array_equal(found[1], world)):
            result = corner_normals(world, topology, normals, masks)
            found = self._shading[object_id] = (topology, world.copy(), list(masks), result)
        return found[3]

    def evaluated(self, obj):
        """Return the mesh after its modifiers, recomputing only when an input changed."""
        if obj.spline is not None:
            return obj.shown_mesh()  # remembers its own results
        mesh, found = obj.mesh, self._evaluated.get(obj.id)
        inputs = (repr(obj.modifiers), mesh.active_uv_map, mesh.face_material_ids, mesh.uv_maps,
                  mesh.face_smoothing, mesh.creases)
        if (found is not None and found[2] == inputs
                and _same_items(found[0], mesh.vertices) and _same_items(found[1], mesh.faces)):
            return found[3]
        try:
            result = mesh.evaluated(obj.modifiers)
        except ValueError:  # only while dragging: finished edits were checked
            return mesh
        if all(type(item) is tuple for item in chain(mesh.vertices, mesh.faces)):
            uv_maps = {name: [list(face) for face in faces] for name, faces in mesh.uv_maps.items()}
            self._evaluated[obj.id] = (
                list(mesh.vertices), list(mesh.faces),
                (inputs[0], inputs[1], list(inputs[2]), uv_maps, list(inputs[4]), list(inputs[5])), result)
        else:
            self._evaluated.pop(obj.id, None)
        return result


def _unit_normals(normals):
    lengths = np.sqrt(normals[:, 0] * normals[:, 0] + normals[:, 1] * normals[:, 1]
                      + normals[:, 2] * normals[:, 2])
    flat = ~((lengths > 1e-15) & np.isfinite(lengths))
    result = normals / np.where(flat, 1.0, lengths)[:, None]
    result[flat] = (0.0, 0.0, 1.0)
    return result


def _surface_triangles(topology: _Topology, world):
    """Return (corner positions in the flat corner list, face of each triangle, face normals)."""
    starts, corners = topology.starts, topology.corners
    normals = np.zeros((len(starts), 3))
    picked, owners = [], []

    chosen = topology.triangle_faces
    if len(chosen):
        first = starts[chosen]
        a, b, c = (world[corners[first + offset]] for offset in range(3))
        ab, ac = b - a, c - a
        normals[chosen] = _unit_normals(np.column_stack((
            ab[:, 1] * ac[:, 2] - ab[:, 2] * ac[:, 1],
            ab[:, 2] * ac[:, 0] - ab[:, 0] * ac[:, 2],
            ab[:, 0] * ac[:, 1] - ab[:, 1] * ac[:, 0])))
        picked.append(first[:, None] + np.arange(3))
        owners.append(chosen)

    slow = list(topology.other_faces)
    chosen = topology.quad_faces
    if len(chosen):
        first = starts[chosen]
        points = world[corners[first[:, None] + np.arange(4)]]
        normal = np.zeros((len(chosen), 3))
        for corner in range(4):
            p, q = points[:, corner], points[:, (corner + 1) % 4]
            normal[:, 0] += (p[:, 1] - q[:, 1]) * (p[:, 2] + q[:, 2])
            normal[:, 1] += (p[:, 2] - q[:, 2]) * (p[:, 0] + q[:, 0])
            normal[:, 2] += (p[:, 0] - q[:, 0]) * (p[:, 1] + q[:, 1])
        normal = _unit_normals(normal)
        normals[chosen] = normal
        # The same first ear as _triangulate: drop the dominant axis, then try the first corner.
        axis = np.argmax(np.abs(normal), axis=1)
        rows = np.arange(len(chosen))
        flat = np.stack((points[rows, :, np.where(axis == 0, 1, 0)],
                         points[rows, :, np.where(axis == 2, 1, 2)]), axis=2)
        area = np.zeros(len(chosen))
        for corner in range(4):
            p, q = flat[:, corner], flat[:, (corner + 1) % 4]
            area += p[:, 0] * q[:, 1] - q[:, 0] * p[:, 1]
        winding = np.where(area > 0, 1.0, -1.0)

        def cross(one, two, three):
            a, b, c = flat[:, one], flat[:, two], flat[:, three]
            return winding * ((b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1])
                              - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0]))

        inside = np.minimum(np.minimum(cross(3, 0, 2), cross(0, 1, 2)), cross(1, 3, 2)) >= -1e-12
        simple = (np.abs(area) > 1e-14) & (cross(3, 0, 1) > 1e-12) & ~inside
        first = first[simple]
        picked.append(np.stack((first[:, None] + (3, 0, 1), first[:, None] + (1, 2, 3)), axis=1).reshape(-1, 3))
        owners.append(np.repeat(chosen[simple], 2))
        slow.extend(chosen[~simple])

    if slow:
        many, whose = [], []
        for face in slow:
            start, count = int(starts[face]), int(topology.counts[face])
            polygon = [tuple(point) for point in world[corners[start:start + count]].tolist()]
            normals[face] = _face_normal(polygon)
            for triangle in _polygon_triangles(world[corners[start:start + count]]):
                many.append([start + corner for corner in triangle])
                whose.append(face)
        if many:
            picked.append(np.array(many, dtype=np.intp))
            owners.append(np.array(whose, dtype=np.intp))
    if not picked:
        return np.zeros((0, 3), dtype=np.intp), np.zeros(0, dtype=np.intp), normals
    triangles, owner = np.concatenate(picked), np.concatenate(owners)
    if len(picked) > 1:
        order = np.argsort(owner, kind="stable")  # keep the drawing order of the faces
        triangles, owner = triangles[order], owner[order]
    return triangles, owner, normals


_FIT_COLORS = {"crossing": (0.95, 0.12, 0.10, 1.0),
               "inside_candidate": (1.0, 0.38, 0.08, 1.0),
               "insufficient": (1.0, 0.38, 0.08, 1.0),
               "near": (1.0, 0.82, 0.12, 1.0),
               "clear": (0.18, 0.72, 0.30, 1.0),
               "unknown": (0.48, 0.52, 0.56, 1.0)}


def _soft_colors(strength) -> np.ndarray:
    """Red moves fully, then orange, yellow and green; blue barely moves."""
    stops = np.array((0.0, 0.25, 0.5, 0.75, 1.0))
    colors = np.array(((0.10, 0.25, 1.0), (0.0, 0.85, 0.75), (0.35, 0.9, 0.1), (1.0, 0.75, 0.0), (1.0, 0.1, 0.05)))
    value = np.clip(strength, 0.0, 1.0)
    return np.column_stack([np.interp(value, stops, colors[:, channel]) for channel in range(3)]
                           + [np.ones(len(value))])


def build_mesh_geometry(
    scene: Scene, viewport: ViewportState, *, validate_scene: bool = True,
    assets: Mapping[str, bytes] | None = None,
    weight_visualization: tuple[str, str] | None = None,
    weight_values: Mapping[int, float] | None = None,
    fit_visualization: tuple[str, Mapping[int, str]] | None = None,
    cache: MeshDisplayCache | None = None,
    soft_weights: tuple[str, np.ndarray, np.ndarray] | None = None,
    edged_faces: bool = False,
    gray_frozen: bool = True,
    all_points: bool = True,
) -> GpuMeshGeometry:
    """Prepare world-space geometry streams independently from viewport grids.

    Public callers validate by default. The interactive renderer may skip that
    full-scene pass because scene loads and edits are validated at their
    transaction boundaries; repeating it for every viewport style would walk
    every high-poly vertex, face, and UV before building the display buffers.
    ``soft_weights`` is an object ID with vertex indices and their soft selection strength.
    With a ``cache``, work on unchanged faces is reused between redraws.
    """
    if validate_scene:
        scene.validate()
    viewport.validate()
    cache = cache if cache is not None else MeshDisplayCache()
    cache.keep_only(scene.objects)
    triangles: list = []
    textured: dict[str, list] = {}
    selected_edges: list = []
    regular_edges: list = []
    points = np.zeros((0, 7), dtype=np.float32)
    matrices = _world_matrices(scene)
    hidden = hidden_object_ids(scene)
    frozen = frozen_object_ids(scene) if gray_frozen else set()
    selected_ids = set(scene.selected_object_ids)
    if scene.active_object_id:
        selected_ids.add(scene.active_object_id)
    selection = (0.14, 0.82, 0.76, 1.0)

    for obj in scene.objects.values():
        if obj.id in hidden or is_flat(obj):  # lines are painted on top, see line_tools.py
            continue
        from_line = obj.spline is not None  # keeps showing its surface while the line is edited
        evaluated = bool(obj.modifiers) and (from_line or not (
            scene.component_object_id == obj.id
            and scene.selection_mode in {"vertex", "edge", "face"}))
        mesh = cache.evaluated(obj) if evaluated else obj.mesh
        topology = cache.topology(obj.id, mesh.faces, evaluated)
        local = np.array(mesh.vertices, dtype=np.float64).reshape(-1, 3)
        world = np.empty_like(local)
        with np.errstate(all="ignore"):
            for row in range(3):
                x, y, z, offset = matrices[obj.id][row]
                world[:, row] = x * local[:, 0] + y * local[:, 1] + z * local[:, 2] + offset
        if not np.isfinite(world).all():
            raise ViewportRenderError("Object transform produced non-finite geometry")
        selected = viewport.overlays_visible and obj.id in selected_ids
        if viewport.shading != "wireframe" and mesh.faces:
            _add_surface(scene, viewport, obj, mesh, topology, world, assets, selection,
                         weight_visualization, weight_values, fit_visualization,
                         triangles, textured, cache, obj.id in frozen)
        if viewport.shading == "wireframe" or selected or edged_faces:
            stream = selected_edges if selected else regular_edges
            stream.append(world[topology.edges].reshape(-1, 3).astype(np.float32))
        other = other_half(obj) if obj.modifiers and not evaluated else None
        if other is not None:  # Symmetry keeps showing the other half while this one is edited
            beside = np.array(other.mesh.vertices, dtype=np.float64) @ np.array(matrices[obj.id])[:3, :3].T
            beside += np.array(matrices[obj.id])[:3, 3]
            topology = cache.topology(other.id, other.mesh.faces, False)
            if viewport.shading != "wireframe":
                _add_surface(scene, viewport, other, other.mesh, topology, beside, assets, selection,
                             None, None, None, triangles, textured, cache, obj.id in frozen)
            regular_edges.append(beside[topology.edges].reshape(-1, 3).astype(np.float32))
        if scene.selection_mode == "vertex" and scene.component_object_id == obj.id and not from_line:
            points = np.empty((len(world), 7), dtype=np.float32)
            points[:, :3] = world
            points[:, 3:] = (0.88, 0.94, 0.96, 1.0)
            chosen = [index for index in scene.selected_vertex_indices if 0 <= index < len(world)]
            points[chosen, 3:] = selection
            if not all_points:  # Paint shows the surface instead
                points = points[chosen]
        if soft_weights is not None and soft_weights[0] == obj.id and not from_line:
            _object_id, indices, strength = soft_weights
            if len(points) != len(world) or not all_points:
                points = np.zeros((len(world), 7), dtype=np.float32)
                points[:, :3] = world
            points[indices, 3:] = _soft_colors(strength)
            if scene.selection_mode != "vertex" or not all_points:
                points = points[indices]

    def joined(parts) -> bytes:
        return b"".join(part.tobytes() for part in parts)

    return GpuMeshGeometry(
        joined(triangles), sum(len(part) for part in triangles),
        {asset_id: joined(parts) for asset_id, parts in textured.items()},
        {asset_id: sum(len(part) for part in parts) for asset_id, parts in textured.items()},
        joined(selected_edges), joined(regular_edges),
        sum(len(part) for part in chain(selected_edges, regular_edges)),
        points.tobytes(), len(points))


def _add_surface(scene, viewport, obj, mesh, topology, world, assets, selection,
                 weight_visualization, weight_values, fit_visualization, triangles, textured, cache, gray=False):
    """Append one object's colored and textured triangles to the drawing streams."""
    face_count = len(mesh.faces)
    flipped = turned_inside_out(_world_matrices(scene)[obj.id.partition(":")[0]])
    corners, owner, normals = _surface_triangles(topology, world)
    shading = None
    if any(mesh.face_smoothing):
        shading = cache.shading(obj.id, topology, world, normals, mesh.face_smoothing)
    vertices = topology.corners[corners]
    painted = is_painted(obj)
    weights = (weight_visualization is not None and weight_visualization[0] == obj.id
               and (obj.skin_binding is not None or weight_values is not None))
    fit = fit_visualization is not None and fit_visualization[0] == obj.id

    # One color per face, from its own material or the object's.
    ids = mesh.face_material_ids or [None]
    if ids.count(ids[0]) == len(ids):  # one material everywhere is by far the most common
        ids = ids[:1]
    slots: dict = {}
    slot_of_face = np.fromiter((slots.setdefault(item or obj.material_id, len(slots)) for item in ids),
                               np.intp, len(ids))
    if len(ids) == 1:
        slot_of_face = np.zeros(face_count, dtype=np.intp)
    own = scene.materials.get(obj.material_id) if obj.material_id else None
    base = own.diffuse_color if own else (0.58, 0.64, 0.72, 1.0)
    materials = [scene.materials.get(item) if item else None for item in slots]
    if gray:
        base, materials, assets = FROZEN_COLOR, [None] * len(materials), None
    colors = np.array([item.diffuse_color if item else base for item in materials], dtype=np.float64)
    face_colors = colors[slot_of_face]

    marked = np.zeros(face_count, dtype=bool)
    if viewport.overlays_visible and scene.component_object_id == obj.id:
        marked[[index for index in scene.selected_face_indices if 0 <= index < face_count]] = True

    # Which faces show a picture, and which one.
    uv_name = mesh.active_uv_map or next(iter(mesh.uv_maps), None)
    uv_faces = mesh.uv_maps.get(uv_name, []) if uv_name else []
    asset_ids: list[str] = []
    asset_of_slot = np.full(len(materials), -1, dtype=np.intp)
    if assets and uv_faces and not weights and not fit:
        for slot, material in enumerate(materials):
            asset_id = material.texture_maps.get("diffuse") if material else None
            if asset_id and asset_id in assets:
                if asset_id not in asset_ids:
                    asset_ids.append(asset_id)
                asset_of_slot[slot] = asset_ids.index(asset_id)
    asset_of_face = asset_of_slot[slot_of_face]
    asset_of_face[marked] = -1
    asset_of_face[len(uv_faces):] = -1

    def stream(chosen, width):
        data = np.empty((len(chosen), 3, width), dtype=np.float32)
        data[:, :, :3] = world[vertices[chosen]]
        data[:, :, 3:6] = (normals[owner[chosen]][:, None, :] if shading is None
                           else shading[corners[chosen]])
        if flipped:
            data[:, :, 3:6] *= -1.0  # a flipped object is lit from outside too
        if painted:
            data[:, :, 3:6] *= 2.0  # its picture has the light in it already, see lights.py
        return data

    asset_of_triangle = asset_of_face[owner]
    plain = np.flatnonzero(asset_of_triangle < 0)
    if len(plain):
        data = stream(plain, 10)
        if fit or weights:
            vertex_colors = np.zeros((len(world), 4))
            for index in np.unique(topology.corners).tolist():
                if fit:
                    vertex_colors[index] = _FIT_COLORS.get(
                        fit_visualization[1].get(index, "unknown"), _FIT_COLORS["unknown"])
                elif weight_values is not None and index in weight_values:
                    vertex_colors[index] = weight_color(weight_values[index])
                else:
                    vertex_colors[index] = weight_color(
                        obj.skin_binding.weights[index].get(weight_visualization[1], 0.0)
                        if obj.skin_binding is not None else 0.0)
            data[:, :, 6:10] = vertex_colors[vertices[plain]]
        else:
            face_colors[marked] = selection
            data[:, :, 6:10] = face_colors[owner[plain]][:, None, :]
        triangles.append(data.reshape(-1, 10))
    if asset_ids:
        # Only faces that show a picture need coordinates; others keep zeros.
        uvs = np.zeros((len(topology.corners), 2))
        shown = np.flatnonzero(asset_of_face >= 0)
        lengths = topology.counts[shown]
        total = int(lengths.sum())
        if total:
            places = np.repeat(topology.starts[shown] - np.concatenate(([0], np.cumsum(lengths)[:-1])),
                               lengths) + np.arange(total)
            uvs[places] = np.array([uv for index in shown.tolist() for uv in uv_faces[index]],
                                   dtype=np.float64)
        for number, asset_id in enumerate(asset_ids):
            chosen = np.flatnonzero(asset_of_triangle == number)
            if len(chosen):
                data = stream(chosen, 12)
                data[:, :, 6:10] = face_colors[owner[chosen]][:, None, :]
                data[:, :, 10:12] = uvs[corners[chosen]]
                textured.setdefault(asset_id, []).append(data.reshape(-1, 12))


def build_grid_buffer(viewport: ViewportState,
                      line_color=(0.23, 0.27, 0.32, 1.0)) -> tuple[bytes, int]:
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
                colors = ((0.68, 0.29, 0.31, 1.0) if index == 0 else line_color,
                          (0.25, 0.59, 0.40, 1.0) if index == 0 else line_color)
            elif viewport.view_type in ("front", "back"):
                first = ((viewport.target[0] - span, viewport.target[1], viewport.target[2] + offset),
                         (viewport.target[0] + offset, viewport.target[1], viewport.target[2] - span))
                second = ((viewport.target[0] + span, viewport.target[1], viewport.target[2] + offset),
                          (viewport.target[0] + offset, viewport.target[1], viewport.target[2] + span))
                colors = ((0.68, 0.29, 0.31, 1.0) if index == 0 else line_color,
                          (0.32, 0.53, 0.75, 1.0) if index == 0 else line_color)
            else:
                first = ((viewport.target[0], viewport.target[1] - span, viewport.target[2] + offset),
                         (viewport.target[0], viewport.target[1] + offset, viewport.target[2] - span))
                second = ((viewport.target[0], viewport.target[1] + span, viewport.target[2] + offset),
                          (viewport.target[0], viewport.target[1] + offset, viewport.target[2] + span))
                colors = ((0.25, 0.59, 0.40, 1.0) if index == 0 else line_color,
                          (0.32, 0.53, 0.75, 1.0) if index == 0 else line_color)
            put_edge(grid, first[0], second[0], colors[0])
            put_edge(grid, first[1], second[1], colors[1])
    return grid.tobytes(), len(grid) // 7


def build_mesh_buffers(scene: Scene, viewport: ViewportState) -> GpuMeshBuffers:
    """Convenience builder for callers that need a complete per-view snapshot."""
    grid, grid_vertices = build_grid_buffer(viewport)
    return GpuMeshBuffers(grid, grid_vertices, build_mesh_geometry(scene, viewport))


def point_pull(viewport: ViewportState, width: int, height: int, point_size: float) -> float:
    """How far to lift point markers toward the viewer so their own surface does not cut them in half.

    The lift is about one marker wide at any distance; matches ``view_projection``.
    """
    near, far = 0.01, max(100_000.0, viewport.distance * 1000.0)
    if viewport.view_type == "perspective":
        focal_pixels = 0.5 * height / math.tan(math.radians(45.0) * 0.5)
        return 2.0 * near * point_size / focal_pixels
    return 2.0 / (far - near) * point_size * viewport.distance / min(width, height)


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
