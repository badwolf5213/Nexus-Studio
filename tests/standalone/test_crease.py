# SPDX-License-Identifier: GPL-2.0-or-later
"""Crease: edges that stay sharp under Subdivision, and their controls in the window."""

import json
import unittest

import numpy as np

from nexus_studio.creases import real_creases
from nexus_studio.gpu_viewport import MeshDisplayCache
from nexus_studio.operations import OperationEngine, OperationError
from nexus_studio.scene import Scene, SceneError
from tests.standalone import test_line_models
from tests.standalone.test_line_models import HAS_QT, closed, size


class CreaseTests(unittest.TestCase):
    _tests = test_line_models.LineModelTests
    scene, _run = _tests.scene, _tests._run

    def setUp(self):
        self.engine = OperationEngine(Scene())
        self.item = self._run("create_shape", kind="box", name="Box", settings={
            "width": 2.0, "depth": 2.0, "height": 2.0}).created_object_ids[0]

    @property
    def obj(self):
        return self.scene.objects[self.item]

    def _top(self):
        points = self.obj.mesh.vertices
        high = max(point[2] for point in points)
        return sorted(edge for edge in self.obj.mesh.edges if all(points[index][2] == high for index in edge))

    def _crease(self, edges, weight=1.0):
        return self._run("set_crease", object_id=self.item, edges=[list(edge) for edge in edges], weight=weight)

    def _rounded(self, levels=2):
        return self.obj.mesh.evaluated([{"type": "subdivision", "enabled": True, "parameters": {"levels": levels}}])

    def _modify(self, *items):
        """The mesh after some modifiers and then Subdivision."""
        return self.obj.mesh.evaluated([{"type": kind, "enabled": True, "parameters": values} for kind, values in items])

    def test_a_box_with_every_edge_creased_stays_a_box(self):
        round_box = size(self._rounded())
        self._crease(self.obj.mesh.edges)
        made = self._rounded()
        self.assertAlmostEqual(8.0, size(made))
        self.assertLess(round_box, 6.0)
        self.assertEqual(3, len(set(made.face_smoothing)))  # its sides look flat; opposite ones may share a group
        self.assertEqual(12 * 4, len(made.creases))

    def test_the_rim_stays_and_the_rest_is_round(self):
        self._crease(self._top())
        points = np.array(self._rounded(3).vertices)
        top = points[np.isclose(points[:, 2], points[:, 2].max())]
        self.assertAlmostEqual(np.array(self.obj.mesh.vertices)[:, 2].max(), top[0, 2])
        self.assertGreater(len(top), 9)
        self.assertGreater(points[:, 2].min(), np.array(self.obj.mesh.vertices)[:, 2].min() + 0.1)

    def test_more_crease_is_sharper_without_jumps(self):
        plain, sizes = self._rounded(), []
        for step in range(0, 101, 5):
            self._crease(self.obj.mesh.edges, step / 100.0)
            sizes.append(size(self._rounded()))
        self.assertAlmostEqual(size(plain), sizes[0])
        steps = np.diff(sizes)
        self.assertTrue((steps > 0.0).all())
        self.assertLess(steps.max(), 0.5)
        self.assertEqual({1}, set(plain.face_smoothing))
        self._crease(self.obj.mesh.edges, 0.0)
        self.assertEqual([], self.obj.mesh.creases)
        self.assertEqual((plain.vertices, plain.faces), (self._rounded().vertices, self._rounded().faces))

    def test_one_creased_edge_and_an_open_border(self):
        self._crease(self._top()[:1])
        self.assertTrue(closed(self._rounded()))
        self._run("delete_mesh_faces", object_id=self.item, face_indices=[0])
        border = self._rounded()
        self._crease(sorted(self.obj.mesh.edges)[:3], 0.4)
        self.assertEqual(len(border.vertices), len(self._rounded().vertices))

    def test_creases_survive_edits_undo_and_saving(self):
        top = self._top()
        self._crease(top, 0.6)
        places = lambda: {tuple(sorted(self.obj.mesh.vertices[index] for index in edge)) for edge in real_creases(self.obj.mesh)}
        before = places()
        again = Scene.from_dict(json.loads(json.dumps(self.scene.to_dict())))
        self.assertEqual(self.obj.mesh.creases, again.objects[self.item].mesh.creases)
        self._run("delete_mesh_faces", object_id=self.item, face_indices=[
            next(index for index, face in enumerate(self.obj.mesh.faces) if all(self.obj.mesh.vertices[i][2] < 0.5 for i in face))])
        self.assertEqual(before, places())
        self.engine.undo()
        self.assertEqual(before, places())
        self.engine.undo()
        self.assertEqual([], self.obj.mesh.creases)
        self._crease(top)
        self._crease(top[:1], 0.0)
        self.assertEqual(3, len(real_creases(self.obj.mesh)))

    def test_a_cut_edge_is_creased_on_both_sides(self):
        self._crease(self._top())
        edges = [list(edge) for edge in self._top()]
        self._run("subdivide_edges", object_id=self.item, edges=edges[:1], segments=2)
        self.assertEqual(5, len(real_creases(self.obj.mesh)))

    def test_they_pass_through_other_modifiers(self):
        self.obj.mesh.vertices = [(x, y, z + 3.0) for x, y, z in self.obj.mesh.vertices]  # clear of its mirror image
        self._crease(self._top(), 0.7)
        rounding = ("subdivision", {"levels": 1})
        for kind, values, count in (
                ("shell", {"thickness": 0.1}, 8), ("mirror", {"axis": "Z", "merge_distance": 0.0001}, 8),
                ("symmetry", self._defaults("symmetry", axis="X", center=[0.0, 0.0, 0.0]), 6),
                ("slice", self._defaults("slice", axis="X", center=[0.0, 0.0, 0.0]), 6),
                ("twist", self._defaults("twist", angle=20.0), 4)):
            with self.subTest(kind):
                made = self._modify((kind, values))
                self.assertEqual({0.7}, set(real_creases(made).values()))
                self.assertEqual(count, len(real_creases(made)))
                self.assertEqual(2 * count, len(self._modify((kind, values), rounding).creases))

    def _defaults(self, kind, **values):
        from nexus_studio.scene import _MODIFIER_DEFAULTS
        return {**_MODIFIER_DEFAULTS[kind], **values}

    def test_collapse_keeps_the_new_edges_creased(self):
        self._crease(self._top())
        self.scene.set_object_modifiers(self.item, [{"id": "11111111-1111-4111-8111-111111111111", "name": "Subdivision",
                                                     "type": "subdivision", "enabled": True, "parameters": {"levels": 1}}])
        self._run("convert_to_editable_poly", object_id=self.item)
        self.assertEqual(8, len(real_creases(self.obj.mesh)))
        self.assertEqual([], self.obj.modifiers)

    def test_the_view_is_drawn_again(self):
        cache = MeshDisplayCache()
        self.obj.modifiers = [{"id": "x", "name": "S", "type": "subdivision", "enabled": True, "parameters": {"levels": 1}}]
        before = cache.evaluated(self.obj)
        self.assertIs(before, cache.evaluated(self.obj))
        from nexus_studio.creases import set_creases
        set_creases(self.scene, self.item, self._top(), 0.5)
        self.assertNotEqual(before.vertices, cache.evaluated(self.obj).vertices)

    def test_select_creased_and_wrong_requests(self):
        self._crease(self._top())
        self._run("select_creased_edges", object_id=self.item)
        self.assertEqual(("edge", self._top()), (self.scene.selection_mode, sorted(self.scene.selected_edges)))
        for edges, weight in (([], 1.0), ([[0, 99]], 1.0), (self._top(), 1.5), (self._top(), -0.1), (self._top(), "x"), (5, 1.0)):
            with self.subTest(edges=edges, weight=weight), self.assertRaises(OperationError):
                self._run("set_crease", object_id=self.item, edges=edges, weight=weight)
        for wrong in ([[0, 1]], [[1, 0, 0.5]], [[0, 1, 0.0]], [[0, 1, 2.0]], [[0, 1, True]], 4):
            data = self.obj.mesh.to_dict()
            data["creases"] = wrong
            with self.subTest(wrong), self.assertRaises(SceneError):
                type(self.obj.mesh).from_dict(data)


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class CreaseWindowTests(unittest.TestCase):
    _tests = test_line_models.LineModelWindowTests
    setUpClass = classmethod(_tests.setUpClass.__func__)
    setUp, tearDown, _view, _paint = _tests.setUp, _tests.tearDown, _tests._view, _tests._paint

    def _edges(self, count=2):
        self.scene.set_object_selection([self.box.id], self.box.id)
        self.window.set_edit_level("edge")
        chosen = sorted(self.scene.objects[self.box.id].mesh.edges)[:count]
        self.scene.set_component_selection(self.box.id, "edge", chosen)
        self.window.refresh_scene()
        return chosen

    def test_the_slider_and_the_number(self):
        chosen, row = self._edges(), self.window.poly_panel.crease
        weights = lambda: real_creases(self.scene.objects[self.box.id].mesh)
        self.assertFalse(row.isHidden())
        steps = len(self.window.engine._undo)
        row.number.setValue(40)
        self.assertEqual({edge: 0.4 for edge in chosen}, weights())
        self.assertEqual((40, steps + 1), (row.slider.value(), len(self.window.engine._undo)))
        row.slider.setSliderDown(True)
        for value in (50, 70, 90):
            row.slider.setValue(value)
            row.slider.sliderMoved.emit(value)
        self.assertEqual((90, {0.4}), (row.number.value(), set(weights().values())))
        row.slider.setSliderDown(False)
        self.assertEqual({0.9}, set(weights().values()))
        self.assertEqual(steps + 2, len(self.window.engine._undo))
        self._paint()
        self.scene.set_component_selection(self.box.id, "edge", [])
        self.window.refresh_scene()
        self.assertFalse(row.number.isEnabled())
        row.select.click()
        self.assertEqual(chosen, sorted(self.scene.selected_edges))
        self.assertEqual(90, row.number.value())
        self.window.engine.undo()
        self.window.set_edit_level("vertex")
        self.assertTrue(row.isHidden())
        self.assertEqual([], self.errors)

    def test_the_right_click_menu(self):
        from PySide6.QtWidgets import QMenu
        self._edges()
        menu = QMenu()
        self.window.part_tools.fill_menu(menu)
        actions = {action.text(): action for action in menu.actions()}
        actions["Crease"].trigger()
        mesh = lambda: self.scene.objects[self.box.id].mesh
        self.assertEqual([1.0, 1.0], [weight for *_edge, weight in mesh().creases])
        self.assertIn("Subdivision", self.window.statusBar().currentMessage())
        self.window.modifier_type.setCurrentIndex(self.window.modifier_type.findData("subdivision"))
        self.window.add_modifier()
        self._edges()
        self.assertTrue(self.window.crease_tools.set(50))
        self.assertIn("Click Object", self.window.statusBar().currentMessage())
        actions["Remove Crease"].trigger()
        self.assertEqual([], mesh().creases)
        self.assertIn("Creased", [action.text() for action in actions["Select"].menu().actions()])
        self.assertEqual([], self.errors)


if __name__ == "__main__":
    unittest.main()
