# SPDX-License-Identifier: GPL-2.0-or-later
"""The name in the corner of each 3D view. As in 3ds Max, a click on it opens the list of views."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QActionGroup, QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QMenu

from .toolbar_icons import toolbar_icon

KEYS = {"perspective": "P", "top": "T", "bottom": "B", "front": "F", "left": "L"}
_TIP = "Click to choose what this view shows"
_LEFT, _TOP, _HEIGHT = 7.0, 7.0, 22.0


class ViewLabel:
    """Owned by one viewport canvas, which forwards its mouse events here first."""

    def __init__(self, canvas):
        self.canvas, self.hover, self.menu = canvas, False, None
        self._plain_tip = ""

    def available(self) -> bool:
        return self.canvas.window._viewer_morph_reference_preview is None

    def rect(self) -> QRectF:
        words = self.canvas.fontMetrics().horizontalAdvance(self.canvas.state.view_type.upper())
        return QRectF(_LEFT, _TOP, max(72.0, words + 34.0), _HEIGHT)

    # -- mouse ------------------------------------------------------------

    def press(self, event) -> bool:
        if (not self.available() or not self.rect().contains(event.position())
                or event.button() not in (Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton)):
            return False
        self.canvas.window.activate_viewport(self.canvas.state.viewport_id)
        self.open()
        event.accept()
        return True

    def move(self, event) -> bool:
        """Light up under the mouse. ``True`` keeps the tools of the view from reacting to it."""
        if self.canvas._drag_button != Qt.MouseButton.NoButton:
            return False
        over = self.available() and self.rect().contains(event.position())
        if over != self.hover:
            if over:
                self._plain_tip = self.canvas.toolTip()  # may explain a graphics problem
            self.hover = over
            self.canvas.setToolTip(_TIP if over else self._plain_tip)
            self.canvas.update()
        return over

    def leave(self):
        if self.hover:
            self.hover = False
            self.canvas.setToolTip(self._plain_tip)
            self.canvas.update()

    # -- the list ---------------------------------------------------------

    def build(self) -> QMenu:
        canvas, window = self.canvas, self.canvas.window
        view_id = canvas.state.viewport_id
        menu = QMenu(window)
        menu.setToolTipsVisible(True)
        group, combo = QActionGroup(menu), window.active_view_combo
        for index in range(combo.count()):
            side = combo.itemData(index)
            action = menu.addAction(toolbar_icon(f"side_{side}", window.light_mode),
                                    combo.itemText(index) + (f" ({KEYS[side]})" if side in KEYS else ""))
            action.setIconVisibleInMenu(True)
            action.setCheckable(True)
            action.setChecked(side == canvas.state.view_type)
            action.triggered.connect(lambda _checked=False, side=side: window.set_view_type(view_id, side))
            group.addAction(action)
        menu.addSeparator()
        large = window.layout.maximized_viewport_id is not None
        action = menu.addAction(toolbar_icon("maximize", window.light_mode),
                                ("Show All Views" if large else "Maximize View") + " (Alt+W)")
        action.setIconVisibleInMenu(True)
        action.triggered.connect(lambda _checked=False: window.maximize_active())
        menu.aboutToHide.connect(self.leave)
        return menu

    def open(self):
        if self.menu is not None:
            self.menu.deleteLater()
        self.menu = self.build()
        self.menu.popup(self.canvas.mapToGlobal(QPoint(int(_LEFT), int(_TOP + _HEIGHT))))

    # -- drawing ----------------------------------------------------------

    def draw(self, painter: QPainter):
        rect = self.rect()
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(QColor("#39c9b7"), 1.2) if self.hover else Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#1f7a72") if self.hover else QColor(13, 20, 28, 218))
        painter.drawRoundedRect(rect, 3, 3)
        painter.setPen(QColor("#d8e9ed"))
        painter.drawText(rect.adjusted(8, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                         self.canvas.state.view_type.upper())
        x, y = rect.right() - 12, rect.center().y()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#39c9b7") if not self.hover else QColor("#ffffff"))
        painter.drawPolygon(QPolygonF([QPointF(x - 4, y - 2), QPointF(x + 4, y - 2), QPointF(x, y + 3)]))
        painter.restore()
