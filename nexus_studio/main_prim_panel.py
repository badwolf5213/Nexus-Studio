# SPDX-License-Identifier: GPL-2.0-or-later
"""The Main Prim box of the Nexus tab."""

from __future__ import annotations

from PySide6.QtWidgets import QLabel, QWidget

from .groups import surfaces_of
from .main_prim import main_of
from .uv_tools import _button, _column

TIP = ("When you upload several parts together, this one becomes the main (root) prim of the linked object.\n"
       "For a house, choose the floor. Every group can have its own")


class MainPrimPanel(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        layout = _column(self)
        intro = QLabel("The part that all others are linked to in-world, such as the floor of a house.")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.make = _button("Make Main Prim", "Select one part first.\n" + TIP, lambda: self.set(True))
        self.drop = _button("Clear Main Prim", "The selected part is no longer the main prim", lambda: self.set(False))
        self.note = QLabel()
        self.note.setWordWrap(True)
        for made in (self.make, self.drop, self.note):
            layout.addWidget(made)
        self.refresh()

    def chosen(self) -> str | None:
        """The one selected model, or ``None``."""
        scene = self.window.scene
        ids = scene.selected_object_ids
        return ids[0] if len(ids) == 1 and surfaces_of(scene, ids) == list(ids) else None

    def set(self, on: bool, object_id: str | None = None):
        object_id = object_id or self.chosen()
        if object_id is None:
            self.window.report_error("Select one part first. To pick one inside a group, open the group.")
        elif self.window._run("set_main_prim", {"object_id": object_id, "on": on}) is not None:
            name = self.window.scene.objects[object_id].name
            self.window.statusBar().showMessage(
                f"{name} is now the main prim" if on else f"{name} is no longer the main prim", 6000)

    def refresh(self):
        scene, item = self.window.scene, self.chosen()
        is_main = item is not None and scene.objects[item].main_prim
        self.make.setEnabled(item is not None and not is_main)
        self.drop.setEnabled(is_main)
        parts = surfaces_of(scene, scene.selected_object_ids)
        main = main_of(scene, parts)
        if is_main:
            text = f"{scene.objects[item].name} is the main prim."
        elif len(parts) > 1:
            text = (f"Exported together, {scene.objects[main].name} will be the main prim." if main else
                    "These parts have no main prim yet. Select only the part you want, and click Make Main Prim.")
        else:
            text = "" if item else "Select one part."
        self.note.setText(text)
