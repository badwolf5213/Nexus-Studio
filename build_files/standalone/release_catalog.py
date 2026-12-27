# SPDX-License-Identifier: GPL-2.0-or-later
"""Publish a finished release build on GitHub, and tell every Nexus about it with a signed list of versions.

    release_catalog.py --new-key FILE   once: make the signing key and print its public half
    release_catalog.py --check          before the build: both keys work and this version is still free
    release_catalog.py --folder BUILD   publish a build made with make-portable.ps1 -Release

The list is one small file, catalog.json, in a GitHub release of its own with the tag "updates". GitHub's
"latest release" address cannot be used, because it leaves out previews. The list is signed before anything
is published and sent after the zip, so Nexus never hears about a file that is not there. The private key
comes from NEXUS_SIGNING_KEY and is never printed. Needs the cryptography package.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import github_release  # noqa: E402
from github_release import REPOSITORY, ReleaseError, digest, read_build, source_version  # noqa: E402

from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402

KEY_NAME = "NEXUS_SIGNING_KEY"
ROOT = Path(__file__).resolve().parents[2]
SOURCES = ROOT / "nexus_studio" / "data" / "update-sources.json"
DOWNLOADS = f"https://github.com/{REPOSITORY}/releases/download"
LIST_TAG, LIST_NAME = "updates", "catalog.json"
LIST_ADDRESS = f"{DOWNLOADS}/{LIST_TAG}/{LIST_NAME}"
LIST_TITLE = "Update list (nothing to download here)"
LIST_TEXT = ("Nexus Studio reads this small file to find out whether there is a newer version. "
             "To download Nexus, choose the newest version in the list of releases instead.")


def public_half(key: Ed25519PrivateKey) -> str:
    return key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()


def new_key(path: Path) -> str:
    path = path.resolve()
    if path.is_relative_to(ROOT):
        raise ReleaseError("Keep the private key outside the project folder.")
    key = Ed25519PrivateKey.generate()
    try:
        with path.open("x", encoding="ascii") as stream:
            stream.write(key.private_bytes_raw().hex())  # one line, because Jenkins keeps a secret text on one line
    except FileExistsError:
        raise ReleaseError(f"{path} already exists and was not changed.") from None
    return public_half(key)


def load_key(text: str) -> Ed25519PrivateKey:
    if not re.fullmatch(r"[0-9a-f]{64}", text.strip()):
        raise ReleaseError(f"The signing key is missing or not usable ({KEY_NAME}).")
    return Ed25519PrivateKey.from_private_bytes(bytes.fromhex(text.strip()))


def check_trusted(key: Ed25519PrivateKey, sources: Path) -> None:
    """A release that Nexus would not believe, or that could never update itself, stops here."""
    known = json.loads(sources.read_text(encoding="utf-8"))
    if public_half(key) not in known["public_keys"]:
        raise ReleaseError("The signing key in Jenkins does not belong to the public key in update-sources.json.")
    if LIST_ADDRESS not in known["catalogs"]:
        raise ReleaseError("The address of the list of versions is missing in update-sources.json.")


def signed_list(package: Path, version: str, commit: str, notes: str, key: Ed25519PrivateKey,
                setup: Path | None = None) -> bytes:
    """The list names only the newest version, because Nexus never offers another one."""
    with zipfile.ZipFile(package) as archive:
        name = next(name for name in archive.namelist() if name.endswith("/nexus-build-info.json"))
        safe = json.loads(archive.read(name)).get("software_graphics") is True
    tag = f"v{version}"
    payload = json.dumps({"schema": 1, "product": "nexus-studio", "releases": [{
        "tag": tag, "published_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source_revision": commit, "notes": notes, "artifacts": [{
            "os": "windows", "architecture": "x86_64", "package_type": kind,
            "edition": "safe-graphics" if safe else "standard", "path": f"{DOWNLOADS}/{tag}/{file.name}",
            "size": file.stat().st_size, "sha256": digest(file)}
            for kind, file in (("zip", package), ("setup", setup)) if file is not None]}]},
        sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return json.dumps({"payload": payload, "signature": key.sign(payload.encode("utf-8")).hex()},
                      ensure_ascii=False).encode("utf-8")


def main(arguments=None, sources: Path = SOURCES) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--new-key", type=Path)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--folder", type=Path)
    options = parser.parse_args(arguments)
    try:
        if options.new_key:
            print(f"Public key for nexus_studio/data/update-sources.json: {new_key(options.new_key)}")
            return 0
        if not options.check and not options.folder:
            parser.error("--new-key, --check or --folder is required")
        key = load_key(os.environ.get(KEY_NAME, ""))
        check_trusted(key, sources)
        if options.check:
            return github_release.main(["--check"])
        version = source_version(ROOT)
        (package, *setup, _sums), commit = read_build(options.folder, version)
        data = signed_list(package, version, commit, os.environ.get("WHATS_NEW", "").strip(), key,
                           setup[0] if setup else None)
        code = github_release.main(["--folder", str(options.folder)])
        if code:
            return code
        try:
            github = github_release.GitHub(os.environ.get(github_release.TOKEN_NAME, ""))
            github.replace_file(LIST_TAG, LIST_NAME, data, LIST_TITLE, LIST_TEXT)
        except ReleaseError as error:
            raise ReleaseError(f"The release itself is on GitHub, but Nexus will not offer it as an update. {error} "
                               "Raise the version number and publish again.") from None
        print(f"Every Nexus that looks for updates now finds {version}.")
        return 0
    except ReleaseError as error:
        print(f"Not finished. {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
