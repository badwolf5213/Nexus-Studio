# SPDX-License-Identifier: GPL-2.0-or-later
"""Focused cancellation and rollback coverage for standalone interchange."""

from __future__ import annotations

import struct
import tempfile
import threading
import unittest
from pathlib import Path

from aurora_standalone.obj_io import export_obj, import_obj
from aurora_standalone.collada_export import export_collada
from aurora_standalone.collada_io import import_collada
from aurora_standalone.scene import MeshData, Scene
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


if __name__ == "__main__":
    unittest.main()
