# SPDX-License-Identifier: GPL-2.0-or-later
"""Attach, Detach and Separate Pieces in the Modify tab."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QGridLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout,
    QWidget,
)


class AttachTools:
    """One per window. While ``on``, every click on an object joins it to the selected one."""

    def __init__(self, window):
        self.window = window
        self.on = False
        self.button = None

    def panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        note = QLabel("Attach joins objects into one. Detach splits selected polygons off.")
        note.setWordWrap(True)
        layout.addWidget(note)
        grid = QGridLayout()
        self.button = QPushButton("Attach")
        self.button.setCheckable(True)
        self.button.setToolTip("Turn this on, then click other objects in a view to join them to the selected one")
        self.button.clicked.connect(self.set_on)
        self.selected = QPushButton("Attach Selected")
        self.selected.setToolTip("Join all selected objects at once. The one you selected last keeps its name")
        self.selected.clicked.connect(self.attach_selected)
        self.detach_button = QPushButton("Detach")
        self.detach_button.setToolTip("Split the selected polygons off as their own object. "
                                      "Works at the Polygon and Element level")
        self.detach_button.clicked.connect(self.detach)
        self.separate_button = QPushButton("Separate Pieces")
        self.separate_button.setToolTip("Turn every loose piece of the object into its own object")
        self.separate_button.clicked.connect(self.separate)
        for index, button in enumerate((self.button, self.selected, self.detach_button, self.separate_button)):
            grid.addWidget(button, index // 2, index % 2)
        layout.addLayout(grid)
        return panel

    def _target(self):
        scene = self.window.scene
        obj = scene.objects.get(scene.active_object_id)
        return obj if obj is not None and not obj.group and obj.id in scene.selected_object_ids else None

    def refresh(self):
        scene, target = self.window.scene, self._target()
        if target is None:
            self.on = False
        if self.button is not None:
            self.button.setChecked(self.on)
            self.button.setEnabled(target is not None)
            self.selected.setEnabled(target is not None and len(scene.selected_object_ids) > 1)
            self.detach_button.setEnabled(scene.selection_mode == "face" and bool(scene.selected_face_indices))
            self.separate_button.setEnabled(target is not None)

    def set_on(self, wanted: bool):
        window = self.window
        if wanted:
            window._leave_view_tools()
            if window.scene.selection_mode != "object":
                window.set_edit_level("object")
        elif not self.on:
            return
        self.on = bool(wanted) and self._target() is not None
        self.refresh()
        for canvas in window._canvases.values():
            canvas._edit_gizmos._plain_cursor()
        window._refresh_tool_row()
        if wanted:
            window.statusBar().showMessage(f"Click the objects to join to {self._target().name}." if self.on
                                           else "Select one object first, then click Attach.", 8000)

    def clicked(self, object_id: str | None):
        target = self._target()
        if object_id is None or target is None or object_id == target.id:
            return
        self._attach(target, [object_id])

    def attach_selected(self):
        target = self._target()
        others = [item for item in self.window.scene.selected_object_ids if target and item != target.id]
        if others:
            self._attach(target, others)

    def _attach(self, target, others):
        name = target.name
        result = self.window._run("attach_objects", {"target_id": target.id, "object_ids": others})
        if result is not None:
            count = result.details["attached"]
            self.window.statusBar().showMessage(f"Joined {count} object{'' if count == 1 else 's'} to {name}.", 5000)

    def _ask(self, name: str):
        """Name and the two choices of the 3ds Max Detach window."""
        dialog = QDialog(self.window)
        dialog.setWindowTitle("Detach")
        form = QFormLayout(dialog)
        title = QLineEdit(name)
        title.setMaxLength(500)
        form.addRow("Name", title)
        element = QCheckBox("Keep it in this object as a loose piece")
        clone = QCheckBox("Detach a copy and leave the original")
        element.toggled.connect(lambda on: title.setEnabled(not on))
        form.addRow(element)
        form.addRow(clone)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return title.text().strip(), element.isChecked(), clone.isChecked()

    def detach(self):
        window, scene = self.window, self.window.scene
        obj = scene.objects.get(scene.component_object_id)
        if obj is None or scene.selection_mode != "face" or not scene.selected_face_indices:
            window.statusBar().showMessage("Go to the Polygon or Element level and select what to detach.", 6000)
            return
        from .joining import _free_name
        answer = self._ask(_free_name(scene, f"{obj.name}_Part"))
        if answer is None:
            return
        name, element, clone = answer
        result = window._run("detach_faces", {
            "object_id": obj.id, "face_indices": list(scene.selected_face_indices), "to_element": element,
            "keep_original": clone, **({"name": name} if name else {})})
        if result is not None:
            window.statusBar().showMessage(
                "The polygons are now a loose piece of the same object." if element else
                f"{scene.objects[scene.active_object_id].name} is now its own object, and is selected.", 6000)

    def separate(self):
        target = self._target()
        if target is None:
            return
        result = self.window._run("separate_pieces", {"object_id": target.id})
        if result is not None:
            self.window.statusBar().showMessage(f"Separated into {result.details['pieces']} objects.", 5000)
