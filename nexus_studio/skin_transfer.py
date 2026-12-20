# SPDX-License-Identifier: GPL-2.0-or-later
"""Non-destructive, same-skeleton skin-weight transfer previews."""

from __future__ import annotations

import hashlib
import json
import math
import copy
from dataclasses import dataclass
from typing import Any

from .rigging import SkinBinding, RiggingError, _inverse_affine_matrix, deformed_vertices
from .scene import Scene, SceneError
from .viewport_render import _transform_point, _world_matrices


MAX_TRANSFER_VERTICES = 500_000
MAX_TRANSFER_TRIANGLES = 1_000_000
MAX_TRANSFER_INFLUENCES = 2_000_000
MAX_TRANSFER_DISTANCE = 100_000.0


@dataclass(frozen=True)
class WeightTransferPreview:
    source_id: str
    target_id: str
    skeleton_id: str
    method: str
    policy: str
    fingerprint: str
    vertex_weights: dict[int, dict[str, float]]
    distances: tuple[float, ...]
    unmatched_vertices: tuple[int, ...]
    min_distance: float | None
    mean_distance: float | None
    max_distance: float | None
    affected_vertices: int
    influence_limit: int
    over_influence_vertices: int
    maximum_distance: float
    blend_amount: float
    selected_vertices: tuple[int, ...] | None
    exact_correspondence: tuple[int, ...] | None
    locked_bone_ids: tuple[str, ...]
    deformation_max: float
    deformation_mean: float
    deformation_rms: float
    creates_binding: bool = False
    proposed_vertices: tuple[tuple[float, float, float], ...] = ()
    binding_matrix: tuple[tuple[float, ...], ...] | None = None
    correspondence_report: dict[str, Any] | None = None
    controller_geometry_transfer: bool = False

    def report(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id, "target_id": self.target_id,
            "skeleton_id": self.skeleton_id, "method": self.method, "policy": self.policy,
            "fingerprint": self.fingerprint, "affected_vertices": self.affected_vertices,
            "unmatched_vertices": len(self.unmatched_vertices),
            "minimum_distance": self.min_distance, "mean_distance": self.mean_distance,
            "maximum_distance": self.max_distance, "influence_limit": self.influence_limit,
            "over_influence_vertices": self.over_influence_vertices,
            "deformation_max": self.deformation_max, "deformation_mean": self.deformation_mean,
            "deformation_rms": self.deformation_rms,
            **({"correspondence": copy.deepcopy(self.correspondence_report)}
               if self.correspondence_report is not None else {}),
        }


def _matrix_product(a, b):
    return tuple(tuple(sum(a[row][k] * b[k][column] for k in range(4))
                       for column in range(4)) for row in range(4))


def _identity_matrix():
    return ((1.0, 0.0, 0.0, 0.0), (0.0, 1.0, 0.0, 0.0),
            (0.0, 0.0, 1.0, 0.0), (0.0, 0.0, 0.0, 1.0))


def _fit_rigid_correspondence(source_points, target_points):
    """Deterministically fit source-local -> target-local proper rigid transform."""
    if len(source_points) != len(target_points) or len(source_points) < 3:
        raise SceneError("Exact controller transfer requires equal vertex counts and three non-collinear vertices")
    try:
        import numpy as np
    except ImportError as exc:
        raise SceneError("NumPy is required to verify exact controller geometry correspondence") from exc
    try:
        source = np.asarray(source_points, dtype=np.float64)
        target = np.asarray(target_points, dtype=np.float64)
        source_center, target_center = source.mean(axis=0), target.mean(axis=0)
        covariance = (source - source_center).T @ (target - target_center)
        left, _singular, right = np.linalg.svd(covariance)
    except (ValueError, np.linalg.LinAlgError) as exc:
        raise SceneError("Exact rigid correspondence could not be evaluated safely") from exc
    rotation_array = right.T @ np.diag((1.0, 1.0, np.linalg.det(right.T @ left.T))) @ left.T
    if abs(float(np.linalg.det(rotation_array)) - 1.0) > 1e-8:
        raise SceneError("Geometry correspondence requires reflection or a non-rigid transform; transfer is blocked")
    translation = target_center - rotation_array @ source_center
    rotation = tuple(tuple(float(rotation_array[row, column]) for column in range(3))
                     for row in range(3))
    translation = tuple(float(value) for value in translation)
    matrix = tuple(tuple(rotation[row]) + (translation[row],) for row in range(3)) + (
        (0.0, 0.0, 0.0, 1.0),)
    return matrix


def _verify_polygon_partition(source_faces, target_faces, *, cancel_event=None):
    """Verify a triangular controller geometry is a triangulation of target polygons."""
    if not source_faces or not target_faces or any(len(face) != 3 for face in source_faces):
        raise SceneError("Exact controller transfer requires triangular controller geometry and target polygons")
    vertex_faces: dict[int, set[int]] = {}
    for face_index, face in enumerate(target_faces):
        for vertex_index in face:
            vertex_faces.setdefault(vertex_index, set()).add(face_index)
    counts = [0] * len(target_faces)
    seen = set()
    for triangle_index, triangle in enumerate(source_faces):
        if triangle_index % 512 == 0:
            _check_cancel(cancel_event)
        key = tuple(sorted(triangle))
        if key in seen:
            raise SceneError("Controller geometry contains duplicate triangles; topology correspondence is ambiguous")
        seen.add(key)
        candidates = (vertex_faces.get(triangle[0], set()) & vertex_faces.get(triangle[1], set())
                      & vertex_faces.get(triangle[2], set()))
        if len(candidates) != 1:
            raise SceneError("Controller triangles do not map uniquely to Blender polygon topology")
        counts[next(iter(candidates))] += 1
    if any(count != len(face) - 2 for count, face in zip(counts, target_faces)):
        raise SceneError("Controller triangulation does not preserve Blender polygon boundaries")


def preview_collada_geometry_transfer(scene: Scene, source_id: str, target_id: str, *,
                                      tolerance: float = 1e-5,
                                      cancel_event=None) -> WeightTransferPreview:
    """Preview a DAE controller bind for proven, ordered matching Blender geometry.

    This route is deliberately limited to identity world transforms, an explicitly
    approved COLLADA controller, and a clean unbound Blender mesh. It does not use
    or approve any detached Blender group-map candidate.
    """
    if not math.isfinite(tolerance) or not 0 < tolerance <= 1e-3:
        raise SceneError("Controller correspondence tolerance must be finite and at most 0.001 m")
    source, target = scene.objects.get(source_id), scene.objects.get(target_id)
    if source is None or target is None or source.mesh is None or target.mesh is None:
        raise SceneError("Choose a COLLADA controller mesh and a Blender mesh")
    if (target.skin_binding is not None or target.unresolved_skin is not None
            or target.collada_skin_controller is not None):
        raise SceneError("Target must be an unbound Blender mesh without unresolved imported weight maps")
    controller, source_binding = source.collada_skin_controller, source.skin_binding
    if controller is None or source_binding is None or source.unresolved_skin is None:
        raise SceneError("Source must be an explicitly approved COLLADA skin controller")
    from .collada_export import _collada_controller_review_approved
    if not _collada_controller_review_approved(scene, source):
        raise SceneError("Review and approve the DAE controller's own geometry binding first")
    if source_binding.skeleton_id not in scene.skeletons:
        raise SceneError("Approved controller skeleton is missing")
    rig = scene.skeletons[source_binding.skeleton_id]
    by_name = {bone.name: bone.id for bone in rig.bones}
    palette_ids = [by_name.get(name) for name in controller.joint_names]
    if (len(palette_ids) != len(controller.joint_names) or any(value is None for value in palette_ids)
            or set(source_binding.controller_bind_globals or {}) != set(palette_ids)):
        raise SceneError("Controller joint palette or bind context is incomplete for this skeleton")
    if len(source.mesh.vertices) != len(target.mesh.vertices):
        raise SceneError("Controller and Blender mesh vertex counts differ; exact transfer is blocked")
    _check_cancel(cancel_event)
    _verify_polygon_partition(source.mesh.faces, target.mesh.faces, cancel_event=cancel_event)
    source_points, target_points = source.mesh.vertices, target.mesh.vertices
    transform = _fit_rigid_correspondence(source_points, target_points)
    mapped = [_transform_point(transform, point) for point in source_points]
    _check_cancel(cancel_event)
    distances = [math.dist(first, second) for first, second in zip(mapped, target_points)]
    maximum = max((abs(first[axis] - second[axis]) for first, second in zip(mapped, target_points)
                   for axis in range(3)), default=0.0)
    mean = sum(abs(first[axis] - second[axis]) for first, second in zip(mapped, target_points)
               for axis in range(3)) / max(1, 3 * len(mapped))
    maximum_vertex_distance = max(distances, default=0.0)
    if maximum > tolerance:
        raise SceneError(
            f"Ordered geometry mismatch: maximum component residual {maximum:.9g} m exceeds {tolerance:.9g} m"
        )
    identity = _identity_matrix()
    world = _world_matrices(scene)
    for object_id, role in ((source_id, "DAE controller"), (target_id, "Blender target")):
        if any(abs(world[object_id][row][column] - identity[row][column]) > 1e-8
               for row in range(4) for column in range(4)):
            raise SceneError(f"{role} has a nonidentity object/parent transform; explicit transform review is required")
    inverse_correspondence = _inverse_affine_matrix(transform, "Verified controller-to-Blender geometry transform")
    binding_matrix = _matrix_product(source_binding.mesh_to_skeleton_matrix or identity,
                                     inverse_correspondence)
    if len(source_binding.weights) != len(target.mesh.vertices):
        raise SceneError("Approved controller weight rows do not match its source geometry")
    rows = copy.deepcopy(source_binding.weights)
    for vertex_index, row in enumerate(rows):
        if vertex_index % 1024 == 0:
            _check_cancel(cancel_event)
        total = sum(row.values())
        if not row or any(not math.isfinite(value) or value < 0 for value in row.values()) \
                or not math.isclose(total, 1.0, rel_tol=1e-6, abs_tol=1e-6):
            raise SceneError(f"Approved source controller has an invalid normalized weight row at vertex {vertex_index}")
    binding = SkinBinding(rig.id, list(target.mesh.vertices), rows, None,
                          "creator_approved_transfer", binding_matrix,
                          controller_bind_globals=copy.deepcopy(source_binding.controller_bind_globals))
    try:
        binding.validate(len(target.mesh.vertices), {bone.id for bone in rig.bones})
        deformed = deformed_vertices(rig, binding, cancel_event=cancel_event)
    except (RiggingError, ValueError, KeyError) as exc:
        raise SceneError(f"Controller bind context cannot safely deform this Blender mesh: {exc}") from exc
    differences = [math.dist(before, after) for before, after in zip(target.mesh.vertices, deformed)]
    max_delta = max(differences, default=0.0)
    mean_delta = sum(differences) / max(1, len(differences))
    rms_delta = math.sqrt(sum(value * value for value in differences) / max(1, len(differences)))
    from .collada_roundtrip import controller_data_fingerprint
    controller_fingerprint = controller_data_fingerprint(controller)
    payload = {
        "source": source.to_dict(), "target": target.to_dict(), "skeleton": rig.to_dict(),
        "controller_fingerprint": controller_fingerprint,
        "geometry_transform": binding_matrix, "correspondence_tolerance": tolerance,
        "max_correspondence_residual": maximum, "vertex_order": "identity",
        "topology": "dae_triangle_partition_matches_blender_polygons",
    }
    fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"),
                                         allow_nan=False).encode("utf-8")).hexdigest()
    report = {"classification": "creator_review_required_exact_ordered_geometry",
              "vertex_count": len(rows), "vertex_order": "verified_identity",
              "source_geometry_id": controller.geometry_id,
              "controller_id": controller.controller_id,
              "joint_count": len(controller.joint_names),
              "joint_palette": list(controller.joint_names),
              "polygon_partition": "verified DAE triangles map uniquely to Blender polygons",
              "maximum_component_residual_m": maximum,
              "maximum_vertex_distance_m": maximum_vertex_distance,
              "mean_component_residual_m": mean,
              "tolerance_m": tolerance,
              "coordinate_transform_source_to_blender": [list(row) for row in transform],
              "mesh_to_skeleton_matrix": [list(row) for row in binding_matrix],
              "blender_detached_weight_map_ownership": "unchanged_unresolved_or_absent",
              "source_weight_layer": "approved_DAE_controller_editable_layer",
              "source_controller_fingerprint": controller_fingerprint}
    return WeightTransferPreview(
        source_id, target_id, rig.id, "verified_controller_geometry", "replace", fingerprint,
        {index: copy.deepcopy(row) for index, row in enumerate(rows)},
        tuple(distances), (), min(distances) if distances else None, mean, maximum, len(rows),
        4, sum(len(row) > 4 for row in rows), tolerance, 1.0, None,
        tuple(range(len(rows))), (), max_delta, mean_delta, rms_delta, True,
        tuple(tuple(float(value) for value in point) for point in deformed),
        binding_matrix, report, True,
    )


def compare_collada_controller_to_unresolved_maps(scene: Scene, controller_id: str,
                                                  target_id: str, *,
                                                  geometry_tolerance: float = 1e-5,
                                                  weight_tolerance: float = 2e-6) -> dict[str, Any]:
    """Read-only comparison; never establishes ownership or changes a binding."""
    source, target = scene.objects.get(controller_id), scene.objects.get(target_id)
    if (source is None or target is None or source.collada_skin_controller is None
            or target.unresolved_skin is None or target.mesh is None):
        raise SceneError("Comparison requires a COLLADA controller and unresolved Blender weight maps")
    controller, unresolved = source.collada_skin_controller, target.unresolved_skin
    if len(source.mesh.vertices) != len(target.mesh.vertices):
        raise SceneError("Controller and unresolved Blender mesh vertex counts differ")
    _verify_polygon_partition(source.mesh.faces, target.mesh.faces)
    transform = _fit_rigid_correspondence(source.mesh.vertices, target.mesh.vertices)
    residual = max((abs(_transform_point(transform, first)[axis] - second[axis])
                    for first, second in zip(source.mesh.vertices, target.mesh.vertices)
                    for axis in range(3)), default=0.0)
    if residual > geometry_tolerance:
        raise SceneError(f"Controller and unresolved Blender geometry differ by {residual:.9g} m")
    if len(controller.vertex_weight_indices) != len(target.mesh.vertices):
        raise SceneError("Controller row count does not match unresolved Blender geometry")
    if (any(index >= len(controller.joint_names) or weight >= len(controller.weight_values)
            for row in controller.vertex_weight_indices for index, weight in row)):
        raise SceneError("Controller contains an invalid weight index")
    dae_rows = []
    for pairs in controller.vertex_weight_indices:
        row: dict[str, float] = {}
        for joint_index, weight_index in pairs:
            name = controller.joint_names[joint_index]
            row[name] = row.get(name, 0.0) + controller.weight_values[weight_index]
        dae_rows.append(row)
    candidate_reports = []
    for map_index, names in enumerate(unresolved.group_maps):
        if names != controller.joint_names:
            continue
        mismatch_count = 0
        max_difference = 0.0
        total_difference = 0.0
        compared = 0
        for dae_row, raw in zip(dae_rows, unresolved.indexed_weights):
            blender_row: dict[str, float] = {}
            for group_index, value in raw.items():
                if type(group_index) is not int or not 0 <= group_index < len(names):
                    continue
                name = names[group_index]
                blender_row[name] = blender_row.get(name, 0.0) + value
            keys = set(dae_row) | set(blender_row)
            differences = [abs(dae_row.get(name, 0.0) - blender_row.get(name, 0.0)) for name in keys]
            if any(value > weight_tolerance for value in differences) or set(dae_row) != set(blender_row):
                mismatch_count += 1
            max_difference = max(max_difference, max(differences, default=0.0))
            total_difference += sum(differences)
            compared += 1
        candidate_reports.append({
            "candidate_index": map_index, "candidate_record_id": (
                unresolved.group_map_record_ids[map_index]
                if unresolved.group_map_record_ids and map_index < len(unresolved.group_map_record_ids)
                else None),
            "rows_compared": compared, "mismatching_vertices": mismatch_count,
            "maximum_absolute_joint_weight_difference": max_difference,
            "mean_absolute_joint_weight_difference": total_difference / max(1, compared),
            "tolerance": weight_tolerance,
            "ownership_conclusion": "not_established",
        })
    return {"classification": "read_only_geometry_and_weight_comparison",
            "source_controller_id": controller.controller_id,
            "source_geometry_id": controller.geometry_id,
            "target_object_id": target.id,
            "vertex_count": len(target.mesh.vertices),
            "vertex_order": "verified_identity",
            "maximum_geometry_component_residual_m": residual,
            "geometry_tolerance_m": geometry_tolerance,
            "candidate_maps": candidate_reports,
            "ownership_conclusion": "candidate weights do not establish original map ownership"}


def commit_collada_geometry_transfer(scene: Scene, *, source_id: str, target_id: str,
                                     expected_fingerprint: str, vertex_weights: dict,
                                     tolerance: float = 1e-5) -> int:
    """Revalidate and atomically apply a creator-approved DAE-to-Blender bind."""
    preview = preview_collada_geometry_transfer(scene, source_id, target_id, tolerance=tolerance)
    if preview.fingerprint != expected_fingerprint or preview.vertex_weights != vertex_weights:
        raise SceneError("Controller geometry transfer preview is stale; review it again")
    source, target = scene.objects[source_id], scene.objects[target_id]
    binding = SkinBinding(preview.skeleton_id, list(target.mesh.vertices),
                          [dict(vertex_weights[index]) for index in range(len(target.mesh.vertices))],
                          None, "creator_approved_transfer", preview.binding_matrix,
                          controller_bind_globals=copy.deepcopy(
                              source.skin_binding.controller_bind_globals))
    rig = scene.skeletons[preview.skeleton_id]
    binding.validate(len(target.mesh.vertices), {bone.id for bone in rig.bones})
    old_binding, old_vertices = target.skin_binding, target.mesh.vertices
    old_ids, old_alias = list(rig.mesh_object_ids), rig.mesh_object_id
    old_metadata = copy.deepcopy(target.source_metadata)
    try:
        target.skin_binding = binding
        if target.id not in rig.mesh_object_ids:
            rig.mesh_object_ids.append(target.id)
        if rig.mesh_object_id is None:
            rig.mesh_object_id = target.id
        target.mesh.vertices = deformed_vertices(rig, binding)
        from .collada_roundtrip import controller_data_fingerprint
        controller = source.collada_skin_controller
        source_binding_fingerprint = hashlib.sha256(json.dumps(
            source.skin_binding.to_dict(), sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")).hexdigest()
        target.source_metadata = copy.deepcopy(target.source_metadata or {})
        target.source_metadata["creator_approved_collada_transfer"] = {
            "status": "approved", "source_object_id": source.id,
            "source_controller_id": controller.controller_id,
            "source_geometry_id": controller.geometry_id,
            "source_document_asset_id": controller.source_document_asset_id,
            "source_controller_fingerprint": controller_data_fingerprint(controller),
            "source_binding_fingerprint": source_binding_fingerprint,
            "approval_fingerprint": preview.fingerprint,
            "target_vertex_count": len(target.mesh.vertices),
            "vertex_order": "verified_identity", "method": "exact_verified_controller_geometry",
            "maximum_correspondence_residual_m": preview.correspondence_report[
                "maximum_component_residual_m"],
            "tolerance_m": tolerance,
            "mesh_to_skeleton_matrix": [list(row) for row in preview.binding_matrix],
            "weight_source_layer": "approved_DAE_controller_skin_binding",
            "target_weight_layer": "creator_approved_transfer",
            "controller_source_arrays_unchanged": True,
            "detached_blender_weight_map_ownership": "not_resolved_or_modified",
        }
        target.mesh.validate()
        scene.validate()
    except Exception:
        target.skin_binding, target.mesh.vertices = old_binding, old_vertices
        rig.mesh_object_ids, rig.mesh_object_id = old_ids, old_alias
        target.source_metadata = old_metadata
        raise
    return len(vertex_weights)


def _point_box_distance_squared(point, low, high):
    return sum((low[axis] - point[axis]) ** 2 if point[axis] < low[axis]
               else (point[axis] - high[axis]) ** 2 if point[axis] > high[axis] else 0.0
               for axis in range(3))


def _check_cancel(cancel_event):
    if cancel_event is not None and cancel_event.is_set():
        raise SceneError("Weight-transfer preview cancelled")


class _PointTree:
    def __init__(self, points, indices=None, cancel_event=None):
        indices = list(range(len(points))) if indices is None else indices
        self.points = points
        self.cancel_event = cancel_event
        self._visited = 0
        self.root = self._build(indices, 0)

    def _build(self, indices, depth):
        self._visited += 1
        if self._visited % 512 == 0:
            _check_cancel(self.cancel_event)
        if not indices:
            return None
        axis = depth % 3
        indices.sort(key=lambda index: self.points[index][axis])
        middle = len(indices) // 2
        index = indices[middle]
        return (index, axis, self._build(indices[:middle], depth + 1),
                self._build(indices[middle + 1:], depth + 1))

    def nearest(self, point):
        best_index, best_distance = None, float("inf")

        def visit(node):
            nonlocal best_index, best_distance
            if node is None:
                return
            index, axis, left, right = node
            sample = self.points[index]
            distance = sum((sample[item] - point[item]) ** 2 for item in range(3))
            if distance < best_distance:
                best_index, best_distance = index, distance
            delta = point[axis] - sample[axis]
            near, far = (left, right) if delta <= 0 else (right, left)
            visit(near)
            if delta * delta < best_distance:
                visit(far)

        visit(self.root)
        return best_index, math.sqrt(best_distance)


def _closest_triangle(point, a, b, c):
    """Closest point and barycentric coordinates (Ericson, Real-Time Collision Detection)."""
    ab = tuple(b[i] - a[i] for i in range(3))
    ac = tuple(c[i] - a[i] for i in range(3))
    normal = (ab[1] * ac[2] - ab[2] * ac[1],
              ab[2] * ac[0] - ab[0] * ac[2],
              ab[0] * ac[1] - ab[1] * ac[0])
    if sum(value * value for value in normal) <= 1e-24:
        choices = []
        for first, second, first_weights, second_weights in (
                (a, b, (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
                (b, c, (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
                (c, a, (0.0, 0.0, 1.0), (1.0, 0.0, 0.0))):
            direction = tuple(second[i] - first[i] for i in range(3))
            length = sum(value * value for value in direction)
            factor = (max(0.0, min(1.0, sum((point[i] - first[i]) * direction[i]
                                            for i in range(3)) / length)) if length > 1e-24 else 0.0)
            closest = tuple(first[i] + factor * direction[i] for i in range(3))
            weights = tuple(first_weights[i] * (1 - factor) + second_weights[i] * factor
                            for i in range(3))
            distance2 = sum((closest[i] - point[i]) ** 2 for i in range(3))
            choices.append((distance2, closest, weights))
        _distance2, closest, weights = min(choices, key=lambda item: item[0])
        return closest, weights
    ap = tuple(point[i] - a[i] for i in range(3))
    d1 = sum(ab[i] * ap[i] for i in range(3)); d2 = sum(ac[i] * ap[i] for i in range(3))
    if d1 <= 0 and d2 <= 0:
        return a, (1.0, 0.0, 0.0)
    bp = tuple(point[i] - b[i] for i in range(3))
    d3 = sum(ab[i] * bp[i] for i in range(3)); d4 = sum(ac[i] * bp[i] for i in range(3))
    if d3 >= 0 and d4 <= d3:
        return b, (0.0, 1.0, 0.0)
    vc = d1 * d4 - d3 * d2
    if vc <= 0 and d1 >= 0 and d3 <= 0:
        v = d1 / (d1 - d3)
        return tuple(a[i] + v * ab[i] for i in range(3)), (1 - v, v, 0.0)
    cp = tuple(point[i] - c[i] for i in range(3))
    d5 = sum(ab[i] * cp[i] for i in range(3)); d6 = sum(ac[i] * cp[i] for i in range(3))
    if d6 >= 0 and d5 <= d6:
        return c, (0.0, 0.0, 1.0)
    vb = d5 * d2 - d1 * d6
    if vb <= 0 and d2 >= 0 and d6 <= 0:
        w = d2 / (d2 - d6)
        return tuple(a[i] + w * ac[i] for i in range(3)), (1 - w, 0.0, w)
    va = d3 * d6 - d5 * d4
    if va <= 0 and d4 - d3 >= 0 and d5 - d6 >= 0:
        w = (d4 - d3) / ((d4 - d3) + (d5 - d6))
        return tuple(b[i] + w * (c[i] - b[i]) for i in range(3)), (0.0, 1 - w, w)
    denominator = 1.0 / (va + vb + vc)
    v, w = vb * denominator, vc * denominator
    return tuple(a[i] + ab[i] * v + ac[i] * w for i in range(3)), (1 - v - w, v, w)


class _TriangleTree:
    def __init__(self, points, faces, leaf_size=8, cancel_event=None, progress=None):
        self.points = points
        self.cancel_event = cancel_event
        self.progress = progress
        self.triangles = []
        for face_index, face in enumerate(faces):
            if face_index % 256 == 0:
                _check_cancel(self.cancel_event)
                if self.progress is not None:
                    self.progress(min(12, int(12 * face_index / max(1, len(faces)))), "Triangulating mesh")
            if len(face) >= 3:
                self.triangles.extend((face[0], face[index], face[index + 1])
                                      for index in range(1, len(face) - 1))
        if len(self.triangles) > MAX_TRANSFER_TRIANGLES:
            raise SceneError(f"Nearest-surface transfer exceeds {MAX_TRANSFER_TRIANGLES:,} staged triangles")
        self.leaf_size = leaf_size
        self._visited = 0
        self.root = self._build(list(range(len(self.triangles))))

    def _build(self, ids):
        self._visited += 1
        if self._visited % 128 == 0:
            _check_cancel(self.cancel_event)
            if self.progress is not None:
                estimated_nodes = max(1, 2 * math.ceil(len(self.triangles) / self.leaf_size))
                self.progress(min(95, 12 + int(83 * self._visited / estimated_nodes)),
                              "Building visibility acceleration")
        if not ids:
            return None
        triangles = [self.triangles[index] for index in ids]
        all_points = [self.points[vertex] for triangle in triangles for vertex in triangle]
        low = tuple(min(point[axis] for point in all_points) for axis in range(3))
        high = tuple(max(point[axis] for point in all_points) for axis in range(3))
        if len(ids) <= self.leaf_size:
            return low, high, ids, None, None
        axis = max(range(3), key=lambda item: high[item] - low[item])
        ids.sort(key=lambda index: sum(self.points[vertex][axis] for vertex in self.triangles[index]) / 3)
        middle = len(ids) // 2
        return low, high, None, self._build(ids[:middle]), self._build(ids[middle:])

    def estimated_memory_bytes(self, cancel_event=None, progress=None) -> int:
        """Conservatively count the retained Python object graph for cache limits."""
        import sys

        total = 0
        seen: set[int] = set()
        stack = [self.points, self.triangles, self.root]
        visited = 0
        while stack:
            visited += 1
            if visited % 1024 == 0:
                _check_cancel(cancel_event or self.cancel_event)
                if progress is not None:
                    progress(min(99, 95 + int(4 * visited / max(1, 2 * len(self.triangles)))),
                             "Measuring bounded cache size")
            item = stack.pop()
            marker = id(item)
            if marker in seen:
                continue
            seen.add(marker)
            total += sys.getsizeof(item)
            if isinstance(item, (tuple, list)):
                stack.extend(item)
        return total

    def nearest(self, point):
        best = (None, float("inf"), None)
        visited = 0

        def visit(node):
            nonlocal best, visited
            visited += 1
            if visited % 128 == 0:
                _check_cancel(self.cancel_event)
            if node is None or _point_box_distance_squared(point, node[0], node[1]) >= best[1] ** 2:
                return
            ids, left, right = node[2:]
            if ids is not None:
                for triangle_id in ids:
                    indices = self.triangles[triangle_id]
                    closest, barycentric = _closest_triangle(
                        point, *(self.points[index] for index in indices)
                    )
                    distance = math.sqrt(sum((closest[i] - point[i]) ** 2 for i in range(3)))
                    if distance < best[1]:
                        best = (indices, distance, barycentric)
                return
            children = [child for child in (left, right) if child is not None]
            children.sort(key=lambda child: _point_box_distance_squared(point, child[0], child[1]))
            for child in children:
                visit(child)

        visit(self.root)
        return best

    def overlapping_triangles(self, low, high, tolerance=0.0, cancel_event=None):
        """Yield BVH candidates whose AABBs overlap the supplied triangle box."""
        tolerance = max(0.0, float(tolerance))
        low = tuple(value - tolerance for value in low)
        high = tuple(value + tolerance for value in high)
        visited = 0

        def overlap(a_low, a_high, b_low, b_high):
            return all(a_low[axis] <= b_high[axis] and b_low[axis] <= a_high[axis]
                       for axis in range(3))

        def visit(node):
            nonlocal visited
            visited += 1
            if visited % 128 == 0:
                _check_cancel(cancel_event or self.cancel_event)
            if node is None or not overlap(low, high, node[0], node[1]):
                return
            ids, left, right = node[2:]
            if ids is not None:
                yield from ids
            else:
                yield from visit(left)
                yield from visit(right)

        yield from visit(self.root)

    def ray_occluded(self, origin, direction, maximum_distance, *, endpoint_epsilon=1e-5,
                     cancel_event=None):
        """Return whether a triangle lies before a finite camera-to-surface ray endpoint."""
        if (len(origin) != 3 or len(direction) != 3
                or any(not math.isfinite(value) for value in (*origin, *direction, maximum_distance))
                or maximum_distance <= 0 or endpoint_epsilon < 0):
            raise SceneError("Visibility ray must have finite geometry and positive length")
        magnitude = math.sqrt(sum(value * value for value in direction))
        if magnitude <= 1e-15:
            raise SceneError("Visibility ray direction cannot be zero")
        direction = tuple(value / magnitude for value in direction)
        epsilon = max(1e-9, endpoint_epsilon)
        visited = 0

        def box_hit(low, high):
            near, far = 0.0, maximum_distance - epsilon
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
            return far > epsilon

        def visit(node):
            nonlocal visited
            visited += 1
            if visited % 128 == 0:
                _check_cancel(cancel_event or self.cancel_event)
            if node is None or not box_hit(node[0], node[1]):
                return False
            ids, left, right = node[2:]
            if ids is None:
                return visit(left) or visit(right)
            for triangle_id in ids:
                if triangle_id % 128 == 0:
                    _check_cancel(cancel_event or self.cancel_event)
                a, b, c = (self.points[index] for index in self.triangles[triangle_id])
                edge1 = tuple(b[i] - a[i] for i in range(3))
                edge2 = tuple(c[i] - a[i] for i in range(3))
                p = (direction[1] * edge2[2] - direction[2] * edge2[1],
                     direction[2] * edge2[0] - direction[0] * edge2[2],
                     direction[0] * edge2[1] - direction[1] * edge2[0])
                determinant = sum(edge1[i] * p[i] for i in range(3))
                if abs(determinant) <= 1e-14:
                    continue
                inverse = 1.0 / determinant
                offset = tuple(origin[i] - a[i] for i in range(3))
                u = inverse * sum(offset[i] * p[i] for i in range(3))
                if u < -1e-10 or u > 1.0 + 1e-10:
                    continue
                q = (offset[1] * edge1[2] - offset[2] * edge1[1],
                     offset[2] * edge1[0] - offset[0] * edge1[2],
                     offset[0] * edge1[1] - offset[1] * edge1[0])
                v = inverse * sum(direction[i] * q[i] for i in range(3))
                if v < -1e-10 or u + v > 1.0 + 1e-10:
                    continue
                distance = inverse * sum(edge2[i] * q[i] for i in range(3))
                if epsilon < distance < maximum_distance - epsilon:
                    return True
            return False

        return visit(self.root)


def _fingerprint(scene, source, target, method, policy, maximum_distance, selected, correspondence,
                 blend_amount, influence_limit, locked_bone_ids):
    matrices = _world_matrices(scene)
    payload = {
        "source": source.to_dict(), "target": target.to_dict(),
        "skeleton": scene.skeletons[source.skin_binding.skeleton_id].to_dict(),
        "source_world": matrices[source.id], "target_world": matrices[target.id],
        "method": method, "policy": policy, "maximum_distance": maximum_distance,
        "selected": selected, "correspondence": correspondence,
        "blend_amount": blend_amount, "influence_limit": influence_limit,
        "locked_bone_ids": locked_bone_ids,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                           ensure_ascii=False, allow_nan=False).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def preview_weight_transfer(scene: Scene, source_id: str, target_id: str, *,
                            method: str = "nearest_surface", policy: str = "replace",
                            maximum_distance: float = 0.25, selected_vertices: list[int] | None = None,
                            exact_correspondence: list[int] | None = None,
                            blend_amount: float = 0.5, influence_limit: int = 4,
                            locked_bone_ids: list[str] | None = None,
                            cancel_event=None, progress=None) -> WeightTransferPreview:
    """Build a detached preview. The input scene is never modified."""
    if source_id == target_id:
        raise SceneError("Choose different source and target meshes")
    source, target = scene.objects.get(source_id), scene.objects.get(target_id)
    if source is None or target is None or source.mesh is None or target.mesh is None:
        raise SceneError("Weight transfer requires two existing mesh objects")
    if source.unresolved_skin is not None or target.unresolved_skin is not None:
        raise SceneError("Resolve and explicitly approve imported skin maps before transferring weights")
    source_binding, target_binding = source.skin_binding, target.skin_binding
    if source_binding is None or target_binding is None:
        raise SceneError("Both meshes must have established bindings to the same skeleton before transfer")
    if source_binding.skeleton_id != target_binding.skeleton_id:
        raise SceneError("Weight transfer currently requires the exact same skeleton; remapping is not inferred")
    if len(source.mesh.vertices) > MAX_TRANSFER_VERTICES or len(target.mesh.vertices) > MAX_TRANSFER_VERTICES:
        raise SceneError(f"Weight transfer is limited to {MAX_TRANSFER_VERTICES:,} vertices per mesh")
    if len(source.mesh.faces) > MAX_TRANSFER_TRIANGLES:
        raise SceneError(f"Nearest-surface transfer is limited to {MAX_TRANSFER_TRIANGLES:,} source faces")
    if method not in {"nearest_surface", "nearest_vertex", "exact_topology"}:
        raise SceneError("Choose nearest surface, nearest vertex, or explicit exact correspondence")
    if policy not in {"replace", "blend", "fill_unweighted"}:
        raise SceneError("Choose replace, blend, or fill-unweighted transfer policy")
    if isinstance(maximum_distance, bool) or not isinstance(maximum_distance, (int, float)) \
            or not math.isfinite(maximum_distance) or not 0 < maximum_distance <= MAX_TRANSFER_DISTANCE:
        raise SceneError("Maximum transfer distance must be finite and greater than zero")
    if isinstance(blend_amount, bool) or not isinstance(blend_amount, (int, float)) \
            or not math.isfinite(blend_amount) or not 0 <= blend_amount <= 1:
        raise SceneError("Blend amount must be between 0 and 1")
    if type(influence_limit) is not int or not 1 <= influence_limit <= 256:
        raise SceneError("Influence limit must be from 1 to 256")
    if (selected_vertices is not None and (not selected_vertices or len(set(selected_vertices)) != len(selected_vertices)
            or any(type(index) is not int or not 0 <= index < len(target_binding.weights)
                   for index in selected_vertices))):
        raise SceneError("Selected transfer vertices are invalid")
    correspondence = exact_correspondence
    if method == "exact_topology":
        if not isinstance(correspondence, list) or len(correspondence) != len(target_binding.weights):
            raise SceneError("Exact topology transfer requires an explicit target-to-source vertex correspondence")
        if any(type(index) is not int or not 0 <= index < len(source_binding.weights) for index in correspondence):
            raise SceneError("Exact topology correspondence contains an invalid source vertex")
    elif correspondence is not None:
        raise SceneError("Explicit vertex correspondence is only valid for exact topology transfer")
    source_bones = {bone.id for bone in scene.skeletons[source_binding.skeleton_id].bones}
    locked = set(locked_bone_ids or [])
    if not locked.issubset(source_bones):
        raise SceneError("Locked transfer influences must belong to the shared skeleton")
    if not any(source_binding.weights):
        raise SceneError("The source mesh has no usable skin weights")
    matrices = _world_matrices(scene)
    # Transfer correspondence is a geometric query in the current scene world
    # space. Binding matrices are used for skin evaluation, while moving an
    # already-bound object must still move its transfer surface.
    source_points = [_transform_point(matrices[source.id], point)
                     for point in source_binding.rest_vertices]
    target_points = [_transform_point(matrices[target.id], point) for point in target_binding.rest_vertices]
    if any(not math.isfinite(value) for point in (*source_points, *target_points) for value in point):
        raise SceneError("Transfer mesh transforms contain nonfinite coordinates")
    point_tree = _PointTree(source_points, cancel_event=cancel_event) if method == "nearest_vertex" else None
    triangle_tree = None
    if method == "nearest_surface":
        triangle_tree = _TriangleTree(source_points, source.mesh.faces, cancel_event=cancel_event)
    if method == "nearest_surface" and triangle_tree.root is None:
        raise SceneError("Nearest-surface transfer requires source mesh triangles")
    candidates = selected_vertices if selected_vertices is not None else list(range(len(target_points)))
    result_rows: dict[int, dict[str, float]] = {}
    distances: list[float] = []
    unmatched: list[int] = []
    staged_influences = 0
    limit = float(maximum_distance)
    total_candidates = len(candidates)
    for candidate_number, target_index in enumerate(candidates):
        if candidate_number % 128 == 0:
            _check_cancel(cancel_event)
            if progress is not None:
                progress(candidate_number, total_candidates, "Mapping target vertices")
        if policy == "fill_unweighted" and target_binding.weights[target_index]:
            continue
        if method == "exact_topology":
            source_ids = (correspondence[target_index],)
            barycentric = (1.0,)
            distance = math.dist(target_points[target_index], source_points[source_ids[0]])
        elif method == "nearest_vertex":
            source_index, distance = point_tree.nearest(target_points[target_index])
            source_ids, barycentric = (source_index,), (1.0,)
        else:
            source_ids, distance, barycentric = triangle_tree.nearest(target_points[target_index])
        if source_ids is None or distance > limit:
            unmatched.append(target_index)
            continue
        interpolated: dict[str, float] = {}
        for source_index, factor in zip(source_ids, barycentric):
            for bone_id, weight in source_binding.weights[source_index].items():
                if bone_id not in source_bones or not math.isfinite(weight) or weight < 0:
                    raise SceneError("Source has invalid or unmapped bone weights")
                interpolated[bone_id] = interpolated.get(bone_id, 0.0) + float(weight) * factor
        total = sum(interpolated.values())
        if total <= 1e-12:
            unmatched.append(target_index)
            continue
        transferred = {bone_id: value / total for bone_id, value in interpolated.items() if value > 1e-12}
        existing = target_binding.weights[target_index]
        if policy == "blend" and existing:
            combined = {bone_id: (1.0 - blend_amount) * existing.get(bone_id, 0.0)
                        + blend_amount * transferred.get(bone_id, 0.0)
                        for bone_id in set(existing) | set(transferred)}
            combined_total = sum(combined.values())
            transferred = {bone_id: value / combined_total for bone_id, value in combined.items() if value > 1e-12}
        if locked:
            fixed = {bone_id: weight for bone_id, weight in existing.items() if bone_id in locked}
            fixed_total = sum(fixed.values())
            remaining = 1.0 - fixed_total
            movable = {bone_id: weight for bone_id, weight in transferred.items() if bone_id not in locked}
            movable_total = sum(movable.values())
            if fixed_total > 1.0 + 1e-8 or (remaining > 1e-8 and movable_total <= 1e-12):
                raise SceneError(f"Locked influences conflict at target vertex {target_index}; preview was not applied")
            transferred = dict(fixed)
            if remaining > 1e-12:
                transferred.update({bone_id: weight * remaining / movable_total
                                    for bone_id, weight in movable.items()})
        result_rows[target_index] = transferred
        staged_influences += len(transferred)
        if staged_influences > MAX_TRANSFER_INFLUENCES:
            raise SceneError(f"Transfer preview exceeds the {MAX_TRANSFER_INFLUENCES:,} influence staging limit")
        distances.append(distance)
    _check_cancel(cancel_event)
    if progress is not None:
        progress(total_candidates, total_candidates, "Preparing deformation report")
    if not result_rows:
        raise SceneError("No target vertices received weights; increase the distance limit or inspect the meshes")
    fingerprint = _fingerprint(scene, source, target, method, policy, float(maximum_distance),
                               selected_vertices, correspondence, float(blend_amount), influence_limit,
                               sorted(locked))
    proposed_rows = [dict(row) for row in target_binding.weights]
    for index, row in result_rows.items():
        proposed_rows[index] = dict(row)
    copied_binding = type(target_binding)(target_binding.skeleton_id,
                                          list(target_binding.rest_vertices), proposed_rows,
                                          copy.deepcopy(target_binding.source_weights),
                                          target_binding.binding_origin,
                                          target_binding.mesh_to_skeleton_matrix)
    from .rigging import deformed_vertices
    _check_cancel(cancel_event)
    deformed = deformed_vertices(scene.skeletons[target_binding.skeleton_id], copied_binding)
    differences = [math.dist(before, after)
                   for before, after in zip(target.mesh.vertices, deformed)]
    deformation_max = max(differences, default=0.0)
    deformation_mean = sum(differences) / len(differences) if differences else 0.0
    deformation_rms = math.sqrt(sum(value * value for value in differences) / len(differences)) if differences else 0.0
    return WeightTransferPreview(
        source.id, target.id, source_binding.skeleton_id, method, policy, fingerprint,
        result_rows, tuple(distances), tuple(unmatched), min(distances) if distances else None,
        sum(distances) / len(distances) if distances else None, max(distances) if distances else None,
        len(result_rows), influence_limit,
        sum(len(row) > influence_limit for row in result_rows.values()),
        float(maximum_distance), float(blend_amount),
        None if selected_vertices is None else tuple(selected_vertices),
        None if correspondence is None else tuple(correspondence), tuple(sorted(locked)),
        deformation_max, deformation_mean, deformation_rms,
        False, tuple(tuple(float(value) for value in point) for point in deformed),
    )


def _detached_clothing_scene(scene: Scene, target_id: str, skeleton_id: str) -> Scene:
    """Create an uncommitted empty binding so existing transfer math can be reused safely."""
    if not isinstance(skeleton_id, str) or skeleton_id not in scene.skeletons:
        raise SceneError("Choose an existing skeleton for the new clothing binding")
    target = scene.objects.get(target_id)
    if target is None or target.mesh is None:
        raise SceneError("Choose a mesh object for clothing binding")
    if target.unresolved_skin is not None:
        raise SceneError("Resolve ambiguous imported skin ownership before binding this mesh")
    if target.skin_binding is not None:
        raise SceneError("Clothing binding preview requires an unbound target mesh")
    if target_id in scene.skeletons[skeleton_id].bound_object_ids():
        raise SceneError("Skeleton already lists this unbound target; repair the stale relationship first")
    detached = Scene.from_dict(scene.to_dict())
    garment = detached.objects[target_id]
    rig = detached.skeletons[skeleton_id]
    world = _world_matrices(detached)[target_id]
    try:
        _inverse_affine_matrix(world, "Garment world transform")
    except RiggingError as exc:
        raise SceneError(str(exc)) from exc
    garment.skin_binding = SkinBinding(
        skeleton_id, list(garment.mesh.vertices), [{} for _ in garment.mesh.vertices],
        None, "creator_approved_transfer", world,
    )
    if rig.mesh_object_id is None:
        rig.mesh_object_id = target_id
    rig.mesh_object_ids.append(target_id)
    detached.validate()
    return detached


def preview_clothing_binding_transfer(scene: Scene, source_id: str, target_id: str,
                                      skeleton_id: str, **options) -> WeightTransferPreview:
    """Preview an approved new garment binding; the original scene stays untouched."""
    source = scene.objects.get(source_id)
    if source is None or source.skin_binding is None or source.unresolved_skin is not None:
        raise SceneError("Select a source mesh with a confirmed skin binding")
    if source.skin_binding.skeleton_id != skeleton_id:
        raise SceneError("Selected source does not use the explicitly selected skeleton")
    matrices = _world_matrices(scene)
    for object_id, role in ((source_id, "bound source"), (target_id, "unrigged garment")):
        matrix = matrices[object_id]
        try:
            _inverse_affine_matrix(matrix, f"{role.capitalize()} world transform")
        except RiggingError as exc:
            raise SceneError(str(exc)) from exc
    detached = _detached_clothing_scene(scene, target_id, skeleton_id)
    preview = preview_weight_transfer(detached, source_id, target_id, **options)
    return WeightTransferPreview(**{**preview.__dict__, "creates_binding": True})


def commit_clothing_binding_transfer(scene: Scene, *, source_id: str, target_id: str,
                                     skeleton_id: str, method: str, policy: str,
                                     maximum_distance: float, expected_fingerprint: str,
                                     vertex_weights: dict, selected_vertices=None,
                                     blend_amount=0.5, influence_limit=4,
                                     locked_bone_ids=None) -> int:
    """Revalidate, then atomically create the new binding and apply approved weights."""
    preview = preview_clothing_binding_transfer(
        scene, source_id, target_id, skeleton_id, method=method, policy=policy,
        maximum_distance=maximum_distance, selected_vertices=selected_vertices,
        blend_amount=blend_amount, influence_limit=influence_limit,
        locked_bone_ids=locked_bone_ids,
    )
    if preview.fingerprint != expected_fingerprint or preview.vertex_weights != vertex_weights:
        raise SceneError("Clothing binding preview is stale; create a fresh preview before approval")
    target = scene.objects[target_id]
    rig = scene.skeletons[skeleton_id]
    if target.skin_binding is not None or target_id in rig.bound_object_ids():
        raise SceneError("Clothing or skeleton relationships changed after preview")
    if target.unresolved_skin is not None:
        raise SceneError("Ambiguous imported weight ownership cannot be bypassed by clothing binding")
    rows = [{} for _ in target.mesh.vertices]
    for index, row in preview.vertex_weights.items():
        if type(index) is not int or not 0 <= index < len(rows) or not isinstance(row, dict) or not row:
            raise SceneError("Clothing transfer preview contains an invalid weight row")
        rows[index] = dict(row)
    world = _world_matrices(scene)[target_id]
    binding = SkinBinding(skeleton_id, list(target.mesh.vertices), rows, None,
                          "creator_approved_transfer", world)
    binding.validate(len(target.mesh.vertices), {bone.id for bone in rig.bones})
    old_alias, old_ids = rig.mesh_object_id, list(rig.mesh_object_ids)
    old_binding, old_vertices = target.skin_binding, target.mesh.vertices
    try:
        if rig.mesh_object_id is None:
            rig.mesh_object_id = target_id
        rig.mesh_object_ids.append(target_id)
        target.skin_binding = binding
        target.mesh.vertices = deformed_vertices(rig, binding)
        target.mesh.validate()
        scene.validate()
    except Exception:
        rig.mesh_object_id, rig.mesh_object_ids = old_alias, old_ids
        target.skin_binding, target.mesh.vertices = old_binding, old_vertices
        raise
    return len(preview.vertex_weights)


def apply_weight_transfer(scene: Scene, preview: WeightTransferPreview, *,
                          expected_fingerprint: str) -> int:
    """Rebuild and validate a preview, then atomically apply its rows."""
    if not isinstance(expected_fingerprint, str) or expected_fingerprint != preview.fingerprint:
        raise SceneError("Transfer preview is stale; review the changed source, target or skeleton again")
    current = preview_weight_transfer(
        scene, preview.source_id, preview.target_id, method=preview.method, policy=preview.policy,
        maximum_distance=preview.maximum_distance,
        selected_vertices=(None if preview.selected_vertices is None else list(preview.selected_vertices)),
        exact_correspondence=(None if preview.exact_correspondence is None
                              else list(preview.exact_correspondence)), blend_amount=preview.blend_amount,
        influence_limit=preview.influence_limit,
        locked_bone_ids=list(preview.locked_bone_ids),
    )
    if current.fingerprint != expected_fingerprint or current.vertex_weights != preview.vertex_weights:
        raise SceneError("Transfer preview is stale; review the changed source, target or skeleton again")
    return _commit_preview_rows(scene, current)


def apply_weight_transfer_request(scene: Scene, *, source_id: str, target_id: str,
                                 method: str, policy: str, maximum_distance: float,
                                 expected_fingerprint: str, selected_vertices=None,
                                 exact_correspondence=None, blend_amount=0.5,
                                 influence_limit=4, locked_bone_ids=None) -> WeightTransferPreview:
    """Recalculate a creator-reviewed preview once and commit it transactionally."""
    current = preview_weight_transfer(
        scene, source_id, target_id, method=method, policy=policy,
        maximum_distance=maximum_distance, selected_vertices=selected_vertices,
        exact_correspondence=exact_correspondence, blend_amount=blend_amount,
        influence_limit=influence_limit, locked_bone_ids=locked_bone_ids,
    )
    if not isinstance(expected_fingerprint, str) or current.fingerprint != expected_fingerprint:
        raise SceneError("Transfer preview is stale; review the changed source, target or skeleton again")
    _commit_preview_rows(scene, current)
    return current


def commit_weight_transfer_rows(scene: Scene, *, source_id: str, target_id: str,
                               method: str, policy: str, maximum_distance: float,
                               expected_fingerprint: str, vertex_weights: dict,
                               selected_vertices=None, exact_correspondence=None,
                               blend_amount=0.5, influence_limit=4, locked_bone_ids=None) -> int:
    """Commit worker-produced rows after a cheap source/target state fingerprint check."""
    source, target = scene.objects.get(source_id), scene.objects.get(target_id)
    if source is None or target is None or source.skin_binding is None or target.skin_binding is None:
        raise SceneError("Source or target binding changed after transfer preview")
    if (source.unresolved_skin is not None or target.unresolved_skin is not None
            or source.skin_binding.skeleton_id != target.skin_binding.skeleton_id):
        raise SceneError("Transfer requires unchanged, confirmed bindings to the same skeleton")
    if method not in {"nearest_surface", "nearest_vertex", "exact_topology"} \
            or policy not in {"replace", "blend", "fill_unweighted"}:
        raise SceneError("Transfer operation uses an unsupported method or target policy")
    if (isinstance(maximum_distance, bool) or not isinstance(maximum_distance, (int, float))
            or not math.isfinite(maximum_distance) or not 0 < maximum_distance <= MAX_TRANSFER_DISTANCE):
        raise SceneError("Maximum transfer distance must be finite and greater than zero")
    if (isinstance(blend_amount, bool) or not isinstance(blend_amount, (int, float))
            or not math.isfinite(blend_amount) or not 0 <= blend_amount <= 1):
        raise SceneError("Blend amount must be finite and from 0 to 1")
    if type(influence_limit) is not int or not 1 <= influence_limit <= 256:
        raise SceneError("Influence limit must be from 1 to 256")
    if locked_bone_ids is not None and (not isinstance(locked_bone_ids, list)
                                         or any(not isinstance(item, str) for item in locked_bone_ids)):
        raise SceneError("Locked transfer influences must be bone identifiers")
    locked = sorted(set(locked_bone_ids or []))
    if not set(locked).issubset({bone.id for bone in scene.skeletons[source.skin_binding.skeleton_id].bones}):
        raise SceneError("Locked transfer influences are missing from the shared skeleton")
    current_fingerprint = _fingerprint(
        scene, source, target, method, policy, float(maximum_distance),
        selected_vertices, exact_correspondence, float(blend_amount), influence_limit, locked,
    )
    if not isinstance(expected_fingerprint, str) or current_fingerprint != expected_fingerprint:
        raise SceneError("Transfer preview is stale; review the changed source, target or skeleton again")
    if not isinstance(vertex_weights, dict) or not vertex_weights:
        raise SceneError("Transfer preview contains no approved vertex weights")
    if (len(vertex_weights) > MAX_TRANSFER_VERTICES
            or sum(len(row) for row in vertex_weights.values() if isinstance(row, dict))
            > MAX_TRANSFER_INFLUENCES):
        raise SceneError("Transfer data exceeds the bounded staging limits")
    converted = {}
    for raw_index, row in vertex_weights.items():
        try:
            index = int(raw_index)
        except (TypeError, ValueError) as exc:
            raise SceneError("Transfer preview contains an invalid target vertex index") from exc
        if str(index) != str(raw_index) or not 0 <= index < len(target.skin_binding.weights) or index in converted:
            raise SceneError("Transfer preview contains a duplicate or out-of-range target vertex")
        if not isinstance(row, dict) or not row:
            raise SceneError(f"Transfer preview produced an empty weight row for vertex {index}")
        converted[index] = row
    preview = WeightTransferPreview(
        source_id, target_id, source.skin_binding.skeleton_id, method, policy,
        current_fingerprint, converted, (), (), None, None, None, len(converted),
        influence_limit, sum(len(row) > influence_limit for row in converted.values()),
        float(maximum_distance), float(blend_amount),
        None if selected_vertices is None else tuple(selected_vertices),
        None if exact_correspondence is None else tuple(exact_correspondence), tuple(locked),
        0.0, 0.0, 0.0,
    )
    # _commit_preview_rows validates all bones, ranges and normalized rows before mutation.
    return _commit_preview_rows(scene, preview)


def _commit_preview_rows(scene: Scene, preview: WeightTransferPreview) -> int:
    target = scene.objects[preview.target_id]
    binding = target.skin_binding
    if binding is None:
        raise SceneError("Target binding changed after transfer preview")
    updated = [dict(row) for row in binding.weights]
    for index, row in preview.vertex_weights.items():
        if (type(index) is not int or not 0 <= index < len(updated)
                or not isinstance(row, dict) or not row):
            raise SceneError("Transfer preview contains an invalid vertex weight row")
        if any(not math.isclose(row.get(bone_id, 0.0), binding.weights[index].get(bone_id, 0.0),
                                rel_tol=1e-8, abs_tol=1e-8)
               for bone_id in preview.locked_bone_ids):
            raise SceneError(f"Transfer preview changed a locked influence at vertex {index}")
        updated[index] = dict(row)
    # Validate the complete detached result before exposing any changes.
    binding_copy = type(binding)(binding.skeleton_id, list(binding.rest_vertices), updated,
                                 copy_source_weights(binding.source_weights))
    binding_copy.validate(len(target.mesh.vertices), {bone.id for bone in scene.skeletons[binding.skeleton_id].bones})
    old_weights, old_vertices = binding.weights, target.mesh.vertices
    binding.weights = updated
    try:
        from .rigging import deformed_vertices
        target.mesh.vertices = deformed_vertices(scene.skeletons[binding.skeleton_id], binding)
        target.mesh.validate()
        binding.validate(len(target.mesh.vertices), {bone.id for bone in scene.skeletons[binding.skeleton_id].bones})
    except Exception:
        binding.weights, target.mesh.vertices = old_weights, old_vertices
        raise
    return len(preview.vertex_weights)


def copy_source_weights(rows):
    return None if rows is None else copy.deepcopy(rows)
