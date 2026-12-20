# SPDX-License-Identifier: GPL-2.0-or-later
"""Versioned, Blender-independent `.nexus` project container prototype."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
from typing import Any, Mapping
import uuid
import zipfile


FORMAT_ID = "nexus-studio-project"
LEGACY_FORMAT_IDS = frozenset({"aurora-nexus-project"})
FORMAT_VERSION = 1
MANIFEST_MEMBER = "manifest.json"
SCENE_MEMBER = "scene.json"
MAX_MANIFEST_BYTES = 4 * 1024 * 1024
MAX_SCENE_BYTES = 512 * 1024 * 1024
MAX_ASSET_BYTES = 8 * 1024 * 1024 * 1024
MAX_TOTAL_BYTES = 64 * 1024 * 1024 * 1024
MAX_MEMBERS = 100_002
_ASSET_ID = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class NexusFormatError(ValueError):
    """The project is invalid, incomplete, or outside supported limits."""


@dataclass(frozen=True)
class AssetRecord:
    asset_id: str
    sha256: str
    size: int
    media_type: str
    member: str


@dataclass(frozen=True)
class NexusProject:
    path: Path
    project_id: str
    name: str
    created_at: str
    updated_at: str
    scene: dict[str, Any]
    assets: dict[str, AssetRecord]

    def read_asset(self, asset_id: str, *, max_bytes: int = 512 * 1024 * 1024) -> bytes:
        """Read one embedded asset and verify its declared size and digest."""
        try:
            record = self.assets[asset_id]
        except KeyError as exc:
            raise NexusFormatError(f"Unknown project asset: {asset_id}") from exc
        if record.size > max_bytes:
            raise NexusFormatError(f"Project asset exceeds the read limit: {asset_id}")

        digest = hashlib.sha256()
        chunks: list[bytes] = []
        total = 0
        try:
            with zipfile.ZipFile(self.path, "r") as archive:
                with archive.open(record.member, "r") as stream:
                    while chunk := stream.read(1024 * 1024):
                        total += len(chunk)
                        if total > min(record.size, max_bytes):
                            raise NexusFormatError(f"Project asset is larger than declared: {asset_id}")
                        digest.update(chunk)
                        chunks.append(chunk)
        except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
            raise NexusFormatError(f"Could not read project asset {asset_id}: {exc}") from exc

        if total != record.size or digest.hexdigest() != record.sha256:
            raise NexusFormatError(f"Project asset integrity check failed: {asset_id}")
        return b"".join(chunks)


def _json_bytes(value: Any, label: str, limit: int) -> bytes:
    try:
        encoded = json.dumps(
            value,
            ensure_ascii=False,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise NexusFormatError(f"{label} is not valid finite JSON: {exc}") from exc
    if len(encoded) > limit:
        raise NexusFormatError(f"{label} exceeds the {limit}-byte format limit")
    return encoded


def _parse_json(data: bytes, label: str) -> Any:
    def reject_constant(value: str) -> None:
        raise NexusFormatError(f"Non-finite JSON number in {label}: {value}")

    def reject_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise NexusFormatError(f"Duplicate JSON key in {label}: {key}")
            result[key] = value
        return result

    try:
        return json.loads(
            data.decode("utf-8"),
            parse_constant=reject_constant,
            object_pairs_hook=reject_duplicates,
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise NexusFormatError(f"Invalid UTF-8 JSON in {label}: {exc}") from exc


def _validate_asset_id(asset_id: str) -> None:
    if not isinstance(asset_id, str) or not _ASSET_ID.fullmatch(asset_id):
        raise NexusFormatError("Asset identifiers must be 1-128 safe ASCII characters")


def _validate_archive(archive: zipfile.ZipFile) -> dict[str, zipfile.ZipInfo]:
    infos = archive.infolist()
    if len(infos) > MAX_MEMBERS:
        raise NexusFormatError("Project contains too many archive members")

    members: dict[str, zipfile.ZipInfo] = {}
    casefolded: set[str] = set()
    total_size = 0
    for info in infos:
        name = info.filename
        path = Path(name)
        if (
            not name
            or name.startswith(("/", "\\"))
            or "\\" in name
            or ":" in name
            or any(part in ("", ".", "..") for part in name.split("/"))
            or path.is_absolute()
            or info.is_dir()
        ):
            raise NexusFormatError(f"Unsafe project archive path: {name!r}")
        if name.casefold() in casefolded:
            raise NexusFormatError(f"Duplicate or case-colliding archive path: {name!r}")
        casefolded.add(name.casefold())

        mode = info.external_attr >> 16
        if stat.S_ISLNK(mode):
            raise NexusFormatError(f"Symbolic links are not allowed in projects: {name!r}")
        if info.flag_bits & 0x1:
            raise NexusFormatError("Encrypted project archives are not supported")
        if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise NexusFormatError(f"Unsupported compression method for {name!r}")

        total_size += info.file_size
        if total_size > MAX_TOTAL_BYTES:
            raise NexusFormatError("Project exceeds the total uncompressed size limit")
        members[name] = info
    return members


def save_project(
    path: str | os.PathLike[str],
    *,
    name: str,
    scene: Mapping[str, Any],
    assets: Mapping[str, bytes] | None = None,
    media_types: Mapping[str, str] | None = None,
    project_id: str | None = None,
    created_at: str | None = None,
) -> NexusProject:
    """Atomically write a single-file `.nexus` project.

    Asset IDs are stable scene references supplied by the caller. Asset bytes
    are stored once under their SHA-256 content path and are never extracted
    while opening a project.
    """
    target = Path(path).expanduser()
    if not target.name:
        raise NexusFormatError("A project filename is required")
    target = target.resolve()
    if not isinstance(name, str) or not name.strip() or len(name) > 512:
        raise NexusFormatError("Project name must contain 1-512 characters")
    if not isinstance(scene, Mapping):
        raise NexusFormatError("Scene data must be a JSON object")

    try:
        resolved_id = str(uuid.UUID(project_id)) if project_id else str(uuid.uuid4())
    except (ValueError, TypeError, AttributeError) as exc:
        raise NexusFormatError("Project ID must be a UUID") from exc

    now = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    created = created_at or now
    if not isinstance(created, str):
        raise NexusFormatError("Project creation time must be an ISO-8601 string")
    try:
        parsed_created = datetime.fromisoformat(created.replace("Z", "+00:00"))
    except ValueError as exc:
        raise NexusFormatError("Project creation time must be an ISO-8601 string") from exc
    if parsed_created.tzinfo is None or parsed_created.utcoffset() is None:
        raise NexusFormatError("Project creation time must include a timezone")
    scene_bytes = _json_bytes(dict(scene), "Scene", MAX_SCENE_BYTES)
    supplied_assets = assets or {}
    media_types = media_types or {}
    if len(supplied_assets) > MAX_MEMBERS - 2:
        raise NexusFormatError("Project contains too many assets")

    asset_records: list[dict[str, Any]] = []
    binary_members: dict[str, bytes] = {}
    for asset_id, data in supplied_assets.items():
        _validate_asset_id(asset_id)
        if not isinstance(data, bytes):
            raise NexusFormatError(f"Asset {asset_id!r} must be bytes")
        if len(data) > MAX_ASSET_BYTES:
            raise NexusFormatError(f"Asset {asset_id!r} exceeds the per-asset limit")
        digest = hashlib.sha256(data).hexdigest()
        member = f"assets/{digest}.bin"
        binary_members.setdefault(member, data)
        media_type = media_types.get(asset_id, "application/octet-stream")
        if not isinstance(media_type, str) or not media_type or len(media_type) > 128:
            raise NexusFormatError(f"Invalid media type for asset {asset_id!r}")
        asset_records.append({
            "id": asset_id,
            "sha256": digest,
            "size": len(data),
            "media_type": media_type,
            "member": member,
        })

    manifest = {
        "format": FORMAT_ID,
        "format_version": FORMAT_VERSION,
        "project_id": resolved_id,
        "name": name.strip(),
        "created_at": created,
        "updated_at": now,
        "scene_member": SCENE_MEMBER,
        "scene_size": len(scene_bytes),
        "scene_sha256": hashlib.sha256(scene_bytes).hexdigest(),
        "assets": sorted(asset_records, key=lambda item: item["id"]),
    }
    manifest_bytes = _json_bytes(manifest, "Manifest", MAX_MANIFEST_BYTES)
    total_uncompressed = len(manifest_bytes) + len(scene_bytes) + sum(map(len, binary_members.values()))
    if total_uncompressed > MAX_TOTAL_BYTES:
        raise NexusFormatError("Project exceeds the total uncompressed size limit")

    target.parent.mkdir(parents=True, exist_ok=True)
    temp_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            prefix=f".{target.name}.", suffix=".tmp", dir=target.parent, delete=False
        ) as temp:
            temp_name = temp.name
        with zipfile.ZipFile(
            temp_name, "w", compression=zipfile.ZIP_DEFLATED,
            compresslevel=6, allowZip64=True,
        ) as archive:
            archive.writestr(MANIFEST_MEMBER, manifest_bytes)
            archive.writestr(SCENE_MEMBER, scene_bytes)
            for member, data in sorted(binary_members.items()):
                info = zipfile.ZipInfo(member)
                info.compress_type = zipfile.ZIP_STORED
                archive.writestr(info, data)
        with open(temp_name, "r+b") as completed:
            completed.flush()
            os.fsync(completed.fileno())
        os.replace(temp_name, target)
        temp_name = None
    except (OSError, zipfile.BadZipFile) as exc:
        raise NexusFormatError(f"Could not save project {target}: {exc}") from exc
    finally:
        if temp_name is not None:
            try:
                os.unlink(temp_name)
            except OSError:
                pass

    return load_project(target)


def load_project(path: str | os.PathLike[str]) -> NexusProject:
    """Open and validate project metadata and scene without extracting files."""
    source = Path(path).expanduser().resolve()
    try:
        with zipfile.ZipFile(source, "r") as archive:
            members = _validate_archive(archive)
            manifest_info = members.get(MANIFEST_MEMBER)
            scene_info = members.get(SCENE_MEMBER)
            if manifest_info is None or scene_info is None:
                raise NexusFormatError("Project is missing its manifest or scene")
            if manifest_info.file_size > MAX_MANIFEST_BYTES:
                raise NexusFormatError("Project manifest exceeds the size limit")
            if scene_info.file_size > MAX_SCENE_BYTES:
                raise NexusFormatError("Project scene exceeds the size limit")

            manifest = _parse_json(archive.read(MANIFEST_MEMBER), MANIFEST_MEMBER)
            scene_bytes = archive.read(SCENE_MEMBER)
            scene = _parse_json(scene_bytes, SCENE_MEMBER)
            if not isinstance(manifest, dict) or not isinstance(scene, dict):
                raise NexusFormatError("Project manifest and scene must be JSON objects")
            if manifest.get("format") != FORMAT_ID and manifest.get("format") not in LEGACY_FORMAT_IDS:
                raise NexusFormatError("File is not a Nexus Studio project")
            if manifest.get("format_version") != FORMAT_VERSION:
                raise NexusFormatError(f"Unsupported .nexus format version: {manifest.get('format_version')!r}")
            if manifest.get("scene_member") != SCENE_MEMBER:
                raise NexusFormatError("Project scene member is invalid")
            if manifest.get("scene_size") != len(scene_bytes):
                raise NexusFormatError("Project scene size does not match its manifest")
            scene_digest = manifest.get("scene_sha256")
            if not isinstance(scene_digest, str) or not _SHA256.fullmatch(scene_digest):
                raise NexusFormatError("Project scene SHA-256 is invalid")
            if hashlib.sha256(scene_bytes).hexdigest() != scene_digest:
                raise NexusFormatError("Project scene integrity check failed")

            try:
                project_id = str(uuid.UUID(manifest["project_id"]))
                name = manifest["name"]
                created_at = manifest["created_at"]
                updated_at = manifest["updated_at"]
            except (KeyError, ValueError, TypeError, AttributeError) as exc:
                raise NexusFormatError("Project identity or timestamps are invalid") from exc
            if not isinstance(name, str) or not name or len(name) > 512:
                raise NexusFormatError("Project name is invalid")
            if not isinstance(created_at, str) or not isinstance(updated_at, str):
                raise NexusFormatError("Project timestamps must be strings")

            entries = manifest.get("assets")
            if not isinstance(entries, list) or len(entries) > MAX_MEMBERS - 2:
                raise NexusFormatError("Project asset manifest is invalid")
            assets: dict[str, AssetRecord] = {}
            expected_members = {MANIFEST_MEMBER, SCENE_MEMBER}
            for item in entries:
                if not isinstance(item, dict):
                    raise NexusFormatError("Project asset entry is invalid")
                asset_id, digest, size, media_type, member = (
                    item.get("id"), item.get("sha256"), item.get("size"),
                    item.get("media_type"), item.get("member"),
                )
                _validate_asset_id(asset_id)
                if asset_id in assets:
                    raise NexusFormatError(f"Duplicate project asset ID: {asset_id}")
                if not isinstance(digest, str) or not _SHA256.fullmatch(digest):
                    raise NexusFormatError(f"Invalid SHA-256 for project asset {asset_id}")
                if type(size) is not int or size < 0 or size > MAX_ASSET_BYTES:
                    raise NexusFormatError(f"Invalid size for project asset {asset_id}")
                if not isinstance(media_type, str) or not media_type or len(media_type) > 128:
                    raise NexusFormatError(f"Invalid media type for project asset {asset_id}")
                expected_member = f"assets/{digest}.bin"
                if member != expected_member:
                    raise NexusFormatError(f"Invalid archive member for project asset {asset_id}")
                info = members.get(member)
                if info is None or info.file_size != size:
                    raise NexusFormatError(f"Missing or incorrectly sized project asset {asset_id}")
                expected_members.add(member)
                assets[asset_id] = AssetRecord(asset_id, digest, size, media_type, member)

            if set(members) != expected_members:
                raise NexusFormatError("Project contains unlisted archive data")

            return NexusProject(source, project_id, name, created_at, updated_at, scene, assets)
    except NexusFormatError:
        raise
    except (OSError, zipfile.BadZipFile, RuntimeError, EOFError) as exc:
        raise NexusFormatError(f"Could not open project {source}: {exc}") from exc
