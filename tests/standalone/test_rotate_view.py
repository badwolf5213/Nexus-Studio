# SPDX-License-Identifier: GPL-2.0-or-later
"""Turning the camera around the model without moving the model."""

import importlib.util
import math
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import uuid

from nexus_studio.viewport import ViewportState
from nexus_studio.viewport_render import _camera, orbit_viewport, project_world_point

SIZE = (640, 480)


def _view(view_type="perspective", **values):
    projection = "perspective" if view_type == "perspective" else "orthographic"
    return ViewportState(str(uuid.uuid4()), view_type, projection, **values)


class OrbitCameraTests(unittest.TestCase):
    def test_first_small_turn_does_not_jump_away_from_the_default_view(self):
        state = _view()
        before = _camera(state, *SIZE)
        self.assertTrue(orbit_viewport(state, *SIZE, 2, 0))
        after = _camera(state, *SIZE)
        dot = sum(a * b for a, b in zip(before.forward, after.forward))
        self.assertLess(math.degrees(math.acos(min(1.0, dot))), 1.01)

    def test_pivot_stays_in_place_on_screen_and_at_the_same_distance(self):
        pivot = (3.0, -2.0, 1.5)
        state = _view(target=(1.0, 0.5, 0.0), distance=12.0, orbit_degrees=(-60.0, 20.0))
        (x, y), depth = project_world_point(state, *SIZE, pivot)
        for dx, dy in ((40, 0), (0, 35), (-170, -60), (500, 10)):
            orbit_viewport(state, *SIZE, dx, dy, pivot)
            (x2, y2), depth2 = project_world_point(state, *SIZE, pivot)
            self.assertAlmostEqual(x, x2, places=5)
            self.assertAlmostEqual(y, y2, places=5)
            self.assertAlmostEqual(depth, depth2, places=6)
        self.assertEqual(12.0, state.distance)

    def test_near_side_of_the_model_follows_the_mouse(self):
        state = _view(orbit_degrees=(-90.0, 0.0), distance=10.0)
        near = (0.0, -1.0, 0.0)
        (x, y), _ = project_world_point(state, *SIZE, near)
        orbit_viewport(state, *SIZE, 30, 0)
        self.assertGreater(project_world_point(state, *SIZE, near)[0][0], x)
        state.orbit_degrees = (-90.0, 0.0)
        orbit_viewport(state, *SIZE, 0, 30)
        self.assertGreater(project_world_point(state, *SIZE, near)[0][1], y)

    def test_full_turns_never_reach_the_pole_or_the_reserved_zero_angles(self):
        state = _view(orbit_degrees=(-90.0, 10.0))
        for _ in range(100):
            orbit_viewport(state, *SIZE, 37, 25)
            state.validate()
            self.assertLessEqual(abs(state.orbit_degrees[1]), 89.0)
            self.assertLessEqual(abs(state.orbit_degrees[0]), 180.0)
        state.orbit_degrees = (10.0, 0.0)
        orbit_viewport(state, *SIZE, 20, 0)
        self.assertAlmostEqual(0.0, _camera(state, *SIZE).forward[1], places=5)
        self.assertAlmostEqual(-1.0, _camera(state, *SIZE).forward[0], places=5)

    def test_no_view_is_mirrored(self):
        for name in ("top", "bottom", "front", "back", "left", "right", "perspective"):
            camera = _camera(_view(name), *SIZE)
            a, b = camera.right, camera.up
            toward = (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
            self.assertAlmostEqual(-1.0, sum(x * y for x, y in zip(toward, camera.forward)), msg=name)

    def test_flat_views_stay_still(self):
        for name in ("top", "bottom", "front", "back", "left", "right"):
            state = _view(name)
            before = state.to_dict()
            self.assertFalse(orbit_viewport(state, *SIZE, 50, 50, (1, 1, 1)))
            self.assertEqual(before, state.to_dict())


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "PySide6 is an optional desktop dependency")
class RotateViewWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import QStandardPaths
        from PySide6.QtWidgets import QApplication
        QStandardPaths.setTestModeEnabled(True)
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from PySide6.QtCore import QSettings
        from nexus_studio.qt_app import NexusMainWindow
        self.directory = tempfile.TemporaryDirectory()
        settings = QSettings(str(Path(self.directory.name) / "settings.ini"), QSettings.Format.IniFormat)
        with patch("nexus_studio.qt_app.QSettings", return_value=settings):
            self.window = NexusMainWindow()
        self.window._confirm_discard = lambda: True
        self.box = self.window.scene.add_box("Box", (1, 1, 1))
        self.box.position = (2.0, 1.0, 0.5)
        self.window.scene.set_active(self.box.id)
        self.window.refresh_scene()
        self.canvas = self._canvas("perspective")
        self.canvas.resize(500, 400)
        self.scene_before = self.window.scene.to_dict()

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()
        self.directory.cleanup()

    def _canvas(self, view_type):
        return next(c for c in self.window._canvases.values() if c.state.view_type == view_type)

    def _drag(self, canvas, button, modifiers=None, end=(290, 230)):
        from PySide6.QtCore import QEvent, QPointF, Qt
        from PySide6.QtGui import QMouseEvent
        modifiers = modifiers or Qt.KeyboardModifier.NoModifier

        def send(kind, handler, point, which, held):
            position = QPointF(*point)
            handler(QMouseEvent(kind, position, position, which, held, modifiers))

        send(QEvent.Type.MouseButtonPress, canvas.mousePressEvent, (250, 200), button, button)
        for step in (0.5, 1.0):
            point = (250 + (end[0] - 250) * step, 200 + (end[1] - 200) * step)
            send(QEvent.Type.MouseMove, canvas.mouseMoveEvent, point, Qt.MouseButton.NoButton, button)
        send(QEvent.Type.MouseButtonRelease, canvas.mouseReleaseEvent, end, button, Qt.MouseButton.NoButton)

    def test_every_way_to_rotate_turns_the_camera_around_the_box_only(self):
        from PySide6.QtCore import Qt
        ways = {
            "right": (Qt.MouseButton.RightButton, None, False),
            "alt": (Qt.MouseButton.MiddleButton, Qt.KeyboardModifier.AltModifier, False),
            "button": (Qt.MouseButton.LeftButton, None, True),
        }
        for name, (button, modifiers, switched_on) in ways.items():
            with self.subTest(name), patch.object(self.window, "show_viewport_context_menu") as menu:
                self.window.rotate_view_action.setChecked(switched_on)
                angles = self.canvas.state.orbit_degrees
                center = project_world_point(self.canvas.state, 500, 400, (2.0, 1.0, 0.5))[0]
                self._drag(self.canvas, button, modifiers)
                self.assertNotEqual(angles, self.canvas.state.orbit_degrees)
                moved = project_world_point(self.canvas.state, 500, 400, (2.0, 1.0, 0.5))[0]
                self.assertAlmostEqual(center[0], moved[0], places=4)
                self.assertAlmostEqual(center[1], moved[1], places=4)
                self.assertEqual(self.scene_before, self.window.scene.to_dict())
                self.assertIsNone(self.canvas._selection_rect)
                self.assertIsNone(self.canvas._orbit)
                menu.assert_not_called()

    def test_clicks_still_select_and_open_the_menu(self):
        from PySide6.QtCore import Qt
        angles = self.canvas.state.orbit_degrees
        with patch.object(self.window, "show_viewport_context_menu") as menu:
            self._drag(self.canvas, Qt.MouseButton.RightButton, end=(251, 201))
            menu.assert_called_once()
        self.window.rotate_view_action.setChecked(True)
        with patch.object(self.canvas, "_select_at") as select:
            self._drag(self.canvas, Qt.MouseButton.LeftButton, end=(251, 201))
            select.assert_called_once()
        self.assertEqual(angles, self.canvas.state.orbit_degrees)

    def test_flat_view_explains_itself(self):
        from PySide6.QtCore import Qt
        top = self._canvas("top")
        top.resize(500, 400)
        before = top.state.to_dict()
        self._drag(top, Qt.MouseButton.RightButton)
        self.assertEqual(before, top.state.to_dict())
        self.assertIn("flat view", self.window.statusBar().currentMessage())

    def test_rotate_view_button_turns_off_with_escape_or_another_tool(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        action = self.window.rotate_view_action
        self.assertIn(action, self.window.quick_access_toolbar.actions())
        action.setChecked(True)
        QTest.keyClick(self.canvas, Qt.Key.Key_Escape)
        self.assertFalse(action.isChecked())
        for mode in ("move", "move", "select"):
            action.setChecked(True)
            self.window._set_transform_tool(mode)
            self.assertFalse(action.isChecked())

    def test_left_drag_without_rotate_view_still_draws_a_selection_box(self):
        from PySide6.QtCore import Qt
        angles = self.canvas.state.orbit_degrees
        with patch.object(self.window, "select_objects_in_rect") as select:
            self._drag(self.canvas, Qt.MouseButton.LeftButton)
            select.assert_called_once()
        self.assertEqual(angles, self.canvas.state.orbit_degrees)

    def test_sliding_a_flat_view_moves_the_picture_with_the_mouse(self):
        canvas = self._canvas("top")
        canvas.resize(500, 400)
        for name in ("top", "bottom", "front", "back", "left", "right"):
            canvas.state.view_type = name
            x, y = project_world_point(canvas.state, 500, 400, (0.0, 0.0, 0.0))[0]
            canvas._pan(30.0, -20.0)
            x2, y2 = project_world_point(canvas.state, 500, 400, (0.0, 0.0, 0.0))[0]
            self.assertAlmostEqual(x + 30.0, x2, places=4, msg=name)
            self.assertAlmostEqual(y - 20.0, y2, places=4, msg=name)
        canvas.state.view_type = "top"

    def test_sliding_a_turned_view_moves_the_picture_with_the_mouse(self):
        for angles in ((-90.0, 10.0), (0.0, 30.0), (135.0, -40.0)):
            with self.subTest(angles):
                state = self.canvas.state
                state.target, state.orbit_degrees = (0.0, 0.0, 0.0), angles
                x, y = project_world_point(state, 500, 400, (0.0, 0.0, 0.0))[0]
                self.canvas._pan(30.0, -20.0)
                x2, y2 = project_world_point(state, 500, 400, (0.0, 0.0, 0.0))[0]
                self.assertAlmostEqual(x + 30.0, x2, places=4)
                self.assertAlmostEqual(y - 20.0, y2, places=4)

    def _mouse(self, kind, point, button, held):
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtGui import QMouseEvent
        return QMouseEvent(kind, QPointF(*point), QPointF(*point), button, held,
                           Qt.KeyboardModifier.NoModifier)

    def _click(self, point, canvas=None, drag=None):
        from PySide6.QtCore import QEvent, Qt
        left, none, canvas = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, canvas or self.canvas
        canvas.mousePressEvent(self._mouse(QEvent.Type.MouseButtonPress, point, left, left))
        if drag is not None:
            point = (point[0] + drag[0], point[1] + drag[1])
            canvas.mouseMoveEvent(self._mouse(QEvent.Type.MouseMove, point, none, left))
        canvas.mouseReleaseEvent(self._mouse(QEvent.Type.MouseButtonRelease, point, left, none))

    def test_view_cube_sides_and_drag_work_in_every_view(self):
        from nexus_studio.view_rotation_controls import _SIDES
        for kind in ("top", "front", "left", "perspective"):
            canvas = self._canvas(kind)
            canvas.resize(500, 400)
            center = canvas._view_controls.cube_center()
            with patch.object(canvas, "_select_at") as select:
                self._click((center.x(), center.y()), canvas, drag=(40, 10))
                self.assertEqual("perspective", canvas.state.view_type)
                self.assertEqual(canvas.state.viewport_id, self.window.layout.active_viewport_id)
                for side in _SIDES:
                    # Turn until the side is in sight, then click it: the camera must face it.
                    direction, angles = _SIDES[side][0], _SIDES[side][3]
                    canvas.state.orbit_degrees = (angles[0] + 20.0, max(-80.0, min(80.0, angles[1] + 20.0)))
                    corners = canvas._view_controls.cube_sides()[side]
                    middle = (corners.at(0) + corners.at(2)) / 2
                    self.assertEqual(f"side:{side}", canvas._view_controls.button_at(middle))
                    self._click((middle.x(), middle.y()), canvas)
                    forward = _camera(canvas.state, 500, 400).forward
                    self.assertGreater(-sum(a * b for a, b in zip(direction, forward)), 0.999)
                select.assert_not_called()
            self.window.set_view_type(canvas.state.viewport_id, kind)
        self.assertEqual(self.scene_before, self.window.scene.to_dict())

    def test_arrows_step_a_flat_view_to_the_next_side_and_home_returns(self):
        front = self._canvas("front")
        front.resize(500, 400)
        for arrow, side in (("left", "right"), ("right", "left"), ("up", "bottom"), ("down", "top")):
            self.window.set_view_type(front.state.viewport_id, "front")
            center = front._view_controls.button_rect(arrow).center()
            self._click((center.x(), center.y()), front)
            self.assertEqual((side, "orthographic"), (front.state.view_type, front.state.projection))
            self.assertEqual(side, self.window.active_view_combo.currentData())
        center = front._view_controls.button_rect("reset").center()
        self._click((center.x(), center.y()), front)
        self.assertEqual("perspective", front.state.view_type)
        for wanted, found in zip((-45.0, 30.0), front.state.orbit_degrees):
            self.assertAlmostEqual(wanted, found, places=6)

    def test_corner_arrows_turn_the_view_and_reset_restores_it(self):
        from nexus_studio.viewport_render import _camera
        controls, state = self.canvas._view_controls, self.canvas.state
        start = _camera(state, 500, 400).forward
        for name, axis, change in (("left", 0, 15), ("right", 0, -15), ("up", 1, -15), ("down", 1, 15)):
            with self.subTest(name), patch.object(self.canvas, "_select_at") as select:
                state.orbit_degrees = (20.0, 10.0)
                center = controls.button_rect(name).center()
                self._click((center.x(), center.y()))
                expected = [20.0, 10.0]
                expected[axis] += change
                for wanted, found in zip(expected, state.orbit_degrees):
                    self.assertAlmostEqual(wanted, found, places=6)
                self.assertFalse(controls._timer.isActive())
                select.assert_not_called()
        center = controls.button_rect("reset").center()
        self._click((center.x(), center.y()))
        for wanted, found in zip(start, _camera(state, 500, 400).forward):
            self.assertAlmostEqual(wanted, found, places=6)
        self.assertEqual(self.scene_before, self.window.scene.to_dict())

    def test_held_arrow_keeps_turning_until_released_or_interrupted(self):
        from PySide6.QtCore import QEvent, Qt
        controls, state = self.canvas._view_controls, self.canvas.state
        center = controls.button_rect("left").center()
        left = Qt.MouseButton.LeftButton
        with patch("nexus_studio.view_rotation_controls.time.monotonic") as clock, \
                patch.object(self.canvas, "isVisible", return_value=True), \
                patch.object(self.canvas, "grabMouse"):
            clock.return_value = 10.0
            state.orbit_degrees = (20.0, 10.0)
            self.canvas.mousePressEvent(self._mouse(
                QEvent.Type.MouseButtonPress, (center.x(), center.y()), left, left))
            clock.return_value = 10.2
            controls._keep_turning()
            self.assertAlmostEqual(35.0, state.orbit_degrees[0], places=6)
            clock.return_value = 10.4
            controls._keep_turning()
            self.assertAlmostEqual(53.0, state.orbit_degrees[0], places=6)
        controls.stop()
        self.assertFalse(controls._timer.isActive())

    def test_rings_limit_the_drag_to_one_direction(self):
        from PySide6.QtCore import QPointF, Qt
        controls, state = self.canvas._view_controls, self.canvas.state
        self.assertIsNone(controls.ring_at(QPointF(250 + 136, 200)))
        self.window.rotate_view_action.setChecked(True)
        for name, start, fixed in (("around", (250 + 136, 200), 1), ("over", (250, 200 + 136), 0)):
            with self.subTest(name), patch.object(self.canvas, "_select_at") as select:
                self.assertEqual(name, controls.ring_at(QPointF(*start)))
                state.orbit_degrees = (20.0, 10.0)
                from PySide6.QtCore import QEvent
                left, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
                self.canvas.mousePressEvent(self._mouse(QEvent.Type.MouseButtonPress, start, left, left))
                self.canvas.mouseMoveEvent(self._mouse(
                    QEvent.Type.MouseMove, (start[0] + 20, start[1] + 30), none, left))
                self.canvas.mouseReleaseEvent(self._mouse(QEvent.Type.MouseButtonRelease, start, left, none))
                self.assertAlmostEqual((20.0, 10.0)[fixed], state.orbit_degrees[fixed], places=6)
                self.assertNotAlmostEqual((20.0, 10.0)[1 - fixed], state.orbit_degrees[1 - fixed])
                select.assert_not_called()

    def test_pressing_a_view_does_not_rebuild_the_view_layout(self):
        from PySide6.QtCore import Qt
        for kind in ("top", "perspective"):
            canvas = self._canvas(kind)
            with patch.object(self.window, "refresh_viewports") as rebuild, \
                    patch.object(self.window, "show_viewport_context_menu"):
                self._drag(canvas, Qt.MouseButton.RightButton)
                rebuild.assert_not_called()
            self.assertEqual(canvas.state.viewport_id, self.window.layout.active_viewport_id)
            self.assertEqual(kind, self.window.active_view_combo.currentData())


if __name__ == "__main__":
    unittest.main()
