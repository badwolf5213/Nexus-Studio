# SPDX-License-Identifier: GPL-2.0-or-later
"""Cloth Simulation controls that fit a chosen garment to the Ruth2 or Roth2 body."""
from __future__ import annotations

import threading

try:
    from PySide6.QtCore import QObject, QRunnable, Signal, Slot
    from PySide6.QtWidgets import QComboBox, QFormLayout, QHBoxLayout, QLabel, QPushButton, QWidget
except ImportError as exc:  # pragma: no cover - requires optional desktop dependency
    raise RuntimeError(
        "The Nexus standalone desktop needs PySide6. Install the optional UI dependency "
        "from requirements-standalone-ui.txt."
    ) from exc

from .garment_cloth import fit_garment_to_body
from .garments import ANY, GARMENTS
from .ready_made_weights import BODIES
from .scene import Scene

_CHOOSE = "Choose a garment, select its mesh, then click Fit Garment to Body."


def garment_combo(first_label: str) -> QComboBox:
    """Build the garment list used by both ready-made weights and cloth."""
    combo = QComboBox()
    combo.addItem(first_label, ANY)
    for key, garment in GARMENTS.items():
        combo.addItem(garment.label, key)
    return combo


class _GarmentClothSignals(QObject):
    completed = Signal(object, object, object, bool)
    progress = Signal(object, int, int, str)


class _GarmentClothWorker(QRunnable):
    """Settle the cloth from a project snapshot without touching the open scene."""

    def __init__(self, scene_data, parameters, receiver, progress_receiver):
        super().__init__()
        self.scene_data = scene_data
        self.parameters = parameters
        self.cancel_event = threading.Event()
        self.signals = _GarmentClothSignals()
        self.signals.completed.connect(receiver)
        self.signals.progress.connect(progress_receiver)

    @Slot()
    def run(self):
        try:
            result = fit_garment_to_body(
                Scene.from_dict(self.scene_data), **self.parameters, cancel_event=self.cancel_event,
                progress=lambda done, total, phase: self.signals.progress.emit(self, done, total, phase))
            self.signals.completed.emit(self, result, None, False)
        except Exception as exc:
            self.signals.completed.emit(
                self, None, str(exc) or type(exc).__name__, self.cancel_event.is_set())


class GarmentClothPanel(QWidget):
    """Garment, body and one button; the result is a single undoable step."""

    def __init__(self, window):
        super().__init__()
        self.window = window
        self._worker = None
        self._generation = None
        form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.garment = garment_combo("Choose a garment…")
        self.garment.currentIndexChanged.connect(self._garment_changed)
        form.addRow("Garment", self.garment)
        self.body = QComboBox()
        for body, details in BODIES.items():
            for feet in details.feet:
                kind = "Female" if body == "ruth2" else "Male"
                extra = f", {feet.title()} feet" if len(details.feet) > 1 else ""
                self.body.addItem(f"{kind} ({details.label}{extra})", (body, feet))
        form.addRow("Body", self.body)
        buttons = QHBoxLayout()
        self.fit_button = QPushButton("Fit Garment to Body")
        self.fit_button.clicked.connect(self.start)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(lambda: self.stop("Cancelled. Nothing was changed."))
        buttons.addWidget(self.fit_button)
        buttons.addWidget(self.cancel_button)
        form.addRow(buttons)
        self.report = QLabel(_CHOOSE)
        self.report.setWordWrap(True)
        form.addRow(self.report)
        self._update_buttons()

    def _garment_changed(self, *_args):
        if self._worker is None:
            details = GARMENTS.get(self.garment.currentData())
            self.report.setText(_CHOOSE if details is None else f"{details.label}: {details.cloth_note}.")

    def _update_buttons(self):
        self.fit_button.setEnabled(self._worker is None)
        self.cancel_button.setEnabled(self._worker is not None)

    def start(self):
        garment = self.garment.currentData()
        target = self.window.scene.objects.get(self.window.scene.active_object_id)
        if garment == ANY:
            self.report.setText("Choose which garment this is first.")
            return
        if target is None:
            self.report.setText("Select the garment mesh in the viewport first.")
            return
        body, feet = self.body.currentData()
        self._generation = (self.window.engine, self.window.engine.generation)
        self._worker = _GarmentClothWorker(
            self.window.scene.to_dict(),
            {"target_id": target.id, "garment": garment, "body": body, "feet": feet},
            self._completed, self._progress)
        self.report.setText("Starting…")
        self._update_buttons()
        self.window._export_pool.start(self._worker)

    def stop(self, message: str = _CHOOSE):
        if self._worker is not None:
            self._worker.cancel_event.set()
            self._worker = None
        self.report.setText(message)
        self._update_buttons()

    @Slot(object, int, int, str)
    def _progress(self, worker, done, total, phase):
        if worker is self._worker:
            self.report.setText(f"{phase}… {done * 100 // total}%" if total else f"{phase}…")

    @Slot(object, object, object, bool)
    def _completed(self, worker, result, error, cancelled):
        if worker is not self._worker:
            return
        self._worker = None
        self._update_buttons()
        if cancelled or error:
            self.report.setText(
                "Cancelled. Nothing was changed." if cancelled else f"{error}.".replace("..", "."))
            return
        if self._generation != (self.window.engine, self.window.engine.generation):
            self.report.setText("The scene changed while this was working. Click the button again.")
            return
        target = self.window.scene.objects[result.target_id]
        weighted = target.skin_binding is not None
        applied = self.window._run("apply_clothing_fit_geometry", {
            "object_id": result.target_id, "vertex_indices": list(range(len(result.vertices))),
            "positions": [list(point) for point in result.vertices],
            "expected_fingerprint": result.fingerprint,
        })
        if applied is None:
            self.report.setText("Nothing was changed. Click the button again.")
            return
        details, body = GARMENTS[result.garment], BODIES[result.body]
        lines = [f"Done. {target.name} was fitted as {details.label} on {body.label}: {details.cloth_note}. "
                 "Undo takes it back."]
        if result.points_inside:
            lines.append(f"{result.points_inside:,} points are still inside the body. "
                         "A garment with more, smaller faces fits closer.")
        lines.append("It kept its weights. For the best movement, weight it again on the Avatar tab."
                     if weighted else "Next, give it weights on the Avatar tab under Ready-Made Weights.")
        self.report.setText("\n\n".join(lines))
        self.window.statusBar().showMessage(f"{target.name} fitted as {details.label}", 6000)
