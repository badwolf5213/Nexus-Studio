# SPDX-License-Identifier: GPL-2.0-or-later
"""The math of the Noise modifier: smooth random bumps (Perlin noise), the same ones for the same Seed."""

from __future__ import annotations

from functools import lru_cache
import math

import numpy as np

_WAYS = np.array([(1, 1, 0), (-1, 1, 0), (1, -1, 0), (-1, -1, 0), (1, 0, 1), (-1, 0, 1), (1, 0, -1), (-1, 0, -1),
                  (0, 1, 1), (0, -1, 1), (0, 1, -1), (0, -1, -1), (1, 1, 0), (-1, 1, 0), (0, -1, 1), (0, -1, -1)],
                 dtype=float)
# X, Y and Z look at different places, and never at whole numbers, where the noise is always zero
_PLACES = np.array([(0.37, 0.73, 0.19), (31.61, 17.29, 5.83), (11.43, 47.57, 23.71)])


@lru_cache(maxsize=16)
def _table(seed: int) -> np.ndarray:
    order = np.random.Generator(np.random.PCG64(seed)).permutation(256)
    return np.concatenate([order, order, order[:2]])


def perlin(spots, seed: int = 0) -> np.ndarray:
    """A value from -1 to 1 for every spot. Spots one apart have little to do with each other."""
    table = _table(seed)
    spots = np.asarray(spots, dtype=float).reshape(-1, 3)
    corner = np.floor(spots)
    part = spots - corner
    cell = np.mod(corner, 256.0).astype(int)
    ease = part ** 3 * (part * (part * 6.0 - 15.0) + 10.0)
    total = np.zeros(len(spots))
    for i in (0, 1):
        for j in (0, 1):
            for k in (0, 1):
                way = _WAYS[table[table[table[cell[:, 0] + i] + cell[:, 1] + j] + cell[:, 2] + k] & 15]
                share = np.prod(np.where((i, j, k), ease, 1.0 - ease), axis=1)
                total += share * ((part - (i, j, k)) * way).sum(axis=1)
    return np.clip(total, -1.0, 1.0)


def layered(spots, seed: int, roughness: float, iterations: int) -> np.ndarray:
    """Fractal: smaller and smaller bumps on top of each other, still from -1 to 1."""
    share, most, total = 1.0, 0.0, 0.0
    for step in range(iterations):
        total = total + share * perlin(np.asarray(spots) * 2.0 ** step + 0.17 * step, seed + step)
        most += share
        share *= 0.25 + 0.6 * roughness
    return total / most


def bumps(spots, settings) -> np.ndarray:
    """Move spots that are measured from the center of the noise."""
    spots = np.array(spots, dtype=float).reshape(-1, 3)
    at, result = spots / max(settings["scale"], 1e-9), spots.copy()
    for axis, name in enumerate(("strength_x", "strength_y", "strength_z")):
        strength = settings[name]
        if strength:
            place = at + _PLACES[axis]
            result[:, axis] += strength * (layered(place, settings["seed"], settings["roughness"], settings["iterations"])
                                           if settings["fractal"] else perlin(place, settings["seed"]))
    return result


def start_scale(size: float) -> float:
    """Bumps of about a third of the model."""
    return max(1e-4, float(f"{size / 3.0:.2g}")) if math.isfinite(size) and size > 0.0 else 1.0
