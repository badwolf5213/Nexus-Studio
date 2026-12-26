# SPDX-License-Identifier: GPL-2.0-or-later
"""Numbered saves, autosaves in a second place, and saving to a network that may not answer."""
from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication, QFileDialog, QProgressDialog  # noqa: E402

import nexus_studio.qt_app as app  # noqa: E402
from nexus_studio import saving, saving_tools  # noqa: E402
from nexus_studio.auto_recovery import AutoRecoveryStore  # noqa: E402
from nexus_studio.project_format import load_project, save_project  # noqa: E402
from nexus_studio.scene import Scene  # noqa: E402


class _Folder(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.server = self.folder / "server"
        self.server.mkdir()

    def pretend_network(self):
        """Everything in ``server`` counts as another computer."""
        patcher = patch.object(saving, "on_network", lambda path: Path(path).is_relative_to(self.server))
        patcher.start()
        self.addCleanup(patcher.stop)


class PlaceTests(_Folder):
    def test_the_next_number_is_never_used_already(self):
        def after(name, *others):
            for old in self.server.iterdir():
                old.unlink()
            for other in others:
                (self.server / other).touch()
            return saving.next_number(self.server / name).name
        self.assertEqual("House01.nexus", after("House.nexus", "House.nexus"))
        self.assertEqual("House02.nexus", after("House01.nexus", "House01.nexus"))
        self.assertEqual("House08.nexus", after("House01.nexus", "house07.NEXUS", "House09.txt", "Houseboat12.nexus"))
        self.assertEqual("House100.nexus", after("House99.nexus", "House99.nexus"))
        self.assertEqual("House02.nexus", after("House01.nexus", "House20261226.nexus"))
        self.assertEqual("House 010.nexus", after("House 009.nexus"))
        self.assertEqual("a+b(1)01.nexus", after("a+b(1).nexus"))

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_network_places_are_recognized_without_asking_them(self):
        start = time.monotonic()
        dead = Path(r"\\nexus-test.invalid\models\House.nexus")
        self.assertTrue(saving.on_network(dead))
        self.assertTrue(saving.on_network(Path("\\\\?\\UNC\\server\\share\\x")))
        self.assertFalse(saving.on_network(self.folder))
        self.assertFalse(saving.on_network(Path("\\\\?\\" + str(self.folder))))
        self.assertEqual(dead, saving.full_path(dead))
        self.assertLess(time.monotonic() - start, 1)

    def test_a_place_that_does_not_answer_is_given_up(self):
        self.pretend_network()
        release = threading.Event()
        self.addCleanup(release.set)
        with patch.object(saving.os.path, "isdir", lambda _path: release.wait(20)):
            start = time.monotonic()
            self.assertFalse(saving.folder_is_there(self.server, 0.2))
            self.assertLess(time.monotonic() - start, 5)
        self.assertTrue(saving.folder_is_there(self.server))

    def test_a_copy_arrives_whole_or_not_at_all(self):
        source, target = self.folder / "a.nexus", self.server / "b.nexus"
        source.write_bytes(b"new" * 999)
        target.write_bytes(b"old")
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(saving.Stopped):
            saving.put(source, target, cancel)
        with patch.object(saving, "_checksum", side_effect=("1", "2")), self.assertRaises(OSError):
            saving.put(source, target)
        with patch.object(saving.os, "replace", side_effect=PermissionError), self.assertRaises(PermissionError):
            saving.put(source, target)
        self.assertEqual((b"old", ["b.nexus"]), (target.read_bytes(), os.listdir(self.server)))
        saving.put(source, target)
        self.assertEqual((source.read_bytes(), ["b.nexus"]), (target.read_bytes(), os.listdir(self.server)))


@unittest.skipUnless(sys.platform == "win32", "The window is only made on Windows")
class WindowTests(_Folder):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        super().setUp()
        self.pretend_network()
        ini = str(self.folder / "settings.ini")
        for patcher in (patch.object(app, "QSettings", lambda *_: QSettings(ini, QSettings.Format.IniFormat)),
                        patch.object(app, "copy_missing_settings")):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.window = app.NexusMainWindow()
        self.window.auto_recovery_store = AutoRecoveryStore(self.folder / "here", retention=3)
        self.addCleanup(self.close)
        self.house = self.server / "House.nexus"
        self.window.scene.add_box("Wall", (1.0, 1.0, 1.0))
        self.questions = []

    def close(self):
        self.window.dirty = False
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()

    def answer(self, *answers):
        answers = list(answers)

        def ask(_saving, text, more, *buttons):
            self.questions.append((text, more))
            self.assertIn(answers[0], buttons)
            return answers.pop(0)
        return patch.object(saving_tools.Saving, "_ask", ask)

    def files(self, folder=None):
        return sorted(path.name for path in (folder or self.server).iterdir())

    def test_save_next_number_and_increment_on_save(self):
        window = self.window
        self.assertTrue(window._save_to(self.house))
        window.file_actions["save_next"].trigger()
        self.assertEqual("House01.nexus", window.project_path.name)
        self.assertTrue(window.save_project())
        self.assertEqual(["House.nexus", "House01.nexus"], self.files())
        window.settings.setValue(saving_tools.INCREMENT, True)
        for _again in range(2):
            window.mark_dirty()
            self.assertTrue(window.save_project())
        self.assertEqual(["House.nexus", "House01.nexus", "House02.nexus", "House03.nexus"], self.files())
        self.assertFalse(window.dirty)
        self.assertIn("House03", window.windowTitle())
        self.assertEqual(str(self.server / "House03.nexus"), window._recent_project_paths()[0])

    def test_changes_of_someone_else_are_not_overwritten_silently(self):
        for house in (self.house, self.folder / "Local.nexus"):
            window = self.window
            self.assertTrue(window._save_to(house))
            self.assertTrue(window.save_project())  # our own save is no surprise
            save_project(house, name="Theirs", scene=Scene().to_dict())
            theirs = house.read_bytes()
            window.mark_dirty()
            with self.answer("Cancel"):
                self.assertFalse(window.save_project())
            self.assertTrue(window.dirty)
            self.assertEqual(theirs, house.read_bytes())
            with self.answer("Save Next Number"):
                self.assertTrue(window.save_project())
            self.assertEqual(theirs, house.read_bytes())
            self.assertEqual(house.stem + "01", window.project_path.stem)
            self.assertTrue(window._open_project_path(house))
            save_project(house, name="Theirs again", scene=Scene().to_dict())
            with self.answer("Replace Theirs"):
                self.assertTrue(window.save_project())
            self.assertEqual(house.stem, load_project(house).name)
            self.assertTrue(window.save_project())

    def test_a_switched_off_server_keeps_a_copy_here_and_offers_a_way_out(self):
        window = self.window
        self.assertTrue(window._save_to(self.house))
        window.mark_dirty()
        elsewhere = self.folder / "Elsewhere.nexus"
        with patch.object(saving, "put", side_effect=FileNotFoundError), self.answer("Try Again", "Save Somewhere Else"), \
                patch.object(QFileDialog, "getSaveFileName", return_value=(str(elsewhere), "")):
            self.assertTrue(window.save_project())
        self.assertIn("cannot be reached", self.questions[0][1])
        self.assertIn("Restore Autosave", self.questions[0][1])
        self.assertEqual(2, len(window.auto_recovery_store.entries()))
        self.assertTrue(elsewhere.is_file())
        self.assertEqual(elsewhere, window.project_path)
        # numbered saves need the folder first
        window._save_to(self.house)
        window.mark_dirty()
        with patch.object(saving, "folder_is_there", return_value=False), self.answer("Cancel"):
            self.assertFalse(window.save_next_number())
        self.assertTrue(window.dirty)

    def test_a_slow_network_shows_a_window_that_can_be_stopped(self):
        release, shown = threading.Event(), []
        self.addCleanup(release.set)
        real = saving.put

        def slow(source, target, cancel, expected):
            release.wait(20)
            real(source, target, cancel, expected)

        def stop(dialog):
            shown.append(dialog.labelText())
            QProgressDialog.setVisible(dialog, True)
            dialog.canceled.emit()
        with patch.object(saving, "put", slow), patch.object(saving_tools, "_SHOW_AFTER", 30), \
                patch.object(QProgressDialog, "show", lambda dialog: saving_tools.QTimer.singleShot(0, lambda: stop(dialog))), \
                self.answer("Cancel"):
            self.assertFalse(self.window._save_to(self.house))
        self.assertIn("House.nexus", shown[0])
        self.assertIn("too long", self.questions[0][1])
        release.set()
        time.sleep(0.3)
        self.assertEqual([], self.files())  # nothing appears later either

    def autosave(self):
        self.window.mark_dirty()
        self.window._create_auto_recovery_snapshot()
        self.assertTrue(self.window._auto_recovery_pool.waitForDone(10000))
        self.app.processEvents()
        return self.window.statusBar().currentMessage()

    def test_autosaves_go_to_both_places_and_never_into_the_project(self):
        window = self.window
        self.assertTrue(window._save_to(self.house))
        before = self.house.read_bytes()
        window.settings.setValue(saving_tools.FOLDER, str(self.server))
        window.settings.setValue(saving_tools.KEEP, 3)
        for _again in range(4):
            self.assertIn("Autosaved: ", self.autosave())
        self.assertEqual(before, self.house.read_bytes())
        there = self.server / "Nexus Autosave" / saving._computer()
        self.assertEqual(self.files(self.folder / "here"), self.files(there))
        self.assertEqual(6, len(self.files(there)))  # three copies, each with its note
        self.assertEqual(3, len(window.saving.autosaves().entries()))
        for file in (self.folder / "here").iterdir():
            file.unlink()
        entries = window.saving.autosaves().entries()  # the second place alone is enough
        self.assertEqual(3, len(entries))
        window.dirty = False
        self.assertTrue(window._open_project_path(entries[0].snapshot_path, resulting_path=self.house, dirty_after_load=True))
        self.assertEqual((self.house, True), (window.project_path, window.dirty))

    def test_autosave_works_here_when_the_second_place_is_off(self):
        self.window.settings.setValue(saving_tools.FOLDER, str(self.server / "gone"))
        said = self.autosave()
        self.assertIn("on this computer only", said)
        self.assertEqual(1, len(self.window.saving.autosaves().entries()))
        self.assertEqual([], self.files())

    def test_the_timer_follows_the_choice(self):
        window = self.window
        for minutes in (10, 30, 5):
            window.settings.setValue(saving_tools.MINUTES, minutes)
            window._configure_recovery_timer()
            self.assertEqual(minutes * 60000, window._auto_recovery_timer.interval())
            self.assertTrue(window._auto_recovery_timer.isActive())

    def test_the_recent_list_does_not_wait_for_the_network_or_forget_it(self):
        window = self.window
        self.assertTrue(window._save_to(self.house))
        self.house.unlink()
        with patch.object(Path, "is_file", side_effect=AssertionError("asked the network")):
            window._refresh_recent_projects_menu()
        with patch.object(saving, "folder_is_there", return_value=False), patch.object(window, "report_error") as said:
            self.assertFalse(window._open_recent_project(str(self.house)))
        self.assertIn("cannot be reached", said.call_args.args[0])
        self.assertEqual([str(self.house)], window._recent_project_paths())

    def test_the_file_menu_opens_the_right_page(self):
        seen = []

        def look(dialog):
            tabs = dialog.findChild(app.QTabWidget)
            seen.append(tabs.tabText(tabs.currentIndex()))
            return 0
        with patch.object(app.QDialog, "exec", look):
            next(action for action in self.window.menuBar().actions()[0].menu().actions()
                 if action.text() == "Autosave and Saving…").trigger()
            self.window.show_preferences()
        self.assertEqual(["Saving", "General"], seen)


if __name__ == "__main__":
    unittest.main()
