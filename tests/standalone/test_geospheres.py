# SPDX-License-Identifier: GPL-2.0-or-later
"""Balls without poles, domes, and the small buttons of the number boxes."""

import importlib.util
import json
import unittest

import numpy as np

from nexus_studio.geospheres import TYPES, face_count
from nexus_studio.operations import OperationEngine
from nexus_studio.scene import Scene, SceneError
from nexus_studio.shapes import readable_record
from tests.standalone import test_shape_drawing

HAS_QT = importlib.util.find_spec("PySide6") is not None


def ball(kind="geosphere", **settings):
    return Scene().add_shape(kind, "Ball", {"radius": 2.0, **settings})


class GeoSphereTests(unittest.TestCase):
    def closed(self, mesh):
        """Every edge belongs to two polygons that go opposite ways, the ball is in one piece and faces outward."""
        edges = [pair for face in mesh.faces for pair in zip(face, (*face[1:], face[0]))]
        self.assertEqual(len(edges), len(set(edges)))
        self.assertEqual(set(edges), {(b, a) for a, b in edges})
        self.assertEqual(2, len(mesh.vertices) - len(edges) // 2 + len(mesh.faces))
        points = np.array(mesh.vertices)
        self.assertEqual(len(points), len(np.unique(np.round(points, 9), axis=0)))
        volume = sum(np.dot(points[face[0]], np.cross(points[face[i]], points[face[i + 1]])) / 6
                     for face in mesh.faces for i in range(1, len(face) - 1))
        self.assertGreater(volume, 0.0)
        return points, volume

    def test_every_type_is_a_closed_ball_and_a_closed_dome(self):
        for _label, kind in TYPES:
            for segments in (1, 2, 3, 4, 7):
                with self.subTest(kind=kind, segments=segments):
                    whole = ball(type=kind, segments=segments).mesh
                    points, volume = self.closed(whole)
                    self.assertEqual(face_count(kind, segments), len(whole.faces))
                    away = np.linalg.norm(points, axis=1)
                    self.assertAlmostEqual(2.0, away.max())
                    self.assertGreater(away.min(), 1.97)
                    points, half = self.closed(ball(type=kind, segments=segments, dome=True).mesh)
                    self.assertEqual(0.0, points[:, 2].min())
                    if kind != "tetra":  # the only one that is not the same above and below
                        self.assertAlmostEqual(volume / 2, half)

    def test_honeycomb_cells_are_flat(self):
        for dome in (False, True):
            mesh = ball(type="honeycomb", segments=5, dome=dome).mesh
            points = np.array(mesh.vertices)
            for face in mesh.faces:
                spots = points[list(face)]
                self.assertLess(np.linalg.svd(spots - spots.mean(axis=0))[1][2], 1e-9)
        corners = [len(face) for face in ball(type="honeycomb", segments=5).mesh.faces]
        self.assertEqual((12, 240), (corners.count(5), corners.count(6)))

    def test_a_sphere_can_be_cut_to_a_dome(self):
        for percent in (10.0, 50.0, 95.0):
            obj = ball("sphere", hemisphere=percent)
            points, _volume = self.closed(obj.mesh)
            self.assertAlmostEqual(4.0 * percent / 100.0 - 2.0, points[:, 2].min())
            self.assertAlmostEqual(2.0, points[:, 2].max())
        with self.assertRaises(SceneError):
            ball("sphere", hemisphere=96.0)

    def test_spheres_from_older_projects_stay_the_same(self):
        obj = ball("sphere")
        record = json.loads(json.dumps(obj.shape))
        del record["settings"]["hemisphere"]
        self.assertEqual(obj.shape, readable_record(record))

    def test_the_type_can_be_changed_later_and_undone(self):
        engine = OperationEngine(Scene())
        item, = engine.execute("create_shape", {"kind": "geosphere", "name": "Dome", "settings": {}}).created_object_ids
        engine.execute("set_shape", {"object_id": item, "settings": {"type": "honeycomb", "dome": True}})
        self.assertEqual("honeycomb", engine.scene.shape_settings(item)[1]["type"])
        engine.undo()
        self.assertEqual(320, len(engine.scene.objects[item].mesh.faces))
        with self.assertRaisesRegex(ValueError, "polygons"):
            engine.execute("set_shape", {"object_id": item, "settings": {"segments": 128}})


@unittest.skipUnless(HAS_QT, "PySide6 is an optional desktop dependency")
class WindowTests(unittest.TestCase):
    _tests = test_shape_drawing.ShapeDrawingTests
    setUpClass = classmethod(_tests.setUpClass.__func__)
    setUp, tearDown, _drag, _view, _at, _hover = (
        _tests.setUp, _tests.tearDown, _tests._drag, _tests._view, _tests._at, _tests._hover)
    _draw, _new, _button = _tests._draw, _tests._new, _tests._button

    def test_the_button_draws_one_and_modify_offers_its_settings(self):
        self._view("perspective")
        self._button("GeoSphere")
        self._draw((0, 0, 0), (1, 0, 0))
        obj = self._new()
        self.assertTrue(obj.name.startswith("GeoSphere"))
        panel = next(p for p in vars(self.window).values() if hasattr(p, "fields") and "dome" in getattr(p, "fields"))
        choice = panel.fields["type"][1]
        choice.setCurrentIndex(choice.findData("honeycomb"))
        choice.activated.emit(choice.currentIndex())
        panel.fields["dome"][1].click()
        settings = self.scene.shape_settings(obj.id)[1]
        self.assertEqual(("honeycomb", True), (settings["type"], settings["dome"]))
        self.window.draw_in_view.setChecked(False)
        self._button("GeoSphere")
        self.assertEqual(1.0, self.scene.shape_settings(self._new().id)[1]["radius"])
        self.assertEqual([], self.errors)

    def test_the_square_cuts_a_sphere(self):
        self._view("front")
        item, = self.window._run("create_shape", {"kind": "sphere", "name": "Ball", "settings": {}}).created_object_ids
        self.scene.set_active(item)
        self.window.refresh_scene()
        if not self.window.shape_sizer.on:
            self.window.shape_sizer.toggle()
        spot = next(found[1] for found in self.window.shape_sizer.handles(self.canvas) if found[0].key == "hemisphere")
        self._drag(spot, (0, -15))
        settings = self.scene.shape_settings(item)[1]
        self.assertGreater(settings["hemisphere"], 0.0)
        self.assertEqual(0.5, settings["radius"])

    def test_number_boxes_have_less_on_the_left_and_more_on_the_right(self):
        from pathlib import Path
        import re
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QStyle, QStyleOptionSpinBox
        field = self.window.dimensions[0]
        for light in (False, True):
            self.window.set_light_mode(light)
            pictures = re.findall(r'-arrow[^{}]*\{ image: url\("([^"]+)"\)', self.window.styleSheet())
            self.assertTrue(any("more" in path for path in pictures) and any("less" in path for path in pictures))
            for path in pictures:
                self.assertTrue(Path(path).is_file(), path)
            field.resize(120, 30)
            option = QStyleOptionSpinBox()
            field.initStyleOption(option)
            less, more, text = (field.style().subControlRect(QStyle.ComplexControl.CC_SpinBox, option, part, field) for part in (
                QStyle.SubControl.SC_SpinBoxDown, QStyle.SubControl.SC_SpinBoxUp, QStyle.SubControl.SC_SpinBoxEditField))
            self.assertLess(text.right(), less.center().x())
            self.assertLess(less.right(), more.left())
            for part, change in ((less, -0.1), (more, 0.1)):
                before = field.value()
                QTest.mouseClick(field, Qt.MouseButton.LeftButton, pos=QPoint(part.center().x(), 15))
                self.assertAlmostEqual(change, field.value() - before)


if __name__ == "__main__":
    unittest.main()
