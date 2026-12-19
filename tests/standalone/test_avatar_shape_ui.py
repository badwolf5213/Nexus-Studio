# SPDX-License-Identifier: GPL-2.0-or-later
"""Offscreen coverage for the Avatar Shape Preview workflow."""
from __future__ import annotations

import importlib.util
import os
import tempfile
import unittest
import uuid


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "standalone Qt dependencies are not installed")
class AvatarShapePanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from unittest.mock import patch
        from PySide6.QtCore import QSettings
        from aurora_standalone.qt_app import AuroraMainWindow
        self.settings_dir = tempfile.TemporaryDirectory()
        settings = QSettings(os.path.join(self.settings_dir.name, "shape.ini"), QSettings.Format.IniFormat)
        with patch("aurora_standalone.qt_app.QSettings", return_value=settings):
            self.window = AuroraMainWindow()
        self.window._confirm_discard = lambda: True
        self.mesh = self.window.scene.add_box("Avatar", (1, 1, 1))
        bone = self.window.scene.add_bone(
            self.window.scene.create_skeleton("temporary").id,
            "mPelvis", (0, 0, 0), (0, 0, 1), None,
        )
        rig = next(rig for rig in self.window.scene.skeletons.values() if bone in rig.bones)
        self.window.scene.bind_mesh(self.mesh.id, rig.id)
        self.window.scene.set_vertex_weight(self.mesh.id, list(range(len(self.mesh.mesh.vertices))), bone.id, 1.0)
        self.window.engine = __import__("aurora_standalone.operations", fromlist=["OperationEngine"]).OperationEngine(
            self.window.scene
        )
        self.window._refresh_rig_controls()
        self.window.rig_skeleton_combo.setCurrentIndex(self.window.rig_skeleton_combo.findData(rig.id))
        self.mesh_id, self.rig_id = self.mesh.id, rig.id

    def tearDown(self):
        self.window.close()
        self.settings_dir.cleanup()

    def test_shape_category_parameter_slider_and_undo(self):
        from aurora_standalone.avatar_shape import parameter_map
        self.assertGreater(self.window.avatar_shape_category.count(), 0)
        self.assertGreater(self.window.avatar_shape_parameter.count(), 0)
        self.window.avatar_shape_parameter.setCurrentIndex(
            self.window.avatar_shape_parameter.findData("34")
        )
        self.assertEqual(parameter_map()["34"]["default"], self.window.avatar_shape_value.value())
        self.assertIn("evaluated by the native skeletal/collision transform preview",
                      self.window.avatar_shape_parameter_status.text().lower())
        self.assertIn("recognized in the broader viewer catalog",
                      self.window.avatar_shape_status.text().lower())
        self.assertIn("not evaluated", self.window.avatar_shape_status.text().lower())
        before = list(self.window.scene.objects[self.mesh_id].mesh.vertices)
        self.window.avatar_shape_value.setValue(1.0)
        self.assertNotEqual(before, self.window.scene.objects[self.mesh_id].mesh.vertices)
        self.assertEqual({"34": 1.0}, self.window.scene.skeletons[self.rig_id].avatar_shape_values)
        self.assertTrue(self.window.engine.undo())
        self.assertEqual(before, self.window.scene.objects[self.mesh_id].mesh.vertices)
        self.assertTrue(self.window.engine.redo())
        self.assertEqual({"34": 1.0}, self.window.scene.skeletons[self.rig_id].avatar_shape_values)
        self.assertIn("surface morph and appearance/material effects need viewer assets",
                      self.window.avatar_shape_status.text().lower())
        self.assertIn("(-0.7 to 1.5)", self.window.avatar_shape_default_label.text())

    def test_collision_baseline_review_requires_visible_creator_approval(self):
        from unittest.mock import patch
        from PySide6.QtWidgets import QMessageBox
        from aurora_standalone.viewer_collision_baselines import collision_baseline_status

        rig = self.window.scene.skeletons[self.rig_id]
        self.window.scene.add_bone(rig.id, "BELLY", (0, 0, 0), (0, 0, 1),
                                   rig.bones[0].id)
        self.window._refresh_avatar_shape_controls()
        self.assertIn("ambiguous", self.window.avatar_collision_baseline_status.text())
        self.assertTrue(self.window.approve_collision_baseline_button.isEnabled())
        weights_before = [dict(row) for row in self.window.scene.objects[self.mesh_id].skin_binding.weights]
        transforms_before = [(bone.rest_matrix, bone.inverse_bind_matrix) for bone in rig.bones]
        with patch("aurora_standalone.qt_app.QMessageBox.question",
                   return_value=QMessageBox.StandardButton.Yes):
            self.window.approve_viewer_collision_baseline()
        current = self.window.scene.skeletons[self.rig_id]
        self.assertEqual("creator_approved", collision_baseline_status(current)["status"])
        self.assertFalse(self.window.approve_collision_baseline_button.isEnabled())
        self.assertEqual(weights_before,
                         [dict(row) for row in self.window.scene.objects[self.mesh_id].skin_binding.weights])
        self.assertEqual(transforms_before,
                         [(bone.rest_matrix, bone.inverse_bind_matrix) for bone in current.bones])
        self.assertTrue(self.window.engine.undo())
        self.assertEqual("ambiguous", collision_baseline_status(
            self.window.scene.skeletons[self.rig_id])["status"])

    def test_skeleton_compatibility_review_is_visible_and_read_only(self):
        before = self.window.scene.to_dict()
        self.window._refresh_avatar_skeleton_compatibility()
        self.assertTrue(self.window.avatar_skeleton_compatibility_button.isEnabled())
        self.assertIn("Classic:", self.window.avatar_skeleton_compatibility_summary.text())
        self.assertIn("Collision transforms:", self.window.avatar_skeleton_compatibility_summary.text())
        self.assertEqual(before, self.window.scene.to_dict())

    def test_shape_xml_import_original_export_current_export_and_undo(self):
        from unittest.mock import patch
        from PySide6.QtWidgets import QMessageBox
        import base64
        from aurora_standalone.avatar_shape import parse_shape_xml
        source_bytes = (b'<linden_genepool version="1.0"><archetype name="XML UI">'
                        b'<param id="637" value="0.5"/><param id="999001" value="2.5"/>'
                        b'<texture te="3" uuid="00000000-0000-4000-8000-000000000000"/>'
                        b'</archetype></linden_genepool>')
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "shape.xml")
            original_export = os.path.join(folder, "original.xml")
            current_export = os.path.join(folder, "current.xml")
            with open(source, "wb") as stream:
                stream.write(source_bytes)
            with patch("aurora_standalone.qt_app.QFileDialog.getOpenFileName",
                       return_value=(source, "")), \
                 patch("aurora_standalone.qt_app.QMessageBox.question",
                       return_value=QMessageBox.StandardButton.Apply):
                self.window.import_avatar_shape_xml()
            rig = self.window.scene.skeletons[self.rig_id]
            parsed = parse_shape_xml(source_bytes)
            self.assertEqual(parsed["values"], rig.avatar_shape_values)
            self.assertEqual(source_bytes, base64.b64decode(rig.avatar_shape_xml_source_b64))
            self.assertTrue(self.window.engine.undo())
            self.assertIsNone(self.window.scene.skeletons[self.rig_id].avatar_shape_xml_source_b64)
            self.assertTrue(self.window.engine.redo())
            with patch("aurora_standalone.qt_app.QFileDialog.getSaveFileName",
                       return_value=(original_export, "")):
                self.window.export_original_avatar_shape_xml()
            with open(original_export, "rb") as stream:
                self.assertEqual(source_bytes, stream.read())
            with patch("aurora_standalone.qt_app.QFileDialog.getSaveFileName",
                       return_value=(current_export, "")):
                self.window.export_current_avatar_shape_xml()
            with open(current_export, "rb") as stream:
                exported = parse_shape_xml(stream.read())
            self.assertEqual(parsed["values"], exported["values"])
            self.assertEqual(parsed["textures"], exported["textures"])


if __name__ == "__main__":
    unittest.main()
