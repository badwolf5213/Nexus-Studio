# SPDX-License-Identifier: GPL-2.0-or-later
"""Dragging points, edges and polygons, soft selection, and 3ds Max keys and mouse habits."""

import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from nexus_studio.scene import Scene
from nexus_studio.soft_selection import (
    SoftSelection, falloff_curve, local_points, selection_weights, transformed_points,
)


def _grid(size=11, spacing=0.1):
    points = np.array([(x * spacing, y * spacing, 0.0) for y in range(size) for x in range(size)])
    faces = [(y * size + x, y * size + x + 1, (y + 1) * size + x + 1, (y + 1) * size + x)
             for y in range(size - 1) for x in range(size - 1)]
    return points, faces


class SoftSelectionMathTests(unittest.TestCase):
    def test_curve_starts_full_ends_at_zero_and_always_falls(self):
        curve = falloff_curve(np.linspace(0, 1, 21), 0.0, 0.0)
        self.assertEqual((1.0, 0.0), (curve[0], curve[-1]))
        self.assertTrue((np.diff(curve) < 0).all())
        self.assertAlmostEqual(0.5, falloff_curve(0.5, 0.0, 0.0))
        self.assertLess(falloff_curve(0.3, 0.8, 0.0), falloff_curve(0.3, 0.0, 0.0))
        self.assertGreater(falloff_curve(0.7, 0.0, 0.8), falloff_curve(0.7, 0.0, 0.0))

    def test_strength_depends_on_the_distance_to_the_nearest_selected_point(self):
        points, faces = _grid()
        indices, weights = selection_weights(points, faces, [60], SoftSelection(0.25))
        found = dict(zip(indices.tolist(), weights))
        self.assertEqual(1.0, found[60])
        self.assertAlmostEqual(float(falloff_curve(0.4, 0, 0)), found[61])
        self.assertAlmostEqual(found[61], found[49])
        self.assertNotIn(63, found)
        self.assertEqual([60], selection_weights(points, faces, [60], None)[0].tolist())

    def test_edge_distance_and_backfacing_limit_the_reach(self):
        points, faces = _grid()
        indices, _ = selection_weights(points, faces, [60], SoftSelection(5.0, edge_distance=1))
        self.assertEqual({60, 59, 61, 49, 71}, set(indices.tolist()))
        # A second sheet just below, facing down, is close but on the other side.
        count = len(points)
        both = np.vstack((points, points - (0, 0, 0.01)))
        sheets = faces + [tuple(index + count for index in reversed(face)) for face in faces]
        reach = selection_weights(both, sheets, [60], SoftSelection(0.25))[0]
        self.assertTrue((reach >= count).any())
        reach = selection_weights(both, sheets, [60], SoftSelection(0.25, affect_backfacing=False))[0]
        self.assertFalse((reach >= count).any())
        self.assertGreater(len(reach), 1)

    def test_split_seams_do_not_stop_edge_distance(self):
        points = np.array([(0, 0, 0), (1, 0, 0), (1, 1, 0), (1, 0, 0), (2, 0, 0), (1, 1, 0)], dtype=float)
        indices, _ = selection_weights(points, [(0, 1, 2), (3, 4, 5)], [0], SoftSelection(5.0, edge_distance=2))
        self.assertIn(4, indices.tolist())

    def test_dense_selection_stays_close_to_the_exact_answer(self):
        rng = np.random.default_rng(1)
        points = rng.random((3000, 3))
        chosen = np.flatnonzero(points[:, 0] < 0.4)
        soft = SoftSelection(0.3)
        exact = dict(zip(*[part.tolist() for part in selection_weights(points, [], chosen, soft)]))
        with patch("nexus_studio.soft_selection._EXACT_PAIRS", 10):
            quick = dict(zip(*[part.tolist() for part in selection_weights(points, [], chosen, soft)]))
        self.assertLess(max(abs(exact.get(i, 0) - quick.get(i, 0)) for i in range(3000)), 0.06)

    def test_moving_turning_and_scaling(self):
        points = np.array([(1.0, 0.0, 0.0), (0.0, 0.0, 2.0)])
        axes, half = np.eye(3), np.array([1.0, 0.5])
        np.testing.assert_allclose(transformed_points(points, half, (0, 0, 0), axes, "move", (0, 0, 2)),
                                   [(1, 0, 2), (0, 0, 3)])
        np.testing.assert_allclose(transformed_points(points, half, (0, 0, 0), axes, "rotate", (0, 0, 90)),
                                   [(0, 1, 0), (0, 0, 2)], atol=1e-12)
        np.testing.assert_allclose(transformed_points(points, half, (0, 0, 0), axes, "scale", (3, 1, 2)),
                                   [(3, 0, 0), (0, 0, 3)])
        with self.assertRaises(ValueError):
            local_points([(1, 0, 0, 0), (0, 1, 0, 0), (0, 0, 0, 0), (0, 0, 0, 1)], points)


class RiggedEditTests(unittest.TestCase):
    def test_posed_mesh_is_left_alone(self):
        from nexus_studio.scene import SceneError
        scene = Scene()
        box = scene.add_box("Box", (1, 1, 1))
        rig = scene.create_skeleton("Rig")
        scene.bind_mesh(box.id, rig.id)
        scene.set_component_positions(box.id, [0], [(5.0, 0.0, 0.0)])
        self.assertEqual((5.0, 0.0, 0.0), box.skin_binding.rest_vertices[0])
        box.mesh.vertices = [(x + 1.0, y, z) for x, y, z in box.mesh.vertices]  # posed
        before = list(box.mesh.vertices)
        with self.assertRaisesRegex(SceneError, "pose"):
            scene.set_component_positions(box.id, [0], [(0.0, 0.0, 0.0)])
        self.assertEqual(before, box.mesh.vertices)


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "PySide6 is an optional desktop dependency")
class PartEditingWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import QStandardPaths
        from PySide6.QtWidgets import QApplication
        QStandardPaths.setTestModeEnabled(True)
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from PySide6.QtCore import QSettings
        from nexus_studio.qt_app import NexusMainWindow
        self.directory = tempfile.TemporaryDirectory()
        settings = QSettings(str(Path(self.directory.name) / "settings.ini"), QSettings.Format.IniFormat)
        with patch("nexus_studio.qt_app.QSettings", return_value=settings):
            self.window = NexusMainWindow()
        self.window._confirm_discard = lambda: True
        self.errors = []
        self.window.report_error = self.errors.append
        self.scene = self.window.scene
        self.box = self.scene.add_box("Box", (2, 2, 2))
        self.box.position, self.box.scale = (1.0, 0.0, 0.0), (2.0, 1.0, 1.0)
        self.scene.set_active(self.box.id)
        self.window.refresh_scene()
        self.canvas = next(c for c in self.window._canvases.values() if c.state.view_type == "front")
        self.canvas.resize(500, 400)
        self.top = max(vertex[2] for vertex in self.box.mesh.vertices)

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()
        self.directory.cleanup()

    def _drag(self, start, move, release=True, modifiers=None, button=None):
        from PySide6.QtCore import QEvent, QPointF, Qt
        from PySide6.QtGui import QMouseEvent
        left, none = button or Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
        modifiers = modifiers or Qt.KeyboardModifier.NoModifier
        end = (start[0] + move[0], start[1] + move[1])

        def event(kind, point, which, held):
            return QMouseEvent(kind, QPointF(*point), QPointF(*point), which, held, modifiers)

        self.canvas.mousePressEvent(event(QEvent.Type.MouseButtonPress, start, left, left))
        self.canvas.mouseMoveEvent(event(QEvent.Type.MouseMove, end, none, left))
        if release:
            self.canvas.mouseReleaseEvent(event(QEvent.Type.MouseButtonRelease, end, left, none))

    def _select_top(self, level="vertex"):
        self.window.set_edit_level(level)
        above = [i for i, vertex in enumerate(self.box.mesh.vertices) if vertex[2] == self.top]
        items = {"vertex": above,
                 "edge": sorted(edge for edge in self.box.mesh.edges if set(edge) <= set(above)),
                 "face": [i for i, face in enumerate(self.box.mesh.faces) if set(face) <= set(above)]}[level]
        self.scene.set_component_selection(self.box.id, level, items)
        self.window.refresh_scene()
        return above

    def test_dragging_a_handle_moves_only_the_selected_part_and_undoes(self):
        for level in ("vertex", "edge", "face"):
            with self.subTest(level):
                self.window._set_transform_tool("move")
                above = self._select_top(level)
                before = list(self.box.mesh.vertices)
                history = self.window.engine.undo_storage_bytes
                center, axes = self.window._transform_gizmo(self.canvas)
                self._drag(axes[2][0], (0, -40))  # the Z handle, upward
                after = self.scene.objects[self.box.id].mesh.vertices
                rise = 40 * self.canvas.state.distance / 400
                for index, (old, new) in enumerate(zip(before, after)):
                    expected = (old[0], old[1], old[2] + (rise if index in above else 0.0))
                    np.testing.assert_allclose(new, expected, atol=1e-9)
                self.assertEqual(level, self.scene.selection_mode)
                self.assertNotEqual(history, self.window.engine.undo_storage_bytes)
                self.assertTrue(self.window.engine.undo())
                self.box = self.scene.objects[self.box.id]
                self.assertEqual(before, self.box.mesh.vertices)
                self.window.refresh_scene()
        self.assertEqual([], self.errors)

    def test_rotate_and_scale_handles_work_on_parts(self):
        self._select_top("face")
        before = list(self.box.mesh.vertices)
        self.window._set_transform_tool("scale")
        self.assertEqual("face", self.scene.selection_mode)
        center, _axes = self.window._transform_gizmo(self.canvas)
        self._drag(center, (90, 0))
        after = self.scene.objects[self.box.id].mesh.vertices
        for old, new in zip(before, after):
            factor = np.exp(0.5) if old[2] == self.top else 1.0
            np.testing.assert_allclose(new, (old[0] * factor, old[1] * factor, old[2]), atol=1e-9)
        self.window._set_transform_tool("rotate")
        ring = self.window._rotation_gizmo_rings(self.canvas)[1]
        self._drag(ring[5], (25, 25))
        turned = self.scene.objects[self.box.id].mesh.vertices
        self.assertNotEqual(after, turned)
        self.assertEqual([v for v in after if v[2] != self.top], [v for v, old in zip(turned, before) if old[2] != self.top])
        self.assertEqual([], self.errors)

    def test_preview_equals_result_and_escape_restores(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        self.window._set_transform_tool("move")
        self._select_top()
        self.window.soft_enabled.setChecked(True)
        self.window.soft_falloff.setValue(3.0)
        before = list(self.box.mesh.vertices)
        handle = self.window._transform_gizmo(self.canvas)[1][2][0]
        self._drag(handle, (0, -30), release=False)
        preview = list(self.box.mesh.vertices)
        self.assertNotEqual(before, preview)
        lower = [new[2] - old[2] for old, new in zip(before, preview) if old[2] != self.top]
        upper = [new[2] - old[2] for old, new in zip(before, preview) if old[2] == self.top]
        self.assertTrue(all(0 < value < upper[0] for value in lower))
        QTest.keyClick(self.canvas, Qt.Key.Key_Escape)
        self.assertEqual(before, self.box.mesh.vertices)
        self.canvas._drag_button = Qt.MouseButton.NoButton
        self._drag(handle, (0, -30))
        self.assertEqual(preview, self.scene.objects[self.box.id].mesh.vertices)

    def test_soft_selection_is_colored_in_the_view(self):
        self._select_top()
        plain = self.window._gpu_geometry_for(self.canvas.state)[1]
        self.window.soft_enabled.setChecked(True)
        self.window.soft_falloff.setValue(3.0)
        soft = self.window._gpu_geometry_for(self.canvas.state)[1]
        points = np.frombuffer(soft.points, dtype=np.float32).reshape(-1, 7)
        self.assertNotEqual(plain.points, soft.points)
        tops = points[points[:, 2] > 0.9]
        np.testing.assert_allclose(tops[:, 3:6], [(1.0, 0.1, 0.05)] * len(tops), atol=1e-6)
        self.assertTrue((points[points[:, 2] < -0.9][:, 5] > 0.5).all())
        self._select_top("face")
        self.assertEqual(8, self.window._gpu_geometry_for(self.canvas.state)[1].point_vertices)

    def test_soft_selection_section_is_open_and_remembers_its_values(self):
        sections = self.window._command_sections()
        name = next(key for key in sections if key.endswith("Soft Selection"))
        self.assertTrue(name.startswith("Modify"))
        self.assertFalse(self.window.soft_falloff.isEnabled())
        self.window.soft_enabled.setChecked(True)
        self.assertTrue(self.window.soft_falloff.isEnabled())
        self.assertIn("soft/falloff", self.window._last_used_controls())

    def test_keys_pick_tools_levels_and_views(self):
        window, keys = self.window, self.window._view_keys
        for key, tool in (("W", "move"), ("E", "rotate"), ("R", "scale"), ("Q", "select")):
            keys[key].activated.emit()
            self.assertEqual(tool, window.transform_tool.currentData())
        for key, mode in (("1", "vertex"), ("2", "edge"), ("4", "face"), ("6", "object")):
            keys[key].activated.emit()
            self.assertEqual(mode, self.scene.selection_mode)
        for key, view in (("T", "top"), ("F", "front"), ("L", "left"), ("P", "perspective")):
            keys[key].activated.emit()
            self.assertEqual(view, window.active_view_combo.currentData())
        keys["F3"].activated.emit()
        self.assertEqual("wireframe", window.shading.currentData())
        keys["F4"].activated.emit()
        self.assertTrue(window._edged_faces)
        keys["Z"].activated.emit()
        keys["Alt+W"].activated.emit()
        self.assertIsNotNone(window.layout.maximized_viewport_id)
        self.assertEqual([], self.errors)

    def test_letters_typed_in_a_field_are_not_shortcuts(self):
        from PySide6.QtTest import QTest
        self.window.show()
        self.window.command_tabs.setCurrentIndex(0)
        self.window.create_name.setFocus()
        self.app.processEvents()
        self.window.create_name.clear()
        QTest.keyClicks(self.window.create_name, "we1")
        self.assertEqual("we1", self.window.create_name.text())
        self.assertEqual("select", self.window.transform_tool.currentData())

    def test_ctrl_adds_and_alt_takes_away(self):
        from PySide6.QtCore import QRectF, Qt
        other = self.scene.add_box("Other", (1, 1, 1))
        with patch("nexus_studio.qt_app.pick_scene", side_effect=lambda *a, **k: self.hit):
            for hit, modifier, expected in (
                    (self.box.id, None, {self.box.id}),
                    (other.id, Qt.KeyboardModifier.ControlModifier, {self.box.id, other.id}),
                    (self.box.id, Qt.KeyboardModifier.AltModifier, {other.id}),
                    (self.box.id, Qt.KeyboardModifier.AltModifier, {other.id}),
                    (other.id, Qt.KeyboardModifier.ControlModifier, set())):
                self.hit = hit
                self._drag((100, 100), (0, 0), modifiers=modifier)
                self.assertEqual(expected, set(self.scene.selected_object_ids))
        self.scene.set_active(self.box.id)
        self._select_top()
        self.window.select_components_in_rect(self.canvas, QRectF(0, 0, 500, 400), "remove")
        self.assertEqual([], self.scene.selected_vertex_indices)

    def test_border_and_element_take_the_whole_part(self):
        from nexus_studio.scene import MeshData
        mesh = self.box.mesh
        mesh.faces = [face for face in mesh.faces if not all(mesh.vertices[i][2] == self.top for i in face)]
        count = len(mesh.vertices)
        mesh.vertices = mesh.vertices + [(x + 9.0, y, z) for x, y, z in mesh.vertices]
        mesh.faces = mesh.faces + [tuple(i + count for i in face) for face in mesh.faces]
        mesh.uv_maps, mesh.active_uv_map = {}, None
        self.assertIsInstance(mesh, MeshData)
        self.window.refresh_scene()
        above = {i for i in range(count) if mesh.vertices[i][2] == self.top}
        rim = sorted(edge for edge in mesh.edges if set(edge) <= above)
        self.window.set_edit_level("border")
        self.assertEqual(rim, self.window.whole_part(self.box.id, rim[0]))
        self.window.set_edit_level("element")
        half = len(mesh.faces) // 2
        self.assertEqual(list(range(half)), self.window.whole_part(self.box.id, 0))
        self.assertEqual(list(range(half, 2 * half)), self.window.whole_part(self.box.id, half))


if __name__ == "__main__":
    unittest.main()
