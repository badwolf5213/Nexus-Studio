# SPDX-License-Identifier: GPL-2.0-or-later
"""Offscreen coverage for the native Motion panel playback controls."""
from __future__ import annotations

import importlib.util
import os
import tempfile
import unittest
import uuid
from types import SimpleNamespace

from nexus_studio.animation import AnimationClip, AnimationCurve, AnimationKeyframe
from nexus_studio.operations import OperationEngine
from nexus_studio.scene import Scene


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
        from nexus_studio.qt_app import NexusMainWindow

        self.settings_dir = tempfile.TemporaryDirectory()
        settings = QSettings(os.path.join(self.settings_dir.name, "motion.ini"),
                             QSettings.Format.IniFormat)
        with patch("nexus_studio.qt_app.QSettings", return_value=settings):
            self.window = NexusMainWindow()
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

    def test_clothing_fit_exposes_animation_sampling_and_flag_selectors(self):
        garment = self.window.scene.add_box("Test garment", (0.2, 0.2, 0.2))
        self.window._refresh_clothing_fit_controls()
        self.assertEqual(self.clip.id, self.window.clothing_fit_clip.currentData())
        self.assertTrue(self.window.clothing_fit_batch_button.isEnabled())
        self.assertEqual(5, self.window.clothing_fit_sample_interval.value())
        self.assertEqual("Select Crossing Faces", self.window.clothing_fit_select_faces_button.text())
        self.assertTrue(self.window.clothing_fit_batch_button.isEnabled())
        self.assertEqual(2, self.window.clothing_fit_shapes.count())
        self.assertEqual(1, self.window.clothing_fit_clips.count())
        self.assertGreaterEqual(self.window.clothing_fit_garment.findData(garment.id), 0)

    def test_transfer_preview_can_show_detached_deformation_edges(self):
        self.window.scene.active_object_id = self.mesh_id
        mesh = self.window.scene.objects[self.mesh_id].mesh
        proposed = tuple((point[0], point[1], point[2] + 0.1) for point in mesh.vertices)
        preview = SimpleNamespace(target_id=self.mesh_id, skeleton_id=self.skeleton_id,
                                  proposed_vertices=proposed)
        self.window._weight_transfer_preview = (preview, {})
        self.window.weight_transfer_deformation_toggle.setChecked(True)
        active = self.window._active_detached_mesh_preview()
        self.assertEqual(self.mesh_id, active[0])
        self.assertEqual(proposed, active[1])
        from nexus_studio.viewport_render import project_mesh_preview_edges
        lines = project_mesh_preview_edges(
            self.window.scene, active[0], active[1], self.window.layout.viewports[0], 640, 480,
        )
        self.assertEqual(len(mesh.edges), len(lines))
        self.window.cancel_skin_weight_transfer()
        self.assertIsNone(self.window._active_detached_mesh_preview())

    def test_geometry_fit_preview_runs_off_thread_and_cancel_keeps_scene_unchanged(self):
        import time
        mesh = self.window.scene.objects[self.mesh_id]
        self.window.scene.active_object_id = self.mesh_id
        self.window.scene.selection_mode = "vertex"
        self.window.scene.component_object_id = self.mesh_id
        self.window.scene.selected_vertex_indices = [0]
        self.window._refresh_clothing_fit_controls()
        self.window.clothing_fit_garment.setCurrentIndex(
            self.window.clothing_fit_garment.findData(self.mesh_id))
        before = list(mesh.mesh.vertices)
        self.window.preview_clothing_surface_offset()
        self.assertIsNotNone(self.window._clothing_geometry_worker)
        deadline = time.monotonic() + 5.0
        while self.window._clothing_geometry_worker is not None and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.005)
        self.app.processEvents()
        self.assertIsNotNone(self.window._clothing_geometry_preview)
        self.assertEqual(before, self.window.scene.objects[self.mesh_id].mesh.vertices)
        self.assertTrue(self.window.clothing_fit_apply_geometry_button.isEnabled())
        self.window.cancel_clothing_geometry_preview()
        self.assertIsNone(self.window._clothing_geometry_preview)
        self.assertEqual(before, self.window.scene.objects[self.mesh_id].mesh.vertices)

    def _wait_for_fit_preview(self):
        import time
        deadline = time.monotonic() + 10.0
        while self.window._clothing_geometry_worker is not None and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.005)
        self.app.processEvents()
        self.assertIsNone(self.window._clothing_geometry_worker)

    def _measured_fit_scene(self):
        scene = self.window.scene
        body = scene.add_box("Fit body", (2.0, 2.0, 2.0))
        garment = scene.add_box("Fit garment", (0.5, 0.5, 0.5))
        garment.position = (1.3, 0.0, 0.0)
        self.window._refresh_clothing_fit_controls()
        for combo, item in ((self.window.clothing_fit_body, body), (self.window.clothing_fit_garment, garment)):
            combo.setCurrentIndex(combo.findData(item.id))
        scene.active_object_id = scene.component_object_id = garment.id
        scene.selection_mode = "vertex"
        scene.selected_vertex_indices = [index for index, point in enumerate(garment.mesh.vertices)
                                         if point[0] < 0]
        return body, garment

    def test_fit_preview_shows_before_and_after_measurements(self):
        body, _garment = self._measured_fit_scene()
        self.window.clothing_fit_threshold.setValue(0.2)
        self.window.preview_clothing_clearance()
        self._wait_for_fit_preview()
        text = self.window.clothing_fit_report.text()
        self.assertIn("Fit against Fit body, before → after", text)
        self.assertIn("clearance: 4 → 0 vertices", text)
        active = self.window._active_detached_mesh_preview()
        self.assertEqual({"clear"}, set(active[3].values()))
        self.assertIn("in the clearance colors", text)
        self.assertFalse(self.window.grab().isNull())
        body.position = (0.1, 0.0, 0.0)
        self.assertIsNone(self.window._active_detached_mesh_preview())
        self.window.cancel_clothing_geometry_preview()
        body.position = (0.0, 0.0, 0.0)
        self.window.clothing_fit_compare_toggle.setChecked(False)
        for start in (self.window.preview_clothing_surface_offset, self.window.preview_clothing_clearance):
            start()
            self._wait_for_fit_preview()
            self.assertIn("comparison is turned off", self.window.clothing_fit_report.text())
            self.assertIsNone(self.window._active_detached_mesh_preview()[3])
            self.assertTrue(self.window.clothing_fit_apply_geometry_button.isEnabled())
            self.window.cancel_clothing_geometry_preview()

    def test_every_fit_preview_button_builds_a_measured_preview(self):
        _body, garment = self._measured_fit_scene()
        self.window.clothing_fit_threshold.setValue(0.2)
        before = list(garment.mesh.vertices)
        for button, operation in (
                (self.window.clothing_fit_offset_preview_button, "surface_offset"),
                (self.window.clothing_fit_smooth_preview_button, "smooth"),
                (self.window.clothing_fit_clearance_preview_button, "clearance_adjustment")):
            with self.subTest(operation=operation):
                button.click()
                self._wait_for_fit_preview()
                preview = self.window._clothing_geometry_preview
                self.assertIsNotNone(preview, self.window.clothing_fit_report.text())
                self.assertEqual(operation, preview.operation)
                self.assertTrue(preview.affected_vertices)
                self.assertIsNotNone(preview.comparison)
                self.assertTrue(self.window.clothing_fit_apply_geometry_button.isEnabled())
                self.assertEqual(before, garment.mesh.vertices)
                self.window.clothing_fit_cancel_geometry_button.click()
                self.assertIsNone(self.window._clothing_geometry_preview)

    def test_fit_preview_uses_falloff_controls(self):
        self._measured_fit_scene()
        self.assertEqual(0.0, self.window.clothing_fit_falloff_radius.value())
        self.window.clothing_fit_falloff_radius.setValue(0.6)
        self.window.clothing_fit_falloff_curve.setCurrentIndex(
            self.window.clothing_fit_falloff_curve.findData("linear"))
        self.window.preview_clothing_surface_offset()
        self._wait_for_fit_preview()
        self.assertEqual(4, len(self.window._clothing_geometry_preview.falloff_vertices))
        self.assertIn("8 vertices (4 by falloff)", self.window.clothing_fit_report.text())
        self.window.cancel_clothing_geometry_preview()

    def test_shape_batch_ui_runs_selected_neutral_configuration(self):
        import time
        from PySide6.QtCore import Qt
        body = self.window.scene.objects[self.mesh_id]
        garment = self.window.scene.add_box("Batch garment", (0.2, 0.2, 0.2))
        self.window.scene.bind_mesh(garment.id, self.skeleton_id)
        self.window.scene.set_vertex_weight(garment.id, list(range(len(garment.mesh.vertices))),
                                            self.bone_id, 1.0)
        self.window._refresh_clothing_fit_controls()
        self.window.clothing_fit_body.setCurrentIndex(
            self.window.clothing_fit_body.findData(body.id))
        self.window.clothing_fit_garment.setCurrentIndex(
            self.window.clothing_fit_garment.findData(garment.id))
        for index in range(self.window.clothing_fit_shapes.count()):
            item = self.window.clothing_fit_shapes.item(index)
            item.setCheckState(Qt.CheckState.Checked if index == 0 else Qt.CheckState.Unchecked)
        self.window.clothing_fit_include_neutral.setChecked(True)
        before = self.window.scene.to_dict()
        self.window.analyze_clothing_fit(batch=True)
        deadline = time.monotonic() + 5.0
        while self.window._clothing_fit_worker is not None and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.005)
        self.app.processEvents()
        self.assertIsNotNone(self.window._clothing_fit_batch_report_data)
        self.assertEqual(1, self.window._clothing_fit_batch_report_data.summary()["sample_count"])
        self.assertEqual(before, self.window.scene.to_dict())

    def test_transfer_preview_can_drive_heatmap_before_binding(self):
        self.window.scene.active_object_id = self.mesh_id
        self.window.rig_skeleton_combo.addItem("Test rig", self.skeleton_id)
        self.window.rig_bone_combo.addItem("Root", self.bone_id)
        self.window.rig_skeleton_combo.setCurrentIndex(
            self.window.rig_skeleton_combo.findData(self.skeleton_id)
        )
        preview = SimpleNamespace(
            target_id=self.mesh_id, skeleton_id=self.skeleton_id,
            vertex_weights={0: {self.bone_id: 0.75}, 1: {}},
        )
        self.window._weight_transfer_preview = (preview, {})
        self.window.weight_transfer_heatmap_toggle.setChecked(True)
        self.assertEqual(
            (self.mesh_id, self.bone_id, {0: 0.75, 1: 0.0}),
            self.window._active_transfer_weight_visualization(),
        )

    def test_weight_paint_exposes_visible_surface_control(self):
        self.assertFalse(self.window.weight_visible_surface_only.isChecked())
        self.assertIn("wireframe", self.window.weight_visible_surface_only.toolTip().lower())
        self.assertIn("through-mesh", self.window.weight_visible_surface_only.toolTip())
        self.assertIn("20,000 triangles", self.window.weight_visible_surface_only.toolTip())

    def test_coalesced_brush_stamps_keep_path_order_and_exact_endpoint(self):
        from nexus_studio.weight_painting_workers import _weight_brush_stamps
        samples = _weight_brush_stamps((10.0, 15.0), (110.0, 65.0), 20.0, 0.2)
        self.assertGreater(len(samples), 1)
        self.assertEqual((110.0, 65.0), samples[-1])
        self.assertTrue(all(first[0] < second[0] and first[1] < second[1]
                            for first, second in zip(samples, samples[1:])))

    def _prepare_visible_paint(self, shading="solid"):
        from PySide6.QtCore import QPointF
        from nexus_studio.viewport_render import project_world_point
        self.window.scene.active_object_id = self.mesh_id
        self.window.rig_bone_combo.clear()
        self.window.rig_bone_combo.addItem("Root", self.bone_id)
        self.window.weight_visualization_toggle.setChecked(True)
        self.window.weight_paint_toggle.setChecked(True)
        self.window.weight_visible_surface_only.setChecked(True)
        canvas = next(iter(self.window._canvases.values()))
        canvas.resize(640, 480)
        canvas.state.shading = shading
        canvas.state.distance = 5.0
        canvas.state.target = (0.0, 0.0, 0.0)
        projected = project_world_point(canvas.state, 640, 480,
                                        self.window.scene.objects[self.mesh_id].mesh.vertices[0])
        self.assertIsNotNone(projected)
        self.assertTrue(self.window._begin_weight_stroke(canvas, QPointF(*projected[0])))
        return canvas

    def _finish_visible_preparation(self, timeout=10.0):
        import time
        deadline = time.monotonic() + timeout
        while self.window._weight_occlusion_worker is not None and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.005)
        self.window._weight_occlusion_pool.waitForDone(5000)
        self.app.processEvents()
        self.assertIsNone(self.window._weight_occlusion_worker, "visibility worker did not finish")

    def _force_async_visible_stroke(self):
        from unittest.mock import patch
        import threading
        from nexus_studio.rigging import copy_review_weight_records
        obj = self.window.scene.objects[self.mesh_id]
        child = self.window.scene.add_bone(
            self.skeleton_id, f"Async paint target {uuid.uuid4().hex[:8]}",
            (0, 0, 1), (0, 0, 2), self.bone_id,
        )
        self.bone_id = child.id
        for row in obj.skin_binding.weights:
            row.clear()
            row.update({self.window.scene.skeletons[self.skeleton_id].bones[0].id: 0.5, child.id: 0.5})
        obj.skin_binding.source_weights = copy_review_weight_records(obj.skin_binding.weights)
        self.window._refresh_rig_controls()
        self.window.rig_bone_combo.setCurrentIndex(self.window.rig_bone_combo.findData(child.id))
        self._stroke_worker_gate = threading.Event()
        worker_type = __import__("nexus_studio.qt_app", fromlist=["_WeightStrokeOcclusionWorker"])
        worker_type = worker_type._WeightStrokeOcclusionWorker
        original_run = worker_type.run

        def delayed_run(worker):
            self._stroke_worker_gate.wait(5.0)
            original_run(worker)

        worker_patcher = patch.object(worker_type, "run", delayed_run)
        worker_patcher.start()
        self.addCleanup(worker_patcher.stop)
        self.addCleanup(self._stroke_worker_gate.set)
        patcher = patch("nexus_studio.qt_app.MAX_SYNC_VISIBLE_STROKE_TRIANGLES", 0)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.window.weight_brush_strength.setValue(0.5)
        self.window.weight_brush_mode.setCurrentIndex(
            self.window.weight_brush_mode.findData("replace")
        )
        self.window.rig_weight.setValue(0.25)
        canvas = self._prepare_visible_paint()
        self._finish_visible_preparation()
        self.assertTrue(self.window._weight_stroke["async_visibility"])
        from nexus_studio.weight_painting_workers import _visible_weight_vertex
        stroke = self.window._weight_stroke
        target = next(
            (x, y) for entries in stroke["bins"].values() for _index, x, y, _depth in entries
            if _visible_weight_vertex(stroke["occlusion_tree"], stroke["world_points"],
                                      stroke["occlusion_camera"], _index)
        )
        canvas_x, canvas_y = target
        from PySide6.QtCore import QPointF
        self._visible_stroke_target = QPointF(canvas_x, canvas_y)
        self.window._sample_weight_stroke(canvas, self._visible_stroke_target)
        return canvas

    def _finish_visible_stroke_worker(self, timeout=10.0):
        import time
        self._stroke_worker_gate.set()
        deadline = time.monotonic() + timeout
        while self.window._weight_stroke_worker is not None and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.003)
        self.window._weight_occlusion_pool.waitForDone(5000)
        self.app.processEvents()
        self.assertIsNone(self.window._weight_stroke_worker, "stroke visibility worker did not finish")

    def test_async_visible_stroke_coalesces_to_newest_pointer_and_commits_once(self):
        from PySide6.QtCore import QPointF
        canvas = self._force_async_visible_stroke()
        before = self.window.scene.objects[self.mesh_id].skin_binding.to_dict()
        self.window._sample_weight_stroke(canvas, QPointF(100, 240))
        latest = self._visible_stroke_target
        self.window._sample_weight_stroke(canvas, latest)
        self.window._finish_weight_stroke(canvas)
        self.assertEqual(before, self.window.scene.objects[self.mesh_id].skin_binding.to_dict())
        self._finish_visible_stroke_worker()
        self.assertIsNone(self.window._weight_stroke)
        edited = self.window.scene.objects[self.mesh_id].skin_binding.to_dict()
        self.assertNotEqual(before, edited, self.window.statusBar().currentMessage())
        self.assertEqual(1, len(self.window.engine._undo))
        self.window.undo()
        self.assertEqual(before, self.window.scene.objects[self.mesh_id].skin_binding.to_dict())
        self.window.redo()
        self.assertEqual(edited, self.window.scene.objects[self.mesh_id].skin_binding.to_dict())

    def test_async_visible_stroke_cancel_and_undo_do_not_commit_pending_weights(self):
        canvas = self._force_async_visible_stroke()
        before = self.window.scene.objects[self.mesh_id].skin_binding.to_dict()
        self.window._finish_weight_stroke(canvas, cancel=True)
        self._finish_visible_stroke_worker()
        self.assertEqual(before, self.window.scene.objects[self.mesh_id].skin_binding.to_dict())
        self.assertIsNone(self.window._weight_stroke)

        canvas = self._force_async_visible_stroke()
        before_undo = self.window.scene.objects[self.mesh_id].skin_binding.to_dict()
        pending = self.window._weight_stroke_worker
        self.assertIsNotNone(pending)
        self.window.undo()
        self._finish_visible_stroke_worker()
        self.assertTrue(pending.cancel_event.is_set())
        self.assertEqual(before_undo, self.window.scene.objects[self.mesh_id].skin_binding.to_dict())

    def test_async_visible_stroke_worker_error_discards_detached_preview(self):
        from unittest.mock import patch
        canvas = self._force_async_visible_stroke()
        before = self.window.scene.objects[self.mesh_id].skin_binding.to_dict()
        with patch("nexus_studio.weight_painting_workers.MAX_VISIBLE_STROKE_CANDIDATES", 0), \
                patch.object(self.window, "report_error") as report:
            self._finish_visible_stroke_worker()
            self.assertTrue(report.called)
        self.assertIsNone(self.window._weight_stroke)
        self.assertEqual(before, self.window.scene.objects[self.mesh_id].skin_binding.to_dict())

    def test_async_visible_stroke_discards_results_after_viewport_change(self):
        canvas = self._force_async_visible_stroke()
        before = self.window.scene.objects[self.mesh_id].skin_binding.to_dict()
        canvas.state.target = (0.1, 0.0, 0.0)
        self._finish_visible_stroke_worker()
        self.assertIsNone(self.window._weight_stroke)
        self.assertEqual(before, self.window.scene.objects[self.mesh_id].skin_binding.to_dict())

    def test_visible_surface_preparation_is_async_detached_and_cancelable(self):
        before = self.window.scene.objects[self.mesh_id].skin_binding.to_dict()
        canvas = self._prepare_visible_paint()
        self.assertIsNotNone(self.window._weight_occlusion_progress_dialog)
        self.assertIsNotNone(self.window._weight_occlusion_pending)
        self.assertEqual(before, self.window.scene.objects[self.mesh_id].skin_binding.to_dict())
        self._finish_visible_preparation()
        self.assertIsNotNone(self.window._weight_stroke)
        self.assertIsNotNone(self.window._weight_stroke["occlusion_tree"])
        self.assertEqual(before, self.window.scene.objects[self.mesh_id].skin_binding.to_dict())
        self.window._finish_weight_stroke(canvas, cancel=True)
        self.assertEqual(before, self.window.scene.objects[self.mesh_id].skin_binding.to_dict())

    def test_canceling_visibility_preparation_never_starts_or_edits_a_stroke(self):
        before = self.window.scene.objects[self.mesh_id].skin_binding.to_dict()
        self._prepare_visible_paint()
        worker = self.window._weight_occlusion_worker
        self.assertIsNotNone(worker)
        self.window._cancel_weight_occlusion_preparation("cancelled")
        self.window._weight_occlusion_pool.waitForDone(5000)
        self.app.processEvents()
        self.assertTrue(worker.cancel_event.is_set())
        self.assertIsNone(self.window._weight_occlusion_pending)
        self.assertIsNone(self.window._weight_stroke)
        self.assertEqual(before, self.window.scene.objects[self.mesh_id].skin_binding.to_dict())

    def test_visible_surface_preparation_rejects_stale_scene_and_wireframe(self):
        before = self.window.scene.objects[self.mesh_id].skin_binding.to_dict()
        canvas = self._prepare_visible_paint()
        self.window.refresh_scene()
        self.assertIsNone(self.window._weight_occlusion_pending)
        self._finish_visible_preparation()
        self.assertIsNone(self.window._weight_stroke)
        self.assertEqual(before, self.window.scene.objects[self.mesh_id].skin_binding.to_dict())
        self.window.weight_visible_surface_only.setChecked(True)
        canvas.state.shading = "wireframe"
        from PySide6.QtCore import QPointF
        self.assertFalse(self.window._begin_weight_stroke(canvas, QPointF(320, 240)))
        self.assertIsNone(self.window._weight_occlusion_worker)
        self.assertIn("wireframe draws hidden edges", self.window.statusBar().currentMessage())

    def test_visible_surface_preparation_discards_changed_viewport_camera(self):
        before = self.window.scene.objects[self.mesh_id].skin_binding.to_dict()
        canvas = self._prepare_visible_paint()
        canvas.state.target = (0.25, 0.0, 0.0)
        self._finish_visible_preparation()
        self.assertIsNone(self.window._weight_stroke)
        self.assertEqual(before, self.window.scene.objects[self.mesh_id].skin_binding.to_dict())
        self.assertIn("viewport changed", self.window.statusBar().currentMessage())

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
        self.assertIn("0 detected, 0 raw values preserved, 0 meanings interpreted", text)
        rig.bones[0].source_rig_matrices = {"bind_mat": tuple(float(index) for index in range(16))}
        rig.bones[0].source_rig_property_issues = {"rest_mat": "unsupported array type"}
        self.window._refresh_rig_controls()
        text = self.window.rig_transform_provenance.text()
        self.assertIn("2 detected, 1 raw values preserved, 1 property meanings recognized, 1 unsupported/ambiguous", text)
        self.assertIn("Root: rest_mat (unsupported array type)", text)

    def test_motion_panel_exports_selected_clip_to_sl_anim_file(self):
        from unittest.mock import patch
        from nexus_studio.anim_export import build_sl_anim
        from nexus_studio.avatar_rig import CLASSIC_PROFILE_ID

        rig = self.window.scene.skeletons[self.skeleton_id]
        rig.profile_id = CLASSIC_PROFILE_ID
        rig.bones[0].name = "mPelvis"
        self.window._refresh_rig_controls()
        self.window.rig_skeleton_combo.setCurrentIndex(self.window.rig_skeleton_combo.findData(self.skeleton_id))
        with tempfile.TemporaryDirectory() as directory:
            destination = os.path.join(directory, "walk.anim")
            with patch("nexus_studio.qt_app.QFileDialog.getSaveFileName",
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
            with patch("nexus_studio.qt_app.QFileDialog.getSaveFileName",
                       return_value=(destination, "BioVision Hierarchy (*.bvh)")):
                self.window.export_bvh_animation()
            parsed = read_bvh_file(destination, world_up="+z")
        self.assertEqual(4, parsed.frame_count)
        self.assertEqual(["Root"], parsed.joint_names)
        self.assertIn("viewer behavior remains unverified", self.window.statusBar().currentMessage())

    def test_motion_panel_adds_and_selects_separate_viewer_animation_target(self):
        self.window.add_viewer_animation_target()
        target_id = self.window.motion_skeleton_combo.currentData()
        self.assertEqual(target_id, self.window.motion_skeleton_combo.currentData())
        target = self.window.scene.skeletons[target_id]
        self.assertEqual("secondlife_viewer_animation_133_6ecec638", target.profile_id)
        self.assertEqual([], target.bound_object_ids())
        self.window.create_viewer_arm_raise_example()
        self.assertEqual("SL Bilateral Arm Raise",
                         self.window.scene.animation_clips[self.window.animation_clip_combo.currentData()].name)
        self.assertEqual(target_id, self.window.motion_skeleton_combo.currentData())
        self.assertEqual("sl_viewer", self.window.bvh_target_combo.itemData(
            self.window.bvh_target_combo.findText("Pinned SL Viewer animation skeleton (inches, hip root)")))
        self.assertEqual(self.skeleton_id,
                         self.window.scene.objects[self.mesh_id].skin_binding.skeleton_id)

    def test_motion_panel_imports_anim_to_explicit_viewer_target_and_plays_locally(self):
        from unittest.mock import patch
        from nexus_studio.anim_export import build_sl_anim

        self.window.add_viewer_animation_target()
        target_id = self.window.motion_skeleton_combo.currentData()
        target = self.window.scene.skeletons[target_id]
        self.window.create_viewer_arm_raise_example()
        clip = self.window.scene.animation_clips[self.window.animation_clip_combo.currentData()]
        payload = build_sl_anim(clip, target, target_id, priority=2, loop=True)
        with tempfile.TemporaryDirectory() as directory:
            source = os.path.join(directory, "local.anim")
            with open(source, "wb") as stream:
                stream.write(payload)
            with patch("nexus_studio.qt_app.QFileDialog.getOpenFileName",
                       return_value=(source, "Second Life Animation (*.anim)")):
                self.window.import_sl_animation()

        imported = self.window.scene.animation_clips[self.window.animation_clip_combo.currentData()]
        self.assertEqual("secondlife_anim", imported.source)
        self.assertEqual(target_id, imported.curves[0].skeleton_id)
        self.assertTrue(imported.source_metadata["loop"])
        self.assertTrue(self.window.animation_loop_checkbox.isChecked())
        self.assertEqual([], target.bound_object_ids())
        self.assertEqual(self.skeleton_id,
                         self.window.scene.objects[self.mesh_id].skin_binding.skeleton_id)
        self.window.animation_frame_control.setValue(25)
        self.window.evaluate_animation_frame()
        shoulder = next(bone for bone in target.bones if bone.name == "mShoulderLeft")
        self.assertNotEqual((0.0, 0.0, 0.0), shoulder.pose_rotation_degrees)

    def test_motion_panel_creates_looping_canonical_walk_clip(self):
        self.window.add_viewer_animation_target()
        target_id = self.window.motion_skeleton_combo.currentData()
        self.window.create_viewer_walk_example()
        clip = self.window.scene.animation_clips[self.window.animation_clip_combo.currentData()]
        self.assertEqual("SL Walk In Place", clip.name)
        self.assertEqual(24.0, clip.frame_rate)
        self.assertEqual(1.0, (clip.frame_end - clip.frame_start) / clip.frame_rate)
        self.assertEqual(target_id, clip.curves[0].skeleton_id)
        self.assertEqual(7, len(clip.curves))

    def test_weight_copy_paste_controls_use_explicit_one_to_many_rows(self):
        obj = self.window.scene.objects[self.mesh_id]
        self.window.scene.active_object_id = obj.id
        self.window.scene.selected_object_ids = [obj.id]
        child = self.window.scene.add_bone(self.skeleton_id, "Copy target", (0, 0, 1), (0, 0, 2), self.bone_id)
        obj.skin_binding.weights[0] = {self.bone_id: 1.0}
        obj.skin_binding.weights[1] = {child.id: 1.0}
        obj.skin_binding.weights[2] = {child.id: 1.0}
        self.window.scene.set_component_selection(obj.id, "vertex", [0])
        self.window._copy_selected_skin_weights()
        self.assertEqual((self.skeleton_id, {self.bone_id: 1.0}), self.window._weight_clipboard)
        self.window.scene.set_component_selection(obj.id, "vertex", [1, 2])
        self.window._paste_selected_skin_weights()
        self.assertEqual({self.bone_id: 1.0}, obj.skin_binding.weights[1])
        self.assertEqual({self.bone_id: 1.0}, obj.skin_binding.weights[2])
        self.assertTrue(self.window.engine.undo())

    def test_mirror_weight_ui_requires_explicit_bone_pair(self):
        from unittest.mock import patch
        root = self.window.scene.skeletons[self.skeleton_id].bones[0]
        mirror = self.window.scene.add_bone(
            self.skeleton_id, "Mirror", (-1, 0, 0), (-1, 0, 1), root.id,
        )
        self.window._refresh_rig_controls()
        with patch("nexus_studio.qt_app.QInputDialog.getItem",
                   side_effect=[(root.name, True), (mirror.name, True)]):
            self.window.configure_weight_mirror_pair()
        self.assertEqual(mirror.id, self.window._weight_mirror_bone_pairs[(self.skeleton_id, root.id)])
        self.assertIn("Explicit pair", self.window.weight_mirror_status.text())

    def test_viewport_weight_paint_preview_cancel_commit_and_undo(self):
        from PySide6.QtCore import QPointF
        from nexus_studio.viewport_render import project_world_point

        obj = self.window.scene.objects[self.mesh_id]
        rig = self.window.scene.skeletons[self.skeleton_id]
        child = self.window.scene.add_bone(rig.id, "Paint target", (0, 0, 1), (0, 0, 2), rig.bones[0].id)
        for row in obj.skin_binding.weights:
            row.clear()
            row.update({rig.bones[0].id: 0.5, child.id: 0.5})
        obj.skin_binding.source_weights = [dict(row) for row in obj.skin_binding.weights]
        self.bone_id = child.id
        self.window._refresh_rig_controls()
        self.window.scene.active_object_id = obj.id
        self.window.scene.selected_object_ids = [obj.id]
        self.window.rig_skeleton_combo.setCurrentIndex(
            self.window.rig_skeleton_combo.findData(self.skeleton_id)
        )
        self.window.rig_bone_combo.setCurrentIndex(
            self.window.rig_bone_combo.findData(self.bone_id)
        )
        canvas = next(iter(self.window._canvases.values()))
        canvas.resize(640, 480)
        point = project_world_point(canvas.state, 640, 480, obj.mesh.vertices[0])
        self.assertIsNotNone(point)
        self.window.weight_brush_radius.setValue(30)
        self.window.weight_brush_strength.setValue(0.5)
        self.window.weight_brush_mode.setCurrentIndex(self.window.weight_brush_mode.findData("replace"))
        self.window.rig_weight.setValue(1.0)
        original = [dict(row) for row in obj.skin_binding.weights]
        self.window.weight_paint_toggle.setChecked(True)
        screen = QPointF(*point[0])
        self.assertTrue(self.window._begin_weight_stroke(canvas, screen))
        self.assertTrue(self.window._weight_stroke["preview_values"])
        self.assertEqual(original, obj.skin_binding.weights)
        self.window._finish_weight_stroke(canvas, cancel=True)
        self.assertEqual(original, obj.skin_binding.weights)

        self.assertTrue(self.window._begin_weight_stroke(canvas, screen))
        self.window._finish_weight_stroke(canvas)
        edited = self.window.scene.objects[self.mesh_id].skin_binding.weights
        self.assertNotEqual(original, edited)
        self.assertTrue(self.window.engine.undo())
        self.assertEqual(original, self.window.scene.objects[self.mesh_id].skin_binding.weights)
        self.assertTrue(self.window.engine.redo())
        self.assertEqual(edited, self.window.scene.objects[self.mesh_id].skin_binding.weights)

    def test_weight_transfer_ui_preview_cancel_and_explicit_apply(self):
        from unittest.mock import patch
        import time
        from PySide6.QtWidgets import QApplication, QMessageBox

        def wait_for_preview():
            deadline = time.monotonic() + 5.0
            while self.window._weight_transfer_worker is not None and time.monotonic() < deadline:
                QApplication.processEvents()
                time.sleep(0.005)
            QApplication.processEvents()
            self.assertIsNone(self.window._weight_transfer_worker)

        def wait_for_worker_exit():
            deadline = time.monotonic() + 5.0
            while self.window._export_pool.activeThreadCount() and time.monotonic() < deadline:
                QApplication.processEvents()
                time.sleep(0.005)
            QApplication.processEvents()
            self.assertEqual(0, self.window._export_pool.activeThreadCount())

        source = self.window.scene.objects[self.mesh_id]
        target = self.window.scene.add_box("Clothing target", (1, 1, 1))
        self.window.scene.bind_mesh(target.id, self.skeleton_id)
        self.window.scene.active_object_id = target.id
        self.window.scene.selected_object_ids = [target.id]
        self.window.engine = OperationEngine(self.window.scene)
        self.window._refresh_rig_controls()
        self.window.weight_transfer_source.setCurrentIndex(
            self.window.weight_transfer_source.findData(source.id)
        )
        before = [dict(row) for row in target.skin_binding.weights]
        self.window.preview_skin_weight_transfer()
        self.window.cancel_skin_weight_transfer()
        wait_for_worker_exit()
        self.assertEqual(before, self.window.scene.objects[target.id].skin_binding.weights)
        self.window.preview_skin_weight_transfer()
        wait_for_preview()
        self.assertIsNotNone(self.window._weight_transfer_preview)
        self.assertIn("vertices affected", self.window.weight_transfer_report.text())
        self.assertEqual(before, target.skin_binding.weights)
        self.window.cancel_skin_weight_transfer()
        self.assertEqual(before, target.skin_binding.weights)

        self.window.preview_skin_weight_transfer()
        wait_for_preview()
        with patch("nexus_studio.qt_app.QMessageBox.question",
                   return_value=QMessageBox.StandardButton.Apply):
            self.window.apply_skin_weight_transfer()
        self.assertNotEqual(before, self.window.scene.objects[target.id].skin_binding.weights)
        self.assertTrue(self.window.engine.undo())
        self.assertEqual(before, self.window.scene.objects[target.id].skin_binding.weights)

    def test_unrigged_clothing_binding_preview_is_approved_as_one_undoable_operation(self):
        from unittest.mock import patch
        import time
        from PySide6.QtWidgets import QApplication, QMessageBox

        target = self.window.scene.add_box("Unrigged garment", (0.8, 0.8, 0.8))
        target_id = target.id
        target_mesh = target.to_dict()["mesh"]
        source_weights = [dict(row) for row in self.window.scene.objects[self.mesh_id].skin_binding.weights]
        self.window.scene.active_object_id = target_id
        self.window.scene.selected_object_ids = [target_id]
        self.window._refresh_rig_controls()
        self.window.rig_skeleton_combo.setCurrentIndex(
            self.window.rig_skeleton_combo.findData(self.skeleton_id)
        )
        self.window._refresh_weight_transfer_controls()
        self.window.weight_transfer_max_distance.setValue(10.0)
        self.assertIsNone(target.skin_binding)
        self.assertGreater(self.window.weight_transfer_source.count(), 0)

        self.window.preview_skin_weight_transfer()
        deadline = time.monotonic() + 5.0
        while self.window._weight_transfer_worker is not None and time.monotonic() < deadline:
            QApplication.processEvents()
            time.sleep(0.005)
        QApplication.processEvents()
        self.assertIsNotNone(self.window._weight_transfer_preview)
        preview, _parameters = self.window._weight_transfer_preview
        self.assertTrue(preview.creates_binding)
        self.assertIsNone(self.window.scene.objects[target_id].skin_binding)
        self.assertEqual(target_mesh, self.window.scene.objects[target_id].to_dict()["mesh"])
        self.assertEqual(source_weights, self.window.scene.objects[self.mesh_id].skin_binding.weights)

        with patch("nexus_studio.qt_app.QMessageBox.question",
                   return_value=QMessageBox.StandardButton.Apply):
            self.window.apply_skin_weight_transfer()
        binding = self.window.scene.objects[target_id].skin_binding
        self.assertIsNotNone(binding)
        self.assertEqual("creator_approved_transfer", binding.binding_origin)
        self.assertTrue(self.window.engine.undo())
        self.assertIsNone(self.window.scene.objects[target_id].skin_binding)

    def test_clothing_fit_worker_reports_current_pose_and_selects_sampled_vertices(self):
        import time
        from PySide6.QtWidgets import QApplication

        garment = self.window.scene.add_box("Diagnostic garment", (0.2, 0.2, 0.2))
        self.window._refresh_clothing_fit_controls()
        self.window.clothing_fit_body.setCurrentIndex(
            self.window.clothing_fit_body.findData(self.mesh_id)
        )
        self.window.clothing_fit_garment.setCurrentIndex(
            self.window.clothing_fit_garment.findData(garment.id)
        )
        self.window.clothing_fit_threshold.setValue(0.01)
        before = self.window.scene.to_dict()
        self.window.analyze_clothing_fit()
        deadline = time.monotonic() + 5.0
        while self.window._clothing_fit_worker is not None and time.monotonic() < deadline:
            QApplication.processEvents()
            time.sleep(0.005)
        QApplication.processEvents()
        report = self.window._clothing_fit_report_data
        self.assertIsNotNone(report)
        self.assertTrue(report.body_closed)
        self.assertEqual(8, len(report.inside_candidate_vertices))
        self.assertIn("triangle-triangle crossings", self.window.clothing_fit_report.text().casefold())
        self.assertEqual(before, self.window.scene.to_dict())
        self.window.select_clothing_fit_vertices()
        self.assertEqual("vertex", self.window.scene.selection_mode)
        self.assertEqual(8, len(self.window.scene.selected_vertex_indices))

    def test_weight_table_inspects_locks_and_edits_exact_influence(self):
        from PySide6.QtCore import Qt

        obj = self.window.scene.objects[self.mesh_id]
        child = self.window.scene.add_bone(self.skeleton_id, "Weight child", (0, 0, 1),
                                           (0, 0, 2), self.bone_id)
        for row in obj.skin_binding.weights:
            row.clear()
            row.update({self.bone_id: 0.5, child.id: 0.5})
        obj.skin_binding.source_weights = [dict(row) for row in obj.skin_binding.weights]
        self.window.scene.selection_mode = "vertex"
        self.window.scene.component_object_id = obj.id
        self.window.scene.selected_vertex_indices = [0]
        self.window._refresh_weight_editor()
        self.assertIn("Total weight: 1.000000", self.window.weight_editor_summary.text())
        row = self.window.weight_editor_table.rowCount()
        self.assertGreater(row, 0)
        target_row = next(row for row in range(self.window.weight_editor_table.rowCount())
                          if self.window.weight_editor_table.item(row, 2).data(Qt.ItemDataRole.UserRole)[1]
                          == child.id)
        self.window.weight_editor_table.item(target_row, 2).setText("0.6")
        edited = self.window.scene.objects[self.mesh_id].skin_binding.weights[0]
        self.assertAlmostEqual(0.6, edited[child.id])
        lock_item = self.window.weight_editor_table.item(target_row, 3)
        lock_item.setCheckState(Qt.CheckState.Checked)
        self.assertIn(child.id, self.window._weight_locked_bone_ids)

    def test_imported_skin_map_preview_approval_and_undo(self):
        from unittest.mock import patch
        from PySide6.QtWidgets import QMessageBox
        from nexus_studio.rigging import UnresolvedSkinData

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
        with patch("nexus_studio.qt_app.QMessageBox.question",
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

    def test_collada_diagnostic_pose_preview_is_temporary_and_undo_restores_it(self):
        from tests.standalone.test_collada_ruth2_import import _analytic_two_joint_dae
        from nexus_studio.universal_import import import_asset

        with tempfile.TemporaryDirectory() as directory:
            source = os.path.join(directory, "analytic-controller.dae")
            with open(source, "w", encoding="utf-8") as stream:
                stream.write(_analytic_two_joint_dae())
            result = import_asset(source, self.window.scene)
        obj = self.window.scene.objects[result.object_ids[0]]
        original = list(obj.mesh.vertices)
        controller_before = obj.collada_skin_controller.to_dict()
        rig = next(rig for rig in self.window.scene.skeletons.values()
                   if rig.profile_id == "collada_controller_import")
        self.window.engine = OperationEngine(self.window.scene)
        self.window._refresh_rig_controls()
        rig_index = self.window.rig_skeleton_combo.findData(rig.id)
        self.window.rig_skeleton_combo.setCurrentIndex(rig_index)
        child = next(bone for bone in rig.bones if bone.name == "Child")
        bone_index = self.window.rig_bone_combo.findData(child.id)
        self.window.rig_bone_combo.setCurrentIndex(bone_index)
        self.window.unresolved_mesh_combo.setCurrentIndex(
            self.window.unresolved_mesh_combo.findData(obj.id)
        )
        undo_depth = len(self.window.engine._undo)

        self.window.preview_collada_diagnostic_pose()
        self.assertNotEqual(original, obj.mesh.vertices)
        self.assertIsNone(obj.skin_binding)
        self.assertEqual([], obj.unresolved_skin.review_decisions)
        self.assertEqual(controller_before, obj.collada_skin_controller.to_dict())

        self.window.undo()
        self.assertEqual(original, obj.mesh.vertices)
        self.assertIsNone(self.window._unresolved_skin_preview_state)
        self.assertIsNone(obj.skin_binding)
        self.assertEqual([], obj.unresolved_skin.review_decisions)
        self.assertEqual(controller_before, obj.collada_skin_controller.to_dict())

    def test_controller_candidate_preview_rejects_inconsistent_bind_matrices(self):
        from tests.standalone.test_collada_ruth2_import import _analytic_two_joint_dae
        from nexus_studio.universal_import import import_asset
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as directory:
            source = os.path.join(directory, "mismatched-controller.dae")
            malformed_bind = _analytic_two_joint_dae()
            with open(source, "w", encoding="utf-8") as stream:
                stream.write(malformed_bind)
            result = import_asset(source, self.window.scene)
        obj = self.window.scene.objects[result.object_ids[0]]
        rig = next(rig for rig in self.window.scene.skeletons.values()
                   if rig.profile_id == "collada_controller_import")
        child = next(bone for bone in rig.bones if bone.name == "Child")
        child.inverse_bind_matrix = ((1.0, 0.0, 0.0, 0.0),
                                     (0.0, 1.0, 0.0, -0.5),
                                     (0.0, 0.0, 1.0, 0.0),
                                     (0.0, 0.0, 0.0, 1.0))
        self.window.scene.active_object_id = obj.id
        self.window.scene.selected_object_ids = [obj.id]
        self.window.engine = OperationEngine(self.window.scene)
        self.window._refresh_rig_controls()
        self.window.rig_skeleton_combo.setCurrentIndex(self.window.rig_skeleton_combo.findData(rig.id))
        self.window.unresolved_mesh_combo.setCurrentIndex(
            self.window.unresolved_mesh_combo.findData(obj.id)
        )
        original = list(obj.mesh.vertices)
        controller_before = obj.collada_skin_controller.to_dict()
        self.window.rig_bone_combo.setCurrentIndex(self.window.rig_bone_combo.findData(child.id))
        with patch.object(self.window, "report_error") as report_error:
            self.window.preview_unresolved_skin()
        report_error.assert_called_once()
        self.assertIn("controller_inverse_bind_differs_from_skeleton_record",
                      report_error.call_args.args[0])
        self.assertIsNone(self.window._unresolved_skin_preview_state)
        self.assertEqual(original, obj.mesh.vertices)
        self.assertEqual(controller_before, obj.collada_skin_controller.to_dict())
        self.assertIsNone(obj.skin_binding)
        self.assertEqual([], obj.unresolved_skin.review_decisions)
        self.assertEqual(controller_before, obj.collada_skin_controller.to_dict())

    def test_creator_bind_override_review_explains_scene_pose_is_not_bind_context(self):
        from tests.standalone.test_collada_ruth2_import import _analytic_two_joint_dae
        from nexus_studio.universal_import import import_asset
        from unittest.mock import patch
        from PySide6.QtWidgets import QMessageBox

        damaged = _analytic_two_joint_dae().replace(
            "1 0 0 0 0 1 0 -1 0 0 1 0",
            "1 0 0 0 0 1 0 -0.25 0 0 1 0", 1,
        )
        with tempfile.TemporaryDirectory() as directory:
            source = os.path.join(directory, "creator-bind-review.dae")
            with open(source, "w", encoding="utf-8") as stream:
                stream.write(damaged)
            result = import_asset(source, self.window.scene)
        obj = self.window.scene.objects[result.object_ids[0]]
        rig = next(item for item in self.window.scene.skeletons.values()
                   if item.profile_id == "collada_controller_import")
        self.window.engine = OperationEngine(self.window.scene)
        self.window._refresh_rig_controls()
        self.window.rig_skeleton_combo.setCurrentIndex(self.window.rig_skeleton_combo.findData(rig.id))
        self.window.unresolved_mesh_combo.setCurrentIndex(
            self.window.unresolved_mesh_combo.findData(obj.id)
        )
        child = next(item for item in rig.bones if item.name == "Child")
        self.window.rig_bone_combo.setCurrentIndex(self.window.rig_bone_combo.findData(child.id))
        self.assertIn("Controller inverse-bind matrices define the bind context",
                      self.window.collada_bind_override_details.toPlainText())
        self.assertTrue(self.window.collada_bind_source_matrix.isReadOnly())
        self.assertIn("-0.25", self.window.collada_bind_source_matrix.toPlainText())
        self.assertIn("meters", self.window.collada_bind_transform_info.text())
        self.assertTrue(all(field.isEnabled() for field in self.window.collada_bind_transform_fields))
        self.assertFalse(self.window.collada_approve_bind_override_button.isEnabled())

        source_controller_before = obj.collada_skin_controller.to_dict()
        for field, value in zip(self.window.collada_bind_transform_fields, (0, -1, 0, 0, 0, 0)):
            field.setValue(value)
        self.window.collada_apply_bind_trs_button.click()
        self.assertIn("-1", self.window.collada_bind_override_matrix.toPlainText())
        self.assertEqual(source_controller_before, obj.collada_skin_controller.to_dict())
        with patch.object(self.window, "report_error") as report_error:
            self.window.save_collada_bind_override()
        report_error.assert_not_called()
        self.assertIn("-0.25", self.window.collada_bind_source_matrix.toPlainText())
        self.assertIn("-1", self.window.collada_bind_override_matrix.toPlainText())
        self.assertTrue(self.window.collada_reset_bind_override_button.isEnabled())
        self.window.collada_reset_bind_override_button.click()
        self.assertFalse(self.window.collada_reset_bind_override_button.isEnabled())
        self.assertIn("-0.25", self.window.collada_bind_override_matrix.toPlainText())
        for field, value in zip(self.window.collada_bind_transform_fields, (0, -1, 0, 0, 0, 0)):
            field.setValue(value)
        self.window.collada_apply_bind_trs_button.click()
        self.window.save_collada_bind_override()
        self.assertTrue(self.window.collada_preview_bind_override_button.isEnabled())
        self.assertTrue(self.window.collada_approve_bind_override_button.isEnabled())
        with patch("nexus_studio.qt_app.QMessageBox.question",
                   return_value=QMessageBox.StandardButton.Yes):
            with patch.object(self.window, "report_error") as report_error:
                self.window.preview_collada_bind_override()
                self.window.approve_collada_bind_override()
            report_error.assert_not_called()
        self.assertEqual("creator_authored_override",
                         self.window.scene.objects[obj.id].skin_binding.binding_origin)

    def test_nonrigid_bind_matrix_keeps_exact_entry_and_disables_trs(self):
        from tests.standalone.test_collada_ruth2_import import _analytic_two_joint_dae
        from nexus_studio.universal_import import import_asset

        sheared = _analytic_two_joint_dae().replace(
            "1 0 0 0 0 1 0 -1 0 0 1 0",
            "1 0.25 0 0 0 1 0 -1 0 0 1 0", 1,
        )
        with tempfile.TemporaryDirectory() as directory:
            source = os.path.join(directory, "sheared-bind-review.dae")
            with open(source, "w", encoding="utf-8") as stream:
                stream.write(sheared)
            result = import_asset(source, self.window.scene)
        obj = self.window.scene.objects[result.object_ids[0]]
        rig = next(item for item in self.window.scene.skeletons.values()
                   if item.profile_id == "collada_controller_import")
        self.window._refresh_rig_controls()
        self.window.rig_skeleton_combo.setCurrentIndex(self.window.rig_skeleton_combo.findData(rig.id))
        self.window.unresolved_mesh_combo.setCurrentIndex(
            self.window.unresolved_mesh_combo.findData(obj.id)
        )
        child = next(item for item in rig.bones if item.name == "Child")
        self.window.rig_bone_combo.setCurrentIndex(self.window.rig_bone_combo.findData(child.id))
        self.assertTrue(self.window.collada_bind_override_matrix.isEnabled())
        self.assertFalse(self.window.collada_apply_bind_trs_button.isEnabled())
        self.assertTrue(all(not field.isEnabled() for field in self.window.collada_bind_transform_fields))
        self.assertIn("shear", self.window.collada_bind_transform_info.text())

    def test_creator_selected_multi_mesh_skin_preview_cancel_and_approval(self):
        from unittest.mock import patch
        from PySide6.QtCore import QItemSelectionModel, Qt
        from PySide6.QtWidgets import QMessageBox
        from nexus_studio.rigging import UnresolvedSkinData

        rig = self.window.scene.skeletons[self.skeleton_id]
        source_map = [rig.bones[0].name]
        meshes = []
        for index in range(2):
            mesh = self.window.scene.add_box(f"Creator-selected mesh {index + 1}", (1, 1, 1))
            mesh.unresolved_skin = UnresolvedSkinData(
                [list(source_map), list(source_map)],
                [{0: 1.0} for _ in mesh.mesh.vertices],
                "Synthetic test maps have detached owner links.", "Test rig", "Shared map data",
                "armature_modifier", group_map_record_ids=["detached-map:one", "detached-map:two"],
                source_object_record_id=f"source-object:{index}",
                source_mesh_record_id=f"source-mesh:{index}",
                source_armature_record_id="source-armature:shared",
            )
            meshes.append(mesh)
        self.window.scene.validate()
        self.window._refresh_rig_controls()
        table = self.window.unresolved_review_table
        self.assertEqual(4, table.rowCount())
        first_candidate_rows = [row for row in range(table.rowCount())
                                if table.item(row, 0).data(Qt.ItemDataRole.UserRole) in {mesh.id for mesh in meshes}
                                and table.item(row, 0).data(Qt.ItemDataRole.UserRole + 1) == 0]
        self.assertEqual(2, len(first_candidate_rows))
        self.assertTrue(all(table.item(row, 2).text() == "UNRESOLVED"
                            for row in first_candidate_rows))
        table.clearSelection()
        table.setCurrentCell(first_candidate_rows[0], 0)
        for row in first_candidate_rows:
            table.selectionModel().select(
                table.model().index(row, 0),
                QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows,
            )
        self.assertEqual(2, len(self.window._selected_unresolved_review_rows()))
        before_preview = self.window.scene.to_dict()
        self.window.rig_pose_translation[0].setValue(0.25)
        self.assertIn("map owner missing", table.item(first_candidate_rows[0], 3).text())
        with patch("nexus_studio.qt_app.QMessageBox.information"):
            self.window.preview_selected_unresolved_pairs()
        self.assertIsNotNone(self.window._unresolved_batch_preview)
        self.assertTrue(all("max 0.25 m" in item
                            for item in self.window._unresolved_batch_preview["summary"]))
        self.assertEqual(before_preview, self.window.scene.to_dict())
        self.assertTrue(self.window.unresolved_batch_approve_button.isEnabled())
        self.window.cancel_selected_unresolved_preview()
        self.assertEqual(before_preview, self.window.scene.to_dict())
        self.assertFalse(self.window.unresolved_batch_approve_button.isEnabled())

        with patch("nexus_studio.qt_app.QMessageBox.information"), \
             patch("nexus_studio.qt_app.QMessageBox.question",
                   return_value=QMessageBox.StandardButton.Yes):
            self.window.preview_selected_unresolved_pairs()
            self.window.approve_selected_unresolved_pairs()
        self.assertTrue(all(mesh.id in self.window.scene.objects
                            and self.window.scene.objects[mesh.id].skin_binding is not None
                            for mesh in meshes))
        self.assertTrue(all(self.window.scene.objects[mesh.id].unresolved_skin.review_decisions[-1][
                                "assignment_scope"] == "creator_confirmed_batch" for mesh in meshes))
        self.assertTrue(self.window.engine.undo())
        self.assertTrue(all(self.window.scene.objects[mesh.id].skin_binding is None for mesh in meshes))


if __name__ == "__main__":
    unittest.main()
