# SPDX-License-Identifier: GPL-2.0-or-later
"""Native Aurora editor registration and persistent-state checks (no GUI claims)."""
import ast
import os
from pathlib import Path

import bpy
from bl_ui import space_aurora_modeling as modeling


assert hasattr(bpy.types, "SpaceAurora"), "Native SPACE_AURORA editor is missing"
space_type = bpy.types.SpaceAurora.bl_rna
assert "active_tab" in space_type.properties
assert "editor_mode" in space_type.properties
assert "scroll_to_bottom" in space_type.properties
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
startup_hook = Path(os.environ["AURORA_TEST_ROOT"]) / "build_files/aurora/branding/first-run.py"
startup_tree = ast.parse(startup_hook.read_text(encoding="utf-8"), filename=str(startup_hook))
assert any(isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and
           node.func.attr == "schedule_default_workspace"
           for node in ast.walk(startup_tree)), "First-run startup does not schedule native workspace initialization"
print("PASS: native Aurora RNA, panel/operator registration, command tabs, and context routing surface")
print("PASS: first-run startup is wired to schedule Aurora workspace initialization")
