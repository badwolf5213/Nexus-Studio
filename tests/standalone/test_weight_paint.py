# SPDX-License-Identifier: GPL-2.0-or-later
"""Undoable editable skin-weight layer and brush-operation regressions."""

from __future__ import annotations

import copy
import importlib.util
import math
import struct
import tempfile
import threading
import unittest
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

from nexus_studio.collada_export import ColladaExportError, export_collada
from nexus_studio.operations import OperationEngine, OperationError
from nexus_studio.rigging import SkinBinding
from nexus_studio.scene import Scene, SceneError
from nexus_studio.scene_project import load_scene_project, save_scene_project
from nexus_studio.gpu_viewport import build_mesh_geometry
from nexus_studio.rigging import weight_color
from nexus_studio.viewport import ViewportState
from nexus_studio.viewport_render import project_scene
from nexus_studio.universal_import import import_asset
from nexus_studio.skin_transfer import (
    _TriangleTree,
    preview_clothing_binding_transfer, preview_weight_transfer,
)
from nexus_studio.weight_occlusion import (
    MAX_VISIBILITY_CACHE_BYTES, VisibilityTreeCache, prepare_visibility_tree,
)


class WeightPaintModelTests(unittest.TestCase):
    def setUp(self):
        self.scene = Scene()
        self.mesh = self.scene.add_box("Weighted mesh", (1.0, 1.0, 1.0))
        self.rig = self.scene.create_skeleton("Test skeleton")
        child = self.scene.add_bone(self.rig.id, "Child", (0.0, 0.0, 1.0), (0.0, 0.0, 2.0),
                                    self.rig.bones[0].id)
        self.bone_a, self.bone_b = self.rig.bones[0].id, child.id
        self.scene.bind_mesh(self.mesh.id, self.rig.id)
        binding = self.mesh.skin_binding
        binding.weights = [{self.bone_a: 0.5, self.bone_b: 0.5}
                           for _ in self.mesh.mesh.vertices]
        binding.source_weights = copy.deepcopy(binding.weights)
        self.scene.validate()
        self.engine = OperationEngine(self.scene)

    def edit(self, mode, value, *, vertices=None, strength=1.0, locked=None):
        return self.engine.execute("edit_skin_weights", {
            "object_id": self.mesh.id, "skeleton_id": self.rig.id,
            "bone_id": self.bone_b, "vertex_indices": vertices or [0],
            "mode": mode, "value": value, "strength": strength,
            **({"locked_bone_ids": locked} if locked is not None else {}),
        })

    def test_numeric_replace_add_subtract_erase_and_source_restore(self):
        baseline = copy.deepcopy(self.mesh.skin_binding.source_weights)
        self.edit("replace", 0.8)
        self.assertAlmostEqual(0.8, self.mesh.skin_binding.weights[0][self.bone_b])
        self.assertAlmostEqual(0.2, self.mesh.skin_binding.weights[0][self.bone_a])
        self.assertEqual(baseline, self.mesh.skin_binding.source_weights)
        self.edit("add", 0.5)
        self.assertAlmostEqual(0.9, self.mesh.skin_binding.weights[0][self.bone_b])
        self.edit("subtract", 0.5)
        self.assertAlmostEqual(0.45, self.mesh.skin_binding.weights[0][self.bone_b])
        self.edit("erase", 1.0)
        self.assertNotIn(self.bone_b, self.mesh.skin_binding.weights[0])
        self.engine.execute("restore_original_skin_weights", {
            "object_id": self.mesh.id, "skeleton_id": self.rig.id,
        })
        self.assertEqual(baseline, self.mesh.skin_binding.weights)

    def test_smooth_uses_one_ring_mesh_adjacency(self):
        binding = self.mesh.skin_binding
        binding.weights[0] = {self.bone_a: 0.5, self.bone_b: 0.5}
        binding.weights[1] = {self.bone_a: 1.0}
        binding.weights[2] = {self.bone_a: 1.0}
        self.scene.validate()
        adjacent = {second if first == 0 else first
                    for first, second in self.mesh.mesh.edges if first == 0 or second == 0}
        self.assertTrue(adjacent)
        average = sum(binding.weights[index].get(self.bone_b, 0.0) for index in adjacent) / len(adjacent)
        self.edit("smooth", 0.0, strength=0.5)
        expected = (0.5 + average) * 0.5
        self.assertAlmostEqual(expected, self.mesh.skin_binding.weights[0][self.bone_b])
        self.assertAlmostEqual(1.0, sum(self.mesh.skin_binding.weights[0].values()))

    def test_visibility_tree_preparation_reports_progress_and_reuses_exact_geometry(self):
        cache = VisibilityTreeCache(max_bytes=MAX_VISIBILITY_CACHE_BYTES)
        points = tuple(self.mesh.mesh.vertices)
        faces = tuple(tuple(face) for face in self.mesh.mesh.faces)
        reports = []
        prepared, cache_hit = prepare_visibility_tree(
            points, faces, cache=cache, progress=lambda done, phase: reports.append((done, phase)),
        )
        self.assertFalse(cache_hit)
        self.assertTrue(reports)
        self.assertGreater(prepared.triangle_count, 0)
        self.assertGreater(prepared.estimated_bytes, 0)
        reused, cache_hit = prepare_visibility_tree(
            points, faces, cache=cache,
        )
        self.assertTrue(cache_hit)
        self.assertIs(prepared.tree, reused.tree)
        changed_points = list(points)
        changed_points[0] = (changed_points[0][0] + 0.01, *changed_points[0][1:])
        replaced, cache_hit = prepare_visibility_tree(tuple(changed_points), faces, cache=cache)
        self.assertFalse(cache_hit)
        self.assertIsNot(prepared.tree, replaced.tree)
        cache.max_bytes = 0
        _, cache_hit = prepare_visibility_tree(points, faces, cache=cache)
        self.assertFalse(cache_hit)
        self.assertEqual(0, cache.retained_bytes)
        changed_faces = list(faces)
        changed_faces[0] = tuple(reversed(changed_faces[0]))
        _, cache_hit = prepare_visibility_tree(points, tuple(changed_faces), cache=cache)
        self.assertFalse(cache_hit)

    def test_visibility_tree_cancellation_and_cache_budget_fail_closed(self):
        cache = VisibilityTreeCache(max_bytes=0)
        cancelled = threading.Event()
        cancelled.set()
        with self.assertRaisesRegex(SceneError, "cancelled"):
            prepare_visibility_tree(
                tuple(self.mesh.mesh.vertices), tuple(tuple(face) for face in self.mesh.mesh.faces),
                cache=cache, cancel_event=cancelled,
            )
        prepared, hit = prepare_visibility_tree(
            tuple(self.mesh.mesh.vertices), tuple(tuple(face) for face in self.mesh.mesh.faces),
            cache=cache,
        )
        self.assertFalse(hit)
        self.assertGreater(prepared.estimated_bytes, 0)
        self.assertEqual(0, cache.retained_bytes)

    def test_visibility_tree_cancels_during_bvh_build_and_keeps_triangle_cap(self):
        cache = VisibilityTreeCache()
        points = ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
        faces = [(0, 1, 2)] * 4096
        cancelled = threading.Event()

        def report(_value, phase):
            if phase == "Building visibility acceleration":
                cancelled.set()

        with self.assertRaisesRegex(SceneError, "cancelled"):
            prepare_visibility_tree(points, faces, cache=cache, cancel_event=cancelled,
                                    progress=report)
        self.assertEqual(0, cache.retained_bytes)
        over_limit = [(0, 1, 2)] * 250_001
        with self.assertRaisesRegex(SceneError, "250,000 triangles"):
            prepare_visibility_tree(points, over_limit, cache=cache)

    def test_locked_influences_reject_infeasible_edit_transactionally(self):
        before = self.scene.to_dict()
        generation = self.engine.generation
        with self.assertRaisesRegex(OperationError, "Locked influences"):
            self.edit("replace", 0.8, locked=[self.bone_a])
        self.assertEqual(before, self.scene.to_dict())
        self.assertEqual(generation, self.engine.generation)

    def test_explicit_weight_copy_paste_is_compatible_locked_and_undoable(self):
        binding = self.mesh.skin_binding
        baseline = copy.deepcopy(binding.source_weights)
        binding.weights[0] = {self.bone_b: 1.0}
        self.engine = OperationEngine(self.scene)
        copied = dict(binding.weights[0])
        result = self.engine.execute("paste_skin_weights", {
            "object_id": self.mesh.id, "skeleton_id": self.rig.id,
            "vertex_weights": {1: copied, 2: copied}, "policy": "replace",
        })
        self.assertEqual(2, result.details["pasted_vertices"])
        self.assertEqual(copied, binding.weights[1])
        self.assertEqual(copied, binding.weights[2])
        self.assertEqual(baseline, binding.source_weights)
        pasted = copy.deepcopy(binding.weights)
        self.assertTrue(self.engine.undo())
        self.assertNotEqual(pasted, self.scene.objects[self.mesh.id].skin_binding.weights)
        self.assertTrue(self.engine.redo())
        self.assertEqual(pasted, self.scene.objects[self.mesh.id].skin_binding.weights)

    def test_weight_paste_rejects_unknown_bones_and_locked_conflicts(self):
        before = copy.deepcopy(self.scene.to_dict())
        unknown = str(uuid.uuid4())
        with self.assertRaisesRegex(OperationError, "absent from the target skeleton"):
            self.engine.execute("paste_skin_weights", {
                "object_id": self.mesh.id, "skeleton_id": self.rig.id,
                "vertex_weights": {0: {unknown: 1.0}},
            })
        with self.assertRaisesRegex(OperationError, "Locked influences"):
            self.engine.execute("paste_skin_weights", {
                "object_id": self.mesh.id, "skeleton_id": self.rig.id,
                "vertex_weights": {0: {self.bone_a: 1.0}},
                "locked_bone_ids": [self.bone_a],
            })
        self.assertEqual(before, self.scene.to_dict())

    def test_undo_redo_and_project_round_trip_keep_source_and_editable_layers(self):
        original = copy.deepcopy(self.mesh.skin_binding.source_weights)
        self.edit("replace", 0.75)
        edited = copy.deepcopy(self.mesh.skin_binding.weights)
        self.assertTrue(self.engine.undo())
        self.assertEqual(original, self.scene.objects[self.mesh.id].skin_binding.weights)
        self.assertEqual(original, self.scene.objects[self.mesh.id].skin_binding.source_weights)
        self.assertTrue(self.engine.redo())
        self.assertEqual(edited, self.scene.objects[self.mesh.id].skin_binding.weights)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "painted.nexus"
            save_scene_project(path, name="Weight edit", scene=self.scene)
            reopened = load_scene_project(path).scene.objects[self.mesh.id].skin_binding
        self.assertEqual(edited, reopened.weights)
        self.assertEqual(original, reopened.source_weights)

    def test_legacy_binding_without_source_baseline_remains_supported(self):
        data = self.mesh.skin_binding.to_dict()
        data.pop("source_weights")
        legacy = SkinBinding.from_dict(data)
        self.assertIsNone(legacy.source_weights)
        self.scene.objects[self.mesh.id].skin_binding = legacy
        with self.assertRaisesRegex(SceneError, "no verified original"):
            self.scene.restore_original_skin_weights(self.mesh.id)

    def test_unresolved_import_cannot_be_painted_and_invalid_values_are_rejected(self):
        self.mesh.skin_binding = None
        with self.assertRaisesRegex(SceneError, "requires a confirmed"):
            self.scene.edit_skin_weights(self.mesh.id, [0], self.bone_b, "replace", 0.5)
        self.mesh.skin_binding = SkinBinding(self.rig.id, list(self.mesh.mesh.vertices),
                                             [{self.bone_a: 0.5, self.bone_b: 0.5}
                                              for _ in self.mesh.mesh.vertices])
        with self.assertRaisesRegex(SceneError, "finite"):
            self.scene.edit_skin_weights(self.mesh.id, [0], self.bone_b, "replace", math.nan)

    def test_unrigged_clothing_binding_is_detached_approved_undoable_and_persistent(self):
        source = self.mesh
        target = self.scene.add_box("Unrigged clothing", (0.9, 0.9, 0.9))
        target.position = (0.0, 0.0, 0.0)
        target_data = target.to_dict()
        source_weights = copy.deepcopy(source.skin_binding.weights)
        source_data = source.to_dict()
        preview = preview_clothing_binding_transfer(
            self.scene, source.id, target.id, self.rig.id,
            method="nearest_surface", policy="replace", maximum_distance=10.0,
        )
        self.assertTrue(preview.creates_binding)
        self.assertIsNone(target.skin_binding)
        self.assertEqual(source_weights, source.skin_binding.weights)
        self.assertEqual(target_data, target.to_dict())

        args = {
            "source_id": source.id, "target_id": target.id, "skeleton_id": self.rig.id,
            "method": preview.method, "policy": preview.policy,
            "maximum_distance": preview.maximum_distance,
            "expected_fingerprint": preview.fingerprint,
            "vertex_weights": preview.vertex_weights,
            "influence_limit": preview.influence_limit,
        }
        result = self.engine.execute("approve_clothing_binding_transfer", args)
        bound = self.scene.objects[target.id]
        self.assertEqual("creator_approved_transfer", bound.skin_binding.binding_origin)
        self.assertIsNone(bound.skin_binding.source_weights)
        self.assertEqual(source_weights, self.scene.objects[source.id].skin_binding.weights)
        self.assertEqual(target_data["mesh"], bound.to_dict()["mesh"])
        self.assertEqual(len(target.mesh.vertices), result.details["transferred_vertices"])
        edited = copy.deepcopy(bound.skin_binding.weights)
        self.assertTrue(self.engine.undo())
        self.assertIsNone(self.scene.objects[target.id].skin_binding)
        self.assertEqual(source_data, self.scene.objects[source.id].to_dict())
        self.assertTrue(self.engine.redo())
        reopened_binding = self.scene.objects[target.id].skin_binding
        self.assertEqual("creator_approved_transfer", reopened_binding.binding_origin)
        self.assertEqual(edited, reopened_binding.weights)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "clothing.nexus"
            save_scene_project(path, name="Clothing binding", scene=self.scene)
            reopened = load_scene_project(path).scene
        self.assertEqual(edited, reopened.objects[target.id].skin_binding.weights)
        self.assertEqual("creator_approved_transfer",
                         reopened.objects[target.id].skin_binding.binding_origin)
        self.assertEqual(bound.skin_binding.mesh_to_skeleton_matrix,
                         reopened.objects[target.id].skin_binding.mesh_to_skeleton_matrix)

    def test_clothing_binding_rejects_ambiguous_import_and_stale_approval(self):
        target = self.scene.add_box("Target", (1.0, 1.0, 1.0))
        preview = preview_clothing_binding_transfer(
            self.scene, self.mesh.id, target.id, self.rig.id,
            method="nearest_vertex", policy="replace", maximum_distance=10.0,
        )
        point = target.mesh.vertices[0]
        target.mesh.vertices[0] = (point[0] + 0.1, point[1], point[2])
        with self.assertRaisesRegex(OperationError, "stale"):
            self.engine.execute("approve_clothing_binding_transfer", {
                "source_id": self.mesh.id, "target_id": target.id, "skeleton_id": self.rig.id,
                "method": preview.method, "policy": preview.policy,
                "maximum_distance": preview.maximum_distance,
                "expected_fingerprint": preview.fingerprint,
                "vertex_weights": preview.vertex_weights,
            })
        self.assertIsNone(target.skin_binding)

        ambiguous = self.scene.add_box("Ambiguous", (1.0, 1.0, 1.0))
        ambiguous.unresolved_skin = object()
        with self.assertRaisesRegex(SceneError, "ambiguous imported"):
            preview_clothing_binding_transfer(
                self.scene, self.mesh.id, ambiguous.id, self.rig.id,
                method="nearest_vertex", policy="replace", maximum_distance=10.0,
            )

    def test_new_clothing_bind_preserves_parented_nonidentity_transforms(self):
        parent = self.scene.add_box("Clothing parent", (1.0, 1.0, 1.0))
        parent.position = (1.5, -0.25, 0.5)
        parent.rotation_degrees = (10.0, 25.0, -5.0)
        parent.scale = (1.5, 0.75, 2.0)
        target = self.scene.add_box("Moved target", (1.0, 1.0, 1.0))
        target.parent_id = parent.id
        target.position = (0.25, 0.5, -0.1)
        target.rotation_degrees = (0.0, 15.0, 30.0)
        target.scale = (-0.5, 1.25, 0.8)
        preview = preview_clothing_binding_transfer(
            self.scene, self.mesh.id, target.id, self.rig.id,
            method="nearest_surface", policy="replace", maximum_distance=10.0,
        )
        self.assertTrue(preview.creates_binding)
        self.assertIsNone(target.skin_binding)
        self.assertEqual(target.position, self.scene.objects[target.id].position)
        args = {
            "source_id": self.mesh.id, "target_id": target.id, "skeleton_id": self.rig.id,
            "method": preview.method, "policy": preview.policy,
            "maximum_distance": preview.maximum_distance,
            "expected_fingerprint": preview.fingerprint,
            "vertex_weights": preview.vertex_weights,
            "influence_limit": preview.influence_limit,
        }
        self.engine.execute("approve_clothing_binding_transfer", args)
        bound = self.scene.objects[target.id]
        self.assertEqual("creator_approved_transfer", bound.skin_binding.binding_origin)
        self.assertIsNotNone(bound.skin_binding.mesh_to_skeleton_matrix)
        self.assertEqual(target.mesh.vertices, bound.skin_binding.rest_vertices)
        self.scene.validate()

    def _transfer_clothing(self, target, method="nearest_surface", maximum_distance=10.0):
        preview = preview_clothing_binding_transfer(
            self.scene, self.mesh.id, target.id, self.rig.id,
            method=method, policy="replace", maximum_distance=maximum_distance,
        )
        self.engine.execute("approve_clothing_binding_transfer", {
            "source_id": self.mesh.id, "target_id": target.id, "skeleton_id": self.rig.id,
            "method": preview.method, "policy": preview.policy,
            "maximum_distance": preview.maximum_distance,
            "expected_fingerprint": preview.fingerprint,
            "vertex_weights": preview.vertex_weights,
            "influence_limit": preview.influence_limit,
        })
        return self.scene.objects[target.id]

    def test_transferred_clothing_exports_the_same_shape_weights_and_binds(self):
        dae = "{http://www.collada.org/2005/11/COLLADASchema}"
        self.mesh.skin_binding.weights = [
            {self.bone_a: 0.75, self.bone_b: 0.25} if point[2] < 0 else {self.bone_a: 0.2, self.bone_b: 0.8}
            for point in self.mesh.mesh.vertices]
        for method in ("nearest_surface", "nearest_vertex"):
            with self.subTest(method=method), tempfile.TemporaryDirectory() as directory:
                target = self.scene.add_box(f"Garment {method}", (1.0, 1.0, 1.0))
                target.position = (0.25, 0.5, -0.1)
                target.rotation_degrees = (0.0, 0.0, 90.0)
                target.scale = (1.1, 0.9, 1.2)
                bound = self._transfer_clothing(target, method)
                # Save and reopen first, as a creator would.
                project = Path(directory) / "clothing.nexus"
                save_scene_project(project, name="Clothing", scene=self.scene)
                scene = load_scene_project(project).scene
                # A preview pose must not leak into the exported bind shape.
                scene.pose_bone_transform(self.rig.id, self.bone_b, (0.0, 0.0, 0.5), (0.0, 0.0, 30.0))
                root = ET.parse(export_collada(Path(directory) / "garment.dae", scene, (bound.id,),
                                               target_profile="opensim_custom")).getroot()
                arrays = {item.get("id").split("-")[0]: [float(value) for value in item.text.split()]
                          for item in root.iter(dae + "float_array")}
                # Turned 90 degrees about Z: x' = -0.9y + 0.25, y' = 1.1x + 0.5, z' = 1.2z - 0.1.
                expected = [value for x, y, z in bound.skin_binding.rest_vertices
                            for value in (-0.9 * y + 0.25, 1.1 * x + 0.5, 1.2 * z - 0.1)]
                self.assertEqual(len(expected), len(arrays["positions"]))
                for first, second in zip(expected, arrays["positions"]):
                    self.assertAlmostEqual(first, second, places=6)
                names = root.find(f".//{dae}Name_array").text.split()
                heads = {bone.name: bone.head for bone in self.rig.bones}
                for index, name in enumerate(names):
                    x, y, z = heads[name]
                    self.assertEqual([1, 0, 0, -x, 0, 1, 0, -y, 0, 0, 1, -z, 0, 0, 0, 1],
                                     arrays["bind"][index * 16:index * 16 + 16])
                block = root.find(f".//{dae}vertex_weights")
                values = iter(int(value) for value in block.findtext(dae + "v").split())
                bone_names = {bone.id: bone.name for bone in self.rig.bones}
                counts = [int(value) for value in block.findtext(dae + "vcount").split()]
                self.assertEqual(len(bound.skin_binding.weights), len(counts))
                for count, row in zip(counts, bound.skin_binding.weights):
                    actual = {names[next(values)]: arrays["weights"][next(values)] for _ in range(count)}
                    self.assertEqual({bone_names[key] for key in row}, set(actual))
                    for key, value in row.items():
                        self.assertAlmostEqual(value, actual[bone_names[key]], places=6)

    def test_transferred_clothing_exports_together_with_its_body(self):
        target = self.scene.add_box("Garment", (1.1, 1.1, 1.1))
        self._transfer_clothing(target)
        with tempfile.TemporaryDirectory() as directory:
            root = ET.parse(export_collada(Path(directory) / "outfit.dae", self.scene,
                                           target_profile="opensim_custom")).getroot()
        self.assertEqual(2, sum(item.tag.endswith("}controller") for item in root.iter()))

    def test_transferred_clothing_export_still_refuses_unsafe_weights(self):
        target = self.scene.add_box("Garment", (1.0, 1.0, 1.0))
        bound = self._transfer_clothing(target)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "refused.dae"

            def refused(message):
                with self.assertRaisesRegex(ColladaExportError, message):
                    export_collada(path, self.scene, (bound.id,), target_profile="opensim_custom")
                self.assertFalse(path.exists())

            row = bound.skin_binding.weights[0]
            bound.skin_binding.weights[0] = {}
            refused("every vertex needs")
            bound.skin_binding.weights[0] = row
            # An exact DAE transfer that lost its approval record keeps its
            # controller frame, and must not pass as ordinary clothing.
            identity = tuple(tuple(float(r == c) for c in range(4)) for r in range(4))
            bound.skin_binding.controller_bind_globals = {self.bone_a: identity, self.bone_b: identity}
            refused("provenance is missing")
            bound.skin_binding.controller_bind_globals = None
            bound.source_metadata = {"creator_approved_collada_transfer": {"status": "approved"}}
            refused("provenance is missing")

    def test_transform_aware_deformation_matches_skeleton_space_reference(self):
        from nexus_studio.rigging import deformed_vertices
        binding = self.mesh.skin_binding
        self.rig.bones[1].pose_rotation_degrees = (0.0, 0.0, 30.0)
        transform = (
            (0.0, -2.0, 0.0, 3.0),
            (-0.5, 0.0, 0.0, -1.0),
            (0.0, 0.0, 1.5, 2.0),
            (0.0, 0.0, 0.0, 1.0),
        )
        transformed_rest = [tuple(sum(transform[row][column] * (*point, 1.0)[column]
                                      for column in range(4)) for row in range(3))
                            for point in binding.rest_vertices]
        skeleton_space_binding = SkinBinding(
            binding.skeleton_id, transformed_rest, copy.deepcopy(binding.weights))
        expected = deformed_vertices(self.rig, skeleton_space_binding)
        binding.mesh_to_skeleton_matrix = transform
        actual_local = deformed_vertices(self.rig, binding)
        actual_skeleton = [tuple(sum(transform[row][column] * (*point, 1.0)[column]
                                     for column in range(4)) for row in range(3))
                           for point in actual_local]
        for actual, reference in zip(actual_skeleton, expected):
            for value, expected_value in zip(actual, reference):
                self.assertAlmostEqual(value, expected_value, places=7)

    def test_new_clothing_bind_rejects_singular_transform_without_mutation(self):
        target = self.scene.add_box("Singular target", (1.0, 1.0, 1.0))
        target.scale = (1.0, 0.0, 1.0)
        before = target.to_dict()
        with self.assertRaisesRegex(SceneError, "invertible"):
            preview_clothing_binding_transfer(
                self.scene, self.mesh.id, target.id, self.rig.id,
                method="nearest_surface", policy="replace", maximum_distance=10.0,
            )
        self.assertEqual(before, target.to_dict())

    def test_heat_ramp_and_gpu_cpu_weight_visualization_use_selected_bone_weights(self):
        colors = [weight_color(value) for value in (0.0, 0.25, 0.5, 0.75, 1.0)]
        self.assertEqual((0.05, 0.18, 1.0, 1.0), colors[0])
        self.assertGreater(colors[-1][0], colors[-1][2])
        binding = self.mesh.skin_binding
        binding.weights[0] = {self.bone_a: 1.0}
        binding.weights[1] = {self.bone_b: 1.0}
        binding.source_weights = copy.deepcopy(binding.weights)
        geometry = build_mesh_geometry(
            self.scene, ViewportState(str(uuid.uuid4()), "perspective", "perspective"),
            validate_scene=False, weight_visualization=(self.mesh.id, self.bone_b),
        )
        colors = [struct.unpack_from("<4f", geometry.triangles, offset + 6 * 4)
                  for offset in range(0, len(geometry.triangles), 10 * 4)]
        self.assertTrue(any(max(abs(a - b) for a, b in zip(weight_color(0.0), color)) < 1e-6
                            for color in colors))
        self.assertTrue(any(max(abs(a - b) for a, b in zip(weight_color(1.0), color)) < 1e-6
                            for color in colors))
        cpu_frame = project_scene(self.scene, ViewportState(str(uuid.uuid4()), "perspective", "perspective"), 640, 480,
                                  weight_visualization=(self.mesh.id, self.bone_b))
        self.assertTrue(cpu_frame.faces)
        self.assertNotEqual(cpu_frame.faces[0].color, cpu_frame.faces[-1].color)

    def test_detached_transfer_heat_values_render_on_unbound_garment(self):
        garment = self.scene.add_box("Unbound garment", (0.5, 0.5, 0.5))
        proposed = {index: (1.0 if index % 2 else 0.0)
                    for index in range(len(garment.mesh.vertices))}
        viewport = ViewportState(str(uuid.uuid4()), "perspective", "perspective")
        geometry = build_mesh_geometry(
            self.scene, viewport, validate_scene=False,
            weight_visualization=(garment.id, self.bone_b), weight_values=proposed,
        )
        vertex_colors = [struct.unpack_from("<4f", geometry.triangles, offset + 6 * 4)
                         for offset in range(0, len(geometry.triangles), 10 * 4)]
        self.assertTrue(any(max(abs(a - b) for a, b in zip(weight_color(0.0), color)) < 1e-6
                            for color in vertex_colors))
        self.assertTrue(any(max(abs(a - b) for a, b in zip(weight_color(1.0), color)) < 1e-6
                            for color in vertex_colors))
        cpu_frame = project_scene(self.scene, viewport, 640, 480,
                                  weight_visualization=(garment.id, self.bone_b),
                                  weight_values=proposed)
        self.assertNotEqual(cpu_frame.faces[0].color, cpu_frame.faces[-1].color)

    def test_finite_ray_occlusion_ignores_target_surface_and_detects_front_surface(self):
        points = [(-1, -1, 1), (1, -1, 1), (0, 1, 1),
                  (-1, -1, 0), (1, -1, 0), (0, 1, 0)]
        front_and_target = _TriangleTree(points, [(0, 1, 2), (3, 4, 5)])
        origin, direction = (0, 0, 2), (0, 0, -1)
        self.assertTrue(front_and_target.ray_occluded(origin, direction, 2.0))
        target_only = _TriangleTree(points[3:], [(0, 1, 2)])
        self.assertFalse(target_only.ray_occluded(origin, direction, 2.0))


class RealRuth2WeightSafetyTests(unittest.TestCase):
    def test_ambiguous_real_weights_are_preserved_and_not_editable_before_review(self):
        source = (Path(__file__).resolve().parents[2] / "Test Files"
                  / "Ruth2v4Dev_PartialLindenSkeleton (1).blend")
        if not source.is_file():
            self.skipTest("repository Ruth2 replacement fixture is unavailable")
        scene = Scene()
        imported = import_asset(source, scene)
        rig = next(iter(scene.skeletons.values()))
        body = next(scene.objects[item] for item in imported.object_ids
                    if scene.objects[item].name == "Ruth2v4Body")
        unresolved_before = copy.deepcopy(body.unresolved_skin.to_dict())
        with self.assertRaisesRegex(SceneError, "confirmed or user-approved skin binding"):
            scene.edit_skin_weights(body.id, [0], rig.bones[0].id, "replace", 0.5)
        self.assertEqual(unresolved_before, body.unresolved_skin.to_dict())
        self.assertIsNone(body.skin_binding)
        self.assertEqual(0, len(rig.bound_object_ids()))

    def test_unresolved_real_weights_cannot_be_used_for_transfer_or_export(self):
        source = (Path(__file__).resolve().parents[2] / "Test Files"
                  / "Ruth2v4Dev_PartialLindenSkeleton (1).blend")
        if not source.is_file():
            self.skipTest("repository Ruth2 replacement fixture is unavailable")
        from nexus_studio.collada_export import ColladaExportError, export_collada

        scene = Scene()
        imported = import_asset(source, scene)
        body = next(scene.objects[item] for item in imported.object_ids
                    if scene.objects[item].name == "Ruth2v4Body")
        weights_before = copy.deepcopy(body.unresolved_skin.to_dict())
        with self.assertRaises(SceneError):
            preview_weight_transfer(scene, body.id, body.id, method="nearest_vertex",
                                    maximum_distance=1.0)
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(ColladaExportError, "explicit group-map and skeleton binding"):
                export_collada(Path(folder) / "must-not-export.dae", scene, (body.id,),
                               target_profile="sl_fitted")
            self.assertFalse((Path(folder) / "must-not-export.dae").exists())
        self.assertEqual(weights_before, body.unresolved_skin.to_dict())


class WeightTransferTests(unittest.TestCase):
    def setUp(self):
        self.scene = Scene()
        self.source = self.scene.add_box("Weighted source", (2.0, 2.0, 0.2))
        self.target = self.scene.add_box("Unweighted clothing", (1.0, 1.0, 0.1))
        self.target.position = (0.0, 0.0, 0.15)
        self.rig = self.scene.create_skeleton("Shared rig")
        child = self.scene.add_bone(self.rig.id, "Chest", (0.0, 0.0, 0.0),
                                    (0.0, 0.0, 1.0), self.rig.bones[0].id)
        self.scene.bind_mesh(self.source.id, self.rig.id)
        self.scene.bind_mesh(self.target.id, self.rig.id)
        self.source.skin_binding.weights = [
            {self.rig.bones[0].id: 0.25, child.id: 0.75}
            for _ in self.source.mesh.vertices
        ]
        self.source.skin_binding.source_weights = copy.deepcopy(self.source.skin_binding.weights)
        self.scene.validate()

    def test_nearest_surface_preview_apply_undo_and_source_preservation(self):
        from nexus_studio.skin_transfer import apply_weight_transfer

        baseline = copy.deepcopy(self.source.skin_binding.weights)
        target_before = copy.deepcopy(self.target.skin_binding.weights)
        preview = preview_weight_transfer(
            self.scene, self.source.id, self.target.id, method="nearest_surface",
            maximum_distance=1.0, policy="replace",
        )
        self.assertEqual(len(self.target.mesh.vertices), preview.affected_vertices)
        self.assertGreater(preview.max_distance, 0.0)
        self.assertEqual(target_before, self.target.skin_binding.weights)
        self.assertEqual(len(self.target.mesh.vertices), len(preview.proposed_vertices))
        self.assertTrue(all(all(math.isfinite(value) for value in point)
                            for point in preview.proposed_vertices))
        apply_weight_transfer(self.scene, preview, expected_fingerprint=preview.fingerprint)
        self.scene.validate()
        self.assertTrue(all(math.isclose(sum(row.values()), 1.0) for row in self.target.skin_binding.weights))
        self.assertEqual(baseline, self.source.skin_binding.weights)
        engine = OperationEngine(self.scene)
        # Repeating the accepted transfer through the operation engine creates one undo step.
        target_edited = copy.deepcopy(self.target.skin_binding.weights)
        # The direct API has no undo record; transactional application is tested below.
        self.assertFalse(engine.undo())
        self.assertEqual(target_edited, self.target.skin_binding.weights)
        self.assertNotEqual(target_before, target_edited)
        self.assertEqual(baseline, self.source.skin_binding.weights)
        # Reset target and exercise the registered transactional operation.
        self.target.skin_binding.weights = target_before
        engine = OperationEngine(self.scene)
        fresh = preview_weight_transfer(self.scene, self.source.id, self.target.id,
                                        maximum_distance=1.0, policy="replace")
        engine.execute("apply_skin_weight_transfer", {
            "source_id": self.source.id, "target_id": self.target.id,
            "method": fresh.method, "policy": fresh.policy,
            "maximum_distance": fresh.maximum_distance,
            "expected_fingerprint": fresh.fingerprint,
            "vertex_weights": fresh.vertex_weights,
        })
        self.assertNotEqual(target_before, self.target.skin_binding.weights)
        self.assertTrue(engine.undo())
        self.assertEqual(target_before, self.scene.objects[self.target.id].skin_binding.weights)
        self.assertEqual(baseline, self.source.skin_binding.weights)
        self.assertTrue(engine.redo())
        transferred = copy.deepcopy(self.scene.objects[self.target.id].skin_binding.weights)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "transferred.nexus"
            save_scene_project(path, name="Transferred weights", scene=self.scene)
            reopened = load_scene_project(path).scene
        self.assertEqual(transferred, reopened.objects[self.target.id].skin_binding.weights)
        self.assertEqual(baseline, reopened.objects[self.source.id].skin_binding.weights)

    def test_explicit_correspondence_and_equal_counts_are_not_assumed(self):
        with self.assertRaisesRegex(SceneError, "explicit target-to-source"):
            preview_weight_transfer(self.scene, self.source.id, self.target.id,
                                    method="exact_topology", maximum_distance=1.0)
        mapping = list(range(len(self.target.mesh.vertices)))
        preview = preview_weight_transfer(
            self.scene, self.source.id, self.target.id, method="exact_topology",
            exact_correspondence=mapping, maximum_distance=10.0,
        )
        self.assertEqual(len(mapping), preview.affected_vertices)

    def test_world_transform_distance_limit_and_stale_preview_rejection(self):
        from nexus_studio.skin_transfer import apply_weight_transfer

        target_before = copy.deepcopy(self.target.skin_binding.weights)
        with self.assertRaisesRegex(SceneError, "No target vertices"):
            preview_weight_transfer(self.scene, self.source.id, self.target.id,
                                    method="nearest_vertex", maximum_distance=0.001)
        preview = preview_weight_transfer(self.scene, self.source.id, self.target.id,
                                          method="nearest_vertex", maximum_distance=1.0)
        previous_distance = preview.mean_distance
        # The scene changes after the review, so the accepted fingerprint must fail closed.
        self.target.position = (0.5, 0.0, 0.15)
        moved_preview = preview_weight_transfer(self.scene, self.source.id, self.target.id,
                                                method="nearest_vertex", maximum_distance=1.0)
        self.assertNotAlmostEqual(previous_distance, moved_preview.mean_distance)
        with self.assertRaisesRegex(SceneError, "stale"):
            apply_weight_transfer(self.scene, preview, expected_fingerprint=preview.fingerprint)
        self.assertEqual(target_before, self.target.skin_binding.weights)

    def test_locked_target_weights_survive_transfer_and_preview_cancellation_is_safe(self):
        from nexus_studio.skin_transfer import apply_weight_transfer

        locked_bone = self.rig.bones[0].id
        self.target.skin_binding.weights[0] = {locked_bone: 1.0}
        self.scene.validate()
        preview = preview_weight_transfer(
            self.scene, self.source.id, self.target.id, method="nearest_surface",
            maximum_distance=1.0, locked_bone_ids=[locked_bone],
        )
        self.assertEqual(1.0, preview.vertex_weights[0][locked_bone])
        before = copy.deepcopy(self.target.skin_binding.weights)
        cancelled = threading.Event()
        cancelled.set()
        with self.assertRaisesRegex(SceneError, "cancelled"):
            preview_weight_transfer(self.scene, self.source.id, self.target.id,
                                    maximum_distance=1.0, cancel_event=cancelled)
        self.assertEqual(before, self.target.skin_binding.weights)
        apply_weight_transfer(self.scene, preview, expected_fingerprint=preview.fingerprint)
        self.assertEqual(1.0, self.target.skin_binding.weights[0][locked_bone])

    def test_shape_pose_weight_edit_recomputes_deformation_from_original_vertex_indices(self):
        child = self.rig.bones[1]
        self.scene.pose_bone_transform(self.rig.id, child.id, (0.0, 0.0, 0.0), (0.0, 0.0, 25.0))
        posed_before = list(self.source.mesh.vertices)
        self.scene.edit_skin_weights(self.source.id, [0], child.id, "replace", 0.9)
        self.assertNotEqual(posed_before, self.source.mesh.vertices)
        self.scene.validate()


if __name__ == "__main__":
    unittest.main()
