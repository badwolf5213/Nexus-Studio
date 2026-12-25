# SPDX-License-Identifier: GPL-2.0-or-later
"""Preserve UVs, Loop and Ring for polygons, and Target Weld for edges."""

import unittest

import numpy as np

from nexus_studio.operations import OperationEngine
from nexus_studio.poly_tools import connect_edges, edge_loop, edge_ring, face_rows, target_weld_edges
from nexus_studio.preserve_uvs import KeptUvs
from nexus_studio.scene import MeshData, Scene, SceneError
from tests.standalone.test_modeling_results import closed
from tests.standalone.test_poly_tools import HAS_QT, block, grid, test_part_editing


def after(mesh, indices, places):
    return KeptUvs(mesh.vertices, mesh.faces, mesh.uv_maps, indices).after(places)


class PreserveTests(unittest.TestCase):
    def assert_picture_in_place(self, mesh, maps, places):
        """The grid's UVs are its x and y, so they have to stay that way."""
        spots = dict(places)
        for face, uvs in zip(mesh.faces, maps["Map"]):
            for vertex, uv in zip(face, uvs):
                np.testing.assert_allclose(uv, spots.get(vertex, mesh.vertices[vertex])[:2], atol=1e-6)

    def test_a_flat_picture_stays_wherever_points_go(self):
        mesh, rng = grid(), np.random.default_rng(4)
        before = mesh.to_dict()
        for reach in (0.3, 0.9, 6.0):  # also past the polygons around the point
            for _round in range(20):
                chosen = sorted(rng.choice(36, rng.integers(1, 9), replace=False).tolist())
                places = np.array(mesh.vertices)[chosen] + rng.uniform(-reach, reach, (len(chosen), 3)) * (1, 1, 0)
                self.assert_picture_in_place(mesh, after(mesh, chosen, places), zip(chosen, places))
        self.assertEqual(before, mesh.to_dict())  # nothing was changed in place

    def test_pulling_straight_out_leaves_a_flat_picture_alone(self):
        mesh = grid()
        made = after(mesh, [14], [(2.0, 2.0, 3.0)])["Map"]
        np.testing.assert_allclose(np.concatenate(made), np.concatenate(mesh.uv_maps["Map"]), atol=1e-9)

    def test_pieces_stay_apart_and_joined_corners_stay_joined(self):
        mesh = grid(2)  # the right half is another piece of the map, turned and moved
        for index in (1, 3):
            mesh.uv_maps["Map"][index] = [(5.0 - y, x) for x, y in mesh.uv_maps["Map"][index]]
        made = after(mesh, [4], [(1.2, 1.3, 0.0)])["Map"]
        for index, face in enumerate(mesh.faces):
            wanted = (5.0 - 1.3, 1.2) if index in (1, 3) else (1.2, 1.3)
            np.testing.assert_allclose(made[index][face.index(4)], wanted, atol=1e-6)
        self.assertEqual(made[1][mesh.faces[1].index(4)], made[3][mesh.faces[3].index(4)])

    def test_sliding_a_row_on_a_box(self):
        scene = Scene()
        obj = scene.add_box("Box", (2, 2, 2))
        obj.scale = (1.0, 3.0, 0.5)
        obj.rotation_degrees = (20.0, 30.0, 40.0)
        mesh = obj.mesh
        # Every side shows the whole picture, so corners of different sides share the same UV.
        mesh.uv_maps, mesh.active_uv_map = {"Map": [[(0, 0), (1, 0), (1, 1), (0, 1)] for _face in mesh.faces]}, "Map"
        upright = next(edge for edge in sorted(mesh.edges) if mesh.vertices[edge[0]][2] != mesh.vertices[edge[1]][2])
        row = edge_loop(mesh, connect_edges(mesh, edge_ring(mesh, [upright]))[:1])
        picked = sorted({item for edge in row for item in edge})
        engine = OperationEngine(scene)
        start = scene.to_dict()

        def slopes():
            """How the picture lies on each side: its middle and the way it runs have to stay the same."""
            found = []
            for face, uvs in zip(mesh_now().faces, mesh_now().uv_maps["Map"]):
                points = np.array([mesh_now().vertices[item] for item in face])
                table, *_rest = np.linalg.lstsq(np.c_[points, np.ones(len(points))], np.array(uvs, dtype=float), rcond=None)
                found.append(table)
            return found

        mesh_now = lambda: scene.objects[obj.id].mesh
        before = slopes()
        places = [(x, y, z + 0.4) for x, y, z in (mesh_now().vertices[index] for index in picked)]
        values = {"object_id": obj.id, "vertex_indices": picked, "positions": places}
        engine.execute("set_component_positions", {**values, "preserve_uvs": True})
        for old, new in zip(before, slopes()):
            np.testing.assert_allclose(old, new, atol=1e-6)
        self.assertTrue(engine.undo())
        self.assertEqual(start, scene.to_dict())
        engine.execute("set_component_positions", values)  # off: the picture stretches along
        self.assertGreater(max(np.abs(old - new).max() for old, new in zip(before, slopes())), 0.01)

    def test_every_change_that_moves_points_can_do_it(self):
        for operation, values in (
                ("move_vertices", {"vertex_indices": [14], "delta": (0.3, 0.2, 0.0)}),
                ("move_edges", {"edges": [(14, 15)], "delta": (0.3, 0.2, 0.0)}),
                ("transform_vertices", {"vertex_indices": [14, 15, 21], "scale_factors": (0.5, 0.5, 1.0)}),
                ("transform_edges", {"edges": [(14, 15)], "rotation_degrees": (0.0, 0.0, 30.0)}),
                ("relax_mesh", {"vertex_indices": [0, 1, 14], "hold_boundary": False}),
                ("make_planar", {"mode": "vertex", "indices": [14, 15, 21, 22]})):
            with self.subTest(operation=operation):
                scene = Scene()
                obj = scene.add_box("Grid", (1, 1, 1))
                obj.mesh = grid()
                obj.mesh.face_material_ids, obj.mesh.vertices[14] = [], (2.0, 2.0, 0.0)
                OperationEngine(scene).execute(operation, {"object_id": obj.id, "preserve_uvs": True, **values})
                mesh = scene.objects[obj.id].mesh
                self.assert_picture_in_place(mesh, mesh.uv_maps, ())

    def test_turning_selected_points(self):
        """The Modify tab's typed turn stopped with an error until 0.1.98."""
        scene = Scene()
        obj = scene.add_box("Grid", (1, 1, 1))
        obj.mesh = grid(2)
        obj.mesh.face_material_ids = []
        scene.transform_vertices(obj.id, [3, 5], (2.0, 1.0, 1.0), (0.0, 0.0, 90.0))
        np.testing.assert_allclose([obj.mesh.vertices[3], obj.mesh.vertices[5]], [(1, -1, 0), (1, 3, 0)], atol=1e-9)

    def test_an_ao_map_stays_only_when_the_picture_does(self):
        for keep in (True, False):
            scene = Scene()
            obj = scene.add_box("Grid", (1, 1, 1))
            obj.mesh, obj.ao_map = grid(), "picture"
            obj.mesh.face_material_ids = []
            engine = OperationEngine(scene)
            engine.execute("move_vertices", {"object_id": obj.id, "vertex_indices": [14], "delta": (0.3, 0.0, 0.0),
                                             "preserve_uvs": keep})
            self.assertEqual("picture", scene.objects[obj.id].ao_map)

    def test_flat_polygons_and_loose_points(self):
        mesh = grid()
        mesh.vertices.append((9.0, 9.0, 9.0))
        mesh.vertices[15] = mesh.vertices[14]
        mesh.vertices[8] = mesh.vertices[14]
        made = after(mesh, [14, 15, 36], [(2.1, 2.4, 1.0), (2.2, 2.0, 0.0), (0.0, 0.0, 0.0)])["Map"]
        self.assertTrue(np.isfinite(np.concatenate(made)).all())


class RowTests(unittest.TestCase):
    def test_rows_of_a_grid(self):
        mesh = grid()
        across, along = list(range(10, 15)), [2, 7, 12, 17, 22]
        self.assertEqual(across, face_rows(mesh, [12], "loop"))
        self.assertEqual(along, face_rows(mesh, [12], "ring"))
        self.assertEqual(across, face_rows(mesh, [11, 12], "loop"))
        self.assertEqual(along, face_rows(mesh, [7, 12], "loop"))  # the pair says which way
        self.assertEqual(sorted({*range(5, 15)}), face_rows(mesh, [7, 12], "ring"))
        self.assertEqual(across, face_rows(mesh, across, "loop"))  # again changes nothing
        self.assertEqual(list(range(25)), face_rows(mesh, across, "ring"))
        turned = np.array([[0, -1, 0], [1, 0, 0], [0, 0, 1]])
        self.assertEqual(along, face_rows(mesh, [12], "loop", turned))

    def test_level_around_and_up_over_a_box(self):
        mesh = block(3)
        side = next(index for index, face in enumerate(mesh.faces)
                    if all(abs(mesh.vertices[item][0] - 1.0) < 1e-9 for item in face))
        level = face_rows(mesh, [side], "loop")
        heights = {round(float(np.mean([mesh.vertices[item][2] for item in mesh.faces[index]])), 6) for index in level}
        self.assertEqual((12, 1), (len(level), len(heights)))
        self.assertEqual(12, len(face_rows(mesh, [side], "ring")))

    def test_rows_stop_at_other_polygons(self):
        mesh = grid()
        mesh.faces[13:14] = [(15, 16, 22), (15, 22, 21)]
        mesh.uv_maps, mesh.active_uv_map, mesh.face_material_ids, mesh.face_smoothing = {}, None, [], []
        self.assertEqual([10, 11, 12], face_rows(mesh, [11], "loop"))
        with self.assertRaisesRegex(SceneError, "four corners"):
            face_rows(mesh, [13], "loop")
        for wrong in ([], [99]):
            with self.assertRaises(SceneError):
                face_rows(mesh, wrong, "loop")


def two_squares(gap=0.1):
    mesh = MeshData([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (1 + gap, 0, 0), (2, 0, 0), (2, 1, 0), (1 + gap, 1, 0)],
                    [(0, 1, 2, 3), (4, 5, 6, 7)])
    mesh.uv_maps, mesh.active_uv_map = {"Map": [[(0, 0), (1, 0), (1, 1), (0, 1)]] * 2}, "Map"
    return mesh


class EdgeWeldTests(unittest.TestCase):
    def test_open_borders_are_joined_at_the_target(self):
        mesh = two_squares()
        left = target_weld_edges(mesh, (4, 7), (2, 1))
        self.assertEqual((6, 7), (len(mesh.vertices), len(mesh.edges)))
        self.assertEqual({(1, 0, 0), (1, 1, 0)}, {mesh.vertices[index] for index in left})

    def test_edges_that_share_a_point(self):
        mesh = grid(2)
        del mesh.faces[3]
        mesh.uv_maps, mesh.active_uv_map, mesh.face_material_ids, mesh.face_smoothing = {}, None, [], []
        left = target_weld_edges(mesh, (4, 7), (4, 5))  # closes the notch
        self.assertEqual({(1.0, 1.0, 0.0), (2.0, 1.0, 0.0)}, {mesh.vertices[index] for index in left})
        self.assertEqual(8, len({index for face in mesh.faces for index in face}) + 1)

    def test_a_gap_in_a_box_is_closed(self):
        mesh = block(1)
        del mesh.faces[0]
        mesh.uv_maps, mesh.active_uv_map, mesh.face_material_ids, mesh.face_smoothing = {}, None, [], []
        rim = [edge for edge in sorted(mesh.edges) if sum(set(edge) <= set(face) for face in mesh.faces) == 1]
        source = rim[0]
        target = next(edge for edge in rim if not set(edge) & set(source))
        target_weld_edges(mesh, source, target)
        self.assertTrue(closed(mesh))

    def test_refusals_change_nothing(self):
        mesh = two_squares()
        flipped = two_squares()
        flipped.faces[1] = flipped.faces[1][::-1]
        plain = grid()
        for item, source, target, words in (
                (mesh, (1, 2), (1, 2), "another edge"), (mesh, (0, 3), (4, 7), "twist"), (mesh, (0, 2), (4, 7), "not in"),
                (flipped, (4, 7), (1, 2), "twist"), (plain, (14, 15), (0, 1), "open border")):
            before = item.to_dict()
            with self.subTest(words=words, source=source), self.assertRaisesRegex(SceneError, words):
                target_weld_edges(item, source, target)
            self.assertEqual(before, item.to_dict())


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class WindowTests(unittest.TestCase):
    _tests = test_part_editing.PartEditingWindowTests
    setUpClass = classmethod(_tests.setUpClass.__func__)
    setUp, tearDown, _drag, _select_top = _tests.setUp, _tests.tearDown, _tests._drag, _tests._select_top

    def _mesh(self):
        return self.window.scene.objects[self.box.id].mesh

    def _fits(self):
        row = self.window.tool_row
        self.assertLessEqual(row.minimumSizeHint().width(), row.fontMetrics().horizontalAdvance("n" * 130))

    def test_dragging_with_preserve_uvs(self):
        from PySide6.QtCore import QPointF
        window, row = self.window, self.window.tool_row
        mesh = self._mesh()
        mesh.uv_maps = {"Map": [[(mesh.vertices[item][0], mesh.vertices[item][1]) for item in face] for face in mesh.faces]}
        mesh.active_uv_map = "Map"
        window.set_edit_level("vertex")
        top = [index for index, point in enumerate(mesh.vertices) if point[2] == self.top]
        window.scene.set_component_selection(self.box.id, "vertex", top[:1])
        window.transform_tool.setCurrentIndex(window.transform_tool.findData("move"))
        window.refresh_scene()
        before = self._mesh().to_dict()
        item = row.constraints.menu().actions()[-1]
        self.assertEqual("Preserve UVs", item.text())
        item.trigger()
        self.assertTrue(window.poly_tools.preserve_uvs and window.poly_panel.preserve.isChecked() and item.isChecked())
        center = window._transform_gizmo(self.canvas)[0]
        start = QPointF(center[0], center[1])
        self.assertTrue(window._begin_transform_drag(self.canvas, start))
        for step in (10, 20, 30):
            window._preview_transform_drag(self.canvas, start + QPointF(-step, step))
        shown = self._mesh().uv_maps
        self.assertNotEqual(before["uv_maps"], self._mesh().to_dict()["uv_maps"])  # seen while dragging
        shown = [list(map(tuple, face)) for face in shown["Map"]]
        window._cancel_transform_drag()
        self.assertEqual(before, self._mesh().to_dict())
        self._drag((center[0], center[1]), (-30, 30))
        np.testing.assert_allclose(np.concatenate(shown), np.concatenate(self._mesh().uv_maps["Map"]), atol=1e-9)
        window.undo()
        self.assertEqual(before, self._mesh().to_dict())
        window.poly_panel.preserve.click()
        self.assertFalse(window.poly_tools.preserve_uvs)
        self._drag((center[0], center[1]), (-30, 30))
        self.assertEqual(before["uv_maps"], self._mesh().to_dict()["uv_maps"])
        self.assertEqual([], self.errors)

    def test_loop_and_ring_buttons_for_polygons(self):
        window, buttons = self.window, self.window.poly_panel.select.buttons
        window.set_edit_level("face")
        window.scene.set_component_selection(self.box.id, "face", [0])
        window.refresh_scene()
        for how in ("loop", "ring"):
            self.assertTrue(buttons[how].isEnabled())
            window.scene.set_component_selection(self.box.id, "face", [0])
            buttons[how].click()
            self.assertGreater(len(window.scene.selected_face_indices), 1)
        self.assertEqual([], self.errors)
        window.set_edit_level("vertex")
        self.assertFalse(buttons["loop"].isEnabled())

    def test_welding_edges_in_the_view(self):
        from nexus_studio.viewport_render import object_world_matrix, project_world_point
        window, row, tools = self.window, self.window.tool_row, self.window.drag_tools
        window.set_view_type(self.canvas.state.viewport_id, "top")
        self.canvas.resize(500, 400)
        self.box.mesh = two_squares(0.5)
        window.set_edit_level("edge")
        window.scene.set_component_selection(self.box.id, "edge", [])
        window.refresh_scene()
        self._fits()

        def spot(edge):
            matrix = np.array(object_world_matrix(window.scene, self.box.id))
            middle = np.mean([self._mesh().vertices[index] for index in edge], axis=0)
            return project_world_point(self.canvas.state, 500, 400, tuple((matrix @ (*middle, 1.0))[:3]))[0]

        for clicks in (False, True):
            window.poly_panel.actions["weld"][0].click()
            self.assertEqual("target", tools.tool)
            self.assertFalse(row.pulls["target"].isHidden())  # shown while it is on; before that there is no room
            self._fits()
            start, end = spot((4, 7)), spot((1, 2))
            if clicks:
                self._drag(start, (0, 0))
                self.assertEqual((4, 7), tools.weld.first)
                from PySide6.QtGui import QImage, QPainter
                picture, said = QImage(500, 400, QImage.Format.Format_RGB32), []
                picture.fill(0)
                tools.weld.over = (1, 2)
                painter = QPainter(picture)
                tools.weld.draw(painter, self.canvas, lambda _painter, _place, text: said.append(text))
                painter.end()
                self.assertEqual(["Weld"], said)
                for x, y in (start, end):  # both edges are marked
                    self.assertGreater(picture.pixelColor(int(x), int(y)).lightness(), 60)
                self._drag(end, (0, 0))
            else:
                self._drag(start, (end[0] - start[0], end[1] - start[1]))
            self.assertEqual([], self.errors)
            self.assertEqual((6, 1), (len(self._mesh().vertices), len(window.scene.selected_edges)))
            seam = window.scene.selected_edges[0]
            self._drag(spot(seam), (0, 0))  # polygons on both sides now
            self.assertIsNone(tools.weld.first)
            self.assertIn("both sides", window.statusBar().currentMessage())
            tools.set_tool(None)
            window.undo()
            self.assertEqual(8, len(self._mesh().vertices))
        from PySide6.QtWidgets import QMenu
        menu = QMenu()
        window.part_tools.fill_menu(menu)
        self.assertIn("Target Weld", [made.text() for made in menu.actions()])


if __name__ == "__main__":
    unittest.main()
