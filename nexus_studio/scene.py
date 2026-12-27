# SPDX-License-Identifier: GPL-2.0-or-later
"""Small Blender-free scene model for the Nexus standalone foundation."""

from __future__ import annotations

import copy
from collections import defaultdict
from dataclasses import dataclass, field, replace
import hashlib
from itertools import chain, zip_longest
import json
import math
from math import isfinite
from operator import is_
import re
from typing import Any, Mapping
import uuid

from .rigging import (
    Bone, ColladaSkinControllerData, RiggingError, Skeleton, SkinBinding, UnresolvedSkinData,
    collada_bind_pose_report, deformed_vertices,
)
from .animation import AnimationClip, AnimationCurve, AnimationError, AnimationKeyframe
from .avatar_rig import create_classic_skeleton
from .creases import as_list, follow, real_creases
from .deforms import DEFAULTS as DEFORMS, deformed, settings_problem as deform_problem
from .edit_levels import DEFAULTS as EDITS, applied, below_problem, misfit as edit_misfit, settings_problem as edit_problem
from .ffd import DEFAULTS as FFD, formed, settings_problem as ffd_problem
from .line_models import DEFAULTS as LINE_MODIFIERS, shape_problem
from .optimize import OPTIMIZE, optimize_problem, optimized
from .slicing import DEFAULTS as SLICE, settings_problem as slice_problem, sliced
from .symmetry import DEFAULTS as SYMMETRY, settings_problem as symmetry_problem, symmetrical
from .layers import MAIN, MOST as MOST_LAYERS, Layer, LayerError, frozen_object_ids
from .reference_pictures import MOST as MOST_PICTURES, PictureError, ReferencePicture
from .shapes import (
    LINE_SHAPES,
    OPENINGS,
    STAIRS,
    box_geometry, fingerprint, fitted_settings, plane_geometry, readable_record, shape_record,
    solid_geometry,
)
from .smoothing import ALL_GROUPS, DEFAULT_ANGLE, auto_groups, free_group, groups_from_edges


Vec3 = tuple[float, float, float]
Vec4 = tuple[float, float, float, float]
Vec2 = tuple[float, float]
_MAP_ROLES = frozenset({"diffuse", "bump", "normal", "specular", "alpha"})


class SceneError(ValueError):
    """Invalid scene data or an invalid modeling operation."""


def _topology_fingerprint(mesh: MeshData) -> str:
    payload = json.dumps(
        {"vertices": len(mesh.vertices), "faces": mesh.faces},
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


# Stands in for an item that could change in place and so must be checked every time.
_UNCHECKED = object()


def _number(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise SceneError(f"{label} must be a finite number")
    return float(value)


def _vector(value: Any, size: int, label: str) -> tuple[float, ...]:
    if not isinstance(value, (tuple, list)) or len(value) != size:
        raise SceneError(f"{label} must contain {size} numbers")
    return tuple(_number(component, label) for component in value)


@dataclass
class MeshData:
    vertices: list[Vec3]
    faces: list[tuple[int, ...]]
    uv_maps: dict[str, list[list[Vec2]]] = field(default_factory=dict)
    active_uv_map: str | None = None
    # Empty means that every polygon inherits SceneObject.material_id (legacy).
    # Otherwise this list is indexed exactly like faces; None also inherits.
    face_material_ids: list[str | None] = field(default_factory=list)
    # Smoothing groups of each polygon (32 bits, see smoothing.py). Empty means nobody chose
    # any smoothing yet: the mesh shows flat and exporters leave the shading to the other program.
    face_smoothing: list[int] = field(default_factory=list)
    # Edges where Unwrap cuts the model open, as pairs of vertices. An edit can leave some behind that
    # are no longer an edge, so readers go through uv_unwrap.real_seams.
    seams: list[tuple[int, int]] = field(default_factory=list)
    # Edges that Subdivision keeps sharp: (vertex, vertex, weight up to 1). Read them with creases.real_creases.
    creases: list[tuple[int, int, float]] = field(default_factory=list)

    def mirrored(self, axis: str = "X", merge_distance: float = 0.0001) -> MeshData:
        """Return a mirrored mesh while preserving per-corner UVs and face materials."""
        if axis not in {"X", "Y", "Z"}:
            raise SceneError("Mirror axis must be X, Y, or Z")
        merge_distance = _number(merge_distance, "Mirror merge distance")
        if merge_distance < 0:
            raise SceneError("Mirror merge distance cannot be negative")
        component = "XYZ".index(axis)
        vertices = list(self.vertices)
        reflected: list[int] = []
        for point in self.vertices:
            if abs(point[component]) <= merge_distance:
                reflected.append(len(reflected))
            else:
                mirrored = list(point)
                mirrored[component] = -mirrored[component]
                reflected.append(len(vertices))
                vertices.append(tuple(mirrored))
        faces = list(self.faces)
        mirrored_sources = []
        for source_index, face in enumerate(self.faces):
            mirrored_face = tuple(reflected[index] for index in reversed(face))
            if len(set(mirrored_face)) < 3 or all(reflected[index] == index for index in face):
                continue
            faces.append(mirrored_face)
            mirrored_sources.append(source_index)
        uv_maps = {}
        for name, uv_faces in self.uv_maps.items():
            uv_maps[name] = list(uv_faces) + [list(reversed(uv_faces[index]))
                                               for index in mirrored_sources]
        material_ids = []
        if self.face_material_ids:
            material_ids = list(self.face_material_ids)
            material_ids.extend(self.face_material_ids[index] for index in mirrored_sources)
        smoothing = list(self.face_smoothing)
        if smoothing:
            smoothing.extend(self.face_smoothing[index] for index in mirrored_sources)
        result = MeshData(vertices, faces, uv_maps, self.active_uv_map, material_ids, smoothing)
        result.validate()
        return result

    def evaluated(self, modifiers: list[dict[str, Any]]) -> MeshData:
        """Evaluate supported non-destructive modifiers on a detached mesh copy."""
        result = MeshData.from_dict(self.to_dict())
        for modifier in modifiers:
            if not modifier.get("enabled", True):
                continue
            params = modifier["parameters"]
            kind = modifier["type"]
            before = (list(result.vertices), list(result.faces), result.creases) if result.creases else None
            if kind == "mirror":
                result = result.mirrored(params["axis"], params["merge_distance"])
            elif kind == "bevel":
                result.bevel_all_edges(params["width"], params["segments"])
            elif kind == "shell":
                result.solidify(params["thickness"])
            elif kind == "subdivision":
                for _level in range(params["levels"]):
                    result.subdivide_catmull_clark()
            elif kind in DEFORMS:
                result.vertices = deformed(result.vertices, kind, params)
            elif kind == "edit_poly":
                result = applied(result, params)
            elif kind == "ffd":
                result.vertices = formed(result.vertices, params)
            elif kind == "symmetry":
                result = symmetrical(result, params)
            elif kind == "slice":
                result = sliced(result, params)
            elif kind == "optimize":
                result = optimized(result, params)
            elif kind in LINE_MODIFIERS:
                raise SceneError("Extrude, Lathe, Sweep, Loft, Wall, Railing and Roof work on a line, and one of them has to be its first modifier")
            else:
                raise SceneError(f"Unsupported modifier type: {kind!r}")
            if before is not None:
                follow(before, result, kind, params)
        return result

    def _inherit_face_data(self, candidate: MeshData) -> None:
        """Carry materials and smoothing groups across unchanged polygons in a mesh edit.

        A polygon that is new gets no material of its own and a hard edge all around.
        """
        if not self.face_material_ids and not self.face_smoothing:
            return
        if len(candidate.faces) == len(self.faces):
            # These mesh operations preserve polygon order even when vertices
            # are remapped or the corner winding changes.
            candidate.face_material_ids = list(self.face_material_ids)
            candidate.face_smoothing = list(self.face_smoothing)
            return
        from collections import defaultdict, deque

        sources = defaultdict(deque)
        for index, face in enumerate(self.faces):
            sources[min(tuple(face), tuple(reversed(face)))].append(index)
        matches = []
        for face in candidate.faces:
            found = sources.get(min(tuple(face), tuple(reversed(face))))
            matches.append(found.popleft() if found else None)
        if self.face_material_ids:
            candidate.face_material_ids = [
                None if index is None else self.face_material_ids[index] for index in matches]
        if self.face_smoothing:
            candidate.face_smoothing = [
                0 if index is None else self.face_smoothing[index] for index in matches]

    def _give_face_data(self, candidate: MeshData, source_index: int, output_indices) -> None:
        """Give polygons made from one source polygon its material and smoothing groups."""
        for output_index in output_indices:
            if self.face_material_ids:
                candidate.face_material_ids[output_index] = self.face_material_ids[source_index]
            if self.face_smoothing:
                candidate.face_smoothing[output_index] = self.face_smoothing[source_index]

    @property
    def edges(self) -> set[tuple[int, int]]:
        result: set[tuple[int, int]] = set()
        for face in self.faces:
            for current, following in zip(face, face[1:] + face[:1]):
                result.add((min(current, following), max(current, following)))
        return result

    def subdivide_catmull_clark(self) -> None:
        """Apply one bounded Catmull-Clark pass, retaining per-face UV seams and materials."""
        if not self.faces:
            raise SceneError("Subdivision requires at least one polygon")
        if len(self.vertices) > 500_000 or len(self.faces) > 500_000:
            raise SceneError("Subdivision input exceeds the 500,000 element safety limit")
        edge_faces: dict[tuple[int, int], list[int]] = {}
        vertex_faces: list[list[int]] = [[] for _ in self.vertices]
        vertex_edges: list[set[tuple[int, int]]] = [set() for _ in self.vertices]
        face_points: list[Vec3] = []
        for face_index, face in enumerate(self.faces):
            face_points.append(tuple(
                sum(self.vertices[vertex][axis] for vertex in face) / len(face)
                for axis in range(3)
            ))
            for vertex in face:
                vertex_faces[vertex].append(face_index)
            for first, second in zip(face, face[1:] + face[:1]):
                edge = (min(first, second), max(first, second))
                edge_faces.setdefault(edge, []).append(face_index)
                vertex_edges[first].add(edge)
                vertex_edges[second].add(edge)
        if any(len(faces) > 2 for faces in edge_faces.values()):
            raise SceneError("Catmull-Clark subdivision does not support non-manifold edges")
        generated_face_count = sum(len(face) for face in self.faces)
        if generated_face_count > 500_000:
            raise SceneError("Subdivision would create more than 500,000 polygons")
        generated_vertex_count = len(self.vertices) + len(edge_faces) + len(self.faces)
        if generated_vertex_count > 500_000:
            raise SceneError("Subdivision would create more than 500,000 vertices")

        creased = real_creases(self)
        edge_points: dict[tuple[int, int], Vec3] = {}
        for edge, adjacent_faces in edge_faces.items():
            first, second = edge
            p, q = self.vertices[first], self.vertices[second]
            if len(adjacent_faces) == 1:
                edge_points[edge] = tuple((p[axis] + q[axis]) * 0.5 for axis in range(3))
            else:
                f0, f1 = face_points[adjacent_faces[0]], face_points[adjacent_faces[1]]
                edge_points[edge] = tuple(
                    (p[axis] + q[axis] + f0[axis] + f1[axis]) * 0.25 for axis in range(3)
                )
                weight = creased.get(edge)
                if weight:  # toward the middle of the edge, where a sharp one stays
                    edge_points[edge] = tuple(
                        (1.0 - weight) * edge_points[edge][axis] + weight * (p[axis] + q[axis]) * 0.5
                        for axis in range(3))

        updated_vertices: list[Vec3] = []
        for vertex_index, point in enumerate(self.vertices):
            incident_faces = vertex_faces[vertex_index]
            incident_edges = vertex_edges[vertex_index]
            boundary_neighbors = sorted({
                other for edge in incident_edges if len(edge_faces[edge]) == 1
                for other in edge if other != vertex_index
            })
            if len(boundary_neighbors) == 2:
                a, b = (self.vertices[index] for index in boundary_neighbors)
                updated_vertices.append(tuple(
                    (6.0 * point[axis] + a[axis] + b[axis]) / 8.0 for axis in range(3)
                ))
            elif len(boundary_neighbors) > 2 or not incident_faces:
                updated_vertices.append(point)
            else:
                n = len(incident_faces)
                average_face = [sum(face_points[index][axis] for index in incident_faces) / n
                                for axis in range(3)]
                average_mid = [
                    sum((self.vertices[edge[0]][axis] + self.vertices[edge[1]][axis]) * 0.5
                        for edge in incident_edges) / max(1, len(incident_edges))
                    for axis in range(3)
                ]
                updated_vertices.append(tuple(
                    (average_face[axis] + 2.0 * average_mid[axis] + (n - 3) * point[axis]) / n
                    for axis in range(3)
                ))
        if creased:  # one creased edge just ends, two are a line that runs on, and three meet in a corner
            sharp: dict[int, list[tuple[float, int]]] = {}
            for edge, adjacent_faces in edge_faces.items():
                weight = 1.0 if len(adjacent_faces) == 1 else creased.get(edge, 0.0)
                if weight:
                    sharp.setdefault(edge[0], []).append((weight, edge[1]))
                    sharp.setdefault(edge[1], []).append((weight, edge[0]))
            for vertex_index, ends in sharp.items():
                if len(ends) < 2:
                    continue
                (_most, a), (line, b), (corner, _c) = (*sorted(ends, reverse=True), (0.0, 0))[:3]
                point, smooth = self.vertices[vertex_index], updated_vertices[vertex_index]
                a, b = self.vertices[a], self.vertices[b]
                updated_vertices[vertex_index] = tuple(
                    (1.0 - line) * smooth[axis] + (line - corner) * (6.0 * point[axis] + a[axis] + b[axis]) / 8.0
                    + corner * point[axis] for axis in range(3))

        vertices = updated_vertices
        edge_indices: dict[tuple[int, int], int] = {}
        for edge in sorted(edge_points):
            edge_indices[edge] = len(vertices)
            vertices.append(edge_points[edge])
        face_indices = []
        for point in face_points:
            face_indices.append(len(vertices))
            vertices.append(point)

        faces: list[tuple[int, ...]] = []
        uv_maps: dict[str, list[list[Vec2]]] = {name: [] for name in self.uv_maps}
        material_ids: list[str | None] = []
        for face_index, face in enumerate(self.faces):
            for corner, vertex_index in enumerate(face):
                next_index = face[(corner + 1) % len(face)]
                previous_index = face[(corner - 1) % len(face)]
                faces.append((
                    vertex_index,
                    edge_indices[(min(vertex_index, next_index), max(vertex_index, next_index))],
                    face_indices[face_index],
                    edge_indices[(min(previous_index, vertex_index), max(previous_index, vertex_index))],
                ))
                for name, uv_faces in self.uv_maps.items():
                    uv = uv_faces[face_index]
                    current_uv = uv[corner]
                    next_uv = uv[(corner + 1) % len(face)]
                    previous_uv = uv[(corner - 1) % len(face)]
                    uv_maps[name].append([
                        current_uv,
                        ((current_uv[0] + next_uv[0]) * 0.5,
                         (current_uv[1] + next_uv[1]) * 0.5),
                        (sum(value[0] for value in uv) / len(uv),
                         sum(value[1] for value in uv) / len(uv)),
                        ((previous_uv[0] + current_uv[0]) * 0.5,
                         (previous_uv[1] + current_uv[1]) * 0.5),
                    ])
                if self.face_material_ids:
                    material_ids.append(self.face_material_ids[face_index])
        # Subdividing rounds the shape off, so its result is one smooth surface, as in 3ds Max.
        candidate = MeshData(vertices, faces, uv_maps, self.active_uv_map, material_ids, [1] * len(faces))
        if creased:  # both halves of a creased edge are creased too, and a fully sharp one also looks sharp
            candidate.creases = as_list({(end, edge_indices[edge]): weight for edge, weight in creased.items() for end in edge})
            hard = [(one, two) for one, two, weight in candidate.creases if weight >= 1.0]
            if hard:
                candidate.face_smoothing = groups_from_edges(vertices, faces, [True] * len(faces), hard)
        candidate.validate()
        self.vertices = candidate.vertices
        self.faces = candidate.faces
        self.uv_maps = candidate.uv_maps
        self.active_uv_map = candidate.active_uv_map
        self.face_material_ids = candidate.face_material_ids
        self.face_smoothing = candidate.face_smoothing
        self.creases = candidate.creases

    def __getstate__(self):
        # Copies re-check themselves instead of carrying the record of checked items.
        return {key: value for key, value in self.__dict__.items() if key != "_checked"}

    def validate(self) -> None:
        # Vertices and faces are tuples, which cannot change in place. Items that already
        # passed are recognized by identity, so an edit only re-checks what it replaced.
        known_vertices, known_faces, known_count, known_uvs = self.__dict__.get(
            "_checked", ((), (), 0, {}))
        checked_uvs = {}
        if not (len(known_vertices) == len(self.vertices)
                and all(map(is_, known_vertices, self.vertices))):
            for vertex_index, (vertex, known) in enumerate(
                    zip_longest(self.vertices, known_vertices[:len(self.vertices)])):
                if vertex is not known or vertex is None:
                    _vector(vertex, 3, f"Vertex {vertex_index}")
        count = len(self.vertices)
        if count < known_count:
            known_faces = ()
        if not (len(known_faces) == len(self.faces) and all(map(is_, known_faces, self.faces))):
            for face_index, (face, known) in enumerate(
                    zip_longest(self.faces, known_faces[:len(self.faces)])):
                if face is known and face is not None:
                    continue
                if len(face) < 3:
                    raise SceneError(f"Face {face_index} has fewer than three vertices")
                if len(set(face)) != len(face):
                    raise SceneError(f"Face {face_index} repeats a vertex index")
                if any(type(index) is not int or index < 0 or index >= count for index in face):
                    raise SceneError(f"Face {face_index} references a missing vertex")
        if not isinstance(self.uv_maps, dict):
            raise SceneError("Mesh UV maps must be a map")
        for name, face_uvs in self.uv_maps.items():
            if not isinstance(name, str) or not name or len(name) > 256:
                raise SceneError("UV map names must contain 1-256 characters")
            if not isinstance(face_uvs, list) or len(face_uvs) != len(self.faces):
                raise SceneError(f"UV map {name!r} must contain coordinates for every face")
            regular = (set(map(type, face_uvs)) <= {list}
                       and list(map(len, face_uvs)) == list(map(len, self.faces)))
            corners = list(chain.from_iterable(face_uvs)) if regular else []
            known = known_uvs.get(name, ())
            if regular and len(known) == len(corners) and all(map(is_, known, corners)):
                checked_uvs[name] = known
                continue
            for face_index, (face, coordinates) in enumerate(zip(self.faces, face_uvs)):
                if not isinstance(coordinates, list) or len(coordinates) != len(face):
                    raise SceneError(f"UV map {name!r} has an invalid loop count on face {face_index}")
                for uv in coordinates:
                    if not (type(uv) is tuple and len(uv) == 2 and type(uv[0]) is float
                            and type(uv[1]) is float and isfinite(uv[0]) and isfinite(uv[1])):
                        _vector(uv, 2, f"UV map {name!r} coordinate")
            checked_uvs[name] = [uv if type(uv) is tuple else _UNCHECKED for uv in corners]
        if self.active_uv_map is not None and (
            not isinstance(self.active_uv_map, str) or self.active_uv_map not in self.uv_maps
        ):
            raise SceneError("Active UV map does not exist")
        if not isinstance(self.face_material_ids, list):
            raise SceneError("Face material assignments must be a list")
        if self.face_material_ids and len(self.face_material_ids) != len(self.faces):
            raise SceneError("Face material assignments must match the polygon count")
        if any(value is not None and (not isinstance(value, str) or not value)
               for value in self.face_material_ids):
            raise SceneError("Face material assignments must be material IDs or null")
        if not isinstance(self.face_smoothing, list):
            raise SceneError("Smoothing groups must be a list")
        if self.face_smoothing:
            if len(self.face_smoothing) != len(self.faces):
                raise SceneError("Smoothing groups must match the polygon count")
            if (set(map(type, self.face_smoothing)) != {int} or min(self.face_smoothing) < 0
                    or max(self.face_smoothing) > 0xFFFFFFFF):
                raise SceneError("Smoothing groups must be whole numbers from 0 to 4294967295")
        if self.seams and (not isinstance(self.seams, list) or any(
                type(edge) is not tuple or len(edge) != 2 or type(edge[0]) is not int or type(edge[1]) is not int
                or min(edge) < 0 or edge[0] == edge[1] for edge in self.seams)):
            raise SceneError("Seams must be pairs of vertices")
        if self.creases and (not isinstance(self.creases, list) or any(
                type(edge) is not tuple or len(edge) != 3 or type(edge[0]) is not int or type(edge[1]) is not int
                or type(edge[2]) not in (int, float) or not 0 <= edge[0] < edge[1] or not 0.0 < edge[2] <= 1.0
                for edge in self.creases)):
            raise SceneError("Creases must be pairs of vertices with a weight up to 1")
        self.__dict__["_checked"] = (
            [vertex if type(vertex) is tuple else _UNCHECKED for vertex in self.vertices],
            [face if type(face) is tuple else _UNCHECKED for face in self.faces], count, checked_uvs)

    def solidify(self, thickness: float) -> None:
        """Add inner and outer surfaces, closing open boundaries with side walls."""
        thickness = _number(thickness, "Shell thickness")
        if thickness <= 0.0:
            raise SceneError("Shell thickness must be greater than zero")
        if not self.faces:
            raise SceneError("Cannot shell a mesh without polygons")
        source_face_material_ids = list(self.face_material_ids)
        source_smoothing = list(self.face_smoothing)

        edge_occurrences: dict[tuple[int, int], list[tuple[int, int]]] = defaultdict(list)
        normal_sums: dict[int, list[float]] = defaultdict(lambda: [0.0, 0.0, 0.0])
        for face_index, face in enumerate(self.faces):
            points = [self.vertices[index] for index in face]
            nx = ny = nz = 0.0
            for current, following in zip(points, points[1:] + points[:1]):
                nx += (current[1] - following[1]) * (current[2] + following[2])
                ny += (current[2] - following[2]) * (current[0] + following[0])
                nz += (current[0] - following[0]) * (current[1] + following[1])
            length = math.sqrt(nx * nx + ny * ny + nz * nz)
            if not math.isfinite(length) or length <= 1e-12:
                raise SceneError(f"Cannot shell degenerate polygon {face_index}")
            for vertex_index in face:
                normal_sums[vertex_index][0] += nx
                normal_sums[vertex_index][1] += ny
                normal_sums[vertex_index][2] += nz
            for start, end in zip(face, face[1:] + face[:1]):
                edge_occurrences[(min(start, end), max(start, end))].append((start, end))

        boundary_edges = []
        for occurrences in edge_occurrences.values():
            if len(occurrences) > 2:
                raise SceneError("Cannot shell non-manifold edges shared by more than two polygons")
            if len(occurrences) == 2:
                if occurrences[0] != occurrences[1][::-1]:
                    raise SceneError("Some polygons face the wrong way, so Shell cannot work. "
                                     "Click Unify Normals in the Modify tab first")
            else:
                boundary_edges.append(occurrences[0])

        outer_vertices = []
        inner_vertices = []
        half = thickness * 0.5
        for index, point in enumerate(self.vertices):
            normal = normal_sums.get(index)
            if normal is None:
                outer_vertices.append(point)
                inner_vertices.append(point)
                continue
            length = math.sqrt(sum(component * component for component in normal))
            if not math.isfinite(length) or length <= 1e-12:
                raise SceneError(f"Cannot determine a stable shell normal at vertex {index}")
            unit_normal = tuple(component / length for component in normal)
            outer_vertices.append(tuple(point[axis] + unit_normal[axis] * half for axis in range(3)))
            inner_vertices.append(tuple(point[axis] - unit_normal[axis] * half for axis in range(3)))

        vertex_count = len(self.vertices)
        vertices = outer_vertices + inner_vertices
        faces = list(self.faces)
        faces.extend(tuple(index + vertex_count for index in reversed(face)) for face in self.faces)
        side_faces = []
        side_uvs = []
        for start, end in boundary_edges:
            side_faces.append((start, start + vertex_count, end + vertex_count, end))
            edge_length = math.dist(self.vertices[start], self.vertices[end])
            side_uvs.append([(0.0, 0.0), (0.0, thickness),
                             (edge_length, thickness), (edge_length, 0.0)])
        faces.extend(side_faces)

        uv_maps = {}
        for name, old_uv_faces in self.uv_maps.items():
            copied = [list(coords) for coords in old_uv_faces]
            copied.extend([list(coords) for coords in old_uv_faces])
            copied.extend([list(coords) for coords in side_uvs])
            uv_maps[name] = copied
        candidate = MeshData(vertices, faces, uv_maps, self.active_uv_map)
        candidate.validate()
        self._inherit_face_data(candidate)
        self.vertices = candidate.vertices
        self.faces = candidate.faces
        self.face_material_ids = candidate.face_material_ids
        self.face_smoothing = candidate.face_smoothing
        self.uv_maps = candidate.uv_maps
        self.active_uv_map = candidate.active_uv_map
        # Shell surfaces inherit the source face's material. New boundary walls
        # use the object's default material until the user assigns one.
        if source_face_material_ids:
            self.face_material_ids = (
                source_face_material_ids + source_face_material_ids
                + [None] * len(side_faces)
            )
        if source_smoothing:
            self.face_smoothing = source_smoothing + source_smoothing + [0] * len(side_faces)

    def bevel_all_edges(self, width: float, segments: int = 1) -> None:
        from .mesh_ops import bevel_all_edges
        bevel_all_edges(self, width, segments)

    def bevel_selected_edges(
        self, selected_edges: list[tuple[int, int]], width: float, segments: int = 1, depth: float = 0.5,
    ) -> tuple[tuple[int, int], ...]:
        from .mesh_ops import bevel_selected_edges
        return bevel_selected_edges(self, selected_edges, width, segments, depth)

    def bevel_faces(self, face_indices: list[int], height: float, outline: float = 0.0,
                    separate: bool = False) -> tuple[tuple[int, ...], tuple[int, ...]]:
        from .mesh_ops import bevel_faces
        return bevel_faces(self, face_indices, height, outline, separate)

    def extrude_face(self, face_index: int, distance: float) -> tuple[int, ...]:
        """Extrude one polygon along its normal; return its own index and the new side walls."""
        if type(face_index) is not int or not 0 <= face_index < len(self.faces):
            raise SceneError("Face index is outside the mesh")
        caps, sides = self.extrude_faces([face_index], distance)
        return (*caps, *sides)

    def extrude_faces(self, face_indices: list[int], distance: float) -> tuple[tuple[int, ...], tuple[int, ...]]:
        """Move a polygon region out and add walls around its boundary only.

        The polygons themselves move, as in 3ds Max, so nothing stays behind inside the model.
        """
        distance = _number(distance, "Extrusion distance")
        if distance == 0.0:
            raise SceneError("Extrusion distance must be non-zero")
        if not isinstance(face_indices, list) or not face_indices:
            raise SceneError("Select one or more polygons to extrude")
        if any(type(index) is not int or not 0 <= index < len(self.faces) for index in face_indices):
            raise SceneError("Selected polygon index is outside the mesh")
        if len(set(face_indices)) != len(face_indices):
            raise SceneError("Polygon extrusion selection contains duplicates")

        selected = set(face_indices)
        selected_edges: dict[tuple[int, int], list[tuple[int, int, int]]] = defaultdict(list)
        global_edge_counts: dict[tuple[int, int], int] = defaultdict(int)
        for face in self.faces:
            for start, end in zip(face, face[1:] + face[:1]):
                global_edge_counts[(min(start, end), max(start, end))] += 1
        normal_sums: dict[int, list[float]] = defaultdict(lambda: [0.0, 0.0, 0.0])
        for face_index in face_indices:
            face = self.faces[face_index]
            nx = ny = nz = 0.0
            points = [self.vertices[index] for index in face]
            for current, following in zip(points, points[1:] + points[:1]):
                nx += (current[1] - following[1]) * (current[2] + following[2])
                ny += (current[2] - following[2]) * (current[0] + following[0])
                nz += (current[0] - following[0]) * (current[1] + following[1])
            if not math.isfinite(nx + ny + nz) or math.sqrt(nx * nx + ny * ny + nz * nz) <= 1e-12:
                raise SceneError(f"Cannot extrude degenerate polygon {face_index}")
            for vertex_index in face:
                normal_sums[vertex_index][0] += nx
                normal_sums[vertex_index][1] += ny
                normal_sums[vertex_index][2] += nz
            for start, end in zip(face, face[1:] + face[:1]):
                key = (min(start, end), max(start, end))
                if len(face_indices) > 1 and global_edge_counts[key] > 2:
                    raise SceneError("Cannot extrude a region with non-manifold boundary edges")
                selected_edges[key].append((start, end, face_index))

        for edge, occurrences in selected_edges.items():
            if len(occurrences) > 2:
                raise SceneError("Cannot extrude a region with non-manifold selected edges")
            if len(occurrences) == 2 and occurrences[0][:2] != occurrences[1][1::-1]:
                raise SceneError("Selected adjacent polygons have inconsistent winding")

        boundary_edges = [
            occurrences[0] for occurrences in selected_edges.values() if len(occurrences) == 1
        ]
        # A point stays where it is when a wall or another polygon still needs it there.
        staying = {index for start, end, _face in boundary_edges for index in (start, end)}
        staying.update(index for face_index, face in enumerate(self.faces)
                       if face_index not in selected for index in face)
        moved: dict[int, int] = {}
        candidate_vertices = list(self.vertices)
        for vertex_index in sorted(normal_sums):
            nx, ny, nz = normal_sums[vertex_index]
            length = math.sqrt(nx * nx + ny * ny + nz * nz)
            if not math.isfinite(length) or length <= 1e-12:
                raise SceneError("Selected polygon normals cancel at a shared vertex")
            normal = (nx / length, ny / length, nz / length)
            point = self.vertices[vertex_index]
            target = tuple(point[axis] + normal[axis] * distance for axis in range(3))
            if vertex_index in staying:
                moved[vertex_index] = len(candidate_vertices)
                candidate_vertices.append(target)
            else:
                moved[vertex_index] = vertex_index
                candidate_vertices[vertex_index] = target

        candidate_faces = list(self.faces)
        for face_index in face_indices:
            candidate_faces[face_index] = tuple(moved[index] for index in self.faces[face_index])
        side_indices = range(len(self.faces), len(self.faces) + len(boundary_edges))
        candidate_faces.extend((start, end, moved[end], moved[start])
                               for start, end, _face in boundary_edges)

        candidate_uv_maps: dict[str, list[list[Vec2]]] = {}
        for map_name, old_uv_faces in self.uv_maps.items():
            uv_faces = [list(coords) for coords in old_uv_faces]
            for start, end, _face in boundary_edges:
                edge_length = math.dist(self.vertices[start], self.vertices[end])
                uv_faces.append([(0.0, 0.0), (edge_length, 0.0),
                                 (edge_length, distance), (0.0, distance)])
            candidate_uv_maps[map_name] = uv_faces

        # Walls take the material of the polygon they grew from and keep hard edges.
        materials = self.face_material_ids and self.face_material_ids + [
            self.face_material_ids[face] for _start, _end, face in boundary_edges]
        smoothing = self.face_smoothing and self.face_smoothing + [0] * len(boundary_edges)
        candidate = MeshData(candidate_vertices, candidate_faces, candidate_uv_maps, self.active_uv_map,
                             list(materials), list(smoothing))
        candidate.validate()
        self.vertices = candidate.vertices
        self.faces = candidate.faces
        self.face_material_ids = candidate.face_material_ids
        self.face_smoothing = candidate.face_smoothing
        self.uv_maps = candidate.uv_maps
        self.active_uv_map = candidate.active_uv_map
        return tuple(face_indices), tuple(side_indices)

    def fill_boundary(self, selected_edges: list[tuple[int, int]]) -> int:
        """Cap one simple, planar boundary loop and generate UVs for the new face."""
        if not isinstance(selected_edges, list) or len(selected_edges) < 3:
            raise SceneError("Select at least three boundary edges to fill a hole")
        normalized: list[tuple[int, int]] = []
        for edge in selected_edges:
            if not isinstance(edge, (tuple, list)) or len(edge) != 2:
                raise SceneError("Each selected edge must contain two vertex indices")
            if any(type(index) is not int or not 0 <= index < len(self.vertices) for index in edge):
                raise SceneError("Selected boundary edge references a missing vertex")
            pair = (min(edge), max(edge))
            if pair[0] == pair[1] or pair in normalized:
                raise SceneError("Boundary selection contains a degenerate or duplicate edge")
            normalized.append(pair)

        edge_faces: dict[tuple[int, int], list[tuple[int, int]]] = defaultdict(list)
        for face in self.faces:
            for start, end in zip(face, face[1:] + face[:1]):
                edge_faces[(min(start, end), max(start, end))].append((start, end))
        for edge in normalized:
            if len(edge_faces.get(edge, ())) != 1:
                raise SceneError("Only existing open-boundary edges can be filled")

        neighbors: dict[int, list[int]] = defaultdict(list)
        for start, end in normalized:
            neighbors[start].append(end)
            neighbors[end].append(start)
        if any(len(adjacent) != 2 for adjacent in neighbors.values()):
            raise SceneError("Selected boundary edges must form one closed, unbranched loop")

        first = min(neighbors)
        loop = [first]
        previous = None
        current = first
        used_edges: set[tuple[int, int]] = set()
        while True:
            options = [neighbor for neighbor in neighbors[current] if neighbor != previous]
            if not options:
                raise SceneError("Selected boundary edges do not form a closed loop")
            following = min(options) if len(options) == 2 else options[0]
            edge = (min(current, following), max(current, following))
            if edge in used_edges:
                if following == first and len(used_edges) == len(normalized):
                    break
                raise SceneError("Selected boundary edges contain multiple loops")
            used_edges.add(edge)
            if following == first:
                break
            if following in loop:
                raise SceneError("Selected boundary edges contain a repeated vertex")
            loop.append(following)
            previous, current = current, following
        if len(used_edges) != len(normalized) or len(loop) != len(normalized):
            raise SceneError("Select exactly one boundary loop without extra edges")

        # Match cap winding to the existing surface boundary.
        boundary_direction = None
        for start, end in zip(loop, loop[1:] + loop[:1]):
            directions = edge_faces[(min(start, end), max(start, end))]
            if directions:
                boundary_direction = directions[0]
                if (start, end) == boundary_direction:
                    loop.reverse()
                break
        if boundary_direction is None:
            raise SceneError("Could not orient the selected boundary loop")
        for start, end in zip(loop, loop[1:] + loop[:1]):
            direction = edge_faces[(min(start, end), max(start, end))][0]
            if (start, end) != (direction[1], direction[0]):
                raise SceneError("Boundary loop has inconsistent face winding")

        points = [self.vertices[index] for index in loop]
        nx = ny = nz = 0.0
        for current_point, following_point in zip(points, points[1:] + points[:1]):
            nx += (current_point[1] - following_point[1]) * (current_point[2] + following_point[2])
            ny += (current_point[2] - following_point[2]) * (current_point[0] + following_point[0])
            nz += (current_point[0] - following_point[0]) * (current_point[1] + following_point[1])
        normal_length = math.sqrt(nx * nx + ny * ny + nz * nz)
        if not math.isfinite(normal_length) or normal_length <= 1e-12:
            raise SceneError("Boundary loop has zero area")
        normal = (nx / normal_length, ny / normal_length, nz / normal_length)
        bounds_min = tuple(min(point[axis] for point in points) for axis in range(3))
        bounds_max = tuple(max(point[axis] for point in points) for axis in range(3))
        spans = tuple(bounds_max[axis] - bounds_min[axis] for axis in range(3))
        if any(not math.isfinite(span) for span in spans):
            raise SceneError("Boundary coordinates exceed the safe numerical range")
        extent = max(spans)
        origin = points[0]
        tolerance = max(1e-9, extent * 1e-6)
        if any(abs(sum((point[axis] - origin[axis]) * normal[axis] for axis in range(3))) > tolerance
               for point in points[1:]):
            raise SceneError("Only planar boundary loops can be filled safely")

        reference = (1.0, 0.0, 0.0) if abs(normal[0]) < 0.9 else (0.0, 1.0, 0.0)
        axis_u = (reference[1] * normal[2] - reference[2] * normal[1],
                  reference[2] * normal[0] - reference[0] * normal[2],
                  reference[0] * normal[1] - reference[1] * normal[0])
        axis_length = math.sqrt(sum(value * value for value in axis_u))
        axis_u = tuple(value / axis_length for value in axis_u)
        axis_v = (normal[1] * axis_u[2] - normal[2] * axis_u[1],
                  normal[2] * axis_u[0] - normal[0] * axis_u[2],
                  normal[0] * axis_u[1] - normal[1] * axis_u[0])
        projected = [
            (sum((point[axis] - origin[axis]) * axis_u[axis] for axis in range(3)),
             sum((point[axis] - origin[axis]) * axis_v[axis] for axis in range(3)))
            for point in points
        ]
        def cross2(a, b, c):
            return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

        def on_segment(a, b, point):
            return (min(a[0], b[0]) - 1e-12 <= point[0] <= max(a[0], b[0]) + 1e-12
                    and min(a[1], b[1]) - 1e-12 <= point[1] <= max(a[1], b[1]) + 1e-12)

        segments = []
        for index in range(len(projected)):
            a, b = projected[index], projected[(index + 1) % len(projected)]
            segments.append((min(a[0], b[0]), max(a[0], b[0]),
                             min(a[1], b[1]), max(a[1], b[1]), index, a, b))
        segments.sort(key=lambda segment: segment[0])
        active = []
        comparisons = 0
        for segment in segments:
            min_x, max_x, min_y, max_y, first_edge, a, b = segment
            active = [candidate for candidate in active if candidate[1] >= min_x - 1e-12]
            for candidate in active:
                if candidate[3] < min_y - 1e-12 or max_y < candidate[2] - 1e-12:
                    continue
                second_edge, c, d = candidate[4], candidate[5], candidate[6]
                if second_edge == first_edge + 1 or (first_edge == 0 and second_edge == len(projected) - 1):
                    continue
                if first_edge == second_edge + 1 or (second_edge == 0 and first_edge == len(projected) - 1):
                    continue
                comparisons += 1
                if comparisons > 1_000_000:
                    raise SceneError("Boundary intersection check is too complex; reduce the selected loop")
                abc, abd = cross2(a, b, c), cross2(a, b, d)
                cda, cdb = cross2(c, d, a), cross2(c, d, b)
                if ((abc * abd < 0.0 and cda * cdb < 0.0)
                        or (abs(abc) <= 1e-12 and on_segment(a, b, c))
                        or (abs(abd) <= 1e-12 and on_segment(a, b, d))
                        or (abs(cda) <= 1e-12 and on_segment(c, d, a))
                        or (abs(cdb) <= 1e-12 and on_segment(c, d, b))):
                    raise SceneError("Self-intersecting boundary loops cannot be filled safely")
            active.append(segment)
        min_u, max_u = min(point[0] for point in projected), max(point[0] for point in projected)
        min_v, max_v = min(point[1] for point in projected), max(point[1] for point in projected)
        if max_u - min_u <= 1e-12 or max_v - min_v <= 1e-12:
            raise SceneError("Boundary loop cannot be mapped to non-zero UV dimensions")
        uv_face = [((u - min_u) / (max_u - min_u), (v - min_v) / (max_v - min_v))
                   for u, v in projected]

        candidate_uv_maps = {
            name: [list(coords) for coords in uv_faces] + [list(uv_face)]
            for name, uv_faces in self.uv_maps.items()
        }
        candidate_faces = list(self.faces) + [tuple(loop)]
        candidate = MeshData(list(self.vertices), candidate_faces, candidate_uv_maps, self.active_uv_map)
        candidate.validate()
        self._inherit_face_data(candidate)
        self.faces = candidate.faces
        self.face_material_ids = candidate.face_material_ids
        self.face_smoothing = candidate.face_smoothing
        self.uv_maps = candidate.uv_maps
        return len(candidate.faces) - 1

    def bridge_boundaries(self, selected_edges: list[tuple[int, int]]) -> tuple[int, ...]:
        """Bridge two equally sized open boundary loops with UV-mapped quads."""
        if not isinstance(selected_edges, list) or len(selected_edges) < 6:
            raise SceneError("Select two boundary loops with at least three edges each")
        edge_faces: dict[tuple[int, int], list[tuple[int, int]]] = defaultdict(list)
        for face in self.faces:
            for start, end in zip(face, face[1:] + face[:1]):
                edge_faces[(min(start, end), max(start, end))].append((start, end))

        directed = []
        normalized = set()
        for edge in selected_edges:
            if not isinstance(edge, (tuple, list)) or len(edge) != 2:
                raise SceneError("Each bridge edge must contain two vertex indices")
            if any(type(index) is not int or not 0 <= index < len(self.vertices) for index in edge):
                raise SceneError("Bridge edge references a missing vertex")
            start, end = edge
            key = (min(start, end), max(start, end))
            if start == end or key in normalized:
                raise SceneError("Bridge selection contains a degenerate or duplicate edge")
            uses = edge_faces.get(key, ())
            if len(uses) != 1:
                raise SceneError("Bridge only accepts existing open-boundary edges")
            normalized.add(key)
            directed.append(uses[0])

        neighbors: dict[int, set[int]] = defaultdict(set)
        for start, end in directed:
            neighbors[start].add(end)
            neighbors[end].add(start)
        if any(len(adjacent) != 2 for adjacent in neighbors.values()):
            raise SceneError("Bridge edges must form exactly two closed, unbranched loops")

        components = []
        unseen = set(neighbors)
        while unseen:
            root = min(unseen)
            stack = [root]
            component = set()
            while stack:
                vertex = stack.pop()
                if vertex in component:
                    continue
                component.add(vertex)
                stack.extend(neighbors[vertex] - component)
            unseen -= component
            components.append(component)
        if len(components) != 2:
            raise SceneError("Bridge requires exactly two separate boundary loops")
        if any(len(component) < 3 for component in components):
            raise SceneError("Each bridge loop needs at least three vertices")
        if len(components[0]) != len(components[1]):
            raise SceneError("Bridge loops must have the same number of vertices")
        if len(components[0]) > 1024:
            raise SceneError("Bridge loops are limited to 1,024 vertices for safe alignment")

        directed_set = set(directed)
        loops = []
        for component in components:
            start = min(component)
            first = min(neighbors[start])
            loop = [start, first]
            while len(loop) <= len(component):
                previous, current = loop[-2], loop[-1]
                following = next(vertex for vertex in neighbors[current] if vertex != previous)
                if following == start:
                    break
                if following in loop:
                    raise SceneError("Bridge selection does not form a simple boundary loop")
                loop.append(following)
            if len(loop) != len(component) or (loop[-1], start) not in directed_set:
                if all((loop[(index + 1) % len(loop)], loop[index]) in directed_set
                       for index in range(len(loop))):
                    loop.reverse()
                else:
                    raise SceneError("Boundary loop winding is inconsistent")
            if any((loop[index], loop[(index + 1) % len(loop)]) not in directed_set
                   for index in range(len(loop))):
                raise SceneError("Boundary loop winding is inconsistent")
            loops.append(loop)

        loop_a, loop_b = loops
        reverse_b = list(reversed(loop_b))
        best_offset = min(
            range(len(loop_a)),
            key=lambda offset: sum(
                math.dist(
                    self.vertices[loop_a[index]],
                    self.vertices[reverse_b[(index + offset) % len(loop_a)]],
                ) ** 2
                for index in range(len(loop_a))
            ),
        )
        loop_b = [reverse_b[(index + best_offset) % len(loop_a)] for index in range(len(loop_a))]

        def cumulative_lengths(loop):
            cumulative = [0.0]
            for index in range(len(loop)):
                cumulative.append(cumulative[-1] + math.dist(
                    self.vertices[loop[index]], self.vertices[loop[(index + 1) % len(loop)]]
                ))
            if cumulative[-1] <= 1e-12:
                raise SceneError("Bridge loop has zero perimeter")
            return [value / cumulative[-1] for value in cumulative]

        uv_a, uv_b = cumulative_lengths(loop_a), cumulative_lengths(loop_b)
        faces = list(self.faces)
        bridge_faces = []
        uv_bridge = []
        for index in range(len(loop_a)):
            following = (index + 1) % len(loop_a)
            a0, a1 = loop_a[index], loop_a[following]
            b0, b1 = loop_b[index], loop_b[following]
            bridge_faces.append((a1, a0, b0, b1))
            uv_bridge.append([(uv_a[following], 0.0), (uv_a[index], 0.0),
                              (uv_b[index], 1.0), (uv_b[following], 1.0)])
        faces.extend(bridge_faces)
        uv_maps = {}
        for name, old_uvs in self.uv_maps.items():
            uv_maps[name] = [list(coords) for coords in old_uvs] + [list(coords) for coords in uv_bridge]
        candidate = MeshData(list(self.vertices), faces, uv_maps, self.active_uv_map)
        candidate.validate()
        self._inherit_face_data(candidate)
        self.faces = candidate.faces
        self.face_material_ids = candidate.face_material_ids
        self.face_smoothing = candidate.face_smoothing
        self.uv_maps = candidate.uv_maps
        return tuple(range(len(self.faces) - len(bridge_faces), len(self.faces)))

    def extrude_boundary_edges(
        self, selected_edges: list[tuple[int, int]], delta: Vec3,
    ) -> tuple[tuple[int, ...], tuple[tuple[int, int], ...]]:
        """Extrude one or more closed open-edge loops into UV-mapped side walls."""
        if not isinstance(selected_edges, list) or len(selected_edges) < 3:
            raise SceneError("Select at least one closed boundary loop to extrude")
        dx, dy, dz = _vector(delta, 3, "Edge extrusion offset")
        distance = math.sqrt(dx * dx + dy * dy + dz * dz)
        if not math.isfinite(distance) or distance <= 1e-12:
            raise SceneError("Edge extrusion offset must have non-zero length")

        occurrences: dict[tuple[int, int], list[tuple[int, int, int, int]]] = defaultdict(list)
        for face_index, face in enumerate(self.faces):
            for corner, (start, end) in enumerate(zip(face, face[1:] + face[:1])):
                occurrences[(min(start, end), max(start, end))].append((face_index, start, end, corner))
        selected: list[tuple[int, int, int, int]] = []
        normalized: set[tuple[int, int]] = set()
        neighbors: dict[int, set[int]] = defaultdict(set)
        for edge in selected_edges:
            if not isinstance(edge, (tuple, list)) or len(edge) != 2:
                raise SceneError("Each extrusion edge must contain two vertex indices")
            if any(type(index) is not int or not 0 <= index < len(self.vertices) for index in edge):
                raise SceneError("Extrusion edge references a missing vertex")
            key = (min(edge), max(edge))
            if key[0] == key[1] or key in normalized:
                raise SceneError("Extrusion selection contains a degenerate or duplicate edge")
            uses = occurrences.get(key, ())
            if len(uses) != 1:
                raise SceneError("Edge extrusion only accepts open boundary edges")
            normalized.add(key)
            selected.append(uses[0])
            neighbors[uses[0][1]].add(uses[0][2])
            neighbors[uses[0][2]].add(uses[0][1])
        if any(len(adjacent) != 2 for adjacent in neighbors.values()):
            raise SceneError("Extruded boundary edges must form closed, unbranched loops")

        duplicate = {index: len(self.vertices) + offset
                     for offset, index in enumerate(sorted(neighbors))}
        vertices = list(self.vertices) + [
            (self.vertices[index][0] + dx, self.vertices[index][1] + dy,
             self.vertices[index][2] + dz)
            for index in sorted(neighbors)
        ]
        faces = list(self.faces)
        side_faces = []
        side_uvs: dict[str, list[list[Vec2]]] = {name: [] for name in self.uv_maps}
        for face_index, start, end, corner in selected:
            side_faces.append((end, start, duplicate[start], duplicate[end]))
            next_corner = (corner + 1) % len(self.faces[face_index])
            for name, uv_faces in self.uv_maps.items():
                start_uv = uv_faces[face_index][corner]
                end_uv = uv_faces[face_index][next_corner]
                side_uvs[name].append([
                    end_uv, start_uv, (start_uv[0], start_uv[1] + distance),
                    (end_uv[0], end_uv[1] + distance),
                ])
        first_side_face = len(faces)
        for side_face in side_faces:
            points = [vertices[index] for index in side_face]
            nx = ny = nz = 0.0
            for current, following in zip(points, points[1:] + points[:1]):
                nx += (current[1] - following[1]) * (current[2] + following[2])
                ny += (current[2] - following[2]) * (current[0] + following[0])
                nz += (current[0] - following[0]) * (current[1] + following[1])
            if not math.isfinite(nx + ny + nz) or math.sqrt(nx * nx + ny * ny + nz * nz) <= 1e-12:
                raise SceneError("Edge extrusion offset collapses a wall polygon")
        faces.extend(side_faces)
        uv_maps = {}
        for name, old_uvs in self.uv_maps.items():
            uv_maps[name] = [list(coords) for coords in old_uvs] + side_uvs[name]
        candidate = MeshData(vertices, faces, uv_maps, self.active_uv_map)
        candidate.validate()
        self._inherit_face_data(candidate)
        self.vertices = candidate.vertices
        self.faces = candidate.faces
        self.face_material_ids = candidate.face_material_ids
        self.face_smoothing = candidate.face_smoothing
        self.uv_maps = candidate.uv_maps
        top_edges = tuple(sorted(
            (min(duplicate[start], duplicate[end]), max(duplicate[start], duplicate[end]))
            for _, start, end, _ in selected
        ))
        return tuple(range(first_side_face, len(self.faces))), top_edges

    def subdivide_edges(
        self, selected_edges: list[tuple[int, int]], segments: int,
    ) -> tuple[tuple[int, ...], tuple[tuple[int, int], ...]]:
        """Split selected edges into equal segments and interpolate every UV corner."""
        if not isinstance(selected_edges, list) or not selected_edges:
            raise SceneError("Select one or more edges to subdivide")
        if type(segments) is not int or not 2 <= segments <= 64:
            raise SceneError("Edge subdivision must create 2-64 segments per edge")
        available = self.edges
        normalized: list[tuple[int, int]] = []
        for edge in selected_edges:
            if not isinstance(edge, (tuple, list)) or len(edge) != 2:
                raise SceneError("Each subdivision edge must contain two vertex indices")
            if any(type(index) is not int or not 0 <= index < len(self.vertices) for index in edge):
                raise SceneError("Subdivision edge references a missing vertex")
            key = (min(edge), max(edge))
            if key[0] == key[1] or key not in available:
                raise SceneError("Subdivision edge does not exist in the mesh")
            normalized.append(key)
        if len(set(normalized)) != len(normalized):
            raise SceneError("Subdivision selection contains duplicate edges")
        new_vertex_count = len(normalized) * (segments - 1)
        if len(self.vertices) + new_vertex_count > 2_000_000:
            raise SceneError("Subdivision would exceed the two-million-vertex safety limit")

        split_vertices: dict[tuple[int, int], tuple[int, ...]] = {}
        candidate_vertices = list(self.vertices)
        for start, end in normalized:
            point_start, point_end = self.vertices[start], self.vertices[end]
            inserted = []
            for step in range(1, segments):
                factor = step / segments
                inserted.append(len(candidate_vertices))
                candidate_vertices.append(tuple(
                    point_start[axis] + (point_end[axis] - point_start[axis]) * factor
                    for axis in range(3)
                ))
            split_vertices[(start, end)] = tuple(inserted)

        candidate_faces: list[tuple[int, ...]] = []
        candidate_uv_maps: dict[str, list[list[Vec2]]] = {name: [] for name in self.uv_maps}
        for face_index, face in enumerate(self.faces):
            new_face: list[int] = []
            new_uvs: dict[str, list[Vec2]] = {name: [] for name in self.uv_maps}
            for corner, (start, end) in enumerate(zip(face, face[1:] + face[:1])):
                new_face.append(start)
                next_corner = (corner + 1) % len(face)
                for name, uv_faces in self.uv_maps.items():
                    new_uvs[name].append(uv_faces[face_index][corner])
                key = (min(start, end), max(start, end))
                inserted = split_vertices.get(key)
                if inserted is None:
                    continue
                directed_inserted = inserted if start < end else tuple(reversed(inserted))
                for inserted_index, vertex_index in enumerate(directed_inserted, start=1):
                    factor = inserted_index / segments
                    new_face.append(vertex_index)
                    for name, uv_faces in self.uv_maps.items():
                        start_uv, end_uv = uv_faces[face_index][corner], uv_faces[face_index][next_corner]
                        new_uvs[name].append(tuple(
                            start_uv[channel] + (end_uv[channel] - start_uv[channel]) * factor
                            for channel in range(2)
                        ))
            candidate_faces.append(tuple(new_face))
            for name in self.uv_maps:
                candidate_uv_maps[name].append(new_uvs[name])

        candidate = MeshData(candidate_vertices, candidate_faces, candidate_uv_maps, self.active_uv_map)
        candidate.validate()
        self._inherit_face_data(candidate)
        self.vertices = candidate.vertices
        self.faces = candidate.faces
        self.face_material_ids = candidate.face_material_ids
        self.face_smoothing = candidate.face_smoothing
        self.uv_maps = candidate.uv_maps
        split_edges = []
        for start, end in normalized:
            chain = (start,) + split_vertices[(start, end)] + (end,)
            split_edges.extend((min(left, right), max(left, right))
                               for left, right in zip(chain, chain[1:]))
        return tuple(index for indices in split_vertices.values() for index in indices), tuple(sorted(split_edges))

    def _cut_faces(self, edge_fractions: dict[tuple[int, int], float],
                   face_edge_pairs: dict[int, tuple[tuple[int, int], tuple[int, int]]]
                   ) -> list[tuple[int, int]]:
        """Split requested polygons and their shared edges, preserving corner data."""
        if not edge_fractions or not face_edge_pairs:
            raise SceneError("The cut did not cross any polygon faces")
        if len(self.vertices) + len(edge_fractions) > 2_000_000:
            raise SceneError("Cut would exceed the two-million-vertex safety limit")
        vertices = list(self.vertices)
        inserted: dict[tuple[int, int], int] = {}
        for edge, factor in edge_fractions.items():
            start, end = edge
            inserted[edge] = len(vertices)
            vertices.append(tuple(self.vertices[start][axis] * (1.0 - factor)
                                  + self.vertices[end][axis] * factor for axis in range(3)))

        expanded_faces: list[list[int]] = []
        expanded_uvs: dict[str, list[list[Vec2]]] = {name: [] for name in self.uv_maps}
        for face_index, face in enumerate(self.faces):
            ring: list[int] = []
            ring_uvs: dict[str, list[Vec2]] = {name: [] for name in self.uv_maps}
            for corner, (start, end) in enumerate(zip(face, face[1:] + face[:1])):
                next_corner = (corner + 1) % len(face)
                ring.append(start)
                for name, uv_faces in self.uv_maps.items():
                    ring_uvs[name].append(uv_faces[face_index][corner])
                edge = (min(start, end), max(start, end))
                vertex_index = inserted.get(edge)
                if vertex_index is None:
                    continue
                local_factor = edge_fractions[edge] if start < end else 1.0 - edge_fractions[edge]
                ring.append(vertex_index)
                for name, uv_faces in self.uv_maps.items():
                    first_uv, second_uv = uv_faces[face_index][corner], uv_faces[face_index][next_corner]
                    ring_uvs[name].append(tuple(first_uv[channel]
                                                + (second_uv[channel] - first_uv[channel]) * local_factor
                                                for channel in range(2)))
            expanded_faces.append(ring)
            for name in self.uv_maps:
                expanded_uvs[name].append(ring_uvs[name])

        output_faces: list[tuple[int, ...]] = []
        output_uvs: dict[str, list[list[Vec2]]] = {name: [] for name in self.uv_maps}
        output_sources: list[int] = []
        cut_edges: set[tuple[int, int]] = set()
        for face_index, ring in enumerate(expanded_faces):
            pair = face_edge_pairs.get(face_index)
            if pair is None:
                output_faces.append(tuple(ring))
                for name in self.uv_maps:
                    output_uvs[name].append(expanded_uvs[name][face_index])
                output_sources.append(face_index)
                continue
            first, second = inserted.get(pair[0]), inserted.get(pair[1])
            if first is None or second is None or first == second:
                raise SceneError("A cut face is missing distinct edge intersections")
            first_pos, second_pos = ring.index(first), ring.index(second)

            def path(start: int, end: int) -> list[int]:
                indices = [start]
                while indices[-1] != end and len(indices) <= len(ring):
                    indices.append((indices[-1] + 1) % len(ring))
                if indices[-1] != end or len(indices) < 3:
                    raise SceneError("Cut would create a degenerate polygon")
                return indices

            for corners in (path(first_pos, second_pos), path(second_pos, first_pos)):
                output_faces.append(tuple(ring[index] for index in corners))
                for name in self.uv_maps:
                    output_uvs[name].append([expanded_uvs[name][face_index][index] for index in corners])
                output_sources.append(face_index)
            cut_edges.add((min(first, second), max(first, second)))

        candidate = MeshData(
            vertices, output_faces, output_uvs, self.active_uv_map,
            [self.face_material_ids[index] for index in output_sources] if self.face_material_ids else [],
            [self.face_smoothing[index] for index in output_sources] if self.face_smoothing else [])
        candidate.validate()
        self.vertices = candidate.vertices
        self.faces = candidate.faces
        self.face_material_ids = candidate.face_material_ids
        self.face_smoothing = candidate.face_smoothing
        self.uv_maps = candidate.uv_maps
        self.active_uv_map = candidate.active_uv_map
        return sorted(cut_edges)

    def knife_cut_face(self, face_index: int, first_edge_index: int, first_factor: float,
                       second_edge_index: int, second_factor: float) -> list[tuple[int, int]]:
        """Cut one polygon between two edge points; edge corner indices are zero-based."""
        if type(face_index) is not int or not 0 <= face_index < len(self.faces):
            raise SceneError("Knife cut face index is outside the mesh")
        face = self.faces[face_index]
        if (type(first_edge_index) is not int or type(second_edge_index) is not int
                or not 0 <= first_edge_index < len(face) or not 0 <= second_edge_index < len(face)):
            raise SceneError("Knife edge corner index is outside the selected polygon")
        first_factor = _number(first_factor, "First knife edge factor")
        second_factor = _number(second_factor, "Second knife edge factor")
        if not 0.0 < first_factor < 1.0 or not 0.0 < second_factor < 1.0:
            raise SceneError("Knife edge factors must be strictly between 0 and 1")
        if first_edge_index == second_edge_index:
            raise SceneError("Knife cut must cross two different polygon edges")
        fractions: dict[tuple[int, int], float] = {}
        cut_pair = []
        for corner, factor in ((first_edge_index, first_factor), (second_edge_index, second_factor)):
            start, end = face[corner], face[(corner + 1) % len(face)]
            edge = (min(start, end), max(start, end))
            fractions[edge] = factor if start < end else 1.0 - factor
            cut_pair.append(edge)
        return self._cut_faces(fractions, {face_index: (cut_pair[0], cut_pair[1])})

    def loop_cut(self, seed_edges: list[tuple[int, int]], factor: float = 0.5) -> list[tuple[int, int]]:
        """Insert a continuous quad loop from a seed edge, sharing new edge vertices."""
        factor = _number(factor, "Loop cut position")
        if not 0.0 < factor < 1.0:
            raise SceneError("Loop cut position must be strictly between 0 and 1")
        if not isinstance(seed_edges, list) or not seed_edges:
            raise SceneError("Select an edge to start a loop cut")
        edge_faces: dict[tuple[int, int], list[int]] = defaultdict(list)
        for face_index, face in enumerate(self.faces):
            for start, end in zip(face, face[1:] + face[:1]):
                edge_faces[(min(start, end), max(start, end))].append(face_index)
        fractions: dict[tuple[int, int], float] = {}
        pending = []
        for edge in seed_edges:
            if not isinstance(edge, (list, tuple)) or len(edge) != 2:
                raise SceneError("Loop cut seed must contain two vertex indices")
            if any(type(index) is not int or not 0 <= index < len(self.vertices) for index in edge):
                raise SceneError("Loop cut seed references a missing vertex")
            key = (min(edge), max(edge))
            if key[0] == key[1] or key not in edge_faces:
                raise SceneError("Loop cut seed edge does not exist")
            if key not in fractions:
                fractions[key] = factor
                pending.append(key)

        face_pairs: dict[int, tuple[tuple[int, int], tuple[int, int]]] = {}
        while pending:
            edge = pending.pop()
            for face_index in edge_faces[edge]:
                face = self.faces[face_index]
                if len(face) != 4:
                    continue
                corner = next((index for index in range(4)
                               if (min(face[index], face[(index + 1) % 4]),
                                   max(face[index], face[(index + 1) % 4])) == edge), None)
                if corner is None:
                    continue
                directed = (face[corner], face[(corner + 1) % 4])
                opposite_directed = (face[(corner + 2) % 4], face[(corner + 3) % 4])
                opposite = (min(opposite_directed), max(opposite_directed))
                if face_index in face_pairs:
                    if set(face_pairs[face_index]) != {edge, opposite}:
                        raise SceneError("Loop cut reaches a quad through conflicting paths")
                    continue
                face_pairs[face_index] = (edge, opposite)
                local_factor = fractions[edge] if directed[0] < directed[1] else 1.0 - fractions[edge]
                opposite_local = 1.0 - local_factor
                opposite_factor = (opposite_local if opposite_directed[0] < opposite_directed[1]
                                   else 1.0 - opposite_local)
                existing = fractions.get(opposite)
                if existing is not None and abs(existing - opposite_factor) > 1e-8:
                    raise SceneError("Loop cut cannot keep a consistent position around this quad loop")
                if existing is None:
                    fractions[opposite] = opposite_factor
                    pending.append(opposite)
        if not face_pairs:
            raise SceneError("Loop cut requires a seed edge adjacent to a quad polygon")
        return self._cut_faces(fractions, face_pairs)

    def triangulate_faces(self, face_indices: list[int]) -> dict[int, tuple[int, ...]]:
        """Triangulate selected simple planar polygons with ear clipping and preserve UV corners."""
        if not isinstance(face_indices, list) or not face_indices:
            raise SceneError("Select one or more polygons to triangulate")
        if any(type(index) is not int or not 0 <= index < len(self.faces) for index in face_indices):
            raise SceneError("Triangulation polygon index is outside the mesh")
        if len(set(face_indices)) != len(face_indices):
            raise SceneError("Triangulation selection contains duplicate polygons")
        selected = sorted(face_indices)
        candidate_faces = list(self.faces)
        candidate_uv_maps = {name: [list(uvs) for uvs in faces] for name, faces in self.uv_maps.items()}
        result: dict[int, tuple[int, ...]] = {}
        work_count = 0

        for face_index in selected:
            face = self.faces[face_index]
            if len(face) == 3:
                result[face_index] = (face_index,)
                continue
            if len(face) > 1024:
                raise SceneError("Triangulation is limited to polygons with at most 1,024 corners")
            points = [self.vertices[index] for index in face]
            nx = ny = nz = 0.0
            for current, following in zip(points, points[1:] + points[:1]):
                nx += (current[1] - following[1]) * (current[2] + following[2])
                ny += (current[2] - following[2]) * (current[0] + following[0])
                nz += (current[0] - following[0]) * (current[1] + following[1])
            normal_length = math.sqrt(nx * nx + ny * ny + nz * nz)
            if not math.isfinite(normal_length) or normal_length <= 1e-12:
                raise SceneError(f"Cannot triangulate degenerate polygon {face_index}")
            normal = (nx / normal_length, ny / normal_length, nz / normal_length)
            origin = points[0]
            extent = max(
                max(point[axis] for point in points) - min(point[axis] for point in points)
                for axis in range(3)
            )
            tolerance = max(1e-9, extent * 1e-6)
            if any(abs(sum((point[axis] - origin[axis]) * normal[axis] for axis in range(3))) > tolerance
                   for point in points[1:]):
                raise SceneError(f"Cannot triangulate non-planar polygon {face_index}")
            reference = (1.0, 0.0, 0.0) if abs(normal[0]) < 0.9 else (0.0, 1.0, 0.0)
            axis_u = (reference[1] * normal[2] - reference[2] * normal[1],
                      reference[2] * normal[0] - reference[0] * normal[2],
                      reference[0] * normal[1] - reference[1] * normal[0])
            axis_length = math.sqrt(sum(value * value for value in axis_u))
            axis_u = tuple(value / axis_length for value in axis_u)
            axis_v = (normal[1] * axis_u[2] - normal[2] * axis_u[1],
                      normal[2] * axis_u[0] - normal[0] * axis_u[2],
                      normal[0] * axis_u[1] - normal[1] * axis_u[0])
            projected = [
                (sum((point[axis] - origin[axis]) * axis_u[axis] for axis in range(3)),
                 sum((point[axis] - origin[axis]) * axis_v[axis] for axis in range(3)))
                for point in points
            ]

            def cross2(a, b, c):
                return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

            def on_segment(a, b, point):
                return (min(a[0], b[0]) - tolerance <= point[0] <= max(a[0], b[0]) + tolerance
                        and min(a[1], b[1]) - tolerance <= point[1] <= max(a[1], b[1]) + tolerance)

            area = sum(a[0] * b[1] - b[0] * a[1]
                       for a, b in zip(projected, projected[1:] + projected[:1]))
            if not math.isfinite(area) or abs(area) <= tolerance * tolerance:
                raise SceneError(f"Cannot triangulate zero-area polygon {face_index}")
            orientation = 1.0 if area > 0.0 else -1.0
            corner_count = len(projected)
            for first in range(corner_count):
                a, b = projected[first], projected[(first + 1) % corner_count]
                for second in range(first + 1, corner_count):
                    if second == first or second == (first + 1) % corner_count:
                        continue
                    if first == (second + 1) % corner_count:
                        continue
                    c, d = projected[second], projected[(second + 1) % corner_count]
                    work_count += 1
                    if work_count > 2_000_000:
                        raise SceneError("Selected polygons are too complex to triangulate safely")
                    abc, abd = cross2(a, b, c), cross2(a, b, d)
                    cda, cdb = cross2(c, d, a), cross2(c, d, b)
                    if ((abc * abd < 0.0 and cda * cdb < 0.0)
                            or (abs(abc) <= tolerance and on_segment(a, b, c))
                            or (abs(abd) <= tolerance and on_segment(a, b, d))
                            or (abs(cda) <= tolerance and on_segment(c, d, a))
                            or (abs(cdb) <= tolerance and on_segment(c, d, b))):
                        raise SceneError(f"Cannot triangulate self-intersecting polygon {face_index}")

            remaining = list(range(corner_count))
            triangles: list[tuple[int, int, int]] = []
            while len(remaining) > 3:
                found_ear = False
                for position, current in enumerate(remaining):
                    previous = remaining[position - 1]
                    following = remaining[(position + 1) % len(remaining)]
                    if orientation * cross2(projected[previous], projected[current], projected[following]) <= tolerance:
                        continue
                    contains_point = False
                    for other in remaining:
                        if other in {previous, current, following}:
                            continue
                        work_count += 1
                        if work_count > 2_000_000:
                            raise SceneError("Selected polygons are too complex to triangulate safely")
                        signs = (
                            orientation * cross2(projected[previous], projected[current], projected[other]),
                            orientation * cross2(projected[current], projected[following], projected[other]),
                            orientation * cross2(projected[following], projected[previous], projected[other]),
                        )
                        if all(value >= -tolerance for value in signs):
                            contains_point = True
                            break
                    if contains_point:
                        continue
                    triangles.append((previous, current, following))
                    del remaining[position]
                    found_ear = True
                    break
                if not found_ear:
                    raise SceneError(f"Polygon {face_index} has no valid triangulation ear")
            triangles.append(tuple(remaining))
            if any(abs(cross2(projected[a], projected[b], projected[c])) <= tolerance
                   for a, b, c in triangles):
                raise SceneError(f"Triangulation would create a zero-area triangle in polygon {face_index}")

            generated_faces = [tuple(face[corner] for corner in triangle) for triangle in triangles]
            candidate_faces[face_index] = generated_faces[0]
            generated_indices = [face_index]
            for new_face in generated_faces[1:]:
                generated_indices.append(len(candidate_faces))
                candidate_faces.append(new_face)
            result[face_index] = tuple(generated_indices)
            for name, uv_faces in candidate_uv_maps.items():
                original_uvs = self.uv_maps[name][face_index]
                generated_uvs = [[original_uvs[corner] for corner in triangle] for triangle in triangles]
                uv_faces[face_index] = generated_uvs[0]
                uv_faces.extend(generated_uvs[1:])

        candidate = MeshData(list(self.vertices), candidate_faces, candidate_uv_maps, self.active_uv_map)
        candidate.validate()
        self._inherit_face_data(candidate)
        for source_index, output_indices in result.items():
            self._give_face_data(candidate, source_index, output_indices)
        self.faces = candidate.faces
        self.face_material_ids = candidate.face_material_ids
        self.face_smoothing = candidate.face_smoothing
        self.uv_maps = candidate.uv_maps
        return result

    def inset_face(self, face_index: int, amount: float) -> tuple[tuple[int, ...], int]:
        """Inset a convex polygon in its plane; concave or collapsed results fail safely."""
        if type(face_index) is not int or not 0 <= face_index < len(self.faces):
            raise SceneError("Face index is outside the mesh")
        amount = _number(amount, "Inset amount")
        if amount <= 0.0:
            raise SceneError("Inset amount must be greater than zero")
        face = self.faces[face_index]
        points = [self.vertices[index] for index in face]
        nx = ny = nz = 0.0
        for current, following in zip(points, points[1:] + points[:1]):
            nx += (current[1] - following[1]) * (current[2] + following[2])
            ny += (current[2] - following[2]) * (current[0] + following[0])
            nz += (current[0] - following[0]) * (current[1] + following[1])
        normal_length = math.sqrt(nx * nx + ny * ny + nz * nz)
        if not math.isfinite(normal_length) or normal_length <= 1e-12:
            raise SceneError("Cannot inset a degenerate or zero-area face")
        normal = (nx / normal_length, ny / normal_length, nz / normal_length)
        origin = points[0]
        first_edge = tuple(points[1][axis] - origin[axis] for axis in range(3))
        edge_length = math.sqrt(sum(component * component for component in first_edge))
        if edge_length <= 1e-12:
            raise SceneError("Cannot inset a face with a zero-length edge")
        axis_u = tuple(component / edge_length for component in first_edge)
        axis_v = (
            normal[1] * axis_u[2] - normal[2] * axis_u[1],
            normal[2] * axis_u[0] - normal[0] * axis_u[2],
            normal[0] * axis_u[1] - normal[1] * axis_u[0],
        )
        projected = [
            (
                sum((point[k] - origin[k]) * axis_u[k] for k in range(3)),
                sum((point[k] - origin[k]) * axis_v[k] for k in range(3)),
            )
            for point in points
        ]

        def cross2(a: tuple[float, float], b: tuple[float, float]) -> float:
            return a[0] * b[1] - a[1] * b[0]

        twice_area = sum(
            current[0] * following[1] - following[0] * current[1]
            for current, following in zip(projected, projected[1:] + projected[:1])
        )
        if abs(twice_area) <= 1e-12 or not math.isfinite(twice_area):
            raise SceneError("Cannot inset a degenerate polygon")
        orientation = 1.0 if twice_area > 0.0 else -1.0
        directions: list[tuple[float, float]] = []
        inward: list[tuple[float, float]] = []
        for current, following in zip(projected, projected[1:] + projected[:1]):
            dx, dy = following[0] - current[0], following[1] - current[1]
            length = math.hypot(dx, dy)
            if length <= 1e-12:
                raise SceneError("Cannot inset a polygon with a zero-length edge")
            directions.append((dx / length, dy / length))
            inward.append((-dy / length * orientation, dx / length * orientation))
        for index in range(len(face)):
            previous, current = directions[index - 1], directions[index]
            if cross2(previous, current) * orientation <= 1e-10:
                raise SceneError("This inset implementation supports strictly convex faces only")

        inset_2d: list[tuple[float, float]] = []
        for index, point in enumerate(projected):
            previous = (index - 1) % len(face)
            p0 = (point[0] + inward[previous][0] * amount, point[1] + inward[previous][1] * amount)
            p1 = (point[0] + inward[index][0] * amount, point[1] + inward[index][1] * amount)
            denominator = cross2(directions[previous], directions[index])
            if abs(denominator) <= 1e-10:
                raise SceneError("Inset collapsed where adjacent edges are parallel")
            delta = (p1[0] - p0[0], p1[1] - p0[1])
            t = cross2(delta, directions[index]) / denominator
            inset_2d.append((p0[0] + t * directions[previous][0], p0[1] + t * directions[previous][1]))

        for index, point in enumerate(inset_2d):
            current, following = projected[index], projected[(index + 1) % len(face)]
            edge = (following[0] - current[0], following[1] - current[1])
            to_point = (point[0] - current[0], point[1] - current[1])
            if cross2(edge, to_point) * orientation < 1e-9:
                raise SceneError("Inset amount collapses or crosses the face boundary")
        inset_area = sum(
            current[0] * following[1] - following[0] * current[1]
            for current, following in zip(inset_2d, inset_2d[1:] + inset_2d[:1])
        )
        if inset_area * orientation <= 1e-12 or abs(inset_area) >= abs(twice_area):
            raise SceneError("Inset amount collapses the face")

        candidate_vertices = list(self.vertices)
        inset_indices: list[int] = []
        for u, v in inset_2d:
            inset_indices.append(len(candidate_vertices))
            candidate_vertices.append(tuple(
                origin[axis] + axis_u[axis] * u + axis_v[axis] * v for axis in range(3)
            ))
        ring_faces = [
            (face[index], face[(index + 1) % len(face)], inset_indices[(index + 1) % len(face)], inset_indices[index])
            for index in range(len(face))
        ]
        candidate_faces = list(self.faces)
        candidate_faces[face_index] = ring_faces[0]
        ring_indices = [face_index]
        for ring_face in ring_faces[1:]:
            ring_indices.append(len(candidate_faces))
            candidate_faces.append(ring_face)
        central_face_index = len(candidate_faces)
        candidate_faces.append(tuple(inset_indices))

        candidate_uv_maps: dict[str, list[list[Vec2]]] = {}
        for map_name, face_uvs in self.uv_maps.items():
            original_uv = face_uvs[face_index]
            inset_uvs: list[Vec2] = []
            for point in inset_2d:
                mapped: Vec2 | None = None
                for index in range(1, len(face) - 1):
                    a, b, c = projected[0], projected[index], projected[index + 1]
                    denominator = cross2((b[0] - a[0], b[1] - a[1]), (c[0] - a[0], c[1] - a[1]))
                    alpha = cross2((point[0] - a[0], point[1] - a[1]), (c[0] - a[0], c[1] - a[1])) / denominator
                    beta = cross2((b[0] - a[0], b[1] - a[1]), (point[0] - a[0], point[1] - a[1])) / denominator
                    if alpha >= -1e-8 and beta >= -1e-8 and alpha + beta <= 1.0 + 1e-8:
                        mapped = tuple(
                            original_uv[0][channel] * (1.0 - alpha - beta)
                            + original_uv[index][channel] * alpha
                            + original_uv[index + 1][channel] * beta
                            for channel in range(2)
                        )  # type: ignore[assignment]
                        break
                if mapped is None:
                    raise SceneError("Could not map inset polygon into existing UV coordinates")
                inset_uvs.append(mapped)
            uv_faces = [list(coords) for coords in face_uvs]
            uv_ring = [
                [original_uv[index], original_uv[(index + 1) % len(face)], inset_uvs[(index + 1) % len(face)], inset_uvs[index]]
                for index in range(len(face))
            ]
            uv_faces[face_index] = uv_ring[0]
            uv_faces.extend(uv_ring[1:])
            uv_faces.append(inset_uvs)
            candidate_uv_maps[map_name] = uv_faces

        candidate = MeshData(candidate_vertices, candidate_faces, candidate_uv_maps, self.active_uv_map)
        candidate.validate()
        self._inherit_face_data(candidate)
        self._give_face_data(candidate, face_index, (*ring_indices, central_face_index))
        self.vertices = candidate.vertices
        self.faces = candidate.faces
        self.face_material_ids = candidate.face_material_ids
        self.face_smoothing = candidate.face_smoothing
        self.uv_maps = candidate.uv_maps
        return tuple(ring_indices), central_face_index

    def weld_by_distance(self, distance: float) -> tuple[list[int], int]:
        """Merge nearby vertices while preserving face-corner UV coordinates.

        The lowest-index vertex in each connected proximity cluster survives.
        The candidate topology is validated before replacing this mesh. A weld
        that would repeat a vertex within a polygon is rejected atomically.
        """
        distance = _number(distance, "Weld distance")
        if distance <= 0.0:
            raise SceneError("Weld distance must be greater than zero")
        count = len(self.vertices)
        if count > 2_000_000:
            raise SceneError("Weld-by-distance is limited to meshes with at most 2,000,000 vertices")
        if count < 2:
            return list(range(count)), 0

        parent = list(range(count))

        def root(index: int) -> int:
            while parent[index] != index:
                parent[index] = parent[parent[index]]
                index = parent[index]
            return index

        def union(left: int, right: int) -> None:
            left_root, right_root = root(left), root(right)
            if left_root != right_root:
                parent[max(left_root, right_root)] = min(left_root, right_root)

        bins: dict[tuple[int, int, int], list[int]] = defaultdict(list)
        distance_squared = distance * distance
        comparisons = 0
        comparison_limit = min(50_000_000, max(1_000_000, count * 128))
        for index, point in enumerate(self.vertices):
            scaled = tuple(component / distance for component in point)
            if any(not math.isfinite(component) for component in scaled):
                raise SceneError("Weld distance is too small for the mesh coordinate range")
            cell = tuple(math.floor(component) for component in scaled)
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for dz in (-1, 0, 1):
                        neighbor = (cell[0] + dx, cell[1] + dy, cell[2] + dz)
                        for other in bins.get(neighbor, ()):
                            comparisons += 1
                            if comparisons > comparison_limit:
                                raise SceneError("Weld search is too dense; use a smaller tolerance or simplify the mesh")
                            if sum((point[axis] - self.vertices[other][axis]) ** 2 for axis in range(3)) <= distance_squared:
                                union(index, other)
            bins[cell].append(index)

        remap: dict[int, int] = {}
        new_vertices: list[Vec3] = []
        old_to_new: list[int] = []
        for index in range(count):
            representative = root(index)
            if representative not in remap:
                remap[representative] = len(new_vertices)
                new_vertices.append(self.vertices[representative])
            old_to_new.append(remap[representative])
        welded = count - len(new_vertices)
        if not welded:
            return old_to_new, 0

        new_faces = [tuple(old_to_new[index] for index in face) for face in self.faces]
        for face_index, face in enumerate(new_faces):
            if len(set(face)) != len(face):
                raise SceneError(
                    f"Weld distance would collapse polygon {face_index}; lower the tolerance and retry"
                )
        candidate = MeshData(new_vertices, new_faces,
                             {name: [list(face_uv) for face_uv in uv_faces]
                              for name, uv_faces in self.uv_maps.items()}, self.active_uv_map)
        candidate.validate()
        self._inherit_face_data(candidate)
        self.vertices = candidate.vertices
        self.faces = candidate.faces
        self.face_material_ids = candidate.face_material_ids
        self.face_smoothing = candidate.face_smoothing
        self.uv_maps = candidate.uv_maps
        self.active_uv_map = candidate.active_uv_map
        return old_to_new, welded

    def to_dict(self) -> dict[str, Any]:
        result = {
            "vertices": [list(v) for v in self.vertices],
            "faces": [list(f) for f in self.faces],
            "uv_maps": {
                name: [[list(uv) for uv in face] for face in face_uvs]
                for name, face_uvs in sorted(self.uv_maps.items())
            },
            "active_uv_map": self.active_uv_map,
        }
        if self.face_material_ids:
            result["face_material_ids"] = list(self.face_material_ids)
        if self.face_smoothing:
            result["face_smoothing"] = list(self.face_smoothing)
        if self.seams:
            result["seams"] = [list(edge) for edge in self.seams]
        if self.creases:
            result["creases"] = [list(edge) for edge in self.creases]
        return result

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | MeshData) -> MeshData:
        if isinstance(data, MeshData):
            return data  # undo hands back geometry that an edit never touched
        if not isinstance(data, Mapping):
            raise SceneError("Mesh data must be an object")
        vertices = [_vector(v, 3, "Vertex") for v in data.get("vertices", [])]
        faces_data = data.get("faces", [])
        if not isinstance(faces_data, list):
            raise SceneError("Mesh faces must be a list")
        faces: list[tuple[int, ...]] = []
        for face in faces_data:
            if not isinstance(face, list):
                raise SceneError("Mesh face must be a list of vertex indices")
            faces.append(tuple(face))
        raw_uv_maps = data.get("uv_maps", {})
        if not isinstance(raw_uv_maps, dict):
            raise SceneError("Mesh UV maps must be a map")
        uv_maps: dict[str, list[list[Vec2]]] = {}
        for name, map_data in raw_uv_maps.items():
            if not isinstance(map_data, list):
                raise SceneError(f"UV map {name!r} must be a list")
            uv_maps[name] = [
                [_vector(uv, 2, f"UV map {name!r} coordinate") for uv in face_data]
                if isinstance(face_data, list) else face_data
                for face_data in map_data
            ]
        face_material_ids = data.get("face_material_ids", [])
        if not isinstance(face_material_ids, list):
            raise SceneError("Face material assignments must be a list")
        face_smoothing = data.get("face_smoothing", [])
        if not isinstance(face_smoothing, list):
            raise SceneError("Smoothing groups must be a list")
        seams = data.get("seams", [])
        if not isinstance(seams, list) or any(not isinstance(edge, (list, tuple)) for edge in seams):
            raise SceneError("Seams must be a list")
        creases = data.get("creases", [])
        if not isinstance(creases, list) or any(not isinstance(edge, (list, tuple)) for edge in creases):
            raise SceneError("Creases must be a list")
        mesh = cls(vertices, faces, uv_maps, data.get("active_uv_map"), face_material_ids, list(face_smoothing),
                   [tuple(edge) for edge in seams], [tuple(edge) for edge in creases])
        mesh.validate()
        return mesh


@dataclass
class Material:
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    name: str = "Material"
    diffuse_color: Vec4 = (0.8, 0.8, 0.8, 1.0)
    texture_maps: dict[str, str] = field(default_factory=dict)

    def validate(self) -> None:
        try:
            uuid.UUID(self.id)
        except (ValueError, TypeError, AttributeError) as exc:
            raise SceneError("Material ID must be a UUID") from exc
        if not isinstance(self.name, str) or not self.name or len(self.name) > 512:
            raise SceneError("Material name must contain 1-512 characters")
        color = _vector(self.diffuse_color, 4, "Diffuse color")
        if any(value < 0.0 or value > 1.0 for value in color):
            raise SceneError("Diffuse color components must be between 0 and 1")
        if not isinstance(self.texture_maps, dict):
            raise SceneError("Traditional texture maps must be a map")
        for role, asset_id in self.texture_maps.items():
            if role not in _MAP_ROLES or not isinstance(asset_id, str) or not asset_id:
                raise SceneError(f"Invalid traditional texture map assignment: {role!r}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "diffuse_color": list(self.diffuse_color),
            "texture_maps": dict(self.texture_maps),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Material:
        if not isinstance(data, Mapping):
            raise SceneError("Material data must be an object")
        material = cls(
            id=data.get("id", ""),
            name=data.get("name", ""),
            diffuse_color=_vector(data.get("diffuse_color"), 4, "Diffuse color"),
            texture_maps=data.get("texture_maps", {}),
        )
        material.validate()
        return material


_MODIFIER_DEFAULTS: dict[str, dict[str, Any]] = {
    "mirror": {"axis": "X", "merge_distance": 0.0001},
    "bevel": {"width": 0.05, "segments": 1},
    "shell": {"thickness": 0.05},
    "subdivision": {"levels": 1},
    **LINE_MODIFIERS,
    **DEFORMS,
    **SYMMETRY,
    **OPTIMIZE,
    **SLICE,
    **FFD,
    **EDITS,
}


def validate_modifiers(modifiers: Any) -> None:
    if not isinstance(modifiers, list) or len(modifiers) > 128:
        raise SceneError("Modifier stack must be a list of at most 128 modifiers")
    identifiers: set[str] = set()
    for index, modifier in enumerate(modifiers):
        if not isinstance(modifier, Mapping):
            raise SceneError(f"Modifier {index} must be an object")
        modifier_id = modifier.get("id")
        try:
            uuid.UUID(modifier_id)
        except (ValueError, TypeError, AttributeError) as exc:
            raise SceneError(f"Modifier {index} must have a UUID") from exc
        if modifier_id in identifiers:
            raise SceneError("Modifier IDs must be unique within an object")
        identifiers.add(modifier_id)
        name, kind, enabled, parameters = (modifier.get(key) for key in ("name", "type", "enabled", "parameters"))
        if not isinstance(name, str) or not name.strip() or len(name) > 128:
            raise SceneError(f"Modifier {index} name is invalid")
        if kind not in _MODIFIER_DEFAULTS:
            raise SceneError(f"Unsupported modifier type: {kind!r}")
        if type(enabled) is not bool:
            raise SceneError(f"Modifier {index} enabled state must be boolean")
        if not isinstance(parameters, Mapping) or set(parameters) != set(_MODIFIER_DEFAULTS[kind]):
            raise SceneError(f"{name} parameters do not match its {kind} modifier type")
        if kind == "mirror":
            if parameters["axis"] not in {"X", "Y", "Z"}:
                raise SceneError("Mirror axis must be X, Y, or Z")
            if _number(parameters["merge_distance"], "Mirror merge distance") < 0:
                raise SceneError("Mirror merge distance cannot be negative")
        elif kind == "bevel":
            if _number(parameters["width"], "Bevel width") <= 0:
                raise SceneError("Bevel width must be greater than zero")
            segments = parameters["segments"]
            if type(segments) is not int or not 1 <= segments <= 16:
                raise SceneError("Bevel segments must be an integer from 1 to 16")
        elif kind == "subdivision":
            levels = parameters["levels"]
            if type(levels) is not int or not 1 <= levels <= 3:
                raise SceneError("Subdivision levels must be an integer from 1 to 3")
        elif kind in LINE_MODIFIERS:
            wrong = shape_problem(kind, parameters)
            if wrong:
                raise SceneError(wrong)
        elif kind in DEFORMS:
            wrong = deform_problem(kind, parameters)
            if wrong:
                raise SceneError(wrong)
        elif kind in EDITS:
            wrong = edit_problem(parameters)
            if wrong:
                raise SceneError(wrong)
        elif kind in FFD:
            wrong = ffd_problem(parameters)
            if wrong:
                raise SceneError(wrong)
        elif kind in SLICE:
            wrong = slice_problem(parameters)
            if wrong:
                raise SceneError(wrong)
        elif kind in OPTIMIZE:
            wrong = optimize_problem(parameters)
            if wrong:
                raise SceneError(wrong)
        elif kind in SYMMETRY:
            wrong = symmetry_problem(parameters)
            if wrong:
                raise SceneError(wrong)
        elif _number(parameters["thickness"], "Shell thickness") <= 0:
            raise SceneError("Shell thickness must be greater than zero")


@dataclass
class SceneObject:
    id: str
    name: str
    mesh: MeshData
    position: Vec3 = (0.0, 0.0, 0.0)
    rotation_degrees: Vec3 = (0.0, 0.0, 0.0)
    scale: Vec3 = (1.0, 1.0, 1.0)
    material_id: str | None = None
    parent_id: str | None = None
    hidden: bool = False
    modifiers: list[dict[str, Any]] = field(default_factory=list)
    cloth_settings: dict[str, Any] | None = None
    skin_binding: SkinBinding | None = None
    unresolved_skin: UnresolvedSkinData | None = None
    source_metadata: dict[str, Any] | None = None
    collada_skin_controller: ColladaSkinControllerData | None = None
    shape: dict[str, Any] | None = None  # size and segments it was made from, see shapes.py
    # Three matrix rows from the mesh's starting space to the present one, once the pivot moved.
    pivot: list[tuple[float, float, float, float]] | None = None
    group: str | None = None  # "closed" or "open" for the head of a group, see groups.py
    spline: dict[str, Any] | None = None  # point types, closed and steps of a line, see splines.py
    frozen: bool = False  # in sight, but not to be selected or changed, see layers.py
    layer: str | None = None  # ``None`` is the Main layer
    below: str | None = None  # what is under an open Edit Poly, see edit_levels.py
    ao_map: str | None = None  # the picture made by AO Map, see ao_bake.py
    uvw_map: dict[str, Any] | None = None  # the frame its picture was laid on with, see uvw_map.py
    upload: dict[str, Any] | None = None  # how to make its LOD models and physics shape, see upload_models.py
    main_prim: bool = False  # the root when its group is uploaded, see main_prim.py
    # Width, depth and height of the hole a door or window cuts into its wall, see walls.py. It stays
    # when the door is edited by hand, so the hole does too.
    opening: list[float] | None = None
    light: dict[str, Any] | None = None  # what a light shines like, see lights.py; it has no surface
    painted_light: dict[str, Any] | None = None  # what the model wore before Paint Light

    def shown_mesh(self) -> MeshData:
        """The surface to draw, pick and export: the mesh after its modifiers."""
        if self.spline is not None:
            from .line_models import shown_mesh
            return shown_mesh(self)
        return self.mesh.evaluated(self.modifiers) if self.modifiers else self.mesh

    @property
    def mirrored(self) -> bool:
        """Whether the object's own scale turns its surface inside out."""
        return math.prod(math.copysign(1.0, value) for value in self.scale) < 0.0

    def validate(self) -> None:
        try:
            uuid.UUID(self.id)
        except (ValueError, TypeError, AttributeError) as exc:
            raise SceneError("Object ID must be a UUID") from exc
        if not isinstance(self.name, str) or not self.name or len(self.name) > 512:
            raise SceneError("Object name must contain 1-512 characters")
        self.mesh.validate()
        _vector(self.position, 3, "Object position")
        _vector(self.rotation_degrees, 3, "Object rotation")
        scale = _vector(self.scale, 3, "Object scale")
        if any(component == 0.0 for component in scale):
            raise SceneError("Object scale components must be non-zero")
        if self.group is not None:
            if self.group not in ("closed", "open"):
                raise SceneError("Group state must be closed or open")
            if (self.mesh.vertices or self.mesh.faces or self.modifiers or self.cloth_settings is not None
                    or self.skin_binding is not None):
                raise SceneError(f"{self.name} is a group and has no surface of its own. "
                                 "Open the group and select an object in it")
        if self.light is not None:
            from .lights import problem as light_problem
            if (self.mesh.vertices or self.mesh.faces or self.modifiers or self.group is not None or self.spline is not None
                    or self.shape is not None or self.pivot is not None or self.cloth_settings is not None
                    or self.skin_binding is not None or self.ao_map is not None or self.below is not None
                    or self.painted_light is not None):
                raise SceneError(f"{self.name} is a light and has no surface, so this does not work on it")
            wrong = light_problem(self.light)
            if wrong:
                raise SceneError(wrong)
        if self.painted_light is not None:
            from .lights import painted_problem
            wrong = painted_problem(self.painted_light)
            if wrong:
                raise SceneError(wrong)
        if self.spline is not None:
            from .splines import problem
            if (self.group is not None or self.mesh.faces or self.cloth_settings is not None
                    or self.skin_binding is not None or len(self.mesh.vertices) % 3):
                raise SceneError(f"{self.name} is a line and has no surface, so this does not work on it"
                                 if not self.modifiers else f"{self.name} is made from a line. "
                                 "Right-click it and choose Convert to Editable Poly first")
            wrong = problem(self.spline, len(self.mesh.vertices))
            if wrong:
                raise SceneError(wrong)
        if self.pivot is not None and (
                not isinstance(self.pivot, list) or len(self.pivot) != 3
                or any(_vector(row, 4, "Object pivot") is None for row in self.pivot)):
            raise SceneError("Object pivot must contain three rows")
        if self.parent_id is not None and not isinstance(self.parent_id, str):
            raise SceneError("Parent ID must be a string or null")
        if type(self.hidden) is not bool:
            raise SceneError("Object visibility state must be boolean")
        if type(self.frozen) is not bool or self.layer is not None and not isinstance(self.layer, str):
            raise SceneError("Object freeze state or layer is invalid")
        if self.material_id is not None and not isinstance(self.material_id, str):
            raise SceneError("Material ID must be a string or null")
        if self.ao_map is not None and (not isinstance(self.ao_map, str) or not self.ao_map):
            raise SceneError("The AO map must be the ID of a picture")
        if self.uvw_map is not None:
            from .uvw_map import problem as frame_problem
            wrong = frame_problem(self.uvw_map)
            if wrong:
                raise SceneError(wrong)
        if self.upload is not None:
            from .upload_models import problem as upload_problem
            wrong = upload_problem(self.upload)
            if wrong:
                raise SceneError(wrong)
        if type(self.main_prim) is not bool:
            raise SceneError("Main prim must be on or off")
        if self.opening is not None and (not isinstance(self.opening, list)
                                         or min(_vector(self.opening, 3, "Door or window size")) <= 0.0):
            raise SceneError("A door or window needs a size")
        if self.source_metadata is not None:
            if not isinstance(self.source_metadata, dict):
                raise SceneError("Object source metadata must be an object")
            try:
                encoded = json.dumps(self.source_metadata, ensure_ascii=False, allow_nan=False,
                                     separators=(",", ":")).encode("utf-8")
            except (TypeError, ValueError, UnicodeError) as exc:
                raise SceneError("Object source metadata must be finite JSON data") from exc
            if len(encoded) > 128 * 1024:
                raise SceneError("Object source metadata exceeds the 128 KiB limit")
        if self.collada_skin_controller is not None:
            try:
                self.collada_skin_controller.validate(len(self.mesh.vertices))
            except RiggingError as exc:
                raise SceneError(str(exc)) from exc
            if self.source_metadata is not None and self.source_metadata.get("format") == "collada":
                controller_meta = self.source_metadata.get("controller", {})
                if (not isinstance(controller_meta, dict)
                        or controller_meta.get("id") != self.collada_skin_controller.controller_id
                        or controller_meta.get("source_geometry_id") != self.collada_skin_controller.geometry_id):
                    raise SceneError("COLLADA skin-controller provenance does not match its source metadata")
                source_asset_id = self.source_metadata.get("source_document_asset_id")
                if (source_asset_id is not None
                        and self.collada_skin_controller.source_document_asset_id != source_asset_id):
                    raise SceneError("COLLADA controller source hash does not match its embedded attachment")
        if self.unresolved_skin is not None:
            try:
                self.unresolved_skin.validate(len(self.mesh.vertices))
            except RiggingError as exc:
                raise SceneError(str(exc)) from exc
            if self.unresolved_skin.source_linkage == "controller_instance":
                controller = self.collada_skin_controller
                if (controller is None or self.unresolved_skin.group_maps != [controller.joint_names]
                        or controller.review_status != "ready_for_creator_review"):
                    raise SceneError("COLLADA controller review data has no matching parsed source palette")
        validate_modifiers(self.modifiers)
        if self.modifiers:
            from .line_models import problem as misfit
            wrong = misfit(self) or (edit_misfit(self) if self.spline is None else None)
            if wrong:
                raise SceneError(wrong)
        if self.below is not None:
            wrong = ("An open Edit Poly cannot be a line or a group" if self.spline is not None or self.group is not None
                     else below_problem(self))
            if wrong:
                raise SceneError(wrong)
        if self.cloth_settings is not None:
            settings = self.cloth_settings
            if not isinstance(settings, dict) or set(settings) != {
                "enabled", "pinned_vertices", "stiffness", "damping", "gravity", "floor_height"
            }:
                raise SceneError("Cloth settings are invalid")
            if type(settings["enabled"]) is not bool or not settings["enabled"]:
                raise SceneError("Cloth must be enabled when cloth settings are present")
            pins = settings["pinned_vertices"]
            if (not isinstance(pins, list)
                    or any(type(index) is not int or not 0 <= index < len(self.mesh.vertices) for index in pins)
                    or len(set(pins)) != len(pins)):
                raise SceneError("Cloth pin selection contains invalid vertex indices")
            stiffness = _number(settings["stiffness"], "Cloth stiffness")
            damping = _number(settings["damping"], "Cloth damping")
            gravity = _number(settings["gravity"], "Cloth gravity")
            floor_height = _number(settings["floor_height"], "Cloth floor height")
            if not 0.01 <= stiffness <= 1.0:
                raise SceneError("Cloth stiffness must be from 0.01 to 1")
            if not 0.0 <= damping <= 0.25:
                raise SceneError("Cloth damping must be from 0 to 0.25")
            if not -100.0 <= gravity <= 100.0 or abs(floor_height) > 100_000.0:
                raise SceneError("Cloth gravity or floor height exceeds its safe range")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "mesh": self.mesh.to_dict(),
            "position": list(self.position),
            "rotation_degrees": list(self.rotation_degrees),
            "scale": list(self.scale),
            "material_id": self.material_id,
            "parent_id": self.parent_id,
            "hidden": self.hidden,
            "modifiers": self.modifiers,
            **({"cloth_settings": self.cloth_settings} if self.cloth_settings is not None else {}),
            **({"skin_binding": self.skin_binding.to_dict()} if self.skin_binding is not None else {}),
            **({"unresolved_skin": self.unresolved_skin.to_dict()} if self.unresolved_skin is not None else {}),
            **({"source_metadata": self.source_metadata} if self.source_metadata is not None else {}),
            **({"collada_skin_controller": self.collada_skin_controller.to_dict()}
               if self.collada_skin_controller is not None else {}),
            **({"shape": copy.deepcopy(self.shape)} if self.shape is not None else {}),
            **({"group": self.group} if self.group is not None else {}),
            **({"spline": copy.deepcopy(self.spline)} if self.spline is not None else {}),
            **({"pivot": [list(row) for row in self.pivot]} if self.pivot is not None else {}),
            **({"frozen": True} if self.frozen else {}),
            **({"layer": self.layer} if self.layer is not None else {}),
            **({"below": self.below} if self.below is not None else {}),
            **({"ao_map": self.ao_map} if self.ao_map is not None else {}),
            **({"uvw_map": copy.deepcopy(self.uvw_map)} if self.uvw_map is not None else {}),
            **({"upload": dict(self.upload)} if self.upload is not None else {}),
            **({"main_prim": True} if self.main_prim else {}),
            **({"opening": list(self.opening)} if self.opening is not None else {}),
            **({"light": copy.deepcopy(self.light)} if self.light is not None else {}),
            **({"painted_light": copy.deepcopy(self.painted_light)} if self.painted_light is not None else {}),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> SceneObject:
        if not isinstance(data, Mapping):
            raise SceneError("Scene object must be an object")
        obj = cls(
            id=data.get("id", ""),
            name=data.get("name", ""),
            mesh=MeshData.from_dict(data.get("mesh", {})),
            position=_vector(data.get("position", (0, 0, 0)), 3, "Object position"),
            rotation_degrees=_vector(data.get("rotation_degrees", (0, 0, 0)), 3, "Object rotation"),
            scale=_vector(data.get("scale", (1, 1, 1)), 3, "Object scale"),
            material_id=data.get("material_id"),
            parent_id=data.get("parent_id"),
            hidden=data.get("hidden", False),
            modifiers=data.get("modifiers", []),
            cloth_settings=data.get("cloth_settings"),
            skin_binding=(SkinBinding.from_dict(data["skin_binding"])
                          if data.get("skin_binding") is not None else None),
            unresolved_skin=(UnresolvedSkinData.from_dict(data["unresolved_skin"])
                             if data.get("unresolved_skin") is not None else None),
            source_metadata=data.get("source_metadata"),
            collada_skin_controller=(ColladaSkinControllerData.from_dict(data["collada_skin_controller"])
                                     if data.get("collada_skin_controller") is not None else None),
            shape=readable_record(data.get("shape")),
            pivot=([_vector(row, 4, "Object pivot") for row in data["pivot"]]
                   if isinstance(data.get("pivot"), (list, tuple)) else None),
            group=data.get("group"),
            spline=copy.deepcopy(data.get("spline")),
            frozen=data.get("frozen", False),
            layer=data.get("layer"),
            below=data.get("below"),
            ao_map=data.get("ao_map"),
            uvw_map=copy.deepcopy(data.get("uvw_map")),
            upload=data.get("upload"),
            main_prim=data.get("main_prim", False),
            opening=(list(data["opening"]) if isinstance(data.get("opening"), (list, tuple)) else data.get("opening")),
            light=copy.deepcopy(data.get("light")),
            painted_light=copy.deepcopy(data.get("painted_light")),
        )
        obj.validate()
        return obj


def _shape_settings(kind: str, **settings) -> tuple[str, dict[str, Any]] | None:
    """Settings to remember, or ``None`` for sizes outside what the shape editor offers."""
    try:
        fitted = fitted_settings(kind, settings)
    except ValueError:
        return None
    return (kind, fitted) if all(fitted[key] == value for key, value in settings.items()) else None


@dataclass
class Scene:
    objects: dict[str, SceneObject] = field(default_factory=dict)
    materials: dict[str, Material] = field(default_factory=dict)
    skeletons: dict[str, Skeleton] = field(default_factory=dict)
    animation_clips: dict[str, AnimationClip] = field(default_factory=dict)
    active_animation_clip_id: str | None = None
    animation_frame: float = 1.0
    protected_components: dict[str, str] = field(default_factory=dict)
    active_object_id: str | None = None
    selected_object_ids: list[str] = field(default_factory=list)
    selection_mode: str = "object"
    component_object_id: str | None = None
    selected_vertex_indices: list[int] = field(default_factory=list)
    selected_edges: list[tuple[int, int]] = field(default_factory=list)
    selected_face_indices: list[int] = field(default_factory=list)
    selection_sets: dict[str, dict[str, Any]] = field(default_factory=dict)
    units: str = "meters"
    reference_pictures: dict[str, ReferencePicture] = field(default_factory=dict)  # in the order they were added
    layers: dict[str, Layer] = field(default_factory=dict)
    active_layer_id: str | None = None  # where new objects go; ``None`` is the Main layer
    isolated: list[str] | None = None  # while only some objects are shown: the ones that were hidden before
    background_light: float = 0.3  # how bright it is where no light reaches, see lights.py

    def asset_ids(self) -> set[str]:
        """Every embedded image this scene needs."""
        return ({asset_id for material in self.materials.values() for asset_id in material.texture_maps.values()}
                | {picture.asset_id for picture in self.reference_pictures.values()}
                | {obj.ao_map for obj in self.objects.values() if obj.ao_map})

    def create_skeleton(self, name: str, skeleton_id: str | None = None) -> Skeleton:
        if not isinstance(name, str) or not name.strip() or len(name) > 256:
            raise SceneError("Skeleton name must contain 1-256 characters")
        try:
            resolved = str(uuid.UUID(skeleton_id)) if skeleton_id else str(uuid.uuid4())
        except (ValueError, TypeError, AttributeError) as exc:
            raise SceneError("Skeleton ID must be a UUID") from exc
        if resolved in self.skeletons:
            raise SceneError("Skeleton ID already exists")
        rig = Skeleton(resolved, name.strip(), bones=[Bone(str(uuid.uuid4()), "Root", None,
                                                            (0.0, 0.0, 0.0), (0.0, 0.0, 1.0))])
        rig.validate()
        self.skeletons[rig.id] = rig
        return rig

    def create_classic_avatar_skeleton(self, name: str = "OpenSim Classic Avatar") -> Skeleton:
        if not isinstance(name, str) or not name.strip() or len(name) > 256:
            raise SceneError("Skeleton name must contain 1-256 characters")
        rig = create_classic_skeleton(name.strip())
        if rig.id in self.skeletons:
            raise SceneError("Skeleton ID already exists")
        self.skeletons[rig.id] = rig
        return rig

    def add_bone(self, skeleton_id: str, name: str, head: Vec3, tail: Vec3,
                 parent_id: str | None = None, bone_id: str | None = None) -> Bone:
        rig = self._skeleton(skeleton_id)
        if len(rig.bones) >= 256:
            raise SceneError("A skeleton may contain at most 256 bones")
        try:
            resolved = str(uuid.UUID(bone_id)) if bone_id else str(uuid.uuid4())
        except (ValueError, TypeError, AttributeError) as exc:
            raise SceneError("Bone ID must be a UUID") from exc
        bone = Bone(resolved, name, parent_id, head, tail)
        try:
            bone.validate()
            if any(item.id == resolved for item in rig.bones):
                raise RiggingError("Bone ID already exists")
            if any(item.name.casefold() == bone.name.casefold() for item in rig.bones):
                raise RiggingError("Bone names must be unique within a skeleton")
            if parent_id is not None and all(item.id != parent_id for item in rig.bones):
                raise RiggingError("Bone parent does not exist in this skeleton")
            rig.bones.append(bone)
            rig.validate()
        except RiggingError as exc:
            if rig.bones and rig.bones[-1] is bone:
                rig.bones.pop()
            raise SceneError(str(exc)) from exc
        return bone

    def bind_mesh(self, object_id: str, skeleton_id: str) -> None:
        obj, rig = self._object(object_id), self._skeleton(skeleton_id)
        if obj.unresolved_skin is not None:
            raise SceneError("Resolve the imported vertex-group map before binding this mesh")
        if obj.skin_binding is not None:
            raise SceneError("Mesh is already bound to a skeleton")
        if object_id in rig.bound_object_ids():
            raise SceneError("Mesh is already listed in this skeleton's bindings")
        # New manual binds capture the complete local/parent transform as the
        # mesh-local to skeleton-space basis. Imported bindings retain their
        # independently sourced bind data.
        from .viewport_render import _world_matrices
        world = _world_matrices(self)[object_id]
        binding = SkinBinding(skeleton_id, list(obj.mesh.vertices),
                              [{} for _ in obj.mesh.vertices], None, "manual", world)
        if rig.mesh_object_id is None:
            rig.mesh_object_id = object_id  # schema-1 compatibility alias
        rig.mesh_object_ids.append(object_id)
        obj.skin_binding = binding

    def unresolved_skin_candidate(self, object_id: str, skeleton_id: str, group_map_index: int,
                                  bone_ids: list[str | None]) -> tuple[SkinBinding, dict[str, int]]:
        """Build an explicit group-to-bone candidate without changing the scene."""
        obj, rig = self._object(object_id), self._skeleton(skeleton_id)
        unresolved = obj.unresolved_skin
        if unresolved is None:
            raise SceneError("Selected mesh has no unresolved imported skin data")
        if (type(group_map_index) is not int or not 0 <= group_map_index < len(unresolved.group_maps)):
            raise SceneError("Select a valid imported vertex-group map")
        group_map = unresolved.group_maps[group_map_index]
        if not isinstance(bone_ids, list) or len(bone_ids) != len(group_map):
            raise SceneError("The explicit group-to-bone choices do not match the selected source map")
        candidate_check = self.unresolved_skin_diagnostics(object_id, skeleton_id)["candidates"][group_map_index]
        if not candidate_check["preview_valid"]:
            issues = candidate_check["contradictions"]
            raise SceneError("Imported skin candidate failed integrity checks: " + "; ".join(issues[:4]))
        bone_id_by_name = {bone.name.casefold(): bone.id for bone in rig.bones}
        valid_bones = set(bone_id_by_name.values())
        index_to_bone: dict[int, str] = {}
        for index, (source_name, bone_id) in enumerate(zip(group_map, bone_ids)):
            if bone_id is None:
                continue
            if not isinstance(bone_id, str) or bone_id not in valid_bones:
                raise SceneError(f"Source group {source_name!r} maps to an unknown target bone")
            index_to_bone[index] = bone_id
        weights = []
        normalized_rows = 0
        unweighted_vertices = 0
        invalid_indices = sorted({index for raw_row in unresolved.indexed_weights for index in raw_row
                                  if type(index) is not int or not 0 <= index < len(group_map)}, key=str)
        if invalid_indices:
            raise SceneError(
                "The selected source group map does not cover weight indices: "
                + ", ".join(str(index) for index in invalid_indices[:12])
            )
        for vertex_index, raw_row in enumerate(unresolved.indexed_weights):
            row: dict[str, float] = {}
            for group_index, weight in raw_row.items():
                if weight == 0.0:
                    continue
                bone_id = index_to_bone.get(group_index)
                if bone_id is None:
                    source_name = group_map[group_index] if group_index < len(group_map) else f"index {group_index}"
                    raise SceneError(
                        f"Vertex {vertex_index} has weight on unresolved source group {source_name!r}; "
                        "map every weighted group before binding."
                    )
                row[bone_id] = row.get(bone_id, 0.0) + float(weight)
            total = sum(row.values())
            if total > 0.0:
                if not math.isclose(total, 1.0, rel_tol=1e-6, abs_tol=1e-6):
                    normalized_rows += 1
                row = {bone_id: weight / total for bone_id, weight in row.items()}
            else:
                unweighted_vertices += 1
            weights.append(row)
        binding = SkinBinding(skeleton_id, list(obj.mesh.vertices), weights,
                              copy.deepcopy(weights), "user_approved_import")
        binding.source_weights = copy.deepcopy(weights)
        if (obj.collada_skin_controller is not None and unresolved.source_linkage == "controller_instance"
                and obj.collada_skin_controller.bind_shape_matrix is not None):
            controller = obj.collada_skin_controller
            from .rigging import _inverse_affine_matrix
            mapping_by_name = {bone.name: bone.id for bone in rig.bones}
            binding.controller_bind_globals = {
                mapping_by_name[name]: _inverse_affine_matrix(
                    tuple(tuple(float(controller.inverse_bind_matrices[index][row * 4 + column])
                                for column in range(4)) for row in range(4)),
                    f"COLLADA inverse bind for {name!r}")
                for index, name in enumerate(controller.joint_names)
                if name in mapping_by_name
            }
        try:
            binding.validate(len(obj.mesh.vertices), valid_bones)
        except RiggingError as exc:
            raise SceneError(str(exc)) from exc
        diagnostics = self.unresolved_skin_diagnostics(object_id, skeleton_id)
        candidate = diagnostics["candidates"][group_map_index]
        return binding, {"normalized_rows": normalized_rows, "unweighted_vertices": unweighted_vertices,
                         "mapped_groups": len(index_to_bone), "source_groups": len(group_map),
                         "candidate_id": candidate["candidate_id"],
                         "fingerprint": self.unresolved_skin_fingerprint(
                             object_id, skeleton_id, group_map_index, bone_ids),
                         "evidence": candidate}

    def _collada_bind_context(self, object_id: str, skeleton_id: str) -> tuple[str, str]:
        obj, rig = self._object(object_id), self._skeleton(skeleton_id)
        controller = obj.collada_skin_controller
        if controller is None or obj.unresolved_skin is None \
                or obj.unresolved_skin.source_linkage != "controller_instance":
            raise SceneError("Select an unresolved COLLADA controller with its own weight rows")
        source_controller = controller.to_dict()
        source_controller.pop("creator_bind_override", None)
        source_controller["version"] = 1
        source_payload = {
            "object_id": obj.id, "attachment": controller.source_document_asset_id,
            "controller": source_controller, "mesh": obj.mesh.to_dict(),
            "transform": [obj.position, obj.rotation_degrees, obj.scale, obj.parent_id],
        }
        skeleton_payload = {
            "skeleton_id": rig.id,
            "bones": [{"id": bone.id, "name": bone.name, "parent_id": bone.parent_id,
                       "rest_matrix": bone.rest_matrix, "inverse_bind_matrix": bone.inverse_bind_matrix,
                       "inverse_bind_source": bone.inverse_bind_source,
                       "rest_transform_source": bone.rest_transform_source,
                       "use_deform": bone.use_deform} for bone in rig.bones],
        }
        def digest(value):
            return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                              allow_nan=False).encode("utf-8")).hexdigest()
        return digest(source_payload), digest(skeleton_payload)

    @staticmethod
    def _collada_bind_override_hash(source_fingerprint: str, skeleton_fingerprint: str,
                                    matrices: Mapping[str, list[float]]) -> str:
        payload = {"source": source_fingerprint, "skeleton": skeleton_fingerprint,
                   "matrices": {name: list(matrices[name]) for name in sorted(matrices)}}
        return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"),
                                          allow_nan=False).encode("utf-8")).hexdigest()

    def collada_bind_override_review(self, object_id: str, skeleton_id: str) -> dict[str, Any]:
        """Read-only source/effective bind report for a creator-authored override."""
        obj, rig = self._object(object_id), self._skeleton(skeleton_id)
        controller = obj.collada_skin_controller
        if controller is None or obj.unresolved_skin is None \
                or obj.unresolved_skin.source_linkage != "controller_instance":
            raise SceneError("Select an unresolved COLLADA skin controller")
        matches = [item for item in self.skeletons.values()
                   if item.profile_id == "collada_controller_import"
                   and [bone.name for bone in item.bones] == controller.joint_names]
        if len(matches) != 1 or matches[0].id != rig.id:
            raise SceneError("Controller skeleton is missing, changed, or ambiguous")
        try:
            source_fingerprint, skeleton_fingerprint = self._collada_bind_context(object_id, skeleton_id)
            source_report = collada_bind_pose_report(
                rig, controller, [bone.id for bone in rig.bones]
            )
        except RiggingError as exc:
            raise SceneError(f"COLLADA bind review data is invalid: {exc}") from exc
        record = controller.creator_bind_override
        stale = bool(record and (record["skeleton_id"] != skeleton_id
                                 or record["source_fingerprint"] != source_fingerprint
                                 or record["skeleton_fingerprint"] != skeleton_fingerprint))
        matrices = record["inverse_bind_matrices"] if record and not stale else {}
        try:
            effective_report = collada_bind_pose_report(
                rig, controller, [bone.id for bone in rig.bones],
                inverse_bind_overrides=matrices,
            )
        except RiggingError as exc:
            raise SceneError(f"Creator-authored bind override is invalid: {exc}") from exc
        override_hash = self._collada_bind_override_hash(
            source_fingerprint, skeleton_fingerprint, matrices
        )
        required_overrides = set(source_report["mismatched_joint_names"])
        approved = bool(record and not stale and record["approved"]
                        and record["approval_fingerprint"] == override_hash
                        and effective_report["valid"])
        return {
            "source_report": source_report, "effective_report": effective_report,
            "source_fingerprint": source_fingerprint,
            "skeleton_fingerprint": skeleton_fingerprint,
            "context_fingerprint": hashlib.sha256(
                (source_fingerprint + skeleton_fingerprint).encode("ascii")
            ).hexdigest(),
            "override_fingerprint": override_hash,
            "override_count": len(matrices), "joint_count": len(controller.joint_names),
            "required_override_count": len(required_overrides),
            "missing_joints": [name for name in controller.joint_names
                               if name in required_overrides and name not in matrices],
            "stale": stale, "approved": approved,
            "provenance": record.get("provenance") if record else None,
        }

    def set_collada_bind_override(self, object_id: str, skeleton_id: str, joint_name: str,
                                  matrix_values: list[float], expected_fingerprint: str) -> dict[str, Any]:
        obj = self._object(object_id)
        controller = obj.collada_skin_controller
        if controller is None or obj.skin_binding is not None:
            raise SceneError("Bind overrides can only be authored for an unresolved COLLADA controller")
        review = self.collada_bind_override_review(object_id, skeleton_id)
        if review["context_fingerprint"] != expected_fingerprint:
            raise SceneError("Controller, geometry, or skeleton changed; refresh the bind review")
        if review["stale"]:
            raise SceneError("Existing bind overrides are stale; clear them before authoring new matrices")
        if joint_name not in controller.joint_names:
            raise SceneError("Selected joint is not in the controller palette")
        if controller.creator_bind_override and controller.creator_bind_override["approved"]:
            raise SceneError("Approved overrides are immutable; return the binding to unresolved before editing")
        if not isinstance(matrix_values, list) or len(matrix_values) != 16:
            raise SceneError("Enter exactly 16 row-major finite inverse-bind values")
        flat = [_number(value, "Creator inverse-bind matrix value") for value in matrix_values]
        matrix = tuple(tuple(flat[row * 4 + column] for column in range(4)) for row in range(4))
        try:
            checked = Bone._validated_matrix(matrix, f"creator inverse-bind override for {joint_name}")
        except RiggingError as exc:
            raise SceneError(str(exc)) from exc
        record = copy.deepcopy(controller.creator_bind_override)
        if record is None:
            record = {"version": 1, "provenance": "creator_authored", "skeleton_id": skeleton_id,
                      "source_fingerprint": review["source_fingerprint"],
                      "skeleton_fingerprint": review["skeleton_fingerprint"],
                      "inverse_bind_matrices": {}, "approved": False, "approval_fingerprint": None}
        record["inverse_bind_matrices"][joint_name] = [value for row in checked for value in row]
        controller.creator_bind_override = record
        self.validate()
        return self.collada_bind_override_review(object_id, skeleton_id)

    def clear_collada_bind_overrides(self, object_id: str, skeleton_id: str,
                                     expected_fingerprint: str) -> None:
        obj = self._object(object_id)
        controller = obj.collada_skin_controller
        if controller is None or controller.creator_bind_override is None:
            raise SceneError("There are no creator-authored bind overrides to clear")
        review = self.collada_bind_override_review(object_id, skeleton_id)
        if review["context_fingerprint"] != expected_fingerprint:
            raise SceneError("Controller or skeleton changed; refresh before clearing overrides")
        if obj.skin_binding is not None:
            raise SceneError("Return the approved binding to unresolved before clearing overrides")
        controller.creator_bind_override = None
        self.validate()

    def reset_collada_bind_override_joint(self, object_id: str, skeleton_id: str,
                                          joint_name: str, expected_fingerprint: str) -> dict[str, Any]:
        """Remove one creator entry, returning that joint to its immutable source matrix."""
        obj = self._object(object_id)
        controller = obj.collada_skin_controller
        if controller is None or obj.skin_binding is not None or controller.creator_bind_override is None:
            raise SceneError("A draft COLLADA bind override is required to reset one joint")
        review = self.collada_bind_override_review(object_id, skeleton_id)
        if review["context_fingerprint"] != expected_fingerprint or review["stale"]:
            raise SceneError("Controller or skeleton changed; refresh before resetting an override")
        if controller.creator_bind_override["approved"]:
            raise SceneError("Approved overrides are immutable; use Undo to return the controller to draft state")
        if joint_name not in controller.creator_bind_override["inverse_bind_matrices"]:
            raise SceneError("The selected joint has no creator-authored override to reset")
        del controller.creator_bind_override["inverse_bind_matrices"][joint_name]
        if not controller.creator_bind_override["inverse_bind_matrices"]:
            controller.creator_bind_override = None
        self.validate()
        return self.collada_bind_override_review(object_id, skeleton_id)

    def approve_collada_bind_override(self, object_id: str, skeleton_id: str,
                                      expected_override_fingerprint: str) -> dict[str, Any]:
        """Commit a fully reviewed creator override as a per-mesh binding."""
        obj, rig = self._object(object_id), self._skeleton(skeleton_id)
        controller, unresolved = obj.collada_skin_controller, obj.unresolved_skin
        if controller is None or unresolved is None or obj.skin_binding is not None:
            raise SceneError("Only an unresolved COLLADA controller can receive bind override approval")
        review = self.collada_bind_override_review(object_id, skeleton_id)
        if review["stale"] or review["override_fingerprint"] != expected_override_fingerprint:
            raise SceneError("Bind override changed after review; refresh and preview it again")
        if review["missing_joints"]:
            raise SceneError(
                f"Creator bind overrides are incomplete: {len(review['missing_joints'])} of "
                f"{review['joint_count']} joints still use source matrices"
            )
        if not review["effective_report"]["valid"]:
            report = review["effective_report"]
            raise SceneError(
                f"Creator bind overrides do not establish a neutral bind for every joint; "
                f"maximum residual {report['matrix_residual_max']:.6g} at {report['worst_joint']}"
            )
        maps = [index for index, values in enumerate(unresolved.group_maps)
                if values == controller.joint_names]
        if (len(maps) != 1 or unresolved.group_map_record_ids is None
                or unresolved.group_map_record_ids[maps[0]] != controller.controller_id):
            raise SceneError("Controller-owned weight rows or palette provenance changed")
        bone_ids = [bone.id for bone in rig.bones]
        binding, candidate = self.unresolved_skin_candidate(obj.id, rig.id, maps[0], bone_ids)
        matrices = controller.creator_bind_override["inverse_bind_matrices"]
        binding.inverse_bind_overrides = {
            bone.id: tuple(tuple(float(matrices[bone.name][row * 4 + column])
                                 for column in range(4)) for row in range(4))
            for bone in rig.bones if bone.name in matrices
        }
        binding.binding_origin = "creator_authored_override"
        binding.validate(len(obj.mesh.vertices), {bone.id for bone in rig.bones})
        old_binding = obj.skin_binding
        old_mesh_ids, old_alias = list(rig.mesh_object_ids), rig.mesh_object_id
        old_decisions = list(unresolved.review_decisions)
        old_record = copy.deepcopy(controller.creator_bind_override)
        try:
            controller.creator_bind_override["approved"] = True
            controller.creator_bind_override["approval_fingerprint"] = expected_override_fingerprint
            obj.skin_binding = binding
            if rig.mesh_object_id is None:
                rig.mesh_object_id = obj.id
            if obj.id not in rig.mesh_object_ids:
                rig.mesh_object_ids.append(obj.id)
            unresolved.review_decisions.append({
                "candidate_id": candidate["candidate_id"], "decision": "approved",
                "skeleton_id": rig.id, "fingerprint": candidate["fingerprint"],
                "evidence": {"binding": "creator_approved_import",
                             "bind_override_provenance": "creator_authored",
                             "bind_override_fingerprint": expected_override_fingerprint},
            })
            self.validate()
        except Exception:
            controller.creator_bind_override = old_record
            obj.skin_binding = old_binding
            rig.mesh_object_ids, rig.mesh_object_id = old_mesh_ids, old_alias
            unresolved.review_decisions = old_decisions
            raise
        return {"object_id": obj.id, "skeleton_id": rig.id,
                "binding_origin": binding.binding_origin,
                "bind_override_provenance": "creator_authored",
                "override_joint_count": len(matrices),
                "source_inverse_bind_unchanged": True,
                "geometry_unchanged": True}

    def collada_controller_diagnostic_preview(self, object_id: str, bone_id: str, *,
                                              pose_rotation_degrees=(0.0, 0.0, 15.0),
                                              pose_translation=(0.0, 0.0, 0.0),
                                              use_creator_bind_overrides: bool = False,
                                              cancel_event=None) -> dict[str, Any]:
        """Evaluate an unapproved DAE controller on a detached skeleton copy.

        This is a diagnostic only. It does not bind the object, change the
        controller source arrays, write geometry, or record creator approval.
        """
        obj = self._object(object_id)
        controller = obj.collada_skin_controller
        unresolved = obj.unresolved_skin
        metadata = obj.source_metadata or {}
        controller_meta = metadata.get("controller", {}) if isinstance(metadata, dict) else {}
        if (controller is None or unresolved is None or obj.skin_binding is not None
                or unresolved.source_linkage != "controller_instance"):
            raise SceneError("Select an unresolved imported COLLADA skin controller for diagnostic review")
        if (controller.review_status != "ready_for_creator_review"
                or not isinstance(controller_meta, dict)
                or controller_meta.get("kind") != "skin"
                or controller_meta.get("status") != "parsed_unbound"
                or controller_meta.get("id") != controller.controller_id
                or controller_meta.get("source_geometry_id") != controller.geometry_id
                or controller.source_document_asset_id is None
                or controller.source_document_asset_id != metadata.get("source_document_asset_id")):
            raise SceneError("COLLADA controller provenance is incomplete, blocked, or stale")
        try:
            controller.validate(len(obj.mesh.vertices))
            unresolved.validate(len(obj.mesh.vertices))
        except RiggingError as exc:
            raise SceneError(f"COLLADA controller data failed validation: {exc}") from exc
        map_matches = [index for index, group_map in enumerate(unresolved.group_maps)
                       if group_map == controller.joint_names]
        if len(map_matches) != 1:
            raise SceneError("Controller palette no longer has one exact controller-owned weight-map association")
        map_index = map_matches[0]
        if (unresolved.group_map_record_ids is None
                or unresolved.group_map_record_ids[map_index] != controller.controller_id):
            raise SceneError("Controller weight-map provenance is missing or stale")
        matching_rigs = [rig for rig in self.skeletons.values()
                         if rig.profile_id == "collada_controller_import"
                         and len(rig.bones) == len(controller.joint_names)
                         and [bone.name for bone in rig.bones] == controller.joint_names]
        if len(matching_rigs) != 1:
            raise SceneError("Controller skeleton is missing or ambiguous; no diagnostic pose was applied")
        rig = matching_rigs[0]
        by_name = {bone.name: bone for bone in rig.bones}
        bone = by_name.get(next((item.name for item in rig.bones if item.id == bone_id), ""))
        if bone is None or bone.name not in controller.joint_names or not bone.use_deform:
            raise SceneError("Select a deform joint from this controller's verified palette")
        override_record = controller.creator_bind_override
        override_matrices = {}
        if use_creator_bind_overrides:
            review = self.collada_bind_override_review(obj.id, rig.id)
            if review["stale"]:
                raise SceneError("Creator bind override is stale after a source, geometry, or skeleton change")
            if not override_record or not override_record["inverse_bind_matrices"]:
                raise SceneError("No creator-authored bind overrides are available to preview")
            override_matrices = override_record["inverse_bind_matrices"]
        try:
            bind_report = collada_bind_pose_report(
                rig, controller, [by_name[name].id for name in controller.joint_names],
                inverse_bind_overrides=override_matrices,
            )
        except RiggingError as exc:
            raise SceneError(f"COLLADA bind-pose data cannot be checked: {exc}") from exc
        if not bind_report["valid"]:
            names = ", ".join(bind_report["mismatched_joints"][:5]) or bind_report["worst_joint"]
            details = bind_report.get("largest_joint_residuals", [])
            mismatches = bind_report.get("mismatched_joint_details", [])
            worst_detail = mismatches[0] if mismatches else (details[0] if details else None)
            reason_summary = (", ".join(worst_detail.get("failure_reasons", []))
                              if worst_detail else "unresolved palette or bind data")
            input_summary = ""
            if worst_detail and worst_detail.get("joint") == bind_report["worst_joint"]:
                def vector_text(values):
                    return "(" + ", ".join(f"{float(value):.6g}" for value in values) + ")"
                input_summary = (
                    f"; worst-joint inputs: rest global translation "
                    f"{vector_text(worst_detail['joint_global_translation'])}, inverse-bind translation "
                    f"{vector_text(worst_detail['inverse_bind_translation'])}, product translation "
                    f"{vector_text(worst_detail['bind_product_translation'])}, linear residual "
                    f"{worst_detail['bind_product_linear_residual']:.6g}"
                )
            raise SceneError(
                f"COLLADA controller bind data is invalid ({reason_summary}) "
                f"(maximum controller-bind residual {bind_report['matrix_residual_max']:.6g} at "
                f"{bind_report['worst_joint']}); "
                f"diagnostic deformation is blocked. Review: {names}{input_summary}"
            )
        mapping = [by_name[name].id for name in controller.joint_names]
        try:
            binding, candidate_report = self.unresolved_skin_candidate(
                obj.id, rig.id, map_index, mapping
            )
        except (KeyError, ValueError, RiggingError) as exc:
            raise SceneError(f"Controller weights cannot be evaluated safely: {exc}") from exc
        if override_matrices:
            binding.inverse_bind_overrides = {
                by_name[name].id: tuple(tuple(float(values[row * 4 + column])
                                             for column in range(4)) for row in range(4))
                for name, values in override_matrices.items()
            }
            binding.binding_origin = "creator_authored_override"
            binding.validate(len(obj.mesh.vertices), {item.id for item in rig.bones})
        preview_rig = copy.deepcopy(rig)
        if override_matrices:
            from .rigging import _inverse_affine_matrix
            binding.controller_bind_globals = {
                by_name[name].id: _inverse_affine_matrix(
                    tuple(tuple(float(override_matrices.get(name, controller.inverse_bind_matrices[index])[
                                              row * 4 + column]) for column in range(4))
                          for row in range(4)), f"COLLADA inverse bind for {name!r}")
                for index, name in enumerate(controller.joint_names)
            }
        preview_bone = next(item for item in preview_rig.bones if item.id == bone_id)
        if (not isinstance(pose_rotation_degrees, (tuple, list)) or len(pose_rotation_degrees) != 3
                or not isinstance(pose_translation, (tuple, list)) or len(pose_translation) != 3):
            raise SceneError("Diagnostic pose rotation and translation must each contain three values")
        rotation = tuple(_number(value, "Diagnostic pose rotation") for value in pose_rotation_degrees)
        translation = tuple(_number(value, "Diagnostic pose translation") for value in pose_translation)
        if any(abs(value) > 360.0 for value in rotation) or any(abs(value) > 10.0 for value in translation):
            raise SceneError("Diagnostic pose exceeds the safe 360-degree / 10-meter limit")
        preview_bone.pose_rotation_degrees = rotation
        preview_bone.pose_translation = translation
        from .task_control import check_cancelled
        check_cancelled(cancel_event)
        try:
            vertices = deformed_vertices(preview_rig, binding, cancel_event=cancel_event)
        except RiggingError as exc:
            raise SceneError(f"COLLADA diagnostic deformation failed: {exc}") from exc
        check_cancelled(cancel_event)
        distances = [math.dist(source, target) for source, target in zip(binding.rest_vertices, vertices)]
        if any(not math.isfinite(value) for value in distances):
            raise SceneError("COLLADA diagnostic deformation produced a nonfinite vertex")
        fingerprint = candidate_report["fingerprint"]
        return {
            "vertices": vertices,
            "fingerprint": fingerprint,
            "controller_id": controller.controller_id,
            "geometry_id": controller.geometry_id,
            "skeleton_id": rig.id,
            "bone_name": bone.name,
            "pose_rotation_degrees": rotation,
            "pose_translation": translation,
            "bind_report": bind_report,
            "bind_provenance": "creator_authored_override" if override_matrices else "source",
            "override_fingerprint": (self.collada_bind_override_review(obj.id, rig.id)["override_fingerprint"]
                                      if override_matrices else None),
            "vertex_count": len(vertices),
            "moved_vertices": sum(value > 1e-8 for value in distances),
            "max_displacement": max(distances, default=0.0),
            "mean_displacement": sum(distances) / len(distances) if distances else 0.0,
            "rms_displacement": math.sqrt(sum(value * value for value in distances) / len(distances))
                                if distances else 0.0,
            "normalized_rows": candidate_report["normalized_rows"],
            "approved": False,
        }

    def unresolved_skin_fingerprint(self, object_id: str, skeleton_id: str, group_map_index: int,
                                    bone_ids: list[str | None]) -> str:
        """Bind a review approval to the exact geometry, raw map, rig, and mapping previewed."""
        obj, rig = self._object(object_id), self._skeleton(skeleton_id)
        unresolved = obj.unresolved_skin
        if unresolved is None or type(group_map_index) is not int or not 0 <= group_map_index < len(unresolved.group_maps):
            raise SceneError("The unresolved source skin candidate no longer exists")
        payload = {
            "object_id": obj.id,
            "object_name": obj.name,
            "mesh": obj.mesh.to_dict(),
            "unresolved": unresolved.to_dict(),
            "collada_skin_controller": (self._collada_controller_source_dict(obj.collada_skin_controller)
                                        if obj.collada_skin_controller is not None else None),
            "skeleton": rig.to_dict(),
            "group_map_index": group_map_index,
            "bone_ids": list(bone_ids),
        }
        return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"),
                                        allow_nan=False).encode("utf-8")).hexdigest()

    @staticmethod
    def _collada_controller_source_dict(controller: ColladaSkinControllerData) -> dict[str, Any]:
        result = controller.to_dict()
        result.pop("creator_bind_override", None)
        result["version"] = 1
        return result

    def unresolved_skin_diagnostics(self, object_id: str, skeleton_id: str) -> dict[str, Any]:
        """Describe ownership evidence and per-map safety without inferring a binding."""
        obj, rig = self._object(object_id), self._skeleton(skeleton_id)
        unresolved = obj.unresolved_skin
        if unresolved is None:
            raise SceneError("Selected mesh has no unresolved imported skin data")
        weights = unresolved.weight_summary()
        used_indices = weights["used_indices"]
        weighted_vertices = weights["weighted_vertices"]
        total_records = weights["total_records"]
        nonfinite_weights = weights["nonfinite_weights"]
        nonpositive_weights = weights["nonpositive_weights"]
        duplicate_records = weights["duplicate_records"]
        conflicting_duplicate_records = weights["conflicting_duplicate_records"]
        is_controller_instance = unresolved.source_linkage == "controller_instance"
        mesh_to_skeleton = ("authoritative_controller_linkage" if is_controller_instance else
                            "strong_non_authoritative" if unresolved.source_linkage != "missing"
                            and unresolved.source_armature_name else "missing")
        target_names = {bone.name.casefold(): bone for bone in rig.bones}
        candidates = []
        seen_map_content: dict[str, int] = {}
        for index, group_map in enumerate(unresolved.group_maps):
            encoded = json.dumps(group_map, ensure_ascii=False, separators=(",", ":"))
            content_hash = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
            duplicate_of = seen_map_content.get(content_hash)
            seen_map_content.setdefault(content_hash, index)
            invalid_indices = sorted((group_index for group_index in used_indices
                                      if type(group_index) is not int or group_index < 0
                                      or group_index >= len(group_map)), key=str)
            names_by_casefold: dict[str, list[int]] = defaultdict(list)
            for group_index, name in enumerate(group_map):
                names_by_casefold[name.casefold()].append(group_index)
            duplicated_names = sorted(name for name, positions in names_by_casefold.items()
                                      if len(positions) > 1)
            exact = [name for name in group_map if name.casefold() in target_names]
            unmatched = [name for name in group_map if name.casefold() not in target_names]
            weighted_groups = sorted(group_index for group_index in used_indices
                                     if type(group_index) is int and 0 <= group_index < len(group_map))
            palette = sorted({target_names[group_map[group_index].casefold()].name
                              for group_index in weighted_groups
                              if group_map[group_index].casefold() in target_names})
            missing_weight_map_owner = unresolved.source_linkage not in {
                "authoritative_group_map", "controller_instance"
            }
            if is_controller_instance:
                controller_link_description = (
                    "COLLADA instance_controller binds this controller's ordered JOINT palette and vertex-weight "
                    "rows to its skin source geometry. This establishes only this DAE controller-to-geometry "
                    "relationship; it does not associate weights with Blender objects or detached Blender maps."
                )
            elif missing_weight_map_owner:
                controller_link_description = (
                    "Blender's per-mesh deform-group list pointer is absent; the source file does not establish "
                    "which detached map belongs to this mesh."
                )
            else:
                controller_link_description = "The source directly links this group map to the mesh."
            evidence = [
                {"category": mesh_to_skeleton,
                 "scope": "mesh_to_skeleton",
                 "description": (
                     "The COLLADA instance_controller names skeleton root references and directly attaches this "
                     "controller to its source geometry; the creator still reviews and approves the operational binding."
                     if is_controller_instance else
                     f"Source {unresolved.source_linkage.replace('_', ' ')} links this mesh to armature "
                     f"{unresolved.source_armature_name!r}; this does not identify its detached weight-map owner."
                     if mesh_to_skeleton != "missing" else "No source mesh-to-armature linkage was retained."
                 )},
                {"category": "strong_structural" if exact else "weak_heuristic",
                 "scope": "group_names_to_bones",
                 "description": f"{len(exact)}/{len(group_map)} group names match the selected skeleton by exact case-insensitive name; name correspondence is not proof of map ownership."},
                {"category": "missing" if missing_weight_map_owner else "authoritative_source_linkage",
                 "scope": "mesh_to_weight_map",
                 "description": controller_link_description},
            ]
            contradictions = []
            if duplicate_of is not None:
                contradictions.append(f"Identical group-map content also occurs in candidate {duplicate_of + 1}; the source does not distinguish those records.")
            if (not is_controller_instance and len(unresolved.group_maps) > 1
                    and any(candidate != group_map for candidate in unresolved.group_maps)):
                contradictions.append("Other detached candidates have different ordered group names, but there is no per-mesh pointer selecting among them.")
            if unmatched:
                contradictions.append(f"{len(unmatched)} group names do not match a bone in the selected skeleton.")
            if invalid_indices:
                contradictions.append(f"{len(invalid_indices)} weighted group indices are outside this candidate map.")
            if duplicate_records:
                contradictions.append(f"{duplicate_records} duplicate raw group-weight records were found across vertices.")
            if conflicting_duplicate_records:
                contradictions.append(f"{conflicting_duplicate_records} group indices have contradictory duplicate weights.")
            if duplicated_names:
                contradictions.append(f"Duplicate source group names make indexed mapping ambiguous: {', '.join(duplicated_names[:8])}.")
            source_map_id = (unresolved.group_map_record_ids[index]
                             if unresolved.group_map_record_ids is not None
                             else f"detached-list:{index}:{content_hash[:16]}")
            candidate_id = f"{source_map_id}:{content_hash[:16]}"
            last_decision = next((item for item in reversed(unresolved.review_decisions)
                                  if item["candidate_id"] == candidate_id), None)
            candidate_status = (last_decision["decision"] if last_decision else "plausible_unconfirmed")
            if candidate_status == "returned_to_unresolved":
                candidate_status = "unresolved"
            candidates.append({
                "candidate_id": candidate_id,
                "source_mesh_id": obj.id,
                "source_mesh_name": obj.name,
                "source_mesh_data_name": unresolved.source_mesh_data_name,
                "source_weight_map_id": source_map_id,
                "content_hash": content_hash,
                "candidate_skeleton_id": rig.id,
                "evidence_type": ("collada_controller_instance_to_source_geometry"
                                  if is_controller_instance else "detached_group_map_with_name_correspondence"),
                "evidence": evidence,
                "confidence_classification": ("source_controller_geometry_link" if is_controller_instance else
                                               "plausible_but_unconfirmed" if exact else "weak_unconfirmed"),
                "review_status": candidate_status,
                "ownership_classification": ("controller_to_source_geometry" if is_controller_instance
                                             else "missing_evidence"),
                "contradictions": contradictions,
                "duplicate_of_candidate": duplicate_of,
                "exact_bone_name_matches": len(exact),
                "unmatched_group_names": unmatched,
                "weighted_group_indices": weighted_groups,
                "invalid_weight_indices": invalid_indices,
                "duplicate_group_names": duplicated_names,
                "weighted_vertices": weighted_vertices,
                "raw_weight_records": total_records,
                "nonfinite_weights": nonfinite_weights,
                "nonpositive_weights": nonpositive_weights,
                "duplicate_weight_records": duplicate_records,
                "conflicting_duplicate_weight_records": conflicting_duplicate_records,
                "uncovered_vertices": weights["uncovered_vertices"],
                "joint_palette_size": len(palette),
                "joint_palette": palette,
                "preview_valid": not invalid_indices and not duplicated_names and nonfinite_weights == 0
                and duplicate_records == 0,
                "eligible_for_explicit_approval": not invalid_indices and not duplicated_names
                and nonfinite_weights == 0 and duplicate_records == 0,
                "user_confirmation_required": True,
            })
        source_map_records = tuple(unresolved.group_map_record_ids or ())
        repeated_candidate_set_mesh_count = sum(
            1 for peer in self.objects.values()
            if peer.unresolved_skin is not None
            and unresolved.source_armature_record_id is not None
            and peer.unresolved_skin.source_armature_record_id == unresolved.source_armature_record_id
            and tuple(peer.unresolved_skin.group_map_record_ids or ()) == source_map_records
        )
        return {
            "source_mesh_id": obj.id,
            "source_mesh_name": obj.name,
            "source_mesh_data_name": unresolved.source_mesh_data_name,
            "source_object_record_id": unresolved.source_object_record_id,
            "source_mesh_record_id": unresolved.source_mesh_record_id,
            "source_armature_record_id": unresolved.source_armature_record_id,
            "same_detached_candidate_set_mesh_count": repeated_candidate_set_mesh_count,
            "same_detached_candidate_set_is_ownership_evidence": False,
            "candidate_skeleton_id": rig.id,
            "source_armature_name": unresolved.source_armature_name,
            "source_linkage": unresolved.source_linkage,
            "ownership_classification": ("controller_to_source_geometry" if is_controller_instance
                                         else "missing_evidence"),
            "binding_status": ("user_confirmed" if obj.skin_binding is not None and any(
                item["decision"] == "approved" for item in unresolved.review_decisions
            ) else "unresolved"),
            "source_reason": unresolved.reason,
            "mesh_vertices": len(obj.mesh.vertices),
            "mesh_faces": len(obj.mesh.faces),
            "candidate_count": len(candidates),
            "unique_candidate_count": len({item["content_hash"] for item in candidates}),
            "weighted_vertices": weighted_vertices,
            "uncovered_vertices": weights["uncovered_vertices"],
            "raw_weight_records": total_records,
            "invalid_weight_indices": sorted(used_indices - set(range(max(map(len, unresolved.group_maps), default=0)))),
            "review_decisions": copy.deepcopy(unresolved.review_decisions),
            "candidates": candidates,
        }

    def resolve_unresolved_skin(self, object_id: str, skeleton_id: str, group_map_index: int,
                                bone_ids: list[str | None], expected_fingerprint: str) -> dict[str, Any]:
        """Apply a user-approved source group map to an imported mesh."""
        obj, rig = self._object(object_id), self._skeleton(skeleton_id)
        if obj.unresolved_skin and obj.unresolved_skin.source_linkage == "controller_instance":
            controller = obj.collada_skin_controller
            if controller is None:
                raise SceneError("COLLADA source controller data is missing")
            if controller.creator_bind_override is not None:
                raise SceneError("Use the separate creator bind-override approval workflow")
            try:
                bind_report = collada_bind_pose_report(rig, controller, bone_ids)
            except RiggingError as exc:
                raise SceneError(f"COLLADA source bind data cannot be verified: {exc}") from exc
            if not bind_report["valid"]:
                raise SceneError(
                    "COLLADA source bind matrices fail the neutral-pose check; author and approve a separate "
                    "bind override before binding"
                )
        if obj.skin_binding is not None:
            raise SceneError("Mesh is already bound to a skeleton")
        if object_id in rig.bound_object_ids():
            raise SceneError("Mesh is already listed in this skeleton's bindings")
        current_fingerprint = self.unresolved_skin_fingerprint(object_id, skeleton_id, group_map_index, bone_ids)
        if not isinstance(expected_fingerprint, str) or current_fingerprint != expected_fingerprint:
            raise SceneError("Imported skin candidate changed after preview; review and preview it again before approval")
        binding, report = self.unresolved_skin_candidate(object_id, skeleton_id, group_map_index, bone_ids)
        old_mesh_ids, old_alias = list(rig.mesh_object_ids), rig.mesh_object_id
        old_binding, old_vertices = obj.skin_binding, obj.mesh.vertices
        old_decisions = list(obj.unresolved_skin.review_decisions)
        try:
            if rig.mesh_object_id is None:
                rig.mesh_object_id = object_id
            rig.mesh_object_ids.append(object_id)
            obj.skin_binding = binding
            obj.mesh.vertices = deformed_vertices(rig, binding)
            obj.unresolved_skin.review_decisions.append({
                "candidate_id": report["candidate_id"], "decision": "approved",
                "skeleton_id": skeleton_id, "fingerprint": current_fingerprint,
                "evidence": report["evidence"],
            })
            self.validate()
        except Exception:
            rig.mesh_object_ids, rig.mesh_object_id = old_mesh_ids, old_alias
            obj.skin_binding, obj.mesh.vertices = old_binding, old_vertices
            obj.unresolved_skin.review_decisions = old_decisions
            raise
        return report

    def resolve_unresolved_skin_batch(self, skeleton_id: str,
                                      assignments: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Apply a creator-confirmed set of previously previewed bindings atomically.

        Fingerprints and detached bindings are all validated against the same
        pre-commit scene state. The operation engine provides transaction and
        undo/redo around this method.
        """
        rig = self._skeleton(skeleton_id)
        if (not isinstance(assignments, list) or not assignments or len(assignments) > 100
                or any(not isinstance(item, dict) for item in assignments)):
            raise SceneError("Batch binding requires 1-100 explicit mesh/map assignments")
        object_ids = [item.get("object_id") for item in assignments]
        if (any(not isinstance(item, str) for item in object_ids)
                or len(set(object_ids)) != len(object_ids)):
            raise SceneError("Batch binding assignments must name distinct meshes")

        prepared = []
        for item in assignments:
            if set(item) != {"object_id", "group_map_index", "bone_ids", "expected_fingerprint"}:
                raise SceneError("Batch binding assignment is malformed")
            obj = self._object(item["object_id"])
            if obj.skin_binding is not None or obj.id in rig.bound_object_ids():
                raise SceneError(f"{obj.name}: mesh is no longer unresolved")
            current = self.unresolved_skin_fingerprint(
                obj.id, skeleton_id, item["group_map_index"], item["bone_ids"]
            )
            if not isinstance(item["expected_fingerprint"], str) or current != item["expected_fingerprint"]:
                raise SceneError(f"{obj.name}: candidate changed after preview; review it again")
            binding, report = self.unresolved_skin_candidate(
                obj.id, skeleton_id, item["group_map_index"], item["bone_ids"]
            )
            prepared.append((obj, binding, report, current))

        # All candidates and fingerprints are valid before mutating any mesh.
        old_mesh_ids, old_alias = list(rig.mesh_object_ids), rig.mesh_object_id
        old_states = [(obj, obj.skin_binding, obj.mesh.vertices,
                       list(obj.unresolved_skin.review_decisions)) for obj, *_ in prepared]
        try:
            for obj, binding, report, fingerprint in prepared:
                if rig.mesh_object_id is None:
                    rig.mesh_object_id = obj.id
                rig.mesh_object_ids.append(obj.id)
                obj.skin_binding = binding
                obj.mesh.vertices = deformed_vertices(rig, binding)
                obj.unresolved_skin.review_decisions.append({
                    "candidate_id": report["candidate_id"], "decision": "approved",
                    "skeleton_id": skeleton_id, "fingerprint": fingerprint,
                    "evidence": report["evidence"], "assignment_scope": "creator_confirmed_batch",
                })
            self.validate()
        except Exception:
            rig.mesh_object_ids, rig.mesh_object_id = old_mesh_ids, old_alias
            for obj, binding, vertices, decisions in old_states:
                obj.skin_binding, obj.mesh.vertices = binding, vertices
                obj.unresolved_skin.review_decisions = decisions
            raise
        return [{**report, "object_id": obj.id, "skeleton_id": skeleton_id}
                for obj, _binding, report, _fingerprint in prepared]

    def reject_unresolved_skin_candidate(self, object_id: str, skeleton_id: str,
                                         group_map_index: int, bone_ids: list[str | None],
                                         expected_fingerprint: str) -> dict[str, Any]:
        """Record a user rejection of one reviewed candidate as an undoable scene edit."""
        obj = self._object(object_id)
        if obj.skin_binding is not None or obj.unresolved_skin is None:
            raise SceneError("Only an unresolved mesh candidate can be rejected")
        current = self.unresolved_skin_fingerprint(object_id, skeleton_id, group_map_index, bone_ids)
        if current != expected_fingerprint:
            raise SceneError("Imported skin candidate changed after review; refresh the diagnostics first")
        diagnostics = self.unresolved_skin_diagnostics(object_id, skeleton_id)
        report = diagnostics["candidates"][group_map_index]
        obj.unresolved_skin.review_decisions.append({
            "candidate_id": report["candidate_id"], "decision": "rejected",
            "skeleton_id": skeleton_id, "fingerprint": current,
            "evidence": report,
        })
        self.validate()
        return report

    def return_skin_binding_to_unresolved(self, object_id: str, skeleton_id: str) -> None:
        """Undo an approved binding while retaining the original indexed-map data."""
        obj, rig = self._object(object_id), self._skeleton(skeleton_id)
        binding = obj.skin_binding
        unresolved = obj.unresolved_skin
        if binding is None or unresolved is None or binding.skeleton_id != skeleton_id:
            raise SceneError("Selected object has no approved imported binding to return to unresolved")
        if object_id not in rig.bound_object_ids():
            raise SceneError("Skeleton and mesh binding targets disagree")
        approval = next((item for item in reversed(unresolved.review_decisions)
                         if item["decision"] == "approved" and item["skeleton_id"] == skeleton_id), None)
        if approval is None:
            raise SceneError("Binding has no persisted user approval record")
        unresolved.review_decisions.append({
            "candidate_id": approval["candidate_id"], "decision": "returned_to_unresolved",
            "skeleton_id": skeleton_id,
            "fingerprint": approval["fingerprint"],
            "evidence": approval["evidence"],
        })
        obj.mesh.vertices = list(binding.rest_vertices)
        obj.skin_binding = None
        rig.mesh_object_ids = [item for item in rig.mesh_object_ids if item != object_id]
        if rig.mesh_object_id == object_id:
            rig.mesh_object_id = rig.mesh_object_ids[0] if rig.mesh_object_ids else None
        self.validate()

    def unbind_mesh(self, object_id: str) -> str:
        obj = self._object(object_id)
        if obj.skin_binding is None:
            raise SceneError("Mesh is not bound to a skeleton")
        skeleton_id = obj.skin_binding.skeleton_id
        rig = self._skeleton(skeleton_id)
        if object_id not in rig.bound_object_ids():
            raise SceneError("Skeleton and mesh binding targets disagree")
        rig.mesh_object_ids = [item for item in rig.bound_object_ids() if item != object_id]
        rig.mesh_object_id = rig.mesh_object_ids[0] if rig.mesh_object_ids else None
        # Keep the current deformed geometry as ordinary mesh data. Reset the
        # shared pose only when the final mesh has been unbound.
        if not rig.mesh_object_ids:
            for bone in rig.bones:
                bone.pose_translation = (0.0, 0.0, 0.0)
                bone.pose_rotation_degrees = (0.0, 0.0, 0.0)
        obj.skin_binding = None
        return skeleton_id

    def set_vertex_weight(self, object_id: str, vertex_indices: list[int], bone_id: str, weight: float) -> int:
        obj = self._object(object_id)
        self._require_editable_skin_binding(obj)
        binding = obj.skin_binding
        if binding is None:
            raise SceneError("Bind the mesh to a skeleton before assigning weights")
        rig = self._skeleton(binding.skeleton_id)
        if not any(bone.id == bone_id for bone in rig.bones):
            raise SceneError("Weight target bone does not exist in the bound skeleton")
        weight = _number(weight, "Bone weight")
        if not 0.0 <= weight <= 1.0:
            raise SceneError("Bone weight must be from 0 to 1")
        if (not isinstance(vertex_indices, list) or not vertex_indices
                or any(type(index) is not int or not 0 <= index < len(binding.weights)
                       for index in vertex_indices)
                or len(set(vertex_indices)) != len(vertex_indices)):
            raise SceneError("Choose unique, valid mesh vertices for weight assignment")
        updated: dict[int, dict[str, float]] = {}
        for index in vertex_indices:
            current = dict(binding.weights[index])
            others = {key: value for key, value in current.items() if key != bone_id}
            other_total = sum(others.values())
            if weight <= 0.0:
                if other_total:
                    updated[index] = {key: value / other_total for key, value in others.items()}
                else:
                    updated[index] = {}
            elif not other_total:
                updated[index] = {bone_id: 1.0}
            else:
                remaining = 1.0 - weight
                row = {key: value * remaining / other_total for key, value in others.items() if remaining > 0.0}
                if weight > 0.0:
                    row[bone_id] = weight
                updated[index] = row
            if len(updated[index]) > len(rig.bones):
                raise SceneError("A vertex cannot have more bone influences than its skeleton contains")
        old_weights = {index: binding.weights[index] for index in updated}
        old_vertices = obj.mesh.vertices
        try:
            for index, row in updated.items():
                binding.weights[index] = row
            obj.mesh.vertices = deformed_vertices(rig, binding)
            obj.mesh.validate()
            binding.validate(len(obj.mesh.vertices), {bone.id for bone in rig.bones})
        except Exception:
            for index, row in old_weights.items():
                binding.weights[index] = row
            obj.mesh.vertices = old_vertices
            raise
        return len(vertex_indices)

    def edit_skin_weights(self, object_id: str, vertex_indices: list[int], bone_id: str,
                          mode: str, value: float, strength: float = 1.0,
                          locked_bone_ids: list[str] | None = None,
                          falloffs: list[float] | None = None) -> int:
        """Apply one validated weight-brush/numeric edit to a bound mesh.

        The source baseline and unresolved imported records are never changed.
        Smooth uses one-ring mesh-edge adjacency, not spatial proximity.
        """
        obj = self._object(object_id)
        self._require_editable_skin_binding(obj)
        binding = obj.skin_binding
        if binding is None:
            raise SceneError("Weight editing requires a confirmed or user-approved skin binding")
        rig = self._skeleton(binding.skeleton_id)
        bone_ids = {bone.id for bone in rig.bones}
        if bone_id not in bone_ids:
            raise SceneError("Weight target bone does not exist in the bound skeleton")
        if mode not in {"add", "subtract", "replace", "smooth", "erase"}:
            raise SceneError("Choose Add, Subtract, Replace, Smooth, or Erase weight editing")
        value = _number(value, "Weight edit value")
        strength = _number(strength, "Weight edit strength")
        if not 0.0 <= value <= 1.0 or not 0.0 < strength <= 1.0:
            raise SceneError("Weight value must be 0-1 and brush strength must be greater than zero and at most 1")
        if (not isinstance(vertex_indices, list) or not vertex_indices
                or any(type(index) is not int or not 0 <= index < len(binding.weights)
                       for index in vertex_indices)
                or len(set(vertex_indices)) != len(vertex_indices)):
            raise SceneError("Choose unique, valid mesh vertices for weight editing")
        if falloffs is not None and (
                not isinstance(falloffs, list) or len(falloffs) != len(vertex_indices)
                or any(isinstance(item, bool) or not isinstance(item, (int, float))
                       or not math.isfinite(item) or not 0.0 <= item <= 1.0 for item in falloffs)):
            raise SceneError("Brush falloffs must be finite values from 0 to 1, one per edited vertex")
        locked = set(locked_bone_ids or [])
        if not locked.issubset(bone_ids):
            raise SceneError("Locked weight influences must belong to the bound skeleton")
        if bone_id in locked:
            raise SceneError("The selected bone influence is locked")

        original = binding.weights
        neighbors: dict[int, set[int]] = defaultdict(set)
        if mode == "smooth":
            for first, second in obj.mesh.edges:
                neighbors[first].add(second)
                neighbors[second].add(first)
        replacements: dict[int, dict[str, float]] = {}

        def normalized_with_locks(current: dict[str, float], selected_weight: float) -> dict[str, float]:
            fixed = {key: weight for key, weight in current.items() if key in locked}
            fixed_total = sum(fixed.values())
            if selected_weight + fixed_total > 1.0 + 1e-8:
                raise SceneError("Locked influences leave too little weight for this edit; no vertices were changed")
            available = max(0.0, 1.0 - fixed_total - selected_weight)
            movable = {key: weight for key, weight in current.items()
                       if key not in locked and key != bone_id and weight > 0.0}
            other_total = sum(movable.values())
            if movable and other_total <= 0.0 and available > 1e-8:
                raise SceneError("Editable influences cannot be normalized; no vertices were changed")
            row = dict(fixed)
            if selected_weight > 1e-12:
                row[bone_id] = selected_weight
            if movable and available > 1e-12:
                row.update({key: weight * available / other_total for key, weight in movable.items()})
            elif not movable and available > 1e-8:
                # With no other influence, assigning the edited bone to 1 is
                # the only normalized result; a zero/erase leaves it unweighted.
                if selected_weight > 1e-12 and not fixed:
                    row[bone_id] = 1.0
                elif selected_weight <= 1e-12:
                    return {}
                else:
                    raise SceneError("Locked influences prevent a normalized result; no vertices were changed")
            return row

        for position, index in enumerate(vertex_indices):
            current = dict(original[index])
            selected_weight = current.get(bone_id, 0.0)
            local_strength = strength * (falloffs[position] if falloffs is not None else 1.0)
            if local_strength <= 0.0:
                continue
            if mode == "smooth":
                adjacent = neighbors[index]
                if not adjacent:
                    continue
                neighbor_average = sum(original[other].get(bone_id, 0.0) for other in adjacent) / len(adjacent)
                target = selected_weight + (neighbor_average - selected_weight) * local_strength
                target = min(1.0, max(0.0, target))
            elif mode == "add":
                target = selected_weight + (1.0 - selected_weight) * value * local_strength
            elif mode in {"subtract", "erase"}:
                target = selected_weight * (1.0 - (value if mode == "subtract" else 1.0) * local_strength)
            else:
                target = selected_weight + (value - selected_weight) * local_strength
            replacements[index] = normalized_with_locks(current, target)

        old_rows = {index: original[index] for index in replacements}
        old_vertices = obj.mesh.vertices
        try:
            for index, row in replacements.items():
                original[index] = row
            obj.mesh.vertices = deformed_vertices(rig, binding)
            obj.mesh.validate()
            binding.validate(len(obj.mesh.vertices), bone_ids)
        except Exception:
            for index, row in old_rows.items():
                original[index] = row
            obj.mesh.vertices = old_vertices
            raise
        return len(replacements)

    def apply_skin_weight_rows(self, object_id: str, vertex_weights: Mapping[int, Mapping[str, float]], *,
                               policy: str = "replace", blend_amount: float = 1.0,
                               locked_bone_ids: list[str] | None = None) -> int:
        """Apply explicitly paired editable rows without changing source weights."""
        obj = self._object(object_id)
        self._require_editable_skin_binding(obj)
        binding = obj.skin_binding
        if binding is None:
            raise SceneError("Weight paste requires an established, resolved binding")
        rig = self._skeleton(binding.skeleton_id)
        bone_ids = {bone.id for bone in rig.bones}
        if policy not in {"replace", "blend"}:
            raise SceneError("Weight paste policy must be Replace or Blend")
        blend_amount = _number(blend_amount, "Weight paste blend amount")
        if not 0.0 <= blend_amount <= 1.0:
            raise SceneError("Weight paste blend amount must be from 0 to 1")
        if (not isinstance(vertex_weights, Mapping) or not vertex_weights
                or any(type(index) is not int or not 0 <= index < len(binding.weights)
                       for index in vertex_weights)):
            raise SceneError("Weight paste requires explicit valid target-vertex assignments")
        locked = set(locked_bone_ids or [])
        if not locked.issubset(bone_ids):
            raise SceneError("Locked paste influences must belong to the target skeleton")
        replacements = {}
        for index, raw in vertex_weights.items():
            if not isinstance(raw, Mapping) or not raw:
                raise SceneError(f"Pasted weight row for vertex {index} is empty or invalid")
            row = {}
            for bone_id, weight in raw.items():
                if bone_id not in bone_ids:
                    raise SceneError(f"Pasted row references a bone absent from the target skeleton: {bone_id}")
                weight = _number(weight, "Pasted bone weight")
                if weight < 0.0 or weight > 1.0:
                    raise SceneError("Pasted bone weights must be from 0 to 1")
                if weight > 1e-12:
                    row[bone_id] = weight
            total = sum(row.values())
            if total <= 1e-12 or not math.isclose(total, 1.0, rel_tol=1e-6, abs_tol=1e-6):
                raise SceneError(f"Pasted row for vertex {index} must have normalized weights")
            current = binding.weights[index]
            if policy == "blend":
                candidate = {bone_id: current.get(bone_id, 0.0) * (1.0 - blend_amount)
                             + row.get(bone_id, 0.0) * blend_amount
                             for bone_id in set(current) | set(row)}
            else:
                candidate = dict(row)
            fixed = {bone_id: current.get(bone_id, 0.0) for bone_id in locked
                     if current.get(bone_id, 0.0) > 0.0}
            fixed_total = sum(fixed.values())
            remaining = 1.0 - fixed_total
            movable = {bone_id: value for bone_id, value in candidate.items() if bone_id not in locked}
            movable_total = sum(movable.values())
            if fixed_total > 1.0 + 1e-8 or (remaining > 1e-8 and movable_total <= 1e-12):
                raise SceneError(f"Locked influences conflict at vertex {index}; no weights were pasted")
            result = dict(fixed)
            if remaining > 1e-12:
                result.update({bone_id: value * remaining / movable_total for bone_id, value in movable.items()
                               if value > 1e-12})
            replacements[index] = result
        previous = {index: binding.weights[index] for index in replacements}
        old_vertices = obj.mesh.vertices
        try:
            for index, row in replacements.items():
                binding.weights[index] = row
            obj.mesh.vertices = deformed_vertices(rig, binding)
            obj.mesh.validate()
            binding.validate(len(obj.mesh.vertices), bone_ids)
        except Exception:
            for index, row in previous.items():
                binding.weights[index] = row
            obj.mesh.vertices = old_vertices
            raise
        return len(replacements)

    def restore_original_skin_weights(self, object_id: str) -> int:
        """Restore a verified imported/approved source baseline, if one exists."""
        obj = self._object(object_id)
        self._require_editable_skin_binding(obj)
        binding = obj.skin_binding
        if binding is None:
            raise SceneError("Restore Original requires a confirmed skin binding")
        if binding.source_weights is None:
            raise SceneError("This mesh has no verified original weight baseline")
        binding.validate(len(obj.mesh.vertices), {bone.id for bone in self._skeleton(binding.skeleton_id).bones})
        old_weights, old_vertices = binding.weights, obj.mesh.vertices
        binding.weights = copy.deepcopy(binding.source_weights)
        try:
            obj.mesh.vertices = deformed_vertices(self._skeleton(binding.skeleton_id), binding)
            obj.mesh.validate()
            binding.validate(len(obj.mesh.vertices), {bone.id for bone in self._skeleton(binding.skeleton_id).bones})
        except Exception:
            binding.weights, obj.mesh.vertices = old_weights, old_vertices
            raise
        return len(binding.weights)

    def _require_editable_skin_binding(self, obj: SceneObject) -> None:
        """Reject unapproved or stale imported bindings at every weight-edit entry point."""
        binding = obj.skin_binding
        if binding is None:
            return
        unresolved = obj.unresolved_skin
        if unresolved is None:
            return
        decisions = unresolved.review_decisions
        latest = next((item for item in reversed(decisions)
                       if item.get("decision") in {"approved", "returned_to_unresolved"}), None)
        if (latest is None or latest.get("decision") != "approved"
                or latest.get("skeleton_id") != binding.skeleton_id):
            raise SceneError("Weight editing requires an explicitly approved, current imported binding")
        try:
            diagnostics = self.unresolved_skin_diagnostics(obj.id, binding.skeleton_id)
        except (KeyError, ValueError, TypeError) as exc:
            raise SceneError("Imported binding approval is stale; review and approve it again") from exc
        candidate = next((item for item in diagnostics["candidates"]
                          if item["candidate_id"] == latest.get("candidate_id")), None)
        if (candidate is None or candidate["review_status"] != "approved"
                or candidate["candidate_skeleton_id"] != binding.skeleton_id
                or not candidate["eligible_for_explicit_approval"]):
            raise SceneError("Imported binding approval is stale or malformed; review it again")
        if obj.collada_skin_controller is not None:
            expected = (obj.source_metadata or {}).get("source_controller_fingerprint")
            if expected:
                try:
                    from .collada_roundtrip import controller_data_fingerprint
                    current = controller_data_fingerprint(obj.collada_skin_controller)
                except (TypeError, ValueError) as exc:
                    raise SceneError("Imported COLLADA controller data is malformed") from exc
                if current != expected:
                    raise SceneError("Imported COLLADA controller changed after approval; review it again")

    def auto_weight_mesh(self, object_id: str, *, max_vertices: int = 100_000) -> int:
        obj = self._object(object_id)
        binding = obj.skin_binding
        if binding is None:
            raise SceneError("Bind the mesh to a skeleton before automatic weighting")
        if len(obj.mesh.vertices) > max_vertices:
            raise SceneError(f"Automatic weighting is limited to {max_vertices:,} vertices per operation")
        rig = self._skeleton(binding.skeleton_id)
        if not rig.bones:
            raise SceneError("Skeleton has no bones to influence the mesh")

        def distance_to_segment(point, start, end):
            direction = tuple(b - a for a, b in zip(start, end))
            length_squared = sum(value * value for value in direction)
            factor = (sum((value - a) * d for value, a, d in zip(point, start, direction)) / length_squared
                      if length_squared > 1e-16 else 0.0)
            factor = min(1.0, max(0.0, factor))
            closest = tuple(a + factor * d for a, d in zip(start, direction))
            return sum((value - target) ** 2 for value, target in zip(point, closest))

        candidate = []
        for point in binding.rest_vertices:
            distances = sorted((distance_to_segment(point, bone.head, bone.tail), bone.id)
                               for bone in rig.bones)[:4]
            inverse = [(bone_id, 1.0 / max(distance, 1e-8)) for distance, bone_id in distances]
            total = sum(value for _bone_id, value in inverse)
            candidate.append({bone_id: value / total for bone_id, value in inverse})
        old_weights, old_vertices = binding.weights, obj.mesh.vertices
        binding.weights = candidate
        try:
            obj.mesh.vertices = deformed_vertices(rig, binding)
            obj.mesh.validate()
            binding.validate(len(obj.mesh.vertices), {bone.id for bone in rig.bones})
        except Exception:
            binding.weights, obj.mesh.vertices = old_weights, old_vertices
            raise
        return len(candidate)

    def pose_bone_translation(self, skeleton_id: str, bone_id: str, translation: Vec3) -> int:
        rig = self._skeleton(skeleton_id)
        bone = next((item for item in rig.bones if item.id == bone_id), None)
        if bone is None:
            raise SceneError("Pose target bone does not exist")
        return self.pose_bone_transform(skeleton_id, bone_id, translation, bone.pose_rotation_degrees)

    def pose_bone_transform(self, skeleton_id: str, bone_id: str, translation: Vec3,
                            rotation_degrees: Vec3 = (0.0, 0.0, 0.0)) -> int:
        rig = self._skeleton(skeleton_id)
        bone = next((item for item in rig.bones if item.id == bone_id), None)
        if bone is None:
            raise SceneError("Pose target bone does not exist")
        object_ids = rig.bound_object_ids()
        if not object_ids:
            raise SceneError("Bind a mesh to this skeleton before posing it")
        objects = [self._object(object_id) for object_id in object_ids]
        if any(obj.skin_binding is None or obj.skin_binding.skeleton_id != rig.id for obj in objects):
            raise SceneError("Skeleton mesh binding is missing or inconsistent")
        old_translation = bone.pose_translation
        old_rotation = bone.pose_rotation_degrees
        old_vertices = [obj.mesh.vertices for obj in objects]
        try:
            bone.pose_translation = tuple(_vector(translation, 3, "Bone pose translation"))
            bone.pose_rotation_degrees = tuple(_vector(rotation_degrees, 3, "Bone pose rotation"))
            if any(abs(component) > 360_000.0 for component in bone.pose_rotation_degrees):
                raise SceneError("Bone pose rotation exceeds the supported 360,000-degree range")
            for obj in objects:
                obj.mesh.vertices = deformed_vertices(rig, obj.skin_binding)
                obj.mesh.validate()
        except (RiggingError, SceneError) as exc:
            bone.pose_translation = old_translation
            bone.pose_rotation_degrees = old_rotation
            for obj, vertices in zip(objects, old_vertices):
                obj.mesh.vertices = vertices
            raise SceneError(str(exc)) from exc
        return sum(sum(bool(weights.get(bone_id)) for weights in obj.skin_binding.weights)
                   for obj in objects)

    def set_avatar_shape(self, skeleton_id: str, values: Mapping[str, float], sex: str,
                         source_xml_b64: str | None = None) -> int:
        """Evaluate official rig/collision-volume distortions from bind data."""
        rig = self._skeleton(skeleton_id)
        from .avatar_shape import REFERENCE_ID, validate_shape_values, validate_shape_xml_source
        try:
            validate_shape_values(dict(values), sex)
            if source_xml_b64 is not None:
                validate_shape_xml_source(source_xml_b64)
        except RiggingError as exc:
            raise SceneError(str(exc)) from exc
        object_ids = rig.bound_object_ids()
        objects = [self._object(object_id) for object_id in object_ids]
        if any(obj.skin_binding is None or obj.skin_binding.skeleton_id != rig.id for obj in objects):
            raise SceneError("Avatar shape preview found an inconsistent mesh binding")
        old_values, old_sex, old_reference, old_source_xml = (
            rig.avatar_shape_values, rig.avatar_shape_sex, rig.avatar_shape_reference,
            rig.avatar_shape_xml_source_b64
        )
        old_vertices = [obj.mesh.vertices for obj in objects]
        try:
            rig.avatar_shape_values = dict(values)
            rig.avatar_shape_sex = sex
            rig.avatar_shape_reference = REFERENCE_ID
            if source_xml_b64 is not None:
                rig.avatar_shape_xml_source_b64 = source_xml_b64
            for obj in objects:
                obj.mesh.vertices = deformed_vertices(rig, obj.skin_binding)
                obj.mesh.validate()
            self.validate()
        except Exception as exc:
            (rig.avatar_shape_values, rig.avatar_shape_sex, rig.avatar_shape_reference,
             rig.avatar_shape_xml_source_b64) = (
                old_values, old_sex, old_reference, old_source_xml
            )
            for obj, vertices in zip(objects, old_vertices):
                obj.mesh.vertices = vertices
            if isinstance(exc, (RiggingError, SceneError)):
                raise SceneError(str(exc)) from exc
            raise
        return sum(len(obj.mesh.vertices) for obj in objects)

    def approve_viewer_collision_baseline(self, skeleton_id: str, confirmation: str) -> dict[str, Any]:
        """Record an explicit, fingerprinted creator assertion for the SL baseline."""
        rig = self._skeleton(skeleton_id)
        try:
            from .viewer_collision_baselines import approve_collision_baseline
            return approve_collision_baseline(rig, confirmation)
        except RiggingError as exc:
            raise SceneError(str(exc)) from exc

    def evaluate_animation_frame(self, clip_id: str, frame: float) -> int:
        """Evaluate one clip frame deterministically and deform every bound mesh."""
        try:
            clip = self.animation_clips[clip_id]
        except (KeyError, TypeError) as exc:
            raise SceneError("Animation clip does not exist") from exc
        try:
            clip.validate()
            frame = _number(frame, "Animation frame")
            affected = {curve.skeleton_id for curve in clip.curves}
            for skeleton_id in affected:
                self._skeleton(skeleton_id)
            samples: dict[tuple[str, str, str], dict[int, float]] = {}
            for curve in clip.curves:
                rig = self._skeleton(curve.skeleton_id)
                if not any(bone.id == curve.bone_id for bone in rig.bones):
                    raise SceneError("Animation curve references a missing bone")
                samples.setdefault((curve.skeleton_id, curve.bone_id, curve.path), {})[
                    curve.component] = curve.sample(frame)
            old = [(bone, bone.pose_translation, bone.pose_rotation_degrees)
                   for skeleton_id in affected for bone in self._skeleton(skeleton_id).bones]
            old_vertices = {object_id: self.objects[object_id].mesh.vertices
                            for skeleton_id in affected
                            for object_id in self._skeleton(skeleton_id).bound_object_ids()}
            old_clip, old_frame = self.active_animation_clip_id, self.animation_frame
            try:
                for bone, _translation, _rotation in old:
                    bone.pose_translation = (0.0, 0.0, 0.0)
                    bone.pose_rotation_degrees = (0.0, 0.0, 0.0)
                for (skeleton_id, bone_id, path), components in samples.items():
                    bone = next(item for item in self._skeleton(skeleton_id).bones if item.id == bone_id)
                    if path == "translation":
                        values = list(bone.pose_translation)
                        for component, value in components.items():
                            values[component] = value
                        bone.pose_translation = tuple(values)
                    elif path == "rotation_euler":
                        values = list(bone.pose_rotation_degrees)
                        for component, value in components.items():
                            values[component] = value
                        bone.pose_rotation_degrees = tuple(values)
                    else:
                        values = [1.0, 0.0, 0.0, 0.0]
                        for component, value in components.items():
                            values[component] = value
                        norm = math.sqrt(sum(value * value for value in values))
                        if norm <= 1e-12:
                            raise SceneError("Quaternion animation sampled a zero rotation")
                        w, x, y, z = (value / norm for value in values)
                        roll = math.atan2(2 * (w * x + y * z), 1 - 2 * (x * x + y * y))
                        sin_pitch = 2 * (w * y - z * x)
                        pitch = math.copysign(math.pi / 2, sin_pitch) if abs(sin_pitch) >= 1 else math.asin(sin_pitch)
                        yaw = math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))
                        bone.pose_rotation_degrees = tuple(math.degrees(value) for value in (roll, pitch, yaw))
                for skeleton_id in affected:
                    rig = self._skeleton(skeleton_id)
                    for object_id in rig.bound_object_ids():
                        obj = self._object(object_id)
                        if obj.skin_binding is None or obj.skin_binding.skeleton_id != skeleton_id:
                            raise SceneError("Animation target has an invalid skin binding")
                        obj.mesh.vertices = deformed_vertices(rig, obj.skin_binding)
                        obj.mesh.validate()
                self.active_animation_clip_id, self.animation_frame = clip_id, frame
                self.validate()
            except Exception:
                for bone, translation, rotation in old:
                    bone.pose_translation, bone.pose_rotation_degrees = translation, rotation
                for object_id, vertices in old_vertices.items():
                    self.objects[object_id].mesh.vertices = vertices
                self.active_animation_clip_id, self.animation_frame = old_clip, old_frame
                raise
            return sum(len(self.objects[object_id].mesh.vertices) for skeleton_id in affected
                       for object_id in self._skeleton(skeleton_id).bound_object_ids())
        except (AnimationError, RiggingError) as exc:
            raise SceneError(str(exc)) from exc

    def capture_animation_pose(self, clip_id: str) -> dict[str, Any]:
        """Capture the transient pose state needed to restore a playback preview."""
        clip = self.animation_clips.get(clip_id)
        if clip is None:
            raise SceneError("Animation clip does not exist")
        clip.validate()
        skeleton_ids = {curve.skeleton_id for curve in clip.curves}
        for skeleton_id in skeleton_ids:
            self._skeleton(skeleton_id)
        return {
            "clip_id": self.active_animation_clip_id,
            "frame": self.animation_frame,
            "skeletons": {
                skeleton_id: [
                    (bone.id, bone.pose_translation, bone.pose_rotation_degrees)
                    for bone in self._skeleton(skeleton_id).bones
                ] for skeleton_id in skeleton_ids
            },
        }

    def restore_animation_pose(self, state: Mapping[str, Any]) -> None:
        """Restore pre-preview bone pose and recompute bound meshes atomically."""
        if not isinstance(state, Mapping) or not isinstance(state.get("skeletons"), Mapping):
            raise SceneError("Animation preview state is invalid")
        skeleton_states = state["skeletons"]
        if any(skeleton_id not in self.skeletons for skeleton_id in skeleton_states):
            raise SceneError("Animation preview references a missing skeleton")
        old_poses = {
            skeleton_id: [(bone, bone.pose_translation, bone.pose_rotation_degrees)
                          for bone in self._skeleton(skeleton_id).bones]
            for skeleton_id in skeleton_states
        }
        object_ids = {object_id for skeleton_id in skeleton_states
                      for object_id in self._skeleton(skeleton_id).bound_object_ids()}
        old_vertices = {object_id: self._object(object_id).mesh.vertices for object_id in object_ids}
        old_clip, old_frame = self.active_animation_clip_id, self.animation_frame
        try:
            for skeleton_id, values in skeleton_states.items():
                if not isinstance(values, list):
                    raise SceneError("Animation preview bone state is invalid")
                rig = self._skeleton(skeleton_id)
                by_id = {bone.id: bone for bone in rig.bones}
                if len(values) != len(by_id):
                    raise SceneError("Animation preview bone state is incomplete")
                for entry in values:
                    if not isinstance(entry, (tuple, list)) or len(entry) != 3 or entry[0] not in by_id:
                        raise SceneError("Animation preview bone state contains an invalid bone")
                    bone = by_id[entry[0]]
                    bone.pose_translation = _vector(entry[1], 3, "Bone pose translation")
                    bone.pose_rotation_degrees = _vector(entry[2], 3, "Bone pose rotation")
            for object_id in object_ids:
                obj = self._object(object_id)
                if obj.skin_binding is None:
                    raise SceneError("Animation preview binding is no longer valid")
                rig = self._skeleton(obj.skin_binding.skeleton_id)
                obj.mesh.vertices = deformed_vertices(rig, obj.skin_binding)
                obj.mesh.validate()
            self.active_animation_clip_id = state.get("clip_id")
            self.animation_frame = _number(state.get("frame", 1.0), "Animation frame")
            self.validate()
        except Exception:
            for values in old_poses.values():
                for bone, translation, rotation in values:
                    bone.pose_translation, bone.pose_rotation_degrees = translation, rotation
            for object_id, vertices in old_vertices.items():
                if object_id in self.objects:
                    self.objects[object_id].mesh.vertices = vertices
            self.active_animation_clip_id, self.animation_frame = old_clip, old_frame
            raise

    def create_animation_clip(self, name: str, frame_rate: float = 24.0,
                              clip_id: str | None = None) -> AnimationClip:
        if not isinstance(name, str) or not name.strip() or len(name) > 512:
            raise SceneError("Animation clip name must contain 1-512 characters")
        try:
            resolved = str(uuid.UUID(clip_id)) if clip_id else str(uuid.uuid4())
        except (ValueError, TypeError, AttributeError) as exc:
            raise SceneError("Animation clip ID must be a UUID") from exc
        if resolved in self.animation_clips:
            raise SceneError("Animation clip ID already exists")
        if isinstance(frame_rate, bool) or not isinstance(frame_rate, (int, float)) or not math.isfinite(frame_rate) or not 0.001 <= frame_rate <= 1000:
            raise SceneError("Animation frame rate must be between 0.001 and 1000")
        clip = AnimationClip(resolved, name.strip(), float(frame_rate), [])
        # An empty clip is a valid authoring state; validation starts once
        # its first key is inserted.
        self.animation_clips[clip.id] = clip
        return clip

    def key_bone_pose(self, clip_id: str, skeleton_id: str, bone_id: str,
                      frame: float) -> int:
        clip = self.animation_clips.get(clip_id)
        rig = self._skeleton(skeleton_id)
        bone = next((item for item in rig.bones if item.id == bone_id), None)
        if clip is None or bone is None:
            raise SceneError("Choose an existing animation clip, skeleton, and bone")
        frame = _number(frame, "Animation frame")
        import copy
        candidate = copy.deepcopy(clip)
        values = {"translation": bone.pose_translation,
                  "rotation_euler": bone.pose_rotation_degrees}
        for path, vector in values.items():
            for component, value in enumerate(vector):
                curve = next((item for item in candidate.curves if item.skeleton_id == rig.id
                              and item.bone_id == bone.id and item.path == path
                              and item.component == component), None)
                if curve is None:
                    curve = AnimationCurve(rig.id, bone.id, path, component, [])
                    candidate.curves.append(curve)
                existing = next((key for key in curve.keyframes if key.frame == frame), None)
                if existing is None:
                    curve.keyframes.append(AnimationKeyframe(frame, value))
                    curve.keyframes.sort(key=lambda key: key.frame)
                else:
                    existing.value = value
        try:
            candidate.validate()
        except AnimationError as exc:
            raise SceneError(str(exc)) from exc
        self.animation_clips[clip_id] = candidate
        self.active_animation_clip_id = candidate.id
        self.animation_frame = frame
        return sum(len(curve.keyframes) for curve in candidate.curves)

    def set_animation_key_value(self, clip_id: str, skeleton_id: str, bone_id: str,
                                path: str, component: int, frame: float, value: float) -> None:
        clip = self.animation_clips.get(clip_id)
        if clip is None:
            raise SceneError("Animation clip does not exist")
        frame = _number(frame, "Animation key frame")
        value = _number(value, "Animation key value")
        import copy
        candidate = copy.deepcopy(clip)
        curve = next((item for item in candidate.curves
                      if item.skeleton_id == skeleton_id and item.bone_id == bone_id
                      and item.path == path and item.component == component), None)
        key = next((item for item in curve.keyframes if item.frame == frame), None) if curve else None
        if key is None:
            raise SceneError("Select an existing animation keyframe to edit")
        key.value = value
        try:
            candidate.validate()
        except AnimationError as exc:
            raise SceneError(str(exc)) from exc
        self.animation_clips[clip_id] = candidate

    def _skeleton(self, skeleton_id: str) -> Skeleton:
        try:
            return self.skeletons[skeleton_id]
        except (KeyError, TypeError) as exc:
            raise SceneError(f"Unknown skeleton: {skeleton_id}") from exc

    def set_object_modifiers(self, object_id: str, modifiers: list[dict[str, Any]]) -> None:
        """Replace an object's modifier stack after validating its evaluated result."""
        obj = self._object(object_id)
        candidate = [dict(item, parameters=dict(item.get("parameters", {}))) for item in modifiers]
        validate_modifiers(candidate)
        if obj.group and candidate:
            raise SceneError("A group has no surface of its own. Open the group and select an object in it")
        if obj.light is not None and candidate:
            raise SceneError(f"{obj.name} is a light and has no surface, so modifiers do not work on it")
        if (obj.skin_binding is not None or obj.unresolved_skin is not None or obj.collada_skin_controller is not None) and (
                any(item["type"] == "optimize" for item in candidate) and not any(item["type"] == "optimize" for item in obj.modifiers)):
            raise SceneError(f"{obj.name} is attached to a skeleton, and its bone weights would not fit fewer points. "
                             "Use Optimize before attaching it. For uploads, LOD and Physics in the Nexus tab works on it")
        # Evaluate before changing persistent state so an invalid parameter or
        # topology failure cannot leave a broken modifier stack behind.
        trial = replace(obj, modifiers=candidate)
        if candidate:
            from .line_models import problem
            wrong = problem(trial)
            if wrong:
                raise SceneError(wrong)
        trial.shown_mesh()
        obj.modifiers = candidate

    def make_cloth(
        self, object_id: str, *, pinned_vertices: list[int] | None = None,
        stiffness: float = 0.8, damping: float = 0.02, gravity: float = 9.81,
        floor_height: float = 0.0,
    ) -> dict[str, Any]:
        """Enable bounded mass-spring cloth simulation on an editable mesh."""
        obj = self._object(object_id)
        if len(obj.mesh.vertices) < 3 or not obj.mesh.edges:
            raise SceneError("Cloth needs a mesh with at least three connected vertices")
        stiffness = _number(stiffness, "Cloth stiffness")
        damping = _number(damping, "Cloth damping")
        gravity = _number(gravity, "Cloth gravity")
        floor_height = _number(floor_height, "Cloth floor height")
        if not -100.0 <= gravity <= 100.0 or abs(floor_height) > 100_000.0:
            raise SceneError("Cloth gravity or floor height exceeds its safe range")
        if not 0.01 <= stiffness <= 1.0:
            raise SceneError("Cloth stiffness must be from 0.01 to 1")
        if not 0.0 <= damping <= 0.25:
            raise SceneError("Cloth damping must be from 0 to 0.25")
        if pinned_vertices is None:
            if self.selection_mode == "vertex" and self.component_object_id == object_id:
                pinned_vertices = list(self.selected_vertex_indices)
            else:
                z_values = [vertex[2] for vertex in obj.mesh.vertices]
                highest = max(z_values)
                tolerance = max(1e-8, (highest - min(z_values)) * 1e-6)
                pinned_vertices = [index for index, value in enumerate(z_values)
                                   if highest - value <= tolerance]
                # A horizontal sheet has a constant Z coordinate. Pin its far
                # Y edge so a newly created plane behaves like a hanging sheet.
                if len(pinned_vertices) == len(obj.mesh.vertices):
                    y_values = [vertex[1] for vertex in obj.mesh.vertices]
                    far_edge = max(y_values)
                    pinned_vertices = [index for index, value in enumerate(y_values)
                                       if abs(value - far_edge) <= 1e-8]
        if not isinstance(pinned_vertices, list):
            raise SceneError("Cloth pins must be a list of unique vertex indices")
        if any(type(index) is not int or not 0 <= index < len(obj.mesh.vertices)
               for index in pinned_vertices):
            raise SceneError("Cloth pin selection contains a missing vertex")
        if len(set(pinned_vertices)) != len(pinned_vertices):
            raise SceneError("Cloth pins must be a list of unique vertex indices")
        obj.cloth_settings = {
            "enabled": True,
            "pinned_vertices": sorted(pinned_vertices),
            "stiffness": stiffness,
            "damping": damping,
            "gravity": gravity,
            "floor_height": floor_height,
        }
        return dict(obj.cloth_settings)

    def simulate_cloth(self, object_id: str, steps: int = 120) -> dict[str, Any]:
        """Advance a deterministic local-space cloth drape and store its mesh result."""
        obj = self._object(object_id)
        settings = obj.cloth_settings
        if not settings or not settings.get("enabled"):
            raise SceneError("Convert the selected mesh to cloth before simulating it")
        if type(steps) is not int or not 1 <= steps <= 600:
            raise SceneError("Cloth simulation steps must be from 1 to 600")
        if len(obj.mesh.vertices) > 2_500:
            raise SceneError(
                "This CPU cloth solver is limited to 2,500 vertices per operation; use a lower-resolution cloth mesh"
            )

        positions = [list(vertex) for vertex in obj.mesh.vertices]
        previous = [list(vertex) for vertex in obj.mesh.vertices]
        pinned = set(settings["pinned_vertices"])
        if len(pinned) == len(positions):
            raise SceneError("Cloth cannot simulate while every vertex is pinned")
        springs: dict[tuple[int, int], tuple[float, float]] = {}
        for edge in obj.mesh.edges:
            springs[edge] = (math.dist(positions[edge[0]], positions[edge[1]]), settings["stiffness"])
        for face in obj.mesh.faces:
            if len(face) == 4:
                for first, second in ((face[0], face[2]), (face[1], face[3])):
                    key = (min(first, second), max(first, second))
                    springs.setdefault(key, (math.dist(positions[first], positions[second]),
                                             settings["stiffness"] * 0.12))
        if not springs:
            raise SceneError("Cloth mesh has no usable structural edges")

        fixed = [positions[index][:] for index in pinned]
        dt_squared = (1.0 / 60.0) ** 2
        damping_factor = 1.0 - settings["damping"]
        floor = settings["floor_height"]
        gravity = settings["gravity"]
        for _ in range(steps):
            for index, point in enumerate(positions):
                if index in pinned:
                    continue
                old = previous[index]
                previous[index] = point[:]
                point[0] += (point[0] - old[0]) * damping_factor
                point[1] += (point[1] - old[1]) * damping_factor
                point[2] += (point[2] - old[2]) * damping_factor - gravity * dt_squared
                if point[2] < floor:
                    point[2] = floor
                    previous[index][2] = floor
            for _iteration in range(4):
                for (first, second), (rest_length, spring_strength) in springs.items():
                    a, b = positions[first], positions[second]
                    delta = [b[axis] - a[axis] for axis in range(3)]
                    length = math.sqrt(sum(component * component for component in delta))
                    if length <= 1e-12:
                        continue
                    correction = (length - rest_length) / length * spring_strength
                    first_weight = 0.0 if first in pinned else 1.0
                    second_weight = 0.0 if second in pinned else 1.0
                    total_weight = first_weight + second_weight
                    if total_weight == 0.0:
                        continue
                    for axis in range(3):
                        adjustment = delta[axis] * correction
                        a[axis] += adjustment * first_weight / total_weight
                        b[axis] -= adjustment * second_weight / total_weight
            for index, point in zip(pinned, fixed):
                positions[index] = point[:]
        obj.mesh.vertices = [tuple(vertex) for vertex in positions]
        obj.mesh.validate()
        return {"object_id": object_id, "steps": steps, "vertices": len(positions),
                "pinned_vertices": len(pinned), "floor_height": floor}

    def add_material(self, material: Material | None = None) -> Material:
        material = material or Material()
        material.validate()
        if material.id in self.materials:
            raise SceneError(f"Duplicate material ID: {material.id}")
        self.materials[material.id] = material
        return material

    def set_material_color(self, material_id: str, color: Vec4) -> None:
        material = self._material(material_id)
        rgba = _vector(color, 4, "Diffuse color")
        if any(value < 0.0 or value > 1.0 for value in rgba):
            raise SceneError("Diffuse color components must be between 0 and 1")
        material.diffuse_color = rgba  # type: ignore[assignment]

    def set_material_map(self, material_id: str, role: str, asset_id: str | None) -> None:
        material = self._material(material_id)
        if role not in _MAP_ROLES:
            raise SceneError(f"Unsupported traditional material map role: {role!r}")
        if asset_id is None:
            material.texture_maps.pop(role, None)
        elif not isinstance(asset_id, str) or not asset_id.strip():
            raise SceneError("Material texture asset ID must be a non-empty string or null")
        else:
            material.texture_maps[role] = asset_id
        material.validate()

    def assign_face_material(
        self, object_id: str, face_indices: list[int], material_id: str | None,
    ) -> None:
        """Assign a material to selected polygons; null restores object inheritance."""
        obj = self._object(object_id)
        if material_id is not None and material_id not in self.materials:
            raise SceneError(f"Unknown material: {material_id}")
        if not isinstance(face_indices, list) or not face_indices:
            raise SceneError("Select at least one polygon to assign a material")
        if len(set(face_indices)) != len(face_indices):
            raise SceneError("Face material assignment contains duplicate polygon indices")
        if any(type(index) is not int or not 0 <= index < len(obj.mesh.faces) for index in face_indices):
            raise SceneError("Face material assignment references a missing polygon")
        if not obj.mesh.face_material_ids:
            obj.mesh.face_material_ids = [None] * len(obj.mesh.faces)
        for index in face_indices:
            obj.mesh.face_material_ids[index] = material_id

    def transform_uv_map(
        self,
        object_id: str,
        map_name: str,
        *,
        scale: Vec2 = (1.0, 1.0),
        rotation_degrees: float = 0.0,
        offset: Vec2 = (0.0, 0.0),
        center: Vec2 = (0.5, 0.5),
    ) -> None:
        obj = self._object(object_id)
        if map_name not in obj.mesh.uv_maps:
            raise SceneError(f"Unknown UV map: {map_name}")
        sx, sy = _vector(scale, 2, "UV scale")
        ox, oy = _vector(offset, 2, "UV offset")
        cx, cy = _vector(center, 2, "UV center")
        angle = math.radians(_number(rotation_degrees, "UV rotation"))
        cosine, sine = math.cos(angle), math.sin(angle)
        transformed: list[list[Vec2]] = []
        for face in obj.mesh.uv_maps[map_name]:
            transformed_face: list[Vec2] = []
            for u, v in face:
                x, y = (u - cx) * sx, (v - cy) * sy
                transformed_face.append(_vector((
                    cosine * x - sine * y + cx + ox,
                    sine * x + cosine * y + cy + oy,
                ), 2, "Transformed UV coordinate"))  # type: ignore[arg-type]
            transformed.append(transformed_face)
        obj.mesh.uv_maps[map_name] = transformed
        obj.mesh.active_uv_map = map_name

    def transform_uv_faces(
        self,
        object_id: str,
        map_name: str,
        face_indices: list[int],
        *,
        scale: Vec2 = (1.0, 1.0),
        rotation_degrees: float = 0.0,
        offset: Vec2 = (0.0, 0.0),
        center: Vec2 = (0.5, 0.5),
    ) -> None:
        """Transform UV coordinates only on the selected polygons."""
        obj = self._object(object_id)
        if map_name not in obj.mesh.uv_maps:
            raise SceneError(f"Unknown UV map: {map_name}")
        if not isinstance(face_indices, list) or not face_indices:
            raise SceneError("Select one or more polygons before transforming their UVs")
        if any(type(index) is not int or not 0 <= index < len(obj.mesh.faces) for index in face_indices):
            raise SceneError("UV transform polygon index is outside the mesh")
        if len(set(face_indices)) != len(face_indices):
            raise SceneError("UV transform selection contains duplicate polygons")
        sx, sy = _vector(scale, 2, "UV scale")
        ox, oy = _vector(offset, 2, "UV offset")
        cx, cy = _vector(center, 2, "UV center")
        angle = math.radians(_number(rotation_degrees, "UV rotation"))
        cosine, sine = math.cos(angle), math.sin(angle)
        transformed = [list(coords) for coords in obj.mesh.uv_maps[map_name]]
        for face_index in face_indices:
            transformed_face = []
            for u, v in transformed[face_index]:
                x, y = (u - cx) * sx, (v - cy) * sy
                transformed_face.append(_vector((
                    cosine * x - sine * y + cx + ox,
                    sine * x + cosine * y + cy + oy,
                ), 2, "Transformed UV coordinate"))
            transformed[face_index] = transformed_face
        candidate_maps = {name: [list(coords) for coords in faces]
                          for name, faces in obj.mesh.uv_maps.items()}
        candidate_maps[map_name] = transformed
        candidate = MeshData(list(obj.mesh.vertices), list(obj.mesh.faces),
                             candidate_maps, map_name)
        candidate.validate()
        obj.mesh._inherit_face_data(candidate)
        obj.mesh = candidate

    def set_uv_corner(
        self, object_id: str, map_name: str, face_index: int, corner_index: int, coordinate: Vec2,
    ) -> None:
        """Set one polygon-corner UV coordinate after validating the replacement mesh."""
        obj = self._object(object_id)
        if map_name not in obj.mesh.uv_maps:
            raise SceneError(f"Unknown UV map: {map_name}")
        if type(face_index) is not int or not 0 <= face_index < len(obj.mesh.faces):
            raise SceneError("UV polygon index is outside the mesh")
        if type(corner_index) is not int or not 0 <= corner_index < len(obj.mesh.faces[face_index]):
            raise SceneError("UV corner index is outside the polygon")
        uv = _vector(coordinate, 2, "UV coordinate")
        candidate_maps = {name: [list(coords) for coords in faces]
                          for name, faces in obj.mesh.uv_maps.items()}
        candidate_maps[map_name][face_index][corner_index] = uv  # type: ignore[assignment]
        candidate = MeshData(list(obj.mesh.vertices), list(obj.mesh.faces),
                             candidate_maps, map_name)
        candidate.validate()
        obj.mesh._inherit_face_data(candidate)
        obj.mesh = candidate

    def _uv_island_groups(self, object_id: str, map_name: str) -> list[tuple[int, ...]]:
        obj = self._object(object_id)
        if map_name not in obj.mesh.uv_maps:
            raise SceneError(f"Unknown UV map: {map_name}")
        edge_uses: dict[tuple[int, int], list[tuple[int, int, int, Vec2, Vec2]]] = defaultdict(list)
        for face_index, face in enumerate(obj.mesh.faces):
            uv_face = obj.mesh.uv_maps[map_name][face_index]
            for corner, (start, end) in enumerate(zip(face, face[1:] + face[:1])):
                edge_uses[(min(start, end), max(start, end))].append(
                    (face_index, start, end, uv_face[corner], uv_face[(corner + 1) % len(face)])
                )
        adjacency: dict[int, set[int]] = defaultdict(set)
        for uses in edge_uses.values():
            if len(uses) > 2:
                raise SceneError("Cannot find UV islands while non-manifold mesh edges are present")
            if len(uses) != 2:
                continue
            left, right = uses
            left_uv = {left[1]: left[3], left[2]: left[4]}
            right_uv = {right[1]: right[3], right[2]: right[4]}
            if all(
                math.dist(left_uv[vertex], right_uv[vertex]) <= 1e-7
                for vertex in (left[1], left[2])
            ):
                adjacency[left[0]].add(right[0])
                adjacency[right[0]].add(left[0])
        groups = []
        unseen = set(range(len(obj.mesh.faces)))
        while unseen:
            seed = min(unseen)
            connected = {seed}
            pending = [seed]
            unseen.remove(seed)
            while pending:
                for neighbor in adjacency[pending.pop()] & unseen:
                    unseen.remove(neighbor)
                    connected.add(neighbor)
                    pending.append(neighbor)
            groups.append(tuple(sorted(connected)))
        return groups

    def select_uv_islands(
        self, object_id: str, map_name: str, seed_face_indices: list[int],
    ) -> list[int]:
        obj = self._object(object_id)
        if not isinstance(seed_face_indices, list) or not seed_face_indices:
            raise SceneError("Select one or more polygons before selecting UV islands")
        if any(type(index) is not int or not 0 <= index < len(obj.mesh.faces) for index in seed_face_indices):
            raise SceneError("UV island seed polygon index is outside the mesh")
        if len(set(seed_face_indices)) != len(seed_face_indices):
            raise SceneError("UV island seed selection contains duplicates")
        seeds = set(seed_face_indices)
        result = sorted({face for group in self._uv_island_groups(object_id, map_name)
                         if seeds.intersection(group) for face in group})
        self.set_component_selection(object_id, "face", result)
        return result

    def pack_uv_islands(
        self, object_id: str, map_name: str, seed_face_indices: list[int], padding: float = 0.02,
        allow_rotation: bool = True,
    ) -> dict[str, Any]:
        """Pack selected UV islands into the unit tile using uniform-scale shelf packing."""
        obj = self._object(object_id)
        if not isinstance(seed_face_indices, list) or not seed_face_indices:
            raise SceneError("Select one or more polygons before packing UV islands")
        if any(type(index) is not int or not 0 <= index < len(obj.mesh.faces) for index in seed_face_indices):
            raise SceneError("UV island seed polygon index is outside the mesh")
        if len(set(seed_face_indices)) != len(seed_face_indices):
            raise SceneError("UV island seed selection contains duplicates")
        padding = _number(padding, "UV island padding")
        if not 0.0 <= padding <= 0.25:
            raise SceneError("UV island padding must be between 0 and 0.25")
        if type(allow_rotation) is not bool:
            raise SceneError("UV island rotation setting must be a boolean")
        if map_name not in obj.mesh.uv_maps:
            raise SceneError(f"Unknown UV map: {map_name}")
        seed_set = set(seed_face_indices)
        islands = [group for group in self._uv_island_groups(object_id, map_name)
                   if seed_set.intersection(group)]
        uv_faces = obj.mesh.uv_maps[map_name]
        bounds = []
        for group in islands:
            coordinates = [uv for face_index in group for uv in uv_faces[face_index]]
            min_u, max_u = min(uv[0] for uv in coordinates), max(uv[0] for uv in coordinates)
            min_v, max_v = min(uv[1] for uv in coordinates), max(uv[1] for uv in coordinates)
            width, height = max_u - min_u, max_v - min_v
            if width <= 1e-12 or height <= 1e-12:
                raise SceneError("Cannot pack a UV island with zero-width or zero-height bounds")
            bounds.append((group, min_u, min_v, width, height))
        if not bounds:
            raise SceneError("No UV islands were found for the selected polygons")

        from .uv_unwrap import pack_boxes
        found = pack_boxes([(width, height) for *_rest, width, height in bounds], padding, allow_rotation)
        if found is None:
            raise SceneError("Selected UV islands do not fit inside the tile with that padding")
        low, places = found

        transformed_faces = sorted({face for group in islands for face in group})
        candidate_maps = {name: [list(coords) for coords in faces]
                          for name, faces in obj.mesh.uv_maps.items()}
        rotated_count = 0
        for (group, island_min_u, island_min_v, _width, island_height), place in zip(bounds, places):
            offset_u, offset_v, rotated = place
            if rotated:
                rotated_count += 1
            for face_index in group:
                candidate_maps[map_name][face_index] = [
                    ((offset_u + (island_height - (uv[1] - island_min_v)) * low,
                      offset_v + (uv[0] - island_min_u) * low) if rotated else
                     (offset_u + (uv[0] - island_min_u) * low,
                      offset_v + (uv[1] - island_min_v) * low))
                    for uv in uv_faces[face_index]
                ]
        candidate = MeshData(list(obj.mesh.vertices), list(obj.mesh.faces),
                             candidate_maps, map_name)
        candidate.validate()
        obj.mesh._inherit_face_data(candidate)
        obj.mesh = candidate
        self.set_component_selection(object_id, "face", transformed_faces)
        return {"island_count": len(islands), "face_indices": transformed_faces,
                "scale": low, "rotated_islands": rotated_count}

    def add_box(self, name: str, dimensions: Vec3, *, segments: tuple[int, int, int] = (1, 1, 1)) -> SceneObject:
        width, depth, height = _vector(dimensions, 3, "Box dimensions")
        if not isinstance(name, str) or not name or len(name) > 512:
            raise SceneError("Object name must contain 1-512 characters")
        if any(component <= 0.0 for component in (width, depth, height)):
            raise SceneError("Box dimensions must be greater than zero")
        settings = _shape_settings("box", width=width, depth=depth, height=height, width_segments=segments[0],
                                   depth_segments=segments[1], height_segments=segments[2])
        if tuple(segments) != (1, 1, 1):
            return self._add_object(name, MeshData(*box_geometry(width, depth, height, *segments)), settings)
        x, y, z = width / 2.0, depth / 2.0, height / 2.0
        vertices: list[Vec3] = [
            (-x, -y, -z), (x, -y, -z), (x, y, -z), (-x, y, -z),
            (-x, -y, z), (x, -y, z), (x, y, z), (-x, y, z),
        ]
        faces = [
            (0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
            (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7),
        ]
        mesh = MeshData(vertices, faces)
        return self._add_object(name, mesh, settings)

    def add_plane(
        self, name: str, width: float, depth: float, *, segments: tuple[int, int] = (1, 1)
    ) -> SceneObject:
        width = _number(width, "Plane width")
        depth = _number(depth, "Plane depth")
        if width <= 0.0 or depth <= 0.0:
            raise SceneError("Plane dimensions must be greater than zero")
        settings = _shape_settings("plane", width=width, depth=depth,
                                   width_segments=segments[0], depth_segments=segments[1])
        if tuple(segments) != (1, 1):
            return self._add_object(name, MeshData(*plane_geometry(width, depth, *segments)), settings)
        x, y = width / 2.0, depth / 2.0
        mesh = MeshData(
            [(-x, -y, 0.0), (x, -y, 0.0), (x, y, 0.0), (-x, y, 0.0)],
            [(0, 1, 2, 3)],
        )
        return self._add_object(name, mesh, settings)

    def add_cloth_sheet(
        self, name: str, width: float, depth: float, segments: int = 16, height: float = 2.0,
    ) -> SceneObject:
        """Create a UV-mapped grid sheet with its far edge pinned for cloth draping."""
        width = _number(width, "Cloth sheet width")
        depth = _number(depth, "Cloth sheet depth")
        height = _number(height, "Cloth sheet height")
        if width <= 0.0 or depth <= 0.0:
            raise SceneError("Cloth sheet width and depth must be greater than zero")
        if type(segments) is not int or not 2 <= segments <= 64:
            raise SceneError("Cloth sheet resolution must be from 2 to 64 segments per side")
        vertices: list[Vec3] = []
        for row in range(segments + 1):
            y = -depth / 2.0 + depth * row / segments
            for column in range(segments + 1):
                x = -width / 2.0 + width * column / segments
                vertices.append((x, y, height))
        faces = []
        side = segments + 1
        for row in range(segments):
            for column in range(segments):
                first = row * side + column
                faces.append((first, first + 1, first + side + 1, first + side))
        mesh = MeshData(vertices, faces)
        obj = self._add_object(name, mesh)
        pins = [segments * side + column for column in range(side)]
        self.make_cloth(obj.id, pinned_vertices=pins, floor_height=0.0)
        return obj

    def add_cylinder(
        self, name: str, radius: float, depth: float, *, segments: int = 32, top_radius: float | None = None,
        height_segments: int = 1,
    ) -> SceneObject:
        radius = _number(radius, "Cylinder radius")
        depth = _number(depth, "Cylinder depth")
        top_radius = radius if top_radius is None else _number(top_radius, "Cylinder top radius")
        if radius <= 0.0 or top_radius < 0.0 or depth <= 0.0:
            raise SceneError("Cylinder radii and depth are outside the supported range")
        if type(segments) is not int or not 3 <= segments <= 4096:
            raise SceneError("Cylinder segments must be an integer between 3 and 4096")
        if type(height_segments) is not int or not 1 <= height_segments <= 500 or segments * height_segments > 100_000:
            raise SceneError("Cylinder height segments are outside the supported range")
        bottom_z, top_z = -depth / 2.0, depth / 2.0
        vertices: list[Vec3] = []
        for step in range(height_segments + 1):
            amount = step / height_segments
            z = top_z if step == height_segments else bottom_z + depth * amount
            ring_radius = top_radius if step == height_segments else radius + (top_radius - radius) * amount
            if ring_radius == 0.0:
                continue
            vertices.extend(
                (ring_radius * math.cos(2.0 * math.pi * index / segments),
                 ring_radius * math.sin(2.0 * math.pi * index / segments), z)
                for index in range(segments)
            )
        bottom_indices = list(range(segments))
        last = height_segments * segments
        top_indices = list(range(last, last + segments)) if top_radius > 0 else []
        apex_index = len(vertices) if top_radius == 0 else None
        if apex_index is not None:
            vertices.append((0.0, 0.0, top_z))
        faces: list[tuple[int, ...]] = [tuple(reversed(bottom_indices))]
        if top_indices:
            faces.append(tuple(top_indices))
        for step in range(height_segments):
            low, high = step * segments, (step + 1) * segments
            for index in range(segments):
                following = (index + 1) % segments
                if top_indices or step < height_segments - 1:
                    faces.append((low + index, low + following, high + following, high + index))
                else:
                    faces.append((low + index, low + following, apex_index))
        sizes = {"radius": radius, "height": depth, "segments": segments, "height_segments": height_segments}
        settings = (_shape_settings("cylinder", **sizes) if top_radius == radius
                    else _shape_settings("cone", top_radius=top_radius, **sizes))
        return self._add_object(name, MeshData(vertices, faces), settings)

    def add_torus(
        self,
        name: str,
        major_radius: float,
        minor_radius: float,
        *,
        major_segments: int = 48,
        minor_segments: int = 12,
    ) -> SceneObject:
        """Create a closed torus with bounded mesh allocation."""
        major_radius = _number(major_radius, "Torus major radius")
        minor_radius = _number(minor_radius, "Torus minor radius")
        if major_radius <= 0.0 or minor_radius <= 0.0 or minor_radius >= major_radius:
            raise SceneError("Torus radii must be positive and the minor radius smaller than the major radius")
        if type(major_segments) is not int or not 3 <= major_segments <= 2048:
            raise SceneError("Torus major segments must be an integer between 3 and 2048")
        if type(minor_segments) is not int or not 3 <= minor_segments <= 2048:
            raise SceneError("Torus minor segments must be an integer between 3 and 2048")
        if major_segments * minor_segments > 250_000:
            raise SceneError("Requested torus resolution would exceed the safe primitive allocation limit")

        vertices: list[Vec3] = []
        for major_index in range(major_segments):
            u = 2.0 * math.pi * major_index / major_segments
            cosine_u, sine_u = math.cos(u), math.sin(u)
            for minor_index in range(minor_segments):
                v = 2.0 * math.pi * minor_index / minor_segments
                ring = major_radius + minor_radius * math.cos(v)
                vertices.append((ring * cosine_u, ring * sine_u, minor_radius * math.sin(v)))

        faces: list[tuple[int, ...]] = []
        for major_index in range(major_segments):
            next_major = (major_index + 1) % major_segments
            for minor_index in range(minor_segments):
                next_minor = (minor_index + 1) % minor_segments
                faces.append((
                    major_index * minor_segments + minor_index,
                    next_major * minor_segments + minor_index,
                    next_major * minor_segments + next_minor,
                    major_index * minor_segments + next_minor,
                ))
        return self._add_object(name, MeshData(vertices, faces), _shape_settings(
            "torus", major_radius=major_radius, minor_radius=minor_radius,
            major_segments=major_segments, minor_segments=minor_segments))

    def add_capsule(
        self,
        name: str,
        radius: float,
        height: float,
        *,
        segments: int = 32,
        hemisphere_rings: int = 8,
    ) -> SceneObject:
        """Create a closed vertical capsule, including a sphere when height is 2r."""
        radius = _number(radius, "Capsule radius")
        height = _number(height, "Capsule height")
        if radius <= 0.0 or height < 2.0 * radius:
            raise SceneError("Capsule height must be at least twice its positive radius")
        if type(segments) is not int or not 3 <= segments <= 2048:
            raise SceneError("Capsule segments must be an integer between 3 and 2048")
        if type(hemisphere_rings) is not int or not 2 <= hemisphere_rings <= 1024:
            raise SceneError("Capsule hemisphere rings must be an integer between 2 and 1024")
        if segments * hemisphere_rings * 2 > 250_000:
            raise SceneError("Requested capsule resolution would exceed the safe primitive allocation limit")

        straight = height - 2.0 * radius
        bottom_center = -straight / 2.0
        top_center = straight / 2.0
        profile: list[tuple[float, float]] = []
        for ring in range(1, hemisphere_rings + 1):
            theta = -math.pi / 2.0 + (math.pi / 2.0) * ring / hemisphere_rings
            profile.append((bottom_center + radius * math.sin(theta), radius * math.cos(theta)))
        if straight > 1e-12:
            profile.append((top_center, radius))
        for ring in range(1, hemisphere_rings):
            theta = (math.pi / 2.0) * ring / hemisphere_rings
            profile.append((top_center + radius * math.sin(theta), radius * math.cos(theta)))

        vertices: list[Vec3] = [(0.0, 0.0, -height / 2.0)]
        for z, ring_radius in profile:
            vertices.extend(
                (ring_radius * math.cos(2.0 * math.pi * index / segments),
                 ring_radius * math.sin(2.0 * math.pi * index / segments), z)
                for index in range(segments)
            )
        top_pole = len(vertices)
        vertices.append((0.0, 0.0, height / 2.0))

        faces: list[tuple[int, ...]] = []
        first_ring = 1
        for index in range(segments):
            following = (index + 1) % segments
            faces.append((0, first_ring + following, first_ring + index))
        for ring_index in range(len(profile) - 1):
            lower_start = 1 + ring_index * segments
            upper_start = lower_start + segments
            for index in range(segments):
                following = (index + 1) % segments
                faces.append((lower_start + index, lower_start + following, upper_start + following, upper_start + index))
        last_start = 1 + (len(profile) - 1) * segments
        for index in range(segments):
            following = (index + 1) % segments
            faces.append((last_start + index, last_start + following, top_pole))
        return self._add_object(name, MeshData(vertices, faces), _shape_settings(
            "capsule", radius=radius, height=height, segments=segments, hemisphere_rings=hemisphere_rings))

    def add_sphere(
        self, name: str, radius: float, *, segments: int = 32, rings: int = 16, hemisphere: float = 0.0
    ) -> SceneObject:
        radius = _number(radius, "Sphere radius")
        if radius <= 0.0:
            raise SceneError("Sphere radius must be greater than zero")
        if type(segments) is not int or not 3 <= segments <= 4096:
            raise SceneError("Sphere segments must be an integer between 3 and 4096")
        if type(rings) is not int or not 2 <= rings <= 2048:
            raise SceneError("Sphere rings must be an integer between 2 and 2048")
        if segments * rings > 100_000:
            raise SceneError("Requested sphere resolution would exceed the safe primitive allocation limit")

        # A part of the height can be cut off the bottom, which then is one flat polygon.
        hemisphere = _number(hemisphere, "Hemisphere")
        if not 0.0 <= hemisphere <= 95.0:
            raise SceneError("Hemisphere must be from 0 to 95 percent")
        lowest = math.asin(hemisphere / 50.0 - 1.0) if hemisphere else -math.pi / 2.0
        vertices: list[Vec3] = [] if hemisphere else [(0.0, 0.0, -radius)]
        ring_indices: list[list[int]] = []
        for ring in range(0 if hemisphere else 1, rings):
            latitude = lowest + (math.pi / 2.0 - lowest) * ring / rings
            row: list[int] = []
            for segment in range(segments):
                longitude = 2.0 * math.pi * segment / segments
                row.append(len(vertices))
                vertices.append((
                    radius * math.cos(latitude) * math.cos(longitude),
                    radius * math.cos(latitude) * math.sin(longitude),
                    radius * math.sin(latitude),
                ))
            ring_indices.append(row)
        top_index = len(vertices)
        vertices.append((0.0, 0.0, radius))

        faces: list[tuple[int, ...]] = []
        first_row = ring_indices[0]
        if hemisphere:
            faces.append(tuple(reversed(first_row)))
        else:
            for segment in range(segments):
                following = (segment + 1) % segments
                faces.append((0, first_row[following], first_row[segment]))
        for ring in range(len(ring_indices) - 1):
            lower, upper = ring_indices[ring], ring_indices[ring + 1]
            for segment in range(segments):
                following = (segment + 1) % segments
                faces.append((lower[segment], lower[following], upper[following], upper[segment]))
        last_row = ring_indices[-1]
        for segment in range(segments):
            following = (segment + 1) % segments
            faces.append((last_row[segment], last_row[following], top_index))
        return self._add_object(name, MeshData(vertices, faces), _shape_settings(
            "sphere", radius=radius, segments=segments, rings=rings, hemisphere=hemisphere))

    def add_shape(self, kind: str, name: str, settings: Mapping[str, Any]) -> SceneObject:
        """Create any starter shape from the settings listed in shapes.py."""
        try:
            s = fitted_settings(kind, settings)
        except ValueError as exc:
            raise SceneError(str(exc)) from exc
        if kind in LINE_SHAPES:
            from .splines import shape_line
            if kind == "text" and not s["font"]:
                from .line_shapes import usual_font
                s["font"] = usual_font()
            vertices, spline = shape_line(kind, s)
            obj = self._add_object(name, MeshData(vertices, []))
            obj.spline, obj.shape = spline, shape_record(kind, s, vertices, [])
            return obj
        if kind in OPENINGS or kind in STAIRS:
            from .doors_windows import add
            return add(self, kind, name, s)
        if kind == "box":
            return self.add_box(name, (s["width"], s["depth"], s["height"]),
                                segments=(s["width_segments"], s["depth_segments"], s["height_segments"]))
        if kind == "plane":
            return self.add_plane(name, s["width"], s["depth"], segments=(s["width_segments"], s["depth_segments"]))
        if kind in ("cylinder", "cone"):
            obj = self.add_cylinder(name, s["radius"], s["height"], segments=s["segments"],
                                    top_radius=s.get("top_radius"), height_segments=s["height_segments"])
            obj.shape = shape_record(kind, s, obj.mesh.vertices, obj.mesh.faces)  # a straight cone stays a cone
            return obj
        if kind in ("tube", "pyramid", "prism", "wedge", "rounded_box", "geosphere"):
            return self._add_object(name, MeshData(*solid_geometry(kind, s)), (kind, s))
        return {"sphere": self.add_sphere, "torus": self.add_torus, "capsule": self.add_capsule}[kind](name, **s)

    def shape_settings(self, object_id: str) -> tuple[str, dict[str, Any]] | None:
        """Return (kind, settings) while the object still is the shape it was made as."""
        obj = self._object(object_id)
        if (obj.shape is None or obj.skin_binding is not None or obj.unresolved_skin is not None
                or obj.cloth_settings is not None or obj.collada_skin_controller is not None
                or fingerprint(obj.mesh.vertices, obj.mesh.faces) != obj.shape["fingerprint"]):
            return None
        return obj.shape["kind"], dict(obj.shape["settings"])

    def set_smoothing(self, object_ids: list[str], mode: str, angle: float = DEFAULT_ANGLE,
                      face_indices: list[int] | None = None) -> int:
        """Smooth by corner angle, make smooth or make sharp. Return how many polygons were set."""
        if mode not in ("auto", "smooth", "sharp"):
            raise SceneError("Smoothing must be auto, smooth or sharp")
        angle = _number(angle, "Smoothing angle")
        if not 0.0 <= angle <= 180.0:
            raise SceneError("Smoothing angle must be from 0 to 180 degrees")
        from .groups import meshes_of
        objects = [self._object(object_id) for object_id in meshes_of(self, dict.fromkeys(object_ids))]
        if not objects or not any(obj.mesh.faces for obj in objects):
            raise SceneError("Select something with polygons to smooth")
        if face_indices is not None and len(objects) != 1:
            raise SceneError("Polygons can be smoothed on one object at a time")
        changed = 0
        for obj in objects:
            mesh = obj.mesh
            if not mesh.faces:
                continue
            count = len(mesh.faces)
            chosen = range(count) if face_indices is None else self._smoothing_faces(mesh, face_indices)
            if mode == "auto":
                masks = auto_groups(mesh.vertices, mesh.faces, angle,
                                    None if face_indices is None else chosen, mesh.face_smoothing)
            else:
                masks = list(mesh.face_smoothing) or [0] * count
                group = 0
                if mode == "smooth":
                    group = 1 if face_indices is None else free_group(mesh, chosen)
                for index in chosen:
                    masks[index] = group
            mesh.face_smoothing = masks
            changed += len(chosen)
        return changed

    @staticmethod
    def _smoothing_faces(mesh: MeshData, face_indices: list[int]) -> list[int]:
        if not isinstance(face_indices, list) or not face_indices:
            raise SceneError("Select one or more polygons first")
        if any(type(index) is not int or not 0 <= index < len(mesh.faces) for index in face_indices):
            raise SceneError("Selected polygon index is outside the mesh")
        return sorted(set(face_indices))

    def toggle_smoothing_group(self, object_id: str, face_indices: list[int], group: int, on: bool) -> int:
        """Put polygons into one of the 32 smoothing groups, or take them out of it."""
        mesh = self._object(object_id).mesh
        chosen = self._smoothing_faces(mesh, face_indices)
        if type(group) is not int or not 1 <= group <= 32:
            raise SceneError("Smoothing group must be from 1 to 32")
        bit = 1 << (group - 1)
        masks = list(mesh.face_smoothing) or [0] * len(mesh.faces)
        for index in chosen:
            masks[index] = masks[index] | bit if on else masks[index] & (ALL_GROUPS ^ bit)
        mesh.face_smoothing = masks
        return len(chosen)

    def set_shape(self, object_id: str, settings: Mapping[str, Any]) -> bool:
        """Rebuild a starter shape; its base and a pivot placed by hand stay where they are.

        Return True if its UV map had to go.
        """
        obj, current = self._object(object_id), self.shape_settings(object_id)
        if current is None:
            raise SceneError("This object was changed by hand, so its starting size cannot be edited. Use Scale.")
        kind, before = current
        made = Scene().add_shape(kind, obj.name, {**before, **settings})
        rise = made.shape["settings"].get("height", 0.0) - before.get("height", 0.0)
        if obj.pivot is not None:
            from .soft_selection import world_points
            obj.pivot = [(*row[:3], row[3] + row[2] * rise / 2.0) for row in obj.pivot]
            made.mesh.vertices = list(map(tuple, world_points(
                [*obj.pivot, (0.0, 0.0, 0.0, 1.0)], made.mesh.vertices).tolist()))
            made.shape["fingerprint"] = fingerprint(made.mesh.vertices, made.mesh.faces)
        elif rise:
            from .viewport_render import _local_matrix
            matrix = _local_matrix(obj)
            obj.position = _vector(tuple(obj.position[row] + matrix[row][2] * rise / 2.0 for row in range(3)),
                                   3, "Resulting object position")  # type: ignore[assignment]
        cleared = False
        if obj.spline is not None:
            obj.spline = {**made.spline, "steps": obj.spline["steps"]}
            if self.component_object_id == object_id and len(made.mesh.vertices) != len(obj.mesh.vertices):
                self.set_component_selection(object_id, self.selection_mode, [])
        if obj.opening is not None and kind in OPENINGS or kind in STAIRS:
            from .doors_windows import refit
            cleared = refit(self, obj, made, kind, before)
            obj.opening = made.opening
            if len(made.mesh.faces) != len(obj.mesh.faces) and self.component_object_id == object_id:
                self.set_component_selection(object_id, self.selection_mode, [])
        elif made.mesh.faces == obj.mesh.faces:  # only sizes changed: textures stay as they are
            made.mesh.uv_maps, made.mesh.active_uv_map = obj.mesh.uv_maps, obj.mesh.active_uv_map
            made.mesh.face_material_ids = obj.mesh.face_material_ids
            made.mesh.face_smoothing = obj.mesh.face_smoothing
        else:
            if obj.mesh.face_smoothing and not any(obj.mesh.face_smoothing):
                made.mesh.face_smoothing = [0] * len(made.mesh.faces)  # made sharp on purpose
            cleared = bool(obj.mesh.uv_maps)
            if self.component_object_id == object_id:
                self.set_component_selection(object_id, self.selection_mode, [])
        obj.mesh, obj.shape = made.mesh, made.shape
        return cleared

    def copy_objects(self, object_ids: list[str], count: int, change: str = "move",
                     value: Vec3 = (0.0, 0.0, 0.0), name: str | None = None) -> list[str]:
        """Copy objects in even steps: each copy is moved, turned or scaled once more than the last.

        "rotate" turns around the object's own axes, "rotate_world" around a world direction
        that is as long as the angle in degrees.
        A copied child stays with the copy of its parent, and a group takes along what is in it.
        """
        from .viewport_render import rotate_object_world, translate_object_world
        from .walls import together
        for object_id in object_ids:
            self._object(object_id)
        asked = dict.fromkeys(object_ids)
        sources = [self.objects[object_id] for object_id in together(self, asked)]
        if not sources:
            raise SceneError("Select something to copy")
        if type(count) is not int or not 1 <= count <= 200:
            raise SceneError("The number of copies must be from 1 to 200")
        if change not in ("move", "rotate", "rotate_world", "scale"):
            raise SceneError("Copies can be moved, rotated or scaled")
        value = _vector(value, 3, "Copy step")
        if count * sum(len(obj.mesh.vertices) for obj in sources) > 2_000_000:
            raise SceneError("That many copies would be too heavy. Make fewer copies.")
        names, made, chosen = {obj.name for obj in self.objects.values()}, [], []
        for step in range(1, count + 1):
            twins: dict[str, str] = {}
            for source in sources:
                twin = self.duplicate_object(source.id, "Copy")
                base = name if name and len(asked) == 1 and source.id in asked else re.sub(r"_\d{1,6}$", "", source.name)
                number = 1
                while f"{base[:500]}_{number:03}" in names:
                    number += 1
                twin.name = f"{base[:500]}_{number:03}"
                names.add(twin.name)
                twins[source.id] = twin.id
                if twin.skin_binding is not None:
                    rig = self._skeleton(twin.skin_binding.skeleton_id)
                    rig.mesh_object_ids = [*rig.bound_object_ids(), twin.id]
            for source_id, twin_id in twins.items():
                twin = self.objects[twin_id]
                if twin.parent_id in twins:
                    twin.parent_id = twins[twin.parent_id]
                elif change == "move":
                    translate_object_world(self, twin_id, tuple(part * step for part in value))
                elif change == "rotate":
                    self.rotate_object(twin_id, tuple(part * step for part in value), local=True)
                elif change == "rotate_world":
                    rotate_object_world(self, twin_id, tuple(part * step for part in value))
                else:
                    self.scale_object(twin_id, tuple(part ** step for part in value))
            made.extend(twins.values())
            chosen.extend(twins[object_id] for object_id in asked)
        self.set_object_selection(chosen, chosen[-1])
        return made

    def _add_object(self, name: str, mesh: MeshData, shape: tuple[str, dict] | None = None) -> SceneObject:
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 512:
            raise SceneError("Object name must contain 1-512 characters")
        mesh.validate()
        obj = SceneObject(str(uuid.uuid4()), name.strip(), mesh)
        if shape is not None:
            mesh.face_smoothing = auto_groups(mesh.vertices, mesh.faces)
            obj.shape = shape_record(*shape, mesh.vertices, mesh.faces)
        self.objects[obj.id] = obj
        self.active_object_id = obj.id
        self.selected_object_ids = [obj.id]
        self.selection_mode = "object"
        self.component_object_id = None
        self.selected_vertex_indices = []
        self.selected_edges = []
        self.selected_face_indices = []
        return obj

    def add_mesh(self, name: str, mesh: MeshData) -> SceneObject:
        """Add validated importer-provided geometry to the scene."""
        if not isinstance(mesh, MeshData):
            raise SceneError("Scene geometry must be MeshData")
        return self._add_object(name, mesh)

    def add_line(self, name: str, points: list[Vec3], radius: float = 0.01,
                 sides: int = 8) -> SceneObject:
        """Create an editable tube mesh following a 3D polyline."""
        if not isinstance(points, list) or len(points) < 2 or len(points) > 4096:
            raise SceneError("A line needs between two and 4,096 control points")
        if type(sides) is not int or not 3 <= sides <= 64:
            raise SceneError("Line profile resolution must be from 3 to 64 sides")
        radius = _number(radius, "Line radius")
        if radius <= 0:
            raise SceneError("Line radius must be greater than zero")
        path = [_vector(point, 3, "Line control point") for point in points]
        if any(math.dist(path[index], path[index + 1]) <= 1e-9 for index in range(len(path) - 1)):
            raise SceneError("Adjacent line control points must be distinct")
        tangents = []
        for index in range(len(path)):
            if index == 0:
                tangent = tuple(path[1][axis] - path[0][axis] for axis in range(3))
            elif index == len(path) - 1:
                tangent = tuple(path[-1][axis] - path[-2][axis] for axis in range(3))
            else:
                tangent = tuple(path[index + 1][axis] - path[index - 1][axis] for axis in range(3))
            length = math.sqrt(sum(value * value for value in tangent))
            if length <= 1e-9:
                raise SceneError("Line has a reversing or degenerate control-point tangent")
            tangents.append(tuple(value / length for value in tangent))
        vertices: list[Vec3] = []
        for point, tangent in zip(path, tangents):
            reference = min(((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
                            key=lambda axis: abs(sum(axis[i] * tangent[i] for i in range(3))))
            normal = (tangent[1] * reference[2] - tangent[2] * reference[1],
                      tangent[2] * reference[0] - tangent[0] * reference[2],
                      tangent[0] * reference[1] - tangent[1] * reference[0])
            length = math.sqrt(sum(value * value for value in normal))
            normal = tuple(value / length for value in normal)
            binormal = (tangent[1] * normal[2] - tangent[2] * normal[1],
                        tangent[2] * normal[0] - tangent[0] * normal[2],
                        tangent[0] * normal[1] - tangent[1] * normal[0])
            for side in range(sides):
                angle = 2.0 * math.pi * side / sides
                vertices.append(tuple(point[axis] + radius * (normal[axis] * math.cos(angle)
                                   + binormal[axis] * math.sin(angle)) for axis in range(3)))
        faces: list[tuple[int, ...]] = []
        for index in range(len(path) - 1):
            for side in range(sides):
                following = (side + 1) % sides
                faces.append((index * sides + side, index * sides + following,
                              (index + 1) * sides + following, (index + 1) * sides + side))
        faces.append(tuple(reversed(tuple(range(sides)))))
        last_ring = (len(path) - 1) * sides
        faces.append(tuple(last_ring + side for side in range(sides)))
        mesh = MeshData(vertices, faces)
        mesh.validate()
        return self.add_mesh(name, mesh)

    def duplicate_object(self, object_id: str, name: str, offset: Vec3 = (0.0, 0.0, 0.0)) -> SceneObject:
        """Create an independent copy of an object and its mesh data."""
        source = self._object(object_id)
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 512:
            raise SceneError("Duplicate object name must contain 1-512 characters")
        delta = _vector(offset, 3, "Duplicate offset")
        duplicate = SceneObject.from_dict(source.to_dict())
        duplicate.id = str(uuid.uuid4())
        duplicate.name = name.strip()
        duplicate.frozen = False
        duplicate.position = _vector(
            tuple(source.position[axis] + delta[axis] for axis in range(3)),
            3,
            "Duplicate position",
        )  # type: ignore[assignment]
        # A duplicate is a separate selectable component. Keep its parent but
        # never copy component protection from the source object.
        self.objects[duplicate.id] = duplicate
        self.active_object_id = duplicate.id
        self.selected_object_ids = [duplicate.id]
        self.selection_mode = "object"
        self.component_object_id = None
        self.selected_vertex_indices = []
        self.selected_edges = []
        self.selected_face_indices = []
        return duplicate

    def delete_object(self, object_id: str) -> None:
        """Delete one object, rejecting hierarchy damage or protected targets."""
        obj = self._object(object_id)
        if object_id in self.protected_components:
            raise SceneError("Protected objects cannot be deleted")
        from .groups import drop_empty, members
        if obj.group:  # a group goes together with everything in it
            inside = members(self, object_id)
            if any(item in self.protected_components for item in inside):
                raise SceneError("Something in this group is protected and cannot be deleted")
            obj.group = "open"
            for item in reversed(inside):
                if item in self.objects:
                    self.delete_object(item)
            drop_empty(self)
            self._select_after_delete()
            return
        from .walls import together
        fittings = together(self, [object_id])[1:]  # the doors, windows and roof of a wall go with it
        if any(item in self.protected_components for item in fittings):
            raise SceneError("A door or window in this wall is protected and cannot be deleted")
        for item in reversed(fittings):
            if item in self.objects:
                self.delete_object(item)
        if object_id not in self.objects:
            return
        children = [obj.name for obj in self.objects.values() if obj.parent_id == object_id]
        if children:
            raise SceneError("Cannot delete an object that still has child objects")
        if obj.skin_binding is not None:
            rig = self._skeleton(obj.skin_binding.skeleton_id)
            if object_id not in rig.bound_object_ids():
                raise SceneError("Skeleton and mesh binding targets disagree")
            rig.mesh_object_ids = [item for item in rig.bound_object_ids() if item != object_id]
            rig.mesh_object_id = rig.mesh_object_ids[0] if rig.mesh_object_ids else None
        del self.objects[object_id]
        self.protected_components.pop(object_id, None)
        self.selected_object_ids = [item for item in self.selected_object_ids if item != object_id]
        if self.active_object_id == object_id:
            if self.selected_object_ids:
                self.active_object_id = self.selected_object_ids[-1]
            else:
                self.active_object_id = next(iter(self.objects), None)
                if self.active_object_id is not None:
                    self.selected_object_ids = [self.active_object_id]
        if self.component_object_id == object_id:
            self.selection_mode = "object"
            self.component_object_id = None
            self.selected_vertex_indices = []
            self.selected_edges = []
            self.selected_face_indices = []
        drop_empty(self)
        self._select_after_delete()

    def delete_objects(self, object_ids) -> int:
        """Delete several objects at once and leave nothing selected. Returns how many are gone, with all that belongs
        to them. As in 3ds Max, an object linked to a deleted one is unlinked and stays where it is."""
        from .walls import together
        chosen = list(dict.fromkeys(object_ids))
        if not chosen:
            raise SceneError("Select the objects to delete first")
        for item in chosen:
            self._object(item)
        whole, before = set(together(self, chosen)), len(self.objects)
        if any(item in self.protected_components for item in whole):
            raise SceneError("Protected objects cannot be deleted")
        for item, obj in self.objects.items():
            if obj.parent_id in whole and item not in whole:
                if item in self.protected_components:
                    raise SceneError(f"{obj.name} is protected and linked to an object you want to delete")
                self.set_parent(item, None, keep_world=True)

        def depth(item):
            level, parent = 0, self.objects[item].parent_id
            while parent is not None:
                level, parent = level + 1, self.objects[parent].parent_id
            return level

        for item in sorted(whole, key=depth, reverse=True):  # what is linked goes before what it is linked to
            if item in self.objects:
                self.delete_object(item)
        self.set_object_selection([], None)
        return before - len(self.objects)

    def _select_after_delete(self) -> None:
        """Never leave a part of a closed group selected on its own."""
        from .groups import selection_target, selection_targets
        if self.selection_mode == "object":
            self.selected_object_ids = selection_targets(self, self.selected_object_ids)
            self.active_object_id = selection_target(self, self.active_object_id)

    def move_object(self, object_id: str, delta: Vec3) -> None:
        obj = self._object(object_id)
        dx, dy, dz = _vector(delta, 3, "Move delta")
        obj.position = _vector(
            (obj.position[0] + dx, obj.position[1] + dy, obj.position[2] + dz),
            3,
            "Resulting object position",
        )  # type: ignore[assignment]

    def rotate_object(self, object_id: str, delta_degrees: Vec3, *, local: bool = False) -> None:
        """Add to the rotation numbers, or with ``local`` turn around the object's own axes."""
        obj = self._object(object_id)
        dx, dy, dz = _vector(delta_degrees, 3, "Rotation delta")
        if local:
            from .viewport_render import turned_degrees
            obj.rotation_degrees = _vector(turned_degrees(obj, (dx, dy, dz)), 3,
                                           "Resulting object rotation")  # type: ignore[assignment]
            return
        obj.rotation_degrees = _vector(
            tuple(current + delta for current, delta in zip(obj.rotation_degrees, (dx, dy, dz))),
            3,
            "Resulting object rotation",
        )  # type: ignore[assignment]

    def scale_object(self, object_id: str, factors: Vec3) -> None:
        obj = self._object(object_id)
        factors = _vector(factors, 3, "Scale factors")
        if any(value == 0.0 for value in factors):
            raise SceneError("Scale factors must be non-zero")
        result = _vector(
            tuple(current * factor for current, factor in zip(obj.scale, factors)),
            3,
            "Resulting object scale",
        )
        if any(value == 0.0 for value in result):
            raise SceneError("Resulting object scale components must be non-zero")
        obj.scale = result  # type: ignore[assignment]

    def move_vertex(self, object_id: str, vertex_index: int, delta: Vec3) -> None:
        obj = self._object(object_id)
        if type(vertex_index) is not int or not 0 <= vertex_index < len(obj.mesh.vertices):
            raise SceneError("Vertex index is outside the mesh")
        self.move_vertices(object_id, [vertex_index], delta)

    def move_vertices(self, object_id: str, vertex_indices: list[int], delta: Vec3) -> None:
        obj = self._object(object_id)
        if not isinstance(vertex_indices, list) or not vertex_indices:
            raise SceneError("Select one or more vertices to move")
        if any(type(index) is not int or not 0 <= index < len(obj.mesh.vertices) for index in vertex_indices):
            raise SceneError("Selected vertex index is outside the mesh")
        if len(set(vertex_indices)) != len(vertex_indices):
            raise SceneError("Vertex move selection contains duplicates")
        if obj.spline is not None:
            from .splines import with_handles
            vertex_indices = with_handles(vertex_indices)
        dx, dy, dz = _vector(delta, 3, "Vertex move")
        candidate = list(obj.mesh.vertices)
        for index in vertex_indices:
            x, y, z = candidate[index]
            candidate[index] = _vector((x + dx, y + dy, z + dz), 3,
                                       "Resulting vertex position")  # type: ignore[assignment]
        obj.mesh.vertices = candidate

    def set_vertex_positions(self, object_id: str, vertex_indices: list[int], positions) -> None:
        """Set rest-space vertex positions while keeping established skin rest data aligned."""
        obj = self._object(object_id)
        if not isinstance(vertex_indices, list) or not vertex_indices:
            raise SceneError("Select one or more vertices to fit")
        if not isinstance(positions, (list, tuple)) or len(positions) != len(vertex_indices):
            raise SceneError("Fitting positions must match the selected vertices")
        if any(type(index) is not int or not 0 <= index < len(obj.mesh.vertices) for index in vertex_indices):
            raise SceneError("Selected fitting vertex is outside the mesh")
        if len(set(vertex_indices)) != len(vertex_indices):
            raise SceneError("Fitting vertex selection contains duplicates")
        candidate = list(obj.mesh.vertices)
        for index, point in zip(vertex_indices, positions):
            candidate[index] = _vector(point, 3, "Fitted rest vertex")
        obj.mesh.vertices = candidate
        if obj.skin_binding is not None:
            obj.skin_binding.rest_vertices = list(candidate)

    def set_component_positions(self, object_id: str, vertex_indices: list[int], positions) -> None:
        """Place edited vertices, for a drag in a view. A posed mesh must be returned to rest first."""
        binding = self._object(object_id).skin_binding
        if binding is not None and list(binding.rest_vertices) != list(self._object(object_id).mesh.vertices):
            raise SceneError("Reset the pose to its rest position before editing this rigged mesh")
        self.set_vertex_positions(object_id, vertex_indices, positions)

    def move_edges(self, object_id: str, edges: list[tuple[int, int]], delta: Vec3) -> None:
        obj = self._object(object_id)
        if not isinstance(edges, list) or not edges:
            raise SceneError("Select one or more edges to move")
        normalized: list[tuple[int, int]] = []
        available = obj.mesh.edges
        for edge in edges:
            if not isinstance(edge, (tuple, list)) or len(edge) != 2:
                raise SceneError("Each selected edge must contain two vertex indices")
            if any(type(index) is not int for index in edge):
                raise SceneError("Selected edge indices must be integers")
            pair = (min(edge), max(edge))
            if pair not in available:
                raise SceneError("Selected edge does not exist in the mesh")
            normalized.append(pair)
        if len(set(normalized)) != len(normalized):
            raise SceneError("Edge move selection contains duplicates")
        vertices = sorted({index for edge in normalized for index in edge})
        self.move_vertices(object_id, vertices, delta)

    def transform_edges(
        self, object_id: str, edges: list[tuple[int, int]],
        scale_factors: Vec3 = (1.0, 1.0, 1.0), rotation_degrees: Vec3 = (0.0, 0.0, 0.0),
    ) -> None:
        obj = self._object(object_id)
        if not isinstance(edges, list) or not edges:
            raise SceneError("Select one or more edges to transform")
        available = obj.mesh.edges
        normalized = []
        for edge in edges:
            if not isinstance(edge, (tuple, list)) or len(edge) != 2:
                raise SceneError("Each selected edge must contain two vertex indices")
            if any(type(index) is not int for index in edge):
                raise SceneError("Selected edge indices must be integers")
            pair = (min(edge), max(edge))
            if pair not in available:
                raise SceneError("Selected edge does not exist in the mesh")
            normalized.append(pair)
        if len(set(normalized)) != len(normalized):
            raise SceneError("Edge transform selection contains duplicates")
        vertices = sorted({index for edge in normalized for index in edge})
        self.transform_vertices(object_id, vertices, scale_factors, rotation_degrees)

    def transform_vertices(
        self, object_id: str, vertex_indices: list[int],
        scale_factors: Vec3 = (1.0, 1.0, 1.0), rotation_degrees: Vec3 = (0.0, 0.0, 0.0),
    ) -> None:
        """Scale then rotate selected local-space vertices around their centroid."""
        obj = self._object(object_id)
        if not isinstance(vertex_indices, list) or not vertex_indices:
            raise SceneError("Select one or more vertices to transform")
        if any(type(index) is not int or not 0 <= index < len(obj.mesh.vertices) for index in vertex_indices):
            raise SceneError("Selected vertex index is outside the mesh")
        if len(set(vertex_indices)) != len(vertex_indices):
            raise SceneError("Vertex transform selection contains duplicates")
        middle_of = vertex_indices
        if obj.spline is not None:
            from .splines import with_handles
            vertex_indices = with_handles(vertex_indices)
        sx, sy, sz = _vector(scale_factors, 3, "Vertex scale")
        rx, ry, rz = (math.radians(value) for value in _vector(rotation_degrees, 3, "Vertex rotation"))
        if any(value == 0.0 for value in (sx, sy, sz)):
            raise SceneError("Vertex scale components must be non-zero")
        center = tuple(
            sum(obj.mesh.vertices[index][axis] for index in middle_of) / len(middle_of)
            for axis in range(3)
        )
        cx, cy, cz = math.cos(rx), math.cos(ry), math.cos(rz)
        snx, sny, snz = math.sin(rx), math.sin(ry), math.sin(rz)
        candidate = list(obj.mesh.vertices)
        for index in vertex_indices:
            x, y, z = (obj.mesh.vertices[index][axis] - center[axis] for axis in range(3))
            x, y, z = x * sx, y * sy, z * sz
            y, z = y * cx - z * snx, y * snx + z * cx
            x, z = x * cy + z * sny, -x * sny + z * cy
            x, y = x * cz - y * snz, x * snz + y * cz
            candidate[index] = _vector((center[0] + x, center[1] + y, center[2] + z), 3,
                                       "Transformed vertex position")  # type: ignore[assignment]

        changed = set(vertex_indices)
        for face_index, face in enumerate(obj.mesh.faces):
            if not changed.intersection(face):
                continue
            points = [candidate[index] for index in face]
            nx = ny = nz = 0.0
            for current, following in zip(points, points[1:] + points[:1]):
                nx += (current[1] - following[1]) * (current[2] + following[2])
                ny += (current[2] - following[2]) * (current[0] + following[0])
                nz += (current[0] - following[0]) * (current[1] + following[1])
            if not math.isfinite(nx + ny + nz) or math.sqrt(nx * nx + ny * ny + nz * nz) <= 1e-12:
                raise SceneError(f"Vertex transform would collapse polygon {face_index}")
        obj.mesh.vertices = candidate

    def weld_vertices(self, object_id: str, distance: float) -> int:
        obj = self._object(object_id)
        old_to_new, welded = obj.mesh.weld_by_distance(distance)
        if welded and self.component_object_id == object_id:
            if self.selection_mode == "vertex":
                self.selected_vertex_indices = sorted({old_to_new[index] for index in self.selected_vertex_indices})
            elif self.selection_mode == "edge":
                remapped = {
                    tuple(sorted((old_to_new[left], old_to_new[right])))
                    for left, right in self.selected_edges if old_to_new[left] != old_to_new[right]
                }
                self.selected_edges = sorted(remapped)
        return welded

    def merge_vertices(self, object_id: str, vertex_indices: list[int]) -> int:
        """Merge selected vertices at their centroid, preserving face-corner UVs."""
        obj = self._object(object_id)
        mesh = obj.mesh
        if not isinstance(vertex_indices, list) or len(vertex_indices) < 2:
            raise SceneError("Select at least two vertices to merge")
        if any(type(index) is not int or not 0 <= index < len(mesh.vertices) for index in vertex_indices):
            raise SceneError("Selected vertex index is outside the mesh")
        if len(set(vertex_indices)) != len(vertex_indices):
            raise SceneError("Vertex merge selection contains duplicates")

        survivor = min(vertex_indices)
        center = tuple(
            sum(mesh.vertices[index][axis] for index in vertex_indices) / len(vertex_indices)
            for axis in range(3)
        )
        old_to_target = list(range(len(mesh.vertices)))
        for index in vertex_indices:
            old_to_target[index] = survivor
        unique_targets = sorted(set(old_to_target))
        target_to_new = {target: index for index, target in enumerate(unique_targets)}
        vertices = [center if target == survivor else mesh.vertices[target] for target in unique_targets]
        faces: list[tuple[int, ...]] = []
        uv_maps: dict[str, list[list[Vec2]]] = {name: [] for name in mesh.uv_maps}

        for face_index, face in enumerate(mesh.faces):
            target_loop = [old_to_target[index] for index in face]
            kept_positions: list[int] = []
            for position, target in enumerate(target_loop):
                if not kept_positions or target != target_loop[kept_positions[-1]]:
                    kept_positions.append(position)
            if len(kept_positions) > 1 and target_loop[kept_positions[0]] == target_loop[kept_positions[-1]]:
                kept_positions.pop()
            compact_face = tuple(target_to_new[target_loop[position]] for position in kept_positions)
            if len(compact_face) < 3:
                raise SceneError(f"Merge would collapse polygon {face_index}")
            if len(set(compact_face)) != len(compact_face):
                raise SceneError(f"Merge would make polygon {face_index} repeat a vertex")
            points = [vertices[index] for index in compact_face]
            nx = ny = nz = 0.0
            for current, following in zip(points, points[1:] + points[:1]):
                nx += (current[1] - following[1]) * (current[2] + following[2])
                ny += (current[2] - following[2]) * (current[0] + following[0])
                nz += (current[0] - following[0]) * (current[1] + following[1])
            if not math.isfinite(nx + ny + nz) or math.sqrt(nx * nx + ny * ny + nz * nz) <= 1e-12:
                raise SceneError(f"Merge would collapse polygon {face_index}")
            faces.append(compact_face)
            for name, uv_faces in mesh.uv_maps.items():
                uv_maps[name].append([uv_faces[face_index][position] for position in kept_positions])

        candidate = MeshData(vertices, faces, uv_maps, mesh.active_uv_map)
        candidate.validate()
        mesh._inherit_face_data(candidate)
        obj.mesh = candidate
        survivor_index = target_to_new[survivor]
        if self.component_object_id == object_id:
            self.set_component_selection(object_id, "vertex", [survivor_index])
        return survivor_index

    def extrude_face(self, object_id: str, face_index: int, distance: float) -> tuple[int, ...]:
        return self._object(object_id).mesh.extrude_face(face_index, distance)

    def extrude_faces(self, object_id: str, face_indices: list[int], distance: float) -> tuple[tuple[int, ...], tuple[int, ...]]:
        return self._object(object_id).mesh.extrude_faces(face_indices, distance)

    def inset_face(self, object_id: str, face_index: int, amount: float) -> tuple[tuple[int, ...], int]:
        return self._object(object_id).mesh.inset_face(face_index, amount)

    def bevel_faces(self, object_id: str, face_indices: list[int], height: float, outline: float = 0.0,
                    separate: bool = False) -> tuple[tuple[int, ...], tuple[int, ...]]:
        """Extrude, inset or bevel polygons; see ``mesh_ops.bevel_faces``."""
        return self._object(object_id).mesh.bevel_faces(face_indices, height, outline, separate)

    def triangulate_faces(self, object_id: str, face_indices: list[int]) -> dict[int, tuple[int, ...]]:
        result = self._object(object_id).mesh.triangulate_faces(face_indices)
        triangulated = sorted({index for indices in result.values() for index in indices})
        self.set_component_selection(object_id, "face", triangulated)
        return result

    def solidify_mesh(self, object_id: str, thickness: float) -> None:
        self._object(object_id).mesh.solidify(thickness)
        if self.component_object_id == object_id:
            self.set_object_selection(list(self.selected_object_ids), self.active_object_id)

    def bevel_mesh(self, object_id: str, width: float, segments: int = 1) -> None:
        self._object(object_id).mesh.bevel_all_edges(width, segments)
        if self.component_object_id == object_id:
            self.set_object_selection(list(self.selected_object_ids), self.active_object_id)

    def bevel_selected_mesh_edges(
        self, object_id: str, edges: list[tuple[int, int]], width: float, segments: int = 1, depth: float = 0.5,
    ) -> tuple[tuple[int, int], ...]:
        obj = self._object(object_id)
        result = obj.mesh.bevel_selected_edges(edges, width, segments, depth)
        if self.component_object_id == object_id:
            self.set_component_selection(object_id, "edge", list(result))
        return result

    def delete_faces(self, object_id: str, face_indices: list[int]) -> tuple[int, int]:
        """Remove selected polygons and orphaned vertices without losing UV corner data."""
        obj = self._object(object_id)
        if not isinstance(face_indices, list) or not face_indices:
            raise SceneError("Select one or more polygons to delete")
        if any(type(index) is not int or not 0 <= index < len(obj.mesh.faces) for index in face_indices):
            raise SceneError("Selected polygon index is outside the mesh")
        if len(set(face_indices)) != len(face_indices):
            raise SceneError("Polygon deletion selection contains duplicates")

        removed_faces = set(face_indices)
        retained_indices = [index for index in range(len(obj.mesh.faces)) if index not in removed_faces]
        retained_faces = [obj.mesh.faces[index] for index in retained_indices]
        used_vertices = sorted({vertex for face in retained_faces for vertex in face})
        vertex_remap = {old_index: new_index for new_index, old_index in enumerate(used_vertices)}
        candidate = MeshData(
            [obj.mesh.vertices[index] for index in used_vertices],
            [tuple(vertex_remap[index] for index in face) for face in retained_faces],
            {name: [list(uv_faces[index]) for index in retained_indices]
             for name, uv_faces in obj.mesh.uv_maps.items()},
            obj.mesh.active_uv_map,
        )
        if obj.mesh.face_material_ids:
            candidate.face_material_ids = [
                obj.mesh.face_material_ids[index] for index in retained_indices
            ]
        if obj.mesh.face_smoothing:
            candidate.face_smoothing = [obj.mesh.face_smoothing[index] for index in retained_indices]
        candidate.validate()

        old_edges = obj.mesh.edges
        obj.mesh = candidate
        if self.component_object_id == object_id:
            if self.selection_mode == "face":
                self.selected_face_indices = [
                    new_index for new_index, old_index in enumerate(retained_indices)
                    if old_index in self.selected_face_indices
                ]
            elif self.selection_mode == "vertex":
                self.selected_vertex_indices = sorted({
                    vertex_remap[index] for index in self.selected_vertex_indices if index in vertex_remap
                })
            elif self.selection_mode == "edge":
                remapped_edges = {
                    tuple(sorted((vertex_remap[left], vertex_remap[right])))
                    for left, right in self.selected_edges
                    if left in vertex_remap and right in vertex_remap
                }
                self.selected_edges = sorted(remapped_edges & candidate.edges)
        return len(removed_faces), len(old_edges - candidate.edges)

    def delete_vertices(self, object_id: str, vertex_indices: list[int]) -> tuple[int, int]:
        """Delete vertices and all incident polygons in an atomic topology update."""
        obj = self._object(object_id)
        if not isinstance(vertex_indices, list) or not vertex_indices:
            raise SceneError("Select one or more vertices to delete")
        if any(type(index) is not int or not 0 <= index < len(obj.mesh.vertices) for index in vertex_indices):
            raise SceneError("Selected vertex index is outside the mesh")
        if len(set(vertex_indices)) != len(vertex_indices):
            raise SceneError("Vertex deletion selection contains duplicates")
        removed_vertices = set(vertex_indices)
        removed_faces = {index for index, face in enumerate(obj.mesh.faces)
                         if removed_vertices.intersection(face)}
        retained_faces = [index for index in range(len(obj.mesh.faces)) if index not in removed_faces]
        retained_vertices = [index for index in range(len(obj.mesh.vertices)) if index not in removed_vertices]
        vertex_remap = {old_index: new_index for new_index, old_index in enumerate(retained_vertices)}
        candidate = MeshData(
            [obj.mesh.vertices[index] for index in retained_vertices],
            [tuple(vertex_remap[index] for index in obj.mesh.faces[face_index])
             for face_index in retained_faces],
            {name: [list(uv_faces[index]) for index in retained_faces]
             for name, uv_faces in obj.mesh.uv_maps.items()},
            obj.mesh.active_uv_map,
        )
        if obj.mesh.face_material_ids:
            candidate.face_material_ids = [
                obj.mesh.face_material_ids[index] for index in retained_faces
            ]
        if obj.mesh.face_smoothing:
            candidate.face_smoothing = [obj.mesh.face_smoothing[index] for index in retained_faces]
        candidate.validate()
        obj.mesh = candidate
        if self.component_object_id == object_id:
            face_remap = {old: new for new, old in enumerate(retained_faces)}
            if self.selection_mode == "vertex":
                self.selected_vertex_indices = sorted({
                    vertex_remap[index] for index in self.selected_vertex_indices if index in vertex_remap
                })
            elif self.selection_mode == "edge":
                self.selected_edges = sorted({
                    tuple(sorted((vertex_remap[left], vertex_remap[right])))
                    for left, right in self.selected_edges
                    if left in vertex_remap and right in vertex_remap
                    and tuple(sorted((vertex_remap[left], vertex_remap[right]))) in candidate.edges
                })
            elif self.selection_mode == "face":
                self.selected_face_indices = sorted({
                    face_remap[index] for index in self.selected_face_indices if index in face_remap
                })
        return len(removed_vertices), len(removed_faces)

    def flip_face_winding(self, object_id: str, face_indices: list[int]) -> int:
        """Reverse polygon normals and retain UV coordinates at their matching corners."""
        obj = self._object(object_id)
        if not isinstance(face_indices, list) or not face_indices:
            raise SceneError("Select one or more polygons to flip")
        if any(type(index) is not int or not 0 <= index < len(obj.mesh.faces) for index in face_indices):
            raise SceneError("Selected polygon index is outside the mesh")
        if len(set(face_indices)) != len(face_indices):
            raise SceneError("Polygon selection contains duplicates")

        selected = set(face_indices)
        candidate = MeshData(
            list(obj.mesh.vertices),
            [tuple(reversed(face)) if index in selected else face
             for index, face in enumerate(obj.mesh.faces)],
            {name: [list(reversed(uv_face)) if index in selected else list(uv_face)
                    for index, uv_face in enumerate(uv_faces)]
             for name, uv_faces in obj.mesh.uv_maps.items()},
            obj.mesh.active_uv_map,
        )
        candidate.validate()
        obj.mesh._inherit_face_data(candidate)
        obj.mesh = candidate
        return len(selected)

    def fill_boundary(self, object_id: str, edges: list[tuple[int, int]]) -> int:
        face_index = self._object(object_id).mesh.fill_boundary(edges)
        self.set_component_selection(object_id, "face", [face_index])
        return face_index

    def bridge_boundaries(self, object_id: str, edges: list[tuple[int, int]]) -> tuple[int, ...]:
        face_indices = self._object(object_id).mesh.bridge_boundaries(edges)
        # The bridge changes topology, so replace the edge selection with the new faces.
        self.set_component_selection(object_id, "face", list(face_indices))
        return face_indices

    def extrude_boundary_edges(
        self, object_id: str, edges: list[tuple[int, int]], delta: Vec3,
    ) -> tuple[tuple[int, ...], tuple[tuple[int, int], ...]]:
        face_indices, top_edges = self._object(object_id).mesh.extrude_boundary_edges(edges, delta)
        self.set_component_selection(object_id, "edge", list(top_edges))
        return face_indices, top_edges

    def subdivide_edges(
        self, object_id: str, edges: list[tuple[int, int]], segments: int,
    ) -> tuple[tuple[int, ...], tuple[tuple[int, int], ...]]:
        vertex_indices, split_edges = self._object(object_id).mesh.subdivide_edges(edges, segments)
        self.set_component_selection(object_id, "edge", list(split_edges))
        return vertex_indices, split_edges

    def knife_cut_face(self, object_id: str, face_index: int, first_edge_index: int,
                       first_factor: float, second_edge_index: int, second_factor: float
                       ) -> list[tuple[int, int]]:
        edges = self._object(object_id).mesh.knife_cut_face(
            face_index, first_edge_index, first_factor, second_edge_index, second_factor,
        )
        self.set_component_selection(object_id, "edge", edges)
        return edges

    def loop_cut(self, object_id: str, seed_edges: list[tuple[int, int]],
                 factor: float = 0.5) -> list[tuple[int, int]]:
        edges = self._object(object_id).mesh.loop_cut(seed_edges, factor)
        self.set_component_selection(object_id, "edge", edges)
        return edges

    def create_planar_uv_map(
        self, object_id: str, map_name: str, axis: str = "Z", projection: str = "planar",
    ) -> None:
        obj = self._object(object_id)
        if not isinstance(map_name, str) or not map_name.strip() or len(map_name.strip()) > 256:
            raise SceneError("UV map name must contain 1-256 characters")
        axis = axis.upper() if isinstance(axis, str) else ""
        if axis not in {"X", "Y", "Z"}:
            raise SceneError("Planar UV projection axis must be X, Y, or Z")
        projection = projection.casefold() if isinstance(projection, str) else ""
        if projection not in {"planar", "box", "cylindrical", "spherical"}:
            raise SceneError("UV projection must be Planar, Box, Cylindrical, or Spherical")
        name = map_name.strip()
        if name in obj.mesh.uv_maps:
            raise SceneError(f"UV map already exists: {name}")
        indices = [index for face in obj.mesh.faces for index in face]
        if not indices:
            raise SceneError("Cannot project UVs for a mesh with no faces")
        vertices = obj.mesh.vertices
        minima = [min(vertices[index][coord] for index in indices) for coord in range(3)]
        maxima = [max(vertices[index][coord] for index in indices) for coord in range(3)]
        ranges = [high - low for low, high in zip(minima, maxima)]
        coordinate_axes = {"X": (1, 2), "Y": (0, 2), "Z": (0, 1)}[axis]

        def normalized(point, axes):
            return tuple((point[coord] - minima[coord]) / ranges[coord]
                         if ranges[coord] > 1e-12 else 0.5 for coord in axes)

        def face_projection(face):
            if projection == "planar":
                return [normalized(vertices[index], coordinate_axes) for index in face]
            if projection == "box":
                if len(face) < 3:
                    normal = (0.0, 0.0, 1.0)
                else:
                    first, second, third = (vertices[face[i]] for i in range(3))
                    a = tuple(second[i] - first[i] for i in range(3))
                    b = tuple(third[i] - first[i] for i in range(3))
                    normal = (a[1] * b[2] - a[2] * b[1],
                              a[2] * b[0] - a[0] * b[2],
                              a[0] * b[1] - a[1] * b[0])
                dominant = max(range(3), key=lambda coord: abs(normal[coord]))
                axes = {0: (1, 2), 1: (0, 2), 2: (0, 1)}[dominant]
                made = [normalized(vertices[index], axes) for index in face]
                # Seen from the outside, left runs to right on every side, so no picture is mirrored.
                if (normal[dominant] > 0.0) == (dominant == 1):
                    made = [(1.0 - u, v) for u, v in made]
                return made
            center = tuple((minima[i] + maxima[i]) * 0.5 for i in range(3))
            radius = max((math.dist(vertices[index], center) for index in indices), default=0.0)
            if radius <= 1e-12:
                raise SceneError("Radial UV projection requires non-zero mesh radius")
            uvs = []
            for index in face:
                x, y, z = (vertices[index][i] - center[i] for i in range(3))
                u = (math.atan2(y, x) / (2.0 * math.pi)) + 0.5
                if projection == "cylindrical":
                    v = (vertices[index][2] - minima[2]) / ranges[2] if ranges[2] > 1e-12 else 0.5
                else:
                    v = 0.5 + math.asin(max(-1.0, min(1.0, z / radius))) / math.pi
                uvs.append([u, v])
            if max(uv[0] for uv in uvs) - min(uv[0] for uv in uvs) > 0.5:
                for uv in uvs:
                    if uv[0] < 0.5:
                        uv[0] += 1.0
            return uvs

        uv_faces = [face_projection(face) for face in obj.mesh.faces]
        if projection == "planar" and any(ranges[coord] <= 1e-12 for coord in coordinate_axes):
            raise SceneError("Planar UV projection requires non-zero mesh extent on both projected axes")
        candidate_maps = {key: [list(face) for face in value] for key, value in obj.mesh.uv_maps.items()}
        candidate_maps[name] = uv_faces
        candidate = MeshData(list(vertices), list(obj.mesh.faces), candidate_maps, name,
                             list(obj.mesh.face_material_ids), list(obj.mesh.face_smoothing))
        candidate.validate()
        obj.mesh = candidate
        obj.mesh.active_uv_map = name

    def set_parent(self, object_id: str, parent_id: str | None, *, keep_world: bool = False) -> bool:
        """Link an object to a parent, or unlink it with ``None``.

        ``keep_world`` leaves the object where it is in the world, as 3ds Max does. Without it
        the object's numbers stay the same and are read relative to the new parent. The result
        is False only when an unlinked object could not keep its exact shape.
        """
        obj = self._object(object_id)
        if parent_id is not None:
            self._object(parent_id)
            if parent_id == object_id:
                raise SceneError("An object cannot be parented to itself")
            ancestor = parent_id
            while ancestor is not None:
                if ancestor == object_id:
                    raise SceneError("Parenting would create a hierarchy cycle")
                ancestor = self.objects[ancestor].parent_id
        exact = True
        if keep_world and parent_id != obj.parent_id:
            from .viewport_render import relative_transform
            position, rotation, scale, exact = relative_transform(self, object_id, parent_id)
            if not exact and parent_id is not None:
                raise SceneError(
                    f"{obj.name} would be bent out of shape by {self.objects[parent_id].name}, which is "
                    "scaled unevenly and turned differently. Give the parent the same scale in "
                    "X, Y and Z, then link them")
            obj.position, obj.rotation_degrees, obj.scale = position, rotation, scale
        obj.parent_id = parent_id
        return exact

    def set_active_uv_map(self, object_id: str, map_name: str) -> None:
        """Select an existing UV map as the mesh's active mapping channel."""
        obj = self._object(object_id)
        if not isinstance(map_name, str) or map_name not in obj.mesh.uv_maps:
            raise SceneError(f"Unknown UV map: {map_name}")
        obj.mesh.active_uv_map = map_name

    def set_active(self, object_id: str | None) -> None:
        self.set_object_selection([object_id] if object_id is not None else [], object_id)

    def set_object_selection(self, object_ids: list[str], active_object_id: str | None = None) -> None:
        if not isinstance(object_ids, list) or any(not isinstance(item, str) for item in object_ids):
            raise SceneError("Object selection must be a list of object IDs")
        if len(set(object_ids)) != len(object_ids):
            raise SceneError("Object selection contains duplicate IDs")
        for object_id in object_ids:
            self._object(object_id)
        if active_object_id is not None and active_object_id not in object_ids:
            raise SceneError("Active object must be included in the selection")
        frozen = frozen_object_ids(self)
        if frozen:  # they stay out of every selection
            object_ids = [item for item in object_ids if item not in frozen]
            if active_object_id in frozen:
                active_object_id = object_ids[-1] if object_ids else None
        self.selected_object_ids = list(object_ids)
        self.active_object_id = active_object_id
        self.selection_mode = "object"
        self.component_object_id = None
        self.selected_vertex_indices = []
        self.selected_edges = []
        self.selected_face_indices = []

    def set_component_selection(
        self, object_id: str, mode: str, indices: list[int] | list[tuple[int, int]]
    ) -> None:
        obj = self._object(object_id)
        if not isinstance(mode, str) or mode not in {"vertex", "edge", "face"}:
            raise SceneError("Component selection mode must be vertex, edge, or face")
        if object_id in frozen_object_ids(self):
            raise SceneError(f"{obj.name} is frozen and cannot be edited")
        if obj.group:
            raise SceneError("A group has no points of its own. Open the group and select an object in it")
        if obj.light is not None:
            raise SceneError(f"{obj.name} is a light. It has no points, edges or polygons")
        if obj.spline is not None and mode != "vertex":
            raise SceneError(f"{obj.name} is a line. It has points, but no edges or polygons" if not obj.modifiers else
                             f"{obj.name} is made from a line. Right-click it and choose Convert to Editable Poly first")
        if not isinstance(indices, list):
            raise SceneError("Component indices must be a list")
        vertices: list[int] = []
        edges: list[tuple[int, int]] = []
        faces: list[int] = []
        if mode == "vertex":
            if any(type(index) is not int or not 0 <= index < len(obj.mesh.vertices) for index in indices):
                raise SceneError("Selected vertex index is outside the mesh")
            if len(set(indices)) != len(indices):
                raise SceneError("Vertex selection contains duplicates")
            if obj.spline is not None and any(index % 3 for index in indices):
                raise SceneError("Select the points of a line, not their handles")
            vertices = list(indices)
        elif mode == "face":
            if any(type(index) is not int or not 0 <= index < len(obj.mesh.faces) for index in indices):
                raise SceneError("Selected face index is outside the mesh")
            if len(set(indices)) != len(indices):
                raise SceneError("Face selection contains duplicates")
            faces = list(indices)
        else:
            available = obj.mesh.edges
            for edge in indices:
                if not isinstance(edge, (tuple, list)) or len(edge) != 2:
                    raise SceneError("Selected edge must contain two vertex indices")
                if any(type(index) is not int for index in edge):
                    raise SceneError("Selected edge indices must be integers")
                normalized = (min(edge), max(edge))
                if normalized not in available:
                    raise SceneError("Selected edge does not exist in the mesh")
                edges.append(normalized)
            if len(set(edges)) != len(edges):
                raise SceneError("Edge selection contains duplicates")
        selected_objects = list(self.selected_object_ids)
        if object_id not in selected_objects:
            selected_objects.append(object_id)
        self.selected_object_ids = selected_objects
        self.active_object_id = object_id
        self.selection_mode = mode
        self.component_object_id = object_id
        self.selected_vertex_indices = vertices
        self.selected_edges = edges
        self.selected_face_indices = faces

    def save_selection_set(self, name: str) -> None:
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 128:
            raise SceneError("Selection set name must contain 1-128 characters")
        name = name.strip()
        if self.selection_mode == "object":
            if not self.selected_object_ids:
                raise SceneError("Select one or more objects before saving an object selection set")
            record = {
                "mode": "object",
                "object_ids": list(self.selected_object_ids),
                "active_object_id": self.active_object_id,
            }
        else:
            object_id = self.component_object_id
            if object_id is None:
                raise SceneError("Select mesh components before saving a component selection set")
            indices = {
                "vertex": list(self.selected_vertex_indices),
                "edge": [list(edge) for edge in self.selected_edges],
                "face": list(self.selected_face_indices),
            }[self.selection_mode]
            if not indices:
                raise SceneError("Select one or more mesh components before saving a selection set")
            record = {
                "mode": self.selection_mode,
                "object_id": object_id,
                "topology_hash": _topology_fingerprint(self.objects[object_id].mesh),
                "indices": indices,
            }
        self.selection_sets[name] = record

    def apply_selection_set(self, name: str) -> None:
        record = self.selection_sets.get(name)
        if record is None:
            raise SceneError(f"Unknown selection set: {name}")
        mode = record["mode"]
        if mode == "object":
            object_ids = record["object_ids"]
            missing = [object_id for object_id in object_ids if object_id not in self.objects]
            if missing:
                raise SceneError("Selection set references objects that are no longer in the scene")
            self.set_object_selection(object_ids, record["active_object_id"])
            return
        object_id = record["object_id"]
        obj = self.objects.get(object_id)
        if obj is None:
            raise SceneError("Selection set object is no longer in the scene")
        if _topology_fingerprint(obj.mesh) != record["topology_hash"]:
            raise SceneError("Mesh topology changed since this component selection set was saved")
        self.set_component_selection(object_id, mode, record["indices"])

    def delete_selection_set(self, name: str) -> None:
        if name not in self.selection_sets:
            raise SceneError(f"Unknown selection set: {name}")
        del self.selection_sets[name]

    def invert_selection(self) -> None:
        if self.selection_mode == "object":
            selected = set(self.selected_object_ids)
            object_ids = [object_id for object_id in self.selectable_objects() if object_id not in selected]
            self.set_object_selection(object_ids, object_ids[0] if object_ids else None)
            return
        selected = {"vertex": self.selected_vertex_indices, "edge": self.selected_edges,
                    "face": self.selected_face_indices}[self.selection_mode]
        self.set_component_selection(self.component_object_id, self.selection_mode,
                                     sorted(self._all_parts() - set(selected)))

    def selectable_objects(self) -> list[str]:
        """Everything a click could select: in sight, not frozen, and a closed group as one thing."""
        from .groups import selection_targets
        from .viewport_render import hidden_object_ids
        out = hidden_object_ids(self) | frozen_object_ids(self)
        return [item for item in selection_targets(self, [item for item in self.objects if item not in out])
                if item not in out and self.objects[item].group != "open"]

    def _all_parts(self) -> set:
        obj = self.objects.get(self.component_object_id)
        if obj is None:
            raise SceneError("Select a mesh object before selecting its points, edges or polygons")
        if self.selection_mode == "vertex":
            return set(range(0, len(obj.mesh.vertices), 3 if obj.spline is not None else 1))
        return obj.mesh.edges if self.selection_mode == "edge" else set(range(len(obj.mesh.faces)))

    def select_all(self) -> None:
        """Every object, or every point, edge or polygon of the object being edited."""
        if self.selection_mode == "object":
            chosen = self.selectable_objects()
            active = self.active_object_id if self.active_object_id in chosen else chosen[-1] if chosen else None
            self.set_object_selection(chosen, active)
        else:
            self.set_component_selection(self.component_object_id, self.selection_mode, sorted(self._all_parts()))

    def select_none(self) -> None:
        if self.selection_mode == "object":
            self.set_object_selection([])
        else:
            self.set_component_selection(self.component_object_id, self.selection_mode, [])

    def select_connected_element(self, object_id: str, seed_face_indices: list[int]) -> list[int]:
        """Select polygons connected to the seed polygons through shared edges."""
        mesh = self._object(object_id).mesh
        if not isinstance(seed_face_indices, list) or not seed_face_indices:
            raise SceneError("Select at least one polygon to find its connected element")
        if any(type(index) is not int or not 0 <= index < len(mesh.faces) for index in seed_face_indices):
            raise SceneError("Element seed polygon index is outside the mesh")
        if len(set(seed_face_indices)) != len(seed_face_indices):
            raise SceneError("Element seed selection contains duplicates")
        edge_faces: dict[tuple[int, int], list[int]] = defaultdict(list)
        for face_index, face in enumerate(mesh.faces):
            for start, end in zip(face, face[1:] + face[:1]):
                edge_faces[(min(start, end), max(start, end))].append(face_index)
        adjacency: dict[int, set[int]] = defaultdict(set)
        for faces in edge_faces.values():
            for face_index in faces:
                adjacency[face_index].update(other for other in faces if other != face_index)
        connected = set(seed_face_indices)
        pending = list(seed_face_indices)
        while pending:
            for neighbor in adjacency[pending.pop()] - connected:
                connected.add(neighbor)
                pending.append(neighbor)
        result = sorted(connected)
        self.set_component_selection(object_id, "face", result)
        return result

    def select_edge_loop(self, object_id: str, seed_edges: list[tuple[int, int]]) -> list[tuple[int, int]]:
        """Select the edges that follow each other end to end."""
        from .poly_tools import edge_loop
        result = edge_loop(self._object(object_id).mesh, seed_edges)
        self.set_component_selection(object_id, "edge", result)
        return result

    def select_edge_ring(self, object_id: str, seed_edges: list[tuple[int, int]]) -> list[tuple[int, int]]:
        """Select the edges that lie side by side."""
        from .poly_tools import edge_ring
        result = edge_ring(self._object(object_id).mesh, seed_edges)
        self.set_component_selection(object_id, "edge", result)
        return result

    def select_face_row(self, object_id: str, seed_faces: list[int], how: str) -> list[int]:
        """Loop or Ring for polygons."""
        from .poly_tools import face_rows
        from .viewport_render import object_world_matrix
        result = face_rows(self._object(object_id).mesh, seed_faces, how, object_world_matrix(self, object_id))
        self.set_component_selection(object_id, "face", result)
        return result

    def resize_selection(self, larger: bool) -> int:
        """Grow or Shrink. Returns how many parts are selected now."""
        from .poly_tools import grown, shrunk
        obj = self.objects.get(self.component_object_id)
        selected = {"vertex": self.selected_vertex_indices, "edge": self.selected_edges,
                    "face": self.selected_face_indices}.get(self.selection_mode)
        if obj is None or not selected:
            raise SceneError("Select some points, edges or polygons first")
        if obj.spline is not None:
            raise SceneError("Grow and Shrink work on models, not on lines")
        result = (grown if larger else shrunk)(obj.mesh, self.selection_mode, selected)
        self.set_component_selection(obj.id, self.selection_mode, result)
        return len(result)

    def select_open_boundary_edges(self, object_id: str) -> list[tuple[int, int]]:
        """Select mesh edges used by exactly one polygon."""
        mesh = self._object(object_id).mesh
        edge_uses: dict[tuple[int, int], int] = defaultdict(int)
        for face in mesh.faces:
            for start, end in zip(face, face[1:] + face[:1]):
                edge_uses[(min(start, end), max(start, end))] += 1
        if any(count > 2 for count in edge_uses.values()):
            raise SceneError("Cannot identify mesh borders while non-manifold edges are present")
        result = sorted(edge for edge, count in edge_uses.items() if count == 1)
        self.set_component_selection(object_id, "edge", result)
        return result

    def _object(self, object_id: str) -> SceneObject:
        try:
            return self.objects[object_id]
        except KeyError as exc:
            raise SceneError(f"Unknown scene object: {object_id}") from exc

    def _material(self, material_id: str) -> Material:
        try:
            return self.materials[material_id]
        except KeyError as exc:
            raise SceneError(f"Unknown material: {material_id}") from exc

    def validate(self) -> None:
        if self.units != "meters":
            raise SceneError("This scene schema currently stores dimensions in meters")
        if not all(isinstance(value, dict) for value in (
            self.objects, self.materials, self.skeletons, self.animation_clips,
            self.protected_components, self.selection_sets
        )):
            raise SceneError("Scene objects, materials, protection, and selection sets must be maps")
        if not isinstance(self.layers, dict) or len(self.layers) > MOST_LAYERS:
            raise SceneError("Scene layers are invalid or too many")
        if self.isolated is not None and (not isinstance(self.isolated, list)
                                          or any(not isinstance(item, str) for item in self.isolated)):
            raise SceneError("Isolated objects must be a list of object IDs")
        if not 0.0 <= _number(self.background_light, "Background light") <= 1.0:
            raise SceneError("Background light must be from 0 to 1")
        for layer_id, layer in self.layers.items():
            if not isinstance(layer, Layer) or layer.id != layer_id:
                raise SceneError("Layer map key does not match its stable ID")
            try:
                layer.checked()
            except LayerError as exc:
                raise SceneError(str(exc)) from exc
        if any(layer is not None and (layer == MAIN or layer not in self.layers)
               for layer in (self.active_layer_id, *(obj.layer for obj in self.objects.values()))):
            raise SceneError("An object or the scene refers to a layer that does not exist")
        if not isinstance(self.reference_pictures, dict) or len(self.reference_pictures) > MOST_PICTURES:
            raise SceneError("Scene reference pictures are invalid or too many")
        for picture_id, picture in self.reference_pictures.items():
            if not isinstance(picture, ReferencePicture) or picture.id != picture_id:
                raise SceneError("Reference picture map key does not match its stable ID")
            try:
                picture.checked()
            except PictureError as exc:
                raise SceneError(str(exc)) from exc
        if self.active_animation_clip_id is not None and self.active_animation_clip_id not in self.animation_clips:
            raise SceneError("Active animation clip does not exist")
        if isinstance(self.animation_frame, bool) or not isinstance(self.animation_frame, (int, float)) or not math.isfinite(self.animation_frame):
            raise SceneError("Animation frame must be finite")
        for clip_id, clip in self.animation_clips.items():
            if clip_id != clip.id:
                raise SceneError("Animation clip map key does not match its stable ID")
            try:
                clip.validate()
                for curve in clip.curves:
                    rig = self.skeletons.get(curve.skeleton_id)
                    if rig is None or all(bone.id != curve.bone_id for bone in rig.bones):
                        raise SceneError("Animation curve references a missing skeleton or bone")
            except AnimationError as exc:
                raise SceneError(str(exc)) from exc
        if self.active_object_id is not None and self.active_object_id not in self.objects:
            raise SceneError("Active object does not exist")
        if (
            not isinstance(self.selected_object_ids, list)
            or any(not isinstance(item, str) for item in self.selected_object_ids)
        ):
            raise SceneError("Selected object IDs must be a list of strings")
        if len(set(self.selected_object_ids)) != len(self.selected_object_ids):
            raise SceneError("Selected object IDs must be a unique list")
        if any(object_id not in self.objects for object_id in self.selected_object_ids):
            raise SceneError("Selection references a missing object")
        if self.active_object_id is not None and self.active_object_id not in self.selected_object_ids:
            raise SceneError("Active object must be selected")
        if not isinstance(self.selection_mode, str) or self.selection_mode not in {"object", "vertex", "edge", "face"}:
            raise SceneError("Unsupported scene selection mode")
        if not isinstance(self.selected_vertex_indices, list) or not isinstance(self.selected_edges, list) or not isinstance(self.selected_face_indices, list):
            raise SceneError("Selected component collections must be lists")
        if self.selection_mode == "object":
            if self.component_object_id is not None or any((self.selected_vertex_indices, self.selected_edges, self.selected_face_indices)):
                raise SceneError("Object selection cannot retain component selections")
        else:
            if (
                not isinstance(self.component_object_id, str)
                or self.component_object_id not in self.objects
                or self.active_object_id != self.component_object_id
            ):
                raise SceneError("Component selection target is missing or inactive")
            if self.component_object_id not in self.selected_object_ids:
                raise SceneError("Component selection target must remain selected")
            component_mesh = self.objects[self.component_object_id].mesh
            if self.selection_mode == "vertex" and (self.selected_edges or self.selected_face_indices):
                raise SceneError("Vertex selection contains other component modes")
            if self.selection_mode == "edge" and (self.selected_vertex_indices or self.selected_face_indices):
                raise SceneError("Edge selection contains other component modes")
            if self.selection_mode == "face" and (self.selected_vertex_indices or self.selected_edges):
                raise SceneError("Face selection contains other component modes")
            if self.selection_mode == "vertex" and any(
                type(index) is not int or not 0 <= index < len(component_mesh.vertices)
                for index in self.selected_vertex_indices
            ):
                raise SceneError("Selected vertex index is outside the mesh")
            if self.objects[self.component_object_id].spline is not None and (
                    self.selection_mode != "vertex" or any(index % 3 for index in self.selected_vertex_indices)):
                raise SceneError("Only the points of a line can be selected")
            if self.selection_mode == "edge" and any(
                not isinstance(edge, tuple)
                or len(edge) != 2
                or any(type(index) is not int for index in edge)
                or edge != (min(edge), max(edge))
                or edge not in component_mesh.edges
                for edge in self.selected_edges
            ):
                raise SceneError("Selected edge does not exist in the mesh")
            if self.selection_mode == "face" and any(
                type(index) is not int or not 0 <= index < len(component_mesh.faces)
                for index in self.selected_face_indices
            ):
                raise SceneError("Selected face index is outside the mesh")
        for object_id, obj in self.objects.items():
            if object_id != obj.id:
                raise SceneError("Scene object map key does not match its stable ID")
            obj.validate()
            if obj.material_id is not None and obj.material_id not in self.materials:
                raise SceneError(f"Object references missing material: {obj.material_id}")
            if any(material_id is not None and material_id not in self.materials
                   for material_id in obj.mesh.face_material_ids):
                raise SceneError(f"Object {obj.name!r} references a missing face material")
            if obj.parent_id is not None and obj.parent_id not in self.objects:
                raise SceneError(f"Object references missing parent: {obj.parent_id}")
            if obj.skin_binding is not None:
                try:
                    rig = self.skeletons[obj.skin_binding.skeleton_id]
                    obj.skin_binding.validate(len(obj.mesh.vertices), {bone.id for bone in rig.bones})
                except KeyError as exc:
                    raise SceneError("Mesh binding references a missing skeleton") from exc
                except RiggingError as exc:
                    raise SceneError(str(exc)) from exc
                if object_id not in rig.bound_object_ids():
                    raise SceneError("Skeleton and mesh binding targets disagree")
                if len(rig.bones):
                    expected = deformed_vertices(rig, obj.skin_binding)
                    if (len(expected) != len(obj.mesh.vertices) or any(
                        not math.isclose(actual[axis], wanted[axis], rel_tol=1e-9, abs_tol=1e-9)
                        for actual, wanted in zip(obj.mesh.vertices, expected) for axis in range(3)
                    )):
                        raise SceneError("Bound mesh geometry does not match its saved pose")
        for material_id, material in self.materials.items():
            if material_id != material.id:
                raise SceneError("Material map key does not match its stable ID")
            material.validate()
        for skeleton_id, rig in self.skeletons.items():
            if skeleton_id != rig.id:
                raise SceneError("Skeleton map key does not match its stable ID")
            try:
                rig.validate()
                from .avatar_shape import validate_shape_values
                validate_shape_values(rig.avatar_shape_values, rig.avatar_shape_sex)
            except RiggingError as exc:
                raise SceneError(str(exc)) from exc
            for object_id in rig.bound_object_ids():
                if object_id not in self.objects:
                    raise SceneError("Skeleton references a missing mesh object")
                binding = self.objects[object_id].skin_binding
                if binding is None or binding.skeleton_id != skeleton_id:
                    raise SceneError("Skeleton mesh has no matching skin binding")
        for component_id, label in self.protected_components.items():
            if component_id not in self.objects and component_id not in self.materials and component_id not in self.skeletons:
                raise SceneError(f"Protected component does not exist: {component_id}")
            if not isinstance(label, str) or not label.strip() or len(label) > 256:
                raise SceneError("Protection labels must contain 1-256 characters")
        for name, record in self.selection_sets.items():
            if not isinstance(name, str) or not name.strip() or len(name) > 128:
                raise SceneError("Selection set names must contain 1-128 characters")
            if not isinstance(record, dict) or record.get("mode") not in {"object", "vertex", "edge", "face"}:
                raise SceneError("Selection set has an unsupported record")
            mode = record["mode"]
            if mode == "object":
                object_ids = record.get("object_ids")
                active_id = record.get("active_object_id")
                if (not isinstance(object_ids, list) or not object_ids
                        or any(not isinstance(item, str) for item in object_ids)
                        or len(set(object_ids)) != len(object_ids)
                        or (active_id is not None and active_id not in object_ids)):
                    raise SceneError("Object selection set contains invalid object IDs")
                continue
            object_id = record.get("object_id")
            topology_hash = record.get("topology_hash")
            indices = record.get("indices")
            if (not isinstance(object_id, str) or not isinstance(topology_hash, str)
                    or len(topology_hash) != 64
                    or any(character not in "0123456789abcdef" for character in topology_hash)
                    or not isinstance(indices, list) or not indices):
                raise SceneError("Component selection set is incomplete")
            if mode in {"vertex", "face"} and any(type(index) is not int or index < 0 for index in indices):
                raise SceneError("Component selection set indices must be nonnegative integers")
            if mode == "edge" and any(
                not isinstance(edge, list) or len(edge) != 2
                or any(type(index) is not int or index < 0 for index in edge)
                or edge[0] >= edge[1]
                for edge in indices
            ):
                raise SceneError("Component selection set edges are invalid")
            canonical = [tuple(edge) for edge in indices] if mode == "edge" else indices
            if len(set(canonical)) != len(canonical):
                raise SceneError("Component selection set contains duplicates")
        for object_id in self.objects:
            seen: set[str] = set()
            current: str | None = object_id
            while current is not None:
                if current in seen:
                    raise SceneError("Scene hierarchy contains a cycle")
                seen.add(current)
                current = self.objects[current].parent_id

    def to_dict(self) -> dict[str, Any]:
        self.validate()
        return {
            "schema_version": 1,
            "units": self.units,
            "active_object_id": self.active_object_id,
            "selection": {
                "object_ids": list(self.selected_object_ids),
                "mode": self.selection_mode,
                "component_object_id": self.component_object_id,
                "vertex_indices": list(self.selected_vertex_indices),
                "edges": [list(edge) for edge in self.selected_edges],
                "face_indices": list(self.selected_face_indices),
            },
            "selection_sets": self.selection_sets,
            "protected_components": dict(sorted(self.protected_components.items())),
            "objects": [self.objects[key].to_dict() for key in sorted(self.objects)],
            "materials": [self.materials[key].to_dict() for key in sorted(self.materials)],
            "skeletons": [self.skeletons[key].to_dict() for key in sorted(self.skeletons)],
            "animation_clips": [self.animation_clips[key].to_dict() for key in sorted(self.animation_clips)],
            "active_animation_clip_id": self.active_animation_clip_id,
            "animation_frame": self.animation_frame,
            **({"layers": [item.to_dict() for item in self.layers.values()]} if self.layers else {}),
            **({"active_layer_id": self.active_layer_id} if self.active_layer_id is not None else {}),
            # Only when there are any, so other projects are saved exactly as before.
            **({"reference_pictures": [item.to_dict() for item in self.reference_pictures.values()]}
               if self.reference_pictures else {}),
            **({"isolated": list(self.isolated)} if self.isolated is not None else {}),
            **({"background_light": self.background_light} if self.background_light != 0.3 else {}),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Scene:
        if not isinstance(data, Mapping) or data.get("schema_version") != 1:
            raise SceneError("Unsupported Nexus scene schema")
        if (not isinstance(data.get("objects", []), list) or not isinstance(data.get("materials", []), list)
                or not isinstance(data.get("skeletons", []), list)
                or not isinstance(data.get("animation_clips", []), list)):
            raise SceneError("Scene objects, materials, skeletons, and animation clips must be lists")
        protected = data.get("protected_components", {})
        if not isinstance(protected, dict):
            raise SceneError("Protected components must be a map")
        selection_sets = data.get("selection_sets", {})
        if not isinstance(selection_sets, dict):
            raise SceneError("Selection sets must be a map")
        selection = data.get("selection", {})
        if not isinstance(selection, Mapping):
            raise SceneError("Scene selection must be an object")
        selected_edges = selection.get("edges", [])
        if not isinstance(selected_edges, list):
            raise SceneError("Selected edges must be a list")
        scene = cls(
            units=data.get("units", "meters"),
            active_object_id=data.get("active_object_id"),
            selected_object_ids=selection.get("object_ids", [data.get("active_object_id")] if data.get("active_object_id") else []),
            selection_mode=selection.get("mode", "object"),
            component_object_id=selection.get("component_object_id"),
            selected_vertex_indices=selection.get("vertex_indices", []),
            selected_edges=[tuple(edge) for edge in selected_edges],
            selected_face_indices=selection.get("face_indices", []),
            selection_sets=selection_sets,
            protected_components=dict(protected),
            active_animation_clip_id=data.get("active_animation_clip_id"),
            animation_frame=data.get("animation_frame", 1.0),
        )
        for item in data.get("materials", []):
            material = Material.from_dict(item)
            if material.id in scene.materials:
                raise SceneError(f"Duplicate material ID: {material.id}")
            scene.materials[material.id] = material
        for item in data.get("objects", []):
            obj = SceneObject.from_dict(item)
            if obj.id in scene.objects:
                raise SceneError(f"Duplicate object ID: {obj.id}")
            scene.objects[obj.id] = obj
        for item in data.get("skeletons", []):
            try:
                rig = Skeleton.from_dict(item)
            except RiggingError as exc:
                raise SceneError(str(exc)) from exc
            if rig.id in scene.skeletons:
                raise SceneError(f"Duplicate skeleton ID: {rig.id}")
            scene.skeletons[rig.id] = rig
        for item in data.get("animation_clips", []):
            try:
                clip = AnimationClip.from_dict(item)
            except AnimationError as exc:
                raise SceneError(str(exc)) from exc
            if clip.id in scene.animation_clips:
                raise SceneError(f"Duplicate animation clip ID: {clip.id}")
            scene.animation_clips[clip.id] = clip
        layers = data.get("layers", [])
        if not isinstance(layers, list):
            raise SceneError("Scene layers must be a list")
        for item in layers:
            try:
                layer = Layer.from_dict(item)
            except LayerError as exc:
                raise SceneError(str(exc)) from exc
            if layer.id in scene.layers:
                raise SceneError(f"Duplicate layer ID: {layer.id}")
            scene.layers[layer.id] = layer
        scene.active_layer_id = data.get("active_layer_id")
        scene.isolated = data.get("isolated")
        scene.background_light = data.get("background_light", 0.3)
        pictures = data.get("reference_pictures", [])
        if not isinstance(pictures, list):
            raise SceneError("Scene reference pictures must be a list")
        for item in pictures:
            try:
                picture = ReferencePicture.from_dict(item)
            except PictureError as exc:
                raise SceneError(str(exc)) from exc
            if picture.id in scene.reference_pictures:
                raise SceneError(f"Duplicate reference picture ID: {picture.id}")
            scene.reference_pictures[picture.id] = picture
        scene.validate()
        return scene
