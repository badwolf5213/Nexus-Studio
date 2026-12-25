# SPDX-License-Identifier: GPL-2.0-or-later
"""Background Qt workers for Nyx, Live Mesh, recovery, import and export."""

from __future__ import annotations

import os
import shutil
import tempfile
import threading
from pathlib import Path

try:
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QObject, QRunnable, Qt, Signal, Slot
    from PySide6.QtGui import QImage, QImageReader
except ImportError as exc:  # pragma: no cover - requires optional desktop dependency
    raise RuntimeError(
        "The Nexus standalone desktop needs PySide6. Install the optional UI dependency "
        "from requirements-standalone-ui.txt."
    ) from exc

from .alice_service import AliceService, ChatGPTWorkspaceProvider, redact_error
from .auto_recovery import AutoRecoveryStore
from .collada_export import export_collada
from .fbx_export import export_fbx
from .live_mesh import LiveMeshError, build_snapshot
from .obj_io import export_obj
from .operations import OperationEngine
from .scene import Scene
from .stl_io import export_stl
from .universal_import import import_asset
from .upload_models import export_versions

_MAX_UV_PREVIEW_IMAGE_PIXELS = 16_777_216


class _LiveMeshBuildSignals(QObject):
    completed = Signal(int, object, object)


class _LiveMeshBuildWorker(QRunnable):
    """Build immutable Live Mesh snapshots away from the interactive UI thread."""

    def __init__(self, generation: int, scene_data: dict, selected_ids: list[str],
                 assets: dict[str, bytes], receiver):
        super().__init__()
        self.generation = generation
        self.scene_data = scene_data
        self.selected_ids = selected_ids
        self.assets = assets
        self.cancel_event = threading.Event()
        self.signals = _LiveMeshBuildSignals()
        self.signals.completed.connect(receiver)

    def run(self):
        try:
            scene = Scene.from_dict(self.scene_data)
            decoded_images = _decode_live_mesh_images(scene, self.selected_ids, self.assets,
                                                       self.cancel_event)
            snapshot = build_snapshot(scene, self.selected_ids, cancel_event=self.cancel_event,
                                      decoded_images=decoded_images)
            self.signals.completed.emit(self.generation, snapshot, None)
        except Exception as exc:
            self.signals.completed.emit(self.generation, None, str(exc) or type(exc).__name__)


class _AliceRequestSignals(QObject):
    completed = Signal(object, object, object)


class _AliceRequestWorker(QRunnable):
    """Run the selected provider off the GUI thread; never mutate the scene here."""

    def __init__(self, service: AliceService, prompt: str, cancel_event: threading.Event,
                 api_billing_consent: bool,
                 receiver, engine: OperationEngine, generation: int):
        super().__init__()
        self.service = service
        self.prompt = prompt
        self.cancel_event = cancel_event
        self.api_billing_consent = api_billing_consent
        self.provider_id = service.selected_provider_id
        self.engine = engine
        self.generation = generation
        self.signals = _AliceRequestSignals()
        self.signals.completed.connect(receiver)

    @Slot()
    def run(self):
        try:
            proposal = self.service.send(
                self.prompt, cancel_event=self.cancel_event,
                api_billing_consent=self.api_billing_consent,
            )
            self.signals.completed.emit(self, proposal, None)
        except Exception as exc:
            self.signals.completed.emit(self, None, redact_error(exc))


class _AliceAuthSignals(QObject):
    completed = Signal(str, object, object)


class _AliceAuthWorker(QRunnable):
    """Run browser sign-in and token exchange away from the Qt owner thread."""

    def __init__(self, action: str, provider: ChatGPTWorkspaceProvider,
                 cancel_event: threading.Event, receiver):
        super().__init__()
        self.action = action
        self.provider = provider
        self.cancel_event = cancel_event
        self.signals = _AliceAuthSignals()
        self.signals.completed.connect(receiver)

    @Slot()
    def run(self):
        try:
            if self.action == "signin":
                result = self.provider.sign_in(self.cancel_event)
            elif self.action == "add_account":
                result = self.provider.sign_in_new_account(self.cancel_event)
            elif self.action == "signout":
                result = self.provider.sign_out()
            else:
                raise ValueError("Unknown Nyx account action.")
            self.signals.completed.emit(self.action, result, None)
        except Exception as exc:
            self.signals.completed.emit(self.action, None, redact_error(exc))


class _AutoRecoverySignals(QObject):
    completed = Signal(object, object)


class _AutoRecoveryWorker(QRunnable):
    """Write a detached scene snapshot away from the interactive UI thread."""

    def __init__(self, store: AutoRecoveryStore, payload: dict, receiver):
        super().__init__()
        self.store = store
        self.payload = payload
        self.signals = _AutoRecoverySignals()
        self.signals.completed.connect(receiver)

    @Slot()
    def run(self):
        try:
            entry = self.store.write(**self.payload)
            self.signals.completed.emit(entry, None)
        except Exception as exc:
            self.signals.completed.emit(None, str(exc) or type(exc).__name__)


class _ImportSignals(QObject):
    completed = Signal(object, object, bool)
    progress = Signal(object, int, int, str)


class _ImportWorker(QRunnable):
    """Parse an asset into an isolated scene; the live scene is never touched here."""

    def __init__(self, path: str, max_asset_bytes: int, receiver):
        super().__init__()
        self.path = path
        self.max_asset_bytes = max_asset_bytes
        self.cancel_event = threading.Event()
        self.signals = _ImportSignals()
        self.signals.completed.connect(receiver)
        owner = getattr(receiver, "__self__", None)
        if owner is not None and hasattr(owner, "_import_model_progress"):
            self.signals.progress.connect(owner._import_model_progress)

    @Slot()
    def run(self):
        staged = Scene()
        try:
            result = import_asset(
                self.path, staged, max_asset_bytes=self.max_asset_bytes,
                cancel_event=self.cancel_event,
                progress=lambda done, total, phase: self.signals.progress.emit(self, done, total, phase),
            )
            if self.cancel_event.is_set():
                self.signals.completed.emit(None, None, True)
            else:
                self.signals.completed.emit(staged, result, False)
        except Exception as exc:
            self.signals.completed.emit(None, str(exc) or type(exc).__name__, self.cancel_event.is_set())


class _ExportSignals(QObject):
    completed = Signal(object, object, bool)
    progress = Signal(object, int, int, str)


class _ExportCancelled(Exception):
    """Internal signal used to roll back a cancelled multi-file publication."""


class _ExportWorker(QRunnable):
    """Serialize an immutable scene snapshot and publish a complete output set."""

    def __init__(self, extension: str, target: str, scene: Scene, object_ids: tuple[str, ...],
                 assets: dict[str, bytes], media_types: dict[str, str], receiver,
                 target_profile: str = "sl_classic"):
        super().__init__()
        self.extension = extension
        self.target = Path(target).expanduser().resolve()
        self.scene = scene
        self.object_ids = object_ids
        self.assets = assets
        self.media_types = media_types
        self.target_profile = target_profile
        self.with_versions = False  # also write the LOD and physics files
        self.fbx_options = {}  # embed, animation, triangulate and up_axis, see fbx_options.py
        self.cancel_event = threading.Event()
        self.signals = _ExportSignals()
        self.signals.completed.connect(receiver)
        owner = getattr(receiver, "__self__", None)
        if owner is not None and hasattr(owner, "_export_model_progress"):
            self.signals.progress.connect(owner._export_model_progress)

    @staticmethod
    def _publish(staging: Path, target: Path, cancel_event: threading.Event | None = None) -> None:
        outputs = sorted((item for item in staging.iterdir() if item.is_file()), key=lambda item: item.name)
        if not outputs or not (staging / target.name).is_file():
            raise OSError("Exporter did not produce the requested output file")
        backup_dir = Path(tempfile.mkdtemp(prefix=".nexus-export-backup-", dir=target.parent))
        installed: list[Path] = []
        backups: list[tuple[Path, Path]] = []
        try:
            for source in outputs:
                if cancel_event is not None and cancel_event.is_set():
                    raise _ExportCancelled()
                destination = target.parent / source.name
                if destination.exists():
                    backup = backup_dir / source.name
                    os.replace(destination, backup)
                    backups.append((backup, destination))
                os.replace(source, destination)
                installed.append(destination)
            if cancel_event is not None and cancel_event.is_set():
                raise _ExportCancelled()
        except (OSError, _ExportCancelled) as original:
            rollback_errors = []
            for destination in reversed(installed):
                try:
                    destination.unlink(missing_ok=True)
                except OSError as exc:
                    rollback_errors.append(str(exc))
            for backup, destination in reversed(backups):
                try:
                    os.replace(backup, destination)
                except OSError as exc:
                    rollback_errors.append(str(exc))
            if rollback_errors:
                raise OSError(
                    f"Export publication failed ({original}); rollback was incomplete. "
                    f"Previous output files are retained in {backup_dir}: {'; '.join(rollback_errors)}"
                ) from original
            shutil.rmtree(backup_dir, ignore_errors=True)
            if isinstance(original, _ExportCancelled):
                raise
            raise
        else:
            shutil.rmtree(backup_dir, ignore_errors=True)

    @Slot()
    def run(self):
        try:
            self.target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=".nexus-export-", dir=self.target.parent) as directory:
                staging = Path(directory)
                staged_target = staging / self.target.name
                if self.extension == "dae":
                    export_collada(
                        staged_target, self.scene, self.object_ids,
                        assets=self.assets, media_types=self.media_types,
                        target_profile=self.target_profile,
                        cancel_event=self.cancel_event,
                        progress=lambda done, total, phase: self.signals.progress.emit(self, done, total, phase),
                    )
                    if self.with_versions:
                        export_versions(
                            staged_target, self.scene, self.object_ids, target_profile=self.target_profile,
                            cancel_event=self.cancel_event,
                            progress=lambda done, total, phase: self.signals.progress.emit(self, done, total, phase),
                        )
                elif self.extension == "fbx":
                    export_fbx(
                        staged_target, self.scene, self.object_ids, assets=self.assets,
                        media_types=self.media_types, cancel_event=self.cancel_event,
                        progress=lambda done, total, phase: self.signals.progress.emit(self, done, total, phase),
                        **self.fbx_options,
                    )
                else:
                    exporter = {"obj": export_obj, "stl": export_stl}[self.extension]
                    exporter(
                        staged_target, self.scene, self.object_ids,
                        **({"assets": self.assets, "media_types": self.media_types} if self.extension == "obj" else {}),
                        cancel_event=self.cancel_event,
                        progress=lambda done, total, phase: self.signals.progress.emit(self, done, total, phase),
                    )
                if self.cancel_event.is_set():
                    self.signals.completed.emit(None, None, True)
                    return
                self._publish(staging, self.target, self.cancel_event)
            self.signals.completed.emit(str(self.target), None, False)
        except Exception as exc:
            self.signals.completed.emit(None, str(exc) or type(exc).__name__, self.cancel_event.is_set())


def _decode_live_mesh_images(scene: Scene, selected_ids: list[str], assets: dict[str, bytes], cancel_event):
    """Decode embedded diffuse images off the UI thread within Viewer limits."""
    material_ids = set()
    for object_id in selected_ids or scene.selected_object_ids or ([scene.active_object_id] if scene.active_object_id else []):
        obj = scene.objects.get(object_id)
        if obj is None:
            continue
        if obj.material_id:
            material_ids.add(obj.material_id)
        material_ids.update(item for item in obj.mesh.face_material_ids if item)
    texture_ids = []
    for material_id in sorted(material_ids):
        material = scene.materials.get(material_id)
        asset_id = material.texture_maps.get("diffuse") if material else None
        if asset_id and asset_id not in texture_ids:
            texture_ids.append(asset_id)
    decoded = {}
    raw_bytes = 0
    for asset_id in texture_ids:
        if cancel_event.is_set():
            raise LiveMeshError("Live Mesh snapshot cancelled")
        payload = assets.get(asset_id)
        if not isinstance(payload, bytes) or not payload:
            raise LiveMeshError(f"Diffuse image {asset_id!r} is missing from the project asset store")
        buffer = QBuffer()
        buffer.setData(QByteArray(payload))
        if not buffer.open(QIODevice.OpenModeFlag.ReadOnly):
            raise LiveMeshError(f"Diffuse image {asset_id!r} could not be opened")
        reader = QImageReader(buffer)
        reader.setDecideFormatFromContent(True)
        dimensions = reader.size()
        if not dimensions.isValid() or dimensions.width() < 1 or dimensions.height() < 1:
            raise LiveMeshError(f"Diffuse image {asset_id!r} has invalid dimensions")
        if dimensions.width() * dimensions.height() > _MAX_UV_PREVIEW_IMAGE_PIXELS:
            raise LiveMeshError(f"Diffuse image {asset_id!r} exceeds the 16-megapixel Live Mesh decode limit")
        image = reader.read()
        buffer.close()
        if image.isNull():
            detail = reader.errorString() or "unsupported image format"
            raise LiveMeshError(f"Diffuse image {asset_id!r} could not be decoded: {detail}")
        if max(image.width(), image.height()) > 1024:
            image = image.scaled(1024, 1024, Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
        image = image.convertToFormat(QImage.Format.Format_RGBA8888).mirrored(False, True)
        width, height = image.width(), image.height()
        rgba = bytes(image.constBits())[:image.sizeInBytes()]
        raw_bytes += len(rgba)
        if raw_bytes > 16 * 1024 * 1024:
            raise LiveMeshError("Live Mesh diffuse images exceed the Viewer limit of 16 MiB decoded RGBA")
        decoded[asset_id] = (width, height, rgba)
    if len(decoded) > 16:
        raise LiveMeshError("Live Mesh supports at most 16 diffuse images per update")
    return decoded
