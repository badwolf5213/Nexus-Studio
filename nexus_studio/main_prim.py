# SPDX-License-Identifier: GPL-2.0-or-later
"""The main prim: the part that stays the root when an upload of several parts becomes one linked object.

Three rules decide this outside Nexus. OpenSim makes the first part it receives the root. Northern Lights
Grid Viewer sends the parts in the order of the file. Firestorm does not: it sends the part whose name comes
first, in plain byte order, and takes two parts with one name for the same model. So the main prim is
written first, its name in the file sorts first, and no two names are the same.
"""

from __future__ import annotations

from .groups import members, surfaces_of
from .scene import Scene, SceneError


def _home(scene: Scene, object_id: str) -> str | None:
    """The outermost group an object is in: every group can have its own main prim."""
    found, current, seen = None, scene.objects[object_id].parent_id, set()
    while current in scene.objects and current not in seen:
        seen.add(current)
        if scene.objects[current].group:
            found = current
        current = scene.objects[current].parent_id
    return found


def set_main(scene: Scene, object_id: str, on: bool) -> None:
    obj = scene._object(object_id)
    if type(on) is not bool:
        raise SceneError("Main prim must be on or off")
    if on:
        if surfaces_of(scene, [object_id]) != [object_id]:
            raise SceneError("Choose one model as the main prim. A group, line or light cannot be it")
        home = _home(scene, object_id)
        for other in scene.objects.values():
            if other.main_prim and _home(scene, other.id) == home:
                other.main_prim = False
    obj.main_prim = on


def main_of(scene: Scene, object_ids) -> str | None:
    """The chosen main prim among these objects, or else the one that all the others are linked to."""
    ids = list(object_ids)
    chosen = next((item for item in ids if scene.objects[item].main_prim), None)
    if chosen is not None or len(ids) < 2:
        return chosen
    everyone = set(ids)
    top = next((item for item in ids if scene.objects[item].parent_id is not None), None)
    while top is not None and scene.objects[top].parent_id in scene.objects:  # it can only be above any one of them
        top = scene.objects[top].parent_id
        if top in everyone and everyone <= {top, *members(scene, top)}:
            return top
    return None


def main_first(scene: Scene, object_ids) -> list[str]:
    ids = list(object_ids)
    main = main_of(scene, ids)
    return ids if main is None else [main, *(item for item in ids if item != main)]


def upload_names(names, has_main: bool) -> list[str]:
    """Names for the parts in a file: all different, and with a main prim the first one sorts first."""
    made, used = [], set()
    for name in names:
        unique, number = name, 2
        while unique in used:
            unique, number = f"{name}_{number}", number + 1
        used.add(unique)
        made.append(unique)
    if has_main and len(made) > 1 and made[0] >= min(made[1:]):
        # "A-" is before every other name a file may have, except a few that start with "A" too.
        made[0] = f"A-{made[0]}"
        made[1:] = [f"B-{name}" if name <= made[0] else name for name in made[1:]]
        return upload_names(made, True) if len(set(made)) != len(made) else made
    return made
