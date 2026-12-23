# SPDX-License-Identifier: GPL-2.0-or-later
"""Background Qt workers for weight painting, weight transfer and weight reduction previews."""

from __future__ import annotations

import copy
import math
import threading
from collections import defaultdict

try:
    from PySide6.QtCore import QObject, QRunnable, Signal, Slot
except ImportError as exc:  # pragma: no cover - requires optional desktop dependency
    raise RuntimeError(
        "The Nexus standalone desktop needs PySide6. Install the optional UI dependency "
        "from requirements-standalone-ui.txt."
    ) from exc

from .rigging import SkinBinding, deformed_vertices
from .scene import Scene
from .skin_transfer import (
    preview_clothing_binding_transfer as build_clothing_binding_preview,
    preview_collada_geometry_transfer as build_collada_geometry_preview,
    preview_weight_transfer as build_weight_transfer_preview,
)
from .viewport_render import _camera, _transform_point, project_world_point
from .weight_occlusion import MAX_VISIBLE_SURFACE_VERTICES, prepare_visibility_tree
from .weight_reduction import analyze_weight_reduction


class _WeightPreviewSignals(QObject):
    completed = Signal(object, object, object, bool)
    progress = Signal(object, int, int, str)


class _WeightPreviewWorker(QRunnable):
    """Analyze target-only weight reduction without blocking or mutating the UI scene."""

    def __init__(self, scene_data: dict, object_ids: tuple[str, ...], tolerance: float, receiver):
        super().__init__()
        self.scene_data = scene_data
        self.object_ids = object_ids
        self.tolerance = tolerance
        self.cancel_event = threading.Event()
        self.signals = _WeightPreviewSignals()
        self.signals.completed.connect(receiver)
        owner = getattr(receiver, "__self__", None)
        if owner is not None and hasattr(owner, "_weight_preview_progress"):
            self.signals.progress.connect(owner._weight_preview_progress)

    @Slot()
    def run(self):
        try:
            scene = Scene.from_dict(self.scene_data)
            report = analyze_weight_reduction(
                scene, self.object_ids, displacement_tolerance=self.tolerance,
                cancel_event=self.cancel_event,
                progress=lambda done, total, phase: self.signals.progress.emit(self, done, total, phase),
            )
            self.signals.completed.emit(self, report, None, False)
        except Exception as exc:
            cancelled = self.cancel_event.is_set()
            self.signals.completed.emit(self, None, str(exc) or type(exc).__name__, cancelled)


class _WeightTransferSignals(QObject):
    completed = Signal(object, object, object, bool)
    progress = Signal(object, int, int, str)


class _WeightTransferWorker(QRunnable):
    """Build a detached weight-transfer preview from an immutable project snapshot."""

    def __init__(self, scene_data, parameters, receiver, progress_receiver):
        super().__init__()
        self.scene_data = scene_data
        self.parameters = parameters
        self.cancel_event = threading.Event()
        self.signals = _WeightTransferSignals()
        self.signals.completed.connect(receiver)
        self.signals.progress.connect(progress_receiver)

    @Slot()
    def run(self):
        try:
            scene = Scene.from_dict(self.scene_data)
            parameters = dict(self.parameters)
            creates_binding = parameters.pop("create_binding", False)
            controller_geometry_transfer = parameters.pop("controller_geometry_transfer", False)
            if controller_geometry_transfer:
                preview_builder = build_collada_geometry_preview
            else:
                preview_builder = build_clothing_binding_preview if creates_binding else build_weight_transfer_preview
            preview = preview_builder(
                scene, **parameters, cancel_event=self.cancel_event,
                progress=lambda done, total, phase: self.signals.progress.emit(
                    self, done, total, phase
                ),
            )
            self.signals.completed.emit(self, preview, None, False)
        except Exception as exc:
            self.signals.completed.emit(
                self, None, str(exc) or type(exc).__name__, self.cancel_event.is_set()
            )


class _WeightOcclusionSignals(QObject):
    completed = Signal(object, object, object, bool)
    progress = Signal(object, int, int, str)


class _WeightOcclusionWorker(QRunnable):
    """Prepare world-space skin geometry, projected candidates, and its BVH off-thread."""

    def __init__(self, object_id, vertices_source, faces_source, binding_source, skeleton_source,
                 world_matrix, canvas_state, width, height, selected, mirror_indices,
                 cache, generation, engine_generation, receiver, progress_receiver):
        super().__init__()
        self.object_id = object_id
        # These are read-only references captured from the owner thread. The worker
        # copies only the needed fields in bounded chunks; its result is accepted only
        # if the scene and operation generations still match.
        self.vertices_source = vertices_source
        self.faces_source = faces_source
        self.binding_source = binding_source
        self.skeleton_source = skeleton_source
        self.world_matrix = world_matrix
        self.canvas_state = copy.deepcopy(canvas_state)
        self.width, self.height = max(1, width), max(1, height)
        self.selected = None if selected is None else frozenset(selected)
        self.mirror_indices = None if mirror_indices is None else frozenset(mirror_indices)
        self.cache = cache
        self.generation = generation
        self.engine_generation = engine_generation
        self.cancel_event = threading.Event()
        self.signals = _WeightOcclusionSignals()
        self.signals.completed.connect(receiver)
        self.signals.progress.connect(progress_receiver)

    @Slot()
    def run(self):
        try:
            self.signals.progress.emit(self, 1, 100, "Evaluating the current mesh pose")
            vertex_count = len(self.vertices_source)
            if vertex_count > MAX_VISIBLE_SURFACE_VERTICES:
                raise ValueError(
                    f"Visible-surface painting is bounded to {MAX_VISIBLE_SURFACE_VERTICES:,} vertices"
                )
            self.vertices = self._copy_sequence(
                self.vertices_source, lambda point: tuple(point), "Snapshotting mesh vertices", 3, 16,
            )
            self.faces = self._copy_sequence(
                self.faces_source, lambda face: tuple(face), "Snapshotting mesh faces", 16, 21,
            )
            if not self.faces:
                raise ValueError("Visible-surface painting requires mesh faces")
            if self.cancel_event.is_set():
                raise ValueError("Visibility preparation cancelled")
            binding_source = self.binding_source
            rest_vertices = self._copy_sequence(
                binding_source.rest_vertices, lambda point: tuple(point),
                "Snapshotting bind vertices", 21, 32,
            )
            weights = self._copy_sequence(
                binding_source.weights, lambda row: dict(row), "Snapshotting editable weights", 32, 48,
            )
            binding = SkinBinding(
                binding_source.skeleton_id, list(rest_vertices), list(weights), None,
                binding_source.binding_origin, binding_source.mesh_to_skeleton_matrix,
            )
            rig = copy.deepcopy(self.skeleton_source)
            if rig.id != binding.skeleton_id:
                raise ValueError("The active mesh skeleton changed during visibility preparation")
            if self.cancel_event.is_set():
                raise ValueError("Visibility preparation cancelled")
            local_points = deformed_vertices(
                rig, binding, cancel_event=self.cancel_event,
                progress=lambda done, total, phase: self.signals.progress.emit(
                    self, 48 + int(12 * done / max(1, total)), 100, phase,
                ),
            )
            world_points = []
            for index, point in enumerate(local_points):
                if index % 512 == 0:
                    if self.cancel_event.is_set():
                        raise ValueError("Visibility preparation cancelled")
                    self.signals.progress.emit(
                        self, 60 + int(index / max(1, len(local_points))), 100,
                        "Transforming evaluated vertices to world space",
                    )
                world_points.append(_transform_point(self.world_matrix, point))
            points = tuple(world_points)
            self.signals.progress.emit(self, 61, 100, "Preparing visibility acceleration")
            prepared, cache_hit = prepare_visibility_tree(
                points, self.faces, cache=self.cache, cancel_event=self.cancel_event,
                progress=lambda value, phase: self.signals.progress.emit(
                    self, min(94, 61 + int(value * 0.33)), 100, phase
                ),
            )
            triangle_count = prepared.triangle_count
            camera = _camera(self.canvas_state, self.width, self.height)
            bins = defaultdict(list)
            cell_size = 12
            total_points = len(prepared.points)
            for index, point in enumerate(prepared.points):
                if index % 512 == 0:
                    if self.cancel_event.is_set():
                        raise ValueError("Visibility preparation cancelled")
                    self.signals.progress.emit(self, 95 + int(4 * index / max(1, total_points)),
                                               100, "Projecting paintable vertices")
                if self.selected is not None and index not in self.selected:
                    continue
                if self.mirror_indices is not None and index not in self.mirror_indices:
                    continue
                projected = project_world_point(self.canvas_state, self.width, self.height, point)
                if projected is None:
                    continue
                (x, y), depth = projected
                if -2 <= x <= self.width + 2 and -2 <= y <= self.height + 2:
                    bins[(math.floor(x / cell_size), math.floor(y / cell_size))].append(
                        (index, x, y, depth)
                    )
            if not bins:
                raise ValueError("No eligible mesh vertices are visible in this viewport")
            result = {
                "points": prepared.points, "tree": prepared.tree, "camera": camera,
                "bins": bins, "cell_size": cell_size, "triangle_count": triangle_count,
                "cache_hit": cache_hit, "cached_bytes": prepared.estimated_bytes,
            }
            self.signals.progress.emit(self, 100, 100, "Visibility data ready")
            self.signals.completed.emit(self, result, None, False)
        except Exception as exc:
            cancelled = self.cancel_event.is_set()
            self.signals.completed.emit(self, None, str(exc) or type(exc).__name__, cancelled)

    def _copy_sequence(self, source, convert, phase, start, end):
        result = []
        total = len(source)
        for index, value in enumerate(source):
            if index % 256 == 0:
                if self.cancel_event.is_set():
                    raise ValueError("Visibility preparation cancelled")
                self.signals.progress.emit(
                    self, start + int((end - start) * index / max(1, total)), 100, phase,
                )
            result.append(convert(value))
        return tuple(result)


MAX_VISIBLE_STROKE_CANDIDATES = 1_000_000


class _WeightStrokeOcclusionSignals(QObject):
    completed = Signal(object, object, object, bool)


class _WeightStrokeOcclusionWorker(QRunnable):
    """Resolve an ordered brush path against a prepared visibility tree off-thread."""

    def __init__(self, tree, points, camera, bins, start, end, radius, cell_size, spacing,
                 cached_visibility, revision, receiver):
        super().__init__()
        self.tree, self.points, self.camera, self.bins = tree, points, camera, bins
        self.start, self.end = start, end
        self.radius, self.cell_size, self.spacing = radius, cell_size, spacing
        self.cached_visibility = dict(cached_visibility)
        self.revision = revision
        self.cancel_event = threading.Event()
        self.stale = False
        self.signals = _WeightStrokeOcclusionSignals()
        self.signals.completed.connect(receiver)

    @Slot()
    def run(self):
        try:
            stamps = _weight_brush_stamps(self.start, self.end, self.radius, self.spacing)
            visibility = self.cached_visibility
            samples = []
            candidate_count = 0
            for stamp_x, stamp_y in stamps:
                if self.cancel_event.is_set():
                    raise ValueError("Visibility stroke batch cancelled")
                candidates = []
                min_x = math.floor((stamp_x - self.radius) / self.cell_size)
                max_x = math.floor((stamp_x + self.radius) / self.cell_size)
                min_y = math.floor((stamp_y - self.radius) / self.cell_size)
                max_y = math.floor((stamp_y + self.radius) / self.cell_size)
                for cell_y in range(min_y, max_y + 1):
                    for cell_x in range(min_x, max_x + 1):
                        for index, x, y, _depth in self.bins.get((cell_x, cell_y), ()):
                            distance = math.hypot(x - stamp_x, y - stamp_y)
                            if distance > self.radius:
                                continue
                            candidate_count += 1
                            if candidate_count > MAX_VISIBLE_STROKE_CANDIDATES:
                                raise ValueError(
                                    "Visible-surface stroke exceeded its bounded candidate budget; "
                                    "reduce brush radius or shorten the stroke"
                                )
                            visible = visibility.get(index)
                            if visible is None:
                                visible = _visible_weight_vertex(
                                    self.tree, self.points, self.camera, index, self.cancel_event,
                                )
                                visibility[index] = visible
                            if visible:
                                candidates.append((index, distance))
                samples.append((stamp_x, stamp_y, candidates))
            self.signals.completed.emit(self, {
                "revision": self.revision, "samples": samples,
                "visibility": visibility, "candidate_count": candidate_count,
            }, None, False)
        except Exception as exc:
            cancelled = self.cancel_event.is_set()
            self.signals.completed.emit(self, None, str(exc) or type(exc).__name__, cancelled)


def _weight_brush_stamps(start, end, radius, spacing):
    start_x, start_y = start
    end_x, end_y = end
    distance = math.hypot(end_x - start_x, end_y - start_y)
    count = max(1, math.ceil(distance / max(1.0, radius * spacing)))
    return [(start_x + (end_x - start_x) * step / count,
             start_y + (end_y - start_y) * step / count)
            for step in range(1, count + 1)]


def _visible_weight_vertex(tree, points, camera, vertex_index, cancel_event=None):
    point = points[vertex_index]
    relative = tuple(point[axis] - camera.position[axis] for axis in range(3))
    depth = sum(relative[axis] * camera.forward[axis] for axis in range(3))
    if camera.perspective:
        origin = camera.position
        vector = tuple(point[axis] - origin[axis] for axis in range(3))
        distance = math.sqrt(sum(value * value for value in vector))
        direction = tuple(value / distance for value in vector) if distance > 1e-12 else camera.forward
    else:
        distance = max(1.0, depth + 1.0)
        direction = camera.forward
        origin = tuple(point[axis] - direction[axis] * distance for axis in range(3))
    occluded = tree.ray_occluded(
        origin, direction, distance, endpoint_epsilon=max(1e-5, distance * 1e-7),
        cancel_event=cancel_event,
    )
    return not occluded
