# SPDX-License-Identifier: GPL-2.0-or-later
"""Small persistent registry for optional Aurora Nexus interface modules."""
import json
import os
from pathlib import Path

import bpy
from bpy.props import BoolProperty, EnumProperty
from bpy.types import Operator, Panel

MODULES = {
    "modeling": {"label": "Modeling and OpenSim Studio", "version": "1.1.0", "dependencies": ()},
    "alice": {"label": "Alice Assistant", "version": "1.0.5", "dependencies": ()},
    "github": {"label": "GitHub Workspace", "version": "1.0.5", "dependencies": ("modeling",)},
    "recovery": {"label": "Project Version and Recovery", "version": "0.1.0", "dependencies": ()},
    "assets": {"label": "Integrated Asset Library", "version": "0.1.0", "dependencies": ()},
    "lsl": {"label": "LSL Script Studio", "version": "0.1.0", "dependencies": ()},
    "texture": {"label": "Texture Studio", "version": "0.1.0", "dependencies": ()},
    "performance": {"label": "Performance Analyzer", "version": "0.1.0", "dependencies": ()},
    "archive": {"label": "OAR / IAR Archive Manager", "version": "0.1.0", "dependencies": ()},
    "architecture": {"label": "Architectural Building Tools", "version": "0.1.0", "dependencies": ()},
    "local_ai": {"label": "Local AI Provider", "version": "0.1.0", "dependencies": ()},
    "migration": {"label": "Universal Model Import and Migration", "version": "0.2.0", "dependencies": ()},
    "updates": {"label": "Update Manager", "version": "0.1.0", "dependencies": ()},
    "protection": {"label": "Component Protection", "version": "0.1.0", "dependencies": ("alice",)},
    "avatar": {"label": "Avatar, Clothing and Animation Studio", "version": "0.1.0", "dependencies": ("modeling",)},
}
DEFAULTS = {"modeling": True, "alice": True, "github": True, "recovery": True, "assets": True, "lsl": True, "texture": True, "performance": True, "archive": True, "architecture": True, "local_ai": True, "migration": True, "updates": True, "protection": True, "avatar": True}


def _path():
    return Path(bpy.utils.user_resource('CONFIG', create=True)) / "aurora-modules.json"


def _stored_settings():
    path = _path()
    try:
        values = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"Module settings could not be read; the file was preserved: {exc}") from None
    if not isinstance(values, dict):
        raise RuntimeError("Module settings are not a JSON object; the file was preserved.")
    # Preserve preferences saved by versions using the former internal key.
    if "local_ai" not in values and "rain_ai" in values:
        values["local_ai"] = values["rain_ai"]
    return {key: bool(values.get(key, default)) for key, default in DEFAULTS.items()}


def settings():
    try:
        return _stored_settings()
    except RuntimeError:
        # Keep the panels usable with safe defaults, but never write over the
        # unreadable file without the user first repairing or removing it.
        return DEFAULTS.copy()


def settings_problem():
    try:
        _stored_settings()
    except RuntimeError as exc:
        return str(exc)
    return ""


def enabled(module):
    if module == "rain_ai":  # Compatibility for older callers.
        module = "local_ai"
    values = settings()
    if module not in MODULES or not values.get(module, False):
        return False
    return all(enabled(dependency) for dependency in MODULES[module]["dependencies"])


def _dependents(module, values):
    """Return enabled modules that transitively require *module*."""
    found = set()
    pending = [module]
    while pending:
        dependency = pending.pop()
        for key, info in MODULES.items():
            if key not in found and values.get(key, False) and dependency in info["dependencies"]:
                found.add(key)
                pending.append(key)
    return found


def _enable_dependencies(module, values):
    for dependency in MODULES[module]["dependencies"]:
        values[dependency] = True
        _enable_dependencies(dependency, values)


def set_enabled(module, value):
    if module not in MODULES:
        raise ValueError("Unknown Aurora Nexus module.")
    values = _stored_settings()
    if value:
        values[module] = True
        _enable_dependencies(module, values)
    else:
        values[module] = False
        for dependent in _dependents(module, values):
            values[dependent] = False
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    try:
        temporary.write_text(json.dumps(values, sort_keys=True, indent=2), encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def reset(module):
    if module not in MODULES:
        raise ValueError("Unknown Aurora Nexus module.")
    values = settings()
    values[module] = DEFAULTS[module]
    set_enabled(module, values[module])


class VIEW3D_OT_aurora_module_toggle(Operator):
    bl_idname = "view3d.aurora_module_toggle"
    bl_label = "Set Aurora Module"
    module: EnumProperty(items=[(key, info["label"], "") for key, info in MODULES.items()])
    enabled: BoolProperty()

    def execute(self, context):
        try:
            set_enabled(self.module, self.enabled)
        except (OSError, ValueError, RuntimeError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        for window in context.window_manager.windows:
            for area in window.screen.areas:
                area.tag_redraw()
        return {'FINISHED'}


class VIEW3D_OT_aurora_module_reset(Operator):
    bl_idname = "view3d.aurora_module_reset"
    bl_label = "Restore Module Defaults"
    module: EnumProperty(items=[(key, info["label"], "") for key, info in MODULES.items()])

    def execute(self, context):
        try:
            reset(self.module)
        except (OSError, ValueError, RuntimeError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        for window in context.window_manager.windows:
            for area in window.screen.areas:
                area.tag_redraw()
        return {'FINISHED'}


class VIEW3D_PT_aurora_modules(Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "OpenSim Studio"
    bl_label = "Aurora Module Manager"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout
        problem = settings_problem()
        if problem:
            layout.label(text="Module settings are unreadable; defaults are shown.", icon='ERROR')
            layout.label(text="The settings file was preserved. Repair it before changing modules.")
        current = settings()
        for key, info in MODULES.items():
            box = layout.box()
            row = box.row(align=True)
            effective = enabled(key)
            row.label(text=info["label"])
            op = row.operator("view3d.aurora_module_toggle",
                              text="Enabled" if effective else "Enable" if current[key] else "Disabled",
                              depress=effective)
            op.module, op.enabled = key, not effective
            box.label(text="Version " + info["version"])
            box.label(text="Dependencies: " + (", ".join(info["dependencies"]) or "None"))
            if current[key] and not effective:
                missing = [MODULES[name]["label"] for name in info["dependencies"] if not enabled(name)]
                box.label(text="Unavailable; enable: " + ", ".join(missing), icon='ERROR')
            elif effective:
                box.label(text="Ready", icon='CHECKMARK')
            else:
                box.label(text="Disabled", icon='PAUSE')
            op = box.operator("view3d.aurora_module_reset", text="Restore Defaults")
            op.module = key


classes = (VIEW3D_OT_aurora_module_toggle, VIEW3D_OT_aurora_module_reset, VIEW3D_PT_aurora_modules)
