# SPDX-License-Identifier: GPL-2.0-or-later
"""LOD models, physics shapes, land impact, and the files a Viewer takes."""

from collections import Counter
from dataclasses import replace
import math
from pathlib import Path
import re
import tempfile
import threading
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

import nexus_studio  # noqa: F401  (settles the math library first)
import numpy as np

from nexus_studio.collada_export import ColladaExportError
from nexus_studio.operations import OperationEngine, OperationError
from nexus_studio.rigging import Bone, Skeleton, SkinBinding
from nexus_studio.scene import MeshData, Scene
from nexus_studio.simplify import Simplifier, SimplifyError, count_triangles
from nexus_studio.upload_models import (
    DEFAULTS, LEVELS, SUFFIXES, Made, _joined, download_weight, export_versions, land_impact, make, packed_size,
    physics_shape, remarks, version_scene, wrapped,
)
from nexus_studio.uv_unwrap import Cancelled, unwrap
from tests.standalone.test_cuts import HAS_QT
from tests.standalone.test_poly_tools import grid


def _made(operation, **values):
    engine = OperationEngine(Scene())
    item = engine.execute(operation, {"name": "Thing", **values}).created_object_ids[0]
    return engine, item


def _volume(mesh):
    points = np.array(mesh.vertices)
    total = 0.0
    for face in mesh.faces:
        for index in range(1, len(face) - 1):
            total += float(points[face[0]] @ np.cross(points[face[index]], points[face[index + 1]])) / 6.0
    return total


def _edges(mesh):
    return Counter(Counter((min(pair), max(pair)) for face in mesh.faces for pair in zip(face, face[1:] + face[:1])).values())


def _box_of(points):
    points = np.array(points)
    return np.concatenate((points.min(axis=0), points.max(axis=0)))


class SimplifyTests(unittest.TestCase):
    def test_closed_models_stay_closed_and_keep_their_form_and_size(self):
        for operation, values in (("create_sphere", {"radius": 1.0, "segments": 32, "rings": 16}),
                                  ("create_torus", {"major_radius": 1.0, "minor_radius": 0.35})):
            engine, item = _made(operation, **values)
            for mapped in (False, True):
                mesh = engine.scene.objects[item].mesh
                if mapped:
                    mesh = replace(mesh, uv_maps={"UV": unwrap(mesh, automatic=True)[0]}, active_uv_map="UV")
                simple = Simplifier(mesh)
                full, size = simple.count, _volume(mesh)
                for share, least in ((0.5, 0.98), (0.25, 0.92)):
                    simple.reduce(int(full * share), 0.05, 0.05)
                    found, origins = simple.result()
                    found.validate()
                    self.assertLessEqual(len(found.faces), full * share + 1)
                    self.assertGreater(len(found.faces), full * share * 0.95)
                    self.assertEqual({2}, set(_edges(found)))
                    self.assertGreater(_volume(found), least * size)
                    np.testing.assert_allclose(_box_of(found.vertices), _box_of(mesh.vertices))
                    self.assertEqual([mesh.vertices[index] for index in origins], found.vertices)
                    if mapped:  # every corner is one the full model has at that very spot
                        known = {(tuple(np.round(mesh.vertices[index], 6)), tuple(np.round(spot, 6)))
                                 for face, spots in zip(mesh.faces, mesh.uv_maps["UV"]) for index, spot in zip(face, spots)}
                        used = {(tuple(np.round(found.vertices[index], 6)), tuple(np.round(spot, 6)))
                                for face, spots in zip(found.faces, found.uv_maps["UV"]) for index, spot in zip(face, spots)}
                        self.assertLessEqual(used, known)

    def test_flat_ground_keeps_its_outline_and_no_texture_flips(self):
        mesh = replace(grid(12), face_material_ids=[])
        simple = Simplifier(mesh)
        simple.reduce(2, bend=0.01)
        found, _origins = simple.result()
        self.assertLess(len(found.faces), 40)
        for spots in ([[found.vertices[index][:2] for index in face] for face in found.faces], found.uv_maps["Map"]):
            corners = np.array(spots)
            one, two = corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]
            area = (one[:, 0] * two[:, 1] - one[:, 1] * two[:, 0]) / 2.0
            self.assertTrue((area > 0).all())
            self.assertAlmostEqual(144.0, area.sum(), places=6)

    def test_a_box_keeps_its_corners_and_no_material_vanishes(self):
        engine, item = _made("create_box", dimensions=(1, 2, 3))
        mesh = engine.scene.objects[item].mesh
        simple = Simplifier(mesh)
        simple.reduce(1, 0.5, 0.1)
        self.assertEqual(12, simple.count)
        engine, item = _made("create_sphere", radius=1.0, segments=32, rings=16)
        mesh = engine.scene.objects[item].mesh
        names = ["a"] * len(mesh.faces)
        names[40], names[200], names[201] = "b", "c", "c"
        simple = Simplifier(replace(mesh, face_material_ids=names))
        simple.reduce(1, 1.0, 1.0)
        found = simple.result()[0]
        self.assertEqual({"a", "b", "c"}, set(found.face_material_ids))
        self.assertLess(len(found.faces), 120)

    def test_points_stored_twice_and_odd_polygons(self):
        engine, item = _made("create_sphere", radius=1.0, segments=24, rings=12)
        mesh = engine.scene.objects[item].mesh
        loose = MeshData([mesh.vertices[index] for face in mesh.faces for index in face], [], {}, None)
        at = 0
        for face in mesh.faces:
            loose.faces.append(tuple(range(at, at + len(face))))
            at += len(face)
        simple = Simplifier(loose)
        simple.reduce(simple.count // 4)
        self.assertEqual({2}, set(_edges(simple.result()[0])))
        # Three walls on one edge, a neighbor that is inside out, and the same triangle twice.
        points = [(0, 0, 0), (0, 0, 1), (1, 0, 0), (-1, 0, 0), (0, 1, 0), (2, 0, 1)]
        odd = MeshData([tuple(map(float, point)) for point in points],
                       [(0, 1, 2), (0, 1, 3), (0, 1, 4), (1, 2, 5), (0, 1, 2)])
        simple = Simplifier(odd)
        self.assertEqual(4, simple.count)
        simple.reduce(1, 1.0, 1.0)
        simple.result()[0].validate()
        for wrong in (MeshData([], []), MeshData([(0.0, 0.0, 0.0)] * 3, [(0, 1, 2)])):
            with self.assertRaises(SimplifyError):
                Simplifier(wrong)

    def test_small_loose_pieces_go_only_when_allowed(self):
        big, small = (_made("create_box", dimensions=(size,) * 3) for size in (2.0, 0.05))
        mesh = _joined([big[0].scene.objects[big[1]].mesh, small[0].scene.objects[small[1]].mesh])
        for allowed, left in ((0.0, 24), (0.01, 24), (0.1, 12)):
            simple = Simplifier(mesh)
            simple.reduce(12, allowed, 0.001)
            self.assertEqual(left, simple.count)

    def test_it_can_be_cancelled(self):
        engine, item = _made("create_sphere", radius=1.0, segments=32, rings=16)
        simple = Simplifier(engine.scene.objects[item].mesh, cancelled=lambda: True)
        with self.assertRaises(Cancelled):
            simple.reduce(10)


class UploadTests(unittest.TestCase):
    def test_versions_get_simpler_and_follow_a_turned_stretched_and_flipped_object(self):
        engine, item = _made("create_torus", major_radius=1.0, minor_radius=0.35)
        obj = engine.scene.objects[item]
        obj.position, obj.rotation_degrees, obj.scale = (3.0, 1.0, 2.0), (20.0, 30.0, 40.0), (-1.0, 2.0, 0.5)
        for kind in ("hull", "box", "pieces", "surface"):
            made = make(engine.scene, item, {**DEFAULTS, "physics": kind})
            counts = [made.triangles(level) for level in ("high", *LEVELS)]
            self.assertEqual(sorted(counts, reverse=True), counts)
            self.assertEqual(count_triangles(obj.mesh), counts[0])
            self.assertLess(counts[3], 0.12 * counts[0])
            from nexus_studio.viewport_render import object_world_matrix
            world = np.array(object_world_matrix(engine.scene, item))
            boxes = [_box_of(np.array(made.meshes[level].vertices) @ world[:3, :3].T + world[:3, 3])
                     for level in ("high", *LEVELS, "physics")]
            for box in boxes[1:]:  # a viewer would stretch it otherwise
                np.testing.assert_allclose(boxes[0], box, atol=1e-6)
            self.assertGreater(_volume(made.meshes["physics"]), 0.0)  # not inside out, also when flipped
            self.assertEqual({2}, set(_edges(made.meshes["physics"])))

    def test_physics_shapes(self):
        parts = [_made("create_box", dimensions=(1.0, 1.0, 1.0)) for _part in range(2)]
        meshes = [engine.scene.objects[item].mesh for engine, item in parts]
        meshes[1] = replace(meshes[1], vertices=[(x + 3.0, y, z) for x, y, z in meshes[1].vertices])
        mesh = _joined(meshes)
        points = np.array(mesh.vertices)
        volume = {kind: _volume(physics_shape(kind, mesh, points)) for kind in ("hull", "box", "pieces", "surface")}
        for kind, wanted in (("hull", 4.0), ("box", 4.0), ("pieces", 2.0), ("surface", 2.0)):
            self.assertAlmostEqual(wanted, volume[kind], places=5, msg=kind)
        engine, item = _made("create_sphere", radius=1.0, segments=48, rings=24)
        ball = np.array(engine.scene.objects[item].mesh.vertices)
        hull = wrapped(ball)
        self.assertLessEqual(len(hull.vertices), 32)
        self.assertGreater(_volume(hull), 3.0)
        flat = wrapped(np.array([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)], dtype=float))
        self.assertAlmostEqual(0.01, _volume(flat), places=6)
        turns = np.linspace(0, 2 * math.pi, 24, endpoint=False)
        disc = wrapped(np.column_stack((np.cos(turns), np.sin(turns), np.zeros(24))), 64)
        self.assertAlmostEqual(0.01 * 12 * math.sin(math.pi / 12), _volume(disc), places=6)  # round, not a square
        self.assertGreater(_volume(wrapped(np.array([(0, 0, 0), (1, 0, 0), (2, 0, 0)], dtype=float))), 0.0)

    def test_land_impact_follows_the_viewer(self):
        # Worked out by hand from getRadiusWeightedTris: radius 1 m gives rings of 54.54, 818.12, 2617.99 and the rest.
        sizes = {"high": 384 + 16 * 1000, "medium": 384 + 16 * 500, "low": 384 + 16 * 250, "lowest": 384 + 16 * 100}
        rings = [math.pi * (1 / 0.24) ** 2, math.pi * (1 / 0.06) ** 2, math.pi * (1 / 0.03) ** 2]
        rings = [rings[0], rings[1] - rings[0], rings[2] - rings[1], 102_944.0 - rings[2]]
        wanted = sum(a * b for a, b in zip(rings, (1000, 500, 250, 100))) / 102_944.0 * 0.06
        self.assertAlmostEqual(wanted, download_weight(sizes, 1.0), places=9)
        self.assertAlmostEqual(1 * 0.06, download_weight(dict.fromkeys(sizes, 10), 1.0), places=9)  # nothing is free
        self.assertGreater(download_weight(sizes, 30.0), download_weight(sizes, 3.0))
        self.assertAlmostEqual(60.0, download_weight(sizes, 500.0), delta=0.5)  # always seen in full
        item = Made({}, size=(2 / math.sqrt(3),) * 3, bytes=sizes, hull_points=8)
        cost = land_impact([item, item, item])
        self.assertEqual((3, 1.5), (cost["opensim"], cost["server"]))
        self.assertAlmostEqual(3 * 0.36, cost["physics"])
        self.assertAlmostEqual(3 * wanted, cost["download"])
        self.assertEqual(round(3 * wanted), cost["weighted"])
        self.assertEqual(1, land_impact([replace(item, bytes=dict.fromkeys(sizes, 10))])["weighted"])

    def test_packed_size_grows_with_the_model(self):
        engine, item = _made("create_sphere", radius=1.0, segments=32, rings=16)
        mesh, world = engine.scene.objects[item].mesh, np.eye(4)
        flat = packed_size(replace(mesh, face_smoothing=[]), world)
        round_ = packed_size(replace(mesh, face_smoothing=[1] * len(mesh.faces)), world)
        self.assertLess(round_, flat)  # smooth corners are shared
        self.assertGreater(packed_size(mesh, world, [{"a": 0.5, "b": 0.5}] * len(mesh.vertices)), round_)
        made = make(engine.scene, item)
        sizes = [made.bytes[level] for level in ("high", *LEVELS)]
        self.assertEqual(sorted(sizes, reverse=True), sizes)

    def test_settings_are_kept_undone_and_checked(self):
        engine, item = _made("create_box", dimensions=(1, 1, 1))
        engine.execute("set_upload_models", {"object_ids": [item], "settings": dict(DEFAULTS)})
        self.assertEqual(DEFAULTS, engine.scene.objects[item].upload)
        self.assertEqual(DEFAULTS, Scene.from_dict(engine.scene.to_dict()).objects[item].upload)
        engine.undo()
        self.assertIsNone(engine.scene.objects[item].upload)
        self.assertNotIn("upload", engine.scene.objects[item].to_dict())
        for wrong in ({}, {**DEFAULTS, "low": 0}, {**DEFAULTS, "low": 101}, {**DEFAULTS, "low": "9"},
                      {**DEFAULTS, "low": float("nan")}, {**DEFAULTS, "physics": "ball"}):
            with self.assertRaises(OperationError):
                engine.execute("set_upload_models", {"object_ids": [item], "settings": wrong})
        with self.assertRaises(OperationError):
            engine.execute("set_upload_models", {"object_ids": [], "settings": None})

    def test_remarks(self):
        engine, item = _made("create_box", dimensions=(100, 1, 1))
        self.assertIn("64 m", remarks(make(engine.scene, item))[0])
        mesh = engine.scene.objects[item].mesh
        many = Made({"high": replace(grid(3), face_material_ids=list("abcdefghi"))}, size=(1.0, 1.0, 0.0))
        self.assertIn("9 materials", remarks(many)[0])
        self.assertEqual([], remarks(Made({"high": mesh}, size=(1.0, 1.0, 1.0))))


_NS = {"c": "http://www.collada.org/2005/11/COLLADASchema"}


class FileTests(unittest.TestCase):
    def _export(self, scene, items, **options):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        target = Path(folder.name) / "Chair.v2.dae"
        written = export_versions(target, scene, tuple(items), **options)
        return target, {path.name: ET.parse(path).getroot() for path in written}

    @staticmethod
    def _symbols(root):
        return [[part.get("material") for part in mesh.findall("c:polylist", _NS)]
                for mesh in root.findall(".//c:geometry/c:mesh", _NS)]

    def test_names_materials_and_order_match_in_every_file(self):
        engine, item = _made("create_sphere", radius=1.0, segments=32, rings=16)
        ids = [f"{digit * 8}-1111-4111-8111-111111111111" for digit in "123"]
        for name, material_id in zip("ABC", ids):
            engine.execute("create_material", {"name": name, "material_id": material_id, "diffuse_color": (1.0, 0.0, 0.0, 1.0)})
        mesh = engine.scene.objects[item].mesh
        # The first material has few polygons, so in a simpler model another one may come first.
        names = [ids[0] if index == 0 or index > 500 else ids[1 + index % 2] for index in range(len(mesh.faces))]
        engine.scene.objects[item].mesh = replace(mesh, face_material_ids=names)
        other = engine.execute("create_box", {"name": "Seat", "dimensions": (1, 1, 1)}).created_object_ids[0]
        from nexus_studio.collada_export import export_collada
        target, files = self._export(engine.scene, (item, other))
        full = ET.parse(export_collada(target, engine.scene, (item, other))).getroot()
        self.assertEqual({f"Chair.v2{suffix}.dae" for suffix in SUFFIXES.values()}, set(files))
        wanted = self._symbols(full)
        self.assertEqual(3, len(wanted[0]))
        for name, root in files.items():
            self.assertEqual([node.get("name") for node in full.findall(".//c:visual_scene/c:node", _NS)],
                             [node.get("name") for node in root.findall(".//c:visual_scene/c:node", _NS)])
            if "_PHYS" not in name:
                self.assertEqual(wanted, self._symbols(root), name)
        # Read back by Nexus itself.
        from nexus_studio.universal_import import import_asset
        counts = []
        for suffix in ("_LOD2", "_LOD1", "_LOD0"):
            scene = Scene()
            import_asset(str(target.with_name(f"Chair.v2{suffix}.dae")), scene)
            counts.append(sum(len(obj.mesh.faces) for obj in scene.objects.values()))
        self.assertEqual(sorted(counts, reverse=True), counts)

    def _rigged(self):
        engine, item = _made("create_cylinder", radius=0.2, depth=1.0)
        scene, obj = engine.scene, engine.scene.objects[item]
        bones = [Bone("11111111-1111-4111-8111-111111111111", "mPelvis", None, (0.0, 0.0, -0.5), (0.0, 0.0, 0.0)),
                 Bone("22222222-2222-4222-8222-222222222222", "mTorso", "11111111-1111-4111-8111-111111111111",
                      (0.0, 0.0, 0.0), (0.0, 0.0, 0.3)),
                 Bone("33333333-3333-4333-8333-333333333333", "mChest", "22222222-2222-4222-8222-222222222222",
                      (0.0, 0.0, 0.3), (0.0, 0.0, 0.5))]
        rig = Skeleton("44444444-4444-4444-8444-444444444444", "Rig", item, bones)
        rig.profile_id = "custom"
        scene.skeletons[rig.id] = rig
        weights = [{bones[0].id: 1.0} for _point in obj.mesh.vertices]
        weights[5] = {bones[1].id: 0.75, bones[2].id: 0.25}  # one point only: a simpler model may lose it
        obj.skin_binding = SkinBinding(rig.id, list(obj.mesh.vertices), weights)
        scene.validate()
        return scene, item

    def test_rigged_models_keep_the_same_bones_in_every_file(self):
        scene, item = self._rigged()
        _target, files = self._export(scene, (item,), target_profile="opensim_custom")
        for name, root in files.items():
            joints = root.findall(".//c:controller//c:Name_array", _NS)
            if "_PHYS" in name:
                self.assertEqual([], joints)
                continue
            self.assertEqual(["mPelvis mTorso mChest"], [found.text for found in joints], name)
            count = int(root.find(".//c:vertex_weights", _NS).get("count"))
            self.assertEqual(count, int(root.find(".//c:float_array", _NS).get("count")) // 3)
        scene.objects[item].skin_binding.controller_bind_globals = {}
        with self.assertRaisesRegex(SimplifyError, "skeleton of the file"):
            make(scene, item)

    def test_a_line_model_a_modifier_and_a_cancel(self):
        engine, item = _made("create_box", dimensions=(1, 1, 1))
        engine.scene.objects[item].modifiers = [{"id": "55555555-5555-4555-8555-555555555555", "name": "Smooth", "type": "subdivision",
                                                 "enabled": True, "parameters": {"levels": 3}}]
        made = make(engine.scene, item)
        self.assertEqual(768, made.triangles("high"))
        shown = version_scene(engine.scene, {item: made}, "low")
        shown.validate()
        self.assertEqual(([], made.meshes["low"]), (shown.objects[item].modifiers, shown.objects[item].mesh))
        stop = threading.Event()
        stop.set()
        with self.assertRaises((Cancelled, ColladaExportError)):
            self._export(engine.scene, (item,), cancel_event=stop)


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class WindowTests(unittest.TestCase):
    if HAS_QT:
        from tests.standalone import test_part_editing as _source
        from tests.standalone.test_uv_unwrap import WindowTests as _uv
        _tests = _source.PartEditingWindowTests
        setUpClass = classmethod(_tests.setUpClass.__func__)
        setUp, tearDown, _wait = _tests.setUp, _tests.tearDown, _uv._wait

    def _ball(self):
        self.window._run("create_sphere", {"name": "Ball", "radius": 1.0, "segments": 32, "rings": 16})
        return self.window.scene.active_object_id

    def _faces(self, item):
        return len(self.window._drawn_scene().objects[item].mesh.faces)

    def test_one_click_shows_numbers_and_the_simpler_models(self):
        window, item = self.window, self._ball()
        panel, tools = window.lod_tools.panel, window.lod_tools
        window.command_tabs.setCurrentWidget(window.utilities_scroll)
        full = len(window.scene.objects[item].mesh.faces)
        self.assertIn("Not made yet", panel.note.text())
        panel.make.click()
        self._wait()
        self.assertEqual([], self.errors)
        self.assertEqual(DEFAULTS, window.scene.objects[item].upload)
        self.assertIn("OpenSim: 1", panel.note.text())
        made = tools.made(item)
        self.assertEqual(f"{made.triangles('low'):,}", panel.counts["low"].text())
        self.assertEqual(full, self._faces(item))
        for level in ("medium", "lowest", "physics"):
            panel.level.setCurrentIndex(panel.level.findData(level))
            self.assertEqual(made.triangles(level), self._faces(item))
            window._gpu_geometry_for(self.canvas.state)
            self.canvas.grab()
        self.assertEqual(full, len(window.scene.objects[item].mesh.faces))  # the model itself did not change
        window.command_tabs.setCurrentWidget(window.modify_scroll)
        self.assertEqual(full, self._faces(item))
        window.command_tabs.setCurrentWidget(window.utilities_scroll)
        window._run("move_object_world", {"object_id": item, "delta": (5.0, 0.0, 0.0)})
        self.assertEqual(5.0, window.scene.objects[item].position[0])
        self.assertIsNotNone(tools.made(item))  # moving it changes nothing
        window._run("scale_object", {"object_id": item, "factors": (3.0, 1.0, 1.0)})
        self.assertIsNone(tools.made(item))
        self.assertEqual(full, self._faces(item))
        self.assertIn("Click Make", panel.note.text())
        window.undo()
        self.assertIsNotNone(tools.made(item))
        panel.shares["low"].setValue(20.0)
        self.assertIn("changed the settings", panel.note.text())
        panel.drop.click()
        self.assertIsNone(window.scene.objects[item].upload)
        self.assertEqual([], self.errors)

    def _exported(self, button, answer=None):
        from PySide6.QtWidgets import QApplication, QMessageBox
        import time
        window, target = self.window, Path(self.directory.name) / "Ball.dae"
        with patch("nexus_studio.qt_app.QFileDialog.getSaveFileName", return_value=(str(target), "")), \
                patch("nexus_studio.qt_app.QMessageBox.question",
                      return_value=answer or QMessageBox.StandardButton.Yes) as asked:
            button()
        end = time.time() + 60
        while window._export_worker is not None and time.time() < end:
            QApplication.processEvents()
            time.sleep(0.005)
        return {path.name for path in target.parent.glob("*.dae")}, asked.call_count

    def test_export_writes_all_five_files(self):
        from PySide6.QtWidgets import QMessageBox
        window, item = self.window, self._ball()
        window._export_worker = None
        plain, asked = self._exported(lambda: window.export_model("dae"))
        self.assertEqual(({"Ball.dae"}, 0), (plain, asked))
        five = {"Ball.dae", *(f"Ball{suffix}.dae" for suffix in SUFFIXES.values())}
        self.assertEqual((five, 0), self._exported(window.lod_tools.panel.send.click))
        self.assertIn("LOD and physics files", window.statusBar().currentMessage())
        for path in Path(self.directory.name).glob("Ball_*.dae"):
            path.write_text("old")
        self.assertEqual((five, 1), self._exported(window.lod_tools.panel.send.click, QMessageBox.StandardButton.Cancel))
        self.assertEqual("old", (Path(self.directory.name) / "Ball_LOD0.dae").read_text())
        window._run("set_upload_models", {"object_ids": [item], "settings": dict(DEFAULTS)})
        self.assertEqual((five, 1), self._exported(lambda: window.export_model("dae")))
        self.assertTrue(re.match("<.xml", (Path(self.directory.name) / "Ball_LOD0.dae").read_text(encoding="utf-8")))
        self.assertEqual([], self.errors)


if __name__ == "__main__":
    unittest.main()
