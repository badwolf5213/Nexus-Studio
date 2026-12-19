# SPDX-License-Identifier: GPL-2.0-or-later
"""Export-only skin influence reduction, including the repository's real rig fixture."""

from __future__ import annotations

import copy
import math
import tempfile
import unittest
from pathlib import Path

try:
    import collada
    import numpy as np
except ImportError:
    collada = None
    np = None

from aurora_standalone.collada_export import export_collada, rigged_collada_preflight
from aurora_standalone.rigging import deformed_vertices
from aurora_standalone.scene import Scene
from aurora_standalone.scene_project import load_scene_project, save_scene_project
from aurora_standalone.task_control import TaskCancelled
from aurora_standalone.universal_import import import_asset
from aurora_standalone.viewport_render import _transform_point, _world_matrices
from aurora_standalone.weight_reduction import (
    WeightReductionError, analyze_weight_reduction, apply_weight_reduction_to_export_snapshot,
)


class WeightReductionTests(unittest.TestCase):
    def make_overweighted_scene(self):
        scene = Scene()
        mesh = scene.add_box("Weighted test garment", (1.0, 1.0, 1.0))
        rig = scene.create_classic_avatar_skeleton("Test rig")
        pelvis = next(bone for bone in rig.bones if bone.name == "mPelvis")
        torso = next(bone for bone in rig.bones if bone.name == "mTorso")
        chest = next(bone for bone in rig.bones if bone.name == "mChest")
        neck = next(bone for bone in rig.bones if bone.name == "mNeck")
        head = next(bone for bone in rig.bones if bone.name == "mHead")
        scene.bind_mesh(mesh.id, rig.id)
        mesh.skin_binding.weights = [
            {pelvis.id: .4, torso.id: .3, chest.id: .2, neck.id: .08, head.id: .02}
            for _ in mesh.mesh.vertices
        ]
        scene.validate()
        return scene, mesh, rig

    def test_reduction_is_deterministic_normalized_and_changes_only_export_copy(self):
        scene, mesh, _rig = self.make_overweighted_scene()
        original = copy.deepcopy(scene.objects[mesh.id].skin_binding.weights)
        first = analyze_weight_reduction(scene, (mesh.id,), displacement_tolerance=0.005)
        second = analyze_weight_reduction(scene, (mesh.id,), displacement_tolerance=0.005)
        self.assertEqual(first["weight_overrides"], second["weight_overrides"])
        self.assertEqual(original, scene.objects[mesh.id].skin_binding.weights)
        report = first["meshes"][0]
        self.assertEqual(len(mesh.mesh.vertices), report["affected_vertex_count"])
        proposed_rows = report["proposed_weights"]
        self.assertTrue(all(len(row) == 4 for row in proposed_rows))
        self.assertTrue(all(math.isclose(sum(row.values()), 1.0, abs_tol=1e-10) for row in proposed_rows))
        self.assertGreater(report["removed_influence_count"], 0)
        export_scene = Scene.from_dict(scene.to_dict())
        apply_weight_reduction_to_export_snapshot(export_scene, first)
        self.assertNotEqual(original, export_scene.objects[mesh.id].skin_binding.weights)
        self.assertEqual(original, scene.objects[mesh.id].skin_binding.weights)

    def test_cancel_and_stale_source_weights_fail_without_mutating_scene(self):
        scene, mesh, _rig = self.make_overweighted_scene()
        original = copy.deepcopy(mesh.skin_binding.weights)
        cancel = __import__("threading").Event()
        cancel.set()
        with self.assertRaises(TaskCancelled):
            analyze_weight_reduction(scene, (mesh.id,), cancel_event=cancel)
        mid_task_cancel = __import__("threading").Event()
        with self.assertRaises(TaskCancelled):
            analyze_weight_reduction(
                scene, (mesh.id,), cancel_event=mid_task_cancel,
                progress=lambda *_args: mid_task_cancel.set(),
            )
        report = analyze_weight_reduction(scene, (mesh.id,))
        export_scene = Scene.from_dict(scene.to_dict())
        export_scene.objects[mesh.id].skin_binding.weights[0][next(iter(original[0]))] = .39
        with self.assertRaisesRegex(WeightReductionError, "changed after the export preview"):
            apply_weight_reduction_to_export_snapshot(export_scene, report)
        self.assertEqual(original, scene.objects[mesh.id].skin_binding.weights)


@unittest.skipUnless(collada is not None, "install requirements-standalone-interchange-tests.txt")
class RealRigExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = Path(__file__).resolve().parents[2] / "Test Files" / "Aurora_Rig_03.blend"
        if not cls.source.exists():
            raise unittest.SkipTest("repository Aurora_Rig_03.blend fixture is unavailable")

    @staticmethod
    def _collect_joint_globals(node, parent_matrix, output):
        local = np.eye(4)
        for transform in getattr(node, "transforms", ()):
            if hasattr(transform, "matrix"):
                local = local @ np.asarray(transform.matrix, dtype=float)
        global_matrix = parent_matrix @ local
        xml_node = getattr(node, "xmlnode", None)
        if xml_node is not None and xml_node.get("sid"):
            output[xml_node.get("sid")] = global_matrix
        for child in getattr(node, "children", ()):
            if hasattr(child, "children"):
                RealRigExportTests._collect_joint_globals(child, global_matrix, output)

    def test_aurora_rig_03_export_only_reduction_and_independent_deformation(self):
        source_scene = Scene()
        imported = import_asset(self.source, source_scene)
        self.assertEqual("blend", imported.format)
        self.assertTrue(any("No documented Blender/Avastar rest_mat or bind_mat records were detected"
                            in warning for warning in imported.warnings))
        rig = next(iter(source_scene.skeletons.values()))
        object_ids = tuple(rig.bound_object_ids())
        self.assertEqual(208, len(rig.bones))
        self.assertEqual(19, len(object_ids))
        self.assertTrue(all(source_scene.objects[item].skin_binding is not None for item in object_ids))
        source_weights = {
            object_id: copy.deepcopy(source_scene.objects[object_id].skin_binding.weights)
            for object_id in object_ids
        }
        with tempfile.TemporaryDirectory() as project_folder:
            project_path = Path(project_folder) / "Aurora_Rig_03.nexus"
            save_scene_project(
                project_path, name="Aurora_Rig_03 export round trip", scene=source_scene,
                assets=imported.assets, media_types=imported.media_types,
                source_documents=imported.source_documents,
            )
            project = load_scene_project(project_path)
            working_scene = project.scene
            self.assertEqual(208, len(next(iter(working_scene.skeletons.values())).bones))
            self.assertEqual(1, len(project.source_documents))
            self.assertEqual(self.source.read_bytes(), project.metadata.read_asset(
                project.source_documents[0].asset_id, max_bytes=project.source_documents[0].size
            ))
            self.assertEqual(source_weights, {
                object_id: working_scene.objects[object_id].skin_binding.weights for object_id in object_ids
            })

        report = analyze_weight_reduction(working_scene, object_ids, displacement_tolerance=0.01)
        self.assertEqual(80, report["affected_vertex_count"])
        self.assertEqual(83, report["removed_influence_count"])
        self.assertLess(report["maximum_displacement_m"], 0.001)
        self.assertEqual(0, report["vertices_over_tolerance"])
        self.assertEqual(source_weights, {
            object_id: working_scene.objects[object_id].skin_binding.weights for object_id in object_ids
        })

        export_scene = Scene.from_dict(working_scene.to_dict())
        apply_weight_reduction_to_export_snapshot(export_scene, report)
        for object_id in object_ids:
            preflight = rigged_collada_preflight(export_scene, export_scene.objects[object_id], "sl_fitted")
            self.assertLessEqual(preflight["maximum_influences"], 4)
            self.assertLessEqual(preflight["mesh_joint_count"], 110)
            self.assertEqual(0, preflight["source_inverse_bind_count"])
            self.assertEqual(preflight["mesh_joint_count"], preflight["derived_inverse_bind_count"])
        self.assertEqual(source_weights, {
            object_id: working_scene.objects[object_id].skin_binding.weights for object_id in object_ids
        })

        with tempfile.TemporaryDirectory() as folder:
            dae_path = export_collada(Path(folder) / "Aurora_Rig_03_fitted.dae", export_scene,
                                      object_ids, target_profile="sl_fitted")
            document = collada.Collada(str(dae_path))
            self.assertEqual([], list(document.errors))
            controllers = list(document.controllers)
            self.assertEqual(19, len(controllers))
            self.assertEqual(19, len(document.geometries))
            skeleton_node = next(node for node in document.scene.nodes
                                 if getattr(node, "id", "") == "avatar-skeleton-0")
            parsed_rest = {}
            self._collect_joint_globals(skeleton_node, np.eye(4), parsed_rest)
            self.assertTrue(parsed_rest)

            # At bind pose, the independent parser's controller data must leave
            # the real exported mesh vertices in place.
            for controller in controllers:
                skin = controller
                names = list(skin.sourcebyid[skin.joint_source])
                positions_id = next(key for key in skin.geometry.sourceById if key.startswith("positions-"))
                positions = np.asarray(skin.geometry.sourceById[positions_id].data, dtype=float)
                weights = skin.sourcebyid[skin.weight_source].data.reshape(-1)
                object_index = int(skin.id.removeprefix("controller-"))
                object_id = object_ids[object_index]
                source_object = export_scene.objects[object_id]
                self.assertEqual(len(source_object.mesh.vertices), len(positions))
                self.assertEqual(len(source_object.mesh.faces),
                                 sum(primitive.npolygons for primitive in skin.geometry.primitives))
                bone_names = {bone.id: bone.name for bone in export_scene.skeletons[rig.id].bones}
                reconstructed = np.zeros_like(positions)
                for vertex_index, (joint_indexes, weight_indexes) in enumerate(
                        zip(skin.joint_index, skin.weight_index)):
                    parsed_row = {}
                    for joint_index, weight_index in zip(joint_indexes, weight_indexes):
                        name = names[int(joint_index)]
                        matrix = parsed_rest[name] @ np.asarray(skin.joint_matrices[name], dtype=float)
                        weight = float(weights[int(weight_index)])
                        parsed_row[name] = weight
                        reconstructed[vertex_index] += (matrix @ np.r_[positions[vertex_index], 1.0])[:3] * weight
                    expected_row = {bone_names[bone_id]: weight for bone_id, weight
                                    in source_object.skin_binding.weights[vertex_index].items()}
                    self.assertEqual(set(expected_row), set(parsed_row))
                    for name, expected_weight in expected_row.items():
                        self.assertAlmostEqual(expected_weight, parsed_row[name], delta=1e-7)
                self.assertTrue(np.allclose(reconstructed, positions, atol=3e-6, rtol=1e-6))
                self.assertTrue(all(int(row) <= 4 for row in skin.vcounts))
                self.assertTrue(all(sum(float(weights[int(index)]) for index in indexes) >= 0.99999
                                     for indexes in skin.weight_index))

            # Stress several source-rig joints at once. Compare the independently
            # parsed DAE's skinned vertices against the converted export snapshot.
            aggregate = {}
            for object_id in object_ids:
                for row in export_scene.objects[object_id].skin_binding.weights:
                    for bone_id, weight in row.items():
                        aggregate[bone_id] = aggregate.get(bone_id, 0.0) + weight
            bone_by_id = {bone.id: bone for bone in rig.bones}
            chosen = sorted(aggregate, key=lambda item: (-aggregate[item], bone_by_id[item].name, item))[:3]
            pose_specs = [((22.0, 0.0, 0.0),), ((0.0, 22.0, 0.0),), ((0.0, 0.0, 22.0),)]
            comparison_errors = []
            motion_amounts = []
            for pose_index, bone_id in enumerate(chosen):
                pose_rig = copy.deepcopy(export_scene.skeletons[rig.id])
                pose_bone = next(bone for bone in pose_rig.bones if bone.id == bone_id)
                pose_bone.pose_rotation_degrees = pose_specs[pose_index][0]
                posed_globals = {}
                rig_lookup = {bone.id: bone for bone in pose_rig.bones}
                for bone in pose_rig.bones:
                    if bone.name not in parsed_rest:
                        continue
                    parent = rig_lookup.get(bone.parent_id) if bone.parent_id else None
                    rest = parsed_rest[bone.name]
                    local_rest = np.linalg.inv(parsed_rest[parent.name]) @ rest if parent else rest
                    x, y, z = map(math.radians, bone.pose_rotation_degrees)
                    cx, sx, cy, sy, cz, sz = math.cos(x), math.sin(x), math.cos(y), math.sin(y), math.cos(z), math.sin(z)
                    rotation = np.asarray(((cz*cy, cz*sy*sx-sz*cx, cz*sy*cx+sz*sx, 0),
                                           (sz*cy, sz*sy*sx+cz*cx, sz*sy*cx-cz*sx, 0),
                                           (-sy, cy*sx, cy*cx, 0), (0, 0, 0, 1)))
                    delta = np.eye(4)
                    delta[:3, 3] = bone.pose_translation
                    local_pose = local_rest @ delta @ rotation
                    posed_globals[bone.name] = posed_globals[parent.name] @ local_pose if parent else local_pose

                pose_scene = Scene.from_dict(export_scene.to_dict())
                pose_scene.skeletons[rig.id] = pose_rig
                world_matrices = _world_matrices(pose_scene)
                for controller in controllers:
                    skin = controller
                    names = list(skin.sourcebyid[skin.joint_source])
                    positions_id = next(key for key in skin.geometry.sourceById if key.startswith("positions-"))
                    positions = np.asarray(skin.geometry.sourceById[positions_id].data, dtype=float)
                    weights = skin.sourcebyid[skin.weight_source].data.reshape(-1)
                    output = np.zeros_like(positions)
                    for vertex_index, (joint_indexes, weight_indexes) in enumerate(
                            zip(skin.joint_index, skin.weight_index)):
                        point = np.r_[positions[vertex_index], 1.0]
                        for joint_index, weight_index in zip(joint_indexes, weight_indexes):
                            name = names[int(joint_index)]
                            matrix = posed_globals[name] @ np.asarray(skin.joint_matrices[name], dtype=float)
                            output[vertex_index] += (matrix @ point)[:3] * float(weights[int(weight_index)])
                    object_index = int(skin.id.removeprefix("controller-"))
                    object_id = object_ids[object_index]
                    expected_local = deformed_vertices(
                        pose_rig, pose_scene.objects[object_id].skin_binding
                    )
                    world = world_matrices[object_id]
                    expected = np.asarray([_transform_point(world, point) for point in expected_local])
                    errors = np.linalg.norm(output - expected, axis=1)
                    comparison_errors.extend(errors.tolist())
                    motion_amounts.extend(np.linalg.norm(output - positions, axis=1).tolist())
            # The source model is only changed on detached copies for this
            # deformation pass. The real export scene remains in rest pose.
            self.assertLess(max(comparison_errors, default=0.0), 5e-6)
            self.assertGreater(max(motion_amounts, default=0.0), 1e-6)
            self.compatibility_metrics = {
                "independent_parser_vs_nexus_max_m": max(comparison_errors, default=0.0),
                "independent_parser_vs_nexus_mean_m": sum(comparison_errors) / max(1, len(comparison_errors)),
                "independent_parser_vs_nexus_rms_m": math.sqrt(
                    sum(value * value for value in comparison_errors) / max(1, len(comparison_errors))
                ),
                "independent_pose_motion_max_m": max(motion_amounts, default=0.0),
            }
            self.assertEqual(source_weights, {
                object_id: working_scene.objects[object_id].skin_binding.weights for object_id in object_ids
            })


if __name__ == "__main__":
    unittest.main()
