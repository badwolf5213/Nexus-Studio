# SPDX-License-Identifier: GPL-2.0-or-later
"""The Modifier Stack of 3ds Max: a list to click through, the newest modifier on top, the object itself below."""

from __future__ import annotations

import uuid

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import QAbstractItemView, QListWidget, QListWidgetItem, QMenu

from .edit_levels import level_id, stack, within_reach

_ID = Qt.ItemDataRole.UserRole


class ModifierList(QListWidget):
    """The rows. An index counts from the oldest modifier; the row of the object itself has no number."""

    currentIndexChanged = Signal(int)
    switched = Signal(str, bool)
    renamed = Signal(str, str)
    reordered = Signal(list)

    def __init__(self):
        super().__init__()
        self.setToolTip("Click a modifier to see its settings. Its check box turns it on or off.\n"
                        "Drag it to another place, double-click to rename it, right-click for more")
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.owner, self.shown = None, ()
        self.currentRowChanged.connect(lambda _row: self.currentIndexChanged.emit(self.currentIndex_()))
        self.itemChanged.connect(self._changed)

    # What a drop-down list offers, so the rest of the window can keep asking for it.
    def currentData(self):
        item = self.currentItem()
        return None if item is None else item.data(_ID)

    def currentIndex_(self) -> int:
        return self.findData(self.currentData())

    def findData(self, modifier_id) -> int:
        return next((i for i, row in enumerate(self.shown) if row[0] == modifier_id), -1)

    def setCurrentIndex(self, index: int):
        """Choose a modifier by its number, the oldest is 0."""
        if isinstance(index, int):
            self.setCurrentRow(len(self.shown) - 1 - index if 0 <= index < len(self.shown) else self.count() - 1)
        else:
            super().setCurrentIndex(index)

    def show_object(self, owner, modifiers, base: str | None):
        """Fill the list. The rows are reused, because this also runs while one is being changed."""
        rows = tuple((item["id"], item["name"], item["enabled"]) for item in modifiers)
        before, chosen = {row[0] for row in self.shown}, self.currentData()
        same, at_base = owner == self.owner, self.currentItem() is not None and self.currentData() is None
        blocker = QSignalBlocker(self)
        self.owner, self.shown = owner, rows
        wanted = 0 if base is None else len(rows) + 1
        while self.count() > wanted:
            self.takeItem(self.count() - 1)
        while self.count() < wanted:
            self.addItem(QListWidgetItem())
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        for index, (modifier_id, name, enabled) in enumerate(reversed(rows)):
            item = self.item(index)
            item.setData(_ID, modifier_id)
            item.setText(name)
            item.setFlags(flags | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEditable
                          | Qt.ItemFlag.ItemIsDragEnabled)
            item.setCheckState(Qt.CheckState.Checked if enabled else Qt.CheckState.Unchecked)
        if wanted:
            item = self.item(wanted - 1)
            item.setText(base)
            item.setData(_ID, None)
            item.setData(Qt.ItemDataRole.CheckStateRole, None)
            item.setFlags(flags)
        new = [row[0] for row in rows if row[0] not in before]
        if same and len(new) == 1 and len(rows) == len(before) + 1:
            chosen, at_base = new[0], False  # the one just added, as in 3ds Max
        index = self.findData(chosen)
        if index >= 0:
            self.setCurrentIndex(index)
        elif wanted:
            self.setCurrentRow(wanted - 1 if same and at_base else 0)
        del blocker
        self._fit()

    def _fit(self):
        rows = min(8, max(3, self.count()))
        height = max(self.sizeHintForRow(0), self.fontMetrics().height() + 4)
        self.setFixedHeight(rows * height + 2 * self.frameWidth() + 2)

    def _changed(self, item):
        row = next((row for row in self.shown if row[0] == item.data(_ID)), None)
        if row is None:
            return
        enabled, name = item.checkState() == Qt.CheckState.Checked, item.text().strip()
        if enabled != row[2]:
            self.switched.emit(row[0], enabled)
        elif name != row[1]:
            self.renamed.emit(row[0], name)

    def dropEvent(self, event):
        """Only report the new order. The list is filled again once the object has it."""
        moved = self.currentRow()
        spot = event.position().toPoint()
        over = self.itemAt(spot)
        target = self.count() if over is None else self.row(over)
        if over is not None and spot.y() > self.visualItemRect(over).center().y():
            target += 1
        event.setDropAction(Qt.DropAction.IgnoreAction)  # otherwise the list takes the dragged row out
        event.accept()
        self.move_row(moved, target)

    def move_row(self, moved: int, target: int):
        """Put a row in front of another one. Nothing goes below the object itself."""
        ids = [row[0] for row in reversed(self.shown)]
        if not 0 <= moved < len(ids):
            return
        one = ids[moved]
        target = min(max(target, 0), len(ids))
        ids.insert(target, one)
        del ids[moved if target > moved else moved + 1]
        if ids != [row[0] for row in reversed(self.shown)]:
            self.reordered.emit(ids[::-1])


class ModifierActions:
    """What the list and its buttons do. One per window."""

    def __init__(self, window):
        self.window, self.list = window, window.modifier_stack
        self.list.switched.connect(lambda item, on: self.change(item, enabled=on))
        self.list.renamed.connect(self.rename)
        self.list.reordered.connect(self.reorder)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._open_menu)

    def _run(self, change) -> bool:
        """Change the rows, the oldest first. A refused change is taken back in the list."""
        obj = self.window.active_object()
        items = None if obj is None else change([{key: item[key] for key in ("id", "name", "enabled")} for item in stack(obj)])
        if items is None or self.window._run("change_stack", {"object_id": obj.id, "items": items}) is None:
            self.window._refresh_modifier_controls(self.window.active_object())
            return False
        return True

    def change(self, modifier_id: str, **values) -> bool:
        return self._run(lambda items: [{**item, **values} if item["id"] == modifier_id else item for item in items])

    def rename(self, modifier_id: str, name: str) -> bool:
        return self.change(modifier_id, name=name.strip()[:128]) if name.strip() else self._run(lambda _all: None)

    def reorder(self, ids: list[str]) -> bool:
        return self._run(lambda items: sorted(items, key=lambda item: ids.index(item["id"])))

    def remove(self, modifier_id: str) -> bool:
        return self._run(lambda items: [item for item in items if item["id"] != modifier_id])

    def move(self, modifier_id: str, delta: int) -> bool:
        """One place up in the list, or down with -1."""
        ids = [row[0] for row in self.list.shown]
        index = self.list.findData(modifier_id)
        if index < 0 or not 0 <= index + delta < len(ids):
            return False
        ids[index], ids[index + delta] = ids[index + delta], ids[index]
        return self.reorder(ids)

    def duplicate(self, modifier_id: str) -> bool:
        """A copy right above the original."""
        def change(items):
            index = self.list.findData(modifier_id)
            items.insert(index + 1, {**items[index], "id": str(uuid.uuid4()), "copy_of": modifier_id})
            return items
        return self._run(change)

    def chosen(self) -> dict | None:
        """The modifier of the highlighted row, wherever it is."""
        obj, wanted = self.window.active_object(), self.list.currentData()
        return None if obj is None or wanted is None else next(
            (item for item in stack(obj) if item["id"] == wanted), None)

    def follow(self) -> bool:
        """Somebody clicked a row: open the level where that modifier can be changed. Returns whether it did."""
        obj, wanted = self.window.active_object(), self.list.currentData()
        if obj is None or self.list.currentItem() is None or within_reach(obj, wanted):
            return False
        if self.window._run("open_modifier", {"object_id": obj.id, "modifier_id": wanted}) is None:
            self.show_level()
            return False
        return True

    def show_level(self):
        """Highlight the open Edit Poly, or the object itself, when the highlighted row is not within reach."""
        obj = self.window.active_object()
        if obj is not None and self.list.currentItem() is not None and not within_reach(obj, self.list.currentData()):
            blocker = QSignalBlocker(self.list)
            self.list.setCurrentIndex(self.list.findData(level_id(obj)))
            del blocker

    def collapse(self, modifier_id: str | None = None) -> bool:
        obj = self.window.active_object()
        if obj is None:
            return False
        result = self.window._run("collapse_modifiers", {
            "object_id": obj.id, **({} if modifier_id is None else {"modifier_id": modifier_id})})
        if result is not None:
            count = result.details["collapsed"]
            self.window.statusBar().showMessage(
                f"{count} modifier{'' if count == 1 else 's'} made permanent. Undo brings {'it' if count == 1 else 'them'} "
                "back", 8000)
        return result is not None

    def fill_collapse_menu(self, menu: QMenu):
        """Collapse To is for the chosen modifier and everything below it."""
        menu.clear()
        menu.setToolTipsVisible(True)
        item = self.chosen()
        one = menu.addAction("Collapse To", lambda: self.collapse(self.list.currentData()))
        one.setToolTip("Make the chosen modifier and the ones below it permanent. The ones above it stay")
        one.setEnabled(item is not None)
        every = menu.addAction("Collapse All", lambda: self.collapse())
        every.setToolTip("Make all modifiers permanent. The object becomes an Editable Poly")
        obj = self.window.active_object()
        every.setEnabled(obj is not None and bool(stack(obj)))

    def menu(self) -> QMenu:
        """For a right-click on the chosen row."""
        menu, chosen, item = QMenu(self.list), self.list.currentData(), self.chosen()
        if item is not None:
            menu.addAction("Rename", lambda: self.list.editItem(self.list.currentItem()))
            menu.addAction("Turn Off" if item["enabled"] else "Turn On",
                           lambda: self.change(chosen, enabled=not item["enabled"]))
            copying = menu.addAction("Make a Copy", lambda: self.duplicate(chosen))
            copying.setEnabled(item["type"] not in ("extrude", "lathe", "sweep", "loft", "wall", "railing", "roof"))
            menu.addSeparator()
        more = QMenu(menu)
        self.fill_collapse_menu(more)
        for action in more.actions():
            menu.addAction(action)
        menu.setToolTipsVisible(True)
        if item is not None:
            menu.addSeparator()
            menu.addAction("Delete", self.window.remove_modifier)
        return menu

    def _open_menu(self, spot):
        row = self.list.itemAt(spot)
        if row is not None:
            self.list.setCurrentItem(row)
            self.menu().exec(self.list.viewport().mapToGlobal(spot))
