# SPDX-License-Identifier: GPL-2.0-or-later
"""Read-only comparison against a pinned Second Life Viewer skeleton."""

from __future__ import annotations

import copy
import hashlib
import json
import math
from functools import lru_cache
from importlib.resources import files
from typing import Any
import xml.etree.ElementTree as ET
import uuid

from .animation import AnimationClip, AnimationCurve, AnimationKeyframe
from .rigging import Bone, RiggingError, Skeleton, transform_provenance_summary


VIEWER_ANIMATION_PROFILE_ID = "secondlife_viewer_animation_133_6ecec638"
VIEWER_SKELETON_XML_SIZE_BYTES = 43_221
VIEWER_SKELETON_XML_SHA256 = "adf352f0f4a65f19cbfd4665fc71c0450bc0a23a489ac6eb52987e343f221e19"
MAX_VIEWER_SKELETON_XML_BYTES = 128 * 1024


@lru_cache(maxsize=1)
def _reference() -> dict[str, Any]:
    path = files("nexus_studio").joinpath("data/viewer_skeleton_compatibility.json")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RiggingError("Pinned Viewer skeleton compatibility reference is unavailable") from exc
    bones = data.get("bones")
    volumes = data.get("collision_volumes")
    if (data.get("schema_version") != 1
            or data.get("viewer_revision") != "6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7"
            or data.get("source_url") != (
                "https://github.com/secondlife/viewer/blob/"
                "6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7/"
                "indra/newview/character/avatar_skeleton.xml"
            )
            or data.get("license") != "LGPL-2.1-derived-reference-data"
            or data.get("source_asset") != {
                "path": "viewer/avatar_skeleton.xml",
                "size_bytes": VIEWER_SKELETON_XML_SIZE_BYTES,
                "sha256": VIEWER_SKELETON_XML_SHA256,
            }
            or not isinstance(bones, list) or len(bones) != 133
            or not isinstance(volumes, list) or len(volumes) != 26
            or len({item.get("name") for item in bones}) != len(bones)
            or len({item.get("name") for item in volumes}) != len(volumes)):
        raise RiggingError("Pinned Viewer skeleton compatibility reference failed validation")
    for item in [*bones, *volumes]:
        for key in ("position", "rotation_degrees", "scale"):
            vector = item.get(key)
            if (not isinstance(vector, list) or len(vector) != 3
                    or any(type(value) not in (int, float) or not math.isfinite(value)
                           for value in vector)):
                raise RiggingError("Pinned Viewer skeleton transform is invalid")
        if any(value == 0 for value in item["scale"]):
            raise RiggingError("Pinned Viewer skeleton scale is singular")
    return data


def _parse_viewer_skeleton_pivots(raw: bytes) -> dict[str, Any]:
    """Parse bounded pinned skeleton joint pivots and verify catalog identity."""
    if not isinstance(raw, bytes) or len(raw) > MAX_VIEWER_SKELETON_XML_BYTES:
        raise RiggingError("Pinned Viewer skeleton XML exceeds the supported size")
    if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
        raise RiggingError("Pinned Viewer skeleton XML cannot contain declarations")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise RiggingError("Pinned Viewer skeleton XML is malformed") from exc
    if (root.tag != "linden_skeleton" or root.get("version") != "2.0"
            or root.get("num_bones") != "133"):
        raise RiggingError("Pinned Viewer skeleton XML header is invalid")

    records: list[dict[str, Any]] = []

    def read_bone(element: ET.Element, parent: str | None):
        name = element.get("name")
        support = element.get("support")
        raw_pivot = element.get("pivot")
        if (not name or len(name) > 64 or support not in {"base", "extended"}
                or raw_pivot is None):
            raise RiggingError("Pinned Viewer skeleton joint is missing required fields")
        try:
            values = tuple(float(value) for value in raw_pivot.split())
        except (TypeError, ValueError) as exc:
            raise RiggingError("Pinned Viewer skeleton joint pivot is invalid") from exc
        if len(values) != 3 or any(not math.isfinite(value) for value in values):
            raise RiggingError("Pinned Viewer skeleton joint pivot is invalid")
        records.append({"name": name, "parent": parent, "support": support, "pivot": values})
        if len(records) > 133:
            raise RiggingError("Pinned Viewer skeleton contains too many joints")
        for child in element:
            if child.tag == "bone":
                read_bone(child, name)

    for element in root:
        if element.tag == "bone":
            read_bone(element, None)
    names = [record["name"] for record in records]
    if len(records) != 133 or len(set(names)) != len(names):
        raise RiggingError("Pinned Viewer skeleton joint names are incomplete or duplicated")

    expected = {item["name"]: item for item in _reference()["bones"]}
    actual = {record["name"]: record for record in records}
    if set(actual) != set(expected):
        raise RiggingError("Pinned Viewer skeleton joint names do not match the attributed catalog")
    for name, record in actual.items():
        reference = expected[name]
        if (record["parent"] != reference["parent"]
                or record["support"] != reference["support"]):
            raise RiggingError("Pinned Viewer skeleton hierarchy does not match the attributed catalog")
    return {
        "viewer_revision": _reference()["viewer_revision"],
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "source_size_bytes": len(raw),
        "bones": records,
    }


@lru_cache(maxsize=1)
def _viewer_skeleton_pivots() -> dict[str, Any]:
    path = files("nexus_studio").joinpath("data/viewer/avatar_skeleton.xml")
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise RiggingError("Pinned Viewer skeleton XML is unavailable") from exc
    if (len(raw) != VIEWER_SKELETON_XML_SIZE_BYTES
            or hashlib.sha256(raw).hexdigest() != VIEWER_SKELETON_XML_SHA256):
        raise RiggingError("Pinned Viewer skeleton XML bytes do not match the attributed source")
    return _parse_viewer_skeleton_pivots(raw)


def viewer_skeleton_skin_reference() -> dict[str, Any]:
    """Return detached pinned joint names, hierarchy, and Viewer pivot values."""
    return copy.deepcopy(_viewer_skeleton_pivots())


def viewer_skeleton_reference() -> dict[str, Any]:
    """Detached read-only copy of the attributed Viewer reference catalog."""
    return copy.deepcopy(_reference())


@lru_cache(maxsize=1)
def _viewer_bvh_aliases() -> dict[str, str]:
    """Pinned BVH-facing names carried by the Viewer skeleton aliases."""
    path = files("nexus_studio").joinpath("data/viewer_bvh_animation_aliases.json")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RiggingError("Pinned Viewer BVH alias reference is unavailable") from exc
    records = data.get("bones") if isinstance(data, dict) else None
    if (data.get("schema_version") != 1
            or data.get("viewer_revision") != _reference()["viewer_revision"]
            or not isinstance(records, list) or len(records) != 133):
        raise RiggingError("Pinned Viewer BVH alias reference failed validation")
    aliases = {}
    for record in records:
        if (not isinstance(record, dict) or not isinstance(record.get("name"), str)
                or not isinstance(record.get("bvh_name"), str)
                or not isinstance(record.get("source_aliases"), list)
                or record["bvh_name"] not in record["source_aliases"]):
            raise RiggingError("Pinned Viewer BVH alias entry is malformed")
        aliases[record["name"]] = record["bvh_name"]
    source_names = {item["name"] for item in _reference()["bones"]}
    if set(aliases) != source_names or aliases.get("mPelvis") != "hip":
        raise RiggingError("Pinned Viewer BVH aliases do not match the canonical animation skeleton")
    if len({alias.casefold() for alias in aliases.values()}) != len(aliases):
        raise RiggingError("Pinned Viewer BVH aliases are not unique")
    return aliases


def viewer_bvh_animation_aliases() -> dict[str, str]:
    """Return the pinned Viewer BVH token to canonical joint-name mapping."""
    return dict(_viewer_bvh_aliases())


def create_viewer_animation_skeleton(name: str = "Second Life Viewer Animation Skeleton") -> Skeleton:
    """Create a separate, unbound skeleton from the pinned 133-joint Viewer catalog."""
    if not isinstance(name, str) or not name.strip() or len(name) > 256:
        raise RiggingError("Viewer animation skeleton name must contain 1-256 characters")
    reference = _reference()
    records = reference["bones"]
    by_name = {item["name"]: item for item in records}
    ids = {item["name"]: str(uuid.uuid4()) for item in records}
    globals_by_name: dict[str, Any] = {}

    def global_matrix(bone_name):
        if bone_name in globals_by_name:
            return globals_by_name[bone_name]
        item = by_name[bone_name]
        local = _reference_matrix(item["position"], item["rotation_degrees"], item["scale"])
        parent_name = item["parent"]
        matrix = _multiply(global_matrix(parent_name), local) if parent_name else local
        globals_by_name[bone_name] = matrix
        return matrix

    children: dict[str, list[str]] = {item["name"]: [] for item in records}
    for item in records:
        if item["parent"] is not None:
            if item["parent"] not in children:
                raise RiggingError("Pinned Viewer skeleton references a missing parent")
            children[item["parent"]].append(item["name"])

    bones = []
    for item in records:
        bone_name = item["name"]
        matrix = global_matrix(bone_name)
        head = tuple(matrix[row][3] for row in range(3))
        child_names = children[bone_name]
        if child_names:
            child_matrix = global_matrix(child_names[0])
            tail = tuple(child_matrix[row][3] for row in range(3))
        else:
            tail = (head[0], head[1], head[2] + 0.02)
        if math.dist(head, tail) <= 1e-8:
            tail = (head[0], head[1], head[2] + 0.02)
        bones.append(Bone(
            id=ids[bone_name], name=bone_name,
            parent_id=ids[item["parent"]] if item["parent"] else None,
            head=head, tail=tail, rest_matrix=matrix, rest_transform_source="viewer_reference",
            standard_reference_matrix=matrix, reference_transform_source="viewer_reference",
        ))
    skeleton = Skeleton(str(uuid.uuid4()), name.strip(), bones=bones,
                        profile_id=VIEWER_ANIMATION_PROFILE_ID)
    skeleton.validate()
    if len([bone for bone in skeleton.bones if bone.parent_id is None]) != 1 \
            or skeleton.bones[0].name != "mPelvis":
        raise RiggingError("Pinned Viewer animation target must have one mPelvis root")
    if {bone.name for bone in skeleton.bones} & {item["name"] for item in reference["collision_volumes"]}:
        raise RiggingError("Collision-volume names cannot be included in the Viewer animation target")
    return skeleton


def create_viewer_arm_raise_clip(skeleton: Skeleton, *, name: str = "SL Bilateral Arm Raise") -> AnimationClip:
    """Create a neutral → raised → neutral clip on the explicit Viewer target."""
    if not isinstance(skeleton, Skeleton) or skeleton.profile_id != VIEWER_ANIMATION_PROFILE_ID:
        raise RiggingError("The arm-raise clip requires the explicitly selected canonical Viewer animation target")
    if not isinstance(name, str) or not name.strip() or len(name) > 256:
        raise RiggingError("Animation clip name must contain 1-256 characters")
    by_name = {bone.name: bone for bone in skeleton.bones}
    required = ("mShoulderLeft", "mElbowLeft", "mWristLeft",
                "mShoulderRight", "mElbowRight", "mWristRight")
    if any(joint_name not in by_name for joint_name in required):
        raise RiggingError("Canonical Viewer target is missing one or more bilateral arm joints")
    # Viewer skeleton coordinates: X forward, Y left, Z up. Local X rotations
    # raise the +/-Y arm chains; the BVH exporter converts this axis through
    # the loader's documented BVH↔Viewer frame matrix.
    peak = {"mShoulderLeft": 72.0, "mElbowLeft": -12.0, "mWristLeft": 5.0,
            "mShoulderRight": -72.0, "mElbowRight": 12.0, "mWristRight": -5.0}
    curves = [AnimationCurve(skeleton.id, by_name[joint_name].id, "rotation_euler", 0, [
        AnimationKeyframe(1.0, 0.0), AnimationKeyframe(25.0, value), AnimationKeyframe(49.0, 0.0),
    ]) for joint_name, value in peak.items()]
    clip = AnimationClip(str(uuid.uuid4()), name.strip(), 24.0, curves, source="viewer_canonical_example",
                         source_metadata={"target_profile": VIEWER_ANIMATION_PROFILE_ID,
                                          "viewer_revision": _reference()["viewer_revision"],
                                          "motion": "bilateral shoulder raise and return; elbow/wrist accents"})
    clip.validate()
    return clip


def create_viewer_walk_in_place_clip(skeleton: Skeleton, *, name: str = "SL Walk In Place") -> AnimationClip:
    """Create a one-second looping lower-body cycle on the canonical Viewer target."""
    if not isinstance(skeleton, Skeleton) or skeleton.profile_id != VIEWER_ANIMATION_PROFILE_ID:
        raise RiggingError("The walk clip requires the explicitly selected canonical Viewer animation target")
    if not isinstance(name, str) or not name.strip() or len(name) > 256:
        raise RiggingError("Animation clip name must contain 1-256 characters")
    by_name = {bone.name: bone for bone in skeleton.bones}
    required = ("mPelvis", "mHipLeft", "mKneeLeft", "mAnkleLeft",
                "mHipRight", "mKneeRight", "mAnkleRight")
    if any(joint_name not in by_name for joint_name in required):
        raise RiggingError("Canonical Viewer target is missing a required walk-cycle joint")
    # One second at 24 fps, sampled at eight equal phase intervals. The last
    # sample exactly repeats the first so BVH playback can loop without a seam.
    samples = {name: [] for name in ("mHipLeft", "mKneeLeft", "mAnkleLeft",
                                     "mHipRight", "mKneeRight", "mAnkleRight", "mPelvis")}
    for index in range(9):
        phase = 2.0 * math.pi * index / 8.0
        frame = float(1 + index * 3)
        left_hip = 22.0 * math.sin(phase)
        right_hip = -left_hip
        left_knee = 28.0 * max(0.0, -math.sin(phase))
        right_knee = 28.0 * max(0.0, math.sin(phase))
        left_ankle = -0.45 * left_knee - 8.0 * math.sin(phase)
        right_ankle = -0.45 * right_knee + 8.0 * math.sin(phase)
        values = {
            "mHipLeft": left_hip, "mKneeLeft": left_knee, "mAnkleLeft": left_ankle,
            "mHipRight": right_hip, "mKneeRight": right_knee, "mAnkleRight": right_ankle,
        }
        for joint_name, value in values.items():
            samples[joint_name].append((frame, value))
        # Small twice-per-step pelvis bob. Viewer Z-up maps through the BVH
        # conversion to its vertical channel without root translation over time.
        bob = 0.012 * (1.0 - math.cos(2.0 * phase)) * 0.5
        samples["mPelvis"].append((frame, bob))
    curves = [AnimationCurve(skeleton.id, by_name[joint_name].id, "rotation_euler", 1,
                             [AnimationKeyframe(frame, value) for frame, value in samples[joint_name]])
              for joint_name in ("mHipLeft", "mKneeLeft", "mAnkleLeft",
                                 "mHipRight", "mKneeRight", "mAnkleRight")]
    curves.append(AnimationCurve(skeleton.id, by_name["mPelvis"].id, "translation", 2,
                                 [AnimationKeyframe(frame, value) for frame, value in samples["mPelvis"]]))
    clip = AnimationClip(str(uuid.uuid4()), name.strip(), 24.0, curves, source="viewer_canonical_example",
                         source_metadata={"target_profile": VIEWER_ANIMATION_PROFILE_ID,
                                          "viewer_revision": _reference()["viewer_revision"],
                                          "motion": "looping walk-in-place; alternating hips/knees/ankles; small pelvis bob",
                                          "loop_endpoint": "first and last authored samples match"})
    clip.validate()
    return clip


def _multiply(a, b):
    return tuple(tuple(sum(a[row][k] * b[k][column] for k in range(4))
                       for column in range(4)) for row in range(4))


def _inverse(matrix):
    rows = [list(matrix[row][:3]) + [1.0 if row == column else 0.0 for column in range(3)]
            for row in range(3)]
    for column in range(3):
        pivot = max(range(column, 3), key=lambda row: abs(rows[row][column]))
        if abs(rows[pivot][column]) <= 1e-12:
            return None
        rows[pivot], rows[column] = rows[column], rows[pivot]
        divisor = rows[column][column]
        rows[column] = [value / divisor for value in rows[column]]
        for row in range(3):
            if row != column:
                factor = rows[row][column]
                rows[row] = [rows[row][i] - factor * rows[column][i] for i in range(6)]
    linear = [row[3:] for row in rows]
    offset = [-sum(linear[row][column] * matrix[column][3] for column in range(3))
              for row in range(3)]
    return tuple(tuple(linear[row][column] for column in range(3)) + (offset[row],)
                 for row in range(3)) + ((0.0, 0.0, 0.0, 1.0),)


def _reference_matrix(position, rotation_degrees, scale):
    x, y, z = (math.radians(value) for value in rotation_degrees)
    cx, sx, cy, sy, cz, sz = math.cos(x), math.sin(x), math.cos(y), math.sin(y), math.cos(z), math.sin(z)
    rotation = ((cz * cy, cz * sy * sx - sz * cx, cz * sy * cx + sz * sx),
                (sz * cy, sz * sy * sx + cz * cx, sz * sy * cx - cz * sx),
                (-sy, cy * sx, cy * cx))
    return tuple(tuple(rotation[row][column] * scale[column] for column in range(3))
                 + (position[row],) for row in range(3)) + ((0.0, 0.0, 0.0, 1.0),)


def _expected_bones(family: str) -> list[dict[str, Any]]:
    source = _reference()["bones"]
    if family not in {"classic", "bento", "fitted_mesh"}:
        raise RiggingError(f"Unknown Second Life skeleton family: {family}")
    selected = ([item for item in source if item["support"] == "base"]
                if family == "classic" else source)
    by_name = {item["name"]: item for item in source}
    selected_names = {item["name"] for item in selected}
    globals_by_name: dict[str, Any] = {}

    def global_matrix(name):
        if name in globals_by_name:
            return globals_by_name[name]
        item = by_name[name]
        local = _reference_matrix(item["position"], item["rotation_degrees"], item["scale"])
        parent = item["parent"]
        result = _multiply(global_matrix(parent), local) if parent else local
        globals_by_name[name] = result
        return result

    result = []
    for item in selected:
        parent_name = item["parent"]
        while parent_name is not None and parent_name not in selected_names:
            parent_name = by_name[parent_name]["parent"]
        global_child = global_matrix(item["name"])
        if parent_name is None:
            expected_local = global_child
        else:
            expected_local = _multiply(_inverse(global_matrix(parent_name)), global_child)
        result.append({**item, "profile_parent": parent_name,
                       "expected_local_matrix": expected_local})
    return result


def _compare_bones(skeleton: Skeleton, family: str, position_tolerance=0.001,
                   basis_tolerance=0.002) -> dict[str, Any]:
    expected = _expected_bones(family)
    actual_by_name = {bone.name: bone for bone in skeleton.bones}
    actual_by_id = {bone.id: bone for bone in skeleton.bones}
    expected_by_name = {item["name"]: item for item in expected}
    collision_names = {item["name"] for item in _reference()["collision_volumes"]}
    missing = sorted(set(expected_by_name) - set(actual_by_name))
    extras = sorted(set(actual_by_name) - set(expected_by_name) - collision_names)
    parent_mismatches = []
    transform_differences = []
    transform_unknown = []
    matched_names = set(expected_by_name) & set(actual_by_name)
    parent_matches = 0
    transform_matches = 0
    for name in sorted(matched_names):
        reference = expected_by_name[name]
        bone = actual_by_name[name]
        actual_parent = actual_by_id.get(bone.parent_id) if bone.parent_id else None
        actual_parent_name = actual_parent.name if actual_parent else None
        if actual_parent_name != reference["profile_parent"]:
            parent_mismatches.append({"bone": name, "expected": reference["profile_parent"],
                                      "actual": actual_parent_name, "status": "verified_mismatch"})
            continue
        parent_matches += 1
        if bone.rest_matrix is None or bone.rest_transform_source != "source":
            transform_unknown.append({"bone": name, "status": "unknown",
                                      "reason": "Imported source rest transform is unavailable or not marked source-authored."})
            continue
        if reference["profile_parent"] is None:
            actual_local = bone.rest_matrix
        else:
            if actual_parent is None or actual_parent.rest_matrix is None \
                    or actual_parent.rest_transform_source != "source":
                transform_unknown.append({"bone": name, "status": "unknown",
                                          "reason": "Parent source rest transform is unavailable."})
                continue
            inverse_parent = _inverse(actual_parent.rest_matrix)
            if inverse_parent is None:
                transform_unknown.append({"bone": name, "status": "ambiguous",
                                          "reason": "Parent rest transform is singular."})
                continue
            actual_local = _multiply(inverse_parent, bone.rest_matrix)
        expected_local = reference["expected_local_matrix"]
        position_error = max(abs(actual_local[row][3] - expected_local[row][3]) for row in range(3))
        basis_error = max(abs(actual_local[row][column] - expected_local[row][column])
                          for row in range(3) for column in range(3))
        if position_error <= position_tolerance and basis_error <= basis_tolerance:
            transform_matches += 1
        else:
            transform_differences.append({"bone": name, "status": "verified_difference",
                                          "position_error_m": position_error,
                                          "basis_max_error": basis_error})
    complete_structure = not missing and not parent_mismatches and not extras
    status = ("verified_match" if complete_structure and not transform_unknown
              and not transform_differences and transform_matches == len(expected) else
              "structure_match_transforms_unknown" if complete_structure and not transform_differences
              and transform_unknown else "partial" if matched_names else "no_match")
    return {"family": family, "expected_bones": len(expected), "matched_names": len(matched_names),
            "missing_bones": missing, "extra_bones": extras,
            "parent_matches": parent_matches, "parent_mismatches": parent_mismatches,
            "transform_matches": transform_matches,
            "transform_differences": transform_differences,
            "transform_unknown_or_ambiguous": transform_unknown,
            "status": status,
            "note": "Name matches alone do not establish skeleton identity or binding ownership."}


def _collision_report(skeleton: Skeleton, position_tolerance=0.001,
                      basis_tolerance=0.002) -> dict[str, Any]:
    expected = {item["name"]: item for item in _reference()["collision_volumes"]}
    by_name = {bone.name: bone for bone in skeleton.bones}
    by_id = {bone.id: bone for bone in skeleton.bones}
    results = []
    matched = 0
    for name, reference in sorted(expected.items()):
        bone = by_name.get(name)
        if bone is None:
            results.append({"name": name, "status": "verified_missing"})
            continue
        parent = by_id.get(bone.parent_id) if bone.parent_id else None
        if parent is None or parent.name != reference["parent"]:
            results.append({"name": name, "status": "verified_parent_mismatch",
                            "expected_parent": reference["parent"],
                            "actual_parent": parent.name if parent else None})
            continue
        if bone.rest_matrix is None or bone.rest_transform_source != "source" \
                or parent.rest_matrix is None or parent.rest_transform_source != "source":
            results.append({"name": name, "status": "unknown_transform"})
            continue
        inverse_parent = _inverse(parent.rest_matrix)
        if inverse_parent is None:
            results.append({"name": name, "status": "ambiguous_parent_transform"})
            continue
        actual_local = _multiply(inverse_parent, bone.rest_matrix)
        expected_local = _reference_matrix(reference["position"],
                                           reference["rotation_degrees"], reference["scale"])
        position_error = max(abs(actual_local[row][3] - expected_local[row][3]) for row in range(3))
        basis_error = max(abs(actual_local[row][column] - expected_local[row][column])
                          for row in range(3) for column in range(3))
        if position_error <= position_tolerance and basis_error <= basis_tolerance:
            matched += 1
            results.append({"name": name, "status": "verified_match",
                            "position_error_m": position_error, "basis_max_error": basis_error})
        else:
            results.append({"name": name, "status": "verified_difference",
                            "position_error_m": position_error, "basis_max_error": basis_error})
    return {"matched": matched, "expected": len(expected), "volumes": results,
            "note": "Collision-volume transforms are reported separately; a partial match does not verify the full skeleton."}


def skeleton_compatibility_report(skeleton: Skeleton) -> dict[str, Any]:
    """Compare imported structure to pinned SL families without mutating it."""
    if not isinstance(skeleton, Skeleton):
        raise RiggingError("Skeleton compatibility comparison requires a Skeleton")
    reference = _reference()
    from .viewer_collision_baselines import collision_baseline_status
    # Existing validation helpers normalize list-backed matrices in place.
    # Validate a detached copy so a diagnostic cannot change imported source data.
    provenance = transform_provenance_summary(copy.deepcopy(skeleton))
    return {"reference_id": reference["reference_id"], "source_url": reference["source_url"],
            "viewer_revision": reference["viewer_revision"],
            "tolerances": {"position_m": 0.001, "basis_max": 0.002},
            "families": {family: _compare_bones(skeleton, family)
                         for family in ("classic", "bento", "fitted_mesh")},
            "collision_volume_baseline": _collision_report(skeleton),
            "supported_shape_baseline_approval": collision_baseline_status(skeleton),
            "transform_provenance": provenance,
            "preservation_note": "Imported rest, bind, inverse-bind, joint-offset, Viewer-reference, and creator-approved data are evaluated independently. Missing source values remain unknown; this diagnostic changes no scene data."}


def format_skeleton_compatibility_report(report: dict[str, Any]) -> str:
    """Human-readable report text suitable for Avatar review UI."""
    lines = [f"Second Life Viewer skeleton reference: {report['viewer_revision']}",
             f"Source: {report['source_url']}",
             "Classic compares the 26 base joints with Bento spine intermediates folded out. "
             "Bento compares all 133 Viewer joints. Fitted Mesh uses that same joint reference; "
             "its 26 collision-volume transforms are listed separately.",
             "Family comparisons (reference data comparison, not Viewer runtime validation):"]
    for family, label in (("classic", "Classic"), ("bento", "Bento"), ("fitted_mesh", "Fitted Mesh")):
        item = report["families"][family]
        lines.append(f"\n{label}: {item['status']}; names {item['matched_names']}/{item['expected_bones']}, "
                     f"parents {item['parent_matches']}, transforms {item['transform_matches']}.")
        if item["missing_bones"]:
            lines.append("  Missing bones: " + ", ".join(item["missing_bones"]))
        if item["extra_bones"]:
            lines.append("  Extra bones: " + ", ".join(item["extra_bones"]))
        if item["parent_mismatches"]:
            lines.append("  Parent mismatches: " + "; ".join(
                f"{entry['bone']} expected {entry['expected']}, got {entry['actual']}"
                for entry in item["parent_mismatches"]))
        if item["transform_differences"]:
            lines.append("  Rest/local transform differences: " + "; ".join(
                f"{entry['bone']} position {entry['position_error_m']:.6g} m, "
                f"basis {entry['basis_max_error']:.6g}"
                for entry in item["transform_differences"]))
        if item["transform_unknown_or_ambiguous"]:
            lines.append(f"  Unknown/ambiguous local rest transforms: {len(item['transform_unknown_or_ambiguous'])}")
    collision = report["collision_volume_baseline"]
    lines.append(f"\nCollision-volume baseline: {collision['matched']}/{collision['expected']} exact transform matches.")
    for volume in collision["volumes"]:
        if volume["status"] != "verified_match":
            lines.append(f"  {volume['name']}: {volume['status']}")
    approved = report["supported_shape_baseline_approval"]
    lines.append(f"Supported shape baseline decision: {approved['status']} ({approved['matched']}/"
                 f"{approved['expected']} effect-subset transforms); {approved['message']}")
    provenance = report["transform_provenance"]
    lines.append("\nTransform provenance counts: " + ", ".join(
        f"{key.replace('_', ' ')}={value}" for key, value in provenance.items()
        if key in {"bones", "source_rest", "source_bind", "source_inverse_bind",
                   "reference_transforms", "source_joint_offsets", "unknown_bind_or_offset",
                   "source_rig_properties_detected", "source_rig_properties_preserved",
                   "source_rig_properties_unsupported"}))
    lines.extend(["", report["preservation_note"],
                  "Bone-name or hierarchy similarity does not prove mesh-weight ownership, bind compatibility, or in-world behavior."])
    return "\n".join(lines)
