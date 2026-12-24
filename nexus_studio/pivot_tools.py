# SPDX-License-Identifier: GPL-2.0-or-later
"""The Pivot controls of the Hierarchy tab, and dragging a pivot with the normal handles."""

from __future__ import annotations

import math

from PySide6.QtWidgets import QGridLayout, QGroupBox, QLabel, QPushButton, QVBoxLayout

from .operations import OperationRequest
from .pivots import blocker

BUTTONS = (("center", "Center to Object", "Put the pivot in the middle of the object"),
           ("reset", "Reset Pivot", "Put the pivot back where it was when the object was made"),
           ("object", "Align to Object", "Turn the pivot straight with the object again"),
           ("world", "Align to World", "Turn the pivot straight with the world"))
TIPS = {"move": "Drag an arrow, a square or the middle to place the pivot. The object stays still",
        "rotate": "Drag a colored ring to turn the pivot. The object stays still"}


class PivotTools:
    """One per window. While ``on``, the Move and Rotate handles change only the pivot."""

    def __init__(self, window):
        self.window = window
        self.on = False
        self.button = None

    def panel(self) -> QGroupBox:
        group = QGroupBox("Pivot")
        layout = QVBoxLayout(group)
        note = QLabel("The pivot is the point an object turns and resizes around, like the hinge of a door.")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.button = QPushButton("Affect Pivot Only")
        self.button.setCheckable(True)
        self.button.setToolTip("Turn this on, then drag the Move or Rotate handles to place the pivot. "
                               "Click again when done")
        self.button.clicked.connect(self.set_on)
        layout.addWidget(self.button)
        grid, self.buttons = QGridLayout(), {}
        for index, (action, label, tip) in enumerate(BUTTONS):
            button = QPushButton(label)
            button.setToolTip(tip)
            button.clicked.connect(lambda _checked=False, chosen=action: self.apply(chosen))
            grid.addWidget(button, index // 2, index % 2)
            self.buttons[action] = button
        layout.addLayout(grid)
        return group

    def _chosen(self) -> list[str]:
        scene = self.window.scene
        return [item for item in scene.selected_object_ids if item in scene.objects]

    def set_on(self, wanted: bool):
        window = self.window
        if wanted:
            window._leave_view_tools()
            if window.scene.selection_mode != "object":
                window.set_edit_level("object")
            if window.transform_tool.currentData() not in ("move", "rotate"):
                window._set_transform_tool("move")
        elif not self.on:
            return
        elif window._move_drag is not None and "pivot" in window._move_drag:
            window._cancel_transform_drag()
        self.on = bool(wanted)
        self.refresh()
        window._refresh_tool_row()
        window.statusBar().showMessage(
            ("Drag the handles to place the pivot. The object stays still." if self._chosen()
             else "Select an object to place its pivot.") if wanted else "", 8000 if wanted else 1)

    def refresh(self):
        if self.on and self.window.scene.selection_mode != "object":
            self.on = False
        if self.button is not None:
            self.button.setChecked(self.on)
            for button in self.buttons.values():
                button.setEnabled(bool(self._chosen()))

    # -- dragging ----------------------------------------------------------

    def begin(self) -> list[str] | None:
        """Return the objects whose pivots will follow the drag, or ``None`` with a reason shown."""
        chosen = self._chosen()
        for object_id in chosen:
            reason = blocker(self.window.scene.objects[object_id])
            if reason:
                self.window.statusBar().showMessage(f"{reason}.", 8000)
                return None
        return chosen

    def show(self, drag, operation_id: str, parameters):
        """Move only the handles while the mouse is busy."""
        origin, axes = drag["origin"], [axis[1] for axis in drag["axes"]]
        if parameters is not None and operation_id == "move_object_world":
            origin = tuple(origin[i] + parameters["delta"][i] for i in range(3))
        elif parameters is not None and operation_id == "rotate_object":
            axis = drag["axis_index"]
            angle = math.radians(parameters["delta_degrees"][axis])
            first, second = (axis + 1) % 3, (axis + 2) % 3
            a, b = axes[first], axes[second]
            axes[first] = tuple(math.cos(angle) * a[i] + math.sin(angle) * b[i] for i in range(3))
            axes[second] = tuple(math.cos(angle) * b[i] - math.sin(angle) * a[i] for i in range(3))
        # Only Local handles turn along with the pivot.
        drag["pivot"] = (origin, tuple(axes) if self.window.axis_tools.space() == "local" else None)

    def finish(self, drag, operation_id: str, parameters):
        if operation_id == "move_object_world":
            self.apply("move", parameters["delta"], drag["object_ids"])
        elif operation_id == "rotate_object_world":
            self.apply("rotate_world", parameters["turn"], drag["object_ids"])
        else:
            self.apply("rotate", parameters["delta_degrees"], drag["object_ids"])

    def apply(self, action: str, value=None, object_ids=None):
        window = self.window
        object_ids = object_ids or self._chosen()
        if not object_ids or not window._ensure_editable():
            return
        extra = {} if value is None else {"value": value}
        try:
            results = window.engine.execute_batch(
                [OperationRequest("set_pivot", {"object_id": item, "action": action, **extra}) for item in object_ids])
        except (ValueError, KeyError) as exc:
            window.report_error(str(exc.__cause__ or exc))
            return
        if any(result.details["moved"] for result in results):
            window.mark_dirty()
            window.refresh_scene()
            window.statusBar().showMessage("Pivot changed. The object stayed where it was.", 4000)
        else:
            window.statusBar().showMessage("The pivot is already there.", 4000)
