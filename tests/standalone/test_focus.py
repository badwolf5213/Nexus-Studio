# SPDX-License-Identifier: GPL-2.0-or-later
"""Focus on the selection or the scene, turn around what is selected, and isolate it."""
from __future__ import annotations

import importlib.util
import itertools
import os
import tempfile
import unittest
from unittest.mock import patch

from nexus_studio.scene import Scene, SceneError
from nexus_studio.viewport_render import object_bounds, project_world_point, scene_bounds


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "standalone Qt dependencies are not installed")
class FocusTests(unittest.TestCase):
    def setUp(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QApplication
        from nexus_studio.qt_app import NexusMainWindow

        self.app = QApplication.instance() or QApplication([])
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        settings = QSettings(os.path.join(folder.name, "focus.ini"), QSettings.Format.IniFormat)
        with patch("nexus_studio.qt_app.QSettings", return_value=settings):
            self.window = NexusMainWindow()
        self.window._confirm_discard = lambda: True
        self.addCleanup(self.window.close)
        self.errors = []
        self.window.report_error = self.errors.append

        self.near, self.far, self.long = (self._box(name, size, place) for name, size, place in (
            ("Near", (1, 1, 1), (0, 0, 0)), ("Far", (1, 1, 1), (60, 20, 3)), ("Long", (30, 1, 1), (0, -40, 0))))
        for canvas in self.window._canvases.values():
            canvas.resize(500, 400)
        self.canvas = next(c for c in self.window._canvases.values() if c.state.view_type == "perspective")
        self.window.activate_viewport(self.canvas.state.viewport_id)
        self._select()

    def _box(self, name, size, place):
        made = self.window._run("create_box", {"name": name, "dimensions": tuple(map(float, size))}).created_object_ids[0]
        self.window.scene.objects[made].position = tuple(map(float, place))
        return made

    def _select(self, *ids):
        self.window.scene.set_object_selection(list(ids), ids[-1] if ids else None)
        self.window.refresh_scene()

    def _spot(self, point, canvas=None):
        found = project_world_point((canvas or self.canvas).state, 500, 400, point)
        return found[0] if found else None

    def _fits(self, bounds, canvas=None):
        return all(spot is not None and 0 <= spot[0] <= 500 and 0 <= spot[1] <= 400
                   for spot in (self._spot(corner, canvas) for corner in itertools.product(*zip(*bounds))))

    def _choose(self, label):
        next(a for a in self.window.focus_button.menu().actions() if a.text() == label).trigger()

    def _turn(self):
        from PySide6.QtCore import QEvent, QPointF, Qt
        from PySide6.QtGui import QMouseEvent
        right, none = Qt.MouseButton.RightButton, Qt.MouseButton.NoButton
        for kind, handler, x, which, held in (
                (QEvent.Type.MouseButtonPress, self.canvas.mousePressEvent, 250, right, right),
                (QEvent.Type.MouseMove, self.canvas.mouseMoveEvent, 290, none, right),
                (QEvent.Type.MouseButtonRelease, self.canvas.mouseReleaseEvent, 290, right, none)):
            handler(QMouseEvent(kind, QPointF(x, 215), QPointF(x, 215), which, held, Qt.KeyboardModifier.NoModifier))

    def test_a_click_focuses_on_the_selection_and_without_one_on_the_scene(self):
        others = {c: c.state.to_dict() for c in self.window._canvases.values() if c is not self.canvas}
        for item in (self.far, self.long, self.near):
            self._select(item)
            self.window.focus_button.click()
            self.assertTrue(self._fits(object_bounds(self.window.scene, item)))
            for found, wanted in zip(self.canvas.state.target, self.window.scene.objects[item].position):
                self.assertAlmostEqual(wanted, found)
        self.assertFalse(self._fits(scene_bounds(self.window.scene)))
        self._select()
        self.window.focus_button.click()
        self.assertTrue(self._fits(scene_bounds(self.window.scene)))
        self.assertEqual(others, {c: c.state.to_dict() for c in others})
        self.assertEqual([], self.errors)

    def test_the_list_reaches_every_view(self):
        self.assertEqual(["Selected", "Whole Scene", "Selected in All Views", "Whole Scene in All Views"],
                         [a.text() for a in self.window.focus_button.menu().actions() if a.text()])
        self._select(self.far)
        for label, bounds in (("Whole Scene in All Views", scene_bounds(self.window.scene)),
                              ("Selected in All Views", object_bounds(self.window.scene, self.far))):
            self._choose(label)
            for canvas in self.window._canvases.values():
                self.assertTrue(self._fits(bounds, canvas), (label, canvas.state.view_type))
        self._choose("Whole Scene")
        self.assertTrue(self._fits(scene_bounds(self.window.scene)))
        self._select()
        before = self.canvas.state.to_dict()
        self._choose("Selected")
        self.assertEqual(before, self.canvas.state.to_dict())
        self.assertIn("Select something", self.window.statusBar().currentMessage())

    def test_a_narrow_view_still_shows_it_all(self):
        self.canvas.resize(150, 400)
        self._select(self.long)
        self.window.frame_selected()
        for corner in itertools.product(*zip(*object_bounds(self.window.scene, self.long))):
            (x, y), _depth = project_world_point(self.canvas.state, 150, 400, corner)
            self.assertTrue(0 <= x <= 150 and 0 <= y <= 400)

    def test_selected_parts_are_the_focus_and_the_middle_of_the_turn(self):
        self._select(self.far)
        self.window.scene.set_component_selection(self.far, "vertex", [0])
        corner = tuple(self.window.scene.objects[self.far].mesh.vertices[0][i] + (60, 20, 3)[i] for i in range(3))
        self.window.refresh_scene()
        self.window.frame_selected()
        for wanted, found in zip(corner, self.canvas.state.target):
            self.assertAlmostEqual(wanted, found)
        self.assertLess(self.canvas.state.distance, 1.0)
        for wanted, found in zip(corner, self.window.orbit_pivot(self.canvas)):
            self.assertAlmostEqual(wanted, found)
        self.window.scene.set_component_selection(self.far, "vertex", [])
        self.assertEqual((60.0, 20.0, 3.0), self.window.orbit_pivot(self.canvas))

    def test_the_view_turns_around_the_selected_object_wherever_it_is(self):
        self._select(self.near)
        self.window.frame_selected()
        for item, message in ((self.near, False), (self.far, True), (self.long, True)):
            self._select(item)
            self.window.statusBar().clearMessage()
            place = self.window.scene.objects[item].position
            self.assertEqual(place, self.window.orbit_pivot(self.canvas))
            self.assertEqual(message, "out of sight" in self.window.statusBar().currentMessage())
            angles, before = self.canvas.state.orbit_degrees, self._spot(place)
            self._turn()
            self.assertNotEqual(angles, self.canvas.state.orbit_degrees)
            after = self._spot(place)
            self.assertEqual(before is None, after is None)
            for wanted, found in zip(before or (), after or ()):
                self.assertAlmostEqual(wanted, found, places=2)

    def test_isolate_shows_the_selection_and_brings_back_what_was_there(self):
        window, action = self.window, self.window.isolate_action
        shown = lambda: {name for name, item in (("near", self.near), ("far", self.far), ("long", self.long))
                         if not window.scene.objects[item].hidden}
        action.trigger()
        self.assertFalse(action.isChecked())
        self.assertIn("Select what", window.statusBar().currentMessage())
        window._run("set_objects_hidden", {"object_ids": [self.long], "hidden": True})
        self._select(self.far)
        action.trigger()
        self.assertEqual(({"far"}, True), (shown(), action.isChecked()))
        self.assertTrue(self._fits(object_bounds(window.scene, self.far)))
        self.assertIn("End Isolate", [a.text() for a in window.object_context_menu(self.far).actions()])
        self.assertEqual(window.scene.to_dict(), Scene.from_dict(window.scene.to_dict()).to_dict())
        self.assertEqual([self.long], Scene.from_dict(window.scene.to_dict()).isolated)
        action.trigger()
        self.assertEqual(({"near", "far"}, False), (shown(), action.isChecked()))
        self.assertNotIn("isolated", window.scene.to_dict())
        window.undo()
        self.assertEqual(({"far"}, True), (shown(), action.isChecked()))
        window.undo()
        self.assertEqual(({"near", "far"}, False), (shown(), action.isChecked()))
        self._select(self.near)
        action.trigger()
        window._run("unhide_all", {})
        self.assertEqual(({"near", "far", "long"}, False), (shown(), action.isChecked()))
        self.assertEqual([], self.errors)

    def test_right_click_focuses_and_selects(self):
        self._select(self.near)
        menu = self.window.object_context_menu(self.far)
        next(a for a in menu.actions() if a.text() == "Focus on This Object").trigger()
        self.assertEqual([self.far], list(self.window.scene.selected_object_ids))
        self.assertTrue(self._fits(object_bounds(self.window.scene, self.far)))

    def test_a_broken_isolated_list_is_refused(self):
        with self.assertRaises(SceneError):
            Scene.from_dict({**self.window.scene.to_dict(), "isolated": "Near"})


if __name__ == "__main__":
    unittest.main()
