# SPDX-License-Identifier: GPL-2.0-or-later
"""Ambient occlusion maps: a picture of how much open air every spot of a model sees.

The model is looked at from many directions. From each one, all of its surfaces are sorted by
distance, so for every spot the nearest thing in front of it is known. A thing that is near makes
the spot dark, one at the end of the reach hardly does. No graphics card is needed.

Nothing here knows about the scene or the window, so it can run in the background.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import math
import os

import numpy as np

from .smoothing import mesh_corner_normals
from .uv_unwrap import Cancelled

SIZES = (512, 1024, 2048)
DIRECTIONS = 256
_GRID = 512  # how finely the model is looked at from every direction
_MOST_TEXELS = 24_000_000
_MOST_TRIANGLES = 1_000_000


class BakeError(ValueError):
    """The picture cannot be made."""


@dataclass(frozen=True)
class AoMap:
    pixels: np.ndarray  # size by size, 0 is black; the top row first
    shared: float  # the part of the used picture where several polygons lie on the same spot
    covered: float  # the part of the picture that is used


def _fill(corners):
    """Every pixel whose middle lies in a triangle: (triangle, column, row). ``corners`` is (n, 3, 2)."""
    x, y = corners[:, :, 0], corners[:, :, 1]
    first = np.ceil(y.min(axis=1) - 0.5).astype(np.int64)
    rows = np.maximum(np.floor(y.max(axis=1) - 0.5).astype(np.int64) - first + 1, 0)
    owner = np.repeat(np.arange(len(corners)), rows)
    row = np.arange(len(owner)) - np.repeat(np.cumsum(rows) - rows, rows) + first[owner]
    middle = row + 0.5
    left, right = np.full(len(owner), np.inf), np.full(len(owner), -np.inf)
    for one, two in ((0, 1), (1, 2), (2, 0)):  # where the row crosses each side
        x1, y1, x2, y2 = x[owner, one], y[owner, one], x[owner, two], y[owner, two]
        rise = y2 - y1
        crossed = (np.minimum(y1, y2) <= middle) & (middle <= np.maximum(y1, y2)) & (rise != 0.0)
        at = x1 + (middle - y1) * (x2 - x1) / np.where(rise != 0.0, rise, 1.0)
        left = np.where(crossed, np.minimum(left, at), left)
        right = np.where(crossed, np.maximum(right, at), right)
    hit = np.isfinite(left)
    owner, row, left, right = owner[hit], row[hit], left[hit], right[hit]
    start = np.ceil(left - 0.5 - 1e-9).astype(np.int64)
    wide = np.maximum(np.floor(right - 0.5 + 1e-9).astype(np.int64) - start + 1, 0)
    column = np.arange(int(wide.sum())) - np.repeat(np.cumsum(wide) - wide, wide) + np.repeat(start, wide)
    return np.repeat(owner, wide), column, np.repeat(row, wide)


def _shares(corners, owner, x, y):
    """How much each corner of its triangle counts at a place, (n, 3)."""
    a, b, c = (corners[owner, index] for index in range(3))
    whole = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    whole = np.where(np.abs(whole) > 1e-12, whole, 1.0)
    one = ((x - a[:, 0]) * (c[:, 1] - a[:, 1]) - (y - a[:, 1]) * (c[:, 0] - a[:, 0])) / whole
    two = ((b[:, 0] - a[:, 0]) * (y - a[:, 1]) - (b[:, 1] - a[:, 1]) * (x - a[:, 0])) / whole
    one, two = np.clip(one, 0.0, 1.0), np.clip(two, 0.0, 1.0)
    over = np.maximum(one + two, 1.0)
    return np.column_stack((1.0 - (one + two) / over, one / over, two / over))


def _directions(count) -> np.ndarray:
    """Evenly spread over a ball."""
    height = 1.0 - 2.0 * (np.arange(count) + 0.5) / count
    turn = np.arange(count) * math.pi * (3.0 - math.sqrt(5.0))
    ring = np.sqrt(1.0 - height ** 2)
    return np.column_stack((ring * np.cos(turn), ring * np.sin(turn), height))


def _along(vectors, way):
    """How far vectors go in a direction. Written out, because "@" is not safe in several threads at once."""
    x, y, z = way.tolist()
    return vectors[..., 0] * x + vectors[..., 1] * y + vectors[..., 2] * z


def _look(way, turn, corners, spots, smooth, flat, reach, size):
    """From one direction: (spots that face it, how much they count, how much of that is hidden)."""
    facing = np.flatnonzero((_along(flat, way) > 0.02) & (_along(smooth, way) > 0.0))
    if not len(facing):
        return facing, None, None
    side = np.cross(way, np.eye(3)[int(np.argmin(np.abs(way)))])
    side /= np.linalg.norm(side)
    up = np.cross(way, side)
    across, along = math.cos(turn) * side + math.sin(turn) * up, math.cos(turn) * up - math.sin(turn) * side
    grid = 2.0 * size / (_GRID - 4)  # the width of a pixel
    across, along = across / grid, along / grid
    seen = np.stack((_along(corners, across), _along(corners, along)), axis=-1) + _GRID * 0.5
    deep = _along(corners, way) + size
    one, two = seen[:, 1] - seen[:, 0], seen[:, 2] - seen[:, 0]
    whole = one[:, 0] * two[:, 1] - one[:, 1] * two[:, 0]
    whole = np.where(np.abs(whole) > 1e-9, whole, np.inf)  # seen from the side: as deep as its first corner
    first, second = deep[:, 1] - deep[:, 0], deep[:, 2] - deep[:, 0]
    right = (first * two[:, 1] - second * one[:, 1]) / whole  # how much deeper one pixel to the right,
    down = (second * one[:, 0] - first * two[:, 0]) / whole  # and one pixel down
    origin = deep[:, 0] - right * (seen[:, 0, 0] - 0.5) - down * (seen[:, 0, 1] - 0.5)
    owner, column, row = _fill(seen)
    inside = (column >= 0) & (column < _GRID) & (row >= 0) & (row < _GRID)
    owner, column, row = owner[inside], column[inside], row[inside]
    depth = origin[owner] + right[owner] * column + down[owner] * row
    depth = np.clip(depth, deep.min(axis=1)[owner], deep.max(axis=1)[owner])
    span = 4.0 * size  # leaves room, so a depth never runs into the next pixel
    order = np.sort(row * _GRID + column + depth / span)
    spot = spots[facing]
    column, row = (np.clip((_along(spot, line) + _GRID * 0.5).astype(np.int64), 0, _GRID - 1) for line in (across, along))
    slope = _along(flat[facing], way)
    lift = grid * (0.75 * np.sqrt(np.maximum(1.0 - slope ** 2, 0.0)) / slope + 0.25)  # a slanted surface must not hide itself
    cell = row * _GRID + column
    here = cell + (_along(spot, way).astype(np.float64) + lift + size) / span
    found = np.searchsorted(order, here)
    ahead = order[np.minimum(found, len(order) - 1)]
    hit = (found < len(order)) & (np.floor(ahead).astype(np.int64) == cell)
    far = np.where(hit, (ahead - here) * span + lift, np.inf)
    weight = _along(smooth[facing], way)
    return facing, weight, weight * np.clip(1.0 - far / reach, 0.0, 1.0)


def _spread(pixels, known, steps, rest=1.0):
    """Grow the used parts into the empty ones, so no light line shows along the seams."""
    pixels, known = pixels.copy(), known.copy()
    for _ in range(steps):
        total, count = np.zeros_like(pixels), np.zeros_like(pixels)
        values = np.where(known, pixels, 0.0)
        for axis in (0, 1):
            for step in (1, -1):
                total += np.roll(values, step, axis)
                count += np.roll(known, step, axis)
        new = ~known & (count > 0)
        if not new.any():
            break
        pixels[new] = total[new] / count[new]
        known |= new
    pixels[~known] = rest
    return pixels


def shared_part(texel, spots, apart, size) -> float:
    """The part of the used picture where several polygons lie on the same spot.

    Two polygons with a side in common may both claim a pixel. Only places far ``apart`` count.
    """
    used = np.bincount(texel, minlength=size * size) > 0
    low, high = np.full(size * size, np.inf), np.full(size * size, -np.inf)
    away = np.zeros(size * size)
    for axis in range(3):
        low.fill(np.inf)
        high.fill(-np.inf)
        np.minimum.at(low, texel, spots[:, axis])
        np.maximum.at(high, texel, spots[:, axis])
        away = np.maximum(away, np.where(used, high - low, 0.0))
    return float((away > apart).sum()) / max(int(used.sum()), 1)


def bake(mesh, uvs, matrix=None, *, size: int = 1024, reach: float = 0.2, directions: int = DIRECTIONS,
         progress=lambda _share, _text: None, cancelled=lambda: False) -> AoMap:
    """The ambient occlusion of a model, laid out by its UV map.

    ``matrix`` puts the model into the world. ``reach`` is how far away something can still darken a
    spot, as a part of the length of the whole model from corner to corner.
    """
    from .live_mesh import _triangulate_face
    from .viewport_render import turned_inside_out

    if type(size) is not int or not 16 <= size <= 4096:
        raise BakeError("The picture must be 16 to 4096 pixels wide")
    if not math.isfinite(reach) or reach <= 0.0:
        raise BakeError("The shadow reach must be above zero")
    if not mesh.faces:
        raise BakeError("This model has no polygons")

    def check():
        if cancelled():
            raise Cancelled()

    progress(0.0, "Reading the model")
    points = np.array(mesh.vertices, dtype=float).reshape(-1, 3)
    matrix = np.eye(4) if matrix is None else np.array(matrix, dtype=float)
    points = points @ matrix[:3, :3].T + matrix[:3, 3]
    way = -1.0 if turned_inside_out(matrix) else 1.0
    normals = mesh_corner_normals(mesh, points) * way
    vertices, places, offset = [], [], 0
    for index, face in enumerate(mesh.faces):
        if index % 2048 == 0:
            check()
        for triangle in ([(0, 1, 2)] if len(face) == 3 else _triangulate_face(mesh, face, index)):
            vertices.append([face[corner] for corner in triangle])
            places.append([offset + corner for corner in triangle])
        offset += len(face)
    vertices, places = np.array(vertices), np.array(places)
    if len(vertices) > _MOST_TRIANGLES:
        raise BakeError("This model has too many polygons for an AO map")
    laid = np.array([spot for face in uvs for spot in face], dtype=float).reshape(-1, 2)
    if len(laid) != len(normals):
        raise BakeError("The UV map does not fit this model")
    spread = laid[places] * size
    spread[:, :, 1] = size - spread[:, :, 1]  # the picture starts at the top
    a, b, c = (spread[:, index] for index in range(3))
    used = 0.5 * np.abs((b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0]))
    if used.sum() > min(8.0 * size * size, _MOST_TEXELS):
        raise BakeError("The texture repeats many times across this model, so it has no room for shadows of its own. "
                        "Click Auto Unwrap first, then AO Map")
    owner, column, row = _fill(spread)
    if not len(owner):
        raise BakeError("The UV map has no size. Click Auto Unwrap first, then AO Map")
    shares = _shares(spread, owner, column + 0.5, row + 0.5)
    texel = (row % size) * size + column % size
    corners = points[vertices]
    middle = (points[np.unique(vertices)].max(axis=0) + points[np.unique(vertices)].min(axis=0)) * 0.5
    corners = corners - middle
    radius = float(np.sqrt((corners ** 2).sum(axis=2).max()))
    if radius <= 1e-9:
        raise BakeError("This model has no size")
    spots = np.einsum("ijk,ij->ik", corners[owner], shares)
    flat = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]) * way
    length = np.linalg.norm(flat, axis=1)
    sound = length > 1e-15
    flat = flat / np.where(sound, length, 1.0)[:, None]
    flat = flat[owner]
    smooth = np.einsum("ijk,ij->ik", normals[places][owner], shares)
    long = np.linalg.norm(smooth, axis=1)
    smooth = np.where((long > 1e-6)[:, None], smooth / np.where(long > 1e-6, long, 1.0)[:, None], flat)
    check()

    whole = float(np.linalg.norm(np.ptp(corners.reshape(-1, 3), axis=0))) * reach
    total, hidden = np.zeros(len(spots)), np.zeros(len(spots))
    ways = _directions(directions)
    # Half of the processor stays free for everything else, and a large picture needs the memory.
    helpers = max(1, min(6 if len(spots) < 1_500_000 else 3, (os.cpu_count() or 2) // 2))
    small = [table.astype(np.float32) for table in (spots, smooth, flat)]  # half the memory to go through
    look = lambda number: _look(ways[number], number * 2.399963, corners, *small, whole, radius * 1.001)
    with ThreadPoolExecutor(helpers) as pool:
        for start in range(0, directions, helpers):
            check()
            progress(0.05 + 0.9 * start / directions, "Looking for shadows")
            for facing, weight, dark in pool.map(look, range(start, min(start + helpers, directions))):
                if weight is not None:
                    total[facing] += weight
                    hidden[facing] += dark
    check()
    progress(0.96, "Finishing the picture")
    light = 1.0 - hidden / np.where(total > 0.0, total, 1.0)
    count = np.bincount(texel, minlength=size * size)
    pixels = np.bincount(texel, light, size * size) / np.maximum(count, 1)
    known = count > 0
    shared = shared_part(texel, spots, 0.01 * radius, size)
    pixels = _spread(pixels.reshape(size, size), known.reshape(size, size), max(4, size // 64))
    progress(1.0, "Done")
    return AoMap(np.clip(np.rint(pixels * 255.0), 0, 255).astype(np.uint8), shared, float(known.mean()))
