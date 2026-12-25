# SPDX-License-Identifier: GPL-2.0-or-later
"""Roofs over closed lines, and roofs that follow the room they are on."""

from itertools import product
import math
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import patch

import nexus_studio  # noqa: F401  (settles the math library first)
import numpy as np

from nexus_studio.collada_export import export_collada
from nexus_studio.operations import OperationEngine, OperationError
from nexus_studio.roof_lines import area, crosses, gabled, normals, skeleton, tidy
from nexus_studio.roofs import DEFAULTS, KINDS, roof_pieces
from nexus_studio.scene import Material, Scene
from nexus_studio.viewport_render import object_bounds
from nexus_studio.walls import shown_scene, together
from tests.standalone.test_cuts import HAS_QT
from tests.standalone.test_walls import ROOM, _closed, _fit, _volume, _wall

OUTLINES = {
    "rectangle": [(0, 0), (6, 0), (6, 4), (0, 4)], "square": [(0, 0), (4, 0), (4, 4), (0, 4)],
    "L": [(0, 0), (8, 0), (8, 3), (4, 3), (4, 8), (0, 8)],
    "T": [(0, 0), (9, 0), (9, 3), (6, 3), (6, 7), (3, 7), (3, 3), (0, 3)],
    "U": [(0, 0), (9, 0), (9, 7), (6, 7), (6, 3), (3, 3), (3, 7), (0, 7)],
    "crooked": [(0, 0), (7, 1), (6, 5), (-1, 4)], "triangle": [(0, 0), (5, 0), (1, 4)],
    "round": [(4 * math.cos(math.tau * i / 24), 4 * math.sin(math.tau * i / 24)) for i in range(24)]}


def _settings(**values):
    return {**DEFAULTS, **values}


class LineTests(unittest.TestCase):
    def _check(self, points, found):
        points, spots, faces = tidy(points), np.array(found[0]), found[1]
        way, walls, total, edges = normals(points), found[2] if len(found) > 2 else (), 0.0, set()
        for side, face in enumerate(faces):
            for edge in zip(face, face[1:] + face[:1]):
                self.assertNotIn(edge, edges)
                edges.add(edge)
            if side in walls:
                continue
            total += area(spots[face][:, :2])
            np.testing.assert_allclose((spots[face][:, :2] - points[side]) @ way[side], spots[face][:, 2], atol=1e-3)
        self.assertAlmostEqual(1.0, total / area(points), places=4)
        for one, two in edges:
            self.assertTrue((two, one) in edges or two == (one + 1) % len(points))

    def test_slopes_cover_every_outline_once(self):
        for name, points in OUTLINES.items():
            with self.subTest(name):
                self._check(points, skeleton(tidy(points)))
                self._check(points, gabled(tidy(points)))

    def test_random_outlines(self):
        rng = random.Random(7)
        checked = 0
        while checked < 60:
            points = []
            count = rng.randint(3, 12)
            for index in range(count):
                turn, reach = math.tau * (index + 0.6 * rng.random()) / count, 2.0 + 4.0 * rng.random()
                points.append((reach * math.cos(turn), reach * math.sin(turn)))
            if crosses(np.array(points)):
                continue
            checked += 1
            self._check(points, skeleton(tidy(points)))
            self._check(points, gabled(tidy(points)))

    def test_which_sides_become_upright(self):
        self.assertEqual({1, 3}, gabled(tidy(OUTLINES["rectangle"]))[2])
        self.assertEqual({0, 2}, gabled(tidy(OUTLINES["rectangle"]), 1)[2])
        self.assertEqual(3, len(gabled(tidy(OUTLINES["T"]))[2]))
        self.assertEqual(set(), gabled(tidy(OUTLINES["round"]))[2])


class RoofTests(unittest.TestCase):
    def setUp(self):
        self.engine = OperationEngine(Scene())
        self.scene = self.engine.scene

    def _line(self, spots, closed=True, **settings):
        item = self.engine.execute("create_spline", {
            "name": "Roof", "closed": closed,
            "points": [((x, y, 0.0), "corner", (x, y, 0.0), (x, y, 0.0)) for x, y in spots]}).created_object_ids[0]
        self.engine.execute("roof_spline", {"object_id": item, **settings})
        return item

    def _roof(self, wall, **settings):
        return self.engine.execute("create_roof", {"wall_id": wall, "name": "Roof", "settings": settings}).created_object_ids[0]

    def test_every_roof_is_closed(self):
        for (name, points), kind, turn, over in product(OUTLINES.items(), KINDS, range(3), (0.0, 0.4)):
            with self.subTest(name, kind=kind, turn=turn, over=over):
                for piece in roof_pieces(np.array(points, dtype=float), _settings(kind=kind, turn=turn, overhang=over))[1]:
                    self.assertTrue(_closed(piece.faces))
                    self.assertGreater(_volume(piece.points, piece.faces), 0.0)

    def test_known_sizes(self):
        s = _settings(pitch=45.0, overhang=0.5, thickness=0.1)
        for kind, high in (("gable", 2.0), ("hip", 2.0), ("shed", 4.5), ("flat", 0.0)):
            shape, pieces = roof_pieces(np.array(OUTLINES["rectangle"], dtype=float), {**s, "kind": kind})
            self.assertAlmostEqual(high, max(shape.levels))
            self.assertAlmostEqual(0.0 if kind == "flat" else -0.5, min(shape.levels))
            slant = 1.0 if kind == "flat" else math.sqrt(2.0)
            self.assertAlmostEqual(7.0 * 5.0 * 0.1 * slant, _volume(pieces[0].points, pieces[0].faces), places=6)
        ends = roof_pieces(np.array(OUTLINES["rectangle"], dtype=float), s)[1][1:]
        self.assertEqual([0.8, 0.8], [round(_volume(piece.points, piece.faces), 6) for piece in ends])  # 4 x 2 / 2 x 0.2

    def test_wrong_lines_and_settings_are_refused(self):
        with self.assertRaises(OperationError):
            self._line(((0, 0), (4, 0), (4, 4)), False)
        with self.assertRaises(OperationError):
            self._line(((0, 0), (4, 4), (4, 0), (0, 4)))
        with self.assertRaises(OperationError):
            self._line(OUTLINES["U"], overhang=2.0)
        item = self._line(ROOM)
        for values in ({"kind": "round"}, {"pitch": 0.0}, {"pitch": 90.0}, {"thickness": 0.0}, {"overhang": -1.0},
                       {"materials": ["no", None, None]}, {"follow": True}):
            with self.assertRaises(OperationError, msg=values):
                self.engine.execute("roof_spline", {"object_id": item, **values})

    def test_a_roof_on_a_room_fits_and_follows_it(self):
        wall = _wall(self.engine)
        roof = self._roof(wall, overhang=0.0)
        low, high = object_bounds(self.scene, roof)
        np.testing.assert_allclose((-3.1, -2.1, 3.0), low, atol=1e-9)
        np.testing.assert_allclose((3.1, 2.1), high[:2], atol=1e-9)
        self.assertEqual(wall, self.scene.objects[roof].parent_id)
        self.engine.execute("wall_spline", {"object_id": wall, "height": 4.0, "thickness": 0.4})
        low, high = object_bounds(self.scene, roof)
        np.testing.assert_allclose((-3.2, -2.2, 4.0), low, atol=1e-9)
        self.engine.undo()
        self.assertAlmostEqual(3.0, object_bounds(self.scene, roof)[0][2])
        self.engine.redo()
        self.assertAlmostEqual(4.0, object_bounds(self.scene, roof)[0][2])
        with self.assertRaises(OperationError):
            self._roof(wall)  # it has one

    def test_only_closed_walls_get_a_roof(self):
        with self.assertRaises(OperationError):
            self._roof(_wall(self.engine, ((0, 0), (4, 0)), False))

    def test_while_dragging_only_a_copy_of_the_roof_changes(self):
        wall = _wall(self.engine)
        roof = self._roof(wall)
        before = list(self.scene.objects[roof].mesh.vertices)
        maker = self.scene.objects[wall].modifiers[0]
        self.scene.objects[wall].modifiers = [{**maker, "parameters": {**maker["parameters"], "height": 5.0}}]
        shown = shown_scene(self.scene)
        self.assertAlmostEqual(5.0, shown.objects[roof].mesh.vertices[0][2])
        self.assertEqual(before, self.scene.objects[roof].mesh.vertices)

    def test_following_ends_when_the_roof_is_edited_or_unlinked_and_can_come_back(self):
        wall = _wall(self.engine)
        roof = self._roof(wall)
        self.engine.execute("roof_spline", {"object_id": roof, "follow": False})
        self.engine.execute("wall_spline", {"object_id": wall, "height": 5.0})
        self.assertAlmostEqual(3.0, self.scene.objects[roof].mesh.vertices[0][2])
        self.engine.execute("roof_spline", {"object_id": roof, "follow": True})
        self.assertAlmostEqual(5.0, self.scene.objects[roof].mesh.vertices[0][2])
        self.engine.execute("fillet_spline_points", {"object_id": roof, "points": [0], "radius": 0.5})
        self.assertIsNone(self.scene.objects[roof].modifiers[0]["parameters"]["outline"])
        self.assertEqual(5, len(self.scene.objects[roof].spline["types"]))

    def test_moved_turned_and_copied_rooms_keep_their_roof(self):
        wall = _wall(self.engine)
        roof = self._roof(wall)
        self.assertEqual([wall, roof], together(self.scene, [wall]))
        obj = self.scene.objects[wall]
        obj.position, obj.rotation_degrees = (5.0, 0.0, 1.0), (0.0, 0.0, 30.0)
        self.engine.execute("wall_spline", {"object_id": wall, "height": 2.0})
        self.assertAlmostEqual(2.0, self.scene.objects[roof].mesh.vertices[0][2])
        made = self.engine.execute("copy_objects", {"object_ids": [wall], "count": 1, "value": (9.0, 0.0, 0.0)}).created_object_ids
        twin = next(item for item in made if item != wall and self.scene.objects[item].modifiers[0]["type"] == "roof")
        self.engine.execute("wall_spline", {"object_id": self.scene.objects[twin].parent_id, "height": 6.0})
        self.assertAlmostEqual(6.0, self.scene.objects[twin].mesh.vertices[0][2])
        self.assertAlmostEqual(2.0, self.scene.objects[roof].mesh.vertices[0][2])
        self.engine.execute("delete_object", {"object_id": wall})
        self.assertNotIn(roof, self.scene.objects)

    def test_materials_doors_saving_and_export(self):
        wall = _wall(self.engine)
        _fit(self.engine, wall)
        roof = self._roof(wall)
        names = [self.scene.add_material(Material(name=name)).id for name in ("Tiles", "Wood", "Plaster")]
        self.engine.execute("roof_spline", {"object_id": roof, "materials": names})
        mesh = self.scene.objects[roof].shown_mesh()
        mesh.validate()
        self.assertEqual(set(names), set(mesh.face_material_ids))
        again = Scene.from_dict(self.scene.to_dict())
        self.assertEqual(mesh.faces, again.objects[roof].shown_mesh().faces)
        with tempfile.TemporaryDirectory() as folder:
            path = export_collada(Path(folder) / "house.dae", again)
            self.assertIn("Tiles", path.read_text(encoding="utf-8"))
        self.engine.execute("convert_to_editable_poly", {"object_id": roof})
        self.engine.execute("wall_spline", {"object_id": wall, "height": 5.0})  # an edited roof stays as it is
        self.assertEqual(mesh.faces, self.scene.objects[roof].mesh.faces)

    def test_tiles_run_along_the_eaves_in_meters(self):
        shape, pieces = roof_pieces(np.array(OUTLINES["L"], dtype=float), DEFAULTS)
        for face, uv, part in zip(pieces[0].faces, pieces[0].uvs, pieces[0].parts):
            if part == "top":
                spots, flat = np.array(pieces[0].points)[list(face)], np.array(uv)
                for index in range(len(face)):
                    self.assertAlmostEqual(math.dist(spots[index], spots[index - 1]), math.dist(flat[index], flat[index - 1]), places=5)


@unittest.skipUnless(HAS_QT, "PySide6 is an optional desktop dependency")
class WindowTests(unittest.TestCase):
    from tests.standalone.test_walls import WindowTests as _base
    setUpClass, setUp, tearDown = classmethod(_base.setUpClass.__func__), _base.setUp, _base.tearDown
    _drag, _view, _at, _hover, _button = _base._drag, _base._view, _base._at, _base._hover, _base._button
    _click, _handle, _room = _base._click, _base._handle, _base._room
    del _base

    def _roofed(self, kind="gable"):
        wall = self._room()
        box = self.window.roof_box.types
        box.setCurrentIndex(box.findData(kind))
        self._button("Roof")
        self._hover(self._at((0.0, -2.1, 1.5)))
        self.assertIsNotNone(self.window.shape_drawing.roofing._drawn)
        self._click((0.0, -2.1, 1.5))
        self.assertEqual([], self.errors)
        roof = self.scene.active_object_id
        self.assertNotEqual(wall, roof)
        return wall, roof

    def _settings(self, item):
        return self.scene.objects[item].modifiers[0]["parameters"]

    def test_click_a_room_and_drag_the_squares(self):
        wall, roof = self._roofed("hip")
        self.assertEqual(("Roof", "hip"), (self.scene.objects[roof].name, self._settings(roof)["kind"]))
        self.window.shape_drawing.stop()
        self.window.shape_sizer.toggle()
        self.assertTrue(self.window.tool_row.size.isEnabled())
        self._drag(self._handle("pitch"), (0, -15))
        self.assertGreater(self._settings(roof)["pitch"], 32.0)
        self._drag(self._handle("overhang"), (-12, 8))
        self.assertNotAlmostEqual(0.4, self._settings(roof)["overhang"])
        self.assertEqual([], self.errors)
        with patch("nexus_studio.qt_app.QMessageBox.question") as asked:
            self.window.delete_object_by_id(wall)
        self.assertIn("with its roof?", asked.call_args.args[2])

    def test_draw_a_roof_beside_the_room(self):
        self.window._run("delete_object", {"object_id": self.box.id})
        self._view("perspective")
        self.canvas.state.distance = 16.0
        self._button("Roof")
        start, end = self._at((-2.0, -2.0, 0.0)), self._at((2.0, 1.0, 0.0))
        self._drag(start, (end[0] - start[0], end[1] - start[1]))
        obj = self.scene.objects[self.scene.active_object_id]
        self.assertEqual(("Roof", "rectangle", "roof"), (obj.name, obj.shape["kind"], obj.modifiers[0]["type"]))
        self.assertAlmostEqual(4.0, obj.shape["settings"]["width"], places=4)
        self.window.shape_drawing.stop()
        self.window.shape_sizer.toggle()
        self._drag(self._handle("width"), (12, 8))
        self.assertNotAlmostEqual(4.0, self.scene.objects[obj.id].shape["settings"]["width"], places=3)
        count = len(self.scene.objects)
        self._view("front")
        self._button("Roof")
        self._drag(self._at((0.0, 0.0, 0.0)), (60, -60))
        self.assertIn("Draw roofs", self.window.statusBar().currentMessage())
        self.assertEqual(count, len(self.scene.objects))
        self.assertEqual([], self.errors)

    def test_the_settings_of_a_roof(self):
        wall, roof = self._roofed()
        self.window.shape_drawing.stop()
        self.window.modifier_stack.setCurrentIndex(0)
        panel = self.window.roof_panel
        panel.refresh()
        faces = self.scene.objects[roof].shown_mesh().vertices
        panel.turn.click()
        self.assertNotEqual(faces, self.scene.objects[roof].shown_mesh().vertices)
        panel.pitch.setValue(45.0)
        panel.fields["thickness"].setValue(0.3 / self.window._unit_to_meters(self.window.display_unit))
        panel.ends.setChecked(False)
        s = self._settings(roof)
        self.assertEqual((1, 45.0, False), (s["turn"], s["pitch"], s["ends"]))
        self.assertAlmostEqual(0.3, s["thickness"], places=4)
        panel.kind.setCurrentIndex(panel.kind.findData("flat"))
        panel.kind.activated.emit(panel.kind.currentIndex())
        self.assertFalse(panel.form.isRowVisible(panel.pitch))
        self.assertTrue(panel.form.isRowVisible(panel.follow))
        panel.follow.setChecked(False)
        self.assertIsNone(self._settings(roof)["outline"])
        panel.follow.setChecked(True)
        self.assertIsNotNone(self._settings(roof)["outline"])
        self.assertFalse(self.window.modifier_apply.isVisibleTo(self.window))
        self.assertEqual([], self.errors)

    def test_a_closed_line_becomes_a_roof_from_its_menu(self):
        points = [((x, y, 0.0), "corner", (x, y, 0.0), (x, y, 0.0)) for x, y in ROOM]
        self.window._run("create_spline", {"name": "Line", "points": points, "closed": True})
        item = self.scene.active_object_id
        menu = self.window.object_context_menu(item)
        next(action for action in menu.actions() if action.text() == "Roof").trigger()
        self.assertEqual("roof", self.scene.objects[item].modifiers[0]["type"])
        self.assertEqual([], self.errors)


if __name__ == "__main__":
    unittest.main()
