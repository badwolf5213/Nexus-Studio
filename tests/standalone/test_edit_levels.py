# SPDX-License-Identifier: GPL-2.0-or-later
"""Edit Poly: editing on top of modifiers, changing what is below, and opening another level."""

from dataclasses import replace
import json
import math
import unittest

import numpy as np

from nexus_studio.edit_levels import applied, flattened, level_id, pack, stack, unpack
from nexus_studio.live_mesh import build_snapshot
from nexus_studio.operations import OperationEngine, OperationError
from nexus_studio.scene import Scene, SceneError
from nexus_studio.viewport_render import object_world_matrix
from tests.standalone import test_deforms, test_line_models
from tests.standalone.test_line_models import HAS_QT, closed, size as volume
from tests.standalone.test_modifier_list import modifier


def shown(obj):
    return np.array(obj.shown_mesh().vertices)


class EditPolyTests(unittest.TestCase):
    scene, _run = test_deforms.DeformTests.scene, test_deforms.DeformTests._run

    def setUp(self):
        self.engine = OperationEngine(Scene())
        self.box = self._box()

    def _box(self, size=2.0, segments=1):
        return self._run("create_shape", kind="box", name="b", settings={
            "width": size, "depth": size, "height": size, "width_segments": segments, "depth_segments": segments,
            "height_segments": segments}).created_object_ids[0]

    def _obj(self, item=None):
        return self.scene.objects[item or self.box]

    def _edit(self, item=None):
        return self._run("add_edit_poly", object_id=item or self.box).details["modifier_id"]

    def _open(self, modifier_id=None, item=None):
        self._run("open_modifier", object_id=item or self.box, **({"modifier_id": modifier_id} if modifier_id else {}))

    def _top(self, item=None):
        """The polygon that faces up."""
        mesh = self._obj(item).mesh
        return max(range(len(mesh.faces)), key=lambda face: np.mean([mesh.vertices[i][2] for i in mesh.faces[face]]))

    def _resize(self, item=None, **values):
        self._run("set_shape", object_id=item or self.box, settings=values)

    def test_a_new_one_changes_nothing_and_opens(self):
        self._run("deform_object", object_id=self.box, kind="taper", amount=-0.5)
        before = shown(self._obj())
        first = self._edit()
        obj = self._obj()
        self.assertEqual((first, [], None), (level_id(obj), obj.modifiers, obj.shape))
        self.assertEqual(["taper", "edit_poly"], [item["type"] for item in stack(obj)])
        np.testing.assert_array_equal(before, np.array(obj.mesh.vertices))
        self._open()
        obj = self._obj()
        self.assertEqual((None, "box"), (level_id(obj), self.scene.shape_settings(self.box)[0]))
        np.testing.assert_array_equal(before, shown(obj))
        for _step in range(3):
            self.engine.undo()
        self.assertEqual((None, []), (self._obj().below, self._obj().modifiers))

    def test_size_and_an_extruded_polygon(self):
        edit = self._edit()
        self._run("extrude_faces", object_id=self.box, face_indices=[self._top()], distance=1.0)
        self.assertAlmostEqual(12.0, volume(self._obj().shown_mesh()))
        self._open()
        self._resize(width=4.0, depth=4.0, height=2.0)
        mesh = self._obj().shown_mesh()
        self.assertTrue(closed(mesh))
        points = np.array(mesh.vertices)
        self.assertAlmostEqual(4.0, np.ptp(points[:, 0]))
        self.assertAlmostEqual(3.0, np.ptp(points[:, 2]))
        self._open(edit)
        self.assertEqual(points.tolist(), [list(spot) for spot in self._obj().mesh.vertices])
        self.assertEqual(edit, level_id(self._obj()))
        self.assertAlmostEqual(48.0, volume(self._obj().mesh))

    def test_edits_follow_turning_stretching_and_bending(self):
        item = self._box(segments=6)
        self._edit(item)
        mesh = self._obj(item).mesh
        corner = max(range(len(mesh.vertices)), key=lambda index: sum(mesh.vertices[index]))
        place = np.array(mesh.vertices[corner])
        self._run("move_vertices", object_id=item, vertex_indices=[corner], delta=(0.3, 0.2, 0.1))
        self._open(item=item)
        self._run("deform_object", object_id=item, kind="twist", angle=0.0)
        twist = self._obj(item).modifiers[-1]["id"]
        ids = [part["id"] for part in stack(self._obj(item))]
        self._run("change_stack", object_id=item, items=[{"id": found} for found in reversed(ids)])
        self.assertEqual(["twist", "edit_poly"], [part["type"] for part in stack(self._obj(item))])
        self._run("deform_object", object_id=item, kind="twist", modifier_id=twist, angle=90.0,
                  center=[0.0, 0.0, min(spot[2] for spot in self._obj(item).mesh.vertices)])
        pulled = shown(self._obj(item))[corner] - (-place[1], place[0], place[2])  # the top was turned by 90 degrees
        self.assertAlmostEqual(math.sqrt(0.14), float(np.linalg.norm(pulled)))  # as far away as before
        self.assertGreater(pulled @ (-0.2, 0.3, 0.1) / 0.14, 0.75)  # and in the direction the corner has now

    def test_edits_turn_with_the_model_but_keep_their_size(self):
        self._edit()
        self._run("extrude_faces", object_id=self.box, face_indices=[self._top()], distance=0.5)
        self._run("inset_face", object_id=self.box, face_index=self._top(), amount=0.25)
        obj = self._obj()
        self._open()
        data, base = self._obj().modifiers[0]["parameters"], self._obj().mesh
        spots, low = np.array(obj.shown_mesh().vertices), np.array(base.vertices)
        turn = np.array([(0.0, -1.0, 0.0), (0.6, 0.0, -0.8), (0.8, 0.0, 0.6)])
        there = lambda points: points @ turn.T + (3.0, 4.0, 5.0)
        made = applied(replace(base, vertices=list(map(tuple, there(low).tolist()))), data)
        np.testing.assert_allclose(there(spots), np.array(made.vertices), atol=1e-9)
        made = applied(replace(base, vertices=list(map(tuple, (3.0 * low).tolist()))), data)
        self.assertTrue(closed(made))
        self.assertAlmostEqual(6.0 + 0.5, np.ptp(np.array(made.vertices)[:, 2]))
        made = applied(replace(base, vertices=list(map(tuple, (low * (1.0, 1.0, 1.0)).tolist()))), data)
        self.assertEqual(spots.tolist(), [list(spot) for spot in made.vertices])

    def test_a_cut_stays_on_the_surface(self):
        self._edit()
        self._run("inset_face", object_id=self.box, face_index=self._top(), amount=0.5)
        inner = [index for index, spot in enumerate(self._obj().mesh.vertices) if abs(spot[0]) < 0.9]
        self.assertEqual(4, len(inner))
        before = np.array(self._obj().mesh.vertices)[inner]
        self._open()
        self._resize(width=6.0, depth=2.0, height=4.0)
        after = shown(self._obj())[inner]
        np.testing.assert_allclose(before[:, 0] * 3.0, after[:, 0], atol=1e-9)
        np.testing.assert_allclose(before[:, 1], after[:, 1], atol=1e-9)
        np.testing.assert_allclose(shown(self._obj())[:, 2].max(), after[:, 2], atol=1e-9)

    def test_a_moved_corner_keeps_its_distance(self):
        self._edit()
        self._run("move_vertices", object_id=self.box, vertex_indices=[0], delta=(0.5, 0.25, -0.5))
        self._open()
        self._resize(width=6.0, depth=2.0, height=1.0)
        moved = shown(self._obj()) - np.array(self._obj().mesh.vertices)
        np.testing.assert_allclose((0.5, 0.25, -0.5), moved[0], atol=1e-9)
        np.testing.assert_allclose(0.0, moved[1:], atol=1e-12)

    def test_another_number_of_points_is_refused(self):
        self._edit()
        self._run("move_vertices", object_id=self.box, vertex_indices=[0], delta=(0.5, 0.0, 0.0))
        self._open()
        with self.assertRaisesRegex(OperationError, "8 points.*26"):
            self._resize(width=2.0, depth=2.0, height=2.0, width_segments=2, depth_segments=2, height_segments=2)
        with self.assertRaisesRegex(OperationError, "Edit Poly"):
            self._run("delete_mesh_faces", object_id=self.box, face_indices=[0, 1, 2, 3, 4])
        self.assertEqual("box", self.scene.shape_settings(self.box)[0])

    def test_a_line_keeps_its_points(self):
        line = self._run("create_shape", kind="rectangle", name="r", settings={"width": 2.0, "depth": 2.0}).created_object_ids[0]
        with self.assertRaisesRegex(OperationError, "line"):
            self._edit(line)
        self._run("extrude_spline", object_id=line, amount=1.0)
        edit = self._edit(line)
        obj = self._obj(line)
        self.assertIsNone(obj.spline)
        self._run("extrude_faces", object_id=line, face_indices=[self._top(line)], distance=0.5)
        self.assertAlmostEqual(6.0, abs(volume(obj.shown_mesh())))
        self._open(item=line)
        self.assertIsNotNone(self._obj(line).spline)
        self._run("extrude_spline", object_id=line, amount=2.0)
        self.assertAlmostEqual(10.0, abs(volume(self._obj(line).shown_mesh())))
        again = Scene.from_dict(json.loads(json.dumps(self.scene.to_dict())))
        np.testing.assert_array_equal(shown(self._obj(line)), shown(again.objects[line]))
        self._open(edit, item=line)
        self.assertAlmostEqual(10.0, abs(volume(self._obj(line).mesh)))

    def test_two_of_them_with_a_modifier_between(self):
        first = self._edit()
        self._run("move_vertices", object_id=self.box, vertex_indices=[0], delta=(0.2, 0.0, 0.0))
        self._run("set_object_modifiers", object_id=self.box, modifiers=[modifier("subdivision", levels=1)])
        smooth = self._obj().modifiers[0]["id"]
        second = self._edit()
        self._run("move_vertices", object_id=self.box, vertex_indices=[5], delta=(0.0, 0.0, 0.7))
        final = shown(self._obj())
        self.assertEqual([first, smooth, second], [item["id"] for item in stack(self._obj())])
        for wanted, inside in ((first, 8), (second, 26), (smooth, 8), (first, 8), (None, 8), (second, 26)):
            self._open(wanted)
            self.assertEqual(inside, len(self._obj().mesh.vertices))
            np.testing.assert_allclose(final, shown(self._obj()), atol=1e-12)
        self._open(first)
        self._run("move_vertices", object_id=self.box, vertex_indices=[0], delta=(-0.2, 0.0, 0.0))
        self.assertEqual(26, len(self._obj().shown_mesh().vertices))
        self.assertGreater(np.abs(shown(self._obj()) - final).max(), 0.01)

    def test_names_switches_copies_and_removing(self):
        first = self._edit()
        self._run("extrude_faces", object_id=self.box, face_indices=[self._top()], distance=1.0)
        self._run("deform_object", object_id=self.box, kind="stretch", stretch=1.0)
        rows = lambda: [{key: item[key] for key in ("id", "name", "enabled")} for item in stack(self._obj())]
        before, items = shown(self._obj()), rows()
        self._run("change_stack", object_id=self.box, items=[{**items[0], "name": "Chimney"}, items[1]])
        self.assertEqual((first, "Chimney"), (level_id(self._obj()), rows()[0]["name"]))
        np.testing.assert_array_equal(before, shown(self._obj()))
        self._run("change_stack", object_id=self.box, items=[{**items[0], "enabled": False}, items[1]])
        self.assertIsNone(level_id(self._obj()))
        self.assertAlmostEqual(4.0, np.ptp(shown(self._obj())[:, 2]))
        self._open(first)
        self.assertTrue(rows()[0]["enabled"])
        np.testing.assert_allclose(before, shown(self._obj()), atol=1e-12)
        self._run("change_stack", object_id=self.box, items=[items[1]])
        self.assertEqual((None, "box"), (self._obj().below, self.scene.shape_settings(self.box)[0]))
        for wrong in ([{"id": "x"}], "all", [items[1], items[1]], [{**items[1], "enabled": "yes"}]):
            with self.assertRaises(OperationError, msg=wrong):
                self._run("change_stack", object_id=self.box, items=wrong)

    def test_collapse(self):
        taper = self._run("deform_object", object_id=self.box, kind="taper", amount=-0.5).details["modifier_id"]
        first = self._edit()
        self._run("move_vertices", object_id=self.box, vertex_indices=[0], delta=(0.2, 0.0, 0.0))
        before = shown(self._obj())
        self._run("collapse_modifiers", object_id=self.box, modifier_id=taper)
        self.assertEqual((first, 1), (level_id(self._obj()), len(stack(self._obj()))))
        np.testing.assert_array_equal(before, shown(self._obj()))
        self._run("collapse_modifiers", object_id=self.box)
        self.assertEqual((None, []), (self._obj().below, stack(self._obj())))
        np.testing.assert_array_equal(before, np.array(self._obj().mesh.vertices))

    def test_pivot_copies_and_export(self):
        self._run("deform_object", object_id=self.box, kind="taper", amount=-0.5)
        edit = self._edit()
        self._run("extrude_faces", object_id=self.box, face_indices=[self._top()], distance=1.0)
        before = shown(self._obj())
        for modifier_id in (edit, None):  # at the open Edit Poly, and with it as a modifier
            self._open(modifier_id)
            self._run("set_pivot", object_id=self.box, action="move", value=(1.0, 2.0, 3.0))
            self._run("set_pivot", object_id=self.box, action="rotate", value=(0.0, 0.0, 90.0))
            obj = self._obj()
            matrix = np.array(object_world_matrix(self.scene, self.box))
            np.testing.assert_allclose(before, shown(obj) @ matrix[:3, :3].T + matrix[:3, 3], atol=1e-9)
            other = flattened(obj) if modifier_id else obj
            np.testing.assert_allclose(shown(obj), shown(other), atol=1e-9)
            self.assertEqual("box", (other.shape or {}).get("kind"))
        self._open()
        self.assertEqual("box", self.scene.shape_settings(self.box)[0])
        copied = self._run("duplicate_object", object_id=self.box, name="copy").created_object_ids[0]
        self._open(edit, item=copied)
        self.assertIsNone(self._obj().below)
        self.assertEqual(len(before), len(self._obj(copied).mesh.vertices))
        self.assertTrue(build_snapshot(self.scene, [copied, self.box]))

    def test_materials_and_uvs_of_edited_polygons_stay(self):
        self._edit()
        stone = self._run("create_material", name="Stone")
        stone = next(iter(self.scene.materials))
        self._run("assign_face_material", object_id=self.box, face_indices=[0], material_id=stone)
        self._open()
        self.assertFalse(any(self._obj().mesh.face_material_ids))
        self.assertEqual(stone, self._obj().shown_mesh().face_material_ids[0])
        self.assertTrue(build_snapshot(self.scene, [self.box]))

    def test_damaged_data_is_refused(self):
        self._edit()
        good = self.scene.to_dict()
        for wrong in (5, "", "abc", pack({"id": 1}), pack([1])[:-6], pack({**unpack(self._obj().below), "id": "no"}),
                      pack({**unpack(self._obj().below), "mesh": {"vertices": [[0, 0]], "faces": []}})):
            data = json.loads(json.dumps(good))
            data["objects"][0]["below"] = wrong
            with self.assertRaises(SceneError, msg=str(wrong)[:40]):
                Scene.from_dict(data)
        self._open()
        data = json.loads(json.dumps(self.scene.to_dict()))
        data["objects"][0]["modifiers"][0]["parameters"]["edit"] = pack({"base": {}, "mesh": {}})
        with self.assertRaises(SceneError):
            Scene.from_dict(data)

    def test_old_projects_save_as_before(self):
        self.assertNotIn("below", self.scene.to_dict()["objects"][0])


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class EditPolyWindowTests(unittest.TestCase):
    _tests = test_line_models.LineModelWindowTests
    setUpClass = classmethod(_tests.setUpClass.__func__)
    tearDown, _paint, _view = _tests.tearDown, _tests._paint, _tests._view

    def setUp(self):
        self._tests.setUp(self)
        self.list, self.actions = self.window.modifier_stack, self.window.modifier_actions
        self.item = self.window._run("create_shape", {"kind": "box", "name": "b", "settings": {
            "width": 2.0, "depth": 2.0, "height": 2.0}}).created_object_ids[0]
        self.scene.set_object_selection([self.item], self.item)
        self.window.refresh_scene()

    def _obj(self):
        return self.scene.objects[self.item]

    def _rows(self):
        return [self.list.item(row).text() for row in range(self.list.count())], self.list.currentItem().text()

    def test_clicking_through_the_levels(self):
        window = self.window
        window._run("deform_object", {"object_id": self.item, "kind": "taper", "amount": -0.5})
        window.modifier_type.setCurrentIndex(window.modifier_type.findData("edit_poly"))
        window.add_modifier()
        self.assertEqual((["Edit Poly", "Taper", "Box"], "Edit Poly"), self._rows())
        self.assertTrue(window.modifier_form.isRowVisible(window.edit_poly_note))
        window.set_edit_level("vertex")
        window._run("move_vertices", {"object_id": self.item, "vertex_indices": [0], "delta": (0.3, 0.0, 0.0)})
        self._paint()
        self.list.setCurrentRow(1)
        self.assertEqual((None, "object", "Taper"), (level_id(self._obj()), self.scene.selection_mode, self._rows()[1]))
        self.assertTrue(window.modifier_form.isRowVisible(window.deform_panel))
        self.assertFalse(window.modifier_form.isRowVisible(window.edit_poly_note))
        window.deform_panel.fields["amount"].setValue(0.5)
        self._paint()
        self.list.setCurrentRow(2)
        self.assertEqual("Box", self._rows()[1])
        window._run("set_shape", {"object_id": self.item, "settings": {"width": 3.0, "depth": 2.0, "height": 2.0}})
        self.list.setCurrentRow(0)
        self.assertEqual((self.list.currentData(), "Edit Poly"), (level_id(self._obj()), self._rows()[1]))
        window.engine.undo()
        window.refresh_scene()
        self.assertEqual((None, "Box"), (level_id(self._obj()), self._rows()[1]))
        self.assertEqual([], self.errors)

    def test_list_actions_on_an_open_edit_poly(self):
        window = self.window
        window.add_edit_poly(self.item)
        edit = self.list.currentData()
        window._run("move_vertices", {"object_id": self.item, "vertex_indices": [0], "delta": (0.3, 0.0, 0.0)})
        self.actions.rename(edit, "Details")
        self.assertEqual((["Details", "Box"], "Details"), self._rows())
        window.modifier_enabled.click()
        self.assertFalse(stack(self._obj())[0]["enabled"])
        self.assertEqual("Box", self._rows()[1])
        self.list.setCurrentRow(0)
        self.assertTrue(window.modifier_enabled.isChecked())
        self.actions.duplicate(edit)
        self.assertEqual(["Details", "Details", "Box"], self._rows()[0])
        self.assertEqual(edit, level_id(self._obj()))
        self.assertEqual(edit, self.list.currentData())
        window.remove_modifier()
        self.assertEqual(1, len(stack(self._obj())))
        names = [action.text() for action in window.object_context_menu(self.item).actions()]
        self.assertTrue({"Add Edit Poly", "Convert to Editable Poly"} <= set(names))
        window.drag_tools.start_deform("bend")
        window.deform_panel.fields["angle"].setValue(20.0)
        self._paint()
        self.actions.collapse()
        self.assertEqual((["Editable Poly"], []), (self._rows()[0], self.errors))

    def test_a_refused_change_keeps_the_level(self):
        window = self.window
        window.add_edit_poly(self.item)
        window._run("move_vertices", {"object_id": self.item, "vertex_indices": [0], "delta": (0.3, 0.0, 0.0)})
        window._run("set_object_modifiers", {"object_id": self.item, "modifiers": [modifier("subdivision", levels=1)]})
        self.actions.reorder([row[0] for row in reversed(self.list.shown)])
        self.assertIn("8 points", self.errors.pop())
        self.assertEqual(["Subdivision", "Edit Poly", "Box"], self._rows()[0])
        self.assertIsNotNone(self._obj().below)
