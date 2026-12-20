import copy
import threading
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree

import collada
import numpy as np

from aurora_standalone.collada_export import (
    ColladaExportError,
    export_collada,
    rigged_collada_preflight,
)
from aurora_standalone.operations import OperationEngine
from aurora_standalone.scene import Scene, SceneError
from aurora_standalone.scene_project import load_scene_project, save_scene_project
from aurora_standalone.skin_transfer import (
    compare_collada_controller_to_unresolved_maps,
    preview_collada_geometry_transfer,
)
from aurora_standalone.universal_import import import_asset


FIXTURES = Path(__file__).resolve().parents[2] / "Test Files"


class ColladaToBlenderRigTransferTests(unittest.TestCase):
    def _approve_dae_controller(self, scene, source):
        rig = scene.skeletons[source.skin_binding.skeleton_id] if source.skin_binding else next(
            item for item in scene.skeletons.values() if item.profile_id == "collada_controller_import")
        by_name = {bone.name.casefold(): bone.id for bone in rig.bones}
        bone_ids = [by_name.get(name.casefold()) for name in source.unresolved_skin.group_maps[0]]
        self.assertTrue(all(bone_ids))
        _binding, report = scene.unresolved_skin_candidate(source.id, rig.id, 0, bone_ids)
        scene.resolve_unresolved_skin(source.id, rig.id, 0, bone_ids, report["fingerprint"])
        return rig

    @unittest.skipUnless(collada is not None, "install requirements-standalone-interchange-tests.txt")
    def test_real_dae_controllers_transfer_to_matching_unrigged_blender_meshes(self):
        for dae_name, mesh_name in (("Ruth2v4.dae", "Ruth2v4"),
                                    ("Ruth2v4Body.dae", "Ruth2v4Body")):
            with self.subTest(dae=dae_name), tempfile.TemporaryDirectory() as folder:
                dae_path, blend_path = FIXTURES / dae_name, FIXTURES / "Ruth2v4Dev.blend"
                dae_bytes, blend_bytes = dae_path.read_bytes(), blend_path.read_bytes()
                scene = Scene()
                dae_import = import_asset(dae_path, scene)
                blend_import = import_asset(blend_path, scene)
                source = scene.objects[dae_import.object_ids[0]]
                target = next(scene.objects[item] for item in blend_import.object_ids
                              if scene.objects[item].name == mesh_name)
                self.assertIsNone(target.skin_binding)
                self.assertIsNone(target.unresolved_skin)
                raw_controller = copy.deepcopy(source.collada_skin_controller.to_dict())
                raw_blend_weights = copy.deepcopy(target.unresolved_skin.to_dict()) if target.unresolved_skin else None
                target_before = copy.deepcopy(target.to_dict())

                rig = self._approve_dae_controller(scene, source)
                cancelled = threading.Event()
                cancelled.set()
                with self.assertRaisesRegex(SceneError, "cancelled"):
                    preview_collada_geometry_transfer(
                        scene, source.id, target.id, cancel_event=cancelled)
                self.assertEqual(target_before, target.to_dict())
                preview = preview_collada_geometry_transfer(scene, source.id, target.id)
                report = preview.report()["correspondence"]
                self.assertEqual(len(target.mesh.vertices), report["vertex_count"])
                self.assertEqual("verified_identity", report["vertex_order"])
                self.assertLessEqual(report["maximum_component_residual_m"], 1e-5)
                self.assertEqual(103, report["joint_count"])
                self.assertEqual(0, preview.unmatched_vertices.__len__())
                self.assertEqual(0.0, preview.deformation_max)
                self.assertIsNone(target.skin_binding, "Preview is detached until explicit approval")

                engine = OperationEngine(scene)
                # Geometry changes after preview invalidate the decision.
                target.mesh.vertices[0] = (target.mesh.vertices[0][0] + 0.001,
                                           target.mesh.vertices[0][1], target.mesh.vertices[0][2])
                with self.assertRaisesRegex(SceneError, "geometry mismatch|stale"):
                    from aurora_standalone.skin_transfer import commit_collada_geometry_transfer
                    commit_collada_geometry_transfer(
                        scene, source_id=source.id, target_id=target.id,
                        expected_fingerprint=preview.fingerprint,
                        vertex_weights=preview.vertex_weights, tolerance=1e-5)
                target.mesh.vertices[0] = tuple(target_before["mesh"]["vertices"][0])
                preview = preview_collada_geometry_transfer(scene, source.id, target.id)
                engine.execute("approve_collada_geometry_transfer", {
                    "source_id": source.id, "target_id": target.id,
                    "expected_fingerprint": preview.fingerprint,
                    "vertex_weights": preview.vertex_weights, "tolerance": 1e-5,
                })
                self.assertEqual("creator_approved_transfer", target.skin_binding.binding_origin)
                self.assertEqual("approved", target.source_metadata[
                    "creator_approved_collada_transfer"]["status"])
                self.assertEqual(raw_controller, source.collada_skin_controller.to_dict())
                self.assertEqual(raw_blend_weights,
                                 target.unresolved_skin.to_dict() if target.unresolved_skin else None)
                self.assertTrue(rigged_collada_preflight(scene, target, "opensim_custom")[
                    "structural_checks_passed"])

                # A nontrivial pose remains equivalent after mapping the
                # transferred target result back to the DAE controller frame.
                from aurora_standalone.rigging import deformed_vertices
                from aurora_standalone.viewport_render import _transform_point
                arm = next(bone for bone in rig.bones if bone.name == "L_LOWER_ARM")
                arm.pose_rotation_degrees = (0.0, 0.0, 15.0)
                source_pose = deformed_vertices(rig, source.skin_binding)
                target_pose_in_controller = [
                    _transform_point(target.skin_binding.mesh_to_skeleton_matrix, point)
                    for point in deformed_vertices(rig, target.skin_binding)
                ]
                pose_residual = max(
                    abs(source_pose[index][axis] - target_pose_in_controller[index][axis])
                    for index in range(len(source_pose)) for axis in range(3)
                )
                self.assertLessEqual(pose_residual, 1e-5)
                arm.pose_rotation_degrees = (0.0, 0.0, 0.0)

                engine.undo()
                self.assertIsNone(scene.objects[target.id].skin_binding)
                self.assertEqual(target_before, scene.objects[target.id].to_dict())
                engine.redo()
                self.assertEqual("creator_approved_transfer",
                                 scene.objects[target.id].skin_binding.binding_origin)

                project = Path(folder) / "creator_transfer.nexus"
                assets = {**dae_import.assets, **blend_import.assets}
                media_types = {**dae_import.media_types, **blend_import.media_types}
                documents = [*dae_import.source_documents, *blend_import.source_documents]
                blend_document = blend_import.source_documents[0]
                save_scene_project(project, name="Creator-approved DAE to Blender transfer",
                                   scene=scene, assets=assets, media_types=media_types,
                                   source_documents=documents)
                reopened = load_scene_project(project)
                reopened_scene = reopened.scene
                restored_source = reopened_scene.objects[source.id]
                restored_target = reopened_scene.objects[target.id]
                self.assertEqual(raw_controller, restored_source.collada_skin_controller.to_dict())
                self.assertEqual(target.skin_binding.to_dict(), restored_target.skin_binding.to_dict())
                self.assertEqual(target.source_metadata["creator_approved_collada_transfer"],
                                 restored_target.source_metadata["creator_approved_collada_transfer"])
                attached = {asset_id: reopened.metadata.read_asset(asset_id)
                            for asset_id in reopened.metadata.assets}
                self.assertEqual(dae_bytes, attached[restored_source.source_metadata[
                    "source_document_asset_id"]])
                self.assertEqual(blend_bytes, attached[blend_document.asset_id])
                self.assertEqual(blend_document.sha256,
                                 reopened.metadata.assets[blend_document.asset_id].sha256)

                original_mesh_to_skeleton = restored_target.skin_binding.mesh_to_skeleton_matrix
                changed_matrix = [list(row) for row in original_mesh_to_skeleton]
                changed_matrix[0][3] += 0.001
                restored_target.skin_binding.mesh_to_skeleton_matrix = tuple(
                    tuple(row) for row in changed_matrix)
                stale_export = Path(folder) / "must-not-export-stale-controller-frame.dae"
                with self.assertRaisesRegex(ColladaExportError, "does not match"):
                    export_collada(stale_export, reopened_scene, (target.id,), assets=attached,
                                   target_profile="opensim_custom")
                self.assertFalse(stale_export.exists())
                restored_target.skin_binding.mesh_to_skeleton_matrix = original_mesh_to_skeleton

                output = Path(folder) / "transferred.dae"
                export_collada(output, reopened_scene, (target.id,), assets=attached,
                               target_profile="opensim_custom")
                output_doc = collada.Collada(str(output))
                self.assertEqual(1, len(output_doc.controllers))
                exported = output_doc.controllers[0]
                source_controller = restored_source.collada_skin_controller
                source_names = source_controller.joint_names
                name_by_id = {bone.id: bone.name for bone in reopened_scene.skeletons[rig.id].bones}
                expected_rows = restored_target.skin_binding.weights
                used_names = {name_by_id[bone_id] for row in expected_rows for bone_id in row}
                output_names = [str(name) for name in exported.weight_joints.data.reshape(-1)]
                # Keep the reviewed source palette order, including unused
                # source joints, for the transferred controller's export.
                self.assertEqual(source_names, output_names)
                self.assertEqual(103, len(output_names))
                max_weight_error = 0.0
                values = np.asarray(exported.weights.data, dtype=float).reshape(-1)
                palette = np.asarray(exported.weight_joints.data).reshape(-1)
                for vertex_index, expected in enumerate(expected_rows):
                    actual = {}
                    for joint_index, weight_index in zip(exported.joint_index[vertex_index],
                                                         exported.weight_index[vertex_index]):
                        name = str(palette[int(joint_index)])
                        actual[name] = actual.get(name, 0.0) + float(values[int(weight_index)])
                    expected_by_name = {name_by_id[key]: value for key, value in expected.items()}
                    self.assertEqual(set(expected_by_name), set(actual))
                    max_weight_error = max(max_weight_error,
                                           max(abs(expected_by_name[name] - actual[name])
                                               for name in expected_by_name))
                self.assertLessEqual(max_weight_error, 5e-8)
                output_positions = np.asarray(
                    output_doc.geometries[0].sourceById["positions-0"].data, dtype=float
                )
                source_positions = np.asarray(restored_source.mesh.vertices, dtype=float)
                self.assertEqual(source_positions.shape, output_positions.shape)
                source_frame_geometry_error = float(np.max(np.abs(output_positions - source_positions)))
                self.assertLessEqual(source_frame_geometry_error, 1e-5)
                self.assertLessEqual(max(
                    abs(float(exported.joint_matrices[name][row, column])
                        - float(np.asarray(source_controller.inverse_bind_matrices[
                            source_names.index(name)]).reshape((4, 4))[row, column]))
                    for name in output_names for row in range(4) for column in range(4)), 2e-6)
                xml = __import__("xml.etree.ElementTree", fromlist=["parse"]).parse(output).getroot()
                joint_names_in_xml = {value for node in xml.iter()
                                      if node.tag.endswith("}node") and node.get("type") == "JOINT"
                                      for value in (node.get("name"), node.get("sid"), node.get("id"))
                                      if value}
                by_name = {bone.name: bone for bone in reopened_scene.skeletons[rig.id].bones}
                required_ids = {by_name[name].id for name in output_names}
                parent_by_id = {bone.id: bone.parent_id for bone in reopened_scene.skeletons[rig.id].bones}
                for bone_id in tuple(required_ids):
                    parent_id = parent_by_id[bone_id]
                    while parent_id is not None:
                        required_ids.add(parent_id)
                        parent_id = parent_by_id[parent_id]
                required_names = {bone.name for bone in reopened_scene.skeletons[rig.id].bones
                                  if bone.id in required_ids}
                self.assertTrue(required_names.issubset(joint_names_in_xml),
                                f"Missing palette or hierarchy joints: {required_names - joint_names_in_xml}")

                exported_globals = {}

                def visit_joint(node, parent_global):
                    local = np.eye(4)
                    for transform in node:
                        if transform.tag.endswith("}matrix") and transform.text:
                            local = local @ np.fromstring(transform.text, sep=" ").reshape((4, 4))
                    global_matrix = parent_global @ local
                    if node.get("type") == "JOINT":
                        exported_globals[node.get("name")] = global_matrix
                    for child in node.findall("c:node", {"c": "http://www.collada.org/2005/11/COLLADASchema"}):
                        visit_joint(child, global_matrix)

                for root_node in xml.findall(
                        ".//{http://www.collada.org/2005/11/COLLADASchema}visual_scene/"
                        "{http://www.collada.org/2005/11/COLLADASchema}node"):
                    visit_joint(root_node, np.eye(4))
                for bone in reopened_scene.skeletons[rig.id].bones:
                    expected_global = restored_target.skin_binding.controller_bind_globals[bone.id]
                    self.assertLessEqual(
                        float(np.max(np.abs(exported_globals[bone.name] - np.asarray(expected_global)))),
                        1e-7,
                        f"Exported bind hierarchy differs for {bone.name}",
                    )
                expected_uv_by_vertex = Counter(
                    (vertex, *tuple(round(value, 6) for value in
                                    restored_target.mesh.uv_maps["UVMap"][face_index][corner]))
                    for face_index, face in enumerate(restored_target.mesh.faces)
                    for corner, vertex in enumerate(face))
                actual_uv_by_vertex = Counter(
                    (int(vertex), *tuple(round(float(value), 6) for value in uv))
                    for primitive in output_doc.geometries[0].primitives
                    for vertex, uv in zip(
                        primitive.vertex_index,
                        primitive.texcoordset[0][primitive.texcoord_indexset[0]].reshape((-1, 2))))
                self.assertEqual(expected_uv_by_vertex, actual_uv_by_vertex)
                ns = {"c": "http://www.collada.org/2005/11/COLLADASchema"}
                root = ElementTree.parse(output).getroot()
                instance = root.find(".//c:instance_controller", ns)
                symbol_targets = {
                    item.get("symbol"): item.get("target", "").lstrip("#")
                    for item in instance.findall(
                        "c:bind_material/c:technique_common/c:instance_material", ns)
                }
                material_names = {item.get("id"): item.get("name")
                                  for item in root.findall("c:library_materials/c:material", ns)}
                expected_material_faces = Counter(
                    reopened_scene.materials[material_id].name
                    for material_id in restored_target.mesh.face_material_ids if material_id is not None)
                actual_material_faces = Counter()
                for primitive in output_doc.geometries[0].primitives:
                    actual_material_faces[material_names[symbol_targets[primitive.material]]] += len(primitive)
                self.assertEqual(expected_material_faces, actual_material_faces)
                self.assertNotEqual(dae_bytes, output.read_bytes())
                self.assertEqual(dae_bytes, dae_path.read_bytes())
                self.assertEqual(blend_bytes, blend_path.read_bytes())

    def test_ruth2_partial_fixture_comparison_displays_difference_without_binding(self):
        scene = Scene()
        dae_import = import_asset(FIXTURES / "Ruth2v4Body.dae", scene)
        blend_import = import_asset(FIXTURES / "Ruth2v4Dev_PartialLindenSkeleton (1).blend", scene)
        source = scene.objects[dae_import.object_ids[0]]
        target = next(scene.objects[item] for item in blend_import.object_ids
                      if scene.objects[item].name == "Ruth2v4Body")
        self.assertEqual(18, len(blend_import.object_ids))
        self.assertEqual(18, len(target.unresolved_skin.group_maps))
        self.assertIsNone(target.skin_binding)
        comparison = compare_collada_controller_to_unresolved_maps(scene, source.id, target.id)
        self.assertEqual("candidate weights do not establish original map ownership",
                         comparison["ownership_conclusion"])
        self.assertEqual(2, len(comparison["candidate_maps"]))
        for candidate in comparison["candidate_maps"]:
            self.assertEqual(775, candidate["mismatching_vertices"])
            self.assertAlmostEqual(0.1815635235,
                                   candidate["maximum_absolute_joint_weight_difference"], places=8)
            self.assertEqual("not_established", candidate["ownership_conclusion"])
        with self.assertRaisesRegex(SceneError, "unresolved imported weight maps"):
            preview_collada_geometry_transfer(scene, source.id, target.id)
        self.assertTrue(all(item.skin_binding is None for item in scene.objects.values()
                            if item.id in blend_import.object_ids))


if __name__ == "__main__":
    unittest.main()
