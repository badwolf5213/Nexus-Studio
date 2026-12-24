# SPDX-License-Identifier: GPL-2.0-or-later
"""Array: where the copies go, and its buttons and handles in the window."""

import math
import unittest

import numpy as np

from nexus_studio.arrays import DEFAULTS, MAX_COPIES, Track, turn_around
from nexus_studio.operations import OperationEngine, OperationError
from nexus_studio.scene import Scene, SceneError
from nexus_studio.viewport_render import object_world_matrix
from tests.standalone import test_line_models
from tests.standalone.test_line_models import HAS_QT


class ArrayTests(unittest.TestCase):
    _tests = test_line_models.LineModelTests
    scene, _run, _line, _shape, _world = _tests.scene, _tests._run, _tests._line, _tests._shape, _tests._world

    def setUp(self):
        self.engine = OperationEngine(Scene())

    def _box(self, position=(0.0, 0.0, 0.0), rotation=(0.0, 0.0, 0.0), name="Post"):
        item = self._run("create_shape", kind="box", name=name, settings={}).created_object_ids[0]
        obj = self.scene.objects[item]
        obj.position, obj.rotation_degrees = position, rotation
        return item

    def _array(self, items, kind, **values):
        items = [items] if isinstance(items, str) else items
        return [list(group) for group in self._run("array_objects", object_ids=items, kind=kind, **values).details["copies"]]

    def _spots(self, groups):
        return np.array([[row[3] for row in object_world_matrix(self.scene, group[0])[:3]] for group in groups])

    def _facing(self, groups, axis=0):
        turns = [np.array(object_world_matrix(self.scene, group[0]))[:3, axis] for group in groups]
        return np.array([way / np.linalg.norm(way) for way in turns])

    def test_a_row_and_stairs(self):
        item = self._box((1.0, 2.0, 0.0))
        made = self._array(item, "row", count=4, spacing=0.5, rise=0.2)
        np.testing.assert_allclose([[1.5, 2, .2], [2, 2, .4], [2.5, 2, .6]], self._spots(made), atol=1e-9)
        self.assertEqual((1.0, 2.0, 0.0), self.scene.objects[item].position)
        self.assertEqual([item, *(group[0] for group in made)], self.scene.selected_object_ids)
        self.assertEqual(4, len({obj.name for obj in self.scene.objects.values()}))
        made = self._array(item, "row", axis="Z", count=2, spacing=-1.0, rise=0.5)
        np.testing.assert_allclose([[1.5, 2, -1]], self._spots(made), atol=1e-9)

    def test_a_grid_in_its_own_directions(self):
        item = self._box(rotation=(0.0, 0.0, 90.0))
        ways = np.array(object_world_matrix(self.scene, item))[:3, :3].T.tolist()
        made = self._array(item, "grid", counts=[3, 2, 2], spacings=[1.0, 2.0, 3.0], directions=ways)
        self.assertEqual(11, len(made))
        wanted = {(-2.0 * y, 1.0 * x, 3.0 * z) for x in range(3) for y in range(2) for z in range(2)} - {(0, 0, 0)}
        self.assertEqual(wanted, {tuple((np.round(spot, 6) + 0.0).tolist()) for spot in self._spots(made)})

    def test_a_full_circle_and_part_of_one(self):
        item = self._box((2.0, 0.0, 0.0))
        made = self._array(item, "circle", count=4)
        np.testing.assert_allclose([[0, 2, 0], [-2, 0, 0], [0, -2, 0]], self._spots(made), atol=1e-9)
        np.testing.assert_allclose([[0, 1, 0], [-1, 0, 0], [0, -1, 0]], self._facing(made), atol=1e-9)
        made = self._array(item, "circle", count=3, angle=-90.0, turn=False, rise=0.5)
        half = math.sqrt(2.0)
        np.testing.assert_allclose([[half, -half, .5], [0, -2, 1]], self._spots(made), atol=1e-9)
        np.testing.assert_allclose([[1, 0, 0]] * 2, self._facing(made), atol=1e-9)

    def test_along_a_straight_line_and_a_part_of_it(self):
        path, item = self._line(((0, 0), (10, 0)), closed=False), self._box((5.0, 5.0, 5.0))
        made = self._array(item, "path", path_id=path, count=3)
        np.testing.assert_allclose([[0, 0, 0], [5, 0, 0], [10, 0, 0]], self._spots(made), atol=1e-9)
        self.assertEqual([group[0] for group in made], self.scene.selected_object_ids)
        made = self._array(item, "path", path_id=path, count=2, start=20.0, end=50.0)
        np.testing.assert_allclose([[2, 0, 0], [5, 0, 0]], self._spots(made), atol=1e-9)
        made = self._array(item, "path", path_id=path, count=1)
        np.testing.assert_allclose([[5, 0, 0]], self._spots(made), atol=1e-9)

    def test_copies_follow_corners_and_closed_lines(self):
        path, item = self._line(((0, 0), (2, 0), (2, 2), (0, 2))), self._box()
        made = self._array(item, "path", path_id=path, count=8)
        np.testing.assert_allclose([[0, 0], [1, 0], [2, 0], [2, 1], [2, 2], [1, 2], [0, 2], [0, 1]],
                                   self._spots(made)[:, :2], atol=1e-9)
        s = math.sqrt(0.5)
        np.testing.assert_allclose([[s, -s], [1, 0], [s, s], [0, 1], [-s, s], [-1, 0], [-s, -s], [0, -1]],
                                   self._facing(made)[:, :2], atol=1e-9)
        made = self._array(item, "path", path_id=path, count=4, turn=False)
        np.testing.assert_allclose([[1, 0, 0]] * 4, self._facing(made), atol=1e-9)

    def test_posts_stay_upright_on_a_slope_and_follow_a_loop(self):
        path, item = self._line(((0, 0), (4, 0), (4, 4)), closed=False), self._box()
        self.scene.objects[path].rotation_degrees = (20.0, 10.0, 0.0)
        made = self._array(item, "path", path_id=path, count=5)
        np.testing.assert_allclose([[0, 0, 1]] * 5, self._facing(made, 2), atol=1e-9)
        ring = self._shape("circle", radius=3.0)
        self.scene.objects[ring].rotation_degrees = (90.0, 0.0, 0.0)
        made = self._array(item, "path", path_id=ring, count=12)
        spots, facing = self._spots(made), self._facing(made)
        np.testing.assert_allclose(3.0, np.linalg.norm(spots, axis=1), atol=0.01)
        np.testing.assert_allclose(0.0, (spots * facing).sum(axis=1), atol=0.05)  # along the ring
        self.assertLess(facing[:, 2].min(), -0.95)  # they tip over with it

    def test_curves_are_measured_along_the_curve(self):
        ring = self._shape("circle", radius=2.0)
        self.assertAlmostEqual(4.0 * math.pi, Track(self.scene, ring).length, delta=0.01)
        spots = self._spots(self._array(self._box(), "path", path_id=ring, count=6))
        gaps = np.linalg.norm(spots - np.roll(spots, 1, axis=0), axis=1)
        np.testing.assert_allclose(2.0, gaps, atol=0.01)

    def test_several_objects_groups_and_links_stay_together(self):
        a, b = self._box((0.0, 0.0, 0.0)), self._box((0.0, 3.0, 0.0))
        made = self._array([a, b], "row", count=3, spacing=2.0)
        self.assertEqual([2, 2], [len(group) for group in made])
        np.testing.assert_allclose([4, 3, 0], self.scene.objects[made[1][1]].position, atol=1e-9)
        group = self._run("group_objects", object_ids=[a, b]).created_object_ids[0]
        count = len(self.scene.objects)
        made = self._array(group, "circle", count=5, center=(5.0, 0.0, 0.0))
        self.assertEqual(count + 4 * 3, len(self.scene.objects))
        self.assertEqual(4, len(made))
        parent = self._box((1.0, 1.0, 1.0), (0.0, 0.0, 45.0))
        self.scene.objects[parent].scale = (2.0, 2.0, 2.0)
        child = self._box((1.0, 0.0, 0.0))
        self.scene.objects[child].parent_id = parent
        before = np.array(object_world_matrix(self.scene, child))
        made = self._array(child, "row", count=2, spacing=3.0)
        after = np.array(object_world_matrix(self.scene, made[0][0]))
        np.testing.assert_allclose(before[:3, :3], after[:3, :3], atol=1e-7)
        np.testing.assert_allclose(before[:3, 3] + (3, 0, 0), after[:3, 3], atol=1e-7)

    def test_one_undo_step_and_large_arrays(self):
        item = self._box()
        self._array(item, "grid", counts=[10, 10, 5])
        self.assertEqual(MAX_COPIES, len(self.scene.objects))
        self.assertTrue(self.engine.undo())
        self.assertEqual([item], list(self.scene.objects))

    def test_wrong_requests_change_nothing(self):
        item, path = self._box(), self._line(((0, 0), (1, 0)), closed=False)
        before = self.scene.to_dict()
        for kind, values in (("spiral", {}), ("row", {"count": 1}), ("row", {"count": 2.0}), ("row", {"spacing": 0.0}),
                             ("row", {"spacing": float("nan")}), ("row", {"angle": 3.0}), ("row", {"axis": "Q"}),
                             ("row", {"count": MAX_COPIES + 1}), ("grid", {"counts": [1, 1, 1]}),
                             ("grid", {"counts": [2, 1]}), ("grid", {"spacings": [0, 1, 1]}), ("circle", {"angle": 0.0}),
                             ("circle", {"angle": 400.0}), ("circle", {"turn": 1}), ("circle", {"turn": False}),
                             ("path", {}), ("path", {"path_id": item}), ("path", {"path_id": path, "start": 60.0, "end": 50.0}),
                             ("row", {"directions": [[1, 0, 0], [1, 0, 0], [0, 0, 1]]})):
            with self.subTest(kind=kind, **values), self.assertRaises((OperationError, SceneError)):
                self._array(item, kind, **values)
        for items in ([], ["no"]):
            with self.assertRaises((OperationError, SceneError)):
                self._array(items, "row")
        with self.assertRaises((OperationError, SceneError)):
            self._array([item, path], "path", path_id=path)
        self.assertEqual(before, self.scene.to_dict())

    def test_a_turn_goes_counterclockwise(self):
        np.testing.assert_allclose([0, 1, 0], turn_around((0, 0, 2), 90.0) @ (1, 0, 0), atol=1e-12)


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class ArrayWindowTests(unittest.TestCase):
    _tests = test_line_models.LineModelWindowTests
    setUpClass = classmethod(_tests.setUpClass.__func__)
    setUp, tearDown, _drag, _view, _at, _hover, _click, _paint, _right_click = (
        _tests.setUp, _tests.tearDown, _tests._drag, _tests._view, _tests._at, _tests._hover, _tests._click, _tests._paint,
        _tests._right_click)

    def _begin(self, kind=None, distance=14.0):
        """A small box, selected, with Array running."""
        window = self.window
        for old in list(self.scene.objects):
            if old in self.scene.objects:  # a group takes along what is in it
                window._run("delete_object", {"object_id": old})
        self.item = window._run("create_shape", {"kind": "box", "name": "Post", "settings": {
            "width": 0.5, "depth": 0.5, "height": 1.0}}).created_object_ids[0]
        self.canvas.state.distance = distance
        window.snap_toggle.setChecked(False)
        self.tool, self.row = window.drag_tools.array, window.tool_row
        self.steps = len(window.engine._undo)
        if kind:
            self._choose(kind)
        return self.item

    def _choose(self, name):
        next(action for action in self.row.array.menu().actions() if action.text() == name).trigger()

    def _handles(self):
        return {what[6:]: spot for what, spot, *_rest in self.window.drag_tools.handles(self.canvas)}

    def _one_step(self):
        self.assertEqual(self.steps + 1, len(self.window.engine._undo))
        self.assertEqual([], self.errors)

    def test_a_row_shows_at_once_and_its_squares_change_it(self):
        for view in ("perspective", "front"):
            with self.subTest(view):
                self._view(view)
                self._begin("Row")
                self.assertEqual((3, "Row"), (len(self.scene.objects), self.row.array.text()))
                self.assertEqual({"count", "spacing", "rise"}, set(self._handles()))
                a, b = self._handles()["spacing"], self._handles()["count"]
                self._drag(b, (1.3 * (b[0] - a[0]), 1.3 * (b[1] - a[1])))
                self.assertGreater(self.tool.values["count"], 3)
                self.assertEqual(self.tool.values["count"], len(self.scene.objects))
                gap = self.tool.values["spacing"]
                self._drag(self._handles()["spacing"], (0.4 * (b[0] - a[0]), 0.4 * (b[1] - a[1])))
                self.assertGreater(self.tool.values["spacing"], gap)
                self._drag(self._handles()["rise"], (0, -40))
                self.assertGreater(self.tool.values["rise"], 0.05)
                self._paint()
                self._one_step()
                self.row.done.click()
                self.assertIsNone(self.window.drag_tools.tool)
                self.window.undo()
                self.assertEqual([self.item], list(self.scene.objects))
                self.window._run("delete_object", {"object_id": self.item})

    def test_the_preview_hides_or_adds_and_escape_puts_it_back(self):
        from PySide6.QtCore import QPointF
        self._view("front")
        self._begin("Row")
        tools, places = self.window.drag_tools, {k: v.position for k, v in self.scene.objects.items()}
        a, b = self._handles()["spacing"], self._handles()["count"]
        tools.press(self.canvas, QPointF(*b))
        tools.move(QPointF(b[0] + 2 * (b[0] - a[0]), b[1]))
        self.assertIn("Count", tools.readout())
        self.assertTrue(tools.drag["ghosts"])
        self._paint()
        tools.move(QPointF(b[0] - (b[0] - a[0]), b[1]))
        self.assertEqual(1, sum(obj.hidden for obj in self.scene.objects.values()))
        tools.cancel()
        self.assertEqual(places, {k: v.position for k, v in self.scene.objects.items()})
        self.assertFalse(any(obj.hidden for obj in self.scene.objects.values()))
        self.assertEqual("array", tools.tool)
        self._one_step()

    def test_a_grid(self):
        self._view("top")
        self._begin("Grid")
        self.assertEqual(9, len(self.scene.objects))
        self.assertFalse(any(count.isHidden() for count in self.row.array_counts))
        self.row.array_counts[2].setValue(2)
        self.assertEqual(18, len(self.scene.objects))
        for name, way in (("spacing 0", (30, 0)), ("spacing 1", (0, -30))):
            before = self.tool.values["spacings"][int(name[-1])]
            self._drag(self._handles()[name], way)
            self.assertGreater(self.tool.values["spacings"][int(name[-1])], before)
        self._drag(self._handles()["count 0"], (-400, 0))
        self.assertEqual((1, 3, 2), self.tool.values["counts"])
        for index in (1, 2):
            self.row.array_counts[index].setValue(1)
        self.assertEqual(2, math.prod(self.tool.values["counts"]))  # never fewer than two
        self.assertEqual(2, self.row.array_counts[2].value())
        self._paint()
        self._one_step()

    def test_a_circle(self):
        for view in ("top", "perspective"):
            with self.subTest(view):
                self._view(view)
                self._begin("Circle")
                self.assertEqual(6, len(self.scene.objects))
                self.assertEqual({"center", "angle", "count", "rise"}, set(self._handles()))
                center = self.tool.values["center"]
                a, b = self._at(center), self._at((center[0] + 0.5, center[1] + 0.5, center[2]))
                self._drag(self._handles()["center"], (b[0] - a[0], b[1] - a[1]))
                np.testing.assert_allclose(np.add(center, (0.5, 0.5, 0.0)), self.tool.values["center"], atol=0.05)
                self._drag(self._handles()["angle"], (25, 25))
                self.assertLess(abs(self.tool.values["angle"]), 360.0)
                self.tool.change(angle=360.0)
                self.row.array_counts[0].setValue(8)
                self.assertEqual(8, len(self.scene.objects))
                self.row.array_turn.click()
                self.assertFalse(self.tool.values["turn"])
                self._paint()
                self._one_step()
                self.row.mirror_cancel.click()
                self.assertEqual([self.item], list(self.scene.objects))
                self.assertIsNone(self.window.drag_tools.tool)

    def test_the_angle_follows_the_mouse_around(self):
        from PySide6.QtCore import QPointF
        self._view("top")
        self._begin("Circle")
        self.tool.change(center=(0.0, 0.0, 0.0), angle=90.0, turn=True)
        self.tool.change(center=(2.0, 0.0, 0.0))
        tools, middle = self.window.drag_tools, self._at((2.0, 0.0, 0.0))
        spot = self._handles()["angle"]
        out = (spot[0] - middle[0], spot[1] - middle[1])
        tools.press(self.canvas, QPointF(*spot))
        for degrees in range(5, 181, 5):  # counterclockwise on the screen
            c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
            tools.move(QPointF(middle[0] + c * out[0] + s * out[1], middle[1] - s * out[0] + c * out[1]))
        self.assertEqual("Angle 270\u00b0", tools.readout())
        tools.finish()
        self.assertEqual(270.0, self.tool.values["angle"])
        self.tool.change(angle=360.0)
        for way in (-10, 10):  # a full circle opens both ways
            tools.press(self.canvas, QPointF(*self._handles()["angle"]))
            spot = self._handles()["angle"]
            c, s = math.cos(math.radians(way)), math.sin(math.radians(way))
            out = (spot[0] - middle[0], spot[1] - middle[1])
            tools.move(QPointF(middle[0] + c * out[0] + s * out[1], middle[1] - s * out[0] + c * out[1]))
            self.assertAlmostEqual(-350.0 if way > 0 else 350.0, tools.drag["values"]["angle"], delta=1.0)
            tools.cancel()

    def test_pick_center_uses_another_object(self):
        self._view("top")
        self._begin()
        table = self.window._run("create_shape", {"kind": "box", "name": "Table", "settings": {}}).created_object_ids[0]
        self.window._run("move_object", {"object_id": table, "delta": (2.0, 1.0, 0.0)})
        self.scene.set_object_selection([self.item], self.item)
        self.window.refresh_scene()
        self.steps = len(self.window.engine._undo)
        self._choose("Circle")
        self.row.array_pick.click()
        self.assertTrue(self.row.array_pick.isChecked())
        self._click((2.0, 1.0, 1.0))
        np.testing.assert_allclose((2.0, 1.0), self.tool.values["center"][:2], atol=1e-9)
        self.assertFalse(self.row.array_pick.isChecked())
        self.assertEqual("array", self.window.drag_tools.tool)
        self._one_step()

    def _path(self):
        self._begin()
        self.path = self.window._run("create_spline", {"name": "Path", "closed": False, "points": [
            [(x, -1.5, 0.0), "corner", (x, -1.5, 0.0), (x, -1.5, 0.0)] for x in (-2.0, 2.0)]}).created_object_ids[0]
        self.scene.set_object_selection([self.item], self.item)
        self.window.refresh_scene()
        self.steps = len(self.window.engine._undo)
        self._choose("Along a Line")

    def test_along_a_line(self):
        self._view("top")
        self._path()
        self.assertTrue(self.row.array_pick.isChecked())
        self.assertEqual(2, len(self.scene.objects))
        self.assertTrue(self.row.array_exact.isHidden())
        self._click((0.0, 0.0, 1.0))  # the box itself is no line
        self.assertTrue(self.row.array_pick.isChecked())
        self._click((1.0, -1.5, 0.0))
        self.assertEqual((7, 5), (len(self.scene.objects), len(self.scene.selected_object_ids)))
        a, b = self._at((-2.0, -1.5, 0.0)), self._at((-1.0, -1.5, 0.0))
        self._drag(self._handles()["start"], (b[0] - a[0], 0))
        self.assertAlmostEqual(25.0, self.tool.values["start"], delta=2.0)
        self._drag(self._handles()["count"], (0, -60))
        self.assertGreater(self.tool.values["count"], 5)
        self.tool.change(start=0.0, end=100.0, count=5)
        field = self.row.array_panel.fields["spacing"][1]
        self.row.array_panel.refresh()
        self.assertAlmostEqual(1.0, field.value() * self.row.array_panel._factor())
        field.setValue(1.5 / self.row.array_panel._factor())
        self.assertEqual((3, 75.0), (self.tool.values["count"], self.tool.values["end"]))
        self._paint()
        self._one_step()

    def test_a_line_is_needed_and_leaving_before_choosing_changes_nothing(self):
        self._begin()
        self._choose("Along a Line")
        self.assertEqual(1, len(self.errors))
        self.assertIsNone(self.window.drag_tools.tool)
        self.errors.clear()
        self._path()
        self.row.mirror_cancel.click()
        self.assertIsNone(self.window.drag_tools.tool)
        self.assertEqual(self.steps, len(self.window.engine._undo))
        self.assertEqual({self.item, self.path}, set(self.scene.objects))

    def test_another_kind_replaces_the_first(self):
        self._begin("Row")
        self._choose("Grid")
        self.assertEqual((9, "grid"), (len(self.scene.objects), self.tool.kind))
        self._choose("Circle")
        self.assertEqual((6, "circle"), (len(self.scene.objects), self.tool.kind))
        self._one_step()

    def test_exact_values_and_axis(self):
        self._begin("Row")
        panel = self.row.array_panel
        panel.fields["rise"][1].setValue(0.25 / panel._factor())
        self.assertAlmostEqual(0.25, self.tool.values["rise"])
        next(action for action in self.row.array_axis.menu().actions() if action.text() == "Y").trigger()
        self.assertEqual("Y", self.tool.values["axis"])
        self.assertTrue(panel.fields["angle"][1].isHidden())
        panel.fields["rise"][1].setValue(0.0)
        panel.fields["spacing"][1].setValue(0.0)  # refused: all copies on one spot
        self.assertEqual(1, len(self.errors))
        self.assertGreater(panel.fields["spacing"][1].value(), 0.0)
        self.assertEqual(3, len(self.scene.objects))

    def test_right_click_keeps_and_escape_takes_back(self):
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtGui import QKeyEvent
        self._begin("Row")
        self._right_click()
        self.assertEqual((None, 3), (self.window.drag_tools.tool, len(self.scene.objects)))
        self.window.undo()
        self.scene.set_object_selection([self.item], self.item)
        self.window.refresh_scene()
        self._choose("Row")
        self.canvas.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
        self.assertEqual((None, 1), (self.window.drag_tools.tool, len(self.scene.objects)))
        self.assertEqual([], self.errors)

    def test_undo_and_another_selection_end_the_tool(self):
        self._begin("Row")
        self.window.undo()
        self.assertEqual((None, 1), (self.window.drag_tools.tool, len(self.scene.objects)))
        self.scene.set_object_selection([self.item], self.item)
        self.window.refresh_scene()
        self._choose("Row")
        self.scene.set_object_selection([self.item], self.item)
        self.window.refresh_scene()
        self.assertEqual((None, 3), (self.window.drag_tools.tool, len(self.scene.objects)))

    def test_menu_groups_protected_and_the_width_of_the_row(self):
        self._begin()
        room = self.row.fontMetrics().horizontalAdvance("n" * 130)
        self.assertLessEqual(self.row.minimumSizeHint().width(), room)
        menu = self.window.object_context_menu(self.item)
        array = next(action for action in menu.actions() if action.text() == "Array").menu()
        self.assertEqual(["Row", "Grid", "Circle", "Along a Line"], [action.text() for action in array.actions()])
        group = self.window._run("group_objects", {"object_ids": [self._begin()]}).created_object_ids[0]
        self.assertIn(group, self.scene.selected_object_ids)
        for kind in ("Row", "Grid", "Circle"):
            self._choose(kind)
            self.assertLessEqual(self.row.minimumSizeHint().width(), room, kind)
        self.row.mirror_cancel.click()
        self._begin()
        self.window.engine.protect(self.item)  # copying leaves it as it is
        self._choose("Row")
        self.assertEqual(3, len(self.scene.objects))
        self.assertEqual([], self.errors)


if __name__ == "__main__":
    unittest.main()
