# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded BVH export for Aurora animation clips and skeletons."""

from __future__ import annotations

from dataclasses import dataclass
import math
import os
from pathlib import Path
import tempfile

from .animation import AnimationClip, AnimationError
from .collada_export import _BENTO_NAMES
from .rigging import Skeleton
from .task_control import check_cancelled


MAX_BVH_FRAMES = 100_000
MAX_BVH_BYTES = 128 * 1024 * 1024
METERS_TO_INCHES = 39.37007874015748


class BvhExportError(ValueError):
    """Animation or skeleton data cannot safely be represented in BVH."""


@dataclass(frozen=True)
class BvhExportReport:
    payload: str
    frame_count: int
    duration_seconds: float
    frame_time_seconds: float
    effective_frame_rate: float
    joint_count: int
    animated_joint_count: int
    target: str
    warnings: tuple[str, ...] = ()


def _mul(a, b):
    return tuple(tuple(sum(a[row][k] * b[k][column] for k in range(4))
                       for column in range(4)) for row in range(4))


def _inverse_affine(m):
    a = [list(m[row][:3]) + [1.0 if row == column else 0.0 for column in range(3)]
         for row in range(3)]
    for column in range(3):
        pivot = max(range(column, 3), key=lambda row: abs(a[row][column]))
        if abs(a[pivot][column]) <= 1e-12:
            raise BvhExportError("Skeleton has a singular rest transform")
        a[column], a[pivot] = a[pivot], a[column]
        divisor = a[column][column]
        a[column] = [value / divisor for value in a[column]]
        for row in range(3):
            if row != column:
                factor = a[row][column]
                a[row] = [a[row][index] - factor * a[column][index] for index in range(6)]
    linear = [row[3:] for row in a]
    offset = tuple(-sum(linear[row][column] * m[column][3] for column in range(3))
                   for row in range(3))
    return tuple(tuple(linear[row][column] for column in range(3)) + (offset[row],)
                 for row in range(3)) + ((0.0, 0.0, 0.0, 1.0),)


def _transform_point(m, point):
    return tuple(sum(m[row][column] * (*point, 1.0)[column] for column in range(4))
                 for row in range(3))


def _rest_matrices(skeleton):
    # Imported full matrices are global rest transforms. For hand-authored
    # skeletons without matrices, heads provide the documented Z-up fallback.
    result = {}
    for bone in skeleton.bones:
        if bone.rest_matrix is not None:
            result[bone.id] = bone.rest_matrix
        else:
            x, y, z = bone.head
            result[bone.id] = ((1, 0, 0, x), (0, 1, 0, y), (0, 0, 1, z), (0, 0, 0, 1))
    return result


def _euler_xyz_from_quaternion(w, x, y, z):
    norm = math.sqrt(w*w + x*x + y*y + z*z)
    if norm <= 1e-12:
        raise BvhExportError("Animation contains a zero quaternion")
    w, x, y, z = (value / norm for value in (w, x, y, z))
    roll = math.atan2(2 * (w*x + y*z), 1 - 2 * (x*x + y*y))
    sin_pitch = 2 * (w*y - z*x)
    pitch = math.copysign(math.pi / 2, sin_pitch) if abs(sin_pitch) >= 1 else math.asin(sin_pitch)
    yaw = math.atan2(2 * (w*z + x*y), 1 - 2 * (y*y + z*z))
    return tuple(math.degrees(value) for value in (roll, pitch, yaw))


def _quaternion_from_euler_xyz(values):
    x, y, z = (math.radians(value) * 0.5 for value in values)
    qx = (math.cos(x), math.sin(x), 0.0, 0.0)
    qy = (math.cos(y), 0.0, math.sin(y), 0.0)
    qz = (math.cos(z), 0.0, 0.0, math.sin(z))

    def multiply(a, b):
        aw, ax, ay, az = a
        bw, bx, by, bz = b
        return (aw*bw - ax*bx - ay*by - az*bz,
                aw*bx + ax*bw + ay*bz - az*by,
                aw*by - ax*bz + ay*bw + az*bx,
                aw*bz + ax*by - ay*bx + az*bw)
    return multiply(qz, multiply(qy, qx))


def _viewer_rotation_to_bvh_xyz(quaternion):
    """Convert an avatar-basis rotation with the pinned loader frame matrix."""
    # llbvhloader.cpp makeTranslation() sets rows (0,1,0),(0,0,1),(1,0,0).
    # Conjugating by that cyclic basis maps quaternion axes (x,y,z) to (y,z,x).
    w, x, y, z = quaternion
    return _euler_xyz_from_quaternion(w, y, z, x)


def _safe_name(name):
    if (not isinstance(name, str) or not name or len(name) > 128
            or any(char.isspace() or char in "{}\\" for char in name)):
        raise BvhExportError(f"Bone name {name!r} cannot be represented as a BVH token")
    return name


def build_bvh(clip: AnimationClip, skeleton: Skeleton, skeleton_id: str, *,
              sample_rate: float | None = None, target: str = "generic",
              units: str | None = None, cancel_event=None) -> BvhExportReport:
    """Bake one selected animation as ASCII BVH.

    ``generic`` retains all skeleton bones, supports translation channels on
    any joint, keeps Nexus Z-up axes, and uses meters. ``sl_upload`` retains
    the source skeleton names/offsets in Z-up and writes the inches expected
    by the Second Life viewer's BVH loader. The viewer's translation table and
    actual upload behavior still require viewer acceptance.
    """
    try:
        clip.validate()
        skeleton.validate()
    except (AnimationError, ValueError, TypeError) as exc:
        raise BvhExportError(f"Invalid clip or skeleton: {exc}") from exc
    if skeleton_id != skeleton.id:
        raise BvhExportError("The selected skeleton does not own this export")
    if target not in {"generic", "sl_upload", "sl_viewer"}:
        raise BvhExportError("BVH target must be generic, sl_upload, or sl_viewer")
    viewer_aliases = None
    if target == "sl_viewer":
        from .skeleton_compatibility import (
            VIEWER_ANIMATION_PROFILE_ID, create_viewer_animation_skeleton, viewer_bvh_animation_aliases,
        )
        if skeleton.profile_id != VIEWER_ANIMATION_PROFILE_ID:
            raise BvhExportError("Viewer BVH export requires the separately selected canonical Viewer animation skeleton")
        canonical = create_viewer_animation_skeleton(skeleton.name)
        actual_by_name = {bone.name: bone for bone in skeleton.bones}
        canonical_by_name = {bone.name: bone for bone in canonical.bones}
        canonical_id_to_name = {bone.id: bone.name for bone in canonical.bones}
        if set(actual_by_name) != set(canonical_by_name) or len(skeleton.bones) != 133:
            raise BvhExportError("Viewer BVH target must contain exactly the 133 pinned animation joints")
        id_to_name = {bone.id: bone.name for bone in skeleton.bones}
        for name, expected in canonical_by_name.items():
            actual = actual_by_name[name]
            actual_parent = id_to_name.get(actual.parent_id) if actual.parent_id else None
            expected_parent = canonical_id_to_name.get(expected.parent_id) if expected.parent_id else None
            if (actual_parent != expected_parent or not actual.use_deform or actual.is_control
                    or actual.rest_transform_source != "viewer_reference" or actual.rest_matrix is None
                    or any(abs(a - b) > 1e-9 for a, b in zip(actual.head, expected.head))
                    or any(abs(a - b) > 1e-9 for a, b in zip(actual.tail, expected.tail))
                    or any(abs(actual.rest_matrix[row][column] - expected.rest_matrix[row][column]) > 1e-9
                           for row in range(4) for column in range(4))):
                raise BvhExportError(f"Viewer BVH target joint {name!r} no longer matches the pinned reference")
        viewer_aliases = viewer_bvh_animation_aliases()
    scale = 1.0 if units in (None, "meters") and target == "generic" else METERS_TO_INCHES
    if units not in (None, "meters", "inches"):
        raise BvhExportError("BVH units must be meters or inches")
    if units == "meters":
        scale = 1.0
    elif units == "inches":
        scale = METERS_TO_INCHES
    if target in {"sl_upload", "sl_viewer"} and units is None:
        scale = METERS_TO_INCHES
    if target in {"sl_upload", "sl_viewer"} and scale != METERS_TO_INCHES:
        raise BvhExportError("Second Life/OpenSim BVH upload files must use inch coordinates")

    by_id = {bone.id: bone for bone in skeleton.bones}
    roots = [bone for bone in skeleton.bones if bone.parent_id is None]
    if len(roots) != 1:
        raise BvhExportError("BVH requires one root joint; this skeleton has multiple root bones")
    root = roots[0]
    if target == "sl_viewer" and (root.name != "mPelvis" or viewer_aliases.get(root.name) != "hip"):
        raise BvhExportError("Viewer BVH requires the single mPelvis root to use the verified hip alias")
    names = [_safe_name(bone.name) for bone in skeleton.bones]
    if len(names) != len(set(name.casefold() for name in names)):
        raise BvhExportError("BVH joint names must be unique without case sensitivity")

    curves: dict[str, dict[str, dict[int, object]]] = {}
    key_times = []
    ignored_other_skeleton = 0
    for curve in clip.curves:
        check_cancelled(cancel_event)
        if curve.skeleton_id != skeleton_id:
            if target == "sl_viewer":
                raise BvhExportError("Viewer BVH target cannot silently omit curves from another skeleton")
            ignored_other_skeleton += 1
            continue
        if curve.bone_id not in by_id:
            raise BvhExportError("Animation curve references a missing bone")
        bone = by_id[curve.bone_id]
        if target in {"sl_upload", "sl_viewer"} and (bone.is_control or not bone.use_deform):
            raise BvhExportError(
                f"Second Life BVH cannot safely export animation on control/non-deforming bone {bone.name!r}"
            )
        if target == "sl_upload" and bone.name not in _BENTO_NAMES:
            raise BvhExportError(
                f"Animated joint {bone.name!r} is outside the supported Second Life/Bento animation joint set"
            )
        if target in {"sl_upload", "sl_viewer"} and curve.path == "translation" and curve.bone_id != root.id:
            raise BvhExportError(
                f"Second Life BVH upload supports animated translation on the root only; "
                f"{by_id[curve.bone_id].name!r} translation cannot be represented safely"
            )
        curves.setdefault(curve.bone_id, {}).setdefault(curve.path, {})[curve.component] = curve
        key_times.extend(key.frame for key in curve.keyframes)
    if not curves or not key_times:
        raise BvhExportError("The selected clip has no keys for this skeleton")
    start, end = min(key_times), max(key_times)
    if end <= start:
        raise BvhExportError("The selected clip contains one pose only")
    duration = (end - start) / clip.frame_rate
    if not math.isfinite(duration) or duration <= 0:
        raise BvhExportError("Animation duration is invalid")
    rate = clip.frame_rate if sample_rate is None else sample_rate
    if isinstance(rate, bool) or not isinstance(rate, (int, float)) or not math.isfinite(rate) or not 1 <= rate <= 240:
        raise BvhExportError("BVH sample rate must be from 1 through 240 frames per second")
    intervals = max(1, math.ceil(duration * float(rate) - 1e-10))
    # The Second Life viewer treats frame 0 as a reference pose and the final
    # frame as the interpolation target. Those two frames do not contribute
    # to uploaded animation duration (llbvhloader.cpp).
    reference_frame_count = 1 if target in {"sl_upload", "sl_viewer"} else 0
    if intervals + 1 + reference_frame_count > MAX_BVH_FRAMES:
        raise BvhExportError(f"BVH export exceeds the {MAX_BVH_FRAMES:,}-frame safety limit")
    frame_count = intervals + 1 + reference_frame_count
    frame_time = duration / intervals
    effective_rate = 1.0 / frame_time
    if target in {"sl_upload", "sl_viewer"}:
        motion_samples = [start + index * frame_time * clip.frame_rate
                          for index in range(intervals)]
        sample_frames = [start, *motion_samples, end]
    else:
        sample_frames = [start + min(duration, index * frame_time) * clip.frame_rate
                         for index in range(frame_count)]

    # Build ordered children and reject cycles/missing parents before output.
    children: dict[str | None, list] = {None: []}
    for bone in skeleton.bones:
        children.setdefault(bone.id, [])
        children.setdefault(bone.parent_id, []).append(bone)
    if children[None] != [root]:
        raise BvhExportError("Skeleton root cannot be represented deterministically")
    rest = _rest_matrices(skeleton)
    all_names = {bone.id: _safe_name(viewer_aliases[bone.name] if viewer_aliases else bone.name)
                 for bone in skeleton.bones}

    def offset_for(bone, parent):
        point = rest[bone.id]
        head = _transform_point(point, (0.0, 0.0, 0.0)) if bone.rest_matrix is not None else bone.head
        if parent is None:
            local = head
        else:
            parent_matrix = rest[parent.id]
            parent_head = (_transform_point(parent_matrix, (0.0, 0.0, 0.0))
                           if parent.rest_matrix is not None else parent.head)
            parent_inverse = _inverse_affine(parent_matrix)
            local = _transform_point(parent_inverse, head)
            # Matrices supplied by Blender may carry orientation but the
            # fallback head coordinates are already in world space.
            if bone.rest_matrix is None and parent.rest_matrix is None:
                local = tuple(a - b for a, b in zip(head, parent_head))
        if target == "sl_viewer":
            local = (local[1], local[2], local[0])
        return tuple(value * scale for value in local)

    hierarchy = []
    channel_order = {}
    ordered_bones = []

    def write_bone(bone, parent, depth):
        check_cancelled(cancel_event)
        indent = "  " * depth
        label = "ROOT" if parent is None else "JOINT"
        hierarchy.append(f"{indent}{label} {all_names[bone.id]}")
        hierarchy.append(f"{indent}{{")
        ordered_bones.append(bone)
        ox, oy, oz = offset_for(bone, parent)
        hierarchy.append(f"{indent}  OFFSET {ox:.9g} {oy:.9g} {oz:.9g}")
        channels = []
        if bone.id == root.id or (target == "generic" and bone.id in curves and "translation" in curves[bone.id]):
            channels.extend(("Xposition", "Yposition", "Zposition"))
        # The Second Life viewer reverses BVH's XYZ channel label to its
        # internal ZYX composition order (llbvhloader.cpp:bvhStringToOrder).
        channels.extend(("Xrotation", "Yrotation", "Zrotation"))
        channel_order[bone.id] = tuple(channels)
        hierarchy.append(f"{indent}  CHANNELS {len(channels)} {' '.join(channels)}")
        for child in children[bone.id]:
            write_bone(child, bone, depth + 1)
        if not children[bone.id]:
            tail_world = tuple(bone.tail[index] - bone.head[index] for index in range(3))
            inverse = _inverse_affine(rest[bone.id])
            tail = tuple(sum(inverse[row][column] * tail_world[column] for column in range(3)) * scale
                         for row in range(3))
            hierarchy.extend((f"{indent}  End Site", f"{indent}  {{",
                              f"{indent}    OFFSET {tail[0]:.9g} {tail[1]:.9g} {tail[2]:.9g}",
                              f"{indent}  }}"))
        hierarchy.append(f"{indent}}}")

    write_bone(root, None, 0)
    def sample_components(track, frame, path):
        size = 4 if path == "rotation_quaternion" else 3
        defaults = (1.0, 0.0, 0.0, 0.0) if path == "rotation_quaternion" else (0.0,) * size
        values = tuple(track[index].sample(frame) if index in track else defaults[index]
                       for index in range(size))
        return values

    motion = []
    for sample_index, frame in enumerate(sample_frames):
        check_cancelled(cancel_event)
        values = []
        for bone in ordered_bones:
            if bone.id not in channel_order:
                continue
            track = curves.get(bone.id, {})
            translation_curves = track.get("translation", {})
            translation_values = tuple(translation_curves[index].sample(frame)
                                       if index in translation_curves else 0.0 for index in range(3))
            if target == "sl_viewer":
                translation_values = (translation_values[1], translation_values[2], translation_values[0])
            rotation_curves = track.get("rotation_quaternion") or track.get("rotation_euler", {})
            for channel in channel_order[bone.id]:
                axis = "XYZ".index(channel[0])
                if channel.endswith("position"):
                    # The root OFFSET carries its rest location; position
                    # channels store motion relative to the reference frame.
                    values.append(translation_values[axis] * scale)
                else:
                    if "rotation_quaternion" in track:
                        w, x, y, z = sample_components(track["rotation_quaternion"], frame, "rotation_quaternion")
                        xyz = (_viewer_rotation_to_bvh_xyz((w, x, y, z)) if target == "sl_viewer"
                               else _euler_xyz_from_quaternion(w, x, y, z))
                    else:
                        xyz = sample_components(rotation_curves, frame, "rotation_euler")
                        if target == "sl_viewer":
                            xyz = _viewer_rotation_to_bvh_xyz(_quaternion_from_euler_xyz(xyz))
                    values.append(xyz[axis])
        motion.append(" ".join(f"{value:.9g}" for value in values))
        if len("\n".join(motion)) > MAX_BVH_BYTES:
            raise BvhExportError(f"BVH output exceeds the {MAX_BVH_BYTES:,}-byte safety limit")

    payload = "HIERARCHY\n" + "\n".join(hierarchy) + "\nMOTION\n"
    payload += f"Frames: {frame_count}\nFrame Time: {frame_time:.12g}\n" + "\n".join(motion) + "\n"
    if len(payload.encode("ascii", "strict")) > MAX_BVH_BYTES:
        raise BvhExportError(f"BVH output exceeds the {MAX_BVH_BYTES:,}-byte safety limit")
    warnings = []
    if ignored_other_skeleton:
        warnings.append(f"Ignored {ignored_other_skeleton} animation curves belonging to other skeletons.")
    if target in {"sl_upload", "sl_viewer"}:
        warnings.append("BVH uses Z-up, inch offsets, and root translation; verify axis/joint aliases in the target viewer.")
    if target == "sl_viewer":
        warnings.append("Hierarchy and aliases follow the pinned Viewer reference; actual upload preview/playback has not been tested.")
    warnings.append("BVH cannot represent loop/ease metadata, constraints, scale, or per-joint priorities.")
    return BvhExportReport(payload, frame_count, duration, frame_time, effective_rate,
                           len(skeleton.bones), len(curves), target, tuple(warnings))


def export_bvh(path, clip, skeleton, skeleton_id, **options) -> tuple[Path, BvhExportReport]:
    report = build_bvh(clip, skeleton, skeleton_id, **options)
    target = Path(path).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="ascii", newline="\n", prefix=f".{target.name}.",
                                         suffix=".tmp", dir=target.parent, delete=False) as stream:
            temporary = stream.name
            stream.write(report.payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
        temporary = None
    except OSError as exc:
        raise BvhExportError(f"Could not write BVH without disturbing the existing destination: {exc}") from exc
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except OSError:
                pass
    return target, report
