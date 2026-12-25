# SPDX-License-Identifier: GPL-2.0-or-later
"""The methods of Auto Unwrap: Front, Back and Sides, Walk, Box, halves and Diamond."""

import math
import os
from pathlib import Path
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np

from nexus_studio.gpu_viewport import _polygon_triangles
from nexus_studio.scene import MeshData, Scene
from nexus_studio.smoothing import FaceLayout, face_normals
from nexus_studio.uv_methods import METHODS, lay_out
from nexus_studio.uv_unwrap import Cancelled, UnwrapError, split_edges
from tests.standalone.test_uv_unwrap import HAS_QT, WindowTests as _WindowTests

ARIAL = Path(r"C:\Windows\Fonts\arial.ttf")
ALL = [name for name, _label, _tip in METHODS]


def twice(mesh, uvs, size=512):
    """The share of the used texture that more than one polygon claims."""
    count = np.zeros((size, size), int)
    for face, corners in zip(mesh.faces, uvs):
        spots = np.array(corners) * size
        cut = [(0, 1, 2)] if len(face) == 3 else _polygon_triangles(np.array([mesh.vertices[v] for v in face]))
        for triangle in cut:
            p = spots[list(triangle)]
            low, high = np.floor(p.min(axis=0)).astype(int), np.ceil(p.max(axis=0)).astype(int)
            x, y = np.meshgrid(np.arange(low[0], high[0]) + 0.5, np.arange(low[1], high[1]) + 0.5)
            side = np.array([(b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0])
                             for a, b in zip(p, np.roll(p, -1, axis=0))])
            count[low[1]:high[1], low[0]:high[0]] += (side > 1e-6).all(axis=0) | (side < -1e-6).all(axis=0)
    return (count > 1).sum() / max(1, (count > 0).sum())


def area(corners):
    x, y = np.array(corners).T
    return float(x @ np.roll(y, -1) - y @ np.roll(x, -1)) / 2.0


def model(kind):
    scene = Scene()
    return {"box": lambda: scene.add_box("a", (1.0, 2.0, 3.0)), "ball": lambda: scene.add_sphere("a", 1.0),
            "tube": lambda: scene.add_cylinder("a", 0.5, 2.0)}[kind]().mesh


class MethodTests(unittest.TestCase):
    def check(self, mesh, uvs):
        spots = np.array([spot for corners in uvs for spot in corners])
        self.assertEqual([len(face) for face in mesh.faces], [len(corners) for corners in uvs])
        self.assertTrue(((spots >= 0.0) & (spots <= 1.0)).all())
        self.assertLess(twice(mesh, uvs), 0.002)
        self.assertGreater(min(area(corners) for corners in uvs), 0.0)  # nothing squashed or mirrored

    def test_every_method_gives_each_polygon_its_own_place(self):
        for kind in ("box", "ball", "tube"):
            mesh = model(kind)
            for method in ALL:
                with self.subTest(kind=kind, method=method):
                    uvs, facts = lay_out(mesh, method)
                    self.check(mesh, uvs)
                    self.assertEqual(uvs, lay_out(mesh, method)[0])
                    self.assertEqual(0, facts["folded"])

    def test_how_many_pieces(self):
        for kind, method, wanted in (("box", "walk_closest", 1), ("box", "walk_farthest", 1), ("box", "box", 6),
                                     ("box", "box_no_top", 6), ("ball", "back_front", 2), ("ball", "left_right", 2),
                                     ("ball", "top_bottom", 2), ("ball", "diamond", 4), ("tube", "sides", 3),
                                     ("tube", "walk_closest", 1)):
            with self.subTest(kind=kind, method=method):
                self.assertEqual(wanted, lay_out(model(kind), method)[1]["pieces"])

    def test_walking_keeps_the_size_and_form_of_every_polygon(self):
        for kind in ("box", "ball"):
            mesh = model(kind)
            uvs, _facts = lay_out(mesh, "walk_closest")
            ratios = []
            for face, corners in zip(mesh.faces, uvs):
                for a, b, c, d in zip(face, face[1:] + face[:1], corners, corners[1:] + corners[:1]):
                    ratios.append(math.dist(c, d) / math.dist(mesh.vertices[a], mesh.vertices[b]))
            self.assertLess(max(ratios) / min(ratios), 1.05)  # a ball has polygons that are not quite flat

    def test_box_no_top_keeps_top_and_bottom_small(self):
        mesh = model("box")
        uvs, _facts = lay_out(mesh, "box_no_top")
        normals = face_normals(np.array(mesh.vertices), FaceLayout(mesh.faces))
        sizes = {round(float(n[2])): area(c) for n, c in zip(normals, uvs)}
        self.assertLess(max(sizes[1], sizes[-1]), 0.05 * sizes[0])

    def test_seams_are_kept_while_walking(self):
        mesh = model("box")
        seam = sorted(mesh.edges)[0]
        self.assertIn(seam, split_edges(mesh.faces, lay_out(mesh, "walk_closest", [seam])[0]))

    def test_odd_models_and_cancel(self):
        for method in ALL:
            with self.subTest(method):
                with self.assertRaises(UnwrapError):
                    lay_out(MeshData([], []), method)
                sliver = MeshData([(0, 0, 0), (1, 0, 0), (2, 0, 0), (0, 1, 0)], [(0, 1, 2), (0, 2, 3)])
                self.assertTrue(np.isfinite(np.concatenate(lay_out(sliver, method)[0])).all())
                with self.assertRaises(Cancelled):
                    lay_out(model("ball"), method, cancelled=lambda: True)
        with self.assertRaises(UnwrapError):
            lay_out(model("box"), "other")

    def test_a_folded_surface_is_not_laid_over_itself(self):
        # a winding ramp: every step faces up, and the turns lie above each other
        points, faces = [], []
        for step in range(33):
            turn = step * math.pi / 8
            points += [(math.cos(turn), math.sin(turn), step * 0.1), (2 * math.cos(turn), 2 * math.sin(turn), step * 0.1)]
        for step in range(32):
            a = 2 * step
            faces.append((a, a + 1, a + 3, a + 2))
        mesh = MeshData([tuple(map(float, point)) for point in points], faces)
        for method in ("top_bottom", "box", "walk_closest", "sides"):
            with self.subTest(method):
                self.assertLess(twice(mesh, lay_out(mesh, method)[0]), 0.002)


@unittest.skipUnless(HAS_QT and ARIAL.is_file(), "Qt or Arial is not on this computer")
class TextTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def text(self, words="Nexus Studio"):
        from nexus_studio.text_geometry import create_text_mesh
        return create_text_mesh(ARIAL, words, 2.0, 0.1, "Text")

    def test_automatic_keeps_the_word_together(self):
        mesh = self.text()
        uvs, facts = lay_out(mesh, "auto")
        self.assertEqual("sides", facts["method"])
        self.assertLess(facts["pieces"], 25)
        self.assertLess(twice(mesh, uvs, 1024), 0.002)
        normals = face_normals(np.array(mesh.vertices), FaceLayout(mesh.faces))
        front = [index for index in range(len(mesh.faces)) if normals[index][1] < -0.9]
        spots = np.concatenate([uvs[index] for index in front])
        places = np.array([mesh.vertices[v] for index in front for v in mesh.faces[index]])[:, [0, 2]]
        scale = np.ptp(spots[:, 0]) / np.ptp(places[:, 0])
        moved = spots - places * scale  # upright, readable, and every letter at its own place
        self.assertLess(np.ptp(moved, axis=0).max(), 1e-9)
        others = np.concatenate([uvs[index] for index in range(len(uvs)) if index not in set(front)])
        self.assertLess(others[:, 1].max(), spots[:, 1].min())

    def test_the_sides_are_straight_strips(self):
        mesh = self.text("S")
        uvs, _facts = lay_out(mesh, "sides")
        for face, corners in zip(mesh.faces, uvs):
            kinds = [corner % 2 for corner in face]  # front points are even, back points odd
            if 0 < sum(kinds) < len(kinds):
                front = [spot[1] for spot, kind in zip(corners, kinds) if not kind]
                back = [spot[1] for spot, kind in zip(corners, kinds) if kind]
                self.assertAlmostEqual(front[0], front[1], places=9)
                self.assertAlmostEqual(back[0], back[1], places=9)
                self.assertGreater(front[0], back[0])

    def test_a_plain_box_stays_with_flatten(self):
        self.assertEqual("flatten", lay_out(model("box"), "auto")[1]["method"])
        self.assertEqual("flatten", lay_out(model("ball"), "auto")[1]["method"])


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class PanelTests(unittest.TestCase):
    if HAS_QT:
        setUpClass = classmethod(_WindowTests.setUpClass.__func__)
        setUp, tearDown = _WindowTests.setUp, _WindowTests.tearDown
        _wait, _box, _obj = _WindowTests._wait, _WindowTests._box, _WindowTests._obj

    def test_the_chosen_method_is_used_as_one_undo_step(self):
        window, item = self.window, self._box()
        panel = window.uv_tools.unwrap_panel
        self.assertEqual("auto", panel.method.currentData())
        self.assertFalse(panel.angle.isHidden())
        for method, cuts, label in (("walk_closest", 7, "Walk to closest face"), ("box", 12, "Box")):
            panel.method.setCurrentIndex(panel.method.findData(method))
            self.assertTrue(panel.angle.isHidden() and panel.about.text())
            panel.auto.click()
            self._wait()
            mesh = self._obj(item).mesh
            self.assertEqual(cuts, len(split_edges(mesh.faces, mesh.uv_maps["UVMap"])))
            self.assertTrue(window.statusBar().currentMessage().startswith(f"{label}: laid flat"))
        window.undo()
        window.undo()
        self.assertEqual({}, self._obj(item).mesh.uv_maps)
        self.assertEqual([], self.errors)


del _WindowTests

if __name__ == "__main__":
    unittest.main()
