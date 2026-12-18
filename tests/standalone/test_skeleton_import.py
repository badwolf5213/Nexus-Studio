# SPDX-License-Identifier: GPL-2.0-or-later
"""Focused standalone skeleton import and transaction regressions."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from aurora_standalone.operations import OperationEngine
from aurora_standalone.rigging import Bone, Skeleton, SkinBinding, deformed_vertices
from aurora_standalone.scene import Scene
from aurora_standalone.scene_project import load_scene_project, save_scene_project
from aurora_standalone.skeleton_import import SkeletonImportError, import_skeleton_file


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
        before = scene.to_dict()
        result = engine.merge_imported_skeleton(imported, "dae")
        self.assertEqual(imported.id, result.details["skeleton_id"])
        self.assertIn(imported.id, scene.skeletons)
        self.assertEqual(mesh.id, next(iter(scene.objects)))
        engine.undo()
        self.assertEqual(before, scene.to_dict())
        engine.redo()
        self.assertIn(imported.id, scene.skeletons)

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
