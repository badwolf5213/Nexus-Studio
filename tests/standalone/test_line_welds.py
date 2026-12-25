# SPDX-License-Identifier: GPL-2.0-or-later
"""Weld for lines: joining open ends by dragging, by clicking, and all touching ones at once."""

import importlib.util
import math
import unittest
from unittest.mock import patch

import numpy as np

from nexus_studio import splines
from nexus_studio.soft_selection import world_points
from nexus_studio.viewport_render import object_world_matrix
from tests.standalone import test_line_cuts, test_line_shapes

HAS_QT = importlib.util.find_spec("PySide6") is not None
_lines, _length, _off = test_line_cuts._lines, test_line_cuts._length, test_line_cuts._off


class WeldTests(test_line_cuts._Lines):
    def _weld(self, one, a, other, b, **more):
        done = self.engine.execute("weld_spline_ends", {"object_id": one.id, "point": a, "other_id": other.id,
                                                        "other_point": b, **more})
        obj = self.scene.objects[done.details["object_id"]]
        self.assertIsNone(splines.problem(obj.spline, len(obj.mesh.vertices)))
        return obj, done.details["closed"]

    def _touching(self, obj, **more):
        done = self.engine.execute("weld_touching_ends", {"object_id": obj.id, **more}).details
        self.assertIsNone(splines.problem(obj.spline, len(obj.mesh.vertices)))
        return done

    def test_every_pair_of_ends_joins_and_the_target_stays(self):
        for a in (0, 2):
            for b in (0, 1):
                with self.subTest(a=a, b=b):
                    self.setUp()
                    one = self._line((0, 0), (1, 1), (2, 0))
                    other = self._line((5, 0), (7, 0), position=(1.0, 0.0, 0.0))
                    goal = other.mesh.vertices[3 * b]
                    obj, closed = self._weld(one, a, other, b)
                    self.assertEqual((other.id, False, 4), (obj.id, closed, len(obj.spline["types"])))
                    self.assertNotIn(one.id, self.scene.objects)
                    line, = _lines(obj)
                    self.assertIn(goal, [tuple(point) for point in line.tolist()])
                    world = world_points(object_world_matrix(self.scene, obj.id), line)
                    np.testing.assert_allclose(sorted(world[[0, -1], 0]), sorted((2.0 - a, 8.0 - 2 * b)), atol=1e-9)
                    self.engine.undo()
                    self.assertEqual(2, len(self.scene.objects))

    def test_the_other_object_can_be_kept_and_its_points_stay_in_edit(self):
        one, other = self._line((0, 0), (1, 0)), self._line((3, 0), (4, 0))
        self.scene.set_component_selection(one.id, "vertex", [0])
        obj, _closed = self._weld(one, 1, other, 0, keep_id=one.id)
        self.assertEqual(one.id, obj.id)
        self.assertEqual(("vertex", one.id), (self.scene.selection_mode, self.scene.component_object_id))
        point, = self.scene.selected_vertex_indices
        np.testing.assert_allclose(obj.mesh.vertices[point], (3, 0, 0))

    def test_curves_keep_their_form_when_broken_and_welded_again(self):
        for numbers in ((0,), (1, 3)):
            obj = self._shape("circle", radius=1.0)
            whole, = _lines(obj)
            self._break(obj, *numbers)
            self.assertEqual({"object_id": obj.id, "welds": len(numbers), "closed": True}, self._touching(obj))
            line, = _lines(obj)
            self.assertEqual(4, len(obj.spline["types"]))
            self.assertEqual({"bezier"}, set(obj.spline["types"]))
            self.assertAlmostEqual(_length(whole), _length(line), places=9)
            self.assertLess(_off(line, whole), 1e-9)

    def test_trimmed_lines_become_one_solid_outline(self):
        star, ring = self._shape("star", radius=1.0, inner_radius=0.5), self._shape("circle", radius=0.8)
        ring.position = (0.9, 0.0, 0.0)
        ring.rotation_degrees = (0.0, 0.0, 30.0)
        for obj, inside in ((star, ring), (ring, star)):  # keep the outside of both
            for _again in range(6):
                obj, inside = self.scene.objects[obj.id], self.scene.objects[inside.id]
                spot = self._inside(obj, inside, star.id)
                if spot is None:
                    break
                self._trim(obj, *spot)
        star = self.scene.objects[star.id]
        done = self._touching(star)
        self.assertTrue(done["closed"])
        self.assertEqual([star.id], list(self.scene.objects))
        self.engine.execute("extrude_spline", {"object_id": star.id, "amount": 0.5})
        self.assertEqual(set(), test_line_shapes._open_edges(star.shown_mesh()))

    def _inside(self, obj, other, star_id):
        """A place on ``obj`` within the other shape as it was drawn, or ``None``."""
        line = splines.curve(obj.mesh.vertices, obj.spline)
        world = world_points(object_world_matrix(self.scene, obj.id), line.points)
        middle = (world[:-1] + world[1:]) / 2.0
        if other.id == star_id:
            corners = np.array([(r * math.cos(t), r * math.sin(t)) for r, t in (
                (0.5 if i % 2 else 1.0, math.pi / 2 + math.pi * i / 5) for i in range(10))])
            x, y = middle[:, 0, None], middle[:, 1, None]
            a, b = corners, np.roll(corners, -1, axis=0)
            hit = ((a[:, 1] > y) != (b[:, 1] > y)) & (x < (b[:, 0] - a[:, 0]) * (y - a[:, 1]) / (b[:, 1] - a[:, 1]) + a[:, 0])
            inside = hit.sum(axis=1) % 2 == 1
        else:
            inside = np.linalg.norm(middle[:, :2] - (0.9, 0.0), axis=1) < 0.79
        places = np.flatnonzero(inside)
        if not len(places):
            return None
        found = int(places[len(places) // 2])
        last = line.amounts[found + 1] if line.segments[found + 1] == line.segments[found] else 1.0
        return int(line.segments[found]), float((line.amounts[found] + last) / 2.0)

    def test_only_touching_ends_join_and_three_in_one_spot_leave_one(self):
        one = self._line((0, 0), (1, 0))
        self._line((1, 0), (2, 0))
        self._line((1, 0), (1, 1))
        far = self._line((2.1, 0), (3, 0))
        self.assertEqual(1, self._touching(one)["welds"])
        self.assertEqual(3, len(self.scene.objects))
        self.assertIn(far.id, self.scene.objects)
        with self.assertRaisesRegex(ValueError, "No open ends"):
            self._touching(far)

    def test_a_chain_of_lines_in_and_outside_the_object(self):
        square = self._line((0, 0), (1, 0))
        inside = self._line((1, 1), (1, 0))
        splines.join_lines(self.scene, square.id, [inside.id])
        self.scene.delete_object(inside.id)
        self._line((1, 1), (0, 1))
        self._line((0, 0), (0, 1))
        done = self._touching(square)
        self.assertEqual((4, True), (done["welds"], done["closed"]))
        self.assertEqual([(0, 4, True)], splines.parts_of(square.spline))
        self.assertAlmostEqual(4.0, _length(_lines(square)[0]))

    def test_refusals(self):
        obj, ring = self._line((0, 0), (1, 0), (2, 0)), self._shape("circle")
        for one, a, other, b in ((obj, 0, obj, 0), (obj, 1, obj, 2), (obj, 0, obj, 2), (obj, 0, ring, 0),
                                 (obj, 9, obj, 0)):
            with self.subTest(a=a, b=b), self.assertRaises(ValueError):
                self._weld(one, a, other, b)
        obj = self._line((0, 5), (1, 5))
        model = self._line((1, 5), (2, 5))
        self.engine.execute("extrude_spline", {"object_id": model.id, "amount": 1.0})
        with self.assertRaisesRegex(ValueError, "model made from a line"):
            self._weld(obj, 1, model, 0, keep_id=obj.id)
        with self.assertRaises(ValueError):  # a model shows no line, so it is not taken in unseen
            self._touching(self.scene.objects[obj.id])
        kept, _closed = self._weld(obj, 1, model, 0, keep_id=model.id)  # the model itself can grow
        self.assertEqual(1, len(kept.modifiers))

    def test_smooth_points_beside_a_weld_keep_their_bend(self):
        obj = self._line((0, 0), (1, 1), (2, 0), (3, 1), (4, 0), kind="smooth")
        whole, = _lines(obj)
        self._break(obj, 2)
        self._touching(obj)
        self.assertLess(_off(_lines(obj)[0], whole), 1e-9)


@unittest.skipUnless(HAS_QT, "PySide6 is an optional desktop dependency")
class WeldWindowTests(unittest.TestCase):
    _base = test_line_cuts.LineCutWindowTests
    setUpClass = classmethod(test_line_shapes.LineShapeWindowTests._base._window_tests.setUpClass.__func__)
    setUp, tearDown, _drag, _view, _at = _base.setUp, _base.tearDown, _base._drag, _base._view, _base._at
    _hover, _click, _paint, _add = _base._hover, _base._click, _base._paint, _base._add

    def _start(self, *lines):
        self._view("top")
        made = [self._add(*spots) for spots in lines]
        self.window._set_transform_tool("select")
        self.window.tool_row.points.click()
        self.window.tool_row.line_actions["weld"].trigger()
        self.assertEqual("weld", self.window.line_tools.clicking)
        return made

    def _pull(self, start, end, release=True):
        a, b = self._at(start), self._at(end)
        self._drag(a, (b[0] - a[0], b[1] - a[1]), release=release)

    def test_dragging_one_end_onto_another_joins_the_lines(self):
        other, edited = self._start(((-2, 1), (-1, 1)), ((1, 1), (2, 1), (2, 2)))
        generation = self.window.engine.generation
        self._hover(self._at((1, 1, 0)))
        self._paint()
        self._pull((1, 1, 0), (-1, 1, 0), release=False)
        self._paint()
        self.assertEqual((other, 1), self.window.line_tools.welding["over"])
        self._drag(self._at((-1, 1, 0)), (0, 0))  # let go
        self.assertEqual(generation + 1, self.window.engine.generation)
        self.assertNotIn(other, self.scene.objects)
        obj = self.scene.objects[edited]
        self.assertEqual([(0, 4, False)], splines.parts_of(obj.spline))
        self.assertEqual(("vertex", edited), (self.scene.selection_mode, self.scene.component_object_id))
        self.assertEqual("weld", self.window.line_tools.clicking)  # ready for the next one
        self.window._set_transform_tool("move")
        gizmos = self.canvas._edit_gizmos
        with patch.object(gizmos, "_draw_handles") as arrows:  # they would not react now
            if self.window.line_tools.clicking:
                self._paint()
                arrows.assert_not_called()
            self.window.line_tools.set_clicking(None)
            self._paint()
            arrows.assert_called()
        self.window.line_tools.set_clicking("weld")
        self._pull((-2, 1, 0), (2, 2, 0))  # both ends of the same line
        self.assertTrue(self.scene.objects[edited].spline["closed"])
        self.assertIn("closed", self.window.statusBar().currentMessage())
        self.window.engine.undo()
        self.window.engine.undo()
        self.window.refresh_scene()
        self.assertIn(other, self.scene.objects)
        self._paint()
        self.assertEqual([], self.errors)

    def test_two_clicks_a_click_on_touching_ends_and_a_drag_into_nothing(self):
        other, edited = self._start(((-2, 1), (-1, 1)), ((1, 1), (2, 1), (2, 2)))
        self._pull((1, 1, 0), (0, -1, 0))
        self.assertIsNone(self.window.line_tools.welding["first"])
        self.assertIn(other, self.scene.objects)
        self._click((1, 1, 0))
        self.assertEqual((edited, 0), self.window.line_tools.welding["first"])
        self._paint()
        self._click((-1, 1, 0))
        self.assertNotIn(other, self.scene.objects)
        self.window.line_tools.toggle_welding()
        touching = self._add((-2, 1), (-2, 2))
        self.scene.set_active(edited)
        self.window.refresh_scene()
        self.window.line_tools.toggle_welding()
        self._click((-2, 1, 0))
        self.assertEqual(1, len({edited, touching} & set(self.scene.objects)))
        self.assertEqual([], self.errors)

    def test_weld_touching_button_after_trim(self):
        self._view("top")
        square = self._base._square(self)
        cutter = self._add((0, -3), (0, 3))
        self.scene.set_active(square)
        self.window.refresh_scene()
        row, lines = self.window.tool_row, self.window.line_tools
        lines.toggle_trimming()
        for spot in ((1, 0, 0), (0, 2, 0), (0, -2, 0)):
            self._click(spot)
        lines.toggle_welding()
        self.assertFalse(row.weld_touching.isHidden())
        self.assertTrue(row.trim.isHidden() and row.line_menu.isHidden() and row.soft.isHidden())
        row.weld_touching.click()
        obj = self.scene.objects[square]
        self.assertNotIn(cutter, self.scene.objects)
        self.assertEqual((True, 4), (obj.spline["closed"], len(obj.spline["types"])))
        self.assertIn("solid", self.window.statusBar().currentMessage())
        self.assertEqual([], self.errors)

    def test_escape_right_click_menus_and_a_short_row(self):
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtWidgets import QMenu
        other, edited = self._start(((-2, 1), (-1, 1)), ((1, 1), (2, 1), (2, 2)))
        lines, row = self.window.line_tools, self.window.tool_row
        room = row.fontMetrics().horizontalAdvance("n" * 130)
        self.assertLessEqual(row.minimumSizeHint().width(), room)
        self.assertTrue(lines.press(self.canvas, ("end", edited, 0), QPointF(*self._at((1, 1, 0)))))
        lines.move(QPointF(*self._at((-1, 1, 0))))
        lines.cancel()
        self.assertIsNone(lines.drag)
        self.assertIn(other, self.scene.objects)
        self._drag(self._at((0, -2, 0)), (0, 0), button=Qt.MouseButton.RightButton)
        self.assertIsNone(lines.clicking)
        self.assertLessEqual(row.minimumSizeHint().width(), room)
        menu = QMenu()
        lines.fill_menu(menu)
        next(item for item in menu.actions() if item.text() == "Weld").trigger()
        self.assertEqual("weld", lines.clicking)
        self.assertTrue(self.window.line_panel.weld.isChecked())
        self.assertEqual([], self.errors)


if __name__ == "__main__":
    unittest.main()
