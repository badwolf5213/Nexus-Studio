# SPDX-License-Identifier: GPL-2.0-or-later
"""Nexus-native sender for the Northern Lights Viewer Live Mesh preview."""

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
from typing import Any, Mapping
import uuid

from .groups import surfaces_of
from .scene import MeshData, Scene, SceneError, SceneObject
from .smoothing import mesh_corner_normals
from .viewport_render import ViewportRenderError, _transform_point, _world_matrices


MAGIC = b"AURBLD2\n"
MAX_TOKEN_BYTES = 64
MAX_FRAME_BYTES = 64 * 1024 * 1024
MAX_OBJECTS = 32
MAX_CORNERS = 600_000
MAX_LINK_OFFSET_METERS = 65_536.0
_CORNER = struct.Struct("<3f3f2f4B4f")
MAX_REPLY_BYTES = 8 * 1024 * 1024


class LiveMeshError(ValueError):
    """Invalid scene data, transfer limits, or an incompatible viewer."""


# Each Viewer keeps its key in a folder named after itself: (maker, program, name to show).
# "Nexus" is where Nexus Studio 0.1.99 and older looked.
VIEWERS = (
    ("NLG", "NLGViewer", "Northern Lights Grid Viewer"),
    ("Aurora", "AuroraViewer", "Aurora Viewer"),
    ("Nexus", "AuroraViewer", "Aurora Viewer"),
)
TURN_ON = ("Open the Live Mesh window in Northern Lights Grid Viewer or Aurora Viewer and turn on the preview. "
           "Nexus keeps trying.")


def token_paths(port: int) -> list[tuple[Path, str]]:
    """Every place a Viewer may keep the key for this port, with the Viewer's name."""
    places = []
    for maker, program, name in VIEWERS:
        if os.name == "nt":
            base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
            data = base / maker / program / "data"
        elif sys.platform == "darwin":
            data = Path.home() / "Library" / "Application Support" / f"org.{maker}.{program}"
        else:
            data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / program.lower()
        place = (data / "blender-live" / f"{port}.token", name)
        if place not in places:
            places.append(place)
    return places


def viewer_keys(port: int) -> list[tuple[bytes, str]]:
    """The usable keys, newest first: a Viewer that crashed can leave an old one behind."""
    found = []
    for path, name in token_paths(port):
        try:
            key, written = path.read_bytes().strip(), path.stat().st_mtime
        except OSError:
            continue
        if len(key) == MAX_TOKEN_BYTES:
            found.append((written, key, name))
    found.sort(key=lambda item: item[0], reverse=True)
    return [(key, name) for _written, key, name in found]


def _normalized(vector: tuple[float, float, float]) -> tuple[float, float, float]:
    length = math.sqrt(sum(component * component for component in vector))
    if not math.isfinite(length) or length <= 1e-12:
        return (0.0, 0.0, 1.0)
    return tuple(component / length for component in vector)


def _laid_flat(points: list[tuple[float, float, float]]) -> list[tuple[float, float, float]]:
    """The corners of a warped polygon on its average plane, only to decide how to split it.

    Bending or twisting a model, or moving one corner, leaves polygons that are not flat.
    """
    normal = [0.0, 0.0, 0.0]
    for a, b in zip(points, points[1:] + points[:1]):
        for axis in range(3):
            following, last = (axis + 1) % 3, (axis + 2) % 3
            normal[axis] += (a[following] - b[following]) * (a[last] + b[last])
    length = math.sqrt(sum(part * part for part in normal))
    if not math.isfinite(length) or length <= 1e-12:
        return points
    normal = [part / length for part in normal]
    origin, result = points[0], []
    for point in points:
        height = sum((point[axis] - origin[axis]) * normal[axis] for axis in range(3))
        result.append(tuple(point[axis] - height * normal[axis] for axis in range(3)))
    return result


def _triangulate_face(mesh: MeshData, face: tuple[int, ...], face_index: int) -> tuple[tuple[int, int, int], ...]:
    """Return triangles as source face-corner indices, rejecting unsafe polygons."""
    if len(face) == 3:
        return ((0, 1, 2),)
    if len(face) > 1024:
        raise LiveMeshError(f"Polygon {face_index} has more than 1,024 corners; triangulate it before Live Mesh")
    local = MeshData(_laid_flat([mesh.vertices[index] for index in face]), [tuple(range(len(face)))])
    try:
        generated = local.triangulate_faces([0])[0]
    except SceneError as exc:
        raise LiveMeshError(f"Polygon {face_index} cannot be safely triangulated: {exc}") from exc
    return tuple(tuple(local.faces[triangle][axis] for axis in range(3)) for triangle in generated)


def capture_snapshot_source(scene: Scene) -> dict[str, Any]:
    """Copy selected meshes plus lightweight ancestors needed to bake transforms."""
    if scene.units != "meters":
        raise LiveMeshError("Live Mesh snapshots require scene dimensions in meters")
    ids = surfaces_of(scene, scene.selected_object_ids or
                    ([scene.active_object_id] if scene.active_object_id else []))
    if not ids:
        raise LiveMeshError("Select at least one mesh object for Live Mesh preview")
    if len(ids) > MAX_OBJECTS:
        raise LiveMeshError(f"Live Mesh supports at most {MAX_OBJECTS} selected objects per update")
    selected = set(ids)
    objects = []
    copied_ids = set()
    material_ids = set()
    for object_id in ids:
        obj = scene.objects.get(object_id)
        if obj is None:
            raise LiveMeshError(f"Selected object no longer exists: {object_id}")
        obj.validate()
        objects.append(obj.to_dict())
        copied_ids.add(obj.id)
        if obj.material_id:
            if obj.material_id not in scene.materials:
                raise LiveMeshError(f"Selected object references a missing material: {obj.material_id}")
            scene.materials[obj.material_id].validate()
            material_ids.add(obj.material_id)
        for face_material_id in {*obj.mesh.face_material_ids,
                                 *(obj.shown_mesh().face_material_ids if obj.modifiers else ())}:
            if face_material_id:
                if face_material_id not in scene.materials:
                    raise LiveMeshError(f"Selected object references a missing face material: {face_material_id}")
                scene.materials[face_material_id].validate()
                material_ids.add(face_material_id)
    # Keep just transform-bearing ancestor records for selected roots whose
    # parents are not themselves being synchronized. Their mesh payloads and
    # materials are irrelevant to the live snapshot and can be enormous.
    for object_id in ids:
        ancestor_id = scene.objects[object_id].parent_id
        while ancestor_id is not None:
            if ancestor_id not in scene.objects:
                raise LiveMeshError(f"Selected object references a missing parent: {ancestor_id}")
            if ancestor_id not in copied_ids:
                ancestor = scene.objects[ancestor_id]
                item = ancestor.to_dict()
                item["mesh"] = MeshData([], []).to_dict()
                item.pop("spline", None)  # a line only passes its place on to what is linked to it
                item["modifiers"] = []
                item["material_id"] = None
                objects.append(item)
                copied_ids.add(ancestor_id)
            ancestor_id = scene.objects[ancestor_id].parent_id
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
    decoded_images: Mapping[str, tuple[int, int, bytes]] | None = None,
) -> dict[str, Any]:
    """Build a bounded static-mesh snapshot from the standalone scene model.

    Scene positions are represented as Viewer link offsets; vertex coordinates
    contain the authored object rotation and scale. The Viewer chooses the
    local preview placement. Static meshes support up to 32 per-face diffuse
    material surfaces and embedded RGBA images from the desktop image decoder.
    Rig transfer remains outside this sender.
    """
    ids = surfaces_of(scene, selected_ids or scene.selected_object_ids
                    or ([scene.active_object_id] if scene.active_object_id else []))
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

    selected_set = set(ids)
    try:
        world_matrices = _world_matrices(scene)
    except (ViewportRenderError, KeyError, OverflowError, ValueError) as exc:
        raise LiveMeshError(f"Cannot resolve selected object hierarchy: {exc}") from exc
    world_origins = {
        object_id: tuple(world_matrices[object_id][axis][3] for axis in range(3))
        for object_id in ids
    }
    world_reflections = {}
    for object_id in ids:
        matrix = world_matrices[object_id]
        a, b, c = (tuple(matrix[row][column] for column in range(3)) for row in range(3))
        determinant = (
            a[0] * (b[1] * c[2] - b[2] * c[1])
            - a[1] * (b[0] * c[2] - b[2] * c[0])
            + a[2] * (b[0] * c[1] - b[1] * c[0])
        )
        if not math.isfinite(determinant) or determinant == 0.0:
            raise LiveMeshError(f"{scene.objects[object_id].name}: world transform is not finite and invertible")
        world_reflections[object_id] = determinant < 0.0

    def synchronized_root(obj: SceneObject) -> str | None:
        current = obj.parent_id
        root_id = None
        visited = set()
        while current is not None:
            if current in visited:
                raise LiveMeshError(f"{obj.name}: parent hierarchy contains a cycle")
            visited.add(current)
            if current in selected_set:
                root_id = current
            parent = scene.objects.get(current)
            if parent is None:
                raise LiveMeshError(f"{obj.name}: parent object is missing: {current}")
            current = parent.parent_id
        return root_id

    root_ids = {obj.id: synchronized_root(obj) for obj in objects}
    meshes = []
    images: list[dict[str, Any]] = []
    image_ids: dict[str, int] = {}
    image_has_alpha: dict[str, bool] = {}
    image_bytes = 0
    corner_count = 0

    def check_cancelled():
        if cancel_event is not None and cancel_event.is_set():
            raise LiveMeshError("Live Mesh snapshot cancelled")

    for obj in objects:
        check_cancelled()
        mesh = obj.shown_mesh()
        matrix = world_matrices[obj.id]
        world_origin = world_origins[obj.id]
        transformed = []
        for vertex_index, vertex in enumerate(mesh.vertices):
            if vertex_index % 4096 == 0:
                check_cancelled()
            world = _transform_point(matrix, vertex)
            point = tuple(world[axis] - world_origin[axis] for axis in range(3))
            if any(not math.isfinite(value) or abs(value) > 3.402823466e38 for value in point):
                raise LiveMeshError(f"{obj.name}: transformed geometry exceeds the Viewer float range")
            transformed.append(point)
        shading = mesh_corner_normals(mesh, transformed).tolist() if any(mesh.face_smoothing) else None
        corner_offset = 0
        uv_name = mesh.active_uv_map or next(iter(mesh.uv_maps), None)
        uv_faces = mesh.uv_maps.get(uv_name, []) if uv_name else []
        surface_data: dict[str | None, tuple[bytearray, bytearray, int]] = {}
        for face_index, face in enumerate(mesh.faces):
            if face_index % 1024 == 0:
                check_cancelled()
            assigned_id = mesh.face_material_ids[face_index] if mesh.face_material_ids else None
            material_id = assigned_id or obj.material_id
            material = scene.materials.get(material_id) if material_id else None
            if material_id and material is None:
                raise LiveMeshError(f"{obj.name}: face {face_index} references a missing material")
            if material_id not in surface_data:
                if len(surface_data) >= 32:
                    raise LiveMeshError(f"{obj.name}: Live Mesh supports at most 32 material surfaces per object")
                surface_data[material_id] = (bytearray(), bytearray(), 0)
            packed_vertices, packed_indices, local_corners = surface_data[material_id]
            for triangle_corners in _triangulate_face(mesh, face, face_index):
                tri = tuple(face[index] for index in triangle_corners)
                a, b, c = (transformed[i] for i in tri)
                ab = tuple(b[i] - a[i] for i in range(3))
                ac = tuple(c[i] - a[i] for i in range(3))
                normal = _normalized((ab[1] * ac[2] - ab[2] * ac[1],
                                      ab[2] * ac[0] - ab[0] * ac[2],
                                      ab[0] * ac[1] - ab[1] * ac[0]))
                if world_reflections[obj.id]:
                    triangle_corners = (triangle_corners[0], triangle_corners[2], triangle_corners[1])
                    tri = (tri[0], tri[2], tri[1])
                    normal = tuple(-component for component in normal)
                for corner_index, vertex_index in zip(triangle_corners, tri):
                    uv = (uv_faces[face_index][corner_index]
                          if face_index < len(uv_faces) else (0.0, 0.0))
                    if shading is not None and mesh.face_smoothing[face_index]:
                        normal = shading[corner_offset + corner_index]
                        if world_reflections[obj.id]:
                            normal = [-component for component in normal]
                    packed_vertices.extend(_CORNER.pack(
                        *transformed[vertex_index], *normal, *uv,
                        0, 0, 0, 0, 0.0, 0.0, 0.0, 0.0,
                    ))
                    packed_indices.extend(struct.pack("<I", local_corners))
                    local_corners += 1
            surface_data[material_id] = (packed_vertices, packed_indices, local_corners)
            corner_offset += len(face)
        if not surface_data:
            raise LiveMeshError(f"{obj.name}: no triangle faces to preview")
        surfaces = []
        for material_id, (packed_vertices, packed_indices, local_corners) in surface_data.items():
            if not local_corners:
                continue
            corner_count += local_corners
            if corner_count > MAX_CORNERS:
                raise LiveMeshError(f"Live Mesh preview exceeds the {MAX_CORNERS:,}-corner transfer limit")
            material = scene.materials.get(material_id) if material_id else None
            color = list(material.diffuse_color if material else (0.8, 0.8, 0.8, 1.0))
            live_material = {
                "metallic": 0.0, "roughness": 0.6, "emissive": [0.0, 0.0, 0.0],
                "double_sided": True,
                "alpha_mode": "BLEND" if color[3] < 0.999 else "OPAQUE",
                "textures": [None, None, None, None],
                "transforms": [[0.0, 0.0, 1.0, 1.0, 0.0] for _ in range(4)],
            }
            texture_id = material.texture_maps.get("diffuse") if material else None
            if texture_id:
                if decoded_images is None or texture_id not in decoded_images:
                    raise LiveMeshError(
                        f"{obj.name}: diffuse image {texture_id!r} was not decoded; no texture was sent"
                    )
                if texture_id not in image_ids:
                    width, height, rgba = decoded_images[texture_id]
                    if (type(width) is not int or type(height) is not int or width < 1 or height < 1
                            or not isinstance(rgba, bytes) or len(rgba) != width * height * 4):
                        raise LiveMeshError(f"{obj.name}: decoded diffuse image has invalid RGBA dimensions")
                    if len(images) >= 16 or image_bytes + len(rgba) > 16 * 1024 * 1024:
                        raise LiveMeshError("Live Mesh images exceed the Viewer limit of 16 images or 16 MiB")
                    image_ids[texture_id] = len(images)
                    image_has_alpha[texture_id] = any(value != 255 for value in rgba[3::4])
                    image_bytes += len(rgba)
                    images.append({"width": width, "height": height,
                                   "rgba": base64.b64encode(rgba).decode("ascii")})
                live_material["textures"][0] = image_ids[texture_id]
                color = [1.0, 1.0, 1.0, color[3]]
                live_material["alpha_mode"] = (
                    "BLEND" if color[3] < 0.999 or image_has_alpha[texture_id] else "OPAQUE"
                )
            surfaces.append({"color": color, "material": live_material, "packed": {
                "vertices": base64.b64encode(packed_vertices).decode("ascii"),
                "indices": base64.b64encode(packed_indices).decode("ascii"),
            }})

        entry: dict[str, Any] = {
            "name": obj.name[:256], "source_id": obj.id, "joints": [], "inverse_bind": [],
            "faces": surfaces,
        }
        root_id = root_ids[obj.id]
        if root_id is not None and root_id != obj.id:
            offset = tuple(world_origins[obj.id][axis] - world_origins[root_id][axis]
                           for axis in range(3))
            if any(not math.isfinite(value) or abs(value) > MAX_LINK_OFFSET_METERS for value in offset):
                raise LiveMeshError(
                    f"{obj.name}: link offset exceeds the Viewer limit of "
                    f"{MAX_LINK_OFFSET_METERS:g} meters from its selected root"
                )
            entry["link"] = {"parent": root_id, "offset": list(offset)}
        meshes.append(entry)

    check_cancelled()
    snapshot = {"protocol": 1, "revision": max(1, int(revision)), "meshes": meshes, "images": images}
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
        self._thread = threading.Thread(target=self._run, name="Nexus Live Mesh", daemon=True)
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

    def _connect(self):
        """Greet the Viewer with each key until it accepts one. It hangs up on a wrong key."""
        keys = viewer_keys(self.port)
        if not keys:
            raise LiveMeshError(f"No Viewer is ready for Live Mesh. {TURN_ON}")
        for key, viewer in keys:
            if self._stop.is_set():
                break
            try:
                stream = socket.create_connection(("127.0.0.1", self.port), timeout=2.0)
            except OSError as exc:
                raise LiveMeshError(f"The Viewer is not answering on port {self.port}. {TURN_ON}") from exc
            with self._lock:
                self._connection = stream
            try:
                stream.settimeout(10.0)
                stream.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                stream.sendall(MAGIC + key)
                reader = stream.makefile("rb")
                return stream, reader, self._read_reply(reader), viewer
            except (OSError, ValueError):
                stream.close()
        raise LiveMeshError("The Viewer did not accept the connection. In its Live Mesh window, "
                            "turn the preview off and on again. Nexus keeps trying.")

    def _run(self) -> None:
        while not self._stop.is_set():
            stream = None
            try:
                stream, reader, hello, viewer = self._connect()
                features = hello.get("features", [])
                if hello.get("protocol") != 1 or not {"static-meshes", "packed-geometry"}.issubset(features):
                    raise LiveMeshError("Viewer does not advertise static meshes and packed geometry for Live Mesh")
                self._set_status(f"Connected to {viewer}")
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
