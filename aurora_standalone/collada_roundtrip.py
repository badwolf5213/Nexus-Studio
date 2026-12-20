# SPDX-License-Identifier: GPL-2.0-or-later
"""Fingerprints for safe byte-preserving COLLADA controller round trips."""

from __future__ import annotations

import hashlib
import json
from typing import Any


def editable_geometry_fingerprint(scene, obj) -> str:
    """Hash source-editable mesh/material/object state, excluding later rig approval."""
    material_ids = {obj.material_id} if obj.material_id else set()
    material_ids.update(item for item in obj.mesh.face_material_ids if item)
    materials = {
        material_id: scene.materials[material_id].to_dict()
        for material_id in sorted(material_ids) if material_id in scene.materials
    }
    ancestry = []
    current = obj
    seen = set()
    while current is not None:
        if current.id in seen:
            raise ValueError("Object parent chain is cyclic")
        seen.add(current.id)
        ancestry.append({"id": current.id, "position": list(current.position),
                         "rotation_degrees": list(current.rotation_degrees),
                         "scale": list(current.scale), "parent_id": current.parent_id})
        current = scene.objects.get(current.parent_id) if current.parent_id else None
    payload: dict[str, Any] = {
        "object_name": obj.name,
        "object_transform_chain": ancestry,
        "mesh": obj.mesh.to_dict(),
        "object_material_id": obj.material_id,
        "materials": materials,
        "modifiers": obj.modifiers,
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def controller_data_fingerprint(controller) -> str:
    payload = controller.to_dict()
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
