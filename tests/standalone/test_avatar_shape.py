# SPDX-License-Identifier: GPL-2.0-or-later
"""Source-reference and transactional avatar shape deformation tests."""
from __future__ import annotations

import tempfile
import unittest
import uuid
from pathlib import Path

from aurora_standalone.avatar_shape import (
    REFERENCE_ID, effective_bone_effects, parameter_map, shape_compatibility,
    validate_shape_values,
)
from aurora_standalone.operations import OperationEngine, OperationError
from aurora_standalone.rigging import Bone, RiggingError, Skeleton, SkinBinding, deformed_vertices
from aurora_standalone.scene import Scene
from aurora_standalone.scene_project import load_scene_project, save_scene_project
from aurora_standalone.viewer_collision_baselines import (
    approve_collision_baseline, collision_baseline_status,
    collision_volume_baselines,
)


_BASELINE_CONFIRMATION = "I confirm this rig uses the standard Second Life collision baseline"


def _approve_collision_baseline(rig):
    return approve_collision_baseline(rig, _BASELINE_CONFIRMATION)


def _baseline_matrix(record):
    """Independent Z*Y*X reference composition from the pinned XML values."""
    import math
    x, y, z = (math.radians(value) for value in record["rotation_degrees"])
    cx, sx, cy, sy, cz, sz = math.cos(x), math.sin(x), math.cos(y), math.sin(y), math.cos(z), math.sin(z)
    rotation = ((cz * cy, cz * sy * sx - sz * cx, cz * sy * cx + sz * sx),
                (sz * cy, sz * sy * sx + cz * cx, sz * sy * cx - cz * sx),
                (-sy, cy * sx, cy * cx))
    return tuple(tuple(rotation[row][column] * record["scale"][column]
                       for column in range(3)) + (record["position"][row],)
                 for row in range(3)) + ((0.0, 0.0, 0.0, 1.0),)


def _verified_collision_rig():
    baselines = collision_volume_baselines()
    rig = Skeleton(str(uuid.uuid4()), "Pinned Viewer collision fixture")
    parents = {}
    for record in baselines.values():
        name = record["parent"]
        if name not in parents:
            parent = Bone(str(uuid.uuid4()), name, None, (0, 0, 0), (0, 0, 1),
                          rest_matrix=((1, 0, 0, 0), (0, 1, 0, 0),
                                       (0, 0, 1, 0), (0, 0, 0, 1)))
            parents[name] = parent
            rig.bones.append(parent)
    for name, record in baselines.items():
        parent = parents[record["parent"]]
        rig.bones.append(Bone(str(uuid.uuid4()), name, parent.id, (0, 0, 0), (0, 0, 1),
                              rest_matrix=_baseline_matrix(record)))
    rig.validate()
    return rig


def _bound_fixture():
    scene = Scene()
    mesh = scene.add_box("Avatar test mesh", (1.0, 1.0, 1.0))
    bone = Bone(str(uuid.uuid4()), "mPelvis", None, (0, 0, 0), (0, 0, 1),
                rest_matrix=((1, 0, 0, 0), (0, 1, 0, 0), (0, 0, 1, 0), (0, 0, 0, 1)))
    rig = Skeleton(str(uuid.uuid4()), "Reference rig", bones=[bone])
    scene.skeletons[rig.id] = rig
    scene.bind_mesh(mesh.id, rig.id)
    scene.set_vertex_weight(mesh.id, list(range(len(mesh.mesh.vertices))), bone.id, 1.0)
    return scene, mesh, rig


class AvatarShapeTests(unittest.TestCase):
    def test_reference_is_pinned_and_contains_direct_rig_and_collision_effects(self):
        records = parameter_map()
        self.assertEqual(REFERENCE_ID, "secondlife-avatar_lad-6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7")
        self.assertGreaterEqual(len(records), 30)
        self.assertTrue(any(record["bones"] for record in records.values()))
        self.assertTrue(any(record["collision_volumes"] for record in records.values()))
        self.assertTrue(all(not record["body_surface_morph_supported"] for record in records.values()))

    def test_viewer_baseline_catalog_is_pinned_and_matches_exact_reference_fixture(self):
        catalog = collision_volume_baselines()
        self.assertEqual(24, len(catalog))
        self.assertEqual("mTorso", catalog["BELLY"]["parent"])
        self.assertEqual([0.028, 0.0, 0.04], catalog["BELLY"]["position"])
        self.assertEqual([0.0, 8.0, 0.0], catalog["BELLY"]["rotation_degrees"])
        self.assertEqual([0.09, 0.13, 0.15], catalog["BELLY"]["scale"])
        rig = _verified_collision_rig()
        report = collision_baseline_status(rig)
        self.assertEqual("verified_match", report["status"])
        self.assertTrue(report["active"])
        self.assertEqual((24, 24), (report["matched"], report["expected"]))
        self.assertIsNone(rig.collision_baseline_assignment)

    def test_collision_baseline_approval_is_explicit_stale_safe_and_persistent(self):
        scene, _mesh, rig = _bound_fixture()
        rig.bones[0].name = "mTorso"
        parent = rig.bones[0]
        belly = Bone(str(uuid.uuid4()), "BELLY", parent.id, (0, 0, 0), (0, 0, 1),
                     rest_matrix=((1, 0, 0, 0), (0, 1, 0, 0),
                                  (0, 0, 1, 0), (0, 0, 0, 1)))
        rig.bones.append(belly)
        before = list(parent.rest_matrix)
        status = collision_baseline_status(rig)
        self.assertFalse(status["active"])
        with self.assertRaisesRegex(RiggingError, "Explicit Second Life"):
            approve_collision_baseline(rig, "yes")
        engine = OperationEngine(scene)
        engine.execute("approve_viewer_collision_baseline", {
            "skeleton_id": rig.id, "object_ids": rig.bound_object_ids(),
            "confirmation": _BASELINE_CONFIRMATION,
        })
        rig = scene.skeletons[rig.id]
        self.assertEqual("creator_approved", collision_baseline_status(rig)["status"])
        self.assertEqual(before, list(rig.bones[0].rest_matrix))
        self.assertTrue(engine.undo())
        rig = scene.skeletons[rig.id]
        self.assertIsNone(rig.collision_baseline_assignment)
        self.assertTrue(engine.redo())
        rig = scene.skeletons[rig.id]
        self.assertEqual("creator_approved", collision_baseline_status(rig)["status"])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "approved-baseline.nexus"
            save_scene_project(path, name="Baseline provenance", scene=scene)
            restored = load_scene_project(path).scene.skeletons[rig.id]
            self.assertEqual(rig.collision_baseline_assignment,
                             restored.collision_baseline_assignment)
            self.assertEqual("creator_approved", collision_baseline_status(restored)["status"])
            restored.bones[0].rest_matrix = (
                (1, 0, 0, 0.01), (0, 1, 0, 0),
                (0, 0, 1, 0), (0, 0, 0, 1))
            self.assertEqual("stale_approval", collision_baseline_status(restored)["status"])

    def test_rig_shape_preview_is_absolute_resettable_and_combines_with_pose(self):
        scene, mesh, rig = _bound_fixture()
        original = list(mesh.mesh.vertices)
        values = {"34": 1.0}  # Official Thickness definition has a direct mPelvis scale effect.
        scene.set_avatar_shape(rig.id, values, "female")
        shaped = list(mesh.mesh.vertices)
        self.assertNotEqual(original, shaped)
        shaped_again = deformed_vertices(rig, mesh.skin_binding)
        self.assertEqual(shaped, shaped_again)
        rig.bones[0].pose_translation = (0.25, 0, 0)
        posed_shape = deformed_vertices(rig, mesh.skin_binding)
        self.assertNotEqual(shaped, posed_shape)
        rig.bones[0].pose_translation = (0, 0, 0)
        scene.set_avatar_shape(rig.id, {}, "female")
        self.assertEqual(original, mesh.mesh.vertices)

    def test_minimum_maximum_combined_and_repeated_slider_values_are_stable(self):
        scene, mesh, rig = _bound_fixture()
        original = list(mesh.mesh.vertices)
        parameter = parameter_map()["34"]
        low = parameter["minimum"]
        high = parameter["maximum"]
        scene.set_avatar_shape(rig.id, {"34": low}, "female")
        minimum = list(mesh.mesh.vertices)
        scene.set_avatar_shape(rig.id, {"34": high}, "female")
        maximum = list(mesh.mesh.vertices)
        self.assertNotEqual(minimum, maximum)
        scene.set_avatar_shape(rig.id, {"34": high}, "female")
        self.assertEqual(maximum, mesh.mesh.vertices)
        combined = {"34": high, "842": parameter_map()["842"]["maximum"]}
        scene.set_avatar_shape(rig.id, combined, "female")
        self.assertNotEqual(maximum, mesh.mesh.vertices)
        scene.set_avatar_shape(rig.id, {}, "female")
        self.assertEqual(original, mesh.mesh.vertices)

    def test_collision_volume_parameter_moves_only_exactly_named_joint(self):
        records = parameter_map()
        record = next(record for record in records.values()
                      if any(effect["name"] == "BELLY" and any(effect["offset"])
                             for effect in record["collision_volumes"]))
        belly = Bone(str(uuid.uuid4()), "BELLY", None, (0, 0, 0), (0, 0, 1),
                     rest_matrix=((1, 0, 0, 0), (0, 1, 0, 0),
                                  (0, 0, 1, 0), (0, 0, 0, 1)))
        rig = Skeleton(str(uuid.uuid4()), "Fitted", bones=[belly],
                       avatar_shape_values={record["id"]: min(record["maximum"], record["default"] + 1.0)})
        self.assertNotIn("BELLY", effective_bone_effects(rig))
        self.assertEqual("ambiguous", shape_compatibility(rig)["collision_baseline"]["status"])
        _approve_collision_baseline(rig)
        effect = effective_bone_effects(rig)["BELLY"]
        self.assertTrue(any(effect[1]))
        self.assertEqual(1, shape_compatibility(rig)["evaluated_bones"])

    def test_viewer_collision_volume_scale_and_position_deltas_use_preserved_rest_scale(self):
        # Expected deltas are read from the pinned Viewer avatar_lad.xml
        # Fat_Torso (634) BELLY volume_morph: scale=(.09,.08,.07), pos=(0,0,-.05).
        # Viewer llpolymorph.cpp adds each delta to the current joint transform.
        bone_id = str(uuid.uuid4())
        bone = Bone(
            bone_id, "BELLY", None, (1, 2, 3), (1, 2, 4),
            rest_matrix=((0, -1, 0, 1), (0.5, 0, 0, 2), (0, 0, 2, 3), (0, 0, 0, 1)),
        )
        rig = Skeleton(str(uuid.uuid4()), "Scaled collision fixture", bones=[bone],
                       avatar_shape_values={"634": 1.0})
        _approve_collision_baseline(rig)
        binding = SkinBinding(rig.id, [(1.0, 2.5, 4.0)], [{bone_id: 1.0}])

        self.assertEqual(((0.09, 0.08, 0.07), (0.0, 0.0, -0.05)),
                         effective_bone_effects(rig)["BELLY"])
        full = deformed_vertices(rig, binding)
        # The approved Viewer reference scale is (.09,.13,.15); additive
        # deltas are converted to axis ratios over that reference, then applied
        # to the preserved imported rest transform.
        # The non-unit imported basis is scaled proportionally to the Viewer
        # target ratios; local position offset remains additive.
        self.assertAlmostEqual(1.0, full[0][0], places=8)
        self.assertAlmostEqual(3.0, full[0][1], places=8)
        self.assertAlmostEqual(4.416666666666667, full[0][2], places=8)

        rig.avatar_shape_values = {"634": 0.5}
        half = deformed_vertices(rig, binding)
        self.assertAlmostEqual(4.208333333333334, half[0][2], places=8)
        rig.avatar_shape_values = {"634": 0.0}
        self.assertEqual([(1.0, 2.5, 4.0)], deformed_vertices(rig, binding))
        self.assertEqual([(1.0, 2.5, 4.0)], binding.rest_vertices)
        self.assertEqual([{bone_id: 1.0}], binding.weights)

    def test_viewer_driven_collision_parameter_uses_boundary_values_and_resets(self):
        bone_id = str(uuid.uuid4())
        bone = Bone(bone_id, "BELLY", None, (0, 0, 0), (0, 0, 1),
                    rest_matrix=((1, 0, 0, 0), (0, 1, 0, 0),
                                 (0, 0, 1, 0), (0, 0, 0, 1)))
        rig = Skeleton(str(uuid.uuid4()), "Driven fixture", bones=[bone])
        _approve_collision_baseline(rig)
        binding = SkinBinding(rig.id, [(0.0, 0.0, 1.0)], [{bone_id: 1.0}])
        expected = {0.0: 1.0, 0.5: 1.2083333333333333, 1.0: 1.4166666666666667}
        for value, expected_z in expected.items():
            rig.avatar_shape_values = {"637": value}  # Viewer Body Fat -> Fat Torso (634).
            effect = effective_bone_effects(rig).get("BELLY", ((0.0, 0.0, 0.0), (0.0, 0.0, 0.0)))
            self.assertAlmostEqual(0.09 * value, effect[0][0], places=8)
            actual = deformed_vertices(rig, binding)[0][2]
            self.assertAlmostEqual(expected_z, actual, places=8)
            self.assertAlmostEqual(expected_z, deformed_vertices(rig, binding)[0][2], places=8)

    def test_approved_collision_baseline_deforms_parented_weighted_mesh_end_to_end(self):
        # Fat_Torso (634) in the pinned Viewer adds BELLY scale
        # (.09, .08, .07) and position (0, 0, -.05) at value 1.
        scene = Scene()
        rig = _verified_collision_rig()
        by_name = {bone.name: bone for bone in rig.bones}
        belly = by_name["BELLY"]
        by_id = {bone.id: bone for bone in rig.bones}
        self.assertEqual("mTorso", by_id[belly.parent_id].name)
        # Give the parent a nonidentity transform and compose it into its
        # children, preserving each child-to-parent Viewer local transform.
        parent_translation = (0.25, -0.1, 0.3)
        torso = by_name["mTorso"]
        torso.rest_matrix = ((1, 0, 0, parent_translation[0]),
                             (0, 1, 0, parent_translation[1]),
                             (0, 0, 1, parent_translation[2]),
                             (0, 0, 0, 1))
        for child in rig.bones:
            if child.parent_id == torso.id:
                child.rest_matrix = tuple(
                    tuple(row[column] + (parent_translation[index]
                                         if column == 3 and index < 3 else 0.0)
                          for column in range(4))
                    for index, row in enumerate(child.rest_matrix)
                )
        # Keep the hierarchy parented, but make a different collision record
        # diverge so a creator approval, rather than auto-match, is required.
        other = by_name["BUTT"]
        other.rest_matrix = tuple(
            tuple(row[column] + (0.01 if index == 0 and column == 3 else 0.0)
                  for column in range(4))
            for index, row in enumerate(other.rest_matrix)
        )
        mesh = scene.add_box("Weighted fitted preview", (1.0, 1.0, 1.0))
        mesh_id = mesh.id
        scene.skeletons[rig.id] = rig
        # Place one test vertex at BELLY's reference transform applied to a
        # local point (0, 0, 1); this gives an independently calculable result.
        reference = collision_volume_baselines()["BELLY"]
        matrix = _baseline_matrix(reference)
        rest_point = tuple(matrix[row][3] + parent_translation[row] + matrix[row][2]
                           for row in range(3))
        mesh.mesh.vertices[0] = rest_point
        scene.bind_mesh(mesh.id, rig.id)
        scene.set_vertex_weight(mesh.id, [0], belly.id, 1.0)
        engine = OperationEngine(scene)
        self.assertEqual("ambiguous", collision_baseline_status(rig)["status"])

        original_vertices = list(mesh.mesh.vertices)
        original_weights = [dict(row) for row in mesh.skin_binding.weights]
        original_binding_data = mesh.skin_binding.to_dict()
        original_transforms = {
            bone.id: (bone.rest_matrix, bone.inverse_bind_matrix, bone.source_bind_matrix,
                      bone.standard_reference_matrix, bone.joint_position_offset)
            for bone in rig.bones
        }
        engine.execute("approve_viewer_collision_baseline", {
            "skeleton_id": rig.id, "object_ids": [mesh.id],
            "confirmation": _BASELINE_CONFIRMATION,
        })
        rig = scene.skeletons[rig.id]
        mesh = scene.objects[mesh_id]
        self.assertEqual("creator_approved", collision_baseline_status(rig)["status"])

        args = {"skeleton_id": rig.id, "object_ids": [mesh.id],
                "values": {"634": 1.0}, "sex": "female"}
        engine.execute("set_avatar_shape", args)
        rig = scene.skeletons[rig.id]
        mesh = scene.objects[mesh_id]
        full_pose = list(mesh.mesh.vertices)
        self.assertNotEqual(original_vertices[0], full_pose[0])
        # Independent expected result: M * diag((.18/.09, .21/.13, .22/.15))
        # * (0,0,1), then the Viewer-authored -0.05 m local position delta.
        ratio = (2.0, 0.21 / 0.13, 0.22 / 0.15)
        expected = tuple(matrix[row][3] + parent_translation[row]
                         + matrix[row][2] * ratio[2]
                         + (0.0, 0.0, -0.05)[row] for row in range(3))
        for actual, wanted in zip(full_pose[0], expected):
            self.assertAlmostEqual(wanted, actual, places=8)
        self.assertEqual(full_pose, deformed_vertices(rig, mesh.skin_binding))
        self.assertEqual(original_weights, mesh.skin_binding.weights)
        self.assertEqual(original_binding_data, mesh.skin_binding.to_dict())
        self.assertEqual(original_transforms, {
            bone.id: (bone.rest_matrix, bone.inverse_bind_matrix, bone.source_bind_matrix,
                      bone.standard_reference_matrix, bone.joint_position_offset)
            for bone in rig.bones
        })

        # The typed shape operation is one undoable change; reset is absolute.
        self.assertTrue(engine.undo())
        rig = scene.skeletons[rig.id]
        mesh = scene.objects[mesh_id]
        self.assertEqual(original_vertices, mesh.mesh.vertices)
        self.assertTrue(engine.redo())
        rig = scene.skeletons[rig.id]
        mesh = scene.objects[mesh_id]
        self.assertEqual(full_pose, mesh.mesh.vertices)

        with tempfile.TemporaryDirectory() as directory:
            project_path = Path(directory) / "approved-shaped-rig.nexus"
            save_scene_project(project_path, name="Approved fitted shape", scene=scene)
            scene = load_scene_project(project_path).scene
        rig = scene.skeletons[rig.id]
        mesh = scene.objects[mesh_id]
        self.assertEqual("creator_approved", collision_baseline_status(rig)["status"])
        self.assertEqual(full_pose, mesh.mesh.vertices)
        self.assertEqual(original_binding_data, mesh.skin_binding.to_dict())

        scene.set_avatar_shape(rig.id, {"634": 0.5}, "female")
        direct_half = list(mesh.mesh.vertices)
        scene.set_avatar_shape(rig.id, {}, "female")
        scene.set_avatar_shape(rig.id, {"637": 0.5}, "female")  # Body Fat drives Fat Torso.
        self.assertEqual(direct_half, mesh.mesh.vertices)
        self.assertEqual(mesh.mesh.vertices, deformed_vertices(rig, mesh.skin_binding))
        scene.set_avatar_shape(rig.id, {}, "female")
        self.assertEqual(original_vertices, mesh.mesh.vertices)

        # Approval is tied to the collision transform fingerprint. Once stale,
        # a collision-only shape value stays stored but no longer deforms.
        rig = scene.skeletons[rig.id]
        belly = next(bone for bone in rig.bones if bone.name == "BELLY")
        belly.rest_matrix = tuple(
            tuple(row[column] + (0.005 if index == 0 and column == 3 else 0.0)
                  for column in range(4))
            for index, row in enumerate(belly.rest_matrix)
        )
        self.assertEqual("stale_approval", collision_baseline_status(rig)["status"])
        scene.set_avatar_shape(rig.id, {}, "female")
        stale_neutral = list(mesh.mesh.vertices)
        scene.set_avatar_shape(rig.id, {"634": 1.0}, "female")
        self.assertTrue(all(abs(a - b) <= 1e-12
                            for before, after in zip(stale_neutral, mesh.mesh.vertices)
                            for a, b in zip(before, after)))

    def test_shape_preview_refuses_sheared_basis_for_viewer_axis_scale(self):
        bone_id = str(uuid.uuid4())
        bone = Bone(bone_id, "BELLY", None, (0, 0, 0), (0, 0, 1),
                    rest_matrix=((1, 0.25, 0, 0), (0, 1, 0, 0),
                                 (0, 0, 1, 0), (0, 0, 0, 1)))
        rig = Skeleton(str(uuid.uuid4()), "Sheared fixture", bones=[bone],
                       avatar_shape_values={"634": 1.0})
        _approve_collision_baseline(rig)
        binding = SkinBinding(rig.id, [(0, 0, 1)], [{bone_id: 1.0}])
        with self.assertRaisesRegex(RiggingError, "sheared rest basis"):
            deformed_vertices(rig, binding)

    def test_invalid_nonfinite_out_of_range_and_unknown_are_safe(self):
        record = parameter_map()["33"]
        with self.assertRaisesRegex(RiggingError, "finite"):
            validate_shape_values({"33": float("nan")}, "female")
        with self.assertRaisesRegex(RiggingError, "between"):
            validate_shape_values({"33": record["maximum"] + 1}, "female")
        validate_shape_values({"999999": 4.0}, "male")  # Retained but inert.
        scene, _mesh, rig = _bound_fixture()
        scene.set_avatar_shape(rig.id, {"999999": 4.0}, "male")
        self.assertEqual({"999999": 4.0}, rig.avatar_shape_values)

    def test_shape_operation_undo_redo_protection_and_project_round_trip(self):
        scene, mesh, rig = _bound_fixture()
        engine = OperationEngine(scene)
        original = list(mesh.mesh.vertices)
        args = {"skeleton_id": rig.id, "values": {"34": 1.0}, "sex": "female",
                "object_ids": rig.bound_object_ids()}
        engine.execute("set_avatar_shape", args)
        shaped = list(mesh.mesh.vertices)
        self.assertNotEqual(original, shaped)
        self.assertTrue(engine.undo())
        self.assertEqual(original, scene.objects[mesh.id].mesh.vertices)
        self.assertTrue(engine.redo())
        self.assertEqual(shaped, scene.objects[mesh.id].mesh.vertices)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "shaped.nexus"
            save_scene_project(path, name="Shape", scene=scene, assets={"keep": b"asset"})
            reopened = load_scene_project(path)
            restored = reopened.scene.skeletons[rig.id]
            self.assertEqual({"34": 1.0}, restored.avatar_shape_values)
            self.assertEqual(REFERENCE_ID, restored.avatar_shape_reference)
            self.assertEqual(shaped, reopened.scene.objects[mesh.id].mesh.vertices)
            self.assertEqual(b"asset", reopened.metadata.read_asset("keep"))
        engine.protect(rig.id, "locked rig")
        with self.assertRaisesRegex(OperationError, "protected"):
            engine.execute("set_avatar_shape", {**args, "values": {}})
        self.assertEqual(shaped, mesh.mesh.vertices)

    def test_legacy_skeleton_loads_with_neutral_shape_state(self):
        scene, _mesh, rig = _bound_fixture()
        data = rig.to_dict()
        data.pop("avatar_shape_values", None)
        data.pop("avatar_shape_sex", None)
        data.pop("avatar_shape_reference", None)
        restored = Skeleton.from_dict(data)
        self.assertEqual({}, restored.avatar_shape_values)
        self.assertEqual("female", restored.avatar_shape_sex)

    def test_real_ruth2_collision_baseline_stays_unapproved_and_shape_values_are_preserved(self):
        source = Path(__file__).resolve().parents[2] / "Test Files" / "Ruth2v4Dev_PartialLindenSkeleton (1).blend"
        if not source.is_file():
            self.skipTest("repository Ruth2 replacement fixture is unavailable")
        from aurora_standalone.universal_import import import_asset
        scene = Scene()
        imported = import_asset(source, scene)
        rig = next(iter(scene.skeletons.values()))
        self.assertEqual((18, 128), (len(imported.object_ids), len(rig.bones)))
        self.assertEqual(0, len(rig.bound_object_ids()))
        original_unresolved = {object_id: scene.objects[object_id].unresolved_skin.to_dict()
                               for object_id in imported.object_ids}
        original_rig_transforms = {
            bone.id: (bone.rest_matrix, bone.inverse_bind_matrix, bone.source_bind_matrix,
                      bone.standard_reference_matrix, bone.joint_position_offset)
            for bone in rig.bones
        }
        baseline = {object_id: list(scene.objects[object_id].mesh.vertices)
                    for object_id in imported.object_ids}
        report = collision_baseline_status(rig)
        self.assertEqual("ambiguous", report["status"])
        self.assertEqual((0, 24), (report["matched"], report["expected"]))
        scene.set_avatar_shape(rig.id, {"634": 1.0}, "female")  # Preserved but not evaluated without reference evidence.
        differences = [((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2) ** 0.5
                       for object_id in imported.object_ids
                       for a, b in zip(baseline[object_id], scene.objects[object_id].mesh.vertices)]
        self.assertEqual(0, sum(value > 1e-10 for value in differences))
        self.assertEqual(original_unresolved, {object_id: scene.objects[object_id].unresolved_skin.to_dict()
                                               for object_id in imported.object_ids})
        self.assertEqual(original_rig_transforms, {
            bone.id: (bone.rest_matrix, bone.inverse_bind_matrix, bone.source_bind_matrix,
                      bone.standard_reference_matrix, bone.joint_position_offset)
            for bone in rig.bones
        })
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fitted-source.nexus"
            save_scene_project(path, name="Ruth2 source fixture", scene=scene,
                               assets=imported.assets, media_types=imported.media_types,
                               source_documents=imported.source_documents)
            project = load_scene_project(path)
            reopened = project.scene
            self.assertEqual(original_unresolved, {
                object_id: reopened.objects[object_id].unresolved_skin.to_dict()
                for object_id in imported.object_ids
            })
            self.assertEqual(source.read_bytes(), project.metadata.read_asset(
                project.source_documents[0].asset_id))
            self.assertEqual({"634": 1.0}, reopened.skeletons[rig.id].avatar_shape_values)
        scene.set_avatar_shape(rig.id, {}, "female")
        self.assertEqual(baseline, {object_id: list(scene.objects[object_id].mesh.vertices)
                                   for object_id in imported.object_ids})
        # Driver values remain preserved and explicitly unevaluated without a
        # verified/approved Viewer collision baseline.
        scene.set_avatar_shape(rig.id, {"637": 0.5}, "female")
        driven_differences = [
            ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2) ** 0.5
            for object_id in imported.object_ids
            for a, b in zip(baseline[object_id], scene.objects[object_id].mesh.vertices)
        ]
        self.assertEqual(0, sum(value > 1e-10 for value in driven_differences))
        self.assertAlmostEqual(0.5, rig.avatar_shape_values["637"])
        scene.set_avatar_shape(rig.id, {"637": 0.5, "999001": 4.25}, "female")
        compatibility = shape_compatibility(rig)
        self.assertEqual("ambiguous", compatibility["collision_baseline"]["status"])
        self.assertGreaterEqual(len(compatibility["collision_effects_pending_baseline"]), 1)
        self.assertEqual(original_unresolved, {object_id: scene.objects[object_id].unresolved_skin.to_dict()
                                               for object_id in imported.object_ids})
        scene.set_avatar_shape(rig.id, {}, "female")
        self.assertEqual(baseline, {object_id: list(scene.objects[object_id].mesh.vertices)
                                   for object_id in imported.object_ids})


if __name__ == "__main__":
    unittest.main()
