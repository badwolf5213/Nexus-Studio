# SPDX-License-Identifier: GPL-2.0-or-later
"""Aurora-owned skeleton and first-pass linear translation skin data."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any, Mapping
import uuid


Vec3 = tuple[float, float, float]
MAX_BONES = 256
MAX_INFLUENCES = 4


class RiggingError(ValueError):
    """Invalid skeleton, binding, or skin-weight data."""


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


@dataclass
class Bone:
    id: str
    name: str
    parent_id: str | None
    head: Vec3
    tail: Vec3
    pose_translation: Vec3 = (0.0, 0.0, 0.0)
    pose_rotation_degrees: Vec3 = (0.0, 0.0, 0.0)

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
        if math.dist(self.head, self.tail) <= 1e-8:
            raise RiggingError("Bone head and tail must be different")

    def to_dict(self) -> dict[str, Any]:
        self.validate()
        return {"id": self.id, "name": self.name, "parent_id": self.parent_id,
                "head": list(self.head), "tail": list(self.tail),
                "pose_translation": list(self.pose_translation),
                "pose_rotation_degrees": list(self.pose_rotation_degrees)}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Bone:
        if not isinstance(data, Mapping):
            raise RiggingError("Bone data must be an object")
        bone = cls(data.get("id", ""), data.get("name", ""), data.get("parent_id"),
                   _vec3(data.get("head"), "Bone head"), _vec3(data.get("tail"), "Bone tail"),
                   _vec3(data.get("pose_translation", (0, 0, 0)), "Bone pose translation"),
                   _vec3(data.get("pose_rotation_degrees", (0, 0, 0)), "Bone pose rotation"))
        bone.validate()
        return bone


@dataclass
class Skeleton:
    id: str
    name: str
    mesh_object_id: str | None = None
    bones: list[Bone] = field(default_factory=list)
    profile_id: str | None = None

    def validate(self) -> None:
        _id(self.id, "Skeleton ID")
        if not isinstance(self.name, str) or not self.name.strip() or len(self.name) > 256:
            raise RiggingError("Skeleton name must contain 1-256 characters")
        if self.mesh_object_id is not None:
            _id(self.mesh_object_id, "Bound mesh object ID")
        if self.profile_id is not None and (not isinstance(self.profile_id, str) or not self.profile_id.strip() or len(self.profile_id) > 128):
            raise RiggingError("Skeleton profile ID must contain 1-128 characters")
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
        return {"id": self.id, "name": self.name, "mesh_object_id": self.mesh_object_id,
                "profile_id": self.profile_id,
                "bones": [bone.to_dict() for bone in self.bones]}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Skeleton:
        if not isinstance(data, Mapping) or not isinstance(data.get("bones"), list):
            raise RiggingError("Skeleton data must contain a bone list")
        skeleton = cls(data.get("id", ""), data.get("name", ""), data.get("mesh_object_id"),
                       [Bone.from_dict(item) for item in data["bones"]], data.get("profile_id"))
        skeleton.validate()
        return skeleton


@dataclass
class SkinBinding:
    skeleton_id: str
    rest_vertices: list[Vec3]
    weights: list[dict[str, float]]

    def validate(self, vertex_count: int, bone_ids: set[str]) -> None:
        _id(self.skeleton_id, "Skin skeleton ID")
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

    def to_dict(self) -> dict[str, Any]:
        return {"skeleton_id": self.skeleton_id,
                "rest_vertices": [list(point) for point in self.rest_vertices],
                "weights": [dict(sorted(row.items())) for row in self.weights]}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> SkinBinding:
        if not isinstance(data, Mapping) or not isinstance(data.get("weights"), list):
            raise RiggingError("Skin binding data must be an object")
        rest = data.get("rest_vertices")
        if not isinstance(rest, list):
            raise RiggingError("Skin binding must contain rest vertices")
        return cls(data.get("skeleton_id", ""), [_vec3(item, "Bind vertex") for item in rest],
                   [dict(row) if isinstance(row, Mapping) else row for row in data["weights"]])


def deformed_vertices(skeleton: Skeleton, binding: SkinBinding) -> list[Vec3]:
    """Apply bounded linear blend skinning from immutable bind positions."""
    if all(bone.pose_translation == (0.0, 0.0, 0.0)
           and bone.pose_rotation_degrees == (0.0, 0.0, 0.0) for bone in skeleton.bones):
        return list(binding.rest_vertices)
    by_id = {bone.id: bone for bone in skeleton.bones}
    posed_global: dict[str, tuple[tuple[float, ...], ...]] = {}

    def multiply(a, b):
        return tuple(tuple(sum(a[row][k] * b[k][column] for k in range(4))
                           for column in range(4)) for row in range(4))

    def translation(value):
        return ((1.0, 0.0, 0.0, value[0]), (0.0, 1.0, 0.0, value[1]),
                (0.0, 0.0, 1.0, value[2]), (0.0, 0.0, 0.0, 1.0))

    def rotation(value):
        x, y, z = (math.radians(component) for component in value)
        cx, sx, cy, sy, cz, sz = math.cos(x), math.sin(x), math.cos(y), math.sin(y), math.cos(z), math.sin(z)
        rx = ((1.0, 0.0, 0.0, 0.0), (0.0, cx, -sx, 0.0), (0.0, sx, cx, 0.0), (0.0, 0.0, 0.0, 1.0))
        ry = ((cy, 0.0, sy, 0.0), (0.0, 1.0, 0.0, 0.0), (-sy, 0.0, cy, 0.0), (0.0, 0.0, 0.0, 1.0))
        rz = ((cz, -sz, 0.0, 0.0), (sz, cz, 0.0, 0.0), (0.0, 0.0, 1.0, 0.0), (0.0, 0.0, 0.0, 1.0))
        return multiply(multiply(rz, ry), rx)

    for bone in skeleton.bones:
        parent = by_id.get(bone.parent_id) if bone.parent_id else None
        local_head = bone.head if parent is None else tuple(bone.head[axis] - parent.head[axis] for axis in range(3))
        local_pose = multiply(
            translation(tuple(local_head[axis] + bone.pose_translation[axis] for axis in range(3))),
            rotation(bone.pose_rotation_degrees),
        )
        posed_global[bone.id] = multiply(posed_global[parent.id], local_pose) if parent else local_pose

    skin_matrices = {}
    for bone in skeleton.bones:
        # Bind matrices are translation-only in this initial rig format.
        head = bone.head
        inverse_bind = translation((-head[0], -head[1], -head[2]))
        skin_matrices[bone.id] = multiply(posed_global[bone.id], inverse_bind)
    result: list[Vec3] = []
    for rest, weights in zip(binding.rest_vertices, binding.weights):
        point = [0.0, 0.0, 0.0]
        total = 0.0
        for bone_id, weight in weights.items():
            matrix = skin_matrices[bone_id]
            transformed = tuple(sum(matrix[row][column] * (*rest, 1.0)[column] for column in range(4))
                                for row in range(3))
            for axis in range(3):
                point[axis] += transformed[axis] * weight
            total += weight
        result.append(tuple(point) if total else rest)
    return result
