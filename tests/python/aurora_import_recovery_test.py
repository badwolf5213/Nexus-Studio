# SPDX-License-Identifier: GPL-2.0-or-later
"""Regression coverage for importing from named and unnamed scenes."""
import hashlib
import json
import tempfile
from pathlib import Path
from unittest.mock import patch

import bpy
from bl_ui import aurora_migration as migration

original_filepath = bpy.data.filepath
assert not original_filepath, "This fixture expects the preview's unnamed factory scene."
assert not migration._scene_has_meaningful_unsaved_content(), \
    "The untouched startup Camera/Cube/Light must not demand a saved project."
assert migration.prepare_import_recovery("fixture empty", "No meaningful user content") is None

with tempfile.TemporaryDirectory() as folder:
    before = {obj.as_pointer() for obj in bpy.data.objects}
    bpy.ops.mesh.primitive_cube_add(size=2, location=(4, 0, 0))
    custom = bpy.context.object
    custom.name = "Recovery Fixture Object"
    assert migration._scene_has_meaningful_unsaved_content()
    with patch.object(migration.bpy.utils, "user_resource", return_value=folder):
        checkpoint = migration.prepare_import_recovery(
            "fixture unsaved", "Keep this unsaved object before import")
    path = Path(checkpoint["path"])
    assert path.is_file() and path.stat().st_size > 0
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    assert digest == checkpoint["sha256"]
    manifest = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
    assert manifest["sha256"] == digest and manifest["source_project"] is None
    assert bpy.data.filepath == original_filepath, "Temporary checkpoint renamed the active project."
    for obj in list(bpy.data.objects):
        if obj.as_pointer() not in before:
            mesh = obj.data if obj.type == 'MESH' else None
            bpy.data.objects.remove(obj, do_unlink=True)
            if mesh and mesh.users == 0:
                bpy.data.meshes.remove(mesh)
    path.unlink()
    path.with_suffix(".json").unlink()

print("PASS: unnamed startup import allowed; meaningful unsaved scene receives verified temporary recovery copy")
