# SPDX-License-Identifier: GPL-2.0-or-later
"""Nexus Studio product-rename compatibility and user-data migration tests."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from nexus_studio.preferences import Preferences
from nexus_studio.project_format import load_project, save_project
from nexus_studio.scene import Scene
from nexus_studio.user_data_migration import copy_missing_settings, copy_missing_user_files


class ProductRenameCompatibilityTests(unittest.TestCase):
    def test_preference_migration_preserves_new_values(self):
        class Settings:
            def __init__(self, values=None):
                self.values = dict(values or {})

            def allKeys(self):
                return list(self.values)

            def contains(self, key):
                return key in self.values

            def value(self, key):
                return self.values[key]

            def setValue(self, key, value):
                self.values[key] = value

            def sync(self):
                pass

        old = Settings({"display/unit": "cm", "recent": ["old.nexus"]})
        new = Settings({"display/unit": "m"})
        self.assertEqual(1, copy_missing_settings(old, new))
        self.assertEqual("m", new.value("display/unit"))
        self.assertEqual(["old.nexus"], new.value("recent"))
        self.assertEqual("cm", old.value("display/unit"))

    def test_former_default_3d_text_is_renamed_once(self):
        class Backend(dict):
            def value(self, key, default=None):
                return self.get(key, default)

            def setValue(self, key, value):
                self[key] = value

            def sync(self):
                pass

        key = "standalone/last_used_controls"

        def saved(text):
            return json.dumps({"text/content": text, "create/name": "Aurora Nexus"})

        backend = Backend({"standalone/preferences_schema": 3, key: saved("Aurora Nexus")})
        Preferences(backend)
        self.assertEqual(
            {"text/content": "Nexus Studio", "create/name": "Aurora Nexus"}, json.loads(backend[key]))
        # Text typed after the migration belongs to the user, even the old name.
        backend[key] = saved("Aurora Nexus")
        Preferences(backend)
        self.assertEqual("Aurora Nexus", json.loads(backend[key])["text/content"])

        for untouched in (saved("My sign"), "not json", "[]"):
            backend = Backend({"standalone/preferences_schema": 3, key: untouched})
            Preferences(backend)
            self.assertEqual(untouched, backend[key])

    def test_legacy_nexus_project_format_remains_openable(self):
        scene = Scene()
        scene.add_box("Legacy project", (1.0, 2.0, 3.0))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "legacy.nexus"
            save_project(path, name="Legacy project", scene=scene.to_dict())
            replacement = path.with_suffix(".tmp")
            with zipfile.ZipFile(path, "r") as source, zipfile.ZipFile(replacement, "w") as target:
                for name in source.namelist():
                    data = source.read(name)
                    if name == "manifest.json":
                        manifest = json.loads(data)
                        manifest["format"] = "aurora-nexus-project"
                        data = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
                    target.writestr(name, data)
            replacement.replace(path)
            project = load_project(path)
            self.assertEqual("Legacy project", project.name)
            self.assertEqual("Legacy project", project.scene["objects"][0]["name"])

    def test_user_file_migration_copies_only_missing_regular_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            old = root / "Aurora Nexus"
            new = root / "Nexus Studio"
            (old / "AutoRecovery").mkdir(parents=True)
            (old / "AutoRecovery" / "snapshot.nexus").write_bytes(b"old recovery")
            (old / "prefs.ini").write_text("old settings", encoding="utf-8")
            (new).mkdir()
            (new / "prefs.ini").write_text("new settings", encoding="utf-8")

            copied = copy_missing_user_files(old, new)

            self.assertEqual(1, copied)
            self.assertEqual(b"old recovery", (new / "AutoRecovery" / "snapshot.nexus").read_bytes())
            self.assertEqual("new settings", (new / "prefs.ini").read_text(encoding="utf-8"))
            self.assertEqual("old settings", (old / "prefs.ini").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
