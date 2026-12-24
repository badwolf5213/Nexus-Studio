# SPDX-License-Identifier: GPL-2.0-or-later
"""Placing pivots: the object must stay still, and everything must follow the new pivot."""

import importlib.util
import unittest

import numpy as np

from nexus_studio.operations import OperationEngine, OperationError
from nexus_studio.scene import Scene, SceneError
from nexus_studio.soft_selection import world_points
from nexus_studio.viewport_render import object_world_axes, object_world_matrix, object_world_origin
from tests.standalone import test_part_editing

HAS_QT = importlib.util.find_spec("PySide6") is not None


def _world(scene, object_id):
    return world_points(object_world_matrix(scene, object_id), scene.objects[object_id].mesh.vertices)


class PivotTests(unittest.TestCase):
    def setUp(self):
        self.scene = Scene()
        self.door = self.scene.add_box("Door", (1.0, 0.1, 2.0))
        self.door.position, self.door.rotation_degrees = (3.0, 1.0, 1.0), (10.0, 20.0, 30.0)
        self.door.scale = (2.0, 2.0, 2.0)
        self.engine = OperationEngine(self.scene)

    def _pivot(self, action, value=None, obj=None):
        parameters = {"object_id": (obj or self.door).id, "action": action}
        if value is not None:
            parameters["value"] = value
        return self.engine.execute("set_pivot", parameters)

    def _still(self, change, *objects):
        objects = objects or (self.door,)
        before = [_world(self.scene, obj.id) for obj in objects]
        change()
        for obj, points in zip(objects, before):
            np.testing.assert_allclose(_world(self.scene, obj.id), points, atol=1e-9)

    def test_moving_and_turning_the_pivot_leaves_the_object_still(self):
        for scale in ((2.0, 2.0, 2.0), (3.0, 1.0, 0.5), (-1.0, 1.0, 1.0), (-2.0, 1.0, 3.0)):
            with self.subTest(scale):
                self.setUp()
                self.door.scale = scale
                start = object_world_origin(self.scene, self.door.id)
                self._still(lambda: self._pivot("move", (1.0, -0.5, 0.25)))
                np.testing.assert_allclose(object_world_origin(self.scene, self.door.id),
                                           np.add(start, (1.0, -0.5, 0.25)), atol=1e-9)
                self._still(lambda: self._pivot("rotate", (0.0, 35.0, 0.0)))
                self.assertGreater(np.linalg.det(np.array(object_world_matrix(self.scene, self.door.id))[:3, :3])
                                   * np.prod(np.sign(scale)), 0)

    def test_door_swings_around_its_hinge(self):
        self.door.rotation_degrees, self.door.scale = (0.0, 0.0, 0.0), (1.0, 1.0, 1.0)
        self._pivot("move", (-0.5, 0.0, 0.0))
        self.engine.execute("rotate_object", {"object_id": self.door.id, "delta_degrees": (0.0, 0.0, 90.0)})
        points = _world(self.scene, self.door.id)
        np.testing.assert_allclose((points.min(axis=0) + points.max(axis=0)) / 2, (2.5, 1.5, 1.0), atol=1e-9)

    def test_center_align_and_reset(self):
        start = object_world_origin(self.scene, self.door.id)
        axes = object_world_axes(self.scene, self.door.id)
        self._pivot("move", (1.0, 2.0, 3.0))
        self._pivot("rotate", (40.0, 0.0, 0.0))
        self._still(lambda: self._pivot("world"))
        np.testing.assert_allclose(object_world_axes(self.scene, self.door.id), np.eye(3), atol=1e-9)
        self._still(lambda: self._pivot("object"))
        np.testing.assert_allclose(object_world_axes(self.scene, self.door.id), axes, atol=1e-9)
        self._still(lambda: self._pivot("center"))
        np.testing.assert_allclose(object_world_origin(self.scene, self.door.id), start, atol=1e-9)
        self._pivot("move", (1.0, 2.0, 3.0))
        self._pivot("rotate", (0.0, 15.0, 0.0))
        self._still(lambda: self._pivot("reset"))
        np.testing.assert_allclose(self.door.position, (3.0, 1.0, 1.0), atol=1e-9)
        np.testing.assert_allclose(self.door.rotation_degrees, (10.0, 20.0, 30.0), atol=1e-9)
        self.assertIsNone(self.scene.objects[self.door.id].pivot)
        self.assertFalse(self._pivot("reset").details["moved"])

    def test_reset_brings_back_an_uneven_scale(self):
        self.door.scale = (3.0, 1.0, 0.5)
        self._pivot("rotate", (0.0, 0.0, 30.0))
        self.assertEqual((1.0, 1.0, 1.0), self.door.scale)
        self._still(lambda: self._pivot("reset"))
        np.testing.assert_allclose(self.door.scale, (3.0, 1.0, 0.5), atol=1e-9)
        self.assertIsNone(self.door.pivot)

    def test_linked_objects_stay_still(self):
        handle = self.scene.add_box("Handle", (0.1, 0.1, 0.1))
        handle.position, handle.rotation_degrees = (0.4, 0.1, 0.0), (0.0, 25.0, 0.0)
        self.scene.set_parent(handle.id, self.door.id)
        knob = self.scene.add_box("Knob", (0.1, 0.1, 0.1))
        self.scene.set_parent(knob.id, handle.id)
        for action, value in (("move", (1.0, 0.0, 0.5)), ("rotate", (0.0, 0.0, 45.0)), ("world", None)):
            self._still(lambda: self._pivot(action, value), self.door, handle, knob)
        self._still(lambda: self._pivot("move", (0.3, 0.2, 0.1), handle), self.door, handle, knob)
        self._still(lambda: self._pivot("world", None, handle), self.door, handle, knob)
        np.testing.assert_allclose(object_world_axes(self.scene, handle.id), np.eye(3), atol=1e-9)

    def test_a_linked_object_that_would_bend_stops_the_change(self):
        self.door.scale = (3.0, 1.0, 1.0)
        handle = self.scene.add_box("Handle", (0.1, 0.1, 0.1))
        handle.rotation_degrees = (0.0, 0.0, 30.0)
        handle.parent_id = self.door.id
        before = self.scene.to_dict()
        with self.assertRaisesRegex(OperationError, "Unlink it first"):
            self._pivot("rotate", (0.0, 0.0, 20.0))
        self.assertEqual(before, self.scene.to_dict())
        door = self.scene.objects[self.door.id]
        with self.assertRaises(SceneError):  # and without the engine's own safety net
            from nexus_studio.pivots import set_pivot
            set_pivot(self.scene, door.id, "rotate", (0.0, 0.0, 20.0))
        self.assertEqual(before, self.scene.to_dict())

    def test_shape_size_still_works_and_keeps_base_and_pivot(self):
        self.door.rotation_degrees = (0.0, 0.0, 0.0)
        self._pivot("move", (-1.0, 0.0, 0.0))
        self._pivot("rotate", (90.0, 0.0, 0.0))
        hinge = object_world_origin(self.scene, self.door.id)
        base = _world(self.scene, self.door.id)[:, 2].min()
        self.assertEqual(1.0, self.scene.shape_settings(self.door.id)[1]["width"])
        self.engine.execute("set_shape", {"object_id": self.door.id, "settings": {"height": 3.0}})
        points = _world(self.scene, self.door.id)
        self.assertAlmostEqual(base, points[:, 2].min())
        self.assertAlmostEqual(base + 6.0, points[:, 2].max())
        np.testing.assert_allclose(object_world_origin(self.scene, self.door.id), hinge)
        self.engine.execute("set_shape", {"object_id": self.door.id, "settings": {"width_segments": 3}})
        np.testing.assert_allclose(_world(self.scene, self.door.id).max(axis=0), points.max(axis=0), atol=1e-9)

    def test_undo_save_copy_and_bad_input(self):
        before = self.scene.to_dict()
        self._pivot("move", (1.0, 0.0, 0.0))
        moved = self.scene.to_dict()
        self.assertEqual(moved, Scene.from_dict(moved).to_dict())
        copy = self.scene.objects[self.engine.execute(
            "copy_objects", {"object_ids": [self.door.id], "count": 1}).created_object_ids[0]]
        self.assertEqual(self.scene.objects[self.door.id].pivot, copy.pivot)
        self.assertTrue(self.engine.undo() and self.engine.undo())
        self.assertEqual(before["objects"], self.scene.to_dict()["objects"])
        for value in (None, (1, 2), (1, 2, "x"), (True, 0, 0)):
            with self.assertRaises(OperationError):
                self._pivot("move", value)
        with self.assertRaises(OperationError):
            self._pivot("spin")

    def test_objects_whose_pivot_must_stay(self):
        self.door.modifiers = [{"id": "m", "type": "mirror", "enabled": False,
                                "parameters": {"axis": "X", "merge_distance": 0.0}}]
        with self.assertRaisesRegex(ValueError, "Mirror modifier"):
            from nexus_studio.pivots import set_pivot
            set_pivot(self.scene, self.door.id, "center")
        cloth = self.scene.add_plane("Cloth", 1.0, 1.0)
        self.scene.make_cloth(cloth.id)
        with self.assertRaisesRegex(ValueError, "is cloth"):
            set_pivot(self.scene, cloth.id, "center")

    def test_local_turning_follows_a_tilted_ring(self):
        self.door.rotation_degrees = (90.0, 0.0, 0.0)
        axes = np.array(object_world_axes(self.scene, self.door.id))
        self.engine.execute("rotate_object", {"object_id": self.door.id, "delta_degrees": (0, 0, 50.0), "local": True})
        after = np.array(object_world_axes(self.scene, self.door.id))
        np.testing.assert_allclose(after[2], axes[2], atol=1e-9)
        angle = np.radians(50)
        np.testing.assert_allclose(after[0], np.cos(angle) * axes[0] + np.sin(angle) * axes[1], atol=1e-9)
        self.door = self.scene.add_box("Straight", (1, 1, 1))
        self.scene.rotate_object(self.door.id, (0.0, 0.0, 400.0), local=True)
        self.assertEqual((0.0, 0.0, 400.0), self.door.rotation_degrees)


@unittest.skipUnless(HAS_QT, "PySide6 is an optional desktop dependency")
class PivotWindowTests(unittest.TestCase):
    _window_tests = test_part_editing.PartEditingWindowTests
    setUpClass = classmethod(_window_tests.setUpClass.__func__)
    setUp, tearDown = _window_tests.setUp, _window_tests.tearDown
    _drag = _window_tests._drag

    def _on(self, tool="move"):
        window = self.window
        window.command_tabs.setCurrentIndex(
            next(i for i in range(window.command_tabs.count()) if window.command_tabs.tabText(i) == "Hierarchy"))
        window._set_transform_tool(tool)
        window.pivot_tools.button.click()
        self.assertTrue(window.pivot_tools.on)

    def _origin(self):
        return np.array(object_world_origin(self.window.scene, self.box.id))

    def test_dragging_an_arrow_moves_the_pivot_only(self):
        self._on()
        points, start = _world(self.scene, self.box.id), self._origin()
        center, axes = self.window._transform_gizmo(self.canvas)
        self._drag(axes[2][0], (0, -40), release=False)
        now, _axes = self.window._transform_gizmo(self.canvas)
        self.assertAlmostEqual(center[1] - 40, now[1], places=4)  # the handles follow at once
        self.assertEqual(start.tolist(), self._origin().tolist())  # the scene waits for the release
        self.window._cancel_transform_drag(self.canvas)
        self.assertEqual(center, self.window._transform_gizmo(self.canvas)[0])
        self._drag(axes[2][0], (0, -40))
        np.testing.assert_allclose(self._origin() - start, (0, 0, 40 * self.canvas.state.distance / 400), atol=1e-9)
        np.testing.assert_allclose(_world(self.scene, self.box.id), points, atol=1e-9)
        self.assertTrue(self.window.engine.undo())
        np.testing.assert_allclose(self._origin(), start)
        self.assertEqual([], self.errors)

    def test_dragging_a_ring_turns_the_pivot_only_and_matches_the_preview(self):
        self._on("rotate")
        points = _world(self.scene, self.box.id)
        ring = self.window._rotation_gizmo_rings(self.canvas)[1]
        self._drag(ring[8], (25, 25), release=False)
        shown = self.window._gizmo_axes(self.canvas, self.box.id)
        self.window._cancel_transform_drag(self.canvas)
        self._drag(ring[8], (25, 25))
        axes = object_world_axes(self.window.scene, self.box.id)
        np.testing.assert_allclose(axes, shown, atol=1e-9)
        self.assertGreater(abs(axes[0][2]), 0.05)
        np.testing.assert_allclose(_world(self.window.scene, self.box.id), points, atol=1e-9)

    def test_pivot_sticks_to_a_corner_of_its_own_object(self):
        self._on()
        self.window.snap_toggle.setChecked(True)
        corner = max(_world(self.scene, self.box.id).tolist(), key=lambda p: (p[0], p[2], -p[1]))
        from nexus_studio.viewport_render import project_world_point
        spot = project_world_point(self.canvas.state, 500, 400, corner)[0]
        center, _axes = self.window._transform_gizmo(self.canvas)
        self._drag(center, (spot[0] - center[0] + 3, spot[1] - center[1] - 2))
        np.testing.assert_allclose(self._origin(), corner, atol=1e-9)

    def test_buttons_and_leaving_the_mode(self):
        self._on()
        tools, window = self.window.pivot_tools, self.window
        self.assertFalse(window.tool_row.done.isHidden())
        tools.apply("move", (1.0, 0.0, 0.0))
        self.assertIsNotNone(window.scene.objects[self.box.id].pivot)
        tools.buttons["reset"].click()
        self.assertIsNone(window.scene.objects[self.box.id].pivot)
        window._set_transform_tool("rotate")
        self.assertTrue(tools.on)
        for leave in (window.tool_row.done.click, lambda: window._set_transform_tool("scale"),
                      lambda: window.command_tabs.setCurrentIndex(0), lambda: window.set_edit_level("vertex"),
                      lambda: window.shape_drawing.start("box"), window.tool_row.copy.click,
                      window.tool_row.size.click, tools.button.click):
            window._leave_view_tools()
            window.set_edit_level("object")
            self._on()
            leave()
            self.assertFalse(tools.on)
            self.assertFalse(tools.button.isChecked())
        self.assertEqual([], self.errors)

    def test_size_squares_follow_a_moved_pivot(self):
        window = self.window
        window.shape_sizer.toggle()
        before = [item[2] for item in window.shape_sizer.handles(self.canvas)]
        self.assertTrue(before)
        window.pivot_tools.apply("move", (0.7, 0.0, 0.4))
        np.testing.assert_allclose([item[2] for item in window.shape_sizer.handles(self.canvas)], before, atol=1e-9)
        spot = next(item[1] for item in window.shape_sizer.handles(self.canvas) if item[0].key == "height")
        hinge = self._origin()
        self._drag(spot, (0, -30))
        self.assertGreater(window.scene.shape_settings(self.box.id)[1]["height"], 2.0)
        np.testing.assert_allclose(self._origin(), hinge)

    def test_normal_rotation_turns_around_the_new_pivot(self):
        window = self.window
        window.pivot_tools.apply("move", (-2.0, 0.0, 0.0))
        window._set_transform_tool("rotate")
        hinge, points = self._origin(), _world(window.scene, self.box.id)
        ring = window._rotation_gizmo_rings(self.canvas)[1]
        self._drag(ring[8], (25, 25))
        np.testing.assert_allclose(self._origin(), hinge)
        after = _world(window.scene, self.box.id)
        self.assertGreater(np.abs(after - points).max(), 0.05)
        np.testing.assert_allclose(np.linalg.norm(after - hinge, axis=1), np.linalg.norm(points - hinge, axis=1))


if __name__ == "__main__":
    unittest.main()
