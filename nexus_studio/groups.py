# SPDX-License-Identifier: GPL-2.0-or-later
"""Groups, built the way 3ds Max does it: an invisible parent object holds the members.

The head is an object without geometry whose ``group`` is "closed" or "open". Everything
below it belongs to the group. Because the members are linked to it, moving, turning,
scaling, copying and hiding the head carries them along.
"""

from __future__ import annotations

import uuid

import numpy as np

from .scene import MeshData, Scene, SceneError, SceneObject


def members(scene: Scene, object_id: str) -> list[str]:
    """Everything linked below an object, parents before their children."""
    children: dict[str, list[str]] = {}
    for obj in scene.objects.values():
        if obj.parent_id:
            children.setdefault(obj.parent_id, []).append(obj.id)
    found, pending = [], [object_id]
    while pending:
        below = children.get(pending.pop(0), [])
        found += below
        pending += below
    return found


def with_members(scene: Scene, object_ids) -> list[str]:
    """The same objects, each group followed by everything in it."""
    result: dict[str, None] = {}
    for object_id in object_ids:
        result[object_id] = None
        if object_id in scene.objects and scene.objects[object_id].group:
            result.update(dict.fromkeys(members(scene, object_id)))
    return list(result)


def contents_of(scene: Scene, object_ids) -> list[str]:
    """The real objects among these: groups are replaced by what is in them."""
    return [item for item in with_members(scene, object_ids)
            if item not in scene.objects or not scene.objects[item].group]


def meshes_of(scene: Scene, object_ids) -> list[str]:
    """The objects whose polygons can be edited: like ``contents_of``, but without lines and lights."""
    return [item for item in contents_of(scene, object_ids)
            if item not in scene.objects or scene.objects[item].spline is None and scene.objects[item].light is None]


def surfaces_of(scene: Scene, object_ids) -> list[str]:
    """The objects that show a surface, models made from a line included."""
    from .line_models import is_flat
    return [item for item in contents_of(scene, object_ids)
            if item not in scene.objects or not is_flat(scene.objects[item]) and scene.objects[item].light is None]


def selection_target(scene: Scene, object_id: str | None) -> str | None:
    """What a click on an object selects: its outermost closed group, or the object itself."""
    target, current, seen = object_id, object_id, set()
    while current in scene.objects and current not in seen:
        seen.add(current)
        if scene.objects[current].group == "closed":
            target = current
        current = scene.objects[current].parent_id
    return target


def selection_targets(scene: Scene, object_ids) -> list[str]:
    return list(dict.fromkeys(selection_target(scene, item) for item in object_ids))


def enclosing_group(scene: Scene, object_id: str) -> str | None:
    """The nearest group an object is in, not counting itself."""
    current = scene.objects[object_id].parent_id
    while current is not None and not scene.objects[current].group:
        current = scene.objects[current].parent_id
    return current


def _roots(scene: Scene, object_ids) -> list[str]:
    chosen = list(dict.fromkeys(object_ids))
    for item in chosen:
        scene._object(item)
    below = {inside for item in chosen for inside in members(scene, item)}
    return [item for item in chosen if item not in below]


def group_objects(scene: Scene, object_ids, name: str | None = None) -> str:
    """Put objects into a new closed group and return its ID."""
    from .viewport_render import object_bounds

    roots = _roots(scene, object_ids)
    if len(roots) < 1:
        raise SceneError("Select the objects to group")
    names = {obj.name for obj in scene.objects.values()}
    if name is None or not str(name).strip():
        number = 1
        while f"Group_{number:03}" in names:
            number += 1
        name = f"Group_{number:03}"
    if not isinstance(name, str) or len(name.strip()) > 512:
        raise SceneError("Group name must contain 1-512 characters")
    boxes = [object_bounds(scene, item) for item in roots]
    middle = tuple((min(box[0][i] for box in boxes) + max(box[1][i] for box in boxes)) / 2 for i in range(3))
    parents = {scene.objects[item].parent_id for item in roots}
    head = SceneObject(str(uuid.uuid4()), name.strip(), MeshData([], []), group="closed")
    head.parent_id = parents.pop() if len(parents) == 1 else None
    layers = {scene.objects[item].layer for item in roots}
    head.layer = layers.pop() if len(layers) == 1 else None
    head.position = middle
    if head.parent_id:
        from .viewport_render import _world_matrices
        inverse = np.linalg.inv(np.array(_world_matrices(scene)[head.parent_id]))
        head.position = tuple((inverse @ (*middle, 1.0))[:3].tolist())
    scene.objects[head.id] = head
    for item in roots:
        obj = scene.objects[item]
        if obj.parent_id == head.parent_id:  # only the zero point differs, so nothing can bend
            obj.position = tuple(a - b for a, b in zip(obj.position, head.position))
            obj.parent_id = head.id
        else:
            scene.set_parent(item, head.id, keep_world=True)
    drop_empty(scene)
    scene.set_object_selection([head.id], head.id)
    return head.id


def ungroup(scene: Scene, object_ids) -> list[str]:
    """Take groups apart by one level and return what was in them."""
    heads = [item for item in dict.fromkeys(object_ids) if scene._object(item).group]
    if not heads:
        raise SceneError("Select a group to take apart")
    freed = []
    for item in heads:
        outside = scene.objects[item].parent_id
        inside = [obj.id for obj in scene.objects.values() if obj.parent_id == item]
        for child in inside:
            relink(scene, child, outside)
        del scene.objects[item]
        freed += inside
    freed = [item for item in freed if item in scene.objects]
    scene.set_object_selection(freed, freed[-1] if freed else None)
    return freed


def set_open(scene: Scene, object_ids, opened: bool) -> list[str]:
    """Open or close groups. Closing also works with a member of an open group."""
    heads = []
    for item in dict.fromkeys(object_ids):
        if scene._object(item).group and (opened or scene.objects[item].group == "open"):
            heads.append(item)
        elif not opened and enclosing_group(scene, item):
            heads.append(enclosing_group(scene, item))
    heads = list(dict.fromkeys(heads))
    if not heads:
        raise SceneError("Select a group to open" if opened else "Select an open group, or something in it, to close")
    for item in heads:
        scene.objects[item].group = "open" if opened else "closed"
    chosen = selection_targets(scene, heads)
    scene.set_object_selection(chosen, chosen[-1])
    return heads


def add_to_group(scene: Scene, object_ids, group_id: str) -> int:
    """Put objects into an existing group."""
    if not scene._object(group_id).group:
        raise SceneError("Choose a group to add to")
    roots = [item for item in _roots(scene, [item for item in object_ids if item != group_id])
             if scene.objects[item].parent_id != group_id]
    if not roots:
        raise SceneError("Select the group together with the objects to add")
    for item in roots:
        relink(scene, item, group_id)
    drop_empty(scene)
    target = selection_target(scene, group_id)
    scene.set_object_selection([target], target)
    return len(roots)


def remove_from_group(scene: Scene, object_ids) -> list[str]:
    """Take members out of their group; they stay where they are."""
    roots = [item for item in _roots(scene, object_ids) if enclosing_group(scene, item)]
    if not roots:
        raise SceneError("Open the group and select what to take out")
    for item in roots:
        relink(scene, item, scene.objects[enclosing_group(scene, item)].parent_id)
    drop_empty(scene)
    chosen = selection_targets(scene, roots)
    scene.set_object_selection(chosen, chosen[-1])
    return roots


def relink(scene: Scene, object_id: str, parent_id: str | None) -> None:
    """Link to another parent without any visible change, also below an unevenly scaled one."""
    from .pivots import settle
    from .viewport_render import _identity, _world_matrices

    ancestor = parent_id
    while ancestor is not None:
        if ancestor == object_id:
            raise SceneError("A group cannot be put into something that belongs to it")
        ancestor = scene.objects[ancestor].parent_id
    obj, matrices = scene.objects[object_id], _world_matrices(scene)
    if obj.parent_id == parent_id:
        return
    local = np.linalg.solve(np.array(matrices[parent_id] if parent_id else _identity()), np.array(matrices[object_id]))
    obj.parent_id = parent_id
    if not settle(scene, obj, local):
        raise SceneError(f"{obj.name} would be bent out of shape, because the group is scaled unevenly. "
                         "Give the group the same scale in X, Y and Z first")


def drop_empty(scene: Scene) -> None:
    """Remove groups that lost their last member."""
    while True:
        used = {obj.parent_id for obj in scene.objects.values()}
        empty = [obj.id for obj in scene.objects.values()
                 if obj.group and obj.id not in used and obj.id not in scene.protected_components]
        if not empty:
            return
        for item in empty:
            del scene.objects[item]
        scene.selected_object_ids = [item for item in scene.selected_object_ids if item in scene.objects]
        if scene.active_object_id not in scene.objects:
            scene.active_object_id = scene.selected_object_ids[-1] if scene.selected_object_ids else None
