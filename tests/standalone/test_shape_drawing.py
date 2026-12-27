# SPDX-License-Identifier: GPL-2.0-or-later
"""Drawing shapes with the mouse, resizing them on screen, and copying with a drag."""

import importlib.util
import unittest
from unittest.mock import patch

import numpy as np

from nexus_studio.viewport_render import object_bounds, object_world_axes, project_world_point
from tests.standalone import test_part_editing

HAS_QT = importlib.util.find_spec("PySide6") is not None


@unittest.skipUnless(HAS_QT, "PySide6 is an optional desktop dependency")
class ShapeDrawingTests(unittest.TestCase):
    _window_tests = test_part_editing.PartEditingWindowTests
    setUpClass = classmethod(_window_tests.setUpClass.__func__)
    setUp, tearDown, _drag = _window_tests.setUp, _window_tests.tearDown, _window_tests._drag

    def _view(self, name):
        self.canvas = self.window._canvases[self.window.layout.active_viewport_id]
        self.window.set_view_type(self.canvas.state.viewport_id, name)
        self.canvas.resize(500, 400)

    def _at(self, point):
        return project_world_point(self.canvas.state, 500, 400, point)[0]

    def _hover(self, point):
        from PySide6.QtCore import QEvent, QPointF, Qt
        from PySide6.QtGui import QMouseEvent
        none = Qt.MouseButton.NoButton
        self.canvas.mouseMoveEvent(QMouseEvent(QEvent.Type.MouseMove, QPointF(*point), QPointF(*point),
                                               none, none, Qt.KeyboardModifier.NoModifier))

    def _draw(self, start, end, height=None):
        a, b = self._at(start), self._at(end)
        self._drag(a, (b[0] - a[0], b[1] - a[1]))
        if height is not None:
            spot = (b[0] + height[0], b[1] + height[1])
            self._hover(spot)
            self._drag(spot, (0, 0))

    def _new(self):
        return self.scene.objects[self.scene.active_object_id]

    def _button(self, text):
        from PySide6.QtWidgets import QPushButton
        next(b for b in self.window.command_tabs.widget(0).findChildren(QPushButton) if b.text() == text).click()  # the Create tab

    def test_box_is_drawn_on_the_floor_in_perspective(self):
        self.window.draw_several.setChecked(True)
        self._view("perspective")
        before = len(self.scene.objects)
        self._button("Box")
        self.assertEqual(before, len(self.scene.objects))
        a, b = self._at((-1, -1, 0)), self._at((1, 0.5, 0))
        self._drag(a, (b[0] - a[0], b[1] - a[1]))
        self.assertEqual(before, len(self.scene.objects))  # still waiting for the height
        self._hover((b[0], b[1] - 60))
        self._drag((b[0], b[1] - 60), (0, 0))
        self.assertEqual(before + 1, len(self.scene.objects))
        low, high = object_bounds(self.scene, self._new().id)
        np.testing.assert_allclose(low, (-1, -1, 0), atol=1e-6)
        np.testing.assert_allclose(high[:2], (1, 0.5), atol=1e-6)
        self.assertGreater(high[2], 0.3)
        self.assertTrue(self.window.shape_drawing.active)  # ready for the next box, as in 3ds Max
        self.assertTrue(self.window.engine.undo())
        self.assertEqual(before, len(self.scene.objects))
        self.assertEqual([], self.errors)

    def test_every_shape_can_be_drawn_in_every_view(self):
        corners = {"front": ((-1, 0, 0), (0.5, 0, 1)), "back": ((1, 0, 0), (0, 0, 1)),
                   "left": ((0, 1, 0), (0, 0, 1)), "right": ((0, -1, 0), (0, 0.5, 1)),
                   "top": ((-1, -1, 0), (0, 0.5, 0)), "bottom": ((-1, -1, 0), (0, 0.5, 0)),
                   "perspective": ((-1, -1, 0), (0, 0, 0))}
        for view, (start, end) in corners.items():
            self._view(view)
            for kind in ("box", "plane", "sphere", "cylinder", "cone", "torus", "capsule", "tube", "pyramid", "prism",
                         "wedge", "rounded_box", "geosphere"):
                with self.subTest(view=view, kind=kind):
                    count = len(self.scene.objects)
                    self.window.shape_drawing.start(kind)
                    self._draw(start, end, None if kind in ("plane", "sphere", "geosphere") else (0, -50))
                    self.assertEqual(count + 1, len(self.scene.objects))
                    obj = self._new()
                    self.assertEqual(kind, self.scene.shape_settings(obj.id)[0])
                    toward = np.array(object_world_axes(self.scene, obj.id)[2])
                    expected = {"front": (0, -1, 0), "back": (0, 1, 0), "left": (-1, 0, 0), "right": (1, 0, 0),
                                "bottom": (0, 0, -1)}.get(view, (0, 0, 1))
                    np.testing.assert_allclose(toward, expected, atol=1e-9)
                    if kind == "plane":
                        low, high = map(np.array, object_bounds(self.scene, obj.id))
                        np.testing.assert_allclose(low, np.minimum(start, end), atol=1e-6)
                        np.testing.assert_allclose(high, np.maximum(start, end), atol=1e-6)
        self.assertEqual([], self.errors)

    def test_snap_square_and_downward_boxes(self):
        from PySide6.QtCore import Qt
        self._view("perspective")
        self.window.snap_toggle.setChecked(True)
        self.window.snap_spacing.setValue(0.5)
        self.window.shape_drawing.start("box")
        self._draw((-0.93, -1.04, 0), (0.95, 0.45, 0), (0, 70))
        low, high = object_bounds(self.scene, self._new().id)
        np.testing.assert_allclose((*low[:2], *high), (-1, -1, 1, 0.5, 0), atol=1e-6)
        self.assertAlmostEqual(low[2], round(low[2] * 2) / 2)
        self.assertLess(low[2], 0)
        self.window.shape_drawing.start("plane")
        a, b = self._at((0, 0, 0)), self._at((1, 0.5, 0))
        self._drag(a, (b[0] - a[0], b[1] - a[1]), modifiers=Qt.KeyboardModifier.ControlModifier)
        settings = self.scene.shape_settings(self._new().id)[1]
        self.assertEqual(settings["width"], settings["depth"])

    def test_clicks_the_sky_and_right_click_make_nothing(self):
        from PySide6.QtCore import Qt
        self._view("perspective")
        count = len(self.scene.objects)
        drawing = self.window.shape_drawing
        drawing.start("box")
        self._drag((250, 300), (0, 0))
        turned, self.canvas.state.orbit_degrees = self.canvas.state.orbit_degrees, (-45.0, 5.0)
        self._drag((250, 1), (30, 0))  # above the horizon
        self.assertIsNone(drawing.canvas)
        self.canvas.state.orbit_degrees = turned
        self._drag((200, 250), (60, 40))
        self.assertTrue(drawing.second)
        with patch.object(self.window, "show_viewport_context_menu") as menu:
            self._drag((260, 290), (0, 0), button=Qt.MouseButton.RightButton)
            self.assertTrue(drawing.active and drawing.canvas is None)
            self._drag((260, 290), (0, 0), button=Qt.MouseButton.RightButton)
            menu.assert_not_called()
        self.assertFalse(drawing.active)
        self.assertEqual(count, len(self.scene.objects))

    def test_draw_in_view_can_be_switched_off_and_tools_end_drawing(self):
        self.window.draw_in_view.setChecked(False)
        count = len(self.scene.objects)
        self._button("Sphere")
        self.assertEqual(count + 1, len(self.scene.objects))
        self.assertIn("create/draw_in_view", self.window._last_used_controls())
        self.window.shape_drawing.start("box")
        done = self.window.tool_row.done
        self.assertTrue(done.isVisibleTo(self.window))
        done.click()
        self.assertFalse(self.window.shape_drawing.active or done.isVisibleTo(self.window))
        self.window.shape_drawing.start("box")
        self.window._set_transform_tool("move")
        self.assertFalse(done.isVisibleTo(self.window))
        self.assertFalse(self.window.shape_drawing.active)

    def _tab(self, name):
        tabs = self.window.command_tabs
        tabs.setCurrentIndex(next(index for index in range(tabs.count()) if tabs.tabText(index) == name))

    def test_leaving_the_create_tab_ends_drawing(self):
        self.window.draw_several.setChecked(True)
        self._view("perspective")
        self._tab("Create")
        self._button("Box")
        self._draw((-1, -1, 0), (1, 0.5, 0), (0, -60))
        self.assertTrue(self.window.shape_drawing.active)
        count = len(self.scene.objects)
        self._tab("Modify")
        self.assertFalse(self.window.shape_drawing.active)
        self.window.level_buttons["vertex"].click()
        self._click_a_corner()
        self.assertEqual(count, len(self.scene.objects))
        self.assertEqual([], self.errors)

    def _click_a_corner(self):
        box = self._new()
        low, high = object_bounds(self.scene, box.id)
        self._drag(self._at((low[0], low[1], high[2])), (0, 0))
        self.assertEqual("vertex", self.scene.selection_mode)
        self.assertEqual(1, len(self.scene.selected_vertex_indices))

    def test_choosing_a_level_frees_the_mouse_for_selecting(self):
        self._view("perspective")
        window = self.window
        window.shape_drawing.start("box")
        self._draw((-1, -1, 0), (1, 0.5, 0), (0, -60))
        self._tab("Modify")
        takers = {"drawing": (lambda: window.shape_drawing.start("box"), lambda: window.shape_drawing.active),
                  "measure": (lambda: window.measuring.set_on(True), lambda: window.measuring.on),
                  "pictures": (lambda: window.picture_tools.set_on(True), lambda: window.picture_tools.on),
                  "attach": (lambda: window.attach_tools.set_on(True), lambda: window.attach_tools.on),
                  "rotate view": (lambda: window.rotate_view_action.setChecked(True),
                                  window.rotate_view_action.isChecked)}
        for name, (start, on) in takers.items():
            for level in ("vertex", "object"):
                with self.subTest(tool=name, level=level):
                    window.set_edit_level("object")
                    start()
                    self.assertTrue(on())
                    window.level_buttons[level].click()
                    self.assertFalse(on())
                    if level == "vertex":
                        self._click_a_corner()
        self.assertEqual([], self.errors)

    def test_the_nexus_tab_ends_drawing(self):
        self.window.shape_drawing.start("box")
        self.window.show_nexus_tab()
        self.assertFalse(self.window.shape_drawing.active)

    def test_tools_for_parts_end_with_another_level_or_page(self):
        self._view("perspective")
        window = self.window
        window.shape_drawing.start("box")
        self._draw((-1, -1, 0), (1, 0.5, 0), (0, -60))
        for tool in ("cut", "swift", "create", "paint"):
            for name, leave in (("level", lambda: window.level_buttons["vertex"].click()),
                                ("same level", lambda: window.level_buttons["face"].click()),
                                ("page", lambda: self._tab("UV / Materials"))):
                with self.subTest(tool=tool, leave=name):
                    window.set_edit_level("face")
                    window.drag_tools.toggle(tool)
                    self.assertEqual(tool, window.drag_tools.tool)
                    leave()
                    self.assertIsNone(window.drag_tools.tool)
        self.assertEqual([], self.errors)

    def test_a_right_click_ends_attach_and_rotate_view(self):
        from PySide6.QtCore import Qt
        self._view("perspective")
        window = self.window
        window.shape_drawing.start("box")
        self._draw((-1, -1, 0), (1, 0.5, 0), (0, -60))
        window.shape_drawing.stop()
        with patch.object(window, "show_viewport_context_menu") as menu:
            window.attach_tools.set_on(True)
            self._drag((250, 200), (0, 0), button=Qt.MouseButton.RightButton)
            self.assertFalse(window.attach_tools.on)
            window.rotate_view_action.setChecked(True)
            self._drag((250, 200), (40, 0), button=Qt.MouseButton.RightButton)  # turning the view is no click
            self.assertTrue(window.rotate_view_action.isChecked())
            self._drag((250, 200), (0, 0), button=Qt.MouseButton.RightButton)
            self.assertFalse(window.rotate_view_action.isChecked())
            menu.assert_not_called()
            self._drag((250, 200), (0, 0), button=Qt.MouseButton.RightButton)
            menu.assert_called_once()

    def test_a_made_up_name_from_an_earlier_session_is_not_reused(self):
        self.window.draw_in_view.setChecked(False)
        for left_over, expected in (("Sphere_002", "Plane"), ("My floor", "My floor")):
            self.window.create_name.setText(left_over)
            self._button("Plane")
            self.assertEqual(expected, self._new().name)

    def test_size_handles_resize_once_and_keep_the_base(self):
        self.window.tool_row.size.click()
        handles = {item[0].key: item for item in self.window.shape_sizer.handles(self.canvas)}
        self.assertEqual({"width", "height"}, set(handles))  # depth points at the viewer in Front
        low = object_bounds(self.scene, self.box.id)[0][2]
        per_pixel = self.canvas.state.distance / 400
        self._drag(handles["height"][1], (0, -40))
        settings = self.scene.shape_settings(self.box.id)[1]
        self.assertAlmostEqual(2 + 40 * per_pixel, settings["height"])
        self.assertAlmostEqual(low, object_bounds(self.scene, self.box.id)[0][2])
        self.assertTrue(self.window.engine.undo())
        self.assertEqual(2.0, self.scene.shape_settings(self.box.id)[1]["height"])
        self.window.refresh_scene()
        spot = {item[0].key: item for item in self.window.shape_sizer.handles(self.canvas)}["width"][1]
        self._drag(spot, (30, 0), release=False)
        self.assertGreater(self.scene.shape_settings(self.box.id)[1]["width"], 2)
        self.canvas._edit_gizmos.cancel()
        self.assertEqual(2.0, self.scene.shape_settings(self.box.id)[1]["width"])

    def test_depth_grows_when_its_front_handle_is_pulled_outward(self):
        self._view("top")
        self.window.shape_sizer.toggle()
        spot = {item[0].key: item for item in self.window.shape_sizer.handles(self.canvas)}["depth"][1]
        self._drag(spot, (0, 20))  # down in Top is toward the front
        expected = 2 + 2 * 20 * self.canvas.state.distance / 400
        self.assertAlmostEqual(expected, self.scene.shape_settings(self.box.id)[1]["depth"])

    def test_panel_changes_size_and_segments_in_the_chosen_unit(self):
        panel = self.window.shape_panel
        self.window.units_combo.setCurrentIndex(self.window.units_combo.findData("cm"))
        self.assertAlmostEqual(200, panel.fields["width"][1].value())
        panel.fields["width"][1].setValue(300)
        panel.fields["height_segments"][1].setValue(3)
        settings = self.scene.shape_settings(self.box.id)[1]
        self.assertAlmostEqual(3.0, settings["width"])
        self.assertEqual(3, settings["height_segments"])
        self.scene.objects[self.box.id].mesh.vertices[0] = (9.0, 9.0, 9.0)
        self.scene.objects[self.box.id].mesh.vertices = list(self.scene.objects[self.box.id].mesh.vertices)
        self.window.refresh_scene()
        self.assertIn("edited by hand", panel.note.text())
        self.assertFalse(self.window.tool_row.size.isEnabled())

    def _copy_drag(self, answer, **kwargs):
        self.window._set_transform_tool("move") if self.window.transform_tool.currentData() == "select" else None
        handle = self.window._transform_gizmo(self.canvas)[1][0][0]
        with patch.object(self.window, "_ask_copies", return_value=answer) as ask:
            self._drag(handle, (40, 0), **kwargs)
            during = len(self.scene.objects)
            self.app.processEvents()
        return ask, during

    def test_new_shapes_have_buttons_names_and_sensible_first_sizes(self):
        self._view("perspective")
        for label, kind in (("Tube", "tube"), ("Pyramid", "pyramid"), ("Prism", "prism"), ("Wedge", "wedge"),
                            ("Rounded Box", "rounded_box")):
            with self.subTest(label):
                self._button(label)
                self.assertIn(label, self.window.statusBar().currentMessage())
                self._draw((-1, -1, 0), (1, 0.5, 0), (0, -60))
                obj = self._new()
                self.assertTrue(obj.name.startswith(label), obj.name)
                made, size = self.scene.shape_settings(obj.id)
                self.assertEqual(kind, made)
                self.assertAlmostEqual(0.0, object_bounds(self.scene, obj.id)[0][2])
                self.assertGreater(size["height"], 0.3)
                if kind == "tube":
                    self.assertAlmostEqual(0.8 * size["radius"], size["inner_radius"])
                if kind == "rounded_box":
                    self.assertAlmostEqual(0.1 * min(size[key] for key in ("width", "depth", "height")), size["rounding"])
        self.window.draw_in_view.setChecked(False)
        for label in ("Tube", "Pyramid", "Prism", "Wedge", "Rounded Box"):
            with self.subTest(label, drawn=False):
                self._button(label)
                low, high = map(np.array, object_bounds(self.scene, self._new().id))
                np.testing.assert_allclose(high - low, (2, 2, 2), atol=1e-9)
        self.assertEqual([], self.errors)

    def test_new_shapes_resize_by_their_own_handles(self):
        self._view("top")
        self.canvas.state.distance = 3.0
        for kind, key, direction in (("tube", "inner_radius", (0, 20)), ("prism", "ridge", (30, 0)),
                                     ("rounded_box", "rounding", (-15, 0))):
            with self.subTest(kind):
                item = self.window._run("create_shape", {"kind": kind, "name": kind, "settings": {}}).created_object_ids[0]
                self.scene.set_active(item)
                self.window.refresh_scene()
                self.window.shape_sizer.toggle()
                if not self.window.shape_sizer.on:
                    self.window.shape_sizer.toggle()
                before = self.scene.shape_settings(item)[1]
                spot = next(found[1] for found in self.window.shape_sizer.handles(self.canvas) if found[0].key == key)
                self._drag(spot, direction)
                after = self.scene.shape_settings(item)[1]
                self.assertGreater(after[key], before[key])
                self.assertEqual({name: value for name, value in before.items() if name != key},
                                 {name: value for name, value in after.items() if name != key})
                self.assertTrue(self.window.engine.undo())
                self.assertEqual(before, self.scene.shape_settings(item)[1])
                self.window.refresh_scene()
        self.assertEqual([], self.errors)

    def test_shift_drag_copies(self):
        from PySide6.QtCore import Qt
        start = self.box.position
        ask, _ = self._copy_drag((3, "Box"), modifiers=Qt.KeyboardModifier.ShiftModifier)
        ask.assert_called_once()
        self.assertEqual(4, len(self.scene.objects))
        self.assertEqual(start, self.scene.objects[self.box.id].position)
        step = 40 * self.canvas.state.distance / 400
        self.assertEqual([round(start[0] + step * n, 6) for n in (1, 2, 3)],
                         sorted(round(o.position[0], 6) for i, o in self.scene.objects.items() if i != self.box.id))
        self.assertTrue(self.window.engine.undo())
        self.assertEqual([self.box.id], list(self.scene.objects))

    def test_copy_button_shows_the_original_while_dragging_and_works_once(self):
        self.window.tool_row.copy.click()
        self.assertEqual("move", self.window.transform_tool.currentData())
        self.assertTrue(self.window._copy_next)
        _ask, during = self._copy_drag((1, "Table"), release=False)
        self.assertEqual(2, during)  # the stand-in at the old place
        self.window._cancel_transform_drag(self.canvas)
        self.assertEqual([self.box.id], list(self.scene.objects))
        from PySide6.QtCore import Qt
        self.canvas._drag_button = Qt.MouseButton.NoButton
        self._copy_drag((1, "Table"))
        self.assertFalse(self.window._copy_next or self.window.tool_row.copy.isChecked())
        self.assertEqual({"Box", "Table_001"}, {obj.name for obj in self.scene.objects.values()})
        self._copy_drag((1, "x"))  # an ordinary move again
        self.assertEqual(2, len(self.scene.objects))

    def test_cancelled_copy_changes_nothing(self):
        from PySide6.QtCore import Qt
        self._copy_drag(None, modifiers=Qt.KeyboardModifier.ShiftModifier)
        self.assertEqual([self.box.id], list(self.scene.objects))
        self.assertEqual((1.0, 0.0, 0.0), self.scene.objects[self.box.id].position)


if __name__ == "__main__":
    unittest.main()
