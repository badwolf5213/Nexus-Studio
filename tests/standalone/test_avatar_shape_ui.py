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
        from nexus_studio.qt_app import NexusMainWindow
        self.settings_dir = tempfile.TemporaryDirectory()
        settings = QSettings(os.path.join(self.settings_dir.name, "shape.ini"), QSettings.Format.IniFormat)
        with patch("nexus_studio.qt_app.QSettings", return_value=settings):
            self.window = NexusMainWindow()
        self.window._confirm_discard = lambda: True
        self.mesh = self.window.scene.add_box("Avatar", (1, 1, 1))
        bone = self.window.scene.add_bone(
            self.window.scene.create_skeleton("temporary").id,
            "mPelvis", (0, 0, 0), (0, 0, 1), None,
        )
        rig = next(rig for rig in self.window.scene.skeletons.values() if bone in rig.bones)
        self.window.scene.bind_mesh(self.mesh.id, rig.id)
        self.window.scene.set_vertex_weight(self.mesh.id, list(range(len(self.mesh.mesh.vertices))), bone.id, 1.0)
        self.window.engine = __import__("nexus_studio.operations", fromlist=["OperationEngine"]).OperationEngine(
            self.window.scene
        )
        self.window._refresh_rig_controls()
        self.window.rig_skeleton_combo.setCurrentIndex(self.window.rig_skeleton_combo.findData(rig.id))
        self.mesh_id, self.rig_id = self.mesh.id, rig.id

    def tearDown(self):
        self.window.close()
        self.settings_dir.cleanup()

    def _open_every_section(self):
        from nexus_studio.qt_app import CollapsibleSection
        for section in self.window.command_tabs.findChildren(CollapsibleSection):
            section.toggle.setChecked(True)

    def test_every_command_tab_uses_sections_that_open_and_close(self):
        from PySide6.QtWidgets import QGroupBox
        from nexus_studio.qt_app import CollapsibleSection
        self.window.show()
        self.window.scene.set_active(self.mesh_id)  # Modify shows its boxes only for a selected object
        self.window.refresh_scene()
        tabs = self.window.command_tabs
        for index in range(tabs.count()):
            tabs.setCurrentIndex(index)
            self.app.processEvents()
            sections = [section for section in tabs.widget(index).findChildren(CollapsibleSection)
                        if section.isVisibleTo(tabs.widget(index))]  # Modify hides what does not fit
            with self.subTest(tab=tabs.tabText(index)):
                self.assertGreaterEqual(len(sections), 2)
                self.assertTrue(sections[0].expanded)
                titles = [section.toggle.text() for section in sections]
                self.assertEqual(len(titles), len(set(titles)))
                self.assertNotIn("", titles)
                for group in tabs.widget(index).findChildren(QGroupBox):
                    self.assertTrue(any(section.isAncestorOf(group) for section in
                                        tabs.widget(index).findChildren(CollapsibleSection)), group.title())
                for section in sections:
                    before = section.expanded
                    self.assertEqual(before, section.content.isVisible())
                    section.toggle.click()
                    self.assertEqual(not before, section.content.isVisible())
                    section.toggle.click()
                    self.assertEqual(before, section.content.isVisible())

    def test_escape_closes_reference_preview_from_the_panel(self):
        self._open_every_section()
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        self.window.show()
        self.window.activateWindow()
        self.window.command_tabs.setCurrentIndex(self.window.command_tabs.count() - 1)
        self.app.processEvents()
        self.assertFalse(self.window.viewer_reference_preview_escape.isEnabled())
        for floating in (False, True):
            with self.subTest(floating=floating):
                self.window.command_dock.setFloating(floating)
                self.app.processEvents()
                self.assertTrue(self.window.open_viewer_morph_reference_preview())
                focus = self.window.viewer_reference_morph_weight
                focus.window().activateWindow()
                focus.setFocus()
                self.app.processEvents()
                QTest.keyClick(focus, Qt.Key.Key_Escape)
                self.assertIsNone(self.window._viewer_morph_reference_preview)
                self.assertFalse(self.window.viewer_reference_preview_escape.isEnabled())

    def test_panel_buttons_are_not_cut_off_at_the_usual_width(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QAbstractButton
        window = self.window
        # Offscreen fallback fonts can be much wider than the desktop font, so
        # scale the usual 490 px panel (where this label needs 82 px) to match,
        # with some slack because their proportions differ.
        advance = window.dimensions_label.fontMetrics().horizontalAdvance("Dimensions (m)")
        width = round(490 * max(1.0, 1.15 * advance / 82))
        window.resize(width + 1500, 1030)
        window.show()
        window.resizeDocks([window.command_dock], [width], Qt.Orientation.Horizontal)
        self._open_every_section()
        tabs = window.command_tabs
        for index in range(tabs.count()):
            tabs.setCurrentIndex(index)
            self.app.processEvents()
            for button in tabs.widget(index).findChildren(QAbstractButton):
                if button.text() and button.isVisible():
                    with self.subTest(tab=tabs.tabText(index), button=button.text()):
                        self.assertGreaterEqual(button.width(), button.sizeHint().width())

    def test_panel_labels_are_not_cut_off(self):
        from PySide6.QtCore import Qt
        self.window.resize(1920, 1030)
        self.window.show()
        self._open_every_section()
        tabs = self.window.command_tabs
        for width in (320, 400, 490, 840):
            self.window.resizeDocks([self.window.command_dock], [width], Qt.Orientation.Horizontal)
            tabs.setCurrentIndex(0)
            self.app.processEvents()
            label = self.window.dimensions_label
            with self.subTest(width=width, label=label.text()):
                self.assertGreaterEqual(
                    label.width(), label.fontMetrics().horizontalAdvance(label.text()))
            tabs.setCurrentIndex(tabs.count() - 1)
            self.app.processEvents()
            for control in (*self.window.viewer_reference_assembly_visibility_controls.values(),
                            *self.window.viewer_reference_eye_visibility_controls.values()):
                with self.subTest(width=width, label=control.text()):
                    self.assertGreaterEqual(control.width(), control.sizeHint().width())

    def test_shape_category_parameter_slider_and_undo(self):
        from nexus_studio.avatar_shape import parameter_map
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
        self.assertIn("surface morph and appearance effects are not applied to imported meshes",
                      self.window.avatar_shape_parameter_status.text().lower())
        self.assertIn("(-0.7 to 1.5)", self.window.avatar_shape_default_label.text())

    def test_collision_baseline_review_requires_visible_creator_approval(self):
        from unittest.mock import patch
        from PySide6.QtWidgets import QMessageBox
        from nexus_studio.viewer_collision_baselines import collision_baseline_status

        rig = self.window.scene.skeletons[self.rig_id]
        self.window.scene.add_bone(rig.id, "BELLY", (0, 0, 0), (0, 0, 1),
                                   rig.bones[0].id)
        self.window._refresh_avatar_shape_controls()
        self.assertIn("ambiguous", self.window.avatar_collision_baseline_status.text())
        self.assertTrue(self.window.approve_collision_baseline_button.isEnabled())
        weights_before = [dict(row) for row in self.window.scene.objects[self.mesh_id].skin_binding.weights]
        transforms_before = [(bone.rest_matrix, bone.inverse_bind_matrix) for bone in rig.bones]
        with patch("nexus_studio.qt_app.QMessageBox.question",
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

    def test_viewer_reference_preview_does_not_change_scene_or_saved_project(self):
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest
        from nexus_studio.scene_project import load_scene_project, save_scene_project

        before_scene = self.window.scene.to_dict()
        before_layout = self.window.layout.to_dict()
        before_dirty = self.window.dirty
        self.window.viewer_reference_morph_weight.setValue(0.5)
        self.assertTrue(self.window.open_viewer_morph_reference_preview())
        self.assertIsNotNone(self.window._viewer_morph_reference_preview)
        self.assertIn("REFERENCE ONLY", self.window.viewer_reference_preview_status.text())
        self.assertEqual(before_scene, self.window.scene.to_dict())
        self.assertEqual(before_layout, self.window.layout.to_dict())
        self.assertEqual(before_dirty, self.window.dirty)

        attached_index = self.window.viewer_reference_morph_selector.findData("22")
        self.assertGreaterEqual(attached_index, 0)
        self.window.viewer_reference_morph_selector.setCurrentIndex(attached_index)
        self.assertEqual("Attached_Earlobes",
                         self.window._viewer_morph_reference_preview.parameter_name)
        self.assertEqual("22", self.window._viewer_morph_reference_preview.parameter_id)
        self.window.viewer_reference_morph_weight.setValue(0.5)
        self.assertEqual(0.5, self.window._viewer_morph_reference_preview.weight)
        self.assertIn("Attached_Earlobes (ID 22) weight 0.5",
                      self.window.viewer_reference_preview_status.text())
        big_brow_index = self.window.viewer_reference_morph_selector.findData("20001")
        self.window.viewer_reference_morph_selector.setCurrentIndex(big_brow_index)
        self.assertEqual("Big_Brow", self.window._viewer_morph_reference_preview.parameter_name)
        self.window.viewer_reference_morph_weight.setValue(0.5)
        hair_mesh_index = self.window.viewer_reference_mesh_selector.findData("avatar_hair.llm")
        self.assertGreaterEqual(hair_mesh_index, 0)
        self.window.viewer_reference_mesh_selector.setCurrentIndex(hair_mesh_index)
        self.assertEqual("avatar_hair.llm", self.window._viewer_morph_reference_preview.mesh_name)
        hair_volume_index = self.window.viewer_reference_morph_selector.findData("180")
        self.assertGreaterEqual(hair_volume_index, 0)
        self.window.viewer_reference_morph_selector.setCurrentIndex(hair_volume_index)
        self.window.viewer_reference_morph_weight.setValue(0.5)
        self.assertEqual("Hair_Volume", self.window._viewer_morph_reference_preview.parameter_name)
        self.assertIn("avatar_hair.llm", self.window.viewer_reference_preview_status.text())
        self.window.viewer_reference_mesh_selector.setCurrentIndex(
            self.window.viewer_reference_mesh_selector.findData("avatar_head.llm")
        )
        self.assertEqual("avatar_head.llm", self.window._viewer_morph_reference_preview.mesh_name)
        self.assertEqual(before_scene, self.window.scene.to_dict())
        self.assertEqual(before_layout, self.window.layout.to_dict())
        self.assertEqual(before_dirty, self.window.dirty)

        canvas = next(iter(self.window._canvases.values()))
        reference_camera = self.window._viewer_reference_viewport(canvas.state.viewport_id)
        self.assertIsNotNone(reference_camera)
        before_reference_camera = reference_camera.to_dict()
        canvas._pan(12.0, -8.0, state=reference_camera)
        self.assertNotEqual(before_reference_camera, reference_camera.to_dict())
        self.assertEqual(before_layout, self.window.layout.to_dict())
        self.assertEqual(before_dirty, self.window.dirty)

        QTest.mousePress(canvas, Qt.MouseButton.MiddleButton, pos=QPoint(70, 70))
        QTest.mouseMove(canvas, QPoint(92, 84), delay=10)
        QTest.mouseRelease(canvas, Qt.MouseButton.MiddleButton, pos=QPoint(92, 84))
        self.assertNotEqual(before_reference_camera, reference_camera.to_dict())
        self.assertEqual(before_layout, self.window.layout.to_dict())

        perspective_canvas = next(
            item for item in self.window._canvases.values()
            if item.state.view_type == "perspective"
        )
        perspective_camera = self.window._viewer_reference_viewport(
            perspective_canvas.state.viewport_id
        )
        before_orbit = perspective_camera.to_dict()
        QTest.mousePress(perspective_canvas, Qt.MouseButton.RightButton, pos=QPoint(70, 70))
        QTest.mouseMove(perspective_canvas, QPoint(92, 84), delay=10)
        QTest.mouseRelease(perspective_canvas, Qt.MouseButton.RightButton, pos=QPoint(92, 84))
        self.assertNotEqual(before_orbit["orbit_degrees"], perspective_camera.to_dict()["orbit_degrees"])
        self.assertEqual(before_layout, self.window.layout.to_dict())

        QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=QPoint(70, 70))
        QTest.mouseMove(canvas, QPoint(92, 84), delay=10)
        QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=QPoint(92, 84))
        self.assertEqual(before_scene, self.window.scene.to_dict())
        self.assertEqual(before_layout, self.window.layout.to_dict())
        self.assertEqual(before_dirty, self.window.dirty)

        with tempfile.TemporaryDirectory() as directory:
            baseline_path = os.path.join(directory, "baseline.nexus")
            preview_path = os.path.join(directory, "preview.nexus")
            save_scene_project(baseline_path, name="baseline", scene=self.window.scene,
                               project_id=str(uuid.uuid4()),
                               viewport_layout=self.window.layout)
            self.window.viewer_reference_morph_weight.setValue(0.75)
            save_scene_project(preview_path, name="preview", scene=self.window.scene,
                               project_id=str(uuid.uuid4()),
                               viewport_layout=self.window.layout)
            baseline = load_scene_project(baseline_path)
            saved_during_preview = load_scene_project(preview_path)
            self.assertEqual(baseline.scene.to_dict(), saved_during_preview.scene.to_dict())
            self.assertEqual(baseline.viewport_layout.to_dict(),
                             saved_during_preview.viewport_layout.to_dict())

        QTest.mouseClick(self.window.viewer_reference_preview_close_button,
                         Qt.MouseButton.LeftButton)
        self.assertIsNone(self.window._viewer_morph_reference_preview)
        self.assertEqual({}, self.window._viewer_morph_reference_viewports)
        self.assertEqual(before_scene, self.window.scene.to_dict())
        self.assertEqual(before_layout, self.window.layout.to_dict())
        self.assertEqual(before_dirty, self.window.dirty)

    def test_neutral_skin_palette_is_temporary_for_each_eligible_reference_lod(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from nexus_studio.scene_project import load_scene_project, save_scene_project
        from nexus_studio.viewer_skinning import SKINNED_REFERENCE_PREVIEW_MESHES

        before_scene = self.window.scene.to_dict()
        before_layout = self.window.layout.to_dict()
        before_dirty = self.window.dirty
        self.assertTrue(self.window.viewer_reference_skin_neutral.isEnabled())
        self.assertFalse(self.window.viewer_reference_skin_neutral.isChecked())
        self.assertTrue(self.window.open_viewer_morph_reference_preview())
        self.assertEqual("raw", self.window._viewer_morph_reference_preview.skin_mode)

        self.window.viewer_reference_skin_neutral.setChecked(True)
        preview = self.window._viewer_morph_reference_preview
        self.assertEqual("viewer_neutral_palette", preview.skin_mode)
        self.assertIn("avatar-local space", self.window.viewer_reference_preview_status.text())
        self.assertIn("weighted draw path does not apply mesh-header transforms",
                      self.window.viewer_reference_preview_status.text())
        self.assertEqual(before_scene, self.window.scene.to_dict())
        self.assertEqual(before_layout, self.window.layout.to_dict())
        self.assertEqual(before_dirty, self.window.dirty)

        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "neutral-skin-preview.nexus")
            save_scene_project(path, name="neutral-skin-preview", scene=self.window.scene,
                               project_id=str(uuid.uuid4()), viewport_layout=self.window.layout)
            saved = load_scene_project(path)
            self.assertEqual(before_scene, saved.scene.to_dict())
            self.assertEqual(before_layout, saved.viewport_layout.to_dict())

        QTest.keyClick(next(iter(self.window._canvases.values())), Qt.Key.Key_Escape)
        self.assertIsNone(self.window._viewer_morph_reference_preview)
        self.assertEqual({}, self.window._viewer_morph_reference_viewports)
        self.window.viewer_reference_skin_neutral.setChecked(False)
        self.assertTrue(self.window.open_viewer_morph_reference_preview())
        self.assertEqual("raw", self.window._viewer_morph_reference_preview.skin_mode)

        for mesh_name in SKINNED_REFERENCE_PREVIEW_MESHES:
            index = self.window.viewer_reference_mesh_selector.findData(mesh_name)
            self.assertGreaterEqual(index, 0)
            self.window.viewer_reference_mesh_selector.setCurrentIndex(index)
            self.assertTrue(self.window.viewer_reference_skin_neutral.isEnabled())
            self.window.viewer_reference_skin_neutral.setChecked(True)
            self.assertEqual(mesh_name, self.window._viewer_morph_reference_preview.mesh_name)
            self.assertEqual("viewer_neutral_palette",
                             self.window._viewer_morph_reference_preview.skin_mode)
            self.window.viewer_reference_skin_neutral.setChecked(False)
            self.assertEqual("raw", self.window._viewer_morph_reference_preview.skin_mode)

        self.window.viewer_reference_mesh_selector.setCurrentIndex(
            self.window.viewer_reference_mesh_selector.findData("avatar_eye.llm")
        )
        self.assertFalse(self.window.viewer_reference_skin_neutral.isChecked())
        self.assertFalse(self.window.viewer_reference_skin_neutral.isEnabled())
        self.assertEqual("raw", self.window._viewer_morph_reference_preview.skin_mode)

        QTest.keyClick(next(iter(self.window._canvases.values())), Qt.Key.Key_Escape)
        self.assertIsNone(self.window._viewer_morph_reference_preview)
        self.assertEqual({}, self.window._viewer_morph_reference_viewports)
        self.assertEqual(before_scene, self.window.scene.to_dict())
        self.assertEqual(before_layout, self.window.layout.to_dict())
        self.assertEqual(before_dirty, self.window.dirty)

        from nexus_studio.scene import Scene
        self.window.viewer_reference_mesh_selector.setCurrentIndex(
            self.window.viewer_reference_mesh_selector.findData("avatar_head.llm")
        )
        self.assertTrue(self.window.viewer_reference_skin_neutral.isEnabled())
        self.window.viewer_reference_skin_neutral.setChecked(True)
        self.assertTrue(self.window.open_viewer_morph_reference_preview())
        self.assertEqual("viewer_neutral_palette", self.window._viewer_morph_reference_preview.skin_mode)
        replacement = Scene()
        replacement.add_box("Replacement", (1.0, 1.0, 1.0))
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "replacement.nexus")
            save_scene_project(path, name="replacement", scene=replacement,
                               project_id=str(uuid.uuid4()))
            expected = load_scene_project(path).scene.to_dict()
            canvas = next(iter(self.window._canvases.values()))
            canvas._frame = object()
            self.assertTrue(self.window._open_project_path(path, add_recent=False))
        self.assertIsNone(self.window._viewer_morph_reference_preview)
        self.assertEqual({}, self.window._viewer_morph_reference_viewports)
        self.assertIsNone(canvas._frame)
        self.assertEqual(expected, self.window.scene.to_dict())
        self.assertFalse(self.window.dirty)

    def test_escape_cancels_reference_preview_and_clears_temporary_state(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest

        before_scene = self.window.scene.to_dict()
        before_layout = self.window.layout.to_dict()
        lod_index = self.window.viewer_reference_mesh_selector.findData("avatar_head_1.llm")
        self.assertGreaterEqual(lod_index, 0)
        self.window.viewer_reference_mesh_selector.setCurrentIndex(lod_index)
        self.assertTrue(self.window.open_viewer_morph_reference_preview())
        self.assertEqual("avatar_head_1.llm", self.window._viewer_morph_reference_preview.mesh_name)
        self.assertTrue(self.window._viewer_morph_reference_viewports)
        canvas = next(iter(self.window._canvases.values()))
        QTest.keyClick(canvas, Qt.Key.Key_Escape)
        self.assertIsNone(self.window._viewer_morph_reference_preview)
        self.assertEqual({}, self.window._viewer_morph_reference_viewports)
        self.assertEqual(before_scene, self.window.scene.to_dict())
        self.assertEqual(before_layout, self.window.layout.to_dict())
        self.assertFalse(self.window.dirty)

    def test_project_switch_clears_viewer_reference_preview_without_importing_it(self):
        from nexus_studio.scene import Scene
        from nexus_studio.scene_project import load_scene_project, save_scene_project

        replacement = Scene()
        replacement.add_box("Replacement scene", (2.0, 1.0, 1.0))
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "replacement.nexus")
            save_scene_project(path, name="replacement", scene=replacement,
                               project_id=str(uuid.uuid4()))
            expected_scene = load_scene_project(path).scene.to_dict()
            lod_index = self.window.viewer_reference_mesh_selector.findData("avatar_upper_body_3.llm")
            self.assertGreaterEqual(lod_index, 0)
            self.window.viewer_reference_mesh_selector.setCurrentIndex(lod_index)
            self.window.viewer_reference_morph_weight.setValue(0.5)
            self.assertTrue(self.window.open_viewer_morph_reference_preview())
            self.assertEqual("avatar_upper_body_3.llm",
                             self.window._viewer_morph_reference_preview.mesh_name)
            self.assertTrue(self.window.viewer_reference_skin_neutral.isEnabled())
            self.window.viewer_reference_skin_neutral.setChecked(True)
            self.assertEqual("viewer_neutral_palette",
                             self.window._viewer_morph_reference_preview.skin_mode)
            self.window.viewer_reference_extra_morph_add.click()
            self.assertTrue(self.window._viewer_reference_extra_morph_weights)
            canvas = next(iter(self.window._canvases.values()))
            canvas._frame = object()
            self.assertTrue(self.window._open_project_path(path, add_recent=False))
        self.assertIsNone(self.window._viewer_morph_reference_preview)
        self.assertEqual({}, self.window._viewer_morph_reference_viewports)
        self.assertEqual({}, self.window._viewer_reference_extra_morph_weights)
        self.assertEqual(0, self.window.viewer_reference_extra_morph_table.rowCount())
        self.assertIsNone(canvas._frame)
        self.assertEqual(expected_scene, self.window.scene.to_dict())
        self.assertFalse(self.window.dirty)

    def test_assembled_reference_preview_visibility_lod_and_lifecycle(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from unittest.mock import patch
        from nexus_studio.scene import Scene
        from nexus_studio.scene_project import load_scene_project, save_scene_project
        from nexus_studio.viewer_morphs import ViewerReferenceAssemblyPreview

        before_scene = self.window.scene.to_dict()
        before_layout = self.window.layout.to_dict()
        before_dirty = self.window.dirty
        with tempfile.TemporaryDirectory() as directory:
            saved_before_path = os.path.join(directory, "before.nexus")
            saved_during_path = os.path.join(directory, "during.nexus")
            save_scene_project(saved_before_path, name="before assembly", scene=self.window.scene,
                               project_id=str(uuid.uuid4()), viewport_layout=self.window.layout)
            self.window.viewer_reference_assembly_enabled.setChecked(True)
            self.window.viewer_reference_skin_neutral.setChecked(True)
            self.window.viewer_reference_assembly_visibility_controls[
                "avatar_hair.llm"
            ].setChecked(False)
            self.assertTrue(self.window.open_viewer_morph_reference_preview())
            preview = self.window._viewer_morph_reference_preview
            self.assertIsInstance(preview, ViewerReferenceAssemblyPreview)
            self.assertEqual(0, preview.lod)
            self.assertNotIn("avatar_hair.llm", tuple(part.mesh_name for part in preview.parts))
            self.assertEqual({"eye_left", "eye_right"},
                             {part.instance_name for part in preview.parts
                              if part.instance_name is not None})
            weighted = tuple(part for part in preview.parts if part.instance_name is None)
            self.assertTrue(all(part.skin_mode == "viewer_neutral_palette" for part in weighted))
            self.assertEqual(7, len(preview.parts))
            self.window.viewer_reference_eye_visibility_controls["left"].setChecked(False)
            preview = self.window._viewer_morph_reference_preview
            self.assertEqual({"eye_right"}, {part.instance_name for part in preview.parts
                                             if part.instance_name is not None})
            self.window.viewer_reference_eye_visibility_controls["left"].setChecked(True)
            self.window.viewer_reference_assembly_visibility_controls[
                "avatar_skirt.llm"
            ].setChecked(False)
            self.assertEqual(6, len(self.window._viewer_morph_reference_preview.parts))
            self.window.viewer_reference_assembly_visibility_controls[
                "avatar_skirt.llm"
            ].setChecked(True)
            self.assertEqual(7, len(self.window._viewer_morph_reference_preview.parts))
            self.assertIn("assembled Viewer LOD 0",
                          self.window.viewer_reference_preview_status.text())
            self.assertEqual(before_scene, self.window.scene.to_dict())
            self.assertEqual(before_layout, self.window.layout.to_dict())
            self.assertEqual(before_dirty, self.window.dirty)

            lod_index = self.window.viewer_reference_mesh_selector.findData("avatar_head_2.llm")
            self.window.viewer_reference_mesh_selector.setCurrentIndex(lod_index)
            preview = self.window._viewer_morph_reference_preview
            self.assertEqual(2, preview.lod)
            self.assertFalse(self.window.viewer_reference_assembly_visibility_controls[
                "avatar_eyelashes.llm"
            ].isEnabled())
            self.assertFalse(self.window.viewer_reference_eye_visibility_controls["left"].isEnabled())
            self.assertTrue(all(part.instance_name is None for part in preview.parts))
            self.assertEqual(4, len(preview.parts))

            save_scene_project(saved_during_path, name="during assembly", scene=self.window.scene,
                               project_id=str(uuid.uuid4()), viewport_layout=self.window.layout)
            saved_before = load_scene_project(saved_before_path)
            saved_during = load_scene_project(saved_during_path)
            self.assertEqual(saved_before.scene.to_dict(), saved_during.scene.to_dict())
            self.assertEqual(saved_before.viewport_layout.to_dict(),
                             saved_during.viewport_layout.to_dict())

            canvas = next(iter(self.window._canvases.values()))
            QTest.keyClick(canvas, Qt.Key.Key_Escape)
            self.assertIsNone(self.window._viewer_morph_reference_preview)
            self.assertEqual({}, self.window._viewer_morph_reference_viewports)
            self.assertFalse(self.window.viewer_reference_assembly_enabled.isChecked())
            self.assertEqual(before_scene, self.window.scene.to_dict())
            self.assertEqual(before_layout, self.window.layout.to_dict())
            self.assertEqual(before_dirty, self.window.dirty)

            replacement = Scene()
            replacement.add_box("replacement", (1, 2, 1))
            replacement_path = os.path.join(directory, "replacement.nexus")
            save_scene_project(replacement_path, name="replacement", scene=replacement,
                               project_id=str(uuid.uuid4()))
            self.window.viewer_reference_assembly_enabled.setChecked(True)
            self.assertTrue(self.window.open_viewer_morph_reference_preview())
            replacement_expected = load_scene_project(replacement_path).scene.to_dict()
            self.assertTrue(self.window._open_project_path(replacement_path, add_recent=False))
            self.assertIsNone(self.window._viewer_morph_reference_preview)
            self.assertEqual({}, self.window._viewer_morph_reference_viewports)
            self.assertEqual(replacement_expected, self.window.scene.to_dict())
            self.assertFalse(self.window.dirty)

        canvas = next(iter(self.window._canvases.values()))
        canvas._frame = object()
        self.window.viewer_reference_assembly_enabled.setChecked(True)
        with patch("nexus_studio.qt_app.build_viewer_reference_assembly_preview",
                   side_effect=ValueError("assembly fixture failure")):
            self.assertFalse(self.window.open_viewer_morph_reference_preview())
        self.assertIsNone(self.window._viewer_morph_reference_preview)
        self.assertEqual({}, self.window._viewer_morph_reference_viewports)
        self.assertIsNone(canvas._frame)
        self.assertFalse(self.window.viewer_reference_assembly_enabled.isChecked())
        self.assertFalse(self.window.dirty)

        self.window.viewer_reference_assembly_enabled.setChecked(True)
        self.assertTrue(self.window.open_viewer_morph_reference_preview())
        stale_frame = object()
        canvas._frame = stale_frame
        with patch("nexus_studio.qt_app.project_reference_surfaces",
                   side_effect=RuntimeError("assembly render fixture failure")):
            canvas.paintGL()
        self.assertIsNone(self.window._viewer_morph_reference_preview)
        self.assertEqual({}, self.window._viewer_morph_reference_viewports)
        self.assertFalse(self.window.viewer_reference_assembly_enabled.isChecked())
        self.assertIsNot(canvas._frame, stale_frame)
        self.assertFalse(self.window.dirty)

    def test_lod1_reference_preview_morph_is_temporary_and_saves_no_lod_data(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from nexus_studio.scene_project import load_scene_project, save_scene_project

        before_scene = self.window.scene.to_dict()
        before_layout = self.window.layout.to_dict()
        before_dirty = self.window.dirty
        lod_index = self.window.viewer_reference_mesh_selector.findData("avatar_head_1.llm")
        self.assertGreaterEqual(lod_index, 0)
        self.window.viewer_reference_mesh_selector.setCurrentIndex(lod_index)
        brow_index = self.window.viewer_reference_morph_selector.findData("20001")
        self.assertGreaterEqual(brow_index, 0)
        self.window.viewer_reference_morph_selector.setCurrentIndex(brow_index)
        self.window.viewer_reference_morph_weight.setValue(0.5)
        self.assertTrue(self.window.open_viewer_morph_reference_preview())
        preview = self.window._viewer_morph_reference_preview
        self.assertEqual("avatar_head_1.llm", preview.mesh_name)
        self.assertEqual("Big_Brow", preview.parameter_name)
        self.assertEqual("20001", preview.parameter_id)
        self.assertEqual(1290, len(preview.faces))
        self.assertEqual(before_scene, self.window.scene.to_dict())
        self.assertEqual(before_layout, self.window.layout.to_dict())
        self.assertEqual(before_dirty, self.window.dirty)

        with tempfile.TemporaryDirectory() as directory:
            baseline_path = os.path.join(directory, "baseline.nexus")
            preview_path = os.path.join(directory, "lod-preview.nexus")
            save_scene_project(baseline_path, name="baseline", scene=self.window.scene,
                               project_id=str(uuid.uuid4()), viewport_layout=self.window.layout)
            save_scene_project(preview_path, name="lod preview", scene=self.window.scene,
                               project_id=str(uuid.uuid4()), viewport_layout=self.window.layout)
            baseline = load_scene_project(baseline_path)
            saved = load_scene_project(preview_path)
            self.assertEqual(baseline.scene.to_dict(), saved.scene.to_dict())
            self.assertEqual(baseline.viewport_layout.to_dict(), saved.viewport_layout.to_dict())

        QTest.keyClick(next(iter(self.window._canvases.values())), Qt.Key.Key_Escape)
        self.assertIsNone(self.window._viewer_morph_reference_preview)
        self.assertEqual({}, self.window._viewer_morph_reference_viewports)
        self.assertEqual(before_scene, self.window.scene.to_dict())
        self.assertEqual(before_layout, self.window.layout.to_dict())
        self.assertEqual(before_dirty, self.window.dirty)

    def test_reference_preview_build_error_clears_render_state_without_dirtying_project(self):
        from unittest.mock import patch

        before = self.window.scene.to_dict()
        canvas = next(iter(self.window._canvases.values()))
        canvas._frame = object()
        with patch("nexus_studio.qt_app.build_viewer_reference_preview",
                   side_effect=ValueError("fixture parse error")):
            self.assertFalse(self.window.open_viewer_morph_reference_preview())
        self.assertIsNone(self.window._viewer_morph_reference_preview)
        self.assertEqual({}, self.window._viewer_morph_reference_viewports)
        self.assertIsNone(canvas._frame)
        self.assertEqual(before, self.window.scene.to_dict())
        self.assertFalse(self.window.dirty)

    def test_multiple_reference_morph_targets_have_independent_weights_and_cleanup(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest

        before_scene = self.window.scene.to_dict()
        before_layout = self.window.layout.to_dict()
        before_dirty = self.window.dirty
        self.window.viewer_reference_morph_weight.setValue(0.25)
        self.assertTrue(self.window.open_viewer_morph_reference_preview())
        self.assertEqual(("20001",), tuple(
            parameter_id for parameter_id, _name, _weight
            in self.window._viewer_morph_reference_preview.morph_parameters
        ))

        extra_index = self.window.viewer_reference_extra_morph_selector.findData("872")
        self.assertGreaterEqual(extra_index, 0)
        self.window.viewer_reference_extra_morph_selector.setCurrentIndex(extra_index)
        self.window.viewer_reference_extra_morph_add.click()
        preview = self.window._viewer_morph_reference_preview
        self.assertEqual(("20001", "872"), tuple(
            parameter_id for parameter_id, _name, _weight in preview.morph_parameters
        ))
        extra_weight = self.window.viewer_reference_extra_morph_table.cellWidget(0, 1)
        self.assertIsNotNone(extra_weight)
        extra_weight.setValue(0.45)
        preview = self.window._viewer_morph_reference_preview
        self.assertEqual(0.45, preview.morph_parameters[1][2])
        self.assertIn("Big_Brow (ID 20001) weight 0.25", self.window.viewer_reference_preview_status.text())
        self.assertIn("Arced_Eyebrows (ID 872) weight 0.45", self.window.viewer_reference_preview_status.text())
        self.assertEqual(before_scene, self.window.scene.to_dict())
        self.assertEqual(before_layout, self.window.layout.to_dict())
        self.assertEqual(before_dirty, self.window.dirty)

        self.window.viewer_reference_extra_morph_table.selectRow(0)
        self.window.viewer_reference_extra_morph_remove.click()
        self.assertEqual(("20001",), tuple(
            parameter_id for parameter_id, _name, _weight
            in self.window._viewer_morph_reference_preview.morph_parameters
        ))
        QTest.keyClick(next(iter(self.window._canvases.values())), Qt.Key.Key_Escape)
        self.assertIsNone(self.window._viewer_morph_reference_preview)
        self.assertEqual({}, self.window._viewer_morph_reference_viewports)
        self.assertEqual({}, self.window._viewer_reference_extra_morph_weights)
        self.assertEqual(0, self.window.viewer_reference_extra_morph_table.rowCount())
        self.assertGreaterEqual(
            self.window.viewer_reference_extra_morph_selector.findData("872"), 0,
        )
        self.assertEqual(before_scene, self.window.scene.to_dict())
        self.assertEqual(before_layout, self.window.layout.to_dict())
        self.assertEqual(before_dirty, self.window.dirty)

    def test_reference_shape_drivers_compose_with_manual_morphs_without_project_changes(self):
        from nexus_studio.scene_project import save_scene_project

        rig = self.window.scene.skeletons[self.rig_id]
        rig.avatar_shape_values = {}
        rig.avatar_shape_sex = "female"
        self.window.viewer_reference_morph_selector.setCurrentIndex(
            self.window.viewer_reference_morph_selector.findData("22")
        )
        self.window.viewer_reference_morph_weight.setValue(0.25)
        self.assertFalse(self.window.viewer_reference_shape_drivers.isChecked())
        source_index = self.window.viewer_reference_driver_source_selector.findData("1")
        self.assertGreaterEqual(source_index, 0)
        self.window.viewer_reference_driver_source_selector.setCurrentIndex(source_index)
        self.assertEqual(-0.3, self.window.viewer_reference_driver_source_value.minimum())
        self.assertEqual(2.0, self.window.viewer_reference_driver_source_value.maximum())
        self.window.viewer_reference_driver_source_value.setValue(1.0)
        second_source_index = self.window.viewer_reference_driver_source_selector.findData("31")
        self.assertGreaterEqual(second_source_index, 0)
        self.window.viewer_reference_driver_source_selector.setCurrentIndex(second_source_index)
        self.assertEqual(0.0, self.window.viewer_reference_driver_source_value.minimum())
        self.assertEqual(2.0, self.window.viewer_reference_driver_source_value.maximum())
        self.window.viewer_reference_driver_source_value.setValue(1.0)
        self.assertEqual({"1": 1.0, "31": 1.0}, rig.avatar_shape_values)
        self.assertIn("Brow Size (ID 1) 1", self.window.viewer_reference_driver_source_status.text())
        self.assertIn("Eyebrow Arc (ID 31) 1", self.window.viewer_reference_driver_source_status.text())
        before_scene = self.window.scene.to_dict()
        before_layout = self.window.layout.to_dict()
        before_dirty = self.window.dirty
        with tempfile.TemporaryDirectory() as directory:
            source_path = os.path.join(directory, "source.nexus")
            save_scene_project(source_path, name="driver-preview", scene=self.window.scene,
                               viewport_layout=self.window.layout)
            with open(source_path, "rb") as stream:
                saved_before = stream.read()
            self.assertTrue(self.window.open_viewer_morph_reference_preview())
            raw_preview = self.window._viewer_morph_reference_preview
            self.assertEqual((), raw_preview.driver_morph_parameters)
            self.window.viewer_reference_shape_drivers.setChecked(True)
            driven_preview = self.window._viewer_morph_reference_preview
            self.assertEqual((("20001", "Big_Brow", 1.0),
                              ("872", "Arced_Eyebrows", 0.5)),
                             driven_preview.driver_morph_parameters)
            self.assertEqual((("22", "Attached_Earlobes", 0.25),
                              ("20001", "Big_Brow", 1.0),
                              ("872", "Arced_Eyebrows", 0.5)),
                             driven_preview.morph_parameters)
            self.assertNotEqual(raw_preview.positions, driven_preview.positions)
            self.assertIn("Shape drivers: Big_Brow (ID 20001) weight 1; "
                          "Arced_Eyebrows (ID 872) weight 0.5",
                          self.window.viewer_reference_preview_status.text())
            self.assertIn("unsupported/ambiguous IDs excluded: 30001, 30031",
                          self.window.viewer_reference_preview_status.text())
            self.window.viewer_reference_morph_selector.setCurrentIndex(
                self.window.viewer_reference_morph_selector.findData("20001")
            )
            self.window.viewer_reference_morph_weight.setValue(0.25)
            overridden = self.window._viewer_morph_reference_preview
            self.assertEqual((("872", "Arced_Eyebrows", 0.5),),
                             overridden.driver_morph_parameters)
            self.assertEqual(("20001", "Big_Brow", 0.25), overridden.morph_parameters[0])
            self.assertEqual(before_scene, self.window.scene.to_dict())
            self.assertEqual(before_layout, self.window.layout.to_dict())
            self.assertEqual(before_dirty, self.window.dirty)
            with open(source_path, "rb") as stream:
                self.assertEqual(saved_before, stream.read())
            self.window.undo()
            self.assertEqual({"1": 1.0}, self.window.scene.skeletons[self.rig_id].avatar_shape_values)
            self.assertEqual((), tuple(
                parameter_id for parameter_id, _name, _weight
                in self.window._viewer_morph_reference_preview.driver_morph_parameters
            ))
            self.window.redo()
            self.assertEqual({"1": 1.0, "31": 1.0},
                             self.window.scene.skeletons[self.rig_id].avatar_shape_values)
            self.assertEqual(("872",), tuple(
                parameter_id for parameter_id, _name, _weight
                in self.window._viewer_morph_reference_preview.driver_morph_parameters
            ))
            stored_shape_values = dict(self.window.scene.skeletons[self.rig_id].avatar_shape_values)
            self.window.viewer_reference_preview_reset_button.click()
            self.assertIsNone(self.window._viewer_morph_reference_preview)
            self.assertFalse(self.window.viewer_reference_shape_drivers.isChecked())
            self.assertFalse(self.window.viewer_reference_skin_neutral.isChecked())
            self.assertEqual(0.0, self.window.viewer_reference_morph_weight.value())
            self.assertEqual(before_scene, self.window.scene.to_dict())
            self.assertEqual(before_dirty, self.window.dirty)
            self.assertEqual(stored_shape_values,
                             self.window.scene.skeletons[self.rig_id].avatar_shape_values)

    def test_shape_xml_import_original_export_current_export_and_undo(self):
        from unittest.mock import patch
        from PySide6.QtWidgets import QMessageBox
        import base64
        from nexus_studio.avatar_shape import parse_shape_xml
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
            with patch("nexus_studio.qt_app.QFileDialog.getOpenFileName",
                       return_value=(source, "")), \
                 patch("nexus_studio.qt_app.QMessageBox.question",
                       return_value=QMessageBox.StandardButton.Apply):
                self.window.import_avatar_shape_xml()
            rig = self.window.scene.skeletons[self.rig_id]
            parsed = parse_shape_xml(source_bytes)
            self.assertEqual(parsed["values"], rig.avatar_shape_values)
            self.assertEqual(source_bytes, base64.b64decode(rig.avatar_shape_xml_source_b64))
            self.assertTrue(self.window.engine.undo())
            self.assertIsNone(self.window.scene.skeletons[self.rig_id].avatar_shape_xml_source_b64)
            self.assertTrue(self.window.engine.redo())
            with patch("nexus_studio.qt_app.QFileDialog.getSaveFileName",
                       return_value=(original_export, "")):
                self.window.export_original_avatar_shape_xml()
            with open(original_export, "rb") as stream:
                self.assertEqual(source_bytes, stream.read())
            with patch("nexus_studio.qt_app.QFileDialog.getSaveFileName",
                       return_value=(current_export, "")):
                self.window.export_current_avatar_shape_xml()
            with open(current_export, "rb") as stream:
                exported = parse_shape_xml(stream.read())
            self.assertEqual(parsed["values"], exported["values"])
            self.assertEqual(parsed["textures"], exported["textures"])


if __name__ == "__main__":
    unittest.main()
