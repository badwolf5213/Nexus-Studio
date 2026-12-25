# SPDX-License-Identifier: GPL-2.0-or-later
"""Extrude, Inset, Bevel and Chamfer: the results, and dragging them in a view."""

import importlib.util
import random
import unittest

import numpy as np

from nexus_studio.operations import OperationEngine, OperationError
from nexus_studio.scene import MeshData, Scene, SceneError
from nexus_studio.smoothing import auto_groups
from nexus_studio.viewport_render import object_world_matrix, project_world_point
from tests.standalone import test_part_editing
from tests.standalone.test_modeling_results import closed, volume

HAS_QT = importlib.util.find_spec("PySide6") is not None


def box():
    scene = Scene()
    made = scene.add_box("Box", (2, 2, 2))
    scene.create_planar_uv_map(made.id, "Map")
    return made.mesh


def size(mesh):
    return volume(mesh.vertices, mesh.faces)


def rim(mesh, face=1):
    corners = mesh.faces[face]
    return [tuple(sorted(pair)) for pair in zip(corners, corners[1:] + corners[:1])]


class PolygonTests(unittest.TestCase):
    def _run(self, faces, height, outline, separate=False, mesh=None):
        mesh = mesh or box()
        tops, sides = mesh.bevel_faces(faces, height, outline, separate)
        self.assertEqual(tuple(faces), tops)  # they keep their numbers, so they stay selected
        self.assertTrue(closed(mesh))
        self.assertEqual(len(mesh.vertices), len({index for face in mesh.faces for index in face}))
        self.assertEqual(len(mesh.faces), len(mesh.uv_maps["Map"]))
        return mesh, sides

    def test_sizes_are_exact(self):
        self.assertAlmostEqual(12.0, size(self._run([1], 1.0, 0.0)[0]))
        self.assertAlmostEqual(8.0, size(self._run([1], 0.0, -0.25)[0]))
        self.assertAlmostEqual(8.0 + 7.0 / 3.0, size(self._run([1], 1.0, -0.5)[0]))
        self.assertAlmostEqual(8.0 + 19.0 / 3.0, size(self._run([1], 1.0, 0.5)[0]))
        self.assertAlmostEqual(8.0 - 7.0 / 3.0, size(self._run([1], -1.0, -0.5)[0]))

    def test_touching_polygons_move_together_or_each_by_itself(self):
        together, ring = self._run([1, 2], 0.0, -0.2)
        self.assertEqual(6, len(ring))
        apart, ring = self._run([1, 2], 0.0, -0.2, True)
        self.assertEqual(8, len(ring))
        self.assertEqual((14, 16), (len(together.vertices), len(apart.vertices)))
        self.assertAlmostEqual(12.0, size(self._run([1, 2], 0.5, 0.0, True)[0]))
        self.assertAlmostEqual(8.0, size(together))

    def test_an_inset_keeps_picture_material_and_smoothing(self):
        mesh = box()
        mesh.face_material_ids, mesh.face_smoothing = list("abcdef"), [1, 2, 4, 8, 16, 32]
        before = dict(zip(mesh.faces[1], mesh.uv_maps["Map"][1]))
        points = {vertex: mesh.vertices[vertex] for vertex in mesh.faces[1]}
        self._run([1], 0.0, -0.5, mesh=mesh)
        self.assertEqual(["b"] * 4, mesh.face_material_ids[6:])
        self.assertEqual([2] * 4, mesh.face_smoothing[6:])
        uv = {tuple(np.round(points[vertex][:2], 6)): before[vertex] for vertex in points}
        middle = np.mean(list(uv.values()), axis=0)
        for vertex, corner in zip(mesh.faces[1], mesh.uv_maps["Map"][1]):  # half as wide, so halfway to the middle
            outer = uv[tuple(np.round(np.array(mesh.vertices[vertex][:2]) * 2, 6))]
            np.testing.assert_allclose(corner, (middle + outer) / 2, atol=1e-9)
        mesh = box()
        mesh.face_smoothing = [1] * 6
        self._run([1], 0.5, -0.5, mesh=mesh)
        self.assertEqual([0] * 4, mesh.face_smoothing[6:])

    def test_an_l_shape_keeps_an_even_border(self):
        mesh = MeshData([(0, 0, 0), (2, 0, 0), (2, 1, 0), (1, 1, 0), (1, 2, 0), (0, 2, 0)], [(0, 1, 2, 3, 4, 5)])
        mesh.bevel_faces([0], 0.0, -0.2)
        np.testing.assert_allclose([mesh.vertices[index] for index in mesh.faces[0]],
                                   [(0.2, 0.2, 0), (1.8, 0.2, 0), (1.8, 0.8, 0), (0.8, 0.8, 0), (0.8, 1.8, 0),
                                    (0.2, 1.8, 0)], atol=1e-12)

    def test_refusals_change_nothing(self):
        for faces, height, outline, reason in (
                ([1], 0.0, -1.0, "too far"), ([1], 0.0, -5.0, "too far"), ([1], 0.0, 0.5, "needs a height"),
                ([1], 0.0, 0.0, "needs a height"), ([], 1.0, 0.0, "Select one"), ([1, 1], 1.0, 0.0, "duplicates"),
                ([99], 1.0, 0.0, "outside"), (list(range(6)), 0.0, -0.1, "nothing around")):
            with self.subTest(reason=reason, outline=outline):
                mesh = box()
                before = mesh.to_dict()
                with self.assertRaisesRegex(SceneError, reason):
                    mesh.bevel_faces(faces, height, outline)
                self.assertEqual(before, mesh.to_dict())


class EdgeTests(unittest.TestCase):
    def test_one_edge_leaves_no_flap_and_the_exact_size(self):
        for flat_sides in (False, True):
            mesh = box()
            if flat_sides:
                mesh.triangulate_faces(list(range(6)))
            mesh.bevel_selected_edges([(0, 1)], 0.2)
            self.assertTrue(closed(mesh))
            self.assertAlmostEqual(8.0 - 0.04, size(mesh))
            directions = [np.cross(*(np.subtract(mesh.vertices[face[i]], mesh.vertices[face[0]]) for i in (1, 2)))
                          for face in mesh.faces]
            down = [d for d in directions if d[2] < 0 and abs(d[0]) < 1e-9 and abs(d[1]) < 1e-9]
            self.assertEqual(2 if flat_sides else 1, len(down))

    def test_a_whole_rim_and_all_edges(self):
        for segments in (1, 2, 4):
            mesh = box()
            chosen = mesh.bevel_selected_edges(rim(mesh), 0.2, segments)
            self.assertTrue(closed(mesh))
            self.assertEqual(6 + 4 * segments, len(mesh.faces))
            self.assertEqual(4 * (segments + 1), len(chosen))
            self.assertTrue(set(chosen) <= set(mesh.edges))
            some, every = box(), box()
            some.bevel_selected_edges(sorted(some.edges), 0.2, segments)
            every.bevel_all_edges(0.2, segments)
            self.assertAlmostEqual(size(some), size(every))

    def test_flat_neighbours_do_not_stop_bevel_all_edges(self):
        mesh = box()
        mesh.extrude_face(1, 1.0)
        mesh.bevel_all_edges(0.2)
        tall = Scene().add_box("Tall", (2, 2, 3)).mesh
        tall.bevel_all_edges(0.2)
        self.assertTrue(closed(mesh))
        self.assertAlmostEqual(size(tall), size(mesh))
        with self.assertRaisesRegex(SceneError, "one plane"):
            Scene().add_plane("Sheet", 1, 1).mesh.bevel_all_edges(0.1)

    def test_an_inward_corner_is_filled(self):
        mesh = box()
        mesh.bevel_faces([1], 0.0, -0.5)
        mesh.extrude_face(1, 1.0)
        before = size(mesh)
        foot = [tuple(sorted(face[:2])) for face in mesh.faces[-4:]]
        mesh.bevel_selected_edges(foot, 0.1)
        self.assertTrue(closed(mesh))
        self.assertGreater(size(mesh), before)

    def test_open_meshes_and_borders(self):
        mesh = MeshData([(x, y, 0.5 * (x == 1)) for y in range(3) for x in range(3)],
                        [(0, 1, 4, 3), (1, 2, 5, 4), (3, 4, 7, 6), (4, 5, 8, 7)])
        ridge = MeshData.from_dict(mesh.to_dict())
        ridge.bevel_selected_edges([(1, 4), (4, 7), (0, 1)], 0.1, 2)  # the border edge is left alone
        self.assertEqual(8, len(ridge.faces))
        half = MeshData.from_dict(mesh.to_dict())
        half.bevel_selected_edges([(1, 4)], 0.1)
        half.validate()
        with self.assertRaisesRegex(SceneError, "both sides"):
            mesh.bevel_selected_edges([(0, 1)], 0.1)

    def test_any_mix_of_edges_stays_closed(self):
        scene = Scene()
        engine = OperationEngine(scene)
        cone = scene.objects[engine.execute("create_cone", {
            "name": "Cone", "radius": 1, "depth": 2, "segments": 12}).created_object_ids[0]].mesh
        dish, corner = box(), box()
        dish.bevel_faces([1], 0.0, -0.3)
        dish.extrude_face(1, -0.5)
        corner.extrude_faces([1, 2], 0.7)
        corner.triangulate_faces([0, 3])
        shapes = {"box": box(), "ball": scene.add_sphere("Ball", 1.0, segments=12, rings=8).mesh,
                  "ring": scene.add_torus("Ring", 1.0, 0.3).mesh, "tube": scene.add_cylinder("Tube", 1.0, 2.0).mesh,
                  "cone": cone, "dish": dish, "corner": corner}
        dice = random.Random(7)
        for name, shape in shapes.items():
            edges, whole = sorted(shape.edges), size(shape)
            for _turn in range(12):
                mesh = MeshData.from_dict(shape.to_dict())
                chosen = dice.sample(edges, min(len(edges), dice.choice((1, 2, 3, 6, len(edges)))))
                segments = dice.choice((1, 2, 3))
                with self.subTest(name, chosen=chosen[:6], segments=segments):
                    mesh.bevel_selected_edges(chosen, 0.004, segments)
                    self.assertTrue(closed(mesh))
                    self.assertAlmostEqual(whole, size(mesh), delta=0.05 * abs(whole))

    def test_too_wide_changes_nothing(self):
        mesh = box()
        before = mesh.to_dict()
        for edges in ([(0, 1)], rim(mesh), sorted(mesh.edges)):
            with self.assertRaisesRegex(SceneError, "too far"):
                mesh.bevel_selected_edges(edges, 2.5)
            self.assertEqual(before, mesh.to_dict())

    def test_material_and_smoothing(self):
        mesh = box()
        mesh.face_material_ids = list("abcdef")
        mesh.face_smoothing = auto_groups(mesh.vertices, mesh.faces, 30)
        kept = list(mesh.face_smoothing)
        mesh.bevel_selected_edges(rim(mesh), 0.2, 3)
        self.assertEqual((list("abcdef"), kept), (mesh.face_material_ids[:6], mesh.face_smoothing[:6]))
        self.assertTrue(set(mesh.face_material_ids[6:]) <= set("abcdef"))

    def test_operation_and_undo(self):
        scene = Scene()
        made = scene.add_box("Box", (2, 2, 2))
        engine = OperationEngine(scene)
        before = scene.to_dict()
        engine.execute("bevel_faces", {"object_id": made.id, "face_indices": [1], "height": 0.5, "outline": -0.2})
        self.assertTrue(engine.undo())
        self.assertEqual(before, scene.to_dict())
        with self.assertRaisesRegex(OperationError, "too far"):
            engine.execute("bevel_faces", {"object_id": made.id, "face_indices": [1], "height": 0.0, "outline": -3.0})
        self.assertEqual(before, scene.to_dict())


@unittest.skipUnless(HAS_QT, "PySide6 is an optional desktop dependency")
class DragToolWindowTests(unittest.TestCase):
    _window_tests = test_part_editing.PartEditingWindowTests
    setUpClass = classmethod(_window_tests.setUpClass.__func__)
    setUp, tearDown = _window_tests.setUp, _window_tests.tearDown
    _drag, _select_top = _window_tests._drag, _window_tests._select_top

    def _start(self, tool, level="face"):
        self._select_top(level)
        self.window.tool_row.pulls[tool].click()
        self.assertEqual(tool, self.window.drag_tools.tool)

    def _handle(self, what):
        return next(item[1] for item in self.window.drag_tools.handles(self.canvas) if item[0] == what)

    def _mesh(self):
        return self.window.scene.objects[self.box.id].mesh

    def _pixels(self, meters):
        first, second = (project_world_point(self.canvas.state, 500, 400, (0, 0, z))[0] for z in (0, meters))
        return second[1] - first[1]

    def test_each_level_shows_its_own_buttons(self):
        row, pulls = self.window.tool_row, self.window.tool_row.pulls
        for level, shown in (("object", {"paint"}), ("vertex", {"target", "cut", "paint"}),
                             ("edge", {"chamfer", "connect", "cut", "swift"}),
                             ("border", {"chamfer", "connect", "cut", "swift"}),
                             ("face", {"extrude", "inset", "bevel", "cut"}),
                             ("element", {"extrude", "inset", "bevel", "cut"})):
            with self.subTest(level):
                self.window.set_edit_level(level)
                self.assertEqual(shown, {tool for tool, button in pulls.items() if not button.isHidden()})
                self.assertEqual(level not in ("object", "face", "element"), row.copy.isHidden())
        room = row.fontMetrics().horizontalAdvance("n" * 130)  # the row must not force the window to be wide
        for level, tools in (("face", ("extrude", "inset", "bevel")), ("edge", ("chamfer",)), ("vertex", ("target",))):
            self.window.set_edit_level(level)
            self.assertLessEqual(row.minimumSizeHint().width(), room)
            for tool in tools:
                pulls[tool].click()
                self.assertFalse(row.done.isHidden())
                self.assertEqual(level == "face", not row.separate.isHidden())
                self.assertLessEqual(row.minimumSizeHint().width(), room)

    def test_dragging_the_arrow_previews_and_is_one_undo_step(self):
        self._start("extrude")
        before, undo_steps = self._mesh().to_dict(), len(self.window.engine._undo)
        self._drag(self._handle("extrude"), (0, self._pixels(0.5)), release=False)
        self.assertEqual(10, len(self._mesh().faces))  # the preview
        self.assertEqual(undo_steps, len(self.window.engine._undo))
        self.assertIn("Extrude 0.500", self.window.drag_tools.readout())
        self.canvas.mouseReleaseEvent(self._event("release"))
        self.assertAlmostEqual(10.0, size(self._mesh()))
        self.assertEqual(undo_steps + 1, len(self.window.engine._undo))
        self.assertEqual([1], self.window.scene.selected_face_indices)
        self._drag(self._handle("extrude"), (0, self._pixels(0.5)))  # the tool stays on
        self.assertAlmostEqual(12.0, size(self._mesh()))
        self.window.undo()
        self.window.undo()
        self.assertEqual(before, self._mesh().to_dict())
        self.assertEqual([], self.errors)

    def _event(self, kind, button=None):
        from PySide6.QtCore import QEvent, QPointF, Qt
        from PySide6.QtGui import QKeyEvent, QMouseEvent
        if kind == "escape":
            return QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
        return QMouseEvent(QEvent.Type.MouseButtonRelease, QPointF(), QPointF(), Qt.MouseButton.LeftButton,
                           Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)

    def test_escape_puts_everything_back_then_ends_the_tool(self):
        for tool, level, what in (("extrude", "face", "extrude"), ("chamfer", "edge", "chamfer")):
            with self.subTest(tool):
                self._start(tool, level)
                before, edges = self._mesh(), list(self.window.scene.selected_edges)
                spot = self._handle(what)
                self._drag(spot, (15, -30) if tool == "extrude" else (0, 30), release=False)
                self.assertIsNot(before, self._mesh())
                self.canvas.keyPressEvent(self._event("escape"))
                self.assertIs(before, self._mesh())
                self.assertEqual(edges, self.window.scene.selected_edges)
                self.assertEqual(tool, self.window.drag_tools.tool)
                self.canvas.mouseReleaseEvent(self._event("release"))
                self.assertIs(before, self._mesh())
                self.canvas.keyPressEvent(self._event("escape"))
                self.assertIsNone(self.window.drag_tools.tool)

    def test_a_polygon_can_be_dragged_directly_and_is_selected_first(self):
        self._select_top("face")
        self.window.tool_row.pulls["inset"].click()
        spot = project_world_point(self.canvas.state, 500, 400, (1.4, -1.0, 0.3))[0]
        self._drag(spot, (0, self._pixels(0.25)))
        self.assertEqual([2], self.window.scene.selected_face_indices)  # the front, not the top
        self.assertEqual(10, len(self._mesh().faces))
        ring = [self._mesh().vertices[index] for index in self._mesh().faces[2]]
        self.assertEqual({-1.0}, {round(point[1], 9) for point in ring})
        self._drag(spot, (0, 0))  # a click alone changes nothing
        self.assertEqual(10, len(self._mesh().faces))

    def test_bevel_height_and_outline_are_one_step(self):
        self._start("bevel")
        self.assertEqual(["height"], [item[0] for item in self.window.drag_tools.handles(self.canvas)])
        steps = len(self.window.engine._undo)
        self._drag(self._handle("height"), (0, self._pixels(1.0)))
        square = next(item for item in self.window.drag_tools.handles(self.canvas) if item[0] == "outline")
        # Pull the side inward: the opposite of where the square makes the outline larger.
        middle = project_world_point(self.canvas.state, 500, 400, (1.0, 0.0, 2.0))[0]
        self.window.drag_tools._begin(self.canvas, "outline", self._point(square[1]), True)
        self.window.drag_tools.cancel()
        self._drag(square[1], ((middle[0] - square[1][0]) * 0.25 or 0, -20), release=False)
        shown = self._mesh().to_dict()
        self.canvas.mouseReleaseEvent(self._event("release"))
        self.assertEqual(shown, self._mesh().to_dict())  # what you saw is what you get
        self.assertEqual(steps + 1, len(self.window.engine._undo))
        self.assertEqual(10, len(self._mesh().faces))
        self.assertNotAlmostEqual(12.0, size(self._mesh()))
        self.assertTrue(closed(self._mesh()))
        self.assertIsNotNone(self.window.drag_tools._last)
        self.window.undo()
        self.assertEqual(6, len(self._mesh().faces))
        self.assertEqual(["height"], [item[0] for item in self.window.drag_tools.handles(self.canvas)])

    @staticmethod
    def _point(spot):
        from PySide6.QtCore import QPointF
        return QPointF(*spot)

    def test_a_drag_too_far_stops_at_the_limit(self):
        self._start("chamfer", "edge")
        self._drag(self._handle("chamfer"), (0, 5000), release=False)
        self.assertTrue(closed(self._mesh()))
        self.assertGreater(self.window.drag_tools.drag["value"], 0.9)
        self.canvas.mouseReleaseEvent(self._event("release"))
        self.assertTrue(closed(self._mesh()))
        self.assertEqual([], self.errors)

    def test_segments_follow_the_modify_tab(self):
        self._start("chamfer", "edge")
        self.assertFalse(self.window.tool_row.segments.isHidden())
        self.window.tool_row.segments.setValue(3)
        self.assertEqual(3, self.window.bevel_segments.value())
        self._drag(self._handle("chamfer"), (0, 30))
        self.assertEqual(6 + 4 * 3, len(self._mesh().faces))

    def test_snap_rounds_the_amount(self):
        self._start("extrude")
        self.window.snap_toggle.setChecked(True)
        self.window.snap_spacing.setValue(0.25)
        self._drag(self._handle("extrude"), (0, self._pixels(0.56)))
        self.assertAlmostEqual(10.0, size(self._mesh()))

    def test_every_view_and_a_mirrored_object(self):
        self.box.scale, self.box.rotation_degrees = (-2.0, 1.0, 1.5), (20.0, 30.0, 40.0)
        self.window.refresh_scene()
        for canvas in self.window._canvases.values():
            self.canvas = canvas
            canvas.resize(500, 400)
            for tool, level, what in (("extrude", "face", "extrude"), ("inset", "face", "inset"),
                                      ("chamfer", "edge", "chamfer")):
                with self.subTest(canvas.state.view_type, tool=tool):
                    self.window._leave_view_tools()
                    self._start(tool, level)
                    foot = next(item for item in self.window.drag_tools.handles(canvas) if item[0] == what)
                    matrix = np.array(object_world_matrix(self.window.scene, self.box.id))
                    along = np.array(foot[4]) * 0.2
                    end = project_world_point(canvas.state, 500, 400, tuple(np.array(foot[3]) + along))[0]
                    start = project_world_point(canvas.state, 500, 400, foot[3])[0]
                    move = (end[0] - start[0], end[1] - start[1])
                    if np.hypot(*move) < 6:
                        continue  # it points at the viewer
                    self._drag(foot[1], move, release=False)
                    self.assertAlmostEqual(0.2, self.window.drag_tools.drag["value"], delta=0.03)
                    self.assertEqual((4, 4), matrix.shape)
                    self.window.drag_tools.cancel()
                    canvas.mouseReleaseEvent(self._event("release"))
        self.assertEqual([], self.errors)

    def test_other_tools_and_protected_objects(self):
        window = self.window
        for leave in (window.tool_row.done.click, lambda: window._set_transform_tool("move"),
                      lambda: window.set_edit_level("vertex"), lambda: window.shape_drawing.start("box"),
                      window.tool_row.pulls["extrude"].click):
            window.shape_drawing.stop()
            self._start("extrude")
            self.assertIsNone(window._gizmo_tool())
            leave()
            self.assertIsNone(window.drag_tools.tool)
        self._start("extrude")
        window.scene.protected_components[self.box.id] = "Body"
        self._drag(self._handle("extrude"), (0, -40))
        self.assertEqual(6, len(self._mesh().faces))
        self.assertIn("protected", window.statusBar().currentMessage())

    def test_the_inset_button_takes_touching_polygons(self):
        self.window.set_edit_level("face")
        self.scene.set_component_selection(self.box.id, "face", [1, 2])
        self.window.refresh_scene()
        self.window.inset_amount.setValue(0.2)
        self.window.inset_selected_face()
        self.assertEqual([], self.errors)
        self.assertEqual(12, len(self._mesh().faces))
        self.assertEqual([1, 2], self.window.scene.selected_face_indices)


if __name__ == "__main__":
    unittest.main()
