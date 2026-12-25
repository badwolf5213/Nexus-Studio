# SPDX-License-Identifier: GPL-2.0-or-later
"""Walls made from lines, and doors and windows that open the wall they are in."""

from collections import Counter
from itertools import product
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import nexus_studio  # noqa: F401  (settles the math library first)
import numpy as np

from nexus_studio.collada_export import export_collada
from nexus_studio.doors_windows import GLASS, UV_MAP, geometry, pieces
from nexus_studio.operations import OperationEngine, OperationError
from nexus_studio.scene import Material, Scene
from nexus_studio.shapes import OPENINGS, default_settings
from nexus_studio.upload_models import make
from nexus_studio.viewport_render import object_bounds, object_world_matrix, project_world_point
from nexus_studio.walls import openings_in, shown_scene, together
from tests.standalone.test_cuts import HAS_QT

ROOM = ((-3.0, -2.0), (3.0, -2.0), (3.0, 2.0), (-3.0, 2.0))  # counterclockwise: outside is the right side


def _volume(points, faces):
    points = np.array(points)
    return sum(float(points[face[0]] @ np.cross(points[face[i]], points[face[i + 1]])) / 6.0
               for face in faces for i in range(1, len(face) - 1))


def _closed(faces):
    edges = Counter((a, b) for face in faces for a, b in zip(face, face[1:] + face[:1]))
    return all(count == 1 and edges.get((b, a)) == 1 for (a, b), count in edges.items())


def _wall(engine, spots=ROOM, closed=True, **settings):
    points = [((x, y, 0.0), "corner", (x, y, 0.0), (x, y, 0.0)) for x, y in spots]
    return engine.execute("create_spline", {"name": "Wall", "points": points, "closed": closed,
                                            "wall": settings}).created_object_ids[0]


def _fit(engine, wall, kind="pivot_door", along=2.0, bottom=0.0, side=-1, **settings):
    return engine.execute("create_opening", {
        "wall_id": wall, "kind": kind, "name": kind, "settings": settings, "part": 0, "along": along, "bottom": bottom,
        "side": side}).created_object_ids[0]


class _Case(unittest.TestCase):
    def setUp(self):
        self.engine = OperationEngine(Scene())
        self.scene = self.engine.scene

    def _rows(self, wall):
        return self.scene.objects[wall].modifiers[0]["parameters"]["openings"]

    def _measure(self, wall, volume=None):
        mesh = self.scene.objects[wall].shown_mesh()
        mesh.validate()
        self.assertTrue(_closed(mesh.faces))
        found = _volume(mesh.vertices, mesh.faces)
        if volume is not None:
            self.assertAlmostEqual(volume, found, places=6)
        return found


class WallTests(_Case):
    def test_a_room_and_a_single_wall_are_closed_and_as_thick_as_asked(self):
        wall = _wall(self.engine)
        self._measure(wall, (6.2 * 4.2 - 5.8 * 3.8) * 3.0)
        self.engine.execute("wall_spline", {"object_id": wall, "height": 2.5, "thickness": 0.4, "justify": "left"})
        self._measure(wall, (6.8 * 4.8 - 6.0 * 4.0) * 2.5)  # all of it on the right, which is outside
        self.engine.execute("wall_spline", {"object_id": wall, "justify": "right"})
        self._measure(wall, (6.0 * 4.0 - 5.2 * 3.2) * 2.5)
        straight = _wall(self.engine, ((0, 0), (4, 0)), False)
        self._measure(straight, 4.0 * 0.2 * 3.0)
        self.assertEqual(6, len(self.scene.objects[straight].shown_mesh().faces))

    def test_very_sharp_corners_and_round_walls_stay_closed(self):
        self._measure(_wall(self.engine, ((0, 0), (4, 0), (0, 0.3)), False))
        circle = self.engine.execute("create_shape", {"kind": "circle", "name": "Ring", "settings": {"radius": 4.0}}
                                     ).created_object_ids[0]
        self.engine.execute("wall_spline", {"object_id": circle})
        self._measure(circle)
        groups = self.scene.objects[circle].shown_mesh().face_smoothing
        self.assertTrue(any(groups))  # the round side looks round
        for along in (0.0, 5.0):  # one of them over the start of the line
            _fit(self.engine, circle, along=along)
        before = self._measure(circle)
        self.assertEqual(3, len(self._rows(circle)))
        self.assertLess(before, 2 * math.pi * 4.0 * 0.2 * 3.0 - 2 * 0.95 * 2.2 * 0.2)

    def test_a_line_drawn_in_a_side_view_still_stands_upright(self):
        points = [((x, 0.0, 0.0), "corner", (x, 0.0, 0.0), (x, 0.0, 0.0)) for x in (0.0, 4.0)]
        wall = self.engine.execute("create_spline", {"name": "Wall", "points": points, "rotation_degrees": (90.0, 0.0, 0.0),
                                                     "wall": {}}).created_object_ids[0]
        low, high = object_bounds(self.scene, wall)
        np.testing.assert_allclose((*low, *high), (0, -0.1, 0, 4, 0.1, 3), atol=1e-9)

    def test_wrong_settings_are_refused(self):
        wall = _wall(self.engine)
        for values in ({"height": 0.0}, {"thickness": -1.0}, {"justify": "up"}, {"materials": ["nothing", None, None]}):
            with self.assertRaises(OperationError):
                self.engine.execute("wall_spline", {"object_id": wall, **values})
        with self.assertRaises(OperationError):
            box = self.engine.execute("create_box", {"name": "Box", "dimensions": (1, 1, 1)}).created_object_ids[0]
            self.engine.execute("wall_spline", {"object_id": box})

    def test_each_side_can_have_its_own_material(self):
        wall = _wall(self.engine)
        names = [self.scene.add_material(Material(name=name)).id for name in ("In", "Out", "Edge")]
        self.engine.execute("wall_spline", {"object_id": wall, "materials": names})
        mesh = self.scene.objects[wall].shown_mesh()
        points = np.array(mesh.vertices)
        for face, name in zip(mesh.faces, mesh.face_material_ids):
            middle = points[list(face)].mean(axis=0)
            if name != names[2]:
                reach = max(abs(middle[0]) - 3.0, abs(middle[1]) - 2.0)
                self.assertEqual(names[1] if reach > 0.0 else names[0], name)
        self.assertEqual(set(names), set(mesh.face_material_ids))

    def test_texture_corners_are_in_meters_and_not_mirrored(self):
        wall = _wall(self.engine)
        _fit(self.engine, wall)
        mesh = self.scene.objects[wall].shown_mesh()
        points = np.array(mesh.vertices)
        for face, uv in zip(mesh.faces, mesh.uv_maps[UV_MAP]):
            spots, flat = points[list(face)], np.array(uv)
            normal = np.cross(spots[1] - spots[0], spots[2] - spots[0])
            size = (flat[1] - flat[0])[0] * (flat[2] - flat[0])[1] - (flat[1] - flat[0])[1] * (flat[2] - flat[0])[0]
            if abs(normal[2]) < 1e-9 and np.linalg.norm(normal[:2]) > 1e-9 and np.ptp(flat[:, 0]) > 0.25:
                self.assertGreater(size, 0.0)
                self.assertAlmostEqual(np.ptp(spots[:, 2]), np.ptp(flat[:, 1]))


class OpeningTests(_Case):
    def test_every_kind_is_closed_in_every_setting(self):
        for kind, settings in OPENINGS.items():
            flags = [item.key for item in settings if item.is_flag]
            high = next((item.high for item in settings if item.key == "open"), None)
            for values in product((False, True), repeat=len(flags)):
                for share in (0.0, 0.4, 1.0) if high else (None,):
                    wanted = {**default_settings(kind), **dict(zip(flags, values))}
                    if share is not None:
                        wanted["open"] = share * high
                    for piece in pieces(kind, wanted):
                        self.assertTrue(_closed(piece.faces), (kind, wanted))
                        self.assertGreater(_volume(piece.points, piece.faces), 0.0, (kind, wanted))

    def test_closed_leaves_stay_inside_their_frame(self):
        for kind in OPENINGS:
            s = default_settings(kind)
            points = np.abs(np.array(geometry(kind, s)[0]))
            self.assertTrue((points.max(axis=0) <= np.array((s["width"], s["depth"], s["height"])) / 2.0 + 1e-9).all(), kind)

    def test_opening_a_door_does_not_push_it_through_the_frame(self):
        s = default_settings("pivot_door")
        for hinge, swing, degrees in product((False, True), (False, True), (30.0, 90.0, 180.0)):
            leaf = np.array(pieces("pivot_door", {**s, "hinge": hinge, "swing": swing, "open": degrees})[1].points)
            front = leaf[:, 1] * (-1.0 if swing else 1.0)
            wide = np.abs(leaf[:, 0]) > s["width"] / 2.0 - s["frame"]
            self.assertTrue((front[wide] <= -s["depth"] / 2.0 + 1e-9).all())  # beside the opening only in front of it

    def test_doors_and_windows_cut_the_wall(self):
        wall = _wall(self.engine)
        whole = self._measure(wall)
        _fit(self.engine, wall)
        self._measure(wall, whole - 0.2 * 1.0 * 2.2)
        _fit(self.engine, wall, "fixed_window", along=8.0, bottom=0.9)
        self._measure(wall, whole - 0.2 * (2.2 + 1.44))
        _fit(self.engine, wall, "awning_window", along=2.0, bottom=2.3)  # above the door, almost touching
        _fit(self.engine, wall, "fixed_window", along=2.6, bottom=0.3)  # and one that overlaps it
        self._measure(wall)
        self.assertEqual(4, len(self._rows(wall)))

    def test_the_front_looks_to_the_side_that_was_clicked(self):
        wall = _wall(self.engine)
        for side, along, expected in ((-1, 1.0, (0, 1, 0)), (1, 3.5, (0, -1, 0)), (-1, 7.5, (-1, 0, 0))):
            door = _fit(self.engine, wall, along=along, side=side)
            np.testing.assert_allclose(np.array(object_world_matrix(self.scene, door))[:3, 1], expected, atol=1e-9)

    def test_an_opening_does_not_eat_into_a_corner(self):
        wall = _wall(self.engine)
        for along in (6.0, 6.4, 0.0, 19.9):
            door = _fit(self.engine, wall, along=along)
            whole = 0.2 * 3.0 * 20.0
            self._measure(wall, whole - 0.2 * 2.2)
            self.engine.execute("delete_object", {"object_id": door})
            self._measure(wall, whole)

    def test_the_hole_follows_moving_resizing_and_undo(self):
        wall = _wall(self.engine)
        door = _fit(self.engine, wall)
        self.assertEqual([[0, 1.5, 2.5, 0.0, 2.2]], self._rows(wall))
        self.engine.execute("move_object", {"object_id": door, "delta": (1.0, 0.0, 0.0)})
        self.assertEqual([[0, 2.5, 3.5, 0.0, 2.2]], self._rows(wall))
        self.engine.execute("set_shape", {"object_id": door, "settings": {"width": 2.0, "height": 2.5}})
        self.assertEqual([[0, 2.0, 4.0, 0.0, 2.5]], self._rows(wall))
        self.engine.execute("move_object", {"object_id": door, "delta": (0.0, 9.0, 0.0)})  # out of the wall
        self.assertEqual([], self._rows(wall))
        for expected in ([[0, 2.0, 4.0, 0.0, 2.5]], [[0, 2.5, 3.5, 0.0, 2.2]], [[0, 1.5, 2.5, 0.0, 2.2]], []):
            self.assertTrue(self.engine.undo())
            self.assertEqual(expected, self._rows(wall))
        self.assertTrue(self.engine.redo())
        self.assertEqual([[0, 1.5, 2.5, 0.0, 2.2]], self._rows(wall))

    def test_while_dragging_only_a_copy_of_the_wall_changes(self):
        wall = _wall(self.engine)
        door = _fit(self.engine, wall)
        self.assertIs(self.scene, shown_scene(self.scene))
        self.scene.objects[door].position = (0.5, -2.0, 1.1)
        shown = shown_scene(self.scene)
        self.assertEqual([[0, 3.0, 4.0, 0.0, 2.2]], shown.objects[wall].modifiers[0]["parameters"]["openings"])
        self.assertEqual([[0, 1.5, 2.5, 0.0, 2.2]], self._rows(wall))

    def test_the_hole_stays_when_the_door_is_edited_grouped_or_gets_another_pivot(self):
        wall = _wall(self.engine)
        door = _fit(self.engine, wall)
        rows = self._rows(wall)
        self.engine.execute("set_pivot", {"object_id": door, "action": "move", "value": (0.5, 0.0, -1.1)})
        self.assertEqual(rows, self._rows(wall))
        self.engine.execute("convert_to_editable_poly", {"object_id": door})
        self.engine.execute("move_vertices", {"object_id": door, "vertex_indices": [0], "delta": (0.0, -0.1, 0.0)})
        self.assertEqual(rows, self._rows(wall))
        self.assertEqual([wall, door], together(self.scene, [wall]))
        self.engine.execute("group_objects", {"object_ids": [wall]})
        self.assertEqual(rows, self._rows(wall))
        self.engine.execute("set_pivot", {"object_id": wall, "action": "move", "value": (1.0, 2.0, 0.5)})
        self.assertEqual(rows, self._rows(wall))

    def test_a_turned_moved_and_larger_wall_keeps_its_openings(self):
        wall = _wall(self.engine)
        _fit(self.engine, wall)
        rows = self._rows(wall)
        self.engine.execute("rotate_object", {"object_id": wall, "delta_degrees": (0.0, 0.0, 30.0)})
        self.engine.execute("move_object", {"object_id": wall, "delta": (5.0, 1.0, 2.0)})
        self.engine.execute("scale_object", {"object_id": wall, "factors": (2.0, 2.0, 2.0)})
        np.testing.assert_allclose(rows, self._rows(wall), atol=1e-6)

    def test_copies_and_deleting_take_doors_and_windows_along(self):
        wall = _wall(self.engine)
        door = _fit(self.engine, wall)
        made = self.engine.execute("copy_objects", {"object_ids": [wall], "count": 2, "value": (10.0, 0.0, 0.0)}
                                   ).created_object_ids
        self.assertEqual(4, len(made))
        for item in made:
            if self.scene.objects[item].spline is not None:
                self.assertEqual(1, len(openings_in(self.scene, item)))
                self.assertEqual(self._rows(wall), self._rows(item))
        self.engine.execute("copy_objects", {"object_ids": [door], "count": 1, "value": (2.0, 0.0, 0.0)})
        self.assertEqual(2, len(self._rows(wall)))
        self.engine.execute("delete_object", {"object_id": wall})
        self.assertEqual(4, len(self.scene.objects))
        self.engine.protect(openings_in(self.scene, made[0])[0])
        with self.assertRaises(OperationError):
            self.engine.execute("delete_object", {"object_id": made[0]})

    def test_mirrored_and_arrayed_walls_keep_their_openings(self):
        wall = _wall(self.engine, ((0, 0), (5, 0)), False)
        _fit(self.engine, wall, along=1.0)
        self.engine.execute("mirror_objects", {"object_ids": [wall], "axis": "X", "clone": True, "offset": -8.0})
        twin = self.scene.active_object_id
        self.assertNotEqual(wall, twin)
        self.assertEqual(self._rows(wall), self._rows(twin))
        self.engine.execute("array_objects", {"object_ids": [wall], "kind": "row", "axis": "Y", "count": 3, "spacing": 3.0})
        self.assertEqual(4, sum(obj.opening is not None for obj in self.scene.objects.values()))

    def test_sliding_along_around_the_corner_and_into_another_wall(self):
        wall = _wall(self.engine)
        other = _wall(self.engine, ((10, 0), (16, 0)), False, height=4.0)
        door = _fit(self.engine, wall)
        self.engine.execute("slide_opening", {"object_id": door, "wall_id": wall, "part": 0, "along": 8.0, "bottom": 0.0,
                                              "side": -1})
        self.assertEqual([[0, 7.5, 8.5, 0.0, 2.2]], self._rows(wall))
        self.engine.execute("slide_opening", {"object_id": door, "wall_id": other, "part": 0, "along": 3.0, "bottom": 1.0})
        self.assertEqual([], self._rows(wall))
        self.assertEqual([[0, 2.5, 3.5, 1.0, 3.2]], self._rows(other))

    def test_panes_get_a_see_through_material_and_parts_keep_theirs(self):
        wall = _wall(self.engine)
        window = _fit(self.engine, wall, "fixed_window", bottom=0.9)
        _fit(self.engine, wall, "sliding_window", along=8.0, bottom=0.9)
        glass = [item for item in self.scene.materials.values() if item.name == "Glass"]
        self.assertEqual(1, len(glass))
        self.assertLess(glass[0].diffuse_color[3], 1.0)
        paint = self.scene.add_material(Material(name="Paint")).id
        obj = self.scene.objects[window]
        frame = [index for index, part in enumerate(geometry("fixed_window", obj.shape["settings"])[3]) if part == "frame"]
        self.engine.execute("assign_face_material", {"object_id": window, "face_indices": frame, "material_id": paint})
        self.engine.execute("set_shape", {"object_id": window, "settings": {"panels_across": 3, "panels_up": 1}})
        obj = self.scene.objects[window]
        parts = geometry("fixed_window", obj.shape["settings"])[3]
        expected = {"frame": paint, "leaf": None, GLASS: glass[0].id}
        self.assertEqual([expected[part] for part in parts], obj.mesh.face_material_ids)
        self.assertEqual(len(obj.mesh.faces), len(obj.mesh.uv_maps[UV_MAP]))

    def test_leaves_become_separate_objects_on_their_hinges(self):
        wall = _wall(self.engine)
        door = _fit(self.engine, wall, double=True, width=1.6, open=40.0)
        rows, before = self._rows(wall), object_bounds(self.scene, door)
        count = len(self.scene.objects[door].mesh.faces)
        made = self.engine.execute("separate_leaves", {"object_id": door}).created_object_ids
        self.assertEqual(2, len(made))
        self.assertEqual(rows, self._rows(wall))
        self.assertEqual(count, sum(len(self.scene.objects[item].mesh.faces) for item in (door, *made)))
        bounds = [object_bounds(self.scene, item) for item in (door, *made)]
        np.testing.assert_allclose(before[0], np.min([low for low, _high in bounds], axis=0), atol=1e-9)
        np.testing.assert_allclose(before[1], np.max([high for _low, high in bounds], axis=0), atol=1e-9)
        for item in made:
            leaf = self.scene.objects[item]
            self.assertEqual(door, leaf.parent_id)
            self.assertTrue(_closed(leaf.mesh.faces))
            self.assertLess(np.linalg.norm(leaf.mesh.vertices, axis=1).min(), 1e-9)  # the pivot is a corner of the leaf
        self.engine.execute("delete_object", {"object_id": wall})
        self.assertFalse(self.scene.objects)

    def test_saving_export_and_physics(self):
        wall = _wall(self.engine)
        _fit(self.engine, wall)
        again = Scene.from_dict(self.scene.to_dict())
        self.assertEqual(self.scene.to_dict(), again.to_dict())
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "house.dae"
            export_collada(path, self.scene)
            text = path.read_text(encoding="utf-8")
        self.assertIn("pivot_door", text)
        self.assertIn("Wall", text)
        made = make(self.scene, wall, {"physics": "surface"})
        points = np.array(made.meshes["physics"].vertices)
        self.assertTrue(((np.abs(points - (-1.5, -2.1, 2.2)) < 1e-6).all(axis=1)).any())  # the opening is in it


@unittest.skipUnless(HAS_QT, "PySide6 is an optional desktop dependency")
class WindowTests(unittest.TestCase):
    from tests.standalone.test_shape_drawing import ShapeDrawingTests as _base
    setUpClass, setUp, tearDown = classmethod(_base.setUpClass.__func__), _base.setUp, _base.tearDown
    _drag, _view, _at, _hover, _button = _base._drag, _base._view, _base._at, _base._hover, _base._button
    del _base

    def _click(self, point):
        self._hover(self._at(point))
        self._drag(self._at(point), (0, 0))

    def _room(self):
        self.window._run("delete_object", {"object_id": self.box.id})
        self._view("perspective")
        self.canvas.state.distance = 16.0
        self._button("Wall")
        for x, y in (*ROOM, ROOM[0]):
            self._click((x, y, 0.0))
        self.assertEqual([], self.errors)
        return self.scene.active_object_id

    def _rows(self, wall):
        return self.scene.objects[wall].modifiers[0]["parameters"]["openings"]

    def _handle(self, key):
        return next(item[1] for item in self.window.shape_sizer.handles(self.canvas) if item[0].key == key)

    def test_draw_a_room_and_place_a_door_and_a_window(self):
        wall = self._room()
        self.assertEqual("Wall", self.scene.objects[wall].name)
        self.assertTrue(self.window.shape_drawing.active)  # ready for the next wall
        self._button("Door")
        self._click((-1.0, -2.1, 1.0))
        door = self.scene.active_object_id
        self.assertEqual("Pivot Door", self.scene.objects[door].name)
        np.testing.assert_allclose([[0, 1.5, 2.5, 0.0, 2.2]], self._rows(wall), atol=1e-5)
        box = self.window.wall_box.types["Window"]
        box.setCurrentIndex(box.findData("sliding_window"))
        self._button("Window")
        self._click((3.1, 0.0, 1.5))
        self.assertEqual(2, len(self._rows(wall)))
        self.assertAlmostEqual(0.9, self._rows(wall)[1][3])
        self._button("Door")
        self._click((0.0, 0.0, 0.0))  # the floor inside the room: the front wall is in between
        self.assertEqual([], self.errors)
        self.window.engine.undo()

    def test_clicking_beside_a_wall_explains_itself(self):
        self._view("perspective")
        self._button("Door")
        before = len(self.scene.objects)
        self._click((0.0, 0.0, 0.0))
        self.assertEqual(before, len(self.scene.objects))
        self.assertIn("Draw a wall first", self.window.statusBar().currentMessage())
        self._view("front")
        self._button("Wall")
        self._click((0.0, 0.0, 0.0))
        self.assertIn("Top view", self.window.statusBar().currentMessage())

    def test_doors_can_be_placed_from_above(self):
        wall = self._room()
        self._view("top")
        self.canvas.state.distance = 16.0
        self._button("Door")
        self._click((1.0, 2.0, 0.0))
        self.assertEqual(1, len(self._rows(wall)))
        np.testing.assert_allclose((1.0, 2.0, 1.1), self.scene.objects[self.scene.active_object_id].position, atol=1e-6)

    def test_squares_slide_open_and_size_a_door(self):
        wall = self._room()
        self._button("Door")
        self._click((-1.0, -2.1, 1.0))
        door = self.scene.active_object_id
        self.window.shape_drawing.stop()
        self.window.shape_sizer.toggle()
        start, target = self._handle("slide"), self._at((1.0, -2.1, 1.1))
        self._drag(start, (target[0] - start[0], target[1] - start[1]), release=False)
        shown = self.window._drawn_scene().objects[wall].modifiers[0]["parameters"]["openings"]
        np.testing.assert_allclose([[0, 3.5, 4.5, 0.0, 2.2]], shown, atol=1e-5)
        np.testing.assert_allclose([[0, 1.5, 2.5, 0.0, 2.2]], self._rows(wall), atol=1e-5)
        self._drag(start, (target[0] - start[0], target[1] - start[1]))
        np.testing.assert_allclose([[0, 3.5, 4.5, 0.0, 2.2]], self._rows(wall), atol=1e-5)
        spot = self._handle("open")
        self._drag(spot, (-30, 20))
        self.assertGreater(self.scene.objects[door].shape["settings"]["open"], 5.0)
        spot = self._handle("height")
        self._drag(spot, (0, -10))
        self.assertGreater(self.scene.objects[door].shape["settings"]["height"], 2.25)
        self.assertAlmostEqual(self.scene.objects[door].shape["settings"]["height"], self._rows(wall)[0][4], places=6)
        self.assertAlmostEqual(0.0, self._rows(wall)[0][3], places=6)
        self.assertEqual([], self.errors)
        for _step in range(3):
            self.assertTrue(self.window.engine.undo())
        np.testing.assert_allclose([[0, 1.5, 2.5, 0.0, 2.2]], self._rows(wall), atol=1e-5)

    def test_wall_squares_and_panel(self):
        wall = self._room()
        self.window.shape_drawing.stop()
        self.window.shape_sizer.toggle()
        self.assertTrue(self.window.tool_row.size.isEnabled())
        self._drag(self._handle("height"), (0, -15))
        settings = self.scene.objects[wall].modifiers[0]["parameters"]
        self.assertGreater(settings["height"], 3.2)
        self._drag(self._handle("thickness"), (-10, 6))
        self.assertNotEqual(0.2, self.scene.objects[wall].modifiers[0]["parameters"]["thickness"])
        self.window.modifier_stack.setCurrentIndex(0)
        panel = self.window.wall_panel
        panel.refresh()
        panel.fields["height"].setValue(4.0)
        panel.justify.setCurrentIndex(panel.justify.findData("left"))
        panel.justify.activated.emit(panel.justify.currentIndex())
        settings = self.scene.objects[wall].modifiers[0]["parameters"]
        self.assertEqual((4.0, "left"), (settings["height"], settings["justify"]))
        self.assertFalse(self.window.modifier_apply.isVisibleTo(self.window))
        self.assertEqual([], self.errors)

    def test_the_physics_note_warns_about_closed_doorways(self):
        import time
        wall = self._room()
        self._button("Door")
        self._click((-1.0, -2.1, 1.0))
        self.window.shape_drawing.stop()
        self.scene.set_object_selection([wall], wall)
        self.window.refresh_scene()
        panel = self.window.lod_tools.panel
        for kind, warned in (("hull", True), ("surface", False)):
            panel.shape.setCurrentIndex(panel.shape.findData(kind))
            panel.make.click()
            until = time.monotonic() + 30.0
            while time.monotonic() < until and "Land impact" not in panel.note.text():
                self.app.processEvents()
                time.sleep(0.01)
            self.assertIn("Land impact", panel.note.text())
            self.assertEqual(warned, "closes the doorways" in panel.note.text())
        self.assertEqual([], self.errors)

    def test_door_settings_unit_and_separate_button(self):
        self._room()
        self._button("Door")
        self._click((-1.0, -2.1, 1.0))
        self.window.shape_drawing.stop()
        panel = self.window.shape_panel
        panel.refresh()
        panel.fields["double"][1].setChecked(True)
        door = self.scene.active_object_id
        self.assertTrue(self.scene.objects[door].shape["settings"]["double"])
        self.window.units_combo.setCurrentIndex(self.window.units_combo.findData("cm"))
        self.assertAlmostEqual(300.0, self.window.wall_box.fields["height"].value())
        self.assertAlmostEqual(3.0, self.window.wall_box.settings()["height"])
        self.assertTrue(panel.separate.isVisibleTo(panel))
        before = len(self.scene.objects)
        panel.separate.click()
        self.assertEqual(before + 2, len(self.scene.objects))
        self.assertFalse(panel.separate.isVisibleTo(panel))
        self.assertEqual([], self.errors)

    def test_deleting_a_wall_says_what_goes_with_it(self):
        wall = self._room()
        self._button("Door")
        self._click((-1.0, -2.1, 1.0))
        from PySide6.QtWidgets import QMessageBox
        with patch("nexus_studio.qt_app.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes) as asked:
            self.window.delete_object_by_id(wall)
        self.assertIn("doors and windows", asked.call_args.args[2])
        self.assertFalse(self.scene.objects)


if __name__ == "__main__":
    unittest.main()
