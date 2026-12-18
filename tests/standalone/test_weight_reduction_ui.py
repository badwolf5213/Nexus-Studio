# SPDX-License-Identifier: GPL-2.0-or-later
"""Offscreen UI regression for explicit export-only skin conversion approval."""

from __future__ import annotations

import importlib.util
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from aurora_standalone.scene import Scene
from aurora_standalone.weight_reduction import analyze_weight_reduction


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "standalone Qt dependencies are not installed")
class WeightReductionExportUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from PySide6.QtCore import QSettings
        from aurora_standalone.qt_app import AuroraMainWindow
        self.settings_dir = tempfile.TemporaryDirectory()
        settings = QSettings(os.path.join(self.settings_dir.name, "weight-export.ini"),
                             QSettings.Format.IniFormat)
        with patch("aurora_standalone.qt_app.QSettings", return_value=settings):
            self.window = AuroraMainWindow()
        mesh = self.window.scene.add_box("Preview garment", (1, 1, 1))
        rig = self.window.scene.create_classic_avatar_skeleton("Preview rig")
        first, second, third, fourth, fifth = rig.bones[:5]
        self.window.scene.bind_mesh(mesh.id, rig.id)
        mesh.skin_binding.weights = [
            {first.id: .4, second.id: .3, third.id: .2, fourth.id: .08, fifth.id: .02}
            for _ in mesh.mesh.vertices
        ]
        self.window.scene.validate()
        self.mesh_id = mesh.id

    def tearDown(self):
        self.window.close()
        self.settings_dir.cleanup()

    def _preview_worker(self):
        fingerprint = self.window._scene_export_fingerprint(self.window.scene.to_dict())
        worker = SimpleNamespace(
            target="temporary.dae", target_profile="sl_fitted", object_ids=(self.mesh_id,),
            scene_fingerprint=fingerprint,
        )
        self.window._weight_preview_worker = worker
        self.window._weight_preview_progress_dialog = None
        report = analyze_weight_reduction(self.window.scene, (self.mesh_id,))
        return worker, report

    def test_creator_must_explicitly_approve_before_export_snapshot_starts(self):
        from PySide6.QtWidgets import QMessageBox
        worker, report = self._preview_worker()
        with patch("aurora_standalone.qt_app.QMessageBox.exec",
                   return_value=QMessageBox.StandardButton.Yes), \
                patch.object(self.window, "_start_model_export") as start_export:
            self.window._weight_reduction_preview_completed(worker, report, None, False)
        start_export.assert_called_once_with(
            "dae", worker.target, worker.object_ids, "sl_fitted", weight_report=report
        )

    def test_declining_conversion_does_not_start_export(self):
        from PySide6.QtWidgets import QMessageBox
        worker, report = self._preview_worker()
        with patch("aurora_standalone.qt_app.QMessageBox.exec",
                   return_value=QMessageBox.StandardButton.Cancel), \
                patch.object(self.window, "_start_model_export") as start_export:
            self.window._weight_reduction_preview_completed(worker, report, None, False)
        start_export.assert_not_called()


if __name__ == "__main__":
    unittest.main()
