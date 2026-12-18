# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded, read-only garment-to-body clearance diagnostics."""

from __future__ import annotations

import math
from dataclasses import dataclass

from .scene import Scene, SceneError
from .skin_transfer import MAX_TRANSFER_VERTICES, _TriangleTree, _check_cancel
from .viewport_render import _transform_point, _world_matrices


@dataclass(frozen=True)
class ClothingClearanceReport:
    body_id: str
    garment_id: str
    threshold: float
    body_closed: bool
    sampled_vertices: int
    inside_candidate_vertices: tuple[int, ...]
    insufficient_clearance_vertices: tuple[int, ...]
    clear_vertices: tuple[int, ...]
    distances: tuple[float, ...]
    signed_clearances: tuple[float | None, ...]
    minimum_distance: float
    mean_distance: float
    maximum_distance: float

    def summary(self) -> dict:
        return {
            "body_id": self.body_id, "garment_id": self.garment_id,
            "threshold": self.threshold, "body_closed_edge_manifold": self.body_closed,
            "sampled_vertices": self.sampled_vertices,
            "inside_by_parity_candidates": len(self.inside_candidate_vertices),
            "insufficient_clearance_vertices": len(self.insufficient_clearance_vertices),
            "clear_vertices": len(self.clear_vertices),
            "minimum_surface_distance": self.minimum_distance,
            "mean_surface_distance": self.mean_distance,
            "maximum_surface_distance": self.maximum_distance,
            "ray_parity_used": self.body_closed,
            "self_intersections_checked": False,
            "triangle_triangle_intersections_tested": False,
        }


def _watertight(mesh) -> bool:
    edge_use: dict[tuple[int, int], int] = {}
    for face in mesh.faces:
        for first, second in zip(face, face[1:] + face[:1]):
            edge = (min(first, second), max(first, second))
            edge_use[edge] = edge_use.get(edge, 0) + 1
    return bool(edge_use) and all(count == 2 for count in edge_use.values())


def _ray_hits(tree: _TriangleTree, origin, direction, cancel_event=None) -> int:
    """Count unique positive ray/triangle hits through the tree's AABB hierarchy."""
    hits: list[float] = []
    visited = 0

    def box_hit(low, high):
        near, far = 0.0, float("inf")
        for axis in range(3):
            if abs(direction[axis]) < 1e-14:
                if origin[axis] < low[axis] or origin[axis] > high[axis]:
                    return False
                continue
            first = (low[axis] - origin[axis]) / direction[axis]
            second = (high[axis] - origin[axis]) / direction[axis]
            near = max(near, min(first, second))
            far = min(far, max(first, second))
            if far < near:
                return False
        return far > 1e-10

    def visit(node):
        nonlocal visited
        visited += 1
        if visited % 64 == 0:
            _check_cancel(cancel_event)
        if node is None or not box_hit(node[0], node[1]):
            return
        ids, left, right = node[2:]
        if ids is None:
            visit(left)
            visit(right)
            return
        for triangle_id in ids:
            if triangle_id % 128 == 0:
                _check_cancel(cancel_event)
            indices = tree.triangles[triangle_id]
            a, b, c = (tree.points[index] for index in indices)
            edge1 = tuple(b[i] - a[i] for i in range(3))
            edge2 = tuple(c[i] - a[i] for i in range(3))
            h = (direction[1] * edge2[2] - direction[2] * edge2[1],
                 direction[2] * edge2[0] - direction[0] * edge2[2],
                 direction[0] * edge2[1] - direction[1] * edge2[0])
            determinant = sum(edge1[i] * h[i] for i in range(3))
            if abs(determinant) < 1e-12:
                continue
            inv = 1.0 / determinant
            s = tuple(origin[i] - a[i] for i in range(3))
            u = inv * sum(s[i] * h[i] for i in range(3))
            if u < -1e-10 or u > 1.0 + 1e-10:
                continue
            q = (s[1] * edge1[2] - s[2] * edge1[1],
                 s[2] * edge1[0] - s[0] * edge1[2],
                 s[0] * edge1[1] - s[1] * edge1[0])
            v = inv * sum(direction[i] * q[i] for i in range(3))
            if v < -1e-10 or u + v > 1.0 + 1e-10:
                continue
            distance = inv * sum(edge2[i] * q[i] for i in range(3))
            if distance > 1e-10:
                hits.append(distance)

    visit(tree.root)
    hits.sort()
    unique = []
    for distance in hits:
        if not unique or abs(distance - unique[-1]) > max(1e-8, abs(distance) * 1e-8):
            unique.append(distance)
    return len(unique)


def analyze_clothing_clearance(scene: Scene, body_id: str, garment_id: str, *,
                               threshold: float = 0.005, cancel_event=None,
                               progress=None) -> ClothingClearanceReport:
    """Measure garment-vertex distances to body triangles at the current evaluated pose.

    Ray-parity inside candidates are reported only when every body edge has two
    incident faces. This is a topology check, not a self-intersection proof;
    candidates are provisional. The algorithm samples garment vertices, not
    triangle/triangle intersections or continuous animation between states.
    """
    if body_id == garment_id:
        raise SceneError("Choose different body and garment meshes")
    body, garment = scene.objects.get(body_id), scene.objects.get(garment_id)
    if (body is None or garment is None or body.mesh is None or garment.mesh is None
            or not body.mesh.faces or not garment.mesh.vertices):
        raise SceneError("Fit diagnostics require a triangulatable body and a garment mesh")
    if (isinstance(threshold, bool) or not isinstance(threshold, (int, float))
            or not math.isfinite(threshold) or not 0 <= threshold <= 1000):
        raise SceneError("Clearance threshold must be finite and from 0 to 1000 meters")
    if len(garment.mesh.vertices) > MAX_TRANSFER_VERTICES:
        raise SceneError(f"Fit diagnostics are limited to {MAX_TRANSFER_VERTICES:,} garment vertices")
    matrices = _world_matrices(scene)
    body_points = [_transform_point(matrices[body_id], point) for point in body.mesh.vertices]
    garment_points = [_transform_point(matrices[garment_id], point) for point in garment.mesh.vertices]
    if any(not math.isfinite(value) for point in (*body_points, *garment_points) for value in point):
        raise SceneError("Fit diagnostics found a nonfinite object transform")
    tree = _TriangleTree(body_points, body.mesh.faces, cancel_event=cancel_event)
    if tree.root is None:
        raise SceneError("Body mesh has no usable triangles")
    body_closed = _watertight(body.mesh)
    direction_length = math.sqrt(1.0 + 0.61803398875 ** 2 + 0.41421356237 ** 2)
    direction = (1.0 / direction_length, 0.61803398875 / direction_length,
                 0.41421356237 / direction_length)
    distances, signed = [], []
    penetrating, insufficient, clear = [], [], []
    total = len(garment_points)
    for index, point in enumerate(garment_points):
        if index % 64 == 0:
            _check_cancel(cancel_event)
            if progress is not None:
                progress(index, total, "Measuring garment vertex clearance")
        _triangle, distance, _barycentric = tree.nearest(point)
        if not math.isfinite(distance):
            raise SceneError(f"Could not measure garment vertex {index}")
        distances.append(distance)
        inside = body_closed and (_ray_hits(tree, point, direction, cancel_event) % 2 == 1)
        signed.append(-distance if inside else distance if body_closed else None)
        if inside:
            penetrating.append(index)
        elif distance < threshold:
            insufficient.append(index)
        else:
            clear.append(index)
    _check_cancel(cancel_event)
    if progress is not None:
        progress(total, total, "Clearance report complete")
    return ClothingClearanceReport(
        body_id, garment_id, float(threshold), body_closed, total,
        tuple(penetrating), tuple(insufficient), tuple(clear), tuple(distances), tuple(signed),
        min(distances), sum(distances) / total, max(distances),
    )
