# SPDX-License-Identifier: GPL-2.0-or-later
"""Dark and light looks: color swaps, the switch button and the remembered choice."""
from __future__ import annotations

import importlib.util
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from nexus_studio import appearance


def brightness(color: str) -> float:
    return sum(int(color[index:index + 2], 16) for index in (1, 3, 5)) / 3


class AppearanceTests(unittest.TestCase):
    def test_every_light_icon_is_present(self):
        names = re.findall(r'url\("ICONS/([^"]+)"\)', appearance._LIGHT_CONTROLS)
        self.assertTrue(names)
        for name in names:
            self.assertTrue((Path(appearance._ICONS) / name).is_file(), name)

    def test_view_colors_change_only_in_light_mode(self):
        self.assertEqual((27, 33, 43), appearance.view_color((27, 33, 43), False))
        self.assertGreater(min(appearance.view_color((27, 33, 43), True)), 200)
        # The clearance scale keeps its meaning in both looks.
        self.assertEqual((224, 45, 38), appearance.view_color((224, 45, 38), True))


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "standalone Qt dependencies are not installed")
class AppearanceWindowTests(unittest.TestCase):
    def setUp(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        self.app = QApplication.instance() or QApplication([])
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def window(self):
        from PySide6.QtCore import QSettings
        from nexus_studio.qt_app import NexusMainWindow

        settings = QSettings(os.path.join(self.folder.name, "look.ini"), QSettings.Format.IniFormat)
        with patch("nexus_studio.qt_app.QSettings", return_value=settings):
            window = NexusMainWindow()
        window._confirm_discard = lambda: True
        self.addCleanup(window.close)
        return window

    def test_every_style_color_has_a_light_counterpart(self):
        from nexus_studio.panel_widgets import _STYLE

        self.assertTrue(appearance.style_sheet(_STYLE, False).startswith(_STYLE))
        light = appearance.style_sheet(_STYLE, True)
        self.assertNotIn("#111820", light)
        background, text = re.search(
            r"QMainWindow, QWidget \{ background: (#\w+); color: (#\w+)", light).groups()
        self.assertGreater(brightness(background), 225)
        self.assertLess(brightness(text), 70)

    def test_button_switches_looks_and_the_choice_is_remembered(self):
        window = self.window()
        self.assertFalse(window.light_mode)
        self.assertIn(window.appearance_action, window.quick_access_toolbar.actions())
        self.assertEqual("Light Mode", window.appearance_action.text())
        dark = window.styleSheet()
        window.appearance_action.trigger()
        self.assertTrue(window.light_mode)
        self.assertEqual("Dark Mode", window.appearance_action.text())
        self.assertNotEqual(dark, window.styleSheet())
        self.assertFalse(window.dirty)

        reopened = self.window()
        self.assertTrue(reopened.light_mode)
        self.assertEqual("Dark Mode", reopened.appearance_action.text())
        reopened.appearance_action.trigger()
        self.assertEqual(dark, reopened.styleSheet())
        self.assertFalse(self.window().light_mode)

    def test_an_unknown_saved_look_falls_back_to_dark(self):
        from PySide6.QtCore import QSettings

        settings = QSettings(os.path.join(self.folder.name, "look.ini"), QSettings.Format.IniFormat)
        settings.setValue("standalone/appearance", "sepia")
        settings.sync()
        self.assertFalse(self.window().light_mode)


if __name__ == "__main__":
    unittest.main()
