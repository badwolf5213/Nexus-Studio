# SPDX-License-Identifier: GPL-2.0-or-later
"""The main prim: chosen once, and first in every file that is made for an upload."""

from __future__ import annotations

import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from nexus_studio.collada_export import export_collada
from nexus_studio.fbx_export import export_fbx
from nexus_studio.groups import group_objects
from nexus_studio.main_prim import main_of, set_main, upload_names
from nexus_studio.obj_io import export_obj
from nexus_studio.operations import OperationEngine
from nexus_studio.scene import Scene, SceneError
from nexus_studio.upload_models import DEFAULTS, companions, export_versions


def root_in_firestorm(names):
    """The part Firestorm sends first: the last one of its list, which runs from high to low names."""
    return sorted(names, key=lambda name: name.encode(), reverse=True)[-1]


class MainPrimTests(unittest.TestCase):
    def setUp(self):
        self.scene = Scene()
        self.ids = [self.scene.add_box(name, (1.0, 1.0, 1.0)).id for name in ("Door", "Roof", "Walls", "floor 1")]
        self.floor = self.ids[3]
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def parts(self, path):
        text = path.read_text(encoding="utf-8")
        nodes = re.findall(r'<node id="node-\d+" name="([^"]+)">', text)
        self.assertEqual(nodes, re.findall(r'<geometry id="[^"]+" name="([^"]+)">', text))
        return nodes, re.findall(r"</instance_geometry>.*?<display_name>([^<]+)<", text, re.S)

    def test_the_main_prim_is_first_for_every_viewer(self):
        self.assertEqual("Door", self.parts(export_collada(self.folder / "a.dae", self.scene, tuple(self.ids)))[0][0])
        set_main(self.scene, self.floor, True)
        names, shown = self.parts(export_collada(self.folder / "b.dae", self.scene, tuple(self.ids)))
        self.assertEqual("A-floor_1", names[0])
        self.assertEqual(names[0], root_in_firestorm(names))
        self.assertEqual(["floor 1", "Door", "Roof", "Walls"], shown)  # its own name comes back into Nexus

    def test_lod_and_physics_files_use_the_same_names(self):
        set_main(self.scene, self.floor, True)
        for item in self.ids:
            self.scene.objects[item].upload = dict(DEFAULTS)
        path = self.folder / "house.dae"
        names = self.parts(export_collada(path, self.scene, tuple(self.ids)))[0]
        written = export_versions(path, self.scene, tuple(self.ids))
        self.assertEqual(len(companions(path)), len(written))
        for made in written:
            self.assertEqual(names, self.parts(made)[0])

    def test_other_files_start_with_it_too(self):
        set_main(self.scene, self.floor, True)
        text = export_obj(self.folder / "a.obj", self.scene, tuple(self.ids)).read_text(encoding="utf-8")
        self.assertEqual("floor 1", re.search(r"^o (.+)$", text, re.M)[1].strip())
        payload = export_fbx(self.folder / "a.fbx", self.scene, tuple(self.ids)).read_bytes()
        self.assertLess(payload.index(b"floor 1\x00\x01Model"), payload.index(b"Door\x00\x01Model"))

    def test_names_sort_first_and_are_all_different(self):
        for names in (["Walls", "Attic", "A", "AB"], ["A", "A-", "B-A", "B-A-"], ["b", "a", "a", "a_2"], ["_1", "Z"],
                      ["Same", "Same"], ["A-A", "A-A", "A"]):
            with self.subTest(names):
                made = upload_names(names, True)
                self.assertEqual(len(names), len(set(made)))
                self.assertEqual(made[0], root_in_firestorm(made))
        self.assertEqual(["Attic", "Walls"], upload_names(["Attic", "Walls"], True))
        self.assertEqual(["Walls", "Attic"], upload_names(["Walls", "Attic"], False))
        self.assertEqual(["Leg", "Leg_2"], upload_names(["Leg", "Leg"], False))

    def test_every_group_has_one(self):
        scene = self.scene
        house = group_objects(scene, self.ids[:2])
        set_main(scene, self.ids[0], True)
        set_main(scene, self.floor, True)
        self.assertEqual([True, False, False, True], [scene.objects[item].main_prim for item in self.ids])
        set_main(scene, self.ids[1], True)
        self.assertEqual([False, True, False, True], [scene.objects[item].main_prim for item in self.ids])
        with self.assertRaisesRegex(SceneError, "group"):
            set_main(scene, house, True)
        set_main(scene, self.ids[1], False)
        self.assertIsNone(main_of(scene, self.ids[:2]))

    def test_the_parent_of_all_others_counts_without_choosing(self):
        for item in self.ids[:2]:
            self.scene.set_parent(item, self.floor, keep_world=True)
        self.assertIsNone(main_of(self.scene, self.ids))  # the walls stand apart
        self.scene.set_parent(self.ids[2], self.ids[0], keep_world=True)
        self.assertEqual(self.floor, main_of(self.scene, self.ids))
        set_main(self.scene, self.ids[1], True)
        self.assertEqual(self.ids[1], main_of(self.scene, self.ids))

    def test_it_is_saved_and_can_be_undone(self):
        engine = OperationEngine(self.scene)
        before = self.scene.to_dict()
        engine.execute("set_main_prim", {"object_id": self.floor, "on": True})
        again = Scene.from_dict(engine.scene.to_dict())
        self.assertTrue(again.objects[self.floor].main_prim)
        engine.undo()
        self.assertEqual(before, engine.scene.to_dict())


class WindowTests(unittest.TestCase):
    def setUp(self):
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QApplication
        self.app = QApplication.instance() or QApplication([])
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.settings = QSettings(str(Path(folder.name) / "s.ini"), QSettings.Format.IniFormat)
        self.window = self.open()

    def open(self):
        from nexus_studio.qt_app import NexusMainWindow
        with patch("nexus_studio.qt_app.QSettings", return_value=self.settings):
            window = NexusMainWindow()
        window._confirm_discard = lambda: True
        self.addCleanup(self.close, window)
        return window

    def close(self, window):
        window.close()
        window.deleteLater()
        self.app.processEvents()

    def boxes(self):
        window = self.window
        ids = [window.scene.add_box(name, (1.0, 1.0, 1.0)).id for name in ("Walls", "Floor")]
        window.scene.set_object_selection([ids[1]], ids[1])
        window.refresh_scene()
        return ids

    def test_choosing_with_the_button_and_the_menu(self):
        window, panel = self.window, self.window.main_prim_panel
        self.assertFalse(panel.make.isEnabled())
        walls, floor = self.boxes()
        panel.make.click()
        self.assertTrue(window.scene.objects[floor].main_prim)
        self.assertIn("[Main]", window._explorer_items[floor].text(0))
        self.assertFalse(panel.make.isEnabled())
        window.scene.set_object_selection([walls, floor], walls)
        window.refresh_scene()
        self.assertIn("Floor will be the main prim", panel.note.text())
        menu = window.object_context_menu(walls)
        next(action for action in menu.actions() if action.text() == "Make Main Prim").trigger()
        self.assertEqual((True, False), tuple(window.scene.objects[item].main_prim for item in (walls, floor)))
        window.undo()
        self.assertTrue(window.scene.objects[floor].main_prim)
        window.scene.set_object_selection([floor], floor)
        window.refresh_scene()
        panel.drop.click()
        self.assertFalse(window.scene.objects[floor].main_prim)

    def test_the_uv_editor_is_a_window_of_its_own(self):
        window, editor = self.window, self.window.uv_window
        self.boxes()
        self.assertTrue(editor.isWindow())
        self.assertTrue(editor.isHidden())
        self.assertTrue(editor.isAncestorOf(window.uv_tools.unwrap_panel))
        self.assertNotIn("UV Editor", window._docks)
        middle = window.centralWidget().size()
        with patch.object(window.uv_tools, "_start", side_effect=lambda _title, task, done: done(
                task(lambda *_: None, lambda: False))):
            window.uv_tools.auto_unwrap()
        self.assertFalse(editor.isHidden())
        self.assertTrue(editor.toggle.isChecked())
        self.assertEqual(middle, window.centralWidget().size())  # nothing in Nexus gave up room
        editor.resize(1300, 700)
        editor.close()
        self.assertFalse(editor.toggle.isChecked())
        editor.toggle.trigger()
        self.assertFalse(editor.isHidden())
        window.close()
        self.assertTrue(editor.isHidden())
        other = self.open()
        other.open_uv_editor()
        self.assertEqual(700, other.uv_window.height())
        other.reset_workspace()
        self.assertTrue(other.uv_window.isHidden())
        other.open_uv_editor()
        self.assertNotEqual(700, other.uv_window.height())


if __name__ == "__main__":
    unittest.main()
