# SPDX-License-Identifier: GPL-2.0-or-later
"""Making modifiers permanent, as Collapse To and Collapse All of 3ds Max do."""

from __future__ import annotations

from dataclasses import replace

from .line_models import to_editable_poly
from .scene import SceneError, validate_modifiers


def base_name(scene, obj) -> str:
    """What the lowest row is called: what the object was made as."""
    if scene.shape_settings(obj.id) is not None:
        return obj.shape["kind"].replace("_", " ").title()
    return "Line" if obj.spline is not None else "Editable Poly"


def collapse(scene, object_id: str, modifier_id: str | None = None) -> int:
    """Make modifiers permanent, from the lowest up to this one, or all. Return how many."""
    obj = scene._object(object_id)
    if not obj.modifiers:
        raise SceneError(f"{obj.name} has no modifiers to collapse")
    index = len(obj.modifiers) - 1
    if modifier_id is not None:
        index = next((i for i, item in enumerate(obj.modifiers) if item["id"] == modifier_id), None)
        if index is None:
            raise SceneError("This modifier is not on the object any more")
    later = obj.modifiers[index + 1:]
    trial = replace(obj, modifiers=obj.modifiers[:index + 1])
    to_editable_poly(scene, object_id, trial)
    validate_modifiers(later)
    obj.modifiers = later
    obj.shown_mesh()  # the ones that stay have to work on the result
    return index + 1
