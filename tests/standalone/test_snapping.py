# SPDX-License-Identifier: GPL-2.0-or-later
"""Snapping to points, middles, edges, faces and pivots, and even steps for turning and scaling."""

import importlib.util
import time
import unittest

import numpy as np

from nexus_studio.scene import Scene
from nexus_studio.snapping import SnapGeometry
from nexus_studio.viewport import ViewportLayout
from nexus_studio.viewport_render import project_world_point
from tests.standalone import test_part_editing

SIZE = (500, 400)
ALL = {"vertex", "midpoint", "edge", "face", "center", "pivot"}


class SnapGeometryTests(unittest.TestCase):
    def setUp(self):
        self.scene = Scene()
        self.box = self.scene.add_box("Box", (2, 2, 2))
        self.views = {view.view_type: view for view in ViewportLayout().viewports}

    def _find(self, view, world, kinds, offset=(0, 0), geometry=None, **options):
        state = self.views[view]
        (x, y), _depth = project_world_point(state, *SIZE, world)
        geometry = geometry or SnapGeometry(self.scene)
        return geometry.find(state, *SIZE, x + offset[0], y + offset[1], kinds, **options)

    def test_every_kind_is_found_exactly_in_both_kinds_of_view(self):
        self.box.position, self.box.rotation_degrees = (0.5, 0.25, 0.0), (0.0, 0.0, 20.0)
        turn = np.radians(20)
        spin = np.array([(np.cos(turn), -np.sin(turn), 0), (np.sin(turn), np.cos(turn), 0), (0, 0, 1)])

        def world(*local):
            return tuple(spin @ local + self.box.position)

        for view in ("perspective", "front"):
            for kind, spot in (("vertex", world(1, -1, 1)), ("midpoint", world(0, -1, 1)),
                               ("center", world(0, -1, 0))):
                with self.subTest(view=view, kind=kind):
                    found = self._find(view, spot, {kind}, (3, -2))
                    self.assertEqual(kind, found.kind)
                    np.testing.assert_allclose(found.point, spot, atol=1e-9)
            for kind, spot in (("edge", world(0.4, -1, 1)), ("face", world(0.3, -1, 0.3))):
                with self.subTest(view=view, kind=kind):
                    found = self._find(view, spot, {kind})
                    self.assertEqual(kind, found.kind)
                    np.testing.assert_allclose(found.point, spot, atol=1e-6)

    def test_points_win_over_edges_and_edges_over_faces(self):
        for local, kind in (((1, -1, 1), "vertex"), ((0, -1, 1), "midpoint"), ((0.5, -1, 1), "edge"),
                            ((0.4, -1, 0.4), "face"), ((0, -1, 0), "center")):
            self.assertEqual(kind, self._find("perspective", local, ALL, reach=4).kind)
        self.assertIsNone(self._find("front", (1, -1, 1), ALL, (40, -40)))
        self.assertIsNone(self._find("front", (1, -1, 1), {"grid"}))

    def test_covered_spots_are_left_alone_unless_the_view_is_see_through(self):
        hidden = (1, 1, -1)
        self.views["top"].shading = "solid"
        front = self._find("top", hidden, {"vertex"})
        self.assertEqual((1.0, 1.0, 1.0), front.point)  # the corner above it is the one in sight
        wall = self.scene.add_box("Wall", (6, 0.1, 6))
        wall.position = (0, -3, 0)
        geometry = SnapGeometry(self.scene)
        self.assertIsNone(self._find("front", (1, -1, 1), {"vertex"}, geometry=geometry))
        self.assertIsNotNone(self._find("front", (1, -1, 1), {"vertex"}, geometry=geometry, see_through=True))
        wall.hidden = True
        self.assertIsNotNone(self._find("front", (1, -1, 1), {"vertex"}))

    def test_pivot_and_excluded_objects(self):
        self.box.position = (0.3, 0, 0)
        self.assertIsNone(self._find("front", self.box.position, {"pivot"}))  # inside the box, out of sight
        self.assertEqual("pivot", self._find("front", self.box.position, {"pivot"}, see_through=True).kind)
        self.assertIsNone(self._find("front", (1.3, -1, 1), ALL, geometry=SnapGeometry(self.scene, usable={})))

    def test_part_of_a_mesh_can_be_left_out(self):
        free = np.array([vertex[2] < 0 for vertex in self.box.mesh.vertices])
        geometry = SnapGeometry(self.scene, usable={self.box.id: free})
        self.assertEqual("vertex", self._find("front", (1, -1, -1), ALL, geometry=geometry).kind)
        self.assertIsNone(self._find("front", (1, -1, 1), ALL, geometry=geometry))
        self.assertIsNone(self._find("front", (0.5, -1, 0.5), ALL, geometry=geometry))

    def test_a_dense_model_stays_quick(self):
        self.scene.add_shape("sphere", "Dense", {"radius": 2.0, "segments": 256, "rings": 160})
        geometry = SnapGeometry(self.scene)
        self.assertGreater(len(geometry.triangles), 70_000)
        state = self.views["perspective"]
        geometry.find(state, *SIZE, 240, 200, ALL)
        start = time.perf_counter()
        for step in range(10):
            geometry.find(state, *SIZE, 240 + step, 200, ALL)
        self.assertLess((time.perf_counter() - start) / 10, 0.15)


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "PySide6 is an optional desktop dependency")
class SnapWindowTests(unittest.TestCase):
    _window_tests = test_part_editing.PartEditingWindowTests
    setUpClass = classmethod(_window_tests.setUpClass.__func__)
    tearDown = _window_tests.tearDown
    _drag, _select_top = _window_tests._drag, _window_tests._select_top

    def setUp(self):
        self._window_tests.setUp(self)
        self.scene.set_shape(self.box.id, {"width": 1.0, "depth": 1.0, "height": 1.0})
        self.top = 0.5
        self.box.position, self.box.scale = (-1.1, 0.0, 0.0), (1.0, 1.0, 1.0)
        self.other = self.scene.add_box("Other", (1, 1, 1))
        self.other.position = (1.23, 0.4, 0.37)
        self.scene.set_active(self.box.id)
        self.window.refresh_scene()
        self.window.activate_viewport(self.canvas.state.viewport_id)
        self.window._set_transform_tool("move")
        self.window.snap_toggle.setChecked(True)
        self._only("vertex")

    def _only(self, *kinds):
        for kind, box in self.window.snap_kinds.items():
            box.setChecked(kind in kinds)

    def _screen(self, world):
        return project_world_point(self.canvas.state, self.canvas.width(), self.canvas.height(), world)[0]

    def _go(self, start, end, **options):
        self._drag(start, (end[0] - start[0], end[1] - start[1]), **options)

    def _position(self, obj=None):
        return self.scene.objects[(obj or self.box).id].position

    def test_dragging_a_corner_onto_a_corner_joins_them(self):
        corner = (-0.6, -0.5, 0.5)
        target = (0.73, -0.1, 0.87)
        start, end = self._screen(corner), self._screen(target)
        self._go(start, (end[0] + 5, end[1] - 4))
        np.testing.assert_allclose(self._position(), np.array((-1.1, 0, 0)) + np.array(target) - corner, atol=1e-9)
        self.assertEqual([], self.errors)
        self.app.processEvents()
        self.assertIsNone(self.window.snapping.shown)
        self.assertTrue(self.window.engine.undo())
        np.testing.assert_allclose(self._position(), (-1.1, 0, 0))

    def test_an_arrow_only_lines_up_its_own_direction(self):
        arrow = self.window._transform_gizmo(self.canvas)[1][2][0]
        self._go(arrow, self._screen((0.73, -0.1, 0.87)))
        np.testing.assert_allclose(self._position(), (-1.1, 0, 0.87), atol=1e-9)

    def test_the_middle_brings_the_pivot_and_the_marker_shows(self):
        center = self.window._transform_gizmo(self.canvas)[0]
        self._go(center, self._screen((0.73, -0.1, 0.87)), release=False)
        self.assertEqual("vertex", self.window.snapping.shown.kind)
        np.testing.assert_allclose(self._position(), (0.73, -0.1, 0.87), atol=1e-9)
        self.canvas.grab()  # the marker draws
        self.window._cancel_transform_drag(self.canvas)
        self.assertIsNone(self.window.snapping.shown)
        np.testing.assert_allclose(self._position(), (-1.1, 0, 0))

    def test_children_and_the_object_itself_are_not_targets(self):
        self.window.engine.execute("set_parent", {"object_id": self.other.id, "parent_id": self.box.id})
        self.window.refresh_scene()
        center = self.window._transform_gizmo(self.canvas)[0]
        end = self._screen((0.73, -0.1, 0.87))
        self._go(center, end)
        moved = self._screen(self._position())
        np.testing.assert_allclose(moved, end, atol=1e-6)  # moved freely

    def test_a_point_snaps_to_its_own_mesh_and_to_others(self):
        above = self._select_top()
        chosen = next(i for i in above if self.box.mesh.vertices[i][:2] == (0.5, -0.5))
        self.scene.set_component_selection(self.box.id, "vertex", [chosen])
        self.window.refresh_scene()
        center = self.window._transform_gizmo(self.canvas)[0]
        self._go(center, self._screen((0.73, -0.1, 0.87)))
        moved = np.array(self.scene.objects[self.box.id].mesh.vertices[chosen]) + (-1.1, 0, 0)
        np.testing.assert_allclose(moved, (0.73, -0.1, 0.87), atol=1e-9)
        center = self.window._transform_gizmo(self.canvas)[0]
        self._go(center, self._screen((-1.6, -0.5, 0.5)))
        moved = self.scene.objects[self.box.id].mesh.vertices[chosen]
        np.testing.assert_allclose(moved, (-0.5, -0.5, 0.5), atol=1e-9)

    def test_a_copy_can_stick_to_its_original(self):
        from unittest.mock import patch
        self.window.toggle_copy_next()
        start, end = self._screen((-1.6, -0.5, 0.5)), self._screen((-0.6, -0.5, 0.5))
        with patch.object(self.window, "_ask_copies", return_value=(1, "Copy")):
            self._go(start, end)
            self.app.processEvents()
        places = sorted(obj.position for obj in self.scene.objects.values() if obj.id != self.other.id)
        np.testing.assert_allclose(places, [(-1.1, 0, 0), (-0.1, 0, 0)], atol=1e-9)

    def test_grid_is_used_when_nothing_else_is_near(self):
        self._only("grid", "vertex")
        self.window.snap_spacing.setValue(0.25)
        arrow = self.window._transform_gizmo(self.canvas)[1][2][0]
        self._drag(arrow, (0, -33))
        height = self._position()[2]
        self.assertGreater(height, 0)
        self.assertAlmostEqual(height, round(height / 0.25) * 0.25)
        self.window.engine.undo()
        self.window.refresh_scene()
        self._only("vertex")
        self._drag(arrow, (0, -33))
        self.assertAlmostEqual(33 * self.canvas.state.distance / 400, self._position()[2])

    def test_turning_and_scaling_in_even_steps(self):
        self.window.angle_snap.setChecked(True)
        self.window.angle_step.setValue(15)
        self.window._set_transform_tool("rotate")
        ring = self.window._rotation_gizmo_rings(self.canvas)[1]
        self._go(ring[8], ring[17])
        turned = self.scene.objects[self.box.id].rotation_degrees[1]
        self.assertAlmostEqual(45.0, abs(turned))
        self.window.percent_snap.setChecked(True)
        self.window.percent_step.setValue(25)
        self.window._set_transform_tool("scale")
        center = self.window._transform_gizmo(self.canvas)[0]
        self._drag(center, (45, 0))
        np.testing.assert_allclose(self.scene.objects[self.box.id].scale, (1.25,) * 3)

    def test_the_button_means_the_tool_in_use(self):
        gizmos = self.canvas._edit_gizmos
        self.canvas.resize(900, 700)

        def click(name, move=(0, 0)):
            middle = gizmos.bar_items()[name][0].center()
            self._drag((middle.x(), middle.y()), move)

        self.assertIn("snap_vertex", gizmos.bar_items())
        click("snap_vertex")
        self.assertFalse(self.window.snap_kinds["vertex"].isChecked())
        click("snap")
        self.assertFalse(self.window.snap_toggle.isChecked())
        self.assertNotIn("snap_vertex", gizmos.bar_items())
        self.window._set_transform_tool("rotate")
        click("snap")
        self.assertTrue(self.window.angle_snap.isChecked())
        self.assertFalse(self.window.snap_toggle.isChecked())
        click("snap_angle", (40, 0))
        self.assertEqual(15.0, self.window.angle_step.value())
        self.window._set_transform_tool("scale")
        click("snap")
        click("snap_percent", (-60, 0))
        self.assertEqual(5.0, self.window.percent_step.value())
        self.canvas.grab()
        for key in ("S", "A", "Ctrl+Shift+P"):
            self.assertIn(key, self.window._view_keys)

    def test_the_bar_fits_small_views(self):
        for size in ((300, 270), (300, 340), (418, 388), (900, 700)):
            self.canvas.resize(*size)
            rects = [rect for rect, _text in self.canvas._edit_gizmos.bar_items().values()]
            for number, rect in enumerate(rects):
                self.assertTrue(rect.left() >= 0 and rect.right() <= size[0] and rect.bottom() <= size[1])
                self.assertFalse(any(rect.intersects(other) for other in rects[:number]))
                for name in ("left", "right", "up", "down", "reset"):
                    self.assertFalse(rect.intersects(self.canvas._view_controls.button_rect(name)), (size, name))

    def test_drawing_starts_on_a_corner(self):
        self.window.shape_drawing.start("plane")
        self._go(self._screen((0.73, -0.1, 0.87)), self._screen((1.73, -0.1, -0.13)))
        made = self.scene.objects[self.scene.active_object_id]
        self.assertAlmostEqual(1.0, self.scene.shape_settings(made.id)[1]["width"])
        np.testing.assert_allclose((made.position[0], made.position[2]), (1.23, 0.37), atol=1e-9)

    def test_size_handles_stop_level_with_a_corner(self):
        self.window.shape_sizer.toggle()
        handle, spot, _world, _direction = next(
            item for item in self.window.shape_sizer.handles(self.canvas) if item[0].key == "height")
        self._go(spot, self._screen((0.73, -0.1, 0.87)))
        shape = self.scene.objects[self.box.id]
        top = max(vertex[2] for vertex in shape.mesh.vertices) + shape.position[2]
        self.assertAlmostEqual(0.87, top)

    def test_settings_are_remembered(self):
        controls = self.window._last_used_controls()
        for name in ("snap/vertex", "snap/angle", "snap/angle_step", "snap/percent_step"):
            self.assertIn(name, controls)


if __name__ == "__main__":
    unittest.main()
