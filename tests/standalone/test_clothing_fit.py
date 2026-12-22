# SPDX-License-Identifier: GPL-2.0-or-later
"""Current-pose, vertex-sampled clothing clearance diagnostics."""

from __future__ import annotations

import copy
import math
import threading
import unittest

from nexus_studio.clothing_fit import (
    analyze_clothing_clearance, analyze_clothing_fit_animation, qualify_body_surface,
    analyze_clothing_fit_matrix, create_surface_offset_preview, create_smooth_fit_preview,
    build_clothing_fit_preview, create_clearance_fit_preview,
)
from nexus_studio.animation import AnimationClip, AnimationCurve, AnimationKeyframe
from nexus_studio.scene import MeshData, Scene, SceneError


class ClothingFitDiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.scene = Scene()
        self.body = self.scene.add_box("Body", (2.0, 2.0, 2.0))
        self.garment = self.scene.add_box("Garment", (0.5, 0.5, 0.5))

    def test_closed_body_classifies_inside_vertices_and_keeps_scene_read_only(self):
        before = copy.deepcopy(self.scene.to_dict())
        report = analyze_clothing_clearance(
            self.scene, self.body.id, self.garment.id, threshold=0.01,
        )
        summary = report.summary()
        self.assertTrue(report.body_closed)
        self.assertEqual(8, summary["inside_by_parity_candidates"])
        self.assertTrue(all(value is not None and value < 0 for value in report.signed_clearances))
        self.assertTrue(summary["triangle_triangle_intersections_tested"])
        self.assertEqual(before, self.scene.to_dict())
        self.assertEqual("suitable", summary["body_solid_qualification"])
        self.assertTrue(summary["ray_parity_used"])
        self.assertTrue(summary["self_intersections_checked"])

    def test_open_body_does_not_claim_inside_outside(self):
        self.body.mesh.faces.pop()
        report = analyze_clothing_clearance(self.scene, self.body.id, self.garment.id, threshold=0.1)
        self.assertFalse(report.body_closed)
        self.assertEqual(0, report.summary()["inside_by_parity_candidates"])
        self.assertTrue(all(value is None for value in report.signed_clearances))
        self.assertEqual("unsuitable", report.summary()["body_solid_qualification"])
        self.assertFalse(report.summary()["ray_parity_used"])

    def test_body_qualification_detects_orientation_duplicates_and_degeneracy(self):
        body = self.scene.objects[self.body.id].mesh
        inconsistent = list(body.faces)
        inconsistent[0] = tuple(reversed(inconsistent[0]))
        result = qualify_body_surface(body.vertices, inconsistent)
        self.assertEqual("unsuitable", result.status)
        self.assertGreater(result.inconsistent_edges, 0)

        faces = list(body.faces) + [body.faces[0], (0, 0, 1)]
        result = qualify_body_surface(body.vertices, faces)
        self.assertGreater(result.duplicate_faces, 0)
        self.assertGreater(result.degenerate_triangles, 0)

    def test_body_qualification_detects_nonadjacent_self_intersection_and_limits(self):
        points = [(-1, -1, 0), (1, -1, 0), (0, 1, 0),
                  (0, -1, -1), (0, 1, -1), (0, 0, 1)]
        result = qualify_body_surface(points, [(0, 1, 2), (3, 4, 5)])
        self.assertGreater(result.self_intersection_pairs, 0)
        self.assertEqual("unsuitable", result.status)
        limited = qualify_body_surface(points, [(0, 1, 2)], triangle_limit=0)
        self.assertEqual("incomplete", limited.status)
        self.assertIn("bounded", limited.reasons[0])

    def test_triangle_crossings_detected_when_garment_vertices_are_outside(self):
        self.garment.mesh = MeshData(
            [(-1.5, -1.5, 0.0), (1.5, -1.5, 0.0), (1.5, 1.5, 0.0), (-1.5, 1.5, 0.0)],
            [(0, 1, 2), (0, 2, 3)],
        )
        report = analyze_clothing_clearance(self.scene, self.body.id, self.garment.id, threshold=0.01)
        self.assertEqual((), report.inside_candidate_vertices)
        self.assertTrue(report.crossing_garment_triangles)
        self.assertEqual({0, 1, 2, 3}, set(report.intersecting_garment_vertices))
        self.assertGreater(report.summary()["confirmed_surface_crossing_triangles"], 0)

    def test_coplanar_overlap_is_reported_separately_from_crossing(self):
        self.garment.mesh = MeshData(
            [(-1.0, -1.0, 1.0), (1.0, -1.0, 1.0), (1.0, 1.0, 1.0), (-1.0, 1.0, 1.0)],
            [(0, 1, 2), (0, 2, 3)],
        )
        report = analyze_clothing_clearance(self.scene, self.body.id, self.garment.id, threshold=0.01)
        self.assertTrue(report.coplanar_contact_garment_triangles)

    def test_clearance_threshold_and_world_transforms(self):
        self.garment.position = (1.3, 0.0, 0.0)
        report = analyze_clothing_clearance(self.scene, self.body.id, self.garment.id, threshold=0.2)
        self.assertEqual(0, report.summary()["inside_by_parity_candidates"])
        self.assertEqual(4, report.summary()["insufficient_clearance_vertices"])
        self.assertEqual(4, report.summary()["clear_vertices"])
        self.assertAlmostEqual(0.05, report.minimum_distance, places=6)

    def test_invalid_inputs_cancellation_and_same_mesh_are_rejected(self):
        with self.assertRaisesRegex(SceneError, "different"):
            analyze_clothing_clearance(self.scene, self.body.id, self.body.id)
        with self.assertRaisesRegex(SceneError, "threshold"):
            analyze_clothing_clearance(self.scene, self.body.id, self.garment.id, threshold=float("nan"))
        cancelled = threading.Event()
        cancelled.set()
        with self.assertRaisesRegex(SceneError, "cancelled"):
            analyze_clothing_clearance(
                self.scene, self.body.id, self.garment.id, cancel_event=cancelled,
            )
        with self.assertRaisesRegex(SceneError, "cancelled"):
            create_surface_offset_preview(
                self.scene, self.garment.id, [0], 0.1, cancel_event=cancelled,
            )

    def test_surface_offset_preview_handles_transforms_and_applies_as_undoable_rest_edit(self):
        from nexus_studio.operations import OperationEngine
        self.garment.position = (1.0, 2.0, 3.0)
        self.garment.rotation_degrees = (10.0, 25.0, 5.0)
        self.garment.scale = (2.0, 0.5, 1.5)
        original = copy.deepcopy(self.garment.mesh.vertices)
        preview = create_surface_offset_preview(self.scene, self.garment.id, [0], 0.1)
        self.assertEqual(original, self.garment.mesh.vertices)
        self.assertEqual((0,), preview.affected_vertices)
        from nexus_studio.viewport_render import _transform_point, _world_matrices
        matrix = _world_matrices(self.scene)[self.garment.id]
        old_world = _transform_point(matrix, original[0])
        new_world = _transform_point(matrix, preview.proposed_vertices[0])
        self.assertAlmostEqual(0.1, math.dist(old_world, new_world), places=6)
        engine = OperationEngine(self.scene)
        engine.execute("apply_clothing_fit_geometry", {
            "object_id": self.garment.id, "vertex_indices": [0],
            "positions": [preview.proposed_vertices[0]], "expected_fingerprint": preview.fingerprint,
        })
        self.assertNotEqual(original[0], self.scene.objects[self.garment.id].mesh.vertices[0])
        self.assertTrue(engine.undo())
        self.assertEqual(original, self.scene.objects[self.garment.id].mesh.vertices)

    def test_smoothing_preview_uses_selected_mesh_adjacency_and_bound_rest_vertices(self):
        self.scene.bind_mesh(self.garment.id, self.scene.create_skeleton("fit rig").id)
        binding = self.garment.skin_binding
        self.garment.mesh.vertices[0] = (-0.5, -0.5, 0.8)
        binding.rest_vertices = list(self.garment.mesh.vertices)
        original = copy.deepcopy(self.garment.mesh.vertices)
        preview = create_smooth_fit_preview(
            self.scene, self.garment.id, [0, 1, 2, 3], strength=0.5, iterations=2,
        )
        self.assertEqual(original, self.garment.mesh.vertices)
        self.assertTrue(preview.affected_vertices)
        self.assertNotEqual(original, list(preview.proposed_vertices))

    def test_clearance_preview_moves_only_selected_outside_vertices(self):
        self.garment.position = (1.3, 0.0, 0.0)
        original = copy.deepcopy(self.garment.mesh.vertices)
        preview = create_clearance_fit_preview(
            self.scene, self.body.id, self.garment.id, [0], 0.2,
        )
        self.assertEqual((0,), preview.affected_vertices)
        self.assertEqual(original, self.garment.mesh.vertices)
        self.assertEqual(self.body.id, preview.reference_body_id)
        self.assertAlmostEqual(0.15, preview.maximum_displacement, places=6)
        self.garment.position = (0.0, 0.0, 0.0)
        with self.assertRaisesRegex(SceneError, "inside the body"):
            create_clearance_fit_preview(self.scene, self.body.id, self.garment.id, [1], 0.2)

    def test_preview_displacement_is_reported_in_world_metres(self):
        parent = self.scene.add_box("Parent", (1.0, 1.0, 1.0))
        parent.scale = (2.0, 2.0, 2.0)
        parent.rotation_degrees = (0.0, 30.0, 0.0)
        self.garment.parent_id = parent.id
        self.garment.scale = (0.1, 0.1, 0.1)
        self.garment.rotation_degrees = (10.0, 0.0, 45.0)
        preview = create_surface_offset_preview(self.scene, self.garment.id, [0, 1], 0.1)
        self.assertAlmostEqual(0.1, preview.maximum_displacement, places=9)
        self.assertAlmostEqual(0.1, preview.mean_displacement, places=9)

        self.garment.parent_id = None
        self.garment.rotation_degrees = (0.0, 0.0, 0.0)
        self.garment.scale = (0.5, 0.5, 0.5)
        self.garment.position = (1.3, 0.0, 0.0)  # nearest faces are 0.175 m from the body
        clearance = create_clearance_fit_preview(
            self.scene, self.body.id, self.garment.id, [0], 0.3)
        self.assertAlmostEqual(0.125, clearance.maximum_displacement, places=9)

        full = create_smooth_fit_preview(self.scene, self.garment.id, [0, 1, 2, 3])
        self.garment.scale = (1.0, 1.0, 1.0)
        unscaled = create_smooth_fit_preview(self.scene, self.garment.id, [0, 1, 2, 3])
        self.assertAlmostEqual(unscaled.maximum_displacement * 0.5, full.maximum_displacement, places=9)

    @staticmethod
    def _strip(columns, *, start=0.0, split_at=None):
        """A flat strip, 0.1 m between columns; split_at duplicates that column like an open seam."""
        vertices, faces = [], []
        xs = list(range(columns))
        rows = [xs] if split_at is None else [xs[:split_at + 1], xs[split_at:]]
        for row in rows:
            base = len(vertices)
            for x in row:
                vertices.extend([(start + x * 0.1, 0.0, 0.0), (start + x * 0.1, 0.1, 0.0)])
            faces.extend((base + 2 * i, base + 2 * i + 2, base + 2 * i + 3, base + 2 * i + 1)
                         for i in range(len(row) - 1))
        return MeshData(vertices, faces)

    def test_zero_falloff_radius_matches_selection_only_output(self):
        self.garment.position = (1.3, 0.0, 0.0)
        self.garment.mesh.vertices[0] = (-0.28, -0.25, -0.25)
        for curve in ("smooth", "linear", "hard"):
            zero = {"falloff_radius": 0.0, "falloff_curve": curve}
            self.assertEqual(create_surface_offset_preview(self.scene, self.garment.id, [0, 1], 0.1),
                             create_surface_offset_preview(self.scene, self.garment.id, [0, 1], 0.1, **zero))
            self.assertEqual(create_smooth_fit_preview(self.scene, self.garment.id, [0, 1, 2, 3]),
                             create_smooth_fit_preview(self.scene, self.garment.id, [0, 1, 2, 3], **zero))
            self.assertEqual(
                create_clearance_fit_preview(self.scene, self.body.id, self.garment.id, [0], 0.2),
                create_clearance_fit_preview(self.scene, self.body.id, self.garment.id, [0], 0.2, **zero))

    def test_falloff_curves_give_known_values_in_world_metres(self):
        self.garment.mesh = self._strip(7)
        self.garment.scale = (2.0, 2.0, 2.0)  # columns are 0.2 m apart in the world
        expected = {"linear": (1.0, 0.75, 0.5, 0.25, 0.0), "hard": (1.0, 1.0, 1.0, 1.0, 1.0, 0.0),
                    "smooth": (1.0, 0.84375, 0.5, 0.15625, 0.0)}
        for curve, weights in expected.items():
            preview = create_surface_offset_preview(
                self.scene, self.garment.id, [0, 1], 0.1, falloff_radius=0.8000001, falloff_curve=curve)
            for column, weight in enumerate(weights):
                self.assertAlmostEqual(0.05 * weight, preview.proposed_vertices[column * 2][2], places=6)
            self.assertAlmostEqual(0.1, preview.maximum_displacement, places=9)
            self.assertFalse({0, 1} & set(preview.falloff_vertices))
            self.assertIn(2, preview.falloff_vertices)

    def test_falloff_follows_the_surface_and_leaves_separate_pieces_alone(self):
        strip, other = self._strip(3), self._strip(3)
        offset = len(strip.vertices)
        self.garment.mesh = MeshData(
            strip.vertices + [(x, y, z + 0.01) for x, y, z in other.vertices],
            strip.faces + [tuple(index + offset for index in face) for face in other.faces])
        preview = create_surface_offset_preview(
            self.scene, self.garment.id, [0, 1], 0.05, falloff_radius=5.0)
        self.assertEqual(set(range(offset)), set(preview.affected_vertices))

    def test_falloff_keeps_split_seams_together(self):
        self.garment.position = (1.05, 0.0, 0.0)
        mesh = self._strip(5, split_at=2)
        # Fold the second half so both sides of the seam have different normals.
        mesh.vertices[6:] = [(x, y, (x - 0.2) * 0.7) for x, y, _z in mesh.vertices[6:]]
        self.garment.mesh = mesh
        self.assertEqual(mesh.vertices[4:6], mesh.vertices[6:8])
        for selected in ([0, 1], [4, 5], [2, 3, 8]):
            for operation, value in (("offset", 0.05), ("smooth", 0.0), ("clearance", 0.3)):
                with self.subTest(selected=selected, operation=operation):
                    preview = build_clothing_fit_preview(
                        self.scene, self.garment.id, operation, selected, value, body_id=self.body.id,
                        falloff_radius=0.35, falloff_curve="linear")
                    self.assertNotEqual(tuple(mesh.vertices[4:6]), preview.proposed_vertices[4:6])
                    for first, second in ((4, 6), (5, 7)):
                        self.assertLess(math.dist(preview.proposed_vertices[first],
                                                  preview.proposed_vertices[second]), 1e-12)

    def test_clearance_falloff_follows_nearest_selected_vertex_and_can_be_undone(self):
        self.garment.position = (1.05, 0.0, 0.0)
        self.garment.mesh = self._strip(5)
        before = list(self.garment.mesh.vertices)
        preview = build_clothing_fit_preview(
            self.scene, self.garment.id, "clearance", [0, 1], 0.15, body_id=self.body.id,
            threshold=0.15, falloff_radius=0.4, falloff_curve="linear")
        for column, moved in enumerate((0.1, 0.075, 0.05, 0.025, 0.0)):
            self.assertAlmostEqual(before[column * 2][0] + moved,
                                   preview.proposed_vertices[column * 2][0], places=9)
        engine = self._apply(preview)
        self.assertEqual(preview.comparison.after, analyze_clothing_clearance(
            self.scene, self.body.id, self.garment.id, threshold=0.15))
        self.assertTrue(engine.undo())
        self.assertEqual(before, self.scene.objects[self.garment.id].mesh.vertices)

    def test_falloff_rejects_invalid_settings(self):
        for radius in (-0.1, float("nan"), float("inf"), True):
            with self.assertRaisesRegex(SceneError, "Falloff radius"):
                create_surface_offset_preview(self.scene, self.garment.id, [0], 0.1, falloff_radius=radius)
        with self.assertRaisesRegex(SceneError, "falloff curve"):
            create_smooth_fit_preview(self.scene, self.garment.id, [0], falloff_radius=0.1,
                                      falloff_curve="sharp")

    def test_preview_wireframe_uses_the_worse_end_of_each_edge(self):
        from nexus_studio.viewport import ViewportState
        from nexus_studio.viewport_render import FIT_STATE_COLORS, project_mesh_preview_edges
        self.garment.position = (1.3, 0.0, 0.0)
        near = {index for index, point in enumerate(self.garment.mesh.vertices) if point[0] < 0}
        preview = build_clothing_fit_preview(
            self.scene, self.garment.id, "offset", sorted(near), 0.01, body_id=self.body.id, threshold=0.1)
        states = preview.comparison.proposed_states
        self.assertEqual({index: "insufficient" if index in near else "clear" for index in range(8)}, states)
        viewport = ViewportState("test", "perspective", "perspective")
        lines = project_mesh_preview_edges(self.scene, self.garment.id, preview.proposed_vertices,
                                           viewport, 640, 480, vertex_states=states)
        self.assertEqual(12, len(lines))
        for line in lines:
            expected = "insufficient" if near & set(line.edge_indices) else "clear"
            self.assertEqual(FIT_STATE_COLORS[expected], line.color)

    def _apply(self, preview):
        from nexus_studio.operations import OperationEngine
        engine = OperationEngine(self.scene)
        engine.execute("apply_clothing_fit_geometry", {
            "object_id": preview.garment_id, "vertex_indices": list(preview.affected_vertices),
            "positions": [preview.proposed_vertices[index] for index in preview.affected_vertices],
            "expected_fingerprint": preview.fingerprint, "reference_body_id": preview.reference_body_id,
        })
        return engine

    def test_comparison_matches_fresh_analysis_before_and_after_approval(self):
        self.garment.position = (1.2, 0.0, 0.0)
        self.garment.rotation_degrees = (0.0, 12.0, 30.0)
        original = copy.deepcopy(self.scene.to_dict())
        for operation, value in (("offset", 0.07), ("offset", -0.05), ("smooth", 0.0)):
            with self.subTest(operation=operation, value=value):
                scene_before = analyze_clothing_clearance(
                    self.scene, self.body.id, self.garment.id, threshold=0.1)
                preview = build_clothing_fit_preview(
                    self.scene, self.garment.id, operation, [0, 1, 2, 3], value,
                    body_id=self.body.id, threshold=0.1)
                self.assertEqual(original, self.scene.to_dict())
                self.assertEqual(scene_before, preview.comparison.before)
                engine = self._apply(preview)
                self.assertEqual(preview.comparison.after, analyze_clothing_clearance(
                    self.scene, self.body.id, self.garment.id, threshold=0.1))
                self.assertTrue(engine.undo())
                self.assertEqual(original["objects"], self.scene.to_dict()["objects"])

    def test_clearance_comparison_reports_improvement(self):
        self.garment.position = (1.3, 0.0, 0.0)
        near = [index for index, point in enumerate(self.garment.mesh.vertices) if point[0] < 0]
        preview = build_clothing_fit_preview(
            self.scene, self.garment.id, "clearance", near, 0.2, body_id=self.body.id, threshold=0.2)
        summary = preview.comparison.summary()
        self.assertEqual(4, summary["before"]["below_threshold_vertices"])
        self.assertAlmostEqual(0.05, summary["before"]["minimum_distance"], places=6)
        self.assertAlmostEqual(0.2, summary["after"]["minimum_distance"], places=6)
        self.assertEqual(0, summary["after"]["below_threshold_vertices"])
        self.assertEqual(0, summary["worsened_vertices"])

    def test_comparison_reports_a_worse_fit_as_worse(self):
        self.garment.position = (1.3, 0.0, 0.0)
        near = [index for index, point in enumerate(self.garment.mesh.vertices) if point[0] < 0]
        preview = build_clothing_fit_preview(
            self.scene, self.garment.id, "offset", near, 0.2, body_id=self.body.id, threshold=0.01)
        summary = preview.comparison.summary()
        self.assertEqual(0, summary["before"]["inside_vertices"])
        self.assertEqual(4, summary["after"]["inside_vertices"])
        self.assertGreater(summary["after"]["deepest_inside"], 0.0)
        self.assertGreater(summary["after"]["crossing_faces"], 0)
        self.assertTrue(set(near) <= set(preview.comparison.worsened_vertices))

    def test_comparison_is_unavailable_or_unknown_without_a_usable_body(self):
        self.garment.position = (1.3, 0.0, 0.0)
        alone = build_clothing_fit_preview(self.scene, self.garment.id, "offset", [0], 0.01)
        self.assertIsNone(alone.comparison)
        self.assertIn("reference body", alone.comparison_unavailable)
        self._apply(alone)
        self.body.mesh.faces.pop()
        opened = build_clothing_fit_preview(
            self.scene, self.garment.id, "offset", [0], 0.01, body_id=self.body.id)
        self.assertIsNone(opened.comparison.summary()["before"]["inside_vertices"])
        self.body.mesh.faces.clear()
        empty = build_clothing_fit_preview(
            self.scene, self.garment.id, "offset", [0], 0.01, body_id=self.body.id)
        self.assertIsNone(empty.comparison)
        self.assertTrue(empty.comparison_unavailable)
        self.assertTrue(empty.affected_vertices)

    def test_measured_preview_is_stale_after_body_or_its_parent_moves(self):
        parent = self.scene.add_box("Body parent", (1.0, 1.0, 1.0))
        self.body.parent_id = parent.id
        self.garment.position = (1.3, 0.0, 0.0)
        for moved_id in (self.body.id, parent.id):
            preview = build_clothing_fit_preview(
                self.scene, self.garment.id, "offset", [0], 0.01, body_id=self.body.id)
            self.scene.objects[moved_id].position = (0.01, 0.0, 0.0)
            with self.assertRaisesRegex(ValueError, "stale"):
                self._apply(preview)

    def test_measured_preview_cancels_during_comparison(self):
        self.garment.position = (1.3, 0.0, 0.0)
        cancelled = threading.Event()

        def progress(_done, _total, phase):
            if phase == "Checking triangle surface crossings":
                cancelled.set()

        before = copy.deepcopy(self.scene.to_dict())
        with self.assertRaisesRegex(SceneError, "cancelled"):
            build_clothing_fit_preview(self.scene, self.garment.id, "offset", [0], 0.01,
                                       body_id=self.body.id, cancel_event=cancelled, progress=progress)
        self.assertEqual(before, self.scene.to_dict())

    def test_animation_batch_is_discrete_read_only_and_reports_worst_sample(self):
        rig = self.scene.create_skeleton("Garment rig")
        self.scene.bind_mesh(self.garment.id, rig.id)
        root = rig.bones[0]
        self.scene.set_vertex_weight(self.garment.id, list(range(len(self.garment.mesh.vertices))),
                                     root.id, 1.0)
        clip_id = "f3e0c7a0-6448-4e71-9f47-e1bdcf119701"
        self.scene.animation_clips[clip_id] = AnimationClip(clip_id, "Move garment", 24.0, [
            AnimationCurve(rig.id, root.id, "translation", 0, [
                AnimationKeyframe(1, 0.0), AnimationKeyframe(3, 1.0),
            ])
        ], source="test")
        before = copy.deepcopy(self.scene.to_dict())
        progress = []
        report = analyze_clothing_fit_animation(
            self.scene, self.body.id, self.garment.id, clip_id, [1, 2, 3],
            threshold=0.01, progress=lambda done, total, phase: progress.append((done, total, phase)),
        )
        self.assertEqual(before, self.scene.to_dict())
        self.assertEqual([1.0, 2.0, 3.0], [sample.frame for sample in report.samples])
        self.assertEqual(3, report.summary()["sample_count"])
        self.assertTrue(report.summary()["discrete_samples_only"])
        self.assertGreater(report.samples[0].minimum_clearance, report.samples[-1].minimum_clearance)
        self.assertIn(report.summary()["worst_frame"], {2.0, 3.0})
        self.assertTrue(progress)
        self.assertEqual(3, progress[-1][0])
        self.assertEqual(3, progress[-1][1])

    def test_animation_batch_rejects_bad_ranges_and_cancels_without_mutation(self):
        clip_id = "3fb2ca7f-767f-4baa-88c8-b48d8bb3e618"
        rig = self.scene.create_skeleton("Garment rig")
        self.scene.bind_mesh(self.garment.id, rig.id)
        root = rig.bones[0]
        self.scene.set_vertex_weight(self.garment.id, list(range(len(self.garment.mesh.vertices))),
                                     root.id, 1.0)
        self.scene.animation_clips[clip_id] = AnimationClip(clip_id, "Static", 24.0, [
            AnimationCurve(rig.id, root.id, "translation", 0, [
                AnimationKeyframe(1, 0.0), AnimationKeyframe(2, 0.0),
            ])
        ], source="test")
        before = copy.deepcopy(self.scene.to_dict())
        with self.assertRaisesRegex(SceneError, "frame range"):
            analyze_clothing_fit_animation(
                self.scene, self.body.id, self.garment.id, clip_id, [0],
            )
        cancelled = threading.Event()
        cancelled.set()
        with self.assertRaisesRegex(SceneError, "cancelled"):
            analyze_clothing_fit_animation(
                self.scene, self.body.id, self.garment.id, clip_id, [1, 2], cancel_event=cancelled,
            )
        self.assertEqual(before, self.scene.to_dict())

    def test_shape_animation_matrix_is_bounded_labeled_and_read_only(self):
        rig = self.scene.create_skeleton("Matrix rig")
        self.scene.bind_mesh(self.body.id, rig.id)
        self.scene.bind_mesh(self.garment.id, rig.id)
        root = rig.bones[0]
        for obj in (self.body, self.garment):
            self.scene.set_vertex_weight(obj.id, list(range(len(obj.mesh.vertices))), root.id, 1.0)
        clip_id = "66ad574d-f6f6-4387-a9f0-8ea9d4a873d6"
        self.scene.animation_clips[clip_id] = AnimationClip(clip_id, "Matrix motion", 24.0, [
            AnimationCurve(rig.id, root.id, "translation", 0, [
                AnimationKeyframe(1, 0.0), AnimationKeyframe(2, 0.25),
            ])
        ], source="test")
        before = copy.deepcopy(self.scene.to_dict())
        progress = []
        report = analyze_clothing_fit_matrix(
            self.scene, self.body.id, self.garment.id,
            [{"name": "Neutral", "values": {}, "sex": "female"},
             {"name": "Imported preset", "values": {"34": 1.0}, "sex": "female"}],
            [{"clip_id": None, "frames": [0.0]}, {"clip_id": clip_id, "frames": [1, 2]}],
            progress=lambda done, total, phase: progress.append((done, total, phase)),
        )
        self.assertEqual(6, len(report.samples))
        self.assertEqual({"Neutral", "Imported preset"}, {sample.shape_name for sample in report.samples})
        self.assertEqual({None, clip_id}, {sample.animation_id for sample in report.samples})
        self.assertEqual(before, self.scene.to_dict())
        self.assertEqual(6, progress[-1][0])
        self.assertEqual(6, progress[-1][1])
        self.assertTrue(report.summary()["discrete_samples_only"])
        with self.assertRaisesRegex(SceneError, "512-sample"):
            analyze_clothing_fit_matrix(
                self.scene, self.body.id, self.garment.id,
                [{"name": "Neutral", "values": {}, "sex": "female"}],
                [{"clip_id": None, "frames": [0.0]}], maximum_samples=0,
            )

    def test_shape_batch_rejects_unbound_garment_instead_of_reporting_false_fit(self):
        rig = self.scene.create_skeleton("Body rig")
        self.scene.bind_mesh(self.body.id, rig.id)
        self.scene.set_vertex_weight(self.body.id, list(range(len(self.body.mesh.vertices))),
                                     rig.bones[0].id, 1.0)
        with self.assertRaisesRegex(SceneError, "both meshes"):
            analyze_clothing_fit_matrix(
                self.scene, self.body.id, self.garment.id,
                [{"name": "Shape", "values": {"34": 1.0}, "sex": "female"}],
                [{"clip_id": None, "frames": [0.0]}],
            )


if __name__ == "__main__":
    unittest.main()
