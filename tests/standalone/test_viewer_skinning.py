from __future__ import annotations

import dataclasses
import math
import unittest

from nexus_studio.rigging import RiggingError
from nexus_studio.viewer_morphs import (
    apply_viewer_morph,
    build_viewer_reference_preview,
    pinned_viewer_mesh,
    pinned_viewer_lod_mesh,
    pinned_viewer_morph_options,
    pinned_viewer_reference_lod_meshes,
)
from nexus_studio.viewer_skinning import (
    SKINNED_REFERENCE_MESHES,
    SKINNED_REFERENCE_LOD_MESHES,
    SKINNED_REFERENCE_PREVIEW_MESHES,
    ViewerSkinPaletteEntry,
    apply_viewer_skin_palette,
    build_viewer_neutral_skin_palette,
    skin_pinned_viewer_head_neutral,
    skin_pinned_viewer_neutral,
)


def _identity_entry(name, offset):
    return ViewerSkinPaletteEntry(name, ((1.0, 0.0, 0.0),
                                         (0.0, 1.0, 0.0),
                                         (0.0, 0.0, 1.0)), offset)


class ViewerSkinningTests(unittest.TestCase):
    def test_head_palette_uses_pinned_hierarchy_and_pivots(self):
        mesh = pinned_viewer_mesh("avatar_head.llm")
        palette = build_viewer_neutral_skin_palette(mesh)
        self.assertEqual(("mChest", "mNeck", "mHead"),
                         tuple(entry.joint_name for entry in palette))
        self.assertEqual(3, len(palette))
        self.assertLess(max(abs(value) for entry in palette for value in entry.translation),
                        0.0004)

    def test_scalar_weight_interpolates_adjacent_palette_transforms(self):
        palette = (_identity_entry("first", (0.0, 0.0, 0.0)),
                   _identity_entry("second", (2.0, 0.0, 0.0)))
        result = apply_viewer_skin_palette(((1.0, 2.0, 3.0),), (0.25,), palette)
        self.assertEqual(((1.5, 2.0, 3.0),), result)

    def test_weight_and_palette_validation_rejects_invalid_inputs(self):
        entry = _identity_entry("joint", (0.0, 0.0, 0.0))
        for weights in ((-0.1,), (math.nan,), (1.0,)):
            with self.subTest(weights=weights), self.assertRaises(RiggingError):
                apply_viewer_skin_palette(((0.0, 0.0, 0.0),), weights, (entry,))
        with self.assertRaises(RiggingError):
            apply_viewer_skin_palette(((0.0, 0.0, 0.0),), (0.0,), ())
        with self.assertRaises(RiggingError):
            apply_viewer_skin_palette(((0.0, 0.0, 0.0),), (0.0,), (entry,) * 16)
        with self.assertRaises(RiggingError):
            apply_viewer_skin_palette(((0.0, 0.0, 0.0),), (0.0,), (object(),))
        invalid_rotation = ViewerSkinPaletteEntry(
            "bad", ((1.0, 0.0), (0.0, 1.0), (0.0, 0.0)), (0.0, 0.0, 0.0),
        )
        with self.assertRaises(RiggingError):
            apply_viewer_skin_palette(((0.0, 0.0, 0.0),), (0.0,), (invalid_rotation,))
        with self.assertRaises(RiggingError):
            apply_viewer_skin_palette(((0.0, 0.0, 0.0),), (1.0,), (entry,))
        with self.assertRaises(RiggingError):
            apply_viewer_skin_palette(((0.0, 0.0, 0.0),), (0.5,), (entry,))
        with self.assertRaises(RiggingError):
            apply_viewer_skin_palette(((0.0, 0.0, 0.0),) * 2, (0.0,), (entry,))

    def test_neutral_head_skinning_preserves_source_geometry_with_pivot_rounding_bound(self):
        mesh = pinned_viewer_mesh("avatar_head.llm")
        source = mesh.positions
        result = skin_pinned_viewer_head_neutral(mesh, tuple(tuple(v) for v in source))
        self.assertEqual(len(source), len(result))
        max_error = max(abs(source[index][axis] - result[index][axis])
                        for index in range(len(source)) for axis in range(3))
        self.assertLessEqual(max_error, 0.0004)
        self.assertIs(source, mesh.positions)

    def test_all_eligible_weighted_lod0_meshes_have_complete_palettes(self):
        expected_palette_sizes = {
            "avatar_head.llm": 3,
            "avatar_hair.llm": 3,
            "avatar_eyelashes.llm": 2,
            "avatar_upper_body.llm": 15,
            "avatar_lower_body.llm": 9,
            "avatar_skirt.llm": 9,
        }
        expected_weight_ranges = {
            "avatar_head.llm": (1.0, 2.0),
            "avatar_hair.llm": (1.0, 2.0),
            "avatar_eyelashes.llm": (1.0, 1.0),
            "avatar_upper_body.llm": (1.0, 14.0),
            "avatar_lower_body.llm": (1.0, 8.0),
            "avatar_skirt.llm": (1.0, 8.0),
        }
        self.assertEqual(set(expected_palette_sizes), set(SKINNED_REFERENCE_MESHES))
        for mesh_name, expected_size in expected_palette_sizes.items():
            with self.subTest(mesh=mesh_name):
                mesh = pinned_viewer_mesh(mesh_name)
                palette = build_viewer_neutral_skin_palette(mesh)
                self.assertEqual(expected_size, len(palette))
                self.assertEqual(len(mesh.positions), len(mesh.vertex_weights))
                self.assertEqual(expected_weight_ranges[mesh_name],
                                 (min(mesh.vertex_weights), max(mesh.vertex_weights)))
                self.assertTrue(mesh.joint_names)
                self.assertTrue(all(entry.joint_name for entry in palette))
                if "mPelvis" in mesh.joint_names:
                    self.assertEqual("mRoot", palette[0].joint_name)
                result = skin_pinned_viewer_neutral(mesh, tuple(tuple(point) for point in mesh.positions))
                self.assertEqual(len(mesh.positions), len(result))
                error = max(abs(result[index][axis] - mesh.positions[index][axis])
                            for index in range(len(result)) for axis in range(3))
                self.assertLessEqual(error, 0.0006)

    def test_all_supported_lods_use_only_their_verified_weighted_base(self):
        expected_lods = tuple(
            option.file_name
            for lod in (1, 2, 3)
            for option in pinned_viewer_reference_lod_meshes(lod)
        )
        self.assertEqual(set(expected_lods), set(SKINNED_REFERENCE_LOD_MESHES))
        self.assertEqual(set(SKINNED_REFERENCE_MESHES + expected_lods),
                         set(SKINNED_REFERENCE_PREVIEW_MESHES))
        for mesh_name in expected_lods:
            with self.subTest(mesh=mesh_name):
                lod = pinned_viewer_lod_mesh(mesh_name)
                self.assertIn(lod.reference_mesh, SKINNED_REFERENCE_MESHES)
                base = pinned_viewer_mesh(lod.reference_mesh)
                self.assertTrue(base.has_weights)
                self.assertEqual(len(base.positions), len(base.vertex_weights))
                option = pinned_viewer_morph_options(mesh_name)[0]
                original_positions = base.positions
                raw = build_viewer_reference_preview(
                    option.parameter_id, option.default, mesh_name=mesh_name,
                )
                skinned = build_viewer_reference_preview(
                    option.parameter_id, option.default, mesh_name=mesh_name,
                    skin_neutral=True,
                )
                self.assertEqual(lod.faces, raw.faces)
                self.assertEqual(raw.faces, skinned.faces)
                self.assertEqual(len(base.positions), len(skinned.positions))
                self.assertEqual("raw", raw.skin_mode)
                self.assertEqual("viewer_neutral_palette", skinned.skin_mode)
                expected_raw = apply_viewer_morph(base, option.name, option.default)[0]
                self.assertEqual(expected_raw, raw.positions)
                expected = skin_pinned_viewer_neutral(base, raw.positions)
                self.assertEqual(expected, skinned.positions)
                self.assertIs(original_positions, base.positions)

    def test_skinning_rejects_unverified_mesh_objects(self):
        mesh = pinned_viewer_mesh("avatar_head.llm")
        changed = dataclasses.replace(mesh, vertex_weights=mesh.vertex_weights[:-1])
        with self.assertRaises(RiggingError):
            build_viewer_neutral_skin_palette(changed)

    def test_preview_skinning_rejects_unweighted_mesh(self):
        hair_option = pinned_viewer_morph_options("avatar_hair.llm")[0]
        self.assertEqual("viewer_neutral_palette", build_viewer_reference_preview(
            hair_option.parameter_id, hair_option.default,
            mesh_name="avatar_hair.llm", skin_neutral=True,
        ).skin_mode)
        eye_option = pinned_viewer_morph_options("avatar_eye.llm")[0]
        with self.assertRaises(RiggingError):
            build_viewer_reference_preview(
                eye_option.parameter_id, eye_option.default,
                mesh_name="avatar_eye.llm", skin_neutral=True,
            )

if __name__ == "__main__":
    unittest.main()
