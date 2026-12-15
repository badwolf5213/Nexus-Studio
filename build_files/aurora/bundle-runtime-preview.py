# SPDX-License-Identifier: GPL-2.0-or-later
"""Bundle native Aurora Python modules into a verified upstream runtime."""
import shutil
import re
import sys
from pathlib import Path

root, stage = map(Path, sys.argv[1:])
candidates = list(stage.glob("*/scripts/startup/bl_ui/__init__.py"))
assert len(candidates) == 1, candidates
ui = candidates[0].parent
source = root / "scripts/startup/bl_ui"
shutil.copyfile(source / "space_statusbar.py", ui / "space_statusbar.py")
modules = sorted(source.glob("*aurora*.py"))
assert modules, "Missing Aurora modules"
for module in modules:
    shutil.copyfile(module, ui / module.name)
addons = root / "scripts/addons_core"
target_addons = ui.parent.parent / "addons_core"
for name in ("io_scene_max", "io_scene_3ds", "io_scene_maya_ascii"):
    if not (addons / name / "__init__.py").is_file():
        raise RuntimeError("Missing bundled importer: " + name)
    shutil.copytree(addons / name, target_addons / name, dirs_exist_ok=True)
init = ui / "__init__.py"
text = init.read_text(encoding="utf-8")
anchor = '    "space_view3d",'
assert text.count(anchor) == 1 and '"space_aurora_ai"' not in text
init.write_text(text.replace(anchor, anchor + '\n    "space_aurora_ai",\n    "io_aurora_opensim",\n    "space_aurora_studio",\n    "space_aurora_modeling",\n    "space_aurora_preflight",\n    "space_aurora_nexus",'), encoding="utf-8")
topbar = ui / "space_topbar.py"
text = topbar.read_text(encoding="utf-8")
workspace_tabs = '            layout.template_ID_tabs(window, "workspace", new="workspace.add", menu="TOPBAR_MT_workspace_menu")'
assert text.count(workspace_tabs) == 1, "Persistent viewport control insertion point not found"
text = text.replace(workspace_tabs, workspace_tabs + '''
            layout.separator(type='LINE')
            single = layout.operator("wm.aurora_modeling_layout", text="Single View", icon='VIEW_PERSPECTIVE')
            single.mode = 'SINGLE'
            quad = layout.operator("wm.aurora_modeling_layout", text="Quad View", icon='WINDOW')
            quad.mode = 'QUAD'
            layout.operator("wm.aurora_modeling_maximize", text="Maximize", icon='FULLSCREEN_ENTER')
            layout.operator("wm.aurora_modeling_restore", text="Restore", icon='SCREEN_BACK')''')
start = text.index("class TOPBAR_MT_file_export(Menu):")
point = text.index("        self.layout.separator()", start)
text = text[:point] + '        self.layout.operator("wm.aurora_opensim_export", text="OpenSim COLLADA (.dae)")\n\n' + text[point:]
text = text.replace('layout.menu("TOPBAR_MT_blender", text="", icon=\'BLENDER\')', 'layout.menu("TOPBAR_MT_blender", text="Aurora Nexus")').replace('layout.menu("TOPBAR_MT_blender", text="Blender")', 'layout.menu("TOPBAR_MT_blender", text="Aurora Nexus")').replace('class TOPBAR_MT_blender(Menu):\n    bl_label = "Blender"', 'class TOPBAR_MT_blender(Menu):\n    bl_label = "Aurora Nexus"').replace('layout.operator("wm.splash_about")', 'layout.operator("wm.nexus_about")')
text, count = re.subn(
    r'(?m)^(\s*)layout\.menu\("TOPBAR_MT_file"\)\s*$',
    r'\1layout.menu("TOPBAR_MT_aurora_modeling", text="Modeling")\n\1layout.menu("TOPBAR_MT_file")',
    text,
)
assert count == 1, "Persistent Modeling menu insertion failed"
start = text.index("class TOPBAR_MT_file_import(Menu):")
point = text.index("        self.layout", start)
text = text[:point] + '        self.layout.operator("wm.aurora_import_models", text="Universal Model Import...")\n' + text[point:]
# Main menu is independent of viewport sidebar visibility.
text, count = re.subn(r'(?m)^([ \t]*)layout\.menu\("TOPBAR_MT_help"\)[ \t]*$', r'\1layout.menu("TOPBAR_MT_aurora_alice")\n\1layout.menu("TOPBAR_MT_help")', text)
assert count >= 1, "Main menu insertion failed"
topbar.write_text(text, encoding="utf-8")

# The Modeling module adds one compact maximize control to each viewport header;
# the main topbar above provides persistent Single/Quad/Maximize/Restore buttons.
for path in (init, topbar, *(ui / module.name for module in modules)):
    compile(path.read_text(encoding="utf-8"), str(path), "exec")
print("PASS: patched bundled startup and export menu")
