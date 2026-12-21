# SPDX-License-Identifier: GPL-2.0-or-later
"""Tests for the pinned Viewer head mesh morph data layer."""

from __future__ import annotations

import hashlib
import json
import math
import struct
import unittest
from pathlib import Path
import uuid

from nexus_studio.avatar_shape import evaluate_parameter_drivers, parameter_catalog
from nexus_studio.rigging import RiggingError
from nexus_studio.scene import Scene
from nexus_studio.viewport import ViewportState
from nexus_studio.viewport_render import project_reference_surface, project_reference_surfaces
from nexus_studio.viewer_morphs import (
    apply_viewer_morph, apply_viewer_morphs,
    build_big_brow_reference_preview, build_viewer_reference_assembly_preview,
    build_viewer_reference_preview,
    parse_viewer_llm, parse_viewer_lod_llm, pinned_head_mesh, pinned_head_morph_options,
    pinned_viewer_lod_mesh, pinned_viewer_mesh, pinned_viewer_morph_options,
    pinned_viewer_reference_base_name,
    pinned_viewer_reference_assembly_meshes, pinned_viewer_reference_lod_meshes,
    pinned_viewer_reference_meshes,
    pinned_viewer_driver_source_options, resolve_viewer_driver_morph_targets,
    pinned_viewer_eye_attachment_transforms,
)


class ViewerMorphTests(unittest.TestCase):
    def test_weighted_assembly_catalog_and_morph_skin_application(self):
        expected_counts = {0: 6, 1: 5, 2: 5, 3: 5}
        for lod, count in expected_counts.items():
            meshes = pinned_viewer_reference_assembly_meshes(lod)
            self.assertEqual(count, len(meshes))
            self.assertTrue(all(item.file_name != "avatar_eye.llm" for item in meshes))
            preview = build_viewer_reference_assembly_preview(
                lod, morph_targets=(("20001", 0.5),),
                driver_generated_weights={"20001": 1.0, "872": 0.5},
                skin_neutral=True,
            )
            self.assertEqual(lod, preview.lod)
            expected_parts = count + (2 if lod == 0 else 0)
            self.assertEqual(expected_parts, len(preview.parts))
            weighted = tuple(part for part in preview.parts if part.instance_name is None)
            eyes = tuple(part for part in preview.parts if part.instance_name is not None)
            self.assertTrue(all(part.skin_mode == "viewer_neutral_palette" for part in weighted))
            expected_eye_names = {"eye_left", "eye_right"} if lod == 0 else set()
            self.assertEqual(expected_eye_names, {part.instance_name for part in eyes})
            self.assertTrue(all(part.skin_mode == "raw" for part in eyes))
            head = next(part for part in preview.parts
                        if pinned_viewer_reference_base_name(part.mesh_name) == "avatar_head.llm")
            self.assertEqual((("20001", "Big_Brow", 0.5),), head.morph_parameters[:1])
            self.assertEqual((("872", "Arced_Eyebrows", 0.5),), head.driver_morph_parameters)
            self.assertTrue(all(part.faces for part in preview.parts))

        lod_one = pinned_viewer_reference_assembly_meshes(1)
        self.assertTrue(all(item.reference_mesh in {
            "avatar_head.llm", "avatar_hair.llm", "avatar_upper_body.llm",
            "avatar_lower_body.llm", "avatar_skirt.llm",
        } for item in lod_one))
        with self.assertRaises(RiggingError):
            build_viewer_reference_assembly_preview(0, mesh_names=("avatar_eye.llm",))
        with self.assertRaises(RiggingError):
            build_viewer_reference_assembly_preview(1, mesh_names=("avatar_eyelashes_1.llm",))
        with self.assertRaises(RiggingError):
            build_viewer_reference_assembly_preview(2, mesh_names=())

    def test_assembled_surfaces_share_one_camera_and_keep_mesh_faces_separate(self):
        assembly = build_viewer_reference_assembly_preview(
            0, mesh_names=("avatar_head.llm", "avatar_hair.llm"), eye_sides=(),
        )
        frame = project_reference_surfaces(
            tuple((part.positions, part.faces, color) for part, color in zip(
                assembly.parts, ((104, 164, 204), (224, 170, 76)),
            )),
            ViewportState(str(uuid.uuid4()), "front", "orthographic"), 640, 480,
        )
        self.assertEqual(sum(len(part.faces) for part in assembly.parts), len(frame.faces))
        self.assertGreater(len({face.color for face in frame.faces}), 1)

    def test_pinned_eye_attachment_transforms_and_exact_side_morphs(self):
        transforms = pinned_viewer_eye_attachment_transforms()
        for value, expected in zip(transforms["left"], (0.073, 0.036, 1.762)):
            self.assertAlmostEqual(expected, value, places=12)
        for value, expected in zip(transforms["right"], (0.073, -0.036, 1.762)):
            self.assertAlmostEqual(expected, value, places=12)
        eye_mesh = pinned_viewer_mesh("avatar_eye.llm")
        self.assertFalse(eye_mesh.has_weights)
        self.assertEqual((0.0, 0.0, 0.0), eye_mesh.transform.position)
        self.assertEqual((0.0, 0.0, 0.0), eye_mesh.transform.rotation)
        self.assertEqual((1.0, 1.0, 1.0), eye_mesh.transform.scale)

        neutral = build_viewer_reference_assembly_preview(
            0, mesh_names=("avatar_head.llm",), morph_targets=(),
        )
        left = next(part for part in neutral.parts if part.instance_name == "eye_left")
        right = next(part for part in neutral.parts if part.instance_name == "eye_right")
        source = eye_mesh.positions[0]
        self.assertEqual(tuple(source[i] + transforms["left"][i] for i in range(3)), left.positions[0])
        self.assertEqual(tuple(source[i] + transforms["right"][i] for i in range(3)), right.positions[0])

        for left_id, right_id in (("679", "680"), ("687", "688")):
            morphed = build_viewer_reference_assembly_preview(
                0, mesh_names=("avatar_head.llm",), morph_targets=((left_id, 0.1),),
            )
            morphed_left = next(part for part in morphed.parts if part.instance_name == "eye_left")
            morphed_right = next(part for part in morphed.parts if part.instance_name == "eye_right")
            self.assertTrue(morphed_left.morph_parameters)
            self.assertFalse(morphed_right.morph_parameters)
            self.assertNotEqual(left.positions, morphed_left.positions)
            self.assertEqual(right.positions, morphed_right.positions)
            right_morphed = build_viewer_reference_assembly_preview(
                0, mesh_names=("avatar_head.llm",), morph_targets=((right_id, 0.1),),
            )
            self.assertFalse(next(part for part in right_morphed.parts
                                  if part.instance_name == "eye_left").morph_parameters)
            self.assertTrue(next(part for part in right_morphed.parts
                                 if part.instance_name == "eye_right").morph_parameters)

        driven = build_viewer_reference_assembly_preview(
            0, mesh_names=("avatar_head.llm",),
            driver_generated_weights={"679": 0.05, "680": -0.05},
        )
        driven_left = next(part for part in driven.parts if part.instance_name == "eye_left")
        driven_right = next(part for part in driven.parts if part.instance_name == "eye_right")
        self.assertEqual(("679", "Eyeball_Size", 0.05), driven_left.driver_morph_parameters[0])
        self.assertEqual(("680", "Eyeball_Size", -0.05), driven_right.driver_morph_parameters[0])
        manual_wins = build_viewer_reference_assembly_preview(
            0, mesh_names=("avatar_head.llm",), morph_targets=(("687", 0.1),),
            driver_generated_weights={"679": -0.1, "680": 0.05},
        )
        manual_left = next(part for part in manual_wins.parts if part.instance_name == "eye_left")
        manual_right = next(part for part in manual_wins.parts if part.instance_name == "eye_right")
        self.assertEqual(("687", "Eyeball_Size", 0.1), manual_left.morph_parameters[0])
        self.assertFalse(manual_left.driver_morph_parameters)
        self.assertEqual(("680", "Eyeball_Size", 0.05), manual_right.driver_morph_parameters[0])
        ambiguous = build_viewer_reference_assembly_preview(
            0, mesh_names=("avatar_head.llm",),
            driver_generated_weights={"679": 0.05, "687": 0.1},
        )
        ambiguous_left = next(part for part in ambiguous.parts if part.instance_name == "eye_left")
        self.assertFalse(ambiguous_left.morph_parameters)
        self.assertEqual({"679", "687"}, set(ambiguous_left.driver_excluded_parameters))

        self.assertTrue(all(part.instance_name is None for part in
                            build_viewer_reference_assembly_preview(
                                1, mesh_names=("avatar_head_1.llm",),
                            ).parts))
        with self.assertRaises(RiggingError):
            build_viewer_reference_assembly_preview(1, eye_sides=("left",))

    def test_pinned_drivers_resolve_only_unique_mesh_payloads_and_manual_wins(self):
        _effective, report = evaluate_parameter_drivers({"1": 1.0}, "female")
        self.assertEqual(1.0, report["generated"]["20001"])
        self.assertEqual(("20001",), tuple(
            parameter_id for parameter_id, _weight in resolve_viewer_driver_morph_targets(
                "avatar_head.llm", report["generated"], (("872", 0.25),),
            )
        ))
        self.assertEqual((), resolve_viewer_driver_morph_targets(
            "avatar_head.llm", {"20001": 1.0}, (("20001", 0.25),),
        ))  # the manually selected payload owns its weight
        self.assertEqual((), resolve_viewer_driver_morph_targets(
            "avatar_head.llm", {"55": 0.5, "658": 0.7},
        ))  # two parameter IDs alias the same head payload
        self.assertEqual((), resolve_viewer_driver_morph_targets(
            "avatar_eye.llm", {"20001": 0.5},
        ))  # no exact payload on this selected mesh

    def test_pinned_driver_sex_gate_and_evaluator_clamping(self):
        _female, female_report = evaluate_parameter_drivers({"105": 1.0}, "female")
        _male, male_report = evaluate_parameter_drivers({"105": 1.0}, "male")
        self.assertIn("626", female_report["generated"])
        self.assertNotIn("626", male_report["generated"])
        resolved = resolve_viewer_driver_morph_targets(
            "avatar_upper_body.llm", female_report["generated"],
        )
        self.assertIn(("626", 1.0), resolved)
        female_sources = pinned_viewer_driver_source_options("avatar_upper_body.llm", "female")
        male_sources = pinned_viewer_driver_source_options("avatar_upper_body.llm", "male")
        female_chest = next(item for item in female_sources if item.parameter_id == "105")
        self.assertEqual((0.0, 1.0, 0.5),
                         (female_chest.minimum, female_chest.maximum, female_chest.default))
        self.assertNotIn("105", {item.parameter_id for item in male_sources})
        self.assertEqual((), pinned_viewer_driver_source_options("avatar_eye.llm", "female"))
        # The pinned evaluator clamps an out-of-range source to the edge endpoint.
        edge = {"source": "900001", "target": "20001", "source_min": 0.0,
                "source_max": 1.0, "min1": 0.0, "max1": 0.5,
                "max2": 1.0, "min2": 1.0}
        _effective, report = evaluate_parameter_drivers(
            {"900001": 2.0}, "female", [edge],
        )
        self.assertEqual(2.0, report["generated"]["20001"])

    def test_pinned_driver_evaluator_chains_into_exact_reference_payload(self):
        edges = [
            {"source": "1", "target": "2", "source_min": 0.0, "source_max": 1.0,
             "min1": 0.0, "max1": 1.0, "max2": 1.0, "min2": 1.0},
            {"source": "2", "target": "20001", "source_min": 0.0, "source_max": 1.0,
             "min1": 0.0, "max1": 1.0, "max2": 1.0, "min2": 1.0},
        ]
        _effective, report = evaluate_parameter_drivers({"1": 0.75}, "female", edges)
        self.assertIn("2", report["generated"])
        self.assertIn("20001", report["generated"])
        driver_targets = resolve_viewer_driver_morph_targets(
            "avatar_head.llm", report["generated"], (("872", 0.2),),
        )
        preview = build_viewer_reference_preview(
            "872", 0.2, morph_targets=(("872", 0.2),),
            driver_morph_targets=driver_targets,
        )
        self.assertEqual(("20001",), tuple(
            parameter_id for parameter_id, _name, _weight in preview.driver_morph_parameters
        ))
        self.assertEqual(("872", "20001"), tuple(
            parameter_id for parameter_id, _name, _weight in preview.morph_parameters
        ))

    def test_multiple_pinned_sources_compose_and_shared_outputs_fail_closed(self):
        _effective, report = evaluate_parameter_drivers(
            {"1": 1.0, "31": 1.0}, "female",
        )
        targets = resolve_viewer_driver_morph_targets("avatar_head.llm", report["generated"])
        self.assertEqual(("20001", "872"), tuple(parameter_id for parameter_id, _ in targets))
        preview = build_viewer_reference_preview(
            "20001", 0.0, morph_targets=(), driver_morph_targets=targets,
        )
        self.assertEqual(("20001", "872"), tuple(
            parameter_id for parameter_id, _name, _weight in preview.driver_morph_parameters
        ))
        self.assertEqual(1.0, preview.driver_morph_parameters[0][2])
        self.assertEqual(0.5, preview.driver_morph_parameters[1][2])

        shared_edges = [
            {"source": source, "target": "20001", "source_min": 0.0, "source_max": 1.0,
             "min1": 0.0, "max1": 1.0, "max2": 1.0, "min2": 1.0}
            for source in ("1", "2")
        ]
        _effective, conflicting = evaluate_parameter_drivers(
            {"1": 0.5, "2": 0.75}, "female", shared_edges,
        )
        self.assertNotIn("20001", conflicting["generated"])
        self.assertIn("20001", conflicting["unsupported_targets"])
        sex_disjoint_edges = [
            {"source": source, "target": "20001", "source_min": 0.0, "source_max": 1.0,
             "min1": 0.0, "max1": 1.0, "max2": 1.0, "min2": 1.0,
             "source_sex": source_sex}
            for source, source_sex in (("1", "female"), ("2", "male"))
        ]
        _effective, sex_disjoint = evaluate_parameter_drivers(
            {"1": 0.5, "2": 0.75}, "female", sex_disjoint_edges,
        )
        self.assertIn("20001", sex_disjoint["generated"])
        self.assertNotIn("20001", sex_disjoint["unsupported_targets"])
        chained_shared_edges = [
            {"source": "1", "target": "2", "source_min": 0.0, "source_max": 1.0,
             "min1": 0.0, "max1": 1.0, "max2": 1.0, "min2": 1.0},
            {"source": "3", "target": "20001", "source_min": 0.0, "source_max": 1.0,
             "min1": 0.0, "max1": 1.0, "max2": 1.0, "min2": 1.0},
            {"source": "2", "target": "20001", "source_min": 0.0, "source_max": 1.0,
             "min1": 0.0, "max1": 1.0, "max2": 1.0, "min2": 1.0},
        ]
        effective, chained_shared = evaluate_parameter_drivers(
            {"1": 0.5, "3": 0.5}, "female", chained_shared_edges,
        )
        self.assertNotIn("20001", chained_shared["generated"])
        self.assertNotIn("20001", effective)
        self.assertIn("20001", chained_shared["unsupported_targets"])

    @staticmethod
    def _minimal_llm(*, flags=(1, 1), transform=(0.0, 9.0, 0.0, 0.0, 0.0, 0.0, 0, 1.0, 1.0, 1.0),
                     weights=(1.0,), joint_names=("mHead",)):
        from nexus_studio.viewer_morphs import HEADER

        data = bytearray(HEADER.ljust(24, b"\0"))
        data.extend(bytes(flags))
        data.extend(struct.pack("<3f3fB3f", *transform))
        data.extend(struct.pack("<H", 1))
        data.extend(struct.pack("<3f", 0.0, 0.0, 0.0))
        data.extend(struct.pack("<3f", 0.0, 0.0, 1.0))
        data.extend(struct.pack("<3f", 1.0, 0.0, 0.0))
        data.extend(struct.pack("<2f", 0.0, 0.0))
        if flags[1]:
            data.extend(struct.pack("<2f", 0.25, 0.75))
        if flags[0]:
            for weight in weights:
                data.extend(struct.pack("<f", weight))
        data.extend(struct.pack("<H", 0))  # faces
        if flags[0]:
            data.extend(struct.pack("<H", len(joint_names)))
            for name in joint_names:
                raw_name = name if isinstance(name, bytes) else name.encode("ascii")
                data.extend(raw_name.ljust(64, b"\0"))
        data.extend(b"End Morphs".ljust(64, b"\0"))
        return bytes(data)

    @staticmethod
    def _viewer_source_single_morph_reference(mesh, morph, weight):
        """Translate pinned LLPolyMorphTarget::apply from a neutral base.

        Viewer stores scaled normals from initializeForMorph(), adds the
        softened sparse normal delta, then normalizes only touched vertices.
        This is a source-level expectation, not output captured from a running
        Viewer binary.
        """
        positions = [list(value) for value in mesh.positions]
        normals = [list(value) for value in mesh.normals]
        uvs = [list(value) for value in mesh.uvs]
        for index, dp, dn, duv in zip(
            morph.vertex_indices,
            morph.position_deltas,
            morph.normal_deltas,
            morph.uv_deltas,
        ):
            for axis in range(3):
                positions[index][axis] = positions[index][axis] + dp[axis] * weight
                normals[index][axis] = normals[index][axis] + dn[axis] * weight * 0.65
            normal_length = sum(value * value for value in normals[index]) ** 0.5
            normals[index] = [value / normal_length for value in normals[index]]
            for axis in range(2):
                uvs[index][axis] = uvs[index][axis] + duv[axis] * weight
        return positions, normals, uvs

    def test_single_morph_math_matches_pinned_viewer_source_formula(self):
        # One exact selector target per standard mesh, plus Pop_Eye's two
        # distinct mesh-specific ID 664 ranges, all at partial weights.
        cases = []
        for mesh_option in pinned_viewer_reference_meshes():
            option = pinned_viewer_morph_options(mesh_option.file_name)[0]
            weight = option.minimum + (option.maximum - option.minimum) * 0.37
            cases.append((mesh_option.file_name, option.parameter_id, weight))
        cases.extend((
            ("avatar_head.llm", "664", -0.338),
            ("avatar_eyelashes.llm", "664", -0.52),
        ))

        for mesh_name, parameter_id, weight in cases:
            with self.subTest(mesh=mesh_name, parameter_id=parameter_id, weight=weight):
                mesh = pinned_viewer_mesh(mesh_name)
                option = next(
                    item for item in pinned_viewer_morph_options(mesh_name)
                    if item.parameter_id == parameter_id
                )
                self.assertGreater(weight, option.minimum)
                self.assertLess(weight, option.maximum)
                morph = next(item for item in mesh.morphs if item.name == option.name)
                source_positions, source_normals, source_uvs = (
                    self._viewer_source_single_morph_reference(mesh, morph, weight)
                )

                original_positions = mesh.positions
                original_normals = mesh.normals
                original_uvs = mesh.uvs
                positions, normals, uvs = apply_viewer_morph(mesh, option.name, weight)
                self.assertIs(original_positions, mesh.positions)
                self.assertIs(original_normals, mesh.normals)
                self.assertIs(original_uvs, mesh.uvs)

                max_position_error = max(
                    abs(actual[axis] - expected[axis])
                    for actual, expected in zip(positions, source_positions)
                    for axis in range(3)
                )
                max_normal_error = max(
                    abs(actual[axis] - expected[axis])
                    for actual, expected in zip(normals, source_normals)
                    for axis in range(3)
                )
                max_uv_error = max(
                    abs(actual[axis] - expected[axis])
                    for actual, expected in zip(uvs, source_uvs)
                    for axis in range(2)
                )
                self.assertLessEqual(max_position_error, 1e-7)
                self.assertLessEqual(max_normal_error, 1e-7)
                self.assertLessEqual(max_uv_error, 1e-7)

    def test_multiple_morphs_accumulate_position_normal_and_uv_deltas_on_copies(self):
        mesh = pinned_viewer_mesh("avatar_head.llm")
        options = {option.parameter_id: option
                   for option in pinned_viewer_morph_options("avatar_head.llm")}
        targets = (("872", 0.31), ("20001", 0.47))
        morphs = [(
            options[parameter_id],
            next(item for item in mesh.morphs
                 if item.name == options[parameter_id].name),
            weight,
        ) for parameter_id, weight in targets]
        self.assertTrue(set(morphs[0][1].vertex_indices).intersection(morphs[1][1].vertex_indices))

        expected_positions = [list(value) for value in mesh.positions]
        expected_scaled_normals = [list(value) for value in mesh.normals]
        expected_uvs = [list(value) for value in mesh.uvs]
        touched = set()
        for _option, morph, weight in morphs:
            for index, dp, dn, duv in zip(
                morph.vertex_indices, morph.position_deltas,
                morph.normal_deltas, morph.uv_deltas,
            ):
                for axis in range(3):
                    expected_positions[index][axis] += dp[axis] * weight
                    expected_scaled_normals[index][axis] += dn[axis] * weight * 0.65
                for axis in range(2):
                    expected_uvs[index][axis] += duv[axis] * weight
                touched.add(index)
        expected_normals = [tuple(value) for value in mesh.normals]
        for index in touched:
            normal = expected_scaled_normals[index]
            length = math.sqrt(sum(component * component for component in normal))
            expected_normals[index] = tuple(component / length for component in normal)

        source_arrays = (mesh.positions, mesh.normals, mesh.uvs)
        positions, normals, uvs = apply_viewer_morphs(
            mesh, tuple((option.name, weight) for option, _morph, weight in morphs),
        )
        self.assertEqual(tuple(tuple(value) for value in expected_positions), positions)
        self.assertEqual(tuple(expected_normals), normals)
        self.assertEqual(tuple(tuple(value) for value in expected_uvs), uvs)
        self.assertEqual(source_arrays, (mesh.positions, mesh.normals, mesh.uvs))
        zero_weight = apply_viewer_morphs(mesh, (("Big_Brow", 0.0),))
        self.assertEqual(source_arrays, zero_weight)

    def test_preview_multiple_target_weights_and_unsupported_targets_fail_closed(self):
        first = build_viewer_reference_preview(
            "872", 0.31, mesh_name="avatar_head.llm",
            morph_targets=(("872", 0.31), ("20001", 0.47)),
        )
        changed = build_viewer_reference_preview(
            "872", 0.31, mesh_name="avatar_head.llm",
            morph_targets=(("872", 0.31), ("20001", 0.73)),
        )
        self.assertEqual((("872", "Arced_Eyebrows", 0.31),
                          ("20001", "Big_Brow", 0.47)), first.morph_parameters)
        self.assertNotEqual(first.positions, changed.positions)
        for invalid_targets in (
            (("872", 0.31), ("872", 0.4)),
            (("400", 0.31),),  # pinned mask-dependent target is excluded
            (("not-a-pinned-id", 0.2),),
            (("20001", 100.0),),
            (("55", 0.3), ("658", 0.4)),  # two IDs alias one payload name
        ):
            with self.subTest(targets=invalid_targets), self.assertRaises(RiggingError):
                build_viewer_reference_preview(
                    "20001", 0.0, mesh_name="avatar_head.llm",
                    morph_targets=invalid_targets,
                )

    def test_pinned_head_big_brow_sparse_morph_changes_a_copy(self):
        asset = Path(__file__).parents[2] / "nexus_studio" / "data" / "viewer" / "avatar_head.llm"
        raw = asset.read_bytes()
        self.assertEqual(1_665_493, len(raw))
        self.assertEqual(
            "2cee010a3b15cff6e6489d34bed7fe6127167ce82fe98dadce49f6936231939e",
            hashlib.sha256(raw).hexdigest(),
        )
        mesh = parse_viewer_llm(raw)
        self.assertEqual(1132, len(mesh.positions))
        self.assertEqual(1844, len(mesh.faces))
        morph = next(item for item in mesh.morphs if item.name == "Big_Brow")
        self.assertEqual(62, len(morph.vertex_indices))
        self.assertIn("20001", parameter_catalog())
        self.assertTrue(any(item["name"] == "Big_Brow"
                            for item in parameter_catalog()["20001"]))

        index = morph.vertex_indices[0]
        original_positions = mesh.positions
        original_normals = mesh.normals
        original_uvs = mesh.uvs
        positions, normals, uvs = apply_viewer_morph(mesh, "Big_Brow", 0.5)
        self.assertAlmostEqual(
            mesh.positions[index][0] + morph.position_deltas[0][0] * 0.5,
            positions[index][0], places=7,
        )
        self.assertAlmostEqual(
            mesh.uvs[index][0] + morph.uv_deltas[0][0] * 0.5,
            uvs[index][0], places=7,
        )
        self.assertNotEqual(mesh.normals[index], normals[index])
        self.assertAlmostEqual(1.0, sum(value * value for value in normals[index]) ** 0.5, places=7)
        self.assertIs(original_positions, mesh.positions)
        self.assertIs(original_normals, mesh.normals)
        self.assertIs(original_uvs, mesh.uvs)
        self.assertEqual(mesh.positions, pinned_head_mesh().positions)

    def test_pinned_mesh_transform_weights_joint_names_and_provenance_are_preserved(self):
        expected = {
            "avatar_head.llm": ((0.0, 9.0, 0.0), ("mHead", "mNeck"), True),
            "avatar_hair.llm": ((0.0, 9.0, 0.0), ("mHead", "mNeck"), True),
            "avatar_eyelashes.llm": ((0.0, 0.0, 0.0), ("mHead",), True),
            "avatar_upper_body.llm": ((0.0, 9.0, 0.0), (
                "mChest", "mCollarLeft", "mCollarRight", "mElbowLeft", "mElbowRight",
                "mNeck", "mPelvis", "mShoulderLeft", "mShoulderRight", "mTorso",
                "mWristLeft", "mWristRight",
            ), True),
            "avatar_lower_body.llm": ((0.0, 9.0, 0.0), (
                "mAnkleLeft", "mAnkleRight", "mHipLeft", "mHipRight", "mKneeLeft",
                "mKneeRight", "mPelvis",
            ), True),
            "avatar_eye.llm": ((0.0, 0.0, 0.0), (), False),
            "avatar_skirt.llm": ((0.0, 9.0, 0.0), (
                "mHipLeft", "mHipRight", "mKneeLeft", "mKneeRight", "mPelvis", "mTorso",
            ), True),
        }
        catalog = json.loads((Path(__file__).parents[2] / "nexus_studio" / "data" / "viewer"
                              / "reference_mesh_catalog.json").read_text(encoding="utf-8"))
        hashes = {record["file_name"]: record["sha256"] for record in catalog["meshes"]}
        for file_name, (expected_position, joint_names, has_weights) in expected.items():
            with self.subTest(mesh=file_name):
                mesh = pinned_viewer_mesh(file_name)
                self.assertEqual(hashes[file_name], mesh.source_sha256)
                self.assertEqual(expected_position, mesh.transform.position)
                self.assertEqual((0.0, 0.0, 0.0), mesh.transform.rotation)
                self.assertEqual(0, mesh.transform.stored_rotation_order)
                self.assertEqual((1.0, 1.0, 1.0), mesh.transform.scale)
                self.assertEqual(has_weights, mesh.has_weights)
                self.assertEqual(joint_names, mesh.joint_names)
                self.assertEqual(len(mesh.positions) if has_weights else 0,
                                 len(mesh.vertex_weights))
                self.assertEqual((), mesh.detail_uvs)
                self.assertFalse(mesh.has_detail_uvs)
                self.assertTrue(all(math.isfinite(weight) for weight in mesh.vertex_weights))

    def test_llm_parser_bounds_flags_and_malformed_stored_fields(self):
        from nexus_studio.viewer_morphs import MAX_JOINT_NAMES

        valid = self._minimal_llm()
        parsed = parse_viewer_llm(valid)
        self.assertEqual((0.0, 9.0, 0.0), parsed.transform.position)
        self.assertEqual((1.0,), parsed.vertex_weights)
        self.assertEqual(("mHead",), parsed.joint_names)
        self.assertEqual(((0.25, 0.75),), parsed.detail_uvs)
        self.assertEqual(hashlib.sha256(valid).hexdigest(), parsed.source_sha256)
        stored_order = parse_viewer_llm(self._minimal_llm(
            transform=(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 5, 1.0, 1.0, 1.0),
        ))
        self.assertEqual(5, stored_order.transform.stored_rotation_order)

        with self.assertRaises(RiggingError):
            parse_viewer_llm(self._minimal_llm(flags=(2, 0)))
        with self.assertRaises(RiggingError):
            parse_viewer_llm(self._minimal_llm(flags=(0, 2)))
        with self.assertRaises(RiggingError):
            parse_viewer_llm(self._minimal_llm(transform=(float("inf"), 0, 0, 0, 0, 0, 0, 1, 1, 1)))
        with self.assertRaises(RiggingError):
            parse_viewer_llm(self._minimal_llm(transform=(0, 0, 0, float("nan"), 0, 0, 0, 1, 1, 1)))
        with self.assertRaises(RiggingError):
            parse_viewer_llm(self._minimal_llm(transform=(0, 0, 0, 0, 0, 0, 0, 1, float("inf"), 1)))
        with self.assertRaises(RiggingError):
            parse_viewer_llm(valid[:48])
        with self.assertRaises(RiggingError):
            parse_viewer_llm(self._minimal_llm(weights=(float("nan"),)))
        with self.assertRaises(RiggingError):
            parse_viewer_llm(self._minimal_llm(joint_names=tuple("mHead" for _ in range(MAX_JOINT_NAMES + 1))))
        with self.assertRaises(RiggingError):
            parse_viewer_llm(self._minimal_llm(joint_names=("",)))
        with self.assertRaises(RiggingError):
            parse_viewer_llm(self._minimal_llm(joint_names=(b"mH\xffad",)))
        with self.assertRaises(RiggingError):
            parse_viewer_llm(valid[:-1])

    def test_pinned_lod_parser_preserves_header_transform_and_provenance(self):
        path = Path(__file__).parents[2] / "nexus_studio" / "data" / "viewer" / "avatar_head_3.llm"
        raw = path.read_bytes()
        lod = parse_viewer_lod_llm(
            raw, file_name=path.name, reference_mesh="avatar_head.llm", reference_vertex_count=1132,
        )
        self.assertEqual((0.0, 9.0, 0.0), lod.transform.position)
        self.assertEqual((0.0, 0.0, 0.0), lod.transform.rotation)
        self.assertEqual(0, lod.transform.stored_rotation_order)
        self.assertEqual((1.0, 1.0, 1.0), lod.transform.scale)
        self.assertTrue(lod.has_weights)
        self.assertFalse(lod.has_detail_uvs)
        self.assertEqual("877049a7ddaabce74e5bed4414aa13085c71c06b13502374bb90e520be72d1cd",
                         lod.source_sha256)

    def test_morph_application_rejects_unknown_target_and_nonfinite_weight(self):
        mesh = pinned_head_mesh()
        with self.assertRaises(RiggingError):
            apply_viewer_morph(mesh, "unknown", 0.5)
        with self.assertRaises(RiggingError):
            apply_viewer_morph(mesh, "Big_Brow", float("nan"))

    def test_reference_preview_projects_without_a_scene_object(self):
        scene = Scene()
        scene.add_box("Unrelated project object", (1.0, 1.0, 1.0))
        scene_before = scene.to_dict()
        preview = build_big_brow_reference_preview(0.5)
        frame = project_reference_surface(
            preview.positions, preview.faces,
            ViewportState(str(uuid.uuid4()), "front", "orthographic",
                          target=(0.0, 0.0, 1.75), distance=3.0),
            800, 600,
        )
        self.assertEqual("Big_Brow", preview.parameter_name)
        self.assertEqual("20001", preview.parameter_id)
        self.assertEqual(1844, len(preview.faces))
        self.assertGreater(len(frame.faces), 0)
        self.assertTrue(any(channel < 255 for channel in frame.faces[0].color))
        self.assertEqual(scene_before, scene.to_dict())
        self.assertEqual("Unrelated project object", next(iter(scene.objects.values())).name)

    def test_reference_options_require_exact_payload_and_unambiguous_catalog_ranges(self):
        mesh = pinned_head_mesh()
        payloads = {morph.name: morph for morph in mesh.morphs}
        options = pinned_head_morph_options()
        by_id = {option.parameter_id: option for option in options}
        self.assertEqual(94, len(options))
        self.assertEqual("Big_Brow", by_id["20001"].name)
        self.assertEqual("Pop_Eye", by_id["664"].name)
        self.assertEqual(-1.3, by_id["664"].minimum)
        self.assertEqual(1.3, by_id["664"].maximum)
        self.assertIn("Attached_Earlobes", payloads)
        self.assertEqual("Attached_Earlobes", by_id["22"].name)
        self.assertNotIn("Blink_Both", {option.name for option in options})
        self.assertNotIn("Wide_Lips", {option.name for option in options})
        self.assertNotIn("Displace_Hair_Facial", {option.name for option in options})
        self.assertTrue(all(option.name in payloads for option in options))

    def test_reference_preview_maps_selected_id_to_payload_and_weight(self):
        mesh = pinned_head_mesh()
        morph = next(item for item in mesh.morphs if item.name == "Attached_Earlobes")
        preview = build_viewer_reference_preview("22", 0.5)
        index = morph.vertex_indices[0]
        expected = mesh.positions[index][0] + morph.position_deltas[0][0] * 0.5
        self.assertEqual("Attached_Earlobes", preview.parameter_name)
        self.assertEqual("22", preview.parameter_id)
        self.assertAlmostEqual(expected, preview.positions[index][0], places=7)
        with self.assertRaises(RiggingError):
            build_viewer_reference_preview("22", 1.5)
        with self.assertRaises(RiggingError):
            build_viewer_reference_preview("400", 0.5)  # mask-dependent target is not selectable

    def test_all_standard_reference_meshes_are_hash_verified_and_map_exact_payloads(self):
        data_dir = Path(__file__).parents[2] / "nexus_studio" / "data" / "viewer"
        catalog = json.loads((data_dir / "reference_mesh_catalog.json").read_text(encoding="utf-8"))
        self.assertEqual(
            "ace7a7aebac5bee593d2ec2f5a487404cf53859e54537d00e53173c8fa1ee2cd",
            catalog["avatar_lad_sha256"],
        )
        expected_masked = {
            "Displace_Hair_Facial", "Displace_Loose_Upperbody", "Shirtsleeve_flair",
            "Displace_Loose_Lowerbody", "Leg_Longcuffs", "Leg_Pantflair", "Low_Crotch",
        }
        self.assertEqual(expected_masked, set(catalog["masked_morphs"]))
        expected_hashes = {
            "avatar_head.llm": "2cee010a3b15cff6e6489d34bed7fe6127167ce82fe98dadce49f6936231939e",
            "avatar_hair.llm": "656f945bd2a53beecefe6123db2ce68f0e8cabadd39c9f4d9d8a98a163334c3d",
            "avatar_eyelashes.llm": "74ffea80b75254eeffc997517b6d683656692d08aa71e32a77b15e840bf2143b",
            "avatar_upper_body.llm": "6a6e6598783e08cd68b34418fd8b9c9c24cab7d8e2383524ac3445f6df1e0df4",
            "avatar_lower_body.llm": "836a2c65c5b3516f7323a27abfde26f2e7e55162fe12caeb72d8d83bf724dd72",
            "avatar_eye.llm": "58b30161e822a245bad3fd9089b231da150b073f041b79b3e9d079e8ccbe2618",
            "avatar_skirt.llm": "55ed21d4e45500ba1d350693492b95f824c578dbab90bbef16d8932bffc0b01b",
        }
        mesh_options = pinned_viewer_reference_meshes()
        expected_names = (
            "avatar_head.llm", "avatar_hair.llm", "avatar_eyelashes.llm",
            "avatar_upper_body.llm", "avatar_lower_body.llm", "avatar_eye.llm", "avatar_skirt.llm",
        )
        self.assertEqual(expected_names, tuple(item.file_name for item in mesh_options))
        expected_counts = {
            "avatar_head.llm": 94,
            "avatar_hair.llm": 47,
            "avatar_eyelashes.llm": 33,
            "avatar_upper_body.llm": 27,
            "avatar_lower_body.llm": 19,
            "avatar_eye.llm": 4,
            "avatar_skirt.llm": 12,
        }
        expected_name_counts = {
            "avatar_head.llm": 92,
            "avatar_hair.llm": 47,
            "avatar_eyelashes.llm": 33,
            "avatar_upper_body.llm": 26,
            "avatar_lower_body.llm": 19,
            "avatar_eye.llm": 1,
            "avatar_skirt.llm": 12,
        }
        for item in mesh_options:
            self.assertEqual(expected_hashes[item.file_name],
                             hashlib.sha256((data_dir / item.file_name).read_bytes()).hexdigest())
            mesh = pinned_viewer_mesh(item.file_name)
            options = pinned_viewer_morph_options(item.file_name)
            payload_names = {morph.name for morph in mesh.morphs}
            self.assertEqual(expected_counts[item.file_name], len(options))
            self.assertEqual(expected_name_counts[item.file_name],
                             len({option.name for option in options}))
            self.assertTrue(all(option.name in payload_names for option in options))
            self.assertFalse(expected_masked & {option.name for option in options})

        head_pop_eye = next(item for item in pinned_viewer_morph_options("avatar_head.llm")
                            if item.parameter_id == "664")
        eyelash_pop_eye = next(item for item in pinned_viewer_morph_options("avatar_eyelashes.llm")
                               if item.parameter_id == "664")
        self.assertEqual((-1.3, 1.3), (head_pop_eye.minimum, head_pop_eye.maximum))
        self.assertEqual((-2.0, 2.0), (eyelash_pop_eye.minimum, eyelash_pop_eye.maximum))

    def test_reference_preview_builds_a_separate_standard_mesh_target(self):
        mesh = pinned_viewer_mesh("avatar_hair.llm")
        morph = next(item for item in mesh.morphs if item.name == "Hair_Volume")
        preview = build_viewer_reference_preview("180", 0.5, mesh_name="avatar_hair.llm")
        index = morph.vertex_indices[0]
        expected = mesh.positions[index][0] + morph.position_deltas[0][0] * 0.5
        self.assertEqual("avatar_hair.llm", preview.mesh_name)
        self.assertEqual("Hair_Volume", preview.parameter_name)
        self.assertAlmostEqual(expected, preview.positions[index][0], places=7)
        with self.assertRaises(RiggingError):
            build_viewer_reference_preview("22", 0.5, mesh_name="avatar_hair.llm")

    def test_pinned_lod1_assets_have_explicit_base_mappings_and_exact_hashes(self):
        data_dir = Path(__file__).parents[2] / "nexus_studio" / "data" / "viewer"
        expected = {
            "avatar_head_1.llm": (
                "avatar_head.llm", 1290, 7875,
                "2dd607f388b4b39698c8dfb7e2c269cbfadd059075ca81ac1547f5d3d5f92955",
            ),
            "avatar_hair_1.llm": (
                "avatar_hair.llm", 816, 5031,
                "dd2d764f2e1ba0217530e3ae2c5bb5e48ca891e0439463b8bc919dfbd2c3924b",
            ),
            "avatar_lower_body_1.llm": (
                "avatar_lower_body.llm", 1158, 7083,
                "e2387b3f7d62f91c93ea882e9305e49f30aac1faf86bf8a8db296ac030bff7e6",
            ),
            "avatar_skirt_1.llm": (
                "avatar_skirt.llm", 294, 1899,
                "65750cfb86580d7ef52e1dc24fd546b55da211f4ddb658c98c50330f9fdf3f90",
            ),
            "avatar_upper_body_1.llm": (
                "avatar_upper_body.llm", 2582, 15627,
                "66ae869e8365c9e546905a5b30853ffad153f3531d3e6b9f320889f6ffd5f496",
            ),
        }
        lod_options = pinned_viewer_reference_lod_meshes()
        self.assertEqual(set(expected), {item.file_name for item in lod_options})
        for item in lod_options:
            reference_name, face_count, size, digest = expected[item.file_name]
            raw = (data_dir / item.file_name).read_bytes()
            parsed = pinned_viewer_lod_mesh(item.file_name)
            self.assertEqual(size, len(raw))
            self.assertEqual(digest, hashlib.sha256(raw).hexdigest())
            self.assertEqual(reference_name, parsed.reference_mesh)
            self.assertEqual(face_count, len(parsed.faces))
            self.assertEqual(face_count, item.faces)
            self.assertEqual(len(pinned_viewer_mesh(reference_name).positions), item.vertices)
            lod_ids = {option.parameter_id for option in pinned_viewer_morph_options(item.file_name)}
            base_ids = {option.parameter_id for option in pinned_viewer_morph_options(reference_name)}
            self.assertEqual(base_ids, lod_ids)
        self.assertNotIn("avatar_eye_1.llm", {item.file_name for item in lod_options})
        self.assertNotIn("avatar_eyelashes_1.llm", {item.file_name for item in lod_options})
        eye_lod = json.loads((data_dir / "reference_mesh_catalog.json").read_text(encoding="utf-8"))
        self.assertIn("avatar_eye_1.llm", eye_lod["unsupported_lod_meshes"])
        self.assertIn("avatar_eyelashes_1.llm", eye_lod["unsupported_lod_meshes"])

    def test_lod_parser_rejects_faces_outside_explicit_reference(self):
        raw = (Path(__file__).parents[2] / "nexus_studio" / "data" / "viewer" / "avatar_head_1.llm").read_bytes()
        with self.assertRaises(RiggingError):
            parse_viewer_lod_llm(
                raw, file_name="avatar_head_1.llm", reference_mesh="avatar_head.llm",
                reference_vertex_count=100,
            )

    def test_lod1_morph_preview_uses_only_its_explicit_reference_and_own_faces(self):
        for lod_option in pinned_viewer_reference_lod_meshes():
            with self.subTest(lod=lod_option.file_name):
                morph_option = pinned_viewer_morph_options(lod_option.file_name)[0]
                weight = morph_option.minimum + (morph_option.maximum - morph_option.minimum) * 0.37
                lod_preview = build_viewer_reference_preview(
                    morph_option.parameter_id, weight, mesh_name=lod_option.file_name,
                )
                source_preview = build_viewer_reference_preview(
                    morph_option.parameter_id, weight, mesh_name=lod_option.reference_mesh,
                )
                self.assertEqual(lod_option.file_name, lod_preview.mesh_name)
                self.assertEqual(lod_option.faces, len(lod_preview.faces))
                self.assertEqual(source_preview.positions, lod_preview.positions)
                self.assertEqual(pinned_viewer_lod_mesh(lod_option.file_name).faces, lod_preview.faces)

        base = pinned_viewer_mesh("avatar_head.llm")
        base_lod = pinned_viewer_lod_mesh("avatar_head_1.llm")
        base_preview = build_viewer_reference_preview("20001", 0.5, mesh_name="avatar_head.llm")
        lod_preview = build_viewer_reference_preview("20001", 0.5, mesh_name="avatar_head_1.llm")
        self.assertEqual("avatar_head_1.llm", lod_preview.mesh_name)
        self.assertEqual(base_lod.faces, lod_preview.faces)
        self.assertEqual(1290, len(lod_preview.faces))
        self.assertEqual(len(base.positions), len(lod_preview.positions))
        self.assertEqual(base_preview.positions, lod_preview.positions)
        self.assertNotEqual(base.faces, lod_preview.faces)
        with self.assertRaises(RiggingError):
            build_viewer_reference_preview("20001", 0.5, mesh_name="avatar_eye_1.llm")

    def test_pinned_lod2_assets_are_verified_and_morph_through_explicit_references(self):
        data_dir = Path(__file__).parents[2] / "nexus_studio" / "data" / "viewer"
        expected = {
            "avatar_head_2.llm": (
                "avatar_head.llm", 590, 3675,
                "9994e6b26a71deeefb59c808b8f5591faaef66c3d06b4d8c1444ba233074a281",
            ),
            "avatar_hair_2.llm": (
                "avatar_hair.llm", 521, 3261,
                "963a6cf56b4095ab0e26fce2a7af62deb1e2df42d4007f2b0b52c562f36ea036",
            ),
            "avatar_lower_body_2.llm": (
                "avatar_lower_body.llm", 662, 4107,
                "da9491afa47610692b8201daec15752dfb4ca2a6b0eec191ab819e699a393a77",
            ),
            "avatar_skirt_2.llm": (
                "avatar_skirt.llm", 236, 1551,
                "31b543a5ce7d5697717fdb73b742cd02d07ffeb0ade83d6541f0335168d8118e",
            ),
            "avatar_upper_body_2.llm": (
                "avatar_upper_body.llm", 1476, 8991,
                "594a186a8806232ce04f1aba2aefdbd597e02182110d3d923623d6f0d6fde5a2",
            ),
        }
        lod_options = pinned_viewer_reference_lod_meshes(2)
        self.assertEqual(set(expected), {item.file_name for item in lod_options})
        for item in lod_options:
            reference_name, face_count, size, digest = expected[item.file_name]
            raw = (data_dir / item.file_name).read_bytes()
            lod = pinned_viewer_lod_mesh(item.file_name)
            self.assertEqual(size, len(raw))
            self.assertEqual(digest, hashlib.sha256(raw).hexdigest())
            self.assertEqual(reference_name, lod.reference_mesh)
            self.assertEqual(face_count, len(lod.faces))
            self.assertEqual(face_count, item.faces)
            option = pinned_viewer_morph_options(item.file_name)[0]
            weight = option.minimum + (option.maximum - option.minimum) * 0.37
            preview = build_viewer_reference_preview(
                option.parameter_id, weight, mesh_name=item.file_name,
            )
            base_preview = build_viewer_reference_preview(
                option.parameter_id, weight, mesh_name=reference_name,
            )
            self.assertEqual(item.file_name, preview.mesh_name)
            self.assertEqual(lod.faces, preview.faces)
            self.assertEqual(base_preview.positions, preview.positions)
        with self.assertRaises(RiggingError):
            pinned_viewer_lod_mesh("avatar_eye_2.llm")
        with self.assertRaises(RiggingError):
            pinned_viewer_lod_mesh("avatar_eyelashes_2.llm")

    def test_pinned_lod3_assets_are_verified_and_morph_through_explicit_references(self):
        data_dir = Path(__file__).parents[2] / "nexus_studio" / "data" / "viewer"
        expected = {
            "avatar_head_3.llm": (
                "avatar_head.llm", 277, 1797,
                "877049a7ddaabce74e5bed4414aa13085c71c06b13502374bb90e520be72d1cd",
            ),
            "avatar_hair_3.llm": (
                "avatar_hair.llm", 285, 1845,
                "8e8414703f8800129215e01c90b3ab1827b682c8dcc2b29349df5ebc0e231bcf",
            ),
            "avatar_lower_body_3.llm": (
                "avatar_lower_body.llm", 330, 2115,
                "d4283f20871fdea044d0602089e7717d7a481187885c23c5cc6d4eee24852eba",
            ),
            "avatar_skirt_3.llm": (
                "avatar_skirt.llm", 176, 1191,
                "232f11049767ecc3191a0d43075b2d514562669ab724dc8b62355adf544b0069",
            ),
            "avatar_upper_body_3.llm": (
                "avatar_upper_body.llm", 737, 4557,
                "e50e97d1a03928f1e5ebabd2737d25d030885296a48e7aa0fea6055f21ada680",
            ),
        }
        lod_options = pinned_viewer_reference_lod_meshes(3)
        self.assertEqual(set(expected), {item.file_name for item in lod_options})
        self.assertEqual({3}, {item.lod for item in lod_options})
        for item in lod_options:
            reference_name, face_count, size, digest = expected[item.file_name]
            raw = (data_dir / item.file_name).read_bytes()
            lod = pinned_viewer_lod_mesh(item.file_name)
            self.assertEqual(size, len(raw))
            self.assertEqual(digest, hashlib.sha256(raw).hexdigest())
            self.assertEqual(reference_name, lod.reference_mesh)
            self.assertEqual(face_count, len(lod.faces))
            self.assertEqual(face_count, item.faces)
            option = pinned_viewer_morph_options(item.file_name)[0]
            weight = option.minimum + (option.maximum - option.minimum) * 0.37
            preview = build_viewer_reference_preview(
                option.parameter_id, weight, mesh_name=item.file_name,
            )
            base_preview = build_viewer_reference_preview(
                option.parameter_id, weight, mesh_name=reference_name,
            )
            self.assertEqual(item.file_name, preview.mesh_name)
            self.assertEqual(lod.faces, preview.faces)
            self.assertEqual(base_preview.positions, preview.positions)
        with self.assertRaises(RiggingError):
            pinned_viewer_lod_mesh("avatar_eye_3.llm")
        with self.assertRaises(RiggingError):
            pinned_viewer_lod_mesh("avatar_eyelashes_3.llm")
        catalog = json.loads((data_dir / "reference_mesh_catalog.json").read_text(encoding="utf-8"))
        self.assertIn("avatar_eye_3.llm", catalog["unsupported_lod_meshes"])
        self.assertIn("avatar_eyelashes_3.llm", catalog["unsupported_lod_meshes"])


if __name__ == "__main__":
    unittest.main()
