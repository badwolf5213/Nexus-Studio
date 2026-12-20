# SPDX-License-Identifier: GPL-2.0-or-later
"""Atomic, bounded automatic recovery snapshots for standalone `.nexus` projects."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile
import uuid
from typing import Mapping

from .scene import Scene
from .scene_project import save_scene_project
from .source_documents import SourceDocument
from .viewport import ViewportLayout


MAX_RECOVERY_STORE_BYTES = 2 * 1024 * 1024 * 1024


@dataclass(frozen=True)
class AutoRecoveryEntry:
    snapshot_path: Path
    source_project_path: str | None
    project_name: str
    created_at: str
    project_id: str | None

    @property
    def display_name(self) -> str:
        local_time = datetime.fromisoformat(self.created_at.replace("Z", "+00:00")).astimezone()
        origin = Path(self.source_project_path).name if self.source_project_path else "Unsaved project"
        return f"{local_time:%Y-%m-%d %H:%M:%S}  |  {origin}  |  {self.project_name}"


class AutoRecoveryStore:
    """Stores checksummed `.nexus` snapshots and retains only the newest entries."""

    def __init__(self, directory: str | os.PathLike[str], *, retention: int = 5):
        self.directory = Path(directory).expanduser().resolve()
        self.retention = self._validate_retention(retention)

    @staticmethod
    def _validate_retention(retention: int) -> int:
        if type(retention) is not int or not 1 <= retention <= 20:
            raise ValueError("Automatic recovery retention must be between 1 and 20 snapshots")
        return retention

    def set_retention(self, retention: int) -> None:
        self.retention = self._validate_retention(retention)
        self.prune()

    def write(
        self,
        *,
        scene_data: Mapping,
        viewport_data: Mapping,
        display_unit: str,
        assets: Mapping[str, bytes],
        media_types: Mapping[str, str],
        source_documents: tuple[SourceDocument, ...] = (),
        project_name: str,
        project_id: str | None = None,
        created_at: str | None = None,
        source_project_path: str | None = None,
    ) -> AutoRecoveryEntry:
        scene = Scene.from_dict(dict(scene_data))
        viewport_layout = ViewportLayout.from_dict(dict(viewport_data))
        now = datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
        safe_name = Path(project_name).stem.strip() or "Untitled"
        snapshot_name = f"autosave-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:12]}"
        snapshot_path = self.directory / f"{snapshot_name}.nexus"
        metadata_path = self.directory / f"{snapshot_name}.json"
        self.directory.mkdir(parents=True, exist_ok=True)
        metadata = {
            "format": "nexus-studio-auto-recovery",
            "version": 1,
            "snapshot": snapshot_path.name,
            "source_project_path": source_project_path,
            "project_name": safe_name,
            "created_at": now,
            "project_id": project_id,
        }
        temporary: str | None = None
        try:
            save_scene_project(
                snapshot_path,
                name=safe_name,
                scene=scene,
                assets=assets,
                media_types=media_types,
                source_documents=source_documents,
                project_id=project_id,
                created_at=created_at,
                viewport_layout=viewport_layout,
                display_unit=display_unit,
            )
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", newline="\n", prefix=f".{snapshot_name}.",
                suffix=".tmp", dir=self.directory, delete=False,
            ) as stream:
                temporary = stream.name
                json.dump(metadata, stream, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, metadata_path)
            temporary = None
            if snapshot_path.stat().st_size > MAX_RECOVERY_STORE_BYTES:
                raise ValueError("snapshot exceeds the 2 GiB automatic recovery storage limit")
        except (OSError, ValueError, TypeError) as exc:
            if temporary is not None:
                try:
                    os.unlink(temporary)
                except OSError:
                    pass
            for partial in (snapshot_path, metadata_path):
                try:
                    partial.unlink(missing_ok=True)
                except OSError:
                    pass
            raise ValueError(f"Automatic recovery snapshot could not be saved: {exc}") from exc
        entry = AutoRecoveryEntry(snapshot_path, source_project_path, safe_name, now, project_id)
        self.prune()
        entries = self.entries()
        total_size = sum(item.snapshot_path.stat().st_size for item in entries)
        for older in reversed(entries):
            if total_size <= MAX_RECOVERY_STORE_BYTES:
                break
            if older.snapshot_path == snapshot_path:
                continue
            size = older.snapshot_path.stat().st_size
            self.remove(older)
            total_size -= size
        if total_size > MAX_RECOVERY_STORE_BYTES:
            self.remove(entry)
            raise ValueError("Automatic recovery store reached its 2 GiB limit; older snapshots were retained")
        return entry

    def entries(self) -> tuple[AutoRecoveryEntry, ...]:
        if not self.directory.is_dir():
            return ()
        result = []
        for metadata_path in self.directory.glob("autosave-*.json"):
            try:
                data = json.loads(metadata_path.read_text(encoding="utf-8"))
                if (not isinstance(data, dict)
                        or data.get("format") not in {"nexus-studio-auto-recovery", "aurora-nexus-auto-recovery"}
                        or data.get("version") != 1):
                    continue
                name = data.get("snapshot")
                if not isinstance(name, str) or Path(name).name != name or not name.startswith("autosave-") or not name.endswith(".nexus"):
                    continue
                snapshot = (self.directory / name).resolve()
                if snapshot.parent != self.directory or not snapshot.is_file():
                    continue
                created_at = data.get("created_at")
                project_name = data.get("project_name")
                if not isinstance(created_at, str) or not isinstance(project_name, str):
                    continue
                datetime.fromisoformat(created_at.replace("Z", "+00:00"))
                source_path = data.get("source_project_path")
                if not isinstance(source_path, str) or not source_path:
                    source_path = None
                project_id = data.get("project_id")
                if not isinstance(project_id, str):
                    project_id = None
                result.append(AutoRecoveryEntry(snapshot, source_path, project_name, created_at, project_id))
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                continue
        return tuple(sorted(result, key=lambda item: item.created_at, reverse=True))

    def remove(self, entry: AutoRecoveryEntry) -> None:
        snapshot = entry.snapshot_path.resolve()
        if snapshot.parent != self.directory or not snapshot.name.startswith("autosave-") or snapshot.suffix != ".nexus":
            raise ValueError("Refusing to remove a recovery file outside the recovery store")
        snapshot.unlink(missing_ok=True)
        snapshot.with_suffix(".json").unlink(missing_ok=True)

    def prune(self) -> None:
        entries = self.entries()
        for entry in entries[self.retention:]:
            self.remove(entry)
