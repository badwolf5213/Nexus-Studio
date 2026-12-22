# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded, read-only garment-to-body clearance diagnostics."""

from __future__ import annotations

import heapq
import math
import hashlib
import json
from dataclasses import dataclass, replace
from functools import cached_property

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
    crossing_garment_triangles: tuple[int, ...] = ()
    coplanar_contact_garment_triangles: tuple[int, ...] = ()
    intersecting_garment_vertices: tuple[int, ...] = ()
    crossing_garment_faces: tuple[int, ...] = ()
    coplanar_contact_garment_faces: tuple[int, ...] = ()
    body_qualification: "BodySurfaceQualification | None" = None

    def summary(self) -> dict:
        return {
            "body_id": self.body_id, "garment_id": self.garment_id,
            "threshold": self.threshold, "body_closed_edge_manifold": self.body_closed,
            "body_solid_qualification": (self.body_qualification.status
                                           if self.body_qualification else "not_checked"),
            "body_qualification_reasons": (list(self.body_qualification.reasons)
                                            if self.body_qualification else []),
            "sampled_vertices": self.sampled_vertices,
            "inside_by_parity_candidates": len(self.inside_candidate_vertices),
            "insufficient_clearance_vertices": len(self.insufficient_clearance_vertices),
            "clear_vertices": len(self.clear_vertices),
            "minimum_surface_distance": self.minimum_distance,
            "mean_surface_distance": self.mean_distance,
            "maximum_surface_distance": self.maximum_distance,
            "ray_parity_used": bool(self.body_qualification
                                     and self.body_qualification.status == "suitable"),
            "self_intersections_checked": bool(self.body_qualification
                                                and self.body_qualification.status != "incomplete"),
            "triangle_triangle_intersections_tested": True,
            "confirmed_surface_crossing_triangles": len(self.crossing_garment_triangles),
            "coplanar_contact_or_overlap_triangles": len(self.coplanar_contact_garment_triangles),
            "intersecting_garment_vertices": len(self.intersecting_garment_vertices),
            "confirmed_surface_crossing_faces": len(self.crossing_garment_faces),
        }


@dataclass(frozen=True)
class ClothingFitSample:
    frame: float
    minimum_clearance: float
    mean_clearance: float
    below_threshold_vertices: int
    provisional_inside_vertices: int
    crossing_faces: int
    coplanar_contact_faces: int
    shape_name: str = "Current"
    animation_id: str | None = None


@dataclass(frozen=True)
class ClothingFitBatchReport:
    body_id: str
    garment_id: str
    clip_id: str
    threshold: float
    samples: tuple[ClothingFitSample, ...]
    worst_report: ClothingClearanceReport
    worst_shape_name: str = "Current"
    worst_animation_id: str | None = None

    def summary(self):
        worst = min(self.samples, key=lambda sample: sample.minimum_clearance)
        return {
            "body_id": self.body_id, "garment_id": self.garment_id, "clip_id": self.clip_id,
            "threshold": self.threshold, "sample_count": len(self.samples),
            "worst_frame": worst.frame, "minimum_clearance": worst.minimum_clearance,
            "worst_shape": self.worst_shape_name, "worst_animation_id": self.worst_animation_id,
            "total_below_threshold_samples": sum(item.below_threshold_vertices for item in self.samples),
            "total_provisional_inside_samples": sum(item.provisional_inside_vertices for item in self.samples),
            "total_crossing_face_samples": sum(item.crossing_faces for item in self.samples),
            "discrete_samples_only": True,
        }


def fit_vertex_states(report: ClothingClearanceReport) -> dict[int, str]:
    """Name each garment vertex's clearance state for viewport coloring."""
    states = dict.fromkeys(range(report.sampled_vertices), "clear")
    for state, indices in (("insufficient", report.insufficient_clearance_vertices),
                           ("near", report.inside_candidate_vertices),  # parity labels stay provisional
                           ("crossing", report.intersecting_garment_vertices)):
        for index in indices:
            states[index] = state
    return states


@dataclass(frozen=True)
class ClothingFitComparison:
    """Clearance of the current garment and of a detached proposal, against one body."""

    before: ClothingClearanceReport
    after: ClothingClearanceReport
    worsened_vertices: tuple[int, ...]

    @cached_property
    def proposed_states(self) -> dict[int, str]:
        return fit_vertex_states(self.after)

    @staticmethod
    def _measurements(report: ClothingClearanceReport) -> dict:
        qualified = report.body_qualification is not None and report.body_qualification.status == "suitable"
        return {
            "minimum_distance": report.minimum_distance,
            "mean_distance": report.mean_distance,
            "below_threshold_vertices": len(report.insufficient_clearance_vertices),
            # None means unknown: this body cannot support an inside/outside answer.
            "inside_vertices": len(report.inside_candidate_vertices) if qualified else None,
            "deepest_inside": (max((report.distances[index] for index in report.inside_candidate_vertices),
                                   default=0.0) if qualified else None),
            "crossing_faces": len(report.crossing_garment_faces),
        }

    def summary(self) -> dict:
        return {"threshold": self.before.threshold, "before": self._measurements(self.before),
                "after": self._measurements(self.after), "worsened_vertices": len(self.worsened_vertices)}


@dataclass(frozen=True)
class GeometryFitPreview:
    garment_id: str
    operation: str
    fingerprint: str
    original_vertices: tuple[tuple[float, float, float], ...]
    proposed_vertices: tuple[tuple[float, float, float], ...]
    affected_vertices: tuple[int, ...]
    maximum_displacement: float
    mean_displacement: float
    reference_body_id: str | None = None
    comparison: ClothingFitComparison | None = None
    comparison_unavailable: str = ""
    falloff_vertices: tuple[int, ...] = ()


def _fit_fingerprint(scene: Scene, object_id: str, reference_body_id: str | None = None) -> str:
    obj = scene.objects.get(object_id)
    if obj is None or obj.mesh is None:
        raise SceneError("Choose a garment mesh for fitting")

    def ancestors(item, label):
        found = {}
        parent_id = item.parent_id
        while parent_id is not None and parent_id not in found:
            parent = scene.objects.get(parent_id)
            if parent is None:
                raise SceneError(f"{label} parent transform is unavailable")
            found[parent_id] = parent.to_dict()
            parent_id = parent.parent_id
        return found

    payload = {
        "object": obj.to_dict(), "parents": ancestors(obj, "Garment"),
        "skeleton": (scene.skeletons[obj.skin_binding.skeleton_id].to_dict()
                     if obj.skin_binding else None),
    }
    if reference_body_id is not None:
        reference = scene.objects.get(reference_body_id)
        if reference is None or reference.mesh is None:
            raise SceneError("Reference body is unavailable")
        payload["reference_body"] = reference.to_dict()
        payload["reference_body_parents"] = ancestors(reference, "Reference body")
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode("utf-8")).hexdigest()


def _ensure_rest_fitting(scene: Scene, obj):
    if obj.skin_binding is None:
        return
    rig = scene.skeletons.get(obj.skin_binding.skeleton_id)
    if rig is None:
        raise SceneError("The garment's established skeleton is unavailable")
    if rig.avatar_shape_values or any(
        bone.pose_translation != (0.0, 0.0, 0.0)
        or bone.pose_rotation_degrees != (0.0, 0.0, 0.0)
        for bone in rig.bones
    ):
        raise SceneError("Committed fitting edits require the neutral rest pose with no active avatar shape")


FALLOFF_CURVES = ("smooth", "linear", "hard")


@dataclass(frozen=True)
class _Falloff:
    """Influence spread over the garment surface from the selected vertices."""

    weights: dict[int, float]  # selected vertices are 1.0
    sources: dict[int, int]  # the position group each vertex follows
    groups: list[int]  # vertices sharing a position share a group, so split seams move together


def _surface_falloff(world_points, faces, selected, radius, curve, cancel_event=None) -> _Falloff | None:
    """Weight vertices by distance along garment edges; None keeps the selection-only behavior."""
    if (isinstance(radius, bool) or not isinstance(radius, (int, float))
            or not math.isfinite(radius) or not 0.0 <= radius <= 1000):
        raise SceneError("Falloff radius must be finite and between zero and 1,000 metres")
    if curve not in FALLOFF_CURVES:
        raise SceneError("Choose a smooth, linear, or hard falloff curve")
    if radius == 0:
        return None
    lookup: dict[tuple, int] = {}
    groups = []
    positions = []
    for index, point in enumerate(world_points):
        key = tuple(round(value, 6) for value in point)
        if key not in lookup:
            lookup[key] = len(positions)
            positions.append(point)
        groups.append(lookup[key])
    neighbors = [set() for _ in positions]
    for face_index, face in enumerate(faces):
        if face_index % 256 == 0:
            _check_cancel(cancel_event)
        for left, right in zip(face, face[1:] + face[:1]):
            first, second = groups[left], groups[right]
            if first != second:
                neighbors[first].add(second)
                neighbors[second].add(first)
    distances = {groups[index]: 0.0 for index in selected}
    sources = {group: group for group in distances}
    queue = [(0.0, group) for group in sorted(distances)]
    visited = 0
    while queue:
        distance, group = heapq.heappop(queue)
        if distance > distances[group]:
            continue
        visited += 1
        if visited % 256 == 0:
            _check_cancel(cancel_event)
        for neighbor in sorted(neighbors[group]):
            reached = distance + math.dist(positions[group], positions[neighbor])
            if reached <= radius and reached < distances.get(neighbor, math.inf):
                distances[neighbor] = reached
                sources[neighbor] = sources[group]
                heapq.heappush(queue, (reached, neighbor))

    def weight(distance):
        amount = 1.0 - distance / radius
        if curve == "hard":
            return 1.0
        return amount if curve == "linear" else amount * amount * (3.0 - 2.0 * amount)

    weights = {index: weight(distances[group]) for index, group in enumerate(groups) if group in distances}
    weights = {index: value for index, value in weights.items() if value > 0.0}
    return _Falloff(weights, {index: sources[groups[index]] for index in weights}, groups)


def _world_displacements(matrix, original, proposed, indices) -> list[float]:
    """Measure vertex movement in world metres, independent of the garment's scale."""
    return [math.dist(_transform_point(matrix, original[index]), _transform_point(matrix, proposed[index]))
            for index in indices]


def create_surface_offset_preview(scene: Scene, garment_id: str, vertex_indices,
                                  distance: float, *, falloff_radius: float = 0.0,
                                  falloff_curve: str = "smooth", cancel_event=None,
                                  progress=None) -> GeometryFitPreview:
    """Create a detached world-normal offset preview, committed in neutral rest space only."""
    obj = scene.objects.get(garment_id)
    if obj is None or obj.mesh is None:
        raise SceneError("Choose a garment mesh for fitting")
    if len(obj.mesh.vertices) > MAX_TRANSFER_VERTICES:
        raise SceneError(f"Geometry fitting is bounded to {MAX_TRANSFER_VERTICES:,} garment vertices")
    _ensure_rest_fitting(scene, obj)
    if (isinstance(distance, bool) or not isinstance(distance, (int, float))
            or not math.isfinite(distance) or abs(distance) > 1000):
        raise SceneError("Surface offset must be finite and within 1,000 metres")
    selected = sorted(set(vertex_indices)) if isinstance(vertex_indices, (list, tuple, set)) else []
    if not selected or any(type(index) is not int or not 0 <= index < len(obj.mesh.vertices) for index in selected):
        raise SceneError("Select valid garment vertices before creating a fitting preview")
    from .viewport_render import _world_matrices, _transform_point
    from .skin_transfer import _inverse_affine_matrix
    matrix = _world_matrices(scene)[garment_id]
    inverse = _inverse_affine_matrix(matrix, "Garment world transform")
    world_points = []
    for index, point in enumerate(obj.mesh.vertices):
        if index % 512 == 0:
            _check_cancel(cancel_event)
        world_points.append(_transform_point(matrix, point))
    falloff = _surface_falloff(world_points, obj.mesh.faces, selected, falloff_radius, falloff_curve,
                               cancel_event)
    normals = [[0.0, 0.0, 0.0] for _ in world_points]
    for face_index, face in enumerate(obj.mesh.faces):
        if face_index % 256 == 0:
            _check_cancel(cancel_event)
            if progress is not None:
                progress(face_index, max(1, len(obj.mesh.faces)), "Building world-space surface normals")
        if len(face) < 3:
            continue
        origin = world_points[face[0]]
        for index in range(1, len(face) - 1):
            left, right = world_points[face[index]], world_points[face[index + 1]]
            a = tuple(left[axis] - origin[axis] for axis in range(3))
            b = tuple(right[axis] - origin[axis] for axis in range(3))
            cross = (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
                     a[0] * b[1] - a[1] * b[0])
            for vertex in (face[0], face[index], face[index + 1]):
                normals[vertex] = [normals[vertex][axis] + cross[axis] for axis in range(3)]
    if falloff is not None:
        # Both sides of a split seam need one shared direction, or the offset would open it.
        shared: dict[int, list[float]] = {}
        for index in falloff.weights:
            total = shared.setdefault(falloff.groups[index], [0.0, 0.0, 0.0])
            for axis in range(3):
                total[axis] += normals[index][axis]
        for index in falloff.weights:
            total = shared[falloff.groups[index]]
            # Opposite-facing coincident layers cancel out; they keep their own directions.
            if math.dist(total, (0.0, 0.0, 0.0)) > 1e-6 * math.dist(normals[index], (0.0, 0.0, 0.0)):
                normals[index] = total
    selected_set = set(selected)
    affected = selected if falloff is None else sorted(falloff.weights)
    proposed = list(obj.mesh.vertices)
    for selected_index, index in enumerate(affected):
        if selected_index % 256 == 0:
            _check_cancel(cancel_event)
            if progress is not None:
                progress(selected_index, max(1, len(affected)), "Preparing detached offset positions")
        vector = normals[index]
        magnitude = math.sqrt(sum(value * value for value in vector))
        if magnitude <= 1e-12 or not math.isfinite(magnitude):
            if index not in selected_set:
                continue
            raise SceneError(f"Vertex {index} has no reliable adjacent surface normal")
        amount = float(distance) if falloff is None else float(distance) * falloff.weights[index]
        world_delta = [amount * value / magnitude for value in vector]
        local_delta = tuple(sum(inverse[row][column] * world_delta[column] for column in range(3))
                            for row in range(3))
        proposed[index] = tuple(obj.mesh.vertices[index][axis] + local_delta[axis] for axis in range(3))
    changes = _world_displacements(matrix, obj.mesh.vertices, proposed, affected)
    _check_cancel(cancel_event)
    return GeometryFitPreview(garment_id, "surface_offset", _fit_fingerprint(scene, garment_id),
                              tuple(obj.mesh.vertices), tuple(proposed), tuple(affected),
                              max(changes, default=0.0), sum(changes) / len(changes),
                              falloff_vertices=tuple(sorted(set(affected) - selected_set)))


def create_smooth_fit_preview(scene: Scene, garment_id: str, vertex_indices, *,
                              strength: float = 0.5, iterations: int = 1,
                              preserve_boundary: bool = True, falloff_radius: float = 0.0,
                              falloff_curve: str = "smooth", cancel_event=None,
                              progress=None) -> GeometryFitPreview:
    """Create adjacency-based smoothing preview restricted to selected connected vertices."""
    obj = scene.objects.get(garment_id)
    if obj is None or obj.mesh is None:
        raise SceneError("Choose a garment mesh for fitting")
    if len(obj.mesh.vertices) > MAX_TRANSFER_VERTICES:
        raise SceneError(f"Geometry fitting is bounded to {MAX_TRANSFER_VERTICES:,} garment vertices")
    _ensure_rest_fitting(scene, obj)
    if (isinstance(strength, bool) or not isinstance(strength, (int, float))
            or not math.isfinite(strength) or not 0.0 <= strength <= 1.0
            or type(iterations) is not int or not 1 <= iterations <= 32):
        raise SceneError("Smoothing strength or iteration count is outside its safe range")
    selected = sorted(set(vertex_indices)) if isinstance(vertex_indices, (list, tuple, set)) else []
    if not selected or any(type(index) is not int or not 0 <= index < len(obj.mesh.vertices) for index in selected):
        raise SceneError("Select valid garment vertices before smoothing")
    neighbors = [set() for _ in obj.mesh.vertices]
    for face_index, face in enumerate(obj.mesh.faces):
        if face_index % 256 == 0:
            _check_cancel(cancel_event)
        for left, right in zip(face, face[1:] + face[:1]):
            neighbors[left].add(right)
            neighbors[right].add(left)
    matrix = _world_matrices(scene)[garment_id]
    falloff = _surface_falloff([_transform_point(matrix, point) for point in obj.mesh.vertices],
                               obj.mesh.faces, selected, falloff_radius, falloff_curve, cancel_event)
    region = selected
    region_set = selected_set = set(selected)
    if falloff is not None:
        region = sorted(falloff.weights)
        region_set = set(region)
        # Average over one neighbor per position, shared by both sides of a split seam.
        representative: dict[int, int] = {}
        for index, group in enumerate(falloff.groups):
            representative.setdefault(group, index)
        shared: dict[int, set] = {}
        for index in region:
            shared.setdefault(falloff.groups[index], set()).update(
                representative[falloff.groups[item]] for item in neighbors[index]
                if falloff.groups[item] != falloff.groups[index])
        for index in region:
            neighbors[index] = shared[falloff.groups[index]]
    current = list(obj.mesh.vertices)
    original = list(obj.mesh.vertices)
    for iteration in range(iterations):
        _check_cancel(cancel_event)
        next_vertices = list(current)
        for selected_index, index in enumerate(region):
            if selected_index % 256 == 0 and progress is not None:
                progress(iteration * len(region) + selected_index,
                         iterations * len(region), "Smoothing selected garment region")
            adjacent = sorted(neighbors[index] & region_set)
            if not adjacent or (preserve_boundary and len(adjacent) < 2):
                continue
            average = tuple(sum(current[item][axis] for item in adjacent) / len(adjacent)
                            for axis in range(3))
            blend = strength if falloff is None else strength * falloff.weights[index]
            next_vertices[index] = tuple(current[index][axis] * (1.0 - blend)
                                          + average[axis] * blend for axis in range(3))
        current = next_vertices
    changed = tuple(index for index in region if current[index] != original[index])
    displacement = _world_displacements(matrix, original, current, changed)
    _check_cancel(cancel_event)
    return GeometryFitPreview(garment_id, "smooth", _fit_fingerprint(scene, garment_id),
                              tuple(original), tuple(current), changed, max(displacement, default=0.0),
                              sum(displacement) / len(displacement) if displacement else 0.0,
                              falloff_vertices=tuple(index for index in changed if index not in selected_set))


def create_clearance_fit_preview(scene: Scene, body_id: str, garment_id: str,
                                 vertex_indices, clearance: float, *, falloff_radius: float = 0.0,
                                 falloff_curve: str = "smooth", cancel_event=None,
                                 progress=None, body_surface=None) -> GeometryFitPreview:
    """Move selected outside garment vertices to clearance from a qualified closed body.

    Falloff vertices follow the nearest selected vertex by a reduced amount.

    ``body_surface`` optionally reuses a surface already prepared from this same body.
    """
    body, garment = scene.objects.get(body_id), scene.objects.get(garment_id)
    if body is None or body.mesh is None or garment is None or garment.mesh is None or body_id == garment_id:
        raise SceneError("Choose distinct reference-body and garment meshes")
    if (len(body.mesh.vertices) > MAX_TRANSFER_VERTICES
            or len(garment.mesh.vertices) > MAX_TRANSFER_VERTICES):
        raise SceneError(f"Clearance fitting is bounded to {MAX_TRANSFER_VERTICES:,} vertices per mesh")
    _ensure_rest_fitting(scene, body)
    _ensure_rest_fitting(scene, garment)
    if (isinstance(clearance, bool) or not isinstance(clearance, (int, float))
            or not math.isfinite(clearance) or not 0.0 <= clearance <= 1000):
        raise SceneError("Requested clearance must be finite and between zero and 1,000 metres")
    selected = sorted(set(vertex_indices)) if isinstance(vertex_indices, (list, tuple, set)) else []
    if not selected or any(type(index) is not int or not 0 <= index < len(garment.mesh.vertices)
                           for index in selected):
        raise SceneError("Select valid garment vertices before clearance adjustment")
    from .skin_transfer import _inverse_affine_matrix
    garment_matrix = _world_matrices(scene)[garment_id]
    inverse = _inverse_affine_matrix(garment_matrix, "Garment world transform")
    garment_points = []
    for index, point in enumerate(garment.mesh.vertices):
        if index % 512 == 0:
            _check_cancel(cancel_event)
        garment_points.append(_transform_point(garment_matrix, point))
    falloff = _surface_falloff(garment_points, garment.mesh.faces, selected, falloff_radius,
                               falloff_curve, cancel_event)
    if body_surface is None:
        body_surface = _prepare_body_surface(scene, body_id, cancel_event, progress)
    body_points, tree, qualification = body_surface.points, body_surface.tree, body_surface.qualification
    if qualification.status != "suitable":
        raise SceneError("Automatic clearance direction requires a body that passes solid qualification: "
                         + "; ".join(qualification.reasons[:4]))
    proposed = list(garment.mesh.vertices)
    changed = []
    selected_deltas = {}
    for selected_index, index in enumerate(selected):
        if selected_index % 64 == 0:
            _check_cancel(cancel_event)
            if progress is not None:
                progress(selected_index, max(1, len(selected)), "Measuring selected garment clearance")
        point = garment_points[index]
        triangle, distance, barycentric = tree.nearest(point)
        if triangle is None or barycentric is None:
            raise SceneError("Reference body has no usable surface triangles")
        direction_length = math.sqrt(1.0 + 0.61803398875 ** 2 + 0.41421356237 ** 2)
        direction = (1.0 / direction_length, 0.61803398875 / direction_length,
                     0.41421356237 / direction_length)
        if _ray_hits(tree, point, direction, cancel_event) % 2 == 1:
            raise SceneError(f"Vertex {index} is inside the body; automatic outward direction is not approved")
        if distance + 1e-9 >= clearance:
            continue
        closest = tuple(sum(body_points[triangle[slot]][axis] * barycentric[slot]
                            for slot in range(3)) for axis in range(3))
        direction = tuple(point[axis] - closest[axis] for axis in range(3))
        magnitude = math.sqrt(sum(value * value for value in direction))
        if magnitude <= 1e-12:
            raise SceneError(f"Vertex {index} is at body contact; outward direction is ambiguous")
        delta = tuple(direction[axis] / magnitude * (clearance - distance) for axis in range(3))
        local_delta = tuple(sum(inverse[row][column] * delta[column] for column in range(3))
                            for row in range(3))
        proposed[index] = tuple(garment.mesh.vertices[index][axis] + local_delta[axis]
                                for axis in range(3))
        changed.append(index)
        if falloff is not None:
            selected_deltas.setdefault(falloff.groups[index], local_delta)
    followers = []
    if falloff is not None:
        for index in sorted(set(falloff.weights) - set(selected)):
            local_delta = selected_deltas.get(falloff.sources[index])
            if local_delta is None:
                continue
            proposed[index] = tuple(garment.mesh.vertices[index][axis] + local_delta[axis] * falloff.weights[index]
                                    for axis in range(3))
            followers.append(index)
        changed = sorted(changed + followers)
    displacement = _world_displacements(garment_matrix, garment.mesh.vertices, proposed, changed)
    _check_cancel(cancel_event)
    return GeometryFitPreview(
        garment_id, "clearance_adjustment", _fit_fingerprint(scene, garment_id, body_id),
        tuple(garment.mesh.vertices), tuple(proposed), tuple(changed),
        max(displacement, default=0.0), sum(displacement) / len(displacement) if displacement else 0.0,
        body_id, falloff_vertices=tuple(followers),
    )


def _worsened_vertices(before: ClothingClearanceReport, after: ClothingClearanceReport) -> tuple[int, ...]:
    """Vertices that moved into a worse state, or closer to the body while still short of clearance."""
    def severity(report):
        levels = [0] * report.sampled_vertices
        for level, indices in ((1, report.insufficient_clearance_vertices),
                               (2, report.inside_candidate_vertices),
                               (3, report.intersecting_garment_vertices)):
            for index in indices:
                levels[index] = level
        return levels

    old_levels, new_levels = severity(before), severity(after)
    worsened = []
    for index, (old_level, new_level) in enumerate(zip(old_levels, new_levels)):
        old, new = before.signed_clearances[index], after.signed_clearances[index]
        if old is None or new is None:
            old, new = before.distances[index], after.distances[index]
        if new_level > old_level or (new_level and new_level == old_level and new < old - 1e-7):
            worsened.append(index)
    return tuple(worsened)


def build_clothing_fit_preview(scene: Scene, garment_id: str, operation: str, vertex_indices,
                               value: float = 0.0, *, body_id: str | None = None,
                               threshold: float = 0.005, compare: bool = True,
                               falloff_radius: float = 0.0, falloff_curve: str = "smooth", cancel_event=None,
                               progress=None) -> GeometryFitPreview:
    """Create one detached fitting preview and measure it against the reference body.

    Offset and smoothing previews stay usable without a measurable body; the
    preview then records why its before/after comparison is unavailable.
    """
    if operation not in {"offset", "smooth", "clearance"}:
        raise SceneError("Choose an offset, smoothing, or clearance fitting preview")
    options = {"cancel_event": cancel_event, "progress": progress}
    falloff = {"falloff_radius": falloff_radius, "falloff_curve": falloff_curve}
    surface = None
    if operation == "offset":
        preview = create_surface_offset_preview(scene, garment_id, vertex_indices, value, **falloff, **options)
    elif operation == "smooth":
        preview = create_smooth_fit_preview(scene, garment_id, vertex_indices, strength=0.35,
                                            iterations=2, preserve_boundary=True, **falloff, **options)
    else:
        body = scene.objects.get(body_id)
        if (body is not None and body.mesh is not None and body_id != garment_id
                and len(body.mesh.vertices) <= MAX_TRANSFER_VERTICES):
            surface = _prepare_body_surface(scene, body_id, cancel_event, progress)
        preview = create_clearance_fit_preview(scene, body_id, garment_id, vertex_indices, value,
                                               body_surface=surface, **falloff, **options)
    if not compare:
        return replace(preview, comparison_unavailable="comparison is turned off")
    if body_id is None:
        return replace(preview, comparison_unavailable="choose a reference body different from the garment")
    try:
        before, surface = _measure_clearance(scene, body_id, garment_id, threshold,
                                             body_surface=surface, **options)
        after, _surface = _measure_clearance(scene, body_id, garment_id, threshold, body_surface=surface,
                                             proposed_vertices=preview.proposed_vertices,
                                             unchanged_from=before, **options)
    except SceneError as exc:
        if cancel_event is not None and cancel_event.is_set():
            raise
        return replace(preview, comparison_unavailable=str(exc))
    return replace(preview, reference_body_id=body_id, fingerprint=_fit_fingerprint(scene, garment_id, body_id),
                   comparison=ClothingFitComparison(before, after, _worsened_vertices(before, after)))


def analyze_clothing_fit_animation(scene: Scene, body_id: str, garment_id: str, clip_id: str,
                                   frames, *, threshold: float = 0.005,
                                   cancel_event=None, progress=None) -> ClothingFitBatchReport:
    """Sample a bounded list of animation frames on a detached scene copy.

    The input project is never mutated. Shape parameters already stored on the
    selected skeleton are applied by the native animation deformation path.
    """
    clip = scene.animation_clips.get(clip_id)
    if clip is None:
        raise SceneError("Choose an existing animation clip for fit sampling")
    if not isinstance(frames, (list, tuple)) or not 1 <= len(frames) <= 256:
        raise SceneError("Animation fit sampling requires 1 to 256 explicit frame samples")
    if any(isinstance(frame, bool) or not isinstance(frame, (int, float)) or not math.isfinite(frame)
           or not clip.frame_start <= frame <= clip.frame_end for frame in frames):
        raise SceneError("Sample frames must be finite values inside the selected clip's frame range")
    if len(set(float(frame) for frame in frames)) != len(frames):
        raise SceneError("Animation fit sample frames must be unique")
    sample_scene = Scene.from_dict(scene.to_dict())
    samples = []
    worst = None
    for index, frame in enumerate(frames):
        _check_cancel(cancel_event)
        sample_scene.evaluate_animation_frame(clip_id, float(frame))

        def frame_progress(done, total, phase, sample_index=index):
            if progress is None:
                return
            fraction = done / total if total else 0.0
            progress(sample_index + fraction, len(frames),
                     f"Frame {sample_index + 1}/{len(frames)}: {phase}")

        report = analyze_clothing_clearance(
            sample_scene, body_id, garment_id, threshold=threshold,
            cancel_event=cancel_event, progress=frame_progress,
        )
        samples.append(ClothingFitSample(
            float(frame), report.minimum_distance, report.mean_distance,
            len(report.insufficient_clearance_vertices), len(report.inside_candidate_vertices),
            len(report.crossing_garment_faces), len(report.coplanar_contact_garment_faces),
        ))
        if worst is None or report.minimum_distance < worst.minimum_distance:
            worst = report
        if progress is not None:
            progress(index + 1, len(frames), "Sampling animation frames")
    _check_cancel(cancel_event)
    return ClothingFitBatchReport(body_id, garment_id, clip_id, float(threshold),
                                  tuple(samples), worst)


def analyze_clothing_fit_matrix(scene: Scene, body_id: str, garment_id: str,
                                shape_configs, animation_configs, *, threshold=0.005,
                                maximum_samples=512, cancel_event=None, progress=None):
    """Evaluate bounded, discrete shape/animation combinations on detached scene copies."""
    if body_id == garment_id or body_id not in scene.objects or garment_id not in scene.objects:
        raise SceneError("Choose different existing body and garment meshes")
    if (not isinstance(shape_configs, (list, tuple)) or not 1 <= len(shape_configs) <= 64
            or not isinstance(animation_configs, (list, tuple)) or not animation_configs):
        raise SceneError("Choose 1 to 64 shapes and at least one animation or neutral-pose sample")
    if (isinstance(threshold, bool) or not isinstance(threshold, (int, float))
            or not math.isfinite(threshold) or threshold < 0):
        raise SceneError("Clearance threshold must be a finite non-negative distance")
    total = 0
    normalized_shapes = []
    for config in shape_configs:
        if not isinstance(config, dict) or not isinstance(config.get("name"), str):
            raise SceneError("Every shape sample needs a name and validated values")
        values, sex = config.get("values", {}), config.get("sex", "female")
        if not isinstance(values, dict):
            raise SceneError("Shape sample values must be a mapping")
        from .avatar_shape import validate_shape_values
        try:
            validate_shape_values(values, sex)
        except Exception as exc:
            raise SceneError(f"Invalid shape sample {config['name']}: {exc}") from exc
        normalized_shapes.append((config["name"], dict(values), sex))
    normalized_animations = []
    for config in animation_configs:
        if not isinstance(config, dict):
            raise SceneError("Animation sample configuration is malformed")
        clip_id = config.get("clip_id")
        frames = config.get("frames")
        if clip_id is None:
            if frames not in (None, [], [0], (0,)):
                raise SceneError("Neutral-pose samples do not accept animation frames")
            frames = [0.0]
        else:
            clip = scene.animation_clips.get(clip_id)
            if clip is None or not isinstance(frames, (list, tuple)) or not 1 <= len(frames) <= 256:
                raise SceneError("Each selected animation needs 1 to 256 frame samples")
            if any(isinstance(frame, bool) or not isinstance(frame, (int, float))
                   or not math.isfinite(frame) or not clip.frame_start <= frame <= clip.frame_end
                   for frame in frames):
                raise SceneError("Animation fit frames must be finite and within the clip range")
            if len(set(float(frame) for frame in frames)) != len(frames):
                raise SceneError("Animation fit frames must be unique per clip")
        normalized_animations.append((clip_id, tuple(float(frame) for frame in frames)))
        total += len(frames)
    total *= len(normalized_shapes)
    if type(maximum_samples) is not int or maximum_samples < 1 or total > min(512, maximum_samples):
        raise SceneError("Shape and animation matrix exceeds the bounded 512-sample limit; increase the frame interval")
    body = scene.objects[body_id]
    garment = scene.objects[garment_id]
    rig_ids = {obj.skin_binding.skeleton_id for obj in (body, garment) if obj.skin_binding is not None}
    if len(rig_ids) > 1:
        raise SceneError("Body and garment must use the same established skeleton for shape sampling")
    skeleton_id = next(iter(rig_ids), None)
    if any(values for _name, values, _sex in normalized_shapes):
        if (skeleton_id is None or body.skin_binding is None or garment.skin_binding is None
                or body.skin_binding.skeleton_id != garment.skin_binding.skeleton_id):
            raise SceneError("Shape deformation requires both meshes to use the same established skeleton")
    for clip_id, _frames in normalized_animations:
        if clip_id is None:
            continue
        clip_skeletons = {curve.skeleton_id for curve in scene.animation_clips[clip_id].curves}
        if (body.skin_binding is None or garment.skin_binding is None
                or body.skin_binding.skeleton_id != garment.skin_binding.skeleton_id
                or body.skin_binding.skeleton_id not in clip_skeletons):
            raise SceneError("Animation fit sampling requires body and garment bound to a skeleton used by the clip")
    samples = []
    worst_report = None
    worst_shape = ""
    worst_animation = None
    done = 0
    for shape_name, values, sex in normalized_shapes:
        _check_cancel(cancel_event)
        shaped = Scene.from_dict(scene.to_dict())
        if skeleton_id is not None:
            rig = shaped.skeletons[skeleton_id]
            for bone in rig.bones:
                bone.pose_translation = (0.0, 0.0, 0.0)
                bone.pose_rotation_degrees = (0.0, 0.0, 0.0)
            shaped.set_avatar_shape(skeleton_id, values, sex)
        shaped_data = shaped.to_dict()
        for clip_id, frames in normalized_animations:
            for frame in frames:
                _check_cancel(cancel_event)
                sample_scene = Scene.from_dict(shaped_data)
                if clip_id is not None:
                    sample_scene.evaluate_animation_frame(clip_id, frame)

                def sample_progress(sample_done, sample_total, phase, sample_index=done):
                    if progress is not None:
                        fraction = sample_done / sample_total if sample_total else 0.0
                        progress(sample_index + fraction, total,
                                 f"{shape_name}: {clip_id or 'neutral'} frame {frame:g}: {phase}")

                report = analyze_clothing_clearance(
                    sample_scene, body_id, garment_id, threshold=threshold,
                    cancel_event=cancel_event, progress=sample_progress,
                )
                samples.append(ClothingFitSample(
                    frame, report.minimum_distance, report.mean_distance,
                    len(report.insufficient_clearance_vertices), len(report.inside_candidate_vertices),
                    len(report.crossing_garment_faces), len(report.coplanar_contact_garment_faces),
                    shape_name, clip_id,
                ))
                if worst_report is None or report.minimum_distance < worst_report.minimum_distance:
                    worst_report, worst_shape, worst_animation = report, shape_name, clip_id
                done += 1
                if progress is not None:
                    progress(done, total, f"{shape_name}: {clip_id or 'neutral'} frame {frame:g}")
    _check_cancel(cancel_event)
    return ClothingFitBatchReport(body_id, garment_id, "matrix", float(threshold), tuple(samples),
                                  worst_report, worst_shape, worst_animation)


def _sub(a, b):
    return tuple(a[axis] - b[axis] for axis in range(3))


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _dot(a, b):
    return sum(a[axis] * b[axis] for axis in range(3))


def _triangles_relation(first, second, tolerance):
    """Conservative triangle SAT classification: crossing, coplanar, contact, none."""
    edges_a = [_sub(first[(i + 1) % 3], first[i]) for i in range(3)]
    edges_b = [_sub(second[(i + 1) % 3], second[i]) for i in range(3)]
    normal_a, normal_b = _cross(edges_a[0], _sub(first[2], first[0])), \
        _cross(edges_b[0], _sub(second[2], second[0]))
    length_a = math.sqrt(_dot(normal_a, normal_a))
    length_b = math.sqrt(_dot(normal_b, normal_b))
    if length_a <= tolerance * tolerance or length_b <= tolerance * tolerance:
        return "none"
    axes = [normal_a, normal_b]
    axes.extend(_cross(edge_a, edge_b) for edge_a in edges_a for edge_b in edges_b)
    axes.extend(_cross(normal_a, edge) for edge in edges_a)
    axes.extend(_cross(normal_b, edge) for edge in edges_b)
    scale = max(1.0, *(abs(value) for point in (*first, *second) for value in point))
    epsilon = max(tolerance, scale * 1e-10)
    for axis in axes:
        magnitude = math.sqrt(_dot(axis, axis))
        if magnitude <= 1e-18:
            continue
        a_projection = [_dot(point, axis) for point in first]
        b_projection = [_dot(point, axis) for point in second]
        margin = epsilon * magnitude
        if max(a_projection) < min(b_projection) - margin or \
                max(b_projection) < min(a_projection) - margin:
            return "none"
    plane_distance = max(abs(_dot(normal_a, _sub(point, first[0]))) / length_a
                         for point in second)
    parallel = _dot(normal_a, normal_b) ** 2 >= (1.0 - 1e-8) * length_a ** 2 * length_b ** 2
    if parallel and plane_distance <= epsilon:
        return "coplanar"
    sides_a = [_dot(normal_a, _sub(point, first[0])) / length_a for point in second]
    sides_b = [_dot(normal_b, _sub(point, second[0])) / length_b for point in first]
    straddles_a = min(sides_a) < -epsilon and max(sides_a) > epsilon
    straddles_b = min(sides_b) < -epsilon and max(sides_b) > epsilon
    return "crossing" if straddles_a and straddles_b else "contact"


def _triangle_bounds(points):
    return (tuple(min(point[axis] for point in points) for axis in range(3)),
            tuple(max(point[axis] for point in points) for axis in range(3)))


def _watertight(mesh) -> bool:
    edge_use: dict[tuple[int, int], int] = {}
    for face in mesh.faces:
        for first, second in zip(face, face[1:] + face[:1]):
            edge = (min(first, second), max(first, second))
            edge_use[edge] = edge_use.get(edge, 0) + 1
    return bool(edge_use) and all(count == 2 for count in edge_use.values())


@dataclass(frozen=True)
class BodySurfaceQualification:
    status: str
    reasons: tuple[str, ...]
    boundary_edges: int
    nonmanifold_edges: int
    inconsistent_edges: int
    degenerate_triangles: int
    duplicate_faces: int
    self_intersection_pairs: int
    coplanar_overlap_pairs: int
    disconnected_shells: int
    triangles_checked: int
    candidate_pairs_checked: int


def qualify_body_surface(points, faces, *, cancel_event=None, progress=None,
                         triangle_limit=250_000, candidate_limit=5_000_000):
    """Conservatively qualify a triangle mesh before trusting parity results."""
    triangle_count = sum(max(0, len(face) - 2) for face in faces)
    if triangle_count > triangle_limit:
        return BodySurfaceQualification(
            "incomplete", (f"self-intersection qualification is bounded to {triangle_limit:,} triangles",),
            0, 0, 0, 0, 0, 0, 0, 0, triangle_count, 0,
        )
    edge_uses: dict[tuple[int, int], list[tuple[int, int]]] = {}
    face_neighbors = [set() for _ in faces]
    duplicate_keys = set()
    duplicate_faces = 0
    for face_index, face in enumerate(faces):
        _check_cancel(cancel_event)
        key = tuple(sorted(face))
        if key in duplicate_keys:
            duplicate_faces += 1
        duplicate_keys.add(key)
        for first, second in zip(face, face[1:] + face[:1]):
            edge = (min(first, second), max(first, second))
            direction = 1 if first < second else -1
            edge_uses.setdefault(edge, []).append((face_index, direction))
    boundary_edges = sum(len(uses) == 1 for uses in edge_uses.values())
    nonmanifold_edges = sum(len(uses) > 2 for uses in edge_uses.values())
    inconsistent_edges = 0
    for uses in edge_uses.values():
        if len(uses) == 2:
            inconsistent_edges += uses[0][1] == uses[1][1]
            face_neighbors[uses[0][0]].add(uses[1][0])
            face_neighbors[uses[1][0]].add(uses[0][0])
    components = 0
    visited = set()
    for face_index in range(len(faces)):
        if face_index in visited:
            continue
        components += 1
        stack = [face_index]
        visited.add(face_index)
        while stack:
            current = stack.pop()
            for neighbor in face_neighbors[current]:
                if neighbor not in visited:
                    visited.add(neighbor)
                    stack.append(neighbor)

    tree = _TriangleTree(points, faces, cancel_event=cancel_event)
    degenerate = 0
    for indices in tree.triangles:
        a, b, c = (points[index] for index in indices)
        normal = _cross(_sub(b, a), _sub(c, a))
        degenerate += _dot(normal, normal) <= 1e-24
    self_intersections = 0
    coplanar_overlaps = 0
    candidate_pairs = 0
    for triangle_id, indices in enumerate(tree.triangles):
        if triangle_id % 64 == 0:
            _check_cancel(cancel_event)
            if progress is not None:
                progress(triangle_id, max(1, len(tree.triangles)), "Qualifying body self-intersections")
        triangle = tuple(points[index] for index in indices)
        low, high = _triangle_bounds(triangle)
        for other_id in tree.overlapping_triangles(low, high, 1e-9, cancel_event):
            if other_id <= triangle_id:
                continue
            other_indices = tree.triangles[other_id]
            if set(indices).intersection(other_indices):
                continue  # normal face adjacency / shared edge contact
            candidate_pairs += 1
            if candidate_pairs > candidate_limit:
                return BodySurfaceQualification(
                    "incomplete", (f"self-intersection pass exceeded {candidate_limit:,} candidate pairs",),
                    boundary_edges, nonmanifold_edges, inconsistent_edges, degenerate,
                    duplicate_faces, self_intersections, coplanar_overlaps, components,
                    len(tree.triangles), candidate_pairs,
                )
            relation = _triangles_relation(triangle, tuple(points[index] for index in other_indices), 1e-9)
            if relation in {"crossing", "contact"}:
                self_intersections += 1
            elif relation == "coplanar":
                coplanar_overlaps += 1
    reasons = []
    if boundary_edges:
        reasons.append(f"{boundary_edges} open boundary edges")
    if nonmanifold_edges:
        reasons.append(f"{nonmanifold_edges} nonmanifold edges")
    if inconsistent_edges:
        reasons.append(f"{inconsistent_edges} inconsistently oriented shared edges")
    if degenerate:
        reasons.append(f"{degenerate} degenerate triangles")
    if duplicate_faces:
        reasons.append(f"{duplicate_faces} duplicate faces")
    if self_intersections:
        reasons.append(f"{self_intersections} nonadjacent triangle crossings or contacts")
    if coplanar_overlaps:
        reasons.append(f"{coplanar_overlaps} nonadjacent coplanar overlaps")
    if components != 1:
        reasons.append(f"{components} disconnected shells; nested-shell behavior is ambiguous")
    status = "suitable" if not reasons else "unsuitable"
    if progress is not None:
        progress(len(tree.triangles), max(1, len(tree.triangles)), "Body qualification complete")
    return BodySurfaceQualification(
        status, tuple(reasons), boundary_edges, nonmanifold_edges, inconsistent_edges,
        degenerate, duplicate_faces, self_intersections, coplanar_overlaps, components,
        len(tree.triangles), candidate_pairs,
    )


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


@dataclass(frozen=True)
class _BodySurface:
    """World-space body data shared by the measurements of one fitting job."""

    points: list
    tree: _TriangleTree
    qualification: BodySurfaceQualification


def _prepare_body_surface(scene: Scene, body_id: str, cancel_event=None, progress=None) -> _BodySurface:
    body = scene.objects[body_id]
    matrix = _world_matrices(scene)[body_id]
    points = []
    for index, point in enumerate(body.mesh.vertices):
        if index % 512 == 0:
            _check_cancel(cancel_event)
        points.append(_transform_point(matrix, point))
    if any(not math.isfinite(value) for point in points for value in point):
        raise SceneError("Fit diagnostics found a nonfinite object transform")
    tree = _TriangleTree(points, body.mesh.faces, cancel_event=cancel_event)
    if tree.root is None:
        raise SceneError("Body mesh has no usable triangles")
    qualification = qualify_body_surface(points, body.mesh.faces, cancel_event=cancel_event, progress=progress)
    return _BodySurface(points, tree, qualification)


def analyze_clothing_clearance(scene: Scene, body_id: str, garment_id: str, *,
                               threshold: float = 0.005, cancel_event=None,
                               progress=None) -> ClothingClearanceReport:
    """Measure garment-vertex distances to body triangles at the current evaluated pose.

    Ray-parity inside candidates are reported only when every body edge has two
    incident faces. This is a topology check, not a self-intersection proof;
    candidates are provisional. The algorithm samples garment vertices, not
    triangle/triangle intersections or continuous animation between states.
    """
    report, _surface = _measure_clearance(scene, body_id, garment_id, threshold,
                                          cancel_event=cancel_event, progress=progress)
    return report


def _measure_clearance(scene: Scene, body_id: str, garment_id: str, threshold: float, *,
                       cancel_event=None, progress=None, body_surface: _BodySurface | None = None,
                       proposed_vertices=None, unchanged_from: ClothingClearanceReport | None = None):
    """Measure the garment, or detached proposed local vertices, and return (report, body surface).

    ``unchanged_from`` is this garment's current report. Vertices and triangles
    that the proposal leaves in place copy their results from it.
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
    local_vertices = garment.mesh.vertices if proposed_vertices is None else proposed_vertices
    garment_points = [_transform_point(matrices[garment_id], point) for point in local_vertices]
    if any(not math.isfinite(value) for point in garment_points for value in point):
        raise SceneError("Fit diagnostics found a nonfinite object transform")
    if body_surface is None:
        body_surface = _prepare_body_surface(scene, body_id, cancel_event, progress)
    body_points, tree, qualification = body_surface.points, body_surface.tree, body_surface.qualification
    unchanged = ([tuple(old) == tuple(new) for old, new in zip(garment.mesh.vertices, local_vertices)]
                 if unchanged_from is not None else [False] * len(garment_points))
    previous_inside = set(unchanged_from.inside_candidate_vertices) if unchanged_from is not None else set()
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
        if unchanged[index]:
            distance, inside = unchanged_from.distances[index], index in previous_inside
        else:
            _triangle, distance, _barycentric = tree.nearest(point)
            if not math.isfinite(distance):
                raise SceneError(f"Could not measure garment vertex {index}")
            inside = (qualification.status == "suitable"
                      and _ray_hits(tree, point, direction, cancel_event) % 2 == 1)
        distances.append(distance)
        signed.append(-distance if inside else distance if qualification.status == "suitable" else None)
        if inside:
            penetrating.append(index)
        elif distance + 1e-9 < threshold:  # same rounding tolerance as the clearance adjustment
            insufficient.append(index)
        else:
            clear.append(index)
    body_triangles = tree
    garment_triangles = _TriangleTree(garment_points, garment.mesh.faces, cancel_event=cancel_event)
    crossing_triangles: set[int] = set()
    coplanar_triangles: set[int] = set()
    contact_triangles: set[int] = set()
    crossing_vertices: set[int] = set()
    crossing_faces: set[int] = set()
    coplanar_faces: set[int] = set()
    candidate_pairs = 0
    pair_limit = 5_000_000
    epsilon = max(1e-9, min(float(threshold) * 1e-4, 1e-6))
    previous_crossing = set(unchanged_from.crossing_garment_triangles) if unchanged_from is not None else set()
    previous_coplanar = (set(unchanged_from.coplanar_contact_garment_triangles)
                         if unchanged_from is not None else set())
    triangle_to_face = []
    for face_index, face in enumerate(garment.mesh.faces):
        triangle_to_face.extend([face_index] * max(0, len(face) - 2))
    for garment_triangle_id, indices in enumerate(garment_triangles.triangles):
        if garment_triangle_id % 64 == 0:
            _check_cancel(cancel_event)
            if progress is not None:
                progress(garment_triangle_id, max(1, len(garment_triangles.triangles)),
                         "Checking triangle surface crossings")
        if all(unchanged[index] for index in indices):
            if garment_triangle_id in previous_crossing:
                crossing_triangles.add(garment_triangle_id)
                crossing_faces.add(triangle_to_face[garment_triangle_id])
                crossing_vertices.update(indices)
            if garment_triangle_id in previous_coplanar:
                coplanar_triangles.add(garment_triangle_id)
                coplanar_faces.add(triangle_to_face[garment_triangle_id])
                crossing_vertices.update(indices)
            continue
        tri = tuple(garment_points[index] for index in indices)
        low, high = _triangle_bounds(tri)
        for body_triangle_id in body_triangles.overlapping_triangles(low, high, epsilon, cancel_event):
            candidate_pairs += 1
            if candidate_pairs > pair_limit:
                raise SceneError(
                    f"Triangle diagnostics exceeded the bounded {pair_limit:,} candidate-pair limit; "
                    "reduce mesh density or inspect the garments separately"
                )
            if candidate_pairs % 2048 == 0:
                _check_cancel(cancel_event)
            body_indices = body_triangles.triangles[body_triangle_id]
            body_tri = tuple(body_points[index] for index in body_indices)
            relation = _triangles_relation(tri, body_tri, epsilon)
            if relation == "crossing":
                crossing_triangles.add(garment_triangle_id)
                crossing_faces.add(triangle_to_face[garment_triangle_id])
                crossing_vertices.update(indices)
            elif relation == "coplanar":
                coplanar_triangles.add(garment_triangle_id)
                coplanar_faces.add(triangle_to_face[garment_triangle_id])
                crossing_vertices.update(indices)
            elif relation == "contact":
                contact_triangles.add(garment_triangle_id)
    # Keep contact separate from a confirmed crossing/coplanar overlap. Existing
    # unsigned distances remain useful for open and self-intersecting bodies.
    _check_cancel(cancel_event)
    if progress is not None:
        progress(total, total, "Clearance report complete")
    report = ClothingClearanceReport(
        body_id, garment_id, float(threshold), body_closed, total,
        tuple(penetrating), tuple(insufficient), tuple(clear), tuple(distances), tuple(signed),
        min(distances), sum(distances) / total, max(distances),
        tuple(sorted(crossing_triangles)), tuple(sorted(coplanar_triangles)),
        tuple(sorted(crossing_vertices)), tuple(sorted(crossing_faces)), tuple(sorted(coplanar_faces)),
        qualification,
    )
    return report, body_surface
