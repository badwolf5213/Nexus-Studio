# SPDX-License-Identifier: GPL-2.0-or-later
"""Camera controls drawn on top of a Perspective view: corner arrows and turning rings.

They turn the view only. The scene and its objects are never changed.
"""

from __future__ import annotations

import math
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF

from .viewport_render import turn_viewport

STEP_DEGREES = 15.0
HOLD_DELAY = 0.35  # seconds before a held arrow keeps turning
HOLD_SPEED = 90.0  # degrees per second
_CELL = 25
_TOP = 36
_RING_FLATTENING = 0.28
_RING_GRAB = 9.0

# name: (column, row, turn around, tilt over, tooltip)
_ARROWS = {
    "left": (0, 1, 1.0, 0.0, "Turn the view left. Hold to keep turning."),
    "right": (2, 1, -1.0, 0.0, "Turn the view right. Hold to keep turning."),
    "up": (1, 0, 0.0, -1.0, "Tilt the view up. Hold to keep tilting."),
    "down": (1, 2, 0.0, 1.0, "Tilt the view down. Hold to keep tilting."),
}
_RESET_TIP = "Go back to the starting angle"
_RINGS = {"around": (QColor("#589bff"), "Drag to turn the view left or right"),
          "over": (QColor("#ff6159"), "Drag to tilt the view up or down")}


class ViewRotationControls:
    """Owned by one viewport canvas, which forwards its mouse events here first."""

    def __init__(self, canvas):
        self.canvas = canvas
        self.hover = None
        self.held = None
        self._plain_tip = ""
        self._pivot = None
        self._held_since = 0.0
        self._last_tick = 0.0
        self._timer = QTimer(canvas)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._keep_turning)

    # -- layout -----------------------------------------------------------

    def _state(self):
        """The camera shown now: the avatar reference preview has its own."""
        window = self.canvas.window
        if window._viewer_morph_reference_preview is not None:
            return window._viewer_reference_viewport(self.canvas.state.viewport_id)
        return self.canvas.state

    def available(self) -> bool:
        state = self._state()
        return (state is not None and state.view_type == "perspective"
                and self.canvas.width() >= 190 and self.canvas.height() >= _TOP + 3 * _CELL + 8)

    def button_rect(self, name: str) -> QRectF:
        column, row = _ARROWS[name][:2] if name in _ARROWS else (1, 1)
        left = self.canvas.width() - 3 * _CELL - 10
        return QRectF(left + column * _CELL + 1, _TOP + row * _CELL + 1, _CELL - 2, _CELL - 2)

    def button_at(self, point: QPointF) -> str | None:
        if not self.available():
            return None
        return next((name for name in (*_ARROWS, "reset") if self.button_rect(name).contains(point)), None)

    def rings_shown(self) -> bool:
        return self.canvas.window.rotate_view_action.isChecked() and self.available()

    def _ring_shape(self, name: str):
        radius = min(self.canvas.width(), self.canvas.height()) * 0.34
        center = QPointF(self.canvas.width() / 2, self.canvas.height() / 2)
        flat = radius * _RING_FLATTENING
        return center, (radius, flat) if name == "around" else (flat, radius)

    def ring_at(self, point: QPointF) -> str | None:
        """Return the ring under the pointer, or ``None``."""
        if not self.rings_shown():
            return None
        nearest = None
        for name in _RINGS:
            center, (wide, high) = self._ring_shape(name)
            x, y = point.x() - center.x(), point.y() - center.y()
            angle = math.atan2(y / high, x / wide)
            # Two correction steps toward the closest point of the ellipse are plenty for a mouse.
            for _step in range(2):
                ex, ey = wide * math.cos(angle), high * math.sin(angle)
                dx, dy = -wide * math.sin(angle), high * math.cos(angle)
                angle += ((x - ex) * dx + (y - ey) * dy) / max(1e-9, dx * dx + dy * dy)
            distance = math.hypot(x - wide * math.cos(angle), y - high * math.sin(angle))
            if distance <= _RING_GRAB and (nearest is None or distance < nearest[0]):
                nearest = (distance, name)
        return nearest[1] if nearest else None

    # -- mouse ------------------------------------------------------------

    def press(self, event) -> bool:
        if event.button() != Qt.MouseButton.LeftButton:
            return self.held is not None
        name = self.button_at(event.position())
        if name is None:
            return False
        if self.canvas.window._viewer_morph_reference_preview is None:
            self.canvas.window.activate_viewport(self.canvas.state.viewport_id)
            self._pivot = self.canvas.window.orbit_pivot(self.canvas)
        else:
            self._pivot = None
        self.held = name
        if name == "reset":
            self._reset()
        else:
            self._turn(STEP_DEGREES)
            self._held_since = self._last_tick = time.monotonic()
            self._timer.start()
        event.accept()
        return True

    def move(self, event) -> bool:
        if self.held is not None:
            event.accept()
            return True
        if self.canvas._drag_button == Qt.MouseButton.NoButton:
            hover = self.button_at(event.position()) or self.ring_at(event.position())
            if hover != self.hover:
                if self.hover is None:
                    self._plain_tip = self.canvas.toolTip()  # may explain a graphics problem
                self.hover = hover
                self.canvas.setToolTip(
                    _ARROWS[hover][4] if hover in _ARROWS else _RINGS[hover][1] if hover in _RINGS
                    else _RESET_TIP if hover == "reset" else self._plain_tip)
                self.canvas.update()
        return False

    def release(self, event) -> bool:
        if self.held is None:
            return False
        if event.button() == Qt.MouseButton.LeftButton:
            self.stop()
        event.accept()
        return True

    def leave(self):
        if self.hover is not None:
            self.hover = None
            self.canvas.setToolTip(self._plain_tip)
            self.canvas.update()

    def stop(self):
        self._timer.stop()
        if self.held is not None:
            self.held = None
            self.canvas.update()

    # -- camera -----------------------------------------------------------

    def _turn(self, degrees: float):
        state = self._state()
        if state is None:
            return
        around, over = _ARROWS[self.held][2:4]
        if turn_viewport(state, max(1, self.canvas.width()), max(1, self.canvas.height()),
                         around * degrees, over * degrees, self._pivot):
            self._changed(state)

    def _keep_turning(self):
        now = time.monotonic()
        if self.held not in _ARROWS or not self.canvas.isVisible():
            self.stop()
            return
        if now - self._held_since >= HOLD_DELAY:
            # Follow the clock, so a slow drawing does not make the view turn slower.
            self._turn(HOLD_SPEED * min(0.25, now - self._last_tick))
        self._last_tick = now

    def _reset(self):
        state = self._state()
        if state is not None:
            around = -45.0 - (state.orbit_degrees[0] if any(state.orbit_degrees) else -45.0)
            over = 30.0 - (state.orbit_degrees[1] if any(state.orbit_degrees) else 30.0)
            turn_viewport(state, max(1, self.canvas.width()), max(1, self.canvas.height()),
                          around, over, self._pivot)
            self._changed(state)

    def _changed(self, state):
        if state is self.canvas.state:
            self.canvas.window.mark_dirty()
        self.canvas.update()

    # -- drawing ----------------------------------------------------------

    def draw(self, painter: QPainter):
        if not self.available():
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self.rings_shown():
            orbit = self.canvas._orbit
            active = orbit.get("axis") if orbit else None
            for name, (color, _tip) in _RINGS.items():
                center, (wide, high) = self._ring_shape(name)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(color, 4 if name in (active, self.hover) else 2))
                painter.drawEllipse(center, wide, high)
        for name in (*_ARROWS, "reset"):
            rect = self.button_rect(name)
            painter.setPen(QPen(QColor(57, 201, 183, 230 if name == self.hover else 90), 1))
            painter.setBrush(QColor(31, 122, 114, 235) if name == self.held else QColor(13, 20, 28, 218))
            painter.drawRoundedRect(rect, 4, 4)
            center = rect.center()
            if name == "reset":
                painter.setPen(QPen(QColor("#d8e9ed"), 1.6))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(center, 4.5, 4.5)
                continue
            column, row = _ARROWS[name][0] - 1, _ARROWS[name][1] - 1
            tip = QPointF(center.x() + column * 5, center.y() + row * 5)
            back = QPointF(center.x() - column * 4, center.y() - row * 4)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#d8e9ed"))
            painter.drawPolygon(QPolygonF([
                tip, QPointF(back.x() + row * 6, back.y() + column * 6),
                QPointF(back.x() - row * 6, back.y() - column * 6)]))
        painter.restore()
