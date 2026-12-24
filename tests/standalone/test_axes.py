# SPDX-License-Identifier: GPL-2.0-or-later
"""World, Local, View and Parent handles for objects, parts and pivots."""

import importlib.util
import unittest
from unittest.mock import patch

import numpy as np

from nexus_studio.operations import OperationEngine, OperationError
from nexus_studio.scene import Scene
from nexus_studio.soft_selection import world_points
from nexus_studio.viewport_render import object_world_axes, object_world_matrix, object_world_origin
from tests.standalone import test_part_editing

HAS_QT = importlib.util.find_spec("PySide6") is not None


def _turn(axis, degrees):
    axis, angle = np.array(axis, dtype=float), np.radians(degrees)
    x, y, z = axis / np.linalg.norm(axis)
    cross = np.array(((0, -z, y), (z, 0, -x), (-y, x, 0)))
    return np.eye(3) + np.sin(angle) * cross + (1 - np.cos(angle)) * cross @ cross


def _world(scene, object_id):
    return world_points(object_world_matrix(scene, object_id), scene.objects[object_id].mesh.vertices)


class WorldTurnTests(unittest.TestCase):
    def test_turning_in_the_world_with_parents_and_mirrored_scale(self):
        for scale in ((1.0, 1.0, 1.0), (-1.0, 2.0, 3.0)):
            for parent_scale in ((2.0, 2.0, 2.0), (-1.0, 1.0, 1.0)):
                with self.subTest(scale=scale, parent=parent_scale):
                    scene = Scene()
                    parent, box = scene.add_box("Parent", (1, 1, 1)), scene.add_box("Box", (1, 2, 3))
                    parent.rotation_degrees, parent.scale = (20.0, 30.0, 40.0), parent_scale
                    box.rotation_degrees, box.scale, box.position = (50.0, -10.0, 5.0), scale, (1.0, 2.0, 3.0)
                    box.parent_id = parent.id
                    points, middle = _world(scene, box.id), np.array(object_world_origin(scene, box.id))
                    axis = np.array((1.0, 2.0, -0.5)) / np.linalg.norm((1.0, 2.0, -0.5))
                    OperationEngine(scene).execute("rotate_object_world", {
                        "object_id": box.id, "turn": tuple((axis * 35.0).tolist())})
                    expected = (points - middle) @ _turn(axis, 35).T + middle
                    np.testing.assert_allclose(_world(scene, box.id), expected, atol=1e-6)

    def test_simple_turns_keep_readable_numbers(self):
        scene = Scene()
        box = scene.add_box("Box", (1, 1, 1))
        engine = OperationEngine(scene)
        for _ in range(3):
            engine.execute("rotate_object_world", {"object_id": box.id, "turn": (0.0, 0.0, 150.0)})
        self.assertEqual((0.0, 0.0, 450.0), scene.objects[box.id].rotation_degrees)
        for turn in ((1, 2), (1, 2, "x"), None, (True, 0, 0)):
            with self.assertRaises(OperationError):
                engine.execute("rotate_object_world", {"object_id": box.id, "turn": turn})

    def test_copies_turn_in_even_world_steps(self):
        scene = Scene()
        box = scene.add_box("Box", (1, 2, 3))
        box.rotation_degrees = (30.0, 40.0, 0.0)
        points = _world(scene, box.id)
        made = scene.copy_objects([box.id], 3, "rotate_world", (0.0, 25.0, 0.0))
        for step, object_id in enumerate(made, start=1):
            np.testing.assert_allclose(_world(scene, object_id), points @ _turn((0, 1, 0), 25 * step).T, atol=1e-6)


@unittest.skipUnless(HAS_QT, "PySide6 is an optional desktop dependency")
class AxisWindowTests(unittest.TestCase):
    _window_tests = test_part_editing.PartEditingWindowTests
    setUpClass = classmethod(_window_tests.setUpClass.__func__)
    tearDown = _window_tests.tearDown
    _drag, _select_top = _window_tests._drag, _window_tests._select_top

    def setUp(self):
        self._window_tests.setUp(self)
        self.box.rotation_degrees = (20.0, 30.0, 40.0)
        self.window.refresh_scene()

    def _choose(self, tool, space):
        self.window._set_transform_tool(tool)
        combo = self.window.axis_tools.combo
        combo.setCurrentIndex(combo.findData(space))

    def _axes(self, canvas=None):
        return np.array(self.window._gizmo_axes(canvas or self.canvas, self.box.id))

    def test_the_four_choices_point_the_right_way(self):
        parent = self.scene.add_box("Parent", (1, 1, 1))
        parent.rotation_degrees = (0.0, 0.0, 30.0)
        self.scene.set_active(self.box.id)
        self.window.refresh_scene()
        self._choose("move", "local")
        np.testing.assert_allclose(self._axes(), object_world_axes(self.scene, self.box.id))
        self._choose("move", "world")
        np.testing.assert_allclose(self._axes(), np.eye(3))
        self._choose("move", "parent")
        np.testing.assert_allclose(self._axes(), np.eye(3))
        self.box.parent_id = parent.id
        np.testing.assert_allclose(self._axes(), object_world_axes(self.scene, parent.id))
        self._choose("move", "view")
        np.testing.assert_allclose(self._axes(), ((1, 0, 0), (0, 0, 1), (0, -1, 0)))
        for canvas in self.window._canvases.values():
            self.assertAlmostEqual(1.0, np.linalg.det(self._axes(canvas)))
            if canvas.state.view_type == "perspective":
                np.testing.assert_allclose(self._axes(canvas), np.eye(3))

    def test_moving_along_a_world_and_a_view_axis(self):
        for space, arrow in (("world", 2), ("view", 1)):
            with self.subTest(space):
                self._choose("move", space)
                start = np.array(object_world_origin(self.window.scene, self.box.id))
                _center, axes = self.window._transform_gizmo(self.canvas)
                self._drag(axes[arrow][0], (15, -40))
                change = np.array(object_world_origin(self.window.scene, self.box.id)) - start
                np.testing.assert_allclose(change, (0, 0, 40 * self.canvas.state.distance / 400), atol=1e-9)

    def test_each_ring_turns_the_object_the_way_it_is_dragged(self):
        """The spot under the pointer must follow it, whatever the axes and the scale."""
        parent = self.scene.add_box("Parent", (1, 1, 1))
        parent.rotation_degrees, parent.scale = (0.0, 10.0, 30.0), (-1.0, 1.0, 1.0)
        self.scene.set_active(self.box.id)
        self.canvas = next(c for c in self.window._canvases.values() if c.state.view_type == "perspective")
        self.canvas.resize(500, 400)
        self.window.engine._undo.clear()
        for space in ("world", "local", "view", "parent"):
            for scale in ((1.0, 1.0, 1.0), (-1.0, 1.0, 1.0)):
                for index in range(3):
                    with self.subTest(space=space, scale=scale, ring=index):
                        box = self.window.scene.objects[self.box.id]
                        box.parent_id, box.position = parent.id, (0.2, 0.0, 0.0)
                        box.rotation_degrees, box.scale = (20.0, 30.0, 40.0), scale
                        self.window.refresh_scene()
                        self._choose("rotate", space)
                        axes = self._axes()
                        middle = np.array(object_world_origin(self.window.scene, box.id))
                        points = _world(self.window.scene, box.id)
                        depths = self.window._rotation_ring_depths(self.canvas)[index]
                        front = min(range(64), key=depths.__getitem__)
                        ring = self.window._rotation_gizmo_rings(self.canvas)[index]
                        along = np.subtract(ring[front + 1], ring[front])
                        self._drag(ring[front], tuple(along / np.linalg.norm(along) * 12))
                        # Along the ring means from its second direction to its third.
                        ways = axes[(index + 1) % 3], axes[(index + 2) % 3]
                        after = _world(self.window.scene, box.id)
                        turns = [np.abs((points - middle) @ _turn(np.cross(*ways), a).T + middle - after).max()
                                 for a in np.arange(0.25, 60, 0.25)]
                        self.assertLess(min(turns), 0.01)
        self.assertEqual([], self.errors)

    def test_parts_scale_and_turn_along_the_chosen_axes(self):
        above = self._select_top()
        self._choose("scale", "world")
        self.assertTrue(self.window.axis_tools.combo.isEnabled())
        before = _world(self.window.scene, self.box.id)
        _center, axes = self.window._transform_gizmo(self.canvas)
        self._drag(axes[2][0], (0, -30))
        change = _world(self.window.scene, self.box.id) - before
        self.assertGreater(np.abs(change[above, 2]).max(), 0.01)
        np.testing.assert_allclose(change[:, :2], 0, atol=1e-9)
        self._choose("rotate", "world")
        before = _world(self.window.scene, self.box.id)
        ring = self.window._rotation_gizmo_rings(self.canvas)[1]
        self._drag(ring[8], (20, 20))
        change = _world(self.window.scene, self.box.id) - before
        self.assertGreater(np.abs(change[above]).max(), 0.01)
        np.testing.assert_allclose(change[:, 1], 0, atol=1e-9)

    def test_whole_objects_always_scale_along_their_own_axes(self):
        self.window.axis_tools.chosen["scale"] = "world"
        self.window._set_transform_tool("scale")
        combo = self.window.axis_tools.combo
        self.assertEqual(("local", False), (combo.currentData(), combo.isEnabled()))
        np.testing.assert_allclose(self._axes(), object_world_axes(self.scene, self.box.id))
        self._select_top()
        self.assertEqual(("world", True), (combo.currentData(), combo.isEnabled()))

    def test_every_tool_remembers_its_choice_also_in_the_next_session(self):
        self._choose("move", "world")
        self._choose("rotate", "parent")
        self.window._set_transform_tool("move")
        self.assertEqual("world", self.window.axis_tools.combo.currentData())
        self.window.axis_tools.save(self.window.settings)
        self.window.axis_tools.chosen = {"move": "local", "rotate": "local", "scale": "local"}
        self.window.settings.setValue("standalone/axes_scale", "nonsense")
        self.window.axis_tools.load(self.window.settings)
        self.assertEqual({"move": "world", "rotate": "parent", "scale": "local"}, self.window.axis_tools.chosen)

    def test_pivot_turns_in_the_world_and_a_copy_follows_the_ring(self):
        self._choose("rotate", "world")
        self.window.pivot_tools.set_on(True)
        points = _world(self.window.scene, self.box.id)
        axes = np.array(object_world_axes(self.window.scene, self.box.id))
        ring = self.window._rotation_gizmo_rings(self.canvas)[1]
        self._drag(ring[8], (20, 20), release=False)
        np.testing.assert_allclose(self._axes(), np.eye(3))
        self.window._cancel_transform_drag(self.canvas)
        self._drag(ring[8], (20, 20))
        after = np.array(object_world_axes(self.window.scene, self.box.id))
        np.testing.assert_allclose(after[:, 1], axes[:, 1], atol=1e-6)  # turned around world Y
        self.assertGreater(np.abs(after - axes).max(), 0.05)
        np.testing.assert_allclose(_world(self.window.scene, self.box.id), points, atol=1e-9)
        self.window.pivot_tools.set_on(False)
        self.window._copy_next = True
        with patch.object(self.window, "_ask_copies", return_value=(2, "")):
            self._drag(ring[8], (20, 20))
            self.app.processEvents()
        self.assertEqual(3, len(self.window.scene.objects))
        for obj in self.window.scene.objects.values():
            np.testing.assert_allclose(_world(self.window.scene, obj.id)[:, 1], points[:, 1], atol=1e-6)
        self.assertEqual([], self.errors)


if __name__ == "__main__":
    unittest.main()
