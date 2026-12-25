# SPDX-License-Identifier: GPL-2.0-or-later
"""Where the ridges, hips and valleys of a roof run, for an outline of any form.

All sides of the outline move inward at the same speed. The paths of the corners are the hips and valleys,
and where two sides meet head-on there is a ridge. This is known as the straight skeleton.
Corners are (x, y, how far the sides had moved), so a height is that distance times the slope.
"""

from __future__ import annotations

import math

import numpy as np

MOST = 100  # corners


def area(points) -> float:
    x, y = (np.asarray(points, dtype=float) - points[0]).T[:2]
    return float(x @ np.roll(y, -1) - y @ np.roll(x, -1)) / 2.0


def tidy(points) -> np.ndarray:
    """The outline counterclockwise, without corners that lie on a straight side."""
    left = [np.array(point, dtype=float) for point in points]
    size = float(np.ptp(np.array(left), axis=0).max()) or 1.0
    index = 0
    while len(left) > 3 and index < len(left):
        a, b, c = left[index - 1], left[index], left[(index + 1) % len(left)]
        one, two = b - a, c - b
        lengths = math.hypot(*one), math.hypot(*two)
        if min(lengths) <= 1e-6 * size or abs(one[0] * two[1] - one[1] * two[0]) <= 1e-6 * lengths[0] * lengths[1] and one @ two > 0.0:
            del left[index]
            index = max(0, index - 1)
        else:
            index += 1
    found = np.array(left)
    return found if area(found) > 0.0 else found[::-1]


def normals(points) -> np.ndarray:
    """The inward direction of every side; side i runs from corner i to the next."""
    ways = np.roll(points, -1, axis=0) - points
    ways /= np.hypot(*ways.T)[:, None]
    return np.stack((-ways[:, 1], ways[:, 0]), axis=1)


def shifted(points, distance: float) -> np.ndarray:
    """The outline with every side moved outward."""
    way = normals(points)
    before = np.roll(way, 1, axis=0)
    return points - distance * (before + way) / (1.0 + (before * way).sum(axis=1))[:, None]


def crosses(points) -> bool:
    """Whether sides that are no neighbors touch."""
    ends = np.roll(points, -1, axis=0)
    count = len(points)

    def turn(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    for i in range(count):
        for j in range(i + 2, count):
            if i == 0 and j == count - 1:
                continue
            a, b, c, d = points[i], ends[i], points[j], ends[j]
            if (np.maximum(a, b) < np.minimum(c, d)).any() or (np.maximum(c, d) < np.minimum(a, b)).any():
                continue
            if turn(a, b, c) * turn(a, b, d) <= 0.0 and turn(c, d, a) * turn(c, d, b) <= 0.0:
                return True
    return False


class _Network:
    """The lines found so far, each between two sides of the outline."""

    def __init__(self, tiny: float):
        self.tiny, self.spots, self.lines = tiny, [], {}

    def spot(self, place, level: float) -> int:
        for index, (x, y, z) in enumerate(self.spots):
            if abs(x - place[0]) <= self.tiny and abs(y - place[1]) <= self.tiny and abs(z - level) <= self.tiny:
                return index
        self.spots.append((float(place[0]), float(place[1]), float(level)))
        return len(self.spots) - 1

    def line(self, one: int, two: int, sides):
        if one != two and sides[0] != sides[1]:
            self.lines[frozenset((one, two))] = frozenset(sides)


def _split(loop, tiny, level, network, done):
    """Take a touching outline apart until nothing touches. ``loop`` holds (corner, side that starts there)."""
    waiting = [loop]
    while waiting:
        loop = waiting.pop()
        index = 0
        while len(loop) > 1 and index < len(loop):  # sides that have become nothing
            if math.dist(loop[index][0], loop[(index + 1) % len(loop)][0]) <= tiny:
                here = loop[index][0]
                following = (index + 1) % len(loop)
                loop[following] = (here, loop[following][1])
                del loop[index]
                index = 0
            else:
                index += 1
        if len(loop) < 2:
            continue
        if len(loop) == 2:  # two sides met: a ridge
            network.line(network.spot(loop[0][0], level), network.spot(loop[1][0], level), (loop[0][1], loop[1][1]))
            continue
        count, cut = len(loop), None
        for corner in range(count):
            spot = loop[corner][0]
            for side in range(count):
                following = (side + 1) % count
                if corner in (side, following):
                    continue
                start, end = loop[side][0], loop[following][0]
                if math.dist(spot, start) <= tiny:
                    cut = sorted((corner, side))
                    break
                way = end - start
                length = math.hypot(*way)
                along = (spot - start) @ way / length
                if tiny < along < length - tiny and abs(way[0] * (spot[1] - start[1]) - way[1] * (spot[0] - start[0])) <= tiny * length:
                    loop = [*loop[:side + 1], (spot, loop[side][1]), *loop[side + 1:]]
                    cut = sorted((corner + (corner > side), side + 1))
                    break
            if cut:
                break
        if cut:
            waiting += [loop[cut[0]:cut[1]], [*loop[cut[1]:], *loop[:cut[0]]]]
        else:
            done.append(loop)


def skeleton(points):
    """(spots, faces): the corners of the roof, and for every side of the outline the corners of its slope.

    A slope starts with both ends of its side and runs counterclockwise. The outline must be tidy.
    """
    count, way = len(points), normals(points)
    size = float(np.ptp(points, axis=0).max())
    tiny = 1e-7 * size
    network = _Network(10.0 * tiny)
    network.spots = [(float(x), float(y), 0.0) for x, y in points]
    loops, level = [[(points[index], index) for index in range(count)]], 0.0
    for _step in range(20 * count):
        if not loops:
            break
        best, speeds = math.inf, []
        for loop in loops:
            spots = np.array([spot for spot, _side in loop])
            own = way[[side for _spot, side in loop]]
            before = np.roll(own, 1, axis=0)
            speed = (before + own) / np.maximum(1.0 + (before * own).sum(axis=1), 1e-9)[:, None]
            speeds.append(speed)
            ends = np.roll(spots, -1, axis=0)
            along = np.stack((own[:, 1], -own[:, 0]), axis=1)
            lengths = ((ends - spots) * along).sum(axis=1)
            shrink = -((np.roll(speed, -1, axis=0) - speed) * along).sum(axis=1)
            with np.errstate(divide="ignore", invalid="ignore"):
                times = np.where(shrink > 1e-12, lengths / shrink, math.inf)
                best = min(best, float(times.min()))
                # when corner i reaches side j
                gap = np.einsum("ijk,jk->ij", spots[:, None] - spots[None], own)
                closing = 1.0 - speed @ own.T
                times = np.where((closing > 1e-12) & (gap > tiny / 2.0), gap / closing, math.inf)
            for corner, side in np.argwhere(times < best):
                following = (side + 1) % len(loop)
                time = times[corner, side]
                if corner in (side, following) or time >= best:
                    continue
                spot = spots[corner] + speed[corner] * time
                start = spots[side] + speed[side] * time
                end = spots[following] + speed[following] * time
                reach = (spot - start) @ along[side]
                if -tiny <= reach <= (end - start) @ along[side] + tiny:
                    best = float(time)
        if not math.isfinite(best):
            raise ValueError("The roof of this outline cannot be worked out")
        level += best
        following = []
        for loop, speed in zip(loops, speeds):
            moved = [(spot + step * best, side) for (spot, side), step in zip(loop, speed)]
            for index, ((spot, side), (new, _side)) in enumerate(zip(loop, moved)):
                network.line(network.spot(spot, level - best), network.spot(new, level), (loop[index - 1][1], side))
            _split(moved, 4.0 * tiny, level, network, following)
        loops = following
    else:
        raise ValueError("The roof of this outline cannot be worked out")
    return network.spots, _faces(network, count)


def _faces(network, count: int):
    lines = dict(network.lines)
    spots = np.array(network.spots)
    # corners in the middle of a straight line are not needed
    for index in range(count, len(spots)):
        around = [line for line in lines if index in line]
        if len(around) == 2 and lines[around[0]] == lines[around[1]]:
            one, two = (next(iter(line - {index})) for line in around)
            a, b = spots[index] - spots[one], spots[two] - spots[index]
            if one != two and np.linalg.norm(np.cross(a, b)) <= 1e-5 * np.linalg.norm(a) * np.linalg.norm(b):
                sides = lines.pop(around[0])
                del lines[around[1]]
                lines[frozenset((one, two))] = sides
    found = []
    for side in range(count):
        beside = {}
        for line, sides in lines.items():
            if side in sides:
                one, two = line
                beside.setdefault(one, []).append(two)
                beside.setdefault(two, []).append(one)
        first, last = side, (side + 1) % count
        ring, before, here = [first, last], first, last
        while here != first:
            onward = [spot for spot in beside.get(here, ()) if spot != before]
            if here == last and len(beside.get(here, ())) != 1 or len(onward) != 1 or len(ring) > len(spots) + 1:
                raise ValueError("The roof of this outline cannot be worked out")
            before, here = here, onward[0]
            if here != first:
                ring.append(here)
        found.append(ring)
    return found


def _meeting(points, way, sides):
    """Where the slopes of three sides meet; a side given as (side,) counts as a wall that goes straight up."""
    rows, right = [], []
    for side in sides:
        upright = isinstance(side, tuple)
        side = side[0] if upright else side
        rows.append((*way[side], 0.0 if upright else -1.0))
        right.append(float(way[side] @ points[side]))
    if abs(np.linalg.det(np.array(rows))) < 1e-9:
        return None
    return np.linalg.solve(np.array(rows), np.array(right))


def gabled(points, turn: int = 0):
    """Like ``skeleton``, with walls instead of slopes at the ends of the ridges: (spots, faces, sides that are walls).

    The face of such a side is a triangle that stands upright. Four sides can have their ridge both ways.
    """
    count, way = len(points), normals(points)
    lengths = np.hypot(*(np.roll(points, -1, axis=0) - points).T)

    def top(side):
        spot = _meeting(points, way, ((side - 1) % count, (side + 1) % count, (side,)))
        if spot is None or spot[2] <= 1e-6 * lengths.max():
            return None
        start, end = points[side], points[(side + 1) % count]
        share = float((spot[:2] - start) @ (end - start)) / lengths[side] ** 2
        return spot if 1e-6 < share < 1.0 - 1e-6 else None

    before = np.roll(way, 1, axis=0)
    if count == 4 and (before[:, 0] * way[:, 1] - before[:, 1] * way[:, 0] > 1e-9).all():
        first = 0 if lengths[0] + lengths[2] <= lengths[1] + lengths[3] + 1e-9 * lengths.max() else 1
        first = (first + turn) % 2
        tops = [top(first), top(first + 2)]
        if all(spot is not None for spot in tops):
            spots = [*((float(x), float(y), 0.0) for x, y in points), *(tuple(map(float, spot)) for spot in tops)]
            faces = [[index, (index + 1) % 4] for index in range(4)]
            faces[first].append(4)
            faces[first + 2].append(5)
            faces[first + 1] += [5, 4]
            faces[(first + 3) % 4] += [4, 5]
            return spots, faces, {first, first + 2}
    spots, faces = skeleton(points)
    walls: set[int] = set()
    for side in sorted((side for side in range(count) if len(faces[side]) == 3), key=lambda side: (round(lengths[side], 6), side)):
        one, two = (side - 1) % count, (side + 1) % count
        # Only where the slopes beside it lean against each other: a round roof keeps its point.
        if one in walls or two in walls or way[one] @ way[two] > -0.5:
            continue
        spot = top(side)
        if spot is None:
            continue
        number, peak = len(spots), faces[side][2]
        spots.append(tuple(map(float, spot)))
        faces[side][2] = number
        faces[one].insert(2, number)
        faces[two].append(number)
        walls.add(side)
        # The old corner is not needed when the ridge now runs straight through it.
        users = [face for face in faces if peak in face]
        if len(users) == 2:
            for face in users:
                face.remove(peak)
    return spots, faces, walls
