# SPDX-License-Identifier: GPL-2.0-or-later
"""Pinned Second Life Viewer collision-volume reference transforms.

The catalog is reference data, not an instruction to rewrite an imported rig.
Only an exact hierarchy/transform match or a fingerprinted creator approval
enables its use for additive shape deltas.
"""

from __future__ import annotations

import hashlib
import json
import math
import copy
from functools import lru_cache
from importlib.resources import files
from typing import Any

from .rigging import RiggingError, Skeleton


@lru_cache(maxsize=1)
def _catalog() -> dict[str, Any]:
    path = files("aurora_standalone").joinpath("data/viewer_collision_baselines.json")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RiggingError("Pinned Viewer collision baseline catalog is unavailable") from exc
    if (data.get("schema_version") != 1 or len(data.get("collision_volumes", ())) != 24
            or data.get("viewer_revision") != "6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7"):
        raise RiggingError("Pinned Viewer collision baseline catalog failed validation")
    records = data["collision_volumes"]
    if len({item.get("name") for item in records}) != len(records):
        raise RiggingError("Pinned Viewer collision baseline names are not unique")
    for item in records:
        for field in ("position", "rotation_degrees", "scale"):
            vector = item.get(field)
            if (not isinstance(vector, list) or len(vector) != 3
                    or any(type(value) not in (int, float) or not math.isfinite(value)
                           for value in vector)):
                raise RiggingError("Pinned Viewer collision baseline transform is invalid")
        if any(value <= 0 for value in item["scale"]):
            raise RiggingError("Pinned Viewer collision baseline scale must be positive")
    return data


def collision_volume_baselines() -> dict[str, dict[str, Any]]:
    """Return detached records keyed by the exact Viewer collision-volume name."""
    return {item["name"]: copy.deepcopy(item) for item in _catalog()["collision_volumes"]}


def collision_baseline_reference() -> str:
    return _catalog()["reference_id"]


def _multiply(a, b):
    return tuple(tuple(sum(a[row][k] * b[k][column] for k in range(4))
                       for column in range(4)) for row in range(4))


def _inverse(matrix):
    rows = [list(matrix[row][:3]) + [1.0 if row == column else 0.0 for column in range(3)]
            for row in range(3)]
    for column in range(3):
        pivot = max(range(column, 3), key=lambda row: abs(rows[row][column]))
        if abs(rows[pivot][column]) <= 1e-12:
            raise RiggingError("Viewer baseline comparison found a singular rest transform")
        rows[pivot], rows[column] = rows[column], rows[pivot]
        scale = rows[column][column]
        rows[column] = [value / scale for value in rows[column]]
        for row in range(3):
            if row == column:
                continue
            factor = rows[row][column]
            rows[row] = [rows[row][index] - factor * rows[column][index]
                         for index in range(6)]
    linear = [row[3:] for row in rows]
    offset = [-sum(linear[row][column] * matrix[column][3] for column in range(3))
              for row in range(3)]
    return tuple(tuple(linear[row][column] for column in range(3)) + (offset[row],)
                 for row in range(3)) + ((0.0, 0.0, 0.0, 1.0),)


def _reference_matrix(position, rotation_degrees, scale):
    x, y, z = (math.radians(value) for value in rotation_degrees)
    cx, sx, cy, sy, cz, sz = math.cos(x), math.sin(x), math.cos(y), math.sin(y), math.cos(z), math.sin(z)
    # Same column-vector Z*Y*X Euler composition used by Aurora's rig evaluator.
    rotation = ((cz * cy, cz * sy * sx - sz * cx, cz * sy * cx + sz * sx),
                (sz * cy, sz * sy * sx + cz * cx, sz * sy * cx - cz * sx),
                (-sy, cy * sx, cy * cx))
    return tuple(tuple(rotation[row][column] * scale[column] for column in range(3))
                 + (position[row],) for row in range(3)) + ((0.0, 0.0, 0.0, 1.0),)


def _skeleton_fingerprint(skeleton: Skeleton) -> str:
    by_name = {bone.name: bone for bone in skeleton.bones}
    by_id = {bone.id: bone for bone in skeleton.bones}
    signature = []
    for name in sorted(collision_volume_baselines()):
        bone = by_name.get(name)
        if bone is None:
            signature.append((name, None))
            continue
        parent = by_id.get(bone.parent_id) if bone.parent_id else None
        signature.append((name, bone.id, parent.name if parent else None,
                          parent.id if parent else None,
                          [list(row) for row in parent.rest_matrix]
                          if parent and parent.rest_matrix else None,
                          [list(row) for row in bone.rest_matrix] if bone.rest_matrix else None))
    encoded = json.dumps((skeleton.id, signature), sort_keys=True,
                         separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(encoded).hexdigest()


def _reference_comparison(skeleton: Skeleton, *, position_tolerance=0.001,
                          basis_tolerance=0.002) -> dict[str, Any]:
    by_name = {bone.name: bone for bone in skeleton.bones}
    by_id = {bone.id: bone for bone in skeleton.bones}
    mismatches = []
    matched = 0
    for name, record in sorted(collision_volume_baselines().items()):
        bone = by_name.get(name)
        if bone is None:
            mismatches.append(f"missing collision volume {name}")
            continue
        parent = by_id.get(bone.parent_id) if bone.parent_id else None
        if parent is None or parent.name != record["parent"]:
            mismatches.append(f"{name}: expected parent {record['parent']!r}")
            continue
        if bone.rest_matrix is None:
            mismatches.append(f"{name}: no imported rest matrix")
            continue
        if parent.rest_matrix is None:
            mismatches.append(f"{name}: parent {parent.name} has no rest matrix")
            continue
        parent_global = parent.rest_matrix
        try:
            local = _multiply(_inverse(parent_global), bone.rest_matrix)
        except RiggingError:
            mismatches.append(f"{name}: singular parent rest matrix")
            continue
        expected = _reference_matrix(record["position"], record["rotation_degrees"], record["scale"])
        position_error = max(abs(local[row][3] - expected[row][3]) for row in range(3))
        basis_error = max(abs(local[row][column] - expected[row][column])
                          for row in range(3) for column in range(3))
        if position_error > position_tolerance or basis_error > basis_tolerance:
            mismatches.append(f"{name}: local transform differs (position {position_error:.6g} m, "
                              f"basis {basis_error:.6g})")
        else:
            matched += 1
    return {"matched": matched, "expected": len(collision_volume_baselines()),
            "mismatches": mismatches, "fingerprint": _skeleton_fingerprint(skeleton)}


def collision_baseline_status(skeleton: Skeleton) -> dict[str, Any]:
    """Report exact Viewer evidence or a current creator-approved assignment."""
    comparison = _reference_comparison(skeleton)
    assignment = skeleton.collision_baseline_assignment
    if comparison["matched"] == comparison["expected"] and not comparison["mismatches"]:
        return {**comparison, "status": "verified_match", "active": True,
                "message": "All 24 supported collision volumes match the pinned Viewer hierarchy and local transforms."}
    if assignment:
        if assignment["fingerprint"] != comparison["fingerprint"]:
            return {**comparison, "status": "stale_approval", "active": False,
                    "message": "Skeleton collision transforms changed after approval; review the baseline again."}
        if assignment["reference"] == collision_baseline_reference():
            return {**comparison, "status": "creator_approved", "active": True,
                    "message": "Creator approved the pinned Viewer baseline for this exact skeleton state."}
    return {**comparison, "status": "ambiguous", "active": False,
            "message": "Imported skeleton does not exactly match all pinned Viewer collision-volume transforms."}


def approve_collision_baseline(skeleton: Skeleton, confirmation: str) -> dict[str, Any]:
    skeleton.validate()
    if confirmation != "I confirm this rig uses the standard Second Life collision baseline":
        raise RiggingError("Explicit Second Life collision-baseline confirmation is required")
    available = {bone.name for bone in skeleton.bones}
    if not (available & set(collision_volume_baselines())):
        raise RiggingError("This rig contains no named Viewer collision-volume bones to approve")
    comparison = _reference_comparison(skeleton)
    skeleton.collision_baseline_assignment = {
        "reference": collision_baseline_reference(),
        "status": "creator_approved",
        "fingerprint": comparison["fingerprint"],
        "basis": "creator_explicit_confirmation",
    }
    return collision_baseline_status(skeleton)
