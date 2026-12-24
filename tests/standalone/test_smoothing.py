# SPDX-License-Identifier: GPL-2.0-or-later
"""Smoothing groups: shading, editing, file formats and the Smooth controls."""

import base64
import importlib.util
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from nexus_studio.boolean_ops import boolean_mesh
from nexus_studio.collada_export import export_collada
from nexus_studio.collada_io import import_collada
from nexus_studio.gltf_io import import_gltf
from nexus_studio.gpu_viewport import build_mesh_geometry
from nexus_studio.live_mesh import build_snapshot
from nexus_studio.maya_ascii_io import import_maya_ascii
from nexus_studio.obj_io import export_obj, import_obj
from nexus_studio.operations import OperationEngine
from nexus_studio.scene import MeshData, Scene, SceneError
from nexus_studio.smoothing import auto_groups, groups_from_edges, groups_from_normals, mesh_corner_normals
from nexus_studio.viewport import ViewportLayout

from tests.standalone import test_part_editing

HAS_QT = importlib.util.find_spec("PySide6") is not None
FLAT = [0] * 6


def corner_blocks(mesh):
    """Corner normals as one array per face."""
    normals, start, result = mesh_corner_normals(mesh), 0, []
    for face in mesh.faces:
        result.append(normals[start:start + len(face)])
        start += len(face)
    return result


class ShadingTests(unittest.TestCase):
    def test_starter_shapes_are_round_where_they_should_be(self):
        scene = Scene()
        self.assertEqual(FLAT, scene.add_box("Box", (1, 1, 1)).mesh.face_smoothing)
        ball = scene.add_sphere("Ball", 2.0).mesh
        expected = np.array([ball.vertices[index] for face in ball.faces for index in face]) / 2.0
        self.assertGreater(np.einsum("ij,ij->i", mesh_corner_normals(ball), expected).min(), 0.999)
        tube = scene.add_cylinder("Tube", 1.0, 2.0).mesh
        for face, normals in zip(tube.faces, corner_blocks(tube)):
            cap = len(face) > 4
            for index, normal in zip(face, normals):
                x, y, z = tube.vertices[index]
                np.testing.assert_allclose(normal, (0, 0, np.sign(z)) if cap else (x, y, 0), atol=1e-6)

    def test_groups_blend_only_polygons_that_share_one(self):
        mesh = MeshData([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (1, 0, -1), (1, 1, -1)],
                        [(0, 1, 2, 3), (1, 4, 5, 2)])
        for masks, blended in (([], False), ([0, 0], False), ([1, 2], False), ([1, 1], True), ([5, 4], True)):
            with self.subTest(masks):
                mesh.face_smoothing = masks
                first, second = corner_blocks(mesh)
                np.testing.assert_allclose(first[0], (0, 0, 1), atol=1e-9)
                np.testing.assert_allclose(first[1], (0.5 ** 0.5, 0, 0.5 ** 0.5) if blended else (0, 0, 1), atol=1e-9)
                np.testing.assert_allclose(second[0], (0.5 ** 0.5, 0, 0.5 ** 0.5) if blended else (1, 0, 0), atol=1e-9)

    def test_split_vertices_still_blend_and_back_to_back_sheets_do_not_cancel(self):
        ball = Scene().add_sphere("Ball", 1.0).mesh
        split = MeshData([ball.vertices[index] for face in ball.faces for index in face], [])
        split.faces = [tuple(range(start, start + len(face))) for start, face in zip(
            np.cumsum([0] + [len(face) for face in ball.faces]).tolist(), ball.faces)]
        split.face_smoothing = list(ball.face_smoothing)
        np.testing.assert_allclose(mesh_corner_normals(ball), mesh_corner_normals(split), atol=1e-9)
        sheet = MeshData([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)] * 2, [(0, 1, 2, 3), (7, 6, 5, 4)],
                         face_smoothing=[1, 1])
        front, back = corner_blocks(sheet)
        np.testing.assert_allclose(front, [(0, 0, 1)] * 4)
        np.testing.assert_allclose(back, [(0, 0, -1)] * 4)

    def test_auto_smooth_follows_the_angle_and_keeps_touching_parts_apart(self):
        box = Scene().add_box("Box", (1, 1, 1)).mesh
        self.assertEqual(FLAT, auto_groups(box.vertices, box.faces, 89))
        self.assertEqual([1] * 6, auto_groups(box.vertices, box.faces, 90))
        strip = Scene().add_plane("Strip", 4, 1, segments=(4, 1)).mesh
        both = auto_groups(strip.vertices, strip.faces, 45, only=[0, 1], existing=[1, 1, 1, 1])
        self.assertEqual([1, 1], both[2:])
        self.assertEqual(both[0], both[1])
        self.assertFalse(both[0] & 1)

    def test_stored_normals_and_hard_edges_become_groups(self):
        tube = Scene().add_cylinder("Tube", 1.0, 2.0).mesh
        self.assertEqual(tube.face_smoothing, groups_from_normals(tube.vertices, tube.faces, mesh_corner_normals(tube)))
        flat = MeshData(tube.vertices, tube.faces)
        self.assertFalse(any(groups_from_normals(tube.vertices, tube.faces, mesh_corner_normals(flat))))
        rims = [edge for face in tube.faces if len(face) > 4 for edge in zip(face, face[1:] + face[:1])]
        self.assertEqual(tube.face_smoothing,
                         groups_from_edges(tube.vertices, tube.faces, [True] * len(tube.faces), rims))
        self.assertFalse(any(groups_from_edges(tube.vertices, tube.faces, [False] * len(tube.faces))))

    def test_the_views_draw_the_smooth_shading(self):
        scene = Scene()
        ball = scene.add_sphere("Ball", 1.0)
        view = ViewportLayout().viewports[0]

        def drawn():
            data = np.frombuffer(build_mesh_geometry(scene, view).triangles, dtype=np.float32).reshape(-1, 10)
            return np.abs(np.einsum("ij,ij->i", data[:, :3], data[:, 3:6]) - 1.0).max()

        self.assertLess(drawn(), 1e-3)
        scene.set_smoothing([ball.id], "sharp")
        self.assertGreater(drawn(), 1e-3)


class EditingTests(unittest.TestCase):
    def setUp(self):
        self.scene = Scene()
        self.box = self.scene.add_box("Box", (1, 1, 1))
        self.box.mesh.face_smoothing = [1, 2, 4, 8, 16, 32]

    def test_edits_keep_the_groups_of_untouched_polygons(self):
        def run(change):
            mesh = MeshData.from_dict(self.box.mesh.to_dict())
            change(mesh)
            mesh.validate()
            return mesh.face_smoothing

        groups = self.box.mesh.face_smoothing
        self.assertEqual(groups + [2, 0, 0, 0, 0], run(lambda mesh: mesh.extrude_face(1, 0.5)))
        self.assertEqual(groups + [2, 0, 0, 0, 0], run(lambda mesh: mesh.extrude_faces([1], 0.5)))
        self.assertEqual(groups + [2] * 4, run(lambda mesh: mesh.inset_face(1, 0.1)))
        self.assertEqual(groups + [2], run(lambda mesh: mesh.triangulate_faces([1])))
        self.assertEqual(groups * 2, run(lambda mesh: mesh.solidify(0.1)))
        self.assertEqual([1] * 24, run(lambda mesh: mesh.subdivide_catmull_clark()))
        for beveled in (run(lambda mesh: mesh.bevel_all_edges(0.1, 2)),
                        run(lambda mesh: mesh.bevel_selected_edges([(0, 1)], 0.1, 3))):
            self.assertEqual(groups, beveled[:6])
            self.assertTrue(any(beveled[6:]))

    def test_a_bevel_leaves_the_flat_sides_flat(self):
        for bevel in (lambda mesh: mesh.bevel_all_edges(0.1, 2),
                      lambda mesh: mesh.bevel_selected_edges([(0, 1)], 0.1, 3)):
            mesh = MeshData.from_dict(self.box.mesh.to_dict())
            flat = [normals[0] for normals in corner_blocks(mesh)]
            bevel(mesh)
            for side, normals in zip(flat, corner_blocks(mesh)):
                np.testing.assert_allclose(normals, np.tile(side, (len(normals), 1)), atol=1e-9)

    def test_deleting_and_projecting_keep_the_groups(self):
        self.scene.delete_faces(self.box.id, [0, 3])
        self.assertEqual([2, 4, 16, 32], self.box.mesh.face_smoothing)
        self.scene.create_planar_uv_map(self.box.id, "Map", projection="spherical")
        self.assertEqual([2, 4, 16, 32], self.box.mesh.face_smoothing)

    def test_old_projects_have_no_groups_and_bad_ones_are_refused(self):
        plain = Scene().add_mesh("Plain", MeshData([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)])).mesh
        self.assertNotIn("face_smoothing", plain.to_dict())
        self.assertEqual([], MeshData.from_dict(plain.to_dict()).face_smoothing)
        for bad in ([1, 1], [-1], [2 ** 32], [True], "x"):
            with self.subTest(bad), self.assertRaises(SceneError):
                MeshData.from_dict({**plain.to_dict(), "face_smoothing": bad})

    def test_changing_a_shape_keeps_a_sharp_look(self):
        tube = self.scene.add_cylinder("Tube", 1.0, 1.0)
        self.scene.set_shape(tube.id, {"segments": 12})
        self.assertEqual([0, 0] + [1] * 12, tube.mesh.face_smoothing)
        self.scene.set_smoothing([tube.id], "sharp")
        self.scene.set_shape(tube.id, {"radius": 2.0})
        self.scene.set_shape(tube.id, {"segments": 16})
        self.assertEqual([0] * 18, tube.mesh.face_smoothing)

    def test_boolean_results_are_smoothed_again(self):
        if importlib.util.find_spec("manifold3d") is None:
            self.skipTest("manifold3d is optional")
        cutter = self.scene.add_cylinder("Cutter", 0.2, 3.0)
        boolean_mesh(self.scene, self.box.id, cutter.id, "difference")
        self.assertEqual(len(self.box.mesh.faces), len(self.box.mesh.face_smoothing))
        self.assertTrue(any(self.box.mesh.face_smoothing))

    def test_smoothing_operations_and_undo(self):
        engine = OperationEngine(self.scene)
        before = list(self.box.mesh.face_smoothing)

        def groups():
            return engine.scene.objects[self.box.id].mesh.face_smoothing

        engine.execute("set_smoothing", {"object_ids": [self.box.id], "mode": "smooth"})
        self.assertEqual([1] * 6, groups())
        engine.execute("set_smoothing", {"object_ids": [self.box.id], "mode": "sharp", "face_indices": [2]})
        self.assertEqual([1, 1, 0, 1, 1, 1], groups())
        engine.execute("set_smoothing", {"object_ids": [self.box.id], "mode": "smooth", "face_indices": [2, 3]})
        self.assertEqual([1, 1, 2, 2, 1, 1], groups())
        engine.execute("toggle_smoothing_group", {"object_id": self.box.id, "face_indices": [0], "group": 32, "on": True})
        self.assertEqual(1 | 1 << 31, groups()[0])
        engine.execute("toggle_smoothing_group", {"object_id": self.box.id, "face_indices": [0], "group": 1, "on": False})
        self.assertEqual(1 << 31, groups()[0])
        for _step in range(5):
            self.assertTrue(engine.undo())
        self.assertEqual(before, groups())


class FileTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def _scene(self):
        scene = Scene()
        tube = scene.add_cylinder("Tube", 1.0, 2.0)
        tube.scale, tube.rotation_degrees = (1.0, 2.0, 1.5), (20.0, 30.0, 40.0)
        scene.add_box("Box", (1, 1, 1))
        return scene, tube

    def test_obj_and_collada_bring_the_same_groups_back(self):
        for write, read, name in ((export_obj, import_obj, "a.obj"), (export_collada, import_collada, "a.dae")):
            for uv in (False, True):
                with self.subTest(name, uv=uv):
                    scene, tube = self._scene()
                    if uv:
                        scene.create_planar_uv_map(tube.id, "Map", projection="spherical")
                    write(self.folder / name, scene, tuple(scene.objects))
                    back = Scene()
                    read(self.folder / name, back)
                    self.assertEqual([tube.mesh.face_smoothing, FLAT],
                                     [obj.mesh.face_smoothing for obj in back.objects.values()])

    def test_mirrored_objects_export_normals_that_point_outward(self):
        scene = Scene()
        ball = scene.add_sphere("Ball", 1.0, segments=12, rings=8)
        ball.scale = (-1.0, 1.0, 1.0)
        export_collada(self.folder / "m.dae", scene, (ball.id,))
        import xml.etree.ElementTree as ET
        values = {item.get("id"): [float(value) for value in item.text.split()]
                  for item in ET.parse(self.folder / "m.dae").iter() if item.tag.endswith("float_array")}
        primitive = next(item for item in ET.parse(self.folder / "m.dae").iter() if item.tag.endswith("polylist"))
        indices = [int(value) for value in next(item for item in primitive if item.tag.endswith("}p")).text.split()]
        points = np.array(values["positions-array-0"]).reshape(-1, 3)[indices[0::2]]
        normals = np.array(values["normals-array-0"]).reshape(-1, 3)[indices[1::2]]
        self.assertGreater(np.einsum("ij,ij->i", points, normals).min(), 0.99)

    def test_meshes_without_a_choice_export_as_before(self):
        scene = Scene()
        scene.add_mesh("Plain", MeshData([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)]))
        export_obj(self.folder / "p.obj", scene, tuple(scene.objects))
        export_collada(self.folder / "p.dae", scene, tuple(scene.objects))
        self.assertNotIn("vn ", (self.folder / "p.obj").read_text())
        self.assertNotIn("\ns ", (self.folder / "p.obj").read_text())
        self.assertNotIn("NORMAL", (self.folder / "p.dae").read_text())

    def test_obj_smoothing_numbers_work_without_normals(self):
        (self.folder / "s.obj").write_text(
            "v 0 0 0\nv 1 0 0\nv 0 1 0\nv 0 0 1\ns 3\nf 1 2 3\ns off\nf 1 3 4\ns 34\nf 1 4 2\n")
        scene = Scene()
        import_obj(self.folder / "s.obj", scene)
        self.assertEqual([4, 0, 2], next(iter(scene.objects.values())).mesh.face_smoothing)

    def test_gltf_normals_become_groups(self):
        points = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 0, 0), (0, 1, 0), (1, 1, -1)]
        for blended in (True, False):
            normals = [(0, 0, 1), (0, 0.6, 0.8), (0, 0.6, 0.8)] + (
                [(0, 0.6, 0.8), (0, 0.6, 0.8), (0.6, 0, 0.8)] if blended else [(0.6, 0, 0.8)] * 3)
            data = b"".join(struct.pack("<3f", *row) for row in points + normals)
            import json
            view = {"buffer": 0, "byteLength": 72}
            (self.folder / "n.gltf").write_text(json.dumps({
                "asset": {"version": "2.0"},
                "buffers": [{"byteLength": 144, "uri": "data:application/octet-stream;base64," + base64.b64encode(data).decode()}],
                "bufferViews": [{**view, "byteOffset": 0}, {**view, "byteOffset": 72}],
                "accessors": [{"bufferView": index, "componentType": 5126, "count": 6, "type": "VEC3"} for index in (0, 1)],
                "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "NORMAL": 1}}]}],
                "nodes": [{"mesh": 0}], "scenes": [{"nodes": [0]}], "scene": 0}))
            scene = Scene()
            import_gltf(self.folder / "n.gltf", scene)
            self.assertEqual([1, 1] if blended else [0, 0], next(iter(scene.objects.values())).mesh.face_smoothing)

    def test_maya_hard_edges_become_groups(self):
        for hard, expected in ((0, [0, 0]), (1, [1, 1])):
            (self.folder / "m.ma").write_text(f'''//Maya ASCII 2024 scene
requires maya "2024";
createNode transform -n "Sheet";
createNode mesh -n "SheetShape" -p "Sheet";
setAttr ".vt[0:3]" -type "float3" 0 0 0 100 0 0 0 100 0 100 100 50;
setAttr ".ed[0:4]" -type "float3" 0 1 1 1 2 {hard} 2 0 1 1 3 1 3 2 1;
setAttr ".fc[0:1]" -type "polyFaces" f 3 0 1 2 f 3 3 4 -2;
''')
            scene = Scene()
            import_maya_ascii(self.folder / "m.ma", scene)
            self.assertEqual(expected, next(iter(scene.objects.values())).mesh.face_smoothing)

    def test_live_preview_sends_the_smooth_shading(self):
        scene = Scene()
        ball = scene.add_sphere("Ball", 1.0)
        ball.scale = (-1.0, 1.0, 1.0)
        for surface in build_snapshot(scene, [ball.id])["meshes"][0]["faces"]:
            corners = np.frombuffer(base64.b64decode(surface["packed"]["vertices"]), dtype=np.uint8).reshape(-1, 52)
            values = corners[:, :24].copy().view("<f4")
            facing = np.einsum("ij,ij->i", values[:, :3], values[:, 3:6])
            self.assertGreater(facing.min(), 0.99)


@unittest.skipUnless(HAS_QT, "PySide6 is an optional desktop dependency")
class SmoothControlsTests(unittest.TestCase):
    _window_tests = test_part_editing.PartEditingWindowTests
    setUpClass = classmethod(_window_tests.setUpClass.__func__)
    setUp, tearDown = _window_tests.setUp, _window_tests.tearDown
    _drag, _select_top = _window_tests._drag, _window_tests._select_top

    def _click(self, name, move=(0, 0), release=True):
        self.window.activate_viewport(self.canvas.state.viewport_id)
        middle = self.canvas._edit_gizmos.bar_items()[name][0].center()
        self._drag((middle.x(), middle.y()), move, release=release)

    def _groups(self):
        return self.window.scene.objects[self.box.id].mesh.face_smoothing

    def test_buttons_in_the_view_smooth_the_object(self):
        self.assertNotIn("auto", self.canvas._edit_gizmos.bar_items())
        self._click("smooth")
        self._click("round")
        self.assertEqual([1] * 6, self._groups())
        self._click("sharp")
        self.assertEqual(FLAT, self._groups())
        self._click("auto")
        self.assertEqual(FLAT, self._groups())
        self._click("smooth")
        self.assertNotIn("auto", self.canvas._edit_gizmos.bar_items())
        self.assertEqual([], self.errors)

    def test_dragging_angle_shows_the_result_and_is_one_undo_step(self):
        self._click("smooth")
        steps = len(self.window.engine._undo)
        self._click("angle", (110, 0), release=False)
        self.assertEqual(100.0, self.window.smooth_angle.value())
        self.assertEqual([1] * 6, self._groups())
        self.canvas._edit_gizmos.cancel()
        self.assertEqual(45.0, self.window.smooth_angle.value())
        self.assertEqual(FLAT, self._groups())
        self._click("angle", (110, 0))
        self.assertEqual([1] * 6, self._groups())
        self.assertEqual(steps + 1, len(self.window.engine._undo))
        self.window.engine.undo()
        self.assertEqual(FLAT, self._groups())

    def test_selected_polygons_and_the_32_groups(self):
        self._select_top("face")
        top = self.scene.selected_face_indices[0]
        panel = self.window.smoothing_panel
        self.assertTrue(panel.group_box.isVisibleTo(panel))
        panel.groups[4].click()
        self.assertEqual([16 if index == top else 0 for index in range(6)], self._groups())
        self.assertTrue(panel.groups[4].isChecked())
        self.scene.set_component_selection(self.box.id, "face", [0, 1])
        self.window.refresh_scene()
        self.assertFalse(panel.groups[4].isChecked())
        self.assertTrue(panel.groups[4].property("partly"))
        self.scene.set_component_selection(self.box.id, "face", [])
        self.window.refresh_scene()
        self.window.smoothing_tools.apply("smooth")  # nothing selected: only a hint, no change
        self.assertEqual(16, sum(self._groups()))
        self.window.set_edit_level("object")
        self.assertFalse(panel.group_box.isVisibleTo(panel))
        with patch("nexus_studio.smoothing_tools.QInputDialog.getItem", return_value=("5", True)) as ask:
            panel.select_button.click()
        self.assertEqual(["5"], ask.call_args.args[3])
        self.assertEqual(("face", [top]), (self.scene.selection_mode, self.scene.selected_face_indices))
        self.assertEqual([], self.errors)


class BlenderFileTests(unittest.TestCase):
    def test_ruth2_body_imports_smooth_and_keeps_nail_edges(self):
        from nexus_studio.blend_io import import_blend
        path = Path(__file__).resolve().parents[2] / "Test Files" / "Ruth2v4Dev_PartialLindenSkeleton (1).blend"
        if not path.is_file():
            self.skipTest("the avatar test file is not in this checkout")
        scene = Scene()
        import_blend(path, scene)
        groups = {obj.name: set(obj.mesh.face_smoothing) for obj in scene.objects.values()}
        self.assertEqual({1}, groups["Ruth2v4Body"])
        self.assertGreater(len(groups["Ruth2v4FingernailsShort"]), 1)


if __name__ == "__main__":
    unittest.main()
