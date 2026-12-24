# SPDX-License-Identifier: GPL-2.0-or-later
"""Smoothing groups, worked the way 3ds Max does.

Every polygon carries 32 on/off groups in one number. Two polygons that meet are
shaded as one rounded surface when they share a group, and with a hard edge
between them when they do not. A polygon in no group is always flat.

Corners at the same spot count as meeting even when the mesh keeps separate
vertices there, because many file formats split vertices along texture seams.
"""

from __future__ import annotations

from itertools import chain

import numpy as np

ALL_GROUPS = 0xFFFFFFFF
DEFAULT_ANGLE = 45.0
_SAME_NORMAL = 0.9995  # about 1.8 degrees; file formats round their normals


class FaceLayout:
    """Which vertices belong to which face, as flat arrays."""

    def __init__(self, faces):
        self.counts = np.fromiter(map(len, faces), np.intp, len(faces))
        self.corners = np.fromiter(chain.from_iterable(faces), np.intp, int(self.counts.sum()))
        self.starts = np.cumsum(self.counts) - self.counts


def _welded(points) -> np.ndarray:
    """Give vertices at the same spot the same number."""
    points = np.asarray(points, dtype=np.float64)
    if not len(points):
        return np.zeros(0, dtype=np.intp)
    size = float(np.max(np.ptp(points, axis=0)))
    step = max(size * 1e-6, 1e-9)
    cells = np.rint((points - points.min(axis=0)) / step).astype(np.int64)
    # Each axis has at most a million steps, so 21 bits hold it exactly.
    keys = cells[:, 0] | (cells[:, 1] << 21) | (cells[:, 2] << 42)
    return np.unique(keys, return_inverse=True)[1].reshape(-1)


def _following(layout) -> np.ndarray:
    """Position of the next corner in the same face, for every corner."""
    following = np.arange(1, len(layout.corners) + 1)
    following[layout.starts + layout.counts - 1] = layout.starts
    return following


def face_normals(points, layout) -> np.ndarray:
    points = np.asarray(points, dtype=np.float64)
    if not len(layout.counts):
        return np.zeros((0, 3))
    p = points[layout.corners]
    q = p[_following(layout)]
    parts = np.column_stack(((p[:, 1] - q[:, 1]) * (p[:, 2] + q[:, 2]),
                             (p[:, 2] - q[:, 2]) * (p[:, 0] + q[:, 0]),
                             (p[:, 0] - q[:, 0]) * (p[:, 1] + q[:, 1])))
    return _unit(np.add.reduceat(parts, layout.starts, axis=0))[0]


def _unit(vectors):
    lengths = np.sqrt(np.einsum("ij,ij->i", vectors, vectors))
    bad = ~(np.isfinite(lengths) & (lengths > 1e-15))
    result = vectors / np.where(bad, 1.0, lengths)[:, None]
    result[bad] = (0.0, 0.0, 1.0)
    return result, bad


def _corner_angles(points, layout) -> np.ndarray:
    following = _following(layout)
    previous = np.empty_like(following)
    previous[following] = np.arange(len(following))
    here = points[layout.corners]
    one, flat_one = _unit(here[following] - here)
    two, flat_two = _unit(here[previous] - here)
    angles = np.arccos(np.clip(np.einsum("ij,ij->i", one, two), -1.0, 1.0))
    angles[flat_one | flat_two] = 0.0
    return angles


def _group_sums(spots, masks, weighted):
    """For each corner, add up the corners at its spot that share a group with it."""
    order = np.lexsort((masks, spots))
    s, m = spots[order], masks[order]
    first = np.concatenate(([True], (s[1:] != s[:-1]) | (m[1:] != m[:-1])))
    begins = np.flatnonzero(first)
    base = np.add.reduceat(weighted[order], begins, axis=0)
    s, m = s[begins], m[begins]
    total = base.copy()
    gap = 1
    near = np.arange(len(s))
    while True:  # each round compares sets one step further apart at the same spot
        near = near[near + gap < len(s)]
        near = near[s[near + gap] == s[near]]
        if not len(near):
            break
        shared = near[(m[near] & m[near + gap]) != 0]
        total[shared] += base[shared + gap]
        total[shared + gap] += base[shared]
        gap += 1
    result = np.empty_like(weighted)
    result[order] = total[np.cumsum(first) - 1]
    return result


def corner_normals(points, layout, normals, masks) -> np.ndarray:
    """Shading direction for every face corner. ``normals`` are the unit face normals."""
    points = np.asarray(points, dtype=np.float64)
    owner = np.repeat(np.arange(len(layout.counts)), layout.counts)
    result = normals[owner]
    masks = np.asarray(masks, dtype=np.int64)[owner]
    chosen = np.flatnonzero(masks)
    if not len(chosen):
        return result
    flat = result[chosen]
    weights = _corner_angles(points, layout)[chosen]
    weighted = np.column_stack((flat * weights[:, None], weights))
    vertices = layout.corners[chosen]

    def attempt(spots, rows):
        sums = _group_sums(spots, masks[chosen][rows], weighted[rows])
        smooth, bad = _unit(sums[:, :3])
        # Two sheets back to back cancel out; what is left points nowhere useful.
        weak = np.einsum("ij,ij->i", sums[:, :3], sums[:, :3]) < (0.2 * sums[:, 3]) ** 2
        good = ~bad & ~weak & (np.einsum("ij,ij->i", smooth, flat[rows]) > 0.05)
        return smooth, good

    smooth, good = attempt(_welded(points)[vertices], np.arange(len(chosen)))
    result[chosen[good]] = smooth[good]
    left = np.flatnonzero(~good)
    if len(left):  # use only faces that truly share the vertex; otherwise stay flat
        close = np.flatnonzero(np.isin(vertices, vertices[left]))
        smooth, good = attempt(vertices[close], close)
        use = good & np.isin(close, left)
        result[chosen[close[use]]] = smooth[use]
    return result


def mesh_corner_normals(mesh, points=None) -> np.ndarray:
    """Corner normals of a mesh in face order; pass ``points`` to use moved vertices."""
    layout = FaceLayout(mesh.faces)
    points = np.asarray(mesh.vertices if points is None else points, dtype=np.float64).reshape(-1, 3)
    return corner_normals(points, layout, face_normals(points, layout),
                          mesh.face_smoothing or [0] * len(mesh.faces))


def _edge_pairs(layout, spots):
    """Corners whose edges are the same edge of two different faces: (first corner, second corner)."""
    following = _following(layout)
    here, there = spots[layout.corners], spots[layout.corners[following]]
    keys = np.minimum(here, there) * (int(spots.max(initial=0)) + 1) + np.maximum(here, there)
    order = np.argsort(keys, kind="stable")
    same = np.flatnonzero(keys[order][1:] == keys[order][:-1])
    return order[same], order[same + 1], here, following


def _color(layout, spots, first_faces, second_faces, only=None, existing=None) -> list[int]:
    """Turn "these faces blend" pairs into groups that never leak into a neighbor."""
    count = len(layout.counts)
    parent = list(range(count))

    def root(item):
        while parent[item] != item:
            parent[item] = parent[parent[item]]
            item = parent[item]
        return item

    for one, two in zip(first_faces.tolist(), second_faces.tolist()):
        one, two = root(one), root(two)
        if one != two:
            parent[max(one, two)] = min(one, two)
    roots = np.fromiter(map(root, range(count)), np.intp, count)
    sizes = np.bincount(roots, minlength=count)
    masks = np.zeros(count, dtype=np.int64)
    changing = np.ones(count, dtype=bool)
    if only is not None:
        changing[:] = False
        changing[list(only)] = True
        if existing:
            masks[:] = existing
        masks[changing] = 0
    patches = changing & (sizes[roots] > 1)

    owner = np.repeat(np.arange(count), layout.counts)
    touching = spots[layout.corners]
    taken: dict[int, int] = {}      # groups used by polygons that stay as they are
    neighbors: dict[int, set] = {}
    fixed = np.flatnonzero((~changing & (masks != 0))[owner])
    at_spot: dict[int, int] = {}
    for spot, mask in zip(touching[fixed].tolist(), masks[owner[fixed]].tolist()):
        at_spot[spot] = at_spot.get(spot, 0) | mask
    moving = np.flatnonzero(patches[owner])
    pairs = np.unique(np.column_stack((touching[moving], roots[owner[moving]])), axis=0)
    if at_spot:
        for spot, patch in pairs.tolist():
            taken[patch] = taken.get(patch, 0) | at_spot.get(spot, 0)
    if len(pairs):
        repeated = pairs[1:, 0] == pairs[:-1, 0]
        crowded = pairs[np.concatenate(([False], repeated)) | np.concatenate((repeated, [False]))]
        meeting: dict[int, list] = {}
        for spot, patch in crowded.tolist():
            meeting.setdefault(spot, []).append(patch)
        for patches_here in meeting.values():
            for patch in patches_here:
                neighbors.setdefault(patch, set()).update(patches_here)
    chosen: dict[int, int] = {}
    for patch in np.unique(roots[patches]).tolist():
        used = taken.get(patch, 0)
        for neighbor in neighbors.get(patch, ()):
            used |= chosen.get(neighbor, 0)
        free = ~used & ALL_GROUPS
        chosen[patch] = (free & -free) if free else 1 << 31
    rows = np.flatnonzero(patches)
    masks[rows] = [chosen[patch] for patch in roots[rows].tolist()]
    return masks.tolist()


def auto_groups(points, faces, angle: float = DEFAULT_ANGLE, only=None, existing=None) -> list[int]:
    """Blend polygons that meet at ``angle`` degrees or less and keep sharper corners hard.

    With ``only``, just those polygons change; they keep clear of their neighbors' groups.
    """
    if not len(faces):
        return []
    layout = FaceLayout(faces)
    points = np.asarray(points, dtype=np.float64).reshape(-1, 3)
    spots = _welded(points)
    normals = face_normals(points, layout)
    owner = np.repeat(np.arange(len(faces)), layout.counts)
    first, second, _here, _following_corner = _edge_pairs(layout, spots)
    one, two = owner[first], owner[second]
    blend = (np.einsum("ij,ij->i", normals[one], normals[two])
             >= np.cos(np.radians(min(180.0, angle + 0.01)))) & (one != two)
    if only is not None:
        chosen = np.zeros(len(faces), dtype=bool)
        chosen[list(only)] = True
        blend &= chosen[one] & chosen[two]
    return _color(layout, spots, one[blend], two[blend], only, existing)


def groups_from_normals(points, faces, normals) -> list[int]:
    """Find the groups that give back the per-corner normals stored in a file."""
    if not len(faces):
        return []
    layout = FaceLayout(faces)
    spots = _welded(np.asarray(points, dtype=np.float64).reshape(-1, 3))
    normals = _unit(np.asarray(normals, dtype=np.float64).reshape(-1, 3))[0]
    owner = np.repeat(np.arange(len(faces)), layout.counts)
    first, second, here, following = _edge_pairs(layout, spots)
    turned = here[first] != here[second]  # neighbors normally run along the edge in opposite directions
    second_start = np.where(turned, following[second], second)
    second_end = np.where(turned, second, following[second])

    def same(one, two):
        return np.einsum("ij,ij->i", normals[one], normals[two]) >= _SAME_NORMAL

    blend = same(first, second_start) & same(following[first], second_end) & (owner[first] != owner[second])
    return _color(layout, spots, owner[first][blend], owner[second][blend])


def groups_from_edges(points, faces, smooth_faces, hard_edges=(), angle: float = 180.0) -> list[int]:
    """Groups for programs that store smooth polygons and hard edges (pairs of vertex numbers)."""
    if not len(faces):
        return []
    layout = FaceLayout(faces)
    corners = layout.corners
    count = int(corners.max()) + 1
    first, second, _here, following = _edge_pairs(layout, np.arange(max(count, len(points))))
    owner = np.repeat(np.arange(len(faces)), layout.counts)
    smooth = np.asarray(smooth_faces, dtype=bool)
    one, two = owner[first], owner[second]
    blend = smooth[one] & smooth[two] & (one != two)
    hard = np.asarray(list(hard_edges), dtype=np.int64).reshape(-1, 2)
    if len(hard):
        low = np.minimum(corners[first], corners[following[first]])
        high = np.maximum(corners[first], corners[following[first]])
        blend &= ~np.isin(low * count + high, hard.min(axis=1) * count + hard.max(axis=1))
    points = np.asarray(points, dtype=np.float64).reshape(-1, 3)
    if angle < 180.0:
        normals = face_normals(points, layout)
        blend &= np.einsum("ij,ij->i", normals[one], normals[two]) >= np.cos(np.radians(angle + 0.01))
    # Neighbors are judged by place, so parts that only touch keep their own shading.
    return _color(layout, _welded(points), one[blend], two[blend])


def free_group(mesh, face_indices) -> int:
    """A group that no polygon touching these ones uses, so only they blend together."""
    chosen = set(face_indices)
    layout = FaceLayout(mesh.faces)
    spots = _welded(np.asarray(mesh.vertices, dtype=np.float64).reshape(-1, 3))[layout.corners]
    inside = np.zeros(len(mesh.faces), dtype=bool)
    inside[list(chosen)] = True
    owner = np.repeat(np.arange(len(mesh.faces)), layout.counts)
    near = np.unique(owner[np.isin(spots, spots[inside[owner]]) & ~inside[owner]]).tolist()
    used = 0
    for index in near:
        used |= mesh.face_smoothing[index] if mesh.face_smoothing else 0
    free = ~used & ALL_GROUPS
    return (free & -free) if free else 1 << 31
