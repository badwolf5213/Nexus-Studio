# SPDX-License-Identifier: GPL-2.0-or-later
"""Evidence classification and reversible imported-skin review regressions."""

from __future__ import annotations

import copy
import tempfile
import unittest
from pathlib import Path

from aurora_standalone.collada_export import ColladaExportError, rigged_collada_preflight
from aurora_standalone.operations import OperationEngine, OperationError
from aurora_standalone.rigging import UnresolvedSkinData
from aurora_standalone.scene import Scene, SceneError
from aurora_standalone.scene_project import load_scene_project, save_scene_project
from aurora_standalone.universal_import import import_asset


class Ruth2BindingDiagnosticsTests(unittest.TestCase):
    def _scene(self):
        scene = Scene()
        mesh = scene.add_box("Mesh Source", (1.0, 1.0, 1.0))
        rig = scene.create_skeleton("Candidate Skeleton")
        group_map = [rig.bones[0].name]
        mesh.unresolved_skin = UnresolvedSkinData(
            [group_map, list(group_map)], [{0: 1.0} for _ in mesh.mesh.vertices],
            "Detached source group maps have no per-mesh owner pointer.", "Source Armature",
            "MeshData", "armature_modifier",
        )
        scene.validate()
        return scene, mesh, rig

    def _batch_scene(self):
        scene, first, rig = self._scene()
        first.unresolved_skin.source_object_record_id = "source-object:first"
        first.unresolved_skin.source_mesh_record_id = "source-mesh:first"
        first.unresolved_skin.source_armature_record_id = "source-armature:shared"
        first.unresolved_skin.group_map_record_ids = ["source-map:shared", "source-map:duplicate"]
        first.unresolved_skin.group_maps[1] = list(first.unresolved_skin.group_maps[0])
        second = scene.add_box("Second mesh", (1.0, 1.0, 1.0))
        second.unresolved_skin = copy.deepcopy(first.unresolved_skin)
        second.unresolved_skin.source_object_record_id = "source-object:second"
        second.unresolved_skin.source_mesh_record_id = "source-mesh:second"
        scene.validate()
        return scene, [first, second], rig

    def _choices(self, mesh, rig, map_index=0):
        names = mesh.unresolved_skin.group_maps[map_index]
        by_name = {bone.name.casefold(): bone.id for bone in rig.bones}
        return [by_name.get(name.casefold()) for name in names]

    def test_candidates_distinguish_armature_link_from_missing_map_ownership(self):
        scene, mesh, rig = self._scene()
        report = scene.unresolved_skin_diagnostics(mesh.id, rig.id)
        self.assertEqual("strong_non_authoritative", report["candidates"][0]["evidence"][0]["category"])
        self.assertEqual("missing", report["candidates"][0]["evidence"][2]["category"])
        self.assertEqual("missing_evidence", report["ownership_classification"])
        self.assertEqual("plausible_but_unconfirmed", report["candidates"][0]["confidence_classification"])
        self.assertTrue(report["candidates"][0]["user_confirmation_required"])
        self.assertIsNotNone(report["candidates"][1]["duplicate_of_candidate"])

    def test_candidate_preview_is_deterministic_and_does_not_change_scene_data(self):
        scene, mesh, rig = self._scene()
        before = scene.to_dict()
        mapping = self._choices(mesh, rig)
        first, report_a = scene.unresolved_skin_candidate(mesh.id, rig.id, 0, mapping)
        second, report_b = scene.unresolved_skin_candidate(mesh.id, rig.id, 0, mapping)
        self.assertEqual(first.to_dict(), second.to_dict())
        self.assertEqual(report_a["fingerprint"], report_b["fingerprint"])
        self.assertEqual(before, scene.to_dict())
        self.assertEqual(len(mesh.mesh.vertices), report_a["evidence"]["weighted_vertices"])
        self.assertEqual(len(rig.bones), 1)

    def test_stale_approval_is_rejected_without_mutation(self):
        scene, mesh, rig = self._scene()
        engine = OperationEngine(scene)
        mapping = self._choices(mesh, rig)
        fingerprint = scene.unresolved_skin_fingerprint(mesh.id, rig.id, 0, mapping)
        mesh.mesh.vertices[0] = (mesh.mesh.vertices[0][0] + 0.01, *mesh.mesh.vertices[0][1:])
        before = scene.to_dict()
        generation = engine.generation
        with self.assertRaisesRegex(OperationError, "changed after preview"):
            engine.execute("resolve_imported_skin", {
                "object_id": mesh.id, "skeleton_id": rig.id, "group_map_index": 0,
                "bone_ids": mapping, "expected_fingerprint": fingerprint,
            })
        self.assertEqual(before, scene.to_dict())
        self.assertEqual(generation, engine.generation)

    def test_approval_rejection_and_return_to_unresolved_are_undoable_and_persisted(self):
        scene, mesh, rig = self._scene()
        engine = OperationEngine(scene)
        mapping = self._choices(mesh, rig)
        fingerprint = scene.unresolved_skin_fingerprint(mesh.id, rig.id, 0, mapping)
        before = scene.to_dict()
        engine.execute("reject_imported_skin_candidate", {
            "object_id": mesh.id, "skeleton_id": rig.id, "group_map_index": 0,
            "bone_ids": mapping, "expected_fingerprint": fingerprint,
        })
        self.assertEqual("rejected", scene.objects[mesh.id].unresolved_skin.review_decisions[-1]["decision"])
        self.assertIsNone(scene.objects[mesh.id].skin_binding)
        self.assertTrue(engine.undo())
        self.assertEqual(before, scene.to_dict())
        self.assertTrue(engine.redo())

        fingerprint = scene.unresolved_skin_fingerprint(mesh.id, rig.id, 0, mapping)
        original_vertices = list(mesh.mesh.vertices)
        engine.execute("resolve_imported_skin", {
            "object_id": mesh.id, "skeleton_id": rig.id, "group_map_index": 0,
            "bone_ids": mapping, "expected_fingerprint": fingerprint,
        })
        self.assertEqual("approved", scene.objects[mesh.id].unresolved_skin.review_decisions[-1]["decision"])
        self.assertIsNotNone(scene.objects[mesh.id].skin_binding)
        approved_state = scene.to_dict()
        self.assertTrue(engine.undo())
        self.assertIsNone(scene.objects[mesh.id].skin_binding)
        self.assertEqual("rejected", scene.objects[mesh.id].unresolved_skin.review_decisions[-1]["decision"])
        self.assertTrue(engine.redo())
        self.assertEqual(approved_state, scene.to_dict())
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "reviewed.nexus"
            save_scene_project(path, name="Reviewed skin", scene=scene,
                               assets={"source": b"unchanged source asset"})
            reopened = load_scene_project(path).scene
        saved = reopened.objects[mesh.id]
        self.assertEqual(scene.objects[mesh.id].unresolved_skin.to_dict(), saved.unresolved_skin.to_dict())
        self.assertEqual("approved", saved.unresolved_skin.review_decisions[-1]["decision"])
        self.assertEqual(original_vertices, saved.skin_binding.rest_vertices)

        engine.execute("return_imported_skin_to_unresolved", {
            "object_id": mesh.id, "skeleton_id": rig.id,
        })
        self.assertIsNone(scene.objects[mesh.id].skin_binding)
        self.assertEqual(original_vertices, scene.objects[mesh.id].mesh.vertices)
        self.assertEqual("returned_to_unresolved",
                         scene.objects[mesh.id].unresolved_skin.review_decisions[-1]["decision"])
        returned = scene.to_dict()
        self.assertTrue(engine.undo())
        self.assertIsNotNone(scene.objects[mesh.id].skin_binding)
        self.assertTrue(engine.redo())
        self.assertEqual(returned, scene.to_dict())

    def test_creator_confirmed_multi_mesh_assignment_is_detached_atomic_and_undoable(self):
        scene, meshes, rig = self._batch_scene()
        remaining = scene.add_box("Still unresolved mesh", (1.0, 1.0, 1.0))
        remaining.unresolved_skin = copy.deepcopy(meshes[0].unresolved_skin)
        remaining.unresolved_skin.source_object_record_id = "source-object:remaining"
        remaining.unresolved_skin.source_mesh_record_id = "source-mesh:remaining"
        remaining_id = remaining.id
        scene.validate()
        engine = OperationEngine(scene)
        mesh_ids = [mesh.id for mesh in meshes]
        assignments = []
        source_snapshots = []
        for mesh in meshes:
            unresolved = mesh.unresolved_skin
            source_snapshots.append(unresolved.to_dict())
            bone_ids = self._choices(mesh, rig, 0)
            _binding, report = scene.unresolved_skin_candidate(mesh.id, rig.id, 0, bone_ids)
            assignments.append({
                "object_id": mesh.id, "group_map_index": 0, "bone_ids": bone_ids,
                "expected_fingerprint": report["fingerprint"],
            })
        preview_scene = scene.to_dict()
        with self.assertRaisesRegex(OperationError, "explicit creator confirmation"):
            engine.execute("resolve_imported_skin_batch", {
                "skeleton_id": rig.id, "assignments": assignments, "object_ids": mesh_ids,
                "confirmed": False,
            })
        self.assertEqual(preview_scene, scene.to_dict())
        meshes = [scene.objects[mesh_id] for mesh_id in mesh_ids]
        remaining = scene.objects[remaining_id]
        rig = scene.skeletons[rig.id]

        result = engine.execute("resolve_imported_skin_batch", {
            "skeleton_id": rig.id, "assignments": assignments, "object_ids": mesh_ids,
            "confirmed": True,
        })
        self.assertEqual(2, result.details["approved_mesh_count"])
        self.assertTrue(all(mesh.skin_binding is not None for mesh in meshes))
        self.assertIsNone(remaining.skin_binding)
        for mesh, source in zip(meshes, source_snapshots):
            approved_source = mesh.unresolved_skin.to_dict()
            self.assertEqual(source["group_maps"], approved_source["group_maps"])
            self.assertEqual(source["indexed_weights"], approved_source["indexed_weights"])
            self.assertEqual(source.get("raw_weight_records"), approved_source.get("raw_weight_records"))
            self.assertEqual("creator_confirmed_batch",
                             mesh.unresolved_skin.review_decisions[-1]["assignment_scope"])
            self.assertEqual("approved", mesh.unresolved_skin.review_decisions[-1]["decision"])
        approved = scene.to_dict()
        with self.assertRaisesRegex(ColladaExportError, "mesh is not bound"):
            rigged_collada_preflight(scene, remaining, "sl_fitted")
        self.assertTrue(engine.undo())
        self.assertEqual(preview_scene, scene.to_dict())
        self.assertTrue(all(scene.objects[mesh.id].skin_binding is None for mesh in meshes))
        self.assertTrue(engine.redo())
        self.assertEqual(approved, scene.to_dict())

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "creator-approved-batch.nexus"
            save_scene_project(path, name="Creator approved batch", scene=scene)
            reopened = load_scene_project(path).scene
        for mesh in meshes:
            saved = reopened.objects[mesh.id]
            self.assertEqual(mesh.unresolved_skin.to_dict(), saved.unresolved_skin.to_dict())
            self.assertEqual(mesh.skin_binding.to_dict(), saved.skin_binding.to_dict())
        self.assertIsNone(reopened.objects[remaining.id].skin_binding)

    def test_creator_batch_rejects_stale_and_duplicate_mesh_assignments_atomically(self):
        scene, meshes, rig = self._batch_scene()
        assignments = []
        for mesh in meshes:
            bone_ids = self._choices(mesh, rig, 0)
            _binding, report = scene.unresolved_skin_candidate(mesh.id, rig.id, 0, bone_ids)
            assignments.append({
                "object_id": mesh.id, "group_map_index": 0, "bone_ids": bone_ids,
                "expected_fingerprint": report["fingerprint"],
            })
        engine = OperationEngine(scene)
        stale_duplicate = [dict(assignments[0]), dict(assignments[1])]
        stale_duplicate[1]["object_id"] = stale_duplicate[0]["object_id"]
        before = scene.to_dict()
        with self.assertRaisesRegex(OperationError, "distinct meshes"):
            engine.execute("resolve_imported_skin_batch", {
                "skeleton_id": rig.id, "assignments": stale_duplicate,
                "object_ids": [item["object_id"] for item in stale_duplicate], "confirmed": True,
            })
        self.assertEqual(before, scene.to_dict())
        meshes = [scene.objects[mesh.id] for mesh in meshes]
        rig = scene.skeletons[rig.id]

        engine.protect(meshes[0].id, "review-protected mesh")
        protected_before = scene.to_dict()
        with self.assertRaisesRegex(OperationError, "protected component"):
            engine.execute("resolve_imported_skin_batch", {
                "skeleton_id": rig.id, "assignments": assignments,
                "object_ids": [item["object_id"] for item in assignments], "confirmed": True,
            })
        self.assertEqual(protected_before, scene.to_dict())
        meshes = [scene.objects[mesh.id] for mesh in meshes]
        rig = scene.skeletons[rig.id]
        engine.unprotect(meshes[0].id)
        self.assertEqual(before, scene.to_dict())

        malformed = [dict(assignments[0]), dict(assignments[1])]
        malformed[1]["group_map_index"] = 99
        with self.assertRaisesRegex(OperationError, "candidate no longer exists"):
            engine.execute("resolve_imported_skin_batch", {
                "skeleton_id": rig.id, "assignments": malformed,
                "object_ids": [item["object_id"] for item in malformed], "confirmed": True,
            })
        self.assertEqual(before, scene.to_dict())
        meshes = [scene.objects[mesh.id] for mesh in meshes]

        meshes[1].mesh.vertices[0] = (meshes[1].mesh.vertices[0][0] + 0.01,
                                      *meshes[1].mesh.vertices[0][1:])
        changed_before = scene.to_dict()
        with self.assertRaisesRegex(OperationError, "changed after preview"):
            engine.execute("resolve_imported_skin_batch", {
                "skeleton_id": rig.id, "assignments": assignments,
                "object_ids": [item["object_id"] for item in assignments], "confirmed": True,
            })
        self.assertEqual(changed_before, scene.to_dict())
        self.assertTrue(all(mesh.skin_binding is None for mesh in meshes))

    def test_candidate_validation_reports_invalid_indices_and_nonfinite_weights(self):
        scene, mesh, rig = self._scene()
        unresolved = mesh.unresolved_skin
        unresolved.indexed_weights[0] = {3: 1.0}
        report = scene.unresolved_skin_diagnostics(mesh.id, rig.id)
        self.assertEqual([3], report["candidates"][0]["invalid_weight_indices"])
        with self.assertRaisesRegex(SceneError, "outside this candidate map"):
            scene.unresolved_skin_candidate(mesh.id, rig.id, 0, self._choices(mesh, rig))
        unresolved.indexed_weights[0] = {0: float("nan")}
        report = scene.unresolved_skin_diagnostics(mesh.id, rig.id)
        self.assertGreater(report["candidates"][0]["nonfinite_weights"], 0)
        self.assertFalse(report["candidates"][0]["preview_valid"])

    def test_invalid_candidate_can_be_rejected_without_preview_or_scene_binding(self):
        scene, mesh, rig = self._scene()
        group_name = mesh.unresolved_skin.group_maps[0][0]
        mesh.unresolved_skin.group_maps = [[group_name], [group_name, "Unused Source Group"]]
        mesh.unresolved_skin.indexed_weights[0] = {1: 1.0}
        mapping = [None]
        self.assertFalse(scene.unresolved_skin_diagnostics(mesh.id, rig.id)["candidates"][0]["preview_valid"])
        fingerprint = scene.unresolved_skin_fingerprint(mesh.id, rig.id, 0, mapping)
        engine = OperationEngine(scene)
        before_binding = mesh.skin_binding
        before_vertices = list(mesh.mesh.vertices)
        engine.execute("reject_imported_skin_candidate", {
            "object_id": mesh.id, "skeleton_id": rig.id, "group_map_index": 0,
            "bone_ids": mapping, "expected_fingerprint": fingerprint,
        })
        self.assertEqual("rejected", mesh.unresolved_skin.review_decisions[-1]["decision"])
        self.assertEqual(before_binding, mesh.skin_binding)
        self.assertEqual(before_vertices, mesh.mesh.vertices)
        self.assertTrue(engine.undo())
        self.assertEqual([], scene.objects[mesh.id].unresolved_skin.review_decisions)

    def test_duplicate_raw_influence_records_are_preserved_and_block_preview(self):
        scene, mesh, rig = self._scene()
        mesh.unresolved_skin.raw_weight_records = [
            [[0, 0.8], [0, 0.6]] if index == 0 else [[0, 1.0]]
            for index in range(len(mesh.mesh.vertices))
        ]
        mesh.unresolved_skin.indexed_weights[0] = {0: 1.4}
        report = scene.unresolved_skin_diagnostics(mesh.id, rig.id)
        candidate = report["candidates"][0]
        self.assertEqual(1, candidate["duplicate_weight_records"])
        self.assertEqual(1, candidate["conflicting_duplicate_weight_records"])
        self.assertFalse(candidate["preview_valid"])
        restored = Scene.from_dict(scene.to_dict()).objects[mesh.id].unresolved_skin
        self.assertEqual(mesh.unresolved_skin.raw_weight_records, restored.raw_weight_records)

    def test_real_ruth2_inventory_keeps_all_meshes_unresolved_without_owner_evidence(self):
        source = (Path(__file__).resolve().parents[2] / "Test Files"
                  / "Ruth2v4Dev_PartialLindenSkeleton (1).blend")
        if not source.is_file():
            self.skipTest("repository Ruth2 source fixture is unavailable")
        scene = Scene()
        result = import_asset(source, scene)
        rig = next(iter(scene.skeletons.values()))
        rows = [scene.objects[item] for item in result.object_ids]
        self.assertEqual(18, len(rows))
        self.assertEqual(128, len(rig.bones))
        self.assertEqual(0, len(rig.bound_object_ids()))
        self.assertTrue(all(obj.unresolved_skin is not None for obj in rows))
        self.assertTrue(all(obj.skin_binding is None for obj in rows))
        self.assertEqual(324, sum(len(obj.unresolved_skin.group_maps) for obj in rows))
        mesh_report = scene.unresolved_skin_diagnostics(rows[0].id, rig.id)
        self.assertEqual(13, mesh_report["unique_candidate_count"])
        self.assertEqual(18, len(set(rows[0].unresolved_skin.group_map_record_ids)))
        # The file proves which armature each mesh uses, but every object has
        # the same detached map candidate set and no per-object map pointer.
        # Exact name correspondence can make a candidate plausible; it cannot
        # establish which map belonged to which mesh.
        self.assertEqual(12, sum(obj.unresolved_skin.source_linkage == "armature_modifier"
                                  for obj in rows))
        self.assertEqual(6, sum(obj.unresolved_skin.source_linkage == "armature_parent"
                                for obj in rows))
        self.assertEqual({"OBLinden Skeleton"},
                         {obj.unresolved_skin.source_armature_name for obj in rows})
        self.assertEqual({"blend-object:2545df99d08"},
                         {obj.unresolved_skin.source_armature_record_id for obj in rows})
        self.assertEqual(18, len({obj.unresolved_skin.source_object_record_id for obj in rows}))
        self.assertEqual(18, len({obj.unresolved_skin.source_mesh_record_id for obj in rows}))
        self.assertEqual(1, len({tuple(obj.unresolved_skin.group_map_record_ids) for obj in rows}))
        self.assertEqual(13, len({tuple(names) for names in rows[0].unresolved_skin.group_maps}))
        bone_names = {bone.name.casefold() for bone in rig.bones}
        for obj in rows:
            diagnostics = scene.unresolved_skin_diagnostics(obj.id, rig.id)
            self.assertEqual("missing_evidence", diagnostics["ownership_classification"])
            self.assertEqual("unresolved", diagnostics["binding_status"])
            self.assertEqual(18, diagnostics["candidate_count"])
            self.assertEqual(18, diagnostics["same_detached_candidate_set_mesh_count"])
            self.assertFalse(diagnostics["same_detached_candidate_set_is_ownership_evidence"])
            self.assertTrue(all(candidate["ownership_classification"] == "missing_evidence"
                                for candidate in diagnostics["candidates"]))
            self.assertTrue(all(candidate["user_confirmation_required"]
                                for candidate in diagnostics["candidates"]))
            self.assertTrue(all(len(candidate["unmatched_group_names"]) == 0
                                for candidate in diagnostics["candidates"]))
            self.assertTrue(all(candidate["exact_bone_name_matches"] == len(group_map)
                                for candidate, group_map in zip(
                                    diagnostics["candidates"], obj.unresolved_skin.group_maps)))
            self.assertTrue(all(any(item["scope"] == "mesh_to_weight_map"
                                    and item["category"] == "missing"
                                    for item in candidate["evidence"])
                                for candidate in diagnostics["candidates"]))
        self.assertEqual(128, len(bone_names))
        self.assertEqual(38057, sum(len(obj.unresolved_skin.raw_weight_records) for obj in rows))
        self.assertEqual(66406, sum(
            sum(len(row) for row in obj.unresolved_skin.raw_weight_records) for obj in rows
        ))
        self.assertEqual(0, sum(
            scene.unresolved_skin_diagnostics(obj.id, rig.id)["ownership_classification"] == "authoritative_source_linkage"
            for obj in rows
        ))
        self.assertTrue(all(obj.unresolved_skin.source_linkage in {"armature_modifier", "armature_parent"}
                            for obj in rows))
        self.assertEqual(1, len(result.source_documents))
        document = result.source_documents[0]
        self.assertEqual("Ruth2v4Dev_PartialLindenSkeleton (1).blend", document.filename)
        self.assertEqual(11_321_928, document.size)
        self.assertEqual("ea9c523da81753687c27e15000c77e27ec7f77ecaba7fded0b258a30eaddbdcb",
                         document.sha256)
        self.assertTrue(any("ambiguous Blender vertex-group ownership" in warning
                            for warning in result.warnings))
        from aurora_standalone.viewer_collision_baselines import collision_baseline_status
        self.assertEqual(0, collision_baseline_status(rig)["matched"])
        self.assertEqual(24, collision_baseline_status(rig)["expected"])
        from aurora_standalone.skeleton_compatibility import skeleton_compatibility_report
        compatibility = skeleton_compatibility_report(rig)
        self.assertEqual((26, 26, 0), (
            compatibility["families"]["classic"]["matched_names"],
            compatibility["families"]["classic"]["expected_bones"],
            len(compatibility["families"]["classic"]["parent_mismatches"]),
        ))
        self.assertEqual((102, 133, 31, 2, 3, 97), (
            compatibility["families"]["bento"]["matched_names"],
            compatibility["families"]["bento"]["expected_bones"],
            len(compatibility["families"]["bento"]["missing_bones"]),
            len(compatibility["families"]["bento"]["parent_mismatches"]),
            compatibility["families"]["bento"]["transform_matches"],
            len(compatibility["families"]["bento"]["transform_differences"]),
        ))
        self.assertEqual((0, 26), (compatibility["collision_volume_baseline"]["matched"],
                                    compatibility["collision_volume_baseline"]["expected"]))
        self.assertTrue(all(bone.source_bind_matrix is None for bone in rig.bones))
        self.assertTrue(all(bone.joint_position_offset is None for bone in rig.bones))

        # Preserve the raw maps and untouched source file through a real
        # project round trip. None of these records becomes an approved bind.
        raw_unresolved = [obj.unresolved_skin.to_dict() for obj in rows]
        with tempfile.TemporaryDirectory() as folder:
            project_path = Path(folder) / "ruth2-unresolved.nexus"
            save_scene_project(project_path, name="Ruth2 source evidence", scene=scene,
                               assets=result.assets, media_types=result.media_types,
                               source_documents=result.source_documents)
            reopened = load_scene_project(project_path)
            self.assertEqual(source.read_bytes(), reopened.metadata.read_asset(document.asset_id))
        self.assertEqual(1, len(reopened.source_documents))
        self.assertEqual(raw_unresolved,
                         [reopened.scene.objects[item].unresolved_skin.to_dict()
                          for item in result.object_ids])
        with self.assertRaisesRegex(ColladaExportError, "mesh is not bound"):
            rigged_collada_preflight(reopened.scene, reopened.scene.objects[rows[0].id], "sl_fitted")

    def test_ruth2_related_dae_geometry_does_not_resolve_weight_map_ownership(self):
        import xml.etree.ElementTree as ET
        import collada
        import numpy as np

        files = Path(__file__).resolve().parents[2] / "Test Files"
        full_dae_path = files / "Ruth2v4.dae"
        dae_path = files / "Ruth2v4Body.dae"
        dev_blend_path = files / "Ruth2v4Dev.blend"
        partial_blend_path = files / "Ruth2v4Dev_PartialLindenSkeleton (1).blend"
        if not all(path.is_file() for path in (full_dae_path, dae_path,
                                               dev_blend_path, partial_blend_path)):
            self.skipTest("one or more Ruth2 comparison fixtures are unavailable")

        full_dae = collada.Collada(str(full_dae_path))
        self.assertEqual(0, len(full_dae.errors))
        full_geometry = next(iter(full_dae.geometries))
        full_positions = next(source for key, source in full_geometry.sourceById.items()
                              if key.endswith("-positions"))
        full_vertices = np.asarray(full_positions.data, dtype=float).reshape(-1, 3)
        full_controller = next(iter(full_dae.controllers))
        self.assertEqual((10708, 3), full_vertices.shape)
        self.assertEqual(103, len(full_controller.weight_joints))
        self.assertEqual(10708, len(full_controller.vcounts))
        self.assertEqual(23646, len(full_controller.weights))
        dev_scene = Scene()
        dev_result = import_asset(dev_blend_path, dev_scene)
        self.assertEqual(25, sum(hasattr(dev_scene.objects[item].mesh, "vertices")
                                 for item in dev_result.object_ids
                                 if item in dev_scene.objects))
        self.assertEqual(0, len(dev_scene.skeletons))
        main_mesh = next(obj for obj in dev_scene.objects.values() if obj.name == "Ruth2v4")
        main_difference = np.abs(np.asarray([(y, -x, z) for x, y, z in full_vertices])
                                 - np.asarray(main_mesh.mesh.vertices))
        self.assertEqual((10708, 3), main_difference.shape)
        self.assertLess(float(main_difference.max()), 0.00001)

        dae = collada.Collada(str(dae_path))
        self.assertEqual(0, len(dae.errors))
        geometry = next(iter(dae.geometries))
        position_source = next(source for key, source in geometry.sourceById.items()
                               if key.endswith("-positions"))
        dae_vertices = np.asarray(position_source.data, dtype=float).reshape(-1, 3)
        self.assertEqual((6227, 3), dae_vertices.shape)
        controller = next(iter(dae.controllers))
        self.assertEqual(103, len(controller.weight_joints))
        self.assertEqual(6227, len(controller.vcounts))
        self.assertEqual(12653, len(controller.weights))

        partial_scene = Scene()
        partial_result = import_asset(partial_blend_path, partial_scene)
        body = next(partial_scene.objects[item] for item in partial_result.object_ids
                    if item in partial_scene.objects
                    and partial_scene.objects[item].name == "Ruth2v4Body")
        converted = np.asarray([(y, -x, z) for x, y, z in dae_vertices])
        difference = np.abs(converted - np.asarray(body.mesh.vertices))
        self.assertEqual((6227, 3), difference.shape)
        self.assertLess(float(difference.max()), 0.00001)
        self.assertIsNotNone(body.unresolved_skin)
        self.assertIsNone(body.skin_binding)

        # Same ordered joint palette and geometry indices are evidence of a
        # related body mesh, but numeric weight records differ; the DAE is not
        # authoritative ownership evidence for either detached candidate map.
        root = ET.parse(dae_path).getroot()
        ns = {"c": "http://www.collada.org/2005/11/COLLADASchema"}
        skin = root.find(".//c:controller/c:skin", ns)
        vertex_weights = skin.find("c:vertex_weights", ns)
        inputs = {item.get("semantic"): item for item in vertex_weights.findall("c:input", ns)}
        offsets = {semantic: int(item.get("offset")) for semantic, item in inputs.items()}
        sources = {item.get("id"): item for item in skin.findall("c:source", ns)}
        joint_source_id = inputs["JOINT"].get("source")[1:]
        weight_source_id = inputs["WEIGHT"].get("source")[1:]
        joint_names = sources[joint_source_id].find("c:Name_array", ns).text.split()
        weight_values = [float(value) for value in
                         sources[weight_source_id].find("c:float_array", ns).text.split()]
        counts = [int(value) for value in vertex_weights.find("c:vcount", ns).text.split()]
        indices = [int(value) for value in vertex_weights.find("c:v", ns).text.split()]
        dae_rows = []
        cursor = 0
        for count in counts:
            row = {}
            for _ in range(count):
                joint_index = indices[cursor + offsets["JOINT"]]
                weight_index = indices[cursor + offsets["WEIGHT"]]
                cursor += len(offsets)
                name = joint_names[joint_index]
                row[name] = row.get(name, 0.0) + weight_values[weight_index]
            dae_rows.append(row)
        self.assertEqual(tuple(joint_names), tuple(body.unresolved_skin.group_maps[0]))
        mismatching_rows = 0
        for source_row, dae_row in zip(body.unresolved_skin.indexed_weights, dae_rows):
            source_by_name = {joint_names[index]: value for index, value in source_row.items()}
            if source_by_name.keys() != dae_row.keys() or any(
                    abs(source_by_name[name] - dae_row[name]) > 2e-6 for name in source_by_name):
                mismatching_rows += 1
        self.assertEqual(775, mismatching_rows)
        self.assertEqual(18, len(body.unresolved_skin.group_maps))
        self.assertEqual(18, len(partial_scene.objects))
        self.assertTrue(all(obj.unresolved_skin is not None and obj.skin_binding is None
                            for obj in partial_scene.objects.values()))


if __name__ == "__main__":
    unittest.main()
