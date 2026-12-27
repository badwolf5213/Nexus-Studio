# SPDX-License-Identifier: GPL-2.0-or-later
"""Find what is wrong with a mesh, mend what can be mended without a choice, and close holes.

Nothing here knows about the window. Points count as being in the same place when they are closer
than ``near(points)``, which is less than an upload to OpenSim can tell apart.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field

import numpy as np

from .mesh_ops import _area_normal, _dot3, _edge, _edge_uses, _replace
from .poly_tools import _rebuilt
from .scene import MeshData, SceneError
from .smoothing import FaceLayout

LEVELS = {  # what is looked for, in the order of the list -> the level at which it is selected
    "loose": "vertex", "seams": "vertex", "flat": "face", "doubled": "face", "turned": "face",
    "shared": "edge", "inside_out": "face", "holes": "edge",
}
MENDED = ("loose", "seams", "flat", "doubled", "turned")  # what repair() takes care of
MAX_CORNERS = 300  # of a bent hole that is closed
_NEAR = 1e-5


@dataclass
class Report:
    """``places[kind]`` lists the spots with that problem; each is a list of points, edges or polygons."""
    places: dict[str, list[list]] = field(default_factory=dict)
    kept: int = 0  # doubled polygons that repair() leaves, as their materials differ

    def count(self, kind: str) -> int:
        return len(self.places.get(kind, ()))

    @property
    def clean(self) -> bool:
        return not self.places


def refusal(obj) -> str | None:
    """Why the polygons of an object can't be changed, or ``None``. The operations check this too."""
    if obj.skin_binding is not None or obj.unresolved_skin is not None or obj.collada_skin_controller is not None:
        return f"{obj.name} is attached to a skeleton, so its polygons can't change"
    if obj.cloth_settings is not None:
        return f"{obj.name} is cloth. Repair it before turning it into cloth"
    return None


# -- finding ------------------------------------------------------------------

def near(points: np.ndarray) -> float:
    return max(1e-9, float(np.ptp(points, axis=0).max()) * _NEAR) if len(points) else 1e-9


def _spots(points: np.ndarray, reach: float) -> np.ndarray:
    """The same number for points in the same place: the lowest index among them."""
    label = np.arange(len(points))
    if not len(points):
        return label
    scaled, cells = (points - points.min(axis=0)) / (2.0 * reach), []
    for shift in np.ndindex(2, 2, 2):  # two close points share a cell in at least one of these grids
        cell = np.floor(scaled + np.array(shift) * 0.5).astype(np.int64)
        order = np.lexsort(cell.T)
        fresh = np.ones(len(order), dtype=bool)
        fresh[1:] = np.any(cell[order][1:] != cell[order][:-1], axis=1)
        if not fresh.all():
            cells.append((order, np.cumsum(fresh) - 1, np.flatnonzero(fresh)))
    while cells:
        before = label
        for order, group, starts in cells:
            lowest = np.minimum.reduceat(label[order], starts)[group]
            label = label.copy()
            label[order] = lowest
        if np.array_equal(before, label):
            break
    return label


def _without_size(points: np.ndarray, faces, reach: float) -> set[int]:
    """Polygons that are only a line or a dot."""
    if not faces:
        return set()
    layout = FaceLayout(faces)
    owner, spots = np.repeat(np.arange(len(faces)), layout.counts), points[layout.corners]

    def farthest(origin):
        away = np.linalg.norm(spots - origin[owner], axis=1)
        order = np.lexsort((away, owner))
        return spots[order[layout.starts + layout.counts - 1]]

    one = farthest(spots[layout.starts])
    two = farthest(one)
    way = two - one
    length = np.linalg.norm(way, axis=1)
    way /= np.where(length > 0.0, length, 1.0)[:, None]
    beside = np.linalg.norm(np.cross(spots - one[owner], way[owner]), axis=1)
    width = np.where(length <= reach, 0.0, np.maximum.reduceat(beside, layout.starts))
    return set(np.flatnonzero(width <= reach).tolist())


def _turn(face) -> tuple:
    """The same polygon, beginning at its lowest corner."""
    first = face.index(min(face))
    return tuple(face[first:] + face[:first])


def _doubles(mesh: MeshData, spots, uses, flat) -> tuple[list[int], list[int], set[int]]:
    """Return the spare polygons, those that differ in material, and the points of sheets with a back side."""
    same = defaultdict(list)
    for index, face in enumerate(mesh.faces):
        if index not in flat:
            corners = [spots[item] for item in face]
            if len(set(corners)) == len(corners):
                same[_turn(corners)].append(index)
    spare, other, sheets = [], [], set()
    for corners, group in same.items():
        behind = same.get(_turn(corners[::-1]))
        if behind:  # seen from both sides on purpose: that is no mistake
            sheets.update(item for index in group for item in mesh.faces[index])
        if len(group) < 2:
            continue

        def held(index):  # keep the one that belongs to the rest of the model
            face = mesh.faces[index]
            return -sum(len(uses[_edge(*pair)]) > 1 for pair in zip(face, face[1:] + face[:1])), index

        kept = []
        for index in sorted(group, key=held):
            material = mesh.face_material_ids[index] if mesh.face_material_ids else None
            if not kept:
                kept.append(material)
            elif material in kept:
                spare.append(index)
            else:
                kept.append(material)
                other.append(index)
    return sorted(spare), sorted(other), sheets


def _around(face, joined) -> list[int]:
    """The corners after joining, without corners that follow themselves. Fewer than three: it is gone."""
    corners = [joined[item] for item in face]
    return [item for index, item in enumerate(corners) if item != corners[index - 1]]


def _joining(mesh: MeshData, spots, uses, sheets, skip) -> list[int]:
    """For every point the one it can be joined with, where that leaves a sound mesh.

    Only the points along open edges and at the ends of edges without length are joined. Closed
    pieces that merely touch stay apart.
    """
    tiny, rim = set(), set()
    for (a, b), found in uses.items():
        if spots[a] == spots[b]:
            tiny.update((a, b))
        elif len([item for item in found if item[2] not in skip]) == 1:
            rim.update((a, b))
    groups = defaultdict(list)
    for item in sorted(tiny | (rim - sheets)):
        groups[spots[item]].append(item)
    joined = list(range(len(mesh.vertices)))
    groups = {members[0]: members for members in groups.values() if len(members) > 1}
    for lead, members in groups.items():
        for item in members:
            joined[item] = lead
    while groups:
        wrong, count = set(), Counter()
        for index, face in enumerate(mesh.faces):
            if index in skip:
                continue
            around = _around(face, joined)
            if len(around) < 3:
                continue
            if len(set(around)) != len(around):
                wrong.update(item for item, times in Counter(around).items() if times > 1)
                continue
            for pair in zip(around, around[1:] + around[:1]):
                count[_edge(*pair)] += 1
        crowded = {edge for edge, times in count.items() if times > 2}
        for edge in crowded:
            wrong.update(edge)
        wrong &= groups.keys()
        if not wrong:
            break
        for lead in wrong:
            for item in groups.pop(lead):
                joined[item] = item
    return joined


def _loops(edges) -> list[list]:
    """Sort edges into closed loops. A loop that touches itself becomes two."""
    links = defaultdict(set)
    for edge in edges:
        for end, other in (edge, edge[::-1]):
            links[end].add(other)
    result = []
    for start in sorted(links):
        while links[start]:
            path, place = [start], {start: 0}
            while links[path[-1]]:
                here = path[-1]
                there = min(links[here])
                links[here].discard(there)
                links[there].discard(here)
                if there in place:
                    ring = path[place[there]:]
                    result.append([_edge(a, b) for a, b in zip(ring, ring[1:] + ring[:1])])
                    for item in ring[1:]:
                        del place[item]
                    path = path[:place[there] + 1]
                else:
                    place[there] = len(path)
                    path.append(there)
            if len(path) > 1:
                result.append([_edge(a, b) for a, b in zip(path, path[1:])])
    return result


def _facing(mesh: MeshData, joined, skip) -> tuple[list[int], list[list[int]]]:
    """Return the polygons that face another way than their neighbors, and closed pieces that are inside out."""
    around, beside, edges = {}, defaultdict(list), defaultdict(list)
    for index, face in enumerate(mesh.faces):
        corners = _around(face, joined) if index not in skip else ()
        if len(corners) >= 3:
            around[index] = corners
            for pair in zip(corners, corners[1:] + corners[:1]):
                edges[_edge(*pair)].append((pair, index))
    rim = set()
    for found in edges.values():
        if len(found) == 2:
            (pair, one), (other, two) = found
            beside[one].append((two, pair == other))
            beside[two].append((one, pair == other))
        else:
            rim.update(index for _pair, index in found)
    turned, inside_out, seen = [], [], {}
    for first in around:
        if first in seen:
            continue
        seen[first], piece = False, [first]
        for index in piece:
            for other, odd in beside[index]:
                if other not in seen:
                    seen[other] = seen[index] != odd
                    piece.append(other)
        odd = sum(seen[index] for index in piece)
        swap, closed = 2 * odd > len(piece), rim.isdisjoint(piece)
        volume = 0.0
        if closed:
            origin = mesh.vertices[around[first][0]]
            size = 0.0
            for index in piece:
                points = [tuple(value - start for value, start in zip(mesh.vertices[item], origin))
                          for item in around[index]]
                part = _dot3(points[0], _area_normal(points))
                volume += -part if seen[index] != swap else part
                size += abs(part)
            if abs(volume) <= 1e-9 * size:
                volume = 0.0
            if 4 * min(odd, len(piece) - odd) >= len(piece) and volume < 0.0:  # too mixed for most to be right
                swap, volume = not swap, -volume
        turned += [index for index in piece if seen[index] != swap]
        if volume < 0.0:
            inside_out.append(sorted(piece))
    return sorted(turned), inside_out


def check(mesh: MeshData) -> Report:
    """Look the whole mesh over. Nothing is changed."""
    points = np.asarray(mesh.vertices, dtype=np.float64).reshape(-1, 3)
    reach, uses = near(points), _edge_uses(mesh)
    spots = _spots(points, reach).tolist()
    flat = _without_size(points, mesh.faces, reach)
    spare, other, sheets = _doubles(mesh, spots, uses, flat)
    joined = _joining(mesh, spots, uses, sheets, set(spare))
    used = set().union(*mesh.faces) if mesh.faces else set()
    places = {"loose": [[index] for index in range(len(points)) if index not in used]}
    groups = defaultdict(list)
    for index, lead in enumerate(joined):
        groups[lead].append(index)
    places["seams"] = [members for members in groups.values() if len(members) > 1]
    places["flat"] = [[index] for index in sorted(flat)]
    places["doubled"] = [[index] for index in sorted(spare + other)]
    turned, places["inside_out"] = _facing(mesh, joined, set(spare))
    places["turned"] = [[index] for index in turned]
    skip = {*spare, *other}
    ends = defaultdict(list)
    for index, face in enumerate(mesh.faces):
        if index in skip:
            continue
        if len(_around(face, joined)) < 3:
            continue
        for a, b in zip(face, face[1:] + face[:1]):
            if joined[a] != joined[b]:
                ends[_edge(joined[a], joined[b])].append(_edge(a, b))
    places["shared"] = [sorted(set(found)) for _edge_, found in sorted(ends.items()) if len(found) > 2]
    open_edges = {edge: found[0] for edge, found in ends.items() if len(found) == 1}
    places["holes"] = [[open_edges[edge] for edge in loop] for loop in _loops(open_edges)]
    return Report({kind: places[kind] for kind in LEVELS if places[kind]}, len(other))


# -- mending ------------------------------------------------------------------

def _take_out(mesh: MeshData, gone) -> None:
    kept = [index for index in range(len(mesh.faces)) if index not in gone]
    _rebuilt(mesh, list(mesh.vertices), [mesh.faces[index] for index in kept],
             {name: [list(uvs[index]) for index in kept] for name, uvs in mesh.uv_maps.items()}, kept)


def _join(mesh: MeshData, joined) -> None:
    faces, uv_maps, sources = [], {name: [] for name in mesh.uv_maps}, []
    for index, face in enumerate(mesh.faces):
        corners = [joined[item] for item in face]
        kept = [corner for corner, item in enumerate(corners) if item != corners[corner - 1]]
        if len(kept) < 3:
            continue
        faces.append(tuple(corners[corner] for corner in kept))
        sources.append(index)
        for name, uvs in mesh.uv_maps.items():
            uv_maps[name].append([uvs[index][corner] for corner in kept])
    _rebuilt(mesh, list(mesh.vertices), faces, uv_maps, sources)


def _melt(mesh: MeshData, flat) -> int:
    """Take polygons without size out. The polygon beside the long edge gets their points, so nothing tears open."""
    faces, sources = list(mesh.faces), list(range(len(mesh.faces)))
    uv_maps = {name: [list(face) for face in uvs] for name, uvs in mesh.uv_maps.items()}
    owners, gone = defaultdict(set), set()
    for index, face in enumerate(faces):
        for pair in zip(face, face[1:] + face[:1]):
            owners[_edge(*pair)].add(index)

    def put(index, face, uvs, source=None):
        """Give a polygon other corners, or add one that takes after ``source``."""
        if index is None:
            index = len(faces)
            faces.append(face)
            sources.append(sources[source])
            for name in uv_maps:
                uv_maps[name].append(uvs[name])
        else:
            old = faces[index]
            for pair in zip(old, old[1:] + old[:1]):
                owners[_edge(*pair)].discard(index)
            faces[index] = face
            for name in uv_maps:
                uv_maps[name][index] = uvs[name]
        for pair in zip(face, face[1:] + face[:1]):
            owners[_edge(*pair)].add(index)

    def melt(index) -> bool:
        face = faces[index]
        spots = np.array([mesh.vertices[item] for item in face])
        corner = max(range(len(face)), key=lambda item: float(np.sum((spots[item] - spots[item - 1]) ** 2)))
        ring = face[corner:] + face[:corner]  # the long edge runs from its last point to its first
        first, last = np.array(mesh.vertices[ring[0]]), np.array(mesh.vertices[ring[-1]])
        along = [float(np.dot(np.array(mesh.vertices[item]) - first, last - first)) for item in ring]
        whole = along[-1]
        if whole <= 0.0 or any(a >= b for a, b in zip(along, along[1:])):
            return False  # it folds back over itself
        beside = owners[_edge(ring[0], ring[-1])] - {index}
        if not beside:  # at an open edge, where it can simply go
            put(index, (), {name: [] for name in uv_maps})
            gone.add(index)
            return True
        if len(beside) != 1 or min(beside) in flat:
            return False
        other = min(beside)
        target = faces[other]
        middle, shares = list(ring[1:-1]), [value / whole for value in along[1:-1]]
        if set(middle) & set(target):
            return False
        start = next(item for item in range(len(target))
                     if {target[item], target[(item + 1) % len(target)]} == {ring[0], ring[-1]})
        if target[start] != ring[0]:
            middle.reverse()
            shares = [1.0 - share for share in reversed(shares)]
        turned = target[start:] + target[:start]  # begins with the long edge
        corners = (turned[0], *middle, *turned[1:])
        uvs = {}
        for name, every in uv_maps.items():
            old = every[other][start:] + every[other][:start]
            (u, v), (s, t) = old[0], old[1]
            uvs[name] = [old[0], *((u + (s - u) * share, v + (t - v) * share) for share in shares), *old[1:]]
        put(index, (), {name: [] for name in uv_maps})
        gone.add(index)
        if len(target) > 3 or any(owners[_edge(item, turned[2])] for item in middle):
            put(other, corners, uvs)
        else:  # a triangle becomes triangles
            for step in range(len(middle) + 1):
                put(other if not step else None, (corners[step], corners[step + 1], corners[-1]),
                    {name: [found[step], found[step + 1], found[-1]] for name, found in uvs.items()}, other)
        return True

    left = sorted(flat)
    flat = set(flat)
    while True:
        done = [index for index in left if melt(index)]
        if not done:
            break
        flat -= set(done)
        left = [index for index in left if index not in gone]
    if gone:
        kept = [index for index in range(len(faces)) if index not in gone]
        _rebuilt(mesh, list(mesh.vertices), [tuple(faces[index]) for index in kept],
                 {name: [uvs[index] for index in kept] for name, uvs in uv_maps.items()},
                 [sources[index] for index in kept])
    return len(gone)


def _drop_loose(mesh: MeshData) -> None:
    used = sorted(set().union(*mesh.faces)) if mesh.faces else []
    if len(used) == len(mesh.vertices):
        return
    place = {old: new for new, old in enumerate(used)}
    _rebuilt(mesh, [mesh.vertices[index] for index in used],
             [tuple(place[item] for item in face) for face in mesh.faces],
             {name: [list(face) for face in uvs] for name, uvs in mesh.uv_maps.items()}, range(len(mesh.faces)))


def _turn_over(mesh: MeshData, turned) -> None:
    turned = set(turned)
    _rebuilt(mesh, list(mesh.vertices),
             [face[::-1] if index in turned else face for index, face in enumerate(mesh.faces)],
             {name: [list(reversed(face)) if index in turned else list(face) for index, face in enumerate(uvs)]
              for name, uvs in mesh.uv_maps.items()}, range(len(mesh.faces)))


def repair(mesh: MeshData) -> dict[str, int]:
    """Mend everything of MENDED that needs no choice. Returns how much of each was mended.

    UVs, materials and smoothing groups stay with their polygons. The visible form does not change.
    """
    work = MeshData(list(mesh.vertices), list(mesh.faces),
                    {name: [list(face) for face in uvs] for name, uvs in mesh.uv_maps.items()},
                    mesh.active_uv_map, list(mesh.face_material_ids), list(mesh.face_smoothing))
    used = set().union(*mesh.faces) if mesh.faces else set()
    done, first = Counter(loose=len(mesh.vertices) - len(used)), None
    for _again in range(4):  # taking something out can bring something else to light
        points = np.asarray(work.vertices, dtype=np.float64).reshape(-1, 3)
        reach, uses = near(points), _edge_uses(work)
        spots = _spots(points, reach).tolist()
        flat = _without_size(points, work.faces, reach)
        first = flat if first is None else first
        spare, _other, sheets = _doubles(work, spots, uses, flat)
        joined = _joining(work, spots, uses, sheets, set(spare))
        leads = {lead for index, lead in enumerate(joined) if index != lead}
        if spare:
            _take_out(work, set(spare))
        if leads:
            _join(work, joined)
            flat = _without_size(points, work.faces, reach) if flat else flat
        melted = _melt(work, flat) if flat else 0
        _drop_loose(work)
        if not work.faces:
            raise SceneError("Nothing would be left of this model. Its polygons have no size")
        turned, _inside_out = _facing(work, range(len(work.vertices)), set())
        if turned:
            _turn_over(work, turned)
        done.update(seams=len(leads), doubled=len(spare), turned=len(turned))
        if not (spare or melted or first and leads):
            break
    if first:
        points = np.asarray(work.vertices, dtype=np.float64).reshape(-1, 3)
        done["flat"] = max(0, len(first) - len(_without_size(points, work.faces, near(points))))
    result = {kind: done[kind] for kind in MENDED if done[kind]}
    if result:
        _replace(mesh, work)
    return result


# -- holes --------------------------------------------------------------------

def _ring(mesh: MeshData, uses, edges) -> list[int]:
    """The points around a hole, in the direction its new polygon has to run."""
    following = {}
    for edge in edges:
        found = uses.get(_edge(*edge), ())
        if len(found) != 1:
            raise SceneError("These edges are not around a hole any more")
        start, end, _index = found[0]
        if end in following:
            raise SceneError("The polygons around this hole face different ways. Click Repair first")
        following[end] = start
    ring = [min(following)]
    while len(ring) <= len(following):
        there = following.get(ring[-1])
        if there is None:
            raise SceneError("This open edge does not go all the way around. Try Repair first")
        if there == ring[0]:
            break
        ring.append(there)
    if len(ring) != len(following) or len(ring) < 3:
        raise SceneError("This open edge does not go all the way around. Try Repair first")
    return ring


def _triangles(points: np.ndarray, taken: np.ndarray, thin: float) -> list[tuple[int, int, int]]:
    """Span a bent loop with the smallest surface. ``taken``: pairs that already have an edge."""
    count = len(points)
    heavy = 1e6 * float(np.ptp(points, axis=0).max()) ** 2 + 1.0
    cost, best = np.zeros((count, count)), np.zeros((count, count), dtype=int)
    for gap in range(2, count):
        for first in range(count - gap):
            last = first + gap
            middle = np.arange(first + 1, last)
            one, two = points[middle] - points[first], points[last] - points[middle]
            area = np.linalg.norm(np.cross(one, two), axis=1) / 2.0
            longest = np.maximum(np.maximum(np.linalg.norm(one, axis=1), np.linalg.norm(two, axis=1)),
                                 np.linalg.norm(points[last] - points[first]))
            total = area + cost[first, middle] + cost[middle, last] + heavy * (area <= thin * longest)
            pick = int(np.argmin(total))
            own = 0.0 if gap == count - 1 or not taken[first, last] else 1e3 * heavy
            cost[first, last], best[first, last] = total[pick] + own, middle[pick]
    if cost[0, count - 1] >= heavy:
        raise SceneError("This hole is too crooked to close by itself")
    result, waiting = [], [(0, count - 1)]
    while waiting:
        first, last = waiting.pop()
        if last - first > 1:
            middle = int(best[first, last])
            result.append((first, middle, last))
            waiting += [(first, middle), (middle, last)]
    return result


def close_hole(mesh: MeshData, edges) -> list[int]:
    """Close one hole: with one polygon when it is flat, else with triangles. Returns the new polygons."""
    uses = _edge_uses(mesh)
    ring = _ring(mesh, uses, edges)
    points = np.array([mesh.vertices[item] for item in ring], dtype=float)
    size = float(np.ptp(points, axis=0).max())
    normal = np.array(_area_normal([tuple(point) for point in (points - points[0]).tolist()]))
    length = float(np.linalg.norm(normal))
    if length > 1e-6 * size * size:
        normal /= length
        if float(np.abs((points - points[0]) @ normal).max()) <= max(1e-9, size * 1e-6) and len(ring) <= 1024:
            try:
                made = [mesh.fill_boundary([list(edge) for edge in edges])]
            except SceneError:
                made = None  # it crosses itself; triangles may still work
            if made:
                _look_like_neighbors(mesh, uses, ring, made)
                return made
    if len(ring) > MAX_CORNERS:
        raise SceneError(f"This hole is not flat and has more than {MAX_CORNERS} edges")
    taken = np.array([[_edge(a, b) in uses for b in ring] for a in ring])
    pieces = _triangles(points, taken, near(np.asarray(mesh.vertices, dtype=float)))
    way = normal if length > 1e-6 * size * size else np.eye(3)[2]
    side = np.cross(way, np.eye(3)[int(np.argmin(np.abs(way)))])
    side /= np.linalg.norm(side)
    flat = np.stack((points @ side, points @ np.cross(way, side)), axis=1)
    flat -= flat.min(axis=0)
    flat /= max(1e-30, float(flat.max()))
    places = [tuple(spot) for spot in flat.tolist()]
    count = len(mesh.faces)
    candidate = MeshData(
        list(mesh.vertices), list(mesh.faces) + [tuple(ring[item] for item in piece) for piece in pieces],
        {name: [list(face) for face in uvs] + [[places[item] for item in piece] for piece in pieces]
         for name, uvs in mesh.uv_maps.items()}, mesh.active_uv_map)
    candidate.validate()
    mesh._inherit_face_data(candidate)
    _replace(mesh, candidate)
    made = list(range(count, len(mesh.faces)))
    _look_like_neighbors(mesh, uses, ring, made)
    return made


def _look_like_neighbors(mesh: MeshData, uses, ring, made) -> None:
    """The material of most polygons around the hole, and their smoothing where the surface just goes on."""
    around = [uses[_edge(a, b)][0][2] for a, b in zip(ring, ring[1:] + ring[:1])]

    def way(faces):
        origin = mesh.vertices[ring[0]]
        total = np.sum([_area_normal([tuple(value - start for value, start in zip(mesh.vertices[item], origin))
                                      for item in mesh.faces[index]]) for index in faces], axis=0)
        return total / max(1e-30, float(np.linalg.norm(total)))

    beside = [way([index]) for index in around]
    goes_on = float(np.mean(np.array(beside) @ way(made))) > 0.7  # less than 45 degrees; the lid of a box is not
    for values, wanted in ((mesh.face_material_ids, True), (mesh.face_smoothing, goes_on)):
        if values and wanted:
            most = Counter(values[index] for index in around).most_common(1)[0][0]
            for index in made:
                values[index] = most


def close_holes(mesh: MeshData, holes) -> tuple[list[int], list[str]]:
    """Close several holes. Returns the new polygons, and for each hole that stayed open the reason."""
    made, reasons = [], []
    for edges in holes:
        try:
            made += close_hole(mesh, edges)
        except SceneError as exc:
            reasons.append(str(exc))
    return made, reasons
