# SPDX-License-Identifier: GPL-2.0-or-later
"""FBX files: reading, writing, and what other programs put in them."""

from __future__ import annotations

import io
import json
from pathlib import Path
import struct
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import zlib

import nexus_studio  # noqa: F401  (settles the math library first)
import numpy as np

from nexus_studio import fbx_file, groups
from nexus_studio.fbx_export import export_fbx
from nexus_studio.fbx_file import FbxError, Long, Node
from nexus_studio.fbx_import import import_fbx
from nexus_studio.scene import Material, Scene
from nexus_studio.skeleton_import import SkeletonImportError, import_skeleton_file
from nexus_studio.task_control import TaskCancelled
from nexus_studio.universal_import import import_asset
from nexus_studio.viewport_render import _world_matrices
from tests.standalone.test_cuts import HAS_QT

FILES = Path(__file__).parent / "references" / "fbx"


def picture(color=(255, 0, 0)):
    def part(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0))
            + part(b"IDAT", zlib.compress((b"\0" + bytes(color) * 2) * 2)) + part(b"IEND", b""))


def world_points(scene, obj):
    matrix = np.array(_world_matrices(scene)[obj.id])
    return np.array(obj.mesh.vertices) @ matrix[:3, :3].T + matrix[:3, 3]


def by_name(scene):
    return {obj.name: obj for obj in scene.objects.values()}


def settings(up="Z", unit=1.0):
    node = Node("GlobalSettings")
    block = node.add("Properties70")
    axis = {"Z": (2, 1, 1, -1, 0, 1), "Y": (1, 1, 2, 1, 0, 1)}[up]
    for name, value in zip(("UpAxis", "UpAxisSign", "FrontAxis", "FrontAxisSign", "CoordAxis", "CoordAxisSign"), axis):
        block.add("P", name, "int", "Integer", "", value)
    block.add("P", "UnitScaleFactor", "double", "Number", "", float(unit))
    return node


SQUARE = ((0, 0, 0), (100, 0, 0), (100, 100, 0), (0, 100, 0))


def geometry(objects, key, points=SQUARE, faces=((0, 1, 2, 3),), smoothing=None):
    node = objects.add("Geometry", Long(key), "\x00\x01Geometry", "Mesh")
    node.add("Vertices", np.array(points, dtype=np.float64).reshape(-1))
    corners = [value for face in faces for value in (*face[:-1], -face[-1] - 1)]
    node.add("PolygonVertexIndex", np.array(corners, dtype=np.int32))
    if smoothing is not None:
        layer = node.add("LayerElementSmoothing", 0)
        layer.add("MappingInformationType", "ByPolygon")
        layer.add("ReferenceInformationType", "Direct")
        layer.add("Smoothing", np.array(smoothing, dtype=np.int32))
    return node


def model(objects, key, name, kind="Mesh", **values):
    node = objects.add("Model", Long(key), name + "\x00\x01Model", kind)
    block = node.add("Properties70")
    for setting, value in values.items():
        value = value if isinstance(value, tuple) else (value,)
        block.add("P", setting.replace("_", " "), "", "", "", *value)
    return node


def links(*pairs):
    node = Node("Connections")
    for pair in pairs:
        node.add("C", "OP" if len(pair) > 2 else "OO", Long(pair[0]), Long(pair[1]), *pair[2:])
    return node


class Files(unittest.TestCase):
    def setUp(self):
        self._directory = tempfile.TemporaryDirectory()
        self.addCleanup(self._directory.cleanup)
        self.folder = Path(self._directory.name)

    def write(self, sections, name="made.fbx"):
        with open(self.folder / name, "wb") as stream:
            fbx_file.write(stream, sections, "test")
        return self.folder / name

    def there_and_back(self, scene, ids=None, **options):
        path = export_fbx(self.folder / "again.fbx", scene, ids, **options)
        result = Scene()
        return result, import_fbx(path, result)


class FileTests(Files):
    def _bytes(self):
        node = Node("Objects")
        child = node.add("Thing", Long(5_000_000_000), "Tür\x00\x01Model", 7, 2.5, True, b"\x01\x02")
        child.add("Long", np.arange(500, dtype=np.int32))
        child.add("Short", np.array([1.5, -2.0]))
        stream = io.BytesIO()
        fbx_file.write(stream, [node], "test")
        return stream.getvalue()

    def test_what_is_written_can_be_read(self):
        root, version = fbx_file.read(self._bytes())
        thing = root.first("Objects").first("Thing")
        self.assertEqual(7400, version)
        self.assertEqual([5_000_000_000, "Tür\x00\x01Model", 7, 2.5, 1, b"\x01\x02"], thing.values)
        self.assertEqual("Tür", fbx_file.label(thing.values[1]))
        self.assertEqual(list(range(500)), thing.array("Long", np.int64).tolist())
        self.assertEqual([1.5, -2.0], thing.array("Short").tolist())

    def test_text_files(self):
        text = """; FBX 7.4.0 project file
FBXHeaderExtension:  {
	FBXVersion: 7400
}
Objects:  {
	Geometry: 12, "Geometry::Box", "Mesh" {
		Vertices: *6 {
			a: 0,1.5,-2e1,
3,4,5
		}
		Shading: T
		Empty: ""
	}
}
"""
        root, version = fbx_file.read(text.encode())
        node = root.first("Objects").first("Geometry")
        self.assertEqual((7400, [12, "Geometry::Box", "Mesh"]), (version, node.values))
        self.assertEqual([0, 1.5, -20, 3, 4, 5], node.array("Vertices").tolist())
        self.assertEqual((1, ""), (node.value("Shading"), node.value("Empty")))
        for wrong in (text + "}", text[:-3], text.replace("*6", "*7")):
            with self.assertRaises(FbxError):
                fbx_file.read(wrong.encode())

    def test_damaged_files_are_refused_in_words(self):
        data = self._bytes()
        for wrong in (b"", b"hello", data[:20], data[:400], data[:27] + b"\xff" * 40 + data[67:]):
            with self.assertRaises(FbxError):
                fbx_file.read(wrong)
        for spot in range(27, len(data), 7):  # one wrong byte anywhere: an answer or a clear refusal, no crash
            broken = bytearray(data)
            broken[spot] ^= 0xFF
            try:
                fbx_file.read(bytes(broken))
            except FbxError:
                pass

    def test_old_files_say_what_to_do(self):
        data = bytearray(self._bytes())
        data[23:27] = struct.pack("<I", 6100)
        with self.assertRaisesRegex(FbxError, "FBX Converter"):
            fbx_file.read(bytes(data))

    def test_cancel(self):
        stop = threading.Event()
        stop.set()
        scene = Scene()
        with self.assertRaises(TaskCancelled):
            import_fbx(FILES / "blender_scene.fbx", scene, cancel_event=stop)
        self.assertEqual({}, scene.objects)
        scene.add_box("Box", (1, 1, 1))
        with self.assertRaises(TaskCancelled):
            export_fbx(self.folder / "box.fbx", scene, cancel_event=stop)
        self.assertEqual([], list(self.folder.iterdir()))


class OtherProgramsTests(Files):
    """Files the way 3ds Max and Blender write them."""

    def test_a_file_made_by_blender(self):
        expected = json.loads((FILES / "blender_positions.json").read_text(encoding="utf-8"))["scene"]
        scene = Scene()
        result = import_fbx(FILES / "blender_scene.fbx", scene)
        found = by_name(scene)
        self.assertEqual(set(expected), set(found))
        for name, points in expected.items():
            np.testing.assert_allclose(world_points(scene, found[name]), points, atol=1e-5)
        self.assertEqual(found["Cone"].id, found["Skewed"].parent_id)
        self.assertEqual(found["Skewed"].id, found["Flip"].parent_id)
        glass = scene.materials[found["Cone"].material_id]
        np.testing.assert_allclose(glass.diffuse_color, (0.2, 0.4, 0.6, 0.3), atol=1e-6)
        self.assertEqual(2, len(found["Flip"].mesh.uv_maps))
        text = " ".join(result.warnings)
        self.assertIn("Morph targets", text)
        self.assertIn("Cameras and lights", text)

    def test_a_moving_skeleton_made_by_blender(self):
        expected = json.loads((FILES / "blender_positions.json").read_text(encoding="utf-8"))["rig_frame_16"]["Skin"]
        scene = Scene()
        import_fbx(FILES / "blender_rig.fbx", scene)
        skin = by_name(scene)["Skin"]
        self.assertIsNotNone(skin.skin_binding)
        clip = next(iter(scene.animation_clips.values()))
        scene.evaluate_animation_frame(clip.id, 16.0)
        np.testing.assert_allclose(world_points(scene, skin), expected, atol=1e-5)

    def test_moved_pivots_and_turned_bases(self):
        objects = Node("Objects")
        geometry(objects, 1)
        model(objects, 2, "Moved", Lcl_Translation=(100.0, 0.0, 0.0), Lcl_Rotation=(0.0, 0.0, 90.0),
              PreRotation=(90.0, 0.0, 0.0), RotationActive=1, GeometricTranslation=(0.0, 0.0, 10.0),
              GeometricScaling=(2.0, 1.0, 1.0))
        scene = Scene()
        import_fbx(self.write([settings(), objects, links((2, 0), (1, 2))]), scene)
        obj = by_name(scene)["Moved"]
        # (x, y, 0) -> (2x, y, 10), a quarter turn around Z, a quarter turn around X, then 1 m along X
        expected = [(1 - y / 100, -0.1, 2 * x / 100) for x, y, _z in SQUARE]
        np.testing.assert_allclose(world_points(scene, obj), expected, atol=1e-9)
        np.testing.assert_allclose(obj.position, (1, 0, 0), atol=1e-9)  # the pivot stays the pivot
        np.testing.assert_allclose(obj.scale, (1, 1, 1), atol=1e-9)

    def test_up_axis_and_units(self):
        for up, unit, expected in (("Z", 1.0, [(x / 100, y / 100, z) for x, y, z in SQUARE]),
                                   ("Y", 1.0, [(x / 100, -z, y / 100) for x, y, z in SQUARE]),
                                   ("Z", 2.54, [(x * .0254, y * .0254, z) for x, y, z in SQUARE])):
            objects = Node("Objects")
            geometry(objects, 1)
            model(objects, 2, "Square")
            scene = Scene()
            import_fbx(self.write([settings(up, unit), objects, links((2, 0), (1, 2))]), scene)
            np.testing.assert_allclose(world_points(scene, by_name(scene)["Square"]), expected, atol=1e-9)

    def test_smoothing_groups_of_max(self):
        objects = Node("Objects")
        geometry(objects, 1, (*SQUARE, (200, 0, 0), (200, 100, 0)), ((0, 1, 2, 3), (1, 4, 5, 2)), smoothing=(5, 2))
        model(objects, 2, "Two")
        scene = Scene()
        import_fbx(self.write([settings(), objects, links((2, 0), (1, 2))]), scene)
        self.assertEqual([5, 2], list(by_name(scene)["Two"].mesh.face_smoothing))

    def test_dummies_that_hold_several_models_become_groups(self):
        objects = Node("Objects")
        geometry(objects, 1)
        model(objects, 2, "Head", "Null", Lcl_Translation=(0.0, 0.0, 100.0))
        for key, name in ((3, "One"), (4, "Two")):
            model(objects, key, name)
        model(objects, 5, "Lonely", "Null", Lcl_Translation=(500.0, 0.0, 0.0))
        model(objects, 6, "Three")
        scene = Scene()
        import_fbx(self.write([settings(), objects, links((2, 0), (3, 2), (4, 2), (5, 0), (6, 5), (1, 3), (1, 4),
                                                          (1, 6))]), scene)
        found = by_name(scene)
        self.assertEqual({"Head", "One", "Two", "Three"}, set(found))
        self.assertEqual("closed", found["Head"].group)
        self.assertEqual(found["Head"].id, found["One"].parent_id)
        self.assertIsNone(found["Three"].parent_id)
        np.testing.assert_allclose(found["Three"].position, (5, 0, 0))

    def test_links_in_a_circle_are_refused(self):
        objects = Node("Objects")
        model(objects, 2, "A")
        model(objects, 3, "B")
        scene = Scene()
        with self.assertRaisesRegex(FbxError, "circle"):
            import_fbx(self.write([settings(), objects, links((2, 3), (3, 2))]), scene)
        self.assertEqual({}, scene.objects)

    def test_an_avatar_in_the_wrong_units(self):
        objects = Node("Objects")
        model(objects, 1, "mPelvis", "LimbNode", Lcl_Translation=(0.0, 0.0, 1.0))
        model(objects, 2, "mHead", "LimbNode", Lcl_Translation=(0.0, 0.0, 0.6))
        path = self.write([settings(), objects, links((1, 0), (2, 1))])  # meters, although it says centimeters
        bones = {bone.name: bone for bone in import_skeleton_file(path).skeleton.bones}
        self.assertAlmostEqual(1.6, bones["mHead"].head[2], places=6)

    def test_a_file_without_models_or_bones(self):
        path = self.write([settings(), Node("Objects"), links()])
        with self.assertRaisesRegex(FbxError, "no models"):
            import_fbx(path, Scene())
        with self.assertRaisesRegex(SkeletonImportError, "no skeleton"):
            import_skeleton_file(path)


class PictureTests(Files):
    def _file(self, name):
        objects = Node("Objects")
        geometry(objects, 1)
        model(objects, 2, "Square")
        objects.add("Material", Long(3), "Paint\x00\x01Material", "")
        node = objects.add("Texture", Long(4), "Picture\x00\x01Texture", "")
        node.add("FileName", name)
        return self.write([settings(), objects, links((2, 0), (1, 2), (3, 2), (4, 3, "DiffuseColor"))])

    def test_pictures_beside_the_file(self):
        (self.folder / "textures").mkdir()
        (self.folder / "textures" / "wood.png").write_bytes(picture())
        scene = Scene()
        result = import_fbx(self._file("D:\\Work\\maps\\wood.png"), scene)
        self.assertEqual([picture()], list(result.assets.values()))
        self.assertEqual(["image/png"], list(result.media_types.values()))
        paint = next(iter(scene.materials.values()))
        self.assertEqual(("Paint", (1, 1, 1, 1)), (paint.name, tuple(paint.diffuse_color)))
        self.assertEqual(list(result.assets), [paint.texture_maps["diffuse"]])

    def test_pictures_elsewhere_are_never_opened(self):
        with tempfile.TemporaryDirectory() as other:
            secret = Path(other) / "secret.png"
            secret.write_bytes(picture())
            for name in (str(secret), f"..\\{Path(other).name}\\secret.png", "\\\\server\\share\\secret.png"):
                result = import_fbx(self._file(name), Scene())
                self.assertEqual({}, result.assets)
                self.assertTrue(any("secret.png was not found" in warning for warning in result.warnings))


class RoundTripTests(Files):
    def _scene(self):
        scene = Scene()
        table = scene.add_box("Table", (1, 2, 0.5))
        table.position, table.rotation_degrees = (1, 2, 0.3), (10, 20, 30)
        leg = scene.add_cylinder("Leg", 0.1, 1.0)
        leg.parent_id, leg.position, leg.scale = table.id, (0.2, 0.3, -0.4), (1, 2, 1)
        ball = scene.add_sphere("Mirrored", 0.3)
        ball.position, ball.scale, ball.rotation_degrees = (-2, 0, 1), (-1, 1, 1), (0, 0, 40)
        scene.set_smoothing([ball.id], "auto")
        pair = [scene.add_box(name, (0.3, 0.3, 0.3)) for name in ("One", "Two")]
        pair[1].position = (3, 1, 0)
        groups.group_objects(scene, [item.id for item in pair], "Pair")
        red = scene.add_material(Material(name="Röd", diffuse_color=(1, 0, 0, 0.5)))
        wood = scene.add_material(Material(name="Wood", texture_maps={"diffuse": "x"}))
        table.mesh.face_material_ids = [red.id] + [wood.id] * (len(table.mesh.faces) - 1)
        return scene

    def test_everything_comes_back(self):
        scene = self._scene()
        for up in "ZY":
            for triangulate in (False, True):
                with self.subTest(up=up, triangulate=triangulate):
                    again, result = self.there_and_back(scene, assets={"x": picture()}, media_types={"x": "image/png"},
                                                        up_axis=up, triangulate=triangulate)
                    self.assertEqual((), tuple(result.warnings))
                    old, new = by_name(scene), by_name(again)
                    self.assertEqual(set(old), set(new))
                    for name, obj in old.items():
                        self.assertEqual(obj.group, new[name].group)
                        np.testing.assert_allclose(new[name].position, obj.position, atol=1e-9)
                        np.testing.assert_allclose(new[name].scale, obj.scale, atol=1e-6)
                        parent = scene.objects[obj.parent_id].name if obj.parent_id else None
                        self.assertEqual(parent, again.objects[new[name].parent_id].name if new[name].parent_id else None)
                        if obj.group:
                            continue
                        np.testing.assert_allclose(world_points(again, new[name]), world_points(scene, obj), atol=1e-9)
                        if triangulate:
                            self.assertEqual({3}, {len(face) for face in new[name].mesh.faces})
                        else:
                            self.assertEqual(obj.mesh.faces, new[name].mesh.faces)
                            self.assertEqual(list(obj.mesh.face_smoothing or [0] * len(obj.mesh.faces)),
                                             list(new[name].mesh.face_smoothing))
                    paints = {item.name: item for item in again.materials.values()}
                    np.testing.assert_allclose(paints["Röd"].diffuse_color, (1, 0, 0, 0.5))
                    self.assertEqual([picture()], list(result.assets.values()))
                    self.assertEqual(list(result.assets), [paints["Wood"].texture_maps["diffuse"]])

    def test_pictures_inside_or_next_to_the_file(self):
        scene, given = self._scene(), {"assets": {"x": picture()}, "media_types": {"x": "image/png"}}
        self.there_and_back(scene, **given)
        self.assertEqual(["again.fbx"], [path.name for path in self.folder.iterdir()])
        again, result = self.there_and_back(scene, embed=False, **given)
        self.assertEqual([picture()], [path.read_bytes() for path in self.folder.glob("*.png")])
        self.assertEqual([picture()], list(result.assets.values()))

    def test_only_the_chosen_objects(self):
        scene = self._scene()
        found = by_name(scene)
        again, _result = self.there_and_back(scene, (found["Leg"].id, found["One"].id), assets={}, media_types={})
        new = by_name(again)
        self.assertEqual({"Leg", "One"}, set(new))
        np.testing.assert_allclose(world_points(again, new["Leg"]), world_points(scene, found["Leg"]), atol=1e-9)

    def test_weights_and_animation(self):
        scene = Scene()
        import_fbx(FILES / "blender_rig.fbx", scene)
        clip = next(iter(scene.animation_clips.values()))
        for up in "ZY":
            again, _result = self.there_and_back(scene, up_axis=up)
            old, new = by_name(scene)["Skin"], by_name(again)["Skin"]
            self.assertEqual([len(row) for row in old.skin_binding.weights],
                             [len(row) for row in new.skin_binding.weights])
            names = [{bone.id: bone.name for bone in next(iter(item.skeletons.values())).bones} for item in (scene, again)]
            for before, after in zip(old.skin_binding.weights, new.skin_binding.weights):
                self.assertEqual({names[0][key]: round(value, 6) for key, value in before.items()},
                                 {names[1][key]: round(value, 6) for key, value in after.items()})
            for frame in (0.0, 9.0, 22.0):
                scene.evaluate_animation_frame(clip.id, frame)
                again.evaluate_animation_frame(next(iter(again.animation_clips)), frame)
                np.testing.assert_allclose(world_points(again, new), world_points(scene, old), atol=1e-5)
        still, _result = self.there_and_back(scene, animation=False)
        self.assertEqual({}, still.animation_clips)
        self.assertEqual(1, len(still.skeletons))

    def test_a_skeleton_alone(self):
        result = import_skeleton_file(FILES / "blender_rig.fbx")
        self.assertEqual("fbx", result.source_format)
        self.assertLessEqual({"root", "arm", "hand"}, {bone.name for bone in result.skeleton.bones})

    def test_import_as_one_step(self):
        scene = Scene()
        result = import_asset(FILES / "blender_scene.fbx", scene)
        self.assertEqual(("fbx", 3), (result.format, len(result.object_ids)))


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class WindowTests(unittest.TestCase):
    if HAS_QT:
        from tests.standalone import test_part_editing as _source
        _tests = _source.PartEditingWindowTests
        setUpClass = classmethod(_tests.setUpClass.__func__)
        setUp, tearDown = _tests.setUp, _tests.tearDown

    def _until(self, name):
        from PySide6.QtWidgets import QApplication
        end = time.time() + 60
        while getattr(self.window, name, None) is not None and time.time() < end:
            QApplication.processEvents()
            time.sleep(0.005)
        self.assertIsNone(getattr(self.window, name, None))

    def _import(self, path):
        with patch("nexus_studio.qt_app.QFileDialog.getOpenFileName", return_value=(str(path), "")), \
                patch("nexus_studio.qt_app.QMessageBox.information") as notice:
            self.window.import_model()
            self._until("_import_worker")
        self.assertEqual(1, notice.call_count)

    def _export(self, answer, change=None):
        from PySide6.QtWidgets import QDialog
        from nexus_studio.fbx_options import FbxOptions
        target = Path(self.directory.name) / "Box.fbx"

        def shown(dialog):
            self.dialog = {name: not getattr(dialog, name).isHidden() for name in ("embed", "animation", "triangulate")}
            if change:
                change(dialog)
            return QDialog.DialogCode.Accepted if answer else QDialog.DialogCode.Rejected
        with patch("nexus_studio.qt_app.QFileDialog.getSaveFileName", return_value=(str(target), "")), \
                patch.object(FbxOptions, "exec", shown):
            self.window.export_model("fbx")
        self._until("_export_worker")
        return target

    def test_export_and_import(self):
        window = self.window
        self.assertFalse(self._export(False).exists())
        target = self._export(True, lambda dialog: dialog.triangulate.setChecked(True))
        self.assertEqual({"embed": False, "animation": False, "triangulate": True}, self.dialog)
        self.assertEqual([], self.errors)
        self.assertTrue(target.exists())
        kept = []
        self._export(False, lambda dialog: kept.append(dialog.triangulate.isChecked()))
        self.assertEqual([True], kept)  # remembered
        before = set(window.scene.objects)
        self._import(target)
        self.assertEqual([], self.errors)
        new = [window.scene.objects[item] for item in window.scene.objects if item not in before]
        self.assertEqual([{3}], [{len(face) for face in obj.mesh.faces} for obj in new])
        self.assertEqual([new[0].id], window.scene.selected_object_ids)
        np.testing.assert_allclose(world_points(window.scene, new[0]).max(axis=0),
                                   world_points(window.scene, window.scene.objects[self.box.id]).max(axis=0), atol=1e-9)

    def test_a_group_comes_in_as_one_thing(self):
        window, scene = self.window, Scene()
        pair = [scene.add_box(name, (1, 1, 1)) for name in ("One", "Two")]
        groups.group_objects(scene, [item.id for item in pair], "Pair")
        path = export_fbx(Path(self.directory.name) / "Pair.fbx", scene)
        count = len(window.scene.objects)
        self._import(path)
        self.assertEqual([], self.errors)
        self.assertEqual("Pair", window.scene.objects[window.scene.active_object_id].name)
        self.assertEqual(count + 3, len(window.scene.objects))
        window.undo()
        self.assertEqual(count, len(window.scene.objects))

    def test_the_menu_and_the_button(self):
        from PySide6.QtGui import QAction
        from PySide6.QtWidgets import QPushButton
        self.assertTrue([item for item in self.window.findChildren(QAction) if item.text() == "Export FBX (.fbx)…"])
        self.assertTrue([item for item in self.window.findChildren(QPushButton) if item.text() == "Export Selected FBX…"])


if __name__ == "__main__":
    unittest.main()
