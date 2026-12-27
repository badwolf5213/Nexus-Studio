# SPDX-License-Identifier: GPL-2.0-or-later
"""Look for a newer Nexus, download it and check it. Built like the updater of the NLG Viewer.

A small signed list (the catalog) says which versions exist. Nexus knows only the public key, so a list
or a download that was changed on the way is refused. Nothing here touches the installed program: a new
version is unpacked next to it, and update_install.py changes the folders after Nexus has closed.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import threading
import zipfile
from dataclasses import dataclass
from http.client import HTTPException
from pathlib import Path, PurePosixPath
from urllib.error import HTTPError
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .graphics_mode import BUILD_INFO_NAME

SOURCES = Path(__file__).with_name("data") / "update-sources.json"
PRODUCT, EXECUTABLE = "nexus-studio", "NexusStudio.exe"
# Everything a finished build holds. An update moves only these; other files in the folder stay where they are.
PACKAGE = (EXECUTABLE, "_internal", "licenses", "START HERE.txt", "Install Nexus Studio.cmd")
# The folder of one update, the note that says it is ours, and the note that it is ready to use.
WORK, NOTE, PREPARED = ".nexus-update-", "nexus-update.json", "prepared.json"
_CATALOG_LIMIT, _ZIP_LIMIT, _FILE_LIMIT = 4 * 1024 ** 2, 4 * 1024 ** 3, 50_000
_TIMEOUT = 20.0
_RESERVED = re.compile(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\.|$)")


class UpdateError(Exception):
    """A reason the update stops, written for the person using Nexus."""


class Cancelled(Exception):
    pass


@dataclass(frozen=True)
class Release:
    version: str
    revision: str  # the commit it was made from
    notes: str
    published: str
    address: str
    size: int
    sha256: str


def version_numbers(version: str) -> tuple[int, ...]:
    """The release, feature and bugfix numbers. A fourth part is only the commit and says nothing about age."""
    found = re.match(r"v?(\d{1,6})\.(\d{1,6})\.(\d{1,6})(?:\.|$)", version)
    if not found:
        raise ValueError(f"Not a Nexus version: {version}")
    return tuple(int(part) for part in found.groups())


def read_sources(path: Path = SOURCES) -> tuple[list[str], list[str]]:
    """Where the catalog is, in the order to try, and the public keys that may sign it."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return [str(item) for item in data["catalogs"]], [str(item) for item in data["public_keys"]]
    except (OSError, ValueError, KeyError, TypeError):
        return [], []


def open_catalog(raw: bytes, keys: list[str]) -> dict:
    """Return the list of versions after checking that it was signed with a key Nexus trusts."""
    try:
        envelope = json.loads(raw)
        payload, signature = envelope["payload"].encode("utf-8"), bytes.fromhex(envelope["signature"])
    except (ValueError, KeyError, TypeError, AttributeError):
        raise UpdateError("The list of versions is damaged.") from None
    for key in keys:
        try:
            Ed25519PublicKey.from_public_bytes(bytes.fromhex(key)).verify(signature, payload)
            break
        except (InvalidSignature, ValueError):
            continue
    else:
        raise UpdateError("The list of versions is not signed by Nexus Studio, so it was not used.")
    try:
        catalog = json.loads(payload)
    except ValueError:
        catalog = None
    if (not isinstance(catalog, dict) or catalog.get("schema") != 1 or catalog.get("product") != PRODUCT
            or not isinstance(catalog.get("releases"), list)):
        raise UpdateError("This Nexus cannot read the list of versions.")
    return catalog


def newest_release(catalog: dict, current: str, source: str, edition: str = "standard",
                   package: str = "zip") -> Release | None:
    """The newest version above ``current``, or None. An older version is never offered.

    ``package`` is "setup" for a Nexus in Program Files. A version without a Setup is not offered there.
    """
    best, best_numbers = None, version_numbers(current)
    for item in catalog["releases"]:
        try:
            numbers = version_numbers(item["tag"])
            if numbers <= best_numbers:
                continue
            files = [file for file in item["artifacts"]
                     if file["os"] == "windows" and file["architecture"] == "x86_64" and file["package_type"] == package]
            # Without its own edition the normal one works too: Nexus repairs a start the graphics card spoils.
            file = next((entry for entry in files if entry.get("edition", "standard") == edition),
                        files[0] if files else None)
            if file is None:
                continue
            address, size, checksum = urljoin(source, file["path"]), file["size"], file["sha256"]
            origin, target = urlsplit(source), urlsplit(address)
            if target.scheme != "https" and target[:2] != origin[:2]:
                continue
            if type(size) is not int or not 0 < size <= _ZIP_LIMIT or not re.fullmatch(r"[0-9a-f]{64}", checksum) \
                    or not re.fullmatch(r"[0-9a-f]{40}", item["source_revision"]):
                continue
            best = Release(".".join(map(str, numbers)), item["source_revision"], str(item.get("notes") or ""),
                           str(item.get("published_at") or ""), address, size, checksum)
            best_numbers = numbers
        except (KeyError, TypeError, ValueError, AttributeError):
            continue  # one entry this version cannot read must not hide the others
    return best


def _open(address: str, headers=None):
    # Nothing about the person or the computer is sent.
    return urlopen(Request(address, headers={"User-Agent": "Nexus-Studio-Updater", **(headers or {})}),
                   timeout=_TIMEOUT)


def check(current: str, sources: list[str], keys: list[str], edition: str = "standard",
          package: str = "zip") -> Release | None:
    """Ask each address in turn until one gives a list that can be trusted."""
    if not sources or not keys:
        raise UpdateError("Updates are not set up in this version of Nexus.")
    problem = None
    for source in sources:
        try:
            with _open(source, {"Cache-Control": "no-cache"}) as response:
                raw = response.read(_CATALOG_LIMIT + 1)
            if len(raw) > _CATALOG_LIMIT:
                raise UpdateError("The list of versions is too large.")
            return newest_release(open_catalog(raw, keys), current, source, edition, package)
        except UpdateError as error:
            problem = error
        except (OSError, HTTPException, ValueError):
            problem = problem or UpdateError("Nexus could not reach the update page. Check your internet connection.")
    raise problem


def download(release: Release, path: Path, progress, cancel: threading.Event) -> None:
    """Save the file. A broken connection continues where it stopped; only the exact file is accepted."""
    received, digest = 0, hashlib.sha256()
    with path.open("xb") as target:
        for attempt in range(4):
            if attempt and cancel.wait(attempt):
                raise Cancelled
            try:
                headers = {"Range": f"bytes={received}-"} if received else {}
                with _open(release.address, headers) as response:
                    if received and (response.status != 206 or not str(
                            response.headers.get("Content-Range")).startswith(f"bytes {received}-")):
                        target.seek(0)
                        target.truncate()
                        received, digest = 0, hashlib.sha256()
                    while chunk := response.read(262144):
                        if cancel.is_set():
                            raise Cancelled
                        received += len(chunk)
                        if received > release.size:
                            break
                        target.write(chunk)
                        digest.update(chunk)
                        progress(received)
            except HTTPError as error:
                if error.code < 500:
                    raise UpdateError("The new version could not be found on the update page.") from None
            except (OSError, HTTPException) as error:
                if getattr(error, "errno", None) == 28:
                    raise UpdateError("There is not enough free space on this drive for the update.") from None
            if received >= release.size:
                break
    if received < release.size:
        raise UpdateError("The download was interrupted. Check your internet connection and try again.")
    if received != release.size or digest.hexdigest() != release.sha256:
        raise UpdateError("The download is damaged, so it was not used. Try again.")


def long_path(path: Path) -> str:
    """Windows otherwise stops at 260 characters, which a build in a deep folder reaches."""
    text = str(Path(path).absolute())
    return text if text.startswith("\\\\") or not re.match(r"[A-Za-z]:", text) else "\\\\?\\" + text


def _parts(name: str) -> tuple[str, ...]:
    parts = PurePosixPath(name).parts
    if (not parts or name.startswith("/") or "\\" in name or any(
            part in ("..", ".") or part != part.rstrip(". ") or re.search(r'[<>:"|?*\x00-\x1f]', part)
            or _RESERVED.match(part) for part in parts)):
        raise UpdateError("The new version holds a file name that is not safe, so it was not used.")
    return parts


def unpack(archive_path: Path, folder: Path, revision: str, progress, cancel: threading.Event) -> None:
    """Unpack the zip without its outer folder, and check that it really is that Nexus."""
    try:
        with zipfile.ZipFile(archive_path) as archive:
            entries = [entry for entry in archive.infolist() if not entry.is_dir()]
            total = sum(entry.file_size for entry in entries)
            names = [_parts(entry.filename) for entry in entries]
            if (not entries or len(entries) > _FILE_LIMIT or total > _ZIP_LIMIT
                    or len({parts[0] for parts in names}) != 1
                    or any(len(parts) < 2 or parts[1] not in PACKAGE for parts in names)
                    or len({"/".join(parts).casefold() for parts in names}) != len(names)):
                raise UpdateError("The new version is not packed the way Nexus expects, so it was not used.")
            folder.mkdir()
            done = 0
            for entry, parts in zip(entries, names):
                if cancel.is_set():
                    raise Cancelled
                target = Path(long_path(folder.joinpath(*parts[1:])))
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(entry) as source, target.open("xb") as output:
                    shutil.copyfileobj(source, output, 1024 * 1024)
                done += entry.file_size
                progress(done / total if total else 1.0)
    except (zipfile.BadZipFile, NotImplementedError, EOFError):
        raise UpdateError("The download is damaged, so it was not used. Try again.") from None
    if not is_package(folder) or build_info(folder).get("source_revision") != revision:
        raise UpdateError("The download is not the version it says it is, so it was not used.")


def is_package(folder: Path) -> bool:
    return (folder / EXECUTABLE).is_file() and (folder / "_internal" / BUILD_INFO_NAME).is_file()


def build_info(folder: Path) -> dict:
    try:
        info = json.loads((folder / "_internal" / BUILD_INFO_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return info if isinstance(info, dict) else {}


def make_work_folder(install: Path) -> Path:
    """The folder of one update, beside the program so that changing over is only a rename."""
    if install.parent == install.parent.parent:
        raise UpdateError("Nexus cannot update itself when its folder is directly on a drive. "
                          "Use Help > Install Nexus Studio first.")
    work = install.parent / (WORK + secrets.token_hex(4))
    try:
        work.mkdir()
        (work / NOTE).write_text(json.dumps({"product": PRODUCT, "install": str(install), "pid": os.getpid()}), encoding="utf-8")
    except OSError:
        raise UpdateError("Nexus is not allowed to change the folder it is in. "
                          "Use Help > Install Nexus Studio first.") from None
    return work


def prepare(release: Release, install: Path, progress, cancel: threading.Event) -> Path:
    """Download and unpack a release beside the program. ``progress`` gets a text and a part from 0 to 1.

    ``run`` holds the copy that makes the change after Nexus closed, ``new`` the one that becomes the program.
    """
    work = make_work_folder(install)
    try:
        if shutil.disk_usage(work).free < release.size * 8:
            raise UpdateError("There is not enough free space on this drive for the update.")
        package = work / "package.zip"
        megabytes = release.size / 1048576
        download(release, package, lambda got: progress(
            f"Downloading {got / 1048576:.0f} of {megabytes:.0f} MB", 0.7 * got / release.size), cancel)
        unpack(package, work / "run", release.revision, lambda part: progress("Unpacking", 0.7 + 0.15 * part), cancel)
        unpack(package, work / "new", release.revision, lambda part: progress("Unpacking", 0.85 + 0.15 * part), cancel)
        package.unlink()
        (work / PREPARED).write_text(json.dumps({"revision": release.revision}), encoding="utf-8")
        return work
    except BaseException as error:
        shutil.rmtree(long_path(work), ignore_errors=True)
        if isinstance(error, OSError):
            raise UpdateError("The new version could not be saved on this drive.") from error
        raise
