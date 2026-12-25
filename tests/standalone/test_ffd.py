# SPDX-License-Identifier: GPL-2.0-or-later
"""FFD: how a cage forms a model, and dragging its control points."""

import json
import math
import unittest

import numpy as np

from nexus_studio.ffd import SIZES, cage, control_points, fitted, formed, moved, settings_problem
from nexus_studio.operations import OperationEngine, OperationError
from nexus_studio.scene import Scene
from nexus_studio.viewport_render import project_world_point
from tests.standalone import test_deforms, test_line_models
from tests.standalone.test_line_models import HAS_QT, closed, size as volume

if HAS_QT:
    from PySide6.QtCore import QPointF, Qt


class CageTests(unittest.TestCase):
    def setUp(self):
        self.points = np.random.default_rng(2).uniform((-1, -2, 0), (1, 2, 3), (400, 3))

    def test_a_new_cage_fits_and_changes_nothing(self):
        for size in SIZES:
            settings = fitted(self.points, size)
            self.assertIsNone(settings_problem(settings))
            self.assertEqual(list(map(tuple, self.points.tolist())), formed(list(map(tuple, self.points.tolist())), settings))
            spots = control_points(settings)
            np.testing.assert_allclose(self.points.min(axis=0), spots.min(axis=0))
            np.testing.assert_allclose(self.points.max(axis=0), spots.max(axis=0))
            self.assertEqual(3 * size * size * (size - 1), len(cage(size)))

    def test_moving_all_points_moves_the_model_and_a_corner_moves_only_its_side(self):
        for size in SIZES:
            settings = fitted(self.points, size)
            settings["offsets"] = [[1.0, 2.0, -3.0]] * size ** 3
            np.testing.assert_allclose(self.points + (1, 2, -3), formed(self.points, settings), atol=1e-9)
            settings = fitted(self.points, size)
            settings["offsets"][-1] = [0.5, 0.0, 0.0]
            corners = control_points(fitted(self.points, size))[[0, -1]]
            np.testing.assert_allclose(corners + ((0, 0, 0), (0.5, 0, 0)), formed(corners, settings), atol=1e-9)

    def test_a_larger_size_is_a_scale(self):
        settings = fitted(self.points, 4)
        settings["offsets"] = (control_points(settings) - settings["center"]).tolist()  # twice as far from the middle
        np.testing.assert_allclose(2.0 * self.points - settings["center"], formed(self.points, settings), atol=1e-9)

    def test_outside_the_box(self):
        settings = fitted(self.points, 2)
        settings["offsets"] = [[0.0, 0.0, 1.0]] * 8
        far = [(9.0, 0.0, 0.0), (0.0, 0.0, 1.0)]
        self.assertEqual([(9.0, 0.0, 0.0), (0.0, 0.0, 2.0)], [tuple(np.round(spot, 9)) for spot in formed(far, settings)])
        settings["outside"] = True
        np.testing.assert_allclose([(9.0, 0.0, 1.0), (0.0, 0.0, 2.0)], formed(far, settings), atol=1e-9)

    def test_follows_the_pivot(self):
        turn = np.array([(0.0, -1.0, 0.0), (0.6, 0.0, -0.8), (0.8, 0.0, 0.6)])
        shift = np.eye(4)
        shift[:3, :3], shift[:3, 3] = 0.5 * turn, (1.0, 2.0, 3.0)
        settings = fitted(self.points, 3)
        settings["offsets"] = np.random.default_rng(3).uniform(-1, 1, (27, 3)).tolist()
        there = lambda spots: np.array(spots) @ shift[:3, :3].T + shift[:3, 3]
        np.testing.assert_allclose(there(formed(self.points, settings)),
                                   formed(there(self.points), moved(settings, shift)), atol=1e-9)
        self.assertIsNone(settings_problem(moved(settings, shift)))


class FfdTests(unittest.TestCase):
    scene, _run = test_deforms.DeformTests.scene, test_deforms.DeformTests._run

    def setUp(self):
        self.engine = OperationEngine(Scene())
        self.box = self._run("create_shape", kind="box", name="b", settings={
            "width": 2.0, "depth": 2.0, "height": 2.0, "width_segments": 6, "depth_segments": 6,
            "height_segments": 6}).created_object_ids[0]

    def _item(self, item=None):
        return self.scene.objects[item or self.box].modifiers[-1]

    def test_add_move_reset_save(self):
        self._run("ffd_object", object_id=self.box, size=2)
        self.assertEqual(("FFD 2x2x2", 8), (self._item()["name"], len(self._item()["parameters"]["offsets"])))
        top = {number: (0.0, 0.0, 1.0) for number in (1, 3, 5, 7)}
        self._run("ffd_object", object_id=self.box, offsets=top)
        mesh = self.scene.objects[self.box].shown_mesh()
        self.assertTrue(closed(mesh))
        self.assertAlmostEqual(12.0, volume(mesh))
        again = Scene.from_dict(json.loads(json.dumps(self.scene.to_dict())))
        again.validate()
        self.assertEqual(mesh.vertices, again.objects[self.box].shown_mesh().vertices)
        self._run("ffd_object", object_id=self.box, size=4)
        self.assertEqual(("FFD 4x4x4", 64), (self._item()["name"], len(self._item()["parameters"]["offsets"])))
        self.assertAlmostEqual(8.0, volume(self.scene.objects[self.box].shown_mesh()))
        self.engine.undo()
        self._run("ffd_object", object_id=self.box, reset=True)
        self.assertEqual(self.scene.objects[self.box].mesh.vertices, self.scene.objects[self.box].shown_mesh().vertices)
        self.assertEqual(1, len(self.scene.objects[self.box].modifiers))

    def test_a_flat_model_gets_a_thin_cage(self):
        flat = self._run("create_shape", kind="plane", name="p", settings={"width": 2.0, "depth": 2.0}).created_object_ids[0]
        self._run("ffd_object", object_id=flat, size=3)
        self.assertAlmostEqual(0.05, self._item(flat)["parameters"]["half"][2])
        self._run("ffd_object", object_id=flat, offsets={13: [0.0, 0.0, 1.0]})
        self.assertEqual(4, len(self.scene.objects[flat].shown_mesh().vertices))

    def test_refused(self):
        line = self._run("create_shape", kind="rectangle", name="r", settings={"width": 2.0, "depth": 2.0}).created_object_ids[0]
        for wrong in ({"object_id": line}, {"object_id": self.box, "size": 5}, {"object_id": self.box, "offsets": {8: [0, 0, 0]}},
                      {"object_id": self.box, "offsets": {0: [0, 0, float("inf")]}}, {"object_id": self.box, "offsets": {0: "up"}},
                      {"object_id": self.box, "outside": 3}, {"object_id": self.box, "modifier_id": "no"}):
            with self.assertRaises(OperationError, msg=wrong):
                self._run("ffd_object", **wrong)
        self.assertEqual([], self.scene.objects[self.box].modifiers)

    def test_on_a_line_with_a_height(self):
        line = self._run("create_shape", kind="rectangle", name="r", settings={"width": 2.0, "depth": 2.0}).created_object_ids[0]
        self._run("extrude_spline", object_id=line, amount=1.0)
        self._run("ffd_object", object_id=line, size=2)
        self._run("ffd_object", object_id=line, offsets={number: [0.0, 0.0, 1.0] for number in (1, 3, 5, 7)})
        self.assertAlmostEqual(8.0, abs(volume(self.scene.objects[line].shown_mesh())))
        self._run("set_pivot", object_id=line, action="move", value=(5.0, 0.0, 0.0))
        self.assertAlmostEqual(8.0, abs(volume(self.scene.objects[line].shown_mesh())))


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class FfdWindowTests(unittest.TestCase):
    _tests = test_line_models.LineModelWindowTests
    setUpClass = classmethod(_tests.setUpClass.__func__)
    tearDown, _drag, _view, _hover, _paint = _tests.tearDown, _tests._drag, _tests._view, _tests._hover, _tests._paint
    _right_click = _tests._right_click

    def setUp(self):
        self._tests.setUp(self)
        self.window._run("delete_object", {"object_id": self.box.id})
        self.item = self.scene.add_box("b", (2, 2, 2), segments=(4, 4, 4)).id
        self.scene.set_active(self.item)
        self.window.refresh_scene()
        self.tools, self.row = self.window.drag_tools, self.window.tool_row
        self._view("front")
        self.canvas.state.distance, self.canvas.state.target = 6.0, (0.0, 0.0, 0.0)
        self.window.snap_toggle.setChecked(False)
        next(action for action in self.row.deform.menu().actions() if action.text() == "FFD 2x2x2").trigger()

    def _offsets(self):
        return np.array(self.scene.objects[self.item].modifiers[-1]["parameters"]["offsets"])

    def _seen(self, number):
        return self.tools.ffd._spots(self.canvas)[3][number]

    def test_drag_a_row_arrow_and_box(self):
        self.assertEqual("ffd", self.tools.tool)
        self.assertEqual("FFD 2x2x2", self.row.deform.text())
        self.assertFalse(self.row.ffd_reset.isHidden() or self.row.done.isHidden())
        self.assertTrue(self.row.deform_axis.isHidden())
        self._paint()
        steps, place = self.window.engine.generation, self._seen(1)
        self._hover(place)
        self.assertEqual("point", self.tools.ffd.over[0])
        self._drag(place, (0, -40))
        self.assertEqual(steps + 1, self.window.engine.generation)
        self.assertEqual({1, 3}, self.tools.ffd.chosen)  # the one behind it as well
        offsets = self._offsets()
        self.assertGreater(offsets[1][2], 0.1)
        np.testing.assert_allclose(offsets[1], offsets[3], atol=1e-12)
        self.assertFalse(offsets[[0, 2, 4, 5, 6, 7]].any())
        self._paint()
        axis, start, end, _way = next(arrow for arrow in self.tools.ffd._arrows(self.canvas) if arrow[0] == 0)
        self._drag(((start[0] + end[0]) / 2, (start[1] + end[1]) / 2), (30, 20))
        after = self._offsets()
        self.assertGreater(after[1][0], 0.05)
        self.assertAlmostEqual(offsets[1][2], after[1][2])  # only along the arrow
        self._drag((5, 5), (490, 390))
        self.assertEqual(set(range(8)), self.tools.ffd.chosen)
        self.assertEqual(steps + 2, self.window.engine.generation)
        self._drag((5, 5), (0, 0))
        self.assertEqual(set(), self.tools.ffd.chosen)
        self.row.ffd_reset.click()
        self.assertFalse(self._offsets().any())
        self.assertEqual([], self.errors)

    def test_ctrl_escape_and_perspective(self):
        self._view("perspective")
        ctrl = Qt.KeyboardModifier.ControlModifier
        first, second = 5, 7
        self._drag(self._seen(first), (0, 0))
        self.assertEqual({first}, self.tools.ffd.chosen)
        self._drag(self._seen(second), (0, 0), modifiers=ctrl)
        self.assertEqual({first, second}, self.tools.ffd.chosen)
        self._drag(self._seen(second), (0, 0), modifiers=ctrl)
        self.assertEqual({first}, self.tools.ffd.chosen)
        spot, before = QPointF(*self._seen(first)), self.window.engine.generation
        self.tools.press(self.canvas, spot)
        self.tools.move(QPointF(spot.x() + 30, spot.y() - 30))
        self.assertTrue(self._offsets()[first].any())
        self._paint()
        self.tools.cancel()
        self.assertFalse(self._offsets().any())
        self.assertEqual(before, self.window.engine.generation)
        self._right_click()
        self.assertIsNone(self.tools.tool)
        self.assertEqual([], self.errors)

    def test_modify_tab_and_other_tools(self):
        window, panel = self.window, self.window.ffd_panel
        self.assertTrue(window.modifier_form.isRowVisible(panel) and panel.handles.isChecked())
        self.assertTrue(window.modifier_apply.isHidden())
        panel.size.setCurrentIndex(panel.size.findData(4))
        panel._change(size=4)
        self.assertEqual(64, len(self._offsets()))
        panel.outside.click()
        self.assertTrue(self.scene.objects[self.item].modifiers[-1]["parameters"]["outside"])
        panel.handles.click()
        self.assertIsNone(self.tools.tool)
        self.tools.start_ffd(4)
        self.assertEqual(1, len(self.scene.objects[self.item].modifiers))  # the same one again
        self.tools.start_ffd(3)
        self.assertEqual(2, len(self.scene.objects[self.item].modifiers))
        window.remove_modifier()
        self.assertIn(self.tools.tool, (None, "ffd"))
        self.tools.set_tool("ffd")
        self.row._deform("bend")
        self.assertEqual("bend", self.tools.tool)
        self.assertTrue(self.row.ffd_reset.isHidden())
        window.modifier_type.setCurrentIndex(window.modifier_type.findData("ffd"))
        window.add_modifier()
        self.assertEqual("ffd", self.tools.tool)
        names = [action.text() for menu in window.object_context_menu(self.item).actions() if menu.menu()
                 for action in menu.menu().actions()]
        self.assertIn("FFD 3x3x3", names)
        self.assertLessEqual(self.row.minimumSizeHint().width(), self.row.fontMetrics().horizontalAdvance("n" * 130))
        self.assertEqual([], self.errors)
