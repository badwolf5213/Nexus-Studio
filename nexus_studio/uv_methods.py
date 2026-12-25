# SPDX-License-Identifier: GPL-2.0-or-later
"""The ways to lay a model out flat, with the names of Unwrap UVW in 3ds Max.

Flatten Mapping and cutting along seams are in uv_unwrap.py. Here are Unfold Mapping (walk to the
closest or the farthest face), Normal Mapping (Box, Box No Top, Back/Front, Left/Right, Top/Bottom,
Diamond), and Front, Back and Sides for text, signs and other shapes with a front and a thickness.

Max lets pieces lie on top of each other here. Nexus does not, because a shadow map or a painted
texture needs its own place for every polygon.
"""

from __future__ import annotations

from collections import defaultdict
import heapq
import math

import numpy as np

from .smoothing import FaceLayout, face_normals
from .uv_unwrap import (MOST_FACES, Cancelled, Piece, UnwrapError, _areas, _extra_cuts, _joined, _key, _laid,
                        _packed, _quiet, _upright, by_direction, edge_uses, pieces_of, touching, unwrap)

METHODS = (
    ("auto", "Automatic", "Nexus looks at the model and chooses. Text and signs get Front, Back and Sides, the rest Flatten"),
    ("sides", "Front, Back and Sides", "For text, signs and logos. The whole front together, the whole back together, "
                                       "and the sides as straight strips"),
    ("walk_closest", "Walk to closest face", "Unfolds the model like a paper cutout, first over the edges that bend least. "
                                             "Good for boxes, furniture and buildings"),
    ("walk_farthest", "Walk to farthest face", "Unfolds the model like a paper cutout, first over the edges that bend most. "
                                               "Try it when closest gives a poor result"),
    ("box", "Box", "Looks at the model from six sides: front, back, left, right, top and bottom"),
    ("box_no_top", "Box No Top", "The four sides get nearly all the room. Top and bottom lie small at the bottom"),
    ("back_front", "Back/Front", "Two halves, seen from the front and from the back"),
    ("left_right", "Left/Right", "Two halves, seen from the left and from the right"),
    ("top_bottom", "Top/Bottom", "Two halves, seen from above and from below"),
    ("diamond", "Diamond", "Four quarters around the model, for balls and other round shapes"),
    ("flatten", "Flatten", "Starts a new piece wherever the surface turns more than the Face angle"),
)
FRONT, BACK, LEFT, RIGHT = (0.0, -1.0, 0.0), (0.0, 1.0, 0.0), (-1.0, 0.0, 0.0), (1.0, 0.0, 0.0)
TOP, BOTTOM = (0.0, 0.0, 1.0), (0.0, 0.0, -1.0)
_VIEWS = {"box": (FRONT, RIGHT, BACK, LEFT, TOP, BOTTOM), "box_no_top": (FRONT, RIGHT, BACK, LEFT, TOP, BOTTOM),
          "back_front": (FRONT, BACK), "left_right": (LEFT, RIGHT), "top_bottom": (TOP, BOTTOM),
          "diamond": ((1.0, -1.0, 0.0), (1.0, 1.0, 0.0), (-1.0, 1.0, 0.0), (-1.0, -1.0, 0.0))}
_STEEP = 0.008  # polygons seen this much from the side would be squashed to a line
_SMALL = 0.15  # the size of the top and bottom in Box No Top


def _frame(normal, up=None) -> tuple[np.ndarray, np.ndarray]:
    """(right, up) as somebody sees them who looks at a surface from the outside."""
    normal = np.asarray(normal, dtype=float)
    if up is None:
        up = np.array(BACK if abs(normal[2]) > 0.7 else TOP)
    up = up - normal * float(up @ normal)
    length = float(np.linalg.norm(up))
    if length < 1e-9:
        return _frame(normal, np.eye(3)[int(np.argmin(np.abs(normal)))])
    up = up / length
    return np.cross(up, normal), up


class _Taken:
    """Triangles that lie in the plane already, to find out whether another one would cover them."""

    def __init__(self, cell: float):
        self.cell, self.cells, self.large = max(cell, 1e-12), defaultdict(list), []
        self.triangles, self.numbers = np.zeros((64, 3, 2)), 0

    def _places(self, triangle):
        low = np.floor(triangle.min(axis=0) / self.cell).astype(int)
        high = np.floor(triangle.max(axis=0) / self.cell).astype(int)
        if (high[0] - low[0] + 1) * (high[1] - low[1] + 1) > 256:
            return None
        return [(x, y) for x in range(low[0], high[0] + 1) for y in range(low[1], high[1] + 1)]

    def add(self, triangles):
        for triangle in triangles:
            if self.numbers == len(self.triangles):
                self.triangles = np.concatenate((self.triangles, np.zeros_like(self.triangles)))
            self.triangles[self.numbers] = triangle
            places = self._places(triangle)
            for place in places or ():
                self.cells[place].append(self.numbers)
            if places is None:
                self.large.append(self.numbers)
            self.numbers += 1

    def covers(self, triangles) -> bool:
        for triangle in triangles:
            places = self._places(triangle)
            if places is None:
                near = np.arange(self.numbers)
            else:
                near = np.array(sorted({item for place in places for item in self.cells.get(place, ())}
                                       | set(self.large)), dtype=np.intp)
            if len(near) and _overlap(triangle, self.triangles[near]):
                return True
        return False


def _overlap(one, others) -> bool:
    """Whether a triangle covers part of any of the others. Touching does not count."""
    size = float(np.ptp(one, axis=0).max())
    apart = np.zeros(len(others), dtype=bool)
    sides = np.roll(one, -1, axis=0) - one
    lengths = np.linalg.norm(sides, axis=1)
    for side, length in zip(sides, lengths):
        if length > 1e-12:
            way = np.array((-side[1], side[0])) / length
            mine, theirs = one @ way, others @ way
            slack = 1e-5 * size
            apart |= (theirs.min(axis=1) >= mine.max() - slack) | (theirs.max(axis=1) <= mine.min() + slack)
    sides = np.roll(others, -1, axis=1) - others
    lengths = np.linalg.norm(sides, axis=2)
    ways = np.stack((-sides[..., 1], sides[..., 0]), axis=2) / np.maximum(lengths, 1e-12)[..., None]
    mine = np.einsum("nkd,cd->nkc", ways, one)
    theirs = np.einsum("nkd,ncd->nkc", ways, others)
    slack = 1e-5 * size
    apart |= ((theirs.min(axis=2) >= mine.max(axis=2) - slack)
              | (theirs.max(axis=2) <= mine.min(axis=2) + slack)).any(axis=1)
    return not bool(apart.all())


class _Model:
    def __init__(self, mesh, seams, check):
        self.check = check
        self.points = np.array(mesh.vertices, dtype=float).reshape(-1, 3)
        self.faces, number = touching(mesh)
        layout = FaceLayout(self.faces)
        self.uses = edge_uses(self.faces)
        self.seams = {_key(number[one], number[two]) for one, two in seams}
        self.normals, self.areas = face_normals(self.points, layout), _areas(self.points, layout)
        self._cut = {}
        self.cell = 2.0 * math.sqrt(max(float(np.median(self.areas)), 1e-6 * float(self.areas.mean()), 1e-24))

    def triangles(self, index) -> np.ndarray:
        """The corners of a polygon cut into triangles."""
        count = len(self.faces[index])
        if count == 3:
            return np.array([(0, 1, 2)])
        if index not in self._cut:
            from .gpu_viewport import _polygon_triangles
            self._cut[index] = np.array(_polygon_triangles(self.points[list(self.faces[index])]), dtype=np.intp).reshape(-1, 3)
        return self._cut[index]

    def flat(self, index, z) -> np.ndarray:
        """Those triangles in the plane, without the ones that have no size."""
        spots = np.stack((z.real, z.imag), axis=1)[self.triangles(index)]
        one, two = spots[:, 1] - spots[:, 0], spots[:, 2] - spots[:, 0]
        return spots[np.abs(one[:, 0] * two[:, 1] - one[:, 1] * two[:, 0]) > 1e-9 * self.cell ** 2]

    def seen(self, index, frame) -> np.ndarray:
        spots = self.points[list(self.faces[index])]
        return spots @ frame[0] + 1j * (spots @ frame[1])


def _walk(model, group, farthest=False, up=None) -> list[dict]:
    """Unfold polygons like paper: [{polygon: its corners in the plane}], one for every piece.

    A polygon that would cover another one is left for the next piece.
    """
    left, pieces = set(group), []
    order = sorted(group, key=lambda index: (-model.areas[index], index))
    for seed in order:
        if seed not in left:
            continue
        left.discard(seed)
        first = model.seen(seed, _frame(model.normals[seed], up))
        placed, taken, waiting = {seed: first}, _Taken(model.cell), []
        taken.add(model.flat(seed, first))

        def look(index):
            face = model.faces[index]
            for corner, start in enumerate(face):
                end = face[(corner + 1) % len(face)]
                edge = _key(start, end)
                places = model.uses[edge]
                if len(places) != 2 or edge in model.seams or not _joined(model.faces, places):
                    continue
                other, at = places[1] if places[0] == (index, corner) else places[0]
                if other in left:
                    bend = 1.0 - float(model.normals[index] @ model.normals[other])
                    length = float(np.linalg.norm(model.points[start] - model.points[end]))
                    heapq.heappush(waiting, (-round(bend, 6) if farthest else round(bend, 6), -length, other, at, index, corner))

        look(seed)
        while waiting:
            model.check()
            *_order, other, at, index, corner = heapq.heappop(waiting)
            if other not in left:
                continue
            here, face = placed[index], model.faces[other]
            own = model.seen(other, _frame(model.normals[other]))
            a, b = here[corner], here[(corner + 1) % len(here)]  # the neighbor walks this edge from b to a
            turn = (a - b) * np.conj(own[(at + 1) % len(face)] - own[at])
            z = b + (own - own[at]) * (turn / abs(turn) if abs(turn) > 1e-30 else 1.0)
            triangles = model.flat(other, z)
            if taken.covers(triangles):
                continue
            left.discard(other)
            placed[other] = z
            taken.add(triangles)
            look(other)
        pieces.append(placed)
    return pieces


def _sheets(model, group, frame) -> tuple[list[dict], list[dict]]:
    """Polygons as they are seen from one side: (sheets, parts that had to be unfolded).

    Parts keep their places next to each other, so a word stays a word. A part that would cover
    another one goes to a sheet of its own.
    """
    cuts = {edge for edge, places in model.uses.items() if len(places) != 2}
    sheets, unfolded = [], []
    for part in sorted(pieces_of(model.faces, cuts, model.uses, group), key=lambda part: -float(model.areas[part].sum())):
        model.check()
        placed = {index: model.seen(index, frame) for index in part}
        own, folded = _Taken(model.cell), False
        level = np.concatenate([model.points[list(model.faces[index])] for index in part]) @ np.cross(*frame)
        if np.ptp(level) > 1e-6 * model.cell:
            for index, z in placed.items():
                triangles = model.flat(index, z)
                if own.covers(triangles):
                    folded = True
                    break
                own.add(triangles)
        if folded:
            unfolded += _walk(model, part)
            continue
        z = np.concatenate(list(placed.values()))
        box = z.real.min(), z.real.max(), z.imag.min(), z.imag.max()
        shapes = None
        for sheet in sheets:
            near = any(box[0] < other[1] and other[0] < box[1] and box[2] < other[3] and other[2] < box[3]
                       for other in sheet["boxes"])
            if near:
                shapes = shapes or [model.flat(index, spots) for index, spots in placed.items()]
                if any(sheet["taken"].covers(triangles) for triangles in shapes):
                    continue
            break
        else:
            sheet = {"faces": {}, "boxes": [], "taken": _Taken(model.cell)}
            sheets.append(sheet)
        sheet["faces"].update(placed)
        sheet["boxes"].append(box)
        for index, spots in placed.items():
            sheet["taken"].add(model.flat(index, spots))
    return [sheet["faces"] for sheet in sheets], unfolded


# -- one below the other ---------------------------------------------------------

class _Strip:
    """A long piece that may be cut across into several rows."""

    def __init__(self, faces: dict):
        self.faces = faces
        order = sorted(faces, key=lambda index: float(faces[index].real.min() + faces[index].real.max()))
        self.order = order
        self.low = np.array([faces[index].real.min() for index in order])
        self.high = np.array([faces[index].real.max() for index in order])
        self.tall = float(np.ptp(np.concatenate(list(faces.values())).imag))

    def rows(self, width) -> list[tuple[int, int]] | None:
        if float((self.high - self.low).max()) > width:
            return None
        found, start = [], 0
        while start < len(self.order):
            left = np.minimum.accumulate(self.low[start:])
            right = np.maximum.accumulate(self.high[start:])
            count = int(np.searchsorted(right - left, width * (1.0 + 1e-9), side="right"))
            found.append((start, start + max(count, 1)))
            start += max(count, 1)
        return found


def _arranged(sheets, strips, padding) -> list[dict]:
    """Everything in the texture square at one scale: the sheets from the top down in their order, then the strips."""
    def size(faces):
        z = np.concatenate(list(faces.values()))
        return float(np.ptp(z.real)), float(np.ptp(z.imag))

    strips = [_Strip(faces) for faces in strips]
    sizes = [size(faces) for faces in sheets]
    padding = min(padding, 0.2 / math.sqrt(max(1, len(sheets) + len(strips))))
    inner = 1.0 - 2.0 * padding
    widest = max([max(pair) for pair in sizes] + [float((strip.high - strip.low).max()) for strip in strips]
                 + [strip.tall for strip in strips])
    if widest <= 1e-15:
        raise UnwrapError("This model has no surface to lay flat")

    def place(side):
        items = [(width, height, number, None) for number, (width, height) in enumerate(sizes)]
        cut = []
        for number, strip in enumerate(strips):
            rows = strip.rows(side * inner)
            if rows is None:
                return None
            for start, end in rows:
                cut.append((float(strip.high[start:end].max() - strip.low[start:end].min()), strip.tall, number, (start, end)))
        items += sorted(cut, key=lambda item: (-item[1], -item[0], item[2], item[3]))
        gap, shelves, found, below = side * padding, [], [], 0.0
        for width, height, number, rows in items:
            for shelf in shelves:
                if height <= shelf[1] * (1.0 + 1e-9) and shelf[2] + width <= side * inner * (1.0 + 1e-9):
                    break
            else:
                shelf = [below, height, 0.0]
                shelves.append(shelf)
                below += height + gap
            found.append((number, rows, shelf[2], shelf[0]))
            shelf[2] += width + gap
        return found if below - gap <= side * inner * (1.0 + 1e-9) else None

    side = widest / inner
    for _ in range(600):
        found = place(side)
        if found is not None:
            break
        side *= 1.02
    else:
        raise UnwrapError("The pieces do not fit into the texture square")
    result = []
    for number, rows, x, y in found:
        faces = sheets[number] if rows is None else {
            index: strips[number].faces[index] for index in strips[number].order[slice(*rows)]}
        z = np.concatenate(list(faces.values()))
        corner = z.real.min() + 1j * z.imag.max()
        result.append({index: (spots - corner + x - 1j * y) / side + padding + 1j * (1.0 - padding)
                       for index, spots in faces.items()})
    return result


# -- the methods ---------------------------------------------------------------------

def front_of(model) -> tuple[np.ndarray, float, float]:
    """(where a shape with a thickness faces, the share of front and back, the share that is neither they nor sides)."""
    whole = max(float(model.areas.sum()), 1e-30)
    choices = [np.array(way) for way in (FRONT, TOP, RIGHT)]
    choices += [model.normals[index] for index in np.argsort(-model.areas, kind="stable")[:4].tolist()]
    best = None
    for way in choices:
        length = float(np.linalg.norm(way))
        if length < 0.5:
            continue
        way = way / length
        lean = np.abs(model.normals @ way)
        flat = float(model.areas[lean > 0.985].sum()) / whole
        rest = float(model.areas[(lean <= 0.985) & (lean > 0.17)].sum()) / whole
        score = flat - 2.0 * rest
        if best is None or score > best[0] + 1e-6:
            best = score, way, flat, rest
    _score, way, flat, rest = best
    axis = int(np.argmax(np.abs(way)))  # text stands facing the front, or lies facing up
    if (way[axis] > 0.0) == (axis == 1):
        way = -way
    return way, flat, rest


def _sides(model, way):
    lean = model.normals @ way
    front, back = np.flatnonzero(lean > 0.5).tolist(), np.flatnonzero(lean < -0.5).tolist()
    around = np.flatnonzero(np.abs(lean) <= 0.5).tolist()
    sheets, strips = [], []
    for group, facing in ((front, way), (back, -way)):
        if group:
            made, loose = _sheets(model, group, _frame(facing))
            sheets += made
            strips += loose
    return sheets, strips + _walk(model, around, up=way)


def _views(model, method):
    ways = np.array(_VIEWS[method])
    ways /= np.linalg.norm(ways, axis=1)[:, None]
    lean = np.round(model.normals @ ways.T, 9)
    owner = np.argmax(lean, axis=1)
    steep = (lean.max(axis=1) < _STEEP) & (method != "diamond")
    sheets, small, loose = [], [], []
    for number, way in enumerate(ways):
        group = np.flatnonzero((owner == number) & ~steep).tolist()
        if group:
            made, unfolded = _sheets(model, group, _frame(way))
            (small if method == "box_no_top" and abs(way[2]) > 0.5 else sheets).extend(made)
            loose += unfolded
    small = [{index: z * _SMALL for index, z in faces.items()} for faces in small]
    return sheets + small, loose + _walk(model, np.flatnonzero(steep).tolist())


def _quarters(model):
    """Diamond: every quarter is evened out, so a ball does not get squashed at its borders."""
    ways = np.array(_VIEWS["diamond"]) / math.sqrt(2.0)
    owner = np.argmax(np.round(model.normals @ ways.T, 9), axis=1)
    cuts = model.seams | {edge for edge, places in model.uses.items() if len(places) != 2}
    sheets, folded = [], 0
    for number, way in enumerate(ways):
        for group in pieces_of(model.faces, cuts, model.uses, np.flatnonzero(owner == number).tolist()):
            model.check()
            piece = Piece(model.points, model.faces, group, cuts)
            if not piece.is_disk:
                piece = Piece(model.points, model.faces, group,
                              cuts | _extra_cuts(model.points, model.faces, piece, model.normals))
            z, clean = _laid(piece, model.normals, model.check)
            folded += not clean
            right, up = _frame(way)
            seen = piece.points @ right + 1j * (piece.points @ up)
            turn = np.sum((seen - seen.mean()) * np.conj(z - z.mean()))
            z = z * (turn / abs(turn)) if abs(turn) > 1e-30 else z
            sheets.append({index: z[face] for index, face in zip(piece.group, piece.faces)})
    return sheets, folded


def lay_out(mesh, method: str = "auto", seams=(), *, angle: float = 60.0, padding: float = 0.01, progress=_quiet,
            cancelled=lambda: False):
    """Lay the whole model out with one of METHODS.

    Returns (UV corners of every polygon, {"pieces", "added", "folded", "method"}). A front counts as
    one piece, however many letters it has.
    """
    if method not in {name for name, _label, _tip in METHODS}:
        raise UnwrapError("Choose one of the unwrap methods")

    def flatten():
        made, facts = unwrap(mesh, seams, automatic=True, angle=angle, padding=padding, progress=progress, cancelled=cancelled)
        return made, {**facts, "method": "flatten"}

    if method == "flatten" or not mesh.faces or len(mesh.faces) > MOST_FACES:  # it also says what is wrong
        return flatten()

    def check():
        if cancelled():
            raise Cancelled()

    progress(0.05, "Looking at the model")
    model, folded = _Model(mesh, seams, check), 0
    if method == "auto":
        way, flat, rest = front_of(model)
        if flat < 0.2 or rest > 0.1:
            return flatten()
        pieces = by_direction(model.points, model.faces, model.normals, model.areas, angle, model.seams, model.uses, check)
        if len(pieces) <= 8:  # a plain box or pillar is fine as it is
            return flatten()
        method = "sides"
    progress(0.2, "Laying the pieces flat")
    if method == "sides":
        sheets, strips = _sides(model, front_of(model)[0])
    elif method == "diamond":
        (sheets, folded), strips = _quarters(model), []
    elif method in _VIEWS:
        sheets, strips = _views(model, method)
    else:
        sheets, strips = [], _walk(model, range(len(model.faces)), method == "walk_farthest")
    progress(0.9, "Packing the pieces")
    if method.startswith("walk"):
        placed = _packed_walk(model, strips, padding)
    else:
        placed = _arranged(sheets, strips, padding)
    result = [None] * len(model.faces)
    for faces in placed:
        for index, z in faces.items():
            result[index] = [(float(spot.real), float(spot.imag)) for spot in z]
    progress(1.0, "Done")
    return result, {"pieces": len(placed), "added": 0, "folded": folded, "method": method}


def _packed_walk(model, pieces, padding) -> list[dict]:
    laid, borders = [], []
    for faces in pieces:
        start = np.concatenate(list(faces.values()))
        end = np.concatenate([np.roll(z, -1) for z in faces.values()])
        z = _upright(start, end - start)
        after = np.concatenate([np.roll(np.arange(len(own)), -1) + at for own, at in zip(
            faces.values(), np.cumsum([0, *(len(own) for own in faces.values())]))])
        laid.append(z)
        borders.append((np.arange(len(z)), after))
    found = []
    for faces, z in zip(pieces, _packed(laid, borders, padding)):
        at, made = 0, {}
        for index, own in faces.items():
            made[index] = z[at:at + len(own)]
            at += len(own)
        found.append(made)
    return found
