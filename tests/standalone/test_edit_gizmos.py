# SPDX-License-Identifier: GPL-2.0-or-later
"""The on-screen handles, the tool bar in the view and the Soft Selection controls."""

import importlib.util
import unittest

import numpy as np

from tests.standalone import test_part_editing

HAS_QT = importlib.util.find_spec("PySide6") is not None


@unittest.skipUnless(HAS_QT, "PySide6 is an optional desktop dependency")
class EditGizmoTests(unittest.TestCase):
    _window_tests = test_part_editing.PartEditingWindowTests
    setUpClass = classmethod(_window_tests.setUpClass.__func__)
    setUp, tearDown = _window_tests.setUp, _window_tests.tearDown
    _drag, _select_top = _window_tests._drag, _window_tests._select_top

    def _gizmos(self):
        self.window.activate_viewport(self.canvas.state.viewport_id)
        return self.canvas._edit_gizmos

    def _middle(self, name):
        middle = self._gizmos().bar_items()[name][0].center()
        return middle.x(), middle.y()

    def _hover(self, point):
        from PySide6.QtCore import QEvent, QPointF, Qt
        from PySide6.QtGui import QMouseEvent
        none = Qt.MouseButton.NoButton
        self.canvas.mouseMoveEvent(QMouseEvent(QEvent.Type.MouseMove, QPointF(*point), QPointF(*point),
                                               none, none, Qt.KeyboardModifier.NoModifier))
        return self.canvas._edit_gizmos.hover

    def _vertices(self):
        return self.scene.objects[self.box.id].mesh.vertices

    def test_select_tool_still_offers_move_handles_on_parts_but_not_on_objects(self):
        self.window._set_transform_tool("select")
        self.assertIsNone(self.window._gizmo_tool())
        above = self._select_top()
        self.assertEqual("move", self.window._gizmo_tool())
        before = list(self._vertices())
        center, axes = self.window._transform_gizmo(self.canvas)
        self._drag(axes[2][0], (0, -40))
        for index, (old, new) in enumerate(zip(before, self._vertices())):
            self.assertEqual(index in above, new[2] > old[2])
        self.assertEqual("select", self.window.transform_tool.currentData())

    def test_the_whole_arrow_can_be_grabbed_and_moves_one_way_only(self):
        self.window._set_transform_tool("move")
        self._select_top()
        before = list(self._vertices())
        center, axes = self.window._transform_gizmo(self.canvas)
        shaft = tuple(center[i] + 0.7 * (axes[0][0][i] - center[i]) for i in range(2))
        self.assertEqual(("handle", 0), self._hover(shaft))
        self._drag(shaft, (30, 25))
        change = np.array(self._vertices()) - np.array(before)
        self.assertGreater(change[:, 0].max(), 0.01)
        np.testing.assert_allclose(change[:, 1:], 0, atol=1e-9)

    def test_square_between_two_arrows_moves_and_scales_both_ways(self):
        self._select_top()
        for tool in ("move", "scale"):
            self.window._set_transform_tool(tool)
            before = np.array(self._vertices())
            center, axes = self.window._transform_gizmo(self.canvas)
            self.assertIsNone(axes[1][0])  # Y points at the viewer in Front
            spot = tuple(center[i] + 0.35 * (axes[0][0][i] + axes[2][0][i] - 2 * center[i]) for i in range(2))
            self.assertEqual(("handle", (0, 2)), self._hover(spot))
            self._drag(spot, (30, -20))
            change = np.array(self._vertices()) - before
            np.testing.assert_allclose(change[:, 1], 0, atol=1e-9)
            self.assertGreater(change[:, 0].max(), 0.01)
            if tool == "move":
                per_pixel = self.canvas.state.distance / 400
                self.assertAlmostEqual(20 * per_pixel, change[:, 2].max())
                self.assertAlmostEqual(30 * per_pixel / 2, change[:, 0].max())  # the box is stretched 2x

    def test_ring_seen_from_the_side_follows_the_pointer(self):
        self._select_top("face")
        self.window._set_transform_tool("rotate")
        before = np.array(self._vertices())
        ring = self.window._rotation_gizmo_rings(self.canvas)[2]  # a flat line in Front
        self.assertLess(np.ptp([y for _x, y in ring]), 1.0)
        center = self.window._transform_gizmo(self.canvas)[0]
        self._drag((center[0] + 30, center[1]), (33, 0))
        # Right along the front half turns the part to the right-hand side: positive about Z.
        after = np.array(self._vertices())
        top = before[:, 2] == self.top
        start, end = before[top] * (2, 1, 1), after[top] * (2, 1, 1)
        turned = np.degrees(np.arctan2(start[:, 0] * end[:, 1] - start[:, 1] * end[:, 0],
                                       (start[:, :2] * end[:, :2]).sum(axis=1)))
        np.testing.assert_allclose(turned, np.degrees(33 / 66), atol=1e-6)

    def test_snap_only_affects_the_dragged_direction(self):
        self.window._set_transform_tool("move")
        self.box.position = (1.13, 0.0, 0.0)
        self._select_top()
        self.window.snap_toggle.setChecked(True)
        self.window.snap_spacing.setValue(0.25)
        before = np.array(self._vertices())
        axes = self.window._transform_gizmo(self.canvas)[1]
        self._drag(axes[2][0], (0, -40))
        change = np.array(self._vertices()) - before
        np.testing.assert_allclose(change[:, :2], 0, atol=1e-9)
        height = self._vertices()[int(np.argmax(before[:, 2]))][2]
        self.assertAlmostEqual(height, round(height / 0.25) * 0.25)
        self.assertGreater(change[:, 2].max(), 0.1)

    def test_a_click_on_a_handle_never_clears_the_selection(self):
        self._select_top()
        chosen = list(self.scene.selected_vertex_indices)
        self._drag(self.window._transform_gizmo(self.canvas)[1][2][0], (0, 0))
        self.assertEqual(chosen, self.scene.selected_vertex_indices)

    def test_bar_picks_tools_and_soft_selection(self):
        self.assertNotIn("soft", self._gizmos().bar_items())
        for tool in ("move", "rotate", "scale", "select"):
            self._drag(self._middle(tool), (0, 0))
            self.assertEqual(tool, self.window.transform_tool.currentData())
        self.assertEqual([self.box.id], self.scene.selected_object_ids)
        self._select_top()
        self.assertNotIn("falloff", self._gizmos().bar_items())
        self._drag(self._middle("soft"), (0, 0))
        self.assertTrue(self.window.soft_enabled.isChecked())
        self.window.soft_falloff.setValue(0.5)
        self._drag(self._middle("falloff"), (100, 0))
        self.assertAlmostEqual(0.5 * np.e, self.window.soft_falloff.value(), places=2)
        for dial in ("pinch", "bubble"):
            self._drag(self._middle(dial), (50, 0))
            self.assertAlmostEqual(0.5, getattr(self.window, f"soft_{dial}").value())
        self.assertTrue(self.scene.selected_vertex_indices)
        self.assertEqual([], self.errors)

    def test_bar_stays_inside_the_view_and_clear_of_the_cube(self):
        self._select_top()
        self.window.soft_enabled.setChecked(True)
        for size, smoothing in (((300, 270), False), ((300, 270), True), ((300, 340), True), ((418, 388), True), ((1400, 900), True)):
            self.canvas.resize(*size)
            self.window.smoothing_tools.on = smoothing
            rects = [rect for rect, _text in self._gizmos().bar_items().values()]
            self.assertEqual((5 if size[1] < 340 else 10) if smoothing else 8, len(rects))
            for number, rect in enumerate(rects):
                self.assertTrue(rect.left() >= 0 and rect.right() <= size[0] and rect.bottom() <= size[1])
                self.assertFalse(any(rect.intersects(other) for other in rects[:number]))
                for name in ("left", "right", "up", "down", "reset"):
                    self.assertFalse(rect.intersects(self.canvas._view_controls.button_rect(name)), (size, name))

    def test_falloff_ring_can_be_dragged_and_escape_puts_it_back(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        self._select_top()
        self.assertIsNone(self._gizmos().soft_ring())
        self.window.soft_enabled.setChecked(True)
        self.window.soft_falloff.setValue(0.5)
        center, radius, knob, scale = self._gizmos().soft_ring()
        self.assertEqual(("knob",), self._hover(knob))
        outward = np.array(knob) - center
        outward /= np.linalg.norm(outward)
        self._drag(knob, tuple(outward * 25))
        self.assertAlmostEqual(0.5 + 25 / scale, self.window.soft_falloff.value(), places=3)
        self.assertAlmostEqual(radius + 25, self._gizmos().soft_ring()[1], delta=0.1)
        before = self.window.soft_falloff.value()
        self._drag(self._gizmos().soft_ring()[2], tuple(outward * 25), release=False)
        self.assertGreater(self.window.soft_falloff.value(), before)
        QTest.keyClick(self.canvas, Qt.Key.Key_Escape)
        self.assertAlmostEqual(before, self.window.soft_falloff.value())

    def test_axes_stay_usable_in_a_close_up(self):
        canvas = next(c for c in self.window._canvases.values() if c.state.view_type == "perspective")
        canvas.resize(500, 400)
        canvas.state.target, canvas.state.distance = self.box.position, 0.2
        self.window._set_transform_tool("move")
        center, axes = self.window._transform_gizmo(canvas)
        self.assertEqual(3, sum(axis[0] is not None for axis in axes))
        for endpoint, _world, _direction, _scale in axes:
            self.assertLess(np.hypot(endpoint[0] - center[0], endpoint[1] - center[1]), 100)


if __name__ == "__main__":
    unittest.main()
