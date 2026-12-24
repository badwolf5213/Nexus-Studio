# SPDX-License-Identifier: GPL-2.0-or-later
"""Move, rotate or scale part of a mesh, fading the effect out around the selection.

Everything here works on world-space points, so Falloff is a real distance even
when the object is scaled. Nothing in this module changes the scene.
"""

from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np

# Above this many point pairs, a very dense selection is thinned before measuring.
_EXACT_PAIRS = 60_000_000


@dataclass(frozen=True)
class SoftSelection:
    falloff: float = 0.25
    pinch: float = 0.0
    bubble: float = 0.0
    edge_distance: int | None = None
    affect_backfacing: bool = True


def component_vertices(scene) -> list[int]:
    """Return the vertices behind the current vertex, edge or polygon selection."""
    obj = scene.objects.get(scene.component_object_id)
    if obj is None:
        return []
    if scene.selection_mode == "vertex":
        found = set(scene.selected_vertex_indices)
    elif scene.selection_mode == "edge":
        found = {index for edge in scene.selected_edges for index in edge}
    elif scene.selection_mode == "face":
        faces = obj.mesh.faces
        found = {index for face in scene.selected_face_indices if 0 <= face < len(faces)
                 for index in faces[face]}
    else:
        return []
    if obj.spline is not None:
        from .splines import with_handles
        found = with_handles(found)
    count = len(obj.mesh.vertices)
    return sorted(index for index in found if 0 <= index < count)


def world_points(matrix, vertices) -> np.ndarray:
    matrix = np.asarray(matrix, dtype=np.float64)
    local = np.asarray(vertices, dtype=np.float64).reshape(-1, 3)
    return local @ matrix[:3, :3].T + matrix[:3, 3]


def farthest_distance(points: np.ndarray, origin) -> float:
    return float(np.sqrt(((points - np.asarray(origin, dtype=np.float64)) ** 2).sum(axis=1).max()))


def falloff_curve(ratio, pinch: float, bubble: float) -> np.ndarray:
    """Weight for a distance of 0 (at the selection) to 1 (at the falloff edge).

    Pinch sharpens the top into a point; Bubble swells the sides.
    """
    u = 1.0 - np.clip(ratio, 0.0, 1.0)
    v = 1.0 - u
    return 3.0 * u * v * v * bubble + 3.0 * u * u * v * (1.0 - pinch) + u * u * u


def _face_edges(faces):
    counts = np.fromiter((len(face) for face in faces), dtype=np.intp, count=len(faces))
    corners = np.fromiter((index for face in faces for index in face), dtype=np.intp, count=int(counts.sum()))
    starts = np.concatenate(([0], np.cumsum(counts)[:-1])) if len(faces) else np.zeros(0, dtype=np.intp)
    following = np.arange(1, len(corners) + 1)
    if len(faces):
        following[starts + counts - 1] = starts
    return corners, corners[following] if len(corners) else corners, starts, counts


def _within_edges(points, faces, selected, steps: int) -> np.ndarray:
    # Imported meshes often split one point into several along a texture seam.
    _unique, place = np.unique(points, axis=0, return_inverse=True)
    place = place.reshape(-1)
    first, second, _starts, _counts = _face_edges(faces)
    first, second = place[first], place[second]
    reached = np.zeros(int(place.max()) + 1, dtype=bool)
    reached[place[selected]] = True
    for _step in range(steps):
        following = reached.copy()
        following[second[reached[first]]] = True
        following[first[reached[second]]] = True
        if (following == reached).all():
            break
        reached = following
    return reached[place]


def _facing(points, faces, selected) -> np.ndarray:
    """Tell which points face the same way as the selection does on average."""
    first, second, starts, counts = _face_edges(faces)
    if not len(faces):
        return np.ones(len(points), dtype=bool)
    normals = np.add.reduceat(np.cross(points[first], points[second]), starts)
    vertex = np.zeros_like(points)
    np.add.at(vertex, first, np.repeat(normals, counts, axis=0))
    average = vertex[selected].sum(axis=0)
    if not np.linalg.norm(average) > 1e-12:
        return np.ones(len(points), dtype=bool)
    return vertex @ average >= 0.0


def _nearest_distance(points, sources, falloff: float) -> np.ndarray:
    if len(points) * len(sources) > _EXACT_PAIRS:
        cells = np.unique(np.floor(sources / (falloff / 40.0)), axis=0, return_index=True)[1]
        sources = sources[cells]
    nearest = np.full(len(points), np.inf)
    block = max(1, 4_000_000 // max(1, len(points)))
    for start in range(0, len(sources), block):
        part = sources[start:start + block]
        squared = ((points[:, None, :] - part[None, :, :]) ** 2).sum(axis=2).min(axis=1)
        np.minimum(nearest, squared, out=nearest)
    return np.sqrt(nearest)


def selection_weights(points: np.ndarray, faces, selected, soft: SoftSelection | None):
    """Return (vertex indices, weights) of everything the selection will move."""
    selected = np.asarray(selected, dtype=np.intp)
    if soft is None or not len(selected):
        return selected, np.ones(len(selected))
    if not (math.isfinite(soft.falloff) and soft.falloff > 0):
        raise ValueError("Falloff must be greater than zero")
    low, high = points[selected].min(axis=0) - soft.falloff, points[selected].max(axis=0) + soft.falloff
    allowed = ((points >= low) & (points <= high)).all(axis=1)
    if soft.edge_distance is not None:
        allowed &= _within_edges(points, faces, selected, soft.edge_distance)
    if not soft.affect_backfacing:
        allowed &= _facing(points, faces, selected)
    allowed[selected] = False
    near = np.flatnonzero(allowed)
    if len(near):
        distance = _nearest_distance(points[near], points[selected], soft.falloff)
        near, distance = near[distance < soft.falloff], distance[distance < soft.falloff]
        weights = falloff_curve(distance / soft.falloff, soft.pinch, soft.bubble)
        near, weights = near[weights != 0.0], weights[weights != 0.0]
    else:
        weights = np.zeros(0)
    return np.concatenate((selected, near)), np.concatenate((np.ones(len(selected)), weights))


def transformed_points(points: np.ndarray, weights: np.ndarray, pivot, axes, tool: str, value) -> np.ndarray:
    """Return moved points. ``value`` is a world move, degrees or factors per axis."""
    weights = weights[:, None]
    if tool == "move":
        return points + weights * np.asarray(value, dtype=np.float64)
    pivot, axes = np.asarray(pivot, dtype=np.float64), np.asarray(axes, dtype=np.float64)
    offset = points - pivot
    if tool == "scale":
        along = offset @ axes.T
        return points + ((np.asarray(value) - 1.0) * weights * along) @ axes
    for axis, degrees in zip(axes, value):
        if degrees:
            angle = np.radians(degrees) * weights
            cosine, sine = np.cos(angle), np.sin(angle)
            offset = (offset * cosine + np.cross(axis, offset) * sine
                      + axis * (offset @ axis)[:, None] * (1.0 - cosine))
    return pivot + offset


def local_points(matrix, points: np.ndarray) -> list[tuple[float, float, float]]:
    matrix = np.asarray(matrix, dtype=np.float64)
    try:
        inverse = np.linalg.inv(matrix[:3, :3])
    except np.linalg.LinAlgError as exc:
        raise ValueError("The object is scaled flat, so its points cannot be moved here") from exc
    local = (points - matrix[:3, 3]) @ inverse.T
    if not np.isfinite(local).all():
        raise ValueError("The move is too large")
    return [tuple(row) for row in local.tolist()]
