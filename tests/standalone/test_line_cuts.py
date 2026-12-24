# SPDX-License-Identifier: GPL-2.0-or-later
"""Break and Trim for lines, and check boxes that can be seen on the dark background."""

import importlib.util
import math
import unittest

import numpy as np

from nexus_studio import line_cuts, splines
from nexus_studio.operations import OperationEngine
from nexus_studio.scene import Scene
from tests.standalone import test_line_shapes, test_splines

HAS_QT = importlib.util.find_spec("PySide6") is not None
_off = test_splines._off


def _lines(obj):
    return [line.points for line in splines.curves(obj.mesh.vertices, obj.spline)]


def _length(points):
    return float(np.linalg.norm(np.diff(points, axis=0), axis=1).sum())


class _Lines(unittest.TestCase):
    def setUp(self):
        self.scene = Scene()
        self.engine = OperationEngine(self.scene)

    def _line(self, *spots, closed=False, kind="corner", **place):
        points = [((*spot, 0.0)[:3], kind, (*spot, 0.0)[:3], (*spot, 0.0)[:3]) for spot in spots]
        made = self.engine.execute("create_spline", {"name": "L", "points": points, "closed": closed, **place})
        return self.scene.objects[made.created_object_ids[0]]

    def _shape(self, kind, **settings):
        made = self.engine.execute("create_shape", {"kind": kind, "name": kind, "settings": settings})
        return self.scene.objects[made.created_object_ids[0]]

    def _trim(self, obj, segment, amount=0.5):
        self.engine.execute("trim_spline", {"object_id": obj.id, "segment": segment, "amount": amount})
        self.assertIsNone(splines.problem(obj.spline, len(obj.mesh.vertices)))

    def _break(self, obj, *numbers):
        done = self.engine.execute("break_spline", {"object_id": obj.id, "points": list(numbers)})
        self.assertIsNone(splines.problem(obj.spline, len(obj.mesh.vertices)))
        return done.details["cuts"]


class BreakTests(_Lines):
    def test_open_line_becomes_two_and_undo_joins_it(self):
        obj = self._line((0, 0), (1, 0), (2, 1), (3, 1))
        before = list(obj.mesh.vertices)
        self.assertEqual(1, self._break(obj, 0, 2, 3))  # the ends cannot be cut
        self.assertEqual([(0, 3, False), (3, 5, False)], splines.parts_of(obj.spline))
        self.assertEqual(obj.mesh.vertices[6], obj.mesh.vertices[9])
        self.engine.undo()
        self.assertEqual(before, self.scene.objects[obj.id].mesh.vertices)
        with self.assertRaises(ValueError):
            self._break(self.scene.objects[obj.id], 0, 3)

    def test_closed_lines_open_and_curves_keep_their_form(self):
        for kind, settings in (("circle", {}), ("rectangle", {"corner_radius": 0.2}), ("star", {})):
            for numbers, count in (((0,), 1), ((2,), 1), ((1, 3), 2)):
                with self.subTest(kind=kind, numbers=numbers):
                    obj = self._shape(kind, **settings)
                    whole, = _lines(obj)
                    self._break(obj, *numbers)
                    pieces = _lines(obj)
                    self.assertEqual(count, len(pieces))
                    self.assertFalse(obj.spline["closed"])
                    self.assertAlmostEqual(_length(whole), sum(map(_length, pieces)), places=9)
                    self.assertLess(max(_off(piece, whole) for piece in pieces), 1e-9)
                    np.testing.assert_allclose(pieces[-1][-1], pieces[0][0], atol=1e-12)

    def test_smooth_points_keep_their_bend(self):
        spots = (0, 0), (1, 1), (2, 0), (3, 1), (4, 0)
        for closed in (False, True):
            obj = self._line(*spots, closed=closed, kind="smooth")
            whole, = _lines(obj)
            self._break(obj, 2)
            np.testing.assert_allclose(sum(map(_length, _lines(obj))), _length(whole), rtol=1e-9)
            self.assertLess(max(_off(piece, whole) for piece in _lines(obj)), 1e-9)

    def test_only_the_chosen_line_of_an_object_is_cut_and_one_end_is_selected(self):
        obj, other = self._line((0, 0), (1, 0), (1, 1), closed=True), self._line((5, 0), (6, 0), (7, 0))
        splines.join_lines(self.scene, obj.id, [other.id])
        self.scene.set_component_selection(obj.id, "vertex", [12])
        self._break(obj, 4)
        self.assertEqual([(0, 3, True), (3, 5, False), (5, 7, False)], splines.parts_of(obj.spline))
        self.assertEqual([15], self.scene.selected_vertex_indices)


class TrimTests(_Lines):
    def test_the_end_that_sticks_out_goes(self):
        obj = self._line((0, 0), (4, 0))
        self._line((3, -1), (3, 1))
        self._trim(obj, 0, 0.9)
        np.testing.assert_allclose(_lines(obj)[0], [(0, 0, 0), (3, 0, 0)], atol=1e-12)
        self._line((1, -1), (1, 1))
        self._trim(obj, 0, 0.1)
        np.testing.assert_allclose(_lines(obj)[0], [(1, 0, 0), (3, 0, 0)], atol=1e-12)
        with self.assertRaisesRegex(ValueError, "does not cross"):  # it only touches both lines now
            self._trim(obj, 0, 0.5)

    def test_the_middle_goes_and_two_lines_stay(self):
        obj = self._line((0, 0), (4, 0), (4, 4))
        for x in (1, 3):
            self._line((x, -1), (x, 1))
        self._trim(obj, 0, 0.5)
        first, second = _lines(obj)
        np.testing.assert_allclose(first, [(0, 0, 0), (1, 0, 0)], atol=1e-12)
        np.testing.assert_allclose(second, [(3, 0, 0), (4, 0, 0), (4, 4, 0)], atol=1e-12)

    def test_closed_lines_need_two_crossings_and_open_there(self):
        square = self._line((0, 0), (4, 0), (4, 4), (0, 4), closed=True)
        self._line((2, 1), (2, 5))
        with self.assertRaisesRegex(ValueError, "two places"):
            self._trim(square, 0)
        self._line((2, 1), (2, -1))
        square = self.scene.objects[square.id]  # a refused step puts back the scene
        for segment, side in ((1, -1.0), (3, 1.0), (0, 1.0)):
            with self.subTest(segment=segment):
                self._trim(square, segment, 0.1 if segment == 0 else 0.5)
                line, = _lines(square)
                self.assertFalse(square.spline["closed"])
                self.assertAlmostEqual(8.0, _length(line))
                self.assertGreaterEqual((side * (line[:, 0] - 2.0)).min(), -1e-9)
                self.engine.undo()
                square = self.scene.objects[square.id]

    def test_curves_are_cut_exactly_on_the_other_line(self):
        ring, other = self._shape("circle", radius=1.0), self._shape("circle", radius=1.0)
        other.position = (1.0, 0.0, 0.0)
        whole, = _lines(ring)
        self._trim(ring, 0, 0.05)  # the side inside the other one, around the first point
        line, = _lines(ring)
        np.testing.assert_allclose(np.linalg.norm(line[:, :2], axis=1), 1.0, rtol=1e-3)
        np.testing.assert_allclose(sorted(line[[0, -1], 1]), (-math.sqrt(0.75), math.sqrt(0.75)), atol=1e-3)
        np.testing.assert_allclose(line[[0, -1], 0], 0.5, atol=1e-9)
        self.assertAlmostEqual(_length(whole) * 2.0 / 3.0, _length(line), places=2)
        self.assertLess(_off(line, whole), 0.01)

    def test_smooth_lines_keep_their_bend(self):
        obj = self._line((0, 0), (1, 1), (2, 0), (3, 1), (4, 0), kind="smooth")
        self.engine.execute("set_spline_steps", {"object_id": obj.id, "steps": 60})
        whole, = _lines(obj)
        self._line((1.5, -3), (1.5, 3))
        self._trim(obj, 0, 0.5)
        line, = _lines(obj)
        self.assertAlmostEqual(1.5, line[0][0], places=9)
        self.assertLess(_off(line, whole), 1e-3)
        np.testing.assert_allclose(line[-1], (4, 0, 0))

    def test_a_line_that_crosses_itself_loses_its_loop(self):
        obj = self._line((0, 0), (4, 0), (4, 2), (2, 2), (2, -2))
        self._trim(obj, 1)
        parts = _lines(obj)
        self.assertEqual(2, len(parts))
        np.testing.assert_allclose(parts[0], [(0, 0, 0), (2, 0, 0)], atol=1e-9)
        np.testing.assert_allclose(parts[1], [(2, 0, 0), (2, -2, 0)], atol=1e-9)

    def test_turned_scaled_and_hidden_lines(self):
        obj = self._line((0, 0), (4, 0), position=(1.0, 2.0, 3.0), rotation_degrees=(90.0, 0.0, 0.0))
        obj.scale = (2.0, 1.0, 1.0)  # in the world it runs from x = 1 to 9 on a wall
        blocker = self._line((-1, 0), (1, 0), position=(7.0, 2.0, 3.0), rotation_degrees=(0.0, 90.0, 0.0))
        blocker.hidden = True
        with self.assertRaises(ValueError):
            self._trim(obj, 0, 0.9)
        self.scene.objects[blocker.id].hidden = False
        obj = self.scene.objects[obj.id]
        self._trim(obj, 0, 0.9)
        np.testing.assert_allclose(_lines(obj)[0], [(0, 0, 0), (3, 0, 0)], atol=1e-9)

    def test_every_place_on_crossing_shapes_gives_a_usable_line(self):
        """Many clicks around a star and an ellipse: always one piece less, and never off the old line."""
        for step in range(0, 40):
            self.setUp()
            star = self._shape("star", radius=1.0, inner_radius=0.5, tip_rounding=0.05)
            self._shape("ellipse", width=1.7, depth=1.3)
            whole, = _lines(star)
            count = len(star.spline["types"])
            segment, amount = divmod(step / 40.0 * count, 1.0)
            self._trim(star, int(segment), amount)
            line, = _lines(star)
            self.assertLess(_length(line), _length(whole))
            self.assertLess(_off(line, whole), 0.01)
            removed = splines.curve(star.mesh.vertices, star.spline).points[[0, -1]]
            for x, y, _z in removed:  # both new ends lie on the ellipse
                self.assertAlmostEqual(1.0, (x / 0.85) ** 2 + (y / 0.65) ** 2, delta=2e-3)

    def test_bad_places_are_refused(self):
        obj = self._line((0, 0), (4, 0))
        for segment, amount in ((1, 0.5), (-1, 0.5), (0, 1.5), (0, float("nan")), (9, 0.0)):
            with self.subTest(segment=segment, amount=amount), self.assertRaises(ValueError):
                self._trim(obj, segment, amount)

    def test_shown_piece_is_the_one_that_goes(self):
        square = self._line((0, 0), (4, 0), (4, 4), (0, 4), closed=True)
        self._line((2, -1), (2, 5))
        part, = splines.parts_of(square.spline)
        found = line_cuts.crossings(self.scene, square.id, part)
        np.testing.assert_allclose(found, (0.5, 2.5))
        low, high = line_cuts.trimmed_range(part, found, 3.5)
        shown = line_cuts.piece_line(square.mesh.vertices, square.spline, part, low, high)
        self.assertAlmostEqual(8.0, _length(shown))
        self.assertLessEqual(shown[:, 0].max(), 2.0 + 1e-9)
        np.testing.assert_allclose(shown[[0, -1]], [(2, 4, 0), (2, 0, 0)], atol=1e-9)

    def test_places_on_a_straight_line_are_even(self):
        obj = self._line((0, 0), (4, 0))
        np.testing.assert_allclose((1, 0, 0), splines.place_on(obj.mesh.vertices, obj.spline, 0, 0.25))


@unittest.skipUnless(HAS_QT, "PySide6 is an optional desktop dependency")
class LineCutWindowTests(unittest.TestCase):
    _base = test_line_shapes.LineShapeWindowTests
    setUpClass = classmethod(_base._base._window_tests.setUpClass.__func__)
    setUp, tearDown, _drag, _view, _at = _base.setUp, _base.tearDown, _base._drag, _base._view, _base._at
    _hover, _click, _square, _paint = _base._hover, _base._click, _base._square, _base._paint

    def _add(self, *spots):
        points = [((x, y, 0.0), "corner", (x, y, 0.0), (x, y, 0.0)) for x, y in spots]
        return self.window._run("create_spline", {"name": "Cut", "points": points}).created_object_ids[0]

    def _with_a_cutter(self):
        self._view("top")
        cutter = self._add((0, -3), (0, 3))
        return self._square(), cutter

    def test_break_then_drag_pulls_the_ends_apart(self):
        item, row = self._square(), self.window.tool_row
        self.assertFalse(row.line_actions["break"].isEnabled())
        self._click((1, 1, 0))
        self.assertTrue(row.line_actions["break"].isEnabled())
        row.line_actions["break"].trigger()
        obj = self.scene.objects[item]
        self.assertEqual((5, False), (len(obj.spline["types"]), obj.spline["closed"]))
        self.assertIn("pull", self.window.statusBar().currentMessage())
        self.window._set_transform_tool("move")
        a, b = self._at((1, 1, 0)), self._at((2, 2, 0))
        self._drag(a, (b[0] - a[0], b[1] - a[1]))
        obj = self.scene.objects[item]
        np.testing.assert_allclose(obj.mesh.vertices[0], (2, 2, 0), atol=0.05)
        np.testing.assert_allclose(obj.mesh.vertices[12], (1, 1, 0), atol=1e-9)
        self.assertEqual([], self.errors)

    def test_trim_shows_and_cuts_the_piece_and_works_on_other_lines_too(self):
        item, cutter = self._with_a_cutter()
        row, lines = self.window.tool_row, self.window.line_tools
        row.line_actions["trim"].trigger()
        self.assertTrue(lines.trimming)
        self.assertFalse(row.trim.isHidden())
        self.assertTrue(row.line_menu.isHidden())
        self._hover(self._at((1, 0, 0)))
        self._paint()
        generation = self.window.engine.generation
        self._click((1, 0, 0))
        self.assertEqual(generation + 1, self.window.engine.generation)
        obj = self.scene.objects[item]
        self.assertFalse(obj.spline["closed"])
        self.assertLessEqual(max(x for x, _y, _z in obj.mesh.vertices), 1e-9)
        self.assertTrue(lines.trimming)  # ready for the next piece
        self._hover(self._at((0, 2, 0)))
        self._paint()
        self._click((0, 2, 0))  # it touches the ends of the square there
        self.assertAlmostEqual(1.0, max(y for _x, y, _z in self.scene.objects[cutter].mesh.vertices), places=6)
        self.window.engine.undo()
        self.window.engine.undo()
        self.window.refresh_scene()
        self.assertTrue(self.scene.objects[item].spline["closed"])
        self._hover(self._at((0, 2, 0)))
        self._paint()
        self.assertEqual([], self.errors)

    def test_nothing_to_trim_says_so_and_right_click_stops(self):
        item, lines = self._square(), self.window.line_tools
        lines.toggle_trimming()
        before = list(self.scene.objects[item].mesh.vertices)
        self._hover(self._at((1, 0, 0)))
        self._paint()
        self._click((1, 0, 0))
        self.assertIn("crosses another", self.window.statusBar().currentMessage())
        self.assertEqual(before, self.scene.objects[item].mesh.vertices)
        from PySide6.QtCore import Qt
        self._drag(self._at((3, 3, 0)), (0, 0), button=Qt.MouseButton.RightButton)
        self.assertFalse(lines.trimming)
        self.assertEqual([], self.errors)

    def test_add_and_trim_replace_each_other_and_object_level_ends_them(self):
        self._square()
        lines, row = self.window.line_tools, self.window.tool_row
        row.add_point.click()
        lines.toggle_trimming()
        self.assertEqual((False, True), (lines.adding, lines.trimming))
        row.trim.click()
        self.assertIsNone(lines.clicking)
        self.window.set_edit_level("object")
        self.window.line_panel.trim.click()
        self.assertEqual(("vertex", True), (self.scene.selection_mode, lines.trimming))
        self.window.set_edit_level("object")
        self.assertIsNone(lines.clicking)
        self.assertEqual([], self.errors)

    def test_the_row_stays_short_and_the_menus_have_the_tools(self):
        from PySide6.QtWidgets import QMenu
        self._square()
        self._click((1, 1, 0))
        row = self.window.tool_row
        room = row.fontMetrics().horizontalAdvance("n" * 130)
        self.assertLessEqual(row.minimumSizeHint().width(), room)
        menu = QMenu()
        self.window.line_tools.fill_menu(menu)
        names = {item.text(): item for item in menu.actions()}
        self.assertTrue(names["Break"].isEnabled())
        names["Trim"].trigger()
        self.assertTrue(self.window.line_tools.trimming)
        self.assertLessEqual(row.minimumSizeHint().width(), room)

    def test_an_empty_check_box_stands_out_in_the_dark(self):
        from PySide6.QtGui import QColor
        from PySide6.QtWidgets import QCheckBox
        from nexus_studio.appearance import style_sheet
        from nexus_studio.panel_widgets import _STYLE
        for on in (False, True):
            box = QCheckBox("Bold")
            box.setStyleSheet(style_sheet(_STYLE, False))
            box.setChecked(on)
            box.resize(box.sizeHint())
            image = box.grab().toImage()
            light = max(QColor(image.pixel(x, image.height() // 2)).lightness() for x in range(16))
            self.assertGreater(light, 130)


if __name__ == "__main__":
    unittest.main()
