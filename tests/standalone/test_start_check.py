# SPDX-License-Identifier: GPL-2.0-or-later
"""Nexus repairs a start that the graphics card spoiled."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from nexus_studio.start_check import STILL_STARTING, StartCheck, _running

try:
    import nexus_studio.qt_app as app
except ImportError:
    app = None


class StartCheckTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder, self.now, self.alive = Path(folder.name) / "new", 1000.0, False

    def start(self, version="1"):
        check = StartCheck(self.folder, version, clock=lambda: self.now, running=lambda _pid: self.alive)
        return check, check.begin()

    def test_a_good_start_keeps_the_graphics_card(self):
        for _again in range(3):
            check, avoid = self.start()
            self.assertFalse(avoid)
            check.finish()

    def test_a_crashed_start_is_repaired_until_the_next_version(self):
        self.assertFalse(self.start()[1])
        for _again in range(3):  # also when a repaired start is closed early
            self.assertTrue(self.start()[1])
        check, avoid = self.start("2")
        self.assertFalse(avoid)
        check.failed()
        check, avoid = self.start("2")
        self.assertTrue(avoid)
        check.finish()
        check.try_card_again()
        self.assertFalse(self.start("2")[1])

    def test_a_second_nexus_that_opens_meanwhile_is_no_failure(self):
        self.start()
        self.alive = True
        self.now += 5
        self.assertFalse(self.start()[1])
        self.now += STILL_STARTING + 1  # stuck, for example behind an error box
        self.assertTrue(self.start()[1])

    def test_damaged_notes_and_locked_folders_do_not_stop_nexus(self):
        self.folder.mkdir()
        for text in ("", "[]", "{", json.dumps({"version": "1", "started": "x", "pid": "y"})):
            (self.folder / "start-check.json").write_text(text, encoding="utf-8")
            self.assertFalse(self.start()[1])
        with patch.object(Path, "write_text", side_effect=PermissionError):
            self.start()

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_running_programs_are_recognized(self):
        import os
        import subprocess
        self.assertTrue(_running(os.getpid()))
        done = subprocess.Popen([sys.executable, "-c", ""])
        done.wait()
        self.assertFalse(_running(done.pid))
        self.assertFalse(_running(None))


@unittest.skipIf(app is None, "PySide6 is not installed")
class FinishStartTests(unittest.TestCase):
    def finish(self, valid, ready, *, repaired=False, frozen=True):
        canvas = SimpleNamespace(isVisible=lambda: True, isValid=lambda: valid, _gpu_ready=ready)
        calls = []
        window = SimpleNamespace(_canvases={"a": canvas}, isMinimized=lambda: False,
                                 offer_graphics_card=lambda _check: calls.append("offer"))
        check = SimpleNamespace(repaired=repaired, finish=lambda: calls.append("finish"), failed=lambda: calls.append("failed"))
        with patch.object(app.subprocess, "Popen", lambda *_a, **_k: calls.append("again")), \
                patch.object(sys, "frozen", frozen, create=True):
            app._finish_start(SimpleNamespace(exit=lambda _code: calls.append("exit")), window, check,
                              SimpleNamespace(error=lambda *_a: None))
        return calls

    def test_views_that_work_or_not(self):
        self.assertEqual(["finish"], self.finish(True, True))
        self.assertEqual(["failed", "again", "exit"], self.finish(False, False))
        self.assertEqual(["failed", "again", "exit"], self.finish(True, False))
        self.assertEqual(["failed"], self.finish(False, False, frozen=False))
        self.assertEqual(["finish", "offer"], self.finish(False, False, repaired=True))  # never in circles


if __name__ == "__main__":
    unittest.main()
