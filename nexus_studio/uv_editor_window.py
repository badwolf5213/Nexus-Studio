# SPDX-License-Identifier: GPL-2.0-or-later
"""The UV Editor, a window of its own laid out like the Edit UVWs window of 3ds Max.

Tools and the picture are above the map, Vertex, Edge, Polygon and Element below it, and the boxes
with everything else beside it.
"""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import QByteArray, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDoubleSpinBox, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea,
    QSizePolicy, QVBoxLayout, QWidget,
)

from . import uv_edit
from .panel_widgets import CollapsibleSection
from .uv_editor_canvas import UVEditorCanvas
from .uv_page import unwrap_sections
from .uv_tools import _button, _column

_TOOLS = (("Freeform", "freeform", "All in one frame: drag inside it to move, a square to resize, a round knob to turn.\n"
           "Hold Ctrl at a square to stretch it"),
          ("Move", "move", "Drag the selection, or one arrow to move it straight"),
          ("Rotate", "rotate", "Drag the ring, or the selection, to turn it"),
          ("Scale", "scale", "Drag the middle to resize evenly, or one arm to stretch"))
_HELP = {"freeform": "Drag inside the frame to move, a square to resize, a round knob to turn",
         "move": "Drag the selection, or one arrow to move it straight", "rotate": "Drag the ring to turn the selection",
         "scale": "Drag the middle to resize evenly, or one arm to stretch",
         "stitch": "Click an orange edge to join the two pieces that share it"}


_PLACE = "standalone/uv_window_geometry"


class UvEditorWindow(QWidget):
    """Stays in front of Nexus, and can be made larger, put away or moved to another screen."""

    shown = Signal()  # opened or closed

    def __init__(self, window):
        super().__init__(window, Qt.WindowType.Window | Qt.WindowType.WindowMinMaxButtonsHint | Qt.WindowType.WindowCloseButtonHint)
        self.window_, self._placed = window, False
        self.setWindowTitle("UV Editor")
        self.setWindowIcon(window.windowIcon())
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        rows = QVBoxLayout(self)
        rows.setContentsMargins(0, 0, 0, 0)
        self.panel = UvEditorPanel(window)
        rows.addWidget(self.panel)
        for key, action in (("Ctrl+Z", window.undo), ("Ctrl+Shift+Z", window.redo), ("Ctrl+Y", window.redo),
                            ("Ctrl+S", window.save_project)):  # keys of the main window do not reach this one
            QShortcut(QKeySequence(key), self).activated.connect(action)
        self.toggle = QAction("UV Editor", window)
        self.toggle.setCheckable(True)
        self.toggle.triggered.connect(lambda on: window.open_uv_editor() if on else self.close())

    def open(self):
        if not self._placed:
            self._placed = True
            saved = self.window_.settings.value(_PLACE)
            if not (isinstance(saved, QByteArray) and saved and self.restoreGeometry(saved)):
                self.start_place()
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()

    def start_place(self):
        """Large enough to work in, in the middle of Nexus."""
        screen = self.window_.screen().availableGeometry()
        self.resize(min(1150, screen.width() * 9 // 10), min(820, screen.height() * 8 // 10))
        frame = self.frameGeometry()
        frame.moveCenter(self.window_.frameGeometry().center())
        self.move(max(screen.left(), min(frame.left(), screen.right() - frame.width())),
                  max(screen.top() + 30, min(frame.top(), screen.bottom() - frame.height())))

    def forget_place(self):
        self.window_.settings.remove(_PLACE)
        self._placed = False
        self.close()

    def save_place(self):
        if self._placed:
            self.window_.settings.setValue(_PLACE, self.saveGeometry())

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        self._told()

    def hideEvent(self, event):  # noqa: N802
        super().hideEvent(event)
        self.save_place()
        self._told()

    def _told(self):
        self.toggle.setChecked(not self.isHidden())
        self.shown.emit()


class UvEditorPanel(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.canvas = window.uv_canvas = UVEditorCanvas(window)
        self.canvas.panel = self
        self.tools, self.levels = {}, {}
        rows = QVBoxLayout(self)
        rows.setContentsMargins(4, 4, 4, 4)
        rows.addLayout(self._top())
        middle = QHBoxLayout()
        middle.addWidget(self.canvas, 1)
        middle.addWidget(self._side())
        rows.addLayout(middle, 1)
        rows.addLayout(self._bottom())
        window.uv_tool_buttons = self.tools
        for made in self.findChildren(QPushButton):  # on a small screen they shrink to their words
            made.setMinimumWidth(made.fontMetrics().horizontalAdvance(made.text()) + 30)
        for made in self.places:
            made.setMinimumWidth(84)
        self.side.setFixedWidth(self.side.widget().sizeHint().width() + self.side.verticalScrollBar().sizeHint().width() + 24)
        self.tools["freeform"].setChecked(True)
        self.levels["polygon"].setChecked(True)
        self.refresh()

    @staticmethod
    def _choice(label, tip, action):
        made = _button(label, tip, action)
        made.setCheckable(True)
        return made

    # -- the rows of buttons ------------------------------------------------------

    def _top(self):
        window, row = self.window, QHBoxLayout()
        self.tool_group = group = QButtonGroup(self)
        for label, name, tip in _TOOLS:
            self.tools[name] = self._choice(label, tip, lambda chosen=name: window.set_uv_editor_tool(chosen))
            group.addButton(self.tools[name])
            row.addWidget(self.tools[name])
        self.mirrors = [_button("Mirror ↔", "Mirror the selection left to right", lambda: self.transform(scale=(-1.0, 1.0))),
                        _button("Mirror ↕", "Mirror the selection top to bottom", lambda: self.transform(scale=(1.0, -1.0)))]
        for made in self.mirrors:
            row.addWidget(made)
        window.uv_transform_status = QLabel(_HELP["freeform"])
        window.uv_transform_status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)  # gives way first
        row.addWidget(window.uv_transform_status, 1)
        window.uv_show_diffuse = QCheckBox("Show Picture")
        window.uv_show_diffuse.setChecked(True)
        window.uv_show_diffuse.setToolTip("Show the picture behind the map")
        window.uv_map_role = QComboBox()
        for label, role in (("Diffuse", "diffuse"), ("Bump", "bump"), ("Normal", "normal"), ("Specular", "specular"),
                            ("Alpha", "alpha"), ("AO Map", "ao"), ("Checker", "checker")):
            window.uv_map_role.addItem(label, role)
        window.uv_map_role.setToolTip("Which picture to show. Checker is a test pattern that shows on the model, too:\n"
                                      "even squares are good, long or bent ones are stretched")
        window.uv_show_diffuse.toggled.connect(window.set_uv_diffuse_preview)
        window.uv_map_role.currentIndexChanged.connect(window._sync_uv_map_role)
        row.addWidget(window.uv_show_diffuse)
        row.addWidget(window.uv_map_role)
        return row

    def _bottom(self):
        window, row, group = self.window, QHBoxLayout(), QButtonGroup(self)
        for label, name, tip in (("Vertex", "vertex", "Select points of the map"), ("Edge", "edge", "Select edges of the map"),
                                 ("Polygon", "polygon", "Select polygons. They are selected on the model, too")):
            self.levels[name] = self._choice(label, tip + ".\nDrag beside the map for a rectangle. Ctrl adds, Alt takes away",
                                             lambda chosen=name: self.set_level(chosen))
            group.addButton(self.levels[name])
            row.addWidget(self.levels[name])
        self.element = self._choice("Element", "A click takes the whole piece", lambda: self.set_element(self.element.isChecked()))
        row.addWidget(self.element)
        window.uv_select_all_button = _button("Select All", "Select everything in the map", self.canvas.select_all_uv_faces)
        window.uv_clear_selection_button = _button("Clear", "Select nothing", self.canvas.clear_uv_selection)
        row.addWidget(window.uv_select_all_button)
        row.addWidget(window.uv_clear_selection_button)
        row.addStretch(1)
        self.places = []
        for axis, tip in enumerate(("How far right the middle of the selection is: 0 is left, 1 is right",
                                    "How far up the middle of the selection is: 0 is the bottom, 1 is the top")):
            made = QDoubleSpinBox()
            made.setRange(-100_000.0, 100_000.0)
            made.setDecimals(4)
            made.setSingleStep(0.01)
            made.setKeyboardTracking(False)
            made.setToolTip(tip)
            made.setPrefix("UV"[axis] + " ")
            made.valueChanged.connect(lambda value, axis=axis: self._typed(axis, value))
            self.places.append(made)
            row.addWidget(made)
        row.addWidget(_button("Show Selected", "Zoom to the selection, or to the whole map", self.canvas.show_selected))
        row.addWidget(_button("Show All", "Back to the whole square", self.canvas.reset_view))
        return row

    # -- the boxes ------------------------------------------------------------------

    def _side(self):
        holder = QWidget()
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(0, 0, 4, 0)
        self.selected_only = []  # these need a selection
        self.across = _button("Align Horizontally", "Put the selected points on one level line", lambda: self.align(1))
        self.upright = _button("Align Vertically", "Put the selected points on one upright line", lambda: self.align(0))
        self.to_edge = _button("Align to Edge", "Turn the piece until the selected edge is level or upright", self.align_to_edge)
        self.turns = [_button("Turn 90° ↺", "Turn the selection a quarter to the left", lambda: self.transform(degrees=90.0)),
                      _button("Turn 90° ↻", "Turn the selection a quarter to the right", lambda: self.transform(degrees=-90.0))]
        self.straight = _button("Straighten Selection", "Turn the selected polygons into neat rows and columns.\n"
                                "They need four corners each", self.straighten)
        self.relax = _button("Relax", "Take the stretch out of the selected polygons, or of everything. Click again for more",
                             lambda: self.window.uv_tools.relax())
        self.stitch = self._choice("Stitch", "Click an orange edge in the map, and the smaller piece jumps to the other one",
                                   lambda: self.window.set_uv_editor_tool("stitch"))
        self.tools["stitch"] = self.stitch
        self.tool_group.addButton(self.stitch)
        self.break_off = _button("Break", "Cut the selection loose from the rest, so it can be dragged away", self.break_selection)
        self.weld = _button("Weld Selected", "Join selected points that belong together on the model. They meet halfway", self.weld_selected)
        self.pack = _button("Pack", "Lay the pieces neatly beside each other in the square.\n"
                            "Works on the pieces you selected, or on all of them", self.pack_pieces)
        self.rescale = _button("Rescale Elements", "Make the picture equally sharp on every piece.\n"
                               "Works on the pieces you selected, or on all of them. Click Pack afterwards", self.rescale_pieces)
        window = self.window
        window.uv_padding = window._number(0.02, 0.0, 0.25)
        window.uv_padding.setSingleStep(0.005)
        window.uv_padding.setToolTip("Empty space around every piece, so colors do not bleed into each other")
        window.uv_allow_rotation = QCheckBox("Rotate")
        window.uv_allow_rotation.setChecked(True)
        window.uv_allow_rotation.setToolTip("Pack may turn pieces a quarter when they fit better")
        self.selected_only += [self.across, self.upright, *self.turns, self.break_off, self.weld, *self.mirrors]
        for title, content, opened in unwrap_sections(self.window):
            layout.addWidget(CollapsibleSection(title, content, expanded=opened))
        for title, made in (("Quick Transform", (self.across, self.upright, self.to_edge, tuple(self.turns))),
                            ("Reshape Elements", (self.straight, self.relax)), ("Stitch and Weld", (self.stitch, self.weld)),
                            ("Explode", (self.break_off,)),
                            ("Arrange Elements", (self.pack, self.rescale, (QLabel("Padding"), window.uv_padding),
                                                  window.uv_allow_rotation))):
            box = QWidget()
            grid = QGridLayout()
            _column(box).addLayout(grid)
            for index, item in enumerate(made):
                if isinstance(item, tuple):
                    for column, part in enumerate(item):
                        grid.addWidget(part, index, column)
                else:
                    grid.addWidget(item, index, 0, 1, 2)
            layout.addWidget(CollapsibleSection(title, box, expanded=True))
        layout.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(holder)
        self.side = scroll
        return scroll

    # -- what the buttons do -----------------------------------------------------------

    def set_level(self, level: str):
        self.canvas.set_level(level)
        self.window.set_uv_editor_tool(self.canvas.tool)

    def set_element(self, wanted: bool):
        canvas = self.canvas
        canvas.element = bool(wanted)
        layout = canvas.layout_now()
        if wanted and layout is not None and canvas.chosen():
            canvas.choose(layout.whole_pieces(canvas.level, canvas.chosen()))

    def _do(self, made) -> bool:
        """Run ``made(layout)``, which gives new spots, and keep them. Reasons why not are told."""
        layout = self.canvas.layout_now()
        if layout is None:
            self.window.report_error("This model has no UV map yet. Click a button in UVW Map, or Auto Unwrap.")
            return False
        try:
            spots, *more = made(layout)
        except uv_edit.UvEditError as exc:
            self.window.report_error(f"{exc}." if not str(exc).endswith(".") else str(exc))
            return False
        return self.canvas.keep(layout, spots, *more)

    def transform(self, **change):
        points = self.canvas.selected_points()
        if len(points):
            def made(layout):
                low, high = uv_edit.box_of(layout.spots[points])
                return (uv_edit.transformed(layout, points, (low + high) / 2.0, **change),)
            self._do(made)

    def _typed(self, axis: int, value: float):
        points, layout = self.canvas.selected_points(), self.canvas.layout_now()
        if len(points):
            low, high = uv_edit.box_of(layout.spots[points])
            offset = np.zeros(2)
            offset[axis] = value - (low[axis] + high[axis]) / 2.0
            if abs(offset[axis]) > 0.00006:  # not only the digits that do not show
                self.transform(offset=offset)

    def align(self, axis: int):
        points = self.canvas.selected_points()
        self._do(lambda layout: (uv_edit.aligned(layout, points, axis),))

    def align_to_edge(self):
        canvas = self.canvas
        self._do(lambda layout: (uv_edit.aligned_to_edges(layout, sorted({layout.edge_at[corner] for corner in canvas.marks["edge"]})),))

    def straighten(self):
        self._do(lambda layout: (uv_edit.straightened(layout, self.canvas.selected_uv_faces),))

    def break_selection(self):
        canvas = self.canvas

        def made(layout):
            edges = layout.model_edges(uv_edit.broken(layout, canvas.level, canvas.chosen()))
            return layout.spots, ("set_uv_seams", {"how": "add", "edges": edges})
        if self._do(made):
            self.window.statusBar().showMessage("Cut loose. The green lines are cuts: now drag it away", 8000)

    def weld_selected(self):
        points = self.canvas.selected_points()

        def made(layout):
            spots, closing = uv_edit.welded(layout, points)
            edges = [edge for edge in layout.model_edges(closing)]
            return (spots, ("set_uv_seams", {"how": "remove", "edges": edges})) if edges else (spots,)
        self._do(made)

    def pack_pieces(self):
        faces, window = self.canvas.selected_faces(), self.window
        if self._do(lambda layout: (uv_edit.packed(layout, faces, window.uv_padding.value(), window.uv_allow_rotation.isChecked()),)):
            self.canvas.reset_view()

    def rescale_pieces(self):
        faces = self.canvas.selected_faces()
        self._do(lambda layout: (uv_edit.rescaled(layout, faces),))

    # -- keeping up ------------------------------------------------------------------------

    def refresh(self):
        canvas = self.canvas
        if canvas.drag is not None or not hasattr(self, "side"):
            return
        obj, name, _uvs = canvas._active_uv()
        canvas._sync_selection_context(obj, name)
        layout = canvas.layout_now() if not self._hidden() else None
        points = canvas.selected_points() if layout is not None else ()
        for made in self.selected_only:
            made.setEnabled(len(points) > 0)
        self.to_edge.setEnabled(canvas.level == "edge" and len(points) > 0)
        self.straight.setEnabled(canvas.level == "polygon" and len(points) > 0)
        for made in (self.relax, self.stitch, self.pack, self.rescale):
            made.setEnabled(layout is not None)
        for level, made in self.levels.items():
            made.setChecked(level == canvas.level)
        for tool, made in self.tools.items():
            made.setChecked(tool == canvas.tool)
        middle = (0.0, 0.0)
        if len(points):
            low, high = uv_edit.box_of(layout.spots[points])
            middle = (low + high) / 2.0
        for made, value in zip(self.places, middle):
            blocker = QSignalBlocker(made)
            made.setEnabled(len(points) > 0)
            made.setValue(float(value))
            del blocker

    def _hidden(self) -> bool:
        """While the window is closed, its map is not worked out."""
        opened = getattr(self.window, "uv_window", None)
        return opened is None or opened.isHidden()


def help_for(tool: str) -> str:
    return _HELP[tool]
