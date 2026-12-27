# SPDX-License-Identifier: GPL-2.0-or-later
"""The column on the right, laid out like the command panel of 3ds Max.

Command, Nexus and Nyx are the tabs at its bottom. Command has a row of icons for its pages, and the
Modify page only shows the boxes that fit what is selected.
"""

from __future__ import annotations

from PySide6.QtCore import QRect, QSignalBlocker, QSize
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QGridLayout, QHBoxLayout, QLabel, QPushButton, QStyle, QStyleOptionTab, QStylePainter,
    QTabBar, QTabWidget, QVBoxLayout, QWidget,
)

from .panel_widgets import CollapsibleSection
from .viewport import GRID_SQUARES

PAGES = {  # name -> (icon, tip)
    "Create": ("page_create", "Make new shapes, lines, walls, roofs and stairs"),
    "Modify": ("page_modify", "Change what is selected"),
    "UV / Materials": ("page_uv", "Colors, pictures and how they lie on the model"),
    "Hierarchy": ("page_hierarchy", "Pivots, groups, and objects that move together"),
    "Motion": ("page_motion", "Animation"),
    "Display": ("page_display", "Hide, freeze, and what the views show"),
    "Utilities": ("page_utilities", "Import, export, checking models and selection sets"),
    "Avatar": ("page_avatar", "Skeletons, weights and clothing for avatars"),
}
_ICON = 20


class _IconBar(QTabBar):
    """Tabs that show only their icon. They keep their names for tooltips and for the rest of the program."""

    def tabSizeHint(self, _index: int) -> QSize:  # noqa: N802
        return QSize(26, 32)

    def minimumTabSizeHint(self, index: int) -> QSize:  # noqa: N802
        return self.tabSizeHint(index)

    def paintEvent(self, _event):  # noqa: N802
        painter = QStylePainter(self)
        for index in range(self.count()):
            option = QStyleOptionTab()
            self.initStyleOption(option, index)
            option.text, option.icon = "", QIcon()
            painter.drawControl(QStyle.ControlElement.CE_TabBarTabShape, option)
            place = QRect(0, 0, _ICON, _ICON)
            place.moveCenter(self.tabRect(index).center())
            self.tabIcon(index).paint(painter, place, state=QIcon.State.On if index == self.currentIndex() else QIcon.State.Off)


class IconTabs(QTabWidget):
    def __init__(self):
        super().__init__()
        bar = _IconBar()
        bar.setExpanding(True)
        bar.setUsesScrollButtons(False)
        self.setTabBar(bar)
        self.setTabPosition(QTabWidget.TabPosition.North)

    def add(self, page: QWidget, name: str):
        self.setTabToolTip(self.addTab(page, name), f"{name}\n{PAGES[name][1]}")

    def show_icons(self, make_icon):
        """``make_icon(name)`` draws one in the colors of the current look."""
        for index in range(self.count()):
            self.setTabIcon(index, make_icon(PAGES[self.tabText(index)][0]))


def button(label: str, tip: str, action) -> QPushButton:
    made = QPushButton(label)
    made.setToolTip(tip)
    made.clicked.connect(lambda _checked=False: action())
    return made


def plain(*parts) -> QWidget:
    """Widgets and layouts below each other, for the inside of a box."""
    holder = QWidget()
    layout = QVBoxLayout(holder)
    layout.setContentsMargins(0, 0, 0, 0)
    for part in parts:
        (layout.addWidget if isinstance(part, QWidget) else layout.addLayout)(part)
    return holder


def pairs(*widgets) -> QGridLayout:
    """Two beside each other."""
    grid = QGridLayout()
    for index, made in enumerate(widgets):
        grid.addWidget(made, index // 2, index % 2)
    return grid


class ObjectTypes(QWidget):
    """Geometry, Shapes or Lights, a list with kinds of them, and the buttons of the chosen kind."""

    def __init__(self, kinds):
        """``kinds``: [(Geometry, Shapes or Lights, name in the list, the box with its buttons)]."""
        super().__init__()
        self.kinds, self.families = kinds, {}
        self.for_shapes = []  # boxes further down that do nothing for lights
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        row, group = QHBoxLayout(), QButtonGroup(self)
        for family, tip in (("Geometry", "Solid shapes, buildings, 3D text and Boolean"),
                            ("Shapes", "Lines and curves, to turn into models later"),
                            ("Lights", "Lamps for the views, and to paint their glow onto a model")):
            made = button(family, tip, lambda chosen=family: self.show_family(chosen))
            made.setCheckable(True)
            group.addButton(made)
            self.families[family] = made
            row.addWidget(made)
        layout.addLayout(row)
        self.list = QComboBox()
        self.list.setToolTip("Which kind of buttons to show below")
        self.list.currentIndexChanged.connect(lambda _index: self._show())
        layout.addWidget(self.list)
        content = plain(*(box for _family, _name, box in kinds))
        layout.addWidget(CollapsibleSection("Object Type", content, expanded=True))
        self.show_family("Geometry")

    def show_family(self, family: str):
        self.families[family].setChecked(True)
        blocker = QSignalBlocker(self.list)
        self.list.clear()
        for number, (belongs, name, _box) in enumerate(self.kinds):
            if belongs == family:
                self.list.addItem(name, number)
        del blocker
        self._show()

    def show_kind(self, name: str):
        self.show_family(next(family for family, own, _box in self.kinds if own == name))
        self.list.setCurrentIndex(self.list.findText(name))

    def _show(self):
        for number, (_family, _name, box) in enumerate(self.kinds):
            box.setVisible(number == self.list.currentData())
        lights = self.families["Lights"].isChecked()
        for box in self.for_shapes:
            box.setVisible(not lights)


def display_page(window, page: QWidget, layout: QVBoxLayout) -> QWidget:
    """Hide, Freeze and Display Properties, in the order of 3ds Max."""
    layers = window.layer_panel
    layout.addWidget(CollapsibleSection("Hide", plain(pairs(
        button("Hide Selected", "Take the selected objects out of sight", lambda: window.set_selected_hidden(True)),
        button("Hide Unselected", "Only the selected objects stay in sight", window.isolate_selected_objects),
        button("Unhide All", "Show every hidden object and layer again", lambda: window._run("unhide_all", {})))), expanded=True))
    layout.addWidget(CollapsibleSection("Freeze", plain(pairs(
        button("Freeze Selected", "Keep the selected objects in sight, but not to be selected or changed", layers.freeze_selected),
        button("Freeze Unselected", "Freeze everything except the selected objects", layers.freeze_unselected),
        button("Unfreeze All", "Make every frozen object selectable again", layers.unfreeze_all))), expanded=True))
    window.display_boxes = plain()
    layout.addWidget(CollapsibleSection("Display Properties", window.display_boxes, expanded=True))
    layout.addStretch(1)
    return page


def fill_display_boxes(window):
    """A check box for every switch of the Display menu. They always show the same."""
    window.display_switches = []
    for action, tip in ((window.grid_display_action, "The lines on the ground (G)"),
                        (window.edged_faces_action, "The edges of the model on top of its surface (F4)"),
                        (window.xray_action, "See through the models, and click points and edges at the back (Alt+X)"),
                        (window.overlay_display_action, "The marks on what is selected"),
                        (window.pictures_display_action, "The pictures you model after"),
                        (window.gray_frozen_action, "Frozen objects lose their colors"),
                        (window.scene_lights_action, "The views use the lights you placed. Off: the usual even light")):
        box = QCheckBox(action.text())
        box.setToolTip(tip)
        box.setChecked(action.isChecked())
        box.toggled.connect(action.setChecked)
        action.toggled.connect(box.setChecked)
        window.display_switches.append((box, action))
        window.display_boxes.layout().addWidget(box)
        if action is window.grid_display_action:
            window.grid_square = QComboBox()
            for meters in GRID_SQUARES:
                window.grid_square.addItem(f"{meters:g} m" if meters >= 1.0 else f"{100.0 * meters:g} cm", meters)
            window.grid_square.setToolTip("How large one square of the grid is, in every view. Every tenth line is brighter")
            window.grid_square.activated.connect(lambda _index: window.set_grid_square(window.grid_square.currentData()))
            row = QHBoxLayout()
            row.addWidget(QLabel("Grid Square"))
            row.addWidget(window.grid_square, 1)
            window.display_boxes.layout().addLayout(row)
    sync_display_boxes(window)


def sync_display_boxes(window):
    """Another view became the active one: show its settings, without switching anything."""
    for box, action in getattr(window, "display_switches", ()):
        blocker = QSignalBlocker(box)
        box.setChecked(action.isChecked())
        del blocker
    if hasattr(window, "grid_square"):
        window.grid_square.setCurrentIndex(window.grid_square.findData(window._active_view().grid_square))


class ModifyBoxes:
    """Shows only the boxes of the Modify page that fit the selection, like 3ds Max."""

    TITLES = {"vertex": "Edit Vertices", "edge": "Edit Edges", "face": "Edit Polygons"}

    def __init__(self, window, note, boxes: dict[str, CollapsibleSection]):
        self.window, self.note, self.boxes = window, note, boxes

    def refresh(self):
        window, scene = self.window, self.window.scene
        obj, level = scene.objects.get(scene.active_object_id), scene.selection_mode
        light = obj is not None and obj.light is not None
        there = obj is not None and not obj.group and not light
        line = there and obj.spline is not None
        mesh = there and not line and bool(obj.mesh.faces)
        shown = {"light": light and level == "object", "shape": there and obj.shape is not None and level == "object", "line": line,
                 "modifier": there and window.modifier_actions.chosen() is not None,
                 "selection": mesh, "soft": mesh and level != "object", "part": mesh and level in self.TITLES,
                 "geometry": there and not line, "smoothing": mesh and level in ("object", "face"),
                 "transform": obj is not None and level == "object", "object": obj is not None and level == "object"}
        self.note.setVisible(obj is None)
        window.modifier_type.setEnabled(there)
        window.poly_panel.select.setVisible(level != "object")
        for name, box in self.boxes.items():
            box.setVisible(bool(shown[name]))
        if level in self.TITLES:
            self.boxes["part"].toggle.setText("Edit Borders" if window._whole_part == "border" else
                                              "Edit Elements" if window._whole_part == "element" else self.TITLES[level])
            for part, holder in window.number_boxes.items():
                holder.setVisible(level in part)
        own = window._whole_part or level
        for name, made in window.level_buttons.items():
            made.setChecked(name == own)
