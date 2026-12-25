# SPDX-License-Identifier: GPL-2.0-or-later
"""Live Mesh finds the key of Northern Lights Grid Viewer and of Aurora Viewer."""

import json
import os
from pathlib import Path
import socket
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from nexus_studio import live_mesh
from nexus_studio.live_mesh import MAGIC, LiveMeshClient, token_paths, viewer_keys

NLG, AURORA, OLDER = b"n" * 64, b"a" * 64, b"o" * 64


class FakeViewer:
    """Answers the right key and hangs up on any other, as the Viewer does."""

    def __init__(self, key):
        self.key, self.seen = key, []
        self.server = socket.create_server(("127.0.0.1", 0))
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                stream, _ = self.server.accept()
            except OSError:
                return
            with stream:
                try:
                    with stream.makefile("rb") as reader:
                        key = reader.read(len(MAGIC) + 64)[len(MAGIC):]
                        self.seen.append(key)
                        if key != self.key:
                            continue
                        stream.sendall(json.dumps({
                            "protocol": 1, "features": ["static-meshes", "packed-geometry"]}).encode() + b"\n")
                        reader.read(1)
                except OSError:
                    pass

    def close(self):
        self.server.close()


class LiveMeshViewerTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        places = lambda port: [(self.folder / name / f"{port}.token", viewer) for name, viewer in (
            ("nlg", "Northern Lights Grid Viewer"), ("aurora", "Aurora Viewer"), ("older", "Aurora Viewer"))]
        patcher = patch.object(live_mesh, "token_paths", places)
        patcher.start()
        self.addCleanup(patcher.stop)

    def key(self, name, port, key, age=0):
        path = self.folder / name / f"{port}.token"
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(key)
        os.utime(path, (time.time() - age,) * 2)

    def viewer(self, key):
        viewer = FakeViewer(key)
        self.addCleanup(viewer.close)
        return viewer

    def status(self, port, wanted):
        client = LiveMeshClient(port)
        try:
            deadline = time.monotonic() + 8
            while wanted not in client.status and time.monotonic() < deadline:
                time.sleep(0.01)
            return client.status
        finally:
            client.close()

    def test_each_viewer_connects_from_its_own_folder(self):
        for name, key, shown in (("nlg", NLG, "Northern Lights Grid Viewer"),
                                 ("aurora", AURORA, "Aurora Viewer"), ("older", OLDER, "Aurora Viewer")):
            with self.subTest(name):
                viewer = self.viewer(key)
                self.key(name, viewer.port, key)
                self.assertEqual(f"Connected to {shown}", self.status(viewer.port, "Connected"))

    def test_the_newest_key_is_tried_first(self):
        viewer = self.viewer(AURORA)
        self.key("nlg", viewer.port, NLG, age=60)
        self.key("aurora", viewer.port, AURORA)
        self.assertEqual("Connected to Aurora Viewer", self.status(viewer.port, "Connected"))
        self.assertEqual([AURORA], viewer.seen)

    def test_a_refused_key_moves_on_to_the_next(self):
        viewer = self.viewer(NLG)
        self.key("nlg", viewer.port, NLG, age=60)
        self.key("aurora", viewer.port, AURORA)
        self.assertEqual("Connected to Northern Lights Grid Viewer", self.status(viewer.port, "Connected"))
        self.assertEqual([AURORA, NLG], viewer.seen)

    def test_damaged_keys_are_left_out(self):
        self.key("nlg", 5, b"short")
        self.key("aurora", 5, AURORA + b"\n")
        self.assertEqual([(AURORA, "Aurora Viewer")], viewer_keys(5))

    def test_plain_words_when_no_viewer_is_ready(self):
        viewer = self.viewer(NLG)
        said = self.status(viewer.port, "No Viewer is ready")
        self.assertIn("turn on the preview", said)
        self.assertNotIn("Errno", said)
        self.key("nlg", viewer.port, AURORA)
        self.assertIn("off and on again", self.status(viewer.port, "did not accept"))
        viewer.close()

    def test_plain_words_when_the_viewer_was_closed(self):
        with socket.socket() as spare:
            spare.bind(("127.0.0.1", 0))
            port = spare.getsockname()[1]
            self.key("nlg", port, NLG)
            said = self.status(port, "not answering")
        self.assertIn(f"not answering on port {port}", said)
        self.assertNotIn("Errno", said)


class TokenFolderTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows folders")
    def test_windows_folders(self):
        with patch.dict(os.environ, {"LOCALAPPDATA": "C:/L"}):
            found = [path.as_posix() for path, _name in token_paths(17655)]
        self.assertEqual([f"C:/L/{viewer}/data/blender-live/17655.token" for viewer in (
            "NLG/NLGViewer", "Aurora/AuroraViewer", "Nexus/AuroraViewer")], found)


if __name__ == "__main__":
    unittest.main()
