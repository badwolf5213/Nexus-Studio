# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded, Blender-free skeleton hierarchy import from Maya ASCII and COLLADA."""

from __future__ import annotations

from dataclasses import dataclass
import math
import os
from pathlib import Path
import re
import uuid
import xml.etree.ElementTree as ET

from .collada_io import MAX_XML_DEPTH, MAX_XML_ELEMENTS, _tag, _transform_matrix
from ._vendor import blendfile
from .blend_io import (MAX_BLEND_BLOCKS, MAX_BLEND_FILE_BYTES, MAX_BLEND_OBJECTS,
                       BlendImportError, _bounded_payload, _data_block, _pointer,
                       _validate_blocks, import_blend)
from .maya_ascii_io import MAX_MA_BYTES, MayaAsciiImportError, _world_matrices
from ._vendor.maya_ascii import ma_parser
from .rigging import Bone, RiggingError, Skeleton, SkinBinding
from .scene import Scene

MAX_SKELETON_SOURCE_BYTES = 128 * 1024 * 1024


class SkeletonImportError(ValueError):
    """A source does not contain a supported, safe skeleton hierarchy."""


@dataclass(frozen=True)
class SkeletonImportResult:
    skeleton: Skeleton
    source_format: str
    warnings: tuple[str, ...]


def _mul(a, b):
    return tuple(tuple(sum(a[row][k] * b[k][column] for k in range(4))
                       for column in range(4)) for row in range(4))


def _inv_affine(matrix):
    a = [list(matrix[row][:3]) + [1.0 if row == column else 0.0 for column in range(3)]
         for row in range(3)]
    for column in range(3):
        pivot = max(range(column, 3), key=lambda row: abs(a[row][column]))
        if abs(a[pivot][column]) < 1e-12:
            raise SkeletonImportError("Skeleton contains a singular bone transform")
        a[column], a[pivot] = a[pivot], a[column]
        scale = a[column][column]
        a[column] = [value / scale for value in a[column]]
        for row in range(3):
            if row != column:
                factor = a[row][column]
                a[row] = [a[row][i] - factor * a[column][i] for i in range(6)]
    linear = [row[3:] for row in a]
    offset = tuple(-sum(linear[row][column] * matrix[column][3] for column in range(3))
                   for row in range(3))
    return tuple(tuple(linear[row][column] for column in range(3)) + (offset[row],)
                 for row in range(3)) + ((0.0, 0.0, 0.0, 1.0),)


def _basis(up_axis: str, scale: float):
    if up_axis == "Y_UP":
        rows = ((1.0, 0.0, 0.0), (0.0, 0.0, -1.0), (0.0, 1.0, 0.0))
    elif up_axis == "X_UP":
        rows = ((0.0, 1.0, 0.0), (0.0, 0.0, -1.0), (1.0, 0.0, 0.0))
    else:
        rows = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
    return tuple(tuple(rows[row][column] * scale for column in range(3)) + (0.0,)
                 for row in range(3)) + ((0.0, 0.0, 0.0, 1.0),)


def _maya_basis(vertical_axis: int, sign: float, scale: float):
    # Maya does not serialize a reliable scene up-axis in every ASCII file.
    # Classic SL avatar skeletons identify vertical by mPelvis -> mHead.
    if vertical_axis == 0:
        rows = ((0.0, 0.0, -sign), (0.0, 1.0, 0.0), (sign, 0.0, 0.0))
    elif vertical_axis == 1:
        rows = ((1.0, 0.0, 0.0), (0.0, 0.0, -sign), (0.0, sign, 0.0))
    else:
        rows = ((1.0, 0.0, 0.0), (0.0, sign, 0.0), (0.0, 0.0, sign))
    return tuple(tuple(rows[row][column] * scale for column in range(3)) + (0.0,)
                 for row in range(3)) + ((0.0, 0.0, 0.0, 1.0),)


def _convert_matrix(matrix, up_axis: str, scale: float):
    basis = _basis(up_axis, scale)
    converted = _mul(_mul(basis, matrix), _inv_affine(basis))
    if any(not math.isfinite(value) for row in converted for value in row):
        raise SkeletonImportError("Skeleton transform contains non-finite values")
    return converted


def _dae_node_transform(node):
    """Read node transforms with COLLADA's row-major 16-number matrix order."""
    result = ((1.0, 0.0, 0.0, 0.0), (0.0, 1.0, 0.0, 0.0),
              (0.0, 0.0, 1.0, 0.0), (0.0, 0.0, 0.0, 1.0))
    for item in node:
        kind = _tag(item)
        if kind == "matrix":
            try:
                values = [float(value) for value in (item.text or "").split()]
            except ValueError as exc:
                raise SkeletonImportError("COLLADA joint matrix contains invalid numbers") from exc
            if len(values) != 16 or any(not math.isfinite(value) for value in values):
                raise SkeletonImportError("COLLADA joint matrix must contain 16 finite values")
            local = tuple(tuple(values[row * 4:row * 4 + 4]) for row in range(4))
        elif kind in {"translate", "rotate", "scale", "lookat", "skew"}:
            wrapper = ET.Element("node")
            transform = ET.Element(item.tag, item.attrib)
            transform.text = item.text
            wrapper.append(transform)
            local = _transform_matrix(wrapper)
        else:
            continue
        result = _mul(result, local)
    return result


def _make_skeleton(name: str, entries, source: str) -> Skeleton:
    if not entries:
        raise SkeletonImportError("The file contains no joint hierarchy")
    if len(entries) > 256:
        raise SkeletonImportError("Skeleton has more than the 256-bone safety limit")
    remaining = {entry["key"]: entry for entry in entries}
    if len(remaining) != len(entries):
        raise SkeletonImportError("Skeleton joint IDs are not unique")
    if any(entry["parent"] is not None and entry["parent"] not in remaining for entry in entries):
        raise SkeletonImportError("Skeleton joint references a missing parent")
    ordered = []
    while remaining:
        ready = [entry for entry in entries if entry["key"] in remaining
                 and (entry["parent"] is None or entry["parent"] not in remaining)]
        if not ready:
            raise SkeletonImportError("Skeleton has a missing parent or cyclic joint hierarchy")
        for entry in ready:
            ordered.append(entry)
            remaining.pop(entry["key"])
    entries = ordered
    ids = {entry["key"]: str(uuid.uuid4()) for entry in entries}
    children = {entry["key"]: [] for entry in entries}
    for entry in entries:
        if entry["parent"] in children:
            children[entry["parent"]].append(entry["key"])
    bones = []
    for entry in entries:
        matrix = entry["matrix"]
        head = tuple(matrix[row][3] for row in range(3))
        child = next((item for item in entries if item["key"] in children[entry["key"]]), None)
        if "tail" in entry:
            tail = tuple(entry["tail"])
        elif child is not None:
            tail = tuple(child["matrix"][row][3] for row in range(3))
        else:
            # Use the source bone's local Y axis as a visible leaf direction.
            direction = tuple(matrix[row][1] for row in range(3))
            length = math.sqrt(sum(value * value for value in direction))
            if length < 1e-9:
                direction, length = (0.0, 0.0, 1.0), 1.0
            tail = tuple(head[axis] + direction[axis] * 0.05 / length for axis in range(3))
        if math.dist(head, tail) < 1e-8:
            tail = (head[0], head[1], head[2] + 0.01)
        bones.append(Bone(ids[entry["key"]], entry["name"],
                          ids.get(entry["parent"]), head, tail,
                          rest_matrix=matrix))
    skeleton = Skeleton(str(uuid.uuid4()), name, bones=bones,
                        profile_id=f"imported_{source}_hierarchy")
    try:
        skeleton.validate()
    except RiggingError as exc:
        raise SkeletonImportError(f"Imported skeleton is invalid: {exc}") from exc
    return skeleton


def _import_ma(source: Path) -> SkeletonImportResult:
    try:
        parsed = ma_parser.parse_file(str(source))
        nodes = parsed.of_type("joint")
        if not nodes:
            raise SkeletonImportError("Maya ASCII file contains no joint nodes")
        if len(nodes) > 256:
            raise SkeletonImportError("Maya ASCII skeleton exceeds the 256-bone limit")
        matrices = _world_matrices(parsed)
        by_name = {node.name: node for node in nodes}
        pelvis = matrices.get("mPelvis")
        head = matrices.get("mHead")
        if pelvis is not None and head is not None:
            up_vector = tuple(head[axis][3] - pelvis[axis][3] for axis in range(3))
            vertical_axis = max(range(3), key=lambda axis: abs(up_vector[axis]))
            vertical_sign = 1.0 if up_vector[vertical_axis] >= 0 else -1.0
            avatar_height = abs(up_vector[vertical_axis])
        else:
            points = [tuple(matrices[node.name][axis][3] for axis in range(3)) for node in nodes]
            vertical_axis = max(range(3), key=lambda axis: max(p[axis] for p in points) - min(p[axis] for p in points))
            vertical_sign = 1.0
            avatar_height = max(p[vertical_axis] for p in points) - min(p[vertical_axis] for p in points)
        # Some SL authoring files label coordinates as centimeters while
        # storing the standard avatar joint positions in meters. Use the
        # characteristic body-height range instead of blindly scaling 100x.
        unit_scale = 0.01 if avatar_height > 10.0 else 1.0
        basis = _maya_basis(vertical_axis, vertical_sign, unit_scale)
        entries = []
        for node in nodes:
            parent_name = node.parent
            while parent_name and parent_name not in by_name:
                parent = parsed.nodes.get(parent_name)
                parent_name = parent.parent if parent else None
            world = matrices[node.name]
            converted = _mul(_mul(basis, world), _inv_affine(basis))
            key = node.name
            entries.append({"key": key, "name": node.name,
                            "parent": parent_name if parent_name in by_name else None,
                            "matrix": converted})
        return SkeletonImportResult(_make_skeleton(source.stem, entries, "maya_ascii"), "ma",
                                    ("Maya joints and full rest transforms were imported. Skin weights, Maya animation, controls, and helper nodes are not imported.",))
    except SkeletonImportError:
        raise
    except (OSError, UnicodeError, ValueError, TypeError, IndexError, OverflowError, MayaAsciiImportError) as exc:
        raise SkeletonImportError(f"Could not safely read Maya ASCII skeleton: {exc}") from exc


def _reject_xml_entities(source: Path) -> None:
    pattern = re.compile(rb"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
    overlap = b""
    with source.open("rb") as stream:
        while chunk := stream.read(64 * 1024):
            data = overlap + chunk
            if pattern.search(data):
                raise SkeletonImportError("DTD and entity declarations are not accepted in skeleton files")
            overlap = data[-64:]


def _import_dae(source: Path) -> SkeletonImportResult:
    _reject_xml_entities(source)
    try:
        root = ET.parse(source).getroot()
        if sum(1 for _ in root.iter()) > MAX_XML_ELEMENTS:
            raise SkeletonImportError("COLLADA exceeds the 500,000-element safety limit")
        ns = root.tag.partition("}")[0] + "}" if "}" in root.tag else ""
        unit = root.find(f"{ns}asset/{ns}unit")
        try:
            scale = float(unit.get("meter", "1")) if unit is not None else 1.0
        except (TypeError, ValueError) as exc:
            raise SkeletonImportError("COLLADA unit scale is invalid") from exc
        if not math.isfinite(scale) or scale <= 0 or scale > 1_000_000:
            raise SkeletonImportError("COLLADA unit scale is outside the supported range")
        axis_node = root.find(f"{ns}asset/{ns}up_axis")
        up_axis = (axis_node.text or "Z_UP").strip() if axis_node is not None else "Z_UP"
        if up_axis not in {"X_UP", "Y_UP", "Z_UP"}:
            raise SkeletonImportError("COLLADA up-axis is not supported")
        scene = root.find(f"{ns}scene")
        instance = scene.find(f"{ns}instance_visual_scene") if scene is not None else None
        scenes = {item.get("id"): item for item in root.findall(f"{ns}library_visual_scenes/{ns}visual_scene")}
        visual = scenes.get(instance.get("url", "").lstrip("#")) if instance is not None else None
        if visual is None:
            raise SkeletonImportError("COLLADA scene does not reference a visual scene")
        entries = []
        keys = set()

        def visit(node, parent_matrix, parent_joint, depth):
            if depth > MAX_XML_DEPTH:
                raise SkeletonImportError("COLLADA skeleton hierarchy is too deep")
            local = _dae_node_transform(node)
            world = _mul(parent_matrix, local)
            current_parent = parent_joint
            if node.get("type", "").upper() == "JOINT":
                key = node.get("id") or node.get("sid") or node.get("name")
                label = node.get("name") or node.get("sid") or key
                if not key or key in keys or not label:
                    raise SkeletonImportError("COLLADA joints must have unique IDs and names")
                keys.add(key)
                entries.append({"key": key, "name": label,
                                "parent": parent_joint,
                                "matrix": _convert_matrix(world, up_axis, scale)})
                current_parent = key
            for child in node.findall(f"{ns}node"):
                visit(child, world, current_parent, depth + 1)

        for node in visual.findall(f"{ns}node"):
            visit(node, ((1.0, 0.0, 0.0, 0.0), (0.0, 1.0, 0.0, 0.0),
                         (0.0, 0.0, 1.0, 0.0), (0.0, 0.0, 0.0, 1.0)), None, 1)
        return SkeletonImportResult(_make_skeleton(source.stem, entries, "collada"), "dae",
                                    ("COLLADA joint hierarchy and rest transforms were imported. The source skin controller, vertex weights, and animation clips are not imported by this skeleton-only workflow.",))
    except SkeletonImportError:
        raise
    except (OSError, ET.ParseError, ValueError, TypeError, IndexError, OverflowError) as exc:
        raise SkeletonImportError(f"Could not safely read COLLADA skeleton: {exc}") from exc


def _blend_matrix(block, field: bytes, label: str):
    try:
        values = block.get(field)
    except (KeyError, ValueError, AssertionError, IndexError) as exc:
        raise SkeletonImportError(f"Blender armature is missing its {label}") from exc
    if not isinstance(values, (list, tuple)) or len(values) != 16 or any(
            isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)
            for value in values):
        raise SkeletonImportError(f"Blender armature has an invalid {label}")
    # Blender stores float[4][4] matrices in row order with row-vector
    # transforms; transpose into Aurora's column-vector affine convention.
    return tuple(tuple(float(values[column * 4 + row]) for column in range(4))
                 for row in range(4))


def _blend_point(matrix, value, label):
    if not isinstance(value, (tuple, list)) or len(value) != 3 or any(
            isinstance(part, bool) or not isinstance(part, (int, float)) or not math.isfinite(part)
            for part in value):
        raise SkeletonImportError(f"Blender armature contains an invalid {label}")
    point = tuple(sum(matrix[row][column] * (*value, 1.0)[column] for column in range(4))
                  for row in range(3))
    if any(not math.isfinite(part) for part in point):
        raise SkeletonImportError(f"Blender armature {label} exceeds the numeric range")
    return point


def _import_blend(source: Path) -> SkeletonImportResult:
    handle = None
    reader = None
    try:
        handle, _temporary = _bounded_payload(source, MAX_BLEND_FILE_BYTES)
        _validate_blocks(handle)
        reader = blendfile.BlendFile(handle)
        if len(reader.blocks) > MAX_BLEND_BLOCKS:
            raise SkeletonImportError("Blender file contains too many data blocks")
        armatures = [block for block in reader.find_blocks_from_code(b"AR")
                     if block.dna_type_name == "bArmature"]
        objects = reader.find_blocks_from_code(b"OB")
        if len(objects) > MAX_BLEND_OBJECTS:
            raise SkeletonImportError("Blender file contains too many objects")
        arms_by_address = {block.addr_old: block for block in armatures}
        candidates = []
        for obj in objects:
            pointer = _pointer(obj, (b"data",))
            armature = arms_by_address.get(pointer)
            if armature is not None:
                candidates.append((obj, armature))
        unique = {arm.addr_old: (obj, arm) for obj, arm in candidates}
        if len(unique) != 1:
            raise SkeletonImportError(
                "Blender file must contain exactly one armature object; choose a rigged .dae or .ma for multiple-armature files"
            )
        arm_object, armature = next(iter(unique.values()))
        object_matrix = _blend_matrix(arm_object, b"obmat", "armature object transform")
        bone_ptr = _pointer(armature, (b"bonebase", b"first"))
        if not bone_ptr:
            raise SkeletonImportError("Blender armature contains no bones")
        seen = set()
        entries = []

        def visit_list(pointer, depth=0):
            if depth > MAX_XML_DEPTH:
                raise SkeletonImportError("Blender bone hierarchy exceeds the 256-level limit")
            while pointer:
                if pointer in seen:
                    raise SkeletonImportError("Blender bone hierarchy contains a duplicate or cycle")
                seen.add(pointer)
                bone = _data_block(reader, pointer, "armature bone")
                if bone is None or bone.dna_type_name != "Bone":
                    raise SkeletonImportError("Blender armature references an invalid bone")
                if len(entries) >= 256:
                    raise SkeletonImportError("Blender armature exceeds the 256-bone safety limit")
                try:
                    name = bone.get(b"name")
                    parent_pointer = _pointer(bone, (b"parent",))
                    local_matrix = _blend_matrix(bone, b"arm_mat", "bone rest matrix")
                    head = _blend_point(object_matrix, bone.get(b"arm_head"), "rest head")
                    tail = _blend_point(object_matrix, bone.get(b"arm_tail"), "rest tail")
                except (KeyError, ValueError, AssertionError, IndexError) as exc:
                    raise SkeletonImportError("Blender armature contains incomplete bone data") from exc
                if not isinstance(name, str) or not name.strip() or len(name) > 128:
                    raise SkeletonImportError("Blender armature contains an invalid bone name")
                rest_matrix = _mul(object_matrix, local_matrix)
                entries.append({"key": pointer, "name": name, "parent": parent_pointer or None,
                                "matrix": rest_matrix, "head": head, "tail": tail})
                visit_list(_pointer(bone, (b"childbase", b"first")), depth + 1)
                pointer = _pointer(bone, (b"next",))

        visit_list(bone_ptr)
        keys = {entry["key"] for entry in entries}
        if any(entry["parent"] is not None and entry["parent"] not in keys for entry in entries):
            raise SkeletonImportError("Blender armature references a bone parent outside its hierarchy")
        # Blender's armature-space head/tail positions are already the best
        # display positions. Keep their stored rest matrix for local posing.
        return SkeletonImportResult(
            _make_skeleton(source.stem, entries, "blend"), "blend",
            ("Blender armature hierarchy and rest matrices were imported without launching Blender. "
             "Mesh skin weights, animation actions, constraints, and helper controls are not imported by this skeleton-only workflow.",),
        )
    except SkeletonImportError:
        raise
    except (OSError, EOFError, ValueError, TypeError, KeyError, IndexError, OverflowError) as exc:
        raise SkeletonImportError(f"Could not safely read Blender skeleton: {exc}") from exc
    finally:
        if reader is not None:
            reader.close()
        elif handle is not None:
            handle.close()


@dataclass(frozen=True)
class BlendAvatarImportResult:
    object_ids: tuple[str, ...]
    skeleton_id: str | None
    warnings: tuple[str, ...]
    assets: dict[str, bytes] | None = None
    media_types: dict[str, str] | None = None


def _blend_group_names(reader, object_block, mesh_block, block_order, mesh_blocks):
    """Read vertex group names, including detached legacy datablock lists.

    Some exported Avastar kits contain valid bDeformGroup chains whose object
    ListBase pointers are zero. Recover that serialization only when every
    mesh has exactly one group chain in matching datablock order and each
    chain immediately follows its mesh datablock. Ambiguous files fail closed.
    """
    first = _pointer(object_block, (b"defbase", b"first"))
    if first:
        pointer = first
        names = []
        seen = set()
        while pointer:
            if pointer in seen or len(names) >= 4096:
                raise SkeletonImportError("Blender vertex group list contains a cycle or exceeds its safety limit")
            seen.add(pointer)
            group = _data_block(reader, pointer, "vertex group")
            if group is None or group.dna_type_name != "bDeformGroup":
                raise SkeletonImportError("Blender mesh references an invalid vertex group")
            name = group.get(b"name")
            if not isinstance(name, str) or not name.strip() or len(name) > 128:
                raise SkeletonImportError("Blender vertex group has an invalid name")
            names.append(name)
            pointer = _pointer(group, (b"next",))
        if len({name.casefold() for name in names}) != len(names):
            raise SkeletonImportError("Blender mesh contains duplicate vertex group names")
        return names

    # Strict compatibility path for the detached group lists in the supplied
    # Avastar Linden/Ruth2 kit. It never guesses from group indices alone.
    mesh_objects = [block for block in reader.find_blocks_from_code(b"OB")
                    if block.dna_type_name == "Object" and block.get(b"type") == 1
                    and _pointer(block, (b"data",)) in mesh_blocks]
    group_blocks = [block for block in reader.blocks if block.dna_type_name == "bDeformGroup"]
    heads = [block for block in group_blocks if not _pointer(block, (b"prev",))]
    heads.sort(key=lambda block: block_order.get(block.addr_old, -1))
    mesh_objects.sort(key=lambda block: block_order.get(block.addr_old, -1))
    if (len(heads) != len(mesh_objects)
            or block_order.get(heads[mesh_objects.index(object_block)].addr_old, -999)
            != block_order.get(mesh_block.addr_old, -1000) + 2):
        raise SkeletonImportError(
            "Blender vertex group links are absent and cannot be matched safely to mesh objects"
        )
    group = heads[mesh_objects.index(object_block)]
    covered = set()
    for head in heads:
        pointer = head.addr_old
        while pointer:
            if pointer in covered:
                raise SkeletonImportError("Blender detached vertex group lists overlap")
            covered.add(pointer)
            item = _data_block(reader, pointer, "detached vertex group")
            if item is None or item.dna_type_name != "bDeformGroup":
                raise SkeletonImportError("Blender detached vertex group list is malformed")
            pointer = _pointer(item, (b"next",))
    if covered != {item.addr_old for item in group_blocks}:
        raise SkeletonImportError("Blender contains detached vertex groups with ambiguous mesh ownership")
    pointer = group.addr_old
    names = []
    visited = set()
    while pointer:
        if pointer in visited or len(names) >= 4096:
            raise SkeletonImportError("Blender detached vertex group list is cyclic or oversized")
        visited.add(pointer)
        item = _data_block(reader, pointer, "detached vertex group")
        if item is None or item.dna_type_name != "bDeformGroup":
            raise SkeletonImportError("Blender detached vertex group list is malformed")
        name = item.get(b"name")
        if not isinstance(name, str) or not name.strip() or len(name) > 128:
            raise SkeletonImportError("Blender vertex group has an invalid name")
        names.append(name)
        pointer = _pointer(item, (b"next",))
    if len(names) != len(visited) or len({name.casefold() for name in names}) != len(names):
        raise SkeletonImportError("Blender vertex group list is invalid")
    return names


def import_blend_avatar(path: str | os.PathLike[str], scene: Scene) -> BlendAvatarImportResult:
    """Import one armature and its supported skinned meshes from a .blend.

    Meshes, the armature rest hierarchy, and up to four vertex influences are
    imported as one staged scene result. Supported material colors, face
    assignments, UVs, and directly connected image maps are retained by the
    static mesh importer. Animation, constraints, shape keys, non-armature
    modifiers, arbitrary shader graphs, and full Blender scene state remain
    outside this bounded interchange slice.
    """
    source = Path(path).expanduser()
    handle = None
    reader = None
    try:
        handle, _temporary = _bounded_payload(source, MAX_BLEND_FILE_BYTES)
        _validate_blocks(handle)
        reader = blendfile.BlendFile(handle)
        if len(reader.blocks) > MAX_BLEND_BLOCKS:
            raise SkeletonImportError("Blender file contains too many data blocks")
        objects = reader.find_blocks_from_code(b"OB")
        if len(objects) > MAX_BLEND_OBJECTS:
            raise SkeletonImportError("Blender file contains too many objects")
        meshes = {block.addr_old: block for block in reader.find_blocks_from_code(b"ME")}
        armature_objects = [obj for obj in objects if obj.dna_type_name == "Object" and obj.get(b"type") == 25
                            and _pointer(obj, (b"data",)) in {
                                block.addr_old for block in reader.find_blocks_from_code(b"AR")
                                if block.dna_type_name == "bArmature"}]
        if not armature_objects:
            mesh_result = import_blend(source, scene)
            return BlendAvatarImportResult(
                mesh_result.object_ids, None,
                mesh_result.warnings + ("No armature was present; this .blend was imported as static mesh geometry.",),
                mesh_result.assets, mesh_result.media_types,
            )
        if len(armature_objects) != 1:
            raise SkeletonImportError("A rigged .blend import requires exactly one armature object")
        skeleton_result = _import_blend(source)
        mesh_objects = [obj for obj in objects if obj.dna_type_name == "Object" and obj.get(b"type") == 1
                        and _pointer(obj, (b"data",)) in meshes]
        if not mesh_objects:
            raise SkeletonImportError("Blender armature has no polygon mesh objects")
        block_order = {block.addr_old: index for index, block in enumerate(reader.blocks)}
        bone_by_name = {bone.name.casefold(): bone.id for bone in skeleton_result.skeleton.bones}
        staged = []
        normalized_rows = 0
        unweighted_vertices = 0
        for obj in mesh_objects:
            mesh_block = meshes[_pointer(obj, (b"data",))]
            group_names = _blend_group_names(reader, obj, mesh_block, block_order, meshes)
            group_bones = []
            for group_name in group_names:
                bone_id = bone_by_name.get(group_name.casefold())
                if bone_id is None:
                    raise SkeletonImportError(
                        f"Vertex group {group_name!r} does not match a bone in the imported armature"
                    )
                group_bones.append(bone_id)
            vertices_count = mesh_block.get(b"totvert", default=0)
            dvert_pointer = _pointer(mesh_block, (b"dvert",))
            dverts = _data_block(reader, dvert_pointer, "mesh deform weights")
            if dverts is None or dverts.count != vertices_count:
                raise SkeletonImportError("Rigged Blender mesh is missing per-vertex weight records")
            weights = []
            for vertex_index in range(vertices_count):
                try:
                    influence_count = dverts.get(b"totweight", base_index=vertex_index)
                    weights_pointer = dverts.get(b"dw", base_index=vertex_index)
                except (KeyError, ValueError, AssertionError, IndexError) as exc:
                    raise SkeletonImportError("Blender mesh has malformed per-vertex weights") from exc
                if type(influence_count) is not int or not 0 <= influence_count <= 4:
                    raise SkeletonImportError("Blender mesh has more than four or an invalid number of influences")
                row = {}
                if influence_count:
                    weight_block = _data_block(reader, weights_pointer, "vertex bone influences")
                    if weight_block is None or weight_block.dna_type_name != "MDeformWeight" or weight_block.count < influence_count:
                        raise SkeletonImportError("Blender vertex influence data is truncated")
                    for influence_index in range(influence_count):
                        try:
                            group_index = weight_block.get(b"def_nr", base_index=influence_index)
                            weight = weight_block.get(b"weight", base_index=influence_index)
                        except (KeyError, ValueError, AssertionError, IndexError) as exc:
                            raise SkeletonImportError("Blender vertex influence record is malformed") from exc
                        if (type(group_index) is not int or not 0 <= group_index < len(group_bones)
                                or isinstance(weight, bool) or not isinstance(weight, (float, int))
                                or not math.isfinite(weight) or weight < 0.0 or weight > 1.0):
                            raise SkeletonImportError("Blender vertex influence is invalid or references a missing group")
                        if weight > 0.0:
                            bone_id = group_bones[group_index]
                            row[bone_id] = row.get(bone_id, 0.0) + float(weight)
                total = sum(row.values())
                if total > 0.0:
                    if not math.isclose(total, 1.0, rel_tol=1e-6, abs_tol=1e-6):
                        normalized_rows += 1
                    row = {bone_id: value / total for bone_id, value in row.items()}
                else:
                    unweighted_vertices += 1
                weights.append(row)
            obj_matrix = _blend_matrix(obj, b"obmat", "mesh object transform")
            staged.append((obj, mesh_block, weights, obj_matrix))
        if len(staged) != len(mesh_objects):
            raise SkeletonImportError("Blender avatar staging did not cover every mesh object")
    except SkeletonImportError:
        raise
    except (BlendImportError, OSError, EOFError, ValueError, TypeError, KeyError, IndexError,
            OverflowError, AssertionError) as exc:
        raise SkeletonImportError(f"Could not safely read Avastar rigged mesh data: {exc}") from exc
    finally:
        if reader is not None:
            reader.close()
        elif handle is not None:
            handle.close()

    original_ids = set(scene.objects)
    original_material_ids = set(scene.materials)
    original_skeleton_ids = set(scene.skeletons)
    original_state = (scene.active_object_id, list(scene.selected_object_ids), scene.selection_mode,
                      scene.component_object_id, list(scene.selected_vertex_indices),
                      list(scene.selected_edges), list(scene.selected_face_indices))
    skeleton = skeleton_result.skeleton
    bound_ids = []
    try:
        mesh_result = import_blend(source, scene)
        if len(mesh_result.object_ids) != len(staged):
            raise SkeletonImportError("Blender mesh staging order does not match the rig data")
        for object_id, (_source_object, _mesh_block, weights, transform) in zip(mesh_result.object_ids, staged):
            target = scene.objects[object_id]
            if any(weights):
                for index, vertex in enumerate(target.mesh.vertices):
                    target.mesh.vertices[index] = _blend_point(transform, vertex, "mesh vertex")
                target.position = (0.0, 0.0, 0.0)
                target.rotation_degrees = (0.0, 0.0, 0.0)
                target.scale = (1.0, 1.0, 1.0)
                target.parent_id = None
                target.skin_binding = SkinBinding(skeleton.id, list(target.mesh.vertices), weights)
                bound_ids.append(object_id)
        skeleton.mesh_object_id = bound_ids[0] if bound_ids else None
        skeleton.mesh_object_ids = list(bound_ids)
        scene.skeletons[skeleton.id] = skeleton
        scene.validate()
    except (BlendImportError, RiggingError, ValueError, TypeError) as exc:
        for object_id in set(scene.objects) - original_ids:
            scene.objects.pop(object_id, None)
        for material_id in set(scene.materials) - original_material_ids:
            scene.materials.pop(material_id, None)
        for skeleton_id in set(scene.skeletons) - original_skeleton_ids:
            scene.skeletons.pop(skeleton_id, None)
        (scene.active_object_id, scene.selected_object_ids, scene.selection_mode,
         scene.component_object_id, scene.selected_vertex_indices,
         scene.selected_edges, scene.selected_face_indices) = original_state
        raise SkeletonImportError(f"Rigged Blender scene failed validation and was not imported: {exc}") from exc

    warnings = [warning.replace(
        "armatures, animation, linked libraries, and collection state are not imported",
        "animation, linked libraries, and collection state are not imported",
    ) for warning in mesh_result.warnings]
    warnings.extend((
        "Avastar armature rest hierarchy and mesh vertex-group weights were imported. Non-unit weight sums were normalized to match Blender skin evaluation.",
        "Avastar animation, constraints, shape keys, complex shader-node processing, image color-space/placement settings, and non-armature modifier evaluation are not imported; direct supported image maps, material colors, and face assignments are retained.",
        "Mesh object transforms were baked into rigged vertices to align them with the armature rest space.",
        "Blender collections, workspace state, and non-mesh scene objects are not represented; relationships to unimported parent objects are omitted.",
    ))
    if normalized_rows:
        warnings.append(f"Normalized {normalized_rows:,} vertex weight rows whose stored sums were not 1.0.")
    if unweighted_vertices:
        warnings.append(f"{unweighted_vertices:,} imported rigged-mesh vertices have no bone weights; review before export.")
    return BlendAvatarImportResult(mesh_result.object_ids, skeleton.id if bound_ids else None,
                                   tuple(warnings), mesh_result.assets, mesh_result.media_types)


def import_skeleton_file(path: str | os.PathLike[str]) -> SkeletonImportResult:
    """Read a skeleton hierarchy from supported text exchange formats only."""
    source = Path(path).expanduser()
    extension = source.suffix.casefold()
    try:
        size = source.stat().st_size
    except OSError as exc:
        raise SkeletonImportError(f"Cannot open skeleton file: {exc}") from exc
    limit = MAX_MA_BYTES if extension == ".ma" else MAX_SKELETON_SOURCE_BYTES
    if size <= 0 or size > limit:
        raise SkeletonImportError(f"Skeleton source must be between 1 byte and {limit // (1024 * 1024)} MiB")
    if extension == ".ma":
        return _import_ma(source)
    if extension == ".dae":
        return _import_dae(source)
    if extension == ".blend":
        return _import_blend(source)
    if extension == ".obj":
        raise SkeletonImportError("OBJ contains static mesh geometry only; import it as a mesh, then bind it to a skeleton.")
    if extension in {".max", ".fbx"}:
        raise SkeletonImportError(
            f"{extension} skeleton import is not implemented in the standalone reader. "
            "Use a rigged COLLADA .dae export or Maya ASCII .ma skeleton file; no Blender, Maya, or 3ds Max application is launched."
        )
    raise SkeletonImportError("Skeleton import currently supports COLLADA .dae and Maya ASCII .ma hierarchies.")
