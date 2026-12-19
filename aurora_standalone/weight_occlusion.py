# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded, exact-geometry cache for visible-surface weight painting."""

from __future__ import annotations

from dataclasses import dataclass
import threading

from .scene import SceneError
from .skin_transfer import _TriangleTree


MAX_VISIBLE_SURFACE_TRIANGLES = 250_000
MAX_VISIBLE_SURFACE_VERTICES = 500_000
MAX_VISIBILITY_CACHE_BYTES = 96 * 1024 * 1024


@dataclass(frozen=True)
class PreparedVisibility:
    points: tuple[tuple[float, float, float], ...]
    faces: tuple[tuple[int, ...], ...]
    tree: object
    triangle_count: int
    estimated_bytes: int


class VisibilityTreeCache:
    """Keep one exact-match tree; oversized meshes are used but not retained."""

    def __init__(self, max_bytes: int = MAX_VISIBILITY_CACHE_BYTES):
        self.max_bytes = max(0, int(max_bytes))
        self._lock = threading.Lock()
        self._entry: PreparedVisibility | None = None

    def get(self, points, faces, cancel_event=None):
        points = points if isinstance(points, tuple) else tuple(tuple(point) for point in points)
        faces = faces if isinstance(faces, tuple) else tuple(tuple(face) for face in faces)
        with self._lock:
            entry = self._entry
            if entry is None or len(entry.points) != len(points) or len(entry.faces) != len(faces):
                return None
            for index, (cached, current) in enumerate(zip(entry.points, points)):
                if index % 512 == 0 and cancel_event is not None and cancel_event.is_set():
                    raise SceneError("Visibility preparation cancelled")
                if cached != current:
                    return None
            for index, (cached, current) in enumerate(zip(entry.faces, faces)):
                if index % 512 == 0 and cancel_event is not None and cancel_event.is_set():
                    raise SceneError("Visibility preparation cancelled")
                if cached != current:
                    return None
            return entry
        return None

    def put(self, prepared: PreparedVisibility) -> bool:
        with self._lock:
            if prepared.estimated_bytes > self.max_bytes:
                self._entry = None
                return False
            self._entry = prepared
            return True

    def clear(self):
        with self._lock:
            self._entry = None

    @property
    def retained_bytes(self) -> int:
        with self._lock:
            return self._entry.estimated_bytes if self._entry is not None else 0


def prepare_visibility_tree(points, faces, *, cache: VisibilityTreeCache,
                            cancel_event=None, progress=None):
    """Build or reuse a bounded tree for exact world-space surface data."""
    points = points if isinstance(points, tuple) else tuple(tuple(point) for point in points)
    faces = faces if isinstance(faces, tuple) else tuple(tuple(face) for face in faces)
    triangle_count = 0
    for index, face in enumerate(faces):
        if index % 256 == 0:
            if cancel_event is not None and cancel_event.is_set():
                raise SceneError("Visibility preparation cancelled")
            if progress is not None:
                progress(min(10, int(10 * index / max(1, len(faces)))), "Checking mesh triangle limits")
        triangle_count += max(0, len(face) - 2)
    if len(points) > MAX_VISIBLE_SURFACE_VERTICES:
        raise SceneError(f"Visible-surface painting is bounded to {MAX_VISIBLE_SURFACE_VERTICES:,} vertices")
    if triangle_count <= 0:
        raise SceneError("Visible-surface painting requires mesh faces")
    if triangle_count > MAX_VISIBLE_SURFACE_TRIANGLES:
        raise SceneError(
            f"Visible-surface painting is bounded to {MAX_VISIBLE_SURFACE_TRIANGLES:,} triangles"
        )
    if cancel_event is not None and cancel_event.is_set():
        raise SceneError("Visibility preparation cancelled")
    prepared = cache.get(points, faces, cancel_event=cancel_event)
    if prepared is not None:
        if progress is not None:
            progress(100, "Reusing prepared visibility acceleration")
        return prepared, True
    tree = _TriangleTree(points, faces, cancel_event=cancel_event, progress=progress)
    import sys
    face_storage = sys.getsizeof(faces) + sum(sys.getsizeof(face) for face in faces)
    estimated_bytes = tree.estimated_memory_bytes(
        cancel_event=cancel_event, progress=progress,
    ) + face_storage
    prepared = PreparedVisibility(points, faces, tree, triangle_count, estimated_bytes)
    cache.put(prepared)
    return prepared, False
