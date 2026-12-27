# SPDX-License-Identifier: GPL-2.0-or-later
"""Extrude Along Spline: the result, what is refused, and the tool in the window."""

import importlib.util
import math
import unittest

import numpy as np

from nexus_studio.line_models import Outline
from nexus_studio.operations import OperationEngine, OperationError
from nexus_studio.scene import Scene, SceneError
from nexus_studio.spline_extrude import DEFAULTS, divided, extrude_along, places
from nexus_studio.splines import record
from nexus_studio.viewport_render import project_world_point
from tests.standalone import test_part_editing
from tests.standalone.test_modeling_results import closed, volume

HAS_QT = importlib.util.find_spec("PySide6") is not None
TOP = 1


def box():
    scene = Scene()
    made = scene.add_box("Box", (2, 2, 2))
    scene.create_planar_uv_map(made.id, "Map")
    return made.mesh


def line(*points, smooth=False):
    sharp = np.ones(len(points), dtype=bool)
    sharp[1:-1] = not smooth
    return Outline(np.array(points, dtype=float), sharp, False)


def arc(radius=4.0, count=24):
    """A quarter circle that leaves the top of the box upward and ends sideways."""
    turns = np.linspace(0.0, math.pi / 2.0, count)
    return line(*np.column_stack((radius - radius * np.cos(turns), 0 * turns, 1.0 + radius * np.sin(turns))), smooth=True)


def add_line(scene, points, name="Path", closed_line=False):
    """A line of straight pieces: every point brings its two handles."""
    made = scene.add_box(name, (1, 1, 1))
    made.mesh = type(made.mesh)([tuple(map(float, spot)) for spot in points for _handle in range(3)], [])
    made.spline = record(["corner"] * len(points), closed_line)
    return made


class ResultTests(unittest.TestCase):
    def _run(self, path, faces=(TOP,), mesh=None, matrix=np.eye(4), **settings):
        mesh = mesh or box()
        tops, sides, folded = extrude_along(mesh, list(faces), path, matrix, **settings)
        self.assertEqual(tuple(faces), tops)  # they keep their numbers, so they stay selected
        self.assertTrue(closed(mesh))
        self.assertEqual(len(mesh.vertices), len({index for face in mesh.faces for index in face}))
        self.assertEqual(len(mesh.faces), len(mesh.uv_maps["Map"]))
        self.assertEqual(len(mesh.faces) - 6, len(sides))
        return mesh, folded

    def _top(self, mesh, face=TOP):
        return np.array([mesh.vertices[index] for index in mesh.faces[face]])

    def test_a_straight_line_is_the_same_as_extrude(self):
        mesh, _folded = self._run(line((0, 0, 0), (0, 0, 3)), segments=1)
        plain = box()
        plain.extrude_faces([TOP], 3.0)
        np.testing.assert_allclose(sorted(plain.vertices), sorted(mesh.vertices), atol=1e-12)
        self.assertEqual(len(plain.faces), len(mesh.faces))

    def test_a_curve_ends_in_the_right_place_facing_along_it(self):
        mesh, folded = self._run(arc(), segments=12)
        self.assertFalse(folded)
        top = self._top(mesh)
        np.testing.assert_allclose(top.mean(axis=0), (4, 0, 5), atol=1e-9)
        normal = np.cross(top[1] - top[0], top[2] - top[0])
        self.assertGreater(normal[0] / np.linalg.norm(normal), 0.99)
        self.assertAlmostEqual(8.0 + 4.0 * 2.0 * math.pi, volume(mesh.vertices, mesh.faces), delta=0.2)

    def test_the_line_may_lie_elsewhere_and_run_either_way(self):
        here = self._run(arc())[0]
        away = line(*(arc().points + (3.0, -2.0, 0.5)), smooth=True)
        np.testing.assert_allclose(here.vertices, self._run(away)[0].vertices, atol=1e-9)
        np.testing.assert_allclose(here.vertices, self._run(arc().reversed())[0].vertices, atol=1e-9)
        far = line((9, 0, 5), (9, 0, 7), (5, 0, 7))  # drawn off to the side: it starts where the drawing began
        np.testing.assert_allclose(self._top(self._run(far)[0]).mean(axis=0), (-4, 0, 3), atol=1e-9)
        other = self._run(arc(), reverse=True, align=True)[0]
        self.assertFalse(np.allclose(here.vertices, other.vertices))

    def test_sharp_corners_stay_and_keep_their_width(self):
        path = line((0, 0, 1), (0, 0, 4), (6, 0, 4))
        spots = divided(path, 3)
        self.assertIn((0.0, 0.0, 4.0), [tuple(spot) for spot in spots.tolist()])
        self.assertEqual([4, 2], [len(divided(path, count)) for count in (3, 1)])
        mesh, _folded = self._run(path, segments=2)
        self.assertAlmostEqual(8.0 + 4.0 * 9.0, volume(mesh.vertices, mesh.faces))  # the bend is mitered

    def test_taper_and_twist(self):
        up = line((0, 0, 0), (0, 0, 3))
        half = self._run(up, taper=-0.5)[0]
        self.assertAlmostEqual(8.0 + 4.0 * 3.0 * (1.0 + 0.5 + 0.25) / 3.0, volume(half.vertices, half.faces))
        np.testing.assert_allclose(np.ptp(self._top(half), axis=0), (1, 1, 0), atol=1e-12)
        belly = self._run(up, taper_curve=2.0, segments=2)[0]
        self.assertAlmostEqual(1.5, max(vertex[0] for vertex in belly.vertices))
        turned = self._run(up, twist=45.0)[0]
        np.testing.assert_allclose(np.ptp(self._top(turned), axis=0)[:2], (math.sqrt(8),) * 2, atol=1e-9)

    def test_align_starts_straight_out_and_rotation_turns_the_curve(self):
        flat = line((9, 0, 0), (12, 0, 0))
        mesh = self._run(flat, align=True)[0]
        np.testing.assert_allclose(self._top(mesh).mean(axis=0), (0, 0, 4), atol=1e-9)
        path = line((0, 0, 0), (0, 0, 2), (3, 0, 4))
        ends = [self._top(self._run(path, align=True, rotation=turn)[0]).mean(axis=0) for turn in (0.0, 90.0)]
        np.testing.assert_allclose(ends, [(3, 0, 5), (0, 3, 5)], atol=1e-9)

    def test_areas_that_touch_go_together_and_others_by_themselves(self):
        together = self._run(arc(8.0), faces=(TOP, 2), segments=4, align=True)[0]
        self.assertEqual(6 + 6 * 4, len(together.faces))
        apart = self._run(line((0, 0, 0), (0, 0, 2)), faces=(0, TOP), segments=1, align=True)[0]
        self.assertEqual(6 + 8, len(apart.faces))
        self.assertAlmostEqual(8.0 + 16.0, volume(apart.vertices, apart.faces))

    def test_a_point_in_the_middle_of_the_area_moves_along(self):
        mesh = box()
        middle = len(mesh.vertices)
        mesh.vertices.append((0.0, 0.0, 1.0))
        corners = mesh.faces[TOP]
        mesh.faces[TOP] = (corners[0], corners[1], middle)
        mesh.faces.extend((corners[i], corners[(i + 1) % 4], middle) for i in (1, 2, 3))
        mesh.uv_maps, mesh.active_uv_map, mesh.face_smoothing = {}, None, []
        extrude_along(mesh, [TOP, 6, 7, 8], arc(), np.eye(4))
        self.assertTrue(closed(mesh))
        np.testing.assert_allclose(mesh.vertices[middle], (4, 0, 5), atol=1e-9)

    def test_a_stretched_or_mirrored_object_gives_the_same_form_in_the_world(self):
        for size in ((2.0, 1.0, 1.0), (-1.0, 1.0, 1.0)):
            with self.subTest(size):
                matrix = np.diag((*size, 1.0))
                mesh = self._run(arc(), matrix=matrix, segments=12)[0]
                top = self._top(mesh) * size
                np.testing.assert_allclose(top.mean(axis=0), (4, 0, 5), atol=1e-9)
                sides = np.linalg.norm(top - np.roll(top, 1, axis=0), axis=1)
                np.testing.assert_allclose(sorted(sides), sorted((2, 2, 2 * abs(size[0]), 2 * abs(size[0]))), atol=1e-9)

    def test_material_picture_and_smoothing(self):
        mesh = box()
        mesh.face_material_ids, mesh.face_smoothing = list("abcdef"), [1, 2, 4, 8, 16, 32]
        self._run(arc(), mesh=mesh, segments=8)
        self.assertEqual(["b"] * 32, mesh.face_material_ids[6:])
        self.assertEqual([1, 2, 4, 8, 16, 32], mesh.face_smoothing[:6])
        strips = [mesh.face_smoothing[6 + 8 * side:14 + 8 * side] for side in range(4)]
        for index, strip in enumerate(strips):
            self.assertTrue(all(one & two for one, two in zip(strip, strip[1:])))  # round along the line
            self.assertFalse(strip[0] & strips[index - 1][0])  # and hard along its four edges
        uvs = np.array(mesh.uv_maps["Map"][6:])
        self.assertAlmostEqual(8.0, uvs[..., 0].max())  # once around, in meters
        self.assertAlmostEqual(2.0 * math.pi, uvs[..., 1].max(), delta=0.02)
        plain = box()
        plain.face_smoothing = []
        self.assertEqual([], self._run(line((0, 0, 0), (0, 0, 1)), segments=1, mesh=plain)[0].face_smoothing)

    def test_a_bend_that_is_too_tight_is_noticed(self):
        self.assertTrue(self._run(arc(0.5), segments=8)[1])

    def test_refusals_change_nothing(self):
        up = line((0, 0, 0), (0, 0, 3))
        for path, faces, settings, reason in (
                (up, [], {}, "Select one"), (up, [1, 1], {}, "duplicates"), (up, [99], {}, "outside"),
                (up, list(range(6)), {}, "Leave out"), (line((0, 0, 0), (3, 0, 0)), [TOP], {}, "Align to Face"),
                (up, [TOP], {"taper": -1.0}, "thinner"), (up, [TOP], {"taper_curve": -9.0}, "thinner"),
                (up, [TOP], {"segments": 0}, "Segments"), (up, [TOP], {"segments": 201}, "Segments"),
                (up, [TOP], {"twist": math.inf}, "Twist"), (up, [TOP], {"align": 1}, "on or off"),
                (up, [TOP], {"nothing": 1}, "Unknown"),
                (line((0, 0, 0), (0, 0, 3), (0, 0.01, 0)), [TOP], {}, "straight back")):
            with self.subTest(reason=reason, settings=settings):
                mesh = box()
                before = mesh.to_dict()
                with self.assertRaisesRegex(SceneError, reason):
                    extrude_along(mesh, faces, path, np.eye(4), **settings)
                self.assertEqual(before, mesh.to_dict())

    def test_the_squares_sit_on_the_end_and_follow_the_setting(self):
        for name, what, step in (("taper", "along_size", 1e-3), ("twist", "along_angle", 1e-2), ("rotation", "along_turn", 1e-2)):
            settings = {**DEFAULTS, "align": True, "taper": -0.3, "twist": 20.0}
            spots = []
            for value in (settings[name], settings[name] + step):
                found = places(box(), [TOP], arc(), np.eye(4), {**settings, name: value})
                spots.append({key: (np.array(spot), np.array(change)) for key, spot, change in found["handles"]}[what])
            np.testing.assert_allclose((spots[1][0] - spots[0][0]) / step, spots[0][1], atol=1e-3)
        straight = places(box(), [TOP], line((0, 0, 0), (0, 0, 3)), np.eye(4), {**DEFAULTS, "align": True})
        self.assertEqual(["along_size", "along_angle"], [item[0] for item in straight["handles"]])


class SceneTests(unittest.TestCase):
    def setUp(self):
        self.engine = OperationEngine(Scene())
        self.box = self.engine.scene.add_box("Box", (2, 2, 2))
        self.box.position = (5.0, 0.0, 0.0)
        self.path = add_line(self.engine.scene, [(0, 0, 0), (0, 0, 1), (2, 0, 2)])
        self.path.scale = (2.0, 2.0, 2.0)

    def _extrude(self, path, **settings):
        return self.engine.execute("extrude_along_spline", {
            "object_id": self.box.id, "face_indices": [TOP], "path_id": path, **settings})

    def test_the_size_of_the_line_in_the_scene_counts_and_undo_brings_all_back(self):
        before = self.engine.scene.to_dict()
        result = self._extrude(self.path.id, segments=4)
        self.assertEqual(16, len(result.details["side_face_indices"]))
        mesh = self.engine.scene.objects[self.box.id].mesh
        np.testing.assert_allclose(np.mean([mesh.vertices[index] for index in mesh.faces[TOP]], axis=0), (4, 0, 5), atol=1e-9)
        old, new = (next(item for item in scene["objects"] if item["id"] == self.path.id)
                    for scene in (before, self.engine.scene.to_dict()))
        self.assertEqual(old, new)  # the line stays
        self.engine.undo()
        self.assertEqual(before, self.engine.scene.to_dict())

    def test_creased_edges_stay_creased(self):
        self.engine.execute("set_crease", {"object_id": self.box.id, "edges": [[0, 1]], "weight": 1.0})
        self._extrude(self.path.id)
        self.assertEqual([(0, 1, 1.0)], self.engine.scene.objects[self.box.id].mesh.creases)

    def test_only_open_lines_of_one_piece_work(self):
        ring = add_line(self.engine.scene, [(0, 0, 0), (1, 0, 0), (0, 0, 1)], "Ring", True)
        spot = add_line(self.engine.scene, [(0, 0, 0), (0, 0, 0)], "Spot")
        for path, reason in ((self.box.id, "is not a line"), (ring.id, "is closed"), (spot.id, "same spot")):
            with self.assertRaisesRegex(OperationError, reason):
                self._extrude(path)


@unittest.skipUnless(HAS_QT, "PySide6 is optional outside the desktop environment")
class WindowTests(unittest.TestCase):
    _window_tests = test_part_editing.PartEditingWindowTests
    setUpClass = classmethod(_window_tests.setUpClass.__func__)
    tearDown = _window_tests.tearDown
    _drag, _select_top = _window_tests._drag, _window_tests._select_top

    def setUp(self):
        test_part_editing.PartEditingWindowTests.setUp(self)
        self.box.position, self.box.scale = (0.0, 0.0, 0.0), (1.0, 1.0, 1.0)
        self.path = add_line(self.scene, [(-4, 0, 0), (-4, 0, 2), (-3, 0, 3)])
        self.flat = add_line(self.scene, [(3, 0, -2), (6, 0, -2)], "Flat")
        self.scene.set_active(self.box.id)
        self.window.refresh_scene()
        self.tools, self.panel = self.window.drag_tools, self.window.poly_panel.along
        self.canvas.state.distance = 14.0

    def _start(self):
        self._select_top("face")
        self.window.poly_panel.actions["along"][0].click()
        self.assertEqual("along", self.tools.tool)

    def _click(self, spot):
        found = project_world_point(self.canvas.state, 500, 400, spot)[0]
        self._drag(found, (0, 0))

    def _mesh(self):
        return self.window.scene.objects[self.box.id].mesh

    def _handles(self):
        return {item[0]: item[1] for item in self.tools.handles(self.canvas)}

    def test_click_the_line_then_change_the_result_in_one_undo_step(self):
        before = self._mesh().to_dict()
        self._start()
        steps = len(self.window.engine._undo)
        self.assertTrue(self.tools.picking)
        self.assertFalse(self.panel.isHidden())
        self.assertEqual({}, self._handles())
        self._click((-4, 0, 1))
        self.assertEqual([], self.errors)
        self.assertEqual(6 + 32, len(self._mesh().faces))
        self.assertFalse(self.tools.picking)
        self.assertEqual({"along_size", "along_angle"}, set(self._handles()))
        self.panel.fields["segments"].setValue(4)
        self.assertEqual(6 + 16, len(self._mesh().faces))
        self.panel.fields["taper"].setValue(-0.5)
        self.panel.boxes["align"].setChecked(True)
        self.assertTrue(self.panel.fields["rotation"].isEnabled())
        self.panel.fields["rotation"].setValue(90.0)
        self.assertIn("along_turn", self._handles())
        self.assertEqual(steps + 1, len(self.window.engine._undo))
        self.assertEqual([TOP], self.window.scene.selected_face_indices)
        self.window.undo()
        self.assertEqual(before, self._mesh().to_dict())
        self.assertTrue(self.tools.picking)  # it asks for a line again
        self.assertEqual([], self.errors)

    def test_dragging_a_square_previews_and_escape_puts_it_back(self):
        self._start()
        self._click((-4, 0, 1))
        steps, made = len(self.window.engine._undo), self._mesh()
        spot = self._handles()["along_size"]
        middle = project_world_point(self.canvas.state, 500, 400, self.tools.along.middle())[0]
        inward = [(middle[i] - spot[i]) * 0.5 for i in range(2)]
        self._drag(spot, inward, release=False)
        self.assertRegex(self.tools.readout(), r"Taper -0\.[3-7]")
        self.assertIsNot(made, self._mesh())
        self.assertEqual(steps, len(self.window.engine._undo))
        self.assertTrue(self.tools.cancel())
        self.assertIs(made, self._mesh())
        self._drag(spot, inward)
        self.assertLess(self.tools.along.settings["taper"], -0.3)
        self.assertEqual(self.tools.along.settings["taper"], self.panel.fields["taper"].value())
        self.assertEqual(steps, len(self.window.engine._undo))
        self._drag(self._handles()["along_angle"], (25, 25))
        self.assertNotEqual(0.0, self.tools.along.settings["twist"])
        self.assertEqual([], self.errors)

    def test_a_line_that_does_not_lead_out_is_aligned_and_another_line_replaces_it(self):
        self._start()
        self._click((4.5, 0, -2))
        self.assertTrue(self.panel.boxes["align"].isChecked())
        self.assertAlmostEqual(4.0, max(vertex[2] for vertex in self._mesh().vertices))
        steps = len(self.window.engine._undo)
        self._click((-4, 0, 1))
        self.assertEqual((steps, 38), (len(self.window.engine._undo), len(self._mesh().faces)))
        self.assertEqual(self.path.id, self.tools.along.last["path"])

    def test_a_refused_value_keeps_the_result(self):
        self._start()
        self._click((-4, 0, 1))
        before = self._mesh().to_dict()
        self.panel.fields["taper_curve"].setValue(-10.0)
        self.assertRegex(self.errors.pop(), "thinner")
        self.assertEqual(before, self._mesh().to_dict())
        self.assertEqual(0.0, self.panel.fields["taper_curve"].value())
        self.panel.fields["segments"].setValue(3)  # and it can still be changed
        self.assertEqual(6 + 12, len(self._mesh().faces))

    def test_clicks_that_are_no_line(self):
        self._start()
        self._click((0, 0, 0))  # the model: other polygons
        self.assertNotEqual([TOP], self.window.scene.selected_face_indices)
        self.assertTrue(self.tools.picking)
        self.window.scene.set_component_selection(self.box.id, "face", [])
        self.window.refresh_scene()
        if self.tools.tool == "along":
            self._click((-4, 0, 1))
            self.assertRegex(self.errors.pop(), "Select the polygons first")
        self.assertEqual(6, len(self._mesh().faces))

    def test_the_tool_ends_and_a_new_start_forgets_the_old_settings(self):
        self._start()
        self._click((-4, 0, 1))
        self.panel.fields["segments"].setValue(5)
        self.panel.fields["taper"].setValue(-0.5)
        self.window.tool_row.done.click()
        self.assertIsNone(self.tools.tool)
        self.assertFalse(self.tools.picking)
        self.assertTrue(self.panel.isHidden())
        self.assertEqual(6 + 20, len(self._mesh().faces))  # it stays
        self.window.poly_panel.actions["along"][0].click()
        self.assertEqual((5, 0.0), (self.tools.along.settings["segments"], self.tools.along.settings["taper"]))
        self.assertTrue(self.tools.picking)

    def test_the_row_above_the_views_has_the_main_settings(self):
        row = self.window.tool_row

        def shown():
            return {index for index in range(row.layout().count())
                    if row.layout().itemAt(index).widget() is not None and not row.layout().itemAt(index).widget().isHidden()}

        self._select_top("face")
        before = shown()
        self._start()
        self.assertTrue(row.along_pick.isChecked())
        self.assertTrue(row.pulls["extrude"].isHidden())
        self._click((-4, 0, 1))
        self.assertFalse(row.along_pick.isChecked())
        row.along["segments"].setValue(3)
        row.along["taper"].setValue(-0.25)
        row.along["twist"].setValue(30.0)
        row.along_align.setChecked(True)
        settings = self.tools.along.settings
        self.assertEqual((3, -0.25, 30.0, True), tuple(settings[name] for name in ("segments", "taper", "twist", "align")))
        self.assertEqual(-0.25, self.panel.fields["taper"].value())
        self.panel.fields["taper"].setValue(0.5)
        self.assertEqual(0.5, row.along["taper"].value())
        self.assertLessEqual(row.minimumSizeHint().width(), row.fontMetrics().horizontalAdvance("n" * 130))
        row.along_pick.click()  # another line instead
        self.assertTrue(self.tools.picking)
        self.assertEqual({}, self._handles())
        row.along_pick.click()
        self.assertEqual(3, len(self._handles()))
        row.done.click()
        self.assertEqual(before, shown())
        self.assertEqual([], self.errors)

    def test_repeat_last_and_the_menu(self):
        from PySide6.QtWidgets import QMenu
        self._start()
        self._click((-4, 0, 1))
        self.window.tool_row.done.click()
        self.window.poly_tools.repeat()
        self.assertEqual([], self.errors)
        self.assertEqual(6 + 64, len(self._mesh().faces))
        menu = QMenu()
        self.window.part_tools.fill_menu(menu)
        self.assertIn("Extrude Along Spline", [action.text() for action in menu.actions()])

    def test_a_model_on_a_skeleton_or_protected_is_left_alone(self):
        self._start()
        self.window.scene.protected_components[self.box.id] = "Kept"
        self._click((-4, 0, 1))
        self.assertRegex(self.errors.pop(), "protected")
        self.assertEqual(6, len(self._mesh().faces))


if __name__ == "__main__":
    unittest.main()
