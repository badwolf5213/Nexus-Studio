# SPDX-License-Identifier: GPL-2.0-or-later
"""Lines and curves: their data, drawing them, and dragging points and handles."""

import importlib.util
from pathlib import Path
import tempfile
import unittest
import uuid
from unittest.mock import patch

import numpy as np

from nexus_studio import splines
from nexus_studio.gpu_viewport import build_mesh_geometry
from nexus_studio.groups import meshes_of
from nexus_studio.obj_io import ObjFormatError, export_obj
from nexus_studio.operations import OperationEngine
from nexus_studio.scene import Scene, SceneError
from nexus_studio.snapping import SnapGeometry
from nexus_studio.soft_selection import world_points
from nexus_studio.viewport import ViewportState
from nexus_studio.viewport_render import (
    object_bounds, object_world_matrix, pick_scene, project_scene, project_world_point, projected_components_in_rect,
    scene_bounds,
)
from tests.standalone import test_part_editing, test_shape_drawing

HAS_QT = importlib.util.find_spec("PySide6") is not None


def _corners(*spots):
    return [((x, y, 0.0), "corner", (x, y, 0.0), (x, y, 0.0)) for x, y in spots]


def _run_of(obj):
    return splines.curve(obj.mesh.vertices, obj.spline).points


def _off(points, line):
    """The largest distance from any point to a line of straight pieces."""
    start, along = line[:-1], np.diff(line, axis=0)
    size = np.maximum((along ** 2).sum(axis=1), 1e-30)
    return max(np.linalg.norm(start + np.clip(((point - start) * along).sum(axis=1) / size, 0, 1)[:, None] * along
                              - point, axis=1).min() for point in points)


class SplineDataTests(unittest.TestCase):
    def setUp(self):
        self.scene = Scene()
        self.engine = OperationEngine(self.scene)

    def _make(self, points, **more):
        result = self.engine.execute("create_spline", {"name": "Line", "points": points, **more})
        return self.scene.objects[result.created_object_ids[0]]

    def test_circle_arc_and_rectangle_have_the_right_form(self):
        circle = self.scene.add_shape("circle", "Circle", {"radius": 2.0})
        np.testing.assert_allclose(np.linalg.norm(_run_of(circle), axis=1), 2.0, rtol=3e-4)
        self.assertEqual(4 * 7 + 1, len(_run_of(circle)))  # six steps between two points
        for start, end, sweep in ((0, 180, 180), (300, 60, 120), (10, 350, 340), (90, 90, 360)):
            arc = self.scene.add_shape("arc", "Arc", {"radius": 1.5, "start": start, "end": end})
            line = _run_of(arc)
            np.testing.assert_allclose(np.linalg.norm(line, axis=1), 1.5, rtol=3e-4)
            angles = np.unwrap(np.arctan2(line[:, 1], line[:, 0]))
            self.assertAlmostEqual(sweep, np.degrees(angles[-1] - angles[0]), places=5)
            self.assertAlmostEqual(start % 360, np.degrees(angles[0]) % 360, places=5)
        plain = self.scene.add_shape("rectangle", "Rectangle", {"width": 4.0, "depth": 2.0})
        self.assertEqual(5, len(_run_of(plain)))
        rounded = self.scene.add_shape("rectangle", "Round", {"width": 4.0, "depth": 2.0, "corner_radius": 0.5})
        line = _run_of(rounded)
        np.testing.assert_allclose(line.min(axis=0), (-2, -1, 0), atol=1e-12)
        np.testing.assert_allclose(line.max(axis=0), (2, 1, 0), atol=1e-12)
        beyond = np.maximum(np.abs(line[:, :2]) - (1.5, 0.5), 0.0)
        in_corner = (beyond > 1e-9).all(axis=1)
        self.assertGreaterEqual(in_corner.sum(), 24)
        np.testing.assert_allclose(np.linalg.norm(beyond[in_corner], axis=1), 0.5, rtol=3e-4)
        x, y = line[:-1, 0], line[:-1, 1]
        self.assertGreater((x * np.roll(y, -1) - y * np.roll(x, -1)).sum(), 0)  # counterclockwise

    def test_shapes_keep_their_sizes_until_points_are_edited(self):
        shape = self.engine.execute("create_shape", {"kind": "rectangle", "name": "R", "settings": {"width": 2.0}})
        item = shape.created_object_ids[0]
        self.engine.execute("set_spline_steps", {"object_id": item, "steps": 2})
        self.engine.execute("set_shape", {"object_id": item, "settings": {"corner_radius": 9.0}})
        obj = self.scene.objects[item]
        self.assertEqual((8, 2), (len(obj.spline["types"]), obj.spline["steps"]))
        self.assertEqual(0.5, self.scene.shape_settings(item)[1]["corner_radius"])
        self.engine.execute("set_pivot", {"object_id": item, "action": "move", "value": (1.0, 0.0, 0.0)})
        self.assertIsNotNone(self.scene.shape_settings(item))
        self.engine.execute("set_spline_point_type", {"object_id": item, "points": [0], "type": "corner"})
        self.assertIsNone(self.scene.shape_settings(item))
        self.assertTrue(self.engine.undo())
        self.assertIsNotNone(self.scene.shape_settings(item))

    def test_adding_a_point_never_changes_the_form(self):
        points = [((0, 0, 0), "corner", (0, 0, 0), (0, 0, 0)), ((1, 2, 0), "smooth", (1, 2, 0), (1, 2, 0)),
                  ((3, 2, 1), "bezier", (2, 3, 1), (4, 1, 1)), ((4, 0, 0), "bezier_corner", (4, 1, 0), (3, -1, 0)),
                  ((2, -1, 0), "smooth", (2, -1, 0), (2, -1, 0))]
        for closed in (False, True):
            for segment in range(5 if closed else 4):
                with self.subTest(closed=closed, segment=segment):
                    obj = self._make(points, closed=closed, steps=100)
                    before = _run_of(obj)
                    self.engine.execute("insert_spline_point", {"object_id": obj.id, "segment": segment, "amount": 0.3})
                    obj = self.scene.objects[obj.id]
                    self.assertEqual(6, len(obj.spline["types"]))
                    self.assertLess(_off(_run_of(obj), before), 0.001)
                    self.assertLess(_off(before, _run_of(obj)), 0.001)
        straight = self._make(_corners((0, 0), (4, 0)))
        splines.insert_point(self.scene, straight.id, 0, 0.25)
        self.assertEqual(["corner"] * 3, straight.spline["types"])
        self.assertEqual((1.0, 0.0, 0.0), straight.mesh.vertices[3])

    def test_point_types(self):
        obj = self._make(_corners((0, 0), (2, 0), (2, 2), (0, 2)), closed=True)
        for kind in ("smooth", "bezier"):
            splines.set_type(self.scene, obj.id, [1], kind)
            self.assertEqual(2 * 7 + 2 + 1, len(_run_of(obj)))
            point = splines.handles(splines.controls(obj.mesh.vertices), obj.spline["types"], True)[1]
            np.testing.assert_allclose(point[2] - point[0], point[0] - point[1], atol=1e-12)
            self.assertGreater(np.linalg.norm(point[2] - point[0]), 0.5)
        splines.set_type(self.scene, obj.id, [1], "corner")
        self.assertEqual(5, len(_run_of(obj)))
        splines.set_type(self.scene, obj.id, [1], "bezier_corner")
        np.testing.assert_allclose(obj.mesh.vertices[5], (2, 2 / 3, 0), atol=1e-12)  # toward the next point
        self.assertEqual("bezier_corner", obj.spline["types"][1])
        ends = self._make(_corners((0, 0), (3, 0)))
        splines.set_type(self.scene, ends.id, [0, 1], "bezier")
        np.testing.assert_allclose(ends.mesh.vertices[2], (1, 0, 0))
        np.testing.assert_allclose(ends.mesh.vertices[4], (2, 0, 0))

    def test_handles_delete_close_and_refusals(self):
        obj = self._make(_corners((0, 0), (2, 0), (2, 2)))
        with self.assertRaises(SceneError):
            splines.set_handles(self.scene, obj.id, 1, (1, 0, 0), (3, 0, 0))
        splines.set_type(self.scene, obj.id, [1], "bezier")
        splines.set_handles(self.scene, obj.id, 1, (1, 0, 0), (2, 1, 0), free=True)
        self.assertEqual("bezier_corner", obj.spline["types"][1])
        splines.set_closed(self.scene, obj.id, True)
        splines.delete_points(self.scene, obj.id, [0])
        self.assertEqual((2, False), (len(obj.spline["types"]), obj.spline["closed"]))
        for wrong in (lambda: splines.delete_points(self.scene, obj.id, [0]),
                      lambda: splines.set_closed(self.scene, obj.id, True),
                      lambda: splines.set_steps(self.scene, obj.id, 101),
                      lambda: splines.set_type(self.scene, obj.id, [], "corner"),
                      lambda: splines.insert_point(self.scene, obj.id, 5, 0.5),
                      lambda: splines.add_line(self.scene, "One", _corners((0, 0))),
                      lambda: splines.add_line(self.scene, "Same", _corners((0, 0), (0, 0))),
                      lambda: self.scene.set_component_selection(obj.id, "face", []),
                      lambda: self.scene.set_component_selection(obj.id, "vertex", [1])):
            with self.assertRaises(SceneError):
                wrong()

    def test_surface_tools_refuse_lines_and_change_nothing(self):
        obj = self._make(_corners((0, 0), (2, 0), (2, 2)))
        before = self.scene.to_dict()
        for operation, values in (("weld_vertices", {"distance": 5.0}), ("solidify_mesh", {"thickness": 0.1}),
                                  ("merge_vertices", {"vertex_indices": [0, 3]}), ("separate_pieces", {}),
                                  ("delete_mesh_vertices", {"vertex_indices": [0]})):
            with self.subTest(operation), self.assertRaises(ValueError):
                self.engine.execute(operation, {"object_id": obj.id, **values})
            self.assertEqual(before, self.scene.to_dict())

    def test_saving_copying_and_moving_points_with_their_handles(self):
        obj = self._make([((0, 0, 0), "bezier", (-1, 0, 0), (1, 0, 0)), *_corners((3, 0), (3, 3))], closed=True)
        again = Scene.from_dict(self.scene.to_dict())
        self.assertEqual(obj.spline, again.objects[obj.id].spline)
        self.engine.execute("copy_objects", {"object_ids": [obj.id], "count": 2, "value": (0.0, 5.0, 0.0)})
        self.assertEqual(3, len([item for item in self.scene.objects.values() if item.spline]))
        self.engine.execute("move_vertices", {"object_id": obj.id, "vertex_indices": [0], "delta": (0, 0, 1)})
        self.assertEqual([(0, 0, 1), (-1, 0, 1), (1, 0, 1)], self.scene.objects[obj.id].mesh.vertices[:3])
        data = self.scene.to_dict()
        for broken in ({"types": ["corner"], "closed": False, "steps": 6}, {"types": ["odd"] * 3, "closed": False, "steps": 6},
                       {"types": ["corner"] * 3, "closed": 1, "steps": 6}, [], {"types": ["corner"] * 3}):
            data["objects"][0]["spline"] = broken
            with self.assertRaises(SceneError):
                Scene.from_dict(data)

    def test_views_bounds_picking_groups_and_export(self):
        circle = self.scene.add_shape("circle", "Circle", {"radius": 1.0})
        circle.position = (3.0, 0.0, 0.0)
        low, high = object_bounds(self.scene, circle.id)
        np.testing.assert_allclose((low, high), ((2, -1, 0), (4, 1, 0)), atol=1e-9)  # not as far as the handles
        np.testing.assert_allclose(scene_bounds(self.scene), (low, high))
        view = ViewportState(str(uuid.uuid4()), "top", "orthographic", target=(3.0, 0.0, 0.0), distance=4.0)
        self.assertEqual(circle.id, pick_scene(self.scene, view, 400, 400, 300, 202))
        self.assertIsNone(pick_scene(self.scene, view, 400, 400, 200, 200))
        self.scene.set_component_selection(circle.id, "vertex", [0])
        self.assertEqual((circle.id, 0), pick_scene(self.scene, view, 400, 400, 300, 200, "vertex"))
        self.assertEqual([0, 3, 6, 9], projected_components_in_rect(
            self.scene, view, 400, 400, circle.id, "vertex", (0, 0, 400, 400)))
        self.scene.invert_selection()
        self.assertEqual([3, 6, 9], self.scene.selected_vertex_indices)
        self.assertEqual(0, len(project_scene(self.scene, view, 400, 400).vertices))
        self.assertEqual(0, build_mesh_geometry(self.scene, view).point_vertices)
        geometry = SnapGeometry(self.scene)
        self.assertEqual((4, 4, 1), tuple(len(geometry.spots[kind]) for kind in ("vertex", "midpoint", "pivot")))
        half = 3 + 2 ** -0.5
        self.assertLess(np.linalg.norm(geometry.spots["midpoint"] - (half, 2 ** -0.5, 0), axis=1).min(), 1e-3)
        with tempfile.TemporaryDirectory() as folder, self.assertRaises(ObjFormatError):
            export_obj(Path(folder) / "line.obj", self.scene, (circle.id,))
        self.scene.set_active(circle.id)
        box = self.scene.add_box("Box", (1, 1, 1))
        head = self.engine.execute("group_objects", {"object_ids": [box.id, circle.id]}).created_object_ids[0]
        self.assertEqual([box.id], meshes_of(self.scene, [head]))
        np.testing.assert_allclose(object_bounds(self.scene, head)[1], (4, 1, 0.5), atol=1e-9)


@unittest.skipUnless(HAS_QT, "PySide6 is an optional desktop dependency")
class SplineWindowTests(unittest.TestCase):
    _window_tests = test_part_editing.PartEditingWindowTests
    setUpClass = classmethod(_window_tests.setUpClass.__func__)
    setUp, tearDown, _drag = _window_tests.setUp, _window_tests.tearDown, _window_tests._drag
    _shape_tests = test_shape_drawing.ShapeDrawingTests
    _view, _at, _hover, _new, _button = (
        _shape_tests._view, _shape_tests._at, _shape_tests._hover, _shape_tests._new, _shape_tests._button)

    def _click(self, spot, **more):
        point = self._at(spot)
        self._hover(point)
        self._drag(point, (0, 0), **more)

    def _pull(self, start, end, **more):
        a, b = self._at(start), self._at(end)
        self._drag(a, (b[0] - a[0], b[1] - a[1]), **more)

    def _right_click(self):
        from PySide6.QtCore import Qt
        with patch.object(self.window, "show_viewport_context_menu") as menu:
            self._drag((30, 200), (0, 0), button=Qt.MouseButton.RightButton)
        menu.assert_not_called()

    def _world(self, obj):
        return world_points(object_world_matrix(self.scene, obj.id), obj.mesh.vertices)

    def _paint(self):
        from PySide6.QtGui import QImage, QPainter
        image = QImage(500, 400, QImage.Format.Format_RGB32)
        painter = QPainter(image)
        self.canvas._edit_gizmos.draw(painter)
        painter.end()

    def test_clicks_and_drags_make_an_open_line_in_every_view(self):
        self.window.draw_several.setChecked(True)
        spots = {"perspective": ((-1, -1, 0), (1, -1, 0), (1, 1, 0)), "top": ((-1, -1, 0), (1, -1, 0), (1, 1, 0)),
                 "bottom": ((-1, -1, 0), (1, -1, 0), (1, 1, 0)), "front": ((-1, 0, -1), (1, 0, -1), (1, 0, 1)),
                 "back": ((-1, 0, -1), (1, 0, -1), (1, 0, 1)), "left": ((0, -1, -1), (0, 1, -1), (0, 1, 1)),
                 "right": ((0, -1, -1), (0, 1, -1), (0, 1, 1))}
        for view, (first, second, third) in spots.items():
            with self.subTest(view):
                self._view(view)
                count = len(self.scene.objects)
                self._button("Line")
                self._click(first)
                handle = tuple(b + 0.25 * (c - b) for b, c in zip(second, third))
                self._pull(second, handle)
                self._click(third)
                self._paint()
                self.assertEqual(count, len(self.scene.objects))
                self._right_click()
                self.assertEqual(count + 1, len(self.scene.objects))
                obj = self._new()
                self.assertEqual((["corner", "bezier", "corner"], False), (obj.spline["types"], obj.spline["closed"]))
                points = self._world(obj)
                np.testing.assert_allclose(points[::3], (first, second, third), atol=1e-6)
                np.testing.assert_allclose(points[5], handle, atol=1e-6)
                np.testing.assert_allclose(points[4], 2 * np.array(second) - handle, atol=1e-6)
                self.assertEqual("line", self.window.shape_drawing.kind)  # ready for the next line
                self._right_click()
                self.assertFalse(self.window.shape_drawing.active)
                self.assertTrue(self.window.engine.undo())
                self.assertEqual(count, len(self.scene.objects))
        self.assertEqual([], self.errors)

    def test_first_point_closes_and_other_ways_to_finish(self):
        self.window.draw_several.setChecked(True)
        self._view("top")
        row, drawing = self.window.tool_row, self.window.shape_drawing
        count = len(self.scene.objects)
        drawing.start("line")
        for spot in ((-1, -1, 0), (1, -1, 0), (1, 1, 0)):
            self._click(spot)
        self._hover(self._at((-1, -1, 0)))
        self.assertEqual("Click to close the line", drawing.readout())
        self._paint()
        self._click((-1, -1, 0))
        self.assertTrue(self._new().spline["closed"])
        self.assertEqual(3, len(self._new().spline["types"]))
        # Undo takes back points, not the finished line before it.
        self._click((0, 0, 0))
        self._click((1, 0, 0))
        self._click((1, 1, 0))
        self.window.undo()
        self.assertEqual(2, len(drawing.pen.points))
        self.assertFalse(row.close_line.isEnabled())
        row.undo_point.click()
        self.assertEqual(1, len(drawing.pen.points))
        self._click((0, 1, 0))
        self.assertEqual(count + 1, len(self.scene.objects))
        row.done.click()  # keeps the two points
        self.assertFalse(drawing.active)
        self.assertEqual(count + 2, len(self.scene.objects))
        # A double-click ends the line where it was clicked; a single point makes nothing.
        drawing.start("line")
        self._click((0, 0, 0))
        self._click((0, 0, 0))
        self._click((1, 0, 0))
        self._click((1, 0, 0))
        self.assertEqual(count + 3, len(self.scene.objects))
        self._click((0, 0, 0))
        self.window._set_transform_tool("move")
        self.assertEqual(count + 3, len(self.scene.objects))
        self.assertEqual([], self.errors)

    def test_grid_right_angles_and_escape(self):
        self.window.draw_several.setChecked(True)
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtGui import QKeyEvent
        self._view("top")
        self.window.snap_toggle.setChecked(True)
        self.window.snap_spacing.setValue(0.5)
        self.window.shape_drawing.start("line")
        self._click((-1.07, -0.91, 0))
        self._click((1.1, -0.6, 0), modifiers=Qt.KeyboardModifier.ShiftModifier)
        self.window.shape_drawing.pen.end()
        np.testing.assert_allclose(self._world(self._new())[::3], ((-1, -1, 0), (1, -1, 0)), atol=1e-9)
        count = len(self.scene.objects)
        self._click((0, 0, 0))
        self._click((1, 0, 0))
        self.canvas.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
        self.assertEqual([], self.window.shape_drawing.pen.points)
        self.assertEqual(count, len(self.scene.objects))
        self.assertTrue(self.window.shape_drawing.active)

    def test_rectangle_circle_and_arc_are_drawn_in_every_view(self):
        ends = {"front": ((-1, 0, 0), (1, 0, 0), (0, 0, 1)), "back": ((-1, 0, 0), (1, 0, 0), (0, 0, 1)),
                "left": ((0, -1, 0), (0, 1, 0), (0, 0, 1)), "right": ((0, -1, 0), (0, 1, 0), (0, 0, 1)),
                "top": ((-1, 0, 0), (1, 0, 0), (0, 1, 0)), "bottom": ((-1, 0, 0), (1, 0, 0), (0, 1, 0)),
                "perspective": ((-1, 0, 0), (1, 0, 0), (0, 1, 0))}
        for view, (start, end, top) in ends.items():
            self._view(view)
            for kind in ("rectangle", "circle", "arc"):
                with self.subTest(view=view, kind=kind):
                    count = len(self.scene.objects)
                    self.window.shape_drawing.start(kind)
                    self._pull(start, end if kind != "rectangle" else tuple(a + b for a, b in zip(end, top)))
                    self._paint()
                    if kind == "arc":
                        self.assertEqual(count, len(self.scene.objects))
                        for way in (-0.5, 1.0):
                            self._hover(self._at(tuple(way * part for part in top)))
                        self._paint()
                        self._click(top)
                    self.assertEqual(count + 1, len(self.scene.objects))
                    obj = self._new()
                    self.assertEqual(kind, self.scene.shape_settings(obj.id)[0])
                    line = world_points(object_world_matrix(self.scene, obj.id), _run_of(obj))
                    if kind == "arc":  # half a circle over the straight line
                        np.testing.assert_allclose(np.linalg.norm(line, axis=1), 1.0, rtol=1e-3)
                        self.assertGreater((line @ np.array(top)).min(), -1e-6)
                        self.assertLess(_off(np.array([start, end, top], dtype=float), line), 0.02)
                    elif kind == "circle":
                        np.testing.assert_allclose(np.linalg.norm(line - start, axis=1), 2.0, rtol=1e-3)
        self.assertEqual([], self.errors)

    def _square(self, kind="corner"):
        spots = ((-1, -1), (1, -1), (1, 1), (-1, 1))
        item = self.window._run("create_spline", {"name": "Square", "closed": True, "points": [
            ((x, y, 0.0), kind, (x - 0.5, y, 0.0), (x + 0.5, y, 0.0)) for x, y in spots]}).created_object_ids[0]
        self.window._set_transform_tool("select")
        self.assertFalse(self.window.tool_row.points.isHidden())
        self.window.tool_row.points.click()
        self.assertEqual("vertex", self.scene.selection_mode)
        return item

    def test_dragging_points_stays_on_the_plane_and_undoes(self):
        for view in ("top", "perspective"):
            with self.subTest(view):
                self._view(view)
                item = self._square()
                before = list(self.scene.objects[item].mesh.vertices)
                self._pull((1, 1, 0), (1.5, 1.4, 0))
                obj = self.scene.objects[item]
                np.testing.assert_allclose(obj.mesh.vertices[6], (1.5, 1.4, 0), atol=1e-6)
                np.testing.assert_allclose(obj.mesh.vertices[8], (2.0, 1.4, 0), atol=1e-6)  # its handle came along
                self.assertEqual(before[:6], obj.mesh.vertices[:6])
                self.assertEqual([6], self.scene.selected_vertex_indices)
                self.window.undo()
                self.assertEqual(before, self.scene.objects[item].mesh.vertices)
                self._click((-1, -1, 0))  # a click only selects
                self.assertEqual([0], self.scene.selected_vertex_indices)
                self.assertEqual(before, self.scene.objects[item].mesh.vertices)
                self.window._run("delete_object", {"object_id": item})
        self.assertEqual([], self.errors)

    def test_move_arrows_and_soft_selection_work_on_points(self):
        self._view("front")
        item = self._square()
        self.scene.set_component_selection(item, "vertex", [0, 3])
        self.window._set_transform_tool("move")
        self.window.refresh_scene()
        np.testing.assert_allclose(self.window._gizmo_origin(item), (0, -1, 0), atol=1e-9)
        self.window.soft_enabled.setChecked(True)
        self.window.soft_falloff.setValue(4.0)
        self._paint()
        _center, axes = self.window._transform_gizmo(self.canvas)
        self._drag(axes[2][0], (0, -40))
        heights = np.array(self.scene.objects[item].mesh.vertices)[:, 2].reshape(-1, 3)
        np.testing.assert_allclose(heights, heights[:, :1].repeat(3, axis=1))  # handles follow their points
        self.assertGreater(heights[0, 0], heights[2, 0])
        self.assertGreater(heights[2, 0], 0)
        self.assertEqual([], self.errors)

    def test_dragging_a_handle_bends_both_sides_and_shift_only_one(self):
        from PySide6.QtCore import Qt
        self._view("top")
        item = self._square("bezier")
        self._click((1, 1, 0))
        self._pull((1.5, 1, 0), (1, 1.8, 0))
        obj = self.scene.objects[item]
        np.testing.assert_allclose(obj.mesh.vertices[6:9], ((1, 1, 0), (1, 0.5, 0), (1, 1.8, 0)), atol=1e-6)
        self.assertEqual("bezier", obj.spline["types"][2])
        self._pull((1, 1.8, 0), (1.6, 1, 0), modifiers=Qt.KeyboardModifier.ShiftModifier)
        obj = self.scene.objects[item]
        np.testing.assert_allclose(obj.mesh.vertices[6:9], ((1, 1, 0), (1, 0.5, 0), (1.6, 1, 0)), atol=1e-6)
        self.assertEqual("bezier_corner", obj.spline["types"][2])
        self._paint()
        self.assertEqual([], self.errors)

    def test_buttons_add_delete_change_and_close(self):
        self._view("top")
        item, row = self._square(), self.window.tool_row
        row.add_point.click()
        self.assertTrue(self.window.line_tools.adding)
        self._hover(self._at((0, -1, 0)))
        self._paint()
        self._click((0, -1, 0))
        self.assertEqual(5, len(self.scene.objects[item].spline["types"]))
        np.testing.assert_allclose(self.scene.objects[item].mesh.vertices[3], (0, -1, 0), atol=0.01)
        self.assertEqual([3], self.scene.selected_vertex_indices)
        self._right_click()
        self.assertFalse(self.window.line_tools.adding)
        next(a for a in row.point_type.menu().actions() if a.text() == "Smooth").trigger()
        self.assertEqual("smooth", self.scene.objects[item].spline["types"][1])
        self.assertTrue(self.window.line_panel.types["smooth"].isChecked())
        row.delete_point.click()
        self.assertEqual(["corner"] * 4, self.scene.objects[item].spline["types"])
        self.assertEqual("Open Line", row.line_actions["close"].text())
        row.line_actions["close"].trigger()
        self.assertFalse(self.scene.objects[item].spline["closed"])
        self.window.line_panel.steps.setValue(12)
        self.assertEqual(12, self.scene.objects[item].spline["steps"])
        self.window.set_edit_level("face")
        self.assertEqual(1, len(self.errors))
        self.assertIn("points", self.errors.pop())
        row.points.click()
        self.assertEqual("object", self.scene.selection_mode)
        self.scene.set_active(self.box.id)
        self.window.refresh_scene()
        self.assertTrue(row.points.isHidden())
        self.assertFalse(row.smooth.isHidden())
        self.assertEqual([], self.errors)

    def test_points_snap_to_other_objects(self):
        self._view("top")
        item = self._square()
        self.window.snap_toggle.setChecked(True)
        corner = max(world_points(object_world_matrix(self.scene, self.box.id), self.box.mesh.vertices).tolist(),
                     key=lambda spot: (spot[0] + spot[1], spot[2]))
        self._pull((-1, 1, 0), corner)
        np.testing.assert_allclose(self.scene.objects[item].mesh.vertices[9], corner, atol=1e-9)

    def test_sizes_can_be_dragged_and_typed(self):
        self._view("top")
        item = self.window._run("create_shape", {"kind": "rectangle", "name": "R", "settings": {
            "width": 2.0, "depth": 2.0}}).created_object_ids[0]
        self.window.tool_row.size.click()
        spots = {handle.key: spot for handle, spot, _w, _d in self.window.shape_sizer.handles(self.canvas)}
        self.assertEqual({"width", "depth", "corner_radius"}, set(spots))
        self._drag(spots["corner_radius"], (-20, 0))
        radius = self.scene.shape_settings(item)[1]["corner_radius"]
        self.assertGreater(radius, 0.05)
        arc = self.window._run("create_shape", {"kind": "arc", "name": "A", "settings": {}}).created_object_ids[0]
        self.window.shape_panel.fields["end"][1].setValue(90.0)
        self.assertEqual(90.0, self.scene.shape_settings(arc)[1]["end"])
        self.assertEqual([], self.errors)


if __name__ == "__main__":
    unittest.main()
