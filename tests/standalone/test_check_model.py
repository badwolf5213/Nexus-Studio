# SPDX-License-Identifier: GPL-2.0-or-later
"""Check Model: finding what is wrong with a mesh, Repair, Close Holes, and the list in the Utilities tab."""

import random
import time
import unittest

from nexus_studio import mesh_check
from nexus_studio.operations import OperationEngine, OperationError
from nexus_studio.scene import Material, MeshData, Scene, SceneError
from tests.standalone import test_everyday_tools


def _split(mesh: MeshData) -> MeshData:
    """The same mesh with every polygon on its own points."""
    vertices, faces = [], []
    for face in mesh.faces:
        faces.append(tuple(range(len(vertices), len(vertices) + len(face))))
        vertices += [mesh.vertices[item] for item in face]
    return MeshData(vertices, faces, {name: [list(face) for face in uvs] for name, uvs in mesh.uv_maps.items()},
                    mesh.active_uv_map, list(mesh.face_material_ids), list(mesh.face_smoothing))


def _copy(mesh: MeshData, without=()) -> MeshData:
    kept = [index for index in range(len(mesh.faces)) if index not in without]
    return MeshData(list(mesh.vertices), [mesh.faces[index] for index in kept],
                    {name: [list(uvs[index]) for index in kept] for name, uvs in mesh.uv_maps.items()}, mesh.active_uv_map)


def _add(mesh: MeshData, face) -> None:
    mesh.faces.append(tuple(face))
    for uvs in mesh.uv_maps.values():
        uvs.append([(0.0, 0.0)] * len(face))


def _sheet(count=6):
    row = count + 1
    vertices = [(x / count, y / count, 0.0) for y in range(row) for x in range(row)]
    return vertices, [(y * row + x, y * row + x + 1, (y + 1) * row + x + 1, (y + 1) * row + x)
                      for y in range(count) for x in range(count)]


def _counts(mesh) -> dict:
    return {kind: len(places) for kind, places in mesh_check.check(mesh).places.items()}


class FindTests(unittest.TestCase):
    def setUp(self):
        self.scene = Scene()
        self.box = self.scene.add_box("Box", (2, 2, 2)).mesh
        self.ball = self.scene.add_sphere("Ball", 1.0).mesh

    def test_sound_models_are_clean(self):
        for mesh in (self.box, self.ball, self.scene.add_cylinder("Can", 1, 2).mesh, self.scene.add_torus("Ring", 1, 0.3).mesh):
            self.assertTrue(mesh_check.check(mesh).clean)
        self.assertTrue(mesh_check.check(MeshData([], [])).clean)

    def test_every_kind_is_found(self):
        mesh = _copy(self.ball)
        mesh.faces[9] = mesh.faces[9][::-1]
        self.assertEqual({"turned": [[9]]}, mesh_check.check(mesh).places)
        mesh = _copy(self.ball)
        _add(mesh, mesh.faces[9])
        self.assertEqual({"doubled": 1}, _counts(mesh))
        self.assertEqual({"holes": 1}, _counts(_copy(self.ball, {100})))
        self.assertEqual({"seams": 8}, _counts(_split(self.box)))
        inward = MeshData(list(self.box.vertices), [face[::-1] for face in self.box.faces])
        self.assertEqual({"inside_out": [[0, 1, 2, 3, 4, 5]]}, mesh_check.check(inward).places)
        self.box.vertices.append((5.0, 5.0, 5.0))
        self.assertEqual({"loose": [[8]]}, mesh_check.check(self.box).places)

    def test_a_polygon_inside_makes_shared_edges(self):
        mesh = _copy(self.box)
        a, b = sorted(next(iter(mesh.edges)))
        mesh.vertices.append((0.0, 0.0, 0.0))
        _add(mesh, (a, b, len(mesh.vertices) - 1))
        self.assertEqual([[(a, b)]], mesh_check.check(mesh).places["shared"])

    def test_two_holes_are_two_places_even_when_they_touch(self):
        vertices, faces = _sheet()
        mesh = MeshData(vertices, [face for index, face in enumerate(faces) if index not in (7, 14, 28)])
        holes = mesh_check.check(mesh).places["holes"]
        self.assertEqual([4, 4, 4, 24], sorted(map(len, holes)))

    def test_what_is_right_on_purpose_is_left_alone(self):
        vertices, faces = _sheet()
        count = len(vertices)
        both = MeshData(vertices * 2, faces + [tuple(item + count for item in face[::-1]) for face in faces])
        self.assertEqual({"holes": 2}, _counts(both))  # a leaf with a back side
        self.assertEqual({}, mesh_check.repair(both))
        moved = [(x + 2.0, y, z) for x, y, z in self.box.vertices]
        pair = MeshData(self.box.vertices + moved,
                        self.box.faces + [tuple(item + 8 for item in face) for face in self.box.faces])
        self.assertTrue(mesh_check.check(pair).clean)  # two boxes side by side

    def test_place_and_size_of_the_model_do_not_matter(self):
        random.seed(3)
        for size, away in ((0.01, 0.0), (1.0, 500.0), (200.0, -90.0)):
            mesh = _split(self.ball)
            mesh.vertices = [tuple(value * size + away + random.uniform(-1e-6, 1e-6) * size for value in point)
                             for point in mesh.vertices]
            self.assertEqual({"seams"}, set(_counts(mesh)))
            mesh_check.repair(mesh)
            self.assertTrue(mesh_check.check(mesh).clean)
            self.assertEqual(len(self.ball.vertices), len(mesh.vertices))


class RepairTests(unittest.TestCase):
    def setUp(self):
        self.scene = Scene()
        self.engine = OperationEngine(self.scene)
        self.object = self.scene.add_box("Box", (2, 2, 2))
        self.box = self.object.mesh
        self.ball = self.scene.add_sphere("Ball", 1.0).mesh

    def test_a_broken_box_becomes_sound(self):
        mesh = _split(self.box)
        mesh.face_smoothing = [1, 2, 3, 4, 5, 6]
        mesh.face_material_ids = ["a", "b", "c", "d", "e", "f"]
        uvs = {name: [list(face) for face in faces] for name, faces in mesh.uv_maps.items()}
        mesh.faces[2] = mesh.faces[2][::-1]
        for faces in mesh.uv_maps.values():
            faces[2].reverse()
        mesh.vertices.append((5.0, 5.0, 5.0))
        self.assertEqual({"loose": 1, "seams": 8, "turned": 1}, mesh_check.repair(mesh))
        self.assertTrue(mesh_check.check(mesh).clean)
        self.assertEqual((8, 6), (len(mesh.vertices), len(mesh.faces)))
        self.assertEqual([1, 2, 3, 4, 5, 6], mesh.face_smoothing)
        self.assertEqual(["a", "b", "c", "d", "e", "f"], mesh.face_material_ids)
        self.assertEqual(uvs, mesh.uv_maps)
        self.assertEqual({}, mesh_check.repair(mesh))

    def test_a_room_with_one_odd_polygon_stays_a_room(self):
        mesh = MeshData(list(self.ball.vertices), [face[::-1] for face in self.ball.faces])
        mesh.faces[5] = mesh.faces[5][::-1]
        self.assertEqual({"turned": 1}, mesh_check.repair(mesh))
        self.assertEqual({"inside_out": 1}, _counts(mesh))

    def test_a_mixed_up_ball_faces_outward(self):
        random.seed(1)
        mesh = _copy(self.ball)
        mesh.faces = [face[::-1] if random.random() < 0.6 else face for face in mesh.faces]
        mesh_check.repair(mesh)
        self.assertTrue(mesh_check.check(mesh).clean)

    def test_doubles_go_unless_their_material_differs(self):
        mesh = _copy(self.box)
        mesh.face_material_ids = ["a"] * 6 + ["a", "b"]
        _add(mesh, mesh.faces[0])
        _add(mesh, mesh.faces[1])
        report = mesh_check.check(mesh)
        self.assertEqual((2, 1), (report.count("doubled"), report.kept))
        self.assertEqual({"doubled": 1}, mesh_check.repair(mesh))
        self.assertEqual(["a"] * 6 + ["b"], mesh.face_material_ids)

    def test_polygons_without_size_leave_no_crack(self):
        points = [(0.0, 0.0, 0.0), (2.0, 0.0, 0.0), (1.0, 0.0, 0.0), (1.0, 1.0, 0.0), (1.0, -1.0, 0.0)]
        mesh = MeshData(points, [(0, 2, 1), (0, 1, 3), (0, 4, 2), (2, 4, 1)],
                        {"UVMap": [[(0.0, 0.0), (0.5, 0.0), (1.0, 0.0)], [(0.0, 0.0), (1.0, 0.0), (0.5, 1.0)],
                                   [(0.0, 0.0), (0.5, 0.2), (0.5, 0.0)], [(0.5, 0.0), (0.5, 0.2), (1.0, 0.0)]]}, "UVMap")
        self.assertEqual({"flat": 1, "holes": 1}, _counts(mesh))
        self.assertEqual({"flat": 1}, mesh_check.repair(mesh))
        self.assertEqual({"holes": 1}, _counts(mesh))
        self.assertEqual(4, len(mesh_check.check(mesh).places["holes"][0]))  # only the outline
        corner = {(item, uv) for face, uvs in zip(mesh.faces, mesh.uv_maps["UVMap"]) for item, uv in zip(face, uvs)}
        self.assertEqual({(0.5, 0.0)}, {uv for item, uv in corner if mesh.vertices[item] == (1.0, 0.0, 0.0)})

    def test_an_extrude_without_height_is_undone(self):
        mesh = _copy(self.box, {0})
        ring, count = self.box.faces[0], len(self.box.vertices)
        mesh.vertices += [self.box.vertices[item] for item in ring]
        top = tuple(range(count, count + 4))
        _add(mesh, top)
        for index in range(4):
            _add(mesh, (ring[index], ring[(index + 1) % 4], top[(index + 1) % 4], top[index]))
        self.assertEqual({"seams": 4, "flat": 4}, _counts(mesh))
        self.assertEqual({"seams": 4, "flat": 4}, mesh_check.repair(mesh))
        self.assertTrue(mesh_check.check(mesh).clean)
        self.assertEqual((8, 6), (len(mesh.vertices), len(mesh.faces)))

    def test_nothing_left_is_refused(self):
        mesh = MeshData([(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (2.0, 0.0, 0.0)], [(0, 1, 2)])
        with self.assertRaises(SceneError):
            mesh_check.repair(mesh)
        self.assertEqual(1, len(mesh.faces))

    def test_random_damage_is_mended_and_stays_mended(self):
        for seed in range(12):
            random.seed(seed)
            mesh = _split(self.ball) if seed % 2 else _copy(self.ball)
            for _time in range(20):
                index = random.randrange(len(self.ball.faces))
                if seed % 3 == 0:
                    _add(mesh, mesh.faces[index])
                elif seed % 3 == 1:
                    mesh.faces[index] = mesh.faces[index][::-1]
                else:
                    point = list(mesh.vertices[mesh.faces[index][0]])
                    mesh.vertices.append(tuple(point))
                    _add(mesh, (*mesh.faces[index][:2], len(mesh.vertices) - 1))
            mesh_check.repair(mesh)
            mesh.validate()
            self.assertTrue(mesh_check.check(mesh).clean, (seed, _counts(mesh)))
            self.assertEqual({}, mesh_check.repair(mesh))

    def test_the_operation_is_one_undo_step_for_all_objects(self):
        other = self.scene.add_box("Other", (1, 1, 1))
        for obj in (self.object, other):
            obj.mesh = _split(obj.mesh)
        self.scene.set_component_selection(self.object.id, "vertex", [20])
        before = self.scene.to_dict()
        result = self.engine.execute("repair_meshes", {"object_ids": [self.object.id, other.id]})
        self.assertEqual({"seams": 16}, result.details["repaired"])
        self.engine.undo()
        self.assertEqual(before["objects"], self.scene.to_dict()["objects"])

    def test_frozen_models_are_refused(self):
        self.engine.execute("set_objects_frozen", {"object_ids": [self.object.id], "frozen": True})
        with self.assertRaises(OperationError):
            self.engine.execute("repair_meshes", {"object_ids": [self.object.id]})


class HoleTests(unittest.TestCase):
    def setUp(self):
        self.scene = Scene()
        self.engine = OperationEngine(self.scene)
        self.ball = self.scene.add_sphere("Ball", 1.0)
        self.box = self.scene.add_box("Box", (2, 2, 2))

    def test_a_flat_hole_gets_one_polygon(self):
        mesh = _copy(self.box.mesh, {3})
        mesh.face_material_ids, mesh.face_smoothing = ["wood"] * 5, [1] * 5
        made = mesh_check.close_hole(mesh, mesh_check.check(mesh).places["holes"][0])
        self.assertEqual([5], made)
        self.assertEqual(("wood", 0), (mesh.face_material_ids[5], mesh.face_smoothing[5]))  # a lid keeps a sharp edge
        self.assertTrue(mesh_check.check(mesh).clean)

    def test_bent_holes_get_triangles_that_face_the_right_way(self):
        gone = {100, 101, 102, 130, 131, 132, 133, 300}
        mesh = _copy(self.ball.mesh, gone)
        mesh.face_smoothing = [1] * len(mesh.faces)
        holes = mesh_check.check(mesh).places["holes"]
        made, reasons = mesh_check.close_holes(mesh, holes)
        self.assertEqual([], reasons)
        self.assertGreater(len(made), len(holes))
        self.assertLessEqual(set(_counts(mesh)), {"loose"})  # points that were inside the holes
        self.assertEqual({1}, set(mesh.face_smoothing))
        for uvs in mesh.uv_maps.values():
            self.assertEqual(list(map(len, mesh.faces)), list(map(len, uvs)))

    def test_what_is_no_hole_any_more_is_refused(self):
        with self.assertRaises(OperationError):
            self.engine.execute("close_holes", {"object_ids": [self.box.id], "holes": [[[[0, 1], [1, 2], [0, 2]]]]})
        with self.assertRaises(OperationError):
            self.engine.execute("close_holes", {"object_ids": [self.box.id], "holes": []})


class WindowTests(test_everyday_tools.WindowTests):
    """The box in the Utilities tab. The shared start of the tests of the everyday tools is used again."""

    def setUp(self):
        super().setUp()
        self.tools, self.panel = self.window.check_tools, self.window.check_tools.panel

    def _break(self):
        mesh = _split(self.box.mesh)
        mesh.vertices.append((3.0, 0.0, 0.0))
        self.box.mesh = _copy(mesh, {4})
        self.window.refresh_scene()

    def _texts(self):
        return [self.panel.list.item(index).text() for index in range(self.panel.list.count())]

    def _choose(self, start):
        self.panel.list.setCurrentRow(next(index for index, text in enumerate(self._texts()) if start in text))

    def test_a_sound_model(self):
        self.panel.start.click()
        self.assertEqual("No problems found.", self.panel.said.text())
        self.assertTrue(self.panel.list.isHidden())
        self.assertTrue(self.panel.mend.isHidden())

    def test_the_list_shows_problems_on_the_model(self):
        self._break()
        self.panel.start.click()
        self.assertEqual(["5 loose points", "8 split points", "1 hole or open edge"], self._texts())
        self._choose("hole")
        self.assertEqual("edge", self.scene.selection_mode)
        self.assertEqual(4, len(self.scene.selected_edges))
        self.assertTrue(self.tools.marked)
        self._choose("loose")
        self.assertEqual("vertex", self.scene.selection_mode)
        count = len(self.scene.selected_vertex_indices)
        view = self.window._canvases[self.window.layout.active_viewport_id].state
        before = tuple(view.target)
        self.panel.after.click()
        self.assertEqual(1, len(self.scene.selected_vertex_indices))
        self.assertEqual(f"1 of {count}", self.panel.where.text())
        self.assertNotEqual(before, tuple(view.target))
        self.panel.before.click()
        self.assertEqual(f"{count} of {count}", self.panel.where.text())
        self.window.select_tools.select_none()
        self.assertFalse(self.tools.marked)

    def test_repair_and_undo(self):
        self._break()
        before = list(self.box.mesh.vertices)
        self.panel.start.click()
        self.panel.mend.click()
        self.assertTrue(self.panel.said.text().startswith("Repaired: "), self.panel.said.text())
        self.assertEqual("object", self.scene.selection_mode)
        self.assertEqual(["1 hole or open edge"], self._texts())
        self.assertFalse(self.panel.mend.isEnabled())
        self.window.undo()
        self.assertEqual(before, self.window.scene.objects[self.box.id].mesh.vertices)
        self.assertEqual([], self._texts())
        self.assertIn("changed", self.panel.said.text())

    def test_close_holes(self):
        self.box.mesh = _copy(self.box.mesh, {0, 1})
        self.window.refresh_scene()
        self.panel.start.click()
        count = len(self.tools.found[self.box.id].report.places["holes"])
        self._choose("hole")
        self.panel.after.click()
        self.assertEqual("Close This Hole", self.panel.close_holes.text())
        self.panel.close_holes.click()
        self.assertTrue(self.panel.said.text().startswith("Closed 1 hole."), self.panel.said.text())
        self.assertEqual(count - 1, len(self.tools.rows) and self.tools.found[self.box.id].report.count("holes"))

    def test_everything_is_checked_when_nothing_is_selected(self):
        ball = self.scene.add_sphere("Ball", 1.0)
        ball.mesh = _copy(ball.mesh, {50})
        self._break()
        self.window.select_tools.select_none()
        self.tools.open()
        self.assertEqual("Utilities", self.window.command_tabs.tabText(self.window.command_tabs.currentIndex()))
        self.assertIn("Ball: 1 hole or open edge", self._texts())
        self.assertTrue(any(text.startswith("Box: ") for text in self._texts()))

    def test_large_models_are_checked_in_the_background(self):
        vertices, faces = _sheet(145)
        faces[500] = faces[500][::-1]
        self.box.mesh = MeshData(vertices, faces)
        self.window.refresh_scene()
        self.panel.start.click()
        self.assertTrue(self.window.uv_tools.busy)
        until = time.monotonic() + 60
        while self.window.uv_tools.busy and time.monotonic() < until:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertEqual(["1 polygon facing the wrong way", "1 hole or open edge"], self._texts())

    def test_frozen_models_say_why(self):
        self._break()
        self.panel.start.click()
        self.window._run("set_objects_frozen", {"object_ids": [self.box.id], "frozen": True})
        self.panel.mend.click()
        self.assertEqual(["Box is frozen."], self.errors)
        self.errors.clear()

    def test_the_marks_are_drawn(self):
        from PySide6.QtGui import QImage, QPainter
        self._break()
        self.panel.start.click()
        canvas = self.window._canvases[self.window.layout.active_viewport_id]
        canvas.resize(500, 400)
        for row in range(len(self.tools.rows)):
            self.panel.list.setCurrentRow(row)
            self.window.frame_selected()
            image = QImage(500, 400, QImage.Format.Format_RGB32)
            image.fill(0)
            painter = QPainter(image)
            self.tools.draw(painter, canvas)
            painter.end()
            blank = QImage(image.size(), image.format())
            blank.fill(0)
            self.assertNotEqual(blank, image, self._texts()[row])

    def test_the_menu_and_the_modify_tab_lead_there(self):
        labels = [action.text() for action in self.window.object_context_menu(self.box.id).actions()]
        self.assertIn("Check Model", labels)


# Only the start is shared: the tests of the other file run there.
for _name in [name for name in dir(test_everyday_tools.WindowTests) if name.startswith("test_")]:
    if _name not in WindowTests.__dict__:
        setattr(WindowTests, _name, None)
del _name


if __name__ == "__main__":
    unittest.main()
