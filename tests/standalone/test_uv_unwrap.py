# SPDX-License-Identifier: GPL-2.0-or-later
"""Unwrapping with and without seams, Relax, Stitch, and AO maps."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import nexus_studio
import numpy as np

from nexus_studio.ao_bake import BakeError, bake
from nexus_studio.operations import OperationEngine, OperationError
from nexus_studio.scene import MeshData, Scene
from nexus_studio.uv_unwrap import (
    Cancelled, UnwrapError, carried_seams, pack_boxes, real_seams, relax, split_edges, unwrap,
)
from tests.standalone.test_cuts import HAS_QT
from tests.standalone.test_poly_tools import grid


def shape(kind="box", **settings):
    scene = Scene()
    made = {"box": lambda: scene.add_box("a", (1.0, 2.0, 3.0)), "sphere": lambda: scene.add_sphere("a", 1.0),
            "cylinder": lambda: scene.add_cylinder("a", 0.5, 2.0), "torus": lambda: scene.add_torus("a", 1.0, 0.3)}[kind]()
    return made.mesh


def areas(mesh, uvs):
    """(on the model, in the UV map with its sign) for every polygon."""
    real, flat = [], []
    for face, corners in zip(mesh.faces, uvs):
        spots, corners = np.array([mesh.vertices[index] for index in face]), np.array(corners)
        real.append(np.linalg.norm(sum(np.cross(spots[i] - spots[0], spots[i + 1] - spots[0])
                                       for i in range(1, len(face) - 1))) / 2)
        a, b = corners[1:-1] - corners[0], corners[2:] - corners[0]
        flat.append(float((a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]).sum()) / 2)
    return np.array(real), np.array(flat)


def room():
    """A floor of 4 by 4 with two walls of 3 high along x = 0 and y = 4."""
    return MeshData([(0, 0, 0), (4, 0, 0), (4, 4, 0), (0, 4, 0), (0, 4, 3), (4, 4, 3), (0, 0, 3)],
                    [(0, 1, 2, 3), (3, 2, 5, 4), (0, 3, 4, 6)])


class UnwrapTests(unittest.TestCase):
    def check(self, mesh, uvs, stretch):
        spots = np.array([spot for face in uvs for spot in face])
        self.assertGreaterEqual(spots.min(), 0.0)
        self.assertLessEqual(spots.max(), 1.0)
        real, flat = areas(mesh, uvs)
        self.assertTrue((flat > 0).all())
        share = flat / real * real.sum() / flat.sum()
        self.assertLess(float((np.abs(share - 1) * real).sum() / real.sum()), stretch)

    def overlap(self, mesh, uvs):
        return bake(mesh, uvs, size=256, directions=4).shared

    def test_auto_unwrap_lays_everything_out_once_and_at_one_scale(self):
        for kind, pieces, stretch in (("box", 6, 1e-6), ("cylinder", 6, 1e-3), ("sphere", None, 0.1), ("torus", None, 0.1)):
            with self.subTest(kind):
                mesh = shape(kind)
                uvs, facts = unwrap(mesh, automatic=True)
                self.check(mesh, uvs, stretch)
                self.assertLess(self.overlap(mesh, uvs), 0.01)
                self.assertEqual(0, facts["folded"])
                if pieces:
                    self.assertEqual(pieces, facts["pieces"])
                self.assertEqual(uvs, unwrap(mesh, automatic=True)[0])

    def test_seams_decide_where_a_box_opens(self):
        mesh = shape()
        uses = {}
        for index, face in enumerate(mesh.faces):
            for one, two in zip(face, face[1:] + face[:1]):
                uses.setdefault((min(one, two), max(one, two)), []).append(index)
        kept, reached = set(), {0}
        for edge, (one, two) in sorted(uses.items()):
            if (one in reached) != (two in reached):
                kept.add(edge)
                reached |= {one, two}
        while len(reached) < 6:
            for edge, (one, two) in sorted(uses.items()):
                if (one in reached) != (two in reached):
                    kept.add(edge)
                    reached |= {one, two}
        seams = set(uses) - kept  # the box unfolds when seven edges are cut
        uvs, facts = unwrap(mesh, seams, automatic=False)
        self.assertEqual({"pieces": 1, "added": 0, "folded": 0}, facts)
        self.check(mesh, uvs, 1e-6)
        self.assertEqual(seams, split_edges(mesh.faces, uvs))

    def test_a_piece_that_cannot_lie_flat_gets_more_cuts(self):
        mesh = shape("cylinder")
        rims = {edge for edge in mesh.edges if abs(mesh.vertices[edge[0]][2] - mesh.vertices[edge[1]][2]) < 1e-9}
        uvs, facts = unwrap(mesh, rims, automatic=False)
        self.assertEqual({"pieces": 3, "added": 1, "folded": 0}, facts)
        self.check(mesh, uvs, 0.01)
        # The side opens along one straight line.
        self.assertEqual(1, len(split_edges(mesh.faces, uvs) - rims))
        for kind in ("sphere", "torus"):
            mesh = shape(kind)
            uvs, facts = unwrap(mesh, (), automatic=False)
            self.assertEqual((1, 1), (facts["pieces"], facts["added"]))
            self.assertTrue((areas(mesh, uvs)[1] > 0).all())

    def test_points_stored_twice_still_belong_together(self):
        mesh = grid(6)
        loose = MeshData([mesh.vertices[index] for face in mesh.faces for index in face],
                         [tuple(range(4 * i, 4 * i + 4)) for i in range(len(mesh.faces))])
        self.assertEqual(1, unwrap(loose, automatic=True)[1]["pieces"])

    def test_odd_models(self):
        with self.assertRaises(UnwrapError):
            unwrap(MeshData([], []), automatic=True)
        fan = MeshData([(0, 0, 0), (0, 0, 1), (1, 0, 0), (-1, 0.2, 0), (0, 1, 0)], [(0, 1, 2), (0, 1, 3), (0, 1, 4)])
        self.assertEqual(3, unwrap(fan, automatic=True)[1]["pieces"])
        self.assertEqual(3, unwrap(fan, automatic=False)[1]["pieces"])
        flat = MeshData([(0, 0, 0), (1, 0, 0), (2, 0, 0), (0, 1, 0)], [(0, 1, 2), (0, 2, 3)])
        self.assertTrue(np.isfinite(np.array(unwrap(flat, automatic=True)[0])).all())
        with self.assertRaises(Cancelled):
            unwrap(shape("torus"), automatic=True, cancelled=lambda: True)

    def test_boxes_are_packed_without_overlap(self):
        rng = np.random.default_rng(3)
        sizes = [tuple(map(float, size)) for size in rng.uniform(0.05, 1.0, (40, 2))]
        scale, places = pack_boxes(sizes, 0.01)
        boxes = [(x, y, x + (size[turned] * scale), y + size[1 - turned] * scale)
                 for size, (x, y, turned) in zip(sizes, places)]
        for index, a in enumerate(boxes):
            self.assertTrue(min(a) >= 0.0099 and max(a) <= 0.9901)
            for b in boxes[:index]:
                self.assertTrue(a[2] <= b[0] + 1e-9 or b[2] <= a[0] + 1e-9 or a[3] <= b[1] + 1e-9 or b[3] <= a[1] + 1e-9)

    def test_relax_takes_out_stretch_and_leaves_the_rest_alone(self):
        mesh = grid(6)
        even = [[(mesh.vertices[index][0] / 10, mesh.vertices[index][1] / 10) for index in face] for face in mesh.faces]
        wave = lambda u, v: (u + 0.02 * np.sin(20 * v), v + 0.02 * np.sin(17 * u))
        bad = [[tuple(map(float, wave(*spot))) for spot in face] for face in even]

        def wrong(uvs):
            real, flat = areas(mesh, uvs)
            return float(np.abs(flat / real - (flat.sum() / real.sum())).mean())

        made = relax(mesh, bad, rounds=50)
        self.assertLess(wrong(made), 0.05 * wrong(bad))
        np.testing.assert_allclose(np.mean([s for f in made for s in f], axis=0), np.mean([s for f in bad for s in f], axis=0), atol=0.01)
        some = relax(mesh, bad, [14, 15, 20, 21], rounds=50)
        self.assertEqual([bad[i] for i in range(36) if i not in (14, 15, 20, 21)],
                         [some[i] for i in range(36) if i not in (14, 15, 20, 21)])
        self.assertEqual(set(), split_edges(mesh.faces, some))
        self.assertNotEqual(bad[14], some[14])
        held = relax(mesh, bad, rounds=50, hold_border=True)
        self.assertEqual(bad[0][0], held[0][0])
        mirrored = [[(1.0 - u, v) for u, v in face] for face in bad]
        self.assertTrue((areas(mesh, relax(mesh, mirrored))[1] < 0).all())


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.engine = OperationEngine(Scene())
        self.item = self._run("create_box", name="Box", dimensions=(1, 2, 3)).created_object_ids[0]

    def _run(self, operation, **values):
        return self.engine.execute(operation, values)

    @property
    def obj(self):
        return self.engine.scene.objects[self.item]

    def _unwrap(self):
        self._run("set_uv_layout", object_id=self.item, map_name="UVMap", uv_faces=unwrap(self.obj.mesh, automatic=True)[0])

    def test_stitch_moves_a_piece_against_its_neighbor(self):
        self._unwrap()
        mesh = self.obj.mesh
        self._run("set_uv_seams", object_id=self.item, how="add", edges=sorted(mesh.edges))
        edge = tuple(sorted(mesh.faces[0][:2]))
        before = split_edges(mesh.faces, mesh.uv_maps["UVMap"])
        self.assertEqual(12, len(before))
        self._run("stitch_uv_edge", object_id=self.item, map_name="UVMap", edge=edge)
        mesh = self.obj.mesh
        self.assertEqual(before - {edge}, split_edges(mesh.faces, mesh.uv_maps["UVMap"]))
        self.assertEqual(before - {edge}, set(mesh.seams))
        real, flat = areas(mesh, mesh.uv_maps["UVMap"])
        np.testing.assert_allclose(flat / flat.sum(), real / real.sum(), atol=1e-6)
        with self.assertRaisesRegex(OperationError, "joined already"):
            self._run("stitch_uv_edge", object_id=self.item, map_name="UVMap", edge=edge)
        while True:  # join all that can be joined: the box unfolds
            left = split_edges(self.obj.mesh.faces, self.obj.mesh.uv_maps["UVMap"])
            for edge in sorted(left):
                try:
                    self._run("stitch_uv_edge", object_id=self.item, map_name="UVMap", edge=edge)
                    break
                except OperationError as exc:
                    self.assertIn("same piece", str(exc))
            else:
                break
        self.assertEqual(7, len(left))

    def test_seams_survive_edits_undo_and_saving(self):
        edge = tuple(sorted(self.obj.mesh.faces[0][:2]))
        self._run("set_uv_seams", object_id=self.item, how="add", edges=[edge])
        ends = {self.obj.mesh.vertices[index] for index in edge}
        self._unwrap()
        self.assertEqual([edge], self.obj.mesh.seams)
        self._run("subdivide_edges", object_id=self.item, edges=[list(edge)], segments=2)
        seams = real_seams(self.obj.mesh)
        self.assertEqual(2, len(seams))
        points = [self.obj.mesh.vertices[index] for seam in seams for index in seam]
        self.assertEqual(ends, {spot for spot in points if points.count(spot) == 1})
        again = Scene.from_dict(self.engine.scene.to_dict())
        self.assertEqual(self.obj.mesh.seams, again.objects[self.item].mesh.seams)
        self.engine.undo()
        self.assertEqual([edge], self.obj.mesh.seams)
        self._run("set_uv_seams", object_id=self.item, how="remove", edges=[edge])
        self.assertEqual([], self.obj.mesh.seams)
        self.engine.undo()
        self._run("set_uv_seams", object_id=self.item, how="clear")
        self.assertEqual([], self.obj.mesh.seams)
        for wrong in ([], [(0, 99)], [("a", 1)]):
            with self.assertRaises(OperationError):
                self._run("set_uv_seams", object_id=self.item, how="add", edges=wrong)

    def test_seams_follow_renumbered_points(self):
        mesh = grid(3)
        seams = [(0, 1), (1, 2)]
        turned = MeshData(mesh.vertices[::-1], [tuple(15 - index for index in face) for face in mesh.faces[:-1]])
        self.assertEqual([(13, 14), (14, 15)], carried_seams(mesh.vertices, mesh.faces, seams, turned))

    def test_edit_poly_levels_keep_their_own_seams(self):
        edge = tuple(sorted(self.obj.mesh.faces[0][:2]))
        self._run("set_uv_seams", object_id=self.item, how="add", edges=[edge])
        self._run("add_edit_poly", object_id=self.item)
        self.assertEqual([edge], self.obj.mesh.seams)
        self._run("set_uv_seams", object_id=self.item, how="clear")
        self._run("open_modifier", object_id=self.item)
        self.assertEqual([edge], self.obj.mesh.seams)

    def test_an_ao_map_goes_when_its_uv_map_changes(self):
        self._unwrap()
        self._run("set_ao_map", object_id=self.item, asset_id="sha256:1")
        self.assertIn("sha256:1", self.engine.scene.asset_ids())
        self._run("rename_object", object_id=self.item, name="New")
        self.assertEqual("sha256:1", Scene.from_dict(self.engine.scene.to_dict()).objects[self.item].ao_map)
        self._run("transform_uv_map", object_id=self.item, map_name="UVMap", offset=(0.1, 0.0))
        self.assertIsNone(self.obj.ao_map)
        self.engine.undo()
        self.assertEqual("sha256:1", self.obj.ao_map)

    def test_layouts_that_do_not_fit_are_refused(self):
        for uvs in ([], [[(0, 0)] * 4] * 5, [[(0, float("nan"))] * 4] * 6):
            with self.assertRaises(OperationError):
                self._run("set_uv_layout", object_id=self.item, map_name="UVMap", uv_faces=uvs)
        self.assertEqual({}, self.obj.mesh.uv_maps)


class AoTests(unittest.TestCase):
    def test_a_ball_and_a_box_see_open_air_everywhere(self):
        for kind in ("sphere", "box"):
            mesh = shape(kind)
            made = bake(mesh, unwrap(mesh, automatic=True)[0], size=128, directions=64)
            self.assertGreaterEqual(int(made.pixels.min()), 253, kind)

    def test_corners_are_dark_and_open_floor_is_light(self):
        mesh = room()
        uvs = [[(x / 8, y / 8) for x, y in ((0, 0), (4, 0), (4, 4), (0, 4))],  # the floor, 32 pixels a meter
               [(0.6, 0.6), (0.9, 0.6), (0.9, 0.9), (0.6, 0.9)], [(0.6, 0.1), (0.9, 0.1), (0.9, 0.4), (0.6, 0.4)]]
        floor = lambda pixels: lambda x, y: int(pixels[255 - int(y * 32), int(x * 32)])
        at = floor(bake(mesh, uvs, size=256, directions=256).pixels)
        self.assertEqual(255, at(3.5, 0.5))
        self.assertLess(at(0.1, 1.0), 185)  # one wall hides half the sky, the far part of it less
        self.assertGreater(at(0.1, 1.0), 110)
        self.assertLess(at(0.1, 3.9), at(0.1, 1.0) - 30)  # and in the corner more
        self.assertLess(at(0.1, 1.0), at(0.5, 1.0))
        self.assertLess(at(0.5, 1.0), at(1.0, 1.0))
        self.assertLess(abs(at(0.3, 1.0) - at(3.0, 3.7)), 12)  # both walls count the same
        near = floor(bake(mesh, uvs, size=256, directions=256, reach=0.05).pixels)
        self.assertEqual(255, near(0.5, 1.0))
        self.assertLess(near(0.05, 1.0), 200)

    def test_flipped_scale_and_place_do_not_matter(self):
        mesh = room()
        uvs = unwrap(mesh, automatic=True)[0]
        plain = bake(mesh, uvs, size=64, directions=64).pixels.astype(int)
        turned = bake(mesh, uvs, np.array(((-1, 0, 0, 50), (0, 1, 0, -7), (0, 0, 1, 3), (0, 0, 0, 1.0))), size=64, directions=64)
        self.assertLess(np.abs(plain - turned.pixels).mean(), 4)

    def test_shared_places_repeats_and_missing_maps(self):
        mesh = shape()
        square = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]
        self.assertGreater(bake(mesh, [square] * 6, size=64, directions=8).shared, 0.9)
        moved = [[(u + 3, v - 2) for u, v in square]] * 6
        np.testing.assert_array_equal(bake(mesh, [square] * 6, size=64, directions=8).pixels,
                                      bake(mesh, moved, size=64, directions=8).pixels)
        for bad in ([[(u * 40, v * 40) for u, v in square]] * 6, [[(0.5, 0.5)] * 4] * 6, []):
            with self.assertRaises(BakeError):
                bake(mesh, bad, size=64, directions=8)
        with self.assertRaises(Cancelled):
            bake(mesh, [square] * 6, size=64, directions=8, cancelled=lambda: True)

    def test_the_math_library_cannot_crash_the_background_work(self):
        """OpenBLAS crashed in two threads at once until Nexus gave it one helper of its own."""
        self.assertTrue(nexus_studio)
        code = ("import nexus_studio, threading, time, numpy as np\nstop = time.time() + 3\n"
                "def work():\n    a, b = np.random.rand(400000, 3), np.random.rand(3, 2)\n"
                "    while time.time() < stop: a @ b\n"
                "helpers = [threading.Thread(target=work) for _ in range(4)]\n"
                "[helper.start() for helper in helpers]; [helper.join() for helper in helpers]; print('fine')")
        env = {key: value for key, value in os.environ.items() if key != "OPENBLAS_NUM_THREADS"}
        done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual((0, "fine"), (done.returncode, done.stdout.strip()), done.stderr[-500:])


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class WindowTests(unittest.TestCase):
    if HAS_QT:
        from tests.standalone import test_part_editing as _source
        _tests = _source.PartEditingWindowTests
        setUpClass = classmethod(_tests.setUpClass.__func__)
        setUp, tearDown = _tests.setUp, _tests.tearDown

    def _wait(self):
        from PySide6.QtWidgets import QApplication
        end = time.time() + 60
        while self.window.uv_tools.busy and time.time() < end:
            QApplication.processEvents()
            time.sleep(0.005)
        self.assertFalse(self.window.uv_tools.busy)

    def _box(self):
        window = self.window
        window._run("create_box", {"name": "Crate", "dimensions": (1.0, 1.0, 1.0)})
        window.uv_tools.size = 128
        return window.scene.active_object_id

    def _obj(self, item):
        return self.window.scene.objects[item]

    def test_one_click_makes_the_uv_map_and_the_ao_map(self):
        window, item = self.window, self._box()
        panel = window.uv_tools.ao_panel
        self.assertFalse(panel.save.isEnabled())
        panel.make.click()
        self._wait()
        self.assertEqual([], self.errors)
        obj = self._obj(item)
        self.assertEqual("UVMap", obj.mesh.active_uv_map)
        payload = window._project_assets[obj.ao_map]
        self.assertTrue(payload.startswith(b"\x89PNG"))
        self.assertEqual("ao", window.uv_map_role.currentData())
        image, error = window.uv_canvas._material_map_preview(obj)
        self.assertEqual((128, 128, None), (image.width(), image.height(), error))
        self.assertTrue(panel.save.isEnabled() and not panel.preview.pixmap().isNull())
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "shadow"
            with patch("nexus_studio.uv_tools.QFileDialog.getSaveFileName", return_value=(str(target), "")):
                panel.save.click()
            self.assertEqual(payload, target.with_name("shadow.png").read_bytes())
        window.undo()  # one step for both
        self.assertEqual((None, {}), (self._obj(item).ao_map, self._obj(item).mesh.uv_maps))
        self.assertFalse(panel.save.isEnabled())
        window.redo()
        self.assertEqual(obj.ao_map, self._obj(item).ao_map)
        window.uv_map_role.setCurrentIndex(window.uv_map_role.findData("diffuse"))
        self.assertEqual("diffuse", window.uv_canvas._map_role())

    def test_shadows_go_over_the_color_of_the_model(self):
        from PySide6.QtGui import QImage
        window, item = self.window, self._box()
        window._run("create_material", {"name": "Red", "material_id": "11111111-1111-4111-8111-111111111111",
                                        "diffuse_color": (1.0, 0.0, 0.0, 1.0)})
        window._run("assign_material", {"object_id": item, "material_id": "11111111-1111-4111-8111-111111111111"})
        window.uv_tools.make_ao_map()
        self._wait()
        for _time in range(2):  # over the color, then over the picture
            window.uv_tools.use_as_texture()
            material = window.scene.materials[self._obj(item).material_id]
            self.assertEqual("Crate with AO", material.name)
            color = QImage.fromData(window._project_assets[material.texture_maps["diffuse"]]).pixelColor(64, 64)
            self.assertGreater(color.red(), 200)
            self.assertEqual((0, 0), (color.green(), color.blue()))
        window.undo()
        window.undo()
        self.assertEqual("Red", window.scene.materials[self._obj(item).material_id].name)
        self.assertEqual([], self.errors)

    def test_seams_by_hand_then_unwrap_relax_and_stitch(self):
        from PySide6.QtGui import QImage, QPainter
        window, item = self.window, self._box()
        panel, tools = window.uv_tools.unwrap_panel, window.uv_tools
        window.command_tabs.setCurrentWidget(window.uv_material_scroll)
        self.assertFalse(panel.cut.isEnabled())
        panel.pick.click()
        self.assertEqual("edge", window.scene.selection_mode)
        self.assertIs(window.uv_material_scroll, window.command_tabs.currentWidget())
        mesh = self._obj(item).mesh
        sides = [edge for edge in sorted(mesh.edges) if mesh.vertices[edge[0]][2] == mesh.vertices[edge[1]][2]]
        window.scene.set_component_selection(item, "edge", sides)
        window.refresh_scene()
        panel.mark.click()
        self.assertEqual(sides, self._obj(item).mesh.seams)

        def drawn():
            image = QImage(500, 400, QImage.Format.Format_RGB32)
            image.fill(0)
            painter = QPainter(image)
            tools.draw(painter, self.canvas)
            painter.end()
            return bytes(image.constBits()).strip(b"\x00\xff") != b""

        self.assertTrue(drawn())
        panel.shown.setChecked(False)
        self.assertFalse(drawn())
        panel.shown.setChecked(True)
        panel.cut.click()
        self._wait()
        uvs = self._obj(item).mesh.uv_maps["UVMap"]
        self.assertEqual(9, len(split_edges(mesh.faces, uvs)))  # top, bottom, and one cut along the sides
        panel.relax.click()
        self._wait()
        self.assertEqual(9, len(split_edges(mesh.faces, self._obj(item).mesh.uv_maps["UVMap"])))
        panel.stitch.click()
        canvas = window.uv_canvas
        self.assertEqual("stitch", canvas.tool)
        canvas.grab()  # settles its size
        obj, _name, uvs = canvas._active_uv()
        border = next(item for item in canvas._borders(obj, uvs) if tuple(sorted(item[0])) in sides)
        ends = list(map(canvas._screen_point, border[1][0]))
        from PySide6.QtCore import QPointF, Qt
        middle = QPointF((ends[0].x() + ends[1].x()) / 2, (ends[0].y() + ends[1].y()) / 2)

        class Event:
            position = staticmethod(lambda: middle)
            button = staticmethod(lambda: Qt.MouseButton.LeftButton)
        canvas.mouseMoveEvent(Event)
        self.assertIsNotNone(canvas._stitch_over)
        canvas.mousePressEvent(Event)
        self.assertEqual([], self.errors)
        self.assertEqual(8, len(split_edges(mesh.faces, self._obj(item).mesh.uv_maps["UVMap"])))
        self.assertEqual(len(sides) - 1, len(self._obj(item).mesh.seams))
        obj, _name, uvs = canvas._active_uv()
        self.assertEqual(4, len(canvas._borders(obj, uvs)))  # only the piece that is still loose, not cuts within one
        canvas.set_tool("freeform")
        self.assertEqual([], self.errors)

    def test_reasons_are_told_and_cancel_changes_nothing(self):
        window, item = self.window, self._box()
        tools = window.uv_tools
        tools.unwrap_seams()
        tools.mark("add")
        tools.relax()
        tools.save_picture()
        self.assertEqual(4, len(self.errors))
        self.assertIn("no seams yet", self.errors[0])
        tools.make_ao_map()
        from PySide6.QtWidgets import QPushButton
        tools._dialog.findChild(QPushButton).click()
        self._wait()
        self.assertEqual((None, {}), (self._obj(item).ao_map, self._obj(item).mesh.uv_maps))
        tools.make_ao_map()
        window.engine.execute("rename_object", {"object_id": item, "name": "Other"})
        self._wait()
        self.assertIsNone(self._obj(item).ao_map)
        window.scene.set_active(None)
        window.refresh_scene()
        tools.make_ao_map()
        self.assertEqual(5, len(self.errors))

    def test_a_model_made_from_a_line_and_one_with_modifiers(self):
        window = self.window
        points = [[(x, y, 0.0), "corner", (x, y, 0.0), (x, y, 0.0)] for x, y in ((0, 0), (1, 0), (1, 1), (0, 1))]
        item = window._run("create_spline", {"name": "Wall", "points": points, "closed": True}).created_object_ids[0]
        window._run("extrude_spline", {"object_id": item, "amount": 1.0})
        window.uv_tools.size = 128
        window.uv_tools.make_ao_map()
        self._wait()
        self.assertIsNotNone(self._obj(item).ao_map, self.errors)
        box = self._box()
        window._run("set_object_modifiers", {"object_id": box, "modifiers": [
            {"id": "11111111-1111-4111-8111-111111111111", "name": "Mirror", "type": "mirror", "enabled": True,
             "parameters": {"axis": "X", "merge_distance": 0.0001}}]})
        window.uv_tools.make_ao_map()
        self._wait()
        self.assertIsNotNone(self._obj(box).ao_map, self.errors)


if __name__ == "__main__":
    unittest.main()
