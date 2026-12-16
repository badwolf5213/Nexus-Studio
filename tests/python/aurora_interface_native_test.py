# SPDX-License-Identifier: GPL-2.0-or-later
"""Native Aurora editor registration and persistent-state checks (no GUI claims)."""
import ast
import os
import tempfile
from pathlib import Path

import bpy
from bl_ui import space_aurora_modeling as modeling


assert hasattr(bpy.types, "SpaceAurora"), "Native SPACE_AURORA editor is missing"
space_type = bpy.types.SpaceAurora.bl_rna
assert "active_tab" in space_type.properties
assert "editor_mode" in space_type.properties
assert "scroll_to_bottom" in space_type.properties
assert "scroll_if_at_bottom" in space_type.properties
mode_items = {item.identifier for item in space_type.properties["editor_mode"].enum_items}
assert {"COMMAND", "ALICE", "SCENE_EXPLORER"} <= mode_items

for operator in (
    bpy.ops.wm.aurora_view3d_dispatch,
    bpy.ops.wm.aurora_scene_explorer_toggle,
    bpy.ops.wm.aurora_editor_mode,
    bpy.ops.wm.aurora_set_active_view,
    bpy.ops.wm.aurora_modeling_layout,
    bpy.ops.wm.aurora_modeling_maximize,
    bpy.ops.wm.aurora_modeling_restore,
    bpy.ops.wm.aurora_ai_send,
    bpy.ops.wm.aurora_ai_stop,
    bpy.ops.wm.aurora_alice_panel_toggle,
):
    assert operator.get_rna_type(), operator

for panel in (
    modeling.AURORA_PT_command,
    modeling.AURORA_PT_alice,
    modeling.AURORA_PT_scene_explorer_collapsed,
):
    assert panel.bl_space_type == "AURORA", panel.__name__

assert len(modeling._COMMAND_TABS) == 6
assert modeling.active_modeling_view(None) is None
assert all(prefix.endswith(".") for prefix in modeling._ROUTED_OPERATOR_PREFIXES)
outliner = type("Area", (), {"x": 0, "y": 0, "width": 180, "height": 600})()
viewport = type("Area", (), {"x": 180, "y": 0, "width": 820, "height": 600})()
screen_stub = type("Screen", (), {"areas": [outliner, viewport]})()
edge = modeling._panel_boundary(outliner, screen_stub)
assert edge == {"axis": "X", "side": "MAX", "position": 180}, edge
assert "wm.aurora_opensim_export" in modeling._ROUTED_OPERATOR_IDS
assert "image.save_as" not in modeling._ROUTED_OPERATOR_IDS

# Ensure arbitrary namespaces and malformed properties fail closed before lookup.
assert bpy.ops.wm.aurora_view3d_dispatch(
    target_id="python.execute", parameters="{}", call_context="EXEC_DEFAULT") == {'CANCELLED'}
assert bpy.ops.wm.aurora_view3d_dispatch(
    target_id="object.select_all", parameters="[]", call_context="EXEC_DEFAULT") == {'CANCELLED'}
target = modeling.active_modeling_view(bpy.context.window)
if target is not None:
    region = next((item for item in target.regions if item.type == 'WINDOW'), None)
    if region is not None:
        with bpy.context.temp_override(window=bpy.context.window, area=target, region=region):
            assert bpy.ops.wm.aurora_view3d_dispatch(
                target_id="object.select_all", parameters='{"action":"DESELECT"}',
                call_context="EXEC_DEFAULT") == {'FINISHED'}
        print("PASS: bounded dispatcher executes a valid View3D operation")
    else:
        print("SKIP: no View3D window region available for dispatcher execution test")
else:
    print("SKIP: no window View3D available for dispatcher execution test")
startup_hook = Path(os.environ["AURORA_TEST_ROOT"]) / "build_files/aurora/branding/first-run.py"
startup_tree = ast.parse(startup_hook.read_text(encoding="utf-8"), filename=str(startup_hook))
assert any(isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and
           node.func.attr == "schedule_default_workspace"
           for node in ast.walk(startup_tree)), "First-run startup does not schedule native workspace initialization"
print("PASS: native Aurora RNA, panel/operator registration, command tabs, and context routing surface")
print("PASS: first-run startup is wired to schedule Aurora workspace initialization")

# Background-compatible serialization check; actual boundary movement needs a GUI session.
screen = bpy.context.screen
area = next((item for item in screen.areas if item.type == 'VIEW_3D'), None) if screen else None
if area is not None:
    area.type = 'AURORA'
    space = area.spaces.active
    space.active_tab = 'UTILITIES'
    space.editor_mode = 'ALICE'
    space.scroll_if_at_bottom = True
    for _ in range(2):
        space.editor_mode = 'COMMAND'
        space.editor_mode = 'ALICE'
        area.type = 'PROPERTIES'
        area.type = 'AURORA'
        space = area.spaces.active
    assert space.editor_mode == 'ALICE'
    workspace = bpy.context.workspace
    workspace["aurora_command_tab"] = 'UTILITIES'
    with tempfile.TemporaryDirectory(prefix="aurora-space-test-") as directory:
        filepath = str(Path(directory) / "space-aurora-persistence.blend")
        assert bpy.ops.wm.save_as_mainfile(filepath=filepath, check_existing=False) == {'FINISHED'}
        assert bpy.ops.wm.open_mainfile(filepath=filepath) == {'FINISHED'}
        reopened = next((item for item in bpy.context.screen.areas if item.type == 'AURORA'), None)
        assert reopened is not None, "SPACE_AURORA was not restored from the saved file"
        assert reopened.spaces.active.active_tab == 'UTILITIES'
        assert reopened.spaces.active.editor_mode == 'ALICE'
        assert reopened.spaces.active.scroll_if_at_bottom
        assert bpy.context.workspace.get("aurora_command_tab") == 'UTILITIES'
    print("PASS: native editor and workspace state serialize across save/reopen")
else:
    print("SKIP: no background screen/viewport; graphical persistence check needs a GUI session")
