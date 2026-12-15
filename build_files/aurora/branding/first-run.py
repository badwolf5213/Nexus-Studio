# SPDX-License-Identifier: GPL-2.0-or-later
"""Initialize an Aurora modeling workspace without modifying saved projects."""
import bpy
from pathlib import Path
from bl_ui import space_aurora_modeling

def setup():
    if bpy.app.background:
        return None
    window = bpy.context.window
    if window is None:
        return 0.5
    config = Path(bpy.utils.user_resource('CONFIG', create=True))
    marker = config / "aurora-layout-v2"
    if marker.exists() or bpy.data.filepath:
        return None
    theme = Path(__file__).with_name("Aurora_Midnight.xml")
    if not (config / "userpref.blend").exists() and bpy.ops.script.execute_preset.poll():
        bpy.ops.script.execute_preset(filepath=str(theme), menu_idname="USERPREF_MT_interface_theme_presets")
        bpy.ops.wm.save_userpref()
    workspace = space_aurora_modeling.ensure_modeling_workspace(window)
    if workspace is None:
        print("Aurora: the default Modeling workspace is unavailable")
        return None
    for open_window in bpy.context.window_manager.windows:
        open_window.workspace = workspace
    # Construct the default native command, Alice, Outliner, and four-view areas
    # in this new unnamed session. Saved projects bypass first-run unchanged.
    space_aurora_modeling.schedule_default_workspace(quad_view=True)
    # Do not save a startup .blend over an existing user startup file.
    # The launcher applies the default to unsaved sessions on each startup.
    return None

if not bpy.app.background:
    bpy.app.timers.register(setup, first_interval=0.5)
