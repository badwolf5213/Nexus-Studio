# SPDX-License-Identifier: GPL-2.0-or-later
"""Versioned, safe-default preferences for the standalone Nexus shell."""

from __future__ import annotations

import json
from typing import Any


PREFERENCES_SCHEMA = 4
AUTOSAVE_MINUTES = (5, 10, 30)

DEFAULTS: dict[str, Any] = {
    "standalone/default_display_unit": "m",
    "standalone/appearance": "dark",
    "standalone/auto_recovery_enabled": True,
    "standalone/auto_recovery_interval_minutes": 5,
    "standalone/auto_recovery_retention": 5,
    "standalone/recent_project_limit": 10,
    "standalone/autosave_folder": "",
    "standalone/increment_on_save": False,
    "standalone/update_mode": "ask",
    "standalone/alice_allow_separate_api_billing": False,
    "standalone/live_mesh_viewer_port": 17655,
    "standalone/live_mesh_target_label": "Current Viewer grid",
}


class Preferences:
    """Small facade around QSettings that migrates and validates app settings."""

    def __init__(self, backend):
        self.backend = backend
        self.migrate()

    def migrate(self) -> None:
        try:
            version = int(self.backend.value("standalone/preferences_schema", 0))
        except (TypeError, ValueError):
            version = 0
        if version < 1:
            # Older builds stored the current unit as the only unit preference.
            if self.backend.value("standalone/default_display_unit", None) is None:
                old_unit = self.backend.value("standalone/display_unit", "m")
                if old_unit not in {"m", "cm", "in"}:
                    old_unit = "m"
                self.backend.setValue("standalone/default_display_unit", old_unit)
            for key, value in DEFAULTS.items():
                if self.backend.value(key, None) is None:
                    self.backend.setValue(key, value)
        if version < 4:
            self._rename_former_default_text()
        if version < PREFERENCES_SCHEMA:
            for key, value in DEFAULTS.items():
                if self.backend.value(key, None) is None:
                    self.backend.setValue(key, value)
            self.backend.setValue("standalone/preferences_schema", PREFERENCES_SCHEMA)
        self._normalize()
        self.backend.sync()

    def _rename_former_default_text(self) -> None:
        """Replace the 3D Text default saved before the product was renamed."""
        raw = self.backend.value("standalone/last_used_controls", None)
        try:
            controls = json.loads(raw)
        except (TypeError, ValueError):
            return
        if isinstance(controls, dict) and controls.get("text/content") == "Aurora Nexus":
            controls["text/content"] = "Nexus Studio"
            self.backend.setValue(
                "standalone/last_used_controls", json.dumps(controls, separators=(",", ":")))

    def _normalize(self) -> None:
        unit = self.backend.value("standalone/default_display_unit", "m")
        if unit not in {"m", "cm", "in"}:
            self.backend.setValue("standalone/default_display_unit", "m")
        if self.backend.value("standalone/appearance", "dark") not in {"dark", "light"}:
            self.backend.setValue("standalone/appearance", "dark")
        if self.backend.value("standalone/update_mode", "ask") not in {"ask", "auto", "manual"}:
            self.backend.setValue("standalone/update_mode", "ask")
        for key, default, lower, upper in (
            ("standalone/auto_recovery_interval_minutes", 5, 5, 30),
            ("standalone/auto_recovery_retention", 5, 1, 20),
            ("standalone/recent_project_limit", 10, 1, 20),
        ):
            try:
                value = int(self.backend.value(key, default))
            except (TypeError, ValueError):
                value = default
            self.backend.setValue(key, min(upper, max(lower, value)))
        minutes = self.backend.value("standalone/auto_recovery_interval_minutes", 5)  # older versions allowed any number
        self.backend.setValue("standalone/auto_recovery_interval_minutes",
                              min(AUTOSAVE_MINUTES, key=lambda choice: abs(choice - int(minutes))))
        enabled = self.backend.value("standalone/auto_recovery_enabled", True)
        if isinstance(enabled, str):
            enabled = enabled.strip().casefold() not in {"false", "0", "no", "off", ""}
        else:
            enabled = bool(enabled)
        self.backend.setValue("standalone/auto_recovery_enabled", enabled)
        try:
            port = int(self.backend.value("standalone/live_mesh_viewer_port", 17655))
        except (TypeError, ValueError):
            port = 17655
        self.backend.setValue("standalone/live_mesh_viewer_port", min(65535, max(1, port)))
        label = self.backend.value("standalone/live_mesh_target_label", "Current Viewer grid")
        if not isinstance(label, str) or label.strip() in ("", "Current Aurora Viewer grid"):  # the old default
            label = "Current Viewer grid"
        self.backend.setValue("standalone/live_mesh_target_label", label.strip()[:256])
        api_billing = self.backend.value("standalone/alice_allow_separate_api_billing", False)
        if isinstance(api_billing, str):
            api_billing = api_billing.strip().casefold() not in {"false", "0", "no", "off", ""}
        else:
            api_billing = bool(api_billing)
        self.backend.setValue("standalone/alice_allow_separate_api_billing", api_billing)

    def value(self, key: str, default: Any = None, **kwargs):
        return self.backend.value(key, default, **kwargs)

    def setValue(self, key: str, value: Any) -> None:  # Qt-compatible spelling for the existing shell.
        self.backend.setValue(key, value)

    def remove(self, key: str) -> None:
        self.backend.remove(key)

    def sync(self) -> None:
        self.backend.sync()
