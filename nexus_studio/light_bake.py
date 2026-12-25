# SPDX-License-Identifier: GPL-2.0-or-later
"""Paint Light: a picture of a model's own look with the light of the lamps on it.

The colors and pictures the model wears are read spot by spot through its UV map, and every spot is
made brighter by the lamps that reach it. For the shadows, the scene is looked at from each lamp.
No graphics card is needed, and nothing here knows about the window, so it can run in the background.
"""

from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np

from .ao_bake import BakeError, _fill, _shares, _spread, shared_part
from .gpu_viewport import _Topology, _surface_triangles
from .lights import strength
from .smoothing import mesh_corner_normals
from .soft_selection import world_points
from .uv_unwrap import Cancelled

SIZES = (512, 1024, 2048)
_GRID = 1024  # how finely the scene is looked at from a lamp
_SOFT = 2  # how many neighbors to each side soften the edge of a shadow
_MOST_TEXELS = 24_000_000
_MOST_TRIANGLES = 1_000_000
_FRAGMENTS = 4_000_000  # work on this many at once
# (right, up, forward) of the six ways to look from an Omni
_CUBE = [np.array(rows, dtype=float) for rows in (
    ((0, 1, 0), (0, 0, 1), (1, 0, 0)), ((0, -1, 0), (0, 0, 1), (-1, 0, 0)), ((-1, 0, 0), (0, 0, 1), (0, 1, 0)),
    ((1, 0, 0), (0, 0, 1), (0, -1, 0)), ((1, 0, 0), (0, 1, 0), (0, 0, 1)), ((1, 0, 0), (0, -1, 0), (0, 0, -1)))]


@dataclass(frozen=True)
class Surface:
    corners: np.ndarray  # triangles in the world, (n, 3, 3)
    faces: np.ndarray  # the polygon of each triangle
    places: np.ndarray  # its corners, counted through all polygons
    flat: np.ndarray  # which way each triangle faces
    smooth: np.ndarray | None  # the same for shading, at each corner


@dataclass(frozen=True)
class Look:
    """A color, and the picture on it as red, green, blue and alpha from 0 to 255."""

    color: tuple
    image: np.ndarray | None = None


@dataclass(frozen=True)
class LightPicture:
    pixels: np.ndarray  # size by size by 4, the top row first
    shared: float
    lit: bool  # whether any lamp reaches the model


def surface(mesh, matrix, *, shading: bool = False) -> Surface:
    from .viewport_render import turned_inside_out
    points = world_points(matrix, mesh.vertices)
    layout = _Topology(mesh.faces)
    corners, owner, normals = _surface_triangles(layout, points)
    way = -1.0 if turned_inside_out(matrix) else 1.0
    return Surface(points[layout.corners[corners]], owner, corners, normals[owner] * way,
                   mesh_corner_normals(mesh, points)[corners] * way if shading else None)


def flat_uvs(mesh) -> np.ndarray:
    """The active UV map as one row per corner."""
    uvs = mesh.uv_maps.get(mesh.active_uv_map or next(iter(mesh.uv_maps), None), [])
    made = np.array([spot for face in uvs for spot in face], dtype=float).reshape(-1, 2)
    return made if len(made) == sum(map(len, mesh.faces)) else np.zeros((0, 2))


@dataclass(frozen=True)
class _Laid:
    owner: np.ndarray
    shares: np.ndarray
    texel: np.ndarray


def _lay(uvs, places, size) -> _Laid:
    spread = uvs[places] * size
    spread[:, :, 1] = size - spread[:, :, 1]  # the picture starts at the top
    a, b, c = (spread[:, index] for index in range(3))
    used = 0.5 * np.abs((b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0]))
    if used.sum() > min(8.0 * size * size, _MOST_TEXELS):
        raise BakeError("The pictures repeat many times across this model, so there is no room to paint light")
    owner, column, row = _fill(spread)
    if not len(owner):
        raise BakeError("The UV map has no size. Click Auto Unwrap first, then Paint Light")
    return _Laid(owner, _shares(spread, owner, column + 0.5, row + 0.5), (row % size) * size + column % size)


def _spots(laid, table):
    return np.einsum("ijk,ij->ik", table[laid.owner], laid.shares)


def has_room(mesh, matrix) -> bool:
    """Whether every part of a model has its own place in the picture, so it can have its own light."""
    uvs = flat_uvs(mesh)
    if not len(uvs) or uvs.min() < -0.001 or uvs.max() > 1.001:
        return False
    found = surface(mesh, matrix)
    try:
        laid = _lay(uvs, found.places, 256)
    except BakeError:
        return False
    spots = _spots(laid, found.corners)
    radius = 0.5 * float(np.linalg.norm(np.ptp(found.corners.reshape(-1, 3), axis=0)))
    return shared_part(laid.texel, spots, 0.02 * radius, 256) < 0.02


def _cut(triangles, normal, offset):
    """The part of triangles where ``normal`` · point + offset is not below zero."""
    away = triangles @ normal + offset
    inside = away >= 0.0
    count = inside.sum(axis=1)
    made = [triangles[count == 3]]
    for wanted in (1, 2):
        rows = np.flatnonzero(count == wanted)
        if not len(rows):
            continue
        odd = np.argmax(inside[rows] if wanted == 1 else ~inside[rows], axis=1)  # the corner alone on its side
        order = (odd[:, None] + np.arange(3)) % 3
        corner, far = triangles[rows[:, None], order], away[rows[:, None], order]
        share = far[:, :1] / (far[:, :1] - far[:, 1:])
        crossing = corner[:, :1] + share[:, :, None] * (corner[:, 1:] - corner[:, :1])
        if wanted == 1:
            made.append(np.stack((corner[:, 0], crossing[:, 0], crossing[:, 1]), axis=1))
        else:
            made.append(np.stack((crossing[:, 0], corner[:, 1], corner[:, 2]), axis=1))
            made.append(np.stack((crossing[:, 0], corner[:, 2], crossing[:, 1]), axis=1))
    return np.concatenate(made)


def _nearest(seen, slope, near, perspective, check):
    """What is closest at every pixel, as 1 / distance or minus the distance. Larger is closer."""
    result = np.full(_GRID * _GRID, -np.inf)
    planes = [((0, 0, 1), -near)]
    for axis in (0, 1):
        for side in (1.0, -1.0):
            normal = [0.0, 0.0, slope if perspective else 0.0]
            normal[axis] = side
            planes.append((normal, 0.0 if perspective else slope))
    for normal, offset in planes:
        seen = _cut(seen, np.array(normal, dtype=float), offset)
    if not len(seen):
        return result
    deep = seen[:, :, 2]
    flat = seen[:, :, :2] / (deep[:, :, None] * slope if perspective else slope)
    flat = (flat * 0.5 + 0.5) * _GRID
    value = 1.0 / deep if perspective else -deep
    one, two = flat[:, 1] - flat[:, 0], flat[:, 2] - flat[:, 0]
    whole = one[:, 0] * two[:, 1] - one[:, 1] * two[:, 0]
    keep = np.abs(whole) > 1e-9  # seen from the side it covers nothing
    flat, value, one, two, whole = flat[keep], value[keep], one[keep], two[keep], whole[keep]
    if not len(flat):
        return result
    first, second = value[:, 1] - value[:, 0], value[:, 2] - value[:, 0]
    right, down = (first * two[:, 1] - second * one[:, 1]) / whole, (second * one[:, 0] - first * two[:, 0]) / whole
    origin = value[:, 0] - right * (flat[:, 0, 0] - 0.5) - down * (flat[:, 0, 1] - 0.5)
    low, high = value.min(axis=1), value.max(axis=1)
    part = np.cumsum(np.abs(whole) * 0.5 + np.ptp(flat[:, :, 1], axis=1)) // _FRAGMENTS
    for rows in np.split(np.arange(len(flat)), np.flatnonzero(np.diff(part)) + 1):
        check()
        owner, column, row = _fill(flat[rows])
        inside = (column >= 0) & (column < _GRID) & (row >= 0) & (row < _GRID)
        owner, column, row = rows[owner[inside]], column[inside], row[inside]
        found = np.clip(origin[owner] + right[owner] * column + down[owner] * row, low[owner], high[owner])
        np.maximum.at(result, row * _GRID + column, found)
    return result


def _open(lamp, view, slope, spots, flat, covers, check):
    """The part of a lamp that each spot sees, from 0 to 1, for the spots in front of one view."""
    place, perspective = np.array(lamp.place), lamp.kind != "direct"
    here = (spots - place) @ view.T
    reach = float(np.sqrt((here ** 2).sum(axis=1).max()))
    near = max(1e-4 * reach, 1e-6)
    result = _nearest((covers - place) @ view.T, slope, near, perspective, check)
    facing = flat @ view.T
    plane = (facing * here).sum(axis=1)  # where the surface around the spot lies
    deep = np.maximum(here[:, 2], near)
    across = here[:, :2] / (deep[:, None] * slope if perspective else slope)
    pixel = np.floor((across * 0.5 + 0.5) * _GRID).astype(np.int64)
    free = np.zeros(len(spots))
    for down in range(-_SOFT, _SOFT + 1):
        check()
        for right in range(-_SOFT, _SOFT + 1):
            column = np.clip(pixel[:, 0] + right, 0, _GRID - 1)
            row = np.clip(pixel[:, 1] + down, 0, _GRID - 1)
            x, y = (((spot + 0.5) / _GRID * 2.0 - 1.0) * slope for spot in (column, row))
            # The same surface at that pixel, so a slanted one never shades itself.
            with np.errstate(all="ignore"):
                if perspective:
                    own = plane / (facing[:, 0] * x + facing[:, 1] * y + facing[:, 2])
                else:
                    own = (plane - facing[:, 0] * x - facing[:, 1] * y) / facing[:, 2]
            own = np.where(np.isfinite(own) & (own > 0.25 * deep) & (own < 4.0 * deep), own, deep)
            own = own * (1.0 - 2e-3) - 1e-4 * reach
            limit = 1.0 / np.maximum(own, 1e-9) if perspective else -own
            free += result[row * _GRID + column] <= limit
    return free / (2 * _SOFT + 1) ** 2


def _view(way) -> np.ndarray:
    side = np.cross(way, np.eye(3)[int(np.argmin(np.abs(way)))])
    side /= np.linalg.norm(side)
    return np.array((side, np.cross(way, side), way))


def light_on(lamps, spots, normals, flat, covers, *, progress=lambda _share: None, check=lambda: None) -> np.ndarray:
    """The light that arrives at spots, shadows included: red, green and blue for each."""
    total = np.zeros((len(spots), 3))
    for number, lamp in enumerate(lamps):
        check()
        progress(number / len(lamps))
        amount = strength(lamp, spots, normals)
        place, way = np.array(lamp.place), np.array(lamp.way)
        toward = -way if lamp.kind == "direct" else place - spots
        amount[(flat * toward).sum(axis=1) <= 0.0] = 0.0  # behind its own surface
        reached = np.flatnonzero(amount > 1e-4)
        if lamp.shadows and len(covers) and len(reached):
            free = np.ones(len(reached))
            if lamp.kind == "direct":
                free = _open(lamp, _view(way), lamp.outer, spots[reached], flat[reached], covers, check)
            elif lamp.kind == "spot" and lamp.outer > 0.5:  # narrow enough for one look
                slope = 1.02 * math.sqrt(1.0 - lamp.outer ** 2) / lamp.outer
                free = _open(lamp, _view(way), slope, spots[reached], flat[reached], covers, check)
            else:
                away = spots[reached] - place
                axis = np.argmax(np.abs(away), axis=1)
                side = 2 * axis + (away[np.arange(len(away)), axis] < 0.0)
                for index, view in enumerate(_CUBE):
                    rows = np.flatnonzero(side == index)
                    if len(rows):
                        free[rows] = _open(lamp, view, 1.0, spots[reached[rows]], flat[reached[rows]], covers, check)
            amount[reached] *= free
        total += amount[:, None] * np.array(lamp.color)
    return total


def _read(image, uvs):
    """The colors of a repeating picture at UV spots, smooth between its pixels."""
    height, width = image.shape[:2]
    x, y = uvs[:, 0] * width - 0.5, (1.0 - uvs[:, 1]) * height - 0.5
    left, top = np.floor(x), np.floor(y)
    across, down = (x - left)[:, None], (y - top)[:, None]
    left, top = left.astype(np.int64), top.astype(np.int64)
    pick = lambda right, below: image[(top + below) % height, (left + right) % width]
    return ((pick(0, 0) * (1 - across) + pick(1, 0) * across) * (1 - down)
            + (pick(0, 1) * (1 - across) + pick(1, 1) * across) * down) / 255.0


def paint(mesh, matrix, uvs, old_uvs, looks, look_of_face, lamps, covers, *, background: float, size: int = 1024,
          progress=lambda _share, _text: None, cancelled=lambda: False) -> LightPicture:
    """The model's own look with light on it.

    ``uvs`` lay the new picture out, ``old_uvs`` place the pictures the model wears now; both have one
    row per corner. ``covers`` are the triangles that throw shadows.
    """
    if type(size) is not int or not 16 <= size <= 4096:
        raise BakeError("The picture must be 16 to 4096 pixels wide")
    if not mesh.faces:
        raise BakeError("This model has no polygons")
    if len(covers) > _MOST_TRIANGLES:
        raise BakeError("There are too many polygons in this scene for shadows. Hide what is far from the lights")

    def check():
        if cancelled():
            raise Cancelled()

    progress(0.0, "Reading the model")
    found = surface(mesh, matrix, shading=True)
    if len(uvs) != sum(map(len, mesh.faces)):
        raise BakeError("The UV map does not fit this model")
    laid = _lay(uvs, found.places, size)
    check()
    spots, flat = _spots(laid, found.corners), found.flat[laid.owner]
    smooth = _spots(laid, found.smooth)
    long = np.sqrt((smooth ** 2).sum(axis=1))[:, None]
    smooth = np.where(long > 1e-6, smooth / np.maximum(long, 1e-6), flat)

    base = np.empty((len(spots), 4))
    look = np.asarray(look_of_face)[found.faces[laid.owner]]
    for index, item in enumerate(looks):
        rows = np.flatnonzero(look == index)
        if len(rows):
            base[rows] = item.color
            if item.image is not None and len(old_uvs):
                places = np.einsum("ijk,ij->ik", old_uvs[found.places[laid.owner[rows]]], laid.shares[rows])
                base[rows] *= _read(item.image, places)
    check()
    light = light_on(lamps, spots, smooth, flat, covers, check=check,
                     progress=lambda share: progress(0.1 + 0.8 * share, "Following the light"))
    check()
    progress(0.92, "Finishing the picture")
    base[:, :3] = np.clip(base[:, :3] * (background + light), 0.0, 1.0)
    count = np.bincount(laid.texel, minlength=size * size)
    known = (count > 0).reshape(size, size)
    pixels = np.empty((size, size, 4))
    for channel in range(4):
        values = (np.bincount(laid.texel, base[:, channel], size * size) / np.maximum(count, 1)).reshape(size, size)
        pixels[:, :, channel] = _spread(values, known, max(4, size // 64), float(values[known].mean()))
    radius = 0.5 * float(np.linalg.norm(np.ptp(found.corners.reshape(-1, 3), axis=0)))
    progress(1.0, "Done")
    return LightPicture(np.clip(np.rint(pixels * 255.0), 0, 255).astype(np.uint8),
                        shared_part(laid.texel, spots, 0.01 * radius, size), bool(light.max(initial=0.0) > 0.002))
