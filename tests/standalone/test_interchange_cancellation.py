# SPDX-License-Identifier: GPL-2.0-or-later
"""Focused cancellation and rollback coverage for standalone interchange."""

from __future__ import annotations

import struct
import hashlib
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from aurora_standalone.obj_io import export_obj, import_obj
from aurora_standalone.collada_export import export_collada
from aurora_standalone.collada_io import import_collada
from aurora_standalone.scene import Material, MeshData, Scene
from aurora_standalone.stl_io import _BINARY_TRIANGLE, export_stl, import_stl
from aurora_standalone.task_control import TaskCancelled


class InterchangeCancellationTests(unittest.TestCase):
    def test_obj_import_cancels_during_record_parsing_without_scene_or_asset_changes(self):
        cancel = threading.Event()
        scene = Scene()
        existing = scene.add_box("Existing", (1.0, 1.0, 1.0))
        previous_ids = tuple(scene.objects)
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "large.obj"
            lines = [f"v {index} 0 0\n" for index in range(4500)]
            lines.extend(f"f {index + 1} {index + 2} {index + 3}\n" for index in range(0, 4500, 3))
            source.write_text("".join(lines), encoding="utf-8")

            def progress(done, total, phase):
                if phase == "Reading OBJ records" and done >= 1024:
                    cancel.set()

            with self.assertRaises(TaskCancelled):
                import_obj(source, scene, cancel_event=cancel, progress=progress)
        self.assertEqual(previous_ids, tuple(scene.objects))
        self.assertEqual("Existing", scene.objects[existing.id].name)
        self.assertEqual({}, scene.materials)

    def test_stl_import_cancels_during_binary_parse_without_scene_mutation(self):
        cancel = threading.Event()
        scene = Scene()
        previous_ids = tuple(scene.objects)
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "large.stl"
            with source.open("wb") as stream:
                stream.write(b"fixture".ljust(80, b"\0"))
                stream.write(struct.pack("<I", 4096))
                triangle = _BINARY_TRIANGLE.pack(0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0)
                stream.write(triangle * 4096)

            def progress(done, total, phase):
                if phase == "Reading binary STL":
                    cancel.set()

            with self.assertRaises(TaskCancelled):
                import_stl(source, scene, cancel_event=cancel, progress=progress)
        self.assertEqual(previous_ids, tuple(scene.objects))

    def test_collada_import_cancels_during_high_poly_geometry_parse(self):
        scene = Scene()
        vertices = [(float(index), float(index % 3), 0.0) for index in range(9000)]
        faces = [(index, index + 1, index + 2) for index in range(0, 9000, 3)]
        source_scene = Scene()
        obj = source_scene.add_mesh("Large DAE", MeshData(vertices, faces))
        cancel = threading.Event()
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "large.dae"
            export_collada(source, source_scene, (obj.id,))

            def progress(done, total, phase):
                if phase == "Building COLLADA geometry":
                    cancel.set()

            with self.assertRaises(TaskCancelled):
                import_collada(source, scene, cancel_event=cancel, progress=progress)
        self.assertEqual({}, scene.objects)

    def test_collada_export_cancellation_preserves_existing_dae(self):
        scene = Scene()
        vertices = [(float(index), float(index % 3), 0.0) for index in range(9000)]
        faces = [(index, index + 1, index + 2) for index in range(0, 9000, 3)]
        obj = scene.add_mesh("Large DAE", MeshData(vertices, faces))
        cancel = threading.Event()
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "model.dae"
            target.write_bytes(b"previous DAE")

            def progress(done, total, phase):
                if phase == "Writing COLLADA vertices":
                    cancel.set()

            with self.assertRaises(TaskCancelled):
                export_collada(target, scene, (obj.id,), cancel_event=cancel, progress=progress)
            self.assertEqual(b"previous DAE", target.read_bytes())
            self.assertEqual([target], list(Path(directory).iterdir()))

    def test_obj_export_cancellation_preserves_destination_and_removes_partial_file(self):
        scene = Scene()
        vertices = [(float(index), 0.0, 0.0) for index in range(6000)]
        faces = [(index, index + 1, index + 2) for index in range(0, 5997, 3)]
        scene.add_mesh("Large", MeshData(vertices, faces))
        cancel = threading.Event()
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "model.obj"
            target.write_bytes(b"previous complete export")

            def progress(done, total, phase):
                if phase == "Writing OBJ geometry":
                    cancel.set()

            with self.assertRaises(TaskCancelled):
                export_obj(target, scene, cancel_event=cancel, progress=progress)
            self.assertEqual(b"previous complete export", target.read_bytes())
            self.assertEqual([target], list(Path(directory).iterdir()))

    def test_stl_export_cancellation_preserves_destination(self):
        scene = Scene()
        obj = scene.add_box("Export", (1.0, 1.0, 1.0))
        cancel = threading.Event()
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "model.stl"
            target.write_bytes(b"previous export")

            def progress(done, total, phase):
                if phase == "Writing binary STL":
                    cancel.set()

            with self.assertRaises(TaskCancelled):
                export_stl(target, scene, (obj.id,), cancel_event=cancel, progress=progress)
            self.assertEqual(b"previous export", target.read_bytes())
            self.assertEqual([target], list(Path(directory).iterdir()))

    def test_successful_obj_import_and_export_still_complete(self):
        scene = Scene()
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "triangle.obj"
            target = Path(directory) / "roundtrip.obj"
            source.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n", encoding="utf-8")
            result = import_obj(source, scene)
            self.assertEqual(1, len(result.object_ids))
            export_obj(target, scene, result.object_ids)
            self.assertIn("f 1 2 3", target.read_text(encoding="utf-8"))

    def test_obj_round_trip_preserves_per_face_materials_and_traditional_map_sidecars(self):
        scene = Scene()
        payloads = {
            role: b"\x89PNG\r\n\x1a\n" + role.encode("ascii")
            for role in ("diffuse", "bump", "normal", "specular", "alpha")
        }
        first = scene.add_material(Material(
            name="Weathered oak", diffuse_color=(0.4, 0.2, 0.08, 0.9),
            texture_maps={role: f"asset:{role}" for role in payloads},
        ))
        second = scene.add_material(Material(name="Copper trim", diffuse_color=(0.8, 0.3, 0.1, 1.0)))
        obj = scene.add_box("Textured assembly", (2.0, 1.0, 1.0))
        obj.mesh.face_material_ids = [first.id, second.id, first.id, second.id, first.id, second.id]
        obj.mesh.uv_maps["UVMap"] = [[(0.0, 0.0)] * len(face) for face in obj.mesh.faces]
        obj.mesh.active_uv_map = "UVMap"
        assets = {f"asset:{role}": payload for role, payload in payloads.items()}
        media_types = {asset_id: "image/png" for asset_id in assets}
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "weathered house.obj"
            export_obj(target, scene, (obj.id,), assets=assets, media_types=media_types)
            obj_text = target.read_text(encoding="utf-8")
            mtl = target.with_suffix(".mtl")
            mtl_text = mtl.read_text(encoding="utf-8")
            self.assertIn("mtllib 'weathered house.mtl'", obj_text)
            self.assertEqual(6, obj_text.count("usemtl "))
            for directive in ("map_Kd ", "map_Bump ", "norm ", "map_Ks ", "map_d "):
                self.assertIn(directive, mtl_text)
            restored = Scene()
            result = import_obj(target, restored)
            self.assertEqual(1, len(result.object_ids))
            imported_mesh = restored.objects[result.object_ids[0]].mesh
            self.assertEqual(6, len(imported_mesh.face_material_ids))
            self.assertEqual(2, len(set(imported_mesh.face_material_ids)))
            self.assertEqual(set(assets.values()), set(result.assets.values()))
            imported_materials = list(restored.materials.values())
            self.assertEqual({"diffuse", "bump", "normal", "specular", "alpha"},
                             set().union(*(material.texture_maps.keys() for material in imported_materials)))

    def test_obj_material_publication_cancellation_restores_old_complete_file_set(self):
        scene = Scene()
        material = scene.add_material(Material(name="Fabric", texture_maps={"diffuse": "asset:fabric"}))
        obj = scene.add_box("Fabric panel", (1.0, 1.0, 1.0))
        obj.material_id = material.id
        payload = b"\x89PNG\r\n\x1a\nfabric"
        cancel = threading.Event()
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "panel.obj"
            mtl = target.with_suffix(".mtl")
            texture = Path(directory) / ("AuroraTexture_" + hashlib.sha256(payload).hexdigest() + ".png")
            target.write_bytes(b"old obj")
            mtl.write_bytes(b"old mtl")
            texture.write_bytes(b"old texture")
            real_replace = os.replace

            def cancel_after_first_publish(source, destination):
                result = real_replace(source, destination)
                if Path(source).parent.name.startswith(".aurora-obj-stage-"):
                    cancel.set()
                return result

            with patch("aurora_standalone.obj_io.os.replace", side_effect=cancel_after_first_publish):
                with self.assertRaises(TaskCancelled):
                    export_obj(target, scene, (obj.id,), assets={"asset:fabric": payload},
                               media_types={"asset:fabric": "image/png"}, cancel_event=cancel)
            self.assertEqual(b"old obj", target.read_bytes())
            self.assertEqual(b"old mtl", mtl.read_bytes())
            self.assertEqual(b"old texture", texture.read_bytes())
            self.assertEqual({target, mtl, texture}, set(Path(directory).iterdir()))


if __name__ == "__main__":
    unittest.main()
