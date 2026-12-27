# SPDX-License-Identifier: GPL-2.0-or-later
"""The Unwrap and AO Map boxes of the UV / Materials tab, and the seams in the 3D views.

Laying a model out and looking for shadows can take a while, so both run in the background. What
comes out is applied as one undo step.
"""

from __future__ import annotations

from dataclasses import replace
import hashlib
from pathlib import Path
import re
import threading
import uuid

import numpy as np
from PySide6.QtCore import QBuffer, QIODevice, QObject, QPointF, QRunnable, Qt, QThreadPool, Signal, Slot
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QGridLayout, QLabel, QProgressDialog, QPushButton,
    QVBoxLayout, QWidget,
)

from . import work_folders
from .ao_bake import SIZES, bake
from .operations import OperationRequest
from .uv_layouts import MAP_NAME, refusal
from .uv_methods import METHODS, lay_out
from .uv_unwrap import Cancelled, real_seams, relax, unwrap
from .viewport_render import _camera, object_world_matrix, screen_matrix

_SEAM = QColor("#ff5fa2")
_NO_MODEL = "Select a model first."


class EdgeLines:
    """Draws some edges of a model over a view, and remembers which polygons are beside them."""

    def __init__(self):
        self._known = None

    def draw(self, painter, canvas, scene, obj, key, find, color, widths=3.0):
        """``find`` gives the edges again when the object ``key`` or the polygons changed. Hidden ones are faint."""
        mesh = obj.mesh
        known = self._known
        if known is None or known[0] is not key or known[1] is not mesh.faces:
            seams = find()
            beside = {edge: [] for edge in seams}
            for face in mesh.faces:
                for one, two in zip(face, (*face[1:], face[0])):
                    found = beside.get((min(one, two), max(one, two)))
                    if found is not None:
                        found.append(face[:3])
            near = [(places + places)[:2] if places else [(0, 0, 0)] * 2 for places in beside.values()]
            known = self._known = (key, mesh.faces, np.array(seams, dtype=np.intp).reshape(-1, 2),
                                        np.array(near, dtype=np.intp).reshape(-1, 2, 3))
        _key, _faces, ends, near = known
        if not len(ends):
            return
        size = max(1, canvas.width()), max(1, canvas.height())
        world = np.array(object_world_matrix(scene, obj.id), dtype=float)
        used, slots = np.unique(np.concatenate((ends.reshape(-1), near.reshape(-1))), return_inverse=True)
        points = np.array([mesh.vertices[index] for index in used.tolist()], dtype=float)
        points = points @ world[:3, :3].T + world[:3, 3]
        slots = slots.reshape(-1)
        ends, near = slots[:ends.size].reshape(-1, 2), slots[ends.size:].reshape(-1, 2, 3)
        a, b, c = (points[near[:, :, index]] for index in range(3))
        out = np.cross(b - a, c - a) * (-1.0 if np.linalg.det(world[:3, :3]) < 0.0 else 1.0)
        camera = _camera(canvas.state, *size)
        look = a - np.array(camera.position) if camera.perspective else np.array(camera.forward)
        front = ((out * look).sum(axis=2) < 0.0).any(axis=1)
        flat = np.column_stack((points, np.ones(len(points)))) @ screen_matrix(canvas.state, *size, np.eye(4)).T
        ahead = flat[:, 2] > 1e-6
        spots = flat[:, :2] / np.where(ahead, flat[:, 2], 1.0)[:, None]
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        faint = QColor(color)
        faint.setAlpha(70)
        seen, widths = ahead[ends].all(axis=1), np.broadcast_to(widths, len(ends))
        for shown, tint, share in ((~front, faint, 0.5), (front, color, 1.0)):
            for width in np.unique(widths[shown & seen]).tolist():
                painter.setPen(QPen(tint, share * width))
                for one, two in ends[shown & seen & (widths == width)].tolist():
                    painter.drawLine(QPointF(*spots[one]), QPointF(*spots[two]))
        painter.restore()


class _Signals(QObject):
    progress = Signal(object, float, str)
    completed = Signal(object, object, object)


class _Worker(QRunnable):
    def __init__(self, task, owner):
        super().__init__()
        self.setAutoDelete(False)  # the signals name this worker, so Python keeps it
        self.task, self.cancel_event, self.signals = task, threading.Event(), _Signals()
        self.signals.progress.connect(owner._progressed)
        self.signals.completed.connect(owner._completed)

    @Slot()
    def run(self):
        last = [-1.0]

        def progress(share, text):
            if share - last[0] >= 0.01 or share >= 1.0:
                last[0] = share
                self.signals.progress.emit(self, share, text)

        try:
            self.signals.completed.emit(self, self.task(progress, self.cancel_event.is_set), None)
        except Cancelled:
            self.signals.completed.emit(self, None, "")
        except Exception as exc:  # shown to the user, who can go on working
            self.signals.completed.emit(self, None, str(exc) or type(exc).__name__)


def picture(pixels) -> bytes:
    """A gray picture as an ordinary color PNG, which every program and viewer reads."""
    height, width = pixels.shape
    data = np.repeat(pixels[:, :, None], 3, axis=2).tobytes()
    return _png(QImage(data, width, height, 3 * width, QImage.Format.Format_RGB888))


def _png(image) -> bytes:
    buffer = QBuffer()
    if not buffer.open(QIODevice.OpenModeFlag.WriteOnly) or not image.save(buffer, "PNG"):
        raise ValueError("The picture could not be made")
    return bytes(buffer.data())


def asset_name(payload: bytes) -> str:
    return f"sha256:{hashlib.sha256(payload).hexdigest()}"


class UvTools(QObject):
    """One per window."""

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.angle, self.size, self.reach, self.show_seams = 60.0, 1024, 20.0, True
        self.method = "auto"
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._worker = self._dialog = self._done = self._state = None
        self._seam_lines = EdgeLines()
        self.unwrap_panel = self.ao_panel = None

    # -- working in the background -------------------------------------------

    @property
    def busy(self) -> bool:
        return self._worker is not None

    def _start(self, title: str, task, done):
        window = self.window
        if self.busy:
            window.statusBar().showMessage("Still working on the last one. Wait, or press Cancel.", 5000)
            return
        if not window._ensure_editable():
            return
        dialog = QProgressDialog(f"{title}…", "Cancel", 0, 100, window)
        dialog.setWindowTitle(title)
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
        dialog.setMinimumDuration(400)
        dialog.setAutoClose(False)
        dialog.setAutoReset(False)
        worker = _Worker(task, self)
        dialog.canceled.connect(worker.cancel_event.set)
        self._worker, self._dialog, self._done = worker, dialog, done
        self._state = window.scene, window.engine.generation
        self._pool.start(worker)

    @Slot(object, float, str)
    def _progressed(self, worker, share, text):
        if worker is self._worker and not worker.cancel_event.is_set():
            self._dialog.setLabelText(f"{text}…")
            self._dialog.setValue(min(99, int(share * 100)))

    @Slot(object, object, object)
    def _completed(self, worker, result, error):
        if worker is not self._worker:
            return
        window, dialog, done, state = self.window, self._dialog, self._done, self._state
        self._worker = self._dialog = self._done = self._state = None
        stopped = worker.cancel_event.is_set()
        dialog.hide()
        dialog.deleteLater()
        if stopped or error == "":
            window.statusBar().showMessage("Cancelled. Nothing was changed.", 5000)
        elif error is not None:
            window.report_error(error)
        elif state != (window.scene, window.engine.generation):
            window.statusBar().showMessage("The model changed in the meantime, so nothing was applied. Try again.", 8000)
        else:
            done(result)

    def stop(self):
        """Give up on what is running, for closing the window."""
        if self._worker is not None:
            self._worker.cancel_event.set()
            self._pool.waitForDone(10_000)

    # -- unwrap --------------------------------------------------------------

    def _model(self):
        obj = self.window.active_object()
        wrong = _NO_MODEL if obj is None else refusal(obj)
        if wrong:
            self.window.report_error(wrong if wrong.endswith(".") else f"{wrong}.")
            return None
        return obj

    @staticmethod
    def _still(mesh):
        """The mesh as it is now, safe to read while the window goes on."""
        return replace(mesh, vertices=list(mesh.vertices), faces=list(mesh.faces))

    def auto_unwrap(self):
        self._unwrap(True)

    def unwrap_seams(self):
        self._unwrap(False)

    def _unwrap(self, automatic: bool):
        obj = self._model()
        if obj is None:
            return
        seams = real_seams(obj.mesh)
        if not automatic and not seams:
            self.window.report_error("This model has no seams yet. Click Pick Edges, select the edges where it may be "
                                     "cut open, and click Mark Seam. Or use Auto Unwrap.")
            return
        mesh, angle, object_id, method = self._still(obj.mesh), self.angle, obj.id, self.method
        name = obj.mesh.active_uv_map or MAP_NAME

        def done(result):
            made, facts = result
            if self.window._run("set_uv_layout", {"object_id": object_id, "map_name": name, "uv_faces": made}) is None:
                return
            self.window.open_uv_editor()
            count = facts["pieces"]
            text = f"Laid flat in {count:,} piece{'' if count == 1 else 's'}."
            if automatic:
                label = next(label for name, label, _tip in METHODS if name == facts["method"])
                text = f"{label}: {text[0].lower()}{text[1:]}"
            if facts["folded"]:
                some = "One piece is" if facts["folded"] == 1 else f"{facts['folded']:,} pieces are"
                text += f" {some} badly stretched: {'try another method' if automatic else 'mark more seams there, and unwrap again'}."
            elif facts["added"] and not automatic:
                text += " Nexus added cuts where a piece could not lie flat."
            self.window.statusBar().showMessage(text, 15000)

        def task(progress, cancelled):
            if automatic:
                return lay_out(mesh, method, seams, angle=angle, progress=progress, cancelled=cancelled)
            return unwrap(mesh, seams, automatic=False, angle=angle, progress=progress, cancelled=cancelled)

        self._start("Unwrap", task, done)

    def relax(self):
        obj = self._model()
        if obj is None:
            return
        name = obj.mesh.active_uv_map
        if name is None:
            self.window.report_error("This model has no UV map yet. Click Auto Unwrap first.")
            return
        canvas = self.window.uv_canvas
        canvas._sync_selection_context(obj, name)
        chosen = sorted(canvas.selected_faces()) or None
        mesh, uvs, object_id = self._still(obj.mesh), obj.mesh.uv_maps[name], obj.id

        def done(made):
            if self.window._run("set_uv_layout", {"object_id": object_id, "map_name": name, "uv_faces": made}) is not None:
                self.window.open_uv_editor()
                self.window.statusBar().showMessage("Relaxed. Click again for more.", 6000)

        self._start("Relax", lambda progress, cancelled: relax(
            mesh, uvs, chosen, progress=progress, cancelled=cancelled), done)

    def stitch(self):
        """Show the UV Editor with its Stitch tool."""
        obj = self._model()
        if obj is None:
            return
        if obj.mesh.active_uv_map is None:
            self.window.report_error("This model has no UV map yet. Click Auto Unwrap first.")
            return
        self.window.open_uv_editor()
        self.window.set_uv_editor_tool("stitch")

    # -- seams ---------------------------------------------------------------

    def pick_edges(self):
        if self._model() is not None:
            window = self.window
            window.selection_mode.setCurrentIndex(window.selection_mode.findData("edge"))
            window.statusBar().showMessage("Click edges in a view. Hold Ctrl to add more. Then click Mark Seam.", 10000)

    def mark(self, how: str):
        """``add``, ``remove`` or ``clear``."""
        scene = self.window.scene
        obj = scene.objects.get(scene.component_object_id) or self.window.active_object()
        if obj is None or refusal(obj):
            self._model()
            return
        edges = list(scene.selected_edges) if scene.selection_mode == "edge" and scene.component_object_id == obj.id else []
        if how != "clear" and not edges:
            self.window.report_error("Select some edges first: click Pick Edges, then click edges in a view.")
            return
        result = self.window._run("set_uv_seams", {"object_id": obj.id, "how": how, **({"edges": edges} if edges else {})})
        if result is not None:
            count = result.details["seams"]
            self.window.statusBar().showMessage(f"{count:,} seam edge{'' if count == 1 else 's'}", 5000)

    def set_show_seams(self, shown: bool):
        self.show_seams = bool(shown)
        self.update_views()

    def update_views(self):
        for canvas in self.window._canvases.values():
            canvas.update()

    def _shown(self):
        """The object whose seams are drawn, or ``None``."""
        window = self.window
        obj = window.active_object()
        if (not self.show_seams or obj is None or not obj.mesh.seams or obj.hidden
                or window._viewer_morph_reference_preview is not None):
            return None
        there = (window.scene.selection_mode == "edge" or window.command_tabs.currentWidget() is window.uv_material_scroll
                 or window.uv_window.isVisible())
        return obj if there else None

    def draw(self, painter, canvas):
        """The seams as pink lines, faint where the model hides them."""
        obj = self._shown()
        if obj is not None:
            self._seam_lines.draw(painter, canvas, self.window.scene, obj, obj.mesh.seams, lambda: real_seams(obj.mesh), _SEAM)

    # -- the AO map ----------------------------------------------------------

    def make_ao_map(self):
        """One click: a UV map if the model has none, then the picture."""
        window, obj = self.window, self.window.active_object()
        if obj is None or obj.group is not None:
            window.report_error(_NO_MODEL if obj is None else f"{refusal(obj)}.")
            return
        try:
            shown = obj.shown_mesh()
            matrix = object_world_matrix(window.scene, obj.id)
        except ValueError as exc:
            window.report_error(str(exc))
            return
        if not shown.faces:
            window.report_error(f"{obj.name} has no polygons.")
            return
        name = shown.active_uv_map or next(iter(shown.uv_maps), None)
        if name is None and self._model() is None:
            return
        still, seams = self._still(obj.mesh), real_seams(obj.mesh)
        source, shown = replace(obj, mesh=still), self._still(shown)
        angle, size, reach, object_id = self.angle, self.size, self.reach / 100.0, obj.id

        def task(progress, cancelled):
            made, mesh, use, begin = None, shown, name, 0.0
            if use is None:
                made, _facts = lay_out(still, "auto", seams, angle=angle, cancelled=cancelled,
                                       progress=lambda share, text: progress(0.25 * share, text))
                use, begin = MAP_NAME, 0.25
                mesh = replace(source, mesh=replace(still, uv_maps={use: made}, active_uv_map=use)).shown_mesh()
            result = bake(mesh, mesh.uv_maps[use], matrix, size=size, reach=reach, cancelled=cancelled,
                          progress=lambda share, text: progress(begin + (1.0 - begin) * share, text))
            return made, result.shared, picture(result.pixels)

        self._start("AO Map", task, lambda result: self._keep_ao_map(object_id, *result))

    def _keep_ao_map(self, object_id, made, shared, payload):
        window, asset_id = self.window, asset_name(payload)
        requests = [OperationRequest("set_ao_map", {"object_id": object_id, "asset_id": asset_id})]
        if made is not None:
            requests.insert(0, OperationRequest("set_uv_layout", {
                "object_id": object_id, "map_name": MAP_NAME, "uv_faces": made}))
        if not self._apply(requests, asset_id, payload):
            return
        window.uv_map_role.setCurrentIndex(window.uv_map_role.findData("ao"))
        window.uv_show_diffuse.setChecked(True)
        window.open_uv_editor()
        text = f"The AO map of {window.scene.objects[object_id].name} is ready"
        text += ", and so is the UV map it needed." if made is not None else "."
        if shared > 0.02:
            text += (" Some parts lie on top of each other in the UV map, so they share their shadows."
                     " Auto Unwrap gives every part its own place.")
        window.statusBar().showMessage(text, 15000)

    def _apply(self, requests, asset_id, payload) -> bool:
        window = self.window
        if not window._ensure_editable():
            return False
        try:
            window._store_asset(asset_id, payload, "image/png")
            window.engine.execute_batch(requests)
        except (ValueError, KeyError, IndexError) as exc:
            window._remove_unreferenced_asset(asset_id)
            window.report_error(str(exc))
            return False
        window.mark_dirty()
        window.refresh_scene()
        return True

    def _ao_picture(self):
        """(object, PNG bytes) of the selected object, or ``None`` after saying why not."""
        obj = self.window.active_object()
        payload = self.window._project_assets.get(obj.ao_map) if obj is not None and obj.ao_map else None
        if payload is None:
            self.window.report_error(_NO_MODEL if obj is None else "This object has no AO map yet. Click AO Map first.")
            return None
        return obj, payload

    def save_picture(self):
        found = self._ao_picture()
        if found is None:
            return
        self.write_picture(*found, "Save AO Map", "AO")

    def write_picture(self, obj, payload: bytes, title: str, ending: str):
        """Ask where a picture of an object goes, and save it there."""
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", obj.name).strip(" .") or "Object"
        filename, _kind = QFileDialog.getSaveFileName(
            self.window, title, work_folders.start(self.window.settings, work_folders.PICTURES, f"{name}_{ending}.png"),
            "PNG picture (*.png)")
        work_folders.used(self.window.settings, work_folders.PICTURES, filename)
        if not filename:
            return
        path = Path(filename)
        if path.suffix.lower() != ".png":
            path = path.with_name(path.name + ".png")
        try:
            path.write_bytes(payload)
        except OSError as exc:
            self.window.report_error(f"The picture could not be saved: {exc}")
            return
        self.window.statusBar().showMessage(f"Saved {path}", 10000)

    def use_as_texture(self):
        """Put the shadows on the model: over its color, or over the picture it wears."""
        found = self._ao_picture()
        if found is None:
            return
        window, (obj, payload) = self.window, found
        worn = {item or obj.material_id for item in obj.mesh.face_material_ids or [None]}
        if len(worn) > 1:
            window.report_error("This model wears several materials. Use Save Picture, and combine them in your paint program.")
            return
        material = window.scene.materials.get(next(iter(worn)))
        shade = QImage.fromData(payload).convertToFormat(QImage.Format.Format_RGB32)
        below, color = None, (1.0, 1.0, 1.0, 1.0)
        if material is not None:
            color = material.diffuse_color
            if material.texture_maps.get("diffuse"):
                below = QImage.fromData(window._project_assets.get(material.texture_maps["diffuse"], b""))
                if below.isNull():
                    window.report_error("The picture this model wears could not be read, so the shadows were not added.")
                    return
                corners = [value for face in obj.shown_mesh().uv_maps.get(obj.shown_mesh().active_uv_map, [])
                           for spot in face for value in spot]
                if corners and (min(corners) < -0.001 or max(corners) > 1.001):
                    window.report_error("The picture on this model repeats, so shadows cannot be painted into it. "
                                        "Use Save Picture instead.")
                    return
        size = max(shade.width(), below.width() if below else 0), max(shade.height(), below.height() if below else 0)
        size = min(size[0], 2048), min(size[1], 2048)
        image = QImage(*size, QImage.Format.Format_ARGB32)
        smooth = Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation
        if below is None:
            image.fill(QColor.fromRgbF(*color[:3]))
        else:
            image = below.convertToFormat(QImage.Format.Format_ARGB32).scaled(*size, *smooth)
        alpha = image.convertToFormat(QImage.Format.Format_Alpha8) if below is not None and below.hasAlphaChannel() else None
        painter = QPainter(image)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Multiply)
        painter.drawImage(0, 0, shade.scaled(*size, *smooth))
        if below is not None:
            painter.fillRect(image.rect(), QColor.fromRgbF(*color[:3]))
        painter.end()
        if alpha is not None:
            image.setAlphaChannel(alpha)
        else:
            image = image.convertToFormat(QImage.Format.Format_RGB888)
        payload = _png(image)
        asset_id, new = asset_name(payload), str(uuid.uuid4())
        requests = [
            OperationRequest("create_material", {"name": f"{obj.name[:480]} with AO", "material_id": new,
                                                 "diffuse_color": (1.0, 1.0, 1.0, color[3])}),
            *(OperationRequest("set_material_map", {"material_id": new, "role": role, "asset_id": other})
              for role, other in (material.texture_maps if material else {}).items() if role != "diffuse"),
            OperationRequest("set_material_map", {"material_id": new, "role": "diffuse", "asset_id": asset_id}),
            OperationRequest("assign_material", {"object_id": obj.id, "material_id": new})]
        if any(obj.mesh.face_material_ids):
            requests.append(OperationRequest("assign_face_material", {
                "object_id": obj.id, "face_indices": list(range(len(obj.mesh.faces))), "material_id": None}))
        if self._apply(requests, asset_id, payload):
            window.statusBar().showMessage("The shadows are on the model. Undo takes them off again.", 8000)

    # -- the boxes in the tab ------------------------------------------------

    def refresh(self):
        for panel in (self.unwrap_panel, self.ao_panel):
            if panel is not None:
                panel.refresh()


def _button(label, tip, action):
    made = QPushButton(label)
    made.setToolTip(tip)
    made.clicked.connect(lambda _checked=False: action())
    return made


def _column(widget):
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(0, 0, 0, 0)
    return layout


class UnwrapPanel(QWidget):
    def __init__(self, tools: UvTools):
        super().__init__()
        self.tools = tools
        tools.unwrap_panel = self
        layout = _column(self)
        grid = QGridLayout()
        self.auto = _button("Auto Unwrap", "Lay the whole model out flat in one click, in the way chosen at Method", tools.auto_unwrap)
        self.method = QComboBox()
        for name, label, tip in METHODS:
            self.method.addItem(label, name)
            self.method.setItemData(self.method.count() - 1, tip, Qt.ItemDataRole.ToolTipRole)
        self.method.setCurrentIndex(self.method.findData(tools.method))
        self.method.currentIndexChanged.connect(self._method_chosen)
        self.about = QLabel()
        self.about.setWordWrap(True)
        self.angle = QDoubleSpinBox()
        self.angle.setRange(10.0, 85.0)
        self.angle.setDecimals(0)
        self.angle.setSuffix("°")
        self.angle.setValue(tools.angle)
        self.angle.setToolTip("Polygons that turn away more than this start a new piece.\nHigher: fewer, larger pieces. Lower: less stretch")
        self.angle.valueChanged.connect(lambda value: setattr(tools, "angle", value))
        grid.addWidget(QLabel("Method"), 0, 0)
        grid.addWidget(self.method, 0, 1)
        grid.addWidget(self.about, 1, 0, 1, 2)
        self.angle_label = QLabel("Face angle")
        grid.addWidget(self.angle_label, 2, 0)
        grid.addWidget(self.angle, 2, 1)
        grid.addWidget(self.auto, 3, 0, 1, 2)
        self.note = QLabel()
        self.note.setWordWrap(True)
        grid.addWidget(self.note, 4, 0, 1, 2)
        self.pick = _button("Pick Edges", "Switch to edges, to click where the model may be cut open", tools.pick_edges)
        self.loop = _button("Loop", "Select the edges that follow the selected one, end to end",
                            lambda: tools.window.poly_tools.select("loop"))
        self.mark = _button("Mark Seam", "Cut here when unwrapping. Seams show as pink lines", lambda: tools.mark("add"))
        self.unmark = _button("Clear Seam", "No longer cut at the selected edges", lambda: tools.mark("remove"))
        self.clear = _button("Clear All Seams", "Remove every seam of this model", lambda: tools.mark("clear"))
        self.shown = QCheckBox("Show Seams")
        self.shown.setChecked(tools.show_seams)
        self.shown.toggled.connect(tools.set_show_seams)
        self.cut = _button("Unwrap with Seams", "Cut the model open along its seams and lay the pieces flat", tools.unwrap_seams)
        self.relax = _button("Relax", "Take the stretch out of the UV map. Click again for more.\n"
                             "Works on the polygons selected in the UV Editor, or on everything", tools.relax)
        self.stitch = _button("Stitch", "Join two pieces: click an orange edge in the UV Editor", tools.stitch)
        for index, made in enumerate((self.pick, self.loop, self.mark, self.unmark, self.clear, self.shown)):
            grid.addWidget(made, 5 + index // 2, index % 2)
        grid.addWidget(self.cut, 8, 0, 1, 2)
        grid.addWidget(self.relax, 9, 0)
        grid.addWidget(self.stitch, 9, 1)
        layout.addLayout(grid)
        self._method_chosen()
        self.refresh()

    def _method_chosen(self, _index=0):
        self.tools.method = self.method.currentData()
        self.about.setText(METHODS[self.method.currentIndex()][2] + ".")
        for made in (self.angle_label, self.angle):  # the other methods do not use it
            made.setVisible(self.tools.method in ("auto", "flatten"))

    def refresh(self):
        window = self.tools.window
        obj = window.active_object()
        ready = obj is not None and refusal(obj) is None
        count = len(obj.mesh.seams) if ready else 0
        edges = ready and window.scene.selection_mode == "edge" and bool(window.scene.selected_edges)
        self.note.setText(f"{count:,} seam edge{'' if count == 1 else 's'} marked." if count
                          else "Or choose the cuts yourself: pick edges and mark them as seams.")
        for made, on in ((self.auto, ready), (self.pick, ready), (self.loop, edges), (self.mark, edges), (self.unmark, edges),
                         (self.clear, count > 0), (self.cut, count > 0),
                         (self.relax, ready and bool(obj.mesh.active_uv_map)),
                         (self.stitch, ready and bool(obj.mesh.active_uv_map))):
            made.setEnabled(on)


class AoPanel(QWidget):
    def __init__(self, tools: UvTools):
        super().__init__()
        self.tools, self._known = tools, None
        tools.ao_panel = self
        layout = _column(self)
        self.make = _button("AO Map", "Make a picture of the soft shadows in the corners and folds of the selected object.\n"
                            "A model without a UV map gets one first", tools.make_ao_map)
        layout.addWidget(self.make)
        self.note = QLabel("Make a new one after you change the model or its UV map.")
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.preview)
        grid = QGridLayout()
        self.save = _button("Save Picture…", "Save the AO map as a PNG file, for your paint program", tools.save_picture)
        self.wear = _button("Use as Texture", "Put the shadows on the model, over its color or its picture", tools.use_as_texture)
        self.size = QComboBox()
        for size in SIZES:
            self.size.addItem(f"{size} x {size}", size)
        self.size.setCurrentIndex(self.size.findData(tools.size))
        self.size.currentIndexChanged.connect(lambda _index: setattr(tools, "size", self.size.currentData()))
        self.reach = QDoubleSpinBox()
        self.reach.setRange(1.0, 200.0)
        self.reach.setDecimals(0)
        self.reach.setSuffix(" %")
        self.reach.setValue(tools.reach)
        self.reach.setToolTip("How far shadows reach, compared to the size of the model.\nLower: only tight corners. Higher: wide, soft shadows")
        self.reach.valueChanged.connect(lambda value: setattr(tools, "reach", value))
        for row, (one, two) in enumerate(((self.save, self.wear), (QLabel("Picture size"), self.size),
                                          (QLabel("Shadow reach"), self.reach))):
            grid.addWidget(one, row, 0)
            grid.addWidget(two, row, 1)
        layout.addLayout(grid)
        self.refresh()

    def refresh(self):
        window = self.tools.window
        obj = window.active_object()
        asset_id = obj.ao_map if obj is not None else None
        payload = window._project_assets.get(asset_id) if asset_id else None
        self.make.setEnabled(obj is not None and obj.group is None and obj.light is None)
        for made in (self.save, self.wear):
            made.setEnabled(payload is not None)
        if asset_id != self._known:
            self._known = asset_id
            image = QPixmap()
            if payload is not None:
                image.loadFromData(payload)
            self.preview.setPixmap(image if image.isNull() else image.scaled(
                180, 180, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        self.preview.setVisible(payload is not None)
