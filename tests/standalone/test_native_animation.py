# SPDX-License-Identifier: GPL-2.0-or-later
"""Functional native animation and rig deformation regressions."""
from __future__ import annotations

import tempfile
import unittest
import uuid
from pathlib import Path

from aurora_standalone.animation import AnimationClip, AnimationCurve, AnimationError, AnimationKeyframe
from aurora_standalone.operations import OperationEngine
from aurora_standalone.scene import Scene, SceneError
from aurora_standalone.scene_project import load_scene_project, save_scene_project
from aurora_standalone.universal_import import import_asset


class NativeAnimationTests(unittest.TestCase):
    def setUp(self):
        self.scene = Scene()
        self.mesh = self.scene.add_box("Rigged mesh", (1, 1, 1))
        self.rig = self.scene.create_skeleton("Test rig")
        self.bone = self.rig.bones[0]
        self.scene.bind_mesh(self.mesh.id, self.rig.id)
        for index in range(len(self.mesh.mesh.vertices)):
            self.scene.set_vertex_weight(self.mesh.id, [index], self.bone.id, 1.0)
        self.engine = OperationEngine(self.scene)

    def test_clip_interpolates_translation_and_serializes_additively(self):
        clip = AnimationClip(str(uuid.uuid4()), "Move", 24.0, [
            AnimationCurve(self.rig.id, self.bone.id, "translation", 0, [
                AnimationKeyframe(1, 0), AnimationKeyframe(11, 10),
            ])
        ])
        clip.validate()
        self.assertEqual(5.0, clip.curves[0].sample(6))
        self.scene.animation_clips[clip.id] = clip
        restored = Scene.from_dict(self.scene.to_dict())
        self.assertEqual(clip.to_dict(), restored.animation_clips[clip.id].to_dict())
        legacy = self.scene.to_dict()
        legacy.pop("animation_clips")
        legacy.pop("active_animation_clip_id")
        legacy.pop("animation_frame")
        self.assertEqual({}, Scene.from_dict(legacy).animation_clips)

    def test_two_pose_deformation_save_reopen_and_undo_redo(self):
        clip_result = self.engine.execute("create_animation_clip", {"name": "Reach", "frame_rate": 30})
        clip_id = clip_result.details["clip_id"]
        mesh_id = self.mesh.id
        initial_vertices = list(self.scene.objects[mesh_id].mesh.vertices)
        self.engine.execute("key_bone_pose", {"clip_id": clip_id, "skeleton_id": self.rig.id,
                                                 "bone_id": self.bone.id, "frame": 1})
        self.engine.execute("pose_bone_transform", {"skeleton_id": self.rig.id, "bone_id": self.bone.id,
                                                       "translation": (0.0, 0.0, 0.0),
                                                       "rotation_degrees": (0.0, 0.0, 0.0),
                                                       "object_ids": [self.mesh.id]})
        self.engine.execute("pose_bone_transform", {"skeleton_id": self.rig.id, "bone_id": self.bone.id,
                                                       "translation": (1.0, 0.0, 0.0),
                                                       "rotation_degrees": (0.0, 0.0, 0.0),
                                                       "object_ids": [self.mesh.id]})
        self.engine.execute("key_bone_pose", {"clip_id": clip_id, "skeleton_id": self.rig.id,
                                                 "bone_id": self.bone.id, "frame": 11})
        self.engine.execute("set_animation_frame", {"clip_id": clip_id, "frame": 1})
        at_start = list(self.scene.objects[mesh_id].mesh.vertices)
        self.assertEqual(initial_vertices, at_start)
        self.engine.execute("set_animation_frame", {"clip_id": clip_id, "frame": 11})
        at_end = list(self.scene.objects[mesh_id].mesh.vertices)
        self.assertAlmostEqual(1.0, at_end[0][0] - at_start[0][0])
        self.assertEqual(self.scene.to_dict(), Scene.from_dict(self.scene.to_dict()).to_dict())
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "animated.nexus"
            save_scene_project(path, name="Animation test", scene=self.scene, assets={"fixture": b"kept"})
            reopened = load_scene_project(path)
            self.assertEqual(at_end, reopened.scene.objects[mesh_id].mesh.vertices)
            self.assertEqual(6, len(reopened.scene.animation_clips[clip_id].curves))
            self.assertEqual(b"kept", reopened.metadata.read_asset("fixture"))
        self.assertTrue(self.engine.undo())
        self.assertEqual(at_start, self.scene.objects[mesh_id].mesh.vertices)
        self.assertTrue(self.engine.redo())
        self.assertEqual(at_end, self.scene.objects[mesh_id].mesh.vertices)

    def test_invalid_references_and_protected_geometry_roll_back(self):
        clip = self.scene.create_animation_clip("Invalid")
        clip.curves = [AnimationCurve(self.rig.id, str(uuid.uuid4()), "translation", 0,
                                      [AnimationKeyframe(1, 0)])]
        with self.assertRaises(SceneError):
            self.scene.validate()
        self.scene.animation_clips.pop(clip.id)
        valid = self.scene.create_animation_clip("Protected test")
        self.scene.key_bone_pose(valid.id, self.rig.id, self.bone.id, 1)
        self.scene.pose_bone_transform(self.rig.id, self.bone.id, (1.0, 0.0, 0.0))
        self.scene.key_bone_pose(valid.id, self.rig.id, self.bone.id, 2)
        self.scene.protected_components[self.mesh.id] = "approved"
        before = self.scene.to_dict()
        with self.assertRaises(Exception):
            self.engine.execute("set_animation_frame", {"clip_id": valid.id, "frame": 1})
        self.assertEqual(before, self.scene.to_dict())

    def test_bezier_interpolation_and_invalid_curve_rejection(self):
        curve = AnimationCurve(str(uuid.uuid4()), str(uuid.uuid4()), "translation", 0, [
            AnimationKeyframe(0, 0, "bezier", (0, 0), (3, 0)),
            AnimationKeyframe(10, 10, "linear", (7, 10), (10, 10)),
        ])
        curve.validate()
        self.assertAlmostEqual(5, curve.sample(5), places=4)
        curve.keyframes[1].frame = -1
        with self.assertRaises(AnimationError):
            curve.validate()

    def test_repository_blend_action_curves_and_armature_modifier_binding(self):
        source = Path(__file__).resolve().parents[2] / "Test Files" / "Aurora_Rig_03.blend"
        if not source.exists():
            self.skipTest("repository Blender action fixture is unavailable")
        scene = Scene()
        result = import_asset(source, scene)
        self.assertEqual("blend", result.format)
        self.assertTrue(result.object_ids)
        self.assertEqual(1, len(scene.skeletons))
        rig = next(iter(scene.skeletons.values()))
        self.assertEqual(208, len(rig.bones))
        self.assertEqual(19, len(rig.bound_object_ids()))
        self.assertTrue(all(scene.objects[object_id].skin_binding is not None
                            for object_id in rig.bound_object_ids()))
        self.assertFalse(any("ambiguous Blender vertex-group ownership" in warning
                             for warning in result.warnings))
        weights = [row for object_id in rig.bound_object_ids()
                   for row in scene.objects[object_id].skin_binding.weights]
        self.assertTrue(any(len(row) > 4 for row in weights))
        self.assertTrue(scene.animation_clips)
        clip = next(iter(scene.animation_clips.values()))
        self.assertEqual("blender", clip.source)
        self.assertEqual(896, len(clip.curves))
        self.assertEqual(1.0, clip.frame_start)
        self.assertEqual(1.0, clip.frame_end)

        # The imported Action is one-key pose data, so independently create
        # a labeled two-key clip and prove that source weights deform geometry.
        weighted_bones = {}
        for object_id in rig.bound_object_ids():
            binding = scene.objects[object_id].skin_binding
            for row in binding.weights:
                for bone_id in row:
                    weighted_bones[bone_id] = weighted_bones.get(bone_id, 0) + 1
        bone_id = max(weighted_bones, key=weighted_bones.get)
        object_id = max(rig.bound_object_ids(),
                        key=lambda item: sum(bone_id in row
                                             for row in scene.objects[item].skin_binding.weights))
        clip_id = str(uuid.uuid4())
        moving = AnimationClip(clip_id, "Synthetic deformation check", 24.0, [
            AnimationCurve(rig.id, bone_id, "translation", 0,
                           [AnimationKeyframe(1, 0.0), AnimationKeyframe(10, 0.05)])
        ], source="test")
        scene.animation_clips[clip_id] = moving
        scene.evaluate_animation_frame(clip_id, 1)
        at_rest = list(scene.objects[object_id].mesh.vertices)
        scene.evaluate_animation_frame(clip_id, 10)
        at_pose = list(scene.objects[object_id].mesh.vertices)
        displacement = max((sum((a - b) ** 2 for a, b in zip(first, second)) ** 0.5
                            for first, second in zip(at_rest, at_pose)), default=0.0)
        self.assertGreater(displacement, 1e-5)

        reopened = Scene.from_dict(scene.to_dict())
        self.assertEqual(clip.to_dict(), reopened.animation_clips[clip.id].to_dict())
        self.assertEqual(moving.to_dict(), reopened.animation_clips[clip_id].to_dict())
        self.assertEqual(scene.objects[object_id].skin_binding.to_dict(),
                         reopened.objects[object_id].skin_binding.to_dict())
        self.assertEqual(1, len(result.source_documents))

        with tempfile.TemporaryDirectory() as folder:
            project_path = Path(folder) / "aurora-rig.nexus"
            save_scene_project(project_path, name="Aurora rig round trip", scene=scene,
                               assets=result.assets, media_types=result.media_types,
                               source_documents=result.source_documents)
            project = load_scene_project(project_path)
            reopened = project.scene
            reopened_rig = next(iter(reopened.skeletons.values()))
            self.assertEqual(208, len(reopened_rig.bones))
            self.assertEqual(19, len(reopened_rig.bound_object_ids()))
            self.assertEqual(moving.to_dict(), reopened.animation_clips[clip_id].to_dict())
            self.assertEqual(scene.objects[object_id].skin_binding.to_dict(),
                             reopened.objects[object_id].skin_binding.to_dict())
            self.assertTrue(any(len(row) > 4 for bound_id in reopened_rig.bound_object_ids()
                                for row in reopened.objects[bound_id].skin_binding.weights))
            reopened.evaluate_animation_frame(clip_id, 1)
            reopened.evaluate_animation_frame(clip_id, 10)
            self.assertTrue(all(abs(actual - expected) <= 1e-9
                                for actual_vertex, expected_vertex in zip(
                                    reopened.objects[object_id].mesh.vertices, at_pose)
                                for actual, expected in zip(actual_vertex, expected_vertex)))
            source_document = project.source_documents[0]
            self.assertEqual(source.stat().st_size, source_document.size)
            self.assertEqual(source.read_bytes(), project.metadata.read_asset(source_document.asset_id))

    def test_ruth2_source_is_imported_without_guessing_ambiguous_weight_ownership(self):
        source = Path.home() / "Downloads" / "Ruth2v4Dev_PartialLindenSkeleton (1).blend"
        if not source.exists():
            self.skipTest("user-provided Ruth2 fixture is unavailable")
        scene = Scene()
        result = import_asset(source, scene)
        rig = next(iter(scene.skeletons.values()))
        self.assertEqual(18, len(result.object_ids))
        self.assertEqual(128, len(rig.bones))
        self.assertEqual(0, len(rig.bound_object_ids()))
        self.assertTrue(all(scene.objects[item].skin_binding is None for item in result.object_ids))
        self.assertTrue(any("ambiguous Blender vertex-group ownership" in warning
                            for warning in result.warnings))
        self.assertEqual(1, len(result.source_documents))
        self.assertEqual(source.stat().st_size,
                         len(result.assets[result.source_documents[0].asset_id]))


if __name__ == "__main__":
    unittest.main()
