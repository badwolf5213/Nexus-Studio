# SPDX-License-Identifier: GPL-2.0-or-later
"""Grow, Shrink, Loop, Ring, Connect, Target Weld, Collapse, Make Planar and Relax."""

import importlib.util
import math
import random
import unittest

import numpy as np

from nexus_studio.operations import OperationEngine, OperationError
from nexus_studio.poly_tools import (
    collapse, connect_edges, connect_vertices, edge_loop, edge_places, edge_ring, grown, planar, relaxed, shrunk,
    target_weld,
)
from nexus_studio.scene import MeshData, Scene, SceneError
from nexus_studio.viewport_render import object_world_matrix, project_world_point
from tests.standalone import test_part_editing
from tests.standalone.test_modeling_results import closed, volume

HAS_QT = importlib.util.find_spec("PySide6") is not None


def grid(size=5):
    """Squares of 1 x 1; point number = row * (size + 1) + column."""
    wide = size + 1
    faces = [(y * wide + x, y * wide + x + 1, (y + 1) * wide + x + 1, (y + 1) * wide + x)
             for y in range(size) for x in range(size)]
    points = [(float(x), float(y), 0.0) for y in range(wide) for x in range(wide)]
    return MeshData(points, faces, {"Map": [[points[index][:2] for index in face] for face in faces]}, "Map",
                    [f"m{index}" for index in range(len(faces))], [1 << index % 4 for index in range(len(faces))])


def block(parts=3):
    scene = Scene()
    return scene.add_box("Box", (2, 2, 2), segments=(parts,) * 3).mesh


def size(mesh):
    return volume(mesh.vertices, mesh.faces)


def area(mesh):
    return sum(np.linalg.norm(sum(np.cross(np.subtract(mesh.vertices[face[i]], mesh.vertices[face[0]]),
                                           np.subtract(mesh.vertices[face[i + 1]], mesh.vertices[face[0]]))
                                  for i in range(1, len(face) - 1))) / 2 for face in mesh.faces)


class SelectionTests(unittest.TestCase):
    def test_grow_and_shrink(self):
        mesh = grid()
        self.assertEqual({14, 13, 15, 8, 20}, set(grown(mesh, "vertex", [14])))
        self.assertEqual({6, 7, 8, 11, 12, 13, 16, 17, 18}, set(grown(mesh, "face", [12])))
        self.assertEqual(7, len(grown(mesh, "edge", [(14, 15)])))
        for mode, start in (("vertex", [14]), ("face", [12]), ("edge", [(14, 15)])):
            self.assertEqual(start, shrunk(mesh, mode, grown(mesh, mode, start)))
            self.assertEqual([], shrunk(mesh, mode, start))
        every = list(range(25))
        self.assertEqual(every, shrunk(mesh, "face", every))  # nothing beside it, so there is no outer part

    def test_loop_goes_end_to_end_and_ring_side_by_side(self):
        mesh = grid()
        self.assertEqual([(12 + x, 13 + x) for x in range(5)], edge_loop(mesh, [(14, 15)]))
        self.assertEqual([(6 * y + 2, 6 * y + 3) for y in range(6)], edge_ring(mesh, [(14, 15)]))
        self.assertEqual(20, len(edge_loop(mesh, [(0, 1)])))  # around the open border
        box = block()
        middle = next(edge for edge in box.edges if all(abs(box.vertices[index][2] - 1.0 / 3.0) < 1e-9 or
                                                        abs(box.vertices[index][2] - 4.0 / 3.0) < 1e-9 for index in edge))
        self.assertEqual(12, len(edge_loop(box, [middle])))
        self.assertEqual(12, len(edge_ring(box, [middle])))
        plain = block(1)
        edge = sorted(plain.edges)[0]
        self.assertEqual([edge], edge_loop(plain, [edge]))  # only three edges meet at a corner
        self.assertEqual(4, len(edge_ring(plain, [edge])))


class ConnectTests(unittest.TestCase):
    def test_a_ring_is_divided_evenly_and_keeps_its_data(self):
        for segments in (1, 2, 5):
            mesh = grid()
            made = connect_edges(mesh, edge_ring(mesh, [(14, 15)]), segments)
            self.assertEqual(5 * segments, len(made))
            self.assertEqual(25 + 5 * segments, len(mesh.faces))
            self.assertAlmostEqual(25.0, area(mesh))
            places = sorted({round(mesh.vertices[index][0], 9) for edge in made for index in edge})
            np.testing.assert_allclose(places, [2 + (step + 1) / (segments + 1) for step in range(segments)])
            for index, face in enumerate(mesh.faces):  # the picture stays where it was
                np.testing.assert_allclose([mesh.vertices[item][:2] for item in face], mesh.uv_maps["Map"][index], atol=1e-9)
                middle = np.mean([mesh.vertices[item] for item in face], axis=0)
                source = int(middle[1]) * 5 + int(middle[0])
                self.assertEqual((f"m{source}", 1 << source % 4), (mesh.face_material_ids[index], mesh.face_smoothing[index]))

    def test_slide_and_pinch(self):
        for slide in (-1.0, -0.5, 0.5, 1.0):
            mesh = block()
            ring = edge_ring(mesh, [sorted(mesh.edges)[0]])
            along = int(np.argmax(np.abs(np.subtract(*(mesh.vertices[index] for index in ring[0])))))
            made = connect_edges(mesh, ring, 1, 0.0, slide)
            self.assertEqual(12, len(made))
            self.assertEqual(1, len({round(mesh.vertices[index][along], 9) for edge in made for index in edge}))  # straight
            self.assertTrue(closed(mesh))
            self.assertAlmostEqual(8.0, size(mesh))
        for segments in (1, 2, 5):
            for pinch in (-1.0, 0.0, 1.0):
                for slide in (-1.0, 0.0, 1.0):
                    places = edge_places(segments, pinch, slide)
                    self.assertTrue(0.0 < places[0] and places[-1] < 1.0 and places == sorted(places))
        near, far = edge_places(2, -0.5), edge_places(2, 0.5)
        self.assertLess(near[1] - near[0], 1.0 / 3.0)
        self.assertGreater(far[1] - far[0], 1.0 / 3.0)

    def test_all_sides_of_a_polygon_make_a_diamond(self):
        for segments, pieces in ((1, 5), (2, 5), (3, 9)):
            mesh = grid(1)
            connect_edges(mesh, sorted(mesh.edges), segments)
            self.assertEqual(pieces, len(mesh.faces))
            self.assertAlmostEqual(1.0, area(mesh))

    def test_points_are_connected_inside_the_polygon(self):
        mesh = grid(1)
        self.assertEqual([(0, 3)], connect_vertices(mesh, [0, 3]))
        self.assertEqual((2, 1.0), (len(mesh.faces), area(mesh)))
        with self.assertRaises(SceneError):
            connect_vertices(mesh, [0, 3])  # that edge is there already
        mesh = grid(1)
        self.assertEqual(1, len(connect_vertices(mesh, [0, 1, 2, 3])))
        form = [(0, 0, 0), (3, 0, 0), (3, 1, 0), (1, 1, 0), (1, 3, 0), (0, 3, 0)]
        mesh = MeshData([tuple(map(float, spot)) for spot in form], [tuple(range(6))])
        with self.assertRaises(SceneError):
            connect_vertices(mesh, [2, 4])  # the straight line would run outside
        self.assertEqual([(0, 3)], connect_vertices(mesh, [0, 3]))
        self.assertAlmostEqual(5.0, area(mesh))

    def test_random_edges_keep_the_model_closed(self):
        chance = random.Random(4)
        for _round in range(60):
            mesh = block(chance.choice((1, 2, 3)))
            for _step in range(3):
                edges = chance.sample(sorted(mesh.edges), min(len(mesh.edges), chance.randint(2, 14)))
                try:
                    connect_edges(mesh, edges, chance.randint(1, 4), chance.uniform(-1, 1), chance.uniform(-1, 1))
                except SceneError as exc:
                    self.assertRegex(str(exc), "same polygon|cannot be connected")
            self.assertTrue(closed(mesh))
            self.assertAlmostEqual(8.0, size(mesh))
            self.assertAlmostEqual(24.0, area(mesh))


class JoiningTests(unittest.TestCase):
    def test_target_weld_leaves_the_target_in_place(self):
        mesh = block()
        source, target = sorted(mesh.edges)[5]
        place, count = mesh.vertices[target], len(mesh.vertices)
        left = target_weld(mesh, source, target)
        self.assertEqual((place, count - 1), (mesh.vertices[left], len(mesh.vertices)))
        self.assertTrue(closed(mesh))
        mesh = grid(2)
        with self.assertRaisesRegex(SceneError, "joined by an edge"):
            target_weld(mesh, 4, 0)
        with self.assertRaises(SceneError):
            target_weld(mesh, 4, 4)

    def test_two_open_borders_are_sewn_together(self):
        mesh = MeshData([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (1.1, 0, 0), (2, 0, 0), (2, 1, 0), (1.1, 1, 0)],
                        [(0, 1, 2, 3), (4, 5, 6, 7)])
        target_weld(mesh, 4, 1)
        target_weld(mesh, next(index for index, spot in enumerate(mesh.vertices) if spot == (1.1, 1, 0)),
                    mesh.vertices.index((1, 1, 0)))
        self.assertEqual((6, 7), (len(mesh.vertices), len(mesh.edges)))

    def test_collapse_shrinks_each_connected_part_to_its_middle(self):
        mesh = grid()
        self.assertEqual(1, len(collapse(mesh, "face", [12])))
        self.assertEqual(24, len(mesh.faces))
        self.assertIn((2.5, 2.5, 0.0), mesh.vertices)
        self.assertAlmostEqual(25.0, area(mesh))
        self.assertEqual(24, len(mesh.uv_maps["Map"]))
        mesh = grid()
        self.assertEqual(2, len(collapse(mesh, "edge", [(7, 8), (27, 28)])))
        mesh = grid()
        self.assertEqual(1, len(collapse(mesh, "vertex", [14, 15, 30])))  # the loose point stays
        self.assertEqual(35, len(mesh.vertices))
        with self.assertRaisesRegex(SceneError, "not joined"):
            collapse(grid(), "vertex", [0, 14])
        with self.assertRaisesRegex(SceneError, "Nothing would be left"):
            collapse(block(1), "face", list(range(6)))
        top = block(1)
        collapse(top, "face", [1])  # a pyramid
        self.assertTrue(closed(top))
        self.assertAlmostEqual(8.0 / 3.0, size(top))

    def test_random_collapses_and_welds_never_break_a_model(self):
        chance, made = random.Random(9), 0
        for _round in range(80):
            mesh = block(chance.choice((1, 2, 3)))
            for _step in range(5):
                before = mesh.to_dict()
                try:
                    if chance.random() < 0.5:
                        target_weld(mesh, *chance.choice(sorted(mesh.edges)))
                    else:
                        mode = chance.choice(("edge", "face"))
                        parts = sorted(mesh.edges) if mode == "edge" else list(range(len(mesh.faces)))
                        collapse(mesh, mode, chance.sample(parts, chance.randint(1, min(3, len(parts)))))
                except SceneError:
                    self.assertEqual(before, mesh.to_dict())  # refused, so nothing changed
                    continue
                made += 1
                self.assertTrue(closed(mesh))
                self.assertEqual(len(mesh.vertices), len({index for face in mesh.faces for index in face}))
        self.assertGreater(made, 250)


class MovingTests(unittest.TestCase):
    def test_make_planar(self):
        chance = random.Random(2)
        mesh = grid()
        tilt = lambda x, y: 0.3 * x - 0.2 * y
        mesh.vertices = [(x, y, tilt(x, y) + chance.uniform(-0.05, 0.05)) for x, y, _z in mesh.vertices]
        for mode, parts in (("face", list(range(25))), ("vertex", list(range(36))), ("edge", sorted(mesh.edges))):
            indices, places = planar(mesh, mode, parts)
            spots = np.array(places)
            self.assertEqual(36, len(indices))
            self.assertLess(np.linalg.svd(spots - spots.mean(axis=0))[1][2], 1e-9)
            np.testing.assert_allclose(spots[:, 2], [tilt(x, y) for x, y, _z in places], atol=0.06)
        for number, axis in enumerate("xyz"):
            places = np.array(planar(mesh, "vertex", [0, 8, 20], axis)[1])
            self.assertLess(np.ptp(places[:, number]), 1e-12)
        with self.assertRaisesRegex(SceneError, "always flat"):
            planar(mesh, "vertex", [0, 8, 20])

    def test_relax(self):
        mesh = grid()
        mesh.vertices[14] = (2.0, 2.0, 1.0)
        indices, places = relaxed(mesh, list(range(36)))
        self.assertEqual(16, len(indices))  # the border is held
        self.assertAlmostEqual(0.5, dict(zip(indices, places))[14][2])
        flat = relaxed(mesh, list(range(36)), 0.5, 200)[1]
        self.assertLess(max(abs(place[2]) for place in flat), 1e-3)
        self.assertGreater(dict(zip(*relaxed(mesh, [14], -0.5)))[14][2], 1.0)
        self.assertEqual(36, len(relaxed(mesh, list(range(36)), hold_boundary=False)[0]))
        with self.assertRaisesRegex(SceneError, "Hold Boundary"):
            relaxed(mesh, [0, 1])
        for wrong in ({"amount": 0.0}, {"amount": 2.0}, {"iterations": 0}, {"hold_boundary": 1}):
            with self.assertRaises(SceneError):
                relaxed(mesh, [14], **wrong)


class OperationTests(unittest.TestCase):
    def test_undo_selection_and_refusals(self):
        engine = OperationEngine(Scene())
        run = lambda operation, **values: engine.execute(operation, values)
        box = run("create_shape", kind="box", name="B", settings={
            "width": 2.0, "depth": 2.0, "height": 2.0, "width_segments": 3, "depth_segments": 3, "height_segments": 3})
        box = box.created_object_ids[0]
        before = engine.scene.objects[box].mesh.to_dict()
        edge = sorted(engine.scene.objects[box].mesh.edges)[0]
        run("select_edge_ring", object_id=box, edges=[list(edge)])
        ring = list(engine.scene.selected_edges)
        self.assertEqual(12, len(ring))
        run("connect_edges", object_id=box, edges=[list(item) for item in ring], segments=2)
        self.assertEqual(24, len(engine.scene.selected_edges))
        engine.undo()
        self.assertEqual(before, engine.scene.objects[box].mesh.to_dict())
        engine.redo()
        run("select_components", object_id=box, mode="face", indices=[4])
        run("grow_selection")
        self.assertGreater(len(engine.scene.selected_face_indices), 4)
        run("shrink_selection")
        self.assertEqual([4], engine.scene.selected_face_indices)
        run("collapse_selection", object_id=box, mode="face", indices=[4])
        self.assertEqual([], engine.scene.selected_face_indices)
        run("make_planar", object_id=box, mode="face", indices=[0, 1])
        run("relax_mesh", object_id=box, vertex_indices=[0, 1, 2], iterations=3)
        engine.scene.validate()
        line = run("create_shape", kind="circle", name="C", settings={"radius": 1.0}).created_object_ids[0]
        with self.assertRaises(OperationError):
            run("collapse_selection", object_id=line, mode="vertex", indices=[0, 3])
        run("select_components", object_id=line, mode="vertex", indices=[0])
        with self.assertRaises(OperationError):
            run("grow_selection")


@unittest.skipUnless(HAS_QT, "PySide6 is an optional desktop dependency")
class PolyToolWindowTests(unittest.TestCase):
    _window_tests = test_part_editing.PartEditingWindowTests
    setUpClass = classmethod(_window_tests.setUpClass.__func__)
    setUp, tearDown, _drag, _select_top = (
        _window_tests.setUp, _window_tests.tearDown, _window_tests._drag, _window_tests._select_top)

    def _solid_view(self):
        self.window.set_view_type(self.canvas.state.viewport_id, "perspective")
        self.canvas.resize(500, 400)

    def _mesh(self):
        return self.window.scene.objects[self.box.id].mesh

    def _choose(self, mode, parts):
        self.window.set_edit_level({"face": "face"}.get(mode, mode))
        self.window.scene.set_component_selection(self.box.id, mode, parts)
        self.window.refresh_scene()

    def _spot(self, index):
        x, y, z = self._mesh().vertices[index]
        world = np.array(object_world_matrix(self.window.scene, self.box.id)) @ (x, y, z, 1.0)
        return project_world_point(self.canvas.state, 500, 400, tuple(world[:3]))[0]

    def _separate_edge(self):
        """An edge with both ends in view and well apart on the screen."""
        spots = [self._spot(index) for index in range(len(self._mesh().vertices))]
        clear = [edge for edge in sorted(self._mesh().edges) if all(
            math.dist(spots[item], spots[other]) > 25 for item in edge for other in range(len(spots)) if other != item)]
        return max(clear, key=lambda edge: math.dist(spots[edge[0]], spots[edge[1]]))

    def test_connect_button_slide_square_and_segments(self):
        self._solid_view()
        window, row, tools = self.window, self.window.tool_row, self.window.drag_tools
        edge = self._separate_edge()
        self._choose("edge", [edge])
        window.poly_tools.select("ring")
        before, steps = self._mesh().to_dict(), window.engine.generation
        row.pulls["connect"].click()
        self.assertEqual(("connect", steps + 1), (tools.tool, window.engine.generation))
        self.assertEqual(len(before["faces"]) + 4, len(self._mesh().faces))
        self.assertTrue(row.connect_pinch.isHidden())
        points = list(self._mesh().vertices)
        what, spot, *_rest = tools.handles(self.canvas)[0]
        self.assertEqual("slide", what)
        first, second = (self._spot(index) for index in tools._last["parts"][0])
        self._drag(spot, ((second[0] - first[0]) * 0.25, (second[1] - first[1]) * 0.25))
        self.assertAlmostEqual(0.5, tools._last["slide"], delta=0.15)
        self.assertNotEqual(points, self._mesh().vertices)
        row.connect_segments.setValue(3)
        self.assertEqual(len(before["faces"]) + 12, len(self._mesh().faces))
        self.assertFalse(row.connect_pinch.isHidden())
        row.connect_pinch.setValue(-50)
        self.assertEqual(12, len(window.scene.selected_edges))
        self.assertTrue(closed(self._mesh()))
        window.engine.undo()  # everything was one step
        window.refresh_scene()
        self.assertEqual(before, self._mesh().to_dict())
        self.assertEqual([], tools.handles(self.canvas))
        row.connect_segments.setValue(1)
        self.assertEqual(before, self._mesh().to_dict())
        tools.set_tool(None)
        self._choose("edge", [edge])
        row.pulls["connect"].click()  # a single edge cannot be connected
        self.assertIsNone(tools.tool)
        self.assertEqual(1, len(self.errors))
        self.errors.clear()

    def test_target_weld_by_dragging_and_by_clicking(self):
        self._solid_view()
        window, row = self.window, self.window.tool_row
        for clicks in (False, True):
            first, second = self._separate_edge()
            self._choose("vertex", [])
            row.pulls["target"].click()
            count, place, steps = len(self._mesh().vertices), self._mesh().vertices[second], window.engine.generation
            start, end = self._spot(first), self._spot(second)
            if clicks:
                self._drag(start, (0, 0))
                self.assertEqual(steps, window.engine.generation)
                self._drag(end, (0, 0))
            else:
                self._drag(start, (end[0] - start[0], end[1] - start[1]))
            self.assertEqual((count - 1, steps + 1), (len(self._mesh().vertices), window.engine.generation))
            self.assertEqual(place, self._mesh().vertices[window.scene.selected_vertex_indices[0]])
            self.assertEqual("target", window.drag_tools.tool)  # it stays on for the next pair
            window.drag_tools.set_tool(None)
            window.engine.undo()
            window.refresh_scene()
        first, _second = self._separate_edge()
        row.pulls["target"].click()
        self._drag(self._spot(first), (40, 3))  # let go over nothing
        self.assertIsNone(window.drag_tools.weld.first)
        self.assertEqual([], self.errors)

    def test_panels_offer_what_fits_the_level(self):
        self._solid_view()
        window, panel = self.window, self.window.poly_panel
        self.window.set_edit_level("object")
        self.assertTrue(panel.select.isHidden())
        self.assertFalse(panel.select.buttons["grow"].isEnabled())
        self._choose("edge", [self._separate_edge()])
        self.assertFalse(panel.select.isHidden())
        self.assertTrue(panel.select.buttons["ring"].isEnabled())
        panel.select.buttons["ring"].click()
        self.assertEqual(4, len(window.scene.selected_edges))
        self._choose("face", [0])
        self.assertTrue(panel.select.buttons["ring"].isEnabled())
        self.assertFalse(panel.actions["weld"][0].isEnabled())
        panel.select.buttons["grow"].click()
        self.assertGreater(len(window.scene.selected_face_indices), 1)
        before = self._mesh().to_dict()
        panel.tidy.amount.setValue(0.25)
        panel.tidy.relax.click()
        self.assertNotEqual(before, self._mesh().to_dict())
        other = window.tool_row.tidy.menu().actions()[0].defaultWidget()
        other.refresh()
        self.assertEqual(0.25, other.amount.value())
        self._choose("face", [0])
        count = len(self._mesh().faces)
        other.collapse.click()
        self.assertEqual(count - 1, len(self._mesh().faces))
        self._choose("vertex", list(range(4)))
        panel.tidy.planar[3].click()
        self.assertEqual([], self.errors)


if __name__ == "__main__":
    unittest.main()
