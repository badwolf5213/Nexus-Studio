# SPDX-License-Identifier: GPL-2.0-or-later
"""Making modifiers permanent, as Collapse To and Collapse All of 3ds Max do."""

from __future__ import annotations

from dataclasses import replace

from .edit_levels import _put, base_shape, flattened, level_id, opened, stack
from .line_models import to_editable_poly
from .scene import SceneError, validate_modifiers


def base_name(scene, obj) -> str:
    """What the lowest row is called: what the object was made as."""
    if obj.below is not None:
        kind, line = base_shape(obj.below)
    else:
        kind = obj.shape["kind"] if scene.shape_settings(obj.id) is not None else None
        line = obj.spline is not None
    return kind.replace("_", " ").title() if kind else "Line" if line else "Editable Poly"


def collapse(scene, object_id: str, modifier_id: str | None = None) -> int:
    """Make modifiers permanent, from the lowest up to this one, or all. Return how many."""
    obj = scene._object(object_id)
    ids = [item["id"] for item in stack(obj)]
    if not ids:
        raise SceneError(f"{obj.name} has no modifiers to collapse")
    if modifier_id is not None and modifier_id not in ids:
        raise SceneError("This modifier is not on the object any more")
    count = len(ids) if modifier_id is None else ids.index(modifier_id) + 1
    present, whole = level_id(obj), flattened(obj)
    later = whole.modifiers[count:]
    if not later:
        to_editable_poly(scene, object_id)
        return count
    _put(scene, obj, whole)
    to_editable_poly(scene, object_id, replace(obj, modifiers=obj.modifiers[:count]))
    validate_modifiers(later)
    obj.modifiers = later
    obj.shown_mesh()  # the ones that stay have to work on the result
    if present in ids[count:]:
        _put(scene, obj, opened(obj, present))
    return count
