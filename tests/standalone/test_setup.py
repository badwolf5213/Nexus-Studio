# SPDX-License-Identifier: GPL-2.0-or-later
"""Nexus in Program Files: its updates through Setup, the work folders, and projects opened by double-click."""

import hashlib
import os
from pathlib import Path
import re
import tempfile
import threading
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from nexus_studio import qt_app, setup_update, updates, work_folders  # noqa: E402
from nexus_studio.updates import UpdateError  # noqa: E402
from tests.standalone import test_updates  # noqa: E402
from tests.standalone.test_updates import PUBLIC, _MainWindow, wait  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


class Settings(dict):
    def value(self, key, default=None):
        return self.get(key, default)

    setValue = dict.__setitem__


class SetupCase(test_updates._Case):
    def setUp(self):
        super().setUp()
        (self.install / setup_update.UNINSTALLER).write_text("x")
        self.place = self.folder / "Local" / "Updates"
        patcher = patch.object(setup_update, "home", lambda: self.place)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.setup = b"the new setup" * 1000
        path = "artifacts/v9.0.0/Setup.exe"
        self.server.files[f"/nexus/{path}"] = self.setup
        self.releases[-1]["artifacts"].append({
            "os": "windows", "architecture": "x86_64", "package_type": "setup", "path": path,
            "size": len(self.setup), "sha256": hashlib.sha256(self.setup).hexdigest()})
        self.sign()


class SetupUpdateTests(SetupCase):
    def _release(self):
        return updates.check("0.1.115", [self.address], [PUBLIC], package="setup")

    def _prepare(self, release=None):
        return setup_update.prepare(release or self._release(), self.place, lambda *_: None, threading.Event())

    def test_the_setup_is_downloaded_checked_and_found_again(self):
        self.assertTrue(setup_update.by_setup(self.install))
        self.assertFalse(setup_update.by_setup(None))
        release = self._release()
        self.assertTrue(release.address.endswith("Setup.exe"))
        work = self._prepare(release)
        self.assertEqual(self.setup, (work / setup_update.SETUP).read_bytes())
        self.assertEqual(work, setup_update.find_prepared(release, self.place))
        (work / setup_update.SETUP).write_bytes(b"changed")
        self.assertIsNone(setup_update.find_prepared(release, self.place))
        with patch.object(setup_update.subprocess, "Popen") as run, self.assertRaises(OSError):
            setup_update.start(work, release)
        run.assert_not_called()
        setup_update.tidy(self.place)
        self.assertEqual([], list(self.place.iterdir()))

    def test_a_damaged_setup_leaves_nothing_behind(self):
        release = self._release()
        self.server.files["/nexus/artifacts/v9.0.0/Setup.exe"] = b"x" * len(self.setup)
        with self.assertRaisesRegex(UpdateError, "damaged"):
            self._prepare(release)
        self.assertEqual([], list(self.place.iterdir()))

    def test_an_old_nexus_does_not_see_the_setup(self):
        self.assertTrue(self.check().address.endswith("Nexus.zip"))

    def test_the_setup_script_and_nexus_agree(self):
        script = (ROOT / "build_files" / "standalone" / "nexus-setup.iss").read_text(encoding="utf-8")
        for word in ("param:NEXUSUPDATE|", "'ready'", "'go'", "'stop'", f"'{updates.NOTE}'"):
            self.assertIn(word, script)
        self.assertIn(qt_app_id(), script)


def qt_app_id():
    return re.search(r'"(NexusSystems\.[A-Za-z]+)"', Path(qt_app.__file__).read_text(encoding="utf-8"))[1]


class SetupWindowTests(SetupCase):
    make, labels, press, shown = (getattr(test_updates.WindowTests, name) for name in ("make", "labels", "press", "shown"))

    def setUp(self):
        super().setUp()
        self.app = QApplication.instance() or QApplication([])
        self.window = _MainWindow()
        self.window.show()
        self.addCleanup(self.window.deleteLater)
        self.updates = self.make()

    def test_setup_makes_the_change_and_a_no_keeps_nexus(self):
        self.updates.start()
        wait(self.shown)
        self.press("Update")
        wait(lambda: self.updates.state == "ready")
        self.assertIn("Choose Yes", self.updates.dialog.text.text())
        with patch.object(setup_update.subprocess, "Popen") as run, patch.object(QApplication, "quit") as leave:
            run.return_value.poll.return_value = 1  # "No" in the question of Windows
            self.press("Restart and Update")
            wait(lambda: self.updates.state == "error")
            self.assertIn("did not get permission", self.updates.dialog.text.text())
            self.assertTrue(self.window.isVisible())
            self.updates.look_now()
            wait(lambda: self.updates.state == "ready")
            run.return_value.poll.return_value = None
            self.press("Restart and Update")
            command = run.call_args.args[0]
            self.assertEqual([str(self.updates.work / setup_update.SETUP), "/SILENT"], command[:2])
            self.assertEqual(f"/NEXUSUPDATE={self.updates.work}", command[-1])
            (self.updates.work / "ready").touch()
            wait(lambda: leave.called)
            self.assertTrue((self.updates.work / "go").exists())


class WorkFolderTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "Documents" / "Nexus Studio"
        patcher = patch.object(work_folders, "root", lambda: self.root)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_they_are_made_once(self):
        self.assertTrue(work_folders.make())
        self.assertEqual(set(work_folders.FOLDERS), {item.name for item in self.root.iterdir() if item.is_dir()})
        (self.root / "Avatars").rmdir()
        self.assertFalse(work_folders.make())  # the user did not want it
        self.assertFalse((self.root / "Avatars").exists())

    def test_file_windows_start_there_and_remember(self):
        settings = Settings()
        self.assertEqual("a.png", work_folders.start(settings, "Pictures", "a.png"))  # no folders yet
        work_folders.make()
        self.assertEqual(str(self.root / "Pictures" / "a.png"), work_folders.start(settings, "Pictures", "a.png"))
        work_folders.used(settings, "Pictures", "")
        other = self.root.parent / "Mine"
        other.mkdir()
        work_folders.used(settings, "Pictures", other / "b.png")
        self.assertEqual(str(other), work_folders.start(settings, "Pictures"))
        self.assertEqual(str(self.root / "Import"), work_folders.start(settings, "Import"))
        other.rmdir()
        self.assertEqual(str(self.root / "Pictures"), work_folders.start(settings, "Pictures"))

    def test_a_double_clicked_project(self):
        self.assertEqual(Path("C:/My Work/House.NEXUS"), qt_app._project_argument(["nexus", "C:/My Work/House.NEXUS"]))
        for arguments in (["nexus"], ["nexus", "--install"], ["nexus", "a.dae"], ["nexus", "a.nexus", "b.nexus"]):
            self.assertIsNone(qt_app._project_argument(arguments))


if __name__ == "__main__":
    unittest.main()
