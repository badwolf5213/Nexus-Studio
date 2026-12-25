# SPDX-License-Identifier: GPL-2.0-or-later
"""Several pictures on one object, and pictures that are never mirrored."""

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np

from nexus_studio.scene import Scene
from nexus_studio.smoothing import FaceLayout, face_normals
from nexus_studio.uv_pictures import fitted, with_picture
from tests.standalone.test_uv_unwrap import HAS_QT, WindowTests as _WindowTests


def area(corners):
    x, y = np.array(corners).T
    return float(x @ np.roll(y, -1) - y @ np.roll(x, -1)) / 2.0


class FitTests(unittest.TestCase):
    def test_every_side_of_a_box_shows_the_whole_picture_unmirrored(self):
        mesh = Scene().add_box("Box", (1.0, 2.0, 3.0)).mesh
        for chosen in (list(range(6)), [0], [1, 4]):
            made = fitted(mesh, chosen)
            self.assertEqual(set(chosen), set(made))
            for corners in made.values():
                self.assertAlmostEqual(1.0, area(corners))  # negative when mirrored

    def test_pictures_stand_upright_on_the_walls(self):
        mesh = Scene().add_box("Box", (1.0, 2.0, 3.0)).mesh
        normals = face_normals(np.array(mesh.vertices), FaceLayout(mesh.faces))
        for index, corners in fitted(mesh, list(range(6))).items():
            if abs(normals[index][2]) < 0.5:
                for vertex, (_u, v) in zip(mesh.faces[index], corners):
                    self.assertAlmostEqual(float(mesh.vertices[vertex][2] > 0.0), v)

    def test_a_picture_goes_once_around_a_pillar(self):
        mesh = Scene().add_cylinder("Pillar", 0.5, 2.0).mesh
        around = [index for index, face in enumerate(mesh.faces) if len(face) == 4]
        made = fitted(mesh, around)
        self.assertAlmostEqual(1.0, sum(map(area, made.values())), places=6)
        self.assertGreater(min(map(area, made.values())), 0.0)

    def test_parts_that_face_the_same_way_share_one_picture(self):
        scene = Scene()
        one = scene.add_box("One", (1.0, 1.0, 1.0)).mesh
        points = one.vertices + [(x + 3.0, y, z) for x, y, z in one.vertices]
        from nexus_studio.scene import MeshData
        mesh = MeshData(points, one.faces + [tuple(v + 8 for v in face) for face in one.faces])
        normals = face_normals(np.array(mesh.vertices), FaceLayout(mesh.faces))
        front = [index for index in range(12) if normals[index][1] < -0.5]
        self.assertAlmostEqual(0.5, sum(area(corners) for corners in fitted(mesh, front).values()))

    def test_a_ball_works_and_the_other_polygons_stay(self):
        scene = Scene()
        obj = scene.add_sphere("Ball", 1.0)
        first = with_picture(obj.mesh, [3])
        self.assertTrue(np.isfinite(np.concatenate(first)).all())
        obj.mesh.uv_maps, obj.mesh.active_uv_map = {"UVMap": first}, "UVMap"
        again = with_picture(obj.mesh, [10, 11])
        self.assertEqual([c for i, c in enumerate(first) if i not in (10, 11)],
                         [c for i, c in enumerate(again) if i not in (10, 11)])

    def test_box_projection_is_not_mirrored(self):
        scene = Scene()
        obj = scene.add_box("Box", (1.0, 2.0, 3.0))
        scene.create_planar_uv_map(obj.id, "UVMap", projection="box")
        for corners in obj.mesh.uv_maps["UVMap"]:
            self.assertAlmostEqual(1.0, area(corners))


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class WindowTests(unittest.TestCase):
    if HAS_QT:
        setUpClass = classmethod(_WindowTests.setUpClass.__func__)
        setUp, tearDown = _WindowTests.setUp, _WindowTests.tearDown
        _box, _obj = _WindowTests._box, _WindowTests._obj

    def _put(self, item, faces, path):
        window = self.window
        window.scene.set_component_selection(item, "face", faces)
        window.refresh_scene()
        with patch("nexus_studio.qt_app.QFileDialog.getOpenFileName", return_value=(str(path), "")):
            window.put_picture_button.click()

    def test_two_pictures_on_one_object(self):
        from PySide6.QtGui import QColor, QImage
        window, item = self.window, self._box()
        self.assertEqual("Put Picture on Object…", window.put_picture_button.text())
        window.selection_mode.setCurrentIndex(window.selection_mode.findData("face"))
        window.put_picture_button.click()  # nothing selected yet: it only says what to do
        self.assertEqual("Put Picture on Selected Polygons…", window.put_picture_button.text())
        self.assertIn("Click the polygons", window.statusBar().currentMessage())
        with tempfile.TemporaryDirectory() as folder:
            paths = []
            for name in ("red", "blue"):
                image = QImage(8, 8, QImage.Format.Format_RGB32)
                image.fill(QColor(name))
                paths.append(Path(folder) / f"{name}.png")
                self.assertTrue(image.save(str(paths[-1])))
            self._put(item, [0], paths[0])
            self._put(item, [1, 2], paths[1])
            self._put(item, [3], paths[0])  # the same picture again
            broken = Path(folder) / "broken.png"
            broken.write_text("no picture")
            before = window.scene.to_dict()
            self._put(item, [4], broken)
        self.assertIn("could not be used", self.errors.pop())
        self.assertEqual(before["materials"], window.scene.to_dict()["materials"])
        worn = self._obj(item).mesh.face_material_ids
        names = [window.scene.materials[one].name if one else None for one in worn]
        self.assertEqual(["red", "blue", "blue", "red", None, None], names)
        self.assertEqual(2, len(window.scene.materials))
        self.assertEqual(2, len(window._project_assets))
        self.assertEqual("UVMap", self._obj(item).mesh.active_uv_map)
        for _step in range(3):  # one undo step each
            window.undo()
        self.assertEqual(({}, {}), (self._obj(item).mesh.uv_maps, window.scene.materials))
        self.assertEqual([], self.errors)


del _WindowTests

if __name__ == "__main__":
    unittest.main()
