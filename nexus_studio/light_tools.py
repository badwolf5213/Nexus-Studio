# SPDX-License-Identifier: GPL-2.0-or-later
"""Lights on screen: placing them, their handles in the views, their settings, and Paint Light.

A drag only shows a preview. The scene changes once, as one undo step, when the mouse is let go.
"""

from __future__ import annotations

from dataclasses import replace
import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSignalBlocker, Qt
from PySide6.QtGui import QColor, QImage, QPen
from PySide6.QtWidgets import (
    QCheckBox, QColorDialog, QComboBox, QDoubleSpinBox, QFormLayout, QGridLayout, QLabel, QPushButton, QVBoxLayout, QWidget,
)

from .ao_bake import BakeError
from .light_bake import SIZES, Look, flat_uvs, has_room, paint, surface
from .lights import KINDS, LIGHT_MAP, direction, is_painted, shining, without_paint
from .line_models import is_flat
from .operations import OperationRequest
from .uv_layouts import refusal
from .uv_methods import lay_out
from .uv_tools import _button, _png, asset_name
from .uv_unwrap import real_seams
from .viewport_render import (
    drawing_point, hidden_object_ids, object_world_matrix, project_world_point, view_axes, view_ray,
)
from .walls import shown_scene

_SQUARE, _LIT, _EDGE = QColor("#ffb347"), QColor("#ffe14d"), QColor("#101820")
_GRAB = 11.0
_PLAIN = (0.58, 0.64, 0.72, 1.0)  # a model without a material
_TIPS = {"aim": "Drag onto what the light should shine at", "cone": "Drag to make the light wider or narrower",
         "end": "Drag to set how far the light reaches"}
BUTTONS = (("Omni", "omni", "Shines to all sides, like a bulb, a candle or a lantern"),
           ("Spot", "spot", "Shines in a cone, like a flashlight or a ceiling spot"),
           ("Direct", "direct", "Shines in a straight beam, like sunlight through a window"))


def _size(canvas):
    return max(1, canvas.width()), max(1, canvas.height())


def _tidy(value: float) -> float:
    """Two digits are enough for a size somebody has to read."""
    return float(f"{value:.2g}")


class LightTools:
    """One per window."""

    def __init__(self, window):
        self.window = window
        self.shown = True  # whether the views use the lights of the scene
        self.size = 1024
        self.drag = None
        self.panels = []

    # -- what the views show ---------------------------------------------------

    def lamps(self):
        return shining(self.window.scene) if self.shown else []

    def set_shown(self, on: bool):
        self.shown = bool(on)
        self._show()

    def _show(self):
        for canvas in self.window._canvases.values():
            canvas.update()

    def chosen(self):
        """The selected light, or ``None``."""
        scene = self.window.scene
        obj = scene.objects.get(scene.active_object_id)
        if obj is None or obj.light is None or scene.selection_mode != "object" or obj.id not in scene.selected_object_ids:
            return None
        return obj

    def surface_at(self, canvas, point: QPointF):
        """The spot on a model under the mouse, or ``None``."""
        found = self.window.snapping.everything().find(canvas.state, *_size(canvas), point.x(), point.y(), ("face",), see_through=False)
        return found.point if found is not None else None

    # -- handles ---------------------------------------------------------------

    def _frame(self, canvas, obj):
        """(place, way, side): ``side`` is across the beam and lies flat on the screen."""
        matrix = np.array(object_world_matrix(self.window.scene, obj.id))
        place, way = matrix[:3, 3], direction(matrix)
        side = np.cross(way, view_axes(canvas.state)[2])
        length = float(np.linalg.norm(side))
        if length < 1e-3:  # looking along the beam
            side = np.array(view_axes(canvas.state)[0], dtype=float)
            side -= way * float(side @ way)
            length = float(np.linalg.norm(side))
        return place, way, side / length

    @staticmethod
    def _wide(light, far: float) -> float:
        """Half the width of the beam at a distance."""
        if light["kind"] == "direct":
            return light["outer"]
        return far * math.tan(math.radians(min(light["falloff"], 160.0)) / 2.0)

    def handles(self, canvas):
        """[(name, spot on screen, label)] of the selected light."""
        obj = self.chosen()
        if obj is None or self.window.pivot_tools.on:
            return []
        light, (place, way, side) = obj.light, self._frame(canvas, obj)
        window = self.window
        meters = lambda value: f"{value / window._unit_to_meters(window.display_unit):.2f} {window.display_unit}"
        found = []
        if light["kind"] == "omni":
            if light["limited"]:
                right, up, _forward = (np.array(axis) for axis in view_axes(canvas.state))
                found.append(("end", self._free_spot(canvas, place, right, up, light["end"]), f"Reach {meters(light['end'])}"))
        else:
            reach = light["reach"]
            wide = (f"Cone {light['falloff']:.0f}\u00b0" if light["kind"] == "spot" else f"Beam {meters(2.0 * light['outer'])}")
            found = [("aim", place + way * reach, "Aim"), ("cone", place + way * reach + side * self._wide(light, reach), wide)]
            if light["limited"]:
                end = light["end"]
                found.append(("end", place + way * end - side * self._wide(light, end), f"Reach {meters(end)}"))
        made = []
        for name, world, label in found:
            spot = project_world_point(canvas.state, *_size(canvas), tuple(world.tolist()))
            if spot is not None:
                made.append((name, spot[0], label))
        return made

    @staticmethod
    def _free_spot(canvas, place, right, up, radius: float):
        """A place on the ring of an Omni that is in sight and not behind the view cube."""
        spots = [place + radius * (math.cos(math.radians(turn)) * right + math.sin(math.radians(turn)) * up)
                 for turn in (315, 225, 135, 45, 0, 180, 270, 90)]
        for spot in spots:
            seen = project_world_point(canvas.state, *_size(canvas), tuple(spot.tolist()))
            if seen is not None:
                x, y = seen[0]
                if 14 <= x <= canvas.width() - 110 and 30 <= y <= canvas.height() - 14 and not (x > canvas.width() - 260 and y < 160):
                    return spot
        return spots[0]

    def handle_at(self, canvas, point: QPointF):
        near = [(math.hypot(point.x() - spot[0], point.y() - spot[1]), name) for name, spot, _label in self.handles(canvas)]
        return min(near)[1] if near and min(near)[0] <= _GRAB else None

    @staticmethod
    def tip(name: str) -> str:
        return _TIPS.get(name, "")

    def press(self, canvas, name: str, _point: QPointF) -> bool:
        window, obj = self.window, self.chosen()
        if obj is None or not window._ensure_editable():
            return False
        if obj.id in window.scene.protected_components:
            window.statusBar().showMessage("This object is protected.", 3500)
            return False
        self.drag = {"canvas": canvas, "name": name, "object": obj, "light": obj.light, "turn": obj.rotation_degrees,
                     "frame": self._frame(canvas, obj), "do": None}
        return True

    def move(self, point: QPointF):
        drag = self.drag
        if drag is None:
            return
        canvas, obj, scene = drag["canvas"], drag["object"], self.window.scene
        if drag["name"] == "aim":
            target = self._target(canvas, point)
            change = ("aim_light", {"object_id": obj.id, "target": target}) if target is not None else None
        else:
            settings = self._measured(canvas, point)
            change = ("set_light", {"object_id": obj.id, "settings": settings}) if settings else None
        if change is None:
            return
        from .lights import aim, set_light
        self._restore()
        try:
            if change[0] == "aim_light":
                aim(scene, obj.id, change[1]["target"])
            else:
                set_light(scene, obj.id, change[1]["settings"])
        except ValueError:
            self._restore()
            return
        drag["do"] = change
        self._show()  # the models stay as they are, only the light on them changes

    def _target(self, canvas, point):
        """What the light should shine at: a model under the mouse, the floor, or a spot in front of the light."""
        place, way, _side = self.drag["frame"]
        found = self.surface_at(canvas, point)
        if found is None and canvas.state.view_type in ("perspective", "top") and place[2] > 1e-3:
            found = drawing_point(canvas.state, *_size(canvas), point.x(), point.y(), (0.0, 0.0, 1.0))
        if found is None:
            middle = place + way * self.drag["light"]["reach"]
            found = drawing_point(canvas.state, *_size(canvas), point.x(), point.y(), view_axes(canvas.state)[2],
                                  tuple(middle.tolist()))
        if found is None or float(np.linalg.norm(np.array(found) - place)) < 1e-4:
            return None
        return tuple(float(value) for value in found)

    def _measured(self, canvas, point) -> dict | None:
        """The setting that puts the dragged square under the mouse."""
        place, way, side = self.drag["frame"]
        light, name = self.drag["light"], self.drag["name"]
        forward = np.array(view_axes(canvas.state)[2], dtype=float)
        normal = forward if light["kind"] == "omni" else np.cross(way, side)
        if light["kind"] != "omni" and abs(float(normal @ forward)) < 0.05:  # the beam points at the viewer
            normal = forward
        start, ray = (np.array(part, dtype=float) for part in view_ray(canvas.state, *_size(canvas), point.x(), point.y()))
        toward = float(ray @ normal)
        if abs(toward) < 1e-9:
            return None
        away = start + ray * (float((place - start) @ normal) / toward) - place
        along, across = float(away @ way), abs(float(away @ side))
        if name == "cone":
            if light["kind"] == "direct":
                outer = max(0.001, across)
                return {"outer": outer, "inner": outer * light["inner"] / light["outer"]}
            wide = min(max(2.0 * math.degrees(math.atan2(across, max(along, 1e-6))), 1.0), 179.0)
            return {"falloff": wide, "hotspot": max(0.5, wide * light["hotspot"] / light["falloff"])}
        end = max(0.001, float(np.linalg.norm(away)) if light["kind"] == "omni" else along)
        return {"end": end, "start": end * light["start"] / light["end"]}

    def _restore(self):
        self.drag["object"].light, self.drag["object"].rotation_degrees = self.drag["light"], self.drag["turn"]

    def finish(self):
        if self.drag is None:
            return
        self._restore()
        change, self.drag = self.drag["do"], None
        if change is not None:
            self.window._run(*change)
        self._show()

    def cancel(self):
        if self.drag is not None:
            self._restore()
            self.drag = None
            self._show()

    # -- drawing ---------------------------------------------------------------

    @staticmethod
    def symbol(painter, spot, light, *, selected: bool = False, beam=None):
        """A small sun. A spot and a direct light also show where they shine to."""
        middle, color = QPointF(*spot), QColor.fromRgbF(*light["color"])
        for pen, wide in ((_EDGE, 4.0), (_LIT if selected else QColor("#ffffff"), 1.8)):
            painter.setPen(QPen(pen, wide, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            if light["kind"] == "omni" or beam is None:
                for turn in range(8):
                    way = QPointF(math.cos(turn * math.pi / 4.0), math.sin(turn * math.pi / 4.0))
                    painter.drawLine(middle + way * 9.0, middle + way * 12.5)
            else:
                across = QPointF(-beam[1], beam[0])
                along = QPointF(*beam)
                for side in (-1.0, 0.0, 1.0):
                    lean = 0.45 if light["kind"] == "spot" else 0.0
                    painter.drawLine(middle + along * 9.0 + across * side * 4.5,
                                     middle + along * 17.0 + across * side * (4.5 + 8.0 * lean))
        painter.setPen(QPen(_EDGE, 1.4))
        painter.setBrush(color if light["on"] else Qt.BrushStyle.NoBrush)
        painter.drawEllipse(middle, 6.5, 6.5)
        if not light["on"]:
            painter.setPen(QPen(color, 1.8))
            painter.drawEllipse(middle, 5.0, 5.0)

    def draw(self, painter, canvas, lit, pill):
        """The symbols of all lights, and the beam and squares of the selected one."""
        scene = self.window.scene
        lights = [obj for obj in scene.objects.values() if obj.light is not None]
        if not lights:
            return
        hidden, size = hidden_object_ids(scene), _size(canvas)
        for obj in lights:
            if obj.id in hidden:
                continue
            place, way, _side = self._frame(canvas, obj)
            spot = project_world_point(canvas.state, *size, tuple(place.tolist()))
            if spot is None:
                continue
            step = canvas.state.distance / 100.0
            ahead = project_world_point(canvas.state, *size, tuple((place + way * step).tolist()))
            beam = None
            if ahead is not None:
                x, y = ahead[0][0] - spot[0][0], ahead[0][1] - spot[0][1]
                length = math.hypot(x, y)
                beam = (x / length, y / length) if length > 1.0 else None
            self.symbol(painter, spot[0], obj.light, selected=obj.id in scene.selected_object_ids, beam=beam)
        obj = self.chosen()
        if obj is None or obj.id in hidden or self.window.shape_drawing.active:
            return
        self._draw_beam(painter, canvas, obj)
        handles = self.handles(canvas)
        for name, spot, label in handles:
            pill(painter, QPointF(spot[0] + 12, spot[1] - 10), label)
        held = self.drag["name"] if self.drag is not None and self.drag["canvas"] is canvas else lit
        for name, spot, _label in handles:
            painter.setPen(QPen(_EDGE, 1.6))
            painter.setBrush(_LIT if name == held or name == "aim" else _SQUARE)
            painter.drawRect(QRectF(spot[0] - 6, spot[1] - 6, 12, 12))

    def _draw_beam(self, painter, canvas, obj):
        light, (place, way, side) = obj.light, self._frame(canvas, obj)
        third = np.cross(way, side)
        circle = np.linspace(0.0, 2.0 * math.pi, 49)

        def line(points, pen):
            spots = [project_world_point(canvas.state, *_size(canvas), tuple(point)) for point in np.asarray(points).tolist()]
            painter.setPen(pen)
            for one, two in zip(spots, spots[1:]):
                if one is not None and two is not None:
                    painter.drawLine(QPointF(*one[0]), QPointF(*two[0]))

        def ring(middle, radius, one, two, pen):
            line(middle + radius * (np.cos(circle)[:, None] * one + np.sin(circle)[:, None] * two), pen)

        strong, faint = QPen(_LIT, 1.4), QPen(QColor(255, 225, 77, 120), 1.2, Qt.PenStyle.DashLine)
        if light["kind"] == "omni":
            if light["limited"]:
                right, up, _forward = (np.array(axis) for axis in view_axes(canvas.state))
                ring(place, light["end"], right, up, strong)
                ring(place, light["start"], right, up, faint)
            return
        reach = light["reach"]
        far = max(reach, light["end"]) if light["limited"] else reach
        share = light["inner"] / light["outer"] if light["kind"] == "direct" else (
            math.tan(math.radians(min(light["hotspot"], 159.0)) / 2.0) / math.tan(math.radians(min(light["falloff"], 160.0)) / 2.0))
        ring(place + way * reach, self._wide(light, reach), side, third, strong)
        ring(place + way * reach, self._wide(light, reach) * min(share, 1.0), side, third, faint)
        if light["limited"]:
            ring(place + way * light["end"], self._wide(light, light["end"]), side, third, faint)
        for edge in (side, -side):
            start = place + edge * (light["outer"] if light["kind"] == "direct" else 0.0)
            line([start, place + way * far + edge * self._wide(light, far)], strong)
        line([place, place + way * reach], faint)

    # -- painting the light onto a model -----------------------------------------

    def paint_light(self):
        """One click: the light on the selected model becomes part of its picture."""
        window, obj = self.window, self.window.active_object()
        if obj is None or obj.group is not None or obj.light is not None:
            window.report_error("Select the model that the light falls on first." if obj is None or obj.group is None else
                                "Open the group and select one model in it first.")
            return
        lamps = shining(window.scene)
        if not lamps:
            window.report_error("There is no light that is on. Click Lights in the Create page first, and place one.")
            return
        scene = shown_scene(window.scene)  # walls with the holes of their doors
        try:
            before = without_paint(scene.objects[obj.id])
            shown, matrix = before.shown_mesh(), object_world_matrix(scene, obj.id)
            covers = self._covers(scene)
        except ValueError as exc:
            window.report_error(str(exc))
            return
        if not shown.faces:
            window.report_error(f"{obj.name} has no polygons.")
            return
        ids = [item or before.material_id for item in shown.face_material_ids] or [before.material_id] * len(shown.faces)
        slots = {item: number for number, item in enumerate(dict.fromkeys(ids))}
        looks = []
        for item in slots:
            material = window.scene.materials.get(item)
            picture = window._project_assets.get(material.texture_maps.get("diffuse")) if material is not None else None
            looks.append((material.diffuse_color if material is not None else _PLAIN, picture))
        look_of_face = [slots[item] for item in ids]
        reason, seams = refusal(before), real_seams(before.mesh)
        still = replace(before.mesh, vertices=list(before.mesh.vertices), faces=list(before.mesh.faces))
        shown = replace(shown, vertices=list(shown.vertices), faces=list(shown.faces))
        known = obj.mesh.uv_maps.get(LIGHT_MAP) if is_painted(obj) else None
        size, angle, object_id, name = self.size, window.uv_tools.angle, obj.id, obj.name
        background = window.scene.background_light

        def task(progress, cancelled):
            made, mesh, begin, old = None, shown, 0.0, flat_uvs(shown)
            if not has_room(shown, matrix):
                if reason:
                    raise BakeError(f"The pictures on this model repeat, so it needs a new UV map for the light. {reason}.")
                made, begin = known, 0.25
                if made is None or list(map(len, made)) != list(map(len, still.faces)):
                    made, _facts = lay_out(still, "auto", seams, angle=angle, cancelled=cancelled,
                                           progress=lambda share, text: progress(0.25 * share, text))
                mesh = replace(before, mesh=replace(still, uv_maps={LIGHT_MAP: made}, active_uv_map=LIGHT_MAP)).shown_mesh()
            triangles = [surface(item, place).corners[keep] for item, place, keep in self._opaque(covers)]
            result = paint(mesh, matrix, flat_uvs(mesh), old, [Look(color, _pixels(payload)) for color, payload in looks],
                           look_of_face, lamps, np.concatenate(triangles) if triangles else np.zeros((0, 3, 3)),
                           background=background, size=size, cancelled=cancelled,
                           progress=lambda share, text: progress(begin + (1.0 - begin) * share, text))
            return made, result.shared, result.lit, _picture(result.pixels)

        window.uv_tools._start("Paint Light", task, lambda result: self._keep(object_id, name, *result))

    def _covers(self, scene):
        """What can throw a shadow: (mesh, matrix, the polygons one can see through)."""
        hidden, found = hidden_object_ids(scene), []
        clear = {item.id for item in scene.materials.values() if item.diffuse_color[3] < 0.95}
        for obj in scene.objects.values():
            if obj.id in hidden or obj.group or obj.light is not None or is_flat(obj):
                continue
            mesh = obj.shown_mesh()
            if mesh.faces:
                ids = [item or obj.material_id for item in mesh.face_material_ids] or [obj.material_id] * len(mesh.faces)
                found.append((replace(mesh, vertices=list(mesh.vertices), faces=list(mesh.faces)),
                              object_world_matrix(scene, obj.id), np.array([item in clear for item in ids])))
        return found

    @staticmethod
    def _opaque(covers):
        for mesh, matrix, clear in covers:
            yield mesh, matrix, ~clear[surface(mesh, matrix).faces]

    def _keep(self, object_id, name, made, shared, lit, payload):
        window = self.window
        if not lit:
            window.report_error(f"No light reaches {name}. Move the light closer, or drag its Reach square further out.")
            return
        asset_id = asset_name(payload)
        request = {"object_id": object_id, "asset_id": asset_id, **({"uv_faces": made} if made is not None else {})}
        if window.uv_tools._apply([OperationRequest("paint_light", request)], asset_id, payload):
            window.statusBar().showMessage(
                f"The light is part of the picture on {name} now. " + (
                    "Some parts lie on top of each other in the UV map, so they share their light." if shared > 0.02 else
                    "Moved a light? Click Paint Light again."), 15000)

    def take_off(self):
        obj = self.window.active_object()
        if obj is not None and self.window._run("remove_painted_light", {"object_id": obj.id}) is not None:
            self.window.statusBar().showMessage(f"{obj.name} looks the way it did before Paint Light.", 6000)

    def save_picture(self):
        window, obj = self.window, self.window.active_object()
        material = window.scene.materials.get(obj.material_id) if obj is not None and is_painted(obj) else None
        payload = window._project_assets.get(material.texture_maps.get("diffuse")) if material is not None else None
        if payload is None:
            window.report_error("This model has no painted light yet. Click Paint Light first.")
            return
        window.uv_tools.write_picture(obj, payload, "Save Picture with Light", "Light")

    # -- the boxes on the right ----------------------------------------------------

    def refresh(self):
        for panel in self.panels:
            panel.refresh()


def _pixels(payload):
    """A picture as rows of red, green, blue and alpha, or ``None`` when it cannot be read."""
    image = QImage.fromData(payload) if payload else QImage()
    if image.isNull():
        return None
    image = image.convertToFormat(QImage.Format.Format_RGBA8888)
    return np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine() // 4, 4)[:, :image.width()].copy()


def _picture(pixels) -> bytes:
    height, width = pixels.shape[:2]
    if int(pixels[:, :, 3].min()) >= 254:
        data = pixels[:, :, :3].tobytes()
        return _png(QImage(data, width, height, 3 * width, QImage.Format.Format_RGB888))
    data = pixels.tobytes()
    return _png(QImage(data, width, height, 4 * width, QImage.Format.Format_RGBA8888))


class LightPen:
    """Shows a light above the spot under the mouse. A click puts it there."""

    def __init__(self, drawing):
        self.drawing, self.window = drawing, drawing.window
        self.reset()

    def reset(self):
        self.canvas = self.spot = self.place = None

    def _find(self, canvas, point):
        """(the spot to shine at, where the light goes), or ``None`` above the horizon."""
        state = canvas.state
        high = min(max(_tidy(0.25 * state.distance), 0.1), 50.0)
        if state.view_type in ("perspective", "top"):
            spot = self.window.light_tools.surface_at(canvas, point) or drawing_point(
                state, *_size(canvas), point.x(), point.y(), (0.0, 0.0, 1.0))
            return (spot, (spot[0], spot[1], spot[2] + high)) if spot is not None else None
        # From the side the click itself is the place, as deep as the middle of the view.
        spot = drawing_point(state, *_size(canvas), point.x(), point.y(), view_axes(state)[2], state.target)
        return ((spot[0], spot[1], spot[2] - high), spot) if spot is not None else None

    def move(self, canvas, point):
        found = self._find(canvas, point)
        self.canvas = canvas
        self.spot, self.place = found if found is not None else (None, None)
        self.drawing._show()

    def press(self, canvas, point):
        self.move(canvas, point)
        window, kind = self.window, self.drawing.kind
        if self.place is None:
            window.statusBar().showMessage("Click on a model or on the floor grid, below the horizon.", 5000)
            return
        high = self.place[2] - self.spot[2]
        names, number = {obj.name for obj in window.scene.objects.values()}, 1
        while f"{KINDS[kind]}_{number:03}" in names:
            number += 1
        place = tuple(float(value) for value in self.place)
        self.drawing.stop()  # its handles are there right away
        if window._run("create_light", {
                "kind": kind, "name": f"{KINDS[kind]}_{number:03}", "position": place,
                "settings": {"reach": high, "end": _tidy(2.5 * high), "start": _tidy(0.25 * high),
                             "outer": _tidy(0.4 * high), "inner": _tidy(0.3 * high)}}) is not None:
            window.statusBar().showMessage("The light is on. Drag its squares in the view. "
                                           "Its color and strength are in the Modify page.", 12000)

    def hint(self) -> str:
        return f"{KINDS[self.drawing.kind]} light: click where it should shine. It hangs above that spot"

    def draw(self, painter, canvas):
        if self.place is None:
            return
        ends = [project_world_point(canvas.state, *_size(canvas), tuple(spot)) for spot in (self.place, self.spot)]
        if ends[0] is None:
            return
        if ends[1] is not None:
            painter.setPen(QPen(_LIT, 1.4, Qt.PenStyle.DashLine))
            painter.drawLine(QPointF(*ends[0][0]), QPointF(*ends[1][0]))
        from .lights import DEFAULTS
        LightTools.symbol(painter, ends[0][0], DEFAULTS, selected=True)


class BackgroundField(QDoubleSpinBox):
    """How bright it is where no light reaches. It is saved with the project."""

    def __init__(self, window):
        super().__init__()
        self.window = window
        self.setRange(0.0, 100.0)
        self.setDecimals(0)
        self.setSingleStep(5.0)
        self.setSuffix(" %")
        self.setKeyboardTracking(False)
        self.setToolTip("How bright everything is where no light reaches.\n0 % is black, 100 % shows the plain colors. "
                        "Paint Light uses it too")
        self.valueChanged.connect(lambda value: window._run("set_background_light", {"value": value / 100.0}))
        window.light_tools.panels.append(self)
        self.refresh()

    def refresh(self):
        blocker = QSignalBlocker(self)
        self.setValue(self.window.scene.background_light * 100.0)
        del blocker


class LightBox(QWidget):
    """Create, Lights: the three buttons."""

    def __init__(self, window):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        grid = QGridLayout()
        for index, (label, kind, tip) in enumerate(BUTTONS):
            grid.addWidget(_button(label, tip, lambda chosen=kind: window.shape_drawing.start(chosen)), index // 2, index % 2)
        layout.addLayout(grid)
        form = QFormLayout()
        form.addRow("Background light", BackgroundField(window))
        layout.addLayout(form)
        note = QLabel("Click a light, then click where it should shine. Grids do not take lights along with a model. "
                      "Paint Light in the UV / Materials page puts their glow into its picture.")
        note.setWordWrap(True)
        layout.addWidget(note)


class LightPanel(QWidget):
    """Modify: the settings of the selected light, in the words of 3ds Max."""

    def __init__(self, window):
        super().__init__()
        self.window = window
        window.light_tools.panels.append(self)
        form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        self.on = QCheckBox("On")
        self.on.setToolTip("Hiding a light only hides its symbol. This switches it off")
        self.kind = QComboBox()
        for name, label in KINDS.items():
            self.kind.addItem(label, name)
        self.color = QPushButton("Color…")
        self.color.setToolTip("The color of the light")
        self.color.clicked.connect(lambda _checked=False: self._pick_color())
        self.shadows = QCheckBox("Shadows")
        self.shadows.setToolTip("Models throw shadows when you use Paint Light. The views do not show them.\n"
                                "See-through materials let the light pass")
        self.limited = QCheckBox("Limit Distance")
        self.limited.setToolTip("The light fades out, like a real lamp. 3ds Max calls this Far Attenuation")
        self.fields, self.lengths = {}, ("start", "end", "inner", "outer")
        for key, tip in (("multiplier", "How strong the light is. 3ds Max calls this Multiplier"),
                         ("start", "Up to here the light keeps its full strength"), ("end", "Here the light has faded out"),
                         ("hotspot", "The bright middle of the cone"), ("falloff", "The whole cone. At its edge the light is gone"),
                         ("inner", "Half the width of the bright middle of the beam"), ("outer", "Half the width of the whole beam")):
            field = QDoubleSpinBox()
            field.setKeyboardTracking(False)
            field.setDecimals(1 if key in ("hotspot", "falloff") else 2 if key == "multiplier" else 3)
            field.setSingleStep(5.0 if key in ("hotspot", "falloff") else 0.1)
            if key in ("hotspot", "falloff"):
                field.setRange(0.5, 179.0)
                field.setSuffix("\u00b0")
            else:
                field.setRange(0.0, 100.0 if key == "multiplier" else 1e9)
            field.setToolTip(tip)
            field.valueChanged.connect(lambda value, name=key: self._set({name: value * (self._factor() if name in self.lengths else 1.0)}))
            self.fields[key] = field
        self.form = form
        self.labels = {key: QLabel() for key in self.fields}
        form.addRow(self.on, self.kind)
        form.addRow("Color", self.color)
        self.labels["multiplier"].setText("Strength")
        form.addRow(self.labels["multiplier"], self.fields["multiplier"])
        form.addRow(self.shadows)
        for key in ("hotspot", "falloff", "inner", "outer"):
            form.addRow(self.labels[key], self.fields[key])
        form.addRow(self.limited)
        for key in ("start", "end"):
            form.addRow(self.labels[key], self.fields[key])
        for key, box in (("on", self.on), ("shadows", self.shadows), ("limited", self.limited)):
            box.toggled.connect(lambda value, name=key: self._set({name: value}))
        self.kind.activated.connect(lambda _index: self._set({"kind": self.kind.currentData()}))

    def _factor(self) -> float:
        return self.window._unit_to_meters(self.window.display_unit)

    def _set(self, settings: dict):
        obj = self.window.light_tools.chosen()
        if obj is not None and any(obj.light[key] != value for key, value in settings.items()):
            self.window._run("set_light", {"object_id": obj.id, "settings": settings})

    def _pick_color(self):
        obj = self.window.light_tools.chosen()
        if obj is None:
            return
        color = QColorDialog.getColor(QColor.fromRgbF(*obj.light["color"]), self.window, "Color of the light")
        if color.isValid():
            self._set({"color": [round(part, 4) for part in color.getRgbF()[:3]]})

    def refresh(self):
        obj = self.window.light_tools.chosen()
        if obj is None:
            return
        light, unit, factor = obj.light, self.window.display_unit, self._factor()
        names = {"start": f"Full until ({unit})", "end": f"Ends at ({unit})", "hotspot": "Hotspot", "falloff": "Falloff",
                 "inner": f"Hotspot ({unit})", "outer": f"Falloff ({unit})"}
        for key, box in (("on", self.on), ("shadows", self.shadows), ("limited", self.limited)):
            blocker = QSignalBlocker(box)
            box.setChecked(light[key])
            del blocker
        self.kind.setCurrentIndex(self.kind.findData(light["kind"]))
        color = QColor.fromRgbF(*light["color"])
        self.color.setStyleSheet(f"background-color: {color.name()}; color: {'#101820' if color.lightnessF() > 0.5 else '#ffffff'};")
        for key, field in self.fields.items():
            blocker = QSignalBlocker(field)
            field.setValue(light[key] / (factor if key in self.lengths else 1.0))
            del blocker
            if key in names:
                self.labels[key].setText(names[key])
        for key in self.fields:
            wanted = (light["kind"] == "spot" if key in ("hotspot", "falloff") else light["kind"] == "direct" if key in ("inner", "outer")
                      else light["limited"] if key in ("start", "end") else True)
            self.form.setRowVisible(self.fields[key], wanted)


class PaintLightPanel(QWidget):
    """UV / Materials: the light on a model becomes part of its picture."""

    def __init__(self, window):
        super().__init__()
        self.window, tools = window, window.light_tools
        tools.panels.append(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.note = QLabel()
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.make = _button("Paint Light", "Put the light and shadows that fall on the selected model into its picture,\n"
                            "so they stay with it in-world", tools.paint_light)
        layout.addWidget(self.make)
        grid = QGridLayout()
        self.off = _button("Take Off", "Give the model the look back that it had before Paint Light", tools.take_off)
        self.save = _button("Save Picture…", "Save the picture with the light in it as a PNG file", tools.save_picture)
        self.size = QComboBox()
        for size in SIZES:
            self.size.addItem(f"{size} x {size}", size)
        self.size.setCurrentIndex(self.size.findData(tools.size))
        self.size.currentIndexChanged.connect(lambda _index: setattr(tools, "size", self.size.currentData()))
        for row, (one, two) in enumerate(((self.off, self.save), (QLabel("Picture size"), self.size),
                                          (QLabel("Background light"), BackgroundField(window)))):
            grid.addWidget(one, row, 0)
            grid.addWidget(two, row, 1)
        layout.addLayout(grid)
        self.refresh()

    def refresh(self):
        scene = self.window.scene
        obj, lights = self.window.active_object(), any(item.light is not None for item in scene.objects.values())
        model = obj is not None and obj.group is None and obj.light is None and not is_flat(obj)
        painted = model and is_painted(obj)
        self.note.setText("Place a light first: Create page, Lights." if not lights else
                          "Select the model that the light falls on." if not model else
                          "This model has its light painted on. Click Paint Light again after you move a light." if painted else
                          "The glow and the shadows become part of the picture on this model.")
        self.make.setEnabled(model and lights)
        self.off.setEnabled(bool(painted))
        self.save.setEnabled(bool(painted))
