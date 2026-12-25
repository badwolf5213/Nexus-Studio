# SPDX-License-Identifier: GPL-2.0-or-later
"""Constraints: moved points stay on their edges, on their polygons or on their normal."""

import unittest

import numpy as np

from nexus_studio.constraints import Constraint
from nexus_studio.poly_tools import connect_edges, edge_loop, edge_ring
from nexus_studio.scene import Scene
from tests.standalone.test_poly_tools import HAS_QT, block, grid, size, test_part_editing


def moved(mesh, kind, picked, offset):
    points = np.array(mesh.vertices)
    rule = Constraint(kind, points, mesh.faces, np.array(picked), picked)
    return rule.apply(points[picked] + np.array(offset))


class ConstraintTests(unittest.TestCase):
    def test_points_slide_along_the_edge_that_fits_best(self):
        mesh = grid()
        np.testing.assert_allclose(moved(mesh, "edge", [14], (0.4, 0.1, 5.0)), [(2.4, 2.0, 0.0)])
        np.testing.assert_allclose(moved(mesh, "edge", [14], (-0.1, 0.3, 0.0)), [(2.0, 2.3, 0.0)])
        np.testing.assert_allclose(moved(mesh, "edge", [14], (7.0, 0.0, 0.0)), [(2.99, 2.0, 0.0)])  # stops before the next
        np.testing.assert_allclose(moved(mesh, "edge", [0], (-1.0, -1.0, 0.0)), [(0.0, 0.0, 0.0)])

    def test_a_row_slides_sideways_and_keeps_the_form(self):
        mesh = block(1)
        for index, (x, y, z) in enumerate(mesh.vertices):  # narrower at the top
            if z > 0.0 and z == max(point[2] for point in mesh.vertices):
                mesh.vertices[index] = (x * 0.5, y * 0.5, z)
        before = size(mesh)
        upright = next(edge for edge in sorted(mesh.edges) if mesh.vertices[edge[0]][2] != mesh.vertices[edge[1]][2])
        row = connect_edges(mesh, edge_ring(mesh, [upright]))
        picked = sorted({item for edge in edge_loop(mesh, row[:1]) for item in edge})
        self.assertEqual(4, len(picked))
        for index, place in zip(picked, moved(mesh, "edge", picked, (0.0, 0.0, 0.5)).tolist()):
            mesh.vertices[index] = tuple(place)
        self.assertEqual(1, len({round(mesh.vertices[index][2], 9) for index in picked}))
        self.assertAlmostEqual(before, size(mesh))

    def test_points_stay_on_the_polygons_around_them(self):
        mesh = grid()
        np.testing.assert_allclose(moved(mesh, "face", [14], (0.4, 0.3, 2.0)), [(2.4, 2.3, 0.0)], atol=1e-12)
        place = moved(mesh, "face", [14], (9.0, 0.2, 0.0))[0]
        self.assertAlmostEqual(2.99, place[0])
        box = block(3)
        corner = next(index for index, point in enumerate(box.vertices) if point == max(box.vertices, key=sum))
        rng = np.random.default_rng(3)
        for offset in rng.normal(size=(200, 3)):
            place = moved(box, "face", [corner], offset)[0]
            away = np.abs(place - np.mean(box.vertices, axis=0))
            self.assertAlmostEqual(1.0, away.max())  # still on the outside of the box

    def test_normal(self):
        mesh = grid()
        np.testing.assert_allclose(moved(mesh, "normal", [14], (0.4, 0.3, 2.0)), [(2.0, 2.0, 2.0)], atol=1e-12)
        scene = Scene()
        ball = scene.add_sphere("Ball", 1.0).mesh
        picked = list(range(len(ball.vertices)))
        places = moved(ball, "normal", picked, np.array(ball.vertices) * 0.2)
        np.testing.assert_allclose(np.linalg.norm(places, axis=1), 1.2, atol=0.01)

    def test_loose_points_and_flat_polygons(self):
        mesh = grid()
        mesh.vertices.append((9.0, 9.0, 9.0))
        for kind in ("edge", "face", "normal"):
            np.testing.assert_allclose(moved(mesh, kind, [36], (1.0, 1.0, 1.0)), [(9.0, 9.0, 9.0)])
        mesh.vertices[15] = mesh.vertices[14]
        for kind in ("edge", "face", "normal"):
            self.assertTrue(np.isfinite(moved(mesh, kind, [14, 15], (0.3, 0.2, 0.1))).all())


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class ConstraintWindowTests(unittest.TestCase):
    _tests = test_part_editing.PartEditingWindowTests
    setUpClass = classmethod(_tests.setUpClass.__func__)
    setUp, tearDown, _drag, _select_top = _tests.setUp, _tests.tearDown, _tests._drag, _tests._select_top

    def test_dragging_with_and_without(self):
        window, row = self.window, self.window.tool_row
        window.set_edit_level("vertex")
        top = [index for index, point in enumerate(self.box.mesh.vertices) if point[2] == self.top]
        window.scene.set_component_selection(self.box.id, "vertex", top[:1])
        window.transform_tool.setCurrentIndex(window.transform_tool.findData("move"))
        window.refresh_scene()
        self.assertEqual("Constraints", row.constraints.text())
        action = next(made for made in row.constraints.menu().actions() if made.text() == "Edge")
        action.trigger()
        self.assertEqual("Constraint: Edge", row.constraints.text())
        self.assertEqual("edge", window.poly_panel.constraint.currentData())
        before = list(self.box.mesh.vertices)
        center = window._transform_gizmo(self.canvas)[0]
        self._drag((center[0], center[1]), (-20, 30))
        self.assertEqual([], self.errors)
        now = window.scene.objects[self.box.id].mesh.vertices
        change = np.abs(np.subtract(now[top[0]], before[top[0]]))
        self.assertEqual(1, int((change > 1e-9).sum()))  # along one edge only
        for kind in ("edge", "face", "normal"):
            window.poly_tools.constrain(kind)
            self.assertLessEqual(row.minimumSizeHint().width(), row.fontMetrics().horizontalAdvance("n" * 130))
        window.undo()
        self.assertEqual(before, list(window.scene.objects[self.box.id].mesh.vertices))
        window.set_edit_level("face")
        self.assertFalse(row.constraints.isHidden())
        self.assertLessEqual(row.minimumSizeHint().width(), row.fontMetrics().horizontalAdvance("n" * 130))
        window.set_edit_level("edge")
        self.assertLessEqual(row.minimumSizeHint().width(), row.fontMetrics().horizontalAdvance("n" * 130))
        window.set_edit_level("face")
        window.poly_tools.constrain("none")
        self.assertTrue(row.constraints.isHidden())


if __name__ == "__main__":
    unittest.main()
