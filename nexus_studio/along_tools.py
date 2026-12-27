# SPDX-License-Identifier: GPL-2.0-or-later
"""Extrude Along Spline in the window: clicking the line, the squares at the far end, and the settings.

The newest result can be changed until something else happens: it is taken back and made again, so it stays
one undo step. Without a newest result the next click chooses the line.
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np
from PySide6.QtWidgets import QCheckBox, QDoubleSpinBox, QFormLayout, QLabel, QPushButton, QSpinBox, QWidget

from . import spline_extrude
from .line_models import MAX_SEGMENTS
from .spline_extrude import DEFAULTS, LIMITS, THIN

LABEL = "Extrude Along Spline"
TIP = "Pull the selected polygons out along a line you drew, for handles, spouts, horns and branches"
ALIGN_TIP = "Turn the line so it starts straight out of the polygons. Off keeps it the way you drew it"
_FIELDS = {  # setting -> (label, step, tip)
    "segments": ("Segments", 1, "How many pieces it is made of. More follow a curve better"),
    "taper": ("Taper Amount", 0.1, "Below 0 makes the end smaller, above 0 larger. The Taper square does the same"),
    "taper_curve": ("Taper Curve", 0.1, "Below 0 makes the middle thinner, above 0 thicker"),
    "twist": ("Twist", 15.0, "Turn the end around the line. The Twist square does the same"),
    "rotation": ("Rotation", 15.0, "Turn the whole curve around the polygons. The Rotation square does the same. "
                 "Works while Align to Face Normal is on"),
}
TODO = "Click the line to follow. Then drag the Taper and Twist squares at the end."
_SETTINGS = {"along_size": "taper", "along_angle": "twist", "along_turn": "rotation"}  # square -> what it changes
_FOLDS = "Some sides fold over each other, because a bend is tighter than the polygons are wide. Make them smaller, or the bend wider."


def fit_field(field, name: str) -> None:
    """Give a number field the range, steps and tip of a setting."""
    _label, step, tip = _FIELDS[name]
    if name == "segments":
        field.setRange(1, MAX_SEGMENTS)
    else:
        field.setRange(THIN - 1.0 if name == "taper" else -LIMITS[name], LIMITS[name])
        field.setDecimals(2 if step < 1.0 else 1)
        if step >= 1.0:
            field.setSuffix(" \u00b0")
    field.setSingleStep(step)
    field.setToolTip(tip)
    field.setKeyboardTracking(False)


class AlongTool:
    """One per window. drag_tools.py passes the mouse on to it."""

    def __init__(self, window):
        self.window = window
        self.settings = dict(DEFAULTS)
        self.last = None  # the newest result, while it can still be changed
        self.busy = False

    @property
    def tools(self):
        return self.window.drag_tools

    def start(self):
        """Begin again, with the same number of segments as last time."""
        self.last, self.settings = None, {**DEFAULTS, "segments": self.settings["segments"]}

    def stop(self):
        self.last = None

    def refresh(self):
        """The scene or the selection changed."""
        last, scene = self.last, self.window.scene
        if self.busy:
            return
        if last is not None and (last["generation"] != self.window.engine.generation
                                 or scene.component_object_id != last["object"]
                                 or list(scene.selected_face_indices) != last["faces"]):
            self.last = last = None
        if last is None and not self.tools.picking:
            self.tools.picking = True  # another part, so another line

    # -- choosing the line -------------------------------------------------

    def picked(self, path_id: str) -> bool:
        window, scene = self.window, self.window.scene
        obj, faces = scene.objects.get(scene.component_object_id), list(scene.selected_face_indices)
        path, last = scene.objects.get(path_id), self.last
        if path is None or path.spline is None:
            window.statusBar().showMessage("Click a line to extrude along.", 6000)
            return False
        if obj is None or not faces:
            window.report_error("Select the polygons first. Then click the line.")
            return False
        reason = self.tools.refusal(obj)
        if reason:
            window.report_error(reason)
            return False
        base = last["mesh"] if last else replace(obj.mesh)
        settings, turned = dict(self.settings), False
        try:
            line, matrix = self._line(path_id, obj.id)
            found = spline_extrude.areas(base, faces, np.array(matrix, dtype=float))
            if not settings["align"] and not spline_extrude.leads_out(line, found, settings["reverse"]):
                settings["align"] = turned = True
        except ValueError as exc:
            window.report_error(str(exc))
            return False
        if not self._make(obj.id, base, faces, path_id, settings):
            return False
        if turned and not self.last["folded"]:
            window.statusBar().showMessage(
                "The line did not lead away from the polygons, so Align to Face Normal was turned on.", 12000)
        return True

    def pick_again(self):
        """Pick Line: the next click chooses another line. Asking again stops it."""
        if self.last is not None:
            self.tools._pick(not self.tools.picking)
            self.window._refresh_transform_preview()
        self.window._refresh_tool_row()
        self.window.poly_panel.refresh()

    def _line(self, path_id: str, object_id: str):
        from .viewport_render import object_world_matrix
        scene = self.window.scene
        return spline_extrude.read_line(scene, path_id, object_id), object_world_matrix(scene, object_id)

    def _make(self, object_id: str, base, faces, path_id: str, settings) -> bool:
        """Extrude, in place of the newest result when there is one."""
        window = self.window
        try:  # a result that is refused must not take the old one away
            line, matrix = self._line(path_id, object_id)
            spline_extrude.extrude_along(replace(base), faces, line, matrix, **settings)
        except ValueError as exc:
            window.report_error(str(exc))
            return False
        self.busy = True
        try:
            if self.last is not None:
                window.engine.undo()
                self.last = None
            result = window._run("extrude_along_spline", {
                "object_id": object_id, "face_indices": list(faces), "path_id": path_id, **settings})
        finally:
            self.busy = False
        if result is None:
            window.refresh_scene()
            return False
        self.settings = dict(settings)
        self.last = {"object": object_id, "mesh": base, "faces": list(faces), "path": path_id, "line": line,
                     "matrix": matrix, "generation": window.engine.generation, "folded": result.details["folded"]}
        self.tools.picking = False
        window.statusBar().showMessage(
            _FOLDS if self.last["folded"] else "Drag the Taper and Twist squares, or change the numbers in the Modify tab.",
            12000)
        window._refresh_tool_row()
        window.poly_panel.refresh()
        window._refresh_transform_preview()
        return True

    def change(self, **values):
        """Change the newest result, or how the next one starts."""
        settings, last = {**self.settings, **values}, self.last
        if settings != self.settings:
            if last is None:
                self.settings = settings
            else:
                self._make(last["object"], last["mesh"], last["faces"], last["path"], settings)
        self.window._refresh_tool_row()  # a refused value goes back
        self.window.poly_panel.refresh()

    # -- the squares ---------------------------------------------------------

    def _places(self) -> dict | None:
        last, drag = self.last, self.tools.drag
        if last is None or self.tools.picking:
            return None
        settings = {**self.settings, **({_SETTINGS[drag["what"]]: drag["value"]} if drag and drag["what"] in _SETTINGS else {})}
        try:
            return spline_extrude.places(last["mesh"], last["faces"], last["line"], last["matrix"], settings)
        except ValueError:
            return None

    def places(self) -> list:
        found = self._places()
        return found["handles"] if found else []

    def middle(self):
        found = self._places()
        return found["middle"] if found else None

    def begin(self, drag):
        value = self.settings[_SETTINGS[drag["what"]]]
        drag.update(value=value, begin=value)

    def value(self, drag, value: float) -> float:
        """The setting after a drag, as far as it goes."""
        name, window = _SETTINGS[drag["what"]], self.window
        if name == "taper":
            return min(LIMITS[name], max(THIN - 1.0, round(value, 2)))
        step = window.angle_step.value() if window.angle_snap.isChecked() else 1.0
        value = round(value / step) * step
        return min(LIMITS[name], max(-LIMITS[name], value))

    def preview(self, drag, value: float) -> bool:
        last, mesh = self.last, replace(self.last["mesh"])
        try:
            spline_extrude.extrude_along(mesh, last["faces"], last["line"], last["matrix"],
                                         **{**self.settings, _SETTINGS[drag["what"]]: value})
        except ValueError as exc:
            self.window.statusBar().showMessage(str(exc), 4000)
            return False
        drag["object"].mesh, drag["value"] = mesh, value
        return True

    def finish(self, drag):
        if drag["moving"] and drag["value"] != drag["begin"]:
            self.change(**{_SETTINGS[drag["what"]]: drag["value"]})

    @staticmethod
    def readout(drag) -> str:
        if drag["what"] == "along_size":
            return f"Taper {drag['value']:.2f}"
        return f"{'Twist' if drag['what'] == 'along_angle' else 'Rotation'} {drag['value']:.0f}\u00b0"


class AlongPanel(QWidget):
    """The settings, under the buttons of Edit Polygons while the tool is on."""

    def __init__(self, window):
        super().__init__()
        self.window, self.loading = window, False
        form = QFormLayout(self)
        form.setContentsMargins(0, 4, 0, 0)
        self.said = QLabel()
        self.said.setWordWrap(True)
        self.pick = QPushButton("Pick Line")
        self.pick.setCheckable(True)
        self.pick.setToolTip("Click this, then click another line in a view to follow that one instead")
        self.pick.clicked.connect(lambda _checked=False: window.drag_tools.along.pick_again())
        form.addRow(self.said)
        form.addRow(self.pick)
        self.fields = {}
        for name, (label, _step, _tip) in _FIELDS.items():
            field = self.fields[name] = QSpinBox() if name == "segments" else QDoubleSpinBox()
            fit_field(field, name)
            field.valueChanged.connect(lambda value, setting=name: self._change(**{setting: value}))
            form.addRow(label, field)
        self.boxes = {}
        for name, label, tip in (
                ("align", "Align to Face Normal", ALIGN_TIP),
                ("reverse", "Start at Other End", "Follow the line from its other end. Without this it starts at the end "
                 "that is at the polygons, or else where you began to draw")):
            box = self.boxes[name] = QCheckBox(label)
            box.setToolTip(tip)
            box.toggled.connect(lambda on, setting=name: self._change(**{setting: on}))
            form.addRow(box)
        self.setVisible(False)

    def _change(self, **values):
        if not self.loading:
            self.window.drag_tools.along.change(**values)

    def refresh(self):
        tools = self.window.drag_tools
        on = tools.tool == "along"
        self.setVisible(on)
        if not on:
            return
        tool, some = tools.along, bool(self.window.scene.selected_face_indices)
        self.said.setText("Select the polygons to pull out, then click the line." if not some else
                          "Now click the line in a view." if tools.picking else
                          "Drag the squares, or change the numbers. Click Done when you like it.")
        self.pick.setChecked(tools.picking)
        self.loading = True
        try:
            for name, field in self.fields.items():
                field.setValue(tool.settings[name])
            for name, box in self.boxes.items():
                box.setChecked(tool.settings[name])
            self.fields["rotation"].setEnabled(tool.settings["align"])
        finally:
            self.loading = False
