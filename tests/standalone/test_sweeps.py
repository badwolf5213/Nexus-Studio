# SPDX-License-Identifier: GPL-2.0-or-later
"""Sweep for lines: the models it makes, picking a section, and its handles and settings in the window."""

import json
import math
import random
import unittest

import numpy as np

from nexus_studio.line_models import DEFAULTS, _build, ends_stay_open
from nexus_studio.live_mesh import build_snapshot
from nexus_studio.operations import OperationEngine, OperationError
from nexus_studio.scene import Scene, SceneError
from nexus_studio.smoothing import mesh_corner_normals
from nexus_studio.splines import record
from nexus_studio.sweeps import SECTIONS, swept, too_wide
from nexus_studio.viewport_render import object_bounds
from tests.standalone import test_line_models
from tests.standalone.test_line_models import HAS_QT, closed, size

BEND = ((0, 0), (4, 0), (4, 3))
CORNERS = ((0, 0), (4, 0), (4, 3), (0, 3))


class SweepTests(unittest.TestCase):
    _tests = test_line_models.LineModelTests
    scene, _run, _line, _shape, _world, _raise = (
        _tests.scene, _tests._run, _tests._line, _tests._shape, _tests._world, _tests._raise)

    def setUp(self):
        self.engine = OperationEngine(Scene())

    def _sweep(self, item, **settings):
        self._run("sweep_spline", object_id=item, **settings)
        return self.scene.objects[item].shown_mesh()

    def _settings(self, item):
        return self.scene.objects[item].modifiers[0]["parameters"]

    def _path(self, spots, closed=False, kind="smooth"):
        points = [[spot, kind, spot, spot] for spot in spots]
        return self._run("create_spline", name="Path", points=points, closed=closed).created_object_ids[0]

    def test_every_section_makes_a_solid_of_the_right_size(self):
        sizes = {"radius": 0.2, "length": 0.5, "width": 0.4, "thickness": 0.05, "corner_radius": 0.0, "steps": 90}
        areas = {"cylinder": math.pi * 0.04, "pipe": math.pi * (0.04 - 0.0225), "bar": 0.2, "tube": 0.2 - 0.12,
                 "half_round": math.pi * 0.02, "quarter_round": math.pi * 0.01, "angle": 0.0425, "channel": 0.06,
                 "tee": 0.0425, "wide_flange": 0.06}
        self.assertEqual(set(SECTIONS), set(areas))
        straight, bend = self._line(((0, 0), (4, 0)), closed=False), self._line(BEND, closed=False)
        frames = [self._line(order) for order in (CORNERS, CORNERS[::-1])]
        for section, area in areas.items():
            with self.subTest(section=section):
                mesh = self._sweep(straight, section=section, **sizes)
                self.assertTrue(closed(mesh))
                self.assertAlmostEqual(4.0 * area, size(mesh), delta=1e-4)
                both = 0.0
                for item in (bend, *frames):
                    mesh = self._sweep(item, section=section, **sizes)
                    self.assertTrue(closed(mesh))
                    self.assertFalse(too_wide(self.scene.objects[item]))
                    if section not in ("quarter_round", "angle", "channel"):  # as heavy left as right
                        self.assertAlmostEqual((7.0 if item == bend else 14.0) * area, size(mesh), delta=4e-4)
                    both += size(mesh) if item != bend else 0.0
                self.assertAlmostEqual(28.0 * area, both, delta=8e-4)
                rounded = self._sweep(straight, section=section, **{**sizes, "corner_radius": 0.08, "steps": 3})
                self.assertTrue(closed(rounded))
                self.assertGreater(size(rounded), 0.0)

    def test_corners_are_cut_off_square_and_the_place_is_right(self):
        frame = self._line(CORNERS)
        self._sweep(frame, section="bar", width=0.4, length=0.2)
        np.testing.assert_allclose(object_bounds(self.scene, frame), ((-0.2, -0.2, -0.1), (4.2, 3.2, 0.1)), atol=1e-9)
        # The left side of the section runs along the line, so all of it lies on one side.
        for order in (CORNERS, CORNERS[::-1]):
            item = self._line(order)
            low, high = [], []
            for align in (3, 5):
                self._sweep(item, section="bar", width=0.4, length=0.2, align=align)
                box = object_bounds(self.scene, item)
                low.append(round(box[0][0], 6))
                high.append(round(box[1][0], 6))
            self.assertEqual(([-0.4, 0.0], [4.0, 4.4]), (sorted(low), sorted(high)))
        self._sweep(frame, align=7)  # its bottom on the line
        self.assertAlmostEqual(0.0, object_bounds(self.scene, frame)[0][2])
        self._sweep(frame, align=-1, offset_y=1.0)
        self.assertAlmostEqual(0.9, object_bounds(self.scene, frame)[0][2])
        self._sweep(frame, offset_y=0.0, angle=90.0)
        np.testing.assert_allclose(object_bounds(self.scene, frame), ((-0.1, -0.1, -0.2), (4.1, 3.1, 0.2)), atol=1e-9)

    def test_paths_through_space_always_close(self):
        chance, made = random.Random(5), 0
        for _round in range(60):
            spots = [tuple(chance.uniform(-3.0, 3.0) for _axis in range(3)) for _spot in range(chance.randint(3, 7))]
            line = record([chance.choice(("smooth", "corner")) for _spot in spots], chance.random() < 0.5)
            settings = {**DEFAULTS["sweep"], "section": chance.choice(list(SECTIONS)), "banking": chance.random() < 0.5,
                        "angle": 25.0}
            try:
                mesh = swept([spot for spot in spots for _part in range(3)], line, settings)
            except SceneError as exc:  # a random corner can fold back completely
                self.assertIn("straight back", str(exc))
                continue
            made += 1
            self.assertTrue(closed(mesh))
            self.assertGreater(size(mesh), 0.0)
        self.assertGreater(made, 55)

    def test_banking_off_keeps_the_section_upright(self):
        path = self._path(((0, 0, 0), (2, 0, 1), (3, 2, 2), (1, 4, 3), (-1, 3, 4)))
        for banking in (True, False):
            mesh = self._sweep(path, section="bar", width=0.2, length=0.2, banking=banking)
            points = np.array(mesh.vertices).reshape(-1, 4, 3)
            level = np.abs((points[:, 1] - points[:, 0])[:, 2]).max()  # the lower side of the bar
            self.assertEqual(banking, bool(level > 0.01))
        # A path that goes up and over does not turn the section around in one stretch.
        over = self._path(((0, 0, 0), (0.2, 0, 1), (1.3, 0, 1.1), (1.4, 0, 0)), kind="corner")
        mesh = self._sweep(over, section="bar", width=0.2, length=0.2, banking=False)
        self.assertAlmostEqual(0.04 * sum(math.dist(*pair) for pair in (
            ((0, 0), (0.2, 1)), ((0.2, 1), (1.3, 1.1)), ((1.3, 1.1), (1.4, 0)))), size(mesh))

    def test_a_picked_line_becomes_the_section(self):
        frame = self._line(CORNERS)
        shape = self._line(((0, 0), (0.4, 0), (0.4, 0.2), (0, 0.2)), name="Shape")
        self._run("scale_object", object_id=shape, factors=(2.0, 1.0, 1.0))
        hole = self._line(((0.1, 0.05), (0.2, 0.05), (0.2, 0.1), (0.1, 0.1)))
        self._sweep(frame, section_id=shape)
        self.assertEqual("custom", self._settings(frame)["section"])
        path = self._line(((0, 0), (4, 0)), closed=False)
        mesh = self._sweep(path, section_id=shape)
        self.assertTrue(closed(mesh))
        self.assertAlmostEqual(4.0 * 0.8 * 0.2, size(mesh))  # as large as it is in the scene
        self._run("attach_objects", target_id=shape, object_ids=[hole])
        self.assertAlmostEqual(0.64, size(self.scene.objects[path].shown_mesh()))  # a copy: it did not change
        mesh = self._sweep(path, section_id=shape)
        self.assertTrue(closed(mesh))
        self.assertAlmostEqual(0.62, size(mesh))
        self.assertAlmostEqual(0.62 * 4.0, size(self._sweep(path, scale=2.0)))
        self._run("delete_object", object_id=shape)
        again = Scene.from_dict(json.loads(json.dumps(self.scene.to_dict())))
        self.assertEqual(self.scene.objects[path].shown_mesh().to_dict(), again.objects[path].shown_mesh().to_dict())
        self._sweep(path, section="cylinder")
        self._sweep(path, section="custom")  # the picked form is remembered
        self.assertAlmostEqual(0.62 * 4.0, size(self.scene.objects[path].shown_mesh()))
        crossed = self._line(((0, 0), (1, 1), (1, 0), (0, 1)))
        self._sweep(path, section_id=crossed)
        self.assertTrue(ends_stay_open(self.scene.objects[path]))
        strip = self._line(((0, 0), (1, 0)), closed=False)
        self.assertEqual(1, len(self._sweep(path, section_id=strip).faces))
        flipped = [np.array(mesh_corner_normals(self._sweep(path, flip=flip))[0]) for flip in (False, True)]
        np.testing.assert_allclose(flipped[0], -flipped[1], atol=1e-9)

    def test_settings_that_cannot_work_are_refused(self):
        path = self._line(((0, 0), (4, 0)), closed=False)
        box = self._run("create_box", name="B", dimensions=(1, 1, 1)).created_object_ids[0]
        self._sweep(path, section="pipe", radius=0.2)
        before = self.scene.objects[path].modifiers
        for wrong in ({"radius": 0.0}, {"thickness": 0.2}, {"section": "star"}, {"align": 9}, {"steps": 101},
                      {"angle": 400.0}, {"banking": 1}, {"section": "custom"}, {"section_id": path}, {"section_id": box},
                      {"radius": float("nan")}, {"corner_radius": -1.0}, {"scale": 0.0}, {"shape": {}}):
            with self.subTest(wrong=wrong), self.assertRaises(OperationError):
                self._run("sweep_spline", object_id=path, **wrong)
        self.assertEqual(before, self.scene.objects[path].modifiers)
        with self.assertRaisesRegex(OperationError, "not a line"):
            self._run("sweep_spline", object_id=box)
        with self.assertRaisesRegex(OperationError, "straight back"):
            self._run("sweep_spline", object_id=self._line(((0, 0), (2, 0), (1, 0)), closed=False))
        tight = self._shape("circle", radius=0.5)
        self._sweep(tight, radius=0.3)
        self.assertFalse(too_wide(self.scene.objects[tight]))
        self._sweep(tight, radius=0.7)
        self.assertTrue(too_wide(self.scene.objects[tight]))

    def test_the_first_size_suits_the_line_and_makers_replace_each_other(self):
        for reach in (0.1, 1.0, 40.0):
            item = self._line(((0, 0), (reach, 0)), closed=False)
            self._sweep(item)
            self.assertAlmostEqual(0.03 * reach, self._settings(item)["radius"], delta=0.005 * reach)
        item = self._line(CORNERS)
        for operation, more in (("sweep_spline", {}), ("extrude_spline", {"amount": 1.0}), ("sweep_spline", {}),
                                ("lathe_spline", {}), ("sweep_spline", {})):
            self._run(operation, object_id=item, **more)
            self.assertEqual([operation.split("_")[0]], [part["type"] for part in self.scene.objects[item].modifiers])
        self.engine.undo()
        self.assertEqual("lathe", self.scene.objects[item].modifiers[0]["type"])

    def test_the_model_keeps_its_place_when_the_pivot_moves(self):
        item = self._path(((0, 0, 0), (2, 0, 1), (3, 2, 2)))
        self._sweep(item, section="angle", width=0.4, length=0.6, thickness=0.1, align=0, offset_x=0.1, angle=15.0)
        self._run("rotate_object", object_id=item, delta_degrees=(30.0, 20.0, 10.0))
        self._run("scale_object", object_id=item, factors=(2.0, 2.0, 2.0))
        before = self._world(item)
        for action, value in (("move", (1.0, 2.0, 3.0)), ("rotate", (40.0, 0.0, 25.0)), ("center", None),
                              ("reset", None)):
            self._run("set_pivot", object_id=item, action=action, value=value)
            np.testing.assert_allclose(self._world(item), before, atol=1e-8)

    def test_a_line_attached_to_a_turned_larger_and_mirrored_one_keeps_its_form(self):
        for scale in ((2.0, 2.0, 2.0), (-1.5, 1.5, 1.5)):
            item = self._line(BEND, closed=False)
            self._sweep(item, section="tee", width=0.4, length=0.6, thickness=0.1, align=2, offset_x=0.1, angle=15.0)
            base = self._line(((9, 0), (12, 0)), closed=False)
            self._run("rotate_object", object_id=item, delta_degrees=(0.0, 0.0, 30.0))
            self._run("scale_object", object_id=item, factors=scale)
            before = self._world(item)
            self._run("attach_objects", target_id=base, object_ids=[item])
            after = self._world(base)[-len(before):]
            gaps = np.linalg.norm(before[:, None] - after[None], axis=2)
            self.assertLess(max(gaps.min(axis=0).max(), gaps.min(axis=1).max()), 1e-8)
            self.assertTrue(closed(self.scene.objects[base].shown_mesh()))

    def test_smoothing_textures_and_live_mesh(self):
        item = self._path(((0, 0, 0), (2, 0, 0), (3, 2, 0)))
        looks = {}
        for section in (True, False):
            for path in (True, False):
                mesh = self._sweep(item, smooth_section=section, smooth_path=path)
                looks[section, path] = len({tuple(np.round(normal, 5)) for normal in mesh_corner_normals(mesh)})
        self.assertLess(looks[True, True], looks[True, False])
        self.assertLess(looks[True, True], looks[False, True])
        mesh = self.scene.objects[item].shown_mesh()
        self.assertEqual([len(face) for face in mesh.faces], [len(uv) for uv in mesh.uv_maps[mesh.active_uv_map]])
        self.assertTrue(build_snapshot(self.scene))

    def test_a_scene_full_of_lines_is_not_worked_out_again_every_time(self):
        items = [self._line(((0, 0), (1 + number, 0)), closed=False) for number in range(40)]
        for item in items:
            self._sweep(item)
        before = [_build(*self._key(item)) for item in items]
        self._run("move_object", object_id=items[0], delta=(1.0, 0.0, 0.0))
        self.assertTrue(all(old is _build(*self._key(item)) for old, item in zip(before, items)))

    def _key(self, item):
        from nexus_studio.line_models import _key
        return _key(self.scene.objects[item])


@unittest.skipUnless(HAS_QT, "PySide6 is an optional desktop dependency")
class SweepWindowTests(unittest.TestCase):
    _tests = test_line_models.LineModelWindowTests
    setUpClass = classmethod(_tests.setUpClass.__func__)
    setUp, tearDown, _drag, _view, _at, _hover, _click, _pull, _square, _paint, _right_click, _flat_square = (
        _tests.setUp, _tests.tearDown, _tests._drag, _tests._view, _tests._at, _tests._hover, _tests._click,
        _tests._pull, _tests._square, _tests._paint, _tests._right_click, _tests._flat_square)

    def _settings(self, item):
        return self.scene.objects[item].modifiers[0]["parameters"]

    def _handles(self):
        return {what: spot for what, spot, *_rest in self.window.drag_tools.handles(self.canvas)}

    def test_sweep_button_and_both_handles(self):
        for view in ("perspective", "top"):
            with self.subTest(view=view):
                self._view(view)
                item = self._flat_square()
                row, tools = self.window.tool_row, self.window.drag_tools
                steps = self.window.engine.generation
                row.pulls["sweep"].click()
                self.assertEqual(("sweep", steps + 1), (tools.tool, self.window.engine.generation))
                self.assertFalse(row.section.isHidden())
                self.assertIn("Cylinder", row.section.text())
                self._paint()
                self.assertEqual({"size"}, set(self._handles()))  # turning a round bar changes nothing
                next(item for item in row.section.menu().actions() if item.text() == "Bar").trigger()
                self.assertEqual("bar", self._settings(item)["section"])
                self.assertEqual({"size", "angle"}, set(self._handles()))
                self._paint()
                before, steps = dict(self._settings(item)), self.window.engine.generation
                middle, spot = self._at((-1.0, -1.0, 0.0)), self._handles()["size"]
                away = (spot[0] - middle[0], spot[1] - middle[1])
                self._drag(spot, away)
                after = self._settings(item)
                self.assertGreater(after["width"], 1.3 * before["width"])
                self.assertAlmostEqual(before["length"] / before["width"], after["length"] / after["width"])
                self.assertEqual(steps + 1, self.window.engine.generation)
                self._right_click()
                self.assertIsNone(tools.tool)
                self.assertTrue(row.section.isHidden())
                self.assertEqual([], self.errors)
                self.window._run("delete_object", {"object_id": item})

    def test_angle_handle_previews_and_can_be_cancelled(self):
        from PySide6.QtCore import QPointF
        self._view("perspective")
        item, tools = self._flat_square(), self.window.drag_tools
        self.window.tool_row.pulls["sweep"].click()
        tools.set_section("bar")
        steps, spot = self.window.engine.generation, self._handles()["angle"]
        for travel in range(-500, 501, 100):
            tools.press(self.canvas, QPointF(*spot))
            tools.move(QPointF(spot[0] + travel, spot[1] + travel))
            self.assertTrue(-180.0 <= self._settings(item)["angle"] <= 180.0)
            if travel == 500:
                self.assertIn("Angle", tools.readout())
            tools.cancel()
        self.assertEqual((0.0, steps), (self._settings(item)["angle"], self.window.engine.generation))
        self._drag(spot, (20, 30))
        self.assertNotEqual(0.0, self._settings(item)["angle"])
        self.assertEqual(steps + 1, self.window.engine.generation)
        self.assertEqual([], self.errors)

    def test_pick_shape_uses_the_clicked_line(self):
        self._view("top")
        item, tools, row = self._flat_square(), self.window.drag_tools, self.window.tool_row
        shape = self.window._run("create_shape", {"kind": "circle", "name": "Shape", "settings": {"radius": 0.2}})
        shape = shape.created_object_ids[0]
        self.window._run("move_object", {"object_id": shape, "delta": (2.0, 0.0, 0.0)})
        self.scene.set_object_selection([item], item)
        self.window.refresh_scene()
        row.pulls["sweep"].click()
        row.pick.click()
        self.assertTrue(tools.picking and row.pick.isChecked() and self.window.sweep_panel.pick.isChecked())
        row.pick.click()
        self.assertFalse(tools.picking)
        row.pick.click()
        self._click((-1.0, 0.0, 0.0))  # the path itself: keep asking
        self.assertTrue(tools.picking)
        self._click((2.2, 0.0, 0.0))
        self.assertFalse(tools.picking)
        self.assertEqual("custom", self._settings(item)["section"])
        self.assertEqual([item], list(self.scene.selected_object_ids))
        self.assertIn(shape, self.scene.objects)
        self.assertIn("Your Own", row.section.text())
        spot = self._handles()["size"]
        middle = self._at((-1.0, -1.0, 0.0))
        self._drag(spot, (spot[0] - middle[0], spot[1] - middle[1]))
        self.assertGreater(self._settings(item)["scale"], 1.3)
        row.pick.click()
        self.window.drag_tools.set_tool(None)
        self.assertFalse(tools.picking)
        self.assertEqual([], self.errors)

    def test_modify_tab_changes_it_at_once(self):
        self._view("top")
        item, window = self._flat_square(), self.window
        window.modifier_type.setCurrentIndex(window.modifier_type.findData("sweep"))
        window.add_modifier()
        panel = window.sweep_panel
        visible = lambda name: panel.form.isRowVisible(panel.fields[name])
        self.assertTrue(window.modifier_form.isRowVisible(panel))
        self.assertFalse(window.modifier_form.isRowVisible(window.modifier_lathe_segments))
        self.assertTrue(window.modifier_apply.isHidden())
        self.assertEqual((True, False, False), (visible("radius"), visible("width"), visible("scale")))
        panel.section.setCurrentIndex(panel.section.findData("tube"))
        self.assertEqual((False, True, True), (visible("radius"), visible("width"), visible("thickness")))
        window.units_combo.setCurrentIndex(window.units_combo.findData("cm"))
        panel.fields["width"].setValue(30.0)
        panel.fields["angle"].setValue(45.0)
        panel.fields["steps"].setValue(2)
        panel.align[4].click()
        panel.boxes["banking"].click()
        found = self._settings(item)
        self.assertAlmostEqual(0.3, found["width"])
        self.assertEqual((45.0, 2, 4, False), tuple(found[key] for key in ("angle", "steps", "align", "banking")))
        self.assertIn("cm", panel.labels["width"][1].text())
        panel.align[4].click()
        self.assertEqual(-1, self._settings(item)["align"])
        self.assertEqual([], self.errors)
        panel.fields["thickness"].setValue(90.0)  # thicker than the tube: refused, and the field goes back
        self.assertEqual(1, len(self.errors))
        self.assertLess(panel.fields["thickness"].value(), 15.0)
        self.errors.clear()
        steps = window.engine.generation
        window.refresh_scene()
        self.assertEqual(steps, window.engine.generation)  # only showing the settings changes nothing
        panel.section.setCurrentIndex(panel.section.findData("custom"))  # nothing picked yet, so it asks
        self.assertTrue(window.drag_tools.picking)
        self.assertEqual("tube", self._settings(item)["section"])
        self.assertIn("Sweep", [action.text() for action in window.object_context_menu(item).actions()])
        panel.section.setCurrentIndex(panel.section.findData("cylinder"))
        panel.fields["radius"].setValue(250.0)
        window.modifier_enabled.click()
        self.assertFalse(self.scene.objects[item].modifiers[0]["enabled"])
        self.assertEqual([], self.errors)


if __name__ == "__main__":
    unittest.main()
