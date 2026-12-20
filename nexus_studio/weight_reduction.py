# SPDX-License-Identifier: GPL-2.0-or-later
"""Non-destructive, measured influence reduction for target-format exports."""

from __future__ import annotations

import copy
import hashlib
import json
import math
from typing import Mapping

from .rigging import SkinBinding, deformed_vertices
from .scene import Scene
from .task_control import ProgressCallback, check_cancelled, report_progress


class WeightReductionError(ValueError):
    """Unsafe or stale target-export weight conversion request."""


def _weights_digest(rows: list[dict[str, float]]) -> str:
    canonical = json.dumps(
        [{bone_id: float(weight) for bone_id, weight in sorted(row.items())}
         for row in rows], sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _pose_cases(rig, rows):
    by_id = {bone.id: bone for bone in rig.bones}
    aggregate: dict[str, float] = {}
    for row in rows:
        for bone_id, weight in row.items():
            bone = by_id.get(bone_id)
            if bone is not None and bone.use_deform and not bone.is_control:
                aggregate[bone_id] = aggregate.get(bone_id, 0.0) + weight
    candidates = sorted(aggregate, key=lambda item: (-aggregate[item], by_id[item].name, item))
    cases = []
    # Deterministic diagnostic poses target the joints that carry the most
    # weight on this mesh. They are stress probes, not imported animations.
    rotations = ((22.0, 0.0, 0.0), (0.0, 22.0, 0.0), (0.0, 0.0, 22.0))
    for bone_id, rotation in zip(candidates[:3], rotations):
        cases.append({"name": f"{by_id[bone_id].name} diagnostic bend",
                      "bone_id": bone_id, "rotation_degrees": list(rotation),
                      "translation": [0.0, 0.0, 0.0]})
    if not cases and rig.bones:
        cases.append({"name": "Rest pose", "bone_id": None,
                      "rotation_degrees": [0.0, 0.0, 0.0], "translation": [0.0, 0.0, 0.0]})
    return cases


def _pose_copy(rig, binding, rows, pose, cancel_event=None):
    posed_rig = copy.deepcopy(rig)
    posed_binding = SkinBinding(binding.skeleton_id, list(binding.rest_vertices), copy.deepcopy(rows),
                                copy.deepcopy(binding.source_weights), binding.binding_origin,
                                binding.mesh_to_skeleton_matrix)
    for bone in posed_rig.bones:
        bone.pose_translation = (0.0, 0.0, 0.0)
        bone.pose_rotation_degrees = (0.0, 0.0, 0.0)
    if pose["bone_id"] is not None:
        bone = next(item for item in posed_rig.bones if item.id == pose["bone_id"])
        bone.pose_translation = tuple(pose["translation"])
        bone.pose_rotation_degrees = tuple(pose["rotation_degrees"])
    return deformed_vertices(posed_rig, posed_binding, cancel_event=cancel_event)


def analyze_weight_reduction(
    scene: Scene,
    object_ids: tuple[str, ...] | list[str],
    *,
    max_influences: int = 4,
    displacement_tolerance: float = 0.01,
    cancel_event=None,
    progress: ProgressCallback | None = None,
) -> dict:
    """Prepare deterministic top-weight conversion and quantify pose error.

    The scene is read-only. Proposed weight arrays are returned for a detached
    export snapshot; applying the report to the live project is never needed.
    Diagnostic joint bends are synthetic stress poses, not source animations.
    """
    if type(max_influences) is not int or not 1 <= max_influences <= 4:
        raise WeightReductionError("Target influence limit must be from 1 through 4")
    if (isinstance(displacement_tolerance, bool)
            or not isinstance(displacement_tolerance, (int, float))
            or not math.isfinite(displacement_tolerance) or displacement_tolerance < 0):
        raise WeightReductionError("Displacement tolerance must be a finite non-negative value")
    try:
        scene.validate()
    except Exception as exc:
        raise WeightReductionError(f"Cannot optimize weights for an invalid scene: {exc}") from exc
    ids = tuple(dict.fromkeys(object_ids))
    if not ids:
        raise WeightReductionError("Select at least one skinned mesh")
    for object_id in ids:
        if object_id not in scene.objects:
            raise WeightReductionError("A selected mesh no longer exists")
    total_vertices = sum(len(scene.objects[item].mesh.vertices) for item in ids)
    completed = 0
    mesh_reports = []
    overrides: dict[str, list[dict[str, float]]] = {}
    all_pose_errors = []
    all_changed_vertex_maxima: list[float] = []
    total_affected = total_removed = 0
    for object_id in ids:
        check_cancelled(cancel_event)
        obj = scene.objects[object_id]
        binding = obj.skin_binding
        if binding is None:
            continue
        rig = scene.skeletons.get(binding.skeleton_id)
        if rig is None:
            raise WeightReductionError(f"{obj.name}: bound skeleton is unavailable")
        reduced_rows: list[dict[str, float]] = []
        changed_rows = []
        removed_influences = 0
        removed_mass = 0.0
        original_totals = []
        converted_totals = []
        for vertex_index, row in enumerate(binding.weights):
            if vertex_index % 256 == 0:
                check_cancelled(cancel_event)
                report_progress(progress, completed + vertex_index, max(1, total_vertices),
                                f"Reviewing weights: {obj.name}")
            original = {bone_id: float(weight) for bone_id, weight in row.items() if weight > 0.0}
            original_totals.append(sum(original.values()))
            ordered = sorted(original.items(), key=lambda item: (-item[1], item[0]))
            if len(ordered) > max_influences:
                kept = ordered[:max_influences]
                kept_total = sum(weight for _bone_id, weight in kept)
                if not math.isfinite(kept_total) or kept_total <= 0:
                    raise WeightReductionError(f"{obj.name}, vertex {vertex_index}: retained weights cannot be normalized")
                proposed = {bone_id: weight / kept_total for bone_id, weight in kept}
                removed = ordered[max_influences:]
                removed_influences += len(removed)
                removed_mass += sum(weight for _bone_id, weight in removed)
                changed_rows.append({
                    "vertex_index": vertex_index,
                    "original": [[bone_id, weight] for bone_id, weight in ordered],
                    "proposed": [[bone_id, weight] for bone_id, weight in sorted(proposed.items())],
                    "discarded_weight": sum(weight for _bone_id, weight in removed),
                })
            else:
                proposed = original
            reduced_rows.append(proposed)
            converted_totals.append(sum(proposed.values()))
        completed += len(binding.weights)
        if not changed_rows:
            continue
        poses = _pose_cases(rig, binding.weights)
        per_pose = []
        per_vertex_maximum = [0.0] * len(binding.weights)
        samples = []
        for pose_index, pose in enumerate(poses):
            check_cancelled(cancel_event)
            original_vertices = _pose_copy(rig, binding, binding.weights, pose, cancel_event)
            proposed_vertices = _pose_copy(rig, binding, reduced_rows, pose, cancel_event)
            distances = [math.dist(a, b) for a, b in zip(original_vertices, proposed_vertices)]
            if len(distances) != len(binding.weights):
                raise WeightReductionError(f"{obj.name}: deformation comparison changed the vertex count")
            for index, distance in enumerate(distances):
                per_vertex_maximum[index] = max(per_vertex_maximum[index], distance)
            maximum = max(distances, default=0.0)
            mean = sum(distances) / max(1, len(distances))
            rms = math.sqrt(sum(value * value for value in distances) / max(1, len(distances)))
            samples.append(distances)
            per_pose.append({"pose": pose["name"], "maximum_m": maximum,
                             "mean_m": mean, "rms_m": rms,
                             "vertices_over_tolerance": sum(value > displacement_tolerance for value in distances)})
            report_progress(progress, completed, max(1, total_vertices),
                            f"Comparing {obj.name}: diagnostic pose {pose_index + 1}/{len(poses)}")
        pooled = [value for row in samples for value in row]
        maximum = max(pooled, default=0.0)
        mean = sum(pooled) / max(1, len(pooled))
        rms = math.sqrt(sum(value * value for value in pooled) / max(1, len(pooled)))
        changed_over_tolerance = sum(value > displacement_tolerance for value in per_vertex_maximum)
        used_before = {bone_id for row in binding.weights for bone_id, weight in row.items() if weight > 0}
        used_after = {bone_id for row in reduced_rows for bone_id, weight in row.items() if weight > 0}
        bone_names = {bone.id: bone.name for bone in rig.bones}
        total_affected += len(changed_rows)
        total_removed += removed_influences
        all_pose_errors.extend(pooled)
        all_changed_vertex_maxima.extend(per_vertex_maximum)
        overrides[object_id] = reduced_rows
        mesh_reports.append({
            "object_id": object_id, "object_name": obj.name,
            "vertex_count": len(binding.weights), "affected_vertex_count": len(changed_rows),
            "removed_influence_count": removed_influences, "discarded_weight_mass": removed_mass,
            "original_palette_joint_count": len(used_before), "proposed_palette_joint_count": len(used_after),
            "removed_palette_joint_names": sorted(bone_names[bone_id] for bone_id in used_before - used_after),
            "original_weight_sum_min": min(original_totals, default=0.0),
            "original_weight_sum_max": max(original_totals, default=0.0),
            "proposed_weight_sum_min": min(converted_totals, default=0.0),
            "proposed_weight_sum_max": max(converted_totals, default=0.0),
            "maximum_displacement_m": maximum, "mean_displacement_m": mean,
            "rms_displacement_m": rms, "vertices_over_tolerance": changed_over_tolerance,
            "pose_samples": per_pose, "changed_vertices": changed_rows,
            "proposed_weights": reduced_rows,
            "source_weight_digest": _weights_digest(binding.weights),
        })
    total_error_count = len(all_pose_errors)
    pooled_max = max(all_pose_errors, default=0.0)
    return {
        "max_influences": max_influences,
        "displacement_tolerance_m": float(displacement_tolerance),
        "meshes": mesh_reports,
        "weight_overrides": overrides,
        "affected_vertex_count": total_affected,
        "removed_influence_count": total_removed,
        "maximum_displacement_m": pooled_max,
        "mean_displacement_m": sum(all_pose_errors) / max(1, total_error_count),
        "rms_displacement_m": math.sqrt(sum(value * value for value in all_pose_errors) / max(1, total_error_count)),
        "vertices_over_tolerance": sum(value > displacement_tolerance for value in all_changed_vertex_maxima),
        "poses_are_synthetic_diagnostic_bends": True,
    }


def apply_weight_reduction_to_export_snapshot(scene: Scene, report: Mapping) -> None:
    """Apply a previously reviewed proposal only to a detached export snapshot."""
    overrides = report.get("weight_overrides")
    meshes = report.get("meshes")
    if not isinstance(overrides, Mapping) or not isinstance(meshes, list):
        raise WeightReductionError("Weight conversion report is malformed")
    by_mesh = {item.get("object_id"): item for item in meshes if isinstance(item, Mapping)}
    if set(overrides) != set(by_mesh):
        raise WeightReductionError("Weight conversion report does not match its mesh list")
    for object_id, rows in overrides.items():
        obj = scene.objects.get(object_id)
        if obj is None or obj.skin_binding is None:
            raise WeightReductionError("The reviewed export mesh is missing its skin binding")
        entry = by_mesh[object_id]
        if _weights_digest(obj.skin_binding.weights) != entry.get("source_weight_digest"):
            raise WeightReductionError("Skin weights changed after the export preview; review the conversion again")
        if not isinstance(rows, list) or len(rows) != len(obj.skin_binding.weights):
            raise WeightReductionError("Proposed export weights do not match the mesh vertex count")
        rig = scene.skeletons.get(obj.skin_binding.skeleton_id)
        if rig is None:
            raise WeightReductionError("The reviewed export skeleton is missing")
        for index, row in enumerate(rows):
            if not isinstance(row, dict) or len(row) > report.get("max_influences", 0):
                raise WeightReductionError("Proposed export weights exceed the selected target limit")
            if not set(row).issubset(obj.skin_binding.weights[index]):
                raise WeightReductionError("Proposed export weights introduced a new bone assignment")
        obj.skin_binding.weights = copy.deepcopy(rows)
        try:
            obj.skin_binding.validate(len(obj.mesh.vertices), {bone.id for bone in rig.bones})
        except ValueError as exc:
            raise WeightReductionError(f"Proposed export weights failed validation: {exc}") from exc
    scene.validate()
