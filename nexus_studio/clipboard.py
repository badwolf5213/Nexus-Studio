# SPDX-License-Identifier: GPL-2.0-or-later
"""Copy and Paste for whole objects, also from one project into another."""

from __future__ import annotations

import copy
import json
import re
from typing import Any, Mapping
import uuid

from .groups import _roots
from .scene import Material, Scene, SceneError, SceneObject


def _words(data) -> str:
    """Everything written in a record, also inside the packed levels of Edit Poly."""
    from .edit_levels import unpack
    text = [json.dumps(data, ensure_ascii=False)]
    packed = [data.get("below"), *(item.get("parameters", {}).get("edit") for item in data.get("modifiers") or ())]
    text += [_words(unpack(item)) for item in packed if item]
    return "".join(text)


def take(scene: Scene, object_ids) -> dict[str, Any]:
    """A record of these objects, with what is in a group or wall and the materials they wear."""
    from .viewport_render import relative_transform
    from .walls import together

    asked = _roots(scene, object_ids)
    if not asked:
        raise SceneError("Select the objects to copy first")
    everything = together(scene, asked)
    records = [scene.objects[item].to_dict() for item in everything]
    words = "".join(map(_words, records))
    loose = {}
    for item in asked:  # where it is in the world, for when its parent is not there any more
        if scene.objects[item].parent_id is not None:
            position, rotation, scale, _exact = relative_transform(scene, item, None)
            loose[item] = [list(position), list(rotation), list(scale)]
    # A deep copy, because the scene goes on changing its own lists.
    return copy.deepcopy({"objects": records, "roots": asked, "loose": loose,
                          "materials": [item.to_dict() for item in scene.materials.values() if item.id in words]})


def pictures_in(clip: Mapping[str, Any]) -> set[str]:
    """The pictures these objects and their materials need."""
    return ({asset for item in clip["materials"] for asset in item["texture_maps"].values()}
            | {item["ao_map"] for item in clip["objects"] if item.get("ao_map")})


def put(scene: Scene, clip: Mapping[str, Any], turn: int = 1) -> tuple[list[str], list[str]]:
    """Add the copied objects and select them: (all new IDs, names that lost their skeleton).

    They come beside the originals, each ``turn`` one place further, or in the same place when
    the originals are not in this scene.
    """
    from . import layers
    from .rigging import RiggingError, deformed_vertices
    from .viewport_render import object_bounds, translate_object_world

    records, roots = clip.get("objects"), clip.get("roots")
    if (not isinstance(records, list) or not records or not isinstance(roots, list) or not roots
            or type(turn) is not int or not 1 <= turn <= 10_000):
        raise SceneError("There is nothing to paste")
    beside = all(item in scene.objects for item in roots)
    for record in clip.get("materials", ()):
        material = Material.from_dict(record)
        scene.materials.setdefault(material.id, material)
    twins = {record["id"]: str(uuid.uuid4()) for record in records}
    names, unbound = {obj.name for obj in scene.objects.values()}, []
    for record in records:
        obj = SceneObject.from_dict(record)
        old, obj.id = obj.id, twins[obj.id]
        obj.frozen = False
        if obj.name in names:
            base, number = re.sub(r"_\d{1,6}$", "", obj.name)[:500], 1
            while f"{base}_{number:03}" in names:
                number += 1
            obj.name = f"{base}_{number:03}"
        names.add(obj.name)
        if obj.parent_id in twins:
            obj.parent_id = twins[obj.parent_id]
        elif obj.parent_id is not None and obj.parent_id not in scene.objects:
            obj.parent_id = None
            if old in clip.get("loose", {}):
                obj.position, obj.rotation_degrees, obj.scale = map(tuple, clip["loose"][old])
        if obj.skin_binding is not None:
            rig = scene.skeletons.get(obj.skin_binding.skeleton_id)
            try:
                if rig is None:
                    raise RiggingError("The skeleton is not in this project")
                obj.skin_binding.validate(len(obj.mesh.vertices), {bone.id for bone in rig.bones})
                if rig.bones:  # it may stand in another pose by now
                    obj.mesh.vertices = list(deformed_vertices(rig, obj.skin_binding))
                rig.mesh_object_ids = [*rig.bound_object_ids(), obj.id]
            except RiggingError:
                obj.skin_binding = None
                unbound.append(obj.name)
        scene.objects[obj.id] = obj
    made = list(twins.values())
    closed = layers.layers_with(scene, "hidden") | layers.layers_with(scene, "frozen")
    lost = [item for item in made if scene.objects[item].layer in closed
            or scene.objects[item].layer is not None and scene.objects[item].layer not in scene.layers]
    for item in lost:  # as with anything new, they go where they can be seen
        scene.objects[item].layer = None
    layers.receive(scene, lost, always=True)
    chosen = [twins[item] for item in roots]
    for item in chosen:
        scene.objects[item].hidden = False
    if beside:
        boxes = [object_bounds(scene, item) for item in chosen]
        width = max(box[1][0] for box in boxes) - min(box[0][0] for box in boxes)
        for item in chosen:
            translate_object_world(scene, item, ((width * 1.1 or 0.5) * turn, 0.0, 0.0))
    scene.set_object_selection(chosen, chosen[-1])
    return made, unbound


def drop_to_ground(scene: Scene, object_ids) -> dict[str, float]:
    """Put each object with its lowest point on the ground. A group moves as one."""
    from .viewport_render import object_bounds, translate_object_world
    from .groups import members

    moved = {}
    for item in _roots(scene, object_ids):
        lowest = min(object_bounds(scene, part)[0][2] for part in (item, *members(scene, item))
                     if part == item or scene.objects[part].mesh.vertices)
        if abs(lowest) > 1e-9:
            translate_object_world(scene, item, (0.0, 0.0, -lowest))
        moved[item] = -lowest
    if not moved:
        raise SceneError("Select the objects to put on the ground first")
    return moved
