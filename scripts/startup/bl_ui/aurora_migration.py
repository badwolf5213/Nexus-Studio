# SPDX-License-Identifier: GPL-2.0-or-later
"""Recovery-first model import and batch migration using Blender-native operators."""

import json
import hashlib
import os
from pathlib import Path
import time
import uuid

import bpy
from bpy.props import BoolProperty, CollectionProperty, EnumProperty, FloatProperty, StringProperty
from bpy.types import Operator, OperatorFileListElement, Panel
from bpy_extras.io_utils import ImportHelper

from . import aurora_modules as modules
from . import aurora_recovery as recovery


SUPPORTED = {
    ".blend", ".dae", ".fbx", ".max", ".ma", ".3ds", ".obj",
    ".stl", ".step", ".stp", ".gltf", ".glb", ".abc", ".usd",
    ".usda", ".usdc",
}
_MAX_BLEND_BYTES = 2 * 1024 * 1024 * 1024
_MAX_SOURCE_BYTES = 4 * 1024 * 1024 * 1024
_AXES = tuple((axis, axis, "Source coordinate axis") for axis in ("X", "-X", "Y", "-Y", "Z", "-Z"))
_DATA_COLLECTIONS = (
    "objects", "collections", "actions", "materials", "meshes", "curves",
    "armatures", "cameras", "lights", "textures", "images", "texts",
)


def _scene_has_meaningful_unsaved_content():
    """Ignore an empty or untouched Blender startup scene, including its default objects."""
    objects = list(bpy.context.scene.objects)
    if not objects:
        return False
    expected = {"Cube": "MESH", "Camera": "CAMERA", "Light": "LIGHT"}
    startup_transforms = {
        "Cube": ((0.0, 0.0, 0.0), (0.0, 0.0, 0.0)),
        "Camera": ((7.35889, -6.92579, 4.95831), (1.109319, 0.0, 0.814929)),
        "Light": ((4.076245, 1.005454, 5.903862), (0.650328, 0.055, 1.86639)),
    }
    for obj in objects:
        if expected.get(obj.name) != obj.type:
            return True
        location, rotation = startup_transforms[obj.name]
        if (any(abs(float(value) - target) > 1e-3 for value, target in zip(obj.location, location))
                or any(abs(float(value) - target) > 1e-3 for value, target in zip(obj.rotation_euler, rotation))):
            return True
        if any(abs(float(value) - 1.0) > 1e-6 for value in obj.scale):
            return True
        if obj.name == "Cube":
            if (obj.data is None or len(obj.data.vertices) != 8 or len(obj.data.edges) != 12
                    or len(obj.data.polygons) != 6 or obj.data.materials):
                return True
            corners = {tuple(round(float(value), 5) for value in vertex.co) for vertex in obj.data.vertices}
            expected_corners = {(x, y, z) for x in (-1.0, 1.0)
                                for y in (-1.0, 1.0) for z in (-1.0, 1.0)}
            if corners != expected_corners:
                return True
        if obj.name == "Camera" and (obj.data is None or obj.data.type != 'PERSP'
                                      or abs(float(obj.data.lens) - 50.0) > 1e-5):
            return True
        if obj.name == "Light" and (obj.data is None or obj.data.type != 'POINT'
                                     or abs(float(obj.data.energy) - 1000.0) > 1e-4
                                     or any(abs(float(value) - 1.0) > 1e-5 for value in obj.data.color)):
            return True
        if obj.animation_data or obj.constraints or obj.parent or obj.children:
            return True
    if set(bpy.context.scene.keys()) - {"_RNA_UI"}:
        return True
    return bool(bpy.data.materials or bpy.data.images or bpy.data.actions or
                any(text.as_string().strip() for text in bpy.data.texts))


def prepare_import_recovery(label, description):
    """Checkpoint saved projects or preserve meaningful unsaved work without renaming it."""
    if bpy.data.filepath:
        record = recovery.snapshot(label, description, protect=True)
        return {"path": str(recovery._directory() / record["file"]), "sha256": record["sha256"]}
    if not _scene_has_meaningful_unsaved_content():
        return None

    folder = Path(bpy.utils.user_resource('CONFIG', create=True)) / "aurora-recovery" / "unsaved-imports"
    folder.mkdir(parents=True, exist_ok=True)
    filename = time.strftime("%Y%m%dT%H%M%S", time.gmtime()) + "-" + uuid.uuid4().hex + ".blend"
    destination = folder / filename
    original = bpy.data.filepath
    result = bpy.ops.wm.save_as_mainfile(filepath=str(destination), copy=True, compress=True)
    if result != {'FINISHED'} or not destination.is_file() or destination.stat().st_size == 0 or bpy.data.filepath != original:
        destination.unlink(missing_ok=True)
        raise RuntimeError("Recovery could not verify a temporary copy of the unsaved scene; no import was started.")

    digest = hashlib.sha256()
    with destination.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    record = {"file": filename, "created": time.time(), "label": str(label)[:120],
              "description": str(description)[:2000], "sha256": digest.hexdigest(),
              "size": destination.stat().st_size, "source_project": None}
    manifest = destination.with_suffix(".json")
    temporary = manifest.with_suffix(".tmp")
    try:
        temporary.write_text(json.dumps(record, indent=2), encoding="utf-8")
        os.replace(temporary, manifest)
    finally:
        temporary.unlink(missing_ok=True)
    return {"path": str(destination), "sha256": record["sha256"]}


def _data_snapshot():
    return {
        name: {item.as_pointer() for item in getattr(bpy.data, name)}
        for name in _DATA_COLLECTIONS
    }


def _rollback_new_data(baseline):
    for item in list(bpy.data.objects):
        if item.as_pointer() not in baseline["objects"]:
            try:
                bpy.data.objects.remove(item, do_unlink=True)
            except (ReferenceError, RuntimeError):
                pass
    for name in reversed(_DATA_COLLECTIONS[1:]):
        collection = getattr(bpy.data, name)
        for item in list(collection):
            if item.as_pointer() not in baseline[name] and (item.users == 0 or name in {"collections", "texts"}):
                try:
                    if name == "collections":
                        collection.remove(item, do_unlink=True)
                    elif name == "texts":
                        collection.remove(item, do_unlink=True)
                    else:
                        collection.remove(item)
                except (ReferenceError, RuntimeError):
                    pass


def _ensure_addon(module_name):
    import addon_utils

    try:
        if not addon_utils.check(module_name)[0]:
            addon_utils.enable(module_name, default_set=False, persistent=False)
    except (ImportError, RuntimeError, ValueError) as exc:
        raise RuntimeError("Bundled importer %s is unavailable: %s" % (module_name, str(exc)[:160])) from None


def _append_blend(path):
    if path.stat().st_size > _MAX_BLEND_BYTES:
        raise RuntimeError("BLEND source exceeds the 2 GiB import limit.")
    with bpy.data.libraries.load(str(path), link=False) as (data_from, data_to):
        object_names = list(data_from.objects)
        if len(object_names) > 50000:
            raise RuntimeError("BLEND source exceeds the 50,000-object import limit.")
        if not object_names:
            raise RuntimeError("BLEND source contains no appendable objects.")
        data_to.objects = object_names
    imported = [obj for obj in data_to.objects if obj is not None]
    if not imported:
        raise RuntimeError("No objects could be appended from the BLEND source.")
    collection = bpy.data.collections.new("Imported BLEND - " + path.stem[:48])
    bpy.context.scene.collection.children.link(collection)
    for obj in imported:
        collection.objects.link(obj)
    return {'FINISHED'}


def _import(path, step_quality="HIGH", step_linear=0.05, step_angular=0.2):
    ext = path.suffix.lower()
    if ext == ".blend":
        return _append_blend(path)
    if ext == ".max":
        _ensure_addon("io_scene_max")
        operator = getattr(bpy.ops.import_scene, "max", None)
        if operator is None:
            raise RuntimeError("The bundled Autodesk MAX importer did not register its import operator.")
        return operator(filepath=str(path))
    if ext == ".ma":
        _ensure_addon("io_scene_maya_ascii")
        operator = getattr(bpy.ops.import_scene, "maya_ascii", None)
        if operator is None:
            raise RuntimeError("The bundled Maya ASCII importer did not register its import operator.")
        return operator(filepath=str(path))
    if ext in {".step", ".stp"}:
        from .aurora_step_import import import_step
        return import_step(path, step_quality, step_linear, step_angular)
    if ext == ".dae":
        operator = getattr(bpy.ops.wm, "collada_import", None)
        if operator is None:
            raise RuntimeError("COLLADA import is not enabled in this engine build; OpenSim COLLADA export remains available.")
        return operator(filepath=str(path))
    if ext in {".gltf", ".glb"}:
        _ensure_addon("io_scene_gltf2")
        operator = getattr(bpy.ops.import_scene, "gltf", None)
        if operator is None:
            raise RuntimeError("The bundled glTF importer did not register its import operator.")
        return operator(filepath=str(path))
    if ext == ".3ds":
        _ensure_addon("io_scene_3ds")
        operator = getattr(bpy.ops.import_scene, "max3ds", None)
        if operator is None:
            raise RuntimeError("The Autodesk 3DS importer is not bundled in this checkout.")
        return operator(filepath=str(path))

    operators = {
        ".fbx": (bpy.ops.wm, "fbx_import"),
        ".obj": (bpy.ops.wm, "obj_import"),
        ".stl": (bpy.ops.wm, "stl_import"),
        ".abc": (bpy.ops.wm, "alembic_import"),
        ".usd": (bpy.ops.wm, "usd_import"),
        ".usda": (bpy.ops.wm, "usd_import"),
        ".usdc": (bpy.ops.wm, "usd_import"),
    }
    target = operators.get(ext)
    operator = getattr(target[0], target[1], None) if target else None
    if operator is None:
        raise RuntimeError("No enabled Blender-native importer is available for %s." % ext)
    result = operator(filepath=str(path))
    if result != {'FINISHED'}:
        raise RuntimeError("The %s importer did not finish." % ext)
    return result


def _new_objects(baseline):
    return [obj for obj in bpy.data.objects if obj.as_pointer() not in baseline["objects"]]


def _apply_import_transform(objects, scale, forward, up):
    if forward[-1:] == up[-1:]:
        raise ValueError("Forward and up axes must use different coordinate axes.")
    if scale <= 0:
        raise ValueError("Import scale must be positive.")
    from bpy_extras.io_utils import axis_conversion
    from mathutils import Matrix

    conversion = axis_conversion(
        from_forward=forward, from_up=up, to_forward="-Y", to_up="Z",
    ).to_4x4()
    transform = Matrix.Scale(scale, 4) @ conversion
    created = {obj.as_pointer() for obj in objects}
    roots = [obj for obj in objects if obj.parent is None or obj.parent.as_pointer() not in created]
    for obj in roots:
        obj.matrix_world = transform @ obj.matrix_world


def _relink_exact_textures(objects, source_path):
    source_root = source_path.parent.resolve()
    missing = set()
    for obj in objects:
        materials = getattr(getattr(obj, "data", None), "materials", ())
        for material in materials:
            if not material or not material.use_nodes or not material.node_tree:
                continue
            for node in material.node_tree.nodes:
                image = getattr(node, "image", None)
                if image is None or image.packed_file or not image.filepath:
                    continue
                current = Path(bpy.path.abspath(image.filepath, library=image.library))
                if current.is_file():
                    continue
                relative = image.filepath[2:] if image.filepath.startswith("//") else image.filepath
                candidate = (source_root / relative).resolve()
                try:
                    within_source = candidate.is_relative_to(source_root)
                except AttributeError:
                    within_source = os.path.commonpath((str(source_root), str(candidate))) == str(source_root)
                if within_source and candidate.is_file():
                    image.filepath = str(candidate)
                    try:
                        image.reload()
                    except (RuntimeError, OSError):
                        missing.add(image.filepath)
                else:
                    missing.add(image.filepath)
    return sorted(missing)


def _migration_report(source_root, records):
    report = {
        "format": "aurora-universal-import-report-v1",
        "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source_directory": str(source_root),
        "files": records,
        "scope": "Blender-native conversion; source files are preserved.",
    }
    text = bpy.data.texts.new("Aurora Universal Import Report")
    text.write(json.dumps(report, ensure_ascii=False, indent=2))
    return report


def _run_import(path, scale=1.0, forward="-Y", up="Z", step_quality="HIGH", step_linear=0.05, step_angular=0.2):
    if path.stat().st_size > _MAX_SOURCE_BYTES:
        raise RuntimeError("Source file exceeds the 4 GiB import limit.")
    baseline = _data_snapshot()
    try:
        result = _import(path, step_quality, step_linear, step_angular)
        if result != {'FINISHED'}:
            raise RuntimeError("Importer did not finish.")
        objects = _new_objects(baseline)
        if not objects:
            raise RuntimeError("Import completed without creating scene objects.")
        _apply_import_transform(objects, scale, forward, up)
        missing = _relink_exact_textures(objects, path)
        return {
            "source": str(path),
            "status": "imported",
            "objects": len(objects),
            "meshes": sum(obj.type == 'MESH' for obj in objects),
            "missing_textures": missing,
            "scale": scale,
            "source_forward": forward,
            "source_up": up,
        }
    except Exception:
        _rollback_new_data(baseline)
        raise


class WM_OT_aurora_import_models(Operator, ImportHelper):
    bl_idname = "wm.aurora_import_models"
    bl_label = "Universal Model Import"
    bl_description = "Append models to the current scene without opening over the active project"
    bl_options = {'REGISTER', 'UNDO'}
    filename_ext = ".obj"
    filter_glob: StringProperty(
        default="*.blend;*.dae;*.fbx;*.max;*.ma;*.3ds;*.obj;*.stl;*.step;*.stp;*.gltf;*.glb;*.abc;*.usd;*.usda;*.usdc",
        options={'HIDDEN'},
    )
    files: CollectionProperty(type=OperatorFileListElement)
    directory: StringProperty(subtype='DIR_PATH')
    import_scale: FloatProperty(name="Import Scale", default=1.0, min=0.000001, max=1000000.0)
    source_forward: EnumProperty(name="Source Forward Axis", items=_AXES, default="-Y")
    source_up: EnumProperty(name="Source Up Axis", items=_AXES, default="Z")
    step_quality: EnumProperty(name="STEP Tessellation", items=[
        ("DRAFT", "Draft", ""), ("STANDARD", "Standard", ""),
        ("HIGH", "High Detail", ""), ("ULTRA", "Ultra Detail", ""),
        ("CUSTOM", "Custom", "")], default="HIGH")
    step_linear: FloatProperty(name="STEP Linear Tolerance (mm)", default=0.05, min=0.001, max=100)
    step_angular: FloatProperty(name="STEP Angular Tolerance (rad)", default=0.2, min=0.01, max=1.5)

    @classmethod
    def poll(cls, _context):
        return modules.enabled("migration")

    def invoke(self, context, _event):
        self.filepath = ""
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def draw(self, _context):
        layout = self.layout
        layout.prop(self, "import_scale")
        row = layout.row(align=True)
        row.prop(self, "source_forward")
        row.prop(self, "source_up")
        self.layout.prop(self, "step_quality")
        if self.step_quality == "CUSTOM":
            self.layout.prop(self, "step_linear")
            self.layout.prop(self, "step_angular")
        layout.label(text="Exact-path texture relinking only; ambiguous matches are reported.")

    def execute(self, context):
        selected_directory = bpy.path.abspath(self.directory) if self.directory else ""
        filepath = Path(bpy.path.abspath(self.filepath)).resolve() if self.filepath else None
        root = Path(selected_directory).resolve() if selected_directory else (filepath.parent if filepath else Path.cwd())
        paths = [root / item.name for item in self.files] if self.files else [
            filepath
        ]
        paths = sorted({path.resolve() for path in paths if path is not None}, key=lambda item: str(item).casefold())
        if not paths or any(not path.is_file() or path.suffix.lower() not in SUPPORTED for path in paths):
            self.report({'ERROR'}, "Select existing supported model files.")
            return {'CANCELLED'}
        try:
            checkpoint = prepare_import_recovery(
                "Before Universal Import",
                "Recovery checkpoint before importing %d model file(s)." % len(paths),
            )
        except (RuntimeError, ValueError, OSError) as exc:
            self.report({'ERROR'}, "Import stopped before scene changes: " + str(exc)[:180])
            return {'CANCELLED'}

        records = []
        context.window_manager.progress_begin(0, len(paths))
        try:
            for index, path in enumerate(paths, 1):
                context.window_manager.progress_update(index - 1)
                try:
                    records.append(_run_import(
                        path, self.import_scale, self.source_forward, self.source_up,
                        self.step_quality, self.step_linear, self.step_angular,
                    ))
                except (OSError, RuntimeError, ValueError, TypeError) as exc:
                    records.append({"source": str(path), "status": "failed", "error": str(exc)[:500]})
        finally:
            context.window_manager.progress_end()
        report = _migration_report(root, records)
        imported = sum(item["status"] == "imported" for item in records)
        failed = len(records) - imported
        self.report({'INFO' if imported else 'WARNING'},
                    "Imported %d of %d files; %d require attention. See Aurora Universal Import Report." %
                    (imported, len(records), failed))
        if checkpoint:
            self.report({'INFO'}, "Unsaved scene recovery copy: " + checkpoint["path"][:160])
        return {'FINISHED' if imported else 'CANCELLED'}


class WM_OT_aurora_migrate_folder(Operator):
    bl_idname = "wm.aurora_migrate_folder"
    bl_label = "Batch Import Folder to a New Project"
    directory: StringProperty(name="Source Folder", subtype='DIR_PATH')
    output: StringProperty(name="New Project File", subtype='FILE_PATH')
    recursive: BoolProperty(name="Include Subfolders", default=False)
    import_scale: FloatProperty(name="Import Scale", default=1.0, min=0.000001, max=1000000.0)
    source_forward: EnumProperty(name="Source Forward Axis", items=_AXES, default="-Y")
    source_up: EnumProperty(name="Source Up Axis", items=_AXES, default="Z")
    step_quality: EnumProperty(name="STEP Tessellation", items=[
        ("DRAFT", "Draft", ""), ("STANDARD", "Standard", ""),
        ("HIGH", "High Detail", ""), ("ULTRA", "Ultra Detail", ""),
        ("CUSTOM", "Custom", "")], default="HIGH")
    step_linear: FloatProperty(name="STEP Linear Tolerance (mm)", default=0.05, min=0.001, max=100)
    step_angular: FloatProperty(name="STEP Angular Tolerance (rad)", default=0.2, min=0.01, max=1.5)

    def invoke(self, context, _event):
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def draw(self, _context):
        self.layout.prop(self, "recursive")
        self.layout.prop(self, "import_scale")
        row = self.layout.row(align=True)
        row.prop(self, "source_forward")
        row.prop(self, "source_up")
        self.layout.prop(self, "step_quality")
        if self.step_quality == "CUSTOM":
            self.layout.prop(self, "step_linear")
            self.layout.prop(self, "step_angular")
        self.layout.label(text="Select a new destination .blend. Source files are preserved.")

    def execute(self, context):
        root = Path(bpy.path.abspath(self.directory)).resolve()
        dest = Path(bpy.path.abspath(self.output)).resolve()
        if not root.is_dir() or dest.suffix.lower() != ".blend":
            self.report({'ERROR'}, "Choose a source folder and a destination .blend file.")
            return {'CANCELLED'}
        if dest.exists():
            self.report({'ERROR'}, "Destination already exists. Choose a new filename.")
            return {'CANCELLED'}
        candidates = root.rglob("*") if self.recursive else root.iterdir()
        paths = sorted(
            (path.resolve() for path in candidates
             if not path.is_symlink() and path.is_file() and path.suffix.lower() in SUPPORTED),
            key=lambda item: str(item).casefold(),
        )
        if not paths:
            self.report({'ERROR'}, "No supported model files found.")
            return {'CANCELLED'}
        try:
            checkpoint = prepare_import_recovery(
                "Before Universal Migration",
                "Recovery checkpoint before importing %d model file(s)." % len(paths),
            )
        except (RuntimeError, ValueError, OSError) as exc:
            self.report({'ERROR'}, "Migration stopped before scene changes: " + str(exc)[:180])
            return {'CANCELLED'}

        records = []
        context.window_manager.progress_begin(0, len(paths))
        try:
            for index, path in enumerate(paths, 1):
                context.window_manager.progress_update(index - 1)
                try:
                    records.append(_run_import(
                        path, self.import_scale, self.source_forward, self.source_up,
                        self.step_quality, self.step_linear, self.step_angular,
                    ))
                except (OSError, RuntimeError, ValueError, TypeError) as exc:
                    records.append({"source": str(path), "status": "failed", "error": str(exc)[:500]})
        finally:
            context.window_manager.progress_end()
        _migration_report(root, records)
        if dest.exists():
            message = "Destination appeared during migration; imported scene is still open and source files are unchanged."
            if checkpoint:
                message += " Recovery: " + checkpoint["path"][:120]
            self.report({'ERROR'}, message)
            return {'CANCELLED'}
        try:
            result = bpy.ops.wm.save_as_mainfile(filepath=str(dest), check_existing=False)
            if result != {'FINISHED'}:
                raise RuntimeError("Blender did not save the migrated project.")
        except (RuntimeError, OSError) as exc:
            message = "Imported data remains in the open scene, but destination save failed: " + str(exc)[:140]
            if checkpoint:
                message += " Recovery: " + checkpoint["path"][:100]
            self.report({'ERROR'}, message)
            return {'CANCELLED'}
        imported = sum(item["status"] == "imported" for item in records)
        failed = len(records) - imported
        message = "Saved the new project with %d imported files; %d require attention." % (imported, failed)
        if checkpoint:
            message += " Recovery: " + checkpoint["path"][:100]
        self.report({'INFO' if imported else 'WARNING'}, message)
        return {'FINISHED'}


class VIEW3D_PT_aurora_migration(Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Utilities"
    bl_label = "Universal Model Import"
    bl_options = {'DEFAULT_CLOSED'}

    @classmethod
    def poll(cls, context):
        return modules.enabled("migration")

    def draw(self, _context):
        layout = self.layout
        layout.operator("wm.aurora_import_models", text="Import Models into Current Scene", icon='IMPORT')
        layout.operator("wm.aurora_migrate_folder", text="Batch Folder to New Project", icon='FILE_FOLDER')
        layout.separator()
        layout.label(text="Native: FBX, OBJ, STL and safe BLEND append.")
        layout.label(text="MAX, MA and 3DS use bundled importers.")
        layout.label(text="DAE import is build-dependent; OpenSim DAE export remains available.")
        layout.label(text="STEP requires compatible Open CASCADE runtime.")


classes = (WM_OT_aurora_import_models, WM_OT_aurora_migrate_folder, VIEW3D_PT_aurora_migration)
