# SPDX-License-Identifier: GPL-2.0-or-later
"""Open FBX files from 3ds Max, Maya, Blender and others.

Read are models with their place, size and links, smoothing groups, UV maps, materials with their
pictures, skeletons with skin weights, and bone animation. Everything is turned into meters with
Z up. A model keeps its shape exactly: what its position, rotation and scale cannot express goes
into its points.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
import hashlib
import math
import os
from pathlib import Path, PureWindowsPath
import re
import uuid

import numpy as np

from . import fbx_file
from .animation import AnimationClip, AnimationCurve, AnimationKeyframe
from .collada_io import _texture_media_type
from .fbx_file import FbxError, Node, label, properties, raw_content
from .rigging import MAX_BONES, Skeleton, SkinBinding
from .scene import Material, MeshData, Scene, SceneObject
from .skeleton_import import SkeletonImportError, SkeletonImportResult, _make_skeleton
from .smoothing import groups_from_edges, groups_from_normals
from .task_control import check_cancelled, report_progress
from .viewport_render import ViewportRenderError, closest_rotation, closest_transform

TICKS = 46186158000  # FBX counts time in these parts of a second
FRAME_RATES = {1: 120.0, 2: 100.0, 3: 60.0, 4: 50.0, 5: 48.0, 6: 30.0, 7: 30.0, 8: 30000 / 1001, 9: 30000 / 1001,
               10: 25.0, 11: 24.0, 12: 1000.0, 13: 24000 / 1001, 15: 96.0, 16: 72.0, 17: 60000 / 1001,
               18: 120000 / 1001}
MAX_POINTS = 10_000_000
MAX_PICTURE_BYTES = 256 * 1024 * 1024
MAX_FRAMES = 20_000
MAX_KEYS = 1_500_000
PICTURE_FOLDERS = ("textures", "texture", "maps", "images", "materials")
# Sizes that only come from a program counting in other units, such as Blender's 100 for meters.
UNIT_SCALES = (1000.0, 100.0, 39.3700787, 2.54, 0.393700787, 0.0254, 0.01, 0.001)
_BONES = {"LimbNode", "Limb", "Root"}
_MAPS = {
    "DiffuseColor": "diffuse", "DiffuseFactor": "diffuse", "NormalMap": "normal", "Bump": "bump", "BumpFactor": "bump",
    "SpecularColor": "specular", "SpecularFactor": "specular", "TransparentColor": "alpha",
    "TransparencyFactor": "alpha", "Maya|baseColor": "diffuse", "Maya|TEX_color_map": "diffuse",
    "Maya|normalCamera": "normal", "Maya|TEX_normal_map": "normal",
    "3dsMax|Parameters|base_color_map": "diffuse", "3dsMax|Parameters|bump_map": "bump",
    "3dsMax|maps|texmap_diffuse": "diffuse", "3dsMax|maps|texmap_bump": "bump",
}


@dataclass(frozen=True)
class FbxImportResult:
    object_ids: tuple[str, ...]
    warnings: tuple[str, ...]
    assets: dict[str, bytes] = field(default_factory=dict)
    media_types: dict[str, str] = field(default_factory=dict)


# Places and turns ----------------------------------------------------------------------------

def _shift(values) -> np.ndarray:
    """One 4x4 matrix for each row of three numbers."""
    values = np.asarray(values, dtype=float).reshape(-1, 3)
    result = np.tile(np.eye(4), (len(values), 1, 1))
    result[:, :3, 3] = values
    return result


def _sized(values) -> np.ndarray:
    values = np.asarray(values, dtype=float).reshape(-1, 3)
    result = np.tile(np.eye(4), (len(values), 1, 1))
    for axis in range(3):
        result[:, axis, axis] = values[:, axis]
    return result


_ORDERS = {0: "XYZ", 1: "XZY", 2: "YZX", 3: "YXZ", 4: "ZXY", 5: "ZYX", 6: "XYZ"}


def _turned(degrees, order: str = "XYZ") -> np.ndarray:
    """Rotations; the first letter of ``order`` is the turn that happens first."""
    angles = np.radians(np.asarray(degrees, dtype=float).reshape(-1, 3))
    result = np.tile(np.eye(4), (len(angles), 1, 1))
    for letter in order:
        axis = "XYZ".index(letter)
        one, two = (axis + 1) % 3, (axis + 2) % 3
        turn = np.tile(np.eye(4), (len(angles), 1, 1))
        cos, sin = np.cos(angles[:, axis]), np.sin(angles[:, axis])
        turn[:, one, one] = turn[:, two, two] = cos
        turn[:, one, two], turn[:, two, one] = -sin, sin
        result = turn @ result
    return result


def _three(props, name: str, default=(0.0, 0.0, 0.0)) -> tuple[float, float, float]:
    values = props.get(name)
    if values is None or len(values) < 3 or not all(isinstance(value, (int, float)) for value in values[:3]):
        return default
    values = tuple(float(value) for value in values[:3])
    return values if all(map(math.isfinite, values)) else default


def _one(props, name: str, default: float) -> float:
    values = props.get(name)
    if not values or not isinstance(values[0], (int, float)) or not math.isfinite(values[0]):
        return default
    return float(values[0])


@dataclass
class _Model:
    key: int
    name: str
    kind: str
    props: dict
    parent: int | None = None
    children: list = field(default_factory=list)
    geometry: int | None = None
    materials: list = field(default_factory=list)

    def local(self, move=None, turn=None, size=None) -> np.ndarray:
        """Place below the parent, for one moment or for a list of them."""
        props = self.props
        move = _three(props, "Lcl Translation") if move is None else move
        turn = _three(props, "Lcl Rotation") if turn is None else turn
        size = _three(props, "Lcl Scaling", (1.0, 1.0, 1.0)) if size is None else size
        order, before, after = "XYZ", (0.0,) * 3, (0.0,) * 3
        if _one(props, "RotationActive", 0.0):
            order = _ORDERS.get(int(_one(props, "RotationOrder", 0.0)), "XYZ")
            before, after = _three(props, "PreRotation"), _three(props, "PostRotation")
        pivot, size_pivot = np.array(_three(props, "RotationPivot")), np.array(_three(props, "ScalingPivot"))
        return (_shift(move) @ _shift(_three(props, "RotationOffset")) @ _shift(pivot) @ _turned(before)
                @ _turned(turn, order) @ np.linalg.inv(_turned(after)) @ _shift(-pivot)
                @ _shift(_three(props, "ScalingOffset")) @ _shift(size_pivot) @ _sized(size) @ _shift(-size_pivot))

    def geometric(self) -> np.ndarray:
        """Where the surface sits from the pivot. 3ds Max uses this for moved pivots."""
        return (_shift(_three(self.props, "GeometricTranslation")) @ _turned(_three(self.props, "GeometricRotation"))
                @ _sized(_three(self.props, "GeometricScaling", (1.0, 1.0, 1.0))))[0]


@dataclass
class _Surface:
    """A mesh as the file holds it, before it is put in place."""
    points: np.ndarray
    faces: list
    uv_maps: dict
    slots: list  # which of the model's materials each polygon has
    smoothing: list


class _File:
    """The parts of an FBX file and how they are connected."""

    def __init__(self, root: Node):
        self.warnings: dict[str, None] = {}
        objects = root.first("Objects")
        if objects is None:
            raise FbxError("The FBX file holds no objects")
        self.templates = {}
        definitions = root.first("Definitions")
        for kind in definitions.all("ObjectType") if definitions is not None else ():
            template = kind.first("PropertyTemplate")
            if template is not None and kind.values:
                self.templates[kind.values[0]] = properties(template)
        self.nodes: dict[int, Node] = {}
        for node in objects.children:
            if node.values and type(node.values[0]) is int:
                self.nodes[node.values[0]] = node
        self.below, self.above = defaultdict(list), defaultdict(list)
        links = root.first("Connections")
        for link in links.children if links is not None else ():
            if len(link.values) < 3 or link.values[0] not in ("OO", "OP"):
                continue
            kind, child, parent = link.values[:3]
            wire = link.values[3] if kind == "OP" and len(link.values) > 3 else ""
            self.below[parent].append((child, wire))
            self.above[child].append((parent, wire))
        settings = properties(root.first("GlobalSettings"))
        self.basis = _basis(settings)
        mode = int(_one(settings, "TimeMode", 0.0))
        rate = _one(settings, "CustomFrameRate", 24.0) if mode == 14 else FRAME_RATES.get(mode, 30.0)
        self.frame_rate = rate if 0.001 <= rate <= 1000.0 else 30.0
        self.models = self._models()

    def warn(self, message: str) -> None:
        self.warnings[message] = None

    def props(self, node: Node) -> dict:
        return {**self.templates.get(node.name, {}), **properties(node)}

    def linked(self, key: int, name: str, kind: str | None = None):
        """What hangs below an object: (key, node, the setting it is wired to)."""
        for child, wire in self.below.get(key, ()):
            node = self.nodes.get(child)
            if node is not None and node.name == name and (
                    kind is None or len(node.values) > 2 and node.values[2] == kind):
                yield child, node, wire

    def _models(self) -> dict[int, _Model]:
        models = {}
        for key, node in self.nodes.items():
            if node.name == "Model":
                kind = node.values[2] if len(node.values) > 2 and isinstance(node.values[2], str) else ""
                name = re.sub(r"[\x00-\x1f]", "", label(node.values[1] if len(node.values) > 1 else "")).strip()
                models[key] = _Model(key, name[:512] or "Object", kind, self.props(node))
        for key, model in models.items():
            model.parent = next((parent for parent, _ in self.above.get(key, ()) if parent in models), None)
            model.geometry = next((item for item, _, _ in self.linked(key, "Geometry", "Mesh")), None)
            model.materials = [item for item, _, _ in self.linked(key, "Material")]
        for key, model in models.items():
            seen, current = {key}, model.parent
            while current is not None:
                if current in seen:
                    raise FbxError("The FBX file links its objects in a circle")
                seen.add(current)
                current = models[current].parent
            if model.parent is not None:
                models[model.parent].children.append(key)
        return models

    def in_order(self) -> list[_Model]:
        """Every model after the one it is linked to."""
        waiting = [key for key, model in self.models.items() if model.parent is None][::-1]
        result = []
        while waiting:
            model = self.models[waiting.pop()]
            result.append(model)
            waiting += model.children[::-1]
        return result

    def below_parent(self, model: _Model, **moment) -> np.ndarray:
        local = model.local(**moment)
        if model.parent is not None and int(_one(model.props, "InheritType", 1.0)) == 2:
            # The size of the parent does not reach this one, only its place and turn.
            size = np.array(_three(self.models[model.parent].props, "Lcl Scaling", (1.0,) * 3))
            if (size != 0.0).all():
                turn = local.copy()
                turn[:, :3, 3] = 0.0
                local = _shift(local[:, :3, 3]) @ _sized(1.0 / size) @ turn
        return local

    def worlds(self) -> dict[int, np.ndarray]:
        result = {}
        for model in self.in_order():
            local = self.below_parent(model)[0]
            result[model.key] = result[model.parent] @ local if model.parent is not None else local
        return result


def _basis(settings) -> np.ndarray:
    """Turns the file's directions and units into meters with Z up."""
    axes, signs = [], []
    for name, usual in (("CoordAxis", 0), ("FrontAxis", 2), ("UpAxis", 1)):
        axes.append(int(_one(settings, name, usual)))
        signs.append(-1.0 if _one(settings, name + "Sign", 1.0) < 0.0 else 1.0)
    if sorted(axes) != [0, 1, 2]:
        axes, signs = [0, 2, 1], [1.0, 1.0, 1.0]
    scale = _one(settings, "UnitScaleFactor", 1.0) / 100.0  # the file tells centimeters
    if not 1e-9 < scale < 1e9:
        scale = 0.01
    result = np.eye(4)
    result[:3, :3] = 0.0
    result[0, axes[0]], result[1, axes[1]], result[2, axes[2]] = signs[0], -signs[1], signs[2]
    result[:3, :3] *= scale
    return result


# Surfaces ------------------------------------------------------------------------------------

def _per_corner(layer: Node, name: str, index_name: str, width: int, corners, owner) -> np.ndarray | None:
    """The values of a layer for every polygon corner, or None when they do not fit the mesh."""
    data = layer.array(name)
    if data is None or not len(data) or len(data) % width:
        return None
    data = data.reshape(-1, width)
    mapping = layer.value("MappingInformationType")
    if mapping == "ByPolygonVertex":
        spots = np.arange(len(corners))
    elif mapping in ("ByVertex", "ByVertice"):
        spots = corners
    elif mapping == "ByPolygon":
        spots = owner
    elif mapping == "AllSame":
        spots = np.zeros(len(corners), dtype=np.int64)
    else:
        return None
    missing = None
    if layer.value("ReferenceInformationType") in ("IndexToDirect", "Index"):
        index = layer.array(index_name, np.int64)
        if index is not None:
            if not len(spots) or spots.max() >= len(index):
                return None
            spots = index[spots]
            missing = spots < 0
            spots = np.where(missing, 0, spots)
    if not len(spots) or spots.max() >= len(data):
        return None
    result = data[spots]
    if missing is not None:
        result[missing] = 0.0
    return result if np.isfinite(result).all() else None


def _surface(file: _File, geometry: Node, name: str) -> _Surface | None:
    points = geometry.array("Vertices")
    codes = geometry.array("PolygonVertexIndex", np.int64)
    if points is None or codes is None or len(points) < 9 or len(codes) < 3:
        return None
    if len(points) % 3 or not np.isfinite(points).all():
        raise FbxError(f"{name}: the points of this model are damaged")
    points = points.reshape(-1, 3)
    if len(points) > MAX_POINTS or len(codes) > 6 * MAX_POINTS:
        raise FbxError(f"{name} has more points than Nexus accepts")
    ends = np.flatnonzero(codes < 0)
    codes = codes[:ends[-1] + 1] if len(ends) else codes[:0]
    corners = np.where(codes < 0, ~codes, codes)
    if len(corners) and corners.max() >= len(points):
        raise FbxError(f"{name}: a polygon uses a point that is not there")
    starts = np.concatenate(([0], ends[:-1] + 1)).astype(np.int64) if len(ends) else np.zeros(0, dtype=np.int64)
    counts = ends + 1 - starts
    owner = np.repeat(np.arange(len(starts)), counts)
    flat = corners.tolist()
    faces = [tuple(flat[start:end + 1]) for start, end in zip(starts.tolist(), ends.tolist())]
    good = np.array([len(face) > 2 and len(set(face)) == len(face) for face in faces], dtype=bool)
    if not good.any():
        return None
    if not good.all():
        file.warn(f"{name}: {int((~good).sum()):,} polygon(s) without an area were left out.")
    kept = good[owner]
    faces = [face for face, keep in zip(faces, good.tolist()) if keep]
    splits = np.cumsum(counts[good])[:-1].tolist()

    uv_maps = {}
    for layer in geometry.all("LayerElementUV"):
        uvs = _per_corner(layer, "UV", "UVIndex", 2, corners, owner)
        title = str(layer.value("Name", "") or "UVMap").strip()[:240] or "UVMap"
        if uvs is None:
            file.warn(f"{name}: the UV map {title} is damaged and was left out.")
            continue
        base, number = title, 2
        while title in uv_maps:
            title, number = f"{base}.{number:03}", number + 1
        rows = list(map(tuple, uvs[kept].tolist()))
        uv_maps[title] = [rows[a:b] for a, b in zip([0, *splits], [*splits, len(rows)])]

    slots = [0] * len(faces)
    layer = geometry.first("LayerElementMaterial")
    if layer is not None and layer.value("MappingInformationType") == "ByPolygon":
        listed = layer.array("Materials", np.int64)
        if listed is not None and len(listed) == len(good):
            slots = listed[good].tolist()
    elif layer is not None:
        listed = layer.array("Materials", np.int64)
        if listed is not None and len(listed):
            slots = [int(listed[0])] * len(faces)

    smoothing = _smoothing(geometry, points, faces, good, kept, corners, owner, starts)
    if geometry.first("LayerElementColor") is not None:
        file.warn("Vertex colors are not read.")
    return _Surface(points, faces, uv_maps, slots, smoothing)


def _smoothing(geometry, points, faces, good, kept, corners, owner, starts) -> list[int]:
    layer = geometry.first("LayerElementSmoothing")
    if layer is not None:
        values = layer.array("Smoothing", np.int64)
        mapping = layer.value("MappingInformationType")
        if values is not None and mapping == "ByPolygon" and len(values) == len(good):
            return (values[good] & 0xFFFFFFFF).tolist()  # these are the smoothing groups of 3ds Max
        edges = geometry.array("Edges", np.int64)
        if values is not None and mapping == "ByEdge" and edges is not None and len(edges) == len(values) \
                and len(edges) and edges.min() >= 0 and edges.max() < len(corners):
            following = np.arange(1, len(corners) + 1)
            following[np.append(starts[1:], len(corners)) - 1] = starts
            hard = edges[values == 0]
            pairs = np.column_stack((corners[hard], corners[following[hard]]))
            return groups_from_edges(points, faces, [True] * len(faces), pairs[pairs[:, 0] != pairs[:, 1]])
    layer = geometry.first("LayerElementNormal")
    if layer is not None:
        normals = _per_corner(layer, "Normals", "NormalsIndex", 3, corners, owner)
        if normals is not None:
            return groups_from_normals(points, faces, normals[kept])
    return []


def _placed(surface: _Surface, matrix, material_ids, rename=None) -> MeshData:
    """The mesh with its points moved by a matrix. A mirrored one is turned right side out."""
    points = surface.points @ matrix[:3, :3].T + matrix[:3, 3]
    faces, uv_maps = surface.faces, surface.uv_maps
    if np.linalg.det(matrix[:3, :3]) < 0.0:
        faces = [face[::-1] for face in faces]
        uv_maps = {name: [row[::-1] for row in rows] for name, rows in uv_maps.items()}
    else:
        uv_maps = {name: list(rows) for name, rows in uv_maps.items()}
    mesh = MeshData(list(map(tuple, points.tolist())), list(faces), uv_maps, next(iter(uv_maps), None),
                    list(material_ids), list(surface.smoothing))
    mesh.validate()
    return mesh


# Materials and pictures ------------------------------------------------------------------------

class _Materials:
    def __init__(self, file: _File, source: Path, most_bytes: int, cancel_event):
        self.file, self.folder, self.stem = file, source.resolve().parent, source.stem
        self.most_bytes, self.cancel_event = most_bytes, cancel_event
        self.assets: dict[str, bytes] = {}
        self.media_types: dict[str, str] = {}
        self.made: dict[int, Material] = {}
        self.uv_choice: dict[str, str] = {}  # the UV map a material asks for
        self._pictures: dict[int, str | None] = {}

    def of(self, key: int) -> Material:
        if key not in self.made:
            self.made[key] = self._material(key)
        return self.made[key]

    def _material(self, key: int) -> Material:
        node = self.file.nodes[key]
        props, own = self.file.props(node), properties(node)
        name = re.sub(r"[\x00-\x1f]", "", label(node.values[1] if len(node.values) > 1 else "")).strip()
        factor = _one(props, "DiffuseFactor", 1.0)
        color = [min(1.0, max(0.0, value * factor)) for value in _three(props, "DiffuseColor", (0.8, 0.8, 0.8))]
        # Programs disagree about how to store this; Unity and Blender read it the same way.
        alpha = 1.0 - _one(props, "TransparencyFactor", 0.0)
        if alpha in (0.0, 1.0):
            alpha = _one(own, "Opacity", 1.0 - _three(props, "TransparentColor")[0])
        maps = {}
        for child, _node, wire in self.file.linked(key, "Texture"):
            self._add_map(maps, name, child, wire)
        for layered, _node, wire in self.file.linked(key, "LayeredTexture"):
            for child, _picture, _wire in self.file.linked(layered, "Texture"):
                self._add_map(maps, name, child, wire)
                self.file.warn(f"{name}: only the first picture of a layered texture was read.")
                break
        if "diffuse" in maps:
            color = [1.0, 1.0, 1.0]
        material = Material(name=name[:512] or "Material",
                            diffuse_color=(*color, alpha if 0.0 < alpha <= 1.0 else 1.0),
                            texture_maps={role: asset for role, (asset, _uv) in maps.items()})
        if maps.get("diffuse", (None, ""))[1]:
            self.uv_choice[material.id] = maps["diffuse"][1]
        return material

    def _add_map(self, maps, name, texture: int, wire: str) -> None:
        role = _MAPS.get(wire)
        if role is None:
            self.file.warn(f"{name}: a picture for “{wire or 'an unknown use'}” has no place in Nexus and was left out.")
            return
        if role in maps:
            return
        node = self.file.nodes[texture]
        asset = self._picture(texture, node)
        if asset is None:
            return
        props = properties(node)
        if (_three(props, "Scaling", (1.0,) * 3)[:2] != (1.0, 1.0) or _three(props, "Translation")[:2] != (0.0, 0.0)
                or any(_three(props, "Rotation"))):
            self.file.warn(f"{name}: the tiling or offset of a picture is not read. Set it in the UV Editor.")
        chosen = (props.get("UVSet") or [""])[0]
        maps[role] = (asset, chosen if isinstance(chosen, str) else "")

    def _picture(self, texture: int, node: Node) -> str | None:
        if texture in self._pictures:
            return self._pictures[texture]
        self._pictures[texture] = None
        check_cancelled(self.cancel_event)
        paths, payload = [], b""
        for source in (node, *(video for _key, video, _wire in self.file.linked(texture, "Video"))):
            for entry in ("RelativeFilename", "FileName", "Filename"):
                value = source.value(entry)
                if isinstance(value, str) and value.strip():
                    paths.append(value.strip())
            payload = payload or raw_content(source.first("Content"))
        shown = PureWindowsPath(paths[0]).name if paths else "a picture"
        if not payload:
            found = self._look_for(paths)
            if found is None:
                self.file.warn(f"The picture {shown} was not found. Put it in the same folder as the FBX file and "
                               "import again.")
                return None
            payload = found
        if len(payload) > MAX_PICTURE_BYTES or sum(map(len, self.assets.values())) + len(payload) > self.most_bytes:
            self.file.warn(f"The picture {shown} is too large for this project and was left out.")
            return None
        try:
            media_type = _texture_media_type(Path(shown), payload)
        except ValueError:
            self.file.warn(f"The picture {shown} is of a kind Nexus cannot show. Save it as PNG or JPG.")
            return None
        asset = f"sha256:{hashlib.sha256(payload).hexdigest()}"
        self.assets[asset], self.media_types[asset] = payload, media_type
        self._pictures[texture] = asset
        return asset

    def _look_for(self, paths) -> bytes | None:
        """Find a picture near the FBX file. Other places on the computer are never opened."""
        tries = []
        for text in paths:
            path = PureWindowsPath(text)
            if not path.is_absolute() and not path.drive and not path.root:
                tries.append(self.folder.joinpath(*path.parts))
            if path.name:
                tries += [self.folder / path.name, self.folder / f"{self.stem}.fbm" / path.name]
                tries += [self.folder / folder / path.name for folder in PICTURE_FOLDERS]
        for item in tries:
            try:
                item = item.resolve(strict=True)
                if item.is_relative_to(self.folder) and item.is_file() and 0 < item.stat().st_size <= MAX_PICTURE_BYTES:
                    return item.read_bytes()
            except (OSError, ValueError):
                continue
        return None


# Skeletons -----------------------------------------------------------------------------------

@dataclass
class _Skin:
    """How the bones hold one mesh."""
    binds: dict  # bone key -> (place of the bone, place of the mesh) when they were joined, or None
    weights: list  # (bone key, point numbers, weights)


def _matrix(node: Node | None, name: str) -> np.ndarray | None:
    values = node.array(name) if node is not None else None
    if values is None or len(values) != 16 or not np.isfinite(values).all():
        return None
    result = values.reshape(4, 4).T.copy()  # FBX lists matrices column by column
    result[3] = (0.0, 0.0, 0.0, 1.0)
    return result if abs(np.linalg.det(result[:3, :3])) > 1e-18 else None


def _skin(file: _File, geometry: int) -> _Skin | None:
    binds, weights = {}, []
    for skin, _node, _wire in file.linked(geometry, "Deformer", "Skin"):
        for cluster, node, _link in file.linked(skin, "Deformer", "Cluster"):
            bone = next((key for key, _model, _w in file.linked(cluster, "Model")), None)
            if bone is None:
                continue
            place, mesh = _matrix(node, "TransformLink"), _matrix(node, "Transform")
            binds.setdefault(bone, (place, place @ mesh) if place is not None and mesh is not None else None)
            points, values = node.array("Indexes", np.int64), node.array("Weights")
            if points is not None and values is not None and len(points) == len(values):
                weights.append((bone, points, values))
    return _Skin(binds, weights) if binds else None


@dataclass
class _Rig:
    skeleton: Skeleton
    ids: dict  # bone key -> Nexus bone ID
    parents: dict  # bone key -> bone key
    rest: dict  # bone key -> place at rest, in Nexus directions
    size: float  # what the file's bones were scaled by


def _bone_parent(file: _File, key: int, bones) -> int | None:
    current = file.models[key].parent
    while current is not None and current not in bones:
        current = file.models[current].parent
    return current


def _rigs(file: _File, skins: dict[int, _Skin], worlds, title: str) -> list[_Rig]:
    """One skeleton for every set of bones that belongs together."""
    bones = {key for key, model in file.models.items() if model.kind in _BONES}
    for skin in skins.values():
        bones |= set(skin.binds)
    parents = {key: _bone_parent(file, key, bones) for key in bones}
    tops = {}
    for key in bones:
        top = key
        while parents[top] is not None:
            top = parents[top]
        tops[key] = top
    joined = {top: top for top in tops.values()}

    def head(top):
        while joined[top] != top:
            top = joined[top]
        return top

    for skin in skins.values():  # bones that hold the same mesh are one skeleton
        first, *others = {head(tops[key]) for key in skin.binds}
        for other in others:
            joined[head(other)] = head(first)
    sets = defaultdict(list)
    for model in file.in_order():
        if model.key in bones:
            sets[head(tops[model.key])].append(model.key)

    posed = {}
    for node in file.nodes.values():
        if node.name == "Pose" and len(node.values) > 2 and node.values[2] == "BindPose":
            for item in node.all("PoseNode"):
                matrix = _matrix(item, "Matrix")
                if matrix is not None:
                    posed.setdefault(item.value("Node"), matrix)
    rigs = []
    for keys in sets.values():
        if len(keys) > MAX_BONES:  # leave out helpers that hold nothing
            used = {key for skin in skins.values() for key in skin.binds}
            needed = set()
            for key in used & set(keys):
                while key is not None and key not in needed:
                    needed.add(key)
                    key = parents[key]
            if not 1 <= len(needed) <= MAX_BONES:
                file.warn(f"A skeleton with {len(keys):,} bones was left out. Nexus skeletons can have at most "
                          f"{MAX_BONES} bones, so its models come in without it.")
                continue
            file.warn(f"{len(keys) - len(needed):,} bones that hold no surface were left out, because a skeleton "
                      f"can have at most {MAX_BONES} bones.")
            keys = [key for key in keys if key in needed]
        rigs.append(_rig(file, keys, parents, skins, posed, worlds, title if len(sets) == 1 else None))
    return rigs


def _rig(file: _File, keys, parents, skins, posed, worlds, title) -> _Rig:
    chosen = set(keys)
    parents = {key: parents[key] if parents[key] in chosen else None for key in keys}
    held = {}
    for skin in skins.values():
        for key, bind in skin.binds.items():
            if bind is not None:
                held.setdefault(key, bind[0])
    rest = {}
    for key in keys:  # parents come first
        parent = parents[key]
        if key in held:
            rest[key] = held[key]
        elif key in posed:
            rest[key] = posed[key]
        elif parent is not None:
            rest[key] = rest[parent] @ np.linalg.inv(worlds[parent]) @ worlds[key]
        else:
            rest[key] = worlds[key]
    back = np.linalg.inv(file.basis)
    rest = {key: file.basis @ matrix @ back for key, matrix in rest.items()}
    lengths = np.linalg.norm(rest[keys[0]][:3, :3], axis=0)
    size = float(lengths.mean()) if np.ptp(lengths) < 1e-3 * lengths.mean() else 1.0
    size = size if size > 1e-9 else 1.0
    for matrix in rest.values():
        matrix[:3, :3] /= size
        if np.linalg.det(matrix[:3, :3]) < 0.0 and size != 1.0:
            file.warn("Some bones are mirrored. Check the pose before exporting this skeleton.")
    names, entries = {}, []
    children = defaultdict(list)
    for key in keys:
        if parents[key] is not None:
            children[parents[key]].append(key)
    for key in keys:
        base = name = file.models[key].name[:120]
        number = 2
        while name.casefold() in names:
            name, number = f"{base}_{number}", number + 1
        names[name.casefold()] = key
        spot = rest[key][:3, 3]
        entry = {"key": key, "name": name, "parent": parents[key], "matrix": tuple(map(tuple, rest[key].tolist()))}
        if children[key]:
            tail = np.mean([rest[child][:3, 3] for child in children[key]], axis=0)
        elif parents[key] is not None:
            tail = spot + (spot - rest[parents[key]][:3, 3]) * 0.5
        else:
            tail = spot
        if np.linalg.norm(tail - spot) > 1e-6:
            entry["tail"] = tuple(tail.tolist())
        elif children[key] or parents[key] is not None:
            entry["tail"] = tuple((spot + (0.0, 0.0, 0.05)).tolist())
        entries.append(entry)
    try:
        skeleton = _make_skeleton((title or file.models[keys[0]].name)[:256], entries, "fbx")
    except SkeletonImportError as exc:
        raise FbxError(str(exc)) from exc
    ids = {names[bone.name.casefold()]: bone.id for bone in skeleton.bones}
    return _Rig(skeleton, ids, parents, rest, size)


def _bound(file: _File, surface: _Surface, skin: _Skin, rig: _Rig, geometric, world, material_ids, name) -> tuple:
    """The mesh at rest and the weights that hold it."""
    count = len(surface.points)
    rows: list[dict[str, float]] = [{} for _ in range(count)]
    for bone, points, values in skin.weights:
        bone_id = rig.ids.get(bone)
        good = (points >= 0) & (points < count) & np.isfinite(values) & (values > 1e-7)
        if bone_id is None:
            continue
        for point, value in zip(points[good].tolist(), values[good].tolist()):
            rows[point][bone_id] = rows[point].get(bone_id, 0.0) + value
    for index, row in enumerate(rows):
        total = sum(row.values())
        if row:
            rows[index] = {bone: min(1.0, value / total) for bone, value in row.items()}
    loose = sum(1 for row in rows if not row)
    if loose:
        file.warn(f"{name}: {loose:,} point(s) are not held by any bone. Give them weights before exporting "
                  "for a virtual world.")
    places = [bind[1] for bind in skin.binds.values() if bind is not None]
    place = places[0] if places else world
    basis, back = file.basis, np.linalg.inv(file.basis)
    mesh = _placed(surface, basis @ place @ geometric, material_ids)
    # A mesh can have been joined in another pose than the rest of the skeleton. Then it is moved into that one.
    changes, needed = {}, False
    for bone, bind in skin.binds.items():
        if bind is None or bone not in rig.ids:
            continue
        joined = basis @ bind[0] @ back
        joined[:3, :3] /= rig.size
        change = rig.rest[bone] @ np.linalg.inv(joined) @ basis @ bind[1] @ np.linalg.inv(place) @ back
        changes[rig.ids[bone]] = change
        spots = np.array(mesh.vertices)
        reach = max(1e-6, float(np.ptp(spots, axis=0).max()))
        needed = needed or np.abs(spots @ change[:3, :3].T + change[:3, 3] - spots).max() > 1e-4 * reach
    if needed:
        spots = np.array(mesh.vertices)
        moved, sums = np.zeros_like(spots), np.zeros(len(spots))
        for bone_id, change in changes.items():
            share = np.array([row.get(bone_id, 0.0) for row in rows])
            moved += share[:, None] * (spots @ change[:3, :3].T + change[:3, 3])
            sums += share
        spots = moved + (1.0 - sums)[:, None] * spots
        mesh.vertices = list(map(tuple, spots.tolist()))
        file.warn(f"{name} was joined to its skeleton in another pose, so it was moved into the shared rest pose.")
    return mesh, rows


# Animation -----------------------------------------------------------------------------------

def _sampled(node: Node, seconds: np.ndarray) -> np.ndarray | None:
    """The values of one curve at these times."""
    times, values = node.array("KeyTime", np.int64), node.array("KeyValueFloat")
    if times is None or values is None or not len(times) or len(times) != len(values) \
            or not np.isfinite(values).all() or (np.diff(times) <= 0).any():
        return None
    times = times / TICKS
    if len(times) == 1:
        return np.full(len(seconds), values[0])
    flags, repeats = node.array("KeyAttrFlags", np.int64), node.array("KeyAttrRefCount", np.int64)
    data = node.array("KeyAttrDataFloat")
    kinds, slopes = np.full(len(times), 4), np.zeros((len(times), 4))
    if flags is not None and repeats is not None and len(flags) == len(repeats) and (repeats >= 0).all() \
            and repeats.sum() == len(times):
        kinds = np.repeat(flags, repeats)
        if data is not None and len(data) == 4 * len(flags):
            slopes = np.repeat(np.nan_to_num(data.reshape(-1, 4)), repeats, axis=0)
        else:
            kinds = np.where(kinds & 8, 4, kinds)
    spot = np.clip(np.searchsorted(times, seconds, side="right") - 1, 0, len(times) - 2)
    width = times[spot + 1] - times[spot]
    part = np.clip((seconds - times[spot]) / width, 0.0, 1.0)
    first, second = values[spot], values[spot + 1]
    result = first + (second - first) * part
    kind = kinds[spot]
    curved = (kind & 8) != 0
    leave, arrive = slopes[spot, 0] * width, slopes[spot, 1] * width
    square, cube = part * part, part * part * part
    bend = ((2 * cube - 3 * square + 1) * first + (cube - 2 * square + part) * leave
            + (3 * square - 2 * cube) * second + (cube - square) * arrive)
    result = np.where(curved, bend, result)
    stepped = np.where(part >= 1.0, second, np.where((kind & 0x100) != 0, second, first))
    return np.where((kind & 2) != 0, stepped, result)


def _keys(frames, values, most_off: float) -> list[AnimationKeyframe]:
    """Keys for a sampled curve, without those on a straight line between their neighbors."""
    keep = np.ones(len(values), dtype=bool)
    if len(values) > 2:
        keep[1:-1] = np.abs(values[1:-1] * 2.0 - values[:-2] - values[2:]) > most_off
    return [AnimationKeyframe(frame, value) for frame, value in zip(frames[keep].tolist(), values[keep].tolist())]


def _quaternions(turns: np.ndarray) -> np.ndarray:
    """(w, x, y, z) for rotation matrices, without jumps between two moments."""
    result = np.empty((len(turns), 4))
    for index, m in enumerate(turns):
        table = np.array((
            (m[0, 0] + m[1, 1] + m[2, 2], 0.0, 0.0, 0.0),
            (m[2, 1] - m[1, 2], m[0, 0] - m[1, 1] - m[2, 2], 0.0, 0.0),
            (m[0, 2] - m[2, 0], m[0, 1] + m[1, 0], m[1, 1] - m[0, 0] - m[2, 2], 0.0),
            (m[1, 0] - m[0, 1], m[0, 2] + m[2, 0], m[1, 2] + m[2, 1], m[2, 2] - m[0, 0] - m[1, 1])))
        value = np.linalg.eigh(table)[1][:, -1]  # reads only the lower half
        if index and value @ result[index - 1] < 0.0 or not index and value[0] < 0.0:
            value = -value
        result[index] = value
    return result


def _pure_turns(linear: np.ndarray) -> np.ndarray:
    left, _sizes, right = np.linalg.svd(linear)
    turns = left @ right
    wrong = np.linalg.det(turns) < 0.0
    left[wrong, :, 2] *= -1.0
    return np.where(wrong[:, None, None], left @ right, turns)


def _clips(file: _File, rigs: list[_Rig], cancel_event, progress) -> list[AnimationClip]:
    clips, elsewhere, resized = [], False, False
    stacks = [(key, node) for key, node in file.nodes.items() if node.name == "AnimationStack"]
    bones = {key for rig in rigs for key in rig.ids}
    for number, (stack, node) in enumerate(stacks):
        check_cancelled(cancel_event)
        report_progress(progress, number, len(stacks), "Reading animations")
        name = label(node.values[1] if len(node.values) > 1 else "")
        name = (name.rsplit("|", 1)[-1].strip() or f"Animation {number + 1}")[:512]
        layers = [key for key, _node, _wire in file.linked(stack, "AnimationLayer")]
        if len(layers) > 1:
            file.warn(f"Animation {name}: only the first of its {len(layers)} layers was read.")
        curves = defaultdict(dict)  # model -> setting -> three curves
        for wiring, wire_node, _wire in file.linked(layers[0], "AnimationCurveNode") if layers else ():
            for model, setting in file.above.get(wiring, ()):
                if model in file.models and setting in ("Lcl Translation", "Lcl Rotation", "Lcl Scaling"):
                    start = properties(wire_node)
                    three = [(None, _one(start, letter, math.nan)) for letter in ("d|X", "d|Y", "d|Z")]
                    for _key, curve, letter in file.linked(wiring, "AnimationCurve"):
                        if letter in ("d|X", "d|Y", "d|Z"):
                            three["XYZ".index(letter[-1])] = (curve, math.nan)
                    curves[model][setting] = three
        moving = {model for model, settings in curves.items()
                  if any(curve is not None for three in settings.values() for curve, _value in three)}
        if not moving:
            continue
        props = properties(node)
        start, stop = (_one(props, item, math.nan) for item in ("LocalStart", "LocalStop"))
        spans = [curve.array("KeyTime", np.int64) for model in moving for three in curves[model].values()
                 for curve, _value in three if curve is not None]
        spans = [span for span in spans if span is not None and len(span)]
        if not spans:
            continue
        if not stop > start:
            start, stop = min(span.min() for span in spans), max(span.max() for span in spans)
        first = math.ceil(start / TICKS * file.frame_rate - 1e-6)
        last = max(first, math.floor(stop / TICKS * file.frame_rate + 1e-6))
        if last - first + 1 > MAX_FRAMES or abs(first) > 1e9:
            file.warn(f"Animation {name} is longer than {MAX_FRAMES:,} frames and was left out.")
            continue
        frames = np.arange(first, last + 1, dtype=float)
        seconds = frames / file.frame_rate
        places: dict[int, np.ndarray] = {}

        def place(key):
            """Where a model is below its parent at every frame."""
            if key not in places:
                model, moment = file.models[key], {}
                for setting, entry, usual in (("Lcl Translation", "move", 0.0), ("Lcl Rotation", "turn", 0.0),
                                              ("Lcl Scaling", "size", 1.0)):
                    if setting in curves.get(key, ()):
                        still = _three(model.props, setting, (usual,) * 3)
                        columns = []
                        for axis, (curve, value) in enumerate(curves[key][setting]):
                            sampled = _sampled(curve, seconds) if curve is not None else None
                            if sampled is None:
                                sampled = np.full(len(seconds), still[axis] if math.isnan(value) else value)
                            columns.append(sampled)
                        moment[entry] = np.column_stack(columns)
                places[key] = np.broadcast_to(file.below_parent(model, **moment), (len(frames), 4, 4))
            return places[key]

        made, back = [], np.linalg.inv(file.basis)
        for rig in rigs:
            for key, bone_id in rig.ids.items():
                parent, chain, current = rig.parents[key], [], key
                while current is not None and current != parent:
                    chain.append(current)
                    current = file.models[current].parent
                local = np.eye(4)
                for item in chain[::-1]:
                    local = local @ place(item)
                local = file.basis @ local @ back
                rest = rig.rest[key]
                if parent is None:
                    local[:, :3, :3] /= rig.size
                else:
                    local[:, :3, 3] *= rig.size
                    rest = np.linalg.solve(rig.rest[parent], rest)
                delta = np.linalg.solve(rest, local)
                sizes = np.linalg.norm(delta[:, :3, :3], axis=1)
                resized = resized or bool(np.abs(sizes - 1.0).max() > 0.01)
                moves = delta[:, :3, 3]
                turns = _quaternions(_pure_turns(delta[:, :3, :3]))
                if np.abs(moves).max() > 1e-6:
                    made += [AnimationCurve(rig.skeleton.id, bone_id, "translation", axis,
                                            _keys(frames, moves[:, axis], 1e-8)) for axis in range(3)]
                if np.abs(turns[:, 1:]).max() > 1e-6:
                    made += [AnimationCurve(rig.skeleton.id, bone_id, "rotation_quaternion", axis,
                                            _keys(frames, turns[:, axis], 1e-8)) for axis in range(4)]
        ancestors = {key for item in bones for key in _up(file, item)}
        elsewhere = elsewhere or bool(moving - ancestors)
        if not made:
            continue
        if sum(len(curve.keyframes) for curve in made) > MAX_KEYS:
            file.warn(f"Animation {name} has too many keys and was left out.")
            continue
        clips.append(AnimationClip(str(uuid.uuid4()), name, file.frame_rate, made, "fbx", {"take": name}))
    if elsewhere:
        file.warn("Animation of objects without a skeleton is not read.")
    if resized:
        file.warn("Bones that change their size during an animation keep their size in Nexus.")
    return clips


def _up(file: _File, key):
    while key is not None:
        yield key
        key = file.models[key].parent


# Everything together --------------------------------------------------------------------------

def _load(path, cancel_event, progress) -> tuple[Path, _File]:
    source = Path(path).expanduser()
    size = source.stat().st_size
    if not 0 < size <= fbx_file.MAX_FBX_BYTES:
        raise FbxError("FBX files can be at most 512 MiB")
    root, _version = fbx_file.read(source.read_bytes(), cancel_event=cancel_event, progress=progress)
    file = _File(root)
    _right_avatar_size(file)
    return source, file


def _right_avatar_size(file: _File) -> None:
    """Avatar files often say centimeters although they were made in meters, or the other way round."""
    spots = {model.name: key for key, model in file.models.items() if model.name in ("mPelvis", "mHead")}
    if len(spots) != 2:
        return
    worlds = file.worlds()
    pelvis, head = (file.basis @ worlds[spots[name]][:, 3] for name in ("mPelvis", "mHead"))
    reach = float(np.linalg.norm(head - pelvis))
    if not reach > 0.0:
        return
    factor = 10.0 ** round(math.log10(0.6 / reach))  # about 0.6 m in every avatar
    if factor in (0.001, 0.01, 100.0, 1000.0):
        file.basis[:3, :3] *= factor
        change = f"{factor:g} times larger" if factor > 1.0 else f"{1.0 / factor:g} times smaller"
        file.warn(f"This avatar was stored in the wrong units, so it was made {change} to get a normal height.")


def _unit_in(scale) -> float:
    """The part of a size that only comes from other units, so 100 in a Blender file becomes 1."""
    sizes = np.abs(scale)
    middle = float(np.exp(np.log(sizes).mean()))
    for unit in UNIT_SCALES:
        if np.abs(sizes / unit - 1.0).max() < 1e-3:
            return unit
    return next((unit for unit in (1000.0, 100.0, 0.01, 0.001) if 0.25 < middle / unit < 4.0), 1.0)


def import_fbx(path: str | os.PathLike[str], scene: Scene, *, max_asset_bytes: int = MAX_PICTURE_BYTES,
               cancel_event=None, progress=None) -> FbxImportResult:
    """Add the models, skeletons and animations of an FBX file to a scene."""
    try:
        source, file = _load(path, cancel_event, progress)
        return _import(source, file, scene, max_asset_bytes, cancel_event, progress)
    except (OSError, MemoryError, np.linalg.LinAlgError, OverflowError) as exc:
        raise FbxError(f"Could not read the FBX file: {exc}") from exc


def _import(source: Path, file: _File, scene: Scene, max_asset_bytes, cancel_event, progress) -> FbxImportResult:
    worlds = file.worlds()
    order = file.in_order()
    basis, back = file.basis, np.linalg.inv(file.basis)
    materials = _Materials(file, source, max_asset_bytes, cancel_event)
    surfaces: dict[int, _Surface | None] = {}
    skins: dict[int, _Skin] = {}
    points = 0
    with_mesh = [model for model in order if model.geometry is not None]
    for number, model in enumerate(with_mesh):
        check_cancelled(cancel_event)
        report_progress(progress, number, len(with_mesh), "Reading models")
        if model.geometry not in surfaces:
            surfaces[model.geometry] = _surface(file, file.nodes[model.geometry], model.name)
        surface = surfaces[model.geometry]
        if surface is None:
            file.warn(f"{model.name} has no polygons and was left out.")
            continue
        points += len(surface.points)
        if points > MAX_POINTS:
            raise FbxError(f"The FBX file has more than {MAX_POINTS:,} points")
        skin = _skin(file, model.geometry)
        if skin is not None:
            skins[model.key] = skin
    rigs = _rigs(file, skins, worlds, source.stem)
    shaped = [model for model in with_mesh if surfaces[model.geometry] is not None]
    if not shaped:
        raise FbxError("This FBX file holds a skeleton but no models. Use Import Skeleton in the Avatar tab"
                       if rigs else "This FBX file holds no models with polygons")

    objects: dict[str, SceneObject] = {}
    used: dict[str, Material] = {}
    # Which models stay: surfaces, and empty helpers that hold several of them together as a group.
    still = {model.key for model in shaped
             if model.key not in skins or not any(set(skins[model.key].binds) & set(rig.ids) for rig in rigs)}
    kept, direct = set(still), {}
    for model in reversed(order):
        inside = [item for child in model.children for item in ([child] if child in kept else direct.get(child, []))]
        direct[model.key] = inside
        if (model.key not in still and model.kind not in _BONES and model.geometry is None
                and len(inside) > 1 and not any(model.key in rig.ids for rig in rigs)):
            kept.add(model.key)

    new_ids: dict[int, str] = {}
    actual: dict[int, np.ndarray] = {}  # the place each new object really got
    on_bones = 0
    for number, model in enumerate(order):
        check_cancelled(cancel_event)
        report_progress(progress, number, len(order), "Building the models")
        surface = surfaces.get(model.geometry) if model.geometry is not None else None
        if model.key not in kept and surface is None:
            continue
        obj = SceneObject(str(uuid.uuid4()), model.name, MeshData([], []))
        obj.hidden = not _one(model.props, "Show", 1.0) or not _one(model.props, "Visibility", 1.0)
        slots = []
        if surface is not None:
            chosen = [materials.of(key) for key in model.materials]
            slots = [chosen[slot] if 0 <= slot < len(chosen) else None for slot in surface.slots]
            used.update({item.id: item for item in slots if item is not None})
        ids = [item.id if item is not None else None for item in slots]
        single = len(set(ids)) == 1
        if single:
            obj.material_id = ids[0]
        ids = [] if single else ids
        world = basis @ worlds[model.key] @ back
        if model.key in kept:
            parent, above = model.parent, False
            while parent is not None and parent not in kept:
                above = above or file.models[parent].kind in _BONES
                parent = file.models[parent].parent
            on_bones += above
            under = actual[parent] if parent is not None else np.eye(4)
            obj.parent_id = new_ids.get(parent)
            local = np.linalg.solve(under, world)
            try:
                obj.position, obj.rotation_degrees, scale, _exact = closest_transform(local, (1.0,) * 3, model.name)
            except ViewportRenderError:
                file.warn(f"{model.name} is squeezed flat, so it was placed without a size.")
                obj.position, scale = tuple(local[:3, 3].tolist()), (1.0, 1.0, 1.0)
            unit = _unit_in(scale)
            obj.scale = tuple(value if unit == 1.0 else round(value / unit, 6) or value / unit for value in scale)
            placed = np.eye(4)
            turn = _turned(obj.rotation_degrees)[0]
            placed[:3, :3], placed[:3, 3] = turn[:3, :3] * obj.scale, obj.position
            actual[model.key] = under @ placed
            new_ids[model.key] = obj.id
            if surface is None:
                obj.group = "closed"
            else:
                rest = np.linalg.solve(actual[model.key], world)
                if np.abs(rest - np.eye(4)).max() < 1e-9 * max(1.0, float(np.abs(world).max())):
                    rest = np.eye(4)
                obj.mesh = _placed(surface, rest @ basis @ model.geometric(), ids)
        else:
            skin = skins[model.key]
            rig = next(rig for rig in rigs if set(skin.binds) & set(rig.ids))
            obj.mesh, rows = _bound(file, surface, skin, rig, model.geometric(), worlds[model.key], ids, model.name)
            if any(rows):
                obj.skin_binding = SkinBinding(rig.skeleton.id, list(obj.mesh.vertices), rows,
                                               [dict(row) for row in rows], "source_confirmed")
                rig.skeleton.mesh_object_ids.append(obj.id)
                rig.skeleton.mesh_object_id = rig.skeleton.mesh_object_ids[0]
        if surface is not None:
            wanted = next((materials.uv_choice[item.id] for item in slots
                           if item is not None and item.id in materials.uv_choice), None)
            if wanted in obj.mesh.uv_maps:
                obj.mesh.active_uv_map = wanted
        objects[obj.id] = obj
    clips = _clips(file, rigs, cancel_event, progress)
    _remarks(file, order, on_bones)

    new = {"objects": objects, "materials": used, "skeletons": {rig.skeleton.id: rig.skeleton for rig in rigs},
           "animation_clips": {clip.id: clip for clip in clips}}
    try:
        for name, items in new.items():
            getattr(scene, name).update(items)
        scene.validate()
    except ValueError as exc:
        for name, items in new.items():
            for key in items:
                getattr(scene, name).pop(key, None)
        raise FbxError(f"The FBX file could not be added: {exc}") from exc
    pictures = {asset for item in used.values() for asset in item.texture_maps.values()}
    return FbxImportResult(tuple(objects), tuple(file.warnings),
                           {key: value for key, value in materials.assets.items() if key in pictures},
                           {key: value for key, value in materials.media_types.items() if key in pictures})


def _remarks(file: _File, order, on_bones: int) -> None:
    kinds = {model.kind for model in order}
    if kinds & {"Camera", "CameraSwitcher", "Light"}:
        file.warn("Cameras and lights are not read.")
    if any(node.name == "Geometry" and len(node.values) > 2 and node.values[2] == "Shape"
           for node in file.nodes.values()):
        file.warn("Morph targets (shape keys) are not read; the models come in with their basic shape.")
    if any(node.name == "Geometry" and len(node.values) > 2 and node.values[2] not in ("Mesh", "Shape")
           for node in file.nodes.values()):
        file.warn("Lines and curved surfaces are not read. Turn them into an Editable Poly before exporting the FBX.")
    if "LodGroup" in kinds:
        file.warn("The file holds several LOD models of the same object. All of them were read.")
    if on_bones:
        file.warn(f"{on_bones} model(s) are linked to a bone without weights. They are in the right place, but do not "
                  "follow the skeleton.")


def import_fbx_skeleton(path: str | os.PathLike[str]) -> SkeletonImportResult:
    """Read only the skeleton of an FBX file."""
    try:
        source, file = _load(path, None, None)
        skins = {}
        for model in file.in_order():
            skin = _skin(file, model.geometry) if model.geometry is not None else None
            if skin is not None:
                skins[model.key] = skin
        rigs = _rigs(file, skins, file.worlds(), source.stem)
    except (OSError, MemoryError, FbxError, np.linalg.LinAlgError, OverflowError) as exc:
        raise SkeletonImportError(f"Could not read the FBX skeleton: {exc}") from exc
    if not rigs:
        raise SkeletonImportError("This FBX file contains no skeleton")
    rig = max(rigs, key=lambda item: len(item.ids))
    notes = ["The bones were read in the pose they were joined to their models. Models, weights and animation "
             "come in with Import Model."]
    if len(rigs) > 1:
        notes.append(f"The file holds {len(rigs)} skeletons; the largest one was read.")
    return SkeletonImportResult(rig.skeleton, "fbx", tuple(notes))
