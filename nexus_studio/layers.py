# SPDX-License-Identifier: GPL-2.0-or-later
"""Freeze and layers, as in 3ds Max.

A frozen object stays in sight, but cannot be selected or changed. A layer is a named set of
objects that is shown, hidden or frozen as a whole. Every object is in exactly one layer; the
Main layer always exists and needs no record until somebody hides or freezes it.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from typing import Any, Mapping
import uuid

MAIN = "main"
MAIN_NAME = "Main"
MOST = 256
_NAME_LENGTH = 100


class LayerError(ValueError):
    """A layer has a wrong value, or something frozen or hidden is in the way."""


@dataclass(frozen=True)
class Layer:
    id: str
    name: str
    hidden: bool = False
    frozen: bool = False

    def checked(self) -> Layer:
        if self.id != MAIN:
            try:
                if str(uuid.UUID(self.id)) != self.id:
                    raise ValueError
            except (ValueError, TypeError, AttributeError) as exc:
                raise LayerError("Layer ID must be a UUID") from exc
        if not isinstance(self.name, str) or not self.name.strip() or len(self.name) > _NAME_LENGTH:
            raise LayerError(f"A layer name must have 1 to {_NAME_LENGTH} characters")
        if type(self.hidden) is not bool or type(self.frozen) is not bool:
            raise LayerError("Layer switches must be on or off")
        return self

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Layer:
        if not isinstance(data, Mapping):
            raise LayerError("Layer must be an object")
        try:
            return cls(**{key: data[key] for key in cls.__dataclass_fields__ if key in data}).checked()
        except TypeError as exc:
            raise LayerError("Layer is incomplete") from exc


# -- looking things up ---------------------------------------------------------


def all_layers(scene) -> list[Layer]:
    """Main first, then the others in the order they were made."""
    main = scene.layers.get(MAIN) or Layer(MAIN, MAIN_NAME)
    return [main, *(layer for key, layer in scene.layers.items() if key != MAIN)]


def layer(scene, layer_id: str | None) -> Layer:
    if layer_id is None or layer_id == MAIN:
        return scene.layers.get(MAIN) or Layer(MAIN, MAIN_NAME)
    try:
        return scene.layers[layer_id]
    except (KeyError, TypeError) as exc:
        raise LayerError("That layer does not exist") from exc


def layer_of(scene, object_id: str) -> Layer:
    return layer(scene, scene.objects[object_id].layer)


def objects_in(scene, layer_id: str) -> list[str]:
    wanted = None if layer_id == MAIN else layer_id
    return [obj.id for obj in scene.objects.values() if obj.layer == wanted]


def layers_with(scene, switch: str) -> set:
    """The layers that are hidden or frozen, written the way objects refer to them."""
    return {None if key == MAIN else key for key, item in scene.layers.items() if getattr(item, switch)}


def frozen_object_ids(scene) -> set[str]:
    """Objects that are frozen themselves, through their layer, or with the object or group they belong to."""
    whole = layers_with(scene, "frozen")
    heads = {obj.id for obj in scene.objects.values() if obj.frozen}
    found = {obj.id for obj in scene.objects.values() if obj.layer in whole} if whole else set()
    if heads:
        for object_id in scene.objects:
            current, seen = object_id, set()
            while current in scene.objects and current not in seen:
                if current in heads:
                    found.add(object_id)
                    break
                seen.add(current)
                current = scene.objects[current].parent_id
    return found


def drop_frozen_selection(scene) -> None:
    """Nothing frozen stays selected, whatever just happened."""
    if not scene.selected_object_ids and scene.active_object_id is None and scene.component_object_id is None:
        return
    frozen = frozen_object_ids(scene)
    if frozen and (frozen & {scene.active_object_id, scene.component_object_id, *scene.selected_object_ids}):
        scene.set_object_selection(list(scene.selected_object_ids),
                                   scene.active_object_id if scene.active_object_id in scene.selected_object_ids else None)


def refuse_frozen(scene, object_ids) -> None:
    frozen = frozen_object_ids(scene)
    found = next((item for item in object_ids if item in frozen), None)
    if found is not None:
        raise LayerError(f"{scene.objects[found].name} is frozen. {how_to_unfreeze(scene, found)}")


def how_to_unfreeze(scene, object_id: str) -> str:
    own = layer_of(scene, object_id)
    if own.frozen:
        return f"Untick Freeze for the layer {own.name} first"
    return "Right-click it in the Scene Explorer and choose Unfreeze first"


# -- changing them -------------------------------------------------------------


def set_frozen(scene, object_ids, frozen: bool) -> None:
    """Freeze objects, or free them together with the groups and parents that keep them frozen."""
    if type(frozen) is not bool:
        raise LayerError("Freeze must be on or off")
    for object_id in object_ids:
        current, seen = object_id, set()
        scene._object(object_id)
        while current in scene.objects and current not in seen:
            seen.add(current)
            scene.objects[current].frozen = frozen
            if frozen:
                break
            current = scene.objects[current].parent_id


def unfreeze_all(scene) -> int:
    count = len(frozen_object_ids(scene))
    for obj in scene.objects.values():
        obj.frozen = False
    _switch_off(scene, "frozen")
    return count


def show_all(scene) -> None:
    """Show every hidden layer."""
    _switch_off(scene, "hidden")


def _switch_off(scene, switch: str) -> None:
    for key, item in list(scene.layers.items()):
        if getattr(item, switch):
            _keep(scene, replace(item, **{switch: False}))


def _keep(scene, item: Layer) -> None:
    if item == Layer(MAIN, MAIN_NAME):
        scene.layers.pop(MAIN, None)  # so a project without layers is saved exactly as before
    else:
        scene.layers[item.id] = item.checked()


def _free_name(scene, name: str | None) -> str:
    taken = {item.name.casefold() for item in all_layers(scene)}
    if name is not None:
        if not isinstance(name, str) or not name.strip():
            raise LayerError("Type a name for the layer")
        if name.strip().casefold() in taken:
            raise LayerError(f"There is already a layer named {name.strip()}")
        return name.strip()
    number = 1
    while f"layer {number}" in taken:
        number += 1
    return f"Layer {number}"


def make(scene, name: str | None = None, object_ids=(), layer_id: str | None = None) -> Layer:
    """Make a layer, put these objects in it, and use it for new objects."""
    if len(scene.layers) >= MOST:
        raise LayerError(f"A project can have {MOST} layers")
    item = Layer(layer_id or str(uuid.uuid4()), _free_name(scene, name)).checked()
    if item.id == MAIN or item.id in scene.layers:
        raise LayerError("Layer ID already exists")
    scene.layers[item.id] = item
    move(scene, object_ids, item.id)
    scene.active_layer_id = item.id
    return item


def change(scene, layer_id: str, settings: Mapping[str, Any]) -> Layer:
    item = layer(scene, layer_id)
    if not isinstance(settings, Mapping) or not settings or set(settings) - {"name", "hidden", "frozen"}:
        raise LayerError("Unknown setting for a layer")
    settings = dict(settings)
    if "name" in settings:
        if item.id == MAIN:
            raise LayerError("The Main layer keeps its name")
        if not isinstance(settings["name"], str) or settings["name"].strip().casefold() != item.name.casefold():
            settings["name"] = _free_name(scene, settings["name"] or "")
        else:
            settings["name"] = settings["name"].strip()
    _keep(scene, replace(item, **settings).checked())
    if settings.get("hidden"):  # nothing out of sight stays selected, so Delete cannot take it
        from .viewport_render import hidden_object_ids
        hidden = hidden_object_ids(scene)
        left = [other for other in scene.selected_object_ids if other not in hidden]
        if left != scene.selected_object_ids:
            scene.set_object_selection(left, scene.active_object_id if scene.active_object_id in left
                                       else left[-1] if left else None)
    return layer(scene, layer_id)


def delete(scene, layer_id: str) -> int:
    """Take a layer away. What was in it moves to Main."""
    item = layer(scene, layer_id)
    if item.id == MAIN:
        raise LayerError("The Main layer always stays")
    inside = objects_in(scene, item.id)
    for object_id in inside:
        scene.objects[object_id].layer = None
    del scene.layers[item.id]
    if scene.active_layer_id == item.id:
        scene.active_layer_id = None
    return len(inside)


def move(scene, object_ids, layer_id: str) -> int:
    """Put objects into a layer, groups with everything in them."""
    from .groups import with_members
    item = layer(scene, layer_id)
    for object_id in object_ids:
        scene._object(object_id)
    moved = with_members(scene, object_ids)
    refuse_frozen(scene, moved)
    for object_id in moved:
        scene.objects[object_id].layer = None if item.id == MAIN else item.id
    return len(moved)


def activate(scene, layer_id: str) -> None:
    """Choose the layer that new objects go to."""
    item = layer(scene, layer_id)
    scene.active_layer_id = None if item.id == MAIN else item.id


def receive(scene, object_ids, *, always: bool = False) -> None:
    """Put new objects into the active layer. A hidden or frozen one would make them vanish at once."""
    item = layer(scene, scene.active_layer_id)
    if item.hidden or item.frozen:
        if not always:
            raise LayerError(f"New objects go to the layer {item.name}, which is "
                             f"{'hidden' if item.hidden else 'frozen'}. Click another layer in the Layers list first")
        return
    for object_id in object_ids:
        scene.objects[object_id].layer = scene.active_layer_id
