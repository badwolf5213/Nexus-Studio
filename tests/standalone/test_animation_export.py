# SPDX-License-Identifier: GPL-2.0-or-later
"""Focused validation for Second Life .anim serialization."""

from __future__ import annotations

import struct
import importlib.util
import tempfile
import unittest
import uuid
from pathlib import Path

from aurora_standalone.anim_export import AnimExportError, build_sl_anim, export_sl_anim
from aurora_standalone.animation import AnimationClip, AnimationCurve, AnimationKeyframe
from aurora_standalone.avatar_rig import create_classic_skeleton


def _read_cstring(payload: bytes, offset: int):
    end = payload.index(b"\0", offset)
    return payload[offset:end].decode("ascii"), end + 1


def _parse_anim(payload: bytes):
    """Independent test decoder for the documented little-endian field order."""
    offset = 0

    def take(fmt):
        nonlocal offset
        value = struct.unpack_from("<" + fmt, payload, offset)
        offset += struct.calcsize("<" + fmt)
        return value[0] if len(value) == 1 else value

    result = {
        "version": take("H"), "subversion": take("H"), "priority": take("i"),
        "duration": take("f"),
    }
    result["emote"], offset = _read_cstring(payload, offset)
    result["loop_in"] = take("f")
    result["loop_out"] = take("f")
    result["loop"] = take("i")
    result["ease_in"] = take("f")
    result["ease_out"] = take("f")
    result["hand_pose"] = take("I")
    result["joint_count"] = take("I")
    joints = []
    for _ in range(result["joint_count"]):
        name, offset = _read_cstring(payload, offset)
        priority = take("i")
        rotations = [tuple(take("HHHH")) for _ in range(take("i"))]
        positions = [tuple(take("HHHH")) for _ in range(take("i"))]
        joints.append({"name": name, "priority": priority, "rotations": rotations,
                       "positions": positions})
    result["constraint_count"] = take("i")
    if offset != len(payload):
        raise AssertionError(f"unparsed trailing data: {len(payload) - offset} bytes")
    result["joints"] = joints
    return result


class SecondLifeAnimationExportTests(unittest.TestCase):
    def setUp(self):
        self.skeleton = create_classic_skeleton("Animation Export Rig")
        self.bones = {bone.name: bone for bone in self.skeleton.bones}

    def clip(self):
        root = self.bones["mPelvis"]
        torso = self.bones["mTorso"]
        clip_id = str(uuid.uuid4())
        curves = [
            AnimationCurve(self.skeleton.id, root.id, "rotation_euler", 0,
                           [AnimationKeyframe(1, 0), AnimationKeyframe(3, 90)]),
            AnimationCurve(self.skeleton.id, root.id, "translation", 0,
                           [AnimationKeyframe(1, 0), AnimationKeyframe(3, 0.1)]),
            AnimationCurve(self.skeleton.id, torso.id, "rotation_quaternion", 1,
                           [AnimationKeyframe(1, 0), AnimationKeyframe(3, 0.5)]),
        ]
        return AnimationClip(clip_id, "Synthetic motion", 24.0, curves)

    def test_export_round_trips_header_joints_rotations_and_root_position(self):
        payload = build_sl_anim(self.clip(), self.skeleton, self.skeleton.id,
                                 priority=4, loop=True, ease_in=0.2, ease_out=0.3)
        parsed = _parse_anim(payload)
        self.assertEqual((1, 0, 4), (parsed["version"], parsed["subversion"], parsed["priority"]))
        self.assertAlmostEqual(2 / 24, parsed["duration"], places=6)
        self.assertEqual(1, parsed["loop"])
        self.assertAlmostEqual(0.2, parsed["ease_in"], places=6)
        self.assertEqual(0, parsed["hand_pose"])
        by_name = {joint["name"]: joint for joint in parsed["joints"]}
        self.assertEqual({"mPelvis", "mTorso"}, set(by_name))
        self.assertEqual([0, 32768, 65535], [key[0] for key in by_name["mPelvis"]["rotations"]])
        final_x = by_name["mPelvis"]["rotations"][-1][1] / 32767.5 - 1.0
        self.assertAlmostEqual(2 ** -0.5, final_x, delta=0.0001)
        final_position_x = by_name["mPelvis"]["positions"][-1][1] / 6553.5 - 5.0
        self.assertAlmostEqual(0.1, final_position_x, delta=0.0002)
        self.assertEqual(0, parsed["constraint_count"])

    def test_export_is_readable_by_viewer_derived_independent_parser(self):
        """Check bytes with Firestorm's LGPL viewer-derived Anim parser, not our decoder."""
        reference_path = Path(__file__).parent / "references" / "secondlife_anim_tool.py"
        source = reference_path.read_text(encoding="utf-8")
        # The reference script is a Python 2 viewer-era translation. This is a
        # compatibility-only adjustment for Python 3's bytes API; parsing
        # logic and binary layouts remain the reference implementation's.
        source = source.replace('split("\\000", 1)', 'split(b"\\000", 1)')
        spec = importlib.util.spec_from_loader("secondlife_anim_reference", loader=None)
        reference = importlib.util.module_from_spec(spec)
        exec(compile(source, str(reference_path), "exec"), reference.__dict__)

        with tempfile.TemporaryDirectory() as directory:
            path = export_sl_anim(
                Path(directory) / "motion.anim", self.clip(), self.skeleton, self.skeleton.id,
                priority=4, loop=True, ease_in=0.2, ease_out=0.3,
            )
            parsed = reference.Anim(str(path))
            payload = path.read_bytes()

        self.assertEqual((1, 0, 4), (parsed.version, parsed.sub_version, parsed.base_priority))
        self.assertAlmostEqual(2 / 24, parsed.duration, places=6)
        self.assertTrue(parsed.loop)
        self.assertAlmostEqual(0.2, parsed.ease_in_duration, places=6)
        self.assertAlmostEqual(0.3, parsed.ease_out_duration, places=6)
        by_name = {joint.joint_name.decode("ascii"): joint for joint in parsed.joints}
        self.assertEqual({"mPelvis", "mTorso"}, set(by_name))
        pelvis = by_name["mPelvis"]
        self.assertEqual(3, len(pelvis.rotation_curve.keys))
        self.assertEqual(3, len(pelvis.position_curve.keys))
        self.assertAlmostEqual(0.1, pelvis.position_curve.keys[-1].position[0], delta=0.0002)
        torso = by_name["mTorso"]
        self.assertGreater(torso.rotation_curve.keys[-1].rotation[0], 0.4)
        self.assertEqual([], parsed.constraints.constraints)

        with tempfile.TemporaryDirectory() as directory:
            malformed = Path(directory) / "truncated.anim"
            malformed.write_bytes(payload[:7])
            with self.assertRaises(reference.BadFormat):
                reference.Anim(str(malformed))

    def test_export_rejects_static_unsupported_and_out_of_range_channels(self):
        static = self.clip()
        for curve in static.curves:
            curve.keyframes[-1].value = curve.keyframes[0].value
        with self.assertRaisesRegex(AnimExportError, "no changing bone channel"):
            build_sl_anim(static, self.skeleton, self.skeleton.id)

        unsupported = self.clip()
        unsupported.curves[0].bone_id = str(uuid.uuid4())
        with self.assertRaisesRegex(AnimExportError, "missing from the selected skeleton"):
            build_sl_anim(unsupported, self.skeleton, self.skeleton.id)

        outside = self.clip()
        outside.curves[1].keyframes[-1].value = 6.0
        with self.assertRaisesRegex(AnimExportError, "-5 to \+5 meters"):
            build_sl_anim(outside, self.skeleton, self.skeleton.id)

    def test_non_root_translation_and_single_pose_are_rejected(self):
        clip = self.clip()
        clip.curves.append(AnimationCurve(
            self.skeleton.id, self.bones["mTorso"].id, "translation", 0,
            [AnimationKeyframe(1, 0), AnimationKeyframe(3, 0.1)],
        ))
        with self.assertRaisesRegex(AnimExportError, "only for mPelvis"):
            build_sl_anim(clip, self.skeleton, self.skeleton.id)

        one_pose = self.clip()
        for curve in one_pose.curves:
            curve.keyframes[:] = [curve.keyframes[0]]
        with self.assertRaisesRegex(AnimExportError, "one pose only"):
            build_sl_anim(one_pose, self.skeleton, self.skeleton.id)

    def test_oversized_sampled_clip_is_rejected_before_key_list_materialization(self):
        pelvis = self.bones["mPelvis"]
        torso = self.bones["mTorso"]
        frames = range(20_000)
        clip = AnimationClip(str(uuid.uuid4()), "Large synthetic clip", 1000.0, [
            AnimationCurve(self.skeleton.id, pelvis.id, "rotation_euler", 0,
                           [AnimationKeyframe(frame, frame / 20_000) for frame in frames]),
            AnimationCurve(self.skeleton.id, torso.id, "rotation_euler", 0,
                           [AnimationKeyframe(frame, frame / 10_000) for frame in frames]),
        ])
        with self.assertRaisesRegex(AnimExportError, "would exceed Second Life's 250,000-byte"):
            build_sl_anim(clip, self.skeleton, self.skeleton.id)

    def test_file_write_is_atomic_and_failed_export_preserves_destination(self):
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "walk.anim"
            result = export_sl_anim(destination, self.clip(), self.skeleton, self.skeleton.id)
            self.assertEqual(destination, result)
            self.assertEqual(2, _parse_anim(destination.read_bytes())["joint_count"])
            destination.write_bytes(b"keep me")
            bad = self.clip()
            bad.curves[1].keyframes[-1].value = 9.0
            with self.assertRaises(AnimExportError):
                export_sl_anim(destination, bad, self.skeleton, self.skeleton.id)
            self.assertEqual(b"keep me", destination.read_bytes())


if __name__ == "__main__":
    unittest.main()
