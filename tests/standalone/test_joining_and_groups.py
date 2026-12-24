# SPDX-License-Identifier: GPL-2.0-or-later
"""Attach, Detach, Separate Pieces and groups."""

import importlib.util
from pathlib import Path
import tempfile
import unittest
import uuid
from unittest.mock import patch

import numpy as np

from nexus_studio.groups import members, meshes_of, selection_target
from nexus_studio.joining import pieces
from nexus_studio.operations import OperationEngine, OperationError
from nexus_studio.scene import Material, Scene
from nexus_studio.soft_selection import world_points
from nexus_studio.viewport_render import object_bounds, object_world_matrix, object_world_origin
from tests.standalone import test_part_editing

HAS_QT = importlib.util.find_spec("PySide6") is not None


def _world(scene, object_id):
    return world_points(object_world_matrix(scene, object_id), scene.objects[object_id].mesh.vertices)


def _volume(scene, object_id):
    """Signed volume in the world: positive only when the outside is outside."""
    points, total = _world(scene, object_id), 0.0
    for face in scene.objects[object_id].mesh.faces:
        for a, b in zip(face[1:], face[2:]):
            total += np.dot(points[face[0]], np.cross(points[a], points[b])) / 6
    return total * np.sign(np.linalg.det(np.array(object_world_matrix(scene, object_id))[:3, :3]))


class _SceneCase(unittest.TestCase):
    def setUp(self):
        self.scene = Scene()
        self.engine = OperationEngine(self.scene)
        self.first = self.scene.add_box("First", (1, 1, 1))
        self.second = self.scene.add_box("Second", (1, 2, 1))
        self.third = self.scene.add_box("Third", (1, 1, 3))
        self.second.position, self.second.rotation_degrees = (3.0, 0.0, 0.0), (10.0, 20.0, 30.0)
        self.third.position, self.third.scale = (0.0, 5.0, 1.0), (1.0, 2.0, 1.0)

    def _group(self, *objects):
        return self.engine.execute("group_objects", {"object_ids": [obj.id for obj in objects]}).created_object_ids[0]

    def _still(self, change, *objects):
        before = {obj.id: _world(self.scene, obj.id) for obj in objects}
        result = change()
        for item, points in before.items():
            np.testing.assert_allclose(_world(self.scene, item), points, atol=1e-9)
        return result


class AttachDetachTests(_SceneCase):
    def test_attached_objects_stay_in_place_with_their_outside_outside(self):
        for scale in ((1.0, 2.0, 0.5), (-1.0, 2.0, 0.5)):
            for mine in ((2.0, 1.0, 1.0), (1.0, -1.0, 1.0)):
                with self.subTest(scale=scale, mine=mine):
                    self.setUp()
                    self.second.scale, self.first.scale = scale, mine
                    points = np.concatenate([_world(self.scene, obj.id) for obj in (self.first, self.second)])
                    volume = _volume(self.scene, self.first.id) + _volume(self.scene, self.second.id)
                    self.engine.execute("attach_objects", {"target_id": self.first.id, "object_ids": [self.second.id]})
                    self.assertNotIn(self.second.id, self.scene.objects)
                    np.testing.assert_allclose(_world(self.scene, self.first.id), points, atol=1e-9)
                    self.assertAlmostEqual(volume, _volume(self.scene, self.first.id))
                    self.assertTrue(self.engine.undo())
                    self.assertIn(self.second.id, self.scene.objects)

    def test_attach_keeps_materials_uvs_and_smoothing(self):
        red, blue = self.scene.add_material(Material(str(uuid.uuid4()), "Red")), self.scene.add_material(Material(str(uuid.uuid4()), "Blue"))
        for mine, theirs in ((red.id, blue.id), (red.id, None), (None, blue.id), (red.id, red.id)):
            with self.subTest(mine=mine, theirs=theirs):
                scene = Scene(materials=dict(self.scene.materials))
                first, second = scene.add_box("First", (1, 1, 1)), scene.add_box("Second", (1, 1, 1))
                first.material_id, second.material_id = mine, theirs
                scene.create_planar_uv_map(first.id, "Mine")
                scene.create_planar_uv_map(second.id, "Theirs")
                layout = [list(corners) for corners in second.mesh.uv_maps["Theirs"]]
                groups = list(second.mesh.face_smoothing)
                OperationEngine(scene).execute("attach_objects", {"target_id": first.id, "object_ids": [second.id]})
                obj = scene.objects[first.id]
                shown = [item or obj.material_id for item in obj.mesh.face_material_ids] or [obj.material_id] * 12
                self.assertEqual([mine] * 6 + [theirs] * 6, shown)
                self.assertEqual(["Mine"], list(obj.mesh.uv_maps))
                self.assertEqual(layout, [list(corners) for corners in obj.mesh.uv_maps["Mine"][6:]])
                self.assertEqual(groups, obj.mesh.face_smoothing[6:])

    def test_attach_with_links_modifiers_and_groups(self):
        handle = self.scene.add_box("Handle", (0.2, 0.2, 0.2))
        self.scene.set_parent(handle.id, self.second.id, keep_world=True)
        self.second.modifiers = [{"id": str(uuid.uuid4()), "name": "One", "type": "subdivision", "enabled": True, "parameters": {"levels": 1}}]
        self._still(lambda: self.engine.execute(
            "attach_objects", {"target_id": self.first.id, "object_ids": [self.second.id]}), handle)
        self.assertEqual(6 + 24, len(self.scene.objects[self.first.id].mesh.faces))
        self.assertEqual(self.first.id, self.scene.objects[handle.id].parent_id)
        # The target may itself be linked below what it swallows.
        self._still(lambda: self.engine.execute(
            "attach_objects", {"target_id": handle.id, "object_ids": [self.first.id]}))
        self.assertIsNone(self.scene.objects[handle.id].parent_id)
        head = self._group(self.third, self.scene.objects[handle.id])
        other = self.scene.add_box("Other", (1, 1, 1))
        self.engine.execute("attach_objects", {"target_id": other.id, "object_ids": [head]})
        self.assertEqual([other.id], list(self.scene.objects))

    def test_attach_refuses_cloth_protected_and_nothing(self):
        cloth = self.scene.add_plane("Cloth", 1.0, 1.0)
        self.scene.make_cloth(cloth.id)
        with self.assertRaisesRegex(OperationError, "is cloth"):
            self.engine.execute("attach_objects", {"target_id": self.first.id, "object_ids": [cloth.id]})
        with self.assertRaisesRegex(OperationError, "at least one"):
            self.engine.execute("attach_objects", {"target_id": self.first.id, "object_ids": [self.first.id]})
        head = self._group(self.second, self.third)
        self.engine.protect(self.second.id, "Keep")
        with self.assertRaisesRegex(OperationError, "protected"):
            self.engine.execute("attach_objects", {"target_id": self.first.id, "object_ids": [head]})

    def test_detach_as_object_copy_and_element(self):
        self.scene.create_planar_uv_map(self.second.id, "Map")
        before = _world(self.scene, self.second.id)
        corners = before[list(self.second.mesh.faces[0])]
        run = lambda **extra: self.engine.execute(
            "detach_faces", {"object_id": self.second.id, "face_indices": [0], **extra})
        made = run(name="Lid").created_object_ids[0]
        self.assertEqual("Lid", self.scene.objects[made].name)
        np.testing.assert_allclose(_world(self.scene, made), corners, atol=1e-9)
        self.assertEqual((1, 5), tuple(len(self.scene.objects[i].mesh.faces) for i in (made, self.second.id)))
        self.assertEqual([made], self.scene.selected_object_ids)
        self.engine.undo()
        run(keep_original=True)
        self.assertEqual(6, len(self.scene.objects[self.second.id].mesh.faces))
        self.engine.undo()
        run(to_element=True)
        obj = self.scene.objects[self.second.id]
        self.assertEqual((6, 12, [1, 5]), (len(obj.mesh.faces), len(obj.mesh.vertices),
                                           sorted(map(len, pieces(obj.mesh)))))
        self.assertEqual([5], self.scene.selected_face_indices)
        self.assertEqual(6, len(obj.mesh.uv_maps["Map"]))
        self.engine.undo()
        run(to_element=True, keep_original=True)
        self.assertEqual(7, len(self.scene.objects[self.second.id].mesh.faces))
        self.engine.undo()
        for faces, words in (([], "Select"), ([99], "Select"), (list(range(6)), "Everything")):
            with self.assertRaisesRegex(OperationError, words):
                self.engine.execute("detach_faces", {"object_id": self.second.id, "face_indices": faces})

    def test_separate_pieces_undoes_attach(self):
        places = {obj.id: sorted(_world(self.scene, obj.id).round(6).tolist())
                  for obj in (self.first, self.second, self.third)}
        self.engine.execute("attach_objects", {"target_id": self.first.id,
                                               "object_ids": [self.second.id, self.third.id]})
        made = self.engine.execute("separate_pieces", {"object_id": self.first.id}).created_object_ids
        self.assertEqual(2, len(made))
        found = [sorted(_world(self.scene, item).round(6).tolist()) for item in self.scene.objects]
        for place in places.values():
            self.assertTrue(any(np.allclose(place, other, atol=1e-5) for other in found))
        with self.assertRaisesRegex(OperationError, "one connected piece"):
            self.engine.execute("separate_pieces", {"object_id": self.first.id})


class GroupTests(_SceneCase):
    def test_group_and_ungroup_leave_everything_in_place(self):
        everything = self.first, self.second, self.third
        head = self._still(lambda: self._group(*everything), *everything)
        self.assertEqual(([head], head), (self.scene.selected_object_ids, self.scene.active_object_id))
        low, high = object_bounds(self.scene, head)
        np.testing.assert_allclose(object_world_origin(self.scene, head), np.add(low, high) / 2, atol=1e-9)
        self.assertEqual(self.scene.to_dict(), Scene.from_dict(self.scene.to_dict()).to_dict())
        self._still(lambda: self.engine.execute("ungroup_objects", {"object_ids": [head]}), *everything)
        self.assertEqual({obj.id for obj in everything}, set(self.scene.selected_object_ids))
        self.assertNotIn(head, self.scene.objects)

    def test_the_whole_group_turns_and_an_uneven_scale_survives_ungrouping(self):
        head = self._group(self.first, self.second)
        middle = np.array(object_world_origin(self.scene, head))
        points = _world(self.scene, self.second.id)
        self.engine.execute("rotate_object_world", {"object_id": head, "turn": (0.0, 0.0, 90.0)})
        offset = points - middle
        np.testing.assert_allclose(_world(self.scene, self.second.id),
                                   np.stack((-offset[:, 1], offset[:, 0], offset[:, 2]), axis=1) + middle, atol=1e-9)
        self.engine.execute("scale_object", {"object_id": head, "factors": (3.0, 1.0, 1.0)})
        # The turned member is now skewed, which position, rotation and scale alone cannot express.
        self._still(lambda: self.engine.execute("ungroup_objects", {"object_ids": [head]}), self.first, self.second)

    def test_open_close_add_and_remove(self):
        head = self._group(self.first, self.second)
        self.assertEqual(head, selection_target(self.scene, self.first.id))
        self.engine.execute("set_group_open", {"object_ids": [head], "open": True})
        self.assertEqual(self.first.id, selection_target(self.scene, self.first.id))
        self._still(lambda: self.engine.execute(
            "add_to_group", {"object_ids": [head, self.third.id], "group_id": head}), self.first, self.second, self.third)
        self.assertEqual(4, len(self.scene.objects))
        self.assertEqual({self.first.id, self.second.id, self.third.id}, set(members(self.scene, head)))
        self._still(lambda: self.engine.execute("remove_from_group", {"object_ids": [self.second.id]}), self.second)
        self.assertIsNone(self.scene.objects[self.second.id].parent_id)
        self.engine.execute("set_group_open", {"object_ids": [self.first.id], "open": False})
        self.assertEqual("closed", self.scene.objects[head].group)
        self.assertEqual([head], self.scene.selected_object_ids)

    def test_nested_groups(self):
        inner = self._group(self.first, self.second)
        outer = self._group(self.scene.objects[inner], self.third)
        self.assertEqual(outer, selection_target(self.scene, self.first.id))
        self.engine.execute("set_group_open", {"object_ids": [outer], "open": True})
        self.assertEqual(inner, selection_target(self.scene, self.first.id))
        with self.assertRaisesRegex(OperationError, "belongs to it"):
            self.engine.execute("add_to_group", {"object_ids": [outer], "group_id": inner})
        self.engine.execute("ungroup_objects", {"object_ids": [outer]})
        self.assertEqual({inner, self.third.id}, set(self.scene.selected_object_ids))

    def test_an_empty_group_disappears(self):
        for remove in (lambda: self.engine.execute("delete_object", {"object_id": self.first.id}),
                       lambda: self.engine.execute("remove_from_group", {"object_ids": [self.first.id]}),
                       lambda: self.engine.execute("set_parent", {"object_id": self.first.id, "parent_id": None}),
                       lambda: self.engine.execute(
                           "attach_objects", {"target_id": self.third.id, "object_ids": [self.first.id]})):
            self.setUp()
            head = self._group(self.first)
            remove()
            self.assertNotIn(head, self.scene.objects)

    def test_copy_delete_hide_material_and_smoothing_reach_the_members(self):
        head = self._group(self.first, self.second)
        made = self.engine.execute("copy_objects", {"object_ids": [head], "count": 2, "value": (5.0, 0.0, 0.0)})
        self.assertEqual(6, len(made.created_object_ids))
        self.assertEqual(2, len(self.scene.selected_object_ids))
        twin = self.scene.selected_object_ids[0]
        np.testing.assert_allclose(np.subtract(object_bounds(self.scene, twin), object_bounds(self.scene, head)),
                                   ((5, 0, 0), (5, 0, 0)), atol=1e-9)
        self.engine.execute("duplicate_object", {"object_id": head, "name": "Twin", "offset": (0.0, 9.0, 0.0)})
        self.assertEqual("Twin", self.scene.objects[self.scene.active_object_id].name)
        material = self.engine.execute("create_material", {"name": "Red", "diffuse_color": (1, 0, 0, 1)}).details
        self.engine.execute("assign_material", {"object_id": head, "material_id": material["material_id"]})
        self.assertEqual({material["material_id"]}, {self.scene.objects[i].material_id
                                                     for i in (self.first.id, self.second.id)})
        self.assertEqual(12, self.engine.execute(
            "set_smoothing", {"object_ids": [head], "mode": "smooth"}).details["polygons"])
        self.engine.execute("isolate_objects", {"object_ids": [head]})
        self.assertFalse(self.scene.objects[self.first.id].hidden)
        count = len(self.scene.objects)
        self.engine.execute("delete_object", {"object_id": head})
        self.assertEqual(count - 3, len(self.scene.objects))
        self.assertTrue(self.engine.undo())
        self.assertIn(self.first.id, self.scene.objects)

    def test_the_head_itself_cannot_be_edited(self):
        head = self._group(self.first, self.second)
        with self.assertRaisesRegex(OperationError, "Open the group"):
            self.engine.execute("set_object_modifiers", {"object_id": head, "modifiers": [
                {"id": str(uuid.uuid4()), "name": "One", "type": "shell", "enabled": True, "parameters": {"thickness": 0.1}}]})
        with self.assertRaisesRegex(ValueError, "Open the group"):
            self.scene.set_component_selection(head, "vertex", [])

    def test_pivot_of_a_group(self):
        head = self._group(self.first, self.second)
        middle = object_world_origin(self.scene, head)
        run = lambda action, **extra: self._still(lambda: self.engine.execute(
            "set_pivot", {"object_id": head, "action": action, **extra}), self.first, self.second)
        run("move", value=(1.0, 2.0, 3.0))
        run("rotate", value=(0.0, 0.0, 30.0))
        run("center")
        run("reset")
        np.testing.assert_allclose(object_world_origin(self.scene, head), middle, atol=1e-9)

    def test_exports_hold_the_members_in_place_and_no_empty_head(self):
        from nexus_studio.collada_export import export_collada
        from nexus_studio.live_mesh import build_snapshot, capture_snapshot_source
        from nexus_studio.obj_io import export_obj, import_obj
        from nexus_studio.stl_io import export_stl
        self.second.scale = (-1.0, 1.0, 1.0)
        head = self._group(self.first, self.second)
        self.engine.execute("rotate_object_world", {"object_id": head, "turn": (10.0, 20.0, 30.0)})
        self.engine.execute("scale_object", {"object_id": head, "factors": (2.0, 1.0, 1.0)})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "group.obj"
            export_obj(path, self.scene, (head,))
            back = Scene()
            import_obj(path, back)
            self.assertEqual(2, len(back.objects))
            for source, item in zip((self.first, self.second), back.objects):
                np.testing.assert_allclose(sorted(_world(back, item).round(5).tolist()),
                                           sorted(_world(self.scene, source.id).round(5).tolist()), atol=1e-4)
                self.assertAlmostEqual(_volume(back, item), _volume(self.scene, source.id), places=4)
                self.assertGreater(_volume(back, item), 0)
            self.assertEqual(84 + 24 * 50, export_stl(Path(directory) / "group.stl", self.scene, (head,)).stat().st_size)
            text = Path(export_collada(Path(directory) / "group.dae", self.scene, (head,))).read_text("utf-8")
            self.assertEqual(2, text.count("<geometry "))
        self.scene.set_active(head)
        self.assertEqual(2, len(build_snapshot(self.scene)["meshes"]))
        self.assertEqual({self.first.id, self.second.id},
                         set(capture_snapshot_source(self.scene)["selection"]["object_ids"]))
        self.assertEqual([self.first.id, self.second.id], meshes_of(self.scene, [head]))


@unittest.skipUnless(HAS_QT, "PySide6 is an optional desktop dependency")
class JoiningWindowTests(unittest.TestCase):
    _window_tests = test_part_editing.PartEditingWindowTests
    setUpClass = classmethod(_window_tests.setUpClass.__func__)
    tearDown = _window_tests.tearDown
    _drag, _select_top = _window_tests._drag, _window_tests._select_top

    def setUp(self):
        self._window_tests.setUp(self)
        self.other = self.scene.add_box("Other", (1, 1, 1))
        self.other.position = (-3.0, 0.0, 0.0)
        self.canvas.state.distance = 12.0
        self._pick(self.box.id)

    def _pick(self, *ids):
        self.window.scene.set_object_selection(list(ids), ids[-1])
        self.window.refresh_scene()

    def _click(self, object_id, spot=(0.4, 0.4)):
        from nexus_studio.viewport_render import project_world_point
        low, high = object_bounds(self.window.scene, object_id)
        point = tuple(low[i] + spot[0] * (high[i] - low[i]) for i in range(3))
        self._drag(project_world_point(self.canvas.state, 500, 400, point)[0], (0, 0))

    def test_clicking_joins_until_done(self):
        window = self.window
        third = self.scene.add_box("Third", (1, 1, 1))
        third.position = (0.0, 0.0, 3.0)
        self._pick(self.box.id)
        window.attach_tools.button.click()
        self.assertTrue(window.attach_tools.on)
        self.assertIsNone(window._gizmo_tool())
        self.assertFalse(window.tool_row.done.isHidden())
        self._click(self.other.id)
        self._click(third.id)
        self.assertEqual([self.box.id], list(window.scene.objects))
        self.assertEqual(18, len(window.scene.objects[self.box.id].mesh.faces))
        window.tool_row.done.click()
        self.assertFalse(window.attach_tools.on or window.attach_tools.button.isChecked())
        window.undo()
        window.undo()
        self.assertEqual(3, len(window.scene.objects))
        self._pick(self.other.id, self.box.id)
        window.attach_tools.selected.click()
        self.assertEqual("Box", window.scene.objects[self.box.id].name)
        self.assertEqual([], self.errors)

    def test_detach_button(self):
        window = self.window
        self.assertFalse(window.attach_tools.detach_button.isEnabled())
        self._select_top("face")
        self.assertTrue(window.attach_tools.detach_button.isEnabled())
        with patch.object(window.attach_tools, "_ask", return_value=("Lid", False, False)):
            window.attach_tools.detach_button.click()
        self.assertEqual("Lid", window.active_object().name)
        self.assertEqual("object", window.scene.selection_mode)
        self.assertEqual([], self.errors)

    def test_a_click_selects_the_group_and_an_open_group_gives_single_objects(self):
        window = self.window
        self._pick(self.box.id, self.other.id)
        window.group_tools.buttons["group"].click()
        head = window.scene.active_object_id
        self.assertEqual("closed", window.scene.objects[head].group)
        window.scene.set_active(None)
        window.refresh_scene()
        self._click(self.other.id)
        self.assertEqual([head], window.scene.selected_object_ids)
        window._explorer_items[self.box.id].setSelected(True)
        self.assertEqual([head], window.scene.selected_object_ids)
        self.assertIn("[Group_001]", window._explorer_items[head].text(0))
        window._set_transform_tool("move")
        before = _world(window.scene, self.box.id), _world(window.scene, self.other.id)
        _center, axes = window._transform_gizmo(self.canvas)
        self._drag(axes[2][0], (0, -40))
        for item, points in zip((self.box.id, self.other.id), before):
            np.testing.assert_allclose(_world(window.scene, item) - points,
                                       np.tile((0, 0, 1.2), (len(points), 1)), atol=1e-9)
        window.set_edit_level("vertex")
        self.assertIn("Open the group", self.errors.pop())
        self.assertEqual("object", window.selection_mode.currentData())
        window.group_tools.menu_actions["open"].trigger()
        window._set_transform_tool("select")
        self._click(self.other.id)
        self.assertEqual([self.other.id], window.scene.selected_object_ids)
        window.group_tools.buttons["close"].click()
        self.assertEqual([head], window.scene.selected_object_ids)
        window.group_tools.buttons["ungroup"].click()
        self.assertNotIn(head, window.scene.objects)
        window.undo()
        self.assertEqual([head], window.scene.selected_object_ids)
        self.assertEqual([], self.errors)

    def test_copying_a_group_by_dragging_shows_and_copies_everything(self):
        window = self.window
        self._pick(self.box.id, self.other.id)
        window.group_tools.apply("group")
        window._set_transform_tool("move")
        window._copy_next = True
        _center, axes = window._transform_gizmo(self.canvas)
        self._drag(axes[2][0], (0, -40), release=False)
        self.assertEqual(6, len(window.scene.objects))
        window.scene.validate()
        window._cancel_transform_drag(self.canvas)
        self.assertEqual(3, len(window.scene.objects))
        window._copy_next = True
        with patch.object(window, "_ask_copies", return_value=(1, "")):
            self._drag(axes[2][0], (0, -40))
            self.app.processEvents()
        self.assertEqual(6, len(window.scene.objects))

    def test_brackets_menus_and_drawing(self):
        from PySide6.QtGui import QImage, QPainter
        window = self.window
        self._pick(self.box.id, self.other.id)

        def picture():
            image = QImage(500, 400, QImage.Format.Format_ARGB32)
            image.fill(0)
            painter = QPainter(image)
            window.group_tools.draw(painter, self.canvas)
            painter.end()
            return bytes(image.constBits())

        plain = picture()
        window.group_tools.apply("group")
        head = window.scene.active_object_id
        self.assertNotEqual(plain, picture())
        names = [action.text() for action in window.object_context_menu(head).actions()]
        self.assertTrue({"Ungroup", "Open Group", "Delete Object"} <= set(names))
        self.assertNotIn("Edit Vertices", names)
        self.assertTrue(window.group_tools.menu_actions["ungroup"].isEnabled())
        self.assertFalse(window.group_tools.menu_actions["remove"].isEnabled())
        window.frame_selected()
        window.snap_toggle.setChecked(True)
        window.snapping.everything()
        from nexus_studio.viewport_render import project_scene
        self.assertTrue(project_scene(window.scene, self.canvas.state, 500, 400).faces)
        self.assertEqual([], self.errors)


if __name__ == "__main__":
    unittest.main()
