# SPDX-License-Identifier: GPL-2.0-or-later
"""The Views button in the top row: one icon that opens a list with how many views there are."""

from __future__ import annotations

from PySide6.QtGui import QActionGroup
from PySide6.QtWidgets import QMenu, QToolButton

from .toolbar_icons import toolbar_icon

LAYOUTS = ((1, "Single"), (2, "2 Views"), (3, "3 Views"), (4, "Quad"))


class ViewsButton(QToolButton):
    """Shows the layout in use. Which side a view shows is chosen at its name, see view_label.py."""

    def __init__(self, window):
        super().__init__()
        self.window = window
        self.setText("Views")
        self.setToolTip("Views\nHow many views there are. To choose what a view shows, click its name in the corner of the view")
        self.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self)
        menu.setToolTipsVisible(True)
        self.pictures = []  # (action, name of its icon)
        self.layouts = {}
        group = QActionGroup(menu)
        for count, label in LAYOUTS:
            self.layouts[count] = self._add(menu, label, f"views_{count}", lambda n=count: window.set_view_count(n))
            group.addAction(self.layouts[count])
        self.maximize = self._add(menu, "Maximize Active", "maximize", window.maximize_active)
        self.maximize.setToolTip("Fill the window with the active view. Click again to go back (Alt+W)")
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
        self.setIcon(toolbar_icon(self._icon_name(), self.window.light_mode))

    def draw_icons(self):
        """The look changed between dark and light."""
        for action, name in self.pictures:
            action.setIcon(toolbar_icon(name, self.window.light_mode))
        self.refresh()
