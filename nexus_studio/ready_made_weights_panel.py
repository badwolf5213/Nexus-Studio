# SPDX-License-Identifier: GPL-2.0-or-later
"""Avatar tab section for ready-made Ruth2 v4 and Roth2 v2 weights."""
from __future__ import annotations

import copy
import threading

try:
    from PySide6.QtCore import QObject, QRunnable, QSignalBlocker, Qt, Signal, Slot
    from PySide6.QtWidgets import (
        QCheckBox, QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QMessageBox, QPushButton,
    )
except ImportError as exc:  # pragma: no cover - requires optional desktop dependency
    raise RuntimeError(
        "The Nexus standalone desktop needs PySide6. Install the optional UI dependency "
        "from requirements-standalone-ui.txt."
    ) from exc

from .garment_cloth_panel import garment_combo
from .garments import ANY, GARMENTS
from .ready_made_weights import (
    BODIES, friendly_bone_name, preview_ready_made_weights, skeleton_accepts_body,
)
from .scene import Scene

_READY = ("Select one mesh, then choose a button above. Nothing changes until you click Apply.")
_CHECK_POINTS = "points-to-check"

CREDITS = """<b>Ruth2 v4</b><br>
Ruth2 Copyright 2018 by Shin Ingen and 2020 by Ada Radius.<br>
<a href="https://github.com/RuthAndRoth/Ruth2">github.com/RuthAndRoth/Ruth2</a><br><br>
<b>Roth2 v2</b><br>
Roth 2.0 Copyright 2018 by Shin Ingen and 2020 by Ada Radius.<br>
<a href="https://github.com/RuthAndRoth/Roth2">github.com/RuthAndRoth/Roth2</a><br><br>
With thanks to all RuthAndRoth contributors and the OpenSimulator Community. The mesh bodies are licensed
under the <a href="https://www.gnu.org/licenses/agpl-3.0.html">GNU AGPL, version 3 or later</a>. The Roth2 head
and the UV maps are <a href="https://creativecommons.org/licenses/by/3.0/">CC BY</a> Linden Lab. The rigs contain
components licensed CC BY 3.0 by Machinimatrix.org.<br><br>
Nexus Studio includes their shapes, bones and weights in a compact form. The bodies themselves are never added
to your scene. Weights you make here come from this data, so read the license or ask the RuthAndRoth team
before you sell or share work that uses them."""


class _ReadyMadeWeightSignals(QObject):
    completed = Signal(object, object, object, bool)
    progress = Signal(object, int, int, str)


class _ReadyMadeWeightWorker(QRunnable):
    """Work out weights from a project snapshot without touching the open scene."""

    def __init__(self, scene_data, parameters, receiver, progress_receiver):
        super().__init__()
        self.scene_data = scene_data
        self.parameters = parameters
        self.cancel_event = threading.Event()
        self.signals = _ReadyMadeWeightSignals()
        self.signals.completed.connect(receiver)
        self.signals.progress.connect(progress_receiver)

    @Slot()
    def run(self):
        try:
            preview = preview_ready_made_weights(
                Scene.from_dict(self.scene_data), **self.parameters, cancel_event=self.cancel_event,
                progress=lambda done, total, phase: self.signals.progress.emit(self, done, total, phase))
            self.signals.completed.emit(self, preview, None, False)
        except Exception as exc:
            self.signals.completed.emit(
                self, None, str(exc) or type(exc).__name__, self.cancel_event.is_set())


class ReadyMadeWeightsPanel(QGroupBox):
    """Buttons, preview choices and Apply for ready-made avatar weights."""

    def __init__(self, window):
        super().__init__("Ready-Made Weights (Ruth2 / Roth2)")
        self.window = window
        self.preview = None
        self._worker = None
        self._generation = None
        form = QFormLayout(self)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.start_buttons = {}
        for mode, heading, labels in (
                ("clothing", "Clothing: gives a garment the weights of the body under it.",
                 {"ruth2": "Weight to Female Avatar (Ruth2 v4)", "roth2": "Weight to Male Avatar (Roth2 v2)"}),
                ("avatar", "Your own avatar: gives a body you built the same weights as Ruth2 or Roth2. "
                           "It should stand in a T-pose with its feet at height 0.",
                 {"ruth2": "Use Ruth2 v4 Weights on My Female Avatar",
                  "roth2": "Use Roth2 v2 Weights on My Male Avatar"})):
            form.addRow(self._label(heading))
            if mode == "clothing":
                self.garment = garment_combo("Any clothing")
                self.garment.setToolTip("Say what the garment is, so it follows only the right parts of the body. "
                                        "A skirt, for example, hangs across both legs.")
                form.addRow("Garment", self.garment)
            for body, label in labels.items():
                button = QPushButton(label)
                button.clicked.connect(lambda _checked=False, body=body, mode=mode: self.start(body, mode))
                form.addRow(button)
                self.start_buttons[mode, body] = button
        self.feet = QComboBox()
        for name in BODIES["ruth2"].feet:
            self.feet.addItem(name.title(), name)
        self.feet.setToolTip("Choose the Ruth2 feet your clothing, shoes or avatar were made for. "
                             "Roth2 has flat feet only.")
        form.addRow("Ruth2 feet", self.feet)
        self.skeleton = QComboBox()
        self.skeleton.setToolTip("Leave this on Automatic to have the matching skeleton added for you. "
                                 "A mesh that already has a skeleton always keeps it.")
        form.addRow("Skeleton", self.skeleton)
        self.report = self._label(_READY)
        form.addRow(self.report)
        self.shown_part = QComboBox()
        self.shown_part.setToolTip("Colors the mesh by how strongly it follows the chosen body part. "
                                   "Blue is not at all, red is fully.")
        self.shown_part.currentIndexChanged.connect(self._redraw)
        form.addRow("Show weights for", self.shown_part)
        self.test_pose = QCheckBox("Show it bent in a test pose")
        self.test_pose.toggled.connect(self._redraw)
        form.addRow(self.test_pose)
        buttons = QHBoxLayout()
        self.apply_button = QPushButton("Apply")
        self.apply_button.clicked.connect(self.apply)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(lambda: self.clear("Cancelled. Nothing was changed."))
        buttons.addWidget(self.apply_button)
        buttons.addWidget(self.cancel_button)
        form.addRow(buttons)
        credits_button = QPushButton("Credits and License…")
        credits_button.clicked.connect(self.show_credits)
        form.addRow(credits_button)
        self.clear()
        self.refresh()

    @staticmethod
    def _label(text):
        label = QLabel(text)
        label.setWordWrap(True)
        return label

    # Preview -----------------------------------------------------------------

    def start(self, body: str, mode: str):
        target = self.window.scene.objects.get(self.window.scene.active_object_id)
        if target is None:
            self.clear("Select the clothing or avatar mesh in the viewport first.")
            return
        self.clear("Starting…")
        feet = self.feet.currentData() if body == "ruth2" else "flat"
        parameters = {"target_id": target.id, "body": body, "mode": mode, "feet": feet,
                      "skeleton_id": self.skeleton.currentData(),
                      "garment": self.garment.currentData() if mode == "clothing" else ANY}
        self._generation = (self.window.engine, self.window.engine.generation)
        self._worker = _ReadyMadeWeightWorker(
            self.window.scene.to_dict(), parameters, self._completed, self._progress)
        self._update_buttons()
        self.window._export_pool.start(self._worker)

    @Slot(object, int, int, str)
    def _progress(self, worker, done, total, phase):
        if worker is self._worker:
            self.report.setText(f"{phase}… {done * 100 // total}%" if total else f"{phase}…")

    @Slot(object, object, object, bool)
    def _completed(self, worker, preview, error, cancelled):
        if worker is not self._worker:
            return
        self._worker = None
        if cancelled or error:
            self.clear("Cancelled. Nothing was changed." if cancelled else f"{error}.".replace("..", "."))
            return
        if self._is_outdated(preview.target_id):
            self.clear("The scene changed while this was working. Click the button again.")
            return
        self.preview = preview
        blocker = QSignalBlocker(self.shown_part)
        if preview.check_vertices:
            self.shown_part.addItem("Points to check", _CHECK_POINTS)
        for name in preview.bone_totals():
            self.shown_part.addItem(friendly_bone_name(name), name)
        self.shown_part.setCurrentIndex(1 if preview.check_vertices else 0)
        del blocker
        self.report.setText(self._describe(preview))
        self._update_buttons()
        self._redraw()

    def _describe(self, preview) -> str:
        target, body = self.window.scene.objects[preview.target_id], BODIES[preview.body]
        feet = f" with {preview.feet.title()} feet" if len(body.feet) > 1 else ""
        kind = f" {GARMENTS[preview.garment].label.lower()}" if preview.garment != ANY else ""
        lines = [f"Preview: all {len(preview.vertex_weights):,} points of {target.name} have {body.label}{kind} "
                 f"weights{feet}, using up to 4 bones each. Typical distance from {body.name}: "
                 f"{preview.typical_distance * 100:.1f} cm."]
        if preview.check_vertices:
            lines.append(f"{len(preview.check_vertices):,} points are far from {body.name} "
                         f"(up to {preview.largest_distance * 100:.0f} cm). Choose Points to check above Apply "
                         "to see them in red.")
        lines.extend(preview.notes)
        if preview.folded_joints:
            lines.append(f"{len(preview.folded_joints)} of {body.name}'s bones are not in {preview.skeleton_name}. "
                         "Their weights went to the nearest bone above them.")
        if preview.replaces_weights:
            lines.append("Apply replaces the weights this mesh has now. Undo brings them back.")
        lines.append(f"{preview.skeleton_name} will be added." if preview.skeleton_id is None
                     else f"Skeleton: {preview.skeleton_name}.")
        return "\n\n".join(lines)

    def _is_outdated(self, target_id: str) -> bool:
        engine, generation = self._generation or (None, None)
        return (engine is not self.window.engine or generation != self.window.engine.generation
                or target_id not in self.window.scene.objects)

    def apply(self):
        preview = self.preview
        if preview is None:
            return
        body, name = BODIES[preview.body], self.window.scene.objects[preview.target_id].name
        # The preview stays until the outcome is known; _run refreshes this panel.
        result = self.window._run("apply_ready_made_weights", {
            "target_id": preview.target_id, "body": preview.body, "mode": preview.mode, "feet": preview.feet,
            "skeleton_id": preview.skeleton_id, "expected_fingerprint": preview.fingerprint,
            "vertex_weights": list(preview.vertex_weights), "garment": preview.garment,
        })
        if result is None:
            self.clear("Nothing was changed. Click the button again for a fresh preview.")
            return
        combo = self.window.rig_skeleton_combo
        combo.setCurrentIndex(combo.findData(result.details["skeleton_id"]))
        self.clear(f"Done. {name} now has {body.label} weights. Undo takes them back. "
                   "When you export a DAE, choose the Fitted Mesh or OpenSim profile.")
        self.window.statusBar().showMessage(f"{body.label} weights applied to {name}", 6000)

    def clear(self, message: str = _READY):
        if self._worker is not None:
            self._worker.cancel_event.set()
            self._worker = None
        self.preview = None
        blocker = QSignalBlocker(self.shown_part)
        self.shown_part.clear()
        del blocker
        self.test_pose.setChecked(False)
        self.report.setText(message)
        self._update_buttons()
        self._redraw()

    def refresh(self):
        """Follow scene changes: offer usable skeletons and drop an outdated preview."""
        scene = self.window.scene
        previous = self.skeleton.currentData()
        blocker = QSignalBlocker(self.skeleton)
        self.skeleton.clear()
        self.skeleton.addItem("Automatic (recommended)", None)
        for rig in sorted(scene.skeletons.values(), key=lambda item: item.name.casefold()):
            if skeleton_accepts_body(rig, "ruth2"):
                self.skeleton.addItem(rig.name, rig.id)
        self.skeleton.setCurrentIndex(max(0, self.skeleton.findData(previous) if previous else 0))
        del blocker
        if self.preview is not None and (self._is_outdated(self.preview.target_id)
                                         or scene.active_object_id != self.preview.target_id):
            self.clear("The scene or selection changed, so the preview was cleared.")

    def _update_buttons(self):
        ready, working = self.preview is not None, self._worker is not None
        for button in self.start_buttons.values():
            button.setEnabled(not working)
        self.shown_part.setEnabled(ready)
        self.test_pose.setEnabled(ready and bool(self.preview.test_pose_vertices))
        self.apply_button.setEnabled(ready)
        self.cancel_button.setEnabled(ready or working)

    # Viewport ----------------------------------------------------------------

    def _redraw(self, *_args):
        if hasattr(self.window, "_canvases"):
            self.window._refresh_weight_preview_view()

    def weight_view(self):
        """Return (object ID, view key, amount per point) while a preview is shown."""
        preview, part = self.preview, self.shown_part.currentData()
        if preview is None or part is None or self.window.scene.active_object_id != preview.target_id:
            return None
        if part == _CHECK_POINTS:
            check = set(preview.check_vertices)
            values = {index: float(index in check) for index in range(len(preview.vertex_weights))}
        else:
            values = {index: row.get(part, 0.0) for index, row in enumerate(preview.vertex_weights)}
        return preview.target_id, f"ready-made:{part}", values

    def shown_scene(self, scene: Scene) -> Scene:
        """Return the scene to draw: during a preview, the mesh is unselected and may be bent.

        Selection lines would hide the weight colors on a detailed mesh. The
        open scene is never changed; only a shallow drawing copy is.
        """
        if self.weight_view() is None:
            return scene
        shown = copy.copy(scene)
        shown.active_object_id = None
        shown.selected_object_ids = []
        target = scene.objects[self.preview.target_id]
        posed = self.preview.test_pose_vertices
        if self.test_pose.isChecked() and len(posed) == len(target.mesh.vertices):
            target = copy.copy(target)
            target.mesh = copy.copy(target.mesh)
            target.mesh.vertices = list(posed)
            shown.objects = {**scene.objects, target.id: target}
        return shown

    def show_credits(self):
        box = QMessageBox(self.window)
        box.setWindowTitle("Ruth2 and Roth2 Credits")
        box.setTextFormat(Qt.TextFormat.RichText)
        box.setText(CREDITS)
        box.exec()
