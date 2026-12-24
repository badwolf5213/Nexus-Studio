# SPDX-License-Identifier: GPL-2.0-or-later
"""Measure Distance: clicks, drags, what it shows, and that it changes nothing."""

import math
import unittest

from tests.standalone import test_line_models
from tests.standalone.test_line_models import HAS_QT


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class MeasuringTests(unittest.TestCase):
    _tests = test_line_models.LineModelWindowTests
    setUpClass = classmethod(_tests.setUpClass.__func__)
    setUp, tearDown, _drag, _view, _at, _hover, _click, _pull, _paint, _right_click = (
        _tests.setUp, _tests.tearDown, _tests._drag, _tests._view, _tests._at, _tests._hover, _tests._click, _tests._pull,
        _tests._paint, _tests._right_click)

    def _start(self, view="top"):
        self._view(view)
        self.tool, self.row = self.window.measuring, self.window.tool_row
        self.corners = [obj for obj in (self.scene.objects[self.box.id],)][0].mesh.vertices
        self.steps = len(self.window.engine._undo)
        self.before = self.scene.to_dict()
        self.tool.action.trigger()
        self.assertTrue(self.tool.on)

    def _length(self, number=-1):
        return math.dist(*self.tool.tapes[number])

    def test_two_clicks_stick_to_the_corners(self):
        for view in ("top", "perspective", "front"):
            with self.subTest(view):
                self._start(view)
                high = max(z for _x, _y, z in self.corners)
                front = min(y for _x, y, _z in self.corners)
                a = min(spot for spot in self.corners if spot[2] == high and spot[1] == front)
                b = max(spot for spot in self.corners if spot[2] == high and spot[1] == front)
                for spot in (a, b):
                    pixel = self._at(spot)
                    self._hover((pixel[0] + 2, pixel[1] + 2))
                    self._paint()
                    self._drag((pixel[0] + 2, pixel[1] + 2), (0, 0))
                self.assertEqual(1, len(self.tool.tapes))
                self.assertAlmostEqual(math.dist(a, b), self._length(), places=6)
                whole, _parts = self.tool.texts(self.tool.tapes[0])
                self.assertIn(whole, self.window.statusBar().currentMessage())
                self._paint()
                self.assertEqual(self.before, self.scene.to_dict())
                self.tool.set_on(False)
        self.assertEqual([], self.errors)

    def test_drag_on_the_floor_and_the_shown_parts(self):
        self._start()
        self._pull((4.0, 2.0, 0.0), (4.0, -2.0, 0.0))
        self.assertAlmostEqual(4.0, self._length(), delta=0.05)
        factor = self.window._unit_to_meters(self.window.display_unit)
        whole, parts = self.tool.texts([(0.0, 0.0, 0.0), (3.0 * factor, -4.0 * factor, 0.0)])
        self.assertEqual((f"5.000 {self.window.display_unit}", "X 3.000   Y 4.000   Z 0.000"), (whole, parts))

    def test_ends_can_be_dragged_or_used_again(self):
        self._start()
        self._pull((4.0, 2.0, 0.0), (4.0, -2.0, 0.0))
        self._pull((4.0, -2.0, 0.0), (4.0, 0.0, 0.0))
        self.assertEqual(1, len(self.tool.tapes))
        self.assertAlmostEqual(2.0, self._length(), delta=0.05)
        self._click((4.0, 2.0, 0.0))  # a plain click on an end starts there
        self._click((2.5, 2.0, 0.0))
        self.assertEqual(2, len(self.tool.tapes))
        self.assertAlmostEqual(1.5, self._length(), delta=0.05)
        self.assertTrue(self.row.measure_clear.isEnabled())
        self.row.measure_clear.click()
        self.assertEqual([], self.tool.tapes)
        self.assertTrue(self.tool.on)

    def test_only_its_own_buttons_show_and_the_others_come_back(self):
        def shown():
            layout = self.row.layout()
            return [layout.itemAt(i).widget().isHidden() for i in range(layout.count()) if layout.itemAt(i).widget()]
        self.row = self.window.tool_row
        before = shown()
        self._start()
        self.assertTrue(self.row.copy.isHidden() and self.row.array.isHidden())
        self.assertFalse(self.row.done.isHidden() or self.row.measure_clear.isHidden())
        self.assertIsNone(self.window._gizmo_tool())
        self.row.done.click()
        self.assertFalse(self.tool.on or self.tool.action.isChecked())
        self.assertEqual(before, shown())

    def test_ways_to_stop(self):
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtGui import QKeyEvent
        self._start()
        escape = lambda: self.canvas.keyPressEvent(
            QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
        self._click((4.0, 2.0, 0.0))
        self.assertIsNotNone(self.tool.start)
        escape()
        self.assertEqual((True, None), (self.tool.on, self.tool.start))
        escape()
        self.assertFalse(self.tool.on)
        self.tool.action.trigger()
        self._right_click()
        self.assertFalse(self.tool.on)
        self.tool.action.trigger()
        self.window._set_transform_tool("move")
        self.assertFalse(self.tool.on)
        self.tool.action.trigger()
        self.window.shape_drawing.start("box")
        self.assertFalse(self.tool.on)

    def test_works_without_a_selection_and_at_the_point_level(self):
        self._start()
        self.tool.set_on(False)
        self.window.set_edit_level("vertex")
        self.tool.set_on(True)
        self._pull((4.0, 2.0, 0.0), (4.0, 1.0, 0.0))
        self.assertAlmostEqual(1.0, self._length(), delta=0.05)
        self.assertEqual("vertex", self.scene.selection_mode)
        self.window.set_edit_level("object")
        self.scene.set_object_selection([])
        self.window.refresh_scene()
        self.tool.set_on(True)
        self._pull((4.0, 2.0, 0.0), (4.0, 1.0, 0.0))
        self._paint()
        self.assertTrue(self.tool.tapes)
        self.assertEqual([], self.scene.selected_object_ids)
        self.assertEqual([], self.errors)


if __name__ == "__main__":
    unittest.main()
