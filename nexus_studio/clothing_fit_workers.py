# SPDX-License-Identifier: GPL-2.0-or-later
"""Background Qt workers for clothing fit analysis and detached geometry previews."""

from __future__ import annotations

import threading

try:
    from PySide6.QtCore import QObject, QRunnable, Signal, Slot
except ImportError as exc:  # pragma: no cover - requires optional desktop dependency
    raise RuntimeError(
        "The Nexus standalone desktop needs PySide6. Install the optional UI dependency "
        "from requirements-standalone-ui.txt."
    ) from exc

from .clothing_fit import (
    analyze_clothing_clearance, analyze_clothing_fit_animation, analyze_clothing_fit_matrix,
    create_clearance_fit_preview, create_smooth_fit_preview, create_surface_offset_preview,
)
from .scene import Scene


class _ClothingFitSignals(QObject):
    completed = Signal(object, object, object, bool)
    progress = Signal(object, int, int, str)


class _ClothingFitWorker(QRunnable):
    """Analyze a detached scene snapshot without blocking or mutating the project."""

    def __init__(self, scene_data, body_id, garment_id, threshold, receiver, progress_receiver,
                 *, clip_id=None, frames=None, shape_configs=None, animation_configs=None):
        super().__init__()
        self.scene_data = scene_data
        self.body_id = body_id
        self.garment_id = garment_id
        self.threshold = threshold
        self.clip_id = clip_id
        self.frames = frames
        self.shape_configs = shape_configs
        self.animation_configs = animation_configs
        self.cancel_event = threading.Event()
        self.scene_fingerprint = None
        self.signals = _ClothingFitSignals()
        self.signals.completed.connect(receiver)
        self.signals.progress.connect(progress_receiver)

    @Slot()
    def run(self):
        try:
            scene = Scene.from_dict(self.scene_data)
            progress = lambda done, total, phase: self.signals.progress.emit(self, done, total, phase)
            if self.shape_configs is not None:
                report = analyze_clothing_fit_matrix(
                    scene, self.body_id, self.garment_id, self.shape_configs,
                    self.animation_configs, threshold=self.threshold,
                    cancel_event=self.cancel_event, progress=progress,
                )
            elif self.frames is not None:
                report = analyze_clothing_fit_animation(
                    scene, self.body_id, self.garment_id, self.clip_id, self.frames,
                    threshold=self.threshold, cancel_event=self.cancel_event, progress=progress,
                )
            else:
                report = analyze_clothing_clearance(
                    scene, self.body_id, self.garment_id, threshold=self.threshold,
                    cancel_event=self.cancel_event, progress=progress,
                )
            self.signals.completed.emit(self, report, None, False)
        except Exception as exc:
            self.signals.completed.emit(
                self, None, str(exc) or type(exc).__name__, self.cancel_event.is_set()
            )


class _GeometryFitSignals(QObject):
    completed = Signal(object, object, object, bool)
    progress = Signal(object, int, int, str)


class _GeometryFitWorker(QRunnable):
    """Build a detached rest-geometry preview without blocking the viewport thread."""

    def __init__(self, scene_data, object_id, operation, indices, value,
                 receiver, progress_receiver, reference_body_id=None, fingerprint=None):
        super().__init__()
        self.scene_data = scene_data
        self.object_id = object_id
        self.operation = operation
        self.indices = tuple(indices)
        self.value = value
        self.reference_body_id = reference_body_id
        self.cancel_event = threading.Event()
        self.signals = _GeometryFitSignals()
        self.signals.completed.connect(receiver)
        self.signals.progress.connect(progress_receiver)
        self.fingerprint = fingerprint

    @Slot()
    def run(self):
        try:
            scene = Scene.from_dict(self.scene_data)
            progress = lambda done, total, phase: self.signals.progress.emit(self, done, total, phase)
            if self.operation == "offset":
                preview = create_surface_offset_preview(
                    scene, self.object_id, self.indices, self.value,
                    cancel_event=self.cancel_event, progress=progress,
                )
            elif self.operation == "clearance":
                preview = create_clearance_fit_preview(
                    scene, self.reference_body_id, self.object_id, self.indices, self.value,
                    cancel_event=self.cancel_event, progress=progress,
                )
            else:
                preview = create_smooth_fit_preview(
                    scene, self.object_id, self.indices, strength=0.35, iterations=2,
                    preserve_boundary=True, cancel_event=self.cancel_event, progress=progress,
                )
            self.signals.completed.emit(self, preview, None, False)
        except Exception as exc:
            self.signals.completed.emit(self, None, str(exc) or type(exc).__name__,
                                        self.cancel_event.is_set())
