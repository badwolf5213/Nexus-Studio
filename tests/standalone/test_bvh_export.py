# SPDX-License-Identifier: GPL-2.0-or-later
"""BVH export tests; interoperability parsing uses the independent MIT pybvh project."""
from __future__ import annotations

import importlib.util
import math
import tempfile
from threading import Event
import unittest
import uuid
from pathlib import Path

from aurora_standalone.animation import AnimationClip, AnimationCurve, AnimationKeyframe
from aurora_standalone.bvh_export import BvhExportError, build_bvh, export_bvh
from aurora_standalone.rigging import Bone, Skeleton
from aurora_standalone.scene import Scene
from aurora_standalone.scene_project import load_scene_project, save_scene_project
from aurora_standalone.task_control import TaskCancelled
from aurora_standalone.universal_import import import_asset
from aurora_standalone.skeleton_compatibility import (
    VIEWER_ANIMATION_PROFILE_ID, create_viewer_animation_skeleton, create_viewer_arm_raise_clip,
    create_viewer_walk_in_place_clip, viewer_bvh_animation_aliases, viewer_skeleton_reference,
)


@unittest.skipUnless(importlib.util.find_spec("pybvh"), "optional independent BVH parser is not installed")
class BvhExportTests(unittest.TestCase):
    def setUp(self):
        self.root = Bone(str(uuid.uuid4()), "mPelvis", None, (0, 0, 1), (0, 0, 1.5))
        self.child = Bone(str(uuid.uuid4()), "mTorso", self.root.id, (0, 0, 1.5), (0, 0, 2))
        self.skeleton = Skeleton(str(uuid.uuid4()), "BVH test rig", bones=[self.root, self.child])
        self.clip = AnimationClip(str(uuid.uuid4()), "Walk", 24.0, [
            AnimationCurve(self.skeleton.id, self.root.id, "translation", 0, [
                AnimationKeyframe(1, 0), AnimationKeyframe(25, 0.25),
            ]),
            AnimationCurve(self.skeleton.id, self.child.id, "rotation_euler", 2, [
                AnimationKeyframe(1, 0), AnimationKeyframe(25, 90),
            ]),
        ], source="test")

    def test_independent_parser_reads_hierarchy_channels_and_sampled_motion(self):
        from pybvh import read_bvh_file

        report = build_bvh(self.clip, self.skeleton, self.skeleton.id, sample_rate=30)
        self.assertEqual(31, report.frame_count)
        self.assertAlmostEqual(1.0, report.duration_seconds)
        self.assertAlmostEqual(30.0, report.effective_frame_rate)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "walk.bvh"
            path.write_text(report.payload, encoding="ascii")
            parsed = read_bvh_file(path, world_up="+z")
        self.assertEqual(["mPelvis", "mTorso"], parsed.joint_names)
        self.assertEqual(31, parsed.frame_count)
        self.assertAlmostEqual(1 / 30, parsed.frame_time, places=9)
        self.assertAlmostEqual(0.25, float(parsed.root_pos[-1, 0]), delta=1e-6)
        torso_index = parsed.joint_names.index("mTorso")
        self.assertAlmostEqual(math.pi / 2, float(parsed.joint_angles[-1, torso_index, 2]), delta=1e-5)
        positions = parsed.node_positions()
        self.assertEqual(31, positions.shape[0])
        self.assertGreater(float(positions[-1, 1, 0]), float(positions[0, 1, 0]))

    def test_second_life_bvh_uses_inch_offsets_and_rejects_nonroot_translation(self):
        report = build_bvh(self.clip, self.skeleton, self.skeleton.id, sample_rate=24, target="sl_upload")
        self.assertIn("OFFSET 0 0 39.3700787", report.payload)
        self.assertTrue(any("inch offsets" in warning for warning in report.warnings))
        self.assertEqual(26, report.frame_count)  # 24 playback intervals plus viewer reference/terminal frames.
        from pybvh import read_bvh_file
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sl-upload.bvh"
            path.write_text(report.payload, encoding="ascii")
            parsed = read_bvh_file(path, world_up="+z")
        self.assertAlmostEqual(1.0, (parsed.frame_count - 2) * parsed.frame_time, places=8)
        self.assertAlmostEqual(float(parsed.root_pos[0, 0]), float(parsed.root_pos[1, 0]), places=8)
        self.assertAlmostEqual(0.25 * 39.37007874015748, float(parsed.root_pos[-1, 0]), delta=1e-5)
        invalid = AnimationClip(str(uuid.uuid4()), "Unsupported", 24.0, [
            AnimationCurve(self.skeleton.id, self.child.id, "translation", 0,
                           [AnimationKeyframe(1, 0), AnimationKeyframe(25, 0.1)])
        ])
        with self.assertRaisesRegex(BvhExportError, "root only"):
            build_bvh(invalid, self.skeleton, self.skeleton.id, target="sl_upload")
        collision_root = Bone(str(uuid.uuid4()), "CHEST", None, (0, 0, 1), (0, 0, 1.5))
        collision_rig = Skeleton(str(uuid.uuid4()), "Fitted collision test", bones=[collision_root])
        collision_clip = AnimationClip(str(uuid.uuid4()), "Invalid collision animation", 24.0, [
            AnimationCurve(collision_rig.id, collision_root.id, "rotation_euler", 2,
                           [AnimationKeyframe(1, 0), AnimationKeyframe(25, 15)])
        ])
        with self.assertRaisesRegex(BvhExportError, "outside the supported Second Life/Bento animation"):
            build_bvh(collision_clip, collision_rig, collision_rig.id, target="sl_upload")

    def test_pinned_viewer_target_has_single_hip_root_and_alias_hierarchy(self):
        from pybvh import read_bvh_file

        rig = create_viewer_animation_skeleton()
        clip = create_viewer_arm_raise_clip(rig)
        report = build_bvh(clip, rig, rig.id, target="sl_viewer", sample_rate=24)
        aliases = viewer_bvh_animation_aliases()
        self.assertEqual(VIEWER_ANIMATION_PROFILE_ID, rig.profile_id)
        self.assertEqual(133, len(rig.bones))
        self.assertEqual(1, sum(bone.parent_id is None for bone in rig.bones))
        self.assertEqual("mPelvis", next(bone.name for bone in rig.bones if bone.parent_id is None))
        self.assertEqual("hip", aliases["mPelvis"])
        self.assertIn("ROOT hip", report.payload)
        self.assertNotIn("PELVIS", report.payload)
        self.assertNotIn("BELLY", report.payload)
        self.assertNotIn("CHEST", report.payload)
        self.assertEqual(50, report.frame_count)  # one reference frame, 48 motion intervals, terminal sample
        self.assertAlmostEqual(2.0, report.duration_seconds)
        self.assertAlmostEqual(1 / 24, report.frame_time_seconds)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "arms.bvh"
            path.write_text(report.payload, encoding="ascii")
            parsed = read_bvh_file(path, world_up="+z")
        self.assertEqual(133, len(parsed.joint_names))
        self.assertEqual(133, len(set(parsed.joint_names)))
        self.assertEqual("hip", parsed.joint_names[0])
        self.assertEqual(50, parsed.frame_count)
        self.assertAlmostEqual(1 / 24, parsed.frame_time, places=9)
        left = parsed.joint_names.index(aliases["mShoulderLeft"])
        right = parsed.joint_names.index(aliases["mShoulderRight"])
        self.assertAlmostEqual(0.0, float(parsed.joint_angles[0, left, 2]), delta=1e-6)
        self.assertAlmostEqual(math.radians(72), float(parsed.joint_angles[25, left, 2]), delta=1e-5)
        self.assertAlmostEqual(math.radians(-72), float(parsed.joint_angles[25, right, 2]), delta=1e-5)
        self.assertAlmostEqual(0.0, float(parsed.joint_angles[-1, left, 2]), delta=1e-6)
        # Forward-kinematics check: both hands rise at the peak and return to
        # their neutral positions. This checks more than serialized channels.
        left_hand = parsed.joint_names.index(aliases["mWristLeft"])
        right_hand = parsed.joint_names.index(aliases["mWristRight"])
        posed = parsed.joint_positions()
        for hand in (left_hand, right_hand):
            self.assertGreater(float(posed[25, hand, 1]), float(posed[0, hand, 1]))
            self.assertTrue(all(abs(float(posed[-1, hand, axis] - posed[0, hand, axis])) < 1e-6
                                for axis in range(3)))
        self.assertIn("OFFSET 0 42.007874", report.payload)
        root = next(bone for bone in rig.bones if bone.name == "mPelvis")
        translated = AnimationClip(str(uuid.uuid4()), "Viewer basis translation", 24.0, [
            AnimationCurve(rig.id, root.id, "translation", 0,
                           [AnimationKeyframe(1, 0.0), AnimationKeyframe(25, 0.1)]),
            AnimationCurve(rig.id, root.id, "translation", 1,
                           [AnimationKeyframe(1, 0.0), AnimationKeyframe(25, 0.0)]),
            AnimationCurve(rig.id, root.id, "translation", 2,
                           [AnimationKeyframe(1, 0.0), AnimationKeyframe(25, 0.0)]),
        ])
        translated_report = build_bvh(translated, rig, rig.id, target="sl_viewer", sample_rate=24)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "root-translation.bvh"
            path.write_text(translated_report.payload, encoding="ascii")
            parsed_translation = read_bvh_file(path, world_up="+z")
        self.assertAlmostEqual(0.0, float(parsed_translation.root_pos[-1, 0]), delta=1e-6)
        self.assertAlmostEqual(0.0, float(parsed_translation.root_pos[-1, 1]), delta=1e-6)
        self.assertAlmostEqual(3.93700787, float(parsed_translation.root_pos[-1, 2]), delta=1e-5)
        scene = Scene()
        scene.skeletons[rig.id] = rig
        scene.animation_clips[clip.id] = clip
        scene.active_animation_clip_id = clip.id
        with tempfile.TemporaryDirectory() as folder:
            project_path = Path(folder) / "canonical.nexus"
            save_scene_project(project_path, name="Canonical SL animation", scene=scene)
            reopened = load_scene_project(project_path)
        self.assertEqual(rig.to_dict(), reopened.scene.skeletons[rig.id].to_dict())
        self.assertEqual(clip.to_dict(), reopened.scene.animation_clips[clip.id].to_dict())

    def test_viewer_target_rejects_noncanonical_and_changed_reference_skeletons(self):
        rig = create_viewer_animation_skeleton()
        clip = create_viewer_arm_raise_clip(rig)
        with self.assertRaisesRegex(BvhExportError, "canonical Viewer animation skeleton"):
            build_bvh(clip, self.skeleton, self.skeleton.id, target="sl_viewer")
        rig.bones[1].head = (rig.bones[1].head[0] + 0.01, *rig.bones[1].head[1:])
        rig.validate()
        with self.assertRaisesRegex(BvhExportError, "no longer matches the pinned reference"):
            build_bvh(clip, rig, rig.id, target="sl_viewer")

    def test_viewer_walk_cycle_is_independently_parsed_and_loop_closed(self):
        from pybvh import read_bvh_file

        rig = create_viewer_animation_skeleton()
        clip = create_viewer_walk_in_place_clip(rig)
        report = build_bvh(clip, rig, rig.id, target="sl_viewer", sample_rate=24)
        aliases = viewer_bvh_animation_aliases()
        reference = viewer_skeleton_reference()
        self.assertEqual(1.0, report.duration_seconds)
        self.assertEqual(26, report.frame_count)  # reference + 24 intervals + terminal sample
        self.assertAlmostEqual(1 / 24, report.frame_time_seconds)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "walk-in-place.bvh"
            path.write_text(report.payload, encoding="ascii")
            parsed = read_bvh_file(path, world_up="+z")
        expected_parents = {item["name"]: item["parent"] for item in reference["bones"]}
        alias_parents = {aliases[name]: aliases[parent] if parent else None
                         for name, parent in expected_parents.items()}
        nodes = [node for node in parsed.nodes if node.is_root() or not node.is_end_site()]
        self.assertEqual(1, sum(node.is_root() for node in nodes))
        self.assertEqual("hip", parsed.joint_names[0])
        self.assertEqual(133, len(parsed.joint_names))
        self.assertEqual(set(alias_parents), set(parsed.joint_names))
        self.assertEqual(alias_parents,
                         {node.name: node.parent.name if node.parent else None for node in nodes})
        self.assertTrue(all(parsed.joint_names.count(name) == 1 for name in parsed.joint_names))
        collision_names = {item["name"] for item in reference["collision_volumes"]}
        self.assertFalse(set(parsed.joint_names) & collision_names)
        self.assertEqual(["X", "Y", "Z"], parsed.root._pos_channels)
        self.assertEqual(["X", "Y", "Z"], parsed.root.rot_channels)
        self.assertTrue(all(node.rot_channels == ["X", "Y", "Z"] for node in nodes if not node.is_root()))

        # First and terminal BVH samples must match across every joint and root channel.
        self.assertLess(float(abs(parsed.root_pos[1] - parsed.root_pos[-1]).max()), 1e-6)
        self.assertLess(float(abs(parsed.joint_angles[1] - parsed.joint_angles[-1]).max()), 1e-6)
        positions = parsed.joint_positions()
        self.assertLess(float(abs(positions[1] - positions[-1]).max()), 1e-6)
        left_hip = parsed.joint_names.index(aliases["mHipLeft"])
        right_hip = parsed.joint_names.index(aliases["mHipRight"])
        left_knee = parsed.joint_names.index(aliases["mKneeLeft"])
        right_knee = parsed.joint_names.index(aliases["mKneeRight"])
        left_ankle = parsed.joint_names.index(aliases["mAnkleLeft"])
        right_ankle = parsed.joint_names.index(aliases["mAnkleRight"])
        left_foot = parsed.joint_names.index(aliases["mFootLeft"])
        right_foot = parsed.joint_names.index(aliases["mFootRight"])
        for joint_index in (left_knee, right_knee, left_ankle, right_ankle, left_foot, right_foot):
            excursion = positions[:, joint_index, :].max(axis=0) - positions[:, joint_index, :].min(axis=0)
            self.assertGreater(float(excursion.max()), 1.0)
        self.assertAlmostEqual(-float(parsed.joint_angles[7, left_hip, 0]),
                               float(parsed.joint_angles[7, right_hip, 0]), places=6)
        self.assertGreater(float(parsed.joint_angles[7, right_knee, 0]), 0.0)
        self.assertGreater(float(parsed.joint_angles[19, left_knee, 0]), 0.0)
        self.assertAlmostEqual(0.0, float(parsed.root_pos[1, 0]), places=6)
        self.assertAlmostEqual(0.0, float(parsed.root_pos[1, 2]), places=6)
        self.assertAlmostEqual(0.47244095, float(parsed.root_pos[7, 1]), delta=1e-6)

    def test_viewer_target_rejects_extra_root_and_unsupported_joint_curve(self):
        rig = create_viewer_animation_skeleton()
        clip = create_viewer_arm_raise_clip(rig)
        extra = Bone(str(uuid.uuid4()), "unmappedRoot", None, (0, 0, 0), (0, 0, 1))
        rig.bones.append(extra)
        with self.assertRaisesRegex(BvhExportError, "exactly the 133 pinned animation joints"):
            build_bvh(clip, rig, rig.id, target="sl_viewer")

        rig = create_viewer_animation_skeleton()
        clip = create_viewer_arm_raise_clip(rig)
        clip.curves.append(AnimationCurve(rig.id, str(uuid.uuid4()), "rotation_euler", 0,
                                          [AnimationKeyframe(1, 0), AnimationKeyframe(49, 0)]))
        with self.assertRaisesRegex(BvhExportError, "missing bone"):
            build_bvh(clip, rig, rig.id, target="sl_viewer")

    def test_viewer_target_alias_reference_is_pinned_and_unique(self):
        aliases = viewer_bvh_animation_aliases()
        self.assertEqual(133, len(aliases))
        self.assertEqual("abdomen", aliases["mTorso"])
        self.assertEqual("lShldr", aliases["mShoulderLeft"])
        self.assertEqual("rShldr", aliases["mShoulderRight"])
        self.assertEqual(133, len({value.casefold() for value in aliases.values()}))

    def test_bad_hierarchy_and_atomic_failure_leave_destination_untouched(self):
        second_root = Bone(str(uuid.uuid4()), "OtherRoot", None, (1, 0, 0), (1, 0, 1))
        multiple = Skeleton(str(uuid.uuid4()), "Invalid", bones=[self.root, self.child, second_root])
        with self.assertRaisesRegex(BvhExportError, "one root"):
            build_bvh(self.clip, multiple, multiple.id)
        with tempfile.TemporaryDirectory() as folder:
            destination = Path(folder) / "existing.bvh"
            destination.write_bytes(b"preserve")
            with self.assertRaises(BvhExportError):
                export_bvh(destination, self.clip, multiple, multiple.id)
            self.assertEqual(b"preserve", destination.read_bytes())

    def test_cancelled_export_preserves_existing_destination(self):
        with tempfile.TemporaryDirectory() as folder:
            destination = Path(folder) / "existing.bvh"
            destination.write_bytes(b"preserve")
            cancelled = Event()
            cancelled.set()
            with self.assertRaises(TaskCancelled):
                export_bvh(destination, self.clip, self.skeleton, self.skeleton.id,
                           cancel_event=cancelled)
            self.assertEqual(b"preserve", destination.read_bytes())

    def test_repository_ruth2_skeleton_exports_synthetic_bvh_and_preserves_source(self):
        from pybvh import read_bvh_file

        source = (Path(__file__).resolve().parents[2] / "Test Files"
                  / "Ruth2v4Dev_PartialLindenSkeleton (1).blend")
        if not source.is_file():
            self.skipTest("repository Ruth2 replacement fixture is unavailable")
        scene = Scene()
        result = import_asset(source, scene)
        self.assertEqual(18, len(result.object_ids))
        rig = next(iter(scene.skeletons.values()))
        self.assertEqual(128, len(rig.bones))
        self.assertEqual([], rig.bound_object_ids())
        root = rig.bones[0]
        child = next(bone for bone in rig.bones if bone.parent_id == root.id)
        clip = AnimationClip(str(uuid.uuid4()), "Synthetic Ruth2 skeleton motion", 24.0, [
            AnimationCurve(rig.id, root.id, "translation", 0,
                           [AnimationKeyframe(1, 0.0), AnimationKeyframe(25, 0.1)]),
            AnimationCurve(rig.id, child.id, "rotation_euler", 2,
                           [AnimationKeyframe(1, 0.0), AnimationKeyframe(25, 20.0)]),
        ], source="test", source_metadata={"fixture": source.name,
                                          "motion": "synthetic diagnostic clip"})
        scene.animation_clips[clip.id] = clip
        before = {obj.id: obj.unresolved_skin.to_dict() for obj in scene.objects.values()}
        report = build_bvh(clip, rig, rig.id, sample_rate=24, target="generic")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "ruth2-skeleton-motion.bvh"
            path.write_text(report.payload, encoding="ascii")
            parsed = read_bvh_file(path, world_up="+z")
            project_path = Path(folder) / "ruth2-skeleton-motion.nexus"
            save_scene_project(project_path, name="Ruth2 skeleton motion", scene=scene,
                               assets=result.assets, media_types=result.media_types,
                               source_documents=result.source_documents)
            reopened = load_scene_project(project_path)
            document = reopened.source_documents[0]
            preserved_source = reopened.metadata.read_asset(document.asset_id)
        self.assertEqual(128, len(parsed.joint_names))
        self.assertEqual(25, parsed.frame_count)
        self.assertIn(child.name, parsed.joint_names)
        self.assertGreater(float(parsed.joint_angles[-1, parsed.joint_names.index(child.name), 2]), 0.3)
        reopened_rig = next(iter(reopened.scene.skeletons.values()))
        self.assertEqual(rig.to_dict(), reopened_rig.to_dict())
        self.assertEqual(clip.to_dict(), reopened.scene.animation_clips[clip.id].to_dict())
        self.assertEqual(before, {obj.id: obj.unresolved_skin.to_dict()
                                  for obj in reopened.scene.objects.values()})
        self.assertEqual(source.read_bytes(), preserved_source)


if __name__ == "__main__":
    unittest.main()
