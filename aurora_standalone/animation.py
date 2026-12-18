# SPDX-License-Identifier: GPL-2.0-or-later
"""Validated animation-curve data for the Aurora scene model."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any, Mapping
import uuid


MAX_ANIMATION_CURVES = 200_000
MAX_ANIMATION_KEYS_PER_CURVE = 1_000_000
MAX_ANIMATION_KEYS_TOTAL = 2_000_000


class AnimationError(ValueError):
    """Invalid animation clip or keyframe data."""


def _uuid(value: Any, label: str) -> str:
    try:
        return str(uuid.UUID(value))
    except (ValueError, TypeError, AttributeError) as exc:
        raise AnimationError(f"{label} must be a UUID") from exc


def _finite(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise AnimationError(f"{label} must be a finite number")
    try:
        result = float(value)
    except (OverflowError, ValueError) as exc:
        raise AnimationError(f"{label} must be a finite number") from exc
    if not math.isfinite(result):
        raise AnimationError(f"{label} must be a finite number")
    return result


@dataclass
class AnimationKeyframe:
    frame: float
    value: float
    interpolation: str = "linear"
    left_handle: tuple[float, float] | None = None
    right_handle: tuple[float, float] | None = None

    def validate(self) -> None:
        self.frame = _finite(self.frame, "Keyframe time")
        self.value = _finite(self.value, "Keyframe value")
        if not isinstance(self.interpolation, str) or self.interpolation not in {"linear", "constant", "bezier"}:
            raise AnimationError("Keyframe interpolation must be linear, constant, or bezier")
        for label, handle in (("left", self.left_handle), ("right", self.right_handle)):
            if handle is not None:
                if not isinstance(handle, (tuple, list)) or len(handle) != 2:
                    raise AnimationError(f"{label.title()} Bezier handle must contain time and value")
                parsed = (_finite(handle[0], f"{label.title()} handle time"),
                          _finite(handle[1], f"{label.title()} handle value"))
                setattr(self, f"{label}_handle", parsed)
        if self.interpolation == "bezier" and (self.left_handle is None or self.right_handle is None):
            raise AnimationError("Bezier keyframes require both control handles")

    def to_dict(self) -> dict[str, Any]:
        self.validate()
        return {
            "frame": self.frame, "value": self.value, "interpolation": self.interpolation,
            "left_handle": list(self.left_handle) if self.left_handle is not None else None,
            "right_handle": list(self.right_handle) if self.right_handle is not None else None,
        }

    @classmethod
    def from_dict(cls, data: object) -> "AnimationKeyframe":
        if not isinstance(data, Mapping):
            raise AnimationError("Keyframe data must be an object")
        item = cls(data.get("frame"), data.get("value"), data.get("interpolation", "linear"),
                   data.get("left_handle"), data.get("right_handle"))
        item.validate()
        return item


@dataclass
class AnimationCurve:
    skeleton_id: str
    bone_id: str
    path: str
    component: int
    keyframes: list[AnimationKeyframe] = field(default_factory=list)

    def validate(self) -> None:
        self.skeleton_id = _uuid(self.skeleton_id, "Animation skeleton ID")
        self.bone_id = _uuid(self.bone_id, "Animation bone ID")
        if not isinstance(self.path, str) or self.path not in {"translation", "rotation_euler", "rotation_quaternion"}:
            raise AnimationError(f"Unsupported bone animation path: {self.path!r}")
        components = 4 if self.path == "rotation_quaternion" else 3
        if type(self.component) is not int or not 0 <= self.component < components:
            raise AnimationError("Animation curve component is outside its property")
        if (not isinstance(self.keyframes, list) or not self.keyframes
                or len(self.keyframes) > MAX_ANIMATION_KEYS_PER_CURVE):
            raise AnimationError("Animation curves need 1-1,000,000 keyframes")
        previous = -math.inf
        for key in self.keyframes:
            if not isinstance(key, AnimationKeyframe):
                raise AnimationError("Animation curve contains invalid keyframe data")
            key.validate()
            if key.frame <= previous:
                raise AnimationError("Animation keyframe times must be strictly increasing")
            previous = key.frame

    def sample(self, frame: float) -> float:
        frame = _finite(frame, "Animation frame")
        keys = self.keyframes
        if frame <= keys[0].frame:
            return keys[0].value
        if frame >= keys[-1].frame:
            return keys[-1].value
        low, high = 0, len(keys) - 1
        while high - low > 1:
            middle = (low + high) // 2
            if keys[middle].frame <= frame:
                low = middle
            else:
                high = middle
        first, second = keys[low], keys[high]
        width = second.frame - first.frame
        factor = (frame - first.frame) / width
        if first.interpolation == "constant":
            return first.value
        if first.interpolation == "bezier":
            left = first.right_handle
            right = second.left_handle
            assert left is not None and right is not None
            # Invert the cubic Bezier time coordinate with a bounded bisection.
            lower, upper = 0.0, 1.0
            for _ in range(32):
                t = (lower + upper) * 0.5
                one = 1.0 - t
                x = one**3 * first.frame + 3 * one**2 * t * left[0] + 3 * one * t**2 * right[0] + t**3 * second.frame
                if x < frame:
                    lower = t
                else:
                    upper = t
            t = (lower + upper) * 0.5
            one = 1.0 - t
            return (one**3 * first.value + 3 * one**2 * t * left[1]
                    + 3 * one * t**2 * right[1] + t**3 * second.value)
        return first.value + (second.value - first.value) * factor

    def to_dict(self) -> dict[str, Any]:
        self.validate()
        return {"skeleton_id": self.skeleton_id, "bone_id": self.bone_id,
                "path": self.path, "component": self.component,
                "keyframes": [key.to_dict() for key in self.keyframes]}

    @classmethod
    def from_dict(cls, data: object) -> "AnimationCurve":
        if not isinstance(data, Mapping) or not isinstance(data.get("keyframes"), list):
            raise AnimationError("Animation curve data must contain a keyframe list")
        item = cls(data.get("skeleton_id"), data.get("bone_id"), data.get("path"),
                   data.get("component"), [AnimationKeyframe.from_dict(key) for key in data["keyframes"]])
        item.validate()
        return item


@dataclass
class AnimationClip:
    id: str
    name: str
    frame_rate: float
    curves: list[AnimationCurve] = field(default_factory=list)
    source: str = "aurora"
    source_metadata: dict[str, Any] = field(default_factory=dict)

    def validate(self) -> None:
        self.id = _uuid(self.id, "Animation clip ID")
        if not isinstance(self.name, str) or not self.name.strip() or len(self.name) > 512:
            raise AnimationError("Animation clip name must contain 1-512 characters")
        self.frame_rate = _finite(self.frame_rate, "Animation frame rate")
        if not 0.001 <= self.frame_rate <= 1000.0:
            raise AnimationError("Animation frame rate must be between 0.001 and 1000")
        if not isinstance(self.source, str) or not self.source or len(self.source) > 128:
            raise AnimationError("Animation source label is invalid")
        if not isinstance(self.source_metadata, dict) or len(self.source_metadata) > 256:
            raise AnimationError("Animation source metadata is invalid")
        try:
            import json
            encoded_metadata = json.dumps(self.source_metadata, allow_nan=False)
        except (TypeError, ValueError, RecursionError) as exc:
            raise AnimationError("Animation source metadata must be finite JSON data") from exc
        if len(encoded_metadata) > 256_000:
            raise AnimationError("Animation source metadata exceeds 256 KiB")
        if not isinstance(self.curves, list) or len(self.curves) > MAX_ANIMATION_CURVES:
            raise AnimationError("Animation clip may contain at most 200,000 curves")
        total_keys = 0
        seen = set()
        rotation_modes: dict[tuple[str, str], set[str]] = {}
        for curve in self.curves:
            if not isinstance(curve, AnimationCurve):
                raise AnimationError("Animation clip contains invalid curve data")
            curve.validate()
            key = (curve.skeleton_id, curve.bone_id, curve.path, curve.component)
            if key in seen:
                raise AnimationError("Animation clip contains duplicate property curves")
            seen.add(key)
            if curve.path in {"rotation_euler", "rotation_quaternion"}:
                rotation_modes.setdefault((curve.skeleton_id, curve.bone_id), set()).add(curve.path)
            total_keys += len(curve.keyframes)
            if total_keys > MAX_ANIMATION_KEYS_TOTAL:
                raise AnimationError("Animation clip exceeds the two-million-key safety limit")
        if any(len(modes) > 1 for modes in rotation_modes.values()):
            raise AnimationError("A bone animation cannot mix Euler and quaternion rotation curves")

    @property
    def frame_start(self) -> float:
        return min((key.frame for curve in self.curves for key in curve.keyframes), default=1.0)

    @property
    def frame_end(self) -> float:
        return max((key.frame for curve in self.curves for key in curve.keyframes), default=1.0)

    def to_dict(self) -> dict[str, Any]:
        self.validate()
        return {"id": self.id, "name": self.name, "frame_rate": self.frame_rate,
                "curves": [curve.to_dict() for curve in self.curves],
                "source": self.source, "source_metadata": self.source_metadata}

    @classmethod
    def from_dict(cls, data: object) -> "AnimationClip":
        if not isinstance(data, Mapping) or not isinstance(data.get("curves"), list):
            raise AnimationError("Animation clip data must contain a curve list")
        item = cls(data.get("id"), data.get("name"), data.get("frame_rate"),
                   [AnimationCurve.from_dict(curve) for curve in data["curves"]],
                   data.get("source", "aurora"), data.get("source_metadata", {}))
        item.validate()
        return item
