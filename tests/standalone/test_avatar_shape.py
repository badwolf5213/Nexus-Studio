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
        binding = SkinBinding(rig.id, [(1.0, 2.5, 4.0)], [{bone_id: 1.0}])

        self.assertEqual(((0.09, 0.08, 0.07), (0.0, 0.0, -0.05)),
                         effective_bone_effects(rig)["BELLY"])
        full = deformed_vertices(rig, binding)
        self.assertAlmostEqual(1.0, full[0][0], places=8)
        self.assertAlmostEqual(2.59, full[0][1], places=8)
        # IBM restores the imported rotated rest transform; Viewer target scale
        # is (.5+.09, 1+.08, 2+.07), with the position delta in parent space.
        self.assertAlmostEqual(3.985, full[0][2], places=8)

        rig.avatar_shape_values = {"634": 0.5}
        half = deformed_vertices(rig, binding)
        self.assertAlmostEqual(3.9925, half[0][2], places=8)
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
        binding = SkinBinding(rig.id, [(0.0, 0.0, 1.0)], [{bone_id: 1.0}])
        expected = {0.0: 1.0, 0.5: 1.01, 1.0: 1.02}
        for value, expected_z in expected.items():
            rig.avatar_shape_values = {"637": value}  # Viewer Body Fat -> Fat Torso (634).
            effect = effective_bone_effects(rig).get("BELLY", ((0.0, 0.0, 0.0), (0.0, 0.0, 0.0)))
            self.assertAlmostEqual(0.09 * value, effect[0][0], places=8)
            actual = deformed_vertices(rig, binding)[0][2]
            self.assertAlmostEqual(expected_z, actual, places=8)
            self.assertAlmostEqual(expected_z, deformed_vertices(rig, binding)[0][2], places=8)

    def test_shape_preview_refuses_sheared_basis_for_viewer_axis_scale(self):
        bone_id = str(uuid.uuid4())
        bone = Bone(bone_id, "BELLY", None, (0, 0, 0), (0, 0, 1),
                    rest_matrix=((1, 0.25, 0, 0), (0, 1, 0, 0),
                                 (0, 0, 1, 0), (0, 0, 0, 1)))
        rig = Skeleton(str(uuid.uuid4()), "Sheared fixture", bones=[bone],
                       avatar_shape_values={"634": 1.0})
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

    def test_real_aurora_rig_03_collision_volume_weighted_preview_and_reset(self):
        source = Path("Test Files/Aurora_Rig_03.blend")
        if not source.is_file():
            self.skipTest("supplied Aurora_Rig_03 fixture is unavailable")
        from aurora_standalone.universal_import import import_asset
        scene = Scene()
        import_asset(source, scene)
        rig = next(iter(scene.skeletons.values()))
        self.assertEqual((19, 208), (len(rig.bound_object_ids()), len(rig.bones)))
        original_weights = {object_id: [dict(row) for row in scene.objects[object_id].skin_binding.weights]
                            for object_id in rig.bound_object_ids()}
        original_rig_transforms = {
            bone.id: (bone.rest_matrix, bone.inverse_bind_matrix, bone.source_bind_matrix,
                      bone.standard_reference_matrix, bone.joint_position_offset)
            for bone in rig.bones
        }
        original_rest = {object_id: list(scene.objects[object_id].skin_binding.rest_vertices)
                         for object_id in rig.bound_object_ids()}
        baseline = {object_id: list(scene.objects[object_id].mesh.vertices)
                    for object_id in rig.bound_object_ids()}
        scene.set_avatar_shape(rig.id, {"634": 1.0}, "female")  # Viewer-defined Fat Torso volume effects.
        differences = [((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2) ** 0.5
                       for object_id in rig.bound_object_ids()
                       for a, b in zip(baseline[object_id], scene.objects[object_id].mesh.vertices)]
        self.assertGreater(sum(value > 1e-10 for value in differences), 1000)
        self.assertGreater(max(differences), 0.01)
        self.assertEqual(original_weights, {object_id: [dict(row) for row in scene.objects[object_id].skin_binding.weights]
                                           for object_id in rig.bound_object_ids()})
        self.assertEqual(original_rest, {object_id: list(scene.objects[object_id].skin_binding.rest_vertices)
                                         for object_id in rig.bound_object_ids()})
        self.assertEqual(original_rig_transforms, {
            bone.id: (bone.rest_matrix, bone.inverse_bind_matrix, bone.source_bind_matrix,
                      bone.standard_reference_matrix, bone.joint_position_offset)
            for bone in rig.bones
        })
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fitted-source.nexus"
            save_scene_project(path, name="Fitted source weights", scene=scene)
            reopened = load_scene_project(path).scene
            self.assertEqual(original_weights, {
                object_id: [dict(row) for row in reopened.objects[object_id].skin_binding.weights]
                for object_id in rig.bound_object_ids()
            })
            self.assertEqual({"634": 1.0}, reopened.skeletons[rig.id].avatar_shape_values)
        scene.set_avatar_shape(rig.id, {}, "female")
        self.assertEqual(baseline, {object_id: list(scene.objects[object_id].mesh.vertices)
                                   for object_id in rig.bound_object_ids()})
        # Official Body Fat driver 637 generates the directly represented
        # Fat Torso (634) and Fat Legs (635) parameter values.
        scene.set_avatar_shape(rig.id, {"637": 0.5}, "female")
        driven_differences = [
            ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2) ** 0.5
            for object_id in rig.bound_object_ids()
            for a, b in zip(baseline[object_id], scene.objects[object_id].mesh.vertices)
        ]
        self.assertGreater(sum(value > 1e-10 for value in driven_differences), 1000)
        self.assertAlmostEqual(0.5, rig.avatar_shape_values["637"])
        scene.set_avatar_shape(rig.id, {"637": 0.5, "999001": 4.25}, "female")
        compatibility = shape_compatibility(rig)
        self.assertGreaterEqual(compatibility["generated_driver_parameters"], 1)
        self.assertEqual(1, compatibility["preserved_unsupported_parameters"])
        self.assertEqual(original_weights, {object_id: [dict(row) for row in scene.objects[object_id].skin_binding.weights]
                                           for object_id in rig.bound_object_ids()})
        scene.set_avatar_shape(rig.id, {}, "female")
        self.assertEqual(baseline, {object_id: list(scene.objects[object_id].mesh.vertices)
                                   for object_id in rig.bound_object_ids()})


if __name__ == "__main__":
    unittest.main()
