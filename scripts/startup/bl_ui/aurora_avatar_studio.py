# SPDX-License-Identifier: GPL-2.0-or-later
"""Project-local avatar skeleton inspection and three-slot action preview."""

import math
import os
import time

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, StringProperty
from bpy.types import Operator, Panel
from bpy_extras.io_utils import ImportHelper

from . import aurora_modules as modules
from . import aurora_recovery as recovery
from . import aurora_skeleton_manager as skeletons


_SLOT_DEFAULTS = (
    {"label": "Walking", "action": "", "speed": 1.0, "loop": True},
    {"label": "Dancing", "action": "", "speed": 1.0, "loop": True},
    {"label": "Sitting", "action": "", "speed": 1.0, "loop": True},
)
_PREVIEW = None


def _slot_key(index):
    return "aurora_avatar_animation_slot_%d" % index


def _slot(scene, index):
    saved = scene.get(_slot_key(index), {})
    defaults = _SLOT_DEFAULTS[index - 1]
    if not hasattr(saved, "get"):
        saved = {}
    return {
        "label": str(saved.get("label", defaults["label"]))[:64],
        "action": str(saved.get("action", ""))[:128],
        "speed": min(4.0, max(0.1, float(saved.get("speed", 1.0)))),
        "loop": saved.get("loop", True) is True,
    }


def _save_slot(scene, index, value):
    scene[_slot_key(index)] = {
        "label": value["label"][:64], "action": value["action"][:128],
        "speed": min(4.0, max(0.1, float(value["speed"]))), "loop": bool(value["loop"]),
    }


def _action_items(_self, _context):
    return [("NONE", "No action", "Clear this slot's action assignment")] + [
        (action.name, action.name, "Blender Action datablock") for action in bpy.data.actions
    ]


def _target(context):
    name = context.scene.get("aurora_avatar_armature", "")
    obj = context.scene.objects.get(name) if name else None
    if obj and obj.type == 'ARMATURE':
        return obj
    active = context.object
    if active and active.type == 'ARMATURE':
        return active
    if active:
        for modifier in active.modifiers:
            if modifier.type == 'ARMATURE' and modifier.object and modifier.object.type == 'ARMATURE':
                return modifier.object
    return None


def _restore_preview(preserve_user_action=False):
    global _PREVIEW
    state = _PREVIEW
    _PREVIEW = None
    if state is None:
        return
    try:
        armature = state["armature"]
        animation_data = armature.animation_data
        if animation_data is not None:
            if not preserve_user_action:
                animation_data.action = state["old_action"]
            if not preserve_user_action and hasattr(animation_data, "action_slot"):
                try:
                    animation_data.action_slot = state["old_slot"]
                except (TypeError, ValueError, RuntimeError):
                    pass
    except (ReferenceError, RuntimeError, AttributeError):
        pass
    for track, muted in state["tracks"]:
        try:
            track.mute = muted
        except (ReferenceError, RuntimeError):
            pass
    if not state["had_animation_data"] and not preserve_user_action:
        try:
            armature.animation_data_clear()
        except (ReferenceError, RuntimeError, AttributeError):
            pass
    try:
        state["scene"].frame_set(state["old_frame"])
    except (ReferenceError, RuntimeError, AttributeError):
        pass


class VIEW3D_OT_aurora_avatar_set_armature(Operator):
    bl_idname = "view3d.aurora_avatar_set_armature"
    bl_label = "Use Selected Armature"
    bl_description = "Use the active armature, or the active mesh's Armature modifier target"

    def execute(self, context):
        armature = context.object if context.object and context.object.type == 'ARMATURE' else None
        if armature is None and context.object:
            armature = next((modifier.object for modifier in context.object.modifiers
                             if modifier.type == 'ARMATURE' and modifier.object and
                             modifier.object.type == 'ARMATURE'), None)
        if armature is None:
            self.report({'ERROR'}, "Select an armature or a mesh bound to one.")
            return {'CANCELLED'}
        context.scene["aurora_avatar_armature"] = armature.name
        if armature.get("aurora_skeleton_id"):
            context.scene["aurora_avatar_skeleton_id"] = armature["aurora_skeleton_id"]
            context.scene["aurora_avatar_skeleton_version"] = armature.get("aurora_skeleton_version", "")
            context.scene["aurora_avatar_skeleton_sha256"] = armature.get("aurora_skeleton_sha256", "")
        else:
            for key in ("aurora_avatar_skeleton_id", "aurora_avatar_skeleton_version",
                        "aurora_avatar_skeleton_sha256"):
                if key in context.scene:
                    del context.scene[key]
        return {'FINISHED'}


class VIEW3D_OT_aurora_avatar_from_skeleton(Operator):
    bl_idname = "view3d.aurora_avatar_from_skeleton"
    bl_label = "Create Avatar from Preferred Skeleton"
    bl_description = "Checkpoint this project, append the selected skeleton version and record its exact identity"
    bl_options = {'REGISTER'}
    skeleton_name: StringProperty(options={'HIDDEN'})
    skeleton_version: StringProperty(options={'HIDDEN'})
    skeleton_id: StringProperty(options={'HIDDEN'})
    skeleton_sha256: StringProperty(options={'HIDDEN'})

    @classmethod
    def poll(cls, _context):
        return _PREVIEW is None

    def invoke(self, context, _event):
        try:
            metadata, _package_path = skeletons.preferred_package()
        except (OSError, ValueError, TypeError) as exc:
            self.report({'ERROR'}, str(exc)[:180])
            return {'CANCELLED'}
        self.skeleton_name = metadata["name"]
        self.skeleton_version = metadata["version"]
        self.skeleton_id = metadata["id"]
        self.skeleton_sha256 = metadata["sha256"]
        return context.window_manager.invoke_props_dialog(self, width=500)

    def draw(self, _context):
        layout = self.layout
        layout.label(text="Create an armature from the preferred local skeleton?")
        layout.label(text=f"{self.skeleton_name} - {self.skeleton_version}", icon='ARMATURE_DATA')
        layout.label(text="A recovery checkpoint is created first. No body mesh is included.", icon='INFO')

    def execute(self, context):
        existing_objects = set()
        created_armature = None
        try:
            metadata, package_path = skeletons.preferred_package()
            if (metadata["name"] != self.skeleton_name or
                    metadata["version"] != self.skeleton_version or
                    metadata["id"] != self.skeleton_id or
                    metadata["sha256"] != self.skeleton_sha256):
                raise ValueError("Preferred skeleton changed after confirmation. Review it and try again.")
            recovery.snapshot(
                label="Before Avatar Setup",
                description="Recovery checkpoint before appending %s %s." %
                            (metadata["name"], metadata["version"]),
                protect=False,
            )
            existing_objects = {obj.as_pointer() for obj in context.scene.objects}
            result = bpy.ops.wm.aurora_skeleton_import('EXEC_DEFAULT', filepath=str(package_path))
            if result != {'FINISHED'}:
                raise RuntimeError("The preferred skeleton could not be appended.")
            armature = next((obj for obj in context.scene.objects
                             if obj.type == 'ARMATURE' and obj.get("aurora_skeleton_id") == metadata["id"]
                             and obj.as_pointer() not in existing_objects), None)
            if armature is None:
                raise RuntimeError("The skeleton import finished without a new armature in this scene.")
            created_armature = armature
            context.scene["aurora_avatar_armature"] = armature.name
            context.scene["aurora_avatar_skeleton_id"] = metadata["id"]
            context.scene["aurora_avatar_skeleton_version"] = metadata["version"]
            context.scene["aurora_avatar_skeleton_sha256"] = metadata["sha256"]
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            if created_armature is not None:
                armature_data = created_armature.data
                try:
                    bpy.data.objects.remove(created_armature, do_unlink=True)
                except (ReferenceError, RuntimeError):
                    pass
                if armature_data.users == 0:
                    try:
                        bpy.data.armatures.remove(armature_data)
                    except (ReferenceError, RuntimeError):
                        pass
            self.report({'ERROR'}, "Avatar setup stopped: " + str(exc)[:180])
            return {'CANCELLED'}
        self.report({'INFO'}, "Avatar armature created from the confirmed preferred skeleton version.")
        return {'FINISHED'}


class VIEW3D_OT_aurora_avatar_slot(Operator):
    bl_idname = "view3d.aurora_avatar_slot"
    bl_label = "Configure Animation Slot"
    slot: IntProperty(min=1, max=3)
    label: StringProperty(name="Slot Name", maxlen=64)
    action_name: EnumProperty(name="Action", items=_action_items)
    speed: FloatProperty(name="Playback Speed", default=1.0, min=0.1, max=4.0)
    loop: BoolProperty(name="Loop", default=True)

    def invoke(self, context, _event):
        if not 1 <= self.slot <= 3:
            return {'CANCELLED'}
        value = _slot(context.scene, self.slot)
        self.label = value["label"]
        self.action_name = value["action"] if bpy.data.actions.get(value["action"]) else "NONE"
        self.speed = value["speed"]
        self.loop = value["loop"]
        return context.window_manager.invoke_props_dialog(self, width=440)

    def execute(self, context):
        if not 1 <= self.slot <= 3:
            self.report({'ERROR'}, "Choose one of the three animation slots.")
            return {'CANCELLED'}
        value = {"label": self.label.strip() or _SLOT_DEFAULTS[self.slot - 1]["label"],
                 "action": "" if self.action_name == "NONE" else self.action_name,
                 "speed": self.speed, "loop": self.loop}
        _save_slot(context.scene, self.slot, value)
        return {'FINISHED'}


class VIEW3D_OT_aurora_avatar_import_bvh(Operator, ImportHelper):
    bl_idname = "view3d.aurora_avatar_import_bvh"
    bl_label = "Import BVH Animation"
    bl_description = "Import a BVH as a separate armature and Action for compatibility review"
    bl_options = {'REGISTER', 'UNDO'}
    filename_ext = ".bvh"
    filter_glob: StringProperty(default="*.bvh", options={'HIDDEN'})
    global_scale: FloatProperty(name="Scale", default=1.0, min=0.0001, max=1000000.0)
    frame_start: IntProperty(name="Start Frame", default=1, min=1)
    use_cyclic: BoolProperty(name="Loop", default=False)

    def execute(self, context):
        if context.mode != 'OBJECT':
            self.report({'ERROR'}, "Switch to Object Mode before importing BVH motion.")
            return {'CANCELLED'}
        try:
            filepath = bpy.path.abspath(self.filepath)
            size = os.path.getsize(filepath) if os.path.isfile(filepath) else 0
            if not 0 < size <= 100 * 1024 * 1024:
                raise ValueError("Choose an existing BVH file smaller than 100 MiB.")
        except (OSError, RuntimeError, ValueError) as exc:
            self.report({'ERROR'}, str(exc)[:180])
            return {'CANCELLED'}
        try:
            importer = getattr(bpy.ops.import_anim, "bvh", None)
        except (AttributeError, RuntimeError):
            importer = None
        if importer is None:
            self.report({'ERROR'}, "The Blender BVH importer is unavailable. Enable the bundled BVH import add-on.")
            return {'CANCELLED'}
        try:
            result = importer(filepath=filepath, target='ARMATURE',
                              global_scale=self.global_scale, frame_start=self.frame_start,
                              use_fps_scale=False, update_scene_fps=False,
                              update_scene_duration=False, use_cyclic=self.use_cyclic,
                              rotate_mode='NATIVE', axis_forward='-Z', axis_up='Y')
        except (AttributeError, OSError, RuntimeError, TypeError, ValueError) as exc:
            self.report({'ERROR'}, "BVH import failed: " + str(exc)[:180])
            return {'CANCELLED'}
        if result != {'FINISHED'}:
            self.report({'ERROR'}, "BVH importer did not finish.")
            return {'CANCELLED'}
        self.report({'INFO'}, "BVH imported as a separate armature. Review its skeleton before reuse.")
        return {'FINISHED'}


class VIEW3D_OT_aurora_avatar_play(Operator):
    bl_idname = "view3d.aurora_avatar_play"
    bl_label = "Preview Animation Slot"
    bl_options = {'INTERNAL'}
    slot: IntProperty(min=1, max=3)

    @classmethod
    def poll(cls, _context):
        return _PREVIEW is None

    def execute(self, context):
        global _PREVIEW
        armature = _target(context)
        if armature is None:
            self.report({'ERROR'}, "Choose an avatar armature first.")
            return {'CANCELLED'}
        if armature.library or armature.override_library or armature.data.library:
            self.report({'ERROR'}, "Linked or overridden armatures cannot be preview targets.")
            return {'CANCELLED'}
        value = _slot(context.scene, self.slot)
        action = bpy.data.actions.get(value["action"])
        if action is None:
            self.report({'ERROR'}, "Assign an available Action to this slot first.")
            return {'CANCELLED'}
        if not all(math.isfinite(float(v)) for v in action.frame_range):
            self.report({'ERROR'}, "The Action has an invalid frame range.")
            return {'CANCELLED'}
        start, end = map(float, action.frame_range)
        if end < start:
            self.report({'ERROR'}, "The Action frame range is invalid.")
            return {'CANCELLED'}
        old_frame = context.scene.frame_current + context.scene.frame_subframe
        had_animation_data = armature.animation_data is not None
        animation_data = armature.animation_data_create()
        if animation_data.use_tweak_mode:
            self.report({'ERROR'}, "Exit NLA tweak mode before previewing an avatar Action.")
            return {'CANCELLED'}
        tracks = [(track, track.mute) for track in animation_data.nla_tracks]
        _PREVIEW = {
            "scene": context.scene, "armature": armature,
            "had_animation_data": had_animation_data,
            "old_action": animation_data.action,
            "old_slot": getattr(animation_data, "action_slot", None),
            "tracks": tracks, "old_frame": old_frame,
            "action": action, "start": start, "end": end,
            "frame": start, "speed": value["speed"], "loop": value["loop"],
            "last_time": time.monotonic(), "stop": False,
        }
        try:
            animation_data.action = action
            if hasattr(animation_data, "action_slot"):
                slots = getattr(action, "slots", None)
                if slots and animation_data.action_slot is None:
                    compatible = next((slot for slot in slots
                                       if getattr(slot, "target_id_type", "OBJECT") == 'OBJECT'), None)
                    if compatible is not None:
                        animation_data.action_slot = compatible
            for track, _muted in tracks:
                track.mute = True
            _PREVIEW["preview_slot"] = getattr(animation_data, "action_slot", None)
            _PREVIEW["scene"].frame_set(int(start), subframe=start - int(start))
            self._timer = context.window_manager.event_timer_add(0.03, window=context.window)
            context.window_manager.modal_handler_add(self)
        except (RuntimeError, TypeError, ValueError, AttributeError) as exc:
            try:
                context.window_manager.event_timer_remove(self._timer)
            except (AttributeError, ReferenceError, RuntimeError):
                pass
            _restore_preview()
            self.report({'ERROR'}, "Could not start animation preview: " + str(exc)[:180])
            return {'CANCELLED'}
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if _PREVIEW is None:
            return {'CANCELLED'}
        if event.type in {'ESC', 'RIGHTMOUSE'}:
            _PREVIEW["stop"] = True
        if event.type != 'TIMER' or getattr(event, "timer", None) != self._timer:
            return {'PASS_THROUGH'}
        state = _PREVIEW
        try:
            scene_changed = context.scene.as_pointer() != state["scene"].as_pointer()
            animation_data = state["armature"].animation_data
            current_action = animation_data.action if animation_data else None
            current_slot = getattr(animation_data, "action_slot", None) if animation_data else None
        except ReferenceError:
            context.window_manager.event_timer_remove(self._timer)
            _restore_preview()
            return {'FINISHED'}
        if scene_changed:
            context.window_manager.event_timer_remove(self._timer)
            _restore_preview()
            self.report({'WARNING'}, "Scene changed; animation preview was stopped and restored.")
            return {'FINISHED'}
        if current_action != state["action"] or current_slot != state["preview_slot"]:
            context.window_manager.event_timer_remove(self._timer)
            _restore_preview(preserve_user_action=True)
            self.report({'WARNING'}, "Action changed during preview; the user's selection was kept.")
            return {'FINISHED'}
        if state["stop"]:
            context.window_manager.event_timer_remove(self._timer)
            _restore_preview()
            return {'FINISHED'}
        now = time.monotonic()
        fps = state["scene"].render.fps / state["scene"].render.fps_base
        state["frame"] += max(0.0, now - state["last_time"]) * fps * state["speed"]
        state["last_time"] = now
        if state["frame"] > state["end"]:
            length = state["end"] - state["start"]
            if state["loop"] and length > 0:
                state["frame"] = state["start"] + (state["frame"] - state["start"]) % length
            else:
                context.window_manager.event_timer_remove(self._timer)
                _restore_preview()
                return {'FINISHED'}
        frame = int(state["frame"])
        state["scene"].frame_set(frame, subframe=state["frame"] - frame)
        return {'RUNNING_MODAL'}

    def cancel(self, context):
        try:
            context.window_manager.event_timer_remove(self._timer)
        except (AttributeError, ReferenceError, RuntimeError):
            pass
        _restore_preview()


class VIEW3D_OT_aurora_avatar_stop(Operator):
    bl_idname = "view3d.aurora_avatar_stop"
    bl_label = "Stop Animation Preview"
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, _context):
        return _PREVIEW is not None

    def execute(self, _context):
        _PREVIEW["stop"] = True
        return {'FINISHED'}


class VIEW3D_OT_aurora_avatar_workspace(Operator):
    bl_idname = "view3d.aurora_avatar_workspace"
    bl_label = "Open Avatar Studio Workspace"
    bl_description = "Create a separate Avatar Studio workspace while preserving the current workspace"

    @classmethod
    def poll(cls, context):
        return context.window is not None and context.workspace is not None

    def execute(self, context):
        target = bpy.data.workspaces.get("Avatar Studio")
        if target is None:
            before = {workspace.as_pointer() for workspace in bpy.data.workspaces}
            if not bpy.ops.workspace.duplicate.poll():
                self.report({'WARNING'}, "Workspace duplication is unavailable in this context.")
                return {'CANCELLED'}
            result = bpy.ops.workspace.duplicate()
            created = [workspace for workspace in bpy.data.workspaces
                       if workspace.as_pointer() not in before]
            if result != {'FINISHED'} or len(created) != 1:
                self.report({'ERROR'}, "Could not identify the duplicated workspace.")
                return {'CANCELLED'}
            target = created[0]
            target.name = "Avatar Studio"
            for screen in target.screens:
                for area in screen.areas:
                    if area.type == 'VIEW_3D':
                        area.spaces.active.show_region_ui = True
        context.window.workspace = target
        return {'FINISHED'}


class VIEW3D_PT_aurora_avatar_studio(Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Motion"
    bl_label = "Avatar, Clothing and Animation Studio"
    bl_options = {'DEFAULT_CLOSED'}

    @classmethod
    def poll(cls, _context):
        return modules.enabled("avatar")

    def draw(self, context):
        layout = self.layout
        layout.operator("view3d.aurora_avatar_workspace", icon='WORKSPACE')
        skeleton_box = layout.box()
        skeleton_box.label(text="Skeleton Manager")
        default = skeletons.default_summary()
        skeleton_box.label(text="Preferred: " + default, icon='ARMATURE_DATA')
        create_avatar_row = skeleton_box.row()
        create_avatar_row.enabled = default != "No valid preferred skeleton is installed." and _PREVIEW is None
        create_avatar_row.operator("view3d.aurora_avatar_from_skeleton",
                                   text="Create Avatar from Preferred Skeleton", icon='OUTLINER_OB_ARMATURE')
        row = skeleton_box.row(align=True)
        row.operator("wm.aurora_skeleton_export", text="Install Selected Version", icon='EXPORT')
        row.operator("wm.aurora_skeleton_import", text="Append Version", icon='IMPORT')
        compare_row = skeleton_box.row()
        compare_row.enabled = skeletons.catalog_count() > 1
        compare_row.operator("wm.aurora_skeleton_compare", text="Compare Installed Versions")
        selected = context.object
        if selected and selected.type == 'ARMATURE' and selected.get("aurora_skeleton_id"):
            skeleton_box.operator("wm.aurora_skeleton_set_default", text="Make Selected the Preferred Default")
        target = _target(context)
        if target is None:
            layout.operator("view3d.aurora_avatar_set_armature", text="Choose Avatar Armature")
            layout.label(text="Select an armature or a bound mesh first.", icon='INFO')
        else:
            row = layout.row(align=True)
            row.label(text=target.name, icon='ARMATURE_DATA')
            row.operator("view3d.aurora_avatar_set_armature", text="Use Active")
            bones = target.data.bones
            roots = sum(bone.parent is None for bone in bones)
            missing_pelvis = bones.get("mPelvis") is None
            box = layout.box()
            box.label(text=f"Structural skeleton review: {len(bones)} bones / {roots} roots")
            box.label(text="mPelvis " + ("found" if not missing_pelvis else "missing"),
                      icon='CHECKMARK' if not missing_pelvis else 'ERROR')
            box.label(text="This is not OpenSim compatibility certification.")
        layout.operator("view3d.aurora_avatar_import_bvh", text="Import BVH Animation", icon='IMPORT')
        layout.label(text="Imported BVH creates a separate armature; review mappings before use.")
        preflight = layout.operator("wm.aurora_preflight_inspect", text="Inspect Selected Rig / Weights", icon='VIEWZOOM')
        preflight.scope = 'SELECTED'
        layout.label(text="Read-only check using the existing OpenSim mesh preflight.")
        layout.separator()
        layout.label(text="Three persistent project animation slots")
        for index in range(1, 4):
            value = _slot(context.scene, index)
            box = layout.box()
            box.label(text=f"Slot {index}: {value['label']}")
            action = bpy.data.actions.get(value["action"])
            if action:
                box.label(text=action.name + f" | {value['speed']:.2g}x" + (" | Loop" if value["loop"] else ""),
                          icon='ACTION')
            else:
                box.label(text="No Action assigned" if not value["action"] else "Assigned Action is unavailable",
                          icon='INFO')
            row = box.row(align=True)
            configure = row.operator("view3d.aurora_avatar_slot", text="Configure")
            configure.slot = index
            play = row.operator("view3d.aurora_avatar_play", text="Preview", icon='PLAY')
            play.slot = index
        if _PREVIEW is not None:
            layout.operator("view3d.aurora_avatar_stop", text="Stop Preview", icon='CANCEL')
        layout.label(text="Preview restores the prior action and frame when stopped.")
        layout.separator()
        tools = layout.row(align=True)
        tools.operator("wm.aurora_recovery_snapshot", text="Checkpoint", icon='FILE_BACKUP')
        tools.operator("view3d.aurora_ai_ask", text="Ask Alice", icon='QUESTION')
        layout.operator("wm.aurora_opensim_export", text="OpenSim COLLADA Export", icon='EXPORT')


classes = (
    *skeletons.classes,
    VIEW3D_OT_aurora_avatar_set_armature,
    VIEW3D_OT_aurora_avatar_from_skeleton,
    VIEW3D_OT_aurora_avatar_slot,
    VIEW3D_OT_aurora_avatar_import_bvh,
    VIEW3D_OT_aurora_avatar_play,
    VIEW3D_OT_aurora_avatar_stop,
    VIEW3D_OT_aurora_avatar_workspace,
    VIEW3D_PT_aurora_avatar_studio,
)
