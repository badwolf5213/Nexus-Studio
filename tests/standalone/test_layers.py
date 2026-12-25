# SPDX-License-Identifier: GPL-2.0-or-later
"""Freeze and layers: what can be selected, shown and changed, saving, undo, and the Layers list."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from nexus_studio import layers
from nexus_studio.gpu_viewport import build_mesh_geometry
from nexus_studio.operations import OperationEngine, OperationError
from nexus_studio.scene import Scene, SceneError
from nexus_studio.scene_project import load_scene_project, save_scene_project
from nexus_studio.viewport import _default_view
from nexus_studio.viewport_render import hidden_object_ids, pick_scene, project_scene
from tests.standalone import test_line_models
from tests.standalone.test_line_models import HAS_QT


class LayerTests(unittest.TestCase):
    def setUp(self):
        self.engine = OperationEngine(Scene())
        self.scene = self.engine.scene

    def _run(self, operation, **values):
        return self.engine.execute(operation, values)

    def _box(self, name="b"):
        return self._run("create_box", name=name, dimensions=(1.0, 1.0, 1.0)).created_object_ids[0]

    def _layer(self, *objects, **more):
        return self._run("add_layer", object_ids=list(objects), **more).details["layer_id"]

    def _pick(self, mode="object"):
        return pick_scene(self.scene, _default_view("top"), 400, 400, 200, 200, mode)

    def test_projects_without_layers_are_saved_as_before(self):
        self._box()
        plain = self.scene.to_dict()
        self.assertFalse({"layers", "active_layer_id"} & set(plain))
        self.assertFalse({"frozen", "layer"} & set(plain["objects"][0]))
        self._run("change_layer", layer_id="main", settings={"hidden": True})
        self._run("change_layer", layer_id="main", settings={"hidden": False})
        self.assertEqual(plain["objects"], self.scene.to_dict()["objects"])
        self.assertNotIn("layers", self.scene.to_dict())

    def test_frozen_objects_are_seen_but_not_picked_or_selected(self):
        low, high = self._box("low"), self._box("high")
        self.scene.objects[high].position = (0.0, 0.0, 3.0)
        self.assertEqual(high, self._pick())
        self._run("set_active_object", object_id=high)
        self._run("set_objects_frozen", object_ids=[high], frozen=True)
        self.assertEqual(([], None), (self.scene.selected_object_ids, self.scene.active_object_id))
        self.assertEqual(low, self._pick())  # the click goes through
        self.assertEqual(low, self._pick("face")[0])
        self.assertNotIn(high, hidden_object_ids(self.scene))
        self._run("select_objects", object_ids=[low, high], active_object_id=high)
        self.assertEqual(([low], low), (self.scene.selected_object_ids, self.scene.active_object_id))
        self._run("set_active_object", object_id=low)
        self._run("invert_selection")
        self.assertEqual([], self.scene.selected_object_ids)
        with self.assertRaises(SceneError):
            self.scene.set_component_selection(high, "face", [0])
        self._run("unfreeze_all")
        self.assertEqual(high, self._pick())

    def test_frozen_objects_refuse_changes_with_a_way_out(self):
        item = self._box()
        self._run("set_objects_frozen", object_ids=[item], frozen=True)
        before = self.scene.to_dict()
        for operation, more in (("delete_object", {}), ("set_shape", {"settings": {"width": 3.0}})):
            with self.assertRaisesRegex(OperationError, "is frozen.*Unfreeze"):
                self._run(operation, object_id=item, **more)
        self.assertEqual(before, self.scene.to_dict())
        self._run("unfreeze_all")
        room = self._layer(item, name="Room")
        self._run("change_layer", layer_id=room, settings={"frozen": True})
        with self.assertRaisesRegex(OperationError, "layer Room"):
            self._run("delete_object", object_id=item)
        with self.assertRaisesRegex(OperationError, "frozen"):
            self._run("move_to_layer", object_ids=[item], layer_id="main")

    def test_children_and_groups_follow(self):
        one, two = self._box("one"), self._box("two")
        self._run("group_objects", object_ids=[one, two])
        head = self.scene.active_object_id
        self._run("set_objects_frozen", object_ids=[head], frozen=True)
        self.assertEqual({head, one, two}, layers.frozen_object_ids(self.scene))
        self.assertIsNone(self._pick())
        self._run("set_objects_frozen", object_ids=[one], frozen=False)  # frees the group that kept it frozen
        self.assertEqual(set(), layers.frozen_object_ids(self.scene))
        self._run("set_objects_frozen", object_ids=[two], frozen=True)
        with self.assertRaisesRegex(OperationError, "two is frozen"):
            self._run("delete_object", object_id=head)
        self._run("unfreeze_all")
        walls = self._layer(head)
        self.assertEqual({walls}, {obj.layer for obj in self.scene.objects.values()})
        self._run("change_layer", layer_id=walls, settings={"hidden": True})
        self.assertEqual({head, one, two}, hidden_object_ids(self.scene))
        self.assertEqual([], self.scene.selected_object_ids)

    def test_new_objects_copies_and_parts_get_the_right_layer(self):
        first = self._box()
        walls = self._layer(name="Walls")
        inside = self._box("inside")
        self.assertEqual((None, walls), (self.scene.objects[first].layer, self.scene.objects[inside].layer))
        self._run("duplicate_object", object_id=first, name="twin")
        self.assertIsNone(self.scene.objects[self.scene.active_object_id].layer)  # a copy stays with its original
        self._run("detach_faces", object_id=inside, face_indices=[0])
        self.assertEqual(walls, self.scene.objects[self.scene.active_object_id].layer)
        self._run("group_objects", object_ids=[inside])
        self.assertEqual(walls, self.scene.objects[self.scene.active_object_id].layer)
        for switch in ("hidden", "frozen"):
            self._run("change_layer", layer_id=walls, settings={switch: True})
            count = len(self.scene.objects)
            with self.assertRaisesRegex(OperationError, f"Walls, which is {switch}"):
                self._box()
            self.assertEqual(count, len(self.scene.objects))
            self._run("create_material", name="paint")  # has no layer, so nothing is in its way
            self._run("change_layer", layer_id=walls, settings={switch: False})

    def test_imports_go_to_the_active_layer(self):
        walls = self._layer()
        other = OperationEngine(Scene())
        made = other.execute("create_box", {"name": "x", "dimensions": (1.0, 1.0, 1.0)}).created_object_ids
        self.engine.merge_imported_scene(other.scene, made, "obj")
        self.assertEqual(walls, self.scene.objects[made[0]].layer)
        self._run("change_layer", layer_id=walls, settings={"hidden": True})
        more = OperationEngine(Scene())
        made = more.execute("create_box", {"name": "y", "dimensions": (1.0, 1.0, 1.0)}).created_object_ids
        self.engine.merge_imported_scene(more.scene, made, "obj")
        self.assertIsNone(self.scene.objects[made[0]].layer)  # not lost in a hidden layer
        self.assertEqual(list(made), self.scene.selected_object_ids)

    def test_rename_move_delete_and_show_everything(self):
        item = self._box()
        one, two = self._layer(item), self._layer()
        self.assertEqual(["Main", "Layer 1", "Layer 2"], [entry.name for entry in layers.all_layers(self.scene)])
        self._run("change_layer", layer_id=one, settings={"name": " Cars "})
        self.assertEqual("Cars", self.scene.layers[one].name)
        self._run("change_layer", layer_id=one, settings={"name": "CARS"})
        for layer_id, name in ((two, "cars"), (two, "main"), (two, " "), (two, 3), (two, "x" * 200), ("main", "Mine")):
            with self.subTest(name), self.assertRaises(OperationError):
                self._run("change_layer", layer_id=layer_id, settings={"name": name})
        self._run("move_to_layer", object_ids=[item], layer_id=two)
        self.assertEqual([item], layers.objects_in(self.scene, two))
        self._run("change_layer", layer_id=two, settings={"hidden": True})
        self._run("change_layer", layer_id="main", settings={"hidden": True})
        self.assertEqual({item}, hidden_object_ids(self.scene))
        self._run("unhide_all")
        self.assertEqual(set(), hidden_object_ids(self.scene))
        self._run("delete_layer", layer_id=two)
        self.assertEqual((None, None), (self.scene.objects[item].layer, self.scene.active_layer_id))
        for wrong in ({"layer_id": "main"}, {"layer_id": two}):
            with self.assertRaises(OperationError):
                self._run("delete_layer", **wrong)

    def test_undo_keeps_the_highlighted_layer_and_never_selects_frozen_objects(self):
        item = self._box()
        one = self._layer()
        self._run("set_objects_frozen", object_ids=[item], frozen=True)
        self._run("unfreeze_all")
        self.scene.set_active(item)
        self.scene.active_layer_id = None  # a click in the list, which is not an undo step
        self.assertTrue(self.engine.undo())
        self.assertEqual(([], None), (self.scene.selected_object_ids, self.scene.active_layer_id))
        self.engine.undo()
        self.scene.active_layer_id = one
        self.engine.undo()  # the layer goes
        self.assertEqual(({}, None), (self.scene.layers, self.scene.active_layer_id))
        self.engine.redo()
        self.assertIn(one, self.scene.layers)
        self.scene.validate()

    def test_saved_with_the_project_and_damaged_data_is_refused(self):
        item = self._box()
        one = self._layer(item, name="Roof & walls")
        self._run("set_objects_frozen", object_ids=[item], frozen=True)
        self._run("change_layer", layer_id="main", settings={"hidden": True})
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "p.nexus"
            save_scene_project(path, name="p", scene=self.scene)
            self.assertEqual(self.scene.to_dict(), load_scene_project(path).scene.to_dict())
        data = self.scene.to_dict()
        for spoiled in ({"layers": 3}, {"layers": [3]}, {"layers": []}, {"layers": data["layers"] * 2},
                        {"active_layer_id": "nope"}, {"active_layer_id": "main"},
                        {"layers": [{**data["layers"][0], "hidden": 1}]}):
            with self.subTest(spoiled), self.assertRaises(SceneError):
                Scene.from_dict({**data, **spoiled})
        self.assertEqual(one, data["objects"][0]["layer"])

    def test_gray_in_both_ways_of_drawing(self):
        item = self._box()
        paint = self._run("create_material", name="red", diffuse_color=(1.0, 0.0, 0.0, 1.0))
        self._run("assign_material", object_id=item, material_id=next(iter(self.scene.materials)))
        del paint
        view = _default_view("top")
        view.shading = "material"
        def looks(**more):
            import numpy as np
            faces = project_scene(self.scene, view, 200, 200, **more).faces
            card = np.frombuffer(build_mesh_geometry(self.scene, view, **more).triangles, np.float32).reshape(-1, 10)
            return {face.color for face in faces}, {tuple(row) for row in card[:, 6:9].round(2).tolist()}
        red = looks()
        self._run("set_objects_frozen", object_ids=[item], frozen=True)
        gray = looks()
        self.assertNotEqual(red, gray)
        (r, g, b), = gray[0]
        self.assertLess(max(r, g, b) - min(r, g, b), 20)
        self.assertEqual({(0.34, 0.36, 0.39)}, {tuple(round(v, 2) for v in row) for row in gray[1]})
        self.assertEqual(red, looks(gray_frozen=False))


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class LayerWindowTests(unittest.TestCase):
    _tests = test_line_models.LineModelWindowTests
    setUpClass = classmethod(_tests.setUpClass.__func__)
    tearDown, _drag, _view, _at, _hover, _click = (
        _tests.tearDown, _tests._drag, _tests._view, _tests._at, _tests._hover, _tests._click)

    def setUp(self):
        self._tests.setUp(self)
        self.panel = self.window.layer_panel
        self.window.scene.set_active(self.box.id)
        self.window.refresh_scene()

    def _row(self, index):
        return self.panel.list.topLevelItem(index)

    def _names(self):
        return [self._row(index).text(0) for index in range(self.panel.list.topLevelItemCount())]

    def test_buttons_and_check_boxes(self):
        from PySide6.QtCore import Qt
        buttons = self.panel.buttons
        self.assertEqual(["Main"], self._names())
        self.assertFalse(buttons["rename"].isEnabled() or buttons["delete"].isEnabled())
        buttons["new"].click()
        self.assertEqual(["Main", "Layer 1"], self._names())
        self.assertIs(self._row(1), self.panel.list.currentItem())
        layer_id = self.scene.active_layer_id
        self.assertEqual(layer_id, self.scene.objects[self.box.id].layer)
        self._row(1).setText(0, "Cars")
        self.assertEqual("Cars", self.scene.layers[layer_id].name)
        self._row(1).setText(0, "Main")  # taken
        self.assertEqual((1, "Cars"), (len(self.errors), self._row(1).text(0)))
        self.errors.clear()
        self._row(1).setCheckState(1, Qt.CheckState.Unchecked)
        self.assertIn(self.box.id, hidden_object_ids(self.scene))
        self._row(1).setCheckState(1, Qt.CheckState.Checked)
        self._row(1).setCheckState(2, Qt.CheckState.Checked)
        self.assertTrue(self.panel.is_frozen(self.box.id))
        buttons["select"].click()
        self.assertEqual([], self.scene.selected_object_ids)
        self.assertIn("frozen", self.window.statusBar().currentMessage())
        self.window.undo()
        self.assertEqual(Qt.CheckState.Unchecked, self._row(1).checkState(2))
        buttons["select"].click()
        self.assertEqual([self.box.id], self.scene.selected_object_ids)
        self.panel.list.setCurrentItem(self._row(0))
        self.assertIsNone(self.scene.active_layer_id)
        buttons["move"].click()
        self.assertIsNone(self.scene.objects[self.box.id].layer)
        self.panel.list.setCurrentItem(self._row(1))
        buttons["delete"].click()
        self.assertEqual(["Main"], self._names())
        self.assertEqual([], self.errors)

    def test_clicks_and_boxes_go_past_frozen_objects(self):
        from PySide6.QtCore import QRectF
        self._view("top")
        center = tuple(sum(values) / len(values) for values in zip(*self.box.mesh.vertices))
        self.panel.freeze_selected()
        self.assertEqual([], self.scene.selected_object_ids)
        self._click(center)
        self.window.select_objects_in_rect(self.canvas, QRectF(0, 0, 500, 400), False)
        self.assertNotIn(self.box.id, self.scene.selected_object_ids)
        self.window.scene.set_active(None)
        with patch.object(self.panel, "bring_back_menu") as made:
            from PySide6.QtCore import QPoint
            self.window.show_viewport_context_menu(self.canvas, QPoint(*(round(v) for v in self._at(center))))
        made.return_value.exec.assert_called_once()
        from PySide6.QtWidgets import QMenu
        self.assertIn("Unfreeze All Objects", [entry.text() for entry in
                                               self.panel.bring_back_menu(QMenu(self.window)).actions()])
        self.panel.unfreeze_all()
        self._click(center)
        self.assertEqual([self.box.id], self.scene.selected_object_ids)
        self.assertEqual([], self.errors)

    def test_scene_explorer_marks_explains_and_unfreezes(self):
        self.panel.freeze_selected()
        item = self.window._explorer_items[self.box.id]
        self.assertIn("[Frozen]", item.text(0))
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        tree = self.window.explorer
        place = tree.visualItemRect(item).center()
        self.assertIs(item, tree.itemAt(place))
        QTest.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton, pos=place)
        self.assertEqual(([], []), (tree.selectedItems(), self.scene.selected_object_ids))
        self.assertIn("Unfreeze", self.window.statusBar().currentMessage())
        menu = self.window.object_context_menu(self.box.id)
        self.assertEqual(["Unfreeze", "Unfreeze All Objects"], [made.text() for made in menu.actions()])
        menu.actions()[0].trigger()
        self.assertNotIn("[Frozen]", item.text(0))
        self.window._run("add_layer", {"name": "A & B", "object_ids": [self.box.id]})
        self.window._run("change_layer", {"layer_id": self.scene.active_layer_id, "settings": {"frozen": True}})
        menu = self.window.object_context_menu(self.box.id)
        self.assertEqual("Unfreeze the Layer A && B", menu.actions()[0].text())
        menu.actions()[0].trigger()
        self.assertFalse(self.panel.is_frozen(self.box.id))
        self.window._run("change_layer", {"layer_id": self.scene.active_layer_id, "settings": {"hidden": True}})
        self.assertIn("A & B", item.toolTip(0))
        self.assertEqual([], self.errors)

    def test_right_click_menu_moves_and_freezes(self):
        self.window._run("add_layer", {"name": "Cars"})
        cars = self.scene.active_layer_id
        menu = self.window.object_context_menu(self.box.id)
        below = next(made.menu() for made in menu.actions() if made.text() == "Move to Layer")
        self.assertEqual(["Main", "Cars", "", "New Layer"], [made.text() for made in below.actions()])
        below.actions()[1].trigger()
        self.assertEqual(cars, self.scene.objects[self.box.id].layer)
        next(made for made in menu.actions() if made.text() == "Freeze Selected").trigger()
        self.assertTrue(self.panel.is_frozen(self.box.id))
        self.window.gray_frozen_action.setChecked(False)
        self.assertFalse(self.window.gray_frozen)

    def test_freezing_while_editing_ends_the_edit(self):
        self.window.set_edit_level("vertex")
        self.scene.set_component_selection(self.box.id, "vertex", [0, 1])
        self.window.refresh_scene()
        self.panel.freeze_selected()
        self.assertEqual(("object", None), (self.scene.selection_mode, self.scene.component_object_id))
        self.assertEqual("object", self.window.selection_mode.currentData())
        self.canvas._edit_gizmos.at(self._point())
        self.assertEqual([], self.errors)

    def _point(self):
        from PySide6.QtCore import QPointF
        return QPointF(100, 100)

    def test_another_project_gets_its_own_list(self):
        self.panel.buttons["new"].click()
        with patch.object(self.window, "_confirm_discard", return_value=True, create=True):
            self.window.dirty = False
            self.window.new_project()
        self.assertEqual(["Main"], self._names())


if __name__ == "__main__":
    unittest.main()
