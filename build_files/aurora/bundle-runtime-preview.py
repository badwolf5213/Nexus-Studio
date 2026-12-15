# SPDX-License-Identifier: GPL-2.0-or-later
"""Bundle native Aurora Python modules into a verified upstream runtime."""
import shutil
import sys
from pathlib import Path

root, stage = map(Path, sys.argv[1:])
candidates = list(stage.glob("*/scripts/startup/bl_ui/__init__.py"))
assert len(candidates) == 1, candidates
ui = candidates[0].parent
source = root / "scripts/startup/bl_ui"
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
init.write_text(text.replace(anchor, anchor + '\n    "space_aurora_ai",\n    "io_aurora_opensim",\n    "space_aurora_studio",\n    "space_aurora_preflight",\n    "space_aurora_nexus",'), encoding="utf-8")
topbar = ui / "space_topbar.py"
text = topbar.read_text(encoding="utf-8")
start = text.index("class TOPBAR_MT_file_export(Menu):")
point = text.index("        self.layout.separator()", start)
text = text[:point] + '        self.layout.operator("wm.aurora_opensim_export", text="OpenSim COLLADA (.dae)")\n\n' + text[point:]
text = text.replace('layout.menu("TOPBAR_MT_blender", text="", icon=\'BLENDER\')', 'layout.menu("TOPBAR_MT_blender", text="Aurora Nexus")').replace('layout.menu("TOPBAR_MT_blender", text="Blender")', 'layout.menu("TOPBAR_MT_blender", text="Aurora Nexus")').replace('class TOPBAR_MT_blender(Menu):\n    bl_label = "Blender"', 'class TOPBAR_MT_blender(Menu):\n    bl_label = "Aurora Nexus"').replace('layout.operator("wm.splash_about")', 'layout.operator("wm.nexus_about")')
start = text.index("class TOPBAR_MT_file_import(Menu):")
point = text.index("        self.layout", start)
text = text[:point] + '        self.layout.operator("wm.aurora_import_models", text="Universal Model Import...")\n' + text[point:]
# Main menu is independent of viewport sidebar visibility.
import re
text, count = re.subn(r'(?m)^(\s*)layout\.menu\("TOPBAR_MT_help"\)\s*
# Expose product controls directly in each viewport header, including quad view.
view3d = ui / "space_view3d.py"
view_text = view3d.read_text(encoding="utf-8")
start = view_text.index("class VIEW3D_HT_header(")
point = view_text.index("        layout = self.layout", start)
point = view_text.index("\n", point) + 1
view_text = view_text[:point] + """        row = layout.row(align=True)
        row.operator_context = 'INVOKE_DEFAULT'
        row.operator("view3d.aurora_ai_ask", text="Alice", icon='USER')
        row.operator("wm.aurora_alice_panel", text="", icon='MENU_PANEL')
        row.operator("view3d.aurora_chatgpt", text="", icon='PREFERENCES').command = "LOGIN"
        row.operator("screen.region_quadview", text="1 / 4 Views", icon='VIEW3D')
        row.operator("screen.screen_full_area", text="", icon='FULLSCREEN_ENTER')
""" + view_text[point:]
view3d.write_text(view_text, encoding="utf-8")
for path in (init, topbar, view3d, *(ui / module.name for module in modules)):
    compile(path.read_text(encoding="utf-8"), str(path), "exec")
print("PASS: patched bundled startup and export menu")
, r'\1layout.menu("TOPBAR_MT_aurora_alice")\n\1layout.menu("TOPBAR_MT_help")', text)
assert count >= 1, "Main menu insertion failed"
topbar.write_text(text, encoding="utf-8")
# Expose product controls directly in each viewport header, including quad view.
view3d = ui / "space_view3d.py"
view_text = view3d.read_text(encoding="utf-8")
start = view_text.index("class VIEW3D_HT_header(")
point = view_text.index("        layout = self.layout", start)
point = view_text.index("\n", point) + 1
view_text = view_text[:point] + """        row = layout.row(align=True)
        row.operator("view3d.aurora_ai_ask", text="Alice", icon='USER')
        row.operator("view3d.aurora_chatgpt", text="", icon='PREFERENCES').command = "LOGIN"
        row.operator("screen.region_quadview", text="1 / 4 Views", icon='VIEW3D')
        row.operator("screen.screen_full_area", text="", icon='FULLSCREEN_ENTER')
""" + view_text[point:]
view3d.write_text(view_text, encoding="utf-8")
for path in (init, topbar, view3d, *(ui / module.name for module in modules)):
    compile(path.read_text(encoding="utf-8"), str(path), "exec")
print("PASS: patched bundled startup and export menu")
