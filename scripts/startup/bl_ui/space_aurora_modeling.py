# SPDX-License-Identifier: GPL-2.0-or-later
"""Workspace integration and docked modeling command panels for Aurora Nexus."""
import json
import math

import bpy
from bpy.props import EnumProperty
from bpy.types import Menu, Operator, Panel
from mathutils import Quaternion


_QUAD_VIEWS = {
    "TOP": Quaternion((1.0, 0.0, 0.0, 0.0)),
    "FRONT": Quaternion((math.sqrt(0.5), -math.sqrt(0.5), 0.0, 0.0)),
    "LEFT": Quaternion((0.5, -0.5, 0.5, 0.5)),
    "PERSP": None,
}


def ensure_modeling_workspace(window=None, remove_duplicate=True):
    """Return the single Modeling workspace, promoting the old Aurora tab if needed."""
    modeling = bpy.data.workspaces.get("Modeling")
    legacy = bpy.data.workspaces.get("Aurora Modeling")
    if modeling is None and legacy is not None:
        legacy.name = "Modeling"
        modeling = legacy
        legacy = None
    if modeling is None:
        return None
    if legacy is not None and remove_duplicate:
        manager = bpy.context.window_manager
        for open_window in manager.windows:
            if open_window.workspace == legacy:
                open_window.workspace = modeling
        bpy.data.workspaces.remove(legacy, do_unlink=True)
    if window is not None:
        window.workspace = modeling
    return modeling


def _area_key(window, area):
    try:
        area_index = next(index for index, item in enumerate(window.screen.areas) if item == area)
    except (AttributeError, StopIteration, ReferenceError):
        return None
    return "%s:%d" % (window.screen.name, area_index)


def _read_quad_states(workspace):
    try:
        saved = json.loads(workspace.get("aurora_modeling_quad_states", "{}"))
        return saved if isinstance(saved, dict) else {}
    except (TypeError, ValueError):
        return {}


def _view_state(view):
    return {
        "location": list(view.view_location),
        "rotation": list(view.view_rotation),
        "distance": float(view.view_distance),
        "perspective": view.view_perspective,
    }


def _save_quad_state(window, area):
    space = area.spaces.active
    if not space.region_quadviews:
        return
    key = _area_key(window, area)
    if key is None:
        return
    states = _read_quad_states(window.workspace)
    states[key] = [_view_state(view) for view in space.region_quadviews]
    window.workspace["aurora_modeling_quad_states"] = json.dumps(states, separators=(",", ":"))


def _restore_quad_state(window, area):
    key = _area_key(window, area)
    saved = _read_quad_states(window.workspace).get(key) if key else None
    space = area.spaces.active
    if not isinstance(saved, list) or len(saved) != len(space.region_quadviews):
        return False
    for view, state in zip(space.region_quadviews, saved):
        try:
            view.lock_rotation = False
            view.show_sync_view = False
            view.view_location = state["location"]
            view.view_rotation = state["rotation"]
            view.view_distance = state["distance"]
            view.view_perspective = state["perspective"]
        except (KeyError, TypeError, ValueError, AttributeError):
            return False
    return True


def _set_quad_defaults(window, area):
    """Set requested top/front/left/perspective views by their actual screen positions."""
    space = area.spaces.active
    views = list(space.region_quadviews)
    regions = [region for region in area.regions if region.type == 'WINDOW']
    if len(views) != 4 or len(regions) != 4:
        return False
    center_x = area.x + area.width * 0.5
    center_y = area.y + area.height * 0.5
    orientation_by_quadrant = {
        (True, False): "TOP",       # upper left
        (True, True): "FRONT",      # upper right
        (False, False): "LEFT",     # lower left
        (False, True): "PERSP",     # lower right
    }
    initial_location = tuple(space.region_3d.view_location)
    initial_distance = float(space.region_3d.view_distance)
    for region, view in zip(regions, views):
        right = region.x + region.width * 0.5 >= center_x
        upper = region.y + region.height * 0.5 >= center_y
        kind = orientation_by_quadrant[(upper, right)]
        view.lock_rotation = False
        view.show_sync_view = False
        view.view_location = initial_location
        view.view_distance = initial_distance
        if kind == "PERSP":
            view.view_perspective = 'PERSP'
        else:
            view.view_rotation = _QUAD_VIEWS[kind]
            view.view_perspective = 'ORTHO'
    return True


def set_quad_view(window, area, enabled):
    """Toggle Blender's native quad view while retaining each viewport's view state."""
    if window is None or area is None or area.type != 'VIEW_3D':
        return False
    space = area.spaces.active
    is_quad = bool(space.region_quadviews)
    if is_quad == enabled:
        return True
    region = next((item for item in area.regions if item.type == 'WINDOW'), None)
    if region is None:
        return False
    if is_quad:
        _save_quad_state(window, area)
    with bpy.context.temp_override(window=window, area=area, region=region):
        result = bpy.ops.screen.region_quadview()
    if result != {'FINISHED'}:
        return False
    if enabled:
        if not _restore_quad_state(window, area):
            def initialize_quad():
                try:
                    if area.type == 'VIEW_3D' and area.spaces.active.region_quadviews:
                        _set_quad_defaults(window, area)
                except ReferenceError:
                    pass
                return None

            bpy.app.timers.register(initialize_quad, first_interval=0.2)
    return True


def configure_modeling_area(area):
    if area.type != 'VIEW_3D':
        return
    space = area.spaces.active
    space.show_region_toolbar = True
    space.show_region_tool_header = False
    space.show_region_ui = True
    space.show_gizmo_navigate = False
    overlay = space.overlay
    overlay.show_text = True
    overlay.show_floor = True
    overlay.show_axis_x = True
    overlay.show_axis_y = True
    overlay.show_outline_selected = True


class WM_OT_aurora_modeling_layout(Operator):
    bl_idname = "wm.aurora_modeling_layout"
    bl_label = "Set Modeling View Layout"
    mode: EnumProperty(items=(
        ('SINGLE', "Single View", "Use one perspective viewport"),
        ('QUAD', "Quad View", "Use top, front, left and perspective views"),
    ), default='QUAD')

    @classmethod
    def poll(cls, context):
        return context.window is not None

    def execute(self, context):
        area = next((item for item in context.window.screen.areas if item.type == 'VIEW_3D'), None)
        if area is None:
            self.report({'ERROR'}, "The Modeling workspace has no 3D viewport.")
            return {'CANCELLED'}
        if not set_quad_view(context.window, area, self.mode == 'QUAD'):
            self.report({'ERROR'}, "Blender could not change the viewport layout.")
            return {'CANCELLED'}
        configure_modeling_area(area)
        area.tag_redraw()
        return {'FINISHED'}


class WM_OT_aurora_modeling_maximize(Operator):
    bl_idname = "wm.aurora_modeling_maximize"
    bl_label = "Maximize / Restore Modeling View"
    bl_description = "Use Blender's full-area toggle for the Modeling editor area"

    def execute(self, context):
        area = next((item for item in context.window.screen.areas if item.type == 'VIEW_3D'), None)
        if area is None:
            return {'CANCELLED'}
        region = next((item for item in area.regions if item.type == 'WINDOW'), None)
        if region is None:
            return {'CANCELLED'}
        with bpy.context.temp_override(window=context.window, area=area, region=region):
            return bpy.ops.screen.screen_full_area()


class TOPBAR_MT_aurora_modeling(Menu):
    bl_idname = "TOPBAR_MT_aurora_modeling"
    bl_label = "Modeling"

    def draw(self, _context):
        layout = self.layout
        layout.operator("wm.aurora_modeling_layout", text="Single View", icon='VIEW_PERSPECTIVE').mode = 'SINGLE'
        layout.operator("wm.aurora_modeling_layout", text="Quad View", icon='WINDOW').mode = 'QUAD'
        layout.operator("wm.aurora_modeling_maximize", text="Maximize / Restore Modeling Area", icon='FULLSCREEN_ENTER')
        layout.separator()
        layout.operator("wm.aurora_alice_panel", text="Open Alice Conversation", icon='EVENT_A')


def schedule_default_workspace(quad_view=True):
    """Set the factory startup screen to Modeling without touching opened projects."""
    def initialize():
        if bpy.data.filepath:
            return None
        workspace = ensure_modeling_workspace(remove_duplicate=True)
        if workspace is None:
            return None
        for window in bpy.context.window_manager.windows:
            window.workspace = workspace
            for area in window.screen.areas:
                if area.type != 'VIEW_3D':
                    continue
                configure_modeling_area(area)
                if bool(area.spaces.active.region_quadviews) != bool(quad_view):
                    set_quad_view(window, area, bool(quad_view))
        return None

    if not bpy.app.timers.is_registered(initialize):
        bpy.app.timers.register(initialize, first_interval=1.0)


class VIEW3D_OT_aurora_modeling_view_layout(Operator):
    bl_idname = "view3d.aurora_modeling_view_layout"
    bl_label = "Modeling View Layout"
    bl_description = "Switch between a single viewport and the four-view modeling layout"
    mode: EnumProperty(items=(
        ('TOGGLE', "Toggle", "Switch between the single and four-view layouts"),
        ('SINGLE', "Single", "Use one perspective viewport"),
        ('QUAD', "Quad", "Use top, front, left and perspective viewports"),
    ), default='TOGGLE')

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == 'VIEW_3D'

    def execute(self, context):
        current = bool(context.space_data.region_quadviews)
        target = not current if self.mode == 'TOGGLE' else self.mode == 'QUAD'
        if not set_quad_view(context.window, context.area, target):
            self.report({'ERROR'}, "Blender could not change the viewport layout.")
            return {'CANCELLED'}
        context.area.tag_redraw()
        return {'FINISHED'}


class VIEW3D_OT_aurora_modeling_keyframe(Operator):
    bl_idname = "view3d.aurora_modeling_keyframe"
    bl_label = "Insert Transform Keyframes"
    bl_description = "Key the active object's location, rotation and scale at the current frame"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.object is not None and context.mode == 'OBJECT'

    def execute(self, context):
        obj = context.object
        frame = context.scene.frame_current
        rotation_path = {"QUATERNION": "rotation_quaternion",
                         "AXIS_ANGLE": "rotation_axis_angle"}.get(obj.rotation_mode, "rotation_euler")
        inserted = [obj.keyframe_insert(data_path=path, frame=frame)
                    for path in ("location", rotation_path, "scale")]
        if not any(inserted):
            self.report({'WARNING'}, "No transform keyframes were inserted.")
            return {'CANCELLED'}
        return {'FINISHED'}


class VIEW3D_PT_aurora_modeling_hierarchy(Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Hierarchy"
    bl_label = "Hierarchy / Pivot"
    bl_options = {'DEFAULT_CLOSED'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT'

    def draw(self, context):
        layout = self.layout
        obj = context.object
        if obj:
            layout.prop(obj, "parent", text="Parent")
            layout.prop(obj, "parent_type", text="Parent Type")
            layout.prop(obj, "matrix_parent_inverse", text="Parent Inverse")
        row = layout.row(align=True)
        row.enabled = len(context.selected_objects) > 1 and context.view_layer.objects.active is not None
        row.operator("object.parent_set", text="Parent to Active").type = 'OBJECT'
        row = layout.row(align=True)
        row.enabled = obj is not None and obj.parent is not None
        row.operator("object.parent_clear", text="Clear Parent").type = 'CLEAR_KEEP_TRANSFORM'
        layout.separator()
        row = layout.row(align=True)
        origin = row.operator("object.origin_set", text="Origin to Geometry")
        origin.type, origin.center = 'ORIGIN_GEOMETRY', 'MEDIAN'
        row = layout.row(align=True)
        row.operator("object.origin_set", text="Origin to Cursor").type = 'ORIGIN_CURSOR'
        row.operator("view3d.snap_cursor_to_selected", text="Cursor to Selection")
        layout.separator()
        layout.prop(context.scene.transform_orientation_slots[0], "type", text="Coordinates")
        layout.prop(context.scene.tool_settings, "transform_pivot_point", text="Pivot")
        layout.label(text="Align selected objects to the active object")
        row = layout.row(align=True)
        row.enabled = len(context.selected_objects) > 1
        for axis in ('X', 'Y', 'Z'):
            operator = row.operator("object.align", text=axis)
            operator.relative_to = 'OPT_4'
            operator.align_mode = 'OPT_2'
            operator.align_axis = {axis}
        layout.operator("object.aurora_arch_assembly", text="Group as Assembly", icon='GROUP')


class VIEW3D_PT_aurora_modeling_motion(Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Motion"
    bl_label = "Animation / Keyframes"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        row = layout.row(align=True)
        row.operator("screen.animation_play", text="Play / Pause", icon='PLAY')
        start = row.operator("screen.frame_jump", text="Start", icon='REW')
        start.end = False
        end = row.operator("screen.frame_jump", text="End", icon='FF')
        end.end = True
        row = layout.row(align=True)
        row.prop(scene, "frame_start", text="Start")
        row.prop(scene, "frame_end", text="End")
        layout.prop(scene, "frame_current", text="Current Frame")
        layout.operator("view3d.aurora_modeling_keyframe", icon='KEY_HLT')
        layout.operator("anim.keyframe_insert_menu", text="Insert from Keying Set...").always_prompt = True
        layout.label(text="Rig and BVH tools are in Avatar Studio below.")


class VIEW3D_PT_aurora_modeling_display(Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Display"
    bl_label = "Viewport / Display"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout
        space = context.space_data
        layout.operator_context = 'INVOKE_REGION_WIN'
        row = layout.row(align=True)
        row.operator("view3d.aurora_modeling_view_layout", text="Single / Quad", icon='WINDOW')
        row.operator("screen.screen_full_area", text="Maximize / Restore View Area", icon='FULLSCREEN_ENTER')
        grid = layout.grid_flow(columns=3, even_columns=True, align=True)
        for view in ('TOP', 'BOTTOM', 'FRONT', 'BACK', 'LEFT', 'RIGHT'):
            operator = grid.operator("view3d.view_axis", text=view.title())
            operator.type = view
        row = layout.row(align=True)
        row.operator("view3d.view_persportho", text="Perspective / Orthographic")
        row.operator("view3d.view_camera", text="Camera")
        row = layout.row(align=True)
        row.operator("view3d.view_selected", text="Zoom Selected")
        row.operator("view3d.view_all", text="Zoom All")
        layout.prop(space.shading, "type", text="Shading")
        layout.prop(space.overlay, "show_floor", text="Modeling Grid")
        row = layout.row(align=True)
        row.prop(space.overlay, "show_axis_x", text="X Axis")
        row.prop(space.overlay, "show_axis_y", text="Y Axis")
        layout.prop(space.overlay, "show_outline_selected", text="Selection Outline")
        layout.prop(space.overlay, "show_text", text="Viewport Labels")
        layout.prop(space.overlay, "show_wireframes", text="Wireframe Overlay")
        layout.prop(space, "show_region_toolbar", text="Left Modeling Toolbar")
        layout.prop(space, "show_region_ui", text="Right Command Panel")
        layout.prop(space, "show_region_tool_header", text="Tool Settings Header")
        obj = context.object
        if obj:
            layout.separator()
            layout.prop(obj, "display_type", text="Object Display")
            layout.prop(obj, "hide_select", text="Freeze Selection")
        layout.separator()
        row = layout.row(align=True)
        row.operator("object.hide_view_set", text="Hide Selected").unselected = False
        row.operator("object.hide_view_clear", text="Unhide All")


classes = (
    WM_OT_aurora_modeling_layout,
    WM_OT_aurora_modeling_maximize,
    TOPBAR_MT_aurora_modeling,
    VIEW3D_OT_aurora_modeling_view_layout,
    VIEW3D_OT_aurora_modeling_keyframe,
    VIEW3D_PT_aurora_modeling_hierarchy,
    VIEW3D_PT_aurora_modeling_motion,
    VIEW3D_PT_aurora_modeling_display,
)
