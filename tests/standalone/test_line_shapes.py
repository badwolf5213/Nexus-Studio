# SPDX-License-Identifier: GPL-2.0-or-later
"""Ellipse, Polygon, Star, Helix and Text lines, and rounding off corners with Fillet."""

import importlib.util
import json
import math
from pathlib import Path
import unittest

import numpy as np

from nexus_studio import line_corners, splines
from nexus_studio.operations import OperationEngine
from nexus_studio.scene import Scene
from nexus_studio.shapes import fitted_settings, size_handles
from nexus_studio.soft_selection import world_points
from nexus_studio.viewport_render import object_world_matrix
from tests.standalone import test_shape_drawing, test_splines

_FONT = Path(r"C:\Windows\Fonts\arial.ttf")
HAS_QT = importlib.util.find_spec("PySide6") is not None


def _line_of(obj):
    return splines.curve(obj.mesh.vertices, obj.spline).points


def _area(points):
    x, y = points[:, 0], points[:, 1]
    return float((x[:-1] * y[1:] - x[1:] * y[:-1]).sum() / 2.0)


def _knots(obj):
    return np.array(obj.mesh.vertices[::3])


class LineShapeTests(unittest.TestCase):
    def setUp(self):
        self.scene = Scene()
        self.engine = OperationEngine(self.scene)

    def _shape(self, kind, **settings):
        made = self.engine.execute("create_shape", {"kind": kind, "name": kind, "settings": settings})
        return self.scene.objects[made.created_object_ids[0]]

    def test_ellipse_is_round_and_has_its_size(self):
        line = _line_of(self._shape("ellipse", width=4.0, depth=2.0))
        np.testing.assert_allclose((line[:, 0] / 2.0) ** 2 + line[:, 1] ** 2, 1.0, atol=1e-3)
        self.assertGreater(_area(line), 0.0)  # counterclockwise, like the other shapes

    def test_polygon_has_its_sides_stands_flat_and_rounds_its_corners(self):
        for sides in (3, 5, 6, 12):
            with self.subTest(sides=sides):
                obj = self._shape("polygon", radius=2.0, sides=sides)
                knots = _knots(obj)
                self.assertEqual((sides, True), (len(knots), obj.spline["closed"]))
                np.testing.assert_allclose(np.linalg.norm(knots, axis=1), 2.0)
                low = np.sort(knots[:, 1])
                self.assertAlmostEqual(low[0], low[1])  # a side lies at the bottom
                self.assertGreater(_area(_line_of(obj)), 0.0)
        obj = self._shape("polygon", radius=1.0, sides=4, corner_radius=0.2)
        line, side = _line_of(obj), math.sqrt(2.0)
        self.assertEqual(8, len(obj.spline["types"]))
        self.assertAlmostEqual(side * side - (4.0 - math.pi) * 0.04, _area(line), places=2)
        obj = self._shape("polygon", radius=1.0, sides=4, corner_radius=9.0)  # as round as it gets: a circle
        self.assertEqual(4, len(obj.spline["types"]))
        np.testing.assert_allclose(np.linalg.norm(_line_of(obj), axis=1), side / 2.0, rtol=1e-3)
        self.assertAlmostEqual(side / 2.0, obj.shape["settings"]["corner_radius"])

    def test_star_has_tips_inner_corners_twist_and_rounding(self):
        obj = self._shape("star", radius=2.0, inner_radius=1.0, points=5)
        away = np.linalg.norm(_knots(obj), axis=1)
        np.testing.assert_allclose(away[::2], 2.0)
        np.testing.assert_allclose(away[1::2], 1.0)
        np.testing.assert_allclose((0.0, 2.0, 0.0), obj.mesh.vertices[0], atol=1e-9)
        turned = self._shape("star", radius=2.0, inner_radius=1.0, points=5, twist=20.0)
        np.testing.assert_allclose(_knots(obj)[::2], _knots(turned)[::2])
        self.assertFalse(np.allclose(_knots(obj)[1::2], _knots(turned)[1::2]))
        for settings in ({"tip_rounding": 0.1}, {"inner_rounding": 0.1}, {"tip_rounding": 0.05, "inner_rounding": 0.2},
                         {"tip_rounding": 50.0, "inner_rounding": 50.0}, {"tip_rounding": 50.0}):
            with self.subTest(settings=settings):
                made = self._shape("star", radius=2.0, inner_radius=1.0, points=5, **settings)
                line = _line_of(made)
                self.assertTrue(made.spline["closed"])
                self.assertGreater(_area(line), 0.0)
                self.assertLess(np.linalg.norm(line, axis=1).max(), 2.0 + 1e-6)
                kept = made.shape["settings"]
                self.assertLess(max(kept["tip_rounding"], kept["inner_rounding"]), 3.0)

    def test_helix_climbs_evenly_turns_both_ways_and_narrows(self):
        line = _line_of(self._shape("helix", radius=1.0, top_radius=1.0, height=3.0, turns=2.5))
        np.testing.assert_allclose(np.linalg.norm(line[:, :2], axis=1), 1.0, rtol=1e-3)
        np.testing.assert_allclose((-1.5, 1.5), (line[0, 2], line[-1, 2]))
        self.assertTrue((np.diff(line[:, 2]) > 0.0).all())
        turned = np.unwrap(np.arctan2(line[:, 1], line[:, 0]))
        self.assertAlmostEqual(5.0 * math.pi, turned[-1] - turned[0], places=5)
        np.testing.assert_allclose((turned - turned[0]) / (5.0 * math.pi), (line[:, 2] + 1.5) / 3.0, atol=2e-3)
        other = _line_of(self._shape("helix", radius=1.0, top_radius=1.0, height=3.0, turns=2.5, clockwise=True))
        np.testing.assert_allclose(other, line * (1.0, -1.0, 1.0), atol=1e-9)
        cone = _line_of(self._shape("helix", radius=1.0, top_radius=0.0, height=0.0, turns=4.0))
        self.assertAlmostEqual(0.0, np.linalg.norm(cone[-1]))
        self.assertEqual(0.0, np.ptp(cone[:, 2]))
        for bias in (-100.0, 40.0, 100.0):
            line = _line_of(self._shape("helix", height=3.0, turns=3.0, bias=bias))
            self.assertTrue((np.diff(line[:, 2]) >= -1e-12).all())
            self.assertGreater(float(np.median(line[:, 2])) * bias, 0.0)

    def test_sweep_makes_a_spring_and_extrude_makes_solids(self):
        obj = self._shape("helix", radius=1.0, top_radius=1.0, height=3.0, turns=3.0)
        self.engine.execute("sweep_spline", {"object_id": obj.id, "radius": 0.1})
        mesh = obj.shown_mesh()
        spots = np.array(mesh.vertices)
        away = np.linalg.norm(spots[:, :2], axis=1)
        self.assertLess(away.max(), 1.11)
        self.assertGreater(away.min(), 0.88)
        self.assertEqual(set(), _open_edges(mesh))
        self.engine.execute("set_shape", {"object_id": obj.id, "settings": {"turns": 5.0}})
        self.assertGreater(len(obj.shown_mesh().faces), len(mesh.faces))
        for kind, settings in (("star", {"tip_rounding": 0.05}), ("polygon", {"corner_radius": 0.1}), ("ellipse", {})):
            with self.subTest(kind=kind):
                obj = self._shape(kind, **settings)
                self.engine.execute("extrude_spline", {"object_id": obj.id, "amount": 0.5})
                self.assertEqual(set(), _open_edges(obj.shown_mesh()))

    def test_settings_survive_saving_and_bad_ones_are_refused(self):
        obj = self._shape("helix", turns=2.0, clockwise=True)
        star = self._shape("star", points=7)
        again = Scene.from_dict(json.loads(json.dumps(self.scene.to_dict())))
        self.assertEqual(("helix", obj.shape["settings"]), again.shape_settings(obj.id))
        self.assertEqual(7, again.shape_settings(star.id)[1]["points"])
        for kind, settings in (("helix", {"clockwise": 1}), ("helix", {"turns": 0.0}), ("star", {"points": 2}),
                               ("polygon", {"sides": 2.5}), ("text", {"text": "  "}), ("text", {"text": 5}),
                               ("text", {"text": "a\nb"}), ("text", {"text": "x" * 257}), ("ellipse", {"width": 0.0})):
            with self.subTest(kind=kind, settings=settings), self.assertRaises(ValueError):
                fitted_settings(kind, settings)

    def test_handles_lie_on_the_shapes(self):
        for kind, settings in (("ellipse", {}), ("polygon", {"sides": 5, "corner_radius": 0.0}),
                               ("star", {"twist": 15.0}), ("helix", {"top_radius": 0.2, "turns": 2.75})):
            obj = self._shape(kind, **settings)
            line = _line_of(obj)
            for handle in size_handles(kind, obj.shape["settings"]):
                if handle.key == "height":
                    continue
                with self.subTest(kind=kind, key=handle.key):
                    away = np.linalg.norm(line - handle.place, axis=1).min()
                    self.assertLess(away, 1e-3)
                    before, amount = obj.shape["settings"][handle.key], 0.01
                    moved = fitted_settings(kind, {**obj.shape["settings"], handle.key: before + amount * handle.ratio})
                    after = next(item for item in size_handles(kind, moved) if item.key == handle.key)
                    np.testing.assert_allclose(np.subtract(after.place, handle.place),
                                               np.multiply(handle.direction, amount), atol=1e-9)


def _open_edges(mesh):
    seen = {}
    for face in mesh.faces:
        for edge in zip(face, face[1:] + face[:1]):
            seen[tuple(sorted(edge))] = seen.get(tuple(sorted(edge)), 0) + 1
    return {edge for edge, count in seen.items() if count != 2}


class FilletTests(unittest.TestCase):
    setUp = LineShapeTests.setUp

    def _line(self, spots, closed=False, kinds=None):
        points = [(spot, kind, spot, spot) for spot, kind in zip(spots, kinds or ["corner"] * len(spots))]
        made = self.engine.execute("create_spline", {"name": "L", "points": points, "closed": closed})
        return self.scene.objects[made.created_object_ids[0]]

    def _square(self):
        return self._line([(0, 0, 0), (2, 0, 0), (2, 2, 0), (0, 2, 0)], True)

    def _fillet(self, obj, numbers, radius):
        return self.engine.execute("fillet_spline_points", {"object_id": obj.id, "points": numbers, "radius": radius})

    def test_one_corner_becomes_an_exact_arc_and_undo_brings_it_back(self):
        obj = self._square()
        before = list(obj.mesh.vertices)
        self._fillet(obj, [1], 0.5)
        self.assertEqual(5, len(obj.spline["types"]))
        np.testing.assert_allclose(_knots(obj)[1:3], [(1.5, 0, 0), (2, 0.5, 0)], atol=1e-9)
        line = _line_of(obj)
        bend = line[(line[:, 0] > 1.5 + 1e-9) & (line[:, 1] < 0.5 - 1e-9)]
        np.testing.assert_allclose(np.linalg.norm(bend - (1.5, 0.5, 0.0), axis=1), 0.5, rtol=1e-3)
        self.engine.undo()
        self.assertEqual(before, self.scene.objects[obj.id].mesh.vertices)

    def test_too_large_a_radius_goes_as_far_as_it_can_without_double_points(self):
        obj = self._square()
        self._fillet(obj, [0, 1, 2, 3], 50.0)
        self.assertEqual(4, len(obj.spline["types"]))
        np.testing.assert_allclose(np.linalg.norm(_line_of(obj) - (1, 1, 0), axis=1), 1.0, rtol=1e-3)
        obj = self._square()
        self._fillet(obj, [1], 50.0)  # reaches both neighbors, which stay sharp corners
        self.assertEqual(3, len(obj.spline["types"]))
        np.testing.assert_allclose(sorted(map(tuple, _knots(obj))), [(0, 0, 0), (0, 2, 0), (2, 2, 0)], atol=1e-9)
        self.engine.execute("extrude_spline", {"object_id": obj.id, "amount": 1.0})
        self.assertEqual(set(), _open_edges(obj.shown_mesh()))

    def test_sharp_and_tilted_corners_stay_round(self):
        for end in ((0.3, 1.0, 0.0), (0.3, 0.05, 1.0), (4.0, 1.0, -1.0)):
            with self.subTest(end=end):
                obj = self._line([(3, 0, 0), (0, 0, 0), end])
                corner, = line_corners.corners(splines.controls(obj.mesh.vertices), obj.spline, [1]).values()
                radius = corner.most / 2.0
                self._fillet(obj, [1], radius)
                middle = corner.back + corner.ahead
                center = middle / np.linalg.norm(middle) * radius / math.cos(corner.turn / 2.0)
                away = np.linalg.norm(_line_of(obj)[1:-1] - center, axis=1)
                np.testing.assert_allclose(away, radius, rtol=3e-3)

    def test_ends_curves_and_straight_points_are_left_alone(self):
        obj = self._line([(0, 0, 0), (1, 0, 0), (2, 0, 0), (2, 1, 0)])
        for number in (0, 1, 3):
            with self.subTest(number=number), self.assertRaises(ValueError):
                self._fillet(obj, [number], 0.1)
        self.assertEqual(1, self._fillet(obj, [0, 1, 2, 3], 0.1).details["rounded_corners"])
        round_one = self._line([(0, 0, 0), (1, 1, 0), (2, 0, 0)], kinds=["corner", "smooth", "corner"])
        with self.assertRaises(ValueError):
            self._fillet(round_one, [1], 0.1)
        for radius in (0.0, -1.0, float("nan")):
            with self.assertRaises(ValueError):
                self._fillet(self._square(), [0], radius)

    def test_bezier_corners_with_handles_on_the_line_and_smooth_neighbors(self):
        obj = self._square()
        self.engine.execute("set_spline_point_type", {"object_id": obj.id, "points": [0, 1, 2, 3], "type": "bezier_corner"})
        self._fillet(obj, [1], 0.5)
        line = _line_of(obj)
        self.assertAlmostEqual(4.0 - (1.0 - math.pi / 4.0) * 0.25, _area(line), places=2)
        self.assertGreaterEqual(line.min(), -1e-9)
        # the bend of a Smooth neighbor stays the same when the rounding reaches it
        obj = self._line([(0, 1, 0), (0, 0, 0), (1, 0, 0), (2, 0, 0), (3, 1, 0)],
                         kinds=["corner", "corner", "smooth", "smooth", "corner"])
        after = _line_of(obj)[-7:]
        self._fillet(obj, [1], 50.0)
        np.testing.assert_allclose(after, _line_of(obj)[-7:], atol=1e-9)

    def test_each_line_of_an_object_keeps_its_own_points(self):
        first, second = self._square(), self._line([(5, 0, 0), (6, 0, 0), (6, 1, 0)])
        splines.join_lines(self.scene, first.id, [second.id])
        self._fillet(first, [5], 0.2)
        self.assertEqual([(0, 4, True), (4, 8, False)], splines.parts_of(first.spline))
        self._fillet(first, [0], 0.2)
        self.assertEqual([(0, 5, True), (5, 9, False)], splines.parts_of(first.spline))
        self.assertIsNone(splines.problem(first.spline, len(first.mesh.vertices)))


@unittest.skipUnless(HAS_QT, "PySide6 is an optional desktop dependency")
class LineShapeWindowTests(unittest.TestCase):
    _base = test_shape_drawing.ShapeDrawingTests
    setUpClass = classmethod(_base._window_tests.setUpClass.__func__)
    setUp, tearDown, _drag = _base.setUp, _base.tearDown, _base._drag
    _view, _at, _hover, _draw, _new = _base._view, _base._at, _base._hover, _base._draw, _base._new

    def _button(self, text):
        """In its own box: the Modify tab has a button named Polygon too."""
        from PySide6.QtWidgets import QPushButton
        holder = self.window.line_text.parentWidget() if text != "Fillet" else self.window
        next(b for b in holder.findChildren(QPushButton) if b.text() == text).click()

    def _fonts(self):
        """Windows without a screen starts without fonts."""
        from PySide6.QtGui import QFont, QFontDatabase
        if not QFontDatabase.families():
            if not _FONT.is_file() or QFontDatabase.addApplicationFont(str(_FONT)) < 0:
                self.skipTest("There is no font to write with")
        self.window.line_font.setCurrentFont(QFont(QFontDatabase.families()[0]))

    def _click(self, point):
        self._drag(self._at(point), (0, 0))

    _paint = test_splines.SplineWindowTests._paint

    def _settings(self, obj=None):
        return self.scene.shape_settings((obj or self._new()).id)[1]

    def test_buttons_draw_every_new_shape_in_every_view(self):
        self._fonts()
        ends = {"front": ((1, 0, 0), (0, 0, 1)), "left": ((0, 1, 0), (0, 0, 1)), "top": ((1, 0, 0), (0, 1, 0)),
                "bottom": ((1, 0, 0), (0, 1, 0)), "perspective": ((1, 0, 0), (0, 1, 0))}
        for view, (side, up) in ends.items():
            self._view(view)
            for label in ("Ellipse", "Polygon", "Star", "Helix", "Text"):
                with self.subTest(view=view, label=label):
                    count = len(self.scene.objects)
                    self._button(label)
                    corner = tuple(a + b for a, b in zip(side, up))
                    self._draw((0, 0, 0), corner)
                    self._paint()
                    if label in ("Star", "Helix"):
                        self.assertEqual(count, len(self.scene.objects))
                        spot = self._at(tuple(0.3 * part for part in side)) if label == "Star" else self._at(corner)
                        spot = spot if label == "Star" else (spot[0], spot[1] - 60)
                        self._hover(spot)
                        self._paint()
                        self.assertIn("Inner radius" if label == "Star" else "Height",
                                      self.window.shape_drawing.readout())
                        self._drag(spot, (0, 0))
                    self.assertEqual(count + 1, len(self.scene.objects))
                    obj, found = self._new(), self._settings()
                    self.assertEqual(label.lower(), obj.shape["kind"])
                    if label == "Star":
                        self.assertAlmostEqual(0.3, found["inner_radius"], delta=0.05)
                    if label == "Helix":
                        self.assertEqual(found["radius"], found["top_radius"])
                    if label == "Text":
                        world = world_points(object_world_matrix(self.scene, obj.id), obj.mesh.vertices)
                        self.assertGreater(float(np.ptp(world @ np.array(side, dtype=float))), 1.5)
        self.assertEqual([], self.errors)

    def test_text_can_be_changed_in_the_panel(self):
        self._fonts()
        self._view("top")
        self.window.line_text.setText("OPEN")
        self._button("Text")
        self._draw((0, 0, 0), (1, 0.2, 0))
        obj = self._new()
        found = self._settings()
        self.assertEqual("OPEN", found["text"])
        self.assertTrue(found["font"])
        fields, count = self.window.shape_panel.fields, len(splines.parts_of(obj.spline))
        self.assertGreaterEqual(count, 4)
        fields["text"][1].setText("IO")
        fields["text"][1].editingFinished.emit()
        obj = self.scene.objects[obj.id]
        self.assertEqual("IO", self._settings(obj)["text"])
        self.assertLess(len(splines.parts_of(obj.spline)), count)
        steps = self.window.engine.generation
        fields["text"][1].editingFinished.emit()  # only left the box
        self.assertEqual(steps, self.window.engine.generation)
        fields["italic"][1].setChecked(True)
        self.assertTrue(self._settings()["italic"])
        fields["font"][1].activated.emit(fields["font"][1].currentIndex())
        fields["text"][1].setText("")  # refused, and the box shows what is there
        fields["text"][1].editingFinished.emit()
        self.assertEqual("IO", self._settings()["text"])
        self.assertEqual("IO", fields["text"][1].text())
        self.assertEqual(1, len(self.errors))
        self.window.line_text.setText(" ")
        self._button("Text")
        self.assertFalse(self.window.shape_drawing.active)
        self.assertEqual(2, len(self.errors))

    def test_text_becomes_solid_letters_and_says_when_a_font_is_missing(self):
        self._fonts()
        made = self.window._run("create_shape", {"kind": "text", "name": "T", "settings": {"text": "Oi", "size": 1.0}})
        obj = self.scene.objects[made.created_object_ids[0]]
        self.assertIsNotNone(self.window._run("extrude_spline", {"object_id": obj.id, "amount": 0.2}))
        mesh = self.scene.objects[obj.id].shown_mesh()
        self.assertEqual(set(), _open_edges(mesh))
        volume = sum(np.linalg.det([mesh.vertices[a] for a in (face[0], face[i], face[i + 1])]) / 6.0
                     for face in mesh.faces for i in range(1, len(face) - 1))
        flat = sum(abs(_area(line.points)) * way for line, way in zip(sorted(
            splines.curves(obj.mesh.vertices, obj.spline), key=lambda line: -abs(_area(line.points))), (1, -1, 1, 1)))
        self.assertAlmostEqual(0.2 * flat, volume, places=5)  # the O has a hole
        self.assertIsNone(self.window._run("set_shape", {"object_id": obj.id, "settings": {"font": "No Such Font 1"}}))
        self.assertIn("not on this computer", str(self.errors[-1]))
        self.assertNotEqual("No Such Font 1", self._settings()["font"])

    def test_on_and_off_and_plain_numbers_in_the_panel(self):
        item = self.window._run("create_shape", {"kind": "helix", "name": "H", "settings": {}}).created_object_ids[0]
        fields = self.window.shape_panel.fields
        fields["clockwise"][1].setChecked(True)
        fields["turns"][1].setValue(4.5)
        found = self.scene.shape_settings(item)[1]
        self.assertEqual((True, 4.5), (found["clockwise"], found["turns"]))
        self.window.engine.undo()
        self.window.refresh_scene()
        self.assertEqual(3.0, self.window.shape_panel.fields["turns"][1].value())
        self.assertEqual([], self.errors)

    # -- Fillet --------------------------------------------------------------

    def _square(self):
        self._view("top")
        points = [((x, y, 0.0), "corner", (x, y, 0.0), (x, y, 0.0)) for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        item = self.window._run("create_spline", {"name": "S", "closed": True, "points": points}).created_object_ids[0]
        self.window._set_transform_tool("select")
        self.window.tool_row.points.click()
        return item

    def test_dragging_the_square_rounds_the_corner_in_one_step(self):
        item, row, tools = self._square(), self.window.tool_row, self.window.drag_tools
        self._click((1, 1, 0))
        self.assertFalse(row.line_menu.isHidden())
        row.line_actions["fillet"].trigger()
        self.assertEqual("fillet", tools.tool)
        self._paint()
        (what, spot, _foot, _world, _along), = tools.handles(self.canvas)
        self.assertEqual("fillet", what)
        generation, before = self.window.engine.generation, list(self.scene.objects[item].mesh.vertices)
        goal = self._at((0.6, 1, 0))
        self._drag(spot, (goal[0] - spot[0], goal[1] - spot[1]))
        obj = self.scene.objects[item]
        self.assertEqual(generation + 1, self.window.engine.generation)
        self.assertEqual(5, len(obj.spline["types"]))
        np.testing.assert_allclose(sorted(_knots(obj)[2:4, 0]), (0.6, 1.0), atol=0.02)
        self.assertAlmostEqual(0.4, tools.radius, places=1)
        self.assertEqual([2, 3], self.window.line_tools.numbers())
        self._paint()
        self.window.engine.undo()
        self.window.refresh_scene()
        self.assertEqual(before, self.scene.objects[item].mesh.vertices)
        self.assertEqual([], self.errors)

    def test_dragging_a_corner_itself_the_radius_box_and_limits(self):
        item, row, tools = self._square(), self.window.tool_row, self.window.drag_tools
        self._click((1, 1, 0))
        row.line_actions["fillet"].trigger()
        spot = self._at((-1, 1, 0))
        self._drag(spot, (0, -4000))  # much too far: it stops at the next points
        self.assertEqual(3, len(self.scene.objects[item].spline["types"]))
        self.assertAlmostEqual(2.0, tools.radius, places=5)
        self.window.engine.undo()
        self.window.refresh_scene()
        self.assertEqual("fillet", tools.tool)
        self._click((1, -1, 0))
        self.assertEqual([1], self.window.line_tools.numbers())
        row.fillet_radius.setValue(0.25)
        self.assertTrue(row.round_off.isEnabled())
        row.round_off.click()
        obj = self.scene.objects[item]
        np.testing.assert_allclose([(0.75, -1, 0), (1, -0.75, 0)], _knots(obj)[1:3], atol=1e-9)
        self.assertFalse(row.round_off.isEnabled())
        self.assertEqual([], tools.handles(self.canvas))
        self._click((0.75, -1, 0))  # a round point: nothing happens, and it says why
        self.assertIn("straight piece", self.window.statusBar().currentMessage())
        self.assertEqual([], self.errors)

    def test_escape_puts_everything_back(self):
        from PySide6.QtCore import QPointF
        item, tools = self._square(), self.window.drag_tools
        self._click((1, 1, 0))
        tools.toggle("fillet")
        obj = self.scene.objects[item]
        before = obj.mesh.vertices, obj.spline, list(self.scene.selected_vertex_indices)
        spot = tools.handles(self.canvas)[0][1]
        self.assertTrue(tools.press(self.canvas, QPointF(*spot)))
        for far in (5000, 60):
            for way in ((-far, 0), (0, far)):
                tools.move(QPointF(spot[0] + way[0], spot[1] + way[1]))
                self._paint()
        self.assertTrue(tools.cancel())
        self.assertEqual(before, (obj.mesh.vertices, obj.spline, list(self.scene.selected_vertex_indices)))

    def test_menu_panel_and_a_row_that_stays_short(self):
        from PySide6.QtWidgets import QMenu
        self._square()
        self._click((1, 1, 0))
        row, tools = self.window.tool_row, self.window.drag_tools
        room = row.fontMetrics().horizontalAdvance("n" * 130)
        self.assertLessEqual(row.minimumSizeHint().width(), room)
        menu = QMenu()
        self.window.line_tools.fill_menu(menu)
        next(item for item in menu.actions() if item.text() == "Fillet").trigger()
        self.assertEqual("fillet", tools.tool)
        self.assertLessEqual(row.minimumSizeHint().width(), room)
        self.assertTrue(row.point_type.isHidden())
        row.done.click()
        self.assertIsNone(tools.tool)
        self.assertTrue(row.round_off.isHidden())
        self.window.set_edit_level("object")
        self._button("Fillet")
        self.assertEqual(("vertex", "fillet"), (self.scene.selection_mode, tools.tool))
        self.assertEqual([], self.errors)


if __name__ == "__main__":
    unittest.main()
