# SPDX-License-Identifier: GPL-2.0-or-later
"""Second Life internal animation (.anim) export for supported bone clips."""

from __future__ import annotations

import math
import os
from pathlib import Path
import struct
import tempfile

from .animation import AnimationClip, AnimationError
from .collada_export import _BENTO_NAMES
from .rigging import Skeleton


MAX_ANIM_SECONDS = 60.0
MAX_ANIM_BYTES = 250_000
MAX_BAKED_SAMPLES = 20_000
MAX_ANIM_JOINTS = 216


class AnimExportError(ValueError):
    """The clip cannot be represented safely in the documented SL .anim file."""


def _u16(value: int) -> bytes:
    return struct.pack("<H", value)


def _i32(value: int) -> bytes:
    return struct.pack("<i", value)


def _u32(value: int) -> bytes:
    return struct.pack("<I", value)


def _f32(value: float) -> bytes:
    if not math.isfinite(value):
        raise AnimExportError("Animation contains a non-finite numeric value")
    return struct.pack("<f", value)


def _cstring(value: str) -> bytes:
    payload = value.encode("ascii", "strict")
    if b"\0" in payload:
        raise AnimExportError("Animation joint names cannot contain a NUL byte")
    return payload + b"\0"


def _quantize_unit(value: float) -> int:
    if not math.isfinite(value) or value < -1.000001 or value > 1.000001:
        raise AnimExportError("A quaternion component is outside the normalized [-1, 1] range")
    return min(65535, max(0, int(round((min(1.0, max(-1.0, value)) + 1.0) * 32767.5))))


def _quantize_position(value: float) -> int:
    if not math.isfinite(value) or value < -5.000001 or value > 5.000001:
        raise AnimExportError("Second Life .anim pelvis translations must remain within -5 to +5 meters")
    return min(65535, max(0, int(round((min(5.0, max(-5.0, value)) + 5.0) * 6553.5))))


def _euler_xyz_quaternion(rotation_degrees):
    x, y, z = (math.radians(value) * 0.5 for value in rotation_degrees)
    cx, sx, cy, sy, cz, sz = math.cos(x), math.sin(x), math.cos(y), math.sin(y), math.cos(z), math.sin(z)
    # The scene evaluator composes local Euler rotations as Rz * Ry * Rx.
    return (
        cz * cy * cx + sz * sy * sx,
        cz * cy * sx - sz * sy * cx,
        cz * sy * cx + sz * cy * sx,
        sz * cy * cx - cz * sy * sx,
    )


def _sample(components, frame: float, size: int, defaults):
    return tuple(components[index].sample(frame) if index in components else defaults[index]
                 for index in range(size))


def _baked_frames(start: float, end: float, explicit_frames) -> list[float]:
    frames = {start, end}
    for frame in explicit_frames:
        frames.add(frame)
        if len(frames) > MAX_BAKED_SAMPLES:
            raise AnimExportError(
                f"The animation has more than {MAX_BAKED_SAMPLES:,} distinct source key times; "
                "reduce or split the clip before .anim export."
            )
    first = math.floor(start) + 1
    last = math.ceil(end) - 1
    if last >= first:
        count = last - first + 1
        if count + 2 > MAX_BAKED_SAMPLES:
            raise AnimExportError(
                f"The animation needs {count + 2:,} baked sample times; this safe export path is limited to "
                f"{MAX_BAKED_SAMPLES:,}. Reduce its duration or sample rate."
            )
        frames.update(float(value) for value in range(first, last + 1))
    if len(frames) > MAX_BAKED_SAMPLES:
        raise AnimExportError(
            f"The animation needs {len(frames):,} distinct baked sample times; this safe export path is limited to "
            f"{MAX_BAKED_SAMPLES:,}. Reduce its duration or sample rate."
        )
    return sorted(frames)


def build_sl_anim(
    clip: AnimationClip,
    skeleton: Skeleton,
    skeleton_id: str,
    *,
    priority: int = 2,
    loop: bool = False,
    ease_in: float = 0.0,
    ease_out: float = 0.0,
) -> bytes:
    """Build a bounded .anim payload from native pose-bone curves.

    This writes Second Life's documented little-endian format. It does not
    upload the file or claim a viewer/grid has accepted it.
    """
    try:
        clip.validate()
        skeleton.validate()
    except (AnimationError, ValueError, TypeError) as exc:
        raise AnimExportError(f"Invalid animation or skeleton: {exc}") from exc
    if not isinstance(skeleton_id, str) or not skeleton_id:
        raise AnimExportError("Choose the skeleton that owns this animation")
    if type(priority) is not int or not 0 <= priority <= 4:
        raise AnimExportError("Second Life animation priority must be from 0 through 4")
    if type(loop) is not bool:
        raise AnimExportError("Animation loop setting must be a boolean")
    for label, value in (("Ease-in", ease_in), ("Ease-out", ease_out)):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise AnimExportError(f"{label} duration must be a finite non-negative number")

    by_id = {bone.id: bone for bone in skeleton.bones}
    tracks: dict[str, dict[str, dict[int, object]]] = {}
    all_frames = []
    for curve in clip.curves:
        if curve.skeleton_id != skeleton_id:
            continue
        bone = by_id.get(curve.bone_id)
        if bone is None:
            raise AnimExportError("Animation curve references a bone missing from the selected skeleton")
        if bone.name not in _BENTO_NAMES:
            raise AnimExportError(
                f"Joint {bone.name!r} is not in the supported Second Life Classic/Bento animation joint set"
            )
        if curve.path == "translation" and bone.name != "mPelvis":
            raise AnimExportError(
                f"Second Life .anim position channels are supported only for mPelvis; {bone.name!r} translation cannot be represented safely"
            )
        tracks.setdefault(bone.id, {}).setdefault(curve.path, {})[curve.component] = curve
        all_frames.extend(key.frame for key in curve.keyframes)
    if not tracks:
        raise AnimExportError("The selected clip has no curves for this skeleton")
    if not all_frames:
        raise AnimExportError("The selected clip has no animation keys")
    start, end = min(all_frames), max(all_frames)
    if end <= start:
        raise AnimExportError("The selected clip contains one pose only; export needs at least two distinct key times")
    duration = (end - start) / clip.frame_rate
    if duration <= 0.0 or duration > MAX_ANIM_SECONDS:
        raise AnimExportError(f"Second Life animations must be longer than zero and no more than {MAX_ANIM_SECONDS:g} seconds")
    sample_frames = _baked_frames(start, end, all_frames)
    # Reject oversized output before building per-joint Python key lists. A
    # source clip can have many curves even when its sample-time count is
    # bounded, and those temporary tuples can be far larger than the file.
    estimated_size = 64
    for bone_tracks in tracks.values():
        estimated_size += 64
        if bone_tracks.get("rotation_quaternion") or bone_tracks.get("rotation_euler"):
            estimated_size += 4 + len(sample_frames) * 8
        if bone_tracks.get("translation"):
            estimated_size += 4 + len(sample_frames) * 8
        if estimated_size > MAX_ANIM_BYTES:
            raise AnimExportError(
                f"The sampled animation would exceed Second Life's {MAX_ANIM_BYTES:,}-byte .anim limit; "
                "reduce or split the animation before export."
            )
    encoded_times = [int(round((frame - start) / (end - start) * 65535.0)) for frame in sample_frames]
    if len(set(encoded_times)) != len(encoded_times):
        raise AnimExportError("Animation key times are too close to fit the .anim 16-bit time representation")

    # Refuse static clips even when redundant key records happen to span time.
    has_motion = False
    for bone_tracks in tracks.values():
        for path, components in bone_tracks.items():
            defaults = (1.0, 0.0, 0.0, 0.0) if path == "rotation_quaternion" else (0.0,) * (4 if path == "rotation_quaternion" else 3)
            width = 4 if path == "rotation_quaternion" else 3
            first = _sample(components, sample_frames[0], width, defaults)
            if any(any(abs(value - baseline) > 1e-7 for value, baseline in zip(
                    _sample(components, frame, width, defaults), first)) for frame in sample_frames[1:]):
                has_motion = True
    if not has_motion:
        raise AnimExportError("The selected clip has multiple keys but no changing bone channel")

    joint_tracks = []
    for bone in skeleton.bones:
        bone_tracks = tracks.get(bone.id)
        if not bone_tracks:
            continue
        rotations = bone_tracks.get("rotation_quaternion") or bone_tracks.get("rotation_euler")
        positions = bone_tracks.get("translation", {})
        rotation_keys = []
        position_keys = []
        if rotations is not None:
            quaternion = bone_tracks.get("rotation_quaternion") is not None
            for frame, encoded_time in zip(sample_frames, encoded_times):
                if quaternion:
                    w, x, y, z = _sample(rotations, frame, 4, (1.0, 0.0, 0.0, 0.0))
                    norm = math.sqrt(w*w + x*x + y*y + z*z)
                    if norm <= 1e-12:
                        raise AnimExportError(f"{bone.name}: quaternion animation contains a zero rotation")
                    w, x, y, z = (value / norm for value in (w, x, y, z))
                else:
                    x, y, z = _sample(rotations, frame, 3, (0.0, 0.0, 0.0))
                    w, x, y, z = _euler_xyz_quaternion((x, y, z))
                if w < 0.0:
                    x, y, z = -x, -y, -z
                rotation_keys.append((encoded_time, _quantize_unit(x), _quantize_unit(y), _quantize_unit(z)))
        if positions:
            for frame, encoded_time in zip(sample_frames, encoded_times):
                xyz = _sample(positions, frame, 3, (0.0, 0.0, 0.0))
                position_keys.append((encoded_time, *(_quantize_position(value) for value in xyz)))
        joint_tracks.append((bone.name, rotation_keys, position_keys))
    if not joint_tracks or len(joint_tracks) > MAX_ANIM_JOINTS:
        raise AnimExportError(f"The .anim file must contain 1-{MAX_ANIM_JOINTS} animated joints")

    payload = bytearray()
    payload += _u16(1) + _u16(0) + _i32(priority) + _f32(duration) + b"\0"
    payload += _f32(0.0) + _f32(duration) + _i32(1 if loop else 0)
    payload += _f32(float(ease_in)) + _f32(float(ease_out)) + _u32(0) + _u32(len(joint_tracks))
    for name, rotation_keys, position_keys in joint_tracks:
        payload += _cstring(name) + _i32(priority) + _i32(len(rotation_keys))
        for key in rotation_keys:
            payload += _u16(key[0]) + _u16(key[1]) + _u16(key[2]) + _u16(key[3])
        payload += _i32(len(position_keys))
        for key in position_keys:
            payload += _u16(key[0]) + _u16(key[1]) + _u16(key[2]) + _u16(key[3])
        if len(payload) > MAX_ANIM_BYTES:
            raise AnimExportError(
                f"Encoded animation exceeds Second Life's {MAX_ANIM_BYTES:,}-byte .anim upload limit; "
                "reduce keys or split the animation."
            )
    # The format has one constraint count after the complete joint array (not
    # one count per joint). We do not currently model constraints, so emit the
    # valid empty list and never fabricate constraint records.
    payload += _i32(0)
    if len(payload) > MAX_ANIM_BYTES:
        raise AnimExportError(f"Encoded animation exceeds Second Life's {MAX_ANIM_BYTES:,}-byte .anim upload limit")
    return bytes(payload)


def export_sl_anim(path, clip, skeleton, skeleton_id, **options) -> Path:
    """Write a complete .anim file atomically without changing the scene."""
    payload = build_sl_anim(clip, skeleton, skeleton_id, **options)
    target = Path(path).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile("wb", prefix=f".{target.name}.", suffix=".tmp",
                                         dir=target.parent, delete=False) as stream:
            temporary = stream.name
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
        temporary = None
    except OSError as exc:
        raise AnimExportError(f"Could not write the animation without disturbing the existing destination: {exc}") from exc
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except OSError:
                pass
    return target
