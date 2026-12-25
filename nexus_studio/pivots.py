# SPDX-License-Identifier: GPL-2.0-or-later
"""Move and turn an object's pivot while the object itself stays where it is.

The pivot is the object's own zero point, so turning, scaling, linking and exporting all
follow it. Placing it changes the object's position and rotation, and moves the mesh the
opposite way inside the object. ``SceneObject.pivot`` remembers the way back for Reset.
"""

from __future__ import annotations

import numpy as np

from .edit_levels import shifted_below, stack
from .line_models import only_extruded, shifted
from .scene import Scene, SceneError, SceneObject
from .shapes import fingerprint
from .soft_selection import world_points
from .splines import drawn_vertices
from .viewport_render import (
    _local_matrix, _world_matrices, closest_rotation, closest_transform, rotation_matrix, turned_degrees,
    turned_in_world,
)

ACTIONS = ("move", "rotate", "rotate_world", "center", "object", "world", "reset")


def pivot_matrix(obj: SceneObject) -> np.ndarray:
    """Where the mesh's own starting space sits, seen from the pivot."""
    return np.array([*(obj.pivot or np.eye(4)[:3].tolist()), (0.0, 0.0, 0.0, 1.0)])


def own_points(scene: Scene, obj: SceneObject) -> np.ndarray:
    """The points of an object, or of everything in a group, in the object's own space."""
    if not obj.group:
        return np.array(drawn_vertices(obj), dtype=float).reshape(-1, 3)
    from .groups import contents_of
    matrices = _world_matrices(scene)
    inverse, parts = np.linalg.inv(np.array(matrices[obj.id])), [np.zeros((0, 3))]
    for item in contents_of(scene, [obj.id]):
        parts.append(world_points(inverse @ np.array(matrices[item]), drawn_vertices(scene.objects[item])))
    return np.concatenate(parts)


def blocker(obj: SceneObject) -> str | None:
    """Why this object's pivot cannot be changed, in words for the user."""
    if obj.light is not None:
        return f"{obj.name} is a light. It always turns around itself"
    if obj.skin_binding is not None or obj.unresolved_skin is not None or obj.collada_skin_controller is not None:
        return f"{obj.name} is attached to a skeleton, so its pivot has to stay where it is"
    if obj.cloth_settings is not None:
        return f"{obj.name} is cloth. Set the pivot before turning an object into cloth"
    if any(modifier["type"] == "mirror" for modifier in stack(obj)):
        return (f"{obj.name} has a Mirror modifier, which mirrors around the pivot. "
                "Remove the modifier, place the pivot, then add it again")
    return None


def settle(scene: Scene, obj: SceneObject, local) -> bool:
    """Give an object this place below its parent.

    When position, rotation and scale alone cannot express it, the rest goes into the mesh and
    the linked objects, so nothing changes shape. Returns False when the object does not allow that.
    """
    position, rotation, scale, exact = closest_transform(local, obj.scale, obj.name)
    obj.position, obj.rotation_degrees, obj.scale = position, rotation, scale
    if exact or obj.light is not None:  # a light has no shape that could bend
        return True
    if blocker(obj) or not only_extruded(obj):
        return False
    rest = np.linalg.solve(np.array(_local_matrix(obj)), local)
    rest[3] = (0.0, 0.0, 0.0, 1.0)
    for child in [item for item in scene.objects.values() if item.parent_id == obj.id]:
        if not settle(scene, child, rest @ np.array(_local_matrix(child))):
            return False
    _shift_mesh(scene, obj, rest)
    return True


def _shift_mesh(scene: Scene, obj: SceneObject, shift) -> None:
    alive = scene.shape_settings(obj.id) is not None
    obj.mesh.vertices = list(map(tuple, world_points(shift, obj.mesh.vertices).tolist()))
    obj.modifiers = shifted(obj.modifiers, shift)
    if obj.below is not None:
        obj.below = shifted_below(obj.below, shift)
    if alive:
        obj.shape = {**obj.shape, "fingerprint": fingerprint(obj.mesh.vertices, obj.mesh.faces)}
    total = shift @ pivot_matrix(obj)
    size = max(1.0, float(np.abs(total[:3, 3]).max()))
    obj.pivot = None if np.abs(total - np.eye(4)).max() <= 1e-9 * size else [tuple(row) for row in total[:3].tolist()]


def set_pivot(scene: Scene, object_id: str, action: str, value=None) -> bool:
    """Change one pivot and return whether it moved.

    ``move`` takes world meters and ``rotate`` degrees around the pivot's own axes.
    ``rotate_world`` takes a world direction that is as long as the angle in degrees.
    """
    obj = scene._object(object_id)
    if action not in ACTIONS:
        raise SceneError("Unknown pivot action")
    if action in ("move", "rotate", "rotate_world"):
        if (not isinstance(value, (list, tuple)) or len(value) != 3
                or any(isinstance(part, bool) or not isinstance(part, (int, float)) for part in value)
                or not np.isfinite(value).all()):
            raise SceneError("The pivot needs three finite numbers")
    reason = blocker(obj)
    if reason:
        raise SceneError(reason)
    parent = np.array(_world_matrices(scene)[obj.parent_id]) if obj.parent_id else np.eye(4)
    local = np.array(_local_matrix(obj))
    if action == "move":
        return _place(scene, obj, local[:3, 3] + np.linalg.solve(parent[:3, :3], np.array(value, dtype=float)))
    if action == "center":
        points = own_points(scene, obj)
        if not len(points):
            raise SceneError(f"{obj.name} has no points to center on")
        middle = (points.min(axis=0) + points.max(axis=0)) / 2.0
        return _place(scene, obj, local[:3, :3] @ middle + local[:3, 3])
    if action == "rotate":
        return _place(scene, obj, local[:3, 3], turned_degrees(obj, value))
    if action == "rotate_world":
        return _place(scene, obj, local[:3, 3], turned_in_world(scene, object_id, value))
    if action == "world":
        return _place(scene, obj, local[:3, 3], closest_rotation(np.linalg.inv(parent[:3, :3])))
    if obj.pivot is None:
        return False
    position, rotation, scale, _exact = closest_transform(local @ pivot_matrix(obj), obj.scale, obj.name)
    if action == "object":
        return _place(scene, obj, local[:3, 3], rotation)
    return _place(scene, obj, position, rotation, scale)


def _place(scene: Scene, obj: SceneObject, position, rotation=None, scale=None) -> bool:
    """Give the object a new zero point and shift its mesh and linked objects back."""
    before = np.array(_local_matrix(obj))
    position = np.where(np.abs(np.asarray(position) - obj.position) <= 1e-12, obj.position, position)
    if rotation is None or np.abs(rotation_matrix(rotation) - rotation_matrix(obj.rotation_degrees)).max() <= 1e-12:
        rotation = obj.rotation_degrees
        turned = False
    else:
        turned = True
        sizes = np.abs(obj.scale)
        if scale is None and sizes.max() - sizes.min() > 1e-9 * sizes.max():
            # Uneven scale along turned axes would skew the object: keep it in the mesh instead.
            scale = np.sign(obj.scale)
    scale = tuple(obj.scale if scale is None else map(float, scale))
    rescaled = scale != tuple(obj.scale)
    if rescaled and np.allclose(scale, obj.scale, rtol=1e-12, atol=0.0):
        scale, rescaled = tuple(obj.scale), False
    if not turned and not rescaled and np.array_equal(position, obj.position):
        return False
    if rescaled and not only_extruded(obj):
        raise SceneError(f"{obj.name} is scaled unevenly and has modifiers, whose sizes would change. "
                         "Move its pivot without turning it, or remove the modifiers first")
    old = obj.position, obj.rotation_degrees, obj.scale
    obj.position, obj.rotation_degrees, obj.scale = tuple(position.tolist()), tuple(rotation), scale
    shift = np.linalg.solve(np.array(_local_matrix(obj)), before)
    if not turned and not rescaled:
        shift[:3, :3] = np.eye(3)
    shift[3] = (0.0, 0.0, 0.0, 1.0)
    linked = []
    for child in scene.objects.values():
        if child.parent_id != obj.id:
            continue
        if turned or rescaled:
            place = closest_transform(shift @ np.array(_local_matrix(child)), child.scale, child.name)
            if not place[3]:
                obj.position, obj.rotation_degrees, obj.scale = old
                raise SceneError(f"{child.name}, which is linked to {obj.name}, would be bent out of shape. "
                                 "Unlink it first, then link it again after turning the pivot")
        else:
            place = (tuple((np.array(child.position) + shift[:3, 3]).tolist()), child.rotation_degrees, child.scale)
        linked.append((child, place))
    for child, place in linked:
        child.position, child.rotation_degrees, child.scale = place[:3]
    _shift_mesh(scene, obj, shift)
    return True
