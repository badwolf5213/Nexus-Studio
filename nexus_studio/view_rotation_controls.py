# SPDX-License-Identifier: GPL-2.0-or-later
"""Camera controls drawn on top of a view: a labelled cube with arrows, and turning rings.

Drag the cube to turn the view, or click one of its sides to look straight at it.

They turn the view only. The scene and its objects are never changed.
"""

from __future__ import annotations

import math
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF, QTransform

from .viewport_render import orbit_viewport, turn_viewport, view_axes

STEP_DEGREES = 15.0
HOLD_DELAY = 0.35  # seconds before a held arrow keeps turning
HOLD_SPEED = 90.0  # degrees per second
_CUBE = 26.0  # half the length of a cube edge on screen
_REACH = 58.0  # from the middle of the cube to the middle of an arrow
_ARROW = 11.0  # half an arrow button
_SMALL_VIEW = 330
_DRAG_START = 5.0
_RING_FLATTENING = 0.28
_RING_GRAB = 9.0

# name: (column, row, turn around, tilt over, tooltip)
_ARROWS = {
    "left": (-1, 0, 1.0, 0.0, "Turn the view left. Hold to keep turning."),
    "right": (1, 0, -1.0, 0.0, "Turn the view right. Hold to keep turning."),
    "up": (0, -1, 0.0, -1.0, "Tilt the view up. Hold to keep tilting."),
    "down": (0, 1, 0.0, 1.0, "Tilt the view down. Hold to keep tilting."),
}
# side: (direction it faces, its right, its up, camera angles that look straight at it)
_SIDES = {
    "top": ((0, 0, 1), (1, 0, 0), (0, 1, 0), (-90.0, 89.0)),
    "bottom": ((0, 0, -1), (-1, 0, 0), (0, 1, 0), (90.0, -89.0)),
    "front": ((0, -1, 0), (1, 0, 0), (0, 0, 1), (-90.0, 0.0)),
    "back": ((0, 1, 0), (-1, 0, 0), (0, 0, 1), (90.0, 0.0)),
    "left": ((-1, 0, 0), (0, -1, 0), (0, 0, 1), (180.0, 0.0)),
    "right": ((1, 0, 0), (0, 1, 0), (0, 0, 1), (1e-6, 0.0)),
}
_CUBE_TIP = "Drag to turn the view. Click a side to look straight at it."


def _dot(first, second) -> float:
    return sum(a * b for a, b in zip(first, second))


_RESET_TIP = "Home: go back to the starting Perspective angle"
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
        self._press = self._last = QPointF()
        self._turned = False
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

    def _previewing(self) -> bool:
        return self.canvas.window._viewer_morph_reference_preview is not None

    def available(self) -> bool:
        state = self._state()
        return (state is not None and (state.view_type == "perspective" or not self._previewing())
                and self.canvas.width() >= 190 and self.canvas.height() >= 170)

    def _scale(self) -> float:
        return 0.85 if min(self.canvas.width(), self.canvas.height()) >= _SMALL_VIEW else 0.65

    def cube_center(self) -> QPointF:
        room = (_REACH + _ARROW + 8.0) * self._scale()
        return QPointF(self.canvas.width() - room, room)

    def button_rect(self, name: str) -> QRectF:
        scale, center = self._scale(), self.cube_center()
        if name == "reset":  # below the cube, beside the down arrow
            return QRectF(center.x() + 16 * scale, center.y() + (_REACH - _ARROW) * scale,
                          53 * scale, 2 * _ARROW * scale)
        column, row = _ARROWS[name][:2]
        half = _ARROW * scale
        return QRectF(center.x() + column * _REACH * scale - half,
                      center.y() + row * _REACH * scale - half, 2 * half, 2 * half)

    def cube_sides(self) -> dict[str, QPolygonF]:
        """Return the corners (top left, top right, bottom right, bottom left) of each side in sight."""
        state = self._state()
        if state is None:
            return {}
        right, up, forward = view_axes(state)
        center, size = self.cube_center(), _CUBE * self._scale()
        sides = {}
        for name, (normal, across, upward, _angles) in _SIDES.items():
            if _dot(normal, forward) > -0.02:
                continue
            corners = []
            for x, y in ((-1, 1), (1, 1), (1, -1), (-1, -1)):
                point = tuple(normal[i] + x * across[i] + y * upward[i] for i in range(3))
                corners.append(QPointF(center.x() + size * _dot(point, right),
                                       center.y() - size * _dot(point, up)))
            sides[name] = QPolygonF(corners)
        return sides

    def button_at(self, point: QPointF) -> str | None:
        """Return an arrow, "reset", "side:<name>", or ``None``."""
        if not self.available():
            return None
        for name in (*_ARROWS, "reset"):
            if self.button_rect(name).contains(point):
                return name
        return next((f"side:{name}" for name, corners in self.cube_sides().items()
                     if corners.containsPoint(point, Qt.FillRule.OddEvenFill)), None)

    def rings_shown(self) -> bool:
        state = self._state()
        return (self.canvas.window.rotate_view_action.isChecked() and self.available()
                and state.view_type == "perspective")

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
        self._press = self._last = event.position()
        self._turned = False
        if name == "reset":
            self._reset()
        elif name.startswith("side:"):
            pass  # a click or a drag; the release or the next move tells which
        elif self._state().view_type != "perspective":
            self._show_neighbor(name)
        else:
            self._turn(STEP_DEGREES)
            self._held_since = self._last_tick = time.monotonic()
            self._timer.start()
        event.accept()
        return True

    def move(self, event) -> bool:
        if self.held is not None:
            if self.held.startswith("side:"):
                self._drag_cube(event.position())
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
                    else _RESET_TIP if hover == "reset" else _CUBE_TIP if hover else self._plain_tip)
                self.canvas.update()
        return False

    def release(self, event) -> bool:
        if self.held is None:
            return False
        if event.button() == Qt.MouseButton.LeftButton:
            held, turned = self.held, self._turned
            self.stop()
            if held.startswith("side:") and not turned:
                self._look_at(held[5:])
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

    def _drag_cube(self, position: QPointF):
        if not self._turned:
            travel = position - self._press
            if math.hypot(travel.x(), travel.y()) < _DRAG_START:
                return
            self._turned = True
            self._make_perspective()
        delta, self._last = position - self._last, position
        state = self._state()
        if state is not None and orbit_viewport(
                state, max(1, self.canvas.width()), max(1, self.canvas.height()),
                delta.x(), delta.y(), self._pivot):
            self._changed(state)

    def _make_perspective(self):
        """Turn a flat view into Perspective, still looking at the same side."""
        state = self._state()
        if state is not None and state.view_type != "perspective":
            angles = _SIDES[state.view_type][3]
            self.canvas.window.set_view_type(state.viewport_id, "perspective")
            state.orbit_degrees = angles

    def _look_at(self, side: str):
        state = self._state()
        if state is None:
            return
        if state.view_type != "perspective":
            self.canvas.window.set_view_type(state.viewport_id, side)
            return
        self._turn_to(state, *_SIDES[side][3])

    def _show_neighbor(self, arrow: str):
        """A flat view steps to the next side of the cube instead of tilting."""
        state = self._state()
        right, up, _forward = view_axes(state)
        direction = {"left": right, "right": tuple(-value for value in right),
                     "up": tuple(-value for value in up), "down": up}[arrow]
        side = max(_SIDES, key=lambda name: _dot(_SIDES[name][0], direction))
        self.canvas.window.set_view_type(state.viewport_id, side)

    def _turn_to(self, state, azimuth: float, elevation: float):
        forward = view_axes(state)[2]
        around = azimuth - math.degrees(math.atan2(-forward[1], -forward[0]))
        over = elevation - math.degrees(math.asin(max(-1.0, min(1.0, -forward[2]))))
        if turn_viewport(state, max(1, self.canvas.width()), max(1, self.canvas.height()),
                         around, over, self._pivot):
            self._changed(state)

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
            self._make_perspective()
            self._turn_to(state, -45.0, 30.0)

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
        self._draw_cube(painter)
        scale = self._scale()
        for name in (*_ARROWS, "reset"):
            rect, center = self.button_rect(name), self.button_rect(name).center()
            painter.setPen(QPen(QColor(255, 255, 255) if name == self.hover else QColor("#39c9b7"), 1.4))
            painter.setBrush(QColor("#1f7a72") if name in (self.held, self.hover) else QColor("#14343b"))
            painter.drawRoundedRect(rect, 5, 5)
            painter.setPen(QColor("#ffffff"))
            if name == "reset":
                painter.setFont(self._font(max(10, 11 * scale)))
                painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "Home")
                continue
            column, row = _ARROWS[name][:2]
            tip = QPointF(center.x() + column * 6 * scale, center.y() + row * 6 * scale)
            back = QPointF(center.x() - column * 4 * scale, center.y() - row * 4 * scale)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#ffffff"))
            painter.drawPolygon(QPolygonF([
                tip, QPointF(back.x() + row * 6 * scale, back.y() + column * 6 * scale),
                QPointF(back.x() - row * 6 * scale, back.y() - column * 6 * scale)]))
        painter.restore()

    @staticmethod
    def _font(pixels: float) -> QFont:
        font = QFont("Segoe UI")
        font.setPixelSize(max(8, round(pixels)))
        font.setBold(True)
        return font

    def _draw_cube(self, painter: QPainter):
        for name, corners in self.cube_sides().items():
            lit = f"side:{name}" in (self.hover, self.held)
            shade = {"top": 0, "bottom": 40, "front": 14, "back": 14}.get(name, 28)
            painter.setPen(QPen(QColor("#1d2a33"), 1.4))
            painter.setBrush(QColor("#5fe0d0") if lit else QColor(226 - shade, 234 - shade, 238 - shade))
            painter.drawPolygon(corners)
            # Write the name on the side itself, so it turns with the cube.
            corner, across, down = corners.at(0), corners.at(1) - corners.at(0), corners.at(3) - corners.at(0)
            if abs(across.x() * down.y() - across.y() * down.x()) < 120:
                continue  # seen almost edge-on
            painter.save()
            painter.setTransform(QTransform(across.x() / 100, across.y() / 100, down.x() / 100,
                                            down.y() / 100, corner.x(), corner.y()), True)
            painter.setFont(self._font(23))
            painter.setPen(QColor("#12222b"))
            painter.drawText(QRectF(0, 0, 100, 100), Qt.AlignmentFlag.AlignCenter, name.upper())
            painter.restore()
