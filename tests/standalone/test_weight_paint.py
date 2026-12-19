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
from pathlib import Path

from aurora_standalone.operations import OperationEngine, OperationError
from aurora_standalone.rigging import SkinBinding
from aurora_standalone.scene import Scene, SceneError
from aurora_standalone.scene_project import load_scene_project, save_scene_project
from aurora_standalone.gpu_viewport import build_mesh_geometry
from aurora_standalone.rigging import weight_color
from aurora_standalone.viewport import ViewportState
from aurora_standalone.viewport_render import project_scene
from aurora_standalone.universal_import import import_asset
from aurora_standalone.skin_transfer import (
    _TriangleTree,
    preview_clothing_binding_transfer, preview_weight_transfer,
)
from aurora_standalone.weight_occlusion import (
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

    def test_transform_aware_deformation_matches_skeleton_space_reference(self):
        from aurora_standalone.rigging import deformed_vertices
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


class RealRigWeightPaintTests(unittest.TestCase):
    def test_aurora_rig_03_edit_preserves_source_baseline_and_is_undoable(self):
        source = Path(__file__).resolve().parents[2] / "Test Files" / "Aurora_Rig_03.blend"
        if not source.exists():
            self.skipTest("supplied Aurora_Rig_03 fixture is unavailable")
        scene = Scene()
        imported = import_asset(source, scene)
        self.assertEqual("blend", imported.format)
        rig = next(iter(scene.skeletons.values()))
        object_id = rig.bound_object_ids()[0]
        obj = scene.objects[object_id]
        binding = obj.skin_binding
        self.assertIsNotNone(binding.source_weights)
        source_weights = copy.deepcopy(binding.source_weights)
        vertex_index = next(index for index, row in enumerate(binding.weights) if row)
        bone_id = max(binding.weights[vertex_index], key=binding.weights[vertex_index].get)
        old_value = binding.weights[vertex_index][bone_id]
        target = max(0.0, min(1.0, old_value * 0.5))
        if math.isclose(target, old_value):
            target = old_value * 0.75
        engine = OperationEngine(scene)
        engine.execute("edit_skin_weights", {
            "object_id": object_id, "skeleton_id": rig.id, "bone_id": bone_id,
            "vertex_indices": [vertex_index], "mode": "replace", "value": target,
            "strength": 1.0,
        })
        self.assertEqual(source_weights, binding.source_weights)
        self.assertAlmostEqual(target, binding.weights[vertex_index][bone_id])
        self.assertTrue(engine.undo())
        self.assertEqual(source_weights, scene.objects[object_id].skin_binding.weights)
        self.assertTrue(engine.redo())
        self.assertAlmostEqual(target, scene.objects[object_id].skin_binding.weights[vertex_index][bone_id])

    @unittest.skipUnless(importlib.util.find_spec("collada"), "pycollada independent parser is unavailable")
    def test_painted_real_rig_weights_remain_in_independently_parsed_dae(self):
        import collada
        from aurora_standalone.collada_export import export_collada

        source = Path(__file__).resolve().parents[2] / "Test Files" / "Aurora_Rig_03.blend"
        if not source.exists():
            self.skipTest("supplied Aurora_Rig_03 fixture is unavailable")
        scene = Scene()
        import_asset(source, scene)
        rig = next(iter(scene.skeletons.values()))
        obj = next(scene.objects[object_id] for object_id in rig.bound_object_ids()
                   if max(map(len, scene.objects[object_id].skin_binding.weights)) <= 4
                   and any(len(row) >= 2 for row in scene.objects[object_id].skin_binding.weights))
        binding = obj.skin_binding
        vertex_index = next(index for index, row in enumerate(binding.weights) if len(row) >= 2)
        original_source = copy.deepcopy(binding.source_weights)
        bone_id = next(iter(binding.weights[vertex_index]))
        before = binding.weights[vertex_index][bone_id]
        scene.edit_skin_weights(obj.id, [vertex_index], bone_id, "replace", min(0.9, before + 0.05))
        edited = copy.deepcopy(binding.weights)
        self.assertEqual(original_source, binding.source_weights)
        with tempfile.TemporaryDirectory() as folder:
            path = export_collada(Path(folder) / "painted.dae", scene, (obj.id,),
                                  target_profile="sl_fitted")
            document = collada.Collada(str(path))
        self.assertEqual([], list(document.errors))
        self.assertEqual(1, len(document.controllers))
        skin = document.controllers[0]
        joints = list(skin.weight_joints)
        values = skin.weights.data
        output_row = {}
        for joint_index, weight_index in zip(skin.joint_index[vertex_index],
                                             skin.weight_index[vertex_index]):
            output_row[joints[int(joint_index)]] = float(values[int(weight_index)].item())
        expected_row = {next(bone.name for bone in rig.bones if bone.id == bone_id): weight
                        for bone_id, weight in edited[vertex_index].items()}
        self.assertEqual(set(expected_row), set(output_row))
        for name, weight in expected_row.items():
            self.assertAlmostEqual(weight, output_row[name], places=6)
        self.assertEqual(edited, scene.objects[obj.id].skin_binding.weights)

    def test_aurora_rig_03_mesh_to_mesh_transfer_is_detached_and_validated(self):
        from aurora_standalone.skin_transfer import apply_weight_transfer

        source = Path(__file__).resolve().parents[2] / "Test Files" / "Aurora_Rig_03.blend"
        if not source.exists():
            self.skipTest("supplied Aurora_Rig_03 fixture is unavailable")
        scene = Scene()
        import_asset(source, scene)
        rig = next(iter(scene.skeletons.values()))
        meshes = sorted((scene.objects[item] for item in rig.bound_object_ids()),
                        key=lambda obj: len(obj.mesh.faces), reverse=True)
        source_obj, target_obj = meshes[:2]
        source_weights = copy.deepcopy(source_obj.skin_binding.weights)
        target_before = copy.deepcopy(target_obj.skin_binding.weights)
        preview = preview_weight_transfer(
            scene, source_obj.id, target_obj.id, method="nearest_surface",
            maximum_distance=1.0, policy="replace",
        )
        self.assertEqual(541, preview.affected_vertices)
        self.assertEqual(0, len(preview.unmatched_vertices))
        self.assertAlmostEqual(0.0020189348, preview.max_distance, places=7)
        self.assertEqual(target_before, target_obj.skin_binding.weights)
        apply_weight_transfer(scene, preview, expected_fingerprint=preview.fingerprint)
        scene.validate()
        self.assertEqual(source_weights, scene.objects[source_obj.id].skin_binding.weights)
        self.assertTrue(all(math.isclose(sum(row.values()), 1.0, abs_tol=1e-6)
                            for row in scene.objects[target_obj.id].skin_binding.weights))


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
        from aurora_standalone.skin_transfer import apply_weight_transfer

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
        from aurora_standalone.skin_transfer import apply_weight_transfer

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
        from aurora_standalone.skin_transfer import apply_weight_transfer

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
