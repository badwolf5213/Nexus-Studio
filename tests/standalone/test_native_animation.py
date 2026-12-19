# SPDX-License-Identifier: GPL-2.0-or-later
"""Functional native animation and rig deformation regressions."""
from __future__ import annotations

import tempfile
import unittest
import uuid
import copy
from pathlib import Path

from aurora_standalone.animation import AnimationClip, AnimationCurve, AnimationError, AnimationKeyframe
from aurora_standalone.operations import OperationEngine, OperationError
from aurora_standalone.rigging import deformed_vertices
from aurora_standalone.scene import Scene, SceneError
from aurora_standalone.scene_project import load_scene_project, save_scene_project
from aurora_standalone.universal_import import import_asset


class NativeAnimationTests(unittest.TestCase):
    def setUp(self):
        self.scene = Scene()
        self.mesh = self.scene.add_box("Rigged mesh", (1, 1, 1))
        self.rig = self.scene.create_skeleton("Test rig")
        self.bone = self.rig.bones[0]
        self.scene.bind_mesh(self.mesh.id, self.rig.id)
        for index in range(len(self.mesh.mesh.vertices)):
            self.scene.set_vertex_weight(self.mesh.id, [index], self.bone.id, 1.0)
        self.engine = OperationEngine(self.scene)

    def test_clip_interpolates_translation_and_serializes_additively(self):
        clip = AnimationClip(str(uuid.uuid4()), "Move", 24.0, [
            AnimationCurve(self.rig.id, self.bone.id, "translation", 0, [
                AnimationKeyframe(1, 0), AnimationKeyframe(11, 10),
            ])
        ])
        clip.validate()
        self.assertEqual(5.0, clip.curves[0].sample(6))
        self.scene.animation_clips[clip.id] = clip
        restored = Scene.from_dict(self.scene.to_dict())
        self.assertEqual(clip.to_dict(), restored.animation_clips[clip.id].to_dict())
        legacy = self.scene.to_dict()
        legacy.pop("animation_clips")
        legacy.pop("active_animation_clip_id")
        legacy.pop("animation_frame")
        self.assertEqual({}, Scene.from_dict(legacy).animation_clips)

    def test_two_pose_deformation_save_reopen_and_undo_redo(self):
        clip_result = self.engine.execute("create_animation_clip", {"name": "Reach", "frame_rate": 30})
        clip_id = clip_result.details["clip_id"]
        mesh_id = self.mesh.id
        initial_vertices = list(self.scene.objects[mesh_id].mesh.vertices)
        self.engine.execute("key_bone_pose", {"clip_id": clip_id, "skeleton_id": self.rig.id,
                                                 "bone_id": self.bone.id, "frame": 1})
        self.engine.execute("pose_bone_transform", {"skeleton_id": self.rig.id, "bone_id": self.bone.id,
                                                       "translation": (0.0, 0.0, 0.0),
                                                       "rotation_degrees": (0.0, 0.0, 0.0),
                                                       "object_ids": [self.mesh.id]})
        self.engine.execute("pose_bone_transform", {"skeleton_id": self.rig.id, "bone_id": self.bone.id,
                                                       "translation": (1.0, 0.0, 0.0),
                                                       "rotation_degrees": (0.0, 0.0, 0.0),
                                                       "object_ids": [self.mesh.id]})
        self.engine.execute("key_bone_pose", {"clip_id": clip_id, "skeleton_id": self.rig.id,
                                                 "bone_id": self.bone.id, "frame": 11})
        self.engine.execute("set_animation_frame", {"clip_id": clip_id, "frame": 1})
        at_start = list(self.scene.objects[mesh_id].mesh.vertices)
        self.assertEqual(initial_vertices, at_start)
        self.engine.execute("set_animation_frame", {"clip_id": clip_id, "frame": 11})
        at_end = list(self.scene.objects[mesh_id].mesh.vertices)
        self.assertAlmostEqual(1.0, at_end[0][0] - at_start[0][0])
        self.assertEqual(self.scene.to_dict(), Scene.from_dict(self.scene.to_dict()).to_dict())
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "animated.nexus"
            save_scene_project(path, name="Animation test", scene=self.scene, assets={"fixture": b"kept"})
            reopened = load_scene_project(path)
            self.assertEqual(at_end, reopened.scene.objects[mesh_id].mesh.vertices)
            self.assertEqual(6, len(reopened.scene.animation_clips[clip_id].curves))
            self.assertEqual(b"kept", reopened.metadata.read_asset("fixture"))
        self.assertTrue(self.engine.undo())
        self.assertEqual(at_start, self.scene.objects[mesh_id].mesh.vertices)
        self.assertTrue(self.engine.redo())
        self.assertEqual(at_end, self.scene.objects[mesh_id].mesh.vertices)

    def test_invalid_references_and_protected_geometry_roll_back(self):
        clip = self.scene.create_animation_clip("Invalid")
        clip.curves = [AnimationCurve(self.rig.id, str(uuid.uuid4()), "translation", 0,
                                      [AnimationKeyframe(1, 0)])]
        with self.assertRaises(SceneError):
            self.scene.validate()
        self.scene.animation_clips.pop(clip.id)
        valid = self.scene.create_animation_clip("Protected test")
        self.scene.key_bone_pose(valid.id, self.rig.id, self.bone.id, 1)
        self.scene.pose_bone_transform(self.rig.id, self.bone.id, (1.0, 0.0, 0.0))
        self.scene.key_bone_pose(valid.id, self.rig.id, self.bone.id, 2)
        self.scene.protected_components[self.mesh.id] = "approved"
        before = self.scene.to_dict()
        with self.assertRaises(Exception):
            self.engine.execute("set_animation_frame", {"clip_id": valid.id, "frame": 1})
        self.assertEqual(before, self.scene.to_dict())

    def test_bezier_interpolation_and_invalid_curve_rejection(self):
        curve = AnimationCurve(str(uuid.uuid4()), str(uuid.uuid4()), "translation", 0, [
            AnimationKeyframe(0, 0, "bezier", (0, 0), (3, 0)),
            AnimationKeyframe(10, 10, "linear", (7, 10), (10, 10)),
        ])
        curve.validate()
        self.assertAlmostEqual(5, curve.sample(5), places=4)
        curve.keyframes[1].frame = -1
        with self.assertRaises(AnimationError):
            curve.validate()

    def test_repository_ruth2_source_and_ambiguous_skin_data_round_trip(self):
        source = (Path(__file__).resolve().parents[2] / "Test Files"
                  / "Ruth2v4Dev_PartialLindenSkeleton (1).blend")
        if not source.is_file():
            self.skipTest("repository Ruth2 replacement fixture is unavailable")
        scene = Scene()
        result = import_asset(source, scene)
        self.assertEqual("blend", result.format)
        self.assertEqual(18, len(result.object_ids))
        self.assertEqual(1, len(scene.skeletons))
        rig = next(iter(scene.skeletons.values()))
        self.assertEqual(128, len(rig.bones))
        self.assertEqual([], rig.bound_object_ids())
        self.assertTrue(all(scene.objects[item].unresolved_skin is not None
                            and scene.objects[item].skin_binding is None
                            for item in result.object_ids))
        body = next(scene.objects[item] for item in result.object_ids
                    if scene.objects[item].name == "Ruth2v4Body")
        raw = copy.deepcopy(body.unresolved_skin.to_dict())
        vertices = list(body.mesh.vertices)
        self.assertEqual(6227, len(vertices))
        self.assertEqual(18, len(body.unresolved_skin.group_maps))
        self.assertEqual(12653, sum(len(row) for row in body.unresolved_skin.raw_weight_records))
        self.assertFalse(scene.animation_clips)
        self.assertEqual(1, len(result.source_documents))

        with tempfile.TemporaryDirectory() as folder:
            project_path = Path(folder) / "ruth2-source.nexus"
            save_scene_project(project_path, name="Ruth2 source preservation", scene=scene,
                               assets=result.assets, media_types=result.media_types,
                               source_documents=result.source_documents)
            project = load_scene_project(project_path)
            document = project.source_documents[0]
            preserved_source = project.metadata.read_asset(document.asset_id)
        reopened = project.scene
        reopened_rig = next(iter(reopened.skeletons.values()))
        reopened_body = next(obj for obj in reopened.objects.values()
                             if obj.name == "Ruth2v4Body")
        self.assertEqual(rig.to_dict(), reopened_rig.to_dict())
        self.assertEqual(raw, reopened_body.unresolved_skin.to_dict())
        self.assertEqual(vertices, reopened_body.mesh.vertices)
        self.assertEqual(source.read_bytes(), preserved_source)

    def test_ruth2_source_retains_ambiguous_weights_until_explicit_binding(self):
        source = (Path(__file__).resolve().parents[2] / "Test Files"
                  / "Ruth2v4Dev_PartialLindenSkeleton (1).blend")
        if not source.exists():
            self.skipTest("repository Ruth2 fixture is unavailable")
        scene = Scene()
        result = import_asset(source, scene)
        rig = next(iter(scene.skeletons.values()))
        self.assertEqual(18, len(result.object_ids))
        self.assertEqual(128, len(rig.bones))
        self.assertEqual(0, len(rig.bound_object_ids()))
        self.assertEqual(18, sum(scene.objects[item].unresolved_skin is not None for item in result.object_ids))
        body = next(scene.objects[item] for item in result.object_ids if scene.objects[item].name == "Ruth2v4Body")
        source_skin = body.unresolved_skin
        self.assertEqual(18, len(source_skin.group_maps))
        self.assertEqual(len(body.mesh.vertices), len(source_skin.indexed_weights))
        self.assertGreater(sum(len(row) for row in source_skin.indexed_weights), 0)
        self.assertTrue(any("ambiguous Blender vertex-group ownership" in warning
                            for warning in result.warnings))
        self.assertEqual(1, len(result.source_documents))
        self.assertEqual(source.stat().st_size,
                         len(result.assets[result.source_documents[0].asset_id]))

        with tempfile.TemporaryDirectory() as folder:
            project_path = Path(folder) / "ruth-unresolved.nexus"
            save_scene_project(project_path, name="Ruth2 unresolved import", scene=scene,
                               assets=result.assets, media_types=result.media_types,
                               source_documents=result.source_documents)
            project = load_scene_project(project_path)
            reopened = project.scene
            reopened_body = reopened.objects[body.id]
            self.assertEqual(source_skin.to_dict(), reopened_body.unresolved_skin.to_dict())
            self.assertEqual(source.read_bytes(), project.metadata.read_asset(project.source_documents[0].asset_id))

            reopened_rig = next(iter(reopened.skeletons.values()))
            group_map_index = 0
            group_map = reopened_body.unresolved_skin.group_maps[group_map_index]
            bone_ids_by_name = {bone.name.casefold(): bone.id for bone in reopened_rig.bones}
            bone_ids = [bone_ids_by_name.get(name.casefold()) for name in group_map]
            candidate, report = reopened.unresolved_skin_candidate(
                reopened_body.id, reopened_rig.id, group_map_index, bone_ids
            )
            self.assertEqual(len(reopened_body.mesh.vertices), len(candidate.weights))
            self.assertEqual(0, report["unweighted_vertices"])
            self.assertEqual("missing_evidence", report["evidence"]["ownership_classification"])
            self.assertTrue(report["evidence"]["user_confirmation_required"])
            self.assertEqual(0, len(reopened_rig.bound_object_ids()))
            self.assertEqual([], reopened_body.unresolved_skin.review_decisions)
            self.assertEqual(source_skin.to_dict(), reopened_body.unresolved_skin.to_dict())
            source_state = reopened.to_dict()
            chosen_bone = next(iter(next(row for row in candidate.weights if row)))
            provisional_rig = copy.deepcopy(reopened_rig)
            next(bone for bone in provisional_rig.bones if bone.id == chosen_bone).pose_translation = (0.02, 0.0, 0.0)
            provisional_vertices = deformed_vertices(provisional_rig, candidate)
            provisional_displacement = max(
                (sum((a - b) ** 2 for a, b in zip(left, right)) ** 0.5
                 for left, right in zip(candidate.rest_vertices, provisional_vertices)), default=0.0
            )
            self.assertGreater(provisional_displacement, 1e-6)
            self.assertEqual(source_state, reopened.to_dict())


if __name__ == "__main__":
    unittest.main()
