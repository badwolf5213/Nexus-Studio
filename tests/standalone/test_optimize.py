# SPDX-License-Identifier: GPL-2.0-or-later
"""Optimize: the modifier that leaves out polygons, and its slider in the Modify tab."""

import unittest
import uuid

import numpy as np

from nexus_studio import mesh_check, optimize
from nexus_studio.operations import OperationEngine, OperationError
from nexus_studio.scene import MeshData, Scene, SceneError
from nexus_studio.simplify import count_triangles
from tests.standalone import test_everyday_tools


def _item(keep=50.0, borders=True, **more):
    return {"id": str(uuid.uuid4()), "name": "Optimize", "type": "optimize", "enabled": True,
            "parameters": {"keep": keep, "borders": borders}, **more}


def _sheet(count=12):
    row = count + 1
    vertices = [(x / count, y / count, 0.02 * ((x * 7 + y * 3) % 5)) for y in range(row) for x in range(row)]
    faces = [(y * row + x, y * row + x + 1, (y + 1) * row + x + 1, (y + 1) * row + x)
             for y in range(count) for x in range(count)]
    flat = [[(vertices[item][0], vertices[item][1]) for item in face] for face in faces]
    return MeshData(vertices, faces, {"Map": flat, "Light": [[(u / 2, v / 2) for u, v in face] for face in flat]}, "Map")


class OptimizeTests(unittest.TestCase):
    def setUp(self):
        optimize._ways.clear()
        optimize._results.clear()
        self.scene = Scene()
        self.engine = OperationEngine(self.scene)
        self.ball = self.scene.add_sphere("Ball", 1.0)

    def _made(self, mesh, keep, borders=True):
        made = optimize.optimized(mesh, {"keep": keep, "borders": borders})
        made.validate()
        return made

    def test_it_gets_to_the_number_and_keeps_the_form(self):
        full = count_triangles(self.ball.mesh)
        for keep in (75.0, 50.0, 25.0):
            made = self._made(self.ball.mesh, keep)
            self.assertLessEqual(abs(count_triangles(made) - full * keep / 100.0), 2)
            self.assertTrue(mesh_check.check(made).clean, keep)
            self.assertGreater(np.linalg.norm(np.array(made.vertices), axis=1).min(), 0.99)
            np.testing.assert_allclose(np.ptp(np.array(self.ball.mesh.vertices), axis=0), np.ptp(np.array(made.vertices), axis=0))

    def test_the_way_there_does_not_matter(self):
        def fresh(keep):
            optimize._ways.clear()
            optimize._results.clear()
            return self._made(self.ball.mesh, keep)
        wanted = {keep: fresh(keep) for keep in (90.0, 61.5, 40.0, 12.0, 0.1)}
        optimize._ways.clear()
        for keep in (12.0, 90.0, 0.1, 61.5, 40.0, 12.0, 0.1, 90.0):
            optimize._results.clear()
            self.assertEqual(wanted[keep], self._made(self.ball.mesh, keep), keep)

    def test_all_kept_is_the_model_itself(self):
        self.assertIs(self.ball.mesh, optimize.optimized(self.ball.mesh, {"keep": 100.0, "borders": True}))
        self.assertEqual([], optimize.optimized(MeshData([], []), {"keep": 10.0, "borders": True}).faces)

    def test_untouched_polygons_keep_their_corners(self):
        made = self._made(self.ball.mesh, 90.0)
        self.assertGreater(sum(len(face) == 4 for face in made.faces), 100)

    def test_every_uv_map_material_and_group_comes_along(self):
        mesh = _sheet()
        mesh.face_material_ids = ["left" if index % 12 < 6 else "right" for index in range(144)]
        mesh.face_smoothing = [1 if index < 72 else 2 for index in range(144)]
        made = self._made(mesh, 40.0)
        self.assertEqual(["Map", "Light"], list(made.uv_maps))
        self.assertEqual("Map", made.active_uv_map)
        for name, part in (("Map", 1.0), ("Light", 0.5)):
            for face, uvs in zip(made.faces, made.uv_maps[name]):
                for item, uv in zip(face, uvs):
                    np.testing.assert_allclose([value * part for value in made.vertices[item][:2]], uv, atol=1e-9)
        for face, material in zip(made.faces, made.face_material_ids):
            middle = sum(made.vertices[item][0] for item in face) / len(face)
            self.assertEqual("left" if middle < 0.5 else "right", material)
        self.assertEqual({1, 2}, set(made.face_smoothing))

    def test_open_edges_stay_when_asked(self):
        mesh = _sheet()
        rim = {point for point in mesh.vertices if point[0] in (0.0, 1.0) or point[1] in (0.0, 1.0)}
        self.assertLessEqual(rim, set(self._made(mesh, 5.0).vertices))
        self.assertFalse(rim <= set(self._made(mesh, 5.0, borders=False).vertices))

    def test_a_result_that_is_changed_does_not_spoil_the_next(self):
        made = self._made(self.ball.mesh, 50.0)
        made.vertices[0] = (9.0, 9.0, 9.0)
        made.faces.pop()
        self.assertNotEqual(made, self._made(self.ball.mesh, 50.0))

    def test_with_other_modifiers_saving_and_collapse(self):
        shell = {"id": str(uuid.uuid4()), "name": "Bend", "type": "subdivision", "enabled": True, "parameters": {"levels": 1}}
        item = _item(30.0)
        self.engine.execute("set_object_modifiers", {"object_id": self.ball.id, "modifiers": [shell, item]})
        obj = self.scene.objects[self.ball.id]
        before, after = optimize.numbers(obj, item["id"])
        self.assertAlmostEqual(0.3 * before, after, delta=2)
        again = Scene.from_dict(self.scene.to_dict()).objects[self.ball.id]
        self.assertEqual(obj.shown_mesh(), again.shown_mesh())
        self.engine.execute("collapse_modifiers", {"object_id": self.ball.id})
        self.assertEqual(after, count_triangles(self.scene.objects[self.ball.id].mesh))

    def test_a_model_on_a_skeleton_is_refused(self):
        box = self.scene.add_box("Coat", (1, 1, 1))
        box.collada_skin_controller = object()
        with self.assertRaisesRegex(SceneError, "bone weights"):
            self.scene.set_object_modifiers(box.id, [_item()])

    def test_wrong_settings_are_refused(self):
        for wrong in ({"keep": 0.0}, {"keep": 101.0}, {"keep": True}, {"keep": float("nan")}, {"borders": 1}):
            item = _item()
            item["parameters"].update(wrong)
            with self.assertRaises(OperationError):
                self.engine.execute("set_object_modifiers", {"object_id": self.ball.id, "modifiers": [item]})


class WindowTests(unittest.TestCase):
    """Optimize in the running window. The start is shared with the tests of the everyday tools."""

    setUpClass = classmethod(test_everyday_tools.WindowTests.setUpClass.__func__)
    tearDown = test_everyday_tools.WindowTests.tearDown

    def setUp(self):
        test_everyday_tools.WindowTests.setUp(self)
        self.ball = self.scene.add_sphere("Ball", 1.0)
        self.window.scene.set_active(self.ball.id)
        self.window.refresh_scene()
        self.panel = self.window.optimize_panel
        self.window.optimize_object(self.ball.id)

    def _keep(self):
        return self.window.scene.objects[self.ball.id].modifiers[-1]["parameters"]["keep"]

    def _count(self):
        return count_triangles(self.window.scene.objects[self.ball.id].shown_mesh())

    def test_from_the_menu_and_only_once(self):
        labels = [action.text() for action in self.window.object_context_menu(self.ball.id).actions()]
        self.assertIn("Optimize", labels)
        self.assertEqual("Modify", self.window.command_tabs.tabText(self.window.command_tabs.currentIndex()))
        self.assertFalse(self.panel.isHidden())
        self.assertTrue(self.window.modifier_apply.isHidden())
        self.window.optimize_object(self.ball.id)
        self.assertEqual(1, len(self.window.scene.objects[self.ball.id].modifiers))
        self.assertIn("960 triangles before, 480 now", self.panel.note.text())

    def test_dragging_shows_it_at_once_and_is_one_undo_step(self):
        steps = len(self.window.engine._undo)
        self.panel.slider.setSliderDown(True)
        for value in (45, 38, 25):
            self.panel.slider.setValue(value)
            self.panel._preview()
            self.assertAlmostEqual(9.6 * value, self._count(), delta=2)
            self.assertAlmostEqual(value, self.panel.keep.value())
        self.assertEqual(steps, len(self.window.engine._undo))
        self.panel.slider.setSliderDown(False)
        self.assertEqual((25.0, steps + 1), (self._keep(), len(self.window.engine._undo)))
        self.window.undo()
        self.assertEqual(50.0, self._keep())
        self.assertEqual(50, self.panel.slider.value())

    def test_numbers_and_the_check_box(self):
        self.panel.triangles.setValue(240)
        self.assertAlmostEqual(25.0, self._keep())
        self.panel.keep.setValue(12.5)
        self.assertAlmostEqual(12.5, self._keep())
        self.assertAlmostEqual(120, self.panel.triangles.value(), delta=2)
        self.panel.slider.setValue(60)  # as with a click beside the handle
        self.assertEqual(60.0, self._keep())
        self.panel.borders.setChecked(False)
        self.assertFalse(self.window.scene.objects[self.ball.id].modifiers[-1]["parameters"]["borders"])

    def test_it_says_when_there_is_nothing_left_to_take(self):
        self.window.optimize_object(self.box.id)
        self.panel.keep.setValue(1.0)
        self.assertIn("Fewer would break the form", self.panel.note.text())

    def test_undo_while_another_object_is_chosen(self):
        self.window.scene.set_object_selection([self.box.id], self.box.id)
        self.window.refresh_scene()
        self.window.undo()
        self.assertEqual([], self.window.scene.objects[self.ball.id].modifiers)


if __name__ == "__main__":
    unittest.main()
