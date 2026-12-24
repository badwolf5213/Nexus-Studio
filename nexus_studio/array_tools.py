# SPDX-License-Identifier: GPL-2.0-or-later
"""Array in the window: handles in the views for rows, grids, circles and copies along a line.

The copies show at once. As with Mirror, every change takes them back and makes them again,
so the whole array stays one undo step.
"""

from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QDoubleSpinBox, QFormLayout, QLabel, QWidget

from .arrays import (
    DEFAULTS, MAX_COPIES, Track, placements, radius_of, rise_way, row_step, sources, turn_around,
)
from .groups import contents_of
from .loft_tools import nearest_place
from .mirrors import center_of
from .shape_drawing import _size
from .soft_selection import world_points
from .splines import drawn_vertices
from .viewport_render import (
    _world_matrices, closest_transform, drawing_point, object_world_matrix, project_world_point, view_axes,
)

TIP = "Make many copies at once: a row, a grid, a circle, or along a line you drew"
TIPS = {"row": "Copies side by side, for fences and shelves. With Rise they become stairs",
        "grid": "Copies in rows and columns, and in layers",
        "circle": "Copies around a center, for chairs around a table. With Rise they become a spiral staircase",
        "path": "Copies along a line you drew, for lamps along a path. 3ds Max calls this the Spacing Tool"}
_HINTS = {"row": "Drag Count to add copies, Spacing to spread them, and Rise to make steps.",
          "grid": "Drag a Count square to add copies that way, and a Spacing square to spread them.",
          "circle": "Drag Center to where the middle should be, or click Pick Center and then an object.",
          "path": "Drag Start and End along the line, and Count up or down."}
WORDS = {"count": "Count", "spacing": "Spacing", "rise": "Rise", "center": "Center", "angle": "Angle",
         "start": "Start", "end": "End"}
_COLOR = QColor("#ffb347")
_BOX = [(a, b) for a in range(8) for b in range(8) if a < b and bin(a ^ b).count("1") == 1]
_LEAST = 0.001  # meters between two copies while dragging
_GHOSTS = 200


class ArrayTool:
    """One per window. ``DragTools`` switches it on and off and passes on the mouse."""

    def __init__(self, window):
        self.window = window
        self.state = None
        self._busy = False

    @property
    def kind(self) -> str | None:
        return self.state["kind"] if self.state else None

    @property
    def values(self) -> dict:
        return self.state["settings"] if self.state else {}

    def selected(self) -> list[str]:
        scene = self.window.scene
        return [item for item in scene.selected_object_ids if item in scene.objects]

    # -- starting and changing -------------------------------------------------

    def start(self, kind: str) -> bool:
        window, scene, ids = self.window, self.window.scene, self.selected()
        if not ids:
            window.report_error("Select something to copy first.")
            return False
        if kind == "path" and not any(obj.spline is not None and obj.id not in ids for obj in scene.objects.values()):
            window.report_error("Draw a line first: Create tab, Lines and Curves. Then select what to copy and try again.")
            return False
        active = scene.active_object_id if scene.active_object_id in ids else ids[-1]
        canvas = window._canvases.get(window.layout.active_viewport_id) or next(iter(window._canvases.values()))
        try:
            roots = sources(scene, ids)
            ways = np.array(window.axis_tools.axes(canvas.state, active), dtype=float)
            matrices = _world_matrices(scene)
            points = np.concatenate([world_points(matrices[item], drawn_vertices(scene.objects[item]))
                                     for item in contents_of(scene, roots)]) @ ways.T
            low, high = points.min(axis=0), points.max(axis=0)
            reference = np.array(center_of(scene, roots))
        except ValueError as exc:
            window.report_error(str(exc))
            return False
        size = max(float((high - low).max()), 0.01)
        gaps = [round(1.25 * float(part), 3) if part > 0.05 * size else round(size, 3) for part in high - low]
        self.state = {"ids": roots, "kind": kind, "directions": tuple(map(tuple, ways.tolist())), "reference": reference,
                      "low": low, "high": high, "size": size, "gaps": gaps, "made": [], "track": None,
                      "generation": window.engine.generation, "selection": list(scene.selected_object_ids),
                      "settings": {**DEFAULTS[kind]}}
        values = self.state["settings"]
        if kind == "row":
            values["spacing"] = gaps[0]
        elif kind == "grid":
            values["spacings"] = tuple(gaps)
        elif kind == "circle":
            values["center"] = self._center_for("Z")
        else:  # nothing to show before the line is chosen
            return True
        if not self._guarded(self._apply):
            self.state = None
        return self.state is not None

    def _center_for(self, axis: str) -> tuple:
        way = np.array(self.state["directions"][1 if axis == "X" else 0])
        return tuple((self.state["reference"] + 2.0 * self.state["size"] * way).tolist())

    def _guarded(self, action):
        """Our own changes of the scene do not end the tool."""
        self._busy = True
        try:
            return action()
        finally:
            self._busy = False

    def _apply(self) -> bool:
        state = self.state
        result = self.window._run("array_objects", {"object_ids": state["ids"], "kind": state["kind"],
                                                    "directions": state["directions"], **state["settings"]})
        if result is None:
            return False
        state.update(made=result.details["copies"], generation=self.window.engine.generation,
                     selection=list(self.window.scene.selected_object_ids))
        return True

    def change(self, **values):
        """Any other setting. A refused one leaves the array as it was."""
        state = self.state
        if state is None or self._busy:
            return
        old, wanted = state["settings"], {**state["settings"], **values}
        if wanted == old:
            return
        had = bool(state["made"])

        def again():
            if had:
                self.window.engine.undo()
            state.update(settings=wanted, made=[])
            if self._apply():
                return True
            state["settings"] = old
            if had:
                return self._apply()
            self.window.refresh_scene()
            return True
        if not self._guarded(again):
            self.state = None
            self.window.drag_tools.set_tool(None)
        self.window._refresh_tool_row()
        self.window._refresh_transform_preview()

    def set_axis(self, axis: str):
        if self.kind == "row":
            self.change(axis=axis, spacing=self.state["gaps"]["XYZ".index(axis)])
        elif self.kind == "circle":
            self.change(axis=axis, center=self._center_for(axis))
        elif self.kind == "path":
            self.change(axis=axis)

    def set_count(self, index: int, count: int):
        if self.kind == "grid":
            counts = list(self.values["counts"])
            counts[index] = count
            if 2 <= math.prod(counts) <= MAX_COPIES:
                self.change(counts=tuple(counts))
            else:
                self.window._refresh_tool_row()
        elif self.state is not None:
            self.change(count=count)

    def spacing(self) -> float:
        """Meters between two copies along the line."""
        track, values = self._track(), self.values
        if track is None:
            return 0.0
        part = (values["end"] - values["start"]) * track.length / 100.0
        round_trip = track.goes_round(values["start"], values["end"])
        return part / (values["count"] if round_trip else max(1, values["count"] - 1))

    def set_spacing(self, meters: float):
        """As many copies as fit with this distance. Around a closed line they are spread evenly."""
        track, values = self._track(), self.values
        if track is None or meters <= 0.0:
            return
        if track.goes_round(values["start"], values["end"]):
            self.change(count=min(MAX_COPIES, max(1, round(track.length / meters))))
            return
        room = (100.0 - values["start"]) * track.length / 100.0
        count = min(MAX_COPIES, int(room / meters + 1e-6) + 1)
        if count < 2:
            self.window.statusBar().showMessage("Only one copy fits with that distance.", 5000)
            self.window._refresh_tool_row()
            return
        self.change(count=count, end=min(100.0, values["start"] + 100.0 * (count - 1) * meters / track.length))

    def picked(self, object_id: str) -> bool:
        """The object clicked after Pick Line or Pick Center. Returns whether it could be used."""
        window, scene, obj = self.window, self.window.scene, self.window.scene.objects.get(object_id)
        if obj is None:
            return False
        if self.kind == "path":
            if obj.spline is None or object_id in contents_of(scene, self.state["ids"]):
                window.statusBar().showMessage("Click a line you drew that is not being copied.", 6000)
                return False
            self.state["track"] = None
            self.change(path_id=object_id, start=0.0, end=100.0)
            return self.values["path_id"] == object_id
        axis = np.array(self._axis())
        middle = np.array(center_of(scene, [object_id]))
        if radius_of(self.state["reference"], middle, axis) < 1e-6:
            window.statusBar().showMessage("That is the middle of the object itself. Click another object.", 6000)
            return False
        self.change(center=tuple(self._level(middle).tolist()))
        return True

    def abandon(self):
        """Take the copies back and stop."""
        if self.state is None:
            return
        if self.state["made"]:
            self._guarded(self.window.engine.undo)
        self.window.drag_tools.set_tool(None)
        self.window.refresh_scene()
        self.window.statusBar().showMessage("Array cancelled", 4000)

    def stop(self):
        if not self._busy:
            self.state = None

    def finished(self) -> bool:
        """Whether something else changed the scene or the selection."""
        return not self._busy and (self.state is None or self.state["generation"] != self.window.engine.generation
                                   or self.state["selection"] != list(self.window.scene.selected_object_ids))

    def hint(self) -> str:
        return _HINTS[self.kind] if self.kind else ""

    # -- handles -----------------------------------------------------------------

    def _axis(self):
        return self.state["directions"]["XYZ".index(self.values["axis"])]

    def _level(self, spot) -> np.ndarray:
        """A center at the height of the object, so the circle runs through it."""
        axis, spot = np.array(self._axis()), np.asarray(spot, dtype=float)
        return spot + ((self.state["reference"] - spot) @ axis) * axis

    def _track(self):
        state = self.state
        if state is None or state["kind"] != "path" or not state["settings"]["path_id"]:
            return None
        if state["track"] is None:
            try:
                state["track"] = Track(self.window.scene, state["settings"]["path_id"])
            except ValueError:
                return None
        return state["track"]

    def object(self):
        """An object that may change: one of the copies."""
        made = self.state["made"] if self.state else []
        return self.window.scene.objects.get(made[0][0]) if made else None

    def places(self) -> list:
        """[(what, place, direction)] in world meters. Moving along the direction by its length changes the value by one."""
        state, values = self.state, self.values
        if state is None or not state["made"]:
            return []
        base, ways, found = state["reference"], np.array(state["directions"]), []

        def add(name, spot, way):
            found.append((f"array:{name}", tuple(np.asarray(spot).tolist()), tuple(np.asarray(way).tolist())))
        if self.kind == "row":
            step, count = row_step(values, ways), values["count"]
            add("spacing", base + step, ways["XYZ".index(values["axis"])])
            up = rise_way(values["axis"], ways)
            add("rise", base + (count - 1) * step + 1.1 * state["size"] * up, (count - 1) * up)
            add("count", base + (count - 0.4) * step, step)
        elif self.kind == "grid":
            for index, (count, gap) in enumerate(zip(values["counts"], values["spacings"])):
                if count > 1:
                    add(f"spacing {index}", base + gap * ways[index], ways[index])
                add(f"count {index}", base + (count - 0.4) * gap * ways[index], gap * ways[index])
        elif self.kind == "circle":
            axis, center = np.array(self._axis()), np.array(values["center"])
            out = base - center
            radius = max(float(np.linalg.norm(out)), 1e-6)
            add("center", center, axis)
            end = turn_around(axis, values["angle"]) @ out
            add("angle", center + 0.6 * end, np.cross(axis, end) * 0.6)
            add("count", center + out * (1.0 + 0.9 * state["size"] / radius), out * max(0.15, 0.3 * state["size"] / radius))
            count = values["count"]
            add("rise", center + (values["rise"] * (count - 1) + 1.1 * state["size"]) * axis, (count - 1) * axis)
        else:
            track = self._track()
            if track is None:
                return []
            for name in ("start", "end"):
                index = min(int(np.searchsorted(track.places, values[name] * track.length / 100.0)), len(track.ways) - 1)
                add(name, track.at(values[name] * track.length / 100.0)[0], track.ways[index] * track.length / 100.0)
            middle = track.at((values["start"] + values["end"]) * track.length / 200.0)[0]
            add("count", middle + (0, 0, 1.2 * state["size"]), (0, 0, 0.25 * state["size"]))
        return found

    # -- dragging ------------------------------------------------------------------

    def begin(self, drag, part: str):
        name, _space, index = part.partition(" ")
        drag.update(name=name, index=int(index or 0), values=dict(self.values), before=dict(self.values), last=None,
                    turned=0.0, turned_from=None, problem="")
        scene, matrices = self.window.scene, _world_matrices(self.window.scene)
        drag["sources"] = [(np.array(matrices[item]), np.array(matrices[scene.objects[item].parent_id])
                            if scene.objects[item].parent_id else None) for item in self.state["ids"]]
        self.restore(drag)

    def _plane_spot(self, drag, point: QPointF):
        """Where the mouse is on the plane of the circle. Seen from the side, the plane facing the viewer is used."""
        canvas, axis, center = drag["canvas"], np.array(self._axis()), drag["before"]["center"]
        forward = np.array(view_axes(canvas.state)[2])
        normal = axis if abs(forward @ axis) > 0.15 else forward
        found = drawing_point(canvas.state, *_size(canvas), point.x(), point.y(), tuple(normal), center)
        if found is None:
            return None
        found = np.array(found)
        return found + ((np.array(center) - found) @ axis) * axis

    def move(self, drag, point: QPointF):
        """Work out the value under the mouse and show it."""
        changes = self._changes(drag, point)
        if changes is not None:
            wanted = {**drag["before"], **changes}
            try:
                self._show(drag, wanted)
                drag["values"] = wanted
            except ValueError as exc:
                self.window.statusBar().showMessage(str(exc), 4000)
                self._show(drag, drag["values"])

    def _changes(self, drag, point: QPointF):
        window, name, before = self.window, drag["name"], drag["before"]
        snapping = window.snap_toggle.isChecked()
        if name == "center":
            target = window.snapping.target(drag["canvas"], point) if snapping else None
            spot = self._level(target.point) if target is not None else self._plane_spot(drag, point)
            return None if spot is None else {"center": tuple(spot.tolist())}
        if name == "angle":
            return self._angle(drag, point)
        if name in ("start", "end"):
            return self._along(drag, point)
        travel = window.drag_tools._amount(point)
        if name == "count":
            old = before["counts"][drag["index"]] if self.kind == "grid" else before["count"]
            least = 1 if self.kind in ("grid", "path") else 2
            most = MAX_COPIES
            if self.kind == "grid":
                others = math.prod(before["counts"]) // old
                least, most = 1 if others > 1 else 2, MAX_COPIES // others
            count = min(most, max(least, round(old + travel)))
            if self.kind != "grid":
                return {"count": count}
            return {"counts": tuple(count if index == drag["index"] else value
                                    for index, value in enumerate(before["counts"]))}
        old = before["spacings"][drag["index"]] if name == "spacing" and self.kind == "grid" else before[name]
        value = old + travel
        if snapping:
            value = window.snapping.step(value)
        if name == "rise":
            return {"rise": value}
        if abs(value) < _LEAST:
            value = math.copysign(_LEAST, value or old)
        if self.kind == "row":
            return {"spacing": value}
        return {"spacings": tuple(value if index == drag["index"] else other
                                  for index, other in enumerate(before["spacings"]))}

    def _angle(self, drag, point: QPointF):
        """Follow the mouse around the center, also past half a turn."""
        axis, center = np.array(self._axis()), np.array(drag["before"]["center"])
        spot = self._plane_spot(drag, point)
        if drag["turned_from"] is None:
            drag["turned_from"] = self._plane_spot(drag, drag["start"])
        old = drag["turned_from"]
        if spot is None or old is None:
            return None
        a, b = old - center, spot - center
        if min(np.linalg.norm(a), np.linalg.norm(b)) < 1e-9:
            return None
        drag["turned"] += math.degrees(math.atan2(np.cross(a, b) @ axis, a @ b))
        drag["turned_from"] = spot
        step = self.window.angle_step.value() if self.window.angle_snap.isChecked() else 1.0
        value = round((drag["before"]["angle"] + drag["turned"]) / step) * step
        while abs(value) > 360.0:  # past a full circle the copies go the other way, with the last one still at the mouse
            value -= math.copysign(720.0, value)
        return {"angle": value if value else math.copysign(step, drag["before"]["angle"])}

    def _along(self, drag, point: QPointF):
        canvas, track, name = drag["canvas"], self._track(), drag["name"]
        if drag["last"] is None:
            foot = project_world_point(canvas.state, *_size(canvas), drag["world"])[0]
            drag["last"] = (foot[0] - drag["start"].x(), foot[1] - drag["start"].y())

        def project(spot):
            seen = project_world_point(canvas.state, *_size(canvas), spot)
            return None if seen is None else seen[0]
        found = nearest_place(track.samples(), project, (point.x() + drag["last"][0], point.y() + drag["last"][1]))
        before = drag["before"]
        if found is None:  # the line points at the viewer: up is further along
            found = before[name] + (drag["start"].y() - point.y()) / 2.0
        elif track.closed and abs(found - drag["values"][name]) > 50.0:  # both ends lie on the same spot
            found = 100.0 if drag["values"][name] > 50.0 else 0.0
        low, high = (0.0, before["end"] - 1.0) if name == "start" else (before["start"] + 1.0, 100.0)
        return {name: min(high, max(low, float(round(found))))}

    def _show(self, drag, values):
        """Move the copies there are. Extra ones are hidden, and missing ones drawn as boxes until the drag ends."""
        scene, state = self.window.scene, self.state
        places = placements(scene, state["reference"], self.kind, values, state["directions"])
        self.restore(drag)
        for index, copies in enumerate(state["made"]):
            for item, (world, parent) in zip(copies, drag["sources"]):
                obj = scene.objects[item]
                if index >= len(places):
                    obj.hidden = True
                    continue
                local = places[index] @ world
                if parent is not None:
                    local = np.linalg.solve(parent, local)
                obj.position, obj.rotation_degrees, obj.scale, _exact = closest_transform(local, obj.scale, obj.name)
        drag["ghosts"] = places[len(state["made"]):][:_GHOSTS]

    def restore(self, drag):
        scene = self.window.scene
        spots = drag.setdefault("spots", {
            item: (obj.position, obj.rotation_degrees, obj.scale, obj.hidden)
            for copies in self.state["made"] for item in copies for obj in (scene.objects[item],)})
        for item, (position, rotation, scale, hidden) in spots.items():
            obj = scene.objects[item]
            obj.position, obj.rotation_degrees, obj.scale, obj.hidden = position, rotation, scale, hidden

    def finish(self, drag):
        if drag["moving"]:
            self.change(**drag["values"])

    def readout(self, drag) -> str:
        window, name, values = self.window, drag["name"], drag["values"]
        factor, unit = window._unit_to_meters(window.display_unit), window.display_unit
        letter = f" {'XYZ'[drag['index']]}" if self.kind == "grid" else ""
        if name == "count":
            value = values["counts"][drag["index"]] if self.kind == "grid" else values["count"]
            return f"Count{letter} {value}"
        if name == "angle":
            return f"Angle {values['angle']:.0f}\u00b0"
        if name in ("start", "end"):
            return f"{WORDS[name]} {values[name]:.0f}%"
        if name == "center":
            meters = radius_of(self.state["reference"], values["center"], self._axis())
            return f"Radius {meters / factor:.3f} {unit}"
        meters = values["spacings"][drag["index"]] if self.kind == "grid" else values[name]
        return f"{WORDS[name]}{letter} {meters / factor:.3f} {unit}"

    def label(self, what: str) -> str:
        name, _space, index = what[6:].partition(" ")
        return f"{WORDS[name]} {'XYZ'[int(index)]}" if index else WORDS[name]

    # -- drawing -------------------------------------------------------------------

    def draw(self, painter: QPainter, canvas, drag):
        state = self.state
        if state is None or not state["made"]:
            return
        values = drag["values"] if drag is not None else self.values
        faint = QColor(_COLOR)
        faint.setAlpha(150)

        def lines(spots):
            seen = [project_world_point(canvas.state, *_size(canvas), tuple(spot)) for spot in spots]
            for a, b in zip(seen, seen[1:]):
                if a is not None and b is not None:
                    painter.drawLine(QPointF(*a[0]), QPointF(*b[0]))
        painter.setPen(QPen(faint, 1.4, Qt.PenStyle.DashLine))
        base, ways = state["reference"], np.array(state["directions"])
        if self.kind == "row":
            lines((base, base + (values["count"] - 0.4) * row_step(values, ways)))
        elif self.kind == "grid":
            for count, gap, way in zip(values["counts"], values["spacings"], ways):
                lines((base, base + (count - 0.4) * gap * way))
        elif self.kind == "circle":
            axis, center = np.array(self._axis()), np.array(values["center"])
            out, rise = base - center, values["rise"] * (values["count"] - 1) * axis
            full = abs(values["angle"]) >= 360.0
            part = values["count"] / (values["count"] - 1) if full else 1.0
            lines([center + turn_around(axis, values["angle"] * i / 72) @ out + i / 72 * part * rise for i in range(73)])
            lines((center, base))
        if drag is None or not drag.get("ghosts"):
            return
        low, high = state["low"], state["high"]
        corners = np.array([[(low, high)[bit >> i & 1][i] for i in range(3)] for bit in range(8)]) @ ways
        painter.setPen(QPen(faint, 1.2))
        for movement in drag["ghosts"]:
            moved = corners @ movement[:3, :3].T + movement[:3, 3]
            for a, b in _BOX:
                lines((moved[a], moved[b]))


class ArrayPanel(QWidget):
    """The exact numbers, opened from the row above the views. Only what fits the kind is shown."""

    def __init__(self, window):
        super().__init__()
        self.window, self.loading = window, False
        form = self.form = QFormLayout(self)
        self.fields = {}
        for name, label, tip in (
                ("spacing", "Spacing", "From one object to the next, measured between the same spot on both"),
                ("spacing 0", "Spacing X", "How far apart the copies are along X"),
                ("spacing 1", "Spacing Y", "How far apart the copies are along Y"),
                ("spacing 2", "Spacing Z", "How far apart the layers are"),
                ("rise", "Rise", "How much higher every next copy stands, for stairs"),
                ("angle", "Angle", "360 goes all the way round. Below zero goes the other way"),
                ("start", "Start", "Where on the line the first copy stands"),
                ("end", "End", "Where on the line the last copy stands")):
            field = QDoubleSpinBox()
            field.setKeyboardTracking(False)
            field.setToolTip(tip)
            field.valueChanged.connect(lambda value, chosen=name: self._changed(chosen, value))
            self.fields[name] = (QLabel(label), field)
            form.addRow(*self.fields[name])

    def _factor(self) -> float:
        return self.window._unit_to_meters(self.window.display_unit)

    def _changed(self, name: str, value: float):
        tool = self.window.drag_tools.array
        if self.loading or tool.state is None:
            return
        if name == "angle":
            tool.change(angle=value)
        elif name in ("start", "end"):
            tool.change(**{name: value})
        elif name == "spacing" and tool.kind == "path":
            tool.set_spacing(value * self._factor())
        elif name.startswith("spacing "):
            gaps = list(tool.values["spacings"])
            gaps[int(name[-1])] = value * self._factor()
            tool.change(spacings=tuple(gaps))
        else:
            tool.change(**{name: value * self._factor()})
        self.refresh()  # a refused value goes back

    def refresh(self):
        tool, factor = self.window.drag_tools.array, self._factor()
        if tool.state is None:
            return
        values, self.loading = tool.values, True
        try:
            shown = {name: values[name] for name in ("spacing", "rise", "angle", "start", "end") if name in values}
            shown.update({f"spacing {index}": gap for index, gap in enumerate(values.get("spacings", ()))
                          if values["counts"][index] > 1})
            if tool.kind == "path":
                shown["spacing"] = tool.spacing()
            for name, (label, field) in self.fields.items():
                self.form.setRowVisible(field, name in shown)
                if name not in shown:
                    continue
                plain = name in ("angle", "start", "end")
                limit = 360.0 if name == "angle" else 100.0 if plain else 100_000.0 / factor
                field.setDecimals(1 if plain else 3)
                field.setRange(0.0 if name in ("start", "end") or tool.kind == "path" else -limit, limit)
                field.setSingleStep(5.0 if plain else 0.1 / factor)
                field.setSuffix("°" if name == "angle" else "%" if plain else f" {self.window.display_unit}")
                field.setValue(shown[name] if plain else shown[name] / factor)
        finally:
            self.loading = False
