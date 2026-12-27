# SPDX-License-Identifier: GPL-2.0-or-later
"""Handles for editing inside a view, laid out like the 3ds Max gizmos.

Move, Rotate and Scale handles sit on the selection, with the Soft Selection ring and
the Size squares beside them. The buttons are in the row above the views (tool_row.py).
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen, QPolygonF

from .constraints import WORDS as CONSTRAINED
from .drag_tools import TOOLS as DRAG_TOOLS
from .pivot_tools import TIPS as PIVOT_TIPS
from .snap_tools import GRAB_TIP

SIZE = 80.0  # length of an axis lying flat on the screen, in pixels
RING = 66.0  # radius of a turning ring
CENTER = "center"  # move freely, or scale evenly
PLANES = ((0, 1), (1, 2), (0, 2))
_PLANE_NEAR, _PLANE_FAR = 0.16, 0.5  # part of the axis length
_LINE_GRAB = 7.0
_CENTER_GRAB = 11.0
_RING_GRAB = 8.0
_KNOB_GRAB = 11.0
_AXIS_COLORS = (QColor("#ff6159"), QColor("#62d178"), QColor("#589bff"))
_LIT = QColor("#ffe14d")
_KNOB_COLOR = QColor("#ffb347")

_TIPS = {"move": "Drag an arrow, a square between two arrows, or the middle",
         "rotate": "Drag a colored ring to turn the selection",
         "scale": "Drag a colored box, or the middle to scale evenly"}
_SIZE_TIP = "Drag the orange squares to change the size of this shape"
_KNOB_TIP = "Drag to make the soft area bigger or smaller"


def segment_distance(x: float, y: float, start, end) -> float:
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = dx * dx + dy * dy
    along = max(0.0, min(1.0, ((x - start[0]) * dx + (y - start[1]) * dy) / length)) if length > 1e-12 else 0.0
    return math.hypot(x - start[0] - along * dx, y - start[1] - along * dy)


def plane_corners(center, axes, plane):
    """Return the four screen corners of a two-axis square, or ``None`` when seen edge-on."""
    first, second = axes[plane[0]][0], axes[plane[1]][0]
    if first is None or second is None:
        return None
    a = (first[0] - center[0], first[1] - center[1])
    b = (second[0] - center[0], second[1] - center[1])
    near, far = _PLANE_NEAR, _PLANE_FAR
    if abs(a[0] * b[1] - a[1] * b[0]) * (far - near) ** 2 < 70.0:
        return None
    return tuple((center[0] + u * a[0] + v * b[0], center[1] + u * a[1] + v * b[1])
                 for u, v in ((near, near), (far, near), (far, far), (near, far)))


def _inside(point: QPointF, corners) -> bool:
    return QPolygonF([QPointF(*corner) for corner in corners]).containsPoint(point, Qt.FillRule.OddEvenFill)


def handle_at(tool: str, center, axes, rings, point: QPointF):
    """Return an axis number, a pair of axes, ``CENTER``, or ``None``."""
    x, y = point.x(), point.y()
    if tool == "rotate":
        near = [(min(segment_distance(x, y, ring[i], ring[i + 1]) for i in range(len(ring) - 1)), index)
                for index, ring in enumerate(rings) if len(ring) > 1]
        if not near or min(near)[0] > _RING_GRAB:
            return None
        # Where rings cross, take the one that faces the viewer most: it is the easiest to turn.
        crossing = [index for distance, index in near if distance <= min(near)[0] + 1.5]
        return max(crossing, key=lambda index: min(math.hypot(px - center[0], py - center[1])
                                                   for px, py in rings[index]))
    if math.hypot(x - center[0], y - center[1]) <= _CENTER_GRAB:
        return CENTER
    near = []
    for index, (endpoint, *_rest) in enumerate(axes):
        if endpoint is not None:
            tip = math.hypot(x - endpoint[0], y - endpoint[1])
            line = segment_distance(x, y, center, endpoint)
            if tip <= 12.0 or line <= _LINE_GRAB:
                near.append((min(tip, line), index))
    if near:
        return min(near)[1]
    planes = []
    for plane in PLANES:
        corners = plane_corners(center, axes, plane)
        if corners and _inside(point, corners):
            middle = [sum(corner[i] for corner in corners) / 4 for i in range(2)]
            planes.append((math.hypot(x - middle[0], y - middle[1]), plane))
    return min(planes)[1] if planes else None


def _font(pixels: int) -> QFont:
    font = QFont("Segoe UI")
    font.setPixelSize(pixels)
    font.setBold(True)
    return font


class EditGizmos:
    """Owned by one viewport canvas, which forwards its mouse events here."""

    def __init__(self, canvas):
        self.canvas = canvas
        self.hover = None  # ("knob",), ("line", spot), ("size", setting), ("pull", what), ("grab", spot), ("picture", what), ("frame", what) or ("handle", part)
        self.held = None
        self._start = QPointF()
        self._start_value = 0.0

    # -- what is on screen ------------------------------------------------

    def _editing(self) -> bool:
        window = self.canvas.window
        return (window._viewer_morph_reference_preview is None and not window._weight_paint_enabled
                and hasattr(window, "soft_enabled") and bool(window.scene.selected_object_ids)
                and window.selection_mode.currentData() == window.scene.selection_mode)

    def _part_level(self) -> bool:
        return self.canvas.window.scene.selection_mode != "object"

    def soft_ring(self):
        """Return (center, radius, knob, pixels per meter) of the Falloff ring, or ``None``."""
        canvas, window = self.canvas, self.canvas.window
        if (not self._editing() or not self._part_level() or window._move_drag is not None
                or window.drag_tools.tool):
            return None
        try:
            shape = window._soft_ring_shape(canvas)
        except (ValueError, KeyError, ArithmeticError):
            return None
        if shape is None:
            return None
        center, radius, scale = shape
        # Keep the knob clear of the arrows and inside the view, wherever the ring itself is.
        reach = max(radius, SIZE + 22.0)
        for shrink in (1.0, 0.75, 0.5, 0.35):
            for degrees in (35, 145, 215, 325, 90, 270, 0, 180):
                distance = max(SIZE + 22.0, reach * shrink)
                knob = (center[0] + distance * math.cos(math.radians(degrees)),
                        center[1] + distance * math.sin(math.radians(degrees)))
                if (14 <= knob[0] <= canvas.width() - 100 and 14 <= knob[1] <= canvas.height() - 14):
                    return center, radius, knob, scale
        return center, radius, None, scale

    def at(self, point: QPointF):
        """Return what the pointer is on; the handles come first, then the ring's knob."""
        if self.canvas._view_controls.button_at(point) is not None or self.canvas.window.measuring.on:
            return None
        if self.canvas.window.picture_tools.on:
            what = self.canvas.window.picture_tools.handle_at(self.canvas, point)
            return ("picture", what) if what else None
        if not self._editing() or self.canvas.window.shape_drawing.active or self.canvas.window.attach_tools.on:
            return None
        if self.canvas.window.uvw_tools.shown() is not None:
            what = self.canvas.window.uvw_tools.handle_at(self.canvas, point)
            return ("frame", what) if what else None
        if self.canvas.window.drag_tools.tool:
            what = self.canvas.window.drag_tools.handle_at(self.canvas, point)
            return ("pull", what) if what else None
        if not self.canvas.window.rotate_view_action.isChecked():
            try:
                spot = self.canvas.window.line_tools.handle_at(self.canvas, point)
            except (ValueError, KeyError, ArithmeticError):
                spot = None
            if spot is not None or self.canvas.window.line_tools.clicking:
                return ("line", spot) if spot else None
        if not self.canvas.window.rotate_view_action.isChecked():
            name = self.canvas.window.light_tools.handle_at(self.canvas, point)
            if name is not None:
                return ("light", name)
        for handle, spot, _world, _direction in self.canvas.window.shape_sizer.handles(self.canvas):
            if math.hypot(point.x() - spot[0], point.y() - spot[1]) <= _KNOB_GRAB:
                return ("size", handle.key)
        if not self.canvas.window.rotate_view_action.isChecked():
            part = self.canvas.window._gizmo_handle_at(self.canvas, point)
            if part is not None:
                return ("handle", part)
        ring = self.soft_ring()
        if ring and ring[2] and math.hypot(point.x() - ring[2][0], point.y() - ring[2][1]) <= _KNOB_GRAB:
            return ("knob",)
        try:
            spot = self.canvas.window.snapping.grab_at(self.canvas, point)
        except (ValueError, KeyError, ArithmeticError):
            return None
        return ("grab", spot) if spot else None

    def tip(self) -> str:
        """Text to show when the pointer rests on a control."""
        if self.hover is None:
            return ""
        if self.hover[0] == "knob":
            return _KNOB_TIP
        if self.hover[0] == "grab":
            return GRAB_TIP
        if self.hover[0] == "size":
            return _SIZE_TIP
        if self.hover[0] == "light":
            return self.canvas.window.light_tools.tip(self.hover[1])
        if self.hover[0] == "line":
            return self.canvas.window.line_tools.tip(self.hover[1])
        if self.hover[0] == "frame":
            return self.canvas.window.uvw_tools.tip(self.hover[1])
        if self.hover[0] == "picture":
            return self.canvas.window.picture_tools.tip(self.hover[1])
        if self.hover[0] == "pull":
            return DRAG_TOOLS[self.canvas.window.drag_tools.tool][3] if self.canvas.window.drag_tools.tool else ""
        tips = PIVOT_TIPS if self.canvas.window.pivot_tools.on else _TIPS
        return tips.get(self.canvas.window._gizmo_tool(), "")

    # -- mouse ------------------------------------------------------------

    def press(self, event) -> bool:
        if event.button() != Qt.MouseButton.LeftButton:
            return self.held is not None
        if self.canvas.window.measuring.on:
            return self._press_measure(event)
        if self.canvas.window.picture_tools.on:
            return self._press_measure(event)
        tools = self.canvas.window.drag_tools
        if tools.tool:
            return self._press_tool(event)
        found = self.at(event.position())
        if found is None or found[0] in ("handle", "grab"):
            return False
        if found[0] == "knob" and event.modifiers() != Qt.KeyboardModifier.NoModifier:
            return False
        window = self.canvas.window
        if found[0] == "line":
            return self._press_line(event, found)
        window.activate_viewport(self.canvas.state.viewport_id)
        if found[0] == "frame" and not window.uvw_tools.press(self.canvas, found[1], event.position()):
            return False
        if found[0] == "light" and not window.light_tools.press(self.canvas, found[1], event.position()):
            return False
        if found[0] == "size" and not window.shape_sizer.begin(self.canvas, found[1], event.position()):
            return False
        self.held, self._start = found, event.position()
        if found[0] == "knob":
            center, _radius, _knob, scale = self.soft_ring()
            self._start_value = window.soft_falloff.value()
            self._center, self._scale = center, scale
        event.accept()
        self.canvas.update()
        return True

    def _press_measure(self, event) -> bool:
        window = self.canvas.window
        if (window.rotate_view_action.isChecked() or window._viewer_morph_reference_preview is not None
                or self.canvas._view_controls.button_at(event.position()) is not None):
            return False
        window.activate_viewport(self.canvas.state.viewport_id)
        if window.picture_tools.on:
            window.picture_tools.press(self.canvas, event.position())
            self.held = ("picture", None)
        else:
            window.measuring.press(self.canvas, event.position())
            self.held = ("measure",)
        event.accept()
        return True

    def _press_line(self, event, found) -> bool:
        """A point or handle of a line. Ctrl and Alt still change which points are selected."""
        window, shift = self.canvas.window, Qt.KeyboardModifier.ShiftModifier
        if event.modifiers() != Qt.KeyboardModifier.NoModifier and not (
                found[1][0] == "handle" and event.modifiers() == shift):
            return False
        window.activate_viewport(self.canvas.state.viewport_id)
        if not window.line_tools.press(self.canvas, found[1], event.position(), free=event.modifiers() == shift):
            return False
        self.held = found
        event.accept()
        self.canvas.update()
        return True

    def _press_tool(self, event) -> bool:
        """Extrude, Inset, Bevel or Chamfer; Ctrl, Shift and Alt still change the selection."""
        window = self.canvas.window
        sizing = window.drag_tools.tool == "paint" and event.modifiers() == (
            Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)  # changes the brush, as in 3ds Max
        sizing = sizing or (window.drag_tools.tool == "ffd"
                            and event.modifiers() == Qt.KeyboardModifier.ControlModifier)  # chooses more points
        if (event.modifiers() != Qt.KeyboardModifier.NoModifier and not sizing or window.rotate_view_action.isChecked()
                or window._viewer_morph_reference_preview is not None or window._weight_paint_enabled
                or self.canvas._view_controls.button_at(event.position()) is not None):
            return False
        window.activate_viewport(self.canvas.state.viewport_id)
        if not window.drag_tools.press(self.canvas, event.position(), sizing):
            return False
        self.held = ("pull", None)
        event.accept()
        self.canvas.update()
        return True

    def move(self, event) -> bool:
        if self.held is not None:
            self._drag(event.position())
            event.accept()
            return True
        if self.canvas._drag_button == Qt.MouseButton.NoButton and self.canvas.window.measuring.on:
            self.canvas.window.measuring.hover(self.canvas, event.position())
        if self.canvas._drag_button == Qt.MouseButton.NoButton:
            self.canvas.window.drag_tools.hover(self.canvas, event.position())
            hover = self.at(event.position())
            if hover != self.hover:
                self.hover = hover
                if hover is None:
                    self._plain_cursor()
                else:
                    self.canvas.setCursor(Qt.CursorShape.SizeAllCursor)
                self.canvas.update()
        return False

    def _plain_cursor(self):
        if (self.canvas.window.shape_drawing.active or self.canvas.window.attach_tools.on
                or self.canvas.window.drag_tools.tool or self.canvas.window.line_tools.clicking
                or self.canvas.window.measuring.on or self.canvas.window.picture_tools.sizing):
            self.canvas.setCursor(Qt.CursorShape.CrossCursor)
        elif self.canvas.window.rotate_view_action.isChecked():
            self.canvas.setCursor(Qt.CursorShape.OpenHandCursor)
        elif not self.canvas.window._weight_paint_enabled:  # painting sets its own cursor
            self.canvas.unsetCursor()

    def _drag(self, position: QPointF):
        window = self.canvas.window
        if self.held[0] == "size":
            window.shape_sizer.move(position)
        elif self.held[0] == "light":
            window.light_tools.move(position)
        elif self.held[0] == "frame":
            window.uvw_tools.move(position)
        elif self.held[0] == "measure":
            window.measuring.move(position)
        elif self.held[0] == "picture":
            window.picture_tools.move(position)
        elif self.held[0] == "line":
            window.line_tools.move(position)
        elif self.held[0] == "pull":
            if window.drag_tools.drag is not None:
                window.drag_tools.move(position)
        elif self.held[0] == "knob":
            start = self._start - QPointF(*self._center)
            now = position - QPointF(*self._center)
            change = math.hypot(now.x(), now.y()) - math.hypot(start.x(), start.y())
            window.soft_falloff.setValue(max(window.soft_falloff.minimum(),
                                             self._start_value + change / self._scale))

    def release(self, event) -> bool:
        if self.held is None:
            return False
        if event.button() == Qt.MouseButton.LeftButton:
            if self.held[0] == "size":
                self.held = None
                self.canvas.window.shape_sizer.finish()
            elif self.held[0] == "light":
                self.held = None
                self.canvas.window.light_tools.finish()
            elif self.held[0] == "line":
                self.held = self.hover = None
                self.canvas.window.line_tools.finish()
            elif self.held[0] == "frame":
                self.held = None
                self.canvas.window.uvw_tools.release()
            elif self.held[0] == "measure":
                self.held = None
                self.canvas.window.measuring.release()
            elif self.held[0] == "picture":
                self.held = None
                self.canvas.window.picture_tools.release()
            elif self.held[0] == "pull":
                self.held = None
                if self.canvas.window.drag_tools.drag is not None:
                    self.canvas.window.drag_tools.finish()
            self.stop()
        event.accept()
        return True

    def cancel(self) -> bool:
        """Put back the value a running drag started from."""
        if self.held is None:
            return False
        if self.held[0] == "knob":
            self.canvas.window.soft_falloff.setValue(self._start_value)
        self.stop()
        return True

    def leave(self):
        self.canvas.window.drag_tools.painter.leave(self.canvas)
        if self.hover is not None:
            self.hover = None
            self._plain_cursor()
            self.canvas.update()

    def stop(self):
        if self.held is not None:
            if self.held[0] == "size":
                self.canvas.window.shape_sizer.cancel()
            elif self.held[0] == "light":
                self.canvas.window.light_tools.cancel()
            elif self.held[0] == "line":
                self.canvas.window.line_tools.cancel()
            elif self.held[0] == "frame":
                self.canvas.window.uvw_tools.cancel()
            elif self.held[0] == "measure":
                self.canvas.window.measuring.cancel()
            elif self.held[0] == "picture":
                self.canvas.window.picture_tools.cancel()
            elif self.held[0] == "pull":
                self.canvas.window.drag_tools.cancel()
            self.held = None
            self.canvas.update()

    # -- drawing ----------------------------------------------------------

    def draw(self, painter: QPainter):
        drawing = self.canvas.window.shape_drawing
        if self.canvas.window._viewer_morph_reference_preview is None:
            spot = self.held or self.hover
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            self.canvas.window.line_tools.draw(painter, self.canvas, spot[1] if spot and spot[0] == "line" else None)
            self.canvas.window.light_tools.draw(painter, self.canvas, spot[1] if spot and spot[0] == "light" else None, self._pill)
            painter.restore()
        if drawing.active:
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            drawing.draw(painter, self.canvas)
            self._draw_snap(painter)
            if self.canvas.window.layout.active_viewport_id == self.canvas.state.viewport_id:  # what to do next
                text = drawing.readout() or drawing.hint()
                painter.setFont(_font(12))
                width = QFontMetricsF(painter.font()).horizontalAdvance(text) + 14
                self._pill(painter, QPointF((self.canvas.width() - width) / 2, self.canvas.height() - 28), text)
            painter.restore()
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self.canvas.window.group_tools.draw(painter, self.canvas)
        self.canvas.window.check_tools.draw(painter, self.canvas)
        self.canvas.window.drag_tools.symmetry.draw_half(painter, self.canvas)
        painter.restore()
        if self.canvas.window.measuring.on:
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setFont(_font(12))
            self.canvas.window.measuring.draw(painter, self.canvas, self._pill)
            painter.restore()
            return
        if self.canvas.window.picture_tools.on:
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setFont(_font(12))
            self.canvas.window.picture_tools.draw(
                painter, self.canvas, self.hover[1] if self.hover and self.hover[0] == "picture" else None, self._pill)
            painter.restore()
            return
        if not self._editing() or self.canvas.window.line_tools.clicking:  # clicks do something else then
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self.canvas.window.drag_tools.tool:
            hover = self.hover[1] if self.hover and self.hover[0] == "pull" else None
            self.canvas.window.drag_tools.draw(painter, self.canvas, hover, self._pill)
            painter.restore()
            return
        if self.canvas.window.uvw_tools.shown() is not None:
            lit = self.hover[1] if self.hover and self.hover[0] == "frame" else None
            self.canvas.window.uvw_tools.draw(painter, self.canvas, lit, self._pill)
            painter.restore()
            return
        self._draw_size_handles(painter)
        self._draw_soft_ring(painter)
        try:
            self._draw_handles(painter)
        except (ValueError, KeyError, ArithmeticError):
            pass  # nothing selected, or the selection is out of sight
        self._draw_snap(painter)
        painter.restore()

    def _draw_snap(self, painter: QPainter):
        held = self.hover[1] if self.hover and self.hover[0] == "grab" else None
        marked = self.canvas.window.snapping.draw(painter, self.canvas, self.canvas.window.snapping.shown or held)
        if marked:
            self._pill(painter, *marked)

    def _draw_size_handles(self, painter: QPainter):
        window = self.canvas.window
        handles = window.shape_sizer.handles(self.canvas)
        for handle, spot, _world, _direction in handles:  # first, so no label hides a square
            self._pill(painter, QPointF(spot[0] + 12, spot[1] - 10), window.shape_sizer.caption(handle))
        for handle, spot, _world, _direction in handles:
            lit = ("size", handle.key) in (self.hover, self.held)
            painter.setPen(QPen(QColor("#101820"), 1.6))
            painter.setBrush(_LIT if lit else _KNOB_COLOR)
            painter.drawRect(QRectF(spot[0] - 6, spot[1] - 6, 12, 12))

    def _draw_soft_ring(self, painter: QPainter):
        ring = self.soft_ring()
        if ring is None:
            return
        center, radius, knob, _scale = ring
        lit = ("knob",) in (self.hover, self.held)
        color = _LIT if lit else _KNOB_COLOR
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if radius < 3.0 * (self.canvas.width() + self.canvas.height()):
            painter.setPen(QPen(color, 2.0 if lit else 1.4, Qt.PenStyle.DashLine))
            painter.drawEllipse(QPointF(*center), radius, radius)
        if knob is None:
            return
        away = QPointF(knob[0] - center[0], knob[1] - center[1])
        distance = math.hypot(away.x(), away.y())
        if radius < distance:  # a small ring keeps its knob outside the arrows
            painter.setPen(QPen(color, 1.4))
            painter.drawLine(QPointF(*center) + away * (radius / distance), QPointF(*knob))
        painter.setPen(QPen(QColor("#101820"), 1.6))
        painter.setBrush(color)
        painter.drawEllipse(QPointF(*knob), 7, 7)
        self._pill(painter, QPointF(knob[0] + 12, knob[1] - 10),
                   f"{self.canvas.window.soft_falloff.value():.2f} m")

    @staticmethod
    def _pill(painter: QPainter, corner: QPointF, text: str):
        painter.setFont(_font(12))
        rect = QRectF(corner.x(), corner.y(), QFontMetricsF(painter.font()).horizontalAdvance(text) + 14, 20)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(13, 20, 28, 225))
        painter.drawRoundedRect(rect, 5, 5)
        painter.setPen(QColor("#ffffff"))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)

    def _draw_handles(self, painter: QPainter):
        canvas, window = self.canvas, self.canvas.window
        tool = window._gizmo_tool()
        if tool is None:
            return
        center, axes = window._transform_gizmo(canvas)
        if center is None:
            return
        drag = window._move_drag
        dragging = drag is not None and drag["viewport_id"] == canvas.state.viewport_id
        lit = drag["axis_index"] if dragging else self.hover[1] if self.hover and self.hover[0] == "handle" else None

        def color(index):
            return _LIT if lit == index or isinstance(lit, tuple) and index in lit else _AXIS_COLORS[index]

        painter.setFont(_font(13))
        if tool == "rotate":
            fronts = window._rotation_ring_depths(canvas)
            for index, ring in enumerate(window._rotation_gizmo_rings(canvas)):
                if len(ring) < 3:
                    continue
                shade = color(index)
                faint = QColor(shade)
                faint.setAlpha(70)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                for step in range(len(ring) - 1):  # the half behind the selection is faint, as in 3ds Max
                    painter.setPen(QPen(shade if fronts[index][step] <= 0.05 else faint, 4 if lit == index else 2.4))
                    painter.drawLine(QPointF(*ring[step]), QPointF(*ring[step + 1]))
                nearest = min(range(len(ring)), key=fronts[index].__getitem__)
                label = ring[(nearest + 8) % 64]
                painter.setPen(shade)
                painter.drawText(QPointF(label[0] + 5, label[1] - 5), "XYZ"[index])
        else:
            for plane in PLANES:
                corners = plane_corners(center, axes, plane)
                if corners is None:
                    continue
                shade = _LIT if lit == plane else _AXIS_COLORS[3 - sum(plane)]
                fill = QColor(shade)
                fill.setAlpha(150 if lit == plane else 70)
                painter.setPen(QPen(shade, 1.4))
                painter.setBrush(fill)
                painter.drawPolygon(QPolygonF([QPointF(*corner) for corner in corners]))
            for index, (endpoint, *_rest) in enumerate(axes):
                if endpoint is None:
                    continue
                shade, end = color(index), QPointF(*endpoint)
                painter.setPen(QPen(shade, 4 if lit == index else 3))
                painter.drawLine(QPointF(*center), end)
                dx, dy = endpoint[0] - center[0], endpoint[1] - center[1]
                length = math.hypot(dx, dy)
                dx, dy = dx / length, dy / length
                painter.setPen(QPen(QColor("#101820"), 1))
                painter.setBrush(shade)
                if tool == "move":
                    painter.drawPolygon(QPolygonF([
                        QPointF(end.x() + 11 * dx, end.y() + 11 * dy),
                        QPointF(end.x() - 5 * dx - 7 * dy, end.y() - 5 * dy + 7 * dx),
                        QPointF(end.x() - 5 * dx + 7 * dy, end.y() - 5 * dy - 7 * dx)]))
                else:
                    painter.drawRect(QRectF(end.x() - 6, end.y() - 6, 12, 12))
                painter.setPen(shade)
                painter.drawText(QRectF(end.x() + 21 * dx - 10, end.y() + 21 * dy - 10, 20, 20),
                                 Qt.AlignmentFlag.AlignCenter, "XYZ"[index])
            painter.setPen(QPen(QColor("#101820"), 1.6))
            painter.setBrush(_LIT if lit == CENTER else QColor("#e6f7f7"))
            if tool == "move":
                painter.drawEllipse(QPointF(*center), 6, 6)
            else:
                painter.drawRect(QRectF(center[0] - 6, center[1] - 6, 12, 12))
        if window.pivot_tools.on:
            painter.setPen(QPen(_KNOB_COLOR, 2.4))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QPointF(*center), 11, 11)
            if not dragging:
                self._pill(painter, QPointF(center[0] + 16, center[1] + (RING + 8 if tool == "rotate" else 18)), "Pivot")
        if dragging and drag.get("readout"):
            painter.setFont(_font(12))
            text = drag["readout"]
            if "constraint" in drag:
                text += f", {CONSTRAINED[drag['constraint'].kind]}"
            width = QFontMetricsF(painter.font()).horizontalAdvance(text) + 14
            left = center[0] + 16 if center[0] < canvas.width() / 2 else center[0] - 16 - width
            self._pill(painter, QPointF(left, center[1] + 18), text)
