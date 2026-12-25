# SPDX-License-Identifier: GPL-2.0-or-later
"""UV editor canvas for viewing, selecting and moving texture coordinates."""

from __future__ import annotations

import math

try:
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QImage, QImageReader, QPainter, QPen, QPolygonF
    from PySide6.QtWidgets import QWidget
except ImportError as exc:  # pragma: no cover - requires optional desktop dependency
    raise RuntimeError(
        "The Nexus standalone desktop needs PySide6. Install the optional UI dependency "
        "from requirements-standalone-ui.txt."
    ) from exc

from .appearance import view_color
from .background_workers import _MAX_UV_PREVIEW_IMAGE_PIXELS
from .uv_unwrap import edge_uses, pieces_of, split_edges, touching


class UVEditorCanvas(QWidget):
    """Dockable UV map view with one undoable operation per dragged corner."""

    def __init__(self, window):
        super().__init__()
        self.window = window
        self.setMinimumSize(300, 260)
        self.setMouseTracking(True)
        self.zoom = 1.0
        self.pan = QPointF()
        self.selected_corner = None
        self._drag = None
        self._preview_uv = None
        self._pan_start = None
        self.show_diffuse_texture = True
        self._texture_cache_key = None
        self._texture_cache_image = QImage()
        self._texture_cache_error = None
        self.tool = "select"
        self.selected_uv_faces: set[int] = set()
        self._selection_context = None
        self._transform_drag = None
        self._borders_known = None
        self._stitch_over = None  # the edge under the mouse, for the Stitch tool

    def _active_uv(self):
        obj = self.window.scene.objects.get(self.window.scene.active_object_id)
        if obj is None or not obj.mesh.active_uv_map:
            return None, None, None
        return obj, obj.mesh.active_uv_map, obj.mesh.uv_maps.get(obj.mesh.active_uv_map)

    def _screen_point(self, uv):
        scale = max(1.0, min(self.width(), self.height()) - 56.0) * self.zoom
        return QPointF(self.width() * .5 + (uv[0] - .5) * scale + self.pan.x(),
                       self.height() * .5 - (uv[1] - .5) * scale + self.pan.y())

    def _uv_point(self, point):
        scale = max(1.0, min(self.width(), self.height()) - 56.0) * self.zoom
        return ((point.x() - self.width() * .5 - self.pan.x()) / scale + .5,
                .5 - (point.y() - self.height() * .5 - self.pan.y()) / scale)

    def reset_view(self):
        self.zoom, self.pan = 1.0, QPointF()
        self.update()

    def set_tool(self, tool: str):
        if tool not in {"select", "move", "rotate", "scale", "stitch"}:
            raise ValueError(f"Unknown UV editor tool: {tool}")
        self.tool = tool
        self._stitch_over = None
        self.update()

    def select_all_uv_faces(self):
        obj, _map_name, uv_faces = self._active_uv()
        if obj is None or uv_faces is None:
            self.window.statusBar().showMessage("Create or select a UV map first", 3500)
            return
        self.selected_uv_faces = set(range(len(uv_faces)))
        self.window.scene.set_component_selection(obj.id, "face", sorted(self.selected_uv_faces))
        self.window.mark_dirty()
        self.window.refresh_scene()
        self.update()

    def clear_uv_selection(self):
        obj, _map_name, _uv_faces = self._active_uv()
        if obj is not None and (self.window.scene.component_object_id == obj.id
                                and self.window.scene.selection_mode == "face"):
            self.window.scene.set_component_selection(obj.id, "face", [])
            self.window.mark_dirty()
            self.window.refresh_scene()
        self.selected_uv_faces.clear()
        self.selected_corner = None
        self.update()

    def _sync_selection_context(self, obj, map_name):
        context = (obj.id if obj else None, map_name)
        scene = self.window.scene
        if context != self._selection_context:
            self._selection_context = context
            self._transform_drag = None
            self._drag = None
            self.selected_corner = None
            self.selected_uv_faces = set()
        desired = set()
        if (obj is not None and scene.selection_mode == "face"
                and scene.component_object_id == obj.id):
            desired = {
                index for index in scene.selected_face_indices
                if 0 <= index < len(obj.mesh.faces)
            }
        if desired != self.selected_uv_faces:
            self.selected_uv_faces = desired
            self.selected_corner = None

    def _uv_selection_center(self, uv_faces, selected_faces):
        coordinates = [uv for index in selected_faces if 0 <= index < len(uv_faces)
                       for uv in uv_faces[index]]
        if not coordinates:
            return None
        return ((min(uv[0] for uv in coordinates) + max(uv[0] for uv in coordinates)) * 0.5,
                (min(uv[1] for uv in coordinates) + max(uv[1] for uv in coordinates)) * 0.5)

    @staticmethod
    def _transformed_uv(uv, center, scale=(1.0, 1.0), rotation_degrees=0.0, offset=(0.0, 0.0)):
        x, y = (uv[0] - center[0]) * scale[0], (uv[1] - center[1]) * scale[1]
        angle = math.radians(rotation_degrees)
        cosine, sine = math.cos(angle), math.sin(angle)
        return (cosine * x - sine * y + center[0] + offset[0],
                sine * x + cosine * y + center[1] + offset[1])

    def _face_at(self, uv_faces, point):
        for face_index in range(len(uv_faces) - 1, -1, -1):
            polygon = QPolygonF([self._screen_point(uv) for uv in uv_faces[face_index]])
            if polygon.containsPoint(point, Qt.FillRule.OddEvenFill):
                return face_index
        return None

    def _start_uv_transform(self, obj, map_name, uv_faces, point):
        selected = sorted(index for index in self.selected_uv_faces if 0 <= index < len(uv_faces))
        center = self._uv_selection_center(uv_faces, selected)
        if center is None:
            return False
        cursor_uv = self._uv_point(point)
        origin = self._screen_point(center)
        move_axis = "free"
        if self.tool == "move":
            if math.dist((point.x(), point.y()), (origin.x() + 42, origin.y())) <= 14:
                move_axis = "u"
            elif math.dist((point.x(), point.y()), (origin.x(), origin.y() - 42)) <= 14:
                move_axis = "v"
        self._transform_drag = {
            "object_id": obj.id, "map_name": map_name, "face_indices": selected,
            "center": center, "start_uv": cursor_uv, "scale": (1.0, 1.0),
            "rotation_degrees": 0.0, "offset": (0.0, 0.0),
            "move_axis": move_axis,
            "start_angle": math.atan2(cursor_uv[1] - center[1], cursor_uv[0] - center[0]),
            "start_radius": max(1e-8, math.dist(cursor_uv, center)),
        }
        return True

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

    def _map_role(self) -> str:
        chosen = self.window.uv_map_role.currentData() if hasattr(self.window, "uv_map_role") else None
        if chosen == "ao":  # belongs to the object, not to its material
            return chosen
        return (self.window.material_map_role.currentData() if hasattr(self.window, "material_map_role") else None) or "diffuse"

    def _material_map_preview(self, obj):
        if not self.show_diffuse_texture:
            return None, None
        role = self._map_role()
        if role == "ao":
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
        payload = self.window._project_assets.get(asset_id)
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

    def paintEvent(self, event):  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), self._color(14, 21, 28))
        low, high = self._screen_point((0, 0)), self._screen_point((1, 1))
        x0, x1 = sorted((low.x(), high.x()))
        y0, y1 = sorted((low.y(), high.y()))
        painter.fillRect(int(x0), int(y0), max(1, int(x1 - x0)), max(1, int(y1 - y0)), self._color(23, 34, 42))
        obj, map_name, uv_faces = self._active_uv()
        self._sync_selection_context(obj, map_name)
        texture_error = None
        if obj is not None:
            image, texture_error = self._diffuse_preview(obj)
            if image is not None:
                painter.save()
                painter.setOpacity(0.88)
                painter.drawImage(QRectF(x0, y0, x1 - x0, y1 - y0), image)
                painter.restore()
                role = self._map_role()
                if role not in ("diffuse", "ao"):
                    painter.setPen(self._color(220, 231, 235))
                    painter.drawText(12, 22, f"Raw {role} map image (inspection only; not material shading)")
        painter.setPen(QPen(self._color(46, 64, 73), 1))
        for step in range(5):
            value = step / 4
            painter.drawLine(self._screen_point((value, 0)), self._screen_point((value, 1)))
            painter.drawLine(self._screen_point((0, value)), self._screen_point((1, value)))
        painter.setPen(QPen(self._color(55, 194, 177), 2))
        painter.drawRect(int(x0), int(y0), int(x1 - x0), int(y1 - y0))
        if obj is None or uv_faces is None:
            painter.setPen(self._color(166, 185, 195))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Select a mesh with an active UV map")
            return
        selected = self.selected_uv_faces
        total_loops = sum(len(face) for face in uv_faces)
        preview_limited = total_loops > 100_000
        face_indices = sorted(selected) if preview_limited else range(len(uv_faces))
        drawn_loops = 0
        if texture_error:
            painter.setPen(self._color(255, 190, 86))
            painter.drawText(12, 22, texture_error)
        for face_index in face_indices:
            uv_face = uv_faces[face_index]
            if preview_limited and drawn_loops + len(uv_face) > 100_000:
                break
            drawn_loops += len(uv_face)
            points = [self._screen_point(
                self._transformed_uv(uv, self._transform_drag["center"],
                                    self._transform_drag["scale"],
                                    self._transform_drag["rotation_degrees"],
                                    self._transform_drag["offset"])
                if self._transform_drag and face_index in selected else uv
            ) for uv in uv_face]
            active = face_index in selected
            painter.setPen(QPen(self._color(52, 195, 177) if active else self._color(103, 122, 132), 2 if active else 1))
            painter.drawPolygon(QPolygonF(points))
            for corner_index, uv in enumerate(uv_face):
                key = (obj.id, map_name, face_index, corner_index)
                display_uv = self._preview_uv if self._drag == key and self._preview_uv else uv
                if self._transform_drag and face_index in selected:
                    display_uv = self._transformed_uv(
                        uv, self._transform_drag["center"], self._transform_drag["scale"],
                        self._transform_drag["rotation_degrees"], self._transform_drag["offset"],
                    )
                point = self._screen_point(display_uv)
                chosen = key == self.selected_corner
                painter.setBrush(self._color(255, 190, 86) if chosen else
                                 self._color(82, 220, 200) if active else self._color(163, 181, 189))
                painter.setPen(QPen(self._color(14, 21, 28), 1))
                radius = 4.5 if chosen else 3.0
                painter.drawEllipse(point, radius, radius)
        if self.tool == "stitch":
            painter.setPen(QPen(QColor("#ffb347"), 2))
            borders = self._borders(obj, uv_faces)
            for _edge, sides in borders:
                for side in sides:
                    painter.drawLine(*map(self._screen_point, side))
            over = self._stitch_over
            if over is not None and any(over is border for border in borders):
                painter.setPen(QPen(QColor("#ffe14d"), 5))
                for side in over[1]:
                    painter.drawLine(*map(self._screen_point, side))
            painter.setPen(self._color(188, 198, 205))
            painter.drawText(12, 42 if texture_error else 22,
                             "Click an orange edge to join the two pieces that share it" if borders
                             else "Nothing to join: everything is one piece")
        elif selected:
            center = self._uv_selection_center(uv_faces, selected)
            if center is not None:
                origin = self._screen_point(center)
                painter.setPen(QPen(self._color(64, 216, 196), 2))
                painter.setBrush(self._color(64, 216, 196))
                if self.tool == "move":
                    painter.drawLine(origin, QPointF(origin.x() + 42, origin.y()))
                    painter.drawLine(origin, QPointF(origin.x(), origin.y() - 42))
                    painter.drawEllipse(QPointF(origin.x() + 42, origin.y()), 4, 4)
                    painter.drawEllipse(QPointF(origin.x(), origin.y() - 42), 4, 4)
                elif self.tool == "rotate":
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawEllipse(origin, 34, 34)
                elif self.tool == "scale":
                    painter.drawRect(QRectF(origin.x() + 30, origin.y() - 5, 10, 10))
                    painter.drawRect(QRectF(origin.x() - 5, origin.y() - 40, 10, 10))
                painter.setPen(self._color(188, 198, 205))
                painter.drawText(12, 42 if texture_error else 22,
                                 f"{len(selected)} UV polygon(s) selected · {self.tool.title()} tool")
        else:
            painter.setPen(self._color(188, 198, 205))
            painter.drawText(12, 42 if texture_error else 22,
                             "Select UV polygons here; use the toolbar to move, rotate, or scale them")
        if selected and preview_limited:
            painter.setPen(self._color(255, 190, 86))
            painter.drawText(12, 42 if texture_error else 22,
                             "Large map: showing selected UVs up to 100,000 corners; edits still affect the full selection")

    def mousePressEvent(self, event):  # noqa: N802
        if event.button() == Qt.MouseButton.MiddleButton:
            self._pan_start = (event.position(), QPointF(self.pan))
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        obj, map_name, uv_faces = self._active_uv()
        self._sync_selection_context(obj, map_name)
        if obj is None or uv_faces is None:
            self.window.statusBar().showMessage("Select a mesh with a UV map first", 4000)
            return
        cursor = event.position()
        if self.tool == "stitch":
            border = self._border_at(obj, uv_faces, cursor)
            self._stitch_over = None
            if border is not None and self.window._run("stitch_uv_edge", {
                    "object_id": obj.id, "map_name": map_name, "edge": list(border[0])}) is not None:
                self.window.statusBar().showMessage(
                    "Joined. If pieces overlap now, click Select All and then Pack Selected Islands.", 8000)
            self.update()
            return
        if self.tool != "select":
            hit = self._face_at(uv_faces, cursor)
            if not self.selected_uv_faces or (hit is not None and hit not in self.selected_uv_faces):
                self.window.statusBar().showMessage("Select UV polygons before using the transform gizmo", 4000)
                return
            if self._start_uv_transform(obj, map_name, uv_faces, cursor):
                self.update()
            return
        additive = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        hit_face = self._face_at(uv_faces, cursor)
        previous_selection = set(self.selected_uv_faces)
        if additive:
            if hit_face is not None:
                if hit_face in self.selected_uv_faces:
                    self.selected_uv_faces.remove(hit_face)
                else:
                    self.selected_uv_faces.add(hit_face)
        elif hit_face is None:
            self.selected_uv_faces.clear()
        elif hit_face not in self.selected_uv_faces:
            self.selected_uv_faces = {hit_face}
        if self.selected_uv_faces != previous_selection or hit_face is not None:
            self.window.scene.set_component_selection(
                obj.id, "face", sorted(self.selected_uv_faces),
            )
            self.window.mark_dirty()
            self.window.refresh_scene()
        selected_faces = self.selected_uv_faces
        self.selected_corner = None
        nearest, nearest_distance = None, 15.0
        for face_index in selected_faces:
            if not 0 <= face_index < len(uv_faces):
                continue
            for corner_index, uv in enumerate(uv_faces[face_index]):
                point = self._screen_point(uv)
                distance = math.hypot(point.x() - cursor.x(), point.y() - cursor.y())
                if distance < nearest_distance:
                    nearest_distance = distance
                    nearest = (obj.id, map_name, face_index, corner_index, uv)
        if nearest is None:
            self.update()
            return
        object_id, map_name, face_index, corner_index, uv = nearest
        self.selected_corner = self._drag = (object_id, map_name, face_index, corner_index)
        self._preview_uv = uv
        self.update()

    def mouseMoveEvent(self, event):  # noqa: N802
        if self._pan_start is not None:
            start, initial = self._pan_start
            point = event.position()
            self.pan = QPointF(initial.x() + point.x() - start.x(), initial.y() + point.y() - start.y())
            self.update()
        elif self._transform_drag is not None:
            point_uv = self._uv_point(event.position())
            drag = self._transform_drag
            if self.tool == "move":
                start = drag["start_uv"]
                offset = (point_uv[0] - start[0], point_uv[1] - start[1])
                drag["offset"] = (
                    0.0 if drag["move_axis"] == "v" else offset[0],
                    0.0 if drag["move_axis"] == "u" else offset[1],
                )
            elif self.tool == "rotate":
                angle = math.atan2(point_uv[1] - drag["center"][1], point_uv[0] - drag["center"][0])
                drag["rotation_degrees"] = math.degrees(angle - drag["start_angle"])
            elif self.tool == "scale":
                radius = math.dist(point_uv, drag["center"])
                factor = min(100.0, max(0.001, radius / drag["start_radius"]))
                drag["scale"] = (factor, factor)
            self.update()
        elif self._drag is not None:
            self._preview_uv = self._uv_point(event.position())
            self.update()
        elif self.tool == "stitch":
            obj, _map_name, uv_faces = self._active_uv()
            over = self._border_at(obj, uv_faces, event.position()) if obj is not None and uv_faces is not None else None
            if over is not self._stitch_over:
                self._stitch_over = over
                self.update()

    def mouseReleaseEvent(self, event):  # noqa: N802
        if event.button() == Qt.MouseButton.MiddleButton:
            self._pan_start = None
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self._transform_drag is not None:
            drag = self._transform_drag
            self._transform_drag = None
            changed = (drag["scale"] != (1.0, 1.0) or abs(drag["rotation_degrees"]) > 1e-8
                       or any(abs(value) > 1e-10 for value in drag["offset"]))
            if changed:
                self.window._run("transform_uv_faces", {
                    "object_id": drag["object_id"], "map_name": drag["map_name"],
                    "face_indices": drag["face_indices"], "scale": drag["scale"],
                    "rotation_degrees": drag["rotation_degrees"], "offset": drag["offset"],
                    "center": drag["center"],
                })
            self.update()
            return
        if self._drag is None:
            self.update()
            return
        object_id, map_name, face_index, corner_index = self._drag
        uv = self._preview_uv
        self._drag = self._preview_uv = None
        obj = self.window.scene.objects.get(object_id)
        if uv is not None and obj is not None and map_name in obj.mesh.uv_maps:
            old = obj.mesh.uv_maps[map_name][face_index][corner_index]
            if any(abs(old[axis] - uv[axis]) > 1e-10 for axis in range(2)):
                self.window._run("set_uv_corner", {
                    "object_id": object_id, "map_name": map_name,
                    "face_index": face_index, "corner_index": corner_index,
                    "coordinate": uv,
                })
        self.update()

    def keyPressEvent(self, event):  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self._drag = self._transform_drag = None
            self._preview_uv = None
            self.update()
            event.accept()
            return
        super().keyPressEvent(event)

    def wheelEvent(self, event):  # noqa: N802
        factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        self.zoom = min(8.0, max(.2, self.zoom * factor))
        self.update()
