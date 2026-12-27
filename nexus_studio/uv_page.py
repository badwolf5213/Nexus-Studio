# SPDX-License-Identifier: GPL-2.0-or-later
"""The UV / Materials tab: Material, UVW Map, Unwrap UVW and Extras, in the order of the work."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (
    QComboBox, QFormLayout, QGridLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QListView, QVBoxLayout, QWidget,
)

from .operations import OperationRequest
from .panel_widgets import CollapsibleSection
from .uv_layouts import MAP_NAME, refusal
from .uv_pictures import with_picture
from .light_tools import PaintLightPanel
from .uv_tools import AoPanel, UnwrapPanel, _button, _column
from .uvw_tools import UvwMapPanel

_TILE = 56
_FABRICS = (("Cotton Weave", "cotton", "#c8c0b2"), ("Denim", "denim", "#41678f"), ("Canvas", "canvas", "#b19a6d"),
            ("Silk", "silk", "#c9a7b4"), ("Wool", "wool", "#77736b"), ("Linen", "linen", "#b9ad8d"))
MAP_NOTE = ("The views show diffuse pictures only. OBJ/MTL imports and exports all five roles. "
            "COLLADA and the OpenSim upload take the diffuse picture; the others stay in your project.")


def selected_polygons(scene, obj) -> list:
    """The selected polygons of this object at the Polygon level."""
    if obj is None or scene.selection_mode != "face" or scene.component_object_id != obj.id:
        return []
    return sorted(set(scene.selected_face_indices))


class MaterialTiles(QListWidget):
    """Every material of the project as a small picture. A click puts it on what is selected."""

    def __init__(self, window):
        super().__init__()
        self.window, self._icons = window, {}
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setMovement(QListView.Movement.Static)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setIconSize(QSize(_TILE, _TILE))
        self.setGridSize(QSize(_TILE + 14, _TILE + 26))
        self.setWordWrap(False)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.itemClicked.connect(self._clicked)

    def _icon(self, material) -> QIcon:
        asset_id = material.texture_maps.get("diffuse")
        payload = self.window._project_assets.get(asset_id) if asset_id else None
        key = asset_id if payload else None, material.diffuse_color
        icon = self._icons.get(key)
        if icon is None:
            tile = QPixmap(_TILE, _TILE)
            tile.fill(QColor.fromRgbF(*material.diffuse_color[:3]))
            image = QImage.fromData(payload) if payload else QImage()
            if not image.isNull():
                painter = QPainter(tile)
                painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Multiply)
                painter.drawImage(0, 0, image.scaled(_TILE, _TILE, Qt.AspectRatioMode.IgnoreAspectRatio,
                                                     Qt.TransformationMode.SmoothTransformation))
                painter.end()
            icon = self._icons[key] = QIcon(tile)
            icon.addPixmap(tile, QIcon.Mode.Selected)  # its true colors, chosen or not
        return icon

    def refresh(self):
        """Follow the project, and mark the chosen material."""
        materials = self.window.scene.materials
        current = self.window.material_select.currentData()
        wanted = [(None, "None"), *((material.id, material.name) for material in materials.values())]
        if [(self.item(row).data(Qt.ItemDataRole.UserRole), self.item(row).text()) for row in range(self.count())] != wanted:
            self.clear()
            for material_id, name in wanted:
                item = QListWidgetItem(name)
                item.setData(Qt.ItemDataRole.UserRole, material_id)
                item.setToolTip("Take the material off" if material_id is None else
                                f"{name}\nClick to put it on the selected polygons, or on the whole model")
                self.addItem(item)
        for row in range(self.count()):
            item = self.item(row)
            material = materials.get(item.data(Qt.ItemDataRole.UserRole))
            if material is not None:
                item.setIcon(self._icon(material))
            elif item.icon().isNull():
                item.setIcon(self._empty())
            if item.data(Qt.ItemDataRole.UserRole) == current:
                self.setCurrentItem(item)
        used = {(material.texture_maps.get("diffuse"), material.diffuse_color) for material in materials.values()}
        self._icons = {key: icon for key, icon in self._icons.items() if key in used or key[0] is None}
        self._fit()

    def _fit(self):
        """One row of pictures if they fit, else two; more are reached by scrolling."""
        across = max(1, (self.width() - 24) // self.gridSize().width())
        height = (1 if self.count() <= across else 2) * self.gridSize().height() + 8
        if self.height() != height:
            self.setFixedHeight(height)

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        self._fit()

    @staticmethod
    def _empty() -> QIcon:
        tile = QPixmap(_TILE, _TILE)
        tile.fill(QColor("#2a3740"))
        painter = QPainter(tile)
        painter.setPen(QColor("#93a4ad"))
        painter.drawLine(8, _TILE - 8, _TILE - 8, 8)
        painter.end()
        return QIcon(tile)

    def _clicked(self, item):
        self.put(item.data(Qt.ItemDataRole.UserRole))

    def put(self, material_id):
        """Choose a material and put it on the selected polygons, or on the whole model."""
        window = self.window
        window.material_select.setCurrentIndex(max(0, window.material_select.findData(material_id)))
        obj = window.active_object()
        if obj is None or obj.group is not None:
            window.statusBar().showMessage("Select a model first, then click a material to put it on", 6000)
            return
        if not window._ensure_editable():
            self.refresh()
            return
        chosen = selected_polygons(window.scene, obj)
        requests = []
        if not chosen:
            requests.append(OperationRequest("assign_material", {"object_id": obj.id, "material_id": material_id}))
        if chosen or any(obj.mesh.face_material_ids):
            requests.append(OperationRequest("assign_face_material", {
                "object_id": obj.id, "face_indices": chosen or list(range(len(obj.mesh.faces))), "material_id": material_id if chosen else None}))
        material = window.scene.materials.get(material_id)
        if material is not None and material.texture_maps and not obj.mesh.uv_maps and refusal(obj) is None:
            requests.append(OperationRequest("set_uv_layout", {  # without one, the picture would not show
                "object_id": obj.id, "map_name": MAP_NAME, "uv_faces": with_picture(obj.mesh, list(range(len(obj.mesh.faces))))}))
        try:
            window.engine.execute_batch(requests)
        except (ValueError, KeyError, IndexError) as exc:
            window.report_error(str(exc))
            return
        window.mark_dirty()
        window.refresh_scene()
        window.material_select.setCurrentIndex(max(0, window.material_select.findData(material_id)))
        name = material.name if material else "No material"
        window.statusBar().showMessage(
            f"{name}: on {len(chosen):,} polygon{'' if len(chosen) == 1 else 's'}" if chosen else f"{name}: on {obj.name}", 5000)


def _buttons(layout, columns, *entries):
    """Rows of buttons from (label, tip, action)."""
    grid = QGridLayout()
    made = []
    for index, (label, tip, action) in enumerate(entries):
        made.append(_button(label, tip, action))
        grid.addWidget(made[-1], index // columns, index % columns)
    layout.addLayout(grid)
    return made


def _material_box(window) -> QWidget:
    box = QWidget()
    layout = _column(box)
    window.put_picture_button = _button(
        "Put Picture on Object…", "Choose a picture file. It goes on the whole model, or only on the selected polygons.\n"
        "Repeat with other polygons for more pictures on one object", window.put_picture)
    layout.addWidget(window.put_picture_button)
    window.material_color_swatch = QLabel("No material selected")
    window.material_color_swatch.setMinimumHeight(24)
    window.material_color_swatch.setAlignment(Qt.AlignmentFlag.AlignCenter)
    window.material_select = QComboBox()
    window.material_select.setToolTip("The material the buttons below work on")
    window.material_tiles = MaterialTiles(window)
    layout.addWidget(window.material_tiles)
    layout.addWidget(window.material_color_swatch)
    _buttons(layout, 1, ("Diffuse Color…", "Change the color of the chosen material. A white one shows its picture unchanged",
                         window.choose_diffuse_color))

    more = QWidget()
    inner = _column(more)
    inner.addWidget(window.material_select)
    window.material_select.currentIndexChanged.connect(window._material_picker_changed)
    window.material_name = QLineEdit("Material")
    window.material_name.setPlaceholderText("Material name")
    window.material_name.setToolTip("The name for the next new material")
    inner.addWidget(window.material_name)
    _buttons(inner, 1,
             ("New Material", "Make a plain material with this name and put it on the object", window.create_assign_material),
             ("Assign to Object", "Put the chosen material on the object. Polygons with their own material keep it",
              window.assign_selected_material),
             ("Assign to Selected Polygons", "Put the chosen material on the selected polygons only",
              window.assign_material_to_selected_faces),
             ("Polygons Follow Object", "The selected polygons take the material of the object again", window.reset_selected_face_material),
             ("Select Objects Using Material", "Select every object that wears the chosen material", window.select_objects_using_material),
             ("Select Polygons Using Material", "Select every polygon of this object that wears the chosen material",
              window.select_faces_using_material))
    window.material_map_role = QComboBox()
    for label, role in (("Diffuse", "diffuse"), ("Bump", "bump"), ("Normal", "normal"), ("Specular", "specular"), ("Alpha", "alpha")):
        window.material_map_role.addItem(label, role)
    window.material_map_role.setToolTip("Which picture of the material: Diffuse is the one you see")
    window.material_map_role.currentIndexChanged.connect(window._refresh_diffuse_texture_status)
    inner.addWidget(window.material_map_role)
    _buttons(inner, 2, ("Load Map…", "Choose a picture file for this map of the material", window.load_material_map),
             ("Remove Map", "Take this picture out of the material", window.clear_material_map))
    window.diffuse_texture_status = QLabel()
    window.diffuse_texture_status.setWordWrap(True)
    window.diffuse_texture_status.setToolTip(MAP_NOTE)
    inner.addWidget(window.diffuse_texture_status)
    layout.addWidget(CollapsibleSection("More Material Tools", more))
    return box


def _unwrap_box(window) -> QWidget:
    box = QWidget()
    layout = _column(box)
    editor = _button("Open UV Editor…", "Opens a window of its own, with everything to unwrap the model and to move,\n"
                     "turn and size its pieces. You can put it on another screen", window.open_uv_editor)
    editor.setMinimumHeight(34)
    layout.addWidget(editor)
    return box


def unwrap_sections(window) -> list:
    """The boxes that start the side of the UV Editor window: (title, content, open)."""
    unwrap = QWidget()
    _column(unwrap).addWidget(UnwrapPanel(window.uv_tools))
    more = QWidget()
    inner = _column(more)
    window.uv_info = QLabel()
    window.uv_info.setWordWrap(True)
    inner.addWidget(window.uv_info)
    form = QFormLayout()
    window.uv_map_select = QComboBox()
    window.uv_map_select.setToolTip("A model can keep several UV maps. This one is shown and exported")
    window.uv_map_select.currentIndexChanged.connect(window.set_active_uv_map_from_ui)
    form.addRow("Map", window.uv_map_select)
    window.uv_scale = [window._number(1.0, -100_000.0, 100_000.0) for _ in range(2)]
    window.uv_rotation = window._number(0.0)
    window.uv_offset = [window._number(0.0) for _ in range(2)]
    form.addRow("Scale", window._number_pair(window.uv_scale))
    form.addRow("Rotation (°)", window.uv_rotation)
    form.addRow("Offset", window._number_pair(window.uv_offset))
    window.new_uv_map = _button("New Map", "Keep the UV map as it is, and go on with a copy", window.copy_uv_map)
    inner.addWidget(window.new_uv_map)
    inner.addLayout(form)
    _buttons(inner, 1, ("Apply to Whole Map", "Scale, turn and shift the whole UV map by these numbers", window.apply_uv_transform),
             ("Apply to Selected Polygons", "Scale, turn and shift only the selected polygons in the UV map",
              window.apply_selected_uv_transform))
    return [("Unwrap", unwrap, True), ("Maps and Exact Numbers", more, False)]


def _extras_box(window) -> QWidget:
    box = QWidget()
    layout = _column(box)
    layout.addWidget(AoPanel(window.uv_tools))
    layout.addWidget(QLabel("Fabric"))
    window.fabric_preset = QComboBox()
    for label, key, color in _FABRICS:
        window.fabric_preset.addItem(label, (key, color))
    layout.addWidget(window.fabric_preset)
    _buttons(layout, 1, ("Make Fabric", "Make a repeating woven picture and put it on the selected object", window.create_assign_fabric))
    return box


def build(window, title: str) -> QWidget:
    page = QWidget()
    layout = QVBoxLayout(page)
    layout.addWidget(QLabel(title))
    for name, content, opened in (("Material", _material_box(window), True), ("UVW Map", UvwMapPanel(window.uvw_tools), True),
                                  ("Unwrap UVW", _unwrap_box(window), True),
                                  ("Paint Light", PaintLightPanel(window), False), ("Extras", _extras_box(window), False)):
        layout.addWidget(CollapsibleSection(name, content, expanded=opened))
    layout.addStretch(1)
    return page
