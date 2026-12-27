# SPDX-License-Identifier: GPL-2.0-or-later
"""Select All and None, Cut, Copy and Paste, and Drop to Ground: the everyday part of the Edit menu."""

from __future__ import annotations

from PySide6.QtWidgets import QMenu

from . import clipboard

ALL_TIP = "Select every object in sight. While you edit points, edges or polygons: all of those (Ctrl+A)"
NONE_TIP = "Select nothing (Ctrl+D)"
INVERT_TIP = "Select everything that is not selected now, and drop the rest (Ctrl+I)"
CUT_TIP = "Take the selected objects away, to paste them somewhere else (Ctrl+X)"
COPY_TIP = "Remember the selected objects, to paste them here or in another project (Ctrl+C)"
PASTE_TIP = "Add the objects you copied or cut (Ctrl+V)"
DROP_TIP = "Move the selected objects straight up or down until their lowest point is on the ground"


def _count(number: int) -> str:
    return f"{number} object{'' if number == 1 else 's'}"


class SelectTools:
    """One per window. What was copied stays here while other projects are opened."""

    def __init__(self, window):
        self.window = window
        self.clip = None  # see clipboard.take
        self.pictures = {}  # asset ID: (the file, what kind it is)
        self.turn = 0  # how often it was pasted, so that copies do not end up in each other
        self.paste_actions = []

    # -- selecting -----------------------------------------------------------

    def _select(self, change):
        window = self.window
        if window._move_drag is not None:
            return
        try:
            change()
        except ValueError as exc:
            window.statusBar().showMessage(f"{exc}.", 5000)
            return
        window.mark_dirty()  # as with a click
        window.refresh_scene()
        window.statusBar().showMessage(self._selected(), 4000)

    def _selected(self) -> str:
        scene = self.window.scene
        if scene.selection_mode == "object":
            number = len(scene.selected_object_ids)
            return f"{_count(number)} selected" if number else "Nothing is selected"
        number, name = {"vertex": (len(scene.selected_vertex_indices), "point"), "edge": (len(scene.selected_edges), "edge"),
                        "face": (len(scene.selected_face_indices), "polygon")}[scene.selection_mode]
        return f"{number:,} {name}{'' if number == 1 else 's'} selected" if number else "Nothing is selected"

    def select_all(self):
        window = self.window
        cage = window.drag_tools.ffd
        if window.drag_tools.tool == "ffd" and cage.drag is None and cage.item() is not None:
            cage.chosen = set(range(cage.item()["parameters"]["size"] ** 3))
            window._refresh_transform_preview()
        elif window._whole_part == "border" and window.scene.selection_mode == "edge":
            window.select_open_borders()
        else:
            self._select(window.scene.select_all)

    def select_none(self):
        cage = self.window.drag_tools.ffd
        if self.window.drag_tools.tool == "ffd" and cage.drag is None:
            cage.chosen = set()
            self.window._refresh_transform_preview()
        else:
            self._select(self.window.scene.select_none)

    # -- cut, copy and paste -------------------------------------------------

    def _whole(self) -> list[str]:
        """The selected objects, or none with the reason shown."""
        window, scene = self.window, self.window.scene
        if scene.selection_mode != "object":
            window.statusBar().showMessage(
                "Cut and Copy work on whole objects. For points, edges and polygons, go back to Object first (6). "
                "To copy polygons, use the Copy button above the views.", 9000)
            return []
        chosen = [item for item in scene.selected_object_ids if item in scene.objects]
        if not chosen:
            window.statusBar().showMessage("Select the objects first.", 5000)
        return chosen

    def copy(self, message: str = "Copied {}. Paste (Ctrl+V) adds {} here or in another project.") -> bool:
        window, chosen = self.window, self._whole()
        if not chosen or window._move_drag is not None:
            return False
        try:
            clip = clipboard.take(window.scene, chosen)
        except ValueError as exc:
            window.report_error(str(exc))
            return False
        self.clip, self.turn = clip, 0
        self.pictures = {item: (window._project_assets[item], window._project_media_types.get(item, ""))
                         for item in clipboard.pictures_in(clip) if item in window._project_assets}
        self.refresh()
        number = len(clip["roots"])
        name = window.scene.objects[clip["roots"][0]].name if number == 1 else _count(number)
        window.statusBar().showMessage(message.format(name, "it" if number == 1 else "them"), 7000)
        return True

    def cut(self):
        window = self.window
        kept = self.clip, self.pictures, self.turn
        if not self.copy():
            return
        roots, name = self.clip["roots"], window.scene.objects[self.clip["roots"][0]].name
        window._delete_objects(roots)
        if any(item in window.scene.objects for item in roots):  # protected: it was refused, and said so
            self.clip, self.pictures, self.turn = kept
            self.refresh()
            return
        number = len(roots)
        window.statusBar().showMessage(f"Cut {name if number == 1 else _count(number)}. "
                                       f"Paste (Ctrl+V) brings {'it' if number == 1 else 'them'} back.", 7000)

    def paste(self):
        window = self.window
        if self.clip is None:
            window.statusBar().showMessage("Copy or cut an object first.", 5000)
            return
        if window._move_drag is not None or not window._ensure_editable():
            return
        window._leave_view_tools()
        new = [item for item in self.pictures if item not in window._project_assets]
        try:
            for item in new:
                window._store_asset(item, *self.pictures[item])
        except ValueError as exc:
            window.report_error(str(exc))
            result = None
        else:
            result = window._run("paste_objects", {"clip": self.clip, "turn": self.turn + 1})
        if result is None:
            for item in new:
                window._remove_unreferenced_asset(item)
            return
        beside = all(item in window.scene.objects for item in self.clip["roots"])
        self.turn = self.turn + 1 if beside else 0
        number = result.details["pasted_count"]
        where = "beside the original" if beside else "in its old place"
        text = f"Pasted {_count(number)} {where if number == 1 else where.replace('original', 'originals').replace('its old place', 'their old places')}."
        if result.details["unbound"]:
            text += (f" {result.details['unbound'][0]} came without its bone weights, because its skeleton is not in "
                     "this project.")
        window.statusBar().showMessage(text, 12000 if result.details["unbound"] else 6000)

    # -- the ground ----------------------------------------------------------

    def drop(self):
        window, scene = self.window, self.window.scene
        chosen = [item for item in scene.selected_object_ids if item in scene.objects]
        if not chosen:
            window.statusBar().showMessage("Select the objects to put on the ground first.", 5000)
            return
        if window._run("drop_to_ground", {"object_ids": chosen}) is not None:
            window.statusBar().showMessage(
                f"{scene.objects[chosen[0]].name if len(chosen) == 1 else _count(len(chosen))} "
                f"{'stands' if len(chosen) == 1 else 'stand'} on the ground.", 4000)

    # -- menus ---------------------------------------------------------------

    def _add(self, menu: QMenu, label: str, action, tip: str, key: str = ""):
        made = menu.addAction(f"{label}\t{key}" if key else label, action)
        made.setToolTip(tip)
        return made

    def fill_edit_menu(self, menu: QMenu):
        menu.setToolTipsVisible(True)
        self._add(menu, "Cut", self.cut, CUT_TIP, "Ctrl+X")
        self._add(menu, "Copy", self.copy, COPY_TIP, "Ctrl+C")
        self.paste_actions.append(self._add(menu, "Paste", self.paste, PASTE_TIP, "Ctrl+V"))
        menu.addSeparator()
        self._add(menu, "Select All", self.select_all, ALL_TIP, "Ctrl+A")
        self._add(menu, "Select None", self.select_none, NONE_TIP, "Ctrl+D")
        self._add(menu, "Select Invert", self.window.invert_selection, INVERT_TIP, "Ctrl+I")
        menu.addSeparator()
        self._add(menu, "Drop to Ground", self.drop, DROP_TIP)
        self.refresh()

    def fill_object_menu(self, menu: QMenu, object_id: str):
        """For a right-click on an object. It works on the whole selection when the object is part of it."""
        def on(action):
            def run():
                scene = self.window.scene
                if object_id not in scene.objects:
                    return
                if object_id not in scene.selected_object_ids or scene.selection_mode != "object":
                    scene.set_object_selection([object_id], object_id)
                    self.window.refresh_scene()
                action()
            return run
        self._add(menu, "Cut", on(self.cut), CUT_TIP)
        self._add(menu, "Copy", on(self.copy), COPY_TIP)
        self._add(menu, "Paste", self.paste, PASTE_TIP).setEnabled(self.clip is not None)
        self._add(menu, "Drop to Ground", on(self.drop), DROP_TIP)

    def fill_empty_menu(self, menu: QMenu) -> QMenu:
        """For a right-click beside every object."""
        if self.clip is not None:
            self._add(menu, "Paste", self.paste, PASTE_TIP)
        if self.window.scene.selectable_objects():
            self._add(menu, "Select All", self.select_all, ALL_TIP)
        return menu

    def refresh(self):
        for action in self.paste_actions:
            action.setEnabled(self.clip is not None)
