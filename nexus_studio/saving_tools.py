# SPDX-License-Identifier: GPL-2.0-or-later
"""Saving as the person sees it: numbered saves, waiting for the network, and what to do when it does not work."""

from __future__ import annotations

import tempfile
from pathlib import Path

from PySide6.QtCore import QEventLoop, Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QLineEdit, QMessageBox, QProgressDialog, QPushButton,
    QSpinBox, QWidget,
)

from . import saving
from .preferences import AUTOSAVE_MINUTES
from .scene_project import save_scene_project
from .update_window import Job

INCREMENT, FOLDER = "standalone/increment_on_save", "standalone/autosave_folder"
ENABLED, MINUTES, KEEP = ("standalone/auto_recovery_enabled", "standalone/auto_recovery_interval_minutes",
                          "standalone/auto_recovery_retention")
_SHOW_AFTER = 500  # milliseconds before a window says that Nexus is waiting


class Saving:
    def __init__(self, window):
        self.window = window
        self.known: tuple[Path, str | None] | None = None  # the open file as it was opened or saved last

    def remember(self, path: Path):
        self.known = (path, saving.identity(path))

    def autosaves(self) -> saving.Autosaves:
        return saving.Autosaves(self.window.auto_recovery_store, str(self.window.settings.value(FOLDER, "") or ""))

    # --- save ---

    def save_again(self) -> bool:
        """File > Save for a project that has a file."""
        if self.window.settings.value(INCREMENT, False, type=bool):
            return self.save_next_number()
        return self.save(self.window.project_path)

    def save_next_number(self) -> bool:
        path = self.window.project_path
        if path is None:
            return self.window.save_project_as()
        if not saving.folder_is_there(path.parent):
            return self._failed(path, FileNotFoundError())
        try:
            return self.save(saving.next_number(path))
        except OSError as error:
            return self._failed(path, error)

    def save(self, path: Path, replace: bool = False) -> bool:
        window = self.window
        if path.suffix.casefold() != ".nexus":
            path = path.with_name(path.name + ".nexus")
        expected = self.known[1] if self.known and self.known[0] == path and not replace else None
        network = saving.on_network(path)
        try:
            if network:
                with tempfile.TemporaryDirectory(prefix="nexus-save-", ignore_cleanup_errors=True) as folder:
                    finished = Path(folder) / "project.nexus"
                    project = self._write(finished, path.stem)
                    self._wait(path, lambda job: saving.put(finished, path, job.cancel, expected))
                    self.known = (path, saving.identity(finished))
            else:
                saving.check_unchanged(path, expected)
                project = self._write(path, path.stem)
                self.remember(path)
        except saving.Changed:
            return self._changed(path)
        except (ValueError, OSError, saving.Stopped) as error:
            if network:
                return self._failed(path, error)
            window.report_error(f"Could not save project: {error}")
            return False
        window.project_path, window.project_id, window.created_at = path, project.project_id, project.created_at
        window.dirty = False
        window._remember_recent_project(path)
        window._update_window_title()
        window.statusBar().showMessage(f"Saved {path.name}" + (f" in {path.parent}" if network else ""), 4000)
        return True

    def _write(self, path: Path, name: str):
        window = self.window
        return save_scene_project(path, name=name, scene=window.scene, project_id=window.project_id,
                                  created_at=window.created_at, viewport_layout=window.layout,
                                  display_unit=window.display_unit, assets=window._project_assets,
                                  media_types=window._project_media_types,
                                  source_documents=tuple(window._source_documents))

    def _wait(self, path: Path, work):
        """Do slow network work without freezing the window. Raises what the work raised."""
        errors = []

        def run(job):
            try:
                work(job)
            except Exception as error:  # noqa: BLE001 - raised again below
                errors.append(error)

        job = Job(run)
        loop, timer = QEventLoop(), QTimer()
        timer.timeout.connect(lambda: job.done and loop.quit())
        timer.start(20)
        QTimer.singleShot(_SHOW_AFTER, loop, loop.quit)
        loop.exec(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
        if not job.done:
            window = QProgressDialog(f"Saving {path.name} to\n{path.parent}", "Stop Waiting", 0, 0, self.window)
            window.setWindowTitle("Saving")
            window.setWindowModality(Qt.WindowModality.ApplicationModal)
            window.setMinimumDuration(0)
            window.canceled.connect(loop.quit)
            window.show()
            loop.exec()
            window.canceled.disconnect()
            window.close()
            window.deleteLater()
        timer.stop()
        if not job.done:
            job.cancel.set()  # the file is not exchanged any more when the network answers later
            raise saving.Stopped
        if errors:
            raise errors[0]

    # --- questions ---

    def _ask(self, text: str, more: str, *buttons: str) -> str:
        """The last button is also the answer when the question is closed."""
        box = QMessageBox(QMessageBox.Icon.Warning, "Save Project", text, parent=self.window)
        box.setInformativeText(more)
        made = [box.addButton(label, QMessageBox.ButtonRole.RejectRole if label == buttons[-1]
                              else QMessageBox.ButtonRole.AcceptRole) for label in buttons]
        box.setDefaultButton(made[0])
        box.setEscapeButton(made[-1])
        box.exec()
        return box.clickedButton().text() if box.clickedButton() in made else buttons[-1]

    def _changed(self, path: Path) -> bool:
        answer = self._ask(f"{path.name} was changed by someone else since you opened it.",
                           "Save yours under the next number to keep both.",
                           "Save Next Number", "Replace Theirs", "Cancel")
        if answer == "Save Next Number":
            return self.save_next_number()
        return answer == "Replace Theirs" and self.save(path, replace=True)

    def _failed(self, path: Path, error: BaseException) -> bool:
        window = self.window
        try:
            window.auto_recovery_store.write(**window._snapshot_payload())
            kept = "Your work is safe: a copy is on this computer, under File > Restore Autosave."
        except (ValueError, OSError):
            kept = "Your changes are only in this open window. Do not close Nexus before they are saved."
        answer = self._ask(f"{path.name} could not be saved in\n{path.parent}", f"{saving.reason(error)}\n\n{kept}",
                           "Try Again", "Save Somewhere Else", "Cancel")
        if answer == "Try Again":
            return self.save(path) if path != window.project_path else self.save_again()
        return answer == "Save Somewhere Else" and window.save_project_as()


class SavingPage(QWidget):
    """Preferences > Saving."""

    def __init__(self, parent, settings, notice):
        super().__init__(parent)
        self.settings = settings
        form = QFormLayout(self)
        self.minutes = QComboBox(self)
        self.minutes.addItem("Off", 0)
        for minutes in AUTOSAVE_MINUTES:
            self.minutes.addItem(f"Every {minutes} minutes", minutes)
        self.keep = QSpinBox(self)
        self.keep.setRange(1, 20)
        self.keep.setSuffix(" copies")
        self.folder = QLineEdit(self)
        self.folder.setPlaceholderText("Only on this computer")
        self.folder.setClearButtonEnabled(True)
        browse = QPushButton("Choose…", self)
        browse.setAutoDefault(False)
        browse.clicked.connect(lambda _checked=False: self._choose())
        row = QHBoxLayout()
        row.addWidget(self.folder, 1)
        row.addWidget(browse)
        self.increment = QCheckBox("Increment on Save", self)
        self.increment.setToolTip("Every Save makes a new file: House01, House02, House03. Older ones stay")
        form.addRow("Autosave", self.minutes)
        form.addRow("Keep the newest", self.keep)
        form.addRow("Also copy autosaves to", row)
        form.addRow(notice("Autosave keeps separate copies and never changes your project file. The second place can be "
                           "another drive or a folder on another computer. If it is switched off, the copy on this "
                           "computer is still made."))
        form.addRow(self.increment)
        form.addRow(notice("Every Save then makes a new file with the next number, so you can go back to an older one."))
        self.show_values(settings.value)

    def show_values(self, value):
        enabled = value(ENABLED, True) not in (False, "false")
        self.minutes.setCurrentIndex(max(0, self.minutes.findData(int(value(MINUTES, 5)) if enabled else 0)))
        self.keep.setValue(int(value(KEEP, 5)))
        self.folder.setText(str(value(FOLDER, "") or ""))
        self.increment.setChecked(value(INCREMENT, False) not in (False, "false"))

    def _choose(self):
        folder = QFileDialog.getExistingDirectory(self, "Also copy autosaves to", self.folder.text())
        if folder:
            self.folder.setText(str(Path(folder)))

    def store(self):
        minutes = self.minutes.currentData()
        self.settings.setValue(ENABLED, minutes > 0)
        if minutes:
            self.settings.setValue(MINUTES, minutes)
        self.settings.setValue(KEEP, self.keep.value())
        self.settings.setValue(FOLDER, self.folder.text().strip())
        self.settings.setValue(INCREMENT, self.increment.isChecked())
