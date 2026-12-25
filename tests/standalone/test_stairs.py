# SPDX-License-Identifier: GPL-2.0-or-later
"""Staircases, and railings along lines and stairs."""

from itertools import product
import math
from pathlib import Path
import tempfile
import unittest

import nexus_studio  # noqa: F401  (settles the math library first)
import numpy as np

from nexus_studio.collada_export import export_collada
from nexus_studio.operations import OperationEngine, OperationError
from nexus_studio.pieces import GLASS
from nexus_studio.railings import FILLS, POST, RAIL, Track, railing, DEFAULTS
from nexus_studio.scene import Material, Scene
from nexus_studio.shapes import STAIRS, default_settings, fitted_settings, shape_name
from nexus_studio.stairs import STEP, Side, body, pieces, steps
from nexus_studio.viewport_render import object_bounds
from tests.standalone.test_cuts import HAS_QT
from tests.standalone.test_walls import _closed, _volume

STYLES = ("open", "closed", "box")
FLIGHTS = ("straight_stairs", "l_stairs", "u_stairs")


def _settings(kind, **values):
    return fitted_settings(kind, {**default_settings(kind), **values})


def _spots(points):
    return [((x, y, z), "corner", (x, y, z), (x, y, z)) for x, y, z in points]


class StairTests(unittest.TestCase):
    def setUp(self):
        self.engine = OperationEngine(Scene())
        self.scene = self.engine.scene

    def _make(self, kind, **settings):
        return self.engine.execute("create_shape", {"kind": kind, "name": "Stairs", "settings": settings}).created_object_ids[0]

    def _check(self, piece):
        self.assertTrue(_closed(piece.faces))
        self.assertGreater(_volume(piece.points, piece.faces), 0.0)
        self.assertEqual(len(piece.faces), len(piece.uvs))

    def test_every_part_is_closed_and_faces_outward_in_every_setting(self):
        for kind, style, boards, way in product(STAIRS, STYLES, (False, True), (False, True)):
            for count in (3, 4, 15):
                extra = {} if kind == "straight_stairs" else {"other_way": way}
                s = _settings(kind, style=style, steps=count, stringers=boards, rail_left=True, rail_right=True, **extra)
                with self.subTest(kind, style=style, boards=boards, way=way, count=count):
                    for piece in pieces(kind, s):
                        self._check(piece)
                        self.assertGreaterEqual(min(point[2] for point in piece.points), -s["height"] / 2.0 - 1e-9)

    def test_odd_sizes_stay_closed(self):
        for kind, values in (("l_stairs", {"width": 9.0, "depth": 1.2}), ("l_stairs", {"width": 1.0, "depth": 7.0}),
                             ("u_stairs", {"width": 1.0, "flight": 5.0}), ("u_stairs", {"width": 6.0, "depth": 1.0}),
                             ("spiral_stairs", {"turn": 1000.0, "steps": 2}), ("spiral_stairs", {"radius": 0.3}),
                             ("spiral_stairs", {"radius": 4.0, "flight": 1.0, "segments": 9, "turn": 90.0}),
                             ("straight_stairs", {"height": 0.2, "steps": 40, "thickness": 3.0})):
            for style in STYLES:
                s = _settings(kind, style=style, stringers=True, rail_left=True, rail_right=True, **values)
                with self.subTest(kind, values=values, style=style):
                    for piece in pieces(kind, s):
                        self._check(piece)

    def test_the_steps_climb_evenly_and_fill_the_footprint(self):
        for kind in STAIRS:
            s = _settings(kind)
            row = steps(kind, s)
            self.assertEqual(s["steps"], len(row))
            np.testing.assert_allclose(np.arange(1, 17) * 3.0 / 16.0, [step.top for step in row])
            low, high = object_bounds(self.scene, self._make(kind))
            size = (s["width"], s["depth"]) if kind in FLIGHTS else (2.0, 2.0)
            np.testing.assert_allclose((*size, 3.0), np.subtract(high, low), atol=0.02)
        for one, two in zip(row, row[1:]):  # neighbors share their edge
            np.testing.assert_allclose((one.left[-1], one.right[-1]), (two.left[0], two.right[0]), atol=1e-9)

    def test_known_volumes(self):
        def volume(kind, **values):
            s = _settings(kind, **values)
            return sum(_volume(piece.points, piece.faces) for piece in body(steps(kind, s), s["style"], s["thickness"]))

        # every step stands on the floor: 1/n + 2/n + ... of the height, each with its own share of the length
        self.assertAlmostEqual(1.0 * 4.0 * 3.0 * 17 / 32, volume("straight_stairs", style="box"))
        self.assertAlmostEqual(1.0 * 4.0 * 0.05, volume("straight_stairs", style="open"))
        flat = math.pi * (1.0 - 0.1 ** 2) * 0.05
        self.assertAlmostEqual(flat, volume("spiral_stairs", style="open", segments=32), places=3)

    def test_wrong_settings_are_refused(self):
        for values in ({"style": "soft"}, {"steps": 1}, {"steps": 2.5}, {"height": 0.0}, {"fill": "bricks"}, {"turns": 1},
                       {"depth": 5000.0, "rail_left": True}):
            with self.assertRaises(OperationError, msg=values):
                self._make("straight_stairs", **values)
        self._make("straight_stairs", depth=5000.0)

    def test_changing_the_stairs_keeps_the_floor_materials_and_undo(self):
        item = self._make("l_stairs", rail_left=True)
        obj = self.scene.objects[item]
        wood = self.scene.add_material(Material(name="Wood")).id
        parts = [part for piece in pieces("l_stairs", obj.shape["settings"]) for part in piece.parts]
        obj.mesh.face_material_ids = [wood if part == STEP else None for part in parts]
        foot = object_bounds(self.scene, item)[0][2]
        self.engine.execute("set_shape", {"object_id": item, "settings": {"height": 4.0, "steps": 20, "other_way": True}})
        obj = self.scene.objects[item]
        self.assertAlmostEqual(foot, object_bounds(self.scene, item)[0][2])
        parts = [part for piece in pieces("l_stairs", obj.shape["settings"]) for part in piece.parts]
        self.assertEqual([wood if part == STEP else None for part in parts], obj.mesh.face_material_ids)
        self.assertIsNone(obj.opening)  # stairs cut no hole into walls
        self.engine.undo()
        self.assertEqual(16, self.scene.objects[item].shape["settings"]["steps"])

    def test_glass_beside_the_stairs_is_see_through(self):
        item = self._make("straight_stairs", rail_left=True)
        self.assertEqual({}, dict(self.scene.materials))
        self.engine.execute("set_shape", {"object_id": item, "settings": {"fill": "glass"}})
        used = set(self.scene.objects[item].mesh.face_material_ids) - {None}
        self.assertEqual(["Glass"], [self.scene.materials[name].name for name in used])

    def test_railings_stand_on_the_steps(self):
        for kind in STAIRS:
            s = _settings(kind, rail_left=True, rail_right=True)
            row, tops = steps(kind, s), {round(rise * 3.0 / 16.0 - 1.5, 6) for rise in range(1, 17)}
            found = [piece for piece in pieces(kind, s) if set(piece.parts) <= {POST, "fill"}]
            self.assertGreater(len(found), 20)
            for piece in found:
                self.assertIn(round(min(point[2] for point in piece.points), 6), tops)
            for left in (True, False):
                side = Side(row, left)
                self.assertEqual(sorted(top for _low, _high, top in side.steps), [top for _low, _high, top in side.steps])

    def test_the_handrail_of_a_spiral_climbs_evenly(self):
        for left in (True, False):
            track = Side(steps("spiral_stairs", _settings("spiral_stairs")), left).track
            slopes = np.diff(track.heights[:-3]) / np.diff(track.run.starts[:-3])  # the last step is level
            np.testing.assert_allclose(slopes, slopes[0])

    def test_saving_and_export(self):
        self._make("u_stairs", rail_left=True, rail_right=True, fill="glass", stringers=True)
        self._make("spiral_stairs", other_way=True)
        line = self.engine.execute("create_spline", {"name": "Rail", "points": _spots(((0, 0, 0), (4, 0, 0), (4, 3, 1))),
                                                     "railing": {"fill": "glass"}}).created_object_ids[0]
        again = Scene.from_dict(self.scene.to_dict())
        for item, obj in self.scene.objects.items():
            self.assertEqual(obj.shown_mesh().faces, again.objects[item].shown_mesh().faces)
            self.assertEqual(obj.shape, again.objects[item].shape)
        self.assertEqual("railing", again.objects[line].modifiers[0]["type"])
        with tempfile.TemporaryDirectory() as folder:
            path = export_collada(Path(folder) / "stairs.dae", again)
            self.assertIn("Glass", path.read_text(encoding="utf-8"))


class RailingTests(unittest.TestCase):
    def setUp(self):
        self.engine = OperationEngine(Scene())
        self.scene = self.engine.scene

    def _line(self, points, closed=False, **settings):
        return self.engine.execute("create_spline", {"name": "Railing", "points": _spots(points), "closed": closed,
                                                     "railing": settings}).created_object_ids[0]

    def test_every_filling_is_closed_on_open_closed_and_sloped_lines(self):
        lines = (((0, 0, 0), (4, 0, 0)), False), (((0, 0, 0), (4, 0, 0), (4, 3, 0), (0, 3, 0)), True), (
            ((0, 0, 0), (3, 0, 1.5), (3, 2, 1.5), (0, 2, 3)), False)
        for (points, closed), fill, rounded, lower in product(lines, FILLS, (False, True), (0, 1, 3)):
            with self.subTest(points=points, fill=fill, rounded=rounded, lower=lower):
                track = Track([point[:2] for point in points], [point[2] for point in points], closed)
                for piece in railing(track, {**DEFAULTS, "fill": fill, "round": rounded, "lower_rails": lower}):
                    self.assertTrue(_closed(piece.faces))
                    self.assertGreater(_volume(piece.points, piece.faces), 0.0)
                self.scene.objects[self._line(points, closed, fill=fill, round=rounded, lower_rails=lower)].shown_mesh().validate()

    def test_posts_stand_at_ends_and_corners_and_in_between(self):
        track = Track([(0, 0), (4, 0), (4, 3)], [0, 0, 0])
        found = [piece for piece in railing(track, {**DEFAULTS, "fill": "none"}) if piece.parts[0] == POST]
        spots = sorted(tuple(np.round(np.mean(piece.points, axis=0)[:2], 6).tolist()) for piece in found)
        self.assertEqual([(0.0, 0.0), (1.333333, 0.0), (2.666667, 0.0), (4.0, 0.0), (4.0, 1.5), (4.0, 3.0)], spots)
        rail = next(piece for piece in railing(track, DEFAULTS) if piece.parts[0] == RAIL)
        self.assertAlmostEqual(1.0, max(point[2] for point in rail.points))

    def test_a_round_railing_and_one_with_many_posts(self):
        ring = self.engine.execute("create_shape", {"kind": "circle", "name": "Ring", "settings": {"radius": 3.0}}
                                   ).created_object_ids[0]
        self.engine.execute("railing_spline", {"object_id": ring, "fill": "panel"})
        self.scene.objects[ring].shown_mesh().validate()
        low, high = object_bounds(self.scene, ring)
        self.assertAlmostEqual(0.0, low[2])
        self.assertAlmostEqual(1.0, high[2])
        with self.assertRaises(OperationError):
            self._line(((0, 0, 0), (5000, 0, 0)))
        with self.assertRaises(OperationError):
            self._line(((0, 0, 0), (0, 0, 2)))  # straight up

    def test_a_line_drawn_in_a_side_view_still_stands_upright(self):
        item = self.engine.execute("create_spline", {
            "name": "Rail", "points": _spots(((0, 0, 0), (4, 0, 0))), "rotation_degrees": (90.0, 0.0, 0.0),
            "railing": {}}).created_object_ids[0]
        low, high = object_bounds(self.scene, item)
        self.assertAlmostEqual(0.0, low[2])
        self.assertAlmostEqual(1.0, high[2])

    def test_changing_undo_materials_and_wrong_values(self):
        item = self._line(((0, 0, 0), (4, 0, 0)))
        for values in ({"height": 0.0}, {"fill": "bricks"}, {"lower_rails": -1}, {"materials": ["no", None, None]}):
            with self.assertRaises(OperationError):
                self.engine.execute("railing_spline", {"object_id": item, **values})
        iron = self.scene.add_material(Material(name="Iron")).id
        self.engine.execute("railing_spline", {"object_id": item, "height": 1.2, "materials": [iron, None, None]})
        self.assertIn(iron, self.scene.objects[item].shown_mesh().face_material_ids)
        self.engine.execute("railing_spline", {"object_id": item, "fill": "glass"})
        names = {self.scene.materials[name].name for name in self.scene.objects[item].shown_mesh().face_material_ids if name}
        self.assertEqual({"Iron", "Glass"}, names)
        self.engine.execute("railing_spline", {"object_id": item, "fill": "pickets"})
        self.assertEqual([iron, None, None], self.scene.objects[item].modifiers[0]["parameters"]["materials"])
        self.engine.undo()
        self.engine.undo()
        self.assertEqual("pickets", self.scene.objects[item].modifiers[0]["parameters"]["fill"])
        box = self.engine.execute("create_box", {"name": "Box", "dimensions": (1, 1, 1)}).created_object_ids[0]
        with self.assertRaises(OperationError):
            self.engine.execute("railing_spline", {"object_id": box})

    def test_a_railing_becomes_a_wall_and_back_and_can_be_made_editable(self):
        item = self._line(((0, 0, 0), (4, 0, 0)))
        self.engine.execute("wall_spline", {"object_id": item})
        self.engine.execute("railing_spline", {"object_id": item})
        self.assertEqual(["railing"], [entry["type"] for entry in self.scene.objects[item].modifiers])
        self.engine.execute("convert_to_editable_poly", {"object_id": item})
        self.assertIsNone(self.scene.objects[item].spline)
        self.assertGreater(len(self.scene.objects[item].mesh.faces), 100)


@unittest.skipUnless(HAS_QT, "PySide6 is an optional desktop dependency")
class WindowTests(unittest.TestCase):
    from tests.standalone.test_walls import WindowTests as _base
    setUpClass, setUp, tearDown = classmethod(_base.setUpClass.__func__), _base.setUp, _base.tearDown
    _drag, _view, _at, _hover, _button = _base._drag, _base._view, _base._at, _base._hover, _base._button
    _click, _handle = _base._click, _base._handle
    del _base

    def _start(self, kind=None, railed=False):
        self.window._run("delete_object", {"object_id": self.box.id})
        self._view("perspective")
        self.canvas.state.distance = 16.0
        box = self.window.stair_box
        box.railed.setChecked(railed)
        if kind:
            box.types.setCurrentIndex(box.types.findData(kind))
            self._button("Stairs")

    def _drawn(self, one, two):
        start, end = self._at(one), self._at(two)
        self._hover(start)
        self._drag(start, (end[0] - start[0], end[1] - start[1]))
        self._hover((end[0], end[1] - 60))
        self._drag((end[0], end[1] - 60), (0, 0))
        self.assertEqual([], self.errors)
        return self.scene.objects[self.scene.active_object_id]

    def test_draw_every_kind_of_stairs(self):
        self._start()
        for kind in STAIRS:
            self._button("Stairs")
            box = self.window.stair_box.types
            box.setCurrentIndex(box.findData(kind))
            box.activated.emit(box.currentIndex())
            obj = self._drawn((-1.5, -2.0, 0.0), (1.5, 1.0, 0.0))
            self.assertEqual((kind, shape_name(kind)), (obj.shape["kind"], obj.name))
            s = obj.shape["settings"]
            self.assertAlmostEqual(s["height"] / s["steps"], 0.18, delta=0.02)
            self.assertAlmostEqual(0.0, object_bounds(self.scene, obj.id)[0][2], places=6)
            self.assertFalse(s["rail_right"])
            self.window._run("delete_object", {"object_id": obj.id})

    def test_stairs_with_railings_and_only_from_above(self):
        self._start("l_stairs", railed=True)
        self.window.stair_box.height_field.setValue(0.9 / self.window._unit_to_meters(self.window.display_unit))
        s = self._drawn((-1.5, -2.0, 0.0), (1.5, 1.0, 0.0)).shape["settings"]
        self.assertTrue(s["rail_left"] and s["rail_right"])
        self.assertAlmostEqual(0.9, s["rail_height"], places=4)
        count = len(self.scene.objects)
        self._view("front")
        self._button("Stairs")
        self._drag(self._at((0.0, 0.0, 0.0)), (60, -60))
        self.assertIn("Top view", self.window.statusBar().currentMessage())
        self.assertEqual(count, len(self.scene.objects))

    def test_squares_and_settings_of_stairs(self):
        self._start("l_stairs")
        obj = self._drawn((-1.5, -2.0, 0.0), (1.5, 1.0, 0.0))
        self.window.shape_drawing.stop()
        self.window.shape_sizer.toggle()
        self.assertTrue(self.window.tool_row.size.isEnabled())
        before = dict(obj.shape["settings"])
        for key in ("height", "flight", "width", "depth"):
            spot = self._handle(key)
            self._drag(spot, (0, -15) if key == "height" else (12, 8))
            self.assertNotEqual(before[key], self.scene.objects[obj.id].shape["settings"][key], key)
        panel = self.window.shape_panel
        style = panel.fields["style"][1]
        style.setCurrentIndex(style.findData("box"))
        style.activated.emit(style.currentIndex())
        panel.fields["steps"][1].setValue(10)
        panel.fields["rail_left"][1].setChecked(True)
        s = self.scene.objects[obj.id].shape["settings"]
        self.assertEqual(("box", 10, True), (s["style"], s["steps"], s["rail_left"]))
        self.assertTrue(panel.steps.isVisibleTo(panel))
        self.assertIn("Each step is", panel.steps.text())
        self.assertEqual([], self.errors)

    def test_draw_a_railing_and_change_it(self):
        self._start()
        self._button("Railing")
        for x, y in ((-2, -1), (2, -1), (2, 2), (-2, -1)):
            self._click((x, y, 0.0))
        item = self.scene.active_object_id
        obj = self.scene.objects[item]
        self.assertEqual("Railing", obj.name)
        self.assertTrue(obj.spline["closed"])
        self.assertAlmostEqual(1.0, obj.modifiers[0]["parameters"]["height"], places=4)
        self.window.shape_drawing.stop()
        self.window.shape_sizer.toggle()
        self._drag(self._handle("height"), (0, -15))
        self.assertGreater(self.scene.objects[item].modifiers[0]["parameters"]["height"], 1.1)
        self.window.modifier_stack.setCurrentIndex(0)
        panel = self.window.railing_panel
        panel.refresh()
        self.assertTrue(panel.form.isRowVisible(panel.fields["gap"]))
        panel.fill.setCurrentIndex(panel.fill.findData("glass"))
        panel.fill.activated.emit(panel.fill.currentIndex())
        panel.round.setChecked(True)
        panel.lower.setValue(0)
        panel.fields["spacing"].setValue(2.0 / self.window._unit_to_meters(self.window.display_unit))
        s = self.scene.objects[item].modifiers[0]["parameters"]
        self.assertEqual(("glass", True, 0), (s["fill"], s["round"], s["lower_rails"]))
        self.assertAlmostEqual(2.0, s["spacing"], places=3)
        self.assertFalse(panel.form.isRowVisible(panel.fields["gap"]))
        self.assertFalse(self.window.modifier_apply.isVisibleTo(self.window))
        self.assertIn(GLASS.title(), [material.name for material in self.scene.materials.values()])
        self.assertEqual([], self.errors)

    def test_done_keeps_what_was_being_drawn(self):
        self._start()
        for text, kind in (("Wall", "wall"), ("Railing", "railing"), ("Line", None)):
            self._button(text)
            for x in (-2, 2):
                self._click((x, -1, 0.0))
            self.window.shape_drawing.stop()
            obj = self.scene.objects[self.scene.active_object_id]
            self.assertEqual((text, [kind] if kind else []), (obj.name, [item["type"] for item in obj.modifiers]))
        self.assertEqual([], self.errors)

    def test_the_square_of_a_helix_with_a_railing_changes_the_helix(self):
        self._start()
        self.window._run("create_shape", {"kind": "helix", "name": "Helix", "settings": {"radius": 1.5, "height": 2.0, "turns": 1.0}})
        item = self.scene.active_object_id
        self.window._run("railing_spline", {"object_id": item})
        self.window.shape_sizer.toggle()
        self._drag(self._handle("height"), (0, -15))
        self.assertGreater(self.scene.objects[item].shape["settings"]["height"], 2.1)
        self.assertEqual(1.0, self.scene.objects[item].modifiers[0]["parameters"]["height"])
        self.assertEqual([], self.errors)


if __name__ == "__main__":
    unittest.main()
