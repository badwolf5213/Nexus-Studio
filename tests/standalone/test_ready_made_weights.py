# SPDX-License-Identifier: GPL-2.0-or-later
"""Ready-made Ruth2 v4 and Roth2 v2 weights: data, matching, undo, export and the Avatar tab."""
from __future__ import annotations

import importlib.util
import math
import os
import tempfile
import threading
import time
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

import numpy as np

from nexus_studio import ready_made_weights as weights
from nexus_studio.avatar_rig import create_classic_skeleton
from nexus_studio.collada_export import export_collada
from nexus_studio.operations import OperationEngine, OperationError
from nexus_studio.rigging import deformed_vertices
from nexus_studio.scene import MeshData, Scene, SceneError
from nexus_studio.task_control import TaskCancelled

DAE = "{http://www.collada.org/2005/11/COLLADASchema}"


def piece(body, feet="flat", low=(-9, -9, -9), high=(9, 9, 9), offset=0.0):
    """Cut a region out of a reference body, optionally pushed outward like cloth."""
    reference = weights._reference(body, feet)
    points = reference["vertices"]
    inside = ((points >= low) & (points <= high)).all(axis=1)
    faces = reference["triangles"][inside[reference["triangles"]].all(axis=1)]
    kept, faces = np.unique(faces, return_inverse=True)
    result = points[kept].copy()
    if offset:
        normals = np.zeros(points.shape)
        for corner in range(3):
            np.add.at(normals, reference["triangles"][:, corner], reference["normals"])
        normals = normals[kept]
        result += offset * normals / np.linalg.norm(normals, axis=1, keepdims=True)
    mesh = MeshData([tuple(point) for point in result.tolist()],
                    [tuple(face) for face in faces.reshape(-1, 3).tolist()])
    return mesh, reference["weights"][kept]


def dense(rows, body):
    names = weights._data(body)["joint_names"]
    result = np.zeros((len(rows), len(names)))
    for index, row in enumerate(rows):
        for name, value in row.items():
            result[index, names.index(name)] = value
    return result


def difference(rows, expected, body):
    return np.abs(dense(rows, body) - expected).sum(axis=1) / 2


TORSO = {"low": (-9, -0.2, 1.05), "high": (9, 0.2, 1.42)}
HAND = {"low": (-9, 0.66, -9), "high": (9, 9, 9)}
FOOT = {"low": (-9, -9, -9), "high": (9, 9, 0.12)}


class ReadyMadeWeightTests(unittest.TestCase):
    def setUp(self):
        self.scene = Scene()
        self.engine = OperationEngine(self.scene)

    def add(self, mesh, name="Garment"):
        self.scene.add_mesh(name, mesh)
        return next(item for item in self.scene.objects.values() if item.name == name)

    def preview(self, obj, body="ruth2", mode="clothing", feet="flat", **options):
        return weights.preview_ready_made_weights(self.scene, obj.id, body, mode, feet, **options)

    def apply(self, preview, **changes):
        return self.engine.execute("apply_ready_made_weights", {
            "target_id": preview.target_id, "body": preview.body, "mode": preview.mode, "feet": preview.feet,
            "skeleton_id": preview.skeleton_id, "expected_fingerprint": preview.fingerprint,
            "vertex_weights": list(preview.vertex_weights), **changes}).details

    def test_skeletons_keep_the_official_binds_and_hierarchy(self):
        for body in weights.BODIES:
            rig = weights.create_body_skeleton(body)
            by_id = {bone.id: bone for bone in rig.bones}
            by_name = {bone.name: bone for bone in rig.bones}
            data = weights._data(body)
            self.assertEqual(159, len(rig.bones))
            self.assertEqual(["mPelvis"], [bone.name for bone in rig.bones if bone.parent_id is None])
            for name, matrix in zip(data["joint_names"], data["inverse_binds"]):
                np.testing.assert_array_equal(matrix, by_name[name].inverse_bind_matrix)
            for bone in rig.bones:
                np.testing.assert_allclose(np.array(bone.rest_matrix) @ np.array(bone.inverse_bind_matrix),
                                           np.eye(4), atol=1e-6)
            for child, parent in (("mWristLeft", "mElbowLeft"), ("L_LOWER_ARM", "mElbowLeft"),
                                  ("mAnkleRight", "mKneeRight"), ("mFaceRoot", "mHead")):
                self.assertEqual(parent, by_id[by_name[child].parent_id].name)
            for joint in ("mCollarLeft", "mShoulderLeft", "mElbowLeft"):
                self.assertAlmostEqual(by_name["mWristLeft"].head[2], by_name[joint].head[2], places=6)

    def test_a_missing_ankle_would_be_rebuilt_where_the_official_one_is(self):
        # The same calculation that supplies knees and elbows must reproduce a known joint.
        for body, tolerance in (("ruth2", 0.0002), ("roth2", 0.003)):
            data, record = weights._data(body), weights._hierarchy()["L_FOOT"]
            rest = {name: np.linalg.inv(matrix)[:3, 3]
                    for name, matrix in zip(data["joint_names"], data["inverse_binds"])}
            rebuilt = rest["L_FOOT"] - np.array(record["position"])
            self.assertLess(np.abs(rebuilt - rest["mAnkleLeft"]).max(), tolerance)

    def test_each_body_and_every_foot_gets_its_own_weights_back(self):
        cases = [("ruth2", "flat", TORSO), ("ruth2", "flat", HAND), ("roth2", "flat", TORSO),
                 ("roth2", "flat", FOOT), *(("ruth2", feet, FOOT) for feet in ("flat", "medium", "high"))]
        for body, feet, region in cases:
            for mode in weights.MODES:
                with self.subTest(body=body, feet=feet, mode=mode, region=region):
                    self.setUp()
                    mesh, expected = piece(body, feet, **region)
                    preview = self.preview(self.add(mesh), body, mode, feet)
                    self.assertLess(difference(preview.vertex_weights, expected, body).max(), 0.01)
                    self.assertEqual((), preview.check_vertices)
                    self.assertTrue(all(1 <= len(row) <= 4 and math.isclose(sum(row.values()), 1.0, abs_tol=1e-9)
                                        for row in preview.vertex_weights))

    def test_flat_feet_bend_at_the_toes_and_heels_do_not(self):
        used = {}
        for feet in ("flat", "medium", "high"):
            self.setUp()
            mesh, _expected = piece("ruth2", feet, **FOOT)
            used[feet] = set(self.preview(self.add(mesh), feet=feet).bone_totals())
        self.assertIn("mFootLeft", used["flat"])
        self.assertNotIn("mFootLeft", used["medium"] | used["high"])

    def test_the_wrong_feet_are_pointed_out(self):
        mesh, _expected = piece("ruth2", "high", **FOOT)
        obj = self.add(mesh)
        self.assertIn("closer to High", " ".join(self.preview(obj, feet="flat").notes))
        self.assertEqual((), self.preview(obj, feet="high").notes)
        with self.assertRaisesRegex(SceneError, "Roth2 v2 comes with"):
            self.preview(obj, body="roth2", feet="high")

    def test_matching_finds_the_true_closest_surface(self):
        reference = weights._reference("ruth2", "flat")
        random = np.random.default_rng(4)
        points = random.uniform((-0.5, -1.1, -0.2), (0.6, 1.1, 2.1), (60, 3))
        _triangle, _blend, distance = weights._match(points, reference)
        for point, found in zip(points, distance):
            every, _factors = weights._closest_on_triangles(np, point[None, None], reference["corners"][None])
            self.assertAlmostEqual(float(every.min()), float(found), places=9)

    def test_clothing_is_undoable_and_garments_share_one_skeleton(self):
        mesh, expected = piece("ruth2", offset=0.01, **TORSO)
        top = self.add(mesh, "Top")
        before = self.scene.to_dict()
        preview = self.preview(top)
        self.assertEqual(before, self.scene.to_dict())
        self.assertLess(difference(preview.vertex_weights, expected, "ruth2").mean(), 0.03)
        self.assertTrue(self.apply(preview)["created_skeleton"])
        self.assertEqual(list(mesh.vertices), self.scene.objects[top.id].mesh.vertices)
        after = self.scene.to_dict()
        self.engine.undo()
        self.assertEqual(before, self.scene.to_dict())
        self.engine.redo()
        self.assertEqual(after, self.scene.to_dict())
        self.assertEqual(after, Scene.from_dict(after).to_dict())

        gloves = self.add(piece("ruth2", offset=0.003, **HAND)[0], "Gloves")
        self.assertFalse(self.apply(self.preview(gloves))["created_skeleton"])
        self.assertEqual(1, len(self.scene.skeletons))
        with tempfile.TemporaryDirectory() as folder:
            path = export_collada(Path(folder) / "outfit.dae", self.scene, target_profile="sl_fitted")
            self.assertEqual(2, len(list(ET.parse(path).getroot().iter(DAE + "controller"))))

    def test_exported_file_holds_the_official_binds_and_the_same_weights(self):
        for body in weights.BODIES:
            for profile in ("sl_fitted", "opensim_custom"):
                with self.subTest(body=body, profile=profile), tempfile.TemporaryDirectory() as folder:
                    self.setUp()
                    mesh, _expected = piece(body, offset=0.01, **TORSO)
                    preview = self.preview(self.add(mesh), body)
                    self.apply(preview)
                    root = ET.parse(export_collada(Path(folder) / "top.dae", self.scene,
                                                   target_profile=profile)).getroot()
                    skin = root.find(f".//{DAE}skin")
                    sources = {item.get("id"): item for item in skin.findall(DAE + "source")}
                    names = next(sources.values().__iter__()).find(DAE + "Name_array").text.split()
                    arrays = {item.get("id").split("-")[0]: np.array(item.text.split(), float)
                              for item in skin.iter(DAE + "float_array")}
                    data = weights._data(body)
                    official = dict(zip(data["joint_names"], data["inverse_binds"]))
                    for name, matrix in zip(names, arrays["bind"].reshape(-1, 4, 4)):
                        np.testing.assert_allclose(matrix, official[name], rtol=1e-6, atol=1e-6)
                    block = skin.find(DAE + "vertex_weights")
                    pairs = iter(np.array(block.findtext(DAE + "v").split(), int).reshape(-1, 2).tolist())
                    rows = [{names[joint]: arrays["weights"][value] for joint, value in
                             (next(pairs) for _ in range(int(count)))}
                            for count in block.findtext(DAE + "vcount").split()]
                    self.assertLess(np.abs(dense(rows, body) - dense(preview.vertex_weights, body)).max(), 1e-6)

    def test_a_moved_turned_and_scaled_object_is_matched_where_it_appears(self):
        mesh, expected = piece("ruth2", **TORSO)
        # Undo a 90 degree turn, a half scale and a move, so the object looks unchanged in the scene.
        mesh.vertices = [((y - 1.0) / 0.5, -(x - 2.0) / 0.5, (z - 3.0) / 0.5) for x, y, z in mesh.vertices]
        obj = self.add(mesh)
        obj.position, obj.rotation_degrees, obj.scale = (2.0, 1.0, 3.0), (0.0, 0.0, 90.0), (0.5, 0.5, 0.5)
        preview = self.preview(obj)
        self.assertLess(difference(preview.vertex_weights, expected, "ruth2").max(), 0.01)
        self.apply(preview)
        rig = next(iter(self.scene.skeletons.values()))
        next(bone for bone in rig.bones if bone.name == "mPelvis").pose_translation = (0.0, 0.0, 0.5)
        obj = self.scene.objects[obj.id]
        for old, new in zip(obj.skin_binding.rest_vertices, deformed_vertices(rig, obj.skin_binding)):
            self.assertAlmostEqual(old[2] + 1.0, new[2], places=5)  # half a meter up at half scale

    def test_bending_the_elbow_moves_the_hand_and_not_the_body(self):
        for body in weights.BODIES:
            self.setUp()
            mesh, _expected = piece(body)
            obj = self.add(mesh, "Body")
            rig = weights.create_body_skeleton(body)
            mapping = {bone.name: bone.id for bone in rig.bones}
            reference = weights._reference(body, "flat")
            names = weights._data(body)["joint_names"]
            rows = [{mapping[names[joint]]: float(row[joint] / row.sum()) for joint in np.flatnonzero(row)}
                    for row in reference["weights"]]
            binding = weights.SkinBinding(rig.id, list(obj.mesh.vertices), rows, None, "manual")
            next(bone for bone in rig.bones if bone.name == "mElbowLeft").pose_rotation_degrees = (0, 0, -90)
            points, moved = np.array(obj.mesh.vertices), np.array(deformed_vertices(rig, binding))
            shift = np.linalg.norm(moved - points, axis=1)
            wrist = rig.bones[[bone.name for bone in rig.bones].index("mWristLeft")].head
            elbow = rig.bones[[bone.name for bone in rig.bones].index("mElbowLeft")].head
            self.assertLess(shift[points[:, 1] < elbow[1] - 0.2].max(), 1e-6)
            hand = moved[points[:, 1] > wrist[1] + 0.05]
            self.assertLess(hand[:, 1].max(), elbow[1] + 0.12)
            self.assertGreater(hand[:, 0].min(), 0.15)

    def test_points_split_along_a_seam_stay_together(self):
        mesh, _expected = piece("ruth2", offset=0.05, **TORSO)
        corners = [index for face in mesh.faces for index in face]
        split = MeshData([mesh.vertices[index] for index in corners],
                         [tuple(range(start, start + 3)) for start in range(0, len(corners), 3)])
        rows = self.preview(self.add(split)).vertex_weights
        seen = {}
        for index, row in zip(corners, rows):
            self.assertEqual(seen.setdefault(index, row), row)

    def test_a_skirt_blends_between_the_legs(self):
        # A flat panel hanging in front of both legs, where the closest leg switches at the middle.
        columns, height = 41, 12
        points = [(0.17, -0.2 + 0.4 * column / (columns - 1), 0.45 + 0.03 * row)
                  for row in range(height) for column in range(columns)]
        faces = [(row * columns + column, row * columns + column + 1,
                  (row + 1) * columns + column + 1, (row + 1) * columns + column)
                 for row in range(height - 1) for column in range(columns - 1)]
        rows = self.preview(self.add(MeshData(points, faces))).vertex_weights
        table = dense(rows, "ruth2").reshape(height, columns, -1)
        self.assertLess((np.abs(np.diff(table, axis=1)).sum(axis=2) / 2).max(), 0.35)

    def test_creases_do_not_tear_on_a_differently_shaped_body(self):
        # Roth2's mesh squeezed towards Ruth2's size stands in for a creator's own avatar.
        mesh, _expected = piece("roth2", low=(-9, -9, 0.75), high=(9, 9, 1.7))
        mesh.vertices = [(x * 0.92, y * 0.86, z * 0.955) for x, y, z in mesh.vertices]
        preview = self.preview(self.add(mesh), mode="avatar")
        rest, bent = np.array(mesh.vertices), np.array(preview.test_pose_vertices)
        edges = np.array([(face[i], face[i - 1]) for face in mesh.faces for i in range(3)])
        length = np.linalg.norm(rest[edges[:, 0]] - rest[edges[:, 1]], axis=1)
        after = np.linalg.norm(bent[edges[:, 0]] - bent[edges[:, 1]], axis=1)
        # Ruth2's own body opens by up to 1.1 cm in this pose; unrepaired creases opened by 4.9 cm.
        self.assertLess((after - length).max(), 0.015)

    def test_clear_messages_for_turned_misplaced_and_unusable_meshes(self):
        mesh, _expected = piece("ruth2", **TORSO)
        turned = self.add(MeshData([(-y, x, z) for x, y, z in mesh.vertices], mesh.faces), "Turned")
        with self.assertRaisesRegex(SceneError, "Turn it -90 degrees"):
            self.preview(turned)
        away = self.add(MeshData([(x, y, z + 3) for x, y, z in mesh.vertices], mesh.faces), "Away")
        with self.assertRaisesRegex(SceneError, "not where Ruth2 stands"):
            self.preview(away)
        fine = self.add(mesh, "Fine")
        fine.modifiers = [{"type": "shell", "enabled": True, "parameters": {}}]
        with self.assertRaisesRegex(SceneError, "modifiers"):
            self.preview(fine)

    def test_own_avatar_warnings(self):
        mesh, _expected = piece("ruth2")
        short = [(x * 0.8, y * 0.8, z * 0.8) for x, y, z in mesh.vertices]
        notes = " ".join(weights._notes(np, np.array(short), "ruth2", "avatar", "flat", None))
        self.assertIn("tall", notes)
        lowered = np.array(mesh.vertices) * (1.0, 0.6, 1.0)
        self.assertIn("T-pose", " ".join(weights._notes(np, lowered, "ruth2", "avatar", "flat", None)))
        self.assertEqual([], weights._notes(np, np.array(mesh.vertices), "ruth2", "avatar", "flat", None))

    def test_existing_weights_and_skeleton_are_kept_until_apply_and_restored_by_undo(self):
        mesh, expected = piece("ruth2", **HAND)
        obj = self.add(mesh, "Hand")
        rig = create_classic_skeleton("My classic rig")
        self.scene.skeletons[rig.id] = rig
        self.scene.bind_mesh(obj.id, rig.id)
        wrist = next(bone for bone in rig.bones if bone.name == "mWristLeft")
        self.scene.set_vertex_weight(obj.id, list(range(len(mesh.vertices))), rig.bones[0].id, 1.0)
        before = self.scene.to_dict()
        preview = self.preview(obj, mode="avatar")
        self.assertTrue(preview.replaces_weights)
        self.assertEqual("My classic rig", preview.skeleton_name)
        # Finger bones are not in a classic skeleton, so they fold into the wrist.
        self.assertIn("mHandIndex1Left", preview.folded_joints)
        self.assertIn("different places", " ".join(preview.notes))
        self.assertFalse(self.apply(preview)["created_skeleton"])
        rows = self.scene.objects[obj.id].skin_binding.weights
        self.assertGreater(sum(row.get(wrist.id, 0.0) for row in rows), 0.9 * len(rows))
        with tempfile.TemporaryDirectory() as folder:
            export_collada(Path(folder) / "hand.dae", self.scene, target_profile="sl_classic")
        self.engine.undo()
        self.assertEqual(before, self.scene.to_dict())

    def test_outdated_altered_posed_and_foreign_requests_change_nothing(self):
        obj = self.add(piece("ruth2", **HAND)[0])
        preview = self.preview(obj)
        altered = [dict(row) for row in preview.vertex_weights]
        altered[0] = {"mHead": 1.0}
        before = self.scene.to_dict()
        with self.assertRaisesRegex(OperationError, "changed after this preview"):
            self.apply(preview, vertex_weights=altered)
        self.assertEqual(before, self.scene.to_dict())
        obj = self.scene.objects[obj.id]
        obj.mesh.vertices[0] = (0.0, 0.7, 1.5)
        with self.assertRaisesRegex(OperationError, "changed after this preview"):
            self.apply(preview)
        self.apply(self.preview(self.scene.objects[obj.id]))
        rig = next(iter(self.scene.skeletons.values()))
        rig.bones[0].pose_rotation_degrees = (0.0, 0.0, 10.0)
        with self.assertRaisesRegex(SceneError, "neutral pose"):
            self.preview(self.scene.objects[obj.id])
        custom = self.scene.create_skeleton("Robot arm")
        other = self.add(piece("ruth2", **HAND)[0], "Other")
        with self.assertRaisesRegex(SceneError, "standard Second Life"):
            self.preview(other, skeleton_id=custom.id)

    def test_cancelling_stops_the_work(self):
        stop = threading.Event()
        stop.set()
        with self.assertRaises(TaskCancelled):
            self.preview(self.add(piece("ruth2", **HAND)[0]), cancel_event=stop)

    def test_bone_names_read_naturally(self):
        for name, label in (("L_UPPER_ARM", "Left upper arm"), ("PELVIS", "Hips"), ("mWristRight", "Right wrist"),
                            ("mHandIndex1Left", "Left index 1"), ("mFaceLipUpperCenter", "Lip upper center"),
                            ("Robot", "Robot")):
            self.assertEqual(label, weights.friendly_bone_name(name))


class AttributionTests(unittest.TestCase):
    def test_credits_and_full_license_ship_with_the_data(self):
        root = Path(__file__).resolve().parents[2]
        notice = (root / "licenses/RUTH2_ROTH2_ATTRIBUTION.md").read_text(encoding="utf-8")
        build = (root / "build_files/standalone/build-standalone.ps1").read_text(encoding="utf-8")
        for details in weights.BODIES.values():
            self.assertIn(details.sha256, notice)
            self.assertIn(details.source_commit, notice)
        for name in ("Shin Ingen", "Ada Radius", "Linden Lab", "Machinimatrix.org", "AGPL"):
            self.assertIn(name, notice)
        for name in ("RUTH2_ROTH2_ATTRIBUTION.md", "AGPL-3.0-or-later.txt"):
            self.assertTrue((root / "licenses" / name).is_file())
            self.assertIn("licenses\\" + name, build)


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "standalone Qt dependencies are not installed")
class ReadyMadeWeightPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from PySide6.QtCore import QSettings
        from nexus_studio.qt_app import NexusMainWindow

        self.folder = tempfile.TemporaryDirectory()
        settings = QSettings(os.path.join(self.folder.name, "ready.ini"), QSettings.Format.IniFormat)
        with patch("nexus_studio.qt_app.QSettings", return_value=settings):
            self.window = NexusMainWindow()
        self.window._confirm_discard = lambda: True
        self.panel = self.window.ready_made_weights
        self.window.scene.add_mesh("Shoes", piece("ruth2", "high", offset=0.004, **FOOT)[0])
        self.shoes = next(iter(self.window.scene.objects.values()))
        self.window.scene.set_active(self.shoes.id)
        self.window.refresh_scene()

    def tearDown(self):
        self.window.close()
        self.folder.cleanup()

    def finish(self):
        deadline = time.monotonic() + 30
        while self.panel._worker is not None and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.005)
        self.assertIsNone(self.panel._worker)

    def test_choose_feet_preview_apply_and_undo(self):
        self.panel.feet.setCurrentIndex(self.panel.feet.findData("high"))
        before = self.window.scene.to_dict()
        self.panel.start_buttons["clothing", "ruth2"].click()
        self.assertFalse(self.panel.apply_button.isEnabled())
        self.finish()
        self.assertEqual("high", self.panel.preview.feet)
        self.assertEqual(before, self.window.scene.to_dict())
        self.assertIn("High feet", self.panel.report.text())
        target, _key, values = self.window._active_transfer_weight_visualization()
        self.assertEqual(self.shoes.id, target)
        self.assertGreater(max(values.values()), 0.9)
        shown = self.panel.shown_scene(self.window.scene)
        self.assertEqual([], shown.selected_object_ids)
        self.assertIs(self.shoes, shown.objects[self.shoes.id])
        self.panel.test_pose.setChecked(True)
        shown = self.panel.shown_scene(self.window.scene)
        self.assertEqual(list(self.panel.preview.test_pose_vertices), shown.objects[self.shoes.id].mesh.vertices)
        self.assertEqual(before, self.window.scene.to_dict())

        self.panel.apply_button.click()
        self.assertTrue(self.panel.report.text().startswith("Done."))
        self.assertFalse(self.panel.apply_button.isEnabled())
        self.assertIsNone(self.window._active_transfer_weight_visualization())
        self.assertIs(self.window.scene, self.panel.shown_scene(self.window.scene))
        self.assertIsNotNone(self.window.scene.objects[self.shoes.id].skin_binding)
        self.assertEqual("Ruth2 v4 Skeleton", self.window.rig_skeleton_combo.currentText())
        self.assertTrue(self.window.engine.undo())
        self.assertEqual({}, self.window.scene.skeletons)

    def test_cancel_errors_and_scene_changes_clear_the_preview(self):
        self.panel.start_buttons["avatar", "ruth2"].click()
        self.panel.cancel_button.click()
        self.assertIn("Nothing was changed", self.panel.report.text())
        self.panel.start_buttons["clothing", "roth2"].click()
        self.finish()
        self.assertIsNotNone(self.panel.preview)
        self.window._run("move_object", {"object_id": self.shoes.id, "delta": (0.0, 0.0, 3.0)})
        self.window.refresh_scene()
        self.assertIsNone(self.panel.preview)
        self.panel.start_buttons["clothing", "ruth2"].click()
        self.finish()
        self.assertIn("not where Ruth2 stands", self.panel.report.text())
        self.window.scene.active_object_id = None
        self.panel.start_buttons["clothing", "ruth2"].click()
        self.assertIn("Select", self.panel.report.text())


if __name__ == "__main__":
    unittest.main()
