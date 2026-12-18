# SPDX-License-Identifier: GPL-2.0-or-later
"""Versioned, evidence-backed subset of Second Life avatar shape effects.

Only bone distortions and collision-volume transforms in the pinned public
viewer definition are evaluated. Viewer vertex morph targets are not included.
"""

from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path
from typing import Any

from .rigging import RiggingError, Skeleton

REFERENCE_ID = "secondlife-avatar_lad-6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7"


@lru_cache(maxsize=1)
def shape_parameters() -> tuple[dict[str, Any], ...]:
    path = Path(__file__).with_name("data") / "avatar_shape_parameters.json"
    try:
        content = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RiggingError(f"Aurora avatar shape reference data is unavailable: {exc}") from exc
    if content.get("reference") != REFERENCE_ID or not isinstance(content.get("records"), list):
        raise RiggingError("Aurora avatar shape reference data has an unsupported revision")
    records = content["records"]
    if len(records) > 256:
        raise RiggingError("Aurora avatar shape reference exceeds its parameter bound")
    seen: set[str] = set()
    for record in records:
        if not isinstance(record, dict) or not isinstance(record.get("id"), str):
            raise RiggingError("Aurora avatar shape definition is malformed")
        if record["id"] in seen:
            raise RiggingError("Aurora avatar shape definition contains duplicate IDs")
        seen.add(record["id"])
        if (not isinstance(record.get("bones"), list)
                or not isinstance(record.get("collision_volumes"), list)):
            raise RiggingError("Aurora avatar shape effect list is malformed")
    return tuple(records)


def parameter_map() -> dict[str, dict[str, Any]]:
    return {record["id"]: record for record in shape_parameters()}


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
        definition = known.get(parameter_id)
        if definition and not definition["minimum"] <= value <= definition["maximum"]:
            raise RiggingError(
                f"{definition['name']} must be between {definition['minimum']:g} and {definition['maximum']:g}"
            )


def effective_bone_effects(skeleton: Skeleton) -> dict[str, tuple[tuple[float, float, float],
                                                                  tuple[float, float, float]]]:
    """Return absolute local scale multipliers and offsets by exact bone name.

    Values are evaluated from the stored defaults each time. This mirrors the
    viewer's delta-from-default parameter semantics without accumulating slider
    changes on the imported rig.
    """
    validate_shape_values(skeleton.avatar_shape_values, skeleton.avatar_shape_sex)
    definitions = parameter_map()
    bone_names = {bone.name for bone in skeleton.bones}
    effects: dict[str, list[list[float]]] = {}
    for parameter_id, record in definitions.items():
        current = skeleton.avatar_shape_values.get(parameter_id, record["default"])
        if current == record["default"]:
            continue
        if record["sex"] not in {"all", skeleton.avatar_shape_sex}:
            continue
        delta = current - record["default"]
        for collection in (record["bones"], record["collision_volumes"]):
            for entry in collection:
                name = entry["name"]
                if name not in bone_names:
                    continue
                state = effects.setdefault(name, [[1.0, 1.0, 1.0], [0.0, 0.0, 0.0]])
                for axis in range(3):
                    state[0][axis] += delta * entry["scale"][axis]
                    state[1][axis] += delta * entry["offset"][axis]
    for name, (scale, _offset) in effects.items():
        if any(not 1e-5 < component <= 100.0 for component in scale):
            raise RiggingError(f"Avatar shape produces an invalid scale on bone {name!r}")
    return {name: (tuple(value[0]), tuple(value[1])) for name, value in effects.items()}


def shape_compatibility(skeleton: Skeleton) -> dict[str, Any]:
    effects = effective_bone_effects(skeleton)
    available = {bone.name for bone in skeleton.bones}
    active = []
    missing = set()
    for parameter_id, value in skeleton.avatar_shape_values.items():
        record = parameter_map().get(parameter_id)
        if not record or value == record["default"]:
            continue
        names = {item["name"] for item in (*record["bones"], *record["collision_volumes"])}
        if names & available:
            active.append(parameter_id)
        else:
            missing.update(names)
    return {
        "reference": REFERENCE_ID,
        "evaluated_bones": len(effects),
        "active_parameters": len(active),
        "missing_effect_bones": sorted(missing),
        "vertex_morphs_unavailable": True,
    }
