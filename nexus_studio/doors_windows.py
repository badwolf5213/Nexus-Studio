# SPDX-License-Identifier: GPL-2.0-or-later
"""The geometry of doors and windows. Their settings are in shapes.py, their holes in walls.py.

Everything is built around the middle of the opening: X runs along the wall, Z up, and the front
looks along minus Y. A model is a list of closed pieces: the frame first, then each leaf or sash.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math

from .shapes import OPENINGS, SizeHandle

FRAME, LEAF, GLASS = "frame", "leaf", "glass"
UV_MAP = "UVMap"
_GAP = 0.003  # between a leaf and its frame
_PANE = 0.006


@dataclass
class Piece:
    hinge: tuple = (0.0, 0.0, 0.0)
    points: list = field(default_factory=list)
    faces: list = field(default_factory=list)
    uvs: list = field(default_factory=list)
    parts: list = field(default_factory=list)
    known: dict = field(default_factory=dict)

    def add(self, spots, part, layer=0):
        """Add a polygon, counterclockwise from outside. Pieces of one ``layer`` share their points."""
        numbers = []
        for spot in spots:
            key = (layer, *(round(value, 9) for value in spot))
            if key not in self.known:
                self.known[key] = len(self.points)
                self.points.append(tuple(map(float, spot)))
            numbers.append(self.known[key])
        a, b, c = spots[0], spots[1], spots[2]
        u, v = [b[i] - a[i] for i in range(3)], [c[i] - a[i] for i in range(3)]
        normal = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]]
        main = max(range(3), key=lambda axis: abs(normal[axis]))
        way = math.copysign(1.0, normal[main])
        self.faces.append(tuple(numbers))
        self.uvs.append([((way * y, z), (-way * x, z), (x, way * y))[main] for x, y, z in
                         (tuple(map(float, spot)) for spot in spots)])
        self.parts.append(part)

    def box(self, low, high, part, layer=0):
        (a, b, c), (x, y, z) = low, high
        for ring in (((a, b, c), (x, b, c), (x, b, z), (a, b, z)), ((x, y, c), (a, y, c), (a, y, z), (x, y, z)),
                     ((a, y, c), (a, b, c), (a, b, z), (a, y, z)), ((x, b, c), (x, y, c), (x, y, z), (x, b, z)),
                     ((a, b, z), (x, b, z), (x, y, z), (a, y, z)), ((a, y, c), (x, y, c), (x, b, c), (a, b, c))):
            self.add(ring, part, layer)

    def placed(self, move, flipped=False):
        """The same piece somewhere else. ``flipped`` when ``move`` mirrors it."""
        step = -1 if flipped else 1
        return Piece(tuple(map(float, move(0.0, 0.0, 0.0))), [tuple(map(float, move(*spot))) for spot in self.points],
                     [face[::step] for face in self.faces], [uv[::step] for uv in self.uvs], list(self.parts))


def frame(width, depth, height, wide, sill: bool) -> Piece:
    """A frame around the opening. A door has none at the bottom."""
    piece, x, z = Piece(), width / 2.0, height / 2.0
    front, back = -depth / 2.0, depth / 2.0
    low = wide if sill else 0.0
    outer = [(-x, -z), (-x, z), (x, z), (x, -z)]
    inner = [(wide - x, low - z), (wide - x, z - wide), (x - wide, z - wide), (x - wide, low - z)]
    for one in range(4 if sill else 3):
        two = (one + 1) % 4
        (a, b), (c, d), (e, f), (g, h) = outer[one], outer[two], inner[one], inner[two]
        piece.add([(e, front, f), (g, front, h), (c, front, d), (a, front, b)], FRAME)
        piece.add([(a, back, b), (c, back, d), (g, back, h), (e, back, f)], FRAME)
        piece.add([(a, front, b), (c, front, d), (c, back, d), (a, back, b)], FRAME)
        piece.add([(e, front, f), (e, back, f), (g, back, h), (g, front, h)], FRAME)
    if not sill:
        for a, b in ((-x, wide - x), (x - wide, x)):
            piece.add([(a, front, -z), (a, back, -z), (b, back, -z), (b, front, -z)], FRAME)
    return piece


def leaf(width, thick, height, rail, bar, across: int, up: int, glass: bool) -> Piece:
    """A door leaf or window sash from (0, 0, 0): rails around panels or panes of glass."""
    piece = Piece()
    if not across or not up:
        piece.box((0.0, 0.0, 0.0), (width, thick, height), LEAF)
        return piece

    def cuts(size, count):
        edge = min(rail, 0.4 * size)
        between = min(bar, 0.5 * (size - 2.0 * edge) / count)
        pane = (size - 2.0 * edge - (count - 1) * between) / count
        spots = [0.0]
        for index in range(count):
            spots += [edge + index * (pane + between), edge + index * (pane + between) + pane]
        return [*spots, size]

    xs, zs = cuts(width, across), cuts(height, up)
    for i, (a, b) in enumerate(zip(xs, xs[1:])):
        piece.add([(a, 0.0, height), (b, 0.0, height), (b, thick, height), (a, thick, height)], LEAF)
        piece.add([(a, thick, 0.0), (b, thick, 0.0), (b, 0.0, 0.0), (a, 0.0, 0.0)], LEAF)
        for k, (c, d) in enumerate(zip(zs, zs[1:])):
            near = [(a, 0.0, c), (b, 0.0, c), (b, 0.0, d), (a, 0.0, d)]
            far = [(x, thick, z) for x, _y, z in near]
            if not (i % 2 and k % 2):
                piece.add(near, LEAF)
                piece.add(far[::-1], LEAF)
                continue
            if glass:
                for one in range(4):
                    two = (one + 1) % 4
                    piece.add([near[one], near[two], far[two], far[one]], LEAF)
                pane = min(_PANE, thick / 2.0) / 2.0
                piece.box((a, thick / 2.0 - pane, c), (b, thick / 2.0 + pane, d), GLASS, layer=(i, k))
                continue
            inset, sink = min(0.02, 0.2 * (b - a), 0.2 * (d - c)), min(0.01, thick / 4.0)
            ring = [(a + inset, c + inset), (b - inset, c + inset), (b - inset, d - inset), (a + inset, d - inset)]
            for border, level, step in ((near, sink, 1), (far, thick - sink, -1)):
                low = [(x, level, z) for x, z in ring]
                for one in range(4):
                    two = (one + 1) % 4
                    piece.add([border[one], border[two], low[two], low[one]][::step], LEAF)
                piece.add(low[::step], LEAF)
    for c, d in zip(zs, zs[1:]):
        piece.add([(0.0, thick, c), (0.0, 0.0, c), (0.0, 0.0, d), (0.0, thick, d)], LEAF)
        piece.add([(width, 0.0, c), (width, thick, c), (width, thick, d), (width, 0.0, d)], LEAF)
    return piece


def pieces(kind: str, s) -> list[Piece]:
    """The frame and every leaf, in place."""
    window = kind.endswith("window")
    width, depth, height, wide = s["width"], s["depth"], s["height"], s["frame"]
    made = [frame(width, depth, height, wide, window)]
    if kind == "doorway":
        return made
    thick = s["leaf"]
    left, right = wide - width / 2.0 + _GAP, width / 2.0 - wide - _GAP
    low, top = (wide if window else 0.0) - height / 2.0 + _GAP, height / 2.0 - wide - _GAP
    room, tall = right - left, top - low
    bar = 0.6 * s["rail"] if window else s["rail"]
    glass = window or s["glass"]

    def one(size, high=tall):
        return leaf(size, thick, high, s["rail"], bar, s["panels_across"], s["panels_up"], glass)

    if kind == "fixed_window":
        made.append(one(room).placed(lambda x, y, z: (left + x, y - thick / 2.0, low + z)))
    elif kind in ("pivot_door", "casement_window"):
        turn, out, back = math.radians(s["open"]), -depth / 2.0, -1.0 if s["swing"] else 1.0
        cos, sin = math.cos(turn), math.sin(turn)
        ends = (False, True) if s["double"] else (s["hinge"],)
        size = (room - _GAP) / 2.0 if s["double"] else room
        for far in ends:
            side, start = (-1.0, right) if far else (1.0, left)
            made.append(one(size).placed(lambda x, y, z, side=side, start=start: (
                start + side * (x * cos + y * sin), back * (out + y * cos - x * sin), low + z), far != s["swing"]))
    elif kind == "bifold_door":
        turn, size = math.radians(s["open"]), (room - 3 * _GAP) / 4.0 if s["double"] else (room - _GAP) / 2.0
        cos, sin, back = math.cos(turn), math.sin(turn), -1.0 if s["swing"] else 1.0
        for far in (False, True) if s["double"] else (s["hinge"],):
            side, start = (-1.0, right) if far else (1.0, left)
            for second in (False, True):
                # the leaves fold with their backs together; the track runs along their backs
                begin = thick * sin + ((2.0 * size + _GAP) * cos if second else 0.0)
                lean = -1.0 if second else 1.0

                def move(x, y, z, side=side, start=start, begin=begin, lean=lean):
                    away = thick - y  # in front of the back
                    return (start + side * (begin + lean * (x * cos - away * sin)),
                            back * (thick / 2.0 - x * sin - away * cos), low + z)

                made.append(one(size).placed(move, (far != second) != s["swing"]))
    elif kind == "awning_window":
        turn, up = math.radians(s["open"]), -1.0 if s["hinge"] else 1.0
        cos, sin, back = math.cos(turn), math.sin(turn), -1.0 if s["swing"] else 1.0
        end = low if s["hinge"] else top

        def move(x, y, z):  # hung from the top; mirrored when it stands on its hinge
            down = tall - z
            return left + x, back * (y * cos - down * sin - depth / 2.0), end - up * (down * cos + y * sin)

        piece = one(room).placed(move, s["hinge"] != s["swing"])
        piece.hinge = (0.0, back * -depth / 2.0, end)
        made.append(piece)
    elif kind == "pivoted_window":
        turn, middle = math.radians(s["open"]), (low + top) / 2.0
        cos, sin = math.cos(turn), math.sin(turn)

        def move(x, y, z):
            x, y, z = x - room / 2.0, y - thick / 2.0, z - tall / 2.0
            if s["flat"]:
                return x, y * cos + z * sin, middle + z * cos - y * sin
            return x * cos + y * sin, y * cos - x * sin, middle + z

        piece = one(room).placed(move)
        piece.hinge = (0.0, 0.0, middle)
        made.append(piece)
    else:  # sliding: one leaf in front of the other
        share, over, gap = s["open"] / 100.0, min(s["rail"], 0.2 * room), 0.0005
        flat = kind == "sliding_window" and s["hung"]
        over = min(s["rail"], 0.2 * (tall if flat else room))
        size = ((tall if flat else room) + over) / 2.0
        travel = (tall if flat else room) - size
        for moving in (False, True):
            away = (0.0 if moving else travel) if s["hinge"] else (travel if moving else 0.0)
            if moving:
                away += travel * share * (1.0 if s["hinge"] else -1.0)
            deep = -gap - thick if moving != s["swing"] else gap
            made.append((one(room, size) if flat else one(size)).placed(
                (lambda x, y, z, away=away, deep=deep: (left + x, deep + y, low + away + z)) if flat else
                (lambda x, y, z, away=away, deep=deep: (left + away + x, deep + y, low + z))))
    return made


def geometry(kind: str, s):
    """(points, faces, texture corners, part of every polygon) of the whole model."""
    points, faces, uvs, parts = [], [], [], []
    for piece in pieces(kind, s):
        start = len(points)
        points += piece.points
        faces += [tuple(start + index for index in face) for face in piece.faces]
        uvs += piece.uvs
        parts += piece.parts
    return points, faces, uvs, parts


def glass_material(scene) -> str:
    """The see-through material for panes, made once for each project."""
    from .scene import Material
    for item, material in scene.materials.items():
        if material.name == "Glass":
            return item
    return scene.add_material(Material(name="Glass", diffuse_color=(0.72, 0.86, 0.93, 0.35))).id


def add(scene, kind: str, name: str, s):
    from .scene import MeshData
    points, faces, uvs, parts = geometry(kind, s)
    glass = glass_material(scene) if GLASS in parts else None
    obj = scene._add_object(name, MeshData(points, faces, {UV_MAP: uvs}, UV_MAP,
                                           [glass if part == GLASS else None for part in parts] if glass else []), (kind, s))
    obj.mesh.face_smoothing = [0] * len(faces)
    obj.opening = [s["width"], s["depth"], s["height"]]
    return obj


def refit(scene, obj, made, kind: str, before) -> bool:
    """Give a door or window with new settings the materials and textures it had. True if its UV map had to go."""
    mesh, new = obj.mesh, made.mesh
    _points, _faces, uvs, parts = geometry(kind, before)
    now = geometry(kind, made.shape["settings"])[3]
    chosen = {}
    for part, name in zip(parts, mesh.face_material_ids):
        chosen.setdefault(part, name)
    if GLASS in now and GLASS not in chosen:
        chosen[GLASS] = glass_material(scene)
    new.face_material_ids = [chosen.get(part) for part in now] if any(chosen.values()) else []
    if mesh.faces == new.faces and mesh.face_smoothing:
        new.face_smoothing = mesh.face_smoothing
    if mesh.uv_maps == {UV_MAP: uvs} or not mesh.uv_maps:
        return False
    if mesh.faces == new.faces:  # laid out by hand
        new.uv_maps, new.active_uv_map = mesh.uv_maps, mesh.active_uv_map
        return False
    return True


def separate_leaves(scene, object_id: str) -> list[str]:
    """Make every leaf an object of its own, linked to the frame, with its pivot on the hinge."""
    import numpy as np

    from .pivots import pivot_matrix
    from .scene import MeshData, SceneError
    from .soft_selection import world_points
    obj, shape = scene._object(object_id), scene.shape_settings(object_id)
    found = pieces(*shape) if shape is not None and shape[0] in OPENINGS else []
    if len(found) < 2:
        raise SceneError(f"{obj.name} has no leaves that can become separate objects")
    if obj.modifiers:
        raise SceneError(f"{obj.name} has modifiers. Collapse them first")
    mesh, matrix, made = obj.mesh, pivot_matrix(obj), []

    def cut(corner, polygon, piece, away=(0.0, 0.0, 0.0)):
        rows = slice(polygon, polygon + len(piece.faces))
        points = np.array(mesh.vertices[corner:corner + len(piece.points)], dtype=float) - away
        return MeshData(list(map(tuple, points.tolist())),
                        [tuple(index - corner for index in face) for face in mesh.faces[rows]],
                        {name: list(uvs[rows]) for name, uvs in mesh.uv_maps.items()}, mesh.active_uv_map,
                        mesh.face_material_ids[rows], mesh.face_smoothing[rows])

    corner, polygon = len(found[0].points), len(found[0].faces)
    for number, piece in enumerate(found[1:], 1):
        hinge = np.array(world_points(matrix, [piece.hinge]))[0]
        word = "Sash" if shape[0].endswith("window") else "Leaf"
        part = scene._add_object(f"{obj.name[:490]} {word}" + (f" {number}" if len(found) > 2 else ""),
                                 cut(corner, polygon, piece, hinge))
        part.position, part.parent_id = tuple(hinge.tolist()), object_id
        part.material_id, part.layer = obj.material_id, obj.layer
        made.append(part.id)
        corner, polygon = corner + len(piece.points), polygon + len(piece.faces)
    obj.mesh = cut(0, 0, found[0])
    scene.set_object_selection([object_id], object_id)
    return made


def _still_side(s) -> float:
    """The side away from the edge that opens, where squares are not in its way."""
    return 1.0 if s.get("hinge") and not s.get("double") else -1.0


def slide_handle(s) -> SizeHandle:
    """The square that moves a door or window along its wall."""
    return SizeHandle("slide", "Slide", (_still_side(s) * s["width"] / 4.0, -s["depth"] / 2.0, 0.0), (1.0, 0.0, 0.0), 0.0)


def handles(kind: str, s) -> tuple[SizeHandle, ...]:
    """Spots to drag: the size, and the leaf itself to open it."""
    front = -s["depth"] / 2.0
    side = _still_side(s)
    found = [SizeHandle("width", "Width", (side * s["width"] / 2.0, front, 0.3 * s["height"]), (side, 0.0, 0.0), 2.0),
             SizeHandle("height", "Height", (side * s["width"] / 4.0, front, s["height"] / 2.0), (0.0, 0.0, 1.0), 1.0)]
    if "open" not in s:
        return tuple(found)
    high = next(item.high for item in OPENINGS[kind] if item.key == "open")
    # The edge that moves, found by opening it a little further.
    step = 0.5 if s["open"] < high - 1.0 else -0.5
    number = 2 if kind.startswith("sliding") else 1
    one, two = (pieces(kind, {**s, "open": value})[number] for value in (s["open"], s["open"] + step))
    travels = [math.dist(a, b) for a, b in zip(one.points, two.points)]
    most = max(travels)
    lead = max(range(len(travels)), key=lambda index: travels[index] >= most - 1e-6)
    leading = [two.points[lead][axis] - one.points[lead][axis] for axis in range(3)]
    ends = [index for index, (a, b) in enumerate(zip(one.points, two.points))
            if math.dist([b[axis] - a[axis] for axis in range(3)], leading) <= 0.02 * most]
    place = tuple(sum(one.points[index][axis] for index in ends) / len(ends) for axis in range(3))
    way = tuple(sum(two.points[index][axis] - one.points[index][axis] for index in ends) / len(ends) for axis in range(3))
    length = math.hypot(*way)
    if length > 1e-9:
        sign = math.copysign(1.0, step)
        found.append(SizeHandle("open", "Open", place, tuple(sign * part / length for part in way), abs(step) / length))
    return tuple(found)
