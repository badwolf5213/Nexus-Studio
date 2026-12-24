# SPDX-License-Identifier: GPL-2.0-or-later
"""Shortcuts that keep editing quick must never show, keep or restore anything stale."""

import copy
import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from nexus_studio.gpu_viewport import MeshDisplayCache, build_mesh_geometry
from nexus_studio.operations import OperationEngine
from nexus_studio.rigging import RiggingError, UnresolvedSkinData
from nexus_studio.scene import MeshData, Scene, SceneError
from nexus_studio.viewport import ViewportLayout
from nexus_studio.viewport_render import pick_scene, project_world_point


class DisplayCacheTests(unittest.TestCase):
    def test_cached_drawing_follows_every_kind_of_mesh_change(self):
        scene, cache = Scene(), MeshDisplayCache()
        ball = scene.add_sphere("Ball", 1.0, segments=12, rings=6)
        view = ViewportLayout().viewports[0]

        def check(label):
            with self.subTest(label):
                self.assertEqual(build_mesh_geometry(scene, view),
                                 build_mesh_geometry(scene, view, cache=cache))

        check("first")
        ball.mesh.vertices[3] = (5.0, 5.0, 5.0)
        check("vertex replaced in place")
        ball.mesh.faces[2] = tuple(reversed(ball.mesh.faces[2]))
        check("face replaced in place")
        ball.modifiers = [{"id": "m", "type": "subdivision", "enabled": True, "parameters": {"levels": 1}}]
        with patch.object(Scene, "validate"):
            check("modifier added")
            ball.mesh.vertices[4] = (-5.0, 5.0, 5.0)
            check("vertex under a modifier")
            ball.modifiers[0]["parameters"]["levels"] = 2
            check("modifier setting changed in place")
            ball.modifiers = []
        ball.mesh.face_smoothing = [0] * len(ball.mesh.faces)
        check("made sharp")
        ball.mesh.faces.pop()
        ball.mesh.face_smoothing.pop()
        check("face removed")

    def test_vertex_and_edge_picking_match_the_screen(self):
        scene = Scene()
        box = scene.add_box("Box", (2, 2, 2))
        view = next(item for item in ViewportLayout().viewports if item.view_type == "perspective")
        view.distance = 8.0
        points = [project_world_point(view, 500, 400, vertex) for vertex in box.mesh.vertices]
        nearest = min(range(8), key=lambda index: points[index][1])
        scene.set_component_selection(box.id, "vertex", [])
        self.assertEqual((box.id, nearest), pick_scene(scene, view, 500, 400, *points[nearest][0], "vertex"))
        self.assertIsNone(pick_scene(scene, view, 500, 400, 1, 1, "vertex"))
        scene.set_component_selection(box.id, "edge", [])
        edge = next(item for item in sorted(box.mesh.edges) if nearest in item)
        middle = [(points[edge[0]][0][axis] + points[edge[1]][0][axis]) / 2 for axis in (0, 1)]
        self.assertEqual((box.id, edge), pick_scene(scene, view, 500, 400, *middle, "edge"))
        self.assertIsNone(pick_scene(scene, view, 500, 400, 1, 1, "edge"))


class RepeatedValidationTests(unittest.TestCase):
    def _mesh(self):
        mesh = MeshData([(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (1.0, 1.0, 0.0), (0.0, 1.0, 0.0)],
                        [(0, 1, 2), (0, 2, 3)],
                        {"UV": [[(0.0, 0.0), (1.0, 0.0), (1.0, 1.0)], [(0.0, 0.0), (1.0, 1.0), (0.0, 1.0)]]}, "UV")
        mesh.validate()
        return mesh

    def test_a_checked_mesh_still_rejects_later_damage(self):
        def damage(change):
            mesh = self._mesh()
            change(mesh)
            for _attempt in range(2):
                with self.assertRaises(SceneError):
                    mesh.validate()

        damage(lambda mesh: mesh.vertices.__setitem__(1, (float("nan"), 0.0, 0.0)))
        damage(lambda mesh: mesh.vertices.append(None))
        damage(lambda mesh: mesh.vertices.pop())
        damage(lambda mesh: mesh.faces.__setitem__(1, (0, 0, 1)))
        damage(lambda mesh: mesh.faces.append((0, 1, 9)))
        damage(lambda mesh: mesh.uv_maps["UV"][1].pop())
        damage(lambda mesh: mesh.uv_maps["UV"][1].__setitem__(0, (float("inf"), 0.0)))
        damage(lambda mesh: mesh.uv_maps["UV"].pop())

    def test_items_that_can_change_in_place_are_always_rechecked(self):
        mesh = self._mesh()
        mesh.vertices[0] = [0.0, 0.0, 0.0]
        mesh.uv_maps["UV"][0][0] = [0.0, 0.0]
        mesh.validate()
        mesh.vertices[0][1] = float("nan")
        with self.assertRaises(SceneError):
            mesh.validate()
        mesh.vertices[0] = (0.0, 0.0, 0.0)
        mesh.uv_maps["UV"][0][0][1] = float("nan")
        with self.assertRaises(SceneError):
            mesh.validate()

    def test_copies_do_not_carry_the_record_of_checked_items(self):
        mesh = self._mesh()
        self.assertNotIn("_checked", copy.deepcopy(mesh).__dict__)
        self.assertEqual(mesh, copy.deepcopy(mesh))


class ImportedSkinReuseTests(unittest.TestCase):
    def _skin(self, raw=False):
        return UnresolvedSkinData(
            [["Hip", "Knee"]], [{0: 1.0}, {1: 0.5}, {}], "Needs review",
            raw_weight_records=[[[0, 1.0]], [[1, 0.5]], []] if raw else None)

    def test_replaced_weights_are_counted_and_checked_again(self):
        skin = self._skin()
        skin.validate(3)
        self.assertEqual(2, skin.weight_summary()["weighted_vertices"])
        self.assertIs(skin.weight_summary(), skin.weight_summary())
        skin.indexed_weights[2] = {0: 0.25}
        self.assertEqual((3, 0), (skin.weight_summary()["weighted_vertices"],
                                  skin.weight_summary()["uncovered_vertices"]))
        skin.validate(3)
        skin.indexed_weights[2] = {0: float("nan")}
        self.assertEqual(1, skin.weight_summary()["nonfinite_weights"])
        for _attempt in range(2):
            with self.assertRaises(RiggingError):
                skin.validate(3)

    def test_every_later_kind_of_damage_is_still_rejected(self):
        def damage(change, raw=False):
            skin = self._skin(raw)
            skin.validate(3)
            change(skin)
            for _attempt in range(2):
                with self.assertRaises(RiggingError):
                    skin.validate(3)

        damage(lambda skin: skin.group_maps[0].pop())
        damage(lambda skin: skin.group_maps[0].__setitem__(1, "hip"))
        damage(lambda skin: skin.indexed_weights.pop())
        damage(lambda skin: skin.indexed_weights.__setitem__(0, {5: 1.0}))
        damage(lambda skin: skin.raw_weight_records.pop(), raw=True)
        damage(lambda skin: skin.raw_weight_records.__setitem__(1, [[1, 0.25]]), raw=True)
        damage(lambda skin: setattr(skin, "raw_weight_records", [[], [], []]))
        damage(lambda skin: setattr(skin, "review_decisions", [{}]))

    def test_added_raw_records_and_copies_are_worked_out_again(self):
        skin = self._skin()
        self.assertEqual(0, skin.weight_summary()["duplicate_records"])
        skin.raw_weight_records = [[[0, 0.5], [0, 0.5]], [[1, 0.5]], []]
        self.assertEqual(1, skin.weight_summary()["duplicate_records"])
        skin.validate(3)
        copied = copy.deepcopy(skin)
        self.assertEqual(skin, copied)
        self.assertFalse([name for name in copied.__dict__ if name.startswith("_kept_")])


class SharedUndoTests(unittest.TestCase):
    def test_moving_a_detailed_object_does_not_store_its_geometry_again(self):
        scene = Scene()
        ball = scene.add_sphere("Ball", 1.0, segments=48, rings=24)
        engine = OperationEngine(scene)
        states = [scene.to_dict()]
        engine.execute("move_object", {"object_id": ball.id, "delta": (1, 0, 0)})
        states.append(scene.to_dict())
        once = engine.undo_storage_bytes
        for _step in range(5):
            engine.execute("move_object", {"object_id": ball.id, "delta": (1, 0, 0)})
            states.append(scene.to_dict())
        self.assertLess(engine.undo_storage_bytes, once * 1.5)
        engine.execute("solidify_mesh", {"object_id": ball.id, "thickness": 0.1})
        states.append(scene.to_dict())
        self.assertNotEqual(states[-2]["objects"][0]["mesh"], states[-1]["objects"][0]["mesh"])
        for state in reversed(states[:-1]):
            self.assertTrue(engine.undo())
            self.assertEqual(state, scene.to_dict())
        for state in states[1:]:
            self.assertTrue(engine.redo())
            self.assertEqual(state, scene.to_dict())

    def test_undo_still_refuses_after_an_outside_geometry_change(self):
        scene = Scene()
        box = scene.add_box("Box", (1, 1, 1))
        engine = OperationEngine(scene)
        engine.execute("move_object", {"object_id": box.id, "delta": (1, 0, 0)})
        box.mesh.vertices[0] = (9.0, 9.0, 9.0)
        with self.assertRaisesRegex(ValueError, "outside the operation engine"):
            engine.undo()

    def test_settings_changed_in_place_are_not_mistaken_for_unchanged(self):
        scene = Scene()
        box = scene.add_box("Box", (1, 1, 1))
        box.source_metadata = {"note": "one"}
        engine = OperationEngine(scene)
        engine.execute("move_object", {"object_id": box.id, "delta": (1, 0, 0)})
        box.source_metadata["note"] = "two"
        engine.execute("move_object", {"object_id": box.id, "delta": (1, 0, 0)})
        self.assertTrue(engine.undo())
        self.assertEqual("two", scene.objects[box.id].source_metadata["note"])


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "PySide6 is an optional desktop dependency")
class SceneExplorerTests(unittest.TestCase):
    """Rebuilding the list during a click on it crashed the program."""

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import QStandardPaths
        from PySide6.QtWidgets import QApplication
        QStandardPaths.setTestModeEnabled(True)
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from PySide6.QtCore import QSettings
        from nexus_studio.qt_app import NexusMainWindow
        self.directory = tempfile.TemporaryDirectory()
        settings = QSettings(str(Path(self.directory.name) / "settings.ini"), QSettings.Format.IniFormat)
        with patch("nexus_studio.qt_app.QSettings", return_value=settings):
            self.window = NexusMainWindow()
        self.window._confirm_discard = lambda: True
        self.parent = self.window.scene.add_box("Body", (1, 1, 1))
        self.child = self.window.scene.add_box("Hair", (1, 1, 1))
        self.child.parent_id = self.parent.id
        self.window.refresh_scene()

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()
        self.directory.cleanup()

    def test_clicking_checkboxes_and_names_keeps_the_same_entries(self):
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest
        self.window.show()
        self.app.processEvents()
        tree, items = self.window.explorer, dict(self.window._explorer_items)
        checked = Qt.CheckState.Checked

        def click(object_id, x):
            row = tree.visualItemRect(items[object_id])
            QTest.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                             QPoint(row.left() + x, row.center().y()))

        for hidden in (True, False, True):
            click(self.parent.id, 8)
            self.assertEqual(hidden, self.window.scene.objects[self.parent.id].hidden)
            self.assertEqual(not hidden, items[self.child.id].checkState(0) == checked)
        click(self.child.id, 8)  # showing a child also shows its parent
        self.assertFalse(self.window.scene.objects[self.parent.id].hidden)
        click(self.child.id, 40)
        self.assertEqual([self.child.id], self.window.scene.selected_object_ids)
        self.assertEqual(items, self.window._explorer_items)

    def test_refused_change_puts_the_checkbox_back(self):
        from PySide6.QtCore import Qt
        with patch.object(self.window, "report_error"):
            self.window._read_only_assets = True
            item = self.window._explorer_items[self.parent.id]
            item.setCheckState(0, Qt.CheckState.Unchecked)
        self.window._read_only_assets = False
        self.assertEqual(Qt.CheckState.Checked, item.checkState(0))

    def test_bone_matching_table_follows_the_mesh_and_the_skeleton(self):
        window, scene = self.window, self.window.scene
        rig = scene.create_skeleton("Rig")
        root = rig.bones[0]
        for item, names in ((self.parent, [root.name, "Other"]), (self.child, ["Lone"])):
            item.unresolved_skin = UnresolvedSkinData(
                [names], [{0: 1.0} for _ in item.mesh.vertices], "Needs review")
        table = window.unresolved_group_table

        def rows(active):
            scene.set_active(active.id)
            window.refresh_scene()
            return [(table.item(row, 1).text(), table.cellWidget(row, 2).currentData(),
                     bool(table.item(row, 1).toolTip())) for row in range(table.rowCount())]

        expected = [(root.name, root.id, False), ("Other", None, True)]
        self.assertEqual(expected, rows(self.parent))
        chooser = table.cellWidget(0, 2)
        self.assertEqual(expected, rows(self.parent))
        self.assertIs(chooser, table.cellWidget(0, 2))  # nothing changed, so nothing was rebuilt
        self.parent.unresolved_skin.indexed_weights[0] = {1: 1.0}
        self.assertEqual([(root.name, root.id, False), ("Other", None, False)], rows(self.parent))
        self.assertEqual([("Lone", None, False)], rows(self.child))
        old_name, root.name = root.name, "Lone"
        self.assertEqual([("Lone", root.id, False)], rows(self.child))
        self.assertEqual([(old_name, None, False), ("Other", None, False)], rows(self.parent))
        self.parent.unresolved_skin = self.child.unresolved_skin = None
        self.assertEqual([], rows(self.parent))

    def test_list_follows_new_removed_and_renamed_objects(self):
        window, scene = self.window, self.window.scene
        window._run("create_box", {"name": "New", "dimensions": (1, 1, 1)})
        self.assertEqual(set(scene.objects), set(window._explorer_items))
        window.engine.undo()
        window.refresh_scene()
        self.assertEqual(set(scene.objects), set(window._explorer_items))
        self.assertEqual(1, window.explorer.topLevelItemCount())
        scene.objects[self.parent.id].name = "Torso"
        window.refresh_scene()
        self.assertEqual("Torso", window._explorer_items[self.parent.id].text(0))


if __name__ == "__main__":
    unittest.main()
