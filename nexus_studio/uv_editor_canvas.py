# SPDX-License-Identifier: GPL-2.0-or-later
"""The drawing area of the UV Editor: choosing and dragging points, edges and polygons of a UV map."""

from __future__ import annotations

from dataclasses import replace
import math

import numpy as np

try:
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QLineF, QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QImage, QImageReader, QPainter, QPen, QPolygonF, QTransform
    from PySide6.QtWidgets import QWidget
except ImportError as exc:  # pragma: no cover - requires optional desktop dependency
    raise RuntimeError(
        "The Nexus standalone desktop needs PySide6. Install the optional UI dependency "
        "from requirements-standalone-ui.txt."
    ) from exc

from .appearance import view_color
from .background_workers import _MAX_UV_PREVIEW_IMAGE_PIXELS
from .uv_checker import CHECKER, checker_picture
from .uv_layouts import refusal
from .uv_edit import LEVELS, UvLayout, box_of, transformed
from .uv_unwrap import edge_uses, pieces_of, split_edges, touching

TOOLS = ("move", "rotate", "scale", "freeform", "stitch")
_START, _GRAB, _NEAR = 4.0, 10.0, 10.0
_ARM, _RING, _KNOB = 48.0, 46.0, 24.0
_LIVE = 60_000  # corners; the model follows a drag up to this size
_CUT, _LIT, _GIZMO, _DARK = QColor("#46c46a"), QColor("#ffe14d"), QColor("#ff9f43"), QColor("#101820")


class UVEditorCanvas(QWidget):
    """Shows the UV map of the active object. Every drag becomes one undo step."""

    def __init__(self, window):
        super().__init__()
        self.window = window
        self.setMinimumSize(300, 200)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.zoom, self.pan = 1.0, QPointF()
        self.show_diffuse_texture = True
        self._texture_cache_key = None
        self._texture_cache_image = QImage()
        self._texture_cache_error = None
        self.tool, self.level, self.element = "freeform", "polygon", False
        self.selected_uv_faces: set[int] = set()  # follows the polygons selected on the model
        self.marks = {"vertex": set(), "edge": set()}  # corners of the map
        self.panel = None
        self._selection_context = None
        self._layout_known = self._lines_known = None
        self._press = self.drag = self._pan_start = None
        self._hover = None
        self._borders_known = None
        self._stitch_over = None  # the edge under the mouse, for the Stitch tool

    # -- what is shown ----------------------------------------------------------

    def _active_uv(self):
        obj = self.window.scene.objects.get(self.window.scene.active_object_id)
        if obj is None or not obj.mesh.active_uv_map:
            return None, None, None
        return obj, obj.mesh.active_uv_map, obj.mesh.uv_maps.get(obj.mesh.active_uv_map)

    def layout_now(self) -> UvLayout | None:
        """The points, edges and pieces of the map, without what a drag is doing to it."""
        if self.drag is not None:
            return self.drag["layout"]
        obj, _name, uvs = self._active_uv()
        if obj is None or not uvs:
            return None
        mesh, known = obj.mesh, self._layout_known
        if (known is None or known[0] is not uvs or known[1] is not mesh.faces or known[2] is not mesh.vertices
                or known[3] != mesh.seams):
            known = self._layout_known = uvs, mesh.faces, mesh.vertices, list(mesh.seams), UvLayout(mesh, uvs)
        return known[4]

    def _scale(self) -> float:
        return max(1.0, min(self.width(), self.height()) - 56.0) * self.zoom

    def _screen_point(self, uv):
        scale = self._scale()
        return QPointF(self.width() * .5 + (uv[0] - .5) * scale + self.pan.x(),
                       self.height() * .5 - (uv[1] - .5) * scale + self.pan.y())

    def _screen_points(self, spots) -> np.ndarray:
        scale = self._scale()
        return np.column_stack((self.width() * .5 + (spots[:, 0] - .5) * scale + self.pan.x(),
                                self.height() * .5 - (spots[:, 1] - .5) * scale + self.pan.y()))

    def _uv_point(self, point):
        scale = self._scale()
        return ((point.x() - self.width() * .5 - self.pan.x()) / scale + .5,
                .5 - (point.y() - self.height() * .5 - self.pan.y()) / scale)

    def reset_view(self):
        self.zoom, self.pan = 1.0, QPointF()
        self.update()

    def show_selected(self):
        """Zoom to what is selected, or to the whole map."""
        layout = self.layout_now()
        if layout is None or not len(layout.spots):
            self.reset_view()
            return
        points = self.selected_points()
        low, high = box_of(layout.spots[points] if len(points) else layout.spots)
        size = max(float((high - low).max()), 0.02)
        self.zoom = min(40.0, max(.05, 1.0 / size))
        middle, scale = (low + high) / 2.0, self._scale()
        self.pan = QPointF(-(middle[0] - .5) * scale, (middle[1] - .5) * scale)
        self.update()

    # -- what is selected ----------------------------------------------------------

    def set_tool(self, tool: str):
        if tool not in TOOLS:
            raise ValueError(f"Unknown UV editor tool: {tool}")
        self.cancel()
        self.tool = tool
        self._stitch_over = self._hover = None
        self.update()

    def set_level(self, level: str):
        if level not in LEVELS:
            raise ValueError(f"Unknown UV editor level: {level}")
        self.cancel()
        self.level = level
        if self.tool == "stitch":
            self.tool = "freeform"
        self._changed()

    def chosen(self) -> set:
        """The chosen polygons, or the chosen corners at the other levels."""
        return self.selected_uv_faces if self.level == "polygon" else self.marks[self.level]

    def selected_points(self) -> np.ndarray:
        layout = self.layout_now()
        if layout is None:
            return np.zeros(0, dtype=np.intp)
        return layout.points(self.level, self.chosen())

    def selected_faces(self) -> set:
        """The polygons that the choice belongs to."""
        layout = self.layout_now()
        if self.level == "polygon" or layout is None:
            return set(self.selected_uv_faces)
        return {int(layout.face_of[corner]) for corner in self.marks[self.level]}

    def choose(self, chosen):
        """Select these polygons (on the model too), or these corners."""
        chosen = set(chosen)
        obj, _name, _uvs = self._active_uv()
        if self.level != "polygon":
            self.marks[self.level] = chosen
        elif obj is not None and (chosen or self.window.scene.component_object_id == obj.id
                                  and self.window.scene.selection_mode == "face"):
            self.selected_uv_faces = chosen
            self.window.scene.set_component_selection(obj.id, "face", sorted(chosen))
            self.window.mark_dirty()
            self.window.refresh_scene()
        self._changed()

    def _changed(self):
        if self.panel is not None:
            self.panel.refresh()
        self.update()

    def select_all_uv_faces(self):
        layout = self.layout_now()
        if layout is None:
            self.window.statusBar().showMessage("This model has no UV map yet. Click a button in UVW Map, or Auto Unwrap", 5000)
            return
        self.choose(range(len(layout.faces) if self.level == "polygon" else len(layout.point_of)))

    def clear_uv_selection(self):
        self.choose(())

    def _sync_selection_context(self, obj, map_name):
        """Follow the model: another object, another map, other polygons selected there."""
        scene = self.window.scene
        context = (obj.id if obj else None, map_name, len(obj.mesh.faces) if obj else 0)
        if context != self._selection_context:
            self._selection_context = context
            self._press = self._hover = None
            self.marks = {"vertex": set(), "edge": set()}
        desired = set()
        if obj is not None and scene.selection_mode == "face" and scene.component_object_id == obj.id:
            desired = {index for index in scene.selected_face_indices if 0 <= index < len(obj.mesh.faces)}
        self.selected_uv_faces = desired

    # -- finding things under the mouse -----------------------------------------------

    def _hit(self, layout, point) -> set:
        """What a click takes: polygons, or corners at the other levels. Empty beside everything."""
        spots = self._screen_points(layout.spots)
        mouse = np.array((point.x(), point.y()))
        found = set()
        if self.level == "vertex":
            away = np.hypot(*(spots - mouse).T)
            if len(away) and away.min() <= _NEAR:
                # A point that is selected already comes first, so it can be picked up and moved off another one.
                near = np.flatnonzero(away <= away.min() + 0.5)
                mine = np.intersect1d(near, self.selected_points())
                found = set(np.flatnonzero(layout.point_of == (mine[0] if len(mine) else near[0])).tolist())
        elif self.level == "edge":
            one, span = spots[layout.edges[:, 0]], spots[layout.edges[:, 1]] - spots[layout.edges[:, 0]]
            along = np.clip(((mouse - one) * span).sum(axis=1) / np.maximum((span * span).sum(axis=1), 1e-12), 0.0, 1.0)
            away = np.hypot(*(one + along[:, None] * span - mouse).T)
            if len(away) and away.min() <= _NEAR:
                near = np.flatnonzero(away <= away.min() + 0.5).tolist()
                mine = [index for index in near if self.marks["edge"] & set(layout.places[index])]
                found = set(layout.places[(mine or near)[0]])
        else:
            corners = spots[layout.point_of]
            inside = ((np.minimum.reduceat(corners, layout.starts) <= mouse).all(axis=1)
                      & (np.maximum.reduceat(corners, layout.starts) >= mouse).all(axis=1))
            hits = [face for face in np.flatnonzero(inside)[::-1].tolist()
                    if self._polygon(corners, layout, face).containsPoint(point, Qt.FillRule.OddEvenFill)]
            found = set(next(([face] for face in hits if face in self.selected_uv_faces), hits[:1]))
        return layout.whole_pieces(self.level, found) if self.element and found else found

    @staticmethod
    def _polygon(corners, layout, face) -> QPolygonF:
        start = int(layout.starts[face])
        return QPolygonF([QPointF(x, y) for x, y in corners[start:start + int(layout.counts[face])].tolist()])

    def _within(self, layout, area: QRectF) -> set:
        """Everything the selection rectangle holds; polygons and edges count when all of them is inside."""
        spots = self._screen_points(layout.spots)
        inside = ((spots >= (area.left(), area.top())) & (spots <= (area.right(), area.bottom()))).all(axis=1)
        if self.level == "vertex":
            found = set(np.flatnonzero(inside[layout.point_of]).tolist())
        elif self.level == "edge":
            found = {corner for index in np.flatnonzero(inside[layout.edges].all(axis=1)).tolist() for corner in layout.places[index]}
        else:
            found = set(np.flatnonzero(np.logical_and.reduceat(inside[layout.point_of], layout.starts)).tolist())
        return layout.whole_pieces(self.level, found) if self.element and found else found

    def _box(self, spots) -> QRectF | None:
        """The frame around the selection on screen, a little larger, so its squares never cover the points."""
        points = self.selected_points()
        if not len(points):
            return None
        low, high = box_of(self._screen_points(spots[points]))
        middle, half = (low + high) / 2.0, np.maximum((high - low) / 2.0, 4.0) + 11.0
        return QRectF(QPointF(*(middle - half)), QPointF(*(middle + half)))

    def _handles(self, box: QRectF) -> list:
        """[(what, spot)] of the tool's handles."""
        middle = box.center()
        if self.tool == "move":
            return [("u", middle + QPointF(_ARM, 0)), ("v", middle - QPointF(0, _ARM)), ("free", middle)]
        if self.tool == "scale":
            return [("width", middle + QPointF(_ARM, 0)), ("height", middle - QPointF(0, _ARM)), ("even", middle)]
        if self.tool != "freeform":
            return []
        turns = [QPointF(middle.x(), box.top()), QPointF(box.right(), middle.y()), QPointF(middle.x(), box.bottom()),
                 QPointF(box.left(), middle.y())]
        return [*((f"corner{index}", spot) for index, spot in enumerate(
            (box.topLeft(), box.topRight(), box.bottomRight(), box.bottomLeft()))),
            *(("turn", spot) for spot in turns)]

    def handle_at(self, point) -> str | None:
        layout = self.layout_now()
        box = self._box(layout.spots) if layout is not None and self.tool != "stitch" else None
        if box is None:
            return None
        near = [(math.hypot(spot.x() - point.x(), spot.y() - point.y()), index, what)
                for index, (what, spot) in enumerate(self._handles(box))]
        near = [item for item in near if item[0] <= _GRAB]
        if near:
            return min(near)[2]
        middle = box.center()
        away = math.hypot(point.x() - middle.x(), point.y() - middle.y())
        if self.tool == "rotate":
            return "turn" if abs(away - _RING) <= _GRAB else None
        if self.tool == "freeform":
            return "free" if box.contains(point) else None
        arm = "u" if abs(point.y() - middle.y()) <= 6.0 and 0.0 < point.x() - middle.x() < _ARM else (
            "v" if abs(point.x() - middle.x()) <= 6.0 and 0.0 < middle.y() - point.y() < _ARM else None)
        return {"u": "width", "v": "height"}.get(arm) if self.tool == "scale" else arm

    # -- the Stitch tool ------------------------------------------------------------

    def _borders(self, obj, uv_faces):
        """Edges where two pieces of the UV map can be joined: [(edge, its two places in the map)]."""
        known = self._borders_known
        if known is None or known[0] is not uv_faces or known[1] is not obj.mesh.faces:
            faces = touching(obj.mesh)[0]
            uses, found = edge_uses(faces), []
            cuts = split_edges(faces, uv_faces, uses)
            piece = {index: number for number, group in enumerate(pieces_of(faces, cuts, uses)) for index in group}
            for edge in cuts:
                places = uses[edge]
                if len(places) == 2 and piece[places[0][0]] != piece[places[1][0]]:
                    # The points of the model itself, which can be others than the ones that touch.
                    index, corner = places[0]
                    own = obj.mesh.faces[index]
                    found.append(((own[corner], own[(corner + 1) % len(own)]), [
                        (uv_faces[face][at], uv_faces[face][(at + 1) % len(uv_faces[face])]) for face, at in places]))
            known = self._borders_known = uv_faces, obj.mesh.faces, found
        return known[2]

    def _border_at(self, obj, uv_faces, point):
        """The joinable edge nearest to the mouse, or ``None``."""
        best, nearest = None, 10.0
        x, y = point.x(), point.y()
        for border in self._borders(obj, uv_faces):
            for side in border[1]:
                one, two = map(self._screen_point, side)
                across, down = two.x() - one.x(), two.y() - one.y()
                long = across * across + down * down
                along = 0.0 if long < 1e-12 else min(1.0, max(0.0, ((x - one.x()) * across + (y - one.y()) * down) / long))
                away = math.hypot(x - one.x() - along * across, y - one.y() - along * down)
                if away < nearest:
                    best, nearest = border, away
        return best

    # -- the picture behind it ---------------------------------------------------------

    def _map_role(self) -> str:
        chosen = self.window.uv_map_role.currentData() if hasattr(self.window, "uv_map_role") else None
        if chosen in ("ao", "checker"):  # these do not belong to a material
            return chosen
        return (self.window.material_map_role.currentData() if hasattr(self.window, "material_map_role") else None) or "diffuse"

    def _material_map_preview(self, obj):
        if not self.show_diffuse_texture:
            return None, None
        role = self._map_role()
        payload = None
        if role == "checker":
            asset_id, payload = CHECKER, checker_picture()
        elif role == "ao":
            asset_id = obj.ao_map
        else:
            selected_material = self.window.material_select.currentData() if hasattr(self.window, "material_select") else None
            material_id = selected_material or obj.material_id
            if not material_id:
                return None, None
            material = self.window.scene.materials.get(material_id)
            asset_id = material.texture_maps.get(role) if material else None
        if not asset_id:
            return None, None
        payload = payload or self.window._project_assets.get(asset_id)
        key = (asset_id, id(payload), len(payload) if isinstance(payload, bytes) else None)
        if key == self._texture_cache_key:
            return (self._texture_cache_image if not self._texture_cache_image.isNull() else None,
                    self._texture_cache_error)
        self._texture_cache_key = key
        self._texture_cache_image = QImage()
        self._texture_cache_error = None
        if not isinstance(payload, bytes):
            self._texture_cache_error = f"{role.title()} image is not embedded in this project"
            return None, self._texture_cache_error
        buffer = QBuffer()
        buffer.setData(QByteArray(payload))
        if not buffer.open(QIODevice.OpenModeFlag.ReadOnly):
            self._texture_cache_error = f"Could not open the embedded {role} image"
            return None, self._texture_cache_error
        reader = QImageReader(buffer)
        reader.setDecideFormatFromContent(True)
        reader.setAutoTransform(True)
        dimensions = reader.size()
        if not dimensions.isValid() or dimensions.width() < 1 or dimensions.height() < 1:
            self._texture_cache_error = reader.errorString() or f"{role.title()} image dimensions are invalid"
            buffer.close()
            return None, self._texture_cache_error
        if dimensions.width() * dimensions.height() > _MAX_UV_PREVIEW_IMAGE_PIXELS:
            self._texture_cache_error = f"{role.title()} preview is limited to 16 megapixels"
            buffer.close()
            return None, self._texture_cache_error
        image = reader.read()
        buffer.close()
        if image.isNull():
            self._texture_cache_error = reader.errorString() or f"{role.title()} image could not be decoded"
            return None, self._texture_cache_error
        self._texture_cache_image = image
        return image, None

    def _diffuse_preview(self, obj):
        """Compatibility alias retained for existing callers and focused tests."""
        return self._material_map_preview(obj)

    def _color(self, *rgb):
        return QColor(*view_color(rgb, getattr(self.window, "light_mode", False)))

    # -- drawing -------------------------------------------------------------------

    def _lines(self, layout, moving):
        """(ordinary edges, cut edges) that stay in place, in UV units; kept until something changes."""
        known = self._lines_known
        if known is None or known[0] is not layout or known[1] != moving:
            still = np.ones(len(layout.edges), dtype=bool)
            if moving:
                loose = np.zeros(len(layout.spots), dtype=bool)
                loose[self.drag["points"]] = True
                still = ~loose[layout.edges].any(axis=1)
            ends = layout.spots[layout.edges].reshape(-1, 4)
            known = self._lines_known = (layout, moving, [
                [QLineF(*line) for line in ends[still & wanted].tolist()] for wanted in (~layout.cut, layout.cut)], ~still)
        return known[2], known[3]

    def paintEvent(self, event):  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), self._color(14, 21, 28))
        low, high = self._screen_point((0, 0)), self._screen_point((1, 1))
        x0, x1 = sorted((low.x(), high.x()))
        y0, y1 = sorted((low.y(), high.y()))
        square = QRectF(x0, y0, x1 - x0, y1 - y0)
        painter.fillRect(square, self._color(23, 34, 42))
        obj, map_name, uv_faces = self._active_uv()
        self._sync_selection_context(obj, map_name)
        notes = []
        if obj is not None:
            image, texture_error = self._diffuse_preview(obj)
            if image is not None:
                painter.save()
                painter.setOpacity(0.88)
                painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                painter.drawImage(square, image)
                painter.restore()
            if texture_error:
                notes.append(texture_error)
        painter.setPen(QPen(self._color(46, 64, 73), 1))
        for step in range(5):
            value = step / 4
            painter.drawLine(self._screen_point((value, 0)), self._screen_point((value, 1)))
            painter.drawLine(self._screen_point((0, value)), self._screen_point((1, value)))
        painter.setPen(QPen(self._color(55, 194, 177), 2))
        painter.drawRect(square)
        layout = self.layout_now()
        if layout is None:
            painter.setPen(self._color(166, 185, 195))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter,
                             "Select a model with a UV map.\nUVW Map and Auto Unwrap both make one.")
            return
        self._draw_map(painter, layout)
        if self.tool == "stitch":
            borders = self._borders(obj, uv_faces)
            painter.setPen(QPen(QColor("#ffb347"), 2))
            for _edge, sides in borders:
                for side in sides:
                    painter.drawLine(*map(self._screen_point, side))
            over = self._stitch_over
            if over is not None and any(over is border for border in borders):
                painter.setPen(QPen(_LIT, 5))
                for side in over[1]:
                    painter.drawLine(*map(self._screen_point, side))
            notes.append("Click an orange edge to join the two pieces that share it" if borders
                         else "Nothing to join: everything is one piece")
        else:
            self._draw_gizmo(painter, layout)
        press = self._press
        if press is not None and press.get("area") is not None:
            painter.setPen(QPen(self._color(67, 210, 194), 1, Qt.PenStyle.DashLine))
            painter.setBrush(QColor(54, 191, 178, 42))
            painter.drawRect(press["area"])
        painter.setPen(self._color(188, 198, 205))
        for row, text in enumerate(notes):
            painter.drawText(12, 22 + 18 * row, text)

    def _draw_map(self, painter, layout):
        spots = self.drag["spots"] if self.drag is not None else layout.spots
        (plain, cuts), loose = self._lines(layout, self.drag is not None)
        scale = self._scale()
        faint = QPen(self._color(142, 162, 172), 1)
        painter.save()
        if len(layout.edges) > 20_000:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        corner = self._screen_point((0, 0))
        painter.setTransform(QTransform(scale, 0, 0, -scale, corner.x(), corner.y()), True)
        for pen, lines in ((faint, plain), (QPen(_CUT, 1.6), cuts)):
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.drawLines(lines)
        painter.restore()
        screen = self._screen_points(spots)
        if loose.any():
            for pen, wanted in ((faint, loose & ~layout.cut), (QPen(_CUT, 1.6), loose & layout.cut)):
                painter.setPen(pen)
                painter.drawLines([QLineF(*line) for line in screen[layout.edges[wanted]].reshape(-1, 4).tolist()])
        bright = self._color(82, 220, 200)
        if self.level == "polygon":
            fill = QColor(bright)
            fill.setAlpha(80)
            painter.setBrush(fill)
            painter.setPen(QPen(bright, 1.6))
            corners = screen[layout.point_of]
            for face in self.selected_uv_faces:
                if face < len(layout.faces):
                    painter.drawPolygon(self._polygon(corners, layout, face))
        elif self.level == "edge":
            painter.setPen(QPen(bright, 3))
            wanted = sorted({layout.edge_at[mark] for mark in self.marks["edge"]})
            painter.drawLines([QLineF(*line) for line in screen[layout.edges[wanted]].reshape(-1, 4).tolist()])
        else:
            seen = ((screen > -5) & (screen < (self.width() + 5, self.height() + 5))).all(axis=1)
            mine = np.zeros(len(screen), dtype=bool)
            mine[self.selected_points()] = True
            if seen.sum() <= 20_000:
                painter.setPen(QPen(self._color(188, 203, 210), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawPoints(QPolygonF([QPointF(x, y) for x, y in screen[seen & ~mine].tolist()]))
            painter.setPen(QPen(QColor("#ff5050"), 8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawPoints(QPolygonF([QPointF(x, y) for x, y in screen[seen & mine].tolist()]))

    def _draw_gizmo(self, painter, layout):
        box = self._box(self.drag["spots"] if self.drag is not None else layout.spots)
        if box is None:
            return
        lit = self.drag["what"] if self.drag is not None else self._hover
        middle = box.center()
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if self.tool == "freeform":
            painter.setPen(QPen(_LIT if lit == "free" else _GIZMO, 1.8))
            painter.drawRect(box)
        elif self.tool == "rotate":
            painter.setPen(QPen(_LIT if lit == "turn" else _GIZMO, 3))
            painter.drawEllipse(middle, _RING, _RING)
        for what, spot in self._handles(box):
            color = _LIT if what == lit else _GIZMO
            if what in ("u", "v", "width", "height"):
                painter.setPen(QPen(color, 3))
                painter.drawLine(middle, spot)
            painter.setPen(QPen(_DARK, 1.4))
            painter.setBrush(color)
            if what in ("u", "v"):
                way = QPointF(1, 0) if what == "u" else QPointF(0, -1)
                side = QPointF(way.y(), -way.x())
                painter.drawPolygon(QPolygonF([spot + way * 10, spot - way * 4 + side * 6, spot - way * 4 - side * 6]))
            elif what in ("turn", "free"):
                painter.drawEllipse(spot, 6, 6)
            else:
                painter.drawRect(QRectF(spot.x() - 5, spot.y() - 5, 10, 10))
        if self.drag is not None and self.drag.get("text"):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(13, 20, 28, 225))
            place = QRectF(box.right() + 12, box.top() - 24, painter.fontMetrics().horizontalAdvance(self.drag["text"]) + 14, 20)
            painter.drawRoundedRect(place, 5, 5)
            painter.setPen(QColor("#ffffff"))
            painter.drawText(place, Qt.AlignmentFlag.AlignCenter, self.drag["text"])

    # -- mouse ---------------------------------------------------------------------

    def mousePressEvent(self, event):  # noqa: N802
        if event.button() == Qt.MouseButton.MiddleButton:
            self._pan_start = (event.position(), QPointF(self.pan))
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        obj, map_name, uv_faces = self._active_uv()
        self._sync_selection_context(obj, map_name)
        layout = self.layout_now()
        if layout is None:
            self.window.statusBar().showMessage("Select a model with a UV map first", 4000)
            return
        cursor = event.position()
        if self.tool == "stitch":
            border = self._border_at(obj, uv_faces, cursor)
            self._stitch_over = None
            if border is not None and self.window._run("stitch_uv_edge", {
                    "object_id": obj.id, "map_name": map_name, "edge": list(border[0])}) is not None:
                self.window.statusBar().showMessage("Joined. If pieces overlap now, click Clear and then Pack.", 8000)
            self.update()
            return
        keys = event.modifiers()
        taking = bool(keys & Qt.KeyboardModifier.AltModifier)
        adding = not taking and bool(keys & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier))
        what = self.handle_at(cursor)
        self._press = {"spot": cursor, "adding": adding, "taking": taking, "what": what, "area": None, "clicked": False}
        # A handle can be dragged with Ctrl held; everywhere else Ctrl, Shift and Alt change the selection.
        if what is not None and not (adding or taking):
            return
        hit = self._hit(layout, cursor)
        if what is not None and what != "free" and not hit:
            return
        self._press["what"] = None
        if not hit:
            return
        self._press["clicked"] = True
        chosen = self.chosen()
        if taking:
            self.choose(chosen - hit)
        elif adding:
            self.choose(chosen - hit if hit <= chosen else chosen | hit)
        else:
            if not hit <= chosen:
                self.choose(hit)
            self._press["what"] = {"rotate": "turn", "scale": "even"}.get(self.tool, "free")

    def _begin(self, press) -> bool:
        layout, points = self.layout_now(), self.selected_points()
        obj, map_name, _uvs = self._active_uv()
        if not len(points) or not self.window._ensure_editable():
            return False
        if refusal(obj):
            self.window.report_error(f"{refusal(obj)}.")
            return False
        if obj.id in self.window.scene.protected_components:
            self.window.statusBar().showMessage("This object is protected.", 3500)
            return False
        low, high = box_of(layout.spots[points])
        self.drag = {"object": obj, "map_name": map_name, "mesh": obj.mesh, "layout": layout, "points": points,
                     "spots": layout.spots, "what": press["what"], "low": low, "high": high,
                     "start": np.array(self._uv_point(press["spot"])), "text": ""}
        return True

    def mouseMoveEvent(self, event):  # noqa: N802
        point = event.position()
        if self._pan_start is not None:
            start, initial = self._pan_start
            self.pan = QPointF(initial.x() + point.x() - start.x(), initial.y() + point.y() - start.y())
            self.update()
            return
        if self.tool == "stitch":
            obj, _map_name, uv_faces = self._active_uv()
            over = self._border_at(obj, uv_faces, point) if obj is not None and uv_faces is not None else None
            if over is not self._stitch_over:
                self._stitch_over = over
                self.update()
            return
        press = self._press
        if press is None:
            over = self.handle_at(point)
            if over != self._hover:
                self._hover = over
                self.setCursor(Qt.CursorShape.SizeAllCursor) if over else self.unsetCursor()
                self.update()
            return
        away = point - press["spot"]
        if self.drag is None and press["area"] is None and math.hypot(away.x(), away.y()) < _START:
            return
        if press["what"] is None:
            if not press["clicked"]:
                press["area"] = QRectF(press["spot"], point).normalized()
                self.update()
            return
        if self.drag is None and not self._begin(press):
            self._press = None
            return
        self._drag_to(np.array(self._uv_point(point)), bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
                      if hasattr(event, "modifiers") else False)

    def _drag_to(self, now, free: bool):
        drag = self.drag
        what, low, high, start = drag["what"], drag["low"], drag["high"], drag["start"]
        center, change = (low + high) / 2.0, {}
        if what in ("free", "u", "v"):
            offset = (now - start) * ((1.0, 0.0) if what == "u" else (0.0, 1.0) if what == "v" else (1.0, 1.0))
            change["offset"] = offset
            drag["text"] = f"{offset[0]:+.3f}, {offset[1]:+.3f}"
        elif what == "turn":
            first, second = start - center, now - center
            angle = math.degrees(math.atan2(second[1], second[0]) - math.atan2(first[1], first[0]))
            angle = (angle + 180.0) % 360.0 - 180.0
            snap = getattr(self.window, "angle_snap", None)
            if snap is not None and snap.isChecked():
                step = self.window.angle_step.value()
                angle = round(angle / step) * step
            elif abs(angle - 90.0 * round(angle / 90.0)) <= 2.0:
                angle = 90.0 * round(angle / 90.0)
            change["degrees"] = angle
            drag["text"] = f"{angle:.0f}\u00b0"
        else:
            if what.startswith("corner"):  # the corner across stays where it is
                index = int(what[-1])
                reach = np.array((1.0 if index in (1, 2) else -1.0, 1.0 if index in (0, 1) else -1.0))
                least = 8.0 / self._scale()
                size = np.maximum(high - low, least)
                center = center - reach * size / 2.0
                factors = 1.0 + (now - start) * reach / size
                if not free:
                    factors = np.full(2, 1.0 + float(((now - start) * reach * size).sum() / (size * size).sum()))
            elif what == "even":
                factors = np.full(2, math.dist(now, center) / max(math.dist(start, center), 12.0 / self._scale())
                                  if math.dist(start, center) > 12.0 / self._scale()
                                  else 1.0 + float((now - start).sum()) * self._scale() / 100.0)
            else:
                axis = 0 if what == "width" else 1
                factors = np.ones(2)
                factors[axis] = 1.0 + (now - start)[axis] * self._scale() / _ARM
            factors = np.clip(factors, 0.001, 1000.0)
            change["scale"] = factors
            drag["text"] = " x ".join(f"{100.0 * value:.0f}%" for value in (factors[:1] if factors[0] == factors[1] else factors))
        drag["spots"] = transformed(drag["layout"], drag["points"], center, **change)
        if len(drag["layout"].point_of) <= _LIVE:  # the picture slides over the model at the same time
            mesh = drag["mesh"]
            drag["object"].mesh = replace(mesh, uv_maps={**mesh.uv_maps, drag["map_name"]: drag["layout"].corners_uvs(drag["spots"])})
            self.window._refresh_transform_preview()
        self.update()

    def _put_back(self):
        drag, self.drag = self.drag, None
        self._lines_known = None
        if drag is not None and self.window.scene.objects.get(drag["object"].id) is drag["object"]:
            drag["object"].mesh = drag["mesh"]
        return drag

    def mouseReleaseEvent(self, event):  # noqa: N802
        if event.button() == Qt.MouseButton.MiddleButton:
            self._pan_start = None
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        press, self._press = self._press, None
        if self.drag is not None:
            drag = self._put_back()
            self.keep(drag["layout"], drag["spots"])
            self.window._refresh_transform_preview()
        elif press is not None and press["area"] is not None:
            found, chosen = self._within(self.layout_now(), press["area"]), self.chosen()
            self.choose(chosen - found if press["taking"] else chosen | found if press["adding"] else found)
        elif press is not None and not press["clicked"] and (press["what"] in (None, "free")):
            hit = self._hit(self.layout_now(), press["spot"])  # a click inside the frame still selects
            if hit or not press["adding"] and not press["taking"]:
                self.choose(hit)
        self.update()

    def keep(self, layout, spots, *more) -> bool:
        """Make these spots the UV map, with further operations, as one undo step."""
        from .operations import OperationRequest
        obj, map_name, _uvs = self._active_uv()
        change = layout.change(spots)
        requests = [OperationRequest(name, {"object_id": obj.id, **values}) for name, values in more]
        if change["corners"]:
            requests.insert(0, OperationRequest("move_uvs", {"object_id": obj.id, "map_name": map_name, **change}))
        if not requests:
            return False
        if not self.window._ensure_editable():
            return False
        try:
            self.window.engine.execute_batch(requests)
        except (ValueError, KeyError, IndexError) as exc:
            self.window.report_error(str(exc))
            return False
        self.window.mark_dirty()
        self.window.refresh_scene()
        self._changed()
        return True

    def cancel(self) -> bool:
        """Drop a drag or a selection rectangle; the map is as it was."""
        busy = self.drag is not None or self._press is not None
        if self.drag is not None:
            self._put_back()
            self.window._refresh_transform_preview()
        self._press = None
        self.update()
        return busy

    def keyPressEvent(self, event):  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            if not self.cancel() and self.tool == "stitch":
                self.window.set_uv_editor_tool("freeform")
            event.accept()
            return
        super().keyPressEvent(event)

    def leaveEvent(self, event):  # noqa: N802
        self._hover = None
        self.update()
        super().leaveEvent(event)

    def wheelEvent(self, event):  # noqa: N802
        """Zoom, keeping the spot under the mouse in place."""
        spot = self._uv_point(event.position())
        self.zoom = min(40.0, max(.05, self.zoom * (1.15 if event.angleDelta().y() > 0 else 1 / 1.15)))
        self.pan += event.position() - self._screen_point(spot)
        self.update()
