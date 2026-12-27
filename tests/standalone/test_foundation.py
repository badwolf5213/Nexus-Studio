# SPDX-License-Identifier: GPL-2.0-or-later
"""Local-only tests for Blender-free project/file foundations."""

from __future__ import annotations

import gzip
import base64
import hashlib
import io
import importlib.util
import json
import math
import os
from pathlib import Path
import socket
import struct
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
import zipfile

from nexus_studio import __version__
from nexus_studio.blend_file import BlendFileError, inspect_blend_file
from nexus_studio.blend_io import BlendImportError, _read_blend_node_maps, _rotation_degrees, import_blend
from nexus_studio.auto_recovery import AutoRecoveryStore
from nexus_studio.collada_export import ColladaExportError, export_collada, rigged_collada_preflight
from nexus_studio.avatar_rig import CLASSIC_JOINTS
from nexus_studio.collada_io import ColladaImportError, import_collada
from nexus_studio.gltf_io import GltfImportError, import_gltf
from nexus_studio.gpu_viewport import build_mesh_buffers, build_mesh_geometry, view_projection
from nexus_studio.live_mesh import (
    MAGIC as LIVE_MESH_MAGIC, MAX_FRAME_BYTES as LIVE_MESH_MAX_FRAME_BYTES,
    LiveMeshClient, LiveMeshError, build_snapshot, capture_snapshot_source,
)
from nexus_studio.maya_ascii_io import MayaAsciiImportError, import_maya_ascii
from nexus_studio.project_format import NexusFormatError, load_project, save_project
from nexus_studio.operations import OperationEngine, OperationError, OperationRequest, RecoveryManager
from nexus_studio.preferences import DEFAULTS as PREFERENCE_DEFAULTS, Preferences
from nexus_studio.obj_io import ObjFormatError, export_obj, import_obj
from nexus_studio.scene_project import load_scene_project, save_scene_project
from nexus_studio.source_documents import SourceDocument
from nexus_studio.scene import Material, MeshData, Scene, SceneError
from nexus_studio.text_geometry import _joined, _ring_groups, create_text_mesh
from nexus_studio.stl_io import StlFormatError, export_stl, import_stl
from nexus_studio.three_ds_io import ThreeDSFormatError, import_3ds
from nexus_studio.universal_import import UniversalImportError, import_asset
from nexus_studio.viewport import ViewportError, ViewportLayout
from nexus_studio.viewport_render import (
    ViewportRenderError, pick_edge, pick_face, pick_object, pick_scene, pick_vertex,
    project_scene, projected_components_in_rect, scene_bounds,
)


def _minimal_blend() -> bytes:
    header = b"BLENDER-v405"
    block = struct.Struct("<4sIQII")
    dna = b"SDNA\x00minimal test schema"
    return b"".join((
        header,
        block.pack(b"DNA1", len(dna), 0, 0, 1), dna,
        block.pack(b"OB\x00\x00", 0, 0x1000, 0, 1),
        block.pack(b"ENDB", 0, 0, 0, 0),
    ))


def _minimal_blend_v1() -> bytes:
    header = b"BLENDER17-01v0500"
    block = struct.Struct("<4sIQqq")
    dna = b"SDNA\x00minimal version 1 schema"
    return b"".join((
        header,
        block.pack(b"DNA1", 0, 0, len(dna), 1), dna,
        block.pack(b"OB\x00\x00", 0, 0x1000, 0, 1),
        block.pack(b"ENDB", 0, 0, 0, 0),
    ))


def _mesh_edge_use_counts(mesh: MeshData) -> dict[tuple[int, int], int]:
    counts = {}
    for face in mesh.faces:
        for start, end in zip(face, face[1:] + face[:1]):
            edge = (min(start, end), max(start, end))
            counts[edge] = counts.get(edge, 0) + 1
    return counts


class NexusProjectTests(unittest.TestCase):
    def test_single_file_round_trip_and_asset_integrity(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sample.nexus"
            scene = {
                "schema_version": 1,
                "units": {"system": "METRIC", "meters_per_unit": 1.0},
                "objects": [{"id": "object-1", "name": "Test Mesh", "kind": "mesh"}],
            }
            project = save_project(
                path,
                name="Foundation",
                scene=scene,
                assets={"texture-main": b"test texture bytes"},
                media_types={"texture-main": "image/png"},
            )
            reopened = load_project(path)
            self.assertEqual(project.project_id, reopened.project_id)
            self.assertEqual("Foundation", reopened.name)
            self.assertEqual(scene, reopened.scene)
            self.assertEqual(b"test texture bytes", reopened.read_asset("texture-main"))

    def test_failed_save_does_not_replace_existing_project(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "safe.nexus"
            save_project(path, name="Original", scene={"objects": []})
            original = path.read_bytes()
            with self.assertRaises(NexusFormatError):
                save_project(path, name="Broken", scene={"invalid": float("nan")})
            self.assertEqual(original, path.read_bytes())

    def test_unlisted_archive_data_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "extra.nexus"
            save_project(path, name="Project", scene={"objects": []})
            with zipfile.ZipFile(path, "a") as archive:
                archive.writestr("../outside.txt", b"not allowed")
            with self.assertRaises(NexusFormatError):
                load_project(path)


class SceneModelTests(unittest.TestCase):
    def test_create_tab_mesh_primitives_start_without_uv_maps(self):
        scene = Scene()
        created = [
            scene.add_box("Box", (2, 2, 2)),
            scene.add_plane("Plane", 2, 2),
            scene.add_cylinder("Cylinder", 1, 2),
            scene.add_cylinder("Cone", 1, 2, top_radius=0),
            scene.add_torus("Torus", 1, 0.25),
            scene.add_capsule("Capsule", 0.5, 2),
            scene.add_sphere("Sphere", 1),
            scene.add_line("Line", [(0, 0, 0), (0, 0, 2)]),
            scene.add_cloth_sheet("Cloth", 2, 2, segments=2),
        ]
        for obj in created:
            with self.subTest(object=obj.name):
                obj.mesh.validate()
                self.assertEqual({}, obj.mesh.uv_maps)
                self.assertIsNone(obj.mesh.active_uv_map)

    def test_create_edit_hierarchy_and_serialize_scene(self):
        scene = Scene()
        material = scene.add_material(Material(name="Weathered wood", texture_maps={"diffuse": "wood"}))
        house = scene.add_box("House", (20.0, 25.0, 8.0))
        balcony = scene.add_box("Balcony", (4.0, 2.0, 1.0))
        house.material_id = material.id
        scene.set_parent(balcony.id, house.id)
        scene.move_object(balcony.id, (2.0, 0.0, 4.0))
        scene.move_vertex(house.id, 6, (0.0, 0.0, 0.5))

        reopened = Scene.from_dict(scene.to_dict())
        self.assertEqual(balcony.id, reopened.active_object_id)
        self.assertEqual(house.id, reopened.objects[balcony.id].parent_id)
        self.assertEqual(material.id, reopened.objects[house.id].material_id)
        self.assertEqual(8, len(reopened.objects[house.id].mesh.vertices))
        self.assertEqual(4.5, reopened.objects[house.id].mesh.vertices[6][2])

    def test_assign_face_material_is_persistent_and_undoable(self):
        scene = Scene()
        obj = scene.add_box("Multi-material box", (1, 1, 1))
        first = scene.add_material(Material(name="Stone"))
        second = scene.add_material(Material(name="Wood"))
        engine = OperationEngine(scene)
        engine.execute("assign_material", {
            "object_id": obj.id, "material_id": first.id,
        })
        engine.execute("assign_face_material", {
            "object_id": obj.id, "face_indices": [1, 3], "material_id": second.id,
        })
        self.assertEqual([None, second.id, None, second.id, None, None],
                         scene.objects[obj.id].mesh.face_material_ids)
        reopened = Scene.from_dict(scene.to_dict())
        self.assertEqual(second.id, reopened.objects[obj.id].mesh.face_material_ids[1])
        self.assertTrue(engine.undo())
        self.assertEqual([], scene.objects[obj.id].mesh.face_material_ids)

    def test_non_destructive_modifiers_persist_evaluate_and_undo(self):
        scene = Scene()
        obj = scene.add_box("Mirrored box", (2, 2, 2))
        scene.create_planar_uv_map(obj.id, "UVMap")
        before = scene.to_dict()
        engine = OperationEngine(scene)
        modifier = {
            "id": "f617b853-2da2-44a5-975a-39f27932d079",
            "name": "Mirror",
            "type": "mirror",
            "enabled": True,
            "parameters": {"axis": "X", "merge_distance": 0.0001},
        }
        result = engine.execute("set_object_modifiers", {
            "object_id": obj.id, "modifiers": [modifier],
        })
        self.assertEqual(16, result.details["evaluated_vertices"])
        evaluated = obj.mesh.evaluated(obj.modifiers)
        self.assertEqual(12, len(evaluated.faces))
        self.assertEqual(12, len(evaluated.uv_maps["UVMap"]))
        reopened = Scene.from_dict(scene.to_dict())
        self.assertEqual([modifier], reopened.objects[obj.id].modifiers)
        self.assertTrue(engine.undo())
        self.assertEqual(before, scene.to_dict())

    def test_catmull_clark_modifier_refines_geometry_uvs_and_face_materials(self):
        scene = Scene()
        obj = scene.add_box("Subdivided box", (2.0, 2.0, 2.0))
        scene.create_planar_uv_map(obj.id, "UVMap")
        material = scene.add_material(Material(name="Stone"))
        obj.mesh.face_material_ids = [material.id] * len(obj.mesh.faces)
        original = scene.to_dict()
        engine = OperationEngine(scene)
        modifier = {
            "id": "bd083048-6f50-4d6f-bc04-8f177e7b5a5f",
            "name": "Catmull-Clark", "type": "subdivision", "enabled": True,
            "parameters": {"levels": 1},
        }
        result = engine.execute("set_object_modifiers", {
            "object_id": obj.id, "modifiers": [modifier],
        })
        self.assertEqual(26, result.details["evaluated_vertices"])
        self.assertEqual(24, result.details["evaluated_faces"])
        evaluated = obj.mesh.evaluated(obj.modifiers)
        self.assertEqual(24, len(evaluated.uv_maps["UVMap"]))
        self.assertEqual([material.id] * 24, evaluated.face_material_ids)
        reopened = Scene.from_dict(scene.to_dict())
        self.assertEqual([modifier], reopened.objects[obj.id].modifiers)
        self.assertTrue(engine.undo())
        self.assertEqual(original, scene.to_dict())

    def test_catmull_clark_modifier_rejects_non_manifold_input_and_unsafe_levels(self):
        mesh = MeshData(
            [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1)],
            [(0, 1, 2), (1, 0, 3), (0, 1, 4)],
        )
        with self.assertRaises(SceneError):
            mesh.subdivide_catmull_clark()
        scene = Scene()
        obj = scene.add_box("Subdivision limit", (1, 1, 1))
        with self.assertRaises(OperationError):
            OperationEngine(scene).execute("set_object_modifiers", {
                "object_id": obj.id,
                "modifiers": [{
                    "id": "40c96623-7372-4e87-bb60-8f192a58c39f",
                    "name": "Subdivision", "type": "subdivision", "enabled": True,
                    "parameters": {"levels": 4},
                }],
            })

    def test_exports_use_evaluated_modifier_geometry(self):
        scene = Scene()
        obj = scene.add_box("Export mirror", (2, 2, 2))
        obj.modifiers = [{
            "id": "43c26810-e09d-48a4-85d1-d69731761f71",
            "name": "Mirror",
            "type": "mirror",
            "enabled": True,
            "parameters": {"axis": "X", "merge_distance": 0.0001},
        }]
        with tempfile.TemporaryDirectory() as directory:
            obj_path = Path(directory) / "mirrored.obj"
            export_obj(obj_path, scene)
            self.assertEqual(16, sum(line.startswith("v ") for line in obj_path.read_text().splitlines()))
            stl_path = Path(directory) / "mirrored.stl"
            export_stl(stl_path, scene)
            self.assertEqual(24, struct.unpack("<I", stl_path.read_bytes()[80:84])[0])

    def test_quad_loop_cut_inserts_closed_uv_mapped_geometry_and_undoes(self):
        scene = Scene()
        obj = scene.add_box("Loop cut box", (2, 2, 2))
        scene.create_planar_uv_map(obj.id, "UVMap")
        engine = OperationEngine(scene)
        before = scene.to_dict()
        seed = [list(sorted(obj.mesh.edges)[0])]
        result = engine.execute("loop_cut", {
            "object_id": obj.id, "seed_edges": seed, "factor": 0.5,
        })
        self.assertEqual(12, result.details["vertices"])
        self.assertEqual(10, result.details["faces"])
        self.assertEqual(4, len(result.details["cut_edges"]))
        self.assertEqual(len(obj.mesh.faces), len(obj.mesh.uv_maps["UVMap"]))
        edge_uses = {}
        for face in obj.mesh.faces:
            for a, b in zip(face, face[1:] + face[:1]):
                key = (min(a, b), max(a, b))
                edge_uses[key] = edge_uses.get(key, 0) + 1
        self.assertTrue(all(count == 2 for count in edge_uses.values()))
        self.assertTrue(engine.undo())
        self.assertEqual(before, scene.to_dict())

    def test_knife_cut_splits_polygon_and_interpolates_uv_corners(self):
        scene = Scene()
        obj = scene.add_plane("Knife target", 2, 2)
        scene.create_planar_uv_map(obj.id, "UVMap")
        engine = OperationEngine(scene)
        before = scene.to_dict()
        result = engine.execute("knife_cut_face", {
            "object_id": obj.id, "face_index": 0, "first_edge_index": 0,
            "first_factor": 0.5, "second_edge_index": 2, "second_factor": 0.5,
        })
        self.assertEqual(2, len(obj.mesh.faces))
        self.assertEqual(6, len(obj.mesh.vertices))
        self.assertEqual(1, len(result.details["cut_edges"]))
        self.assertEqual(len(obj.mesh.faces), len(obj.mesh.uv_maps["UVMap"]))
        self.assertEqual({4, 5}, set(result.details["cut_edges"][0]))
        self.assertEqual(6, sum(1 for count in _mesh_edge_use_counts(obj.mesh).values() if count == 1))
        self.assertTrue(engine.undo())
        self.assertEqual(before, scene.to_dict())

    def test_editable_line_is_closed_mesh_without_uvs_until_requested(self):
        scene = Scene()
        engine = OperationEngine(scene)
        result = engine.execute("create_line", {
            "name": "Polyline", "points": [(0, 0, 0), (1, 0, 0), (1, 1, 0)],
            "radius": 0.05, "sides": 8,
        })
        obj = scene.objects[result.created_object_ids[0]]
        self.assertEqual(24, len(obj.mesh.vertices))
        self.assertEqual(18, len(obj.mesh.faces))
        self.assertEqual({}, obj.mesh.uv_maps)
        self.assertTrue(all(count == 2 for count in _mesh_edge_use_counts(obj.mesh).values()))

    def test_face_material_assignments_survive_common_mesh_edits(self):
        material = Material(name="Inlaid stone")
        for edit in ("extrude", "inset", "shell", "fill"):
            scene = Scene()
            assigned = scene.add_material(Material(
                id=material.id, name=material.name,
            ))
            if edit == "fill":
                obj = scene.add_mesh("Edited object", MeshData(
                    [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)],
                    [(0, 1, 2, 3)],
                ))
                obj.mesh.face_material_ids = [assigned.id]
            else:
                obj = scene.add_box("Edited object", (2, 2, 2))
                obj.mesh.face_material_ids = [None] * len(obj.mesh.faces)
                obj.mesh.face_material_ids[0] = assigned.id
            if edit == "extrude":
                new_faces = obj.mesh.extrude_face(0, 0.25)
                self.assertTrue(all(obj.mesh.face_material_ids[index] == assigned.id
                                    for index in new_faces))
            elif edit == "inset":
                ring, center = obj.mesh.inset_face(0, 0.1)
                self.assertTrue(all(obj.mesh.face_material_ids[index] == assigned.id
                                    for index in (*ring, center)))
            elif edit == "shell":
                obj.mesh.solidify(0.1)
                self.assertEqual(assigned.id, obj.mesh.face_material_ids[0])
                self.assertEqual(assigned.id, obj.mesh.face_material_ids[len(obj.mesh.faces) // 2])
            else:
                obj.mesh.fill_boundary([(0, 1), (1, 2), (2, 3), (3, 0)])
                self.assertEqual(assigned.id, obj.mesh.face_material_ids[0])
                self.assertIsNone(obj.mesh.face_material_ids[1])
            scene.validate()

    def test_reject_invalid_vertex_and_hierarchy_cycle(self):
        scene = Scene()
        first = scene.add_box("First", (1, 1, 1))
        second = scene.add_box("Second", (1, 1, 1))
        with self.assertRaises(SceneError):
            scene.move_vertex(first.id, 99, (1, 0, 0))
        scene.set_parent(second.id, first.id)
        with self.assertRaises(SceneError):
            scene.set_parent(first.id, second.id)

    def test_project_round_trip_keeps_native_scene_model(self):
        scene = Scene()
        scene.add_box("Foundation", (20, 25, 0.5))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "house.nexus"
            save_project(path, name="House", scene=scene.to_dict())
            reopened = Scene.from_dict(load_project(path).scene)
        self.assertEqual("Foundation", next(iter(reopened.objects.values())).name)

    def test_uv_maps_are_per_face_corner_data_and_backward_compatible(self):
        scene = Scene()
        obj = scene.add_box("UV box", (2, 4, 6))
        self.assertIsNone(obj.mesh.active_uv_map)
        self.assertEqual({}, obj.mesh.uv_maps)
        scene.create_planar_uv_map(obj.id, "UVMap")
        self.assertEqual("UVMap", obj.mesh.active_uv_map)
        self.assertEqual(6, len(obj.mesh.uv_maps["UVMap"]))
        self.assertEqual(4, len(obj.mesh.uv_maps["UVMap"][0]))
        legacy_mesh = MeshData.from_dict({
            "vertices": [[0, 0, 0], [1, 0, 0], [0, 1, 0]],
            "faces": [[0, 1, 2]],
        })
        self.assertEqual({}, legacy_mesh.uv_maps)
        self.assertEqual([], legacy_mesh.face_material_ids)
        self.assertNotIn("face_material_ids", legacy_mesh.to_dict())

    def test_typed_scene_project_round_trip_packs_material_texture(self):
        scene = Scene()
        material = scene.add_material(
            Material(name="Oak", texture_maps={"diffuse": "oak-diffuse"})
        )
        obj = scene.add_box("Door", (1.0, 0.2, 2.0))
        obj.material_id = material.id
        scene.protected_components[obj.id] = "Approved door design"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "door.nexus"
            save_scene_project(
                path,
                name="Door study",
                scene=scene,
                assets={"oak-diffuse": b"image bytes"},
                media_types={"oak-diffuse": "image/png"},
            )
            reopened = load_scene_project(path)
            self.assertEqual("Approved door design", reopened.scene.protected_components[obj.id])
            self.assertEqual(material.id, reopened.scene.objects[obj.id].material_id)
            self.assertEqual({"diffuse": "oak-diffuse"}, reopened.scene.materials[material.id].texture_maps)
            self.assertEqual(b"image bytes", reopened.metadata.read_asset("oak-diffuse"))

    def test_typed_scene_project_round_trips_original_source_attachment(self):
        source_bytes = b"preserved original model bytes"
        digest = hashlib.sha256(source_bytes).hexdigest()
        source = SourceDocument(f"source:{digest}", "model.blend", ".blend", digest, len(source_bytes))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "source-preserved.nexus"
            save_scene_project(
                path, name="Source preservation", scene=Scene(),
                assets={source.asset_id: source_bytes},
                media_types={source.asset_id: "application/vnd.nexus.source-document"},
                source_documents=(source,),
            )
            reopened = load_scene_project(path)
            self.assertEqual((source,), reopened.source_documents)
            self.assertEqual(source_bytes, reopened.metadata.read_asset(source.asset_id))

    def test_typed_scene_project_rejects_unpacked_texture_reference(self):
        scene = Scene()
        scene.add_material(Material(name="Missing image", texture_maps={"diffuse": "missing"}))
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(NexusFormatError, "missing from the project"):
                save_scene_project(
                    Path(directory) / "invalid.nexus", name="Invalid", scene=scene
                )

    def test_viewport_layouts_keep_four_independent_view_states(self):
        layout = ViewportLayout()
        top, front, left, perspective = layout.viewports
        self.assertEqual(("top", "front", "left", "perspective"), tuple(
            state.view_type for state in layout.viewports
        ))
        self.assertEqual(4, len(layout.visible_viewport_ids))
        layout.set_visible_count(1)
        self.assertEqual((perspective.viewport_id,), layout.visible_viewport_ids[:1])
        top.shading = "wireframe"
        top.orbit_degrees = (15, 25)
        layout.set_visible_count(2)
        layout.set_active(front.viewport_id)
        layout.maximize()
        self.assertEqual((front.viewport_id,), layout.visible_viewport_ids)
        layout.restore_layout()
        self.assertEqual((front.viewport_id, perspective.viewport_id), layout.visible_viewport_ids)
        layout.set_visible_count(4)
        reopened = ViewportLayout.from_dict(layout.to_dict())
        self.assertEqual("wireframe", reopened.viewports[0].shading)
        self.assertEqual((15.0, 25.0), reopened.viewports[0].orbit_degrees)
        self.assertEqual(left.viewport_id, reopened.viewports[2].viewport_id)

    def test_viewport_state_survives_nexus_save_and_reopen(self):
        scene = Scene()
        scene.add_box("Model", (1, 1, 1))
        layout = ViewportLayout()
        layout.viewports[0].grid_visible = False
        layout.viewports[2].shading = "material"
        layout.set_visible_count(3)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "views.nexus"
            save_scene_project(path, name="Views", scene=scene, viewport_layout=layout,
                               display_unit="cm")
            reopened = load_scene_project(path)
        self.assertEqual(3, reopened.viewport_layout.visible_count)
        self.assertFalse(reopened.viewport_layout.viewports[0].grid_visible)
        self.assertEqual("material", reopened.viewport_layout.viewports[2].shading)
        self.assertEqual("cm", reopened.display_unit)

    def test_project_rejects_invalid_persisted_display_unit(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "invalid-units.nexus"
            save_project(path, name="Invalid units", scene={
                "document_version": 1,
                "scene": Scene().to_dict(),
                "viewport_layout": ViewportLayout().to_dict(),
                "display_unit": "feet",
            })
            with self.assertRaisesRegex(NexusFormatError, "unsupported display unit"):
                load_scene_project(path)

    def test_older_typed_project_without_display_unit_defaults_to_meters(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "older.nexus"
            save_project(path, name="Older project", scene={
                "document_version": 1,
                "scene": Scene().to_dict(),
                "viewport_layout": ViewportLayout().to_dict(),
            })
            self.assertEqual("m", load_scene_project(path).display_unit)

    def test_layout_rejects_invalid_viewport_maximization(self):
        layout = ViewportLayout()
        top = layout.viewports[0]
        layout.set_visible_count(1)
        with self.assertRaises(ViewportError):
            layout.maximize(top.viewport_id)


class LiveMeshSnapshotTests(unittest.TestCase):
    def test_snapshot_bakes_unselected_ancestor_transforms_and_links_nested_parts_to_root(self):
        scene = Scene()
        root = scene.add_box("Assembly root", (2, 2, 2))
        helper = scene.add_box("Unselected transform parent", (1, 1, 1))
        child = scene.add_mesh("Selected child", MeshData(
            [(1, 0, 0), (2, 0, 0), (1, 1, 0)], [(0, 1, 2)],
        ))
        root.position = (10, 20, 0)
        root.rotation_degrees = (0, 0, 90)
        root.scale = (2, 2, 2)
        helper.position = (1, 0, 0)
        child.position = (1, 0, 0)
        scene.set_parent(helper.id, root.id)
        scene.set_parent(child.id, helper.id)
        scene.set_object_selection([root.id, child.id], root.id)

        copied_scene = Scene.from_dict(capture_snapshot_source(scene))
        self.assertIn(helper.id, copied_scene.objects)
        self.assertEqual([], copied_scene.objects[helper.id].mesh.vertices)
        snapshot = build_snapshot(copied_scene)

        child_entry = next(item for item in snapshot["meshes"] if item["source_id"] == child.id)
        self.assertEqual({"parent": root.id, "offset": [0.0, 4.0, 0.0]}, child_entry["link"])
        first_vertex = base64.b64decode(child_entry["faces"][0]["packed"]["vertices"])
        self.assertEqual((0.0, 2.0, 0.0), struct.unpack_from("<3f", first_vertex))

    def test_snapshot_rejects_link_offsets_outside_viewer_limit(self):
        scene = Scene()
        root = scene.add_box("Root", (1, 1, 1))
        child = scene.add_box("Remote child", (1, 1, 1))
        child.position = (65_536.01, 0, 0)
        scene.set_parent(child.id, root.id)
        scene.set_object_selection([root.id, child.id], root.id)
        with self.assertRaisesRegex(LiveMeshError, "Viewer limit of 65536 meters"):
            build_snapshot(scene)

    def test_snapshot_rejects_geometry_outside_viewer_float_range(self):
        scene = Scene()
        obj = scene.add_mesh("Oversized vertex", MeshData(
            [(1e39, 0, 0), (0, 1, 0), (0, 0, 1)], [(0, 1, 2)],
        ))
        scene.set_object_selection([obj.id], obj.id)
        with self.assertRaisesRegex(LiveMeshError, "exceeds the Viewer float range"):
            build_snapshot(scene)

    def test_snapshot_accounts_for_reflection_from_parent_transform(self):
        scene = Scene()
        parent = scene.add_box("Mirrored parent", (1, 1, 1))
        child = scene.add_mesh("Child", MeshData(
            [(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)],
        ))
        parent.scale = (-1, 1, 1)
        scene.set_parent(child.id, parent.id)
        scene.set_object_selection([parent.id, child.id], parent.id)
        snapshot = build_snapshot(scene)
        child_entry = next(item for item in snapshot["meshes"] if item["source_id"] == child.id)
        indices = struct.unpack("<3I", base64.b64decode(child_entry["faces"][0]["packed"]["indices"]))
        self.assertEqual((0, 1, 2), indices)
        vertices = base64.b64decode(child_entry["faces"][0]["packed"]["vertices"])
        self.assertEqual((0.0, 0.0, 1.0), struct.unpack_from("<3f", vertices, 12))
        positions = [struct.unpack_from("<3f", vertices, offset) for offset in (0, 52, 104)]
        self.assertEqual([(0, 0, 0), (0, 1, 0), (-1, 0, 0)], positions)

    def test_local_receiver_accepts_authenticated_framed_multimaterial_snapshot(self):
        scene = Scene()
        red = scene.add_material(Material(name="Red", diffuse_color=(1, 0, 0, 1)))
        blue = scene.add_material(Material(
            name="Blue", diffuse_color=(0, 0, 1, 1),
            texture_maps={"diffuse": "image:wire-fixture"},
        ))
        obj = scene.add_box("Test house", (2, 2, 2))
        obj.material_id = red.id
        obj.mesh.face_material_ids = [None, blue.id] + [None] * (len(obj.mesh.faces) - 2)
        scene.selected_object_ids = [obj.id]
        snapshot = build_snapshot(
            scene, decoded_images={"image:wire-fixture": (1, 1, bytes((40, 120, 200, 255)))},
        )
        received = {}
        finished = threading.Event()
        failures = []

        def recv_exact(stream, count):
            result = bytearray()
            while len(result) < count:
                part = stream.recv(count - len(result))
                if not part:
                    raise OSError("connection ended before the complete test frame arrived")
                result.extend(part)
            return bytes(result)

        with tempfile.TemporaryDirectory() as folder:
            token = b"T" * 64
            port = socket.socket()
            port.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            port.bind(("127.0.0.1", 0))
            port.listen(1)
            port.settimeout(5)
            port_number = port.getsockname()[1]
            token_file = Path(folder) / f"{port_number}.token"
            token_file.write_bytes(token)

            def receiver():
                try:
                    stream, _ = port.accept()
                    with stream:
                        stream.settimeout(5)
                        self.assertEqual(LIVE_MESH_MAGIC + token, recv_exact(stream, len(LIVE_MESH_MAGIC) + 64))
                        stream.sendall(json.dumps({
                            "protocol": 1,
                            "features": ["static-meshes", "packed-geometry"],
                            "max_bytes": LIVE_MESH_MAX_FRAME_BYTES,
                        }).encode() + b"\n")
                        size = struct.unpack("<I", recv_exact(stream, 4))[0]
                        received.update(json.loads(recv_exact(stream, size)))
                        stream.sendall(b'{"ok":true}\n')
                        finished.set()
                except Exception as exc:
                    failures.append(exc)
                    finished.set()

            receiver_thread = threading.Thread(target=receiver, daemon=True)
            receiver_thread.start()
            with patch("nexus_studio.live_mesh.token_paths", return_value=[(token_file, "Test Viewer")]):
                client = LiveMeshClient(port_number)
                try:
                    client.submit(snapshot)
                    self.assertTrue(finished.wait(5), "synthetic receiver did not receive the snapshot")
                    self.assertFalse(failures, failures)
                    self.assertEqual(2, len(received["meshes"][0]["faces"]))
                    self.assertEqual(1, len(received["images"]))
                    self.assertEqual(0, received["meshes"][0]["faces"][1]["material"]["textures"][0])
                    deadline = time.monotonic() + 2
                    while "sent update" not in client.status and time.monotonic() < deadline:
                        time.sleep(0.01)
                    self.assertIn("sent update", client.status)
                finally:
                    client.close()
                    receiver_thread.join(timeout=5)
                    port.close()

    def test_snapshot_preserves_per_face_material_surfaces_and_diffuse_texture(self):
        scene = Scene()
        wood = scene.add_material(Material(name="Wood", diffuse_color=(0.7, 0.3, 0.1, 1)))
        sign = scene.add_material(Material(
            name="Sign", diffuse_color=(0.2, 0.4, 0.8, 1),
            texture_maps={"diffuse": "image:sign"},
        ))
        window = scene.add_material(Material(
            name="Window", texture_maps={"diffuse": "image:window"},
        ))
        obj = scene.add_box("House", (2, 2, 2))
        obj.material_id = wood.id
        obj.mesh.face_material_ids = [None, sign.id, window.id] + [None] * (len(obj.mesh.faces) - 3)
        obj.mesh.validate()
        scene.selected_object_ids = [obj.id]
        copied = Scene.from_dict(capture_snapshot_source(scene))
        self.assertIn(sign.id, copied.materials)
        self.assertEqual(obj.mesh.face_material_ids, copied.objects[obj.id].mesh.face_material_ids)
        rgba = bytes((255, 0, 0, 255, 0, 255, 0, 255))

        snapshot = build_snapshot(
            scene, decoded_images={
                "image:sign": (2, 1, rgba),
                "image:window": (1, 1, bytes((20, 30, 40, 255))),
            },
        )

        surfaces = snapshot["meshes"][0]["faces"]
        self.assertEqual(3, len(surfaces))
        self.assertEqual([0.7, 0.3, 0.1, 1], surfaces[0]["color"])
        self.assertEqual([1.0, 1.0, 1.0, 1.0], surfaces[1]["color"])
        self.assertEqual(0, surfaces[1]["material"]["textures"][0])
        self.assertEqual(1, surfaces[2]["material"]["textures"][0])
        self.assertEqual(2, len(snapshot["images"]))
        self.assertEqual(2, snapshot["images"][0]["width"])
        self.assertEqual(rgba, base64.b64decode(snapshot["images"][0]["rgba"]))
        for surface in surfaces:
            self.assertTrue(surface["packed"]["vertices"])
            self.assertTrue(surface["packed"]["indices"])

    def test_snapshot_rejects_missing_diffuse_image_instead_of_silently_dropping_it(self):
        scene = Scene()
        material = scene.add_material(Material(
            name="Stone", texture_maps={"diffuse": "image:missing"},
        ))
        obj = scene.add_box("Textured block", (1, 1, 1))
        obj.material_id = material.id
        with self.assertRaisesRegex(LiveMeshError, "was not decoded"):
            build_snapshot(scene, [obj.id], decoded_images={})

    def test_snapshot_ear_clips_concave_faces_and_rejects_self_intersections(self):
        scene = Scene()
        obj = scene.add_mesh("Concave panel", MeshData(
            [(0, 0, 0), (2, 0, 0), (2, 1, 0), (1, 1, 0), (1, 2, 0), (0, 2, 0)],
            [(0, 1, 2, 3, 4, 5)],
        ))
        packed = build_snapshot(scene, [obj.id])["meshes"][0]["faces"][0]["packed"]["vertices"]
        vertices = base64.b64decode(packed)
        self.assertEqual(12, len(vertices) // 52)
        area = 0.0
        for offset in range(0, len(vertices), 156):
            a = struct.unpack_from("<3f", vertices, offset)
            b = struct.unpack_from("<3f", vertices, offset + 52)
            c = struct.unpack_from("<3f", vertices, offset + 104)
            area += abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])) * 0.5
        self.assertAlmostEqual(3.0, area)

        crossed = Scene()
        crossed_obj = crossed.add_mesh("Self-intersecting", MeshData(
            [(0, 0, 0), (2, 2, 0), (0, 2, 0), (2, 0, 0)], [(0, 1, 2, 3)],
        ))
        with self.assertRaisesRegex(LiveMeshError, "cannot be safely triangulated"):
            build_snapshot(crossed, [crossed_obj.id])

    def test_snapshot_enforces_viewer_material_surface_limit(self):
        scene = Scene()
        obj = scene.add_box("Many faces", (1, 1, 1))
        materials = [scene.add_material(Material(name=f"Face {index}"))
                     for index in range(len(obj.mesh.faces))]
        obj.mesh.face_material_ids = [material.id for material in materials]
        obj.mesh.validate()
        self.assertEqual(len(materials), len(build_snapshot(scene, [obj.id])["meshes"][0]["faces"]))
        extra = [scene.add_material(Material(name=f"Extra {index}")) for index in range(32)]
        obj.mesh.face_material_ids = [material.id for material in materials + extra]
        # Keep material assignment cardinality valid while exceeding 32 used surfaces.
        added_faces = len(obj.mesh.face_material_ids) - len(obj.mesh.faces)
        obj.mesh.faces.extend([(0, 1, 2)] * added_faces)
        obj.mesh.face_smoothing.extend([0] * added_faces)
        for uv_faces in obj.mesh.uv_maps.values():
            uv_faces.extend([list(uv_faces[0][:3])] * added_faces)
        obj.mesh.validate()
        with self.assertRaisesRegex(LiveMeshError, "at most 32 material surfaces"):
            build_snapshot(scene, [obj.id])


class StandaloneBuildPreparationTests(unittest.TestCase):
    def test_build_requirements_cover_the_packaging_preflight_imports(self):
        root = Path(__file__).resolve().parents[2]
        package_names = set()
        for filename in ("requirements-standalone-ui.txt", "requirements-standalone-build.txt"):
            for line in (root / filename).read_text(encoding="utf-8").splitlines():
                item = line.strip()
                if not item or item.startswith("#") or item.startswith("-"):
                    continue
                package_names.add(item.split("==", 1)[0].lower().replace("_", "-"))
        required = {
            "pyside6-essentials", "numpy", "mapbox-earcut", "zstandard", "manifold3d",
            "pyinstaller", "pillow", "pyjwt", "cryptography", "cffi", "pycparser",
        }
        self.assertTrue(required.issubset(package_names), sorted(required - package_names))
        script = (root / "build_files" / "standalone" / "build-standalone.ps1").read_text(encoding="utf-8")
        self.assertIn("PyInstaller", script)
        self.assertIn("PIL", script)
        self.assertIn("jwt, cryptography", script)
        license_stager = (root / "build_files" / "standalone" / "copy_runtime_licenses.py").read_text(encoding="utf-8")
        for package in ("pyjwt", "cryptography", "cffi", "pycparser"):
            self.assertIn(f'"{package}"', license_stager)
        for document in ("README.md", "NEXUS_STANDALONE_FOUNDATION.md", "COPYING",
                         "doc\\license\\GPL-license.txt", "release\\license\\license.md"):
            self.assertIn(f'"{document}"', script)
        self.assertIn('"--add-data", ((Join-Path $repo $document) + ";."))', script)
        self.assertIn("nexus-build-info.json", script)
        self.assertIn("rev-parse --verify HEAD", script)
        self.assertLess(script.index("foreach ($document in $applicationDocs) {"),
                        script.index('$args += (Join-Path $PSScriptRoot "entrypoint.py")'))
        self.assertLess(script.index('$args += (Join-Path $PSScriptRoot "entrypoint.py")'),
                        script.index("Push-Location $repo"))


class PreferencesServiceTests(unittest.TestCase):
    class MemorySettings:
        def __init__(self, values=None):
            self.values = dict(values or {})

        def value(self, key, default=None, **_kwargs):
            return self.values.get(key, default)

        def setValue(self, key, value):
            self.values[key] = value

        def remove(self, key):
            self.values.pop(key, None)

        def sync(self):
            pass

    def test_migrates_legacy_unit_and_fills_safe_defaults(self):
        backend = self.MemorySettings({"standalone/display_unit": "cm"})
        preferences = Preferences(backend)
        self.assertEqual("cm", preferences.value("standalone/default_display_unit"))
        self.assertEqual(4, preferences.value("standalone/preferences_schema"))
        for key, value in PREFERENCE_DEFAULTS.items():
            expected = "cm" if key == "standalone/default_display_unit" else value
            self.assertEqual(expected, preferences.value(key))

    def test_normalizes_invalid_values_without_discarding_valid_preferences(self):
        backend = self.MemorySettings({
            "standalone/preferences_schema": 1,
            "standalone/default_display_unit": "parsec",
            "standalone/auto_recovery_enabled": "false",
            "standalone/auto_recovery_interval_minutes": 999,
            "standalone/auto_recovery_retention": "bad",
            "standalone/recent_project_limit": 3,
            "standalone/alice_allow_separate_api_billing": "yes",
        })
        preferences = Preferences(backend)
        self.assertEqual("m", preferences.value("standalone/default_display_unit"))
        self.assertFalse(preferences.value("standalone/auto_recovery_enabled"))
        self.assertEqual(30, preferences.value("standalone/auto_recovery_interval_minutes"))
        self.assertEqual(5, preferences.value("standalone/auto_recovery_retention"))
        self.assertEqual(3, preferences.value("standalone/recent_project_limit"))
        self.assertTrue(preferences.value("standalone/alice_allow_separate_api_billing"))


class DiagnosticsServiceTests(unittest.TestCase):
    def test_diagnostics_write_only_to_a_bounded_local_log_file(self):
        import logging
        from nexus_studio.diagnostics import configure_diagnostics

        logger = logging.getLogger("nexus_studio")
        previous_handlers = list(logger.handlers)
        logger.handlers = []
        try:
            with tempfile.TemporaryDirectory() as directory:
                configured, path = configure_diagnostics(directory)
                configured.info("startup source test")
                for handler in configured.handlers:
                    handler.flush()
                self.assertTrue(path.is_file())
                self.assertIn("startup source test", path.read_text(encoding="utf-8"))
                self.assertLessEqual(path.stat().st_size, 2 * 1024 * 1024)
                for handler in configured.handlers:
                    handler.close()
                configured.handlers.clear()
        finally:
            for handler in logger.handlers:
                handler.close()
            logger.handlers = previous_handlers
class AutoRecoveryStoreTests(unittest.TestCase):
    def test_snapshot_round_trip_retains_project_assets_and_prunes_old_entries(self):
        from nexus_studio.viewport import ViewportLayout

        with tempfile.TemporaryDirectory() as directory:
            store = AutoRecoveryStore(directory, retention=2)
            scene = Scene()
            obj = scene.add_box("Recovered House", (4, 5, 3))
            material = scene.add_material(Material(
                name="Wood", texture_maps={"diffuse": "asset:wood"},
            ))
            obj.material_id = material.id
            payload = {
                "scene_data": scene.to_dict(),
                "viewport_data": ViewportLayout().to_dict(),
                "display_unit": "cm",
                "assets": {"asset:wood": b"embedded image bytes"},
                "media_types": {"asset:wood": "image/png"},
                "project_name": "Recovered House",
                "project_id": None,
                "created_at": None,
                "source_project_path": "C:/Projects/House.nexus",
            }
            first = store.write(**payload)
            project = load_scene_project(first.snapshot_path)
            self.assertEqual("Recovered House", next(iter(project.scene.objects.values())).name)
            self.assertEqual("cm", project.display_unit)
            self.assertEqual(b"embedded image bytes", project.metadata.read_asset("asset:wood"))
            self.assertEqual("C:/Projects/House.nexus", store.entries()[0].source_project_path)

            store.write(**payload)
            third = store.write(**payload)
            entries = store.entries()
            self.assertEqual(2, len(entries))
            self.assertEqual(third.snapshot_path, entries[0].snapshot_path)
            self.assertFalse(first.snapshot_path.exists())
            store.remove(entries[0])
            self.assertEqual(1, len(store.entries()))

    def test_invalid_snapshot_is_not_registered_or_left_partial(self):
        from nexus_studio.viewport import ViewportLayout

        with tempfile.TemporaryDirectory() as directory:
            store = AutoRecoveryStore(directory)
            with self.assertRaises(ValueError):
                store.write(
                    scene_data={"not": "a scene"}, viewport_data=ViewportLayout().to_dict(),
                    display_unit="m", assets={}, media_types={}, project_name="Broken",
                )
            self.assertEqual((), store.entries())

    def test_store_prunes_old_snapshots_to_respect_aggregate_disk_limit(self):
        from nexus_studio import auto_recovery
        from nexus_studio.viewport import ViewportLayout

        scene = Scene()
        scene.add_box("Recovery", (1.0, 1.0, 1.0))
        payload = {
            "scene_data": scene.to_dict(), "viewport_data": ViewportLayout().to_dict(),
            "display_unit": "m", "assets": {}, "media_types": {}, "project_name": "Recovery",
        }
        with tempfile.TemporaryDirectory() as directory:
            store = AutoRecoveryStore(directory, retention=10)
            first = store.write(**payload)
            limit = first.snapshot_path.stat().st_size + 128
            with patch.object(auto_recovery, "MAX_RECOVERY_STORE_BYTES", limit):
                second = store.write(**payload)
            entries = store.entries()
            self.assertEqual(1, len(entries))
            self.assertEqual(second.snapshot_path, entries[0].snapshot_path)
            self.assertLessEqual(sum(item.snapshot_path.stat().st_size for item in entries), limit)


class ViewportProjectionTests(unittest.TestCase):
    def test_all_orthographic_directions_project_geometry(self):
        scene = Scene()
        scene.add_box("Camera target", (2.0, 3.0, 4.0))
        views = {
            "top": "orthographic", "bottom": "orthographic",
            "front": "orthographic", "back": "orthographic",
            "left": "orthographic", "right": "orthographic",
        }
        for view_type, projection in views.items():
            with self.subTest(view=view_type):
                viewport = ViewportLayout().viewports[0]
                viewport.view_type = view_type
                viewport.projection = projection
                frame = project_scene(scene, viewport, 240, 180)
                self.assertTrue(frame.faces)
                self.assertEqual(view_type.title(), frame.view_name)

    def test_gpu_geometry_builds_uv_textured_batches_for_assigned_faces(self):
        scene = Scene()
        material = scene.add_material(Material(
            name="Printed panel", diffuse_color=(1, 1, 1, 1),
            texture_maps={"diffuse": "image:panel"},
        ))
        obj = scene.add_mesh("Panel", MeshData(
            [(0, 0, 0), (1, 0, 0), (0, 1, 0)],
            [(0, 1, 2)],
            {"UVMap": [[(0.125, 0.25), (0.75, 0.25), (0.125, 0.875)]]},
            "UVMap",
        ))
        obj.material_id = material.id
        geometry = build_mesh_geometry(
            scene, ViewportLayout().viewports[0], assets={"image:panel": b"image"},
        )
        self.assertEqual(0, geometry.triangle_vertices)
        self.assertEqual(3, geometry.textured_vertex_counts["image:panel"])
        first_vertex = struct.unpack_from("<12f", geometry.textured_triangles["image:panel"], 0)
        self.assertEqual((0.125, 0.25), first_vertex[10:12])

    def test_gpu_material_preview_uses_diffuse_only_and_keeps_other_roles_unshaded(self):
        scene = Scene()
        maps = {role: f"image:{role}" for role in ("diffuse", "bump", "normal", "specular", "alpha")}
        material = scene.add_material(Material(name="Classic maps", diffuse_color=(1, 1, 1, 1), texture_maps=maps))
        obj = scene.add_mesh("Mapped face", MeshData(
            [(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)],
            {"UVMap": [[(0, 0), (1, 0), (0, 1)]]}, "UVMap",
        ))
        obj.material_id = material.id
        geometry = build_mesh_geometry(
            scene, ViewportLayout().viewports[0], assets={asset: b"fixture" for asset in maps.values()},
        )
        self.assertEqual({"image:diffuse"}, set(geometry.textured_triangles))
        self.assertEqual({"image:diffuse"}, set(geometry.textured_vertex_counts))

    def test_gpu_viewport_uses_assigned_diffuse_color_for_each_face(self):
        scene = Scene()
        obj = scene.add_box("Two-tone box", (1, 1, 1))
        red = scene.add_material(Material(name="Red", diffuse_color=(1, 0, 0, 1)))
        blue = scene.add_material(Material(name="Blue", diffuse_color=(0, 0, 1, 1)))
        obj.material_id = red.id
        obj.mesh.face_material_ids = [None] * len(obj.mesh.faces)
        obj.mesh.face_material_ids[1] = blue.id
        geometry = build_mesh_geometry(scene, ViewportLayout().viewports[0])
        face_colors = [
            struct.unpack_from("<10f", geometry.triangles, face_index * 6 * 40)[6:10]
            for face_index in range(len(obj.mesh.faces))
        ]
        self.assertEqual((1.0, 0.0, 0.0, 1.0), face_colors[0])
        self.assertEqual((0.0, 0.0, 1.0, 1.0), face_colors[1])

    def test_gpu_triangle_fast_path_preserves_positions_normals_and_material_color(self):
        scene = Scene()
        scene.add_mesh("single triangle", MeshData(
            [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 1.0)],
            [(0, 1, 2)],
        ))
        geometry = build_mesh_geometry(scene, ViewportLayout().viewports[0])
        self.assertEqual(3, geometry.triangle_vertices)
        vertices = [struct.unpack_from("<10f", geometry.triangles, offset)
                    for offset in range(0, len(geometry.triangles), 40)]
        for vertex, expected_position in zip(vertices, ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 1.0))):
            self.assertEqual(expected_position, vertex[:3])
            self.assertAlmostEqual(0.0, vertex[3], places=6)
            self.assertAlmostEqual(-math.sqrt(0.5), vertex[4], places=6)
            self.assertAlmostEqual(math.sqrt(0.5), vertex[5], places=6)
            for actual, expected in zip(vertex[6:], (0.58, 0.64, 0.72, 1.0)):
                self.assertAlmostEqual(expected, actual, places=6)

    def test_gpu_streams_expand_polygons_and_keep_scene_geometry_world_space(self):
        scene = Scene()
        box = scene.add_box("GPU mesh", (2.0, 2.0, 2.0))
        box.position = (4.0, -2.0, 3.0)
        viewport = ViewportLayout().viewports[0]
        buffers = build_mesh_buffers(scene, viewport)
        self.assertEqual(36, buffers.triangle_vertices)
        self.assertEqual(24, buffers.edge_vertices)
        self.assertEqual(buffers.triangle_vertices * 10 * 4, len(buffers.triangles))
        first_vertex = struct.unpack("<10f", buffers.triangles[:40])
        self.assertTrue(all(math.isfinite(value) for value in first_vertex))
        self.assertGreaterEqual(first_vertex[0], 3.0)
        self.assertGreaterEqual(first_vertex[1], -3.0)
        self.assertGreaterEqual(first_vertex[2], 2.0)

    def test_gpu_camera_matrices_center_target_in_all_view_directions(self):
        target = (3.5, -2.0, 1.25)
        for viewport in ViewportLayout().viewports:
            viewport.target = target
            matrix = view_projection(viewport, 800, 600)
            clip = tuple(sum(matrix[row][column] * (*target, 1.0)[column]
                             for column in range(4)) for row in range(4))
            self.assertNotEqual(0.0, clip[3])
            self.assertAlmostEqual(0.0, clip[0] / clip[3], places=6)
            self.assertAlmostEqual(0.0, clip[1] / clip[3], places=6)

    def test_gpu_mesh_geometry_is_independent_of_view_direction(self):
        scene = Scene()
        scene.add_box("Shared geometry", (2.0, 2.0, 2.0))
        viewports = ViewportLayout().viewports
        top = build_mesh_geometry(scene, viewports[0])
        front = build_mesh_geometry(scene, viewports[1])
        self.assertEqual(top, front)
        self.assertEqual(36, top.triangle_vertices)

    def test_gpu_geometry_fast_path_matches_scene_validated_path(self):
        scene = Scene()
        scene.add_box("Validated geometry", (2.0, 3.0, 4.0))
        viewport = ViewportLayout().viewports[0]
        self.assertEqual(build_mesh_geometry(scene, viewport),
                         build_mesh_geometry(scene, viewport, validate_scene=False))

    def test_solid_and_material_shading_share_identical_geometry_streams(self):
        scene = Scene()
        scene.add_box("Shading cache", (1.0, 2.0, 3.0))
        solid, material = ViewportLayout().viewports[:2]
        solid.shading = "solid"
        material.shading = "material"
        self.assertEqual(build_mesh_geometry(scene, solid), build_mesh_geometry(scene, material))

    def test_wireframe_does_not_allocate_unused_triangle_stream(self):
        scene = Scene()
        scene.add_box("Wireframe", (1.0, 1.0, 1.0))
        viewport = ViewportLayout().viewports[0]
        viewport.shading = "wireframe"
        buffers = build_mesh_buffers(scene, viewport)
        self.assertEqual(0, buffers.triangle_vertices)
        self.assertEqual(24, buffers.edge_vertices)

    def test_gpu_edge_streams_use_position_only_storage_and_preserve_legacy_view(self):
        scene = Scene()
        box = scene.add_box("Wireframe storage", (1.0, 1.0, 1.0))
        viewport = ViewportLayout().viewports[0]
        viewport.shading = "wireframe"
        scene.set_object_selection([])
        geometry = build_mesh_geometry(scene, viewport)
        self.assertEqual(0, len(geometry.selected_edges))
        self.assertEqual(24 * 3 * 4, len(geometry.regular_edges))
        self.assertEqual(24 * 7 * 4, len(geometry.edges))

        scene.set_object_selection([box.id], box.id)
        selected = build_mesh_geometry(scene, viewport)
        self.assertEqual(24 * 3 * 4, len(selected.selected_edges))
        self.assertEqual(0, len(selected.regular_edges))
        self.assertEqual(24 * 7 * 4, len(selected.edges))

    def test_projects_all_four_saved_view_directions_and_grid(self):
        scene = Scene()
        scene.add_box("Model", (2.0, 2.0, 2.0))
        layout = ViewportLayout()
        frames = [project_scene(scene, viewport, 320, 240) for viewport in layout.viewports]
        self.assertEqual(["Top", "Front", "Left", "Perspective"], [frame.view_name for frame in frames])
        self.assertTrue(all(len(frame.faces) == 6 for frame in frames))
        self.assertTrue(all(frame.grid for frame in frames))
        self.assertTrue(all(frame.width == 320 and frame.height == 240 for frame in frames))

    def test_selection_and_occlusion_aware_object_picking(self):
        scene = Scene()
        rear = scene.add_box("Rear", (2.0, 2.0, 2.0))
        front = scene.add_box("Front", (2.0, 2.0, 2.0))
        front.position = (0.0, 0.0, 2.0)
        viewport = ViewportLayout().viewports[0]
        frame = project_scene(scene, viewport, 200, 200)
        self.assertEqual(front.id, pick_object(frame, 100.0, 100.0))
        self.assertEqual((front.id, 1), pick_face(frame, 100.0, 100.0))
        self.assertEqual(pick_object(frame, 100.0, 100.0),
                         pick_scene(scene, viewport, 200, 200, 100.0, 100.0, "object"))
        self.assertEqual(pick_face(frame, 100.0, 100.0),
                         pick_scene(scene, viewport, 200, 200, 100.0, 100.0, "face"))
        self.assertIsNone(pick_scene(scene, viewport, 200, 200, -100.0, -100.0, "object"))
        for view in ViewportLayout().viewports:
            view_frame = project_scene(scene, view, 200, 200)
            self.assertEqual(pick_object(view_frame, 100.0, 100.0),
                             pick_scene(scene, view, 200, 200, 100.0, 100.0, "object"))
        self.assertEqual({rear.id, front.id}, {face.object_id for face in frame.faces})
        self.assertTrue(any(face.selected and face.object_id == front.id for face in frame.faces))

    def test_direct_component_picking_matches_projected_frame(self):
        scene = Scene()
        obj = scene.add_box("Components", (2.0, 2.0, 2.0))
        viewport = ViewportLayout().viewports[3]
        scene.set_component_selection(obj.id, "vertex", [])
        frame = project_scene(scene, viewport, 240, 180)
        target = frame.vertices[0]
        self.assertEqual(pick_vertex(frame, *target.point),
                         pick_scene(scene, viewport, 240, 180, *target.point, "vertex"))

        scene.set_component_selection(obj.id, "edge", [])
        frame = project_scene(scene, viewport, 240, 180)
        component_edges = [edge for edge in frame.edges if edge.kind == "component_edge"]
        self.assertTrue(component_edges)
        matching = False
        for edge in component_edges:
            point = ((edge.start[0] + edge.end[0]) / 2, (edge.start[1] + edge.end[1]) / 2)
            if pick_edge(frame, *point) == pick_scene(scene, viewport, 240, 180, *point, "edge"):
                matching = True
                break
        self.assertTrue(matching)

    def test_parent_transform_is_applied_and_disabled_grid_is_empty(self):
        scene = Scene()
        parent = scene.add_box("Assembly", (1.0, 1.0, 1.0))
        child = scene.add_box("Part", (1.0, 1.0, 1.0))
        parent.position = (5.0, 0.0, 0.0)
        scene.set_parent(child.id, parent.id)
        viewport = ViewportLayout().viewports[0]
        viewport.grid_visible = False
        frame = project_scene(scene, viewport, 200, 200)
        child_faces = [face for face in frame.faces if face.object_id == child.id]
        self.assertTrue(child_faces)
        self.assertTrue(all(min(point[0] for point in face.points) > 140 for face in child_faces))
        self.assertEqual((), frame.grid)
        self.assertEqual((4.5, -0.5, -0.5), scene_bounds(scene)[0])
        self.assertEqual((5.5, 0.5, 0.5), scene_bounds(scene)[1])

    def test_overlay_setting_hides_selection_without_hiding_geometry(self):
        scene = Scene()
        scene.add_box("Model", (2.0, 2.0, 2.0))
        viewport = ViewportLayout().viewports[0]
        viewport.overlays_visible = False
        frame = project_scene(scene, viewport, 200, 200)
        self.assertTrue(frame.faces)
        self.assertFalse(any(face.selected for face in frame.faces))
        self.assertEqual((), frame.edges)

    def test_invalid_render_dimensions_and_pick_coordinates_are_rejected(self):
        scene = Scene()
        viewport = ViewportLayout().viewports[0]
        with self.assertRaises(ViewportRenderError):
            project_scene(scene, viewport, 0, 100)
        frame = project_scene(scene, viewport, 100, 100)
        with self.assertRaises(ViewportRenderError):
            pick_object(frame, math.nan, 20.0)


class TextOutlineTests(unittest.TestCase):
    def test_disconnected_glyph_caps_use_their_own_vertex_pairs(self):
        for first in (0, 10):
            joined = _joined([(first, first + 1, first + 2), (first, first + 2, first + 3)],
                             [(0, 0)] * first + [(0, 0), (1, 0), (1, 1), (0, 1)])
            self.assertEqual(1, len(joined))
            self.assertEqual({first, first + 1, first + 2, first + 3}, set(joined[0]))

    def test_font_contours_separate_outer_holes_and_islands(self):
        rings = [
            [(0, 0), (10, 0), (10, 10), (0, 10)],
            [(2, 2), (8, 2), (8, 8), (2, 8)],
            [(4, 4), (6, 4), (6, 6), (4, 6)],
            [(20, 0), (30, 0), (30, 10), (20, 10)],
        ]
        self.assertEqual([(0, [1]), (2, []), (3, [])], list(_ring_groups(rings)))

    @unittest.skipUnless(
        importlib.util.find_spec("PySide6") and Path(r"C:\Windows\Fonts\arial.ttf").is_file(),
        "Arial and the standalone text dependencies are not available",
    )
    def test_generated_3d_text_starts_without_uvs(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        mesh = create_text_mesh(r"C:\Windows\Fonts\arial.ttf", "A8", 2.0, 0.1, "UV Text")
        mesh.validate()
        self.assertEqual({}, mesh.uv_maps)
        self.assertIsNone(mesh.active_uv_map)
        scene = Scene()
        engine = OperationEngine(scene)
        result = engine.execute("create_custom_mesh", {
            "name": "UV Text", "vertices": mesh.vertices, "faces": mesh.faces,
        })
        text_obj = scene.objects[result.created_object_ids[0]]
        self.assertEqual({}, text_obj.mesh.uv_maps)
        self.assertIsNone(text_obj.mesh.active_uv_map)


class OperationAndRecoveryTests(unittest.TestCase):
    def test_import_scene_merge_is_transactional_and_undoable(self):
        scene = Scene()
        original = scene.add_box("Existing", (1.0, 1.0, 1.0))
        engine = OperationEngine(scene)
        before = scene.to_dict()
        staged = Scene()
        imported = staged.add_box("Imported", (2.0, 3.0, 4.0))

        result = engine.merge_imported_scene(staged, (imported.id,), "obj")

        self.assertEqual((imported.id,), result.created_object_ids)
        self.assertEqual({original.id, imported.id}, set(scene.objects))
        self.assertTrue(engine.undo())
        self.assertEqual(before, scene.to_dict())
        self.assertTrue(engine.redo())
        self.assertEqual({original.id, imported.id}, set(scene.objects))

    def test_import_scene_merge_rejects_collisions_without_mutation(self):
        scene = Scene()
        existing = scene.add_box("Existing", (1.0, 1.0, 1.0))
        engine = OperationEngine(scene)
        staged = Scene()
        imported = staged.add_box("Collision", (1.0, 1.0, 1.0))
        imported.id = existing.id
        staged.objects = {existing.id: imported}
        staged.selected_object_ids = [existing.id]
        staged.active_object_id = existing.id
        before = scene.to_dict()

        with self.assertRaises(OperationError):
            engine.merge_imported_scene(staged, (existing.id,), "obj")

        self.assertEqual(before, scene.to_dict())
        self.assertFalse(engine.undo())

    def test_cloth_sheet_simulation_persists_and_undoes_as_one_operation(self):
        scene = Scene()
        engine = OperationEngine(scene)
        created = engine.execute("create_cloth_sheet", {
            "name": "Test cloth", "width": 2.0, "depth": 2.0,
            "segments": 2, "height": 1.0,
        })
        cloth_id = created.created_object_ids[0]
        cloth = scene.objects[cloth_id]
        self.assertEqual(9, len(cloth.mesh.vertices))
        self.assertEqual(4, len(cloth.mesh.faces))
        self.assertEqual(3, len(cloth.cloth_settings["pinned_vertices"]))
        saved = Scene.from_dict(scene.to_dict())
        self.assertEqual(cloth.cloth_settings, saved.objects[cloth_id].cloth_settings)
        original = scene.to_dict()
        engine.execute("simulate_cloth", {"object_id": cloth_id, "steps": 30})
        self.assertTrue(all(scene.objects[cloth_id].mesh.vertices[index][2] == 1.0
                            for index in cloth.cloth_settings["pinned_vertices"]))
        self.assertTrue(any(vertex[2] < 1.0 for vertex in scene.objects[cloth_id].mesh.vertices))
        self.assertTrue(engine.undo())
        self.assertEqual(original, scene.to_dict())

    def test_cloth_simulation_rejects_unprepared_or_unsafe_mesh(self):
        scene = Scene()
        obj = scene.add_box("Ordinary box", (1.0, 1.0, 1.0))
        engine = OperationEngine(scene)
        with self.assertRaises(OperationError):
            engine.execute("simulate_cloth", {"object_id": obj.id})
        with self.assertRaises(OperationError):
            engine.execute("create_cloth_sheet", {
                "name": "Unsafe resolution", "width": 1.0, "depth": 1.0, "segments": 65,
            })

    @staticmethod
    def _uv_island_fixture():
        scene = Scene()
        obj = scene.add_mesh("UV islands", MeshData(
            [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0),
             (2, 0, 0), (2, 1, 0), (4, 0, 0), (5, 0, 0), (5, 1, 0), (4, 1, 0)],
            [(0, 1, 2, 3), (1, 4, 5, 2), (6, 7, 8, 9)],
            {"UVMap": [
                [(0, 0), (1, 0), (1, 1), (0, 1)],
                [(1, 0), (2, 0), (2, 1), (1, 1)],
                [(3, 3), (4, 3), (4, 4), (3, 4)],
            ]},
        ))
        return scene, obj, OperationEngine(scene)

    def test_uv_island_selection_follows_uv_continuity_and_respects_seams(self):
        scene, obj, engine = self._uv_island_fixture()
        result = engine.execute("select_uv_islands", {
            "object_id": obj.id, "map_name": "UVMap", "face_indices": [0],
        })
        self.assertEqual([0, 1], result.details["face_indices"])
        self.assertEqual([0, 1], scene.selected_face_indices)
        self.assertTrue(engine.undo())
        self.assertEqual("object", scene.selection_mode)

        scene.objects[obj.id].mesh.uv_maps["UVMap"][1][0] = (1.25, 0.0)
        scene.set_component_selection(obj.id, "face", [0])
        result = engine.execute("select_uv_islands", {
            "object_id": obj.id, "map_name": "UVMap", "face_indices": [0],
        })
        self.assertEqual([0], result.details["face_indices"])

    def test_active_uv_map_change_is_validated_and_undoable(self):
        scene = Scene()
        obj = scene.add_box("Two UV maps", (1.0, 1.0, 1.0))
        obj.mesh.uv_maps["UV_A"] = [[(0.0, 0.0)] * len(face) for face in obj.mesh.faces]
        obj.mesh.uv_maps["UV_B"] = [[(1.0, 1.0)] * len(face) for face in obj.mesh.faces]
        obj.mesh.active_uv_map = "UV_A"
        engine = OperationEngine(scene)

        result = engine.execute("set_active_uv_map", {"object_id": obj.id, "map_name": "UV_B"})
        self.assertEqual("UV_B", result.details["map_name"])
        self.assertEqual("UV_B", obj.mesh.active_uv_map)
        self.assertTrue(engine.undo())
        self.assertEqual("UV_A", scene.objects[obj.id].mesh.active_uv_map)
        with self.assertRaises(OperationError):
            engine.execute("set_active_uv_map", {"object_id": obj.id, "map_name": "missing"})

    def test_uv_island_packing_keeps_islands_separate_inside_tile_and_undoes(self):
        scene, obj, engine = self._uv_island_fixture()
        scene.set_component_selection(obj.id, "face", [0, 2])
        before = scene.to_dict()
        result = engine.execute("pack_uv_islands", {
            "object_id": obj.id, "map_name": "UVMap", "face_indices": [0, 2], "padding": 0.03,
        })
        self.assertEqual(2, result.details["island_count"])
        self.assertEqual([0, 1, 2], result.details["face_indices"])
        self.assertEqual([0, 1, 2], scene.selected_face_indices)
        uv_faces = scene.objects[obj.id].mesh.uv_maps["UVMap"]
        self.assertEqual(uv_faces[0][1], uv_faces[1][0])
        self.assertEqual(uv_faces[0][2], uv_faces[1][3])
        island_boxes = []
        for indices in ([0, 1], [2]):
            coordinates = [uv for face_index in indices for uv in uv_faces[face_index]]
            bounds = (min(uv[0] for uv in coordinates), min(uv[1] for uv in coordinates),
                      max(uv[0] for uv in coordinates), max(uv[1] for uv in coordinates))
            self.assertGreaterEqual(bounds[0], 0.03 - 1e-8)
            self.assertGreaterEqual(bounds[1], 0.03 - 1e-8)
            self.assertLessEqual(bounds[2], 0.97 + 1e-8)
            self.assertLessEqual(bounds[3], 0.97 + 1e-8)
            island_boxes.append(bounds)
        a, b = island_boxes
        separated = (a[2] + 0.03 <= b[0] + 1e-8 or b[2] + 0.03 <= a[0] + 1e-8 or
                     a[3] + 0.03 <= b[1] + 1e-8 or b[3] + 0.03 <= a[1] + 1e-8)
        self.assertTrue(separated, island_boxes)
        self.assertTrue(engine.undo())
        self.assertEqual(before, scene.to_dict())

    def test_uv_island_pack_rejects_invalid_inputs_atomically_and_checks_protection(self):
        scene, obj, engine = self._uv_island_fixture()
        before = scene.to_dict()
        for parameters in (
            {"object_id": obj.id, "map_name": "UVMap", "face_indices": [], "padding": 0.02},
            {"object_id": obj.id, "map_name": "UVMap", "face_indices": [0], "padding": 0.5},
            {"object_id": obj.id, "map_name": "Missing", "face_indices": [0], "padding": 0.02},
            {"object_id": obj.id, "map_name": "UVMap", "face_indices": [99], "padding": 0.02},
        ):
            with self.assertRaises(OperationError):
                engine.execute("pack_uv_islands", parameters)
            self.assertEqual(before, scene.to_dict())
        engine.protect(obj.id, "Approved UV layout")
        protected_before = scene.to_dict()
        with self.assertRaisesRegex(OperationError, "protected"):
            engine.execute("pack_uv_islands", {
                "object_id": obj.id, "map_name": "UVMap", "face_indices": [0], "padding": 0.02,
            })
        self.assertEqual(protected_before, scene.to_dict())

    def test_uv_island_pack_leaves_unselected_islands_unchanged_and_rejects_degenerate_bounds(self):
        scene, obj, engine = self._uv_island_fixture()
        untouched = list(scene.objects[obj.id].mesh.uv_maps["UVMap"][2])
        engine.execute("pack_uv_islands", {
            "object_id": obj.id, "map_name": "UVMap", "face_indices": [0], "padding": 0.02,
        })
        self.assertEqual(untouched, scene.objects[obj.id].mesh.uv_maps["UVMap"][2])
        self.assertEqual([0, 1], scene.selected_face_indices)

        degenerate = Scene()
        degenerate_obj = degenerate.add_mesh("Degenerate UV island", MeshData(
            [(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)],
            {"UVMap": [[(0.0, 0.0), (1.0, 0.0), (2.0, 0.0)]]},
        ))
        degenerate_engine = OperationEngine(degenerate)
        before = degenerate.to_dict()
        with self.assertRaisesRegex(OperationError, "zero-width or zero-height"):
            degenerate_engine.execute("pack_uv_islands", {
                "object_id": degenerate_obj.id, "map_name": "UVMap", "face_indices": [0],
            })
        self.assertEqual(before, degenerate.to_dict())

    def test_uv_island_pack_can_rotate_quarter_turns_to_improve_shelf_fit(self):
        scene = Scene()
        obj = scene.add_mesh("Rotatable islands", MeshData(
            [(0, 0, 0), (3, 0, 0), (3, 1, 0), (0, 1, 0),
             (4, 0, 0), (5, 0, 0), (5, 3, 0), (4, 3, 0)],
            [(0, 1, 2, 3), (4, 5, 6, 7)],
            {"UVMap": [
                [(0, 0), (3, 0), (3, 1), (0, 1)],
                [(4, 0), (5, 0), (5, 3), (4, 3)],
            ]},
        ))
        engine = OperationEngine(scene)
        without_rotation = engine.execute("pack_uv_islands", {
            "object_id": obj.id, "map_name": "UVMap", "face_indices": [0, 1],
            "padding": 0.02, "allow_rotation": False,
        })
        scale_without_rotation = without_rotation.details["scale"]
        self.assertEqual(0, without_rotation.details["rotated_islands"])
        self.assertTrue(engine.undo())
        with_rotation = engine.execute("pack_uv_islands", {
            "object_id": obj.id, "map_name": "UVMap", "face_indices": [0, 1],
            "padding": 0.02, "allow_rotation": True,
        })
        self.assertEqual(1, with_rotation.details["rotated_islands"])
        self.assertGreater(with_rotation.details["scale"], scale_without_rotation)
        self.assertAlmostEqual(0.96 / 3.0, with_rotation.details["scale"], places=6)
        for face in scene.objects[obj.id].mesh.uv_maps["UVMap"]:
            for u, v in face:
                self.assertGreaterEqual(u, 0.02 - 1e-8)
                self.assertGreaterEqual(v, 0.02 - 1e-8)
                self.assertLessEqual(u, 0.98 + 1e-8)
                self.assertLessEqual(v, 0.98 + 1e-8)

    def test_default_undo_history_retains_exactly_eighty_operations(self):
        scene = Scene()
        engine = OperationEngine(scene)
        self.assertEqual(80, engine.history_limit)
        for index in range(82):
            engine.execute("create_plane", {"name": f"Plane {index}", "width": 1, "depth": 1})
        self.assertEqual(80, sum(engine.undo() for _ in range(82)))
        self.assertEqual(2, len(scene.objects))

    def test_undo_history_uses_lossless_compression_and_keeps_undo_redo(self):
        scene = Scene()
        obj = scene.add_box("History mesh", (2, 2, 2))
        engine = OperationEngine(scene)
        before = scene.to_dict()
        engine.execute("move_object", {"object_id": obj.id, "delta": (1, 0, 0)})
        after = scene.to_dict()
        raw_size = len(json.dumps(before, separators=(",", ":")).encode("utf-8"))
        raw_size += len(json.dumps(after, separators=(",", ":")).encode("utf-8"))
        self.assertGreater(engine.undo_storage_bytes, 0)
        self.assertLess(engine.undo_storage_bytes, raw_size)
        self.assertTrue(engine.undo())
        self.assertEqual(before, scene.to_dict())
        self.assertTrue(engine.redo())
        self.assertEqual(after, scene.to_dict())

    def test_failed_undo_snapshot_storage_rolls_back_the_scene(self):
        scene = Scene()
        obj = scene.add_box("Recovery test", (2, 2, 2))
        engine = OperationEngine(scene)
        before = scene.to_dict()
        generation = engine.generation
        with patch("nexus_studio.operations._pack_history_state", side_effect=MemoryError("simulated")):
            with self.assertRaisesRegex(OperationError, "undo history could not be stored"):
                engine.execute("move_object", {"object_id": obj.id, "delta": (1, 0, 0)})
        self.assertEqual(before, scene.to_dict())
        self.assertEqual(generation, engine.generation)
        self.assertFalse(engine.undo())

    def test_connected_element_selection_expands_by_shared_edges_and_undoes(self):
        scene = Scene()
        obj = scene.add_mesh("Element selection", MeshData(
            [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0),
             (2, 1, 0), (4, 0, 0), (5, 0, 0), (4.5, 1, 0)],
            [(0, 1, 2, 3), (2, 1, 4), (5, 6, 7)],
        ))
        scene.set_component_selection(obj.id, "face", [0])
        engine = OperationEngine(scene)
        result = engine.execute("select_connected_element", {
            "object_id": obj.id, "face_indices": [0],
        })
        self.assertEqual([0, 1], result.details["face_indices"])
        self.assertEqual([0, 1], scene.selected_face_indices)
        self.assertTrue(engine.undo())
        self.assertEqual([0], scene.selected_face_indices)

    def test_open_border_selection_and_nonmanifold_rejection(self):
        scene = Scene()
        obj = scene.add_plane("Open panel", 2, 1)
        engine = OperationEngine(scene)
        result = engine.execute("select_open_boundaries", {"object_id": obj.id})
        self.assertEqual(4, result.details["selected_count"])
        self.assertEqual("edge", scene.selection_mode)
        self.assertEqual([(0, 1), (0, 3), (1, 2), (2, 3)], scene.selected_edges)
        self.assertTrue(engine.undo())
        self.assertEqual("object", scene.selection_mode)

        nonmanifold = scene.add_mesh("Non-manifold", MeshData(
            [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1)],
            [(0, 1, 2), (1, 0, 3), (0, 1, 4)],
        ))
        before = scene.to_dict()
        with self.assertRaises(OperationError):
            engine.execute("select_open_boundaries", {"object_id": nonmanifold.id})
        self.assertEqual(before, scene.to_dict())

    def test_merge_selected_vertices_preserves_uvs_and_is_reversible(self):
        scene = Scene()
        obj = scene.add_box("Merge fixture", (2, 2, 2))
        scene.create_planar_uv_map(obj.id, "UVMap")
        scene.set_component_selection(obj.id, "vertex", [0, 1])
        engine = OperationEngine(scene)
        before = scene.to_dict()
        result = engine.execute("merge_vertices", {
            "object_id": obj.id, "vertex_indices": [0, 1],
        })
        mesh = scene.objects[obj.id].mesh
        self.assertEqual(7, len(mesh.vertices))
        self.assertEqual(1, result.details["merged_vertices"])
        self.assertEqual((0.0, -1.0, -1.0), mesh.vertices[result.details["survivor_vertex"]])
        self.assertEqual("vertex", scene.selection_mode)
        self.assertEqual([result.details["survivor_vertex"]], scene.selected_vertex_indices)
        self.assertEqual(len(mesh.faces), len(mesh.uv_maps["UVMap"]))
        self.assertTrue(all(len(face) == len(uvs) for face, uvs in zip(mesh.faces, mesh.uv_maps["UVMap"])))
        self.assertEqual(2, sum(len(face) == 3 for face in mesh.faces))
        self.assertTrue(engine.undo())
        self.assertEqual(before, scene.to_dict())

    def test_merge_selected_vertices_rejects_collapsed_polygon_atomically(self):
        scene = Scene()
        obj = scene.add_mesh("Triangle merge fixture", MeshData(
            [(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)],
        ))
        scene.set_component_selection(obj.id, "vertex", [0, 1, 2])
        before = scene.to_dict()
        with self.assertRaises(OperationError):
            OperationEngine(scene).execute("merge_vertices", {
                "object_id": obj.id, "vertex_indices": [0, 1, 2],
            })
        self.assertEqual(before, scene.to_dict())

    def test_bridge_selected_boundary_loops_creates_uv_mapped_manifold_quads_and_undo(self):
        scene = Scene()
        mesh = MeshData(
            [(-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0),
             (-1, -1, 2), (1, -1, 2), (1, 1, 2), (-1, 1, 2)],
            [(0, 3, 2, 1), (4, 5, 6, 7)],
            {"UVMap": [[(0, 0), (0, 1), (1, 1), (1, 0)],
                       [(0, 0), (1, 0), (1, 1), (0, 1)]]},
            "UVMap",
        )
        obj = scene.add_mesh("Bridge fixture", mesh)
        boundary_edges = [(0, 1), (1, 2), (2, 3), (3, 0),
                          (4, 5), (5, 6), (6, 7), (7, 4)]
        scene.set_component_selection(obj.id, "edge", boundary_edges)
        engine = OperationEngine(scene)
        before = scene.to_dict()

        result = engine.execute("bridge_mesh_boundaries", {
            "object_id": obj.id, "edges": boundary_edges,
        })

        self.assertEqual(4, len(result.details["bridge_face_indices"]))
        self.assertEqual("face", scene.selection_mode)
        self.assertEqual(list(result.details["bridge_face_indices"]), scene.selected_face_indices)
        self.assertEqual(len(obj.mesh.faces), len(obj.mesh.uv_maps["UVMap"]))
        edge_uses = {}
        for face in obj.mesh.faces:
            for start, end in zip(face, face[1:] + face[:1]):
                edge_uses.setdefault((min(start, end), max(start, end)), []).append((start, end))
        self.assertTrue(all(len(uses) == 2 and uses[0] == uses[1][::-1]
                            for uses in edge_uses.values()))
        self.assertTrue(engine.undo())
        self.assertEqual(before, scene.to_dict())

    def test_bridge_rejects_unequal_boundary_loops_without_changing_scene(self):
        scene = Scene()
        mesh = MeshData(
            [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0),
             (2, 0, 1), (3, 0, 1), (2.5, 2, 1)],
            [(0, 3, 2, 1), (4, 5, 6)],
        )
        obj = scene.add_mesh("Unequal loop fixture", mesh)
        engine = OperationEngine(scene)
        before = scene.to_dict()
        with self.assertRaises(OperationError):
            engine.execute("bridge_mesh_boundaries", {
                "object_id": obj.id,
                "edges": [(0, 1), (1, 2), (2, 3), (3, 0),
                          (4, 5), (5, 6), (6, 4)],
            })
        self.assertEqual(before, scene.to_dict())

    def test_extrude_boundary_loop_creates_uv_mapped_walls_and_selects_top_edges(self):
        scene = Scene()
        obj = scene.add_plane("Boundary extrusion", 2, 1)
        scene.create_planar_uv_map(obj.id, "UVMap")
        base_edges = [(0, 1), (1, 2), (2, 3), (3, 0)]
        scene.set_component_selection(obj.id, "edge", base_edges)
        engine = OperationEngine(scene)
        before = scene.to_dict()
        result = engine.execute("extrude_boundary_edges", {
            "object_id": obj.id, "edges": base_edges, "delta": (0, 0, 2),
        })
        mesh = scene.objects[obj.id].mesh
        self.assertEqual(8, len(mesh.vertices))
        self.assertEqual(5, len(mesh.faces))
        self.assertEqual(4, len(result.details["side_face_indices"]))
        self.assertEqual(4, len(result.details["top_edges"]))
        self.assertEqual(list(map(tuple, result.details["top_edges"])), scene.selected_edges)
        self.assertEqual(len(mesh.faces), len(mesh.uv_maps["UVMap"]))
        self.assertTrue(all(len(face) == len(uvs) for face, uvs in zip(mesh.faces, mesh.uv_maps["UVMap"])))
        edge_uses = {}
        for face in mesh.faces:
            for start, end in zip(face, face[1:] + face[:1]):
                key = (min(start, end), max(start, end))
                edge_uses.setdefault(key, []).append((start, end))
        self.assertTrue(all(len(edge_uses[tuple(sorted(edge))]) == 2 for edge in base_edges))
        self.assertTrue(all(len(edge_uses[tuple(edge)]) == 1 for edge in result.details["top_edges"]))
        self.assertTrue(all(len(uses) == 1 or (len(uses) == 2 and uses[0] == uses[1][::-1])
                            for uses in edge_uses.values()))
        self.assertTrue(engine.undo())
        self.assertEqual(before, scene.to_dict())

    def test_boundary_extrusion_rejects_open_chains_and_zero_offset(self):
        scene = Scene()
        obj = scene.add_plane("Boundary validation", 2, 1)
        engine = OperationEngine(scene)
        before = scene.to_dict()
        for parameters in (
            {"object_id": obj.id, "edges": [(0, 1), (1, 2)], "delta": (0, 0, 1)},
            {"object_id": obj.id, "edges": [(0, 1), (1, 2), (2, 3), (3, 0)], "delta": (0, 0, 0)},
            {"object_id": obj.id, "edges": [(0, 1), (1, 2), (2, 3), (3, 0)], "delta": (1, 0, 0)},
        ):
            with self.assertRaises(OperationError):
                engine.execute("extrude_boundary_edges", parameters)
            self.assertEqual(before, scene.to_dict())

    def test_edge_subdivision_interpolates_each_uv_map_and_is_reversible(self):
        scene = Scene()
        obj = scene.add_box("Subdivision fixture", (2, 2, 2))
        scene.create_planar_uv_map(obj.id, "UVMap")
        obj.mesh.uv_maps["UVMap"] = [
            [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]
            for _ in obj.mesh.faces
        ]
        obj.mesh.uv_maps["Detail"] = [
            [(2.0, 2.0), (4.0, 2.0), (4.0, 6.0), (2.0, 6.0)]
            for _ in obj.mesh.faces
        ]
        scene.set_component_selection(obj.id, "edge", [(0, 1)])
        engine = OperationEngine(scene)
        before = scene.to_dict()
        result = engine.execute("subdivide_edges", {
            "object_id": obj.id, "edges": [(0, 1)], "segments": 3,
        })
        mesh = scene.objects[obj.id].mesh
        self.assertEqual(10, len(mesh.vertices))
        self.assertEqual(2, len(result.details["created_vertex_indices"]))
        self.assertEqual(3, len(result.details["split_edges"]))
        self.assertEqual(list(map(tuple, result.details["split_edges"])), scene.selected_edges)
        self.assertEqual(28, sum(len(face) for face in mesh.faces))
        self.assertEqual(len(mesh.faces), len(mesh.uv_maps["UVMap"]))
        self.assertEqual(len(mesh.faces), len(mesh.uv_maps["Detail"]))
        self.assertTrue(all(len(face) == len(uvs) for name in mesh.uv_maps
                            for face, uvs in zip(mesh.faces, mesh.uv_maps[name])))
        self.assertEqual(6, len(mesh.faces[0]))
        self.assertAlmostEqual(2.0 / 3.0, mesh.uv_maps["UVMap"][0][-2][1])
        self.assertAlmostEqual(14.0 / 3.0, mesh.uv_maps["Detail"][0][-2][1])
        self.assertTrue(engine.undo())
        self.assertEqual(before, scene.to_dict())

    def test_edge_subdivision_rejects_invalid_selection_and_segment_counts(self):
        scene = Scene()
        obj = scene.add_box("Subdivision validation", (2, 2, 2))
        engine = OperationEngine(scene)
        before = scene.to_dict()
        for edge, segments in (((100, 101), 2), ((0, 1), 1), ((0, 1), 65)):
            with self.assertRaises(OperationError):
                engine.execute("subdivide_edges", {
                    "object_id": obj.id, "edges": [edge], "segments": segments,
                })
            self.assertEqual(before, scene.to_dict())

    def test_concave_polygon_triangulation_preserves_uvs_and_undo(self):
        scene = Scene()
        mesh = MeshData(
            [(0, 0, 0), (2, 0, 0), (2, 2, 0), (1, 1, 0), (0, 2, 0)],
            [(0, 1, 2, 3, 4)],
            {"UVMap": [[(0, 0), (2, 0), (2, 2), (1, 1), (0, 2)]],
             "Detail": [[(0.1, 0.2), (0.7, 0.1), (0.9, 0.8), (0.5, 0.5), (0.2, 0.9)]]},
            "UVMap",
        )
        obj = scene.add_mesh("Concave triangulation", mesh)
        scene.set_component_selection(obj.id, "face", [0])
        engine = OperationEngine(scene)
        before = scene.to_dict()
        result = engine.execute("triangulate_faces", {
            "object_id": obj.id, "face_indices": [0],
        })
        mesh = scene.objects[obj.id].mesh
        indices = result.details["triangulated_faces"]["0"]
        self.assertEqual(3, len(indices))
        self.assertEqual(indices, scene.selected_face_indices)
        self.assertEqual(3, len(mesh.faces))
        self.assertTrue(all(len(face) == 3 for face in mesh.faces))
        self.assertEqual(3, len(mesh.uv_maps["UVMap"]))
        self.assertEqual(3, len(mesh.uv_maps["Detail"]))
        self.assertTrue(all(len(face) == len(uvs) == 3
                            for name in mesh.uv_maps for face, uvs in zip(mesh.faces, mesh.uv_maps[name])))
        twice_area = 0.0
        for face in mesh.faces:
            a, b, c = (mesh.vertices[index] for index in face)
            twice_area += abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]))
        self.assertAlmostEqual(6.0, twice_area)
        self.assertTrue(engine.undo())
        self.assertEqual(before, scene.to_dict())

    def test_triangulation_rejects_self_intersecting_polygon_atomically(self):
        scene = Scene()
        obj = scene.add_mesh("Invalid polygon", MeshData(
            [(0, 0, 0), (3, 2, 0), (0, 3, 0), (2, 0, 0)], [(0, 1, 2, 3)],
        ))
        before = scene.to_dict()
        with self.assertRaises(OperationError):
            OperationEngine(scene).execute("triangulate_faces", {
                "object_id": obj.id, "face_indices": [0],
            })
        self.assertEqual(before, scene.to_dict())

    def test_triangulation_handles_multiple_selected_polygons_in_one_undo_step(self):
        scene = Scene()
        obj = scene.add_mesh("Multi-face triangulation", MeshData(
            [(0, 0, 0), (2, 0, 0), (2, 2, 0), (1, 1, 0), (0, 2, 0),
             (4, 0, 0), (5, 0, 0), (5, 1, 0), (4, 1, 0)],
            [(0, 1, 2, 3, 4), (5, 6, 7, 8)],
            {"UVMap": [[(0, 0), (1, 0), (1, 1), (.5, .5), (0, 1)],
                       [(0, 0), (1, 0), (1, 1), (0, 1)]]},
            "UVMap",
        ))
        scene.set_component_selection(obj.id, "face", [0, 1])
        engine = OperationEngine(scene)
        before = scene.to_dict()
        result = engine.execute("triangulate_faces", {
            "object_id": obj.id, "face_indices": [0, 1],
        })
        self.assertEqual(5, len(scene.objects[obj.id].mesh.faces))
        self.assertEqual(5, result.details["selected_count"])
        self.assertEqual(5, len(scene.selected_face_indices))
        self.assertEqual(5, len(scene.objects[obj.id].mesh.uv_maps["UVMap"]))
        self.assertTrue(engine.undo())
        self.assertEqual(before, scene.to_dict())

    def test_shell_operation_thickens_open_surfaces_and_preserves_uvs_with_undo(self):
        scene = Scene()
        plane = scene.add_plane("Open panel", 2.0, 1.0)
        scene.create_planar_uv_map(plane.id, "UVMap")
        scene.set_component_selection(plane.id, "face", [0])
        scene.save_selection_set("Panel face")
        engine = OperationEngine(scene)
        original = scene.to_dict()
        result = engine.execute("solidify_mesh", {"object_id": plane.id, "thickness": 0.1})
        mesh = scene.objects[plane.id].mesh
        self.assertEqual("object", scene.selection_mode)
        self.assertEqual(8, result.geometry["vertices"])
        self.assertEqual(6, len(mesh.faces))
        self.assertEqual(6, len(mesh.uv_maps["UVMap"]))
        edge_uses = {}
        for face in mesh.faces:
            for start, end in zip(face, face[1:] + face[:1]):
                edge = (min(start, end), max(start, end))
                edge_uses[edge] = edge_uses.get(edge, 0) + 1
        self.assertTrue(all(count == 2 for count in edge_uses.values()))
        self.assertTrue(engine.undo())
        self.assertEqual(original, scene.to_dict())
        engine.execute("solidify_mesh", {"object_id": plane.id, "thickness": 0.1})
        with self.assertRaises(SceneError):
            scene.apply_selection_set("Panel face")

    def test_shell_operation_thickens_closed_surface_without_open_edges(self):
        scene = Scene()
        cube = scene.add_box("Closed shell", (2, 2, 2))
        OperationEngine(scene).execute("solidify_mesh", {"object_id": cube.id, "thickness": 0.1})
        mesh = scene.objects[cube.id].mesh
        self.assertEqual(16, len(mesh.vertices))
        self.assertEqual(12, len(mesh.faces))
        edge_uses = {}
        for face in mesh.faces:
            for start, end in zip(face, face[1:] + face[:1]):
                edge = (min(start, end), max(start, end))
                edge_uses[edge] = edge_uses.get(edge, 0) + 1
            points = [mesh.vertices[index] for index in face]
            nx = ny = nz = 0.0
            for current, following in zip(points, points[1:] + points[:1]):
                nx += (current[1] - following[1]) * (current[2] + following[2])
                ny += (current[2] - following[2]) * (current[0] + following[0])
                nz += (current[0] - following[0]) * (current[1] + following[1])
            self.assertGreater(math.sqrt(nx * nx + ny * ny + nz * nz), 1e-8)
        self.assertEqual({2}, set(edge_uses.values()))

    def test_shell_rejects_inconsistent_winding_without_partial_changes(self):
        scene = Scene()
        obj = scene.add_box("Bad winding", (1, 1, 1))
        obj.mesh.faces[0] = tuple(reversed(obj.mesh.faces[0]))
        engine = OperationEngine(scene)
        before = scene.to_dict()
        with self.assertRaises(OperationError):
            engine.execute("solidify_mesh", {"object_id": obj.id, "thickness": 0.1})
        self.assertEqual(before, scene.to_dict())

    def test_single_segment_bevel_builds_manifold_edges_and_uvs_with_undo(self):
        scene = Scene()
        obj = scene.add_box("Beveled cube", (2, 2, 2))
        scene.create_planar_uv_map(obj.id, "UVMap")
        engine = OperationEngine(scene)
        before = scene.to_dict()
        result = engine.execute("bevel_mesh", {"object_id": obj.id, "width": 0.1})
        mesh = scene.objects[obj.id].mesh
        self.assertEqual(24, len(mesh.vertices))
        self.assertEqual(26, len(mesh.faces))
        self.assertEqual(1, result.details["segments"])
        self.assertEqual(len(mesh.faces), len(mesh.uv_maps["UVMap"]))
        edge_uses = {}
        for face in mesh.faces:
            for start, end in zip(face, face[1:] + face[:1]):
                edge = (min(start, end), max(start, end))
                edge_uses.setdefault(edge, []).append((start, end))
            points = [mesh.vertices[index] for index in face]
            nx = ny = nz = 0.0
            for current, following in zip(points, points[1:] + points[:1]):
                nx += (current[1] - following[1]) * (current[2] + following[2])
                ny += (current[2] - following[2]) * (current[0] + following[0])
                nz += (current[0] - following[0]) * (current[1] + following[1])
            self.assertGreater(math.sqrt(nx * nx + ny * ny + nz * nz), 1e-8)
        self.assertTrue(all(len(uses) == 2 and uses[0] == uses[1][::-1]
                            for uses in edge_uses.values()))
        self.assertTrue(engine.undo())
        self.assertEqual(before, scene.to_dict())

    def test_selected_edge_bevel_preserves_closed_topology_uvs_materials_and_undo(self):
        scene = Scene()
        obj = scene.add_box("Selective bevel", (2.0, 2.0, 2.0))
        scene.create_planar_uv_map(obj.id, "UVMap")
        material = scene.add_material(Material(name="Paint"))
        obj.mesh.face_material_ids = [material.id] * len(obj.mesh.faces)
        edge = sorted(obj.mesh.edges)[0]
        scene.set_component_selection(obj.id, "edge", [edge])
        before = scene.to_dict()
        engine = OperationEngine(scene)
        result = engine.execute("bevel_selected_edges", {
            "object_id": obj.id, "edges": [list(edge)], "width": 0.1, "segments": 2,
        })
        mesh = scene.objects[obj.id].mesh
        self.assertEqual(12, len(mesh.vertices))  # the old corners are gone, with no flap at the ends
        self.assertEqual(8, len(mesh.faces))
        self.assertEqual(len(mesh.faces), len(mesh.uv_maps["UVMap"]))
        self.assertEqual(len(mesh.faces), len(mesh.face_material_ids))
        self.assertTrue(all(material_id == material.id for material_id in mesh.face_material_ids))
        edge_uses = {}
        for face in mesh.faces:
            for start, end in zip(face, face[1:] + face[:1]):
                key = (min(start, end), max(start, end))
                edge_uses.setdefault(key, []).append((start, end))
        self.assertTrue(all(len(uses) == 2 and uses[0] == uses[1][::-1]
                            for uses in edge_uses.values()))
        self.assertEqual([tuple(edge) for edge in result.details["result_edges"]],
                         scene.selected_edges)
        self.assertTrue(engine.undo())
        self.assertEqual(before, scene.to_dict())

    def test_selected_edge_bevel_supports_separate_and_touching_edges(self):
        scene = Scene()
        obj = scene.add_box("Two bevels", (2.0, 2.0, 2.0))
        edges = sorted(obj.mesh.edges)
        result = OperationEngine(scene).execute("bevel_selected_edges", {
            "object_id": obj.id, "edges": [list(edges[0]), list(edges[-1])], "width": 0.1,
        })
        self.assertEqual(12, result.details["vertices"])
        self.assertEqual(8, result.details["faces"])
        scene = Scene()
        obj = scene.add_box("Touching bevels", (2.0, 2.0, 2.0))
        edges = sorted(obj.mesh.edges)
        result = OperationEngine(scene).execute("bevel_selected_edges", {
            "object_id": obj.id, "edges": [list(edges[0]), list(next(
                edge for edge in edges[1:] if set(edge).intersection(edges[0])
            ))], "width": 0.1,
        })
        self.assertEqual(8, result.details["faces"])

    def test_selected_edge_bevel_rejects_open_or_inconsistently_wound_meshes(self):
        scene = Scene()
        panel = scene.add_plane("Open panel", 1.0, 1.0)
        edge = sorted(panel.mesh.edges)[0]
        before = scene.to_dict()
        with self.assertRaisesRegex(OperationError, "polygon on both sides"):
            OperationEngine(scene).execute("bevel_selected_edges", {
                "object_id": panel.id, "edges": [list(edge)], "width": 0.1,
            })
        self.assertEqual(before, scene.to_dict())

        scene = Scene()
        cube = scene.add_box("Bad winding", (2.0, 2.0, 2.0))
        cube.mesh.faces[0] = tuple(reversed(cube.mesh.faces[0]))
        edge = sorted(cube.mesh.edges)[0]
        before = scene.to_dict()
        with self.assertRaisesRegex(OperationError, "consistent polygon winding"):
            OperationEngine(scene).execute("bevel_selected_edges", {
                "object_id": cube.id, "edges": [list(edge)], "width": 0.1,
            })
        self.assertEqual(before, scene.to_dict())

    def test_selected_edge_bevel_handles_common_closed_primitives(self):
        primitives = (
            ("create_box", {"name": "Box", "dimensions": (2, 2, 2)}, 0.1),
            ("create_sphere", {"name": "Sphere", "radius": 1, "segments": 8, "rings": 6}, 0.01),
            ("create_cylinder", {"name": "Cylinder", "radius": 1, "depth": 2, "segments": 8}, 0.01),
            ("create_cone", {"name": "Cone", "radius": 1, "depth": 2, "segments": 8}, 0.01),
            ("create_capsule", {"name": "Capsule", "radius": 0.5, "height": 2,
                                "segments": 8, "hemisphere_rings": 3}, 0.01),
        )
        for operation, parameters, width in primitives:
            with self.subTest(primitive=parameters["name"]):
                scene = Scene()
                engine = OperationEngine(scene)
                object_id = engine.execute(operation, parameters).created_object_ids[0]
                scene.create_planar_uv_map(object_id, "UVMap")
                obj = scene.objects[object_id]
                edge = sorted(obj.mesh.edges)[0]
                result = engine.execute("bevel_selected_edges", {
                    "object_id": object_id, "edges": [list(edge)], "width": width, "segments": 2,
                })
                mesh = obj.mesh
                self.assertEqual(len(mesh.faces), len(mesh.uv_maps["UVMap"]))
                directed = {}
                for face in mesh.faces:
                    for start, end in zip(face, face[1:] + face[:1]):
                        directed.setdefault(tuple(sorted((start, end))), []).append((start, end))
                self.assertTrue(all(len(uses) == 2 and uses[0] == uses[1][::-1]
                                    for uses in directed.values()))

    def test_multi_segment_bevel_builds_curved_manifold_profile_with_uvs_and_undo(self):
        scene = Scene()
        obj = scene.add_box("Rounded cube", (2, 2, 2))
        scene.create_planar_uv_map(obj.id, "UVMap")
        engine = OperationEngine(scene)
        before = scene.to_dict()
        result = engine.execute("bevel_mesh", {
            "object_id": obj.id, "width": 0.1, "segments": 3,
        })
        mesh = scene.objects[obj.id].mesh
        self.assertEqual(3, result.details["segments"])
        # 6 sides, 12 edges of 3 strips, 8 rounded corners of 9 triangles.
        self.assertEqual(6 + 12 * 3 + 8 * 9, len(mesh.faces))
        self.assertEqual(len(mesh.faces), len(mesh.uv_maps["UVMap"]))
        edge_uses = {}
        for face in mesh.faces:
            for start, end in zip(face, face[1:] + face[:1]):
                edge = (min(start, end), max(start, end))
                edge_uses.setdefault(edge, []).append((start, end))
        self.assertTrue(all(len(uses) == 2 and uses[0] == uses[1][::-1]
                            for uses in edge_uses.values()))
        # Intermediate edge-profile vertices bow away from their straight chord.
        linear_first_sample = tuple(
            (2.0 / 3.0) * mesh.vertices[0][axis] + (1.0 / 3.0) * mesh.vertices[8][axis]
            for axis in range(3)
        )
        self.assertGreater(math.dist(mesh.vertices[24], linear_first_sample), 0.01)
        self.assertTrue(engine.undo())
        self.assertEqual(before, scene.to_dict())

    def test_bevel_segment_count_is_validated_without_scene_changes(self):
        scene = Scene()
        obj = scene.add_box("Cube", (2, 2, 2))
        engine = OperationEngine(scene)
        for invalid in (0, 17, True, 1.5):
            before = scene.to_dict()
            with self.subTest(segments=invalid), self.assertRaises(OperationError):
                engine.execute("bevel_mesh", {
                    "object_id": obj.id, "width": 0.1, "segments": invalid,
                })
            self.assertEqual(before, scene.to_dict())

    def test_multi_segment_bevel_supports_closed_primitives(self):
        primitives = (
            ("create_box", {"name": "Box", "dimensions": (2, 2, 2)}),
            ("create_sphere", {"name": "Sphere", "radius": 1, "segments": 12, "rings": 8}),
            ("create_cylinder", {"name": "Cylinder", "radius": 1, "depth": 2, "segments": 12}),
            ("create_cone", {"name": "Cone", "radius": 1, "depth": 2, "segments": 12}),
            ("create_capsule", {"name": "Capsule", "radius": 0.5, "height": 2,
                                "segments": 12, "hemisphere_rings": 4}),
            ("create_torus", {"name": "Torus", "major_radius": 1, "minor_radius": 0.25,
                              "major_segments": 12, "minor_segments": 8}),
        )
        for operation, parameters in primitives:
            with self.subTest(primitive=parameters["name"]):
                scene = Scene()
                engine = OperationEngine(scene)
                created = engine.execute(operation, parameters)
                object_id = created.created_object_ids[0]
                scene.create_planar_uv_map(object_id, "UVMap")
                result = engine.execute("bevel_mesh", {
                    "object_id": object_id, "width": 0.01, "segments": 3,
                })
                self.assertEqual(3, result.details["segments"])
                mesh = scene.objects[object_id].mesh
                self.assertEqual(len(mesh.faces), len(mesh.uv_maps["UVMap"]))
                edge_uses = {}
                for face in mesh.faces:
                    for start, end in zip(face, face[1:] + face[:1]):
                        key = (min(start, end), max(start, end))
                        edge_uses.setdefault(key, []).append((start, end))
                self.assertTrue(all(len(uses) == 2 and uses[0] == uses[1][::-1]
                                    for uses in edge_uses.values()))

    def test_bevel_rejects_open_surface_and_excessive_width_safely(self):
        scene = Scene()
        panel = scene.add_plane("Open panel", 1, 1)
        engine = OperationEngine(scene)
        before = scene.to_dict()
        with self.assertRaises(OperationError):
            engine.execute("bevel_mesh", {"object_id": panel.id, "width": 0.1})
        self.assertEqual(before, scene.to_dict())
        cube = scene.add_box("Small cube", (1, 1, 1))
        before = scene.to_dict()
        with self.assertRaises(OperationError):
            engine.execute("bevel_mesh", {"object_id": cube.id, "width": 0.6})
        self.assertEqual(before, scene.to_dict())

    def test_custom_mesh_operation_is_validated_and_reversible(self):
        scene = Scene()
        engine = OperationEngine(scene)
        vertices = [(0, 0, 0), (1, 0, 0), (0, 0, 1),
                    (0, 1, 0), (1, 1, 0), (0, 1, 1)]
        faces = [(0, 2, 1), (3, 4, 5), (0, 1, 4, 3),
                 (1, 2, 5, 4), (2, 0, 3, 5)]
        result = engine.execute("create_custom_mesh", {
            "name": "Generated text mesh", "vertices": vertices, "faces": faces,
        })
        object_id = result.created_object_ids[0]
        self.assertEqual("Generated text mesh", scene.objects[object_id].name)
        self.assertEqual({"objects": 1, "vertices": 6, "faces": 5}, result.geometry)
        self.assertTrue(engine.undo())
        self.assertNotIn(object_id, scene.objects)
        self.assertTrue(engine.redo())
        self.assertIn(object_id, scene.objects)

    def test_custom_mesh_operation_rolls_back_invalid_geometry(self):
        scene = Scene()
        engine = OperationEngine(scene)
        before = scene.to_dict()
        with self.assertRaises(OperationError):
            engine.execute("create_custom_mesh", {
                "name": "Invalid", "vertices": [(0, 0, 0)], "faces": [(0, 2, 3)],
            })
        self.assertEqual(before, scene.to_dict())

    def test_allowlisted_operations_return_scene_results_and_undo_redo(self):
        scene = Scene()
        engine = OperationEngine(scene)
        result = engine.execute("create_box", {"name": "Wall", "dimensions": (5, 0.3, 3)})
        object_id = result.created_object_ids[0]
        self.assertIn(object_id, scene.objects)
        self.assertEqual(8, result.geometry["vertices"])

        engine.execute("move_object", {"object_id": object_id, "delta": (0, 2, 0)})
        self.assertEqual((0.0, 2.0, 0.0), scene.objects[object_id].position)
        self.assertTrue(engine.undo())
        self.assertEqual((0.0, 0.0, 0.0), scene.objects[object_id].position)
        self.assertTrue(engine.redo())
        self.assertEqual((0.0, 2.0, 0.0), scene.objects[object_id].position)

    def test_duplicate_and_delete_preserve_scene_integrity_and_undo(self):
        scene = Scene()
        source = scene.add_box("Source", (2, 3, 4))
        material = scene.add_material(Material(name="Paint"))
        source.material_id = material.id
        source.parent_id = None
        engine = OperationEngine(scene)
        result = engine.execute("duplicate_object", {
            "object_id": source.id, "name": "Copy", "offset": (5, 0, 0),
        })
        copy_id = result.created_object_ids[0]
        duplicate = scene.objects[copy_id]
        self.assertEqual((5.0, 0.0, 0.0), duplicate.position)
        self.assertEqual(material.id, duplicate.material_id)
        self.assertIsNot(duplicate.mesh, source.mesh)
        duplicate.mesh.vertices[0] = (99, 99, 99)
        self.assertNotEqual(duplicate.mesh.vertices[0], source.mesh.vertices[0])
        duplicate.mesh.vertices[0] = source.mesh.vertices[0]
        self.assertTrue(engine.undo())
        self.assertNotIn(copy_id, scene.objects)
        self.assertTrue(engine.redo())
        self.assertIn(copy_id, scene.objects)

        engine.execute("delete_object", {"object_id": copy_id})
        self.assertNotIn(copy_id, scene.objects)
        self.assertEqual(source.id, scene.active_object_id)
        self.assertTrue(engine.undo())
        self.assertIn(copy_id, scene.objects)

    def test_delete_rejects_protected_objects_and_objects_with_children(self):
        scene = Scene()
        parent = scene.add_box("Parent", (1, 1, 1))
        child = scene.add_box("Child", (1, 1, 1))
        scene.set_parent(child.id, parent.id)
        engine = OperationEngine(scene)
        with self.assertRaisesRegex(OperationError, "child objects"):
            engine.execute("delete_object", {"object_id": parent.id})
        self.assertIn(parent.id, scene.objects)
        engine.protect(child.id, "approved child")
        with self.assertRaisesRegex(OperationError, "protected component"):
            engine.execute("delete_object", {"object_id": child.id})
        self.assertIn(child.id, scene.objects)

    def test_native_primitives_start_without_uvs_and_keep_outward_closed_winding(self):
        scene = Scene()
        engine = OperationEngine(scene)
        plane = engine.execute("create_plane", {"name": "Floor", "width": 8, "depth": 10})
        cylinder = engine.execute("create_cylinder", {
            "name": "Column", "radius": 0.5, "depth": 4, "segments": 12,
        })
        cone = engine.execute("create_cone", {
            "name": "Roof cap", "radius": 2, "depth": 1, "segments": 12,
        })
        torus = engine.execute("create_torus", {
            "name": "Ring", "major_radius": 1.5, "minor_radius": 0.4,
            "major_segments": 16, "minor_segments": 8,
        })
        capsule = engine.execute("create_capsule", {
            "name": "Pillar cap", "radius": 0.5, "height": 3,
            "segments": 16, "hemisphere_rings": 6,
        })
        sphere_capsule = engine.execute("create_capsule", {
            "name": "Round capsule", "radius": 1, "height": 2,
            "segments": 16, "hemisphere_rings": 6,
        })
        sphere = engine.execute("create_sphere", {
            "name": "Finial", "radius": 0.5, "segments": 16, "rings": 8,
        })
        self.assertEqual(4, len(scene.objects[plane.created_object_ids[0]].mesh.vertices))
        self.assertEqual(24, len(scene.objects[cylinder.created_object_ids[0]].mesh.vertices))
        self.assertEqual(13, len(scene.objects[cone.created_object_ids[0]].mesh.vertices))
        self.assertEqual(128, len(scene.objects[torus.created_object_ids[0]].mesh.faces))
        capsule_mesh = scene.objects[capsule.created_object_ids[0]].mesh
        self.assertAlmostEqual(-1.5, min(vertex[2] for vertex in capsule_mesh.vertices))
        self.assertAlmostEqual(1.5, max(vertex[2] for vertex in capsule_mesh.vertices))
        self.assertEqual(16 * (2 * 6), len(scene.objects[sphere_capsule.created_object_ids[0]].mesh.faces))
        for result in (cylinder, cone, torus, capsule, sphere_capsule, sphere):
            mesh = scene.objects[result.created_object_ids[0]].mesh
            mesh.validate()
            self.assertEqual({}, mesh.uv_maps)
            volume = 0.0
            for face in mesh.faces:
                origin = mesh.vertices[face[0]]
                for index in range(1, len(face) - 1):
                    b, c = mesh.vertices[face[index]], mesh.vertices[face[index + 1]]
                    cross = (b[1] * c[2] - b[2] * c[1], b[2] * c[0] - b[0] * c[2], b[0] * c[1] - b[1] * c[0])
                    volume += sum(origin[axis] * cross[axis] for axis in range(3)) / 6.0
            self.assertGreater(volume, 0.0)

    def test_bad_primitive_request_leaves_scene_unchanged(self):
        scene = Scene()
        engine = OperationEngine(scene)
        invalid_requests = (
            ("create_sphere", {"name": "Huge", "radius": 1, "segments": 4096, "rings": 2048}),
            ("create_torus", {
                "name": "Huge", "major_radius": 2, "minor_radius": 0.5,
                "major_segments": 2048, "minor_segments": 2048,
            }),
            ("create_torus", {"name": "Invalid ring", "major_radius": 1, "minor_radius": 1}),
            ("create_capsule", {"name": "Too short", "radius": 1, "height": 1}),
            ("create_capsule", {
                "name": "Too detailed", "radius": 1, "height": 3,
                "segments": 2048, "hemisphere_rings": 1024,
            }),
        )
        for operation_id, parameters in invalid_requests:
            with self.subTest(operation_id=operation_id, parameters=parameters), self.assertRaises(OperationError):
                engine.execute(operation_id, parameters)
        self.assertEqual({}, scene.objects)
        self.assertEqual(0, engine.generation)

    def test_extrude_face_creates_cap_and_side_geometry(self):
        scene = Scene()
        obj = scene.add_box("Tower block", (2, 2, 1))
        scene.create_planar_uv_map(obj.id, "UVMap")
        engine = OperationEngine(scene)
        result = engine.execute("extrude_face", {
            "object_id": obj.id, "face_index": 1, "distance": 2.0,
        })
        extruded = scene.objects[obj.id].mesh
        self.assertEqual(12, len(extruded.vertices))
        self.assertEqual(10, len(extruded.faces))
        self.assertEqual(1, result.details["cap_face_index"])
        self.assertEqual(4, len(result.details["side_face_indices"]))
        self.assertEqual(2.5, max(vertex[2] for vertex in extruded.vertices))
        self.assertEqual(10, len(extruded.uv_maps["UVMap"]))
        self.assertTrue(engine.undo())
        self.assertEqual(8, len(scene.objects[obj.id].mesh.vertices))
        self.assertEqual(6, len(scene.objects[obj.id].mesh.faces))

    def test_inset_face_builds_ring_and_center_and_preserves_uvs(self):
        scene = Scene()
        obj = scene.add_box("Trim panel", (2, 2, 1))
        scene.create_planar_uv_map(obj.id, "UVMap")
        engine = OperationEngine(scene)
        result = engine.execute("inset_face", {
            "object_id": obj.id, "face_index": 1, "amount": 0.25,
        })
        mesh = scene.objects[obj.id].mesh
        self.assertEqual(12, len(mesh.vertices))
        self.assertEqual(10, len(mesh.faces))
        self.assertEqual(4, len(result.details["ring_face_indices"]))
        self.assertEqual(9, result.details["center_face_index"])
        self.assertEqual(10, len(mesh.uv_maps["UVMap"]))
        inner = [mesh.vertices[index] for index in mesh.faces[9]]
        self.assertTrue(all(abs(vertex[2] - 0.5) < 1e-8 for vertex in inner))
        self.assertTrue(all(abs(vertex[0]) <= 0.75 + 1e-8 and abs(vertex[1]) <= 0.75 + 1e-8 for vertex in inner))
        self.assertTrue(engine.undo())
        self.assertEqual(8, len(scene.objects[obj.id].mesh.vertices))

    def test_inset_rejects_concave_and_collapsing_faces_without_partial_change(self):
        concave = MeshData(
            [(0, 0, 0), (2, 0, 0), (1, 1, 0), (2, 2, 0), (0, 2, 0)],
            [(0, 1, 2, 3, 4)],
        )
        before = concave.to_dict()
        with self.assertRaisesRegex(SceneError, "strictly convex"):
            concave.inset_face(0, 0.1)
        self.assertEqual(before, concave.to_dict())
        box = Scene().add_box("Square", (2, 2, 1)).mesh
        before = box.to_dict()
        with self.assertRaises(SceneError):
            box.inset_face(1, 2.0)
        self.assertEqual(before, box.to_dict())

    def test_planar_uv_operation_creates_per_corner_coordinates(self):
        scene = Scene()
        obj = scene.add_box("UV object", (2, 3, 4))
        engine = OperationEngine(scene)
        result = engine.execute("create_planar_uv_map", {
            "object_id": obj.id, "map_name": "Front projection", "axis": "Y",
        })
        mesh = scene.objects[obj.id].mesh
        self.assertEqual("Front projection", mesh.active_uv_map)
        self.assertEqual(24, result.details["uv_loops"])
        self.assertEqual(len(mesh.faces), len(mesh.uv_maps["Front projection"]))
        for face, coordinates in zip(mesh.faces, mesh.uv_maps["Front projection"]):
            self.assertEqual(len(face), len(coordinates))
            self.assertTrue(all(0.0 <= component <= 1.0 for uv in coordinates for component in uv))

    def test_uv_projection_selector_modes_generate_distinct_named_maps(self):
        for projection in ("planar", "box", "cylindrical", "spherical"):
            with self.subTest(projection=projection):
                scene = Scene()
                obj = scene.add_box("Mapped box", (2.0, 3.0, 4.0))
                engine = OperationEngine(scene)
                result = engine.execute("create_planar_uv_map", {
                    "object_id": obj.id, "map_name": f"{projection.title()} Map",
                    "projection": projection, "axis": "Z",
                })
                uv_map = obj.mesh.uv_maps[f"{projection.title()} Map"]
                self.assertEqual(f"{projection.title()} Map", obj.mesh.active_uv_map)
                self.assertEqual(24, result.details["uv_loops"])
                self.assertEqual(len(obj.mesh.faces), len(uv_map))
                self.assertTrue(all(len(face) == len(uvs)
                                    for face, uvs in zip(obj.mesh.faces, uv_map)))
                self.assertTrue(all(math.isfinite(value) for uvs in uv_map
                                    for uv in uvs for value in uv))

    def test_selected_face_uv_transform_leaves_other_polygons_unchanged_and_undoes(self):
        scene = Scene()
        obj = scene.add_box("UV face transform", (2, 2, 2))
        scene.create_planar_uv_map(obj.id, "UVMap")
        scene.set_component_selection(obj.id, "face", [1])
        engine = OperationEngine(scene)
        before = scene.to_dict()
        untouched = [list(face) for index, face in enumerate(obj.mesh.uv_maps["UVMap"]) if index != 1]
        result = engine.execute("transform_uv_faces", {
            "object_id": obj.id, "map_name": "UVMap", "face_indices": [1],
            "scale": (2, 1), "offset": (0.25, -0.1),
        })
        mesh = scene.objects[obj.id].mesh
        self.assertEqual(1, result.details["transformed_faces"])
        self.assertEqual([(-0.25, -0.1), (1.75, -0.1), (1.75, 0.9), (-0.25, 0.9)],
                         mesh.uv_maps["UVMap"][1])
        self.assertEqual(untouched, [list(face) for index, face in enumerate(mesh.uv_maps["UVMap"])
                                    if index != 1])
        self.assertTrue(engine.undo())
        self.assertEqual(before, scene.to_dict())

    def test_set_uv_corner_is_validated_and_reversible(self):
        scene = Scene()
        obj = scene.add_plane("UV corner edit", 2, 1)
        scene.create_planar_uv_map(obj.id, "UVMap")
        engine = OperationEngine(scene)
        before = scene.to_dict()
        engine.execute("set_uv_corner", {
            "object_id": obj.id, "map_name": "UVMap", "face_index": 0,
            "corner_index": 2, "coordinate": (1.25, 0.75),
        })
        self.assertEqual((1.25, 0.75), scene.objects[obj.id].mesh.uv_maps["UVMap"][0][2])
        self.assertTrue(engine.undo())
        self.assertEqual(before, scene.to_dict())
        with self.assertRaises(OperationError):
            engine.execute("set_uv_corner", {
                "object_id": obj.id, "map_name": "UVMap", "face_index": 0,
                "corner_index": 9, "coordinate": (0.5, 0.5),
            })
        self.assertEqual(before, scene.to_dict())

    def test_traditional_material_and_uv_operations_respect_protection(self):
        scene = Scene()
        engine = OperationEngine(scene)
        created = engine.execute("create_material", {
            "name": "Old copper", "diffuse_color": (0.65, 0.32, 0.12, 0.9),
        })
        material_id = created.details["material_id"]
        scene.add_box("Trim", (2, 0.2, 0.2))
        object_id = scene.active_object_id
        scene.create_planar_uv_map(object_id, "UVMap")
        engine.execute("assign_material", {"object_id": object_id, "material_id": material_id})
        for role, asset_id in (
            ("diffuse", "copper-diffuse"), ("bump", "copper-bump"),
            ("normal", "copper-normal"), ("specular", "copper-specular"),
            ("alpha", "copper-alpha"),
        ):
            engine.execute("set_material_map", {
                "material_id": material_id, "role": role, "asset_id": asset_id,
            })
        engine.execute("transform_uv_map", {
            "object_id": object_id, "map_name": "UVMap",
            "scale": (2, 1), "offset": (0.25, 0),
        })
        self.assertIn(-0.25, [uv[0] for face in scene.objects[object_id].mesh.uv_maps["UVMap"] for uv in face])
        self.assertEqual(5, len(scene.materials[material_id].texture_maps))
        engine.protect(material_id, "Approved copper standard")
        with self.assertRaisesRegex(OperationError, "protected"):
            engine.execute("set_material_color", {
                "material_id": material_id, "diffuse_color": (0.1, 0.1, 0.1, 1),
            })

    def test_object_vertex_edge_and_face_selection_persist(self):
        scene = Scene()
        first = scene.add_box("First", (1, 1, 1))
        second = scene.add_box("Second", (1, 1, 1))
        engine = OperationEngine(scene)
        engine.execute("select_objects", {
            "object_ids": [first.id, second.id], "active_object_id": second.id,
        })
        self.assertEqual([first.id, second.id], scene.selected_object_ids)
        engine.execute("select_components", {
            "object_id": first.id, "mode": "vertex", "indices": [0, 7],
        })
        self.assertEqual([0, 7], scene.selected_vertex_indices)
        engine.execute("select_components", {
            "object_id": first.id, "mode": "edge", "indices": [[0, 1]],
        })
        self.assertEqual([(0, 1)], scene.selected_edges)
        engine.execute("select_components", {
            "object_id": first.id, "mode": "face", "indices": [1, 3],
        })
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "selection.nexus"
            save_scene_project(path, name="Selection", scene=scene)
            reopened = load_scene_project(path).scene
        self.assertEqual("face", reopened.selection_mode)
        self.assertEqual(first.id, reopened.component_object_id)
        self.assertEqual([1, 3], reopened.selected_face_indices)

    def test_named_object_and_component_selection_sets_round_trip_and_invert(self):
        scene = Scene()
        first = scene.add_box("First", (1, 1, 1))
        second = scene.add_box("Second", (1, 1, 1))
        third = scene.add_box("Third", (1, 1, 1))
        engine = OperationEngine(scene)
        engine.execute("select_objects", {"object_ids": [first.id, second.id],
                                          "active_object_id": second.id})
        engine.execute("save_selection_set", {"name": "Building shell"})
        engine.execute("invert_selection", {})
        self.assertEqual([third.id], scene.selected_object_ids)
        engine.execute("apply_selection_set", {"name": "Building shell"})
        self.assertEqual([first.id, second.id], scene.selected_object_ids)
        self.assertEqual(second.id, scene.active_object_id)

        engine.execute("select_components", {"object_id": first.id, "mode": "face", "indices": [0, 3]})
        engine.execute("save_selection_set", {"name": "Front faces"})
        engine.execute("invert_selection", {})
        self.assertEqual(4, len(scene.selected_face_indices))
        engine.execute("apply_selection_set", {"name": "Front faces"})
        self.assertEqual([0, 3], scene.selected_face_indices)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "selection-sets.nexus"
            save_scene_project(path, name="Named selections", scene=scene)
            reopened = load_scene_project(path).scene
        self.assertEqual(scene.selection_sets, reopened.selection_sets)

    def test_component_selection_set_refuses_changed_topology(self):
        scene = Scene()
        obj = scene.add_box("Mesh", (1, 1, 1))
        scene.set_component_selection(obj.id, "face", [0])
        scene.save_selection_set("Face")
        obj.mesh.faces[0] = tuple(reversed(obj.mesh.faces[0]))
        with self.assertRaises(SceneError):
            scene.apply_selection_set("Face")

    def test_invalid_component_selection_is_atomic(self):
        scene = Scene()
        obj = scene.add_box("Mesh", (1, 1, 1))
        engine = OperationEngine(scene)
        before = scene.to_dict()
        with self.assertRaises(OperationError):
            engine.execute("select_components", {
                "object_id": obj.id, "mode": "vertex", "indices": [99],
            })
        self.assertEqual(before, scene.to_dict())

    def test_protection_and_generation_guard_reject_stale_edits(self):
        scene = Scene()
        obj = scene.add_box("Approved roof", (4, 4, 1))
        engine = OperationEngine(scene)
        engine.protect(obj.id)
        with self.assertRaisesRegex(OperationError, "protected"):
            engine.execute("move_object", {"object_id": obj.id, "delta": (0, 0, 1)})
        generation = engine.generation
        engine.unprotect(obj.id)
        engine.execute("move_object", {"object_id": obj.id, "delta": (0, 0, 1)})
        with self.assertRaisesRegex(OperationError, "Scene changed"):
            engine.execute(
                "move_object", {"object_id": obj.id, "delta": (1, 0, 0)},
                expected_generation=generation,
            )

    def test_component_protection_survives_scene_serialization(self):
        scene = Scene()
        obj = scene.add_box("Approved front", (4, 1, 3))
        engine = OperationEngine(scene)
        engine.protect(obj.id, "Approved front elevation")
        reopened = Scene.from_dict(scene.to_dict())
        self.assertEqual("Approved front elevation", reopened.protected_components[obj.id])
        loaded_engine = OperationEngine(reopened)
        with self.assertRaisesRegex(OperationError, "protected"):
            loaded_engine.execute("move_object", {"object_id": obj.id, "delta": (1, 0, 0)})

    def test_protection_is_enforced_against_registered_handler_changes(self):
        scene = Scene()
        obj = scene.add_box("Approved roof", (4, 4, 1))
        engine = OperationEngine(scene)
        engine.protect(obj.id)

        def faulty_handler(target_scene, _parameters):
            target_scene.objects[obj.id].name = "Changed behind the guard"
            return (), {}

        engine.register_operation("faulty_test", set(), set(), (), faulty_handler)
        with self.assertRaisesRegex(OperationError, "protected component"):
            engine.execute("faulty_test", {})
        self.assertEqual("Approved roof", scene.objects[obj.id].name)

    def test_batch_failure_rolls_back_prior_operations(self):
        scene = Scene()
        obj = scene.add_box("Existing", (1, 1, 1))
        engine = OperationEngine(scene)
        before = scene.to_dict()
        with self.assertRaises(OperationError):
            engine.execute_batch((
                OperationRequest("move_object", {"object_id": obj.id, "delta": (3, 0, 0)}),
                OperationRequest("move_vertex", {"object_id": obj.id, "vertex_index": 999, "delta": (1, 0, 0)}),
            ))
        self.assertEqual(before, scene.to_dict())
        self.assertEqual(0, engine.generation)
        self.assertFalse(engine.undo())

    def test_cancelled_batch_and_out_of_band_edit_are_safe(self):
        scene = Scene()
        obj = scene.add_box("Existing", (1, 1, 1))
        engine = OperationEngine(scene)
        cancelled = threading.Event()
        cancelled.set()
        with self.assertRaisesRegex(OperationError, "cancelled"):
            engine.execute_batch((OperationRequest("move_object", {
                "object_id": obj.id, "delta": (1, 0, 0),
            }),), cancel_event=cancelled)
        self.assertEqual((0.0, 0.0, 0.0), scene.objects[obj.id].position)

        engine.execute("move_object", {"object_id": obj.id, "delta": (1, 0, 0)})
        scene.move_object(obj.id, (0, 1, 0))
        with self.assertRaisesRegex(OperationError, "outside the operation engine"):
            engine.undo()

    def test_rotation_undo_survives_selection_changes_and_preserves_selection(self):
        scene = Scene()
        first = scene.add_box("Rotated", (1, 1, 1))
        second = scene.add_box("Selection target", (1, 1, 1))
        engine = OperationEngine(scene)
        engine.execute("rotate_object", {
            "object_id": first.id, "delta_degrees": (0.0, 0.0, 45.0),
        })
        scene.set_object_selection([second.id], second.id)

        self.assertTrue(engine.undo())
        self.assertEqual((0.0, 0.0, 0.0), scene.objects[first.id].rotation_degrees)
        self.assertEqual([second.id], scene.selected_object_ids)
        self.assertEqual(second.id, scene.active_object_id)
        self.assertTrue(engine.redo())
        self.assertEqual((0.0, 0.0, 45.0), scene.objects[first.id].rotation_degrees)
        self.assertEqual([second.id], scene.selected_object_ids)

    def test_recovery_checkpoint_restore_and_atomic_file_round_trip(self):
        scene = Scene()
        obj = scene.add_box("Foundation", (10, 10, 1))
        manager = RecoveryManager()
        engine = OperationEngine(scene, recovery=manager)
        checkpoint = manager.create(scene, "Foundation approved", protected=True)
        engine.execute("move_object", {"object_id": obj.id, "delta": (0, 0, 5)})
        engine.restore_checkpoint(checkpoint.checkpoint_id)
        self.assertEqual((0.0, 0.0, 0.0), scene.objects[obj.id].position)
        self.assertEqual("Foundation approved", manager.get(checkpoint.checkpoint_id).name)
        with self.assertRaisesRegex(OperationError, "cannot be deleted"):
            manager.delete(checkpoint.checkpoint_id)

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "milestone.recovery.json"
            manager.write(checkpoint.checkpoint_id, path)
            reopened = RecoveryManager().load_file(path)
            self.assertEqual(checkpoint.sha256, reopened.sha256)
            envelope = json.loads(path.read_text(encoding="utf-8"))
            envelope["checkpoint"]["sha256"] = "0" * 64
            path.write_text(json.dumps(envelope), encoding="utf-8")
            with self.assertRaisesRegex(OperationError, "integrity check"):
                RecoveryManager().load_file(path)

    def test_unregistered_and_malformed_operations_are_rejected(self):
        engine = OperationEngine(Scene())
        with self.assertRaisesRegex(OperationError, "not registered"):
            engine.execute("run_python", {"code": "pass"})
        with self.assertRaisesRegex(OperationError, "Unsupported parameters"):
            engine.execute("create_box", {"name": "Box", "dimensions": (1, 1, 1), "script": ""})

    def test_scene_mutations_are_confined_to_engine_owner_thread(self):
        scene = Scene()
        obj = scene.add_box("Threaded", (1, 1, 1))
        engine = OperationEngine(scene)
        errors = []

        def mutate_from_worker():
            try:
                engine.execute("move_object", {"object_id": obj.id, "delta": (1, 0, 0)})
            except OperationError as exc:
                errors.append(str(exc))

        worker = threading.Thread(target=mutate_from_worker)
        worker.start()
        worker.join()
        self.assertTrue(errors)
        self.assertIn("owner thread", errors[0])
        self.assertEqual((0.0, 0.0, 0.0), scene.objects[obj.id].position)


@unittest.skipUnless(
    importlib.util.find_spec("manifold3d") and importlib.util.find_spec("numpy"),
    "mesh Boolean kernel dependencies are not installed in this interpreter",
)
class StandaloneRiggingTests(unittest.TestCase):
    def _bound_rig(self):
        scene = Scene()
        mesh = scene.add_box("Rigged box", (2, 2, 2))
        engine = OperationEngine(scene)
        result = engine.execute("create_skeleton", {"name": "Test Rig"})
        skeleton_id = result.details["skeleton_id"]
        root_id = result.details["root_bone_id"]
        child = engine.execute("add_bone", {
            "skeleton_id": skeleton_id, "name": "Arm", "head": (0, 0, 1),
            "tail": (1, 0, 1), "parent_id": root_id,
        }).details["bone_id"]
        engine.execute("bind_mesh_to_skeleton", {"object_id": mesh.id, "skeleton_id": skeleton_id})
        return scene, mesh.id, engine, skeleton_id, root_id, child

    def test_skeleton_hierarchy_rejects_missing_parents_cycles_and_degenerate_bones(self):
        scene = Scene()
        rig = scene.create_skeleton("Hierarchy")
        root = rig.bones[0]
        child = scene.add_bone(rig.id, "Child", (0, 0, 1), (0, 1, 1), root.id)
        scene.validate()
        child.parent_id = child.id
        with self.assertRaisesRegex(SceneError, "cycle"):
            scene.validate()
        child.parent_id = "00000000-0000-0000-0000-000000000000"
        with self.assertRaisesRegex(SceneError, "missing parent"):
            scene.validate()
        child.parent_id = root.id
        with self.assertRaisesRegex(SceneError, "different"):
            scene.add_bone(rig.id, "Point", (1, 1, 1), (1, 1, 1), root.id)

    def test_binding_and_vertex_weight_assignments_normalize_and_validate(self):
        scene, object_id, engine, skeleton_id, root_id, child_id = self._bound_rig()
        engine.execute("set_vertex_bone_weight", {
            "object_id": object_id, "skeleton_id": skeleton_id, "bone_id": root_id,
            "vertex_indices": [0, 1], "weight": 0.4,
        })
        binding = scene.objects[object_id].skin_binding
        self.assertEqual({root_id: 1.0}, binding.weights[0])
        engine.execute("set_vertex_bone_weight", {
            "object_id": object_id, "skeleton_id": skeleton_id, "bone_id": child_id,
            "vertex_indices": [0, 1], "weight": 0.25,
        })
        self.assertAlmostEqual(0.75, binding.weights[0][root_id])
        self.assertAlmostEqual(0.25, binding.weights[0][child_id])
        self.assertAlmostEqual(1.0, sum(binding.weights[0].values()))
        before = scene.to_dict()
        for invalid in (
            {"weight": 1.1, "vertex_indices": [0]},
            {"weight": 0.5, "vertex_indices": [len(binding.weights)]},
            {"weight": 0.5, "vertex_indices": [0, 0]},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(OperationError):
                engine.execute("set_vertex_bone_weight", {
                    "object_id": object_id, "skeleton_id": skeleton_id, "bone_id": child_id, **invalid,
                })
            self.assertEqual(before, scene.to_dict())

    def test_translation_pose_deforms_weighted_vertices_and_undo_redo_restore(self):
        scene, object_id, engine, skeleton_id, _root_id, child_id = self._bound_rig()
        engine.execute("set_vertex_bone_weight", {
            "object_id": object_id, "skeleton_id": skeleton_id, "bone_id": child_id,
            "vertex_indices": [0, 2], "weight": 1.0,
        })
        rest = list(scene.objects[object_id].skin_binding.rest_vertices)
        before = scene.to_dict()
        result = engine.execute("pose_bone_translation", {
            "skeleton_id": skeleton_id, "bone_id": child_id,
            "translation": (0.0, 0.0, 0.5), "object_ids": [object_id],
        })
        self.assertEqual(2, result.details["affected_vertices"])
        self.assertEqual(rest[0][2] + 0.5, scene.objects[object_id].mesh.vertices[0][2])
        self.assertEqual(rest[1], scene.objects[object_id].mesh.vertices[1])
        posed = scene.to_dict()
        self.assertTrue(engine.undo())
        self.assertEqual(before, scene.to_dict())
        self.assertTrue(engine.redo())
        self.assertEqual(posed, scene.to_dict())

    def test_rotation_pose_deforms_about_joint_pivot_and_is_undoable(self):
        scene, object_id, engine, skeleton_id, root_id, _child_id = self._bound_rig()
        engine.execute("set_vertex_bone_weight", {
            "object_id": object_id, "skeleton_id": skeleton_id, "bone_id": root_id,
            "vertex_indices": [0], "weight": 1.0,
        })
        rest = scene.objects[object_id].skin_binding.rest_vertices[0]
        before = scene.to_dict()
        engine.execute("pose_bone_transform", {
            "skeleton_id": skeleton_id, "bone_id": root_id,
            "translation": (0.0, 0.0, 0.0), "rotation_degrees": (0.0, 0.0, 90.0),
            "object_ids": [object_id],
        })
        posed = scene.objects[object_id].mesh.vertices[0]
        expected = (-rest[1], rest[0], rest[2])
        for actual, reference in zip(posed, expected):
            self.assertAlmostEqual(reference, actual, places=6)
        pose_state = scene.to_dict()
        self.assertTrue(engine.undo())
        self.assertEqual(before, scene.to_dict())
        self.assertTrue(engine.redo())
        self.assertEqual(pose_state, scene.to_dict())

    def test_classic_avatar_skeleton_auto_weights_and_rigged_collada(self):
        scene = Scene()
        mesh = scene.add_box("Avatar garment", (0.3, 0.4, 0.6))
        engine = OperationEngine(scene)
        created = engine.execute("create_avatar_skeleton", {"name": "Classic Avatar"})
        skeleton_id = created.details["skeleton_id"]
        rig = scene.skeletons[skeleton_id]
        self.assertEqual("opensim_sl_classic_26", rig.profile_id)
        self.assertEqual(26, len(rig.bones))
        self.assertEqual("mPelvis", rig.bones[0].name)
        self.assertEqual("mPelvis", next(bone.name for bone in rig.bones if bone.id == rig.bones[1].parent_id))
        engine.execute("bind_mesh_to_skeleton", {"object_id": mesh.id, "skeleton_id": skeleton_id})
        result = engine.execute("auto_weight_mesh", {"object_id": mesh.id, "skeleton_id": skeleton_id})
        self.assertEqual(len(mesh.mesh.vertices), result.details["weighted_vertices"])
        for row in scene.objects[mesh.id].skin_binding.weights:
            self.assertGreaterEqual(len(row), 1)
            self.assertLessEqual(len(row), 4)
            self.assertAlmostEqual(1.0, sum(row.values()), places=7)
        scene.validate()
        report = rigged_collada_preflight(scene, scene.objects[mesh.id])
        self.assertTrue(report["structural_checks_passed"])
        self.assertEqual(26, report["joint_count"])
        self.assertEqual(len(mesh.mesh.vertices), report["weighted_vertex_count"])
        with tempfile.TemporaryDirectory() as directory:
            path = export_collada(Path(directory) / "avatar-garment.dae", scene, (mesh.id,))
            root = ET.parse(path).getroot()
        ns = {"c": "http://www.collada.org/2005/11/COLLADASchema"}
        skin = root.find(".//c:controller/c:skin", ns)
        self.assertIsNotNone(skin)
        self.assertEqual("#geometry-0", skin.get("source"))
        names = skin.find("c:source/c:Name_array", ns)
        joint_names = names.text.split()
        self.assertEqual(report["mesh_joint_count"], len(joint_names))
        self.assertLessEqual(len(joint_names), 110)
        weights_source = next(source for source in skin.findall("c:source", ns)
                              if source.find("c:float_array", ns) is not None
                              and source.get("id", "").startswith("weights-"))
        weights = [float(value) for value in weights_source.find("c:float_array", ns).text.split()]
        vertex_weights = skin.find("c:vertex_weights", ns)
        counts = [int(value) for value in vertex_weights.find("c:vcount", ns).text.split()]
        pairs = [int(value) for value in vertex_weights.find("c:v", ns).text.split()]
        self.assertEqual(len(mesh.mesh.vertices), len(counts))
        self.assertEqual(2 * sum(counts), len(pairs))
        cursor = 0
        for count in counts:
            row = pairs[cursor:cursor + 2 * count]
            self.assertTrue(all(0 <= joint < len(joint_names) for joint in row[::2]))
            self.assertAlmostEqual(1.0, sum(weights[index] for index in row[1::2]), places=6)
            cursor += 2 * count
        inverse_binds = [float(value) for value in next(
            source for source in skin.findall("c:source", ns)
            if source.get("id", "").startswith("bind-matrices-")
        ).find("c:float_array", ns).text.split()]
        self.assertEqual(len(joint_names) * 16, len(inverse_binds))
        controller_instance = root.find(".//c:instance_controller", ns)
        self.assertIsNotNone(controller_instance)
        self.assertEqual("#joint-0-0", controller_instance.find("c:skeleton", ns).text)
        self.assertGreaterEqual(len(root.findall(".//c:node[@type='JOINT']", ns)), len(joint_names))
        self.assertEqual(26, len(CLASSIC_JOINTS))
        classic_heads = {name: head for name, _parent, head, _tail in CLASSIC_JOINTS}
        for index, name in enumerate(joint_names):
            matrix = inverse_binds[index * 16:(index + 1) * 16]
            head = classic_heads[name]
            for actual, expected in zip((matrix[3], matrix[7], matrix[11]), head):
                self.assertAlmostEqual(-expected, actual, places=6)
            self.assertEqual([1.0, 1.0, 1.0, 1.0], [matrix[i] for i in (0, 5, 10, 15)])

    def test_rigged_dae_preflight_rejects_unweighted_vertices_and_nonclassic_profiles(self):
        scene = Scene()
        mesh = scene.add_box("Unweighted garment", (0.2, 0.2, 0.2))
        rig = scene.create_classic_avatar_skeleton()
        scene.bind_mesh(mesh.id, rig.id)
        with self.assertRaisesRegex(ColladaExportError, "every vertex"):
            rigged_collada_preflight(scene, scene.objects[mesh.id])
        scene.auto_weight_mesh(mesh.id)
        scene.skeletons[rig.id].profile_id = "custom"
        with self.assertRaisesRegex(ColladaExportError, "Classic Avatar profile"):
            rigged_collada_preflight(scene, scene.objects[mesh.id])

    def test_bento_export_uses_per_mesh_joint_palette_not_total_skeleton_size(self):
        import uuid
        from nexus_studio.rigging import Bone, SkinBinding

        scene = Scene()
        mesh = scene.add_box("Bento hand mesh", (0.2, 0.2, 0.2))
        rig = scene.create_classic_avatar_skeleton("Imported Bento")
        rig.profile_id = "imported_avastar_bento"
        pelvis = next(bone for bone in rig.bones if bone.name == "mPelvis")
        tail = Bone(str(uuid.uuid4()), "mTail1", pelvis.id, (0.0, 0.0, 1.0), (0.0, 0.0, 1.1))
        rig.bones.append(tail)
        for index in range(112):
            rig.bones.append(Bone(
                str(uuid.uuid4()), f"UnusedControl{index}", pelvis.id,
                (0.0, 0.0, 1.0), (0.0, 0.0, 1.01), use_deform=False, is_control=True,
            ))
        scene.bind_mesh(mesh.id, rig.id)
        scene.objects[mesh.id].skin_binding = SkinBinding(
            rig.id, list(mesh.mesh.vertices), [{tail.id: 1.0} for _ in mesh.mesh.vertices]
        )
        rig.validate()
        scene.validate()

        report = rigged_collada_preflight(scene, scene.objects[mesh.id], "sl_bento")
        self.assertEqual(139, report["joint_count"])
        self.assertEqual(1, report["mesh_joint_count"])
        self.assertEqual(["mTail1"], report["joint_names"])
        with tempfile.TemporaryDirectory() as directory:
            path = export_collada(Path(directory) / "bento.dae", scene, (mesh.id,), target_profile="sl_bento")
            root = ET.parse(path).getroot()
        ns = {"c": "http://www.collada.org/2005/11/COLLADASchema"}
        self.assertEqual("mTail1", root.find(".//c:skin/c:source/c:Name_array", ns).text)
        self.assertEqual(2, len(root.findall(".//c:node[@type='JOINT']", ns)))

    def test_bento_profile_checks_exported_ancestor_names(self):
        import uuid
        from nexus_studio.rigging import Bone, SkinBinding

        scene = Scene()
        mesh = scene.add_box("Bento accessory", (0.1, 0.1, 0.1))
        rig = scene.create_classic_avatar_skeleton("Imported custom-parent rig")
        rig.profile_id = "imported_bento"
        pelvis = next(bone for bone in rig.bones if bone.name == "mPelvis")
        unsupported_parent = Bone(str(uuid.uuid4()), "UnrecognizedRootHelper", pelvis.id,
                                  (0.0, 0.0, 1.0), (0.0, 0.0, 1.1),
                                  use_deform=False, is_control=True)
        child = Bone(str(uuid.uuid4()), "mTail1", unsupported_parent.id,
                     (0.0, 0.0, 1.0), (0.0, 0.0, 1.1))
        rig.bones.extend((unsupported_parent, child))
        scene.bind_mesh(mesh.id, rig.id)
        scene.objects[mesh.id].skin_binding = SkinBinding(
            rig.id, list(mesh.mesh.vertices), [{child.id: 1.0} for _ in mesh.mesh.vertices]
        )
        scene.validate()
        with self.assertRaisesRegex(ColladaExportError, "UnrecognizedRootHelper"):
            rigged_collada_preflight(scene, scene.objects[mesh.id], "sl_bento")

    def test_fitted_mesh_profile_accepts_collision_volume_joint_and_reports_it(self):
        import uuid
        from nexus_studio.rigging import Bone, SkinBinding

        scene = Scene()
        mesh = scene.add_box("Fitted shirt", (0.2, 0.2, 0.2))
        rig = scene.create_classic_avatar_skeleton("Fitted rig")
        rig.profile_id = "imported_fitted_mesh"
        pelvis = next(bone for bone in rig.bones if bone.name == "mPelvis")
        belly = Bone(str(uuid.uuid4()), "BELLY", pelvis.id, (0.0, 0.0, 1.1), (0.0, 0.0, 1.2))
        rig.bones.append(belly)
        scene.bind_mesh(mesh.id, rig.id)
        scene.objects[mesh.id].skin_binding = SkinBinding(
            rig.id, list(mesh.mesh.vertices), [{belly.id: 1.0} for _ in mesh.mesh.vertices]
        )
        scene.validate()
        report = rigged_collada_preflight(scene, scene.objects[mesh.id], "sl_fitted")
        self.assertEqual(["BELLY"], report["collision_volume_joint_names"])
        fitted = report["fitted_mesh_compatibility"]
        self.assertEqual(["BELLY"], fitted["weighted_collision_volume_joint_names"])
        self.assertFalse(fitted["legacy_surface_morphs_evaluated"])
        self.assertFalse(fitted["viewer_shape_parity_verified"])
        self.assertTrue(fitted["collision_bones_optional_per_mesh"])
        self.assertGreater(fitted["supported_collision_effect_parameter_count"], 0)
        self.assertGreater(fitted["collision_effects_reaching_mesh_count"], 0)
        self.assertTrue(any("do not establish viewer shape parity" in warning for warning in fitted["warnings"]))
        with self.assertRaisesRegex(ColladaExportError, "not in the Second Life Classic/Bento name set"):
            rigged_collada_preflight(scene, scene.objects[mesh.id], "sl_bento")

    def test_fitted_report_identifies_active_shape_effects_not_weighted_by_this_mesh(self):
        import uuid
        from nexus_studio.rigging import Bone, SkinBinding
        scene = Scene()
        mesh = scene.add_box("Fitted belly panel", (0.2, 0.2, 0.2))
        rig = scene.create_classic_avatar_skeleton("Fitted rig")
        rig.profile_id = "imported_fitted_mesh"
        pelvis = next(bone for bone in rig.bones if bone.name == "mPelvis")
        belly = Bone(str(uuid.uuid4()), "BELLY", pelvis.id, (0.0, 0.0, 1.1), (0.0, 0.0, 1.2))
        rig.bones.append(belly)
        scene.bind_mesh(mesh.id, rig.id)
        scene.objects[mesh.id].skin_binding = SkinBinding(
            rig.id, list(mesh.mesh.vertices), [{belly.id: 1.0} for _ in mesh.mesh.vertices]
        )
        scene.set_avatar_shape(rig.id, {"104": 1.0, "999999": 4.0}, "female")
        report = rigged_collada_preflight(scene, scene.objects[mesh.id], "sl_fitted")
        fitted = report["fitted_mesh_compatibility"]
        active = next(item for item in fitted["active_collision_effects"] if item["id"] == "104")
        self.assertIn("BELLY", active["weighted_collision_volume_effects"])
        self.assertIn("PELVIS", active["missing_skeleton_collision_volume_effects"])
        self.assertEqual([{"id": "999999", "labels": [], "value": 4.0,
                           "reason": "preserved shape value has no supported native rig/collision effect"}],
                         fitted["unhandled_active_shape_parameters"])
        self.assertTrue(any("preserved but not evaluated" in warning for warning in report["warnings"]))

    def test_fitted_mesh_does_not_require_unused_collision_bones(self):
        import uuid
        from nexus_studio.rigging import Bone, SkinBinding

        scene = Scene()
        mesh = scene.add_box("Fitted sleeve", (0.2, 0.2, 0.2))
        rig = scene.create_classic_avatar_skeleton("Fitted rig")
        rig.profile_id = "imported_fitted_mesh"
        pelvis = next(bone for bone in rig.bones if bone.name == "mPelvis")
        upper_arm = Bone(str(uuid.uuid4()), "L_UPPER_ARM", pelvis.id,
                         (0.0, 0.0, 1.1), (0.0, 0.0, 1.2))
        rig.bones.append(upper_arm)
        scene.bind_mesh(mesh.id, rig.id)
        scene.objects[mesh.id].skin_binding = SkinBinding(
            rig.id, list(mesh.mesh.vertices), [{upper_arm.id: 1.0} for _ in mesh.mesh.vertices]
        )
        report = rigged_collada_preflight(scene, scene.objects[mesh.id], "sl_fitted")
        self.assertEqual(["L_UPPER_ARM"], report["collision_volume_joint_names"])
        self.assertNotIn("missing_collision_bones", report)
        self.assertTrue(report["fitted_mesh_compatibility"]["collision_bones_optional_per_mesh"])
        self.assertTrue(report["structural_checks_passed"])

    def test_fitted_report_names_missing_shape_effect_bones_without_inventing_them(self):
        import uuid
        from nexus_studio.rigging import Bone, SkinBinding

        scene = Scene()
        mesh = scene.add_box("Fitted top", (0.2, 0.2, 0.2))
        rig = scene.create_classic_avatar_skeleton("Fitted rig")
        rig.profile_id = "imported_fitted_mesh"
        pelvis = next(bone for bone in rig.bones if bone.name == "mPelvis")
        pec = Bone(str(uuid.uuid4()), "LEFT_PEC", pelvis.id,
                   (0.0, 0.0, 1.1), (0.0, 0.0, 1.2))
        rig.bones.append(pec)
        scene.bind_mesh(mesh.id, rig.id)
        scene.objects[mesh.id].skin_binding = SkinBinding(
            rig.id, list(mesh.mesh.vertices), [{pec.id: 1.0} for _ in mesh.mesh.vertices]
        )
        scene.set_avatar_shape(rig.id, {"634": 1.0}, "female")
        report = rigged_collada_preflight(scene, scene.objects[mesh.id], "sl_fitted")
        fitted = report["fitted_mesh_compatibility"]
        self.assertIn("RIGHT_PEC", fitted["supported_collision_volume_names_absent_from_skeleton"])
        effect = next(item for item in fitted["active_collision_effects"] if item["id"] == "634")
        self.assertIn("RIGHT_PEC", effect["missing_skeleton_collision_volume_effects"])
        self.assertEqual(["LEFT_PEC"], effect["weighted_collision_volume_effects"])

    def test_fitted_preflight_rejects_invalid_collision_weights(self):
        import uuid
        from nexus_studio.rigging import Bone, SkinBinding

        scene = Scene()
        mesh = scene.add_box("Invalid fitted mesh", (0.2, 0.2, 0.2))
        rig = scene.create_classic_avatar_skeleton("Fitted rig")
        rig.profile_id = "imported_fitted_mesh"
        pelvis = next(bone for bone in rig.bones if bone.name == "mPelvis")
        belly = Bone(str(uuid.uuid4()), "BELLY", pelvis.id, (0, 0, 1), (0, 0, 1.1))
        rig.bones.append(belly)
        scene.bind_mesh(mesh.id, rig.id)
        binding = SkinBinding(rig.id, list(mesh.mesh.vertices), [{belly.id: 1.0} for _ in mesh.mesh.vertices])
        binding.weights[0][belly.id] = -0.25
        scene.objects[mesh.id].skin_binding = binding
        with self.assertRaisesRegex(ColladaExportError, "invalid skeleton or skin weights"):
            rigged_collada_preflight(scene, scene.objects[mesh.id], "sl_fitted")

    def test_shared_skeleton_exports_distinct_palettes_for_each_mesh(self):
        import uuid
        from nexus_studio.rigging import Bone, SkinBinding

        scene = Scene()
        body = scene.add_box("Body", (0.2, 0.2, 0.2))
        accessory = scene.add_box("Hand accessory", (0.1, 0.1, 0.1))
        rig = scene.create_classic_avatar_skeleton("Shared Bento rig")
        rig.profile_id = "imported_bento"
        pelvis = next(bone for bone in rig.bones if bone.name == "mPelvis")
        tail = Bone(str(uuid.uuid4()), "mTail1", pelvis.id, (0, 0, 1), (0, 0, 1.1))
        hand = Bone(str(uuid.uuid4()), "mHandIndex1Left", pelvis.id, (0, 0, 1), (0, 0, 1.1))
        rig.bones.extend((tail, hand))
        for item, bone in ((body, tail), (accessory, hand)):
            scene.bind_mesh(item.id, rig.id)
            scene.objects[item.id].skin_binding = SkinBinding(
                rig.id, list(item.mesh.vertices), [{bone.id: 1.0} for _ in item.mesh.vertices]
            )
        scene.validate()
        with tempfile.TemporaryDirectory() as directory:
            path = export_collada(Path(directory) / "shared.dae", scene, (body.id, accessory.id),
                                  target_profile="sl_bento")
            root = ET.parse(path).getroot()
        ns = {"c": "http://www.collada.org/2005/11/COLLADASchema"}
        joint_arrays = [item.text.split() for item in root.findall(".//c:controller/c:skin/c:source/c:Name_array", ns)]
        self.assertEqual([["mTail1"], ["mHandIndex1Left"]], joint_arrays)
        controllers = root.findall(".//c:instance_controller", ns)
        self.assertEqual(2, len(controllers))
        self.assertEqual(controllers[0].find("c:skeleton", ns).text, controllers[1].find("c:skeleton", ns).text)

    def test_export_rejects_over_110_weighted_joints_without_reducing_weights(self):
        import uuid
        from nexus_studio.rigging import Bone, SkinBinding

        scene = Scene()
        mesh = scene.add_box("High-joint garment", (0.2, 0.2, 0.2))
        mesh.mesh = MeshData([(float(i), 0.0, 0.0) for i in range(28)], [tuple(range(28))])
        rig = scene.create_classic_avatar_skeleton("Custom high-joint rig")
        rig.profile_id = "custom"
        pelvis = next(bone for bone in rig.bones if bone.name == "mPelvis")
        active = []
        for index in range(111):
            bone = Bone(str(uuid.uuid4()), f"CustomJoint{index}", pelvis.id,
                        (0.0, 0.0, 1.0), (0.0, 0.0, 1.1))
            rig.bones.append(bone)
            active.append(bone)
        scene.bind_mesh(mesh.id, rig.id)
        rows = []
        cursor = 0
        for vertex in range(28):
            count = min(4, len(active) - cursor)
            row = {bone.id: 1.0 / count for bone in active[cursor:cursor + count]}
            cursor += count
            rows.append(row)
        scene.objects[mesh.id].skin_binding = SkinBinding(rig.id, list(mesh.mesh.vertices), rows)
        scene.validate()
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "preserve-me.dae"
            destination.write_text("existing output", encoding="utf-8")
            with self.assertRaisesRegex(ColladaExportError, "111 joints actually influence this mesh"):
                export_collada(destination, scene, (mesh.id,), target_profile="opensim_custom")
            self.assertEqual("existing output", destination.read_text(encoding="utf-8"))

    def test_export_uses_source_inverse_bind_and_full_rest_rotation(self):
        import uuid
        from nexus_studio.rigging import Bone, SkinBinding

        scene = Scene()
        mesh = scene.add_box("Transformed rig mesh", (0.2, 0.2, 0.2))
        rig = scene.create_classic_avatar_skeleton("Matrix rig")
        rig.profile_id = "custom"
        root_bone = next(bone for bone in rig.bones if bone.name == "mPelvis")
        root_bone.rest_matrix = ((0.0, -1.0, 0.0, 2.0), (1.0, 0.0, 0.0, 3.0),
                                 (0.0, 0.0, 1.0, 4.0), (0.0, 0.0, 0.0, 1.0))
        root_bone.inverse_bind_matrix = ((0.0, 1.0, 0.0, -3.0), (-1.0, 0.0, 0.0, 2.0),
                                         (0.0, 0.0, 1.0, -4.0), (0.0, 0.0, 0.0, 1.0))
        scene.bind_mesh(mesh.id, rig.id)
        scene.objects[mesh.id].skin_binding = SkinBinding(
            rig.id, list(mesh.mesh.vertices), [{root_bone.id: 1.0} for _ in mesh.mesh.vertices]
        )
        scene.validate()
        with tempfile.TemporaryDirectory() as directory:
            path = export_collada(Path(directory) / "matrix.dae", scene, (mesh.id,), target_profile="opensim_custom")
            root = ET.parse(path).getroot()
        ns = {"c": "http://www.collada.org/2005/11/COLLADASchema"}
        bind = root.find(".//c:skin/c:source[@id='bind-matrices-0']/c:float_array", ns)
        values = [float(value) for value in bind.text.split()]
        self.assertEqual([0.0, 1.0, 0.0, -3.0, -1.0, 0.0, 0.0, 2.0], values[:8])
        root_joint = root.find(".//c:node[@sid='mPelvis']/c:matrix", ns)
        self.assertEqual([0.0, -1.0, 0.0, 2.0, 1.0, 0.0, 0.0, 3.0],
                         [float(value) for value in root_joint.text.split()][:8])

    def test_collada_export_refuses_unresolved_imported_skin_without_touching_destination(self):
        from nexus_studio.rigging import UnresolvedSkinData

        scene = Scene()
        mesh = scene.add_box("Unresolved garment", (0.2, 0.2, 0.2))
        mesh.unresolved_skin = UnresolvedSkinData(
            [["mPelvis"]], [{0: 1.0} for _ in mesh.mesh.vertices],
            "Source group map needs explicit review.", "Source rig",
        )
        scene.validate()
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "garment.dae"
            destination.write_bytes(b"existing user data")
            with self.assertRaisesRegex(ColladaExportError, "unresolved skin data"):
                export_collada(destination, scene, (mesh.id,))
            self.assertEqual(b"existing user data", destination.read_bytes())

    def test_invalid_operations_roll_back_and_protected_mesh_or_skeleton_reject_edits(self):
        scene, object_id, engine, skeleton_id, root_id, child_id = self._bound_rig()
        before = scene.to_dict()
        with self.assertRaises(OperationError):
            engine.execute("add_bone", {
                "skeleton_id": skeleton_id, "name": "Orphan", "head": (0, 0, 0),
                "tail": (0, 1, 0), "parent_id": "00000000-0000-0000-0000-000000000000",
            })
        self.assertEqual(before, scene.to_dict())
        engine.protect(object_id, "Approved mesh")
        with self.assertRaisesRegex(OperationError, "protected component"):
            engine.execute("set_vertex_bone_weight", {
                "object_id": object_id, "skeleton_id": skeleton_id, "bone_id": root_id,
                "vertex_indices": [0], "weight": 1.0,
            })
        engine.unprotect(object_id)
        engine.protect(skeleton_id, "Approved rig")
        with self.assertRaisesRegex(OperationError, "protected component"):
            engine.execute("pose_bone_translation", {
                "skeleton_id": skeleton_id, "bone_id": child_id,
                "translation": (1, 0, 0), "object_ids": [object_id],
            })

    def test_unbind_keeps_the_current_mesh_and_is_undoable(self):
        scene, object_id, engine, skeleton_id, _root_id, child_id = self._bound_rig()
        engine.execute("set_vertex_bone_weight", {
            "object_id": object_id, "skeleton_id": skeleton_id, "bone_id": child_id,
            "vertex_indices": [0], "weight": 1.0,
        })
        engine.execute("pose_bone_translation", {
            "skeleton_id": skeleton_id, "bone_id": child_id,
            "translation": (0.25, 0.0, 0.0), "object_ids": [object_id],
        })
        posed_geometry = list(scene.objects[object_id].mesh.vertices)
        engine.execute("unbind_mesh_from_skeleton", {"object_id": object_id, "skeleton_id": skeleton_id})
        self.assertEqual(posed_geometry, scene.objects[object_id].mesh.vertices)
        self.assertIsNone(scene.objects[object_id].skin_binding)
        self.assertIsNone(scene.skeletons[skeleton_id].mesh_object_id)
        self.assertTrue(engine.undo())
        self.assertIsNotNone(scene.objects[object_id].skin_binding)
        self.assertEqual(posed_geometry, scene.objects[object_id].mesh.vertices)

    def test_nexus_round_trip_preserves_rig_weights_mesh_material_and_embedded_asset(self):
        scene, object_id, engine, skeleton_id, _root_id, child_id = self._bound_rig()
        material = engine.execute("create_material", {"name": "Fabric"}).details["material_id"]
        engine.execute("assign_material", {"object_id": object_id, "material_id": material})
        engine.execute("set_material_map", {
            "material_id": material, "role": "diffuse", "asset_id": "fabric-image",
        })
        engine.execute("set_vertex_bone_weight", {
            "object_id": object_id, "skeleton_id": skeleton_id, "bone_id": child_id,
            "vertex_indices": [0, 1, 2], "weight": 1.0,
        })
        engine.execute("pose_bone_translation", {
            "skeleton_id": skeleton_id, "bone_id": child_id,
            "translation": (0.0, 0.25, 0.0), "object_ids": [object_id],
        })
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "rigged.nexus"
            save_scene_project(path, name="Rigged", scene=scene, assets={"fabric-image": b"test image"},
                               media_types={"fabric-image": "image/png"})
            reopened = load_scene_project(path)
            recovered_asset = reopened.metadata.read_asset("fabric-image").decode()
        self.assertEqual(scene.to_dict(), reopened.scene.to_dict())
        self.assertEqual("test image", recovered_asset)
        self.assertEqual(scene.objects[object_id].mesh.vertices, reopened.scene.objects[object_id].mesh.vertices)
        self.assertEqual(scene.objects[object_id].skin_binding.weights,
                         reopened.scene.objects[object_id].skin_binding.weights)

    def test_malformed_skeleton_and_skin_data_are_rejected(self):
        scene, object_id, _engine, skeleton_id, _root_id, _child_id = self._bound_rig()
        malformed = scene.to_dict()
        malformed["skeletons"][0]["bones"][0]["parent_id"] = malformed["skeletons"][0]["bones"][0]["id"]
        with self.assertRaisesRegex(SceneError, "cycle"):
            Scene.from_dict(malformed)
        malformed = scene.to_dict()
        malformed["objects"][0]["skin_binding"]["weights"][0] = {"00000000-0000-0000-0000-000000000000": 1.0}
        with self.assertRaisesRegex(SceneError, "missing bone"):
            Scene.from_dict(malformed)
        malformed = scene.to_dict()
        # The multi-mesh rig schema permits a missing legacy singular alias;
        # reject an alias that conflicts with the authoritative binding list.
        malformed["skeletons"][0]["mesh_object_id"] = "00000000-0000-0000-0000-000000000000"
        with self.assertRaisesRegex(SceneError, "inconsistent"):
            Scene.from_dict(malformed)


class BooleanMeshTests(unittest.TestCase):
    @staticmethod
    def _pair():
        scene = Scene()
        target = scene.add_box("Target", (2, 2, 2))
        cutter = scene.add_box("Cutter", (2, 2, 2))
        target.position = (10, 0, 0)
        cutter.position = (11, 0, 0)
        engine = OperationEngine(scene)
        for obj in (target, cutter):
            engine.execute("create_planar_uv_map", {
                "object_id": obj.id, "map_name": "UVMap", "projection": "box",
            })
        return scene, target, cutter, engine

    def test_boolean_operations_preserve_uv_manifold_topology_and_target_transform(self):
        for mode, expected_volume in (("union", 12.0), ("difference", 4.0), ("intersection", 4.0)):
            with self.subTest(mode=mode):
                scene, target, cutter, engine = self._pair()
                before = scene.to_dict()
                result = engine.execute("boolean_mesh", {
                    "target_id": target.id, "cutter_id": cutter.id, "operation": mode,
                })
                self.assertAlmostEqual(expected_volume, result.details["volume"], places=7)
                self.assertEqual(target.id, result.details["target_id"])
                self.assertEqual(cutter.id, result.details["cutter_id"])
                self.assertFalse(result.details["removed_cutter"])
                self.assertEqual((10, 0, 0), scene.objects[target.id].position)
                self.assertIn(cutter.id, scene.objects)
                mesh = scene.objects[target.id].mesh
                self.assertTrue(mesh.faces)
                self.assertTrue(all(len(face) == 3 for face in mesh.faces))
                self.assertIn("UVMap", mesh.uv_maps)
                self.assertEqual(len(mesh.faces), len(mesh.uv_maps["UVMap"]))
                self.assertTrue(all(math.isfinite(value) for face in mesh.uv_maps["UVMap"]
                                    for uv in face for value in uv))
                edge_uses = {}
                for face in mesh.faces:
                    for start, end in zip(face, face[1:] + face[:1]):
                        edge = (min(start, end), max(start, end))
                        edge_uses.setdefault(edge, []).append((start, end))
                self.assertTrue(all(len(uses) == 2 and uses[0] == uses[1][::-1]
                                    for uses in edge_uses.values()))
                self.assertTrue(engine.undo())
                self.assertEqual(before, scene.to_dict())

    def test_boolean_can_remove_cutter_explicitly_and_undo_restores_both_objects(self):
        scene, target, cutter, engine = self._pair()
        before = scene.to_dict()
        result = engine.execute("boolean_mesh", {
            "target_id": target.id, "cutter_id": cutter.id, "operation": "difference",
            "remove_cutter": True,
        })
        self.assertTrue(result.details["removed_cutter"])
        self.assertNotIn(cutter.id, scene.objects)
        self.assertEqual([target.id], scene.selected_object_ids)
        self.assertTrue(engine.undo())
        self.assertEqual(before, scene.to_dict())

    def test_boolean_respects_object_transforms_and_preserves_target_material(self):
        scene, target, cutter, engine = self._pair()
        target.scale = (2.0, 1.0, 1.0)
        target.rotation_degrees = (0.0, 0.0, 90.0)
        cutter.rotation_degrees = (0.0, 0.0, 90.0)
        cutter.scale = (-1.0, 1.0, 1.0)
        cutter.position = (10.0, 2.0, 0.0)
        target_material = scene.add_material(Material(name="Walnut", diffuse_color=(0.3, 0.15, 0.07, 1.0)))
        cutter_material = scene.add_material(Material(name="Stone", diffuse_color=(0.5, 0.5, 0.5, 1.0)))
        target.material_id = target_material.id
        cutter.material_id = cutter_material.id
        result = engine.execute("boolean_mesh", {
            "target_id": target.id, "cutter_id": cutter.id, "operation": "union",
        })
        self.assertAlmostEqual(20.0, result.details["volume"], places=7)
        self.assertEqual(target_material.id, scene.objects[target.id].material_id)
        self.assertEqual("Each surface keeps the material it had before.",
                         result.details["material_policy"])
        self.assertIn(cutter_material.id, scene.materials)

    def test_protected_cutter_can_be_used_read_only_but_not_removed(self):
        scene, target, cutter, engine = self._pair()
        engine.protect(cutter.id, "Approved cutting template")
        engine.execute("boolean_mesh", {
            "target_id": target.id, "cutter_id": cutter.id, "operation": "difference",
        })
        self.assertIn(cutter.id, scene.objects)
        self.assertTrue(engine.undo())
        before = scene.to_dict()
        with self.assertRaisesRegex(OperationError, "Protected"):
            engine.execute("boolean_mesh", {
                "target_id": target.id, "cutter_id": cutter.id, "operation": "difference",
                "remove_cutter": True,
            })
        self.assertEqual(before, scene.to_dict())

    def test_boolean_rejects_invalid_or_empty_results_without_scene_changes(self):
        scene, target, cutter, engine = self._pair()
        before = scene.to_dict()
        with self.assertRaisesRegex(OperationError, "different mesh objects"):
            engine.execute("boolean_mesh", {
                "target_id": target.id, "cutter_id": target.id, "operation": "union",
            })
        with self.assertRaisesRegex(OperationError, "empty"):
            scene.objects[cutter.id].position = (30, 0, 0)
            before = scene.to_dict()
            engine.execute("boolean_mesh", {
                "target_id": target.id, "cutter_id": cutter.id, "operation": "intersection",
            })
        self.assertEqual(before, scene.to_dict())

        scene = Scene()
        target = scene.add_box("Target", (2, 2, 2))
        cutter = scene.add_plane("Open cutter", 2, 2)
        engine = OperationEngine(scene)
        before = scene.to_dict()
        with self.assertRaises(OperationError):
            engine.execute("boolean_mesh", {
                "target_id": target.id, "cutter_id": cutter.id, "operation": "union",
            })
        self.assertEqual(before, scene.to_dict())


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "standalone Qt dependencies are not installed")
class UvDiffusePreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PySide6.QtWidgets import QApplication
        from nexus_studio.uv_editor_canvas import UVEditorCanvas

        cls.app = QApplication.instance() or QApplication([])
        cls.canvas_type = UVEditorCanvas

    @staticmethod
    def _png(color):
        from PySide6.QtCore import QBuffer, QIODevice
        from PySide6.QtGui import QColor, QImage

        image = QImage(8, 8, QImage.Format.Format_RGBA8888)
        image.fill(QColor(*color))
        buffer = QBuffer()
        if not buffer.open(QIODevice.OpenModeFlag.WriteOnly) or not image.save(buffer, "PNG"):
            raise AssertionError("Could not create the UV preview fixture image")
        payload = bytes(buffer.data())
        buffer.close()
        return payload

    def test_diffuse_preview_decodes_caches_and_reports_missing_assets(self):
        from types import SimpleNamespace
        from nexus_studio.scene import Material, Scene

        scene = Scene()
        obj = scene.add_plane("Textured plane", 1, 1)
        material = scene.add_material(Material(name="Diffuse"))
        material.texture_maps["diffuse"] = "asset:red"
        obj.material_id = material.id
        window = SimpleNamespace(scene=scene, _project_assets={"asset:red": self._png((255, 32, 32, 255))})
        canvas = self.canvas_type(window)
        image, error = canvas._diffuse_preview(obj)
        self.assertIsNone(error)
        self.assertIsNotNone(image)
        self.assertEqual((8, 8), (image.width(), image.height()))
        cached, error = canvas._diffuse_preview(obj)
        self.assertIsNone(error)
        self.assertEqual(image.cacheKey(), cached.cacheKey())
        window._project_assets = {}
        image, error = canvas._diffuse_preview(obj)
        self.assertIsNone(image)
        self.assertIn("not embedded", error)
        canvas.close()

    def test_uv_canvas_draws_diffuse_image_and_respects_preview_toggle(self):
        from types import SimpleNamespace
        from PySide6.QtGui import QColor, QImage
        from nexus_studio.scene import Material, Scene

        scene = Scene()
        obj = scene.add_plane("UV preview plane", 1, 1)
        OperationEngine(scene).execute("create_planar_uv_map", {
            "object_id": obj.id, "map_name": "UVMap", "projection": "planar",
        })
        material = scene.add_material(Material(name="Diffuse"))
        material.texture_maps["diffuse"] = "asset:red"
        obj.material_id = material.id
        canvas = self.canvas_type(SimpleNamespace(
            scene=scene, _project_assets={"asset:red": self._png((255, 32, 32, 255))},
        ))
        canvas.resize(400, 400)
        target = QImage(canvas.size(), QImage.Format.Format_RGBA8888)
        target.fill(QColor(0, 0, 0, 0))
        canvas.render(target)
        enabled = target.pixelColor(120, 120)
        self.assertGreater(enabled.red(), enabled.blue() * 2)
        canvas.show_diffuse_texture = False
        canvas.update()
        target.fill(QColor(0, 0, 0, 0))
        canvas.render(target)
        disabled = target.pixelColor(120, 120)
        self.assertLess(disabled.red(), enabled.red())
        canvas.close()

    def test_uv_canvas_can_inspect_normal_map_as_raw_image(self):
        from types import SimpleNamespace
        from PySide6.QtWidgets import QComboBox
        from nexus_studio.scene import Material, Scene

        scene = Scene()
        obj = scene.add_plane("Normal map inspection", 1, 1)
        material = scene.add_material(Material(name="Normal", texture_maps={"normal": "asset:normal"}))
        obj.material_id = material.id
        role = QComboBox()
        role.addItem("Diffuse", "diffuse")
        role.addItem("Normal", "normal")
        role.setCurrentIndex(1)
        canvas = self.canvas_type(SimpleNamespace(
            scene=scene, _project_assets={"asset:normal": self._png((128, 128, 255, 255))},
            material_map_role=role,
        ))
        image, error = canvas._material_map_preview(obj)
        self.assertIsNone(error)
        self.assertIsNotNone(image)
        self.assertEqual((128, 128, 255, 255), image.pixelColor(0, 0).getRgb())
        canvas.close()


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "standalone Qt dependencies are not installed")
class DesktopShellWiringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PySide6.QtCore import QSettings, Qt
        from PySide6.QtWidgets import (
            QApplication, QCheckBox, QComboBox, QDialog, QPushButton, QSpinBox, QTabWidget, QTextBrowser,
            QToolBar,
        )

        cls.app = QApplication.instance() or QApplication([])
        cls.push_button_class = QPushButton
        cls.checkbox_class = QCheckBox
        cls.combo_class = QComboBox
        cls.dialog_class = QDialog
        cls.spin_class = QSpinBox
        cls.tab_widget_class = QTabWidget
        cls.text_browser_class = QTextBrowser
        cls.toolbar_class = QToolBar
        cls.qt = Qt
        cls.qsettings_class = QSettings
        cls.settings_dir = tempfile.TemporaryDirectory()
        cls.settings_counter = 0

    @classmethod
    def tearDownClass(cls):
        cls.settings_dir.cleanup()

    def _new_window(self, settings=None):
        from nexus_studio.qt_app import NexusMainWindow

        if settings is None:
            type(self).settings_counter += 1
            path = Path(type(self).settings_dir.name) / f"session-{type(self).settings_counter}.ini"
            settings = type(self).qsettings_class(str(path), type(self).qsettings_class.Format.IniFormat)
        with patch("nexus_studio.qt_app.QSettings", return_value=settings):
            return NexusMainWindow()

    def test_main_window_docks_and_nexus_project_round_trip(self):
        from nexus_studio.scene_project import load_scene_project
        window = self._new_window()
        # Context actions mark scene selection dirty; this wiring test does not
        # exercise the interactive discard confirmation.
        window._confirm_discard = lambda: True
        try:
            self.assertIn("Nexus Studio", window.windowTitle())
            self.assertEqual("Command", window.command_dock.windowTitle())
            self.assertEqual("Scene Explorer", window.explorer_dock.windowTitle())
            self.assertEqual("Nyx", window.alice_dock.windowTitle())
            # The first object name stays so saved window layouts still find the panel.
            self.assertEqual("NexusDockAlice", window.alice_dock.objectName())
            self.assertEqual("NexusDockCommandPanel", window.command_dock.objectName())
            self.assertEqual("Nexus", window.nexus_dock.windowTitle())
            self.assertEqual({window.command_dock, window.nexus_dock}, set(window.tabifiedDockWidgets(window.alice_dock)))
            self.assertIn("subdivision", [window.modifier_type.itemData(index)
                                            for index in range(window.modifier_type.count())])
            quick_access = {action.text() for action in window.quick_access_toolbar.actions()}
            self.assertTrue({"Undo", "Redo", "Rotate", "Scale", "Isolate",
                             "Knife Cut", "Loop Cut"}
                            <= quick_access)
            toolbars = window.findChildren(self.toolbar_class)
            self.assertEqual(["NexusQuickAccessToolbar"], [toolbar.objectName() for toolbar in toolbars])
            self.assertTrue(all(toolbar.orientation() == self.qt.Orientation.Horizontal for toolbar in toolbars))
            self.assertIn("QMenuBar::item:selected", window.styleSheet())
            self.assertIn("QMenu::item:selected", window.styleSheet())
            self.assertIsNotNone(window.snap_toggle.parent())
            button_labels = {button.text() for button in window.findChildren(self.push_button_class)}
            self.assertIn("Create Editable Line", button_labels)
            self.assertIn("Bevel Selected Edges", button_labels)
            self.assertIn("Knife Cut Selected Polygon", button_labels)
            self.assertIn("Insert Quad Loop Cut", button_labels)
            self.assertEqual(
                ["Create", "Modify", "UV / Materials", "Hierarchy", "Motion", "Display", "Utilities", "Avatar"],
                [window.command_dock.widget().tabText(index)
                 for index in range(window.command_dock.widget().count())],
            )

            obj = window.scene.add_box("OpenSim house", (20.0, 25.0, 8.0))
            window.create_assign_fabric()
            fabric_material = window.scene.materials[window.scene.objects[obj.id].material_id]
            fabric_asset = fabric_material.texture_maps["diffuse"]
            self.assertIn(fabric_asset, window._project_assets)
            self.assertEqual("image/png", window._project_media_types[fabric_asset])
            self.assertTrue(fabric_material.name.endswith("Cotton Weave"))
            menu = window.object_context_menu(obj.id)
            menu_actions = {action.text(): action for action in menu.actions()}
            self.assertIn("Save as Selection Set…", menu_actions)
            self.assertIn("Rename…", menu_actions)
            self.assertIn("Delete Object", menu_actions)
            menu_actions["Convert to Editable Poly"].trigger()
            self.assertEqual("face", window.scene.selection_mode)
            self.assertEqual("Modify", window.command_tabs.tabText(window.command_tabs.currentIndex()))
            self.assertGreaterEqual(window.command_dock.minimumWidth(), 220)
            with patch("nexus_studio.qt_app.QInputDialog.getText", return_value=("House Parts", True)):
                window.create_selection_set_for_object(obj.id)
            self.assertEqual([obj.id], window.scene.selection_sets["House Parts"]["object_ids"])
            obj.mesh.uv_maps["UVMap"] = [[(0.0, 0.0)] * len(face) for face in obj.mesh.faces]
            obj.mesh.active_uv_map = "UVMap"
            window.layout.set_visible_count(1)
            window._sync_active_view_control()
            window.active_view_combo.setCurrentIndex(window.active_view_combo.findData("right"))
            self.assertEqual("right", window.layout.viewports[3].view_type)
            self.assertEqual("orthographic", window.layout.viewports[3].projection)
            window.layout.set_visible_count(4)
            window.display_unit = "cm"
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "house.nexus"
                self.assertTrue(window._save_to(path))
                reopened = load_scene_project(path)
            self.assertEqual("cm", reopened.display_unit)
            self.assertEqual(4, reopened.viewport_layout.visible_count)
            self.assertEqual(["OpenSim house"], [item.name for item in reopened.scene.objects.values()])
            saved = next(iter(reopened.scene.objects.values()))
            self.assertEqual("UVMap", saved.mesh.active_uv_map)
            self.assertEqual(len(saved.mesh.faces), len(saved.mesh.uv_maps["UVMap"]))
        finally:
            window.close()

    def test_avatar_tab_exposes_rigging_and_routes_weight_pose_through_operations(self):
        window = self._new_window()
        window._confirm_discard = lambda: True
        try:
            window.command_tabs.setCurrentIndex(7)
            buttons = {button.text() for button in window.findChildren(self.push_button_class)}
            self.assertTrue({"Create Custom Skeleton", "Create Classic Avatar Skeleton (26 joints)",
                             "Add Bone", "Bind Active Mesh", "Unbind Active Mesh",
                             "Assign to Selected Vertices", "Auto Weight Bound Mesh", "Apply Bone Pose",
                             "Validate Rigged DAE"} <= buttons)
            self.assertEqual(2, [window.command_tabs.tabText(i) for i in range(window.command_tabs.count())].index("UV / Materials"))
            window.rig_name.setText("UI Rig")
            window.create_skeleton()
            skeleton_id = window.rig_skeleton_combo.currentData()
            root_id = window.rig_bone_combo.currentData()
            mesh = window._run("create_box", {"name": "UI mesh", "dimensions": (2, 2, 2)})
            object_id = mesh.created_object_ids[0]
            window.refresh_scene()
            window.bind_active_mesh()
            window.scene.set_component_selection(object_id, "vertex", [0, 1])
            window.refresh_scene()
            window.assign_rig_weight()
            self.assertEqual({root_id: 1.0}, window.scene.objects[object_id].skin_binding.weights[0])
            window.rig_pose_translation[2].setValue(0.5)
            before_z = window.scene.objects[object_id].mesh.vertices[0][2]
            window.pose_active_bone()
            self.assertAlmostEqual(before_z + 0.5, window.scene.objects[object_id].mesh.vertices[0][2])
            self.assertTrue(window.engine.undo())
            self.assertAlmostEqual(before_z, window.scene.objects[object_id].mesh.vertices[0][2])
            window.create_avatar_skeleton()
            avatar = window.scene.skeletons[window.rig_skeleton_combo.currentData()]
            self.assertEqual("opensim_sl_classic_26", avatar.profile_id)
            self.assertEqual(26, len(avatar.bones))
            def item_count(item):
                return 1 + sum(item_count(item.child(index)) for index in range(item.childCount()))
            root_item = window.rig_hierarchy_tree.topLevelItem(0)
            self.assertEqual(26, item_count(root_item))
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_fitted_preflight_ui_exposes_collision_and_shape_limitations(self):
        import uuid
        from nexus_studio.rigging import Bone, SkinBinding

        window = self._new_window()
        try:
            mesh = window.scene.add_box("UI fitted mesh", (0.2, 0.2, 0.2))
            rig = window.scene.create_classic_avatar_skeleton("UI fitted rig")
            rig.profile_id = "imported_fitted_mesh"
            pelvis = next(bone for bone in rig.bones if bone.name == "mPelvis")
            belly = Bone(str(uuid.uuid4()), "BELLY", pelvis.id, (0, 0, 1), (0, 0, 1.1))
            rig.bones.append(belly)
            window.scene.bind_mesh(mesh.id, rig.id)
            window.scene.objects[mesh.id].skin_binding = SkinBinding(
                rig.id, list(mesh.mesh.vertices), [{belly.id: 1.0} for _ in mesh.mesh.vertices]
            )
            window.scene.active_object_id = mesh.id
            label = "Second Life Fitted Mesh (collision-volume joints)"
            with patch("nexus_studio.qt_app.QInputDialog.getItem", return_value=(label, True)):
                report = window.preflight_active_rig()
            self.assertIsNotNone(report)
            tooltip = window.rig_status.toolTip()
            self.assertIn("Weighted collision-volume joints: BELLY", tooltip)
            self.assertIn("Legacy avatar surface morphs evaluated: no", tooltip)
            self.assertIn("Viewer/grid shape parity verified: no", tooltip)
            self.assertIn("optional unless an active shape effect needs them", tooltip)
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_shading_is_in_top_toolbar_and_live_mesh_target_settings_persist(self):
        window = self._new_window()
        window._confirm_discard = lambda: True
        try:
            self.assertIs(window.shading.parent(), window.quick_access_toolbar)
            self.assertIs(window.display_menu_button.parent(), window.quick_access_toolbar)
            self.assertEqual(
                ["Show Grid", "Edged Faces (F4)", "X-Ray (Alt+X)", "Show Selection Overlays", "Show Reference Pictures",
                 "Use Scene Lights", "",
                 "Hide Selected Objects", "Isolate", "Unhide All Objects", "", "Freeze Selected Objects",
                 "Unfreeze All Objects", "Show Frozen in Gray"],
                [action.text() for action in window.display_menu.actions()],
            )
            self.assertTrue(window.grid_display_action.isCheckable())
            self.assertTrue(window.overlay_display_action.isCheckable())
            self.assertIn("Display", [window.command_tabs.tabText(index)
                                       for index in range(window.command_tabs.count())])
            state = window._active_view()
            original_grid = state.grid_visible
            window.grid_display_action.setChecked(not original_grid)
            self.assertEqual(not original_grid, state.grid_visible)
            window.grid_display_action.setChecked(original_grid)
            original_overlays = state.overlays_visible
            window.overlay_display_action.setChecked(not original_overlays)
            self.assertEqual(not original_overlays, state.overlays_visible)
            window.overlay_display_action.setChecked(original_overlays)
            self.assertEqual("Current Viewer grid", window.live_mesh_grid_label.text())
            window.live_mesh_grid_label.setText("Northern Lights Grid")
            window.live_mesh_viewer_port.setValue(17656)
            window._save_live_mesh_preferences()
            self.assertEqual("Northern Lights Grid",
                             window.settings.value("standalone/live_mesh_target_label"))
            self.assertEqual(17656, window.settings.value("standalone/live_mesh_viewer_port"))
            self.assertIn("select and log in", window.live_mesh_grid_label.toolTip().casefold())
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_cpu_texture_triangle_maps_image_to_uv_corners(self):
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QColor, QImage, QPainter
        from nexus_studio.qt_app import _paint_textured_triangle, _texture_transform_for_triangle

        points = [(4.0, 4.0), (36.0, 4.0), (4.0, 36.0)]
        uvs = [(0.0, 0.0), (1.0, 0.0), (0.0, 1.0)]
        transform = _texture_transform_for_triangle(points, uvs, 2, 2)
        self.assertIsNotNone(transform)
        for uv, point in zip(uvs, points):
            mapped = transform.map(QPointF(uv[0] * 2, (1.0 - uv[1]) * 2))
            self.assertAlmostEqual(point[0], mapped.x(), places=5)
            self.assertAlmostEqual(point[1], mapped.y(), places=5)

        texture = QImage(2, 2, QImage.Format.Format_RGBA8888)
        texture.fill(QColor("#ff0000"))
        target = QImage(40, 40, QImage.Format.Format_RGBA8888)
        target.fill(QColor("#ffffff"))
        painter = QPainter(target)
        try:
            self.assertTrue(_paint_textured_triangle(painter, texture, points, uvs))
        finally:
            painter.end()
        self.assertEqual("#ff0000", target.pixelColor(10, 10).name())
        self.assertEqual("#ffffff", target.pixelColor(34, 34).name())

    def test_cpu_fallback_shows_embedded_diffuse_texture_on_uv_mapped_mesh(self):
        from PySide6.QtCore import QBuffer, QIODevice
        from PySide6.QtGui import QColor, QImage, QPainter
        from nexus_studio.scene import Material
        from nexus_studio.viewport_render import project_scene

        window = self._new_window()
        try:
            obj = window.scene.add_plane("Textured floor", 20, 20)
            window.scene.create_planar_uv_map(obj.id, "UVMap", projection="planar")
            image = QImage(4, 4, QImage.Format.Format_RGBA8888)
            image.fill(QColor("#e02030"))
            buffer = QBuffer()
            buffer.open(QIODevice.OpenModeFlag.WriteOnly)
            image.save(buffer, "PNG")
            payload = bytes(buffer.data())
            buffer.close()
            material = window.scene.add_material(Material(
                name="Imported diffuse", texture_maps={"diffuse": "asset:test-texture"},
            ))
            obj.material_id = material.id
            window._project_assets["asset:test-texture"] = payload
            state = window.layout.viewports[0]
            state.distance = 15
            canvas = window._canvases[state.viewport_id]
            target = QImage(200, 200, QImage.Format.Format_RGBA8888)
            target.fill(QColor("#ffffff"))
            painter = QPainter(target)
            try:
                note = canvas._paint_cpu_texture_faces(painter, project_scene(window.scene, state, 200, 200))
            finally:
                painter.end()
            self.assertIsNone(note)
            self.assertEqual("#e02030", target.pixelColor(100, 100).name())
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_load_diffuse_map_from_disk_embeds_and_prepares_viewport_texture(self):
        from PySide6.QtGui import QColor, QImage

        window = self._new_window()
        try:
            window._confirm_discard = lambda: True
            obj = window.scene.add_plane("Imported texture floor", 4, 4)
            window.scene.create_planar_uv_map(obj.id, "UVMap", projection="box")
            material = window.scene.add_material(Material(name="Imported wood"))
            obj.material_id = material.id
            window.scene.active_object_id = obj.id
            window.scene.selected_object_ids = [obj.id]
            window.refresh_scene()

            with tempfile.TemporaryDirectory() as directory:
                texture_path = Path(directory) / "wood.png"
                texture_image = QImage(8, 8, QImage.Format.Format_RGBA8888)
                texture_image.fill(QColor("#8b4b24"))
                self.assertTrue(texture_image.save(str(texture_path), "PNG"))
                with patch("nexus_studio.qt_app.QFileDialog.getOpenFileName",
                           return_value=(str(texture_path), "")):
                    window.load_material_map()

            asset_id = window.scene.materials[material.id].texture_maps["diffuse"]
            self.assertIn(asset_id, window._project_assets)
            self.assertEqual(b"\x89PNG\r\n\x1a\n", window._project_assets[asset_id][:8])
            self.assertIsNotNone(window._cpu_texture_image(asset_id)[0])
            geometry = window._gpu_geometry_for(window.layout.viewports[0])[1]
            self.assertIn(asset_id, geometry.textured_triangles)
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_standalone_alice_exposes_chatgpt_signin_without_sending_when_disconnected(self):
        from PySide6.QtWidgets import QCheckBox, QLabel
        window = self._new_window()
        try:
            self.assertIn("ChatGPT workspace", window.alice_connection_status.text())
            self.assertFalse(window.alice_send_button.isEnabled())
            self.assertFalse(window.alice_account_button.isHidden())
            self.assertFalse(any("separately billed" in checkbox.text().casefold()
                                 for checkbox in window.alice_panel.findChildren(QCheckBox)))
            self.assertTrue(any("existing browser sign-in" in label.text()
                                for label in window.alice_panel.findChildren(QLabel)))
            window.alice_composer.setPlainText("Create a house")
            window.send_alice_message()
            self.assertIsNone(window._alice_request_worker)
            self.assertIn("No request was sent", window.alice_conversation.toPlainText())
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_alice_connection_intro_hides_after_workspace_signin(self):
        from nexus_studio.alice_service import ProviderStatus
        window = self._new_window()
        try:
            with patch.object(window._chatgpt_provider, "status", return_value=ProviderStatus(
                    "chatgpt_workspace", "ChatGPT workspace", True,
                    "account | plan authorized, not tested")):
                window.refresh_alice_provider_status()
            self.assertTrue(window.alice_connection_status.isHidden())
            self.assertTrue(window.alice_connection_explanation.isHidden())
            self.assertIn("Connected", window.alice_provider_select.currentText())
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_separately_billed_api_requires_preference_and_per_request_confirmation(self):
        from PySide6.QtWidgets import QMessageBox
        from nexus_studio.alice_service import ProviderStatus

        window = self._new_window()
        window.alice_composer.setPlainText("Explain this model")
        api_status = ProviderStatus(
            "manual_api", "Manual API", True, "Connected", "separate_api"
        )
        try:
            with patch.object(window.alice_service, "status", return_value=api_status), \
                    patch("nexus_studio.qt_app.QMessageBox.question") as confirm, \
                    patch.object(window._alice_pool, "start") as start:
                window.settings.setValue("standalone/alice_allow_separate_api_billing", False)
                window.send_alice_message()
                confirm.assert_not_called()
                start.assert_not_called()
                self.assertIsNone(window._alice_request_worker)
                self.assertIn("Preferences > Nyx & AI", window.alice_conversation.toPlainText())

                window.settings.setValue("standalone/alice_allow_separate_api_billing", True)
                window.alice_composer.setPlainText("Explain this model")
                confirm.return_value = QMessageBox.StandardButton.Cancel
                window.send_alice_message()
                start.assert_not_called()
                self.assertIsNone(window._alice_request_worker)

                window.alice_composer.setPlainText("Explain this model")
                confirm.return_value = QMessageBox.StandardButton.Yes
                window.send_alice_message()
                confirm.assert_called()
                start.assert_called_once()
                self.assertTrue(window._alice_request_worker.api_billing_consent)
        finally:
            window._alice_request_worker = None
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_alice_chatgpt_settings_exposes_account_workspace_and_signout_actions(self):
        from PySide6.QtWidgets import QComboBox, QDialog, QPushButton
        window = self._new_window()
        observed = {}

        def inspect_dialog(dialog):
            observed["buttons"] = [button.text() for button in dialog.findChildren(QPushButton)]
            observed["combos"] = len(dialog.findChildren(QComboBox))
            dialog.accept()
            return QDialog.DialogCode.Accepted

        try:
            with patch("nexus_studio.qt_app.QDialog.exec", new=inspect_dialog):
                window.show_alice_account_settings()
            self.assertEqual(1, observed["combos"])
            self.assertIn("Continue with ChatGPT", observed["buttons"])
            self.assertIn("Add account / workspace", observed["buttons"])
            self.assertIn("Use selected account", observed["buttons"])
            self.assertIn("Sign out", observed["buttons"])
            self.assertIn("Cancel sign-in", observed["buttons"])
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_fake_alice_provider_runs_off_thread_and_applies_reviewed_undoable_action(self):
        from PySide6.QtWidgets import QMessageBox
        from nexus_studio.alice_service import AliceProposal, ProviderStatus
        from nexus_studio.operations import OperationRequest

        class FakeProvider:
            provider_id = "ui-fake"
            display_name = "Offline UI Fake"
            billing_mode = "included"

            def status(self):
                return ProviderStatus(self.provider_id, self.display_name, True, "Offline test provider")

            def send(self, prompt, cancel_event):
                return AliceProposal("I can create that block.", (
                    OperationRequest("create_box", {"name": "Reviewed Block", "dimensions": (1, 2, 3)}),
                ))

            def sign_in(self):
                return "Fake sign-in"

            def sign_out(self):
                return "Fake sign-out"

        window = self._new_window()
        window._confirm_discard = lambda: True
        try:
            window.alice_service.register_provider(FakeProvider())
            window.refresh_alice_provider_status()
            window.alice_provider_select.setCurrentIndex(window.alice_provider_select.findData("ui-fake"))
            self.assertTrue(window.alice_send_button.isEnabled())
            window.alice_composer.setPlainText("Create a block")
            window.send_alice_message()
            deadline = time.monotonic() + 3.0
            while window._alice_request_worker is not None and time.monotonic() < deadline:
                self.app.processEvents()
                time.sleep(0.01)
            self.app.processEvents()
            self.assertIsNone(window._alice_request_worker)
            self.assertTrue(window.alice_apply_button.isEnabled())
            with patch("nexus_studio.qt_app.QMessageBox.question",
                       return_value=QMessageBox.StandardButton.Apply):
                window.apply_alice_proposal()
            self.assertEqual(["Reviewed Block"], [obj.name for obj in window.scene.objects.values()])
            window.undo()
            self.assertEqual({}, window.scene.objects)
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_starting_after_closing_in_a_component_mode_asks_nothing(self):
        from PySide6.QtCore import QSettings

        with tempfile.TemporaryDirectory() as directory:
            for mode in ("vertex", "edge", "face"):
                with self.subTest(mode):
                    settings = QSettings(str(Path(directory) / f"{mode}.ini"), QSettings.Format.IniFormat)
                    settings.setValue("standalone/selection_mode", mode)
                    with patch("nexus_studio.qt_app.QMessageBox.warning") as warning:
                        window = self._new_window(settings)
                    try:
                        warning.assert_not_called()
                        self.assertEqual("object", window.selection_mode.currentData())
                    finally:
                        window.close()
                        window.deleteLater()
                        self.app.processEvents()

    def test_nyx_stop_button_cancels_the_running_request(self):
        from nexus_studio.alice_service import ProviderStatus

        window = self._new_window()
        status = ProviderStatus("fake", "Offline Fake", True, "Offline test provider")
        try:
            with patch.object(window.alice_service, "status", return_value=status), \
                    patch.object(window._alice_pool, "start"):
                window.alice_composer.setPlainText("Create a block")
                window.send_alice_message()
                worker = window._alice_request_worker
                self.assertIsNotNone(worker)
                self.assertTrue(window.alice_stop_button.isEnabled())
                self.assertFalse(worker.cancel_event.is_set())
                window.alice_stop_button.click()
                self.assertTrue(worker.cancel_event.is_set())
                self.assertFalse(window.alice_stop_button.isEnabled())
                window._alice_request_completed(worker, None, None)
                self.assertIn("Request cancelled", window.alice_conversation.toPlainText())
                self.assertIsNone(window._alice_request_worker)
        finally:
            window._alice_request_worker = None
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_no_window_text_still_uses_the_old_assistant_name(self):
        from PySide6.QtGui import QAction
        from PySide6.QtWidgets import QAbstractButton, QDockWidget, QLabel, QPlainTextEdit

        window = self._new_window()
        try:
            texts = [w.text() for kind in (QAbstractButton, QLabel) for w in window.findChildren(kind)]
            texts += [a.text() for a in window.findChildren(QAction)]
            texts += [d.windowTitle() for d in window.findChildren(QDockWidget)]
            texts += [e.placeholderText() for e in window.findChildren(QPlainTextEdit)]
            texts.append(window.alice_conversation.toPlainText())
            self.assertEqual([], [text for text in texts if "Alice" in text])
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_classic_material_maps_assign_replace_remove_undo_and_save(self):
        from PySide6.QtGui import QColor, QImage
        from nexus_studio.scene import Material
        from nexus_studio.scene_project import load_scene_project

        window = self._new_window()
        try:
            obj = window.scene.add_box("Map test", (1, 1, 1))
            material = window.scene.add_material(Material(name="Classic material"))
            obj.material_id = material.id
            window._refresh_material_controls(obj)

            def write_png(path: Path, color):
                image = QImage(4, 4, QImage.Format.Format_RGBA8888)
                image.fill(QColor(*color))
                self.assertTrue(image.save(str(path), "PNG"))

            with tempfile.TemporaryDirectory() as directory:
                folder = Path(directory)
                first, second = folder / "bump-a.png", folder / "bump-b.png"
                write_png(first, (128, 128, 128, 255))
                write_png(second, (220, 220, 220, 255))
                window.material_map_role.setCurrentIndex(window.material_map_role.findData("bump"))
                with patch("nexus_studio.qt_app.QFileDialog.getOpenFileName",
                           side_effect=[(str(first), ""), (str(second), "")]):
                    window.load_material_map()
                    first_id = window.scene.materials[material.id].texture_maps["bump"]
                    window.load_material_map()
                second_id = window.scene.materials[material.id].texture_maps["bump"]
                self.assertNotEqual(first_id, second_id)
                self.assertIn(first_id, window._project_assets)  # Undo can still restore the replaced image.
                window.undo()
                self.assertEqual(first_id, window.scene.materials[material.id].texture_maps["bump"])
                window.redo()
                self.assertEqual(second_id, window.scene.materials[material.id].texture_maps["bump"])
                window.clear_material_map()
                self.assertNotIn("bump", window.scene.materials[material.id].texture_maps)
                window.undo()
                self.assertEqual(second_id, window.scene.materials[material.id].texture_maps["bump"])

                for role in ("diffuse", "normal", "specular", "alpha"):
                    self.assertIsNotNone(window._run("set_material_map", {
                        "material_id": material.id, "role": role, "asset_id": second_id,
                    }))
                with patch("nexus_studio.qt_app.QFileDialog.getOpenFileName",
                           return_value=(str(folder / "missing.png"), "")), \
                     patch.object(window, "report_error") as report_error:
                    window.load_material_map()
                    report_error.assert_called_once()
                    self.assertIn("Could not load bump map", report_error.call_args.args[0])

                self.assertIn("Diffuse: assigned", window.diffuse_texture_status.text())
                self.assertIn("OBJ/MTL imports and exports all five roles", window.diffuse_texture_status.toolTip())
                output = folder / "maps.nexus"
                self.assertTrue(window._save_to(output))
                reopened = load_scene_project(output)
                restored = reopened.scene.materials[material.id]
                self.assertEqual({"diffuse", "bump", "normal", "specular", "alpha"},
                                 set(restored.texture_maps))
                self.assertEqual(window._project_assets[second_id], reopened.metadata.read_asset(second_id))
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_uv_editor_select_move_gizmo_and_undo(self):
        from PySide6.QtCore import QPointF, Qt

        window = self._new_window()
        window._confirm_discard = lambda: True
        try:
            obj = window.scene.add_plane("UV gizmo target", 1, 1)
            window._run("create_planar_uv_map", {
                "object_id": obj.id, "map_name": "UVMap", "projection": "planar",
            })
            window.refresh_scene()
            canvas = window.uv_canvas
            canvas.resize(400, 400)
            center = canvas._screen_point((0.5, 0.5))

            class MouseEvent:
                def __init__(self, button, point, modifiers=Qt.KeyboardModifier.NoModifier):
                    self._button = button
                    self._point = point
                    self._modifiers = modifiers

                def button(self):
                    return self._button

                def position(self):
                    return self._point

                def modifiers(self):
                    return self._modifiers

                def accept(self):
                    pass

            canvas.mousePressEvent(MouseEvent(Qt.MouseButton.LeftButton, center))
            canvas.mouseReleaseEvent(MouseEvent(Qt.MouseButton.LeftButton, center))
            self.assertEqual({0}, canvas.selected_uv_faces)
            self.assertEqual([0], window.scene.selected_face_indices)
            self.assertEqual({"freeform", "move", "rotate", "scale", "stitch"}, set(window.uv_tool_buttons))

            before = [list(face) for face in window.scene.objects[obj.id].mesh.uv_maps["UVMap"]]
            window.set_uv_editor_tool("move")
            destination = QPointF(center.x() + 34, center.y() - 18)
            canvas.mousePressEvent(MouseEvent(Qt.MouseButton.LeftButton, center))
            canvas.mouseMoveEvent(MouseEvent(Qt.MouseButton.NoButton, destination))
            canvas.mouseReleaseEvent(MouseEvent(Qt.MouseButton.LeftButton, destination))
            after = window.scene.objects[obj.id].mesh.uv_maps["UVMap"]
            self.assertNotEqual(before, after)
            self.assertAlmostEqual(34 / 344, after[0][0][0] - before[0][0][0], places=5)
            self.assertAlmostEqual(18 / 344, after[0][0][1] - before[0][0][1], places=5)
            window.undo()
            self.assertEqual(before, window.scene.objects[obj.id].mesh.uv_maps["UVMap"])

            window.set_uv_editor_tool("rotate")
            rotate_start = QPointF(center.x() + 70, center.y())
            rotate_end = QPointF(center.x(), center.y() - 70)
            canvas.mousePressEvent(MouseEvent(Qt.MouseButton.LeftButton, rotate_start))
            canvas.mouseMoveEvent(MouseEvent(Qt.MouseButton.NoButton, rotate_end))
            canvas.mouseReleaseEvent(MouseEvent(Qt.MouseButton.LeftButton, rotate_end))
            rotated = window.scene.objects[obj.id].mesh.uv_maps["UVMap"]
            self.assertNotEqual(before, rotated)
            window.undo()
            self.assertEqual(before, window.scene.objects[obj.id].mesh.uv_maps["UVMap"])

            window.set_uv_editor_tool("scale")
            scale_start = QPointF(center.x() + 50, center.y())
            scale_end = QPointF(center.x() + 75, center.y())
            canvas.mousePressEvent(MouseEvent(Qt.MouseButton.LeftButton, scale_start))
            canvas.mouseMoveEvent(MouseEvent(Qt.MouseButton.NoButton, scale_end))
            canvas.mouseReleaseEvent(MouseEvent(Qt.MouseButton.LeftButton, scale_end))
            self.assertNotEqual(before, window.scene.objects[obj.id].mesh.uv_maps["UVMap"])
            window.undo()
            self.assertEqual(before, window.scene.objects[obj.id].mesh.uv_maps["UVMap"])
            window.uv_select_all_button.click()
            self.assertEqual({0}, canvas.selected_uv_faces)
            window.uv_clear_selection_button.click()
            self.assertEqual(set(), canvas.selected_uv_faces)
            self.assertEqual([], window.scene.selected_face_indices)
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_material_picker_selects_objects_and_faces_by_material(self):
        from nexus_studio.scene import Material

        window = self._new_window()
        window._confirm_discard = lambda: True
        try:
            target = window.scene.add_box("Material target", (1, 1, 1))
            other = window.scene.add_box("Other object", (1, 1, 1))
            wall = window.scene.add_material(Material(name="Wall"))
            trim = window.scene.add_material(Material(name="Trim"))
            target.material_id = wall.id
            window.scene.assign_face_material(target.id, [0, 2], trim.id)
            window._refresh_material_controls(target)

            window.material_select.setCurrentIndex(window.material_select.findData(trim.id))
            window.select_objects_using_material()
            self.assertEqual([target.id], window.scene.selected_object_ids)
            window.select_faces_using_material()
            self.assertEqual("face", window.scene.selection_mode)
            self.assertEqual([0, 2], window.scene.selected_face_indices)
            self.assertNotIn(other.id, window.scene.selected_object_ids)
            labels = {button.text() for button in window.findChildren(self.push_button_class)}
            self.assertIn("Select Objects Using Material", labels)
            self.assertIn("Select Polygons Using Material", labels)
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_classic_map_ui_rejects_malformed_image_without_scene_change(self):
        from nexus_studio.scene import Material

        window = self._new_window()
        try:
            obj = window.scene.add_box("Invalid image target", (1, 1, 1))
            material = window.scene.add_material(Material(name="Invalid image material"))
            obj.material_id = material.id
            window._refresh_material_controls(obj)
            before = dict(window.scene.materials[material.id].texture_maps)
            with tempfile.TemporaryDirectory() as directory:
                invalid = Path(directory) / "invalid.png"
                invalid.write_bytes(b"not an image")
                with patch("nexus_studio.qt_app.QFileDialog.getOpenFileName",
                           return_value=(str(invalid), "")), \
                     patch.object(window, "report_error") as report_error:
                    window.load_material_map()
                self.assertEqual(before, window.scene.materials[material.id].texture_maps)
                report_error.assert_called_once()
                self.assertIn("Could not load diffuse map", report_error.call_args.args[0])
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_file_actions_recent_projects_and_last_used_directory(self):
        window = self._new_window()
        window._confirm_discard = lambda: True
        errors = []
        window.report_error = errors.append
        try:
            self.assertEqual(
                {"new": "Ctrl+N", "open": "Ctrl+O", "save": "Ctrl+S", "save_as": "Ctrl+Shift+S",
                 "save_next": "Ctrl+Alt+S"},
                {key: action.shortcut().toString() for key, action in window.file_actions.items()},
            )
            menu_titles = [action.text() for action in window.menuBar().actions()]
            self.assertIn("Help", menu_titles)
            self.assertEqual("No Recent Projects", window.recent_projects_menu.actions()[0].text())
            with tempfile.TemporaryDirectory() as directory:
                project_path = Path(directory) / "Recent.nexus"
                window.scene.add_box("Persisted Object", (2.0, 3.0, 4.0))
                self.assertTrue(window._save_to(project_path))
                self.assertEqual([str(project_path.resolve())], window._recent_project_paths())
                self.assertEqual(directory, window.settings.value("standalone/last_project_directory"))
                recent_action = window.recent_projects_menu.actions()[0]
                self.assertEqual(str(project_path.resolve()), recent_action.data())
                self.assertTrue(recent_action.isEnabled())

                # Re-saving the same project must move it to the front, not duplicate it.
                self.assertTrue(window._save_to(project_path))
                self.assertEqual([str(project_path.resolve())], window._recent_project_paths())

                window.new_project()
                self.assertTrue(window._open_recent_project(str(project_path)))
                self.assertEqual("Persisted Object", next(iter(window.scene.objects.values())).name)
                self.assertEqual(str(Path(directory) / "Untitled.nexus"),
                                 window._dialog_start_path("Untitled.nexus"))

                project_path.unlink()
                window._refresh_recent_projects_menu()
                missing_action = window.recent_projects_menu.actions()[0]
                self.assertTrue(missing_action.isEnabled())
                self.assertIn("Missing", missing_action.text())
                missing_action.trigger()
                self.assertEqual([], window._recent_project_paths())
                self.assertTrue(errors)
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_about_dialog_reports_development_state_and_copies_details(self):
        window = self._new_window()
        captured = []
        try:
            def inspect_dialog(dialog):
                captured.append(dialog)
                pages = dialog.findChildren(self.text_browser_class)
                self.assertEqual(4, len(pages))
                page_text = [page.toPlainText() for page in pages]
                all_text = "\n".join(page_text)
                self.assertIn(f"Version {__version__}", all_text)
                self.assertIn("not embedded", all_text)
                self.assertIn("GNU GENERAL PUBLIC LICENSE", all_text)
                self.assertIn("Blender Foundation", all_text)
                copy = next(button for button in dialog.findChildren(self.push_button_class)
                            if button.text() == "Copy Application Info")
                copy.click()
                return 0

            with patch.object(self.dialog_class, "exec", new=inspect_dialog):
                window.show_about_dialog()
            copied = self.app.clipboard().text()
            self.assertIn("Nexus Studio", copied)
            self.assertIn("Standalone development build", copied)
            self.assertIn("Persistent log folder:", copied)
            self.assertIn("Local logs rotate at 2 MiB", copied)
            self.assertTrue(captured)
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_preferences_apply_updates_units_history_and_recovery(self):
        window = self._new_window()
        captured = []
        try:
            window.settings.setValue("standalone/alice_allow_separate_api_billing", False)
            def apply_preferences(dialog):
                captured.append(dialog)
                units = next(box for box in dialog.findChildren(self.combo_class) if box.findData("cm") >= 0)
                updates = next(box for box in dialog.findChildren(self.combo_class) if box.findData("auto") >= 0)
                self.assertEqual("ask", updates.currentData())
                updates.setCurrentIndex(updates.findData("manual"))
                units.setCurrentIndex(units.findData("cm"))
                spins = dialog.findChildren(self.spin_class)
                recent = next(widget for widget in spins if widget.suffix() == " projects")
                interval = next(box for box in dialog.findChildren(self.combo_class) if box.findText("Off") >= 0)
                self.assertEqual([0, 5, 10, 30], [interval.itemData(row) for row in range(interval.count())])
                retention = next(widget for widget in spins if widget.suffix() == " copies")
                recent.setValue(4)
                interval.setCurrentIndex(interval.findData(0))
                retention.setValue(3)
                numbers = next(widget for widget in dialog.findChildren(self.checkbox_class)
                               if widget.text() == "Increment on Save")
                numbers.setChecked(True)
                api_billing = next(widget for widget in dialog.findChildren(self.checkbox_class)
                                   if "manually selected API" in widget.text())
                api_billing.setChecked(True)
                self.assertEqual("Nyx & AI", dialog.findChild(self.tab_widget_class).tabText(2))
                apply_button = next(button for button in dialog.findChildren(self.push_button_class)
                                    if button.text() == "Apply")
                apply_button.click()
                return 0

            with patch.object(self.dialog_class, "exec", new=apply_preferences):
                window.show_preferences()
            self.assertEqual("cm", window.settings.value("standalone/default_display_unit"))
            self.assertEqual("manual", window.settings.value("standalone/update_mode"))
            self.assertIn("Check for Updates…", [action.text() for action in window.help_menu.actions()])
            self.assertEqual(4, window.settings.value("standalone/recent_project_limit"))
            self.assertTrue(window.settings.value("standalone/increment_on_save", False, type=bool))
            self.assertEqual(3, window.settings.value("standalone/auto_recovery_retention"))
            self.assertFalse(window.settings.value("standalone/auto_recovery_enabled"))
            self.assertTrue(window.settings.value("standalone/alice_allow_separate_api_billing"))
            self.assertEqual("cm", window.display_unit)
            self.assertFalse(window._auto_recovery_timer.isActive())
            self.assertTrue(captured)
        finally:
            window._confirm_discard = lambda: True
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_automatic_recovery_worker_restores_unsaved_scene(self):
        from nexus_studio.auto_recovery import AutoRecoveryStore

        window = self._new_window()
        window._confirm_discard = lambda: True
        try:
            with tempfile.TemporaryDirectory() as directory:
                window.auto_recovery_store = AutoRecoveryStore(directory, retention=3)
                window.scene.add_box("Unsaved recovered object", (3.0, 4.0, 2.0))
                window.mark_dirty()
                window._create_auto_recovery_snapshot()
                self.assertTrue(window._auto_recovery_busy)
                self.assertTrue(window._auto_recovery_pool.waitForDone(10000))
                self.app.processEvents()
                entries = window.auto_recovery_store.entries()
                self.assertEqual(1, len(entries))
                self.assertFalse(window._auto_recovery_busy)
                window.scene.add_box("Later unsaved object", (1.0, 1.0, 1.0))
                labels = [f"{entry.display_name}  [{index + 1}]"
                          for index, entry in enumerate(entries)]
                with patch("nexus_studio.qt_app.QInputDialog.getItem",
                           return_value=(labels[0], True)):
                    window.recover_automatic_snapshot()
                self.assertEqual(["Unsaved recovered object"],
                                 [obj.name for obj in window.scene.objects.values()])
                self.assertIsNone(window.project_path)
                self.assertTrue(window.dirty)
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_model_import_runs_off_thread_then_commits_as_one_undoable_change(self):
        from nexus_studio.qt_app import QFileDialog

        window = self._new_window()
        window._confirm_discard = lambda: True
        errors = []
        window.report_error = errors.append
        try:
            with tempfile.TemporaryDirectory() as directory:
                source = Path(directory) / "triangle.obj"
                source.write_text("o Imported\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n", encoding="utf-8")
                with patch.object(QFileDialog, "getOpenFileName", return_value=(str(source), "")), \
                     patch("nexus_studio.qt_app.QMessageBox.information"):
                    window.import_model()
                    deadline = time.monotonic() + 5
                    while window._import_worker is not None and time.monotonic() < deadline:
                        self.app.processEvents()
                        time.sleep(0.005)
                    self.assertIsNone(window._import_worker, "import worker did not finish")
                    self.assertFalse(errors)
                    self.assertEqual(["Imported"], [obj.name for obj in window.scene.objects.values()])
                    self.assertEqual(1, len(window.engine._undo))
                    window.undo()
                    self.assertEqual({}, window.scene.objects)
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_import_result_is_discarded_if_user_changes_projects_during_parse(self):
        from nexus_studio.qt_app import QFileDialog
        from nexus_studio.universal_import import UniversalImportResult

        window = self._new_window()
        window._confirm_discard = lambda: True
        entered = threading.Event()
        release = threading.Event()

        def slow_import(path, staged, **kwargs):
            entered.set()
            self.assertTrue(release.wait(3), "test importer was not released")
            obj = staged.add_box("Staged import", (1.0, 1.0, 1.0))
            return UniversalImportResult("obj", (obj.id,), ())

        try:
            with tempfile.TemporaryDirectory() as directory:
                source = Path(directory) / "slow.obj"
                source.write_text("ignored by test importer", encoding="utf-8")
                with patch("nexus_studio.background_workers.import_asset", side_effect=slow_import), \
                     patch.object(QFileDialog, "getOpenFileName", return_value=(str(source), "")):
                    window.import_model()
                    self.assertTrue(entered.wait(3), "import worker did not start")
                    import_worker = window._import_worker
                    window.new_project()
                    self.assertTrue(import_worker.cancel_event.is_set())
                    window._project_assets["existing-test-asset"] = b"preserve this project asset"
                    release.set()
                    deadline = time.monotonic() + 5
                    while window._import_worker is not None and time.monotonic() < deadline:
                        self.app.processEvents()
                        time.sleep(0.005)
                self.assertIsNone(window._import_worker)
                self.assertEqual({}, window.scene.objects)
                self.assertEqual({"existing-test-asset": b"preserve this project asset"}, window._project_assets)
                self.assertIn("active project changed", window.statusBar().currentMessage())
        finally:
            release.set()
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_model_export_stages_and_publishes_off_thread(self):
        from nexus_studio.qt_app import QFileDialog

        window = self._new_window()
        window._confirm_discard = lambda: True
        errors = []
        window.report_error = errors.append
        obj = window.scene.add_box("Exported", (1.0, 2.0, 3.0))
        try:
            with tempfile.TemporaryDirectory() as directory:
                target = Path(directory) / "standalone.obj"
                with patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), "")):
                    window.export_model("obj")
                deadline = time.monotonic() + 5
                while window._export_worker is not None and time.monotonic() < deadline:
                    self.app.processEvents()
                    time.sleep(0.005)
                self.assertIsNone(window._export_worker, "export worker did not finish")
                self.assertFalse(errors)
                self.assertTrue(target.is_file())
                self.assertIn("o Exported", target.read_text(encoding="utf-8"))
                self.assertFalse(list(Path(directory).glob(".nexus-export-*")))
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_model_export_worker_publishes_obj_material_library_and_textures(self):
        from nexus_studio.qt_app import QFileDialog

        window = self._new_window()
        errors = []
        window.report_error = errors.append
        material = window.scene.add_material(Material(name="Oak", texture_maps={"diffuse": "asset:oak"}))
        obj = window.scene.add_box("Oak beam", (1.0, 0.2, 0.2))
        obj.material_id = material.id
        payload = b"\x89PNG\r\n\x1a\noak"
        window._project_assets["asset:oak"] = payload
        window._project_media_types["asset:oak"] = "image/png"
        window.scene.set_object_selection([obj.id], obj.id)
        try:
            with tempfile.TemporaryDirectory() as directory:
                target = Path(directory) / "oak.obj"
                with patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), "")):
                    window.export_model("obj")
                deadline = time.monotonic() + 5
                while window._export_worker is not None and time.monotonic() < deadline:
                    self.app.processEvents()
                    time.sleep(0.005)
                self.assertIsNone(window._export_worker)
                self.assertFalse(errors)
                self.assertTrue(target.is_file())
                self.assertTrue(target.with_suffix(".mtl").is_file())
                self.assertEqual([payload], [item.read_bytes() for item in Path(directory).glob("NexusTexture_*.png")])
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_export_publication_failure_restores_existing_file_set(self):
        from nexus_studio.background_workers import _ExportWorker

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            staging = root / "staging"
            staging.mkdir()
            target = root / "model.dae"
            sidecar = root / "texture.png"
            target.write_text("original DAE", encoding="utf-8")
            sidecar.write_text("original texture", encoding="utf-8")
            (staging / target.name).write_text("new DAE", encoding="utf-8")
            (staging / sidecar.name).write_text("new texture", encoding="utf-8")
            real_replace = os.replace

            def fail_on_texture_publish(source, destination):
                if Path(source).parent == staging and Path(source).name == sidecar.name:
                    raise OSError("simulated sidecar publication error")
                return real_replace(source, destination)

            with patch("nexus_studio.background_workers.os.replace", side_effect=fail_on_texture_publish):
                with self.assertRaisesRegex(OSError, "simulated sidecar"):
                    _ExportWorker._publish(staging, target)
            self.assertEqual("original DAE", target.read_text(encoding="utf-8"))
            self.assertEqual("original texture", sidecar.read_text(encoding="utf-8"))
            self.assertFalse(list(root.glob(".nexus-export-backup-*")))

    def test_export_cancellation_during_publication_restores_existing_file_set(self):
        from nexus_studio.background_workers import _ExportCancelled, _ExportWorker

        cancel = threading.Event()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            staging = root / "staging"
            staging.mkdir()
            target = root / "model.dae"
            sidecar = root / "texture.png"
            target.write_text("old DAE", encoding="utf-8")
            sidecar.write_text("old texture", encoding="utf-8")
            (staging / target.name).write_text("new DAE", encoding="utf-8")
            (staging / sidecar.name).write_text("new texture", encoding="utf-8")
            real_replace = os.replace

            def cancel_after_first_install(source, destination):
                result = real_replace(source, destination)
                if Path(source).parent == staging:
                    cancel.set()
                return result

            with patch("nexus_studio.background_workers.os.replace", side_effect=cancel_after_first_install):
                with self.assertRaises(_ExportCancelled):
                    _ExportWorker._publish(staging, target, cancel)
            self.assertEqual("old DAE", target.read_text(encoding="utf-8"))
            self.assertEqual("old texture", sidecar.read_text(encoding="utf-8"))
            self.assertFalse(list(root.glob(".nexus-export-backup-*")))

    def test_viewport_transform_gizmos_apply_validated_object_operations(self):
        from PySide6.QtCore import QPointF
        window = self._new_window()
        window._confirm_discard = lambda: True
        window.report_error = self.fail
        try:
            obj = window.scene.add_box("Gizmo target", (2.0, 2.0, 2.0))
            other = window.scene.add_box("Second gizmo target", (1.0, 1.0, 1.0))
            window.scene.objects[other.id].position = (4.0, 0.0, 0.0)
            window.scene.set_object_selection([obj.id, other.id], obj.id)
            canvas = window._canvases[window.layout.active_viewport_id]
            canvas.resize(520, 360)
            center, axes = window._transform_gizmo(canvas)
            self.assertIsNotNone(center)
            self.assertEqual(3, len(axes))
            self.assertTrue(any(endpoint is not None for endpoint, *_ in axes))

            window._set_transform_tool("move")
            original_position = window.scene.objects[obj.id].position
            other_position = window.scene.objects[other.id].position
            start = QPointF(*center)
            self.assertTrue(window._begin_transform_drag(canvas, start))
            endpoint = QPointF(center[0] + 18, center[1] + 7)
            window._preview_transform_drag(canvas, endpoint)
            self.assertNotEqual(original_position, window.scene.objects[obj.id].position)
            self.assertNotEqual(other_position, window.scene.objects[other.id].position)
            window._finish_transform_drag(canvas, endpoint)
            self.assertNotEqual((0.0, 0.0, 0.0), window.scene.objects[obj.id].position)
            self.assertNotEqual(other_position, window.scene.objects[other.id].position)
            window.undo()
            self.assertEqual(original_position, window.scene.objects[obj.id].position)
            self.assertEqual(other_position, window.scene.objects[other.id].position)
            center, axes = window._transform_gizmo(canvas)
            moved = window.scene.objects[obj.id].position

            window.scene.set_object_selection([obj.id], obj.id)
            window._set_transform_tool("rotate")
            center, _axes = window._transform_gizmo(canvas)
            ring = window._rotation_gizmo_rings(canvas)[2]
            self.assertEqual(65, len(ring))
            start = QPointF(*ring[4])  # ring[0] lies exactly where two rings cross
            self.assertTrue(window._begin_transform_drag(canvas, start))
            for index in range(8, 49, 8):
                window._preview_transform_drag(canvas, QPointF(*ring[index]))
            window._finish_transform_drag(canvas, QPointF(*ring[48]))
            self.assertGreater(abs(window.scene.objects[obj.id].rotation_degrees[2]), 180.0)
            rotated = window.scene.objects[obj.id].rotation_degrees
            window.scene.set_object_selection([other.id], other.id)
            window.undo()
            self.assertEqual((0.0, 0.0, 0.0), window.scene.objects[obj.id].rotation_degrees)
            self.assertEqual([other.id], window.scene.selected_object_ids)
            window.redo()
            self.assertEqual(rotated, window.scene.objects[obj.id].rotation_degrees)
            self.assertEqual([other.id], window.scene.selected_object_ids)

            window.scene.set_object_selection([obj.id], obj.id)
            window._set_transform_tool("scale")
            center, _axes = window._transform_gizmo(canvas)
            self.assertTrue(window._begin_transform_drag(canvas, QPointF(*center)))
            window._finish_transform_drag(canvas, QPointF(center[0] + 18, center[1] - 18))
            self.assertTrue(all(value > 1.0 for value in window.scene.objects[obj.id].scale))
            self.assertEqual(moved, window.scene.objects[obj.id].position)
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_viewport_clears_stale_marquee_and_dispatches_right_click(self):
        from PySide6.QtCore import QPointF
        from unittest.mock import Mock

        window = self._new_window()
        window._confirm_discard = lambda: True
        try:
            canvas = window._canvases[window.layout.active_viewport_id]
            qt = self.qt

            class MouseEvent:
                def __init__(self, button, x, y):
                    self._button = button
                    self._point = QPointF(x, y)

                def button(self):
                    return self._button

                def modifiers(self):
                    return qt.KeyboardModifier.NoModifier

                def position(self):
                    return self._point

                def accept(self):
                    pass

            canvas.mousePressEvent(MouseEvent(self.qt.MouseButton.LeftButton, 5, 5))
            canvas.mouseMoveEvent(MouseEvent(self.qt.MouseButton.NoButton, 30, 30))
            self.assertIsNotNone(canvas._selection_rect)

            show_menu = Mock()
            window.show_viewport_context_menu = show_menu
            canvas.mousePressEvent(MouseEvent(self.qt.MouseButton.RightButton, 30, 30))
            self.assertIsNone(canvas._selection_rect)
            canvas.mouseReleaseEvent(MouseEvent(self.qt.MouseButton.RightButton, 30, 30))

            self.assertEqual(self.qt.MouseButton.NoButton, canvas._drag_button)
            self.assertIsNone(canvas._selection_rect)
            show_menu.assert_called_once_with(canvas, QPointF(30, 30).toPoint())
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_viewport_rubber_band_selects_vertices_edges_and_faces(self):
        from PySide6.QtCore import QPointF

        window = self._new_window()
        window._confirm_discard = lambda: True
        window.resize(1200, 800)
        window.show()
        self.app.processEvents()
        try:
            obj = window.scene.add_box("Marquee target", (2, 2, 2))
            window.refresh_scene()
            canvas = window._canvases[window.layout.active_viewport_id]
            qt = self.qt

            class MouseEvent:
                def __init__(self, button, point):
                    self._button = button
                    self._point = point

                def button(self):
                    return self._button

                def modifiers(self):
                    return qt.KeyboardModifier.NoModifier

                def position(self):
                    return self._point

                def accept(self):
                    pass

            for mode, expected in (("vertex", 8), ("edge", 12), ("face", 6)):
                window.scene.set_component_selection(obj.id, mode, [])
                window.refresh_scene()
                start = QPointF(1, 1)
                end = QPointF(max(2, canvas.width() - 1), max(2, canvas.height() - 1))
                canvas.mousePressEvent(MouseEvent(qt.MouseButton.LeftButton, start))
                canvas.mouseMoveEvent(MouseEvent(qt.MouseButton.NoButton, end))
                self.assertIsNotNone(canvas._selection_rect)
                canvas.mouseReleaseEvent(MouseEvent(qt.MouseButton.LeftButton, end))
                selected = {
                    "vertex": window.scene.selected_vertex_indices,
                    "edge": window.scene.selected_edges,
                    "face": window.scene.selected_face_indices,
                }[mode]
                self.assertEqual(expected, len(selected), mode)
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_gpu_fallback_exposes_diagnostic_reason(self):
        window = self._new_window()
        try:
            canvas = window._canvases[window.layout.active_viewport_id]
            canvas._record_gpu_failure("initialization", RuntimeError("test shader compile failure"))
            self.assertIn("test shader compile failure", canvas.toolTip())
            self.assertIn("CPU viewport rendering", canvas.toolTip())
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_viewport_context_menu_falls_back_to_selected_active_object(self):
        from PySide6.QtCore import QPoint
        from unittest.mock import Mock, patch

        window = self._new_window()
        window._confirm_discard = lambda: True
        try:
            obj = window.scene.add_box("Selected context target", (1, 1, 1))
            window.scene.set_object_selection([obj.id], obj.id)
            canvas = window._canvases[window.layout.active_viewport_id]
            menu = Mock()
            with patch("nexus_studio.qt_app.pick_scene", return_value=None), \
                    patch.object(window, "object_context_menu", return_value=menu) as make_menu:
                window.show_viewport_context_menu(canvas, QPoint(10, 10))
            make_menu.assert_called_once_with(obj.id)
            menu.exec.assert_called_once()
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_application_session_restores_window_docks_tabs_and_viewports(self):
        settings_path = Path(self.settings_dir.name) / "restoration.ini"
        settings = self.qsettings_class(str(settings_path), self.qsettings_class.Format.IniFormat)
        first = self._new_window(settings)
        first._confirm_discard = lambda: True
        first.resize(586, 700)
        first.show()
        self.app.processEvents()
        first.resizeDocks([first.command_dock], [245], self.qt.Orientation.Horizontal)
        first.command_tabs.setCurrentIndex(5)
        first._set_transform_tool("rotate")
        first.snap_toggle.setChecked(True)
        first.snap_spacing.setValue(0.5)
        first.units_combo.setCurrentIndex(first.units_combo.findData("in"))
        first.set_view_count(2)
        first.layout.viewports[3].distance = 31.5
        first.dimensions[0].setValue(3.5)
        first.text_content.setText("Remember this text")
        first.explorer_dock.hide()
        self.app.processEvents()
        expected_dock_width = first.command_dock.width()
        first.close()
        first.deleteLater()
        self.app.processEvents()

        second = self._new_window(settings)
        second._confirm_discard = lambda: True
        second.show()
        self.app.processEvents()
        try:
            self.assertEqual((586, 700), (second.width(), second.height()))
            self.assertAlmostEqual(expected_dock_width, second.command_dock.width(), delta=12)
            self.assertEqual(5, second.command_tabs.currentIndex())
            self.assertEqual("rotate", second.transform_tool.currentData())
            self.assertTrue(second.snap_toggle.isChecked())
            self.assertEqual(0.5, second.snap_spacing.value())
            self.assertEqual("in", second.display_unit)
            self.assertEqual(3.5, second.dimensions[0].value())
            self.assertEqual("Remember this text", second.text_content.text())
            self.assertEqual(2, second.layout.visible_count)
            self.assertEqual(31.5, second.layout.viewports[3].distance)
            self.assertFalse(second.explorer_dock.isVisible())
        finally:
            second.close()
            second.deleteLater()
            self.app.processEvents()

    def test_unmaximized_size_survives_maximized_reopening(self):
        settings_path = Path(self.settings_dir.name) / "maximized.ini"
        settings = self.qsettings_class(str(settings_path), self.qsettings_class.Format.IniFormat)
        window = self._new_window(settings)
        window._confirm_discard = lambda: True
        window.setGeometry(20, 30, 700, 520)
        window.show()
        self.app.processEvents()
        window._save_application_session()
        self.assertEqual("[20, 30, 700, 520]", settings.value("standalone/window_normal_rect"))
        window.showMaximized()
        for _ in range(3):
            window.close()
            window.deleteLater()
            self.app.processEvents()
            window = self._new_window(settings)
            window._confirm_discard = lambda: True
            window.show()
            self.app.processEvents()
            self.assertTrue(window.isMaximized())
            self.assertEqual("[20, 30, 700, 520]", settings.value("standalone/window_normal_rect"))
        window.close()
        for damaged in ("no", "[1,2]", "[0,0,-5,9]", '["a",0,1,1]', "null"):
            settings.setValue("standalone/window_normal_rect", damaged)
            self.assertIsNone(window._saved_normal_rect())
        window.deleteLater()

    def test_command_sections_and_scroll_positions_are_remembered(self):
        settings_path = Path(self.settings_dir.name) / "sections.ini"
        settings = self.qsettings_class(str(settings_path), self.qsettings_class.Format.IniFormat)

        def open_window():
            window = self._new_window(settings)
            window._confirm_discard = lambda: True
            window.resize(1400, 700)
            window.show()
            for _ in range(5):
                self.app.processEvents()
            return window

        def close_window(window):
            window.close()
            window.deleteLater()
            self.app.processEvents()

        first = open_window()
        sections = first._command_sections()
        self.assertTrue(sections["Create/Object Type"].expanded)
        self.assertFalse(sections["Avatar/Clothing Fit Diagnostics"].expanded)
        sections["Create/Object Type"].toggle.click()
        sections["Modify/Transform"].toggle.click()
        sections["Avatar/Clothing Fit Diagnostics"].toggle.click()
        self.assertTrue(first._session_save_timer.isActive())
        first.command_tabs.setCurrentIndex(7)
        for _ in range(5):
            self.app.processEvents()
        bar = first.command_tabs.widget(7).verticalScrollBar()
        self.assertGreater(bar.maximum(), 300)
        bar.setValue(300)
        expected = {key: section.expanded for key, section in sections.items()}
        first.command_tabs.setCurrentIndex(0)
        close_window(first)

        # The Avatar tab is never opened here, so its place must survive as well.
        second = open_window()
        self.assertEqual(expected, {key: section.expanded
                                    for key, section in second._command_sections().items()})
        close_window(second)

        third = open_window()
        try:
            self.assertEqual(0, third.command_tabs.currentIndex())
            third.command_tabs.setCurrentIndex(7)
            for _ in range(5):
                self.app.processEvents()
            self.assertEqual(300, third.command_tabs.widget(7).verticalScrollBar().value())
        finally:
            close_window(third)

        for damaged in ("not json", "[]", '{"expanded":[],"scroll":7}',
                        '{"expanded":{"Create/Object Type":"no","Gone/Old":true},"scroll":{"Avatar":"x"}}'):
            settings.setValue("standalone/command_panel", damaged)
            window = open_window()
            self.assertTrue(window._command_sections()["Create/Object Type"].expanded)
            close_window(window)

    def test_command_tabs_fit_narrow_panel_without_horizontal_scrolling(self):
        window = self._new_window()
        window._confirm_discard = lambda: True
        try:
            window.resize(1050, 760)
            window.show()
            window.resizeDocks([window.command_dock], [290], self.qt.Orientation.Horizontal)
            self.app.processEvents()
            for index in range(window.command_tabs.count()):
                window.command_tabs.setCurrentIndex(index)
                self.app.processEvents()
                scroll = window.command_tabs.currentWidget()
                self.assertEqual(0, scroll.horizontalScrollBar().maximum(),
                                 f"tab {window.command_tabs.tabText(index)} should reflow at narrow width")
                self.assertLessEqual(scroll.widget().width(), scroll.viewport().width() + 1,
                                     f"tab {window.command_tabs.tabText(index)} content should fit its viewport")
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()


class ObjInterchangeTests(unittest.TestCase):
    def test_material_changes_remain_per_face_in_one_obj_object(self):
        image = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j8x8AAAAASUVORK5CYII="
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "stone.png").write_bytes(image)
            (root / "wood.png").write_bytes(image + b"wood")
            (root / "house.mtl").write_text(
                "newmtl Stone\nKd 0.5 0.5 0.5\nmap_Kd stone.png\n"
                "newmtl Wood\nKd 0.4 0.2 0.1\nmap_Kd wood.png\n", encoding="utf-8",
            )
            path = root / "house.obj"
            path.write_text("""mtllib house.mtl
o House
v 0 0 0
v 1 0 0
v 1 1 0
v 0 1 0
vt 0 0
vt 1 0
vt 1 1
vt 0 1
usemtl Stone
f 1/1 2/2 3/3
usemtl Wood
f 1/1 3/3 4/4
""", encoding="utf-8")
            scene = Scene()
            result = import_obj(path, scene)
        self.assertEqual(1, len(result.object_ids))
        mesh = scene.objects[result.object_ids[0]].mesh
        self.assertEqual(2, len(mesh.faces))
        self.assertEqual(2, len(scene.materials))
        stone, wood = (next(item for item in scene.materials.values() if item.name == name)
                       for name in ("Stone", "Wood"))
        self.assertEqual([stone.id, wood.id], mesh.face_material_ids)
        self.assertEqual(image, result.assets[stone.texture_maps["diffuse"]])
        self.assertEqual(image + b"wood", result.assets[wood.texture_maps["diffuse"]])

    def test_obj_import_supports_groups_negative_indices_and_per_corner_uvs(self):
        source_text = """\
o Front panel
v -1 -1 0
v 1 -1 0
v 1 1 0
v -1 1 0
v 0 2 0
vt 0 0
vt 1 0
vt 1 1
vt 0 1
vt 0.5 1
vn 0 0 1
f -4/1/1 -3/2/1 -2/3/1 -1/4/1
g Gable
f 1/1/1 2/2/1 5/5/1
"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "house.obj"
            path.write_text(source_text, encoding="utf-8")
            scene = Scene()
            result = import_obj(path, scene)
        self.assertEqual(2, len(result.object_ids))
        panel, gable = (scene.objects[item] for item in result.object_ids)
        self.assertEqual("Front panel", panel.name)
        self.assertEqual("Gable", gable.name)
        self.assertEqual(4, len(panel.mesh.vertices))
        self.assertEqual((0, 1, 2, 3), panel.mesh.faces[0])
        self.assertEqual([(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)], panel.mesh.uv_maps["UVMap"][0])
        self.assertEqual(3, len(gable.mesh.faces[0]))

    def test_obj_export_applies_object_transform_and_round_trips_uvs(self):
        scene = Scene()
        obj = scene.add_box("Copper trim", (2, 1, 0.2))
        scene.create_planar_uv_map(obj.id, "UVMap")
        obj.position = (4.0, -2.0, 3.0)
        obj.rotation_degrees = (0.0, 0.0, 90.0)
        obj.scale = (2.0, 1.0, 1.0)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "trim.obj"
            export_obj(path, scene)
            restored = Scene()
            import_obj(path, restored)
        imported = next(iter(restored.objects.values()))
        self.assertEqual((0.0, 0.0, 0.0), imported.position)
        self.assertEqual((1.0, 1.0, 1.0), imported.scale)
        self.assertEqual("UVMap", imported.mesh.active_uv_map)
        self.assertEqual(len(obj.mesh.faces), len(imported.mesh.faces))
        self.assertEqual((4.5, -4.0, 2.9), imported.mesh.vertices[0])

    def test_bad_obj_import_does_not_change_existing_scene(self):
        scene = Scene()
        existing = scene.add_box("Existing", (1, 1, 1))
        before = scene.to_dict()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.obj"
            path.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 9\n", encoding="utf-8")
            with self.assertRaises(ObjFormatError):
                import_obj(path, scene)
            path.write_bytes(b"#" + b"x" * (1024 * 1024))
            with self.assertRaisesRegex(ObjFormatError, "line longer"):
                import_obj(path, scene)
        self.assertEqual(before, scene.to_dict())
        self.assertIn(existing.id, scene.objects)

    def test_repository_obj_fixture_imports(self):
        fixture = Path(__file__).resolve().parents[2] / "tests" / "files" / "modeling" / "geometry_nodes" / "import" / "data_files" / "icosphere.obj"
        if not fixture.is_file():
            self.skipTest("OBJ importer fixture is not present in this checkout")
        scene = Scene()
        result = import_obj(fixture, scene)
        self.assertEqual(1, len(result.object_ids))
        mesh = scene.objects[result.object_ids[0]].mesh
        self.assertEqual(12, len(mesh.vertices))
        self.assertEqual(20, len(mesh.faces))


class StlInterchangeTests(unittest.TestCase):
    def test_ascii_stl_imports_facets_and_recalculates_normals(self):
        source = """\
solid triangle
facet normal 0 0 1
outer loop
vertex 0 0 0
vertex 1 0 0
vertex 0 1 0
endloop
endfacet
endsolid triangle
"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "triangle.stl"
            path.write_text(source, encoding="utf-8")
            scene = Scene()
            object_id = import_stl(path, scene)
        mesh = scene.objects[object_id].mesh
        self.assertEqual(3, len(mesh.vertices))
        self.assertEqual([(0, 1, 2)], mesh.faces)

    def test_binary_stl_export_and_import_round_trip_transformed_mesh(self):
        scene = Scene()
        source = scene.add_box("Block", (2, 2, 2))
        source.position = (3.0, 1.0, -2.0)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "block.stl"
            export_stl(path, scene)
            raw = path.read_bytes()
            self.assertEqual(12, struct.unpack_from("<I", raw, 80)[0])
            restored = Scene()
            object_id = import_stl(path, restored)
        imported = restored.objects[object_id]
        self.assertEqual(12, len(imported.mesh.faces))
        self.assertEqual((2.0, 0.0, -3.0), imported.mesh.vertices[0])

    def test_malformed_stl_does_not_change_existing_scene(self):
        scene = Scene()
        existing = scene.add_box("Existing", (1, 1, 1))
        before = scene.to_dict()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.stl"
            path.write_text("solid bad\nfacet normal 0 0 1\nvertex 0 0 0\nendfacet\n", encoding="utf-8")
            with self.assertRaises(StlFormatError):
                import_stl(path, scene)
        self.assertEqual(before, scene.to_dict())
        self.assertIn(existing.id, scene.objects)

    def test_repository_ascii_and_binary_stl_fixtures_import(self):
        root = Path(__file__).resolve().parents[2]
        fixtures = (
            (root / "tests" / "files" / "io_tests" / "stl" / "non_uniform_scale.stl", 140, 252),
            (root / "tests" / "files" / "modeling" / "geometry_nodes" / "import" / "data_files" / "icosphere.stl", 12, 20),
        )
        for path, vertex_count, face_count in fixtures:
            with self.subTest(path=path.name):
                if not path.is_file():
                    self.skipTest("STL importer fixture is not present in this checkout")
                scene = Scene()
                object_id = import_stl(path, scene)
                mesh = scene.objects[object_id].mesh
                self.assertEqual(vertex_count, len(mesh.vertices))
                self.assertEqual(face_count, len(mesh.faces))


class ThreeDSInterchangeTests(unittest.TestCase):
    @staticmethod
    def _chunk(chunk_id, payload):
        return struct.pack("<HI", chunk_id, len(payload) + 6) + payload

    @classmethod
    def _fixture(cls, *, invalid_face=False, diffuse_image=None):
        vertices = struct.pack("<H", 4) + struct.pack(
            "<12f", 0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0,
        )
        face_indices = (0, 1, 2, 0, 2, 3) if not invalid_face else (0, 1, 9, 0, 2, 3)
        face_records = struct.pack("<H", 2) + b"".join(
            struct.pack("<4H", *face_indices[index:index + 3], 0)
            for index in (0, 3)
        )
        faces = face_records + b"".join((
            cls._chunk(0x4130, b"Wood\0" + struct.pack("<3H", 2, 0, 1)),
            cls._chunk(0x4150, struct.pack("<2I", 1, 1)),
        ))
        uvs = struct.pack("<H", 4) + struct.pack("<8f", 0, 0, 1, 0, 1, 1, 0, 1)
        matrix = struct.pack("<12f", 1, 0, 0, 0, 1, 0, 0, 0, 1, 1, 2, 3)
        mesh = cls._chunk(0x4100, b"".join((
            cls._chunk(0x4110, vertices),
            cls._chunk(0x4120, faces),
            cls._chunk(0x4140, uvs),
            cls._chunk(0x4160, matrix),
        )))
        object_chunk = cls._chunk(0x4000, b"Facade\0" + mesh)
        material_children = cls._chunk(0xA000, b"Wood\0") + cls._chunk(
            0xA020, cls._chunk(0x0011, bytes((128, 64, 32))),
        )
        if diffuse_image is not None:
            material_children += cls._chunk(0xA200, cls._chunk(0xA300, diffuse_image.encode("ascii") + b"\0"))
        material = cls._chunk(0xAFFF, material_children)
        editor = cls._chunk(0x3D3D, cls._chunk(0x0100, struct.pack("<f", 2.0)) + material + object_chunk)
        return cls._chunk(0x4D4D, editor)

    def test_imports_3ds_mesh_faces_uvs_matrix_and_master_scale(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "facade.3ds"
            path.write_bytes(self._fixture())
            scene = Scene()
            result = import_3ds(path, scene)
        obj = scene.objects[result.object_ids[0]]
        self.assertEqual("Facade", obj.name)
        self.assertEqual([(0, 1, 2), (0, 2, 3)], obj.mesh.faces)
        self.assertEqual((2.0, 4.0, 6.0), obj.mesh.vertices[0])
        self.assertEqual((4.0, 4.0, 6.0), obj.mesh.vertices[1])
        self.assertEqual("UVMap", obj.mesh.active_uv_map)
        self.assertEqual(1, len(scene.materials))
        material = next(iter(scene.materials.values()))
        self.assertEqual("Wood", material.name)
        self.assertEqual((128 / 255, 64 / 255, 32 / 255, 1.0), material.diffuse_color)
        self.assertEqual([material.id, material.id], obj.mesh.face_material_ids)
        self.assertEqual(len(obj.mesh.faces), len(obj.mesh.face_smoothing))
        self.assertTrue(any("pivot representation" in warning for warning in result.warnings))

    def test_invalid_3ds_face_index_does_not_change_scene(self):
        scene = Scene()
        existing = scene.add_box("Existing", (1, 1, 1))
        before = scene.to_dict()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.3ds"
            path.write_bytes(self._fixture(invalid_face=True))
            with self.assertRaisesRegex(ThreeDSFormatError, "missing vertex"):
                import_3ds(path, scene)
        self.assertEqual(before, scene.to_dict())
        self.assertIn(existing.id, scene.objects)

    def test_imports_safe_3ds_diffuse_bitmap_as_embedded_material_asset(self):
        texture = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j8x8AAAAASUVORK5CYII="
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "textures").mkdir()
            (root / "textures" / "wood.png").write_bytes(texture)
            path = root / "facade.3ds"
            path.write_bytes(self._fixture(diffuse_image="textures/wood.png"))
            scene = Scene()
            result = import_3ds(path, scene)
        material = next(iter(scene.materials.values()))
        asset_id = material.texture_maps["diffuse"]
        self.assertEqual(texture, result.assets[asset_id])
        self.assertEqual("image/png", result.media_types[asset_id])

    def test_repository_3ds_cube_fixture_imports_geometry_and_uvs(self):
        fixture = Path(__file__).resolve().parents[2] / "tests" / "files" / "io_tests" / "3ds" / "cube.3ds"
        if not fixture.is_file():
            self.skipTest("3DS importer fixture is not present in this checkout")
        scene = Scene()
        result = import_3ds(fixture, scene)
        self.assertEqual(1, len(result.object_ids))
        cube = scene.objects[result.object_ids[0]]
        self.assertEqual("Cube", cube.name)
        self.assertEqual(8, len(cube.mesh.vertices))
        self.assertEqual(12, len(cube.mesh.faces))
        self.assertEqual("UVMap", cube.mesh.active_uv_map)

    def test_repository_3ds_multimesh_fixture_imports_all_geometry(self):
        fixture = Path(__file__).resolve().parents[2] / "tests" / "files" / "io_tests" / "3ds" / "hierarchy_greek_trireme.3ds"
        if not fixture.is_file():
            self.skipTest("3DS importer fixture is not present in this checkout")
        scene = Scene()
        result = import_3ds(fixture, scene)
        self.assertEqual(249, len(result.object_ids))
        self.assertEqual(43_590, sum(len(scene.objects[item].mesh.vertices) for item in result.object_ids))
        self.assertEqual(85_202, sum(len(scene.objects[item].mesh.faces) for item in result.object_ids))
        self.assertTrue(any("keyframer animation" in warning for warning in result.warnings))


class BlendInspectorTests(unittest.TestCase):
    def test_uncompressed_block_table(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sample.blend"
            path.write_bytes(_minimal_blend())
            inspected = inspect_blend_file(path)
            self.assertEqual("405", inspected.header.version)
            self.assertEqual(8, inspected.header.pointer_size)
            self.assertEqual("little", inspected.header.byte_order)
            self.assertEqual(["DNA1", "OB\x00\x00"], [block.code for block in inspected.blocks])

    def test_gzip_wrapped_block_table(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sample.blend"
            path.write_bytes(gzip.compress(_minimal_blend()))
            inspected = inspect_blend_file(path)
            self.assertEqual("gzip", inspected.header.compression)
            self.assertEqual("405", inspected.header.version)

    def test_blender_5_versioned_header_and_large_blocks(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sample-v1.blend"
            path.write_bytes(_minimal_blend_v1())
            inspected = inspect_blend_file(path)
            self.assertEqual(1, inspected.header.file_format_version)
            self.assertEqual("0500", inspected.header.version)
            self.assertEqual(["DNA1", "OB\x00\x00"], [block.code for block in inspected.blocks])

    def test_real_repository_fixture_without_blender(self):
        fixture = Path(__file__).resolve().parents[2] / "tests" / "files" / "compositor" / "color" / "node_utility_blackbody.blend"
        if not fixture.is_file():
            self.skipTest("Blender source test fixture is not present in this checkout")
        inspected = inspect_blend_file(fixture)
        self.assertEqual("405", inspected.header.version)
        self.assertTrue(any(block.code == "DNA1" for block in inspected.blocks))

    def test_invalid_limits_and_missing_file_report_domain_error(self):
        with self.assertRaises(BlendFileError):
            inspect_blend_file("missing.blend", max_blocks=0)
        with self.assertRaisesRegex(BlendFileError, "Could not open"):
            inspect_blend_file(Path(tempfile.gettempdir()) / "nexus-missing.blend")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sample.blend"
            path.write_bytes(_minimal_blend())
            with self.assertRaisesRegex(BlendFileError, "size limit"):
                inspect_blend_file(path, max_decompressed_bytes=17)

    def test_zstandard_file_reports_decoder_requirement(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "compressed.blend"
            path.write_bytes(b"\x28\xb5\x2f\xfd" + b"fixture")
            try:
                import zstandard  # noqa: F401
            except ImportError:
                with self.assertRaisesRegex(BlendFileError, "Zstandard decoder"):
                    inspect_blend_file(path)
            else:
                with self.assertRaises(BlendFileError):
                    inspect_blend_file(path)


class BlendImportTests(unittest.TestCase):
    def test_reads_packed_image_connected_to_classic_blender_base_color(self):
        payload = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j8x8AAAAASUVORK5CYII="
        )

        class FakeBlock:
            def __init__(self, address, dna_type_name, fields, *, size=0, file_offset=0):
                self.addr_old = address
                self.dna_type_name = dna_type_name
                self.fields = fields
                self.size = size
                self.file_offset = file_offset

            def get(self, path, default=...):
                if path in self.fields:
                    return self.fields[path]
                if default is not ...:
                    return default
                raise KeyError(path)

        class FakeReader:
            def __init__(self, blocks):
                self.blocks = blocks
                self.handle = io.BytesIO(payload)

            def find_block_from_offset(self, address):
                return self.blocks.get(address)

        tree = FakeBlock(10, "bNodeTree", {(b"nodes", b"first"): 20, (b"links", b"first"): 30})
        image_node = FakeBlock(20, "bNode", {
            (b"idname",): "ShaderNodeTexImage", (b"id",): 50, (b"next",): 21,
        })
        material_node = FakeBlock(21, "bNode", {
            (b"idname",): "ShaderNodeBsdfPrincipled", (b"id",): 0, (b"next",): 0,
        })
        link = FakeBlock(30, "bNodeLink", {
            (b"fromnode",): 20, (b"fromsock",): 60, (b"tonode",): 21,
            (b"tosock",): 61, (b"next",): 0,
        })
        image = FakeBlock(50, "Image", {
            (b"packedfile",): 70, (b"name",): "texture.png", (b"id", b"name"): "IMtexture.png",
        })
        packed = FakeBlock(70, "PackedFile", {(b"size",): len(payload), (b"data",): 80})
        image_bytes = FakeBlock(80, "ImageBytes", {}, size=len(payload), file_offset=0)
        color_socket = FakeBlock(60, "bNodeSocket", {(b"name",): "Color"})
        base_socket = FakeBlock(61, "bNodeSocket", {(b"name",): "Base Color"})
        reader = FakeReader({block.addr_old: block for block in (
            tree, image_node, material_node, link, image, packed, image_bytes, color_socket, base_socket,
        )})
        material = FakeBlock(1, "Material", {(b"nodetree",): 10})
        assets, media_types, warnings = {}, {}, []
        maps = _read_blend_node_maps(reader, Path("scene.blend"), material, warnings, {}, assets, media_types, [0])
        asset_id = next(iter(assets))
        self.assertEqual("diffuse", next(iter(maps)))
        self.assertEqual(asset_id, maps["diffuse"])
        self.assertEqual(payload, assets[asset_id])
        self.assertEqual("image/png", media_types[asset_id])
        self.assertEqual([], warnings)

    def test_quaternion_and_axis_angle_object_rotations_convert_to_euler(self):
        class FakeBlock:
            def __init__(self, fields):
                self.fields = fields

            def get(self, path, default=...):
                key = path[0] if isinstance(path, tuple) else path
                if key in self.fields:
                    return self.fields[key]
                if default is not ...:
                    return default
                raise KeyError(key)

        quaternion = FakeBlock({b"rotmode": 0, b"quat": [math.sqrt(0.5), 0.0, 0.0, math.sqrt(0.5)]})
        self.assertAlmostEqual(90.0, _rotation_degrees(quaternion)[2], places=5)
        axis_angle = FakeBlock({b"rotmode": 6, b"rotAxis": [0.0, 0.0, 1.0], b"rotAngle": math.pi / 2})
        self.assertAlmostEqual(90.0, _rotation_degrees(axis_angle)[2], places=5)

    def test_repository_fixture_imports_mesh_and_uvs_without_blender(self):
        fixture = Path(__file__).resolve().parents[2] / "tests" / "files" / "compositor" / "color" / "node_utility_blackbody.blend"
        if not fixture.is_file():
            self.skipTest("Blender source test fixture is not present in this checkout")
        scene = Scene()
        result = import_blend(fixture, scene)
        self.assertEqual(1, len(result.object_ids))
        cube = scene.objects[result.object_ids[0]]
        self.assertEqual("Cube", cube.name)
        self.assertEqual(8, len(cube.mesh.vertices))
        self.assertEqual(6, len(cube.mesh.faces))
        self.assertEqual("UVMap", cube.mesh.active_uv_map)
        self.assertEqual(24, sum(len(face) for face in cube.mesh.uv_maps["UVMap"]))
        self.assertTrue(any("Modifiers are not evaluated" in warning for warning in result.warnings))

    def test_gzip_wrapped_repository_fixture_imports(self):
        fixture = Path(__file__).resolve().parents[2] / "tests" / "files" / "compositor" / "color" / "node_utility_blackbody.blend"
        if not fixture.is_file():
            self.skipTest("Blender source test fixture is not present in this checkout")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "compressed.blend"
            with fixture.open("rb") as source, gzip.open(path, "wb") as target:
                while chunk := source.read(1024 * 1024):
                    target.write(chunk)
            scene = Scene()
            result = import_blend(path, scene)
            self.assertEqual(1, len(result.object_ids))
            self.assertEqual("Cube", scene.objects[result.object_ids[0]].name)

    def test_legacy_blender_mesh_arrays_and_uvs_import(self):
        fixture = Path(__file__).resolve().parents[2] / "tests" / "files" / "io_tests" / "blend_geometry" / "all_quads.blend"
        if not fixture.is_file():
            self.skipTest("Legacy Blender mesh fixture is not present in this checkout")
        scene = Scene()
        result = import_blend(fixture, scene)
        mesh = scene.objects[result.object_ids[0]].mesh
        self.assertEqual(8, len(mesh.vertices))
        self.assertEqual(6, len(mesh.faces))
        self.assertEqual("UVMap", mesh.active_uv_map)
        self.assertEqual(24, sum(len(face) for face in mesh.uv_maps["UVMap"]))

    def test_legacy_mesh_without_uvs_imports_without_inventing_map(self):
        fixture = Path(__file__).resolve().parents[2] / "tests" / "files" / "animation" / "cubesphere.blend"
        if not fixture.is_file():
            self.skipTest("Legacy Blender mesh fixture is not present in this checkout")
        scene = Scene()
        result = import_blend(fixture, scene)
        mesh = scene.objects[result.object_ids[0]].mesh
        self.assertEqual(386, len(mesh.vertices))
        self.assertEqual(384, len(mesh.faces))
        self.assertEqual({}, mesh.uv_maps)

    def test_legacy_multi_object_repository_fixture_preserves_meshes_and_transforms(self):
        fixture = Path(__file__).resolve().parents[2] / "tests" / "files" / "gameengine" / "framing_extend.blend"
        if not fixture.is_file():
            self.skipTest("Legacy multi-object Blender fixture is not present in this checkout")
        scene = Scene()
        result = import_blend(fixture, scene)
        self.assertEqual(9, len(result.object_ids))
        imported = [scene.objects[object_id] for object_id in result.object_ids]
        self.assertEqual(["Cube", *(f"Cube.{index:03}" for index in range(1, 9))], [obj.name for obj in imported])
        self.assertTrue(all(len(obj.mesh.vertices) == 8 and len(obj.mesh.faces) == 6 for obj in imported))
        self.assertEqual((0.0, 0.0, 0.0), imported[0].position)
        self.assertAlmostEqual(-5.0660853, imported[1].position[0], places=5)
        self.assertAlmostEqual(0.3881984, imported[1].scale[0], places=5)

    def test_blend_import_preserves_material_slots_face_assignments_and_nexus_roundtrip(self):
        fixture = Path(__file__).resolve().parents[2] / "tests" / "files" / "gameengine" / "framing_extend.blend"
        if not fixture.is_file():
            self.skipTest("Legacy Blender multi-material fixture is not present in this checkout")
        scene = Scene()
        result = import_blend(fixture, scene)
        self.assertEqual(5, len(scene.materials))
        meshes = [scene.objects[object_id].mesh for object_id in result.object_ids]
        self.assertEqual(54, sum(sum(value is not None for value in mesh.face_material_ids) for mesh in meshes))
        self.assertTrue(all(material_id in scene.materials
                            for mesh in meshes for material_id in mesh.face_material_ids if material_id))
        scene.validate()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "materials.nexus"
            save_scene_project(path, name="Imported materials", scene=scene)
            reopened = load_scene_project(path)
        self.assertEqual(scene.to_dict(), reopened.scene.to_dict())

    def test_zstandard_compressed_legacy_repository_fixture_imports(self):
        try:
            import zstandard
        except ImportError:
            self.skipTest("Optional zstandard decoder is not installed")
        fixture = Path(__file__).resolve().parents[2] / "tests" / "files" / "gameengine" / "framing_extend.blend"
        if not fixture.is_file():
            self.skipTest("Legacy multi-object Blender fixture is not present in this checkout")
        with tempfile.TemporaryDirectory() as directory:
            compressed = Path(directory) / "framing_extend_zstd.blend"
            payload = gzip.decompress(fixture.read_bytes())
            compressed.write_bytes(zstandard.ZstdCompressor().compress(payload))
            scene = Scene()
            result = import_blend(compressed, scene)
        self.assertEqual(9, len(result.object_ids))
        self.assertEqual("Cube.008", scene.objects[result.object_ids[-1]].name)

    def test_real_zstandard_repository_fixture_imports_mesh_hierarchy(self):
        try:
            import zstandard  # noqa: F401
        except ImportError:
            self.skipTest("Optional zstandard decoder is not installed")
        fixture = Path(__file__).resolve().parents[2] / "tests" / "files" / "alembic" / "cubes-hierarchy.blend"
        if not fixture.is_file():
            self.skipTest("Blender Zstandard hierarchy fixture is not present in this checkout")
        self.assertEqual(b"(\xb5/\xfd", fixture.read_bytes()[:4])
        scene = Scene()
        result = import_blend(fixture, scene)
        self.assertEqual(13, len(result.object_ids))
        imported_ids = set(result.object_ids)
        self.assertEqual(12, sum(scene.objects[object_id].parent_id in imported_ids for object_id in result.object_ids))
        self.assertTrue(all(len(scene.objects[object_id].mesh.vertices) == 8 for object_id in result.object_ids))

    def test_real_zstandard_repository_fixture_imports_uv_layer(self):
        try:
            import zstandard  # noqa: F401
        except ImportError:
            self.skipTest("Optional zstandard decoder is not installed")
        fixture = Path(__file__).resolve().parents[2] / "tests" / "files" / "alembic" / "T77021-multiple-uvmaps-animated-mesh.blend"
        if not fixture.is_file():
            self.skipTest("Blender Zstandard UV fixture is not present in this checkout")
        self.assertEqual(b"(\xb5/\xfd", fixture.read_bytes()[:4])
        scene = Scene()
        result = import_blend(fixture, scene)
        self.assertEqual(1, len(result.object_ids))
        mesh = scene.objects[result.object_ids[0]].mesh
        self.assertEqual("UVMap", mesh.active_uv_map)
        self.assertEqual(24, sum(len(face) for face in mesh.uv_maps["UVMap"]))

    def test_unsupported_blend_does_not_mutate_scene(self):
        scene = Scene()
        original = scene.add_box("Existing", (1.0, 1.0, 1.0))
        before = set(scene.objects)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "no-mesh.blend"
            path.write_bytes(_minimal_blend())
            with self.assertRaisesRegex(BlendImportError, "SDNA schema"):
                import_blend(path, scene)
        self.assertEqual(before, set(scene.objects))
        self.assertIn(original.id, scene.objects)

    def test_zstandard_payload_reports_optional_dependency_without_scene_change(self):
        scene = Scene()
        before = set(scene.objects)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "compressed.blend"
            path.write_bytes(b"\x28\xb5\x2f\xfdfixture")
            try:
                import zstandard  # noqa: F401
            except ImportError:
                with self.assertRaisesRegex(BlendImportError, "optional zstandard decoder"):
                    import_blend(path, scene)
                self.assertEqual(before, set(scene.objects))


class UniversalStandaloneImportTests(unittest.TestCase):
    def test_staged_import_rejects_existing_identifier_collision_without_mutation(self):
        from nexus_studio.universal_import import UniversalImportResult, _commit_import

        target = Scene()
        existing = target.add_box("Keep this object", (1, 1, 1))
        before = target.to_dict()
        staged = Scene.from_dict(before)
        result = UniversalImportResult("obj", (existing.id,), ())
        with self.assertRaisesRegex(UniversalImportError, "conflict with existing scene data"):
            _commit_import(target, staged, result)
        self.assertEqual(before, target.to_dict())

    def test_universal_import_preserves_original_bytes_and_budget_failure_is_atomic(self):
        source_text = ("solid triangle\nfacet normal 0 0 1\nouter loop\n"
                       "vertex 0 0 0\nvertex 1 0 0\nvertex 0 1 0\n"
                       "endloop\nendfacet\nendsolid triangle\n")
        original = source_text.encode("ascii")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "triangle.stl"
            path.write_bytes(original)
            scene = Scene()
            existing = scene.add_box("Existing", (1, 1, 1))
            before_ids = set(scene.objects)
            result = import_asset(path, scene)
            self.assertEqual(before_ids | set(result.object_ids), set(scene.objects))
            self.assertEqual(1, len(result.source_documents))
            source = result.source_documents[0]
            self.assertEqual("triangle.stl", source.filename)
            self.assertEqual(original, result.assets[source.asset_id])
            self.assertIn("not a lossless scene converter", " ".join(result.warnings))
            project_path = Path(directory) / "round-trip.nexus"
            save_scene_project(
                project_path, name="Round trip", scene=scene,
                assets=result.assets, media_types=result.media_types,
                source_documents=result.source_documents,
            )
            reopened = load_scene_project(project_path)
            self.assertEqual(source, reopened.source_documents[0])
            self.assertEqual(original, reopened.metadata.read_asset(source.asset_id))

            rejected = Scene()
            prior = rejected.add_box("Keep", (1, 1, 1))
            prior_state = rejected.to_dict()
            with self.assertRaisesRegex(UniversalImportError, "512 MiB project asset budget"):
                import_asset(path, rejected, max_asset_bytes=len(original) - 1)
            self.assertEqual(prior_state, rejected.to_dict())

    def test_dispatches_blend_and_preserves_import_warnings(self):
        fixture = Path(__file__).resolve().parents[2] / "tests" / "files" / "compositor" / "color" / "node_utility_blackbody.blend"
        if not fixture.is_file():
            self.skipTest("Blender source test fixture is not present in this checkout")
        result = import_asset(fixture, Scene())
        self.assertEqual("blend", result.format)
        self.assertEqual(1, len(result.object_ids))
        self.assertTrue(result.warnings)

    def test_dispatches_3ds_structured_result_as_ids_and_warnings(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "facade.3ds"
            path.write_bytes(ThreeDSInterchangeTests._fixture())
            scene = Scene()
            result = import_asset(path, scene)
        self.assertEqual("3ds", result.format)
        self.assertEqual(1, len(result.object_ids))
        self.assertIsInstance(result.object_ids[0], str)
        self.assertTrue(any("keyframe animation" in warning for warning in result.warnings))

    def test_unimplemented_format_fails_without_scene_mutation(self):
        scene = Scene()
        before = set(scene.objects)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "model.max"
            with self.assertRaisesRegex(UniversalImportError, "not implemented"):
                import_asset(path, scene)
        self.assertEqual(before, set(scene.objects))


class ColladaImportTests(unittest.TestCase):
    def _write_dae(self, directory, primitive="""<triangles count="1"><input semantic="VERTEX" source="#vertices" offset="0"/><input semantic="TEXCOORD" source="#uv" offset="1" set="0"/><p>0 0 1 1 2 2</p></triangles>"""):
        path = Path(directory) / "scene.dae"
        path.write_text(f'''<?xml version="1.0" encoding="utf-8"?>
<COLLADA xmlns="http://www.collada.org/2005/11/COLLADASchema" version="1.4.1">
  <asset><unit name="half meter" meter="0.5"/><up_axis>Y_UP</up_axis></asset>
  <library_geometries><geometry id="geometry" name="Triangle"><mesh>
    <source id="positions"><float_array id="position-data" count="9">0 0 0 2 0 0 0 0 2</float_array><technique_common><accessor source="#position-data" count="3" stride="3"><param name="X" type="float"/><param name="Y" type="float"/><param name="Z" type="float"/></accessor></technique_common></source>
    <source id="uv"><float_array id="uv-data" count="6">0 0 1 0 0 1</float_array><technique_common><accessor source="#uv-data" count="3" stride="2"><param name="S" type="float"/><param name="T" type="float"/></accessor></technique_common></source>
    <vertices id="vertices"><input semantic="POSITION" source="#positions"/></vertices>{primitive}
  </mesh></geometry></library_geometries>
  <library_visual_scenes><visual_scene id="scene"><node id="node" name="Placed Triangle"><translate>1 2 3</translate><instance_geometry url="#geometry"/></node></visual_scene></library_visual_scenes>
  <scene><instance_visual_scene url="#scene"/></scene>
</COLLADA>''', encoding="utf-8")
        return path

    def test_triangle_import_keeps_uvs_and_bakes_units_axis_and_node_translation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self._write_dae(directory)
            scene = Scene()
            result = import_collada(path, scene)
            dispatched = import_asset(path, Scene())
        self.assertEqual(1, len(result.object_ids))
        imported = scene.objects[result.object_ids[0]]
        self.assertEqual("Placed Triangle", imported.name)
        self.assertEqual((0.5, -1.5, 1.0), imported.mesh.vertices[0])
        self.assertEqual((1.5, -1.5, 1.0), imported.mesh.vertices[1])
        self.assertEqual("UVMap", imported.mesh.active_uv_map)
        self.assertEqual([(0.0, 0.0), (1.0, 0.0), (0.0, 1.0)], imported.mesh.uv_maps["UVMap"][0])
        self.assertEqual("dae", dispatched.format)

    def test_polylist_imports_ngons_and_dtd_is_rejected_atomically(self):
        primitive = """<polylist count="1"><input semantic="VERTEX" source="#vertices" offset="0"/><vcount>3</vcount><p>0 1 2</p></polylist>"""
        with tempfile.TemporaryDirectory() as directory:
            path = self._write_dae(directory, primitive)
            scene = Scene()
            result = import_collada(path, scene)
            self.assertEqual(3, len(scene.objects[result.object_ids[0]].mesh.faces[0]))
            before = set(scene.objects)
            path.write_text('<!DOCTYPE COLLADA [<!ENTITY x "unsafe">]><COLLADA/>', encoding="utf-8")
            with self.assertRaisesRegex(ColladaImportError, "DTD and entity"):
                import_collada(path, scene)
            self.assertEqual(before, set(scene.objects))

    def test_opensim_collada_export_round_trips_world_transform_polygons_and_uvs(self):
        scene = Scene()
        obj = scene.add_box("House wall", (2.0, 1.0, 0.25))
        obj.position = (4.0, -2.0, 3.0)
        obj.rotation_degrees = (0.0, 0.0, 90.0)
        obj.mesh.uv_maps["UVMap"] = [[(0.0, 0.0)] * len(face) for face in obj.mesh.faces]
        obj.mesh.active_uv_map = "UVMap"
        with tempfile.TemporaryDirectory() as directory:
            path = export_collada(Path(directory) / "house.dae", scene, (obj.id,))
            imported_scene = Scene()
            result = import_collada(path, imported_scene)
        self.assertEqual(1, len(result.object_ids))
        imported = imported_scene.objects[result.object_ids[0]]
        self.assertEqual("House wall", imported.name)
        self.assertEqual(6, len(imported.mesh.faces))
        self.assertEqual("UVMap", imported.mesh.active_uv_map)
        self.assertAlmostEqual(2.875, min(point[2] for point in imported.mesh.vertices))
        self.assertAlmostEqual(3.5, min(point[0] for point in imported.mesh.vertices))

    def test_collada_export_bakes_parent_transforms_and_preserves_uvs_when_mirrored(self):
        scene = Scene()
        parent = scene.add_box("Assembly root", (1, 1, 1))
        child = scene.add_mesh("Textured child", MeshData(
            [(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)],
            {"UVMap": [[(0, 0), (1, 0), (0, 1)]]}, "UVMap",
        ))
        parent.position = (10, 0, 0)
        parent.scale = (-2, 2, 1)
        scene.set_parent(child.id, parent.id)
        child.position = (1, 0, 0)

        with tempfile.TemporaryDirectory() as directory:
            path = export_collada(Path(directory) / "assembly.dae", scene, (child.id,))
            root = ET.parse(path).getroot()
        ns = {"c": "http://www.collada.org/2005/11/COLLADASchema"}
        positions = [float(value) for value in root.findtext(
            "c:library_geometries/c:geometry/c:mesh/c:source/c:float_array", namespaces=ns
        ).split()]
        self.assertEqual([8.0, 0.0, 0.0, 6.0, 0.0, 0.0, 8.0, 2.0, 0.0], positions)
        polygon = root.find("c:library_geometries/c:geometry/c:mesh/c:polylist", ns)
        self.assertEqual("3", polygon.findtext("c:vcount", namespaces=ns))
        self.assertEqual(["2", "2", "1", "1", "0", "0"],
                         polygon.findtext("c:p", namespaces=ns).split())

    def test_opensim_collada_export_writes_diffuse_texture_sidecars_and_bindings(self):
        import zlib

        def chunk(kind, data):
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

        png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
        png += chunk(b"IDAT", zlib.compress(b"\x00\xff\x40\x20\xff")) + chunk(b"IEND", b"")
        scene = Scene()
        material = scene.add_material(Material(name="Copper Finish", texture_maps={"diffuse": "copper-image"}))
        obj = scene.add_box("Copper trim", (1.0, 0.1, 0.1))
        obj.material_id = material.id
        obj.mesh.uv_maps["UVMap"] = [[(0.0, 0.0)] * len(face) for face in obj.mesh.faces]
        obj.mesh.active_uv_map = "UVMap"

        with tempfile.TemporaryDirectory() as directory:
            path = export_collada(
                Path(directory) / "trim.dae",
                scene,
                (obj.id,),
                assets={"copper-image": png},
                media_types={"copper-image": "image/png"},
            )
            root = ET.parse(path).getroot()
            ns = {"c": "http://www.collada.org/2005/11/COLLADASchema"}
            self.assertIsNotNone(root.find("c:asset/c:created", ns))
            self.assertIsNotNone(root.find("c:asset/c:modified", ns))
            exported_material = root.find("c:library_materials/c:material", ns)
            self.assertEqual("Copper_Finish", exported_material.get("name"))
            self.assertEqual("Copper Finish", exported_material.findtext(
                "c:extra/c:technique/c:display_name", namespaces=ns
            ))
            self.assertEqual(
                ["asset", "library_effects", "library_geometries", "library_images", "library_materials", "library_visual_scenes", "scene"],
                [item.tag.rsplit("}", 1)[-1] for item in root],
            )
            image = root.find("c:library_images/c:image", ns)
            self.assertIsNotNone(image)
            image_path = image.findtext("c:init_from", namespaces=ns)
            self.assertIsNotNone(image_path)
            self.assertEqual(png, (path.parent / image_path).read_bytes())
            texture = root.find("c:library_effects/c:effect/c:profile_COMMON/c:technique/c:lambert/c:diffuse/c:texture", ns)
            self.assertIsNotNone(texture)
            self.assertEqual("sampler-0", texture.get("texture"))
            self.assertEqual("UVSET0", texture.get("texcoord"))
            uv_binding = root.find(
                "c:library_visual_scenes/c:visual_scene/c:node/c:instance_geometry/"
                "c:bind_material/c:technique_common/c:instance_material/c:bind_vertex_input", ns,
            )
            self.assertIsNotNone(uv_binding)
            self.assertEqual({"semantic": "UVSET0", "input_semantic": "TEXCOORD", "input_set": "0"},
                             uv_binding.attrib)
            sampler = root.find("c:library_effects/c:effect/c:profile_COMMON/c:newparam[@sid='sampler-0']/c:sampler2D/c:source", ns)
            self.assertEqual("surface-0", sampler.text)
            surface = root.find("c:library_effects/c:effect/c:profile_COMMON/c:newparam[@sid='surface-0']/c:surface/c:init_from", ns)
            self.assertEqual("image-0", surface.text)
            imported_scene = Scene()
            imported_result = import_collada(path, imported_scene)
            imported_object = imported_scene.objects[imported_result.object_ids[0]]
            self.assertEqual("Copper trim", imported_object.name)
            self.assertIsNotNone(imported_object.material_id)
            imported_material = imported_scene.materials[imported_object.material_id]
            self.assertEqual("Copper Finish", imported_material.name)
            imported_asset_id = imported_material.texture_maps["diffuse"]
            self.assertEqual(png, imported_result.assets[imported_asset_id])
            self.assertEqual("image/png", imported_result.media_types[imported_asset_id])
            dispatch_scene = Scene()
            dispatched = import_asset(path, dispatch_scene)
            self.assertEqual(png, dispatched.assets[imported_asset_id])
            budget_scene = Scene()
            budget_result = import_collada(path, budget_scene, max_asset_bytes=0)
            self.assertEqual({}, budget_result.assets)
            self.assertTrue(any("project asset budget" in warning for warning in budget_result.warnings))

    def test_collada_round_trip_preserves_distinct_diffuse_images_per_face(self):
        import zlib

        def png(color):
            def chunk(kind, data):
                return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
            data = b"\x89PNG\r\n\x1a\n"
            data += chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
            data += chunk(b"IDAT", zlib.compress(b"\x00" + bytes(color)))
            return data + chunk(b"IEND", b"")

        red_image = png((255, 20, 10, 255))
        blue_image = png((10, 30, 255, 255))
        scene = Scene()
        red = scene.add_material(Material(name="Red wall", texture_maps={"diffuse": "image:red"}))
        blue = scene.add_material(Material(name="Blue roof", texture_maps={"diffuse": "image:blue"}))
        obj = scene.add_box("Textured house", (2, 2, 2))
        obj.material_id = red.id
        obj.mesh.face_material_ids = [None] * len(obj.mesh.faces)
        obj.mesh.face_material_ids[1] = blue.id
        obj.mesh.uv_maps["UVMap"] = [[(0, 0)] * len(face) for face in obj.mesh.faces]
        obj.mesh.active_uv_map = "UVMap"
        with tempfile.TemporaryDirectory() as directory:
            path = export_collada(
                Path(directory) / "house.dae", scene, (obj.id,),
                assets={"image:red": red_image, "image:blue": blue_image},
                media_types={"image:red": "image/png", "image:blue": "image/png"},
            )
            root = ET.parse(path).getroot()
            ns = {"c": "http://www.collada.org/2005/11/COLLADASchema"}
            self.assertEqual(2, len(root.findall(
                "c:library_geometries/c:geometry/c:mesh/c:polylist", ns
            )))
            material_bindings = root.findall(
                "c:library_visual_scenes/c:visual_scene/c:node/c:instance_geometry/"
                "c:bind_material/c:technique_common/c:instance_material", ns,
            )
            self.assertEqual(2, len(material_bindings))
            self.assertTrue(all(binding.find("c:bind_vertex_input", ns) is not None
                                for binding in material_bindings))
            imported_scene = Scene()
            imported = import_collada(path, imported_scene)
        result_obj = imported_scene.objects[imported.object_ids[0]]
        self.assertIsNone(result_obj.material_id)
        self.assertEqual(len(result_obj.mesh.faces), len(result_obj.mesh.face_material_ids))
        face_material_ids = result_obj.mesh.face_material_ids
        assigned_images = {
            imported.assets[imported_scene.materials[material_id].texture_maps["diffuse"]]
            for material_id in face_material_ids
            if material_id is not None
        }
        self.assertEqual({red_image, blue_image}, assigned_images)
        with tempfile.TemporaryDirectory() as directory:
            second_path = export_collada(
                Path(directory) / "roundtrip.dae", imported_scene, (result_obj.id,),
                assets=imported.assets, media_types=imported.media_types,
            )
            second_root = ET.parse(second_path).getroot()
            ns = {"c": "http://www.collada.org/2005/11/COLLADASchema"}
            self.assertEqual(2, len(second_root.findall(
                "c:library_geometries/c:geometry/c:mesh/c:polylist", ns
            )))

    def test_opensim_collada_export_fails_if_a_diffuse_texture_asset_is_missing(self):
        scene = Scene()
        material = scene.add_material(Material(name="Missing", texture_maps={"diffuse": "absent"}))
        obj = scene.add_box("Textured object", (1.0, 1.0, 1.0))
        scene.create_planar_uv_map(obj.id, "UVMap")
        obj.material_id = material.id
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "missing_texture.dae"
            with self.assertRaisesRegex(ColladaExportError, "Diffuse texture asset is missing"):
                export_collada(path, scene, (obj.id,), assets={})
            self.assertFalse(path.exists())

    def test_opensim_collada_export_rejects_textured_material_without_active_uv_map(self):
        scene = Scene()
        material = scene.add_material(Material(name="Unmapped", texture_maps={"diffuse": "image"}))
        obj = scene.add_box("Unmapped object", (1.0, 1.0, 1.0))
        obj.material_id = material.id
        obj.mesh.uv_maps.clear()
        obj.mesh.active_uv_map = None
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "unmapped.dae"
            with self.assertRaisesRegex(ColladaExportError, "no active UV map"):
                export_collada(path, scene, (obj.id,), assets={"image": b"unused"})
            self.assertFalse(path.exists())

    def test_collada_texture_import_rejects_paths_outside_the_source_folder(self):
        import zlib

        def chunk(kind, data):
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

        png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
        png += chunk(b"IDAT", zlib.compress(b"\x00\xff\x40\x20\xff")) + chunk(b"IEND", b"")
        scene = Scene()
        material = scene.add_material(Material(name="Copper", texture_maps={"diffuse": "copper-image"}))
        obj = scene.add_box("Copper trim", (1.0, 0.1, 0.1))
        obj.material_id = material.id
        obj.mesh.uv_maps["UVMap"] = [[(0.0, 0.0)] * len(face) for face in obj.mesh.faces]
        obj.mesh.active_uv_map = "UVMap"

        with tempfile.TemporaryDirectory() as directory:
            bundle = Path(directory) / "bundle"
            bundle.mkdir()
            outside = Path(directory) / "outside.png"
            outside.write_bytes(png)
            dae = export_collada(
                bundle / "trim.dae", scene, (obj.id,),
                assets={"copper-image": png}, media_types={"copper-image": "image/png"},
            )
            text = dae.read_text(encoding="utf-8")
            texture_name = next(bundle.glob("NexusTexture_*.png")).name
            dae.write_text(text.replace(texture_name, "../outside.png"), encoding="utf-8")
            imported_scene = Scene()
            result = import_collada(dae, imported_scene)
            self.assertEqual({}, result.assets)
            self.assertTrue(any("inside the selected import package" in warning for warning in result.warnings))
            self.assertEqual(1, len(result.object_ids))

    def test_collada_import_loads_textures_from_safe_sibling_package_folder(self):
        import zlib

        def chunk(kind, data):
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

        png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
        png += chunk(b"IDAT", zlib.compress(b"\x00\xff\x40\x20\xff")) + chunk(b"IEND", b"")
        scene = Scene()
        material = scene.add_material(Material(name="Package texture", texture_maps={"diffuse": "image"}))
        obj = scene.add_box("Packaged house", (1, 1, 1))
        obj.material_id = material.id
        obj.mesh.uv_maps["UVMap"] = [[(0, 0)] * len(face) for face in obj.mesh.faces]
        obj.mesh.active_uv_map = "UVMap"
        with tempfile.TemporaryDirectory() as directory:
            package = Path(directory) / "asset-package"
            models = package / "models"
            textures = package / "textures"
            models.mkdir(parents=True)
            textures.mkdir()
            dae = export_collada(
                models / "house.dae", scene, (obj.id,),
                assets={"image": png}, media_types={"image": "image/png"},
            )
            sidecar = next(models.glob("NexusTexture_*.png"))
            sidecar.rename(textures / sidecar.name)
            dae.write_text(
                dae.read_text(encoding="utf-8").replace(sidecar.name, f"../textures/{sidecar.name}"),
                encoding="utf-8",
            )
            imported = import_collada(dae, Scene())
            imported_with_explicit_root = import_collada(dae, Scene(), asset_root=package)
            absolute_texture_dae = models / "absolute_texture.dae"
            absolute_texture_dae.write_text(
                dae.read_text(encoding="utf-8").replace(
                    f"../textures/{sidecar.name}", str((textures / sidecar.name).resolve()),
                ),
                encoding="utf-8",
            )
            imported_with_windows_path = import_collada(
                absolute_texture_dae, Scene(), asset_root=package,
            )
            with self.assertRaisesRegex(ColladaImportError, "asset root is unavailable"):
                import_collada(dae, Scene(), asset_root=package / "missing")
            with self.assertRaisesRegex(ColladaImportError, "asset root must contain"):
                import_collada(dae, Scene(), asset_root=textures)
        self.assertEqual([png], list(imported.assets.values()))
        self.assertEqual([png], list(imported_with_explicit_root.assets.values()))
        self.assertEqual([png], list(imported_with_windows_path.assets.values()))
        self.assertFalse(any("diffuse texture skipped" in warning for warning in imported.warnings))

    def test_opensim_collada_export_rejects_polygons_above_nlg_viewer_limit(self):
        scene = Scene()
        obj = scene.add_box("Large polygon", (1.0, 1.0, 1.0))
        corners = 4097
        obj.mesh.vertices = [
            (math.cos(2.0 * math.pi * index / corners), math.sin(2.0 * math.pi * index / corners), 0.0)
            for index in range(corners)
        ]
        obj.mesh.faces = [tuple(range(corners))]
        obj.mesh.face_smoothing = []
        obj.mesh.uv_maps.clear()
        obj.mesh.active_uv_map = None

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "too_many_corners.dae"
            with self.assertRaisesRegex(ColladaExportError, "NLG Viewer cannot import.*4,096 corners"):
                export_collada(path, scene, (obj.id,))
            self.assertFalse(path.exists())

    def test_high_poly_safety_limits_are_raised_for_scene_import(self):
        from nexus_studio import collada_io
        self.assertEqual(2 * 1024 * 1024 * 1024, collada_io.MAX_DAE_BYTES)
        self.assertEqual(10_000_000, collada_io.MAX_DAE_VERTICES)
        self.assertEqual(10_000_000, collada_io.MAX_DAE_POLYGONS)
        self.assertEqual(60_000_000, collada_io.MAX_DAE_INDICES)
        self.assertEqual(120_000_000, collada_io.MAX_DAE_FLOATS)

    def test_triangle_fan_and_strip_primitives_are_imported(self):
        primitives = (
            '<trifans count="1"><input semantic="VERTEX" source="#vertices" offset="0"/><p>0 1 2</p></trifans>',
            '<tristrips count="1"><input semantic="VERTEX" source="#vertices" offset="0"/><p>0 1 2</p></tristrips>',
        )
        with tempfile.TemporaryDirectory() as directory:
            for index, primitive in enumerate(primitives):
                path = self._write_dae(directory, primitive)
                scene = Scene()
                result = import_collada(path, scene)
                self.assertEqual(1, len(scene.objects[result.object_ids[0]].mesh.faces), index)


class GltfImportTests(unittest.TestCase):
    def test_repository_gltf_fixture_imports_mesh_instances_without_blender(self):
        fixture = Path(__file__).resolve().parents[2] / "tests" / "files" / "io_tests" / "gltf" / "import" / "test_import.gltf"
        if not fixture.is_file():
            self.skipTest("glTF repository fixture is not present in this checkout")
        scene = Scene()
        result = import_gltf(fixture, scene)
        dispatched = import_asset(fixture, Scene())
        self.assertEqual(2, len(result.object_ids))
        self.assertEqual("gltf", dispatched.format)
        self.assertGreater(sum(len(scene.objects[item].mesh.faces) for item in result.object_ids), 0)
        self.assertTrue(any("skins" in warning for warning in result.warnings))

    def test_glb_binary_mesh_import_and_y_up_transform(self):
        document = {
            "asset": {"version": "2.0"},
            "buffers": [{"byteLength": 66}],
            "bufferViews": [
                {"buffer": 0, "byteOffset": 0, "byteLength": 36},
                {"buffer": 0, "byteOffset": 36, "byteLength": 24},
                {"buffer": 0, "byteOffset": 60, "byteLength": 6},
            ],
            "accessors": [
                {"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3"},
                {"bufferView": 1, "componentType": 5126, "count": 3, "type": "VEC2"},
                {"bufferView": 2, "componentType": 5123, "count": 3, "type": "SCALAR"},
            ],
            "images": [{"uri": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j8x8AAAAASUVORK5CYII="}],
            "textures": [{"source": 0}],
            "materials": [{"name": "Test color", "pbrMetallicRoughness": {"baseColorFactor": [0.25, 0.5, 0.75, 0.8], "baseColorTexture": {"index": 0}}}],
            "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "TEXCOORD_0": 1}, "indices": 2, "material": 0}]}],
            "nodes": [{"name": "Placed", "mesh": 0, "translation": [1, 2, 3]}],
            "scenes": [{"nodes": [0]}], "scene": 0,
        }
        binary = struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0)
        binary += struct.pack("<6f", 0, 0, 1, 0, 0, 1)
        binary += struct.pack("<3H", 0, 1, 2)
        binary += b"\0" * ((-len(binary)) % 4)
        json_chunk = json.dumps(document, separators=(",", ":")).encode("utf-8")
        json_chunk += b" " * ((-len(json_chunk)) % 4)
        payload = b"glTF" + struct.pack("<II", 2, 12 + 8 + len(json_chunk) + 8 + len(binary))
        payload += struct.pack("<I4s", len(json_chunk), b"JSON") + json_chunk
        payload += struct.pack("<I4s", len(binary), b"BIN\0") + binary
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mesh.glb"
            path.write_bytes(payload)
            scene = Scene()
            result = import_gltf(path, scene)
            dispatched = import_asset(path, Scene())
        mesh = scene.objects[result.object_ids[0]].mesh
        self.assertEqual("Placed", scene.objects[result.object_ids[0]].name)
        self.assertEqual((1.0, -3.0, 2.0), mesh.vertices[0])
        self.assertEqual("UVMap", mesh.active_uv_map)
        self.assertEqual(1, len(scene.materials))
        material = next(iter(scene.materials.values()))
        self.assertEqual("Test color", material.name)
        self.assertEqual((0.25, 0.5, 0.75, 0.8), material.diffuse_color)
        self.assertEqual([material.id], mesh.face_material_ids)
        self.assertIn("diffuse", material.texture_maps)
        self.assertEqual(b"\x89PNG\r\n\x1a\n", result.assets[material.texture_maps["diffuse"]][:8])
        self.assertEqual("image/png", result.media_types[material.texture_maps["diffuse"]])
        self.assertEqual("glb", dispatched.format)
        self.assertIn(material.texture_maps["diffuse"], dispatched.assets)

    def test_external_buffer_path_traversal_is_rejected_without_scene_change(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "unsafe.gltf"
            path.write_text(json.dumps({"asset": {"version": "2.0"}, "buffers": [{"byteLength": 4, "uri": "../outside.bin"}]}), encoding="utf-8")
            scene = Scene()
            before = set(scene.objects)
            with self.assertRaisesRegex(GltfImportError, "escapes its project directory"):
                import_gltf(path, scene)
            self.assertEqual(before, set(scene.objects))


class MayaAsciiImportTests(unittest.TestCase):
    @staticmethod
    def _write_triangle(directory: str, *, transform: str = "", with_uvs: bool = False) -> Path:
        source = '''//Maya ASCII
currentUnit -l cm -a deg -t film;
createNode transform -n "Triangle";
createNode mesh -n "TriangleShape" -p "Triangle";
setAttr ".vt[0:2]" -type "float3" 0 0 0 100 0 0 0 100 0;
setAttr ".ed[0:2]" -type "float3" 0 1 0 1 2 0 2 0 0;
setAttr ".fc[0:0]" -type "polyFaces" f 3 0 1 2;
'''
        path = Path(directory) / "triangle.ma"
        path.write_text(source.replace('createNode transform -n "Triangle";',
                                        f'createNode transform -n "Triangle";\n{transform}'), encoding="utf-8")
        if with_uvs:
            content = path.read_text(encoding="utf-8")
            content = content.replace(
                'setAttr ".fc[0:0]" -type "polyFaces" f 3 0 1 2;',
                'setAttr ".uvst[0].uvsn" -type "string" "map1";\n'
                'setAttr -s 3 ".uvst[0].uvsp[0:2]" 0 0 1 0 0 1;\n'
                'setAttr ".fc[0:0]" -type "polyFaces" f 3 0 1 2 mu 0 3 0 1 2;')
            path.write_text(content, encoding="utf-8")
        return path

    def test_imports_mesh_and_dispatches_without_blender(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self._write_triangle(directory, transform='setAttr ".t" -type "double3" 100 0 0;')
            scene = Scene()
            result = import_maya_ascii(path, scene)
            dispatched = import_asset(path, Scene())
        self.assertEqual(1, len(result.object_ids))
        mesh = scene.objects[result.object_ids[0]].mesh
        self.assertEqual((1.0, -0.0, 0.0), mesh.vertices[0])
        self.assertEqual((2.0, -0.0, 0.0), mesh.vertices[1])
        self.assertEqual([(0, 1, 2)], mesh.faces)
        self.assertEqual("ma", dispatched.format)

    def test_imports_first_uv_set_as_per_corner_coordinates(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self._write_triangle(directory, with_uvs=True)
            scene = Scene()
            result = import_maya_ascii(path, scene)
            dispatched = import_asset(path, Scene())
        mesh = scene.objects[result.object_ids[0]].mesh
        self.assertEqual("map1", mesh.active_uv_map)

    def test_imports_all_uv_sets_and_diffuse_material_assignment(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "triangle.ma"
            texture_path = Path(directory) / "textures" / "wood.png"
            texture_path.parent.mkdir()
            texture = base64.b64decode(
                "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j8x8AAAAASUVORK5CYII="
            )
            texture_path.write_bytes(texture)
            path.write_text('''// Maya ASCII
currentUnit -l cm -a deg -t film;
createNode transform -n "Triangle";
createNode mesh -n "TriangleShape" -p "Triangle";
setAttr ".vt[0:2]" -type "float3" 0 0 0 100 0 0 0 100 0;
setAttr ".ed[0:2]" -type "float3" 0 1 0 1 2 0 2 0 0;
setAttr ".uvst[0].uvsn" -type "string" "map1";
setAttr -s 3 ".uvst[0].uvsp[0:2]" 0 0 1 0 0 1;
setAttr ".uvst[1].uvsn" -type "string" "map2";
setAttr -s 3 ".uvst[1].uvsp[0:2]" 0.2 0.2 0.8 0.2 0.2 0.8;
setAttr ".fc[0:0]" -type "polyFaces" f 3 0 1 2 mu 0 3 0 1 2 mu 1 3 0 1 2;
createNode lambert -n "Wood";
setAttr ".c" -type "float3" 0.4 0.2 0.1;
createNode file -n "WoodFile";
setAttr ".ftn" -type "string" "textures/wood.png";
connectAttr "WoodFile.oc" "Wood.c";
createNode shadingEngine -n "WoodSG";
connectAttr "Wood.oc" "WoodSG.ss";
connectAttr "TriangleShape.iog" "WoodSG.dsm" -na;
''', encoding="utf-8")
            scene = Scene()
            result = import_maya_ascii(path, scene)
            dispatched = import_asset(path, Scene())
        mesh = scene.objects[result.object_ids[0]].mesh
        self.assertEqual({"map1", "map2"}, set(mesh.uv_maps))
        self.assertEqual("map1", mesh.active_uv_map)
        self.assertEqual(1, len(scene.materials))
        material = next(iter(scene.materials.values()))
        self.assertEqual("Wood", material.name)
        self.assertEqual((0.4, 0.2, 0.1, 1.0), material.diffuse_color)
        self.assertEqual([material.id], mesh.face_material_ids)
        self.assertEqual(texture, result.assets[material.texture_maps["diffuse"]])
        self.assertEqual("image/png", result.media_types[material.texture_maps["diffuse"]])
        self.assertIn(material.texture_maps["diffuse"], dispatched.assets)
        self.assertEqual([[(0.0, 0.0), (1.0, 0.0), (0.0, 1.0)]], mesh.uv_maps["map1"])

    def test_rejects_invalid_mesh_without_changing_scene(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "broken.ma"
            path.write_text('''//Maya ASCII
createNode transform -n "Broken";
createNode mesh -n "BrokenShape" -p "Broken";
setAttr ".vt[0:2]" -type "float3" 0 0 0 1 0 0 0 1 0;
setAttr ".ed[0:2]" -type "float3" 0 1 0 1 2 0 2 0 0;
setAttr ".fc[0:0]" -type "polyFaces" f 3 0 1 9;
''', encoding="utf-8")
            scene = Scene()
            before = set(scene.objects)
            with self.assertRaises(MayaAsciiImportError):
                import_maya_ascii(path, scene)
            self.assertEqual(before, set(scene.objects))


if __name__ == "__main__":
    unittest.main()
