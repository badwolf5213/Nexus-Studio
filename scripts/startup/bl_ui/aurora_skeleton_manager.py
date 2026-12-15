# SPDX-License-Identifier: GPL-2.0-or-later
"""Versioned local avatar skeleton packages; no embedded code is executed."""

import hashlib
import json
import math
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

import bpy
from bpy.props import BoolProperty, EnumProperty, StringProperty
from bpy.types import Operator
from bpy_extras.io_utils import ImportHelper
from mathutils import Matrix


_MAX_PACKAGE_BYTES = 256 * 1024 * 1024
_MAX_METADATA_BYTES = 16 * 1024 * 1024
_PLATFORMS = (
    ("OPENSIM_UNVERIFIED", "OpenSimulator (unverified)", "Profile label only; compatibility is not certified"),
    ("SL_REFERENCE", "Second Life naming reference", "Uses a viewer naming reference; not OpenSimulator certification"),
    ("CUSTOM", "Custom", "No platform compatibility claim"),
)


def _root():
    return Path(bpy.utils.user_resource('CONFIG', create=True)) / "aurora-skeleton-library"


def _digest(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _bone_records(armature_data):
    if armature_data is None or not armature_data.bones:
        raise ValueError("Skeleton has no bones.")
    if len(armature_data.bones) > 10000:
        raise ValueError("Skeleton exceeds the 10,000-bone structural inspection limit.")
    records = []
    for bone in armature_data.bones:
        head = tuple(float(value) for value in bone.head_local)
        tail = tuple(float(value) for value in bone.tail_local)
        matrix = tuple(float(bone.matrix_local[row][column]) for row in range(4) for column in range(4))
        if not all(math.isfinite(value) for value in (*head, *tail, *matrix)):
            raise ValueError("Skeleton contains non-finite rest-pose values: " + bone.name)
        records.append({
            "name": bone.name,
            "parent": bone.parent.name if bone.parent else "",
            "head": list(head),
            "tail": list(tail),
            "matrix": list(matrix),
            "deform": bool(bone.use_deform),
        })
    return sorted(records, key=lambda item: item["name"])


def _metadata_path(package_path):
    return package_path.with_suffix(".json")


def _validate_bone_records(records):
    if len(records) > 10000:
        raise ValueError("Skeleton metadata exceeds the structural inspection limit.")
    for record in records:
        if (not isinstance(record, dict) or
                not isinstance(record.get("name"), str) or not 0 < len(record["name"]) <= 63 or
                not isinstance(record.get("parent"), str) or len(record["parent"]) > 63 or
                type(record.get("deform")) is not bool):
            raise ValueError("Skeleton metadata contains an invalid bone record.")
        for key, size in (("head", 3), ("tail", 3), ("matrix", 16)):
            values = record.get(key)
            if (not isinstance(values, list) or len(values) != size or
                    any(type(value) not in (int, float) or not math.isfinite(value) for value in values)):
                raise ValueError("Skeleton metadata contains invalid rest-pose values.")


def _read_metadata(package_path, verify_checksum=True):
    package_path = Path(package_path)
    if package_path.suffix.lower() != ".blend" or not package_path.is_file():
        raise ValueError("Choose a local Blender skeleton package (.blend).")
    size = package_path.stat().st_size
    if not 0 < size <= _MAX_PACKAGE_BYTES:
        raise ValueError("Skeleton package is empty or exceeds the 256 MiB size limit.")
    metadata_path = _metadata_path(package_path)
    if metadata_path.stat().st_size > _MAX_METADATA_BYTES:
        raise ValueError("Skeleton package metadata exceeds the 16 MiB size limit.")
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        raise ValueError("Skeleton package metadata is missing or unreadable.") from None
    if (not isinstance(metadata, dict) or metadata.get("format") != "aurora-skeleton-v1" or
            not isinstance(metadata.get("id"), str) or not re.fullmatch(r"[0-9a-f]{32}", metadata["id"]) or
            not isinstance(metadata.get("name"), str) or len(metadata["name"]) > 128 or
            not isinstance(metadata.get("version"), str) or
            not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,31}", metadata["version"]) or
            not isinstance(metadata.get("armature_data"), str) or len(metadata["armature_data"]) > 63 or
            metadata.get("platform") not in {item[0] for item in _PLATFORMS} or
            not isinstance(metadata.get("sha256"), str) or
            not re.fullmatch(r"[0-9a-f]{64}", metadata["sha256"]) or
            not isinstance(metadata.get("bones"), list)):
        raise ValueError("Unsupported or incomplete skeleton package metadata.")
    _validate_bone_records(metadata["bones"])
    if verify_checksum and _digest(package_path) != metadata.get("sha256"):
        raise ValueError("Skeleton package checksum does not match its metadata.")
    return metadata


def _matrix_from_metadata(metadata):
    values = metadata.get("matrix_world")
    if not isinstance(values, list) or len(values) != 16:
        raise ValueError("Skeleton package has an invalid object transform.")
    if any(type(value) not in (int, float) or not math.isfinite(value) for value in values):
        raise ValueError("Skeleton package transform contains invalid values.")
    matrix = Matrix(tuple(tuple(float(values[row * 4 + column]) for column in range(4))
                          for row in range(4)))
    if abs(matrix.to_3x3().determinant()) < 1e-12:
        raise ValueError("Skeleton package object transform is singular.")
    return matrix


def _catalog_entries():
    entries = []
    if not _root().is_dir():
        return entries
    for metadata_path in _root().rglob("*.json"):
        package_path = metadata_path.with_suffix(".blend")
        if not package_path.is_file():
            continue
        try:
            metadata = _read_metadata(package_path, verify_checksum=False)
            entries.append((metadata, package_path))
        except (OSError, ValueError, TypeError):
            continue
    return sorted(entries, key=lambda pair: (pair[0].get("name", "").casefold(), pair[0].get("version", "")))


def _catalog_items(_self, _context):
    return [(metadata["id"], "%s · %s" % (metadata.get("name", "Skeleton"), metadata.get("version", "")),
             metadata.get("platform", "")) for metadata, _path in _catalog_entries()]


def _find_package(identifier):
    for metadata, package_path in _catalog_entries():
        if metadata.get("id") == identifier:
            return metadata, package_path
    raise ValueError("Installed skeleton version was not found.")


def _read_default():
    path = _root() / "default.json"
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict) or not isinstance(value.get("id"), str):
            return None
        metadata, package_path = _find_package(value["id"])
        return metadata, package_path
    except (OSError, ValueError, TypeError):
        return None


def default_summary():
    result = _read_default()
    if result is None:
        return "No valid preferred skeleton is installed."
    metadata, _package_path = result
    return "%s %s (%d bones)" % (metadata["name"], metadata["version"], len(metadata["bones"]))


def preferred_package():
    result = _read_default()
    if result is None:
        raise ValueError("Install and select a preferred skeleton version first.")
    metadata, package_path = result
    _read_metadata(package_path, verify_checksum=True)
    return metadata, package_path


def catalog_count():
    return len(_catalog_entries())


def _set_default(metadata, package_path):
    root = _root().resolve()
    package_path = Path(package_path).resolve()
    if not package_path.is_relative_to(root):
        raise ValueError("Only a version installed in the local skeleton library can be the preferred default.")
    _atomic_json(_root() / "default.json", {"id": metadata["id"], "package": str(package_path)})


class WM_OT_aurora_skeleton_export(Operator):
    bl_idname = "wm.aurora_skeleton_export"
    bl_label = "Install a Skeleton Version"
    bl_description = "Save only the selected armature data in the local versioned skeleton library"
    version: StringProperty(name="Version", default="1.0.0", maxlen=32)
    description: StringProperty(name="Description", maxlen=500)
    source: StringProperty(name="Source / License", maxlen=500)
    platform: EnumProperty(name="Compatibility Profile", items=_PLATFORMS, default="CUSTOM")
    make_default: BoolProperty(name="Set as Preferred Default", default=False)

    def invoke(self, context, _event):
        armature = context.object
        if armature is None or armature.type != 'ARMATURE':
            self.report({'ERROR'}, "Select an armature object first.")
            return {'CANCELLED'}
        return context.window_manager.invoke_props_dialog(self, width=520)

    def execute(self, context):
        armature = context.object
        if context.mode != 'OBJECT' or armature is None or armature.type != 'ARMATURE':
            self.report({'ERROR'}, "Select an armature object in Object Mode.")
            return {'CANCELLED'}
        version = self.version.strip()
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,31}", version):
            self.report({'ERROR'}, "Version must be a short alphanumeric label without path separators.")
            return {'CANCELLED'}
        if armature.library or armature.override_library or armature.data.library:
            self.report({'ERROR'}, "Linked or overridden armatures cannot be installed as editable skeleton versions.")
            return {'CANCELLED'}
        if armature.parent or armature.constraints or armature.animation_data:
            self.report({'ERROR'}, "Install a standalone armature without parents, constraints or Actions.")
            return {'CANCELLED'}
        folder_created = False
        try:
            bones = _bone_records(armature.data)
            matrix = armature.matrix_world.copy()
            matrix_world = [float(matrix[row][column]) for row in range(4) for column in range(4)]
            if (not all(math.isfinite(value) for value in matrix_world) or
                    abs(matrix.to_3x3().determinant()) < 1e-12):
                raise ValueError("Skeleton object has a non-finite or singular transform.")
            token = uuid.uuid4().hex
            folder = _root() / token
            folder.mkdir(parents=True, exist_ok=False)
            folder_created = True
            safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", armature.name).strip("._") or "Skeleton"
            package_path = folder / (safe_name[:80] + "-v" + version + ".blend")
            temporary = package_path.with_name(package_path.stem + ".tmp.blend")
            bpy.data.libraries.write(str(temporary), {armature.data}, fake_user=True, compress=True)
            if not temporary.is_file() or temporary.stat().st_size == 0:
                raise RuntimeError("Skeleton package was not created.")
            os.replace(temporary, package_path)
            metadata = {
                "format": "aurora-skeleton-v1", "id": token,
                "name": armature.name[:128], "version": version,
                "description": self.description.strip(), "source": self.source.strip(),
                "platform": self.platform, "armature_data": armature.data.name,
                "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "matrix_world": matrix_world, "bones": bones,
                "mPelvis_present": armature.data.bones.get("mPelvis") is not None,
                "sha256": _digest(package_path),
            }
            _atomic_json(_metadata_path(package_path), metadata)
            if self.make_default:
                try:
                    _set_default(metadata, package_path)
                except (OSError, ValueError) as exc:
                    self.report({'WARNING'}, "Skeleton installed, but default preference could not be saved: " + str(exc)[:120])
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            if folder_created:
                for created_path in (locals().get("temporary"), locals().get("package_path")):
                    if created_path is not None:
                        try:
                            Path(created_path).unlink(missing_ok=True)
                        except OSError:
                            pass
                if locals().get("package_path") is not None:
                    try:
                        _metadata_path(package_path).unlink(missing_ok=True)
                    except OSError:
                        pass
                try:
                    folder.rmdir()
                except OSError:
                    pass
            self.report({'ERROR'}, "Skeleton version was not installed: " + str(exc)[:180])
            return {'CANCELLED'}
        self.report({'INFO'}, "Installed skeleton version %s. Compatibility remains unverified." % version)
        return {'FINISHED'}


class WM_OT_aurora_skeleton_import(Operator, ImportHelper):
    bl_idname = "wm.aurora_skeleton_import"
    bl_label = "Append Skeleton Version"
    bl_description = "Validate and append a separate skeleton armature; do not replace the current project rig"
    filename_ext = ".blend"
    filter_glob: StringProperty(default="*.blend", options={'HIDDEN'})
    make_default: BoolProperty(name="Set as Preferred Default", default=False)

    def invoke(self, context, event):
        self.filepath = str(_root())
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        if context.mode != 'OBJECT':
            self.report({'ERROR'}, "Switch to Object Mode before importing a skeleton package.")
            return {'CANCELLED'}
        loaded_data = None
        created_object = None
        try:
            package_path = Path(bpy.path.abspath(self.filepath))
            metadata = _read_metadata(package_path)
            matrix = _matrix_from_metadata(metadata)
            with bpy.data.libraries.load(str(package_path), link=False) as (data_from, data_to):
                if metadata["armature_data"] not in data_from.armatures:
                    raise ValueError("The package armature data is missing.")
                data_to.armatures = [metadata["armature_data"]]
            loaded_data = data_to.armatures[0]
            actual_bones = _bone_records(loaded_data)
            if actual_bones != metadata["bones"]:
                raise ValueError("Skeleton bone records do not match the package contents.")
            obj = bpy.data.objects.new(metadata["name"][:128] + " " + metadata["version"][:32], loaded_data)
            created_object = obj
            context.collection.objects.link(obj)
            obj.matrix_world = matrix
            obj["aurora_skeleton_id"] = metadata["id"]
            obj["aurora_skeleton_version"] = metadata["version"]
            obj["aurora_skeleton_sha256"] = metadata["sha256"]
            obj["aurora_skeleton_platform_profile"] = metadata.get("platform", "CUSTOM")
            for selected in context.selected_objects:
                selected.select_set(False)
            obj.select_set(True)
            context.view_layer.objects.active = obj
            if self.make_default:
                try:
                    _set_default(metadata, package_path)
                except (OSError, ValueError) as exc:
                    self.report({'WARNING'}, "Skeleton imported, but default preference could not be saved: " + str(exc)[:120])
        except (OSError, RuntimeError, TypeError, ValueError, AttributeError) as exc:
            if created_object is not None:
                try:
                    bpy.data.objects.remove(created_object, do_unlink=True)
                except (ReferenceError, RuntimeError):
                    pass
            if loaded_data is not None and loaded_data.users == 0:
                try:
                    bpy.data.armatures.remove(loaded_data)
                except (ReferenceError, RuntimeError):
                    pass
            self.report({'ERROR'}, "Skeleton was not appended: " + str(exc)[:180])
            return {'CANCELLED'}
        self.report({'INFO'}, "Appended a separate skeleton version; the previous project armature was left in place.")
        return {'FINISHED'}


class WM_OT_aurora_skeleton_compare(Operator):
    bl_idname = "wm.aurora_skeleton_compare"
    bl_label = "Compare Skeleton Versions"
    first: EnumProperty(name="Earlier Version", items=_catalog_items)
    second: EnumProperty(name="Later Version", items=_catalog_items)

    def invoke(self, context, _event):
        entries = _catalog_entries()
        if len(entries) < 2:
            self.report({'ERROR'}, "Install at least two skeleton versions before comparing.")
            return {'CANCELLED'}
        self.first = entries[0][0]["id"]
        self.second = entries[1][0]["id"]
        return context.window_manager.invoke_props_dialog(self, width=520)

    def execute(self, _context):
        try:
            first, _ = _find_package(self.first)
            second, _ = _find_package(self.second)
            if first["id"] == second["id"]:
                raise ValueError("Choose two different skeleton versions.")
            old = {item["name"]: item for item in first["bones"]}
            new = {item["name"]: item for item in second["bones"]}
            added = sorted(new.keys() - old.keys())
            removed = sorted(old.keys() - new.keys())
            common = old.keys() & new.keys()
            parent_changes = sorted(name for name in common if old[name]["parent"] != new[name]["parent"])
            rest_changes = sorted(name for name in common
                                  if any(abs(float(a) - float(b)) > 1e-6
                                         for key in ("head", "tail", "matrix")
                                         for a, b in zip(old[name][key], new[name][key])))
            deform_changes = sum(old[name]["deform"] != new[name]["deform"] for name in common)
            summary = ("%s %s to %s %s: +%d bones, -%d, %d hierarchy, %d rest-pose, %d deform-flag changes. "
                       "Renames are reported as remove/add; retargeting is not performed." %
                       (first["name"], first["version"], second["name"], second["version"],
                        len(added), len(removed), len(parent_changes), len(rest_changes), deform_changes))
        except (KeyError, TypeError, ValueError) as exc:
            self.report({'ERROR'}, str(exc)[:220])
            return {'CANCELLED'}
        self.report({'INFO'}, summary[:240])
        return {'FINISHED'}


class WM_OT_aurora_skeleton_set_default(Operator):
    bl_idname = "wm.aurora_skeleton_set_default"
    bl_label = "Set Selected Skeleton as Default"

    def execute(self, context):
        armature = context.object
        if armature is None or armature.type != 'ARMATURE':
            self.report({'ERROR'}, "Select an installed skeleton armature first.")
            return {'CANCELLED'}
        identifier = armature.get("aurora_skeleton_id", "")
        try:
            metadata, package_path = _find_package(identifier)
            if _digest(package_path) != metadata.get("sha256"):
                raise ValueError("Installed skeleton checksum failed.")
            _set_default(metadata, package_path)
        except (OSError, ValueError) as exc:
            self.report({'ERROR'}, str(exc)[:220])
            return {'CANCELLED'}
        return {'FINISHED'}


classes = (
    WM_OT_aurora_skeleton_export,
    WM_OT_aurora_skeleton_import,
    WM_OT_aurora_skeleton_compare,
    WM_OT_aurora_skeleton_set_default,
)
