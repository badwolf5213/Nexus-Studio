# SPDX-License-Identifier: GPL-2.0-or-later
"""The LOD and Physics box of the Utilities tab, and showing those models in the 3D views.

The work itself is in upload_models.py and runs in the background, through the worker of UvTools.
"""

from __future__ import annotations

import copy

from PySide6.QtCore import QObject, QSignalBlocker, Qt
from PySide6.QtWidgets import QComboBox, QDoubleSpinBox, QGridLayout, QLabel, QWidget

from .groups import surfaces_of
from .upload_models import DEFAULTS, LEVELS, NAMES, SHAPES, land_impact, make, refusal, remarks
from .uv_tools import _button, _column
from .viewport_render import object_world_matrix

_SHAPE_TIPS = {
    "hull": "One tight shape without holes or dents, like gift wrap. Best for most things",
    "box": "A plain box. Best for crates, books and other square things",
    "pieces": "A wrap around every loose piece. For furniture you can reach under",
    "surface": "Follows the model, holes included. For houses and stairs. In-world, set Physics Shape Type to Prim",
}


class LodTools(QObject):
    """One per window."""

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.settings, self.level = dict(DEFAULTS), "high"
        self._made, self._checked, self.panel = {}, {}, None

    def items(self) -> list[str]:
        scene = self.window.scene
        return surfaces_of(scene, scene.selected_object_ids)

    # -- knowing whether the models still fit ---------------------------------

    def _state(self, object_id: str):
        obj = self.window.scene.objects[object_id]
        mesh = obj.mesh
        return (list(mesh.vertices), list(mesh.faces), {name: list(faces) for name, faces in mesh.uv_maps.items()},
                mesh.active_uv_map, list(mesh.face_material_ids), list(mesh.face_smoothing),
                repr((obj.modifiers, obj.spline, obj.below is None, sorted((obj.upload or {}).items()))),
                obj.skin_binding is None, [list(row)[:3] for row in object_world_matrix(self.window.scene, object_id)[:3]])  # its place does not matter

    def made(self, object_id: str):
        """The models of an object, or ``None`` when there are none or the object changed since."""
        found = self._made.get(object_id)
        obj = self.window.scene.objects.get(object_id)
        if found is None or obj is None or obj.upload is None:
            return None
        now = self.window._scene_generation, self.window.engine.generation
        checked = self._checked.get(object_id)
        if checked is None or checked[0] != now:
            checked = self._checked[object_id] = now, found[0] == self._state(object_id)
        return found[1] if checked[1] else None

    # -- the buttons ----------------------------------------------------------

    def make(self):
        window, items = self.window, self.items()
        if not items:
            window.report_error("Select a model first.")
            return
        for item in items:
            wrong = refusal(window.scene.objects[item])
            if wrong:
                window.report_error(wrong)
                return
        settings = self.panel.settings()
        scene = type(window.scene).from_dict(window.scene.to_dict())  # the background only reads its own copy

        def task(progress, cancelled):
            found = {}
            for index, item in enumerate(items):
                found[item] = make(scene, item, settings, cancelled=cancelled, progress=lambda share, text, index=index: progress(
                    (index + share) / len(items), text))
            return found

        def done(found):
            if window._run("set_upload_models", {"object_ids": items, "settings": settings}) is None:
                return
            for item, made in found.items():
                self._made[item] = self._state(item), made
            self._checked.clear()
            self._made = {item: value for item, value in self._made.items() if item in window.scene.objects}
            self.refresh()
            self.update_views()
            window.statusBar().showMessage("The LOD models and the physics shape are ready. Look at them with Show in Views.", 8000)

        window.uv_tools._start("LOD and Physics", task, done)

    def remove(self):
        items = [item for item in self.items() if self.window.scene.objects[item].upload is not None]
        if items:
            self.window._run("set_upload_models", {"object_ids": items, "settings": None})
            self.refresh()
            self.update_views()

    def export(self):
        self.window.export_model("dae", versions=True)

    # -- in the views ---------------------------------------------------------

    @property
    def showing(self) -> bool:
        window = self.window
        return (self.level != "high" and window.scene.selection_mode == "object"
                and window.command_tabs.currentWidget() is window.utilities_scroll)

    def set_level(self, level: str):
        self.level = level
        self.refresh()
        self.update_views()

    def update_views(self):
        self.window._refresh_transform_preview()

    def shown_scene(self, scene):
        """The scene to draw. The open scene is never changed; only a shallow copy is."""
        if not self.showing:
            return scene
        swapped = {}
        for item, obj in scene.objects.items():
            made = self.made(item) if obj.upload is not None else None
            if made is not None:
                other = copy.copy(obj)
                other.mesh, other.modifiers, other.spline = made.meshes[self.level], [], None
                if self.level == "physics":
                    other.material_id = None
                swapped[item] = other
        if not swapped:
            return scene
        shown = copy.copy(scene)
        shown.objects = {item: swapped.get(item, obj) for item, obj in scene.objects.items()}
        return shown

    def refresh(self):
        if self.panel is not None:
            self.panel.refresh()


class LodPanel(QWidget):
    def __init__(self, tools: LodTools):
        super().__init__()
        self.tools, self._known = tools, None
        tools.panel = self
        layout = _column(self)
        intro = QLabel("Far away, a Viewer shows simpler models. They load faster and lower the land impact.")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.make = _button("Make LOD and Physics", "Make the simpler models and the physics shape of the selected objects in one click.\n"
                            "Your model itself does not change", tools.make)
        layout.addWidget(self.make)
        grid = QGridLayout()
        self.shares, self.counts = {}, {}
        for row, level in enumerate(("high", *LEVELS, "physics")):
            grid.addWidget(QLabel(NAMES[level]), row, 0)
            if level in LEVELS:
                share = self.shares[level] = QDoubleSpinBox()
                share.setRange(0.1, 100.0)
                share.setDecimals(1)
                share.setSuffix(" %")
                share.setValue(tools.settings[level])
                share.setToolTip(f"How many triangles of your model the {NAMES[level]} model keeps.\n"
                                 "Lower: less land impact. Click Make LOD and Physics to see it")
                share.valueChanged.connect(lambda _value: self._note())
                grid.addWidget(share, row, 1)
            elif level == "physics":
                self.shape = QComboBox()
                for kind, label in SHAPES.items():
                    self.shape.addItem(label, kind)
                    self.shape.setItemData(self.shape.count() - 1, _SHAPE_TIPS[kind], Qt.ItemDataRole.ToolTipRole)
                self.shape.currentIndexChanged.connect(lambda _index: self._note())
                grid.addWidget(self.shape, row, 1)
            self.counts[level] = QLabel()
            self.counts[level].setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.counts[level].setToolTip("Triangles")
            grid.addWidget(self.counts[level], row, 2)
        self.level = QComboBox()
        self.level.setToolTip("Look at the simpler models in the views. Your own model comes back with High,\nor when you leave this tab")
        for level in ("high", *LEVELS, "physics"):
            self.level.addItem(NAMES[level], level)
        self.level.currentIndexChanged.connect(lambda _index: tools.set_level(self.level.currentData()))
        grid.addWidget(QLabel("Show in Views"), 5, 0)
        grid.addWidget(self.level, 5, 1, 1, 2)
        grid.setColumnStretch(1, 1)
        layout.addLayout(grid)
        self.note = QLabel()
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.send = _button("Export for Upload…", "Save the model with its LOD and physics files, ready for the Viewer", tools.export)
        self.drop = _button("Remove LOD and Physics", "Forget these settings. The Viewer then makes its own LOD models", tools.remove)
        layout.addWidget(self.send)
        layout.addWidget(self.drop)
        self.refresh()

    def settings(self) -> dict:
        return {**{level: share.value() for level, share in self.shares.items()}, "physics": self.shape.currentData()}

    def refresh(self):
        scene, items = self.tools.window.scene, self.tools.items()
        stored = next((scene.objects[item].upload for item in items if scene.objects[item].upload is not None), None)
        known = tuple(items), repr(stored and sorted(stored.items()))
        if known != self._known:  # do not undo what is being typed
            self._known = known
            values = stored or DEFAULTS
            for level, share in self.shares.items():
                with QSignalBlocker(share):
                    share.setValue(values[level])
            with QSignalBlocker(self.shape):
                self.shape.setCurrentIndex(self.shape.findData(values["physics"]))
        with QSignalBlocker(self.level):
            self.level.setCurrentIndex(self.level.findData(self.tools.level))
        self.make.setEnabled(bool(items))
        self.send.setEnabled(bool(items))
        self.drop.setEnabled(stored is not None)
        self._note()

    def _note(self):
        tools, items = self.tools, self.tools.items()
        objects = [tools.window.scene.objects[item] for item in items]
        made = [tools.made(item) for item in items]
        ready = bool(items) and all(item is not None for item in made)
        for level, label in self.counts.items():
            label.setText(f"{sum(item.triangles(level) for item in made):,}" if ready else "")
        self.shape.setToolTip(_SHAPE_TIPS[self.shape.currentData()])
        if not items:
            text = "Select a model first."
        elif not ready:
            text = ("Click Make LOD and Physics to see the triangles and the land impact."
                    if any(item.upload is not None for item in objects) else "Not made yet. Click Make LOD and Physics.")
        elif any({**item.upload} != self.settings() for item in objects):
            text = "You changed the settings. Click Make LOD and Physics again."
        else:
            cost = land_impact(made)
            text = (f"Land impact on OpenSim: {cost['opensim']}, one for each object.\n"
                    f"On Second Life: about {cost['weighted']}{' when linked together' if len(items) > 1 else ''} "
                    f"(download {cost['download']:.1f}, physics {cost['physics']:.1f}, server {cost['server']:.1f}).")
            for obj, item in zip(objects, made):
                text += "".join(f"\n{obj.name}: {remark}" for remark in remarks(item))
                if self.settings()["physics"] != "surface" and any(
                        modifier["type"] == "wall" and modifier["parameters"]["openings"] for modifier in obj.modifiers):
                    text += (f"\n{obj.name}: this physics shape closes the doorways. Choose Follow the Model, "
                             "so avatars can walk through them.")
        self.note.setText(text)
