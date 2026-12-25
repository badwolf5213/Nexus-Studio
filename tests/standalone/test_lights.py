# SPDX-License-Identifier: GPL-2.0-or-later
"""Lights: the objects, how they shine, their handles in the views, and Paint Light."""

import math
import os
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

import numpy as np

from nexus_studio import light_bake, lights
from nexus_studio.fbx_export import FbxError, export_fbx
from nexus_studio.groups import surfaces_of
from nexus_studio.obj_io import export_obj
from nexus_studio.operations import OperationEngine, OperationError
from nexus_studio.scene import MeshData, Scene, SceneError
from nexus_studio.viewport import ViewportState
from nexus_studio.viewport_render import object_world_matrix, pick_scene, project_scene, project_world_point

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import QEvent, QPointF, QSettings, Qt
    from PySide6.QtGui import QImage, QMouseEvent
    from PySide6.QtWidgets import QApplication
    from nexus_studio.qt_app import NexusMainWindow
except (ImportError, RuntimeError):
    QApplication = None


def _floor(size=2.0, height=0.0):
    half = size / 2.0
    return MeshData([(-half, -half, height), (half, -half, height), (half, half, height), (-half, half, height)], [(0, 1, 2, 3)],
                    uv_maps={"UVMap": [[(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]]}, active_uv_map="UVMap")


def _lamp(kind="omni", place=(0.0, 0.0, 1.0), **settings):
    matrix = np.eye(4)
    matrix[:3, 3] = place
    return lights.lamp(lights.changed({**lights.DEFAULTS, "kind": kind, "color": [1.0, 1.0, 1.0]}, settings), matrix)


class LightSceneTests(unittest.TestCase):
    def setUp(self):
        self.scene = Scene()
        self.engine = OperationEngine(self.scene)

    def _run(self, operation, **parameters):
        return self.engine.execute(operation, parameters)

    def _light(self, kind="spot", **more):
        return self._run("create_light", kind=kind, name=kind.title(), position=(0.0, 0.0, 2.0), **more).created_object_ids[0]

    def test_saved_undone_and_copied(self):
        item = self._light(settings={"multiplier": 2.0})
        self._run("set_light", object_id=item, settings={"color": (0.2, 0.4, 0.6), "shadows": False})
        self._run("set_background_light", value=0.5)
        again = Scene.from_dict(self.scene.to_dict())
        self.assertEqual([0.2, 0.4, 0.6], again.objects[item].light["color"])
        self.assertEqual((2.0, False, 0.5), (again.objects[item].light["multiplier"], again.objects[item].light["shadows"],
                                             again.background_light))
        self.engine.undo()
        self.assertEqual(0.3, self.scene.background_light)
        self.assertNotIn("background_light", self.scene.to_dict())  # projects without lights are saved as before
        self.engine.undo()
        self.assertTrue(self.scene.objects[item].light["shadows"])
        twin = self._run("copy_objects", object_ids=[item], count=1, value=(1.0, 0.0, 0.0)).created_object_ids[0]
        self._run("set_light", object_id=twin, settings={"on": False})
        self.assertTrue(self.scene.objects[item].light["on"])
        self.assertEqual(1, len(lights.shining(self.scene)))
        self._run("delete_object", object_id=item)
        self.assertEqual([], lights.shining(self.scene))

    def test_settings_stay_sensible(self):
        item = self._light()
        self._run("set_light", object_id=item, settings={"hotspot": 90.0})
        light = self.scene.objects[item].light
        self.assertEqual((90.0, 90.0), (light["hotspot"], light["falloff"]))
        self._run("set_light", object_id=item, settings={"falloff": 30.0})
        self.assertEqual(30.0, self.scene.objects[item].light["hotspot"])
        self._run("set_light", object_id=item, settings={"multiplier": 1e9})
        self.assertEqual(100.0, self.scene.objects[item].light["multiplier"])
        for wrong in ({"size": 1.0}, {"color": [2.0, 0.0, 0.0]}, {"kind": "sun"}, {"end": math.nan}, {"on": 1}):
            with self.assertRaises(OperationError):
                self._run("set_light", object_id=item, settings=wrong)
        with self.assertRaises(OperationError):
            self._run("set_background_light", value=2.0)

    def test_aim_turns_the_light_to_a_point(self):
        item = self._light()
        box = self._run("create_box", name="Holder", dimensions=(1.0, 1.0, 1.0)).created_object_ids[0]
        self._run("rotate_object", object_id=box, delta_degrees=(20.0, 30.0, 40.0))
        self._run("set_parent", object_id=item, parent_id=box)
        for target in ((3.0, 1.0, 0.0), (0.0, 0.0, 9.0), (-2.0, 5.0, 2.0)):
            self._run("aim_light", object_id=item, target=target)
            matrix = np.array(object_world_matrix(self.scene, item))
            way = np.array(target) - matrix[:3, 3]
            np.testing.assert_allclose(way / np.linalg.norm(way), lights.direction(matrix), atol=1e-7)
            self.assertAlmostEqual(float(np.linalg.norm(way)), self.scene.objects[item].light["reach"], places=6)
        self._run("aim_light", object_id=item, target=tuple(2.0 * matrix[:3, 3] - np.array(target)))  # right behind it
        np.testing.assert_allclose(-way / np.linalg.norm(way), lights.direction(object_world_matrix(self.scene, item)), atol=1e-7)

    def test_tools_for_surfaces_say_no(self):
        item = self._light()
        box = self._run("create_box", name="Box", dimensions=(1.0, 1.0, 1.0)).created_object_ids[0]
        for operation, parameters in (
                ("convert_to_editable_poly", {"object_id": item}),
                ("set_uv_layout", {"object_id": item, "map_name": "UV", "uv_faces": []}),
                ("attach_objects", {"object_id": box, "object_ids": [item]}),
                ("set_ao_map", {"object_id": item, "asset_id": "sha256:1"})):
            before = self.scene.to_dict()
            with self.assertRaises((OperationError, SceneError), msg=operation):
                self._run(operation, **parameters)
            self.assertEqual(before, self.scene.to_dict())
        for mode in ("vertex", "edge", "face"):
            with self.assertRaises(SceneError):
                self.scene.set_component_selection(item, mode, [])

    def test_lights_stay_out_of_model_files(self):
        item = self._light()
        box = self._run("create_box", name="Box", dimensions=(1.0, 1.0, 1.0)).created_object_ids[0]
        group = self._run("group_objects", object_ids=[item, box]).details
        head = next(obj.id for obj in self.scene.objects.values() if obj.group)
        self.assertTrue(group is not None)
        self.assertEqual([box], surfaces_of(self.scene, [head]))
        with tempfile.TemporaryDirectory() as folder:
            export_obj(Path(folder) / "all.obj", self.scene)
            text = (Path(folder) / "all.obj").read_text(encoding="utf-8")
            self.assertIn("Box", text)
            self.assertNotIn("Spot", text)
            export_fbx(Path(folder) / "all.fbx", self.scene)
            self.assertNotIn(b"Spot", (Path(folder) / "all.fbx").read_bytes())
            with self.assertRaises(FbxError):
                export_fbx(Path(folder) / "light.fbx", self.scene, object_ids=[item])
        self._run("ungroup_objects", object_ids=[head])
        np.testing.assert_allclose((0.0, 0.0, 2.0), self.scene.objects[item].position, atol=1e-9)


class ShineTests(unittest.TestCase):
    def test_how_bright(self):
        up = (0.0, 0.0, 1.0)
        amount = lambda lamp, point, normal=up: float(lights.strength(lamp, point, normal))
        bulb = _lamp(limited=False)
        self.assertAlmostEqual(1.0, amount(bulb, (0.0, 0.0, 0.0)))
        self.assertAlmostEqual(math.sqrt(0.5), amount(bulb, (1.0, 0.0, 0.0)))
        self.assertEqual(0.0, amount(bulb, (0.0, 0.0, 0.0), (0.0, 0.0, -1.0)))
        near = _lamp(start=0.5, end=1.5)
        self.assertAlmostEqual(0.5, amount(near, (0.0, 0.0, 0.0)))
        self.assertEqual(0.0, amount(near, (0.0, 0.0, -1.0)))
        spot = _lamp("spot", limited=False, hotspot=60.0, falloff=90.0)
        self.assertGreater(amount(spot, (0.5, 0.0, 0.0)), 0.8)
        self.assertEqual(0.0, amount(spot, (1.01, 0.0, 0.0)))
        beam = _lamp("direct", limited=False, inner=0.5, outer=1.0)
        self.assertAlmostEqual(1.0, amount(beam, (0.4, 0.0, -50.0)))
        self.assertAlmostEqual(0.5, amount(beam, (0.75, 0.0, 0.0)))
        self.assertEqual(0.0, amount(beam, (0.0, 0.0, 1.5), (0.0, 0.0, 1.0)))  # behind it

    def test_the_views_use_them(self):
        scene = Scene()
        scene.add_mesh("Floor", _floor())
        state = ViewportState(str(uuid.uuid4()), "top", "orthographic", distance=4.0)
        plain = project_scene(scene, state, 200, 200).faces[0].color
        light = lights.add(scene, "omni", "Lamp", {"color": [1.0, 0.0, 0.0], "limited": False})
        light.position = (0.0, 0.0, 1.0)
        lit = project_scene(scene, state, 200, 200).faces[0].color
        self.assertGreater(lit[0], lit[2] * 3)
        self.assertEqual(lit[1:], tuple(round(round(part * 255) * 0.3) for part in (0.64, 0.72)))
        self.assertEqual(plain, project_scene(scene, state, 200, 200, scene_lights=False).faces[0].color)
        light.light = lights.changed(light.light, {"on": False})
        self.assertEqual(plain, project_scene(scene, state, 200, 200).faces[0].color)
        self.assertEqual(light.id, pick_scene(scene, state, 200, 200, 104.0, 100.0))  # in front of the floor
        self.assertNotEqual(light.id, pick_scene(scene, state, 200, 200, 130.0, 100.0))
        light.frozen = True
        self.assertNotEqual(light.id, pick_scene(scene, state, 200, 200, 104.0, 100.0))


class PaintTests(unittest.TestCase):
    def _bake(self, lamps, covers=(), *, mesh=None, looks=None, size=128, background=0.2):
        mesh = mesh or _floor()
        uvs = light_bake.flat_uvs(mesh)
        own = light_bake.surface(mesh, np.eye(4)).corners
        covers = np.concatenate([own, *(light_bake.surface(item, np.eye(4)).corners for item in covers)])
        return light_bake.paint(mesh, np.eye(4), uvs, uvs, looks or [light_bake.Look((0.5, 0.5, 0.5, 1.0))], [0] * len(mesh.faces),
                                lamps, covers, background=background, size=size)

    def test_open_floor_is_exactly_as_bright_as_the_rule(self):
        for lamp in (_lamp(limited=False), _lamp("spot", limited=False, hotspot=40.0, falloff=100.0),
                     _lamp("spot", limited=False, hotspot=40.0, falloff=150.0), _lamp("direct", limited=False, inner=0.4, outer=0.9),
                     _lamp(place=(0.8, -0.7, 0.05), limited=False)):
            made = self._bake([lamp])
            size = made.pixels.shape[0]
            column, row = np.meshgrid(np.arange(size), np.arange(size))
            points = np.stack((((column + 0.5) / size - 0.5) * 2.0, (0.5 - (row + 0.5) / size) * 2.0, np.zeros((size, size))), axis=-1)
            wanted = 127.5 * (0.2 + lights.strength(lamp, points, np.broadcast_to((0.0, 0.0, 1.0), points.shape)))
            self.assertLessEqual(float(np.abs(made.pixels[:, :, 0] - wanted).max()), 1.0, lamp.kind)
            self.assertTrue(made.lit)

    def test_shadows_fall_where_they_should(self):
        plate = _floor(0.5, 0.5)  # halfway up: its shadow is twice as wide
        for lamp, half in ((_lamp(limited=False), 0.5), (_lamp("spot", limited=False, hotspot=99.0, falloff=100.0), 0.5),
                           (_lamp("direct", limited=False, inner=0.9, outer=0.95), 0.25)):
            open_floor, made = self._bake([lamp]).pixels[:, :, 0], self._bake([lamp], [plate]).pixels[:, :, 0]
            dark = np.abs(made.astype(float) - 25.5) <= 1.0
            place = (np.arange(128) + 0.5) / 64.0 - 1.0
            inside = np.abs(place) < half - 0.03
            outside = np.abs(place) > half + 0.03
            self.assertTrue(dark[np.ix_(inside, inside)].all(), lamp.kind)
            np.testing.assert_allclose(made[outside], open_floor[outside], atol=1.0)
            self.assertFalse((np.abs(self._bake([_lamp(limited=False, shadows=False)], [plate]).pixels[:, :, 0] - 25.5) <= 1.0).any())

    def test_a_ball_does_not_shade_its_lit_side(self):
        scene = Scene()
        ball = scene.add_sphere("Ball", 0.5, segments=32, rings=16)
        found = light_bake.surface(ball.mesh, np.eye(4), shading=True)
        middle, normal = found.corners.mean(axis=1), found.smooth.mean(axis=1)
        normal /= np.linalg.norm(normal, axis=1)[:, None]
        lamp = _lamp(place=(0.0, 0.0, 2.0), limited=False)
        light = light_bake.light_on([lamp], middle, normal, found.flat, found.corners)[:, 0]
        wanted = lights.strength(lamp, middle, normal)
        clearly = wanted > 0.15
        np.testing.assert_allclose(light[clearly], wanted[clearly], atol=0.02)
        self.assertEqual(0.0, float(light[normal[:, 2] < -0.1].max()))

    def test_the_picture_keeps_what_the_model_wore(self):
        image = np.zeros((2, 2, 4), dtype=np.uint8)
        image[:, 0], image[:, 1] = (200, 0, 0, 255), (0, 0, 200, 255)
        made = self._bake([_lamp(limited=False)], looks=[light_bake.Look((1.0, 1.0, 1.0, 1.0), image)], background=1.0).pixels
        self.assertGreater(made[64, 32, 0], 190)
        self.assertGreater(made[64, 96, 2], 190)
        self.assertLess(made[64, 32, 2], 5)
        self.assertEqual(255, made[:, :, 3].min())

    def test_room_for_light(self):
        self.assertTrue(light_bake.has_room(_floor(), np.eye(4)))
        repeated = _floor()
        repeated.uv_maps["UVMap"] = [[(0.0, 0.0), (4.0, 0.0), (4.0, 4.0), (0.0, 4.0)]]
        self.assertFalse(light_bake.has_room(repeated, np.eye(4)))
        box = Scene().add_box("Box", (1.0, 1.0, 1.0)).mesh
        box.uv_maps, box.active_uv_map = {"UV": [[(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]] * 6}, "UV"
        self.assertFalse(light_bake.has_room(box, np.eye(4)))  # all sides on top of each other


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class LightWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        settings = QSettings(str(Path(self.folder.name) / "lights.ini"), QSettings.Format.IniFormat)
        with patch("nexus_studio.qt_app.QSettings", return_value=settings):
            self.window = NexusMainWindow()
        self.window._confirm_discard = lambda: True
        self.errors = []
        self.window.report_error = self.errors.append

    def tearDown(self):
        self.window.close()
        self.app.processEvents()
        self.folder.cleanup()

    def _canvas(self, view="top"):
        canvas = next(iter(self.window._canvases.values()))
        canvas.resize(400, 400)
        canvas.state.view_type, canvas.state.target, canvas.state.distance = view, (0.0, 0.0, 0.0), 8.0
        return canvas

    def _mouse(self, canvas, kind, x, y, button=Qt.MouseButton.LeftButton):
        held = button if kind != QEvent.Type.MouseButtonRelease else Qt.MouseButton.NoButton
        event = QMouseEvent(kind, QPointF(x, y), QPointF(x, y),
                            Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else button, held, Qt.KeyboardModifier.NoModifier)
        {QEvent.Type.MouseButtonPress: canvas.mousePressEvent, QEvent.Type.MouseMove: canvas.mouseMoveEvent,
         QEvent.Type.MouseButtonRelease: canvas.mouseReleaseEvent}[kind](event)

    def _drag(self, canvas, start, end):
        self._mouse(canvas, QEvent.Type.MouseButtonPress, *start)
        self._mouse(canvas, QEvent.Type.MouseMove, *end)
        self._mouse(canvas, QEvent.Type.MouseButtonRelease, *end)

    def _place(self, canvas, kind, x, y):
        self.window.shape_drawing.start(kind)
        self._drag(canvas, (x, y), (x, y))
        return self.window.active_object()

    def _wait(self):
        until = time.monotonic() + 40.0
        while self.window.uv_tools.busy and time.monotonic() < until:
            self.app.processEvents()
            time.sleep(0.005)
        self.assertFalse(self.window.uv_tools.busy)

    def _floor(self, **uvs):
        mesh = _floor(4.0)
        if uvs:
            mesh.uv_maps["UVMap"] = [[(0.0, 0.0), (4.0, 0.0), (4.0, 4.0), (0.0, 4.0)]]
        obj = self.window.scene.add_mesh("Ground", mesh)
        self.window.refresh_scene()
        return obj.id

    def test_a_click_places_a_light_above_the_spot(self):
        canvas = self._canvas()
        self._floor()
        light = self._place(canvas, "spot", 250.0, 200.0)
        self.assertEqual([], self.errors)
        self.assertEqual(("spot", "Spot_001"), (light.light["kind"], light.name))
        np.testing.assert_allclose((1.0, 0.0, 2.0), light.position, atol=1e-6)
        self.assertFalse(self.window.shape_drawing.active)
        self.assertFalse(self.window.modify_boxes.boxes["light"].isHidden())
        self.assertTrue(self.window.modify_boxes.boxes["part"].isHidden())
        side = self._place(self._canvas("front"), "omni", 200.0, 100.0)
        np.testing.assert_allclose((0.0, 0.0, 2.0), side.position, atol=1e-6)
        self.window.engine.undo()
        self.assertNotIn(side.id, self.window.scene.objects)

    def test_the_handles(self):
        self._floor()
        light = self._place(self._canvas(), "spot", 200.0, 200.0)
        canvas, tools = self._canvas("front"), self.window.light_tools
        places = {name: spot for name, spot, _label in tools.handles(canvas)}
        self.assertEqual({"aim", "cone", "end"}, set(places))
        self._drag(canvas, places["cone"], (300.0, places["cone"][1]))  # as wide as high: 45 degrees to each side
        light = self.window.scene.objects[light.id]
        self.assertAlmostEqual(90.0, light.light["falloff"], places=3)
        self.assertAlmostEqual(60.0, light.light["hotspot"], places=3)
        places = {name: spot for name, spot, _label in tools.handles(canvas)}
        self._drag(canvas, places["end"], (places["end"][0], 250.0))
        self.assertAlmostEqual(3.0, self.window.scene.objects[light.id].light["end"], places=3)
        steps = len(self.window.engine._undo) if hasattr(self.window.engine, "_undo") else None
        places = {name: spot for name, spot, _label in tools.handles(canvas)}
        self._drag(canvas, places["aim"], (300.0, 200.0))
        way = lights.direction(object_world_matrix(self.window.scene, light.id))
        np.testing.assert_allclose((math.sqrt(0.5), 0.0, -math.sqrt(0.5)), way, atol=1e-6)
        if steps is not None:
            self.assertEqual(steps + 1, len(self.window.engine._undo))
        # Escape puts it back.
        places = {name: spot for name, spot, _label in tools.handles(canvas)}
        before = self.window.scene.to_dict()
        self._mouse(canvas, QEvent.Type.MouseButtonPress, *places["aim"])
        self._mouse(canvas, QEvent.Type.MouseMove, 120.0, 180.0)
        canvas._edit_gizmos.cancel()
        self._mouse(canvas, QEvent.Type.MouseButtonRelease, 120.0, 180.0)
        self.assertEqual(before, self.window.scene.to_dict())
        self.assertEqual([], self.errors)

    def test_the_reach_of_an_omni_can_always_be_grabbed(self):
        self._place(self._canvas(), "omni", 200.0, 200.0)
        canvas, tools = self._canvas("front"), self.window.light_tools
        for x in (-2.0, 0.0, 2.0):
            canvas.state.target = (x, 0.0, 2.0)
            (_name, spot, _label), = tools.handles(canvas)
            self.assertTrue(0 <= spot[0] <= 400 and 0 <= spot[1] <= 400, spot)
            self.assertFalse(spot[0] > 140 and spot[1] < 160)
            self._drag(canvas, spot, spot)
            self.assertAlmostEqual(5.0, self.window.active_object().light["end"], places=6)
        self._drag(canvas, spot, (spot[0], 150.0))
        self.assertLess(self.window.active_object().light["end"], 5.0)

    def test_aim_lands_on_the_model_under_the_mouse(self):
        self.window.scene.add_mesh("Table", _floor(1.0, 0.75)).position = (2.0, 0.0, 0.0)
        self.window.refresh_scene()
        canvas = self._canvas()
        light = self._place(canvas, "spot", 200.0, 200.0)
        spot = project_world_point(canvas.state, 400, 400, (2.0, 0.1, 0.75))[0]
        tools = self.window.light_tools
        self.assertTrue(tools.press(canvas, "aim", QPointF()))
        tools.move(QPointF(*spot))
        tools.finish()
        light = self.window.scene.objects[light.id]
        matrix = np.array(object_world_matrix(self.window.scene, light.id))
        np.testing.assert_allclose((2.0, 0.1, 0.75), matrix[:3, 3] + lights.direction(matrix) * light.light["reach"], atol=1e-5)

    def test_the_settings_box(self):
        light = self._place(self._canvas(), "omni", 200.0, 200.0).id
        panel = next(item for item in self.window.light_tools.panels if hasattr(item, "limited"))
        panel.fields["multiplier"].setValue(1.5)
        panel.on.setChecked(False)
        panel.kind.setCurrentIndex(panel.kind.findData("direct"))
        panel.kind.activated.emit(panel.kind.currentIndex())
        found = self.window.scene.objects[light].light
        self.assertEqual((1.5, False, "direct"), (found["multiplier"], found["on"], found["kind"]))
        self.assertTrue(panel.form.isRowVisible(panel.fields["outer"]))
        self.assertFalse(panel.form.isRowVisible(panel.fields["hotspot"]))
        self.assertIn("(off)", self.window._explorer_items[light].text(0))
        self.assertEqual("Turn On", self.window.object_context_menu(light).actions()[0].text())
        self.window.selection_mode.setCurrentIndex(self.window.selection_mode.findData("vertex"))
        self.assertEqual(1, len(self.errors))
        self.assertEqual("object", self.window.scene.selection_mode)
        self.window.frame_selected()
        self.assertGreater(self.window.layout.viewports[0].distance, 1.0)

    def test_the_create_page_only_shows_what_lights_use(self):
        kinds = self.window.object_types
        kinds.show_family("Lights")
        self.assertTrue(all(box.isHidden() for box in kinds.for_shapes))
        kinds.show_family("Shapes")
        self.assertFalse(any(box.isHidden() for box in kinds.for_shapes))

    def test_everything_can_be_drawn(self):
        self._floor()
        canvas = self._canvas("perspective")
        for kind in lights.KINDS:
            self._place(canvas, kind, 200.0, 220.0)
            for view in ("perspective", "top", "front", "left"):
                canvas.state.view_type = view
                image = QImage(400, 400, QImage.Format.Format_RGB32)
                image.fill(0)
                from PySide6.QtGui import QPainter
                painter = QPainter(image)
                canvas._draw_interaction_overlay(painter)
                painter.end()
            canvas.state.view_type = "perspective"
        self.assertEqual([], self.errors)

    def test_paint_light_and_take_it_off(self):
        ground, tools = self._floor(), self.window.light_tools
        self.window._run("set_active_object", {"object_id": ground})
        tools.paint_light()
        self.assertIn("no light", self.errors.pop())
        self._place(self._canvas(), "omni", 200.0, 200.0)
        tools.size = 512
        self.window._run("set_active_object", {"object_id": ground})
        before = self.window.scene.objects[ground].to_dict()
        for _again in range(2):  # the second time must not add the light twice
            tools.paint_light()
            self._wait()
            self.assertEqual([], self.errors)
            obj = self.window.scene.objects[ground]
            self.assertTrue(lights.is_painted(obj))
            self.assertEqual("UVMap", obj.mesh.active_uv_map)
            material = self.window.scene.materials[obj.material_id]
            picture = QImage.fromData(self.window._project_assets[material.texture_maps["diffuse"]])
            first = picture if not _again else first
        self.assertEqual(first, picture)
        self.assertEqual(1, len(self.window.scene.materials))
        self.assertGreater(picture.pixelColor(256, 256).red(), 150)
        self.assertLess(picture.pixelColor(2, 2).red(), 80)
        self.window.scene.validate()
        tools.take_off()
        self.assertEqual(before, self.window.scene.objects[ground].to_dict())
        self.assertEqual({}, self.window.scene.materials)

    def test_repeating_pictures_get_a_map_of_their_own(self):
        ground, tools = self._floor(repeated=True), self.window.light_tools
        self._place(self._canvas(), "omni", 200.0, 200.0)
        tools.size = 512
        self.window._run("set_active_object", {"object_id": ground})
        self.window._run("create_material", {"name": "Tiles", "material_id": "11111111-1111-4111-8111-111111111111",
                                             "diffuse_color": (0.5, 0.5, 0.5, 1.0)})
        self.window._run("assign_face_material", {"object_id": ground, "face_indices": [0],
                                                  "material_id": "11111111-1111-4111-8111-111111111111"})
        before = self.window.scene.objects[ground].to_dict()
        tools.paint_light()
        self._wait()
        obj = self.window.scene.objects[ground]
        self.assertEqual([], self.errors)
        self.assertEqual(lights.LIGHT_MAP, obj.mesh.active_uv_map)
        self.assertIn("UVMap", obj.mesh.uv_maps)
        self.assertFalse(any(obj.mesh.face_material_ids))
        tools.paint_light()
        self._wait()
        self.assertEqual("UVMap", self.window.scene.objects[ground].painted_light["map"])
        tools.take_off()
        self.assertEqual(before, self.window.scene.objects[ground].to_dict())

    def test_a_light_that_is_too_far_away(self):
        ground = self._floor()
        light = self._place(self._canvas(), "omni", 200.0, 200.0).id
        self.window._run("set_light", {"object_id": light, "settings": {"end": 0.5}})
        self.window._run("set_active_object", {"object_id": ground})
        self.window.light_tools.size = 512
        self.window.light_tools.paint_light()
        self._wait()
        self.assertIn("No light reaches", self.errors[0])
        self.assertFalse(lights.is_painted(self.window.scene.objects[ground]))


if __name__ == "__main__":
    unittest.main()
