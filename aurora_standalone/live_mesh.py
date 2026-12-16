# SPDX-License-Identifier: GPL-2.0-or-later
"""Aurora-native sender for the Northern Lights Viewer Live Mesh preview."""

from __future__ import annotations

import base64
import json
import math
import os
from pathlib import Path
import socket
import struct
import sys
import threading
import time
from typing import Any
import uuid

from .scene import Scene, SceneObject


MAGIC = b"AURBLD2\n"
MAX_TOKEN_BYTES = 64
MAX_FRAME_BYTES = 64 * 1024 * 1024
MAX_OBJECTS = 32
MAX_CORNERS = 600_000
_CORNER = struct.Struct("<3f3f2f4B4f")
MAX_REPLY_BYTES = 8 * 1024 * 1024


class LiveMeshError(ValueError):
    """Invalid scene data, transfer limits, or an incompatible viewer."""


def token_path(port: int) -> Path:
    """Return the Viewer token location used by its bundled Blender sender."""
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return base / "Aurora" / "AuroraViewer" / "data" / "blender-live" / f"{port}.token"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "org.Aurora.AuroraViewer" / "blender-live" / f"{port}.token"
    base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / "auroraviewer" / "blender-live" / f"{port}.token"


def _normalized(vector: tuple[float, float, float]) -> tuple[float, float, float]:
    length = math.sqrt(sum(component * component for component in vector))
    if not math.isfinite(length) or length <= 1e-12:
        return (0.0, 0.0, 1.0)
    return tuple(component / length for component in vector)


def _transform(obj: SceneObject, point: tuple[float, float, float]):
    scaled = tuple(point[i] * obj.scale[i] for i in range(3))
    x, y, z = (math.radians(value) for value in obj.rotation_degrees)
    cx, sx, cy, sy, cz, sz = math.cos(x), math.sin(x), math.cos(y), math.sin(y), math.cos(z), math.sin(z)
    # Match the standalone editor's XYZ Euler controls (X, then Y, then Z).
    rx = (scaled[0], cx * scaled[1] - sx * scaled[2], sx * scaled[1] + cx * scaled[2])
    ry = (cy * rx[0] + sy * rx[2], rx[1], -sy * rx[0] + cy * rx[2])
    rotated = (cz * ry[0] - sz * ry[1], sz * ry[0] + cz * ry[1], ry[2])
    return rotated


def capture_snapshot_source(scene: Scene) -> dict[str, Any]:
    """Copy only selected mesh data for an isolated, background snapshot build."""
    if scene.units != "meters":
        raise LiveMeshError("Live Mesh snapshots require scene dimensions in meters")
    ids = list(dict.fromkeys(scene.selected_object_ids or
                             ([scene.active_object_id] if scene.active_object_id else [])))
    if not ids:
        raise LiveMeshError("Select at least one mesh object for Live Mesh preview")
    if len(ids) > MAX_OBJECTS:
        raise LiveMeshError(f"Live Mesh supports at most {MAX_OBJECTS} selected objects per update")
    selected = set(ids)
    objects = []
    material_ids = set()
    for object_id in ids:
        obj = scene.objects.get(object_id)
        if obj is None:
            raise LiveMeshError(f"Selected object no longer exists: {object_id}")
        obj.validate()
        item = obj.to_dict()
        # Detach children whose parent is not part of this snapshot so the
        # copied scene remains independently valid.
        if item["parent_id"] not in selected:
            item["parent_id"] = None
        objects.append(item)
        if obj.material_id:
            if obj.material_id not in scene.materials:
                raise LiveMeshError(f"Selected object references a missing material: {obj.material_id}")
            scene.materials[obj.material_id].validate()
            material_ids.add(obj.material_id)
    materials = [scene.materials[item].to_dict() for item in sorted(material_ids)]
    active_id = scene.active_object_id if scene.active_object_id in selected else ids[0]
    return {
        "schema_version": 1,
        "units": scene.units,
        "active_object_id": active_id,
        "selection": {
            "object_ids": ids,
            "mode": "object",
            "component_object_id": None,
            "vertex_indices": [],
            "edges": [],
            "face_indices": [],
        },
        "protected_components": {
            key: value for key, value in scene.protected_components.items()
            if key in selected or key in material_ids
        },
        "objects": objects,
        "materials": materials,
    }


def build_snapshot(
    scene: Scene, selected_ids: list[str] | None = None, revision: int = 1,
    cancel_event: threading.Event | None = None,
) -> dict[str, Any]:
    """Build a bounded static-mesh snapshot from the standalone scene model.

    Scene positions are represented as Viewer link offsets; vertex coordinates
    contain the authored object rotation and scale. The Viewer chooses the
    local preview placement. This initial sender does not yet transfer rigs,
    images or more than one material surface per object.
    """
    ids = list(dict.fromkeys(selected_ids or scene.selected_object_ids or ([scene.active_object_id] if scene.active_object_id else [])))
    if not ids:
        raise LiveMeshError("Select at least one mesh object for Live Mesh preview")
    if len(ids) > MAX_OBJECTS:
        raise LiveMeshError(f"Live Mesh supports at most {MAX_OBJECTS} selected objects per update")
    objects: list[SceneObject] = []
    for object_id in ids:
        obj = scene.objects.get(object_id)
        if obj is None:
            raise LiveMeshError(f"Selected object no longer exists: {object_id}")
        obj.validate()
        objects.append(obj)

    by_id = {obj.id: obj for obj in objects}
    meshes = []
    corner_count = 0

    def check_cancelled():
        if cancel_event is not None and cancel_event.is_set():
            raise LiveMeshError("Live Mesh snapshot cancelled")

    for obj in objects:
        check_cancelled()
        mesh = obj.mesh
        material = scene.materials.get(obj.material_id) if obj.material_id else None
        color = list(material.diffuse_color if material else (0.8, 0.8, 0.8, 1.0))
        transformed = []
        for vertex_index, vertex in enumerate(mesh.vertices):
            if vertex_index % 4096 == 0:
                check_cancelled()
            transformed.append(_transform(obj, vertex))
        uv_name = mesh.active_uv_map or next(iter(mesh.uv_maps), None)
        uv_faces = mesh.uv_maps.get(uv_name, []) if uv_name else []
        packed_vertices = bytearray()
        packed_indices = bytearray()
        local_corners = 0
        for face_index, face in enumerate(mesh.faces):
            if face_index % 1024 == 0:
                check_cancelled()
            # Fan triangulation is suitable for the current convex primitive
            # and text meshes. Concave polygon triangulation is a known limit.
            for index in range(1, len(face) - 1):
                tri = (face[0], face[index], face[index + 1])
                a, b, c = (transformed[i] for i in tri)
                ab = tuple(b[i] - a[i] for i in range(3))
                ac = tuple(c[i] - a[i] for i in range(3))
                normal = _normalized((ab[1] * ac[2] - ab[2] * ac[1],
                                      ab[2] * ac[0] - ab[0] * ac[2],
                                      ab[0] * ac[1] - ab[1] * ac[0]))
                if obj.scale[0] * obj.scale[1] * obj.scale[2] < 0:
                    tri = (tri[0], tri[2], tri[1])
                    normal = tuple(-component for component in normal)
                for vertex_index in tri:
                    uv = (uv_faces[face_index][face.index(vertex_index)]
                          if face_index < len(uv_faces) else (0.0, 0.0))
                    packed_vertices.extend(_CORNER.pack(
                        *transformed[vertex_index], *normal, *uv,
                        0, 0, 0, 0, 0.0, 0.0, 0.0, 0.0,
                    ))
                    packed_indices.extend(struct.pack("<I", local_corners))
                    local_corners += 1
        if not local_corners:
            raise LiveMeshError(f"{obj.name}: no triangle faces to preview")
        corner_count += local_corners
        if corner_count > MAX_CORNERS:
            raise LiveMeshError(f"Live Mesh preview exceeds the {MAX_CORNERS:,}-corner transfer limit")

        entry: dict[str, Any] = {
            "name": obj.name[:256],
            "source_id": obj.id,
            "joints": [],
            "inverse_bind": [],
            "faces": [{"color": color, "packed": {
                "vertices": base64.b64encode(packed_vertices).decode("ascii"),
                "indices": base64.b64encode(packed_indices).decode("ascii"),
            }}],
        }
        parent = by_id.get(obj.parent_id or "")
        if parent is not None and parent.id != obj.id:
            offset = tuple(obj.position[axis] - parent.position[axis] for axis in range(3))
            entry["link"] = {"parent": parent.id, "offset": list(offset)}
        meshes.append(entry)

    check_cancelled()
    snapshot = {"protocol": 1, "revision": max(1, int(revision)), "meshes": meshes, "images": []}
    try:
        encoded = json.dumps(snapshot, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise LiveMeshError(f"Could not encode Live Mesh snapshot: {exc}") from exc
    if len(encoded) > MAX_FRAME_BYTES:
        raise LiveMeshError("Live Mesh snapshot exceeds the Viewer 64 MiB frame limit")
    return snapshot


class LiveMeshClient:
    """Loopback sender with token authentication and bounded framed messages."""

    def __init__(self, port: int = 17655):
        if type(port) is not int or not 1 <= port <= 65535:
            raise LiveMeshError("Port must be between 1 and 65535")
        self.port = port
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._lock = threading.Lock()
        self._snapshot: dict[str, Any] | None = None
        self._revision = 0
        self._status = "Starting"
        self._connection: socket.socket | None = None
        self._thread = threading.Thread(target=self._run, name="Aurora Live Mesh", daemon=True)
        self._thread.start()

    @property
    def status(self) -> str:
        with self._lock:
            return self._status

    def submit(self, snapshot: dict[str, Any]) -> None:
        with self._lock:
            self._revision = max(self._revision + 1, int(snapshot.get("revision", 1)))
            self._snapshot = dict(snapshot, revision=self._revision)
        self._wake.set()

    def close(self) -> None:
        self._stop.set()
        self._wake.set()
        with self._lock:
            connection = self._connection
        if connection:
            try:
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        if threading.current_thread() is not self._thread:
            self._thread.join(timeout=2.0)

    def _set_status(self, value: str) -> None:
        with self._lock:
            self._status = value

    @staticmethod
    def _read_reply(reader) -> dict[str, Any]:
        line = reader.readline(MAX_REPLY_BYTES + 1)
        if not line or len(line) > MAX_REPLY_BYTES or not line.endswith(b"\n"):
            raise LiveMeshError("Viewer returned an invalid Live Mesh response")
        reply = json.loads(line)
        if not isinstance(reply, dict):
            raise LiveMeshError("Viewer returned an invalid Live Mesh response")
        return reply

    def _run(self) -> None:
        while not self._stop.is_set():
            stream = None
            try:
                token_file = token_path(self.port)
                token = token_file.read_bytes().strip()
                if len(token) != MAX_TOKEN_BYTES:
                    raise LiveMeshError(f"Viewer token is invalid: {token_file}")
                stream = socket.create_connection(("127.0.0.1", self.port), timeout=2.0)
                stream.settimeout(10.0)
                stream.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                with self._lock:
                    self._connection = stream
                stream.sendall(MAGIC + token)
                reader = stream.makefile("rb")
                hello = self._read_reply(reader)
                features = hello.get("features", [])
                if hello.get("protocol") != 1 or not {"static-meshes", "packed-geometry"}.issubset(features):
                    raise LiveMeshError("Viewer does not advertise static meshes and packed geometry for Live Mesh")
                self._set_status("Connected to Aurora Viewer")
                last_heartbeat = time.monotonic()
                sent_revision = 0
                while not self._stop.is_set():
                    with self._lock:
                        snapshot = self._snapshot
                    if snapshot is not None and snapshot["revision"] != sent_revision:
                        payload = json.dumps(snapshot, separators=(",", ":"), ensure_ascii=False,
                                             allow_nan=False).encode("utf-8")
                        if len(payload) > min(MAX_FRAME_BYTES, int(hello.get("max_bytes", MAX_FRAME_BYTES))):
                            raise LiveMeshError("Live Mesh snapshot exceeds the Viewer transfer limit")
                        stream.sendall(struct.pack("<I", len(payload)) + payload)
                        reply = self._read_reply(reader)
                        if not reply.get("ok"):
                            raise LiveMeshError(str(reply.get("error") or "Viewer rejected the mesh update"))
                        sent_revision = snapshot["revision"]
                        self._set_status(f"Connected · sent update {sent_revision}")
                        last_heartbeat = time.monotonic()
                    elif time.monotonic() - last_heartbeat >= 2.0:
                        stream.sendall(struct.pack("<I", 0))
                        self._read_reply(reader)
                        last_heartbeat = time.monotonic()
                    self._wake.wait(0.1)
                    self._wake.clear()
            except (OSError, ValueError, json.JSONDecodeError, LiveMeshError) as exc:
                if not self._stop.is_set():
                    self._set_status(str(exc) or type(exc).__name__)
                    self._wake.wait(1.0)
                    self._wake.clear()
            finally:
                if stream is not None:
                    try:
                        stream.close()
                    except OSError:
                        pass
                with self._lock:
                    self._connection = None
        self._set_status("Stopped")
