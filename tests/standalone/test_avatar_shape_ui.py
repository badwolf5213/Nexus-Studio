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
        before = list(self.window.scene.objects[self.mesh_id].mesh.vertices)
        self.window.avatar_shape_value.setValue(1.0)
        self.assertNotEqual(before, self.window.scene.objects[self.mesh_id].mesh.vertices)
        self.assertEqual({"34": 1.0}, self.window.scene.skeletons[self.rig_id].avatar_shape_values)
        self.assertTrue(self.window.engine.undo())
        self.assertEqual(before, self.window.scene.objects[self.mesh_id].mesh.vertices)
        self.assertTrue(self.window.engine.redo())
        self.assertEqual({"34": 1.0}, self.window.scene.skeletons[self.rig_id].avatar_shape_values)
        self.assertIn("surface morph targets and parameter-driver dependencies are not bundled or evaluated",
                      self.window.avatar_shape_status.text().lower())
        self.assertIn("(-0.7 to 1.5)", self.window.avatar_shape_default_label.text())


if __name__ == "__main__":
    unittest.main()
