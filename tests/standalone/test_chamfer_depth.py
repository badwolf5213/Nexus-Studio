# SPDX-License-Identifier: GPL-2.0-or-later
"""How round a chamfer is, changing it afterwards, and Repeat Last."""

import unittest

import numpy as np

from nexus_studio.live_mesh import _triangulate_face
from nexus_studio.mesh_ops import _without_returns, bevel_selected_edges
from nexus_studio.scene import Scene, SceneError
from tests.standalone import test_drag_tools
from tests.standalone.test_modeling_results import closed
from tests.standalone.test_poly_tools import HAS_QT, block, size


class DepthTests(unittest.TestCase):
    def _made(self, depth, segments=4, every=False, width=0.4):
        mesh = block(1)
        edges = sorted(mesh.edges) if every else sorted(mesh.edges)[:1]
        bevel_selected_edges(mesh, edges, width, segments, depth)
        mesh.validate()
        self.assertTrue(closed(mesh))
        return mesh

    def test_from_hollow_to_sharp(self):
        sizes = [size(self._made(depth)) for depth in (-1.0, -0.5, 0.0, 0.5, 1.0)]
        self.assertEqual(sorted(sizes), sizes)
        self.assertAlmostEqual(8.0 - 0.4 * 0.4, sizes[2])  # half of a square rod of 0.4 x 0.4 x 2
        self.assertAlmostEqual(8.0, sizes[4])
        self.assertAlmostEqual(8.0 - 2 * 0.4 * 0.4, sizes[0])

    def test_all_edges_of_a_box(self):
        for segments in (1, 2, 3, 4, 7):
            for depth in (-1.0, -0.4, 0.0, 0.3, 0.5, 0.8, 1.0):
                with self.subTest(segments=segments, depth=depth):
                    mesh = self._made(depth, segments, True)
                    if depth == 1.0 and segments % 2 == 0:
                        self.assertAlmostEqual(8.0, size(mesh))
                        spots = {tuple(np.round(point, 9)) for point in mesh.vertices}
                        self.assertEqual(len(spots), len(mesh.vertices))  # nothing lies on top of itself

    def test_the_usual_depth_is_what_it_always_was(self):
        one, two = block(1), self._made(0.5, 5, True)
        bevel_selected_edges(one, sorted(one.edges), 0.4, 5)
        self.assertEqual(one.to_dict(), two.to_dict())

    def test_every_piece_faces_outward(self):
        for segments in (2, 3, 4, 7):
            for depth in (-0.5, -0.2, 0.0, 0.5, 0.8, 0.95, 1.0):
                mesh = self._made(depth, segments, True, 0.5)
                points = np.array(mesh.vertices)
                middle = points.mean(axis=0)
                for index, face in enumerate(mesh.faces):
                    for triangle in _triangulate_face(mesh, face, index):
                        a, b, c = points[list(triangle)]
                        normal = np.cross(b - a, c - a)
                        self.assertGreater(np.linalg.norm(normal), 1e-9)
                        self.assertGreater(normal @ ((a + b + c) / 3.0 - middle), 0.0, (segments, depth))
        with self.assertRaises(SceneError):
            self._made(-1.0, 4, True, 0.7)  # the hollows would cross

    def test_a_cylinder_and_an_open_border(self):
        scene = Scene()
        for depth in (-0.7, 0.0, 0.9, 1.0):
            tube = scene.add_cylinder("Tube", 1.0, 2.0).mesh
            top = max(point[2] for point in tube.vertices)
            rim = [edge for edge in sorted(tube.edges) if all(tube.vertices[item][2] == top for item in edge)]
            bevel_selected_edges(tube, rim, 0.2, 4, depth)
            self.assertTrue(closed(tube))
            opened = block(1)
            opened.faces.pop()
            for maps in opened.uv_maps.values():
                maps.pop()
            if opened.face_smoothing:
                opened.face_smoothing.pop()
            inner = [edge for edge in sorted(opened.edges)
                     if sum(set(edge) <= set(face) for face in opened.faces) == 2]
            bevel_selected_edges(opened, inner, 0.3, 4, depth)
            opened.validate()

    def test_refusals_and_rings(self):
        for depth in (1.5, -2.0, float("nan")):
            with self.assertRaises(SceneError):
                self._made(depth)
        self.assertLess(len(_without_returns([1, 9, 2, 9, 3, 9])), 3)
        self.assertEqual([4, 5, 6], sorted(_without_returns([1, 4, 5, 2, 5, 6, 3, 6, 4])))


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class ChamferWindowTests(unittest.TestCase):
    _tests = test_drag_tools.DragToolWindowTests
    setUpClass = classmethod(_tests.setUpClass.__func__)
    setUp, tearDown = _tests.setUp, _tests.tearDown
    for _name in ("_drag", "_event", "_select_top", "_start", "_handle", "_mesh", "_pixels"):
        if hasattr(_tests, _name):
            locals()[_name] = _tests.__dict__.get(_name) or getattr(_tests, _name)

    def test_segments_and_depth_change_the_newest_chamfer(self):
        window, row = self.window, self.window.tool_row
        self._start("chamfer", "edge")
        self.assertTrue(row.depth.isHidden())  # one flat cut has no depth
        steps = len(window.engine._undo)
        self._drag(self._handle("chamfer"), (0, 30))
        flat = size(self._mesh())
        row.segments.setValue(4)
        self.assertFalse(row.depth.isHidden())
        self.assertEqual(6 + 4 * 4, len(self._mesh().faces))
        self.assertGreater(size(self._mesh()), flat)
        row.depth.setValue(100)
        self.assertAlmostEqual(8.0, size(self._mesh()))
        row.depth.setValue(0)
        self.assertAlmostEqual(flat, size(self._mesh()))
        self.assertEqual(steps + 1, len(window.engine._undo))
        self.assertLessEqual(row.minimumSizeHint().width(), row.fontMetrics().horizontalAdvance("n" * 130))
        window.undo()
        self.assertEqual(6, len(self._mesh().faces))
        row.depth.setValue(50)  # only for the next one now
        self.assertEqual(6, len(self._mesh().faces))
        self.assertEqual([], self.errors)

    def test_repeat_last(self):
        from PySide6.QtWidgets import QMenu
        window, tools = self.window, self.window.poly_tools
        tidy = window.tool_row.tidy.menu().actions()[0].defaultWidget()
        self._start("extrude")
        self.assertFalse(tidy.repeat.isEnabled())
        self._drag(self._handle("extrude"), (0, self._pixels(0.5)))
        once = size(self._mesh())
        self.assertAlmostEqual(8.0 + 4.0 * 0.5, once, delta=0.2)
        tidy.refresh()
        self.assertEqual(("Repeat Last: Extrude", True), (tidy.repeat.text(), tidy.repeat.isEnabled()))
        tidy.repeat.click()
        self.assertAlmostEqual(2 * once - 8.0, size(self._mesh()))
        menu = QMenu()
        window.part_tools.fill_menu(menu)
        self.assertEqual("Repeat Last: Extrude", menu.actions()[0].text())
        window._view_keys[";"].activated.emit()
        self.assertAlmostEqual(3 * once - 16.0, size(self._mesh()))
        self.assertEqual([], self.errors)
        window.set_edit_level("edge")
        window.scene.set_component_selection(self.box.id, "edge", [sorted(self._mesh().edges)[0]])
        tools.repeat()
        self.assertIn("works on polygons", self.errors.pop())
        window._run("remove_selection", {"object_id": self.box.id, "mode": "edge", "keep_points": True,
                                         "indices": [sorted(self._mesh().edges)[0]]})
        window.set_edit_level("vertex")
        window.scene.set_component_selection(self.box.id, "vertex", [6])
        points = len(self._mesh().vertices)
        tools.repeat()
        self.assertEqual(([], points - 1), (self.errors, len(self._mesh().vertices)))
        for how in ("make_planar", "relax"):
            window.scene.set_component_selection(self.box.id, "vertex", [0, 1, 2, 4])
            getattr(tools, how)()
            window.scene.set_component_selection(self.box.id, "vertex", [0, 1, 2, 5])
            tools.repeat()
        self.assertEqual([], self.errors)


if __name__ == "__main__":
    unittest.main()
