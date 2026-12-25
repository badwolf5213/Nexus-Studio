# SPDX-License-Identifier: GPL-2.0-or-later
"""Cut: following a line over a model as one view shows it, dividing the polygons, and the clicks."""

import importlib.util
import math
import random
import unittest
from unittest.mock import patch

import numpy as np

from nexus_studio.cuts import Surface, cut, position
from nexus_studio.operations import OperationEngine, OperationError
from nexus_studio.scene import MeshData, Scene, SceneError
from nexus_studio.viewport import _default_view
from nexus_studio.viewport_render import _camera, object_world_matrix, pick_scene, project_world_point, screen_matrix
from tests.standalone import test_line_models
from tests.standalone.test_modeling_results import closed
from tests.standalone.test_poly_tools import area, block, grid, size

HAS_QT = importlib.util.find_spec("PySide6") is not None
if HAS_QT:
    from PySide6.QtCore import QPointF
    from PySide6.QtWidgets import QMenu
FLAT = np.array([[100.0, 0, 0, 0], [0, 100.0, 0, 0], [0, 0, 0, 1.0]])  # looks down on a grid, 100 pixels per meter


def spot(surface, x, y, **more):
    """What is under a place on the grid."""
    face = next(index for index, corners in enumerate(surface.mesh.faces)
                if min(surface.mesh.vertices[item][0] for item in corners) <= x <= max(
                    surface.mesh.vertices[item][0] for item in corners) and min(
                    surface.mesh.vertices[item][1] for item in corners) <= y <= max(
                    surface.mesh.vertices[item][1] for item in corners))
    return surface.spot_at(face, 100 * x, 100 * y, **more)


def path(surface, *places):
    spots = [spot(surface, *place) for place in places]
    made = spots[:1]
    for first, last in zip(spots, spots[1:]):
        steps, there = surface.follow(first, last)
        assert there, (first, last)
        made += steps
    return made


class CutTests(unittest.TestCase):
    def _same_picture(self, mesh):
        for index, face in enumerate(mesh.faces):
            np.testing.assert_allclose([mesh.vertices[item][:2] for item in face], mesh.uv_maps["Map"][index], atol=1e-9)

    def test_straight_through_many_polygons_keeps_everything(self):
        mesh = grid()
        made = cut(mesh, path(Surface(mesh, FLAT), (0.0, 0.3), (5.0, 3.7)))
        self.assertEqual(8, len(made))  # five columns and three rows
        self.assertEqual(25 + 8, len(mesh.faces))
        self.assertAlmostEqual(25.0, area(mesh))
        self._same_picture(mesh)
        for index, face in enumerate(mesh.faces):
            middle = np.mean([mesh.vertices[item] for item in face], axis=0)
            source = int(middle[1]) * 5 + int(middle[0])
            self.assertEqual((f"m{source}", 1 << source % 4), (mesh.face_material_ids[index], mesh.face_smoothing[index]))
        for start, end in made:
            for index in (start, end):
                x, y, _z = mesh.vertices[index]
                self.assertAlmostEqual(0.3 + x * 0.68, y)

    def test_points_edges_and_corners(self):
        mesh = grid()
        surface = Surface(mesh, FLAT)
        self.assertEqual(("point", 7), spot(surface, 1.05, 1.04))
        kind, low, high, part = spot(surface, 1.4, 1.05)
        self.assertEqual(("edge", 7, 8), (kind, low, high))
        self.assertAlmostEqual(0.4, part)
        self.assertEqual(0.5, spot(surface, 1.4, 1.05, middle=True)[3])
        self.assertEqual("face", spot(surface, 1.4, 1.4)[0])
        self.assertEqual([("point", 7), ("point", 14), ("point", 21)], path(surface, (0, 0), (3, 3))[1:])
        self.assertEqual(3, len(cut(mesh, path(surface, (0, 0), (3, 3)))))
        self.assertEqual(28, len(mesh.faces))
        with self.assertRaisesRegex(SceneError, "already"):
            cut(mesh, path(Surface(mesh, FLAT), (0, 0), (3, 0)))

    def test_bends_inside_polygons_and_loose_ends(self):
        mesh = grid()
        route = path(Surface(mesh, FLAT), (0.5, 0.5), (1.5, 0.4), (1.5, 2.5), (3.4, 2.5), (3.5, 3.5))
        self.assertEqual("face", route[0][0])
        made = cut(mesh, route)
        self.assertEqual(8, len(made))
        self.assertAlmostEqual(25.0, area(mesh))
        self._same_picture(mesh)
        self.assertEqual(25 + 5, len(mesh.faces))  # the first and last polygon keep their form
        with self.assertRaisesRegex(SceneError, "one edge of a polygon to another"):
            cut(grid(), path(Surface(grid(), FLAT), (0.3, 0.3), (0.6, 0.6)))

    def test_a_closed_line_over_polygons_and_inside_one(self):
        mesh = grid()
        made = cut(mesh, path(Surface(mesh, FLAT), (0.5, 0.5), (2.5, 0.5), (2.5, 2.5), (0.5, 2.5), (0.5, 0.5)), closed=True)
        self.assertEqual(12, len(made))
        self.assertAlmostEqual(25.0, area(mesh))
        self._same_picture(mesh)
        for places in (((0.3, 0.3), (0.7, 0.3), (0.7, 0.8), (0.3, 0.8)), ((0.3, 0.3), (0.5, 0.75), (0.7, 0.4)),
                       ((0.2, 0.2), (0.2, 0.8), (0.8, 0.8), (0.75, 0.3), (0.5, 0.6))):
            mesh = grid()
            made = cut(mesh, path(Surface(mesh, FLAT), *places, places[0]), closed=True)
            self.assertEqual((len(places), 27), (len(made), len(mesh.faces)))
            self.assertAlmostEqual(25.0, area(mesh))
            self._same_picture(mesh)

    def test_crossing_itself_and_damaged_paths_change_nothing(self):
        mesh = grid()
        before = mesh.to_dict()
        surface = Surface(mesh, FLAT)
        with self.assertRaisesRegex(SceneError, "crosses itself"):
            cut(mesh, path(surface, (0, 0.5), (1, 0.5), (1, 0.2), (0, 0.8)))
        good = [("edge", 0, 6, 0.5), ("edge", 1, 7, 0.5)]
        for wrong in ([], good[:1], good * 1 + [("edge", 1, 7, 1.5)], [("edge", 6, 0, 0.5), good[1]], [("edge", 0, 7, 0.5), good[1]],
                      [("point", 99), good[1]], [("point", True), good[1]], [("face", 0, 0.5, math.nan, 0), good[1]],
                      [("dot", 1), good[1]], [good[0], ("edge", 28, 34, 0.5)], "no", [None, None]):
            with self.subTest(wrong), self.assertRaises(SceneError):
                cut(mesh, wrong)
        self.assertEqual(before, mesh.to_dict())

    def test_a_solid_stays_closed_in_perspective_from_random_places(self):
        rng = random.Random(4)
        done = 0
        for trial in range(120):
            scene = Scene()
            obj = scene.add_box("Box", (2, 2, 2), segments=(rng.randint(1, 4),) * 3)
            obj.rotation_degrees = tuple(rng.uniform(-90, 90) for _ in range(3))
            obj.scale = tuple(rng.uniform(0.5, 1.5) for _ in range(3))
            view = _default_view("perspective")
            view.distance = 7.0
            world = object_world_matrix(scene, obj.id)
            surface = Surface(obj.mesh, screen_matrix(view, 500, 400, world))
            for index in range(3):  # the same places as the camera sees
                np.testing.assert_allclose(surface.flat[index], project_world_point(
                    view, 500, 400, tuple((np.array(world) @ (*obj.mesh.vertices[index], 1.0))[:3]))[0], atol=1e-9)
            made, last = [], None
            for _click in range(rng.randint(2, 5)):
                x, y = rng.uniform(180, 320), rng.uniform(130, 270)
                hit = pick_scene(scene, view, 500, 400, x, y, "face")
                found = hit and surface.spot_at(hit[1], x, y, 4.0)
                if not found:
                    continue
                if found[0] == "face":
                    np.testing.assert_allclose(surface.on_screen(position(obj.mesh, found)), (x, y), atol=1e-6)
                steps, there = ([found], True) if last is None else surface.follow(last, found)
                if there:
                    made, last = made + steps, found
            volume = size(obj.mesh)
            try:
                cut(obj.mesh, made)
            except SceneError as exc:
                self.assertRegex(str(exc), "crosses itself|one edge of|at least two|already|different spots")
                continue
            done += 1
            self.assertTrue(closed(obj.mesh))
            self.assertAlmostEqual(volume, size(obj.mesh))
        self.assertGreater(done, 50)

    def test_dented_polygons(self):
        points = [(0, 0, 0), (3, 0, 0), (3, 3, 0), (2, 3, 0), (2, 1, 0), (1, 1, 0), (1, 3, 0), (0, 3, 0)]  # a U
        mesh = MeshData([tuple(map(float, item)) for item in points], [tuple(range(8))])
        surface = Surface(mesh, FLAT)
        self.assertFalse(surface.follow(("edge", 0, 7, 2 / 3), ("edge", 1, 2, 2 / 3))[1])  # over the gap
        cut(mesh, path(surface, (0, 0.5), (3, 0.5)))
        self.assertEqual(2, len(mesh.faces))
        self.assertAlmostEqual(7.0, area(mesh))

    def test_operation_undo_and_refusals(self):
        engine = OperationEngine(Scene())
        item = engine.execute("create_box", {"name": "b", "dimensions": (1.0, 1.0, 1.0)}).created_object_ids[0]
        mesh = engine.scene.objects[item].mesh
        face = mesh.faces[0]
        sides = [["edge", min(pair), max(pair), 0.5] for pair in (face[:2], face[2:4])]
        engine.scene.set_component_selection(item, "face", [0])
        before = engine.scene.to_dict()
        result = engine.execute("cut_polygons", {"object_id": item, "path": sides})
        self.assertEqual(7, len(engine.scene.objects[item].mesh.faces))
        self.assertEqual((1, "face"), (len(result.details["edges"]), engine.scene.selection_mode))
        engine.undo()
        self.assertEqual(before["objects"], engine.scene.to_dict()["objects"])
        with self.assertRaises(OperationError):
            engine.execute("cut_polygons", {"object_id": item, "path": sides[:1]})
        engine.execute("set_objects_frozen", {"object_ids": [item], "frozen": True})
        with self.assertRaisesRegex(OperationError, "frozen"):
            engine.execute("cut_polygons", {"object_id": item, "path": sides})


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class CutWindowTests(unittest.TestCase):
    _tests = test_line_models.LineModelWindowTests
    setUpClass = classmethod(_tests.setUpClass.__func__)
    tearDown, _drag, _view, _hover, _paint = _tests.tearDown, _tests._drag, _tests._view, _tests._hover, _tests._paint
    _right_click = _tests._right_click

    def setUp(self):
        self._tests.setUp(self)
        self.window._run("delete_object", {"object_id": self.box.id})
        self.item = self.scene.add_box("b", (2, 2, 2), segments=(2, 2, 2)).id
        self.scene.set_active(self.item)
        self.window.refresh_scene()
        self._view("perspective")
        self.canvas.state.distance = 5.0
        self.canvas.state.target = (0.0, 0.0, 0.0)
        self.window.set_edit_level("face")
        self.tools, self.row = self.window.drag_tools, self.window.tool_row

    def _mesh(self):
        return self.scene.objects[self.item].mesh

    def _seen(self, *place):
        return project_world_point(self.canvas.state, 500, 400, tuple((np.array(object_world_matrix(
            self.scene, self.item)) @ (*place, 1.0))[:3]))[0]

    def _tap(self, *place):
        point = self._seen(*place)
        self._hover(point)
        self._paint()
        self._drag(point, (0, 0))

    def _near(self):
        """The two sides and the top that the camera sees, as signs of x and y."""
        eye = _camera(self.canvas.state, 500, 400).position
        return math.copysign(1.0, eye[0]), math.copysign(1.0, eye[1])

    def _key(self, key):
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtGui import QKeyEvent
        self.canvas.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier))

    def test_clicking_a_cut_over_two_sides_in_one_undo_step(self):
        x, _y = self._near()
        for level in ("vertex", "edge", "face"):
            with self.subTest(level):
                self.window.set_edit_level(level)
                self.assertFalse(self.row.pulls["cut"].isHidden())
                before, steps = self._mesh().to_dict(), self.window.engine.generation
                self.row.pulls["cut"].click()
                self.assertFalse(self.row.undo_point.isEnabled())
                self._tap(-0.6 * x, -1.0, 1.0)
                self._tap(-0.6 * x, 1.0, 1.0)  # across the top
                self.assertEqual(steps, self.window.engine.generation)
                self.assertTrue(self.row.undo_point.isEnabled())
                self._right_click()
                self.assertEqual(steps + 1, self.window.engine.generation)
                self.assertEqual(24 + 2, len(self._mesh().faces))
                self.assertTrue(closed(self._mesh()))
                self.assertAlmostEqual(8.0, size(self._mesh()))
                self.assertEqual(("cut", level), (self.tools.tool, self.scene.selection_mode))
                self._right_click()  # and the second one stops the tool
                self.assertIsNone(self.tools.tool)
                self.window.undo()
                self.assertEqual(before, self._mesh().to_dict())
        self.assertEqual([], self.errors)

    def test_from_one_side_over_a_corner_to_the_next(self):
        x, y = self._near()
        self.tools.toggle("cut")
        self._tap(x, -0.5 * y, 0.5)
        self._tap(x, y, 0.5)
        self._tap(0.5 * x, y, 0.5)
        self.assertEqual(2, len([spot for spot in self.tools.cutter.path() if spot[0] == "edge"]))
        self.row.done.click()  # keeps the cut
        self.assertIsNone(self.tools.tool)
        self.assertEqual(24 + 1, len(self._mesh().faces))
        self.assertTrue(closed(self._mesh()))
        self.assertEqual([], self.errors)

    def test_a_window_in_one_polygon_and_undo_point(self):
        self.tools.toggle("cut")
        places = ((0.3, 0.3, 1.0), (0.7, 0.3, 1.0), (0.7, 0.7, 1.0), (0.3, 0.7, 1.0))
        for place in places[:3]:
            self._tap(*place)
        self.row.undo_point.click()
        self.assertEqual(2, len(self.tools.cutter.path()))
        self.window.undo()  # also takes back one spot, not the last change
        self.assertEqual(1, len(self.tools.cutter.path()))
        for place in (*places[1:], places[0]):
            self._tap(*place)
        self.assertIsNone(self.tools.cutter.first)
        self.assertEqual(24 + 2, len(self._mesh().faces))
        self.assertTrue(closed(self._mesh()))
        self.assertEqual([], self.errors)

    def test_escape_drops_the_line_and_other_ways_to_stop(self):
        from PySide6.QtCore import Qt
        before = self._mesh().to_dict()
        self.tools.toggle("cut")
        self._tap(-0.6, -1.0, 1.0)
        self._tap(-0.6, 1.0, 1.0)
        self._key(Qt.Key.Key_Backspace)
        self.assertEqual(1, len(self.tools.cutter.path()))
        self._tap(-0.6, 1.0, 1.0)
        self._key(Qt.Key.Key_Escape)
        self.assertEqual(([], "cut"), (self.tools.cutter.path(), self.tools.tool))
        self._key(Qt.Key.Key_Escape)
        self.assertIsNone(self.tools.tool)
        self.assertEqual(before, self._mesh().to_dict())
        self.tools.toggle("cut")
        self._tap(-0.6, -1.0, 1.0)
        self._tap(-0.6, 1.0, 1.0)
        self._key(Qt.Key.Key_Return)
        self.assertEqual(26, len(self._mesh().faces))
        self._tap(0.5, 0.5, 1.0)  # a line with one spot, or one that ends inside, cuts nothing
        self._right_click()
        self.assertEqual(26, len(self._mesh().faces))
        self._tap(0.3, 0.5, 1.0)
        self.window.set_edit_level("object")
        self.assertIsNone(self.tools.tool)
        self.assertEqual([], self.errors)

    def test_behind_the_corner_is_explained_and_a_double_click_finishes(self):
        x, y = self._near()
        self.tools.toggle("cut")
        self._tap(-0.6 * x, -y, 1.0)
        surface = Surface(self._mesh(), np.array([[0.0, 0, 0, 0]] * 2 + [[0, 0, 0, 1.0]]))
        self.assertEqual(([], False), surface.follow(("point", 0), ("point", 1)))
        with patch.object(self.tools.cutter, "_find", return_value=(("point", 0), [], False)):
            self.tools.cutter.press(self.canvas, QPointF(1, 1))
        self.assertIn("leaves the surface", self.window.statusBar().currentMessage())
        self.assertEqual(1, len(self.tools.cutter.path()))
        self._tap(-0.6 * x, y, 1.0)
        self._tap(-0.6 * x, y, 1.0)
        self.assertEqual(26, len(self._mesh().faces))
        self.assertEqual([], self.errors)

    def test_a_change_elsewhere_drops_the_line(self):
        self.tools.toggle("cut")
        self._tap(-0.6, -1.0, 1.0)
        self.window._run("rename_object", {"object_id": self.item, "name": "c"})
        self._paint()
        self.assertIsNone(self.tools.cutter.first)

    def test_buttons_fit_and_show_the_tool(self):
        room = self.row.fontMetrics().horizontalAdvance("n" * 130)
        for level in ("vertex", "edge", "face"):
            self.window.set_edit_level(level)
            self.assertLessEqual(self.row.minimumSizeHint().width(), room, level)
            self.assertIn("Cut", [made.text() for made in self.window.part_tools.fill_menu(QMenu(self.window)).actions()])
            made = self.window.poly_panel.actions["cut"][0]
            made.click()
            self.assertEqual(("cut", True, True), (self.tools.tool, made.isChecked(), self.row.pulls["cut"].isChecked()))
            self.assertLessEqual(self.row.minimumSizeHint().width(), room, level)
            made.click()
            self.assertIsNone(self.tools.tool)
        self.window.set_edit_level("object")
        self.assertTrue(self.row.pulls["cut"].isHidden())


if __name__ == "__main__":
    unittest.main()
