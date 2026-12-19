# SPDX-License-Identifier: GPL-2.0-or-later
"""Export-only skin influence reduction, including the repository's real rig fixture."""

from __future__ import annotations

import copy
import math
import tempfile
import unittest
from pathlib import Path

try:
    import collada
    import numpy as np
except ImportError:
    collada = None
    np = None

from aurora_standalone.collada_export import export_collada, rigged_collada_preflight
from aurora_standalone.rigging import deformed_vertices
from aurora_standalone.scene import Scene
from aurora_standalone.scene_project import load_scene_project, save_scene_project
from aurora_standalone.task_control import TaskCancelled
from aurora_standalone.universal_import import import_asset
from aurora_standalone.viewport_render import _transform_point, _world_matrices
from aurora_standalone.weight_reduction import (
    WeightReductionError, analyze_weight_reduction, apply_weight_reduction_to_export_snapshot,
)


class WeightReductionTests(unittest.TestCase):
    def make_overweighted_scene(self):
        scene = Scene()
        mesh = scene.add_box("Weighted test garment", (1.0, 1.0, 1.0))
        rig = scene.create_classic_avatar_skeleton("Test rig")
        pelvis = next(bone for bone in rig.bones if bone.name == "mPelvis")
        torso = next(bone for bone in rig.bones if bone.name == "mTorso")
        chest = next(bone for bone in rig.bones if bone.name == "mChest")
        neck = next(bone for bone in rig.bones if bone.name == "mNeck")
        head = next(bone for bone in rig.bones if bone.name == "mHead")
        scene.bind_mesh(mesh.id, rig.id)
        mesh.skin_binding.weights = [
            {pelvis.id: .4, torso.id: .3, chest.id: .2, neck.id: .08, head.id: .02}
            for _ in mesh.mesh.vertices
        ]
        scene.validate()
        return scene, mesh, rig

    def test_reduction_is_deterministic_normalized_and_changes_only_export_copy(self):
        scene, mesh, _rig = self.make_overweighted_scene()
        original = copy.deepcopy(scene.objects[mesh.id].skin_binding.weights)
        first = analyze_weight_reduction(scene, (mesh.id,), displacement_tolerance=0.005)
        second = analyze_weight_reduction(scene, (mesh.id,), displacement_tolerance=0.005)
        self.assertEqual(first["weight_overrides"], second["weight_overrides"])
        self.assertEqual(original, scene.objects[mesh.id].skin_binding.weights)
        report = first["meshes"][0]
        self.assertEqual(len(mesh.mesh.vertices), report["affected_vertex_count"])
        proposed_rows = report["proposed_weights"]
        self.assertTrue(all(len(row) == 4 for row in proposed_rows))
        self.assertTrue(all(math.isclose(sum(row.values()), 1.0, abs_tol=1e-10) for row in proposed_rows))
        self.assertGreater(report["removed_influence_count"], 0)
        export_scene = Scene.from_dict(scene.to_dict())
        apply_weight_reduction_to_export_snapshot(export_scene, first)
        self.assertNotEqual(original, export_scene.objects[mesh.id].skin_binding.weights)
        self.assertEqual(original, scene.objects[mesh.id].skin_binding.weights)

    def test_cancel_and_stale_source_weights_fail_without_mutating_scene(self):
        scene, mesh, _rig = self.make_overweighted_scene()
        original = copy.deepcopy(mesh.skin_binding.weights)
        cancel = __import__("threading").Event()
        cancel.set()
        with self.assertRaises(TaskCancelled):
            analyze_weight_reduction(scene, (mesh.id,), cancel_event=cancel)
        mid_task_cancel = __import__("threading").Event()
        with self.assertRaises(TaskCancelled):
            analyze_weight_reduction(
                scene, (mesh.id,), cancel_event=mid_task_cancel,
                progress=lambda *_args: mid_task_cancel.set(),
            )
        report = analyze_weight_reduction(scene, (mesh.id,))
        export_scene = Scene.from_dict(scene.to_dict())
        export_scene.objects[mesh.id].skin_binding.weights[0][next(iter(original[0]))] = .39
        with self.assertRaisesRegex(WeightReductionError, "changed after the export preview"):
            apply_weight_reduction_to_export_snapshot(export_scene, report)
        self.assertEqual(original, scene.objects[mesh.id].skin_binding.weights)


class RealFixtureExportGuardTests(unittest.TestCase):
    def test_ruth2_weight_maps_remain_unresolved_and_export_is_blocked(self):
        source = (Path(__file__).resolve().parents[2] / "Test Files"
                  / "Ruth2v4Dev_PartialLindenSkeleton (1).blend")
        if not source.is_file():
            self.skipTest("repository Ruth2 replacement fixture is unavailable")
        from aurora_standalone.collada_export import ColladaExportError, export_collada

        scene = Scene()
        imported = import_asset(source, scene)
        rig = next(iter(scene.skeletons.values()))
        body = next(scene.objects[item] for item in imported.object_ids
                    if scene.objects[item].name == "Ruth2v4Body")
        raw_before = copy.deepcopy(body.unresolved_skin.to_dict())
        weights_before = copy.deepcopy(body.unresolved_skin.indexed_weights)
        self.assertEqual((18, 128, 0),
                         (len(imported.object_ids), len(rig.bones), len(rig.bound_object_ids())))
        with tempfile.TemporaryDirectory() as folder:
            destination = Path(folder) / "ruth2-fitted.dae"
            with self.assertRaisesRegex(ColladaExportError, "explicit group-map and skeleton binding"):
                export_collada(destination, scene, (body.id,), target_profile="sl_fitted")
            self.assertFalse(destination.exists())
        self.assertEqual(raw_before, body.unresolved_skin.to_dict())
        self.assertEqual(weights_before, body.unresolved_skin.indexed_weights)
        self.assertIsNone(body.skin_binding)


if __name__ == "__main__":
    unittest.main()
