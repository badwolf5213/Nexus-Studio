# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded, Blender-free skeleton hierarchy import from Maya ASCII and COLLADA."""

from __future__ import annotations

from dataclasses import dataclass
import copy
import json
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
from .animation import AnimationClip, AnimationCurve, AnimationKeyframe
from .rigging import (MAX_INFLUENCES, Bone, RiggingError, Skeleton, SkinBinding,
                      UnresolvedSkinData, transform_provenance_summary)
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
                          rest_matrix=matrix, inverse_bind_matrix=_inv_affine(matrix),
                          use_deform=entry.get("use_deform", True),
                          is_control=not entry.get("use_deform", True),
                          inverse_bind_source="derived_rest",
                          rest_transform_source=entry.get("rest_transform_source", "source"),
                          source_rig_matrices=entry.get("source_rig_matrices"),
                          source_rig_property_issues=entry.get("source_rig_property_issues")))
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
    # transforms; transpose into Nexus's column-vector affine convention.
    return tuple(tuple(float(values[column * 4 + row]) for column in range(4))
                 for row in range(4))


def _read_blender_source_rig_properties(reader, bone_block):
    """Read only documented Blender COLLADA bind/rest matrix custom properties.

    The flattened values remain in their source convention. They are metadata,
    not replacements for the currently imported rest transform or active bind.
    """
    properties = {}
    issues = {}
    try:
        group_address = _pointer(bone_block, (b"prop",))
        if not group_address:
            return properties, issues
        group = _data_block(reader, group_address, "bone custom properties")
        if group is None or group.dna_type_name != "IDProperty" or group.get(b"type") != 6:
            return properties, {"source_properties": "bone custom-property container is not a supported group"}
        pointer = _pointer(group, (b"data", b"group", b"first"))
        seen = set()
        recognized = {}
        while pointer:
            if pointer in seen or len(seen) >= 128:
                issues["source_properties"] = "custom-property list is cyclic or exceeds the 128-entry limit"
                break
            seen.add(pointer)
            item = _data_block(reader, pointer, "bone custom property")
            name = item.get(b"name")
            if name in {"rest_mat", "bind_mat"}:
                recognized.setdefault(name, []).append(item)
            pointer = _pointer(item, (b"next",))
        for name, records in recognized.items():
            if len(records) != 1:
                issues[name] = "duplicate recognized properties are ambiguous"
                continue
            item = records[0]
            if item.get(b"type") != 5 or item.get(b"len") != 16:
                issues[name] = "expected a 16-element Blender float or double array"
                continue
            subtype = item.get(b"subtype")
            if subtype not in (2, 8):  # IDP_FLOAT / IDP_DOUBLE in Blender DNA_ID_enums.h
                issues[name] = "array element type is not float or double"
                continue
            data_address = _pointer(item, (b"data", b"pointer"))
            array_block = _data_block(reader, data_address, f"{name} matrix array")
            expected_type = b"float" if subtype == 2 else b"double"
            item_size = 4 if subtype == 2 else 8
            if array_block is None or array_block.size != 16 * item_size:
                issues[name] = "matrix array storage has an unexpected size"
                continue
            try:
                values = array_block.get_raw_data(expected_type)
            except (ValueError, TypeError, AssertionError, IndexError, NotImplementedError) as exc:
                issues[name] = f"matrix array could not be decoded ({type(exc).__name__})"
                continue
            if (not isinstance(values, (list, tuple)) or len(values) != 16
                    or any(isinstance(value, bool) or not isinstance(value, (int, float))
                           or not math.isfinite(value) for value in values)):
                issues[name] = "matrix array contains invalid or non-finite values"
                continue
            properties[name] = tuple(float(value) for value in values)
    except (BlendImportError, KeyError, ValueError, TypeError, AssertionError, IndexError) as exc:
        # A bad optional custom property must not invalidate otherwise readable
        # source geometry. Keep its name/status and the exact .blend attachment.
        issues.setdefault("source_properties", f"custom-property data is ambiguous ({type(exc).__name__})")
    return properties, issues


def _avastar_source_property_summary(skeleton: Skeleton) -> str:
    summary = transform_provenance_summary(skeleton)
    detected = summary["source_rig_properties_detected"]
    preserved = summary["source_rig_properties_preserved"]
    unsupported = summary["source_rig_properties_unsupported"]
    if detected:
        description = (f"Detected {detected} documented Blender/Avastar rest_mat or bind_mat record(s): "
                       f"{preserved} preserved as raw source values and {unsupported} unsupported or ambiguous.")
    else:
        description = "No documented Blender/Avastar rest_mat or bind_mat records were detected on the armature bones."
    return (description + " Recognized rest_mat/bind_mat identify original rest/bind matrices, but are not applied "
            "to active deformation; rigged DAE export is blocked when these records are present until source basis "
            "and mesh relationships are verified. "
            "No custom joint-position offsets are inferred from ordinary bone rest transforms.")


def _blend_cstring(reader, pointer: int, *, maximum: int = 4096) -> str:
    """Read a bounded NUL-terminated string from an SDNA pointer."""
    block = _data_block(reader, pointer, "animation RNA path")
    if block is None or not block.size:
        raise SkeletonImportError("Blender animation contains an empty RNA path")
    offset = pointer - block.addr_old
    available = min(maximum + 1, block.size - offset)
    if offset < 0 or available <= 0:
        raise SkeletonImportError("Blender animation RNA path points outside its data block")
    reader.handle.seek(block.file_offset + offset)
    data = reader.handle.read(available)
    terminator = data.find(b"\0")
    if terminator < 0 or terminator > maximum:
        raise SkeletonImportError("Blender animation RNA path is unterminated or oversized")
    try:
        return data[:terminator].decode("utf-8", "strict")
    except UnicodeDecodeError as exc:
        raise SkeletonImportError("Blender animation RNA path is not valid UTF-8") from exc


def _blend_action_clips(reader, skeleton: Skeleton) -> tuple[list[AnimationClip], list[str]]:
    """Translate Blender bone transform F-curves into Nexus animation clips."""
    bone_ids = {bone.name.casefold(): bone.id for bone in skeleton.bones}
    actions = [block for block in reader.find_blocks_from_code(b"AC")
               if block.dna_type_name == "bAction"]
    if len(actions) > 4096:
        raise SkeletonImportError("Blender file contains too many Actions")
    path_pattern = re.compile(r'^pose\.bones\[("(?:\\.|[^"])*")\]\.(location|rotation_euler|rotation_quaternion)$')
    clips: list[AnimationClip] = []
    warnings: list[str] = []
    for action in actions:
        name = action.get((b"id", b"name"), default="Action")
        name = name[2:] if isinstance(name, str) and name.startswith("AC") else str(name)
        try:
            pointer = _pointer(action, (b"curves", b"first"))
        except BlendImportError:
            warnings.append(
                f"Action {name!r} uses a Blender Action layout without legacy F-curves; its source data is retained but is not operational."
            )
            continue
        visited: set[int] = set()
        curves: list[AnimationCurve] = []
        ignored = 0
        while pointer:
            if pointer in visited or len(visited) >= 200_000:
                raise SkeletonImportError(f"Action {name!r} has cyclic or oversized F-curve links")
            visited.add(pointer)
            fcurve = _data_block(reader, pointer, "animation F-curve")
            if fcurve is None or fcurve.dna_type_name != "FCurve":
                raise SkeletonImportError(f"Action {name!r} contains an invalid F-curve")
            next_pointer = _pointer(fcurve, (b"next",))
            path = _blend_cstring(reader, _pointer(fcurve, (b"rna_path",)))
            match = path_pattern.fullmatch(path)
            if not match:
                ignored += 1
                pointer = next_pointer
                continue
            try:
                bone_name = json.loads(match.group(1))
            except (json.JSONDecodeError, TypeError) as exc:
                raise SkeletonImportError("Action contains an invalid quoted pose-bone name") from exc
            bone_id = bone_ids.get(bone_name.casefold()) if isinstance(bone_name, str) else None
            component = fcurve.get(b"array_index", default=-1)
            anim_path = {"location": "translation", "rotation_euler": "rotation_euler",
                         "rotation_quaternion": "rotation_quaternion"}[match.group(2)]
            max_component = 4 if anim_path == "rotation_quaternion" else 3
            if bone_id is None or type(component) is not int or not 0 <= component < max_component:
                ignored += 1
                pointer = next_pointer
                continue
            count = fcurve.get(b"totvert", default=0)
            if type(count) is not int or not 1 <= count <= 1_000_000:
                raise SkeletonImportError(f"Action curve for {bone_name!r} has invalid key count")
            bezier_ptr = _pointer(fcurve, (b"bezt",))
            sampled_ptr = _pointer(fcurve, (b"fpt",))
            key_block = _data_block(reader, bezier_ptr or sampled_ptr, "animation keyframes")
            if key_block is None or key_block.count < count:
                raise SkeletonImportError(f"Action curve for {bone_name!r} has truncated keyframes")
            keys = []
            for index in range(count):
                try:
                    vector = key_block.get(b"vec", base_index=index)
                    if bezier_ptr:
                        if not isinstance(vector, (tuple, list)) or len(vector) != 9:
                            raise ValueError("invalid Bezier coordinates")
                        frame, value = float(vector[3]), float(vector[4])
                        code = key_block.get(b"ipo", base_index=index)
                        interpolation = {0: "constant", 1: "linear", 2: "bezier"}.get(code)
                        if interpolation is None:
                            raise ValueError(f"unsupported interpolation type {code}")
                        left = (float(vector[0]), float(vector[1])) if interpolation == "bezier" else None
                        right = (float(vector[6]), float(vector[7])) if interpolation == "bezier" else None
                    else:
                        if not isinstance(vector, (tuple, list)) or len(vector) != 2:
                            raise ValueError("invalid sampled coordinates")
                        frame, value = float(vector[0]), float(vector[1])
                        interpolation, left, right = "linear", None, None
                    if anim_path == "rotation_euler":
                        value = math.degrees(value)
                        if left is not None:
                            left = (left[0], math.degrees(left[1]))
                            right = (right[0], math.degrees(right[1]))
                    keys.append(AnimationKeyframe(frame, value, interpolation, left, right))
                except (KeyError, ValueError, TypeError, AssertionError, IndexError, OverflowError) as exc:
                    raise SkeletonImportError(f"Action key for {bone_name!r} is unsupported or malformed: {exc}") from exc
            keys.sort(key=lambda key: key.frame)
            curve = AnimationCurve(skeleton.id, bone_id, anim_path, component, keys)
            try:
                curve.validate()
            except ValueError as exc:
                raise SkeletonImportError(f"Action curve for {bone_name!r} is invalid: {exc}") from exc
            curves.append(curve)
            pointer = next_pointer
        if curves:
            frame_rate = 24.0
            scene_blocks = [block for block in reader.find_blocks_from_code(b"SC")
                            if block.dna_type_name == "Scene"]
            if scene_blocks:
                try:
                    numerator = scene_blocks[0].get((b"r", b"frs_sec"))
                    denominator = scene_blocks[0].get((b"r", b"frs_sec_base"))
                    if isinstance(numerator, int) and isinstance(denominator, (int, float)) and denominator > 0:
                        frame_rate = numerator / denominator
                except (KeyError, ValueError, TypeError, AssertionError, IndexError):
                    pass
            clip = AnimationClip(str(uuid.uuid4()), name[:512], frame_rate, curves, "blender",
                                 {"action_name": name[:512]})
            try:
                clip.validate()
            except ValueError as exc:
                raise SkeletonImportError(f"Action {name!r} cannot be represented: {exc}") from exc
            clips.append(clip)
        if ignored:
            warnings.append(f"Action {name!r}: {ignored} non-bone, unmatched-bone, or unsupported channels are not operational; source data is retained.")
    return clips, warnings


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
                    flags = bone.get(b"flag", default=0)
                    if type(flags) is not int or flags < 0:
                        raise ValueError("invalid bone flags")
                except (KeyError, ValueError, AssertionError, IndexError) as exc:
                    raise SkeletonImportError("Blender armature contains incomplete bone data") from exc
                if not isinstance(name, str) or not name.strip() or len(name) > 128:
                    raise SkeletonImportError("Blender armature contains an invalid bone name")
                rest_matrix = _mul(object_matrix, local_matrix)
                source_matrices, source_property_issues = _read_blender_source_rig_properties(reader, bone)
                entries.append({"key": pointer, "name": name, "parent": parent_pointer or None,
                                "matrix": rest_matrix, "head": head, "tail": tail,
                                "use_deform": not bool(flags & (1 << 12)),
                                "source_rig_matrices": source_matrices or None,
                                "source_rig_property_issues": source_property_issues or None})
                visit_list(_pointer(bone, (b"childbase", b"first")), depth + 1)
                pointer = _pointer(bone, (b"next",))

        visit_list(bone_ptr)
        keys = {entry["key"] for entry in entries}
        if any(entry["parent"] is not None and entry["parent"] not in keys for entry in entries):
            raise SkeletonImportError("Blender armature references a bone parent outside its hierarchy")
        # Blender's armature-space head/tail positions are already the best
        # display positions. Keep their stored rest matrix for local posing.
        skeleton = _make_skeleton(source.stem, entries, "blend")
        return SkeletonImportResult(
            skeleton, "blend",
            ("Blender armature hierarchy and rest matrices were imported without launching Blender. "
             + _avastar_source_property_summary(skeleton) + " The original .blend source is preserved. "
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


def _blend_group_map_candidates(reader, object_block, block_order, mesh_blocks, *, include_source_ids=False):
    """Read verified per-object maps or all detached legacy map candidates.

    Some exported kits contain valid bDeformGroup chains whose object ListBase
    pointers are zero. No ownership is inferred from block order: callers may
    use a single/equivalent map, or retain differing candidates for explicit
    user review.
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
        maps = [names]
        if include_source_ids:
            return maps, [f"blend-group-list:{first:x}"]
        return maps

    # Do not correlate detached chains by datablock order. Object and mesh
    # block order can differ, and proximity is not an ownership reference.
    mesh_objects = [block for block in reader.find_blocks_from_code(b"OB")
                    if block.dna_type_name == "Object" and block.get(b"type") == 1
                    and _pointer(block, (b"data",)) in mesh_blocks]
    group_blocks = [block for block in reader.blocks if block.dna_type_name == "bDeformGroup"]
    heads = [block for block in group_blocks if not _pointer(block, (b"prev",))]
    heads.sort(key=lambda block: block_order.get(block.addr_old, -1))
    mesh_objects.sort(key=lambda block: block_order.get(block.addr_old, -1))
    if len(heads) != len(mesh_objects):
        raise SkeletonImportError(
            "Blender vertex group links are absent and cannot be matched safely to mesh objects"
        )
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
    ordered_names = []
    ordered_ids = []
    for head in heads:
        pointer = head.addr_old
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
        if (len(names) != len(visited)
                or len({name.casefold() for name in names}) != len(names)):
            raise SkeletonImportError("Blender detached vertex group list is invalid")
        ordered_names.append(names)
        ordered_ids.append(f"blend-detached-group-list:{head.addr_old:x}")
    if not ordered_names:
        raise SkeletonImportError("Blender vertex group map candidates are empty")
    if include_source_ids:
        return ordered_names, ordered_ids
    return ordered_names


def _blend_group_names(reader, object_block, mesh_block, block_order, mesh_blocks):
    """Return one proven map or fail when detached chains require user review."""
    candidates = _blend_group_map_candidates(reader, object_block, block_order, mesh_blocks)
    if any(names != candidates[0] for names in candidates[1:]):
        raise SkeletonImportError(
            "Blender vertex group links are absent and detached group-index maps differ between meshes"
        )
    return candidates[0]


def _blend_armature_modifiers(reader, object_block) -> list[int]:
    """Return verified armature-object references from one Blender object."""
    pointer = _pointer(object_block, (b"modifiers", b"first"))
    visited = set()
    targets = []
    while pointer:
        if pointer in visited or len(visited) >= 4096:
            raise SkeletonImportError("Blender modifier list contains a cycle or exceeds its safety limit")
        visited.add(pointer)
        modifier = _data_block(reader, pointer, "object modifier")
        if modifier is None:
            raise SkeletonImportError("Blender object references an invalid modifier")
        if modifier.dna_type_name == "ArmatureModifierData":
            target = _pointer(modifier, (b"object",))
            if not target:
                raise SkeletonImportError("Blender armature modifier has no target object")
            targets.append(target)
        pointer = _pointer(modifier, (b"next",))
    return targets


def import_blend_avatar(path: str | os.PathLike[str], scene: Scene) -> BlendAvatarImportResult:
    """Import one armature and its supported skinned meshes from a .blend.

    Meshes, the armature rest hierarchy, resolvable vertex influences, and
    supported pose-bone Action curves are staged together. Ambiguous group
    ownership keeps meshes unbound and is reported; unsupported animation,
    constraints, shape keys, modifiers, shader graphs, and full Blender scene
    state remain outside this bounded interchange slice.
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
            raise SkeletonImportError(
                "This rigged .blend contains multiple armatures. The importer will not guess which one owns each mesh; "
                "choose an armature in a supported binding workflow before importing. No scene data was committed."
            )
        skeleton_result = _import_blend(source)
        staged_clips, animation_warnings = _blend_action_clips(reader, skeleton_result.skeleton)
        mesh_objects = [obj for obj in objects if obj.dna_type_name == "Object" and obj.get(b"type") == 1
                        and _pointer(obj, (b"data",)) in meshes]
        if not mesh_objects:
            raise SkeletonImportError("Blender armature has no polygon mesh objects")
        block_order = {block.addr_old: index for index, block in enumerate(reader.blocks)}
        bone_by_name = {bone.name.casefold(): bone.id for bone in skeleton_result.skeleton.bones}
        staged = []
        unweighted_objects = []
        ambiguous_weight_objects = []
        unbound_armature_objects = []
        unresolved_skin_by_address: dict[int, UnresolvedSkinData] = {}
        normalized_rows = 0
        unweighted_vertices = 0
        armature_object_address = armature_objects[0].addr_old
        armature_name = armature_objects[0].get((b"id", b"name"))
        for obj in mesh_objects:
            mesh_block = meshes[_pointer(obj, (b"data",))]
            mesh_data_name = mesh_block.get((b"id", b"name"))
            if not isinstance(mesh_data_name, str):
                mesh_data_name = None
            vertices_count = mesh_block.get(b"totvert", default=0)
            modifier_targets = _blend_armature_modifiers(reader, obj)
            parent_target = _pointer(obj, (b"parent",))
            has_explicit_target = (
                len(modifier_targets) == 1 and modifier_targets[0] == armature_object_address
            ) or (not modifier_targets and parent_target == armature_object_address)
            if not has_explicit_target:
                # A mesh is not assigned to this armature merely because it
                # shares bone-like group names. A single explicit Armature
                # modifier or direct armature-parent relationship establishes
                # ownership; complex/multiple modifier relationships do not.
                unbound_armature_objects.append(obj.addr_old)
                staged.append((obj, mesh_block, [{} for _ in range(vertices_count)],
                               _blend_matrix(obj, b"obmat", "mesh object transform")))
                continue
            try:
                group_maps, group_map_record_ids = _blend_group_map_candidates(
                    reader, obj, block_order, meshes, include_source_ids=True
                )
            except SkeletonImportError as group_error:
                if "links are absent and cannot be matched safely" not in str(group_error):
                    raise
                group_maps = []
                group_map_record_ids = []
            if not group_maps:
                dvert_pointer = _pointer(mesh_block, (b"dvert",))
                dverts = _data_block(reader, dvert_pointer, "mesh deform weights")
                if dverts is not None and dverts.count != vertices_count:
                    raise SkeletonImportError("Blender mesh has malformed per-vertex weight records")
                indexed_rows: list[dict[int, float]] = []
                raw_weight_records: list[list[list[int | float]]] = []
                for vertex_index in range(vertices_count):
                    row = {}
                    raw_row: list[list[int | float]] = []
                    if dverts is not None:
                        try:
                            influence_count = dverts.get(b"totweight", base_index=vertex_index)
                            weights_pointer = dverts.get(b"dw", base_index=vertex_index)
                        except (KeyError, ValueError, AssertionError, IndexError) as exc:
                            raise SkeletonImportError("Blender mesh has malformed per-vertex weights") from exc
                        if type(influence_count) is not int or not 0 <= influence_count <= MAX_INFLUENCES:
                            raise SkeletonImportError("Blender mesh has an invalid influence count")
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
                                if (type(group_index) is not int or group_index < 0
                                        or isinstance(weight, bool) or not isinstance(weight, (float, int))
                                        or not math.isfinite(weight) or weight < 0.0 or weight > 1.0):
                                    raise SkeletonImportError("Blender vertex influence is invalid")
                                raw_row.append([group_index, float(weight)])
                                row[group_index] = row.get(group_index, 0.0) + float(weight)
                    indexed_rows.append(row)
                    raw_weight_records.append(raw_row)
                if any(indexed_rows):
                    if not group_maps:
                        raise SkeletonImportError(
                            "Blender mesh has weights but no recoverable vertex-group names; the source is preserved and no bind was guessed"
                        )
                    unresolved_skin_by_address[obj.addr_old] = UnresolvedSkinData(
                        group_maps,
                        indexed_rows,
                        "Blender did not retain the per-mesh vertex-group list pointer; select the intended source group map and review the target bones.",
                        armature_name if isinstance(armature_name, str) else None,
                        mesh_data_name,
                        "armature_modifier" if modifier_targets else "armature_parent",
                        raw_weight_records=raw_weight_records,
                        source_object_record_id=f"blend-object:{obj.addr_old:x}",
                        source_mesh_record_id=f"blend-mesh:{mesh_block.addr_old:x}",
                        source_armature_record_id=f"blend-object:{armature_object_address:x}",
                        group_map_record_ids=group_map_record_ids,
                    )
                    ambiguous_weight_objects.append(obj.addr_old)
                else:
                    unweighted_objects.append(obj.addr_old)
                staged.append((obj, mesh_block, [{} for _ in range(vertices_count)],
                               _blend_matrix(obj, b"obmat", "mesh object transform")))
                continue
            if any(names != group_maps[0] for names in group_maps[1:]):
                dvert_pointer = _pointer(mesh_block, (b"dvert",))
                dverts = _data_block(reader, dvert_pointer, "mesh deform weights")
                if dverts is None or dverts.count != vertices_count:
                    raise SkeletonImportError("Ambiguous Blender group maps have no matching weight records")
                indexed_rows: list[dict[int, float]] = []
                raw_weight_records: list[list[list[int | float]]] = []
                for vertex_index in range(vertices_count):
                    try:
                        influence_count = dverts.get(b"totweight", base_index=vertex_index)
                        weights_pointer = dverts.get(b"dw", base_index=vertex_index)
                    except (KeyError, ValueError, AssertionError, IndexError) as exc:
                        raise SkeletonImportError("Blender mesh has malformed per-vertex weights") from exc
                    if type(influence_count) is not int or not 0 <= influence_count <= MAX_INFLUENCES:
                        raise SkeletonImportError("Blender mesh has an invalid influence count")
                    row = {}
                    raw_row: list[list[int | float]] = []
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
                            if (type(group_index) is not int or group_index < 0
                                    or isinstance(weight, bool) or not isinstance(weight, (float, int))
                                    or not math.isfinite(weight) or weight < 0.0 or weight > 1.0):
                                raise SkeletonImportError("Blender vertex influence is invalid")
                            raw_row.append([group_index, float(weight)])
                            row[group_index] = row.get(group_index, 0.0) + float(weight)
                    indexed_rows.append(row)
                    raw_weight_records.append(raw_row)
                if any(indexed_rows):
                    unresolved_skin_by_address[obj.addr_old] = UnresolvedSkinData(
                        group_maps,
                        indexed_rows,
                        "Blender did not retain the per-mesh vertex-group list pointer; select the intended source group map and review the target bones.",
                        armature_name if isinstance(armature_name, str) else None,
                        mesh_data_name,
                        "armature_modifier" if modifier_targets else "armature_parent",
                        raw_weight_records=raw_weight_records,
                        source_object_record_id=f"blend-object:{obj.addr_old:x}",
                        source_mesh_record_id=f"blend-mesh:{mesh_block.addr_old:x}",
                        source_armature_record_id=f"blend-object:{armature_object_address:x}",
                        group_map_record_ids=group_map_record_ids,
                    )
                    ambiguous_weight_objects.append(obj.addr_old)
                else:
                    unweighted_objects.append(obj.addr_old)
                staged.append((obj, mesh_block, [{} for _ in range(vertices_count)],
                               _blend_matrix(obj, b"obmat", "mesh object transform")))
                continue
            group_names = group_maps[0]
            group_bones = []
            for group_name in group_names:
                bone_id = bone_by_name.get(group_name.casefold())
                if bone_id is None:
                    raise SkeletonImportError(
                        f"Vertex group {group_name!r} does not match a bone in the imported armature"
                    )
                group_bones.append(bone_id)
            dvert_pointer = _pointer(mesh_block, (b"dvert",))
            dverts = _data_block(reader, dvert_pointer, "mesh deform weights")
            if obj.addr_old in unweighted_objects or obj.addr_old in ambiguous_weight_objects:
                weights = [{} for _ in range(vertices_count)]
                if obj.addr_old in unweighted_objects:
                    unweighted_vertices += vertices_count
                staged.append((obj, mesh_block, weights, _blend_matrix(obj, b"obmat", "mesh object transform")))
                continue
            if dverts is None or dverts.count != vertices_count:
                raise SkeletonImportError("Rigged Blender mesh is missing per-vertex weight records")
            weights = []
            for vertex_index in range(vertices_count):
                try:
                    influence_count = dverts.get(b"totweight", base_index=vertex_index)
                    weights_pointer = dverts.get(b"dw", base_index=vertex_index)
                except (KeyError, ValueError, AssertionError, IndexError) as exc:
                    raise SkeletonImportError("Blender mesh has malformed per-vertex weights") from exc
                if type(influence_count) is not int or not 0 <= influence_count <= MAX_INFLUENCES:
                    raise SkeletonImportError(
                        f"Blender mesh has more than {MAX_INFLUENCES} or an invalid number of influences"
                    )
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
    original_animation_ids = set(scene.animation_clips)
    original_state = (scene.active_object_id, list(scene.selected_object_ids), scene.selection_mode,
                      scene.component_object_id, list(scene.selected_vertex_indices),
                      list(scene.selected_edges), list(scene.selected_face_indices))
    skeleton = skeleton_result.skeleton
    bound_ids = []
    try:
        mesh_result = import_blend(source, scene)
        if len(mesh_result.object_ids) != len(staged):
            raise SkeletonImportError("Blender mesh staging order does not match the rig data")
        for object_id, (source_object, _mesh_block, weights, transform) in zip(mesh_result.object_ids, staged):
            target = scene.objects[object_id]
            unresolved = unresolved_skin_by_address.get(source_object.addr_old)
            if unresolved is not None:
                for index, vertex in enumerate(target.mesh.vertices):
                    target.mesh.vertices[index] = _blend_point(transform, vertex, "mesh vertex")
                target.position = (0.0, 0.0, 0.0)
                target.rotation_degrees = (0.0, 0.0, 0.0)
                target.scale = (1.0, 1.0, 1.0)
                target.parent_id = None
                target.unresolved_skin = copy.deepcopy(unresolved)
                continue
            if source_object.addr_old not in unweighted_objects and source_object.addr_old not in ambiguous_weight_objects and any(weights):
                for index, vertex in enumerate(target.mesh.vertices):
                    target.mesh.vertices[index] = _blend_point(transform, vertex, "mesh vertex")
                target.position = (0.0, 0.0, 0.0)
                target.rotation_degrees = (0.0, 0.0, 0.0)
                target.scale = (1.0, 1.0, 1.0)
                target.parent_id = None
                target.skin_binding = SkinBinding(
                    skeleton.id, list(target.mesh.vertices), weights, copy.deepcopy(weights),
                    "source_confirmed"
                )
                bound_ids.append(object_id)
        skeleton.mesh_object_id = bound_ids[0] if bound_ids else None
        skeleton.mesh_object_ids = list(bound_ids)
        scene.skeletons[skeleton.id] = skeleton
        for clip in staged_clips:
            scene.animation_clips[clip.id] = clip
        scene.validate()
    except (BlendImportError, RiggingError, ValueError, TypeError) as exc:
        for object_id in set(scene.objects) - original_ids:
            scene.objects.pop(object_id, None)
        for material_id in set(scene.materials) - original_material_ids:
            scene.materials.pop(material_id, None)
        for skeleton_id in set(scene.skeletons) - original_skeleton_ids:
            scene.skeletons.pop(skeleton_id, None)
        for clip_id in set(scene.animation_clips) - original_animation_ids:
            scene.animation_clips.pop(clip_id, None)
        (scene.active_object_id, scene.selected_object_ids, scene.selection_mode,
         scene.component_object_id, scene.selected_vertex_indices,
         scene.selected_edges, scene.selected_face_indices) = original_state
        raise SkeletonImportError(f"Rigged Blender scene failed validation and was not imported: {exc}") from exc

    warnings = [warning.replace(
        "Modifiers are not evaluated; curves, armatures, animation, linked libraries, and collection state are not imported by this static mesh path.",
        "Non-armature modifiers are not evaluated; curves, linked libraries, and collection state are not imported. "
        "This rigged import separately translates supported armature weights and bone-transform Action curves.",
    ) for warning in mesh_result.warnings]
    warnings.extend((
        "Blender armature rest hierarchy and mesh vertex-group weights were imported where group ownership could be resolved. Nexus derives missing inverse-bind transforms from the imported rest matrices; non-unit weights are normalized. "
        + _avastar_source_property_summary(skeleton) + " The original .blend source remains attached.",
        "Shape keys, constraints, complex shader-node processing, image color-space/placement settings, and non-armature modifier evaluation are not imported; direct supported image maps, material colors, and face assignments are retained.",
        "Mesh object transforms were baked into rigged vertices to align them with the armature rest space.",
        "Blender collections, workspace state, and non-mesh scene objects are not represented; relationships to unimported parent objects are omitted.",
    ))
    warnings.extend(animation_warnings)
    if unbound_armature_objects:
        warnings.append(
            f"{len(unbound_armature_objects)} mesh(es) were imported as unbound static geometry because they do not have exactly one Armature modifier targeting the imported skeleton. No skeleton was guessed."
        )
    if staged_clips:
        warnings.append(
            f"Imported {len(staged_clips)} Blender Action clip(s), with {sum(len(clip.curves) for clip in staged_clips)} supported bone transform curves. "
            "Object animation, NLA blending, constraints, drivers, and unsupported channels are not evaluated."
        )
    if normalized_rows:
        warnings.append(f"Normalized {normalized_rows:,} vertex weight rows whose stored sums were not 1.0.")
    if unweighted_vertices:
        warnings.append(f"{unweighted_vertices:,} imported vertices have no bone weights. Meshes with ambiguous group ownership were kept as unbound geometry; add weights before rigged export.")
    if ambiguous_weight_objects:
        warnings.append(
            f"{len(ambiguous_weight_objects)} mesh(es) have retained indexed weights and candidate group maps, but ambiguous Blender vertex-group ownership. They remain unbound until each map is explicitly reviewed in Avatar > Resolve Imported Skin."
        )
    return BlendAvatarImportResult(mesh_result.object_ids, skeleton.id,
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
    if extension == ".fbx":
        from .fbx_import import import_fbx_skeleton
        return import_fbx_skeleton(source)
    if extension == ".max":
        raise SkeletonImportError(
            f"{extension} skeleton import is not implemented in the standalone reader. "
            "Export it from 3ds Max as FBX, or use a rigged COLLADA .dae export or Maya ASCII .ma skeleton file; no Blender, Maya, or 3ds Max application is launched."
        )
    raise SkeletonImportError("Skeleton import currently supports FBX, COLLADA .dae and Maya ASCII .ma hierarchies.")
