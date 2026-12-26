# SPDX-License-Identifier: GPL-2.0-or-later
"""The Views button in the top row: one icon that opens a list with everything about the views."""

from __future__ import annotations

from PySide6.QtGui import QActionGroup
from PySide6.QtWidgets import QMenu, QToolButton

from .toolbar_icons import toolbar_icon

LAYOUTS = ((1, "Single"), (2, "2 Views"), (3, "3 Views"), (4, "Quad"))


class ViewsButton(QToolButton):
    """Shows the layout in use. Its list has the layouts, Maximize, and the side the active view shows."""

    def __init__(self, window):
        super().__init__()
        self.window = window
        self.setText("Views")
        self.setToolTip("Views\nHow many views there are, and which side the active one shows")
        self.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self)
        menu.setToolTipsVisible(True)
        self.pictures = []  # (action, name of its icon)
        self.layouts, self.sides = {}, {}
        group = QActionGroup(menu)
        for count, label in LAYOUTS:
            self.layouts[count] = self._add(menu, label, f"views_{count}", lambda n=count: window.set_view_count(n))
            group.addAction(self.layouts[count])
        self.maximize = self._add(menu, "Maximize Active", "maximize", window.maximize_active)
        self.maximize.setToolTip("Fill the window with the active view. Click again to go back (Alt+W)")
        menu.addSeparator()
        group = QActionGroup(menu)
        combo = window.active_view_combo
        keys = {"perspective": "P", "top": "T", "bottom": "B", "front": "F", "left": "L"}
        for index in range(combo.count()):
            side = combo.itemData(index)
            label = combo.itemText(index) + (f" ({keys[side]})" if side in keys else "")
            self.sides[side] = self._add(menu, label, f"side_{side}", lambda i=index: combo.setCurrentIndex(i))
            group.addAction(self.sides[side])
        menu.aboutToShow.connect(self.refresh)
        self.setMenu(menu)

    def _add(self, menu, label, icon_name, run):
        action = menu.addAction(label)
        action.setCheckable(True)
        action.setIconVisibleInMenu(True)
        action.triggered.connect(lambda _checked=False: (run(), self.refresh()))
        self.pictures.append((action, icon_name))
        return action

    def _icon_name(self) -> str:
        layout = self.window.layout
        return "maximize" if layout.maximized_viewport_id else f"views_{layout.visible_count}"

    def refresh(self):
        layout = self.window.layout
        self.layouts[layout.visible_count].setChecked(True)
        self.maximize.setChecked(layout.maximized_viewport_id is not None)
        active = next((state for state in layout.viewports if state.viewport_id == layout.active_viewport_id), None)
        if active is not None:
            self.sides[active.view_type].setChecked(True)
        self.setIcon(toolbar_icon(self._icon_name(), self.window.light_mode))

    def draw_icons(self):
        """The look changed between dark and light."""
        for action, name in self.pictures:
            action.setIcon(toolbar_icon(name, self.window.light_mode))
        self.refresh()
