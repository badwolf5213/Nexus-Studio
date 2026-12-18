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

    def test_repository_rig_and_actual_mesh_export_with_independent_parser(self):
        from pybvh import read_bvh_file

        source = Path(__file__).resolve().parents[2] / "Test Files" / "Aurora_Rig_03.blend"
        if not source.exists():
            self.skipTest("repository Aurora_Rig_03 fixture is unavailable")
        scene = Scene()
        result = import_asset(source, scene)
        self.assertEqual(19, len(result.object_ids))
        rig = next(iter(scene.skeletons.values()))
        self.assertEqual(208, len(rig.bones))
        weighted_counts = {}
        for object_id in rig.bound_object_ids():
            for weights in scene.objects[object_id].skin_binding.weights:
                for bone_id in weights:
                    weighted_counts[bone_id] = weighted_counts.get(bone_id, 0) + 1
        moving_bone = max(weighted_counts, key=weighted_counts.get)
        bone = next(item for item in rig.bones if item.id == moving_bone)
        self.assertTrue(bone.name in {"CHEST", "PELVIS", "BELLY", "LEFT_PEC", "RIGHT_PEC",
                                      "L_UPPER_ARM", "R_UPPER_ARM", "L_UPPER_LEG", "R_UPPER_LEG"}
                        or bone.name.startswith("m"))
        clip = AnimationClip(str(uuid.uuid4()), "Aurora rig export motion", 24.0, [
            AnimationCurve(rig.id, rig.bones[0].id, "translation", 0,
                           [AnimationKeyframe(1, 0.0), AnimationKeyframe(49, 0.1)]),
            AnimationCurve(rig.id, moving_bone, "rotation_euler", 2,
                           [AnimationKeyframe(1, 0.0), AnimationKeyframe(49, 20.0)]),
        ], source="test", source_metadata={"fixture": source.name, "motion": "synthetic diagnostic clip"})
        before_weights = {object_id: scene.objects[object_id].skin_binding.to_dict()
                          for object_id in rig.bound_object_ids()}
        scene.animation_clips[clip.id] = clip
        moving_object = max(rig.bound_object_ids(), key=lambda object_id: sum(
            moving_bone in row for row in scene.objects[object_id].skin_binding.weights))
        scene.evaluate_animation_frame(clip.id, 1)
        initial_vertices = list(scene.objects[moving_object].mesh.vertices)
        scene.evaluate_animation_frame(clip.id, 49)
        animated_vertices = list(scene.objects[moving_object].mesh.vertices)
        self.assertGreater(max(math.dist(first, second)
                               for first, second in zip(initial_vertices, animated_vertices)), 1e-5)
        report = build_bvh(clip, rig, rig.id, sample_rate=24, target="generic")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "aurora-rig.bvh"
            path.write_text(report.payload, encoding="ascii")
            parsed = read_bvh_file(path, world_up="+z")
        self.assertEqual(208, len(parsed.joint_names))
        self.assertEqual(49, parsed.frame_count)
        self.assertIn(bone.name, parsed.joint_names)
        self.assertGreater(float(parsed.joint_angles[-1, parsed.joint_names.index(bone.name), 2]), 0.3)
        self.assertAlmostEqual(0.1, float(parsed.root_pos[-1, 0]), delta=1e-6)
        with tempfile.TemporaryDirectory() as folder:
            project_path = Path(folder) / "aurora-rig.nexus"
            save_scene_project(project_path, name="Aurora BVH round trip", scene=scene,
                               assets=result.assets, media_types=result.media_types,
                               source_documents=result.source_documents)
            reopened = load_scene_project(project_path)
            preserved_source = reopened.metadata.read_asset(reopened.source_documents[0].asset_id)
        reopened_rig = next(iter(reopened.scene.skeletons.values()))
        self.assertEqual(rig.to_dict(), reopened_rig.to_dict())
        self.assertEqual(clip.to_dict(), reopened.scene.animation_clips[clip.id].to_dict())
        self.assertEqual(before_weights[moving_object], reopened.scene.objects[moving_object].skin_binding.to_dict())
        self.assertEqual(source.read_bytes(), preserved_source)
        self.assertEqual(before_weights, {object_id: scene.objects[object_id].skin_binding.to_dict()
                                          for object_id in rig.bound_object_ids()})


if __name__ == "__main__":
    unittest.main()
