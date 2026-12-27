# SPDX-License-Identifier: GPL-2.0-or-later
"""Publishing a build, against a small stand-in for GitHub on this computer."""
from __future__ import annotations

import contextlib
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
import zipfile

from nexus_studio import updates

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("release_catalog", ROOT / "build_files/standalone/release_catalog.py")
release_catalog = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release_catalog)
github_release = release_catalog.github_release
SIGNING = "5a" * 32
PUBLIC = release_catalog.public_half(release_catalog.load_key(SIGNING))
COMMIT = "ab" * 20


class _FakeGitHub(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _answer(self, code, value=None):
        body = b"" if value is None else json.dumps(value).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _handle(self):
        store = self.server.releases
        data = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        address = urlsplit(self.path)
        route = address.path.removeprefix("/repos/badwolf5213/Nexus-Studio")
        self.server.calls.append((self.command, route))
        if self.headers["Authorization"] != "Bearer good":
            return self._answer(401, {})
        if route == "":
            return self._answer(200, {})
        if route.startswith(("/releases/tags/", "/git/ref/tags/")):
            tag = route.rsplit("/", 1)[1]
            found = [r for r in store.values() if r["tag_name"] == tag and not r["draft"]]
            return self._answer(200, found[0]) if found else self._answer(404, {})
        if route == "/releases" and self.command == "GET":
            return self._answer(200, list(store.values()))
        if route == "/releases":
            number = max(store, default=0) + 1
            store[number] = {**json.loads(data), "id": number, "assets": [], "html_url": f"https://example/{number}"}
            return self._answer(201, store[number])
        if route.startswith("/releases/assets/"):
            wanted = int(route.rsplit("/", 1)[1])
            assets, asset = next((r["assets"], a) for r in store.values() for a in r["assets"] if a["id"] == wanted)
            if self.command == "DELETE":
                assets.remove(asset)
                return self._answer(204)
            if self.command == "PATCH":
                name = json.loads(data)["name"]
                if any(other["name"] == name for other in assets):
                    return self._answer(422, {})
                asset["name"] = name
            return self._answer(200, asset)
        number = int(route.split("/")[2])
        if route.endswith("/assets"):
            name = parse_qs(address.query)["name"][0]
            if self.server.damage and self.server.damage in name:
                data = data[:-1] + b"?"
            self.server.sent += 1
            asset = {"id": self.server.sent, "name": name, "size": len(data), "state": "uploaded",
                     "digest": "sha256:" + hashlib.sha256(data).hexdigest()}
            self.server.bodies[asset["id"]] = data
            store[number]["assets"].append(asset)
            return self._answer(201, asset)
        if self.command == "DELETE":
            del store[number]
            return self._answer(204)
        if self.command == "PATCH":
            store[number].update(json.loads(data))
        return self._answer(200, store[number])

    do_GET = do_POST = do_PATCH = do_DELETE = _handle


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.version = github_release.source_version(ROOT)
        self.server = HTTPServer(("127.0.0.1", 0), _FakeGitHub)
        self.server.releases, self.server.calls, self.server.damage = {}, [], ""
        self.server.sent, self.server.bodies = 0, {}
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self._build()

    def _build(self, **info):
        for old in self.folder.iterdir():
            old.unlink()
        self.zip = self.folder / f"Nexus-Studio-{self.version}.{COMMIT[:8]}-Windows.zip"
        with zipfile.ZipFile(self.zip, "w") as archive:
            archive.writestr("Nexus/nexus-build-info.json",
                             json.dumps({"source_revision": COMMIT, "source_modified": False, **info}))
        (self.folder / "SHA256SUMS.txt").write_text(f"{github_release.digest(self.zip)}  {self.zip.name}\n")

    def _run(self, *arguments, token="good", new="", script=github_release.main, signing=SIGNING):
        address = f"http://127.0.0.1:{self.server.server_port}"
        real = github_release.GitHub
        said = io.StringIO()
        with patch.object(github_release, "GitHub", lambda key: real(key, address, address)), \
                patch.dict(os.environ, {"NEXUS_RELEASE_TOKEN": token, "WHATS_NEW": new,
                                         "NEXUS_SIGNING_KEY": signing}), \
                contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            code = script(list(arguments) or ["--folder", str(self.folder)])
        self.assertNotIn("good", said.getvalue())
        self.assertNotIn(SIGNING, said.getvalue())
        return code, said.getvalue()

    def test_a_release_has_the_files_the_commit_and_the_notes(self):
        self.assertEqual(0, self._run("--check")[0])
        self.assertEqual({}, self.server.releases)
        code, said = self._run(new="Focus & \"Isolate\"")
        self.assertEqual(0, code, said)
        release, = self.server.releases.values()
        self.assertEqual((f"v{self.version}", COMMIT, False), (release["tag_name"], release["target_commitish"], release["draft"]))
        self.assertEqual(self.version.startswith("0."), release["prerelease"])
        self.assertEqual({self.zip.name, "SHA256SUMS.txt"}, {item["name"] for item in release["assets"]})
        self.assertIn("Focus & \"Isolate\"", release["body"])

    def _add_setup(self, name=None):
        setup = self.folder / (name or f"{self.zip.stem}-Setup.exe")
        setup.write_bytes(b"setup")
        with (self.folder / "SHA256SUMS.txt").open("a") as sums:
            sums.write(f"{github_release.digest(setup)}  {setup.name}\n")
        return setup

    def test_a_setup_is_published_too(self):
        self._run()
        self.assertNotIn("Setup.exe", next(iter(self.server.releases.values()))["body"])
        self.server.releases.clear()
        setup = self._add_setup()
        code, said = self._run()
        self.assertEqual(0, code, said)
        release, = self.server.releases.values()
        self.assertEqual({self.zip.name, setup.name, "SHA256SUMS.txt"}, {item["name"] for item in release["assets"]})
        self.assertIn("To install Nexus", release["body"])
        self.assertNotIn("@@", release["body"])
        setup.write_bytes(b"other")
        with self.assertRaisesRegex(github_release.ReleaseError, "checksums"):
            github_release.read_build(self.folder, self.version)
        self._build()
        self._add_setup("Other-Setup.exe")
        with self.assertRaisesRegex(github_release.ReleaseError, "does not belong"):
            github_release.read_build(self.folder, self.version)

    def test_a_published_version_is_never_touched(self):
        self._run()
        before = json.dumps(self.server.releases)
        for arguments in ((), ("--check",)):
            code, said = self._run(*arguments)
            self.assertEqual(1, code)
            self.assertIn("already published", said)
        self.assertEqual(before, json.dumps(self.server.releases))

    def test_a_damaged_upload_stays_a_draft_and_the_next_try_replaces_it(self):
        other = {"id": 1, "tag_name": f"v{self.version}", "draft": True, "body": "Made by a person", "assets": []}
        self.server.releases[1] = dict(other)
        self.server.damage = ".zip"
        code, said = self._run()
        self.assertEqual(1, code)
        self.assertIn("incorrectly", said)
        self.assertTrue(all(item["draft"] for item in self.server.releases.values()))
        self.server.damage = ""
        self.assertEqual(0, self._run()[0])
        self.assertEqual(other, self.server.releases[1])
        self.assertEqual(1, sum(not item["draft"] for item in self.server.releases.values()))
        self.assertEqual(2, len(self.server.releases))

    def test_a_missing_or_wrong_key_stops_before_the_build(self):
        for token, words in (("", "key is missing"), ("old", "expired")):
            code, said = self._run("--check", token=token)
            self.assertEqual(1, code)
            self.assertIn(words, said)

    def test_a_build_that_does_not_fit_its_commit_or_checksum_is_refused(self):
        for change, words in ({"source_modified": True}, "differ"), ({"source_revision": None}, "which commit"), \
                ({"source_revision": "cd" * 20}, "zip name"):
            self._build(**change)
            self.assertIn(words, self._run()[1])
        self._build()
        with self.zip.open("ab") as stream:
            stream.write(b"x")
        self.assertIn("checksum", self._run()[1])
        self.assertEqual({}, self.server.releases)

    # --- with the list of versions ---

    def _publish(self, *arguments, known=PUBLIC, address=release_catalog.LIST_ADDRESS, **options):
        with tempfile.TemporaryDirectory() as folder:
            sources = Path(folder) / "sources.json"
            sources.write_text(json.dumps({"catalogs": [address], "public_keys": [known]}))
            return self._run(*arguments, script=lambda given: release_catalog.main(given, sources), **options)

    def _list(self):
        release = next(r for r in self.server.releases.values() if r["tag_name"] == "updates")
        asset, = release["assets"]
        self.assertEqual("catalog.json", asset["name"])
        return release, self.server.bodies[asset["id"]]

    def _next_version(self, version):
        patcher = patch.object(release_catalog, "source_version", lambda _root: version)
        other = patch.object(github_release, "source_version", lambda _root: version)
        for item in (patcher, other):
            item.start()
            self.addCleanup(item.stop)
        self.version = version
        self._build()

    def test_nexus_finds_each_new_release_in_the_list(self):
        self._next_version("0.8.0")
        self.assertEqual(0, self._publish("--check")[0])
        self.assertEqual({}, self.server.releases)
        for version in ("0.8.0", "0.9.0"):
            self._next_version(version)
            code, said = self._publish(new="Good news")
            self.assertEqual(0, code, said)
            release, raw = self._list()
            self.assertEqual((False, True), (release["draft"], release["prerelease"]))
            found = updates.newest_release(updates.open_catalog(raw, [PUBLIC]), "0.1.117", release_catalog.LIST_ADDRESS)
            self.assertEqual((version, COMMIT, "Good news", self.zip.stat().st_size, github_release.digest(self.zip)),
                             (found.version, found.revision, found.notes, found.size, found.sha256))
            self.assertEqual(f"https://github.com/badwolf5213/Nexus-Studio/releases/download/v{version}/{self.zip.name}",
                             found.address)
        self.assertEqual(3, len(self.server.releases))
        catalog = updates.open_catalog(raw, [PUBLIC])
        self.assertIsNone(updates.newest_release(catalog, "0.1.117", release_catalog.LIST_ADDRESS, package="setup"))
        self._next_version("0.9.1")
        setup = self._add_setup()
        self.assertEqual(0, self._publish()[0])
        catalog = updates.open_catalog(self._list()[1], [PUBLIC])
        for package, file in (("zip", self.zip), ("setup", setup)):
            found = updates.newest_release(catalog, "0.1.117", release_catalog.LIST_ADDRESS, package=package)
            self.assertEqual((file.name, github_release.digest(file)), (found.address.rsplit("/", 1)[1], found.sha256))

    def test_a_list_that_arrives_damaged_leaves_the_old_one_and_the_next_release_repairs_it(self):
        self._next_version("0.8.0")
        self._publish()
        _release, before = self._list()
        self.server.damage = "catalog"
        self._next_version("0.9.0")
        code, said = self._publish()
        self.assertEqual(1, code)
        self.assertIn("release itself is on GitHub", said)
        release = next(r for r in self.server.releases.values() if r["tag_name"] == "updates")
        self.assertIn(before, [self.server.bodies[a["id"]] for a in release["assets"] if a["name"] == "catalog.json"])
        self.server.damage = ""
        self._next_version("0.10.0")
        self.assertEqual(0, self._publish()[0])
        self.assertIn(b"v0.10.0", self._list()[1])

    def test_wrong_signing_keys_and_a_missing_address_stop_before_the_build(self):
        for options, words in (({"signing": ""}, "missing or not usable"), ({"signing": "5b" * 32}, "does not belong"),
                               ({"address": "https://example.org/catalog.json"}, "address")):
            for arguments in (("--check",), ()):
                code, said = self._publish(*arguments, **options)
                self.assertEqual(1, code)
                self.assertIn(words, said)
        self.assertEqual([], self.server.calls)

    def test_a_release_somebody_made_by_hand_is_not_changed(self):
        self.server.releases[1] = {"id": 1, "tag_name": "updates", "draft": False, "body": "Mine", "assets": []}
        code, said = self._publish()
        self.assertEqual(1, code)
        self.assertIn("was not made by this script", said)
        self.assertEqual([], self.server.releases[1]["assets"])

    def test_nexus_looks_where_the_list_is_published(self):
        catalogs, keys = updates.read_sources()
        self.assertEqual([release_catalog.LIST_ADDRESS], catalogs)
        self.assertTrue(all(len(bytes.fromhex(key)) == 32 for key in keys))


if __name__ == "__main__":
    unittest.main()
