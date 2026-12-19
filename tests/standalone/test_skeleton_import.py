# SPDX-License-Identifier: GPL-2.0-or-later
"""Focused standalone skeleton import and transaction regressions."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from aurora_standalone.operations import OperationEngine
from aurora_standalone.rigging import (Bone, RiggingError, Skeleton, SkinBinding,
                                       deformed_vertices, transform_provenance_summary)
from aurora_standalone.scene import Scene
from aurora_standalone.scene_project import load_scene_project, save_scene_project
from aurora_standalone.skeleton_import import (SkeletonImportError, _read_blender_source_rig_properties,
                                               import_skeleton_file)


class SkeletonImportTests(unittest.TestCase):
    def _dae(self, source: str) -> Path:
        self.temp = tempfile.TemporaryDirectory()
        path = Path(self.temp.name) / "rig.dae"
        path.write_text(source, encoding="utf-8")
        self.addCleanup(self.temp.cleanup)
        return path

    def test_collada_import_preserves_joint_hierarchy_units_and_rest_transform(self):
        path = self._dae("""<?xml version="1.0"?>
<COLLADA xmlns="http://www.collada.org/2005/11/COLLADASchema" version="1.4.1">
 <asset><unit meter="0.01"/><up_axis>Y_UP</up_axis></asset>
 <library_visual_scenes><visual_scene id="Scene">
  <node id="root" name="mPelvis" type="JOINT"><translate>0 100 0</translate>
   <node id="arm" name="mArm" type="JOINT"><translate>0 20 0</translate></node>
  </node>
 </visual_scene></library_visual_scenes><scene><instance_visual_scene url="#Scene"/></scene>
</COLLADA>""")
        imported = import_skeleton_file(path)
        self.assertEqual("dae", imported.source_format)
        self.assertEqual(["mPelvis", "mArm"], [bone.name for bone in imported.skeleton.bones])
        root, arm = imported.skeleton.bones
        self.assertAlmostEqual(1.0, root.head[2])
        self.assertEqual(root.id, arm.parent_id)
        self.assertAlmostEqual(1.2, arm.head[2])
        self.assertIsNotNone(arm.rest_matrix)
        self.assertTrue(any("skin controller" in warning for warning in imported.warnings))

    def test_maya_ascii_import_preserves_parenting_and_standard_avatar_scale(self):
        self.temp = tempfile.TemporaryDirectory()
        path = Path(self.temp.name) / "rig.ma"
        self.addCleanup(self.temp.cleanup)
        path.write_text("""requires maya "2012";
currentUnit -l centimeter -a degree -t ntsc;
createNode joint -n "mPelvis";
    setAttr ".t" -type "double3" 0 0 100;
createNode joint -n "mKnee" -p "mPelvis";
    setAttr ".t" -type "double3" 0 0 -50;
""", encoding="utf-8")
        imported = import_skeleton_file(path)
        root, knee = imported.skeleton.bones
        self.assertEqual("ma", imported.source_format)
        self.assertEqual(root.id, knee.parent_id)
        self.assertAlmostEqual(1.0, root.head[2])
        self.assertAlmostEqual(0.5, knee.head[2])
        self.assertIsNotNone(knee.rest_matrix)

    def test_unsafe_dae_and_static_obj_are_rejected_with_specific_messages(self):
        path = self._dae("<!DOCTYPE COLLADA [<!ENTITY x SYSTEM 'file:///secret'>]><COLLADA/>")
        with self.assertRaisesRegex(SkeletonImportError, "DTD and entity"):
            import_skeleton_file(path)
        path = path.with_suffix(".obj")
        path.write_text("v 0 0 0\n", encoding="utf-8")
        with self.assertRaisesRegex(SkeletonImportError, "static mesh geometry only"):
            import_skeleton_file(path)

    def test_imported_skeleton_merge_is_undoable_and_preserves_existing_mesh(self):
        path = self._dae("""<COLLADA xmlns="http://www.collada.org/2005/11/COLLADASchema">
 <asset/><library_visual_scenes><visual_scene id="Scene">
  <node id="root" name="Root" type="JOINT"><translate>0 0 0</translate>
   <node id="child" name="Child" type="JOINT"><translate>0 0 1</translate></node>
  </node></visual_scene></library_visual_scenes>
 <scene><instance_visual_scene url="#Scene"/></scene></COLLADA>""")
        scene = Scene()
        mesh = scene.add_box("Existing", (1, 1, 1))
        engine = OperationEngine(scene)
        imported = import_skeleton_file(path).skeleton
        imported.bones[0].source_rig_matrices = {"bind_mat": tuple(float(i) for i in range(16))}
        before = scene.to_dict()
        result = engine.merge_imported_skeleton(imported, "dae")
        self.assertEqual(imported.id, result.details["skeleton_id"])
        self.assertIn(imported.id, scene.skeletons)
        self.assertEqual(mesh.id, next(iter(scene.objects)))
        engine.undo()
        self.assertEqual(before, scene.to_dict())
        engine.redo()
        self.assertIn(imported.id, scene.skeletons)
        self.assertEqual(imported.bones[0].source_rig_matrices,
                         scene.skeletons[imported.id].bones[0].source_rig_matrices)

    def test_imported_skeleton_round_trips_in_nexus_with_assets_and_protected_mesh(self):
        path = self._dae("""<COLLADA xmlns="http://www.collada.org/2005/11/COLLADASchema">
 <asset/><library_visual_scenes><visual_scene id="Scene">
  <node id="root" name="Root" type="JOINT"><translate>0 0 0</translate>
   <node id="child" name="Child" type="JOINT"><translate>0 0 1</translate></node>
  </node></visual_scene></library_visual_scenes>
 <scene><instance_visual_scene url="#Scene"/></scene></COLLADA>""")
        scene = Scene()
        mesh = scene.add_box("Protected mesh", (1, 1, 1))
        scene.protected_components[mesh.id] = "Approved mesh"
        engine = OperationEngine(scene)
        imported = import_skeleton_file(path).skeleton
        engine.merge_imported_skeleton(imported, "dae")
        assets = {"fixture-image": b"synthetic embedded texture"}
        with tempfile.TemporaryDirectory() as folder:
            project_path = Path(folder) / "rigged.nexus"
            save_scene_project(project_path, name="Rig import", scene=scene, assets=assets)
            reopened = load_scene_project(project_path)
            self.assertEqual(assets["fixture-image"], reopened.metadata.read_asset("fixture-image"))
        saved = reopened.scene.skeletons[imported.id]
        self.assertEqual(2, len(saved.bones))
        self.assertEqual(imported.bones[1].rest_matrix, saved.bones[1].rest_matrix)
        self.assertEqual("Approved mesh", reopened.scene.protected_components[mesh.id])

    def test_full_rest_matrices_keep_unposed_mesh_at_bind_position(self):
        import uuid
        root_id, child_id = str(uuid.uuid4()), str(uuid.uuid4())
        root = Bone(root_id, "Root", None, (0, 0, 0), (0, 0, 1),
                    rest_matrix=((1, 0, 0, 0), (0, 1, 0, 0), (0, 0, 1, 0), (0, 0, 0, 1)))
        child = Bone(child_id, "Child", root_id, (1, 0, 0), (1, 0, 1),
                     rest_matrix=((0, -1, 0, 1), (1, 0, 0, 0), (0, 0, 1, 0), (0, 0, 0, 1)))
        rig = Skeleton(str(uuid.uuid4()), "Oriented", bones=[root, child])
        binding = SkinBinding(rig.id, [(1.0, 1.0, 0.0)], [{child_id: 1.0}])
        self.assertEqual([(1.0, 1.0, 0.0)], deformed_vertices(rig, binding))
        child.pose_rotation_degrees = (0.0, 0.0, 90.0)
        posed = deformed_vertices(rig, binding)[0]
        self.assertAlmostEqual(0.0, posed[0], places=6)
        self.assertAlmostEqual(0.0, posed[1], places=6)
        self.assertAlmostEqual(0.0, posed[2], places=6)

    def test_transform_categories_round_trip_without_conflating_rest_bind_or_offsets(self):
        import uuid
        identity = ((1, 0, 0, 0), (0, 1, 0, 0), (0, 0, 1, 0), (0, 0, 0, 1))
        bind = ((1, 0, 0, 0.25), (0, 1, 0, 0), (0, 0, 1, 0), (0, 0, 0, 1))
        reference = ((1, 0, 0, 0.1), (0, 1, 0, 0), (0, 0, 1, 0), (0, 0, 0, 1))
        bone = Bone(str(uuid.uuid4()), "mPelvis", None, (0, 0, 0), (0, 0, 1),
                    rest_matrix=identity, inverse_bind_matrix=identity,
                    inverse_bind_source="source", rest_transform_source="source",
                    source_bind_matrix=bind, source_bind_matrix_source="source",
                    standard_reference_matrix=reference, reference_transform_source="viewer_reference",
                    joint_position_offset=(0.15, 0, 0), joint_offset_source="source",
                    source_rig_matrices={"rest_mat": tuple(range(16)), "bind_mat": tuple(reversed(range(16)))},
                    source_rig_property_issues={"source_properties": "conflicting source record"})
        rig = Skeleton(str(uuid.uuid4()), "Authored transforms", bones=[bone])
        saved = Skeleton.from_dict(rig.to_dict())
        restored = saved.bones[0]
        self.assertEqual(identity, restored.rest_matrix)
        self.assertEqual(bind, restored.source_bind_matrix)
        self.assertEqual(reference, restored.standard_reference_matrix)
        self.assertEqual((0.15, 0.0, 0.0), restored.joint_position_offset)
        self.assertEqual("source", restored.source_bind_matrix_source)
        self.assertEqual("source", restored.joint_offset_source)
        self.assertEqual(bone.source_rig_matrices, restored.source_rig_matrices)
        self.assertEqual(bone.source_rig_property_issues, restored.source_rig_property_issues)
        self.assertEqual({"bones": 1, "source_rest": 1, "source_bind": 1,
                          "source_inverse_bind": 1, "reference_transforms": 1,
                          "source_joint_offsets": 1, "unknown_bind_or_offset": 0,
                          "source_rig_properties_detected": 3,
                          "source_rig_properties_preserved": 2,
                          "source_rig_properties_unsupported": 1},
                         transform_provenance_summary(saved))
        scene = Scene()
        scene.skeletons[rig.id] = rig
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "distinct-transforms.nexus"
            save_scene_project(path, name="Transform provenance", scene=scene,
                               assets={"source": b"original rig source"})
            reopened = load_scene_project(path)
            self.assertEqual(b"original rig source", reopened.metadata.read_asset("source"))
        round_trip = reopened.scene.skeletons[rig.id].bones[0]
        self.assertEqual(bind, round_trip.source_bind_matrix)
        self.assertEqual(reference, round_trip.standard_reference_matrix)
        self.assertEqual((0.15, 0.0, 0.0), round_trip.joint_position_offset)
        self.assertEqual(bone.source_rig_matrices, round_trip.source_rig_matrices)

    def test_blender_source_matrix_properties_are_recognized_but_not_applied(self):
        class Block:
            def __init__(self, name, fields=None, *, dna_type_name="IDProperty", size=0, values=None):
                self.dna_type_name = dna_type_name
                self.size = size
                self.fields = fields or {}
                self.values = values

            def get(self, path, default=...):
                if isinstance(path, tuple):
                    if path in self.fields:
                        return self.fields[path]
                    if len(path) == 1 and path[0] in self.fields:
                        return self.fields[path[0]]
                elif path in self.fields:
                    return self.fields[path]
                if default is not ...:
                    return default
                raise KeyError(path)

            def get_raw_data(self, kind):
                if kind not in (b"float", b"double"):
                    raise AssertionError(kind)
                return list(self.values)

        class Reader:
            def __init__(self, blocks):
                self.blocks = blocks

            def find_block_from_offset(self, pointer):
                return self.blocks.get(pointer)

        def fake_source(matrix_type=2, length=16):
            rest = Block("rest_mat", {
                b"name": "rest_mat", b"type": 5, b"subtype": matrix_type, b"len": length,
                (b"next",): 0, (b"data", b"pointer"): 30,
            })
            bind = Block("bind_mat", {
                b"name": "bind_mat", b"type": 5, b"subtype": 8, b"len": 16,
                (b"next",): 0, (b"data", b"pointer"): 40,
            })
            rest.fields[(b"next",)] = 20
            group = Block("group", {b"type": 6, (b"data", b"group", b"first"): 10})
            bone = Block("bone", {(b"prop",): 1}, dna_type_name="Bone")
            blocks = {1: group, 10: rest, 20: bind,
                      30: Block("rest array", size=16 * 4, values=range(16)),
                      40: Block("bind array", size=16 * 8, values=range(16, 32))}
            return Reader(blocks), bone

        reader, bone_block = fake_source()
        values, issues = _read_blender_source_rig_properties(reader, bone_block)
        self.assertEqual(tuple(float(value) for value in range(16)), values["rest_mat"])
        self.assertEqual(tuple(float(value) for value in range(16, 32)), values["bind_mat"])
        self.assertEqual({}, issues)

        reader, bone_block = fake_source(length=15)
        values, issues = _read_blender_source_rig_properties(reader, bone_block)
        self.assertNotIn("rest_mat", values)
        self.assertIn("16-element", issues["rest_mat"])

        reader, bone_block = fake_source()
        bone_block.fields[(b"prop",)] = 0
        self.assertEqual(({}, {}), _read_blender_source_rig_properties(reader, bone_block))

    def test_transform_provenance_rejects_missing_or_singular_authored_data(self):
        import uuid
        args = (str(uuid.uuid4()), "Bone", None, (0, 0, 0), (0, 0, 1))
        with self.assertRaisesRegex(RiggingError, "source bind transform provenance requires"):
            Bone(*args, source_bind_matrix_source="source").validate()
        with self.assertRaisesRegex(RiggingError, "must be invertible"):
            Bone(*args, source_bind_matrix=((1, 0, 0, 0), (0, 0, 0, 0),
                                            (0, 0, 1, 0), (0, 0, 0, 1)),
                 source_bind_matrix_source="source").validate()
        with self.assertRaisesRegex(RiggingError, "without provenance cannot contain a value"):
            Bone(*args, joint_position_offset=(0.1, 0, 0)).validate()

    def test_old_project_transform_fields_remain_unknown_not_authored(self):
        import uuid
        original = Bone(str(uuid.uuid4()), "Root", None, (0, 0, 0), (0, 0, 1),
                        rest_matrix=((1, 0, 0, 0), (0, 1, 0, 0),
                                     (0, 0, 1, 0), (0, 0, 0, 1)))
        old_record = original.to_dict()
        for key in ("rest_transform_source", "source_bind_matrix", "source_bind_matrix_source",
                    "standard_reference_matrix", "reference_transform_source",
                    "joint_position_offset", "joint_offset_source", "source_rig_matrices",
                    "source_rig_property_issues"):
            old_record.pop(key, None)
        loaded = Bone.from_dict(old_record)
        self.assertEqual("unknown", loaded.rest_transform_source)
        self.assertIsNone(loaded.source_bind_matrix)
        self.assertEqual("not_provided", loaded.source_bind_matrix_source)
        self.assertIsNone(loaded.joint_position_offset)
        self.assertIsNone(loaded.source_rig_matrices)
        self.assertIsNone(loaded.source_rig_property_issues)

    def test_real_ruth2_rest_transform_does_not_become_an_authored_bind_or_joint_offset(self):
        fixture = (Path(__file__).resolve().parents[2] / "Test Files"
                   / "Ruth2v4Dev_PartialLindenSkeleton (1).blend")
        if not fixture.is_file():
            self.skipTest("repository Ruth2 replacement fixture is unavailable")
        imported = import_skeleton_file(fixture)
        counts = transform_provenance_summary(imported.skeleton)
        self.assertGreater(counts["source_rest"], 0)
        self.assertEqual(0, counts["source_bind"])
        self.assertEqual(0, counts["source_inverse_bind"])
        self.assertEqual(0, counts["source_joint_offsets"])
        self.assertEqual(0, counts["source_rig_properties_detected"])
        self.assertTrue(any("No documented Blender/Avastar rest_mat or bind_mat records were detected"
                            in warning for warning in imported.warnings))

    def test_shared_avatar_skeleton_deforms_multiple_meshes_and_round_trips_undoably(self):
        scene = Scene()
        body = scene.add_box("Body", (1, 1, 1))
        clothing = scene.add_box("Clothing", (1, 1, 1))
        engine = OperationEngine(scene)
        rig = scene.create_skeleton("Shared Avatar Rig")
        root = rig.bones[0]
        child = scene.add_bone(rig.id, "Arm", (0, 0, 1), (1, 0, 1), root.id)
        for mesh in (body, clothing):
            scene.bind_mesh(mesh.id, rig.id)
            scene.set_vertex_weight(mesh.id, [0], child.id, 1.0)
        self.assertEqual([body.id, clothing.id], rig.bound_object_ids())
        imported = Scene.from_dict(scene.to_dict())
        ids = [body.id, clothing.id]
        destination = Scene()
        destination_engine = OperationEngine(destination)
        destination_engine.merge_imported_scene(imported, ids, "Avastar .blend")
        self.assertEqual(ids, destination.skeletons[rig.id].bound_object_ids())
        rest_body = destination.objects[body.id].skin_binding.rest_vertices[0]
        rest_clothing = destination.objects[clothing.id].skin_binding.rest_vertices[0]
        posed_state = destination.to_dict()
        destination_engine.execute("pose_bone_transform", {
            "skeleton_id": rig.id, "bone_id": child.id, "translation": (0, 0, 0.25),
            "rotation_degrees": (0, 0, 0), "object_ids": ids,
        })
        self.assertAlmostEqual(rest_body[2] + 0.25, destination.objects[body.id].mesh.vertices[0][2])
        self.assertAlmostEqual(rest_clothing[2] + 0.25, destination.objects[clothing.id].mesh.vertices[0][2])
        posed = destination.to_dict()
        self.assertTrue(destination_engine.undo())
        self.assertEqual(posed_state, destination.to_dict())
        self.assertTrue(destination_engine.redo())
        self.assertEqual(posed, destination.to_dict())
        with tempfile.TemporaryDirectory() as folder:
            project_path = Path(folder) / "avatar.nexus"
            save_scene_project(project_path, name="Avatar", scene=destination, assets={})
            reopened = load_scene_project(project_path).scene
        self.assertEqual(ids, reopened.skeletons[rig.id].bound_object_ids())
        self.assertEqual(destination.objects[body.id].skin_binding.weights,
                         reopened.objects[body.id].skin_binding.weights)
        reopened.validate()
        reopened.unbind_mesh(body.id)
        self.assertEqual([clothing.id], reopened.skeletons[rig.id].bound_object_ids())
        reopened.delete_object(clothing.id)
        self.assertEqual([], reopened.skeletons[rig.id].bound_object_ids())
        reopened.validate()


if __name__ == "__main__":
    unittest.main()
