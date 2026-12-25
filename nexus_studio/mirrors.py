# SPDX-License-Identifier: GPL-2.0-or-later
"""The Mirror tool of 3ds Max: flip whole objects, or make a flipped copy of them.

As in 3ds Max an object is flipped with a scale below zero. The exports write it with its
corners reversed, so the outside stays outside.
"""

from __future__ import annotations

import math

import numpy as np

from .scene import SceneError

AXES = ("X", "Y", "Z", "XY", "XZ", "YZ")
WORLD = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))


def center_of(scene, object_ids) -> tuple[float, float, float]:
    """What objects are flipped around: the pivot of one, or the middle of several."""
    from .viewport_render import object_bounds, object_world_origin
    if len(object_ids) == 1:
        return tuple(object_world_origin(scene, object_ids[0]))
    boxes = [object_bounds(scene, item) for item in object_ids]
    return tuple((min(box[0][i] for box in boxes) + max(box[1][i] for box in boxes)) / 2.0 for i in range(3))


def _spots(value, label):
    if (not isinstance(value, (list, tuple)) or len(value) != 3
            or any(isinstance(part, bool) or not isinstance(part, (int, float)) or not math.isfinite(part)
                   for part in value)):
        raise SceneError(f"{label} needs three numbers")
    return [float(part) for part in value]


def mirror_objects(scene, object_ids, axis: str = "X", offset: float = 0.0, clone: bool = False,
                   directions=WORLD, center=None) -> list[str]:
    """Flip objects across a mirror, or copies of them, and return the flipped ones.

    ``directions`` are the world directions that X, Y and Z stand for. ``offset`` moves the
    result along every mirrored direction. What is linked to an object goes along with it.
    """
    from .groups import _roots
    from .pivots import settle
    from .viewport_render import _world_matrices
    from .walls import together
    ids = _roots(scene, object_ids)
    if not ids:
        raise SceneError("Select something to mirror")
    if axis not in AXES:
        raise SceneError("Mirror across X, Y, Z, XY, XZ or YZ")
    if isinstance(offset, bool) or not isinstance(offset, (int, float)) or not math.isfinite(offset) or abs(offset) > 1e6:
        raise SceneError("The Mirror offset must be a number")
    if type(clone) is not bool:
        raise SceneError("Making a copy must be on or off")
    if not isinstance(directions, (list, tuple)) or len(directions) != 3:
        raise SceneError("Mirror needs three directions")
    ways = np.array([_spots(way, "A Mirror direction") for way in directions])
    if np.abs(ways @ ways.T - np.eye(3)).max() > 1e-6:
        raise SceneError("The Mirror directions must stand square to each other")
    middle = np.array(center_of(scene, ids) if center is None else _spots(center, "The Mirror center"))
    for item in together(scene, ids):
        obj = scene.objects[item]
        if obj.skin_binding is not None or obj.unresolved_skin is not None or obj.collada_skin_controller is not None:
            raise SceneError(f"{obj.name} is attached to a skeleton, so it cannot be mirrored")
        if obj.cloth_settings is not None:
            raise SceneError(f"{obj.name} is cloth. Mirror it before turning it into cloth")
    if clone:
        scene.copy_objects(ids, 1)
        ids = list(scene.selected_object_ids)
    flip, shift = np.eye(3), np.zeros(3)
    for letter in axis:
        way = ways["XYZ".index(letter)]
        flip = flip @ (np.eye(3) - 2.0 * np.outer(way, way))
        shift += float(offset) * way
    mirror = np.eye(4)
    mirror[:3, :3], mirror[:3, 3] = flip, middle - flip @ middle + shift
    for item in ids:
        obj = scene.objects[item]
        world = np.array(_world_matrices(scene)[item])
        if len(axis) == 1:  # the size below zero goes on the object's own axis that is nearest
            way, sizes = ways["XYZ".index(axis)], np.linalg.norm(world[:3, :3], axis=0)
            nearest = int(np.argmax(np.round(np.abs(way @ (world[:3, :3] / sizes)), 9)))
            obj.scale = tuple(-value if index == nearest else value for index, value in enumerate(obj.scale))
        local = mirror @ world
        if obj.parent_id:
            local = np.linalg.solve(np.array(_world_matrices(scene)[obj.parent_id]), local)
        local[3] = (0.0, 0.0, 0.0, 1.0)
        if not settle(scene, obj, local):
            raise SceneError(f"{obj.name} would be bent out of shape, because it is linked to something with uneven "
                             "sizes. Unlink it first")
    return ids
