# SPDX-License-Identifier: GPL-2.0-or-later
"""Tests for the pinned Viewer head mesh morph data layer."""

from __future__ import annotations

import hashlib
import unittest
from pathlib import Path
import uuid

from nexus_studio.avatar_shape import parameter_catalog
from nexus_studio.rigging import RiggingError
from nexus_studio.scene import Scene
from nexus_studio.viewport import ViewportState
from nexus_studio.viewport_render import project_reference_surface
from nexus_studio.viewer_morphs import (
    apply_viewer_morph, build_big_brow_reference_preview, parse_viewer_llm, pinned_head_mesh,
)


class ViewerMorphTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
