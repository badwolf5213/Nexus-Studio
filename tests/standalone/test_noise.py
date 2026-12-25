# SPDX-License-Identifier: GPL-2.0-or-later
"""The Noise modifier: its bumps, its settings and its handles."""

import unittest

import numpy as np

from nexus_studio.deforms import DEFAULTS, Gizmo, deformed, moved, points_before
from nexus_studio.noise import layered, perlin
from nexus_studio.operations import OperationEngine, OperationError
from nexus_studio.scene import Scene
from tests.standalone import test_deforms
from tests.standalone.test_line_models import HAS_QT, closed

if HAS_QT:
    from PySide6.QtCore import QPointF


class NoiseMathTests(unittest.TestCase):
    def test_smooth_steady_and_between_minus_one_and_one(self):
        spots = np.random.default_rng(1).uniform(-50, 50, (20000, 3))
        for values in (perlin(spots, 3), layered(spots, 3, 0.5, 6)):
            self.assertLessEqual(np.abs(values).max(), 1.0)
            self.assertLess(abs(values.mean()), 0.02)
            self.assertGreater(values.std(), 0.1)
        np.testing.assert_array_equal(perlin(spots, 3), perlin(spots, 3))
        self.assertGreater(np.abs(perlin(spots, 3) - perlin(spots, 4)).max(), 0.5)
        near = perlin(spots + 1e-5, 3) - perlin(spots, 3)
        self.assertLess(np.abs(near).max(), 1e-4)  # no jumps, also where two cells meet
        np.testing.assert_allclose(0.0, perlin(np.array([(3.0, -2.0, 300.0)]), 0), atol=1e-12)


class NoiseTests(unittest.TestCase):
    scene, _run, _deform, _settings = (test_deforms.DeformTests.scene, test_deforms.DeformTests._run,
                                       test_deforms.DeformTests._deform, test_deforms.DeformTests._settings)

    def setUp(self):
        self.engine = OperationEngine(Scene())
        self.item = self._run("create_shape", kind="plane", name="Ground", settings={
            "width": 6.0, "depth": 6.0, "width_segments": 30, "depth_segments": 30}).created_object_ids[0]
        self.flat = np.array(self.scene.objects[self.item].mesh.vertices)

    def test_ground(self):
        made = np.array(self._deform(self.item, "noise", strength_z=0.5).vertices)
        np.testing.assert_array_equal(self.flat[:, :2], made[:, :2])
        self.assertLessEqual(np.abs(made[:, 2]).max(), 0.5)
        self.assertGreater(np.ptp(made[:, 2]), 0.3)
        self.assertEqual((2.0, "Z", [0.0, 0.0, 0.0]), tuple(self._settings(self.item)[name]
                                                           for name in ("scale", "axis", "center")))
        again = np.array(self._deform(self.item, "noise", seed=5).vertices)
        self.assertGreater(np.abs(again - made).max(), 0.05)
        rough = np.array(self._deform(self.item, "noise", seed=0, fractal=True, roughness=1.0).vertices)
        bend = lambda points: np.abs(np.diff(points[:, 2].reshape(31, 31), 2, axis=1)).mean()
        self.assertGreater(bend(rough), 1.5 * bend(made))

    def test_a_solid_stays_closed_and_follows_the_pivot(self):
        box = self._run("create_shape", kind="box", name="Rock", settings={
            "width": 2.0, "depth": 2.0, "height": 2.0, "width_segments": 8, "depth_segments": 8,
            "height_segments": 8}).created_object_ids[0]
        mesh = self._deform(box, "noise", strength_x=0.2, strength_y=0.2, strength_z=0.2, fractal=True)
        self.assertTrue(closed(mesh))
        settings, points = self._settings(box), np.array(self.scene.objects[box].mesh.vertices)
        shift = np.eye(4)
        shift[:3, :3] = 2.0 * np.array([(0.0, -1.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)])
        shift[:3, 3] = (3.0, 4.0, 5.0)
        there = lambda spots: np.array(spots) @ shift[:3, :3].T + shift[:3, 3]
        np.testing.assert_allclose(there(mesh.vertices), deformed(there(points), "noise", moved(settings, shift)), atol=1e-9)

    def test_settings_are_checked(self):
        for wrong in ({"seed": 1.5}, {"iterations": 0}, {"roughness": 2.0}, {"fractal": 1}, {"scale": 0.0},
                      {"strength_z": float("nan")}, {"angle": 3.0}):
            with self.assertRaises(OperationError, msg=wrong):
                self._run("deform_object", object_id=self.item, kind="noise", **wrong)
        self.assertEqual([], self.scene.objects[self.item].modifiers)

    def test_handles_stand_an_arrow_away_from_the_model(self):
        self._run("deform_object", object_id=self.item, kind="noise", strength_z=0.5)
        obj = self.scene.objects[self.item]
        gizmo = Gizmo(points_before(obj, obj.modifiers[0]["id"]), "noise", obj.modifiers[0]["parameters"])
        self.assertEqual(["strength_x", "strength_y", "strength_z", "scale"], gizmo.names())
        np.testing.assert_allclose((0.0, 0.0, 0.5), gizmo.spot("strength_z"), atol=1e-12)
        np.testing.assert_allclose((4.0, 0.0, 0.0), gizmo.spot("strength_x", 1.0), atol=1e-12)
        self.assertAlmostEqual(2.0, float(np.linalg.norm(gizmo.spot("scale"))))


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class NoiseWindowTests(unittest.TestCase):
    _tests = test_deforms.DeformWindowTests
    setUpClass, setUp = classmethod(_tests.setUpClass.__func__), _tests.setUp
    tearDown, _view, _choose, _handles = _tests.tearDown, _tests._view, _tests._choose, _tests._handles
    _pull, _values, _paint, _drag = _tests._pull, _tests._values, _tests._paint, _tests._drag

    def test_drag_and_modify_tab(self):
        self._view("front")
        window, row = self.window, self.window.tool_row
        item = window._run("create_shape", {"kind": "box", "name": "b", "settings": {
            "width": 2.0, "depth": 2.0, "height": 2.0, "width_segments": 10, "depth_segments": 10,
            "height_segments": 10}}).created_object_ids[0]
        self.scene.set_object_selection([item], item)
        window.refresh_scene()
        self._choose("Noise")
        self.assertEqual("noise", window.drag_tools.tool)
        self.assertEqual({"strength_x", "strength_y", "strength_z", "scale"}, set(self._handles()))
        self.assertTrue(row.deform_axis.isHidden() and row.deform_limit.isHidden())
        steps = window.engine.generation
        self._pull("strength_z", 0, -30)
        self.assertGreater(self._values(item)["strength_z"], 0.05)
        self.assertEqual(steps + 1, window.engine.generation)
        self._pull("scale", 20, 0)
        self.assertGreater(self._values(item)["scale"], 0.67)
        self._paint()
        panel = window.deform_panel
        shown = lambda widget: panel.form.isRowVisible(widget)
        self.assertFalse(shown(panel.axis) or shown(panel.ends) or shown(panel.limit) or shown(panel.fields["roughness"]))
        panel.fractal.click()
        self.assertTrue(self._values(item)["fractal"] and shown(panel.fields["roughness"]))
        panel.fields["seed"].setValue(12)
        panel.fields["iterations"].setValue(3)
        self.assertEqual((12, 3), (self._values(item)["seed"], self._values(item)["iterations"]))
        window.units_combo.setCurrentIndex(window.units_combo.findData("cm"))
        panel.fields["strength_x"].setValue(25.0)
        self.assertAlmostEqual(0.25, self._values(item)["strength_x"])
        self._choose("Bend")
        self.assertTrue(shown(panel.axis) and shown(panel.ends) and not shown(panel.fractal))
        self.assertEqual([], self.errors)
        self.assertEqual(set(DEFAULTS["noise"]), set(self._values(item, 0)))
