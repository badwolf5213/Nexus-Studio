# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded import of Second Life .anim tracks onto the explicit Viewer target."""

from __future__ import annotations

import math
import struct
import uuid

from .animation import AnimationClip, AnimationCurve, AnimationKeyframe
from .rigging import Skeleton
from .skeleton_compatibility import VIEWER_ANIMATION_PROFILE_ID, create_viewer_animation_skeleton


MAX_ANIM_BYTES = 250_000
MAX_ANIM_SECONDS = 60.0
MAX_ANIM_JOINTS = 216
MAX_KEYS_PER_CURVE = 20_000
MAX_NAME_BYTES = 255


class AnimImportError(ValueError):
    """An animation cannot safely be represented by the current local clip model."""


class _Reader:
    def __init__(self, payload: bytes):
        if not isinstance(payload, bytes) or not payload:
            raise AnimImportError("Animation input must be non-empty bytes")
        if len(payload) > MAX_ANIM_BYTES:
            raise AnimImportError(f"Second Life .anim assets are limited to {MAX_ANIM_BYTES:,} bytes")
        self.data = payload
        self.offset = 0

    def read(self, fmt: str):
        size = struct.calcsize(fmt)
        if self.offset + size > len(self.data):
            raise AnimImportError("Animation file is truncated")
        values = struct.unpack_from(fmt, self.data, self.offset)
        self.offset += size
        return values

    def cstring(self, maximum: int = MAX_NAME_BYTES) -> str:
        end = self.data.find(b"\0", self.offset, min(len(self.data), self.offset + maximum + 1))
        if end < 0:
            raise AnimImportError("Animation contains a missing or overlong NUL-terminated string")
        raw = self.data[self.offset:end]
        self.offset = end + 1
        try:
            return raw.decode("ascii", "strict")
        except UnicodeDecodeError as exc:
            raise AnimImportError("Animation strings and joint names must be ASCII") from exc


def _finite(value: float, label: str) -> float:
    if not math.isfinite(value):
        raise AnimImportError(f"Animation {label} is non-finite")
    return value


def _decode_u16(value: int, low: float, high: float) -> float:
    result = value * ((high - low) / 65535.0) + low
    # Match the viewer-derived quantizer's zero snap at one quantization unit.
    if abs(result) < (high - low) / 65535.0:
        return 0.0
    return result


def import_sl_anim(payload: bytes, skeleton: Skeleton, *, frame_rate: float = 24.0,
                   name: str = "Imported SL Animation") -> AnimationClip:
    """Decode supported Viewer .anim tracks without mapping to an imported mesh rig.

    The target must be an unchanged pinned Viewer animation skeleton. Joint names
    resolve exactly; aliases and DAE controller skeletons are deliberately not used.
    The parser supports rotations and Viewer pelvis positions, but rejects IK
    constraints because the native clip model does not preserve/evaluate them.
    """
    if not isinstance(skeleton, Skeleton) or skeleton.profile_id != VIEWER_ANIMATION_PROFILE_ID:
        raise AnimImportError("Select the separate canonical Second Life Viewer animation skeleton first")
    try:
        skeleton.validate()
        canonical = create_viewer_animation_skeleton(skeleton.name)
    except (ValueError, TypeError) as exc:
        raise AnimImportError(f"Selected animation target is invalid: {exc}") from exc
    reference_by_name = {bone.name: bone for bone in canonical.bones}
    actual_by_id = {bone.id: bone for bone in skeleton.bones}
    reference_by_id = {bone.id: bone for bone in canonical.bones}
    if len(skeleton.bones) != 133 or len({bone.name for bone in skeleton.bones}) != 133 \
            or set(bone.name for bone in skeleton.bones) != set(reference_by_name):
        raise AnimImportError(".anim import requires the unmodified pinned Viewer animation skeleton")
    for bone in skeleton.bones:
        ref = reference_by_name[bone.name]
        parent_name = actual_by_id[bone.parent_id].name if bone.parent_id in actual_by_id else None
        ref_parent_name = reference_by_id[ref.parent_id].name if ref.parent_id in reference_by_id else None
        if (parent_name != ref_parent_name
                or any(abs(a - b) > 1e-8 for a, b in zip(bone.head, ref.head))
                or any(abs(a - b) > 1e-8 for a, b in zip(bone.tail, ref.tail))
                or any(
                abs(bone.rest_matrix[i][j] - ref.rest_matrix[i][j]) > 1e-8
                for i in range(4) for j in range(4))):
            raise AnimImportError(".anim import requires the unmodified pinned Viewer animation skeleton")
    if not isinstance(frame_rate, (int, float)) or isinstance(frame_rate, bool) \
            or not math.isfinite(frame_rate) or not 0.001 <= frame_rate <= 1000:
        raise AnimImportError("Playback frame rate must be finite and between 0.001 and 1000")
    if not isinstance(name, str) or not name.strip() or len(name) > 512:
        raise AnimImportError("Imported clip name must contain 1-512 characters")

    reader = _Reader(payload)
    version, subversion, priority, duration = reader.read("<HHh2xf")
    if (version, subversion) != (1, 0):
        raise AnimImportError(f"Unsupported Second Life animation version {version}.{subversion}")
    if not 0 <= priority <= 4:
        raise AnimImportError("Base animation priority is outside the supported Viewer range 0-4")
    duration = _finite(duration, "duration")
    if not 0.0 < duration <= MAX_ANIM_SECONDS:
        raise AnimImportError("Animation duration must be greater than zero and at most 60 seconds")
    emote_name = reader.cstring()
    loop_in, loop_out, loop_flag, ease_in, ease_out, hand_pose, joint_count = reader.read("<ffiffII")
    for label, value in (("loop-in point", loop_in), ("loop-out point", loop_out),
                         ("ease-in duration", ease_in), ("ease-out duration", ease_out)):
        _finite(value, label)
    if (loop_flag not in (0, 1) or not 0 <= loop_in <= duration or not 0 <= loop_out <= duration
            or ease_in < 0 or ease_out < 0 or hand_pose > 255):
        raise AnimImportError("Animation loop, ease, or hand-pose metadata is invalid")
    if not 1 <= joint_count <= min(MAX_ANIM_JOINTS, len(skeleton.bones)):
        raise AnimImportError("Animation joint count is outside the supported Viewer target range")

    by_name = {bone.name: bone for bone in skeleton.bones}
    curves: list[AnimationCurve] = []
    joint_priorities: dict[str, int] = {}
    seen_names: set[str] = set()
    total_keys = 0
    for _ in range(joint_count):
        joint_name = reader.cstring()
        joint_priority, rotation_count = reader.read("<ii")
        if joint_name in {"mRoot", "mScreen"} or joint_name not in by_name:
            raise AnimImportError(f"Joint {joint_name!r} is not an exact joint in the selected Viewer target")
        if joint_name in seen_names:
            raise AnimImportError(f"Duplicate animation joint {joint_name!r}")
        seen_names.add(joint_name)
        # Viewer joint tracks may use USE_MOTION_PRIORITY (-1) to inherit the
        # motion's base priority; all other accepted priorities are 0-4.
        if not -1 <= joint_priority <= 4 or not 0 <= rotation_count <= MAX_KEYS_PER_CURVE:
            raise AnimImportError(f"Joint {joint_name!r} has invalid priority or rotation-key count")
        rotation_samples = []
        previous_time = -1.0
        for _key in range(rotation_count):
            time_short, x_short, y_short, z_short = reader.read("<HHHH")
            time = _decode_u16(time_short, 0.0, duration)
            x, y, z = (_decode_u16(value, -1.0, 1.0) for value in (x_short, y_short, z_short))
            xyz2 = x*x + y*y + z*z
            if time < previous_time or time > duration + duration / 65535.0 or xyz2 > 1.0002:
                raise AnimImportError(f"Joint {joint_name!r} has an invalid rotation key")
            if time <= previous_time:
                raise AnimImportError(f"Joint {joint_name!r} has duplicate quantized key times")
            previous_time = time
            w = math.sqrt(max(0.0, 1.0 - xyz2))
            rotation_samples.append((time, (w, x, y, z)))
        position_count, = reader.read("<i")
        if not 0 <= position_count <= MAX_KEYS_PER_CURVE:
            raise AnimImportError(f"Joint {joint_name!r} has an invalid position-key count")
        if position_count and joint_name != "mPelvis":
            raise AnimImportError("Only mPelvis position tracks are supported for local .anim playback")
        position_samples = []
        previous_time = -1.0
        for _key in range(position_count):
            time_short, px, py, pz = reader.read("<HHHH")
            time = _decode_u16(time_short, 0.0, duration)
            position = tuple(_decode_u16(value, -5.0, 5.0) for value in (px, py, pz))
            if time <= previous_time or time > duration + duration / 65535.0:
                raise AnimImportError(f"Joint {joint_name!r} has invalid position key timing")
            previous_time = time
            position_samples.append((time, position))
        if rotation_count == 0 and position_count == 0:
            raise AnimImportError(f"Joint {joint_name!r} contains no supported key tracks")
        joint_priorities[joint_name] = joint_priority
        bone_id = by_name[joint_name].id
        for component in range(4):
            samples = [(1.0 + time * float(frame_rate), value[component]) for time, value in rotation_samples]
            if samples:
                curves.append(AnimationCurve(skeleton.id, bone_id, "rotation_quaternion", component,
                    [AnimationKeyframe(frame, value) for frame, value in samples]))
        for component in range(3):
            samples = [(1.0 + time * float(frame_rate), value[component]) for time, value in position_samples]
            if samples:
                curves.append(AnimationCurve(skeleton.id, bone_id, "translation", component,
                    [AnimationKeyframe(frame, value) for frame, value in samples]))
        total_keys += rotation_count + position_count
        if total_keys > 100_000:
            raise AnimImportError("Animation exceeds the bounded 100,000-key local playback limit")

    constraint_count, = reader.read("<i")
    if constraint_count < 0 or constraint_count > 64:
        raise AnimImportError("Animation constraint count is invalid")
    if constraint_count:
        raise AnimImportError("This local playback slice does not evaluate .anim IK constraints")
    if reader.offset != len(payload):
        raise AnimImportError("Animation file contains unexpected trailing bytes")
    if not curves:
        raise AnimImportError("Animation contains no supported joint curves")

    clip = AnimationClip(str(uuid.uuid4()), name.strip(), float(frame_rate), curves,
        source="secondlife_anim",
        source_metadata={
            "format": "Second Life .anim",
            "version": [version, subversion],
            "base_priority": priority,
            "loop": bool(loop_flag),
            "loop_in_seconds": loop_in,
            "loop_out_seconds": loop_out,
            "ease_in_seconds": ease_in,
            "ease_out_seconds": ease_out,
            "hand_pose": hand_pose,
            "duration_seconds": duration,
            "emote_name": emote_name,
            "joint_priorities": joint_priorities,
            "target_profile": VIEWER_ANIMATION_PROFILE_ID,
            "playback_note": "Local clip playback; .anim priority/ease/constraints are not simulated by the scene preview.",
        })
    try:
        clip.validate()
    except (ValueError, TypeError) as exc:
        raise AnimImportError(f"Animation cannot be represented as a local clip: {exc}") from exc
    return clip
