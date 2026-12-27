# SPDX-License-Identifier: GPL-2.0-or-later
"""Publish a finished portable build as a GitHub release. Jenkins runs this through release_catalog.py.

The files go into a draft first, which only collaborators can see. The draft becomes a release after GitHub
confirms every file. A version that is already published is never changed or replaced.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import zipfile

REPOSITORY = "badwolf5213/Nexus-Studio"
API = "https://api.github.com"
UPLOADS = "https://uploads.github.com"
TOKEN_NAME = "NEXUS_RELEASE_TOKEN"
MARK = "<!-- made by Nexus Jenkins -->"
INTRO = """Nexus Studio for Windows.

@@SETUP@@**Without installing:** download the zip, extract the **whole** zip to a normal folder and double-click
`NexusStudio.exe`. Nexus cannot run from inside the zip window.

Nexus is still being made, so keep copies of work you care about. Windows may show a blue
"Windows protected your PC" box, because this build is not signed. Click **More info**, then **Run anyway**."""


WITH_SETUP = """**To install Nexus:** download the file that ends in `-Setup.exe` under **Assets** and double-click it.

"""


class ReleaseError(Exception):
    """A reason not to publish, written for the person reading the Jenkins log."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # the token never follows to another address


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def source_version(repo: Path) -> str:
    text = (repo / "nexus_studio" / "__init__.py").read_text(encoding="utf-8")
    found = re.search(r'^__version__ = "(\d+\.\d+\.\d+)"', text, re.MULTILINE)
    if not found:
        raise ReleaseError("The Nexus version number was not found.")
    return found[1]


def read_build(folder: Path, version: str) -> tuple[list[Path], str]:
    """Return the files to publish and the commit they were made from, after checking them.

    The zip comes first and SHA256SUMS.txt last. Between them is the Setup, when the build machine could make one.
    """
    zips = list(folder.glob("*.zip"))
    sums = folder / "SHA256SUMS.txt"
    if len(zips) != 1 or not sums.is_file():
        raise ReleaseError("Expected one zip and SHA256SUMS.txt from the build.")
    setups = list(folder.glob("*.exe"))
    if setups and [item.name for item in setups] != [f"{zips[0].stem}-Setup.exe"]:
        raise ReleaseError("The Setup does not belong to the zip.")
    if sums.read_text(encoding="utf-8").split() != [part for item in (*zips, *setups) for part in (digest(item), item.name)]:
        raise ReleaseError("The files do not match their checksums.")
    with zipfile.ZipFile(zips[0]) as archive:
        names = [name for name in archive.namelist() if name.endswith("/nexus-build-info.json")]
        if len(names) != 1:
            raise ReleaseError("The build information is missing from the zip.")
        info = json.loads(archive.read(names[0]))
    commit = info.get("source_revision")
    if not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ReleaseError("The build does not say which commit it was made from.")
    if info.get("source_modified") is not False:
        raise ReleaseError("The build was made from files that differ from the commit.")
    if f"-{version}.{commit[:8]}-" not in zips[0].name:
        raise ReleaseError("The zip name does not match the version.")
    return [*zips, *setups, sums], commit


class GitHub:
    def __init__(self, token: str, api: str = API, uploads: str = UPLOADS):
        if not token:
            raise ReleaseError(f"The GitHub key is missing ({TOKEN_NAME}). See build_files/standalone/JENKINS.md")
        self.token, self.api, self.uploads = token, f"{api}/repos/{REPOSITORY}", f"{uploads}/repos/{REPOSITORY}"
        self.opener = build_opener(_NoRedirect())

    def request(self, url: str, method: str = "GET", data=None, headers=None, missing_ok=False):
        if isinstance(data, dict):
            data = json.dumps(data).encode("utf-8")
        request = Request(url, data=data, method=method, headers={
            "Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "nexus-studio-release", **(headers or {})})
        try:
            with self.opener.open(request, timeout=600) as response:
                body = response.read()
        except HTTPError as error:
            if missing_ok and error.code == 404:
                return None
            hint = " Check that the key has not expired and may write Contents." if error.code in (401, 403, 404) else ""
            raise ReleaseError(f"GitHub refused {method} {urlsplit(url).path}: {error.code}.{hint}") from None
        except URLError as error:
            raise ReleaseError(f"GitHub could not be reached: {error.reason}") from None
        return json.loads(body) if body else None

    def check_free(self, tag: str) -> None:
        self.request(self.api)  # a wrong key stops here, not after the whole build
        for route in ("/releases/tags/", "/git/ref/tags/"):
            if self.request(self.api + route + quote(tag), missing_ok=True) is not None:
                raise ReleaseError(f"{tag} is already published. Raise the version number first.")

    def _verify(self, release: dict, files: dict[str, tuple[int, str]]) -> None:
        found = {item["name"]: item for item in release["assets"]}
        if set(found) != set(files):
            raise ReleaseError("The files on GitHub are not the files of this build.")
        for name, (size, checksum) in files.items():
            item = found[name]
            if (item["state"], item["size"]) != ("uploaded", size) or item.get("digest") != f"sha256:{checksum}":
                raise ReleaseError(f"GitHub received {name} incorrectly.")

    def publish(self, tag: str, commit: str, title: str, notes: str, paths: list[Path], preview: bool) -> str:
        self.check_free(tag)
        for old in self.request(self.api + "/releases?per_page=100"):
            # Only what an earlier, interrupted run of this script left behind.
            if old["draft"] and old["tag_name"] == tag and MARK in (old["body"] or ""):
                self.request(f"{self.api}/releases/{old['id']}", "DELETE")
        release = self.request(self.api + "/releases", "POST", {
            "tag_name": tag, "target_commitish": commit, "name": title, "body": f"{notes}\n\n{MARK}",
            "draft": True, "prerelease": preview})
        route = f"/releases/{release['id']}"
        files = {}
        for path in paths:
            files[path.name] = (path.stat().st_size, digest(path))
            print(f"Sending {path.name} ({path.stat().st_size / 1048576:.1f} MB)", flush=True)
            with path.open("rb") as stream:
                self.request(f"{self.uploads}{route}/assets?name={quote(path.name)}", "POST", stream, {
                    "Content-Type": "application/octet-stream", "Content-Length": str(path.stat().st_size)})
        for _try in range(5):  # GitHub can need a moment to work out the checksums
            sent = self.request(self.api + route)
            if all(item.get("digest") for item in sent["assets"]):
                break
            time.sleep(3)
        self._verify(sent, files)
        done = self.request(self.api + route, "PATCH", {"draft": False})
        if done["draft"] or done["tag_name"] != tag:
            raise ReleaseError("GitHub kept the release as a draft.")
        return done["html_url"]

    def replace_file(self, tag: str, name: str, data: bytes, title: str, text: str) -> None:
        """Put one file in a release that stays. The old file goes only after the new one has arrived."""
        release = self.request(f"{self.api}/releases/tags/{quote(tag)}", missing_ok=True)
        if release is None:
            release = self.request(self.api + "/releases", "POST", {
                "tag_name": tag, "name": title, "body": f"{text}\n\n{MARK}", "draft": False, "prerelease": True})
        elif MARK not in (release["body"] or ""):
            raise ReleaseError(f"The release {tag} was not made by this script, so it was not changed.")
        waiting, checksum = f"new-{name}", "sha256:" + hashlib.sha256(data).hexdigest()
        assets = f"{self.api}/releases/assets/"
        for item in release["assets"]:
            if item["name"] == waiting:  # left behind by an interrupted run
                self.request(assets + str(item["id"]), "DELETE")
        sent = self.request(f"{self.uploads}/releases/{release['id']}/assets?name={quote(waiting)}", "POST", data,
                            {"Content-Type": "application/octet-stream"})
        for _try in range(5):
            if sent.get("digest"):
                break
            time.sleep(3)
            sent = self.request(assets + str(sent["id"]))
        if (sent["state"], sent["size"], sent.get("digest")) != ("uploaded", len(data), checksum):
            raise ReleaseError(f"GitHub received {name} incorrectly.")
        for item in release["assets"]:
            if item["name"] == name:
                self.request(assets + str(item["id"]), "DELETE")
        self.request(assets + str(sent["id"]), "PATCH", {"name": name})


def main(arguments=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="only check that this version can be published")
    parser.add_argument("--folder", type=Path, help="the finished build: one zip, perhaps its Setup, and SHA256SUMS.txt")
    options = parser.parse_args(arguments)
    try:
        version = source_version(Path(__file__).resolve().parents[2])
        tag = f"v{version}"
        github = GitHub(os.environ.get(TOKEN_NAME, ""))
        if options.check:
            github.check_free(tag)
            print(f"{tag} can be published.")
            return 0
        if options.folder is None:
            parser.error("--folder is required")
        paths, commit = read_build(options.folder, version)
        new = os.environ.get("WHATS_NEW", "").strip()
        notes = (f"## What is new\n\n{new}\n\n" if new else "") + "## Download\n\n" + INTRO.replace(
            "@@SETUP@@", WITH_SETUP if len(paths) > 2 else "")
        # Everything before 1.0.0 is a preview.
        address = github.publish(tag, commit, f"Nexus Studio {version}", notes, paths, version.startswith("0."))
        print(f"Published: {address}")
        return 0
    except ReleaseError as error:
        print(f"Not published. {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
