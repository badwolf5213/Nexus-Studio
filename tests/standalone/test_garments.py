# SPDX-License-Identifier: GPL-2.0-or-later
"""Garment choices for ready-made weights and body-aware cloth."""
from __future__ import annotations

import importlib.util
import math
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from nexus_studio import ready_made_weights as weights
from nexus_studio.collada_export import export_collada
from nexus_studio.garment_cloth import fit_garment_to_body
from nexus_studio.garments import GARMENTS
from nexus_studio.operations import OperationEngine
from nexus_studio.scene import MeshData, Scene, SceneError
from nexus_studio.task_control import TaskCancelled

NAMES = ["Shirt", "Bra", "Underwear", "Boxers", "Socks", "Shorts", "Pants", "Skirt"]


def surface(body="ruth2", low=-9.0, high=9.0, reach=0.25, offset=0.02):
    """Cut a loose garment out of the reference body and hold it away from the skin."""
    reference = weights._reference(body, "flat")
    points = reference["vertices"]
    inside = (points[:, 2] > low) & (points[:, 2] < high) & (np.abs(points[:, 1]) < reach)
    faces = reference["triangles"][inside[reference["triangles"]].all(axis=1)]
    _, place = np.unique(np.round(points / 1e-5).astype(int), axis=0, return_inverse=True)
    place = place.reshape(-1)
    normals = np.zeros((place.max() + 1, 3))
    for corner in range(3):
        np.add.at(normals, place[reference["triangles"][:, corner]], reference["normals"])
    normals /= np.linalg.norm(normals, axis=1, keepdims=True)
    kept, faces = np.unique(faces, return_inverse=True)
    return MeshData([tuple(point) for point in (points + normals[place] * offset)[kept].tolist()],
                    [tuple(face) for face in faces.reshape(-1, 3).tolist()])


def skirt(top=1.12, bottom=0.62, waist=0.19, hem=0.36, around=36, down=12):
    points = []
    for row in range(down + 1):
        radius, height = waist + (hem - waist) * row / down, top + (bottom - top) * row / down
        points += [(radius * math.cos(2 * math.pi * k / around), radius * math.sin(2 * math.pi * k / around), height)
                   for k in range(around)]
    faces = [((row + 1) * around + k, (row + 1) * around + (k + 1) % around,
              row * around + (k + 1) % around, row * around + k) for row in range(down) for k in range(around)]
    return MeshData(points, faces)


def gap_to_body(points, body="ruth2"):
    return weights._match(np.array(points), weights._reference(body, "flat"))[2]


class GarmentCase(unittest.TestCase):
    def setUp(self):
        self.scene = Scene()
        self.engine = OperationEngine(self.scene)

    def add(self, mesh, name="Garment"):
        self.scene.add_mesh(name, mesh)
        return next(item for item in self.scene.objects.values() if item.name == name)


class GarmentWeightTests(GarmentCase):
    def rows(self, mesh, garment, body="ruth2"):
        preview = weights.preview_ready_made_weights(
            self.scene, self.add(mesh).id, body, "clothing", garment=garment)
        for row in preview.vertex_weights:
            self.assertTrue(1 <= len(row) <= 4)
            self.assertAlmostEqual(1.0, sum(row.values()), places=6)
            self.assertLessEqual(set(row), GARMENTS[garment].joints)
        return preview, preview.vertex_weights

    def test_the_list_holds_every_garment(self):
        self.assertEqual(NAMES, [garment.label for garment in GARMENTS.values()])

    def test_each_leg_garment_follows_its_own_leg(self):
        for garment, low, high in (("socks", -1, 0.35), ("pants", 0.1, 1.1), ("shorts", 0.62, 1.1),
                                   ("boxers", 0.7, 1.1), ("underwear", 0.84, 1.08)):
            with self.subTest(garment=garment):
                self.setUp()
                mesh = surface(low=low, high=high)
                _preview, rows = self.rows(mesh, garment)
                for point, row in zip(mesh.vertices, rows):
                    if abs(point[1]) > 0.016:
                        other = ("R_", "Right") if point[1] > 0 else ("L_", "Left")
                        self.assertFalse([name for name in row if name.startswith(other[0]) or name.endswith(other[1])])

    def test_a_shirt_and_bra_leave_out_hands_and_legs(self):
        self.rows(surface(low=0.98, high=1.6, reach=0.62), "shirt")
        self.setUp()
        self.rows(surface(low=1.27, high=1.44, reach=0.2), "bra")

    def test_a_skirt_hangs_smoothly_across_both_legs(self):
        mesh = skirt()
        preview, rows = self.rows(mesh, "skirt")
        front = [row for point, row in zip(mesh.vertices, rows) if point[2] < 0.75 and abs(point[1]) < 1e-6]
        self.assertTrue(front)
        for row in front:
            self.assertAlmostEqual(row["L_UPPER_LEG"], row["R_UPPER_LEG"], places=6)
        dense = np.zeros((len(rows), 2))
        for index, row in enumerate(rows):
            dense[index] = row.get("L_UPPER_LEG", 0.0), row.get("R_UPPER_LEG", 0.0)
        hem = np.arange(len(rows) - 36, len(rows))
        self.assertLess(np.abs(dense[hem] - dense[np.roll(hem, 1)]).max(), 0.45)
        self.assertGreater(rows[int(hem[9])]["L_UPPER_LEG"], 0.45)  # the far left of the hem
        self.assertTrue(preview.test_pose_vertices)

    def test_the_wrong_garment_is_pointed_out(self):
        shirt = self.add(surface(low=1.1, high=1.55))
        with self.assertRaisesRegex(SceneError, "not where Socks would sit on Ruth2"):
            weights.preview_ready_made_weights(self.scene, shirt.id, "ruth2", "clothing", garment="socks")
        with self.assertRaisesRegex(SceneError, "from the list"):
            weights.preview_ready_made_weights(self.scene, shirt.id, "ruth2", "clothing", garment="hat")
        with self.assertRaisesRegex(SceneError, "only be chosen for clothing"):
            weights.preview_ready_made_weights(self.scene, shirt.id, "ruth2", "avatar", garment="shirt")

    def test_apply_needs_the_same_garment_and_exports(self):
        preview, rows = self.rows(skirt(), "skirt", "roth2")
        request = {"target_id": preview.target_id, "body": "roth2", "mode": "clothing", "feet": "flat",
                   "skeleton_id": None, "expected_fingerprint": preview.fingerprint,
                   "vertex_weights": list(rows)}
        with self.assertRaisesRegex(Exception, "changed after this preview"):
            self.engine.execute("apply_ready_made_weights", {**request, "garment": "pants"})
        self.engine.execute("apply_ready_made_weights", {**request, "garment": "skirt"})
        saved = self.scene.objects[preview.target_id].source_metadata["ready_made_weights"]
        self.assertEqual("skirt", saved["garment"])
        with tempfile.TemporaryDirectory() as folder:
            self.assertTrue(export_collada(Path(folder) / "skirt.dae", self.scene, target_profile="sl_fitted").exists())


class GarmentClothTests(GarmentCase):
    def fit(self, mesh, garment, body="ruth2"):
        obj = self.add(mesh)
        before = self.scene.to_dict()
        result = fit_garment_to_body(self.scene, obj.id, garment, body)
        self.assertEqual(before, self.scene.to_dict())
        self.assertEqual(0, result.points_inside)
        return obj, result, np.array(mesh.vertices), np.array(result.vertices)

    def test_snug_garments_hug_the_body(self):
        for garment, low, high, reach in (("bra", 1.27, 1.44, 0.2), ("underwear", 0.84, 1.08, 0.25)):
            with self.subTest(garment=garment):
                self.setUp()
                _obj, _result, before, after = self.fit(surface(low=low, high=high, reach=reach), garment)
                self.assertGreater(np.median(gap_to_body(before)), 0.015)
                self.assertLess(np.median(gap_to_body(after)), 0.004)
                self.assertLess(np.quantile(gap_to_body(after), 0.95), 0.012)

    def test_a_sock_hugs_the_leg_and_keeps_its_toe_shape(self):
        mesh = surface(low=-1, high=0.3, offset=0.012)
        _obj, _result, before, after = self.fit(mesh, "socks")
        leg, toes = before[:, 2] > 0.15, before[:, 0] > 0.17
        self.assertLess(np.median(gap_to_body(after[leg])), 0.004)
        self.assertLess(np.median(np.linalg.norm(after[toes] - before[toes], axis=1)), 0.004)

    def test_a_skirt_is_held_at_the_waist_and_hangs(self):
        for body in weights.BODIES:
            with self.subTest(body=body):
                self.setUp()
                obj, _result, before, after = self.fit(skirt(), "skirt", body)
                self.assertLess(np.median(gap_to_body(after[:36], body)), 0.006)  # the waistband
                self.assertLess(np.abs(after[:36, 2] - before[:36, 2]).max(), 0.05)
                hem = slice(-36, None)
                self.assertLess(after[hem, 2].mean(), before[hem, 2].mean() - 0.01)
                self.assertGreater(after[hem, 2].min(), before[hem, 2].min() - 0.12)
                self.assertGreater(np.median(gap_to_body(after[hem], body)), 0.02)  # hangs free of the legs
                edges = np.array(sorted(obj.mesh.edges))
                stretch = (np.linalg.norm(after[edges[:, 0]] - after[edges[:, 1]], axis=1)
                           / np.linalg.norm(before[edges[:, 0]] - before[edges[:, 1]], axis=1))
                self.assertLess(np.quantile(stretch, 0.99), 1.2)

    def test_shorts_and_boxers_hang_from_the_waist(self):
        for garment, low in (("shorts", 0.66), ("boxers", 0.72)):
            with self.subTest(garment=garment):
                self.setUp()
                _obj, _result, before, after = self.fit(surface(low=low, high=1.1, offset=0.03), garment)
                top = before[:, 2] > before[:, 2].max() - 0.02
                self.assertLess(np.median(gap_to_body(after[top])), 0.006)
                self.assertGreater(np.median(gap_to_body(after[before[:, 2] < low + 0.05])), 0.006)
                self.assertGreater(after[:, 2].min(), before[:, 2].min() - 0.08)

    def test_a_shirt_rests_on_the_shoulders(self):
        _obj, _result, before, after = self.fit(surface(low=1.05, high=1.6, reach=0.36), "shirt")
        self.assertLess(np.linalg.norm(after - before, axis=1).max(), 0.15)
        self.assertGreater(after[:, 2].max(), before[:, 2].max() - 0.04)
        self.assertGreater(after[:, 2].min(), before[:, 2].min() - 0.1)

    def test_a_two_sided_garment_keeps_its_thickness(self):
        outer = surface(low=0.84, high=1.08, offset=0.021)
        inner = surface(low=0.84, high=1.08, offset=0.015)
        count = len(outer.vertices)
        mesh = MeshData(outer.vertices + inner.vertices,
                        outer.faces + [tuple(count + item for item in reversed(face)) for face in inner.faces])
        _obj, _result, _before, after = self.fit(mesh, "underwear")
        thickness = np.linalg.norm(after[:count] - after[count:], axis=1)
        self.assertGreater(np.median(thickness), 0.004)
        self.assertLess(np.median(thickness), 0.009)

    def test_a_moved_weighted_garment_applies_as_one_undoable_step(self):
        mesh = skirt()
        mesh.vertices = [(y / 0.5, -x / 0.5, (z - 3.0) / 0.5) for x, y, z in mesh.vertices]
        obj = self.add(mesh)
        obj.position, obj.rotation_degrees, obj.scale = (0.0, 0.0, 3.0), (0.0, 0.0, 90.0), (0.5, 0.5, 0.5)
        preview = weights.preview_ready_made_weights(self.scene, obj.id, "ruth2", "clothing", garment="skirt")
        self.engine.execute("apply_ready_made_weights", {
            "target_id": obj.id, "body": "ruth2", "mode": "clothing", "feet": "flat", "garment": "skirt",
            "skeleton_id": None, "expected_fingerprint": preview.fingerprint,
            "vertex_weights": list(preview.vertex_weights)})
        before = self.scene.to_dict()
        result = fit_garment_to_body(self.scene, obj.id, "skirt", "ruth2")
        self.engine.execute("apply_clothing_fit_geometry", {
            "object_id": obj.id, "vertex_indices": list(range(len(result.vertices))),
            "positions": [list(point) for point in result.vertices], "expected_fingerprint": result.fingerprint})
        fitted = self.scene.objects[obj.id]
        self.assertEqual(fitted.mesh.vertices, fitted.skin_binding.rest_vertices)
        world = np.array([(-y * 0.5, x * 0.5, z * 0.5 + 3.0) for x, y, z in fitted.mesh.vertices])
        self.assertLess(np.median(gap_to_body(world[:36])), 0.006)
        self.assertTrue(self.engine.undo())
        self.assertEqual(before, self.scene.to_dict())

    def test_clear_messages_and_cancelling(self):
        obj = self.add(skirt())
        with self.assertRaisesRegex(SceneError, "not where Bra would sit"):
            fit_garment_to_body(self.scene, obj.id, "bra", "ruth2")
        obj.position = (0.0, 0.0, 4.0)
        with self.assertRaisesRegex(SceneError, "not where Ruth2 stands"):
            fit_garment_to_body(self.scene, obj.id, "skirt", "ruth2")
        obj.position = (0.0, 0.0, 0.0)
        cancelled = threading.Event()
        cancelled.set()
        with self.assertRaises(TaskCancelled):
            fit_garment_to_body(self.scene, obj.id, "skirt", "ruth2", cancel_event=cancelled)


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "standalone Qt dependencies are not installed")
class GarmentPanelTests(unittest.TestCase):
    def setUp(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QApplication
        from nexus_studio.qt_app import NexusMainWindow

        self.app = QApplication.instance() or QApplication([])
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        settings = QSettings(os.path.join(self.folder.name, "garment.ini"), QSettings.Format.IniFormat)
        with patch("nexus_studio.qt_app.QSettings", return_value=settings):
            self.window = NexusMainWindow()
        self.window._confirm_discard = lambda: True
        self.addCleanup(self.window.close)
        self.cloth, self.weights = self.window.garment_cloth, self.window.ready_made_weights

    def finish(self, panel):
        deadline = time.monotonic() + 60
        while panel._worker is not None and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.005)
        self.assertIsNone(panel._worker)

    def test_both_lists_match_and_fitting_then_weighting_works(self):
        for combo in (self.cloth.garment, self.weights.garment):
            self.assertEqual(NAMES, [combo.itemText(index) for index in range(1, combo.count())])
        self.cloth.fit_button.click()
        self.assertIn("Choose which garment", self.cloth.report.text())
        self.cloth.garment.setCurrentIndex(self.cloth.garment.findData("skirt"))
        self.assertEqual("skirt", self.weights.garment.currentData())
        self.assertIn("hangs around both legs", self.cloth.report.text())
        self.cloth.fit_button.click()
        self.assertIn("Select the garment", self.cloth.report.text())

        self.window.scene.add_mesh("Skirt", skirt())
        obj = next(iter(self.window.scene.objects.values()))
        self.window.scene.set_active(obj.id)
        self.window.refresh_scene()
        before = list(obj.mesh.vertices)
        self.cloth.fit_button.click()
        self.assertFalse(self.cloth.fit_button.isEnabled())
        self.cloth.cancel_button.click()
        self.assertIn("Cancelled", self.cloth.report.text())
        self.assertEqual(before, self.window.scene.objects[obj.id].mesh.vertices)
        self.cloth.fit_button.click()
        self.finish(self.cloth)
        self.assertTrue(self.cloth.report.text().startswith("Done."), self.cloth.report.text())
        self.assertNotEqual(before, self.window.scene.objects[obj.id].mesh.vertices)

        self.weights.start_buttons["clothing", "ruth2"].click()
        self.finish(self.weights)
        self.assertIn("skirt weights", self.weights.report.text())
        self.weights.apply_button.click()
        self.assertIsNotNone(self.window.scene.objects[obj.id].skin_binding)
        self.assertTrue(self.window.engine.undo())
        self.assertTrue(self.window.engine.undo())
        self.assertEqual(before, self.window.scene.objects[obj.id].mesh.vertices)


if __name__ == "__main__":
    unittest.main()
