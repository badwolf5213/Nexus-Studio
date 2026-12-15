# SPDX-FileCopyrightText: 2024-2026 MenuuTUX and Maya Scene IO contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Bounded Maya ASCII (.ma) import, with no Maya bridge or binary .mb path."""

import os
import time
import traceback

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, StringProperty
from bpy.types import Operator
from bpy_extras.io_utils import ImportHelper

bl_info = {
    "name": "Maya ASCII Import (.ma)",
    "author": "MenuuTUX and Maya Scene IO contributors",
    "version": (1, 1, 0),
    "blender": (4, 2, 0),
    "location": "File > Import",
    "description": "Import Maya ASCII scenes without launching Maya or evaluating embedded scripts",
    "category": "Import-Export",
}

MAX_MA_BYTES = 512 * 1024 * 1024


class IMPORT_SCENE_OT_maya_ascii(Operator, ImportHelper):
    """Import Maya ASCII geometry, materials, skeleton, skin and animation."""

    bl_idname = "import_scene.maya_ascii"
    bl_label = "Maya ASCII (.ma)"
    bl_options = {'REGISTER', 'UNDO', 'PRESET'}

    filename_ext = ".ma"
    filter_glob: StringProperty(default="*.ma", options={'HIDDEN'})
    global_scale: FloatProperty(name="Scale", default=0.01, min=1e-6, max=1e6)
    apply_axis: BoolProperty(name="Convert Y-up to Z-up", default=True)
    import_meshes: BoolProperty(name="Meshes", default=True)
    import_materials: BoolProperty(name="Materials and Local Textures", default=True)
    import_blendshapes: BoolProperty(name="Blend Shapes", default=True)
    import_cameras: BoolProperty(name="Cameras", default=True)
    import_lights: BoolProperty(name="Lights", default=True)
    import_animation: BoolProperty(name="Animation", default=True)
    import_skeleton: BoolProperty(name="Skeleton", default=True)
    import_skin: BoolProperty(name="Skin Weights", default=True)
    orient_bones: BoolProperty(name="Orient Bones to Children", default=True)
    hidden_handling: EnumProperty(name="Hidden Objects", default='HIDE', items=(
        ('HIDE', "Keep Hidden", "Preserve hidden Maya objects in a hidden collection"),
        ('SKIP_HELPERS', "Skip Helpers", "Skip hidden rig helper geometry"),
        ('SHOW', "Show", "Import hidden Maya objects as visible"),
    ))

    def execute(self, context):
        filepath = bpy.path.abspath(self.filepath)
        try:
            if not os.path.isfile(filepath):
                raise OSError("The selected Maya ASCII file does not exist.")
            if os.path.getsize(filepath) > MAX_MA_BYTES:
                raise ValueError("Maya ASCII import is limited to 512 MiB to bound parser memory use.")
            from . import scene_builder

            started = time.monotonic()
            stats = scene_builder.build(filepath, self, report=self.report)
            self.report({'INFO'}, "Imported Maya ASCII in %.1fs (%d meshes, %d bones)" % (
                time.monotonic() - started, stats.get('meshes', 0), stats.get('bones', 0)))
            return {'FINISHED'}
        except Exception as exc:
            traceback.print_exc()
            self.report({'ERROR'}, "Maya ASCII import failed: %s" % str(exc)[:240])
            return {'CANCELLED'}


def menu_func_import(self, context):
    self.layout.operator(IMPORT_SCENE_OT_maya_ascii.bl_idname, text="Maya ASCII (.ma)")


def register():
    bpy.utils.register_class(IMPORT_SCENE_OT_maya_ascii)
    bpy.types.TOPBAR_MT_file_import.append(menu_func_import)


def unregister():
    bpy.types.TOPBAR_MT_file_import.remove(menu_func_import)
    bpy.utils.unregister_class(IMPORT_SCENE_OT_maya_ascii)
