# SPDX-License-Identifier: GPL-2.0-or-later
"""Bend, Twist, Taper, Stretch and what they share with Noise: the forms they make, and their handles and settings in the window."""

import json
import math
from pathlib import Path
import random
import tempfile
import unittest

import numpy as np

from nexus_studio.collada_export import export_collada
from nexus_studio.deforms import DEFAULTS, Gizmo, MAIN, NAMES, deformed, find, moved, points_before
from nexus_studio.live_mesh import _triangulate_face, build_snapshot
from nexus_studio.operations import OperationEngine, OperationError
from nexus_studio.scene import Scene, SceneError
from tests.standalone import test_line_models
from tests.standalone.test_line_models import HAS_QT, closed, size


class DeformTests(unittest.TestCase):
    _tests = test_line_models.LineModelTests
    scene, _run, _line, _shape, _world = _tests.scene, _tests._run, _tests._line, _tests._shape, _tests._world

    def setUp(self):
        self.engine = OperationEngine(Scene())

    def _column(self, segments=40, width=1.0, height=4.0):
        """A box standing around the zero point, with rows of points on its way up."""
        return self._run("create_shape", kind="box", name="Column", settings={
            "width": width, "depth": width, "height": height, "height_segments": segments}).created_object_ids[0]

    def _deform(self, item, kind, **settings):
        self._run("deform_object", object_id=item, kind=kind, **settings)
        return self.scene.objects[item].shown_mesh()

    def _settings(self, item, index=-1):
        return self.scene.objects[item].modifiers[index]["parameters"]

    def _low_high(self, mesh):
        points = np.array(mesh.vertices)
        return points.min(axis=0), points.max(axis=0)

    def test_a_new_one_changes_nothing_and_stands_at_the_bottom(self):
        for kind in DEFAULTS:
            item = self._column()
            before = list(self.scene.objects[item].mesh.vertices)
            mesh = self._deform(item, kind)
            self.assertEqual(before, mesh.vertices)
            low, _high = self._low_high(mesh)
            np.testing.assert_allclose((0.0, 0.0, low[2] + (2.0 if kind == "noise" else 0.0)), self._settings(item)["center"], atol=1e-9)
            self.assertEqual("Z", self._settings(item)["axis"])
            self.assertEqual(NAMES[kind], self.scene.objects[item].modifiers[0]["name"])

    def test_bend_follows_a_circle(self):
        item = self._column(80)
        bottom = min(spot[2] for spot in self.scene.objects[item].mesh.vertices)
        mesh = self._deform(item, "bend", angle=90.0)
        radius, points = 4.0 / (math.pi / 2.0), np.array(mesh.vertices)
        away = np.hypot(points[:, 0] - radius, points[:, 2] - bottom)
        self.assertAlmostEqual(radius - 0.5, away.min(), places=6)  # inner and outer side of the curve
        self.assertAlmostEqual(radius + 0.5, away.max(), places=6)
        self.assertTrue(closed(mesh))
        self.assertAlmostEqual(4.0, size(mesh), delta=0.01)
        top = points[np.abs(points[:, 0] - points[:, 0].max()) < 1e-6]  # lies on its side now
        self.assertAlmostEqual(radius, top[:, 0].max(), places=6)
        # The other way, and to the side.
        self.assertAlmostEqual(-radius, self._low_high(self._deform(item, "bend", angle=-90.0))[0][0], places=6)
        mesh = self._deform(item, "bend", angle=90.0, direction=90.0)
        self.assertAlmostEqual(radius, self._low_high(mesh)[1][1], places=6)
        # All the way round, both ends meet.
        points = np.array(self._deform(item, "bend", angle=360.0, direction=0.0).vertices)
        self.assertAlmostEqual(4.0 / math.pi + 1.0, np.ptp(points[:, 2]), delta=0.01)

    def test_a_small_bend_is_exact(self):
        spots = [(0.0, 0.0, 0.0), (0.3, 0.0, 2.0), (0.0, 0.0, 4.0)]
        angle = 1e-4
        made = deformed(spots, "bend", {**DEFAULTS["bend"], "angle": angle})
        self.assertAlmostEqual(4.0 * math.radians(angle) / 2.0, made[2][0], delta=1e-12)

    def test_twist_turns_the_top_and_keeps_the_bottom(self):
        item = self._column(60)
        before = np.array(self.scene.objects[item].mesh.vertices)
        after = np.array(self._deform(item, "twist", angle=90.0).vertices)
        bottom, top = before[:, 2] < before[:, 2].min() + 1e-9, before[:, 2] > before[:, 2].max() - 1e-9
        np.testing.assert_allclose(before[bottom], after[bottom], atol=1e-9)
        np.testing.assert_allclose(np.column_stack([-before[top][:, 1], before[top][:, 0], before[top][:, 2]]), after[top],
                                   atol=1e-9)
        self.assertAlmostEqual(4.0, size(self.scene.objects[item].shown_mesh()), delta=0.01)
        # Bias keeps the ends and moves the turn away from the center or toward it.
        middle = np.argmin(np.abs(before[:, 2]) + (before[:, 0] < 0.4) + (before[:, 1] < 0.4))
        turned = {}
        for bias in (-50.0, 0.0, 50.0):
            made = np.array(self._deform(item, "twist", bias=bias).vertices)
            np.testing.assert_allclose(after[top], made[top], atol=1e-9)
            turned[bias] = math.atan2(made[middle][1], made[middle][0]) - math.atan2(before[middle][1], before[middle][0])
        self.assertTrue(turned[-50.0] > turned[0.0] > turned[50.0] > 0.0)

    def test_twist_from_the_middle_still_turns_by_the_whole_angle(self):
        for bias in (0.0, 40.0):
            item = self._column()
            self._deform(item, "twist", angle=60.0, bias=bias)
            made = np.array(self._deform(item, "twist", align="center").vertices)
            before = np.array(self.scene.objects[item].mesh.vertices)
            index = [int(np.argmax(before @ way)) for way in ((1, 1, 100), (1, 1, -100))]
            turn = [math.degrees(math.atan2(made[i][1], made[i][0])) - 45.0 for i in index]
            self.assertAlmostEqual(60.0, turn[0] - turn[1], places=6)
            self.assertAlmostEqual(0.0, sum(turn), places=6)

    def test_taper(self):
        item = self._column(1)
        self.assertAlmostEqual(4.0 * (1.0 + 0.5 + 0.25) / 3.0, size(self._deform(item, "taper", amount=-0.5)))
        low, high = self._low_high(self._deform(item, "taper", amount=1.0))
        np.testing.assert_allclose((2.0, 2.0, 4.0), high - low)
        low, high = self._low_high(self._deform(item, "taper", effect="first"))
        np.testing.assert_allclose((2.0, 1.0, 4.0), high - low)
        low, high = self._low_high(self._deform(item, "taper", effect="second"))
        np.testing.assert_allclose((1.0, 2.0, 4.0), high - low)
        # A point stays closed and never turns inside out.
        mesh = self._deform(item, "taper", amount=-3.0, effect="both")
        self.assertTrue(closed(mesh))
        self.assertAlmostEqual(4.0 / 3.0, size(self._deform(item, "taper", amount=-1.0)), delta=0.01)
        # Curve rounds the sides and leaves both ends as they are; Symmetry does the same on both sides.
        fine = self._column(40)
        points = np.array(self._deform(fine, "taper", curve=2.0).vertices)
        self.assertAlmostEqual(1.5, np.ptp(points[:, 0]))
        ends = points[np.abs(points[:, 2]) > 2.0 - 1e-9]
        self.assertAlmostEqual(1.0, np.ptp(ends[:, 0]))
        points = np.array(self._deform(fine, "taper", curve=0.0, amount=2.0, align="center", symmetry=True).vertices)
        for way in (points[:, 2] > 2.0 - 1e-9, points[:, 2] < -2.0 + 1e-9):
            self.assertAlmostEqual(2.0, np.ptp(points[way][:, 0]))

    def test_stretch(self):
        item = self._column(40)
        for amount, length, middle in ((1.0, 8.0, 0.5), (-1.0, 2.0, 2.0)):
            points = np.array(self._deform(item, "stretch", stretch=amount).vertices)
            self.assertAlmostEqual(length, np.ptp(points[:, 2]))
            half = np.abs(points[:, 2] - (points[:, 2].min() + points[:, 2].max()) / 2.0) < 1e-6
            self.assertAlmostEqual(middle, np.ptp(points[half][:, 0]))
            ends = points[points[:, 2] < points[:, 2].min() + 1e-9]
            self.assertAlmostEqual(1.0, np.ptp(ends[:, 0]))
            self.assertAlmostEqual(-2.0, points[:, 2].min())  # the center stays

    def test_limits_leave_the_rest_in_form(self):
        item = self._column(40)
        self._deform(item, "bend", angle=90.0, limit=True)
        self.assertEqual((4.0, 0.0), (self._settings(item)["upper"], self._settings(item)["lower"]))
        before = np.array(self.scene.objects[item].mesh.vertices)
        after = np.array(self._deform(item, "bend", upper=3.0, lower=0.0).vertices)
        after = np.array(self._deform(item, "bend", center=[0.0, 0.0, -1.0], upper=2.0).vertices)
        below = before[:, 2] < -1.0 + 1e-9
        np.testing.assert_allclose(before[below], after[below], atol=1e-9)
        above = before[:, 2] > 1.0 - 1e-9
        one, two = before[above], after[above]  # turned as a whole: all distances stay
        np.testing.assert_allclose(np.linalg.norm(one[:, None] - one[None], axis=2),
                                   np.linalg.norm(two[:, None] - two[None], axis=2), atol=1e-9)
        self.assertAlmostEqual(1.0, np.ptp(two[:, 0]))  # the straight part above the bend lies on its side
        for kind in ("twist", "stretch", "taper"):
            other = self._column(40)
            self._deform(other, kind, **{MAIN[kind]: 1.0}, limit=True)
            points = np.array(self._deform(other, kind, upper=2.0).vertices)
            top = points[before[:, 2] > 1e-6]
            self.assertAlmostEqual(2.0 - 0.1, np.ptp(top[:, 2]), places=6)  # keeps its length

    def test_axes_work_alike(self):
        random.seed(5)
        spots = [tuple(random.uniform(-1, 1) for _ in range(3)) for _spot in range(30)]
        for kind, more in (("bend", {"angle": 70.0, "direction": 25.0}), ("twist", {"angle": 70.0, "bias": 20.0}),
                           ("taper", {"amount": 0.7, "curve": 0.3, "effect": "first"}), ("stretch", {"stretch": 0.4})):
            expected = np.array(deformed(spots, kind, {**DEFAULTS[kind], **more}))
            for axis, order in (("X", (2, 0, 1)), ("Y", (1, 2, 0))):
                turned = [tuple(spot[index] for index in order) for spot in spots]
                made = np.array(deformed(turned, kind, {**DEFAULTS[kind], **more, "axis": axis}))
                np.testing.assert_allclose(expected[:, order], made, atol=1e-9)

    def test_moving_or_turning_the_pivot_keeps_the_form(self):
        random.seed(8)
        for kind in DEFAULTS:
            item = self._column(12)
            self._run("move_object", object_id=item, delta=(3.0, 1.0, 2.0))
            self._deform(item, kind, **{MAIN[kind]: 0.8 if kind in ("taper", "stretch") else 80.0}, limit=True)
            self._deform(item, kind, upper=2.5, axis=random.choice("YZ"), align="center")
            before = self._world(item)
            self._run("set_pivot", object_id=item, action="move", value=[0.4, -0.7, 0.9])
            np.testing.assert_allclose(before, self._world(item), atol=1e-7)
            self._run("set_pivot", object_id=item, action="rotate", value=[20.0, 50.0, -35.0])
            np.testing.assert_allclose(before, self._world(item), atol=1e-7)
        # Mirrored and evenly scaled spaces as well.
        spots = np.array([[random.uniform(-1, 1) for _ in range(3)] for _spot in range(20)])
        shift = np.array([[0, -2.0, 0, 1], [2.0, 0, 0, 2], [0, 0, -2.0, 3], [0, 0, 0, 1]])
        for kind in DEFAULTS:
            settings = {**DEFAULTS[kind], MAIN[kind]: 0.9, "limit": True, "upper": 0.5, "lower": -0.4}
            one = np.array(deformed(spots, kind, settings)) @ shift[:3, :3].T + shift[:3, 3]
            two = deformed(spots @ shift[:3, :3].T + shift[:3, 3], kind, moved(settings, shift))
            np.testing.assert_allclose(one, two, atol=1e-9)

    def test_they_work_together_and_on_line_models(self):
        line = self._line(((-0.5, -0.5), (0.5, -0.5), (0.5, 0.5), (-0.5, 0.5)))
        with self.assertRaisesRegex(OperationError, "no surface yet"):
            self._run("deform_object", object_id=line, kind="bend")
        self._run("extrude_spline", object_id=line, amount=4.0, segments=30)
        self._deform(line, "twist", angle=90.0)
        self._deform(line, "bend", angle=45.0)
        self._deform(line, "bend", angle=45.0, new=True, direction=90.0)
        self.assertEqual(["extrude", "twist", "bend", "bend"], [part["type"] for part in self.scene.objects[line].modifiers])
        mesh = self.scene.objects[line].shown_mesh()
        self.assertTrue(closed(mesh))
        self.assertAlmostEqual(4.0, size(mesh), delta=0.1)
        first = self.scene.objects[line].modifiers[2]["id"]
        self._run("deform_object", object_id=line, kind="bend", modifier_id=first, angle=10.0)
        self.assertEqual([10.0, 45.0], [part["parameters"]["angle"] for part in self.scene.objects[line].modifiers[2:]])
        self._run("extrude_spline", object_id=line, amount=6.0)  # the line below stays alive
        self.assertAlmostEqual(6.0, size(self.scene.objects[line].shown_mesh()), delta=0.15)
        self._run("convert_to_editable_poly", object_id=line)
        self.assertEqual([], self.scene.objects[line].modifiers)
        self.assertAlmostEqual(6.0, size(self.scene.objects[line].mesh), delta=0.15)

    def test_a_flat_sheet_gets_an_axis_that_works(self):
        sheet = self._run("create_plane", name="Sheet", width=4.0, depth=1.0).created_object_ids[0]
        self._deform(sheet, "bend", angle=90.0)
        self.assertEqual("X", self._settings(sheet)["axis"])
        self.assertGreater(np.ptp(np.array(self.scene.objects[sheet].shown_mesh().vertices), axis=0).min(), 0.4)
        flat = self._deform(sheet, "bend", axis="Z")
        self.assertEqual(self.scene.objects[sheet].mesh.vertices, flat.vertices)

    def test_undo_saving_and_sending(self):
        item = self._column(10)
        before = json.dumps(self.scene.to_dict())
        for kind in DEFAULTS:
            self._deform(item, kind, **{MAIN[kind]: 0.5})
        shown = self.scene.objects[item].shown_mesh()
        again = Scene.from_dict(json.loads(json.dumps(self.scene.to_dict())))
        self.assertEqual(shown.vertices, again.objects[item].shown_mesh().vertices)
        self.assertEqual(shown.uv_maps, self.scene.objects[item].mesh.uv_maps)  # textures stay where they were
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "column.dae"
            export_collada(path, self.scene)
            self.assertGreater(path.stat().st_size, 1000)
        self.assertTrue(build_snapshot(self.scene))
        for _kind in DEFAULTS:
            self.engine.undo()
        self.assertEqual(before, json.dumps(self.scene.to_dict()))

    def test_twisted_models_can_be_sent_to_the_viewer(self):
        """Their sides are not flat, which the sender used to refuse."""
        item = self._column(6)
        self._deform(item, "twist", angle=200.0)
        self._deform(item, "bend", angle=60.0)
        self.scene.set_object_selection([item], item)
        shown = self.scene.objects[item].shown_mesh()
        with self.assertRaisesRegex(SceneError, "non-planar"):
            shown.triangulate_faces(list(range(len(shown.faces))))
        for face in range(len(shown.faces)):
            corners = [shown.vertices[index] for index in shown.faces[face]]
            around = np.cross(np.subtract(corners[2], corners[0]), np.subtract(corners[3], corners[1]))
            made = _triangulate_face(shown, shown.faces[face], face)
            self.assertEqual(2, len(made))
            for a, b, c in made:  # none of them looks the other way
                one = np.cross(np.subtract(corners[b], corners[a]), np.subtract(corners[c], corners[a]))
                self.assertGreater(one @ around, 0.0)
        self.assertTrue(build_snapshot(self.scene))

    def test_wrong_settings_are_refused_and_change_nothing(self):
        item = self._column(2)
        self._deform(item, "bend", angle=20.0)
        before = json.dumps(self.scene.to_dict())
        for kind, wrong in (("bend", {"angle": math.nan}), ("bend", {"angle": 5000.0}), ("bend", {"axis": "W"}),
                            ("bend", {"amount": 1.0}), ("bend", {"upper": -1.0}), ("bend", {"lower": 1.0}),
                            ("bend", {"limit": 1}), ("bend", {"center": [0.0, 1.0]}), ("bend", {"align": "top"}),
                            ("bend", {"modifier_id": "none"}), ("twist", {"bias": 101.0}), ("taper", {"effect": "x"}),
                            ("taper", {"amount": 11.0}), ("stretch", {"stretch": "1"}), ("wave", {})):
            with self.subTest(kind=kind, wrong=wrong), self.assertRaises(OperationError):
                self._run("deform_object", object_id=item, kind=kind, **wrong)
        self.assertEqual(before, json.dumps(self.scene.to_dict()))
        broken = json.loads(before)
        found = next(obj for obj in broken["objects"] if obj["id"] == item) if isinstance(broken["objects"], list) \
            else broken["objects"][item]
        found["modifiers"][0]["parameters"]["turn"] = [[1, 0, 0], [1, 0, 0], [0, 0, 1]]
        with self.assertRaises(SceneError):
            Scene.from_dict(broken)

    def test_groups_are_refused(self):
        one, two = self._column(1), self._column(1)
        group = self._run("group_objects", object_ids=[one, two]).created_object_ids[0]
        with self.assertRaisesRegex(OperationError, "Open the group"):
            self._run("deform_object", object_id=group, kind="bend")

    def test_handles_lie_on_the_changed_model(self):
        item = self._column(40)
        for kind, value in (("bend", 90.0), ("taper", 1.0), ("stretch", 1.0)):
            points = np.array(self._deform(item, kind, **{MAIN[kind]: value}).vertices)
            found = find(self.scene.objects[item], kind)
            gizmo = Gizmo(points_before(self.scene.objects[item], found["id"]), kind, found["parameters"])
            spot = np.array(gizmo.spot(MAIN[kind]))
            self.assertLess(np.abs(points - spot).sum(axis=1).min(), 1.1)
            for line in gizmo.outline():  # the box is changed with the model
                self.assertLess(max(np.linalg.norm(points - part, axis=1).min() for part in line), 0.2)
            self._run("set_object_modifiers", object_id=item, modifiers=[])


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class DeformWindowTests(unittest.TestCase):
    _tests = test_line_models.LineModelWindowTests
    setUpClass = classmethod(_tests.setUpClass.__func__)
    setUp, tearDown, _drag, _view, _at, _hover, _click, _paint, _right_click = (
        _tests.setUp, _tests.tearDown, _tests._drag, _tests._view, _tests._at, _tests._hover, _tests._click, _tests._paint,
        _tests._right_click)

    def _start(self, segments=20, name="Column", x=0.0, distance=4.0):
        if self.box.id in self.scene.objects:
            self.window._run("delete_object", {"object_id": self.box.id})
        item = self.window._run("create_shape", {"kind": "box", "name": name, "settings": {
            "width": 0.6, "depth": 0.6, "height": 2.0, "height_segments": segments}}).created_object_ids[0]
        self.window._run("move_object", {"object_id": item, "delta": (x, 0.0, 0.0)})
        self.canvas.state.distance = distance
        self.scene.set_object_selection([item], item)
        self.window.refresh_scene()
        return item

    def _choose(self, name):
        next(action for action in self.window.tool_row.deform.menu().actions() if action.text() == name).trigger()

    def _handles(self):
        return {what.split(":")[1]: spot for what, spot, *_rest in self.window.drag_tools.handles(self.canvas)}

    def _values(self, item, index=-1):
        return self.scene.objects[item].modifiers[index]["parameters"]

    def _pull(self, name, x, y):
        self._drag(self._handles()[name], (x, y))

    def test_the_row_button_starts_each_and_one_drag_is_one_undo_step(self):
        self._view("front")
        row, tools = self.window.tool_row, self.window.drag_tools
        for name, shown, handle, move in (
                ("Bend", {"center", "direction", "angle"}, "angle", (60, 10)),
                ("Twist", {"center", "angle"}, "angle", (50, 0)),
                ("Taper", {"center", "curve", "amount"}, "amount", (-20, 0)),
                ("Stretch", {"center", "stretch"}, "stretch", (0, -40))):
            with self.subTest(name=name):
                item = self._start()
                self.assertEqual("Deform", row.deform.text())
                self._choose(name)
                self.assertEqual((name.lower(), name), (tools.tool, row.deform.text()))
                self.assertEqual(shown, set(self._handles()))
                self.assertTrue(row.copy.isHidden())
                self.assertFalse(row.deform_axis.isHidden())
                steps = self.window.engine.generation
                self._pull(handle, *move)
                self.assertEqual(steps + 1, self.window.engine.generation)
                self.assertGreater(abs(self._values(item)[handle]), 0.05)
                self._paint()
                self.window.engine.undo()
                self.window.refresh_scene()
                self.assertEqual(0.0, self._values(item)[handle])
                self._right_click()
                self.assertIsNone(tools.tool)
                self.assertFalse(row.copy.isHidden())
                self.window._run("delete_object", {"object_id": item})
        self.assertEqual([], self.errors)

    def test_handles_follow_the_mouse(self):
        for view in ("front", "perspective"):
            self._view(view)
            for name, handle, move in (("Bend", "angle", (45, 15)), ("Bend", "angle", (-50, 20)), ("Taper", "amount", (25, 0)),
                                       ("Stretch", "stretch", (0, -30)), ("Bend", "center", (0, -20))):
                with self.subTest(view=view, name=name, handle=handle):
                    item = self._start()
                    self._choose(name)
                    if handle == "center":
                        self._pull("angle", 40, 10)
                    before = self._handles()[handle]
                    self._pull(handle, *move)
                    after = self._handles()[handle]
                    self.assertGreater(math.dist(before, after), 12.0)
                    self.assertLess(math.dist(after, (before[0] + move[0], before[1] + move[1])),
                                    math.dist(before, (before[0] + move[0], before[1] + move[1])) * 0.65)
                    self.window.drag_tools.set_tool(None)
                    self.window._run("delete_object", {"object_id": item})
        self.assertEqual([], self.errors)

    def test_squares_of_a_small_model_stay_apart(self):
        for view in ("front", "top", "perspective"):
            self._view(view)
            item = self._start(distance=60.0)
            for name in ("Bend", "Twist", "Taper", "Stretch"):
                self._choose(name)
                self.window._run("deform_object", {"object_id": item, "kind": name.lower(), "limit": True,
                                                   MAIN[name.lower()]: 0.5})
                spots = list(self._handles().values())
                self.assertGreater(len(spots), 3)
                self.assertGreater(min(math.dist(a, b) for index, a in enumerate(spots) for b in spots[:index]), 22.0)
        self.assertEqual([], self.errors)

    def test_a_handle_that_points_at_the_viewer_still_works(self):
        self._view("left")  # the model leans toward the viewer or away
        item = self._start()
        self._choose("Bend")
        self._pull("angle", 0, -60)
        first = self._values(item)["angle"]
        self.assertGreater(first, 10.0)
        self._view("front")
        self._choose("Twist")
        self._pull("angle", 60, 0)
        self.assertGreater(self._values(item)["angle"], 10.0)
        self.assertEqual([], self.errors)

    def test_angle_snap_escape_and_limits(self):
        from PySide6.QtCore import QPointF
        self._view("front")
        item, tools, row = self._start(), self.window.drag_tools, self.window.tool_row
        self.window.angle_snap.setChecked(True)
        self.window.angle_step.setValue(15.0)
        self._choose("Bend")
        self._pull("angle", 50, 10)
        angle = self._values(item)["angle"]
        self.assertTrue(angle and abs(angle / 15.0 - round(angle / 15.0)) < 1e-9)
        self.window.angle_snap.setChecked(False)
        spot, steps = self._handles()["angle"], self.window.engine.generation
        tools.press(self.canvas, QPointF(*spot))
        tools.move(QPointF(spot[0] - 60, spot[1]))
        self.assertIn("Angle", tools.readout())
        tools.cancel()
        self.assertEqual((angle, steps), (self._values(item)["angle"], self.window.engine.generation))
        row.deform_limit.click()
        self.assertTrue(row.deform_limit.isChecked())
        self.assertEqual({"center", "direction", "angle", "upper", "lower"}, set(self._handles()))
        self.window.snap_toggle.setChecked(False)
        self._pull("upper", 0, 40)
        self.assertTrue(0.0 < self._values(item)["upper"] < 1.95)
        self._paint()
        next(action for action in row.deform_axis.menu().actions() if action.text() == "X").trigger()
        self.assertEqual(("X", "Axis: X"), (self._values(item)["axis"], row.deform_axis.text()))
        self.assertEqual([], self.errors)

    def test_modify_tab(self):
        self._view("front")
        item, window = self._start(), self.window
        panel, tools = window.deform_panel, window.drag_tools
        for kind in DEFAULTS:
            window.modifier_type.setCurrentIndex(window.modifier_type.findData(kind))
            window.add_modifier()
            self.assertEqual(kind, tools.tool)
            self.assertTrue(window.modifier_form.isRowVisible(panel))
            self.assertTrue(window.modifier_apply.isHidden())
            self.assertTrue(panel.handles.isChecked())
            for name, field in panel.fields.items():
                shown = name in DEFAULTS[kind] and name not in ("upper", "lower", "roughness", "iterations")
                self.assertEqual(shown, panel.form.isRowVisible(field), (kind, name))
            panel.fields[MAIN[kind]].setValue(0.5)
            self.assertEqual(0.5, self._values(item)[MAIN[kind]])
        self.assertEqual(list(DEFAULTS), [part["type"] for part in self.scene.objects[item].modifiers])
        window.modifier_stack.setCurrentIndex(2)  # Taper, while the handles of Stretch are on
        self.assertFalse(panel.handles.isChecked())
        panel.handles.click()
        self.assertEqual("taper", tools.tool)
        self.assertEqual(["X and Y", "X", "Y"], [panel.effect.itemText(index) for index in range(3)])
        panel.symmetry.click()
        panel.limit.click()
        self.assertTrue(panel.form.isRowVisible(panel.fields["upper"]))
        window.units_combo.setCurrentIndex(window.units_combo.findData("cm"))
        self.assertGreater(panel.fields["upper"].value(), 150.0)
        panel.fields["upper"].setValue(100.0)
        self.assertAlmostEqual(1.0, self._values(item, 2)["upper"])
        self.assertTrue(self._values(item, 2)["symmetry"])
        steps = window.engine.generation
        window.refresh_scene()
        self.assertEqual(steps, window.engine.generation)  # only showing the settings changes nothing
        self.assertEqual([], self.errors)

    def test_two_bends_and_another_model(self):
        self._view("front")
        other = self._start(name="Other", x=1.6)
        item, window, tools = self._start(x=-1.2), self.window, self.window.drag_tools
        self._choose("Bend")
        window.modifier_type.setCurrentIndex(window.modifier_type.findData("bend"))
        window.add_modifier()
        self.assertEqual(2, len(self.scene.objects[item].modifiers))
        window.modifier_stack.setCurrentIndex(0)
        self._pull("angle", 40, 10)
        self.assertNotEqual(0.0, self._values(item, 0)["angle"])
        self.assertEqual(0.0, self._values(item, 1)["angle"])
        window._leave_view_tools()
        self._choose("Bend")  # shows the chosen one again, and adds nothing
        self.assertEqual(2, len(self.scene.objects[item].modifiers))
        self._click((1.6, 0.0, 0.0))
        self.assertEqual((other, None), (self.scene.active_object_id, tools.tool))
        self.assertEqual([], self.scene.objects[other].modifiers)
        self._choose("Twist")
        window.engine.undo()
        window.refresh_scene()
        self.assertIsNone(tools.tool)
        self.assertEqual([], self.errors)

    def test_few_rows_are_mentioned_and_lines_need_a_surface(self):
        self._view("front")
        self._start(segments=1)
        self._choose("Bend")
        self.assertIn("Segments", self.window.statusBar().currentMessage())
        self.window.deform_panel.fields["angle"].setValue(45.0)
        self.assertIn("Segments", self.window.deform_panel.note.text())
        line = self.window._run("create_spline", {"name": "Line", "points": [
            [spot, "corner", spot, spot] for spot in ((0, 0, 0), (1, 0, 0), (1, 1, 0))], "closed": True}).created_object_ids[0]
        self.scene.set_object_selection([line], line)
        self.window.refresh_scene()
        self.assertTrue(self.window.tool_row.deform.isHidden())
        self.assertNotIn("Deform", [action.text() for action in self.window.object_context_menu(line).actions()])
        self.window._run("extrude_spline", {"object_id": line, "amount": 1.0})
        self.assertFalse(self.window.tool_row.deform.isHidden())
        self.assertIn("Deform", [action.text() for action in self.window.object_context_menu(line).actions()])
        self._choose("Taper")
        self.assertEqual("taper", self.window.drag_tools.tool)
        self.assertEqual([], self.errors)


if __name__ == "__main__":
    unittest.main()
