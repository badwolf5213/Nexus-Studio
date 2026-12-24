# SPDX-License-Identifier: GPL-2.0-or-later
"""Which way the handles point: the Reference Coordinate System list of 3ds Max."""

from __future__ import annotations

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import QComboBox

from .viewport_render import object_world_axes, view_axes

WORLD = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
SPACES = (("world", "World", "The handles always point the same way: X and Y flat, Z up"),
          ("local", "Local", "The handles turn along with the object"),
          ("view", "View", "In flat views X points right and Y points up on the screen. "
                           "In Perspective this is the same as World"),
          ("parent", "Parent", "The handles point along the object this one is linked to. "
                               "Without a link this is the same as World"))


class AxisTools:
    """One per window. As in 3ds Max every tool remembers its own choice."""

    def __init__(self, window):
        self.window = window
        self.chosen = {"move": "local", "rotate": "local", "scale": "local"}
        self.combo = None

    def build(self) -> QComboBox:
        self.combo = QComboBox()
        for index, (key, label, tip) in enumerate(SPACES):
            self.combo.addItem(label, key)
            self.combo.setItemData(index, tip, Qt.ItemDataRole.ToolTipRole)
        self.combo.currentIndexChanged.connect(lambda index: self.choose(self.combo.itemData(index)))
        self.refresh()
        return self.combo

    def _tool(self) -> str:
        tool = self.window.transform_tool.currentData()
        return tool if tool in self.chosen else "move"

    def _fixed(self) -> bool:
        """Whole objects only have sizes along their own axes; any other way would skew them."""
        return self._tool() == "scale" and self.window.scene.selection_mode == "object"

    def space(self) -> str:
        return "local" if self._fixed() else self.chosen[self._tool()]

    def choose(self, space: str):
        window = self.window
        if window._move_drag is not None:
            window._cancel_transform_drag()
        self.chosen[self._tool()] = space
        self.refresh()
        window._schedule_session_save()
        for canvas in window._canvases.values():
            canvas.update()

    def refresh(self):
        if self.combo is None:
            return
        blocker = QSignalBlocker(self.combo)
        self.combo.setCurrentIndex(self.combo.findData(self.space()))
        del blocker
        self.combo.setEnabled(not self._fixed())
        self.combo.setToolTip("Whole objects always scale along their own axes" if self._fixed() else
                              "Which way the handles point. Move, Rotate and Scale each remember their own choice")

    def load(self, settings):
        for tool in self.chosen:
            value = str(settings.value(f"standalone/axes_{tool}", "local"))
            self.chosen[tool] = value if value in {key for key, _label, _tip in SPACES} else "local"
        self.refresh()

    def save(self, settings):
        for tool, space in self.chosen.items():
            settings.setValue(f"standalone/axes_{tool}", space)

    def axes(self, state, object_id: str):
        """Return the three world directions of the handles in one view."""
        space, scene = self.space(), self.window.scene
        if space == "local":
            return object_world_axes(scene, object_id)
        if space == "parent" and scene.objects[object_id].parent_id:
            return object_world_axes(scene, scene.objects[object_id].parent_id)
        if space == "view" and state.view_type != "perspective":
            right, up, forward = view_axes(state)
            return right, up, tuple(-value for value in forward)
        return WORLD
