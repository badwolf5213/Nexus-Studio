# SPDX-License-Identifier: GPL-2.0-or-later
"""Walls, doors and windows on screen: the box in the Create tab, placing them, and the settings of Wall."""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QSignalBlocker
from PySide6.QtGui import QColor, QPen
from PySide6.QtWidgets import QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QPushButton, QWidget

from .layers import frozen_object_ids
from .line_models import surface_maker
from .shapes import OPENINGS, SizeHandle, default_settings, fitted_settings, shape_name
from .viewport_render import hidden_object_ids, object_world_matrix, project_world_point, rotation_matrix, view_ray
from .walls import DEFAULTS, SIDES, Run, hit, placed, plan_of, wall_of

_COLOR = QColor("#ffe14d")
DOORS = (("Pivot", "pivot_door", "A door on hinges, with one or two leaves"),
         ("Sliding", "sliding_door", "Two leaves that slide past each other, such as patio doors"),
         ("BiFold", "bifold_door", "Leaves that fold together, for closets"),
         ("Doorway (no door)", "doorway", "Only the frame, to walk through"))
WINDOWS = (("Fixed", "fixed_window", "A window that does not open"),
           ("Casement", "casement_window", "Opens like a door, with one or two sashes"),
           ("Awning", "awning_window", "Hinged at the top or bottom"),
           ("Pivoted", "pivoted_window", "Turns around its middle"),
           ("Sliding", "sliding_window", "Slides sideways or up and down"))
_JUSTIFY = (("Left", "left"), ("Center", "center"), ("Right", "right"))
_JUSTIFY_TIP = "Which side of the wall the line you drew runs along, looking from its first point to the next"


def wall_settings(obj) -> dict | None:
    """The settings of an object that is a wall now."""
    maker = surface_maker(obj, "wall") if obj is not None and obj.spline is not None else None
    return maker["parameters"] if maker is not None and maker["enabled"] else None


def wall_handles(obj) -> list[SizeHandle]:
    """Spots for the height and thickness, on the longest stretch."""
    plan, settings = plan_of(obj), wall_settings(obj)
    runs = [run for run in plan.runs if run.usable]
    if not runs:
        return []
    run = max(runs, key=lambda item: round(float(np.diff(item.starts).max()), 6))
    number = int(np.argmax(np.round(np.diff(run.starts), 6)))
    middle = float(run.starts[number] + run.starts[number + 1]) / 2.0
    side = 1 if settings["justify"] == "left" else 0  # the side that does not lie on the line
    out = plan.side @ run.normals[number] * (-1.0 if side else 1.0)
    return [SizeHandle("height", "Height", tuple(plan.world(run.spot(middle, sum(plan.offsets) / 2.0), plan.height)),
                       tuple(plan.up), 1.0),
            SizeHandle("thickness", "Thickness", tuple(plan.world(run.spot(middle, plan.offsets[side]), 0.4 * plan.height)),
                       tuple(out), 2.0 if settings["justify"] == "center" else 1.0)]


def find_wall(window, canvas, point: QPointF):
    """The wall under the mouse as (wall, part, meters along it, height above its foot, side), or ``None``."""
    scene, size = window.scene, (max(1, canvas.width()), max(1, canvas.height()))
    ray = view_ray(canvas.state, *size, point.x(), point.y())
    if ray is None:
        return None
    start, way = map(np.array, ray)
    unseen, best = hidden_object_ids(scene) | set(frozen_object_ids(scene)) | set(scene.protected_components), None
    slack = 8.0 * canvas.state.distance / min(size)  # a wall is thin from above
    for item, obj in scene.objects.items():
        if item in unseen or wall_settings(obj) is None:
            continue
        matrix = np.array(object_world_matrix(scene, item))
        try:
            back = np.linalg.inv(matrix)
        except np.linalg.LinAlgError:
            continue
        found = hit(plan_of(obj), back[:3, :3] @ start + back[:3, 3], back[:3, :3] @ way,
                    slack / float(np.linalg.norm(matrix[:3, 0])))
        if found and (best is None or found[0] < best[0]):
            best = (found[0], item, *found[1:])
    return best and best[1:]


class OpeningPen:
    """Shows a door or window on the wall under the mouse. A click puts it there."""

    def __init__(self, drawing):
        self.drawing, self.window = drawing, drawing.window
        self.reset()

    def reset(self):
        self.spot = None  # the parameters of create_opening

    def _find(self, canvas, point):
        window, kind = self.window, self.drawing.kind
        found = find_wall(window, canvas, point)
        if found is None:
            return None
        wall_id, part, along, _level, side = found
        plan = plan_of(window.scene.objects[wall_id])
        settings = {**default_settings(kind), "depth": plan.thickness}
        sill = window.wall_box.meters("sill") if kind.endswith("window") else 0.0
        # A wall that is lower than the door still gets one that fits.
        settings["height"] = min(settings["height"], max(0.05, plan.height - (sill if sill < plan.height else 0.0)))
        settings = fitted_settings(kind, settings)
        return {"wall_id": wall_id, "kind": kind, "settings": settings, "part": part, "side": side, "bottom": sill,
                "along": snapped(window, along, settings["width"])}

    def move(self, canvas, point):
        before, self.spot = self.spot, self._find(canvas, point)
        if self.spot != before:
            self.drawing._show()

    def press(self, canvas, point):
        self.move(canvas, point)
        window = self.window
        if self.spot is None:
            walls = any(wall_settings(obj) for obj in window.scene.objects.values())
            window.statusBar().showMessage("Click on a wall." if walls else
                                           "Draw a wall first: the Wall button is in the same box.", 6000)
            return
        kind = self.drawing.kind
        name, generated = window._new_shape_name(kind)
        made = window._run("create_opening", {**self.spot, "name": name}) is not None
        if made and generated:
            window._advance_shape_name(kind)
        self.drawing._show()
        if made:
            self.drawing.placed()

    def hint(self) -> str:
        name = shape_name(self.drawing.kind)
        return f"{name}: move over a wall and click to put it there. A right click ends it"

    def draw(self, painter, canvas):
        if self.spot is None or self.spot["wall_id"] not in self.window.scene.objects:
            return
        scene, spot = self.window.scene, self.spot
        settings = spot["settings"]
        half = np.array((settings["width"], settings["depth"], settings["height"])) / 2.0
        position, rotation = placed(plan_of(scene.objects[spot["wall_id"]]), spot["part"], spot["along"], spot["bottom"],
                                    spot["side"], 2.0 * half)
        own = np.eye(4)
        own[:3, :3], own[:3, 3] = rotation_matrix(rotation), position
        matrix = np.array(object_world_matrix(scene, spot["wall_id"])) @ own
        size = max(1, canvas.width()), max(1, canvas.height())
        painter.setPen(QPen(_COLOR, 2.0))

        def line(*ends):
            seen = [project_world_point(canvas.state, *size, tuple((matrix @ (*(half * end), 1.0))[:3].tolist())) for end in ends]
            if all(seen):
                painter.drawLine(QPointF(*seen[0][0]), QPointF(*seen[1][0]))

        ring = ((-1, -1), (1, -1), (1, 1), (-1, 1))
        for (a, b), (c, d) in zip(ring, ring[1:] + ring[:1]):
            line((a, -1, b), (c, -1, d))
            line((a, 1, b), (c, 1, d))
            line((a, -1, b), (a, 1, b))


def snapped(window, along: float, width: float) -> float:
    """With the grid on, the edge of the opening lands on even steps from the end of the wall."""
    if not window.snap_toggle.isChecked():
        return along
    return window.snapping.step(along - width / 2.0) + width / 2.0


def slide(window, canvas, point, obj) -> dict | None:
    """The parameters of slide_opening that bring a door or window to the mouse."""
    from .pivots import pivot_matrix
    from .walls import _within
    found = find_wall(window, canvas, point)
    if found is None:
        return None
    wall_id, part, along, level, side = found
    scene = window.scene
    old = wall_of(scene, obj)
    matrix = _within(scene, obj, old) @ pivot_matrix(obj)
    width, _depth, height = np.array(obj.opening) * np.linalg.norm(matrix[:3, :3], axis=0)
    before = plan_of(scene.objects[old])
    bottom = float(matrix[:3, 3] @ before.up) - before.base - height / 2.0
    plan = plan_of(scene.objects[wall_id])
    if obj.shape is not None and obj.shape["kind"].endswith("window") and canvas.state.view_type not in ("top", "bottom"):
        bottom = level - height / 2.0
        if window.snap_toggle.isChecked():
            bottom = window.snapping.step(bottom)
    if wall_id == old:  # keep looking to the same side
        number = plan.runs[part].segment(along)
        found = plan.nearest(matrix[:3, 3] @ plan.side)
        now = plan.side @ plan.runs[found[0]].normals[found[1]]
        side = 1 if -matrix[:3, 1] @ now > 0.0 else -1
        if plan.runs[part].closed is False and part != found[0]:
            side = 1 if -matrix[:3, 1] @ (plan.side @ plan.runs[part].normals[number]) > 0.0 else -1
    return {"object_id": obj.id, "wall_id": wall_id, "part": part, "along": snapped(window, along, width),
            "bottom": max(0.0, bottom), "side": side}


def draw_wall(painter, screen, points, closed: bool, settings, up):
    """The unfinished wall: both sides at the foot and at the top. ``screen`` turns (spot, height) into a view point."""
    left = {"left": 0.0, "center": settings["thickness"] / 2.0, "right": settings["thickness"]}[settings["justify"]]
    run = Run(np.asarray(points, dtype=float)[:, :2], [True] * len(points), closed, (left, left - settings["thickness"]))
    if not run.usable:
        return
    painter.setPen(QPen(_COLOR, 1.4))
    count = len(run.points)
    for side in (0, 1):
        rows = [[screen(run.corner(index % count, side), level) for index in range(count + run.closed)]
                for level in (0.0, up * settings["height"])]
        for row in rows:
            for one, two in zip(row, row[1:]):
                if one and two:
                    painter.drawLine(QPointF(*one), QPointF(*two))
        for one, two in zip(*rows):
            if one and two:
                painter.drawLine(QPointF(*one), QPointF(*two))


class WallBox(QGroupBox):
    """The buttons in the Create tab."""

    def __init__(self, window):
        super().__init__("Walls, Doors and Windows")
        self.window, self._factor = window, window._unit_to_meters(window.display_unit)
        form = QFormLayout(self)
        self.buttons, self.types, self.fields, self.labels = {}, {}, {}, {}

        def button(text, tip, action):
            made = QPushButton(text)
            made.setToolTip(tip)
            made.clicked.connect(lambda _checked=False: action())
            self.buttons[text] = made
            return made

        def field(name, label, value, tip):
            made = window._number(value / self._factor, 0.0, 1e7)
            made.setToolTip(tip)
            self.fields[name], self.labels[name] = made, (label, QLabel(f"{label} ({window.display_unit})"))
            form.addRow(self.labels[name][1], made)

        form.addRow(button("Wall", "Click the corners of the walls in the Perspective or Top view. Click the first point to "
                           "close the room, or right-click to finish.\nPress and drag for a round wall",
                           lambda: window.shape_drawing.start("wall")))
        field("height", "Wall height", DEFAULTS["height"], "How tall new walls are")
        field("thickness", "Wall thickness", DEFAULTS["thickness"], "How thick new walls are")
        for text, kinds, tip in (("Door", DOORS, "Move over a wall and click to put a door there. The wall opens by itself"),
                                 ("Window", WINDOWS, "Move over a wall and click to put a window there. The wall opens by itself")):
            box, row = QComboBox(), QHBoxLayout()
            box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            box.setMinimumContentsLength(8)
            box.setToolTip(f"Which kind of {text.lower()} the button makes")
            for label, kind, about in kinds:
                box.addItem(label, kind)
                box.setItemData(box.count() - 1, about, 3)
            self.types[text] = box
            row.addWidget(button(text, tip, lambda chosen=box: window.shape_drawing.start(chosen.currentData())))
            row.addWidget(box, 1)
            box.activated.connect(lambda _index, chosen=box, others=kinds: self._type_chosen(chosen, others))
            form.addRow(row)
        field("sill", "Window sill height", 0.9, "How far above the foot of the wall new windows start")

    def _type_chosen(self, box, kinds):
        if self.window.shape_drawing.kind in [kind for _label, kind, _about in kinds]:  # already placing them
            self.window.shape_drawing.start(box.currentData())

    def meters(self, name: str) -> float:
        return self.fields[name].value() * self._factor

    def settings(self) -> dict:
        return {"height": max(0.01, self.meters("height")), "thickness": max(0.001, self.meters("thickness")),
                "justify": "center"}

    def show_unit(self):
        factor = self.window._unit_to_meters(self.window.display_unit)
        for name, field in self.fields.items():
            meters = self.meters(name)
            field.setValue(meters / factor)
            self.labels[name][1].setText(f"{self.labels[name][0]} ({self.window.display_unit})")
        self._factor = factor


class WallPanel(QWidget):
    """Shown in the Modifier Stack while Wall is chosen. Changes work at once."""

    def __init__(self, window):
        super().__init__()
        self.window, self.loading = window, False
        form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        self.fields, self.labels = {}, {}
        for name, label, tip in (("height", "Wall height", "How tall the wall is"),
                                 ("thickness", "Wall thickness", "How thick the wall is")):
            field = window._number(0.0, 0.0, 1e7)
            field.setKeyboardTracking(False)
            field.setToolTip(tip)
            field.valueChanged.connect(lambda _value, setting=name: self._typed(setting))
            self.fields[name], self.labels[name] = field, (label, QLabel(label))
            form.addRow(self.labels[name][1], field)
        self.justify = QComboBox()
        for label, value in _JUSTIFY:
            self.justify.addItem(label, value)
        self.justify.setToolTip(_JUSTIFY_TIP)
        self.justify.activated.connect(lambda _index: self._change(justify=self.justify.currentData()))
        form.addRow("Justification", self.justify)
        self.materials = {}
        for name, label in zip(SIDES, ("Left side", "Right side", "Edges")):
            box = QComboBox()
            box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            box.setMinimumContentsLength(8)
            box.setToolTip("The top, the ends and the inside of the openings" if name == "edges" else
                           "A material of its own for this side, so inside and outside can look different.\n"
                           "Left and right are seen looking from the first point of the line to the next")
            box.activated.connect(lambda _index: self._change(
                materials=[self.materials[side].currentData() for side in SIDES]))
            self.materials[name] = box
            form.addRow(label, box)

    def _typed(self, name: str):
        if not self.loading:
            self._change(**{name: self.fields[name].value() * self.window._unit_to_meters(self.window.display_unit)})

    def _change(self, **values):
        obj = self.window.active_object()
        if self.loading or obj is None or obj.spline is None or surface_maker(obj, "wall") is None:
            return
        self.window._run("wall_spline", {"object_id": obj.id, **values})
        self.refresh()  # a refused value goes back

    def refresh(self):
        obj = self.window.active_object()
        maker = surface_maker(obj, "wall") if obj is not None and obj.spline is not None else None
        if maker is None:
            return
        settings, self.loading = maker["parameters"], True
        try:
            for name, field in self.fields.items():
                field.setValue(settings[name] / self.window._unit_to_meters(self.window.display_unit))
                self.labels[name][1].setText(f"{self.labels[name][0]} ({self.window.display_unit})")
            self.justify.setCurrentIndex(self.justify.findData(settings["justify"]))
            for name, chosen in zip(SIDES, settings["materials"]):
                box = self.materials[name]
                blocker = QSignalBlocker(box)
                box.clear()
                box.addItem("Same as the wall", None)
                for item, material in self.window.scene.materials.items():
                    box.addItem(material.name, item)
                box.setCurrentIndex(max(0, box.findData(chosen)))
                del blocker
        finally:
            self.loading = False
