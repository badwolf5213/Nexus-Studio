# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded Maya ASCII polygon-mesh import using Nexus's pure-Python parser."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import mimetypes
import math
import os
from pathlib import Path

from .scene import Material, MeshData, Scene, SceneError
from .smoothing import groups_from_edges
from ._vendor.maya_ascii import ma_model, ma_parser


MAX_MA_BYTES = 128 * 1024 * 1024
MAX_MA_MESHES = 100_000
MAX_MA_VERTICES = 2_000_000
MAX_MA_FACES = 2_000_000
MAX_MA_TEXTURE_BYTES = 128 * 1024 * 1024
MAX_MA_TOTAL_TEXTURE_BYTES = 256 * 1024 * 1024
_ROTATION_ORDERS = ("XYZ", "YZX", "ZXY", "XZY", "YXZ", "ZYX")


class MayaAsciiImportError(ValueError):
    """A Maya ASCII file is malformed, unsupported, or exceeds safe limits."""


@dataclass(frozen=True)
class MayaAsciiImportResult:
    object_ids: tuple[str, ...]
    warnings: tuple[str, ...]
    assets: dict[str, bytes] | None = None
    media_types: dict[str, str] | None = None


def _read_maya_texture(source: Path, raw_path: str, remaining_bytes: int) -> tuple[bytes, str]:
    """Read one Maya file texture from beside the selected scene, safely bounded."""
    # Maya commonly stores Windows separators even when the scene is moved to
    # another OS. Resolve those as relative paths without allowing references
    # to escape the folder the user selected for import.
    normalized = raw_path.replace("\\", "/")
    relative = Path(normalized)
    if (not normalized or relative.is_absolute() or ":" in relative.parts[0]
            or any(part in {"", ".", ".."} for part in relative.parts)
            or any(token in normalized for token in ("<UDIM>", "<UVTILE>", "####"))):
        raise MayaAsciiImportError("texture path is absolute, animated, tiled, or outside the selected Maya folder")
    root = source.parent.resolve()
    image_path = (root / relative).resolve(strict=True)
    try:
        image_path.relative_to(root)
    except ValueError as exc:
        raise MayaAsciiImportError("texture path resolves outside the selected Maya folder") from exc
    if not image_path.is_file():
        raise MayaAsciiImportError("texture path is not a regular file")
    size = image_path.stat().st_size
    if size <= 0 or size > min(MAX_MA_TEXTURE_BYTES, remaining_bytes):
        raise MayaAsciiImportError("texture is empty or exceeds the Maya texture import limit")
    with image_path.open("rb") as stream:
        payload = stream.read(min(MAX_MA_TEXTURE_BYTES, remaining_bytes) + 1)
    if len(payload) != size:
        raise MayaAsciiImportError("texture changed while it was being read")
    media_type = mimetypes.guess_type(image_path.name)[0]
    if payload.startswith(b"\x89PNG\r\n\x1a\n"):
        media_type = "image/png"
    elif payload.startswith(b"\xff\xd8\xff"):
        media_type = "image/jpeg"
    elif payload.startswith(b"BM"):
        media_type = "image/bmp"
    elif len(payload) >= 18 and payload[2] in (2, 3, 10, 11):
        media_type = "image/tga"
    if media_type not in {"image/png", "image/jpeg", "image/bmp", "image/tga"}:
        raise MayaAsciiImportError("texture format is unsupported or unrecognized")
    return payload, media_type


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
    # Maya stores mesh points in centimetres and uses Y-up; Nexus stores meters/Z-up.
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
    for set_index, (uv_name, coordinates) in enumerate(source_mesh.uv_sets):
        face_indices = source_mesh.face_uv_sets[set_index] if set_index < len(source_mesh.face_uv_sets) else []
        if not isinstance(uv_name, str) or not uv_name or len(uv_name) > 256:
            uv_name = f"map{set_index + 1}"
        if uv_name in uv_maps:
            raise MayaAsciiImportError(f"Maya mesh {source_mesh.name!r} has duplicate UV set names")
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
    if source_mesh.edges:
        mesh.face_smoothing = groups_from_edges(
            vertices, faces, [True] * len(faces),
            [(start, end) for start, end, hard in source_mesh.edges if hard])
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
        prepared = [(mesh, _mesh_data(mesh, matrices)) for mesh in extracted if not mesh.hidden]
        if not prepared:
            raise MayaAsciiImportError("Maya ASCII file contains no visible polygon meshes")
    except MayaAsciiImportError:
        raise
    except (OSError, UnicodeError, ValueError, TypeError, IndexError, OverflowError) as exc:
        raise MayaAsciiImportError(f"Could not safely parse Maya ASCII file: {exc}") from exc

    model_materials = model.materials()
    material_by_set = {}
    for set_name, source_material in model_materials.items():
        color = source_material.color
        transparency = source_material.transparency
        alpha = 1.0 - max((max(0.0, min(1.0, float(value))) for value in transparency), default=0.0)
        rgba = tuple(max(0.0, min(1.0, float(value))) for value in color[:3]) + (alpha,)
        material_by_set[set_name] = Material(name=source_material.name, diffuse_color=rgba)

    warnings = list(model.warnings)
    assets: dict[str, bytes] = {}
    media_types: dict[str, str] = {}
    total_texture_bytes = 0
    source_material_by_id = {material.id: source_material
                             for set_name, source_material in model_materials.items()
                             if (material := material_by_set.get(set_name)) is not None}
    for material in material_by_set.values():
        source_material = source_material_by_id[material.id]
        for source_role, role in (("baseColor", "diffuse"), ("normal", "normal")):
            texture_path = source_material.maya_textures.get(source_role)
            if not texture_path:
                continue
            try:
                payload, media_type = _read_maya_texture(
                    source, texture_path, MAX_MA_TOTAL_TEXTURE_BYTES - total_texture_bytes,
                )
            except (OSError, ValueError, RuntimeError) as exc:
                warnings.append(f"Maya material {source_material.name!r} {source_role} texture was not imported: {exc}")
                continue
            asset_id = f"sha256:{hashlib.sha256(payload).hexdigest()}"
            if asset_id not in assets:
                assets[asset_id] = payload
                media_types[asset_id] = media_type
                total_texture_bytes += len(payload)
            material.texture_maps[role] = asset_id
        if source_material.maya_textures.get("emissive"):
            warnings.append(f"Maya material {source_material.name!r} has an emissive map; Nexus's classic material model has no emissive map role")
        if source_material.maya_textures and any(
            key not in {"baseColor", "normal", "emissive"} for key in source_material.maya_textures
        ):
            warnings.append(f"Maya material {source_material.name!r} has additional texture roles that are not represented")
    mesh_groups = model.mesh_material_map()
    prepared_with_materials = []
    used_materials: dict[str, Material] = {}
    for source_mesh, mesh in prepared:
        assignments: list[str | None] = [None] * len(mesh.faces)
        for set_name, face_indices in mesh_groups.get(source_mesh.shape, ()):
            material = material_by_set.get(set_name)
            if material is None:
                warnings.append(f"Maya mesh {source_mesh.name!r} references an unsupported shading set {set_name!r}")
                continue
            indices = range(len(mesh.faces)) if face_indices is None else face_indices
            for face_index in indices:
                if type(face_index) is not int or not 0 <= face_index < len(mesh.faces):
                    raise MayaAsciiImportError(f"Maya mesh {source_mesh.name!r} has an invalid material face assignment")
                if assignments[face_index] is not None and assignments[face_index] != material.id:
                    raise MayaAsciiImportError(f"Maya mesh {source_mesh.name!r} assigns one face to multiple materials")
                assignments[face_index] = material.id
            used_materials[material.id] = material
        if any(assignments):
            mesh.face_material_ids = assignments
        prepared_with_materials.append((source_mesh.name, mesh))

    candidate = Scene.from_dict(scene.to_dict())
    for material in used_materials.values():
        candidate.add_material(material)
    created = tuple(candidate.add_mesh(name, mesh).id for name, mesh in prepared_with_materials)
    candidate.validate()
    for object_id in created:
        scene.objects[object_id] = candidate.objects[object_id]
    for material_id, material in used_materials.items():
        scene.materials[material_id] = material
    if parsed.references:
        warnings.append(f"{len(parsed.references)} external Maya reference(s) were recorded but not loaded")
    if parsed.skipped:
        warnings.append(f"{parsed.skipped} damaged or unsupported Maya ASCII statement(s) were skipped by the parser")
    if any(mesh.is_skinned for mesh in extracted):
        warnings.append("Skin weights and rig deformation are not imported; skinned meshes use their stored base geometry")
    warnings.append("Maya material names, diffuse colors/transparency, per-face assignments, UV sets, and supported diffuse/normal images are imported when present; texture placement/color-space, animation, curves, cameras, lights, display layers, DAG hierarchy, color sets, and skin weights are not represented by this mesh importer")
    return MayaAsciiImportResult(created, tuple(dict.fromkeys(warnings)), assets, media_types)
