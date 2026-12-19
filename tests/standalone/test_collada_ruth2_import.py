# SPDX-License-Identifier: GPL-2.0-or-later
"""Real Ruth2 COLLADA controller-instance import regressions."""

from __future__ import annotations

import hashlib
import tempfile
import unittest
from collections import Counter
from pathlib import Path

try:
    import collada
except ImportError:  # pragma: no cover - optional independent test parser
    collada = None

from aurora_standalone.collada_export import ColladaExportError, export_collada, rigged_collada_preflight
from aurora_standalone.scene import Scene
from aurora_standalone.scene_project import load_scene_project, save_scene_project
from aurora_standalone.universal_import import import_asset
from aurora_standalone.collada_io import _transform_matrix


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

    def test_real_body_explicit_review_approval_unlocks_rigged_export(self):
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
        self.assertEqual("user_approved_import", obj.skin_binding.binding_origin)
        self.assertEqual(original_controller, obj.collada_skin_controller.to_dict())
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "reviewed-ruth2-body.nexus"
            save_scene_project(project, name="Explicit DAE controller review", scene=scene,
                               assets=imported.assets, media_types=imported.media_types,
                               source_documents=imported.source_documents)
            reopened = load_scene_project(project)
            scene = reopened.scene
            obj = scene.objects[obj.id]
            self.assertEqual("user_approved_import", obj.skin_binding.binding_origin)
            self.assertEqual(original_controller, obj.collada_skin_controller.to_dict())
            ready = rigged_collada_preflight(scene, obj, "opensim_custom")
            self.assertEqual(len(obj.mesh.vertices), ready["vertex_count"])
            output = Path(directory) / "reviewed-ruth2-body.dae"
            export_collada(output, scene, (obj.id,), target_profile="opensim_custom")
            parsed = collada.Collada(str(output))
            self.assertEqual(1, len(parsed.controllers))
            exported = parsed.controllers[0]
            self.assertEqual(len(obj.mesh.vertices), len(exported.vcounts))
            rig = scene.skeletons[obj.skin_binding.skeleton_id]
            bone_names = {bone.id: bone.name for bone in rig.bones}
            imported_controller = obj.collada_skin_controller
            source_matrices = dict(zip(imported_controller.joint_names,
                                       imported_controller.inverse_bind_matrices))
            self.assertEqual(set(exported.joint_matrices),
                             {bone_names[bone_id] for row in obj.skin_binding.weights for bone_id in row})
            for name, matrix in exported.joint_matrices.items():
                import numpy as np
                np.testing.assert_allclose(matrix, np.asarray(source_matrices[name]).reshape((4, 4)), atol=1e-6)
            exported_names = exported.weight_joints.data.reshape(-1).tolist()
            exported_values = exported.weights.data.reshape(-1)
            for vertex, weights in enumerate(obj.skin_binding.weights):
                actual = {}
                for joint_index, weight_index in zip(exported.joint_index[vertex],
                                                     exported.weight_index[vertex]):
                    name = exported_names[int(joint_index)]
                    actual[name] = actual.get(name, 0.0) + float(exported_values[int(weight_index)])
                expected = {bone_names[bone_id]: weight for bone_id, weight in weights.items()}
                self.assertEqual(set(expected), set(actual))
                for name, value in expected.items():
                    self.assertAlmostEqual(value, actual[name], delta=1e-6)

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
