# SPDX-License-Identifier: GPL-2.0-or-later
"""The checker pattern of the UV Editor. It shows on the model too, but is never saved or exported.

Even squares mean the picture lies well; long or bent ones show where it is stretched, and letters
that read backwards show where it is mirrored.
"""

from __future__ import annotations

import copy
from functools import lru_cache

from PySide6.QtCore import QBuffer, QIODevice, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter

CHECKER = "nexus:checker"
_MATERIAL = "00000000-0000-4000-8000-000000c4ec4e"
_CELLS, _SIZE = 8, 1024


@lru_cache(maxsize=1)
def checker_picture() -> bytes:
    image = QImage(_SIZE, _SIZE, QImage.Format.Format_RGB888)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    font, cell = QFont("Arial"), _SIZE / _CELLS
    font.setPixelSize(44)
    font.setBold(True)
    painter.setFont(font)
    for row in range(_CELLS):
        for column in range(_CELLS):
            place = QRectF(column * cell, row * cell, cell, cell)
            light = (row + column) % 2 == 0
            painter.fillRect(place, QColor.fromHsv((row * _CELLS + column) * 5 % 360, 40 if light else 110, 235 if light else 120))
            painter.setPen(QColor("#39444c" if light else "#e8eef0"))
            painter.drawText(place, Qt.AlignmentFlag.AlignCenter, f"{'ABCDEFGH'[column]}{_CELLS - row}")
    painter.end()
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(buffer.data())


class CheckerView:
    """Lends the checker to the model that is open in the UV Editor, for the 3D views only."""

    def __init__(self, window):
        self.window, self._known = window, None

    @property
    def on(self) -> bool:
        window = self.window
        return (hasattr(window, "uv_window") and not window.uv_window.isHidden() and window.uv_show_diffuse.isChecked()
                and window.uv_map_role.currentData() == "checker")

    def shown_scene(self, scene):
        """The open scene is never changed; only a shallow copy is."""
        obj = scene.objects.get(scene.active_object_id) if self.on else None
        if obj is None or obj.group is not None or not obj.mesh.uv_maps:
            return scene
        from .scene import Material
        known = self._known
        if known is None or known[0] is not obj.mesh:
            mesh = copy.copy(obj.mesh)
            mesh.face_material_ids = []
            known = self._known = obj.mesh, mesh
        other, shown = copy.copy(obj), copy.copy(scene)
        other.mesh, other.material_id = known[1], _MATERIAL
        shown.objects = {item: other if item == obj.id else value for item, value in scene.objects.items()}
        shown.materials = {**scene.materials, _MATERIAL: Material(
            id=_MATERIAL, name="Checker", diffuse_color=(1.0, 1.0, 1.0, 1.0), texture_maps={"diffuse": CHECKER})}
        return shown
