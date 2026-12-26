# SPDX-License-Identifier: GPL-2.0-or-later
"""Updates and installing, with small stand-in programs in a temporary folder."""
from __future__ import annotations

from functools import partial
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import uuid
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402

from nexus_studio import update_install as installer, update_window, updates  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("release_catalog", ROOT / "build_files/standalone/release_catalog.py")
release_catalog = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release_catalog)
KEY = Ed25519PrivateKey.generate()
PUBLIC = release_catalog.public_half(KEY)
OLD, NEW = "ab" * 20, "cd" * 20


class _Site(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.server.asked.append((self.path, dict(self.headers)))
        body = self.server.files.get(self.path)
        if body is None:
            return self.send_error(404)
        start = int((self.headers.get("Range") or "bytes=0-")[6:-1])
        self.send_response(206 if start else 200)
        if start:
            self.send_header("Content-Range", f"bytes {start}-{len(body) - 1}/{len(body)}")
        self.send_header("Content-Length", str(len(body) - start))
        self.end_headers()
        part = body[start:]
        if self.server.breaks and self.path.endswith(".zip"):
            self.server.breaks -= 1
            part = part[:len(part) // 2]
        self.wfile.write(part)


def make_program(folder: Path, revision: str, **extra):
    (folder / "_internal" / "deep").mkdir(parents=True)
    (folder / "NexusStudio.exe").write_text(f"program {revision}")
    (folder / "_internal" / "nexus-build-info.json").write_text(json.dumps({"source_revision": revision, **extra}))
    (folder / "_internal" / "deep" / f"{revision[:4]}.dll").write_bytes(os.urandom(5000))
    (folder / "START HERE.txt").write_text("hello")
    return folder


def revision_of(folder: Path):
    return updates.build_info(folder).get("source_revision")


class _Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.install = make_program(self.folder / "Apps" / "Nexus Studio", OLD)
        (self.install / "my notes.txt").write_text("mine")
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _Site)
        self.server.files, self.server.asked, self.server.breaks = {}, [], 0
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.address = f"http://127.0.0.1:{self.server.server_port}/nexus/catalog.json"
        self.releases = []
        self.zip = self.pack(make_program(self.folder / "Nexus-Studio-9.0.0", NEW))
        self.publish("v9.0.0", self.zip)

    def pack(self, program: Path, *extra) -> bytes:
        path = self.folder / "package.zip"
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
            for file in program.rglob("*"):
                archive.write(file, file.relative_to(program.parent).as_posix())
            for name in extra:
                archive.writestr(name, "x")
        return path.read_bytes()

    def publish(self, tag, body, key=KEY, **changes):
        path = f"artifacts/{tag}/Nexus.zip"
        self.server.files[f"/nexus/{path}"] = body
        self.releases.append({
            "tag": tag, "published_at": "2026-12-26", "source_revision": NEW, "notes": f"**News** of {tag}",
            "artifacts": [{"os": "windows", "architecture": "x86_64", "package_type": "zip", "path": path,
                           "size": len(body), "sha256": hashlib.sha256(body).hexdigest(), **changes}]})
        self.sign(key)

    def sign(self, key=KEY, **changes):
        payload = json.dumps({"schema": 1, "product": "nexus-studio", "releases": self.releases, **changes})
        self.server.files["/nexus/catalog.json"] = json.dumps(
            {"payload": payload, "signature": key.sign(payload.encode()).hex()}).encode()

    def check(self, current="0.1.115.abcdef12", edition="standard"):
        return updates.check(current, [self.address], [PUBLIC], edition)

    def prepare(self, release=None, cancel=None, progress=lambda *_: None):
        return updates.prepare(release or self.check(), self.install, progress, cancel or threading.Event())

    def left_over(self):
        return list(self.install.parent.glob(updates.WORK + "*"))


class CatalogTests(_Case):
    def test_the_newest_version_is_found_by_number_and_an_older_one_is_never_offered(self):
        self.publish("v9.0.10", self.zip)
        self.publish("v9.0.9", self.zip)
        self.assertEqual("9.0.10", self.check().version)
        self.assertEqual("9.0.10", self.check("9.0.9.ffffffff-modified").version)
        self.assertIsNone(self.check("9.0.10.00000000"))
        self.assertIsNone(self.check("10.0.0"))

    def test_only_a_list_signed_with_the_right_key_is_used(self):
        self.sign(Ed25519PrivateKey.generate())
        with self.assertRaisesRegex(updates.UpdateError, "not signed"):
            self.check()
        self.sign()
        self.server.files["/nexus/catalog.json"] = self.server.files["/nexus/catalog.json"].replace(b"9.0.0", b"9.9.9")
        with self.assertRaisesRegex(updates.UpdateError, "not signed"):
            self.check()
        for body in (b"", b"[]", b"{", b'{"payload": 1, "signature": "zz"}'):
            self.server.files["/nexus/catalog.json"] = body
            with self.assertRaisesRegex(updates.UpdateError, "damaged"):
                self.check()
        self.sign(product="nlg-viewer")
        with self.assertRaisesRegex(updates.UpdateError, "cannot read"):
            self.check()

    def test_the_next_address_is_tried_and_no_address_means_not_set_up(self):
        gone = self.address.replace("catalog", "missing")
        self.assertEqual("9.0.0", updates.check("0.1.0", [gone, self.address], [PUBLIC]).version)
        with self.assertRaisesRegex(updates.UpdateError, "could not reach"):
            updates.check("0.1.0", [gone], [PUBLIC])
        for sources, keys in (([], [PUBLIC]), ([self.address], [])):
            with self.assertRaisesRegex(updates.UpdateError, "not set up"):
                updates.check("0.1.0", sources, keys)
        updates.read_sources()
        self.assertEqual(([], []), updates.read_sources(self.folder / "missing.json"))

    def test_entries_that_cannot_be_used_are_passed_over(self):
        good = dict(self.releases[0])
        for number, change in enumerate(({"size": 0}, {"size": "1"}, {"sha256": "x"}, {"os": "linux"},
                                         {"path": "http://example.invalid/Nexus.zip"}, {"path": "file:///C:/x.zip"}), 1):
            self.publish(f"v9.1.{number}", b"x", **change)
        self.releases += [{}, 5, {**good, "tag": "newest"}, {**good, "tag": "v9.2.0", "source_revision": "?"}]
        self.sign()
        self.assertEqual("9.0.0", self.check().version)

    def test_a_safe_graphics_nexus_gets_its_own_edition_when_there_is_one(self):
        self.releases[0]["artifacts"].append({**self.releases[0]["artifacts"][0], "edition": "safe-graphics",
                                              "path": "safe.zip"})
        self.sign()
        self.assertTrue(self.check(edition="safe-graphics").address.endswith("/nexus/safe.zip"))
        self.assertTrue(self.check().address.endswith("Nexus.zip"))

    def test_nothing_personal_is_sent(self):
        self.check()
        sent = {name.casefold(): value for name, value in self.server.asked[0][1].items()}
        self.assertEqual("Nexus-Studio-Updater", sent["user-agent"])
        self.assertLessEqual(set(sent), {"accept-encoding", "host", "user-agent", "cache-control", "connection"})


class DownloadTests(_Case):
    def test_a_broken_connection_continues_and_the_program_is_not_touched(self):
        self.server.breaks = 2
        seen = []
        work = self.prepare(progress=lambda text, part: seen.append((text, part)))
        ranges = [headers.get("Range") for path, headers in self.server.asked if path.endswith(".zip")]
        self.assertEqual(3, len(ranges))
        self.assertTrue(ranges[1] and ranges[2])
        self.assertEqual([NEW, NEW, OLD], [revision_of(work / "run"), revision_of(work / "new"), revision_of(self.install)])
        self.assertEqual(sorted(part for _text, part in seen), [part for _text, part in seen])
        self.assertAlmostEqual(1.0, seen[-1][1])
        self.assertEqual(work, installer.find_prepared(self.install, NEW))
        self.assertIsNone(installer.find_prepared(self.install, OLD))

    def test_wrong_files_are_refused_and_leave_nothing_behind(self):
        good = self.check()
        changed = self.zip[:-1] + bytes([self.zip[-1] ^ 1])
        program = self.folder / "Nexus-Studio-9.0.0"
        cases = [(changed, "damaged"), (self.zip + b"more", "damaged"), (self.zip[:-10], "interrupted")]
        for body, words in cases:
            self.server.files["/nexus/artifacts/v9.0.0/Nexus.zip"] = body
            with patch.object(threading.Event, "wait", lambda *_: False), \
                    self.assertRaisesRegex(updates.UpdateError, words):
                self.prepare(good)
            self.assertEqual([], self.left_over())
        for name in ("../evil.txt", "Nexus-Studio-9.0.0/../../evil.txt", "/evil.txt", "C:/evil.txt",
                     "Nexus-Studio-9.0.0/_internal/a:b", "Nexus-Studio-9.0.0/_internal/NUL.txt",
                     "Nexus-Studio-9.0.0/other.exe", "Other/_internal/x", "Nexus-Studio-9.0.0/nexusstudio.EXE"):
            self.releases.clear()
            self.publish("v9.0.0", self.pack(program, name))
            with self.assertRaises(updates.UpdateError, msg=name):
                self.prepare()
            self.assertEqual([], self.left_over())
        self.releases.clear()
        self.publish("v9.0.0", self.pack(make_program(self.folder / "Other", OLD)))
        with self.assertRaisesRegex(updates.UpdateError, "not the version"):
            self.prepare()
        self.assertEqual([], list(self.folder.rglob("evil*")))

    def test_cancel_cleans_up(self):
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(updates.Cancelled):
            self.prepare(cancel=cancel)
        self.assertEqual([], self.left_over())

    def test_a_folder_nexus_may_not_change_names_the_way_out(self):
        with patch.object(Path, "mkdir", side_effect=PermissionError), \
                self.assertRaisesRegex(updates.UpdateError, "Install Nexus Studio"):
            updates.make_work_folder(self.install)
        with self.assertRaisesRegex(updates.UpdateError, "directly on a drive"):
            updates.make_work_folder(Path("C:/Nexus"))


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class ChangeOverTests(_Case):
    """A real other program plays the old Nexus, and small scripts play the opened ones."""

    def setUp(self):
        super().setUp()
        self.work = self.prepare()
        self.app_data = self.folder / "data"
        self.app_data.mkdir()
        (self.app_data / "start-check.json").write_text("remembered")
        self.old = subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"], stdin=subprocess.PIPE)
        self.addCleanup(self.old.wait)
        self.addCleanup(self.old.stdin.close)
        (self.work / "plan.json").write_text(json.dumps({
            "install": str(self.install), "pid": self.old.pid, "version": "9.0.0", "app_data": str(self.app_data)}))
        self.opened, self.steps = [], []

    def open_nexus(self, scripts, install, **values):
        self.opened.append((revision_of(install), dict(values)))
        script = scripts.pop(0) if scripts else ""
        return subprocess.Popen([sys.executable, "-c", script], env={**os.environ, **values}, cwd=self.folder)

    def run_it(self, *scripts, end=("go",), limit=20.0):
        result = []
        thread = threading.Thread(target=lambda: result.append(installer.change_over(
            self.work, self.steps.append, partial(self.open_nexus, list(scripts)), limit)))
        thread.start()
        deadline = time.monotonic() + 10
        while not (self.work / "ready").exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual(OLD, revision_of(self.install))  # nothing changes while the old Nexus is open
        for name in end:
            (self.work / name).touch()
        if "stop" not in end:
            self.old.stdin.close()
        thread.join(60)
        return result[0]

    WORKS = "import os, pathlib; pathlib.Path(os.environ['NEXUS_UPDATE_STARTED_BY'], 'opened').touch()"

    def test_the_new_version_takes_over_and_the_old_one_is_kept_once(self):
        self.assertEqual("updated", self.run_it(self.WORKS))
        self.assertEqual(NEW, revision_of(self.install))
        self.assertEqual([f"{NEW[:4]}.dll"], os.listdir(self.install / "_internal" / "deep"))
        self.assertEqual("mine", (self.install / "my notes.txt").read_text())
        previous = installer.previous_folder(self.install)
        self.assertEqual(OLD, revision_of(previous))
        self.assertEqual(1, len(self.opened))
        installer.tidy(self.install)
        self.assertEqual([], self.left_over())
        self.assertTrue(previous.is_dir())
        # the next update replaces the kept version
        work = self.prepare()
        installer.exchange(self.install, work)
        installer._keep_previous(self.install, work)
        self.assertEqual(NEW, revision_of(previous))

    def test_a_first_start_that_fails_gets_a_second_try(self):
        self.assertEqual("updated", self.run_it("raise SystemExit(3)", self.WORKS))
        self.assertEqual([NEW, NEW], [item[0] for item in self.opened])

    def test_a_version_that_does_not_open_goes_back(self):
        break_note = f"import pathlib; pathlib.Path({str(self.app_data)!r}, 'start-check.json').write_text('new')"
        self.assertEqual("went back", self.run_it(break_note, "import time; time.sleep(60)", limit=1.5))
        self.assertEqual(OLD, revision_of(self.install))
        self.assertEqual("mine", (self.install / "my notes.txt").read_text())
        self.assertEqual("remembered", (self.app_data / "start-check.json").read_text())
        revision, values = self.opened[-1]
        self.assertEqual((OLD, 3), (revision, len(self.opened)))
        report = installer.StartReport(dict(values))
        self.assertIn("did not open", report.failure)
        self.assertIsNone(installer.find_prepared(self.install, NEW))
        installer.tidy(self.install)
        self.assertEqual([], self.left_over())

    def test_files_in_use_change_nothing(self):
        with (self.install / "_internal" / "deep" / f"{OLD[:4]}.dll").open("rb"), \
                patch.object(installer, "_LOCK_LIMIT", 0.5):
            self.assertEqual("went back", self.run_it())
        self.assertEqual(OLD, revision_of(self.install))
        self.assertIn("still in use", installer.StartReport(dict(self.opened[0][1])).failure)

    def test_without_a_yes_nothing_happens(self):
        for end in (("stop",), ()):
            self.assertEqual("stopped", self.run_it(end=end))
            (self.work / "stop").unlink(missing_ok=True)
            (self.work / "ready").unlink()
        self.assertEqual((OLD, []), (revision_of(self.install), self.opened))

    def test_a_folder_that_is_not_an_update_is_refused(self):
        for change in ({"install": str(self.folder)}, {"install": ""}):
            plan = json.loads((self.work / "plan.json").read_text())
            (self.work / "plan.json").write_text(json.dumps({**plan, **change}))
            with self.assertRaises(updates.UpdateError):
                installer.change_over(self.work)
        self.assertEqual(OLD, revision_of(self.install))

    def test_tidying_keeps_other_folders_and_a_rescue_copy(self):
        stranger = self.install.parent / (updates.WORK + "mine")
        stranger.mkdir()
        (self.work / "backup").mkdir()
        installer.tidy(self.install)
        self.assertEqual({stranger, self.work}, set(self.left_over()))
        (self.work / "backup").rmdir()
        installer.tidy(self.install, self.work)
        self.assertTrue((self.work / "new").is_dir())
        installer.tidy(self.install)
        self.assertEqual([stranger], self.left_over())

    def test_the_report_of_a_start_is_not_passed_on(self):
        environment = {installer.STARTED_BY: str(self.work)}
        report = installer.StartReport(environment)
        self.assertEqual({}, environment)
        report.say("splash")
        report.say("opened")
        self.assertTrue((self.work / "opened").exists())
        nothing = installer.StartReport({installer.STARTED_BY: str(self.folder), installer.FAILED: str(self.folder)})
        nothing.say("opened")
        self.assertEqual("", nothing.failure)
        self.assertFalse((self.folder / "opened").exists())


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class InstallTests(_Case):
    def setUp(self):
        super().setUp()
        self.app = QApplication.instance() or QApplication([])
        name = f"Software\\Nexus Studio Test {uuid.uuid4().hex}"
        self.places = installer.Places(self.folder / "Programs" / "Nexus & Studio", self.folder / "Menu" / "Nexus Studio.lnk",
                                       self.folder / "Desktop" / "Nexus Studio.lnk", name)
        self.addCleanup(self.forget)

    def forget(self):
        import winreg
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, self.places.key)
        except OSError:
            pass

    def registered(self, name):
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.places.key) as key:
                return winreg.QueryValueEx(key, name)[0]
        except OSError:
            return None

    def test_install_again_update_and_remove(self):
        installer.install_program(self.install, "0.1.115", self.places, True)
        program = self.places.program / "NexusStudio.exe"
        self.assertEqual(OLD, revision_of(self.places.program))
        self.assertFalse((self.places.program / "my notes.txt").exists())
        for link in (self.places.start_menu, self.places.desktop):
            self.assertTrue(installer._same(program, installer._shortcut_target(link)))
        self.assertEqual("0.1.115", self.registered("DisplayVersion"))
        self.assertEqual(f'"{program}" --uninstall', self.registered("UninstallString"))
        installer.install_program(self.folder / "Nexus-Studio-9.0.0", "9.0.0", self.places, False)
        self.assertEqual(NEW, revision_of(self.places.program))
        installer.refresh_registration(self.places.program, "9.0.1", self.places)
        self.assertEqual("9.0.1", self.registered("DisplayVersion"))
        installer.refresh_registration(self.install, "1.0.0", self.places)
        self.assertEqual("9.0.1", self.registered("DisplayVersion"))
        (self.places.program / "mine.txt").write_text("mine")
        with self.assertRaisesRegex(updates.UpdateError, "already installed"):
            installer.install_program(self.places.program, "1", self.places, False)
        self.assertEqual([], list(self.places.program.parent.glob(updates.WORK + "*")))
        installer.remove_program(self.places).wait(60)
        self.assertEqual(["mine.txt"], os.listdir(self.places.program))
        self.assertFalse(self.places.start_menu.exists() or self.places.desktop.exists())
        self.assertIsNone(self.registered("DisplayName"))

    def test_other_shortcuts_with_the_same_name_stay(self):
        other = self.folder / "Other.exe"
        other.write_text("x")
        self.places.desktop.parent.mkdir()
        from PySide6.QtCore import QFile
        QFile.link(str(other), str(self.places.desktop))
        installer.install_program(self.install, "0.1.115", self.places, True)
        installer.remove_program(self.places).wait(60)
        self.assertTrue(installer._same(other, installer._shortcut_target(self.places.desktop)))

    def test_an_installed_nexus_in_use_is_not_damaged(self):
        installer.install_program(self.install, "0.1.115", self.places, False)
        with (self.places.program / "_internal" / "nexus-build-info.json").open("rb"), \
                patch.object(installer, "_LOCK_LIMIT", 0.5), self.assertRaisesRegex(updates.UpdateError, "in use"):
            installer.install_program(self.folder / "Nexus-Studio-9.0.0", "9.0.0", self.places, False)
        self.assertEqual(OLD, revision_of(self.places.program))
        self.assertEqual([], list(self.places.program.parent.glob(updates.WORK + "*")))

    def test_the_install_window(self):
        window = update_window.InstallWindow(None, self.install, "0.1.115", self.places, alone=True)
        self.addCleanup(window.deleteLater)
        window.check.setChecked(False)
        window.buttons[1].click()
        window.reject()  # does nothing while it copies
        wait(lambda: window.job is None)
        self.assertEqual("Nexus Studio is installed", window.heading.text())
        self.assertEqual(["Close", "Open Nexus"], [button.text() for button in window.buttons])
        self.assertFalse(self.places.desktop.exists())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No):
            self.assertEqual(1, update_window.run_uninstall(self.places.program, self.places))
        self.assertTrue(updates.is_package(self.places.program))


def wait(ready, seconds=20.0):
    deadline = time.monotonic() + seconds
    while not ready():
        if time.monotonic() > deadline:
            raise AssertionError("It took too long")
        QApplication.processEvents()
        time.sleep(0.01)
    QApplication.processEvents()


class _MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.settings, self.may_close = self, True
        self.kept = {}

    def value(self, key, default=None):
        return self.kept.get(key, default)

    def setValue(self, key, value):
        self.kept[key] = value

    def closeEvent(self, event):
        event.setAccepted(self.may_close)


class WindowTests(_Case):
    def setUp(self):
        super().setUp()
        self.app = QApplication.instance() or QApplication([])
        self.window = _MainWindow()
        self.window.show()
        self.addCleanup(self.window.deleteLater)
        self.updates = self.make()

    def make(self, **values):
        made = update_window.Updates(self.window, "0.1.115.abcdef12", self.folder / "data",
                                     **{"install": self.install, "sources": [self.address], "keys": [PUBLIC], **values})
        self.addCleanup(made.stop)
        return made

    def labels(self):
        return [button.text() for button in self.updates.dialog.buttons]

    def press(self, label):
        self.updates.dialog.buttons[self.labels().index(label)].click()

    def shown(self):
        return self.updates.dialog is not None and self.updates.dialog.isVisible()

    def test_start_asks_downloads_and_hands_over(self):
        self.updates.start()
        wait(self.shown)
        self.assertEqual(["Skip This Version", "Not Now", "Update"], self.labels())
        self.assertIn("News", self.updates.dialog.news.toPlainText())
        self.assertIs(self.window, self.updates.dialog.parent())  # stays in front of Nexus
        self.press("Update")
        wait(lambda: self.updates.state == "ready")
        self.assertEqual(["Not Now", "Restart and Update"], self.labels())
        self.assertEqual(OLD, revision_of(self.install))
        with patch.object(installer, "start_helper") as start, patch.object(QApplication, "quit") as leave:
            start.return_value.poll.return_value = None
            self.window.may_close = False  # Cancel at "Save changes?"
            self.press("Restart and Update")
            (self.updates.work / "ready").touch()
            wait(lambda: self.updates.state == "ready")
            self.assertTrue((self.updates.work / "stop").exists())
            leave.assert_not_called()
            self.window.may_close = True
            self.updates.look_now()
            self.press("Restart and Update")
            wait(lambda: leave.called)
            self.assertTrue((self.updates.work / "go").exists())
            self.assertEqual("9.0.0", start.call_args.args[2])

    def test_a_new_version_that_cannot_start_keeps_nexus_open(self):
        self.updates.look_now()
        wait(lambda: self.updates.state == "offer")
        self.press("Update")
        wait(lambda: self.updates.state == "ready")
        with patch.object(installer, "start_helper") as start:
            start.return_value.poll.return_value = 1
            self.press("Restart and Update")
            wait(lambda: self.updates.state == "error")
        self.assertTrue(self.window.isVisible() and self.shown())

    def test_skip_not_now_and_help(self):
        self.updates.start()
        wait(self.shown)
        self.press("Skip This Version")
        self.assertFalse(self.shown())
        self.updates = self.make()
        self.updates.start()
        wait(lambda: self.updates.state == "offer")
        self.assertFalse(self.shown())
        self.updates.look_now()  # brings it back
        wait(lambda: self.updates.state == "offer")
        self.assertTrue(self.shown())
        self.press("Not Now")
        self.assertFalse(self.shown())

    def test_the_other_two_choices(self):
        self.window.kept[update_window.MODE] = "manual"
        self.updates.start()
        self.assertEqual("idle", self.updates.state)
        self.window.kept[update_window.MODE] = "auto"
        self.updates.start()
        wait(self.shown)
        self.assertEqual("ready", self.updates.state)
        self.updates = self.make()  # the next start does not download it again
        self.updates.start()
        wait(self.shown)
        self.assertEqual(1, sum(path.endswith(".zip") for path, _headers in self.server.asked))

    def test_silent_without_news_and_clear_when_asked(self):
        self.releases.clear()
        self.sign()
        self.updates.start()
        wait(lambda: self.updates.state == "latest")
        self.assertIsNone(self.updates.dialog)
        self.server.files.clear()
        self.updates = self.make()
        self.updates.start()
        wait(lambda: self.updates.state == "error")
        self.assertIsNone(self.updates.dialog)
        self.updates.look_now()
        wait(lambda: self.updates.state == "error")
        self.assertIn("could not reach", self.updates.dialog.text.text())
        self.updates = self.make(install=None)
        self.updates.start()
        self.assertEqual("idle", self.updates.state)
        self.updates.look_now()
        self.assertIn("source files", self.updates.dialog.text.text())
        self.updates = self.make(sources=[], keys=[])
        self.updates.start()
        self.assertEqual("idle", self.updates.state)

    def test_no_text_or_button_is_covered(self):
        self.updates.release = self.check()
        self.updates.failure = "Version 9.0.0 did not open on this computer."
        for state in ("offer", "downloading", "ready", "failed", "latest", "offer"):
            self.updates.state = state
            self.updates._show()
            QApplication.processEvents()
            dialog = self.updates.dialog
            self.assertGreaterEqual(dialog.text.height(), dialog.text.heightForWidth(dialog.text.width()), state)
            above = [item for item in (dialog.heading, dialog.text, dialog.news, dialog.bar) if item.isVisible()]
            for button in dialog.buttons:
                self.assertGreater(button.y(), max(item.geometry().bottom() for item in above), state)
                self.assertTrue(dialog.rect().contains(button.geometry()), state)

    def test_it_waits_for_another_question(self):
        with patch.object(QApplication, "activeModalWidget", return_value=self.window):
            self.updates.start()
            wait(lambda: self.updates.state == "asking")
            self.assertIsNone(self.updates.dialog)
        wait(self.shown)
        self.assertEqual("offer", self.updates.state)

    def test_cancel_and_a_failed_update(self):
        self.updates.look_now()
        wait(lambda: self.updates.state == "offer")
        real = updates.prepare
        with patch.object(updates, "prepare", lambda *given: (given[3].wait(10), real(*given))):
            self.press("Update")
            self.press("Cancel")
            wait(lambda: self.updates.state == "offer")
        self.assertEqual([], self.left_over())
        self.updates = self.make(failure="Version 9.0.0 did not open on this computer.")
        self.updates.start()
        wait(self.shown)
        self.assertIn("did not open", self.updates.dialog.text.text())
        self.assertFalse([path for path in self.server.asked[2:]])  # not offered again at once


# Runs the real start of Nexus as if it came from a finished build, with settings and files in a test folder.
_REAL = """
import sys
from pathlib import Path
folder, data, arguments = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3:]
import nexus_studio.qt_app as app
from PySide6.QtCore import QSettings, QStandardPaths, QTimer
from nexus_studio import graphics_mode, update_install as installer
app.QSettings = lambda _company, name: QSettings(str(data / (name + ".ini")), QSettings.Format.IniFormat)
class Paths:
    StandardLocation = QStandardPaths.StandardLocation
    writableLocation = staticmethod(lambda _where: str(data / "Nexus Studio"))
app.QStandardPaths = Paths
installer.Places.usual = classmethod(lambda cls: cls(data / "Apps", data / "menu.lnk", data / "desk.lnk", "Software\\\\None"))
sys.frozen, sys.executable = True, str(folder / "NexusStudio.exe")
installer._open_nexus = lambda install, **values: installer.subprocess.Popen(
    [REAL_PYTHON, "-c", SCRIPT, str(install), str(data)], env=installer._environment(**values))
real_say = installer.StartReport.say
def say(self, name):
    real_say(self, name)
    if name == "opened":
        (data / "nexus-opened.txt").write_text(str(folder))
        QTimer.singleShot(0, app.QApplication.instance().quit)
installer.StartReport.say = say
raise SystemExit(app.main([sys.executable, *arguments]))
"""


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class RealStartTests(_Case):
    def test_the_real_nexus_opens_after_an_update(self):
        work, data = self.prepare(), self.folder / "data"
        data.mkdir()
        old = subprocess.Popen([sys.executable, "-c", ""])
        old.wait()
        (work / "plan.json").write_text(json.dumps({
            "install": str(self.install), "pid": old.pid, "version": "9.0.0", "app_data": str(data)}))
        (work / "go").touch()
        script = f"REAL_PYTHON = {sys.executable!r}\nSCRIPT = None\n" + _REAL
        script = script.replace("SCRIPT = None", "SCRIPT = sys.orig_argv[2]").replace("REAL_PYTHON =", "import sys\nREAL_PYTHON =", 1)
        done = subprocess.run([sys.executable, "-c", script, str(work / "run"), str(data), installer.HELPER, str(work)],
                              cwd=ROOT, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"}, timeout=110,
                              capture_output=True, text=True)
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertTrue((work / "done").exists(), done.stderr)
        self.assertEqual(NEW, revision_of(self.install))
        self.assertEqual(str(self.install), (data / "nexus-opened.txt").read_text())
        self.assertTrue((work / "splash").exists())


class SigningTests(_Case):
    def test_a_build_ends_up_in_a_list_nexus_accepts(self):
        version, build, site = "9.3.0", self.folder / "build", self.folder / "site"
        build.mkdir()
        body = self.pack(make_program(self.folder / "Signed", NEW, source_modified=False, software_graphics=True))
        name = f"Nexus-Studio-{version}.{NEW[:8]}-Windows-Safe-Graphics.zip"
        (build / name).write_bytes(body)
        (build / "SHA256SUMS.txt").write_text(f"{hashlib.sha256(body).hexdigest()}  {name}\n")
        for _twice in range(2):
            release_catalog.add_build(build, site, version, "News", KEY)
        self.server.files = {f"/nexus/{file.relative_to(site).as_posix()}": file.read_bytes()
                             for file in site.rglob("*") if file.is_file()}
        found = self.check(edition="safe-graphics")
        self.assertEqual((version, "News"), (found.version, found.notes))
        self.assertEqual(NEW, revision_of(self.prepare(found) / "new"))
        with self.assertRaisesRegex(release_catalog.ReleaseError, "not signed with this key"):
            release_catalog.add_build(build, site, version, "", Ed25519PrivateKey.generate())
        self.releases = json.loads(json.loads((site / "catalog.json").read_text())["payload"])["releases"]
        self.assertEqual(1, len(self.releases))
        self.releases[0]["artifacts"][0]["sha256"] = "0" * 64
        self.sign()
        (site / "catalog.json").write_bytes(self.server.files["/nexus/catalog.json"])
        with self.assertRaisesRegex(release_catalog.ReleaseError, "already published"):
            release_catalog.add_build(build, site, version, "", KEY)

    def test_the_private_key_stays_out_of_the_project_and_the_output(self):
        path = self.folder / "key.pem"
        public = release_catalog.new_key(path)
        self.assertEqual(public, release_catalog.public_half(release_catalog.load_key(path.read_text())))
        with self.assertRaisesRegex(release_catalog.ReleaseError, "already exists"):
            release_catalog.new_key(path)
        with self.assertRaisesRegex(release_catalog.ReleaseError, "outside the project"):
            release_catalog.new_key(ROOT / "key.pem")
        self.assertFalse((ROOT / "key.pem").exists())
        for text in ("", "nonsense"):
            with self.assertRaisesRegex(release_catalog.ReleaseError, "signing key"):
                release_catalog.load_key(text)
        self.assertNotIn("PRIVATE", updates.SOURCES.read_text())


if __name__ == "__main__":
    unittest.main()
