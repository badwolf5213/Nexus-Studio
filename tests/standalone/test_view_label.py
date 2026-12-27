# SPDX-License-Identifier: GPL-2.0-or-later
"""The name in the corner of a view opens the list of views, and the cube is a little smaller."""

from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPointF, QSettings, Qt
from PySide6.QtGui import QImage, QMouseEvent, QPainter
from PySide6.QtWidgets import QApplication, QMenu


class ViewLabelTests(unittest.TestCase):
    def setUp(self):
        from nexus_studio.qt_app import NexusMainWindow
        self.app = QApplication.instance() or QApplication([])
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        settings = QSettings(str(Path(folder.name) / "s.ini"), QSettings.Format.IniFormat)
        with patch("nexus_studio.qt_app.QSettings", return_value=settings):
            self.window = NexusMainWindow()
        self.window._confirm_discard = lambda: True
        self.canvas = next(c for c in self.window._canvases.values() if c.state.view_type == "top")
        self.canvas.resize(700, 420)
        self.label = self.canvas._view_label

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()

    def mouse(self, kind, point, button=Qt.MouseButton.LeftButton):
        held = button if kind == QEvent.Type.MouseButtonPress else Qt.MouseButton.NoButton
        return QMouseEvent(kind, point, self.canvas.mapToGlobal(point), button, held, Qt.KeyboardModifier.NoModifier)

    def click(self, point, button=Qt.MouseButton.LeftButton):
        with patch.object(QMenu, "popup") as popup:
            self.canvas.mousePressEvent(self.mouse(QEvent.Type.MouseButtonPress, point, button))
        return popup.called

    def test_a_click_on_the_name_opens_the_list(self):
        window, spot = self.window, self.label.rect().center()
        other = next(c for c in window._canvases.values() if c.state.view_type == "perspective")
        window.activate_viewport(other.state.viewport_id)
        for button in (Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton):
            self.assertTrue(self.click(spot, button))
            self.assertEqual(self.canvas.state.viewport_id, window.layout.active_viewport_id)
            self.assertEqual(Qt.MouseButton.NoButton, self.canvas._drag_button)  # nothing is dragged afterwards
        choices = {action.text(): action for action in self.label.menu.actions() if action.text()}
        self.assertEqual(["Perspective (P)", "Top (T)", "Bottom (B)", "Front (F)", "Back", "Left (L)", "Right",
                          "Maximize View (Alt+W)"], list(choices))
        self.assertTrue(all(not action.icon().isNull() for action in choices.values()))
        self.assertEqual(["Top (T)"], [name for name, action in choices.items() if action.isChecked()])
        window.activate_viewport(other.state.viewport_id)
        choices["Left (L)"].trigger()  # it changes its own view, whichever is active
        self.assertEqual(("left", "perspective"), (self.canvas.state.view_type, other.state.view_type))

    def test_maximize_and_back(self):
        self.click(self.label.rect().center())
        self.label.menu.actions()[-1].trigger()
        self.assertEqual(self.canvas.state.viewport_id, self.window.layout.maximized_viewport_id)
        back = self.label.build().actions()[-1]
        self.assertEqual("Show All Views (Alt+W)", back.text())
        back.trigger()
        self.assertIsNone(self.window.layout.maximized_viewport_id)

    def test_it_lights_up_only_under_the_mouse(self):
        self.canvas.setToolTip("Graphics note")
        self.canvas.mouseMoveEvent(self.mouse(QEvent.Type.MouseMove, self.label.rect().center(), Qt.MouseButton.NoButton))
        self.assertTrue(self.label.hover)
        self.assertIn("Click to choose", self.canvas.toolTip())
        self.canvas.mouseMoveEvent(self.mouse(QEvent.Type.MouseMove, QPointF(300, 200), Qt.MouseButton.NoButton))
        self.assertFalse(self.label.hover)
        self.assertEqual("Graphics note", self.canvas.toolTip())
        self.assertFalse(self.click(QPointF(300, 200)))
        with patch.object(self.window, "_viewer_morph_reference_preview", object()):
            self.assertFalse(self.label.available())

    def test_the_cube_is_smaller_and_every_name_fits(self):
        controls = self.canvas._view_controls
        self.assertAlmostEqual(22 * 0.85, controls.button_rect("up").width())
        for side in ("perspective", "top", "bottom", "front", "back", "left", "right"):
            self.canvas.state.view_type = side
            words = self.canvas.fontMetrics().horizontalAdvance(side.upper())
            self.assertGreater(self.label.rect().right() - 18, self.label.rect().left() + 8 + words)
            image = QImage(700, 420, QImage.Format.Format_RGB32)
            image.fill(0)
            painter = QPainter(image)
            self.label.draw(painter)
            controls.draw(painter)
            painter.end()
            self.assertNotEqual(0xff000000, image.pixel(10, 10))


if __name__ == "__main__":
    unittest.main()
