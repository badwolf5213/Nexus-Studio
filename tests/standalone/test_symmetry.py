# SPDX-License-Identifier: GPL-2.0-or-later
"""Mirror and Symmetry: what they make, and their buttons and handles in the window."""

import json
from pathlib import Path
import random
import tempfile
import unittest
import uuid

import numpy as np

from nexus_studio.gpu_viewport import MeshDisplayCache, build_mesh_geometry
from nexus_studio.live_mesh import build_snapshot
from nexus_studio.obj_io import export_obj
from nexus_studio.operations import OperationEngine, OperationError
from nexus_studio.scene import MeshData, Scene, SceneError
from nexus_studio.symmetry import DEFAULTS, find, heights, moved, other_half, other_lines, symmetrical
from nexus_studio.viewport import ViewportState
from nexus_studio.viewport_render import object_world_matrix, project_scene
from tests.standalone import test_line_models
from tests.standalone.test_line_models import HAS_QT, closed, size


def settings(**values):
    return {**DEFAULTS["symmetry"], **values}


def same_points(one, two, places=7):
    def spots(points):
        return sorted(tuple(round(float(part), places) + 0.0 for part in point) for point in points)
    return spots(one) == spots(two)


class SymmetryTests(unittest.TestCase):
    _tests = test_line_models.LineModelTests
    scene, _run, _line, _shape, _world = _tests.scene, _tests._run, _tests._line, _tests._shape, _tests._world

    def setUp(self):
        self.engine = OperationEngine(Scene())

    def _box(self, x=0.0, width=2.0, segments=1):
        item = self._run("create_shape", kind="box", name="Box", settings={
            "width": width, "depth": 1.0, "height": 1.0, "width_segments": segments}).created_object_ids[0]
        mesh = self.scene.objects[item].mesh
        mesh.vertices = [(a + x, b, c) for a, b, c in mesh.vertices]
        return item

    def _symmetry(self, item, **values):
        self._run("symmetry_object", object_id=item, **values)
        return self.scene.objects[item].shown_mesh()

    def _values(self, item):
        return find(self.scene.objects[item])["parameters"]

    def _mirrored_well(self, mesh, axis=0, at=0.0):
        points = np.array(mesh.vertices)
        other = points.copy()
        other[:, axis] = 2.0 * at - other[:, axis]
        self.assertTrue(same_points(points, other))

    def test_a_cut_box_stays_closed_and_keeps_its_size(self):
        item = self._box(x=0.4)  # from -0.6 to 1.4
        mesh = self._symmetry(item)
        self.assertTrue(closed(mesh))
        self.assertAlmostEqual(2.8, size(mesh), places=9)
        self._mirrored_well(mesh)
        mesh = self._symmetry(item, flip=True)
        self.assertTrue(closed(mesh))
        self.assertAlmostEqual(1.2, size(mesh), places=9)

    def test_half_a_model_keeps_its_own_side_and_loses_the_inner_wall(self):
        for x, flip in ((1.0, False), (-1.0, True)):
            item = self._box(x=x)
            mesh = self._symmetry(item)
            self.assertEqual(flip, self._values(item)["flip"])
            self.assertTrue(closed(mesh))
            self.assertAlmostEqual(4.0, size(mesh), places=9)
            self.assertEqual((12, 10), (len(mesh.vertices), len(mesh.faces)))
            mesh = self._symmetry(item, weld=False)  # two separate boxes, each with its wall
            self.assertEqual((16, 12), (len(mesh.vertices), len(mesh.faces)))

    def test_every_axis_and_the_place_of_the_mirror(self):
        for index, axis in enumerate("XYZ"):
            for align, at in (("min", 0), ("center", 1), ("max", 2)):
                item = self._box()
                points = np.array(self.scene.objects[item].mesh.vertices)
                low, high = points[:, index].min(), points[:, index].max()
                mesh = self._symmetry(item, axis=axis, align=align)
                place = (low, (low + high) / 2, high)[at]
                self._mirrored_well(mesh, index, place)
                self.assertTrue(closed(mesh))
                self.assertAlmostEqual(2.0 if at == 1 else 4.0, size(mesh), places=9)

    def test_random_models_cut_anywhere_stay_closed(self):
        dice = random.Random(3)
        for _again in range(60):
            item = self._run("create_shape", kind="sphere", name="Ball", settings={"radius": 1.0}).created_object_ids[0]
            mesh = self.scene.objects[item].mesh
            mesh.vertices = [tuple(part * dice.uniform(0.9, 1.1) for part in point) for point in mesh.vertices]
            way, _r = np.linalg.qr(np.array([[dice.gauss(0, 1) for _i in range(3)] for _j in range(3)]))
            values = settings(turn=way.tolist(), axis=dice.choice("XYZ"), flip=dice.random() < 0.5, threshold=0.0,
                              center=[dice.uniform(-0.4, 0.4) for _i in range(3)])
            made = symmetrical(mesh, values)
            self.assertTrue(closed(made))
            self.assertLess(np.abs(heights(made.vertices, values).sum()), 1e-7)

    def test_a_hollow_polygon_is_cut_into_its_parts(self):
        # A comb lying flat, with three teeth that reach over the mirror, and an arch.
        comb = [(-1, 0), (-1, 5), (2, 5), (2, 4), (-0.5, 4), (-0.5, 3), (2, 3), (2, 2), (-0.5, 2), (-0.5, 1), (2, 1), (2, 0)]
        for turned in (comb, comb[::-1], comb[5:] + comb[:5]):
            mesh = MeshData([(float(x), float(y), 0.0) for x, y in turned], [tuple(range(len(turned)))])
            made = symmetrical(mesh, settings(threshold=0.0))
            self.assertEqual(6, len(made.faces))
            self.assertTrue(all(len(face) == 4 for face in made.faces))
            self.assertAlmostEqual(12.0, self._area(made), places=9)
            made = symmetrical(mesh, settings(flip=True, threshold=0.0))
            self.assertEqual(2, len(made.faces))
            self.assertAlmostEqual(2.0 * (5.0 - 2 * 0.5), self._area(made), places=9)

    def test_polygons_with_corners_on_the_mirror(self):
        # Steps whose inner corners lie on the mirror, seen from both sides and in both directions.
        steps = [(-1, 0), (0, 0), (0, 1), (1, 1), (1, 2), (0, 2), (0, 3), (-1, 3)]
        for turned in (steps, steps[::-1]):
            for flip, area in ((False, 1.0), (True, 3.0)):
                for start in range(len(steps)):
                    corners = turned[start:] + turned[:start]
                    mesh = MeshData([(float(x), float(y), 0.0) for x, y in corners], [tuple(range(len(corners)))])
                    self.assertAlmostEqual(2.0 * area, self._area(symmetrical(mesh, settings(flip=flip))), places=9)

    @staticmethod
    def _area(mesh):
        """Of a flat model that faces up or down."""
        total = 0.0
        for face in mesh.faces:
            spots = np.array([mesh.vertices[index] for index in face])
            total += np.cross(spots, np.roll(spots, -1, axis=0)).sum(axis=0)[2] / 2.0
        return abs(total) if len(mesh.faces) == 1 else sum(
            abs(np.cross(spots, np.roll(spots, -1, axis=0)).sum(axis=0)[2] / 2.0)
            for spots in (np.array([mesh.vertices[index] for index in face]) for face in mesh.faces))

    def test_textures_materials_and_smoothing_follow(self):
        corners = [(-1.0, 0.0, 0.0), (3.0, 0.0, 0.0), (3.0, 1.0, 0.0), (-1.0, 1.0, 0.0)]
        mesh = MeshData(corners, [(0, 1, 2, 3)], {"UV": [[(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]]}, "UV",
                        ["one"], [4])
        made = symmetrical(mesh, settings())
        self.assertEqual((["one"] * 2, [4, 4]), (made.face_material_ids, made.face_smoothing))
        for face, uvs in zip(made.faces, made.uv_maps["UV"]):
            for index, uv in zip(face, uvs):
                x, y, _z = made.vertices[index]
                self.assertAlmostEqual((abs(x) + 1.0) / 4.0, uv[0])
                self.assertAlmostEqual(y, uv[1])

    def test_points_near_the_mirror_are_joined_on_it(self):
        item = self._box(x=1.0005)  # half a millimeter away
        mesh = self._symmetry(item)
        self.assertTrue(closed(mesh))
        self.assertEqual(4, sum(point[0] == 0.0 for point in mesh.vertices))
        mesh = self._symmetry(item, threshold=0.0001)
        self.assertEqual(12, len(mesh.faces))

    def test_the_whole_model_is_mirrored_without_slicing(self):
        mesh = self._symmetry(self._box(x=0.4), slice=False)
        self.assertEqual((16, 12), (len(mesh.vertices), len(mesh.faces)))
        self.assertAlmostEqual(4.0, size(mesh), places=9)

    def test_editing_one_half_changes_the_other(self):
        item = self._box(x=1.0)
        self._symmetry(item)
        mesh = self.scene.objects[item].mesh
        mesh.vertices = [(x + 1.0, y, z) if x > 1.0 else (x, y, z) for x, y, z in mesh.vertices]
        made = self.scene.objects[item].shown_mesh()
        self.assertAlmostEqual(6.0, size(made), places=9)
        self._mirrored_well(made)

    def test_a_mirror_past_the_model_never_hides_it(self):
        item = self._box(x=1.0)
        self._symmetry(item)
        mesh = self.scene.objects[item].mesh
        mesh.vertices = [(x - 5.0, y, z) for x, y, z in mesh.vertices]  # dragged over to the removed side
        self.assertEqual(mesh.vertices, self.scene.objects[item].shown_mesh().vertices)
        with self.assertRaises(OperationError):
            self._run("symmetry_object", object_id=item, center=[0.0, 0.0, 0.0])

    def test_wrong_settings_and_objects_are_refused(self):
        item = self._box()
        for values in ({"axis": "Q"}, {"flip": 1}, {"threshold": -1.0}, {"center": [0, 0]}, {"align": "left"}, {"turn": 1},
                       {"threshold": float("nan")}, {"center": [9.0, 0.0, 0.0], "flip": False}, {"modifier_id": "x"}):
            with self.assertRaises((OperationError, SceneError)):
                self._run("symmetry_object", object_id=item, **values)
            self.assertEqual([], self.scene.objects[item].modifiers)
        group = self._run("group_objects", object_ids=[item]).created_object_ids[0]
        with self.assertRaises(OperationError):
            self._run("symmetry_object", object_id=group)

    def test_the_pivot_can_move_and_turn(self):
        item = self._box(x=0.3, segments=3)
        self._symmetry(item)
        before = self._world(item)
        self._run("set_pivot", object_id=item, action="move", value=[0.4, 0.2, -0.3])
        self._run("set_pivot", object_id=item, action="rotate", value=[20.0, 35.0, 50.0])
        self.assertTrue(same_points(before, self._world(item), 6))

    def test_undo_saving_and_other_modifiers(self):
        item = self._box(x=1.0)
        self._symmetry(item)
        self._run("deform_object", object_id=item, kind="taper", amount=-0.5)
        shown = self.scene.objects[item].shown_mesh()
        self.assertTrue(closed(shown))
        again = Scene.from_dict(json.loads(json.dumps(self.scene.to_dict())))
        self.assertEqual(shown.vertices, again.objects[item].shown_mesh().vertices)
        self.engine.undo()
        self.engine.undo()
        self.assertEqual([], self.scene.objects[item].modifiers)

    def test_a_model_made_from_a_line(self):
        item = self._line([(0.0, 0.0), (2.0, 0.0), (2.0, 1.0), (0.0, 1.0)])
        with self.assertRaises(OperationError):  # it has no surface yet
            self._run("symmetry_object", object_id=item)
        self._run("extrude_spline", object_id=item, amount=1.0)
        mesh = self._symmetry(item, center=[0.5, 0.0, 0.0])
        self.assertTrue(closed(mesh))
        self.assertAlmostEqual(3.0, size(mesh))

    def test_convert_to_editable_poly_makes_it_permanent(self):
        item = self._box(x=1.0)
        shown = self._symmetry(item)
        self._run("convert_to_editable_poly", object_id=item)
        obj = self.scene.objects[item]
        self.assertEqual(([], shown.vertices, shown.faces), (obj.modifiers, obj.mesh.vertices, obj.mesh.faces))

    def test_the_other_half_shows_while_points_are_edited(self):
        item = self._box(x=1.0)
        self._symmetry(item)
        obj = self.scene.objects[item]
        view, cache = ViewportState(str(uuid.uuid4()), "perspective", "perspective"), MeshDisplayCache()
        self.scene.set_component_selection(item, "vertex", [])
        self.assertTrue(same_points(other_half(obj).mesh.vertices, [(-x, y, z) for x, y, z in obj.mesh.vertices]))
        self.assertIsNone(other_lines(obj))
        drawn = build_mesh_geometry(self.scene, view, cache=cache)
        faces = len(project_scene(self.scene, view, 300, 200).faces)
        obj.modifiers[0]["enabled"] = False
        alone = build_mesh_geometry(self.scene, view, cache=cache)
        self.assertEqual(2 * alone.triangle_vertices, drawn.triangle_vertices)
        self.assertEqual(alone.point_vertices, drawn.point_vertices)  # only the real points can be picked
        self.assertEqual(2 * len(project_scene(self.scene, view, 300, 200).faces), faces)

    def test_a_model_across_the_mirror_shows_lines_instead(self):
        item = self._box(x=0.4)
        self._symmetry(item)
        obj = self.scene.objects[item]
        self.assertIsNone(other_half(obj))
        lines = other_lines(obj)
        self.assertLessEqual(lines[..., 0].max(), 1e-9)
        self.assertAlmostEqual(-1.4, lines[..., 0].min())

    def test_moved_settings_describe_the_same_mirror(self):
        turn = np.array([[0.0, -2.0, 0.0, 1.0], [2.0, 0.0, 0.0, 2.0], [0.0, 0.0, 2.0, 3.0], [0, 0, 0, 1]])
        points = np.random.default_rng(1).normal(size=(9, 3))
        old = settings(center=[0.2, 0.1, 0.4])
        new = moved(old, turn)
        after = points @ turn[:3, :3].T + turn[:3, 3]
        np.testing.assert_allclose(2.0 * heights(points, old), heights(after, new), atol=1e-9)


class MirrorTests(unittest.TestCase):
    setUp, _run, scene = SymmetryTests.setUp, SymmetryTests._run, SymmetryTests.scene
    _line, _shape, _world = SymmetryTests._line, SymmetryTests._shape, SymmetryTests._world

    def _wedge(self, position=(0.0, 0.0, 0.0), rotation=(0.0, 0.0, 0.0), scale=(1.0, 1.0, 1.0)):
        """A shape without any symmetry."""
        item = self._run("create_shape", kind="box", name="Wedge", settings={
            "width": 1.0, "depth": 1.0, "height": 1.0}).created_object_ids[0]
        obj = self.scene.objects[item]
        obj.mesh.vertices = [(x + 0.4 * z + 0.1, y + 0.2 * x * z, z * (1.0 + 0.3 * y)) for x, y, z in obj.mesh.vertices]
        obj.position, obj.rotation_degrees, obj.scale = position, rotation, scale
        return item

    def _spots(self, item):
        matrix = np.array(object_world_matrix(self.scene, item))
        return np.array(self.scene.objects[item].shown_mesh().vertices) @ matrix[:3, :3].T + matrix[:3, 3]

    def test_every_axis_of_turned_and_scaled_objects(self):
        for axis in ("X", "Y", "Z", "XY", "XZ", "YZ"):
            for rotation, scale in (((0, 0, 0), (1, 1, 1)), ((20, 50, -70), (1.0, 2.0, 0.5)), ((10, 0, 0), (-1.0, 1.0, 1.0))):
                item = self._wedge((1.0, 2.0, 3.0), tuple(map(float, rotation)), tuple(map(float, scale)))
                before = self._spots(item)
                self._run("mirror_objects", object_ids=[item], axis=axis, offset=0.5)
                for index, letter in enumerate("XYZ"):
                    if letter in axis:
                        before[:, index] = 2.0 * (1.0, 2.0, 3.0)[index] - before[:, index] + 0.5
                np.testing.assert_allclose(before, self._spots(item), atol=1e-7)

    def test_a_plain_object_only_gets_one_size_below_zero(self):
        for index, axis in enumerate("XYZ"):
            item = self._wedge()
            self._run("mirror_objects", object_ids=[item], axis=axis)
            obj = self.scene.objects[item]
            self.assertEqual(tuple(-1.0 if number == index else 1.0 for number in range(3)), obj.scale)
            np.testing.assert_allclose((0, 0, 0), obj.rotation_degrees, atol=1e-9)
            self._run("mirror_objects", object_ids=[item], axis=axis)  # and back
            self.assertEqual((1.0, 1.0, 1.0), self.scene.objects[item].scale)

    def test_a_copy_leaves_the_first_alone(self):
        item = self._wedge((1.0, 0.0, 0.0))
        before = self._spots(item)
        made = self._run("mirror_objects", object_ids=[item], clone=True, offset=2.0).created_object_ids
        self.assertEqual(1, len(made))
        np.testing.assert_array_equal(before, self._spots(item))
        before[:, 0] = 2.0 - before[:, 0] + 2.0
        np.testing.assert_allclose(before, self._spots(made[0]), atol=1e-9)
        self.assertEqual(list(made), self.scene.selected_object_ids)
        self.engine.undo()
        self.assertEqual([item], list(self.scene.objects))

    def test_several_objects_groups_and_links(self):
        one, two = self._wedge((1.0, 0.0, 0.0), (0.0, 0.0, 30.0)), self._wedge((4.0, 1.0, 0.0), (15.0, 0.0, 0.0))
        for grouped in (False, True):
            ids = [one, two]
            if grouped:
                ids = [self._run("group_objects", object_ids=ids).created_object_ids[0]]
            points = np.vstack([self._spots(one), self._spots(two)])
            middle = (points[:, 0].min() + points[:, 0].max()) / 2.0
            made = self._run("mirror_objects", object_ids=ids, clone=True, center=[middle, 0.0, 0.0]).created_object_ids
            points[:, 0] = 2.0 * middle - points[:, 0]
            found = np.vstack([self._spots(item) for item in made if self.scene.objects[item].mesh.vertices])
            self.assertTrue(same_points(points, found, 6))

    def test_your_own_directions(self):
        item = self._wedge((1.0, 2.0, 0.0), (0.0, 0.0, 30.0))
        turn = np.array(object_world_matrix(self.scene, item))[:3, :3]
        self._run("mirror_objects", object_ids=[item], directions=turn.T.tolist())
        obj = self.scene.objects[item]
        self.assertEqual((-1.0, 1.0, 1.0), obj.scale)
        np.testing.assert_allclose((0, 0, 30), obj.rotation_degrees, atol=1e-9)

    def test_the_outside_stays_outside_in_files_and_the_viewer(self):
        item = self._wedge((1.0, 0.0, 0.0))
        group = self._run("group_objects", object_ids=[item]).created_object_ids[0]
        self._run("mirror_objects", object_ids=[group])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "wedge.obj"
            export_obj(path, self.scene)
            rows = [line.split() for line in path.read_text().splitlines()]
        points = [tuple(map(float, row[1:4])) for row in rows if row and row[0] == "v"]
        faces = [tuple(int(part.split("/")[0]) - 1 for part in row[1:]) for row in rows if row and row[0] == "f"]
        self.assertGreater(size(MeshData(points, faces)), 0.5)
        self.assertTrue(build_snapshot(self.scene))

    def test_flipped_objects_are_lit_from_outside(self):
        view = ViewportState(str(uuid.uuid4()), "perspective", "perspective")
        for smooth in (False, True):
            item = self._run("create_shape", kind="box", name="Box", settings={}).created_object_ids[0]
            obj = self.scene.objects[item]
            if smooth:
                obj.mesh.face_smoothing = [1] * len(obj.mesh.faces)
            self.scene.set_object_selection([], None)
            faces = lambda: sorted((face.depth, face.color) for face in project_scene(self.scene, view, 300, 200).faces)

            def lit():
                data = np.frombuffer(build_mesh_geometry(self.scene, view).triangles, np.float32).reshape(-1, 10)
                return sorted(map(tuple, np.round(data[:, :6], 4).tolist()))
            before = faces(), lit()
            self._run("mirror_objects", object_ids=[item])
            self.scene.set_object_selection([], None)
            after = faces(), lit()
            self.assertEqual([color for _depth, color in before[0]], [color for _depth, color in after[0]])
            self.assertEqual(set(before[1]), set(after[1]))
            self._run("delete_object", object_id=item)

    def test_a_flipped_thing_linked_to_a_stretched_one_keeps_its_form(self):
        parent, item = self._wedge((0.0, 0.0, 0.0), scale=(1.0, 3.0, 1.0)), self._wedge((2.0, 0.0, 0.0))
        self.scene.objects[item].parent_id = parent
        self.scene.objects[item].rotation_degrees = (0.0, 0.0, 30.0)
        before = self._spots(item)
        center = np.array(object_world_matrix(self.scene, item))[:3, 3]
        self._run("mirror_objects", object_ids=[item])
        before[:, 0] = 2.0 * center[0] - before[:, 0]
        np.testing.assert_allclose(before, self._spots(item), atol=1e-7)

    def test_wrong_requests_change_nothing(self):
        item = self._wedge()
        before = self.scene.to_dict()
        for values in ({"axis": "XYZ"}, {"offset": float("inf")}, {"offset": True}, {"clone": 1}, {"center": [0]},
                       {"directions": [[1, 0, 0], [1, 0, 0], [0, 0, 1]]}, {"object_ids": []}, {"object_ids": ["no"]}):
            with self.assertRaises((OperationError, SceneError)):
                self._run("mirror_objects", **{"object_ids": [item], **values})
        self.assertEqual(before, self.scene.to_dict())

    def test_protected_objects_stay(self):
        item = self._wedge()
        self.engine.protect(item)
        with self.assertRaises(OperationError):
            self._run("mirror_objects", object_ids=[item])
        self._run("mirror_objects", object_ids=[item], clone=True)


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class MirrorWindowTests(unittest.TestCase):
    _tests = test_line_models.LineModelWindowTests
    setUpClass = classmethod(_tests.setUpClass.__func__)
    setUp, tearDown, _drag, _view, _at, _hover, _click, _paint, _right_click = (
        _tests.setUp, _tests.tearDown, _tests._drag, _tests._view, _tests._at, _tests._hover, _tests._click, _tests._paint,
        _tests._right_click)

    def _start(self, x=0.5, name="Half"):
        if self.box.id in self.scene.objects:
            self.window._run("delete_object", {"object_id": self.box.id})
        item = self.window._run("create_shape", {"kind": "box", "name": name, "settings": {
            "width": 1.0, "depth": 0.6, "height": 0.8}}).created_object_ids[0]
        self.window._run("set_pivot", {"object_id": item, "action": "move", "value": [-x, 0.0, 0.0]})
        self.canvas.state.distance = 6.0
        self.scene.set_object_selection([item], item)
        self.window.refresh_scene()
        return item

    def _choose(self, menu, name):
        next(action for action in menu.menu().actions() if action.text() == name).trigger()

    def _square(self):
        (_what, spot, *_rest), = self.window.drag_tools.handles(self.canvas)
        return spot

    def test_mirror_shows_at_once_and_stays_one_undo_step(self):
        self._view("front")
        item, row, tools = self._start(), self.window.tool_row, self.window.drag_tools
        steps = len(self.window.engine._undo)
        self._choose(row.mirror, "Mirror")
        self.assertEqual(("mirror", -1.0), (tools.tool, self.scene.objects[item].scale[0]))
        self._choose(row.mirror_axis, "Z")
        self.assertEqual((1.0, 1.0, -1.0), self.scene.objects[item].scale)
        self._choose(row.mirror_axis, "X")
        row.mirror_copy.click()
        self.assertEqual(2, len(self.scene.objects))
        self.assertEqual((1.0, 1.0, 1.0), self.scene.objects[item].scale)
        before = self._square()
        self.window.snap_toggle.setChecked(False)
        self._drag(before, (-60, 0))
        self.assertEqual(2, len(self.scene.objects))
        self.assertAlmostEqual(before[0] - 60, self._square()[0], delta=2.0)
        self.assertLess(tools.mirror.offset, -0.1)
        self._paint()
        row.mirror_offset.setValue(1.5 / self.window._unit_to_meters(self.window.display_unit))
        self.assertAlmostEqual(1.5, tools.mirror.offset)
        self.assertEqual(steps + 1, len(self.window.engine._undo))
        row.done.click()
        self.assertIsNone(tools.tool)
        self.assertEqual(2, len(self.scene.objects))
        self.window.undo()
        self.assertEqual([item], list(self.scene.objects))
        self.assertEqual([], self.errors)

    def test_cancel_and_undo_take_mirror_back(self):
        self._view("front")
        item, row, tools = self._start(), self.window.tool_row, self.window.drag_tools
        for stop in (row.mirror_cancel.click, self.window.undo):
            self._choose(row.mirror, "Mirror")
            self.assertFalse(row.mirror_cancel.isHidden())
            stop()
            self.assertIsNone(tools.tool)
            self.assertTrue(row.mirror_cancel.isHidden())
            self.assertEqual((1.0, 1.0, 1.0), self.scene.objects[item].scale)
        self.assertEqual([], self.errors)

    def test_escape_in_a_drag_and_another_selection(self):
        from PySide6.QtCore import QPointF
        self._view("front")
        item, row, tools = self._start(), self.window.tool_row, self.window.drag_tools
        other = self.window._run("create_shape", {"kind": "box", "name": "Other", "settings": {}}).created_object_ids[0]
        self.scene.set_object_selection([item], item)
        self.window.refresh_scene()
        self._choose(row.mirror, "Mirror")
        place, spot = self.scene.objects[item].position, self._square()
        tools.press(self.canvas, QPointF(*spot))
        tools.move(QPointF(spot[0] + 50, spot[1]))
        self.assertNotEqual(place, self.scene.objects[item].position)
        self.assertIn("Offset", tools.readout())
        tools.cancel()
        self.assertEqual((place, "mirror"), (self.scene.objects[item].position, tools.tool))
        self.scene.set_object_selection([other], other)
        self.window.refresh_scene()
        self.assertIsNone(tools.tool)
        self.assertEqual(-1.0, self.scene.objects[item].scale[0])  # what was made stays
        self.assertEqual([], self.errors)

    def test_a_protected_object_can_only_be_copied(self):
        item, row, tools = self._start(), self.window.tool_row, self.window.drag_tools
        self.window.engine.protect(item)
        tools.mirror.clone = True
        self._choose(row.mirror, "Mirror")
        self.assertEqual(2, len(self.scene.objects))
        row.mirror_copy.click()  # refused, so the copy stays
        self.assertEqual(1, len(self.errors))
        self.assertTrue(row.mirror_copy.isChecked())
        self.assertEqual(("mirror", 2), (tools.tool, len(self.scene.objects)))

    def test_symmetry_from_the_row(self):
        self._view("front")
        item, row, tools = self._start(), self.window.tool_row, self.window.drag_tools
        obj = lambda: self.scene.objects[item]
        self._choose(row.mirror, "Symmetry")
        self.assertEqual(("symmetry", "Symmetry"), (tools.tool, row.mirror.text()))
        self.assertAlmostEqual(0.96, size(obj().shown_mesh()))
        steps = len(self.window.engine._undo)
        self.window.snap_toggle.setChecked(False)
        before = self._square()
        self._drag(before, (40, 0))
        self.assertAlmostEqual(before[0] + 40, self._square()[0], delta=2.0)
        self.assertEqual(steps + 1, len(self.window.engine._undo))
        self.assertLess(size(obj().shown_mesh()), 0.9)
        self.assertTrue(closed(obj().shown_mesh()))
        self._drag(self._square(), (900, 0))  # some of the model always stays
        self.assertGreater(size(obj().shown_mesh()), 0.0)
        self._paint()
        self._choose(row.mirror_axis, "Z")
        self.assertEqual("Z", find(obj())["parameters"]["axis"])
        row.mirror_flip.click()
        self.assertEqual(row.mirror_flip.isChecked(), find(obj())["parameters"]["flip"])
        self._right_click()
        self.assertIsNone(tools.tool)
        self._choose(row.mirror, "Symmetry")  # the same one again, not a second
        self.assertEqual(1, len(obj().modifiers))
        self.assertEqual([], self.errors)

    def test_symmetry_in_the_modify_tab(self):
        item, window = self._start(), self.window
        window.modifier_type.setCurrentIndex(window.modifier_type.findData("symmetry"))
        window.add_modifier()
        panel = window.symmetry_panel
        values = lambda: find(self.scene.objects[item])["parameters"]
        self.assertTrue(panel.handles.isChecked())
        self.assertTrue(window.modifier_apply.isHidden())
        panel.place.setValue(0.25 / panel._factor())
        self.assertAlmostEqual(0.25, values()["center"][0])
        panel.boxes["weld"].setChecked(False)
        panel.boxes["slice"].setChecked(False)
        self.assertEqual((False, False), (values()["weld"], values()["slice"]))
        self.assertEqual(12, len(self.scene.objects[item].shown_mesh().faces))
        self.assertTrue(panel.threshold.isHidden())
        panel._change(align="max")
        self.assertAlmostEqual(1.0, values()["center"][0])
        panel._change(center=[50.0, 0.0, 0.0], flip=False)
        self.assertEqual(1, len(self.errors))
        self.assertAlmostEqual(1.0, values()["center"][0])
        self.assertAlmostEqual(1.0 / panel._factor(), panel.place.value())

    def test_editing_shows_the_other_half(self):
        item, window = self._start(), self.window
        self._choose(window.tool_row.mirror, "Symmetry")
        window.set_edit_level("vertex")
        self.assertIsNone(window.drag_tools.tool)
        self._paint()
        self.assertIsNotNone(other_half(self.scene.objects[item]))
        window._run("symmetry_object", {"object_id": item, "center": [0.5, 0.0, 0.0]})
        window.set_edit_level("face")
        self._paint()
        self.assertEqual(3, window.drag_tools.symmetry._lines[1].ndim)
        self.assertEqual([], self.errors)

    def test_menus_groups_and_the_width_of_the_row(self):
        item, window, row = self._start(), self.window, self.window.tool_row
        names = [action.text() for action in window.object_context_menu(item).actions()]
        self.assertIn("Mirror", names)
        self.assertIn("Symmetry", names)
        for name in ("Mirror", "Symmetry"):
            self._choose(row.mirror, name)
            row.done.click()
        self.assertIn("Convert to Editable Poly", [action.text() for action in window.object_context_menu(item).actions()])
        group = window._run("group_objects", {"object_ids": [item]}).created_object_ids[0]
        fits = {action.text(): action.isEnabled() for action in row.mirror.menu().actions()}
        self.assertEqual({"Mirror": True, "Symmetry": False}, fits)
        self._choose(row.mirror, "Mirror")
        self.assertEqual("mirror", window.drag_tools.tool)
        self.assertLess(self.scene.objects[group].scale[0], 0.0)
        self.assertEqual([], self.errors)


if __name__ == "__main__":
    unittest.main()
