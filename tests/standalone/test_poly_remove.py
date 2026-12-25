# SPDX-License-Identifier: GPL-2.0-or-later
"""Remove: take points and edges away without leaving a hole."""

import random
import unittest

from nexus_studio.operations import OperationEngine
from nexus_studio.poly_remove import remove
from nexus_studio.poly_tools import connect_edges, edge_loop, edge_ring
from nexus_studio.scene import Scene, SceneError
from tests.standalone.test_modeling_results import closed
from tests.standalone.test_poly_tools import HAS_QT, area, block, grid, size, test_part_editing


class RemoveTests(unittest.TestCase):
    def test_edges_between_flat_polygons(self):
        mesh = grid()
        self.assertEqual(1, remove(mesh, "edge", [(13, 14)]))
        self.assertEqual((24, 36), (len(mesh.faces), len(mesh.vertices)))
        self.assertAlmostEqual(25.0, area(mesh))
        big = next(index for index, face in enumerate(mesh.faces) if len(face) == 6)
        self.assertEqual([mesh.vertices[item][:2] for item in mesh.faces[big]], mesh.uv_maps["Map"][big])
        self.assertIn(mesh.face_material_ids[big], ("m6", "m11"))

    def test_a_whole_row_goes_with_its_points(self):
        for keep, points in ((False, 30), (True, 36)):
            mesh = grid()
            remove(mesh, "edge", edge_loop(mesh, [(13, 14)]), keep)
            self.assertEqual((20, points), (len(mesh.faces), len(mesh.vertices)))
            self.assertAlmostEqual(25.0, area(mesh))
            self.assertEqual({4} if not keep else {4, 6}, set(map(len, mesh.faces)))

    def test_undoes_connect(self):
        mesh = block(1)
        made = connect_edges(mesh, edge_ring(mesh, [sorted(mesh.edges)[0]]))
        self.assertEqual(12, len(mesh.vertices))
        remove(mesh, "edge", made)
        self.assertEqual((8, 6), (len(mesh.vertices), len(mesh.faces)))
        self.assertAlmostEqual(8.0, size(mesh))

    def test_a_round_row_goes_too(self):
        scene = Scene()
        ball = scene.add_sphere("Ball", 1.0, segments=12, rings=8).mesh
        edge = next(edge for edge in ball.edges if all(abs(ball.vertices[item][2]) < 1e-9 for item in edge))
        faces, points = len(ball.faces), len(ball.vertices)
        remove(ball, "edge", edge_loop(ball, [edge]))
        self.assertEqual((faces - 12, points - 12), (len(ball.faces), len(ball.vertices)))
        self.assertTrue(closed(ball))

    def test_the_corner_of_a_box_keeps_its_form_for_an_edge(self):
        mesh = block(1)
        remove(mesh, "edge", [sorted(mesh.edges)[0]])
        self.assertEqual((8, 5), (len(mesh.vertices), len(mesh.faces)))
        self.assertTrue(closed(mesh))

    def test_points(self):
        mesh = grid()
        remove(mesh, "vertex", [14])
        self.assertEqual((22, 35), (len(mesh.faces), len(mesh.vertices)))
        self.assertAlmostEqual(25.0, area(mesh))
        mesh = grid(2)
        remove(mesh, "vertex", [1])  # in the middle of a border
        self.assertEqual((3, 8), (len(mesh.faces), len(mesh.vertices)))
        self.assertAlmostEqual(4.0, area(mesh))
        box = block(1)
        remove(box, "vertex", [0])
        self.assertEqual((4, 7), (len(box.faces), len(box.vertices)))
        self.assertTrue(closed(box))

    def test_refusals_change_nothing(self):
        scene = Scene()
        tube = scene.add_cylinder("Tube", 1.0, 2.0).mesh
        sides = [edge for edge in tube.edges if abs(tube.vertices[edge[0]][2] - tube.vertices[edge[1]][2]) > 1.0]
        for mesh, mode, parts in ((tube, "edge", sides), (grid(), "edge", [(0, 1)]), (grid(), "face", [1]),
                                  (grid(), "vertex", []), (grid(1), "vertex", [0, 1])):
            before = list(mesh.vertices), list(mesh.faces)
            with self.assertRaises(SceneError):
                remove(mesh, mode, parts)
            self.assertEqual(before, (mesh.vertices, mesh.faces))

    def test_random_parts_never_break_a_model(self):
        rng, done = random.Random(4), 0
        for number in range(400):
            mesh = block(3) if number % 2 else grid(4)
            whole = number % 2
            for _again in range(3):
                mode = rng.choice(("vertex", "edge"))
                parts = (rng.sample(range(len(mesh.vertices)), min(len(mesh.vertices), rng.randint(1, 3)))
                         if mode == "vertex" else rng.sample(sorted(mesh.edges), rng.randint(1, 6)))
                try:
                    remove(mesh, mode, parts, rng.random() < 0.3)
                except SceneError:
                    continue
                done += 1
                mesh.validate()
                self.assertEqual({item for face in mesh.faces for item in face}, set(range(len(mesh.vertices))))
                for maps in mesh.uv_maps.values():
                    self.assertEqual(list(map(len, mesh.faces)), list(map(len, maps)))
                if whole:
                    self.assertTrue(closed(mesh))
        self.assertGreater(done, 700)

    def test_undo_and_seams(self):
        engine = OperationEngine(Scene())
        item = engine.execute("create_box", {"name": "Box", "dimensions": (1, 1, 1)}).created_object_ids[0]
        mesh = lambda: engine.scene.objects[item].mesh
        edges = sorted(mesh().edges)
        engine.execute("set_uv_seams", {"object_id": item, "how": "add", "edges": [list(edges[-1])]})
        spot = sorted(mesh().vertices[index] for index in edges[-1])
        engine.execute("remove_selection", {"object_id": item, "mode": "vertex", "indices": [0]})
        self.assertEqual([spot], [sorted(mesh().vertices[index] for index in edge) for edge in mesh().seams])
        engine.undo()
        self.assertEqual(6, len(mesh().faces))


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class RemoveWindowTests(unittest.TestCase):
    _tests = test_part_editing.PartEditingWindowTests
    setUpClass = classmethod(_tests.setUpClass.__func__)
    setUp, tearDown = _tests.setUp, _tests.tearDown

    def test_button_key_and_menu(self):
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtGui import QKeyEvent
        from PySide6.QtWidgets import QMenu
        window, scene = self.window, self.scene
        window.set_edit_level("edge")
        scene.set_component_selection(self.box.id, "edge", [sorted(self.box.mesh.edges)[0]])
        window.refresh_scene()
        panel = window.tool_row.tidy.menu().actions()[0].defaultWidget()
        self.assertTrue(panel.remove.isEnabled())
        panel.remove.click()
        self.assertEqual(([], 5), (self.errors, len(self.box.mesh.faces)))
        window.undo()
        box = window.scene.objects[self.box.id]
        window.set_edit_level("vertex")
        window.scene.set_component_selection(box.id, "vertex", [0])
        window.refresh_scene()
        menu = QMenu()
        names = [action.text() for action in window.part_tools.fill_menu(menu).actions()]
        self.assertIn("Remove", names)
        self.canvas.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Backspace, Qt.KeyboardModifier.NoModifier))
        self.assertEqual(([], 4), (self.errors, len(window.scene.objects[box.id].mesh.faces)))
        window.set_edit_level("face")
        self.assertFalse(panel.remove.isEnabled())


if __name__ == "__main__":
    unittest.main()
