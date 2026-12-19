# SPDX-License-Identifier: GPL-2.0-or-later
"""Independent COLLADA consumer checks (requires the optional pycollada test extra)."""

from __future__ import annotations

import math
import tempfile
import unittest
import uuid
from pathlib import Path

try:
    import collada
    import numpy as np
except ImportError:  # Keep the base standalone suite usable without test extras.
    collada = None
    np = None

from aurora_standalone.collada_export import ColladaExportError, export_collada, rigged_collada_preflight
from aurora_standalone.rigging import Bone, SkinBinding, deformed_vertices
from aurora_standalone.scene import Material, Scene


@unittest.skipUnless(collada is not None, "install requirements-standalone-interchange-tests.txt")
class IndependentColladaExportTests(unittest.TestCase):
    """Read exports through pycollada, which is not used by Aurora at runtime."""

    def make_scene(self, profile: str):
        scene = Scene()
        mesh = scene.add_box("Interop garment", (0.8, 0.6, 1.2))
        rig = scene.create_classic_avatar_skeleton("Interop skeleton")
        pelvis = next(b for b in rig.bones if b.name == "mPelvis")
        used_bone = pelvis
        if profile == "sl_bento":
            rig.profile_id = "imported_avastar_bento"
            used_bone = Bone(str(uuid.uuid4()), "mTail1", pelvis.id,
                             (0.0, 0.0, 0.0), (0.0, 0.0, 0.2))
            rig.bones.append(used_bone)
        elif profile == "sl_fitted":
            rig.profile_id = "imported_fitted_mesh"
            used_bone = Bone(str(uuid.uuid4()), "BELLY", pelvis.id,
                             (0.0, 0.0, 0.0), (0.0, 0.0, 0.2))
            rig.bones.append(used_bone)
            scene.approve_viewer_collision_baseline(
                rig.id,
                "I confirm this rig uses the standard Second Life collision baseline",
            )
        elif profile == "opensim_custom":
            rig.profile_id = "custom"
            used_bone = Bone(str(uuid.uuid4()), "NexusCustomJoint", pelvis.id,
                             (0.0, 0.0, 0.0), (0.0, 0.0, 0.2))
            rig.bones.append(used_bone)

        # Give the exported joint a nontrivial bind transform so the parser
        # comparison catches matrix ordering and inverse-bind regressions.
        used_bone.rest_matrix = ((1.0, 0.0, 0.0, 0.1),
                                 (0.0, 1.0, 0.0, -0.2),
                                 (0.0, 0.0, 1.0, 0.3),
                                 (0.0, 0.0, 0.0, 1.0))
        used_bone.inverse_bind_matrix = ((1.0, 0.0, 0.0, -0.1),
                                         (0.0, 1.0, 0.0, 0.2),
                                         (0.0, 0.0, 1.0, -0.3),
                                         (0.0, 0.0, 0.0, 1.0))
        scene.bind_mesh(mesh.id, rig.id)
        scene.objects[mesh.id].skin_binding = SkinBinding(
            rig.id, list(mesh.mesh.vertices), [{used_bone.id: 1.0} for _ in mesh.mesh.vertices]
        )
        mesh.mesh.uv_maps["InteropUV"] = [
            [(float(corner == 1 or corner == 2), float(corner >= 2)) for corner in range(len(face))]
            for face in mesh.mesh.faces
        ]
        mesh.mesh.active_uv_map = "InteropUV"
        material = scene.add_material(Material(name="Classic diffuse material", diffuse_color=(0.25, 0.5, 0.75, 1.0)))
        mesh.material_id = material.id
        scene.validate()
        return scene, mesh, rig, used_bone

    def parse(self, path: Path):
        document = collada.Collada(str(path))
        self.assertEqual([], list(document.errors), "independent COLLADA parser reported errors")
        controllers = list(document.controllers)
        self.assertTrue(controllers, "export contains no independently parsed skin controller")
        return document, controllers

    def test_each_profile_parses_with_joint_palette_weights_bind_and_material_data(self):
        profiles = ("sl_classic", "sl_bento", "sl_fitted", "opensim_custom")
        for profile in profiles:
            with self.subTest(profile=profile), tempfile.TemporaryDirectory() as directory:
                scene, mesh, rig, used_bone = self.make_scene(profile)
                path = export_collada(Path(directory) / f"{profile}.dae", scene, (mesh.id,),
                                      target_profile=profile)
                document, controllers = self.parse(path)
                self.assertEqual(1, len(controllers))
                skin = controllers[0]
                joint_names = list(skin.sourcebyid[skin.joint_source])
                self.assertEqual([used_bone.name], joint_names)
                self.assertEqual(len(mesh.mesh.vertices), len(skin.vcounts))
                self.assertTrue(all(count == 1 for count in skin.vcounts))
                self.assertTrue(all(int(row[0]) == 0 for row in skin.joint_index))
                weight_values = skin.sourcebyid[skin.weight_source].data.reshape(-1)
                self.assertTrue(all(math.isclose(float(weight_values[int(row[0])]), 1.0, abs_tol=1e-7)
                                    for row in skin.weight_index))
                self.assertTrue(np.allclose(skin.bind_shape_matrix, np.eye(4), atol=1e-7))
                self.assertTrue(np.allclose(skin.joint_matrices[used_bone.name],
                                            np.asarray(used_bone.inverse_bind_matrix), atol=1e-7))
                self.assertIn("uv-0", document.geometries[0].sourceById)
                self.assertTrue(document.materials, "diffuse material missing from independent parse")
                primitives = list(document.geometries[0].primitives)
                self.assertEqual(len(mesh.mesh.faces), sum(primitive.npolygons for primitive in primitives))
                self.assertEqual(sum(len(face) for face in mesh.mesh.faces),
                                 sum(len(primitive.vertex_index) for primitive in primitives))
                self.assertTrue(all(getattr(primitive, "material", None) for primitive in primitives))
                self.assertEqual("Z_UP", document.assetInfo.upaxis)
                self.assertAlmostEqual(1.0, document.assetInfo.unitmeter)
                # Joint nodes and their source rest transforms are parsed too.
                node = next(item for item in document.scene.nodes
                            if getattr(item, "id", None) == "avatar-skeleton-0")
                self.assertTrue(node.children)

    def test_real_aurora_rig_03_fitted_body_preserves_collision_weights_in_dae(self):
        source = Path("Test Files/Aurora_Rig_03.blend")
        if not source.is_file():
            self.skipTest("supplied Aurora_Rig_03 fixture is unavailable")
        from aurora_standalone.scene import Scene
        from aurora_standalone.universal_import import import_asset

        scene = Scene()
        import_asset(source, scene)
        rig = next(iter(scene.skeletons.values()))
        body = next(obj for obj in scene.objects.values() if obj.name == "Ruth2v4Body")
        original_weights = [dict(row) for row in body.skin_binding.weights]
        report = rigged_collada_preflight(scene, body, "sl_fitted")
        fitted = report["fitted_mesh_compatibility"]
        self.assertEqual(20, len(fitted["weighted_collision_volume_joint_names"]))
        self.assertEqual(24, fitted["supported_collision_effect_parameter_count"])
        self.assertFalse(fitted["viewer_shape_parity_verified"])
        self.assertEqual(original_weights, body.skin_binding.weights)
        with tempfile.TemporaryDirectory() as directory:
            path = export_collada(Path(directory) / "Ruth2v4Body-fitted.dae", scene, (body.id,),
                                  target_profile="sl_fitted")
            _document, controllers = self.parse(path)
            self.assertEqual(1, len(controllers))
            skin = controllers[0]
            exported_names = set(skin.sourcebyid[skin.joint_source])
            self.assertTrue(set(fitted["weighted_collision_volume_joint_names"]) <= exported_names)
            self.assertEqual(len(body.mesh.vertices), len(skin.vcounts))
            self.assertEqual(original_weights, body.skin_binding.weights)

    def test_unresolved_source_rig_metadata_blocks_dae_without_overwriting(self):
        with tempfile.TemporaryDirectory() as directory:
            scene, mesh, rig, bone = self.make_scene("sl_classic")
            before_path = export_collada(Path(directory) / "before.dae", scene, (mesh.id,),
                                         target_profile="sl_classic")
            before, before_controllers = self.parse(before_path)
            before_skin = before_controllers[0]
            before_joint_names = list(before_skin.sourcebyid[before_skin.joint_source])
            before_positions = np.asarray(before.geometries[0].sourceById["positions-0"].data)
            before_inverse = np.asarray(before_skin.joint_matrices[bone.name])

            bone.source_rig_matrices = {"rest_mat": tuple(float(i) for i in range(16)),
                                        "bind_mat": tuple(float(16 - i) for i in range(16))}
            bone.source_rig_property_issues = {"bind_mat": "conflicting duplicate in source"}
            destination = Path(directory) / "protected.dae"
            destination.write_bytes(b"existing complete DAE")
            with self.assertRaisesRegex(ColladaExportError, "Rigged DAE export is blocked"):
                export_collada(destination, scene, (mesh.id,), target_profile="sl_classic")
            self.assertEqual(b"existing complete DAE", destination.read_bytes())
            # Confirm the pre-metadata generic path still parsed as expected.
            self.assertEqual([bone.name], before_joint_names)
            self.assertEqual(len(mesh.mesh.vertices), len(before_positions))
            self.assertEqual(len(mesh.mesh.vertices), len(before_skin.vcounts))
            self.assertTrue(all(count == 1 for count in before_skin.vcounts))
            self.assertTrue(np.isfinite(before_inverse).all())

    def test_independent_parser_skinning_matches_nexus_pose_for_three_rotations(self):
        with tempfile.TemporaryDirectory() as directory:
            scene, mesh, rig, bone = self.make_scene("opensim_custom")
            pelvis = next(item for item in rig.bones if item.name == "mPelvis")
            mesh.skin_binding.weights = [
                {pelvis.id: 0.35, bone.id: 0.65} for _ in mesh.mesh.vertices
            ]
            path = export_collada(Path(directory) / "posed.dae", scene, (mesh.id,),
                                  target_profile="opensim_custom")
            document, controllers = self.parse(path)
            skin = controllers[0]
            parsed_positions = np.asarray(skin.geometry.sourceById["positions-0"].data, dtype=float)

            def collect_joint_globals(node, parent_matrix, output):
                local = np.eye(4)
                for transform in getattr(node, "transforms", ()):
                    if hasattr(transform, "matrix"):
                        local = local @ np.asarray(transform.matrix, dtype=float)
                global_matrix = parent_matrix @ local
                xml_node = getattr(node, "xmlnode", None)
                if xml_node is not None and xml_node.get("sid"):
                    output[xml_node.get("sid")] = global_matrix
                for child in getattr(node, "children", ()):
                    if hasattr(child, "children"):
                        collect_joint_globals(child, global_matrix, output)

            skeleton_node = next(item for item in document.scene.nodes
                                 if getattr(item, "id", None) == "avatar-skeleton-0")
            parsed_rest = {}
            collect_joint_globals(skeleton_node, np.eye(4), parsed_rest)
            joint_names = list(skin.sourcebyid[skin.joint_source])
            self.assertEqual({pelvis.name, bone.name}, set(joint_names))
            self.assertTrue(set(joint_names).issubset(parsed_rest))
            parsed_inverse_bind = {name: np.asarray(skin.joint_matrices[name], dtype=float)
                                   for name in joint_names}
            for angle in (0.0, 23.0, -41.0):
                with self.subTest(angle=angle):
                    pelvis.pose_rotation_degrees = (0.0, 0.0, angle * 0.25)
                    bone.pose_rotation_degrees = (0.0, 0.0, angle)
                    expected = np.asarray(deformed_vertices(rig, mesh.skin_binding), dtype=float)
                    posed_globals = {}
                    rig_by_id = {item.id: item for item in rig.bones}
                    for source_bone in rig.bones:
                        if source_bone.name not in parsed_rest:
                            continue
                        rest_global = parsed_rest[source_bone.name]
                        parent = rig_by_id.get(source_bone.parent_id) if source_bone.parent_id else None
                        rest_local = (np.linalg.inv(parsed_rest[parent.name]) @ rest_global
                                      if parent else rest_global)
                        rx, ry, rz = (math.radians(value) for value in source_bone.pose_rotation_degrees)
                        cx, sx, cy, sy, cz, sz = math.cos(rx), math.sin(rx), math.cos(ry), math.sin(ry), math.cos(rz), math.sin(rz)
                        rotate = np.asarray(((cz * cy, cz * sy * sx - sz * cx, cz * sy * cx + sz * sx, 0.0),
                                             (sz * cy, sz * sy * sx + cz * cx, sz * sy * cx - cz * sx, 0.0),
                                             (-sy, cy * sx, cy * cx, 0.0),
                                             (0.0, 0.0, 0.0, 1.0)))
                        translation = np.eye(4)
                        translation[:3, 3] = source_bone.pose_translation
                        local_pose = rest_local @ translation @ rotate
                        posed_globals[source_bone.name] = (
                            posed_globals[parent.name] @ local_pose if parent else local_pose
                        )

                    homogeneous = np.column_stack((parsed_positions, np.ones(len(parsed_positions))))
                    actual = np.zeros((len(parsed_positions), 3), dtype=float)
                    weight_values = skin.sourcebyid[skin.weight_source].data.reshape(-1)
                    for vertex_index, (joint_indices, weight_indices) in enumerate(
                            zip(skin.joint_index, skin.weight_index)):
                        for joint_index, weight_index in zip(joint_indices, weight_indices):
                            name = joint_names[int(joint_index)]
                            matrix = posed_globals[name] @ parsed_inverse_bind[name]
                            actual[vertex_index] += (matrix @ homogeneous[vertex_index])[:3] * float(
                                weight_values[int(weight_index)])
                    self.assertTrue(np.allclose(actual, expected, atol=2e-6, rtol=1e-6))

    def test_shared_rig_uses_independently_parsed_distinct_mesh_palettes(self):
        with tempfile.TemporaryDirectory() as directory:
            scene, first, rig, first_bone = self.make_scene("sl_bento")
            second = scene.add_box("Second garment", (0.4, 0.4, 0.4))
            second_bone = next(b for b in rig.bones if b.name == "mPelvis")
            scene.bind_mesh(second.id, rig.id)
            scene.objects[second.id].skin_binding = SkinBinding(
                rig.id, list(second.mesh.vertices), [{second_bone.id: 1.0} for _ in second.mesh.vertices]
            )
            scene.validate()
            path = export_collada(Path(directory) / "shared.dae", scene, (first.id, second.id),
                                  target_profile="sl_bento")
            document, controllers = self.parse(path)
            self.assertEqual(2, len(controllers))
            palettes = [list(item.sourcebyid[item.joint_source]) for item in controllers]
            self.assertEqual([[first_bone.name], [second_bone.name]], palettes)
            self.assertEqual(2, len([item for item in document.scene.objects("controller")]))


    def test_shape_preview_does_not_bake_into_fitted_dae_export(self):
        with tempfile.TemporaryDirectory() as directory:
            scene, mesh, rig, _bone = self.make_scene("sl_fitted")
            baseline_path = export_collada(Path(directory) / "neutral.dae", scene, (mesh.id,),
                                            target_profile="sl_fitted")
            _baseline, baseline_controllers = self.parse(baseline_path)
            baseline_positions = np.asarray(
                baseline_controllers[0].geometry.sourceById["positions-0"].data, dtype=float
            ).copy()
            baseline_weights = [dict(row) for row in mesh.skin_binding.weights]
            scene.set_avatar_shape(rig.id, {"634": 1.0}, "female")
            self.assertNotEqual(list(mesh.mesh.vertices), list(mesh.skin_binding.rest_vertices))
            shaped_path = export_collada(Path(directory) / "shaped-preview.dae", scene, (mesh.id,),
                                         target_profile="sl_fitted")
            _shaped, shaped_controllers = self.parse(shaped_path)
            shaped_positions = np.asarray(
                shaped_controllers[0].geometry.sourceById["positions-0"].data, dtype=float
            )
            self.assertTrue(np.array_equal(baseline_positions, shaped_positions))
            self.assertEqual(baseline_weights, mesh.skin_binding.weights)
            self.assertEqual(len(baseline_controllers), len(shaped_controllers))


if __name__ == "__main__":
    unittest.main()
