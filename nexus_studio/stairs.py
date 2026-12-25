# SPDX-License-Identifier: GPL-2.0-or-later
"""Staircases: straight, L-shaped, U-shaped and spiral. Their settings are in shapes.py.

A staircase is a row of steps seen from above. Every step has a left and a right edge, as someone
walking up sees them; neighbors share an edge. The solid, its stringers and its railings all come
from that row. The middle of the staircase is the middle of its footprint and height.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import math

import numpy as np

from .pieces import Piece
from .railings import DEFAULTS as RAILING, Track, beam, railing
from .shapes import SizeHandle

STEP, STRINGER, POLE = "step", "stringer", "pole"
RISE = 0.18  # meters; how high a step is when a staircase is drawn
_INSET = 0.05  # from the edge of the steps to the middle of a railing


@dataclass
class Step:
    left: list
    right: list
    top: float
    tiles: list | None = None  # polygons over right + reversed left, when one would not do
    curved: bool = False


def _flight(left, right, way, length: float, count: int, first: int, rise: float):
    """Straight steps from one edge onward."""
    found = []
    for index in range(count):
        ends = [[(edge[0] + way[0] * length * share, edge[1] + way[1] * length * share)
                 for share in (index / count, (index + 1) / count)] for edge in (left, right)]
        found.append(Step(ends[0], ends[1], rise * (first + index)))
    return found


def steps(kind: str, s) -> list[Step]:
    """All steps from bottom to top, on the ground around the middle of the footprint."""
    count, rise = s["steps"], s["height"] / s["steps"]
    if kind == "spiral_stairs":
        outer, inner, parts, found = s["radius"], s["radius"] - s["flight"], s["segments"], []
        turn = math.radians(s["turn"])
        for index in range(count):
            angles = [turn * (index + part / parts) / count - math.pi / 2.0 for part in range(parts + 1)]
            left, right = ([(size * math.cos(angle), size * math.sin(angle)) for angle in angles] for size in (inner, outer))
            size = 2 * parts + 2
            found.append(Step(left, right, rise * (index + 1),
                              [(part, part + 1, size - 2 - part, size - 1 - part) for part in range(parts)], True))
        return found
    x, y, wide = s["width"] / 2.0, s["depth"] / 2.0, s.get("flight", s["width"])
    if kind == "straight_stairs":
        return _flight((-x, -y), (x, -y), (0.0, 1.0), 2.0 * y, count, 1, rise)
    edge = y - wide  # where the landing starts
    if kind == "l_stairs":
        one, two = s["depth"] - wide, s["width"] - wide
        before = min(max(round((count - 1) * one / (one + two)), 1), count - 2)
        landing = Step([(-x, edge), (-x, y), (wide - x, y)], [(wide - x, edge)], rise * (before + 1))
        return [*_flight((-x, -y), (wide - x, -y), (0.0, 1.0), one, before, 1, rise), landing,
                *_flight((wide - x, y), (wide - x, edge), (1.0, 0.0), two, count - 1 - before, before + 2, rise)]
    before = count // 2
    landing = Step([(-x, edge), (-x, y), (wide - x, y), (x - wide, y), (x, y), (x, edge)],
                   [(wide - x, edge), (x - wide, edge)], rise * (before + 1), [(7, 0, 5, 6), (0, 1, 4, 5), (1, 2, 3, 4)])
    return [*_flight((-x, -y), (wide - x, -y), (0.0, 1.0), edge + y, before, 1, rise), landing,
            *_flight((x, edge), (x - wide, edge), (0.0, -1.0), edge + y, count - 1 - before, before + 2, rise)]


def _corners(row: list[Step], left: bool):
    """The corners of every step along one side as (number, spot). Steps that meet share a number.

    A spiral comes back to the same spot after a full turn, so the spot alone does not tell corners apart.
    """
    found, number, last = [], -1, None
    for step in row:
        chain = []
        for spot in step.left if left else step.right:
            if last is None or math.dist(spot, last) > 1e-7:
                number, last = number + 1, spot
            chain.append(((left, number), last))
        found.append(chain)
    return found


def body(row: list[Step], style: str, thick: float) -> list[Piece]:
    """The steps themselves: one solid, or loose treads when they are open."""
    if style == "open":
        return [body([Step(step.left, step.right, step.top, step.tiles)], "slab", thick)[0] for step in row]
    tops = [step.top for step in row]
    lows = [step.top - thick if style == "slab" else 0.0 if style == "box" else max(0.0, before - thick)
            for step, before in zip(row, [0.0, *tops])]
    piece, levels = Piece(), defaultdict(set)
    sides = list(zip(_corners(row, True), _corners(row, False)))
    for (left, right), low, top in zip(sides, lows, tops):
        for number, _spot in (*left, *right):
            levels[number] |= {low, top}

    def climb(corner, low, high):
        return [level for level in sorted(levels[corner[0]]) if low <= level <= high]

    def add(ring):
        piece.add([(*spot, level) for (_number, spot), level in ring], STEP, [number for (number, _spot), _level in ring])

    def upright(one, two, low, high):
        """A wall from one spot to the next, seen with ``one`` on the left. It uses every level at both edges."""
        near, far = climb(one, low, high), climb(two, low, high)
        a = b = 0
        while a < len(near) - 1 or b < len(far) - 1:
            if a == len(near) - 1 or b < len(far) - 1 and far[b + 1] < near[a + 1]:
                ring, b = [(one, near[a]), (two, far[b]), (two, far[b + 1])], b + 1
            elif b == len(far) - 1 or near[a + 1] < far[b + 1]:
                ring, a = [(one, near[a]), (two, far[b]), (one, near[a + 1])], a + 1
            else:
                ring = [(one, near[a]), (two, far[b]), (two, far[b + 1]), (one, near[a + 1])]
                a, b = a + 1, b + 1
            add(ring)

    for index, (step, (left, right), low) in enumerate(zip(row, sides, lows)):
        ring = [*right, *reversed(left)]
        for tile in step.tiles or [tuple(range(len(ring)))]:
            add([(ring[number], step.top) for number in tile])
            add([(ring[number], low) for number in reversed(tile)])
        for one, two in zip(right, right[1:]):
            upright(one, two, low, step.top)
        for one, two in zip(left, left[1:]):
            upright(two, one, low, step.top)
        # Where this step stands higher than the one before it, and where that one reaches lower.
        before = (lows[index - 1], tops[index - 1]) if index else (low, low)
        upright(left[0], right[0], max(low, before[1]), step.top)
        if index and before[0] < low:
            upright(right[0], left[0], before[0], low)
        if index == len(row) - 1:
            upright(right[-1], left[-1], low, step.top)
    return [piece]


class Side:
    """One edge of a staircase as a path that rises from nose to nose."""

    def __init__(self, row: list[Step], left: bool, inset: float = 0.0):
        spots, heights, starts = [], [], []
        for step, following in zip(row, [*row[1:], row[-1]]):
            starts.append(len(spots))
            chain = step.left if left else step.right
            spots += chain
            # A curved step climbs evenly toward the next one; a landing stays level.
            rise = following.top - step.top if step.curved else 0.0
            heights += [step.top + rise * index / (len(chain) - 1 or 1) for index in range(len(chain))]
        base = Track(spots, heights)
        self.track = base.shifted(-inset if left else inset) if inset else base
        self.usable = base.usable and self.track.usable and len(self.track.run.points) == len(base.run.points)
        if not self.usable:
            return
        # The first corner of a step is also the last one of the step before.
        along = [float(self.track.run.starts[base.numbers[start]]) for start in starts]
        self.steps = [(low, high, step.top) for low, high, step in zip(along, [*along[1:], self.track.length], row)
                      if high - low > 1e-4]

    def ground(self, along: float) -> float:
        return next((top for low, high, top in self.steps if along <= high + 1e-9), self.steps[-1][2])


def _railing(row, left: bool, s) -> list[Piece]:
    side = Side(row, left, _INSET)
    if not side.usable:
        return []
    track, values = side.track, {**RAILING, "height": s["rail_height"], "fill": s["fill"], "lower_rails": 0}
    ends = [(low + high) / 2.0 for low, high, _top in (side.steps[0], side.steps[-1])]
    corners = [float(track.run.starts[index]) for index in range(1, len(track.run.points) - 1) if track.run.turns[index] < 0.9]
    posts = sorted({ends[0], ends[1], *(spot for spot in corners if ends[0] + 0.1 < spot < ends[1] - 0.1)})
    centers = [(low + high) / 2.0 for low, high, _top in side.steps]
    more = []
    for low, high in zip(posts, posts[1:]):  # in between, posts stand in the middle of a step
        parts = math.ceil((high - low) / values["spacing"] - 1e-6)
        for index in range(1, parts):
            more.append(min(centers, key=lambda spot: abs(spot - (low + (high - low) * index / parts))))
    posts = sorted({*posts, *(spot for spot in more if all(abs(spot - post) > 0.15 for post in posts))})
    pickets = []
    for low, high, top in side.steps:
        count = max(1, round((high - low) / values["gap"]))
        pickets += [(low + (high - low) * (index + 0.5) / count, top) for index in range(count)]
    pickets = [item for item in pickets if posts[0] < item[0] < posts[-1]]
    return railing(track, values, [(spot, side.ground(spot)) for spot in posts], pickets)


def _stringer(row, left: bool, s) -> list[Piece]:
    """A board along the outside of the steps, cut off at the floor."""
    side = Side(row, left)
    if not side.usable:
        return []
    deep, thick = s["stringer_depth"], s["stringer_width"]
    stations, found = side.track.stations(), []
    for one, two in zip(stations, stations[1:] + stations[-1:]):
        found.append(one)
        low, high = one[2] - deep, two[2] - deep
        if low < -1e-9 and high > 1e-9:  # where the lower edge leaves the floor
            share = -low / (high - low)
            found.append(tuple(a + (b - a) * share for a, b in zip(one, two)))
    ends = (0.0, thick) if left else (-thick, 0.0)

    def ring(level):
        low = max(-deep, -level)
        return [(ends[0], low), (ends[1], low), (ends[1], 0.02), (ends[0], 0.02)]

    return [beam(found, ring, STRINGER)]


def pieces(kind: str, s) -> list[Piece]:
    row = steps(kind, s)
    made = body(row, s["style"], min(s["thickness"], 0.95 * s["height"] / s["steps"]))
    if s["stringers"]:
        # The inner board of a spiral has no room beside a pole or in a narrow hole.
        inner = kind != "spiral_stairs" or not s["pole"] and s["radius"] - s["flight"] > 1.5 * s["stringer_width"]
        made += [part for left in ((True, False) if inner else (False,)) for part in _stringer(row, left, s)]
    for key, left in (("rail_left", True), ("rail_right", False)):
        if s[key]:
            made += _railing(row, left, s)
    if s.get("pole"):
        inner, piece = s["radius"] - s["flight"] + 0.005, Piece()
        ring = [(inner * math.cos(turn), inner * math.sin(turn)) for turn in (math.tau * index / 12 for index in range(12))]
        top = s["height"] + (s["rail_height"] if s["rail_left"] or s["rail_right"] else 0.0)
        for one, two in zip(ring, ring[1:] + ring[:1]):
            piece.add([(*one, 0.0), (*two, 0.0), (*two, top), (*one, top)], POLE, group=1)
        piece.add([(*spot, top) for spot in ring], POLE)
        piece.add([(*spot, 0.0) for spot in reversed(ring)], POLE)
        made.append(piece)
    mirror, middle = s.get("other_way", False), s["height"] / 2.0
    return [piece.placed(lambda x, y, z: (-x if mirror else x, y, z - middle), mirror) for piece in made]


def handles(kind: str, s) -> tuple[SizeHandle, ...]:
    """Spots to drag: on the front of the first step, and where the last step begins and ends."""
    row, middle = steps(kind, s), s["height"] / 2.0
    side = -1.0 if s.get("other_way") else 1.0
    front, up, low = (0.0, -1.0, 0.0), (0.0, 0.0, 1.0), row[0].top - middle
    last = row[-1]
    # Away from the other squares: at the back for two flights around a corner, inside for two side by side.
    share = {"l_stairs": 1.0, "u_stairs": 0.0}.get(kind, 0.5)
    entry = [last.left[0][axis] * share + last.right[0][axis] * (1.0 - share) for axis in (0, 1)]
    height = SizeHandle("height", "Height", (side * entry[0], entry[1], middle), up, 1.0)
    if kind == "spiral_stairs":
        return SizeHandle("radius", "Radius", (0.0, -s["radius"], low), front, 1.0), height
    x, y = s["width"] / 2.0, s["depth"] / 2.0
    out, wide = (side, 0.0, 0.0), s.get("flight", s["width"])
    place = {"straight_stairs": (x, -y, low), "l_stairs": (side * x, y - wide, middle),
             "u_stairs": (side * x, -y, middle)}[kind]
    found = [SizeHandle("width", "Width", place, out, 2.0),
             SizeHandle("depth", "Length", (0.0 if kind == "straight_stairs" else -side * x, -y, low), front, 2.0), height]
    if kind != "straight_stairs":
        found.append(SizeHandle("flight", "Stair width", (side * (wide - x), -y, low), out, 1.0))
    return tuple(found)


def fit(kind: str, s) -> None:
    """Make room for the landing and the pole, and refuse railings without end."""
    if kind == "spiral_stairs":
        s["flight"] = min(s["flight"], 0.95 * s["radius"])
        s["steps"] = max(s["steps"], math.ceil(s["turn"] / 90.0))
        length = s["radius"] * math.radians(s["turn"])
    else:
        length = 2.0 * (s["width"] + s["depth"])
        if kind != "straight_stairs":
            s["steps"] = max(s["steps"], 3)
            s["flight"] = min(s["flight"], 0.8 * s["depth"], (0.8 if kind == "l_stairs" else 0.49) * s["width"])
    if (s["rail_left"] or s["rail_right"]) and length > 300.0:
        raise ValueError("These stairs are too long for railings. Make them smaller or switch the railings off")


def count_for(height: float) -> int:
    """How many steps a staircase of this height gets when it is drawn."""
    return min(max(round(height / RISE), 3), 200)
