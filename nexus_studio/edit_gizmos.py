# SPDX-License-Identifier: GPL-2.0-or-later
"""Handles for editing inside a view, laid out like the 3ds Max gizmos.

Move, Rotate and Scale handles sit on the selection. A small bar in the active
view picks the tool and holds the Soft Selection controls, so nothing here
needs a keyboard shortcut.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen, QPolygonF

from .smoothing_tools import MODES
from .snap_tools import ANGLE_TIP, GRAB_TIP, KINDS, PERCENT_TIP, SNAP_TIP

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
_BAR_HEIGHT = 23.0

_TOOLS = (("select", "Select", "Pick things without moving them"),
          ("move", "Move", "Drag an arrow, a square between two arrows, or the middle"),
          ("rotate", "Rotate", "Drag a colored ring to turn the selection"),
          ("scale", "Scale", "Drag a colored box, or the middle to scale evenly"))
_SOFT = ("soft", "Soft Selection", "Nearby points follow the selection, less and less with distance")
_DIALS = (("falloff", "Falloff", "Drag left or right: how far the effect reaches"),
          ("pinch", "Pinch", "Drag left or right: sharpens the top into a point"),
          ("bubble", "Bubble", "Drag left or right: swells the sides outward"))
_COPY = ("copy", "Copy", "Click, then drag an arrow, ring or box to place a copy. "
         "Shift + drag does the same.")
_RESIZE = ("size", "Size", "Drag the orange squares to change the size of this shape")
_SMOOTH = ("smooth", "Smooth", "Open the smoothing buttons: round off curves or keep edges hard")
_SMOOTHING = (("auto", "Auto Smooth", MODES[0][2]),
              ("angle", "Angle", "Drag left or right: corners up to this angle look round"),
              ("round", "Make Smooth", MODES[1][2]),
              ("sharp", "Make Sharp", MODES[2][2]))
_SNAP = ("snap", "Snap", SNAP_TIP)
_SNAP_KINDS = tuple((f"snap_{kind}", label, tip) for kind, label, _name, tip, _on in KINDS)
_SNAP_STEPS = (("snap_angle", "Angle", ANGLE_TIP), ("snap_percent", "Percent", PERCENT_TIP))
_DRAGGED = ("falloff", "pinch", "bubble", "angle", "snap_angle", "snap_percent")  # controls in the bar that hold a value
_DONE = ("done", "Done Drawing", "Stop drawing shapes")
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
        self.hover = None  # ("bar", name), ("knob",), ("size", setting) or ("handle", part)
        self.held = None
        self._start = QPointF()
        self._start_value = 0.0
        self._start_distance = 0.0

    # -- what is on screen ------------------------------------------------

    def _editing(self) -> bool:
        window = self.canvas.window
        return (window._viewer_morph_reference_preview is None and not window._weight_paint_enabled
                and hasattr(window, "soft_enabled") and bool(window.scene.selected_object_ids)
                and window.selection_mode.currentData() == window.scene.selection_mode)

    def _part_level(self) -> bool:
        return self.canvas.window.scene.selection_mode != "object"

    def bar_items(self) -> dict[str, tuple[QRectF, str]]:
        """Return the place and text of every control in the bar, wrapped to the view's width."""
        canvas, window = self.canvas, self.canvas.window
        drawing = window.shape_drawing.active
        if (not (drawing or self._editing()) or window.layout.active_viewport_id != canvas.state.viewport_id
                or canvas.width() < 300 or canvas.height() < 270):
            return {}
        metrics = QFontMetricsF(_font(12))
        rows = [[(name, label, label) for name, label, _tip in _TOOLS]]
        if drawing:
            rows = [[(_DONE[0], _DONE[1], _DONE[1])]]
        elif not self._part_level():
            if window.shape_sizer.settings() is not None:
                rows[0].append((_RESIZE[0], _RESIZE[1], _RESIZE[1]))
            rows[0].append((_COPY[0], _COPY[1], _COPY[1]))
        else:
            rows[0].append((_SOFT[0], _SOFT[1], _SOFT[1]))
            if window.soft_enabled.isChecked() and not window.smoothing_tools.on:  # one extra row at a time
                rows.append([(name, f"{label} {self._dial(name).value():.2f}", f"{label} -000.00")
                             for name, label, _tip in _DIALS])
        low = canvas.height() < 340  # room for one set of extra buttons at a time
        if not drawing and not (low and len(rows) > 1):
            rows[0].append((_SMOOTH[0], _SMOOTH[1], _SMOOTH[1]))
            if window.smoothing_tools.on:
                if low:
                    rows[0] = rows[0][-1:]
                rows.append([(name, f"{label} {window.smooth_angle.value():.0f}°", f"{label} 000°")
                             if name == "angle" else (name, label, label) for name, label, _tip in _SMOOTHING])
        if not (low and not drawing and (window.smoothing_tools.on or len(rows) > 1)):
            rows[0].append((_SNAP[0], _SNAP[1], _SNAP[1]))
            if window.snapping.is_on() and len(rows) == 1:
                rows.append(self._snap_row())
        # Centered along the bottom, filled upward, and above the color legends when those are shown.
        lines = []
        for number, row in enumerate(rows):
            if number and row[0][0].startswith("snap_") and canvas.height() < 340 + 27 * len(lines):
                break  # no room here; Snap Settings in the top bar has them too
            line, used = [], 0.0
            for name, text, widest in row:
                width = metrics.horizontalAdvance(widest) + (30 if name in _DRAGGED else 16)
                if line and used + width > canvas.width() - 16:
                    lines.append((line, used))
                    line, used = [], 0.0
                line.append((name, text, width))
                used += width + 4
            lines.append((line, used))
        legend = window._active_weight_visualization() or window._active_fit_visualization()
        y = canvas.height() - (66.0 if legend else 8.0) - _BAR_HEIGHT
        items = {}
        for line, used in lines:
            x = (canvas.width() - used + 4) / 2
            for name, text, width in line:
                items[name] = (QRectF(x, y, width, _BAR_HEIGHT), text)
                x += width + 4
            y -= _BAR_HEIGHT + 4
        return items

    def _snap_row(self):
        window, tool = self.canvas.window, self.canvas.window.snapping.current_tool()
        if tool == "rotate":
            return [("snap_angle", f"Angle {window.angle_step.value():g}°", "Angle 000.0°")]
        if tool == "scale":
            return [("snap_percent", f"Percent {window.percent_step.value():.0f}", "Percent 000")]
        return [(name, label, label) for name, label, _tip in _SNAP_KINDS]

    def _dial(self, name: str):
        window = self.canvas.window
        return {"falloff": window.soft_falloff, "pinch": window.soft_pinch, "bubble": window.soft_bubble,
                "snap_angle": window.angle_step, "snap_percent": window.percent_step}[name]

    def soft_ring(self):
        """Return (center, radius, knob, pixels per meter) of the Falloff ring, or ``None``."""
        canvas, window = self.canvas, self.canvas.window
        if not self._editing() or not self._part_level() or window._move_drag is not None:
            return None
        try:
            shape = window._soft_ring_shape(canvas)
        except (ValueError, KeyError, ArithmeticError):
            return None
        if shape is None:
            return None
        center, radius, scale = shape
        items = self.bar_items().values()
        # Keep the knob clear of the arrows and inside the view, wherever the ring itself is.
        reach = max(radius, SIZE + 22.0)
        for shrink in (1.0, 0.75, 0.5, 0.35):
            for degrees in (35, 145, 215, 325, 90, 270, 0, 180):
                distance = max(SIZE + 22.0, reach * shrink)
                knob = (center[0] + distance * math.cos(math.radians(degrees)),
                        center[1] + distance * math.sin(math.radians(degrees)))
                if (14 <= knob[0] <= canvas.width() - 100 and 14 <= knob[1] <= canvas.height() - 14
                        and not any(rect.adjusted(-12, -12, 12, 12).contains(QPointF(*knob)) for rect, _ in items)):
                    return center, radius, knob, scale
        return center, radius, None, scale

    def at(self, point: QPointF):
        """Return what the pointer is on; the bar comes first, then the handles, then the ring's knob."""
        if self.canvas._view_controls.button_at(point) is not None:
            return None
        for name, (rect, _text) in self.bar_items().items():
            if rect.contains(point):
                return ("bar", name)
        if not self._editing() or self.canvas.window.shape_drawing.active:
            return None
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
            return _RESIZE[2]
        if self.hover[0] == "handle":
            tool = self.canvas.window._gizmo_tool()
            return next((tip for name, _label, tip in _TOOLS if name == tool), "")
        return next(tip for name, _label, tip in (*_TOOLS, _SOFT, *_DIALS, _COPY, _RESIZE, _SMOOTH, *_SMOOTHING, _SNAP,
                                              *_SNAP_KINDS, *_SNAP_STEPS, _DONE)
                    if name == self.hover[1])

    # -- mouse ------------------------------------------------------------

    def press(self, event) -> bool:
        if event.button() != Qt.MouseButton.LeftButton:
            return self.held is not None
        found = self.at(event.position())
        if found is None or found[0] in ("handle", "grab"):
            return False
        if found[0] == "knob" and event.modifiers() != Qt.KeyboardModifier.NoModifier:
            return False
        window = self.canvas.window
        window.activate_viewport(self.canvas.state.viewport_id)
        if found[0] == "size" and not window.shape_sizer.begin(self.canvas, found[1], event.position()):
            return False
        self.held, self._start = found, event.position()
        if found[0] == "size":
            pass
        elif found[0] == "knob":
            center, _radius, knob, scale = self.soft_ring()
            self._start_value = window.soft_falloff.value()
            self._start_distance = math.hypot(knob[0] - center[0], knob[1] - center[1])
            self._center, self._scale = center, scale
        elif found[1] == "snap":
            window.snapping.toggle()
        elif found[1] in ("falloff", "pinch", "bubble", "snap_angle", "snap_percent"):
            self._start_value = self._dial(found[1]).value()
        elif found[1].startswith("snap_"):
            window.snap_kinds[found[1][5:]].toggle()
        elif found[1] == "angle":
            self._start_value = window.smooth_angle.value()
            window.smoothing_tools.begin_angle()
        elif found[1] == "smooth":
            window.smoothing_tools.on = not window.smoothing_tools.on
        elif found[1] in ("auto", "round", "sharp"):
            window.smoothing_tools.apply({"round": "smooth"}.get(found[1], found[1]))
        elif found[1] == "soft":
            window.soft_enabled.toggle()
            window.smoothing_tools.on = False
        elif found[1] == "copy":
            window.toggle_copy_next()
        elif found[1] == "size":
            window.shape_sizer.toggle()
        elif found[1] == "done":
            window.shape_drawing.stop()
        else:
            window._set_transform_tool(found[1])
        event.accept()
        self.canvas.update()
        return True

    def move(self, event) -> bool:
        if self.held is not None:
            self._drag(event.position())
            event.accept()
            return True
        if self.canvas._drag_button == Qt.MouseButton.NoButton:
            hover = self.at(event.position())
            if hover != self.hover:
                self.hover = hover
                if hover is None or hover[0] == "bar" and hover[1] not in _DRAGGED:
                    self._plain_cursor()
                else:
                    self.canvas.setCursor(Qt.CursorShape.SizeHorCursor if hover[0] == "bar"
                                          else Qt.CursorShape.SizeAllCursor)
                self.canvas.update()
        return False

    def _plain_cursor(self):
        if self.canvas.window.shape_drawing.active:
            self.canvas.setCursor(Qt.CursorShape.CrossCursor)
        elif self.canvas.window.rotate_view_action.isChecked():
            self.canvas.setCursor(Qt.CursorShape.OpenHandCursor)
        elif not self.canvas.window._weight_paint_enabled:  # painting sets its own cursor
            self.canvas.unsetCursor()

    def _drag(self, position: QPointF):
        window = self.canvas.window
        travel = position - self._start
        if self.held[0] == "size":
            window.shape_sizer.move(position)
        elif self.held[0] == "knob":
            start = self._start - QPointF(*self._center)
            now = position - QPointF(*self._center)
            change = math.hypot(now.x(), now.y()) - math.hypot(start.x(), start.y())
            window.soft_falloff.setValue(max(window.soft_falloff.minimum(),
                                             self._start_value + change / self._scale))
        elif self.held[1] == "falloff":
            window.soft_falloff.setValue(self._start_value * math.exp(travel.x() / 100.0))
        elif self.held[1] in ("pinch", "bubble"):
            self._dial(self.held[1]).setValue(self._start_value + travel.x() / 100.0)
        elif self.held[1] in ("snap_angle", "snap_percent"):  # whole, handy steps
            dial = self._dial(self.held[1])
            dial.setValue(max(5.0, 5.0 * round((self._start_value + travel.x() / 4.0) / 5.0))
                          if abs(travel.x()) >= 4 else self._start_value)
        elif self.held[1] == "angle":
            value = max(0.0, min(180.0, round(self._start_value + travel.x() / 2.0)))
            if value != window.smooth_angle.value():
                window.smoothing_tools.drag_angle(value)

    def release(self, event) -> bool:
        if self.held is None:
            return False
        if event.button() == Qt.MouseButton.LeftButton:
            if self.held[0] == "size":
                self.held = None
                self.canvas.window.shape_sizer.finish()
            elif self.held[1:] == ("angle",):
                self.held = None
                window = self.canvas.window
                window.smoothing_tools.finish_angle(window.smooth_angle.value() != self._start_value)
            self.stop()
        event.accept()
        return True

    def cancel(self) -> bool:
        """Put back the value a running drag started from."""
        if self.held is None:
            return False
        if self.held[0] == "knob" or self.held[1] == "falloff":
            self.canvas.window.soft_falloff.setValue(self._start_value)
        elif self.held[1] in ("pinch", "bubble", "snap_angle", "snap_percent"):
            self._dial(self.held[1]).setValue(self._start_value)
        elif self.held[1] == "angle":
            self.canvas.window.smooth_angle.setValue(self._start_value)
        self.stop()
        return True

    def leave(self):
        if self.hover is not None:
            self.hover = None
            self._plain_cursor()
            self.canvas.update()

    def stop(self):
        if self.held is not None:
            if self.held[0] == "size":
                self.canvas.window.shape_sizer.cancel()
            elif self.held[1:] == ("angle",):
                self.canvas.window.smoothing_tools.cancel_angle()
            self.held = None
            self.canvas.update()

    # -- drawing ----------------------------------------------------------

    def draw(self, painter: QPainter):
        drawing = self.canvas.window.shape_drawing
        if drawing.active:
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            drawing.draw(painter, self.canvas)
            self._draw_snap(painter)
            self._draw_bar(painter)
            items = self.bar_items()
            if items:  # what to do next, right above the button
                text = drawing.readout() or drawing.hint()
                painter.setFont(_font(12))
                width = QFontMetricsF(painter.font()).horizontalAdvance(text) + 14
                self._pill(painter, QPointF((self.canvas.width() - width) / 2, min(rect.top() for rect, _text in items.values()) - 26), text)
            painter.restore()
            return
        if not self._editing():
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self._draw_size_handles(painter)
        self._draw_soft_ring(painter)
        try:
            self._draw_handles(painter)
        except (ValueError, KeyError, ArithmeticError):
            pass  # nothing selected, or the selection is out of sight
        self._draw_snap(painter)
        self._draw_bar(painter)
        painter.restore()

    def _draw_snap(self, painter: QPainter):
        held = self.hover[1] if self.hover and self.hover[0] == "grab" else None
        marked = self.canvas.window.snapping.draw(painter, self.canvas, self.canvas.window.snapping.shown or held)
        if marked:
            self._pill(painter, *marked)

    def _draw_bar(self, painter: QPainter):
        window = self.canvas.window
        painter.setFont(_font(12))
        for name, (rect, text) in self.bar_items().items():
            here = ("bar", name) in (self.hover, self.held)
            on = {**{f"snap_{kind}": box.isChecked() for kind, box in window.snap_kinds.items()},
                  "snap": window.snapping.is_on(), "soft": window.soft_enabled.isChecked(), "copy": window._copy_next,
                  "size": window.shape_sizer.on, "smooth": window.smoothing_tools.on}.get(name, name == window.transform_tool.currentData()
                                                     and not window.shape_sizer.on)
            painter.setPen(QPen(QColor("#ffffff") if here else QColor("#39c9b7"), 1.2))
            painter.setBrush(QColor("#1f9a8e") if on else QColor("#1f5f66") if here else QColor("#14343b"))
            painter.drawRoundedRect(rect, 5, 5)
            painter.setPen(QColor("#ffffff"))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
            if name in _DRAGGED:  # little arrows: this one is dragged sideways
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(_KNOB_COLOR)
                middle = rect.center().y()
                for tip, back in ((rect.left() + 4, rect.left() + 9), (rect.right() - 4, rect.right() - 9)):
                    painter.drawPolygon(QPolygonF([QPointF(tip, middle), QPointF(back, middle - 4),
                                                   QPointF(back, middle + 4)]))

    def _draw_size_handles(self, painter: QPainter):
        window = self.canvas.window
        shown = window.shape_sizer.settings()
        factor = window._unit_to_meters(window.display_unit)
        for handle, spot, _world, _direction in window.shape_sizer.handles(self.canvas):
            lit = ("size", handle.key) in (self.hover, self.held)
            painter.setPen(QPen(QColor("#101820"), 1.6))
            painter.setBrush(_LIT if lit else _KNOB_COLOR)
            painter.drawRect(QRectF(spot[0] - 6, spot[1] - 6, 12, 12))
            self._pill(painter, QPointF(spot[0] + 12, spot[1] - 10),
                       f"{handle.label} {shown[1][handle.key] / factor:.2f} {window.display_unit}")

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
        if dragging and drag.get("readout"):
            painter.setFont(_font(12))
            width = QFontMetricsF(painter.font()).horizontalAdvance(drag["readout"]) + 14
            left = center[0] + 16 if center[0] < canvas.width() / 2 else center[0] - 16 - width
            self._pill(painter, QPointF(left, center[1] + 18), drag["readout"])
