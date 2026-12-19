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


FIXTURES = Path(__file__).resolve().parents[2] / "Test Files"
DAES = ("Ruth2v4.dae", "Ruth2v4Body.dae")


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
  <joints><input semantic="JOINT" source="#jn"/></joints><vertex_weights count="3"><input semantic="JOINT" source="#jn" offset="0"/><vcount>1 1 1</vcount><v>0 0 0 0 0 0</v></vertex_weights>
 </skin></controller></library_controllers>
 <library_effects><effect id="fx"><profile_COMMON><technique sid="common"><lambert><diffuse><color>0.2 0.4 0.6 1</color></diffuse></lambert></technique></profile_COMMON></effect></library_effects>
 <library_materials><material id="mat" name="Cloth"><instance_effect url="#fx"/></material></library_materials>
 <library_visual_scenes><visual_scene id="vs"><node id="Root" name="Root"/><node id="cloth-node" name="Test Garment"><translate>2 3 4</translate><instance_controller url="#skin"><skeleton>#Root</skeleton><bind_material><technique_common><instance_material symbol="cloth" target="#mat"/></technique_common></bind_material></instance_controller></node></visual_scene></library_visual_scenes>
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
        self.assertEqual("Root", obj.source_metadata["controller"]["skeleton_refs"][0])
        self.assertIsNone(obj.skin_binding)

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

    def test_real_ruth2_daes_import_geometry_and_preserve_controllers_without_binding(self):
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
                self.assertEqual("preserved_uninterpreted", source_meta["controller"]["status"])
                self.assertEqual(controller.id, source_meta["controller"]["id"])
                self.assertEqual(controller.geometry.id, source_meta["controller"]["source_geometry_id"])
                self.assertEqual(vertex_count, source_meta["controller"]["vertex_weight_vertex_count"])
                self.assertEqual(103, source_meta["controller"]["joint_count"])
                self.assertIsNone(obj.skin_binding)
                self.assertIsNone(obj.unresolved_skin)
                self.assertTrue(any("remain uninterpreted and unbound" in warning for warning in imported.warnings))
                with self.assertRaisesRegex(ColladaExportError, "preserved but not interpreted or bound"):
                    rigged_collada_preflight(scene, obj)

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
            self.assertIsNone(reopened_obj.unresolved_skin)
            self.assertEqual(original, reopened.metadata.read_asset(f"source:{digest}"))
