# SPDX-License-Identifier: GPL-2.0-or-later
"""Loft for lines: the models it makes, how shapes are matched, and its handles and settings in the window."""

import json
import math
import random
import unittest

import numpy as np

from nexus_studio.line_models import DEFAULTS, ends_stay_open
from nexus_studio.live_mesh import build_snapshot
from nexus_studio.lofts import _between, _free_place, lofted, too_wide
from nexus_studio.operations import OperationEngine, OperationError
from nexus_studio.scene import Scene, SceneError
from nexus_studio.smoothing import mesh_corner_normals
from nexus_studio.splines import record
from nexus_studio.viewport_render import object_bounds
from tests.standalone import test_line_models
from tests.standalone.test_line_models import HAS_QT, closed, size

SQUARE = ((-1, -1), (1, -1), (1, 1), (-1, 1))
LONG = ((-2, -0.5), (2, -0.5), (2, 0.5), (-2, 0.5))
UP = ((0, 0, 0), (0, 0, 10))


def drawn(spots, kinds="corner", shut=True):
    kinds = [kinds] * len(spots) if isinstance(kinds, str) else kinds
    return {"vertices": [[*map(float, spot), 0.0] for spot in spots for _part in range(3)], "spline": record(kinds, shut)}


class LoftTests(unittest.TestCase):
    _tests = test_line_models.LineModelTests
    scene, _run, _line, _shape, _world = _tests.scene, _tests._run, _tests._line, _tests._shape, _tests._world

    def setUp(self):
        self.engine = OperationEngine(Scene())

    def _path(self, spots=UP, closed=False, kind="corner"):
        points = [[spot, kind, spot, spot] for spot in spots]
        return self._run("create_spline", name="Path", points=points, closed=closed).created_object_ids[0]

    def _loft(self, path, *shapes, **settings):
        for shape in shapes:
            self._run("loft_spline", object_id=path, section_id=shape)
        if settings:
            self._run("loft_spline", object_id=path, **settings)
        return self.scene.objects[path].shown_mesh()

    def _settings(self, item):
        return self.scene.objects[item].modifiers[0]["parameters"]

    def test_volumes_between_shapes_are_right(self):
        square, long = self._line(SQUARE), self._line(LONG)
        small, large = self._shape("circle", radius=1.0), self._shape("circle", radius=2.0)
        for shapes, volume, near in (((square,), 40.0, 1e-6), ((square, square), 40.0, 1e-6),
                                     ((square, long), 130.0 / 3.0, 1e-6),
                                     ((small, large), 70.0 * math.pi / 3.0, 1.0)):
            mesh = self._loft(self._path(), *shapes)
            self.assertTrue(closed(mesh))
            self.assertAlmostEqual(volume, size(mesh), delta=near)
        mesh = self._loft(self._path(), square, small)
        self.assertTrue(closed(mesh))
        self.assertTrue(10.0 * math.pi < size(mesh) < 40.0)
        # Both ends are exactly the shapes that were drawn, standing as they look from above.
        bottom = {tuple(np.round(spot, 9)) for spot in mesh.vertices if abs(spot[2]) < 1e-9}
        self.assertTrue({(*map(float, spot), 0.0) for spot in SQUARE} <= bottom)
        top = [math.hypot(*spot[:2]) for spot in mesh.vertices if abs(spot[2] - 10.0) < 1e-9]
        self.assertAlmostEqual(1.0, max(top), delta=1e-3)

    def test_shapes_do_not_twist_by_accident(self):
        square = self._line(SQUARE)
        for order in (SQUARE[2:] + SQUARE[:2], SQUARE[::-1], SQUARE[1::-1] + SQUARE[:1:-1]):
            mesh = self._loft(self._path(), square, self._line(order))
            self.assertAlmostEqual(40.0, size(mesh))
            self.assertEqual(4 * 10, len(mesh.vertices))
        path = self._path()
        self._loft(path, square, square)
        mesh = self._loft(path, index=1, angle=90.0, steps=60)
        self.assertTrue(closed(mesh))
        self.assertAlmostEqual(40.0, size(mesh), delta=0.4)
        middle = [spot for spot in mesh.vertices if abs(spot[2] - 5.0) < 0.1]
        self.assertAlmostEqual(math.sqrt(2.0), max(abs(spot[0]) for spot in middle), delta=0.02)

    def test_open_shapes_make_a_strip_and_do_not_cross_over(self):
        first = self._line(((-1, 0), (0, 0.5), (1, 0)), closed=False)
        other = self._line(((2, 0), (0, 1), (-2, 0)), closed=False)  # drawn the other way
        mesh = self._loft(self._path(), first, other)
        self.assertEqual(18, len(mesh.faces))
        for level in np.array(mesh.vertices).reshape(-1, 3, 3):
            self.assertLess(level[0][0], level[2][0])

    def test_holes_go_through(self):
        frames = []
        for scale in (1.0, 2.0):
            outer = self._line([(x * scale, y * scale) for x, y in SQUARE])
            inner = self._line([(0.5 * x * scale, 0.5 * y * scale) for x, y in SQUARE])
            self._run("attach_objects", target_id=outer, object_ids=[inner])
            frames.append(outer)
        mesh = self._loft(self._path(), *frames)
        self.assertTrue(closed(mesh))
        self.assertAlmostEqual(70.0, size(mesh))
        with self.assertRaisesRegex(OperationError, "do not fit together"):
            self._loft(self._path(), frames[0], self._line(SQUARE))
        with self.assertRaisesRegex(OperationError, "do not fit together"):
            self._loft(self._path(), self._line(SQUARE), self._line(SQUARE[:3], closed=False))

    def test_places_smooth_and_straight(self):
        circle, path = self._shape("circle", radius=1.0), self._path()
        self._loft(path, circle, circle, circle)
        self.assertEqual([0.0, 50.0, 100.0], [item["place"] for item in self._settings(path)["shapes"]])
        self._loft(path, index=1, scale=2.0)
        reach = {}
        for linear in (False, True):
            mesh = self._loft(path, linear=linear)
            self.assertTrue(closed(mesh))
            levels = {round(spot[2], 4): math.hypot(*spot[:2]) for spot in mesh.vertices}
            self.assertAlmostEqual(2.0, max(levels.values()), delta=0.02)
            reach[linear] = np.interp(4.0, sorted(levels), [levels[key] for key in sorted(levels)])
        self.assertGreater(reach[False], reach[True] + 0.05)  # round in the middle instead of a point
        self._loft(path, index=1, place=20.0)
        self._loft(path, index=0, place=60.0)  # passes the other one: the list stays in the order of the path
        self.assertEqual([(20.0, 2.0), (60.0, 1.0), (100.0, 1.0)],
                         [(item["place"], item["scale"]) for item in self._settings(path)["shapes"]])
        mesh = self._loft(path, index=1, remove=True)
        self.assertEqual(2, len(self._settings(path)["shapes"]))
        self.assertTrue(closed(mesh))
        for places, shut, wanted in (((), False, 0.0), ((0.0,), False, 100.0), ((80.0,), False, 0.0), ((80.0,), True, 30.0),
                                     ((0.0, 50.0), True, 25.0), ((0.0, 30.0, 100.0), False, 65.0)):
            self.assertEqual(wanted, _free_place(list(places), shut))

    def test_values_between_shapes_never_overshoot(self):
        chance = random.Random(3)
        for _round in range(200):
            places = np.cumsum([chance.uniform(0.05, 0.3) for _shape in range(chance.randint(1, 6))])
            places = places / (places[-1] * 1.2)
            values = np.array([chance.choice((0.0, 1.0, chance.random())) for _shape in places])
            for shut in (False, True):
                found = _between(places, values, np.linspace(0.0, 1.0, 101), shut, False)
                self.assertGreaterEqual(found.min(), values.min() - 1e-9)
                self.assertLessEqual(found.max(), values.max() + 1e-9)
                np.testing.assert_allclose(_between(places, values, places, shut, False), values, atol=1e-9)

    def test_closed_paths_go_all_the_way_round(self):
        corners = ((0, 0, 0), (20, 0, 0), (20, 20, 0), (0, 20, 0))
        square, circle = self._line(SQUARE), self._shape("circle", radius=1.0)
        for kind in ("corner", "smooth"):
            path = self._path(corners, True, kind)
            self.assertTrue(closed(self._loft(path, square, circle)))
            self.assertEqual([0.0, 50.0], [item["place"] for item in self._settings(path)["shapes"]])
            self.assertFalse(too_wide(self.scene.objects[path]))
            with self.assertRaisesRegex(OperationError, "same place"):
                self._loft(path, index=1, place=100.0)

    def test_random_paths_and_shapes_always_close(self):
        chance, made = random.Random(8), 0
        for number in range(150):
            spots = [tuple(chance.uniform(-9.0, 9.0) for _axis in range(3)) for _spot in range(chance.randint(2, 6))]
            line = record([chance.choice(("smooth", "corner")) for _spot in spots], len(spots) > 2 and chance.random() < 0.4)
            count = chance.randint(1, 5)
            places = sorted(chance.sample(range(0, 100), count))
            shapes = []
            for place in places:
                corners = chance.randint(3, 8)
                start, way = chance.uniform(0.0, 6.3), chance.choice((-1, 1))
                ring = [(chance.uniform(0.5, 1.5) * math.cos(start + way * 2 * math.pi * item / corners),
                         chance.uniform(0.5, 1.5) * math.sin(start + way * 2 * math.pi * item / corners))
                        for item in range(corners)]
                shapes.append({"place": float(place), "scale": chance.uniform(0.2, 2.0), "angle": chance.uniform(-200, 200),
                               "shape": drawn(ring, [chance.choice(("smooth", "corner")) for _corner in ring])})
            settings = {**DEFAULTS["loft"], "shapes": shapes, "steps": chance.randint(0, 8), "linear": chance.random() < 0.5,
                        "banking": chance.random() < 0.5, "mirror": chance.random() < 0.5}
            try:
                mesh = lofted([spot for spot in spots for _part in range(3)], line, settings)
            except SceneError as exc:  # a random corner can fold back completely
                self.assertIn("straight back", str(exc))
                continue
            made += 1
            if line["closed"]:
                self.assertTrue(closed(mesh), number)
            mesh.validate()
            self.assertTrue(np.isfinite(np.array(mesh.vertices)).all())
        self.assertGreater(made, 140)

    def test_a_wide_shape_in_a_bend_is_noticed(self):
        path = self._path(((0, 0, 0), (0, 0, 10), (10, 0, 10)))
        square = self._line(SQUARE)
        mesh = self._loft(path, square, square)
        self.assertTrue(closed(mesh))
        self.assertAlmostEqual(80.0, size(mesh))  # levels keep away from the corner, so nothing folds over
        self.assertFalse(too_wide(self.scene.objects[path]))
        self._loft(path, index=1, scale=30.0)
        self.assertTrue(too_wide(self.scene.objects[path]))

    def test_settings_that_cannot_work_are_refused(self):
        path, square = self._path(), self._line(SQUARE)
        box = self._run("create_box", name="B", dimensions=(1, 1, 1)).created_object_ids[0]
        with self.assertRaisesRegex(OperationError, "needs a shape"):
            self._run("loft_spline", object_id=path)
        self._loft(path, square, square)
        before = self.scene.objects[path].modifiers
        for wrong in ({"index": 2, "scale": 1.0}, {"index": 0, "scale": 0.0}, {"index": 0, "place": 101.0},
                      {"index": 0, "place": 100.0}, {"index": 0, "angle": float("nan")}, {"scale": 2.0}, {"steps": 101},
                      {"linear": 1}, {"section_id": path}, {"section_id": box}, {"index": True, "scale": 2.0},
                      {"section_id": square, "index": 0}, {"shapes": []}, {"index": 0, "scale": "2"}):
            with self.subTest(wrong=wrong), self.assertRaises(OperationError):
                self._run("loft_spline", object_id=path, **wrong)
        self.assertEqual(before, self.scene.objects[path].modifiers)
        self._loft(path, index=0, remove=True)
        with self.assertRaisesRegex(OperationError, "at least one shape"):
            self._loft(path, index=0, remove=True)
        with self.assertRaisesRegex(OperationError, "not a line"):
            self._run("loft_spline", object_id=box, section_id=square)
        crossed = self._path()
        self._loft(crossed, self._line(((0, 0), (1, 1), (1, 0), (0, 1))))
        self.assertTrue(ends_stay_open(self.scene.objects[crossed]))

    def test_shapes_are_copies_and_the_project_keeps_them(self):
        path, square = self._path(), self._line(SQUARE)
        self._run("scale_object", object_id=square, factors=(2.0, 1.0, 1.0))
        self.assertAlmostEqual(80.0, size(self._loft(path, square, square)))
        self._run("delete_object", object_id=square)
        again = Scene.from_dict(json.loads(json.dumps(self.scene.to_dict())))
        self.assertEqual(self.scene.objects[path].shown_mesh().to_dict(), again.objects[path].shown_mesh().to_dict())
        self.assertTrue(build_snapshot(self.scene))
        self._run("extrude_spline", object_id=path, amount=1.0)
        self.assertEqual(["extrude"], [item["type"] for item in self.scene.objects[path].modifiers])
        self.engine.undo()
        self._run("convert_to_editable_poly", object_id=path)
        self.assertAlmostEqual(80.0, size(self.scene.objects[path].mesh))

    def test_the_model_keeps_its_place_when_the_pivot_moves_or_it_is_attached(self):
        shapes = self._line(((-1, -1), (2, -1), (0.5, 1))), self._line(LONG)
        for scale in ((2.0, 2.0, 2.0), (-1.5, 1.5, 1.5)):
            item = self._path(((0, 0, 0), (9, 0, 5), (15, 9, 9)), kind="smooth")
            self._loft(item, *shapes)
            self._loft(item, index=1, angle=40.0, scale=0.7)
            self._run("rotate_object", object_id=item, delta_degrees=(30.0, 20.0, 10.0))
            if scale[0] > 0.0:
                self._run("scale_object", object_id=item, factors=scale)
                before = self._world(item)
                for action, value in (("move", (1.0, 2.0, 3.0)), ("rotate", (40.0, 0.0, 25.0)), ("center", None),
                                      ("reset", None)):
                    self._run("set_pivot", object_id=item, action=action, value=value)
                    np.testing.assert_allclose(self._world(item), before, atol=1e-7)
                continue
            self._run("scale_object", object_id=item, factors=scale)
            before, base = self._world(item), self._line(((90, 0), (120, 0)), closed=False)
            self._run("attach_objects", target_id=base, object_ids=[item])
            after = self._world(base)[-len(before):]
            gaps = np.linalg.norm(before[:, None] - after[None], axis=2)
            self.assertLess(max(gaps.min(axis=0).max(), gaps.min(axis=1).max()), 1e-6)

    def test_a_path_drawn_in_the_front_view_has_its_shapes_upright(self):
        path = self._line(((0, 0), (10, 0)), closed=False)
        self._run("rotate_object", object_id=path, delta_degrees=(90.0, 0.0, 0.0))
        self._loft(path, self._line(((-1, 0), (1, 0), (1, 3), (-1, 3))))
        np.testing.assert_allclose(object_bounds(self.scene, path), ((0, -1, 0), (10, 1, 3)), atol=1e-9)

    def test_smoothing_and_textures(self):
        path = self._path(((0, 0, 0), (0, 0, 10), (8, 0, 14)), kind="smooth")
        circle = self._shape("circle", radius=1.0)
        self._loft(path, circle, circle)
        looks = {}
        for around in (True, False):
            for along in (True, False):
                mesh = self._loft(path, smooth_section=around, smooth_path=along)
                looks[around, along] = len({tuple(np.round(normal, 5)) for normal in mesh_corner_normals(mesh)})
        self.assertLess(looks[True, True], looks[True, False])
        self.assertLess(looks[True, True], looks[False, True])
        self.assertEqual([len(face) for face in mesh.faces], [len(uv) for uv in mesh.uv_maps[mesh.active_uv_map]])
        flipped = [np.array(mesh_corner_normals(self._loft(path, flip=flip))[0]) for flip in (False, True)]
        np.testing.assert_allclose(flipped[0], -flipped[1], atol=1e-9)


@unittest.skipUnless(HAS_QT, "PySide6 is an optional desktop dependency")
class LoftWindowTests(unittest.TestCase):
    _tests = test_line_models.LineModelWindowTests
    setUpClass = classmethod(_tests.setUpClass.__func__)
    setUp, tearDown, _drag, _view, _at, _hover, _click, _paint, _right_click = (
        _tests.setUp, _tests.tearDown, _tests._drag, _tests._view, _tests._at, _tests._hover, _tests._click, _tests._paint,
        _tests._right_click)

    def _settings(self, item):
        return self.scene.objects[item].modifiers[0]["parameters"]

    def _handles(self):
        return {what: spot for what, spot, *_rest in self.window.drag_tools.handles(self.canvas)}

    def _start(self, spots=((-1.0, -1.0, 0.0), (1.0, -1.0, 0.0))):
        """A selected path, and a circle beside it to use as a shape."""
        self.window._run("delete_object", {"object_id": self.box.id})
        circle = self.window._run("create_shape", {"kind": "circle", "name": "Shape", "settings": {"radius": 0.2}})
        self.circle = circle.created_object_ids[0]
        self.window._run("move_object", {"object_id": self.circle, "delta": (0.0, 1.0, 0.0)})
        path = self.window._run("create_spline", {"name": "Path", "points": [
            [spot, "corner", spot, spot] for spot in spots]}).created_object_ids[0]
        self.scene.set_object_selection([path], path)
        self.window.refresh_scene()
        return path

    def _pick(self):
        self._click((0.2, 1.0, 0.0))

    def test_loft_asks_for_shapes_and_shows_their_squares(self):
        self._view("top")
        path, row, tools = self._start(), self.window.tool_row, self.window.drag_tools
        steps = self.window.engine.generation
        row.pulls["loft"].click()
        self.assertEqual(("loft", True, steps), (tools.tool, tools.picking, self.window.engine.generation))
        self.assertTrue(row.add_shape.isChecked())
        self.assertEqual("No Shapes", row.loft_shape.text())
        self._click((0.0, -1.0, 0.0))  # the path itself: keep asking
        self.assertEqual([], self.scene.objects[path].modifiers)
        self._pick()
        self.assertTrue(tools.picking)  # the other end is next
        self.assertEqual({"place:0", "loft_size", "loft_angle"}, set(self._handles()))
        self._pick()
        self.assertFalse(tools.picking)
        self.assertEqual([0.0, 100.0], [item["place"] for item in self._settings(path)["shapes"]])
        self.assertEqual("Shape 2 of 2", row.loft_shape.text())
        self.assertEqual(steps + 2, self.window.engine.generation)
        row.add_shape.click()
        self._pick()
        self.assertEqual(("Shape 2 of 3", 50.0), (row.loft_shape.text(), self._settings(path)["shapes"][1]["place"]))
        self.assertEqual([path], list(self.scene.selected_object_ids))
        self._paint()
        row.loft_shape.menu().actions()[2].trigger()
        self.assertEqual("Shape 3 of 3", row.loft_shape.text())
        row.remove_shape.click()
        self.assertEqual([0.0, 50.0], [item["place"] for item in self._settings(path)["shapes"]])
        self.window.engine.undo()
        self.window.engine.undo()
        self.window.engine.undo()
        self.window.refresh_scene()
        self.assertEqual("Shape 1 of 1", row.loft_shape.text())
        self.assertFalse(row.remove_shape.isEnabled())
        self._right_click()
        self.assertIsNone(tools.tool)
        self.assertTrue(row.add_shape.isHidden())
        self.assertEqual([], self.errors)

    def test_dragging_place_size_and_angle(self):
        from PySide6.QtCore import QPointF
        for view in ("top", "perspective"):
            with self.subTest(view=view):
                self._view(view)
                path = self._start(((-1.0, -1.0, 0.0), (1.0, -1.0, 0.0), (1.0, 0.6, 0.0)))
                tools = self.window.drag_tools
                for _shape in range(3):
                    self.window._run("loft_spline", {"object_id": path, "section_id": self.circle})
                tools.toggle("loft")
                self.assertFalse(tools.picking)
                steps, spot, corner = self.window.engine.generation, self._handles()["place:1"], self._at((1.0, -0.6, 0.0))
                tools.press(self.canvas, QPointF(*spot))
                self.assertEqual(1, tools.loft_shape)
                tools.finish()  # only a click: chooses the shape
                self.assertEqual(steps, self.window.engine.generation)
                self._drag(spot, (corner[0] - spot[0], corner[1] - spot[1]))  # around the bend
                self.assertAlmostEqual(100.0 * 2.4 / 3.6, self._settings(path)["shapes"][1]["place"], delta=2.0)
                self._drag(self._handles()["place:1"], (900, -900))
                self.assertLess(self._settings(path)["shapes"][1]["place"], 100.0)  # never past its neighbor
                self.assertEqual(steps + 2, self.window.engine.generation)
                self.window.engine.undo()
                self.window.refresh_scene()
                handles = self._handles()
                spot, middle = handles["loft_size"], handles["place:1"]
                self._drag(spot, (spot[0] - middle[0], spot[1] - middle[1]))
                sizes = [item["scale"] for item in self._settings(path)["shapes"]]
                self.assertEqual((1.0, 1.0), (sizes[0], sizes[2]))
                self.assertGreater(sizes[1], 1.2)
                spot, steps = self._handles()["loft_angle"], self.window.engine.generation
                tools.press(self.canvas, QPointF(*spot))
                tools.move(QPointF(spot[0] + 40, spot[1] + 55))
                self.assertIn("Angle", tools.readout())
                self.assertNotEqual(0.0, self._settings(path)["shapes"][1]["angle"])
                tools.cancel()
                self.assertEqual((0.0, steps), (self._settings(path)["shapes"][1]["angle"], self.window.engine.generation))
                self._paint()
                self._right_click()
                self.window._run("delete_object", {"object_id": path})
                self.window._run("delete_object", {"object_id": self.circle})
                self.box = self.scene.objects[self.window._run("create_box", {
                    "name": "Box", "dimensions": (1, 1, 1)}).created_object_ids[0]]
        self.assertEqual([], self.errors)

    def test_a_path_that_points_at_the_viewer_can_still_be_used(self):
        self._view("top")
        path, tools = self._start(((0.0, 0.0, 0.0), (0.0, 0.0, 2.0))), self.window.drag_tools
        for _shape in range(3):
            self.window._run("loft_spline", {"object_id": path, "section_id": self.circle})
        tools.toggle("loft")
        tools.choose_shape(1)
        tools._begin(self.canvas, "place:1", *(self._point(self._handles()["place:1"]), True))
        start = tools.drag["start"]
        tools.move(self._point((start.x(), start.y() - 40)))
        tools.finish()
        self.assertAlmostEqual(70.0, self._settings(path)["shapes"][1]["place"], delta=1.0)
        self.assertEqual([], self.errors)

    @staticmethod
    def _point(spot):
        from PySide6.QtCore import QPointF
        return QPointF(*spot)

    def test_modify_tab_changes_it_at_once(self):
        self._view("top")
        path, window = self._start(), self.window
        window.modifier_type.setCurrentIndex(window.modifier_type.findData("loft"))
        window.add_modifier()
        self.assertTrue(window.drag_tools.picking)
        self._pick()
        self._pick()
        panel, tools = window.loft_panel, window.drag_tools
        self.assertTrue(window.modifier_form.isRowVisible(panel))
        self.assertFalse(window.modifier_form.isRowVisible(window.sweep_panel))
        self.assertTrue(window.modifier_apply.isHidden())
        self.assertEqual(("Shape 2 of 2", 100.0), (panel.shape.currentText(), panel.fields["place"].value()))
        panel.shape.setCurrentIndex(0)
        self.assertEqual(0, tools.loft_shape)
        panel.fields["scale"].setValue(250.0)
        panel.fields["angle"].setValue(30.0)
        panel.fields["place"].setValue(10.0)
        panel.steps.setValue(3)
        panel.boxes["linear"].click()
        found = self._settings(path)
        self.assertEqual((10.0, 2.5, 30.0), tuple(found["shapes"][0][key] for key in ("place", "scale", "angle")))
        self.assertEqual((3, True), (found["steps"], found["linear"]))
        self.assertEqual([], self.errors)
        panel.fields["place"].setValue(100.0)  # taken: refused, and the field goes back
        self.assertEqual((1, 10.0), (len(self.errors), panel.fields["place"].value()))
        self.errors.clear()
        panel.add.click()
        self._pick()
        self.assertEqual((3, 1), (len(self._settings(path)["shapes"]), tools.loft_shape))
        panel.remove.click()
        self.assertEqual(2, len(self._settings(path)["shapes"]))
        steps = window.engine.generation
        window.refresh_scene()
        self.assertEqual(steps, window.engine.generation)  # only showing the settings changes nothing
        self.assertIn("Loft", [action.text() for action in window.object_context_menu(path).actions()])
        window.modifier_enabled.click()
        window._leave_view_tools()
        window.tool_row.pulls["loft"].click()  # switches it on again
        self.assertTrue(self.scene.objects[path].modifiers[0]["enabled"])
        self.assertFalse(tools.picking)
        self.assertTrue(window.line_panel.loft.isChecked())
        self.assertEqual([], self.errors)


if __name__ == "__main__":
    unittest.main()
