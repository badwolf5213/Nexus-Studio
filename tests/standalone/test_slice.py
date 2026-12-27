# SPDX-License-Identifier: GPL-2.0-or-later
"""The Slice modifier: what it cuts, its cut faces, and its handles and settings in the window."""

import json
import random
import unittest

import numpy as np

from nexus_studio.mesh_check import check
from nexus_studio.operations import OperationEngine, OperationError
from nexus_studio.scene import MeshData, Scene
from nexus_studio.slicing import DEFAULTS, KINDS, _rings, find, frame, heights, moved, sliced
from tests.standalone import test_line_models
from tests.standalone.test_line_models import HAS_QT, closed, size
from tests.standalone.test_symmetry import same_points


def settings(**values):
    return {**DEFAULTS["slice"], **values}


def models():
    scene = Scene()
    return {"box": scene.add_box("b", (2, 2, 2)).mesh, "ball": scene.add_sphere("s", 1).mesh,
            "ring": scene.add_torus("t", 1, 0.3).mesh, "tube": scene.add_cylinder("c", 1, 2).mesh}


class SliceTests(unittest.TestCase):
    _tests = test_line_models.LineModelTests
    scene, _run, _line, _world = _tests.scene, _tests._run, _tests._line, _tests._world

    def setUp(self):
        self.engine = OperationEngine(Scene())

    def _box(self, segments=1):
        return self._run("create_shape", kind="box", name="Box", settings={
            "width": 2.0, "depth": 1.0, "height": 1.0, "width_segments": segments}).created_object_ids[0]

    def _slice(self, item, **values):
        self._run("slice_object", object_id=item, **values)
        return self.scene.objects[item].shown_mesh()

    def _values(self, item):
        return find(self.scene.objects[item])["parameters"]

    def test_halves_are_closed_and_add_up(self):
        chance = random.Random(4)
        for name, mesh in models().items():
            for _try in range(6):
                place = settings(axis=chance.choice("XYZ"), tilt=[chance.uniform(-80, 80), chance.uniform(-80, 80)],
                                 center=[chance.uniform(-0.2, 0.2) for _part in range(3)])
                found = {kind: sliced(mesh, {**place, "kind": kind}) for kind in KINDS}
                with self.subTest(name, **place):
                    for made in found.values():
                        self.assertTrue(closed(made))
                    self.assertAlmostEqual(size(mesh), size(found["refine"]), 6)
                    self.assertAlmostEqual(size(mesh), size(found["split"]), 6)
                    self.assertAlmostEqual(size(mesh), size(found["remove_top"]) + size(found["remove_bottom"]), 6)
                    self.assertEqual(len(found["split"].vertices),
                                     len(found["remove_top"].vertices) + len(found["remove_bottom"].vertices))
                    self.assertLessEqual(heights(found["remove_top"].vertices, place).max(), 1e-4)
                    self.assertGreaterEqual(heights(found["remove_bottom"].vertices, place).min(), -1e-4)
                    self.assertFalse(any(check(found["split"]).places.values()))

    def test_a_ring_gets_two_cut_faces_or_one_with_a_hole(self):
        ring = models()["ring"]
        across = sliced(ring, settings(axis="X", kind="remove_top"))
        self.assertEqual(2, across.face_smoothing.count(0) if across.face_smoothing else
                         sum(len(face) > 4 for face in across.faces))
        flat = sliced(ring, settings(kind="remove_top"))  # points of the ring lie on the sheet
        self.assertTrue(closed(flat))

    def test_without_cap_it_stays_open(self):
        for kind in ("split", "remove_top", "remove_bottom"):
            self.assertFalse(closed(sliced(models()["box"], settings(kind=kind, cap=False))))

    def test_cutting_along_edges_that_are_there(self):
        box = sliced(models()["box"], settings())
        self.assertEqual((12, 10), (len(box.vertices), len(box.faces)))
        again = sliced(box, settings())  # nothing left to cut
        self.assertEqual((12, 10), (len(again.vertices), len(again.faces)))
        half = sliced(box, settings(kind="remove_top"))
        self.assertTrue(closed(half))
        self.assertAlmostEqual(4.0, size(half))

    def test_a_sheet_beside_the_model_changes_nothing(self):
        for kind in KINDS:
            for at in (1.0, -1.0, 9.0):
                box = models()["box"]
                self.assertEqual(box.faces, sliced(box, settings(kind=kind, center=[0.0, 0.0, at])).faces)

    def test_an_open_model_and_loose_ends(self):
        plane = MeshData([(-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0)], [(0, 1, 2, 3)])
        made = sliced(plane, settings(axis="X", kind="split"))
        self.assertEqual((8, 2), (len(made.vertices), len(made.faces)))
        self.assertEqual([], _rings({1: [2], 2: [1, 3], 3: [2]}))
        self.assertEqual([3, 3], sorted(map(len, _rings({  # two loops that share a point
            0: [1, 2, 3, 4], 1: [0, 2], 2: [1, 0], 3: [0, 4], 4: [3, 0]}))))

    def test_textures_materials_and_smoothing_follow(self):
        box = models()["box"]
        box.uv_maps, box.active_uv_map = {"UVMap": [[(0, 0), (1, 0), (1, 1), (0, 1)] for _face in box.faces]}, "UVMap"
        box.face_material_ids, box.face_smoothing = ["m"] * 6, [3] * 6
        made = sliced(box, settings(kind="split", axis="X"))
        self.assertEqual({"m"}, set(made.face_material_ids))
        self.assertEqual([0, 0], [value for value in made.face_smoothing if value != 3])
        for face in made.uv_maps["UVMap"]:
            self.assertTrue(all(-1e-9 <= part <= 1.0 + 1e-9 for spot in face for part in spot))

    def test_it_starts_in_the_middle_and_keeps_its_place(self):
        item = self._box()
        self._run("set_pivot", object_id=item, action="move", value=[3.0, 0.0, 0.0])
        self.assertEqual((8 + 4, 10), (len(self._slice(item).vertices), len(self._slice(item).faces)))
        self._slice(item, axis="X", kind="remove_top")
        self.assertAlmostEqual(1.0, size(self.scene.objects[item].shown_mesh()))
        center = self._values(item)["center"]
        self._slice(item, tilt=[10.0, 0.0])
        self.assertEqual(center, self._values(item)["center"])
        self._slice(item, axis="Z")  # straight again
        self.assertEqual([0.0, 0.0], self._values(item)["tilt"])
        self.assertEqual(1, len(self.scene.objects[item].modifiers))
        self._slice(item, new=True, axis="Y")
        self.assertEqual(2, len(self.scene.objects[item].modifiers))

    def test_the_pivot_can_move_and_turn(self):
        item = self._box(segments=3)
        self._slice(item, axis="X", tilt=[25.0, -15.0], kind="remove_bottom")
        before = self._world(item)
        self._run("set_pivot", object_id=item, action="move", value=[0.4, 0.2, -0.3])
        self._run("set_pivot", object_id=item, action="rotate", value=[20.0, 35.0, 50.0])
        self.assertTrue(same_points(before, self._world(item), 6))
        place, shift = settings(tilt=[30.0, 5.0], center=[0.1, 0.2, 0.3]), np.eye(4)
        shift[:3, :3] *= 2.0
        self.assertTrue(np.allclose(2.0 * heights([(1, 2, 3)], place), heights([(2, 4, 6)], moved(place, shift))))
        ways = frame(place)
        self.assertTrue(np.allclose(np.eye(3), np.array([ways["normal"], ways["one"], ways["two"]])
                                    @ np.array([ways["normal"], ways["one"], ways["two"]]).T))

    def test_wrong_settings_and_objects_are_refused(self):
        item = self._box()
        for wrong in ({"axis": "Q"}, {"kind": "all"}, {"cap": 1}, {"tilt": [500.0, 0.0]}, {"tilt": 4.0},
                      {"center": [0.0, 0.0]}, {"align": "left"}, {"modifier_id": "none"}):
            with self.subTest(wrong), self.assertRaises(OperationError):
                self._run("slice_object", object_id=item, **wrong)
        self.assertEqual([], self.scene.objects[item].modifiers)
        group = self._run("group_objects", object_ids=[item]).created_object_ids[0]
        with self.assertRaises(OperationError):
            self._run("slice_object", object_id=group)

    def test_undo_saving_and_making_it_permanent(self):
        item = self._box()
        shown = self._slice(item, kind="split", axis="X")
        again = Scene.from_dict(json.loads(json.dumps(self.scene.to_dict())))
        self.assertEqual(shown.vertices, again.objects[item].shown_mesh().vertices)
        self._run("convert_to_editable_poly", object_id=item)
        self.assertEqual(shown.faces, self.scene.objects[item].mesh.faces)
        self.engine.undo()
        self.engine.undo()
        self.assertEqual([], self.scene.objects[item].modifiers)


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class SliceWindowTests(unittest.TestCase):
    _tests = test_line_models.LineModelWindowTests
    setUpClass = classmethod(_tests.setUpClass.__func__)
    setUp, tearDown, _drag, _view, _paint, _right_click = (
        _tests.setUp, _tests.tearDown, _tests._drag, _tests._view, _tests._paint, _tests._right_click)

    def _start(self):
        self._view("front")
        self.window._run("delete_object", {"object_id": self.box.id})
        item = self.window._run("create_shape", {"kind": "box", "name": "Box", "settings": {
            "width": 1.0, "depth": 0.6, "height": 0.8}}).created_object_ids[0]
        self.canvas.state.distance = 6.0
        self.scene.set_object_selection([item], item)
        self.window.refresh_scene()
        self.window.snap_toggle.setChecked(False)
        self.window.modifier_type.setCurrentIndex(self.window.modifier_type.findData("slice"))
        self.window.add_modifier()
        return self.scene.objects[item]

    def _obj(self):
        return self.window.active_object()

    def _spots(self):
        return {what: spot for what, spot, *_rest in self.window.drag_tools.handles(self.canvas)}

    def test_the_squares_move_and_tilt_the_sheet(self):
        self._start()
        tools = self.window.drag_tools
        self.assertEqual("slice", tools.tool)
        self.assertEqual({"slice", "tilt:0", "tilt:1"}, {what for what, *_rest in tools._places()})
        steps, before = len(self.window.engine._undo), self._spots()["slice"]
        self._drag(before, (0, -20))
        self.assertAlmostEqual(before[1] - 20, self._spots()["slice"][1], delta=2.0)
        self.assertEqual(steps + 1, len(self.window.engine._undo))
        middle = find(self._obj())["parameters"]["center"]
        name = next(what for what, spot in self._spots().items() if what != "slice"
                    and abs(spot[0] - before[0]) > 20)
        self._drag(self._spots()[name], (0, -25))
        tilt = find(self._obj())["parameters"]["tilt"]
        self.assertGreater(abs(tilt[int(name[-1])]), 5.0)
        self.assertEqual(0.0, tilt[1 - int(name[-1])])
        self.assertEqual(round(tilt[int(name[-1])]), tilt[int(name[-1])])
        self.assertTrue(np.allclose(middle, find(self._obj())["parameters"]["center"]))
        self._drag(self._spots()["slice"], (0, -900))  # it stays inside the model
        self.assertGreater(len(self._obj().shown_mesh().faces), 6)
        self._paint()
        self._right_click()
        self.assertIsNone(tools.tool)
        self.assertEqual([], self.errors)

    def test_the_settings_in_the_modify_tab(self):
        self._start()
        window, panel = self.window, self.window.slice_panel
        values = lambda: find(self._obj())["parameters"]
        self.assertTrue(panel.handles.isChecked())
        self.assertFalse(panel.isHidden())
        self.assertTrue(window.modifier_apply.isHidden())
        self.assertFalse(panel.form.isRowVisible(panel.cap))
        panel.kind.setCurrentIndex(panel.kind.findData("remove_top"))
        panel.kind.activated.emit(panel.kind.currentIndex())
        self.assertEqual("remove_top", values()["kind"])
        self.assertTrue(panel.form.isRowVisible(panel.cap))
        panel.cap.setChecked(False)
        self.assertFalse(closed(self._obj().shown_mesh()))
        panel.place.setValue(0.1 / panel._factor())
        self.assertAlmostEqual(0.1, values()["center"][2])
        panel.tilts[0].setValue(12.5)
        self.assertEqual([12.5, 0.0], values()["tilt"])
        panel._change(align="center")
        panel.handles.click()
        self.assertIsNone(window.drag_tools.tool)
        self.assertEqual([], self.errors)

    def test_the_row_and_the_menu(self):
        obj = self._start()
        window, row = self.window, self.window.tool_row
        self.assertNotIn("slice", row.pulls)
        self.assertFalse(row.mirror_axis.isHidden())
        next(action for action in row.mirror_axis.menu().actions() if action.text() == "X").trigger()
        self.assertEqual("X", find(self._obj())["parameters"]["axis"])
        self.assertEqual("Axis: X", row.mirror_axis.text())
        self.assertTrue(row.mirror_flip.isHidden())
        self.assertIn("Slice", [action.text() for action in window.object_context_menu(obj.id).actions()])
        row.done.click()
        self.assertIsNone(window.drag_tools.tool)
        window.engine.undo()
        window.engine.undo()
        window.refresh_scene()
        self.assertEqual([], self._obj().modifiers)
        self.assertEqual([], self.errors)


if __name__ == "__main__":
    unittest.main()
