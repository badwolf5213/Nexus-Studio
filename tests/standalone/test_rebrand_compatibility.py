# SPDX-License-Identifier: GPL-2.0-or-later
"""Nexus Studio product-rename compatibility and user-data migration tests."""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

from nexus_studio.preferences import Preferences
from nexus_studio.project_format import load_project, save_project
from nexus_studio.scene import Scene
from nexus_studio.user_data_migration import copy_missing_settings, copy_missing_user_files


class ProductRenameCompatibilityTests(unittest.TestCase):
    def test_preference_migration_preserves_new_values(self):
        class Settings:
            def __init__(self, values=None):
                self.values = dict(values or {})

            def allKeys(self):
                return list(self.values)

            def contains(self, key):
                return key in self.values

            def value(self, key):
                return self.values[key]

            def setValue(self, key, value):
                self.values[key] = value

            def sync(self):
                pass

        old = Settings({"display/unit": "cm", "recent": ["old.nexus"]})
        new = Settings({"display/unit": "m"})
        self.assertEqual(1, copy_missing_settings(old, new))
        self.assertEqual("m", new.value("display/unit"))
        self.assertEqual(["old.nexus"], new.value("recent"))
        self.assertEqual("cm", old.value("display/unit"))

    def test_former_default_3d_text_is_renamed_once(self):
        class Backend(dict):
            def value(self, key, default=None):
                return self.get(key, default)

            def setValue(self, key, value):
                self[key] = value

            def sync(self):
                pass

        key = "standalone/last_used_controls"

        def saved(text):
            return json.dumps({"text/content": text, "create/name": "Aurora Nexus"})

        backend = Backend({"standalone/preferences_schema": 3, key: saved("Aurora Nexus")})
        Preferences(backend)
        self.assertEqual(
            {"text/content": "Nexus Studio", "create/name": "Aurora Nexus"}, json.loads(backend[key]))
        # Text typed after the migration belongs to the user, even the old name.
        backend[key] = saved("Aurora Nexus")
        Preferences(backend)
        self.assertEqual("Aurora Nexus", json.loads(backend[key])["text/content"])

        for untouched in (saved("My sign"), "not json", "[]"):
            backend = Backend({"standalone/preferences_schema": 3, key: untouched})
            Preferences(backend)
            self.assertEqual(untouched, backend[key])

    def test_legacy_nexus_project_format_remains_openable(self):
        scene = Scene()
        scene.add_box("Legacy project", (1.0, 2.0, 3.0))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "legacy.nexus"
            save_project(path, name="Legacy project", scene=scene.to_dict())
            replacement = path.with_suffix(".tmp")
            with zipfile.ZipFile(path, "r") as source, zipfile.ZipFile(replacement, "w") as target:
                for name in source.namelist():
                    data = source.read(name)
                    if name == "manifest.json":
                        manifest = json.loads(data)
                        manifest["format"] = "aurora-nexus-project"
                        data = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
                    target.writestr(name, data)
            replacement.replace(path)
            project = load_project(path)
            self.assertEqual("Legacy project", project.name)
            self.assertEqual("Legacy project", project.scene["objects"][0]["name"])

    def test_user_file_migration_copies_only_missing_regular_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            old = root / "Aurora Nexus"
            new = root / "Nexus Studio"
            (old / "AutoRecovery").mkdir(parents=True)
            (old / "AutoRecovery" / "snapshot.nexus").write_bytes(b"old recovery")
            (old / "prefs.ini").write_text("old settings", encoding="utf-8")
            (new).mkdir()
            (new / "prefs.ini").write_text("new settings", encoding="utf-8")

            copied = copy_missing_user_files(old, new)

            self.assertEqual(1, copied)
            self.assertEqual(b"old recovery", (new / "AutoRecovery" / "snapshot.nexus").read_bytes())
            self.assertEqual("new settings", (new / "prefs.ini").read_text(encoding="utf-8"))
            self.assertEqual("old settings", (old / "prefs.ini").read_text(encoding="utf-8"))


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "standalone Qt dependencies are not installed")
class SplashScreenTests(unittest.TestCase):
    SCRIPT = """
import sys, time
from unittest.mock import patch
from PySide6.QtCore import QStandardPaths, QTimer
from PySide6.QtWidgets import QApplication, QMainWindow
QStandardPaths.setTestModeEnabled(True)
import nexus_studio.qt_app as app
events = {}

class Splash(app.StartupSplash):
    def closeEvent(self, event):
        events["closed"] = time.monotonic()
        super().closeEvent(event)
        QTimer.singleShot(0, QApplication.quit)

class Window(QMainWindow):
    updates = type("Updates", (), {"start": staticmethod(lambda: None)})

    def __init__(self, report):
        super().__init__()
        report("Halfway", 0.5)

    def showEvent(self, event):
        events["opened"] = time.monotonic()
        super().showEvent(event)

with patch.object(app, "StartupSplash", Splash), patch.object(app, "NexusMainWindow", Window), \\
        patch.object(app, "copy_missing_user_files"), patch.object(app, "install_exception_logging"):
    app.main(["nexus"])
print(events["closed"] - events["opened"])
"""

    def test_splash_stays_three_seconds_after_the_window_opens(self):
        environment = dict(os.environ, QT_QPA_PLATFORM="offscreen")
        result = subprocess.run(
            [sys.executable, "-c", self.SCRIPT], cwd=Path(__file__).resolve().parents[2],
            env=environment, capture_output=True, text=True, timeout=60)
        self.assertEqual(0, result.returncode, result.stderr)
        seconds = float(result.stdout.strip().splitlines()[-1])
        self.assertGreaterEqual(seconds, 2.9)
        self.assertLess(seconds, 6.0)

    QUESTION_SCRIPT = """
import time
from unittest.mock import patch
from PySide6.QtCore import QStandardPaths, QTimer
from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox, QSplashScreen
QStandardPaths.setTestModeEnabled(True)
import nexus_studio.qt_app as app
seen = {}

def answer():
    box = QApplication.activeModalWidget()
    seen["splash_hidden"] = not any(
        w.isVisible() for w in QApplication.topLevelWidgets() if isinstance(w, QSplashScreen))
    box.accept()

class Window(QMainWindow):
    updates = type("Updates", (), {"start": staticmethod(lambda: None)})

    def __init__(self, report):
        super().__init__()
        QTimer.singleShot(1000, answer)
        QMessageBox.warning(self, "Nexus Studio", "A question during startup")

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(500, self.finish)

    def finish(self):
        seen["window_open"] = self.isVisible()
        QApplication.quit()

with patch.object(app, "NexusMainWindow", Window), \\
        patch.object(app, "copy_missing_user_files"), patch.object(app, "install_exception_logging"):
    app.main(["nexus"])
print(seen)
"""

    def test_splash_steps_aside_for_a_question_during_startup(self):
        environment = dict(os.environ, QT_QPA_PLATFORM="offscreen")
        result = subprocess.run(
            [sys.executable, "-c", self.QUESTION_SCRIPT], cwd=Path(__file__).resolve().parents[2],
            env=environment, capture_output=True, text=True, timeout=60)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual("{'splash_hidden': True, 'window_open': True}",
                         result.stdout.strip().splitlines()[-1])

    def test_splash_says_what_is_loading_and_the_bar_only_goes_forward(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        import tempfile
        from unittest.mock import patch
        from PySide6.QtCore import QSettings
        from PySide6.QtGui import QPixmap
        from PySide6.QtWidgets import QApplication
        from nexus_studio.qt_app import NexusMainWindow
        from nexus_studio.splash import SIZE, StartupSplash

        application = QApplication.instance() or QApplication([])
        logo = QPixmap(400, 150)
        logo.fill("#38c5b3")
        splash = StartupSplash(logo, "0.1.0.abcdef12")
        self.addCleanup(splash.close)
        splash.show()
        application.processEvents()
        empty, seen = splash.grab().toImage(), []

        def report(what, done):
            splash.step(what, done)
            seen.append((what, done))
        with tempfile.TemporaryDirectory() as folder:
            settings = QSettings(os.path.join(folder, "s.ini"), QSettings.Format.IniFormat)
            with patch("nexus_studio.qt_app.QSettings", return_value=settings):
                window = NexusMainWindow(report=report)
            window._confirm_discard = lambda: True
            window.close()
        parts = [done for _what, done in seen]
        self.assertEqual(sorted(set(parts)), parts)
        self.assertTrue(0.0 < parts[0] and parts[-1] < 1.0)
        self.assertIn("Building the Avatar tab", [what for what, _done in seen])
        self.assertEqual((SIZE, "Restoring your last layout"),
                         ((splash.pixmap().width(), splash.pixmap().height()), splash.activity))
        self.assertNotEqual(empty, splash.grab().toImage())
        splash.step("Back", 0.1)
        self.assertEqual(parts[-1], splash.done)
        splash.step("Everything is loaded", 2.0, "Ready")
        self.assertEqual((1.0, "Ready"), (splash.done, splash.headline))


if __name__ == "__main__":
    unittest.main()
