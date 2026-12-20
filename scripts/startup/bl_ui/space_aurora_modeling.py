# SPDX-License-Identifier: GPL-2.0-or-later
"""Workspace integration and docked modeling command panels for Nexus Studio."""
import json
import math

import bpy
from bpy.props import EnumProperty, StringProperty
from bpy.types import Header, Menu, Operator, Panel
from mathutils import Quaternion


_QUAD_VIEWS = {
    "TOP": Quaternion((1.0, 0.0, 0.0, 0.0)),
    "FRONT": Quaternion((math.sqrt(0.5), -math.sqrt(0.5), 0.0, 0.0)),
    "LEFT": Quaternion((0.5, -0.5, 0.5, 0.5)),
    "PERSP": None,
}
_ACTIVE_VIEW_BY_WINDOW = {}
_PANEL_SYNC_PENDING = set()
_WORKSPACE_BY_WINDOW = {}
_ROUTED_OPERATOR_PREFIXES = (
    "view3d.", "mesh.", "object.", "uv.", "curve.", "armature.", "pose.",
    "transform.", "lattice.", "curves.", "grease_pencil.", "anim.",
)
_ROUTED_OPERATOR_IDS = frozenset({
    # Aurora file/rig operations consume the active scene selection even though
    # Blender classifies them in the window-manager namespace.
    "wm.aurora_import_models", "wm.aurora_opensim_export",
    "wm.aurora_preflight_inspect", "wm.aurora_skeleton_export",
    "wm.aurora_skeleton_import", "wm.aurora_classic_package_export",
    "wm.aurora_classic_package_import",
    "wm.aurora_asset_import", "wm.aurora_performance_refresh",
    "wm.aurora_recovery_snapshot", "wm.aurora_recovery_protect",
    "wm.aurora_recovery_delete", "wm.aurora_recovery_restore",
    "wm.aurora_recovery_compare", "wm.aurora_recovery_component",
    # Texture Studio's image/node operators are scoped to its named map tools;
    # generic image operators may read or write arbitrary user paths.
    "image.aurora_bake_target", "image.aurora_bake_save",
    "image.aurora_height_to_normal", "image.aurora_offset_preview",
    "node.aurora_classic_map", "node.aurora_texture_adjust",
})
_COLLAPSED_PANEL_KEY = "aurora_collapsed_panels_v1"


def _panel_area(screen, panel):
    if panel == "SCENE_EXPLORER":
        return next((area for area in screen.areas if area.type == 'OUTLINER'), None)
    return next((area for area in screen.areas if area.type == 'AURORA' and
                 getattr(area.spaces.active, "editor_mode", None) == panel), None)


def _panel_boundary(area, screen):
    """Return the longest shared edge, recording how to move it inward/outward."""
    bounds = (area.x, area.y, area.x + area.width, area.y + area.height)
    x0, y0, x1, y1 = bounds
    choices = []
    for other in screen.areas:
        if other == area:
            continue
        ox0, oy0 = other.x, other.y
        ox1, oy1 = other.x + other.width, other.y + other.height
        overlap_y = min(y1, oy1) - max(y0, oy0)
        overlap_x = min(x1, ox1) - max(x0, ox0)
        if overlap_y > 8 and abs(x1 - ox0) <= 2:
            choices.append((overlap_y, {"axis": "X", "side": "MAX", "position": x1}))
        if overlap_y > 8 and abs(x0 - ox1) <= 2:
            choices.append((overlap_y, {"axis": "X", "side": "MIN", "position": x0}))
        if overlap_x > 8 and abs(y1 - oy0) <= 2:
            choices.append((overlap_x, {"axis": "Y", "side": "MAX", "position": y1}))
        if overlap_x > 8 and abs(y0 - oy1) <= 2:
            choices.append((overlap_x, {"axis": "Y", "side": "MIN", "position": y0}))
    if not choices:
        return None
    # A long edge moves the most adjacent workspace; ties favor the vertical
    # boundary, which is the normal Scene Explorer/command-panel arrangement.
    return max(choices, key=lambda item: (item[0], item[1]["axis"] == "X"))[1]


def _move_panel_boundary(context, area, edge, position):
    axis = edge["axis"]
    old = area.x + area.width if axis == "X" and edge["side"] == "MAX" else area.x
    if axis == "Y":
        old = area.y + area.height if edge["side"] == "MAX" else area.y
    delta = int(position - old)
    if delta == 0:
        return True
    x = int(old if axis == "X" else area.x + area.width / 2)
    y = int(area.y + area.height / 2 if axis == "X" else old)
    region = next((item for item in area.regions if item.type == 'WINDOW'), None)
    try:
        with bpy.context.temp_override(window=context.window, area=area, region=region):
            result = bpy.ops.screen.area_move('EXEC_DEFAULT', x=x, y=y, delta=delta, snap=False)
        area.tag_redraw()
        return 'FINISHED' in result
    except (AttributeError, RuntimeError, TypeError, ValueError):
        return False


def _save_panel_preference(context, panel, collapsed):
    try:
        preferences = json.loads(context.scene.get("aurora_collapsed_panel_preferences", "{}"))
    except (TypeError, ValueError):
        preferences = {}
    preferences[panel] = bool(collapsed)
    context.scene["aurora_collapsed_panel_preferences"] = json.dumps(
        preferences, separators=(",", ":"))


def _schedule_panel_state_sync(window):
    """Apply shared panel visibility to the other workspace after its screen activates."""
    pointer = window.as_pointer()
    _WORKSPACE_BY_WINDOW[pointer] = window.workspace.as_pointer()
    if pointer in _PANEL_SYNC_PENDING:
        return
    _PANEL_SYNC_PENDING.add(pointer)

    def synchronize():
        target_window = next((item for item in bpy.context.window_manager.windows
                              if item.as_pointer() == pointer), None)
        if target_window is None:
            _PANEL_SYNC_PENDING.discard(pointer)
            return None
        try:
            preferences = json.loads(bpy.context.scene.get(
                "aurora_collapsed_panel_preferences", "{}"))
        except (TypeError, ValueError):
            _PANEL_SYNC_PENDING.discard(pointer)
            return None
        original_workspace = target_window.workspace
        try:
            with bpy.context.temp_override(window=target_window):
                for workspace_name in ("Modeling", "Layout"):
                    workspace = bpy.data.workspaces.get(workspace_name)
                    if workspace is None:
                        continue
                    target_window.workspace = workspace
                    screen = target_window.screen
                    try:
                        state = json.loads(screen.get(_COLLAPSED_PANEL_KEY, "{}"))
                    except (TypeError, ValueError):
                        state = {}
                    for panel, operator in (
                        ("SCENE_EXPLORER", bpy.ops.wm.aurora_scene_explorer_toggle),
                        ("ALICE", bpy.ops.wm.aurora_alice_panel_toggle),
                    ):
                        desired = bool(preferences.get(panel, False))
                        if desired == (panel in state):
                            continue
                        operator('EXEC_DEFAULT', action='COLLAPSE' if desired else 'OPEN')
                        try:
                            state = json.loads(screen.get(_COLLAPSED_PANEL_KEY, "{}"))
                        except (TypeError, ValueError):
                            state = {}
        finally:
            target_window.workspace = original_workspace
            _PANEL_SYNC_PENDING.discard(pointer)
        return None

    bpy.app.timers.register(synchronize, first_interval=0.15)


def _monitor_workspace_switches():
    """Keep per-screen collapsed states aligned when users click workspace tabs directly."""
    if not _NATIVE_EDITOR:
        return None
    for window in bpy.context.window_manager.windows:
        try:
            window_key = window.as_pointer()
            workspace_key = window.workspace.as_pointer()
        except ReferenceError:
            continue
        previous = _WORKSPACE_BY_WINDOW.get(window_key)
        if previous is not None and previous != workspace_key:
            _schedule_panel_state_sync(window)
        _WORKSPACE_BY_WINDOW[window_key] = workspace_key
    return 0.5


def active_modeling_view(window):
    """Return the user's explicitly active 3D view, or a safe largest-view fallback."""
    if window is None:
        return None
    candidates = [area for area in window.screen.areas if area.type == 'VIEW_3D']
    pointer = _ACTIVE_VIEW_BY_WINDOW.get(window.as_pointer())
    for area in candidates:
        try:
            if area.as_pointer() == pointer:
                return area
        except ReferenceError:
            pass
    return max(candidates, key=lambda area: area.width * area.height, default=None)


class WM_OT_aurora_view3d_dispatch(Operator):
    """Run a registered native modeling operator in the user's active View3D."""
    bl_idname = "wm.aurora_view3d_dispatch"
    bl_label = "Run Modeling Operation"
    bl_options = {'INTERNAL'}
    target_id: StringProperty(maxlen=128, options={'SKIP_SAVE'})
    parameters: StringProperty(maxlen=8192, options={'SKIP_SAVE'})
    call_context: StringProperty(maxlen=32, options={'SKIP_SAVE'})

    def execute(self, context):
        if (self.target_id not in _ROUTED_OPERATOR_IDS and
                not any(self.target_id.startswith(prefix) for prefix in _ROUTED_OPERATOR_PREFIXES)):
            self.report({'ERROR'}, "This operation is not available through the modeling panel.")
            return {'CANCELLED'}
        try:
            values = json.loads(self.parameters or "{}")
            if not isinstance(values, dict) or len(self.parameters) > 8192:
                raise ValueError
            if any(not isinstance(key, str) for key in values):
                raise ValueError
        except (TypeError, ValueError, json.JSONDecodeError):
            self.report({'ERROR'}, "The modeling operation parameters are invalid.")
            return {'CANCELLED'}
        target = active_modeling_view(context.window)
        if target is None:
            self.report({'ERROR'}, "No 3D viewport is available for this operation.")
            return {'CANCELLED'}
        region = next((item for item in target.regions if item.type == 'WINDOW'), None)
        if region is None:
            return {'CANCELLED'}
        try:
            namespace, name = self.target_id.split('.', 1)
            operator = getattr(getattr(bpy.ops, namespace), name)
            properties = operator.get_rna_type().properties
            for key, value in list(values.items()):
                prop = properties.get(key)
                if isinstance(value, list) and prop and prop.type == 'ENUM' and prop.is_enum_flag:
                    values[key] = set(value)
            with bpy.context.temp_override(window=context.window, area=target, region=region):
                if not operator.poll():
                    self.report({'WARNING'}, "The operation is unavailable for the current selection or mode.")
                    return {'CANCELLED'}
                call_context = self.call_context
                if call_context not in {'EXEC_DEFAULT', 'EXEC_REGION_WIN', 'INVOKE_DEFAULT',
                                        'INVOKE_REGION_WIN', 'INVOKE_REGION_CHANNELS'}:
                    call_context = 'EXEC_DEFAULT'
                result = operator(call_context, **values)
                if 'CANCELLED' in result:
                    self.report(
                        {'ERROR'},
                        "The modeling operation was cancelled by its operator; check the current selection and mode.",
                    )
                    return {'CANCELLED'}
        except (AttributeError, RuntimeError, TypeError, ValueError) as exc:
            self.report({'ERROR'}, "Modeling operation failed: " + str(exc)[:180])
            return {'CANCELLED'}
        return result


class _RoutedOperator:
    def __init__(self, button, identifier, call_context):
        object.__setattr__(self, "_button", button)
        object.__setattr__(self, "_identifier", identifier)
        object.__setattr__(self, "_parameters", {})
        button.call_context = call_context

    def __setattr__(self, name, value):
        if name.startswith('_'):
            object.__setattr__(self, name, value)
            return
        if isinstance(value, set):
            value = sorted(value)
        self._parameters[name] = value
        try:
            encoded = json.dumps(self._parameters, separators=(",", ":"))
            self._button.parameters = encoded if len(encoded) <= 8192 else "INVALID"
        except (TypeError, ValueError):
            self._button.parameters = "INVALID"


class _RoutedLayout:
    """Keep existing Aurora panels while routing their context-sensitive buttons."""
    def __init__(self, layout):
        object.__setattr__(self, "_layout", layout)

    def __getattr__(self, name):
        value = getattr(self._layout, name)
        if callable(value) and name in {"row", "column", "column_flow", "grid_flow", "box", "split"}:
            def nested(*args, **kwargs):
                return _RoutedLayout(value(*args, **kwargs))
            return nested
        return value

    def __setattr__(self, name, value):
        setattr(self._layout, name, value)

    def operator(self, identifier, **kwargs):
        if (identifier not in _ROUTED_OPERATOR_IDS and
                not any(identifier.startswith(prefix) for prefix in _ROUTED_OPERATOR_PREFIXES)):
            return self._layout.operator(identifier, **kwargs)
        button = self._layout.operator(
            "wm.aurora_view3d_dispatch", text=kwargs.pop("text", ""),
            text_ctxt=kwargs.pop("text_ctxt", "*"), icon=kwargs.pop("icon", 'NONE'),
            icon_value=kwargs.pop("icon_value", 0), emboss=kwargs.pop("emboss", True),
            depress=kwargs.pop("depress", False),
        )
        button.target_id = identifier
        routed = _RoutedOperator(button, identifier, str(self._layout.operator_context))
        for key, value in kwargs.items():
            setattr(routed, key, value)
        return routed


class _PanelContext:
    """Preserve View3D context values while marking a panel hosted by SPACE_AURORA."""
    def __init__(self, context, target_area=None, target_region=None, native_host=False):
        object.__setattr__(self, "_context", context)
        object.__setattr__(self, "_target_area", target_area)
        object.__setattr__(self, "_target_region", target_region)
        object.__setattr__(self, "aurora_native_host", native_host)

    def __getattr__(self, name):
        if self._target_area is not None:
            if name == "area":
                return self._target_area
            if name == "space_data":
                return self._target_area.spaces.active
            if name == "region":
                return self._target_region
        return getattr(self._context, name)


class WM_OT_aurora_scene_explorer_toggle(Operator):
    bl_idname = "wm.aurora_scene_explorer_toggle"
    bl_label = "Toggle Scene Explorer"
    action: EnumProperty(items=(
        ('COLLAPSE', "Collapse", "Collapse the Scene Explorer while preserving its Outliner state"),
        ('OPEN', "Open", "Reopen the preserved Scene Explorer"),
    ), default='COLLAPSE')

    def execute(self, context):
        screen = context.screen
        try:
            saved = json.loads(screen.get(_COLLAPSED_PANEL_KEY, "{}"))
        except (TypeError, ValueError):
            saved = {}
        panel = "SCENE_EXPLORER"
        if self.action == 'COLLAPSE':
            if panel in saved:
                self.report({'INFO'}, "The Scene Explorer is already collapsed.")
                return {'CANCELLED'}
            explorer = _panel_area(screen, panel)
            if explorer is None:
                self.report({'INFO'}, "The Scene Explorer is already collapsed or unavailable.")
                return {'CANCELLED'}
            edge = _panel_boundary(explorer, screen)
            if edge is None:
                self.report({'ERROR'}, "Scene Explorer has no adjacent area boundary to collapse.")
                return {'CANCELLED'}
            edge["position"] = int(edge["position"])
            minimum = (explorer.x + 8 if edge["side"] == "MIN" else
                       explorer.x + explorer.width - 8)
            if edge["axis"] == "Y":
                minimum = (explorer.y + 8 if edge["side"] == "MIN" else
                           explorer.y + explorer.height - 8)
            saved[panel] = {"edge": edge}
            if not _move_panel_boundary(context, explorer, edge, minimum):
                saved.pop(panel, None)
                self.report({'ERROR'}, "Scene Explorer could not be collapsed; its layout was left unchanged.")
                return {'CANCELLED'}
        else:
            state = saved.get(panel)
            explorer = _panel_area(screen, panel)
            if state and explorer is not None:
                edge = state["edge"]
                if not _move_panel_boundary(context, explorer, edge, edge["position"]):
                    self.report({'ERROR'}, "Scene Explorer could not be reopened; its saved layout is retained.")
                    return {'CANCELLED'}
                saved.pop(panel, None)
            elif explorer is None:
                # One-way migration for files saved by the earlier implementation,
                # which replaced the Outliner editor with an Aurora placeholder.
                legacy = next((area for area in screen.areas if area.type == 'AURORA' and
                               getattr(area.spaces.active, "editor_mode", None) == 'SCENE_EXPLORER'), None)
                if legacy is None:
                    self.report({'INFO'}, "No collapsed Scene Explorer is available to reopen.")
                    return {'CANCELLED'}
                legacy.type = 'OUTLINER'
                legacy.tag_redraw()
                saved.pop(panel, None)
            else:
                self.report({'INFO'}, "No collapsed Scene Explorer is available to reopen.")
                return {'CANCELLED'}
        screen[_COLLAPSED_PANEL_KEY] = json.dumps(saved, separators=(",", ":"))
        _save_panel_preference(context, panel, self.action == 'COLLAPSE')
        for area in screen.areas:
            area.tag_redraw()
        return {'FINISHED'}


class WM_OT_aurora_alice_panel_toggle(Operator):
    bl_idname = "wm.aurora_alice_panel_toggle"
    bl_label = "Toggle Alice Conversation Panel"
    bl_description = "Collapse or reopen the Alice conversation area without stopping its active task"
    action: EnumProperty(items=(('COLLAPSE', "Collapse", "Collapse Alice"),
                                ('OPEN', "Open", "Reopen Alice")), default='COLLAPSE')

    def execute(self, context):
        screen = context.screen
        try:
            saved = json.loads(screen.get(_COLLAPSED_PANEL_KEY, "{}"))
        except (TypeError, ValueError):
            saved = {}
        panel = "ALICE"
        if self.action == 'COLLAPSE':
            if panel in saved:
                self.report({'INFO'}, "Alice is already collapsed.")
                return {'CANCELLED'}
            area = _panel_area(screen, panel)
            if area is None:
                self.report({'INFO'}, "Alice is already collapsed or unavailable.")
                return {'CANCELLED'}
            edge = _panel_boundary(area, screen)
            if edge is None:
                self.report({'ERROR'}, "Alice has no adjacent area boundary to collapse.")
                return {'CANCELLED'}
            edge["position"] = int(edge["position"])
            minimum = (area.x + 8 if edge["side"] == "MIN" else area.x + area.width - 8)
            if edge["axis"] == "Y":
                minimum = (area.y + 8 if edge["side"] == "MIN" else area.y + area.height - 8)
            if not _move_panel_boundary(context, area, edge, minimum):
                self.report({'ERROR'}, "Alice could not be collapsed; its layout was left unchanged.")
                return {'CANCELLED'}
            saved[panel] = {"edge": edge}
        else:
            state = saved.get(panel)
            area = _panel_area(screen, panel)
            if not state or area is None:
                self.report({'INFO'}, "No collapsed Alice panel is available to reopen.")
                return {'CANCELLED'}
            edge = state["edge"]
            if not _move_panel_boundary(context, area, edge, edge["position"]):
                self.report({'ERROR'}, "Alice could not be reopened; its saved layout is retained.")
                return {'CANCELLED'}
            saved.pop(panel, None)
        screen[_COLLAPSED_PANEL_KEY] = json.dumps(saved, separators=(",", ":"))
        _save_panel_preference(context, panel, self.action == 'COLLAPSE')
        for area in screen.areas:
            area.tag_redraw()
        return {'FINISHED'}


class WM_OT_aurora_editor_mode(Operator):
    bl_idname = "wm.aurora_editor_mode"
    bl_label = "Switch Aurora Editor"
    mode: EnumProperty(items=(
        ('COMMAND', "Command", "Show the six-tab modeling command panel"),
        ('ALICE', "Alice", "Show the Alice conversation area"),
    ), default='COMMAND')

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == 'AURORA'

    def execute(self, context):
        context.area.spaces.active.editor_mode = self.mode
        context.area.tag_redraw()
        return {'FINISHED'}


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
    space.show_region_ui = False
    space.show_gizmo_navigate = False
    overlay = space.overlay
    overlay.show_text = True
    overlay.show_floor = True
    overlay.show_axis_x = True
    overlay.show_axis_y = True
    overlay.show_outline_selected = True


def _split_area(window, area, direction, factor=0.5):
    region = next((item for item in area.regions if item.type == 'WINDOW'), None)
    if region is None:
        return None
    before = {item.as_pointer() for item in window.screen.areas}
    with bpy.context.temp_override(window=window, area=area, region=region):
        result = bpy.ops.screen.area_split(
            'EXEC_DEFAULT', direction=direction, factor=factor)
    if result != {'FINISHED'}:
        return None
    return next((item for item in window.screen.areas
                 if item.as_pointer() not in before), None)


def create_independent_quad(window, area):
    """Split one VIEW_3D editor into four independent editors, preserving other areas."""
    if window is None or area is None or area.type != 'VIEW_3D':
        return False
    if area.spaces.active.region_quadviews:
        region = next((item for item in area.regions if item.type == 'WINDOW'), None)
        if region is None:
            return False
        with bpy.context.temp_override(window=window, area=area, region=region):
            if not bpy.ops.screen.region_quadview.poll():
                return False
            if bpy.ops.screen.region_quadview() != {'FINISHED'}:
                return False
    bounds = (area.x, area.y, area.width, area.height)
    bottom = _split_area(window, area, 'HORIZONTAL', 0.5)
    if bottom is None:
        return False
    columns = [item for item in (area, bottom) if item.type == 'VIEW_3D']
    for column in columns:
        if _split_area(window, column, 'VERTICAL', 0.5) is None:
            return False
    x, y, width, height = bounds
    views = [item for item in window.screen.areas
             if item.type == 'VIEW_3D'
             and item.x >= x - 2 and item.y >= y - 2
             and item.x + item.width <= x + width + 2
             and item.y + item.height <= y + height + 2]
    if len(views) < 4:
        return False
    center_x, center_y = x + width / 2, y + height / 2
    by_position = {
        (item.y + item.height / 2 >= center_y,
         item.x + item.width / 2 >= center_x): item for item in views
    }
    layout = {
        (True, False): 'TOP',
        (True, True): 'FRONT',
        (False, False): 'LEFT',
        (False, True): 'PERSP',
    }
    for quadrant, view_name in layout.items():
        viewport = by_position.get(quadrant)
        if viewport is None:
            return False
        configure_modeling_area(viewport)
        region_3d = viewport.spaces.active.region_3d
        if view_name != 'PERSP':
            region_3d.view_rotation = _QUAD_VIEWS[view_name]
            region_3d.view_perspective = 'ORTHO'
        else:
            region_3d.view_perspective = 'PERSP'
        viewport.tag_redraw()
    window.workspace['aurora_independent_quad'] = True
    return True


def configure_command_area(area):
    """Use the dedicated native editor when provided by an Aurora engine build."""
    if not hasattr(bpy.types, "SpaceAurora"):
        # Keep the published precompiled 5.3 preview usable until a native engine
        # build carrying SPACE_AURORA is produced. This legacy path is not the
        # reconstructed command panel.
        if area.type == 'PROPERTIES':
            area.type = 'VIEW_3D'
        if area.type != 'VIEW_3D':
            return False
        space = area.spaces.active
        space.show_region_toolbar = False
        space.show_region_ui = True
        space.show_region_tool_header = False
        space.overlay.show_overlays = False
        area.tag_redraw()
        return True
    if area.type != 'AURORA':
        area.type = 'AURORA'
    area.spaces.active.editor_mode = 'COMMAND'
    area.tag_redraw()
    return True


class WM_OT_aurora_modeling_layout(Operator):
    bl_idname = "wm.aurora_modeling_layout"
    bl_label = "Set Modeling View Layout"
    mode: EnumProperty(items=(
        ('SINGLE', "Single View", "Switch to the separate single-view Layout workspace"),
        ('QUAD', "Quad View", "Switch to the independent four-editor Modeling workspace"),
    ), default='QUAD')

    @classmethod
    def poll(cls, context):
        return context.window is not None

    def execute(self, context):
        target_name = 'Layout' if self.mode == 'SINGLE' else 'Modeling'
        target = bpy.data.workspaces.get(target_name)
        if target is None:
            self.report({'ERROR'}, "The %s workspace is unavailable." % target_name)
            return {'CANCELLED'}
        context.window.workspace = target
        if _NATIVE_EDITOR:
            _schedule_panel_state_sync(context.window)
        return {'FINISHED'}


class WM_OT_aurora_modeling_maximize(Operator):
    bl_idname = "wm.aurora_modeling_maximize"
    bl_label = "Maximize / Restore Modeling View"
    bl_description = "Maximize this viewport editor area; use Restore to return"

    def execute(self, context):
        area = context.area if context.area and context.area.type == 'VIEW_3D' else None
        if area is None:
            area = active_modeling_view(context.window)
        if area is None:
            return {'CANCELLED'}
        region = next((item for item in area.regions if item.type == 'WINDOW'), None)
        if region is None:
            return {'CANCELLED'}
        with bpy.context.temp_override(window=context.window, area=area, region=region):
            return bpy.ops.screen.screen_full_area()


class WM_OT_aurora_modeling_restore(Operator):
    bl_idname = "wm.aurora_modeling_restore"
    bl_label = "Restore Previous Layout"
    bl_description = "Restore the Modeling workspace after maximizing a viewport"

    @classmethod
    def poll(cls, context):
        return context.window is not None and context.window.screen.show_fullscreen

    def execute(self, _context):
        return bpy.ops.screen.back_to_previous()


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


_COMMAND_TABS = (
    ('CREATE', "Create", 'OUTLINER_OB_MESH'),
    ('MODIFY', "Modify", 'MODIFIER'),
    ('HIERARCHY', "Hierarchy", 'OUTLINER'),
    ('MOTION', "Motion", 'KEY_HLT'),
    ('DISPLAY', "Display", 'HIDE_OFF'),
    ('UTILITIES', "Utilities", 'PREFERENCES'),
)


class WM_OT_aurora_command_tab(Operator):
    bl_idname = "wm.aurora_command_tab"
    bl_label = "Show Command Panel Tab"
    bl_description = "Switch the horizontal Nexus Studio command panel tab"
    tab: EnumProperty(items=tuple((key, label, "Show the %s command tools" % label, icon, index)
                                  for index, (key, label, icon) in enumerate(_COMMAND_TABS)))

    def execute(self, context):
        if context.workspace is None:
            return {'CANCELLED'}
        context.workspace["aurora_command_tab"] = self.tab
        for area in context.screen.areas:
            if area.type == 'VIEW_3D' and area.spaces.active.show_region_ui:
                area.tag_redraw()
        return {'FINISHED'}


def _embedded_panel(layout, panel_type, context, title=None):
    if panel_type is None:
        return
    routed = context.area is not None and context.area.type == 'AURORA'
    proxy = type("AuroraPanelLayout", (), {
        "layout": _RoutedLayout(layout) if routed else layout,
    })()
    try:
        target = active_modeling_view(context.window) if routed else context.area
        if routed and target is None:
            layout.label(text="Open a 3D viewport to use modeling tools.", icon='INFO')
            return
        region = next((item for item in target.regions if item.type == 'WINDOW'), None) if routed else context.region
        draw_context = (_PanelContext(context, target, region, native_host=True)
                        if routed else context)
        poll = getattr(panel_type, "poll", None)
        if poll and not poll(draw_context):
            return
        if title:
            layout.label(text=title, icon='DISCLOSURE_TRI_DOWN')
        panel_type.draw(proxy, draw_context)
    except (AttributeError, RuntimeError, TypeError, ValueError) as exc:
        layout.label(text="This tool panel is unavailable: " + str(exc)[:90], icon='ERROR')


class VIEW3D_PT_aurora_command(Panel):
    """Horizontal Max-style command tabs in the dedicated right editor area."""
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Command"
    bl_label = "Nexus Studio Command Panel"

    @classmethod
    def poll(cls, context):
        return context.workspace is not None and context.workspace.name in {'Modeling', 'Layout'}

    def draw(self, context):
        layout = self.layout
        workspace = context.workspace
        selected = workspace.get("aurora_command_tab", "CREATE")
        if selected not in {item[0] for item in _COMMAND_TABS}:
            selected = "CREATE"
        tabs = layout.row(align=True)
        for key, _label, icon in _COMMAND_TABS:
            button = tabs.operator("wm.aurora_command_tab", text="", icon=icon,
                                   depress=selected == key)
            button.tab = key
        layout.label(text=next(label for key, label, _icon in _COMMAND_TABS if key == selected))

        from . import space_aurora_studio as studio
        from . import space_aurora_ai as alice
        from . import aurora_avatar_studio as avatar

        selected = workspace.get("aurora_command_tab", "CREATE")
        layout.separator(factor=0.5)
        if selected == 'CREATE':
            _embedded_panel(layout, studio.VIEW3D_PT_aurora_studio_create, context)
            _embedded_panel(layout, studio.architecture.VIEW3D_PT_aurora_architecture,
                            context, "Architecture")
        elif selected == 'MODIFY':
            _embedded_panel(layout, studio.VIEW3D_PT_aurora_studio_modify, context)
            _embedded_panel(layout, studio.VIEW3D_PT_aurora_studio_poly, context)
            _embedded_panel(layout, studio.VIEW3D_PT_aurora_studio_material_uv, context)
            _embedded_panel(layout, studio.texture_studio.VIEW3D_PT_aurora_texture_studio,
                            context, "Texture Studio")
        elif selected == 'HIERARCHY':
            _embedded_panel(layout, VIEW3D_PT_aurora_modeling_hierarchy, context)
        elif selected == 'MOTION':
            _embedded_panel(layout, VIEW3D_PT_aurora_modeling_motion, context)
            _embedded_panel(layout, avatar.VIEW3D_PT_aurora_avatar_studio, context,
                            "Avatar / Clothing / Animation")
        elif selected == 'DISPLAY':
            _embedded_panel(layout, VIEW3D_PT_aurora_modeling_display, context)
        elif selected == 'UTILITIES':
            _embedded_panel(layout, studio.VIEW3D_PT_aurora_studio_opensim, context,
                            "OpenSim / Export")
            utility_modules = (
                studio.migration, studio.recovery, studio.asset_library, studio.performance,
                studio.archive_manager, studio.lsl_studio, studio.updates, studio.protection,
                studio.modules, alice.github_ui,
            )
            seen = set()
            for module in utility_modules:
                for panel_type in module.classes:
                    if (getattr(panel_type, "bl_idname", "").startswith("VIEW3D_PT_")
                            and getattr(panel_type, "bl_category", "") == "Utilities"
                            and panel_type not in seen):
                        seen.add(panel_type)
                        _embedded_panel(layout, panel_type, context, panel_type.bl_label)
            for panel_type in alice.github_ui.classes:
                if getattr(panel_type, "bl_idname", "").startswith("VIEW3D_PT_"):
                    _embedded_panel(layout, panel_type, context, panel_type.bl_label)



class AURORA_HT_header(Header):
    bl_space_type = 'AURORA'

    def draw(self, context):
        layout = self.layout
        space = context.space_data
        if space.editor_mode == 'COMMAND':
            layout.prop(space, "active_tab", text="", expand=True)
        elif space.editor_mode == 'ALICE':
            layout.label(text="Alice", icon='EVENT_A')
            try:
                from . import aurora_modules as modules
                alice_enabled = modules.enabled('alice')
            except (ImportError, AttributeError):
                alice_enabled = False
            if alice_enabled:
                wm = context.window_manager
                send_row = layout.row()
                send_row.enabled = (bool(getattr(wm, "aurora_alice_draft", "").strip()) and
                                    not _alice_busy())
                send_row.operator("wm.aurora_ai_send", text="Send", icon='PLAY')
                stop_row = layout.row()
                stop_row.enabled = _alice_busy()
                stop_row.operator("wm.aurora_ai_stop", text="Stop", icon='CANCEL')
            else:
                layout.label(text="Alice module unavailable", icon='ERROR')
        else:
            layout.label(text="Scene Explorer", icon='OUTLINER')
        if space.editor_mode != 'SCENE_EXPLORER':
            layout.separator(factor=0.5)
            command = layout.operator("wm.aurora_editor_mode", text="Command", icon='MODIFIER', depress=space.editor_mode == 'COMMAND')
            command.mode = 'COMMAND'
            alice = layout.operator("wm.aurora_editor_mode", text="Alice", icon='EVENT_A', depress=space.editor_mode == 'ALICE')
            alice.mode = 'ALICE'
            if space.editor_mode == 'ALICE':
                layout.operator("wm.aurora_alice_panel_toggle", text="", icon='X').action = 'COLLAPSE'


class AURORA_PT_command(Panel):
    bl_space_type = 'AURORA'
    bl_region_type = 'WINDOW'
    bl_label = "Nexus Studio Command Panel"

    @classmethod
    def poll(cls, context):
        return context.space_data.editor_mode == 'COMMAND'

    def draw(self, context):
        layout = self.layout
        selected = context.space_data.active_tab
        from . import space_aurora_studio as studio
        from . import aurora_avatar_studio as avatar
        from . import space_aurora_ai as alice

        if selected == 'CREATE':
            _embedded_panel(layout, studio.VIEW3D_PT_aurora_studio_create, context)
            _embedded_panel(layout, studio.architecture.VIEW3D_PT_aurora_architecture,
                            context, "Architecture")
        elif selected == 'MODIFY':
            _embedded_panel(layout, studio.VIEW3D_PT_aurora_studio_modify, context)
            _embedded_panel(layout, studio.VIEW3D_PT_aurora_studio_poly, context)
            _embedded_panel(layout, studio.VIEW3D_PT_aurora_studio_material_uv, context)
            _embedded_panel(layout, studio.texture_studio.VIEW3D_PT_aurora_texture_studio,
                            context, "Texture Studio")
        elif selected == 'HIERARCHY':
            _embedded_panel(layout, VIEW3D_PT_aurora_modeling_hierarchy, context)
        elif selected == 'MOTION':
            _embedded_panel(layout, VIEW3D_PT_aurora_modeling_motion, context)
            _embedded_panel(layout, avatar.VIEW3D_PT_aurora_avatar_studio, context,
                            "Avatar / Clothing / Animation")
        elif selected == 'DISPLAY':
            _embedded_panel(layout, VIEW3D_PT_aurora_modeling_display, context)
        elif selected == 'UTILITIES':
            _embedded_panel(layout, studio.VIEW3D_PT_aurora_studio_opensim,
                            context, "OpenSim / Export")
            utility_modules = (
                studio.migration, studio.recovery, studio.asset_library, studio.performance,
                studio.archive_manager, studio.lsl_studio, studio.updates, studio.protection,
                studio.modules, alice.github_ui,
            )
            seen = set()
            for module in utility_modules:
                for panel_type in getattr(module, "classes", ()):
                    if (getattr(panel_type, "bl_idname", "").startswith("VIEW3D_PT_")
                            and getattr(panel_type, "bl_category", "") == "Utilities"
                            and panel_type not in seen):
                        seen.add(panel_type)
                        _embedded_panel(layout, panel_type, context, panel_type.bl_label)


class AURORA_PT_alice(Panel):
    bl_space_type = 'AURORA'
    bl_region_type = 'WINDOW'
    bl_label = "Alice Conversation"

    @classmethod
    def poll(cls, context):
        return context.space_data.editor_mode == 'ALICE'

    def draw(self, context):
        from . import space_aurora_ai as alice
        _embedded_panel(self.layout, alice.VIEW3D_PT_aurora_ai, context)
        _embedded_panel(self.layout, alice.VIEW3D_PT_aurora_ai_settings, context,
                        "Accounts / Project Context")


class AURORA_PT_scene_explorer_collapsed(Panel):
    bl_space_type = 'AURORA'
    bl_region_type = 'WINDOW'
    bl_label = "Scene Explorer"

    @classmethod
    def poll(cls, context):
        return context.space_data.editor_mode == 'SCENE_EXPLORER'

    def draw(self, context):
        self.layout.label(text="The Outliner hierarchy and expansion state are preserved.", icon='INFO')
        self.layout.operator("wm.aurora_scene_explorer_toggle", text="Reopen Scene Explorer", icon='OUTLINER').action = 'OPEN'


def _draw_display_tools(layout, context):
    layout.label(text="Viewport controls are available in each viewport header.", icon='INFO')
    for area in context.screen.areas:
        if area.type != 'VIEW_3D':
            continue
        view = area.spaces.active
        box = layout.box()
        box.label(text="Viewport %d × %d" % (area.width, area.height), icon='VIEW3D')
        box.prop(view.shading, "type", text="Shading")
        box.prop(view.overlay, "show_floor", text="Grid")
        box.prop(view.overlay, "show_outline_selected", text="Selection Outline")
        box.operator_context = 'INVOKE_REGION_WIN'
        row = box.row(align=True)
        row.operator("wm.aurora_modeling_maximize", text="Maximize", icon='FULLSCREEN_ENTER')
        row.operator("wm.aurora_modeling_restore", text="Restore", icon='SCREEN_BACK')


def schedule_default_workspace(quad_view=True):
    """Build separate single-view and independent-quad layouts for new projects only."""
    def initialize():
        if bpy.data.filepath:
            return None
        workspace = ensure_modeling_workspace(remove_duplicate=True)
        if workspace is None:
            return None
        for window in bpy.context.window_manager.windows:
            for target, want_quad in ((workspace, quad_view),
                                      (bpy.data.workspaces.get('Layout'), False)):
                if target is None:
                    continue
                window.workspace = target
                screen = window.screen
                views = [area for area in screen.areas if area.type == 'VIEW_3D']
                command_area = next((area for area in screen.areas if area.type == 'PROPERTIES'), None)
                if command_area is None:
                    command_area = next((area for area in views
                                         if area.spaces.active.show_region_ui
                                         and area.width < max((item.width for item in views), default=0) * 0.75), None)
                if command_area is not None and hasattr(bpy.types, "SpaceAurora"):
                    bounds = (command_area.x, command_area.y, command_area.width, command_area.height)
                    configure_command_area(command_area)
                    _split_area(window, command_area, 'HORIZONTAL', 0.57)
                    x, y, width, height = bounds
                    right_areas = [area for area in screen.areas
                                   if area.x >= x - 2 and area.x + area.width <= x + width + 2
                                   and area.y >= y - 2 and area.y + area.height <= y + height + 2
                                   and area.type in {'AURORA', 'PROPERTIES'}]
                    right_areas.sort(key=lambda area: area.y + area.height / 2, reverse=True)
                    if len(right_areas) >= 2:
                        command_area, alice_area = right_areas[:2]
                        configure_command_area(command_area)
                        alice_area.type = 'AURORA'
                        alice_area.spaces.active.editor_mode = 'ALICE'
                        alice_area.tag_redraw()
                main_views = [area for area in screen.areas if area.type == 'VIEW_3D']
                if want_quad and len(main_views) < 4 and main_views:
                    main = max(main_views, key=lambda area: area.width * area.height)
                    if not create_independent_quad(window, main):
                        print("Aurora: independent viewport layout could not be initialized")
                for area in screen.areas:
                    if area.type == 'VIEW_3D':
                        configure_modeling_area(area)
            window.workspace = workspace
            if _NATIVE_EDITOR:
                _schedule_panel_state_sync(window)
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
        row.operator("wm.aurora_modeling_layout", text="Single View", icon='VIEW_PERSPECTIVE').mode = 'SINGLE'
        row.operator("wm.aurora_modeling_layout", text="Quad View", icon='WINDOW').mode = 'QUAD'
        row.operator("wm.aurora_modeling_maximize", text="Maximize Active Viewport", icon='FULLSCREEN_ENTER')
        row.operator("wm.aurora_modeling_restore", text="Restore Previous Layout", icon='SCREEN_BACK')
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
        layout.prop(space, "show_region_ui", text="Advanced Viewport Sidebar")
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
    WM_OT_aurora_modeling_restore,
    TOPBAR_MT_aurora_modeling,
    VIEW3D_OT_aurora_modeling_view_layout,
    VIEW3D_OT_aurora_modeling_keyframe,
)

_NATIVE_EDITOR = hasattr(bpy.types, "SpaceAurora")
if _NATIVE_EDITOR:
    classes = (WM_OT_aurora_view3d_dispatch, WM_OT_aurora_scene_explorer_toggle,
               WM_OT_aurora_alice_panel_toggle,
               WM_OT_aurora_editor_mode, WM_OT_aurora_set_active_view) + classes
    classes = classes + (AURORA_HT_header, AURORA_PT_command, AURORA_PT_alice,
                         AURORA_PT_scene_explorer_collapsed)
else:
    # The checksum-verified 5.3 preview runtime predates the native editor type.
    # Retain its legacy controls until a native Aurora engine is explicitly built.
    classes = classes + (
        VIEW3D_PT_aurora_modeling_hierarchy,
        VIEW3D_PT_aurora_modeling_motion,
        VIEW3D_PT_aurora_modeling_display,
        WM_OT_aurora_command_tab,
        VIEW3D_PT_aurora_command,
    )


def _draw_viewport_layout_controls(self, context):
    if context.workspace is None or context.workspace.name not in {'Modeling', 'Layout'}:
        return
    row = self.layout.row(align=True)
    single = row.operator("wm.aurora_modeling_layout", text="Single", icon='VIEW_PERSPECTIVE')
    single.mode = 'SINGLE'
    quad = row.operator("wm.aurora_modeling_layout", text="Quad", icon='WINDOW')
    quad.mode = 'QUAD'
    row.operator("wm.aurora_modeling_maximize", text="Maximize", icon='FULLSCREEN_ENTER')
    row.operator("wm.aurora_modeling_restore", text="Restore", icon='SCREEN_BACK')
    if _NATIVE_EDITOR:
        try:
            collapsed = json.loads(context.screen.get(_COLLAPSED_PANEL_KEY, "{}"))
        except (TypeError, ValueError):
            collapsed = {}
        explorer = row.operator("wm.aurora_scene_explorer_toggle",
                                text="Explorer" if "SCENE_EXPLORER" in collapsed else "Hide Explorer",
                                icon='OUTLINER')
        explorer.action = 'OPEN' if "SCENE_EXPLORER" in collapsed else 'COLLAPSE'
        alice = row.operator("wm.aurora_alice_panel_toggle",
                             text="Alice" if "ALICE" in collapsed else "Hide Alice",
                             icon='EVENT_A')
        alice.action = 'OPEN' if "ALICE" in collapsed else 'COLLAPSE'
    if _NATIVE_EDITOR and context.area and context.area.type == 'VIEW_3D':
        key = context.window.as_pointer()
        row.operator("wm.aurora_set_active_view", text="Use", icon='EYEDROPPER',
                     depress=_ACTIVE_VIEW_BY_WINDOW.get(key) == context.area.as_pointer())


class WM_OT_aurora_set_active_view(Operator):
    bl_idname = "wm.aurora_set_active_view"
    bl_label = "Use This Modeling View"
    bl_description = "Route Aurora modeling commands to this viewport"

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == 'VIEW_3D'

    def execute(self, context):
        _ACTIVE_VIEW_BY_WINDOW[context.window.as_pointer()] = context.area.as_pointer()
        for area in context.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()
        return {'FINISHED'}


def _draw_scene_explorer_label(self, context):
    if (not _NATIVE_EDITOR or context.workspace is None or
            context.workspace.name not in {'Modeling', 'Layout'}):
        return
    self.layout.separator(factor=0.5)
    self.layout.label(text="Scene Explorer", icon='OUTLINER')
    self.layout.operator("wm.aurora_scene_explorer_toggle", text="", icon='X').action = 'COLLAPSE'


def _alice_busy():
    try:
        from . import space_aurora_ai
        return space_aurora_ai._job is not None
    except (ImportError, AttributeError):
        return False


def register():
    bpy.types.VIEW3D_HT_header.append(_draw_viewport_layout_controls)
    bpy.types.OUTLINER_HT_header.append(_draw_scene_explorer_label)
    if _NATIVE_EDITOR:
        for window in bpy.context.window_manager.windows:
            _WORKSPACE_BY_WINDOW[window.as_pointer()] = window.workspace.as_pointer()
        if not bpy.app.timers.is_registered(_monitor_workspace_switches):
            bpy.app.timers.register(_monitor_workspace_switches, first_interval=0.5)


def unregister():
    if bpy.app.timers.is_registered(_monitor_workspace_switches):
        bpy.app.timers.unregister(_monitor_workspace_switches)
    _WORKSPACE_BY_WINDOW.clear()
    for header, callback in (
        (bpy.types.VIEW3D_HT_header, _draw_viewport_layout_controls),
        (bpy.types.OUTLINER_HT_header, _draw_scene_explorer_label),
    ):
        try:
            header.remove(callback)
        except (RuntimeError, ValueError):
            pass
