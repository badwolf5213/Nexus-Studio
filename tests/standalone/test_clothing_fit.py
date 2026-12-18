# SPDX-License-Identifier: GPL-2.0-or-later
"""Current-pose, vertex-sampled clothing clearance diagnostics."""

from __future__ import annotations

import copy
import threading
import unittest

from aurora_standalone.clothing_fit import analyze_clothing_clearance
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

    def test_open_body_does_not_claim_inside_outside(self):
        self.body.mesh.faces.pop()
        report = analyze_clothing_clearance(self.scene, self.body.id, self.garment.id, threshold=0.1)
        self.assertFalse(report.body_closed)
        self.assertEqual(0, report.summary()["inside_by_parity_candidates"])
        self.assertTrue(all(value is None for value in report.signed_clearances))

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


if __name__ == "__main__":
    unittest.main()
