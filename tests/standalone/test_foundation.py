# SPDX-License-Identifier: GPL-2.0-or-later
"""Local-only tests for Blender-free project/file foundations."""

from __future__ import annotations

import gzip
import json
from pathlib import Path
import struct
import tempfile
import threading
import unittest
import zipfile

from aurora_standalone.blend_file import BlendFileError, inspect_blend_file
from aurora_standalone.project_format import NexusFormatError, load_project, save_project
from aurora_standalone.operations import OperationEngine, OperationError, OperationRequest, RecoveryManager
from aurora_standalone.scene import Material, Scene, SceneError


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


class OperationAndRecoveryTests(unittest.TestCase):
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
            inspect_blend_file(Path(tempfile.gettempdir()) / "aurora-missing.blend")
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


if __name__ == "__main__":
    unittest.main()
