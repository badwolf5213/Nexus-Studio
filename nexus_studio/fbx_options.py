# SPDX-License-Identifier: GPL-2.0-or-later
"""The small window that asks how to write an FBX file, like the FBX Export window of 3ds Max."""

from __future__ import annotations

from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QVBoxLayout

_KEY = "standalone/fbx_export/"


class FbxOptions(QDialog):
    def __init__(self, parent, settings, *, pictures: bool, animation: bool):
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle("FBX Export")
        layout = QVBoxLayout(self)
        intro = QLabel("The usual settings are fine for 3ds Max and Blender. Just click Export.")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.embed = self._check("Embed Media", "embed", True,
                                 "Put the pictures inside the FBX file. Off: they are saved next to it")
        self.embed.setVisible(pictures)
        self.animation = self._check("Animation", "animation", True,
                                     "Also write the animations made for the skeletons of these models")
        self.animation.setVisible(animation)
        self.triangulate = self._check("Triangulate", "triangulate", False,
                                       "Cut every polygon into triangles. Only for programs that ask for it")
        self.up_axis = QComboBox()
        self.up_axis.addItem("Z-up (3ds Max, Blender)", "Z")
        self.up_axis.addItem("Y-up (Maya, Unity)", "Y")
        self.up_axis.setCurrentIndex(max(0, self.up_axis.findData(settings.value(_KEY + "up_axis", "Z"))))
        self.up_axis.setToolTip("Which direction is up in the other program. Most programs turn the model by themselves")
        form = QFormLayout()
        form.addRow("Up Axis", self.up_axis)
        for box in (self.embed, self.animation, self.triangulate):
            layout.addWidget(box)
        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Export")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _check(self, text: str, key: str, usual: bool, tip: str) -> QCheckBox:
        box = QCheckBox(text)
        box.setChecked(str(self.settings.value(_KEY + key, usual)).casefold() in ("true", "1"))
        box.setToolTip(tip)
        return box

    def choices(self) -> dict:
        """What to pass to ``export_fbx``; also remembered for the next time."""
        chosen = {"embed": self.embed.isChecked(), "animation": self.animation.isChecked(),
                  "triangulate": self.triangulate.isChecked(), "up_axis": self.up_axis.currentData()}
        for key, value in chosen.items():
            self.settings.setValue(_KEY + key, value)
        return chosen
