from __future__ import annotations

import dataclasses
import math
import unittest

from nexus_studio.rigging import RiggingError
from nexus_studio.viewer_morphs import build_viewer_reference_preview, pinned_viewer_mesh
from nexus_studio.viewer_skinning import (
    ViewerSkinPaletteEntry,
    apply_viewer_skin_palette,
    build_viewer_neutral_skin_palette,
    skin_pinned_viewer_head_neutral,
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

    def test_neutral_head_skinning_preserves_source_geometry_with_pivot_rounding_bound(self):
        mesh = pinned_viewer_mesh("avatar_head.llm")
        source = mesh.positions
        result = skin_pinned_viewer_head_neutral(mesh, tuple(tuple(v) for v in source))
        self.assertEqual(len(source), len(result))
        max_error = max(abs(source[index][axis] - result[index][axis])
                        for index in range(len(source)) for axis in range(3))
        self.assertLessEqual(max_error, 0.0004)
        self.assertIs(source, mesh.positions)
        with self.assertRaises(RiggingError):
            build_viewer_neutral_skin_palette(pinned_viewer_mesh("avatar_hair.llm"))

    def test_head_skinning_rejects_mismatched_weight_array(self):
        mesh = pinned_viewer_mesh("avatar_head.llm")
        changed = dataclasses.replace(mesh, vertex_weights=mesh.vertex_weights[:-1])
        with self.assertRaises(RiggingError):
            build_viewer_neutral_skin_palette(changed)

    def test_preview_skinning_rejects_other_meshes(self):
        with self.assertRaises(RiggingError):
            build_viewer_reference_preview(
                "180", 0.0, mesh_name="avatar_hair.llm", skin_neutral=True,
            )


if __name__ == "__main__":
    unittest.main()
