# SPDX-License-Identifier: GPL-2.0-or-later
"""Crease: edges that stay sharp, or partly sharp, when Subdivision rounds a model.

A mesh keeps them as (point, point, weight), with a weight above 0 and up to 1. Edits renumber points,
so after each one the creases are found again by their place, as with the seams of the UV map.
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np

from .uv_unwrap import carried_edges


def real_creases(mesh) -> dict:
    """{edge: weight} for the creases that lie on an edge of the model."""
    if not mesh.creases:
        return {}
    edges = mesh.edges
    return {(one, two): weight for one, two, weight in mesh.creases if (one, two) in edges}


def as_list(weights) -> list:
    return [(*edge, weight) for edge, weight in sorted(weights.items())]


def carried(points, faces, creases, mesh) -> list:
    """The creases of a model after its polygons changed."""
    if faces == mesh.faces and len(points) == len(mesh.vertices):
        return list(creases)
    weights = {(one, two): weight for one, two, weight in creases}
    return as_list({edge: weights[old] for edge, old in carried_edges(points, faces, list(weights), mesh).items()})


def follow(before, result, kind: str, params) -> None:
    """Give the result of a modifier the creases of the mesh it worked on.

    ``before`` is (points, faces, creases). Subdivision and Edit Poly bring their own.
    """
    points, faces, creases = before
    if not creases or kind in ("subdivision", "edit_poly"):
        return
    if kind == "shell":  # an outer and an inner side, one after the other
        count = len(points)
        result.creases = as_list({(one + extra, two + extra): weight for one, two, weight in creases for extra in (0, count)})
        return
    found = carried(points, faces, creases, result)
    if kind in ("mirror", "symmetry"):
        points = np.array(points, dtype=float).reshape(-1, 3)
        if kind == "mirror":
            other = points.copy()
            other[:, "XYZ".index(params["axis"])] *= -1.0
        else:
            from .symmetry import _reflected, heights
            other = _reflected(points, heights(points, params), params)
        weights = {(one, two): weight for one, two, weight in found}
        for one, two, weight in carried(other.tolist(), None, creases, result):
            weights[one, two] = max(weight, weights.get((one, two), 0.0))
        found = as_list(weights)
    result.creases = found


# -- in the scene ----------------------------------------------------------

def set_creases(scene, object_id: str, edges, weight) -> int:
    """Crease some edges. A weight of 0 takes the crease away. Returns how many creased edges there are now."""
    from .scene import SceneError, _number
    from .uv_layouts import refusal
    obj = scene._object(object_id)
    wrong = refusal(obj)
    if wrong:
        raise SceneError(wrong)
    weight = _number(weight, "Crease")
    if not 0.0 <= weight <= 1.0:
        raise SceneError("Crease goes from 0 to 1")
    try:
        chosen = {(min(one, two), max(one, two)) for one, two in edges}
    except (TypeError, ValueError) as exc:
        raise SceneError("Creases must be edges: pairs of points") from exc
    if not chosen or not chosen <= obj.mesh.edges:
        raise SceneError("Select one or more edges of the model first")
    weights = real_creases(obj.mesh)
    for edge in chosen:
        weights.pop(edge, None)
        if weight:
            weights[edge] = weight
    obj.mesh = replace(obj.mesh, creases=as_list(weights))
    return len(weights)


def select_creased(scene, object_id: str) -> list:
    found = sorted(real_creases(scene._object(object_id).mesh))
    scene.set_component_selection(object_id, "edge", found)
    return found
