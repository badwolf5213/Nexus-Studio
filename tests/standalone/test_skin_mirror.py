# SPDX-License-Identifier: GPL-2.0-or-later
"""Explicit, geometric mirrored skin-weight operation coverage."""

from __future__ import annotations

import copy
import unittest

from aurora_standalone.operations import OperationEngine
from aurora_standalone.scene import Scene, SceneError
from aurora_standalone.skin_mirror import match_mirrored_vertices


class SkinMirrorTests(unittest.TestCase):
    def test_mutual_matches_require_unambiguous_geometry_and_report_center(self):
        points = [(1.0, 0.0, 0.0), (-1.0, 0.0, 0.0),
                  (0.0, 2.0, 0.0), (0.0, -2.0, 0.0), (4.0, 0.0, 0.0)]
        pairs, unmatched, center = match_mirrored_vertices(points, tolerance=0.001)
        self.assertEqual(((0, 1),), pairs)
        self.assertEqual((4,), unmatched)
        self.assertEqual((2, 3), center)

    def test_ambiguous_nearest_vertices_are_not_paired(self):
        points = [(1.0, 0.0, 0.0), (-1.0, -0.1, 0.0), (-1.0, 0.1, 0.0)]
        pairs, unmatched, _center = match_mirrored_vertices(points, tolerance=0.2)
        self.assertEqual((), pairs)
        self.assertEqual((0, 1, 2), unmatched)

    def test_mirrored_paint_is_one_undoable_operation_and_rejects_overlap(self):
        scene = Scene()
        mesh = scene.add_box("Mirrored garment", (1.0, 1.0, 1.0))
        rig = scene.create_skeleton("Rig")
        left = scene.add_bone(rig.id, "Left", (1, 0, 0), (1, 0, 1), rig.bones[0].id)
        right = scene.add_bone(rig.id, "Right", (-1, 0, 0), (-1, 0, 1), rig.bones[0].id)
        scene.bind_mesh(mesh.id, rig.id)
        pairs, _, _ = match_mirrored_vertices(mesh.mesh.vertices, tolerance=1e-8)
        self.assertTrue(pairs)
        positive, negative = pairs[0]
        binding = mesh.skin_binding
        binding.weights[positive] = {rig.bones[0].id: 0.5, left.id: 0.5}
        binding.weights[negative] = {rig.bones[0].id: 0.5, right.id: 0.5}
        scene.validate()
        engine = OperationEngine(scene)
        before = copy.deepcopy(scene.objects[mesh.id].skin_binding.weights)
        engine.execute("edit_mirrored_skin_weights", {
            "object_id": mesh.id, "skeleton_id": rig.id,
            "bone_id": left.id, "mirror_bone_id": right.id,
            "vertex_pairs": [[positive, negative]], "falloffs": [1.0],
            "mode": "replace", "value": 1.0, "strength": 1.0,
        })
        edited = scene.objects[mesh.id].skin_binding.weights
        self.assertEqual(1.0, edited[positive][left.id])
        self.assertEqual(1.0, edited[negative][right.id])
        self.assertTrue(engine.undo())
        self.assertEqual(before, scene.objects[mesh.id].skin_binding.weights)
        with self.assertRaisesRegex(Exception, "unique, distinct"):
            engine.execute("edit_mirrored_skin_weights", {
                "object_id": mesh.id, "skeleton_id": rig.id,
                "bone_id": left.id, "mirror_bone_id": right.id,
                "vertex_pairs": [[positive, positive]], "falloffs": [1.0],
                "mode": "replace", "value": 1.0, "strength": 1.0,
            })

    def test_invalid_tolerance_is_rejected(self):
        with self.assertRaisesRegex(SceneError, "tolerance"):
            match_mirrored_vertices([(0.0, 0.0, 0.0)], tolerance=0)


if __name__ == "__main__":
    unittest.main()
