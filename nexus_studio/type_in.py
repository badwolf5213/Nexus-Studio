# SPDX-License-Identifier: GPL-2.0-or-later
"""The X, Y and Z boxes at the bottom of the window, as in 3ds Max: the Transform Type-In of the status bar."""

from __future__ import annotations

from PySide6.QtWidgets import QDoubleSpinBox, QHBoxLayout, QLabel, QToolButton, QWidget

from .viewport_render import object_world_origin

_NAMES = {"move": "Position", "rotate": "Rotation", "scale": "Scale"}


class TypeIn(QWidget):
    """Shows and changes where the selection is, how it is turned or how large it is: what the chosen tool does."""

    def __init__(self, window):
        super().__init__()
        self.window, self.loading, self.offset = window, False, False
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 4, 0)
        layout.setSpacing(4)
        self.way = QToolButton()
        self.way.setCheckable(True)
        self.way.setAutoRaise(True)
        self.way.toggled.connect(self._set_offset)
        layout.addWidget(self.way)
        self.name = QLabel()
        layout.addWidget(self.name)
        self.fields = []
        for axis in range(3):
            field = QDoubleSpinBox()
            field.setKeyboardTracking(False)
            field.setPrefix(f"{'XYZ'[axis]}  ")
            field.setFixedWidth(field.fontMetrics().horizontalAdvance("X  -00000.000 cm") + 54)  # with its arrows
            field.valueChanged.connect(lambda value, which=axis: self._typed(which, value))
            layout.addWidget(field)
            self.fields.append(field)
        self.name.setMinimumWidth(max(self.name.fontMetrics().horizontalAdvance(text) for text in _NAMES.values()) + 4)
        self.way.setFixedWidth(self.way.fontMetrics().horizontalAdvance("Absolute") + 18)

    # -- what they are about ---------------------------------------------------

    def tool(self) -> str:
        tool = self.window.transform_tool.currentData()
        return tool if tool in _NAMES else "move"

    def _roots(self) -> list[str]:
        """The objects to change, the one whose numbers are shown first."""
        window, scene = self.window, self.window.scene
        if scene.selection_mode != "object" or window.pivot_tools.on:
            return []
        roots = window._selected_transform_roots()
        return sorted(roots, key=lambda item: item != scene.active_object_id)

    def _parts(self) -> bool:
        return self.window.scene.selection_mode != "object" and self.window.part_tools.selected() is not None

    def _by_steps(self) -> bool:
        """Points, edges and polygons have a place, but no turn or size of their own."""
        return self.offset or self._parts() and self.tool() != "move"

    def values(self) -> tuple[float, float, float] | None:
        """In meters, degrees or percent. ``None`` when nothing can be changed."""
        window, scene, tool, roots = self.window, self.window.scene, self.tool(), self._roots()
        if not roots and not self._parts():
            return None
        if self._by_steps():
            return (100.0,) * 3 if tool == "scale" else (0.0,) * 3
        if not roots:
            return window.part_tools.middle()
        obj = scene.objects[roots[0]]
        if tool == "move":
            return object_world_origin(scene, obj.id)
        return obj.rotation_degrees if tool == "rotate" else tuple(value * 100.0 for value in obj.scale)

    # -- changing ----------------------------------------------------------------

    def _set_offset(self, on: bool):
        self.offset = on
        self.refresh()

    def _typed(self, axis: int, value: float):
        if self.loading:
            return
        window, tool = self.window, self.tool()
        if window._move_drag is None:
            if tool == "move":
                value *= window._unit_to_meters(window.display_unit)
            elif tool == "scale":
                value /= 100.0
            if self._parts():
                what = {"move": "move" if self.offset else "position", "rotate": "turn", "scale": "scale"}[tool]
                window.part_tools.change(what, axis, value)
            elif self._roots():
                self._change(tool, axis, value)
        self.refresh()  # steps go back to zero, and a refused value goes back too

    def _change(self, tool: str, axis: int, value: float):
        window, roots = self.window, self._roots()
        first = window.scene.objects[roots[0]]
        only = [axis == index for index in range(3)]
        if tool == "scale":
            now = 1.0 if self.offset else first.scale[axis]
            factor = value / now
            if abs(factor) < 1e-9:
                window.statusBar().showMessage("A scale of 0 would leave nothing. Type a larger number.", 5000)
            elif abs(factor - 1.0) > 1e-12:
                window._run_transform_batch("scale_object", {
                    "object_ids": roots, "factors": tuple(factor if own else 1.0 for own in only)})
            return
        if self.offset:
            state = window._canvases[window.layout.active_viewport_id].state
            space = window.axis_tools.space()
            way = window.axis_tools.axes(state, first.id)[axis]
        else:
            space, way = "world", tuple(float(own) for own in only)
            value -= object_world_origin(window.scene, first.id)[axis] if tool == "move" else first.rotation_degrees[axis]
        if abs(value) < 1e-12:
            return
        if tool == "move":
            window._run_transform_batch("move_object_world", {
                "object_ids": roots, "delta": tuple(value * part for part in way)})
        elif self.offset and space != "local":
            window._run_transform_batch("rotate_object_world", {
                "object_ids": roots, "turn": tuple(value * part for part in way)})
        else:
            window._run_transform_batch("rotate_object", {
                "object_ids": roots, "delta_degrees": tuple(value if own else 0.0 for own in only), "local": self.offset})

    # -- showing -------------------------------------------------------------------

    def refresh(self):
        window, tool = self.window, self.tool()
        try:
            values = self.values()
        except (ValueError, KeyError):
            values = None
        steps, parts = self._by_steps(), self._parts()
        factor = window._unit_to_meters(window.display_unit) if tool == "move" else 1.0
        suffix = {"move": f" {window.display_unit}", "rotate": "°", "scale": " %"}[tool]
        what = "the selected part" if parts else "the selected objects"
        if values is None:
            tip = ("The pivot is being placed. Use its handles" if window.pivot_tools.on else
                   "Select something first. Then its place, turn or size shows here, and you can type another one")
        elif tool == "move":
            tip = f"How far to move {what}, then Enter" if steps else f"Where {what} {'is' if parts else 'are'} in the world. Type a number, then Enter"
        elif tool == "rotate":
            tip = f"How far to turn {what}, then Enter" if steps else "How the object is turned. Type a number, then Enter"
        else:
            tip = f"200 % makes {what} twice as large this way, 50 % half as large" if steps else "The size compared to how it was made. 100 % is unchanged"
        self.loading = True
        try:
            self.name.setText(_NAMES[tool])
            self.way.setChecked(self.offset)
            self.way.setText("Offset" if steps else "Absolute")
            self.way.setEnabled(not (parts and tool != "move"))
            self.way.setToolTip("Offset: a number you type is added to how it is now. Click for Absolute" if self.offset else
                                "Offset: points, edges and polygons turn and grow from how they are now" if steps else
                                "Absolute: a number you type is the new place, turn or size. Click for Offset, "
                                "which adds to how it is now")
            for axis, field in enumerate(self.fields):
                field.setEnabled(values is not None)
                field.setDecimals(3 if tool == "move" else 2)
                limit = {"move": 1e6 / factor, "rotate": 36_000.0, "scale": 1e6}[tool]
                field.setRange(-limit, limit)
                field.setSingleStep({"move": 0.1 / factor, "rotate": 5.0, "scale": 5.0}[tool])
                field.setSuffix(suffix)
                field.setToolTip(tip)
                field.setValue(0.0 if values is None else values[axis] / factor)
        finally:
            self.loading = False
