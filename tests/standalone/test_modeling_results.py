# SPDX-License-Identifier: GPL-2.0-or-later
"""Extrude, Bevel, Boolean, linking and mirrored exports give the result 3ds Max users expect."""

from collections import Counter, defaultdict
import importlib.util
from pathlib import Path
import struct
import tempfile
import unittest

import numpy as np

from nexus_studio.obj_io import export_obj, import_obj
from nexus_studio.operations import OperationEngine, OperationError, OperationRequest
from nexus_studio.scene import Material, MeshData, Scene
from nexus_studio.stl_io import export_stl
from nexus_studio.viewport_render import object_world_matrix


def volume(points, faces):
    points = np.asarray(points, dtype=float)
    return sum(np.dot(points[face[0]], np.cross(points[face[i]], points[face[i + 1]])) / 6
               for face in faces for i in range(1, len(face) - 1))


def closed(mesh):
    uses = defaultdict(list)
    for face in mesh.faces:
        for start, end in zip(face, face[1:] + face[:1]):
            uses[min(start, end), max(start, end)].append((start, end))
    return all(len(use) == 2 and use[0] == use[1][::-1] for use in uses.values())


def side(mesh, face):
    """Which side of a box a polygon faces, such as (0, 0, 1) for the top."""
    a, b, c = (np.array(mesh.vertices[index]) for index in face[:3])
    normal = np.cross(b - a, c - a)
    return tuple(int(value) for value in np.round(normal / np.linalg.norm(normal)))


class ExtrudeTests(unittest.TestCase):
    def test_nothing_is_left_inside(self):
        for faces, count, size in (([1], 10, 1.5), ([1, 2], 12, None)):
            with self.subTest(faces=faces):
                mesh = Scene().add_box("Box", (1, 1, 1)).mesh
                caps, sides = mesh.extrude_faces(faces, 0.5)
                self.assertEqual(tuple(faces), caps)
                self.assertEqual(count, len(mesh.faces))
                self.assertEqual(len(mesh.faces) - 6, len(sides))
                self.assertTrue(closed(mesh))
                if size:
                    self.assertAlmostEqual(size, volume(mesh.vertices, mesh.faces))
        mesh.extrude_face(1, 0.25)
        self.assertTrue(closed(mesh))

    def test_pushing_in_and_beveling_afterwards_work(self):
        mesh = Scene().add_box("Box", (1, 1, 1)).mesh
        mesh.extrude_face(1, -0.25)
        self.assertTrue(closed(mesh))
        self.assertAlmostEqual(0.75, volume(mesh.vertices, mesh.faces))
        mesh = Scene().add_box("Box", (1, 1, 1)).mesh
        mesh.extrude_face(1, 0.5)
        mesh.bevel_selected_edges([tuple(sorted(mesh.faces[1][:2]))], 0.1)
        self.assertTrue(closed(mesh))

    def test_a_region_leaves_no_loose_points(self):
        mesh = MeshData([(x, y, 0) for y in range(3) for x in range(3)],
                        [(0, 1, 4, 3), (1, 2, 5, 4), (3, 4, 7, 6), (4, 5, 8, 7)])
        mesh.extrude_faces([0, 1, 2, 3], 1.0)
        self.assertEqual(set(range(len(mesh.vertices))), {index for face in mesh.faces for index in face})
        self.assertEqual((1, 1, 1), mesh.vertices[4])
        self.assertEqual(12, len(mesh.faces))

    def test_walls_take_the_material_they_grew_from(self):
        mesh = Scene().add_box("Box", (1, 1, 1)).mesh
        mesh.face_material_ids = list("abcdef")
        mesh.extrude_faces([1, 2], 0.5)
        self.assertEqual(list("abcdef"), mesh.face_material_ids[:6])
        self.assertEqual({"b": 3, "c": 3}, Counter(mesh.face_material_ids[6:]))


class MaterialTests(unittest.TestCase):
    def test_bevel_keeps_every_material(self):
        for segments in (1, 2):
            scene = Scene()
            box = scene.add_box("Box", (1, 1, 1))
            box.mesh.face_material_ids = list("abcdef")
            box.modifiers = [{"type": "bevel", "enabled": True,
                              "parameters": {"width": 0.1, "segments": segments}}]
            modified = box.mesh.evaluated(box.modifiers)
            box.mesh.bevel_all_edges(0.1, segments)
            for mesh in (box.mesh, modified):
                self.assertEqual(list("abcdef"), mesh.face_material_ids[:6])
                self.assertEqual(len(mesh.faces), len(mesh.face_material_ids))
                self.assertNotIn(None, mesh.face_material_ids)

    @unittest.skipUnless(importlib.util.find_spec("manifold3d"), "manifold3d is optional")
    def test_boolean_keeps_the_materials_of_both_objects(self):
        for operation in ("union", "difference", "intersection"):
            for mapped in (False, True):
                with self.subTest(operation=operation, mapped=mapped):
                    scene = Scene()
                    ids = [scene.add_material(Material(name=str(i))).id for i in range(7)]
                    target = scene.add_box("Target", (2, 2, 2))
                    before = {side(target.mesh, face): ids[i] for i, face in enumerate(target.mesh.faces)}
                    target.mesh.face_material_ids = ids[:6]
                    cutter = scene.add_box("Cutter", (1, 1, 1))
                    cutter.position = (1, 1, 1)
                    cutter.material_id = ids[6]
                    if mapped:
                        scene.create_planar_uv_map(target.id, "Map")
                    OperationEngine(scene).execute("boolean_mesh", {
                        "target_id": target.id, "cutter_id": cutter.id, "operation": operation})
                    mesh = scene.objects[target.id].mesh
                    self.assertTrue(closed(mesh))
                    for face, material in zip(mesh.faces, mesh.face_material_ids, strict=True):
                        points = np.array([mesh.vertices[index] for index in face])
                        on_target = any(np.allclose(np.abs(points[:, axis]), 1.0)
                                        and np.ptp(points[:, axis]) < 1e-9 for axis in range(3))
                        self.assertEqual(before[side(mesh, face)] if on_target else ids[6], material)

    @unittest.skipUnless(importlib.util.find_spec("manifold3d"), "manifold3d is optional")
    def test_boolean_keeps_two_materials_on_one_flat_side(self):
        scene = Scene()
        ids = [scene.add_material(Material(name=str(i))).id for i in range(2)]
        target = scene.add_box("Target", (2, 2, 2))
        target.mesh.triangulate_faces([1])
        target.mesh.face_material_ids = [ids[0]] * 6 + [ids[1]]
        wanted = {ids[0]: 22.0, ids[1]: 2.0}
        cutter = scene.add_box("Cutter", (0.5, 0.5, 0.5))
        cutter.position = (0, 0, -1)
        OperationEngine(scene).execute("boolean_mesh", {
            "target_id": target.id, "cutter_id": cutter.id, "operation": "difference"})
        mesh = scene.objects[target.id].mesh
        areas = Counter()
        for face, material in zip(mesh.faces, mesh.face_material_ids, strict=True):
            a, b, c = (np.array(mesh.vertices[index]) for index in face)
            areas[material] += np.linalg.norm(np.cross(b - a, c - a)) / 2
        self.assertAlmostEqual(wanted[ids[1]], areas[ids[1]])
        self.assertAlmostEqual(wanted[ids[0]] - 0.25, areas[ids[0]])

    @unittest.skipUnless(importlib.util.find_spec("manifold3d"), "manifold3d is optional")
    def test_boolean_without_materials_stays_plain(self):
        scene = Scene()
        target = scene.add_box("Target", (2, 2, 2))
        cutter = scene.add_box("Cutter", (1, 1, 3))
        OperationEngine(scene).execute("boolean_mesh", {
            "target_id": target.id, "cutter_id": cutter.id, "operation": "difference"})
        self.assertEqual([], scene.objects[target.id].mesh.face_material_ids)


class LinkingTests(unittest.TestCase):
    def setUp(self):
        self.scene = Scene()
        self.parent = self.scene.add_box("Parent", (1, 1, 1)).id
        self.child = self.scene.add_box("Child", (1, 1, 1)).id
        self.engine = OperationEngine(self.scene)

    def place(self, object_id, position, rotation=(0, 0, 0), scale=(1, 1, 1)):
        obj = self.scene.objects[object_id]
        obj.position, obj.rotation_degrees, obj.scale = position, rotation, scale

    def link(self, parent_id):
        return self.engine.execute("set_parent", {"object_id": self.child, "parent_id": parent_id})

    def world(self):
        return np.array(object_world_matrix(self.scene, self.child))

    def test_the_child_stays_in_place(self):
        for child in (((0, 0, 0),), ((1, 2, 3), (20, -40, 170), (1, 2, 3)),
                      ((1, 2, 3), (15, 90, 30), (1, -2, 3)), ((4, 0, 0), (0, -90, 45), (-1, 1, 1))):
            for parent in (((5, 0, 0),), ((5, 1, 2), (30, 60, 100), (2, 2, 2)),
                           ((5, 1, 2), (10, 90, 0), (-2, 2, 2))):
                with self.subTest(child=child, parent=parent):
                    self.place(self.child, *child)
                    self.place(self.parent, *parent)
                    before = self.world()
                    self.link(self.parent)
                    self.assertEqual(self.parent, self.scene.objects[self.child].parent_id)
                    np.testing.assert_allclose(self.world(), before, atol=1e-9)
                    self.assertTrue(self.link(None).details["shape_kept"])
                    np.testing.assert_allclose(self.world(), before, atol=1e-9)

    def test_an_uneven_parent_is_fine_until_the_child_would_bend(self):
        self.place(self.parent, (5, 0, 0), (0, 0, 30), (3, 1, 1))
        self.place(self.child, (1, 1, 1), (0, 0, 30))
        before = self.world()
        self.link(self.parent)
        np.testing.assert_allclose(self.world(), before, atol=1e-9)
        self.link(None)
        self.place(self.child, (1, 1, 1), (0, 0, 75))
        before = self.scene.to_dict()
        with self.assertRaisesRegex(OperationError, "same scale"):
            self.link(self.parent)
        self.assertEqual(before, self.scene.to_dict())

    def test_a_skewed_child_from_an_old_project_can_still_be_unlinked(self):
        self.place(self.parent, (5, 0, 0), (0, 0, 0), (3, 1, 1))
        self.place(self.child, (1, 1, 1), (0, 0, 45))
        self.scene.set_parent(self.child, self.parent)
        before = self.world()
        self.assertFalse(self.link(None).details["shape_kept"])
        np.testing.assert_allclose(self.world()[:3, 3], before[:3, 3], atol=1e-9)

    def test_undo_and_changing_the_parent(self):
        other = self.scene.add_box("Other", (1, 1, 1)).id
        self.place(other, (0, 9, 0), (0, 0, 45), (2, 2, 2))
        self.place(self.parent, (5, 0, 0))
        start, before = self.scene.to_dict(), self.world()
        self.engine.execute_batch([
            OperationRequest("set_parent", {"object_id": self.child, "parent_id": parent})
            for parent in (self.parent, other)])
        np.testing.assert_allclose(self.world(), before, atol=1e-9)
        self.engine.undo()
        self.assertEqual(start, self.scene.to_dict())


class MirroredExportTests(unittest.TestCase):
    def test_the_outside_stays_outside(self):
        for scale, size in (((1, 1, 1), 1), ((-1, 1, 1), 1), ((-1, -2, 1), 2), ((-1, -1, -1), 1)):
            with self.subTest(scale=scale), tempfile.TemporaryDirectory() as folder:
                scene = Scene()
                box = scene.add_box("Box", (1, 1, 1))
                box.position, box.rotation_degrees, box.scale = (3, 0, 0), (10, 20, 30), scale
                box.mesh.face_smoothing = [1] * 6
                scene.create_planar_uv_map(box.id, "Map")
                obj_path = export_obj(Path(folder) / "box.obj", scene)
                loaded = Scene()
                import_obj(obj_path, loaded)
                mesh = next(iter(loaded.objects.values())).mesh
                self.assertAlmostEqual(size, volume(mesh.vertices, mesh.faces), places=5)
                expected = [face[::-1] if box.mirrored else face
                            for face in box.mesh.uv_maps["Map"]]
                np.testing.assert_allclose(next(iter(mesh.uv_maps.values())), expected, atol=1e-6)

                lines = [line.split() for line in obj_path.read_text().splitlines() if line]
                points = np.array([line[1:] for line in lines if line[0] == "v"], dtype=float)
                normals = np.array([line[1:] for line in lines if line[0] == "vn"], dtype=float)
                for line in (line for line in lines if line[0] == "f"):
                    for corner in line[1:]:
                        spot, _uv, normal = (int(value) - 1 for value in corner.split("/"))
                        self.assertGreater(np.dot(points[spot] - (3, 0, 0), normals[normal]), 0)

                data = export_stl(Path(folder) / "box.stl", scene).read_bytes()
                total = 0.0
                for offset in range(84, len(data), 50):
                    normal, a, b, c = np.array(struct.unpack_from("<12f", data, offset)).reshape(4, 3)
                    total += np.dot(a, np.cross(b, c)) / 6
                    self.assertGreater(np.dot(normal, a - (3, 0, 0)), 0)
                self.assertAlmostEqual(size, total, places=4)


if __name__ == "__main__":
    unittest.main()
