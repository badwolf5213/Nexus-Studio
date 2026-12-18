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

    def test_repository_blend_action_curves_import_as_native_data(self):
        source = Path(__file__).resolve().parents[2] / "Test Files" / "Aurora_Rig_03.blend"
        if not source.exists():
            self.skipTest("repository Blender action fixture is unavailable")
        scene = Scene()
        result = import_asset(source, scene)
        self.assertEqual("blend", result.format)
        self.assertTrue(result.object_ids)
        self.assertEqual(1, len(scene.skeletons))
        self.assertTrue(scene.animation_clips)
        clip = next(iter(scene.animation_clips.values()))
        self.assertEqual("blender", clip.source)
        self.assertGreater(len(clip.curves), 0)
        self.assertEqual(1.0, clip.frame_start)
        self.assertEqual(1.0, clip.frame_end)
        self.assertTrue(any("ambiguous Blender vertex-group ownership" in warning
                            for warning in result.warnings))
        reopened = Scene.from_dict(scene.to_dict())
        self.assertEqual(clip.to_dict(), reopened.animation_clips[clip.id].to_dict())


if __name__ == "__main__":
    unittest.main()
