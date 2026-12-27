# SPDX-License-Identifier: GPL-2.0-or-later
"""Select All and None, Cut, Copy and Paste, clicks on what can be seen, X-Ray, the X Y Z boxes and Drop to Ground."""

import math
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import uuid

from nexus_studio import clipboard, groups, layers
from nexus_studio.operations import OperationEngine, OperationError
from nexus_studio.scene import Material, MeshData, Scene, SceneError
from nexus_studio.viewport import ViewportState
from nexus_studio.viewport_render import (
    object_bounds, object_world_origin, pick_scene, project_world_point,
)


def _view(kind="perspective", **values):
    return ViewportState(str(uuid.uuid4()), kind, "perspective" if kind == "perspective" else "orthographic",
                         distance=8.0, **values)


class SeenTests(unittest.TestCase):
    def setUp(self):
        self.scene = Scene()
        self.box = self.scene.add_box("Box", (2, 2, 2))

    def _hits(self, view, mode):
        """The corners or edges of the box that a click right on them selects."""
        self.scene.set_component_selection(self.box.id, mode, [])
        points, found = self.box.mesh.vertices, set()
        for item in range(8) if mode == "vertex" else self.box.mesh.edges:
            spot = points[item] if mode == "vertex" else tuple(sum(pair) / 2 for pair in zip(*(points[i] for i in item)))
            place = project_world_point(view, 800, 600, spot)[0]
            hit = pick_scene(self.scene, view, 800, 600, *place, mode)
            if hit is not None and hit[1] == item:
                found.add(item)
        return found

    def test_only_what_is_in_sight_is_clicked(self):
        view = _view()
        self.assertEqual(7, len(self._hits(view, "vertex")))
        self.assertEqual(9, len(self._hits(view, "edge")))
        front = _view("front")
        self.assertEqual({index for index in range(8) if self.box.mesh.vertices[index][1] < 0}, self._hits(front, "vertex"))
        self.assertEqual(4, len(self._hits(front, "edge")))

    def test_see_through_views_reach_the_back(self):
        for view in (_view(xray=True), _view(shading="wireframe")):
            self.assertEqual(8, len(self._hits(view, "vertex")))
            self.assertEqual(12, len(self._hits(view, "edge")))

    def test_another_object_in_front_hides_points_unless_it_is_hidden_or_frozen(self):
        wall = self.scene.add_box("Wall", (6, 0.2, 6))
        wall.position = (0.0, -3.0, 0.0)
        front = _view("front")
        self.assertEqual(set(), self._hits(front, "vertex"))
        wall.frozen = True
        self.assertEqual(4, len(self._hits(front, "vertex")))
        wall.frozen, wall.hidden = False, True
        self.assertEqual(4, len(self._hits(front, "vertex")))

    def test_an_open_surface_can_be_edited_from_both_sides(self):
        sheet = self.scene.add_plane("Sheet", 2.0, 2.0)
        self.box.hidden = True
        self.box = sheet
        for kind in ("top", "bottom"):
            view = _view(kind)
            self.scene.set_component_selection(sheet.id, "vertex", [])
            for index, point in enumerate(sheet.mesh.vertices):
                place = project_world_point(view, 800, 600, point)[0]
                self.assertEqual((sheet.id, index), pick_scene(self.scene, view, 800, 600, *place, "vertex"))

    def test_the_nearest_surface_right_at_the_pointer_wins(self):
        # The floor reaches far away, so its middle is behind the box right below it.
        self.box.hidden = True
        floor = MeshData([(-1, -10, 0), (1, -10, 0), (1, 40, 0), (-1, 40, 0)], [(0, 1, 2, 3)])
        slope = self.scene.add_mesh("Slope", floor)
        under = self.scene.add_box("Under", (1, 1, 1))
        under.position = (0.0, 0.0, -2.0)
        view = _view()
        place = project_world_point(view, 800, 600, (0.0, 0.0, 0.0))[0]
        self.assertEqual(slope.id, pick_scene(self.scene, view, 800, 600, *place, "object"))

    def test_xray_is_saved_with_the_view_and_old_projects_still_open(self):
        view = _view(xray=True)
        self.assertTrue(ViewportState.from_dict(view.to_dict()).xray)
        plain = _view().to_dict()
        self.assertNotIn("xray", plain)
        self.assertFalse(ViewportState.from_dict(plain).see_through)


class SelectingTests(unittest.TestCase):
    def setUp(self):
        self.scene = Scene()
        self.a, self.b, self.c, self.d = (self.scene.add_box(name, (1, 1, 1)) for name in "ABCD")

    def test_all_and_invert_leave_out_what_no_click_could_select(self):
        self.b.hidden, self.c.frozen = True, True
        self.scene.set_object_selection([self.a.id], self.a.id)
        self.scene.select_all()
        self.assertEqual({self.a.id, self.d.id}, set(self.scene.selected_object_ids))
        self.assertEqual(self.a.id, self.scene.active_object_id)
        self.scene.set_object_selection([self.a.id], self.a.id)
        self.scene.invert_selection()
        self.assertEqual([self.d.id], self.scene.selected_object_ids)
        self.scene.select_none()
        self.assertEqual(([], None), (self.scene.selected_object_ids, self.scene.active_object_id))

    def test_a_group_is_selected_as_one_thing(self):
        head = groups.group_objects(self.scene, [self.a.id, self.b.id])
        self.scene.select_all()
        self.assertEqual({head, self.c.id, self.d.id}, set(self.scene.selected_object_ids))
        self.scene.objects[head].group = "open"
        self.scene.select_all()
        self.assertEqual({item.id for item in (self.a, self.b, self.c, self.d)}, set(self.scene.selected_object_ids))

    def test_points_edges_and_polygons(self):
        for mode, name, number in (("vertex", "selected_vertex_indices", 8), ("edge", "selected_edges", 12),
                                   ("face", "selected_face_indices", 6)):
            self.scene.set_component_selection(self.a.id, mode, [])
            self.scene.select_all()
            self.assertEqual(number, len(getattr(self.scene, name)))
            self.scene.validate()
            self.scene.select_none()
            self.assertEqual((mode, []), (self.scene.selection_mode, getattr(self.scene, name)))


class ClipboardTests(unittest.TestCase):
    def setUp(self):
        self.scene = Scene()
        self.engine = OperationEngine(self.scene)
        self.box = self.scene.add_box("Box", (2, 1, 1))
        self.box.position = (5.0, 0.0, 0.0)

    def _paste(self, clip, engine=None, **values):
        return (engine or self.engine).execute("paste_objects", {"clip": clip, **values})

    def test_copies_land_beside_the_original_and_undo_takes_them_away(self):
        clip = clipboard.take(self.scene, [self.box.id])
        before = self.scene.to_dict()["objects"]
        for turn in (1, 2):
            made, = self._paste(clip, turn=turn).created_object_ids
            self.assertAlmostEqual(5.0 + 2.2 * turn, self.scene.objects[made].position[0])
            self.assertEqual([made], self.scene.selected_object_ids)
        self.assertEqual(["Box", "Box_001", "Box_002"], [item.name for item in self.scene.objects.values()])
        self.engine.undo()
        self.engine.undo()
        self.assertEqual(before, self.scene.to_dict()["objects"])

    def test_the_copy_is_what_it_was_and_does_not_change_along(self):
        clip = clipboard.take(self.scene, [self.box.id])
        self.box.mesh.vertices[0] = (-9.0, -9.0, -9.0)
        made, = self._paste(clip).created_object_ids
        self.assertNotEqual((-9.0, -9.0, -9.0), tuple(self.scene.objects[made].mesh.vertices[0]))
        self.scene.objects[made].mesh.vertices[1] = (7.0, 7.0, 7.0)
        again, = self._paste(clip).created_object_ids
        self.assertNotEqual((7.0, 7.0, 7.0), tuple(self.scene.objects[again].mesh.vertices[1]))

    def test_after_cut_it_comes_back_in_the_same_place(self):
        clip = clipboard.take(self.scene, [self.box.id])
        self.engine.execute("delete_objects", {"object_ids": [self.box.id]})
        made, = self._paste(clip).created_object_ids
        self.assertEqual((5.0, 0.0, 0.0), self.scene.objects[made].position)
        self.assertEqual("Box", self.scene.objects[made].name)

    def test_materials_and_groups_go_along_to_another_project(self):
        material, inner, unused = (Material(name=name) for name in ("Red", "Blue", "Unused"))
        self.scene.materials.update({item.id: item for item in (material, inner, unused)})
        self.box.material_id = material.id
        self.box.mesh.face_material_ids = [inner.id, *[None] * 5]
        ball = self.scene.add_sphere("Ball", 1.0)
        head = groups.group_objects(self.scene, [self.box.id, ball.id])
        clip = clipboard.take(self.scene, [head, ball.id])
        self.assertEqual([head], clip["roots"])  # the ball is in the group already
        other = Scene()
        other.add_box("Box", (1, 1, 1))
        engine = OperationEngine(other)
        made = self._paste(clip, engine).created_object_ids
        self.assertEqual({"Red", "Blue"}, {item.name for item in other.materials.values()})
        new_head, = other.selected_object_ids
        self.assertEqual({new_head}, {other.objects[item].parent_id for item in made if item != new_head})
        self.assertEqual(object_bounds(self.scene, head), object_bounds(other, new_head))
        self._paste(clip, engine)
        self.assertEqual(2, len(other.materials))
        self.assertEqual(len(other.objects), len({item.name for item in other.objects.values()}))

    def test_a_linked_object_keeps_its_place_without_its_parent(self):
        lamp = self.scene.add_box("Lamp", (1, 1, 1))
        self.box.rotation_degrees, self.box.scale = (0.0, 0.0, 90.0), (2.0, 2.0, 2.0)
        lamp.position = (1.0, 2.0, 3.0)
        self.scene.set_parent(lamp.id, self.box.id)
        wanted = object_bounds(self.scene, lamp.id)
        clip = clipboard.take(self.scene, [lamp.id])
        other = Scene()
        made, = self._paste(clip, OperationEngine(other)).created_object_ids
        self.assertIsNone(other.objects[made].parent_id)
        for ours, theirs in zip(wanted, object_bounds(other, made)):
            for one, two in zip(ours, theirs):
                self.assertAlmostEqual(one, two)

    def test_copies_are_free_and_in_sight(self):
        layer = str(uuid.uuid4())
        self.scene.layers[layer] = layers.Layer(layer, "Old", hidden=True)
        self.box.frozen = True
        clip = clipboard.take(self.scene, [self.box.id])
        clip["objects"][0]["layer"] = layer
        made, = self._paste(clip).created_object_ids
        self.assertEqual((False, None), (self.scene.objects[made].frozen, self.scene.objects[made].layer))
        clip["objects"][0]["layer"] = str(uuid.uuid4())  # a layer of another project
        made, = self._paste(clip).created_object_ids
        self.assertIsNone(self.scene.objects[made].layer)

    def test_modifiers_and_edit_poly_are_copied(self):
        self.engine.execute("deform_object", {"object_id": self.box.id, "kind": "taper"})
        self.engine.execute("add_edit_poly", {"object_id": self.box.id})
        clip = clipboard.take(self.scene, [self.box.id])
        made, = self._paste(clip).created_object_ids
        self.assertEqual(len(self.box.shown_mesh().faces), len(self.scene.objects[made].shown_mesh().faces))
        self.assertIsNotNone(self.scene.objects[made].below)

    def test_a_rigged_model_keeps_its_bones_here_and_loses_them_elsewhere(self):
        rig = self.scene.create_skeleton("Rig")
        self.scene.bind_mesh(self.box.id, rig.id)
        clip = clipboard.take(self.scene, [self.box.id])
        result = self._paste(clip)
        made, = result.created_object_ids
        self.assertEqual([], result.details["unbound"])
        self.assertIn(made, rig.bound_object_ids())
        other = Scene()
        result = self._paste(clip, OperationEngine(other))
        self.assertEqual(["Box"], result.details["unbound"])
        self.assertIsNone(other.objects[result.created_object_ids[0]].skin_binding)

    def test_nothing_to_copy_or_paste(self):
        with self.assertRaises(SceneError):
            clipboard.take(self.scene, [])
        with self.assertRaises(OperationError):
            self._paste({"objects": [], "roots": []})


class GroundTests(unittest.TestCase):
    def setUp(self):
        self.scene = Scene()
        self.engine = OperationEngine(self.scene)
        self.box = self.scene.add_box("Box", (1, 1, 1))
        self.box.position, self.box.rotation_degrees = (3.0, 4.0, 5.0), (45.0, 0.0, 0.0)

    def _drop(self, *items):
        self.engine.execute("drop_to_ground", {"object_ids": list(items)})

    def test_from_above_and_from_below(self):
        ball = self.scene.add_sphere("Ball", 1.0)
        ball.position = (0.0, 0.0, -7.0)
        self._drop(self.box.id, ball.id)
        for item in (self.box, ball):
            self.assertAlmostEqual(0.0, object_bounds(self.scene, item.id)[0][2])
        self.assertAlmostEqual(math.sqrt(0.5), self.box.position[2])
        self.assertEqual((3.0, 4.0), self.box.position[:2])

    def test_groups_and_linked_objects_move_as_one(self):
        other = self.scene.add_box("Other", (1, 1, 1))
        other.position = (0.0, 0.0, 9.0)
        head = groups.group_objects(self.scene, [self.box.id, other.id])
        gap = object_world_origin(self.scene, other.id)[2] - object_world_origin(self.scene, self.box.id)[2]
        self._drop(head, other.id)
        self.assertAlmostEqual(0.0, object_bounds(self.scene, head)[0][2])
        self.assertAlmostEqual(gap, object_world_origin(self.scene, other.id)[2]
                               - object_world_origin(self.scene, self.box.id)[2])

    def test_a_frozen_object_stays(self):
        self.box.frozen = True
        with self.assertRaises(OperationError):
            self._drop(self.box.id)


class WindowTests(unittest.TestCase):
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
        self.errors = []
        self.window.report_error = self.errors.append
        self.scene = self.window.scene
        self.box = self.scene.add_box("Box", (2, 2, 2))
        self.box.position = (1.0, 0.0, 3.0)
        self.scene.set_active(self.box.id)
        self.window.refresh_scene()

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()
        self.directory.cleanup()
        self.assertEqual([], self.errors)

    def _key(self, key):
        self.window._view_keys[key].activated.emit()

    def _type(self, axis, value):
        self.window.type_in.fields[axis].setValue(value)

    def _shown(self):
        return [round(field.value(), 3) for field in self.window.type_in.fields]

    def test_keys_and_the_edit_menu(self):
        menu = next(action.menu() for action in self.window.menuBar().actions() if action.text() == "Edit")
        labels = [action.text().split("\t")[0] for action in menu.actions()]
        for label in ("Cut", "Copy", "Paste", "Select All", "Select None", "Select Invert", "Drop to Ground"):
            self.assertIn(label, labels)
        paste = next(action for action in menu.actions() if action.text().startswith("Paste"))
        self.assertFalse(paste.isEnabled())
        self._key("Ctrl+C")
        self.assertTrue(paste.isEnabled())
        self._key("Ctrl+V")
        self._key("Ctrl+V")
        self.assertEqual([1.0, 3.2, 5.4], [round(item.position[0], 6) for item in self.scene.objects.values()])
        self._key("Ctrl+A")
        self.assertEqual(3, len(self.scene.selected_object_ids))
        self._key("Ctrl+D")
        self.assertEqual([], self.scene.selected_object_ids)
        self._key("Ctrl+I")
        self._key("Ctrl+X")
        self.assertEqual({}, self.scene.objects)
        self._key("Ctrl+V")
        self.assertEqual(3, len(self.scene.objects))

    def test_paste_into_a_new_project_brings_the_picture(self):
        window = self.window
        window._store_asset("sha256:x", b"picture", "image/png")
        material = Material(name="Wood", texture_maps={"diffuse": "sha256:x"})
        self.scene.materials[material.id] = material
        self.box.material_id = material.id
        window.select_tools.copy()
        window.new_project()
        window.select_tools.paste()
        self.assertEqual({"sha256:x": b"picture"}, window._project_assets)
        self.assertEqual("image/png", window._project_media_types["sha256:x"])
        made, = window.scene.objects.values()
        self.assertEqual((1.0, 0.0, 3.0), made.position)

    def test_copy_while_editing_points_explains_itself(self):
        self.window.set_edit_level("vertex")
        self.window.select_tools.copy()
        self.assertIsNone(self.window.select_tools.clip)
        self.assertIn("whole objects", self.window.statusBar().currentMessage())
        self._key("Ctrl+A")
        self.assertEqual(8, len(self.scene.selected_vertex_indices))
        self._key("Ctrl+D")
        self.assertEqual([], self.scene.selected_vertex_indices)

    def test_right_click_menus(self):
        menu = self.window.object_context_menu(self.box.id)
        found = {action.text(): action for action in menu.actions()}
        self.assertFalse(found["Paste"].isEnabled())
        found["Copy"].trigger()
        found["Drop to Ground"].trigger()
        self.assertAlmostEqual(1.0, self.box.position[2] if self.box.id not in self.scene.objects
                               else self.scene.objects[self.box.id].position[2])
        from PySide6.QtWidgets import QMenu
        empty = self.window.select_tools.fill_empty_menu(QMenu())
        self.assertEqual(["Paste", "Select All"], [action.text() for action in empty.actions()])

    def test_xray_belongs_to_the_active_view_and_the_display_page_shows_it(self):
        window = self.window
        box = next(box for box, action in window.display_switches if action is window.xray_action)
        self._key("Alt+X")
        self.assertTrue(window._active_view().xray and box.isChecked())
        self.assertEqual(1, sum(state.xray for state in window.layout.viewports))
        other = next(state for state in window.layout.viewports if not state.xray)
        window.layout.active_viewport_id = other.viewport_id
        window._sync_display_controls()
        self.assertFalse(window.xray_action.isChecked() or box.isChecked())

    def test_typing_a_place_a_turn_and_a_size(self):
        window, steps = self.window, self.window.engine.generation
        self.assertEqual([1.0, 0.0, 3.0], self._shown())
        self._type(2, 1.0)
        self.assertEqual((1.0, 0.0, 1.0), self.scene.objects[self.box.id].position)
        self.assertEqual(steps + 1, window.engine.generation)
        window._set_transform_tool("rotate")
        self.assertEqual([0.0, 0.0, 0.0], self._shown())
        self._type(2, 30.0)
        self._type(0, 10.0)
        self.assertEqual((10.0, 0.0, 30.0), self.scene.objects[self.box.id].rotation_degrees)
        window._set_transform_tool("scale")
        self.assertEqual([100.0] * 3, self._shown())
        self._type(1, 250.0)
        self.assertEqual((1.0, 2.5, 1.0), self.scene.objects[self.box.id].scale)
        self._type(1, 0.0)  # refused
        self.assertEqual([100.0, 250.0, 100.0], self._shown())

    def test_offset_adds_and_goes_back_to_zero(self):
        window = self.window
        window.type_in.way.click()
        window.axis_tools.choose("world")
        self.assertEqual([0.0] * 3, self._shown())
        self._type(0, 2.0)
        self._type(0, 2.0)
        self.assertEqual(5.0, self.scene.objects[self.box.id].position[0])
        self.assertEqual([0.0] * 3, self._shown())
        window._set_transform_tool("scale")
        self._type(0, 200.0)
        self._type(0, 200.0)
        self.assertEqual((4.0, 1.0, 1.0), self.scene.objects[self.box.id].scale)
        window._set_transform_tool("rotate")
        self._type(2, 90.0)
        self.assertEqual((0.0, 0.0, 90.0), self.scene.objects[self.box.id].rotation_degrees)
        window._set_transform_tool("move")
        window.axis_tools.choose("local")
        self._type(0, 1.0)  # its own X points along the Y of the world now
        self.assertAlmostEqual(1.0, self.scene.objects[self.box.id].position[1])

    def test_several_objects_move_together(self):
        other = self.scene.add_box("Other", (1, 1, 1))
        other.position = (10.0, 0.0, 0.0)
        self.scene.set_object_selection([other.id, self.box.id], self.box.id)
        self.window.refresh_scene()
        self._type(0, 2.0)
        self.assertEqual([2.0, 11.0], [self.scene.objects[item].position[0] for item in (self.box.id, other.id)])
        self.window.engine.undo()
        self.assertEqual([1.0, 10.0], [self.scene.objects[item].position[0] for item in (self.box.id, other.id)])

    def test_points_and_units(self):
        window = self.window
        window.set_edit_level("vertex")
        self.scene.set_component_selection(self.box.id, "vertex", [0])
        window.refresh_scene()
        self.assertEqual([0.0, -1.0, 2.0], self._shown())
        window.units_combo.setCurrentIndex(window.units_combo.findData("cm"))
        self.assertEqual([0.0, -100.0, 200.0], self._shown())
        self._type(2, 150.0)
        self.assertAlmostEqual(-1.5, self.scene.objects[self.box.id].mesh.vertices[0][2])
        window._set_transform_tool("rotate")
        self.assertFalse(window.type_in.way.isEnabled())
        self.assertEqual("Offset", window.type_in.way.text())

    def test_nothing_to_type_without_a_selection_or_while_placing_the_pivot(self):
        self._key("Ctrl+D")
        self.assertFalse(any(field.isEnabled() for field in self.window.type_in.fields))
        self._key("Ctrl+A")
        self.assertTrue(all(field.isEnabled() for field in self.window.type_in.fields))
        self.window.pivot_tools.set_on(True)
        self.window.refresh_scene()
        self.assertFalse(any(field.isEnabled() for field in self.window.type_in.fields))


if __name__ == "__main__":
    unittest.main()
