# SPDX-License-Identifier: GPL-2.0-or-later
"""Focused tests for importing and locally previewing supported SL .anim clips."""

from __future__ import annotations

import importlib.util
import struct
import tempfile
import unittest
from pathlib import Path

from aurora_standalone.anim_export import build_sl_anim, export_sl_anim
from aurora_standalone.anim_import import AnimImportError, import_sl_anim
from aurora_standalone.operations import OperationEngine, OperationError
from aurora_standalone.scene import Scene
from aurora_standalone.scene_project import load_scene_project, save_scene_project
from aurora_standalone.universal_import import import_asset
from aurora_standalone.skeleton_compatibility import (
    create_viewer_animation_skeleton,
    create_viewer_arm_raise_clip,
    create_viewer_walk_in_place_clip,
)


class SecondLifeAnimationImportTests(unittest.TestCase):
    def setUp(self):
        self.scene = Scene()
        self.rig = create_viewer_animation_skeleton()
        self.scene.skeletons[self.rig.id] = self.rig
        self.source_clip = create_viewer_arm_raise_clip(self.rig)
        self.payload = build_sl_anim(self.source_clip, self.rig, self.rig.id,
                                     priority=3, loop=True, ease_in=0.1, ease_out=0.2)

    def test_explicit_canonical_target_decodes_and_locally_evaluates(self):
        clip = import_sl_anim(self.payload, self.rig, frame_rate=24.0, name="Imported arm raise")
        self.assertEqual("secondlife_anim", clip.source)
        self.assertEqual(3, clip.source_metadata["base_priority"])
        self.assertTrue(clip.source_metadata["loop"])
        self.assertAlmostEqual(2.0, clip.source_metadata["duration_seconds"])
        self.assertEqual(6, len({curve.bone_id for curve in clip.curves}))
        target_names = {bone.name for bone in self.rig.bones}
        self.assertTrue(all(next(bone.name for bone in self.rig.bones if bone.id == curve.bone_id)
                            in target_names for curve in clip.curves))

        # The bundled Viewer-derived parser independently decodes the bytes used
        # by this test. It remains independent from the Nexus import service.
        reference_path = Path(__file__).parent / "references" / "secondlife_anim_tool.py"
        source = reference_path.read_text(encoding="utf-8").replace(
            'split("\\000", 1)', 'split(b"\\000", 1)')
        spec = importlib.util.spec_from_loader("secondlife_anim_import_reference", loader=None)
        reference = importlib.util.module_from_spec(spec)
        exec(compile(source, str(reference_path), "exec"), reference.__dict__)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "arm_raise.anim"
            path.write_bytes(self.payload)
            decoded = reference.Anim(str(path))
        self.assertEqual((1, 0, 3), (decoded.version, decoded.sub_version, decoded.base_priority))
        self.assertTrue(decoded.loop)
        self.assertAlmostEqual(2.0, decoded.duration)
        self.assertEqual(6, len(decoded.joints))

        engine = OperationEngine(self.scene)
        imported = engine.execute("import_animation_clip", {"clip": clip.to_dict()})
        clip_id = imported.details["clip_id"]
        self.assertIn(clip_id, self.scene.animation_clips)
        self.assertTrue(engine.undo())
        self.assertNotIn(clip_id, self.scene.animation_clips)
        self.assertTrue(engine.redo())
        self.assertIn(clip_id, self.scene.animation_clips)
        active_rig = self.scene.skeletons[self.rig.id]
        shoulder = next(bone for bone in active_rig.bones if bone.name == "mShoulderLeft")
        engine.execute("set_animation_frame", {"clip_id": clip_id, "frame": 25})
        self.assertNotEqual((0.0, 0.0, 0.0), shoulder.pose_rotation_degrees)
        self.assertEqual(clip_id, self.scene.active_animation_clip_id)
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "imported.nexus"
            save_scene_project(project, name="SL animation import test", scene=self.scene)
            reopened = load_scene_project(project).scene
        self.assertEqual(clip.to_dict(), reopened.animation_clips[clip_id].to_dict())
        self.assertEqual(self.rig.profile_id, reopened.skeletons[self.rig.id].profile_id)

    def test_aurora_supported_anim_export_import_round_trip_tracks_and_metadata(self):
        source_clip = create_viewer_walk_in_place_clip(self.rig, name="Round Trip Walk")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "round_trip.anim"
            export_sl_anim(path, source_clip, self.rig, self.rig.id,
                           priority=4, loop=True, ease_in=0.15, ease_out=0.25)
            generated_bytes = path.read_bytes()
        imported = import_sl_anim(generated_bytes, self.rig, frame_rate=24.0, name="Round Trip Walk Imported")

        source_by_name = {bone.id: bone.name for bone in self.rig.bones}
        imported_tracks = {}
        for curve in imported.curves:
            imported_tracks.setdefault(source_by_name[curve.bone_id], set()).add(
                (curve.path, curve.component, len(curve.keyframes)))
            self.assertEqual(self.rig.id, curve.skeleton_id)
        self.assertEqual({
            "mPelvis", "mHipLeft", "mKneeLeft", "mAnkleLeft",
            "mHipRight", "mKneeRight", "mAnkleRight",
        }, set(imported_tracks))
        self.assertIn(("translation", 2, 25), imported_tracks["mPelvis"])
        self.assertIn(("rotation_quaternion", 0, 25), imported_tracks["mHipLeft"])
        self.assertEqual(24.0, imported.frame_rate)
        self.assertEqual(4, imported.source_metadata["base_priority"])
        self.assertEqual(True, imported.source_metadata["loop"])
        self.assertAlmostEqual(0.15, imported.source_metadata["ease_in_seconds"], places=6)
        self.assertAlmostEqual(0.25, imported.source_metadata["ease_out_seconds"], places=6)
        self.assertEqual("secondlife_viewer_animation_133_6ecec638",
                         imported.source_metadata["target_profile"])

    def test_imported_anim_uses_motion_preview_evaluator_without_retargeting_dae_mesh(self):
        fixture = Path(__file__).resolve().parents[2] / "Test Files" / "Ruth2v4Body.dae"
        if not fixture.is_file():
            self.skipTest("read-only Ruth2v4Body.dae fixture is unavailable")
        scene = Scene()
        imported_dae = import_asset(fixture, scene)
        self.assertEqual(1, len(imported_dae.object_ids))
        body = scene.objects[imported_dae.object_ids[0]]
        self.assertIsNone(body.skin_binding)
        self.assertIsNotNone(body.collada_skin_controller)
        self.assertNotEqual("approved", body.collada_skin_controller.review_status)
        original_vertices = list(body.mesh.vertices)
        original_controller = body.collada_skin_controller.to_dict()
        imported_rig = next(rig for rig in scene.skeletons.values()
                            if rig.id != self.rig.id) if self.rig.id in scene.skeletons else next(
                                iter(scene.skeletons.values()))
        imported_rig_pose = [(bone.pose_translation, bone.pose_rotation_degrees)
                             for bone in imported_rig.bones]

        target = create_viewer_animation_skeleton()
        scene.skeletons[target.id] = target
        self.assertNotEqual(imported_rig.id, target.id)
        self.assertEqual([], target.bound_object_ids())
        source_clip = create_viewer_walk_in_place_clip(target, name="Generated local playback regression")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "generated.anim"
            export_sl_anim(path, source_clip, target, target.id, priority=2, loop=True)
            imported_clip = import_sl_anim(path.read_bytes(), target, frame_rate=24.0)
        engine = OperationEngine(scene)
        result = engine.execute("import_animation_clip", {"clip": imported_clip.to_dict()})
        clip_id = result.details["clip_id"]
        preview_state = engine.begin_animation_preview(clip_id)

        for frame in (1, 7, 13, 19, 25):
            changed_vertices = engine.preview_animation_frame(clip_id, frame)
            self.assertEqual(0, changed_vertices)
            active_target = scene.skeletons[target.id]
            bones = {bone.name: bone for bone in active_target.bones}
            if frame == 1:
                self.assertAlmostEqual(0.0, bones["mHipLeft"].pose_rotation_degrees[1], places=5)
            elif frame == 7:
                self.assertAlmostEqual(22.0, bones["mHipLeft"].pose_rotation_degrees[1], delta=0.01)
                self.assertAlmostEqual(-22.0, bones["mHipRight"].pose_rotation_degrees[1], delta=0.01)
                self.assertAlmostEqual(28.0, bones["mKneeRight"].pose_rotation_degrees[1], delta=0.01)
                self.assertGreater(bones["mPelvis"].pose_translation[2], 0.011)
            elif frame == 13:
                self.assertAlmostEqual(0.0, bones["mHipLeft"].pose_rotation_degrees[1], delta=0.01)
            elif frame == 19:
                self.assertAlmostEqual(-22.0, bones["mHipLeft"].pose_rotation_degrees[1], delta=0.01)
                self.assertAlmostEqual(28.0, bones["mKneeLeft"].pose_rotation_degrees[1], delta=0.01)
            else:
                self.assertAlmostEqual(0.0, bones["mHipLeft"].pose_rotation_degrees[1], places=5)
                self.assertAlmostEqual((0.0, 0.0, 0.0), bones["mPelvis"].pose_translation)
            self.assertEqual(original_vertices, body.mesh.vertices)
            self.assertEqual(original_controller, body.collada_skin_controller.to_dict())
            self.assertEqual(imported_rig_pose, [(bone.pose_translation, bone.pose_rotation_degrees)
                                                 for bone in scene.skeletons[imported_rig.id].bones])

        engine.restore_animation_preview(preview_state)
        self.assertEqual(original_vertices, body.mesh.vertices)
        self.assertEqual(original_controller, body.collada_skin_controller.to_dict())
        self.assertEqual([], scene.skeletons[target.id].bound_object_ids())
        self.assertEqual((0.0, 0.0, 0.0),
                         next(bone for bone in scene.skeletons[target.id].bones
                              if bone.name == "mHipLeft").pose_rotation_degrees)

    def test_rejects_imported_dae_or_generic_skeleton_without_mutation(self):
        ordinary = self.scene.create_skeleton("Imported DAE-like rig")
        before = self.scene.to_dict()
        with self.assertRaisesRegex(AnimImportError, "canonical Second Life"):
            import_sl_anim(self.payload, ordinary)
        self.assertEqual(before, self.scene.to_dict())

    def test_rejects_unknown_joint_truncation_and_trailing_bytes(self):
        with self.assertRaisesRegex(AnimImportError, "truncated"):
            import_sl_anim(self.payload[:-3], self.rig)
        with self.assertRaisesRegex(AnimImportError, "trailing"):
            import_sl_anim(self.payload + b"x", self.rig)

        # Replace the first exact joint name in a disposable byte copy without
        # changing fixture files; resolution must fail closed.
        bad_name = bytearray(self.payload)
        index = bad_name.find(b"mShoulderLeft\0")
        self.assertGreaterEqual(index, 0)
        bad_name[index:index + len(b"mShoulderLeft")] = b"mUnknownJoint"
        with self.assertRaisesRegex(AnimImportError, "exact joint"):
            import_sl_anim(bytes(bad_name), self.rig)

    def test_accepts_viewer_use_motion_priority_sentinel(self):
        payload = bytearray(self.payload)
        index = payload.find(b"mShoulderLeft\0")
        self.assertGreaterEqual(index, 0)
        struct.pack_into("<i", payload, index + len(b"mShoulderLeft") + 1, -1)
        clip = import_sl_anim(bytes(payload), self.rig)
        self.assertEqual(-1, clip.source_metadata["joint_priorities"]["mShoulderLeft"])

    def test_rejects_modified_canonical_target_and_constraints(self):
        modified = create_viewer_animation_skeleton()
        modified.bones[-1].head = (modified.bones[-1].head[0] + 0.1,
                                   modified.bones[-1].head[1], modified.bones[-1].head[2])
        with self.assertRaisesRegex(AnimImportError, "unmodified pinned"):
            import_sl_anim(self.payload, modified)

        constrained = bytearray(self.payload)
        constrained[-4:] = (1).to_bytes(4, "little", signed=True)
        with self.assertRaisesRegex(AnimImportError, "IK constraints"):
            import_sl_anim(bytes(constrained), self.rig)

    def test_scene_operation_keeps_imported_clip_on_viewer_target(self):
        clip = import_sl_anim(self.payload, self.rig)
        ordinary = self.scene.create_skeleton("Unrelated imported rig")
        for curve in clip.curves:
            curve.skeleton_id = ordinary.id
        with self.assertRaises(OperationError):
            OperationEngine(self.scene).execute("import_animation_clip", {"clip": clip.to_dict()})


if __name__ == "__main__":
    unittest.main()
