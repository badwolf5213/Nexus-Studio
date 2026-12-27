# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded scene operations with validation, undo, and recovery checkpoints."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import wraps
import gc
import hashlib
import json
import os
from pathlib import Path
import tempfile
import threading
from typing import Any, Callable, Iterable, Mapping
import uuid
import zlib

from .preserve_uvs import preserved
from .scene import Material, MeshData, Scene, SceneError
from .spline_extrude import DEFAULTS as ALONG_SETTINGS, extrude_in_scene
from .rigging import Skeleton
from . import arrays, clipboard, creases, cuts, deforms, doors_windows, edit_levels, ffd, groups, joining, layers, lights, line_corners, line_cuts, line_models, line_welds, lofts, loops, main_prim, mesh_check, mirrors, poly_tools, railings, reference_pictures, roofs, slicing, splines, sweeps, symmetry, upload_models, uv_layouts, uvw_map, walls
from .viewport_render import object_world_matrix, rotate_object_world, scene_bounds, translate_object_world


MAX_BATCH_OPERATIONS = 256
MAX_HISTORY = 80
MAX_CHECKPOINTS = 256
MAX_CHECKPOINT_FILE_BYTES = 512 * 1024 * 1024


class OperationError(ValueError):
    """A registered operation was invalid, unsafe, or could not complete."""


@dataclass(frozen=True)
class OperationResult:
    operation_id: str
    generation: int
    created_object_ids: tuple[str, ...]
    geometry: Mapping[str, int]
    details: Mapping[str, Any]


@dataclass(frozen=True)
class OperationRequest:
    operation_id: str
    parameters: Mapping[str, Any]


@dataclass(frozen=True)
class Checkpoint:
    checkpoint_id: str
    name: str
    created_at: str
    protected: bool
    scene: Mapping[str, Any]
    sha256: str


@dataclass(frozen=True)
class _OperationSpec:
    required: frozenset[str]
    optional: frozenset[str]
    targets: tuple[str, ...]
    handler: Callable[[Scene, Mapping[str, Any]], tuple[tuple[str, ...], Mapping[str, Any]]]


def _canonical_json(value: Any) -> bytes:
    try:
        return json.dumps(
            value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise OperationError(f"Operation data is not finite JSON: {exc}") from exc


def _reject_nonfinite(value: str) -> None:
    raise OperationError(f"Invalid non-finite value in checkpoint: {value}")


# Object data that can be large. Undo stores each of these separately and shares
# it between steps, so moving an avatar does not store all of its geometry again.
_HISTORY_PARTS = ("mesh", "skin_binding", "unresolved_skin", "collada_skin_controller")


@dataclass(frozen=True)
class _HistoryState:
    """One compressed scene snapshot; unchanged parts are the same bytes in every step."""

    header: bytes
    parts: Mapping[tuple[str, str], bytes]


@contextmanager
def _collector_paused():
    """Snapshots allocate millions of small lists; scanning them for cycles only costs time."""
    if not gc.isenabled():
        yield
        return
    gc.disable()
    try:
        yield
    finally:
        gc.enable()


def _without_collector(method):
    @wraps(method)
    def run(*args, **kwargs):
        with _collector_paused():
            return method(*args, **kwargs)
    return run


def _pack_history_state(state: Mapping[str, Any], known: dict | None = None) -> _HistoryState:
    """Store a lossless scene snapshot using fast compression.

    ``known`` maps a part to its last (value, bytes) pair. An equal part reuses those bytes.
    """
    known = {} if known is None else known
    parts, objects = {}, []
    for item in state["objects"]:
        objects.append({key: value for key, value in item.items() if key not in _HISTORY_PARTS})
        for name in _HISTORY_PARTS:
            if name not in item:
                continue
            key, value = (item["id"], name), item[name]
            earlier = known.get(key)
            packed = (earlier[1] if earlier is not None and earlier[0] == value
                      else zlib.compress(_canonical_json(value), level=1))
            known[key] = (value, packed)
            parts[key] = packed
    for key in known.keys() - parts.keys():
        del known[key]
    header = zlib.compress(_canonical_json({**state, "objects": objects}), level=1)
    return _HistoryState(header, parts)


def _unpack_history_json(payload: bytes) -> Any:
    try:
        return json.loads(zlib.decompress(payload), parse_constant=_reject_nonfinite)
    except (zlib.error, UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError) as exc:
        raise OperationError(f"Undo history snapshot is invalid: {exc}") from exc


def _unpack_history_data(packed: _HistoryState, reuse: Callable | None = None) -> dict[str, Any]:
    """Rebuild a snapshot. ``reuse(key, bytes)`` may supply a part without decompressing it."""
    state = _unpack_history_json(packed.header)
    if not isinstance(state, dict) or not isinstance(state.get("objects"), list):
        raise OperationError("Undo history snapshot is invalid: snapshot root must be an object")
    objects = {item["id"]: item for item in state["objects"]}
    for key, payload in packed.parts.items():
        value = reuse(key, payload) if reuse is not None else None
        objects[key[0]][key[1]] = value if value is not None else _unpack_history_json(payload)
    return state


class RecoveryManager:
    """Keeps named immutable scene snapshots and can write one atomically."""

    def __init__(self, *, max_checkpoints: int = MAX_CHECKPOINTS):
        if type(max_checkpoints) is not int or max_checkpoints < 1:
            raise ValueError("max_checkpoints must be a positive integer")
        self.max_checkpoints = max_checkpoints
        self._checkpoints: dict[str, Checkpoint] = {}

    @property
    def checkpoints(self) -> tuple[Checkpoint, ...]:
        return tuple(sorted(self._checkpoints.values(), key=lambda item: item.created_at))

    def create(self, scene: Scene, name: str, *, protected: bool = False) -> Checkpoint:
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 256:
            raise OperationError("Checkpoint name must contain 1-256 characters")
        if type(protected) is not bool:
            raise OperationError("Checkpoint protection flag must be boolean")
        if len(self._checkpoints) >= self.max_checkpoints:
            raise OperationError("Checkpoint limit reached; remove an unprotected checkpoint first")
        snapshot = scene.to_dict()
        created = datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
        checkpoint = Checkpoint(
            checkpoint_id=str(uuid.uuid4()),
            name=name.strip(),
            created_at=created,
            protected=protected,
            scene=snapshot,
            sha256=hashlib.sha256(_canonical_json(snapshot)).hexdigest(),
        )
        self._checkpoints[checkpoint.checkpoint_id] = checkpoint
        return checkpoint

    def get(self, checkpoint_id: str) -> Checkpoint:
        try:
            return self._checkpoints[checkpoint_id]
        except KeyError as exc:
            raise OperationError(f"Unknown recovery checkpoint: {checkpoint_id}") from exc

    def restore(self, scene: Scene, checkpoint_id: str) -> None:
        checkpoint = self.get(checkpoint_id)
        digest = hashlib.sha256(_canonical_json(checkpoint.scene)).hexdigest()
        if digest != checkpoint.sha256:
            raise OperationError("Recovery checkpoint integrity check failed")
        try:
            restored = Scene.from_dict(checkpoint.scene)
        except (SceneError, TypeError, RecursionError) as exc:
            raise OperationError(f"Recovery checkpoint scene is invalid: {exc}") from exc
        _replace_scene(scene, restored)

    def delete(self, checkpoint_id: str) -> None:
        checkpoint = self.get(checkpoint_id)
        if checkpoint.protected:
            raise OperationError("Protected milestone checkpoints cannot be deleted")
        del self._checkpoints[checkpoint_id]

    def write(self, checkpoint_id: str, path: str | os.PathLike[str]) -> Path:
        """Persist an explicitly selected checkpoint as one checksummed JSON file."""
        checkpoint = self.get(checkpoint_id)
        envelope = {
            "format": "nexus-studio-recovery",
            "version": 1,
            "checkpoint": {
                "id": checkpoint.checkpoint_id,
                "name": checkpoint.name,
                "created_at": checkpoint.created_at,
                "protected": checkpoint.protected,
                "scene": checkpoint.scene,
                "sha256": checkpoint.sha256,
            },
        }
        payload = _canonical_json(envelope)
        target = Path(path).expanduser().resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary: str | None = None
        try:
            with tempfile.NamedTemporaryFile(prefix=f".{target.name}.", suffix=".tmp", dir=target.parent, delete=False) as stream:
                temporary = stream.name
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, target)
            temporary = None
        except OSError as exc:
            raise OperationError(f"Could not write recovery checkpoint: {exc}") from exc
        finally:
            if temporary is not None:
                try:
                    os.unlink(temporary)
                except OSError:
                    pass
        return target

    def load_file(self, path: str | os.PathLike[str]) -> Checkpoint:
        """Load and verify a checkpoint previously written by this manager."""
        if len(self._checkpoints) >= self.max_checkpoints:
            raise OperationError("Checkpoint limit reached; remove an unprotected checkpoint first")
        source = Path(path).expanduser()
        try:
            with source.open("rb") as stream:
                raw = stream.read(MAX_CHECKPOINT_FILE_BYTES + 1)
        except OSError as exc:
            raise OperationError(f"Could not read recovery checkpoint: {exc}") from exc
        if len(raw) > MAX_CHECKPOINT_FILE_BYTES:
            raise OperationError("Recovery checkpoint exceeds the file size limit")

        def reject_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
            result: dict[str, Any] = {}
            for key, value in pairs:
                if key in result:
                    raise OperationError(f"Duplicate recovery JSON key: {key}")
                result[key] = value
            return result

        try:
            envelope = json.loads(
                raw.decode("utf-8"),
                parse_constant=_reject_nonfinite,
                object_pairs_hook=reject_duplicates,
            )
        except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
            raise OperationError(f"Recovery checkpoint is not valid UTF-8 JSON: {exc}") from exc
        if (
            not isinstance(envelope, dict)
            or envelope.get("format") not in {"nexus-studio-recovery", "aurora-nexus-recovery"}
            or type(envelope.get("version")) is not int
            or envelope.get("version") != 1
        ):
            raise OperationError("Unsupported recovery checkpoint format")
        data = envelope.get("checkpoint")
        if not isinstance(data, dict):
            raise OperationError("Recovery checkpoint record is invalid")
        checkpoint_id = data.get("id")
        try:
            checkpoint_id = str(uuid.UUID(checkpoint_id))
        except (ValueError, TypeError, AttributeError) as exc:
            raise OperationError("Recovery checkpoint ID is invalid") from exc
        name, created_at, protected, snapshot, digest = (
            data.get("name"), data.get("created_at"), data.get("protected"), data.get("scene"), data.get("sha256")
        )
        if not isinstance(name, str) or not name.strip() or len(name) > 256:
            raise OperationError("Recovery checkpoint name is invalid")
        if not isinstance(created_at, str) or not isinstance(protected, bool) or not isinstance(snapshot, dict):
            raise OperationError("Recovery checkpoint metadata is invalid")
        try:
            timestamp = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        except ValueError as exc:
            raise OperationError("Recovery checkpoint timestamp is invalid") from exc
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise OperationError("Recovery checkpoint timestamp must include a timezone")
        if not isinstance(digest, str) or len(digest) != 64:
            raise OperationError("Recovery checkpoint SHA-256 is invalid")
        actual_digest = hashlib.sha256(_canonical_json(snapshot)).hexdigest()
        if actual_digest != digest:
            raise OperationError("Recovery checkpoint integrity check failed")
        try:
            Scene.from_dict(snapshot)
        except (SceneError, TypeError, RecursionError) as exc:
            raise OperationError(f"Recovery checkpoint scene is invalid: {exc}") from exc
        if checkpoint_id in self._checkpoints:
            raise OperationError(f"Recovery checkpoint is already loaded: {checkpoint_id}")
        checkpoint = Checkpoint(checkpoint_id, name.strip(), created_at, protected, snapshot, digest)
        self._checkpoints[checkpoint_id] = checkpoint
        return checkpoint


def _replace_scene(target: Scene, source: Scene) -> None:
    """Restore state in place so views holding the Scene keep a stable handle."""
    target.objects = source.objects
    target.materials = source.materials
    target.skeletons = source.skeletons
    target.animation_clips = source.animation_clips
    target.active_animation_clip_id = source.active_animation_clip_id
    target.animation_frame = source.animation_frame
    target.protected_components = source.protected_components
    target.active_object_id = source.active_object_id
    target.selected_object_ids = source.selected_object_ids
    target.selection_mode = source.selection_mode
    target.component_object_id = source.component_object_id
    target.selected_vertex_indices = source.selected_vertex_indices
    target.selected_edges = source.selected_edges
    target.selected_face_indices = source.selected_face_indices
    target.selection_sets = source.selection_sets
    target.units = source.units
    target.reference_pictures = source.reference_pictures
    target.layers = source.layers
    target.active_layer_id = source.active_layer_id
    target.background_light = source.background_light
    target.isolated = source.isolated


def _history_guard_state(state: Mapping[str, Any]) -> dict[str, Any]:
    """Return scene content without viewport selection, which is UI context.

    Selecting another object or component after an edit must not invalidate the
    edit's undo record. Geometry, materials, hierarchy, protection and named
    selection sets remain covered by the guard.
    """
    state = dict(state)
    state.pop("selection", None)
    state.pop("active_object_id", None)
    state.pop("active_layer_id", None)
    return state


def _same_history_content(first: Mapping[str, Any], second: Mapping[str, Any]) -> bool:
    first, second = _history_guard_state(first), _history_guard_state(second)
    # Stored data went through JSON, which turns tuples into lists and keys into text.
    return first == second or json.loads(_canonical_json(first)) == json.loads(_canonical_json(second))


def _preserve_compatible_selection(target: Scene, current: Scene) -> None:
    """Keep the user's current selection across undo/redo when it still fits."""
    original = (
        target.active_object_id,
        target.selected_object_ids,
        target.selection_mode,
        target.component_object_id,
        target.selected_vertex_indices,
        target.selected_edges,
        target.selected_face_indices,
    )
    target.active_object_id = current.active_object_id
    target.selected_object_ids = list(current.selected_object_ids)
    target.selection_mode = current.selection_mode
    target.component_object_id = current.component_object_id
    target.selected_vertex_indices = list(current.selected_vertex_indices)
    target.selected_edges = list(current.selected_edges)
    target.selected_face_indices = list(current.selected_face_indices)
    try:
        target.validate()
    except SceneError:
        (
            target.active_object_id,
            target.selected_object_ids,
            target.selection_mode,
            target.component_object_id,
            target.selected_vertex_indices,
            target.selected_edges,
            target.selected_face_indices,
        ) = original
    if target.selection_mode == "object":  # a group that is back is selected as a whole
        target.selected_object_ids = groups.selection_targets(target, target.selected_object_ids)
        target.active_object_id = groups.selection_target(target, target.active_object_id)


def _keep_present_view(target: Scene, current: Scene) -> None:
    """What undo leaves alone: the layer for new objects. Frozen objects still cannot be selected."""
    target.active_layer_id = current.active_layer_id if current.active_layer_id in target.layers else None
    layers.drop_frozen_selection(target)


def _protected_fingerprint(scene: Scene) -> dict[str, tuple[str, bytes]]:
    """Capture protected data so even a faulty registered handler cannot alter it."""
    result: dict[str, tuple[str, bytes]] = {}
    for component_id, label in scene.protected_components.items():
        if component_id in scene.objects:
            value = scene.objects[component_id].to_dict()
        elif component_id in scene.materials:
            value = scene.materials[component_id].to_dict()
        elif component_id in scene.skeletons:
            value = scene.skeletons[component_id].to_dict()
        else:
            value = None
        result[component_id] = (label, _canonical_json(value))
    return result


class OperationEngine:
    """Executes only explicitly registered operations against one Nexus scene."""

    def __init__(
        self,
        scene: Scene,
        *,
        recovery: RecoveryManager | None = None,
        history_limit: int = MAX_HISTORY,
    ):
        if type(history_limit) is not int or history_limit < 1:
            raise ValueError("history_limit must be a positive integer")
        scene.validate()
        self.scene = scene
        self.recovery = recovery or RecoveryManager()
        self.history_limit = history_limit
        self.generation = 0
        self._owner_thread_id = threading.get_ident()
        self._undo: list[tuple[str, _HistoryState, _HistoryState]] = []
        self._redo: list[tuple[str, _HistoryState, _HistoryState]] = []
        # The newest value and stored bytes of every large part, to recognize what did not change.
        self._known_parts: dict[tuple[str, str], tuple[Any, bytes]] = {}
        self._specs: dict[str, _OperationSpec] = {}
        self._register_builtins()

    @property
    def operation_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._specs))

    @property
    def protected_components(self) -> dict[str, str]:
        return self.scene.protected_components

    @property
    def undo_storage_bytes(self) -> int:
        """Approximate in-memory payload bytes retained by undo and redo history."""
        states = [state for _, before, after in (*self._undo, *self._redo) for state in (before, after)]
        shared = {id(part): len(part) for state in states for part in state.parts.values()}
        return sum(len(state.header) for state in states) + sum(shared.values())

    def protect(self, component_id: str, label: str | None = None) -> None:
        self._require_owner_thread()
        if component_id in self.scene.objects:
            default = self.scene.objects[component_id].name
        elif component_id in self.scene.materials:
            default = self.scene.materials[component_id].name
        elif component_id in self.scene.skeletons:
            default = self.scene.skeletons[component_id].name
        else:
            raise OperationError(f"Cannot protect unknown component: {component_id}")
        if label is not None and (not isinstance(label, str) or not label.strip() or len(label) > 256):
            raise OperationError("Protection label must contain 1-256 characters")
        value = label.strip() if label else default
        if self.scene.protected_components.get(component_id) != value:
            self.scene.protected_components[component_id] = value
            self.generation += 1

    def unprotect(self, component_id: str) -> None:
        self._require_owner_thread()
        if self.scene.protected_components.pop(component_id, None) is not None:
            self.generation += 1

    def execute(
        self,
        operation_id: str,
        parameters: Mapping[str, Any],
        *,
        expected_generation: int | None = None,
    ) -> OperationResult:
        results = self.execute_batch(
            (OperationRequest(operation_id, parameters),), expected_generation=expected_generation
        )
        return results[0]

    def begin_animation_preview(self, clip_id: str) -> dict[str, Any]:
        """Start a bounded, non-undoable playback preview on the owner thread."""
        self._require_owner_thread()
        try:
            clip = self.scene.animation_clips[clip_id]
        except (KeyError, TypeError) as exc:
            raise OperationError("Animation clip does not exist") from exc
        for skeleton_id in {curve.skeleton_id for curve in clip.curves}:
            rig = self.scene.skeletons.get(skeleton_id)
            if rig is None:
                raise OperationError("Animation clip references a missing skeleton")
            if skeleton_id in self.scene.protected_components or any(
                object_id in self.scene.protected_components for object_id in rig.bound_object_ids()
            ):
                raise OperationError("Playback preview is disabled for protected skeletons or bound meshes")
        return self.scene.capture_animation_pose(clip_id)

    def preview_animation_frame(self, clip_id: str, frame: float) -> int:
        """Evaluate a transient playback frame without adding one undo record per tick."""
        self._require_owner_thread()
        try:
            clip = self.scene.animation_clips[clip_id]
        except (KeyError, TypeError) as exc:
            raise OperationError("Animation clip does not exist") from exc
        for skeleton_id in {curve.skeleton_id for curve in clip.curves}:
            rig = self.scene.skeletons.get(skeleton_id)
            if rig is None:
                raise OperationError("Animation clip references a missing skeleton")
            if skeleton_id in self.scene.protected_components or any(
                object_id in self.scene.protected_components for object_id in rig.bound_object_ids()
            ):
                raise OperationError("Playback preview is disabled for protected skeletons or bound meshes")
        try:
            return self.scene.evaluate_animation_frame(clip_id, frame)
        except (SceneError, ValueError) as exc:
            raise OperationError(str(exc)) from exc

    def restore_animation_preview(self, state: Mapping[str, Any]) -> None:
        """Restore the pose that existed before transient playback began."""
        self._require_owner_thread()
        try:
            self.scene.restore_animation_pose(state)
        except (SceneError, ValueError, TypeError) as exc:
            raise OperationError(str(exc)) from exc

    def merge_imported_scene(
        self,
        imported_scene: Scene,
        object_ids: Iterable[str],
        format_name: str,
    ) -> OperationResult:
        """Transactionally merge a fully staged importer result on the scene owner thread."""
        self._require_owner_thread()
        if not isinstance(imported_scene, Scene) or not isinstance(format_name, str) or not format_name:
            raise OperationError("Import result is invalid")
        ids = tuple(object_ids)
        if not ids or any(not isinstance(item, str) for item in ids) or len(set(ids)) != len(ids):
            raise OperationError("Import result must contain unique object IDs")
        imported_scene.validate()
        if any(item not in imported_scene.objects for item in ids):
            raise OperationError("Import result references an object missing from its staged scene")
        if (set(imported_scene.protected_components) - set(imported_scene.objects)
                - set(imported_scene.materials) - set(imported_scene.skeletons)):
            raise OperationError("Import result contains invalid component protection data")
        if set(imported_scene.objects) & set(self.scene.objects):
            raise OperationError("Import result contains an object ID already present in the project")
        if set(imported_scene.materials) & set(self.scene.materials):
            raise OperationError("Import result contains a material ID already present in the project")
        if set(imported_scene.skeletons) & set(self.scene.skeletons):
            raise OperationError("Import result contains a skeleton ID already present in the project")
        if set(imported_scene.animation_clips) & set(self.scene.animation_clips):
            raise OperationError("Import result contains an animation clip ID already present in the project")

        before = self.scene.to_dict()
        protected_before = _protected_fingerprint(self.scene)
        try:
            self.scene.materials.update(imported_scene.materials)
            self.scene.objects.update(imported_scene.objects)
            self.scene.skeletons.update(imported_scene.skeletons)
            self.scene.animation_clips.update(imported_scene.animation_clips)
            layers.receive(self.scene, ids, always=True)
            chosen = groups.selection_targets(self.scene, ids)  # a closed group is selected as one thing
            self.scene.selected_object_ids = chosen
            self.scene.active_object_id = chosen[0]
            self.scene.selection_mode = "object"
            self.scene.component_object_id = None
            self.scene.selected_vertex_indices = []
            self.scene.selected_edges = []
            self.scene.selected_face_indices = []
            layers.drop_frozen_selection(self.scene)
            self.scene.validate()
            if _protected_fingerprint(self.scene) != protected_before:
                raise OperationError("Import rejected because it changed a protected project component")
            after = self.scene.to_dict()
            packed_before = _pack_history_state(before, self._known_parts)
            packed_after = _pack_history_state(after, self._known_parts)
        except BaseException as exc:
            try:
                _replace_scene(self.scene, Scene.from_dict(before))
            except Exception as restore_exc:
                raise OperationError(f"Import failed ({exc}); rollback also failed ({restore_exc})") from exc
            if isinstance(exc, OperationError):
                raise
            if isinstance(exc, (SceneError, TypeError, ValueError, KeyError, IndexError, OverflowError)):
                raise OperationError(f"Import transaction failed: {exc}") from exc
            raise

        self.generation += 1
        self._undo.append((f"import {format_name}", packed_before, packed_after))
        del self._undo[:-self.history_limit]
        self._redo.clear()
        geometry = {
            "objects": len(self.scene.objects),
            "vertices": sum(len(item.mesh.vertices) for item in self.scene.objects.values()),
            "faces": sum(len(item.mesh.faces) for item in self.scene.objects.values()),
        }
        return OperationResult(
            "import_scene", self.generation, ids, geometry,
            {"format": format_name, "imported_objects": len(ids)},
        )

    def merge_imported_skeleton(self, skeleton: Skeleton, format_name: str) -> OperationResult:
        """Commit a fully parsed skeleton as one protected, undoable scene change."""
        self._require_owner_thread()
        if not isinstance(skeleton, Skeleton) or not isinstance(format_name, str) or not format_name:
            raise OperationError("Imported skeleton result is invalid")
        skeleton.validate()
        if skeleton.mesh_object_id is not None or skeleton.id in self.scene.skeletons:
            raise OperationError("Imported skeleton has an invalid or duplicate scene binding")
        before = self.scene.to_dict()
        protected_before = _protected_fingerprint(self.scene)
        try:
            self.scene.skeletons[skeleton.id] = skeleton
            self.scene.validate()
            if _protected_fingerprint(self.scene) != protected_before:
                raise OperationError("Skeleton import attempted to change a protected project component")
            after = self.scene.to_dict()
            packed_before = _pack_history_state(before, self._known_parts)
            packed_after = _pack_history_state(after, self._known_parts)
        except BaseException as exc:
            try:
                _replace_scene(self.scene, Scene.from_dict(before))
            except Exception as restore_exc:
                raise OperationError(f"Skeleton import failed ({exc}); rollback also failed ({restore_exc})") from exc
            if isinstance(exc, OperationError):
                raise
            if isinstance(exc, (SceneError, TypeError, ValueError, KeyError, IndexError, OverflowError)):
                raise OperationError(f"Skeleton import transaction failed: {exc}") from exc
            raise
        self.generation += 1
        self._undo.append((f"import {format_name} skeleton", packed_before, packed_after))
        del self._undo[:-self.history_limit]
        self._redo.clear()
        return OperationResult(
            "import_skeleton", self.generation, (), {"bones": len(skeleton.bones)},
            {"format": format_name, "skeleton_id": skeleton.id, "bone_count": len(skeleton.bones)},
        )

    @_without_collector
    def execute_batch(
        self,
        requests: Iterable[OperationRequest],
        *,
        expected_generation: int | None = None,
        cancel_event: threading.Event | None = None,
    ) -> tuple[OperationResult, ...]:
        self._require_owner_thread()
        from itertools import islice

        try:
            batch = tuple(islice(iter(requests), MAX_BATCH_OPERATIONS + 1))
        except TypeError as exc:
            raise OperationError("Operation batch must be an iterable of requests") from exc
        if not batch or len(batch) > MAX_BATCH_OPERATIONS:
            raise OperationError(f"A batch must contain 1-{MAX_BATCH_OPERATIONS} operations")
        if expected_generation is not None and type(expected_generation) is not int:
            raise OperationError("Expected scene generation must be an integer")
        if expected_generation is not None and expected_generation != self.generation:
            raise OperationError("Scene changed since this operation was prepared; review it again")
        if cancel_event is not None and not isinstance(cancel_event, threading.Event):
            raise OperationError("Cancellation token must be a threading Event")
        validated: list[tuple[str, dict[str, Any]]] = []
        for request in batch:
            parameters = self._validate_request(request)
            validated.append((request.operation_id, parameters))
        before = self.scene.to_dict()
        results: list[OperationResult] = []
        try:
            for operation_id, parameters in validated:
                if cancel_event is not None and cancel_event.is_set():
                    raise OperationError("Operation batch cancelled; scene restored to its prior state")
                self._check_protection(operation_id, parameters)
                protected_before = _protected_fingerprint(self.scene)
                laid_out = uv_layouts.before_edit(self.scene)
                created, details = self._specs[operation_id].handler(self.scene, parameters)
                walls.refresh(self.scene)
                uv_layouts.forget_frame(self.scene, operation_id, parameters)
                if laid_out:
                    uv_layouts.after_edit(self.scene, operation_id, laid_out, parameters.get("preserve_uvs", False))
                made = [item for item in created if item in self.scene.objects]
                if made and operation_id.startswith("create_"):
                    layers.receive(self.scene, made)
                layers.drop_frozen_selection(self.scene)
                self.scene.validate()
                if _protected_fingerprint(self.scene) != protected_before:
                    raise OperationError("Operation rejected because it changed a protected component")
                results.append(self._result(operation_id, created, details))
        except BaseException as exc:
            try:
                _replace_scene(self.scene, Scene.from_dict(before))
            except Exception as restore_exc:  # defensive: keep the original failure and report rollback failure
                raise OperationError(f"Operation failed ({exc}); rollback also failed ({restore_exc})") from exc
            if isinstance(exc, OperationError):
                raise
            if isinstance(exc, (SceneError, TypeError, ValueError, KeyError, IndexError, OverflowError)):
                raise OperationError(f"Operation {operation_id!r} failed: {exc}") from exc
            raise

        after = self.scene.to_dict()
        if before != after:
            try:
                packed_before = _pack_history_state(before, self._known_parts)
                packed_after = _pack_history_state(after, self._known_parts)
            except Exception as exc:
                try:
                    _replace_scene(self.scene, Scene.from_dict(before))
                except Exception as restore_exc:
                    raise OperationError(
                        f"Operation succeeded but undo storage failed ({exc}); rollback also failed ({restore_exc})"
                    ) from exc
                raise OperationError(f"Operation rolled back because undo history could not be stored: {exc}") from exc
            self.generation += 1
            self._undo.append((f"{len(batch)} operation batch", packed_before, packed_after))
            del self._undo[:-self.history_limit]
            self._redo.clear()
        return tuple(
            OperationResult(item.operation_id, self.generation, item.created_object_ids, item.geometry, item.details)
            for item in results
        )

    def _known_part(self, key: tuple[str, str], payload: bytes):
        """Return a part's value for reading only, when these are its newest stored bytes."""
        known = self._known_parts.get(key)
        return known[0] if known is not None and known[1] is payload else None

    def _restore_history(self, target: _HistoryState, current: _HistoryState, matches: bool) -> Scene:
        """Rebuild ``target``; geometry equal in both states keeps its already checked mesh."""
        def reuse(key, payload):
            if matches and key[1] == "mesh" and current.parts.get(key) is payload:
                return self.scene.objects[key[0]].mesh
            return None

        try:
            return Scene.from_dict(_unpack_history_data(target, reuse))
        except (SceneError, TypeError, ValueError) as exc:
            raise OperationError(f"Undo history snapshot is invalid: {exc}") from exc

    @_without_collector
    def undo(self) -> bool:
        self._require_owner_thread()
        if not self._undo:
            return False
        label, before, after = self._undo.pop()
        try:
            after_state = _unpack_history_data(after, self._known_part)
            current_state = self.scene.to_dict()
            matches = _same_history_content(current_state, after_state)
            selection_changed_after_operation = (
                current_state["selection"] != after_state["selection"]
                or current_state["active_object_id"] != after_state["active_object_id"]
            )
            restored = self._restore_history(before, after, matches)
        except OperationError:
            self._undo.append((label, before, after))
            raise
        if not matches:
            self._undo.append((label, before, after))
            raise OperationError("Scene changed outside the operation engine; refusing unsafe undo")
        if selection_changed_after_operation:
            _preserve_compatible_selection(restored, self.scene)
        _keep_present_view(restored, self.scene)
        _replace_scene(self.scene, restored)
        self._redo.append((label, before, after))
        self.generation += 1
        return True

    @_without_collector
    def redo(self) -> bool:
        self._require_owner_thread()
        if not self._redo:
            return False
        label, before, after = self._redo.pop()
        try:
            before_state = _unpack_history_data(before, self._known_part)
            current_state = self.scene.to_dict()
            matches = _same_history_content(current_state, before_state)
            selection_changed_after_undo = (
                current_state["selection"] != before_state["selection"]
                or current_state["active_object_id"] != before_state["active_object_id"]
            )
            restored = self._restore_history(after, before, matches)
        except OperationError:
            self._redo.append((label, before, after))
            raise
        if not matches:
            self._redo.append((label, before, after))
            raise OperationError("Scene changed outside the operation engine; refusing unsafe redo")
        if selection_changed_after_undo:
            _preserve_compatible_selection(restored, self.scene)
        _keep_present_view(restored, self.scene)
        _replace_scene(self.scene, restored)
        self._undo.append((label, before, after))
        self.generation += 1
        return True

    def restore_checkpoint(self, checkpoint_id: str) -> None:
        """Checkpoint current state first, then restore the requested snapshot."""
        self._require_owner_thread()
        before = self.scene.to_dict()
        self.recovery.create(self.scene, "Before checkpoint restore")
        self.recovery.restore(self.scene, checkpoint_id)
        after = self.scene.to_dict()
        try:
            packed_before = _pack_history_state(before, self._known_parts)
            packed_after = _pack_history_state(after, self._known_parts)
        except Exception as exc:
            _replace_scene(self.scene, Scene.from_dict(before))
            raise OperationError(f"Checkpoint restore rolled back because undo history could not be stored: {exc}") from exc
        self.generation += 1
        self._undo.append(("restore checkpoint", packed_before, packed_after))
        del self._undo[:-self.history_limit]
        self._redo.clear()

    def _result(
        self, operation_id: str, created: tuple[str, ...], details: Mapping[str, Any]
    ) -> OperationResult:
        geometry = {
            "objects": len(self.scene.objects),
            "vertices": sum(len(item.mesh.vertices) for item in self.scene.objects.values()),
            "faces": sum(len(item.mesh.faces) for item in self.scene.objects.values()),
        }
        return OperationResult(operation_id, self.generation, created, geometry, dict(details))

    def _require_owner_thread(self) -> None:
        if threading.get_ident() != self._owner_thread_id:
            raise OperationError(
                "Scene operations must run on the engine's owner thread; queue AI/network results for that thread"
            )

    def _validate_request(self, request: OperationRequest) -> dict[str, Any]:
        if not isinstance(request, OperationRequest) or not isinstance(request.parameters, Mapping):
            raise OperationError("Each request must contain an operation ID and parameter object")
        if not isinstance(request.operation_id, str) or request.operation_id not in self._specs:
            raise OperationError(f"Operation is not registered: {request.operation_id!r}")
        spec = self._specs[request.operation_id]
        parameters = dict(request.parameters)
        if any(not isinstance(key, str) for key in parameters):
            raise OperationError("Operation parameter names must be strings")
        missing = spec.required - parameters.keys()
        extra = parameters.keys() - spec.required - spec.optional
        if missing:
            raise OperationError(f"Missing parameters for {request.operation_id}: {', '.join(sorted(missing))}")
        if extra:
            raise OperationError(f"Unsupported parameters for {request.operation_id}: {', '.join(sorted(extra))}")
        _canonical_json(parameters)
        return parameters

    def _check_protection(self, operation_id: str, parameters: Mapping[str, Any]) -> None:
        targets = {
            target
            for key in self._specs[operation_id].targets
            for target in (parameters.get(key) if isinstance(parameters.get(key), (list, tuple)) else (parameters.get(key),))
            if isinstance(target, str)
        }
        blocked = sorted(targets & self.protected_components.keys())
        if blocked:
            label = self.protected_components[blocked[0]]
            raise OperationError(f"Operation rejected: protected component {label!r} cannot be modified")
        if operation_id in ("delete_object", "delete_objects"):  # a group goes together with everything in it
            targets.update(walls.together(self.scene, targets))
        try:
            layers.refuse_frozen(self.scene, sorted(targets))
        except layers.LayerError as exc:
            raise OperationError(str(exc)) from exc

    def register_operation(
        self,
        operation_id: str,
        required_parameters: set[str],
        optional_parameters: set[str],
        targets: tuple[str, ...],
        handler: Callable[[Scene, Mapping[str, Any]], tuple[tuple[str, ...], Mapping[str, Any]]],
    ) -> None:
        """Register trusted application code; AI requests can only name these IDs."""
        self._require_owner_thread()
        if operation_id in self._specs:
            raise RuntimeError(f"Duplicate operation registration: {operation_id}")
        if (
            not isinstance(operation_id, str)
            or not operation_id
            or not operation_id.isascii()
            or not operation_id[0].isalpha()
            or not operation_id.replace("_", "").isalnum()
        ):
            raise ValueError("Operation IDs must be simple alphanumeric identifiers with underscores")
        if not isinstance(required_parameters, set) or not isinstance(optional_parameters, set):
            raise TypeError("Operation parameter declarations must be sets")
        declared = required_parameters | optional_parameters
        if any(not isinstance(key, str) or not key for key in declared):
            raise ValueError("Operation parameter names must be non-empty strings")
        if required_parameters & optional_parameters:
            raise ValueError("An operation parameter cannot be both required and optional")
        if not callable(handler):
            raise TypeError("Operation handler must be callable application code")
        if not isinstance(targets, tuple) or any(not isinstance(key, str) for key in targets):
            raise TypeError("Protected target declarations must be a tuple of parameter names")
        if not set(targets) <= declared:
            raise ValueError("Protected target parameters must be declared operation parameters")
        self._specs[operation_id] = _OperationSpec(
            frozenset(required_parameters), frozenset(optional_parameters), targets, handler
        )

    def _register_builtins(self) -> None:
        def create_box(scene: Scene, args: Mapping[str, Any]):
            obj = scene.add_box(args["name"], args["dimensions"])
            return (obj.id,), {"object_name": obj.name}

        def create_plane(scene: Scene, args: Mapping[str, Any]):
            obj = scene.add_plane(args["name"], args["width"], args["depth"])
            return (obj.id,), {"object_name": obj.name}

        def create_cloth_sheet(scene: Scene, args: Mapping[str, Any]):
            obj = scene.add_cloth_sheet(
                args["name"], args["width"], args["depth"],
                args.get("segments", 16), args.get("height", 2.0),
            )
            return (obj.id,), {"object_name": obj.name, "cloth_enabled": True,
                               "vertices": len(obj.mesh.vertices), "faces": len(obj.mesh.faces),
                               "pinned_vertices": len(obj.cloth_settings["pinned_vertices"])}

        def create_cylinder(scene: Scene, args: Mapping[str, Any]):
            obj = scene.add_cylinder(
                args["name"], args["radius"], args["depth"], segments=args.get("segments", 32)
            )
            return (obj.id,), {"object_name": obj.name}

        def create_cone(scene: Scene, args: Mapping[str, Any]):
            obj = scene.add_cylinder(
                args["name"], args["radius"], args["depth"],
                segments=args.get("segments", 32), top_radius=0.0,
            )
            return (obj.id,), {"object_name": obj.name}

        def create_torus(scene: Scene, args: Mapping[str, Any]):
            obj = scene.add_torus(
                args["name"], args["major_radius"], args["minor_radius"],
                major_segments=args.get("major_segments", 48),
                minor_segments=args.get("minor_segments", 12),
            )
            return (obj.id,), {"object_name": obj.name}

        def create_capsule(scene: Scene, args: Mapping[str, Any]):
            obj = scene.add_capsule(
                args["name"], args["radius"], args["height"],
                segments=args.get("segments", 32),
                hemisphere_rings=args.get("hemisphere_rings", 8),
            )
            return (obj.id,), {"object_name": obj.name}

        def create_sphere(scene: Scene, args: Mapping[str, Any]):
            obj = scene.add_sphere(
                args["name"], args["radius"],
                segments=args.get("segments", 32), rings=args.get("rings", 16),
            )
            return (obj.id,), {"object_name": obj.name}

        def create_custom_mesh(scene: Scene, args: Mapping[str, Any]):
            vertices, faces = args["vertices"], args["faces"]
            if len(vertices) > 100_000 or len(faces) > 100_000:
                raise OperationError("Custom mesh exceeds the standalone geometry safety limit")
            if sum(len(face) for face in faces) > 600_000:
                raise OperationError("Custom mesh has too many polygon corners")
            mesh = MeshData(vertices, faces, args.get("uv_maps", {}), args.get("active_uv_map"),
                            face_smoothing=list(args.get("face_smoothing", [])))
            obj = scene.add_mesh(args["name"], mesh)
            return (obj.id,), {"object_name": obj.name}

        def create_line(scene: Scene, args: Mapping[str, Any]):
            obj = scene.add_line(args["name"], args["points"], args["radius"], args.get("sides", 8))
            return (obj.id,), {"object_name": obj.name, "vertices": len(obj.mesh.vertices),
                               "faces": len(obj.mesh.faces), "control_points": len(args["points"])}

        def create_spline(scene: Scene, args: Mapping[str, Any]):
            obj = splines.add_line(scene, args["name"], args["points"], args.get("closed", False),
                                   args.get("steps", splines.STEPS))
            obj.position = tuple(args.get("position", obj.position))
            obj.rotation_degrees = tuple(args.get("rotation_degrees", obj.rotation_degrees))
            if "wall" in args:
                walls.wall_line(scene, obj.id, **args["wall"])
            if "railing" in args:
                railings.railing_line(scene, obj.id, **args["railing"])
            return (obj.id,), {"object_name": obj.name, "points": len(args["points"])}

        def set_spline_point_type(scene: Scene, args: Mapping[str, Any]):
            splines.set_type(scene, args["object_id"], args["points"], args["type"])
            return (), {"object_id": args["object_id"], "type": args["type"]}

        def set_spline_handles(scene: Scene, args: Mapping[str, Any]):
            splines.set_handles(scene, args["object_id"], args["point"], args["incoming"], args["outgoing"],
                                bool(args.get("free", False)))
            return (), {"object_id": args["object_id"], "point": args["point"]}

        def insert_spline_point(scene: Scene, args: Mapping[str, Any]):
            made = splines.insert_point(scene, args["object_id"], args["segment"], args["amount"])
            return (), {"object_id": args["object_id"], "point": made}

        def delete_spline_points(scene: Scene, args: Mapping[str, Any]):
            count = splines.delete_points(scene, args["object_id"], args["points"])
            return (), {"object_id": args["object_id"], "deleted_points": count}

        def fillet_spline_points(scene: Scene, args: Mapping[str, Any]):
            count = line_corners.fillet_points(scene, args["object_id"], args["points"], args["radius"])
            return (), {"object_id": args["object_id"], "rounded_corners": count}

        def break_spline(scene: Scene, args: Mapping[str, Any]):
            count = line_cuts.break_points(scene, args["object_id"], args["points"])
            return (), {"object_id": args["object_id"], "cuts": count}

        def trim_spline(scene: Scene, args: Mapping[str, Any]):
            line_cuts.trim(scene, args["object_id"], args["segment"], args["amount"])
            return (), {"object_id": args["object_id"]}

        def weld_spline_ends(scene: Scene, args: Mapping[str, Any]):
            return (), line_welds.weld(scene, args["object_id"], args["point"], args["other_id"], args["other_point"],
                                       args.get("keep_id"))

        def weld_touching_ends(scene: Scene, args: Mapping[str, Any]):
            return (), line_welds.weld_touching(scene, args["object_id"], args.get("distance", line_welds.TOUCHING))

        def add_reference_picture(scene: Scene, args: Mapping[str, Any]):
            made = reference_pictures.add(scene, args["name"], args["asset_id"], args["side"], args["aspect"],
                                          scene_bounds(scene), args.get("picture_id"))
            return (), {"picture_id": made.id}

        def change_reference_picture(scene: Scene, args: Mapping[str, Any]):
            return (), {"picture_id": reference_pictures.change(scene, args["picture_id"], args["settings"]).id}

        def remove_reference_picture(scene: Scene, args: Mapping[str, Any]):
            return (), {"picture_id": reference_pictures.remove(scene, args["picture_id"]).id}

        def set_spline_closed(scene: Scene, args: Mapping[str, Any]):
            splines.set_closed(scene, args["object_id"], bool(args["closed"]), args.get("points"))
            return (), {"object_id": args["object_id"], "closed": bool(args["closed"])}

        def extrude_spline(scene: Scene, args: Mapping[str, Any]):
            line_models.extrude_line(scene, args["object_id"], args["amount"], args.get("segments"),
                                     args.get("cap_start"), args.get("cap_end"))
            made = scene.objects[args["object_id"]].shown_mesh()
            return (), {"object_id": args["object_id"], "polygons": len(made.faces)}

        def lathe_spline(scene: Scene, args: Mapping[str, Any]):
            line_models.lathe_line(scene, **args)
            made = scene.objects[args["object_id"]].shown_mesh()
            return (), {"object_id": args["object_id"], "polygons": len(made.faces)}

        def sweep_spline(scene: Scene, args: Mapping[str, Any]):
            sweeps.sweep_line(scene, **args)
            made = scene.objects[args["object_id"]].shown_mesh()
            return (), {"object_id": args["object_id"], "polygons": len(made.faces)}

        def loft_spline(scene: Scene, args: Mapping[str, Any]):
            lofts.loft_line(scene, **args)
            made = scene.objects[args["object_id"]].shown_mesh()
            return (), {"object_id": args["object_id"], "polygons": len(made.faces)}

        def deform_object(scene: Scene, args: Mapping[str, Any]):
            return (), {"object_id": args["object_id"], "modifier_id": deforms.deform_object(scene, **args)}

        def symmetry_object(scene: Scene, args: Mapping[str, Any]):
            return (), {"object_id": args["object_id"], "modifier_id": symmetry.symmetry_object(scene, **args)}

        def slice_object(scene: Scene, args: Mapping[str, Any]):
            return (), {"object_id": args["object_id"], "modifier_id": slicing.slice_object(scene, **args)}

        def ffd_object(scene: Scene, args: Mapping[str, Any]):
            return (), {"object_id": args["object_id"], "modifier_id": ffd.ffd_object(scene, **args)}

        def mirror_objects(scene: Scene, args: Mapping[str, Any]):
            before = set(scene.objects)
            found = mirrors.mirror_objects(scene, **args)
            return tuple(item for item in scene.objects if item not in before), {"object_ids": found}

        def array_objects(scene: Scene, args: Mapping[str, Any]):
            before = set(scene.objects)
            copies = arrays.array_objects(scene, **args)
            return tuple(item for item in scene.objects if item not in before), {"copies": copies}

        def convert_to_editable_poly(scene: Scene, args: Mapping[str, Any]):
            line_models.to_editable_poly(scene, args["object_id"])
            return (), {"object_id": args["object_id"], "polygons": len(scene.objects[args["object_id"]].mesh.faces)}

        def collapse_modifiers(scene: Scene, args: Mapping[str, Any]):
            from .modifier_stack import collapse
            return (), {"object_id": args["object_id"], "collapsed": collapse(scene, **args)}

        def add_edit_poly(scene: Scene, args: Mapping[str, Any]):
            return (), {"object_id": args["object_id"], "modifier_id": edit_levels.add_edit_poly(scene, **args)}

        def open_modifier(scene: Scene, args: Mapping[str, Any]):
            return (), {"object_id": args["object_id"], "open": edit_levels.open_modifier(scene, **args)}

        def change_stack(scene: Scene, args: Mapping[str, Any]):
            edit_levels.change_stack(scene, args["object_id"], args["items"])
            return (), {"object_id": args["object_id"]}

        def set_spline_steps(scene: Scene, args: Mapping[str, Any]):
            splines.set_steps(scene, args["object_id"], args["steps"])
            return (), {"object_id": args["object_id"], "steps": args["steps"]}

        def wall_spline(scene: Scene, args: Mapping[str, Any]):
            walls.wall_line(scene, **args)
            return (), {"object_id": args["object_id"]}

        def railing_spline(scene: Scene, args: Mapping[str, Any]):
            railings.railing_line(scene, **args)
            return (), {"object_id": args["object_id"]}

        def roof_spline(scene: Scene, args: Mapping[str, Any]):
            roofs.roof_line(scene, **args)
            return (), {"object_id": args["object_id"]}

        def create_roof(scene: Scene, args: Mapping[str, Any]):
            made = roofs.create_roof(scene, args["wall_id"], args["name"], **args.get("settings", {}))
            return (made,), {"object_name": scene.objects[made].name, "wall_id": args["wall_id"]}

        def create_opening(scene: Scene, args: Mapping[str, Any]):
            made = walls.create_opening(scene, **args)
            return (made,), {"object_name": scene.objects[made].name, "wall_id": args["wall_id"]}

        def slide_opening(scene: Scene, args: Mapping[str, Any]):
            walls.slide_opening(scene, **args)
            return (), {"object_id": args["object_id"], "wall_id": args["wall_id"]}

        def separate_leaves(scene: Scene, args: Mapping[str, Any]):
            made = doors_windows.separate_leaves(scene, args["object_id"])
            return tuple(made), {"object_id": args["object_id"], "leaves": len(made)}

        def create_shape(scene: Scene, args: Mapping[str, Any]):
            obj = scene.add_shape(args["kind"], args["name"], args["settings"])
            obj.position = tuple(args.get("position", obj.position))
            obj.rotation_degrees = tuple(args.get("rotation_degrees", obj.rotation_degrees))
            if "roof" in args:
                roofs.roof_line(scene, obj.id, **args["roof"])
            return (obj.id,), {"object_name": obj.name}

        def set_shape(scene: Scene, args: Mapping[str, Any]):
            cleared = scene.set_shape(args["object_id"], args["settings"])
            return (), {"object_id": args["object_id"], "uv_map_cleared": cleared}

        def set_smoothing(scene: Scene, args: Mapping[str, Any]):
            faces = args.get("face_indices")
            count = scene.set_smoothing(list(args["object_ids"]), args["mode"], args.get("angle", 45.0),
                                        None if faces is None else list(faces))
            return (), {"mode": args["mode"], "polygons": count}

        def toggle_smoothing_group(scene: Scene, args: Mapping[str, Any]):
            count = scene.toggle_smoothing_group(args["object_id"], list(args["face_indices"]),
                                                 args["group"], bool(args["on"]))
            return (), {"object_id": args["object_id"], "group": args["group"], "polygons": count}

        def copy_objects(scene: Scene, args: Mapping[str, Any]):
            made = scene.copy_objects(list(args["object_ids"]), args["count"], args.get("change", "move"),
                                      args.get("value", (0.0, 0.0, 0.0)), args.get("name"))
            return tuple(made), {"copies": len(made)}

        def move(scene: Scene, args: Mapping[str, Any]):
            scene.move_object(args["object_id"], args["delta"])
            return (), {"object_id": args["object_id"]}

        def move_world(scene: Scene, args: Mapping[str, Any]):
            translate_object_world(scene, args["object_id"], args["delta"])
            return (), {"object_id": args["object_id"], "space": "world"}

        def rotate(scene: Scene, args: Mapping[str, Any]):
            scene.rotate_object(args["object_id"], args["delta_degrees"], local=bool(args.get("local", False)))
            return (), {"object_id": args["object_id"]}

        def rotate_world(scene: Scene, args: Mapping[str, Any]):
            turn = args["turn"]
            if (not isinstance(turn, (list, tuple)) or len(turn) != 3
                    or any(isinstance(part, bool) or not isinstance(part, (int, float)) for part in turn)):
                raise OperationError("The turn needs three numbers")
            rotate_object_world(scene, args["object_id"], turn)
            return (), {"object_id": args["object_id"], "space": "world"}

        def group_objects(scene: Scene, args: Mapping[str, Any]):
            head = groups.group_objects(scene, args["object_ids"], args.get("name"))
            return (head,), {"group_id": head}

        def ungroup_objects(scene: Scene, args: Mapping[str, Any]):
            return (), {"object_ids": groups.ungroup(scene, args["object_ids"])}

        def set_group_open(scene: Scene, args: Mapping[str, Any]):
            return (), {"group_ids": groups.set_open(scene, args["object_ids"], bool(args["open"]))}

        def add_to_group(scene: Scene, args: Mapping[str, Any]):
            return (), {"added": groups.add_to_group(scene, args["object_ids"], args["group_id"])}

        def remove_from_group(scene: Scene, args: Mapping[str, Any]):
            return (), {"object_ids": groups.remove_from_group(scene, args["object_ids"])}

        def attach_objects(scene: Scene, args: Mapping[str, Any]):
            for item in groups.contents_of(scene, args["object_ids"]):
                if item in scene.protected_components:
                    raise OperationError(f"{scene.objects[item].name} is protected")
            return (), {"attached": joining.attach(scene, args["target_id"], args["object_ids"])}

        def detach_faces(scene: Scene, args: Mapping[str, Any]):
            indices, places = args.get("vertex_indices"), args.get("positions")
            if (indices is None) != (places is None) or indices is not None and len(indices) != len(places):
                raise OperationError("Every point needs exactly one new place")
            made = joining.detach(scene, args["object_id"], args["face_indices"], args.get("name"),
                                  keep_original=bool(args.get("keep_original", False)),
                                  to_element=bool(args.get("to_element", False)),
                                  positions=None if indices is None else dict(zip(indices, places)))
            return (made,) if made else (), {"polygons": len(set(args["face_indices"]))}

        def separate_pieces(scene: Scene, args: Mapping[str, Any]):
            made = joining.separate(scene, args["object_id"])
            return tuple(made), {"pieces": len(made) + 1}

        def change_pivot(scene: Scene, args: Mapping[str, Any]):
            from .pivots import set_pivot
            return (), {"object_id": args["object_id"],
                        "moved": set_pivot(scene, args["object_id"], args["action"], args.get("value"))}

        def scale(scene: Scene, args: Mapping[str, Any]):
            scene.scale_object(args["object_id"], args["factors"])
            return (), {"object_id": args["object_id"]}

        def set_modifiers(scene: Scene, args: Mapping[str, Any]):
            scene.set_object_modifiers(args["object_id"], args["modifiers"])
            obj = scene.objects[args["object_id"]]
            evaluated = obj.shown_mesh()
            return (), {"object_id": obj.id, "modifier_count": len(obj.modifiers),
                        "evaluated_vertices": len(evaluated.vertices),
                        "evaluated_faces": len(evaluated.faces)}

        def move_vertex(scene: Scene, args: Mapping[str, Any]):
            scene.move_vertex(args["object_id"], args["vertex_index"], args["delta"])
            return (), {"object_id": args["object_id"], "vertex_index": args["vertex_index"]}

        def move_vertices(scene: Scene, args: Mapping[str, Any]):
            indices = args["vertex_indices"]
            with preserved(scene, args["object_id"], args.get("preserve_uvs", False)):
                scene.move_vertices(args["object_id"], indices, args["delta"])
            return (), {"object_id": args["object_id"], "moved_vertices": len(indices)}

        def apply_clothing_fit_geometry(scene: Scene, args: Mapping[str, Any]):
            from .clothing_fit import _fit_fingerprint
            object_id = args["object_id"]
            if _fit_fingerprint(scene, object_id, args.get("reference_body_id")) != args["expected_fingerprint"]:
                raise OperationError("Clothing fitting preview is stale; analyze the current garment again")
            indices = args["vertex_indices"]
            scene.set_vertex_positions(object_id, indices, args["positions"])
            return (), {"object_id": object_id, "fitted_vertices": len(indices)}

        def set_component_positions(scene: Scene, args: Mapping[str, Any]):
            indices = args["vertex_indices"]
            with preserved(scene, args["object_id"], args.get("preserve_uvs", False)):
                scene.set_component_positions(args["object_id"], indices, args["positions"])
            return (), {"object_id": args["object_id"], "moved_vertices": len(indices)}

        def move_edges(scene: Scene, args: Mapping[str, Any]):
            edges = args["edges"]
            with preserved(scene, args["object_id"], args.get("preserve_uvs", False)):
                scene.move_edges(args["object_id"], edges, args["delta"])
            return (), {"object_id": args["object_id"], "moved_edges": len(edges)}

        def transform_vertices(scene: Scene, args: Mapping[str, Any]):
            indices = args["vertex_indices"]
            with preserved(scene, args["object_id"], args.get("preserve_uvs", False)):
                scene.transform_vertices(args["object_id"], indices,
                                         args.get("scale_factors", (1.0, 1.0, 1.0)),
                                         args.get("rotation_degrees", (0.0, 0.0, 0.0)))
            return (), {"object_id": args["object_id"], "transformed_vertices": len(indices)}

        def transform_edges(scene: Scene, args: Mapping[str, Any]):
            edges = args["edges"]
            with preserved(scene, args["object_id"], args.get("preserve_uvs", False)):
                scene.transform_edges(args["object_id"], edges,
                                      args.get("scale_factors", (1.0, 1.0, 1.0)),
                                      args.get("rotation_degrees", (0.0, 0.0, 0.0)))
            return (), {"object_id": args["object_id"], "transformed_edges": len(edges)}

        def weld_vertices(scene: Scene, args: Mapping[str, Any]):
            welded = scene.weld_vertices(args["object_id"], args["distance"])
            return (), {"object_id": args["object_id"], "welded_vertices": welded}

        def merge_vertices(scene: Scene, args: Mapping[str, Any]):
            survivor = scene.merge_vertices(args["object_id"], args["vertex_indices"])
            mesh = scene.objects[args["object_id"]].mesh
            return (), {"object_id": args["object_id"], "survivor_vertex": survivor,
                        "merged_vertices": len(args["vertex_indices"]) - 1,
                        "vertices": len(mesh.vertices), "faces": len(mesh.faces)}

        def extrude_face(scene: Scene, args: Mapping[str, Any]):
            generated_faces = scene.extrude_face(
                args["object_id"], args["face_index"], args["distance"]
            )
            return (), {
                "object_id": args["object_id"],
                "cap_face_index": generated_faces[0],
                "side_face_indices": list(generated_faces[1:]),
            }

        def extrude_faces(scene: Scene, args: Mapping[str, Any]):
            top_faces, side_faces = scene.extrude_faces(
                args["object_id"], args["face_indices"], args["distance"]
            )
            return (), {"object_id": args["object_id"], "top_face_indices": list(top_faces),
                       "side_face_indices": list(side_faces)}

        def inset_face(scene: Scene, args: Mapping[str, Any]):
            ring_faces, center_face = scene.inset_face(
                args["object_id"], args["face_index"], args["amount"]
            )
            return (), {
                "object_id": args["object_id"],
                "ring_face_indices": list(ring_faces),
                "center_face_index": center_face,
            }

        def bevel_faces(scene: Scene, args: Mapping[str, Any]):
            top_faces, side_faces = scene.bevel_faces(
                args["object_id"], args["face_indices"], args["height"], args.get("outline", 0.0),
                args.get("separate", False))
            return (), {"object_id": args["object_id"], "top_face_indices": list(top_faces),
                        "side_face_indices": list(side_faces)}

        def extrude_along_spline(scene: Scene, args: Mapping[str, Any]):
            values = {key: value for key, value in args.items() if key not in ("object_id", "face_indices", "path_id")}
            top_faces, side_faces, folded = extrude_in_scene(
                scene, args["object_id"], args["face_indices"], args["path_id"], **values)
            return (), {"object_id": args["object_id"], "top_face_indices": list(top_faces),
                        "side_face_indices": list(side_faces), "folded": folded}

        def triangulate_faces(scene: Scene, args: Mapping[str, Any]):
            result = scene.triangulate_faces(args["object_id"], args["face_indices"])
            return (), {"object_id": args["object_id"],
                        "triangulated_faces": {str(index): list(indices)
                                               for index, indices in result.items()},
                        "selected_count": len(scene.selected_face_indices)}

        def delete_mesh_faces(scene: Scene, args: Mapping[str, Any]):
            removed_faces, removed_edges = scene.delete_faces(args["object_id"], args["face_indices"])
            return (), {"object_id": args["object_id"], "deleted_faces": removed_faces,
                       "removed_edges": removed_edges}

        def solidify_mesh(scene: Scene, args: Mapping[str, Any]):
            scene.solidify_mesh(args["object_id"], args["thickness"])
            mesh = scene.objects[args["object_id"]].mesh
            return (), {"object_id": args["object_id"], "vertices": len(mesh.vertices),
                        "faces": len(mesh.faces), "thickness": args["thickness"]}

        def bevel_mesh(scene: Scene, args: Mapping[str, Any]):
            segments = args.get("segments", 1)
            scene.bevel_mesh(args["object_id"], args["width"], segments)
            mesh = scene.objects[args["object_id"]].mesh
            return (), {"object_id": args["object_id"], "vertices": len(mesh.vertices),
                        "faces": len(mesh.faces), "width": args["width"], "segments": segments}

        def bevel_selected_edges(scene: Scene, args: Mapping[str, Any]):
            segments = args.get("segments", 1)
            result_edges = scene.bevel_selected_mesh_edges(
                args["object_id"], args["edges"], args["width"], segments, args.get("depth", 0.5),
            )
            mesh = scene.objects[args["object_id"]].mesh
            return (), {"object_id": args["object_id"], "vertices": len(mesh.vertices),
                        "faces": len(mesh.faces), "width": args["width"], "segments": segments,
                        "result_edges": [list(edge) for edge in result_edges]}

        def boolean_mesh(scene: Scene, args: Mapping[str, Any]):
            from .boolean_ops import boolean_mesh as apply_boolean
            details = apply_boolean(
                scene, args["target_id"], args["cutter_id"], args["operation"],
                remove_cutter=args.get("remove_cutter", False),
            )
            return (), details

        def delete_mesh_vertices(scene: Scene, args: Mapping[str, Any]):
            vertices, faces = scene.delete_vertices(args["object_id"], args["vertex_indices"])
            return (), {"object_id": args["object_id"], "deleted_vertices": vertices,
                       "deleted_faces": faces}

        def fill_mesh_boundary(scene: Scene, args: Mapping[str, Any]):
            face_index = scene.fill_boundary(args["object_id"], args["edges"])
            return (), {"object_id": args["object_id"], "face_index": face_index}

        def bridge_mesh_boundaries(scene: Scene, args: Mapping[str, Any]):
            face_indices = scene.bridge_boundaries(args["object_id"], args["edges"])
            mesh = scene.objects[args["object_id"]].mesh
            return (), {"object_id": args["object_id"],
                        "bridge_face_indices": list(face_indices),
                        "vertices": len(mesh.vertices), "faces": len(mesh.faces)}

        def extrude_boundary_edges(scene: Scene, args: Mapping[str, Any]):
            face_indices, top_edges = scene.extrude_boundary_edges(
                args["object_id"], args["edges"], args["delta"]
            )
            mesh = scene.objects[args["object_id"]].mesh
            return (), {"object_id": args["object_id"],
                        "side_face_indices": list(face_indices),
                        "top_edges": [list(edge) for edge in top_edges],
                        "vertices": len(mesh.vertices), "faces": len(mesh.faces)}

        def subdivide_edges(scene: Scene, args: Mapping[str, Any]):
            vertex_indices, split_edges = scene.subdivide_edges(
                args["object_id"], args["edges"], args["segments"]
            )
            mesh = scene.objects[args["object_id"]].mesh
            return (), {"object_id": args["object_id"],
                        "created_vertex_indices": list(vertex_indices),
                        "split_edges": [list(edge) for edge in split_edges],
                        "vertices": len(mesh.vertices), "faces": len(mesh.faces)}

        def knife_cut_face(scene: Scene, args: Mapping[str, Any]):
            edges = scene.knife_cut_face(args["object_id"], args["face_index"],
                                         args["first_edge_index"], args["first_factor"],
                                         args["second_edge_index"], args["second_factor"])
            mesh = scene.objects[args["object_id"]].mesh
            return (), {"object_id": args["object_id"], "cut_edges": [list(edge) for edge in edges],
                        "vertices": len(mesh.vertices), "faces": len(mesh.faces)}

        def loop_cut(scene: Scene, args: Mapping[str, Any]):
            edges = scene.loop_cut(args["object_id"], args["seed_edges"], args.get("factor", 0.5))
            mesh = scene.objects[args["object_id"]].mesh
            return (), {"object_id": args["object_id"], "cut_edges": [list(edge) for edge in edges],
                        "vertices": len(mesh.vertices), "faces": len(mesh.faces)}

        def unify_normals(scene: Scene, args: Mapping[str, Any]):
            from .mesh_ops import unify_normals as unify
            return (), {"object_id": args["object_id"], "flipped_faces": unify(editable_mesh(scene, args["object_id"]))}

        def flip_face_winding(scene: Scene, args: Mapping[str, Any]):
            count = scene.flip_face_winding(args["object_id"], args["face_indices"])
            return (), {"object_id": args["object_id"], "flipped_faces": count}

        def create_uv_map(scene: Scene, args: Mapping[str, Any]):
            scene.create_planar_uv_map(
                args["object_id"], args["map_name"], args.get("axis", "Z"),
                args.get("projection", "planar"),
            )
            mesh = scene._object(args["object_id"]).mesh
            return (), {
                "object_id": args["object_id"],
                "map_name": mesh.active_uv_map,
                "uv_loops": sum(len(face) for face in mesh.uv_maps[mesh.active_uv_map]),
            }

        def create_material(scene: Scene, args: Mapping[str, Any]):
            color = args.get("diffuse_color", (0.8, 0.8, 0.8, 1.0))
            material = scene.add_material(Material(
                id=args.get("material_id", str(uuid.uuid4())),
                name=args["name"], diffuse_color=tuple(color),
            ))
            return (), {"material_id": material.id, "name": material.name}

        def set_material_color(scene: Scene, args: Mapping[str, Any]):
            scene.set_material_color(args["material_id"], args["diffuse_color"])
            return (), {"material_id": args["material_id"]}

        def set_material_map(scene: Scene, args: Mapping[str, Any]):
            scene.set_material_map(args["material_id"], args["role"], args["asset_id"])
            return (), {"material_id": args["material_id"], "role": args["role"]}

        def create_skeleton(scene: Scene, args: Mapping[str, Any]):
            rig = scene.create_skeleton(args["name"], args.get("skeleton_id"))
            return (), {"skeleton_id": rig.id, "root_bone_id": rig.bones[0].id,
                        "bone_count": len(rig.bones)}

        def create_avatar_skeleton(scene: Scene, args: Mapping[str, Any]):
            rig = scene.create_classic_avatar_skeleton(args["name"])
            return (), {"skeleton_id": rig.id, "root_bone_id": rig.bones[0].id,
                        "bone_count": len(rig.bones), "profile_id": rig.profile_id}

        def create_viewer_animation_target(scene: Scene, args: Mapping[str, Any]):
            from .skeleton_compatibility import create_viewer_animation_skeleton
            rig = create_viewer_animation_skeleton(args.get("name", "Second Life Viewer Animation Skeleton"))
            if rig.id in scene.skeletons:
                raise OperationError("Canonical animation skeleton ID already exists")
            scene.skeletons[rig.id] = rig
            return (), {"skeleton_id": rig.id, "root_bone_id": rig.bones[0].id,
                        "bone_count": len(rig.bones), "profile_id": rig.profile_id,
                        "bound_meshes": 0}

        def create_viewer_arm_raise_clip(scene: Scene, args: Mapping[str, Any]):
            from .skeleton_compatibility import create_viewer_arm_raise_clip
            rig = scene.skeletons.get(args["skeleton_id"])
            if rig is None:
                raise OperationError("Select an existing canonical Viewer animation skeleton")
            clip = create_viewer_arm_raise_clip(rig, name=args.get("name", "SL Bilateral Arm Raise"))
            if clip.id in scene.animation_clips:
                raise OperationError("Viewer example clip ID already exists")
            scene.animation_clips[clip.id] = clip
            scene.active_animation_clip_id = clip.id
            scene.animation_frame = clip.frame_start
            return (), {"clip_id": clip.id, "skeleton_id": rig.id,
                        "animated_joints": len({curve.bone_id for curve in clip.curves}),
                        "duration_seconds": (clip.frame_end - clip.frame_start) / clip.frame_rate}

        def create_viewer_walk_clip(scene: Scene, args: Mapping[str, Any]):
            from .skeleton_compatibility import create_viewer_walk_in_place_clip
            rig = scene.skeletons.get(args["skeleton_id"])
            if rig is None:
                raise OperationError("Select an existing canonical Viewer animation skeleton")
            clip = create_viewer_walk_in_place_clip(rig, name=args.get("name", "SL Walk In Place"))
            if clip.id in scene.animation_clips:
                raise OperationError("Viewer walk clip ID already exists")
            scene.animation_clips[clip.id] = clip
            scene.active_animation_clip_id = clip.id
            scene.animation_frame = clip.frame_start
            return (), {"clip_id": clip.id, "skeleton_id": rig.id,
                        "animated_joints": len({curve.bone_id for curve in clip.curves}),
                        "duration_seconds": (clip.frame_end - clip.frame_start) / clip.frame_rate}

        def add_bone(scene: Scene, args: Mapping[str, Any]):
            bone = scene.add_bone(args["skeleton_id"], args["name"], args["head"], args["tail"],
                                  args.get("parent_id"), args.get("bone_id"))
            return (), {"skeleton_id": args["skeleton_id"], "bone_id": bone.id,
                        "bone_count": len(scene.skeletons[args["skeleton_id"]].bones)}

        def bind_mesh(scene: Scene, args: Mapping[str, Any]):
            scene.bind_mesh(args["object_id"], args["skeleton_id"])
            return (), {"object_id": args["object_id"], "skeleton_id": args["skeleton_id"],
                        "weighted_vertices": 0}

        def resolve_imported_skin(scene: Scene, args: Mapping[str, Any]):
            report = scene.resolve_unresolved_skin(
                args["object_id"], args["skeleton_id"], args["group_map_index"], args["bone_ids"],
                args["expected_fingerprint"],
            )
            return (), {"object_id": args["object_id"], "skeleton_id": args["skeleton_id"], **report}

        def set_collada_bind_override(scene: Scene, args: Mapping[str, Any]):
            report = scene.set_collada_bind_override(
                args["object_id"], args["skeleton_id"], args["joint_name"],
                args["matrix_values"], args["expected_fingerprint"],
            )
            return (), {"object_id": args["object_id"], "joint_name": args["joint_name"],
                        "provenance": "creator_authored", "override_count": report["override_count"],
                        "joint_count": report["joint_count"],
                        "effective_valid": report["effective_report"]["valid"]}

        def clear_collada_bind_overrides(scene: Scene, args: Mapping[str, Any]):
            scene.clear_collada_bind_overrides(
                args["object_id"], args["skeleton_id"], args["expected_fingerprint"]
            )
            return (), {"object_id": args["object_id"], "overrides_cleared": True}

        def reset_collada_bind_override_joint(scene: Scene, args: Mapping[str, Any]):
            report = scene.reset_collada_bind_override_joint(
                args["object_id"], args["skeleton_id"], args["joint_name"], args["expected_fingerprint"]
            )
            return (), {"object_id": args["object_id"], "joint_name": args["joint_name"],
                        "overrides_remaining": report["override_count"],
                        "provenance": report["provenance"]}

        def approve_collada_bind_override(scene: Scene, args: Mapping[str, Any]):
            report = scene.approve_collada_bind_override(
                args["object_id"], args["skeleton_id"], args["expected_override_fingerprint"]
            )
            return (), report

        def resolve_imported_skin_batch(scene: Scene, args: Mapping[str, Any]):
            if args["confirmed"] is not True:
                raise OperationError("Batch skin binding requires explicit creator confirmation")
            if not isinstance(args["assignments"], list):
                raise OperationError("Batch binding assignments must be a list")
            assignment_ids = [item.get("object_id") for item in args["assignments"]
                              if isinstance(item, dict)]
            if (not isinstance(args["object_ids"], list)
                    or args["object_ids"] != assignment_ids
                    or len(assignment_ids) != len(args["assignments"])):
                raise OperationError("Batch binding object IDs must exactly match its assignment list")
            reports = scene.resolve_unresolved_skin_batch(args["skeleton_id"], args["assignments"])
            return (), {"skeleton_id": args["skeleton_id"], "approved_mesh_count": len(reports),
                        "assignments": reports, "decision_scope": "creator_confirmed_batch"}

        def reject_imported_skin_candidate(scene: Scene, args: Mapping[str, Any]):
            report = scene.reject_unresolved_skin_candidate(
                args["object_id"], args["skeleton_id"], args["group_map_index"], args["bone_ids"],
                args["expected_fingerprint"],
            )
            return (), {"object_id": args["object_id"], "skeleton_id": args["skeleton_id"], **report}

        def return_imported_skin_to_unresolved(scene: Scene, args: Mapping[str, Any]):
            scene.return_skin_binding_to_unresolved(args["object_id"], args["skeleton_id"])
            return (), {"object_id": args["object_id"], "skeleton_id": args["skeleton_id"],
                        "binding_state": "unresolved"}

        def unbind_mesh(scene: Scene, args: Mapping[str, Any]):
            binding = scene._object(args["object_id"]).skin_binding
            if binding is None or binding.skeleton_id != args["skeleton_id"]:
                raise OperationError("Selected mesh is not bound to this skeleton")
            skeleton_id = scene.unbind_mesh(args["object_id"])
            return (), {"object_id": args["object_id"], "skeleton_id": skeleton_id}

        def set_vertex_weight(scene: Scene, args: Mapping[str, Any]):
            binding = scene._object(args["object_id"]).skin_binding
            if binding is None or binding.skeleton_id != args["skeleton_id"]:
                raise OperationError("Selected mesh is not bound to this skeleton")
            count = scene.set_vertex_weight(args["object_id"], args["vertex_indices"],
                                            args["bone_id"], args["weight"])
            return (), {"object_id": args["object_id"], "bone_id": args["bone_id"],
                        "weighted_vertices": count}

        def edit_skin_weights(scene: Scene, args: Mapping[str, Any]):
            binding = scene._object(args["object_id"]).skin_binding
            if binding is None or binding.skeleton_id != args["skeleton_id"]:
                raise OperationError("Weight editing requires a confirmed binding to the selected skeleton")
            count = scene.edit_skin_weights(
                args["object_id"], args["vertex_indices"], args["bone_id"], args["mode"],
                args["value"], args["strength"], args.get("locked_bone_ids", []),
                args.get("falloffs"),
            )
            return (), {"object_id": args["object_id"], "bone_id": args["bone_id"],
                        "mode": args["mode"], "edited_vertices": count}

        def edit_mirrored_skin_weights(scene: Scene, args: Mapping[str, Any]):
            binding = scene._object(args["object_id"]).skin_binding
            if binding is None or binding.skeleton_id != args["skeleton_id"]:
                raise OperationError("Mirrored painting requires an established binding to the selected skeleton")
            pairs = args["vertex_pairs"]
            if (not isinstance(pairs, list) or not pairs
                    or any(not isinstance(pair, list) or len(pair) != 2
                           or any(type(index) is not int for index in pair) for pair in pairs)):
                raise OperationError("Mirrored painting requires explicit matched vertex pairs")
            source, target = [pair[0] for pair in pairs], [pair[1] for pair in pairs]
            if (len(set(source)) != len(source) or len(set(target)) != len(target)
                    or set(source) & set(target) or any(a == b for a, b in pairs)):
                raise OperationError("Mirrored vertex matches must be unique, distinct and one-to-one")
            falloffs = args["falloffs"]
            if not isinstance(falloffs, list) or len(falloffs) != len(pairs):
                raise OperationError("Mirrored stroke falloffs must match the selected vertex pairs")
            options = {
                "mode": args["mode"], "value": args["value"], "strength": args["strength"],
                "locked_bone_ids": args.get("locked_bone_ids", []),
            }
            first = scene.edit_skin_weights(args["object_id"], source, args["bone_id"],
                                            falloffs=falloffs, **options)
            second = scene.edit_skin_weights(args["object_id"], target, args["mirror_bone_id"],
                                             falloffs=falloffs, **options)
            return (), {"object_id": args["object_id"], "source_vertices": first,
                        "mirrored_vertices": second, "bone_id": args["bone_id"],
                        "mirror_bone_id": args["mirror_bone_id"]}

        def restore_original_skin_weights(scene: Scene, args: Mapping[str, Any]):
            binding = scene._object(args["object_id"]).skin_binding
            if binding is None or binding.skeleton_id != args["skeleton_id"]:
                raise OperationError("Restore Original requires a confirmed binding to the selected skeleton")
            count = scene.restore_original_skin_weights(args["object_id"])
            return (), {"object_id": args["object_id"], "restored_vertices": count}

        def paste_skin_weights(scene: Scene, args: Mapping[str, Any]):
            binding = scene._object(args["object_id"]).skin_binding
            if binding is None or binding.skeleton_id != args["skeleton_id"]:
                raise OperationError("Weight paste requires the target mesh's established skeleton")
            count = scene.apply_skin_weight_rows(
                args["object_id"], args["vertex_weights"], policy=args.get("policy", "replace"),
                blend_amount=args.get("blend_amount", 1.0),
                locked_bone_ids=args.get("locked_bone_ids", []),
            )
            return (), {"object_id": args["object_id"], "pasted_vertices": count,
                        "policy": args.get("policy", "replace")}

        def apply_skin_weight_transfer(scene: Scene, args: Mapping[str, Any]):
            from .skin_transfer import commit_weight_transfer_rows

            count = commit_weight_transfer_rows(
                scene, source_id=args["source_id"], target_id=args["target_id"],
                method=args["method"], policy=args["policy"],
                maximum_distance=args["maximum_distance"],
                expected_fingerprint=args["expected_fingerprint"],
                vertex_weights=args["vertex_weights"],
                selected_vertices=args.get("selected_vertices"),
                exact_correspondence=args.get("exact_correspondence"),
                blend_amount=args.get("blend_amount", 0.5),
                influence_limit=args.get("influence_limit", 4),
                locked_bone_ids=args.get("locked_bone_ids", []),
            )
            return (), {"source_id": args["source_id"], "target_id": args["target_id"],
                        "method": args["method"], "policy": args["policy"],
                        "transferred_vertices": count,
                        "over_influence_vertices": sum(len(row) > args.get("influence_limit", 4)
                                                        for row in args["vertex_weights"].values())}

        def approve_clothing_binding_transfer(scene: Scene, args: Mapping[str, Any]):
            from .skin_transfer import commit_clothing_binding_transfer

            count = commit_clothing_binding_transfer(
                scene, source_id=args["source_id"], target_id=args["target_id"],
                skeleton_id=args["skeleton_id"], method=args["method"], policy=args["policy"],
                maximum_distance=args["maximum_distance"],
                expected_fingerprint=args["expected_fingerprint"],
                vertex_weights=args["vertex_weights"],
                selected_vertices=args.get("selected_vertices"),
                blend_amount=args.get("blend_amount", 0.5),
                influence_limit=args.get("influence_limit", 4),
                locked_bone_ids=args.get("locked_bone_ids", []),
            )
            return (), {"source_id": args["source_id"], "target_id": args["target_id"],
                        "skeleton_id": args["skeleton_id"], "transferred_vertices": count,
                        "binding_origin": "creator_approved_transfer"}

        def apply_ready_made_weights(scene: Scene, args: Mapping[str, Any]):
            from .ready_made_weights import apply_ready_made_weights as apply_weights

            details = apply_weights(
                scene, target_id=args["target_id"], body=args["body"],
                mode=args["mode"], feet=args["feet"],
                expected_fingerprint=args["expected_fingerprint"],
                vertex_weights=args["vertex_weights"], skeleton_id=args.get("skeleton_id"),
                garment=args.get("garment", "any"),
            )
            return (), details

        def approve_collada_geometry_transfer(scene: Scene, args: Mapping[str, Any]):
            from .skin_transfer import commit_collada_geometry_transfer

            count = commit_collada_geometry_transfer(
                scene, source_id=args["source_id"], target_id=args["target_id"],
                expected_fingerprint=args["expected_fingerprint"],
                vertex_weights=args["vertex_weights"], tolerance=args.get("tolerance", 1e-5),
            )
            return (), {"source_id": args["source_id"], "target_id": args["target_id"],
                        "transferred_vertices": count,
                        "binding_origin": "creator_approved_transfer",
                        "source": "explicitly reviewed DAE controller",
                        "blender_weight_map_ownership": "unchanged"}

        def auto_weight_mesh(scene: Scene, args: Mapping[str, Any]):
            binding = scene._object(args["object_id"]).skin_binding
            if binding is None or binding.skeleton_id != args["skeleton_id"]:
                raise OperationError("Selected mesh is not bound to this skeleton")
            count = scene.auto_weight_mesh(args["object_id"])
            return (), {"object_id": args["object_id"], "skeleton_id": args["skeleton_id"],
                        "weighted_vertices": count}

        def pose_bone_translation(scene: Scene, args: Mapping[str, Any]):
            rig = scene._skeleton(args["skeleton_id"])
            if args["object_ids"] != rig.bound_object_ids():
                raise OperationError("Pose operation must name all and only the skeleton's bound meshes")
            count = scene.pose_bone_translation(args["skeleton_id"], args["bone_id"],
                                                args["translation"])
            return (), {"skeleton_id": args["skeleton_id"], "bone_id": args["bone_id"],
                        "affected_vertices": count}

        def pose_bone_transform(scene: Scene, args: Mapping[str, Any]):
            rig = scene._skeleton(args["skeleton_id"])
            if args["object_ids"] != rig.bound_object_ids():
                raise OperationError("Pose operation must name all and only the skeleton's bound meshes")
            count = scene.pose_bone_transform(args["skeleton_id"], args["bone_id"],
                                              args["translation"], args["rotation_degrees"])
            return (), {"skeleton_id": args["skeleton_id"], "bone_id": args["bone_id"],
                        "affected_vertices": count}

        def set_avatar_shape(scene: Scene, args: Mapping[str, Any]):
            rig = scene._skeleton(args["skeleton_id"])
            if args["object_ids"] != rig.bound_object_ids():
                raise OperationError("Shape operation must name all and only the skeleton's bound meshes")
            count = scene.set_avatar_shape(args["skeleton_id"], args["values"], args["sex"],
                                           args.get("source_xml_b64"))
            return (), {"skeleton_id": args["skeleton_id"], "evaluated_vertices": count,
                        "reference": rig.avatar_shape_reference}

        def approve_viewer_collision_baseline(scene: Scene, args: Mapping[str, Any]):
            rig = scene._skeleton(args["skeleton_id"])
            if args["object_ids"] != rig.bound_object_ids():
                raise OperationError("Baseline review must name all and only the skeleton's bound meshes")
            report = scene.approve_viewer_collision_baseline(args["skeleton_id"], args["confirmation"])
            return (), {"skeleton_id": rig.id, "status": report["status"],
                        "reference": "secondlife-avatar_skeleton-6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7"}

        def set_animation_frame(scene: Scene, args: Mapping[str, Any]):
            count = scene.evaluate_animation_frame(args["clip_id"], args["frame"])
            return (), {"clip_id": args["clip_id"], "frame": args["frame"],
                        "deformed_vertices": count}

        def create_animation_clip(scene: Scene, args: Mapping[str, Any]):
            clip = scene.create_animation_clip(args["name"], args.get("frame_rate", 24.0),
                                               args.get("clip_id"))
            return (), {"clip_id": clip.id, "name": clip.name}

        def import_animation_clip(scene: Scene, args: Mapping[str, Any]):
            from .animation import AnimationClip
            try:
                clip = AnimationClip.from_dict(args["clip"])
            except (ValueError, TypeError, KeyError) as exc:
                raise OperationError(f"Imported animation clip is invalid: {exc}") from exc
            if clip.id in scene.animation_clips:
                raise OperationError("Imported animation clip ID already exists")
            target_ids = {curve.skeleton_id for curve in clip.curves}
            if len(target_ids) != 1 or not target_ids <= set(scene.skeletons):
                raise OperationError("Imported animation curves must target one existing skeleton")
            rig = scene.skeletons[next(iter(target_ids))]
            from .skeleton_compatibility import VIEWER_ANIMATION_PROFILE_ID
            if (clip.source != "secondlife_anim" or rig.profile_id != VIEWER_ANIMATION_PROFILE_ID
                    or clip.source_metadata.get("target_profile") != VIEWER_ANIMATION_PROFILE_ID):
                raise OperationError("Imported .anim clips must remain on the separate canonical Viewer target")
            scene.animation_clips[clip.id] = clip
            scene.active_animation_clip_id = clip.id
            scene.animation_frame = clip.frame_start
            return (), {"clip_id": clip.id, "name": clip.name,
                        "skeleton_id": next(iter(target_ids)),
                        "animated_joints": len({curve.bone_id for curve in clip.curves})}

        def key_bone_pose(scene: Scene, args: Mapping[str, Any]):
            count = scene.key_bone_pose(args["clip_id"], args["skeleton_id"],
                                        args["bone_id"], args["frame"])
            return (), {"clip_id": args["clip_id"], "bone_id": args["bone_id"],
                        "frame": args["frame"], "key_count": count}

        def set_animation_key_value(scene: Scene, args: Mapping[str, Any]):
            scene.set_animation_key_value(args["clip_id"], args["skeleton_id"], args["bone_id"],
                                          args["path"], args["component"], args["frame"], args["value"])
            return (), {"clip_id": args["clip_id"], "bone_id": args["bone_id"],
                        "frame": args["frame"]}

        def make_cloth(scene: Scene, args: Mapping[str, Any]):
            settings = scene.make_cloth(
                args["object_id"], pinned_vertices=args.get("pinned_vertices"),
                stiffness=args.get("stiffness", 0.8), damping=args.get("damping", 0.02),
                gravity=args.get("gravity", 9.81), floor_height=args.get("floor_height", 0.0),
            )
            return (), {"object_id": args["object_id"], **settings}

        def simulate_cloth(scene: Scene, args: Mapping[str, Any]):
            result = scene.simulate_cloth(args["object_id"], args.get("steps", 120))
            return (), result

        def transform_uv_map(scene: Scene, args: Mapping[str, Any]):
            scene.transform_uv_map(
                args["object_id"], args["map_name"],
                scale=args.get("scale", (1.0, 1.0)),
                rotation_degrees=args.get("rotation_degrees", 0.0),
                offset=args.get("offset", (0.0, 0.0)),
                center=args.get("center", (0.5, 0.5)),
            )
            return (), {"object_id": args["object_id"], "map_name": args["map_name"]}

        def set_active_uv_map(scene: Scene, args: Mapping[str, Any]):
            scene.set_active_uv_map(args["object_id"], args["map_name"])
            return (), {"object_id": args["object_id"], "map_name": args["map_name"]}

        def transform_uv_faces(scene: Scene, args: Mapping[str, Any]):
            scene.transform_uv_faces(
                args["object_id"], args["map_name"], args["face_indices"],
                scale=args.get("scale", (1.0, 1.0)),
                rotation_degrees=args.get("rotation_degrees", 0.0),
                offset=args.get("offset", (0.0, 0.0)),
                center=args.get("center", (0.5, 0.5)),
            )
            return (), {"object_id": args["object_id"], "map_name": args["map_name"],
                        "transformed_faces": len(args["face_indices"])}

        def set_uv_corner(scene: Scene, args: Mapping[str, Any]):
            scene.set_uv_corner(
                args["object_id"], args["map_name"], args["face_index"],
                args["corner_index"], args["coordinate"],
            )
            return (), {"object_id": args["object_id"], "map_name": args["map_name"],
                        "face_index": args["face_index"], "corner_index": args["corner_index"]}

        def select_uv_islands(scene: Scene, args: Mapping[str, Any]):
            faces = scene.select_uv_islands(
                args["object_id"], args["map_name"], args["face_indices"],
            )
            return (), {"object_id": args["object_id"], "map_name": args["map_name"],
                        "face_indices": faces, "selected_faces": len(faces)}

        def pack_uv_islands(scene: Scene, args: Mapping[str, Any]):
            result = scene.pack_uv_islands(
                args["object_id"], args["map_name"], args["face_indices"],
                args.get("padding", 0.02), args.get("allow_rotation", True),
            )
            return (), {"object_id": args["object_id"], "map_name": args["map_name"], **result}

        def set_crease(scene: Scene, args: Mapping[str, Any]):
            count = creases.set_creases(scene, args["object_id"], args["edges"], args["weight"])
            return (), {"object_id": args["object_id"], "creases": count}

        def select_creased_edges(scene: Scene, args: Mapping[str, Any]):
            edges = creases.select_creased(scene, args["object_id"])
            return (), {"object_id": args["object_id"], "edges": [list(edge) for edge in edges], "selected_count": len(edges)}

        def set_uv_seams(scene: Scene, args: Mapping[str, Any]):
            count = uv_layouts.set_seams(scene, args["object_id"], args["how"], args.get("edges", ()))
            return (), {"object_id": args["object_id"], "seams": count}

        def set_uv_layout(scene: Scene, args: Mapping[str, Any]):
            uv_layouts.set_layout(scene, args["object_id"], args["map_name"], args["uv_faces"])
            return (), {"object_id": args["object_id"], "map_name": args["map_name"]}

        def apply_uvw_map(scene: Scene, args: Mapping[str, Any]):
            name = uvw_map.apply(scene, args["object_id"], args["frame"])
            return (), {"object_id": args["object_id"], "map_name": name}

        def move_uvs(scene: Scene, args: Mapping[str, Any]):
            count = uv_layouts.move_uvs(scene, args["object_id"], args["map_name"], args["corners"], args["coordinates"])
            return (), {"object_id": args["object_id"], "map_name": args["map_name"], "moved_corners": count}

        def stitch_uv_edge(scene: Scene, args: Mapping[str, Any]):
            count = uv_layouts.stitch_edge(scene, args["object_id"], args["map_name"], args["edge"])
            return (), {"object_id": args["object_id"], "map_name": args["map_name"], "joined_edges": count}

        def set_ao_map(scene: Scene, args: Mapping[str, Any]):
            uv_layouts.set_ao_map(scene, args["object_id"], args["asset_id"])
            return (), {"object_id": args["object_id"]}

        def create_light(scene: Scene, args: Mapping[str, Any]):
            obj = lights.add(scene, args["kind"], args["name"], args.get("settings"))
            obj.position = tuple(args.get("position", obj.position))
            obj.rotation_degrees = tuple(args.get("rotation_degrees", obj.rotation_degrees))
            return (obj.id,), {"object_name": obj.name}

        def set_light(scene: Scene, args: Mapping[str, Any]):
            lights.set_light(scene, args["object_id"], args["settings"])
            return (), {"object_id": args["object_id"]}

        def aim_light(scene: Scene, args: Mapping[str, Any]):
            lights.aim(scene, args["object_id"], args["target"])
            return (), {"object_id": args["object_id"]}

        def set_background_light(scene: Scene, args: Mapping[str, Any]):
            scene.background_light = args["value"]
            return (), {"value": args["value"]}

        def paint_light(scene: Scene, args: Mapping[str, Any]):
            return (), {"object_id": args["object_id"],
                        "material_id": lights.paint(scene, args["object_id"], args["asset_id"], args.get("uv_faces"))}

        def remove_painted_light(scene: Scene, args: Mapping[str, Any]):
            lights.take_off(scene, args["object_id"])
            return (), {"object_id": args["object_id"]}

        def set_upload_models(scene: Scene, args: Mapping[str, Any]):
            upload_models.set_upload(scene, args["object_ids"], args["settings"])
            return (), {"object_ids": list(args["object_ids"])}

        def set_main_prim(scene: Scene, args: Mapping[str, Any]):
            main_prim.set_main(scene, args["object_id"], args["on"])
            return (), {"object_id": args["object_id"]}

        def set_active_object(scene: Scene, args: Mapping[str, Any]):
            scene.set_active(args["object_id"])
            return (), {"active_object_id": args["object_id"]}

        def select_objects(scene: Scene, args: Mapping[str, Any]):
            scene.set_object_selection(args["object_ids"], args["active_object_id"])
            return (), {"selected_object_ids": list(scene.selected_object_ids)}

        def select_components(scene: Scene, args: Mapping[str, Any]):
            scene.set_component_selection(args["object_id"], args["mode"], args["indices"])
            return (), {
                "object_id": args["object_id"],
                "mode": scene.selection_mode,
                "selected_count": len(args["indices"]),
            }

        def save_selection_set(scene: Scene, args: Mapping[str, Any]):
            scene.save_selection_set(args["name"])
            return (), {"name": args["name"], "mode": scene.selection_mode}

        def apply_selection_set(scene: Scene, args: Mapping[str, Any]):
            scene.apply_selection_set(args["name"])
            return (), {"name": args["name"], "mode": scene.selection_mode,
                        "selected_count": (len(scene.selected_object_ids) if scene.selection_mode == "object"
                                           else len(scene.selected_vertex_indices or scene.selected_edges
                                                    or scene.selected_face_indices))}

        def delete_selection_set(scene: Scene, args: Mapping[str, Any]):
            scene.delete_selection_set(args["name"])
            return (), {"name": args["name"]}

        def invert_selection(scene: Scene, args: Mapping[str, Any]):
            scene.invert_selection()
            return (), {"mode": scene.selection_mode,
                        "selected_count": (len(scene.selected_object_ids) if scene.selection_mode == "object"
                                           else len(scene.selected_vertex_indices or scene.selected_edges
                                                    or scene.selected_face_indices))}

        def select_connected_element(scene: Scene, args: Mapping[str, Any]):
            indices = scene.select_connected_element(args["object_id"], args["face_indices"])
            return (), {"object_id": args["object_id"], "face_indices": indices,
                        "selected_count": len(indices)}

        def select_edge_loop(scene: Scene, args: Mapping[str, Any]):
            edges = scene.select_edge_loop(args["object_id"], args["edges"])
            return (), {"object_id": args["object_id"], "edges": [list(edge) for edge in edges],
                        "selected_count": len(edges)}

        def select_edge_ring(scene: Scene, args: Mapping[str, Any]):
            edges = scene.select_edge_ring(args["object_id"], args["edges"])
            return (), {"object_id": args["object_id"], "edges": [list(edge) for edge in edges],
                        "selected_count": len(edges)}

        def select_face_row(scene: Scene, args: Mapping[str, Any]):
            faces = scene.select_face_row(args["object_id"], args["face_indices"], args["how"])
            return (), {"object_id": args["object_id"], "face_indices": faces, "selected_count": len(faces)}

        def grow_selection(scene: Scene, _args: Mapping[str, Any]):
            return (), {"selected_count": scene.resize_selection(True)}

        def shrink_selection(scene: Scene, _args: Mapping[str, Any]):
            return (), {"selected_count": scene.resize_selection(False)}

        def editable_mesh(scene: Scene, object_id: str):
            obj = scene._object(object_id)
            if obj.spline is not None or obj.group:
                raise SceneError(f"{obj.name} has no polygons to edit")
            if obj.skin_binding is not None or obj.unresolved_skin is not None or obj.collada_skin_controller is not None:
                raise SceneError(f"{obj.name} is attached to a skeleton, so its polygons can't change")
            if obj.cloth_settings is not None:
                raise SceneError(f"{obj.name} is cloth. Change its polygons before turning it into cloth")
            return obj.mesh

        def connect_edges(scene: Scene, args: Mapping[str, Any]):
            made = poly_tools.connect_edges(editable_mesh(scene, args["object_id"]), args["edges"],
                                            args.get("segments", 1), args.get("pinch", 0.0), args.get("slide", 0.0))
            scene.set_component_selection(args["object_id"], "edge", made)
            return (), {"object_id": args["object_id"], "edges": [list(edge) for edge in made]}

        def cut_polygons(scene: Scene, args: Mapping[str, Any]):
            level = scene.selection_mode if scene.component_object_id == args["object_id"] else "edge"
            made = cuts.cut(editable_mesh(scene, args["object_id"]), args["path"], args.get("closed", False))
            scene.set_component_selection(args["object_id"], level if level != "object" else "edge",
                                          made if level in ("edge", "object") else [])
            return (), {"object_id": args["object_id"], "edges": [list(edge) for edge in made]}

        def swift_loop(scene: Scene, args: Mapping[str, Any]):
            level = scene.selection_mode if scene.component_object_id == args["object_id"] else "edge"
            level = "edge" if level == "object" else level
            made = loops.swift_loop(editable_mesh(scene, args["object_id"]), args["edge"], args.get("part", 0.5))
            scene.set_component_selection(args["object_id"], level, made if level == "edge" else [])
            return (), {"object_id": args["object_id"], "edges": [list(edge) for edge in made]}

        def turn_edges(scene: Scene, args: Mapping[str, Any]):
            made, stuck = loops.turn_edges(editable_mesh(scene, args["object_id"]), args["edges"])
            scene.set_component_selection(args["object_id"], "edge", made)
            return (), {"object_id": args["object_id"], "edges": [list(edge) for edge in made], "not_turned": stuck}

        def split_edges(scene: Scene, args: Mapping[str, Any]):
            made = loops.split_edges(editable_mesh(scene, args["object_id"]), args["edges"])
            scene.set_component_selection(args["object_id"], "edge", made)
            return (), {"object_id": args["object_id"], "edges": [list(edge) for edge in made]}

        def create_polygon(scene: Scene, args: Mapping[str, Any]):
            level = scene.selection_mode if scene.component_object_id == args["object_id"] else "face"
            level = "face" if level == "object" else level
            made = loops.create_polygon(editable_mesh(scene, args["object_id"]), args["vertex_indices"])
            scene.set_component_selection(args["object_id"], level, [made] if level == "face" else [])
            return (), {"object_id": args["object_id"], "face": made}

        def adjust_loops(scene: Scene, args: Mapping[str, Any]):
            indices, places = loops.adjusted(scene._object(args["object_id"]).mesh, args["mode"], args["indices"],
                                             args["how"], object_world_matrix(scene, args["object_id"]))
            with preserved(scene, args["object_id"], args.get("preserve_uvs", False)):
                scene.set_component_positions(args["object_id"], indices, places)
            return (), {"object_id": args["object_id"], "moved_vertices": len(indices)}

        def connect_vertices(scene: Scene, args: Mapping[str, Any]):
            chosen = list(args["vertex_indices"])
            made = poly_tools.connect_vertices(editable_mesh(scene, args["object_id"]), chosen)
            scene.set_component_selection(args["object_id"], "vertex", chosen)
            return (), {"object_id": args["object_id"], "edges": [list(edge) for edge in made]}

        def target_weld(scene: Scene, args: Mapping[str, Any]):
            mesh = editable_mesh(scene, args["object_id"])
            if isinstance(args["source"], (list, tuple)):
                edge = poly_tools.target_weld_edges(mesh, args["source"], args["target"])
                scene.set_component_selection(args["object_id"], "edge", [edge])
                return (), {"object_id": args["object_id"], "edge": list(edge)}
            left = poly_tools.target_weld(mesh, args["source"], args["target"])
            scene.set_component_selection(args["object_id"], "vertex", [left])
            return (), {"object_id": args["object_id"], "vertex": left}

        def collapse_selection(scene: Scene, args: Mapping[str, Any]):
            left = poly_tools.collapse(editable_mesh(scene, args["object_id"]), args["mode"], args["indices"])
            scene.set_component_selection(args["object_id"], args["mode"], left if args["mode"] == "vertex" else [])
            return (), {"object_id": args["object_id"], "vertices": left}

        def remove_selection(scene: Scene, args: Mapping[str, Any]):
            from .poly_remove import remove
            count = remove(editable_mesh(scene, args["object_id"]), args["mode"], args["indices"],
                           args.get("keep_points", False))
            scene.set_component_selection(args["object_id"], args["mode"], [])
            return (), {"object_id": args["object_id"], "removed": count}

        def make_planar(scene: Scene, args: Mapping[str, Any]):
            indices, places = poly_tools.planar(scene._object(args["object_id"]).mesh, args["mode"], args["indices"],
                                                args.get("axis"))
            with preserved(scene, args["object_id"], args.get("preserve_uvs", False)):
                scene.set_component_positions(args["object_id"], indices, places)
            return (), {"object_id": args["object_id"], "moved_vertices": len(indices)}

        def relax_mesh(scene: Scene, args: Mapping[str, Any]):
            indices, places = poly_tools.relaxed(
                scene._object(args["object_id"]).mesh, args["vertex_indices"], args.get("amount", 0.5),
                args.get("iterations", 1), args.get("hold_boundary", True))
            with preserved(scene, args["object_id"], args.get("preserve_uvs", False)):
                scene.set_component_positions(args["object_id"], indices, places)
            return (), {"object_id": args["object_id"], "moved_vertices": len(indices)}

        def select_open_boundaries(scene: Scene, args: Mapping[str, Any]):
            edges = scene.select_open_boundary_edges(args["object_id"])
            return (), {"object_id": args["object_id"],
                        "edges": [list(edge) for edge in edges], "selected_count": len(edges)}

        def parent(scene: Scene, args: Mapping[str, Any]):
            exact = scene.set_parent(args["object_id"], args["parent_id"], keep_world=True)
            groups.drop_empty(scene)
            return (), {"object_id": args["object_id"], "parent_id": args["parent_id"],
                        "shape_kept": exact}

        def rename(scene: Scene, args: Mapping[str, Any]):
            obj = scene._object(args["object_id"])
            name = args["name"]
            if not isinstance(name, str) or not name.strip() or len(name.strip()) > 512:
                raise OperationError("Object name must contain 1-512 characters")
            obj.name = name.strip()
            return (), {"object_id": obj.id, "name": obj.name}

        def assign_material(scene: Scene, args: Mapping[str, Any]):
            obj = scene._object(args["object_id"])
            material_id = args["material_id"]
            if material_id is not None and material_id not in scene.materials:
                raise OperationError(f"Unknown material: {material_id}")
            for item in groups.contents_of(scene, [obj.id]):  # a group passes it on to what is in it
                scene.objects[item].material_id = material_id
            return (), {"object_id": obj.id, "material_id": material_id}

        def assign_face_material(scene: Scene, args: Mapping[str, Any]):
            scene.assign_face_material(
                args["object_id"], args["face_indices"], args["material_id"]
            )
            return (), {
                "object_id": args["object_id"],
                "material_id": args["material_id"],
                "assigned_faces": len(args["face_indices"]),
            }

        def duplicate_object(scene: Scene, args: Mapping[str, Any]):
            if scene._object(args["object_id"]).group or len(walls.together(scene, [args["object_id"]])) > 1:
                made = scene.copy_objects([args["object_id"]], 1, "move", args.get("offset", (0, 0, 0)))
                obj = scene.objects[scene.active_object_id]
                obj.name = args["name"]
                return tuple(made), {"source_object_id": args["object_id"], "object_name": obj.name}
            obj = scene.duplicate_object(args["object_id"], args["name"], args.get("offset", (0, 0, 0)))
            return (obj.id,), {"source_object_id": args["object_id"], "object_name": obj.name}

        def delete_object(scene: Scene, args: Mapping[str, Any]):
            scene.delete_object(args["object_id"])
            return (), {"deleted_object_id": args["object_id"]}

        def delete_objects(scene: Scene, args: Mapping[str, Any]):
            object_ids = args["object_ids"]
            if not isinstance(object_ids, list) or any(not isinstance(item, str) for item in object_ids):
                raise OperationError("Deleting requires a list of object IDs")
            return (), {"deleted_count": scene.delete_objects(object_ids)}

        def set_objects_hidden(scene: Scene, args: Mapping[str, Any]):
            object_ids = args["object_ids"]
            hidden = args["hidden"]
            if (not isinstance(object_ids, list) or any(not isinstance(item, str) for item in object_ids)
                    or type(hidden) is not bool):
                raise OperationError("Visibility changes require object IDs and a boolean hidden state")
            if len(set(object_ids)) != len(object_ids):
                raise OperationError("Visibility change contains duplicate object IDs")
            for object_id in object_ids:
                scene._object(object_id).hidden = hidden
            return (), {"object_ids": list(object_ids), "hidden": hidden}

        def isolate_objects(scene: Scene, args: Mapping[str, Any]):
            object_ids = args["object_ids"]
            if (not isinstance(object_ids, list) or not object_ids
                    or any(not isinstance(item, str) for item in object_ids)):
                raise OperationError("Isolate requires at least one selected object")
            if len(set(object_ids)) != len(object_ids):
                raise OperationError("Isolate selection contains duplicate object IDs")
            for object_id in object_ids:
                scene._object(object_id)
            selected = set(walls.together(scene, object_ids))
            for object_id in object_ids:
                parent_id = scene.objects[object_id].parent_id
                while parent_id is not None:
                    selected.add(parent_id)
                    parent_id = scene.objects[parent_id].parent_id
            if scene.isolated is None:  # isolating within an isolated selection still leads back to the start
                scene.isolated = sorted(obj.id for obj in scene.objects.values() if obj.hidden)
            for obj in scene.objects.values():
                obj.hidden = obj.id not in selected
            return (), {"visible_object_ids": sorted(selected), "hidden_count": len(scene.objects) - len(selected)}

        def end_isolate(scene: Scene, _args: Mapping[str, Any]):
            if scene.isolated is None:
                raise OperationError("Nothing is isolated")
            for obj in scene.objects.values():
                obj.hidden = obj.id in scene.isolated
            scene.isolated = None
            return (), {"hidden_count": sum(obj.hidden for obj in scene.objects.values())}

        def unhide_all(scene: Scene, _args: Mapping[str, Any]):
            changed = 0
            scene.isolated = None
            for obj in scene.objects.values():
                if obj.hidden:
                    changed += 1
                    obj.hidden = False
            layers.show_all(scene)
            return (), {"revealed_count": changed}

        def object_list(args: Mapping[str, Any]) -> list[str]:
            object_ids = args.get("object_ids", [])
            if (not isinstance(object_ids, (list, tuple)) or any(not isinstance(item, str) for item in object_ids)
                    or len(set(object_ids)) != len(object_ids)):
                raise OperationError("Objects must be a list of different object IDs")
            return list(object_ids)

        def set_objects_frozen(scene: Scene, args: Mapping[str, Any]):
            layers.set_frozen(scene, object_list(args), args["frozen"])
            return (), {"object_ids": object_list(args), "frozen": args["frozen"]}

        def unfreeze_all(scene: Scene, _args: Mapping[str, Any]):
            return (), {"unfrozen_count": layers.unfreeze_all(scene)}

        def add_layer(scene: Scene, args: Mapping[str, Any]):
            made = layers.make(scene, args.get("name"), object_list(args), args.get("layer_id"))
            return (), {"layer_id": made.id, "name": made.name}

        def change_layer(scene: Scene, args: Mapping[str, Any]):
            return (), {"layer_id": layers.change(scene, args["layer_id"], args["settings"]).id}

        def delete_layer(scene: Scene, args: Mapping[str, Any]):
            return (), {"layer_id": args["layer_id"], "moved_count": layers.delete(scene, args["layer_id"])}

        def move_to_layer(scene: Scene, args: Mapping[str, Any]):
            return (), {"layer_id": args["layer_id"],
                        "moved_count": layers.move(scene, object_list(args), args["layer_id"])}

        def paste_objects(scene: Scene, args: Mapping[str, Any]):
            made, unbound = clipboard.put(scene, args["clip"], args.get("turn", 1))
            return tuple(made), {"pasted_count": len(scene.selected_object_ids), "unbound": unbound}

        def drop_to_ground(scene: Scene, args: Mapping[str, Any]):
            return (), {"moved": clipboard.drop_to_ground(scene, object_list(args))}

        def repair_meshes(scene: Scene, args: Mapping[str, Any]):
            done: dict[str, int] = {}
            for object_id in object_list(args):
                found = mesh_check.repair(editable_mesh(scene, object_id))
                for kind, number in found.items():
                    done[kind] = done.get(kind, 0) + number
                if found and scene.component_object_id == object_id and scene.selection_mode != "object":
                    scene.set_component_selection(object_id, scene.selection_mode, [])
            return (), {"repaired": {kind: done[kind] for kind in mesh_check.MENDED if kind in done}}

        def close_holes(scene: Scene, args: Mapping[str, Any]):
            object_ids, holes = object_list(args), args["holes"]
            if not isinstance(holes, (list, tuple)) or len(holes) != len(object_ids):
                raise OperationError("Give the holes of every object")
            closed, reasons = 0, []
            for object_id, edges in zip(object_ids, holes):
                _made, why = mesh_check.close_holes(editable_mesh(scene, object_id), edges)
                closed += len(edges) - len(why)
                reasons += why
            if reasons and not closed:
                raise OperationError(reasons[0])
            return (), {"closed": closed, "reasons": reasons}

        def align_objects(scene: Scene, args: Mapping[str, Any]):
            from .viewport_render import object_bounds, translate_object_world

            object_ids = args["object_ids"]
            reference_id = args["reference_id"]
            axes = args["axes"]
            anchor = args["anchor"]
            if not isinstance(object_ids, list) or not object_ids or len(object_ids) > 256:
                raise OperationError("Choose 1-256 target objects to align")
            if any(not isinstance(object_id, str) for object_id in object_ids):
                raise OperationError("Alignment target IDs must be strings")
            if len(set(object_ids)) != len(object_ids) or any(object_id not in scene.objects for object_id in object_ids):
                raise OperationError("Alignment targets must be unique objects in the current scene")
            if reference_id not in scene.objects or reference_id in object_ids:
                raise OperationError("The active reference object must exist and not be an alignment target")
            if (not isinstance(axes, list) or not axes
                    or any(type(axis) is not int or axis not in (0, 1, 2) for axis in axes)
                    or len(set(axes)) != len(axes)):
                raise OperationError("Choose one or more unique world axes for alignment")
            if anchor not in {"minimum", "center", "maximum"}:
                raise OperationError("Alignment anchor must be minimum, center, or maximum")

            selected = set(object_ids)
            for object_id in object_ids:
                parent_id = scene.objects[object_id].parent_id
                while parent_id is not None:
                    if parent_id in selected or parent_id == reference_id:
                        raise OperationError("An alignment target cannot contain another target or the reference object")
                    parent_id = scene.objects[parent_id].parent_id
            parent_id = scene.objects[reference_id].parent_id
            while parent_id is not None:
                if parent_id in selected:
                    raise OperationError("An alignment target cannot be an ancestor of the reference object")
                parent_id = scene.objects[parent_id].parent_id

            reference_bounds = object_bounds(scene, reference_id)
            target_bounds = {object_id: object_bounds(scene, object_id) for object_id in object_ids}
            anchor_index = {"minimum": 0, "center": None, "maximum": 1}[anchor]

            def value(bounds, axis):
                low, high = bounds[0][axis], bounds[1][axis]
                return (low + high) * 0.5 if anchor_index is None else bounds[anchor_index][axis]

            moved = {}
            for object_id in object_ids:
                delta = [0.0, 0.0, 0.0]
                for axis in axes:
                    delta[axis] = value(reference_bounds, axis) - value(target_bounds[object_id], axis)
                translate_object_world(scene, object_id, tuple(delta))
                moved[object_id] = delta
            return (), {"reference_id": reference_id, "anchor": anchor, "axes": axes, "world_deltas": moved}

        def distribute_objects(scene: Scene, args: Mapping[str, Any]):
            from .viewport_render import object_bounds, translate_object_world

            object_ids = args["object_ids"]
            axis = args["axis"]
            anchor = args["anchor"]
            if not isinstance(object_ids, list) or len(object_ids) < 3 or len(object_ids) > 256:
                raise OperationError("Select at least three objects to distribute evenly")
            if any(not isinstance(object_id, str) for object_id in object_ids):
                raise OperationError("Distribution target IDs must be strings")
            if len(set(object_ids)) != len(object_ids) or any(object_id not in scene.objects for object_id in object_ids):
                raise OperationError("Distribution targets must be unique objects in the current scene")
            if type(axis) is not int or axis not in (0, 1, 2):
                raise OperationError("Choose one world axis for distribution")
            if anchor not in {"minimum", "center", "maximum"}:
                raise OperationError("Distribution anchor must be minimum, center, or maximum")

            selected = set(object_ids)
            for object_id in object_ids:
                parent_id = scene.objects[object_id].parent_id
                while parent_id is not None:
                    if parent_id in selected:
                        raise OperationError("A distribution selection cannot contain both a parent and its child")
                    parent_id = scene.objects[parent_id].parent_id

            bounds = {object_id: object_bounds(scene, object_id) for object_id in object_ids}
            anchor_index = {"minimum": 0, "center": None, "maximum": 1}[anchor]

            def coordinate(object_id):
                low, high = bounds[object_id][0][axis], bounds[object_id][1][axis]
                return (low + high) * 0.5 if anchor_index is None else bounds[object_id][anchor_index][axis]

            ordered = sorted(object_ids, key=lambda object_id: (coordinate(object_id), object_id))
            first, last = coordinate(ordered[0]), coordinate(ordered[-1])
            if last - first <= 1e-12:
                raise OperationError("The outer selected objects have the same anchor; move them apart first")
            step = (last - first) / (len(ordered) - 1)
            moved = {}
            for index, object_id in enumerate(ordered[1:-1], start=1):
                delta = (index * step) - (coordinate(object_id) - first)
                world_delta = [0.0, 0.0, 0.0]
                world_delta[axis] = delta
                translate_object_world(scene, object_id, tuple(world_delta))
                moved[object_id] = world_delta
            return (), {"axis": axis, "anchor": anchor, "fixed_endpoints": [ordered[0], ordered[-1]],
                        "world_deltas": moved}

        for operation_id, required, optional, handler, targets in (
            ("create_box", {"name", "dimensions"}, set(), create_box, ()),
            ("create_plane", {"name", "width", "depth"}, set(), create_plane, ()),
            ("create_shape", {"kind", "name", "settings"}, {"position", "rotation_degrees", "roof"}, create_shape, ()),
            ("wall_spline", {"object_id"}, {*line_models.DEFAULTS["wall"]} - {"openings", "direction"},
             wall_spline, ("object_id",)),
            ("railing_spline", {"object_id"}, {*railings.DEFAULTS} - {"direction"}, railing_spline, ("object_id",)),
            ("roof_spline", {"object_id"}, {*roofs.DEFAULTS, "follow"} - {"direction", "outline"}, roof_spline, ("object_id",)),
            ("create_roof", {"wall_id", "name"}, {"settings"}, create_roof, ("wall_id",)),
            ("create_opening", {"wall_id", "kind", "name", "settings", "part", "along", "bottom"}, {"side"},
             create_opening, ("wall_id",)),
            ("slide_opening", {"object_id", "wall_id", "part", "along", "bottom"}, {"side"},
             slide_opening, ("object_id", "wall_id")),
            ("separate_leaves", {"object_id"}, set(), separate_leaves, ("object_id",)),
            ("create_spline", {"name", "points"}, {"closed", "steps", "position", "rotation_degrees", "wall", "railing"},
             create_spline, ()),
            ("set_spline_point_type", {"object_id", "points", "type"}, set(), set_spline_point_type, ("object_id",)),
            ("set_spline_handles", {"object_id", "point", "incoming", "outgoing"}, {"free"},
             set_spline_handles, ("object_id",)),
            ("insert_spline_point", {"object_id", "segment", "amount"}, set(), insert_spline_point, ("object_id",)),
            ("delete_spline_points", {"object_id", "points"}, set(), delete_spline_points, ("object_id",)),
            ("fillet_spline_points", {"object_id", "points", "radius"}, set(), fillet_spline_points, ("object_id",)),
            ("break_spline", {"object_id", "points"}, set(), break_spline, ("object_id",)),
            ("trim_spline", {"object_id", "segment", "amount"}, set(), trim_spline, ("object_id",)),
            ("weld_spline_ends", {"object_id", "point", "other_id", "other_point"}, {"keep_id"}, weld_spline_ends,
             ("object_id", "other_id")),
            ("weld_touching_ends", {"object_id"}, {"distance"}, weld_touching_ends, ("object_id",)),
            ("add_reference_picture", {"name", "asset_id", "side", "aspect"}, {"picture_id"}, add_reference_picture, ()),
            ("change_reference_picture", {"picture_id", "settings"}, set(), change_reference_picture, ()),
            ("remove_reference_picture", {"picture_id"}, set(), remove_reference_picture, ()),
            ("set_spline_closed", {"object_id", "closed"}, {"points"}, set_spline_closed, ("object_id",)),
            ("set_spline_steps", {"object_id", "steps"}, set(), set_spline_steps, ("object_id",)),
            ("extrude_spline", {"object_id", "amount"}, {"segments", "cap_start", "cap_end"},
             extrude_spline, ("object_id",)),
            ("lathe_spline", {"object_id"}, {"degrees", "segments", "align", "direction", "axis", "flip",
                                             "cap_start", "cap_end"}, lathe_spline, ("object_id",)),
            ("sweep_spline", {"object_id"}, {"section_id", *line_models.DEFAULTS["sweep"]} - {"shape", "direction"},
             sweep_spline, ("object_id",)),
            ("loft_spline", {"object_id"}, {"section_id", "index", "place", "scale", "angle", "remove",
                                            *line_models.DEFAULTS["loft"]} - {"shapes", "direction", "mirror"},
             loft_spline, ("object_id",)),
            ("deform_object", {"object_id", "kind"},
             {"modifier_id", "new", "align", *(name for values in deforms.DEFAULTS.values() for name in values)} - {"turn"},
             deform_object, ("object_id",)),
            ("slice_object", {"object_id"}, {"modifier_id", "new", "align", "enabled", "axis", "kind", "cap", "tilt", "center"},
             slice_object, ("object_id",)),
            ("symmetry_object", {"object_id"}, {"modifier_id", "new", "align", "enabled", "axis", "flip", "slice", "weld",
                                                "threshold", "center"}, symmetry_object, ("object_id",)),
            ("ffd_object", {"object_id"}, {"size", "modifier_id", "new", "offsets", "reset", "outside", "enabled"},
             ffd_object, ("object_id",)),
            ("mirror_objects", {"object_ids"}, {"axis", "offset", "clone", "directions", "center"}, mirror_objects, ()),
            ("array_objects", {"object_ids", "kind"},
             {"directions", *(name for values in arrays.DEFAULTS.values() for name in values)}, array_objects, ()),
            ("convert_to_editable_poly", {"object_id"}, set(), convert_to_editable_poly, ("object_id",)),
            ("add_edit_poly", {"object_id"}, set(), add_edit_poly, ("object_id",)),
            ("open_modifier", {"object_id"}, {"modifier_id"}, open_modifier, ("object_id",)),
            ("change_stack", {"object_id", "items"}, set(), change_stack, ("object_id",)),
            ("collapse_modifiers", {"object_id"}, {"modifier_id"}, collapse_modifiers, ("object_id",)),
            ("set_shape", {"object_id", "settings"}, set(), set_shape, ("object_id",)),
            ("set_smoothing", {"object_ids", "mode"}, {"angle", "face_indices"}, set_smoothing, ()),
            ("toggle_smoothing_group", {"object_id", "face_indices", "group", "on"}, set(),
             toggle_smoothing_group, ("object_id",)),
            ("copy_objects", {"object_ids", "count"}, {"change", "value", "name"}, copy_objects, ()),
            ("create_cloth_sheet", {"name", "width", "depth"}, {"segments", "height"}, create_cloth_sheet, ()),
            ("create_cylinder", {"name", "radius", "depth"}, {"segments"}, create_cylinder, ()),
            ("create_cone", {"name", "radius", "depth"}, {"segments"}, create_cone, ()),
            ("create_torus", {"name", "major_radius", "minor_radius"}, {"major_segments", "minor_segments"}, create_torus, ()),
            ("create_capsule", {"name", "radius", "height"}, {"segments", "hemisphere_rings"}, create_capsule, ()),
            ("create_sphere", {"name", "radius"}, {"segments", "rings"}, create_sphere, ()),
            ("create_custom_mesh", {"name", "vertices", "faces"},
             {"uv_maps", "active_uv_map", "face_smoothing"}, create_custom_mesh, ()),
            ("create_line", {"name", "points", "radius"}, {"sides"}, create_line, ()),
            ("move_object", {"object_id", "delta"}, set(), move, ("object_id",)),
            ("move_object_world", {"object_id", "delta"}, set(), move_world, ("object_id",)),
            ("rotate_object", {"object_id", "delta_degrees"}, {"local"}, rotate, ("object_id",)),
            ("rotate_object_world", {"object_id", "turn"}, set(), rotate_world, ("object_id",)),
            ("group_objects", {"object_ids"}, {"name"}, group_objects, ()),
            ("ungroup_objects", {"object_ids"}, set(), ungroup_objects, ("object_ids",)),
            ("set_group_open", {"object_ids", "open"}, set(), set_group_open, ()),
            ("add_to_group", {"object_ids", "group_id"}, set(), add_to_group, ()),
            ("remove_from_group", {"object_ids"}, set(), remove_from_group, ()),
            ("attach_objects", {"target_id", "object_ids"}, set(), attach_objects, ("target_id", "object_ids")),
            ("detach_faces", {"object_id", "face_indices"}, {
                "name", "keep_original", "to_element", "vertex_indices", "positions"},
             detach_faces, ("object_id",)),
            ("separate_pieces", {"object_id"}, set(), separate_pieces, ("object_id",)),
            ("set_pivot", {"object_id", "action"}, {"value"}, change_pivot, ("object_id",)),
            ("scale_object", {"object_id", "factors"}, set(), scale, ("object_id",)),
            ("set_object_modifiers", {"object_id", "modifiers"}, set(), set_modifiers, ("object_id",)),
            ("move_vertex", {"object_id", "vertex_index", "delta"}, set(), move_vertex, ("object_id",)),
            ("move_vertices", {"object_id", "vertex_indices", "delta"}, {"preserve_uvs"}, move_vertices, ("object_id",)),
            ("apply_clothing_fit_geometry", {"object_id", "vertex_indices", "positions", "expected_fingerprint"},
             {"reference_body_id"}, apply_clothing_fit_geometry, ("object_id", "reference_body_id")),
            ("set_component_positions", {"object_id", "vertex_indices", "positions"}, {"preserve_uvs"},
             set_component_positions, ("object_id",)),
            ("move_edges", {"object_id", "edges", "delta"}, {"preserve_uvs"}, move_edges, ("object_id",)),
            ("transform_vertices", {"object_id", "vertex_indices"},
             {"scale_factors", "rotation_degrees", "preserve_uvs"}, transform_vertices, ("object_id",)),
            ("transform_edges", {"object_id", "edges"},
             {"scale_factors", "rotation_degrees", "preserve_uvs"}, transform_edges, ("object_id",)),
            ("weld_vertices", {"object_id", "distance"}, set(), weld_vertices, ("object_id",)),
            ("merge_vertices", {"object_id", "vertex_indices"}, set(), merge_vertices, ("object_id",)),
            ("extrude_face", {"object_id", "face_index", "distance"}, set(), extrude_face, ("object_id",)),
            ("extrude_faces", {"object_id", "face_indices", "distance"}, set(), extrude_faces, ("object_id",)),
            ("inset_face", {"object_id", "face_index", "amount"}, set(), inset_face, ("object_id",)),
            ("extrude_along_spline", {"object_id", "face_indices", "path_id"}, set(ALONG_SETTINGS),
             extrude_along_spline, ("object_id",)),
            ("bevel_faces", {"object_id", "face_indices", "height"}, {"outline", "separate"}, bevel_faces, ("object_id",)),
            ("triangulate_faces", {"object_id", "face_indices"}, set(), triangulate_faces, ("object_id",)),
            ("solidify_mesh", {"object_id", "thickness"}, set(), solidify_mesh, ("object_id",)),
            ("bevel_mesh", {"object_id", "width"}, {"segments"}, bevel_mesh, ("object_id",)),
            ("bevel_selected_edges", {"object_id", "edges", "width"}, {"segments", "depth"},
             bevel_selected_edges, ("object_id",)),
            ("boolean_mesh", {"target_id", "cutter_id", "operation"}, {"remove_cutter"},
             boolean_mesh, ("target_id",)),
            ("delete_mesh_faces", {"object_id", "face_indices"}, set(), delete_mesh_faces, ("object_id",)),
            ("delete_mesh_vertices", {"object_id", "vertex_indices"}, set(), delete_mesh_vertices, ("object_id",)),
            ("fill_mesh_boundary", {"object_id", "edges"}, set(), fill_mesh_boundary, ("object_id",)),
            ("bridge_mesh_boundaries", {"object_id", "edges"}, set(), bridge_mesh_boundaries, ("object_id",)),
            ("extrude_boundary_edges", {"object_id", "edges", "delta"}, set(), extrude_boundary_edges, ("object_id",)),
            ("subdivide_edges", {"object_id", "edges", "segments"}, set(), subdivide_edges, ("object_id",)),
            ("knife_cut_face", {"object_id", "face_index", "first_edge_index", "first_factor",
                                 "second_edge_index", "second_factor"}, set(), knife_cut_face, ("object_id",)),
            ("loop_cut", {"object_id", "seed_edges"}, {"factor"}, loop_cut, ("object_id",)),
            ("unify_normals", {"object_id"}, set(), unify_normals, ("object_id",)),
            ("flip_face_winding", {"object_id", "face_indices"}, set(), flip_face_winding, ("object_id",)),
            ("create_planar_uv_map", {"object_id", "map_name"}, {"axis", "projection"}, create_uv_map, ("object_id",)),
            ("create_material", {"name"}, {"diffuse_color", "material_id"}, create_material, ()),
            ("create_skeleton", {"name"}, {"skeleton_id"}, create_skeleton, ()),
            ("create_avatar_skeleton", {"name"}, set(), create_avatar_skeleton, ()),
            ("create_viewer_animation_target", set(), {"name"}, create_viewer_animation_target, ()),
            ("create_viewer_arm_raise_clip", {"skeleton_id"}, {"name"}, create_viewer_arm_raise_clip,
             ("skeleton_id",)),
            ("create_viewer_walk_clip", {"skeleton_id"}, {"name"}, create_viewer_walk_clip,
             ("skeleton_id",)),
            ("add_bone", {"skeleton_id", "name", "head", "tail"}, {"parent_id", "bone_id"},
             add_bone, ("skeleton_id",)),
            ("bind_mesh_to_skeleton", {"object_id", "skeleton_id"}, set(), bind_mesh,
             ("object_id", "skeleton_id")),
            ("resolve_imported_skin", {"object_id", "skeleton_id", "group_map_index", "bone_ids",
                                        "expected_fingerprint"},
             set(), resolve_imported_skin, ("object_id", "skeleton_id")),
            ("set_collada_bind_override", {"object_id", "skeleton_id", "joint_name", "matrix_values",
                                             "expected_fingerprint"}, set(), set_collada_bind_override,
             ("object_id", "skeleton_id")),
            ("clear_collada_bind_overrides", {"object_id", "skeleton_id", "expected_fingerprint"},
             set(), clear_collada_bind_overrides, ("object_id", "skeleton_id")),
            ("reset_collada_bind_override_joint", {"object_id", "skeleton_id", "joint_name",
                                                     "expected_fingerprint"}, set(),
             reset_collada_bind_override_joint, ("object_id", "skeleton_id")),
            ("approve_collada_bind_override", {"object_id", "skeleton_id", "expected_override_fingerprint"},
             set(), approve_collada_bind_override, ("object_id", "skeleton_id")),
            ("resolve_imported_skin_batch", {"skeleton_id", "assignments", "object_ids", "confirmed"},
             set(), resolve_imported_skin_batch, ("skeleton_id", "object_ids")),
            ("reject_imported_skin_candidate", {"object_id", "skeleton_id", "group_map_index",
                                                 "bone_ids", "expected_fingerprint"},
             set(), reject_imported_skin_candidate, ("object_id", "skeleton_id")),
            ("return_imported_skin_to_unresolved", {"object_id", "skeleton_id"},
             set(), return_imported_skin_to_unresolved, ("object_id", "skeleton_id")),
            ("unbind_mesh_from_skeleton", {"object_id", "skeleton_id"}, set(), unbind_mesh,
             ("object_id", "skeleton_id")),
            ("set_vertex_bone_weight", {"object_id", "skeleton_id", "bone_id", "vertex_indices", "weight"},
             set(), set_vertex_weight, ("object_id", "skeleton_id")),
            ("edit_skin_weights", {"object_id", "skeleton_id", "bone_id", "vertex_indices", "mode",
                                    "value", "strength"}, {"locked_bone_ids", "falloffs"}, edit_skin_weights,
             ("object_id", "skeleton_id")),
            ("edit_mirrored_skin_weights",
             {"object_id", "skeleton_id", "bone_id", "mirror_bone_id", "vertex_pairs", "falloffs",
              "mode", "value", "strength"}, {"locked_bone_ids"}, edit_mirrored_skin_weights,
             ("object_id", "skeleton_id")),
            ("restore_original_skin_weights", {"object_id", "skeleton_id"}, set(),
             restore_original_skin_weights, ("object_id", "skeleton_id")),
            ("paste_skin_weights", {"object_id", "skeleton_id", "vertex_weights"},
             {"policy", "blend_amount", "locked_bone_ids"}, paste_skin_weights, ("object_id", "skeleton_id")),
            ("apply_skin_weight_transfer",
             {"source_id", "target_id", "method", "policy", "maximum_distance",
              "expected_fingerprint", "vertex_weights"},
             {"selected_vertices", "exact_correspondence", "blend_amount", "influence_limit", "locked_bone_ids"},
             apply_skin_weight_transfer, ("target_id",)),
            ("approve_clothing_binding_transfer",
             {"source_id", "target_id", "skeleton_id", "method", "policy", "maximum_distance",
              "expected_fingerprint", "vertex_weights"},
             {"selected_vertices", "blend_amount", "influence_limit", "locked_bone_ids"},
             approve_clothing_binding_transfer, ("target_id", "skeleton_id")),
            ("apply_ready_made_weights",
             {"target_id", "body", "mode", "feet", "expected_fingerprint", "vertex_weights"},
             {"skeleton_id", "garment"}, apply_ready_made_weights, ("target_id",)),
            ("approve_collada_geometry_transfer",
             {"source_id", "target_id", "expected_fingerprint", "vertex_weights"},
             {"tolerance"}, approve_collada_geometry_transfer, ("target_id",)),
            ("auto_weight_mesh", {"object_id", "skeleton_id"}, set(), auto_weight_mesh,
             ("object_id", "skeleton_id")),
            ("pose_bone_translation", {"skeleton_id", "bone_id", "translation", "object_ids"},
             set(), pose_bone_translation, ("skeleton_id", "object_ids")),
            ("pose_bone_transform", {"skeleton_id", "bone_id", "translation", "rotation_degrees", "object_ids"},
             set(), pose_bone_transform, ("skeleton_id", "object_ids")),
            ("set_avatar_shape", {"skeleton_id", "values", "sex", "object_ids"},
             {"source_xml_b64"}, set_avatar_shape, ("skeleton_id", "object_ids")),
            ("approve_viewer_collision_baseline",
             {"skeleton_id", "object_ids", "confirmation"}, set(),
             approve_viewer_collision_baseline, ("skeleton_id", "object_ids")),
            ("set_animation_frame", {"clip_id", "frame"}, set(), set_animation_frame, ("clip_id",)),
            ("create_animation_clip", {"name"}, {"frame_rate", "clip_id"}, create_animation_clip, ()),
            ("import_animation_clip", {"clip"}, set(), import_animation_clip, ()),
            ("key_bone_pose", {"clip_id", "skeleton_id", "bone_id", "frame"}, set(), key_bone_pose,
             ("skeleton_id",)),
            ("set_animation_key_value", {"clip_id", "skeleton_id", "bone_id", "path", "component", "frame", "value"},
             set(), set_animation_key_value, ("skeleton_id",)),
            ("set_material_color", {"material_id", "diffuse_color"}, set(), set_material_color, ("material_id",)),
            ("set_material_map", {"material_id", "role", "asset_id"}, set(), set_material_map, ("material_id",)),
            ("make_cloth", {"object_id"}, {"pinned_vertices", "stiffness", "damping", "gravity", "floor_height"}, make_cloth, ("object_id",)),
            ("simulate_cloth", {"object_id"}, {"steps"}, simulate_cloth, ("object_id",)),
            ("transform_uv_map", {"object_id", "map_name"}, {"scale", "rotation_degrees", "offset", "center"}, transform_uv_map, ("object_id",)),
            ("set_active_uv_map", {"object_id", "map_name"}, set(), set_active_uv_map, ("object_id",)),
            ("transform_uv_faces", {"object_id", "map_name", "face_indices"}, {"scale", "rotation_degrees", "offset", "center"}, transform_uv_faces, ("object_id",)),
            ("set_uv_corner", {"object_id", "map_name", "face_index", "corner_index", "coordinate"}, set(), set_uv_corner, ("object_id",)),
            ("select_uv_islands", {"object_id", "map_name", "face_indices"}, set(), select_uv_islands, ("object_id",)),
            ("pack_uv_islands", {"object_id", "map_name", "face_indices"},
             {"padding", "allow_rotation"}, pack_uv_islands, ("object_id",)),
            ("set_crease", {"object_id", "edges", "weight"}, set(), set_crease, ("object_id",)),
            ("select_creased_edges", {"object_id"}, set(), select_creased_edges, ()),
            ("set_uv_seams", {"object_id", "how"}, {"edges"}, set_uv_seams, ("object_id",)),
            ("set_uv_layout", {"object_id", "map_name", "uv_faces"}, set(), set_uv_layout, ("object_id",)),
            ("apply_uvw_map", {"object_id", "frame"}, set(), apply_uvw_map, ("object_id",)),
            ("move_uvs", {"object_id", "map_name", "corners", "coordinates"}, set(), move_uvs, ("object_id",)),
            ("stitch_uv_edge", {"object_id", "map_name", "edge"}, set(), stitch_uv_edge, ("object_id",)),
            ("set_ao_map", {"object_id", "asset_id"}, set(), set_ao_map, ("object_id",)),
            ("create_light", {"kind", "name"}, {"position", "rotation_degrees", "settings"}, create_light, ()),
            ("set_light", {"object_id", "settings"}, set(), set_light, ("object_id",)),
            ("aim_light", {"object_id", "target"}, set(), aim_light, ("object_id",)),
            ("set_background_light", {"value"}, set(), set_background_light, ()),
            ("paint_light", {"object_id", "asset_id"}, {"uv_faces"}, paint_light, ("object_id",)),
            ("remove_painted_light", {"object_id"}, set(), remove_painted_light, ("object_id",)),
            ("set_upload_models", {"object_ids", "settings"}, set(), set_upload_models, ("object_ids",)),
            ("set_main_prim", {"object_id", "on"}, set(), set_main_prim, ("object_id",)),
            ("set_active_object", {"object_id"}, set(), set_active_object, ()),
            ("select_objects", {"object_ids", "active_object_id"}, set(), select_objects, ()),
            ("select_components", {"object_id", "mode", "indices"}, set(), select_components, ()),
            ("save_selection_set", {"name"}, set(), save_selection_set, ()),
            ("apply_selection_set", {"name"}, set(), apply_selection_set, ()),
            ("delete_selection_set", {"name"}, set(), delete_selection_set, ()),
            ("invert_selection", set(), set(), invert_selection, ()),
            ("select_connected_element", {"object_id", "face_indices"}, set(), select_connected_element, ()),
            ("select_edge_loop", {"object_id", "edges"}, set(), select_edge_loop, ()),
            ("select_edge_ring", {"object_id", "edges"}, set(), select_edge_ring, ()),
            ("select_face_row", {"object_id", "face_indices", "how"}, set(), select_face_row, ()),
            ("grow_selection", set(), set(), grow_selection, ()),
            ("shrink_selection", set(), set(), shrink_selection, ()),
            ("connect_edges", {"object_id", "edges"}, {"segments", "pinch", "slide"}, connect_edges, ("object_id",)),
            ("cut_polygons", {"object_id", "path"}, {"closed"}, cut_polygons, ("object_id",)),
            ("swift_loop", {"object_id", "edge"}, {"part"}, swift_loop, ("object_id",)),
            ("turn_edges", {"object_id", "edges"}, set(), turn_edges, ("object_id",)),
            ("split_edges", {"object_id", "edges"}, set(), split_edges, ("object_id",)),
            ("create_polygon", {"object_id", "vertex_indices"}, set(), create_polygon, ("object_id",)),
            ("adjust_loops", {"object_id", "mode", "indices", "how"}, {"preserve_uvs"}, adjust_loops, ("object_id",)),
            ("connect_vertices", {"object_id", "vertex_indices"}, set(), connect_vertices, ("object_id",)),
            ("target_weld", {"object_id", "source", "target"}, set(), target_weld, ("object_id",)),
            ("collapse_selection", {"object_id", "mode", "indices"}, set(), collapse_selection, ("object_id",)),
            ("remove_selection", {"object_id", "mode", "indices"}, {"keep_points"}, remove_selection, ("object_id",)),
            ("make_planar", {"object_id", "mode", "indices"}, {"axis", "preserve_uvs"}, make_planar, ("object_id",)),
            ("relax_mesh", {"object_id", "vertex_indices"}, {"amount", "iterations", "hold_boundary", "preserve_uvs"},
             relax_mesh, ("object_id",)),
            ("select_open_boundaries", {"object_id"}, set(), select_open_boundaries, ()),
            ("set_parent", {"object_id", "parent_id"}, set(), parent, ("object_id",)),
            ("rename_object", {"object_id", "name"}, set(), rename, ("object_id",)),
            ("assign_material", {"object_id", "material_id"}, set(), assign_material, ("object_id",)),
            ("assign_face_material", {"object_id", "face_indices", "material_id"}, set(), assign_face_material, ("object_id",)),
            ("duplicate_object", {"object_id", "name"}, {"offset"}, duplicate_object, ("object_id",)),
            ("delete_object", {"object_id"}, set(), delete_object, ("object_id",)),
            ("delete_objects", {"object_ids"}, set(), delete_objects, ("object_ids",)),
            ("set_objects_hidden", {"object_ids", "hidden"}, set(), set_objects_hidden, ()),
            ("isolate_objects", {"object_ids"}, set(), isolate_objects, ()),
            ("end_isolate", set(), set(), end_isolate, ()),
            ("set_objects_frozen", {"object_ids", "frozen"}, set(), set_objects_frozen, ()),
            ("unfreeze_all", set(), set(), unfreeze_all, ()),
            ("add_layer", set(), {"name", "object_ids", "layer_id"}, add_layer, ()),
            ("change_layer", {"layer_id", "settings"}, set(), change_layer, ()),
            ("delete_layer", {"layer_id"}, set(), delete_layer, ()),
            ("move_to_layer", {"object_ids", "layer_id"}, set(), move_to_layer, ()),
            ("unhide_all", set(), set(), unhide_all, ()),
            ("paste_objects", {"clip"}, {"turn"}, paste_objects, ()),
            ("drop_to_ground", {"object_ids"}, set(), drop_to_ground, ("object_ids",)),
            ("repair_meshes", {"object_ids"}, set(), repair_meshes, ("object_ids",)),
            ("close_holes", {"object_ids", "holes"}, set(), close_holes, ("object_ids",)),
            ("align_objects", {"object_ids", "reference_id", "axes", "anchor"}, set(), align_objects, ("object_ids",)),
            ("distribute_objects", {"object_ids", "axis", "anchor"}, set(), distribute_objects, ("object_ids",)),
        ):
            self.register_operation(operation_id, required, optional, targets, handler)
