# SPDX-License-Identifier: GPL-2.0-or-later
"""Deterministic geometric mirror correspondence for skin painting."""

from __future__ import annotations

import math

from .scene import SceneError

MAX_MIRROR_VERTICES = 500_000


def match_mirrored_vertices(points, *, axis: str = "X", plane: float = 0.0,
                           tolerance: float = 0.001):
    """Return mutual one-to-one mirror matches and unmatched indices.

    Matching is in mesh-local coordinates. Equal vertex counts and nearest
    non-mutual matches are never treated as correspondence evidence.
    """
    if axis not in {"X", "Y", "Z"}:
        raise SceneError("Mirror axis must be X, Y or Z")
    if len(points) > MAX_MIRROR_VERTICES:
        raise SceneError(f"Mirror matching is limited to {MAX_MIRROR_VERTICES:,} vertices")
    if (isinstance(plane, bool) or not isinstance(plane, (int, float)) or not math.isfinite(plane)
            or isinstance(tolerance, bool) or not isinstance(tolerance, (int, float))
            or not math.isfinite(tolerance) or not 0.0 < tolerance <= 1000.0):
        raise SceneError("Mirror plane must be finite and tolerance must be from 0 to 1000 meters")
    if any(not isinstance(point, (tuple, list)) or len(point) != 3
           or any(not isinstance(value, (int, float)) or not math.isfinite(value) for value in point)
           for point in points):
        raise SceneError("Mirror correspondence requires finite 3D mesh vertices")
    component = "XYZ".index(axis)
    cell = float(tolerance)
    buckets: dict[tuple[int, int, int], list[int]] = {}
    for index, point in enumerate(points):
        key = tuple(math.floor(float(point[axis_index]) / cell) for axis_index in range(3))
        buckets.setdefault(key, []).append(index)

    def nearest(point):
        key = tuple(math.floor(float(point[axis_index]) / cell) for axis_index in range(3))
        candidates = []
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    bucket = (key[0] + dx, key[1] + dy, key[2] + dz)
                    for index in buckets.get(bucket, ()):
                        distance = math.dist(points[index], point)
                        if distance <= tolerance:
                            candidates.append((distance, index))
        if not candidates:
            return None
        candidates.sort()
        if len(candidates) > 1 and abs(candidates[1][0] - candidates[0][0]) <= max(1e-12, tolerance * 1e-9):
            return None
        return candidates[0][1]

    directed = {}
    on_plane = set()
    for index, point in enumerate(points):
        delta = float(point[component]) - float(plane)
        if abs(delta) <= tolerance:
            on_plane.add(index)
            continue
        reflected = list(point)
        reflected[component] = 2.0 * float(plane) - float(point[component])
        candidate = nearest(reflected)
        if candidate is not None and candidate != index and candidate not in on_plane:
            directed[index] = candidate
    pairs = []
    paired = set()
    for first, second in sorted(directed.items()):
        if directed.get(second) == first and first not in paired and second not in paired:
            pairs.append((first, second) if points[first][component] > plane else (second, first))
            paired.update((first, second))
    pairs.sort()
    unmatched = tuple(index for index in range(len(points)) if index not in paired and index not in on_plane)
    return tuple(pairs), unmatched, tuple(sorted(on_plane))
