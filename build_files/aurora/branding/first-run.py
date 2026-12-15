# SPDX-License-Identifier: GPL-2.0-or-later
"""Initialize an Aurora modeling workspace without modifying saved projects."""
import bpy
from pathlib import Path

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
    # Rename only the unsaved startup workspace. Preserve all other workspaces.
    window.workspace.name = "Aurora Modeling"
    screen = window.screen
    views = [a for a in screen.areas if a.type == 'VIEW_3D']
    if not views:
        return 0.5
    area = max(views, key=lambda a: a.width * a.height)
    region = next((r for r in area.regions if r.type == 'WINDOW'), None)
    if region is None:
        return 0.5
    with bpy.context.temp_override(window=window, area=area, region=region):
        space = area.spaces.active
        space.show_region_toolbar = True
        space.show_region_ui = True
        if not space.region_quadviews and bpy.ops.screen.region_quadview.poll():
            bpy.ops.screen.region_quadview()
        if not space.region_quadviews:
            print("Aurora: quad view could not be initialized")
            return None
        try:
            space.region_quadviews[0].view_rotation = (1.0, 0.0, 0.0, 0.0)
        except (AttributeError, TypeError, RuntimeError):
            pass
    for panel in screen.areas:
        if panel.type == 'PROPERTIES':
            try:
                panel.spaces.active.context = 'MODIFIER'
            except TypeError:
                pass
    # Do not save a startup .blend over an existing user startup file.
    # The launcher applies the default to unsaved sessions on each startup.
    return None

if not bpy.app.background:
    bpy.app.timers.register(setup, first_interval=0.5)
