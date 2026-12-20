# SPDX-License-Identifier: GPL-2.0-or-later
"""Real Ruth2 COLLADA controller-instance import regressions."""

from __future__ import annotations

import hashlib
import copy
import tempfile
import unittest
from collections import Counter
from pathlib import Path
import xml.etree.ElementTree as ElementTree

try:
    import collada
except ImportError:  # pragma: no cover - optional independent test parser
    collada = None

from aurora_standalone.collada_export import ColladaExportError, export_collada, rigged_collada_preflight
from aurora_standalone.scene import Scene, SceneError
from aurora_standalone.scene_project import load_scene_project, save_scene_project
from aurora_standalone.universal_import import import_asset
from aurora_standalone.collada_io import _transform_matrix
from aurora_standalone.rigging import (
    SkinBinding, Skeleton, Bone, collada_bind_pose_report, deformed_vertices,
    compose_rigid_affine_matrix, decompose_rigid_affine_matrix,
)
from aurora_standalone.task_control import TaskCancelled
from aurora_standalone.operations import OperationEngine


FIXTURES = Path(__file__).resolve().parents[2] / "Test Files"
DAES = ("Ruth2v4.dae", "Ruth2v4Body.dae")


def _minimal_skin_dae() -> str:
    return '''<COLLADA xmlns="http://www.collada.org/2005/11/COLLADASchema" version="1.4.1">
 <asset><unit meter="1"/><up_axis>Z_UP</up_axis></asset>
 <library_geometries><geometry id="g"><mesh>
  <source id="p"><float_array id="pa" count="9">0 0 0 1 0 0 0 1 0</float_array><technique_common><accessor source="#pa" count="3" stride="3"><param name="X" type="float"/><param name="Y" type="float"/><param name="Z" type="float"/></accessor></technique_common></source>
  <vertices id="v"><input semantic="POSITION" source="#p"/></vertices><triangles count="1"><input semantic="VERTEX" source="#v" offset="0"/><p>0 1 2</p></triangles>
 </mesh></geometry></library_geometries>
 <library_controllers><controller id="skin"><skin source="#g"><bind_shape_matrix>1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1</bind_shape_matrix>
  <source id="j"><Name_array id="ja" count="1">Root</Name_array><technique_common><accessor source="#ja" count="1" stride="1"><param name="JOINT" type="Name"/></accessor></technique_common></source>
  <source id="ib"><float_array id="iba" count="16">1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1</float_array><technique_common><accessor source="#iba" count="1" stride="16"><param name="TRANSFORM" type="float4x4"/></accessor></technique_common></source>
  <source id="w"><float_array id="wa" count="1">1</float_array><technique_common><accessor source="#wa" count="1" stride="1"><param name="WEIGHT" type="float"/></accessor></technique_common></source>
  <joints><input semantic="JOINT" source="#j"/><input semantic="INV_BIND_MATRIX" source="#ib"/></joints>
  <vertex_weights count="3"><input semantic="JOINT" source="#j" offset="0"/><input semantic="WEIGHT" source="#w" offset="1"/><vcount>1 1 1</vcount><v>0 0 0 0 0 0</v></vertex_weights>
 </skin></controller></library_controllers>
 <library_visual_scenes><visual_scene id="vs"><node id="SceneRoot"><node id="Armature"><node id="Root" name="Root" sid="Root" type="JOINT"><matrix>1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1</matrix></node></node></node><node id="mesh"><instance_controller url="#skin"><skeleton>#Root</skeleton></instance_controller></node></visual_scene></library_visual_scenes>
 <scene><instance_visual_scene url="#vs"/></scene></COLLADA>'''


@unittest.skipUnless(collada is not None, "install requirements-standalone-interchange-tests.txt")
class Ruth2ColladaControllerImportTests(unittest.TestCase):
    def test_synthetic_controller_instance_resolves_source_geometry_and_bakes_node_transform(self):
        document = '''<?xml version="1.0"?>
<COLLADA xmlns="http://www.collada.org/2005/11/COLLADASchema" version="1.4.1">
 <asset><unit meter="0.5"/><up_axis>Y_UP</up_axis></asset>
 <library_geometries><geometry id="g" name="garment"><mesh>
  <source id="p"><float_array id="pa" count="9">0 0 0 1 0 0 0 0 1</float_array><technique_common><accessor source="#pa" count="3" stride="3"><param name="X" type="float"/><param name="Y" type="float"/><param name="Z" type="float"/></accessor></technique_common></source>
  <source id="u"><float_array id="ua" count="6">0 0 1 0 0 1</float_array><technique_common><accessor source="#ua" count="3" stride="2"><param name="S" type="float"/><param name="T" type="float"/></accessor></technique_common></source>
  <vertices id="v"><input semantic="POSITION" source="#p"/></vertices>
  <triangles count="1" material="cloth"><input semantic="VERTEX" source="#v" offset="0"/><input semantic="TEXCOORD" source="#u" offset="1" set="0"/><p>0 0 1 1 2 2</p></triangles>
 </mesh></geometry></library_geometries>
 <library_controllers><controller id="skin"><skin source="#g"><bind_shape_matrix>1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1</bind_shape_matrix>
  <source id="jn"><Name_array id="jns" count="1">Root</Name_array><technique_common><accessor source="#jns" count="1" stride="1"><param name="JOINT" type="Name"/></accessor></technique_common></source>
  <source id="ib"><float_array id="iba" count="16">1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1</float_array><technique_common><accessor source="#iba" count="1" stride="16"><param name="TRANSFORM" type="float4x4"/></accessor></technique_common></source>
  <source id="wt"><float_array id="wta" count="1">1</float_array><technique_common><accessor source="#wta" count="1" stride="1"><param name="WEIGHT" type="float"/></accessor></technique_common></source>
  <joints><input semantic="JOINT" source="#jn"/><input semantic="INV_BIND_MATRIX" source="#ib"/></joints><vertex_weights count="3"><input semantic="JOINT" source="#jn" offset="0"/><input semantic="WEIGHT" source="#wt" offset="1"/><vcount>1 1 1</vcount><v>0 0 0 0 0 0</v></vertex_weights>
 </skin></controller></library_controllers>
 <library_effects><effect id="fx"><profile_COMMON><technique sid="common"><lambert><diffuse><color>0.2 0.4 0.6 1</color></diffuse></lambert></technique></profile_COMMON></effect></library_effects>
 <library_materials><material id="mat" name="Cloth"><instance_effect url="#fx"/></material></library_materials>
 <library_visual_scenes><visual_scene id="vs"><node id="Armature"><node id="Root" name="Root" sid="Root" type="JOINT"><matrix>1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1</matrix></node></node><node id="cloth-node" name="Test Garment"><translate>2 3 4</translate><instance_controller url="#skin"><skeleton>#Armature</skeleton><bind_material><technique_common><instance_material symbol="cloth" target="#mat"/></technique_common></bind_material></instance_controller></node></visual_scene></library_visual_scenes>
 <scene><instance_visual_scene url="#vs"/></scene>
</COLLADA>'''


        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "controller-instance.dae"
            source.write_text(document, encoding="utf-8")
            scene = Scene()
            result = import_asset(source, scene)
        obj = scene.objects[result.object_ids[0]]
        self.assertEqual("Test Garment", obj.name)
        self.assertEqual((1.0, -2.0, 1.5), obj.mesh.vertices[0])
        self.assertEqual("UVMap", obj.mesh.active_uv_map)
        self.assertEqual([(0.0, 0.0), (1.0, 0.0), (0.0, 1.0)], obj.mesh.uv_maps["UVMap"][0])
        self.assertEqual("Cloth", scene.materials[obj.material_id].name)
        self.assertEqual("Armature", obj.source_metadata["controller"]["skeleton_refs"][0])
        self.assertIsNone(obj.skin_binding)
        self.assertEqual("blocked", obj.collada_skin_controller.review_status)
        self.assertIn("Z_UP meter", " ".join(obj.collada_skin_controller.review_blockers))
        self.assertIsNone(obj.unresolved_skin)

    def test_matrix_transform_component_order_matches_collada_accessors(self):
        class MatrixNode:
            def __iter__(self):
                class Element:
                    tag = "matrix"
                    text = "1 0 0 3 0 1 0 4 0 0 1 5 0 0 0 1"
                return iter((Element(),))
        matrix = _transform_matrix(MatrixNode())
        self.assertEqual((3.0, 4.0, 5.0), tuple(matrix[row][3] for row in range(3)))

    def test_missing_controller_geometry_reference_fails_without_mutating_existing_scene(self):
        document = '''<COLLADA xmlns="http://www.collada.org/2005/11/COLLADASchema" version="1.4.1">
 <library_geometries><geometry id="g"><mesh>
  <source id="p"><float_array id="pa" count="9">0 0 0 1 0 0 0 1 0</float_array><technique_common><accessor source="#pa" count="3" stride="3"><param name="X" type="float"/><param name="Y" type="float"/><param name="Z" type="float"/></accessor></technique_common></source>
  <vertices id="v"><input semantic="POSITION" source="#p"/></vertices><triangles count="1"><input semantic="VERTEX" source="#v" offset="0"/><p>0 1 2</p></triangles>
 </mesh></geometry></library_geometries>
 <library_controllers><controller id="skin"><skin source="#missing"/></controller></library_controllers>
 <library_visual_scenes><visual_scene id="vs"><node id="mesh"><instance_controller url="#skin"/></node></visual_scene></library_visual_scenes>
 <scene><instance_visual_scene url="#vs"/></scene></COLLADA>'''
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "bad-controller.dae"
            source.write_text(document, encoding="utf-8")
            scene = Scene()
            scene.add_box("Keep", (1, 1, 1))
            before = scene.to_dict()
            with self.assertRaisesRegex(ValueError, "missing source geometry"):
                import_asset(source, scene)
        self.assertEqual(before, scene.to_dict())

    def test_truncated_counts_and_out_of_range_controller_indices_fail_atomically(self):
        base = _minimal_skin_dae()
        malformed = (
            (base.replace('vertex_weights count="3"', 'vertex_weights count="4"'),
             "does not match the controller's source geometry"),
            (base.replace('<v>0 0 0 0 0 0</v>', '<v>0 0 0 0 0</v>'),
             "index array length does not match"),
            (base.replace('<v>0 0 0 0 0 0</v>', '<v>0 0 0 0 3 0</v>'),
             "out-of-range joint or weight"),
            (base.replace('count="16">1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1',
                          'count="15">1 0 0 0 0 1 0 0 0 0 1 0 0 0 0'),
             "accessor exceeds its source array"),
        )
        for document, expected in malformed:
            with self.subTest(expected=expected), tempfile.TemporaryDirectory() as directory:
                source = Path(directory) / "malformed-controller.dae"
                source.write_text(document, encoding="utf-8")
                scene = Scene()
                scene.add_box("Keep", (1, 1, 1))
                before = scene.to_dict()
                with self.assertRaisesRegex(ValueError, expected):
                    import_asset(source, scene)
                self.assertEqual(before, scene.to_dict())

    def test_valid_synthetic_controller_is_reviewable_but_stale_preview_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "valid-controller.dae"
            source.write_text(_minimal_skin_dae(), encoding="utf-8")
            scene = Scene()
            result = import_asset(source, scene)
        obj = scene.objects[result.object_ids[0]]
        skeleton = next(iter(scene.skeletons.values()))
        self.assertIsNone(obj.skin_binding)
        self.assertEqual("ready_for_creator_review", obj.collada_skin_controller.review_status)
        bone_ids = [skeleton.bones[0].id]
        _binding, report = scene.unresolved_skin_candidate(obj.id, skeleton.id, 0, bone_ids)
        before = report["fingerprint"]
        obj.collada_skin_controller.weight_values[0] = 0.5
        with self.assertRaisesRegex(ValueError, "changed after preview"):
            scene.resolve_unresolved_skin(obj.id, skeleton.id, 0, bone_ids, before)
        self.assertIsNone(obj.skin_binding)

    def test_real_ruth2_daes_parse_controller_arrays_and_remain_unbound(self):
        expected = {
            "Ruth2v4.dae": (10708, 21306, 7),
            "Ruth2v4Body.dae": (6227, 12338, 5),
        }
        for filename in DAES:
            with self.subTest(filename=filename):
                source = FIXTURES / filename
                independent = collada.Collada(str(source))
                scene = Scene()
                imported = import_asset(source, scene)
                self.assertEqual(1, len(imported.object_ids))
                obj = scene.objects[imported.object_ids[0]]
                vertex_count, face_count, material_count = expected[filename]
                self.assertEqual(vertex_count, len(obj.mesh.vertices))
                self.assertEqual(face_count, len(obj.mesh.faces))
                self.assertEqual("UVMap", obj.mesh.active_uv_map)
                self.assertEqual(material_count, len(scene.materials))
                self.assertEqual(face_count, len(obj.mesh.face_material_ids))
                self.assertEqual(1, len(independent.controllers))
                controller = independent.controllers[0]
                source_meta = obj.source_metadata
                self.assertEqual("parsed_unbound", source_meta["controller"]["status"])
                self.assertEqual(controller.id, source_meta["controller"]["id"])
                self.assertEqual(controller.geometry.id, source_meta["controller"]["source_geometry_id"])
                self.assertEqual(vertex_count, source_meta["controller"]["vertex_weight_vertex_count"])
                self.assertEqual(103, source_meta["controller"]["joint_count"])
                controller_data = obj.collada_skin_controller
                self.assertEqual("ready_for_creator_review", controller_data.review_status)
                self.assertEqual(list(controller.joint_matrices.keys()), controller_data.joint_names)
                self.assertEqual(26, len(controller_data.skeleton_refs))
                self.assertEqual(103, len(scene.skeletons[next(iter(scene.skeletons))].bones))
                imported_rig = next(iter(scene.skeletons.values()))
                self.assertTrue(all(bone.inverse_bind_source == "source"
                                    and bone.rest_transform_source == "source"
                                    for bone in imported_rig.bones))
                self.assertEqual(list(controller.bind_shape_matrix.reshape(-1)),
                                 controller_data.bind_shape_matrix)
                import numpy as np
                np.testing.assert_allclose(
                    np.asarray(controller_data.weight_values), controller.weights.data.reshape(-1), atol=1e-7
                )
                for name, actual in zip(controller_data.joint_names, controller_data.inverse_bind_matrices):
                    np.testing.assert_allclose(np.asarray(actual).reshape((4, 4)),
                                               controller.joint_matrices[name], atol=1e-6)
                self.assertEqual(len(controller.vcounts), len(controller_data.vertex_weight_indices))
                for index, row in enumerate(controller_data.vertex_weight_indices):
                    self.assertEqual(int(controller.vcounts[index]), len(row))
                    expected_row = [[int(joint), int(weight)]
                                    for joint, weight in zip(controller.joint_index[index],
                                                             controller.weight_index[index])]
                    self.assertEqual(expected_row, row)
                self.assertEqual("controller_instance", obj.unresolved_skin.source_linkage)
                self.assertEqual(controller_data.joint_names, obj.unresolved_skin.group_maps[0])
                self.assertIsNone(obj.skin_binding)
                self.assertIn("pending explicit approval", " ".join(imported.warnings))
                with self.assertRaisesRegex(ColladaExportError, "creator approval"):
                    rigged_collada_preflight(scene, obj)

    def test_real_body_controller_bind_context_allows_explicit_binding_without_invented_override(self):
        source = FIXTURES / "Ruth2v4Body.dae"
        scene = Scene()
        imported = import_asset(source, scene)
        obj = scene.objects[imported.object_ids[0]]
        original_controller = obj.collada_skin_controller.to_dict()
        skeleton = next(iter(scene.skeletons.values()))
        bone_ids_by_name = {bone.name.casefold(): bone.id for bone in skeleton.bones}
        bone_ids = [bone_ids_by_name.get(name.casefold()) for name in obj.unresolved_skin.group_maps[0]]
        _binding, report = scene.unresolved_skin_candidate(obj.id, skeleton.id, 0, bone_ids)
        self.assertTrue(report["evidence"]["eligible_for_explicit_approval"])
        scene.resolve_unresolved_skin(obj.id, skeleton.id, 0, bone_ids, report["fingerprint"])
        self.assertIsNotNone(obj.skin_binding)
        self.assertEqual("user_approved_import", obj.skin_binding.binding_origin)
        self.assertEqual(103, len(obj.skin_binding.controller_bind_globals))
        self.assertEqual(original_controller, obj.collada_skin_controller.to_dict())
        self.assertEqual(0, scene.collada_bind_override_review(obj.id, skeleton.id)["required_override_count"])
        self.assertTrue(rigged_collada_preflight(scene, obj, "opensim_custom")["structural_checks_passed"])
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "ruth2-approved.nexus"
            save_scene_project(project, name="Ruth2 controller", scene=scene,
                               assets=imported.assets, media_types=imported.media_types,
                               source_documents=imported.source_documents)
            reopened = load_scene_project(project).scene
            restored = reopened.objects[obj.id]
            self.assertEqual(obj.skin_binding.controller_bind_globals,
                             restored.skin_binding.controller_bind_globals)
            restored_rig = reopened.skeletons[skeleton.id]
            self.assertEqual(skeleton.to_dict(), restored_rig.to_dict())
            output = Path(directory) / "ruth2-roundtrip.dae"
            export_collada(output, reopened, (obj.id,), assets=imported.assets,
                           target_profile="opensim_custom")
            exported = collada.Collada(str(output)).controllers[0]
            self.assertEqual(obj.collada_skin_controller.joint_names,
                             [str(name) for name in exported.joint_matrices])
            for name, expected in zip(obj.collada_skin_controller.joint_names,
                                      obj.collada_skin_controller.inverse_bind_matrices):
                import numpy as np
                np.testing.assert_allclose(exported.joint_matrices[name],
                                           np.asarray(expected).reshape((4, 4)), atol=1e-6)

    @unittest.skipUnless(collada is not None, "install requirements-standalone-interchange-tests.txt")
    def test_real_ruth2_approved_untouched_controllers_round_trip_byte_exactly(self):
        """An approved source controller round-trips without reinterpretation or palette loss."""
        for filename in DAES:
            with self.subTest(filename=filename), tempfile.TemporaryDirectory() as directory:
                source = FIXTURES / filename
                source_bytes = source.read_bytes()
                scene = Scene()
                imported = import_asset(source, scene)
                obj = scene.objects[imported.object_ids[0]]
                rig = next(item for item in scene.skeletons.values()
                           if item.profile_id == "collada_controller_import")
                bone_ids_by_name = {bone.name.casefold(): bone.id for bone in rig.bones}
                mapping = [bone_ids_by_name.get(name.casefold())
                           for name in obj.unresolved_skin.group_maps[0]]
                candidate, report = scene.unresolved_skin_candidate(obj.id, rig.id, 0, mapping)
                self.assertTrue(report["evidence"]["eligible_for_explicit_approval"])
                scene.resolve_unresolved_skin(obj.id, rig.id, 0, mapping, report["fingerprint"])
                self.assertEqual(candidate.weights, obj.skin_binding.weights)
                self.assertEqual(103, len(obj.skin_binding.controller_bind_globals))

                project = Path(directory) / "roundtrip.nexus"
                save_scene_project(project, name="Ruth2 DAE roundtrip", scene=scene,
                                   assets=imported.assets, media_types=imported.media_types,
                                   source_documents=imported.source_documents)
                reopened = load_scene_project(project)
                restored = reopened.scene.objects[obj.id]
                self.assertEqual(obj.collada_skin_controller.to_dict(),
                                 restored.collada_skin_controller.to_dict())
                self.assertEqual(obj.skin_binding.to_dict(), restored.skin_binding.to_dict())

                output = Path(directory) / "roundtrip.dae"
                source_id = restored.source_metadata["source_document_asset_id"]
                attached_assets = {source_id: reopened.metadata.read_asset(source_id)}
                export_collada(output, reopened.scene, (obj.id,), assets=attached_assets,
                               target_profile="opensim_custom")
                self.assertEqual(source_bytes, output.read_bytes())
                parsed = collada.Collada(str(output))
                self.assertEqual(103, len(parsed.controllers[0].joint_matrices))
                self.assertEqual(len(obj.mesh.vertices), len(parsed.controllers[0].joint_index))
                self.assertEqual(len(obj.collada_skin_controller.vertex_weight_indices),
                                 len(parsed.controllers[0].joint_index))

    @unittest.skipUnless(collada is not None, "install requirements-standalone-interchange-tests.txt")
    def test_real_ruth2_edited_controller_uses_normal_export_path(self):
        """Exercise serializer output after one editable weight-row change per real controller."""
        import numpy as np

        namespace = {"c": "http://www.collada.org/2005/11/COLLADASchema"}
        for filename in DAES:
            with self.subTest(filename=filename), tempfile.TemporaryDirectory() as directory:
                source_path = FIXTURES / filename
                fixture_bytes = source_path.read_bytes()
                scene = Scene()
                imported = import_asset(source_path, scene)
                obj = scene.objects[imported.object_ids[0]]
                rig = next(item for item in scene.skeletons.values()
                           if item.profile_id == "collada_controller_import")
                controller = obj.collada_skin_controller
                source_controller_data = controller.to_dict()
                bone_by_name = {bone.name.casefold(): bone for bone in rig.bones}
                mapping = [bone_by_name[name.casefold()].id for name in obj.unresolved_skin.group_maps[0]]
                candidate, report = scene.unresolved_skin_candidate(obj.id, rig.id, 0, mapping)
                scene.resolve_unresolved_skin(obj.id, rig.id, 0, mapping, report["fingerprint"])
                binding = obj.skin_binding
                original_rows = copy.deepcopy(binding.weights)
                original_geometry = list(binding.rest_vertices)
                # The shared numerical copy/paste service accepts the same
                # explicitly reviewed controller binding without rewriting its
                # preserved source baseline.
                scene.apply_skin_weight_rows(obj.id, {0: copy.deepcopy(original_rows[0])})
                self.assertEqual(original_rows, binding.weights)
                self.assertEqual(original_rows, binding.source_weights)
                vertex_index = next(index for index, row in enumerate(binding.weights) if len(row) == 2)
                edited_bone = next(iter(binding.weights[vertex_index]))
                before_weight = binding.weights[vertex_index][edited_bone]
                target_weight = before_weight + 0.01 if before_weight <= 0.98 else before_weight - 0.01
                engine = OperationEngine(scene)
                engine.execute("edit_skin_weights", {
                    "object_id": obj.id, "skeleton_id": rig.id, "bone_id": edited_bone,
                    "vertex_indices": [vertex_index], "mode": "replace", "value": target_weight,
                    "strength": 1.0,
                })
                edited_rows = copy.deepcopy(binding.weights)
                self.assertNotEqual(original_rows[vertex_index], edited_rows[vertex_index])
                self.assertTrue(all(original_rows[index] == edited_rows[index]
                                    for index in range(len(original_rows)) if index != vertex_index))
                self.assertAlmostEqual(1.0, sum(edited_rows[vertex_index].values()), delta=1e-12)
                self.assertLessEqual(len(edited_rows[vertex_index]), 4)
                self.assertEqual(source_controller_data, controller.to_dict())
                self.assertEqual(original_rows, binding.source_weights)

                project = Path(directory) / "edited.nexus"
                save_scene_project(project, name="Edited Ruth2 controller", scene=scene,
                                   assets=imported.assets, media_types=imported.media_types,
                                   source_documents=imported.source_documents)
                reopened = load_scene_project(project)
                reopened_scene = reopened.scene
                reopened_obj = reopened_scene.objects[obj.id]
                reopened_rig = reopened_scene.skeletons[rig.id]
                self.assertEqual(edited_rows, reopened_obj.skin_binding.weights)
                self.assertEqual(source_controller_data, reopened_obj.collada_skin_controller.to_dict())
                attached_source_id = reopened_obj.source_metadata["source_document_asset_id"]
                attached_assets = {attached_source_id: reopened.metadata.read_asset(attached_source_id)}
                self.assertEqual(fixture_bytes, attached_assets[attached_source_id])

                output_path = Path(directory) / "edited.dae"
                export_collada(output_path, reopened_scene, (obj.id,), assets=attached_assets,
                               target_profile="opensim_custom")
                self.assertNotEqual(fixture_bytes, output_path.read_bytes(),
                                    "edited controller must bypass byte-preserving source passthrough")
                exported_doc = collada.Collada(str(output_path))
                self.assertEqual(1, len(exported_doc.controllers))
                exported_controller = exported_doc.controllers[0]
                exported_names = [str(name) for name in exported_controller.joint_matrices]
                self.assertEqual(controller.joint_names, exported_names)
                self.assertEqual(103, len(exported_names))

                for name, source_matrix in zip(controller.joint_names, controller.inverse_bind_matrices):
                    np.testing.assert_allclose(
                        exported_controller.joint_matrices[name], np.asarray(source_matrix).reshape((4, 4)),
                        rtol=0.0, atol=1e-6,
                    )

                expected_rows = reopened_obj.skin_binding.weights
                exported_palette = np.asarray(exported_controller.weight_joints.data).reshape(-1)
                exported_values = np.asarray(exported_controller.weights.data, dtype=float).reshape(-1)
                max_weight_error = 0.0
                name_by_id = {bone.id: bone.name for bone in reopened_rig.bones}
                for index, expected in enumerate(expected_rows):
                    expected_by_name = {name_by_id[bone_id]: weight for bone_id, weight in expected.items()}
                    actual = {}
                    for joint_index, weight_index in zip(exported_controller.joint_index[index],
                                                         exported_controller.weight_index[index]):
                        name = str(exported_palette[int(joint_index)])
                        actual[name] = actual.get(name, 0.0) + float(exported_values[int(weight_index)])
                    self.assertEqual(set(expected_by_name), set(actual))
                    max_weight_error = max(max_weight_error,
                                           max(abs(expected_by_name[name] - actual[name])
                                               for name in expected_by_name))
                self.assertLessEqual(max_weight_error, 5e-8)
                self.assertGreater(abs(expected_rows[vertex_index][edited_bone]
                                        - original_rows[vertex_index][edited_bone]), 0.009)

                output_root = ElementTree.parse(output_path).getroot()
                output_visual = output_root.find(".//c:visual_scene", namespace)
                output_joint_locals = {}
                output_joint_parents = {}
                output_joint_ids = {}

                def collect_joint_nodes(node, parent_sid=None, parent_matrix=np.identity(4)):
                    node_type = node.get("type")
                    current_sid = node.get("sid") if node_type == "JOINT" else parent_sid
                    current_matrix = parent_matrix
                    if node_type == "JOINT":
                        matrix_node = node.find("c:matrix", namespace)
                        local_matrix = np.asarray([float(value) for value in matrix_node.text.split()]).reshape((4, 4))
                        current_matrix = parent_matrix @ local_matrix
                        output_joint_locals[current_sid] = local_matrix
                        output_joint_parents[current_sid] = parent_sid
                        output_joint_ids[node.get("id")] = current_sid
                    for child in node.findall("c:node", namespace):
                        collect_joint_nodes(child, current_sid, current_matrix)

                for node in output_visual.findall("c:node", namespace):
                    collect_joint_nodes(node)
                expected_parents = {
                    bone.name: (next((parent.name for parent in reopened_rig.bones
                                      if parent.id == bone.parent_id), None))
                    for bone in reopened_rig.bones if bone.name in set(controller.joint_names)
                }
                self.assertEqual(set(controller.joint_names), set(output_joint_locals))
                self.assertEqual(expected_parents, output_joint_parents)
                controller_instance = output_root.find(".//c:instance_controller", namespace)
                skeleton_refs = [item.text.strip().lstrip("#")
                                 for item in controller_instance.findall("c:skeleton", namespace)]
                self.assertTrue(skeleton_refs)
                self.assertTrue(all(reference in output_joint_ids for reference in skeleton_refs))

                actual_positions = [tuple(map(float, point))
                                    for primitive in exported_doc.geometries[0].primitives
                                    for point in primitive.vertex[primitive.vertex_index].reshape((-1, 3))]
                expected_positions = [original_geometry[index]
                                      for face in reopened_obj.mesh.faces for index in face]
                self.assertEqual(len(expected_positions), len(actual_positions))
                np.testing.assert_allclose(actual_positions, expected_positions, rtol=0.0, atol=2e-6)
                actual_uvs = [tuple(map(float, uv))
                              for primitive in exported_doc.geometries[0].primitives
                              for uv in primitive.texcoordset[0][primitive.texcoord_indexset[0]].reshape((-1, 2))]
                expected_uvs = [uv for face in reopened_obj.mesh.uv_maps["UVMap"] for uv in face]
                self.assertEqual(len(expected_uvs), len(actual_uvs))
                np.testing.assert_allclose(actual_uvs, expected_uvs, rtol=0.0, atol=1e-6)
                self.assertEqual(len(scene.materials), len(exported_doc.materials))
                self.assertEqual(sorted(material.name for material in scene.materials.values()),
                                 sorted(material.name for material in exported_doc.materials))
                material_nodes = {
                    item.get("symbol"): item.get("target", "").lstrip("#")
                    for item in controller_instance.findall(
                        "c:bind_material/c:technique_common/c:instance_material", namespace)
                }
                materials_by_id = {
                    item.get("id"): item.get("name")
                    for item in output_root.findall("c:library_materials/c:material", namespace)
                }
                actual_material_faces = Counter()
                for primitive in exported_doc.geometries[0].primitives:
                    actual_material_faces[materials_by_id[material_nodes[primitive.material]]] += len(primitive)
                expected_material_faces = Counter(
                    scene.materials[material_id].name for material_id in reopened_obj.mesh.face_material_ids
                    if material_id is not None
                )
                self.assertEqual(expected_material_faces, actual_material_faces)

                diagnostic_rig = copy.deepcopy(reopened_rig)
                pelvis = next(bone for bone in diagnostic_rig.bones if bone.name == "PELVIS")
                pelvis.pose_rotation_degrees = (0.0, 0.0, 15.0)
                expected_deformed = __import__("aurora_standalone.rigging", fromlist=["deformed_vertices"])
                expected_vertices = expected_deformed.deformed_vertices(diagnostic_rig,
                                                                          reopened_obj.skin_binding)
                neutral_global = {}

                def unposed_global(name):
                    if name in neutral_global:
                        return neutral_global[name]
                    parent = output_joint_parents[name]
                    local = output_joint_locals[name]
                    matrix = unposed_global(parent) @ local if parent else local
                    neutral_global[name] = matrix
                    return matrix

                for name in controller.joint_names:
                    unposed_global(name)
                output_inverse_binds = {name: np.asarray(matrix, dtype=float)
                                        for name, matrix in exported_controller.joint_matrices.items()}
                neutral_bind_errors = [float(np.max(np.abs(neutral_global[name] @ output_inverse_binds[name]
                                                            - np.identity(4))))
                                       for name in controller.joint_names]
                self.assertLessEqual(max(neutral_bind_errors), 1e-6)
                output_global = {}

                def posed_global(name, parent_name=None):
                    if name in output_global:
                        return output_global[name]
                    parent = output_joint_parents[name]
                    local = output_joint_locals[name]
                    if name == "PELVIS":
                        angle = np.radians(15.0)
                        rotation = np.asarray([[np.cos(angle), -np.sin(angle), 0.0, 0.0],
                                               [np.sin(angle), np.cos(angle), 0.0, 0.0],
                                               [0.0, 0.0, 1.0, 0.0], [0.0, 0.0, 0.0, 1.0]])
                        local = local @ rotation
                    matrix = posed_global(parent) @ local if parent else local
                    output_global[name] = matrix
                    return matrix

                for name in controller.joint_names:
                    posed_global(name)
                independently_deformed = []
                for index, point in enumerate(original_geometry):
                    expected_point = np.zeros(3)
                    for bone_id, weight in expected_rows[index].items():
                        name = name_by_id[bone_id]
                        matrix = output_global[name] @ output_inverse_binds[name]
                        expected_point += (matrix @ np.asarray((*point, 1.0)))[:3] * weight
                    independently_deformed.append(expected_point)
                np.testing.assert_allclose(independently_deformed, expected_vertices, rtol=0.0, atol=1e-5)

                self.assertTrue(engine.undo())
                self.assertEqual(original_rows, scene.objects[obj.id].skin_binding.weights)
                self.assertEqual(source_controller_data,
                                 scene.objects[obj.id].collada_skin_controller.to_dict())
                self.assertTrue(engine.redo())
                self.assertEqual(edited_rows, scene.objects[obj.id].skin_binding.weights)
                engine.execute("restore_original_skin_weights", {
                    "object_id": obj.id, "skeleton_id": rig.id,
                })
                self.assertEqual(original_rows, scene.objects[obj.id].skin_binding.weights)
                self.assertEqual(source_controller_data,
                                 scene.objects[obj.id].collada_skin_controller.to_dict())
                self.assertTrue(engine.undo())
                self.assertEqual(edited_rows, scene.objects[obj.id].skin_binding.weights)
                self.assertEqual(fixture_bytes, source_path.read_bytes())

    def test_approved_controller_weight_edit_rejects_stale_source_rows(self):
        source_path = FIXTURES / "Ruth2v4Body.dae"
        scene = Scene()
        imported = import_asset(source_path, scene)
        obj = scene.objects[imported.object_ids[0]]
        rig = next(item for item in scene.skeletons.values()
                   if item.profile_id == "collada_controller_import")
        mapping = [{bone.name.casefold(): bone.id for bone in rig.bones}[name.casefold()]
                   for name in obj.unresolved_skin.group_maps[0]]
        _candidate, report = scene.unresolved_skin_candidate(obj.id, rig.id, 0, mapping)
        scene.resolve_unresolved_skin(obj.id, rig.id, 0, mapping, report["fingerprint"])
        original_editable = copy.deepcopy(obj.skin_binding.weights)
        original_source = copy.deepcopy(obj.skin_binding.source_weights)
        original_controller = copy.deepcopy(obj.collada_skin_controller.to_dict())
        obj.collada_skin_controller.inverse_bind_matrices[0][3] += 0.0001
        with self.assertRaisesRegex(SceneError, "controller changed after approval"):
            scene.edit_skin_weights(obj.id, [0], rig.bones[0].id, "add", 0.01)
        self.assertEqual(original_editable, obj.skin_binding.weights)
        self.assertEqual(original_source, obj.skin_binding.source_weights)
        obj.collada_skin_controller.inverse_bind_matrices[0][3] -= 0.0001
        self.assertEqual(original_controller, obj.collada_skin_controller.to_dict())

    def test_real_ruth2_geometry_uv_and_material_round_trip_is_independently_parseable(self):
        for filename in DAES:
            with self.subTest(filename=filename), tempfile.TemporaryDirectory() as directory:
                source = FIXTURES / filename
                scene = Scene()
                imported = import_asset(source, scene)
                static_scene = Scene.from_dict(scene.to_dict())
                obj = static_scene.objects[imported.object_ids[0]]
                output = Path(directory) / "static-geometry.dae"
                # This explicit test conversion strips only the opaque source
                # controller annotation; the production rigged path remains blocked.
                obj.source_metadata = None
                obj.collada_skin_controller = None
                obj.unresolved_skin = None
                export_collada(output, static_scene, (obj.id,))
                parsed = collada.Collada(str(output))
                self.assertEqual(1, len(parsed.geometries))
                out_geometry = parsed.geometries[0]
                self.assertEqual(len(obj.mesh.faces), sum(len(primitive) for primitive in out_geometry.primitives))
                self.assertEqual(len(obj.mesh.vertices), len(out_geometry.primitives[0].vertex))
                expected_positions = [obj.mesh.vertices[index] for face in obj.mesh.faces for index in face]
                actual_positions = [tuple(map(float, point)) for primitive in out_geometry.primitives
                                    for point in primitive.vertex[primitive.vertex_index].reshape((-1, 3))]
                self.assertEqual(len(expected_positions), len(actual_positions))
                for expected_point, actual_point in zip(expected_positions, actual_positions):
                    for expected_axis, actual_axis in zip(expected_point, actual_point):
                        self.assertAlmostEqual(expected_axis, actual_axis, delta=2e-6)
                expected_uvs = [uv for face in obj.mesh.uv_maps["UVMap"] for uv in face]
                actual_uvs = [tuple(map(float, uv)) for primitive in out_geometry.primitives
                              for uv in primitive.texcoordset[0][primitive.texcoord_indexset[0]].reshape((-1, 2))]
                self.assertEqual(len(expected_uvs), len(actual_uvs))
                for expected_uv, actual_uv in zip(expected_uvs, actual_uvs):
                    for expected_axis, actual_axis in zip(expected_uv, actual_uv):
                        self.assertAlmostEqual(expected_axis, actual_axis, delta=1e-6)
                self.assertEqual(len(scene.materials), len(parsed.materials))
                bound_geometry = next(
                    bound for node in parsed.scene.nodes for bound in node.objects("geometry")
                )
                expected_material_faces = Counter(
                    static_scene.materials[material_id].name for material_id in obj.mesh.face_material_ids
                    if material_id is not None
                )
                actual_material_faces = Counter()
                for primitive in out_geometry.primitives:
                    material_node = bound_geometry.materialnodebysymbol[primitive.material]
                    actual_material_faces[material_node.target.name] += len(primitive)
                self.assertEqual(expected_material_faces, actual_material_faces)

    def test_embedded_original_and_controller_provenance_survive_nexus_reopen(self):
        source = FIXTURES / "Ruth2v4Body.dae"
        original = source.read_bytes()
        digest = hashlib.sha256(original).hexdigest()
        scene = Scene()
        result = import_asset(source, scene)
        obj = scene.objects[result.object_ids[0]]
        self.assertEqual(f"source:{digest}", obj.source_metadata["source_document_asset_id"])
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "ruth2-body.nexus"
            save_scene_project(project, name="Ruth2 DAE geometry review", scene=scene,
                               assets=result.assets, media_types=result.media_types,
                               source_documents=result.source_documents)
            reopened = load_scene_project(project)
            reopened_obj = reopened.scene.objects[obj.id]
            self.assertEqual(obj.source_metadata, reopened_obj.source_metadata)
            self.assertIsNone(reopened_obj.skin_binding)
            self.assertEqual(obj.collada_skin_controller.to_dict(), reopened_obj.collada_skin_controller.to_dict())
            self.assertEqual(f"source:{digest}", reopened_obj.collada_skin_controller.source_document_asset_id)
            self.assertEqual(obj.unresolved_skin.to_dict(), reopened_obj.unresolved_skin.to_dict())
            self.assertEqual(original, reopened.metadata.read_asset(f"source:{digest}"))


def _analytic_two_joint_dae() -> str:
    """A two-joint controller with known bind globals and blended weights."""
    return _minimal_skin_dae().replace(
        '<float_array id="pa" count="9">0 0 0 1 0 0 0 1 0</float_array>',
        '<float_array id="pa" count="9">1 0 0 2 0 0 0 1 0</float_array>',
    ).replace(
        '<Name_array id="ja" count="1">Root</Name_array>',
        '<Name_array id="ja" count="2">Root Child</Name_array>',
    ).replace(
        '<accessor source="#ja" count="1" stride="1">',
        '<accessor source="#ja" count="2" stride="1">',
    ).replace(
        '<float_array id="iba" count="16">1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1</float_array>',
        '<float_array id="iba" count="32">1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1 '
        '1 0 0 0 0 1 0 -1 0 0 1 0 0 0 0 1</float_array>',
    ).replace(
        '<accessor source="#iba" count="1" stride="16">',
        '<accessor source="#iba" count="2" stride="16">',
    ).replace(
        '<float_array id="wa" count="1">1</float_array>',
        '<float_array id="wa" count="3">0.25 0.75 1</float_array>',
    ).replace(
        '<accessor source="#wa" count="1" stride="1">',
        '<accessor source="#wa" count="3" stride="1">',
    ).replace(
        '<vcount>1 1 1</vcount><v>0 0 0 0 0 0</v>',
        '<vcount>2 1 1</vcount><v>0 0 1 1 1 2 0 2</v>',
    ).replace(
        '<node id="Root" name="Root" sid="Root" type="JOINT"><matrix>1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1</matrix></node>',
        '<node id="Root" name="Root" sid="Root" type="JOINT">'
        '<matrix>1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1</matrix>'
        '<node id="Child" name="Child" sid="Child" type="JOINT">'
        '<matrix>1 0 0 0 0 1 0 1 0 0 1 0 0 0 0 1</matrix></node></node>',
    )


class ColladaSkinningValidationTests(unittest.TestCase):
    def _import_analytic(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "analytic-two-joint.dae"
            source.write_text(_analytic_two_joint_dae(), encoding="utf-8")
            scene = Scene()
            imported = import_asset(source, scene)
        obj = scene.objects[imported.object_ids[0]]
        rig = next(rig for rig in scene.skeletons.values()
                   if rig.profile_id == "collada_controller_import")
        return scene, obj, rig

    def test_creator_transform_trs_decomposition_recomposes_rigid_matrix_without_loss(self):
        translation = (1.25, -2.5, 3.75)  # meters in the supported Z-up controller basis
        rotation = (23.0, -41.0, 67.0)  # intrinsic XYZ Euler degrees
        matrix = compose_rigid_affine_matrix(translation, rotation)
        decomposed_translation, decomposed_rotation = decompose_rigid_affine_matrix(matrix)
        rebuilt = compose_rigid_affine_matrix(decomposed_translation, decomposed_rotation)
        for original_row, rebuilt_row in zip(matrix, rebuilt):
            for original, actual in zip(original_row, rebuilt_row):
                self.assertAlmostEqual(original, actual, delta=1e-9)
        self.assertEqual(translation, decomposed_translation)
        self.assertAlmostEqual(rotation[0], decomposed_rotation[0], places=8)
        self.assertAlmostEqual(rotation[1], decomposed_rotation[1], places=8)
        self.assertAlmostEqual(rotation[2], decomposed_rotation[2], places=8)

    def test_creator_transform_trs_refuses_scale_shear_reflection_and_gimbal_lock(self):
        rigid = compose_rigid_affine_matrix((0.0, 0.0, 0.0), (10.0, 20.0, 30.0))
        scaled = [list(row) for row in rigid]
        scaled[0][0] *= 1.1
        sheared = [list(row) for row in rigid]
        sheared[0][1] += 0.1
        reflected = [list(row) for row in rigid]
        for row in range(3):
            reflected[row][0] *= -1.0
        for matrix in (scaled, sheared, reflected,
                       compose_rigid_affine_matrix((0, 0, 0), (10, 90, 20))):
            with self.subTest(matrix=matrix):
                with self.assertRaisesRegex(ValueError, "use exact matrix entry"):
                    decompose_rigid_affine_matrix(matrix)

    def test_analytic_controller_identity_translation_rotation_and_blended_weights(self):
        scene, obj, rig = self._import_analytic()
        self.assertEqual(["Root", "Child"], [bone.name for bone in rig.bones])
        child = next(bone for bone in rig.bones if bone.name == "Child")
        self.assertEqual(-1.0, child.inverse_bind_matrix[1][3])
        report = collada_bind_pose_report(
            rig, obj.collada_skin_controller, [bone.id for bone in rig.bones]
        )
        self.assertTrue(report["valid"], report)
        original_scene = scene.to_dict()

        identity = scene.collada_controller_diagnostic_preview(
            obj.id, child.id, pose_rotation_degrees=(0.0, 0.0, 0.0)
        )
        self.assertEqual(obj.mesh.vertices, identity["vertices"])
        self.assertEqual(0, identity["moved_vertices"])

        rotated = scene.collada_controller_diagnostic_preview(
            obj.id, child.id, pose_rotation_degrees=(0.0, 0.0, 90.0)
        )
        expected_rotation = [(1.0, 1.5, 0.0), (1.0, 3.0, 0.0), (0.0, 1.0, 0.0)]
        for expected, actual in zip(expected_rotation, rotated["vertices"]):
            for expected_component, actual_component in zip(expected, actual):
                self.assertAlmostEqual(expected_component, actual_component, places=8)
        self.assertEqual(2, rotated["moved_vertices"])

        translated = scene.collada_controller_diagnostic_preview(
            obj.id, child.id, pose_rotation_degrees=(0.0, 0.0, 0.0),
            pose_translation=(0.0, 0.0, 2.0),
        )
        expected_translation = [(1.0, 0.0, 1.5), (2.0, 0.0, 2.0), (0.0, 1.0, 0.0)]
        for expected, actual in zip(expected_translation, translated["vertices"]):
            for expected_component, actual_component in zip(expected, actual):
                self.assertAlmostEqual(expected_component, actual_component, places=8)
        self.assertEqual(original_scene, scene.to_dict())
        self.assertIsNone(obj.skin_binding)
        self.assertEqual([], obj.unresolved_skin.review_decisions)

    def test_nonidentity_inverse_bind_and_mesh_coordinate_conversion(self):
        scene, obj, rig = self._import_analytic()
        child = next(bone for bone in rig.bones if bone.name == "Child")
        # The child IBM is nonidentity and cancels its parent-composed bind global.
        self.assertNotEqual(tuple(tuple(float(row == column) for column in range(4))
                                  for row in range(4)), child.inverse_bind_matrix)
        bind_report = collada_bind_pose_report(
            rig, obj.collada_skin_controller, [bone.id for bone in rig.bones]
        )
        self.assertEqual(0.0, bind_report["matrix_residual_max"])

        root = Bone(str(__import__("uuid").uuid4()), "Conversion root", None,
                    (0.0, 0.0, 0.0), (0.0, 0.0, 1.0),
                    pose_translation=(0.0, 0.0, 4.0),
                    rest_matrix=((1.0, 0.0, 0.0, 0.0), (0.0, 1.0, 0.0, 0.0),
                                 (0.0, 0.0, 1.0, 0.0), (0.0, 0.0, 0.0, 1.0)),
                    inverse_bind_matrix=((1.0, 0.0, 0.0, 0.0), (0.0, 1.0, 0.0, 0.0),
                                         (0.0, 0.0, 1.0, 0.0), (0.0, 0.0, 0.0, 1.0)))
        conversion_rig = Skeleton(str(__import__("uuid").uuid4()), "Axis conversion", bones=[root])
        axis_conversion = ((1.0, 0.0, 0.0, 0.0), (0.0, 0.0, -1.0, 0.0),
                           (0.0, 1.0, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0))
        converted_binding = SkinBinding(
            conversion_rig.id, [(1.0, 2.0, 3.0)], [{root.id: 1.0}],
            mesh_to_skeleton_matrix=axis_conversion,
        )
        self.assertEqual([(1.0, 6.0, 3.0)], deformed_vertices(conversion_rig, converted_binding))

    @unittest.skipUnless(collada is not None, "install requirements-standalone-interchange-tests.txt")
    def test_creator_authored_bind_override_is_per_joint_undoable_and_export_gated(self):
        damaged = _analytic_two_joint_dae().replace(
            "1 0 0 0 0 1 0 -1 0 0 1 0",
            "1 0 0 0 0 1 0 -0.25 0 0 1 0", 1,
        )
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "creator-bind-review.dae"
            source.write_text(damaged, encoding="utf-8")
            scene = Scene()
            imported = import_asset(source, scene)
            obj = scene.objects[imported.object_ids[0]]
            rig = next(item for item in scene.skeletons.values()
                       if item.profile_id == "collada_controller_import")
            child = next(item for item in rig.bones if item.name == "Child")
            original_controller = copy.deepcopy(obj.collada_skin_controller.to_dict())
            original_weights = copy.deepcopy(obj.unresolved_skin.raw_weight_records)
            source_id = obj.collada_skin_controller.source_document_asset_id
            original_attachment = imported.assets[source_id]
            engine = OperationEngine(scene)

            initial = scene.collada_bind_override_review(obj.id, rig.id)
            self.assertEqual([], initial["source_report"]["mismatched_joint_names"])
            self.assertEqual([], initial["missing_joints"])
            with self.assertRaises(ColladaExportError):
                rigged_collada_preflight(scene, obj, "opensim_custom")

            # The creator enters the value. Nexus never derives it from residuals.
            values = [1, 0, 0, 0, 0, 1, 0, -1, 0, 0, 1, 0, 0, 0, 0, 1]
            engine.execute("set_collada_bind_override", {
                "object_id": obj.id, "skeleton_id": rig.id, "joint_name": "Child",
                "matrix_values": values, "expected_fingerprint": initial["context_fingerprint"],
            })
            draft = scene.collada_bind_override_review(obj.id, rig.id)
            self.assertEqual("creator_authored", draft["provenance"])
            self.assertFalse(draft["approved"])
            self.assertTrue(draft["effective_report"]["valid"])
            self.assertEqual([], draft["missing_joints"])
            current_source_controller = obj.collada_skin_controller.to_dict()
            current_source_controller.pop("creator_bind_override", None)
            current_source_controller["version"] = 1
            self.assertEqual(original_controller, current_source_controller)
            self.assertEqual(original_weights, obj.unresolved_skin.raw_weight_records)
            self.assertEqual(original_attachment, imported.assets[source_id])
            with self.assertRaises(ColladaExportError):
                rigged_collada_preflight(scene, obj, "opensim_custom")

            self.assertTrue(engine.undo())
            self.assertIsNone(scene.objects[obj.id].collada_skin_controller.creator_bind_override)
            self.assertTrue(engine.redo())
            obj = scene.objects[obj.id]
            draft = scene.collada_bind_override_review(obj.id, rig.id)

            preview = scene.collada_controller_diagnostic_preview(
                obj.id, child.id, use_creator_bind_overrides=True,
                pose_rotation_degrees=(0.0, 0.0, 90.0),
            )
            expected = [(1.0, 1.5, 0.0), (1.0, 3.0, 0.0), (0.0, 1.0, 0.0)]
            for expected_point, actual_point in zip(expected, preview["vertices"]):
                for expected_value, actual_value in zip(expected_point, actual_point):
                    self.assertAlmostEqual(expected_value, actual_value, places=8)
            self.assertEqual("creator_authored_override", preview["bind_provenance"])
            self.assertIsNone(obj.skin_binding)
            cancelled = __import__("threading").Event()
            cancelled.set()
            with self.assertRaises(TaskCancelled):
                scene.collada_controller_diagnostic_preview(
                    obj.id, child.id, use_creator_bind_overrides=True, cancel_event=cancelled,
                )
            self.assertIsNone(obj.skin_binding)

            engine.execute("approve_collada_bind_override", {
                "object_id": obj.id, "skeleton_id": rig.id,
                "expected_override_fingerprint": draft["override_fingerprint"],
            })
            self.assertTrue(scene.collada_bind_override_review(obj.id, rig.id)["approved"])
            self.assertEqual("creator_authored_override", obj.skin_binding.binding_origin)
            self.assertIn(child.id, obj.skin_binding.inverse_bind_overrides)
            self.assertTrue(engine.undo())
            self.assertIsNone(scene.objects[obj.id].skin_binding)
            self.assertFalse(scene.collada_bind_override_review(obj.id, rig.id)["approved"])
            self.assertTrue(engine.redo())
            obj, rig = scene.objects[obj.id], scene.skeletons[rig.id]
            self.assertTrue(scene.collada_bind_override_review(obj.id, rig.id)["approved"])
            self.assertEqual(original_weights, obj.unresolved_skin.raw_weight_records)
            self.assertEqual(original_attachment, imported.assets[source_id])
            rigged_collada_preflight(scene, obj, "opensim_custom")

            project = Path(directory) / "creator-bind-review.nexus"
            save_scene_project(project, name="Creator bind override", scene=scene,
                               assets=imported.assets, media_types=imported.media_types,
                               source_documents=imported.source_documents)
            reopened_project = load_scene_project(project)
            reopened = reopened_project.scene
            reopened_obj, reopened_rig = reopened.objects[obj.id], reopened.skeletons[rig.id]
            reopened_source_controller = reopened_obj.collada_skin_controller.to_dict()
            reopened_source_controller.pop("creator_bind_override", None)
            reopened_source_controller["version"] = 1
            self.assertEqual(original_controller, reopened_source_controller)
            persisted = reopened.collada_bind_override_review(reopened_obj.id, reopened_rig.id)
            self.assertTrue(persisted["approved"])
            self.assertEqual("creator_authored", persisted["provenance"])
            self.assertEqual(original_attachment, reopened_project.metadata.read_asset(source_id))
            rigged_collada_preflight(reopened, reopened_obj, "opensim_custom")

            output = Path(directory) / "creator-bind-export.dae"
            export_collada(output, reopened, (reopened_obj.id,), target_profile="opensim_custom")
            exported = collada.Collada(str(output)).controllers[0]
            expected_child = [1, 0, 0, 0, 0, 1, 0, -1, 0, 0, 1, 0, 0, 0, 0, 1]
            import numpy as np
            np.testing.assert_allclose(exported.joint_matrices["Child"],
                                       np.asarray(expected_child).reshape((4, 4)), atol=1e-7)
            self.assertEqual(original_weights, reopened_obj.unresolved_skin.raw_weight_records)

    def test_creator_bind_override_stale_context_and_malformed_values_are_rejected(self):
        damaged = _analytic_two_joint_dae().replace(
            "1 0 0 0 0 1 0 -1 0 0 1 0",
            "1 0 0 0 0 1 0 -0.25 0 0 1 0", 1,
        )
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "stale-bind-review.dae"
            source.write_text(damaged, encoding="utf-8")
            scene = Scene()
            imported = import_asset(source, scene)
        obj = scene.objects[imported.object_ids[0]]
        rig = next(item for item in scene.skeletons.values()
                   if item.profile_id == "collada_controller_import")
        review = scene.collada_bind_override_review(obj.id, rig.id)
        original_matrices = copy.deepcopy(obj.collada_skin_controller.inverse_bind_matrices)
        with self.assertRaisesRegex(SceneError, "exactly 16"):
            scene.set_collada_bind_override(obj.id, rig.id, "Child", [1.0] * 15,
                                            review["context_fingerprint"])
        scene.set_collada_bind_override(
            obj.id, rig.id, "Child",
            [1, 0, 0, 0, 0, 1, 0, -1, 0, 0, 1, 0, 0, 0, 0, 1],
            review["context_fingerprint"],
        )
        override_fingerprint = scene.collada_bind_override_review(obj.id, rig.id)["override_fingerprint"]
        obj.mesh.vertices[0] = (obj.mesh.vertices[0][0] + 0.1, *obj.mesh.vertices[0][1:])
        stale = scene.collada_bind_override_review(obj.id, rig.id)
        self.assertTrue(stale["stale"])
        with self.assertRaisesRegex(SceneError, "changed after review"):
            scene.approve_collada_bind_override(obj.id, rig.id, override_fingerprint)
        self.assertIsNone(obj.skin_binding)
        self.assertEqual(original_matrices, obj.collada_skin_controller.inverse_bind_matrices)
        self.assertFalse(stale["approved"])

    def test_invalid_bind_matrices_and_cancelled_preview_are_rejected_without_mutation(self):
        scene, obj, rig = self._import_analytic()
        child = next(bone for bone in rig.bones if bone.name == "Child")
        original = scene.to_dict()
        obj.collada_skin_controller.inverse_bind_matrices[1] = [
            1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0,
            0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0,
        ]
        mismatch = collada_bind_pose_report(
            rig, obj.collada_skin_controller, [bone.id for bone in rig.bones]
        )
        self.assertFalse(mismatch["valid"])
        with self.assertRaisesRegex(SceneError, "COLLADA controller bind data is invalid"):
            scene.collada_controller_diagnostic_preview(obj.id, child.id)
        obj.collada_skin_controller.inverse_bind_matrices[1] = [
            1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, -1.0,
            0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0,
        ]
        cancelled = __import__("threading").Event()
        cancelled.set()
        with self.assertRaises(TaskCancelled):
            scene.collada_controller_diagnostic_preview(
                obj.id, child.id, cancel_event=cancelled
            )
        self.assertEqual(original, scene.to_dict())

    @unittest.skipUnless(collada is not None, "install requirements-standalone-interchange-tests.txt")
    def test_real_ruth2_controller_bind_context_drives_non_destructive_preview(self):
        for filename in DAES:
            with self.subTest(filename=filename):
                scene = Scene()
                imported = import_asset(FIXTURES / filename, scene)
                obj = scene.objects[imported.object_ids[0]]
                rig = next(rig for rig in scene.skeletons.values()
                           if rig.profile_id == "collada_controller_import")
                reference = collada.Collada(str(FIXTURES / filename))
                source_controller = reference.controllers[0]
                report = collada_bind_pose_report(
                    rig, obj.collada_skin_controller, [bone.id for bone in rig.bones]
                )
                override_review = scene.collada_bind_override_review(obj.id, rig.id)
                self.assertTrue(report["valid"])
                self.assertEqual(103, report["checked_joint_count"])
                self.assertEqual(0, report["mismatched_joint_count"])
                self.assertEqual(0, override_review["required_override_count"])
                self.assertEqual([], override_review["missing_joints"])
                self.assertEqual(0, override_review["override_count"])
                self.assertFalse(override_review["approved"])
                self.assertLessEqual(report["matrix_residual_max"], report["tolerance"])
                self.assertGreater(report["active_visual_scene_residual_max"], 1.0)
                self.assertEqual("COLLADA source inverse-bind matrices", report["bind_context_source"])
                self.assertEqual(list(source_controller.joint_matrices.keys()),
                                 obj.collada_skin_controller.joint_names)
                import numpy as np
                independent_errors = []
                bind_shape = np.asarray(source_controller.bind_shape_matrix, dtype=float)
                for joint_name, inverse_bind in source_controller.joint_matrices.items():
                    product = (np.linalg.inv(np.asarray(inverse_bind, dtype=float))
                               @ np.asarray(inverse_bind, dtype=float) @ bind_shape)
                    independent_errors.append(float(np.max(np.abs(product - np.identity(4)))))
                self.assertEqual(103, len(independent_errors))
                self.assertAlmostEqual(report["matrix_residual_max"], max(independent_errors), delta=1e-6)
                self.assertAlmostEqual(report["matrix_residual_mean"],
                                       sum(independent_errors) / len(independent_errors), delta=1e-6)
                self.assertAlmostEqual(report["matrix_residual_rms"],
                                       (sum(value * value for value in independent_errors)
                                        / len(independent_errors)) ** 0.5, delta=1e-6)
                original = scene.to_dict()
                neutral = scene.collada_controller_diagnostic_preview(
                    obj.id, rig.bones[0].id, pose_rotation_degrees=(0.0, 0.0, 0.0))
                self.assertEqual(obj.mesh.vertices, neutral["vertices"])
                posed = scene.collada_controller_diagnostic_preview(
                    obj.id, rig.bones[0].id, pose_rotation_degrees=(0.0, 0.0, 15.0))
                self.assertGreater(posed["moved_vertices"], 0)
                self.assertGreater(posed["max_displacement"], 0.0)
                # Independent direct skinning reference: derive bind globals
                # from pycollada's controller IBM records, compose each local
                # bind transform from the declared hierarchy, rotate the same
                # root joint, and evaluate the controller's indexed weights.
                import math
                bind_globals = {
                    name: np.linalg.inv(np.asarray(matrix, dtype=float))
                    for name, matrix in source_controller.joint_matrices.items()
                }
                bone_by_name = {item.name: item for item in rig.bones}
                pose_root = rig.bones[0]
                rotation = np.identity(4)
                angle = math.radians(15.0)
                rotation[:3, :3] = [[math.cos(angle), -math.sin(angle), 0.0],
                                    [math.sin(angle), math.cos(angle), 0.0],
                                    [0.0, 0.0, 1.0]]
                posed_globals = {}

                def direct_pose(name):
                    if name in posed_globals:
                        return posed_globals[name]
                    bone = bone_by_name[name]
                    bind = bind_globals[name]
                    parent = next((item.name for item in rig.bones if item.id == bone.parent_id), None)
                    local = np.linalg.inv(bind_globals[parent]) @ bind if parent else bind
                    local_pose = local @ (rotation if bone.id == pose_root.id else np.identity(4))
                    result = direct_pose(parent) @ local_pose if parent else local_pose
                    posed_globals[name] = result
                    return result

                for name in source_controller.joint_matrices:
                    direct_pose(name)
                parser_weights = np.asarray(source_controller.weights.data, dtype=float).reshape(-1)
                parser_joint_names = np.asarray(source_controller.weight_joints.data).reshape(-1)
                max_component_error = 0.0
                for vertex_index, point in enumerate(obj.mesh.vertices):
                    joint_indices = source_controller.joint_index[vertex_index]
                    weight_indices = source_controller.weight_index[vertex_index]
                    total = sum(float(parser_weights[int(weight_index)]) for weight_index in weight_indices)
                    expected = np.zeros(3)
                    if total:
                        source_point = np.asarray((*point, 1.0), dtype=float)
                        for joint_index, weight_index in zip(joint_indices, weight_indices):
                            name = str(parser_joint_names[int(joint_index)])
                            matrix = (posed_globals[name]
                                      @ np.asarray(source_controller.joint_matrices[name], dtype=float)
                                      @ np.asarray(source_controller.bind_shape_matrix, dtype=float))
                            expected += (matrix @ source_point)[:3] * (
                                float(parser_weights[int(weight_index)]) / total)
                    actual = np.asarray(posed["vertices"][vertex_index], dtype=float)
                    max_component_error = max(max_component_error, float(np.max(np.abs(expected - actual))))
                self.assertLess(max_component_error, 1e-5)
                self.assertEqual(original, scene.to_dict())
                self.assertIsNone(obj.skin_binding)

    @unittest.skipUnless(collada is not None, "install requirements-standalone-interchange-tests.txt")
    def test_raw_ruth2_bind_arrays_match_pycollada_without_transpose_or_basis_fix(self):
        import math
        import xml.etree.ElementTree as ET
        import numpy as np

        ns = {"c": "http://www.collada.org/2005/11/COLLADASchema"}
        for filename in DAES:
            with self.subTest(filename=filename):
                path = FIXTURES / filename
                root = ET.parse(path).getroot()
                reference = collada.Collada(str(path))
                raw_skin = root.find(".//c:library_controllers/c:controller/c:skin", ns)
                sources = {source.get("id"): source for source in raw_skin.findall("c:source", ns)}

                def raw_source(semantic):
                    source_id = next(
                        item.get("source")[1:]
                        for item in raw_skin.find("c:joints", ns).findall("c:input", ns)
                        if item.get("semantic") == semantic
                    )
                    return sources[source_id]

                names = raw_source("JOINT").find("c:Name_array", ns).text.split()
                inverse_binds = np.asarray(list(map(
                    float, raw_source("INV_BIND_MATRIX").find("c:float_array", ns).text.split()
                ))).reshape((-1, 4, 4))
                self.assertEqual("Z_UP", root.find("c:asset/c:up_axis", ns).text.strip())
                self.assertEqual(1.0, float(root.find("c:asset/c:unit", ns).get("meter", "1")))
                bind_shape = np.asarray(list(map(
                    float, raw_skin.find("c:bind_shape_matrix", ns).text.split()
                ))).reshape((4, 4))
                self.assertTrue(np.array_equal(bind_shape, np.identity(4)))
                self.assertEqual(103, len(names))
                self.assertEqual(103, len(inverse_binds))
                independent = reference.controllers[0].joint_matrices
                self.assertEqual(names, list(independent))
                visual = root.find(".//c:library_visual_scenes/c:visual_scene", ns)
                joints = {
                    node.get("id"): node
                    for node in visual.iter("{http://www.collada.org/2005/11/COLLADASchema}node")
                    if node.get("id")
                }
                self.assertTrue(all(joints[name].get("sid") == name for name in names))
                raw_worlds = {}

                def raw_local(node):
                    local = np.identity(4)
                    for element in list(node):
                        kind = element.tag.rsplit("}", 1)[-1]
                        values = list(map(float, (element.text or "").split()))
                        operation = np.identity(4)
                        if kind == "matrix":
                            operation = np.asarray(values).reshape((4, 4))
                        elif kind == "translate":
                            operation[:3, 3] = values[:3]
                        elif kind == "scale":
                            operation[0, 0], operation[1, 1], operation[2, 2] = values[:3]
                        elif kind == "rotate":
                            axis = np.asarray(values[:3], dtype=float)
                            axis /= np.linalg.norm(axis)
                            x, y, z = axis
                            angle = math.radians(values[3])
                            cosine, sine, remain = math.cos(angle), math.sin(angle), 1.0-math.cos(angle)
                            operation[:3, :3] = [
                                [remain*x*x+cosine, remain*x*y-sine*z, remain*x*z+sine*y],
                                [remain*x*y+sine*z, remain*y*y+cosine, remain*y*z-sine*x],
                                [remain*x*z-sine*y, remain*y*z+sine*x, remain*z*z+cosine],
                            ]
                        else:
                            continue
                        local = local @ operation
                    return local

                def visit_raw(node, parent):
                    world = parent @ raw_local(node)
                    if node.get("id"):
                        raw_worlds[node.get("id")] = world
                    for child in node.findall("c:node", ns):
                        visit_raw(child, world)

                for root_node in visual.findall("c:node", ns):
                    visit_raw(root_node, np.identity(4))
                pycollada_worlds = {}

                def visit_reference(node, parent):
                    if not isinstance(node, collada.scene.Node):
                        return
                    world = parent @ np.asarray(node.matrix, dtype=float)
                    pycollada_worlds[str(node.id)] = world
                    for child in node.children:
                        visit_reference(child, world)

                for root_node in reference.scene.nodes:
                    visit_reference(root_node, np.identity(4))
                self.assertEqual(103, len(raw_worlds.keys() & set(names)))
                for joint_name in names:
                    self.assertTrue(np.allclose(raw_worlds[joint_name], pycollada_worlds[joint_name],
                                                rtol=0.0, atol=1e-7))
                owner = next(
                    node for node in visual.iter("{http://www.collada.org/2005/11/COLLADASchema}node")
                    if node.find("c:instance_controller", ns) is not None
                )
                self.assertTrue(np.allclose(raw_worlds[owner.get("id")], np.identity(4), atol=1e-8))
                raw_errors, transposed_errors = [], []
                scene = Scene()
                import_asset(path, scene)
                rig = next(item for item in scene.skeletons.values()
                           if item.profile_id == "collada_controller_import")
                by_name = {bone.name: bone for bone in rig.bones}
                for name, raw_matrix in zip(names, inverse_binds):
                    parsed_matrix = np.asarray(independent[name], dtype=float)
                    self.assertTrue(np.allclose(raw_matrix, parsed_matrix, rtol=0.0, atol=1e-6))
                    # The narrow import implementation stores conventional
                    # 4x4 rows from COLLADA's human-readable row-major XML.
                    world = np.asarray(by_name[name].rest_matrix, dtype=float)
                    self.assertTrue(np.allclose(world, raw_worlds[name], rtol=0.0, atol=1e-7))
                    direct = world @ raw_matrix @ bind_shape
                    transposed = world @ raw_matrix.T @ bind_shape
                    raw_errors.append(float(np.max(np.abs(direct - np.identity(4)))))
                    transposed_errors.append(float(np.max(np.abs(transposed - np.identity(4)))))
                self.assertEqual(103, len(raw_errors))
                self.assertEqual(38.6978, round(max(raw_errors), 4))
                self.assertGreater(min(transposed_errors), 1e-4)

    @unittest.skipUnless(collada is not None, "install requirements-standalone-interchange-tests.txt")
    def test_analytic_preview_save_reopen_export_and_independent_controller_reimport(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "analytic-two-joint.dae"
            source.write_text(_analytic_two_joint_dae(), encoding="utf-8")
            scene = Scene()
            imported = import_asset(source, scene)
            obj = scene.objects[imported.object_ids[0]]
            rig = next(rig for rig in scene.skeletons.values()
                       if rig.profile_id == "collada_controller_import")
            child = next(bone for bone in rig.bones if bone.name == "Child")
            preview = scene.collada_controller_diagnostic_preview(
                obj.id, child.id, pose_rotation_degrees=(0.0, 0.0, 90.0)
            )
            expected = [(1.0, 1.5, 0.0), (1.0, 3.0, 0.0), (0.0, 1.0, 0.0)]
            for expected_point, actual_point in zip(expected, preview["vertices"]):
                for expected_component, actual_component in zip(expected_point, actual_point):
                    self.assertAlmostEqual(expected_component, actual_component, places=8)
            names_to_ids = {bone.name: bone.id for bone in rig.bones}
            bone_ids = [names_to_ids[name] for name in obj.collada_skin_controller.joint_names]
            _candidate, report = scene.unresolved_skin_candidate(obj.id, rig.id, 0, bone_ids)
            scene.resolve_unresolved_skin(obj.id, rig.id, 0, bone_ids, report["fingerprint"])
            self.assertEqual("approved", obj.unresolved_skin.review_decisions[-1]["decision"])
            for expected_point, actual_point in zip(expected, preview["vertices"]):
                for expected_component, actual_component in zip(expected_point, actual_point):
                    self.assertAlmostEqual(expected_component, actual_component, places=8)

            project = Path(directory) / "analytic.nexus"
            save_scene_project(project, name="Analytic controller", scene=scene,
                               assets=imported.assets, media_types=imported.media_types,
                               source_documents=imported.source_documents)
            reopened = load_scene_project(project)
            scene = reopened.scene
            obj = scene.objects[obj.id]
            rig = scene.skeletons[rig.id]
            self.assertEqual("user_approved_import", obj.skin_binding.binding_origin)
            reopened_pose = copy.deepcopy(rig)
            next(bone for bone in reopened_pose.bones if bone.name == "Child").pose_rotation_degrees = (
                0.0, 0.0, 90.0
            )
            reopened_deformation = deformed_vertices(reopened_pose, obj.skin_binding)
            for expected_point, actual_point in zip(expected, reopened_deformation):
                for expected_component, actual_component in zip(expected_point, actual_point):
                    self.assertAlmostEqual(expected_component, actual_component, places=8)
            before_geometry = list(obj.skin_binding.rest_vertices)
            output = Path(directory) / "analytic-export.dae"
            export_collada(output, scene, (obj.id,), target_profile="opensim_custom")

            parsed = collada.Collada(str(output))
            self.assertEqual(1, len(parsed.controllers))
            exported = parsed.controllers[0]
            self.assertEqual(["Root", "Child"], list(exported.joint_matrices))
            for name, expected_matrix in zip(
                    obj.collada_skin_controller.joint_names,
                    obj.collada_skin_controller.inverse_bind_matrices):
                import numpy as np
                np.testing.assert_allclose(exported.joint_matrices[name],
                                           np.asarray(expected_matrix).reshape((4, 4)), atol=1e-7)
            for vertex, weights in enumerate(obj.skin_binding.weights):
                actual = {}
                joint_names = exported.weight_joints.data.reshape(-1).tolist()
                weight_values = exported.weights.data.reshape(-1)
                for joint_index, weight_index in zip(exported.joint_index[vertex],
                                                     exported.weight_index[vertex]):
                    name = joint_names[int(joint_index)]
                    actual[name] = actual.get(name, 0.0) + float(weight_values[int(weight_index)])
                expected_weights = {next(bone.name for bone in rig.bones if bone.id == bone_id): weight
                                    for bone_id, weight in weights.items()}
                self.assertEqual(set(expected_weights), set(actual))
                for name, value in expected_weights.items():
                    self.assertAlmostEqual(value, actual[name], delta=1e-7)
            self.assertEqual(before_geometry, obj.mesh.vertices)

            reimported = Scene()
            round_trip = import_asset(output, reimported)
            round_trip_obj = reimported.objects[round_trip.object_ids[0]]
            self.assertIsNone(round_trip_obj.skin_binding)
            self.assertEqual(list(exported.joint_matrices),
                             round_trip_obj.collada_skin_controller.joint_names)
            self.assertEqual(len(obj.mesh.vertices), len(round_trip_obj.mesh.vertices))
            for point_a, point_b in zip(obj.mesh.vertices, round_trip_obj.mesh.vertices):
                for component_a, component_b in zip(point_a, point_b):
                    self.assertAlmostEqual(component_a, component_b, delta=1e-7)
