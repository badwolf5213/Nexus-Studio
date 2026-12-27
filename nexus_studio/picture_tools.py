# SPDX-License-Identifier: GPL-2.0-or-later
"""Reference Pictures: put photos and drawings behind the model, and drag them into place.

The pictures always show, but they can only be touched while this tool is on, so they never get in
the way of modeling. The buttons are in the row above the views (tool_row.py).
"""

from __future__ import annotations

from array import array
from dataclasses import replace
import hashlib
import math
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QImage, QImageReader, QPainter, QPen, QPolygonF, QTransform
from PySide6.QtWidgets import QCheckBox, QDoubleSpinBox, QFileDialog, QFormLayout, QWidget

from . import work_folders
from .reference_pictures import SIDES, ReferencePicture, axes, corners, shown_in
from .shape_drawing import _START, _size
from .viewport_render import drawing_point, project_world_point

TIP = "Put a photo or drawing behind your model and build over it. It is saved with the project, but never exported"
SIZE_TIP = ("Give the picture its true size: click two spots on it, such as the front and back of a car, "
            "and type how far apart they really are")
FILTER = "Pictures (*.png *.jpg *.jpeg *.bmp *.tga *.webp *.gif *.tif *.tiff)"
_LONGEST = 2048  # pixels; enough to trace over, and quick to show
_MOST_BYTES = 64 * 1024 * 1024
_GRAB, _KNOB_AWAY, _LEVEL = 10.0, 26.0, 2.0
_COLOR, _LIT, _DARK, _TAPE = QColor("#ff9f43"), QColor("#ffe14d"), QColor("#101820"), QColor("#ffb347")


def read_picture(path) -> tuple[bytes, str, float]:
    """Return (image file, its type, width divided by height). Big photos are made smaller first."""
    path = Path(path)
    size = path.stat().st_size
    if not 1 <= size <= _MOST_BYTES:
        raise ValueError(f"The picture must not be empty or larger than {_MOST_BYTES // (1024 * 1024)} MB.")
    payload = path.read_bytes()
    buffer = QBuffer()
    buffer.setData(QByteArray(payload))
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buffer)
    reader.setDecideFormatFromContent(True)
    reader.setAutoTransform(True)  # phones store photos on their side, with a note how to turn them
    if not reader.canRead():
        raise ValueError("Nexus cannot read this picture. Save it as PNG or JPG and try again.")
    kind = bytes(reader.format()).decode("ascii", errors="ignore").casefold()
    whole = reader.size()
    smaller = whole.isValid() and max(whole.width(), whole.height()) > _LONGEST
    if smaller:
        fitted = whole.scaled(QSize(_LONGEST, _LONGEST), Qt.AspectRatioMode.KeepAspectRatio)
        reader.setScaledSize(fitted.expandedTo(QSize(1, 1)))
    turned = reader.transformation().value != 0
    image = reader.read()
    if image.isNull():
        raise ValueError(f"Nexus cannot read this picture: {reader.errorString()}")
    aspect = image.width() / image.height()
    if smaller:  # the rounded size of a long, thin picture would change its form a little
        aspect = whole.width() / whole.height()
        if reader.transformation().value & 4:  # a quarter turn, whatever else
            aspect = 1.0 / aspect
    if kind in ("png", "jpg", "jpeg") and not smaller and not turned:
        return payload, "image/png" if kind == "png" else "image/jpeg", aspect
    photo = kind in ("jpg", "jpeg", "webp") and not image.hasAlphaChannel()
    saved = QBuffer()
    saved.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(saved, "JPEG" if photo else "PNG", 92 if photo else -1):
        raise ValueError("Nexus could not prepare this picture.")
    return bytes(saved.data()), "image/jpeg" if photo else "image/png", aspect


def _dot(a, b) -> float:
    return sum(x * y for x, y in zip(a, b))


def _minus(a, b):
    return tuple(x - y for x, y in zip(a, b))


class PictureTools:
    """One per window."""

    def __init__(self, window):
        self.window = window
        self.on = False
        self.shown = True  # Display > Show Reference Pictures
        self.action = None  # the icon in the top row
        self.chosen = None  # the ID of the picture the buttons work on
        self.sizing = False
        self.spots: list = []  # the two clicks of Set Size
        self.drag = None
        self._sized = None  # the picture the spots were clicked on

    # -- which pictures there are ---------------------------------------------

    def all(self) -> dict[str, ReferencePicture]:
        return self.window.scene.reference_pictures

    def picture(self) -> ReferencePicture | None:
        """The chosen picture, as it looks right now."""
        found = self.all().get(self.chosen)
        return None if found is None else self.current(found)

    def current(self, picture: ReferencePicture) -> ReferencePicture:
        drag = self.drag
        return replace(picture, **drag["values"]) if drag and drag["id"] == picture.id else picture

    def seen(self, canvas, front: bool | None = None) -> list[ReferencePicture]:
        """The pictures of a view, the furthest first."""
        if not self.shown or self.window._viewer_morph_reference_preview is not None:
            return []
        view = canvas.state.view_type
        found = [self.current(item) for item in shown_in(self.all().values(), view)
                 if front is None or item.in_front == front]
        if view == "perspective":
            depth = {}
            for item in found:
                spot = project_world_point(canvas.state, *_size(canvas), item.center)
                depth[item.id] = spot[1] if spot else 0.0
            found.sort(key=lambda item: -depth[item.id])
        return found

    @staticmethod
    def _corners(canvas, picture):
        """Its corners in the world. A flat view gets them at its own depth, so none is ever cut off."""
        spots = corners(picture)
        if canvas.state.view_type == "perspective":
            return spots
        away = SIDES[picture.side][2]
        shift = _dot(_minus(canvas.state.target, picture.center), away)
        return tuple(tuple(value + shift * part for value, part in zip(spot, away)) for spot in spots)

    # -- on and off -----------------------------------------------------------

    def set_on(self, wanted: bool):
        window = self.window
        if wanted and not self.on:
            window._leave_view_tools()
        changed, self.on = self.on != bool(wanted), bool(wanted)
        if self.action is not None and self.action.isChecked() != self.on:
            self.action.setChecked(self.on)
        if not changed:
            return
        self._stop_sizing()
        self.drag = None
        if self.on:
            self.set_shown(True)
            if self.chosen not in self.all():
                self.chosen = next(iter(self.all()), None)
        for canvas in window._canvases.values():
            canvas._edit_gizmos.hover = None
            canvas._edit_gizmos._plain_cursor()
        self._show()
        window.statusBar().showMessage(
            "" if not self.on else "Drag a picture to move it, a corner to size it, the round knob to turn it"
            if self.all() else "Click Add Picture above the views, and choose the view it belongs to", 10000)

    def set_shown(self, wanted: bool):
        self.shown = bool(wanted)
        action = getattr(self.window, "pictures_display_action", None)
        if action is not None and action.isChecked() != self.shown:
            action.setChecked(self.shown)
        if not self.shown and self.on:
            self.set_on(False)
        self._show()

    def _show(self):
        self.window._refresh_tool_row()  # this also repaints the views

    def refresh(self):
        """After every change of the scene, undo and opening another project included."""
        if self.chosen not in self.all():
            self.chosen = next(reversed(self.all()), None)
        if self.drag is not None and self.drag["id"] not in self.all():
            self.drag = None
        if self.spots and self.all().get(self._sized.id) != self._sized:
            self.spots = []

    def step_back(self):
        """Escape: first the clicks of Set Size, then Set Size, then the tool."""
        if self.spots:
            self.spots = []
        elif self.sizing:
            self._stop_sizing()
        else:
            self.set_on(False)
            return
        self._show()

    # -- buttons --------------------------------------------------------------

    def add(self, side: str, path: str | None = None):
        """Ask for a file and put it behind the model in that view."""
        window = self.window
        if not window._ensure_editable():
            return
        if path is None:
            path, _ = QFileDialog.getOpenFileName(
                window, f"Add Picture to the {side.title()} View", work_folders.start(window.settings, work_folders.PICTURES), FILTER)
            work_folders.used(window.settings, work_folders.PICTURES, path)
        if not path:
            return
        try:
            payload, media_type, aspect = read_picture(path)
            asset_id = f"sha256:{hashlib.sha256(payload).hexdigest()}"
            window._store_asset(asset_id, payload, media_type)
        except (OSError, ValueError) as exc:
            window.report_error(f"The picture was not added. {exc}")
            return
        first = not self.all() and not window.scene.objects
        result = window._run("add_reference_picture", {
            "name": Path(path).stem.strip()[:200] or "Picture", "asset_id": asset_id, "side": side, "aspect": aspect})
        if result is None:
            window._remove_unreferenced_asset(asset_id)
            return
        self.set_on(True)
        self.choose(result.details["picture_id"])
        if first:
            window.frame_all()
        views = {canvas.state.view_type for canvas in window._canvases.values()}
        window.statusBar().showMessage(
            "Drag the picture to move it, a corner to size it, the round knob to turn it" if side in views else
            f"The picture is in the {side.title()} view. Switch one of your views to {side.title()} to see it", 10000)

    def choose(self, picture_id: str):
        if picture_id != self.chosen:
            self.spots = []
        self.chosen = picture_id
        self._show()

    def change(self, **settings) -> bool:
        """One setting of the chosen picture, as one undo step."""
        picture = self.all().get(self.chosen)
        if picture is None or all(getattr(picture, name) == value for name, value in settings.items()):
            return False
        return self.window._run("change_reference_picture",
                                {"picture_id": picture.id, "settings": settings}) is not None

    def toggle(self, name: str):
        picture = self.picture()
        if picture is not None:
            self.change(**{name: not getattr(picture, name)})

    def remove(self):
        if self.chosen in self.all():
            self.window._run("remove_reference_picture", {"picture_id": self.chosen})

    # -- Set Size -------------------------------------------------------------

    def toggle_sizing(self):
        if self.sizing:
            self._stop_sizing()
        elif self.picture() is not None:
            self.sizing = True
            self.window.statusBar().showMessage("Click the first of two spots on the picture", 10000)
        self._show()

    def _stop_sizing(self):
        self.sizing, self.spots, self._sized = False, [], None

    def length(self) -> float | None:
        return math.dist(*self.spots) if len(self.spots) == 2 else None

    def set_length(self, wanted: float):
        """Size the picture so that the two spots are this far apart. The first one stays where it is."""
        length, picture = self.length(), self.all().get(self.chosen)
        if not length or picture is None or wanted <= 0.0 or abs(wanted - length) < 1e-9:
            return
        first, second = self.spots
        factor = wanted / length
        if self.change(center=tuple(a + (c - a) * factor for a, c in zip(first, picture.center)),
                       width=picture.width * factor):
            self.spots = [first, tuple(a + (b - a) * factor for a, b in zip(first, second))]
            self._sized = self.all()[self.chosen]
            self.window.statusBar().showMessage("The picture has its true size now", 6000)
        self._show()

    def _click_spot(self, canvas, point: QPointF):
        if len(self.spots) != 1:
            under = self._under(canvas, point)
            if under is None:
                self.window.statusBar().showMessage("Click on a picture", 5000)
                return
            if under.locked:
                self._say_locked(under)
                return
            self.chosen, self.spots, self._sized = under.id, [], self.all()[under.id]
        picture = self.picture()
        spot = self._on_plane(canvas, picture, point)
        if spot is None or self.spots and math.dist(self.spots[0], spot) < 1e-9:  # a double-click
            return
        self.spots.append(spot)
        self.window.statusBar().showMessage(
            "Now click the second spot" if len(self.spots) == 1 else
            "Type the real distance in Real Length, above the views", 12000)
        self._show()

    # -- mouse ----------------------------------------------------------------

    @staticmethod
    def _on_plane(canvas, picture, point: QPointF):
        return drawing_point(canvas.state, *_size(canvas), point.x(), point.y(), SIDES[picture.side][2], picture.center)

    @staticmethod
    def _screen(canvas, spot) -> QPointF | None:
        seen = project_world_point(canvas.state, *_size(canvas), spot)
        return None if seen is None else QPointF(*seen[0])

    def _under(self, canvas, point: QPointF):
        """The nearest picture under the mouse. They are only touched in the flat views."""
        if canvas.state.view_type == "perspective":
            return None
        # The chosen one first, so a picture under another one can still be moved after choosing it.
        for picture in sorted(reversed(self.seen(canvas)), key=lambda item: (item.id != self.chosen, not item.in_front)):
            spot = self._on_plane(canvas, picture, point)
            if spot is None:
                continue
            across, high, _away = axes(picture)
            off = _minus(spot, picture.center)
            if abs(_dot(off, across)) <= picture.width / 2.0 and abs(_dot(off, high)) <= picture.height / 2.0:
                return picture
        return None

    def _handles(self, canvas):
        """(corner spots, turning knob, where it is fastened) on screen, or ``None``."""
        picture = self.picture()
        if (picture is None or picture.locked or self.sizing or canvas.state.view_type == "perspective"
                or picture.id not in {item.id for item in self.seen(canvas)}):
            return None
        spots = [self._screen(canvas, spot) for spot in corners(picture)]
        if None in spots:
            return None
        top, middle = (spots[0] + spots[1]) / 2.0, (spots[0] + spots[2]) / 2.0
        way = top - middle
        length = math.hypot(way.x(), way.y())
        way = way / length if length > 1e-6 else QPointF(0.0, -1.0)
        return spots, top + way * _KNOB_AWAY, top

    def handle_at(self, canvas, point: QPointF):
        found = self._handles(canvas)
        if found is not None:
            spots, knob, _top = found
            near = [(math.hypot(spot.x() - point.x(), spot.y() - point.y()), what)
                    for spot, what in ((knob, ("turn",)), *((spot, ("corner", index)) for index, spot in enumerate(spots)))]
            distance, what = min(near)
            if distance <= _GRAB:
                return what
        picture = self._under(canvas, point)
        return None if picture is None else ("picture", picture.id)

    def tip(self, what) -> str:
        if self.sizing:
            return SIZE_TIP
        if what[0] == "corner":
            return "Drag to make the picture larger or smaller"
        if what[0] == "turn":
            return "Drag to turn the picture"
        picture = self.all().get(what[1])
        return "" if picture is None else f"{picture.name}: " + ("locked" if picture.locked else "drag to move it")

    def _say_locked(self, picture):
        self.window.statusBar().showMessage(f"{picture.name} is locked. Turn off Lock in Exact Values to move it", 6000)

    def press(self, canvas, point: QPointF):
        if self.sizing:
            self._click_spot(canvas, point)
            return
        what = self.handle_at(canvas, point)
        if what is None:
            return
        if what[0] == "picture":
            self.choose(what[1])
        picture = self.picture()
        if picture.locked:
            self._say_locked(picture)
            return
        if not self.window._ensure_editable():
            return
        spot = self._on_plane(canvas, picture, point)
        if spot is not None:
            self.drag = {"id": picture.id, "canvas": canvas, "what": what, "press": point, "spot": spot,
                         "before": picture, "values": {}, "moved": False}

    def move(self, point: QPointF):
        drag = self.drag
        if drag is None:
            return
        away = point - drag["press"]
        drag["moved"] = drag["moved"] or math.hypot(away.x(), away.y()) >= _START
        before = drag["before"]
        spot = self._on_plane(drag["canvas"], before, point)
        if not drag["moved"] or spot is None:
            return
        if drag["what"][0] == "picture":
            drag["values"] = {"center": tuple(c + step for c, step in zip(before.center, _minus(spot, drag["spot"])))}
        elif drag["what"][0] == "turn":
            right, up, _away = SIDES[before.side]
            angles = [math.degrees(math.atan2(_dot(off, up), _dot(off, right)))
                      for off in (_minus(drag["spot"], before.center), _minus(spot, before.center))]
            turned = before.rotation + angles[1] - angles[0]
            straight = 90.0 * round(turned / 90.0)
            turned = straight if abs(turned - straight) <= _LEVEL else turned
            drag["values"] = {"rotation": (turned + 180.0) % 360.0 - 180.0}
        else:  # a corner; the one across from it stays where it is
            index, ends = drag["what"][1], corners(before)
            fixed = ends[(index + 2) % 4]
            whole = _minus(ends[index], fixed)
            grip = _minus(drag["spot"], ends[index])
            factor = _dot(_minus(_minus(spot, grip), fixed), whole) / _dot(whole, whole)
            factor = min(max(factor, 0.01, 0.001 / before.width), 100_000.0 / before.width)
            drag["values"] = {"width": before.width * factor,
                              "center": tuple(f + (c - f) * factor for f, c in zip(fixed, before.center))}
        self._show()

    def release(self):
        drag, self.drag = self.drag, None
        if drag is not None and drag["values"]:
            self.change(**drag["values"])
        self._show()

    def cancel(self):
        self.drag = None
        self._show()

    # -- drawing --------------------------------------------------------------

    def paint(self, painter: QPainter, canvas, front: bool):
        """The pictures themselves, without a graphics card."""
        for picture in self.seen(canvas, front):
            image, _error = self.window._cpu_texture_image(picture.asset_id)
            spots = [self._screen(canvas, spot) for spot in self._corners(canvas, picture)]
            if image is None or None in spots:
                continue
            wide, high = float(image.width()), float(image.height())
            source = [QPointF(0, 0), QPointF(wide, 0), QPointF(wide, high), QPointF(0, high)]
            if picture.flipped:
                source = [source[1], source[0], source[3], source[2]]
            fitted = QTransform.quadToQuad(QPolygonF(source), QPolygonF(spots))
            if not isinstance(fitted, QTransform):  # seen exactly from its edge
                continue
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            painter.setOpacity(picture.opacity)
            painter.setTransform(fitted, True)
            painter.drawImage(QPointF(0, 0), image)
            painter.restore()

    def triangles(self, canvas, front: bool) -> list[tuple[str, float, bytes]]:
        """(image, strength, two triangles) for the graphics card, in the layout of a textured model."""
        made = []
        for picture in self.seen(canvas, front):
            spots = self._corners(canvas, picture)
            left, right = (1.0, 0.0) if picture.flipped else (0.0, 1.0)
            places = ((left, 1.0), (right, 1.0), (right, 0.0), (left, 0.0))
            data = array("f")
            for index in (0, 1, 2, 0, 2, 3):
                data.extend((*spots[index], 0.0, 0.0, 1.0, 1.0, 1.0, 1.0, 1.0, *places[index]))
            made.append((picture.asset_id, picture.opacity, data.tobytes()))
        return made

    def draw(self, painter: QPainter, canvas, hover, pill):
        """Frames and handles while the tool is on."""
        if canvas.state.view_type == "perspective":
            return
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for picture in self.seen(canvas):
            spots = [self._screen(canvas, spot) for spot in corners(picture)]
            if None in spots:
                continue
            chosen = picture.id == self.chosen
            lit = hover == ("picture", picture.id)
            painter.setPen(QPen(_LIT if lit else _COLOR, 2.0 if chosen else 1.2,
                                Qt.PenStyle.SolidLine if chosen else Qt.PenStyle.DashLine))
            painter.drawPolygon(QPolygonF(spots))
        found = self._handles(canvas)
        if found is not None:
            spots, knob, top = found
            held = self.drag["what"] if self.drag else hover
            painter.setPen(QPen(_COLOR, 1.4))
            painter.drawLine(top, knob)
            painter.setPen(QPen(_DARK, 1.6))
            for index, spot in enumerate(spots):
                painter.setBrush(_LIT if held == ("corner", index) else _COLOR)
                painter.drawRect(QRectF(spot.x() - 6, spot.y() - 6, 12, 12))
            painter.setBrush(_LIT if held == ("turn",) else _COLOR)
            painter.drawEllipse(knob, 7, 7)
        if self.drag and self.drag["values"] and self.drag["canvas"] is canvas:
            picture, where = self.picture(), self._screen(canvas, self.picture().center)
            factor, unit = self.window._unit_to_meters(self.window.display_unit), self.window.display_unit
            if where is not None and self.drag["what"][0] != "picture":
                pill(painter, where, f"{picture.rotation:.1f}°" if self.drag["what"][0] == "turn" else
                     f"{picture.width / factor:.2f} × {picture.height / factor:.2f} {unit}")
        self._draw_spots(painter, canvas, pill)

    def _draw_spots(self, painter, canvas, pill):
        picture = self.picture()
        if not self.spots or picture is None or picture.id not in {item.id for item in self.seen(canvas)}:
            return
        seen = [self._screen(canvas, spot) for spot in self.spots]
        if None in seen:
            return
        if len(seen) == 2:
            for pen in (QPen(_DARK, 4.5), QPen(_TAPE, 2.0)):
                painter.setPen(pen)
                painter.drawLine(*seen)
            factor = self.window._unit_to_meters(self.window.display_unit)
            pill(painter, (seen[0] + seen[1]) / 2.0 + QPointF(10, 8),
                 f"{self.length() / factor:.3f} {self.window.display_unit}")
        painter.setPen(QPen(_DARK, 1.4))
        painter.setBrush(_LIT)
        for spot in seen:
            painter.drawEllipse(spot, 5, 5)


class PicturePanel(QWidget):
    """The exact numbers and the switches that are not needed often."""

    def __init__(self, window):
        super().__init__()
        self.window, self.loading = window, False
        form = QFormLayout(self)
        self.fields = {}
        for name, label, tip in (
                ("across", "Sideways", "Where the middle of the picture is, from left to right"),
                ("level", "Up", "Where the middle of the picture is, from bottom to top"),
                ("back", "Behind", "How far the picture stands behind the middle. Only the Perspective view shows it"),
                ("width", "Width", "The height follows, so the picture keeps its form"),
                ("height", "Height", "The width follows, so the picture keeps its form"),
                ("rotation", "Turn", "0 is straight")):
            field = QDoubleSpinBox()
            field.setKeyboardTracking(False)
            field.setToolTip(tip)
            field.valueChanged.connect(lambda value, chosen=name: self._changed(chosen, value))
            self.fields[name] = field
            form.addRow(label, field)
        self.switches = {}
        for name, label, tip in (
                ("visible", "Show This Picture", "Hide it without removing it"),
                ("perspective", "Also Show in Perspective", "It then stands behind the model in the Perspective view"),
                ("locked", "Lock", "It can no longer be moved by accident")):
            box = QCheckBox(label)
            box.setToolTip(tip)
            box.toggled.connect(lambda on, chosen=name: self.loading or self._set(**{chosen: on}))
            self.switches[name] = box
            form.addRow(box)

    def _set(self, **settings):
        self.window.picture_tools.change(**settings)
        self.refresh()  # a refused value goes back

    def _changed(self, name: str, value: float):
        picture = self.window.picture_tools.picture()
        if self.loading or picture is None:
            return
        if name == "rotation":
            self._set(rotation=value)
            return
        value *= self.window._unit_to_meters(self.window.display_unit)
        if name in ("width", "height"):
            self._set(width=value * (picture.aspect if name == "height" else 1.0))
            return
        axis = SIDES[picture.side][("across", "level", "back").index(name)]
        step = value - _dot(picture.center, axis)
        self._set(center=tuple(c + step * part for c, part in zip(picture.center, axis)))

    def refresh(self):
        picture = self.window.picture_tools.picture()
        self.setEnabled(picture is not None)
        if picture is None:
            return
        factor, self.loading = self.window._unit_to_meters(self.window.display_unit), True
        try:
            shown = {name: _dot(picture.center, axis)
                     for name, axis in zip(("across", "level", "back"), SIDES[picture.side])}
            shown.update(width=picture.width, height=picture.height)
            for name, field in self.fields.items():
                turn, size = name == "rotation", name in ("width", "height")
                field.setDecimals(1 if turn else 3)
                field.setRange(-180.0 if turn else 0.001 if size else -1_000_000.0 / factor,
                               180.0 if turn else (100_000.0 if size else 1_000_000.0) / factor)
                field.setSingleStep(1.0 if turn else 0.05 / factor)
                field.setSuffix("°" if turn else f" {self.window.display_unit}")
                field.setValue(picture.rotation if turn else shown[name] / factor)
                field.setEnabled(not picture.locked)
            for name, box in self.switches.items():
                box.setChecked(getattr(picture, name))
        finally:
            self.loading = False
