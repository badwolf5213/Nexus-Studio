# SPDX-License-Identifier: GPL-2.0-or-later
"""Standalone static-mesh COLLADA 1.4.1 export for viewer upload workflows."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from html import escape
import math
import os
from pathlib import Path
import re
import tempfile
from typing import Mapping

from .avatar_rig import CLASSIC_JOINTS, CLASSIC_PROFILE_ID, MAX_CLASSIC_JOINTS
from .avatar_shape import REFERENCE_ID as AVATAR_SHAPE_REFERENCE_ID
from .avatar_shape import evaluate_parameter_drivers, parameter_map, parameter_catalog
from .groups import surfaces_of
from .main_prim import main_first, main_of, upload_names
from .scene import Scene, SceneError, SceneObject
from .rigging import SkinBinding
from .smoothing import mesh_corner_normals
from .collada_roundtrip import controller_data_fingerprint, editable_geometry_fingerprint
from .viewport_render import ViewportRenderError, _transform_point, _world_matrices
from .task_control import ProgressCallback, check_cancelled, report_progress


# NLG Viewer COLLADA mesh import accepts polygon lists up to this many corners
# (crates/nexus-assets/src/import_mesh/collada.rs). Keep this export-side
# guard aligned so a DAE intended for that viewer is not silently rejected.
NLG_COLLADA_MAX_POLYGON_CORNERS = 4096
CLASSIC_AVATAR_MAX_INFLUENCES = 4
SL_MESH_JOINT_LIMIT = 110
EXPORT_PROFILES = ("sl_classic", "sl_bento", "sl_fitted", "opensim_custom")

# Public Second Life Bento and fitted-mesh joint labels, cross-checked against
# avatar_skeleton.xml and attributed in licenses/AVATAR_SKELETON_ATTRIBUTION.md.
# Used only to validate names; source skeleton data/hierarchy are not replaced.
_BENTO_FACE_JOINTS = frozenset("""
mFaceForeheadLeft mFaceForeheadCenter mFaceForeheadRight
mFaceEyebrowOuterLeft mFaceEyebrowCenterLeft mFaceEyebrowInnerLeft
mFaceEyebrowOuterRight mFaceEyebrowCenterRight mFaceEyebrowInnerRight
mFaceEyeLidUpperLeft mFaceEyeLidLowerLeft mFaceEyeLidUpperRight mFaceEyeLidLowerRight
mFaceEyeAltLeft mFaceEyeAltRight mFaceEyecornerInnerLeft mFaceEyecornerInnerRight
mFaceEar1Left mFaceEar2Left mFaceEar1Right mFaceEar2Right
mFaceNoseLeft mFaceNoseCenter mFaceNoseRight mFaceNoseBase mFaceNoseBridge
mFaceCheekUpperLeft mFaceCheekLowerLeft mFaceCheekUpperRight mFaceCheekLowerRight
mFaceJaw mFaceLipUpperLeft mFaceLipUpperCenter mFaceLipUpperRight
mFaceLipCornerLeft mFaceLipCornerRight mFaceTongueBase mFaceTongueTip
mFaceLipLowerLeft mFaceLipLowerCenter mFaceLipLowerRight
mFaceTeethLower mFaceTeethUpper mFaceChin mFaceJawShaper mFaceRoot
mSpine1 mSpine2 mSpine3 mSpine4 mWingsRoot mHindLimbsRoot mGroin
""".split()) | frozenset(
    f"mHand{finger}{number}{side}"
    for finger in ("Thumb", "Index", "Middle", "Ring", "Pinky")
    for number in (1, 2, 3) for side in ("Left", "Right")
) | frozenset(
    f"m{family}{number}{side}"
    for family, maximum in (("Wing", 4), ("HindLimb", 4))
    for number in range(1, maximum + 1) for side in ("Left", "Right")
) | frozenset(f"mTail{number}" for number in range(1, 7)) | frozenset(
    ("mWing4FanLeft", "mWing4FanRight")
)
_FITTED_COLLISION_JOINTS = frozenset("""
PELVIS BELLY CHEST NECK HEAD L_CLAVICLE L_UPPER_ARM L_LOWER_ARM L_HAND
R_CLAVICLE R_UPPER_ARM R_LOWER_ARM R_HAND L_UPPER_LEG L_LOWER_LEG L_FOOT
R_UPPER_LEG R_LOWER_LEG R_FOOT BUTT LEFT_PEC RIGHT_PEC LEFT_HANDLE RIGHT_HANDLE
LOWER_BACK UPPER_BACK
""".split())
_CLASSIC_NAMES = frozenset(name for name, *_ in CLASSIC_JOINTS)
_BENTO_NAMES = _CLASSIC_NAMES | _BENTO_FACE_JOINTS

_IMAGE_EXTENSIONS = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/bmp": "bmp",
    "image/tga": "tga",
    "image/x-tga": "tga",
    "image/jp2": "jp2",
    "image/j2k": "j2k",
    "image/j2c": "j2c",
}


def _texture_extension(payload: bytes, media_type: str | None) -> str:
    """Choose a viewer-readable sidecar extension without trusting asset names."""
    detected = None
    if payload.startswith(b"\x89PNG\r\n\x1a\n"):
        detected = "png"
    elif payload.startswith(b"\xff\xd8\xff"):
        detected = "jpg"
    elif payload.startswith(b"BM"):
        detected = "bmp"
    elif payload.startswith(b"\xff\x4f"):
        detected = "j2c"
    elif payload[4:12] == b"jP  \r\n\x87\n":
        detected = "jp2"

    declared = _IMAGE_EXTENSIONS.get((media_type or "").casefold())
    if detected and declared and detected != declared and {detected, declared} != {"j2c", "j2k"}:
        raise ColladaExportError(f"Diffuse texture data does not match its declared media type ({media_type})")
    extension = detected or declared
    if extension is None:
        raise ColladaExportError(
            "Diffuse texture format is unsupported; use PNG, JPEG, BMP, TGA or JPEG 2000 before COLLADA export"
        )
    return extension


def _write_texture_sidecar(path: Path, payload: bytes, *, cancel_event=None, progress: ProgressCallback | None = None) -> None:
    """Create a sidecar without overwriting an existing user file."""
    if path.is_symlink():
        raise ColladaExportError(f"Refusing to replace a texture symlink: {path.name}")
    if path.exists():
        if not path.is_file() or path.stat().st_size != len(payload):
            raise ColladaExportError(f"A different file already exists at texture path {path.name}")
        digest = hashlib.sha256()
        with path.open("rb") as existing:
            while chunk := existing.read(1024 * 1024):
                digest.update(chunk)
        if digest.hexdigest() != hashlib.sha256(payload).hexdigest():
            raise ColladaExportError(f"A different file already exists at texture path {path.name}")
        return

    temporary = None
    try:
        with tempfile.NamedTemporaryFile("wb", prefix=f".{path.name}.", suffix=".tmp", dir=path.parent, delete=False) as stream:
            temporary = stream.name
            for offset in range(0, len(payload), 1024 * 1024):
                check_cancelled(cancel_event)
                stream.write(payload[offset:offset + 1024 * 1024])
                report_progress(progress, offset + min(1024 * 1024, len(payload) - offset), len(payload), "Writing texture sidecars")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        temporary = None
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except OSError:
                pass


class ColladaExportError(ValueError):
    """Invalid scene data or an unsafe COLLADA export request."""


def _xml(value: str) -> str:
    return escape(value, quote=True)


def _collada_name(value: str) -> str:
    """Normalize display labels for COLLADA's NCName-typed name attributes."""
    normalized = re.sub(r"[^A-Za-z0-9_.-]", "_", value.strip())
    if not normalized or not re.match(r"[A-Za-z_]", normalized) or normalized.casefold().startswith("xml"):
        normalized = f"_{normalized}"
    return normalized


def _display_name_extra(value: str) -> str:
    return (
        '<extra><technique profile="NEXUS_STUDIO"><display_name>'
        f'{_xml(value)}</display_name></technique></extra>'
    )


def _rig_export_data(scene: Scene, obj: SceneObject):
    binding = obj.skin_binding
    if binding is None:
        return None
    try:
        rig = scene.skeletons[binding.skeleton_id]
    except KeyError as exc:
        raise ColladaExportError(f"{obj.name}: bound skeleton is missing") from exc
    try:
        rig.validate()
        binding.validate(len(obj.mesh.vertices), {bone.id for bone in rig.bones})
    except (ValueError, TypeError) as exc:
        raise ColladaExportError(f"{obj.name}: invalid skeleton or skin weights: {exc}") from exc
    unresolved_source_pose = [
        bone.name for bone in rig.bones
        if (set((bone.source_rig_matrices or {})) & {"rest_mat", "bind_mat"}
            or set((bone.source_rig_property_issues or {})) & {"rest_mat", "bind_mat"})
    ]
    if unresolved_source_pose:
        names = ", ".join(unresolved_source_pose[:8])
        remainder = len(unresolved_source_pose) - 8
        if remainder > 0:
            names += f", and {remainder} more"
        raise ColladaExportError(
            f"{obj.name}: rig contains preserved Blender rest_mat/bind_mat source matrices "
            f"({names}) whose coordinate basis and mesh bind relationship are not verified. "
            "Rigged DAE export is blocked to avoid an unverified bind-pose conversion; preserve the source "
            ".blend and use a rig without unresolved source pose metadata until a validated conversion is available."
        )
    if obj.id not in rig.bound_object_ids():
        raise ColladaExportError(f"{obj.name}: skeleton and mesh binding targets disagree")
    if any(row is None or not row for row in binding.weights):
        raise ColladaExportError(
            f"{obj.name}: every vertex needs at least one normalized bone weight before rigged COLLADA export"
        )
    return rig, binding


def _profile_errors(rig, palette, target_profile: str) -> list[str]:
    if target_profile not in EXPORT_PROFILES:
        raise ColladaExportError(f"Unknown rigged COLLADA target profile: {target_profile!r}")
    names = {bone.name for bone in palette}
    if target_profile == "sl_classic":
        if rig.profile_id != CLASSIC_PROFILE_ID:
            return ["the rig is not marked as the canonical Classic Avatar profile (26 joints)"]
        expected_parent = {name: parent for name, parent, *_ in CLASSIC_JOINTS}
        actual_parent = {bone.name: next((item.name for item in rig.bones if item.id == bone.parent_id), None)
                         for bone in rig.bones}
        expected_order = [name for name, *_ in CLASSIC_JOINTS]
        canonical = {name: (head, tail) for name, _parent, head, tail in CLASSIC_JOINTS}
        if (len(rig.bones) != MAX_CLASSIC_JOINTS or actual_parent != expected_parent
                or [bone.name for bone in rig.bones] != expected_order):
            return ["avatar skeleton names or hierarchy differ from the canonical classic profile"]
        if any(any(abs(value - reference) > 1e-4 for value, reference in zip(point, expected_point))
               for bone in rig.bones for point, expected_point in zip((bone.head, bone.tail), canonical[bone.name])):
            return ["classic rest joint positions differ from the canonical bind profile"]
    elif target_profile == "sl_bento":
        unsupported = sorted(names - _BENTO_NAMES)
        if unsupported:
            return ["weighted joints are not in the Second Life Classic/Bento name set: " + ", ".join(unsupported)]
    elif target_profile == "sl_fitted":
        allowed = _BENTO_NAMES | _FITTED_COLLISION_JOINTS
        unsupported = sorted(names - allowed)
        if unsupported:
            return ["weighted joints are not recognized Second Life Bento/Fitted names: " + ", ".join(unsupported)]
    return []


def _mesh_joint_palette(rig, binding, target_profile: str, object_name: str,
                        preserve_joint_names: list[str] | None = None):
    by_id = {bone.id: bone for bone in rig.bones}
    used_ids = {bone_id for row in binding.weights for bone_id, weight in row.items() if weight > 0.0}
    missing = used_ids - by_id.keys()
    if missing:
        raise ColladaExportError(f"{object_name}: weights reference missing joints")
    if preserve_joint_names is not None:
        by_name = {bone.name: bone for bone in rig.bones}
        if len(set(preserve_joint_names)) != len(preserve_joint_names):
            raise ColladaExportError(f"{object_name}: reviewed source joint palette contains duplicate names")
        if any(name not in by_name for name in preserve_joint_names):
            raise ColladaExportError(f"{object_name}: reviewed source joint palette no longer resolves to this skeleton")
        palette = [by_name[name] for name in preserve_joint_names]
        if not used_ids.issubset({bone.id for bone in palette}):
            raise ColladaExportError(
                f"{object_name}: edited weights reference joints outside the reviewed source palette; "
                "review an explicit skeleton mapping before export"
            )
    else:
        palette = [bone for bone in rig.bones if bone.id in used_ids]
    exported_ids = set(used_ids) | {bone.id for bone in palette}
    for bone in palette:
        parent_id = bone.parent_id
        while parent_id is not None and parent_id not in exported_ids:
            exported_ids.add(parent_id)
            parent_id = by_id[parent_id].parent_id
    exported_bones = [bone for bone in rig.bones if bone.id in exported_ids]
    controls = [bone.name for bone in rig.bones
                if bone.id in used_ids and (not bone.use_deform or bone.is_control)]
    if controls:
        raise ColladaExportError(
            f"{object_name}: control/non-deforming joints carry skin weights ({', '.join(controls)}); "
            "review the binding before export"
        )
    errors = _profile_errors(rig, exported_bones, target_profile)
    if errors:
        raise ColladaExportError(f"{object_name}: {errors[0]}")
    if len(palette) > SL_MESH_JOINT_LIMIT:
        raise ColladaExportError(
            f"{object_name}: {len(palette)} joints actually influence this mesh; Second Life's per-mesh "
            f"limit is {SL_MESH_JOINT_LIMIT}. Split the mesh by influence set or explicitly review weights; "
            "Nexus will not remove joints or weights automatically."
        )
    palette_index = {bone.id: index for index, bone in enumerate(palette)}
    counts = [len(row) for row in binding.weights]
    maximum_influences = max(counts, default=0)
    if maximum_influences > CLASSIC_AVATAR_MAX_INFLUENCES:
        raise ColladaExportError(
            f"{object_name}: a vertex uses {maximum_influences} influences; this target supports at most "
            f"{CLASSIC_AVATAR_MAX_INFLUENCES}. Reduce weights explicitly; Nexus will not discard them."
        )
    return palette, palette_index, counts, maximum_influences


def _fitted_mesh_report(rig, binding) -> dict[str, object]:
    """Describe collision-volume weight coverage without implying slider parity.

    Second Life permits a garment to use only the collision volumes useful to
    that garment. The report therefore describes the exact intersections
    between the pinned viewer shape subset and this mesh's positive weights;
    it does not impose a required-joint list.
    """
    bones_by_id = {bone.id: bone for bone in rig.bones}
    weighted_names = {
        bones_by_id[bone_id].name
        for row in binding.weights
        for bone_id, weight in row.items()
        if weight > 0.0 and bone_id in bones_by_id
    }
    weighted_volumes = sorted(weighted_names & _FITTED_COLLISION_JOINTS)
    skeleton_names = {bone.name for bone in rig.bones}
    definitions = parameter_map()
    evaluated, driver_report = evaluate_parameter_drivers(
        dict(rig.avatar_shape_values), rig.avatar_shape_sex,
        include_defaults=bool(rig.avatar_shape_xml_source_b64),
    )
    coverage = []
    active = []
    for parameter_id, record in sorted(definitions.items(), key=lambda item: int(item[0])):
        effects = sorted({item["name"] for item in record["collision_volumes"]})
        if not effects:
            continue
        present_effects = sorted(set(effects) & skeleton_names)
        weighted_effects = sorted(set(effects) & weighted_names)
        entry = {
            "id": parameter_id,
            "name": record["name"],
            "collision_volume_effects": effects,
            "present_collision_volume_effects": present_effects,
            "weighted_collision_volume_effects": weighted_effects,
            "missing_skeleton_collision_volume_effects": sorted(set(effects) - skeleton_names),
            "present_but_unweighted_collision_volume_effects": sorted(set(present_effects) - weighted_names),
            "mesh_uses_effect": bool(weighted_effects),
        }
        coverage.append(entry)
        value = evaluated.get(parameter_id, record["default"])
        if value != record["default"] and record["sex"] in {"all", rig.avatar_shape_sex}:
            active.append({**entry, "value": value, "default": record["default"]})

    catalog = parameter_catalog()
    generated = set(driver_report["generated"])
    unhandled_active = []
    for parameter_id, value in sorted(rig.avatar_shape_values.items(), key=lambda item: int(item[0])):
        if parameter_id in definitions or parameter_id in generated:
            continue
        variants = catalog.get(parameter_id, ())
        if variants and all(variant.get("kind") == "param_driver" for variant in variants):
            continue
        labels = sorted({variant.get("label") or variant.get("name") or "" for variant in variants if variant})
        unhandled_active.append({
            "id": parameter_id, "labels": labels, "value": value,
            "reason": "preserved shape value has no supported native rig/collision effect",
        })

    warnings = []
    if not weighted_volumes:
        warnings.append(
            "No Fitted Mesh collision-volume bones carry positive weights on this mesh; "
            "shape controls that act through collision volumes cannot deform it."
        )
    for effect in active:
        if not effect["mesh_uses_effect"]:
            warnings.append(
                f"Active shape parameter {effect['id']} ({effect['name']}) has no collision-volume "
                "effect weighted by this mesh."
            )
    if unhandled_active or driver_report["unsupported_targets"]:
        warnings.append(
            "One or more active shape values or driver effects are preserved but not evaluated by "
            "the supported standalone rig/collision subset."
        )
    warnings.append(
        "Fitted Mesh structural checks do not establish viewer shape parity: only the pinned "
        "viewer-derived rig/collision subset is previewed; legacy surface morphs and other "
        "appearance effects are not evaluated."
    )
    return {
        "viewer_shape_reference": AVATAR_SHAPE_REFERENCE_ID,
        "collision_bones_optional_per_mesh": True,
        "supported_rig_collision_parameter_count": len(definitions),
        "supported_collision_effect_parameter_count": len(coverage),
        "collision_effects_reaching_mesh_count": sum(item["mesh_uses_effect"] for item in coverage),
        "weighted_collision_volume_joint_names": weighted_volumes,
        "supported_collision_volume_names_absent_from_skeleton": sorted(
            {item["name"] for record in definitions.values() for item in record["collision_volumes"]}
            - skeleton_names
        ),
        "supported_collision_effect_coverage": coverage,
        "active_collision_effects": active,
        "unhandled_active_shape_parameters": unhandled_active,
        "unsupported_driver_targets": list(driver_report["unsupported_targets"]),
        "legacy_surface_morphs_evaluated": False,
        "viewer_shape_parity_verified": False,
        "warnings": warnings,
    }


def _collada_controller_review_approved(scene: Scene, obj: SceneObject) -> bool:
    """Require an explicit, persisted review decision before exporting imported DAE skin data."""
    metadata = obj.source_metadata or {}
    controller_meta = metadata.get("controller", {}) if isinstance(metadata, dict) else {}
    controller = obj.collada_skin_controller
    binding = obj.skin_binding
    unresolved = obj.unresolved_skin
    if (not isinstance(controller_meta, dict) or controller_meta.get("kind") != "skin"
            or controller_meta.get("status") != "parsed_unbound"):
        return False
    if (controller is None or controller.review_status != "ready_for_creator_review"
            or binding is None or binding.binding_origin not in {
                "user_approved_import", "creator_authored_override"
            }
            or unresolved is None or binding.skeleton_id not in scene.skeletons
            or len(controller.vertex_weight_indices) != len(obj.mesh.vertices)
            or controller.geometry_id != controller_meta.get("source_geometry_id")
            or not isinstance(metadata.get("source_document_asset_id"), str)
            or not metadata.get("source_document_asset_id", "").startswith("source:")
            or controller.source_document_asset_id != metadata.get("source_document_asset_id")):
        return False
    try:
        diagnostics = scene.unresolved_skin_diagnostics(obj.id, binding.skeleton_id)
    except (KeyError, ValueError, TypeError):
        return False
    candidates = diagnostics.get("candidates", [])
    if len(candidates) != 1:
        return False
    candidate_id = candidates[0].get("candidate_id")
    latest = next((item for item in reversed(unresolved.review_decisions)
                   if item.get("candidate_id") == candidate_id), None)
    if not (latest and latest.get("decision") == "approved"
            and latest.get("skeleton_id") == binding.skeleton_id
            and candidates[0].get("review_status") == "approved"):
        return False
    override = controller.creator_bind_override
    if override is None:
        return (binding.binding_origin == "user_approved_import"
                and binding.inverse_bind_overrides is None)
    if binding.binding_origin != "creator_authored_override":
        return False
    try:
        review = scene.collada_bind_override_review(obj.id, binding.skeleton_id)
    except (KeyError, ValueError, TypeError):
        return False
    if not review["approved"] or not override["approved"]:
        return False
    rig = scene.skeletons[binding.skeleton_id]
    expected = {
        bone.id: tuple(tuple(float(override["inverse_bind_matrices"][bone.name][row * 4 + column])
                             for column in range(4)) for row in range(4))
        for bone in rig.bones if bone.name in override["inverse_bind_matrices"]
    }
    return binding.inverse_bind_overrides == expected


def rigged_collada_preflight(scene: Scene, obj: SceneObject, target_profile: str = "sl_classic") -> dict[str, object]:
    """Validate actual per-mesh influences and profile naming before rigged DAE export.

    This verifies structural upload prerequisites only; it cannot determine
    whether the user's garment fit or weight distribution deforms well in a
    target viewer.
    """
    source_metadata = obj.source_metadata or {}
    controller_data = source_metadata.get("controller", {}) if isinstance(source_metadata, dict) else {}
    if (source_metadata.get("format") == "collada" and isinstance(controller_data, dict)
            and controller_data.get("kind") == "skin"
            and not _collada_controller_review_approved(scene, obj)):
        raise ColladaExportError(
            f"{obj.name}: source COLLADA skin controller is unbound or lacks a persisted creator approval; "
            "review the controller-to-geometry data and approve its joint mapping before rigged export"
        )
    data = _rig_export_data(scene, obj)
    if data is None:
        raise ColladaExportError(f"{obj.name}: mesh is not bound to a skeleton")
    rig, binding = data
    palette, _indices, counts, maximum_influences = _mesh_joint_palette(rig, binding, target_profile, obj.name)
    fitted_report = _fitted_mesh_report(rig, binding) if target_profile == "sl_fitted" else None
    warnings = []
    if fitted_report is not None:
        warnings.extend(fitted_report["warnings"])
    return {
        "profile_id": rig.profile_id,
        "target_profile": target_profile,
        "joint_count": len(rig.bones),
        "mesh_joint_count": len(palette),
        "vertex_count": len(binding.weights),
        "weighted_vertex_count": sum(bool(row) for row in binding.weights),
        "maximum_influences": maximum_influences,
        "joint_names": [bone.name for bone in palette],
        "unused_skeleton_bone_count": len(rig.bones) - len(palette),
        "collision_volume_joint_names": [bone.name for bone in palette if bone.name in _FITTED_COLLISION_JOINTS],
        "fitted_mesh_compatibility": fitted_report,
        "warnings": warnings,
        "source_inverse_bind_count": sum(
            bone.inverse_bind_matrix is not None and bone.inverse_bind_source == "source" for bone in palette
        ),
        "derived_inverse_bind_count": sum(
            bone.inverse_bind_matrix is not None and bone.inverse_bind_source == "derived_rest" for bone in palette
        ),
        "unknown_inverse_bind_count": sum(
            bone.inverse_bind_matrix is not None and bone.inverse_bind_source == "unknown" for bone in palette
        ),
        "fallback_inverse_bind_count": sum(bone.inverse_bind_matrix is None for bone in palette),
        "source_rest_matrix_count": sum(bone.rest_matrix is not None for bone in palette),
        "grid_compatibility_note": ("OpenSim grid capabilities vary; verify its mesh importer limits."
                                    if target_profile == "opensim_custom" else None),
        "structural_checks_passed": True,
    }


def _unchanged_controller_source_document(scene: Scene, obj: SceneObject,
                                          assets: Mapping[str, bytes] | None,
                                          target_profile: str) -> bytes | None:
    """Return the exact attached DAE only for a reviewed, unchanged source controller."""
    metadata = obj.source_metadata or {}
    controller = obj.collada_skin_controller
    binding = obj.skin_binding
    if (target_profile != "opensim_custom" or controller is None or binding is None
            or controller.creator_bind_override is not None
            or binding.inverse_bind_overrides is not None or assets is None
            or not isinstance(metadata, dict) or metadata.get("format") != "collada"):
        return None
    source_id = metadata.get("source_document_asset_id")
    if (metadata.get("source_document_object_count") != 1
            or not isinstance(source_id, str) or not source_id.startswith("source:")
            or controller.source_document_asset_id != source_id):
        return None
    try:
        payload = assets.get(source_id)
        if not isinstance(payload, bytes) or hashlib.sha256(payload).hexdigest() != source_id[7:]:
            return None
        if metadata.get("source_geometry_fingerprint") != editable_geometry_fingerprint(scene, obj):
            return None
        if metadata.get("source_controller_fingerprint") != controller_data_fingerprint(controller):
            return None
        if not _collada_controller_review_approved(scene, obj):
            return None
        if binding.mesh_to_skeleton_matrix is not None:
            return None
        rig = scene.skeletons[binding.skeleton_id]
        if any(bone.pose_translation != (0.0, 0.0, 0.0)
               or bone.pose_rotation_degrees != (0.0, 0.0, 0.0) for bone in rig.bones):
            return None
        if rig.avatar_shape_values:
            return None
        # The approval gate validates the persisted decision against the
        # current candidate. Here the active weights must also still equal
        # the controller's own indexed rows; any creator edit falls through
        # to the regular exporter.
        group_map_index = next((index for index, record_id in enumerate(
            obj.unresolved_skin.group_map_record_ids or ()) if record_id == controller.controller_id), None)
        if group_map_index is None:
            return None
        group_map = obj.unresolved_skin.group_maps[group_map_index]
        by_name = {bone.name.casefold(): bone.id for bone in rig.bones}
        mapping = [by_name.get(name.casefold()) for name in group_map]
        if any(item is None for item in mapping):
            return None
        palette_by_id = {bone.id: bone.name for bone in rig.bones}
        for vertex_index, pairs in enumerate(controller.vertex_weight_indices):
            expected = {}
            for joint_index, weight_index in pairs:
                name = controller.joint_names[joint_index]
                expected[name] = expected.get(name, 0.0) + controller.weight_values[weight_index]
            total = sum(expected.values())
            if total:
                expected = {name: value / total for name, value in expected.items() if value > 0.0}
            actual = {palette_by_id[bone_id]: value for bone_id, value in binding.weights[vertex_index].items()}
            if set(expected) != set(actual) or any(
                    not math.isclose(expected[name], actual[name], rel_tol=1e-7, abs_tol=1e-8)
                    for name in expected):
                return None
        return payload
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


def _creator_approved_collada_transfer_export_context(
    scene: Scene,
    obj: SceneObject,
    binding: SkinBinding,
    assets: Mapping[str, bytes] | None,
    world_matrices: Mapping[str, tuple[tuple[float, ...], ...]],
) -> tuple[tuple[tuple[float, ...], ...], list[str]] | None:
    """Validate and return the source-geometry conversion for a reviewed DAE transfer.

    A controller-to-Blender transfer can have a real local-coordinate rotation
    even while both object world transforms are identity. Its weights and
    inverse binds remain in the source controller frame. Export must therefore
    put the copied target geometry back into that same frame and retain the
    reviewed source palette. Otherwise vertices and inverse binds describe
    different coordinate spaces.
    """
    metadata = obj.source_metadata or {}
    transfer = metadata.get("creator_approved_collada_transfer") if isinstance(metadata, dict) else None
    if transfer is None and binding.controller_bind_globals is None:
        # Nearest-surface and nearest-vertex clothing transfers share this
        # binding origin but bind straight to the skeleton, like a manual
        # bind. Exact controller transfers always carry controller globals,
        # so one that lost its provenance still fails the checks below.
        return None
    if (binding.binding_origin != "creator_approved_transfer" or not isinstance(transfer, dict)
            or transfer.get("status") != "approved"
            or transfer.get("method") != "exact_verified_controller_geometry"):
        raise ColladaExportError(
            f"{obj.name}: creator-approved COLLADA transfer provenance is missing or unsupported; "
            "review the DAE-to-Blender binding again"
        )
    source_id = transfer.get("source_object_id")
    source = scene.objects.get(source_id) if isinstance(source_id, str) else None
    controller = source.collada_skin_controller if source is not None else None
    source_binding = source.skin_binding if source is not None else None
    if (source is None or source.mesh is None or controller is None or source_binding is None
            or source.unresolved_skin is None or binding.skeleton_id != source_binding.skeleton_id
            or binding.controller_bind_globals is None
            or binding.controller_bind_globals != source_binding.controller_bind_globals
            or transfer.get("source_controller_id") != controller.controller_id
            or transfer.get("source_geometry_id") != controller.geometry_id
            or transfer.get("source_controller_fingerprint") != controller_data_fingerprint(controller)):
        raise ColladaExportError(
            f"{obj.name}: transferred controller, skeleton, or bind context is stale or inconsistent"
        )
    if not _collada_controller_review_approved(scene, source):
        raise ColladaExportError(f"{obj.name}: the source DAE controller approval is no longer valid")
    try:
        source_binding_fingerprint = hashlib.sha256(json.dumps(
            source_binding.to_dict(), sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")).hexdigest()
    except (TypeError, ValueError, SceneError) as exc:
        raise ColladaExportError(f"{obj.name}: source controller binding is malformed: {exc}") from exc
    if transfer.get("source_binding_fingerprint") != source_binding_fingerprint:
        raise ColladaExportError(f"{obj.name}: source controller binding changed after transfer approval")

    source_asset_id = transfer.get("source_document_asset_id")
    if (not isinstance(source_asset_id, str) or not source_asset_id.startswith("source:")
            or controller.source_document_asset_id != source_asset_id
            or source.source_metadata.get("source_document_asset_id") != source_asset_id
            or assets is None or not isinstance(assets.get(source_asset_id), bytes)
            or hashlib.sha256(assets[source_asset_id]).hexdigest() != source_asset_id[7:]):
        raise ColladaExportError(f"{obj.name}: original DAE source attachment is missing or stale")
    if (source.source_metadata.get("source_geometry_fingerprint")
            != editable_geometry_fingerprint(scene, source)):
        raise ColladaExportError(f"{obj.name}: source controller geometry changed after transfer approval")

    identity = ((1.0, 0.0, 0.0, 0.0), (0.0, 1.0, 0.0, 0.0),
                (0.0, 0.0, 1.0, 0.0), (0.0, 0.0, 0.0, 1.0))
    if (any(abs(world_matrices[object_id][row][column] - identity[row][column]) > 1e-8
            for object_id in (source.id, obj.id)
            for row in range(4) for column in range(4))):
        raise ColladaExportError(
            f"{obj.name}: transferred source/target object transforms changed; apply or review transforms "
            "before exporting this controller-space transfer"
        )
    if (controller.bind_shape_matrix is None or len(controller.bind_shape_matrix) != 16
            or any(abs(float(value) - expected) > 1e-8
                   for value, expected in zip(controller.bind_shape_matrix,
                                              (1.0, 0.0, 0.0, 0.0,
                                               0.0, 1.0, 0.0, 0.0,
                                               0.0, 0.0, 1.0, 0.0,
                                               0.0, 0.0, 0.0, 1.0)))):
        raise ColladaExportError(
            f"{obj.name}: nonidentity or unknown source bind-shape conversion is not supported for transfer export"
        )
    if source_binding.mesh_to_skeleton_matrix is not None and any(
            abs(source_binding.mesh_to_skeleton_matrix[row][column] - identity[row][column]) > 1e-8
            for row in range(4) for column in range(4)):
        raise ColladaExportError(
            f"{obj.name}: source controller has an additional mesh-to-skeleton transform that this transfer "
            "export has not validated"
        )
    if len(source.mesh.vertices) != len(binding.rest_vertices):
        raise ColladaExportError(f"{obj.name}: transferred source/target geometry correspondence is stale")

    from .rigging import _inverse_affine_matrix
    from .skin_transfer import _fit_rigid_correspondence, _verify_polygon_partition
    try:
        _verify_polygon_partition(source.mesh.faces, obj.mesh.faces)
        source_to_target = _fit_rigid_correspondence(source.mesh.vertices, binding.rest_vertices)
        geometry_to_controller = _inverse_affine_matrix(
            source_to_target, "Verified DAE-controller to Blender geometry correspondence"
        )
    except (SceneError, ValueError, TypeError, OverflowError) as exc:
        raise ColladaExportError(f"{obj.name}: exact controller geometry correspondence failed: {exc}") from exc
    tolerance = transfer.get("tolerance_m")
    if (isinstance(tolerance, bool) or not isinstance(tolerance, (int, float))
            or not math.isfinite(tolerance) or not 0 < tolerance <= 1e-3):
        raise ColladaExportError(f"{obj.name}: stored controller transfer tolerance is invalid")
    residual = max((abs(_transform_point(source_to_target, source_point)[axis] - target_point[axis])
                    for source_point, target_point in zip(source.mesh.vertices, binding.rest_vertices)
                    for axis in range(3)), default=0.0)
    if residual > tolerance:
        raise ColladaExportError(
            f"{obj.name}: source/target geometry residual {residual:.9g} m exceeds reviewed "
            f"tolerance {tolerance:.9g} m"
        )
    if binding.mesh_to_skeleton_matrix is None or max(
            abs(binding.mesh_to_skeleton_matrix[row][column] - geometry_to_controller[row][column])
            for row in range(4) for column in range(4)) > 1e-7:
        raise ColladaExportError(
            f"{obj.name}: stored mesh-to-skeleton matrix does not match the verified controller geometry frame"
        )
    if len(set(controller.joint_names)) != len(controller.joint_names):
        raise ColladaExportError(f"{obj.name}: source DAE controller palette has duplicate names")
    rig = scene.skeletons.get(binding.skeleton_id)
    rig_names = {bone.name for bone in rig.bones} if rig is not None else set()
    if (rig is None or any(name not in rig_names for name in controller.joint_names)
            or any(bone.inverse_bind_matrix is None for bone in rig.bones
                   if bone.name in controller.joint_names)):
        raise ColladaExportError(f"{obj.name}: source controller palette or inverse-bind data is incomplete")
    return geometry_to_controller, list(controller.joint_names)


def _write_normal_source(stream, index: int, mesh, points, reflected: bool, cancel_event) -> list[int]:
    """Write the shading directions; return which one each face corner uses (none without smoothing)."""
    if not mesh.face_smoothing:
        return []
    side = -1.0 if reflected else 1.0  # a mirrored object is written with its corners reversed
    normals: dict[str, int] = {}
    corners = []
    for corner, normal in enumerate(mesh_corner_normals(mesh, points).tolist()):
        if corner % 8192 == 0:
            check_cancelled(cancel_event)
        text = " ".join(f"{round(side * value, 6) + 0.0:.6g}" for value in normal)
        corners.append(normals.setdefault(text, len(normals)))
    stream.write(f'<source id="normals-{index}"><float_array id="normals-array-{index}" count="{len(normals) * 3}">')
    stream.write(" ".join(normals))
    stream.write(f'</float_array><technique_common><accessor source="#normals-array-{index}" count="{len(normals)}" stride="3">')
    stream.write('<param name="X" type="float"/><param name="Y" type="float"/><param name="Z" type="float"/>')
    stream.write('</accessor></technique_common></source>')
    return corners


def _write_exact_source_document(path: str | os.PathLike[str], payload: bytes, *,
                                 cancel_event=None) -> Path:
    target = Path(path).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile("wb", prefix=f".{target.name}.", suffix=".tmp",
                                         dir=target.parent, delete=False) as stream:
            temporary = stream.name
            for offset in range(0, len(payload), 1024 * 1024):
                check_cancelled(cancel_event)
                stream.write(payload[offset:offset + 1024 * 1024])
            stream.flush()
            os.fsync(stream.fileno())
        check_cancelled(cancel_event)
        os.replace(temporary, target)
        temporary = None
        return target
    except (OSError, MemoryError) as exc:
        raise ColladaExportError(f"Could not preserve unchanged source COLLADA document: {exc}") from exc
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except OSError:
                pass


def _identity_matrix_values() -> str:
    return "1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1"


def _translation_matrix(head):
    x, y, z = head
    return ((1.0, 0.0, 0.0, x), (0.0, 1.0, 0.0, y),
            (0.0, 0.0, 1.0, z), (0.0, 0.0, 0.0, 1.0))


def _multiply_matrix(a, b):
    return tuple(tuple(sum(a[row][k] * b[k][column] for k in range(4)) for column in range(4))
                 for row in range(4))


def _inverse_affine(matrix):
    a = [list(matrix[row][:3]) + [1.0 if row == column else 0.0 for column in range(3)] for row in range(3)]
    for column in range(3):
        pivot = max(range(column, 3), key=lambda row: abs(a[row][column]))
        if abs(a[pivot][column]) <= 1e-12:
            raise ColladaExportError("A bone rest transform is singular")
        a[column], a[pivot] = a[pivot], a[column]
        divisor = a[column][column]
        a[column] = [value / divisor for value in a[column]]
        for row in range(3):
            if row != column:
                factor = a[row][column]
                a[row] = [a[row][index] - factor * a[column][index] for index in range(6)]
    linear = [row[3:] for row in a]
    offset = tuple(-sum(linear[row][column] * matrix[column][3] for column in range(3)) for row in range(3))
    return tuple(tuple(linear[row][column] for column in range(3)) + (offset[row],) for row in range(3)) + ((0.0, 0.0, 0.0, 1.0),)


def _matrix_values(matrix) -> str:
    return " ".join(f"{value:.9g}" for row in matrix for value in row)


def _rest_global(bone):
    return bone.rest_matrix or _translation_matrix(bone.head)


def _inverse_bind_values(bone, binding: SkinBinding) -> str:
    # Imported source bind matrices take precedence; synthesized fallback uses
    # the complete rest transform rather than translating away only the head.
    matrix = ((binding.inverse_bind_overrides or {}).get(bone.id)
              or bone.inverse_bind_matrix or _inverse_affine(_rest_global(bone)))
    return _matrix_values(matrix)


def export_collada(
    path: str | os.PathLike[str],
    scene: Scene,
    object_ids: tuple[str, ...] | None = None,
    *,
    assets: Mapping[str, bytes] | None = None,
    media_types: Mapping[str, str] | None = None,
    target_profile: str = "sl_classic",
    cancel_event=None,
    progress: ProgressCallback | None = None,
    joint_names: Mapping[str, list[str]] | None = None,
    material_order: Mapping[str, list] | None = None,
) -> Path:
    """Write a meter-based, Z-up COLLADA 1.4.1 mesh for viewer upload.

    Polygons and source scene geometry are preserved with transforms baked into
    positions. Diffuse images are written as content-addressed sidecar files and
    referenced through standard COLLADA image/material bindings. Rigged output
    uses a per-mesh joint palette and an explicit Classic, Bento, Fitted Mesh,
    or OpenSim custom profile. Animation remains a separate workflow.

    ``joint_names`` and ``material_order`` give LOD models the joints and the material names of the
    full model, by object ID: viewers compare those between the files.
    """
    try:
        scene.validate()
    except SceneError as exc:
        raise ColladaExportError(f"Cannot export invalid scene: {exc}") from exc
    selected = tuple(scene.objects) if object_ids is None else object_ids
    if not isinstance(selected, tuple) or not selected:
        raise ColladaExportError("Select one or more scene objects to export")
    if len(set(selected)) != len(selected):
        raise ColladaExportError("Select each scene object only once")
    if target_profile not in EXPORT_PROFILES:
        raise ColladaExportError(f"Unknown rigged COLLADA target profile: {target_profile!r}")
    objects = []
    for object_id in main_first(scene, surfaces_of(scene, selected)):
        if not isinstance(object_id, str) or object_id not in scene.objects:
            raise ColladaExportError(f"Unknown scene object: {object_id}")
        source_obj = scene.objects[object_id]
        if source_obj.unresolved_skin is not None and source_obj.skin_binding is None:
            raise ColladaExportError(
                f"{source_obj.name}: imported vertex weights still need an explicit group-map and skeleton binding; "
                "exporting this mesh now would omit its unresolved skin data"
            )
        source_metadata = source_obj.source_metadata or {}
        controller_data = source_metadata.get("controller", {}) if isinstance(source_metadata, dict) else {}
        if (source_metadata.get("format") == "collada" and isinstance(controller_data, dict)
                and controller_data.get("kind") == "skin"
                and not _collada_controller_review_approved(scene, source_obj)):
            raise ColladaExportError(
                f"{source_obj.name}: source COLLADA skin controller is unbound or lacks a persisted creator approval; "
                "review the controller-to-geometry data and approve its joint mapping before rigged export"
            )
        obj = SceneObject.from_dict(source_obj.to_dict())
        if obj.skin_binding is not None:
            _rig_export_data(scene, obj)
            # Export the immutable bind shape, not a temporary preview pose.
            obj.mesh.vertices = list(obj.skin_binding.rest_vertices)
        if obj.modifiers:
            obj.mesh = obj.shown_mesh()
            if obj.spline is not None:  # from here on it is an ordinary mesh
                obj.modifiers, obj.spline, obj.shape = [], None, None
        if any(len(face) > NLG_COLLADA_MAX_POLYGON_CORNERS for face in obj.mesh.faces):
            raise ColladaExportError(
                "NLG Viewer cannot import a COLLADA polygon with more than "
                f"{NLG_COLLADA_MAX_POLYGON_CORNERS:,} corners; triangulate or split the oversized polygon first"
            )
        objects.append(obj)
    if not objects:
        raise ColladaExportError("Lines and empty groups have no surface to export")
    # Before anything is baked: a viewer builds the linked object from these names, see main_prim.py.
    part_names = upload_names([_collada_name(obj.name.strip() or f"Object {index + 1}") for index, obj in enumerate(objects)],
                              main_of(scene, [obj.id for obj in objects]) is not None)
    # An explicitly reviewed, untouched imported skin controller can be
    # preserved byte-for-byte. This avoids re-authoring a valid source
    # controller from incomplete scene-level bind context. Any edit, pose,
    # unsupported profile, or stale provenance falls through to the normal
    # exporter and its existing checks.
    if len(objects) == 1:
        source_document = _unchanged_controller_source_document(
            scene, scene.objects[objects[0].id], assets, target_profile
        )
        if source_document is not None:
            check_cancelled(cancel_event)
            return _write_exact_source_document(path, source_document, cancel_event=cancel_event)
    try:
        world_matrices = _world_matrices(scene)
    except (ViewportRenderError, KeyError, OverflowError, ValueError) as exc:
        raise ColladaExportError(f"Cannot export object hierarchy: {exc}") from exc

    world_reflections = {}
    for obj in objects:
        matrix = world_matrices[obj.id]
        a, b, c = (tuple(matrix[row][column] for column in range(3)) for row in range(3))
        determinant = (
            a[0] * (b[1] * c[2] - b[2] * c[1])
            - a[1] * (b[0] * c[2] - b[2] * c[0])
            + a[2] * (b[0] * c[1] - b[1] * c[0])
        )
        if not math.isfinite(determinant) or determinant == 0.0:
            raise ColladaExportError(f"{obj.name}: world transform is not finite and invertible")
        world_reflections[obj.id] = determinant < 0.0

    transfer_export_contexts = {}
    for obj in objects:
        binding = obj.skin_binding
        if binding is None:
            continue
        transfer = (obj.source_metadata or {}).get("creator_approved_collada_transfer")
        if binding.binding_origin == "creator_approved_transfer" or transfer is not None:
            context = _creator_approved_collada_transfer_export_context(
                scene, obj, binding, assets, world_matrices
            )
            transfer_export_contexts[obj.id] = context

    rig_entries = []
    rig_by_object = {}
    for object_index, obj in enumerate(objects):
        data = _rig_export_data(scene, obj)
        if data is None:
            continue
        rig, binding = data
        preserve_joint_names = None
        source_controller = scene.objects[obj.id].collada_skin_controller
        source_metadata = scene.objects[obj.id].source_metadata or {}
        transfer_context = transfer_export_contexts.get(obj.id)
        if transfer_context is not None:
            preserve_joint_names = transfer_context[1]
        elif (target_profile == "opensim_custom" and source_controller is not None
                and isinstance(source_metadata, dict)
                and source_metadata.get("source_controller_fingerprint")
                == controller_data_fingerprint(source_controller)
                and _collada_controller_review_approved(scene, scene.objects[obj.id])):
            preserve_joint_names = list(source_controller.joint_names)
        palette, palette_index, _counts, _maximum = _mesh_joint_palette(
            rig, binding, target_profile, obj.name,
            preserve_joint_names=preserve_joint_names or (joint_names or {}).get(obj.id))
        controller_bind_globals = None
        if preserve_joint_names is not None:
            if binding.controller_bind_globals is None:
                raise ColladaExportError(
                    f"{obj.name}: reviewed source joint palette has no verified controller bind context"
                )
            controller_bind_globals = dict(binding.controller_bind_globals)
        if rig.id not in {entry["rig"].id for entry in rig_entries}:
            rig_index = len(rig_entries)
            entry = {"rig": rig, "index": rig_index,
                     "joint_ids": {bone.id: f"joint-{rig_index}-{index}" for index, bone in enumerate(rig.bones)},
                     "required_ids": set(), "controller_bind_globals": controller_bind_globals}
            rig_entries.append(entry)
        else:
            entry = next(item for item in rig_entries if item["rig"].id == rig.id)
            existing_context = entry["controller_bind_globals"]
            if ((existing_context is None) != (controller_bind_globals is None)
                    or (existing_context is not None and existing_context != controller_bind_globals)):
                raise ColladaExportError(
                    f"{obj.name}: meshes sharing a skeleton have incompatible controller bind contexts"
                )
        by_id = {bone.id: bone for bone in rig.bones}
        for bone in palette:
            cursor = bone
            while cursor is not None and cursor.id not in entry["required_ids"]:
                entry["required_ids"].add(cursor.id)
                cursor = by_id.get(cursor.parent_id) if cursor.parent_id else None
        if (entry["controller_bind_globals"] is not None
                and any(bone_id not in entry["controller_bind_globals"]
                        for bone_id in entry["required_ids"])):
            raise ColladaExportError(
                f"{obj.name}: controller bind context is incomplete for the exported joint hierarchy"
            )
        rig_by_object[obj.id] = (entry, binding, palette, palette_index)

    asset_payloads = assets or {}
    asset_types = media_types or {}
    texture_refs: dict[int, tuple[str, int]] = {}
    texture_payloads: dict[str, tuple[str, bytes]] = {}
    texture_indices: dict[str, int] = {}
    material_entries = []
    object_material_slots = []
    total_work = 1
    completed_work = 0
    next_effect = 0
    for object_index, obj in enumerate(objects):
        check_cancelled(cancel_event)
        mesh = obj.mesh
        face_materials = []
        face_indices_by_material: dict[str | None, list[int]] = {}
        for face_index in range(len(mesh.faces)):
            if face_index % 2048 == 0:
                check_cancelled(cancel_event)
            material_id = (mesh.face_material_ids[face_index] if mesh.face_material_ids else None) or obj.material_id
            face_materials.append(material_id)
            face_indices_by_material.setdefault(material_id, []).append(face_index)
        slot_ids = list(dict.fromkeys(face_materials)) or [obj.material_id]
        known = (material_order or {}).get(obj.id, [])
        numbered = [(known.index(material_id) if material_id in known else len(known) + place, material_id)
                    for place, material_id in enumerate(slot_ids)]
        slots = []
        for slot_index, material_id in sorted(numbered, key=lambda item: item[0]):
            effect_index = next_effect
            next_effect += 1
            symbol = (f"material-symbol-{object_index}" if slot_index == 0
                      else f"material-symbol-{object_index}-{slot_index}")
            entry = {
                "object_index": object_index,
                "slot_index": slot_index,
                "material_id": material_id,
                "effect_index": effect_index,
                "symbol": symbol,
                "face_indices": face_indices_by_material.get(material_id, []),
            }
            slots.append(entry)
            material_entries.append(entry)
            material = scene.materials.get(material_id) if material_id else None
            asset_id = material.texture_maps.get("diffuse") if material else None
            if not asset_id:
                continue
            if not mesh.active_uv_map or mesh.active_uv_map not in mesh.uv_maps:
                raise ColladaExportError(
                    f"{obj.name}: material {material.name!r} has a diffuse texture but the mesh has no active UV map"
                )
            payload = asset_payloads.get(asset_id)
            if not isinstance(payload, bytes) or not payload:
                raise ColladaExportError(f"Diffuse texture asset is missing from the project: {asset_id}")
            extension = _texture_extension(payload, asset_types.get(asset_id))
            digest = hashlib.sha256(payload).hexdigest()
            filename = f"NexusTexture_{digest}.{extension}"
            if filename not in texture_payloads:
                texture_indices[filename] = len(texture_payloads)
                texture_payloads[filename] = (digest, payload)
            texture_refs[effect_index] = (filename, texture_indices[filename])
        object_material_slots.append((face_materials, slots))

    total_work = sum(
        len(obj.mesh.vertices) + sum(len(face) for face in obj.mesh.faces)
        + (sum(len(face) for face in obj.mesh.faces) if obj.mesh.uv_maps.get(obj.mesh.active_uv_map or "") is not None else 0)
        for obj in objects
    ) + sum(len(payload) for _, payload in texture_payloads.values())

    target = Path(path).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    exported_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", newline="\n", prefix=f".{target.name}.",
            suffix=".tmp", dir=target.parent, delete=False,
        ) as stream:
            temporary = stream.name
            stream.write('<?xml version="1.0" encoding="utf-8"?>\n')
            stream.write('<COLLADA xmlns="http://www.collada.org/2005/11/COLLADASchema" version="1.4.1">\n')
            stream.write('<asset><contributor><authoring_tool>Nexus Studio</authoring_tool></contributor>'
                         f'<created>{exported_at}</created><modified>{exported_at}</modified>'
                         '<unit name="meter" meter="1"/><up_axis>Z_UP</up_axis></asset>\n')
            stream.write('<library_effects>\n')
            for entry in material_entries:
                check_cancelled(cancel_event)
                effect_index = entry["effect_index"]
                material = scene.materials.get(entry["material_id"]) if entry["material_id"] else None
                rgba = material.diffuse_color if material else (0.8, 0.8, 0.8, 1.0)
                color = " ".join(f"{component:.9g}" for component in rgba)
                texture = texture_refs.get(effect_index)
                if texture:
                    _, image_index = texture
                    stream.write(f'<effect id="effect-{effect_index}"><profile_COMMON>'
                                 f'<newparam sid="surface-{effect_index}"><surface type="2D"><init_from>image-{image_index}</init_from></surface></newparam>'
                                 f'<newparam sid="sampler-{effect_index}"><sampler2D><source>surface-{effect_index}</source></sampler2D></newparam>'
                                 f'<technique sid="common"><lambert><diffuse><texture texture="sampler-{effect_index}" texcoord="UVSET0"/></diffuse></lambert>'
                                 f'</technique></profile_COMMON></effect>\n')
                else:
                    stream.write(f'<effect id="effect-{effect_index}"><profile_COMMON><technique sid="common">'
                                 f'<lambert><diffuse><color>{color}</color></diffuse></lambert>'
                                 f'</technique></profile_COMMON></effect>\n')
            stream.write('</library_effects><library_geometries>\n')
            for index, obj in enumerate(objects):
                check_cancelled(cancel_event)
                mesh = obj.mesh
                mesh.validate()
                label = obj.name.strip() or f"Object {index + 1}"
                geometry_id = f"geometry-{index}"
                stream.write(f'<geometry id="{geometry_id}" name="{part_names[index]}"><mesh>')
                stream.write(f'<source id="positions-{index}"><float_array id="positions-array-{index}" count="{len(mesh.vertices) * 3}">')
                transfer_context = transfer_export_contexts.get(obj.id)
                matrix = transfer_context[0] if transfer_context is not None else world_matrices[obj.id]
                world_points = []
                for vertex_index, point in enumerate(mesh.vertices):
                    if vertex_index % 2048 == 0:
                        check_cancelled(cancel_event)
                        report_progress(progress, completed_work, total_work, "Writing COLLADA vertices")
                    world = _transform_point(matrix, point)
                    if any(not math.isfinite(value) or abs(value) > 3.402823466e38 for value in world):
                        raise ColladaExportError(
                            f"{obj.name}: transformed geometry exceeds the COLLADA float range"
                        )
                    world_points.append(world)
                    stream.write(" ".join(f"{value:.9g}" for value in world) + " ")
                    completed_work += 1
                stream.write(f'</float_array><technique_common><accessor source="#positions-array-{index}" count="{len(mesh.vertices)}" stride="3">')
                stream.write('<param name="X" type="float"/><param name="Y" type="float"/><param name="Z" type="float"/>')
                stream.write('</accessor></technique_common></source>')
                uv_faces = mesh.uv_maps.get(mesh.active_uv_map or "")
                if uv_faces is not None:
                    corner_count = sum(len(face) for face in mesh.faces)
                    stream.write(f'<source id="uv-{index}"><float_array id="uv-array-{index}" count="{corner_count * 2}">')
                    for uv_index, face_uvs in enumerate(uv_faces):
                        if uv_index % 2048 == 0:
                            check_cancelled(cancel_event)
                        for u, v in face_uvs:
                            stream.write(f"{u:.9g} {v:.9g} ")
                            completed_work += 1
                    stream.write(f'</float_array><technique_common><accessor source="#uv-array-{index}" count="{corner_count}" stride="2">')
                    stream.write('<param name="S" type="float"/><param name="T" type="float"/>')
                    stream.write('</accessor></technique_common></source>')
                corner_shading = _write_normal_source(
                    stream, index, mesh, world_points, world_reflections[obj.id], cancel_event)
                stream.write(f'<vertices id="vertices-{index}"><input semantic="POSITION" source="#positions-{index}"/></vertices>')
                _, slots = object_material_slots[index]
                uv_offsets = []
                running_uv_offset = 0
                for face in mesh.faces:
                    uv_offsets.append(running_uv_offset)
                    running_uv_offset += len(face)
                for entry in slots:
                    check_cancelled(cancel_event)
                    face_indices = entry["face_indices"]
                    if not face_indices and mesh.faces:
                        continue
                    stream.write(f'<polylist count="{len(face_indices)}" material="{entry["symbol"]}">')
                    stream.write(f'<input semantic="VERTEX" source="#vertices-{index}" offset="0"/>')
                    if uv_faces is not None:
                        stream.write(f'<input semantic="TEXCOORD" source="#uv-{index}" offset="1" set="0"/>')
                    if corner_shading:
                        stream.write(f'<input semantic="NORMAL" source="#normals-{index}" '
                                     f'offset="{2 if uv_faces is not None else 1}"/>')
                    stream.write('<vcount>')
                    stream.write(" ".join(str(len(mesh.faces[i])) for i in face_indices))
                    stream.write('</vcount><p>')
                    for face_index in face_indices:
                        if face_index % 2048 == 0:
                            check_cancelled(cancel_event)
                            report_progress(progress, completed_work, total_work, "Writing COLLADA faces")
                        face = mesh.faces[face_index]
                        corner_indices = range(len(face) - 1, -1, -1) if world_reflections[obj.id] else range(len(face))
                        for uv_corner in corner_indices:
                            vertex_index = face[uv_corner]
                            stream.write(str(vertex_index))
                            if uv_faces is not None:
                                stream.write(f" {uv_offsets[face_index] + uv_corner}")
                            if corner_shading:
                                stream.write(f" {corner_shading[uv_offsets[face_index] + uv_corner]}")
                            stream.write(" ")
                            completed_work += 1
                    stream.write('</p></polylist>')
                stream.write('</mesh></geometry>\n')
            stream.write('</library_geometries>')
            if rig_by_object:
                stream.write('<library_controllers>')
                for object_index, obj in enumerate(objects):
                    rig_data = rig_by_object.get(obj.id)
                    if rig_data is None:
                        continue
                    rig_entry, binding, palette, palette_index = rig_data
                    rig = rig_entry["rig"]
                    rig_index = rig_entry["index"]
                    joint_source = f"joints-{object_index}"
                    bind_source = f"bind-matrices-{object_index}"
                    weight_source = f"weights-{object_index}"
                    joint_names = " ".join(_xml(bone.name) for bone in palette)
                    inverse_binds = " ".join(_inverse_bind_values(bone, binding) for bone in palette)
                    weights_by_value: dict[float, int] = {}
                    packed_weights = []
                    packed_counts = []
                    for row_index, row in enumerate(binding.weights):
                        if row_index % 2048 == 0:
                            check_cancelled(cancel_event)
                        packed_counts.append(len(row))
                        for bone_id, value in row.items():
                            if value <= 0.0:
                                continue
                            if bone_id not in palette_index:
                                raise ColladaExportError(f"{obj.name}: skin data references a joint outside its mesh palette")
                            value = float(value)
                            weight_index = weights_by_value.get(value)
                            if weight_index is None:
                                weight_index = len(weights_by_value)
                                weights_by_value[value] = weight_index
                            packed_weights.extend((palette_index[bone_id], weight_index))
                    weight_values = " ".join(f"{value:.9g}" for value in weights_by_value)
                    stream.write(
                        f'<controller id="controller-{object_index}" name="{_collada_name(obj.name)}">'
                        f'<skin source="#geometry-{object_index}"><bind_shape_matrix>{_identity_matrix_values()}</bind_shape_matrix>'
                        f'<source id="{joint_source}"><Name_array id="{joint_source}-array" count="{len(palette)}">{joint_names}</Name_array>'
                        f'<technique_common><accessor source="#{joint_source}-array" count="{len(palette)}" stride="1">'
                        '<param name="JOINT" type="Name"/></accessor></technique_common></source>'
                        f'<source id="{bind_source}"><float_array id="{bind_source}-array" count="{len(palette) * 16}">{inverse_binds}</float_array>'
                        f'<technique_common><accessor source="#{bind_source}-array" count="{len(palette)}" stride="16">'
                        '<param name="TRANSFORM" type="float4x4"/></accessor></technique_common></source>'
                        f'<source id="{weight_source}"><float_array id="{weight_source}-array" count="{len(weights_by_value)}">{weight_values}</float_array>'
                        f'<technique_common><accessor source="#{weight_source}-array" count="{len(weights_by_value)}" stride="1">'
                        '<param name="WEIGHT" type="float"/></accessor></technique_common></source>'
                        f'<joints><input semantic="JOINT" source="#{joint_source}"/>'
                        f'<input semantic="INV_BIND_MATRIX" source="#{bind_source}"/></joints>'
                        f'<vertex_weights count="{len(binding.weights)}"><input semantic="JOINT" source="#{joint_source}" offset="0"/>'
                        f'<input semantic="WEIGHT" source="#{weight_source}" offset="1"/><vcount>'
                        f'{" ".join(str(value) for value in packed_counts)}</vcount><v>'
                        f'{" ".join(str(value) for value in packed_weights)}</v></vertex_weights></skin></controller>'
                    )
                stream.write('</library_controllers>')
            if texture_payloads:
                stream.write('<library_images>\n')
                for index, filename in enumerate(texture_payloads):
                    stream.write(f'<image id="image-{index}" name="{_xml(filename)}"><init_from>{_xml(filename)}</init_from></image>\n')
                stream.write('</library_images>')
            stream.write('<library_materials>\n')
            for entry in material_entries:
                index = entry["effect_index"]
                obj = objects[entry["object_index"]]
                material = scene.materials.get(entry["material_id"]) if entry["material_id"] else None
                label = material.name if material else (obj.name.strip() or f"Object {entry['object_index'] + 1}")
                stream.write(f'<material id="material-{index}" name="{_collada_name(label)}">'
                             f'<instance_effect url="#effect-{index}"/>{_display_name_extra(label)}</material>\n')
            stream.write('</library_materials>')
            stream.write('<library_visual_scenes><visual_scene id="scene" name="Nexus_Nexus_Scene">')
            for rig_entry in rig_entries:
                rig = rig_entry["rig"]
                joint_ids = rig_entry["joint_ids"]
                by_id = {bone.id: bone for bone in rig.bones}
                by_parent: dict[str | None, list] = {}
                for bone in rig.bones:
                    if bone.id in rig_entry["required_ids"]:
                        by_parent.setdefault(bone.parent_id, []).append(bone)

                def write_joint(bone):
                    joint_id = joint_ids[bone.id]
                    global_rest = (rig_entry["controller_bind_globals"].get(bone.id)
                                   if rig_entry["controller_bind_globals"] is not None else None)
                    global_rest = global_rest or _rest_global(bone)
                    parent = by_id.get(bone.parent_id) if bone.parent_id else None
                    parent_global = None
                    if parent is not None and rig_entry["controller_bind_globals"] is not None:
                        parent_global = rig_entry["controller_bind_globals"].get(parent.id)
                    local_rest = (_multiply_matrix(_inverse_affine(parent_global or _rest_global(parent)), global_rest)
                                  if parent else global_rest)
                    stream.write(
                        f'<node id="{joint_id}" sid="{_xml(bone.name)}" name="{_xml(bone.name)}" type="JOINT">'
                        f'<matrix>{_matrix_values(local_rest)}</matrix>'
                    )
                    for child in by_parent.get(bone.id, ()):
                        write_joint(child)
                    stream.write('</node>')

                stream.write(f'<node id="avatar-skeleton-{rig_entry["index"]}" name="{_collada_name(rig.name)}">')
                for root_bone in by_parent.get(None, ()):
                    write_joint(root_bone)
                stream.write('</node>')
            for index, obj in enumerate(objects):
                label = obj.name.strip() or f"Object {index + 1}"
                rig_data = rig_by_object.get(obj.id)
                if rig_data is None:
                    stream.write(f'<node id="node-{index}" name="{part_names[index]}"><instance_geometry url="#geometry-{index}">')
                else:
                    rig_entry, _binding, _palette, _palette_index = rig_data
                    root_bone = next(bone for bone in rig_entry["rig"].bones if bone.parent_id is None)
                    stream.write(f'<node id="node-{index}" name="{part_names[index]}"><instance_controller url="#controller-{index}">')
                    required_roots = [bone for bone in rig_entry["rig"].bones
                                      if bone.parent_id is None and bone.id in rig_entry["required_ids"]]
                    for skeleton_root in required_roots or [root_bone]:
                        stream.write(f'<skeleton>#{rig_entry["joint_ids"][skeleton_root.id]}</skeleton>')
                stream.write('<bind_material><technique_common>')
                for entry in object_material_slots[index][1]:
                    effect_index = entry["effect_index"]
                    stream.write(f'<instance_material symbol="{entry["symbol"]}" target="#material-{effect_index}">')
                    if effect_index in texture_refs:
                        stream.write(
                            '<bind_vertex_input semantic="UVSET0" '
                            'input_semantic="TEXCOORD" input_set="0"/>'
                        )
                    stream.write('</instance_material>')
                stream.write('</technique_common></bind_material>')
                closing = '</instance_geometry>' if rig_data is None else '</instance_controller>'
                stream.write(f'{closing}{_display_name_extra(label)}</node>')
            stream.write('</visual_scene></library_visual_scenes><scene><instance_visual_scene url="#scene"/></scene></COLLADA>\n')
            stream.flush()
            os.fsync(stream.fileno())
        check_cancelled(cancel_event)
        for filename, (_, payload) in texture_payloads.items():
            _write_texture_sidecar(target.parent / filename, payload, cancel_event=cancel_event, progress=progress)
        check_cancelled(cancel_event)
        report_progress(progress, total_work, total_work, "Finalizing COLLADA")
        os.replace(temporary, target)
        temporary = None
    except ColladaExportError:
        raise
    except (OSError, MemoryError) as exc:
        detail = "insufficient memory while writing geometry" if isinstance(exc, MemoryError) else str(exc)
        raise ColladaExportError(f"Could not write COLLADA export: {detail}") from exc
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except OSError:
                pass
    return target
