# SPDX-License-Identifier: GPL-2.0-or-later
"""The Layers list under the Scene Explorer, and the menu entries for freezing and layers."""

from __future__ import annotations

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QGridLayout, QHeaderView, QLabel, QMenu, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
    QWidget,
)

from .groups import selection_targets
from .layers import MAIN, all_layers, frozen_object_ids, layer, layer_of, objects_in
from .viewport_render import hidden_object_ids

_SHOW, _FREEZE = 1, 2
_ID = Qt.ItemDataRole.UserRole


class LayerPanel(QWidget):
    """One per window. New objects go to the highlighted layer."""

    def __init__(self, window):
        super().__init__()
        self.window, self.loading = window, False
        self._structure = None
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        note = QLabel("New objects go to the highlighted layer.")
        note.setWordWrap(True)
        box.addWidget(note)
        self.list = QTreeWidget()
        self.list.setRootIsDecorated(False)
        self.list.setHeaderLabels(["Layer", "Show", "Freeze"])
        header = self.list.header()
        header.setStretchLastSection(False)
        header.setMinimumSectionSize(30)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in (_SHOW, _FREEZE):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self.list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.list.setMinimumHeight(90)
        self.list.currentItemChanged.connect(self._activated)
        self.list.itemChanged.connect(self._changed)
        self.list.itemDoubleClicked.connect(lambda item, column: self.rename() if column == 0 else None)
        box.addWidget(self.list, 1)
        grid, self.buttons = QGridLayout(), {}
        for index, (key, label, tip, action) in enumerate((
                ("new", "New Layer", "Make a layer. The selected objects go into it", self.add),
                ("move", "Move Here", "Move the selected objects into the highlighted layer", self.move_here),
                ("select", "Select All", "Select everything in the highlighted layer", self.select),
                ("rename", "Rename", "Give the highlighted layer another name", self.rename),
                ("delete", "Delete", "Remove the highlighted layer. Its objects stay, and move to Main", self.delete))):
            button = QPushButton(label)
            button.setToolTip(tip)
            button.clicked.connect(lambda _checked=False, run=action: run())
            grid.addWidget(button, index // 2, index % 2)
            self.buttons[key] = button
        box.addLayout(grid)

    # -- what is chosen -------------------------------------------------------

    def active(self) -> str:
        return self.window.scene.active_layer_id or MAIN

    def _chosen(self) -> list[str]:
        scene = self.window.scene
        return [item for item in scene.selected_object_ids if item in scene.objects]

    # -- buttons --------------------------------------------------------------

    def _say(self, text: str):
        self.window.statusBar().showMessage(text, 8000)

    def add(self):
        chosen = self._chosen()
        done = self.window._run("add_layer", {"object_ids": chosen})
        if done is not None:
            self._say(f"{done.details['name']} is ready" + (
                f", with {_count(len(chosen))} in it." if chosen else ". New objects go into it.")
                + " Double-click its name to change it.")

    def move_here(self, layer_id: str | None = None):
        chosen, wanted = self._chosen(), layer_id or self.active()
        if not chosen:
            self._say("Select the objects to move first.")
        elif self.window._run("move_to_layer", {"object_ids": chosen, "layer_id": wanted}) is not None:
            self._say(f"Moved {_count(len(chosen))} to {layer(self.window.scene, wanted).name}.")

    def select(self):
        window, scene = self.window, self.window.scene
        window._leave_view_tools()
        found = selection_targets(scene, objects_in(scene, self.active()))
        scene.set_object_selection(found, found[-1] if found else None)
        window.mark_dirty()
        window.refresh_scene()
        if found and not scene.selected_object_ids:
            self._say("Everything in this layer is frozen, so it cannot be selected.")
        elif not found:
            self._say("There is nothing in this layer yet.")

    def rename(self):
        item = self.list.currentItem()
        if item is not None and item.data(0, _ID) != MAIN:
            self.list.editItem(item, 0)

    def delete(self):
        name = layer(self.window.scene, self.active()).name
        if self.window._run("delete_layer", {"layer_id": self.active()}) is not None:
            self._say(f"{name} is gone. Its objects are in Main now.")

    # -- the list -------------------------------------------------------------

    def _activated(self, item, _before):
        if self.loading or item is None:
            return
        wanted = item.data(0, _ID)
        self.window.scene.active_layer_id = None if wanted == MAIN else wanted
        self.window.mark_dirty()
        self.refresh()

    def _changed(self, item, column: int):
        if self.loading:
            return
        layer_id, scene = item.data(0, _ID), self.window.scene
        known = layer(scene, layer_id)
        on = item.checkState(column) == Qt.CheckState.Checked if column else False
        settings = ({"name": item.text(0)} if column == 0 else {"hidden": not on} if column == _SHOW else {"frozen": on})
        if any(getattr(known, key) != value for key, value in settings.items()):
            self.window._run("change_layer", {"layer_id": layer_id, "settings": settings})
        self.refresh()  # a refused change goes back

    def refresh(self):
        """Match the list to the scene. Rows are only made anew when layers came or went."""
        scene, items = self.window.scene, all_layers(self.window.scene)
        self.loading, blocker = True, QSignalBlocker(self.list)
        try:
            structure = [item.id for item in items]
            if structure != self._structure:
                self.list.clear()
                for item in items:
                    row = QTreeWidgetItem([item.name])
                    row.setData(0, _ID, item.id)
                    flags = row.flags() | Qt.ItemFlag.ItemIsUserCheckable
                    row.setFlags(flags if item.id == MAIN else flags | Qt.ItemFlag.ItemIsEditable)
                    self.list.addTopLevelItem(row)
                self._structure = structure
            for index, item in enumerate(items):
                row = self.list.topLevelItem(index)
                if row.text(0) != item.name:
                    row.setText(0, item.name)
                for column, on in ((_SHOW, not item.hidden), (_FREEZE, item.frozen)):
                    row.setCheckState(column, Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
                row.setToolTip(0, f"{item.name}: {_count(len(objects_in(scene, item.id)))}")
                row.setToolTip(_SHOW, "Show or hide everything in this layer")
                row.setToolTip(_FREEZE, "Frozen objects stay in sight, but cannot be selected or changed")
                if item.id == self.active():
                    self.list.setCurrentItem(row)
        finally:
            del blocker
            self.loading = False
        chosen, own = bool(self._chosen()), self.active() != MAIN
        self.buttons["move"].setEnabled(chosen)
        self.buttons["rename"].setEnabled(own)
        self.buttons["delete"].setEnabled(own)

    # -- menus ----------------------------------------------------------------

    def freeze_selected(self):
        chosen = self._chosen()
        if not chosen:
            self.window.report_error("Select one or more objects first.")
        elif self.window._run("set_objects_frozen", {"object_ids": chosen, "frozen": True}) is not None:
            self._say(f"Froze {_count(len(chosen))}. Display > Unfreeze All Objects frees everything again.")

    def freeze_unselected(self):
        chosen = set(self._chosen())
        others = [item for item, obj in self.window.scene.objects.items() if item not in chosen and not obj.frozen]
        if not chosen:
            self.window.report_error("Select what should stay free first.")
        elif others and self.window._run("set_objects_frozen", {"object_ids": others, "frozen": True}) is not None:
            self._say(f"Froze {_count(len(others))}. Unfreeze All frees everything again.")

    def unfreeze_all(self):
        done = self.window._run("unfreeze_all", {})
        if done is not None:
            count = done.details["unfrozen_count"]
            self._say(f"{_count(count)} can be selected again." if count else "Nothing was frozen.")

    def fill_menu(self, menu: QMenu):
        """For the right-click menu of the selected objects."""
        menu.addAction("Freeze Selected", self.freeze_selected).setToolTip(
            "Keep them in sight, but not to be selected or changed")
        menu.addAction("Unfreeze All Objects", self.unfreeze_all)
        below = menu.addMenu("Move to Layer")
        for item in all_layers(self.window.scene):
            below.addAction(item.name.replace("&", "&&"), lambda chosen=item.id: self.move_here(chosen))
        below.addSeparator()
        below.addAction("New Layer", self.add)

    def frozen_menu(self, menu: QMenu, object_id: str) -> QMenu:
        """For a frozen object in the Scene Explorer."""
        window, own = self.window, layer_of(self.window.scene, object_id)
        if own.frozen:
            menu.addAction(f"Unfreeze the Layer {own.name}".replace("&", "&&"), lambda: window._run(
                "change_layer", {"layer_id": own.id, "settings": {"frozen": False}}))
        else:
            menu.addAction("Unfreeze", lambda: window._run(
                "set_objects_frozen", {"object_ids": [object_id], "frozen": False}))
        menu.addAction("Unfreeze All Objects", self.unfreeze_all)
        return menu

    def bring_back_menu(self, menu: QMenu) -> QMenu:
        """For a right-click on nothing: free or show what cannot be clicked."""
        scene = self.window.scene
        if frozen_object_ids(scene):
            menu.addAction("Unfreeze All Objects", self.unfreeze_all)
        if hidden_object_ids(scene):
            menu.addAction("Unhide All Objects", lambda: self.window._run("unhide_all", {}))
        return menu

    def is_frozen(self, object_id: str) -> bool:
        return object_id in frozen_object_ids(self.window.scene)


def _count(number: int) -> str:
    return f"{number} object{'' if number == 1 else 's'}"
