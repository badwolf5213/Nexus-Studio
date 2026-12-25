# SPDX-License-Identifier: GPL-2.0-or-later
"""UVW Map with its orange frame, and the boxes of the UV / Materials tab."""

import copy
import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np

from nexus_studio.operations import OperationEngine, OperationError, OperationRequest
from nexus_studio.scene import Scene
from nexus_studio.uvw_map import KINDS, coordinates, mapped, new_frame, problem
from tests.standalone.test_uv_pictures import area
from tests.standalone.test_uv_unwrap import HAS_QT, WindowTests as _WindowTests


def edges(corners):
    return np.array(corners).min(axis=0).round(6).tolist() + np.array(corners).max(axis=0).round(6).tolist()


class FrameTests(unittest.TestCase):
    def setUp(self):
        self.scene = Scene()
        self.engine = OperationEngine(self.scene)
        self.box = self.scene.add_box("Box", (1.0, 2.0, 3.0))

    def _apply(self, obj, frame):
        return self.engine.execute_batch([OperationRequest("apply_uvw_map", {"object_id": obj.id, "frame": frame})])

    def test_box_and_face_show_the_whole_unmirrored_picture_on_every_side(self):
        for kind in ("box", "face"):
            for corners in mapped(self.box.mesh, new_frame(self.box.mesh, kind)):
                self.assertAlmostEqual(1.0, area(corners))
                self.assertEqual([0.0, 0.0, 1.0, 1.0], edges(corners))

    def test_planar_on_one_side_fits_it_and_stands_upright(self):
        for index, face in enumerate(self.box.mesh.faces):
            corners = coordinates(self.box.mesh, new_frame(self.box.mesh, "planar", [index]), [index])[0]
            self.assertAlmostEqual(1.0, area(corners))
            heights = [self.box.mesh.vertices[vertex][2] for vertex in face]
            if max(heights) - min(heights) > 1.0:
                self.assertEqual([height > 0.0 for height in heights], [v > 0.5 for _u, v in corners])

    def test_a_flat_wall_is_seen_from_its_front(self):
        wall = self.scene.add_box("Wall", (4.0, 0.2, 3.0)).mesh
        self.assertEqual([0.0, -1.0, 0.0], np.round(new_frame(wall, "planar")["axes"][2], 9).tolist())
        self.assertEqual([0.0, 0.0, 1.0], np.round(new_frame(self.box.mesh, "planar")["axes"][2], 9).tolist())

    def test_the_picture_goes_once_around_and_is_never_mirrored_or_torn(self):
        pillar = self.scene.add_cylinder("Pillar", 0.5, 2.0).mesh
        ball = self.scene.add_sphere("Ball", 1.0).mesh
        for mesh, kind in ((pillar, "cylindrical"), (ball, "spherical")):
            made = mapped(mesh, new_frame(mesh, kind))
            for face, corners in zip(mesh.faces, made):
                self.assertGreater(area(corners), 0.0)
                self.assertLess(np.ptp(np.array(corners)[:, 0]), 0.2 if len(face) < 5 else 1.01)
        around = [corners for face, corners in zip(pillar.faces, mapped(pillar, new_frame(pillar, "cylindrical"))) if len(face) == 4]
        self.assertAlmostEqual(1.0, sum(map(area, around)))

    def test_tile_and_flip(self):
        frame = new_frame(self.box.mesh, "box")
        plain = mapped(self.box.mesh, frame)[0]
        turned = mapped(self.box.mesh, {**frame, "tile": [2.0, 3.0], "flip": [True, False]})[0]
        self.assertTrue(np.allclose([((1.0 - u) * 2.0, v * 3.0) for u, v in plain], turned))

    def test_the_frame_is_kept_saved_and_undone(self):
        self._apply(self.box, new_frame(self.box.mesh, "box"))
        kept = Scene.from_dict(self.scene.to_dict()).objects[self.box.id].uvw_map
        self.assertEqual("box", kept["kind"])
        self.engine.undo()
        self.assertIsNone(self.scene.objects[self.box.id].uvw_map)
        self.assertEqual({}, self.scene.objects[self.box.id].mesh.uv_maps)

    def test_only_the_chosen_polygons_change(self):
        self._apply(self.box, new_frame(self.box.mesh, "box"))
        obj = self.scene.objects[self.box.id]
        before = copy.deepcopy(obj.mesh.uv_maps["UVMap"])
        self._apply(obj, {**new_frame(obj.mesh, "planar", [2]), "tile": [5.0, 5.0]})
        after = self.scene.objects[self.box.id].mesh.uv_maps["UVMap"]
        self.assertEqual([2], [index for index in range(6) if [*map(tuple, before[index])] != [*map(tuple, after[index])]])

    def test_uvs_moved_by_hand_let_go_of_the_frame(self):
        self._apply(self.box, new_frame(self.box.mesh, "box"))
        self.engine.execute_batch([OperationRequest("transform_uv_map", {
            "object_id": self.box.id, "map_name": "UVMap", "offset": (0.5, 0.0)})])
        self.assertIsNone(self.scene.objects[self.box.id].uvw_map)

    def test_wrong_frames_are_refused_without_changes(self):
        good = new_frame(self.box.mesh, "box")
        self.assertIsNone(problem(good))
        before = self.scene.to_dict()
        for bad in ({"kind": "banana"}, {"size": [0.0, 1.0, 1.0]}, {"tile": [0.0, 1.0]}, {"axes": [[1, 0, 0]] * 3},
                    {"center": [float("nan"), 0, 0]}, {"faces": [99]}, {"faces": []}, {"extra": 1}):
            with self.assertRaises(OperationError):
                self._apply(self.box, {**good, **bad})
        with self.assertRaises(OperationError):  # polygons of another model
            self._apply(self.box, {**good, "faces": [1], "polygons": 50})
        self.assertEqual(before, self.scene.to_dict())

    def test_a_frame_for_polygons_is_dropped_when_their_numbers_change(self):
        from nexus_studio.uvw_map import fits
        frame = new_frame(self.box.mesh, "planar", [1])
        self.assertTrue(fits(frame, self.box.mesh))
        self.assertFalse(fits(frame, self.scene.add_sphere("Ball", 1.0).mesh))


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class WindowTests(unittest.TestCase):
    if HAS_QT:
        setUpClass = classmethod(_WindowTests.setUpClass.__func__)
        _box, _obj = _WindowTests._box, _WindowTests._obj
        _open, tearDown = _WindowTests.setUp, _WindowTests.tearDown

    def setUp(self):
        self._open()
        self.item = self._box()
        self.window.command_tabs.setCurrentWidget(self.window.uv_material_scroll)
        self.tools, self.panel = self.window.uvw_tools, self.window.uvw_tools.panel

    def _canvas(self, view):
        canvas = next(iter(self.window._canvases.values()))
        canvas.state.view_type = view
        canvas.resize(600, 500)
        self.window.frame_all()
        return canvas

    def _drag(self, canvas, what, dx, dy):
        from PySide6.QtCore import QEvent, QPointF, Qt
        from PySide6.QtGui import QMouseEvent
        spot = next(spot for name, spot, _root in self.tools._handles(canvas, self.tools.shown()) if name == what)
        left, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
        for kind, place, button, held, act in (
                (QEvent.Type.MouseButtonPress, spot, left, left, canvas.mousePressEvent),
                (QEvent.Type.MouseMove, spot + QPointF(dx / 2, dy / 2), none, left, canvas.mouseMoveEvent),
                (QEvent.Type.MouseMove, spot + QPointF(dx, dy), none, left, canvas.mouseMoveEvent),
                (QEvent.Type.MouseButtonRelease, spot + QPointF(dx, dy), left, none, canvas.mouseReleaseEvent)):
            act(QMouseEvent(kind, place, place, button, held, Qt.KeyboardModifier.NoModifier))

    def test_the_tab_has_four_boxes_in_working_order(self):
        names = [key.split("/")[-1].strip() for key in self.window._command_sections() if key.startswith("UV / Materials/")]
        self.assertEqual(["Material", "UVW Map", "Unwrap UVW", "Paint Light", "Extras"],
                         [name for name in names if name not in ("More Material Tools", "Maps and Exact Numbers")])

    def test_every_kind_works_with_one_click_and_shows_the_frame(self):
        for kind, _label, _tip in KINDS:
            self.panel.kinds[kind].click()
            self.assertEqual(kind, self._obj(self.item).uvw_map["kind"])
            self.assertEqual([kind], [name for name, made in self.panel.kinds.items() if made.isChecked()])
            self.assertEqual(kind != "face", self.tools.shown() is not None)
            self.assertEqual(kind != "face", self.panel.gizmo.isChecked())
        self.assertEqual([], self.errors)

    def test_dragging_the_frame_moves_sizes_and_turns_as_one_step(self):
        for view, kind in (("top", "planar"), ("perspective", "box"), ("front", "cylindrical")):
            canvas = self._canvas(view)
            self.panel.kinds[kind].click()
            for what, change in ((("move",), "center"), (("size", 0, 1), "size"), (("turn",), "axes")):
                before = copy.deepcopy(self._obj(self.item).uvw_map)
                uvs = copy.deepcopy(self._obj(self.item).mesh.uv_maps)
                self._drag(canvas, what, 40, 13)
                after = self._obj(self.item).uvw_map
                self.assertNotEqual(before[change], after[change], (view, kind, what))
                self.assertNotEqual(uvs, self._obj(self.item).mesh.uv_maps)
                self.window.undo()
                self.assertEqual(before, self._obj(self.item).uvw_map)
                self.assertEqual(uvs, self._obj(self.item).mesh.uv_maps)
        self.assertEqual([], self.errors)

    def test_the_other_side_stays_when_sizing(self):
        canvas = self._canvas("top")
        self.panel.kinds["planar"].click()
        before = self._obj(self.item).uvw_map
        self._drag(canvas, ("size", 0, 1), 30, 0)
        after = self._obj(self.item).uvw_map
        self.assertGreater(after["size"][0], before["size"][0])
        self.assertAlmostEqual(before["center"][0] - before["size"][0] / 2, after["center"][0] - after["size"][0] / 2)
        self.panel.fit.click()
        for one, two in zip(before["center"] + before["size"], sum((self._obj(self.item).uvw_map[k] for k in ("center", "size")), [])):
            self.assertAlmostEqual(one, two)

    def test_escape_takes_a_drag_back_and_another_tab_hides_the_frame(self):
        from PySide6.QtCore import QPointF
        canvas = self._canvas("top")
        self.panel.kinds["planar"].click()
        uvs = copy.deepcopy(self._obj(self.item).mesh.uv_maps)
        spot = next(spot for name, spot, _root in self.tools._handles(canvas, self.tools.shown()) if name == ("move",))
        self.assertTrue(self.tools.press(canvas, ("move",), spot))
        self.tools.move(spot + QPointF(50, 0))
        self.assertNotEqual(uvs, self._obj(self.item).mesh.uv_maps)
        self.tools.cancel()
        self.assertEqual(uvs, self._obj(self.item).mesh.uv_maps)
        self.window.command_tabs.setCurrentIndex(0)
        self.assertFalse(self.tools.on)
        self.assertIsNotNone(self._obj(self.item).uvw_map)

    def test_numbers_tile_flip_center_and_axis(self):
        self.panel.kinds["box"].click()
        self.panel.tiles[0].setValue(3.0)
        self.panel.flips[1].click()
        self.panel.sizes[2].setValue(0.5)
        self.panel.axes[0].click()
        frame = self._obj(self.item).uvw_map
        self.assertEqual(([3.0, 1.0], [False, True]), (frame["tile"], frame["flip"]))
        self.assertEqual([1.0, 0.0, 0.0], frame["axes"][2])
        self.window.change_display_unit(self.window.units_combo.findData("cm"))
        self.tools.refresh()
        self.assertEqual(frame, self._obj(self.item).uvw_map)
        self.assertAlmostEqual(frame["size"][0] * 100.0, self.panel.sizes[0].value(), places=2)
        self.window.change_display_unit(self.window.units_combo.findData("m"))

    def test_selected_polygons_get_their_own_frame(self):
        self.panel.kinds["box"].click()
        self.window.scene.set_component_selection(self.item, "face", [3])
        self.window.refresh_scene()
        self.assertIsNone(self.tools.shown())
        self.panel.kinds["planar"].click()
        self.assertEqual([3], self._obj(self.item).uvw_map["faces"])
        self.assertIsNotNone(self.tools.shown())

    def test_a_click_on_a_tile_puts_the_material_on(self):
        window, tiles = self.window, self.window.material_tiles
        red, blue = (window._run("create_material", {"name": name, "diffuse_color": color}).details["material_id"]
                     for name, color in (("Red", (1.0, 0.0, 0.0, 1.0)), ("Blue", (0.0, 0.0, 1.0, 1.0))))
        window.refresh_scene()
        self.assertEqual(["None", "Red", "Blue"], [tiles.item(row).text() for row in range(tiles.count())])
        window.scene.set_component_selection(self.item, "face", [1, 2])
        window.refresh_scene()
        tiles.itemClicked.emit(tiles.item(2))
        self.assertEqual({blue}, {self._obj(self.item).mesh.face_material_ids[index] for index in (1, 2)})
        window.scene.set_active(self.item)
        window.refresh_scene()
        tiles.itemClicked.emit(tiles.item(1))
        self.assertEqual(red, self._obj(self.item).material_id)
        self.assertFalse(any(self._obj(self.item).mesh.face_material_ids))
        tiles.itemClicked.emit(tiles.item(0))
        self.assertIsNone(self._obj(self.item).material_id)
        self.assertEqual([], self.errors)

    def test_new_map_keeps_the_old_one(self):
        self.window.new_uv_map.click()
        self.assertIn("no UV map yet", self.errors.pop())
        self.panel.kinds["box"].click()
        self.window.new_uv_map.click()
        mesh = self._obj(self.item).mesh
        self.assertEqual((["UVMap", "UVMap 2"], "UVMap 2"), (list(mesh.uv_maps), mesh.active_uv_map))

    def test_lines_and_nothing_selected_are_explained(self):
        self.window.scene.selected_object_ids, self.window.scene.active_object_id = [], None
        self.window.refresh_scene()
        self.assertFalse(self.panel.kinds["box"].isEnabled())
        self.tools.choose("box")
        self.assertIn("Select a model first", self.errors.pop())

    def test_drawing_the_frame_in_every_view(self):
        for kind in ("planar", "box", "cylindrical", "spherical"):
            self.panel.kinds[kind].click()
            for view in ("perspective", "top", "front", "left"):
                canvas = self._canvas(view)
                with patch.object(self.tools, "_readout", return_value=""):
                    self.assertFalse(canvas.grab().isNull())


del _WindowTests

if __name__ == "__main__":
    unittest.main()
