# SPDX-License-Identifier: GPL-2.0-or-later
"""Editing a UV map by points, edges and polygons, and the UV Editor window around it."""

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np

from nexus_studio.operations import OperationEngine, OperationError, OperationRequest
from nexus_studio.scene import Scene
from nexus_studio.uv_edit import (
    UvEditError, UvLayout, aligned, aligned_to_edges, broken, packed, rescaled, straightened, transformed, welded,
)
from nexus_studio.uv_methods import lay_out
from nexus_studio.uvw_map import mapped, new_frame
from tests.standalone.test_uv_pictures import area
from tests.standalone.test_uv_unwrap import HAS_QT, WindowTests as _WindowTests


def grid(scene=None, rows=3):
    """A flat sheet of rows x rows polygons, its UV map filling the square."""
    from nexus_studio.scene import MeshData
    scene = scene or Scene()
    points = [(x / rows, y / rows, 0.0) for y in range(rows + 1) for x in range(rows + 1)]
    faces = [(i, i + 1, i + rows + 2, i + rows + 1) for y in range(rows) for i in range(y * (rows + 1), y * (rows + 1) + rows)]
    obj = scene._add_object("Sheet", MeshData(points, faces, {"UVMap": [[points[v][:2] for v in face] for face in faces]}, "UVMap"))
    return scene, obj


def layout_of(obj):
    return UvLayout(obj.mesh, obj.mesh.uv_maps["UVMap"])


class LayoutTests(unittest.TestCase):
    def test_joined_polygons_share_points_and_cut_ones_do_not(self):
        _scene, obj = grid()
        made = layout_of(obj)
        self.assertEqual((16, 24, 12, 1), (len(made.spots), len(made.edges), int(made.cut.sum()), len(made.pieces)))
        box = Scene().add_box("Box", (1.0, 1.0, 1.0)).mesh
        loose = UvLayout(box, mapped(box, new_frame(box, "box")))  # six sides on top of each other
        self.assertEqual((24, 24, 6), (len(loose.spots), len(loose.edges), len(loose.pieces)))

    def test_moving_a_polygon_takes_its_neighbors_along(self):
        _scene, obj = grid()
        made = layout_of(obj)
        points = made.points("polygon", {4})
        after = made.corners_uvs(transformed(made, points, (0.5, 0.5), offset=(0.1, 0.0)))
        moved = [index for index in range(9) if not np.allclose(after[index], obj.mesh.uv_maps["UVMap"][index])]
        self.assertEqual(list(range(9)), moved)
        self.assertEqual(1, len(UvLayout(obj.mesh, after).pieces))

    def test_break_loosens_and_weld_joins_again(self):
        scene, obj = grid()
        engine = OperationEngine(scene)
        made = layout_of(obj)
        cuts = broken(made, "polygon", {4})
        self.assertEqual(4, len(cuts))
        engine.execute_batch([OperationRequest("set_uv_seams", {"object_id": obj.id, "how": "add", "edges": made.model_edges(cuts)})])
        obj = scene.objects[obj.id]
        loose = layout_of(obj)
        self.assertEqual(2, len(loose.pieces))
        with self.assertRaises(UvEditError):
            broken(loose, "polygon", {4})
        spots = transformed(loose, loose.points("polygon", {4}), (0.5, 0.5), offset=(2.0, 0.0))
        engine.execute_batch([OperationRequest("move_uvs", {"object_id": obj.id, "map_name": "UVMap", **loose.change(spots)})])
        away = layout_of(scene.objects[obj.id])
        self.assertAlmostEqual(3.0 - 1.0 / 3.0, float(away.spots[:, 0].max()))
        spots, closing = welded(away, np.arange(len(away.spots)))
        engine.execute_batch([
            OperationRequest("move_uvs", {"object_id": obj.id, "map_name": "UVMap", **away.change(spots)}),
            OperationRequest("set_uv_seams", {"object_id": obj.id, "how": "remove", "edges": away.model_edges(closing)})])
        self.assertEqual(1, len(layout_of(scene.objects[obj.id]).pieces))

    def test_break_works_on_points_and_edges(self):
        _scene, obj = grid()
        made = layout_of(obj)
        middle = int(made.starts[4])  # a corner inside the sheet
        self.assertEqual(4, len(broken(made, "vertex", {middle})))
        self.assertEqual(1, len(broken(made, "edge", {middle})))

    def test_straighten_makes_a_neat_grid_of_a_crooked_patch(self):
        scene, obj = grid()
        made = layout_of(obj)
        wild = made.spots + 0.06 * np.sin(17.0 * made.spots[:, ::-1] + 1.0)
        turn = np.array(((np.cos(0.4), np.sin(0.4)), (-np.sin(0.4), np.cos(0.4))))
        crooked = UvLayout(obj.mesh, made.corners_uvs(wild @ turn))
        after = straightened(crooked, set(range(9)))
        self.assertEqual((4, 4), tuple(len(np.unique(after[:, axis].round(9))) for axis in (0, 1)))
        for before, corners in zip(crooked.uvs, crooked.corners_uvs(after)):
            self.assertGreater(area(corners) * area(before), 0.0)  # never mirrored
        self.assertTrue(np.allclose(np.ptp(after, axis=0), 1.0, atol=0.2))

    def test_straighten_says_why_not(self):
        ball = Scene().add_sphere("Ball", 1.0).mesh
        made = UvLayout(ball, lay_out(ball, "flatten")[0])
        with self.assertRaisesRegex(UvEditError, "four corners"):
            straightened(made, {index for index, face in enumerate(ball.faces) if len(face) == 3})
        pillar = Scene().add_cylinder("Pillar", 0.5, 2.0).mesh
        uvs = [[pillar.vertices[v][:2] for v in face] for face in pillar.faces]  # a closed ring
        with self.assertRaisesRegex(UvEditError, "closes on itself|on top of each other"):
            straightened(UvLayout(pillar, uvs), {index for index, face in enumerate(pillar.faces) if len(face) == 4})

    def test_align_turns_and_lines_up(self):
        _scene, obj = grid()
        made = layout_of(obj)
        tilted = UvLayout(obj.mesh, made.corners_uvs(transformed(made, np.arange(16), (0.5, 0.5), degrees=20.0)))
        edge = int(tilted.edge_at[int(tilted.starts[4])])
        level = aligned_to_edges(tilted, [edge])
        self.assertTrue(np.allclose(np.sort(level, axis=0), np.sort(made.spots, axis=0), atol=0.12))
        one, two = level[tilted.edges[edge]]
        self.assertAlmostEqual(0.0, min(abs(one - two)))
        self.assertAlmostEqual(0.0, float(np.ptp(aligned(tilted, np.array([1, 5]), 0)[[1, 5], 0])))

    def test_rescale_gives_every_piece_the_same_sharpness_and_pack_fits_the_square(self):
        box = Scene().add_box("Box", (1.0, 2.0, 3.0)).mesh
        made = UvLayout(box, mapped(box, new_frame(box, "box")))
        even = UvLayout(box, made.corners_uvs(rescaled(made)))
        flat = [abs(area(corners)) for corners in even.uvs]
        self.assertAlmostEqual(3.0, max(flat) / min(flat))  # 2 x 3 against 1 x 2 meters
        spots = packed(even, (), 0.02, True)
        self.assertGreaterEqual(spots.min(), 0.02 - 1e-9)
        self.assertLessEqual(spots.max(), 0.98 + 1e-9)
        boxes = [(spots[even.points("polygon", piece)].min(axis=0), spots[even.points("polygon", piece)].max(axis=0)) for piece in even.pieces]
        for index, (low, high) in enumerate(boxes):
            for other_low, other_high in boxes[:index]:
                self.assertTrue((high <= other_low + 1e-9).any() or (other_high <= low + 1e-9).any())

    def test_wrong_corners_are_refused(self):
        scene, obj = grid()
        engine = OperationEngine(scene)
        for corners, spots in (([99], [(0, 0)]), ([0, 0], [(0, 0), (1, 1)]), ([0], []), ([0], [(float("nan"), 0)])):
            with self.assertRaises(OperationError):
                engine.execute_batch([OperationRequest("move_uvs", {
                    "object_id": obj.id, "map_name": "UVMap", "corners": corners, "coordinates": spots})])



@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class WindowTests(unittest.TestCase):
    if HAS_QT:
        setUpClass = classmethod(_WindowTests.setUpClass.__func__)
        _open, tearDown = _WindowTests.setUp, _WindowTests.tearDown

    def setUp(self):
        self._open()
        window = self.window
        _scene, obj = grid(window.scene)
        self.item = obj.id
        window.scene.set_active(obj.id)
        window.refresh_scene()
        window.open_uv_editor()
        self.canvas, self.panel = window.uv_canvas, window.uv_canvas.panel
        self.canvas.resize(456, 456)  # the square is 400 pixels wide
        self.canvas.grab()
        self.canvas.resize(456, 456)

    def _uvs(self):
        return self.window.scene.objects[self.item].mesh.uv_maps["UVMap"]

    def _event(self, kind, spot, keys=None):
        from PySide6.QtCore import QEvent, QPointF, Qt
        from PySide6.QtGui import QMouseEvent
        left, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
        spot = QPointF(spot)
        types = {"press": (QEvent.Type.MouseButtonPress, left, left, self.canvas.mousePressEvent),
                 "move": (QEvent.Type.MouseMove, none, left, self.canvas.mouseMoveEvent),
                 "release": (QEvent.Type.MouseButtonRelease, left, none, self.canvas.mouseReleaseEvent)}
        name, button, held, act = types[kind]
        act(QMouseEvent(name, spot, spot, button, held, keys or Qt.KeyboardModifier.NoModifier))

    def _drag(self, start, dx=0, dy=0, keys=None):
        from PySide6.QtCore import QPointF
        self._event("press", start, keys)
        if dx or dy:
            self._event("move", start + QPointF(dx / 2, dy / 2), keys)
            self._event("move", start + QPointF(dx, dy), keys)
        self._event("release", start + QPointF(dx, dy), keys)

    def _at(self, u, v):
        return self.canvas._screen_point((u, v))

    def test_every_level_selects_by_click_ctrl_alt_and_rectangle(self):
        from PySide6.QtCore import Qt
        ctrl, alt = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.AltModifier
        spots = {"vertex": ((1 / 3, 1 / 3), (2 / 3, 1 / 3)), "edge": ((1 / 2, 1 / 3), (5 / 6, 1 / 3)),
                 "polygon": ((1 / 6, 1 / 6), (5 / 6, 5 / 6))}
        for level, (one, two) in spots.items():
            self.panel.levels[level].click()
            self.canvas.clear_uv_selection()
            self._drag(self._at(*one))
            first = len(self.canvas.selected_points())
            self.assertEqual({"vertex": 1, "edge": 2, "polygon": 4}[level], first)
            self._drag(self._at(*two), keys=ctrl)
            self.assertGreater(len(self.canvas.selected_points()), first)
            self._drag(self._at(*two), keys=alt)
            self.assertEqual(first, len(self.canvas.selected_points()))
            self._drag(self._at(-0.05, -0.05))
            self.assertEqual(0, len(self.canvas.selected_points()))
            self._drag(self._at(-0.05, -0.05), 440, -440)
            self.assertEqual(16, len(self.canvas.selected_points()))
        self.assertEqual(list(range(9)), self.window.scene.selected_face_indices)

    def test_a_point_is_dragged_with_all_its_polygons_as_one_step(self):
        before = self._uvs()
        self.panel.levels["vertex"].click()
        self.panel.tools["move"].click()
        self._drag(self._at(1 / 3, 1 / 3), 40, -20)
        after = self._uvs()
        moved = {(face, corner) for face in range(9) for corner in range(4)
                 if not np.allclose(before[face][corner], after[face][corner])}
        self.assertEqual(4, len(moved))
        for face, corner in moved:
            self.assertTrue(np.allclose((1 / 3 + 0.1, 1 / 3 + 0.05), after[face][corner]))
        self.window.undo()
        self.assertEqual([[*map(tuple, face)] for face in before], [[*map(tuple, face)] for face in self._uvs()])

    def test_the_freeform_frame_moves_sizes_and_turns(self):
        self.canvas.select_all_uv_faces()
        handles = dict(self.canvas._handles(self.canvas._box(self.canvas.layout_now().spots)))
        self._drag(handles["corner1"], -200, 200)  # half as large; the corner across stays
        low, high = (np.array(self._uvs()).reshape(-1, 2).min(axis=0), np.array(self._uvs()).reshape(-1, 2).max(axis=0))
        self.assertTrue(np.allclose((0, 0, 0.5, 0.5), (*low, *high)))
        self._drag(self._at(0.25, 0.25), 100, 0)
        self.assertAlmostEqual(0.25, float(np.array(self._uvs()).reshape(-1, 2)[:, 0].min()))
        first = np.array(self._uvs()).reshape(-1, 2)
        box = self.canvas._box(self.canvas.layout_now().spots)
        middle = box.center()
        self._event("press", handles_spot(self.canvas, "turn"))
        for spot in ((middle.x() + 80, middle.y() - 80), (middle.x() + 100, middle.y())):
            from PySide6.QtCore import QPointF
            self._event("move", QPointF(*spot))
        self._event("release", QPointF(middle.x() + 100, middle.y()))
        turned = np.array(self._uvs()).reshape(-1, 2) - first.mean(axis=0)
        first = first - first.mean(axis=0)
        self.assertTrue(np.allclose(np.abs(turned), np.abs(first[:, ::-1])))
        self.assertFalse(np.allclose(turned, first))
        self.assertEqual([], self.errors)

    def test_the_model_follows_and_escape_takes_it_back(self):
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtTest import QTest
        self.canvas.select_all_uv_faces()
        before = [list(map(tuple, face)) for face in self._uvs()]
        self._event("press", self._at(0.5, 0.4))
        self._event("move", self._at(0.5, 0.4) + QPointF(30, 0))
        self.assertNotEqual(before, [list(map(tuple, face)) for face in self._uvs()])
        QTest.keyClick(self.canvas, Qt.Key.Key_Escape)
        self.assertEqual(before, [list(map(tuple, face)) for face in self._uvs()])
        self._event("release", self._at(0.5, 0.4) + QPointF(30, 0))
        self.assertEqual(before, [list(map(tuple, face)) for face in self._uvs()])

    def test_break_drag_away_element_and_weld(self):
        self._drag(self._at(0.5, 0.5))
        self.panel.break_off.click()
        self.assertEqual(2, len(self.canvas.layout_now().pieces))
        self._drag(self._at(0.5, 0.45), 260, 0)
        self.assertEqual(8, sum(np.array(face)[:, 0].max() <= 1.0 + 1e-9 for face in self._uvs()))
        self.panel.element.click()
        self.canvas.clear_uv_selection()
        self._drag(self._at(1 / 6, 1 / 6))
        self.assertEqual(8, len(self.window.scene.selected_face_indices))
        self.panel.element.click()
        self.panel.levels["vertex"].click()
        self.canvas.select_all_uv_faces()
        self.panel.weld.click()
        self.assertEqual(1, len(self.canvas.layout_now().pieces))
        self.assertEqual([], self.window.scene.objects[self.item].mesh.seams)
        self.window.undo()
        self.assertEqual(2, len(self.canvas.layout_now().pieces))
        self.assertEqual([], self.errors)

    def test_the_buttons_beside_the_map(self):
        def shape():
            return np.array(self._uvs()).reshape(-1, 2).round(6).tolist()
        self._drag(self._at(1 / 6, 1 / 6))
        for made in (*self.panel.turns, *self.panel.mirrors, self.panel.across, self.panel.upright):
            before = shape()
            made.click()
            self.assertNotEqual(before, shape(), made.text())
            self.window.undo()
            self.assertEqual(before, shape(), made.text())
        self.panel.places[0].setValue(0.5)
        self.assertAlmostEqual(0.5, float(np.array(self._uvs()[0])[:, 0].mean()), places=4)
        self.window.undo()
        self.panel.pack.click()
        spots = np.array(self._uvs()).reshape(-1, 2)
        self.assertTrue(np.allclose((0.02, 0.98), (spots.min(), spots.max())))
        self.panel.rescale.click()
        self.canvas.select_all_uv_faces()
        self.panel.straight.click()
        self.panel.levels["edge"].click()
        self._drag(self._at(1 / 2, 1 / 3))
        self.assertTrue(self.panel.to_edge.isEnabled())
        self.panel.to_edge.click()
        self.assertEqual([], self.errors)
        self.canvas.clear_uv_selection()
        self.assertFalse(self.panel.break_off.isEnabled() or self.panel.to_edge.isEnabled())

    def test_the_checker_shows_on_the_model_and_is_never_kept(self):
        window = self.window
        before, assets = window.scene.to_dict(), dict(window._project_assets)
        window.uv_map_role.setCurrentIndex(window.uv_map_role.findData("checker"))
        shown = window._drawn_scene()
        worn = shown.materials[shown.objects[self.item].material_id].texture_maps["diffuse"]
        self.assertIn(worn, window._view_assets)
        image, error = window._cpu_texture_image(worn)
        self.assertEqual((1024, None), (image.width(), error))
        self.assertIsNotNone(self.canvas._material_map_preview(window.scene.objects[self.item])[0])
        window.refresh_scene()
        self.assertEqual("checker", window.uv_map_role.currentData())
        self.assertEqual((before, assets), (window.scene.to_dict(), window._project_assets))
        window.uv_window.close()
        self.assertIsNone(window._drawn_scene().objects[self.item].material_id)

    def test_drawing_with_every_tool_and_level(self):
        for tool in ("freeform", "move", "rotate", "scale", "stitch"):
            for level in ("vertex", "edge", "polygon"):
                self.panel.levels[level].click()
                self.canvas.select_all_uv_faces()
                self.window.set_uv_editor_tool(tool)
                self.assertFalse(self.canvas.grab().isNull())
                self.assertTrue(self.panel.tools[tool].isChecked())
        self.canvas.show_selected()
        self.window.scene.set_active(None)
        self.window.refresh_scene()
        self.assertFalse(self.canvas.grab().isNull())


def handles_spot(canvas, wanted):
    return next(spot for what, spot in canvas._handles(canvas._box(canvas.layout_now().spots)) if what == wanted)


del _WindowTests

if __name__ == "__main__":
    unittest.main()
