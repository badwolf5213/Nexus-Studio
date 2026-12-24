# SPDX-License-Identifier: GPL-2.0-or-later
"""Smoothing buttons: the Smooth row in the views and the Smoothing section on the Modify tab."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDoubleSpinBox, QFormLayout, QGridLayout, QInputDialog, QLabel, QPushButton, QSizePolicy, QToolButton,
    QVBoxLayout, QWidget,
)

from .smoothing import DEFAULT_ANGLE, auto_groups

_LIVE_FACES = 60_000  # heavier selections update when the mouse button is released
MODES = (("auto", "Auto Smooth", "Round off gentle corners and keep the sharp ones. Angle decides which is which."),
         ("smooth", "Make Smooth", "Blend the selected polygons, or the whole object, into one rounded surface"),
         ("sharp", "Make Sharp", "Give the selected polygons, or the whole object, hard edges. This is Clear All in 3ds Max."))


class SmoothingTools:
    """What the Smooth controls act on, shared by the views and the Modify tab."""

    def __init__(self, window):
        self.window = window
        self.on = False  # the second row in the view is open
        self._before = None

    def target(self):
        """Return (object ids, polygons or None for all of them), or ``None`` with nothing to smooth."""
        scene = self.window.scene
        if scene.selection_mode == "face":
            obj = scene.objects.get(scene.component_object_id)
            faces = list(scene.selected_face_indices)
            return ([obj.id], faces) if obj is not None and faces else None
        chosen = [item for item in scene.selected_object_ids if item in scene.objects]
        return (chosen, None) if chosen else None

    def apply(self, mode: str):
        target = self.target()
        if target is None:
            self.window.statusBar().showMessage(
                "Select the polygons to smooth first, or go back to the Object level for the whole object.", 6000)
            return
        parameters = {"object_ids": target[0], "mode": mode}
        if mode == "auto":
            parameters["angle"] = self.window.smooth_angle.value()
        if target[1] is not None:
            parameters["face_indices"] = target[1]
        result = self.window._run("set_smoothing", parameters)
        if result is not None:
            count = result.details["polygons"]
            done = {"auto": "Auto Smooth done", "smooth": "Made smooth", "sharp": "Made sharp"}[mode]
            self.window.statusBar().showMessage(f"{done}: {count:,} polygon{'' if count == 1 else 's'}", 4000)

    # -- dragging Angle in a view: the result shows while dragging, and counts as one step for Undo

    def begin_angle(self):
        self._before = []
        target = self.target()
        if target is None or getattr(self.window, "_read_only_assets", False):
            return
        objects = [self.window.scene.objects[item] for item in target[0]]
        if (sum(len(obj.mesh.faces) for obj in objects) <= _LIVE_FACES
                and not any(obj.id in self.window.scene.protected_components for obj in objects)):
            self._before = [(obj.mesh, obj.mesh.face_smoothing, target[1]) for obj in objects]

    def drag_angle(self, value: float):
        self.window.smooth_angle.setValue(value)
        for mesh, earlier, faces in self._before:
            mesh.face_smoothing = auto_groups(mesh.vertices, mesh.faces, self.window.smooth_angle.value(),
                                              faces, earlier)
        if self._before:
            self.window._refresh_transform_preview()

    def _restore(self):
        for mesh, earlier, _faces in self._before or ():
            mesh.face_smoothing = earlier
        self._before = None

    def finish_angle(self, moved: bool):
        self._restore()
        if moved:
            self.apply("auto")

    def cancel_angle(self):
        self._restore()
        self.window._refresh_transform_preview()


class SmoothingPanel(QWidget):
    """Auto Smooth, Make Smooth, Make Sharp and the 32 groups."""

    def __init__(self, window):
        super().__init__()
        self.window = window
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        form = QFormLayout()
        window.smooth_angle = QDoubleSpinBox()
        window.smooth_angle.setRange(0.0, 180.0)
        window.smooth_angle.setDecimals(1)
        window.smooth_angle.setSingleStep(5.0)
        window.smooth_angle.setSuffix("°")
        window.smooth_angle.setValue(DEFAULT_ANGLE)
        window.smooth_angle.setToolTip("Corners up to this angle look round after Auto Smooth. Sharper corners stay hard.")
        form.addRow("Angle", window.smooth_angle)
        layout.addLayout(form)
        for mode, label, tip in MODES:
            button = QPushButton(label)
            button.setToolTip(tip)
            button.clicked.connect(lambda checked=False, chosen=mode: window.smoothing_tools.apply(chosen))
            layout.addWidget(button)
        self.note = QLabel()
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.group_box = QWidget()
        grid = QGridLayout(self.group_box)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(2)
        self.groups = []
        for number in range(1, 33):
            button = QToolButton()
            button.setText(str(number))
            button.setCheckable(True)
            button.setMinimumWidth(26)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            button.setStyleSheet("QToolButton { padding: 3px 0px; } "
                                 "QToolButton:checked { background: #1f9a8e; color: #ffffff; } "
                                 "QToolButton[partly=\"true\"] { border: 1px solid #ffb347; }")
            button.clicked.connect(lambda checked, group=number: self._toggled(group, checked))
            grid.addWidget(button, (number - 1) // 8, (number - 1) % 8)
            self.groups.append(button)
        layout.addWidget(self.group_box)
        self.select_button = QPushButton("Select By Group")
        self.select_button.setToolTip("Pick a group number and select every polygon that uses it")
        self.select_button.clicked.connect(self.select_by_group)
        layout.addWidget(self.select_button)

    def select_by_group(self):
        scene = self.window.scene
        obj = scene.objects.get(scene.active_object_id)
        used = 0
        for mask in obj.mesh.face_smoothing if obj is not None else ():
            used |= mask
        numbers = [str(number + 1) for number in range(32) if used >> number & 1]
        if not numbers:
            self.window.statusBar().showMessage("No smoothing groups here yet. Try Auto Smooth first.", 5000)
            return
        number, accepted = QInputDialog.getItem(self, "Select By Group", "Smoothing group", numbers, 0, False)
        if not accepted:
            return
        bit = 1 << (int(number) - 1)
        chosen = [index for index, mask in enumerate(obj.mesh.face_smoothing) if mask & bit]
        self.window.set_edit_level("face")
        scene.set_component_selection(obj.id, "face", chosen)
        self.window.refresh_scene()

    def _toggled(self, group: int, on: bool):
        target = self.window.smoothing_tools.target()
        if target is not None and target[1]:
            self.window._run("toggle_smoothing_group", {
                "object_id": target[0][0], "face_indices": target[1], "group": group, "on": on})
        self.refresh()

    def refresh(self):
        scene = self.window.scene
        target = self.window.smoothing_tools.target()
        shown = target is not None and target[1] is not None
        self.group_box.setVisible(shown)
        self.note.setText(
            "Smoothing groups of the selected polygons. Polygons that share a number blend together. "
            "An orange border means only some of them use it." if shown else
            "The buttons work on the whole object. Select polygons to smooth just those, or to pick from 32 groups.")
        if not shown:
            return
        masks = scene.objects[target[0][0]].mesh.face_smoothing
        chosen = [masks[index] for index in target[1]] if masks else [0]
        everyone, anyone = chosen[0], 0
        for mask in chosen:
            everyone &= mask
            anyone |= mask
        for number, button in enumerate(self.groups):
            on, partly = bool(everyone >> number & 1), bool((anyone & ~everyone) >> number & 1)
            button.setChecked(on)
            if button.property("partly") != partly:
                button.setProperty("partly", partly)
                button.style().unpolish(button)
                button.style().polish(button)
