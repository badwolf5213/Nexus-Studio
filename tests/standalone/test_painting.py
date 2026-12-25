# SPDX-License-Identifier: GPL-2.0-or-later
"""Paint: pulling, pushing, smoothing and putting back with a round brush."""

import math
import random
import unittest

import numpy as np

from nexus_studio.cuts import place_on
from nexus_studio.scene import Scene
from nexus_studio.sculpt import Stroke
from nexus_studio.viewport_render import object_world_matrix, project_world_point
from tests.standalone import test_line_models
from tests.standalone.test_cuts import FLAT, HAS_QT
from tests.standalone.test_poly_tools import grid

if HAS_QT:
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtWidgets import QMenu

UP = (0.0, 0.0, 1.0)


def stroke(size=10, **more):
    mesh = grid(size)
    return Stroke(mesh.vertices, mesh.faces, **more)


class BrushTests(unittest.TestCase):
    def test_pull_and_push_make_a_round_hill(self):
        made = stroke()
        self.assertGreater(made.touch("pull", (5, 5, 0), UP, 3.0, 1.0), 20)
        high = made.points[:, 2].reshape(11, 11)
        self.assertEqual(high.max(), high[5, 5])
        self.assertAlmostEqual(0.36, high[5, 5])
        np.testing.assert_allclose(high, high.T)
        np.testing.assert_allclose(high, high[::-1])
        self.assertTrue((np.diff(high[5, 5:9]) <= 0).all())
        self.assertEqual(0.0, high[5, 8])  # the rim of the brush
        np.testing.assert_allclose(made.points[:, :2], made.start[:, :2])
        half = stroke()
        half.touch("push", (5, 5, 0), UP, 3.0, 0.5)
        np.testing.assert_allclose(-0.5 * made.points[:, 2], half.points[:, 2])
        self.assertEqual(set(np.flatnonzero(high.reshape(-1))), set(made.changed()))

    def test_smooth_evens_out_and_keeps_a_flat_surface_and_its_border(self):
        flat = stroke()
        for x in range(0, 11, 2):
            flat.touch("smooth", (x, 0, 0), UP, 4.0, 1.0)
        rim = flat.rim
        self.assertEqual(40, rim.sum())
        np.testing.assert_allclose(flat.points[:, 2], 0.0)
        self.assertTrue((np.abs(flat.points[rim] - flat.start[rim]).max(axis=0) < 0.51).all())
        rough = stroke()
        rng = random.Random(1)
        rough.points[:, 2] = [rng.uniform(-0.2, 0.2) for _ in rough.points]
        before = np.abs(rough.points[:, 2]).mean()
        for _ in range(5):
            rough.touch("smooth", (5, 5, 0), UP, 20.0, 1.0)
        self.assertLess(np.abs(rough.points[:, 2]).mean(), 0.45 * before)

    def test_put_back_and_the_mask(self):
        made = stroke(original=grid(10).vertices)
        made.touch("pull", (5, 5, 0), UP, 3.0, 1.0)
        for _ in range(60):
            made.touch("revert", (5, 5, 0), UP, 4.0, 1.0)
        self.assertLess(np.abs(made.points - made.start).max(), 1e-3)
        mask = np.zeros(121)
        mask[60], mask[61] = 1.0, 0.5
        some = stroke(mask=mask)
        some.touch("pull", (5.5, 5, 0), UP, 3.0, 1.0)
        self.assertEqual([60, 61], some.changed().tolist())
        self.assertAlmostEqual(some.points[60, 2], 2 * some.points[61, 2])
        self.assertEqual(0, some.touch("pull", (0, 0, 0), UP, 1.0, 1.0))

    def test_the_back_of_a_thin_plate_and_an_inside_out_object(self):
        scene = Scene()
        plate = scene.add_box("p", (4, 4, 0.1), segments=(8, 8, 1)).mesh
        top = max(place[2] for place in plate.vertices)
        made = Stroke(plate.vertices, plate.faces)
        made.touch("pull", (0, 0, top), UP, 1.5, 1.0)
        moved = made.points[made.changed()]
        self.assertTrue(len(moved) and (made.start[made.changed()][:, 2] == top).all() and (moved[:, 2] > top).all())
        turned = Stroke(np.array(plate.vertices) * (-1, 1, 1), plate.faces, mirrored=True)
        turned.touch("pull", (0, 0, top), UP, 1.5, 1.0)
        np.testing.assert_allclose(turned.points * (-1, 1, 1), made.points, atol=1e-12)
        far = Stroke(np.array(plate.vertices) + (5000, 5000, 5000), plate.faces)
        np.testing.assert_allclose(far.normals, made.normals, atol=1e-6)

    def test_place_on_a_polygon(self):
        mesh = grid(2)
        np.testing.assert_allclose((1.25, 0.5, 0.0), place_on(mesh, FLAT, 1, 125, 50), atol=1e-12)
        mesh.vertices = [(x, y, x) for x, y, _z in mesh.vertices]
        np.testing.assert_allclose((1.25, 0.5, 1.25), place_on(mesh, FLAT, 1, 125, 50), atol=1e-12)
        mesh.vertices = [(x, 0.0, y) for x, y, _z in mesh.vertices]
        self.assertIsNone(place_on(mesh, FLAT, 1, 125, 50))  # seen from its edge


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class PaintWindowTests(unittest.TestCase):
    _tests = test_line_models.LineModelWindowTests
    setUpClass = classmethod(_tests.setUpClass.__func__)
    tearDown, _drag, _view, _hover, _paint = _tests.tearDown, _tests._drag, _tests._view, _tests._hover, _tests._paint
    _right_click = _tests._right_click

    def setUp(self):
        self._tests.setUp(self)
        self.window._run("delete_object", {"object_id": self.box.id})
        self.item = self.scene.add_box("b", (4, 4, 0.5), segments=(12, 12, 1)).id
        self.scene.set_active(self.item)
        self.window.refresh_scene()
        self._view("top")
        self.canvas.state.distance, self.canvas.state.target = 5.0, (0.0, 0.0, 0.0)
        self.tools, self.row = self.window.drag_tools, self.window.tool_row
        self.painter = self.tools.painter

    def _points(self):
        return np.array(self.scene.objects[self.item].mesh.vertices)

    def _seen(self, x, y):
        place = np.array(object_world_matrix(self.scene, self.item)) @ (x, y, 0.25, 1.0)
        return project_world_point(self.canvas.state, 500, 400, tuple(place[:3]))[0]

    def _brush(self, start, end, **more):
        a, b = self._seen(*start), self._seen(*end)
        self._drag(a, (b[0] - a[0], b[1] - a[1]), **more)

    def test_a_stroke_is_one_step_and_every_mode_works(self):
        self.row.pulls["paint"].click()
        self.assertEqual(("paint", "vertex"), (self.tools.tool, self.scene.selection_mode))
        self.assertAlmostEqual(0.8, self.painter.radius)
        self.assertFalse(self.row.brush_size.isHidden() or self.row.brushes["smooth"].isHidden() or self.row.done.isHidden())
        self.assertTrue(self.row.pulls["target"].isHidden())
        start, steps = self._points(), self.window.engine.generation
        self._hover(self._seen(0, 0))
        self._paint()
        self._brush((-1, 0), (1, 0))
        self.assertEqual(steps + 1, self.window.engine.generation)
        hill = self._points()
        moved = hill[:, 2] - start[:, 2]
        self.assertGreater(moved.max(), 0.05)
        self.assertEqual(0.0, np.abs(moved[start[:, 2] < 0]).max())  # the underside stays
        middle = [index for index, place in enumerate(start) if abs(place[1]) < 1e-9 and place[2] > 0]
        self.assertTrue(all(moved[index] > 0 for index in middle if abs(start[index][0]) < 1))  # no gaps on the way
        self.row.brushes["smooth"].click()
        self._brush((-1, 0), (1, 0))
        self.assertLess(self._points()[:, 2].max(), hill[:, 2].max())
        self.row.brushes["push"].click()
        self._brush((1, 1), (1, 1))
        self.assertLess(self._points()[start[:, 2] > 0][:, 2].min(), 0.25)
        self.row.brushes["revert"].click()
        self.row.brush_strength.setValue(100)
        for _ in range(25):
            self._brush((-1.5, 0), (1.5, 0))
            self._brush((1, 1), (1, 1))
        self.assertLess(np.abs(self._points() - start).max(), 0.01)
        self.window.undo()
        self._right_click()
        self.assertIsNone(self.tools.tool)
        self.assertEqual([], self.errors)

    def test_only_the_selection_changes(self):
        start = self._points()
        self.window.set_edit_level("vertex")
        chosen = [index for index, place in enumerate(start) if place[2] > 0 and place[0] > 0.1]
        self.scene.set_component_selection(self.item, "vertex", chosen)
        self.window.refresh_scene()
        self.tools.toggle("paint")
        self._brush((-1, 0), (1, 0))
        moved = set(np.flatnonzero((self._points() != start).any(axis=1)))
        self.assertTrue(moved and moved <= set(chosen))
        self._brush((-1.9, 0), (-1.9, 0))
        self.assertIn("selection", self.window.statusBar().currentMessage())
        self.assertEqual([], self.errors)

    def test_escape_size_and_too_few_points(self):
        from PySide6.QtCore import QEvent
        from PySide6.QtGui import QKeyEvent
        start, steps = self._points(), self.window.engine.generation
        self.tools.toggle("paint")
        self._brush((-1, 0), (1, 0), release=False)
        self.assertTrue((self._points() != start).any())
        self._paint()
        self.canvas.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
        np.testing.assert_array_equal(start, self._points())
        self.assertEqual((steps, "paint"), (self.window.engine.generation, self.tools.tool))
        both = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
        self._drag(self._seen(0, 0), (40, 0), modifiers=both)
        self.assertAlmostEqual(0.8 * 1.01 ** 40, self.painter.radius)
        self.assertAlmostEqual(self.painter.radius, self.row.brush_size.value() * self.window._unit_to_meters(
            self.window.display_unit), places=3)
        self.assertEqual(steps, self.window.engine.generation)
        self.row.brush_size.setValue(0.05 / self.window._unit_to_meters(self.window.display_unit))
        self._brush((0.17, 0.17), (0.17, 0.17))
        self.assertIn("more segments", self.window.statusBar().currentMessage())
        self.assertEqual(steps, self.window.engine.generation)
        self.window.set_edit_level("object")
        self.assertIsNone(self.tools.tool)
        self.assertEqual([], self.errors)

    def test_a_turned_and_mirrored_object_is_pulled_toward_the_viewer(self):
        obj = self.scene.objects[self.item]
        obj.scale, obj.rotation_degrees = (-1.0, 0.5, 2.0), (0.0, 0.0, 30.0)
        self.window.refresh_scene()
        self.tools.toggle("paint")
        self._brush((0, 0), (0.5, 0))
        self.assertGreater(self._points()[:, 2].max(), 0.26)
        self.assertEqual([], self.errors)

    def test_only_selected_points_are_drawn_while_painting(self):
        from nexus_studio.gpu_viewport import build_mesh_geometry
        from nexus_studio.viewport_render import project_scene
        self.window.set_edit_level("vertex")
        self.scene.set_component_selection(self.item, "vertex", [3, 4])
        everything = len(self._points())
        for all_points, count in ((True, everything), (False, 2)):
            self.assertEqual(count, build_mesh_geometry(self.scene, self.canvas.state, all_points=all_points).point_vertices)
            self.assertEqual(count, len(project_scene(self.scene, self.canvas.state, 500, 400, all_points=all_points).vertices))

    def test_menus_panel_and_room(self):
        room = self.row.fontMetrics().horizontalAdvance("n" * 130)
        self.assertLessEqual(self.row.minimumSizeHint().width(), room)
        for level in ("vertex", "edge", "face"):
            self.window.set_edit_level(level)
            self.assertLessEqual(self.row.minimumSizeHint().width(), room, level)
            self.assertIn("Paint", [made.text() for made in self.window.part_tools.fill_menu(QMenu(self.window)).actions()])
            self.window.poly_panel.actions["paint"][0].click()
            self.assertEqual(("paint", level), (self.tools.tool, self.scene.selection_mode))
            self.assertLessEqual(self.row.minimumSizeHint().width(), room, level)
            self.row.done.click()
            self.assertIsNone(self.tools.tool)


if __name__ == "__main__":
    unittest.main()
