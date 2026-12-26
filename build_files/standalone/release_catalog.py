# SPDX-License-Identifier: GPL-2.0-or-later
"""Put a finished release build into the signed list of versions that Nexus reads for its updates.

    release_catalog.py --new-key FILE             once: make the signing key and print its public half
    release_catalog.py --folder BUILD --site SITE  add a build made with make-portable.ps1 -Release

SITE is a copy of the public update folder: catalog.json and artifacts/<version>/<zip>. Upload the zip
before catalog.json, so that Nexus never hears about a file that is not there yet. The private key comes
from NEXUS_SIGNING_KEY and is never written or printed. Needs the cryptography package.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from github_release import ReleaseError, digest, read_build, source_version  # noqa: E402

from cryptography.exceptions import InvalidSignature  # noqa: E402
from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402

KEY_NAME = "NEXUS_SIGNING_KEY"
ROOT = Path(__file__).resolve().parents[2]


def public_half(key: Ed25519PrivateKey) -> str:
    return key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()


def new_key(path: Path) -> str:
    path = path.resolve()
    if path.is_relative_to(ROOT):
        raise ReleaseError("Keep the private key outside the project folder.")
    key = Ed25519PrivateKey.generate()
    try:
        with path.open("xb") as stream:
            stream.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                           serialization.NoEncryption()))
    except FileExistsError:
        raise ReleaseError(f"{path} already exists and was not changed.") from None
    return public_half(key)


def load_key(text: str) -> Ed25519PrivateKey:
    try:
        key = serialization.load_pem_private_key(text.strip().encode("ascii") + b"\n", None)
    except (ValueError, TypeError):
        key = None
    if not isinstance(key, Ed25519PrivateKey):
        raise ReleaseError(f"The signing key is missing or not usable ({KEY_NAME}).")
    return key


def read_catalog(path: Path, key: Ed25519PrivateKey) -> dict:
    if not path.exists():
        return {"schema": 1, "product": "nexus-studio", "releases": []}
    try:
        envelope = json.loads(path.read_text(encoding="utf-8"))
        key.public_key().verify(bytes.fromhex(envelope["signature"]), envelope["payload"].encode("utf-8"))
        return json.loads(envelope["payload"])
    except (InvalidSignature, ValueError, KeyError, TypeError):
        raise ReleaseError("The existing catalog.json was not signed with this key.") from None


def add_build(folder: Path, site: Path, version: str, notes: str, key: Ed25519PrivateKey) -> dict:
    (package, _sums), commit = read_build(folder, version)
    with zipfile.ZipFile(package) as archive:
        name = next(name for name in archive.namelist() if name.endswith("/nexus-build-info.json"))
        safe = json.loads(archive.read(name)).get("software_graphics") is True
    catalog_path, tag = site / "catalog.json", f"v{version}"
    catalog = read_catalog(catalog_path, key)
    entry = {"os": "windows", "architecture": "x86_64", "package_type": "zip",
             "edition": "safe-graphics" if safe else "standard", "path": f"artifacts/{tag}/{package.name}",
             "size": package.stat().st_size, "sha256": digest(package)}
    release = next((item for item in catalog["releases"] if item["tag"] == tag), None)
    if release is None:
        release = {"tag": tag, "published_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   "source_revision": commit, "notes": notes, "artifacts": []}
        catalog["releases"].append(release)
    if release["source_revision"] != commit or any(
            item["edition"] == entry["edition"] and item != entry for item in release["artifacts"]):
        raise ReleaseError(f"{tag} is already published with other files. Raise the version number first.")
    if entry not in release["artifacts"]:
        release["artifacts"].append(entry)
    target = site / entry["path"]
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(package, target)
    if digest(target) != entry["sha256"]:
        raise ReleaseError("The zip was not copied correctly.")
    payload = json.dumps(catalog, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    waiting = catalog_path.with_suffix(".new")
    waiting.write_text(json.dumps({"payload": payload, "signature": key.sign(payload.encode("utf-8")).hex()},
                                  ensure_ascii=False), encoding="utf-8")
    os.replace(waiting, catalog_path)
    return release


def main(arguments=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--new-key", type=Path)
    parser.add_argument("--folder", type=Path)
    parser.add_argument("--site", type=Path)
    options = parser.parse_args(arguments)
    try:
        if options.new_key:
            print(f"Public key for nexus_studio/data/update-sources.json: {new_key(options.new_key)}")
            return 0
        if not options.folder or not options.site:
            parser.error("--folder and --site are required")
        release = add_build(options.folder, options.site, source_version(ROOT),
                            os.environ.get("WHATS_NEW", "").strip(), load_key(os.environ.get(KEY_NAME, "")))
        print(f"{release['tag']} is in the list of versions.")
        return 0
    except ReleaseError as error:
        print(f"Not added. {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
