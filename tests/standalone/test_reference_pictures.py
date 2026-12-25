# SPDX-License-Identifier: GPL-2.0-or-later
"""Reference pictures: where they stand, saving, undo, dragging, true size, and how they are painted."""

import hashlib
import json
import math
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from nexus_studio import reference_pictures as pictures
from nexus_studio.obj_io import export_obj
from nexus_studio.operations import OperationEngine, OperationError
from nexus_studio.project_format import NexusFormatError
from nexus_studio.scene import Scene, SceneError
from nexus_studio.scene_project import load_scene_project, save_scene_project
from nexus_studio.viewport import _default_view
from nexus_studio.viewport_render import project_world_point, view_axes
from tests.standalone import test_line_models
from tests.standalone.test_line_models import HAS_QT


class PictureTests(unittest.TestCase):
    def setUp(self):
        self.engine = OperationEngine(Scene())
        self.scene = self.engine.scene

    def _add(self, side="front", aspect=2.0, name="car", asset="sha256:a"):
        done = self.engine.execute("add_reference_picture", {"name": name, "asset_id": asset, "side": side,
                                                             "aspect": aspect})
        return done.details["picture_id"]

    def _change(self, item, **settings):
        self.engine.execute("change_reference_picture", {"picture_id": item, "settings": settings})
        return self.scene.reference_pictures[item]

    def test_sides_match_the_cameras_and_corners_look_right(self):
        for side in pictures.SIDES:
            with self.subTest(side):
                state = _default_view(side)
                self.assertEqual(view_axes(state), pictures.SIDES[side])
                item = self.scene.reference_pictures[self._add(side)]
                a, b, c, d = (project_world_point(state, 400, 400, spot)[0] for spot in pictures.corners(item))
                self.assertLess(a[0], b[0])  # left of
                self.assertAlmostEqual(a[1], b[1])
                self.assertLess(b[1], c[1])  # above
                self.assertAlmostEqual(c[1], d[1])
                turned = self._change(item.id, rotation=90.0)
                a, b, *_rest = (project_world_point(state, 400, 400, spot)[0] for spot in pictures.corners(turned))
                self.assertAlmostEqual(a[0], b[0])
                self.assertGreater(a[1], b[1])  # counterclockwise: its top now points left

    def test_first_picture_stands_on_the_floor_and_the_next_ones_match_its_height(self):
        front = self.scene.reference_pictures[self._add("front", 0.5)]
        self.assertEqual((1.0, 2.0, (0.0, 0.5, 1.0)), (front.width, front.height, front.center))
        self._change(front.id, center=(0.0, 0.5, 1.6), width=1.6)
        left = self.scene.reference_pictures[self._add("left", 3.0)]
        self.assertAlmostEqual(3.2, left.height)
        self.assertAlmostEqual(1.6, left.center[2])
        self.assertGreater(left.center[0], 0.0)  # behind the model, seen from the left

    def test_a_picture_covers_the_model_and_stands_behind_it(self):
        self.engine.execute("create_box", {"name": "b", "dimensions": (2.0, 6.0, 1.0)})
        for side in pictures.SIDES:
            item = self.scene.reference_pictures[self._add(side, 1.5)]
            self.engine.undo()
            right, up, away = pictures.SIDES[side]
            wide, tall = (abs(sum(a * b for a, b in zip((2, 6, 1), axis))) for axis in (right, up))
            self.assertGreaterEqual(item.width, wide - 1e-9)
            self.assertGreaterEqual(item.height, tall - 1e-9)
            deep = abs(sum(a * b for a, b in zip((2, 6, 1), away)))
            self.assertGreaterEqual(sum(a * b for a, b in zip(item.center, away)), deep / 2 - 1e-9)

    def test_undo_redo_and_nothing_on_the_model_side_changes(self):
        self.engine.execute("create_box", {"name": "b", "dimensions": (1.0, 1.0, 1.0)})
        plain = self.scene.to_dict()
        self.assertNotIn("reference_pictures", plain)  # projects without pictures stay as they were
        item = self._add()
        self._change(item, opacity=0.3, flipped=True)
        self.assertEqual(plain["objects"], self.scene.to_dict()["objects"])
        after = self.scene.to_dict()
        self.engine.undo()
        self.assertEqual(0.7, self.scene.reference_pictures[item].opacity)
        self.engine.undo()
        self.assertEqual({}, self.scene.reference_pictures)
        self.engine.redo()
        self.engine.redo()
        self.assertEqual(after, self.scene.to_dict())
        self.engine.execute("remove_reference_picture", {"picture_id": item})
        self.assertEqual({}, self.scene.reference_pictures)
        self.engine.undo()
        self.assertTrue(self.scene.reference_pictures[item].flipped)

    def test_wrong_values_are_refused_and_change_nothing(self):
        item = self._add()
        before = self.scene.to_dict()
        for settings in ({}, {"id": item}, {"asset_id": "x"}, {"aspect": 1.0}, {"nonsense": 1}, {"width": 0.0},
                         {"width": "3"}, {"width": True}, {"opacity": 0.0}, {"opacity": 1.5}, {"side": "above"},
                         {"side": ["front"]}, {"center": (0, 0)}, {"center": (0, 0, 1e9)}, {"flipped": 1}, {"name": " "}):
            with self.subTest(settings), self.assertRaises(OperationError):
                self._change(item, **settings)
            self.assertEqual(before, self.scene.to_dict())
        with self.assertRaises(OperationError):
            self._change("missing", opacity=0.5)
        with self.assertRaises(OperationError):
            self._add(aspect=0.0)
        for spoiled in ("nope", [3], [{"id": item}], [before["reference_pictures"][0]] * 2):
            with self.subTest(spoiled), self.assertRaises(SceneError):
                Scene.from_dict({**before, "reference_pictures": spoiled})

    def test_lock_stops_moving_until_it_is_off(self):
        item = self._add()
        self._change(item, locked=True)
        for settings in ({"center": (0, 0, 0)}, {"width": 3.0}, {"rotation": 5.0}):
            with self.assertRaisesRegex(OperationError, "locked"):
                self._change(item, **settings)
        self._change(item, opacity=0.5, flipped=True)
        self.assertEqual(3.0, self._change(item, locked=False, width=3.0).width)

    def test_which_view_shows_what(self):
        front, left = self._add("front"), self._add("left")
        def seen(view):
            return [item.id for item in pictures.shown_in(self.scene.reference_pictures.values(), view)]
        self.assertEqual([[front], [front], [left], [left], [], [], []],
                         [seen(view) for view in ("front", "back", "left", "right", "top", "bottom", "perspective")])
        back = self._add("back")
        self.assertEqual(([front], [back]), (seen("front"), seen("back")))
        self._change(back, visible=False)
        self.assertEqual([front], seen("back"))
        self._change(left, perspective=True)
        self.assertEqual([left], seen("perspective"))

    def test_saved_with_the_project_and_never_exported(self):
        self.engine.execute("create_box", {"name": "b", "dimensions": (1.0, 1.0, 1.0)})
        item = self._add(asset="sha256:" + "a" * 64)
        self._change(item, rotation=12.5, in_front=True)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "p.nexus"
            with self.assertRaisesRegex(NexusFormatError, "missing from the project"):
                save_scene_project(path, name="p", scene=self.scene)
            payload = b"not really a picture"
            asset = f"sha256:{hashlib.sha256(payload).hexdigest()}"
            self.engine.execute("remove_reference_picture", {"picture_id": item})
            item = self._add(asset=asset)
            self._change(item, rotation=12.5, in_front=True)
            save_scene_project(path, name="p", scene=self.scene, assets={asset: payload}, media_types={asset: "image/png"})
            opened = load_scene_project(path)
            self.assertEqual(self.scene.reference_pictures, opened.scene.reference_pictures)
            self.assertEqual(payload, opened.metadata.read_asset(asset))
            with_picture, without = Path(folder) / "a.obj", Path(folder) / "b.obj"
            export_obj(with_picture, self.scene)
            self.engine.execute("remove_reference_picture", {"picture_id": item})
            export_obj(without, self.scene)
            self.assertEqual(without.read_text().replace("b.mtl", "a.mtl"), with_picture.read_text())
        json.dumps(self.scene.to_dict())


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class PictureWindowTests(unittest.TestCase):
    _tests = test_line_models.LineModelWindowTests
    setUpClass = classmethod(_tests.setUpClass.__func__)
    _drag, _view, _at, _hover, _click, _pull, _paint, _right_click = (
        _tests._drag, _tests._view, _tests._at, _tests._hover, _tests._click, _tests._pull,
        _tests._paint, _tests._right_click)

    def setUp(self):
        self._tests.setUp(self)
        self.folder = tempfile.TemporaryDirectory()
        self.tool, self.row = self.window.picture_tools, self.window.tool_row

    def tearDown(self):
        self.folder.cleanup()
        self._tests.tearDown(self)

    def _image(self, width=40, height=20, name="car.png"):
        """Left half red, right half blue, with a green row at the top."""
        from PySide6.QtGui import QColor, QImage, QPainter
        image = QImage(width, height, QImage.Format.Format_RGB32)
        image.fill(QColor(255, 0, 0))
        painter = QPainter(image)
        painter.fillRect(width // 2, 0, width, height, QColor(0, 0, 255))
        painter.fillRect(0, 0, width, height // 4, QColor(0, 255, 0))
        painter.end()
        path = str(Path(self.folder.name) / name)
        self.assertTrue(image.save(path))
        return path

    def _add(self, side="top", **more):
        self.tool.add(side, self._image(**more))
        self.assertEqual([], self.errors)
        return self.tool.picture()

    def _key(self, key):
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtGui import QKeyEvent
        self.canvas.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier))

    def _picture_only(self, front=None):
        from PySide6.QtGui import QColor, QImage, QPainter
        image = QImage(self.canvas.width(), self.canvas.height(), QImage.Format.Format_RGB32)
        image.fill(QColor(0, 0, 0))
        painter = QPainter(image)
        for wanted in ((False, True) if front is None else (front,)):
            self.tool.paint(painter, self.canvas, wanted)
        painter.end()
        return image

    def _color(self, image, picture, x, y):
        across, high, _away = pictures.axes(picture)
        spot = tuple(c + x * a + y * h for c, a, h in zip(picture.center, across, high))
        color = image.pixelColor(*(round(value) for value in self._at(spot)))
        return color.red(), color.green(), color.blue()

    def test_reading_pictures(self):
        from PySide6.QtCore import QSize
        from PySide6.QtGui import QImage, QImageIOHandler, QImageWriter
        from nexus_studio.picture_tools import read_picture
        path = self._image()
        self.assertEqual((Path(path).read_bytes(), "image/png", 2.0), read_picture(path))
        payload, kind, aspect = read_picture(self._image(6000, 1001, "big.jpg"))
        self.assertEqual(("image/jpeg", 6000 / 1001), (kind, aspect))
        self.assertEqual(2048, QImage.fromData(payload).width())
        for size in (QSize(40, 20), QSize(5000, 2500)):  # a phone photo stored on its side
            path = str(Path(self.folder.name) / "phone.jpg")
            writer = QImageWriter(path, b"jpg")
            writer.setTransformation(QImageIOHandler.Transformation.TransformationRotate90)
            self.assertTrue(writer.write(QImage(self._image()).scaled(size)))
            payload, _kind, aspect = read_picture(path)
            image = QImage.fromData(payload)
            self.assertAlmostEqual(0.5, aspect)
            self.assertAlmostEqual(0.5, image.width() / image.height(), places=2)
            self.assertLessEqual(image.height(), 2048)
            self.assertGreater(image.pixelColor(image.width() - 2, image.height() // 4).green(), 200)  # its top is right
        payload, kind, _aspect = read_picture(self._image(name="old.bmp"))
        self.assertEqual("image/png", kind)
        self.assertFalse(QImage.fromData(payload).isNull())
        for data in (b"", b"no picture at all"):
            bad = Path(self.folder.name) / "bad.png"
            bad.write_bytes(data)
            with self.assertRaises(ValueError):
                read_picture(bad)

    def test_button_asks_for_a_file_and_cancel_does_nothing(self):
        steps = self.window.engine.generation
        self.tool.action.trigger()
        self.assertTrue(self.tool.on)
        self.assertFalse(self.row.picture_add.isHidden())
        self.assertTrue(self.row.picture_remove.isHidden())
        side = next(made for made in self.row.picture_add.menu().actions() if made.text() == "Left")
        with patch("nexus_studio.picture_tools.QFileDialog.getOpenFileName", return_value=("", "")):
            side.trigger()
        self.assertEqual(steps, self.window.engine.generation)
        with patch("nexus_studio.picture_tools.QFileDialog.getOpenFileName", return_value=(self._image(), "")):
            side.trigger()
        self.assertEqual(("left", "car"), (self.tool.picture().side, self.tool.picture().name))
        self.assertEqual(steps + 1, self.window.engine.generation)
        bad = Path(self.folder.name) / "bad.png"
        bad.write_bytes(b"nothing")
        self.tool.add("front", str(bad))
        self.assertEqual(1, len(self.errors))
        self.assertEqual(1, len(self.scene.reference_pictures))

    def test_an_empty_project_zooms_to_its_first_picture(self):
        for item in list(self.scene.objects):
            self.window._run("delete_object", {"object_id": item})
        self._view("front")
        self._add("front")
        for spot in pictures.corners(self.tool.picture()):
            x, y = self._at(spot)
            self.assertTrue(0 < x < self.canvas.width() and 0 < y < self.canvas.height())
        self.assertGreater(self._at(pictures.corners(self.tool.picture())[1])[0]
                           - self._at(pictures.corners(self.tool.picture())[0])[0], 80)

    def test_drag_moves_in_every_flat_view_and_the_model_stays(self):
        for view, side in ((view, side) for side in pictures.SIDES for view in (side, pictures.OPPOSITE[side])):
            with self.subTest(view=view, side=side):
                self._view(view)
                picture = self._add(side)
                model, steps = self.scene.to_dict()["objects"], self.window.engine.generation
                across, high, away = pictures.axes(picture)
                goal = tuple(c + 0.4 * a - 0.3 * h for c, a, h in zip(picture.center, across, high))
                self._pull(picture.center, goal)
                moved = self.tool.picture()
                for wanted, value in zip(goal, moved.center):
                    self.assertAlmostEqual(wanted, value, places=6)
                self.assertEqual(steps + 1, self.window.engine.generation)
                self.assertEqual(model, self.scene.to_dict()["objects"])
                self._paint()
                self.window.undo()
                self.assertEqual(picture, self.tool.picture())
                self.tool.remove()
        self.assertEqual([], self.errors)

    def test_corner_keeps_the_form_and_the_corner_across(self):
        self._view("top")
        picture = self._add()
        for turn in (0.0, 30.0):
            self.tool.change(rotation=turn)
            for index in range(4):
                with self.subTest(turn=turn, index=index):
                    before = self.tool.picture()
                    ends = pictures.corners(before)
                    fixed = ends[(index + 2) % 4]
                    goal = tuple(f + 1.5 * (e - f) for e, f in zip(ends[index], fixed))
                    self._pull(ends[index], goal)
                    after = self.tool.picture()
                    self.assertAlmostEqual(1.5 * before.width, after.width, places=6)
                    self.assertEqual(before.aspect, after.aspect)
                    for wanted, value in zip(fixed, pictures.corners(after)[(index + 2) % 4]):
                        self.assertAlmostEqual(wanted, value, places=6)
                    self._pull(pictures.corners(after)[index], tuple(3 * f - 2 * g for f, g in zip(fixed, goal)))
                    self.assertGreater(self.tool.picture().width, 0.0)  # never turned inside out
                    self.window.undo()
                    self.window.undo()
        self.assertEqual(picture.width, self.tool.picture().width)

    def test_knob_turns_and_falls_into_place_when_straight(self):
        from PySide6.QtCore import QPointF
        for view, way in (("top", 1), ("bottom", -1)):  # the other side sees it mirrored
            self._view(view)
            self._add("top")
            middle = QPointF(*self._at(self.tool.picture().center))
            for degrees, wanted in ((40.0, 40.0), (-89.0, -90.0), (1.0, 0.0)):
                _spots, knob, _top = self.tool._handles(self.canvas)
                arm = knob - middle
                reach = math.hypot(arm.x(), arm.y())
                target = math.radians(degrees * way) + (math.pi / 2)
                end = middle + QPointF(reach * math.cos(target), -reach * math.sin(target))
                self._drag((knob.x(), knob.y()), (end.x() - knob.x(), end.y() - knob.y()))
                self.assertAlmostEqual(wanted, self.tool.picture().rotation, delta=0.01)
            self.tool.remove()

    def test_true_size_from_two_clicks(self):
        self._view("top")
        picture = self._add()
        self.row.picture_size.click()
        self.assertTrue(self.tool.sizing)
        self.assertTrue(self.row.picture_length.isHidden())
        first = tuple(c - d for c, d in zip(picture.center, (0.5, 0.0, 0.0)))
        self._click(first)
        self._click(first)  # a double-click is no distance
        self.assertEqual(1, len(self.tool.spots))
        self._click(tuple(c + d for c, d in zip(picture.center, (0.5, 0.0, 0.0))))
        self.assertAlmostEqual(1.0, self.tool.length(), places=6)
        self._paint()
        self.assertFalse(self.row.picture_length.isHidden())
        factor = self.window._unit_to_meters(self.window.display_unit)
        self.assertAlmostEqual(1.0 / factor, self.row.picture_length.value(), places=3)
        steps = self.window.engine.generation
        self.row.picture_length.setValue(4.5 / factor)
        after = self.tool.picture()
        self.assertEqual(steps + 1, self.window.engine.generation)
        self.assertAlmostEqual(4.5 * picture.width, after.width, places=5)
        self.assertAlmostEqual(4.5, self.tool.length(), places=5)
        self.assertAlmostEqual(first[0] + 4.5 * 0.5, after.center[0], places=5)
        self.window.undo()
        self.assertEqual([], self.tool.spots)  # they no longer lie on the same places
        self.assertEqual(picture, self.tool.picture())
        from PySide6.QtCore import Qt
        self._key(Qt.Key.Key_Escape)
        self.assertEqual((False, True), (self.tool.sizing, self.tool.on))
        self._key(Qt.Key.Key_Escape)
        self.assertFalse(self.tool.on)
        self.assertEqual([], self.errors)

    def test_pictures_are_out_of_the_way_while_modeling(self):
        self._view("top")
        picture = self._add()
        self.row.done.click()
        self.assertFalse(self.tool.on)
        self._pull(picture.center, tuple(c + 0.5 for c in picture.center))
        self.assertEqual(picture, self.scene.reference_pictures[picture.id])
        self.tool.action.trigger()
        self.assertTrue(self.tool.action.isChecked())
        self.window.measuring.action.trigger()  # another tool ends this one
        self.assertEqual((False, False, True), (self.tool.on, self.tool.action.isChecked(), self.window.measuring.on))
        self.window.measuring.set_on(False)
        self.tool.set_on(True)
        self._right_click()
        self.assertFalse(self.tool.on)

    def test_delete_takes_the_picture_and_not_the_model(self):
        from PySide6.QtCore import Qt
        self._view("top")
        count = len(self.scene.objects)
        one, two = self._add(), self._add("front", name="two.png")
        self._key(Qt.Key.Key_Delete)
        self.assertEqual((count, [one.id]), (len(self.scene.objects), list(self.scene.reference_pictures)))
        self.assertEqual(one.id, self.tool.chosen)
        self.window.undo()
        self.assertEqual({one.id, two.id}, set(self.scene.reference_pictures))
        self.assertIn(two.asset_id, self.window._project_assets)

    def test_escape_puts_a_dragged_picture_back(self):
        from PySide6.QtCore import Qt
        self._view("top")
        picture = self._add()
        steps = self.window.engine.generation
        self._pull(picture.center, tuple(c + 0.5 for c in picture.center), release=False)
        self.assertNotEqual(picture, self.tool.picture())
        self.assertEqual(picture, self.scene.reference_pictures[picture.id])  # only a preview
        self._key(Qt.Key.Key_Escape)
        self.assertEqual((picture, steps, True), (self.tool.picture(), self.window.engine.generation, self.tool.on))

    def test_row_buttons_and_exact_values(self):
        self._view("top")
        picture = self._add()
        row, factor = self.row, self.window._unit_to_meters(self.window.display_unit)
        row.picture_strength.setValue(40)
        row.picture_flip.click()
        row.picture_front.click()
        changed = self.tool.picture()
        self.assertEqual((0.4, True, True), (changed.opacity, changed.flipped, changed.in_front))
        self.assertTrue(row.picture_flip.isChecked() and row.picture_front.isChecked())
        panel = row.picture_panel
        panel.fields["height"].setValue(3.0 / factor)
        self.assertAlmostEqual(6.0, self.tool.picture().width, places=5)
        self.assertAlmostEqual(6.0 / factor, panel.fields["width"].value(), places=3)
        panel.fields["across"].setValue(1.25 / factor)
        panel.fields["level"].setValue(-0.5 / factor)
        panel.fields["back"].setValue(4.0 / factor)
        for wanted, value in zip((1.25, -0.5, -4.0), self.tool.picture().center):
            self.assertAlmostEqual(wanted, value, places=5)
        panel.fields["rotation"].setValue(15.0)
        self.assertEqual(15.0, self.tool.picture().rotation)
        panel.switches["locked"].setChecked(True)
        self.assertFalse(panel.fields["width"].isEnabled() or row.picture_size.isEnabled())
        self._paint()
        before = self.tool.picture()
        self._pull(before.center, tuple(c + 0.5 for c in before.center))
        self.assertEqual(before, self.tool.picture())
        self.assertIn("locked", self.window.statusBar().currentMessage())
        second = self._add("top", name="other.png")
        self.assertEqual("Picture 2 of 2", row.picture_choice.text())
        row.picture_choice.menu().actions()[0].trigger()
        self.assertEqual(picture.id, self.tool.chosen)
        row.picture_remove.click()
        self.assertEqual([second.id], list(self.scene.reference_pictures))
        self.assertEqual([], self.errors)

    def test_the_row_stays_short_and_comes_back(self):
        self._view("top")
        before = [made.isHidden() for made in self.row.children() if made.isWidgetType()]
        picture = self._add()
        room = self.row.fontMetrics().horizontalAdvance("n" * 130)
        self.assertFalse(self.row.picture_exact.isHidden() or self.row.done.isHidden())
        self.assertTrue(self.row.copy.isHidden() and self.row.snap_settings.isHidden())
        self.assertLessEqual(self.row.minimumSizeHint().width(), room)
        self.tool.sizing, self.tool.spots, self.tool._sized = True, [(0, 0, 0), (1, 0, 0)], picture
        self.row.refresh()
        self.assertFalse(self.row.picture_length.isHidden() or self.row.done.isHidden())
        self.assertLessEqual(self.row.minimumSizeHint().width(), room)
        self.tool.set_on(False)
        self.assertEqual(before, [made.isHidden() for made in self.row.children() if made.isWidgetType()])

    def test_painted_the_right_way_round(self):
        self._view("top")
        picture = self._add()
        self.tool.change(opacity=1.0)
        red, green, blue = (255, 0, 0), (0, 255, 0), (0, 0, 255)
        w, h = picture.width, picture.height
        def look():
            image, item = self._picture_only(), self.tool.picture()
            return [self._color(image, item, *spot) for spot in ((-w / 4, 0), (w / 4, 0), (0, 0.45 * h))]
        self.assertEqual([red, blue, green], look())
        self.tool.change(rotation=35.0)
        self.assertEqual([red, blue, green], look())
        self.tool.change(rotation=0.0, flipped=True)
        self.assertEqual([blue, red, green], look())
        self.tool.change(flipped=False, opacity=0.5)
        self.assertAlmostEqual(128, look()[0][0], delta=2)
        self.canvas.state.view_type = "bottom"  # the same picture from behind, mirrored on the screen
        self.assertLess(self._at(pictures.corners(self.tool.picture())[1])[0],
                        self._at(pictures.corners(self.tool.picture())[0])[0])
        self.assertAlmostEqual(128, look()[0][0], delta=2)
        self.window.pictures_display_action.setChecked(False)
        self.assertEqual([(0, 0, 0)] * 3, look())
        self.assertFalse(self.tool.on)
        self.window.pictures_display_action.setChecked(True)
        self.assertNotEqual((0, 0, 0), look()[0])

    def test_behind_or_in_front_and_in_perspective(self):
        self._view("top")
        picture = self._add()
        for front in (False, True):
            self.tool.change(opacity=1.0, in_front=front)
            self.assertEqual((0, 0, 0), self._color(self._picture_only(not front), picture, 0.2, 0.0))
            self.assertNotEqual((0, 0, 0), self._color(self._picture_only(front), picture, 0.2, 0.0))
        self.canvas.state.view_type = "perspective"
        self.assertEqual([], self.tool.seen(self.canvas))
        self.tool.change(perspective=True, center=(0.0, 0.0, -1.0))
        picture = self.tool.picture()
        self.assertEqual((0, 0, 255), self._color(self._picture_only(), picture, picture.width / 4, 0.0))
        self.assertIsNone(self.tool.handle_at(self.canvas, self._point(picture.center)))
        self._paint()

    def _point(self, spot):
        from PySide6.QtCore import QPointF
        return QPointF(*self._at(spot))

    def test_graphics_card_gets_the_same_picture(self):
        """With a stand-in for the card: what would be drawn, and that its settings are put back."""
        self._view("top")
        picture = self._add()
        self.tool.change(flipped=True, opacity=0.6)
        (asset, opacity, data), = self.tool.triangles(self.canvas, False)
        self.assertEqual((picture.asset_id, 0.6, 6 * 12 * 4), (asset, opacity, len(data)))
        self.assertEqual([], self.tool.triangles(self.canvas, True))
        corner = {}
        for number in range(6):
            values = struct.unpack_from("12f", data, number * 48)
            corner[tuple(round(value, 4) for value in values[10:])] = values[:3]
        a, b, c, d = pictures.corners(self.tool.picture())
        for uv, spot in (((1, 1), a), ((0, 1), b), ((0, 0), c), ((1, 0), d)):  # flipped; 1 is the top of a texture
            for wanted, value in zip(self._at(spot), self._at(corner[uv])):
                self.assertAlmostEqual(wanted, value, places=2)
        self.assertAlmostEqual(self.canvas.state.target[2], corner[(1, 1)][2])  # cannot be cut off by distance
        canvas, calls = self.canvas, MagicMock()
        with (patch.object(canvas, "_gl", calls.gl), patch.object(canvas, "_program", calls.program),
              patch.object(canvas, "_picture_buffer", calls.buffer),
              patch.object(self.window, "_gpu_texture_for", return_value=(calls.texture, None))):
            canvas._draw_pictures(front=True)
            self.assertEqual([], calls.mock_calls)
            canvas._draw_pictures(front=False)
            calls.gl.glDrawArrays.assert_called_once_with(0x0004, 0, 6)
            names = [(call[0], call[1]) for call in calls.mock_calls]
            self.assertEqual([("gl.glDisable", (0x0BE2,)), ("gl.glEnable", (0x0B71,))], names[-2:])
            calls.program.setUniformValue1i.assert_called_with("u_use_texture", 0)
            calls.reset_mock()
            self.window._gpu_texture_for.return_value = (None, "too large")
            canvas._draw_pictures(front=False)  # a picture the card cannot take is left out
            calls.gl.glDrawArrays.assert_not_called()
            self.assertEqual(("gl.glEnable", (0x0B71,)), calls.mock_calls[-1][:2])

    def test_another_project_and_saving(self):
        self._view("top")
        picture = self._add()
        path = Path(self.folder.name) / "p.nexus"
        save_scene_project(path, name="p", scene=self.scene, assets=self.window._project_assets,
                           media_types=self.window._project_media_types)
        self.assertEqual({picture.id: picture}, load_scene_project(path).scene.reference_pictures)
        self.window._remove_unreferenced_asset(picture.asset_id)
        self.assertIn(picture.asset_id, self.window._project_assets)  # still in use


if __name__ == "__main__":
    unittest.main()
