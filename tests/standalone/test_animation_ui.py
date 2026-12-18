# SPDX-License-Identifier: GPL-2.0-or-later
"""Offscreen coverage for the native Motion panel playback controls."""
from __future__ import annotations

import importlib.util
import os
import tempfile
import unittest
import uuid

from aurora_standalone.animation import AnimationClip, AnimationCurve, AnimationKeyframe
from aurora_standalone.operations import OperationEngine
from aurora_standalone.scene import Scene


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "standalone Qt dependencies are not installed")
class AnimationPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from PySide6.QtCore import QSettings
        from unittest.mock import patch
        from aurora_standalone.qt_app import AuroraMainWindow

        self.settings_dir = tempfile.TemporaryDirectory()
        settings = QSettings(os.path.join(self.settings_dir.name, "motion.ini"),
                             QSettings.Format.IniFormat)
        with patch("aurora_standalone.qt_app.QSettings", return_value=settings):
            self.window = AuroraMainWindow()
        self.window._confirm_discard = lambda: True
        mesh = self.window.scene.add_box("Test body", (1, 1, 1))
        skeleton = self.window.scene.create_skeleton("Test rig")
        bone = skeleton.bones[0]
        self.window.scene.bind_mesh(mesh.id, skeleton.id)
        self.window.scene.set_vertex_weight(mesh.id, list(range(len(mesh.mesh.vertices))), bone.id, 1.0)
        self.mesh_id, self.skeleton_id, self.bone_id = mesh.id, skeleton.id, bone.id
        self.clip = AnimationClip(str(uuid.uuid4()), "Two pose test", 24.0, [
            AnimationCurve(skeleton.id, bone.id, "translation", 0, [
                AnimationKeyframe(1, 0.0), AnimationKeyframe(3, 0.25),
            ])
        ], source="test")
        self.window.scene.animation_clips[self.clip.id] = self.clip
        self.window.engine = OperationEngine(self.window.scene)
        self.window._refresh_animation_controls()

    def tearDown(self):
        self.window.stop_animation_playback()
        self.window.close()
        self.settings_dir.cleanup()

    def test_play_pause_stop_key_display_and_three_test_slots(self):
        self.assertEqual(3, len(self.window.animation_test_slots))
        self.assertEqual(2, self.window.animation_keys.topLevelItemCount())
        initial = list(self.window.scene.objects[self.mesh_id].mesh.vertices)
        history_count = len(self.window.engine._undo)

        self.window.play_animation()
        self.assertTrue(self.window._animation_timer.isActive())
        self.window._advance_animation_playback()
        self.assertEqual(2.0, self.window.animation_frame_control.value())
        posed = list(self.window.scene.objects[self.mesh_id].mesh.vertices)
        self.assertNotEqual(initial, posed)
        self.window.pause_animation()
        self.assertFalse(self.window._animation_timer.isActive())
        self.assertEqual(history_count, len(self.window.engine._undo))

        item = self.window.animation_keys.topLevelItem(1)
        item.setSelected(True)
        self.window._select_animation_key()
        self.window.animation_key_value.setValue(0.3)
        self.window.edit_selected_animation_key()
        edited = self.window.scene.animation_clips[self.clip.id]
        self.assertAlmostEqual(0.3, edited.curves[0].keyframes[1].value)
        self.assertTrue(self.window.engine.undo())

        self.window.play_animation()
        self.window._advance_animation_playback()
        self.window.stop_animation_playback()
        self.assertEqual(initial, self.window.scene.objects[self.mesh_id].mesh.vertices)
        self.assertIsNone(self.window.scene.active_animation_clip_id)

    def test_single_key_action_is_not_reported_as_moving_playback(self):
        self.clip.curves[0].keyframes = [AnimationKeyframe(1, 0.0)]
        self.window._refresh_animation_controls()
        self.window.play_animation()
        self.assertFalse(self.window._animation_timer.isActive())
        self.assertIn("one pose only", self.window.animation_status.text())

    def test_avatar_panel_reports_unknown_bind_and_joint_data_separately(self):
        rig = self.window.scene.skeletons[self.skeleton_id]
        rig.bones[0].rest_matrix = ((1, 0, 0, 0), (0, 1, 0, 0),
                                    (0, 0, 1, 0), (0, 0, 0, 1))
        rig.bones[0].rest_transform_source = "source"
        rig.bones[0].inverse_bind_matrix = ((1, 0, 0, 0), (0, 1, 0, 0),
                                           (0, 0, 1, 0), (0, 0, 0, 1))
        rig.bones[0].inverse_bind_source = "derived_rest"
        self.window._refresh_rig_controls()
        text = self.window.rig_transform_provenance.text()
        self.assertIn("Imported rest transforms: 1/1", text)
        self.assertIn("Source bind matrices: 0", text)
        self.assertIn("explicit joint offsets: 0", text)
        self.assertIn("does not infer Avastar bind poses", text)

    def test_motion_panel_exports_selected_clip_to_sl_anim_file(self):
        from unittest.mock import patch
        from aurora_standalone.anim_export import build_sl_anim
        from aurora_standalone.avatar_rig import CLASSIC_PROFILE_ID

        rig = self.window.scene.skeletons[self.skeleton_id]
        rig.profile_id = CLASSIC_PROFILE_ID
        rig.bones[0].name = "mPelvis"
        self.window._refresh_rig_controls()
        self.window.rig_skeleton_combo.setCurrentIndex(self.window.rig_skeleton_combo.findData(self.skeleton_id))
        with tempfile.TemporaryDirectory() as directory:
            destination = os.path.join(directory, "walk.anim")
            with patch("aurora_standalone.qt_app.QFileDialog.getSaveFileName",
                       return_value=(destination, "Second Life Animation (*.anim)")):
                self.window.export_sl_animation()
            with open(destination, "rb") as stream:
                payload = stream.read()
            self.assertEqual(build_sl_anim(
                self.window.scene.animation_clips[self.clip.id], rig, self.skeleton_id,
                priority=2, loop=True, ease_in=0.0, ease_out=0.0,
            ), payload)
        self.assertIn("Review it in a compatible viewer", self.window.statusBar().currentMessage())

    def test_motion_panel_exports_bvh_with_selected_target(self):
        from unittest.mock import patch
        from pybvh import read_bvh_file

        with tempfile.TemporaryDirectory() as directory:
            destination = os.path.join(directory, "walk.bvh")
            self.window._refresh_rig_controls()
            self.window.rig_skeleton_combo.setCurrentIndex(
                self.window.rig_skeleton_combo.findData(self.skeleton_id)
            )
            self.window.bvh_target_combo.setCurrentIndex(self.window.bvh_target_combo.findData("generic"))
            self.window.bvh_sample_rate.setValue(30.0)
            with patch("aurora_standalone.qt_app.QFileDialog.getSaveFileName",
                       return_value=(destination, "BioVision Hierarchy (*.bvh)")):
                self.window.export_bvh_animation()
            parsed = read_bvh_file(destination, world_up="+z")
        self.assertEqual(4, parsed.frame_count)
        self.assertEqual(["Root"], parsed.joint_names)
        self.assertIn("viewer behavior remains unverified", self.window.statusBar().currentMessage())

    def test_imported_skin_map_preview_approval_and_undo(self):
        from unittest.mock import patch
        from PySide6.QtWidgets import QMessageBox
        from aurora_standalone.rigging import UnresolvedSkinData

        mesh = self.window.scene.objects[self.mesh_id]
        rig = self.window.scene.skeletons[self.skeleton_id]
        mesh.skin_binding = None
        rig.mesh_object_id = None
        rig.mesh_object_ids = []
        source_map = [rig.bones[0].name]
        mesh.unresolved_skin = UnresolvedSkinData(
            [source_map, source_map], [{0: 1.0} for _ in mesh.mesh.vertices],
            "Test fixture has detached group-map roots.", "Test rig",
        )
        self.window.scene.validate()
        self.window._refresh_rig_controls()
        self.assertEqual(self.mesh_id, self.window.unresolved_mesh_combo.currentData())
        self.assertEqual(2, self.window.unresolved_map_combo.count())
        self.window.unresolved_map_combo.setCurrentIndex(1)
        self.assertEqual(1, self.window.unresolved_map_combo.currentData())
        self.window.unresolved_map_combo.setCurrentIndex(0)
        initial = list(mesh.mesh.vertices)
        self.window.rig_pose_translation[0].setValue(0.25)
        self.window.preview_unresolved_skin()
        preview = list(mesh.mesh.vertices)
        self.assertNotEqual(initial, preview)
        self.assertEqual(len(initial), len(mesh.unresolved_skin.indexed_weights))
        self.window._cancel_unresolved_skin_preview()
        self.assertEqual(initial, mesh.mesh.vertices)

        self.window.preview_unresolved_skin()
        self.window.reject_unresolved_skin_candidate()
        self.assertEqual("rejected", mesh.unresolved_skin.review_decisions[-1]["decision"])
        self.assertEqual(initial, mesh.mesh.vertices)
        self.assertTrue(self.window.engine.undo())
        mesh = self.window.scene.objects[self.mesh_id]
        self.window._refresh_rig_controls()

        self.window.preview_unresolved_skin()
        with patch("aurora_standalone.qt_app.QMessageBox.question",
                   return_value=QMessageBox.StandardButton.Yes):
            self.window.approve_unresolved_skin()
        self.assertIsNotNone(mesh.skin_binding)
        self.assertIsNotNone(mesh.unresolved_skin)
        self.assertEqual("approved", mesh.unresolved_skin.review_decisions[-1]["decision"])
        self.assertEqual(initial, mesh.mesh.vertices)
        self.window.return_imported_skin_to_unresolved()
        self.assertIsNone(self.window.scene.objects[self.mesh_id].skin_binding)
        self.assertEqual("returned_to_unresolved",
                         self.window.scene.objects[self.mesh_id].unresolved_skin.review_decisions[-1]["decision"])
        self.assertTrue(self.window.engine.undo())
        restored = self.window.scene.objects[self.mesh_id]
        self.assertIsNotNone(restored.skin_binding)
        self.assertIsNotNone(restored.unresolved_skin)
        self.assertEqual(initial, restored.mesh.vertices)


if __name__ == "__main__":
    unittest.main()
