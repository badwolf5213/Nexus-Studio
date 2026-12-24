# SPDX-License-Identifier: GPL-2.0-or-later
"""Nexus-owned skeleton and first-pass linear translation skin data."""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
import math
import operator
from typing import Any, Mapping
import uuid


Vec3 = tuple[float, float, float]
Mat4 = tuple[tuple[float, float, float, float], ...]
MAX_BONES = 256
# Preserve DCC source weights internally up to the full bounded skeleton size.
# Viewer-specific exporters enforce their own smaller influence limits.
MAX_INFLUENCES = MAX_BONES


def weight_color(value: float) -> tuple[float, float, float, float]:
    """Nexus's blue-cyan-green-yellow-red skin-weight heat ramp."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise RiggingError("Weight visualization requires a finite value")
    value = min(1.0, max(0.0, float(value)))
    stops = ((0.0, (0.05, 0.18, 1.0)), (0.25, (0.0, 0.9, 1.0)),
             (0.5, (0.0, 0.85, 0.12)), (0.75, (1.0, 0.92, 0.0)),
             (1.0, (0.95, 0.03, 0.02)))
    for (start, first), (end, second) in zip(stops, stops[1:]):
        if value <= end:
            amount = (value - start) / (end - start)
            return tuple(first[index] + (second[index] - first[index]) * amount
                         for index in range(3)) + (1.0,)
    return (*stops[-1][1], 1.0)


class RiggingError(ValueError):
    """Invalid skeleton, binding, or skin-weight data."""


@dataclass
class ColladaSkinControllerData:
    """Parsed COLLADA skin data retained independently from an approved binding."""

    controller_id: str
    geometry_id: str
    joint_names: list[str]
    inverse_bind_matrices: list[list[float]]
    weight_values: list[float]
    vertex_weight_indices: list[list[list[int]]]
    bind_shape_matrix: list[float] | None
    skeleton_refs: list[str]
    source_document_asset_id: str | None = None
    review_status: str = "blocked"
    review_blockers: list[str] = field(default_factory=list)
    # Separate creator-authored matrices are never written over the imported
    # source inverse-bind records above.
    creator_bind_override: dict[str, Any] | None = None

    def validate(self, vertex_count: int) -> None:
        if (not isinstance(self.controller_id, str) or not self.controller_id or len(self.controller_id) > 512
                or not isinstance(self.geometry_id, str) or not self.geometry_id or len(self.geometry_id) > 512):
            raise RiggingError("COLLADA skin controller or geometry identifier is invalid")
        if (not isinstance(self.joint_names, list) or not 1 <= len(self.joint_names) <= 100_000
                or any(not isinstance(name, str) or not name.strip() or len(name) > 512
                       for name in self.joint_names)):
            raise RiggingError("COLLADA controller joint names are missing or oversized")
        if (not isinstance(self.inverse_bind_matrices, list)
                or len(self.inverse_bind_matrices) != len(self.joint_names)):
            raise RiggingError("COLLADA inverse-bind matrices do not match the controller joint palette")
        for matrix in self.inverse_bind_matrices:
            if (not isinstance(matrix, list) or len(matrix) != 16
                    or any(isinstance(value, bool) or not isinstance(value, (int, float))
                           or not math.isfinite(value) for value in matrix)):
                raise RiggingError("COLLADA inverse-bind matrix is malformed or nonfinite")
            if any(abs(matrix[index] - expected) > 1e-8
                   for index, expected in zip((12, 13, 14, 15), (0.0, 0.0, 0.0, 1.0))):
                raise RiggingError("COLLADA inverse-bind matrix is not affine")
            affine = tuple(tuple(float(matrix[row * 4 + column]) for column in range(4))
                           for row in range(4))
            if abs(_determinant3(affine)) <= 1e-12:
                raise RiggingError("COLLADA inverse-bind matrix is singular")
        if self.bind_shape_matrix is not None:
            matrix = self.bind_shape_matrix
            if (not isinstance(matrix, list) or len(matrix) != 16
                    or any(isinstance(value, bool) or not isinstance(value, (int, float))
                           or not math.isfinite(value) for value in matrix)
                    or any(abs(matrix[index] - expected) > 1e-8
                           for index, expected in zip((12, 13, 14, 15), (0.0, 0.0, 0.0, 1.0)))):
                raise RiggingError("COLLADA bind-shape matrix is malformed or nonfinite")
        if (not isinstance(self.weight_values, list) or len(self.weight_values) > 60_000_000
                or any(isinstance(value, bool) or not isinstance(value, (int, float))
                       or not math.isfinite(value) or not 0.0 <= value <= 1.0
                       for value in self.weight_values)):
            raise RiggingError("COLLADA weight source is malformed, nonfinite, or out of range")
        if (not isinstance(self.vertex_weight_indices, list) or len(self.vertex_weight_indices) != vertex_count
                or vertex_count > 10_000_000):
            raise RiggingError("COLLADA vertex-weight rows do not match the associated geometry")
        total_influences = 0
        for row in self.vertex_weight_indices:
            if not isinstance(row, list) or len(row) > 1024:
                raise RiggingError("COLLADA vertex-weight row exceeds the influence safety limit")
            total_influences += len(row)
            for pair in row:
                if (not isinstance(pair, list) or len(pair) != 2
                        or type(pair[0]) is not int or not 0 <= pair[0] < len(self.joint_names)
                        or type(pair[1]) is not int or not 0 <= pair[1] < len(self.weight_values)):
                    raise RiggingError("COLLADA vertex weights reference an invalid joint or weight index")
        if total_influences > 60_000_000:
            raise RiggingError("COLLADA controller exceeds the total influence safety limit")
        if (not isinstance(self.skeleton_refs, list) or len(self.skeleton_refs) > 2048
                or any(not isinstance(value, str) or not value or len(value) > 512 for value in self.skeleton_refs)):
            raise RiggingError("COLLADA controller skeleton references are invalid")
        if self.source_document_asset_id is not None and (
                not isinstance(self.source_document_asset_id, str)
                or not self.source_document_asset_id.startswith("source:")
                or len(self.source_document_asset_id) != 71):
            raise RiggingError("COLLADA controller source attachment reference is invalid")
        if self.review_status not in {"ready_for_creator_review", "blocked"}:
            raise RiggingError("COLLADA controller review state is invalid")
        if (not isinstance(self.review_blockers, list) or len(self.review_blockers) > 64
                or any(not isinstance(value, str) or not value or len(value) > 512
                       for value in self.review_blockers)):
            raise RiggingError("COLLADA controller review blockers are invalid")
        if self.review_status == "ready_for_creator_review" and self.review_blockers:
            raise RiggingError("A review-ready COLLADA controller cannot have blocking issues")
        if self.creator_bind_override is not None:
            record = self.creator_bind_override
            required = {"version", "provenance", "skeleton_id", "source_fingerprint",
                        "skeleton_fingerprint", "inverse_bind_matrices", "approved",
                        "approval_fingerprint"}
            if not isinstance(record, dict) or set(record) != required or record.get("version") != 1:
                raise RiggingError("Creator COLLADA bind override has an unsupported or malformed schema")
            if record.get("provenance") != "creator_authored":
                raise RiggingError("COLLADA bind override provenance must be creator-authored")
            _id(record.get("skeleton_id"), "COLLADA bind override skeleton ID")
            for key in ("source_fingerprint", "skeleton_fingerprint"):
                value = record.get(key)
                if (not isinstance(value, str) or len(value) != 64
                        or any(char not in "0123456789abcdef" for char in value)):
                    raise RiggingError(f"COLLADA bind override {key} is invalid")
            matrices = record.get("inverse_bind_matrices")
            if (not isinstance(matrices, dict) or not matrices or len(matrices) > len(self.joint_names)
                    or set(matrices) - set(self.joint_names)):
                raise RiggingError("COLLADA bind override must contain a nonempty subset of palette joints")
            for name, matrix_values in matrices.items():
                if (not isinstance(matrix_values, list) or len(matrix_values) != 16
                        or any(isinstance(value, bool) or not isinstance(value, (int, float))
                               or not math.isfinite(value) for value in matrix_values)):
                    raise RiggingError(f"COLLADA bind override for {name!r} is malformed or nonfinite")
                if any(abs(matrix_values[index] - expected) > 1e-8
                       for index, expected in zip((12, 13, 14, 15), (0.0, 0.0, 0.0, 1.0))):
                    raise RiggingError(f"COLLADA bind override for {name!r} is not affine")
                matrix = tuple(tuple(float(matrix_values[row * 4 + column]) for column in range(4))
                               for row in range(4))
                if abs(_determinant3(matrix)) <= 1e-12:
                    raise RiggingError(f"COLLADA bind override for {name!r} is singular")
            if type(record.get("approved")) is not bool:
                raise RiggingError("COLLADA bind override approval state is invalid")
            approval_fingerprint = record.get("approval_fingerprint")
            if record["approved"]:
                if (not isinstance(approval_fingerprint, str) or len(approval_fingerprint) != 64
                        or any(char not in "0123456789abcdef" for char in approval_fingerprint)):
                    raise RiggingError("Approved COLLADA bind overrides must be fingerprinted")
            elif approval_fingerprint is not None:
                raise RiggingError("Unapproved COLLADA bind overrides cannot carry an approval fingerprint")

    def to_dict(self) -> dict[str, Any]:
        self.validate(len(self.vertex_weight_indices))
        result = {
            "version": 2 if self.creator_bind_override is not None else 1,
            "controller_id": self.controller_id,
            "geometry_id": self.geometry_id,
            "joint_names": list(self.joint_names),
            "inverse_bind_matrices": [list(matrix) for matrix in self.inverse_bind_matrices],
            "weight_values": list(self.weight_values),
            "vertex_weight_indices": [[list(pair) for pair in row] for row in self.vertex_weight_indices],
            "bind_shape_matrix": list(self.bind_shape_matrix) if self.bind_shape_matrix is not None else None,
            "skeleton_refs": list(self.skeleton_refs),
            "source_document_asset_id": self.source_document_asset_id,
            "review_status": self.review_status,
            "review_blockers": list(self.review_blockers),
        }
        if self.creator_bind_override is not None:
            result["creator_bind_override"] = copy.deepcopy(self.creator_bind_override)
        return result

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "ColladaSkinControllerData":
        expected_v1 = {"version", "controller_id", "geometry_id", "joint_names", "inverse_bind_matrices",
                       "weight_values", "vertex_weight_indices", "bind_shape_matrix", "skeleton_refs",
                       "source_document_asset_id", "review_status", "review_blockers"}
        expected_v2 = expected_v1 | {"creator_bind_override"}
        if (not isinstance(data, Mapping)
                or (data.get("version") == 1 and set(data) != expected_v1)
                or (data.get("version") == 2 and set(data) != expected_v2)
                or data.get("version") not in {1, 2}):
            raise RiggingError("COLLADA controller data has an unsupported or malformed schema")
        result = cls(data["controller_id"], data["geometry_id"], data["joint_names"],
                     data["inverse_bind_matrices"], data["weight_values"],
                     data["vertex_weight_indices"], data["bind_shape_matrix"], data["skeleton_refs"],
                     data["source_document_asset_id"], data["review_status"], data["review_blockers"],
                     copy.deepcopy(data.get("creator_bind_override")))
        result.validate(len(result.vertex_weight_indices)
                        if isinstance(result.vertex_weight_indices, list) else -1)
        return result


def _id(value: Any, label: str) -> str:
    try:
        return str(uuid.UUID(value))
    except (ValueError, TypeError, AttributeError) as exc:
        raise RiggingError(f"{label} must be a UUID") from exc


def _vec3(value: Any, label: str) -> Vec3:
    if not isinstance(value, (tuple, list)) or len(value) != 3:
        raise RiggingError(f"{label} must contain three finite numbers")
    if any(isinstance(part, bool) or not isinstance(part, (int, float)) or not math.isfinite(part)
           for part in value):
        raise RiggingError(f"{label} must contain three finite numbers")
    return tuple(float(part) for part in value)


def _determinant3(matrix) -> float:
    a, b, c = matrix[0][:3], matrix[1][:3], matrix[2][:3]
    return (a[0] * (b[1] * c[2] - b[2] * c[1])
            - a[1] * (b[0] * c[2] - b[2] * c[0])
            + a[2] * (b[0] * c[1] - b[1] * c[0]))


@dataclass
class Bone:
    id: str
    name: str
    parent_id: str | None
    head: Vec3
    tail: Vec3
    pose_translation: Vec3 = (0.0, 0.0, 0.0)
    pose_rotation_degrees: Vec3 = (0.0, 0.0, 0.0)
    # Optional full rest transform for imported rigs. Older .nexus projects
    # omit this and retain the original translation-only rest behavior.
    rest_matrix: Mat4 | None = None
    # Preserve the source inverse bind transform when supplied. It can differ
    # from an inverse synthesized from the displayed rest pose in some rigs.
    inverse_bind_matrix: Mat4 | None = None
    use_deform: bool = True
    is_control: bool = False
    # Distinguish a source-provided inverse bind from the common fallback
    # computed from the imported rest transform. Older projects load as
    # unknown, never retroactively relabeled as source-authored.
    inverse_bind_source: str = "unknown"
    # Optional matrices use Nexus's column-vector, Z-up, meter scene basis.
    # Keep transform meanings separate: a DCC rest matrix is not evidence of
    # an Avastar bind pose or SL joint offset. Importers must convert basis and
    # record source provenance before filling these fields.
    rest_transform_source: str = "unknown"
    source_bind_matrix: Mat4 | None = None
    source_bind_matrix_source: str = "not_provided"
    standard_reference_matrix: Mat4 | None = None
    reference_transform_source: str = "not_provided"
    joint_position_offset: Vec3 | None = None
    joint_offset_source: str = "not_provided"
    # Blender/Avastar-compatible source custom properties. These flat values
    # are retained in the source matrix convention and are intentionally not
    # used for deformation or export until their basis/relationship is verified.
    source_rig_matrices: dict[str, tuple[float, ...]] | None = None
    source_rig_property_issues: dict[str, str] | None = None

    @staticmethod
    def _validated_matrix(value, label: str) -> Mat4:
        if (not isinstance(value, (tuple, list)) or len(value) != 4
                or any(not isinstance(row, (tuple, list)) or len(row) != 4 for row in value)):
            raise RiggingError(f"Bone {label} must be a 4x4 matrix")
        matrix = tuple(tuple(float(component) for component in row) for row in value)
        if any(not math.isfinite(component) for row in matrix for component in row):
            raise RiggingError(f"Bone {label} must contain finite numbers")
        if any(abs(matrix[3][index] - expected) > 1e-8
               for index, expected in enumerate((0.0, 0.0, 0.0, 1.0))):
            raise RiggingError(f"Bone {label} must be affine")
        if abs(_determinant3(matrix)) <= 1e-12:
            raise RiggingError(f"Bone {label} must be invertible")
        return matrix

    def validate(self) -> None:
        _id(self.id, "Bone ID")
        if not isinstance(self.name, str) or not self.name.strip() or len(self.name) > 128:
            raise RiggingError("Bone name must contain 1-128 characters")
        if self.parent_id is not None:
            _id(self.parent_id, "Bone parent ID")
        self.head = _vec3(self.head, "Bone head")
        self.tail = _vec3(self.tail, "Bone tail")
        self.pose_translation = _vec3(self.pose_translation, "Bone pose translation")
        self.pose_rotation_degrees = _vec3(self.pose_rotation_degrees, "Bone pose rotation")
        if any(abs(component) > 360_000.0 for component in self.pose_rotation_degrees):
            raise RiggingError("Bone pose rotation exceeds the supported 360,000-degree range")
        if self.rest_matrix is not None:
            self.rest_matrix = self._validated_matrix(self.rest_matrix, "rest transform")
        if self.inverse_bind_matrix is not None:
            if (not isinstance(self.inverse_bind_matrix, (tuple, list)) or len(self.inverse_bind_matrix) != 4
                    or any(not isinstance(row, (tuple, list)) or len(row) != 4 for row in self.inverse_bind_matrix)):
                raise RiggingError("Bone inverse bind transform must be a 4x4 matrix")
            matrix = tuple(tuple(float(value) for value in row) for row in self.inverse_bind_matrix)
            if any(not math.isfinite(value) for row in matrix for value in row):
                raise RiggingError("Bone inverse bind transform must contain finite numbers")
            if any(abs(matrix[3][index] - expected) > 1e-8
                   for index, expected in enumerate((0.0, 0.0, 0.0, 1.0))):
                raise RiggingError("Bone inverse bind transform must be affine")
            if abs(_determinant3(matrix)) <= 1e-12:
                raise RiggingError("Bone inverse bind transform must be invertible")
            self.inverse_bind_matrix = matrix
        if self.source_bind_matrix is not None:
            self.source_bind_matrix = self._validated_matrix(self.source_bind_matrix, "source bind transform")
        if self.standard_reference_matrix is not None:
            self.standard_reference_matrix = self._validated_matrix(
                self.standard_reference_matrix, "standard reference transform")
        if type(self.use_deform) is not bool or type(self.is_control) is not bool:
            raise RiggingError("Bone deform and control flags must be booleans")
        if self.inverse_bind_source not in {"source", "derived_rest", "unknown", "not_provided"}:
            raise RiggingError("Bone inverse-bind provenance is invalid")
        if self.inverse_bind_matrix is None and self.inverse_bind_source == "source":
            raise RiggingError("A source-provided inverse bind must contain its matrix")
        provenance_fields = (
            ("rest_transform_source", self.rest_matrix, "rest transform"),
            ("source_bind_matrix_source", self.source_bind_matrix, "source bind transform"),
            ("reference_transform_source", self.standard_reference_matrix, "reference transform"),
            ("joint_offset_source", self.joint_position_offset, "joint-position offset"),
        )
        for field_name, value, label in provenance_fields:
            source = getattr(self, field_name)
            if source not in {"source", "derived", "unknown", "not_provided", "viewer_reference"}:
                raise RiggingError(f"Bone {label} provenance is invalid")
            if source in {"source", "derived", "viewer_reference"} and value is None:
                raise RiggingError(f"Bone {label} provenance requires its value")
            if source == "not_provided" and value is not None:
                raise RiggingError(f"Bone {label} without provenance cannot contain a value")
        if self.joint_position_offset is not None:
            self.joint_position_offset = _vec3(self.joint_position_offset, "Bone joint-position offset")
        if self.source_rig_matrices is not None:
            if (not isinstance(self.source_rig_matrices, dict)
                    or len(self.source_rig_matrices) > 2
                    or set(self.source_rig_matrices) - {"rest_mat", "bind_mat"}):
                raise RiggingError("Source rig matrices contain unsupported properties")
            checked = {}
            for key, values in self.source_rig_matrices.items():
                if (not isinstance(values, (tuple, list)) or len(values) != 16
                        or any(isinstance(value, bool) or not isinstance(value, (int, float))
                               or not math.isfinite(value) for value in values)):
                    raise RiggingError(f"Source rig property {key} must contain 16 finite values")
                checked[key] = tuple(float(value) for value in values)
            self.source_rig_matrices = checked
        if self.source_rig_property_issues is not None:
            if (not isinstance(self.source_rig_property_issues, dict)
                    or len(self.source_rig_property_issues) > 3
                    or set(self.source_rig_property_issues) - {"rest_mat", "bind_mat", "source_properties"}
                    or any(not isinstance(reason, str) or not reason or len(reason) > 256
                           for reason in self.source_rig_property_issues.values())):
                raise RiggingError("Source rig property issue records are invalid")
        if self.rest_transform_source == "source" and self.rest_matrix is None:
            raise RiggingError("A source rest transform must contain its matrix")
        if math.dist(self.head, self.tail) <= 1e-8:
            raise RiggingError("Bone head and tail must be different")

    def to_dict(self) -> dict[str, Any]:
        self.validate()
        result = {"id": self.id, "name": self.name, "parent_id": self.parent_id,
                "head": list(self.head), "tail": list(self.tail),
                "pose_translation": list(self.pose_translation),
                "pose_rotation_degrees": list(self.pose_rotation_degrees)}
        if self.rest_matrix is not None:
            result["rest_matrix"] = [list(row) for row in self.rest_matrix]
        if self.inverse_bind_matrix is not None:
            result["inverse_bind_matrix"] = [list(row) for row in self.inverse_bind_matrix]
        result["use_deform"] = self.use_deform
        result["is_control"] = self.is_control
        result["inverse_bind_source"] = self.inverse_bind_source
        result["rest_transform_source"] = self.rest_transform_source
        if self.source_bind_matrix is not None:
            result["source_bind_matrix"] = [list(row) for row in self.source_bind_matrix]
        result["source_bind_matrix_source"] = self.source_bind_matrix_source
        if self.standard_reference_matrix is not None:
            result["standard_reference_matrix"] = [list(row) for row in self.standard_reference_matrix]
        result["reference_transform_source"] = self.reference_transform_source
        if self.joint_position_offset is not None:
            result["joint_position_offset"] = list(self.joint_position_offset)
        result["joint_offset_source"] = self.joint_offset_source
        if self.source_rig_matrices:
            result["source_rig_matrices"] = {
                key: list(values) for key, values in sorted(self.source_rig_matrices.items())
            }
        if self.source_rig_property_issues:
            result["source_rig_property_issues"] = dict(sorted(self.source_rig_property_issues.items()))
        return result

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Bone:
        if not isinstance(data, Mapping):
            raise RiggingError("Bone data must be an object")
        bone = cls(data.get("id", ""), data.get("name", ""), data.get("parent_id"),
                   _vec3(data.get("head"), "Bone head"), _vec3(data.get("tail"), "Bone tail"),
                   _vec3(data.get("pose_translation", (0, 0, 0)), "Bone pose translation"),
                   _vec3(data.get("pose_rotation_degrees", (0, 0, 0)), "Bone pose rotation"),
                   tuple(tuple(row) for row in data["rest_matrix"]) if "rest_matrix" in data else None,
                   tuple(tuple(row) for row in data["inverse_bind_matrix"]) if "inverse_bind_matrix" in data else None,
                   data.get("use_deform", True), data.get("is_control", False),
                   data.get("inverse_bind_source", "unknown" if "inverse_bind_matrix" in data else "not_provided"),
                   data.get("rest_transform_source", "unknown"),
                   tuple(tuple(row) for row in data["source_bind_matrix"]) if "source_bind_matrix" in data else None,
                   data.get("source_bind_matrix_source", "not_provided"),
                   tuple(tuple(row) for row in data["standard_reference_matrix"])
                   if "standard_reference_matrix" in data else None,
                   data.get("reference_transform_source", "not_provided"),
                   _vec3(data["joint_position_offset"], "Bone joint-position offset")
                   if "joint_position_offset" in data else None,
                   data.get("joint_offset_source", "not_provided"),
                   {key: tuple(value) for key, value in data.get("source_rig_matrices", {}).items()}
                   if "source_rig_matrices" in data else None,
                   dict(data["source_rig_property_issues"])
                   if "source_rig_property_issues" in data else None)
        bone.validate()
        return bone


@dataclass
class Skeleton:
    id: str
    name: str
    mesh_object_id: str | None = None
    bones: list[Bone] = field(default_factory=list)
    profile_id: str | None = None
    # A single rig may drive a body and multiple separate clothing/attachment
    # meshes. Keep mesh_object_id as the schema-1 compatibility alias for the
    # first bound object.
    mesh_object_ids: list[str] = field(default_factory=list)
    # Viewer-reference parameter values are kept separate from imported rest,
    # bind and inverse-bind data. Unknown IDs survive round trips inertly.
    avatar_shape_values: dict[str, float] = field(default_factory=dict)
    avatar_shape_sex: str = "female"
    avatar_shape_reference: str | None = None
    # Original Linden archetype bytes, base64-encoded for exact round trips.
    avatar_shape_xml_source_b64: str | None = None
    # A Viewer collision-volume baseline is reference metadata, never a
    # replacement for imported rest, bind, inverse-bind, or joint-offset data.
    collision_baseline_assignment: dict[str, str] | None = None

    def validate(self) -> None:
        _id(self.id, "Skeleton ID")
        if not isinstance(self.name, str) or not self.name.strip() or len(self.name) > 256:
            raise RiggingError("Skeleton name must contain 1-256 characters")
        if self.mesh_object_id is not None:
            _id(self.mesh_object_id, "Bound mesh object ID")
        if not isinstance(self.mesh_object_ids, list) or len(self.mesh_object_ids) > 100_000:
            raise RiggingError("Bound mesh object IDs must be a list")
        for object_id in self.mesh_object_ids:
            _id(object_id, "Bound mesh object ID")
        if len(self.mesh_object_ids) != len(set(self.mesh_object_ids)):
            raise RiggingError("Skeleton contains duplicate mesh bindings")
        if self.mesh_object_id is not None and self.mesh_object_ids and self.mesh_object_id not in self.mesh_object_ids:
            raise RiggingError("Legacy mesh binding is inconsistent with mesh binding list")
        if self.profile_id is not None and (not isinstance(self.profile_id, str) or not self.profile_id.strip() or len(self.profile_id) > 128):
            raise RiggingError("Skeleton profile ID must contain 1-128 characters")
        if not isinstance(self.avatar_shape_values, dict) or len(self.avatar_shape_values) > 1000:
            raise RiggingError("Avatar shape values must be a bounded mapping")
        for parameter_id, value in self.avatar_shape_values.items():
            if not isinstance(parameter_id, str) or not parameter_id.isdecimal() or len(parameter_id) > 12:
                raise RiggingError("Avatar shape parameter IDs must be decimal strings")
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise RiggingError("Avatar shape parameter values must be finite numbers")
        if self.avatar_shape_sex not in {"female", "male"}:
            raise RiggingError("Avatar shape sex must be female or male")
        if self.avatar_shape_reference is not None and (
                not isinstance(self.avatar_shape_reference, str) or len(self.avatar_shape_reference) > 128):
            raise RiggingError("Avatar shape reference identifier is invalid")
        from .avatar_shape import validate_shape_xml_source
        validate_shape_xml_source(self.avatar_shape_xml_source_b64, parse=False)
        if self.collision_baseline_assignment is not None:
            assignment = self.collision_baseline_assignment
            if (not isinstance(assignment, dict)
                    or set(assignment) != {"reference", "status", "fingerprint", "basis"}
                    or assignment.get("reference") !=
                    "secondlife-avatar_skeleton-6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7"
                    or assignment.get("status") != "creator_approved"
                    or assignment.get("basis") != "creator_explicit_confirmation"
                    or not isinstance(assignment.get("fingerprint"), str)
                    or len(assignment["fingerprint"]) != 64
                    or any(character not in "0123456789abcdef"
                           for character in assignment["fingerprint"])):
                raise RiggingError("Viewer collision baseline approval is invalid")
        if not isinstance(self.bones, list) or not 1 <= len(self.bones) <= MAX_BONES:
            raise RiggingError(f"A skeleton must contain 1-{MAX_BONES} bones")
        ids: set[str] = set()
        names: set[str] = set()
        for bone in self.bones:
            if not isinstance(bone, Bone):
                raise RiggingError("Skeleton contains invalid bone data")
            bone.validate()
            if bone.id in ids or bone.name.casefold() in names:
                raise RiggingError("Skeleton bone IDs and names must be unique")
            ids.add(bone.id)
            names.add(bone.name.casefold())
        by_id = {bone.id: bone for bone in self.bones}
        for bone in self.bones:
            if bone.parent_id is not None and bone.parent_id not in by_id:
                raise RiggingError(f"Bone {bone.name!r} references a missing parent")
            seen: set[str] = set()
            current: Bone | None = bone
            while current is not None:
                if current.id in seen:
                    raise RiggingError("Skeleton hierarchy contains a cycle")
                seen.add(current.id)
                current = by_id.get(current.parent_id) if current.parent_id else None

    def to_dict(self) -> dict[str, Any]:
        self.validate()
        result = {"id": self.id, "name": self.name, "mesh_object_id": self.mesh_object_id,
                  "profile_id": self.profile_id,
                  "bones": [bone.to_dict() for bone in self.bones]}
        if self.avatar_shape_values:
            result["avatar_shape_values"] = dict(sorted(self.avatar_shape_values.items()))
        if self.avatar_shape_sex != "female":
            result["avatar_shape_sex"] = self.avatar_shape_sex
        if self.avatar_shape_reference is not None:
            result["avatar_shape_reference"] = self.avatar_shape_reference
        if self.avatar_shape_xml_source_b64 is not None:
            result["avatar_shape_xml_source_b64"] = self.avatar_shape_xml_source_b64
        if self.collision_baseline_assignment is not None:
            result["collision_baseline_assignment"] = dict(self.collision_baseline_assignment)
        if self.mesh_object_ids:
            result["mesh_object_ids"] = list(self.mesh_object_ids)
        return result

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Skeleton:
        if not isinstance(data, Mapping) or not isinstance(data.get("bones"), list):
            raise RiggingError("Skeleton data must contain a bone list")
        skeleton = cls(data.get("id", ""), data.get("name", ""), data.get("mesh_object_id"),
                       [Bone.from_dict(item) for item in data["bones"]], data.get("profile_id"),
                       list(data.get("mesh_object_ids", [])),
                       dict(data.get("avatar_shape_values", {})),
                       data.get("avatar_shape_sex", "female"),
                       data.get("avatar_shape_reference"),
                       data.get("avatar_shape_xml_source_b64"),
                       dict(data["collision_baseline_assignment"])
                       if "collision_baseline_assignment" in data else None)
        skeleton.validate()
        return skeleton

    def bound_object_ids(self) -> list[str]:
        """Return all bound meshes while accepting legacy singular project data."""
        result = list(self.mesh_object_ids)
        if self.mesh_object_id is not None and self.mesh_object_id not in result:
            result.insert(0, self.mesh_object_id)
        return result


def transform_provenance_summary(skeleton: Skeleton) -> dict[str, int]:
    """Count independently represented rig transforms without inferring missing data."""
    skeleton.validate()
    return {
        "bones": len(skeleton.bones),
        "source_rest": sum(bone.rest_matrix is not None and bone.rest_transform_source == "source"
                            for bone in skeleton.bones),
        "source_bind": sum(bone.source_bind_matrix is not None
                            and bone.source_bind_matrix_source == "source" for bone in skeleton.bones),
        "source_inverse_bind": sum(bone.inverse_bind_matrix is not None
                                    and bone.inverse_bind_source == "source" for bone in skeleton.bones),
        "reference_transforms": sum(bone.standard_reference_matrix is not None
                                    for bone in skeleton.bones),
        "source_joint_offsets": sum(bone.joint_position_offset is not None
                                     and bone.joint_offset_source == "source" for bone in skeleton.bones),
        "unknown_bind_or_offset": sum(
            bone.source_bind_matrix is None or bone.joint_position_offset is None
            for bone in skeleton.bones
        ),
        "source_rig_properties_detected": sum(
            len(bone.source_rig_matrices or {}) + len(bone.source_rig_property_issues or {})
            for bone in skeleton.bones
        ),
        "source_rig_properties_preserved": sum(len(bone.source_rig_matrices or {})
                                                  for bone in skeleton.bones),
        "source_rig_properties_unsupported": sum(len(bone.source_rig_property_issues or {})
                                                   for bone in skeleton.bones),
    }


@dataclass
class SkinBinding:
    skeleton_id: str
    rest_vertices: list[Vec3]
    weights: list[dict[str, float]]
    # Verified/imported baseline kept separate from the creator-editable layer.
    # Older projects omit it and remain readable; manual binds have no source
    # baseline to restore.
    source_weights: list[dict[str, float]] | None = None
    binding_origin: str = "unknown"
    # Transform from mesh-local bind coordinates into the skeleton coordinate
    # system.  Identity is the historic Nexus convention and remains the
    # default for older projects/importers.
    mesh_to_skeleton_matrix: tuple[tuple[float, ...], ...] | None = None
    # Per-mesh, creator-approved COLLADA bind overrides. Skeleton source data
    # remains unchanged; values are keyed by stable bone ID.
    inverse_bind_overrides: dict[str, Mat4] | None = None
    # Controller-provided bind context is distinct from the imported visual
    # scene rest pose. It is per binding because two controllers can bind one
    # skeleton in different poses.
    controller_bind_globals: dict[str, Mat4] | None = None

    def validate(self, vertex_count: int, bone_ids: set[str]) -> None:
        _id(self.skeleton_id, "Skin skeleton ID")
        if self.binding_origin not in {"unknown", "manual", "source_confirmed",
                                        "user_approved_import", "creator_approved_transfer",
                                        "creator_authored_override"}:
            raise RiggingError("Skin binding origin is invalid")
        if self.mesh_to_skeleton_matrix is not None:
            matrix = self.mesh_to_skeleton_matrix
            if (not isinstance(matrix, (tuple, list)) or len(matrix) != 4
                    or any(not isinstance(row, (tuple, list)) or len(row) != 4 for row in matrix)):
                raise RiggingError("Mesh-to-skeleton bind transform must be a 4 by 4 matrix")
            matrix = tuple(tuple(float(value) for value in row) for row in matrix)
            if any(not math.isfinite(value) for row in matrix for value in row):
                raise RiggingError("Mesh-to-skeleton bind transform must be finite")
            if any(abs(matrix[3][index] - expected) > 1e-9
                   for index, expected in enumerate((0.0, 0.0, 0.0, 1.0))):
                raise RiggingError("Mesh-to-skeleton bind transform must be affine")
            _inverse_affine_matrix(matrix, "Mesh-to-skeleton bind transform")
            self.mesh_to_skeleton_matrix = matrix
        if self.inverse_bind_overrides is not None:
            if (not isinstance(self.inverse_bind_overrides, dict) or not self.inverse_bind_overrides
                    or len(self.inverse_bind_overrides) > len(bone_ids)):
                raise RiggingError("Per-mesh inverse-bind overrides are invalid")
            checked_overrides = {}
            for bone_id, matrix in self.inverse_bind_overrides.items():
                _id(bone_id, "Inverse-bind override bone ID")
                if bone_id not in bone_ids:
                    raise RiggingError("Per-mesh inverse-bind override references a missing bone")
                checked_overrides[bone_id] = Bone._validated_matrix(matrix, "creator inverse-bind override")
            self.inverse_bind_overrides = checked_overrides
        if ((self.binding_origin == "creator_authored_override") !=
                (self.inverse_bind_overrides is not None)):
            raise RiggingError("Creator-authored bind origin and per-mesh inverse-bind overrides must agree")
        if self.controller_bind_globals is not None:
            if (not isinstance(self.controller_bind_globals, dict) or not self.controller_bind_globals
                    or len(self.controller_bind_globals) > len(bone_ids)):
                raise RiggingError("Per-controller bind transforms are invalid")
            checked_globals = {}
            for bone_id, matrix in self.controller_bind_globals.items():
                _id(bone_id, "Controller bind transform bone ID")
                if bone_id not in bone_ids:
                    raise RiggingError("Controller bind transform references a missing bone")
                checked_globals[bone_id] = Bone._validated_matrix(matrix, "controller bind transform")
            self.controller_bind_globals = checked_globals
        if (not isinstance(self.rest_vertices, list) or len(self.rest_vertices) != vertex_count
                or not isinstance(self.weights, list) or len(self.weights) != vertex_count):
            raise RiggingError("Skin binding data must match the mesh vertex count")
        for index, point in enumerate(self.rest_vertices):
            self.rest_vertices[index] = _vec3(point, f"Bind vertex {index}")
        for index, influences in enumerate(self.weights):
            if not isinstance(influences, dict) or len(influences) > MAX_INFLUENCES:
                raise RiggingError(f"Vertex {index} has an invalid number of bone influences")
            total = 0.0
            for bone_id, weight in influences.items():
                _id(bone_id, "Weight bone ID")
                if bone_id not in bone_ids:
                    raise RiggingError(f"Vertex {index} has a weight for a missing bone")
                if isinstance(weight, bool) or not isinstance(weight, (int, float)) or not math.isfinite(weight) or weight <= 0 or weight > 1:
                    raise RiggingError(f"Vertex {index} has an invalid bone weight")
                total += weight
            if influences and not math.isclose(total, 1.0, rel_tol=1e-6, abs_tol=1e-6):
                raise RiggingError(f"Vertex {index} bone weights must be normalized to 1")
        if self.source_weights is not None:
            if not isinstance(self.source_weights, list) or len(self.source_weights) != vertex_count:
                raise RiggingError("Source skin weights must match the mesh vertex count")
            for index, influences in enumerate(self.source_weights):
                if not isinstance(influences, dict) or len(influences) > MAX_INFLUENCES:
                    raise RiggingError(f"Source vertex {index} has an invalid number of bone influences")
                total = 0.0
                for bone_id, weight in influences.items():
                    _id(bone_id, "Source weight bone ID")
                    if bone_id not in bone_ids:
                        raise RiggingError(f"Source vertex {index} has a weight for a missing bone")
                    if (isinstance(weight, bool) or not isinstance(weight, (int, float))
                            or not math.isfinite(weight) or weight <= 0 or weight > 1):
                        raise RiggingError(f"Source vertex {index} has an invalid bone weight")
                    total += weight
                if influences and not math.isclose(total, 1.0, rel_tol=1e-6, abs_tol=1e-6):
                    raise RiggingError(f"Source vertex {index} bone weights must be normalized to 1")

    def to_dict(self) -> dict[str, Any]:
        result = {"skeleton_id": self.skeleton_id,
                "rest_vertices": [list(point) for point in self.rest_vertices],
                "weights": [dict(sorted(row.items())) for row in self.weights]}
        if self.source_weights is not None:
            result["source_weights"] = [dict(sorted(row.items())) for row in self.source_weights]
        if self.binding_origin != "unknown":
            result["binding_origin"] = self.binding_origin
        if self.mesh_to_skeleton_matrix is not None:
            result["mesh_to_skeleton_matrix"] = [list(row) for row in self.mesh_to_skeleton_matrix]
        if self.inverse_bind_overrides is not None:
            result["inverse_bind_overrides"] = {
                bone_id: [list(row) for row in matrix]
                for bone_id, matrix in sorted(self.inverse_bind_overrides.items())
            }
        if self.controller_bind_globals is not None:
            result["controller_bind_globals"] = {
                bone_id: [list(row) for row in matrix]
                for bone_id, matrix in sorted(self.controller_bind_globals.items())
            }
        return result

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> SkinBinding:
        if not isinstance(data, Mapping) or not isinstance(data.get("weights"), list):
            raise RiggingError("Skin binding data must be an object")
        rest = data.get("rest_vertices")
        if not isinstance(rest, list):
            raise RiggingError("Skin binding must contain rest vertices")
        source = data.get("source_weights")
        matrix = data.get("mesh_to_skeleton_matrix")
        inverse_overrides = data.get("inverse_bind_overrides")
        controller_bind_globals = data.get("controller_bind_globals")
        if inverse_overrides is not None and not isinstance(inverse_overrides, Mapping):
            raise RiggingError("Per-mesh inverse-bind overrides must be an object")
        if controller_bind_globals is not None and not isinstance(controller_bind_globals, Mapping):
            raise RiggingError("Per-controller bind transforms must be an object")
        return cls(data.get("skeleton_id", ""), [_vec3(item, "Bind vertex") for item in rest],
                   [dict(row) if isinstance(row, Mapping) else row for row in data["weights"]],
                   ([dict(row) if isinstance(row, Mapping) else row for row in source]
                    if isinstance(source, list) else None),
                   data.get("binding_origin", "unknown"),
                   tuple(tuple(value for value in row) for row in matrix) if matrix is not None else None,
                   ({bone_id: tuple(tuple(value for value in row) for row in item)
                     for bone_id, item in inverse_overrides.items()}
                    if isinstance(inverse_overrides, Mapping) else None),
                   ({bone_id: tuple(tuple(value for value in row) for row in item)
                     for bone_id, item in controller_bind_globals.items()}
                    if isinstance(controller_bind_globals, Mapping) else None))


def _inverse_affine_matrix(matrix, label: str):
    """Invert a finite affine transform with a scale-aware singularity check."""
    try:
        linear = [[float(matrix[row][column]) for column in range(3)] +
                  [1.0 if row == column else 0.0 for column in range(3)] for row in range(3)]
        scale = max((abs(value) for row in matrix[:3] for value in row[:3]), default=0.0)
        if not math.isfinite(scale) or scale == 0.0:
            raise ValueError
        for column in range(3):
            pivot = max(range(column, 3), key=lambda row: abs(linear[row][column]))
            if abs(linear[pivot][column]) <= max(1e-14, scale * 1e-12):
                raise ValueError
            linear[column], linear[pivot] = linear[pivot], linear[column]
            divisor = linear[column][column]
            linear[column] = [value / divisor for value in linear[column]]
            for row in range(3):
                if row != column:
                    factor = linear[row][column]
                    linear[row] = [linear[row][index] - factor * linear[column][index]
                                   for index in range(6)]
        inverse_linear = [row[3:] for row in linear]
        offset = tuple(-sum(inverse_linear[row][column] * matrix[column][3] for column in range(3))
                       for row in range(3))
        result = tuple(tuple(inverse_linear[row][column] for column in range(3)) + (offset[row],)
                       for row in range(3)) + ((0.0, 0.0, 0.0, 1.0),)
        if any(not math.isfinite(value) for row in result for value in row):
            raise ValueError
        return result
    except (IndexError, TypeError, ValueError, OverflowError) as exc:
        raise RiggingError(f"{label} must be finite and invertible") from exc


def _matrix_point(matrix, point):
    return tuple(sum(matrix[row][column] * (*point, 1.0)[column] for column in range(4))
                 for row in range(3))


def _matrix_multiply(a, b):
    return tuple(tuple(sum(a[row][k] * b[k][column] for k in range(4))
                       for column in range(4)) for row in range(4))


def decompose_rigid_affine_matrix(matrix, *, tolerance: float = 1e-7):
    """Return translation and intrinsic XYZ Euler angles only for lossless rigid matrices.

    Matrices use four rows with column-vector transforms. Scale, shear,
    reflections, perspective, and Euler gimbal lock are deliberately rejected
    so callers can retain exact matrix entry for those cases.
    """
    checked = Bone._validated_matrix(matrix, "COLLADA bind transform")
    if (not isinstance(tolerance, (int, float)) or isinstance(tolerance, bool)
            or not math.isfinite(tolerance) or not 0 < tolerance <= 1e-4):
        raise RiggingError("Rigid transform tolerance must be finite and in (0, 1e-4]")
    linear = tuple(tuple(checked[row][column] for column in range(3)) for row in range(3))
    for row in range(3):
        for other in range(row):
            dot = sum(linear[row][column] * linear[other][column] for column in range(3))
            if abs(dot) > tolerance:
                raise RiggingError("Matrix contains shear or nonorthogonal axes; use exact matrix entry")
    for row in range(3):
        norm = sum(linear[row][column] ** 2 for column in range(3))
        if abs(norm - 1.0) > tolerance:
            raise RiggingError("Matrix contains scale; use exact matrix entry to preserve it")
    determinant = _determinant3(checked)
    if abs(determinant - 1.0) > tolerance:
        raise RiggingError("Matrix contains a reflection or non-rigid basis; use exact matrix entry")
    sy = max(-1.0, min(1.0, -linear[2][0]))
    y = math.asin(sy)
    cy = math.cos(y)
    if abs(cy) <= max(1e-8, tolerance):
        raise RiggingError("Euler XYZ decomposition is ambiguous at gimbal lock; use exact matrix entry")
    x = math.atan2(linear[2][1], linear[2][2])
    z = math.atan2(linear[1][0], linear[0][0])
    translation = tuple(checked[row][3] for row in range(3))
    rotation = tuple(math.degrees(value) for value in (x, y, z))
    recomposed = compose_rigid_affine_matrix(translation, rotation)
    if max(abs(checked[row][column] - recomposed[row][column])
           for row in range(4) for column in range(4)) > tolerance:
        raise RiggingError("Matrix cannot be recomposed losslessly as rigid TRS; use exact matrix entry")
    return translation, rotation


def compose_rigid_affine_matrix(translation, rotation_euler_xyz_degrees):
    """Compose a column-vector rigid affine matrix from meters and XYZ degrees."""
    if (not isinstance(translation, (tuple, list)) or len(translation) != 3
            or not isinstance(rotation_euler_xyz_degrees, (tuple, list))
            or len(rotation_euler_xyz_degrees) != 3):
        raise RiggingError("Rigid transform translation and XYZ rotation must each contain three values")
    values = [*translation, *rotation_euler_xyz_degrees]
    if any(isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)
           for value in values):
        raise RiggingError("Rigid transform values must be finite numbers")
    x, y, z = (math.radians(float(value)) for value in rotation_euler_xyz_degrees)
    sx, cx, sy, cy, sz, cz = math.sin(x), math.cos(x), math.sin(y), math.cos(y), math.sin(z), math.cos(z)
    matrix = (
        (cz * cy, cz * sy * sx - sz * cx, cz * sy * cx + sz * sx, float(translation[0])),
        (sz * cy, sz * sy * sx + cz * cx, sz * sy * cx - cz * sx, float(translation[1])),
        (-sy, cy * sx, cy * cx, float(translation[2])),
        (0.0, 0.0, 0.0, 1.0),
    )
    return Bone._validated_matrix(matrix, "composed COLLADA bind transform")


def collada_bind_pose_report(skeleton: Skeleton, controller: ColladaSkinControllerData,
                             bone_ids: list[str], *, tolerance: float = 1e-4,
                             inverse_bind_overrides: Mapping[str, list[float]] | None = None) -> dict[str, Any]:
    """Validate the controller's own bind data without treating the active scene pose as bind pose.

    COLLADA inverse-bind matrices encode the joint bind-space transforms. The
    visual-scene node transforms may describe a different authoring/rest pose;
    comparing those directly to inverse binds is not a validity test. This
    report checks palette identity, source-record agreement, finite invertible
    matrices, and the controller-defined bind equation. Active-scene residuals
    are returned for inspection only.
    """
    if not isinstance(controller, ColladaSkinControllerData):
        raise RiggingError("COLLADA controller data is unavailable")
    controller.validate(len(controller.vertex_weight_indices))
    skeleton.validate()
    if (not isinstance(tolerance, (int, float)) or isinstance(tolerance, bool)
            or not math.isfinite(tolerance) or tolerance <= 0 or tolerance > 0.1):
        raise RiggingError("COLLADA bind check tolerance must be finite and between 0 and 0.1")
    if len(bone_ids) != len(controller.joint_names):
        raise RiggingError("COLLADA palette mapping does not match the joint-name list")
    if inverse_bind_overrides is not None and (
            not isinstance(inverse_bind_overrides, Mapping)
            or set(inverse_bind_overrides) - set(controller.joint_names)):
        raise RiggingError("Creator inverse-bind overrides do not match controller joint names")
    bones = {bone.id: bone for bone in skeleton.bones}
    by_name = {bone.name.casefold(): bone for bone in skeleton.bones}
    bind_shape_flat = controller.bind_shape_matrix
    if bind_shape_flat is None:
        raise RiggingError("COLLADA bind pose cannot be checked because bind_shape_matrix is absent")
    bind_shape = tuple(tuple(float(bind_shape_flat[row * 4 + column]) for column in range(4))
                       for row in range(4))
    if any(abs(bind_shape[row][column] - (1.0 if row == column else 0.0)) > 1e-8
           for row in range(4) for column in range(4)):
        raise RiggingError("COLLADA nonidentity bind-shape conversion is not supported by this preview")
    worst = (0.0, "")
    residual_values = []
    failures = []
    mapping_issues = []
    joint_details = []
    for index, (name, bone_id, inverse_flat) in enumerate(zip(
            controller.joint_names, bone_ids, controller.inverse_bind_matrices)):
        bone = bones.get(bone_id)
        if bone is None or by_name.get(name.casefold()) is not bone:
            mapping_issues.append(name)
            continue
        if bone.rest_matrix is None or bone.inverse_bind_matrix is None or bone.inverse_bind_source != "source":
            failures.append(name)
            joint_details.append({
                "joint": name,
                "status": "missing_or_non_source_transform",
                "rest_transform_source": bone.rest_transform_source,
                "inverse_bind_source": bone.inverse_bind_source,
            })
            continue
        is_overridden = inverse_bind_overrides is not None and name in inverse_bind_overrides
        selected_flat = inverse_bind_overrides[name] if is_overridden else inverse_flat
        if (not isinstance(selected_flat, (tuple, list)) or len(selected_flat) != 16
                or any(isinstance(value, bool) or not isinstance(value, (int, float))
                       or not math.isfinite(value) for value in selected_flat)):
            raise RiggingError(f"Effective inverse-bind matrix for {name!r} is malformed or nonfinite")
        source_inverse = tuple(tuple(float(selected_flat[row * 4 + column]) for column in range(4))
                               for row in range(4))
        matrix_delta = (None if is_overridden else
                        max(abs(source_inverse[row][column] - bone.inverse_bind_matrix[row][column])
                            for row in range(4) for column in range(4)))
        if abs(_determinant3(source_inverse)) <= 1e-12:
            failures.append(name)
            joint_details.append({"joint": name, "status": "invalid_inverse_bind",
                                  "failure_reasons": ["singular_inverse_bind"]})
            continue
        # With the currently supported identity bind-shape matrix, the source
        # inverse-bind itself defines the bind context. The inverse is the
        # corresponding global joint bind transform. Never overwrite imported
        # visual-scene rest transforms with this derived preview context.
        bind_global = _inverse_affine_matrix(source_inverse, f"COLLADA inverse bind for {name!r}")
        product = _matrix_multiply(_matrix_multiply(bind_global, source_inverse), bind_shape)
        residual = max(abs(product[row][column] - (1.0 if row == column else 0.0))
                       for row in range(4) for column in range(4))
        visual_product = _matrix_multiply(_matrix_multiply(bone.rest_matrix, source_inverse), bind_shape)
        visual_residual = max(abs(visual_product[row][column] - (1.0 if row == column else 0.0))
                              for row in range(4) for column in range(4))
        residual_values.append(residual)
        if residual > worst[0]:
            worst = (residual, name)
        reasons = []
        if matrix_delta is not None and matrix_delta > tolerance:
            reasons.append("controller_inverse_bind_differs_from_skeleton_record")
        if reasons:
            failures.append(name)
        joint_details.append({
            "joint": name,
            "status": "mismatch" if reasons else "matched",
            "bind_context": "controller_inverse_bind_reference",
            "provenance": "creator_authored_override" if is_overridden else "source",
            "failure_reasons": reasons,
            "source_inverse_bind_max_delta": matrix_delta,
            "controller_bind_global_translation": tuple(bind_global[row][3] for row in range(3)),
            "joint_global_translation": tuple(bone.rest_matrix[row][3] for row in range(3)),
            "inverse_bind_translation": tuple(source_inverse[row][3] for row in range(3)),
            "bind_product_translation": tuple(product[row][3] for row in range(3)),
            "bind_product_linear_residual": max(
                abs(product[row][column] - (1.0 if row == column else 0.0))
                for row in range(3) for column in range(3)),
            "max_residual": residual,
            "active_visual_scene_residual": visual_residual,
        })
    return {
        "valid": not mapping_issues and not failures and len(controller.joint_names) > 0,
        "tolerance": float(tolerance),
        "joint_count": len(controller.joint_names),
        "checked_joint_count": len(controller.joint_names) - len(mapping_issues),
        "matrix_residual_max": worst[0],
        "matrix_residual_mean": sum(residual_values) / len(residual_values) if residual_values else 0.0,
        "matrix_residual_rms": math.sqrt(sum(value * value for value in residual_values) / len(residual_values))
                               if residual_values else 0.0,
        "bind_context_source": "COLLADA source inverse-bind matrices",
        "active_visual_scene_residual_max": max(
            (item.get("active_visual_scene_residual", 0.0) for item in joint_details), default=0.0),
        "worst_joint": worst[1],
        "mismatched_joint_count": len(failures),
        "mismatched_joints": failures[:16],
        "mismatched_joint_names": list(failures),
        "mismatched_joint_details": [item for item in joint_details
                                     if item.get("status") != "matched"],
        "mapping_issue_count": len(mapping_issues),
        "mapping_issues": mapping_issues[:16],
        "creator_override_joint_count": sum(
            1 for name in controller.joint_names
            if inverse_bind_overrides is not None and name in inverse_bind_overrides),
        "largest_joint_residuals": sorted(
            joint_details,
            key=lambda item: float(item.get("max_residual", float("inf"))),
            reverse=True,
        )[:8],
        "matrix_convention": "column-vector equivalent of COLLADA (v * BSM * IBM * JM)",
    }


@dataclass
class UnresolvedSkinData:
    """Imported indexed weights retained until a user resolves their source group map."""

    group_maps: list[list[str]]
    indexed_weights: list[dict[int, float]]
    reason: str
    source_armature_name: str | None = None
    source_mesh_data_name: str | None = None
    source_linkage: str = "missing"
    review_decisions: list[dict[str, Any]] = field(default_factory=list)
    raw_weight_records: list[list[list[int | float]]] | None = None
    source_object_record_id: str | None = None
    source_mesh_record_id: str | None = None
    source_armature_record_id: str | None = None
    group_map_record_ids: list[str] | None = None

    def __getstate__(self):
        # Kept results belong to these exact rows; a copy works them out again.
        return {name: value for name, value in self.__dict__.items() if not name.startswith("_kept_")}

    def _rows(self) -> tuple:
        return self.indexed_weights, self.raw_weight_records

    def _is_kept_for_rows(self, kept) -> bool:
        """Tell whether a kept result was made from the rows stored now.

        Weight rows are replaced, never edited in place, so the same row objects mean
        the same weights. Anything else is worked out again.
        """
        if kept is None:
            return False
        for before, now in zip(kept[0], self._rows()):
            if before is None or now is None:
                if before is not now:
                    return False
            elif len(before) != len(now) or not all(map(operator.is_, before, now)):
                return False
        return True

    def _keep_for_rows(self, value) -> tuple:
        return tuple(None if rows is None else tuple(rows) for rows in self._rows()), value

    def weight_summary(self) -> dict[str, Any]:
        """Count what the stored weights contain. Callers must not change the result."""
        kept = self.__dict__.get("_kept_summary")
        if self._is_kept_for_rows(kept):
            return kept[1]
        used_indices = {index for row in self.indexed_weights for index, value in row.items()
                        if isinstance(value, (int, float)) and not isinstance(value, bool) and value != 0}
        raw_rows = self.raw_weight_records or [
            [[index, weight] for index, weight in sorted(row.items())]
            for row in self.indexed_weights
        ]
        nonfinite_weights = sum(1 for row in raw_rows for record in row
                                if isinstance(record, (list, tuple)) and len(record) == 2
                                and isinstance(record[1], (int, float))
                                and not math.isfinite(record[1]))
        nonpositive_weights = sum(1 for row in self.indexed_weights for weight in row.values()
                                  if isinstance(weight, (int, float)) and not isinstance(weight, bool)
                                  and weight <= 0)
        duplicate_records = 0
        conflicting_duplicate_records = 0
        for raw_row in raw_rows:
            values_by_index: dict[int, list[float]] = {}
            for pair in raw_row:
                if isinstance(pair, (list, tuple)) and len(pair) == 2 and type(pair[0]) is int:
                    values_by_index.setdefault(pair[0], []).append(pair[1])
            duplicate_records += sum(max(0, len(values) - 1) for values in values_by_index.values())
            conflicting_duplicate_records += sum(
                1 for values in values_by_index.values()
                if len(values) > 1 and any(not math.isclose(values[0], value, abs_tol=1e-12)
                                           for value in values[1:])
            )
        summary = {
            "used_indices": frozenset(used_indices),
            "weighted_vertices": sum(bool(row) for row in self.indexed_weights),
            "uncovered_vertices": sum(not row for row in self.indexed_weights),
            "total_records": sum(len(row) for row in raw_rows),
            "nonfinite_weights": nonfinite_weights,
            "nonpositive_weights": nonpositive_weights,
            "duplicate_records": duplicate_records,
            "conflicting_duplicate_records": conflicting_duplicate_records,
        }
        self._kept_summary = self._keep_for_rows(summary)
        return summary

    def _validate_weights(self, maximum_groups: int) -> None:
        kept = self.__dict__.get("_kept_check")
        if self._is_kept_for_rows(kept) and kept[1] == maximum_groups:
            return
        raw_totals = None
        if self.raw_weight_records is not None:
            raw_totals = []
            for vertex_index, records in enumerate(self.raw_weight_records):
                if not isinstance(records, list) or len(records) > MAX_INFLUENCES:
                    raise RiggingError(f"Vertex {vertex_index} has an invalid raw influence record count")
                aggregate: dict[int, float] = {}
                for record in records:
                    if (not isinstance(record, list) or len(record) != 2 or type(record[0]) is not int
                            or record[0] < 0 or isinstance(record[1], bool)
                            or not isinstance(record[1], (int, float)) or not math.isfinite(record[1])
                            or record[1] < 0.0 or record[1] > 1.0):
                        raise RiggingError(f"Vertex {vertex_index} has a malformed raw influence record")
                    aggregate[record[0]] = aggregate.get(record[0], 0.0) + float(record[1])
                raw_totals.append(aggregate)
        for vertex_index, row in enumerate(self.indexed_weights):
            if not isinstance(row, dict) or len(row) > MAX_INFLUENCES:
                raise RiggingError("Unresolved skin weights contain an invalid influence row")
            if raw_totals is not None and row != raw_totals[vertex_index]:
                if set(row) != set(raw_totals[vertex_index]) or any(
                    not math.isclose(row[index], raw_totals[vertex_index][index], rel_tol=1e-7, abs_tol=1e-9)
                    for index in row
                ):
                    raise RiggingError(f"Vertex {vertex_index} aggregate differs from retained raw weights")
            for index, weight in row.items():
                if type(index) is not int or not 0 <= index < maximum_groups:
                    raise RiggingError("Unresolved skin weight references an invalid group index")
                if (isinstance(weight, bool) or not isinstance(weight, (int, float))
                        or not math.isfinite(weight) or weight < 0
                        or weight > (raw_totals[vertex_index].get(index, 0.0)
                                     if raw_totals is not None else 1.0)):
                    raise RiggingError("Unresolved skin weight is invalid")
        self._kept_check = self._keep_for_rows(maximum_groups)

    def validate(self, vertex_count: int) -> None:
        if (not isinstance(self.group_maps, list) or not 1 <= len(self.group_maps) <= 100
                or not isinstance(self.indexed_weights, list) or len(self.indexed_weights) != vertex_count):
            raise RiggingError("Unresolved skin maps and weight rows must be bounded and match the mesh")
        maximum_groups = 0
        for group_map in self.group_maps:
            if not isinstance(group_map, list) or not 1 <= len(group_map) <= 4096:
                raise RiggingError("Unresolved skin group map is empty or oversized")
            names = set()
            for name in group_map:
                if not isinstance(name, str) or not name.strip() or len(name) > 128:
                    raise RiggingError("Unresolved skin map contains an invalid source group name")
                if name.casefold() in names:
                    raise RiggingError("Unresolved skin map contains duplicate group names")
                names.add(name.casefold())
            maximum_groups = max(maximum_groups, len(group_map))
        if self.raw_weight_records is not None and (
                not isinstance(self.raw_weight_records, list) or len(self.raw_weight_records) != vertex_count):
            raise RiggingError("Raw imported weight records must match the mesh vertex count")
        self._validate_weights(maximum_groups)
        if not isinstance(self.reason, str) or not self.reason.strip() or len(self.reason) > 1024:
            raise RiggingError("Unresolved skin data must explain why its mapping needs review")
        if self.source_armature_name is not None and (
                not isinstance(self.source_armature_name, str) or len(self.source_armature_name) > 256):
            raise RiggingError("Unresolved skin armature label is invalid")
        if self.source_mesh_data_name is not None and (
                not isinstance(self.source_mesh_data_name, str) or len(self.source_mesh_data_name) > 256):
            raise RiggingError("Unresolved skin mesh-data label is invalid")
        if self.source_linkage not in {"missing", "armature_modifier", "armature_parent", "controller_instance"}:
            raise RiggingError("Unresolved skin source-linkage classification is invalid")
        for label, value in (("object", self.source_object_record_id),
                             ("mesh", self.source_mesh_record_id),
                             ("armature", self.source_armature_record_id)):
            if value is not None and (not isinstance(value, str) or len(value) > 128):
                raise RiggingError(f"Unresolved skin source {label} record identifier is invalid")
        if self.group_map_record_ids is not None:
            if (not isinstance(self.group_map_record_ids, list)
                    or len(self.group_map_record_ids) != len(self.group_maps)
                    or any(not isinstance(item, str) or not item or len(item) > 128
                           for item in self.group_map_record_ids)
                    or len(set(self.group_map_record_ids)) != len(self.group_map_record_ids)):
                raise RiggingError("Unresolved skin group-map record identifiers are invalid")
        if not isinstance(self.review_decisions, list) or len(self.review_decisions) > 1000:
            raise RiggingError("Unresolved skin review history is invalid or excessive")
        for item in self.review_decisions:
            if (not isinstance(item, dict)
                    or not {"candidate_id", "decision", "skeleton_id", "fingerprint", "evidence"}.issubset(item)
                    or set(item) - {"candidate_id", "decision", "skeleton_id", "fingerprint", "evidence",
                                    "assignment_scope"}
                    or not isinstance(item["candidate_id"], str) or len(item["candidate_id"]) > 128
                    or item["decision"] not in {"approved", "rejected", "returned_to_unresolved"}
                    or (item["skeleton_id"] is not None and not isinstance(item["skeleton_id"], str))
                    or not isinstance(item["fingerprint"], str) or len(item["fingerprint"]) != 64
                    or not isinstance(item["evidence"], dict)
                    or ("assignment_scope" in item
                        and item["assignment_scope"] != "creator_confirmed_batch")):
                raise RiggingError("Unresolved skin review history contains an invalid decision")

    def to_dict(self) -> dict[str, Any]:
        self.validate(len(self.indexed_weights))
        return {
            "group_maps": [list(names) for names in self.group_maps],
            "indexed_weights": [
                [[index, weight] for index, weight in sorted(row.items())]
                for row in self.indexed_weights
            ],
            "reason": self.reason,
            "source_armature_name": self.source_armature_name,
            "source_mesh_data_name": self.source_mesh_data_name,
            "source_linkage": self.source_linkage,
            "review_decisions": copy_review_decisions(self.review_decisions),
            **({"raw_weight_records": [[list(pair) for pair in row]
                                        for row in self.raw_weight_records]}
               if self.raw_weight_records is not None else {}),
            "source_object_record_id": self.source_object_record_id,
            "source_mesh_record_id": self.source_mesh_record_id,
            "source_armature_record_id": self.source_armature_record_id,
            "group_map_record_ids": (list(self.group_map_record_ids)
                                      if self.group_map_record_ids is not None else None),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "UnresolvedSkinData":
        if not isinstance(data, Mapping) or not isinstance(data.get("indexed_weights"), list):
            raise RiggingError("Unresolved skin data must contain indexed weight rows")
        rows = []
        for raw_row in data["indexed_weights"]:
            if not isinstance(raw_row, list):
                raise RiggingError("Unresolved skin weight row is malformed")
            row = {}
            for pair in raw_row:
                if not isinstance(pair, list) or len(pair) != 2 or type(pair[0]) is not int or pair[0] in row:
                    raise RiggingError("Unresolved skin weight entry is malformed")
                row[pair[0]] = pair[1]
            rows.append(row)
        result = cls(data.get("group_maps"), rows, data.get("reason", ""),
                     data.get("source_armature_name"), data.get("source_mesh_data_name"),
                     data.get("source_linkage", "missing"),
                     copy_review_decisions(data.get("review_decisions", [])),
                     copy_review_weight_records(data.get("raw_weight_records")),
                     data.get("source_object_record_id"), data.get("source_mesh_record_id"),
                     data.get("source_armature_record_id"),
                     list(data["group_map_record_ids"])
                     if data.get("group_map_record_ids") is not None else None)
        result.validate(len(rows))
        return result


def copy_review_decisions(value):
    """Copy the small, JSON-compatible decision records without aliasing callers."""
    if not isinstance(value, list):
        raise RiggingError("Unresolved skin review history must be a list")
    return copy.deepcopy(value)


def copy_review_weight_records(value):
    if value is None:
        return None
    if not isinstance(value, list):
        raise RiggingError("Raw imported weight records must be a list")
    return [[list(record) if isinstance(record, list) else record for record in row]
            if isinstance(row, list) else row for row in value]


def deformed_vertices(skeleton: Skeleton, binding: SkinBinding, *, cancel_event=None,
                      progress=None) -> list[Vec3]:
    """Apply bounded linear blend skinning from immutable bind positions."""
    if all(bone.pose_translation == (0.0, 0.0, 0.0)
           and bone.pose_rotation_degrees == (0.0, 0.0, 0.0) for bone in skeleton.bones) \
            and not skeleton.avatar_shape_values:
        return list(binding.rest_vertices)
    by_id = {bone.id: bone for bone in skeleton.bones}
    posed_global: dict[str, tuple[tuple[float, ...], ...]] = {}

    def multiply(a, b):
        return tuple(tuple(sum(a[row][k] * b[k][column] for k in range(4))
                           for column in range(4)) for row in range(4))

    def translation(value):
        return ((1.0, 0.0, 0.0, value[0]), (0.0, 1.0, 0.0, value[1]),
                (0.0, 0.0, 1.0, value[2]), (0.0, 0.0, 0.0, 1.0))

    def scale_matrix(value):
        return ((value[0], 0.0, 0.0, 0.0), (0.0, value[1], 0.0, 0.0),
                (0.0, 0.0, value[2], 0.0), (0.0, 0.0, 0.0, 1.0))

    def inverse_affine(matrix):
        a = [list(matrix[row][:3]) + [1.0 if row == column else 0.0 for column in range(3)]
             for row in range(3)]
        for column in range(3):
            pivot = max(range(column, 3), key=lambda row: abs(a[row][column]))
            if abs(a[pivot][column]) <= 1e-12:
                raise RiggingError("Bone rest transform must be invertible")
            a[column], a[pivot] = a[pivot], a[column]
            divisor = a[column][column]
            a[column] = [value / divisor for value in a[column]]
            for row in range(3):
                if row == column:
                    continue
                factor = a[row][column]
                a[row] = [a[row][index] - factor * a[column][index] for index in range(6)]
        linear = [row[3:] for row in a]
        offset = tuple(-sum(linear[row][column] * matrix[column][3] for column in range(3))
                       for row in range(3))
        return tuple(tuple(linear[row][column] for column in range(3)) + (offset[row],)
                     for row in range(3)) + ((0.0, 0.0, 0.0, 1.0),)

    def rotation(value):
        x, y, z = (math.radians(component) for component in value)
        cx, sx, cy, sy, cz, sz = math.cos(x), math.sin(x), math.cos(y), math.sin(y), math.cos(z), math.sin(z)
        rx = ((1.0, 0.0, 0.0, 0.0), (0.0, cx, -sx, 0.0), (0.0, sx, cx, 0.0), (0.0, 0.0, 0.0, 1.0))
        ry = ((cy, 0.0, sy, 0.0), (0.0, 1.0, 0.0, 0.0), (-sy, 0.0, cy, 0.0), (0.0, 0.0, 0.0, 1.0))
        rz = ((cz, -sz, 0.0, 0.0), (sz, cz, 0.0, 0.0), (0.0, 0.0, 1.0, 0.0), (0.0, 0.0, 0.0, 1.0))
        return multiply(multiply(rz, ry), rx)

    from .avatar_shape import effective_bone_effects
    from .viewer_collision_baselines import (
        collision_baseline_status, collision_volume_baselines,
    )
    shape_effects = effective_bone_effects(skeleton)
    baseline_status = collision_baseline_status(skeleton)
    collision_baselines = collision_volume_baselines() if baseline_status["active"] else {}
    rest_global = {
        bone.id: ((binding.controller_bind_globals or {}).get(bone.id)
                  or bone.rest_matrix or translation(bone.head))
        for bone in skeleton.bones
    }
    for bone in skeleton.bones:
        parent = by_id.get(bone.parent_id) if bone.parent_id else None
        rest_local = (multiply(inverse_affine(rest_global[parent.id]), rest_global[bone.id])
                      if parent else rest_global[bone.id])
        if bone.name in shape_effects:
            scale_delta, local_offset = shape_effects[bone.name]
            # Viewer volume_morph/param_skeleton values are additive changes to
            # the joint's current local scale. Preserve any scale already present
            # in the imported rest matrix and convert the absolute target scale
            # into a multiplier for the existing basis. A DCC rest matrix without
            # encoded scale has a unit basis; no SL skeleton is inferred here.
            basis = tuple(tuple(rest_local[row][column] for row in range(3))
                          for column in range(3))
            base_scale = tuple(math.sqrt(sum(component * component for component in axis))
                               for axis in basis)
            if any(not math.isfinite(value) or value <= 1e-12 for value in base_scale):
                raise RiggingError(f"Avatar shape has a singular rest scale on bone {bone.name!r}")
            for first in range(3):
                for second in range(first + 1, 3):
                    dot = sum(basis[first][axis] * basis[second][axis] for axis in range(3))
                    if abs(dot / (base_scale[first] * base_scale[second])) > 1e-5:
                        raise RiggingError(
                            f"Avatar shape cannot safely scale a sheared rest basis on bone {bone.name!r}"
                        )
            reference = collision_baselines.get(bone.name)
            if reference is not None:
                # Viewer collision-volume distortions are additive to the
                # pinned standard volume. Apply that target as a ratio over
                # the preserved imported local basis so an approved custom rig
                # keeps its neutral proportions without rewriting its rest data.
                reference_scale = tuple(reference["scale"])
                target_scale = tuple(reference_scale[axis] + scale_delta[axis]
                                     for axis in range(3))
                local_scale = tuple(target_scale[axis] / reference_scale[axis]
                                    for axis in range(3))
            else:
                target_scale = tuple(base_scale[axis] + scale_delta[axis] for axis in range(3))
                local_scale = tuple(target_scale[axis] / base_scale[axis] for axis in range(3))
            if any(not math.isfinite(value) or value <= 1e-8 for value in target_scale):
                raise RiggingError(f"Avatar shape produces an invalid scale on bone {bone.name!r}")
            rest_local = multiply(rest_local, scale_matrix(local_scale))
            rest_local = tuple(tuple(row[:3]) + (row[3] + local_offset[index],)
                               for index, row in enumerate(rest_local[:3])) + (rest_local[3],)
        pose_delta = multiply(translation(bone.pose_translation), rotation(bone.pose_rotation_degrees))
        local_pose = multiply(rest_local, pose_delta)
        posed_global[bone.id] = multiply(posed_global[parent.id], local_pose) if parent else local_pose

    skin_matrices = {}
    for bone in skeleton.bones:
        inverse_bind = ((binding.inverse_bind_overrides or {}).get(bone.id)
                        or bone.inverse_bind_matrix or inverse_affine(rest_global[bone.id]))
        skin_matrices[bone.id] = multiply(posed_global[bone.id], inverse_bind)
    mesh_to_skeleton = binding.mesh_to_skeleton_matrix or (
        (1.0, 0.0, 0.0, 0.0), (0.0, 1.0, 0.0, 0.0),
        (0.0, 0.0, 1.0, 0.0), (0.0, 0.0, 0.0, 1.0))
    skeleton_to_mesh = _inverse_affine_matrix(mesh_to_skeleton, "Mesh-to-skeleton bind transform")
    result: list[Vec3] = []
    from .task_control import check_cancelled
    for vertex_index, (rest, weights) in enumerate(zip(binding.rest_vertices, binding.weights)):
        if vertex_index % 1024 == 0:
            check_cancelled(cancel_event)
            if progress is not None:
                progress(vertex_index, len(binding.weights), "Evaluating current mesh pose")
        point = [0.0, 0.0, 0.0]
        skeleton_rest = _matrix_point(mesh_to_skeleton, rest)
        total = sum(weight for bone_id, weight in weights.items() if by_id[bone_id].use_deform)
        if total <= 0.0:
            result.append(rest)
            continue
        for bone_id, weight in weights.items():
            if not by_id[bone_id].use_deform:
                continue
            weight /= total
            matrix = skin_matrices[bone_id]
            transformed = _matrix_point(matrix, skeleton_rest)
            for axis in range(3):
                point[axis] += transformed[axis] * weight
        result.append(_matrix_point(skeleton_to_mesh, tuple(point)))
    return result
