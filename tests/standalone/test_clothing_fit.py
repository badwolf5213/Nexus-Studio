# SPDX-License-Identifier: GPL-2.0-or-later
"""Current-pose, vertex-sampled clothing clearance diagnostics."""

from __future__ import annotations

import copy
import threading
import unittest

from aurora_standalone.clothing_fit import (
    analyze_clothing_clearance, analyze_clothing_fit_animation, qualify_body_surface,
)
from aurora_standalone.animation import AnimationClip, AnimationCurve, AnimationKeyframe
from aurora_standalone.scene import MeshData, Scene, SceneError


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


if __name__ == "__main__":
    unittest.main()
