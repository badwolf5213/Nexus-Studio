# SPDX-License-Identifier: GPL-2.0-or-later
"""Optimize, like ProOptimizer of 3ds Max: a modifier that leaves out polygons but keeps the form.

simplify.py does the work, step by step. The way down is remembered, so another percentage only has
to go on from the nearest step. The answer never depends on what was asked for before.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field
import hashlib
from itertools import chain
import math
import threading

import numpy as np

from .simplify import Simplifier, SimplifyError, count_triangles
from .smoothing import _welded

OPTIMIZE = {"optimize": {"keep": 50.0, "borders": True}}
LEAST = 0.1  # percent
_STEP = 0.8  # a new step is remembered when a fifth of the triangles is gone
_MOST_MODELS, _MOST_RESULTS = 2, 8


def optimize_problem(parameters) -> str | None:
    keep = parameters["keep"]
    if isinstance(keep, bool) or not isinstance(keep, (int, float)) or not math.isfinite(keep) or not LEAST <= keep <= 100.0:
        return f"Optimize can keep from {LEAST} to 100 percent"
    if type(parameters["borders"]) is not bool:
        return "Keep Open Edges must be on or off"
    return None


@dataclass
class _Way:
    """One model on its way down."""
    simple: Simplifier
    full: int
    steps: list = field(default_factory=list)  # (triangles, everything that changes), from many to few
    ended: bool = False  # the last step is as low as it goes

    def remember(self, share):
        simple = self.simple
        if self.steps and self.steps[-1][0] <= simple.count:
            return
        self.steps.append((simple.count, (simple.tri, simple.wedge, simple.owner, simple.slot, simple.quadrics.copy(),
                                          simple.weight.copy(), simple.random.bit_generator.state, share)))

    def go_to(self, target: int):
        simple = self.simple
        count, state = next(step for step in reversed(self.steps) if step[0] >= target or step is self.steps[0])
        simple.tri, simple.wedge, simple.owner, simple.slot, quadrics, weight, chance, share = state
        simple.quadrics, simple.weight = quadrics.copy(), weight.copy()
        simple.random.bit_generator.state = chance
        last = count == self.steps[-1][0]
        if last and self.ended:
            return
        while simple.count > target:
            if simple._round(target, share, 1.0):
                # Only a round that got to the target can have been cut short, so before that all is on the common way.
                if last and simple.count > target and simple.count <= _STEP * self.steps[-1][0]:
                    self.remember(share)
            elif share < 1.0:
                share = min(1.0, share * 2.5)
            else:
                if last:
                    self.remember(share)
                    self.ended = True
                break


_lock = threading.Lock()  # LOD models are made in the background
_ways: OrderedDict = OrderedDict()
_results: OrderedDict = OrderedDict()


def _name_of(mesh) -> bytes:
    """Equal for equal models."""
    made = hashlib.blake2b(digest_size=24)
    made.update(np.asarray(mesh.vertices, dtype=np.float64).tobytes())
    made.update(np.fromiter(map(len, mesh.faces), np.int64, len(mesh.faces)).tobytes())
    made.update(np.fromiter(chain.from_iterable(mesh.faces), np.int64).tobytes())
    for name, faces in mesh.uv_maps.items():
        made.update(repr(name).encode())
        made.update(np.array(list(chain.from_iterable(faces)), dtype=np.float64).tobytes())
    made.update(repr((mesh.active_uv_map, mesh.face_material_ids, mesh.face_smoothing)).encode())
    return made.digest()


def _way(name, mesh, borders: bool) -> _Way:
    key = name, borders
    found = _ways.get(key)
    if found is None:
        simple = Simplifier(mesh, every_map=True)
        if borders:
            _one, _two, sides = simple._sides()
            edges, uses = np.unique(sides, return_counts=True)
            for ends in (edges // len(simple.points), edges % len(simple.points)):
                simple.fixed[ends[uses == 1]] = True
        found = _ways[key] = _Way(simple, simple.count)
        found.remember(0.25)
        while len(_ways) > _MOST_MODELS:
            _ways.popitem(last=False)
    _ways.move_to_end(key)
    return found


def _with_whole_polygons(mesh, simple: Simplifier):
    """The result, where polygons that lost nothing have all their corners again instead of triangles."""
    from .scene import MeshData
    spots = _welded(np.asarray(mesh.vertices, dtype=float).reshape(-1, 3)).tolist()
    owner, tri, first = simple.owner, simple.tri, simple.first.tolist()
    order = np.argsort(owner, kind="stable")
    names, begin, counts = np.unique(owner[order], return_index=True, return_counts=True)
    tri, corners = tri[order].tolist(), simple.wedge[order]
    maps = {name: values[corners].tolist() for name, values in simple.maps.items()}
    faces, sources, uv_maps = [], [], {name: [] for name in maps}
    for index, start, count in zip(names.tolist(), begin.tolist(), counts.tolist()):
        face = mesh.faces[index]
        if len(face) > 3 and count == len(face) - 2:
            whole = [spots[item] for item in face]
            if len(set(whole)) == len(whole) and set(chain.from_iterable(tri[start:start + count])) == set(whole):
                faces.append(tuple(whole))
                sources.append(index)
                for name in maps:
                    uv_maps[name].append([tuple(uv) for uv in mesh.uv_maps[name][index]])
                continue
        for place in range(start, start + count):
            faces.append(tuple(tri[place]))
            sources.append(index)
            for name, values in maps.items():
                uv_maps[name].append([tuple(uv) for uv in values[place]])
    used = sorted(set(chain.from_iterable(faces)))
    number = {spot: new for new, spot in enumerate(used)}
    return MeshData([tuple(mesh.vertices[first[spot]]) for spot in used],
                    [tuple(number[spot] for spot in face) for face in faces], uv_maps, mesh.active_uv_map,
                    [mesh.face_material_ids[index] for index in sources] if mesh.face_material_ids else [],
                    [mesh.face_smoothing[index] for index in sources] if mesh.face_smoothing else [])


def optimized(mesh, parameters):
    """The model with about ``keep`` percent of its triangles, or as few as its form allows."""
    if parameters["keep"] >= 100.0 or not mesh.faces:
        return mesh
    with _lock:
        name = _name_of(mesh)
        key = name, float(parameters["keep"]), parameters["borders"]
        found = _results.get(key)
        if found is None:
            try:
                way = _way(name, mesh, parameters["borders"])
            except SimplifyError:
                return mesh  # no surface to work on
            target = max(1, round(way.full * parameters["keep"] / 100.0))
            if target >= way.full:
                return mesh
            way.go_to(target)
            found = _results[key] = _with_whole_polygons(mesh, way.simple)
            while len(_results) > _MOST_RESULTS:
                _results.popitem(last=False)
        _results.move_to_end(key)
        return type(mesh)(list(found.vertices), list(found.faces),  # modifiers above change what they get
                          {item: [list(face) for face in faces] for item, faces in found.uv_maps.items()},
                          found.active_uv_map, list(found.face_material_ids), list(found.face_smoothing))


def numbers(obj, modifier_id: str) -> tuple[int, int]:
    """Triangles that go into this Optimize, and that come out of it."""
    from dataclasses import replace
    index = next(index for index, item in enumerate(obj.modifiers) if item["id"] == modifier_id)
    before = replace(obj, modifiers=obj.modifiers[:index]).shown_mesh()
    return count_triangles(before), count_triangles(optimized(before, obj.modifiers[index]["parameters"]))
