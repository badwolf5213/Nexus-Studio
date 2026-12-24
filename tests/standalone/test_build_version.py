# SPDX-License-Identifier: GPL-2.0-or-later
"""The fourth version part must name the exact commit, or be left out."""

import json
from pathlib import Path
import tempfile
import unittest

from nexus_studio import __version__
from nexus_studio.build_version import full_version
from nexus_studio.graphics_mode import BUILD_INFO_NAME


class BuildVersionTests(unittest.TestCase):
    def version(self, content=None):
        with tempfile.TemporaryDirectory() as directory:
            if content is not None:
                (Path(directory) / BUILD_INFO_NAME).write_text(content, encoding="utf-8")
            return full_version(Path(directory))

    def test_build_shows_its_commit(self):
        info = {"source_revision": "0987560f" + "a" * 32, "source_modified": False}
        self.assertEqual(__version__ + ".0987560f", self.version(json.dumps(info)))
        info["source_modified"] = True
        self.assertEqual(__version__ + ".0987560f-modified", self.version(json.dumps(info)))

    def test_unknown_commit_is_left_out(self):
        for content in (None, "not json", "[]", "{}", json.dumps({"source_revision": "Not embedded"})):
            with self.subTest(content):
                self.assertEqual(__version__, self.version(content))


if __name__ == "__main__":
    unittest.main()
