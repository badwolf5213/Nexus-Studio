# SPDX-License-Identifier: GPL-2.0-or-later
"""Swift Loop, Loop Tools, Turn, Split and Create."""

import importlib.util
import math
import random
import unittest

import numpy as np

from nexus_studio.loops import adjusted, create_polygon, open_points, split_edges, swift_loop, swift_row, turn_edges
from nexus_studio.mesh_ops import _area_normal, _edge_uses
from nexus_studio.operations import OperationEngine, OperationError
from nexus_studio.poly_tools import edge_loop
from nexus_studio.scene import MeshData, Scene, SceneError
from nexus_studio.viewport_render import object_world_matrix
from tests.standalone import test_cuts
from tests.standalone.test_modeling_results import closed
from tests.standalone.test_poly_tools import area, block, grid, size

HAS_QT = importlib.util.find_spec("PySide6") is not None
if HAS_QT:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QMenu


def same_picture(test, mesh):
    """On the grid the UV of every corner is its own place."""
    for face, corners in zip(mesh.faces, mesh.uv_maps["Map"]):
        for index, uv in zip(face, corners):
            np.testing.assert_allclose(mesh.vertices[index][:2], uv, atol=1e-9)


class SwiftLoopTests(unittest.TestCase):
    def test_a_loop_goes_through_the_whole_row_where_it_was_pointed_at(self):
        mesh = grid(4)
        made = swift_loop(mesh, (1, 0), 0.25)  # the bottom edge of the first column
        self.assertEqual((4, 20, 30), (len(made), len(mesh.faces), len(mesh.vertices)))
        for edge in made:
            for index in edge:
                self.assertAlmostEqual(0.25, mesh.vertices[index][0])
        same_picture(self, mesh)
        self.assertEqual(20, len(mesh.face_smoothing))
        self.assertAlmostEqual(16.0, area(mesh))

    def test_every_edge_of_a_block_and_every_place(self):
        numbers = random.Random(4)
        for edge in sorted(block(2).edges):
            mesh, part = block(2), numbers.random()
            start, end = np.array(mesh.vertices[edge[0]]), np.array(mesh.vertices[edge[1]])
            axis = int(np.argmax(np.abs(end - start)))
            made = swift_loop(mesh, edge, part)
            self.assertEqual(8, len(made))
            self.assertTrue(closed(mesh))
            self.assertAlmostEqual(8.0, size(mesh))
            wanted = (start + (end - start) * min(0.99, max(0.01, part)))[axis]
            self.assertTrue(all(abs(mesh.vertices[index][axis] - wanted) < 1e-9 for item in made for index in item))

    def test_it_stops_at_other_polygons_and_refuses_without_changes(self):
        mesh = MeshData([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (2, .5, 0), (3, .5, 0)], [(0, 1, 2, 3), (1, 4, 2)])
        self.assertEqual(1, len(swift_loop(mesh, (1, 2))))
        self.assertEqual([4, 4, 4], sorted(map(len, mesh.faces)))  # the triangle got a point on its side
        for bad in (((1, 4), .5), ((0, 4), .5), ((0, 1), 2.0), ((0, 1), math.nan)):
            mesh = MeshData([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (2, .5, 0)], [(0, 1, 2, 3), (1, 4, 2)])
            before = mesh.to_dict()
            with self.assertRaises(SceneError):
                swift_loop(mesh, *bad)
            self.assertEqual(before, mesh.to_dict())

    def test_a_row_that_crosses_itself_is_refused(self):
        # v a p b c r: three polygons around v, and one that leads the row back into the first
        mesh = MeshData([(0., 0., 0.), (1., 0., 0.), (1., 1., 0.), (0., 1., 0.), (0., 0., 1.), (1., 0., 1.)],
                        [(0, 1, 2, 3), (0, 4, 5, 1), (1, 5, 4, 2)])
        with self.assertRaisesRegex(SceneError, "crosses itself"):
            swift_row(mesh, (0, 1))


class LoopToolTests(unittest.TestCase):
    def test_straight_keeps_the_ends_and_the_order(self):
        mesh = grid(4)
        row = edge_loop(mesh, [(11, 12)])
        for index in (11, 12, 13):
            x, y, _z = mesh.vertices[index]
            mesh.vertices[index] = (x + 0.1, y + 0.3 * (index - 12), 0.4)
        indices, places = adjusted(mesh, "edge", row, "straight")
        found = dict(zip(indices, places))
        self.assertEqual({10, 11, 12, 13, 14}, set(found))
        np.testing.assert_allclose((found[10], found[14]), ((0, 2, 0), (4, 2, 0)), atol=1e-12)
        self.assertTrue(all(abs(place[1] - 2) < 1e-12 and abs(place[2]) < 1e-12 for place in places))
        self.assertEqual([10, 11, 12, 13, 14], sorted(found, key=lambda index: found[index][0]))

    def test_a_circle_is_round_in_the_world_for_edges_and_polygons(self):
        scene = Scene()
        item = scene.add_box("b", (2, 2, 2), segments=(4, 4, 4))
        item.scale, item.rotation_degrees = (1.0, 3.0, 0.5), (20.0, 30.0, 40.0)
        top = [index for index, face in enumerate(item.mesh.faces) if all(item.mesh.vertices[c][2] > .99 for c in face)
               and all(abs(item.mesh.vertices[c][axis]) < .51 for c in face for axis in (0, 1))]
        self.assertEqual(4, len(top))
        matrix = np.array(object_world_matrix(scene, item.id))
        rim = {edge for index in top for edge in zip(item.mesh.faces[index], item.mesh.faces[index][1:] + item.mesh.faces[index][:1])}
        rim = [tuple(sorted(edge)) for edge in rim if edge[::-1] not in rim]
        for mode, chosen in (("face", top), ("edge", rim)):
            indices, places = adjusted(item.mesh, mode, chosen, "circle", matrix)
            self.assertEqual(8, len(indices))
            world = np.array(places) @ matrix[:3, :3].T + matrix[:3, 3]
            away = np.linalg.norm(world - world.mean(axis=0), axis=1)
            np.testing.assert_allclose(away, away[0], rtol=1e-9)
            steps = np.linalg.norm(world - np.roll(world, 1, axis=0), axis=1)
            np.testing.assert_allclose(steps, steps[0], rtol=1e-9)
            old = np.array([item.mesh.vertices[index] for index in indices]) @ matrix[:3, :3].T + matrix[:3, 3]
            for spot, before in zip(world, old):  # nothing moved across to the other side
                self.assertGreater(float((spot - world.mean(axis=0)) @ (before - world.mean(axis=0))), 0)

    def test_space_evens_out_open_and_closed_rows(self):
        mesh = grid(4)
        mesh.vertices[11] = (0.1, 2.0, 0.0)
        mesh.vertices[13] = (3.7, 2.0, 0.0)
        indices, places = adjusted(mesh, "edge", edge_loop(mesh, [(11, 12)]), "space")
        self.assertEqual([0, 1, 2, 3, 4], [round(value, 9) for value in sorted(place[0] for place in places)])
        indices, places = adjusted(grid(2), "face", [0, 1, 2, 3], "space")
        self.assertEqual(8, len(indices))
        np.testing.assert_allclose(places, [grid(2).vertices[index] for index in indices], atol=1e-12)

    def test_what_does_not_fit_is_explained(self):
        mesh = grid(4)
        line, rim = edge_loop(mesh, [(11, 12)]), edge_loop(mesh, [(0, 1)])
        for mode, chosen, how, words in (
                ("edge", line, "circle", "all the way round"), ("edge", rim, "straight", "no ends"),
                ("edge", [(11, 12)], "straight", "at least two"), ("edge", [(11, 12)], "space", "at least two"),
                ("edge", [(11, 12), (12, 13), (12, 17)], "space", "branch"), ("vertex", [1, 2], "space", "edges and polygons"),
                ("edge", line, "bent", "straight, round"), ("edge", [], "space", "Select"), ("face", [99], "circle", "not in")):
            with self.subTest(how=how, chosen=chosen), self.assertRaisesRegex(SceneError, words):
                adjusted(mesh, mode, chosen, how)


class TurnTests(unittest.TestCase):
    def test_a_diagonal_flips_and_flips_back(self):
        mesh = MeshData([(0., 0., 0.), (1., 0., 0.), (1., 1., 0.), (0., 1., 0.)], [(0, 1, 2), (0, 2, 3)],
                        {"Map": [[(0., 0.), (1., 0.), (1., 1.)], [(0., 0.), (1., 1.), (0., 1.)]]}, "Map", ["a", "b"])
        self.assertEqual(([(1, 3)], 0), turn_edges(mesh, [(0, 2)]))
        same_picture(self, mesh)
        self.assertEqual({"a", "b"}, set(mesh.face_material_ids))
        self.assertEqual(([(0, 2)], 0), turn_edges(mesh, [(1, 3)]))
        self.assertAlmostEqual(1.0, area(mesh))

    def test_between_squares_it_goes_round_in_three_steps(self):
        mesh = grid(2)
        edge, seen = (1, 4), []
        for _step in range(3):
            edge = turn_edges(mesh, [edge])[0][0]
            seen.append(edge)
            same_picture(self, mesh)
            self.assertEqual([4, 4, 4, 4], list(map(len, mesh.faces)))
            self.assertAlmostEqual(4.0, area(mesh))
        self.assertEqual((1, 4), seen[-1])
        self.assertEqual(3, len(set(seen)))

    def test_no_room_and_open_edges(self):
        dart = MeshData([(0., 0., 0.), (2., 1., 0.), (0., 2., 0.), (.5, 1., 0.)], [(0, 1, 3), (1, 2, 3)])
        for mesh, edge, words in ((dart, (1, 3), "no room"), (grid(1), (0, 1), "both sides")):
            before = mesh.to_dict()
            with self.assertRaisesRegex(SceneError, words):
                turn_edges(mesh, [edge])
            self.assertEqual(before, mesh.to_dict())

    def test_a_cut_in_the_picture_keeps_both_sides(self):
        mesh = grid(2)
        maps = mesh.uv_maps["Map"]
        maps[1] = [(u + 10.0, v) for u, v in maps[1]]
        turn_edges(mesh, [(1, 4)])
        for index, shift in ((0, 0.0), (1, 10.0)):
            for corner, uv in zip(mesh.faces[index], mesh.uv_maps["Map"][index]):
                np.testing.assert_allclose((mesh.vertices[corner][0] + shift, mesh.vertices[corner][1]), uv, atol=1e-9)

    def test_random_solids_stay_closed(self):
        numbers = random.Random(9)
        for _round in range(60):
            mesh = block(3)
            for _step in range(6):
                chosen = numbers.sample(sorted(mesh.edges), numbers.choice((1, 3, 8)))
                before, count = mesh.to_dict(), len(mesh.edges)
                try:
                    made, _stuck = turn_edges(mesh, chosen)
                except SceneError:
                    self.assertEqual(before, mesh.to_dict())
                    continue
                self.assertTrue(closed(mesh))
                self.assertEqual(count, len(mesh.edges))
                self.assertLessEqual(set(made), mesh.edges)


class SplitTests(unittest.TestCase):
    def test_a_row_across_comes_apart_with_one_side_selected(self):
        mesh = grid(4)
        made = split_edges(mesh, edge_loop(mesh, [(11, 12)]))
        self.assertEqual((30, 16, 4), (len(mesh.vertices), len(mesh.faces), len(made)))
        same_picture(self, mesh)
        uses = _edge_uses(mesh)
        self.assertTrue(all(len(uses[edge]) == 1 for edge in made))
        moved = {index for edge in made for index in edge}
        self.assertEqual(5, len(moved))
        beside = [face for face in mesh.faces if moved.intersection(face)]
        self.assertEqual(4, len(beside))  # only the polygons on one side follow

    def test_a_slit_a_loop_and_a_single_edge(self):
        mesh = grid(4)
        self.assertEqual(2, len(split_edges(mesh, [(11, 12), (12, 13)])))
        self.assertEqual(26, len(mesh.vertices))
        solid = block(2)
        ring = [edge for edge in solid.edges if all(abs(solid.vertices[index][2]) < 1e-9 for index in edge)]
        self.assertEqual(8, len(ring))
        made = split_edges(solid, ring)
        self.assertEqual((8, 26 + 8), (len(made), len(solid.vertices)))
        moved = {index for edge in made for index in edge}
        self.assertEqual(8, sum(1 for face in solid.faces if moved.intersection(face)))
        mesh = grid(4)
        before = mesh.to_dict()
        for chosen, words in (([(11, 12)], "cannot open"), ([(0, 1)], "already open")):
            with self.assertRaisesRegex(SceneError, words):
                split_edges(mesh, chosen)
        self.assertEqual(before, mesh.to_dict())
        self.assertEqual(1, len(split_edges(mesh, [(10, 11)])))  # it ends at the open border

    def test_random_selections_only_add_points(self):
        numbers = random.Random(2)
        for _round in range(80):
            mesh = block(3)
            before, chosen = mesh.to_dict(), numbers.sample(sorted(mesh.edges), numbers.randint(1, 30))
            try:
                made = split_edges(mesh, chosen)
            except SceneError:
                self.assertEqual(before, mesh.to_dict())
                continue
            self.assertAlmostEqual(8.0, size(mesh))
            self.assertAlmostEqual(24.0, area(mesh))
            self.assertTrue(made and set(made) <= mesh.edges)


class CreateTests(unittest.TestCase):
    def test_a_missing_polygon_comes_back_facing_the_right_way(self):
        for order in ((0, 1, 2, 3), (3, 2, 1, 0), (2, 3, 0, 1)):
            mesh = block(2)
            face = mesh.faces.pop(5)
            mesh.face_smoothing.pop(5)
            mesh.uv_maps = {}
            self.assertEqual(sorted(face), open_points(mesh))
            number = create_polygon(mesh, [face[index] for index in order])
            self.assertEqual(23, number)
            self.assertTrue(closed(mesh))
            self.assertAlmostEqual(8.0, size(mesh))

    def test_it_takes_the_material_and_gets_a_picture_place(self):
        mesh = grid(3)
        for values in (mesh.faces, mesh.uv_maps["Map"], mesh.face_material_ids, mesh.face_smoothing):
            del values[4]
        number = create_polygon(mesh, [5, 6, 10])
        self.assertIn(mesh.face_material_ids[number], mesh.face_material_ids[:8])
        self.assertEqual((3, 0), (len(mesh.uv_maps["Map"][number]), mesh.face_smoothing[number]))
        self.assertGreater(_area_normal([mesh.vertices[index] for index in mesh.faces[number]])[2], 0)

    def test_refusals_change_nothing(self):
        mesh = grid(3)
        for values in (mesh.faces, mesh.uv_maps["Map"], mesh.face_material_ids, mesh.face_smoothing):
            del values[4]
        before = mesh.to_dict()
        for chosen, words in (([5, 6], "at least three"), ([5, 6, 5], "only once"), ([5, 10, 6, 9], "cross"),
                              ([0, 1, 2], "no room"), ([5, 6, 99], "not in"), ([0, 1, 5, 4], "already a polygon")):
            with self.subTest(chosen), self.assertRaisesRegex(SceneError, words):
                create_polygon(mesh, chosen)
        with self.assertRaisesRegex(SceneError, "open border"):
            create_polygon(block(2), [0, 1, 2])
        self.assertEqual(before, mesh.to_dict())


class OperationTests(unittest.TestCase):
    def test_every_change_is_one_undo_step(self):
        scene = Scene()
        item = scene.add_box("b", (2, 2, 2), segments=(3, 3, 3)).id
        engine = OperationEngine(scene)
        spots = scene.objects[item].mesh.vertices
        edge = next(edge for edge in sorted(scene.objects[item].mesh.edges)
                    if all(abs(spots[index][2] - 1 / 3) < 1e-9 for index in edge))  # around the middle
        row = edge_loop(scene.objects[item].mesh, [edge])
        for name, values in (("swift_loop", {"edge": list(edge), "part": .3}), ("split_edges", {"edges": row}),
                             ("adjust_loops", {"mode": "edge", "indices": row, "how": "circle", "preserve_uvs": True}),
                             ("turn_edges", {"edges": [edge]})):
            with self.subTest(name):
                before = engine.scene.to_dict()
                try:
                    engine.execute(name, {"object_id": item, **values})
                except OperationError as exc:
                    self.assertEqual("turn_edges", name, exc)
                    continue
                self.assertNotEqual(before["objects"], engine.scene.to_dict()["objects"])
                engine.undo()
                self.assertEqual(before["objects"], engine.scene.to_dict()["objects"])


@unittest.skipUnless(HAS_QT, "needs PySide6")
class LoopWindowTests(unittest.TestCase):
    _cuts, _tests = test_cuts.CutWindowTests, test_cuts.CutWindowTests._tests
    setUpClass = classmethod(_cuts.setUpClass.__func__)
    setUp, tearDown = _cuts.setUp, _cuts.tearDown
    _drag, _view, _hover, _paint, _right_click = (_cuts._drag, _cuts._view, _cuts._hover, _cuts._paint, _cuts._right_click)
    _mesh, _seen, _tap, _near, _key = _cuts._mesh, _cuts._seen, _cuts._tap, _cuts._near, _cuts._key

    def test_swift_loop_shows_and_adds_a_loop_at_every_level(self):
        x, y = self._near()
        for level in ("vertex", "edge", "face"):
            with self.subTest(level):
                self.window.set_edit_level(level)
                self.window.poly_panel.actions["swift"][0].click()
                self.assertEqual("swift", self.tools.tool)
                self._hover(self._seen(0.35 * x, 0.97 * y, 1.0))
                self._paint()
                self.assertEqual(8, len(self.tools.swift.over[3]))
                steps = self.window.engine.generation
                self._tap(0.35 * x, 0.97 * y, 1.0)
                self.assertEqual((steps + 1, level, "swift"),
                                 (self.window.engine.generation, self.scene.selection_mode, self.tools.tool))
                self.assertEqual(32, len(self._mesh().faces))
                self.assertTrue(any(abs(point[0] - 0.35 * x) < 0.05 for point in self._mesh().vertices))
                self.window.undo()
                self.assertEqual("swift", self.tools.tool)
                self._right_click()
                self.assertIsNone(self.tools.tool)
                self.assertEqual(24, len(self._mesh().faces))

    def test_swift_loop_sticks_to_the_middle_with_snap_on(self):
        x, y = self._near()
        self.window.set_edit_level("edge")
        self.row.pulls["swift"].click()
        self.window.snap_toggle.setChecked(True)
        self._hover(self._seen(0.52 * x, 0.97 * y, 1.0))
        self.assertAlmostEqual(0.5, self.tools.swift.over[2])
        self.window.snap_toggle.setChecked(False)
        self._hover((1, 1))
        self.assertIsNone(self.tools.swift.over)

    def test_create_closes_a_gap_with_clicks(self):
        x, y = self._near()
        gap = next(index for index, face in enumerate(self._mesh().faces) if all(
            self._mesh().vertices[c][2] > .99 and self._mesh().vertices[c][0] * x > -.01 and self._mesh().vertices[c][1] * y > -.01
            for c in face))
        corners = [self._mesh().vertices[c] for c in self._mesh().faces[gap]]
        self.window._run("delete_mesh_faces", {"object_id": self.item, "face_indices": [gap]})
        self.assertEqual(23, len(self._mesh().faces))
        for ending in ("first", "right", "done"):
            with self.subTest(ending):
                self.window.set_edit_level("face")
                self.window.poly_panel.actions["create"][0].click()
                for corner in corners:
                    self._tap(*corner)
                self.assertEqual(4, len(self.tools.creator.points))
                self.assertTrue(self.row.undo_point.isEnabled())
                self._key(Qt.Key.Key_Backspace)
                self.assertEqual(3, len(self.tools.creator.points))
                self._tap(*corners[3])
                if ending == "first":
                    self._tap(*corners[0])
                elif ending == "right":
                    self._right_click()
                else:
                    self.row.done.click()
                self.assertEqual(24, len(self._mesh().faces))
                self.assertTrue(closed(self._mesh()))
                self.assertEqual(None if ending == "done" else "create", self.tools.tool)
                self.window.drag_tools.set_tool(None)
                self.window.undo()
                self.assertEqual(23, len(self._mesh().faces))

    def test_create_escape_and_closed_models(self):
        self.window.set_edit_level("vertex")
        self.tools.toggle("create")
        x, y = self._near()
        self._tap(0.5 * x, 0.5 * y, 1.0)
        self.assertEqual([], self.tools.creator.points)
        self.assertIn("no open borders", self.window.statusBar().currentMessage())
        self.assertEqual("create", self.tools.tool)
        self.window._run("delete_mesh_faces", {"object_id": self.item, "face_indices": [0]})
        self.tools.set_tool("create")
        spot = self._mesh().vertices[open_points(self._mesh())[0]]
        self._tap(*spot)
        self.assertEqual(1, len(self.tools.creator.points))
        self._key(Qt.Key.Key_Escape)
        self.assertEqual(([], "create"), (self.tools.creator.points, self.tools.tool))

    def test_the_buttons_for_loop_tools_turn_and_split(self):
        ring = [edge for edge in self._mesh().edges if all(abs(self._mesh().vertices[index][2]) < 1e-9 for index in edge)]
        self.window.set_edit_level("edge")
        self.scene.set_component_selection(self.item, "edge", ring)
        self.window.refresh_scene()
        panel = self.window.poly_panel
        panel.tidy.loops[1].click()
        away = [math.hypot(*self._mesh().vertices[index][:2]) for index in {item for edge in ring for item in edge}]
        self.assertAlmostEqual(min(away), max(away))
        self.assertEqual("Circle", self.window.poly_tools.last[0])
        panel.actions["split"][0].click()
        self.assertEqual(34, len(self._mesh().vertices))
        self.assertEqual(8, len(self.scene.selected_edges))
        self.window.undo()
        self.scene.set_component_selection(self.item, "edge", [ring[0]])
        self.window.refresh_scene()
        panel.actions["turn"][0].click()
        self.assertEqual("Turn", self.window.poly_tools.last[0])
        self.assertNotEqual([ring[0]], self.scene.selected_edges)
        self.assertEqual([], self.errors)

    def test_everything_fits_and_is_in_the_menu(self):
        room = self.row.fontMetrics().horizontalAdvance("n" * 130)
        for level in ("vertex", "edge", "face"):
            self.window.set_edit_level(level)
            names = {made.text() for made in self.window.part_tools.fill_menu(QMenu(self.window)).actions()}
            self.assertLessEqual({"Swift Loop", "Create"} | ({"Turn", "Split", "Loop Tools"} if level == "edge" else set()), names)
            self.assertEqual(level == "edge", not self.row.pulls["swift"].isHidden())
            self.assertLessEqual(self.row.minimumSizeHint().width(), room, level)
            for tool in ("swift", "create"):
                made = self.window.poly_panel.actions[tool][0]
                made.click()
                self.assertEqual((tool, True, False), (self.tools.tool, made.isChecked(), self.row.pulls[tool].isHidden()))
                self.assertLessEqual(self.row.minimumSizeHint().width(), room, (level, tool))
                self.window.drag_tools.set_tool(None)


if __name__ == "__main__":
    unittest.main()
