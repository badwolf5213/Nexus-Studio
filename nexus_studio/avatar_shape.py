# SPDX-License-Identifier: GPL-2.0-or-later
"""Versioned, evidence-backed subset of Second Life avatar shape effects.

Bone distortions and collision-volume transforms in the pinned public Viewer
definition are evaluated here. The same pinned driver evaluator also feeds
exact supported payloads in the detached reference-mesh morph preview; it does
not apply surface morphs to imported project meshes.
"""

from __future__ import annotations

from functools import lru_cache
import base64
import binascii
import json
import math
from pathlib import Path
import re
from typing import Any
import xml.etree.ElementTree as ET

from .rigging import RiggingError, Skeleton

REFERENCE_ID = "secondlife-avatar_lad-6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7"
MAX_SHAPE_XML_BYTES = 4 * 1024 * 1024


@lru_cache(maxsize=1)
def shape_parameters() -> tuple[dict[str, Any], ...]:
    path = Path(__file__).with_name("data") / "avatar_shape_parameters.json"
    try:
        content = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RiggingError(f"Nexus avatar shape reference data is unavailable: {exc}") from exc
    if content.get("reference") != REFERENCE_ID or not isinstance(content.get("records"), list):
        raise RiggingError("Nexus avatar shape reference data has an unsupported revision")
    records = content["records"]
    if len(records) > 256:
        raise RiggingError("Nexus avatar shape reference exceeds its parameter bound")
    seen: set[str] = set()
    for record in records:
        if not isinstance(record, dict) or not isinstance(record.get("id"), str):
            raise RiggingError("Nexus avatar shape definition is malformed")
        if record["id"] in seen:
            raise RiggingError("Nexus avatar shape definition contains duplicate IDs")
        seen.add(record["id"])
        if (not isinstance(record.get("bones"), list)
                or not isinstance(record.get("collision_volumes"), list)):
            raise RiggingError("Nexus avatar shape effect list is malformed")
    return tuple(records)


def parameter_map() -> dict[str, dict[str, Any]]:
    return {record["id"]: record for record in shape_parameters()}


def parameter_catalog() -> dict[str, list[dict[str, Any]]]:
    return _catalog()


@lru_cache(maxsize=1)
def _catalog() -> dict[str, list[dict[str, Any]]]:
    path = Path(__file__).with_name("data") / "avatar_shape_parameters.json"
    try:
        content = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RiggingError(f"Nexus avatar parameter catalog is unavailable: {exc}") from exc
    return content.get("catalog", {})


@lru_cache(maxsize=1)
def driver_edges() -> list[dict[str, Any]]:
    path = Path(__file__).with_name("data") / "avatar_shape_parameters.json"
    try:
        content = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RiggingError(f"Nexus avatar driver data is unavailable: {exc}") from exc
    return content.get("drivers", [])


def _unique_variant(parameter_id: str, sex: str) -> dict[str, Any] | None:
    variants = parameter_catalog().get(parameter_id, [])
    applicable = [item for item in variants if item.get("sex", "both") in {"both", sex}]
    signatures = {(item["minimum"], item["maximum"], item["default"]) for item in applicable}
    if len(signatures) != 1:
        return None
    return applicable[0] if applicable else None


def _shape_sex(values: dict[str, float]) -> str:
    """Read the viewer's Male_Skeleton switch (ID 32), never its namesake params."""
    return "male" if values.get("32", 0.0) >= 0.5 else "female"


def validate_shape_values(values: dict[str, float], sex: str) -> None:
    if not isinstance(values, dict) or len(values) > 1000:
        raise RiggingError("Avatar shape values must be a bounded mapping")
    if sex not in {"female", "male"}:
        raise RiggingError("Avatar shape sex must be female or male")
    known = parameter_map()
    for parameter_id, value in values.items():
        if not isinstance(parameter_id, str) or not parameter_id.isdecimal():
            raise RiggingError("Avatar shape parameter IDs must be decimal strings")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise RiggingError("Avatar shape parameter values must be finite numbers")
        import math
        if not math.isfinite(value):
            raise RiggingError("Avatar shape parameter values must be finite numbers")
        definition = known.get(parameter_id) or _unique_variant(parameter_id, sex)
        if definition and not definition["minimum"] <= value <= definition["maximum"]:
            raise RiggingError(
                f"{definition['name']} must be between {definition['minimum']:g} and {definition['maximum']:g}"
            )


def _driver_graph(edges: list[dict[str, Any]]) -> tuple[dict[str, list[dict[str, Any]]], list[str], list[str]]:
    graph: dict[str, list[dict[str, Any]]] = {}
    conflicts: set[str] = set()
    seen: dict[tuple[str, str], str] = {}
    for edge in edges:
        source, target = edge.get("source"), edge.get("target")
        if not isinstance(source, str) or not source.isdecimal() or not isinstance(target, str) or not target.isdecimal():
            raise RiggingError("Avatar parameter driver contains an invalid parameter ID")
        if any(not math.isfinite(edge.get(key, float("nan"))) for key in
               ("source_min", "source_max", "min1", "max1", "max2", "min2")):
            raise RiggingError("Avatar parameter driver contains a nonfinite range")
        if not edge["source_min"] < edge["source_max"]:
            raise RiggingError("Avatar parameter driver has an invalid source range")
        if not edge["min1"] <= edge["max1"] <= edge["max2"] <= edge["min2"]:
            raise RiggingError("Avatar parameter driver breakpoints are conflicting or unordered")
        signature = json.dumps(edge, sort_keys=True, separators=(",", ":"))
        previous = seen.get((source, target))
        if previous is not None and previous != signature:
            conflicts.add(target)
        else:
            seen[(source, target)] = signature
            graph.setdefault(source, []).append(edge)
    nodes = set(graph)
    for outgoing in graph.values():
        nodes.update(edge["target"] for edge in outgoing)
    indegree = {node: 0 for node in nodes}
    for outgoing in graph.values():
        for edge in outgoing:
            indegree[edge["target"]] += 1
    ready = sorted(node for node, degree in indegree.items() if degree == 0)
    ordered: list[str] = []
    while ready:
        node = ready.pop(0)
        ordered.append(node)
        for edge in graph.get(node, []):
            target = edge["target"]
            indegree[target] -= 1
            if indegree[target] == 0:
                ready.append(target)
                ready.sort()
    if len(ordered) != len(nodes):
        cycle_node = min(node for node, degree in indegree.items() if degree)
        raise RiggingError(f"Avatar parameter driver dependency cycle includes parameter {cycle_node}")
    return graph, sorted(conflicts), ordered


def _driven_value(edge: dict[str, Any], source_value: float, target_min: float,
                  target_max: float) -> float:
    """Match the pinned viewer LLDriverParam piecewise driven-weight mapping."""
    source_min, source_max = edge["source_min"], edge["source_max"]
    min1, max1, max2, min2 = (edge[key] for key in ("min1", "max1", "max2", "min2"))
    if source_value <= min1:
        return target_max if min1 == max1 and min1 <= source_min else target_min
    if source_value <= max1:
        if max1 == min1:
            raise RiggingError("Avatar parameter driver has a zero-width rising interval")
        t = (source_value - min1) / (max1 - min1)
        return target_min + t * (target_max - target_min)
    if source_value <= max2:
        return target_max
    if source_value <= min2:
        if min2 == max2:
            raise RiggingError("Avatar parameter driver has a zero-width falling interval")
        t = (source_value - max2) / (min2 - max2)
        return target_max + t * (target_min - target_max)
    return target_max if max2 >= source_max else target_min


def evaluate_parameter_drivers(values: dict[str, float], sex: str,
                               edges: list[dict[str, Any]] | None = None,
                               *, include_defaults: bool = False
                               ) -> tuple[dict[str, float], dict[str, Any]]:
    """Evaluate drivers, optionally seeding omitted source params from viewer defaults."""
    validate_shape_values(values, sex)
    graph, conflicts, ordered = _driver_graph(driver_edges() if edges is None else edges)
    effective = dict(values)
    default_inputs: dict[str, float] = {}
    unsupported: set[str] = set(conflicts)
    if include_defaults:
        for source in ordered:
            if source in graph and source not in effective:
                definition = _unique_variant(source, sex)
                if definition is None:
                    unsupported.update(edge["target"] for edge in graph[source])
                    continue
                value = definition["default"]
                if not math.isfinite(value):
                    raise RiggingError("Avatar parameter driver default is nonfinite")
                effective[source] = value
                default_inputs[source] = value
    base_effective = dict(effective)
    active_sources_by_target: dict[str, set[str]] = {}
    ambiguous_targets: set[str] = set()
    generated: dict[str, float] = {}
    for source in ordered:
        source_value = effective.get(source)
        if source_value is None:
            continue
        for edge in graph.get(source, []):
            target = edge["target"]
            if edge.get("source_sex", "both") not in {"both", sex}:
                continue
            if target in conflicts or target in ambiguous_targets:
                unsupported.add(target)
                continue
            active_sources = active_sources_by_target.setdefault(target, set())
            active_sources.add(source)
            if len(active_sources) > 1:
                ambiguous_targets.add(target)
                unsupported.add(target)
                generated.pop(target, None)
                if target in base_effective:
                    effective[target] = base_effective[target]
                else:
                    effective.pop(target, None)
                continue
            target_definition = _unique_variant(target, sex)
            if target_definition is None:
                unsupported.add(target)
                continue
            result = _driven_value(edge, source_value, target_definition["minimum"],
                                   target_definition["maximum"])
            if not math.isfinite(result):
                raise RiggingError("Avatar parameter driver produced a nonfinite value")
            generated[target] = result
            effective[target] = result
    return effective, {"generated": generated, "default_inputs": default_inputs,
                       "unsupported_targets": sorted(unsupported),
                       "source_values_preserved": True}


def _driver_inputs_reaching(target_ids: set[str], sex: str) -> set[str]:
    """Return explicit source IDs whose supported driver chain reaches targets."""
    graph, conflicts, _ordered = _driver_graph(driver_edges())
    reverse: dict[str, set[str]] = {}
    for source, outgoing in graph.items():
        for edge in outgoing:
            target = edge["target"]
            if (edge.get("source_sex", "both") in {"both", sex}
                    and target not in conflicts and _unique_variant(target, sex) is not None):
                reverse.setdefault(target, set()).add(source)
    pending = list(target_ids)
    ancestors: set[str] = set()
    while pending:
        target = pending.pop()
        for source in reverse.get(target, ()):
            if source not in ancestors:
                ancestors.add(source)
                pending.append(source)
    return ancestors


def parse_shape_xml(raw: bytes) -> dict[str, Any]:
    """Parse a bounded Linden archetype XML file without entity/resource access."""
    if not isinstance(raw, bytes) or not raw or len(raw) > MAX_SHAPE_XML_BYTES:
        raise RiggingError("Avatar shape XML must be a nonempty file no larger than 4 MiB")
    if b"\x00" in raw:
        raise RiggingError("UTF-16/UTF-32 shape XML is not supported; use viewer-compatible ASCII or UTF-8 XML")
    if re.search(rb"<!\s*(DOCTYPE|ENTITY)\b", raw, re.IGNORECASE):
        raise RiggingError("Avatar shape XML DTDs and entity declarations are not allowed")
    if raw.count(b"<") > 100_000:
        raise RiggingError("Avatar shape XML exceeds the bounded record-count limit")
    try:
        parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))
        root = ET.fromstring(raw, parser=parser)
    except ET.ParseError as exc:
        raise RiggingError(f"Avatar shape XML is malformed: {exc}") from exc
    if root.tag != "linden_genepool":
        raise RiggingError("Expected a Linden linden_genepool avatar shape document")
    if sum(1 for _ in root.iter()) > 100_000:
        raise RiggingError("Avatar shape XML exceeds the bounded element-count limit")
    version = root.get("version")
    if version != "1.0":
        raise RiggingError(f"Unsupported Linden shape XML version: {version or '(missing)'}")
    archetypes = root.findall("archetype")
    if len(archetypes) != 1:
        raise RiggingError("Avatar shape XML must contain exactly one archetype")
    archetype = archetypes[0]
    values: dict[str, float] = {}
    textures: list[dict[str, str]] = []
    warnings: list[str] = []
    for child in archetype:
        if not isinstance(child.tag, str):
            continue
        if child.tag == "param":
            parameter_id, raw_value = child.get("id"), child.get("value")
            if (not parameter_id or not parameter_id.isdecimal() or len(parameter_id) > 12
                    or raw_value is None):
                raise RiggingError("Avatar shape XML contains a parameter without a decimal ID or value")
            try:
                value = float(raw_value)
            except ValueError as exc:
                raise RiggingError(f"Shape parameter {parameter_id} has an invalid value") from exc
            if not math.isfinite(value):
                raise RiggingError(f"Shape parameter {parameter_id} must be finite")
            if parameter_id in values and not math.isclose(values[parameter_id], value, rel_tol=0, abs_tol=1e-12):
                raise RiggingError(f"Shape XML has conflicting duplicate values for parameter {parameter_id}")
            values[parameter_id] = value
        elif child.tag == "texture":
            texture_id = child.get("te")
            if texture_id is None or not texture_id.isdecimal():
                raise RiggingError("Avatar shape XML contains a texture without a numeric te index")
            # UUID is retained as opaque metadata. It is never fetched or opened.
            textures.append(dict(child.attrib))
        else:
            warnings.append(f"Unrecognized archetype child <{child.tag}> is preserved in the original XML")
    known = parameter_catalog()
    recognized = sum(parameter_id in known for parameter_id in values)
    supported = parameter_map()
    direct = sum(parameter_id in supported for parameter_id in values)
    sex = _shape_sex(values)
    validate_shape_values(values, sex)
    _effective, driver_report = evaluate_parameter_drivers(values, sex, include_defaults=True)
    _explicit_effective, explicit_report = evaluate_parameter_drivers(values, sex)
    driver_inputs = _driver_inputs_reaching(set(supported), sex)
    evaluated_ids = ({parameter_id for parameter_id in values if parameter_id in supported}
                     | {parameter_id for parameter_id in explicit_report["generated"]
                        if parameter_id in supported}
                     | {parameter_id for parameter_id in values if parameter_id in driver_inputs})
    unsupported = len(set(values) - evaluated_ids)
    return {"values": values, "sex": sex, "name": archetype.get("name", ""),
            "textures": textures, "raw_b64": base64.b64encode(raw).decode("ascii"),
            "source_version": version, "parameter_count": len(values),
            "recognized_count": recognized, "direct_count": direct,
            "evaluated_count": len(evaluated_ids),
            "driven_input_count": len(set(values) & driver_inputs),
            "default_driver_input_count": len(driver_report["default_inputs"]),
            "generated_preview_count": sum(parameter_id in supported
                                           for parameter_id in driver_report["generated"]),
            "generated_from_defaults_count": sum(
                parameter_id in supported
                for parameter_id in set(driver_report["generated"]) - set(explicit_report["generated"])
            ),
            "preserved_unsupported_count": unsupported,
            "warnings": warnings}


def validate_shape_xml_source(encoded: str | None, *, parse: bool = True) -> None:
    if encoded is None:
        return
    if not isinstance(encoded, str) or len(encoded) > ((MAX_SHAPE_XML_BYTES + 2) // 3) * 4:
        raise RiggingError("Preserved avatar shape XML exceeds the project safety limit")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise RiggingError("Preserved avatar shape XML attachment is invalid") from exc
    if parse:
        parse_shape_xml(raw)


def export_shape_xml(values: dict[str, float], source_xml_b64: str | None = None,
                     archetype_name: str = "Nexus Studio Shape",
                     sex: str | None = None) -> bytes:
    """Write current values while retaining unrelated imported XML records."""
    sex = sex or _shape_sex(values)
    validate_shape_values(values, sex)
    if source_xml_b64:
        validate_shape_xml_source(source_xml_b64)
        parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))
        root = ET.fromstring(base64.b64decode(source_xml_b64, validate=True), parser=parser)
        archetype = root.find("archetype")
    else:
        root = ET.Element("linden_genepool", {"version": "1.0"})
        archetype = ET.SubElement(root, "archetype", {"name": archetype_name[:256]})
    if archetype is None:
        raise RiggingError("Preserved avatar shape XML has no archetype")
    elements: dict[str, list[ET.Element]] = {}
    for item in archetype.findall("param"):
        ident = item.get("id")
        if ident:
            elements.setdefault(ident, []).append(item)
    for ident, value in sorted(values.items(), key=lambda item: int(item[0])):
        matching_elements = elements.get(ident)
        if not matching_elements:
            matching_elements = [ET.SubElement(archetype, "param", {"id": ident})]
        definition = parameter_map().get(ident) or _unique_variant(ident, sex)
        for element in matching_elements:
            element.set("value", format(float(value), ".9g"))
            if definition and "u8" in element.attrib:
                span = definition["maximum"] - definition["minimum"]
                normalized = 0 if span == 0 else round((value - definition["minimum"]) / span * 255)
                element.set("u8", str(max(0, min(255, normalized))))
    body = ET.tostring(root, encoding="us-ascii", xml_declaration=False,
                       short_empty_elements=True)
    # The viewer archetype convention specifies this declaration and ASCII
    # encoding. Numeric references keep arbitrary user text ASCII-safe.
    return b'<?xml version="1.0" encoding="US-ASCII" standalone="yes"?>\n' + body


def effective_bone_effects(skeleton: Skeleton) -> dict[str, tuple[tuple[float, float, float],
                                                                  tuple[float, float, float]]]:
    """Return Viewer additive local scale and position deltas by exact bone name.

    Viewer volume and skeleton morphs add ``effect * (value - default)`` to
    the joint's current local scale and position. The caller applies these
    deltas to the preserved rest basis so repeated preview evaluation never
    accumulates edits on the imported rig.
    """
    validate_shape_values(skeleton.avatar_shape_values, skeleton.avatar_shape_sex)
    definitions = parameter_map()
    evaluated_values, _driver_report = evaluate_parameter_drivers(
        skeleton.avatar_shape_values, skeleton.avatar_shape_sex,
        include_defaults=bool(skeleton.avatar_shape_xml_source_b64)
    )
    bone_names = {bone.name for bone in skeleton.bones}
    from .viewer_collision_baselines import collision_baseline_status
    baseline_active = collision_baseline_status(skeleton)["active"]
    effects: dict[str, list[list[float]]] = {}
    for parameter_id, record in definitions.items():
        current = evaluated_values.get(parameter_id, record["default"])
        if current == record["default"]:
            continue
        if record["sex"] not in {"all", skeleton.avatar_shape_sex}:
            continue
        delta = current - record["default"]
        for entry in record["bones"]:
            name = entry["name"]
            if name not in bone_names:
                continue
            state = effects.setdefault(name, [[0.0, 0.0, 0.0], [0.0, 0.0, 0.0]])
            for axis in range(3):
                state[0][axis] += delta * entry["scale"][axis]
                state[1][axis] += delta * entry["offset"][axis]
        # Collision-volume deltas are defined around the Viewer skeleton
        # transform. Exact source matching or an explicit fingerprinted creator
        # approval is required; ordinary imported rest transforms are not a
        # substitute for the Viewer baseline.
        if baseline_active:
            for entry in record["collision_volumes"]:
                name = entry["name"]
                if name not in bone_names:
                    continue
                state = effects.setdefault(name, [[0.0, 0.0, 0.0], [0.0, 0.0, 0.0]])
                for axis in range(3):
                    state[0][axis] += delta * entry["scale"][axis]
                    state[1][axis] += delta * entry["offset"][axis]
    return {name: (tuple(value[0]), tuple(value[1])) for name, value in effects.items()}


def shape_compatibility(skeleton: Skeleton) -> dict[str, Any]:
    effects = effective_bone_effects(skeleton)
    from .viewer_collision_baselines import collision_baseline_status
    baseline_status = collision_baseline_status(skeleton)
    _evaluated, driver_report = evaluate_parameter_drivers(
        skeleton.avatar_shape_values, skeleton.avatar_shape_sex,
        include_defaults=bool(skeleton.avatar_shape_xml_source_b64)
    )
    available = {bone.name for bone in skeleton.bones}
    def has_evaluable_effect(record):
        direct_names = {item["name"] for item in record["bones"]}
        collision_names = {item["name"] for item in record["collision_volumes"]}
        return bool(direct_names & available or
                    (baseline_status["active"] and collision_names & available))

    active: set[str] = set()
    missing = set()
    collision_pending: set[str] = set()
    for parameter_id, value in skeleton.avatar_shape_values.items():
        record = parameter_map().get(parameter_id)
        if not record or value == record["default"]:
            continue
        names = {item["name"] for item in (*record["bones"], *record["collision_volumes"])}
        if has_evaluable_effect(record):
            active.add(parameter_id)
        else:
            missing.update(names - available)
            if {item["name"] for item in record["collision_volumes"]} & available:
                collision_pending.add(parameter_id)
    recognized = sum(parameter_id in parameter_catalog() for parameter_id in skeleton.avatar_shape_values)
    direct_ids = set(parameter_map())
    for parameter_id in driver_report["generated"]:
        record = parameter_map().get(parameter_id)
        if record:
            if has_evaluable_effect(record):
                active.add(parameter_id)
            elif {item["name"] for item in record["collision_volumes"]} & available:
                collision_pending.add(parameter_id)
    supported_inputs = _driver_inputs_reaching(active, skeleton.avatar_shape_sex)
    supported_driver_inputs = (
        supported_inputs & (set(skeleton.avatar_shape_values) | set(driver_report["default_inputs"]))
    )
    evaluated_ids = active | supported_driver_inputs
    return {
        "reference": REFERENCE_ID,
        "direct_transform_definitions": len(parameter_map()),
        "evaluated_bones": len(effects),
        "active_parameters": len(active),
        "recognized_parameters": recognized,
        "evaluated_parameters": len(evaluated_ids),
        "preserved_unsupported_parameters": len(set(skeleton.avatar_shape_values) - evaluated_ids),
        "generated_driver_parameters": len(set(driver_report["generated"]) & direct_ids & active),
        "unsupported_driver_targets": driver_report["unsupported_targets"],
        "missing_effect_bones": sorted(missing),
        "collision_effects_pending_baseline": sorted(collision_pending),
        "collision_baseline": baseline_status,
        "vertex_morphs_unavailable": True,
    }
