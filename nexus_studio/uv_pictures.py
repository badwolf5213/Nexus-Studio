# SPDX-License-Identifier: GPL-2.0-or-later
"""Placing one whole picture on chosen polygons, like UVW Map with Fit in 3ds Max.

Polygons that face the same way share one picture, so it runs across a whole word. Every side of a
box gets the picture for itself, and it is wrapped once around a pillar.
"""

from __future__ import annotations

import math

import numpy as np

from .uv_methods import _VIEWS, TOP, _frame, _Model, _walk
from .uv_unwrap import pieces_of

MOST_MATERIALS = 8  # faces of one mesh in Second Life and OpenSim
_BEND = math.cos(math.radians(45.0)) + 1e-6


def _filling(placed: dict) -> dict:
    """The corners stretched to the edges of the picture."""
    z = np.concatenate(list(placed.values()))
    low, size = np.array((z.real.min(), z.imag.min())), np.array((np.ptp(z.real), np.ptp(z.imag)))
    size[size < 1e-12] = 1.0
    return {index: [(float((spot.real - low[0]) / size[0]), float((spot.imag - low[1]) / size[1])) for spot in own]
            for index, own in placed.items()}


def _around(model, part) -> dict | None:
    """A pillar rolled out into a straight strip, or ``None`` for other curved surfaces."""
    pieces = _walk(model, part, up=np.array(TOP))
    if len(pieces) != 1:
        return None
    z = np.concatenate(list(pieces[0].values()))
    used = float(model.areas[part].sum())
    return pieces[0] if used > 0.9 * float(np.ptp(z.real) * np.ptp(z.imag)) else None


def fitted(mesh, chosen) -> dict:
    """{polygon: UV corners} for the chosen polygons, with the whole picture on each side of them."""
    model = _Model(mesh, (), lambda: None)
    normals, areas = model.normals, model.areas
    cuts = {edge for edge, places in model.uses.items() if len(places) != 2
            or float(normals[places[0][0]] @ normals[places[1][0]]) < _BEND}
    sides, result = [], {}  # sides: [the way it faces, its polygons]

    def add(way, part):
        for side in sides:
            if float(side[0] @ way) > 0.95:
                side[1].extend(part)
                return
        sides.append([way, list(part)])

    parts = pieces_of(model.faces, cuts, model.uses, chosen)
    for part in sorted(parts, key=lambda part: -float(areas[part].sum())):
        total = (normals[part] * areas[part, None]).sum(axis=0)
        length = float(np.linalg.norm(total))
        way = total / length if length > 1e-15 else np.array(TOP)
        if len(part) == 1 or length > 1e-15 and float((normals[part] @ way).min()) >= _BEND:
            add(way, part)
            continue
        strip = _around(model, part)
        if strip is not None:
            result.update(_filling(strip))
            continue
        ways = np.array(_VIEWS["box"])
        owner = np.argmax(np.round(normals[part] @ ways.T, 9), axis=1)
        for number, view in enumerate(ways):
            group = [index for index, own in zip(part, owner) if own == number]
            if group:
                add(view, group)
    for way, group in sides:
        frame = _frame(way)
        result.update(_filling({index: model.seen(index, frame) for index in group}))
    return result


def with_picture(mesh, chosen) -> list:
    """The UV corners of every polygon: the chosen ones show a whole picture, the others stay as they are."""
    now = mesh.uv_maps.get(mesh.active_uv_map)
    if now is None:
        now = fitted(mesh, list(range(len(mesh.faces))))
    made = fitted(mesh, chosen)
    return [made.get(index) or [tuple(spot) for spot in now[index]] for index in range(len(mesh.faces))]
