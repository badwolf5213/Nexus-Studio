# SPDX-License-Identifier: GPL-2.0-or-later
"""Seams, new UV maps, joined pieces and AO maps as changes to the scene, for undo and for Nyx."""

from __future__ import annotations

from dataclasses import replace

from .creases import carried
from .uv_unwrap import carried_seams, stitch

MAP_NAME = "UVMap"
_KEEP = frozenset({"set_uv_seams", "open_modifier", "change_stack", "stitch_uv_edge"})  # these bring the right seams themselves
_BAKED = _KEEP | {"convert_to_editable_poly", "collapse_modifiers"}  # and these bring the right creases

_BY_HAND = frozenset({"transform_uv_map", "transform_uv_faces", "set_uv_corner", "pack_uv_islands", "set_active_uv_map",
                      "create_planar_uv_map"})


def refusal(obj) -> str | None:
    """Why an object cannot be unwrapped, or ``None``."""
    if obj.group is not None:
        return f"{obj.name} is a group. Open the group and select an object in it"
    if obj.spline is not None:
        return f"{obj.name} is made from a line. Right-click it and choose Convert to Editable Poly first"
    if not obj.mesh.faces:
        return f"{obj.name} has no polygons"
    return None


def _model(scene, object_id: str):
    from .scene import SceneError
    obj = scene._object(object_id)
    wrong = refusal(obj)
    if wrong:
        raise SceneError(wrong)
    return obj


def _edges(mesh, edges) -> set:
    from .scene import SceneError
    try:
        found = {(min(one, two), max(one, two)) for one, two in edges}
    except (TypeError, ValueError) as exc:
        raise SceneError("Seams must be edges: pairs of points") from exc
    if not found or not found <= mesh.edges:
        raise SceneError("Select one or more edges of the model first")
    return found


def set_seams(scene, object_id: str, how: str, edges=()) -> int:
    """``add`` or ``remove`` edges, or ``clear`` all seams. Returns how many seams there are now."""
    from .scene import SceneError
    obj = _model(scene, object_id)
    if how == "clear":
        seams = set()
    elif how in ("add", "remove"):
        chosen, seams = _edges(obj.mesh, edges), set(obj.mesh.seams) & obj.mesh.edges
        seams = seams | chosen if how == "add" else seams - chosen
    else:
        raise SceneError("Seams can be added, removed or cleared")
    obj.mesh = replace(obj.mesh, seams=sorted(seams))
    return len(seams)


def set_layout(scene, object_id: str, map_name: str, uv_faces) -> None:
    """Give a UV map new corners for every polygon. The map is made if it does not exist yet."""
    from .scene import SceneError, _vector
    obj = _model(scene, object_id)
    if not isinstance(map_name, str) or not map_name.strip() or len(map_name) > 256:
        raise SceneError("UV map name must contain 1-256 characters")
    if not isinstance(uv_faces, (list, tuple)) or list(map(len, uv_faces)) != list(map(len, obj.mesh.faces)):
        raise SceneError("The UV map does not fit this model")
    made = [[_vector(spot, 2, "UV coordinate") for spot in face] for face in uv_faces]
    mesh = replace(obj.mesh, uv_maps={**obj.mesh.uv_maps, map_name: made}, active_uv_map=map_name)
    mesh.validate()
    obj.mesh, obj.uvw_map = mesh, None


def move_uvs(scene, object_id: str, map_name: str, corners, coordinates) -> int:
    """Move some corners of a UV map, counted through all polygons. Returns how many."""
    from .scene import SceneError, _vector
    obj = _model(scene, object_id)
    uvs = obj.mesh.uv_maps.get(map_name)
    if uvs is None:
        raise SceneError(f"Unknown UV map: {map_name}")
    if not isinstance(corners, (list, tuple)) or not isinstance(coordinates, (list, tuple)) or len(corners) != len(coordinates):
        raise SceneError("Every UV corner needs one new place")
    total = sum(map(len, uvs))
    if any(type(corner) is not int or not 0 <= corner < total for corner in corners) or len(set(corners)) != len(corners):
        raise SceneError("Those UV corners are not part of this model")
    flat = [spot for face in uvs for spot in face]
    for corner, spot in zip(corners, coordinates):
        flat[corner] = _vector(spot, 2, "UV coordinate")
    made, at = [], 0
    for face in uvs:
        made.append(flat[at:at + len(face)])
        at += len(face)
    if corners:
        set_layout(scene, object_id, map_name, made)
    return len(corners)


def stitch_edge(scene, object_id: str, map_name: str, edge) -> int:
    """Join two pieces of a UV map along an edge. Returns how many edges were joined."""
    from .scene import SceneError
    obj = _model(scene, object_id)
    if map_name not in obj.mesh.uv_maps:
        raise SceneError(f"Unknown UV map: {map_name}")
    edge = next(iter(_edges(obj.mesh, [edge])))
    made, joined = stitch(obj.mesh, obj.mesh.uv_maps[map_name], edge)
    set_layout(scene, object_id, map_name, made)
    # The next unwrap would cut them apart again.
    gone = set(joined) | {edge}
    obj.mesh.seams = [seam for seam in obj.mesh.seams if seam not in gone]
    return len(joined)


def set_ao_map(scene, object_id: str, asset_id: str | None) -> None:
    from .scene import SceneError
    obj = scene._object(object_id)
    if asset_id is not None and (not isinstance(asset_id, str) or not asset_id.strip()):
        raise SceneError("The AO map must be a picture of this project")
    obj.ao_map = asset_id


def forget_frame(scene, operation_id: str, parameters) -> None:
    """UVs moved by hand no longer follow the frame of UVW Map; dragging it would undo that work."""
    if operation_id in _BY_HAND:
        obj = scene.objects.get(parameters.get("object_id"))
        if obj is not None:
            obj.uvw_map = None


# -- while the model is edited ----------------------------------------------------

def _active_uvs(mesh):
    return mesh.uv_maps.get(mesh.active_uv_map or next(iter(mesh.uv_maps), None))


def before_edit(scene) -> dict:
    """What is needed to find the seams and creases again after an edit, and to know whether an AO map still fits."""
    return {obj.id: (list(obj.mesh.vertices), list(obj.mesh.faces), list(obj.mesh.seams), obj.below, obj.ao_map,
                     _active_uvs(obj.mesh), list(obj.mesh.creases))
            for obj in scene.objects.values() if obj.mesh.seams or obj.mesh.creases or obj.ao_map}


def after_edit(scene, operation_id: str, earlier: dict, preserved: bool = False) -> None:
    """``preserved``: Preserve UVs kept every picture in place, so an AO map still fits."""
    for object_id, (points, faces, seams, below, ao_map, uvs, creases) in earlier.items():
        obj = scene.objects.get(object_id)
        if obj is None:
            continue
        mesh = obj.mesh
        if ao_map and obj.ao_map == ao_map and obj.below == below and operation_id != "set_ao_map" \
                and not preserved and _active_uvs(mesh) != uvs:
            obj.ao_map = None  # its shadows would land in the wrong places
        if creases and operation_id not in _BAKED and not (below == obj.below and mesh.faces == faces):
            found = carried(points, faces, creases, mesh)
            if found != mesh.creases:
                mesh = obj.mesh = replace(mesh, creases=found)
        if operation_id in _KEEP or below == obj.below and mesh.faces == faces and mesh.seams == seams:
            continue
        found = carried_seams(points, faces, seams, mesh)
        if found != mesh.seams:
            obj.mesh = replace(mesh, seams=found)
