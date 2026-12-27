# SPDX-License-Identifier: GPL-2.0-or-later
"""The update question, its progress, and the windows that install and remove Nexus."""

from __future__ import annotations

import logging
import subprocess
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QHBoxLayout, QLabel, QMessageBox, QProgressBar, QPushButton, QTextBrowser,
    QVBoxLayout,
)

from . import update_install as installer
from . import setup_update, updates
from .splash import StartupSplash

MODE, SKIPPED = "standalone/update_mode", "standalone/skipped_update"
MODES = (("Ask me first", "ask"), ("Download by itself, then ask to restart", "auto"),
         ("Only when I look for updates in the Help menu", "manual"))
_HELPER_LIMIT = 120.0  # a new program can start slowly while the virus scanner looks at it
_log = logging.getLogger("nexus_studio")


class Job:
    """Work in the background. A timer in the window looks at it, so no other thread touches the window."""

    def __init__(self, work):
        self.text, self.part, self.result, self.error, self.done = "", 0.0, None, "", False
        self.cancel = threading.Event()
        threading.Thread(target=self._run, args=(work,), daemon=True, name="nexus-update").start()

    def report(self, text: str, part: float):
        self.text, self.part = text, part

    def _run(self, work):
        try:
            self.result = work(self)
        except updates.Cancelled:
            pass
        except updates.UpdateError as error:
            self.error = str(error)
        except Exception:  # noqa: BLE001 - shown in the window, the details go to the log
            _log.exception("The update stopped")
            self.error = "Something went wrong. The details are in the Nexus log."
        finally:
            self.done = True


class _Window(QDialog):
    """A text, an optional list of news, a progress bar and a row of buttons."""

    def __init__(self, parent, title: str):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        self.heading, self.text = QLabel(self), QLabel(self)
        self.heading.setProperty("nexusRole", "heading")
        self.text.setWordWrap(True)
        self.news = QTextBrowser(self)
        self.news.setOpenExternalLinks(True)
        self.news.setMinimumHeight(180)
        self.bar = QProgressBar(self)
        self.bar.setRange(0, 1000)
        self.check = QCheckBox(self)
        self.row = QHBoxLayout()
        self.row.addStretch(1)
        for widget in (self.heading, self.text, self.news, self.check, self.bar):
            layout.addWidget(widget, 1 if widget is self.news else 0)
        layout.addLayout(self.row)
        self.buttons: list[QPushButton] = []

    def fill(self, heading: str, text: str, *buttons, news: str = "", progress: bool = False, check: str = ""):
        """Each button is its text and what it does."""
        self.heading.setText(heading)
        self.text.setText(text)
        self.news.setVisible(bool(news))
        self.news.setMarkdown(news)
        self.bar.setVisible(progress)
        self.check.setVisible(bool(check))
        self.check.setText(check)
        for button in self.buttons:
            self.row.removeWidget(button)
            button.hide()
            button.deleteLater()
        self.buttons = []
        for label, action in buttons:
            button = QPushButton(label, self)
            button.setAutoDefault(False)  # Enter typed for something else must not answer
            button.clicked.connect(lambda _checked=False, run=action: run())
            self.row.addWidget(button)
            button.show()
            self.buttons.append(button)
        layout, width = self.layout(), max(self.minimumWidth(), self.width() if self.isVisible() else 0)
        layout.invalidate()
        layout.activate()
        self.resize(width, layout.totalHeightForWidth(width))  # adjustSize cuts off texts of several lines


class Updates(QObject):
    """Looks for updates when Nexus opens and from the Help menu, and asks before it changes anything."""

    def __init__(self, window, version: str, app_data: Path, *, install=None, sources=None, keys=None,
                 failure: str = ""):
        super().__init__(window)
        self.window, self.version, self.app_data, self.install = window, version, Path(app_data), install
        listed = updates.read_sources()
        self.sources = listed[0] if sources is None else sources
        self.keys = listed[1] if keys is None else keys
        self.failure = failure
        self.by_setup = setup_update.by_setup(install)  # in Program Files, so its Setup makes the change
        self.state, self.job, self.release, self.work, self.wanted = "idle", None, None, None, False
        self.helper, self.helper_since, self.dialog = None, 0.0, None
        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self._look)

    @property
    def settings(self):
        return self.window.settings

    def start(self):
        """Called once when Nexus has opened. Works in the background and stays silent without news."""
        if self.install is None:
            return
        if self.failure:
            self.state = "failed"
            self._ask_when_free()
        elif self.sources and self.keys and self.settings.value(MODE, "ask") != "manual":
            self._check()

    def look_now(self):
        """Help > Check for Updates."""
        self.wanted = True
        if self.state in ("idle", "latest", "error", "failed", "offer"):
            if self.install is None:
                self._problem("This Nexus runs from its source files. Only a finished build can update itself.")
            else:
                self._check()
        self._show()

    # --- the steps ---

    def _run(self, state: str, work):
        self.state, self.job = state, Job(work)
        self.timer.start()

    def _check(self):
        install, version, keys = self.install, self.version, self.keys

        def work(_job):
            edition = "safe-graphics" if updates.build_info(install).get("software_graphics") is True else "standard"
            release = updates.check(version, self.sources, keys, edition, "setup" if self.by_setup else "zip")
            if self.by_setup:
                place = setup_update.home()
                ready = setup_update.find_prepared(release, place) if release else None
                setup_update.tidy(place, ready)
                return release, ready
            ready = installer.find_prepared(install, release.revision) if release else None
            installer.tidy(install, ready)
            return release, ready

        self._run("checking", work)

    def download(self):
        self.download_quietly()
        self._show()

    def _look(self):
        if self.state == "asking":
            return self._ask_when_free()
        if self.state == "handing over":
            return self._wait_for_helper()
        job = self.job
        if job is None:
            return self.timer.stop()
        if not job.done:
            if self.dialog is not None and self.state == "downloading":
                self.dialog.bar.setValue(round(1000 * job.part))
                self.dialog.text.setText(job.text or "Getting ready")
            return None
        self.timer.stop()
        self.job, state = None, self.state
        if job.error:
            _log.warning("Update: %s", job.error)
            self._problem(job.error)
            if self.wanted or state == "downloading":
                self._show()
        elif state == "checking":
            self._checked(*job.result)
        elif job.result is None:  # cancelled
            self.state = "offer"
            self._show()
        else:
            self.work, self.state = job.result, "ready"
            self._ask_when_free()

    def _checked(self, release, ready):
        self.release, self.work = release, ready
        if release is None:
            self.state = "latest"
            if self.wanted:
                self._show()
            return
        self.state = "ready" if ready else "offer"
        if self.wanted:
            self._show()
        elif self.settings.value(SKIPPED, "") == release.version:
            pass  # Help > Check for Updates still offers it
        elif self.state == "offer" and self.settings.value(MODE, "ask") == "auto":
            self.download_quietly()
        else:
            self._ask_when_free()

    def download_quietly(self):
        release, install = self.release, self.install
        if self.by_setup:
            return self._run("downloading", lambda job: setup_update.prepare(
                release, setup_update.home(), job.report, job.cancel))
        self._run("downloading", lambda job: updates.prepare(release, install, job.report, job.cancel))

    def _problem(self, text: str):
        self.state, self.problem = "error", text

    def _ask_when_free(self):
        """Not over the start picture, another question, an open menu or a drag."""
        busy = (QApplication.activeModalWidget() or QApplication.activePopupWidget()
                or QApplication.mouseButtons() != Qt.MouseButton.NoButton
                or any(isinstance(item, StartupSplash) and item.isVisible() for item in QApplication.topLevelWidgets()))
        if self.state != "asking":
            self.later = self.state
        if busy:
            self.state = "asking"
            self.timer.start()
            return
        self.timer.stop()
        self.state = self.later
        self._show()

    # --- the window ---

    def _show(self):
        if self.state == "asking":
            self.state = self.later
        if self.dialog is None:
            self.dialog = _Window(self.window, "Nexus Studio Update")
            self.dialog.rejected.connect(self._closed)
        dialog, release = self.dialog, self.release
        close = ("Close", dialog.reject)
        if self.state == "checking":
            dialog.fill("Looking for updates", "One moment.", close)
        elif self.state == "latest":
            dialog.fill("Nexus is up to date", f"You have version {self.version}, the newest one.", close)
        elif self.state == "offer":
            dialog.fill(f"Nexus Studio {release.version} is available",
                        f"You have version {self.version}. Do you want to update? The download is "
                        f"{max(1, round(release.size / 1048576))} MB. You can keep working while it loads.",
                        ("Skip This Version", self._skip), ("Not Now", dialog.reject), ("Update", self.download),
                        news=release.notes)
        elif self.state == "downloading":
            dialog.fill(f"Getting Nexus Studio {release.version}", "Getting ready",
                        ("Cancel", self._cancel), ("Hide", dialog.reject), progress=True)
        elif self.state == "ready":
            dialog.fill(f"Nexus Studio {release.version} is ready",
                        ("Windows asks whether Nexus Studio Setup may make changes. Choose Yes. " if self.by_setup else "")
                        + "Nexus closes, updates itself and opens again. If something is not saved yet, "
                        "Nexus asks you first.",
                        ("Not Now", dialog.reject), ("Restart and Update", self.change_over), news=release.notes)
        elif self.state == "handing over":
            dialog.fill("Starting the update", "One moment. Nexus closes when everything is ready.")
        elif self.state == "failed":
            dialog.fill("The update did not work",
                        f"{self.failure} You have version {self.version} again, and your projects were not changed.",
                        close)
        else:
            dialog.fill("No update", self.problem, close)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _closed(self):
        self.wanted = False
        if self.state == "failed":
            self.state = "idle"

    def _skip(self):
        self.settings.setValue(SKIPPED, self.release.version)
        self.dialog.reject()

    def _cancel(self):
        if self.job is not None:
            self.job.cancel.set()
        self.dialog.text.setText("Stopping")

    def stop(self):
        """Nexus closes: end a running download."""
        self.timer.stop()
        if self.job is not None:
            self.job.cancel.set()

    # --- restart ---

    def change_over(self):
        """The new version starts and waits first. Only when that works does this Nexus close."""
        self.state = "handing over"
        self._show()
        try:
            self.helper = setup_update.start(self.work, self.release) if self.by_setup else installer.start_helper(self.work, self.install, self.release.version, self.app_data)
        except OSError:
            return self._keep_version()
        self.helper_since = time.monotonic()
        self.timer.start()

    def _wait_for_helper(self):
        if self.helper.poll() is not None or time.monotonic() - self.helper_since > _HELPER_LIMIT:
            return self._keep_version()
        if not (self.work / "ready").exists():
            return
        self.timer.stop()
        self.dialog.hide()  # the question about unsaved work comes next
        if self.window.close():
            installer.agree(self.work)
            QApplication.quit()
        else:
            installer.call_off(self.work)
            self.state = "ready"

    def _keep_version(self):
        self.timer.stop()
        try:
            installer.call_off(self.work)
        except OSError:
            pass
        self._problem("Setup did not get permission to make the change, so Nexus kept the version you have. To try "
                      "again, use Help > Check for Updates and choose Yes when Windows asks." if self.by_setup else
                      "The new version could not start on this computer, so Nexus kept the one you have.")
        self._show()


# --- windows without the rest of Nexus ----------------------------------------------------------------------------

class InstallWindow(_Window):
    def __init__(self, parent, source: Path, version: str, places=None, *, alone: bool = False):
        super().__init__(parent, "Install Nexus Studio")
        self.source, self.version, self.alone, self.job = source, version, alone, None
        self.places = places or installer.Places.usual()
        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self._look)
        again = installer.is_package(self.places.program)
        self.fill("Install Nexus Studio",
                  f"Version {version} gets its own place on this computer, with an icon in the Start menu. "
                  + ("The Nexus that is installed now is replaced. " if again else "")
                  + "Only you get it, and Windows does not need an administrator. Your projects and settings stay.",
                  ("Cancel", self.reject), ("Install", self.install), check="Also put an icon on the desktop")
        self.check.setChecked(True)

    def install(self):
        desktop = self.check.isChecked()
        self.job = Job(lambda job: installer.install_program(
            self.source, self.version, self.places, desktop, lambda part: job.report("", part)))
        self.fill("Installing Nexus Studio", "One moment.", progress=True)
        self.timer.start()

    def reject(self):
        if self.job is None:  # copying cannot be left half done
            super().reject()

    def _look(self):
        self.bar.setValue(round(1000 * self.job.part))
        if not self.job.done:
            return
        self.timer.stop()
        error, self.job = self.job.error, None
        if error:
            self.fill("Nexus was not installed", error, ("Close", self.reject))
        else:
            self.fill("Nexus Studio is installed",
                      "From now on, open Nexus from the Start menu" + (" or the desktop" if self.check.isChecked() else "")
                      + ". You can delete the folder and the zip you installed it from.",
                      ("Close", self.reject), *([("Open Nexus", self._open)] if self.alone else []))

    def _open(self):
        subprocess.Popen([str(self.places.program / updates.EXECUTABLE)], cwd=self.places.program,
                         env=installer._environment())
        self.accept()


def run_install(source: Path, version: str) -> int:
    InstallWindow(None, source, version, alone=True).exec()
    return 0


def run_uninstall(source: Path, places=None) -> int:
    places = places or installer.Places.usual()
    title = "Uninstall Nexus Studio"
    if not installer.is_installed(source, places):
        QMessageBox.information(None, title, "This Nexus is not installed. To remove it, delete its folder.")
        return 1
    answer = QMessageBox.question(
        None, title, "Remove Nexus Studio from this computer?\n\nYour projects and settings stay. "
        "Close every other Nexus window first.")
    if answer != QMessageBox.StandardButton.Yes:
        return 1
    try:
        installer.remove_program(places)
    except (updates.UpdateError, OSError) as error:
        QMessageBox.warning(None, title, str(error))
        return 1
    return 0


def run_helper(work: Path, splash: StartupSplash) -> int:
    """The copy that makes the change shows only a small picture of what it is doing."""
    def step(text):
        job.report(text, job.part + 0.3 if text else job.part)

    shown = [""]

    def look():
        if job.done:
            timer.stop()
            if job.error:
                splash.close()
                QMessageBox.warning(None, "Nexus Studio Update",
                                    f"{job.error}\n\nIf Nexus does not open any more, its files are in\n{work}")
            QApplication.quit()
        elif job.text != shown[0]:
            shown[0] = job.text
            if job.text:
                splash.show()
                splash.step(job.text, min(0.9, job.part), "Updating Nexus Studio")
            else:
                splash.close()

    begin = threading.Event()  # the work already uses the names below
    job = Job(lambda _job: (begin.wait(), installer.change_over(work, step))[1])
    begin.set()
    timer = QTimer()
    timer.timeout.connect(look)
    timer.start(100)
    QApplication.setQuitOnLastWindowClosed(False)
    QApplication.exec()
    return 1 if job.error else 0
