# SPDX-License-Identifier: GPL-2.0-or-later
"""The top row: icons with names in their tips, and the view buttons that now live there."""
from __future__ import annotations

import importlib.util
import os
import tempfile
import unittest
from unittest.mock import patch


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "standalone Qt dependencies are not installed")
class ToolbarIconTests(unittest.TestCase):
    def setUp(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QApplication
        from nexus_studio.qt_app import NexusMainWindow

        self.app = QApplication.instance() or QApplication([])
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        settings = QSettings(os.path.join(folder.name, "icons.ini"), QSettings.Format.IniFormat)
        with patch("nexus_studio.qt_app.QSettings", return_value=settings):
            self.window = NexusMainWindow()
        self.window._confirm_discard = lambda: True
        self.addCleanup(self.window.close)
        self.bar = self.window.quick_access_toolbar
        self.actions = {action.text(): action for action in self.bar.actions() if action.text()}

    def test_every_button_is_an_icon_with_its_name_in_the_tip(self):
        from PySide6.QtCore import Qt

        self.assertEqual(Qt.ToolButtonStyle.ToolButtonIconOnly, self.bar.toolButtonStyle())
        self.assertEqual(14, len(self.actions))
        for look in (False, True):
            self.window.set_light_mode(look)
            for action in self.actions.values():
                with self.subTest(action.text(), light=look):
                    self.assertFalse(action.icon().isNull())
                    self.assertEqual(action.text(), action.toolTip().splitlines()[0])
                    self.assertFalse(action.isIconVisibleInMenu())
        self.assertFalse(self.window.display_menu_button.icon().isNull())
        self.assertTrue(self.window.display_menu_button.toolTip().startswith("Display\n"))

    def test_all_icons_differ_and_follow_the_look(self):
        from PySide6.QtCore import QSize
        from nexus_studio.toolbar_icons import _DRAWINGS, toolbar_icon

        def picture(name, light):
            image = toolbar_icon(name, light).pixmap(QSize(20, 20)).toImage()
            return bytes(image.constBits())

        dark = {name: picture(name, False) for name in _DRAWINGS}
        self.assertEqual(len(dark), len(set(dark.values())))
        for name in _DRAWINGS:
            self.assertTrue(any(dark[name]), name)
            self.assertNotEqual(dark[name], picture(name, True), name)

    def test_one_views_button_has_the_layouts_and_the_sides(self):
        window, layout, button = self.window, self.window.layout, self.window.views_button
        choices = {action.text(): action for action in button.menu().actions() if action.text()}
        self.assertEqual(["Single", "2 Views", "3 Views", "Quad", "Maximize Active", "Perspective (P)", "Top (T)",
                          "Bottom (B)", "Front (F)", "Back", "Left (L)", "Right"], list(choices))
        self.assertTrue(all(not action.icon().isNull() and action.isIconVisibleInMenu() for action in choices.values()))

        def ticked():
            button.menu().aboutToShow.emit()
            return [name for name, action in choices.items() if action.isChecked()]

        for name, count in (("Single", 1), ("2 Views", 2), ("3 Views", 3), ("Quad", 4)):
            choices[name].trigger()
            self.assertEqual(count, len(layout.visible_viewport_ids))
            self.assertEqual(name, ticked()[0])
        choices["Top (T)"].trigger()
        active = next(state for state in layout.viewports if state.viewport_id == layout.active_viewport_id)
        self.assertEqual("top", active.view_type)
        self.assertEqual(["Quad", "Top (T)"], ticked())
        choices["Top (T)"].trigger()  # again: it stays
        self.assertEqual(["Quad", "Top (T)"], ticked())
        window._view_keys["F"].activated.emit()
        self.assertEqual(["Quad", "Front (F)"], ticked())
        choices["Maximize Active"].trigger()
        self.assertIsNotNone(layout.maximized_viewport_id)
        self.assertEqual(["Quad", "Maximize Active", "Front (F)"], ticked())
        choices["Maximize Active"].trigger()
        self.assertEqual(4, len(layout.visible_viewport_ids))
        self.assertEqual(["Quad", "Front (F)"], ticked())
        self.assertTrue(window.active_view_combo.isHidden())
        for control in (window.units_combo, window.shading, button):
            self.assertIs(self.bar, control.parent())
            self.assertTrue(control.toolTip())

    def test_only_the_tool_row_is_left_above_the_views(self):
        layout = self.window.centralWidget().layout()
        self.assertEqual([self.window.tool_row, self.window.viewport_grid_host],
                         [layout.itemAt(index).widget() for index in range(layout.count())])


if __name__ == "__main__":
    unittest.main()
