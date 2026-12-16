# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded Maya ASCII polygon-mesh import using Aurora's pure-Python parser."""

from __future__ import annotations

from dataclasses import dataclass
import math
import os
from pathlib import Path

from .scene import MeshData, Scene, SceneError
from ._vendor.maya_ascii import ma_model, ma_parser


MAX_MA_BYTES = 128 * 1024 * 1024
MAX_MA_MESHES = 100_000
MAX_MA_VERTICES = 2_000_000
MAX_MA_FACES = 2_000_000
_ROTATION_ORDERS = ("XYZ", "YZX", "ZXY", "XZY", "YXZ", "ZYX")


class MayaAsciiImportError(ValueError):
    """A Maya ASCII file is malformed, unsupported, or exceeds safe limits."""


@dataclass(frozen=True)
class MayaAsciiImportResult:
    object_ids: tuple[str, ...]
    warnings: tuple[str, ...]


_IDENTITY = (
    (1.0, 0.0, 0.0, 0.0),
    (0.0, 1.0, 0.0, 0.0),
    (0.0, 0.0, 1.0, 0.0),
    (0.0, 0.0, 0.0, 1.0),
)


def _multiply(left, right):
    result = tuple(tuple(sum(left[r][k] * right[k][c] for k in range(4)) for c in range(4)) for r in range(4))
    if any(not math.isfinite(value) for row in result for value in row):
        raise MayaAsciiImportError("Maya transform exceeds the numeric range")
    return result


def _translation(x, y, z):
    return ((1.0, 0.0, 0.0, x), (0.0, 1.0, 0.0, y), (0.0, 0.0, 1.0, z), (0.0, 0.0, 0.0, 1.0))


def _rotation(values, order):
    result = _IDENTITY
    for axis in order:
        angle = math.radians(values["XYZ".index(axis)])
        cosine, sine = math.cos(angle), math.sin(angle)
        if axis == "X":
            matrix = ((1.0, 0.0, 0.0, 0.0), (0.0, cosine, -sine, 0.0), (0.0, sine, cosine, 0.0), (0.0, 0.0, 0.0, 1.0))
        elif axis == "Y":
            matrix = ((cosine, 0.0, sine, 0.0), (0.0, 1.0, 0.0, 0.0), (-sine, 0.0, cosine, 0.0), (0.0, 0.0, 0.0, 1.0))
        else:
            matrix = ((cosine, -sine, 0.0, 0.0), (sine, cosine, 0.0, 0.0), (0.0, 0.0, 1.0, 0.0), (0.0, 0.0, 0.0, 1.0))
        result = _multiply(matrix, result)
    return result


def _triple(node, attr, default):
    try:
        values = ma_parser.as_floats(node.attr_tokens(attr))
    except (AttributeError, TypeError, ValueError):
        values = []
    result = [value if math.isfinite(value) else default[index] for index, value in enumerate(values[:3])]
    return tuple(result + list(default[len(result):]))


def _node_local(node, parsed_scene):
    linear = parsed_scene.cm_per_unit
    angular = parsed_scene.deg_per_unit
    tx, ty, tz = (value * linear for value in _triple(node, "t", (0.0, 0.0, 0.0)))
    rx, ry, rz = (value * angular for value in _triple(node, "r", (0.0, 0.0, 0.0)))
    sx, sy, sz = _triple(node, "s", (1.0, 1.0, 1.0))
    if any(abs(value) <= 1e-15 for value in (sx, sy, sz)):
        raise MayaAsciiImportError(f"Maya transform {node.name!r} has a singular scale")
    try:
        order_index = int(float((node.attr_tokens("ro") or ["0"])[0]))
    except (ValueError, OverflowError):
        order_index = 0
    order = _ROTATION_ORDERS[order_index] if 0 <= order_index < len(_ROTATION_ORDERS) else "XYZ"
    translate = _translation(tx, ty, tz)
    rotate = _rotation((rx, ry, rz), order)
    scale = ((sx, 0.0, 0.0, 0.0), (0.0, sy, 0.0, 0.0), (0.0, 0.0, sz, 0.0), (0.0, 0.0, 0.0, 1.0))

    if node.ntype == "joint":
        jox, joy, joz = (value * angular for value in _triple(node, "jo", (0.0, 0.0, 0.0)))
        joint_orient = _rotation((jox, joy, joz), "XYZ")
        return _multiply(_multiply(_multiply(translate, joint_orient), rotate), scale)

    def vector(attr):
        return tuple(value * linear for value in _triple(node, attr, (0.0, 0.0, 0.0)))

    rpx, rpy, rpz = vector("rp")
    spx, spy, spz = vector("sp")
    rpt = _translation(*vector("rpt"))
    spt = _translation(*vector("spt"))
    rax, ray, raz = (value * angular for value in _triple(node, "ra", (0.0, 0.0, 0.0)))
    rotate_axis = _rotation((rax, ray, raz), "XYZ")
    shxy, shxz, shyz = _triple(node, "sh", (0.0, 0.0, 0.0))
    shear = ((1.0, shxy, shxz, 0.0), (0.0, 1.0, shyz, 0.0), (0.0, 0.0, 1.0, 0.0), (0.0, 0.0, 0.0, 1.0))
    sequence = (
        translate, rpt, _translation(rpx, rpy, rpz), rotate, rotate_axis,
        _translation(-rpx, -rpy, -rpz), spt, _translation(spx, spy, spz),
        shear, scale, _translation(-spx, -spy, -spz),
    )
    result = _IDENTITY
    for transform in sequence:
        result = _multiply(result, transform)
    return result


def _point(matrix, point):
    source = (*point, 1.0)
    x, y, z = (sum(matrix[r][c] * source[c] for c in range(4)) for r in range(3))
    # Maya stores mesh points in centimetres and uses Y-up; Aurora stores meters/Z-up.
    result = (x / 100.0, -z / 100.0, y / 100.0)
    if any(not math.isfinite(value) for value in result):
        raise MayaAsciiImportError("Maya mesh transform produced a non-finite vertex")
    return result


def _world_matrices(parsed_scene):
    world = {}
    visiting = set()

    def resolve(name, depth=0):
        if name in world:
            return world[name]
        if depth > 256:
            raise MayaAsciiImportError("Maya DAG hierarchy exceeds the 256-level safety limit")
        if name in visiting:
            raise MayaAsciiImportError("Maya DAG hierarchy contains a parent cycle")
        node = parsed_scene.nodes.get(name)
        if node is None or node.ntype not in ("transform", "joint"):
            return _IDENTITY
        visiting.add(name)
        local = _node_local(node, parsed_scene)
        parent = parsed_scene.nodes.get(node.parent) if node.parent else None
        parent_world = resolve(parent.name, depth + 1) if parent and parent.ntype in ("transform", "joint") else _IDENTITY
        result = _multiply(parent_world, local)
        visiting.remove(name)
        world[name] = result
        return result

    for name in parsed_scene.order:
        node = parsed_scene.nodes[name]
        if node.ntype in ("transform", "joint"):
            resolve(name)
    return world


def _mesh_data(source_mesh, world):
    if len(source_mesh.verts) > MAX_MA_VERTICES or len(source_mesh.faces) > MAX_MA_FACES:
        raise MayaAsciiImportError(f"Maya mesh {source_mesh.name!r} exceeds standalone geometry limits")
    if not source_mesh.verts or not source_mesh.faces:
        raise MayaAsciiImportError(f"Maya mesh {source_mesh.name!r} contains no complete polygon faces")
    matrix = world.get(source_mesh.name, _IDENTITY)
    vertices = [_point(matrix, point) for point in source_mesh.verts]
    faces = [tuple(face) for face in source_mesh.faces]
    uv_maps = {}
    if source_mesh.uv_sets:
        uv_name, coordinates = source_mesh.uv_sets[0]
        face_indices = source_mesh.face_uv_sets[0] if source_mesh.face_uv_sets else []
        if not uv_name or len(uv_name) > 256:
            uv_name = "map1"
        uv_faces = []
        any_indices = False
        for face_index, face in enumerate(faces):
            indices = face_indices[face_index] if face_index < len(face_indices) else None
            if indices is None:
                uv_faces.append([(0.0, 0.0)] * len(face))
                continue
            if len(indices) != len(face) or any(type(index) is not int or not 0 <= index < len(coordinates) for index in indices):
                raise MayaAsciiImportError(f"Maya mesh {source_mesh.name!r} has invalid UV indices")
            any_indices = True
            uv_faces.append([tuple(coordinates[index][:2]) for index in indices])
        if any_indices:
            uv_maps[uv_name] = uv_faces
    mesh = MeshData(vertices, faces, uv_maps, next(iter(uv_maps), None))
    try:
        mesh.validate()
    except SceneError as exc:
        raise MayaAsciiImportError(f"Maya mesh {source_mesh.name!r} is invalid: {exc}") from exc
    return mesh


def import_maya_ascii(path: str | os.PathLike[str], scene: Scene) -> MayaAsciiImportResult:
    """Import stored polygon mesh data from a Maya ASCII scene; no MEL is run."""
    source = Path(path).expanduser()
    try:
        if source.suffix.casefold() != ".ma":
            raise MayaAsciiImportError("Maya ASCII import requires a .ma file")
        if source.stat().st_size > MAX_MA_BYTES:
            raise MayaAsciiImportError("Maya ASCII file exceeds the 128 MiB import limit")
        parsed = ma_parser.parse_file(str(source))
        if not parsed.nodes:
            raise MayaAsciiImportError("Maya ASCII file contains no scene nodes")
        model = ma_model.extract(parsed)
        extracted = model.meshes()
        if not extracted:
            raise MayaAsciiImportError("Maya ASCII file contains no stored polygon mesh geometry")
        if len(extracted) > MAX_MA_MESHES:
            raise MayaAsciiImportError("Maya ASCII file contains too many meshes")
        matrices = _world_matrices(parsed)
        prepared = [(mesh.name, _mesh_data(mesh, matrices)) for mesh in extracted if not mesh.hidden]
        if not prepared:
            raise MayaAsciiImportError("Maya ASCII file contains no visible polygon meshes")
    except MayaAsciiImportError:
        raise
    except (OSError, UnicodeError, ValueError, TypeError, IndexError, OverflowError) as exc:
        raise MayaAsciiImportError(f"Could not safely parse Maya ASCII file: {exc}") from exc

    candidate = Scene.from_dict(scene.to_dict())
    created = tuple(candidate.add_mesh(name, mesh).id for name, mesh in prepared)
    candidate.validate()
    for object_id in created:
        scene.objects[object_id] = candidate.objects[object_id]
    warnings = list(model.warnings)
    if parsed.references:
        warnings.append(f"{len(parsed.references)} external Maya reference(s) were recorded but not loaded")
    if parsed.skipped:
        warnings.append(f"{parsed.skipped} damaged or unsupported Maya ASCII statement(s) were skipped by the parser")
    if any(mesh.is_skinned for mesh in extracted):
        warnings.append("Skin weights and rig deformation are not imported; skinned meshes use their stored base geometry")
    warnings.append("Maya materials, animation, curves, cameras, lights, display layers, and DAG hierarchy are not imported")
    return MayaAsciiImportResult(created, tuple(dict.fromkeys(warnings)))
