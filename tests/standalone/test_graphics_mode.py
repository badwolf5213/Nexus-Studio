# SPDX-License-Identifier: GPL-2.0-or-later
"""Graphics mode selection and viewport shader switches."""

import json
from pathlib import Path
import tempfile
import unittest

from nexus_studio.graphics_mode import BUILD_INFO_NAME, software_graphics_requested

try:
    from nexus_studio.qt_app import ViewportCanvas
except ImportError:
    ViewportCanvas = None


class SoftwareGraphicsRequestTests(unittest.TestCase):
    def requested(self, content=None, environment=None):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            if content is not None:
                (root / BUILD_INFO_NAME).write_text(content, encoding="utf-8")
            return software_graphics_requested(root, environment or {})

    def test_graphics_card_is_the_default(self):
        self.assertFalse(self.requested())
        self.assertFalse(self.requested(json.dumps({"software_graphics": False})))
        self.assertFalse(self.requested("not json"))
        self.assertFalse(self.requested("[]"))

    def test_build_information_can_request_software_graphics(self):
        self.assertTrue(self.requested(json.dumps({"software_graphics": True})))

    def test_environment_overrides_build_information(self):
        name = "NEXUS_SOFTWARE_GRAPHICS"
        self.assertTrue(self.requested(environment={name: "1"}))
        self.assertFalse(self.requested(json.dumps({"software_graphics": True}), {name: "0"}))


@unittest.skipIf(ViewportCanvas is None, "PySide6 is not installed")
class ShaderSwitchTests(unittest.TestCase):
    def test_outline_color_switch_is_sent_as_an_integer(self):
        # setUniformValue(name, int) reaches OpenGL as a float, which it rejects.
        calls = []

        class Recorder:
            def __getattr__(self, name):
                return lambda *args: calls.append((name, args))

        canvas = type("Canvas", (), {"_program": Recorder(), "_gl": Recorder()})()
        ViewportCanvas._draw(canvas, Recorder(), 2, 3, 1, 0, 0, 0, (0.1, 0.2, 0.3, 1.0))
        self.assertIn(("setUniformValue1i", ("u_override_color", 1)), calls)
        self.assertNotIn("u_override_color",
                         [args[0] for name, args in calls if name == "setUniformValue"])

    def test_viewport_only_calls_functions_qt_provides(self):
        # A missing function drops every viewport to the slow CPU renderer.
        import inspect
        import re
        from PySide6.QtGui import QOpenGLFunctions
        names = set(re.findall(r"_gl\.(gl[A-Z]\w*)\(", inspect.getsource(ViewportCanvas)))
        self.assertIn("glDrawArrays", names)
        self.assertEqual([], sorted(name for name in names if not hasattr(QOpenGLFunctions, name)))


if __name__ == "__main__":
    unittest.main()
