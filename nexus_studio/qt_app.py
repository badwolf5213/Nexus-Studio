# SPDX-License-Identifier: GPL-2.0-or-later
"""Initial Nexus-owned desktop shell for the standalone modeling foundation."""

from __future__ import annotations

import math
import hashlib
import json
import logging
import copy
import mimetypes
import os
import platform
import shutil
import sys
import tempfile
import threading
import uuid
from collections import defaultdict
from pathlib import Path

try:
    from PySide6.QtCore import (
        QByteArray, QBuffer, QEvent, QIODevice, QObject, QPointF, QRect, QRectF, QRunnable, QSettings, QUrl,
        QStandardPaths, QThreadPool, Qt, QSignalBlocker, QTimer, Signal, Slot, qVersion,
    )
    from PySide6.QtGui import (
        QAction, QBrush, QColor, QDesktopServices, QFont, QIcon, QImage, QImageReader, QKeySequence, QLinearGradient,
        QMatrix4x4, QPainter,
        QPainterPath, QPen, QPixmap, QPolygonF, QShortcut, QSurfaceFormat, QTransform, QVector4D,
    )
    from PySide6.QtOpenGL import QOpenGLBuffer, QOpenGLShader, QOpenGLShaderProgram, QOpenGLTexture
    from PySide6.QtOpenGLWidgets import QOpenGLWidget
    from PySide6.QtWidgets import (
        QApplication, QButtonGroup, QCheckBox, QColorDialog, QComboBox, QDoubleSpinBox, QDockWidget, QFileDialog,
        QDialog, QDialogButtonBox, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QInputDialog,
        QLabel, QLayout, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox, QProgressDialog, QPushButton, QScrollArea, QSpinBox,
        QPlainTextEdit, QSplashScreen, QTabWidget, QTextBrowser, QToolBar, QSizePolicy,
        QToolButton,
        QTableWidget, QTableWidgetItem, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget, QSlider,
    )
except ImportError as exc:  # pragma: no cover - requires optional desktop dependency
    raise RuntimeError(
        "The Nexus standalone desktop needs PySide6. Install the optional UI dependency "
        "from requirements-standalone-ui.txt."
    ) from exc

from .auto_recovery import AutoRecoveryEntry, AutoRecoveryStore
from .user_data_migration import copy_missing_settings, copy_missing_user_files
from .anim_export import AnimExportError, export_sl_anim
from .bvh_export import BvhExportError, export_bvh
from .alice_service import AliceError, AliceProposal, AliceService, ChatGPTWorkspaceProvider, redact_error
from .diagnostics import configure_diagnostics, install_exception_logging
from .graphics_mode import software_graphics_requested
from .collada_export import (
    EXPORT_PROFILES, export_collada, rigged_collada_preflight,
    _collada_controller_review_approved,
)
from .obj_io import export_obj
from .operations import OperationEngine, OperationRequest
from .preferences import DEFAULTS as PREFERENCE_DEFAULTS, Preferences
from .scene import Scene
from .rigging import (
    SkinBinding, Skeleton, decompose_rigid_affine_matrix, compose_rigid_affine_matrix,
    deformed_vertices, transform_provenance_summary,
)
from .avatar_shape import (
    REFERENCE_ID, MAX_SHAPE_XML_BYTES, export_shape_xml, parameter_map,
    parameter_catalog, parse_shape_xml,
    shape_parameters, shape_compatibility, evaluate_parameter_drivers,
)
from .viewer_morphs import (
    ViewerReferenceAssemblyPreview, ViewerReferencePreview,
    build_viewer_reference_assembly_preview, build_viewer_reference_preview, pinned_viewer_mesh,
    pinned_viewer_morph_options, pinned_viewer_reference_base_name,
    pinned_viewer_reference_assembly_meshes, pinned_viewer_reference_lod_meshes,
    pinned_viewer_reference_lod_number, pinned_viewer_reference_meshes,
    pinned_viewer_driver_source_options, resolve_viewer_driver_morph_targets,
)
from .viewer_skinning import SKINNED_REFERENCE_PREVIEW_MESHES
from .scene_project import load_scene_project, save_scene_project
from .source_documents import SourceDocument
from .skeleton_import import SkeletonImportError, import_skeleton_file
from .live_mesh import LiveMeshClient, LiveMeshError, build_snapshot, capture_snapshot_source
from .stl_io import export_stl
from .text_geometry import create_text_mesh
from . import __version__
from .universal_import import import_asset
from .viewport import ViewportLayout, ViewportState
from .viewport_render import (
    _camera, _transform_point, _world_matrices, object_bounds, object_world_axes, object_world_origin,
    pick_scene, project_reference_surface, project_reference_surfaces, project_scene, project_world_point,
    hidden_object_ids, projected_components_in_rect, projected_object_rects, project_mesh_preview_edges,
    scene_bounds, viewport_drag_delta,
    translate_object_world,
)
from .weight_reduction import (
    WeightReductionError, analyze_weight_reduction, apply_weight_reduction_to_export_snapshot,
)
from .skin_transfer import (
    _TriangleTree,
    compare_collada_controller_to_unresolved_maps,
    preview_clothing_binding_transfer as build_clothing_binding_preview,
    preview_collada_geometry_transfer as build_collada_geometry_preview,
    preview_weight_transfer as build_weight_transfer_preview,
)
from .weight_occlusion import (
    MAX_VISIBLE_SURFACE_TRIANGLES, MAX_VISIBLE_SURFACE_VERTICES,
    VisibilityTreeCache, prepare_visibility_tree,
)
from .clothing_fit import ClothingFitBatchReport, fit_vertex_states, _fit_fingerprint
from .clothing_fit_workers import _ClothingFitWorker, _GeometryFitWorker
from .skin_mirror import match_mirrored_vertices
from .gpu_viewport import _triangulate, build_grid_buffer, build_mesh_geometry, view_projection


# How long the splash screen stays up once the main window is open.
_SPLASH_DELAY_MS = 3000
# Purple and dark blue from the Nexus logo, ending in turquoise.
_TITLE_BAR_COLORS = ((0.0, "#6b1fd6"), (0.45, "#123fc4"), (1.0, "#00b0bd"))

_STYLE = """
QMainWindow, QWidget { background: #111820; color: #dce6ed; }
QToolBar, QMenuBar, QMenu { background: #17232d; color: #dce6ed; border: 0; }
QMenuBar::item:selected { background: #22535b; color: #f1fbfc; }
QMenu::item { padding: 5px 28px 5px 22px; }
QMenu::item:selected { background: #22535b; color: #f1fbfc; }
QToolButton, QPushButton { background: #20313c; color: #e4eef3; border: 1px solid #304550;
  border-radius: 3px; padding: 5px 8px; }
QToolButton:hover, QPushButton:hover { background: #29444e; border-color: #38b9aa; }
QPushButton:pressed { background: #176d67; }
QTabWidget::pane { border: 1px solid #263b47; }
QTabBar::tab { background: #1a2832; color: #a9bdc8; padding: 7px 9px; border: 1px solid #263b47; }
QTabBar::tab:selected { color: #f1fbfc; background: #20434a; border-bottom: 2px solid #35c3b0; }
QDockWidget::title { background: #1b2a34; padding: 6px; }
QTreeWidget, QTextEdit, QPlainTextEdit, QLineEdit, QDoubleSpinBox, QSpinBox, QComboBox {
  background: #18242d; color: #e0e9ed; border: 1px solid #30424c; padding: 4px;
}
QStatusBar { background: #15222b; color: #8ccbc5; }
QGroupBox { border: 1px solid #30424c; margin-top: 10px; padding-top: 8px; }
QGroupBox::title { subcontrol-origin: margin; left: 8px; padding: 0 4px; color: #53c8ba; }
"""


def _distance_to_segment(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    dx, dy = bx - ax, by - ay
    length_sq = dx * dx + dy * dy
    if length_sq <= 1e-12:
        return math.hypot(px - ax, py - ay)
    amount = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length_sq))
    return math.hypot(px - (ax + amount * dx), py - (ay + amount * dy))


class CollapsibleSection(QWidget):
    """Compact section with an explicit arrow control and independently hidden content."""

    def __init__(self, title: str, content: QWidget, *, expanded: bool = False, parent=None):
        super().__init__(parent)
        self.setObjectName(f"NexusSection_{title.replace(' ', '')}")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 2, 0, 2)
        layout.setSpacing(3)
        self.toggle = QToolButton(self)
        self.toggle.setText(title)
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.toggle.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)
        self.toggle.setCheckable(True)
        self.toggle.setChecked(expanded)
        self.toggle.setStyleSheet(
            "QToolButton { color: #53c8ba; font-weight: 600; text-align: left; "
            "padding: 5px 7px; border: 1px solid #304550; border-radius: 3px; }"
            "QToolButton:hover { background: #20313c; }"
        )
        self.content = content
        self.toggle.toggled.connect(self._set_expanded)
        layout.addWidget(self.toggle)
        layout.addWidget(self.content)
        self.content.setVisible(expanded)

    def _set_expanded(self, expanded: bool):
        self.content.setVisible(expanded)
        self.toggle.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)

    @classmethod
    def from_group(cls, group: QGroupBox, *, expanded: bool = False):
        """Move a group box's title onto the section button."""
        title = group.title()
        group.setTitle("")
        return cls(title, group, expanded=expanded)

    @property
    def expanded(self) -> bool:
        return self.toggle.isChecked()

# Embedded project media is kept in memory so a scene edit can be saved without
# dropping textures. Keep this UI-side working set bounded until project assets
# are streamed directly between archives.
_MAX_EDITABLE_PROJECT_ASSET_BYTES = 512 * 1024 * 1024
_MAX_DIFFUSE_TEXTURE_BYTES = 256 * 1024 * 1024
_MAX_DIFFUSE_TEXTURE_PIXELS = 67_108_864
_MAX_UV_PREVIEW_IMAGE_PIXELS = 16_777_216
_MAX_GPU_TEXTURE_CACHE_BYTES = 128 * 1024 * 1024
_MAX_GPU_TEXTURE_CACHE_IMAGES = 16
_MAX_CPU_TEXTURE_TRIANGLES_PER_FRAME = 50_000
_MAX_RECENT_PROJECTS = 10


class _LiveMeshBuildSignals(QObject):
    completed = Signal(int, object, object)


class _LiveMeshBuildWorker(QRunnable):
    """Build immutable Live Mesh snapshots away from the interactive UI thread."""

    def __init__(self, generation: int, scene_data: dict, selected_ids: list[str],
                 assets: dict[str, bytes], receiver):
        super().__init__()
        self.generation = generation
        self.scene_data = scene_data
        self.selected_ids = selected_ids
        self.assets = assets
        self.cancel_event = threading.Event()
        self.signals = _LiveMeshBuildSignals()
        self.signals.completed.connect(receiver)

    def run(self):
        try:
            scene = Scene.from_dict(self.scene_data)
            decoded_images = _decode_live_mesh_images(scene, self.selected_ids, self.assets,
                                                       self.cancel_event)
            snapshot = build_snapshot(scene, self.selected_ids, cancel_event=self.cancel_event,
                                      decoded_images=decoded_images)
            self.signals.completed.emit(self.generation, snapshot, None)
        except Exception as exc:
            self.signals.completed.emit(self.generation, None, str(exc) or type(exc).__name__)


class _AliceRequestSignals(QObject):
    completed = Signal(object, object, object)


class _AliceRequestWorker(QRunnable):
    """Run the selected provider off the GUI thread; never mutate the scene here."""

    def __init__(self, service: AliceService, prompt: str, cancel_event: threading.Event,
                 api_billing_consent: bool,
                 receiver, engine: OperationEngine, generation: int):
        super().__init__()
        self.service = service
        self.prompt = prompt
        self.cancel_event = cancel_event
        self.api_billing_consent = api_billing_consent
        self.provider_id = service.selected_provider_id
        self.engine = engine
        self.generation = generation
        self.signals = _AliceRequestSignals()
        self.signals.completed.connect(receiver)

    @Slot()
    def run(self):
        try:
            proposal = self.service.send(
                self.prompt, cancel_event=self.cancel_event,
                api_billing_consent=self.api_billing_consent,
            )
            self.signals.completed.emit(self, proposal, None)
        except Exception as exc:
            self.signals.completed.emit(self, None, redact_error(exc))


class _AliceAuthSignals(QObject):
    completed = Signal(str, object, object)


class _AliceAuthWorker(QRunnable):
    """Run browser sign-in and token exchange away from the Qt owner thread."""

    def __init__(self, action: str, provider: ChatGPTWorkspaceProvider,
                 cancel_event: threading.Event, receiver):
        super().__init__()
        self.action = action
        self.provider = provider
        self.cancel_event = cancel_event
        self.signals = _AliceAuthSignals()
        self.signals.completed.connect(receiver)

    @Slot()
    def run(self):
        try:
            if self.action == "signin":
                result = self.provider.sign_in(self.cancel_event)
            elif self.action == "add_account":
                result = self.provider.sign_in_new_account(self.cancel_event)
            elif self.action == "signout":
                result = self.provider.sign_out()
            else:
                raise ValueError("Unknown Alice account action.")
            self.signals.completed.emit(self.action, result, None)
        except Exception as exc:
            self.signals.completed.emit(self.action, None, redact_error(exc))


class _AutoRecoverySignals(QObject):
    completed = Signal(object, object)


class _AutoRecoveryWorker(QRunnable):
    """Write a detached scene snapshot away from the interactive UI thread."""

    def __init__(self, store: AutoRecoveryStore, payload: dict, receiver):
        super().__init__()
        self.store = store
        self.payload = payload
        self.signals = _AutoRecoverySignals()
        self.signals.completed.connect(receiver)

    @Slot()
    def run(self):
        try:
            entry = self.store.write(**self.payload)
            self.signals.completed.emit(entry, None)
        except Exception as exc:
            self.signals.completed.emit(None, str(exc) or type(exc).__name__)


class _ImportSignals(QObject):
    completed = Signal(object, object, bool)
    progress = Signal(object, int, int, str)


class _ImportWorker(QRunnable):
    """Parse an asset into an isolated scene; the live scene is never touched here."""

    def __init__(self, path: str, max_asset_bytes: int, receiver):
        super().__init__()
        self.path = path
        self.max_asset_bytes = max_asset_bytes
        self.cancel_event = threading.Event()
        self.signals = _ImportSignals()
        self.signals.completed.connect(receiver)
        owner = getattr(receiver, "__self__", None)
        if owner is not None and hasattr(owner, "_import_model_progress"):
            self.signals.progress.connect(owner._import_model_progress)

    @Slot()
    def run(self):
        staged = Scene()
        try:
            result = import_asset(
                self.path, staged, max_asset_bytes=self.max_asset_bytes,
                cancel_event=self.cancel_event,
                progress=lambda done, total, phase: self.signals.progress.emit(self, done, total, phase),
            )
            if self.cancel_event.is_set():
                self.signals.completed.emit(None, None, True)
            else:
                self.signals.completed.emit(staged, result, False)
        except Exception as exc:
            self.signals.completed.emit(None, str(exc) or type(exc).__name__, self.cancel_event.is_set())


class _ExportSignals(QObject):
    completed = Signal(object, object, bool)
    progress = Signal(object, int, int, str)


class _ExportCancelled(Exception):
    """Internal signal used to roll back a cancelled multi-file publication."""


class _ExportWorker(QRunnable):
    """Serialize an immutable scene snapshot and publish a complete output set."""

    def __init__(self, extension: str, target: str, scene: Scene, object_ids: tuple[str, ...],
                 assets: dict[str, bytes], media_types: dict[str, str], receiver,
                 target_profile: str = "sl_classic"):
        super().__init__()
        self.extension = extension
        self.target = Path(target).expanduser().resolve()
        self.scene = scene
        self.object_ids = object_ids
        self.assets = assets
        self.media_types = media_types
        self.target_profile = target_profile
        self.cancel_event = threading.Event()
        self.signals = _ExportSignals()
        self.signals.completed.connect(receiver)
        owner = getattr(receiver, "__self__", None)
        if owner is not None and hasattr(owner, "_export_model_progress"):
            self.signals.progress.connect(owner._export_model_progress)

    @staticmethod
    def _publish(staging: Path, target: Path, cancel_event: threading.Event | None = None) -> None:
        outputs = sorted((item for item in staging.iterdir() if item.is_file()), key=lambda item: item.name)
        if not outputs or not (staging / target.name).is_file():
            raise OSError("Exporter did not produce the requested output file")
        backup_dir = Path(tempfile.mkdtemp(prefix=".nexus-export-backup-", dir=target.parent))
        installed: list[Path] = []
        backups: list[tuple[Path, Path]] = []
        try:
            for source in outputs:
                if cancel_event is not None and cancel_event.is_set():
                    raise _ExportCancelled()
                destination = target.parent / source.name
                if destination.exists():
                    backup = backup_dir / source.name
                    os.replace(destination, backup)
                    backups.append((backup, destination))
                os.replace(source, destination)
                installed.append(destination)
            if cancel_event is not None and cancel_event.is_set():
                raise _ExportCancelled()
        except (OSError, _ExportCancelled) as original:
            rollback_errors = []
            for destination in reversed(installed):
                try:
                    destination.unlink(missing_ok=True)
                except OSError as exc:
                    rollback_errors.append(str(exc))
            for backup, destination in reversed(backups):
                try:
                    os.replace(backup, destination)
                except OSError as exc:
                    rollback_errors.append(str(exc))
            if rollback_errors:
                raise OSError(
                    f"Export publication failed ({original}); rollback was incomplete. "
                    f"Previous output files are retained in {backup_dir}: {'; '.join(rollback_errors)}"
                ) from original
            shutil.rmtree(backup_dir, ignore_errors=True)
            if isinstance(original, _ExportCancelled):
                raise
            raise
        else:
            shutil.rmtree(backup_dir, ignore_errors=True)

    @Slot()
    def run(self):
        try:
            self.target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=".nexus-export-", dir=self.target.parent) as directory:
                staging = Path(directory)
                staged_target = staging / self.target.name
                if self.extension == "dae":
                    export_collada(
                        staged_target, self.scene, self.object_ids,
                        assets=self.assets, media_types=self.media_types,
                        target_profile=self.target_profile,
                        cancel_event=self.cancel_event,
                        progress=lambda done, total, phase: self.signals.progress.emit(self, done, total, phase),
                    )
                else:
                    exporter = {"obj": export_obj, "stl": export_stl}[self.extension]
                    exporter(
                        staged_target, self.scene, self.object_ids,
                        **({"assets": self.assets, "media_types": self.media_types} if self.extension == "obj" else {}),
                        cancel_event=self.cancel_event,
                        progress=lambda done, total, phase: self.signals.progress.emit(self, done, total, phase),
                    )
                if self.cancel_event.is_set():
                    self.signals.completed.emit(None, None, True)
                    return
                self._publish(staging, self.target, self.cancel_event)
            self.signals.completed.emit(str(self.target), None, False)
        except Exception as exc:
            self.signals.completed.emit(None, str(exc) or type(exc).__name__, self.cancel_event.is_set())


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


MAX_SYNC_VISIBLE_STROKE_TRIANGLES = 20_000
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


def _decode_live_mesh_images(scene: Scene, selected_ids: list[str], assets: dict[str, bytes], cancel_event):
    """Decode embedded diffuse images off the UI thread within Viewer limits."""
    material_ids = set()
    for object_id in selected_ids or scene.selected_object_ids or ([scene.active_object_id] if scene.active_object_id else []):
        obj = scene.objects.get(object_id)
        if obj is None:
            continue
        if obj.material_id:
            material_ids.add(obj.material_id)
        material_ids.update(item for item in obj.mesh.face_material_ids if item)
    texture_ids = []
    for material_id in sorted(material_ids):
        material = scene.materials.get(material_id)
        asset_id = material.texture_maps.get("diffuse") if material else None
        if asset_id and asset_id not in texture_ids:
            texture_ids.append(asset_id)
    decoded = {}
    raw_bytes = 0
    for asset_id in texture_ids:
        if cancel_event.is_set():
            raise LiveMeshError("Live Mesh snapshot cancelled")
        payload = assets.get(asset_id)
        if not isinstance(payload, bytes) or not payload:
            raise LiveMeshError(f"Diffuse image {asset_id!r} is missing from the project asset store")
        buffer = QBuffer()
        buffer.setData(QByteArray(payload))
        if not buffer.open(QIODevice.OpenModeFlag.ReadOnly):
            raise LiveMeshError(f"Diffuse image {asset_id!r} could not be opened")
        reader = QImageReader(buffer)
        reader.setDecideFormatFromContent(True)
        dimensions = reader.size()
        if not dimensions.isValid() or dimensions.width() < 1 or dimensions.height() < 1:
            raise LiveMeshError(f"Diffuse image {asset_id!r} has invalid dimensions")
        if dimensions.width() * dimensions.height() > _MAX_UV_PREVIEW_IMAGE_PIXELS:
            raise LiveMeshError(f"Diffuse image {asset_id!r} exceeds the 16-megapixel Live Mesh decode limit")
        image = reader.read()
        buffer.close()
        if image.isNull():
            detail = reader.errorString() or "unsupported image format"
            raise LiveMeshError(f"Diffuse image {asset_id!r} could not be decoded: {detail}")
        if max(image.width(), image.height()) > 1024:
            image = image.scaled(1024, 1024, Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
        image = image.convertToFormat(QImage.Format.Format_RGBA8888).mirrored(False, True)
        width, height = image.width(), image.height()
        rgba = bytes(image.constBits())[:image.sizeInBytes()]
        raw_bytes += len(rgba)
        if raw_bytes > 16 * 1024 * 1024:
            raise LiveMeshError("Live Mesh diffuse images exceed the Viewer limit of 16 MiB decoded RGBA")
        decoded[asset_id] = (width, height, rgba)
    if len(decoded) > 16:
        raise LiveMeshError("Live Mesh supports at most 16 diffuse images per update")
    return decoded


def _color(rgb: tuple[int, int, int]) -> QColor:
    return QColor(*rgb)


def _texture_transform_for_triangle(points, uvs, image_width: int, image_height: int):
    """Map source image pixels onto a projected triangle for the CPU preview."""
    if len(points) != 3 or len(uvs) != 3 or image_width < 1 or image_height < 1:
        return None
    source = [(float(uv[0]) * image_width, (1.0 - float(uv[1])) * image_height) for uv in uvs]
    (x0, y0), (x1, y1), (x2, y2) = points
    (u0, v0), (u1, v1), (u2, v2) = source
    du1, dv1 = u1 - u0, v1 - v0
    du2, dv2 = u2 - u0, v2 - v0
    determinant = du1 * dv2 - du2 * dv1
    if abs(determinant) <= 1e-12:
        return None
    inverse = 1.0 / determinant
    m11 = ((x1 - x0) * dv2 - (x2 - x0) * dv1) * inverse
    m21 = (du1 * (x2 - x0) - du2 * (x1 - x0)) * inverse
    m12 = ((y1 - y0) * dv2 - (y2 - y0) * dv1) * inverse
    m22 = (du1 * (y2 - y0) - du2 * (y1 - y0)) * inverse
    dx = x0 - m11 * u0 - m21 * v0
    dy = y0 - m12 * u0 - m22 * v0
    values = (m11, m12, m21, m22, dx, dy)
    if not all(math.isfinite(value) for value in values):
        return None
    return QTransform(*values)


def _paint_textured_triangle(painter: QPainter, image: QImage, points, uvs) -> bool:
    transform = _texture_transform_for_triangle(points, uvs, image.width(), image.height())
    if transform is None:
        return False
    path = QPainterPath()
    path.moveTo(QPointF(*points[0]))
    path.lineTo(QPointF(*points[1]))
    path.lineTo(QPointF(*points[2]))
    path.closeSubpath()
    brush = QBrush(image)
    brush.setTransform(transform)
    painter.save()
    painter.setPen(Qt.PenStyle.NoPen)
    painter.fillPath(path, brush)
    painter.restore()
    return True


class ViewportCanvas(QOpenGLWidget):
    """GPU-rasterized viewport with the CPU painter retained as a safe fallback."""

    def __init__(self, window: NexusMainWindow, state: ViewportState):
        super().__init__()
        self.window = window
        self.state = state
        self.setMinimumSize(150, 110)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._drag_button = Qt.MouseButton.NoButton
        self._last = QPointF()
        self._press_point = None
        self._selection_rect = None
        self._press_additive = False
        self._right_press_point = None
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self._frame = None
        self._cpu_texture_note = None
        self._program = None
        self._gl = None
        self._gpu_ready = False
        self._gpu_error = ""
        self._gpu_error_logged = False
        self._geometry_signature = None
        self._geometry = None
        self._grid_signature = None
        self._grid_vertices = 0
        self._grid_buffer = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)

    def initializeGL(self):  # noqa: N802
        try:
            self._gl = self.context().functions()
            self._gl.initializeOpenGLFunctions()
            self._program = QOpenGLShaderProgram(self)
            vertex = """
                attribute vec3 a_position;
                attribute vec3 a_normal;
                attribute vec4 a_color;
                attribute vec2 a_uv;
                uniform mat4 u_mvp;
                uniform int u_lighting;
                uniform int u_override_color;
                uniform vec4 u_color;
                varying vec2 v_uv;
                varying vec4 v_color;
                void main() {
                    gl_Position = u_mvp * vec4(a_position, 1.0);
                    gl_PointSize = 7.0;
                    float light = u_lighting == 0 ? 1.0 :
                        (0.30 + 0.70 * max(0.0, dot(normalize(a_normal), normalize(vec3(0.35, -0.45, 0.82)))));
                    v_color = u_override_color == 0 ? vec4(a_color.rgb * light, a_color.a) : u_color;
                    v_uv = a_uv;
                }
            """
            fragment = """
                varying vec4 v_color;
                varying vec2 v_uv;
                uniform int u_use_texture;
                uniform sampler2D u_diffuse_texture;
                void main() {
                    gl_FragColor = u_use_texture == 0 ? v_color :
                        texture2D(u_diffuse_texture, v_uv) * v_color;
                }
            """
            if not self._program.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Vertex, vertex):
                raise RuntimeError(self._program.log())
            if not self._program.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Fragment, fragment):
                raise RuntimeError(self._program.log())
            self._program.bindAttributeLocation("a_position", 0)
            self._program.bindAttributeLocation("a_normal", 1)
            self._program.bindAttributeLocation("a_color", 2)
            self._program.bindAttributeLocation("a_uv", 3)
            if not self._program.link():
                raise RuntimeError(self._program.log())
            if not self._grid_buffer.create():
                raise RuntimeError("OpenGL could not allocate the viewport grid buffer")
            self._grid_buffer.setUsagePattern(QOpenGLBuffer.UsagePattern.DynamicDraw)
            self.context().aboutToBeDestroyed.connect(self._cleanup_gl)
            self._gpu_ready = True
            self.window._log_graphics_details(self._gl)
        except Exception as exc:  # Driver/API failures must not prevent project access.
            self._record_gpu_failure("initialization", exc)
            self._gpu_ready = False

    def _record_gpu_failure(self, stage: str, error: Exception):
        detail = str(error).strip() or type(error).__name__
        context = self.context()
        if context is not None:
            fmt = context.format()
            detail = (f"{detail} (context {fmt.majorVersion()}.{fmt.minorVersion()}, "
                      f"profile {fmt.profile()})")
        self._gpu_error = detail
        self.setToolTip(f"OpenGL {stage} failed. Nexus is using CPU viewport rendering.\n{detail}")
        if not self._gpu_error_logged:
            logging.getLogger("nexus_studio").warning(
                "Viewport OpenGL %s failed; using CPU renderer: %s", stage, detail
            )
            self._gpu_error_logged = True
            self.window.statusBar().showMessage(
                f"OpenGL viewport unavailable; CPU fallback: {detail[:180]}", 15000
            )

    def resizeGL(self, width: int, height: int):  # noqa: N802
        if self._gl is not None:
            self._gl.glViewport(0, 0, max(1, width), max(1, height))

    @Slot()
    def _cleanup_gl(self):
        if self.context() is None or not self.context().isValid():
            return
        self.makeCurrent()
        if self._grid_buffer.isCreated():
            self._grid_buffer.destroy()
        if self._program is not None:
            self._program.removeAllShaders()
        self.doneCurrent()
        self._gpu_ready = False

    def paintGL(self):  # noqa: N802
        if self.window._viewer_morph_reference_preview is not None:
            try:
                self._paint_viewer_reference_preview()
                return
            except Exception as exc:
                self.window.close_viewer_morph_reference_preview(error=str(exc))
        if not self._gpu_ready:
            self._paint_cpu_fallback()
            return
        try:
            geometry_signature, geometry = self.window._gpu_geometry_for(self.state)
            if self._geometry_signature != geometry_signature:
                self._geometry = geometry
                self._geometry_signature = geometry_signature
            (triangle_buffer, selected_edge_buffer, regular_edge_buffer, point_buffer), textured_buffers = self.window._gpu_buffers_for(
                geometry_signature, geometry, self._upload
            )
            grid_signature = (self.state.view_type, self.state.grid_visible,
                              self.state.target, self.state.distance)
            if self._grid_signature != grid_signature:
                grid_data, self._grid_vertices = build_grid_buffer(self.state)
                self._upload(self._grid_buffer, grid_data)
                self._grid_signature = grid_signature
            self._gl.glClearColor(27 / 255, 33 / 255, 43 / 255, 1.0)
            self._gl.glClear(0x00004000 | 0x00000100)
            self._gl.glEnable(0x0B71)  # depth test
            self._gl.glDisable(0x0B44)  # keep open surfaces visible from either side
            matrix = view_projection(self.state, max(1, self.width()), max(1, self.height()))
            self._program.bind()
            self._program.setUniformValue("u_mvp", QMatrix4x4(*sum(matrix, ())))
            self._program.setUniformValue1i("u_lighting", 0)
            self._program.setUniformValue1i("u_use_texture", 0)
            if self._grid_vertices:
                self._gl.glDisable(0x0B71)  # grid is a background guide, not an occluder
                self._draw(self._grid_buffer, self._grid_vertices, 7, 0x0001, 0, 0, 3)
                self._gl.glEnable(0x0B71)
            if self.state.shading != "wireframe" and (
                self._geometry.triangle_vertices or self._geometry.textured_vertex_counts
            ):
                self._program.setUniformValue1i("u_lighting", 0 if self.state.shading == "material" else 1)
                if self._geometry.triangle_vertices:
                    self._draw(triangle_buffer, self._geometry.triangle_vertices, 10, 0x0004, 0, 3, 6)
                self._gl.glDepthFunc(0x0203)  # allow texture fragments at the base pass depth
                for asset_id, buffer in textured_buffers.items():
                    texture, error = self.window._gpu_texture_for(asset_id)
                    if texture is None:
                        if error:
                            self.window._gpu_texture_errors[asset_id] = error
                        self._program.setUniformValue1i("u_use_texture", 0)
                        self._draw(buffer, self._geometry.textured_vertex_counts[asset_id],
                                   12, 0x0004, 0, 3, 6, uv_offset=10)
                        continue
                    texture.bind(0)
                    self._program.bind()
                    self._program.setUniformValue1i("u_use_texture", 1)
                    self._program.setUniformValue1i("u_diffuse_texture", 0)
                    self._draw(buffer, self._geometry.textured_vertex_counts[asset_id],
                               12, 0x0004, 0, 3, 6, uv_offset=10)
                    texture.release()
                self._program.setUniformValue1i("u_use_texture", 0)
                self._gl.glDepthFunc(0x0201)
                self._program.setUniformValue1i("u_lighting", 0)
            if self._geometry.edge_vertices:
                self._gl.glDepthFunc(0x0203)  # GL_LEQUAL keeps coplanar selection edges visible
                if self._geometry.regular_edges:
                    self._draw(regular_edge_buffer, len(self._geometry.regular_edges) // 12,
                               3, 0x0001, 0, 0, 0, (0.10, 0.13, 0.17, 1.0))
                if self._geometry.selected_edges:
                    self._draw(selected_edge_buffer, len(self._geometry.selected_edges) // 12,
                               3, 0x0001, 0, 0, 0, (0.14, 0.82, 0.76, 1.0))
                self._gl.glDepthFunc(0x0201)  # restore GL_LESS for the next frame's geometry
            if self._geometry.point_vertices:
                # QOpenGLFunctions has no glPointSize; the shader sets the size.
                self._gl.glEnable(0x8642)  # GL_PROGRAM_POINT_SIZE
                self._draw(point_buffer, self._geometry.point_vertices, 7, 0x0000, 0, 0, 3)
            self._program.release()
            self._draw_labels()
        except Exception as exc:
            self._record_gpu_failure("rendering", exc)
            self._gpu_ready = False
            self._paint_cpu_fallback()

    @staticmethod
    def _upload(buffer: QOpenGLBuffer, data: bytes):
        buffer.bind()
        buffer.allocate(data, len(data))
        buffer.release()

    def _draw(self, buffer, count, stride_floats, mode, position_offset, normal_offset,
              color_offset, uniform_color=None, uv_offset=None):
        stride = stride_floats * 4
        self._program.bind()
        self._program.setUniformValue1i("u_override_color", int(uniform_color is not None))
        if uniform_color is not None:
            self._program.setUniformValue("u_color", QVector4D(*uniform_color))
        buffer.bind()
        for location in (0, 1, 2, 3):
            self._program.enableAttributeArray(location)
        self._program.setAttributeBuffer(0, 0x1406, position_offset * 4, 3, stride)
        if stride_floats in (10, 12):
            self._program.setAttributeBuffer(1, 0x1406, normal_offset * 4, 3, stride)
        else:
            self._program.setAttributeBuffer(1, 0x1406, position_offset * 4, 3, stride)
        if stride_floats >= 7:
            self._program.setAttributeBuffer(2, 0x1406, color_offset * 4, 4, stride)
        else:
            self._program.disableAttributeArray(2)
        if uv_offset is not None:
            self._program.setAttributeBuffer(3, 0x1406, uv_offset * 4, 2, stride)
        else:
            self._program.disableAttributeArray(3)
        self._gl.glDrawArrays(mode, 0, count)
        for location in (0, 1, 2, 3):
            self._program.disableAttributeArray(location)
        buffer.release()

    def _draw_labels(self):
        painter = QPainter(self)
        painter.fillRect(7, 7, 94, 22, QColor(13, 20, 28, 218))
        painter.setPen(QColor("#d8e9ed"))
        painter.drawText(15, 23, self.state.view_type.upper())
        preview_edges = self.window._active_detached_mesh_preview()
        if preview_edges is not None:
            for line in project_mesh_preview_edges(
                    self.window.scene, preview_edges[0], preview_edges[1], self.state,
                    max(1, self.width()), max(1, self.height()), color=preview_edges[2],
                    vertex_states=preview_edges[3]):
                painter.setPen(QPen(QColor(*line.color), line.width))
                painter.drawLine(QPointF(*line.start), QPointF(*line.end))
        if self.window._gpu_texture_errors:
            painter.setPen(QColor("#ffc66d"))
            reason = next(iter(self.window._gpu_texture_errors.values()))
            painter.drawText(10, 44, f"Texture preview: {reason[:100]}")
        if self.window.layout.active_viewport_id == self.state.viewport_id:
            painter.setPen(QPen(QColor("#39c9b7"), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(self.rect().adjusted(1, 1, -2, -2))
        self._draw_interaction_overlay(painter)
        self._draw_weight_legend(painter)
        self._draw_fit_legend(painter)
        painter.end()

    def _draw_weight_legend(self, painter):
        if not self.window._weight_visualization_enabled or not self.window._active_weight_visualization():
            return
        left, top, width, height = 10, max(34, self.height() - 42), 160, 10
        colors = (QColor("#0d2eff"), QColor("#00e6ff"), QColor("#00d91f"),
                  QColor("#ffe600"), QColor("#f20805"))
        painter.fillRect(left - 3, top - 18, width + 6, 35, QColor(13, 20, 28, 220))
        for index, color in enumerate(colors):
            painter.fillRect(left + index * (width // len(colors)), top,
                             width // len(colors) + 1, height, color)
        painter.setPen(QColor("#d8e9ed"))
        painter.drawText(left, top - 4, "Selected bone weight")
        painter.drawText(left, top + 24, "0.0")
        painter.drawText(left + width - 22, top + 24, "1.0")

    def _draw_fit_legend(self, painter):
        preview = self.window._active_detached_mesh_preview()
        if not self.window._active_fit_visualization() and (preview is None or preview[3] is None):
            return
        labels = (("Crossing", "#e02d26"), ("Low clearance", "#f2701c"),
                  ("Provisional", "#f2cc30"), ("Clear", "#2eb84d"), ("Unknown", "#7a858f"))
        left, top = 180, max(34, self.height() - 28)
        painter.fillRect(left - 6, top - 4, 460, 25, QColor(13, 20, 28, 220))
        x = left
        for label, color in labels:
            painter.fillRect(x, top + 2, 10, 10, QColor(color))
            painter.setPen(QColor("#d8e9ed"))
            painter.drawText(x + 14, top + 12, label)
            x += 88

    def _draw_interaction_overlay(self, painter):
        if self._selection_rect is not None:
            rectangle = QRectF(self._selection_rect).normalized()
            painter.setPen(QPen(QColor("#43d2c2"), 1, Qt.PenStyle.DashLine))
            painter.setBrush(QColor(54, 191, 178, 42))
            painter.drawRect(rectangle)
        if (getattr(self.window, "transform_tool", None) is None
                or self.window.transform_tool.currentData() not in {"move", "rotate", "scale"}
                or self.window.scene.selection_mode != "object"):
            return
        object_id = self.window.scene.active_object_id
        if object_id not in self.window.scene.selected_object_ids:
            return
        try:
            center, axes = self.window._transform_gizmo(self)
        except (ValueError, KeyError, ArithmeticError):
            return
        if center is None:
            return
        tool = self.window.transform_tool.currentData()
        colors = (QColor("#ff6159"), QColor("#62d178"), QColor("#589bff"))
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if tool == "rotate":
            rings = self.window._rotation_gizmo_rings(self)
            for axis_index, (color, points) in enumerate(zip(colors, rings)):
                if len(points) < 3:
                    continue
                painter.setPen(QPen(color, 2))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPolyline(QPolygonF([QPointF(*point) for point in points]))
                label_point = points[len(points) // 8]
                painter.setPen(QPen(color, 1))
                painter.drawText(QPointF(*label_point), "XYZ"[axis_index])
        else:
            for axis_index, (endpoint, _world_axis, _screen_axis, _pixels_per_unit) in enumerate(axes):
                if endpoint is None:
                    continue
                color = colors[axis_index]
                painter.setPen(QPen(color, 3))
                painter.drawLine(QPointF(*center), QPointF(*endpoint))
                painter.setBrush(color)
                painter.drawEllipse(QPointF(*endpoint), 5 if tool == "move" else 6,
                                    5 if tool == "move" else 6)
        painter.setPen(QPen(QColor("#101820"), 2))
        painter.setBrush(QColor("#e6f7f7"))
        painter.drawEllipse(QPointF(*center), 5 if tool == "move" else 7,
                            5 if tool == "move" else 7)
        painter.restore()

    def _paint_viewer_reference_preview(self):
        preview = self.window._viewer_morph_reference_preview
        state = self.window._viewer_reference_viewport(self.state.viewport_id)
        if preview is None or state is None:
            raise ViewportRenderError("Viewer reference preview state is unavailable")
        if isinstance(preview, ViewerReferenceAssemblyPreview):
            colors = {
                "avatar_head.llm": (104, 164, 204),
                "avatar_hair.llm": (224, 170, 76),
                "avatar_eyelashes.llm": (172, 132, 200),
                "avatar_upper_body.llm": (77, 174, 126),
                "avatar_lower_body.llm": (85, 130, 198),
                "avatar_skirt.llm": (205, 118, 141),
                "avatar_eye.llm": (121, 191, 204),
            }
            frame = project_reference_surfaces(
                tuple((part.positions, part.faces, colors[
                    pinned_viewer_reference_base_name(part.mesh_name)
                ]) for part in preview.parts),
                state, max(1, self.width()), max(1, self.height()),
            )
        else:
            frame = project_reference_surface(
                preview.positions, preview.faces, state,
                max(1, self.width()), max(1, self.height()),
            )
        self._frame = frame
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.fillRect(self.rect(), _color(frame.background))
            for line in frame.grid:
                painter.setPen(QPen(_color(line.color), line.width))
                painter.drawLine(QPointF(*line.start), QPointF(*line.end))
            for face in frame.faces:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(_color(face.color))
                painter.drawPolygon(QPolygonF([QPointF(*point) for point in face.points]))
            for line in frame.edges:
                painter.setPen(QPen(_color(line.color), line.width))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawLine(QPointF(*line.start), QPointF(*line.end))
            painter.fillRect(7, 7, 94, 22, QColor(13, 20, 28, 218))
            painter.setPen(QColor("#d8e9ed"))
            painter.drawText(15, 23, frame.view_name.upper())
            if isinstance(preview, ViewerReferenceAssemblyPreview):
                banner = (f"REFERENCE ONLY  |  ASSEMBLED LOD {preview.lod}  |  "
                          f"{len(preview.parts)} weighted meshes")
            else:
                banner = (
                    f"REFERENCE ONLY  |  {preview.mesh_name}  |  "
                    f"{preview.parameter_name} (ID {preview.parameter_id}) = {preview.weight:g}"
                )
            painter.fillRect(108, 7, min(self.width() - 115, 510), 22, QColor(13, 20, 28, 218))
            painter.drawText(116, 23, banner)
        finally:
            painter.end()

    def _paint_cpu_fallback(self):
        if self.window._viewer_morph_reference_preview is not None:
            try:
                self._paint_viewer_reference_preview()
                return
            except Exception as exc:
                self.window.close_viewer_morph_reference_preview(error=str(exc))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        try:
            transfer_view = self.window._active_transfer_weight_visualization()
            weight_view = (transfer_view[:2] if transfer_view is not None
                           else self.window._active_weight_visualization())
            weight_values = (transfer_view[2] if transfer_view is not None else
                             (self.window._weight_stroke.get("preview_values")
                              if self.window._weight_stroke and weight_view
                              and self.window._weight_stroke["object_id"] == weight_view[0] else None))
            fit_view = self.window._active_fit_visualization()
            preview_edges = self.window._active_detached_mesh_preview()
            frame = project_scene(
                self.window.scene, self.state, max(1, self.width()), max(1, self.height()),
                weight_visualization=weight_view, weight_values=weight_values,
                fit_visualization=fit_view,
            )
            self._frame = frame
            painter.fillRect(self.rect(), _color(frame.background))
            for line in frame.grid:
                painter.setPen(QPen(_color(line.color), line.width))
                painter.drawLine(QPointF(*line.start), QPointF(*line.end))
            if self.state.shading != "wireframe":
                for face in frame.faces:
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(_color(face.color))
                    painter.drawPolygon(QPolygonF([QPointF(*point) for point in face.points]))
                self._cpu_texture_note = self._paint_cpu_texture_faces(painter, frame)
            for line in frame.edges:
                painter.setPen(QPen(_color(line.color), line.width))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawLine(QPointF(*line.start), QPointF(*line.end))
            if preview_edges is not None:
                for line in project_mesh_preview_edges(
                        self.window.scene, preview_edges[0], preview_edges[1], self.state,
                    max(1, self.width()), max(1, self.height()), color=preview_edges[2],
                    vertex_states=preview_edges[3]):
                    painter.setPen(QPen(_color(line.color), line.width))
                    painter.drawLine(QPointF(*line.start), QPointF(*line.end))
            for vertex in frame.vertices:
                painter.setPen(QPen(QColor("#0d141c"), 1))
                painter.setBrush(QColor("#39c9b7") if vertex.selected else QColor("#e4f2f4"))
                painter.drawEllipse(QPointF(*vertex.point), 4.0, 4.0)
            painter.fillRect(7, 7, 94, 22, QColor(13, 20, 28, 218))
            painter.setPen(QColor("#d8e9ed"))
            painter.drawText(15, 23, frame.view_name.upper())
            if self._gpu_error:
                painter.setPen(QColor("#e6b96f"))
                painter.drawText(10, 44, "OpenGL unavailable; CPU fallback (hover for details)")
                if self._cpu_texture_note:
                    painter.drawText(10, 62, self._cpu_texture_note)
            if self.window.layout.active_viewport_id == self.state.viewport_id:
                painter.setPen(QPen(QColor("#39c9b7"), 2))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(self.rect().adjusted(1, 1, -2, -2))
            self._draw_interaction_overlay(painter)
            self._draw_weight_legend(painter)
            self._draw_fit_legend(painter)
        except (ValueError, ArithmeticError, KeyError) as exc:
            painter.fillRect(self.rect(), QColor("#1b2028"))
            painter.setPen(QColor("#ffb98a"))
            painter.drawText(self.rect().adjusted(12, 12, -12, -12), Qt.TextFlag.TextWordWrap,
                             f"Viewport error: {exc}")
        finally:
            painter.end()

    def _paint_cpu_texture_faces(self, painter: QPainter, frame) -> str | None:
        """Software-preview diffuse images when OpenGL cannot initialize.

        CPU fallback is intentionally capped so an unavailable graphics driver
        cannot freeze the UI on dense imported models. The GPU path remains the
        preferred renderer for uncapped, perspective-correct high-poly shading.
        """
        if self.state.shading == "wireframe":
            return None
        scene = self.window.scene
        triangles_drawn = 0
        saw_missing_uv = False
        saw_bad_image = None
        for projected_face in frame.faces:
            obj = scene.objects.get(projected_face.object_id)
            if obj is None:
                continue
            mesh = (obj.mesh.evaluated(obj.modifiers)
                    if obj.modifiers and not (scene.component_object_id == obj.id
                                              and scene.selection_mode in {"vertex", "edge", "face"})
                    else obj.mesh)
            face_index = projected_face.face_index
            if face_index >= len(mesh.faces):
                continue
            face_material_id = (mesh.face_material_ids[face_index]
                                 if mesh.face_material_ids else None) or obj.material_id
            material = scene.materials.get(face_material_id) if face_material_id else None
            asset_id = material.texture_maps.get("diffuse") if material else None
            if not asset_id:
                continue
            uv_name = mesh.active_uv_map or next(iter(mesh.uv_maps), None)
            uv_faces = mesh.uv_maps.get(uv_name, []) if uv_name else []
            if face_index >= len(uv_faces) or len(uv_faces[face_index]) != len(mesh.faces[face_index]):
                saw_missing_uv = True
                continue
            image, error = self.window._cpu_texture_image(asset_id)
            if image is None:
                saw_bad_image = error
                continue
            face = mesh.faces[face_index]
            local_points = [mesh.vertices[index] for index in face]
            uv_face = uv_faces[face_index]
            for triangle in _triangulate(local_points):
                if triangles_drawn >= _MAX_CPU_TEXTURE_TRIANGLES_PER_FRAME:
                    return f"CPU texture preview capped at {_MAX_CPU_TEXTURE_TRIANGLES_PER_FRAME:,} triangles"
                screen_points = [projected_face.points[index] for index in triangle]
                triangle_uvs = [uv_face[index] for index in triangle]
                if _paint_textured_triangle(painter, image, screen_points, triangle_uvs):
                    triangles_drawn += 1
        if saw_missing_uv:
            return "Create/select a UV map to place assigned diffuse textures"
        if saw_bad_image:
            return f"Texture preview unavailable: {saw_bad_image}"
        return None

    def mousePressEvent(self, event):  # noqa: N802
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        if self.window._viewer_morph_reference_preview is not None:
            self._press_point = None
            self._selection_rect = None
            self._right_press_point = None
            self._drag_button = event.button()
            self._last = event.position()
            if self.isVisible():
                self.grabMouse()
            event.accept()
            return
        self.window.layout.set_active(self.state.viewport_id)
        self.window.refresh_viewports()
        # Recover cleanly if Windows or a dock transition swallowed a previous
        # release event instead of leaving a marquee stuck over the viewport.
        stale_drag = self.window._move_drag
        if stale_drag is not None and stale_drag.get("viewport_id") == self.state.viewport_id:
            self.window._cancel_transform_drag(self)
        self._press_point = None
        self._selection_rect = None
        self._right_press_point = None
        self._drag_button = event.button()
        self._last = event.position()
        if event.button() == Qt.MouseButton.LeftButton:
            if self.window._weight_paint_enabled:
                self.window._begin_weight_stroke(self, event.position())
                self._press_point = None
            else:
                self._press_point = event.position()
                self._press_additive = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
                if self.window._begin_transform_drag(self, event.position()):
                    self._press_point = None
        elif event.button() == Qt.MouseButton.RightButton:
            self._right_press_point = event.position()
        if self.isVisible():
            self.grabMouse()
        event.accept()

    def mouseMoveEvent(self, event):  # noqa: N802
        if self.window._viewer_morph_reference_preview is not None:
            state = self.window._viewer_reference_viewport(self.state.viewport_id)
            if state is None:
                return
            if self._drag_button == Qt.MouseButton.MiddleButton:
                delta = event.position() - self._last
                self._pan(delta.x(), delta.y(), state=state)
            elif self._drag_button == Qt.MouseButton.RightButton and state.view_type == "perspective":
                delta = event.position() - self._last
                azimuth, elevation = state.orbit_degrees
                state.orbit_degrees = (
                    azimuth + delta.x() * 0.5,
                    max(-89.0, min(89.0, elevation - delta.y() * 0.5)),
                )
            else:
                return
            self._last = event.position()
            self.update()
            event.accept()
            return
        pending = self.window._weight_occlusion_pending
        if (self._drag_button == Qt.MouseButton.LeftButton and pending is not None
                and pending["canvas"] is self):
            if len(pending["positions"]) >= 4096:
                self.window._cancel_weight_occlusion_preparation("cancelled")
                self.window.statusBar().showMessage(
                    "Visibility preparation cancelled: pointer queue reached its safe limit; no weights changed.",
                    6500,
                )
            else:
                pending["positions"].append(QPointF(event.position()))
            event.accept()
            return
        if (self._drag_button == Qt.MouseButton.LeftButton and self.window._weight_stroke is not None
                and self.window._weight_stroke["canvas_id"] == self.state.viewport_id):
            self.window._sample_weight_stroke(self, event.position())
            event.accept()
            return
        if self._drag_button == Qt.MouseButton.LeftButton and self.window._move_drag is not None:
            self.window._preview_transform_drag(self, event.position())
            self.update()
            self.window.update_status()
            event.accept()
            return
        if self._drag_button == Qt.MouseButton.LeftButton and self._press_point is not None:
            movement = event.position() - self._press_point
            if abs(movement.x()) + abs(movement.y()) >= 5:
                self._selection_rect = QRectF(self._press_point, event.position()).normalized()
                self.update()
                event.accept()
                return
        elif self._drag_button == Qt.MouseButton.MiddleButton:
            delta = event.position() - self._last
            self._pan(delta.x(), delta.y())
        elif self._drag_button == Qt.MouseButton.RightButton and self.state.view_type == "perspective":
            delta = event.position() - self._last
            azimuth, elevation = self.state.orbit_degrees
            self.state.orbit_degrees = (azimuth + delta.x() * 0.5,
                                        max(-89.0, min(89.0, elevation - delta.y() * 0.5)))
            self.window.mark_dirty()
        else:
            return
        self._last = event.position()
        self.update()
        self.window.update_status()
        event.accept()

    def mouseReleaseEvent(self, event):  # noqa: N802
        button = event.button()
        if self.window._viewer_morph_reference_preview is not None:
            self._press_point = None
            self._selection_rect = None
            self._right_press_point = None
            self._drag_button = Qt.MouseButton.NoButton
            if QWidget.mouseGrabber() is self:
                self.releaseMouse()
            self.update()
            event.accept()
            return
        show_context_menu = False
        try:
            if button == Qt.MouseButton.LeftButton:
                if (self.window._weight_stroke is not None
                        and self.window._weight_stroke["canvas_id"] == self.state.viewport_id):
                    self.window._sample_weight_stroke(self, event.position())
                    self.window._finish_weight_stroke(self)
                elif (self.window._weight_occlusion_pending is not None
                      and self.window._weight_occlusion_pending["canvas"] is self):
                    pending = self.window._weight_occlusion_pending
                    if len(pending["positions"]) < 4096:
                        pending["positions"].append(QPointF(event.position()))
                    pending["released"] = True
                elif self._press_point is not None:
                    if self._selection_rect is not None:
                        if self.window.selection_mode.currentData() == "object":
                            self.window.select_objects_in_rect(self, self._selection_rect, self._press_additive)
                        else:
                            self.window.select_components_in_rect(
                                self, self._selection_rect, self._press_additive
                            )
                    else:
                        self._select_at(event.position(), additive=self._press_additive)
                elif self.window._move_drag is not None:
                    self.window._finish_transform_drag(self, event.position())
            elif button == Qt.MouseButton.RightButton and self._right_press_point is not None:
                start = self._right_press_point
                show_context_menu = math.hypot(
                    event.position().x() - start.x(), event.position().y() - start.y()
                ) < 5.0
        finally:
            self._press_point = None
            self._selection_rect = None
            self._right_press_point = None
            self._drag_button = Qt.MouseButton.NoButton
            if QWidget.mouseGrabber() is self:
                self.releaseMouse()
            self.update()
            event.accept()
        if show_context_menu:
            self.window.show_viewport_context_menu(self, event.position().toPoint())

    def keyPressEvent(self, event):  # noqa: N802
        if self.window._viewer_morph_reference_preview is not None:
            if event.key() == Qt.Key.Key_Escape:
                self.window.close_viewer_morph_reference_preview()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape and self.window._weight_occlusion_pending is not None:
            pending = self.window._weight_occlusion_pending
            if pending["canvas"] is self:
                self.window._cancel_weight_occlusion_preparation("cancelled")
                self._press_point = None
                self._selection_rect = None
                self._drag_button = Qt.MouseButton.NoButton
                if QWidget.mouseGrabber() is self:
                    self.releaseMouse()
                event.accept()
                return
        if event.key() == Qt.Key.Key_Escape and self.window._weight_stroke is not None:
            self.window._finish_weight_stroke(self, cancel=True)
            self._press_point = None
            self._selection_rect = None
            self._drag_button = Qt.MouseButton.NoButton
            if QWidget.mouseGrabber() is self:
                self.releaseMouse()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape and (self._press_point is not None or self._selection_rect is not None):
            self._press_point = None
            self._selection_rect = None
            self._right_press_point = None
            self._drag_button = Qt.MouseButton.NoButton
            if QWidget.mouseGrabber() is self:
                self.releaseMouse()
            self.update()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape and self.window._move_drag is not None:
            self.window._cancel_transform_drag(self)
            event.accept()
            return
        super().keyPressEvent(event)

    def contextMenuEvent(self, event):  # noqa: N802
        """Context menus are handled on right-button release to avoid platform ambiguity."""
        event.ignore()

    def focusOutEvent(self, event):  # noqa: N802
        if (self.window._weight_stroke is not None
                and self.window._weight_stroke["canvas_id"] == self.state.viewport_id):
            self.window._finish_weight_stroke(self, cancel=True)
        active_drag = self.window._move_drag is not None and (
            self.window._move_drag.get("viewport_id") == self.state.viewport_id
        )
        if (self._press_point is not None or self._selection_rect is not None
                or self._right_press_point is not None or active_drag):
            if active_drag:
                self.window._cancel_transform_drag(self)
            self._press_point = None
            self._selection_rect = None
            self._right_press_point = None
            self._drag_button = Qt.MouseButton.NoButton
            if QWidget.mouseGrabber() is self:
                self.releaseMouse()
            self.update()
        super().focusOutEvent(event)

    def wheelEvent(self, event):  # noqa: N802
        if self.window._viewer_morph_reference_preview is not None:
            state = self.window._viewer_reference_viewport(self.state.viewport_id)
            if state is None:
                event.accept()
                return
            factor = 0.88 if event.angleDelta().y() > 0 else 1.14
            state.distance = min(100_000.0, max(0.02, state.distance * factor))
            self.update()
            event.accept()
            return
        factor = 0.88 if event.angleDelta().y() > 0 else 1.14
        self.state.distance = min(100_000.0, max(0.02, self.state.distance * factor))
        self.window.mark_dirty()
        self.update()
        event.accept()

    def _select_at(self, point, additive: bool = False):
        try:
            mode = self.window.selection_mode.currentData()
            hit = pick_scene(self.window.scene, self.state, max(1, self.width()), max(1, self.height()),
                             point.x(), point.y(), mode, validate_scene=False)
            if mode in {"face", "vertex", "edge"}:
                if hit is None:
                    self.window.scene.set_object_selection([], None)
                else:
                    if (additive and self.window.scene.component_object_id == hit[0]
                            and self.window.scene.selection_mode == mode):
                        current = {
                            "vertex": self.window.scene.selected_vertex_indices,
                            "edge": self.window.scene.selected_edges,
                            "face": self.window.scene.selected_face_indices,
                        }[mode]
                        combined = list(current)
                        if hit[1] in combined:
                            combined.remove(hit[1])
                        else:
                            combined.append(hit[1])
                    else:
                        combined = [hit[1]]
                    self.window.scene.set_component_selection(hit[0], mode, combined)
                    self.window.scene.active_object_id = hit[0]
                    self.window.scene.selected_object_ids = [hit[0]]
            else:
                if additive:
                    selected = list(self.window.scene.selected_object_ids)
                    if hit is None:
                        pass
                    elif hit in selected:
                        selected.remove(hit)
                    else:
                        selected.append(hit)
                    active = hit if hit in selected else (selected[-1] if selected else None)
                    self.window.scene.set_object_selection(selected, active)
                else:
                    self.window.scene.set_active(hit)
        except (ValueError, KeyError) as exc:
            self.window.report_error(str(exc))
            return
        self.window.mark_dirty()
        self.window.refresh_scene()

    def _pan(self, dx: float, dy: float, *, state: ViewportState | None = None):
        state = state or self.state
        units_per_pixel = state.distance / max(1, self.height())
        if state.view_type == "top":
            tx, ty, tz = state.target
            state.target = (tx - dx * units_per_pixel, ty + dy * units_per_pixel, tz)
        elif state.view_type == "front":
            tx, ty, tz = state.target
            state.target = (tx - dx * units_per_pixel, ty, tz + dy * units_per_pixel)
        elif state.view_type == "left":
            tx, ty, tz = state.target
            state.target = (tx, ty - dx * units_per_pixel, tz + dy * units_per_pixel)
        elif state.view_type == "bottom":
            tx, ty, tz = state.target
            state.target = (tx + dx * units_per_pixel, ty + dy * units_per_pixel, tz)
        elif state.view_type == "back":
            tx, ty, tz = state.target
            state.target = (tx + dx * units_per_pixel, ty, tz + dy * units_per_pixel)
        elif state.view_type == "right":
            tx, ty, tz = state.target
            state.target = (tx, ty + dx * units_per_pixel, tz + dy * units_per_pixel)
        else:
            tx, ty, tz = state.target
            state.target = (tx - dx * units_per_pixel, ty, tz + dy * units_per_pixel)
        if state is self.state:
            self.window.mark_dirty()


class UVEditorCanvas(QWidget):
    """Dockable UV map view with one undoable operation per dragged corner."""

    def __init__(self, window):
        super().__init__()
        self.window = window
        self.setMinimumSize(300, 260)
        self.setMouseTracking(True)
        self.zoom = 1.0
        self.pan = QPointF()
        self.selected_corner = None
        self._drag = None
        self._preview_uv = None
        self._pan_start = None
        self.show_diffuse_texture = True
        self._texture_cache_key = None
        self._texture_cache_image = QImage()
        self._texture_cache_error = None
        self.tool = "select"
        self.selected_uv_faces: set[int] = set()
        self._selection_context = None
        self._transform_drag = None

    def _active_uv(self):
        obj = self.window.scene.objects.get(self.window.scene.active_object_id)
        if obj is None or not obj.mesh.active_uv_map:
            return None, None, None
        return obj, obj.mesh.active_uv_map, obj.mesh.uv_maps.get(obj.mesh.active_uv_map)

    def _screen_point(self, uv):
        scale = max(1.0, min(self.width(), self.height()) - 56.0) * self.zoom
        return QPointF(self.width() * .5 + (uv[0] - .5) * scale + self.pan.x(),
                       self.height() * .5 - (uv[1] - .5) * scale + self.pan.y())

    def _uv_point(self, point):
        scale = max(1.0, min(self.width(), self.height()) - 56.0) * self.zoom
        return ((point.x() - self.width() * .5 - self.pan.x()) / scale + .5,
                .5 - (point.y() - self.height() * .5 - self.pan.y()) / scale)

    def reset_view(self):
        self.zoom, self.pan = 1.0, QPointF()
        self.update()

    def set_tool(self, tool: str):
        if tool not in {"select", "move", "rotate", "scale"}:
            raise ValueError(f"Unknown UV editor tool: {tool}")
        self.tool = tool
        self.update()

    def select_all_uv_faces(self):
        obj, _map_name, uv_faces = self._active_uv()
        if obj is None or uv_faces is None:
            self.window.statusBar().showMessage("Create or select a UV map first", 3500)
            return
        self.selected_uv_faces = set(range(len(uv_faces)))
        self.window.scene.set_component_selection(obj.id, "face", sorted(self.selected_uv_faces))
        self.window.mark_dirty()
        self.window.refresh_scene()
        self.update()

    def clear_uv_selection(self):
        obj, _map_name, _uv_faces = self._active_uv()
        if obj is not None and (self.window.scene.component_object_id == obj.id
                                and self.window.scene.selection_mode == "face"):
            self.window.scene.set_component_selection(obj.id, "face", [])
            self.window.mark_dirty()
            self.window.refresh_scene()
        self.selected_uv_faces.clear()
        self.selected_corner = None
        self.update()

    def _sync_selection_context(self, obj, map_name):
        context = (obj.id if obj else None, map_name)
        scene = self.window.scene
        if context != self._selection_context:
            self._selection_context = context
            self._transform_drag = None
            self._drag = None
            self.selected_corner = None
            self.selected_uv_faces = set()
        desired = set()
        if (obj is not None and scene.selection_mode == "face"
                and scene.component_object_id == obj.id):
            desired = {
                index for index in scene.selected_face_indices
                if 0 <= index < len(obj.mesh.faces)
            }
        if desired != self.selected_uv_faces:
            self.selected_uv_faces = desired
            self.selected_corner = None

    def _uv_selection_center(self, uv_faces, selected_faces):
        coordinates = [uv for index in selected_faces if 0 <= index < len(uv_faces)
                       for uv in uv_faces[index]]
        if not coordinates:
            return None
        return ((min(uv[0] for uv in coordinates) + max(uv[0] for uv in coordinates)) * 0.5,
                (min(uv[1] for uv in coordinates) + max(uv[1] for uv in coordinates)) * 0.5)

    @staticmethod
    def _transformed_uv(uv, center, scale=(1.0, 1.0), rotation_degrees=0.0, offset=(0.0, 0.0)):
        x, y = (uv[0] - center[0]) * scale[0], (uv[1] - center[1]) * scale[1]
        angle = math.radians(rotation_degrees)
        cosine, sine = math.cos(angle), math.sin(angle)
        return (cosine * x - sine * y + center[0] + offset[0],
                sine * x + cosine * y + center[1] + offset[1])

    def _face_at(self, uv_faces, point):
        for face_index in range(len(uv_faces) - 1, -1, -1):
            polygon = QPolygonF([self._screen_point(uv) for uv in uv_faces[face_index]])
            if polygon.containsPoint(point, Qt.FillRule.OddEvenFill):
                return face_index
        return None

    def _start_uv_transform(self, obj, map_name, uv_faces, point):
        selected = sorted(index for index in self.selected_uv_faces if 0 <= index < len(uv_faces))
        center = self._uv_selection_center(uv_faces, selected)
        if center is None:
            return False
        cursor_uv = self._uv_point(point)
        origin = self._screen_point(center)
        move_axis = "free"
        if self.tool == "move":
            if math.dist((point.x(), point.y()), (origin.x() + 42, origin.y())) <= 14:
                move_axis = "u"
            elif math.dist((point.x(), point.y()), (origin.x(), origin.y() - 42)) <= 14:
                move_axis = "v"
        self._transform_drag = {
            "object_id": obj.id, "map_name": map_name, "face_indices": selected,
            "center": center, "start_uv": cursor_uv, "scale": (1.0, 1.0),
            "rotation_degrees": 0.0, "offset": (0.0, 0.0),
            "move_axis": move_axis,
            "start_angle": math.atan2(cursor_uv[1] - center[1], cursor_uv[0] - center[0]),
            "start_radius": max(1e-8, math.dist(cursor_uv, center)),
        }
        return True

    def _material_map_preview(self, obj):
        if not self.show_diffuse_texture:
            return None, None
        role = self.window.material_map_role.currentData() if hasattr(self.window, "material_map_role") else "diffuse"
        role = role or "diffuse"
        selected_material = self.window.material_select.currentData() if hasattr(self.window, "material_select") else None
        material_id = selected_material or obj.material_id
        if not material_id:
            return None, None
        material = self.window.scene.materials.get(material_id)
        asset_id = material.texture_maps.get(role) if material else None
        if not asset_id:
            return None, None
        payload = self.window._project_assets.get(asset_id)
        key = (asset_id, id(payload), len(payload) if isinstance(payload, bytes) else None)
        if key == self._texture_cache_key:
            return (self._texture_cache_image if not self._texture_cache_image.isNull() else None,
                    self._texture_cache_error)
        self._texture_cache_key = key
        self._texture_cache_image = QImage()
        self._texture_cache_error = None
        if not isinstance(payload, bytes):
            self._texture_cache_error = f"{role.title()} image is not embedded in this project"
            return None, self._texture_cache_error
        buffer = QBuffer()
        buffer.setData(QByteArray(payload))
        if not buffer.open(QIODevice.OpenModeFlag.ReadOnly):
            self._texture_cache_error = f"Could not open the embedded {role} image"
            return None, self._texture_cache_error
        reader = QImageReader(buffer)
        reader.setDecideFormatFromContent(True)
        reader.setAutoTransform(True)
        dimensions = reader.size()
        if not dimensions.isValid() or dimensions.width() < 1 or dimensions.height() < 1:
            self._texture_cache_error = reader.errorString() or f"{role.title()} image dimensions are invalid"
            buffer.close()
            return None, self._texture_cache_error
        if dimensions.width() * dimensions.height() > _MAX_UV_PREVIEW_IMAGE_PIXELS:
            self._texture_cache_error = f"{role.title()} preview is limited to 16 megapixels"
            buffer.close()
            return None, self._texture_cache_error
        image = reader.read()
        buffer.close()
        if image.isNull():
            self._texture_cache_error = reader.errorString() or f"{role.title()} image could not be decoded"
            return None, self._texture_cache_error
        self._texture_cache_image = image
        return image, None

    def _diffuse_preview(self, obj):
        """Compatibility alias retained for existing callers and focused tests."""
        return self._material_map_preview(obj)

    def paintEvent(self, event):  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor(14, 21, 28))
        low, high = self._screen_point((0, 0)), self._screen_point((1, 1))
        x0, x1 = sorted((low.x(), high.x()))
        y0, y1 = sorted((low.y(), high.y()))
        painter.fillRect(int(x0), int(y0), max(1, int(x1 - x0)), max(1, int(y1 - y0)), QColor(23, 34, 42))
        obj, map_name, uv_faces = self._active_uv()
        self._sync_selection_context(obj, map_name)
        texture_error = None
        if obj is not None:
            image, texture_error = self._diffuse_preview(obj)
            if image is not None:
                painter.save()
                painter.setOpacity(0.88)
                painter.drawImage(QRectF(x0, y0, x1 - x0, y1 - y0), image)
                painter.restore()
                role = self.window.material_map_role.currentData() if hasattr(self.window, "material_map_role") else "diffuse"
                if role and role != "diffuse":
                    painter.setPen(QColor(220, 231, 235))
                    painter.drawText(12, 22, f"Raw {role} map image (inspection only; not material shading)")
        painter.setPen(QPen(QColor(46, 64, 73), 1))
        for step in range(5):
            value = step / 4
            painter.drawLine(self._screen_point((value, 0)), self._screen_point((value, 1)))
            painter.drawLine(self._screen_point((0, value)), self._screen_point((1, value)))
        painter.setPen(QPen(QColor(55, 194, 177), 2))
        painter.drawRect(int(x0), int(y0), int(x1 - x0), int(y1 - y0))
        if obj is None or uv_faces is None:
            painter.setPen(QColor(166, 185, 195))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Select a mesh with an active UV map")
            return
        selected = self.selected_uv_faces
        total_loops = sum(len(face) for face in uv_faces)
        preview_limited = total_loops > 100_000
        face_indices = sorted(selected) if preview_limited else range(len(uv_faces))
        drawn_loops = 0
        if texture_error:
            painter.setPen(QColor(255, 190, 86))
            painter.drawText(12, 22, texture_error)
        for face_index in face_indices:
            uv_face = uv_faces[face_index]
            if preview_limited and drawn_loops + len(uv_face) > 100_000:
                break
            drawn_loops += len(uv_face)
            points = [self._screen_point(
                self._transformed_uv(uv, self._transform_drag["center"],
                                    self._transform_drag["scale"],
                                    self._transform_drag["rotation_degrees"],
                                    self._transform_drag["offset"])
                if self._transform_drag and face_index in selected else uv
            ) for uv in uv_face]
            active = face_index in selected
            painter.setPen(QPen(QColor(52, 195, 177) if active else QColor(103, 122, 132), 2 if active else 1))
            painter.drawPolygon(QPolygonF(points))
            for corner_index, uv in enumerate(uv_face):
                key = (obj.id, map_name, face_index, corner_index)
                display_uv = self._preview_uv if self._drag == key and self._preview_uv else uv
                if self._transform_drag and face_index in selected:
                    display_uv = self._transformed_uv(
                        uv, self._transform_drag["center"], self._transform_drag["scale"],
                        self._transform_drag["rotation_degrees"], self._transform_drag["offset"],
                    )
                point = self._screen_point(display_uv)
                chosen = key == self.selected_corner
                painter.setBrush(QColor(255, 190, 86) if chosen else
                                 QColor(82, 220, 200) if active else QColor(163, 181, 189))
                painter.setPen(QPen(QColor(14, 21, 28), 1))
                radius = 4.5 if chosen else 3.0
                painter.drawEllipse(point, radius, radius)
        if selected:
            center = self._uv_selection_center(uv_faces, selected)
            if center is not None:
                origin = self._screen_point(center)
                painter.setPen(QPen(QColor("#40d8c4"), 2))
                painter.setBrush(QColor("#40d8c4"))
                if self.tool == "move":
                    painter.drawLine(origin, QPointF(origin.x() + 42, origin.y()))
                    painter.drawLine(origin, QPointF(origin.x(), origin.y() - 42))
                    painter.drawEllipse(QPointF(origin.x() + 42, origin.y()), 4, 4)
                    painter.drawEllipse(QPointF(origin.x(), origin.y() - 42), 4, 4)
                elif self.tool == "rotate":
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawEllipse(origin, 34, 34)
                elif self.tool == "scale":
                    painter.drawRect(QRectF(origin.x() + 30, origin.y() - 5, 10, 10))
                    painter.drawRect(QRectF(origin.x() - 5, origin.y() - 40, 10, 10))
                painter.setPen(QColor(188, 198, 205))
                painter.drawText(12, 42 if texture_error else 22,
                                 f"{len(selected)} UV polygon(s) selected · {self.tool.title()} tool")
        else:
            painter.setPen(QColor(188, 198, 205))
            painter.drawText(12, 42 if texture_error else 22,
                             "Select UV polygons here; use the toolbar to move, rotate, or scale them")
        if selected and preview_limited:
            painter.setPen(QColor(255, 190, 86))
            painter.drawText(12, 42 if texture_error else 22,
                             "Large map: showing selected UVs up to 100,000 corners; edits still affect the full selection")

    def mousePressEvent(self, event):  # noqa: N802
        if event.button() == Qt.MouseButton.MiddleButton:
            self._pan_start = (event.position(), QPointF(self.pan))
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        obj, map_name, uv_faces = self._active_uv()
        self._sync_selection_context(obj, map_name)
        if obj is None or uv_faces is None:
            self.window.statusBar().showMessage("Select a mesh with a UV map first", 4000)
            return
        cursor = event.position()
        if self.tool != "select":
            hit = self._face_at(uv_faces, cursor)
            if not self.selected_uv_faces or (hit is not None and hit not in self.selected_uv_faces):
                self.window.statusBar().showMessage("Select UV polygons before using the transform gizmo", 4000)
                return
            if self._start_uv_transform(obj, map_name, uv_faces, cursor):
                self.update()
            return
        additive = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        hit_face = self._face_at(uv_faces, cursor)
        previous_selection = set(self.selected_uv_faces)
        if additive:
            if hit_face is not None:
                if hit_face in self.selected_uv_faces:
                    self.selected_uv_faces.remove(hit_face)
                else:
                    self.selected_uv_faces.add(hit_face)
        elif hit_face is None:
            self.selected_uv_faces.clear()
        elif hit_face not in self.selected_uv_faces:
            self.selected_uv_faces = {hit_face}
        if self.selected_uv_faces != previous_selection or hit_face is not None:
            self.window.scene.set_component_selection(
                obj.id, "face", sorted(self.selected_uv_faces),
            )
            self.window.mark_dirty()
            self.window.refresh_scene()
        selected_faces = self.selected_uv_faces
        self.selected_corner = None
        nearest, nearest_distance = None, 15.0
        for face_index in selected_faces:
            if not 0 <= face_index < len(uv_faces):
                continue
            for corner_index, uv in enumerate(uv_faces[face_index]):
                point = self._screen_point(uv)
                distance = math.hypot(point.x() - cursor.x(), point.y() - cursor.y())
                if distance < nearest_distance:
                    nearest_distance = distance
                    nearest = (obj.id, map_name, face_index, corner_index, uv)
        if nearest is None:
            self.update()
            return
        object_id, map_name, face_index, corner_index, uv = nearest
        self.selected_corner = self._drag = (object_id, map_name, face_index, corner_index)
        self._preview_uv = uv
        self.update()

    def mouseMoveEvent(self, event):  # noqa: N802
        if self._pan_start is not None:
            start, initial = self._pan_start
            point = event.position()
            self.pan = QPointF(initial.x() + point.x() - start.x(), initial.y() + point.y() - start.y())
            self.update()
        elif self._transform_drag is not None:
            point_uv = self._uv_point(event.position())
            drag = self._transform_drag
            if self.tool == "move":
                start = drag["start_uv"]
                offset = (point_uv[0] - start[0], point_uv[1] - start[1])
                drag["offset"] = (
                    0.0 if drag["move_axis"] == "v" else offset[0],
                    0.0 if drag["move_axis"] == "u" else offset[1],
                )
            elif self.tool == "rotate":
                angle = math.atan2(point_uv[1] - drag["center"][1], point_uv[0] - drag["center"][0])
                drag["rotation_degrees"] = math.degrees(angle - drag["start_angle"])
            elif self.tool == "scale":
                radius = math.dist(point_uv, drag["center"])
                factor = min(100.0, max(0.001, radius / drag["start_radius"]))
                drag["scale"] = (factor, factor)
            self.update()
        elif self._drag is not None:
            self._preview_uv = self._uv_point(event.position())
            self.update()

    def mouseReleaseEvent(self, event):  # noqa: N802
        if event.button() == Qt.MouseButton.MiddleButton:
            self._pan_start = None
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self._transform_drag is not None:
            drag = self._transform_drag
            self._transform_drag = None
            changed = (drag["scale"] != (1.0, 1.0) or abs(drag["rotation_degrees"]) > 1e-8
                       or any(abs(value) > 1e-10 for value in drag["offset"]))
            if changed:
                self.window._run("transform_uv_faces", {
                    "object_id": drag["object_id"], "map_name": drag["map_name"],
                    "face_indices": drag["face_indices"], "scale": drag["scale"],
                    "rotation_degrees": drag["rotation_degrees"], "offset": drag["offset"],
                    "center": drag["center"],
                })
            self.update()
            return
        if self._drag is None:
            self.update()
            return
        object_id, map_name, face_index, corner_index = self._drag
        uv = self._preview_uv
        self._drag = self._preview_uv = None
        obj = self.window.scene.objects.get(object_id)
        if uv is not None and obj is not None and map_name in obj.mesh.uv_maps:
            old = obj.mesh.uv_maps[map_name][face_index][corner_index]
            if any(abs(old[axis] - uv[axis]) > 1e-10 for axis in range(2)):
                self.window._run("set_uv_corner", {
                    "object_id": object_id, "map_name": map_name,
                    "face_index": face_index, "corner_index": corner_index,
                    "coordinate": uv,
                })
        self.update()

    def keyPressEvent(self, event):  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self._drag = self._transform_drag = None
            self._preview_uv = None
            self.update()
            event.accept()
            return
        super().keyPressEvent(event)

    def wheelEvent(self, event):  # noqa: N802
        factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        self.zoom = min(8.0, max(.2, self.zoom * factor))
        self.update()


class _ButtonGrid(QGridLayout):
    """Rows of equal-width buttons, so narrow panels do not cut off their labels."""

    def __init__(self, columns: int):
        super().__init__()
        self._columns = columns

    def append(self, button: QWidget):
        row, column = divmod(self.count(), self._columns)
        self.addWidget(button, row, column)


class NexusMainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        if sys.platform == "win32":
            self._extend_into_title_bar()
        # Child size hints must not prevent restoring narrow user workspaces.
        self.setMinimumSize(580, 480)
        self.setWindowTitle("Nexus Studio — 3D Modeling")
        self.resize(1500, 940)
        self.log_directory = Path(QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppDataLocation
        )) / "logs"
        self.scene = Scene()
        self.engine = OperationEngine(self.scene)
        self.project_path: Path | None = None
        self.project_id: str | None = None
        self.created_at: str | None = None
        self._project_assets: dict[str, bytes] = {}
        self._project_media_types: dict[str, str] = {}
        self._source_documents: list[SourceDocument] = []
        self._live_mesh_client: LiveMeshClient | None = None
        self._read_only_assets = False
        self.dirty = False
        self._suspend_refresh = False
        self._last_generated_create_name = "Object"
        # Copy missing settings from the former product key, retaining the old
        # group so a downgrade or rollback cannot lose user preferences.
        old_settings = QSettings("Aurora Systems", "Aurora Nexus")
        new_settings = QSettings("Aurora Systems", "Nexus Studio")
        copy_missing_settings(old_settings, new_settings)
        self.settings = Preferences(new_settings)
        recovery_root = Path(QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppDataLocation
        )) / "AutoRecovery"
        self.auto_recovery_store = AutoRecoveryStore(
            recovery_root,
            retention=int(self.settings.value("standalone/auto_recovery_retention", 5)),
        )
        self.layout = self._load_saved_viewport_layout()
        self.display_unit = str(self.settings.value(
            "standalone/display_unit",
            self.settings.value("standalone/default_display_unit", "m"),
        ))
        if self.display_unit not in {"m", "cm", "in"}:
            self.display_unit = "m"
        self._scene_generation = 0
        self._move_drag = None
        self._weight_paint_enabled = False
        self._weight_stroke = None
        self._weight_preview_generation = 0
        self._weight_visualization_enabled = False
        self._fit_visualization_enabled = False
        self._fit_report_generation = None
        self._weight_transfer_preview = None
        self._clothing_geometry_preview = None
        self._viewer_morph_reference_preview: ViewerReferencePreview | ViewerReferenceAssemblyPreview | None = None
        self._viewer_morph_reference_viewports: dict[str, ViewportState] = {}
        self._viewer_reference_assembly_visibility = {
            "avatar_head.llm": True, "avatar_hair.llm": True,
            "avatar_eyelashes.llm": True, "avatar_upper_body.llm": True,
            "avatar_lower_body.llm": True, "avatar_skirt.llm": True,
        }
        self._viewer_reference_eye_visibility = {"left": True, "right": True}
        self._viewer_reference_extra_morph_weights: dict[str, float] = {}
        self._weight_transfer_worker = None
        self._weight_transfer_progress_dialog = None
        self._weight_locked_bone_ids = set()
        self._weight_clipboard = None
        self._weight_mirror_bone_pairs = {}
        self._weight_occlusion_cache = VisibilityTreeCache()
        self._weight_occlusion_pool = QThreadPool(self)
        self._weight_occlusion_pool.setMaxThreadCount(1)
        self._weight_occlusion_worker = None
        self._weight_occlusion_pending = None
        self._weight_occlusion_progress_dialog = None
        self._weight_stroke_worker = None
        self._quick_tool_actions = {}
        self.alice_service = AliceService()
        alice_auth_root = Path(QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppDataLocation
        )) / "ChatGPT"
        self._chatgpt_provider = ChatGPTWorkspaceProvider(alice_auth_root)
        self.alice_service.register_provider(self._chatgpt_provider)
        self.alice_service.select_provider(self._chatgpt_provider.provider_id)
        self._alice_pool = QThreadPool(self)
        self._alice_pool.setMaxThreadCount(1)
        self._alice_request_worker = None
        self._alice_cancel_event: threading.Event | None = None
        self._alice_pending_generation: int | None = None
        self._alice_pending_proposal: AliceProposal | None = None
        self._alice_auth_worker = None
        self._alice_auth_cancel_event: threading.Event | None = None
        self._alice_auth_dialog = None
        self._alice_auth_status = None
        self._graphics_details_logged = False
        self._gpu_geometry_cache = {}
        # QOpenGLWidget contexts inside this top-level window share OpenGL
        # resources. Keep one set of scene buffers for all viewport canvases;
        # only grids and shader programs remain per viewport.
        self._gpu_shared_buffers = {}
        self._gpu_texture_cache = {}
        self._gpu_texture_cache_sizes = {}
        self._gpu_texture_cache_bytes = 0
        self._gpu_texture_errors = {}
        self._cpu_texture_cache = {}
        self._cpu_texture_cache_sizes = {}
        self._cpu_texture_cache_bytes = 0
        self._cpu_texture_errors = {}
        self._canvases = {state.viewport_id: ViewportCanvas(self, state) for state in self.layout.viewports}
        self._build_viewport_center()
        self._build_scene_explorer()
        self._build_command_panel()
        self._build_uv_editor()
        self._build_alice_panel()
        self._build_menus()
        self._build_quick_access_toolbar()
        self.resizeDocks([self.command_dock], [300], Qt.Orientation.Horizontal)
        self._default_workspace_state = self.saveState(1)
        self._live_mesh_pool = QThreadPool(self)
        self._live_mesh_pool.setMaxThreadCount(1)
        self._live_mesh_build_generation = 0
        self._live_mesh_build_busy = False
        self._live_mesh_manual_pending = False
        self._live_mesh_snapshot_error: str | None = None
        self._live_mesh_build_worker: _LiveMeshBuildWorker | None = None
        self._live_mesh_build_timer = QTimer(self)
        self._live_mesh_build_timer.setSingleShot(True)
        self._live_mesh_build_timer.setInterval(400)
        self._live_mesh_build_timer.timeout.connect(self._start_live_mesh_snapshot_build)
        self._live_mesh_status_timer = QTimer(self)
        self._live_mesh_status_timer.timeout.connect(self._refresh_live_mesh_status)
        self._live_mesh_status_timer.start(500)
        self._animation_timer = QTimer(self)
        self._animation_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._animation_timer.timeout.connect(self._advance_animation_playback)
        self._animation_preview_state = None
        self._animation_preview_clip_id = None
        self._auto_recovery_pool = QThreadPool(self)
        self._auto_recovery_pool.setMaxThreadCount(1)
        self._import_pool = QThreadPool(self)
        self._import_pool.setMaxThreadCount(1)
        self._export_pool = QThreadPool(self)
        self._export_pool.setMaxThreadCount(1)
        self._export_worker = None
        self._export_progress = None
        self._auto_recovery_worker = None
        self._auto_recovery_busy = False
        self._auto_recovery_timer = QTimer(self)
        self._auto_recovery_timer.timeout.connect(self._create_auto_recovery_snapshot)
        self._configure_recovery_timer()
        self._apply_display_unit_ranges()
        self.setStyleSheet(_STYLE)
        self.dirty = False
        self.statusBar().showMessage("Nexus standalone core • no Blender runtime", 5000)
        self.update_status()
        self.refresh_scene()
        self._update_window_title()
        self._session_restoring = True
        self._session_save_timer = QTimer(self)
        self._session_save_timer.setSingleShot(True)
        self._session_save_timer.setInterval(500)
        self._session_save_timer.timeout.connect(self._save_application_session)
        for dock in self._docks.values():
            dock.installEventFilter(self)
            dock.visibilityChanged.connect(lambda _visible: self._schedule_session_save())
            dock.topLevelChanged.connect(lambda _floating: self._schedule_session_save())
            dock.dockLocationChanged.connect(lambda _area: self._schedule_session_save())
        self.command_tabs.currentChanged.connect(lambda _index: self._schedule_session_save())
        self._pending_tab_scroll: dict[str, int] = {}
        self.command_tabs.currentChanged.connect(
            lambda _index: QTimer.singleShot(0, self, self._apply_pending_tab_scroll))
        for section in self._command_sections().values():
            section.toggle.toggled.connect(lambda _expanded: self._schedule_session_save())
        self._restore_application_session()
        self._session_restoring = False

    def _load_saved_viewport_layout(self) -> ViewportLayout:
        raw = self.settings.value("standalone/viewport_layout", "")
        if isinstance(raw, str) and raw:
            try:
                return ViewportLayout.from_dict(json.loads(raw))
            except (ValueError, TypeError, json.JSONDecodeError):
                pass
        return ViewportLayout()

    def _restore_application_session(self):
        geometry = self.settings.value("standalone/window_geometry")
        if isinstance(geometry, QByteArray) and geometry:
            self.restoreGeometry(geometry)
            self._restore_normal_rect()
        state = self.settings.value("standalone/window_state")
        if isinstance(state, QByteArray) and state:
            self.restoreState(state, 1)
        self._ensure_window_visible()
        try:
            index = int(self.settings.value("standalone/command_tab", 0))
            if 0 <= index < self.command_tabs.count():
                self.command_tabs.setCurrentIndex(index)
        except (TypeError, ValueError):
            pass
        mode = str(self.settings.value("standalone/transform_tool", "select"))
        self._set_transform_tool(mode if mode in {"select", "move", "rotate", "scale"} else "select")
        selection_mode = str(self.settings.value("standalone/selection_mode", "object"))
        selection_index = self.selection_mode.findData(selection_mode)
        if selection_index >= 0:
            self.selection_mode.setCurrentIndex(selection_index)
        self.snap_toggle.setChecked(self.settings.value("standalone/snap_enabled", False, type=bool))
        try:
            self.snap_spacing.setValue(float(self.settings.value("standalone/snap_spacing", 0.25)))
        except (TypeError, ValueError):
            self.snap_spacing.setValue(0.25)
        self._restore_last_used_controls()
        self._restore_command_panel()
        self._sync_active_view_control()

    def _saved_normal_rect(self) -> QRect | None:
        try:
            values = json.loads(self.settings.value("standalone/window_normal_rect", "") or "null")
        except (ValueError, TypeError):
            return None
        if (not isinstance(values, list) or len(values) != 4
                or any(type(value) is not int or abs(value) > 100_000 for value in values)):
            return None
        rect = QRect(*values)
        return rect if rect.isValid() else None

    def _restore_normal_rect(self):
        """Undo Qt shrinking the un-maximized size of a window with a painted title bar."""
        rect = self._saved_normal_rect()
        if rect is None or not self.isMaximized():
            return
        self.setWindowState(Qt.WindowState.WindowNoState)
        self.setGeometry(rect)
        self.setWindowState(Qt.WindowState.WindowMaximized)

    def _command_sections(self) -> dict[str, CollapsibleSection]:
        """Map "tab/section" titles to the sections of every command tab."""
        return {
            f"{self.command_tabs.tabText(index)}/{section.toggle.text()}": section
            for index in range(self.command_tabs.count())
            for section in self.command_tabs.widget(index).findChildren(CollapsibleSection)
        }

    def _restore_command_panel(self):
        try:
            saved = json.loads(self.settings.value("standalone/command_panel", "") or "{}")
        except (ValueError, TypeError):
            return
        if not isinstance(saved, dict):
            return
        expanded, scroll = saved.get("expanded"), saved.get("scroll")
        if isinstance(expanded, dict):
            for key, section in self._command_sections().items():
                if type(expanded.get(key)) is bool:
                    section.toggle.setChecked(expanded[key])
        if isinstance(scroll, dict):
            self._pending_tab_scroll = {
                key: value for key, value in scroll.items() if type(value) is int and value > 0}

    def _apply_pending_tab_scroll(self):
        """Scroll a tab back once it is on screen, when its real height is known."""
        if not self.isVisible():
            return
        value = self._pending_tab_scroll.pop(
            self.command_tabs.tabText(self.command_tabs.currentIndex()), None)
        if value is not None:
            self.command_tabs.currentWidget().verticalScrollBar().setValue(value)

    def _command_panel_state(self) -> dict:
        return {
            "expanded": {key: section.expanded for key, section in self._command_sections().items()},
            "scroll": {
                title: self._pending_tab_scroll.get(
                    title, self.command_tabs.widget(index).verticalScrollBar().value())
                for index in range(self.command_tabs.count())
                for title in (self.command_tabs.tabText(index),)
            },
        }

    def _extend_into_title_bar(self):
        """Let the window paint its title bar; Windows keeps the title and buttons."""
        self.setWindowFlag(Qt.WindowType.ExpandedClientAreaHint, True)
        self.setWindowFlag(Qt.WindowType.NoTitleBarBackgroundHint, True)

    def paintEvent(self, event):  # noqa: N802
        super().paintEvent(event)
        handle = self.windowHandle()
        height = handle.safeAreaMargins().top() if handle is not None else 0
        if height <= 0:
            return
        gradient = QLinearGradient(0, 0, self.width(), 0)
        for position, color in _TITLE_BAR_COLORS:
            gradient.setColorAt(position, QColor(color))
        painter = QPainter(self)
        painter.fillRect(QRect(0, 0, self.width(), height), gradient)
        painter.end()

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        QTimer.singleShot(0, self, self._apply_pending_tab_scroll)

    def _ensure_window_visible(self):
        screens = QApplication.screens()
        if not screens:
            return
        frame = self.frameGeometry()
        for screen in screens:
            visible = frame.intersected(screen.availableGeometry())
            if visible.width() >= min(160, frame.width()) and visible.height() >= 48:
                return
        screen = QApplication.primaryScreen() or screens[0]
        area = screen.availableGeometry()
        self.resize(min(max(self.minimumWidth(), self.width()), area.width()),
                    min(max(self.minimumHeight(), self.height()), area.height()))
        frame = self.frameGeometry()
        frame.moveCenter(area.center())
        self.move(frame.topLeft())

    def _schedule_session_save(self):
        timer = getattr(self, "_session_save_timer", None)
        if timer is not None and not getattr(self, "_session_restoring", False):
            timer.start()

    def _save_application_session(self):
        if getattr(self, "_session_restoring", False):
            return
        self.settings.setValue("standalone/window_geometry", self.saveGeometry())
        resized = bool(self.windowState() & (Qt.WindowState.WindowMaximized | Qt.WindowState.WindowFullScreen
                                             | Qt.WindowState.WindowMinimized))
        if not resized or self._saved_normal_rect() is None:
            rect = self.normalGeometry() if resized else self.geometry()
            self.settings.setValue("standalone/window_normal_rect", json.dumps(list(rect.getRect())))
        self.settings.setValue("standalone/window_state", self.saveState(1))
        self.settings.setValue("standalone/command_tab", self.command_tabs.currentIndex())
        self.settings.setValue(
            "standalone/command_panel", json.dumps(self._command_panel_state(), separators=(",", ":")))
        self.settings.setValue("standalone/transform_tool", self.transform_tool.currentData() or "select")
        self.settings.setValue("standalone/selection_mode", self.selection_mode.currentData() or "object")
        self.settings.setValue("standalone/snap_enabled", self.snap_toggle.isChecked())
        self.settings.setValue("standalone/snap_spacing", self.snap_spacing.value())
        controls = {}
        for key, widget in self._last_used_controls().items():
            if isinstance(widget, QLineEdit):
                controls[key] = widget.text()
            elif isinstance(widget, QComboBox):
                controls[key] = widget.currentData()
            elif isinstance(widget, QCheckBox):
                controls[key] = widget.isChecked()
            elif isinstance(widget, (QDoubleSpinBox, QSpinBox)):
                controls[key] = widget.value()
        self.settings.setValue("standalone/last_used_controls", json.dumps(controls, separators=(",", ":")))
        self.settings.setValue(
            "standalone/viewport_layout", json.dumps(self.layout.to_dict(), separators=(",", ":"))
        )
        self.settings.sync()

    def _last_used_controls(self):
        controls = {
            "create/name": self.create_name,
            "line/radius": self.line_radius,
            "line/sides": self.line_sides,
            "text/content": self.text_content,
            "text/name": self.text_object_name,
            "text/font": self.font_path,
            "text/height": self.text_height,
            "text/depth": self.text_depth,
            "modifier/type": self.modifier_type,
            "modifier/axis": self.modifier_axis,
            "modifier/mirror_merge": self.modifier_mirror_merge,
            "modifier/bevel_width": self.modifier_bevel_width,
            "modifier/bevel_segments": self.modifier_bevel_segments,
            "modifier/shell_thickness": self.modifier_shell_thickness,
            "modifier/subdivision_levels": self.modifier_subdivision_levels,
        }
        controls.update({f"create/dimension_{axis.lower()}": field
                         for axis, field in zip("XYZ", self.dimensions)})
        controls.update({f"line/start_{axis.lower()}": field
                         for axis, field in zip("XYZ", self.line_start)})
        controls.update({f"line/end_{axis.lower()}": field
                         for axis, field in zip("XYZ", self.line_end)})
        return controls

    def _restore_last_used_controls(self):
        raw = self.settings.value("standalone/last_used_controls", "")
        if not isinstance(raw, str) or not raw:
            return
        try:
            values = json.loads(raw)
        except (ValueError, TypeError, json.JSONDecodeError):
            return
        if not isinstance(values, dict):
            return
        for key, widget in self._last_used_controls().items():
            value = values.get(key)
            if isinstance(widget, QLineEdit) and isinstance(value, str):
                widget.setText(value)
            elif isinstance(widget, QComboBox):
                index = widget.findData(value)
                if index >= 0:
                    widget.setCurrentIndex(index)
            elif isinstance(widget, (QDoubleSpinBox, QSpinBox)):
                if (isinstance(value, (int, float)) and not isinstance(value, bool)
                        and math.isfinite(float(value))):
                    widget.setValue(value)
            elif isinstance(widget, QCheckBox) and type(value) is bool:
                widget.setChecked(value)

    def eventFilter(self, watched, event):  # noqa: N802
        if (event.type() == QEvent.Type.Resize
                and watched in getattr(self, "_docks", {}).values()):
            self._schedule_session_save()
        return super().eventFilter(watched, event)

    def resizeEvent(self, event):  # noqa: N802
        self._schedule_session_save()
        super().resizeEvent(event)

    def moveEvent(self, event):  # noqa: N802
        self._schedule_session_save()
        super().moveEvent(event)

    def _gpu_geometry_for(self, viewport: ViewportState):
        selection_signature = (
            tuple(sorted(self.scene.selected_object_ids)), self.scene.active_object_id,
            self.scene.selection_mode, self.scene.component_object_id,
            tuple(sorted(self.scene.selected_face_indices)),
            tuple(sorted(self.scene.selected_vertex_indices)),
        )
        # Solid and material shading use the same position/normal/color streams;
        # lighting is a shader uniform, so do not duplicate their CPU/GPU cache.
        geometry_style = "wireframe" if viewport.shading == "wireframe" else "surface"
        transfer_view = self._active_transfer_weight_visualization()
        weight_view = transfer_view[:2] if transfer_view is not None else self._active_weight_visualization()
        fit_view = self._active_fit_visualization()
        weight_values = (transfer_view[2] if transfer_view is not None else
                         (self._weight_stroke.get("preview_values")
                          if self._weight_stroke and weight_view
                          and self._weight_stroke["object_id"] == weight_view[0] else None))
        key = (self._scene_generation, geometry_style, viewport.overlays_visible, selection_signature,
               weight_view, fit_view, self._weight_preview_generation)
        geometry = self._gpu_geometry_cache.pop(key, None)
        if geometry is None:
            for old_key in tuple(self._gpu_geometry_cache):
                if old_key[0] != key[0]:
                    self._gpu_geometry_cache.pop(old_key)
            # Project loading and scene-edit transactions validate the model.
            # Avoid walking every vertex/face/UV again on the interactive
            # render path, especially when several viewport styles are active.
            geometry = build_mesh_geometry(
                self.scene, viewport, validate_scene=False, assets=self._project_assets,
                weight_visualization=weight_view, weight_values=weight_values,
                fit_visualization=fit_view,
            )
        self._gpu_geometry_cache[key] = geometry
        while len(self._gpu_geometry_cache) > 4:
            self._gpu_geometry_cache.pop(next(iter(self._gpu_geometry_cache)))
        return key, geometry

    def _active_weight_visualization(self):
        if not self._weight_visualization_enabled or not hasattr(self, "rig_bone_combo"):
            return None
        object_id = self.scene.active_object_id
        obj = self.scene.objects.get(object_id) if object_id else None
        bone_id = self.rig_bone_combo.currentData()
        if obj is None or obj.skin_binding is None or not bone_id:
            return None
        try:
            self.scene._require_editable_skin_binding(obj)
        except ValueError:
            return None
        return obj.id, bone_id

    def _active_transfer_weight_visualization(self):
        pending = self._weight_transfer_preview
        if (pending is None or not self.weight_transfer_heatmap_toggle.isChecked()
                or not hasattr(self, "rig_bone_combo")):
            return None
        preview, _parameters = pending
        if self.scene.active_object_id != preview.target_id:
            return None
        rig = self.scene.skeletons.get(preview.skeleton_id)
        bone_id = self.rig_bone_combo.currentData()
        if rig is None or not bone_id or not any(bone.id == bone_id for bone in rig.bones):
            return None
        values = {index: row.get(bone_id, 0.0) for index, row in preview.vertex_weights.items()}
        return preview.target_id, bone_id, values

    def _active_detached_mesh_preview(self):
        fit = getattr(self, "_clothing_geometry_preview", None)
        if fit is not None and self.scene.active_object_id == fit.garment_id:
            try:
                if _fit_fingerprint(self.scene, fit.garment_id, fit.reference_body_id) == fit.fingerprint:
                    states = fit.comparison.proposed_states if fit.comparison is not None else None
                    return fit.garment_id, fit.proposed_vertices, (53, 220, 203), states
            except (ValueError, KeyError, TypeError):
                pass
        pending = self._weight_transfer_preview
        if pending is None or not self.weight_transfer_deformation_toggle.isChecked():
            return None
        preview, _parameters = pending
        target = self.scene.objects.get(preview.target_id)
        if (self.scene.active_object_id != preview.target_id or target is None or target.mesh is None
                or not preview.proposed_vertices
                or len(preview.proposed_vertices) != len(target.mesh.vertices)):
            return None
        return preview.target_id, preview.proposed_vertices, (255, 166, 64), None

    def _viewer_reference_viewport(self, viewport_id: str) -> ViewportState | None:
        if self._viewer_morph_reference_preview is None:
            return None
        return self._viewer_morph_reference_viewports.get(viewport_id)

    def _focus_viewer_reference_mesh(self, mesh_name: str):
        mesh = pinned_viewer_mesh(pinned_viewer_reference_base_name(mesh_name))
        minimum = tuple(min(vertex[axis] for vertex in mesh.positions) for axis in range(3))
        maximum = tuple(max(vertex[axis] for vertex in mesh.positions) for axis in range(3))
        target = tuple((minimum[axis] + maximum[axis]) * 0.5 for axis in range(3))
        for state in self._viewer_morph_reference_viewports.values():
            state.target = target
            state.distance = 3.0

    def _focus_viewer_reference_assembly(self, preview: ViewerReferenceAssemblyPreview):
        positions = tuple(position for part in preview.parts for position in part.positions)
        minimum = tuple(min(vertex[axis] for vertex in positions) for axis in range(3))
        maximum = tuple(max(vertex[axis] for vertex in positions) for axis in range(3))
        target = tuple((minimum[axis] + maximum[axis]) * 0.5 for axis in range(3))
        for state in self._viewer_morph_reference_viewports.values():
            state.target = target
            state.distance = 3.0

    def _refresh_viewer_reference_assembly_controls(self):
        if not hasattr(self, "viewer_reference_assembly_visibility_controls"):
            return
        selected_name = self.viewer_reference_mesh_selector.currentData()
        if selected_name is None:
            return
        lod = pinned_viewer_reference_lod_number(selected_name)
        available = pinned_viewer_reference_assembly_meshes(lod)
        available_names = {item.file_name for item in available}
        for mesh_name, control in self.viewer_reference_assembly_visibility_controls.items():
            enabled = mesh_name in available_names
            control.setEnabled(enabled)
            blocker = QSignalBlocker(control)
            control.setChecked(bool(self._viewer_reference_assembly_visibility[mesh_name]))
            del blocker
        eye_available = lod == 0
        for side, control in getattr(self, "viewer_reference_eye_visibility_controls", {}).items():
            control.setEnabled(eye_available)
            blocker = QSignalBlocker(control)
            control.setChecked(bool(self._viewer_reference_eye_visibility[side]))
            del blocker
        labels = ", ".join(item.file_name.removeprefix("avatar_").removesuffix(".llm")
                            for item in available)
        self.viewer_reference_assembly_visibility_status.setText(
            f"LOD {lod}: {labels}; eyes {'available' if eye_available else 'excluded'}"
        )

    def _set_viewer_reference_assembly_visibility(self, mesh_name: str, visible: bool):
        if mesh_name not in self._viewer_reference_assembly_visibility:
            return
        if not visible and isinstance(self._viewer_morph_reference_preview,
                                      ViewerReferenceAssemblyPreview):
            lod = self._viewer_morph_reference_preview.lod
            remaining = [
                item.file_name for item in pinned_viewer_reference_assembly_meshes(lod)
                if item.file_name != mesh_name and self._viewer_reference_assembly_visibility.get(
                    pinned_viewer_reference_base_name(item.file_name), True
                )
            ]
            if not remaining:
                control = self.viewer_reference_assembly_visibility_controls[mesh_name]
                blocker = QSignalBlocker(control)
                control.setChecked(True)
                del blocker
                self.statusBar().showMessage(
                    "Keep at least one weighted reference part visible in the assembly.", 4500,
                )
                return
        self._viewer_reference_assembly_visibility[mesh_name] = bool(visible)
        self._update_viewer_morph_reference_preview()

    def _set_viewer_reference_eye_visibility(self, side: str, visible: bool):
        if side not in self._viewer_reference_eye_visibility:
            return
        self._viewer_reference_eye_visibility[side] = bool(visible)
        self._update_viewer_morph_reference_preview()

    def _build_viewer_reference_assembly(self) -> ViewerReferenceAssemblyPreview:
        selected_mesh = self.viewer_reference_mesh_selector.currentData()
        lod = pinned_viewer_reference_lod_number(selected_mesh)
        available = pinned_viewer_reference_assembly_meshes(lod)
        visible_names = tuple(
            item.file_name for item in available
            if self._viewer_reference_assembly_visibility.get(
                pinned_viewer_reference_base_name(item.file_name), True
            )
        )
        if not visible_names:
            raise ValueError("Enable at least one weighted reference part for the assembly")
        rig = self._active_shape_rig()
        generated, excluded = {}, ()
        if self.viewer_reference_shape_drivers.isChecked() and rig is not None:
            _effective, report = evaluate_parameter_drivers(
                dict(rig.avatar_shape_values), rig.avatar_shape_sex,
                include_defaults=bool(rig.avatar_shape_xml_source_b64),
            )
            generated = report["generated"]
            excluded = tuple(report["unsupported_targets"])
        return build_viewer_reference_assembly_preview(
            lod, mesh_names=visible_names,
            morph_targets=self._viewer_reference_morph_targets(),
            driver_generated_weights=generated,
            driver_excluded_parameters=excluded,
            skin_neutral=self.viewer_reference_skin_neutral.isChecked(),
            eye_sides=(tuple(side for side, visible in self._viewer_reference_eye_visibility.items()
                             if visible) if lod == 0 else ()),
        )

    def _set_viewer_reference_morph_options(self, mesh_name: str, preferred_id: str | None = None):
        options = pinned_viewer_morph_options(mesh_name)
        if not options:
            raise ValueError(f"Pinned reference mesh has no supported morph payloads: {mesh_name}")
        blocker = QSignalBlocker(self.viewer_reference_morph_selector)
        self.viewer_reference_morph_selector.clear()
        for option in options:
            self.viewer_reference_morph_selector.addItem(
                f"{option.name} (ID {option.parameter_id})", option.parameter_id,
            )
        selected_id = preferred_id
        if selected_id is None or self.viewer_reference_morph_selector.findData(selected_id) < 0:
            selected_id = "20001" if mesh_name == "avatar_head.llm" else options[0].parameter_id
        index = self.viewer_reference_morph_selector.findData(selected_id)
        self.viewer_reference_morph_selector.setCurrentIndex(index)
        del blocker
        option = next(item for item in options if item.parameter_id == selected_id)
        blocker = QSignalBlocker(self.viewer_reference_morph_weight)
        self.viewer_reference_morph_weight.setRange(option.minimum, option.maximum)
        self.viewer_reference_morph_weight.setValue(option.default)
        del blocker
        if hasattr(self, "viewer_reference_extra_morph_table"):
            self._refresh_viewer_reference_extra_morphs(mesh_name)

    def _refresh_viewer_reference_extra_morphs(self, mesh_name: str | None = None):
        if mesh_name is None:
            mesh_name = self.viewer_reference_mesh_selector.currentData()
        options = pinned_viewer_morph_options(mesh_name)
        primary_id = str(self.viewer_reference_morph_selector.currentData())
        options_by_id = {item.parameter_id: item for item in options}
        primary_option = options_by_id.get(primary_id)
        seen_names = {primary_option.name} if primary_option is not None else set()
        valid_extras = {}
        for parameter_id, weight in self._viewer_reference_extra_morph_weights.items():
            option = options_by_id.get(parameter_id)
            if option is not None and option.name not in seen_names:
                valid_extras[parameter_id] = weight
                seen_names.add(option.name)
        self._viewer_reference_extra_morph_weights = valid_extras
        blocker = QSignalBlocker(self.viewer_reference_extra_morph_table)
        self.viewer_reference_extra_morph_table.setRowCount(0)
        for parameter_id, weight in self._viewer_reference_extra_morph_weights.items():
            option = options_by_id[parameter_id]
            row = self.viewer_reference_extra_morph_table.rowCount()
            self.viewer_reference_extra_morph_table.insertRow(row)
            item = QTableWidgetItem(f"{option.name} (ID {parameter_id})")
            item.setData(Qt.ItemDataRole.UserRole, parameter_id)
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.viewer_reference_extra_morph_table.setItem(row, 0, item)
            value = QDoubleSpinBox(self.viewer_reference_extra_morph_table)
            value.setDecimals(3)
            value.setRange(option.minimum, option.maximum)
            value.setValue(weight)
            value.valueChanged.connect(
                lambda updated, key=parameter_id: self._set_viewer_reference_extra_morph_weight(
                    key, updated,
                )
            )
            self.viewer_reference_extra_morph_table.setCellWidget(row, 1, value)
        del blocker
        selector_blocker = QSignalBlocker(self.viewer_reference_extra_morph_selector)
        self.viewer_reference_extra_morph_selector.clear()
        for option in options:
            if (option.parameter_id != primary_id
                    and option.parameter_id not in self._viewer_reference_extra_morph_weights
                    and option.name not in seen_names):
                self.viewer_reference_extra_morph_selector.addItem(
                    f"{option.name} (ID {option.parameter_id})", option.parameter_id,
                )
        del selector_blocker
        self.viewer_reference_extra_morph_remove.setEnabled(
            self.viewer_reference_extra_morph_table.rowCount() > 0
        )

    def _add_viewer_reference_extra_morph(self):
        parameter_id = str(self.viewer_reference_extra_morph_selector.currentData())
        mesh_name = self.viewer_reference_mesh_selector.currentData()
        option = next((item for item in pinned_viewer_morph_options(mesh_name)
                       if item.parameter_id == parameter_id), None)
        if option is None:
            return
        self._viewer_reference_extra_morph_weights[option.parameter_id] = option.default
        self._refresh_viewer_reference_extra_morphs(mesh_name)
        row = next((index for index in range(self.viewer_reference_extra_morph_table.rowCount())
                    if self.viewer_reference_extra_morph_table.item(index, 0).data(
                        Qt.ItemDataRole.UserRole) == option.parameter_id), -1)
        if row >= 0:
            self.viewer_reference_extra_morph_table.selectRow(row)
        self._update_viewer_morph_reference_preview()

    def _remove_viewer_reference_extra_morph(self):
        row = self.viewer_reference_extra_morph_table.currentRow()
        if row < 0:
            return
        item = self.viewer_reference_extra_morph_table.item(row, 0)
        if item is None:
            return
        self._viewer_reference_extra_morph_weights.pop(
            str(item.data(Qt.ItemDataRole.UserRole)), None,
        )
        self._refresh_viewer_reference_extra_morphs()
        self._update_viewer_morph_reference_preview()

    def _set_viewer_reference_extra_morph_weight(self, parameter_id: str, weight: float):
        if parameter_id not in self._viewer_reference_extra_morph_weights:
            return
        self._viewer_reference_extra_morph_weights[parameter_id] = float(weight)
        self._update_viewer_morph_reference_preview()

    def _viewer_reference_morph_targets(self):
        targets = [(str(self.viewer_reference_morph_selector.currentData()),
                    self.viewer_reference_morph_weight.value())]
        targets.extend(self._viewer_reference_extra_morph_weights.items())
        return tuple(targets)

    def _viewer_reference_driver_state(self):
        if not self.viewer_reference_shape_drivers.isChecked():
            return (), ()
        rig = self._active_shape_rig()
        if rig is None:
            return (), ()
        _effective, report = evaluate_parameter_drivers(
            dict(rig.avatar_shape_values), rig.avatar_shape_sex,
            include_defaults=bool(rig.avatar_shape_xml_source_b64),
        )
        manual_targets = self._viewer_reference_morph_targets()
        targets = resolve_viewer_driver_morph_targets(
            self.viewer_reference_mesh_selector.currentData(), report["generated"],
            manual_targets,
        )
        mesh_options = pinned_viewer_morph_options(self.viewer_reference_mesh_selector.currentData())
        options_by_id = {item.parameter_id: item for item in mesh_options}
        manual_ids = {str(parameter_id) for parameter_id, _weight in manual_targets}
        manual_names = {options_by_id[parameter_id].name for parameter_id in manual_ids
                        if parameter_id in options_by_id}
        accepted_ids = {parameter_id for parameter_id, _weight in targets}
        excluded = set(report["unsupported_targets"])
        for parameter_id in report["generated"]:
            option = options_by_id.get(str(parameter_id))
            if (str(parameter_id) in accepted_ids or str(parameter_id) in manual_ids
                    or (option is not None and option.name in manual_names)):
                continue
            excluded.add(str(parameter_id))
        return targets, tuple(sorted(excluded, key=int))

    def _refresh_viewer_driver_source_options(self):
        if not hasattr(self, "viewer_reference_driver_source_selector"):
            return
        mesh_name = self.viewer_reference_mesh_selector.currentData()
        rig = self._active_shape_rig()
        sex = rig.avatar_shape_sex if rig else self.avatar_shape_sex.currentData()
        options = pinned_viewer_driver_source_options(mesh_name, sex)
        previous_id = self.viewer_reference_driver_source_selector.currentData()
        blocker = QSignalBlocker(self.viewer_reference_driver_source_selector)
        self.viewer_reference_driver_source_selector.clear()
        for option in options:
            self.viewer_reference_driver_source_selector.addItem(
                f"{option.name} (ID {option.parameter_id})", option.parameter_id,
            )
        selected_id = previous_id if any(item.parameter_id == previous_id for item in options) else (
            options[0].parameter_id if options else None
        )
        self.viewer_reference_driver_source_selector.setCurrentIndex(
            self.viewer_reference_driver_source_selector.findData(selected_id)
        )
        del blocker
        self.viewer_reference_driver_source_value.setEnabled(bool(options and rig))
        self.viewer_reference_driver_source_selector.setEnabled(bool(options))
        stored_sources = [
            f"{option.name} (ID {option.parameter_id}) {rig.avatar_shape_values[option.parameter_id]:g}"
            for option in options
            if rig is not None and option.parameter_id in rig.avatar_shape_values
        ]
        self.viewer_reference_driver_source_status.setText(
            "Stored source values for this mesh: " + ("; ".join(stored_sources) or "none")
        )
        if not options:
            self.viewer_reference_driver_source_selector.setPlaceholderText(
                "No supported source for this mesh and sex"
            )
        if selected_id is None:
            self.viewer_reference_driver_source_value.setRange(0.0, 0.0)
            self.viewer_reference_driver_source_value.setValue(0.0)
            return
        self._set_viewer_driver_source_value(selected_id, options=options, rig=rig)

    def _set_viewer_driver_source_value(self, parameter_id, *, options=None, rig=None):
        active_rig = rig if rig is not None else self._active_shape_rig()
        if options is None:
            sex = active_rig.avatar_shape_sex if active_rig else self.avatar_shape_sex.currentData()
            options = pinned_viewer_driver_source_options(
                self.viewer_reference_mesh_selector.currentData(), sex,
            )
        option = next((item for item in options if item.parameter_id == parameter_id), None)
        if option is None:
            return
        active_rig = rig or self._active_shape_rig()
        value = (active_rig.avatar_shape_values.get(option.parameter_id, option.default)
                 if active_rig else option.default)
        blocker = QSignalBlocker(self.viewer_reference_driver_source_value)
        self.viewer_reference_driver_source_value.setRange(option.minimum, option.maximum)
        self.viewer_reference_driver_source_value.setValue(value)
        self.viewer_reference_driver_source_value.setToolTip(
            f"Pinned Viewer range {option.minimum:g} to {option.maximum:g}; "
            f"default {option.default:g}. Stored through the rig's normal shape operation."
        )
        del blocker

    def _select_viewer_driver_source(self, *_args):
        self._set_viewer_driver_source_value(
            self.viewer_reference_driver_source_selector.currentData(),
        )

    def _apply_viewer_driver_source_value(self, value: float):
        if self._avatar_shape_refreshing:
            return
        rig = self._active_shape_rig()
        parameter_id = self.viewer_reference_driver_source_selector.currentData()
        if rig is None or parameter_id is None:
            return
        options = pinned_viewer_driver_source_options(
            self.viewer_reference_mesh_selector.currentData(), rig.avatar_shape_sex,
        )
        option = next((item for item in options if item.parameter_id == parameter_id), None)
        if option is None:
            return
        values = dict(rig.avatar_shape_values)
        if math.isclose(value, option.default, abs_tol=1e-9):
            values.pop(option.parameter_id, None)
        else:
            values[option.parameter_id] = float(value)
        self._commit_avatar_shape(values, rig.avatar_shape_sex)

    @staticmethod
    def _viewer_reference_morph_summary(preview: ViewerReferencePreview) -> str:
        if not preview.morph_parameters:
            return "no morph targets"
        return "; ".join(
            f"{name} (ID {parameter_id}) weight {weight:g}"
            for parameter_id, name, weight in preview.morph_parameters
        )

    @staticmethod
    def _viewer_reference_driver_summary(preview: ViewerReferencePreview) -> str:
        if not preview.driver_morph_parameters:
            summary = "no supported driver outputs"
        else:
            summary = "; ".join(
                f"{name} (ID {parameter_id}) weight {weight:g}"
                for parameter_id, name, weight in preview.driver_morph_parameters
            )
        if preview.driver_excluded_parameters:
            listed = ", ".join(preview.driver_excluded_parameters[:8])
            more = len(preview.driver_excluded_parameters) - min(8, len(preview.driver_excluded_parameters))
            summary += f"; unsupported/ambiguous IDs excluded: {listed}"
            if more:
                summary += f" and {more} more"
        return summary + "; shared-target conflicts are excluded"

    @classmethod
    def _viewer_reference_preview_summary(
        cls, preview: ViewerReferencePreview | ViewerReferenceAssemblyPreview,
    ) -> str:
        if not isinstance(preview, ViewerReferenceAssemblyPreview):
            return (
                f"REFERENCE ONLY: bundled Second Life Viewer {preview.mesh_name}; "
                f"{cls._viewer_reference_morph_summary(preview)}. "
                f"Shape drivers: {cls._viewer_reference_driver_summary(preview)}. "
                + ("Neutral Viewer skin palette is applied in avatar-local space. "
                   "The pinned weighted draw path does not apply mesh-header transforms; "
                   "this preview uses its own viewport camera. "
                   if preview.skin_mode == "viewer_neutral_palette" else "")
                + "The scene is hidden; preview camera changes and mesh are temporary and not saved."
            )
        details = "; ".join(
            f"{part.instance_name or part.mesh_name}: {cls._viewer_reference_morph_summary(part)}; "
            f"drivers {cls._viewer_reference_driver_summary(part)}"
            for part in preview.parts
        )
        mode = "neutral skinning on" if preview.parts[0].skin_mode == "viewer_neutral_palette" else "raw"
        return (
            f"REFERENCE ONLY: assembled Viewer LOD {preview.lod}; "
            f"{len(preview.parts)} visible parts; {mode}. {details}. "
            "Preview geometry and cameras are temporary; rendering does not change scene, save, recovery, undo, or exports. "
            "Editing driver-source values uses the normal undoable rig-shape operation."
        )

    def _select_viewer_reference_mesh(self, *_args):
        mesh_name = self.viewer_reference_mesh_selector.currentData()
        try:
            skin_available = mesh_name in SKINNED_REFERENCE_PREVIEW_MESHES
            self._refresh_viewer_reference_assembly_controls()
            self._viewer_reference_extra_morph_weights = {}
            self._set_viewer_reference_morph_options(mesh_name)
            self._refresh_viewer_driver_source_options()
            if not skin_available and self.viewer_reference_skin_neutral.isChecked():
                blocker = QSignalBlocker(self.viewer_reference_skin_neutral)
                self.viewer_reference_skin_neutral.setChecked(False)
                del blocker
            self.viewer_reference_skin_neutral.setEnabled(skin_available)
            if self._viewer_morph_reference_preview is not None:
                if not isinstance(self._viewer_morph_reference_preview,
                                  ViewerReferenceAssemblyPreview):
                    self._focus_viewer_reference_mesh(mesh_name)
                self._update_viewer_morph_reference_preview()
        except (ValueError, OSError, TypeError) as exc:
            self.close_viewer_morph_reference_preview()
            self.viewer_reference_preview_status.setText(
                "Preview failed and was closed; project data is unchanged."
            )
            self.statusBar().showMessage(f"Could not switch Viewer reference mesh: {exc}", 6500)

    def open_viewer_morph_reference_preview(self):
        """Show a detached single-mesh or optional weighted reference assembly."""
        try:
            if self.viewer_reference_assembly_enabled.isChecked():
                preview = self._build_viewer_reference_assembly()
            else:
                mesh_name = self.viewer_reference_mesh_selector.currentData()
                parameter_id = self.viewer_reference_morph_selector.currentData()
                driver_targets, excluded_driver_targets = self._viewer_reference_driver_state()
                preview = build_viewer_reference_preview(
                    parameter_id, self.viewer_reference_morph_weight.value(), mesh_name=mesh_name,
                    skin_neutral=self.viewer_reference_skin_neutral.isChecked(),
                    morph_targets=self._viewer_reference_morph_targets(),
                    driver_morph_targets=driver_targets,
                    driver_excluded_parameters=excluded_driver_targets,
                )
            viewport_states = {
                state.viewport_id: ViewportState.from_dict(state.to_dict())
                for state in self.layout.viewports
            }
            self._viewer_morph_reference_viewports = viewport_states
            if isinstance(preview, ViewerReferenceAssemblyPreview):
                self._focus_viewer_reference_assembly(preview)
            else:
                self._focus_viewer_reference_mesh(preview.mesh_name)
            self._viewer_morph_reference_preview = preview
            self.viewer_reference_preview_close_button.setEnabled(True)
            self.viewer_reference_preview_escape.setEnabled(True)
            self.viewer_reference_preview_status.setText(self._viewer_reference_preview_summary(preview))
        except (ValueError, OSError, TypeError) as exc:
            self.close_viewer_morph_reference_preview()
            self.viewer_reference_preview_status.setText("Preview failed and was closed; project data is unchanged.")
            self.statusBar().showMessage(f"Could not open Viewer reference preview: {exc}", 6500)
            return False
        for canvas in self._canvases.values():
            canvas.update()
        return True

    def _update_viewer_morph_reference_preview(self, *_args):
        if self._viewer_morph_reference_preview is None:
            return
        previous_preview = self._viewer_morph_reference_preview
        try:
            if self.viewer_reference_assembly_enabled.isChecked():
                preview = self._build_viewer_reference_assembly()
            else:
                parameter_id = self.viewer_reference_morph_selector.currentData()
                weight = self.viewer_reference_morph_weight.value()
                mesh_name = self.viewer_reference_mesh_selector.currentData()
                driver_targets, excluded_driver_targets = self._viewer_reference_driver_state()
                preview = build_viewer_reference_preview(
                    parameter_id, weight, mesh_name=mesh_name,
                    skin_neutral=self.viewer_reference_skin_neutral.isChecked(),
                    morph_targets=self._viewer_reference_morph_targets(),
                    driver_morph_targets=driver_targets,
                    driver_excluded_parameters=excluded_driver_targets,
                )
            assembly_mode_changed = isinstance(preview, ViewerReferenceAssemblyPreview) != isinstance(
                previous_preview, ViewerReferenceAssemblyPreview
            )
            assembly_lod_changed = (
                isinstance(preview, ViewerReferenceAssemblyPreview)
                and isinstance(previous_preview, ViewerReferenceAssemblyPreview)
                and preview.lod != previous_preview.lod
            )
            if assembly_mode_changed or assembly_lod_changed:
                if isinstance(preview, ViewerReferenceAssemblyPreview):
                    self._focus_viewer_reference_assembly(preview)
                else:
                    self._focus_viewer_reference_mesh(preview.mesh_name)
            self._viewer_morph_reference_preview = preview
            self.viewer_reference_preview_status.setText(self._viewer_reference_preview_summary(preview))
        except (ValueError, OSError, TypeError) as exc:
            self.close_viewer_morph_reference_preview()
            self.viewer_reference_preview_status.setText("Preview failed and was closed; project data is unchanged.")
            self.statusBar().showMessage(f"Viewer reference preview closed after an error: {exc}", 6500)
            return
        for canvas in self._canvases.values():
            canvas.update()

    def _select_viewer_reference_morph(self, *_args):
        parameter_id = self.viewer_reference_morph_selector.currentData()
        mesh_name = self.viewer_reference_mesh_selector.currentData()
        option = next((item for item in pinned_viewer_morph_options(mesh_name)
                       if item.parameter_id == parameter_id), None)
        if option is None:
            self.close_viewer_morph_reference_preview()
            return
        self._viewer_reference_extra_morph_weights.pop(option.parameter_id, None)
        blocker = QSignalBlocker(self.viewer_reference_morph_weight)
        self.viewer_reference_morph_weight.setRange(option.minimum, option.maximum)
        self.viewer_reference_morph_weight.setValue(option.default)
        del blocker
        self._refresh_viewer_reference_extra_morphs(mesh_name)
        self._update_viewer_morph_reference_preview()

    def close_viewer_morph_reference_preview(self, *, error: str | None = None):
        self._viewer_morph_reference_preview = None
        self._viewer_morph_reference_viewports = {}
        self._viewer_reference_extra_morph_weights = {}
        for control_name in ("viewer_reference_skin_neutral", "viewer_reference_shape_drivers",
                             "viewer_reference_assembly_enabled"):
            control = getattr(self, control_name, None)
            if control is not None and control.isChecked():
                blocker = QSignalBlocker(control)
                control.setChecked(False)
                del blocker
        if hasattr(self, "viewer_reference_extra_morph_table"):
            self.viewer_reference_extra_morph_table.setRowCount(0)
            self._refresh_viewer_reference_extra_morphs()
        if hasattr(self, "viewer_reference_preview_close_button"):
            self.viewer_reference_preview_close_button.setEnabled(False)
            self.viewer_reference_preview_escape.setEnabled(False)
            self.viewer_reference_preview_status.setText(
                "Closed; scene and project data are unchanged."
                if error is None else "Preview failed and was closed; scene and project data are unchanged."
            )
        for canvas in getattr(self, "_canvases", {}).values():
            canvas._frame = None
            canvas.update()
        if error:
            self.statusBar().showMessage(f"Viewer reference preview closed after a render error: {error}", 6500)

    def reset_viewer_reference_preview_controls(self):
        """Reset temporary preview modes and manual targets, preserving rig shape values."""
        mesh_name = self.viewer_reference_mesh_selector.currentData()
        parameter_id = self.viewer_reference_morph_selector.currentData()
        option = next((item for item in pinned_viewer_morph_options(mesh_name)
                       if item.parameter_id == parameter_id), None)
        if option is not None:
            blocker = QSignalBlocker(self.viewer_reference_morph_weight)
            self.viewer_reference_morph_weight.setRange(option.minimum, option.maximum)
            self.viewer_reference_morph_weight.setValue(option.default)
            del blocker
        self._viewer_reference_extra_morph_weights = {}
        self._refresh_viewer_reference_extra_morphs(mesh_name)
        self.close_viewer_morph_reference_preview()
        self.viewer_reference_preview_status.setText(
            "Closed; temporary preview controls reset. Stored rig shape values are unchanged."
        )

    def _refresh_weight_preview_view(self, *_args):
        self._weight_preview_generation += 1
        for canvas in self._canvases.values():
            canvas.update()

    def _set_transfer_preview_mode(self, mode, enabled):
        other = (self.weight_transfer_deformation_toggle if mode == "weights"
                 else self.weight_transfer_heatmap_toggle)
        if enabled and other.isChecked():
            other.setChecked(False)
        self._refresh_weight_preview_view()

    def _active_fit_visualization(self):
        if (not self._fit_visualization_enabled
                or self._fit_report_generation != self._scene_generation
                or self._clothing_fit_report_data is None):
            return None
        report = self._clothing_fit_report_data
        return report.garment_id, fit_vertex_states(report)

    def _set_fit_visualization(self, enabled):
        self._fit_visualization_enabled = bool(enabled)
        for canvas in self._canvases.values():
            canvas.update()

    def _set_weight_visualization(self, enabled: bool):
        self._weight_visualization_enabled = bool(enabled)
        self._weight_preview_generation += 1
        for canvas in self._canvases.values():
            canvas.update()

    def _set_weight_paint_enabled(self, enabled: bool):
        if enabled:
            object_id = self.scene.active_object_id
            obj = self.scene.objects.get(object_id) if object_id else None
            if obj is None or obj.skin_binding is None:
                self.weight_paint_toggle.blockSignals(True)
                self.weight_paint_toggle.setChecked(False)
                self.weight_paint_toggle.blockSignals(False)
                self.report_error("Viewport weight painting requires an active mesh with an established skin binding.")
                return
            try:
                self.scene._require_editable_skin_binding(obj)
            except ValueError as exc:
                self.weight_paint_toggle.blockSignals(True)
                self.weight_paint_toggle.setChecked(False)
                self.weight_paint_toggle.blockSignals(False)
                self.report_error(f"Weight painting is blocked: {exc}")
                return
        self._weight_paint_enabled = bool(enabled)
        if enabled and not self.weight_visualization_toggle.isChecked():
            self.weight_visualization_toggle.setChecked(True)
        if not enabled:
            self._finish_weight_stroke(cancel=True)
        self.statusBar().showMessage(
            "Weight Paint enabled: drag on a bound mesh; Escape cancels the current stroke."
            if enabled else "Weight Paint disabled.", 5000
        )
        for canvas in self._canvases.values():
            canvas.setCursor(Qt.CursorShape.CrossCursor if enabled else Qt.CursorShape.ArrowCursor)

    def _begin_weight_stroke(self, canvas: ViewportCanvas, position: QPointF) -> bool:
        object_id = self.scene.active_object_id
        obj = self.scene.objects.get(object_id) if object_id else None
        visualization = self._active_weight_visualization()
        if (obj is None or obj.skin_binding is None or visualization is None
                or visualization[0] != obj.id or self._weight_stroke is not None):
            self.statusBar().showMessage("Select a bound mesh and a bone to paint its weights.", 4000)
            return False
        if visualization[1] in self._weight_locked_bone_ids:
            self.statusBar().showMessage("The selected bone influence is locked; unlock it before painting.", 4000)
            return False
        binding = obj.skin_binding
        selected = (set(self.scene.selected_vertex_indices)
                    if self.weight_selected_only.isChecked()
                    and self.scene.selection_mode == "vertex"
                    and self.scene.component_object_id == obj.id else None)
        if self.weight_selected_only.isChecked() and not selected:
            self.statusBar().showMessage("Select one or more vertices, or turn off Selected vertices only.", 4000)
            return False
        try:
            mirror_map = None
            mirror_bone_id = None
            mirror_source_indices = None
            if self.weight_mirror_toggle.isChecked():
                if len(obj.mesh.vertices) > 100_000:
                    self.statusBar().showMessage(
                        "Mirrored painting is disabled above 100,000 vertices until correspondence matching is moved off-thread.",
                        7000,
                    )
                    return False
                mirror_bone_id = self._weight_mirror_bone_pairs.get((binding.skeleton_id, visualization[1]))
                if mirror_bone_id is None:
                    self.statusBar().showMessage("Set an explicit source-to-mirror bone pair before painting.", 5000)
                    return False
                matched, unmatched, center = match_mirrored_vertices(
                    obj.mesh.vertices, axis=self.weight_mirror_axis.currentData(),
                    plane=self.weight_mirror_plane.value(), tolerance=self.weight_mirror_tolerance.value(),
                )
                direction = self.weight_mirror_direction.currentData()
                mirror_map = ({positive: negative for positive, negative in matched}
                              if direction == "positive_to_negative"
                              else {negative: positive for positive, negative in matched})
                mirror_source_indices = set(mirror_map)
                self.weight_mirror_status.setText(
                    f"Mutual vertex matches: {len(matched):,}; unmatched: {len(unmatched):,}; "
                    f"center-plane vertices skipped: {len(center):,}."
                )
                if not mirror_map:
                    self.statusBar().showMessage("No mutual mirrored vertices match this tolerance.", 5000)
                    return False
            if self.weight_visible_surface_only.isChecked():
                if canvas.state.shading == "wireframe":
                    self.statusBar().showMessage(
                        "Visible-surface painting is unavailable in wireframe: wireframe draws hidden edges, "
                        "so solid-surface occlusion would not match what is visible. Choose another shading mode "
                        "or explicitly turn off Visible surface only.",
                        6000,
                    )
                    return False
                return self._start_weight_occlusion_preparation(
                    canvas, position, obj, selected, mirror_source_indices, mirror_map,
                    mirror_bone_id,
                )
            matrices = _world_matrices(self.scene)
            world = [_transform_point(matrices[obj.id], point) for point in obj.mesh.vertices]
            bins: dict[tuple[int, int], list[tuple[int, float, float, float]]] = defaultdict(list)
            cell_size = 12
            for index, point in enumerate(world):
                if selected is not None and index not in selected:
                    continue
                if mirror_source_indices is not None and index not in mirror_source_indices:
                    continue
                projected = project_world_point(canvas.state, max(1, canvas.width()),
                                                max(1, canvas.height()), point)
                if projected is None:
                    continue
                (x, y), depth = projected
                if -2 <= x <= canvas.width() + 2 and -2 <= y <= canvas.height() + 2:
                    bins[(math.floor(x / cell_size), math.floor(y / cell_size))].append(
                        (index, x, y, depth)
                    )
            if not bins:
                self.statusBar().showMessage("No eligible mesh vertices are visible in this viewport.", 4000)
                return False
            self._weight_stroke = {
                "scene": self.scene, "object_id": obj.id, "skeleton_id": binding.skeleton_id,
                "bone_id": visualization[1], "mode": self.weight_brush_mode.currentData(),
                "target": self.rig_weight.value(), "strength": self.weight_brush_strength.value(),
                "radius": float(self.weight_brush_radius.value()), "cell_size": cell_size,
                "falloff_mode": self.weight_brush_falloff.currentData(),
                "spacing": float(self.weight_brush_spacing.value()) / 100.0,
                "last_position": (position.x(), position.y()),
                "bins": bins, "coverage": {}, "preview_values": {},
                "engine_generation": self.engine.generation, "canvas_id": canvas.state.viewport_id,
                "adjacency": None, "mirror_map": mirror_map,
                "mirror_bone_id": mirror_bone_id,
                "occlusion_tree": None, "occlusion_camera": None,
                "world_points": world, "visibility_cache": {},
            }
            if self._weight_stroke["mode"] == "smooth":
                adjacency = defaultdict(set)
                for first, second in obj.mesh.edges:
                    adjacency[first].add(second)
                    adjacency[second].add(first)
                self._weight_stroke["adjacency"] = adjacency
            self._sample_weight_stroke(canvas, position)
            return True
        except (ValueError, KeyError, ArithmeticError) as exc:
            self._weight_stroke = None
            self.report_error(f"Could not start weight-paint stroke: {exc}")
            return False

    def _start_weight_occlusion_preparation(self, canvas, position, obj, selected,
                                            mirror_source_indices, mirror_map, mirror_bone_id):
        if self._weight_occlusion_worker is not None:
            self.statusBar().showMessage("Visibility preparation is already running; wait or cancel it.", 4000)
            return False
        if len(obj.mesh.vertices) > MAX_VISIBLE_SURFACE_VERTICES:
            self.statusBar().showMessage(
                f"Visible-surface painting is bounded to {MAX_VISIBLE_SURFACE_VERTICES:,} vertices.", 6500
            )
            return False
        try:
            # Capture only stable object references and the resolved transform here.
            # The worker copies the relevant fields in cancellable chunks, avoiding a
            # large synchronous project snapshot on the UI thread.
            skeleton = self.scene.skeletons.get(obj.skin_binding.skeleton_id)
            if skeleton is None:
                raise ValueError("The active mesh skeleton is unavailable")
            world_matrix = _world_matrices(self.scene)[obj.id]
            generation = self._scene_generation
            engine_generation = self.engine.generation
            pending = {
                "scene": self.scene, "object_id": obj.id, "canvas": canvas,
                "positions": [QPointF(position)], "released": False,
                "viewport_state": copy.deepcopy(canvas.state),
                "viewport_size": (canvas.width(), canvas.height()),
                "generation": generation, "engine_generation": engine_generation,
                "mirror_map": mirror_map, "mirror_bone_id": mirror_bone_id,
                "bone_id": self._active_weight_visualization()[1],
                "mode": self.weight_brush_mode.currentData(), "target": self.rig_weight.value(),
                "strength": self.weight_brush_strength.value(),
                "radius": float(self.weight_brush_radius.value()),
                "falloff_mode": self.weight_brush_falloff.currentData(),
                "spacing": float(self.weight_brush_spacing.value()) / 100.0,
            }
            self._weight_occlusion_pending = pending
            worker = _WeightOcclusionWorker(
                obj.id, obj.mesh.vertices, obj.mesh.faces, obj.skin_binding, skeleton, world_matrix,
                canvas.state, canvas.width(), canvas.height(),
                selected, mirror_source_indices, self._weight_occlusion_cache,
                generation, engine_generation, self._weight_occlusion_completed,
                self._weight_occlusion_progress,
            )
            self._weight_occlusion_worker = worker
            dialog = QProgressDialog(
                "Preparing visible-surface painting…", "Cancel", 0, 100, self,
            )
            dialog.setWindowTitle("Weight Paint Visibility")
            dialog.setWindowModality(Qt.WindowModality.NonModal)
            dialog.setMinimumDuration(0)
            dialog.setAutoClose(False)
            dialog.setAutoReset(False)
            dialog.canceled.connect(lambda: self._cancel_weight_occlusion_preparation("cancelled"))
            self._weight_occlusion_progress_dialog = dialog
            dialog.show()
            self._weight_occlusion_pool.start(worker)
            self.statusBar().showMessage(
                "Preparing visible-surface visibility data; the scene and weights are unchanged…", 5000
            )
            return True
        except (ValueError, KeyError, ArithmeticError) as exc:
            self._weight_occlusion_pending = None
            self.report_error(f"Could not prepare visible-surface painting: {exc}")
            return False

    @Slot(object, int, int, str)
    def _weight_occlusion_progress(self, worker, value, maximum, phase):
        if worker is not self._weight_occlusion_worker:
            return
        dialog = self._weight_occlusion_progress_dialog
        if dialog is not None:
            dialog.setLabelText(f"{phase}…")
            dialog.setRange(0, maximum)
            dialog.setValue(value)

    @Slot(object, object, object, bool)
    def _weight_occlusion_completed(self, worker, result, error, cancelled):
        if worker is not self._weight_occlusion_worker:
            return
        pending = self._weight_occlusion_pending
        dialog = self._weight_occlusion_progress_dialog
        self._weight_occlusion_worker = None
        self._weight_occlusion_pending = None
        self._weight_occlusion_progress_dialog = None
        if dialog is not None:
            dialog.close()
            dialog.deleteLater()
        if pending is None:
            return
        if (pending["scene"] is not self.scene
                or pending["generation"] != self._scene_generation
                or pending["engine_generation"] != self.engine.generation
                or pending["canvas"].state != pending["viewport_state"]
                or (pending["canvas"].width(), pending["canvas"].height()) != pending["viewport_size"]):
            self.statusBar().showMessage(
                "Scene or viewport changed during visibility preparation; no weights were changed.", 6000
            )
            return
        if cancelled:
            self.statusBar().showMessage("Visible-surface preparation cancelled; no weights changed.", 5000)
            return
        if error or result is None:
            self.report_error(f"Visible-surface preparation failed; no weights changed: {error}")
            return
        obj = self.scene.objects.get(pending["object_id"])
        if obj is None or obj.skin_binding is None:
            self.statusBar().showMessage("Active mesh changed; visibility result discarded.", 5000)
            return
        bins = result["bins"]
        stroke = {
            "scene": self.scene, "object_id": obj.id,
            "skeleton_id": obj.skin_binding.skeleton_id,
            "bone_id": pending["bone_id"], "mode": pending["mode"],
            "target": pending["target"], "strength": pending["strength"],
            "radius": pending["radius"], "cell_size": result["cell_size"],
            "falloff_mode": pending["falloff_mode"], "spacing": pending["spacing"],
            "last_position": (pending["positions"][0].x(), pending["positions"][0].y()),
            "bins": bins, "coverage": {}, "preview_values": {},
            "engine_generation": pending["engine_generation"],
            "canvas_id": pending["canvas"].state.viewport_id, "adjacency": None,
            "mirror_map": pending["mirror_map"], "mirror_bone_id": pending["mirror_bone_id"],
            "occlusion_tree": result["tree"], "occlusion_camera": result["camera"],
            "world_points": result["points"], "visibility_cache": {},
            "triangle_count": result["triangle_count"],
            "async_visibility": result["triangle_count"] > MAX_SYNC_VISIBLE_STROKE_TRIANGLES,
            "revision": 0, "latest_position": None, "released": False,
            "canvas": pending["canvas"], "viewport_state": pending["viewport_state"],
            "viewport_size": pending["viewport_size"],
        }
        if stroke["mode"] == "smooth":
            adjacency = defaultdict(set)
            for first, second in obj.mesh.edges:
                adjacency[first].add(second)
                adjacency[second].add(first)
            stroke["adjacency"] = adjacency
        self._weight_stroke = stroke
        positions = pending["positions"]
        for sample in positions:
            self._sample_weight_stroke(pending["canvas"], sample)
        if pending["released"]:
            self._finish_weight_stroke(pending["canvas"])
        else:
            suffix = " (reused cached acceleration)" if result["cache_hit"] else ""
            self.statusBar().showMessage(
                f"Visible-surface painting ready{suffix}; stroke only reaches camera-visible surface.", 5000
            )

    def _cancel_weight_occlusion_preparation(self, reason="cancelled"):
        worker = self._weight_occlusion_worker
        if worker is None:
            return
        worker.cancel_event.set()
        self._weight_occlusion_worker = None
        self._weight_occlusion_pending = None
        dialog = self._weight_occlusion_progress_dialog
        self._weight_occlusion_progress_dialog = None
        if dialog is not None:
            dialog.close()
            dialog.deleteLater()
        if reason == "cancelled":
            self.statusBar().showMessage("Visible-surface preparation cancelled; no weights changed.", 5000)

    def _sample_weight_stroke(self, canvas: ViewportCanvas, position: QPointF):
        stroke = self._weight_stroke
        if stroke is None or stroke["canvas_id"] != canvas.state.viewport_id:
            return
        radius = stroke["radius"]
        cell_size = stroke["cell_size"]
        last_x, last_y = stroke.get("last_position", (position.x(), position.y()))
        obj = self.scene.objects.get(stroke["object_id"])
        if obj is None or obj.skin_binding is None:
            self._finish_weight_stroke(cancel=True)
            return
        if stroke.get("async_visibility"):
            stroke["latest_position"] = (position.x(), position.y())
            stroke["revision"] += 1
            worker = self._weight_stroke_worker
            if worker is not None:
                worker.stale = True
                worker.cancel_event.set()
            else:
                self._start_weight_stroke_visibility_batch(stroke)
            return
        stamps = _weight_brush_stamps(
            (last_x, last_y), (position.x(), position.y()), radius, stroke.get("spacing", 0.2),
        )
        stroke["last_position"] = (position.x(), position.y())
        binding = obj.skin_binding
        changed = False
        for stamp_x, stamp_y in stamps:
            min_x = math.floor((stamp_x - radius) / cell_size)
            max_x = math.floor((stamp_x + radius) / cell_size)
            min_y = math.floor((stamp_y - radius) / cell_size)
            max_y = math.floor((stamp_y + radius) / cell_size)
            for cell_y in range(min_y, max_y + 1):
                for cell_x in range(min_x, max_x + 1):
                    for index, x, y, _depth in stroke["bins"].get((cell_x, cell_y), ()):
                        distance = math.hypot(x - stamp_x, y - stamp_y)
                        if distance > radius:
                            continue
                        if stroke["occlusion_tree"] is not None and not self._weight_vertex_visible(stroke, index):
                            continue
                        changed |= self._apply_weight_stroke_candidate(stroke, index, distance)
        if changed:
            self._weight_preview_generation += 1
            for item in self._canvases.values():
                item.update()

    def _apply_weight_stroke_candidate(self, stroke, index, distance):
        binding = self.scene.objects[stroke["object_id"]].skin_binding
        raw_falloff = max(0.0, 1.0 - distance / stroke["radius"])
        if stroke["falloff_mode"] == "hard":
            falloff = 1.0
        elif stroke["falloff_mode"] == "linear":
            falloff = raw_falloff
        else:
            falloff = raw_falloff * raw_falloff * (3.0 - 2.0 * raw_falloff)
        influence = stroke["strength"] * falloff
        old_coverage = stroke["coverage"].get(index, 0.0)
        coverage = 1.0 - (1.0 - old_coverage) * (1.0 - influence)
        if coverage <= old_coverage + 1e-8:
            return False
        stroke["coverage"][index] = coverage
        current = binding.weights[index].get(stroke["bone_id"], 0.0)
        mode, target = stroke["mode"], stroke["target"]
        if mode == "add":
            value = current + (1.0 - current) * target * coverage
        elif mode == "subtract":
            value = current * (1.0 - target * coverage)
        elif mode == "erase":
            value = current * (1.0 - coverage)
        elif mode == "smooth":
            neighbors = stroke["adjacency"].get(index, ())
            average = (sum(binding.weights[item].get(stroke["bone_id"], 0.0)
                           for item in neighbors) / len(neighbors) if neighbors else current)
            value = current + (average - current) * coverage
        else:
            value = current + (target - current) * coverage
        stroke["preview_values"][index] = max(0.0, min(1.0, value))
        return True

    def _start_weight_stroke_visibility_batch(self, stroke):
        if self._weight_stroke is not stroke or self._weight_stroke_worker is not None:
            return
        start = stroke["last_position"]
        end = stroke["latest_position"] or start
        worker = _WeightStrokeOcclusionWorker(
            stroke["occlusion_tree"], stroke["world_points"], stroke["occlusion_camera"],
            stroke["bins"], start, end, stroke["radius"], stroke["cell_size"],
            stroke.get("spacing", 0.2), stroke["visibility_cache"], stroke["revision"],
            self._weight_stroke_visibility_completed,
        )
        self._weight_stroke_worker = worker
        self._weight_occlusion_pool.start(worker)
        self.statusBar().showMessage(
            "Checking visible brush samples; weights remain unchanged until current results arrive."
        )

    @Slot(object, object, object, bool)
    def _weight_stroke_visibility_completed(self, worker, result, error, cancelled):
        if worker is not self._weight_stroke_worker:
            return
        self._weight_stroke_worker = None
        stroke = self._weight_stroke
        if stroke is None:
            return
        if (self.scene is not stroke["scene"] or self.engine.generation != stroke["engine_generation"]
                or stroke["object_id"] not in self.scene.objects
                or self.scene.objects[stroke["object_id"]].skin_binding is None
                or stroke["canvas"].state != stroke["viewport_state"]
                or (stroke["canvas"].width(), stroke["canvas"].height()) != stroke["viewport_size"]):
            self._finish_weight_stroke(cancel=True)
            self.statusBar().showMessage("Scene changed during visibility checks; stroke discarded.", 5500)
            return
        if worker.stale or stroke["revision"] != worker.revision:
            self._start_weight_stroke_visibility_batch(stroke)
            return
        if cancelled or error or result is None:
            self._finish_weight_stroke(cancel=True)
            self.report_error(f"Visible-surface stroke failed; no weights changed: {error or 'cancelled'}")
            return
        if result["revision"] != stroke["revision"]:
            self._start_weight_stroke_visibility_batch(stroke)
            return
        stroke["visibility_cache"] = result["visibility"]
        changed = False
        for _stamp_x, _stamp_y, candidates in result["samples"]:
            for index, distance in candidates:
                changed |= self._apply_weight_stroke_candidate(stroke, index, distance)
        stroke["last_position"] = stroke["latest_position"]
        if changed:
            self._weight_preview_generation += 1
            for canvas in self._canvases.values():
                canvas.update()
        if stroke.get("released"):
            self._finish_weight_stroke()
        else:
            self.statusBar().showMessage(
                "Current visible-surface preview updated; release to commit or Escape to cancel.", 4000
            )

    @staticmethod
    def _weight_vertex_visible(stroke, vertex_index):
        cache = stroke["visibility_cache"]
        if vertex_index in cache:
            return cache[vertex_index]
        point = stroke["world_points"][vertex_index]
        camera = stroke["occlusion_camera"]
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
        occluded = stroke["occlusion_tree"].ray_occluded(
            origin, direction, distance, endpoint_epsilon=max(1e-5, distance * 1e-7),
        )
        cache[vertex_index] = not occluded
        return not occluded

    def _finish_weight_stroke(self, canvas: ViewportCanvas | None = None, cancel: bool = False):
        stroke = self._weight_stroke
        if stroke is None or (canvas is not None and stroke["canvas_id"] != canvas.state.viewport_id):
            return
        worker = self._weight_stroke_worker
        if cancel:
            if worker is not None:
                worker.stale = False
                worker.cancel_event.set()
                self._weight_stroke_worker = None
            self._weight_stroke = None
            self._weight_preview_generation += 1
            for item in self._canvases.values():
                item.update()
            self.statusBar().showMessage("Weight-paint stroke cancelled; no weights changed.", 3500)
            return
        if worker is not None:
            stroke["released"] = True
            return
        self._weight_stroke = None
        self._weight_preview_generation += 1
        for item in self._canvases.values():
            item.update()
        if not stroke["coverage"]:
            self.statusBar().showMessage("Weight-paint stroke cancelled; no weights changed.", 3500)
            return
        if self.scene is not stroke["scene"] or self.engine.generation != stroke["engine_generation"]:
            self.statusBar().showMessage("Scene changed during the stroke; preview discarded without editing weights.", 6000)
            return
        indices = sorted(stroke["coverage"])
        try:
            common = {
                "object_id": stroke["object_id"], "skeleton_id": stroke["skeleton_id"],
                "bone_id": stroke["bone_id"], "mode": stroke["mode"],
                "value": stroke["target"], "strength": 1.0,
                "locked_bone_ids": sorted(self._weight_locked_bone_ids),
                "falloffs": [stroke["coverage"][index] for index in indices],
            }
            if stroke.get("mirror_map") is not None:
                operation = "edit_mirrored_skin_weights"
                common["mirror_bone_id"] = stroke["mirror_bone_id"]
                common["vertex_pairs"] = [[index, stroke["mirror_map"][index]] for index in indices]
            else:
                operation = "edit_skin_weights"
                common["vertex_indices"] = indices
            result = self.engine.execute(operation, common,
                                         expected_generation=stroke["engine_generation"])
            self.mark_dirty()
            self.refresh_scene()
            self.statusBar().showMessage(
                f"Weight stroke complete: {result.details.get('edited_vertices', result.details.get('mirrored_vertices', len(indices))):,} vertices; Undo restores the prior weights.",
                5000,
            )
        except (ValueError, KeyError, IndexError) as exc:
            self.report_error(f"Weight stroke failed; no weight changes were kept: {exc}")

    def _log_graphics_details(self, gl):
        """Record once which graphics hardware and driver draw the viewports."""
        if self._graphics_details_logged:
            return
        self._graphics_details_logged = True
        vendor, renderer, version = (gl.glGetString(name) for name in (0x1F00, 0x1F01, 0x1F02))
        logging.getLogger("nexus_studio").info(
            "Viewport OpenGL vendor=%s; renderer=%s; version=%s", vendor, renderer, version
        )

    def _gpu_buffers_for(self, key, geometry, upload):
        """Return scene VBOs shared by the window's OpenGL viewport contexts.

        Called only from paintGL(), with a compatible shared context current.
        Replacing the scene snapshot deletes its previous buffers before
        allocating the new set, keeping GPU memory bounded to one scene state.
        """
        cached = self._gpu_shared_buffers.pop(key, None)
        if cached is not None:
            self._gpu_shared_buffers[key] = cached
            return cached

        # Remove geometry from older scene generations before allocating a
        # replacement. Different view shading modes may keep up to four current
        # variants, matching the maximum number of visible viewports.
        for old_key in tuple(self._gpu_shared_buffers):
            if old_key[0] != key[0]:
                self._destroy_shared_buffers(self._gpu_shared_buffers.pop(old_key))
        buffers = tuple(QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer) for _ in range(4))
        textured_buffers = {}
        try:
            for buffer, data in zip(buffers, (geometry.triangles, geometry.selected_edges,
                                              geometry.regular_edges, geometry.points)):
                if not buffer.create():
                    raise RuntimeError("OpenGL could not allocate shared scene geometry")
                buffer.setUsagePattern(QOpenGLBuffer.UsagePattern.DynamicDraw)
                upload(buffer, data)
            for asset_id, data in geometry.textured_triangles.items():
                buffer = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)
                if not buffer.create():
                    raise RuntimeError("OpenGL could not allocate a face texture buffer")
                buffer.setUsagePattern(QOpenGLBuffer.UsagePattern.DynamicDraw)
                upload(buffer, data)
                textured_buffers[asset_id] = buffer
        except Exception:
            for buffer in buffers:
                if buffer.isCreated():
                    buffer.destroy()
            for buffer in textured_buffers.values():
                if buffer.isCreated():
                    buffer.destroy()
            raise
        result = (buffers, textured_buffers)
        self._gpu_shared_buffers[key] = result
        while len(self._gpu_shared_buffers) > 4:
            oldest_key = next(iter(self._gpu_shared_buffers))
            self._destroy_shared_buffers(self._gpu_shared_buffers.pop(oldest_key))
        return result

    @staticmethod
    def _destroy_shared_buffers(buffers):
        base_buffers, textured_buffers = buffers
        for buffer in (*base_buffers, *textured_buffers.values()):
            if buffer.isCreated():
                buffer.destroy()

    def _gpu_texture_for(self, asset_id: str):
        """Decode and upload an embedded diffuse image within the active GL context."""
        for stale_id in tuple(self._gpu_texture_cache):
            if stale_id not in self._project_assets:
                self._gpu_texture_cache.pop(stale_id).destroy()
                self._gpu_texture_cache_bytes -= self._gpu_texture_cache_sizes.pop(stale_id, 0)
        for stale_id in tuple(self._gpu_texture_errors):
            if stale_id not in self._project_assets:
                self._gpu_texture_errors.pop(stale_id, None)
        cached = self._gpu_texture_cache.get(asset_id)
        if cached is not None:
            return cached, None
        if asset_id in self._gpu_texture_errors:
            return None, self._gpu_texture_errors[asset_id]
        payload = self._project_assets.get(asset_id)
        if not isinstance(payload, bytes) or not payload:
            return None, "Diffuse texture is missing from the project asset store"
        if len(self._gpu_texture_cache) >= _MAX_GPU_TEXTURE_CACHE_IMAGES:
            return None, f"Viewport preview is limited to {_MAX_GPU_TEXTURE_CACHE_IMAGES} diffuse images"
        try:
            image = QImage.fromData(QByteArray(payload))
            if image.isNull() or image.width() < 1 or image.height() < 1:
                return None, "Diffuse image could not be decoded by the desktop image plugin"
            pixels = image.width() * image.height()
            if pixels > _MAX_UV_PREVIEW_IMAGE_PIXELS:
                return None, "Viewport texture preview is limited to 16 megapixels per image"
            required = pixels * 4
            if self._gpu_texture_cache_bytes + required > _MAX_GPU_TEXTURE_CACHE_BYTES:
                return None, "Viewport texture cache reached its 128 MiB limit"
            image = image.convertToFormat(QImage.Format.Format_RGBA8888).mirrored()
            texture = QOpenGLTexture(image)
            texture.setMinificationFilter(QOpenGLTexture.Filter.Linear)
            texture.setMagnificationFilter(QOpenGLTexture.Filter.Linear)
            texture.setWrapMode(QOpenGLTexture.WrapMode.Repeat)
            if not texture.isCreated():
                texture.destroy()
                return None, "OpenGL could not create a diffuse image texture"
        except Exception as exc:
            return None, f"Diffuse texture preview failed: {exc}"
        self._gpu_texture_cache[asset_id] = texture
        self._gpu_texture_cache_sizes[asset_id] = required
        self._gpu_texture_cache_bytes += required
        return texture, None

    def _cpu_texture_image(self, asset_id: str):
        """Return a bounded QImage for software fallback diffuse preview."""
        for stale_id in tuple(self._cpu_texture_cache):
            if stale_id not in self._project_assets:
                self._cpu_texture_cache.pop(stale_id)
                self._cpu_texture_cache_bytes -= self._cpu_texture_cache_sizes.pop(stale_id, 0)
        for stale_id in tuple(self._cpu_texture_errors):
            if stale_id not in self._project_assets:
                self._cpu_texture_errors.pop(stale_id, None)
        image = self._cpu_texture_cache.get(asset_id)
        if image is not None:
            return image, None
        if asset_id in self._cpu_texture_errors:
            return None, self._cpu_texture_errors[asset_id]
        payload = self._project_assets.get(asset_id)
        if not isinstance(payload, bytes) or not payload:
            error = "Diffuse image is missing from the project asset store"
        elif len(self._cpu_texture_cache) >= _MAX_GPU_TEXTURE_CACHE_IMAGES:
            error = f"CPU preview is limited to {_MAX_GPU_TEXTURE_CACHE_IMAGES} diffuse images"
        else:
            image = QImage.fromData(QByteArray(payload))
            if image.isNull() or image.width() < 1 or image.height() < 1:
                error = "Diffuse image could not be decoded by the desktop image plugin"
            elif image.width() * image.height() > _MAX_UV_PREVIEW_IMAGE_PIXELS:
                error = "CPU viewport texture preview is limited to 16 megapixels per image"
            else:
                image = image.convertToFormat(QImage.Format.Format_RGBA8888)
                required = image.sizeInBytes()
                if self._cpu_texture_cache_bytes + required > _MAX_GPU_TEXTURE_CACHE_BYTES:
                    error = "CPU viewport texture cache reached its 128 MiB limit"
                else:
                    self._cpu_texture_cache[asset_id] = image
                    self._cpu_texture_cache_sizes[asset_id] = required
                    self._cpu_texture_cache_bytes += required
                    return image, None
        self._cpu_texture_errors[asset_id] = error
        return None, error

    def _release_gpu_shared_buffers(self):
        for canvas in self._canvases.values():
            context = canvas.context()
            if context is None or not context.isValid():
                continue
            canvas.makeCurrent()
            try:
                for buffers in self._gpu_shared_buffers.values():
                    self._destroy_shared_buffers(buffers)
                for texture in self._gpu_texture_cache.values():
                    texture.destroy()
            finally:
                canvas.doneCurrent()
            break
        self._gpu_shared_buffers.clear()
        self._gpu_texture_cache.clear()
        self._gpu_texture_cache_sizes.clear()
        self._gpu_texture_cache_bytes = 0
        self._gpu_texture_errors.clear()

    def _build_viewport_center(self):
        central = QWidget(self)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(4, 4, 4, 4)
        controls = QHBoxLayout()
        controls.addWidget(QLabel("VIEWPORTS"))
        for count, label in ((1, "Single"), (2, "2 Views"), (3, "3 Views"), (4, "Quad")):
            button = QPushButton(label)
            button.setToolTip(f"Show {count} independent viewport{'s' if count > 1 else ''}")
            button.clicked.connect(lambda checked=False, n=count: self.set_view_count(n))
            controls.addWidget(button)
        controls.addWidget(QLabel("Active View"))
        self.active_view_combo = QComboBox()
        for label, view_type in (("Perspective", "perspective"), ("Top", "top"), ("Bottom", "bottom"),
                                 ("Front", "front"), ("Back", "back"),
                                 ("Left", "left"), ("Right", "right")):
            self.active_view_combo.addItem(label, view_type)
        self.active_view_combo.setToolTip("Change the active viewport to an orthographic or perspective view")
        self.active_view_combo.currentIndexChanged.connect(self._set_active_view_type)
        controls.addWidget(self.active_view_combo)
        self.transform_tool = QComboBox()
        self.transform_tool.addItem("Select", "select")
        self.transform_tool.addItem("Move", "move")
        self.transform_tool.addItem("Rotate", "rotate")
        self.transform_tool.addItem("Scale", "scale")
        self.transform_tool.setToolTip(
            "Choose Select, Move, Rotate or Scale. Drag the colored viewport gizmo handles; "
            "numeric fields remain available in Modify."
        )
        self.transform_tool.currentIndexChanged.connect(self._transform_tool_changed)
        controls.addWidget(QLabel("Units"))
        self.units_combo = QComboBox()
        for label, unit in (("Meters (m)", "m"), ("Centimeters (cm)", "cm"), ("Inches (in)", "in")):
            self.units_combo.addItem(label, unit)
        self.units_combo.setCurrentIndex(self.units_combo.findData(self.display_unit))
        self.units_combo.currentIndexChanged.connect(self.change_display_unit)
        controls.addWidget(self.units_combo)
        maximize = QPushButton("Maximize Active")
        maximize.clicked.connect(self.maximize_active)
        restore = QPushButton("Restore Layout")
        restore.clicked.connect(self.restore_layout)
        controls.addWidget(maximize)
        controls.addWidget(restore)
        controls.addStretch(1)
        layout.addLayout(controls)
        self.viewport_grid_host = QWidget(central)
        self.viewport_grid = QGridLayout(self.viewport_grid_host)
        self.viewport_grid.setContentsMargins(0, 0, 0, 0)
        self.viewport_grid.setSpacing(3)
        layout.addWidget(self.viewport_grid_host, 1)
        self.setCentralWidget(central)
        self.refresh_viewports()

    def _dock(self, title: str, widget: QWidget, area: Qt.DockWidgetArea):
        dock = QDockWidget(title, self)
        dock.setObjectName(f"NexusDock{title.replace(' ', '')}")
        dock.setWidget(widget)
        dock.setAllowedAreas(Qt.DockWidgetArea.AllDockWidgetAreas)
        dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetMovable |
                         QDockWidget.DockWidgetFeature.DockWidgetFloatable |
                         QDockWidget.DockWidgetFeature.DockWidgetClosable)
        self.addDockWidget(area, dock)
        self._docks[title] = dock
        return dock

    def _build_scene_explorer(self):
        self._docks = {}
        self.explorer = QTreeWidget()
        self.explorer.setHeaderLabels(["Scene Explorer"])
        self.explorer.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        self.explorer.itemSelectionChanged.connect(self._scene_tree_selection_changed)
        self.explorer.itemChanged.connect(self._scene_explorer_item_changed)
        self.explorer.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.explorer.customContextMenuRequested.connect(self._scene_explorer_context_menu)
        self.explorer_dock = self._dock("Scene Explorer", self.explorer, Qt.DockWidgetArea.LeftDockWidgetArea)
        self.explorer_dock.setMinimumWidth(165)

    def _build_command_panel(self):
        tabs = QTabWidget()
        tabs.setTabPosition(QTabWidget.TabPosition.North)
        tabs.addTab(self._command_scroll(self._create_page()), "Create")
        # A wrapped form label can be squeezed narrower than its longest word.
        self.dimensions_label.setWordWrap(False)
        modify_scroll = self._command_scroll(self._modify_page())
        self.modify_scroll = modify_scroll
        tabs.addTab(modify_scroll, "Modify")
        uv_material_scroll = self._command_scroll(self._uv_material_page())
        self.uv_material_scroll = uv_material_scroll
        tabs.addTab(uv_material_scroll, "UV / Materials")
        tabs.addTab(self._command_scroll(self._hierarchy_page()), "Hierarchy")
        tabs.addTab(self._command_scroll(self._motion_page()), "Motion")
        tabs.addTab(self._command_scroll(self._utilities_page()), "Utilities")
        tabs.addTab(self._command_scroll(self._avatar_page()), "Avatar")
        self.command_tabs = tabs
        self.command_dock = self._dock("Command Panel", tabs, Qt.DockWidgetArea.RightDockWidgetArea)
        # Keep the command panel useful without letting its pages force the
        # dock to the widest child control's size hint.
        self.command_dock.setMinimumWidth(220)
        self.command_dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetMovable |
                                      QDockWidget.DockWidgetFeature.DockWidgetFloatable)

    @staticmethod
    def _command_scroll(content: QWidget) -> QScrollArea:
        content.setMinimumWidth(0)
        content.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        if content.layout() is not None:
            content.layout().setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        for child in content.findChildren(QWidget):
            child.setMinimumWidth(0)
            if isinstance(child, QLabel):
                child.setWordWrap(True)
                child.setMinimumWidth(0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setMinimumWidth(0)
        scroll.setSizeAdjustPolicy(QScrollArea.SizeAdjustPolicy.AdjustIgnored)
        # Command tabs must adapt to the user's dock width; horizontal panning
        # made controls look truncated rather than reflowing inside the panel.
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(content)
        return scroll

    def _build_uv_editor(self):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        toolbar = QHBoxLayout()
        toolbar.addWidget(QLabel("UV gizmo"))
        self.uv_tool_buttons = {}
        self.uv_tool_group = QButtonGroup(panel)
        self.uv_tool_group.setExclusive(True)
        for label, mode, tip in (
            ("Select", "select", "Select UV polygons in the editor; Shift-click adds or removes polygons."),
            ("Move", "move", "Drag the selected UVs to reposition them."),
            ("Rotate", "rotate", "Drag around the selection center to rotate selected UVs."),
            ("Scale", "scale", "Drag inward or outward from the selection center to scale UVs."),
        ):
            button = QPushButton(label)
            button.setCheckable(True)
            button.setToolTip(tip)
            button.clicked.connect(lambda checked=False, selected=mode: self.set_uv_editor_tool(selected))
            self.uv_tool_group.addButton(button)
            self.uv_tool_buttons[mode] = button
            toolbar.addWidget(button)
        self.uv_tool_buttons["select"].setChecked(True)
        self.uv_transform_status = QLabel("Select UV polygons, then choose Move, Rotate, or Scale.")
        toolbar.addWidget(self.uv_transform_status, 1)
        self.uv_select_all_button = QPushButton("Select All")
        self.uv_select_all_button.clicked.connect(lambda: self.uv_canvas.select_all_uv_faces())
        self.uv_clear_selection_button = QPushButton("Clear")
        self.uv_clear_selection_button.clicked.connect(lambda: self.uv_canvas.clear_uv_selection())
        toolbar.addWidget(self.uv_select_all_button)
        toolbar.addWidget(self.uv_clear_selection_button)
        layout.addLayout(toolbar)
        controls = QHBoxLayout()
        controls.addWidget(QLabel("Select islands in this editor; Shift-click adds more."))
        self.uv_padding = self._number(0.02, 0.0, 0.25)
        self.uv_padding.setSingleStep(0.005)
        self.uv_padding.setToolTip("Empty space reserved around each island and the 0–1 tile border.")
        controls.addWidget(QLabel("Padding"))
        controls.addWidget(self.uv_padding)
        self.uv_allow_rotation = QCheckBox("Allow 90° rotation")
        self.uv_allow_rotation.setChecked(True)
        self.uv_allow_rotation.setToolTip("Rotate islands in quarter turns when that improves shelf placement.")
        controls.addWidget(self.uv_allow_rotation)
        self.uv_show_diffuse = QCheckBox("Map Image Preview")
        self.uv_show_diffuse.setChecked(True)
        self.uv_show_diffuse.setToolTip("Show the selected material map image behind the UV layout. This is a raw image inspection, not renderer shading.")
        controls.addWidget(self.uv_show_diffuse)
        self.uv_map_role = QComboBox()
        for label, role in (("Diffuse", "diffuse"), ("Bump", "bump"), ("Normal", "normal"),
                            ("Specular", "specular"), ("Alpha", "alpha")):
            self.uv_map_role.addItem(label, role)
        self.uv_map_role.setToolTip("Select which assigned material image to inspect behind the UV layout.")
        controls.addWidget(self.uv_map_role)
        select_islands = QPushButton("Select UV Island(s)")
        select_islands.setToolTip("Expand the selected mesh faces to complete UV-connected islands.")
        select_islands.clicked.connect(self.select_uv_islands)
        controls.addWidget(select_islands)
        pack_islands = QPushButton("Pack Selected Islands")
        pack_islands.setToolTip(
            "Uniformly scale and shelf-pack islands seeded by selected mesh faces into the 0–1 tile. "
            "Packing uses axis-aligned island bounds and optional quarter-turn rotation."
        )
        pack_islands.clicked.connect(self.pack_uv_islands)
        controls.addWidget(pack_islands)
        reset = QPushButton("Reset View")
        reset.clicked.connect(lambda: self.uv_canvas.reset_view())
        controls.addWidget(reset)
        layout.addLayout(controls)
        self.uv_canvas = UVEditorCanvas(self)
        self.uv_show_diffuse.toggled.connect(self.set_uv_diffuse_preview)
        self.uv_map_role.currentIndexChanged.connect(self._sync_uv_map_role)
        layout.addWidget(self.uv_canvas, 1)
        self.uv_dock = self._dock("UV Editor", panel, Qt.DockWidgetArea.BottomDockWidgetArea)
        self.uv_dock.setMinimumHeight(220)
        self.uv_dock.hide()

    @staticmethod
    def _page_layout(title: str):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(QLabel(title))
        return page, layout

    def _create_page(self):
        page, layout = self._page_layout("Create Geometry")
        form = QFormLayout()
        # Drop the three dimension fields below their label when space is tight.
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.create_name = QLineEdit("Object")
        form.addRow("Name", self.create_name)
        self.dimensions = [self._number(2.0, 0.001, 100_000.0) for _ in range(3)]
        dims = QWidget()
        row = QHBoxLayout(dims)
        row.setContentsMargins(0, 0, 0, 0)
        for axis, field in zip("XYZ", self.dimensions):
            field.setPrefix(f"{axis} ")
            row.addWidget(field)
        self.dimensions_label = QLabel()
        self.dimensions_label.setText(f"Dimensions ({self.display_unit})")
        form.addRow(self.dimensions_label, dims)
        layout.addLayout(form)
        box = QGroupBox("Standard Primitives")
        grid = QGridLayout(box)
        for index, (label, op) in enumerate((
            ("Box", "box"), ("Sphere", "sphere"), ("Cylinder", "cylinder"),
            ("Cone", "cone"), ("Plane", "plane"), ("Torus", "torus"),
            ("Capsule", "capsule"),
        )):
            button = QPushButton(label)
            button.clicked.connect(lambda checked=False, operation=op: self.create_primitive(operation))
            grid.addWidget(button, index // 2, index % 2)
        layout.addWidget(CollapsibleSection.from_group(box, expanded=True))
        line_group = QGroupBox("Lines / Splines")
        line_form = QFormLayout(line_group)
        self.line_start = [self._number(0.0) for _ in range(3)]
        self.line_end = [self._number(2.0 if axis == 0 else 0.0) for axis in range(3)]
        for fields in (self.line_start, self.line_end):
            for axis, field in zip("XYZ", fields):
                field.setPrefix(f"{axis} ")
        self.line_radius = self._number(0.01, 0.0001, 1000.0)
        self.line_sides = QSpinBox()
        self.line_sides.setRange(3, 64)
        self.line_sides.setValue(8)
        line_form.addRow("Start position", self._number_triple(self.line_start))
        line_form.addRow("End position", self._number_triple(self.line_end))
        self.line_radius_label = QLabel(f"Tube radius ({self.display_unit})")
        line_form.addRow(self.line_radius_label, self.line_radius)
        line_form.addRow("Tube sides", self.line_sides)
        create_line = QPushButton("Create Editable Line")
        create_line.setToolTip("Create a UV-mapped tube mesh along the entered 3D line.")
        create_line.clicked.connect(self.create_line_object)
        line_form.addRow(create_line)
        layout.addWidget(CollapsibleSection.from_group(line_group))
        text_group = QGroupBox("3D Text")
        text_form = QFormLayout(text_group)
        self.text_content = QLineEdit("Nexus Studio")
        self.text_object_name = QLineEdit("3D Text")
        self.text_height = self._number(2.0, 0.001, 100_000.0)
        self.text_depth = self._number(0.1, 0.001, 100_000.0)
        self.font_path = QLineEdit()
        self.font_path.setReadOnly(True)
        font_row = QHBoxLayout()
        font_row.addWidget(self.font_path, 1)
        choose_font = QPushButton("Choose Font…")
        choose_font.clicked.connect(self.choose_text_font)
        font_row.addWidget(choose_font)
        text_form.addRow("Text", self.text_content)
        text_form.addRow("Object name", self.text_object_name)
        text_form.addRow("Font file (.ttf/.otf)", font_row)
        self.text_height_label = QLabel(f"Height ({self.display_unit})")
        self.text_depth_label = QLabel(f"Depth ({self.display_unit})")
        text_form.addRow(self.text_height_label, self.text_height)
        text_form.addRow(self.text_depth_label, self.text_depth)
        create_text = QPushButton("Create 3D Text Mesh")
        create_text.clicked.connect(self.create_text_object)
        text_form.addRow(create_text)
        layout.addWidget(CollapsibleSection.from_group(text_group))
        layout.addStretch(1)
        return page

    @staticmethod
    def _number(value: float, minimum: float = -100_000.0, maximum: float = 100_000.0):
        field = QDoubleSpinBox()
        field.setRange(minimum, maximum)
        field.setDecimals(4)
        field.setSingleStep(0.1)
        field.setValue(value)
        return field

    @staticmethod
    def _unit_to_meters(unit: str) -> float:
        return {"m": 1.0, "cm": 0.01, "in": 0.0254}[unit]

    def change_display_unit(self, index: int):
        new_unit = self.units_combo.itemData(index)
        if new_unit not in {"m", "cm", "in"} or new_unit == self.display_unit:
            return
        old_factor = self._unit_to_meters(self.display_unit)
        new_factor = self._unit_to_meters(new_unit)
        display_ratio = old_factor / new_factor
        self.display_unit = new_unit
        self._apply_display_unit_ranges()
        for field in self.dimensions:
            field.setValue(field.value() * display_ratio)
        for field in self.transform_fields["Position (m)"]:
            field.setValue(field.value() * display_ratio)
        for field in (self.face_distance, self.inset_amount, self.weld_distance, self.shell_thickness,
                      self.bevel_width,
                      *getattr(self, "vertex_delta_fields", []), self.text_height, self.text_depth,
                      *getattr(self, "line_start", []), *getattr(self, "line_end", []),
                      *([self.line_radius] if hasattr(self, "line_radius") else []),
                      *getattr(self, "rig_bone_head", []), *getattr(self, "rig_bone_tail", []),
                      *getattr(self, "rig_pose_translation", [])):
            field.setValue(field.value() * display_ratio)
        self.settings.setValue("standalone/display_unit", new_unit)
        self._schedule_session_save()
        self.dimensions_label.setText(f"Dimensions ({new_unit})")
        self.face_distance_label.setText(f"Extrude distance ({new_unit})")
        self.inset_amount_label.setText(f"Inset amount ({new_unit})")
        self.weld_distance_label.setText(f"Weld distance ({new_unit})")
        self.shell_thickness_label.setText(f"Total thickness ({new_unit})")
        self.bevel_width_label.setText(f"Bevel width ({new_unit})")
        if hasattr(self, "vertex_delta_label"):
            self.vertex_delta_label.setText(f"Move selected vertices / edge endpoints ({new_unit})")
        self.text_height_label.setText(f"Height ({new_unit})")
        self.text_depth_label.setText(f"Depth ({new_unit})")
        if hasattr(self, "line_radius_label"):
            self.line_radius_label.setText(f"Tube radius ({new_unit})")
        if hasattr(self, "rig_bone_head_label"):
            self.rig_bone_head_label.setText(f"Head ({new_unit})")
            self.rig_bone_tail_label.setText(f"Tail ({new_unit})")
            self.rig_pose_translation_label.setText(f"Bone translation offset ({new_unit})")
        if hasattr(self, "modifier_distance_labels"):
            for label, name in zip(self.modifier_distance_labels,
                                   ("Merge distance", "Bevel width", "Shell thickness")):
                label.setText(f"{name} ({new_unit})")
        for group in self.transform_unit_boxes:
            group.setTitle(f"Position ({new_unit})")
        self.refresh_scene()

    def _apply_display_unit_ranges(self):
        factor = self._unit_to_meters(self.display_unit)
        for field in self.dimensions + [self.text_height, self.text_depth]:
            field.setRange(0.001 / factor, 100_000.0 / factor)
        for field in self.transform_fields["Position (m)"]:
            field.setRange(-100_000.0 / factor, 100_000.0 / factor)
        self.face_distance.setRange(-100_000.0 / factor, 100_000.0 / factor)
        self.inset_amount.setRange(0.001 / factor, 100_000.0 / factor)
        self.weld_distance.setRange(0.000001 / factor, 100_000.0 / factor)
        self.shell_thickness.setRange(0.000001 / factor, 100_000.0 / factor)
        self.bevel_width.setRange(0.000001 / factor, 100_000.0 / factor)
        for field in (getattr(self, "modifier_mirror_merge", None),
                      getattr(self, "modifier_bevel_width", None),
                      getattr(self, "modifier_shell_thickness", None)):
            if field is not None:
                field.setRange(0.0 if field is getattr(self, "modifier_mirror_merge", None)
                               else 0.000001 / factor, 100_000.0 / factor)
        for field in getattr(self, "vertex_delta_fields", []):
            field.setRange(-100_000.0 / factor, 100_000.0 / factor)
        for field in (getattr(self, "rig_bone_head", []) + getattr(self, "rig_bone_tail", [])
                      + getattr(self, "rig_pose_translation", [])):
            field.setRange(-100_000.0 / factor, 100_000.0 / factor)

    def _refresh_modifier_controls(self, active):
        if not hasattr(self, "modifier_stack"):
            return
        selected_id = self.modifier_stack.currentData()
        blocker = QSignalBlocker(self.modifier_stack)
        self.modifier_stack.clear()
        if active is not None:
            for modifier in active.modifiers:
                label = modifier["name"] + (" (disabled)" if not modifier["enabled"] else "")
                self.modifier_stack.addItem(label, modifier["id"])
            restored_index = self.modifier_stack.findData(selected_id)
            if restored_index >= 0:
                self.modifier_stack.setCurrentIndex(restored_index)
        self.modifier_stack.setEnabled(active is not None and self.modifier_stack.count() > 0)
        del blocker
        self._load_modifier_controls()

    def _selected_modifier(self):
        obj = self.active_object()
        modifier_id = self.modifier_stack.currentData() if hasattr(self, "modifier_stack") else None
        if obj is None or modifier_id is None:
            return None, None
        modifier = next((item for item in obj.modifiers if item["id"] == modifier_id), None)
        return obj, modifier

    def _load_modifier_controls(self, *_args):
        if not hasattr(self, "modifier_stack"):
            return
        _obj, modifier = self._selected_modifier()
        enabled = modifier is not None
        self.modifier_enabled.setEnabled(enabled)
        blocker = QSignalBlocker(self.modifier_enabled)
        self.modifier_enabled.setChecked(bool(modifier and modifier["enabled"]))
        del blocker
        for widget, kind in (
            (self.modifier_axis, "mirror"), (self.modifier_mirror_merge, "mirror"),
            (self.modifier_bevel_width, "bevel"), (self.modifier_bevel_segments, "bevel"),
            (self.modifier_shell_thickness, "shell"),
            (self.modifier_subdivision_levels, "subdivision"),
        ):
            widget.setEnabled(enabled and modifier["type"] == kind)
        if modifier is None:
            return
        params = modifier["parameters"]
        factor = self._unit_to_meters(self.display_unit)
        if modifier["type"] == "mirror":
            self.modifier_axis.setCurrentText(params["axis"])
            self.modifier_mirror_merge.setValue(params["merge_distance"] / factor)
        elif modifier["type"] == "bevel":
            self.modifier_bevel_width.setValue(params["width"] / factor)
            self.modifier_bevel_segments.setValue(params["segments"])
        elif modifier["type"] == "shell":
            self.modifier_shell_thickness.setValue(params["thickness"] / factor)
        elif modifier["type"] == "subdivision":
            self.modifier_subdivision_levels.setValue(params["levels"])

    def add_modifier(self):
        obj = self.active_object()
        if obj is None:
            self.report_error("Select an object before adding a modifier.")
            return
        kind = self.modifier_type.currentData()
        factor = self._unit_to_meters(self.display_unit)
        parameters = {
            "mirror": {"axis": "X", "merge_distance": 0.0001 * factor},
            "bevel": {"width": 0.05 * factor, "segments": 1},
            "shell": {"thickness": 0.05 * factor},
            "subdivision": {"levels": 1},
        }[kind]
        name = {"mirror": "Mirror", "bevel": "Bevel", "shell": "Shell",
                "subdivision": "Catmull-Clark"}[kind]
        modifiers = [dict(item, parameters=dict(item["parameters"])) for item in obj.modifiers]
        modifiers.append({"id": str(uuid.uuid4()), "name": name, "type": kind,
                          "enabled": True, "parameters": parameters})
        self._run("set_object_modifiers", {"object_id": obj.id, "modifiers": modifiers})

    def apply_modifier_parameters(self, *_args):
        obj, modifier = self._selected_modifier()
        if obj is None or modifier is None:
            return
        modifiers = [dict(item, parameters=dict(item["parameters"])) for item in obj.modifiers]
        selected = next(item for item in modifiers if item["id"] == modifier["id"])
        selected["enabled"] = self.modifier_enabled.isChecked()
        factor = self._unit_to_meters(self.display_unit)
        if selected["type"] == "mirror":
            selected["parameters"] = {"axis": self.modifier_axis.currentText(),
                                       "merge_distance": self.modifier_mirror_merge.value() * factor}
        elif selected["type"] == "bevel":
            selected["parameters"] = {"width": self.modifier_bevel_width.value() * factor,
                                       "segments": self.modifier_bevel_segments.value()}
        elif selected["type"] == "shell":
            selected["parameters"] = {"thickness": self.modifier_shell_thickness.value() * factor}
        elif selected["type"] == "subdivision":
            selected["parameters"] = {"levels": self.modifier_subdivision_levels.value()}
        self._run("set_object_modifiers", {"object_id": obj.id, "modifiers": modifiers})

    def remove_modifier(self):
        obj, modifier = self._selected_modifier()
        if obj is not None and modifier is not None:
            modifiers = [dict(item, parameters=dict(item["parameters"]))
                         for item in obj.modifiers if item["id"] != modifier["id"]]
            self._run("set_object_modifiers", {"object_id": obj.id, "modifiers": modifiers})

    def move_modifier(self, delta: int):
        obj, modifier = self._selected_modifier()
        if obj is None or modifier is None:
            return
        modifiers = [dict(item, parameters=dict(item["parameters"])) for item in obj.modifiers]
        index = next(i for i, item in enumerate(modifiers) if item["id"] == modifier["id"])
        target = index + delta
        if not 0 <= target < len(modifiers):
            return
        modifiers[index], modifiers[target] = modifiers[target], modifiers[index]
        self._run("set_object_modifiers", {"object_id": obj.id, "modifiers": modifiers})

    def _modify_page(self):
        page, layout = self._page_layout("Selected Object")
        self.object_name = QLineEdit()
        name_row = QHBoxLayout()
        name_row.addWidget(self.object_name, 1)
        rename = QPushButton("Rename")
        rename.clicked.connect(self.rename_active)
        name_row.addWidget(rename)
        layout.addLayout(name_row)
        modifier_content = QWidget()
        modifier_layout = QVBoxLayout(modifier_content)
        modifier_layout.setContentsMargins(0, 0, 0, 0)
        self.modifier_stack = QComboBox()
        self.modifier_stack.setToolTip("Non-destructive modifiers on the selected object")
        modifier_layout.addWidget(self.modifier_stack)
        add_row = QHBoxLayout()
        self.modifier_type = QComboBox()
        for label, value in (("Mirror", "mirror"), ("Bevel", "bevel"),
                             ("Shell", "shell"), ("Subdivision", "subdivision")):
            self.modifier_type.addItem(label, value)
        add_row.addWidget(self.modifier_type, 1)
        add_modifier = QPushButton("Add")
        add_modifier.clicked.connect(self.add_modifier)
        add_row.addWidget(add_modifier)
        remove_modifier = QPushButton("Remove")
        remove_modifier.clicked.connect(self.remove_modifier)
        add_row.addWidget(remove_modifier)
        modifier_layout.addLayout(add_row)
        order_row = QHBoxLayout()
        for label, delta in (("Move Up", -1), ("Move Down", 1)):
            button = QPushButton(label)
            button.clicked.connect(lambda checked=False, amount=delta: self.move_modifier(amount))
            order_row.addWidget(button)
        self.modifier_enabled = QCheckBox("Enabled")
        self.modifier_enabled.setChecked(True)
        self.modifier_enabled.toggled.connect(self.apply_modifier_parameters)
        order_row.addWidget(self.modifier_enabled)
        modifier_layout.addLayout(order_row)
        self.modifier_axis = QComboBox()
        self.modifier_axis.addItems(["X", "Y", "Z"])
        self.modifier_mirror_merge = self._number(0.0001, 0.0, 1000.0)
        self.modifier_bevel_width = self._number(0.05, 0.000001, 100_000.0)
        self.modifier_bevel_segments = QSpinBox()
        self.modifier_bevel_segments.setRange(1, 16)
        self.modifier_shell_thickness = self._number(0.05, 0.000001, 100_000.0)
        self.modifier_subdivision_levels = QSpinBox()
        self.modifier_subdivision_levels.setRange(1, 3)
        self.modifier_subdivision_levels.setToolTip(
            "Catmull-Clark refinement levels; output is bounded to protect memory and responsiveness."
        )
        modifier_form = QFormLayout()
        modifier_form.addRow("Mirror axis", self.modifier_axis)
        self.modifier_distance_labels = [QLabel(f"{label} ({self.display_unit})")
                                         for label in ("Merge distance", "Bevel width", "Shell thickness")]
        modifier_form.addRow(self.modifier_distance_labels[0], self.modifier_mirror_merge)
        modifier_form.addRow(self.modifier_distance_labels[1], self.modifier_bevel_width)
        modifier_form.addRow("Bevel segments", self.modifier_bevel_segments)
        modifier_form.addRow(self.modifier_distance_labels[2], self.modifier_shell_thickness)
        modifier_form.addRow("Subdivision levels", self.modifier_subdivision_levels)
        modifier_layout.addLayout(modifier_form)
        apply_modifier = QPushButton("Apply Modifier Settings")
        apply_modifier.clicked.connect(self.apply_modifier_parameters)
        modifier_layout.addWidget(apply_modifier)
        self.modifier_stack.currentIndexChanged.connect(self._load_modifier_controls)
        layout.addWidget(CollapsibleSection("Modifier Stack", modifier_content, expanded=True))
        edit_level = QWidget()
        edit_level_layout = QVBoxLayout(edit_level)
        edit_level_layout.setContentsMargins(0, 0, 0, 0)
        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("Edit Level"))
        self.selection_mode = QComboBox()
        self.selection_mode.addItem("Object", "object")
        self.selection_mode.addItem("Vertex", "vertex")
        self.selection_mode.addItem("Edge", "edge")
        self.selection_mode.addItem("Polygon / Face", "face")
        self.selection_mode.currentIndexChanged.connect(self._set_selection_mode)
        mode_row.addWidget(self.selection_mode, 1)
        edit_level_layout.addLayout(mode_row)
        edit_level_buttons = QHBoxLayout()
        for label, mode in (("Vertices", "vertex"), ("Edges", "edge"), ("Polygons", "face")):
            button = QPushButton(label)
            button.clicked.connect(lambda checked=False, selected_mode=mode: self.set_component_edit_mode(selected_mode))
            edit_level_buttons.addWidget(button)
        edit_level_layout.addLayout(edit_level_buttons)
        layout.addWidget(CollapsibleSection("Edit Level", edit_level, expanded=True))
        self.transform_fields: dict[str, list[QDoubleSpinBox]] = {}
        self.transform_unit_boxes: list[QGroupBox] = []
        transform_content = QWidget()
        transform_layout = QVBoxLayout(transform_content)
        transform_layout.setContentsMargins(0, 0, 0, 0)
        for label in ("Position (m)", "Rotation (°)", "Scale"):
            box = QGroupBox(label)
            row = QHBoxLayout(box)
            fields = [self._number(0 if label != "Scale" else 1) for _ in range(3)]
            for axis, field in zip("XYZ", fields):
                field.setPrefix(f"{axis} ")
                if label == "Scale":
                    field.setRange(-1000.0, 1000.0)
                row.addWidget(field)
            self.transform_fields[label] = fields
            if label == "Position (m)":
                self.transform_unit_boxes.append(box)
            transform_layout.addWidget(box)
        apply_transform = QPushButton("Apply Numeric Transform")
        apply_transform.clicked.connect(self.apply_transform)
        transform_layout.addWidget(apply_transform)
        layout.addWidget(CollapsibleSection("Transform", transform_content, expanded=True))
        selection_sets = QGroupBox("Selection Sets")
        selection_set_layout = QVBoxLayout(selection_sets)
        self.selection_set_name = QLineEdit("Selection Set")
        self.selection_set_name.setMaxLength(128)
        self.selection_set_name.setToolTip(
            "Save the current object selection or the current vertex, edge, or polygon selection."
        )
        selection_set_layout.addWidget(self.selection_set_name)
        self.selection_set_combo = QComboBox()
        self.selection_set_combo.setToolTip("Saved object and mesh-component selections in this project")
        selection_set_layout.addWidget(self.selection_set_combo)
        selection_set_buttons = QHBoxLayout()
        save_selection_set = QPushButton("Save Set")
        save_selection_set.clicked.connect(self.save_selection_set)
        apply_selection_set = QPushButton("Select Set")
        apply_selection_set.clicked.connect(self.apply_selection_set)
        delete_selection_set = QPushButton("Delete Set")
        delete_selection_set.clicked.connect(self.delete_selection_set)
        for button in (save_selection_set, apply_selection_set, delete_selection_set):
            selection_set_buttons.addWidget(button)
        selection_set_layout.addLayout(selection_set_buttons)
        invert_selection = QPushButton("Invert Selection")
        invert_selection.setToolTip("Invert the current object, vertex, edge, or polygon selection")
        invert_selection.clicked.connect(self.invert_selection)
        selection_set_layout.addWidget(invert_selection)
        layout.addWidget(CollapsibleSection("Selection Sets", selection_sets))
        face_form = QFormLayout()
        face_content = QWidget()
        face_content_layout = QVBoxLayout(face_content)
        face_content_layout.setContentsMargins(0, 0, 0, 0)
        self.face_index = QSpinBox()
        self.face_index.setRange(0, 2_000_000)
        self.face_distance = self._number(0.25, -100_000.0, 100_000.0)
        self.inset_amount = self._number(0.1, 0.001, 100_000.0)
        face_form.addRow("Polygon index", self.face_index)
        self.face_distance_label = QLabel(f"Extrude distance ({self.display_unit})")
        self.inset_amount_label = QLabel(f"Inset amount ({self.display_unit})")
        face_form.addRow(self.face_distance_label, self.face_distance)
        face_form.addRow(self.inset_amount_label, self.inset_amount)
        face_content_layout.addLayout(face_form)
        face_buttons = QHBoxLayout()
        extrude = QPushButton("Extrude")
        extrude.clicked.connect(self.extrude_selected_face)
        inset = QPushButton("Inset")
        inset.clicked.connect(self.inset_selected_face)
        face_buttons.addWidget(extrude)
        face_buttons.addWidget(inset)
        triangulate = QPushButton("Triangulate")
        triangulate.setToolTip("Split selected planar polygons into triangles while preserving their UV corners.")
        triangulate.clicked.connect(self.triangulate_selected_faces)
        face_buttons.addWidget(triangulate)
        delete_faces = QPushButton("Delete Polygons")
        delete_faces.clicked.connect(self.delete_selected_faces)
        face_buttons.addWidget(delete_faces)
        flip_faces = QPushButton("Flip Normals")
        flip_faces.clicked.connect(self.flip_selected_faces)
        face_buttons.addWidget(flip_faces)
        face_content_layout.addLayout(face_buttons)
        knife_form = QFormLayout()
        self.knife_first_edge = QSpinBox()
        self.knife_first_edge.setRange(0, 4095)
        self.knife_first_factor = self._number(0.5, 0.001, 0.999)
        self.knife_second_edge = QSpinBox()
        self.knife_second_edge.setRange(0, 4095)
        self.knife_second_factor = self._number(0.5, 0.001, 0.999)
        knife_form.addRow("First edge corner / position", self._edge_fraction_row(
            self.knife_first_edge, self.knife_first_factor))
        knife_form.addRow("Second edge corner / position", self._edge_fraction_row(
            self.knife_second_edge, self.knife_second_factor))
        face_content_layout.addLayout(knife_form)
        knife_cut = QPushButton("Knife Cut Selected Polygon")
        knife_cut.setToolTip(
            "Cut one polygon between two of its perimeter edges. Edge corner numbers are zero-based; "
            "positions run from 0 to 1 along each edge. Shared edge points and UVs are preserved."
        )
        knife_cut.clicked.connect(self.knife_cut_selected_face)
        face_content_layout.addWidget(knife_cut)
        layout.addWidget(CollapsibleSection("Polygon Editing", face_content, expanded=True))
        cloth_content = QWidget()
        cloth_layout = QVBoxLayout(cloth_content)
        cloth_layout.setContentsMargins(0, 0, 0, 0)
        cloth_layout.addWidget(self._notice_label(
            "Cloth uses a bounded CPU mass-spring drape. Use a subdivided, open sheet for useful folds. "
            "Selected mesh vertices become pins; with no vertex selection, the upper edge is pinned. "
            "Each simulation is one undoable bake, not timeline playback."
        ))
        cloth_form = QFormLayout()
        self.cloth_gravity = self._number(9.81, -100.0, 100.0)
        self.cloth_steps = QSpinBox()
        self.cloth_steps.setRange(1, 240)
        self.cloth_steps.setValue(120)
        cloth_form.addRow("Gravity (m/s²)", self.cloth_gravity)
        cloth_form.addRow("Simulation steps", self.cloth_steps)
        self.cloth_sheet_width = self._number(2.0, 0.01, 10_000.0)
        self.cloth_sheet_depth = self._number(2.0, 0.01, 10_000.0)
        self.cloth_sheet_height = self._number(2.0, -10_000.0, 10_000.0)
        self.cloth_sheet_segments = QSpinBox()
        self.cloth_sheet_segments.setRange(2, 64)
        self.cloth_sheet_segments.setValue(16)
        cloth_form.addRow(f"Sheet width ({self.display_unit})", self.cloth_sheet_width)
        cloth_form.addRow(f"Sheet depth ({self.display_unit})", self.cloth_sheet_depth)
        cloth_form.addRow(f"Start height ({self.display_unit})", self.cloth_sheet_height)
        cloth_form.addRow("Grid segments per side", self.cloth_sheet_segments)
        cloth_layout.addLayout(cloth_form)
        create_cloth_sheet = QPushButton("Create Ready-to-Drape Sheet")
        create_cloth_sheet.clicked.connect(self.create_cloth_sheet)
        cloth_layout.addWidget(create_cloth_sheet)
        cloth_buttons = QHBoxLayout()
        make_cloth = QPushButton("Make Selected Mesh Cloth")
        make_cloth.clicked.connect(self.make_selected_cloth)
        simulate_cloth = QPushButton("Simulate / Drape")
        simulate_cloth.clicked.connect(self.simulate_selected_cloth)
        cloth_buttons.addWidget(make_cloth)
        cloth_buttons.addWidget(simulate_cloth)
        cloth_layout.addLayout(cloth_buttons)
        layout.addWidget(CollapsibleSection("Cloth Simulation", cloth_content))
        shell_group = QGroupBox("Shell / Solidify")
        shell_layout = QFormLayout(shell_group)
        self.shell_thickness = self._number(0.05, 0.000001, 100_000.0)
        self.shell_thickness_label = QLabel(f"Total thickness ({self.display_unit})")
        shell_layout.addRow(self.shell_thickness_label, self.shell_thickness)
        shell_button = QPushButton("Add Shell")
        shell_button.setToolTip(
            "Create inner and outer surfaces and close open boundaries. Check for self-intersections after thickening."
        )
        shell_button.clicked.connect(self.solidify_active_mesh)
        shell_layout.addRow(shell_button)
        layout.addWidget(CollapsibleSection("Shell / Solidify", shell_group))
        weld_group = QGroupBox("Editable Mesh")
        weld_layout = QFormLayout(weld_group)
        self.bevel_width = self._number(0.05, 0.000001, 100_000.0)
        self.bevel_width_label = QLabel(f"Bevel width ({self.display_unit})")
        weld_layout.addRow(self.bevel_width_label, self.bevel_width)
        self.bevel_segments = QSpinBox()
        self.bevel_segments.setRange(1, 16)
        self.bevel_segments.setValue(1)
        self.bevel_segments.setToolTip("More segments create a smoother multi-step bevel profile.")
        weld_layout.addRow("Bevel segments", self.bevel_segments)
        bevel_button = QPushButton("Bevel All Edges")
        bevel_button.setToolTip(
            "Destructively bevel every edge on a closed, consistently wound manifold mesh. "
            "Multi-segment profiles use a bounded quadratic curve approximation."
        )
        bevel_button.clicked.connect(self.bevel_active_mesh)
        weld_layout.addRow(bevel_button)
        selected_bevel = QPushButton("Bevel Selected Edges")
        selected_bevel.setToolTip(
            "Chamfer selected, non-touching edges on a closed convex manifold. "
            "The selected edge band is split into the chosen number of profile segments."
        )
        selected_bevel.clicked.connect(self.bevel_selected_edges)
        weld_layout.addRow(selected_bevel)
        boolean_group = QGroupBox("Boolean (Closed Meshes)")
        boolean_layout = QFormLayout(boolean_group)
        self.boolean_mode = QComboBox()
        for label, value in (("Union", "union"), ("Difference (Target − Cutter)", "difference"),
                             ("Intersection", "intersection")):
            self.boolean_mode.addItem(label, value)
        boolean_layout.addRow("Operation", self.boolean_mode)
        self.boolean_remove_cutter = QCheckBox("Delete cutter after success")
        self.boolean_remove_cutter.setToolTip(
            "Off by default so the source mesh stays available. Protected cutters cannot be removed."
        )
        boolean_layout.addRow(self.boolean_remove_cutter)
        boolean_button = QPushButton("Apply to Active Target")
        boolean_button.setToolTip(
            "Use the active object as target and the other selected mesh as cutter. "
            "Both inputs must be closed, oriented manifolds. The target material is retained; "
            "per-face material slots are not supported yet. UV data is carried through the result."
        )
        boolean_button.clicked.connect(self.boolean_selected_meshes)
        boolean_layout.addRow(boolean_button)
        weld_layout.addRow(boolean_group)
        self.weld_distance = self._number(0.001, 0.000001, 100_000.0)
        self.weld_distance_label = QLabel(f"Weld distance ({self.display_unit})")
        weld_layout.addRow(self.weld_distance_label, self.weld_distance)
        weld = QPushButton("Weld by Distance")
        weld.setToolTip("Merge nearby vertices across the entire active mesh within the chosen tolerance.")
        weld.clicked.connect(self.weld_active_mesh)
        weld_layout.addRow(weld)
        merge_selected = QPushButton("Merge Selected Vertices at Center")
        merge_selected.setToolTip(
            "Merge the selected vertices at their centroid while retaining valid polygon UV corners."
        )
        merge_selected.clicked.connect(self.merge_selected_vertices)
        weld_layout.addRow(merge_selected)
        layout.addWidget(CollapsibleSection("Editable Mesh Tools", weld_group))
        vertex_group = QGroupBox("Component Editing")
        vertex_layout = QVBoxLayout(vertex_group)
        self.vertex_delta_label = QLabel(f"Move selected vertices / edge endpoints ({self.display_unit})")
        vertex_layout.addWidget(self.vertex_delta_label)
        vertex_form = QFormLayout()
        self.vertex_delta_fields = [self._number(0.0) for _ in range(3)]
        for axis, field in zip("XYZ", self.vertex_delta_fields):
            field.setPrefix(f"{axis} ")
            vertex_form.addRow(field)
        vertex_layout.addLayout(vertex_form)
        move_vertices = QPushButton("Move Selected Vertices")
        move_vertices.clicked.connect(self.move_selected_vertices)
        vertex_layout.addWidget(move_vertices)
        move_edges = QPushButton("Move Selected Edges")
        move_edges.clicked.connect(self.move_selected_edges)
        vertex_layout.addWidget(move_edges)
        delete_vertices = QPushButton("Delete Selected Vertices and Attached Polygons")
        delete_vertices.clicked.connect(self.delete_selected_vertices)
        vertex_layout.addWidget(delete_vertices)
        select_element = QPushButton("Select Connected Element")
        select_element.setToolTip(
            "Expand selected polygons across shared mesh edges to their connected surface element."
        )
        select_element.clicked.connect(self.select_connected_element)
        vertex_layout.addWidget(select_element)
        select_borders = QPushButton("Select Open Borders")
        select_borders.setToolTip("Select every mesh edge used by exactly one polygon.")
        select_borders.clicked.connect(self.select_open_borders)
        vertex_layout.addWidget(select_borders)
        select_loop = QPushButton("Select Edge Loop")
        select_loop.setToolTip("Continue selected edges through opposite edges of adjacent quad polygons")
        select_loop.clicked.connect(self.select_edge_loop)
        vertex_layout.addWidget(select_loop)
        self.loop_cut_factor = self._number(0.5, 0.001, 0.999)
        loop_cut_row = QHBoxLayout()
        loop_cut_row.addWidget(QLabel("Cut position"))
        loop_cut_row.addWidget(self.loop_cut_factor)
        vertex_layout.addLayout(loop_cut_row)
        loop_cut_button = QPushButton("Insert Quad Loop Cut")
        loop_cut_button.setToolTip(
            "Insert new geometry through connected quad faces starting from selected edges. "
            "Non-quad faces stop the loop; cut points are shared across adjacent faces."
        )
        loop_cut_button.clicked.connect(self.insert_loop_cut)
        vertex_layout.addWidget(loop_cut_button)
        subdivision_row = QHBoxLayout()
        self.edge_subdivision_segments = QSpinBox()
        self.edge_subdivision_segments.setRange(2, 64)
        self.edge_subdivision_segments.setValue(2)
        self.edge_subdivision_segments.setToolTip("Number of resulting segments on each selected edge")
        subdivision_row.addWidget(QLabel("Edge segments"))
        subdivision_row.addWidget(self.edge_subdivision_segments)
        vertex_layout.addLayout(subdivision_row)
        subdivide_edges = QPushButton("Subdivide Selected Edges")
        subdivide_edges.setToolTip(
            "Split selected edges evenly, interpolate face UVs, and select the resulting edge chains."
        )
        subdivide_edges.clicked.connect(self.subdivide_selected_edges)
        vertex_layout.addWidget(subdivide_edges)
        extrude_boundary = QPushButton("Extrude Selected Boundary Edges")
        extrude_boundary.setToolTip(
            "Create UV-mapped wall faces from closed open-edge loops using the X, Y, and Z offsets above."
        )
        extrude_boundary.clicked.connect(self.extrude_selected_boundary_edges)
        vertex_layout.addWidget(extrude_boundary)
        fill_boundary = QPushButton("Fill Selected Boundary")
        fill_boundary.clicked.connect(self.fill_selected_boundary)
        vertex_layout.addWidget(fill_boundary)
        bridge_boundaries = QPushButton("Bridge Selected Boundaries")
        bridge_boundaries.setToolTip(
            "Connect exactly two equally sized open boundary loops on the active mesh."
        )
        bridge_boundaries.clicked.connect(self.bridge_selected_boundaries)
        vertex_layout.addWidget(bridge_boundaries)
        transform_form = QFormLayout()
        self.vertex_scale_fields = [self._number(1.0, -1000.0, 1000.0) for _ in range(3)]
        self.vertex_rotation_fields = [self._number(0.0, -36_000.0, 36_000.0) for _ in range(3)]
        transform_form.addRow("Scale X / Y / Z", self._number_triple(self.vertex_scale_fields))
        transform_form.addRow("Rotate X / Y / Z (°)", self._number_triple(self.vertex_rotation_fields))
        vertex_layout.addWidget(QLabel("Scale and rotate around the selected component centroid."))
        vertex_layout.addLayout(transform_form)
        transform_vertices = QPushButton("Scale / Rotate Selected Components")
        transform_vertices.clicked.connect(self.transform_selected_components)
        vertex_layout.addWidget(transform_vertices)
        layout.addWidget(CollapsibleSection("Component Editing", vertex_group))
        object_buttons = QHBoxLayout()
        duplicate = QPushButton("Duplicate")
        duplicate.clicked.connect(self.duplicate_active)
        delete = QPushButton("Delete")
        delete.clicked.connect(self.delete_active)
        object_buttons.addWidget(duplicate)
        object_buttons.addWidget(delete)
        object_actions = QWidget()
        object_actions.setLayout(object_buttons)
        layout.addWidget(CollapsibleSection("Object Actions", object_actions))
        layout.addStretch(1)
        return page

    def _uv_material_page(self):
        """Dedicated UV and traditional material workspace."""
        page, layout = self._page_layout("UV Mapping and Materials")

        uv_group = QWidget()
        uv_layout = QVBoxLayout(uv_group)
        uv_layout.setContentsMargins(0, 0, 0, 0)
        self.uv_info = QLabel("UV Map: select a mesh object to inspect its mapping.")
        self.uv_info.setWordWrap(True)
        uv_layout.addWidget(self.uv_info)
        uv_form = QFormLayout()
        self.uv_projection = QComboBox()
        for label, value in (("Planar", "planar"), ("Box", "box"),
                             ("Cylindrical", "cylindrical"), ("Spherical", "spherical")):
            self.uv_projection.addItem(label, value)
        self.uv_projection.setToolTip("Choose how to generate UV coordinates for the active mesh")
        uv_form.addRow("Projection type", self.uv_projection)
        uv_name_row = QHBoxLayout()
        self.uv_map_name = QLineEdit("UVMap_Nexus")
        self.uv_axis = QComboBox()
        for axis in ("X", "Y", "Z"):
            self.uv_axis.addItem(axis, axis)
        uv_name_row.addWidget(self.uv_map_name, 1)
        uv_name_row.addWidget(self.uv_axis)
        uv_form.addRow("Map name / axis", uv_name_row)
        self.uv_map_select = QComboBox()
        self.uv_map_select.currentIndexChanged.connect(self.set_active_uv_map_from_ui)
        uv_form.addRow("Active map", self.uv_map_select)
        self.uv_scale = [self._number(1.0, -100_000.0, 100_000.0) for _ in range(2)]
        self.uv_rotation = self._number(0.0)
        self.uv_offset = [self._number(0.0) for _ in range(2)]
        uv_form.addRow("Scale U / V", self._number_pair(self.uv_scale))
        uv_form.addRow("Rotation (degrees)", self.uv_rotation)
        uv_form.addRow("Offset U / V", self._number_pair(self.uv_offset))
        uv_layout.addLayout(uv_form)
        uv_buttons = QHBoxLayout()
        create_uv = QPushButton("Create UV Map")
        create_uv.clicked.connect(self.create_planar_uv)
        apply_uv = QPushButton("Apply UV Transform")
        apply_uv.clicked.connect(self.apply_uv_transform)
        uv_buttons.addWidget(create_uv)
        uv_buttons.addWidget(apply_uv)
        uv_layout.addLayout(uv_buttons)
        transform_selected_uvs = QPushButton("Transform Selected Polygons")
        transform_selected_uvs.clicked.connect(self.apply_selected_uv_transform)
        uv_layout.addWidget(transform_selected_uvs)
        open_uv_editor = QPushButton("Open UV Editor")
        open_uv_editor.clicked.connect(self.open_uv_editor)
        uv_layout.addWidget(open_uv_editor)
        layout.addWidget(CollapsibleSection("UV Mapping", uv_group, expanded=True))

        material_group = QWidget()
        material_layout = QVBoxLayout(material_group)
        material_layout.setContentsMargins(0, 0, 0, 0)
        self.material_name = QLineEdit("Material")
        self.material_name.setPlaceholderText("Material name")
        material_layout.addWidget(QLabel("Material name"))
        material_layout.addWidget(self.material_name)
        material_layout.addWidget(QLabel("Select a material from the active project:"))
        self.material_select = QComboBox()
        self.material_select.setToolTip("Choose a project material to inspect or assign to the object or selected faces.")
        self.material_select.currentIndexChanged.connect(self._material_picker_changed)
        material_layout.addWidget(self.material_select)
        self.material_color_swatch = QLabel("Diffuse color preview")
        self.material_color_swatch.setMinimumHeight(28)
        self.material_color_swatch.setAlignment(Qt.AlignmentFlag.AlignCenter)
        material_layout.addWidget(self.material_color_swatch)
        self.material_map_role = QComboBox()
        for label, role in (("Diffuse", "diffuse"), ("Bump", "bump"), ("Normal", "normal"),
                            ("Specular", "specular"), ("Alpha", "alpha")):
            self.material_map_role.addItem(label, role)
        self.material_map_role.setToolTip("Choose the traditional image-map role to inspect, assign, replace or remove.")
        self.material_map_role.currentIndexChanged.connect(self._refresh_diffuse_texture_status)
        material_layout.addWidget(self.material_map_role)
        for label, handler in (
            ("Create New Material and Assign", self.create_assign_material),
            ("Assign Material to Object", self.assign_selected_material),
            ("Assign to Selected Faces", self.assign_material_to_selected_faces),
            ("Use Object Material on Faces", self.reset_selected_face_material),
            ("Select Objects Using Material", self.select_objects_using_material),
            ("Select Faces Using Material", self.select_faces_using_material),
            ("Diffuse Color…", self.choose_diffuse_color),
            ("Load / Replace Selected Map…", self.load_material_map),
            ("Remove Selected Map", self.clear_material_map),
        ):
            button = QPushButton(label)
            button.clicked.connect(handler)
            material_layout.addWidget(button)
        self.diffuse_texture_status = QLabel("Select a material map.")
        self.diffuse_texture_status.setWordWrap(True)
        material_layout.addWidget(self.diffuse_texture_status)
        material_layout.addWidget(self._notice_label(
            "Workflow: choose a material, choose a map slot, load an image, assign it to the object or selected faces, "
            "then edit its UVs in the UV Editor. New objects start without UVs; create a projection first. "
            "All five map roles are embedded in .nexus files. The GPU viewport and bounded CPU fallback preview diffuse "
            "images only. UV Map Image Preview can inspect any assigned role as a raw image. OBJ/MTL imports and exports all five roles. COLLADA import/export "
            "and the OpenSim upload path currently support diffuse only; other roles are retained in the project "
            "but are not rendered or transferred by those paths."
        ))
        layout.addWidget(CollapsibleSection("Traditional Materials", material_group, expanded=True))
        fabric_content = QWidget()
        fabric_layout = QVBoxLayout(fabric_content)
        fabric_layout.setContentsMargins(0, 0, 0, 0)
        self.fabric_preset = QComboBox()
        for label, key, color in (
            ("Cotton Weave", "cotton", "#c8c0b2"),
            ("Denim", "denim", "#41678f"),
            ("Canvas", "canvas", "#b19a6d"),
            ("Silk", "silk", "#c9a7b4"),
            ("Wool", "wool", "#77736b"),
            ("Linen", "linen", "#b9ad8d"),
        ):
            self.fabric_preset.addItem(label, (key, color))
        fabric_layout.addWidget(self.fabric_preset)
        apply_fabric = QPushButton("Create and Assign Fabric")
        apply_fabric.setToolTip(
            "Creates an embedded, repeating woven diffuse texture and assigns it to the selected object."
        )
        apply_fabric.clicked.connect(self.create_assign_fabric)
        fabric_layout.addWidget(apply_fabric)
        fabric_layout.addWidget(self._notice_label(
            "Fabric presets use classic diffuse textures, not required PBR maps. The procedural weave is a starting "
            "surface; edit or replace it with production fabric imagery as needed."
        ))
        layout.addWidget(CollapsibleSection("Fabric Presets", fabric_content))
        layout.addStretch(1)
        return page

    @staticmethod
    def _number_pair(fields):
        widget = QWidget()
        row = QHBoxLayout(widget)
        row.setContentsMargins(0, 0, 0, 0)
        for axis, field in zip(("U", "V"), fields):
            field.setPrefix(f"{axis} ")
            row.addWidget(field)
        return widget

    @staticmethod
    def _edge_fraction_row(edge, factor):
        widget = QWidget()
        row = QHBoxLayout(widget)
        row.setContentsMargins(0, 0, 0, 0)
        edge.setPrefix("Edge ")
        factor.setPrefix("t ")
        row.addWidget(edge)
        row.addWidget(factor)
        return widget

    @staticmethod
    def _number_triple(fields):
        widget = QWidget()
        row = QHBoxLayout(widget)
        row.setContentsMargins(0, 0, 0, 0)
        for axis, field in zip("XYZ", fields):
            field.setPrefix(f"{axis} ")
            row.addWidget(field)
        return widget

    def _hierarchy_page(self):
        page, layout = self._page_layout("Object Relationships")
        parent_group = QGroupBox("Parenting")
        parent_layout = QVBoxLayout(parent_group)
        parent_layout.addWidget(QLabel("Select one or more child objects in Scene Explorer, then select a parent."))
        parent = QPushButton("Parent Selected to Active")
        parent.clicked.connect(self.parent_selected)
        unparent = QPushButton("Unparent Selected")
        unparent.clicked.connect(self.unparent_selected)
        parent_layout.addWidget(parent)
        parent_layout.addWidget(unparent)
        layout.addWidget(CollapsibleSection.from_group(parent_group, expanded=True))
        align_group = QGroupBox("Align Selected to Active")
        align_layout = QVBoxLayout(align_group)
        align_layout.addWidget(QLabel("Match the selected objects' world-space bounding-box anchor to the active object."))
        self.align_anchor = QComboBox()
        for label, value in (("Minimum edge", "minimum"), ("Center", "center"), ("Maximum edge", "maximum")):
            self.align_anchor.addItem(label, value)
        align_layout.addWidget(QLabel("Anchor"))
        align_layout.addWidget(self.align_anchor)
        self.align_axes: list[QCheckBox] = []
        axes_row = QHBoxLayout()
        for axis, label in enumerate(("X", "Y", "Z")):
            checkbox = QCheckBox(label)
            checkbox.setChecked(axis == 0)
            self.align_axes.append(checkbox)
            axes_row.addWidget(checkbox)
        align_layout.addWidget(QLabel("World axes"))
        align_layout.addLayout(axes_row)
        align_button = QPushButton("Align Selected")
        align_button.clicked.connect(self.align_selected_to_active)
        align_layout.addWidget(align_button)
        layout.addWidget(CollapsibleSection.from_group(align_group))
        distribute_group = QGroupBox("Distribute Selected Evenly")
        distribute_layout = QVBoxLayout(distribute_group)
        distribute_layout.addWidget(QLabel("Space object anchors evenly along one world axis; outer objects stay in place."))
        self.distribute_axis = QComboBox()
        for label, axis in (("World X", 0), ("World Y", 1), ("World Z", 2)):
            self.distribute_axis.addItem(label, axis)
        distribute_layout.addWidget(self.distribute_axis)
        self.distribute_anchor = QComboBox()
        for label, value in (("Minimum edge", "minimum"), ("Center", "center"), ("Maximum edge", "maximum")):
            self.distribute_anchor.addItem(label, value)
        distribute_layout.addWidget(QLabel("Anchor to space evenly"))
        distribute_layout.addWidget(self.distribute_anchor)
        distribute_button = QPushButton("Distribute Selected")
        distribute_button.clicked.connect(self.distribute_selected)
        distribute_layout.addWidget(distribute_button)
        layout.addWidget(CollapsibleSection.from_group(distribute_group))
        layout.addStretch(1)
        return page

    def _motion_page(self):
        page, layout = self._page_layout("Animation and Motion")
        layout.addWidget(self._notice_label(
            "Create a clip, pose a bound skeleton in the Avatar tab, and key the selected bone at the chosen frame. "
            "Supported legacy Blender pose-bone Action curves can also be imported. Playback and frame stepping preview translation and Euler/quaternion rotation. "
            "Second Life .anim export supports documented rotation and mPelvis translation tracks. BVH export can bake the selected clip with a chosen sample rate. "
            "Review exported animation in a compatible viewer before use; it has not been validated in-world."
        ))
        clip_group = QGroupBox("Animation Clip")
        clip_form = QFormLayout(clip_group)
        self.animation_clip_name = QLineEdit("New Animation")
        self.animation_clip_fps = self._number(24.0, 0.001, 1000.0)
        clip_form.addRow("Name", self.animation_clip_name)
        clip_form.addRow("Frame rate", self.animation_clip_fps)
        create_clip = QPushButton("Create Clip")
        create_clip.clicked.connect(self.create_animation_clip)
        clip_form.addRow(create_clip)
        self.animation_clip_combo = QComboBox()
        self.animation_clip_combo.currentIndexChanged.connect(self._sync_animation_frame)
        clip_form.addRow("Active clip", self.animation_clip_combo)
        self.motion_skeleton_combo = QComboBox()
        self.motion_skeleton_combo.currentIndexChanged.connect(self._refresh_motion_bones)
        clip_form.addRow("Animation target skeleton", self.motion_skeleton_combo)
        target_buttons = _ButtonGrid(1)
        self.add_viewer_animation_target_button = QPushButton("Add canonical SL animation skeleton")
        self.add_viewer_animation_target_button.setToolTip(
            "Adds the pinned single-root Viewer animation hierarchy as a separate, unbound target. "
            "It does not change imported mesh rigs."
        )
        self.add_viewer_animation_target_button.clicked.connect(self.add_viewer_animation_target)
        self.viewer_arm_raise_button = QPushButton("Create bilateral arm-raise example")
        self.viewer_arm_raise_button.clicked.connect(self.create_viewer_arm_raise_example)
        self.viewer_walk_button = QPushButton("Create looping walk-in-place example")
        self.viewer_walk_button.clicked.connect(self.create_viewer_walk_example)
        target_buttons.append(self.add_viewer_animation_target_button)
        target_buttons.append(self.viewer_arm_raise_button)
        target_buttons.append(self.viewer_walk_button)
        clip_form.addRow("Canonical SL target", target_buttons)
        self.motion_bone_combo = QComboBox()
        clip_form.addRow("Target joint for pose key", self.motion_bone_combo)
        self.animation_frame_control = self._number(1.0, -1_000_000.0, 1_000_000.0)
        clip_form.addRow("Frame", self.animation_frame_control)
        playback = _ButtonGrid(3)
        self.animation_play_button = QPushButton("Play")
        self.animation_pause_button = QPushButton("Pause")
        self.animation_stop_button = QPushButton("Stop / Restore")
        self.animation_previous_button = QPushButton("◀ Frame")
        self.animation_next_button = QPushButton("Frame ▶")
        self.animation_play_button.clicked.connect(self.play_animation)
        self.animation_pause_button.clicked.connect(self.pause_animation)
        self.animation_stop_button.clicked.connect(self.stop_animation_playback)
        self.animation_previous_button.clicked.connect(lambda: self.step_animation_frame(-1))
        self.animation_next_button.clicked.connect(lambda: self.step_animation_frame(1))
        for button in (self.animation_play_button, self.animation_pause_button,
                       self.animation_stop_button, self.animation_previous_button,
                       self.animation_next_button):
            playback.append(button)
        clip_form.addRow("Playback", playback)
        playback_options = QHBoxLayout()
        self.animation_loop_checkbox = QCheckBox("Loop")
        self.animation_loop_checkbox.setChecked(True)
        self.animation_speed_combo = QComboBox()
        for label, speed in (("0.25×", 0.25), ("0.5×", 0.5), ("1×", 1.0), ("2×", 2.0)):
            self.animation_speed_combo.addItem(label, speed)
        self.animation_speed_combo.setCurrentIndex(2)
        playback_options.addWidget(self.animation_loop_checkbox)
        playback_options.addWidget(QLabel("Speed"))
        playback_options.addWidget(self.animation_speed_combo)
        clip_form.addRow("Playback options", playback_options)
        self.animation_export_priority = QComboBox()
        for priority in range(5):
            self.animation_export_priority.addItem(f"Priority {priority}", priority)
        self.animation_export_priority.setCurrentIndex(2)
        self.animation_export_ease_in = self._number(0.0, 0.0, 60.0)
        self.animation_export_ease_out = self._number(0.0, 0.0, 60.0)
        export_options = QHBoxLayout()
        export_options.addWidget(self.animation_export_priority)
        export_options.addWidget(QLabel("Ease in (s)"))
        export_options.addWidget(self.animation_export_ease_in)
        export_options.addWidget(QLabel("Ease out (s)"))
        export_options.addWidget(self.animation_export_ease_out)
        clip_form.addRow("Second Life export", export_options)
        export_anim = QPushButton("Export Second Life .anim…")
        export_anim.clicked.connect(self.export_sl_animation)
        clip_form.addRow(export_anim)
        import_anim = QPushButton("Import Second Life .anim to selected target…")
        import_anim.setToolTip(
            "Imports supported Viewer rotation and mPelvis position tracks onto the explicitly selected, "
            "canonical Viewer animation skeleton. Imported DAE controller skeletons are not retargeted."
        )
        import_anim.clicked.connect(self.import_sl_animation)
        clip_form.addRow(import_anim)
        self.bvh_target_combo = QComboBox()
        self.bvh_target_combo.addItem("General BVH (Z-up, meters)", "generic")
        self.bvh_target_combo.addItem("SL-style BVH (Z-up, inches; verify target)", "sl_upload")
        self.bvh_target_combo.addItem("Pinned SL Viewer animation skeleton (inches, hip root)", "sl_viewer")
        self.bvh_sample_rate = self._number(30.0, 1.0, 240.0)
        bvh_options = QHBoxLayout()
        bvh_options.addWidget(self.bvh_target_combo, 2)
        bvh_options.addWidget(QLabel("Sample rate"))
        bvh_options.addWidget(self.bvh_sample_rate, 1)
        clip_form.addRow("BVH target", bvh_options)
        export_bvh_button = QPushButton("Export BVH…")
        export_bvh_button.clicked.connect(self.export_bvh_animation)
        clip_form.addRow(export_bvh_button)
        key_pose = QPushButton("Key Selected Bone Pose")
        key_pose.setToolTip("Store the selected bone's current translation and Euler rotation as six editable animation curves.")
        key_pose.clicked.connect(self.key_selected_bone_pose)
        clip_form.addRow(key_pose)
        set_frame = QPushButton("Evaluate Frame")
        set_frame.clicked.connect(self.evaluate_animation_frame)
        clip_form.addRow(set_frame)
        self.animation_status = QLabel("No animation clips in this project.")
        self.animation_status.setWordWrap(True)
        clip_form.addRow(self.animation_status)
        layout.addWidget(CollapsibleSection.from_group(clip_group, expanded=True))
        test_group = QGroupBox("Avatar / Clothing Test Animations (up to 3)")
        test_form = QFormLayout(test_group)
        self.animation_test_slots = []
        for slot in range(3):
            combo = QComboBox()
            combo.currentIndexChanged.connect(lambda _index, field=combo: self._select_test_animation(field))
            self.animation_test_slots.append(combo)
            test_form.addRow(f"Test slot {slot + 1}", combo)
        layout.addWidget(CollapsibleSection.from_group(test_group))
        self.animation_keys = QTreeWidget()
        self.animation_keys.setHeaderLabels(["Bone", "Channel", "Axis", "Frame", "Value", "Interpolation"])
        self.animation_keys.itemSelectionChanged.connect(self._select_animation_key)
        self.animation_keys.setMinimumHeight(120)
        keys_group = QGroupBox("Keyframes")
        keys_layout = QVBoxLayout(keys_group)
        keys_layout.addWidget(QLabel("Clip keyframes (first 10,000 shown)"))
        keys_layout.addWidget(self.animation_keys)
        key_edit = QHBoxLayout()
        self.animation_key_value = self._number(0.0, -1_000_000.0, 1_000_000.0)
        edit_key = QPushButton("Update Selected Key")
        edit_key.clicked.connect(self.edit_selected_animation_key)
        key_edit.addWidget(self.animation_key_value)
        key_edit.addWidget(edit_key)
        keys_layout.addLayout(key_edit)
        layout.addWidget(CollapsibleSection.from_group(keys_group))
        layout.addWidget(QLabel("Constraints, shape-key animation, NLA, and COLLADA animation export remain unsupported."))
        layout.addStretch(1)
        return page

    def _refresh_animation_controls(self):
        if not hasattr(self, "animation_clip_combo"):
            return
        previous = self.scene.active_animation_clip_id or self.animation_clip_combo.currentData()
        blocker = QSignalBlocker(self.animation_clip_combo)
        self.animation_clip_combo.clear()
        for clip in sorted(self.scene.animation_clips.values(), key=lambda item: item.name.casefold()):
            self.animation_clip_combo.addItem(clip.name, clip.id)
        index = self.animation_clip_combo.findData(previous)
        if index < 0 and self.animation_clip_combo.count():
            index = 0
        self.animation_clip_combo.setCurrentIndex(index)
        del blocker
        selected_clip = self.scene.animation_clips.get(self.animation_clip_combo.currentData())
        if hasattr(self, "motion_skeleton_combo"):
            previous_target = self.motion_skeleton_combo.currentData()
            target_blocker = QSignalBlocker(self.motion_skeleton_combo)
            self.motion_skeleton_combo.clear()
            for rig in sorted(self.scene.skeletons.values(), key=lambda item: item.name.casefold()):
                self.motion_skeleton_combo.addItem(rig.name, rig.id)
            selected_target = previous_target if previous_target in self.scene.skeletons else None
            if selected_target is None and selected_clip is not None:
                selected_target = next((curve.skeleton_id for curve in selected_clip.curves
                                        if curve.skeleton_id in self.scene.skeletons), None)
            if selected_target is None and self.motion_skeleton_combo.count():
                selected_target = self.motion_skeleton_combo.itemData(0)
            self.motion_skeleton_combo.setCurrentIndex(self.motion_skeleton_combo.findData(selected_target))
            del target_blocker
            self._refresh_motion_bones()
        for slot in getattr(self, "animation_test_slots", ()):
            previous_slot = slot.currentData()
            slot_blocker = QSignalBlocker(slot)
            slot.clear()
            slot.addItem("(none)", None)
            for clip in sorted(self.scene.animation_clips.values(), key=lambda item: item.name.casefold()):
                slot.addItem(clip.name, clip.id)
            slot.setCurrentIndex(max(0, slot.findData(previous_slot)))
            del slot_blocker
        self._sync_animation_frame()

    def _sync_animation_frame(self, *_args):
        if not hasattr(self, "animation_frame_control"):
            return
        clip = self.scene.animation_clips.get(self.animation_clip_combo.currentData())
        frame = self.scene.animation_frame if clip and self.scene.active_animation_clip_id == clip.id else (clip.frame_start if clip else 1.0)
        blocker = QSignalBlocker(self.animation_frame_control)
        self.animation_frame_control.setValue(frame)
        del blocker
        if hasattr(self, "animation_status"):
            self.animation_status.setText(
                f"{clip.name}: {len(clip.curves)} curves, frames {clip.frame_start:g}–{clip.frame_end:g}."
                if clip else "No animation clips in this project."
            )
        self._refresh_animation_keyframes()

    def _refresh_animation_keyframes(self):
        if not hasattr(self, "animation_keys"):
            return
        self.animation_keys.clear()
        clip = self.scene.animation_clips.get(self.animation_clip_combo.currentData())
        if clip is None:
            return
        bone_names = {bone.id: bone.name for skeleton in self.scene.skeletons.values()
                      for bone in skeleton.bones}
        axes = "WXYZ"
        count = 0
        for curve in clip.curves:
            for key in curve.keyframes:
                if count >= 10_000:
                    self.animation_keys.addTopLevelItem(QTreeWidgetItem([
                        "…", "Display limit", "", "", "", "Use exported clip for remaining keys"
                    ]))
                    return
                axis = axes[curve.component] if curve.path == "rotation_quaternion" else "XYZ"[curve.component]
                channel = {"translation": "Translation", "rotation_euler": "Rotation Euler",
                           "rotation_quaternion": "Rotation Quaternion"}[curve.path]
                item = QTreeWidgetItem([bone_names.get(curve.bone_id, "Missing bone"), channel, axis,
                                        f"{key.frame:g}", f"{key.value:g}", key.interpolation.title()])
                item.setData(0, Qt.ItemDataRole.UserRole,
                             (clip.id, curve.skeleton_id, curve.bone_id, curve.path,
                              curve.component, key.frame, key.value))
                self.animation_keys.addTopLevelItem(item)
                count += 1

    def _select_animation_key(self):
        selected = self.animation_keys.selectedItems() if hasattr(self, "animation_keys") else []
        if not selected:
            return
        data = selected[0].data(0, Qt.ItemDataRole.UserRole)
        if not data:
            return
        _clip_id, skeleton_id, bone_id, _path, _component, frame, value = data
        self.animation_frame_control.setValue(frame)
        self.animation_key_value.setValue(value)
        if hasattr(self, "rig_skeleton_combo"):
            self.rig_skeleton_combo.setCurrentIndex(self.rig_skeleton_combo.findData(skeleton_id))
            self.rig_bone_combo.setCurrentIndex(self.rig_bone_combo.findData(bone_id))

    def edit_selected_animation_key(self):
        selected = self.animation_keys.selectedItems()
        if not selected:
            self.report_error("Select a keyframe row to edit its value.")
            return
        data = selected[0].data(0, Qt.ItemDataRole.UserRole)
        if not data:
            self.report_error("The selected row is informational and cannot be edited.")
            return
        clip_id, skeleton_id, bone_id, path, component, frame, _old_value = data
        self._run("set_animation_key_value", {
            "clip_id": clip_id, "skeleton_id": skeleton_id, "bone_id": bone_id,
            "path": path, "component": component, "frame": frame,
            "value": self.animation_key_value.value(),
        })

    def _select_test_animation(self, slot):
        clip_id = slot.currentData()
        if clip_id:
            self.animation_clip_combo.setCurrentIndex(self.animation_clip_combo.findData(clip_id))

    def play_animation(self):
        clip = self.scene.animation_clips.get(self.animation_clip_combo.currentData())
        if clip is None:
            self.report_error("Create or select an animation clip first.")
            return
        if clip.frame_end <= clip.frame_start:
            self.animation_status.setText(
                f"{clip.name} contains one pose only; it has no moving frame range to play."
            )
            return
        if self._animation_preview_state is not None and self._animation_preview_clip_id != clip.id:
            self.stop_animation_playback()
        if self._animation_preview_state is None:
            try:
                self._animation_preview_state = self.engine.begin_animation_preview(clip.id)
                self._animation_preview_clip_id = clip.id
            except ValueError as exc:
                self.report_error(str(exc))
                return
        speed = float(self.animation_speed_combo.currentData() or 1.0)
        self._animation_timer.start(max(1, round(1000 / clip.frame_rate / speed)))
        self.animation_status.setText(f"Playing {clip.name}…")

    def pause_animation(self):
        if self._animation_timer.isActive():
            self._animation_timer.stop()
            self.animation_status.setText("Playback paused; the preview pose is held until resumed or restored.")

    def stop_animation_playback(self):
        timer = getattr(self, "_animation_timer", None)
        if timer is not None:
            timer.stop()
        state = getattr(self, "_animation_preview_state", None)
        if state is not None:
            try:
                self.engine.restore_animation_preview(state)
            except ValueError as exc:
                self.report_error(f"Could not restore the pre-playback pose: {exc}")
            self._animation_preview_state = None
            self._animation_preview_clip_id = None
            for canvas in getattr(self, "_canvases", {}).values():
                canvas.update()
            if hasattr(self, "animation_status"):
                self._sync_animation_frame()

    def step_animation_frame(self, direction: int):
        clip = self.scene.animation_clips.get(self.animation_clip_combo.currentData())
        if clip is None:
            self.report_error("Create or select an animation clip first.")
            return
        self.stop_animation_playback()
        first = math.ceil(clip.frame_start)
        last = math.floor(clip.frame_end)
        frame = min(last, max(first, round(self.animation_frame_control.value()) + direction))
        self.animation_frame_control.setValue(frame)
        self.evaluate_animation_frame()

    def _advance_animation_playback(self):
        clip_id = self._animation_preview_clip_id
        clip = self.scene.animation_clips.get(clip_id)
        if clip is None:
            self.stop_animation_playback()
            return
        frame = self.animation_frame_control.value() + 1.0
        if frame > clip.frame_end:
            if self.animation_loop_checkbox.isChecked():
                frame = clip.frame_start
            else:
                self._animation_timer.stop()
                self.animation_frame_control.setValue(clip.frame_end)
                self.animation_status.setText("Playback complete; press Stop / Restore to return to the original pose.")
                return
        try:
            self.engine.preview_animation_frame(clip.id, frame)
        except ValueError as exc:
            self.stop_animation_playback()
            self.report_error(str(exc))
            return
        self.animation_frame_control.setValue(frame)
        for canvas in self._canvases.values():
            canvas.update()

    def _before_animation_edit(self):
        if getattr(self, "_animation_preview_state", None) is not None:
            self.stop_animation_playback()

    def create_animation_clip(self):
        result = self._run("create_animation_clip", {
            "name": self.animation_clip_name.text().strip() or "New Animation",
            "frame_rate": self.animation_clip_fps.value(),
        })
        if result:
            self.animation_clip_combo.setCurrentIndex(self.animation_clip_combo.findData(result.details["clip_id"]))

    def key_selected_bone_pose(self):
        clip_id = self.animation_clip_combo.currentData()
        skeleton_id = self.motion_skeleton_combo.currentData() if hasattr(self, "motion_skeleton_combo") else None
        bone_id = self.motion_bone_combo.currentData() if hasattr(self, "motion_bone_combo") else None
        if not clip_id or not skeleton_id or not bone_id:
            self.report_error("Create a clip and select its animation target skeleton and joint in Motion first.")
            return
        self._run("key_bone_pose", {"clip_id": clip_id, "skeleton_id": skeleton_id,
                                     "bone_id": bone_id, "frame": self.animation_frame_control.value()})

    def evaluate_animation_frame(self):
        clip_id = self.animation_clip_combo.currentData()
        if not clip_id:
            self.report_error("Create or select an animation clip first.")
            return
        self._run("set_animation_frame", {"clip_id": clip_id, "frame": self.animation_frame_control.value()})

    def export_sl_animation(self):
        clip = self.scene.animation_clips.get(self.animation_clip_combo.currentData())
        skeleton_id = self.rig_skeleton_combo.currentData() if hasattr(self, "rig_skeleton_combo") else None
        skeleton = self.scene.skeletons.get(skeleton_id) if skeleton_id else None
        if clip is None or skeleton is None:
            self.report_error("Select an animation clip and its skeleton before exporting .anim.")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Second Life Animation", f"{clip.name}.anim", "Second Life Animation (*.anim)"
        )
        if not path:
            return
        try:
            result = export_sl_anim(
                path, clip, skeleton, skeleton.id,
                priority=int(self.animation_export_priority.currentData()),
                loop=self.animation_loop_checkbox.isChecked(),
                ease_in=self.animation_export_ease_in.value(),
                ease_out=self.animation_export_ease_out.value(),
            )
        except (AnimExportError, OSError, ValueError) as exc:
            self.report_error(f"Animation export failed; the current project was not changed: {exc}")
            return
        self.statusBar().showMessage(
            f"Wrote {result.name} ({result.stat().st_size:,} bytes). Review it in a compatible viewer before upload.",
            8000,
        )

    def import_sl_animation(self):
        skeleton_id = self.motion_skeleton_combo.currentData() if hasattr(self, "motion_skeleton_combo") else None
        skeleton = self.scene.skeletons.get(skeleton_id) if skeleton_id else None
        if skeleton is None:
            self.report_error("Add and select the separate canonical SL animation skeleton before importing .anim.")
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Import Second Life Animation", "", "Second Life Animation (*.anim)"
        )
        if not path:
            return
        try:
            from pathlib import Path
            from .anim_import import AnimImportError, MAX_ANIM_BYTES, import_sl_anim
            target = Path(path)
            if target.stat().st_size > MAX_ANIM_BYTES:
                raise AnimImportError(f"Second Life .anim assets are limited to {MAX_ANIM_BYTES:,} bytes")
            payload = target.read_bytes()
            clip = import_sl_anim(payload, skeleton, frame_rate=self.animation_clip_fps.value(),
                                  name=target.stem[:512] or "Imported SL Animation")
            result = self._run("import_animation_clip", {"clip": clip.to_dict()})
        except (OSError, ValueError) as exc:
            self.report_error(f".anim import failed; the project was not changed: {exc}")
            return
        if result:
            self.animation_clip_combo.setCurrentIndex(self.animation_clip_combo.findData(result.details["clip_id"]))
            self.animation_loop_checkbox.setChecked(bool(clip.source_metadata.get("loop", False)))
            self.animation_status.setText(
                f"Imported {target.name}: {result.details['animated_joints']} joints, "
                f"{clip.source_metadata['duration_seconds']:.4g} seconds. Local pose playback is available. "
                "Priority, ease, loop metadata, and key values are preserved as source metadata; "
                "the native preview does not simulate Viewer blending, easing, or IK constraints."
            )

    def export_bvh_animation(self):
        clip = self.scene.animation_clips.get(self.animation_clip_combo.currentData())
        skeleton_id = self.motion_skeleton_combo.currentData() if hasattr(self, "motion_skeleton_combo") else None
        skeleton = self.scene.skeletons.get(skeleton_id) if skeleton_id else None
        if clip is None or skeleton is None:
            self.report_error("Select an animation clip and its skeleton before exporting BVH.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export BVH Animation", f"{clip.name}.bvh",
                                               "BioVision Hierarchy (*.bvh)")
        if not path:
            return
        try:
            result, report = export_bvh(
                path, clip, skeleton, skeleton.id,
                sample_rate=self.bvh_sample_rate.value(),
                target=self.bvh_target_combo.currentData(),
            )
        except (BvhExportError, OSError, ValueError) as exc:
            self.report_error(f"BVH export failed; the current project was not changed: {exc}")
            return
        details = (f"Wrote {result.name}: {report.joint_count} joints, {report.animated_joint_count} animated, "
                   f"{report.frame_count} frames, {report.duration_seconds:.4f} seconds at "
                   f"{report.effective_frame_rate:.4f} fps.\n\n"
                   "BVH cannot store loop/ease metadata, constraints, scale, or per-joint priorities. "
                   "This file has not been tested in a viewer/grid.")
        if report.warnings:
            details += "\n\n" + "\n".join(report.warnings)
        self.animation_status.setText(details)
        self.statusBar().showMessage(f"Wrote {result.name}; viewer behavior remains unverified.", 8000)

    def _refresh_motion_bones(self, *_args):
        if not hasattr(self, "motion_bone_combo"):
            return
        previous = self.motion_bone_combo.currentData()
        blocker = QSignalBlocker(self.motion_bone_combo)
        self.motion_bone_combo.clear()
        skeleton = self.scene.skeletons.get(self.motion_skeleton_combo.currentData())
        if skeleton is not None:
            for bone in skeleton.bones:
                self.motion_bone_combo.addItem(bone.name, bone.id)
        index = self.motion_bone_combo.findData(previous)
        if index < 0 and self.motion_bone_combo.count():
            index = 0
        self.motion_bone_combo.setCurrentIndex(index)
        del blocker

    def add_viewer_animation_target(self):
        result = self._run("create_viewer_animation_target", {})
        if result and hasattr(self, "motion_skeleton_combo"):
            self.motion_skeleton_combo.setCurrentIndex(
                self.motion_skeleton_combo.findData(result.details["skeleton_id"]))
            self.bvh_target_combo.setCurrentIndex(self.bvh_target_combo.findData("sl_viewer"))

    def create_viewer_arm_raise_example(self):
        skeleton_id = self.motion_skeleton_combo.currentData() if hasattr(self, "motion_skeleton_combo") else None
        if not skeleton_id:
            self.report_error("Add or select the canonical SL animation skeleton first.")
            return
        result = self._run("create_viewer_arm_raise_clip", {"skeleton_id": skeleton_id})
        if result:
            self.animation_clip_combo.setCurrentIndex(self.animation_clip_combo.findData(result.details["clip_id"]))

    def create_viewer_walk_example(self):
        skeleton_id = self.motion_skeleton_combo.currentData() if hasattr(self, "motion_skeleton_combo") else None
        if not skeleton_id:
            self.report_error("Add or select the canonical SL animation skeleton first.")
            return
        result = self._run("create_viewer_walk_clip", {"skeleton_id": skeleton_id})
        if result:
            self.animation_clip_combo.setCurrentIndex(self.animation_clip_combo.findData(result.details["clip_id"]))

    def _avatar_page(self):
        page, layout = self._page_layout("Avatar Rigging")
        layout.addWidget(QLabel(
            "OpenSim / Second Life classic avatar profile: 26 standard joints, normalized weights, and editable local bone pose. "
            "Rigged DAE export can target imported Bento and fitted-mesh joint names; this panel does not generate fitted shape-slider behavior or certify in-world compatibility."
        ))
        create_group = QGroupBox("Skeleton")
        create_form = QFormLayout(create_group)
        self.rig_name = QLineEdit("Skeleton")
        create_form.addRow("Name", self.rig_name)
        create_button = QPushButton("Create Custom Skeleton")
        create_button.clicked.connect(self.create_skeleton)
        create_form.addRow(create_button)
        avatar_button = QPushButton("Create Classic Avatar Skeleton (26 joints)")
        avatar_button.setToolTip("Create the standard mPelvis-based classic SL/OpenSim joint hierarchy for rigged COLLADA export.")
        avatar_button.clicked.connect(self.create_avatar_skeleton)
        create_form.addRow(avatar_button)
        import_skeleton_button = QPushButton("Import Skeleton…")
        import_skeleton_button.setToolTip(
            "Import a joint hierarchy from Blender (.blend), Maya ASCII (.ma), or COLLADA (.dae). "
            "This imports bone rest data, not mesh weights or animation. OBJ has no skeleton; .max and .fbx are not yet supported."
        )
        import_skeleton_button.clicked.connect(self.import_avatar_skeleton)
        create_form.addRow(import_skeleton_button)
        self.rig_skeleton_combo = QComboBox()
        create_form.addRow("Active skeleton", self.rig_skeleton_combo)
        self.rig_transform_provenance = QLabel()
        self.rig_transform_provenance.setWordWrap(True)
        self.rig_transform_provenance.setObjectName("rigTransformProvenance")
        create_form.addRow("Transform source", self.rig_transform_provenance)
        self.rig_skeleton_combo.currentIndexChanged.connect(self._refresh_rig_transform_provenance)
        self.rig_skeleton_combo.currentIndexChanged.connect(self._refresh_avatar_skeleton_compatibility)
        self.avatar_skeleton_compatibility_summary = QLabel("Select a skeleton to compare with pinned Viewer references.")
        self.avatar_skeleton_compatibility_summary.setWordWrap(True)
        create_form.addRow("Second Life compatibility", self.avatar_skeleton_compatibility_summary)
        self.avatar_skeleton_compatibility_button = QPushButton("Review Skeleton Compatibility…")
        self.avatar_skeleton_compatibility_button.clicked.connect(self.review_avatar_skeleton_compatibility)
        create_form.addRow(self.avatar_skeleton_compatibility_button)
        self.rig_hierarchy_tree = QTreeWidget()
        self.rig_hierarchy_tree.setHeaderLabels(["Joint", "Parent", "Rest head (m)", "Role"])
        self.rig_hierarchy_tree.setMinimumHeight(150)
        self.rig_hierarchy_tree.itemSelectionChanged.connect(self._select_rig_bone_from_tree)
        create_form.addRow("Skeleton hierarchy", self.rig_hierarchy_tree)
        bind_button = QPushButton("Bind Active Mesh")
        bind_button.setToolTip("Bind the selected mesh to the active skeleton; binding records its current vertices as the rest shape.")
        bind_button.clicked.connect(self.bind_active_mesh)
        create_form.addRow(bind_button)
        unbind_button = QPushButton("Unbind Active Mesh")
        unbind_button.setToolTip("Keep the current geometry and remove skin weights so the mesh can be edited normally.")
        unbind_button.clicked.connect(self.unbind_active_mesh)
        create_form.addRow(unbind_button)
        layout.addWidget(CollapsibleSection.from_group(create_group, expanded=True))

        shape_group = QGroupBox("Avatar Shape Preview")
        shape_form = QFormLayout(shape_group)
        shape_notice = QLabel(
            "Rig and fitted collision-volume transforms use the pinned Second Life viewer definitions. "
            "Imported meshes do not receive surface morphs. The reference preview stays temporary; an optional assembly shows only verified weighted Viewer meshes at one selected LOD."
        )
        shape_notice.setWordWrap(True)
        shape_form.addRow(shape_notice)
        self.viewer_reference_mesh_selector = QComboBox()
        for mesh in (
            *pinned_viewer_reference_meshes(),
            *pinned_viewer_reference_lod_meshes(1),
            *pinned_viewer_reference_lod_meshes(2),
            *pinned_viewer_reference_lod_meshes(3),
        ):
            label = f"LOD {mesh.lod}: {mesh.file_name}" if mesh.lod else mesh.file_name
            self.viewer_reference_mesh_selector.addItem(label, mesh.file_name)
        shape_form.addRow("Reference mesh", self.viewer_reference_mesh_selector)
        self.viewer_reference_assembly_enabled = QCheckBox(
            "Assemble supported weighted meshes at selected LOD"
        )
        self.viewer_reference_assembly_enabled.setChecked(False)
        self.viewer_reference_assembly_enabled.toggled.connect(
            self._update_viewer_morph_reference_preview
        )
        shape_form.addRow(self.viewer_reference_assembly_enabled)
        assembly_visibility_widget = QWidget()
        assembly_visibility_layout = QGridLayout(assembly_visibility_widget)
        assembly_visibility_layout.setContentsMargins(0, 0, 0, 0)
        self.viewer_reference_assembly_visibility_controls = {}
        for index, (mesh_name, label) in enumerate((
            ("avatar_head.llm", "Head"), ("avatar_hair.llm", "Hair"),
            ("avatar_eyelashes.llm", "Lashes"), ("avatar_upper_body.llm", "Upper"),
            ("avatar_lower_body.llm", "Lower"), ("avatar_skirt.llm", "Skirt"),
        )):
            control = QCheckBox(label)
            control.setChecked(True)
            control.toggled.connect(
                lambda checked, source_name=mesh_name:
                self._set_viewer_reference_assembly_visibility(source_name, checked)
            )
            self.viewer_reference_assembly_visibility_controls[mesh_name] = control
            assembly_visibility_layout.addWidget(control, index // 3, index % 3)
        self.viewer_reference_eye_visibility_controls = {}
        for index, (side, label) in enumerate((("left", "Left eye"), ("right", "Right eye"))):
            control = QCheckBox(label)
            control.setChecked(True)
            control.toggled.connect(
                lambda checked, source_side=side:
                self._set_viewer_reference_eye_visibility(source_side, checked)
            )
            self.viewer_reference_eye_visibility_controls[side] = control
            assembly_visibility_layout.addWidget(control, 2, index)
        self.viewer_reference_assembly_visibility_status = QLabel("Choose visible weighted parts")
        assembly_visibility_layout.addWidget(
            self.viewer_reference_assembly_visibility_status, 3, 0, 1, 3)
        # Full-width rows keep every checkbox label readable in a narrow panel.
        shape_form.addRow(QLabel("Visible reference parts"))
        shape_form.addRow(assembly_visibility_widget)
        self._refresh_viewer_reference_assembly_controls()
        self.viewer_reference_morph_selector = QComboBox()
        reference_morph_options = pinned_viewer_morph_options("avatar_head.llm")
        for option in reference_morph_options:
            self.viewer_reference_morph_selector.addItem(
                f"{option.name} (ID {option.parameter_id})", option.parameter_id,
            )
        big_brow_index = self.viewer_reference_morph_selector.findData("20001")
        if big_brow_index < 0:
            raise RuntimeError("Pinned Viewer head morph catalog has no Big_Brow parameter")
        self.viewer_reference_morph_selector.setCurrentIndex(big_brow_index)
        shape_form.addRow("Reference mesh morph", self.viewer_reference_morph_selector)
        big_brow = next(option for option in reference_morph_options
                        if option.parameter_id == "20001")
        self.viewer_reference_morph_weight = self._number(
            big_brow.default, big_brow.minimum, big_brow.maximum
        )
        self.viewer_reference_morph_weight.setDecimals(3)
        self.viewer_reference_morph_weight.valueChanged.connect(
            self._update_viewer_morph_reference_preview
        )
        shape_form.addRow("Reference morph weight", self.viewer_reference_morph_weight)
        self.viewer_reference_extra_morph_selector = QComboBox()
        self.viewer_reference_extra_morph_add = QPushButton("Add target")
        self.viewer_reference_extra_morph_add.clicked.connect(
            self._add_viewer_reference_extra_morph
        )
        extra_morph_add_row = QHBoxLayout()
        extra_morph_add_row.addWidget(self.viewer_reference_extra_morph_selector)
        extra_morph_add_row.addWidget(self.viewer_reference_extra_morph_add)
        shape_form.addRow("Additional supported morph", extra_morph_add_row)
        self.viewer_reference_extra_morph_table = QTableWidget(0, 2)
        self.viewer_reference_extra_morph_table.setHorizontalHeaderLabels(
            ["Additional target", "Weight"]
        )
        self.viewer_reference_extra_morph_table.setMaximumHeight(130)
        self.viewer_reference_extra_morph_table.setColumnWidth(0, 240)
        self.viewer_reference_extra_morph_table.setColumnWidth(1, 90)
        shape_form.addRow("Active additional morphs", self.viewer_reference_extra_morph_table)
        self.viewer_reference_extra_morph_remove = QPushButton("Remove selected target")
        self.viewer_reference_extra_morph_remove.setEnabled(False)
        self.viewer_reference_extra_morph_remove.clicked.connect(
            self._remove_viewer_reference_extra_morph
        )
        shape_form.addRow(self.viewer_reference_extra_morph_remove)
        self.viewer_reference_skin_neutral = QCheckBox(
            "Apply pinned neutral Viewer skin palette (weighted reference LOD 0-3)"
        )
        self.viewer_reference_skin_neutral.setToolTip(
            "Uses the selected pinned LOD's explicit weighted LOD 0 base, joint names, scalar weights, "
            "skeleton transforms, and pivots. "
            "The pinned weighted draw path does not apply mesh-header transforms; this preview uses its own viewport camera. The unweighted eye attachment transform is not represented."
        )
        self.viewer_reference_skin_neutral.setChecked(False)
        self.viewer_reference_skin_neutral.toggled.connect(
            self._update_viewer_morph_reference_preview
        )
        shape_form.addRow(self.viewer_reference_skin_neutral)
        self.viewer_reference_shape_drivers = QCheckBox(
            "Apply supported pinned shape drivers to reference preview"
        )
        self.viewer_reference_shape_drivers.setToolTip(
            "Evaluates the existing pinned shape-driver graph from the selected rig's stored shape values. "
            "Only exact, unique morph payloads present on the selected reference mesh are applied. "
            "Manual morph targets take precedence."
        )
        self.viewer_reference_shape_drivers.setChecked(False)
        self.viewer_reference_shape_drivers.toggled.connect(
            self._update_viewer_morph_reference_preview
        )
        shape_form.addRow(self.viewer_reference_shape_drivers)
        self.viewer_reference_driver_source_selector = QComboBox()
        self.viewer_reference_driver_source_selector.currentIndexChanged.connect(
            self._select_viewer_driver_source
        )
        shape_form.addRow("Driver source parameter", self.viewer_reference_driver_source_selector)
        self.viewer_reference_driver_source_value = self._number(0.0, 0.0, 0.0)
        self.viewer_reference_driver_source_value.setDecimals(3)
        self.viewer_reference_driver_source_value.valueChanged.connect(
            self._apply_viewer_driver_source_value
        )
        shape_form.addRow("Driver source value", self.viewer_reference_driver_source_value)
        self.viewer_reference_driver_source_status = QLabel("Stored source values for this mesh: none")
        self.viewer_reference_driver_source_status.setWordWrap(True)
        shape_form.addRow("Stored driver sources", self.viewer_reference_driver_source_status)
        self.viewer_reference_mesh_selector.currentIndexChanged.connect(
            self._select_viewer_reference_mesh
        )
        self.viewer_reference_morph_selector.currentIndexChanged.connect(
            self._select_viewer_reference_morph
        )
        reference_preview_actions = _ButtonGrid(2)
        self.viewer_reference_preview_button = QPushButton("Preview Pinned Viewer Mesh")
        self.viewer_reference_preview_button.clicked.connect(self.open_viewer_morph_reference_preview)
        reference_preview_actions.append(self.viewer_reference_preview_button)
        self.viewer_reference_preview_close_button = QPushButton("Close Reference Preview")
        self.viewer_reference_preview_close_button.setEnabled(False)
        self.viewer_reference_preview_close_button.clicked.connect(self.close_viewer_morph_reference_preview)
        # Only enabled while a preview is open, so Escape keeps its other uses.
        self.viewer_reference_preview_escape = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        self.viewer_reference_preview_escape.setEnabled(False)
        self.viewer_reference_preview_escape.activated.connect(
            lambda: self.close_viewer_morph_reference_preview())
        reference_preview_actions.append(self.viewer_reference_preview_close_button)
        self.viewer_reference_preview_reset_button = QPushButton("Reset preview controls")
        self.viewer_reference_preview_reset_button.clicked.connect(
            self.reset_viewer_reference_preview_controls
        )
        reference_preview_actions.append(self.viewer_reference_preview_reset_button)
        shape_form.addRow(reference_preview_actions)
        self.viewer_reference_preview_status = QLabel("Closed; scene and project data are unchanged.")
        self.viewer_reference_preview_status.setWordWrap(True)
        shape_form.addRow("Reference preview", self.viewer_reference_preview_status)
        self._refresh_viewer_reference_extra_morphs("avatar_head.llm")
        self.avatar_shape_sex = QComboBox()
        self.avatar_shape_sex.addItem("Female shape parameters", "female")
        self.avatar_shape_sex.addItem("Male shape parameters", "male")
        self.avatar_shape_sex.currentIndexChanged.connect(self._apply_avatar_shape_sex)
        shape_form.addRow("Shape definition", self.avatar_shape_sex)
        self._refresh_viewer_driver_source_options()
        self.avatar_shape_category = QComboBox()
        self.avatar_shape_category.currentIndexChanged.connect(self._refresh_avatar_shape_parameters)
        shape_form.addRow("Category", self.avatar_shape_category)
        self.avatar_shape_parameter = QComboBox()
        self.avatar_shape_parameter.currentIndexChanged.connect(self._refresh_avatar_shape_value)
        shape_form.addRow("Parameter", self.avatar_shape_parameter)
        shape_value_row = QHBoxLayout()
        self.avatar_shape_slider = QSlider(Qt.Orientation.Horizontal)
        self.avatar_shape_slider.setRange(0, 1000)
        self.avatar_shape_slider.valueChanged.connect(self._apply_avatar_shape_slider)
        self.avatar_shape_value = self._number(0.0, -10.0, 10.0)
        self.avatar_shape_value.setDecimals(3)
        self.avatar_shape_value.valueChanged.connect(self._apply_avatar_shape_spin)
        shape_value_row.addWidget(self.avatar_shape_slider, 1)
        shape_value_row.addWidget(self.avatar_shape_value)
        shape_form.addRow("Value", shape_value_row)
        self.avatar_shape_default_label = QLabel("Select a supported parameter")
        shape_form.addRow("Default value", self.avatar_shape_default_label)
        self.avatar_shape_parameter_status = QLabel()
        self.avatar_shape_parameter_status.setWordWrap(True)
        shape_form.addRow("Effect status", self.avatar_shape_parameter_status)
        shape_actions = QHBoxLayout()
        reset_shape_button = QPushButton("Reset Parameter")
        reset_shape_button.clicked.connect(self.reset_avatar_shape_parameter)
        shape_actions.addWidget(reset_shape_button)
        reset_all_shape_button = QPushButton("Reset All")
        reset_all_shape_button.clicked.connect(self.reset_avatar_shape)
        shape_actions.addWidget(reset_all_shape_button)
        save_shape_button = QPushButton("Save Preset…")
        save_shape_button.clicked.connect(self.save_avatar_shape_preset)
        shape_actions.addWidget(save_shape_button)
        load_shape_button = QPushButton("Load Preset…")
        load_shape_button.clicked.connect(self.load_avatar_shape_preset)
        shape_actions.addWidget(load_shape_button)
        shape_form.addRow(shape_actions)
        xml_actions = QHBoxLayout()
        import_shape_xml_button = QPushButton("Import Shape XML…")
        import_shape_xml_button.clicked.connect(self.import_avatar_shape_xml)
        xml_actions.addWidget(import_shape_xml_button)
        export_current_xml_button = QPushButton("Export Current Shape XML…")
        export_current_xml_button.clicked.connect(self.export_current_avatar_shape_xml)
        xml_actions.addWidget(export_current_xml_button)
        export_original_xml_button = QPushButton("Export Original XML…")
        export_original_xml_button.clicked.connect(self.export_original_avatar_shape_xml)
        xml_actions.addWidget(export_original_xml_button)
        shape_form.addRow(xml_actions)
        self.avatar_shape_status = QLabel()
        self.avatar_shape_status.setWordWrap(True)
        shape_form.addRow("Compatibility", self.avatar_shape_status)
        self.avatar_collision_baseline_status = QLabel()
        self.avatar_collision_baseline_status.setWordWrap(True)
        shape_form.addRow("Collision baseline", self.avatar_collision_baseline_status)
        self.approve_collision_baseline_button = QPushButton(
            "Approve Standard Second Life Collision Baseline…"
        )
        self.approve_collision_baseline_button.clicked.connect(
            self.approve_viewer_collision_baseline
        )
        shape_form.addRow(self.approve_collision_baseline_button)
        layout.addWidget(CollapsibleSection.from_group(shape_group))
        self._avatar_shape_refreshing = False
        self._refresh_avatar_skeleton_compatibility()

        unresolved_group = QGroupBox("Resolve Imported Skin")
        unresolved_form = QFormLayout(unresolved_group)
        self.unresolved_review_table = QTableWidget(0, 4)
        self.unresolved_review_table.setHorizontalHeaderLabels(
            ["Mesh", "Candidate map", "Status", "Evidence"]
        )
        self.unresolved_review_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.unresolved_review_table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self.unresolved_review_table.setAlternatingRowColors(True)
        self.unresolved_review_table.setMinimumHeight(150)
        self.unresolved_review_table.itemSelectionChanged.connect(self._cancel_batch_preview_on_selection_change)
        self.unresolved_review_table.currentCellChanged.connect(self._select_unresolved_review_pair)
        unresolved_form.addRow("Mesh / map review (select rows for shared assignment)",
                               self.unresolved_review_table)
        self.unresolved_mesh_combo = QComboBox()
        self.unresolved_mesh_combo.currentIndexChanged.connect(self._refresh_unresolved_skin_map)
        unresolved_form.addRow("Unbound weighted mesh", self.unresolved_mesh_combo)
        self.unresolved_map_combo = QComboBox()
        self.unresolved_map_combo.currentIndexChanged.connect(self._refresh_unresolved_skin_map)
        unresolved_form.addRow("Source group map", self.unresolved_map_combo)
        self.unresolved_group_table = QTableWidget(0, 3)
        self.unresolved_group_table.setHorizontalHeaderLabels(["Index", "Source group", "Target bone"])
        self.unresolved_group_table.setMinimumHeight(150)
        self.unresolved_group_table.setAlternatingRowColors(True)
        unresolved_form.addRow("Review mapping", self.unresolved_group_table)
        self.unresolved_skin_status = QLabel(
            "Ambiguous imported weights are retained here. Select the target skeleton and verify every weighted group before binding."
        )
        self.unresolved_skin_status.setWordWrap(True)
        unresolved_form.addRow(self.unresolved_skin_status)
        self.collada_bind_override_status = QLabel(
            "Source controller matrices are read-only. Creator overrides are a separate, unapproved record."
        )
        self.collada_bind_override_status.setWordWrap(True)
        unresolved_form.addRow("Bind-space validation", self.collada_bind_override_status)
        self.collada_bind_override_details = QPlainTextEdit()
        self.collada_bind_override_details.setReadOnly(True)
        self.collada_bind_override_details.setMaximumHeight(120)
        unresolved_form.addRow("Per-joint source mismatches", self.collada_bind_override_details)
        self.collada_bind_source_matrix = QPlainTextEdit()
        self.collada_bind_source_matrix.setReadOnly(True)
        self.collada_bind_source_matrix.setMaximumHeight(78)
        unresolved_form.addRow("Immutable source inverse bind", self.collada_bind_source_matrix)
        self.collada_bind_override_matrix = QPlainTextEdit()
        self.collada_bind_override_matrix.setPlaceholderText(
            "Enter 16 finite row-major inverse-bind values (four rows) for the selected joint."
        )
        self.collada_bind_override_matrix.setMaximumHeight(96)
        unresolved_form.addRow("Creator matrix override", self.collada_bind_override_matrix)
        self.collada_bind_transform_info = QLabel(
            "TRS is available only when decomposition and recomposition preserve the rigid matrix exactly."
        )
        self.collada_bind_transform_info.setWordWrap(True)
        unresolved_form.addRow("Transform editor space", self.collada_bind_transform_info)
        self.collada_bind_transform_fields = []
        transform_row = QHBoxLayout()
        for label, is_rotation in (("Tx (m)", False), ("Ty (m)", False), ("Tz (m)", False),
                                   ("Rx (°)", True), ("Ry (°)", True), ("Rz (°)", True)):
            field = QDoubleSpinBox()
            field.setRange(-36000.0 if is_rotation else -1_000_000.0,
                           36000.0 if is_rotation else 1_000_000.0)
            field.setDecimals(12)
            field.setSingleStep(1.0 if is_rotation else 0.01)
            field.setToolTip("Intrinsic XYZ Euler degrees" if is_rotation else "Meters in COLLADA controller space")
            field.setEnabled(False)
            self.collada_bind_transform_fields.append(field)
            transform_row.addWidget(QLabel(label))
            transform_row.addWidget(field)
        self.collada_apply_bind_trs_button = QPushButton("Apply Explicit TRS to Matrix")
        self.collada_apply_bind_trs_button.setEnabled(False)
        self.collada_apply_bind_trs_button.clicked.connect(self.apply_collada_bind_trs_to_matrix)
        unresolved_form.addRow(transform_row)
        unresolved_form.addRow(self.collada_apply_bind_trs_button)
        bind_override_buttons = _ButtonGrid(2)
        self.collada_save_bind_override_button = QPushButton("Save Joint Override")
        self.collada_save_bind_override_button.clicked.connect(self.save_collada_bind_override)
        self.collada_preview_bind_override_button = QPushButton("Preview Override")
        self.collada_preview_bind_override_button.clicked.connect(self.preview_collada_bind_override)
        self.collada_reset_bind_override_button = QPushButton("Reset Selected Joint")
        self.collada_reset_bind_override_button.clicked.connect(self.reset_collada_bind_override_joint)
        self.collada_approve_bind_override_button = QPushButton("Approve Overrides and Bind")
        self.collada_approve_bind_override_button.clicked.connect(self.approve_collada_bind_override)
        self.collada_clear_bind_override_button = QPushButton("Clear Overrides")
        self.collada_clear_bind_override_button.clicked.connect(self.clear_collada_bind_overrides)
        for button in (self.collada_save_bind_override_button,
                       self.collada_preview_bind_override_button,
                       self.collada_reset_bind_override_button,
                       self.collada_approve_bind_override_button,
                       self.collada_clear_bind_override_button):
            bind_override_buttons.append(button)
        unresolved_form.addRow(bind_override_buttons)
        unresolved_buttons = _ButtonGrid(2)
        self.unresolved_preview_button = QPushButton("Preview Candidate")
        self.unresolved_preview_button.clicked.connect(self.preview_unresolved_skin)
        self.unresolved_diagnostic_pose_button = QPushButton("Preview Diagnostic Pose")
        self.unresolved_diagnostic_pose_button.setToolTip(
            "Temporarily pose the selected controller joint after checking its source bind matrices. "
            "Restore Preview or press Undo to discard the diagnostic display."
        )
        self.unresolved_diagnostic_pose_button.clicked.connect(self.preview_collada_diagnostic_pose)
        self.unresolved_cancel_preview_button = QPushButton("Restore Preview")
        self.unresolved_cancel_preview_button.clicked.connect(self._cancel_unresolved_skin_preview)
        self.unresolved_bind_button = QPushButton("Approve and Bind")
        self.unresolved_bind_button.clicked.connect(self.approve_unresolved_skin)
        self.unresolved_reject_button = QPushButton("Reject Candidate")
        self.unresolved_reject_button.clicked.connect(self.reject_unresolved_skin_candidate)
        self.unresolved_return_button = QPushButton("Return to Unresolved")
        self.unresolved_return_button.clicked.connect(self.return_imported_skin_to_unresolved)
        self.unresolved_batch_preview_button = QPushButton("Preview Selected Pair(s)")
        self.unresolved_batch_preview_button.clicked.connect(self.preview_selected_unresolved_pairs)
        self.unresolved_batch_approve_button = QPushButton("Approve Previewed Pair(s)")
        self.unresolved_batch_approve_button.clicked.connect(self.approve_selected_unresolved_pairs)
        self.unresolved_batch_cancel_button = QPushButton("Cancel Pair Preview")
        self.unresolved_batch_cancel_button.clicked.connect(self.cancel_selected_unresolved_preview)
        self.unresolved_batch_approve_button.setEnabled(False)
        self.unresolved_batch_cancel_button.setEnabled(False)
        unresolved_buttons.append(self.unresolved_preview_button)
        unresolved_buttons.append(self.unresolved_diagnostic_pose_button)
        unresolved_buttons.append(self.unresolved_cancel_preview_button)
        unresolved_buttons.append(self.unresolved_bind_button)
        unresolved_buttons.append(self.unresolved_reject_button)
        unresolved_buttons.append(self.unresolved_return_button)
        unresolved_form.addRow(self.unresolved_batch_preview_button,
                               self.unresolved_batch_approve_button)
        unresolved_form.addRow(self.unresolved_batch_cancel_button)
        unresolved_form.addRow(unresolved_buttons)
        self._unresolved_skin_preview_state = None
        self._unresolved_skin_preview_fingerprint = None
        self._unresolved_batch_preview = None
        self._refresh_unresolved_skin_controls()
        layout.addWidget(CollapsibleSection.from_group(unresolved_group))

        bone_group = QGroupBox("Bone Hierarchy")
        bone_form = QFormLayout(bone_group)
        self.rig_bone_name = QLineEdit("Bone")
        self.rig_parent_combo = QComboBox()
        self.rig_bone_head = [self._number(0.0) for _ in range(3)]
        self.rig_bone_tail = [self._number(1.0 if axis == 2 else 0.0) for axis in range(3)]
        bone_form.addRow("Parent", self.rig_parent_combo)
        bone_form.addRow("Name", self.rig_bone_name)
        self.rig_bone_head_label = QLabel(f"Head ({self.display_unit})")
        self.rig_bone_tail_label = QLabel(f"Tail ({self.display_unit})")
        bone_form.addRow(self.rig_bone_head_label, self._number_triple(self.rig_bone_head))
        bone_form.addRow(self.rig_bone_tail_label, self._number_triple(self.rig_bone_tail))
        add_bone_button = QPushButton("Add Bone")
        add_bone_button.clicked.connect(self.add_rig_bone)
        bone_form.addRow(add_bone_button)
        self.rig_bone_combo = QComboBox()
        self.rig_bone_combo.currentIndexChanged.connect(self._refresh_collada_bind_override_controls)
        bone_form.addRow("Pose / weight bone", self.rig_bone_combo)
        layout.addWidget(CollapsibleSection.from_group(bone_group))

        weight_group = QGroupBox("Vertex Weights")
        weight_layout = QVBoxLayout(weight_group)
        weight_layout.addWidget(QLabel("Select mesh vertices in Vertex mode, then assign the active bone weight. Other weights are renormalized."))
        weight_row = QHBoxLayout()
        self.rig_weight = self._number(1.0, 0.0, 1.0)
        self.rig_weight.setSingleStep(0.05)
        weight_row.addWidget(QLabel("Weight"))
        weight_row.addWidget(self.rig_weight)
        assign_weight_button = QPushButton("Assign to Selected Vertices")
        assign_weight_button.clicked.connect(self.assign_rig_weight)
        weight_row.addWidget(assign_weight_button)
        weight_layout.addLayout(weight_row)
        copy_paste_row = QHBoxLayout()
        self.weight_copy_button = QPushButton("Copy One Vertex Weights")
        self.weight_copy_button.clicked.connect(self._copy_selected_skin_weights)
        self.weight_paste_policy = QComboBox()
        self.weight_paste_policy.addItem("Replace", "replace")
        self.weight_paste_policy.addItem("Blend", "blend")
        self.weight_paste_button = QPushButton("Paste to Selected Vertices")
        self.weight_paste_button.clicked.connect(self._paste_selected_skin_weights)
        copy_paste_row.addWidget(self.weight_copy_button)
        copy_paste_row.addWidget(self.weight_paste_policy)
        copy_paste_row.addWidget(self.weight_paste_button)
        weight_layout.addLayout(copy_paste_row)
        self.weight_editor_summary = QLabel("Select mesh vertices in Vertex mode to inspect their influences.")
        self.weight_editor_summary.setWordWrap(True)
        weight_layout.addWidget(self.weight_editor_summary)
        self.weight_editor_table = QTableWidget(0, 4)
        self.weight_editor_table.setHorizontalHeaderLabels(["Vertex", "Bone", "Weight", "Lock"])
        self.weight_editor_table.horizontalHeader().setStretchLastSection(False)
        self.weight_editor_table.setMaximumHeight(210)
        self.weight_editor_table.itemChanged.connect(self._weight_editor_item_changed)
        weight_layout.addWidget(self.weight_editor_table)
        auto_weight_button = QPushButton("Auto Weight Bound Mesh")
        auto_weight_button.setToolTip(
            "Assign normalized weights to every vertex using nearest bone segments. Limited to 100,000 vertices; review weights before export."
        )
        auto_weight_button.clicked.connect(self.auto_weight_active_mesh)
        weight_layout.addWidget(auto_weight_button)
        layout.addWidget(CollapsibleSection.from_group(weight_group))

        paint_group = QGroupBox("Weight Painting")
        paint_form = QFormLayout(paint_group)
        self.weight_brush_mode = QComboBox()
        for label, mode in (("Add", "add"), ("Subtract", "subtract"),
                            ("Replace", "replace"), ("Smooth", "smooth"), ("Erase", "erase")):
            self.weight_brush_mode.addItem(label, mode)
        paint_form.addRow("Brush", self.weight_brush_mode)
        self.weight_brush_radius = QSpinBox()
        self.weight_brush_radius.setRange(4, 256)
        self.weight_brush_radius.setValue(28)
        self.weight_brush_radius.setSuffix(" px")
        paint_form.addRow("Radius", self.weight_brush_radius)
        self.weight_brush_strength = self._number(0.25, 0.01, 1.0)
        self.weight_brush_strength.setSingleStep(0.05)
        paint_form.addRow("Strength", self.weight_brush_strength)
        self.weight_brush_falloff = QComboBox()
        self.weight_brush_falloff.addItem("Smooth", "smooth")
        self.weight_brush_falloff.addItem("Linear", "linear")
        self.weight_brush_falloff.addItem("Hard", "hard")
        paint_form.addRow("Falloff", self.weight_brush_falloff)
        self.weight_brush_spacing = QSpinBox()
        self.weight_brush_spacing.setRange(1, 100)
        self.weight_brush_spacing.setValue(20)
        self.weight_brush_spacing.setSuffix("% radius")
        paint_form.addRow("Stroke spacing", self.weight_brush_spacing)
        self.weight_mirror_toggle = QCheckBox("Mirror selected-bone painting")
        paint_form.addRow(self.weight_mirror_toggle)
        mirror_row = QHBoxLayout()
        self.weight_mirror_axis = QComboBox()
        for axis in "XYZ":
            self.weight_mirror_axis.addItem(axis, axis)
        mirror_row.addWidget(QLabel("Plane"))
        mirror_row.addWidget(self.weight_mirror_axis)
        self.weight_mirror_plane = self._number(0.0, -100000.0, 100000.0)
        mirror_row.addWidget(self.weight_mirror_plane)
        self.weight_mirror_tolerance = self._number(0.001, 0.000001, 1000.0)
        self.weight_mirror_tolerance.setDecimals(6)
        mirror_row.addWidget(QLabel("Match tolerance (m)"))
        mirror_row.addWidget(self.weight_mirror_tolerance)
        paint_form.addRow(mirror_row)
        self.weight_mirror_direction = QComboBox()
        self.weight_mirror_direction.addItem("Positive to negative", "positive_to_negative")
        self.weight_mirror_direction.addItem("Negative to positive", "negative_to_positive")
        paint_form.addRow("Mirror direction", self.weight_mirror_direction)
        self.weight_mirror_pair_button = QPushButton("Set Explicit Bone Pair…")
        self.weight_mirror_pair_button.clicked.connect(self.configure_weight_mirror_pair)
        paint_form.addRow(self.weight_mirror_pair_button)
        self.weight_mirror_status = QLabel("Mirroring is off; no bone pair is assumed.")
        self.weight_mirror_status.setWordWrap(True)
        paint_form.addRow(self.weight_mirror_status)
        self.weight_selected_only = QCheckBox("Selected vertices only")
        self.weight_selected_only.setToolTip("Restrict the brush to the mesh vertices currently selected in Vertex mode.")
        paint_form.addRow(self.weight_selected_only)
        self.weight_visible_surface_only = QCheckBox("Visible surface only")
        self.weight_visible_surface_only.setToolTip(
            "Prepare a cancellable camera-ray visibility structure off the UI thread, then skip brush targets "
            "shielded by the active mesh. A one-entry exact-geometry cache is bounded to 96 MiB. "
            "Meshes up to 20,000 triangles keep immediate brush feedback; larger meshes resolve ordered stroke "
            "samples off-thread and coalesce superseded cursor positions. Preview changes stay detached until "
            "the current visibility batch is accepted. "
            "Wireframe remains unavailable because it visibly draws hidden edges, so solid-surface occlusion "
            "would not match that display. The mode stops above 250,000 triangles or 500,000 vertices; it "
            "never silently falls through. Turn this off only for explicit through-mesh painting."
        )
        paint_form.addRow(self.weight_visible_surface_only)
        self.weight_visualization_toggle = QCheckBox("Show selected bone weights in viewport")
        self.weight_visualization_toggle.toggled.connect(self._set_weight_visualization)
        paint_form.addRow(self.weight_visualization_toggle)
        self.weight_paint_toggle = QPushButton("Enable Viewport Weight Paint")
        self.weight_paint_toggle.setCheckable(True)
        self.weight_paint_toggle.toggled.connect(self._set_weight_paint_enabled)
        paint_form.addRow(self.weight_paint_toggle)
        paint_form.addRow(QLabel(
            "Paint strokes use the active skeleton bone and selected editable weight layer. "
            "Each released stroke is one undoable operation; Escape cancels it. "
            "Weights stay normalized. Turn off Visible surface only for explicit through-mesh strokes."
        ))
        restore_weights_button = QPushButton("Restore Original Weights")
        restore_weights_button.clicked.connect(self.restore_original_weights)
        paint_form.addRow(restore_weights_button)
        layout.addWidget(CollapsibleSection.from_group(paint_group))

        transfer_group = QGroupBox("Controlled Weight Transfer")
        transfer_form = QFormLayout(transfer_group)
        self.weight_transfer_source = QComboBox()
        transfer_form.addRow("Source mesh", self.weight_transfer_source)
        self.weight_transfer_method = QComboBox()
        self.weight_transfer_method.addItem("Nearest surface", "nearest_surface")
        self.weight_transfer_method.addItem("Nearest vertex", "nearest_vertex")
        self.weight_transfer_method.addItem(
            "Exact verified DAE controller → Blender geometry", "verified_controller_geometry")
        transfer_form.addRow("Method", self.weight_transfer_method)
        self.weight_transfer_policy = QComboBox()
        self.weight_transfer_policy.addItem("Replace target weights", "replace")
        self.weight_transfer_policy.addItem("Blend with target", "blend")
        self.weight_transfer_policy.addItem("Fill unweighted vertices", "fill_unweighted")
        transfer_form.addRow("Target policy", self.weight_transfer_policy)
        self.weight_transfer_max_distance = self._number(0.25, 0.00001, 100_000.0)
        self.weight_transfer_max_distance.setDecimals(5)
        self.weight_transfer_max_distance.setSuffix(" m")
        transfer_form.addRow("Maximum distance", self.weight_transfer_max_distance)
        self.weight_transfer_blend = self._number(0.5, 0.0, 1.0)
        transfer_form.addRow("Blend amount", self.weight_transfer_blend)
        self.weight_transfer_selected_only = QCheckBox("Selected target vertices only")
        transfer_form.addRow(self.weight_transfer_selected_only)
        self.weight_transfer_locked = QListWidget()
        self.weight_transfer_locked.setMaximumHeight(110)
        self.weight_transfer_locked.setToolTip("Checked bones retain their current target weights during transfer.")
        transfer_form.addRow("Lock target influences", self.weight_transfer_locked)
        transfer_buttons = QHBoxLayout()
        self.weight_transfer_preview_button = QPushButton("Preview Transfer")
        self.weight_transfer_preview_button.clicked.connect(self.preview_skin_weight_transfer)
        self.weight_transfer_apply_button = QPushButton("Apply Preview")
        self.weight_transfer_apply_button.setEnabled(False)
        self.weight_transfer_apply_button.clicked.connect(self.apply_skin_weight_transfer)
        self.weight_transfer_cancel_button = QPushButton("Cancel Preview")
        self.weight_transfer_cancel_button.setEnabled(False)
        self.weight_transfer_cancel_button.clicked.connect(self.cancel_skin_weight_transfer)
        transfer_buttons.addWidget(self.weight_transfer_preview_button)
        transfer_buttons.addWidget(self.weight_transfer_apply_button)
        transfer_buttons.addWidget(self.weight_transfer_cancel_button)
        transfer_form.addRow(transfer_buttons)
        self.weight_transfer_heatmap_toggle = QCheckBox("Show proposed weights in viewport")
        self.weight_transfer_heatmap_toggle.setEnabled(False)
        self.weight_transfer_heatmap_toggle.toggled.connect(
            lambda enabled: self._set_transfer_preview_mode("weights", enabled))
        transfer_form.addRow(self.weight_transfer_heatmap_toggle)
        self.weight_transfer_deformation_toggle = QCheckBox("Show proposed deformation wireframe")
        self.weight_transfer_deformation_toggle.setEnabled(False)
        self.weight_transfer_deformation_toggle.toggled.connect(
            lambda enabled: self._set_transfer_preview_mode("deformation", enabled))
        transfer_form.addRow(self.weight_transfer_deformation_toggle)
        self.weight_transfer_report = QLabel(
            "Choose a confirmed source body and an established target, or an unrigged garment. "
            "For a new garment, select its intended skeleton above. Preview remains detached until approved."
        )
        self.weight_transfer_report.setWordWrap(True)
        transfer_form.addRow(self.weight_transfer_report)
        transfer_form.addRow(QLabel(
            "Transfer uses rest geometry in world space. Equal vertex counts do not establish correspondence. "
            "Ruth2 unresolved candidates are never accepted as source or target bindings."
        ))
        layout.addWidget(CollapsibleSection.from_group(transfer_group))

        fit_group = QGroupBox("Clothing Fit Diagnostics")
        fit_form = QFormLayout(fit_group)
        self.clothing_fit_body = QComboBox()
        fit_form.addRow("Reference body", self.clothing_fit_body)
        self.clothing_fit_garment = QComboBox()
        fit_form.addRow("Garment", self.clothing_fit_garment)
        self.clothing_fit_threshold = self._number(0.005, 0.0, 1000.0)
        self.clothing_fit_threshold.setDecimals(5)
        self.clothing_fit_threshold.setSuffix(" m")
        fit_form.addRow("Minimum surface clearance", self.clothing_fit_threshold)
        self.clothing_fit_offset = self._number(0.005, -1000.0, 1000.0)
        self.clothing_fit_offset.setDecimals(5)
        self.clothing_fit_offset.setSuffix(" m")
        fit_form.addRow("Selected-region surface offset", self.clothing_fit_offset)
        self.clothing_fit_falloff_radius = self._number(0.0, 0.0, 1000.0)
        self.clothing_fit_falloff_radius.setDecimals(5)
        self.clothing_fit_falloff_radius.setSuffix(" m")
        self.clothing_fit_falloff_radius.setToolTip(
            "Blend the adjustment into nearby vertices, measured along the garment surface. "
            "0 moves only the selected vertices.")
        fit_form.addRow("Falloff radius", self.clothing_fit_falloff_radius)
        self.clothing_fit_falloff_curve = QComboBox()
        for label, curve in (("Smooth", "smooth"), ("Linear", "linear"), ("Hard", "hard")):
            self.clothing_fit_falloff_curve.addItem(label, curve)
        fit_form.addRow("Falloff curve", self.clothing_fit_falloff_curve)
        self.clothing_fit_compare_toggle = QCheckBox("Measure fit before and after (slower on dense meshes)")
        self.clothing_fit_compare_toggle.setChecked(True)
        fit_form.addRow(self.clothing_fit_compare_toggle)
        fit_adjustments = _ButtonGrid(2)
        self.clothing_fit_offset_preview_button = QPushButton("Preview Offset")
        self.clothing_fit_offset_preview_button.clicked.connect(self.preview_clothing_surface_offset)
        self.clothing_fit_smooth_preview_button = QPushButton("Preview Smooth")
        self.clothing_fit_smooth_preview_button.clicked.connect(self.preview_clothing_smooth)
        self.clothing_fit_clearance_preview_button = QPushButton("Preview Clearance")
        self.clothing_fit_clearance_preview_button.clicked.connect(self.preview_clothing_clearance)
        self.clothing_fit_apply_geometry_button = QPushButton("Approve Geometry")
        self.clothing_fit_apply_geometry_button.setEnabled(False)
        self.clothing_fit_apply_geometry_button.clicked.connect(self.apply_clothing_geometry_preview)
        self.clothing_fit_cancel_geometry_button = QPushButton("Cancel Geometry")
        self.clothing_fit_cancel_geometry_button.setEnabled(False)
        self.clothing_fit_cancel_geometry_button.clicked.connect(self.cancel_clothing_geometry_preview)
        for button in (self.clothing_fit_offset_preview_button, self.clothing_fit_smooth_preview_button,
                       self.clothing_fit_clearance_preview_button,
                       self.clothing_fit_apply_geometry_button, self.clothing_fit_cancel_geometry_button):
            fit_adjustments.append(button)
        fit_form.addRow(fit_adjustments)
        self.clothing_fit_clip = QComboBox()
        fit_form.addRow("Animation clip", self.clothing_fit_clip)
        self.clothing_fit_sample_interval = QSpinBox()
        self.clothing_fit_sample_interval.setRange(1, 1000)
        self.clothing_fit_sample_interval.setValue(5)
        self.clothing_fit_sample_interval.setSuffix(" frames")
        fit_form.addRow("Batch sample interval", self.clothing_fit_sample_interval)
        self.clothing_fit_shapes = QListWidget()
        self.clothing_fit_shapes.setMaximumHeight(90)
        fit_form.addRow("Shape samples", self.clothing_fit_shapes)
        shape_sample_actions = QHBoxLayout()
        add_shape_sample = QPushButton("Add JSON/XML Shape…")
        add_shape_sample.clicked.connect(self.add_clothing_fit_shape_sample)
        shape_sample_actions.addWidget(add_shape_sample)
        self.clothing_fit_include_neutral = QCheckBox("Include neutral pose")
        self.clothing_fit_include_neutral.setChecked(True)
        shape_sample_actions.addWidget(self.clothing_fit_include_neutral)
        fit_form.addRow(shape_sample_actions)
        self.clothing_fit_clips = QListWidget()
        self.clothing_fit_clips.setMaximumHeight(90)
        fit_form.addRow("Additional clips (check to sample)", self.clothing_fit_clips)
        fit_actions = _ButtonGrid(2)
        self.clothing_fit_analyze_button = QPushButton("Analyze Current Pose")
        self.clothing_fit_analyze_button.clicked.connect(self.analyze_clothing_fit)
        self.clothing_fit_batch_button = QPushButton("Sample Shapes + Animations")
        self.clothing_fit_batch_button.clicked.connect(lambda: self.analyze_clothing_fit(batch=True))
        self.clothing_fit_cancel_button = QPushButton("Cancel")
        self.clothing_fit_cancel_button.setEnabled(False)
        self.clothing_fit_cancel_button.clicked.connect(self.cancel_clothing_fit)
        self.clothing_fit_select_button = QPushButton("Select Reported Vertices")
        self.clothing_fit_select_button.setEnabled(False)
        self.clothing_fit_select_button.clicked.connect(self.select_clothing_fit_vertices)
        self.clothing_fit_select_faces_button = QPushButton("Select Crossing Faces")
        self.clothing_fit_select_faces_button.setEnabled(False)
        self.clothing_fit_select_faces_button.clicked.connect(self.select_clothing_fit_faces)
        fit_actions.append(self.clothing_fit_analyze_button)
        fit_actions.append(self.clothing_fit_batch_button)
        fit_actions.append(self.clothing_fit_cancel_button)
        fit_actions.append(self.clothing_fit_select_button)
        fit_actions.append(self.clothing_fit_select_faces_button)
        fit_form.addRow(fit_actions)
        self.clothing_fit_overlay_toggle = QCheckBox("Show clearance overlay on garment")
        self.clothing_fit_overlay_toggle.toggled.connect(self._set_fit_visualization)
        fit_form.addRow(self.clothing_fit_overlay_toggle)
        fit_form.addRow(QLabel(
            "Overlay: red crossing, orange low clearance, yellow provisional inside, green clear, gray unknown. "
            "Inside/outside uses ray parity only when the body passes topology and self-intersection qualification."
        ))
        self.clothing_fit_report = QLabel(
            "Samples garment vertices against the current body surface and current evaluated pose. "
            "This is a discrete unsigned-distance check; triangle intersections and animation between frames are not tested."
        )
        self.clothing_fit_report.setWordWrap(True)
        fit_form.addRow(self.clothing_fit_report)
        layout.addWidget(CollapsibleSection.from_group(fit_group))
        self._clothing_fit_worker = None
        self._clothing_fit_progress_dialog = None
        self._clothing_geometry_worker = None
        self._clothing_geometry_progress_dialog = None
        self._clothing_fit_report_data = None
        self._clothing_fit_batch_report_data = None
        self._fit_report_generation = None
        self._populate_clothing_fit_shape_samples()

        pose_group = QGroupBox("Bone Pose Preview")
        pose_form = QFormLayout(pose_group)
        self.rig_pose_translation = [self._number(0.0) for _ in range(3)]
        self.rig_pose_rotation = [self._number(0.0, -360.0, 360.0) for _ in range(3)]
        self.rig_pose_translation_label = QLabel(f"Bone translation offset ({self.display_unit})")
        pose_form.addRow(self.rig_pose_translation_label, self._number_triple(self.rig_pose_translation))
        pose_form.addRow("Local rotation (degrees)", self._number_triple(self.rig_pose_rotation))
        pose_button = QPushButton("Apply Bone Pose")
        pose_button.setToolTip("Apply absolute local translation and XYZ rotation; deformation is calculated from the stored rest shape.")
        pose_button.clicked.connect(self.pose_active_bone)
        pose_form.addRow(pose_button)
        layout.addWidget(CollapsibleSection.from_group(pose_group))
        self.rig_status = QLabel("Create a skeleton, add bones, select a mesh, and bind it to begin.")
        self.rig_status.setWordWrap(True)
        check_group = QGroupBox("Rigged DAE Check")
        check_layout = QVBoxLayout(check_group)
        check_layout.addWidget(QLabel(
            "Rigged DAE export is limited to the built-in classic 26-joint profile, at most four normalized influences "
            "per vertex, and meshes with weights on every vertex. Viewer upload and in-world deformation still need owner validation."
        ))
        preflight_button = QPushButton("Validate Rigged DAE")
        preflight_button.setToolTip(
            "Check the classic skeleton, bind relationship, and vertex weights required for rigged COLLADA export. "
            "This does not predict garment fit or certify viewer deformation."
        )
        preflight_button.clicked.connect(self.preflight_active_rig)
        check_layout.addWidget(preflight_button)
        layout.addWidget(CollapsibleSection.from_group(check_group))
        layout.addWidget(self.rig_status)
        layout.addStretch(1)
        self.rig_skeleton_combo.currentIndexChanged.connect(self._refresh_rig_bones)
        self.rig_bone_combo.currentIndexChanged.connect(self._select_rig_bone_in_tree)
        self.rig_skeleton_combo.currentIndexChanged.connect(self._refresh_weight_transfer_controls)
        self._refresh_clothing_fit_controls()
        self._refresh_rig_controls()
        self._refresh_animation_controls()
        return page

    def _active_shape_rig(self):
        if not hasattr(self, "rig_skeleton_combo"):
            return None
        return self.scene.skeletons.get(self.rig_skeleton_combo.currentData())

    def _refresh_avatar_skeleton_compatibility(self, *_args):
        if not hasattr(self, "avatar_skeleton_compatibility_summary"):
            return
        rig = self._active_shape_rig()
        if rig is None:
            self.avatar_skeleton_compatibility_summary.setText(
                "Select a skeleton to compare Classic, Bento, and Fitted Mesh references.")
            self.avatar_skeleton_compatibility_button.setEnabled(False)
            return
        try:
            from .skeleton_compatibility import skeleton_compatibility_report
            report = skeleton_compatibility_report(rig)
            summaries = []
            for family, label in (("classic", "Classic"), ("bento", "Bento"),
                                  ("fitted_mesh", "Fitted Mesh")):
                item = report["families"][family]
                summaries.append(f"{label}: {item['matched_names']}/{item['expected_bones']} names, "
                                 f"{len(item['missing_bones'])} missing, "
                                 f"{len(item['parent_mismatches'])} parent differences")
            collision = report["collision_volume_baseline"]
            self.avatar_skeleton_compatibility_summary.setText(
                "; ".join(summaries) + f". Collision transforms: {collision['matched']}/"
                f"{collision['expected']}. Diagnostic only; name matches do not verify bind data or ownership.")
            self.avatar_skeleton_compatibility_button.setEnabled(True)
        except Exception as exc:
            self.avatar_skeleton_compatibility_summary.setText(
                f"Pinned Viewer skeleton comparison unavailable: {exc}")
            self.avatar_skeleton_compatibility_button.setEnabled(False)

    def review_avatar_skeleton_compatibility(self):
        rig = self._active_shape_rig()
        if rig is None:
            return
        from .skeleton_compatibility import (
            format_skeleton_compatibility_report, skeleton_compatibility_report,
        )
        report = skeleton_compatibility_report(rig)
        dialog = QDialog(self)
        dialog.setWindowTitle("Second Life Skeleton Compatibility")
        dialog.resize(760, 600)
        layout = QVBoxLayout(dialog)
        details = QPlainTextEdit()
        details.setReadOnly(True)
        details.setPlainText(format_skeleton_compatibility_report(report))
        layout.addWidget(details, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        buttons.accepted.connect(dialog.accept)
        layout.addWidget(buttons)
        dialog.exec()

    def _refresh_avatar_shape_controls(self, *_args):
        if not hasattr(self, "avatar_shape_category"):
            return
        self._avatar_shape_refreshing = True
        try:
            rig = self._active_shape_rig()
            sex_blocker = QSignalBlocker(self.avatar_shape_sex)
            index = self.avatar_shape_sex.findData(rig.avatar_shape_sex if rig else "female")
            self.avatar_shape_sex.setCurrentIndex(max(0, index))
            del sex_blocker
            available = {bone.name for bone in rig.bones} if rig else set()
            from .viewer_collision_baselines import collision_volume_baselines
            baseline_names_for_ui = set(collision_volume_baselines())
            records = [record for record in shape_parameters()
                       if record["sex"] in {"all", rig.avatar_shape_sex if rig else "female"}
                       and ({effect["name"] for effect in (*record["bones"], *record["collision_volumes"])}
                            & available)]
            categories = sorted({record["category"] for record in records}, key=str.casefold)
            category_blocker = QSignalBlocker(self.avatar_shape_category)
            previous_category = self.avatar_shape_category.currentData()
            self.avatar_shape_category.clear()
            for category in categories:
                self.avatar_shape_category.addItem(category, category)
            target_category = previous_category if previous_category in categories else (categories[0] if categories else None)
            self.avatar_shape_category.setCurrentIndex(self.avatar_shape_category.findData(target_category))
            del category_blocker
            self._refresh_avatar_shape_parameters()
            if rig is None:
                self.avatar_shape_status.setText("Select a skeleton to preview supported viewer-defined joint effects.")
                self.avatar_collision_baseline_status.setText("No skeleton selected.")
                self.approve_collision_baseline_button.setEnabled(False)
            else:
                report = shape_compatibility(rig)
                self.avatar_shape_status.setText(
                    f"Viewer definition {REFERENCE_ID.rsplit('-', 1)[-1][:12]}: "
                    f"{report['evaluated_parameters']} direct/driven values currently evaluated on exact-name joints; "
                    f"{report['recognized_parameters']} stored values recognized in the broader viewer catalog; "
                    f"{report['preserved_unsupported_parameters']} stored values preserved but not evaluated. "
                    f"{report['generated_driver_parameters']} driver-generated transform values; "
                    f"{report['evaluated_bones']} exact-name joints currently affected; "
                    f"{len(report['missing_effect_bones'])} effect joint names missing from this rig. "
                    "Missing joints are not created or substituted. "
                    f"{len(report['unsupported_driver_targets'])} driver targets lack safe range metadata. "
                    "Only the separate selected-morph reference preview uses the bundled standard Viewer meshes; imported meshes "
                    "do not receive surface morphs, and other appearance/material effects remain unsupported. "
                    "This is a supported transform subset, not complete Viewer shape parity. "
                    "Original bind data and weights remain untouched."
                )
                baseline = report["collision_baseline"]
                mismatch_preview = "; ".join(baseline["mismatches"][:3])
                if len(baseline["mismatches"]) > 3:
                    mismatch_preview += f"; and {len(baseline['mismatches']) - 3} more differences"
                self.avatar_collision_baseline_status.setText(
                    f"Pinned Viewer baseline {baseline['status']}: {baseline['matched']}/"
                    f"{baseline['expected']} collision transforms match. {baseline['message']} "
                    f"{mismatch_preview} "
                    "Collision-volume shape deltas stay inactive until verified or explicitly approved; "
                    "approval does not rewrite rest, bind, inverse-bind, or offset data."
                )
                self.avatar_collision_baseline_status.setToolTip(
                    "\n".join(baseline["mismatches"]) or baseline["message"]
                )
                self.approve_collision_baseline_button.setEnabled(
                    baseline["status"] in {"ambiguous", "stale_approval"}
                    and any(bone.name in baseline_names_for_ui for bone in rig.bones)
                )
        finally:
            self._avatar_shape_refreshing = False
        self._refresh_viewer_driver_source_options()
        if getattr(self, "_viewer_morph_reference_preview", None) is not None:
            self._update_viewer_morph_reference_preview()

    def _refresh_avatar_shape_parameters(self, *_args):
        if not hasattr(self, "avatar_shape_parameter"):
            return
        rig = self._active_shape_rig()
        category = self.avatar_shape_category.currentData()
        available = {bone.name for bone in rig.bones} if rig else set()
        records = [record for record in shape_parameters()
                   if record["category"] == category
                   and record["sex"] in {"all", rig.avatar_shape_sex if rig else "female"}
                   and ({effect["name"] for effect in (*record["bones"], *record["collision_volumes"])}
                        & available)]
        blocker = QSignalBlocker(self.avatar_shape_parameter)
        previous = self.avatar_shape_parameter.currentData()
        self.avatar_shape_parameter.clear()
        for record in records:
            self.avatar_shape_parameter.addItem(record["name"], record["id"])
            self.avatar_shape_parameter.setItemData(
                self.avatar_shape_parameter.count() - 1,
                "Evaluated subset: Viewer-defined additive joint scale/position deltas on exact-name bones. "
                "Collision-volume deltas require a verified or explicitly approved pinned Viewer baseline. "
                "Imported meshes do not receive surface morphs. The separate selected-morph reference preview uses one bundled standard Viewer mesh at a time.",
                Qt.ItemDataRole.ToolTipRole,
            )
        index = self.avatar_shape_parameter.findData(previous)
        self.avatar_shape_parameter.setCurrentIndex(index if index >= 0 else (0 if records else -1))
        del blocker
        self.avatar_shape_parameter.setEnabled(bool(records))
        self.avatar_shape_slider.setEnabled(bool(records))
        self.avatar_shape_value.setEnabled(bool(records))
        if not records and hasattr(self, "avatar_shape_status"):
            self.avatar_shape_status.setText("This skeleton has no exact joint names for the supported viewer shape effects.")
        self._refresh_avatar_shape_value()

    def approve_viewer_collision_baseline(self):
        rig = self._active_shape_rig()
        if rig is None:
            return
        answer = QMessageBox.question(
            self,
            "Approve Second Life Collision Baseline",
            "This records your confirmation that this rig uses the standard Second Life collision-volume "
            "baseline even though its imported transforms do not exactly match the pinned Viewer reference.\n\n"
            "It does not change the skeleton. Approval becomes inactive if the collision transforms change. "
            "Continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._run("approve_viewer_collision_baseline", {
            "skeleton_id": rig.id,
            "object_ids": rig.bound_object_ids(),
            "confirmation": "I confirm this rig uses the standard Second Life collision baseline",
        })
        self._refresh_avatar_shape_controls()

    def _refresh_avatar_shape_value(self, *_args):
        if not hasattr(self, "avatar_shape_parameter"):
            return
        definition = parameter_map().get(self.avatar_shape_parameter.currentData())
        rig = self._active_shape_rig()
        if definition is None:
            return
        effective, driver_report = evaluate_parameter_drivers(
            rig.avatar_shape_values, rig.avatar_shape_sex,
            include_defaults=bool(rig.avatar_shape_xml_source_b64)
        ) if rig else ({}, {"generated": {}})
        value = (effective.get(definition["id"], definition["default"])
                 if rig else definition["default"])
        generated = definition["id"] in driver_report["generated"]
        direct_names = sorted({effect["name"] for effect in definition["bones"]})
        collision_names = sorted({effect["name"] for effect in definition["collision_volumes"]})
        available_names = {bone.name for bone in rig.bones} if rig else set()
        matched = [name for name in direct_names if name in available_names]
        baseline_active = bool(
            rig and shape_compatibility(rig)["collision_baseline"]["active"]
        )
        if baseline_active:
            matched.extend(name for name in collision_names if name in available_names)
        if matched:
            effect_state = ("Evaluated by the native skeletal/collision transform preview on: "
                            + ", ".join(matched) + ".")
        else:
            effect_state = "Recognized in the viewer definition, but no effect is evaluated on this skeleton."
        pending = [name for name in collision_names if name in available_names] if not baseline_active else []
        if pending:
            effect_state += (" Collision-volume joints present but inactive until their standard Viewer "
                             "baseline is verified or explicitly approved: " + ", ".join(pending) + ".")
        if generated:
            effect_state += " This value is generated by a viewer driver; its authored source value is retained."
        effect_state += (
            " Surface morph and appearance effects are not applied to imported meshes; "
            "the separate selected-morph reference preview shows one bundled standard Viewer mesh at a time."
        )
        self._avatar_shape_refreshing = True
        try:
            spin_blocker = QSignalBlocker(self.avatar_shape_value)
            slider_blocker = QSignalBlocker(self.avatar_shape_slider)
            source_note = "  (viewer-driven preview; source value is preserved)" if generated else ""
            self.avatar_shape_default_label.setText(
                f"{definition['default']:g}  ({definition['minimum']:g} to {definition['maximum']:g}){source_note}"
            )
            self.avatar_shape_parameter_status.setText(effect_state)
            self.avatar_shape_value.setRange(definition["minimum"], definition["maximum"])
            self.avatar_shape_value.setValue(value)
            span = definition["maximum"] - definition["minimum"]
            self.avatar_shape_slider.setValue(round((value - definition["minimum"]) / span * 1000)
                                              if span else 0)
            self.avatar_shape_slider.setEnabled(not generated)
            self.avatar_shape_value.setEnabled(not generated)
            del spin_blocker, slider_blocker
        finally:
            self._avatar_shape_refreshing = False

    def _apply_avatar_shape_slider(self, value: int):
        if self._avatar_shape_refreshing:
            return
        definition = parameter_map().get(self.avatar_shape_parameter.currentData())
        if definition is None:
            return
        value = definition["minimum"] + (definition["maximum"] - definition["minimum"]) * value / 1000
        blocker = QSignalBlocker(self.avatar_shape_value)
        self.avatar_shape_value.setValue(value)
        del blocker
        self._commit_avatar_shape_value(value)

    def _apply_avatar_shape_spin(self, value: float):
        if self._avatar_shape_refreshing:
            return
        definition = parameter_map().get(self.avatar_shape_parameter.currentData())
        if definition is None:
            return
        blocker = QSignalBlocker(self.avatar_shape_slider)
        span = definition["maximum"] - definition["minimum"]
        self.avatar_shape_slider.setValue(round((value - definition["minimum"]) / span * 1000)
                                          if span else 0)
        del blocker
        self._commit_avatar_shape_value(value)

    def _commit_avatar_shape_value(self, value: float):
        rig = self._active_shape_rig()
        definition = parameter_map().get(self.avatar_shape_parameter.currentData())
        if rig is None or definition is None:
            return
        values = dict(rig.avatar_shape_values)
        if math.isclose(value, definition["default"], abs_tol=1e-9):
            values.pop(definition["id"], None)
        else:
            values[definition["id"]] = value
        self._commit_avatar_shape(values, self.avatar_shape_sex.currentData())

    def _commit_avatar_shape(self, values: dict[str, float], sex: str,
                             source_xml_b64: str | None = None):
        rig = self._active_shape_rig()
        if rig is None:
            return
        args = {
            "skeleton_id": rig.id, "values": values, "sex": sex,
            "object_ids": rig.bound_object_ids(),
        }
        if source_xml_b64 is not None:
            args["source_xml_b64"] = source_xml_b64
        self._run("set_avatar_shape", args)
        self._refresh_avatar_shape_controls()

    def _apply_avatar_shape_sex(self, *_args):
        if self._avatar_shape_refreshing:
            return
        rig = self._active_shape_rig()
        if rig is not None and rig.avatar_shape_sex != self.avatar_shape_sex.currentData():
            self._commit_avatar_shape(dict(rig.avatar_shape_values), self.avatar_shape_sex.currentData())

    def reset_avatar_shape_parameter(self):
        rig = self._active_shape_rig()
        definition = parameter_map().get(self.avatar_shape_parameter.currentData())
        if rig is None or definition is None:
            return
        values = dict(rig.avatar_shape_values)
        values.pop(definition["id"], None)
        self._commit_avatar_shape(values, rig.avatar_shape_sex)

    def reset_avatar_shape(self):
        rig = self._active_shape_rig()
        if rig is not None:
            self._commit_avatar_shape({}, rig.avatar_shape_sex)

    def import_avatar_shape_xml(self):
        rig = self._active_shape_rig()
        if rig is None:
            self.report_error("Select or create the target skeleton before importing an avatar shape.")
            return
        path, _ = QFileDialog.getOpenFileName(self, "Import Second Life Avatar Shape", "",
                                              "Avatar shape XML (*.xml);;All files (*.*)")
        if not path:
            return
        try:
            source = Path(path)
            if source.stat().st_size > MAX_SHAPE_XML_BYTES:
                raise ValueError("Shape XML exceeds the 4 MiB safety limit")
            parsed = parse_shape_xml(source.read_bytes())
            preview = (
                f"Parameters: {parsed['parameter_count']}\n"
                f"Recognized by the pinned viewer catalog: {parsed['recognized_count']}\n"
                f"Recognized direct or driven parameter values: {parsed['evaluated_count']}\n"
                f"Preserved but not directly previewed: {parsed['preserved_unsupported_count']}\n"
                f"Viewer defaults evaluated for omitted driver inputs: {parsed['default_driver_input_count']} "
                "(evaluation only; not added to saved source values)\n"
                f"Default-driven preview values: {parsed['generated_from_defaults_count']}\n"
                f"Texture UUID records preserved (not downloaded): {len(parsed['textures'])}\n\n"
                "The original XML will be retained in the project. Continue and apply supported preview effects?"
            )
            if QMessageBox.question(self, "Review Avatar Shape Import", preview,
                                    QMessageBox.StandardButton.Apply | QMessageBox.StandardButton.Cancel,
                                    QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Apply:
                return
            self._commit_avatar_shape(parsed["values"], parsed["sex"], parsed["raw_b64"])
            if parsed["warnings"]:
                self.report_error("Shape imported with preserved records Nexus does not interpret: "
                                  + "; ".join(parsed["warnings"][:5]))
        except (OSError, ValueError, TypeError) as exc:
            self.report_error(f"Could not import avatar shape XML: {exc}")

    def _write_avatar_shape_xml(self, title: str, payload: bytes) -> None:
        path, _ = QFileDialog.getSaveFileName(self, title, "Nexus Avatar Shape.xml",
                                              "Avatar shape XML (*.xml)")
        if not path:
            return
        target = Path(path)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(prefix=f".{target.name}.", suffix=".tmp",
                                             dir=target.parent, delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, target)
        except OSError as exc:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
            self.report_error(f"Could not export avatar shape XML: {exc}")

    def export_current_avatar_shape_xml(self):
        rig = self._active_shape_rig()
        if rig is None:
            self.report_error("Select a skeleton before exporting its avatar shape.")
            return
        try:
            payload = export_shape_xml(rig.avatar_shape_values, rig.avatar_shape_xml_source_b64,
                                       rig.name, rig.avatar_shape_sex)
            self._write_avatar_shape_xml("Export Current Avatar Shape", payload)
        except (ValueError, TypeError) as exc:
            self.report_error(f"Could not create current avatar shape XML: {exc}")

    def export_original_avatar_shape_xml(self):
        rig = self._active_shape_rig()
        if rig is None or rig.avatar_shape_xml_source_b64 is None:
            self.report_error("This skeleton has no imported shape XML source to preserve.")
            return
        try:
            from .avatar_shape import validate_shape_xml_source
            import base64
            validate_shape_xml_source(rig.avatar_shape_xml_source_b64)
            self._write_avatar_shape_xml(
                "Export Original Imported Shape XML",
                base64.b64decode(rig.avatar_shape_xml_source_b64, validate=True),
            )
        except (ValueError, TypeError) as exc:
            self.report_error(f"Could not export original avatar shape XML: {exc}")

    def save_avatar_shape_preset(self):
        rig = self._active_shape_rig()
        if rig is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save Avatar Shape Preset", "Avatar Shape.json",
                                              "Nexus shape preset (*.json)")
        if not path:
            return
        payload = {"format": "nexus-avatar-shape", "version": 1, "reference": REFERENCE_ID,
                   "sex": rig.avatar_shape_sex, "values": rig.avatar_shape_values}
        target = Path(path)
        temporary = target.with_name(f".{target.name}.tmp")
        try:
            temporary.write_text(json.dumps(payload, ensure_ascii=False, allow_nan=False, indent=2), encoding="utf-8")
            os.replace(temporary, target)
        except (OSError, ValueError) as exc:
            temporary.unlink(missing_ok=True)
            self.report_error(f"Could not save avatar shape preset: {exc}")

    def load_avatar_shape_preset(self):
        rig = self._active_shape_rig()
        if rig is None:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Load Avatar Shape Preset", "",
                                              "Nexus shape preset (*.json)")
        if not path:
            return
        try:
            source = Path(path)
            if source.stat().st_size > 1_048_576:
                raise ValueError("Shape preset exceeds the 1 MiB safety limit")
            payload = json.loads(source.read_text(encoding="utf-8"))
            if (not isinstance(payload, dict) or payload.get("format") not in {"nexus-avatar-shape", "aurora-avatar-shape"}
                    or payload.get("version") != 1 or not isinstance(payload.get("values"), dict)):
                raise ValueError("Unsupported Nexus avatar shape preset")
            from .avatar_shape import validate_shape_values
            validate_shape_values(payload["values"], payload.get("sex"))
            self._commit_avatar_shape(payload["values"], payload["sex"])
        except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
            self.report_error(f"Could not load avatar shape preset: {exc}")

    def _refresh_rig_controls(self):
        if not hasattr(self, "rig_skeleton_combo"):
            return
        previous = self.rig_skeleton_combo.currentData()
        blocker = QSignalBlocker(self.rig_skeleton_combo)
        self.rig_skeleton_combo.clear()
        for rig in sorted(self.scene.skeletons.values(), key=lambda item: item.name.casefold()):
            self.rig_skeleton_combo.addItem(rig.name, rig.id)
        index = self.rig_skeleton_combo.findData(previous)
        if index < 0 and self.rig_skeleton_combo.count():
            index = 0
        self.rig_skeleton_combo.setCurrentIndex(index)
        del blocker
        self._refresh_rig_transform_provenance()
        self._refresh_rig_bones()
        active = self.scene.objects.get(self.scene.active_object_id)
        if active and active.skin_binding:
            self.rig_status.setText(
                f"{active.name}: bound to {self.scene.skeletons[active.skin_binding.skeleton_id].name}; "
                f"{sum(bool(row) for row in active.skin_binding.weights)} vertices have weights."
            )
        elif active:
            self.rig_status.setText(f"Active mesh: {active.name}. Bind it to the active skeleton to start weighting.")
        else:
            self.rig_status.setText("Create a skeleton, add bones, select a mesh, and bind it to begin.")
        self._refresh_unresolved_skin_controls()
        self._refresh_avatar_shape_controls()
        self._refresh_weight_transfer_controls()
        self._refresh_clothing_fit_controls()
        self._refresh_weight_editor()

    def _refresh_clothing_fit_controls(self):
        if not hasattr(self, "clothing_fit_body"):
            return
        if self._clothing_fit_worker is not None:
            self.cancel_clothing_fit()
        if self._clothing_geometry_worker is not None or self._clothing_geometry_preview is not None:
            self.cancel_clothing_geometry_preview()
        options = sorted((obj for obj in self.scene.objects.values() if obj.mesh is not None),
                         key=lambda item: item.name.casefold())
        for combo in (self.clothing_fit_body, self.clothing_fit_garment):
            previous = combo.currentData()
            blocker = QSignalBlocker(combo)
            combo.clear()
            for obj in options:
                combo.addItem(obj.name, obj.id)
            index = combo.findData(previous)
            if index >= 0:
                combo.setCurrentIndex(index)
            del blocker
        previous_clip = self.clothing_fit_clip.currentData()
        blocker = QSignalBlocker(self.clothing_fit_clip)
        self.clothing_fit_clip.clear()
        for clip in sorted(self.scene.animation_clips.values(), key=lambda item: item.name.casefold()):
            self.clothing_fit_clip.addItem(clip.name, clip.id)
        clip_index = self.clothing_fit_clip.findData(previous_clip)
        self.clothing_fit_clip.setCurrentIndex(clip_index if clip_index >= 0 else 0)
        del blocker
        previous_animation_checks = {
            self.clothing_fit_clips.item(index).data(Qt.ItemDataRole.UserRole):
            self.clothing_fit_clips.item(index).checkState()
            for index in range(self.clothing_fit_clips.count())
        }
        self.clothing_fit_clips.clear()
        for clip in sorted(self.scene.animation_clips.values(), key=lambda item: item.name.casefold()):
            item = QListWidgetItem(clip.name)
            item.setData(Qt.ItemDataRole.UserRole, clip.id)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(previous_animation_checks.get(clip.id, Qt.CheckState.Unchecked))
            self.clothing_fit_clips.addItem(item)
        self.clothing_fit_batch_button.setEnabled(True)
        self._populate_clothing_fit_shape_samples()
        self._clothing_fit_report_data = None
        self._clothing_fit_batch_report_data = None
        self.clothing_fit_select_button.setEnabled(False)

    def _populate_clothing_fit_shape_samples(self):
        if not hasattr(self, "clothing_fit_shapes"):
            return
        saved = [(self.clothing_fit_shapes.item(index).text(),
                  self.clothing_fit_shapes.item(index).data(Qt.ItemDataRole.UserRole),
                  self.clothing_fit_shapes.item(index).checkState())
                 for index in range(self.clothing_fit_shapes.count())
                 if self.clothing_fit_shapes.item(index).data(Qt.ItemDataRole.UserRole + 1) == "file"]
        previous_checks = {
            self.clothing_fit_shapes.item(index).data(Qt.ItemDataRole.UserRole + 1):
            self.clothing_fit_shapes.item(index).checkState()
            for index in range(self.clothing_fit_shapes.count())
        }
        self.clothing_fit_shapes.clear()
        active = self.scene.objects.get(self.clothing_fit_body.currentData())
        if active is None or active.skin_binding is None:
            candidate = self.scene.objects.get(self.clothing_fit_garment.currentData())
            active = candidate if candidate is not None and candidate.skin_binding is not None else active
        rig = self.scene.skeletons.get(active.skin_binding.skeleton_id) if active and active.skin_binding else None
        current = {"name": "Current shape", "values": dict(rig.avatar_shape_values) if rig else {},
                   "sex": rig.avatar_shape_sex if rig else "female"}
        for label, key, config, checked in (
                ("Neutral shape", "neutral", {"name": "Neutral", "values": {}, "sex": "female"}, True),
                ("Current shape", "current", current, True)):
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, config)
            item.setData(Qt.ItemDataRole.UserRole + 1, key)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(previous_checks.get(key, Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked))
            self.clothing_fit_shapes.addItem(item)
        for text, config, check_state in saved:
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, config)
            item.setData(Qt.ItemDataRole.UserRole + 1, "file")
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(check_state)
            self.clothing_fit_shapes.addItem(item)

    def add_clothing_fit_shape_sample(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Add Shape Sample", "", "Shape presets and Linden XML (*.json *.xml);;All files (*.*)")
        if not path:
            return
        source = Path(path)
        try:
            if source.suffix.lower() == ".xml":
                parsed = parse_shape_xml(source.read_bytes())
                config = {"name": source.stem, "values": parsed["values"], "sex": parsed["sex"]}
            else:
                payload = json.loads(source.read_text(encoding="utf-8"))
                if (not isinstance(payload, dict) or payload.get("format") not in {"nexus-avatar-shape", "aurora-avatar-shape"}
                        or payload.get("version") != 1 or not isinstance(payload.get("values"), dict)):
                    raise ValueError("Unsupported Nexus avatar shape preset")
                from .avatar_shape import validate_shape_values
                validate_shape_values(payload["values"], payload.get("sex"))
                config = {"name": source.stem, "values": payload["values"], "sex": payload["sex"]}
            item = QListWidgetItem(config["name"])
            item.setData(Qt.ItemDataRole.UserRole, config)
            item.setData(Qt.ItemDataRole.UserRole + 1, "file")
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            self.clothing_fit_shapes.addItem(item)
        except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
            self.report_error(f"Could not add shape sample: {exc}")

    def preview_clothing_surface_offset(self):
        self._create_clothing_geometry_preview("offset")

    def preview_clothing_smooth(self):
        self._create_clothing_geometry_preview("smooth")

    def preview_clothing_clearance(self):
        self._create_clothing_geometry_preview("clearance")

    def _create_clothing_geometry_preview(self, operation):
        object_id = self.clothing_fit_garment.currentData()
        if (not object_id or self.scene.active_object_id != object_id
                or self.scene.selection_mode != "vertex" or self.scene.component_object_id != object_id
                or not self.scene.selected_vertex_indices):
            self.report_error("Select the garment in Vertex mode and select the region to fit.")
            return
        if self._clothing_geometry_worker is not None:
            self.report_error("Wait for or cancel the current fitting preview first.")
            return
        body_id = self.clothing_fit_body.currentData()
        compare = self.clothing_fit_compare_toggle.isChecked()
        if operation != "clearance" and (body_id == object_id or not compare):
            body_id = None
        value = (self.clothing_fit_offset.value() if operation == "offset"
                 else self.clothing_fit_threshold.value() if operation == "clearance" else 0.0)
        try:
            scene_data = self.scene.to_dict()
            fingerprint = _fit_fingerprint(self.scene, object_id, body_id)
            worker = _GeometryFitWorker(
                scene_data, object_id, operation, self.scene.selected_vertex_indices, value,
                self._clothing_geometry_preview_completed, self._clothing_geometry_preview_progress,
                body_id, fingerprint, {
                    "threshold": self.clothing_fit_threshold.value(), "compare": compare,
                    "falloff_radius": self.clothing_fit_falloff_radius.value(),
                    "falloff_curve": self.clothing_fit_falloff_curve.currentData(),
                },
            )
        except (ValueError, KeyError, TypeError, ArithmeticError) as exc:
            self.report_error(f"Fitting preview was not created: {exc}")
            return
        self._clothing_geometry_worker = worker
        self.clothing_fit_offset_preview_button.setEnabled(False)
        self.clothing_fit_smooth_preview_button.setEnabled(False)
        self.clothing_fit_clearance_preview_button.setEnabled(False)
        self.clothing_fit_cancel_geometry_button.setEnabled(True)
        dialog = QProgressDialog("Preparing detached fitting preview…", "Cancel", 0, 0, self)
        dialog.setWindowTitle("Clothing Fit Preview")
        dialog.setWindowModality(Qt.WindowModality.NonModal)
        dialog.setMinimumDuration(0)
        dialog.setAutoClose(False)
        dialog.setAutoReset(False)
        dialog.canceled.connect(worker.cancel_event.set)
        dialog.show()
        self._clothing_geometry_progress_dialog = dialog
        self.clothing_fit_report.setText("Building detached rest-space fitting preview; scene geometry is unchanged…")
        self._export_pool.start(worker)

    @Slot(object, int, int, str)
    def _clothing_geometry_preview_progress(self, worker, done, total, phase):
        if worker is not self._clothing_geometry_worker or self._clothing_geometry_progress_dialog is None:
            return
        dialog = self._clothing_geometry_progress_dialog
        if total > 0:
            dialog.setRange(0, 1000)
            dialog.setValue(min(1000, int(done * 1000 / total)))
            dialog.setLabelText(f"{phase} ({min(100, int(done * 100 / total))}%)")
        else:
            dialog.setRange(0, 0)
            dialog.setLabelText(phase)

    @Slot(object, object, object, bool)
    def _clothing_geometry_preview_completed(self, worker, preview, error, cancelled):
        if worker is not self._clothing_geometry_worker:
            return
        self._clothing_geometry_worker = None
        dialog = self._clothing_geometry_progress_dialog
        self._clothing_geometry_progress_dialog = None
        if dialog is not None:
            dialog.close()
        self.clothing_fit_offset_preview_button.setEnabled(True)
        self.clothing_fit_smooth_preview_button.setEnabled(True)
        self.clothing_fit_clearance_preview_button.setEnabled(True)
        if cancelled:
            self._clothing_geometry_preview = None
            self.clothing_fit_apply_geometry_button.setEnabled(False)
            self.clothing_fit_cancel_geometry_button.setEnabled(False)
            self.clothing_fit_report.setText("Fitting preview cancelled; the scene was not changed.")
            return
        if error:
            self._clothing_geometry_preview = None
            self.clothing_fit_apply_geometry_button.setEnabled(False)
            self.clothing_fit_cancel_geometry_button.setEnabled(False)
            self.clothing_fit_report.setText(f"No fitting preview was created: {error}")
            return
        try:
            current = _fit_fingerprint(self.scene, preview.garment_id, worker.reference_body_id)
        except (ValueError, KeyError, TypeError):
            current = None
        if current != worker.fingerprint:
            self._clothing_geometry_preview = None
            self.clothing_fit_apply_geometry_button.setEnabled(False)
            self.clothing_fit_cancel_geometry_button.setEnabled(False)
            self.clothing_fit_report.setText("Fitting preview discarded because geometry or transforms changed.")
            return
        self._clothing_geometry_preview = preview
        self.clothing_fit_apply_geometry_button.setEnabled(bool(preview.affected_vertices))
        self.clothing_fit_cancel_geometry_button.setEnabled(True)
        self.clothing_fit_report.setText(
            f"Detached {preview.operation.replace('_', ' ')} preview: {len(preview.affected_vertices):,} vertices "
            f"({len(preview.falloff_vertices):,} by falloff); "
            f"maximum displacement {preview.maximum_displacement:.6g} m, mean "
            f"{preview.mean_displacement:.6g} m.\n{self._fit_comparison_text(preview)}\n"
            + ("The wireframe shows proposed rest geometry in the clearance colors. "
               if preview.comparison is not None else "Teal wireframe shows proposed rest geometry. ") +
            "Bound garments require neutral pose and no active avatar shape; original geometry remains unchanged."
        )
        for canvas in self._canvases.values():
            canvas.update()

    def _fit_comparison_text(self, preview):
        if preview.comparison is None:
            return f"Before/after fit is unavailable: {preview.comparison_unavailable.rstrip('.')}."
        summary = preview.comparison.summary()
        before, after = summary["before"], summary["after"]
        body = self.scene.objects[preview.reference_body_id].name
        inside = (f"Inside the body: {before['inside_vertices']:,} → {after['inside_vertices']:,} vertices "
                  f"(deepest {before['deepest_inside']:.6g} → {after['deepest_inside']:.6g} m)"
                  if before["inside_vertices"] is not None
                  else "Inside or outside is unknown because the body is not a reliable solid")
        return "\n".join((
            f"Fit against {body}, before → after:",
            f"• Smallest surface distance: {before['minimum_distance']:.6g} → {after['minimum_distance']:.6g} m",
            f"• Average surface distance: {before['mean_distance']:.6g} → {after['mean_distance']:.6g} m",
            f"• Below {summary['threshold']:.6g} m clearance: {before['below_threshold_vertices']:,} → "
            f"{after['below_threshold_vertices']:,} vertices",
            f"• {inside}",
            f"• Crossing faces: {before['crossing_faces']:,} → {after['crossing_faces']:,}",
            f"• Vertices that got worse: {summary['worsened_vertices']:,}",
        ))

    def cancel_clothing_geometry_preview(self):
        self._clothing_geometry_preview = None
        worker = self._clothing_geometry_worker
        if worker is not None:
            worker.cancel_event.set()
            self._clothing_geometry_worker = None
        dialog = self._clothing_geometry_progress_dialog
        self._clothing_geometry_progress_dialog = None
        if dialog is not None:
            dialog.close()
        if hasattr(self, "clothing_fit_apply_geometry_button"):
            self.clothing_fit_apply_geometry_button.setEnabled(False)
            self.clothing_fit_cancel_geometry_button.setEnabled(False)
            self.clothing_fit_offset_preview_button.setEnabled(True)
            self.clothing_fit_smooth_preview_button.setEnabled(True)
            self.clothing_fit_clearance_preview_button.setEnabled(True)
        for canvas in getattr(self, "_canvases", {}).values():
            canvas.update()

    def apply_clothing_geometry_preview(self):
        preview = self._clothing_geometry_preview
        if preview is None:
            return
        try:
            if _fit_fingerprint(self.scene, preview.garment_id, preview.reference_body_id) != preview.fingerprint:
                raise ValueError("Fitting preview is stale; create a new preview from the current garment.")
            answer = QMessageBox.question(
                self, "Approve Clothing Fit", "Apply this fitting adjustment as one undoable rest-geometry edit?",
                QMessageBox.StandardButton.Apply | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if answer != QMessageBox.StandardButton.Apply:
                return
            positions = [preview.proposed_vertices[index] for index in preview.affected_vertices]
            self.engine.execute("apply_clothing_fit_geometry", {
                "object_id": preview.garment_id, "vertex_indices": list(preview.affected_vertices),
                "positions": positions, "expected_fingerprint": preview.fingerprint,
                "reference_body_id": preview.reference_body_id,
            })
            self.cancel_clothing_geometry_preview()
            self.mark_dirty()
            self.refresh_scene()
            self.statusBar().showMessage("Clothing fit geometry applied. Undo restores the previous vertices.", 5000)
        except (ValueError, KeyError, TypeError, ArithmeticError) as exc:
            self.cancel_clothing_geometry_preview()
            self.report_error(f"Fitting change was rejected without modifying the garment: {exc}")

    def analyze_clothing_fit(self, batch=False):
        body_id = self.clothing_fit_body.currentData()
        garment_id = self.clothing_fit_garment.currentData()
        if not body_id or not garment_id or body_id == garment_id:
            self.report_error("Choose two different mesh objects for fit analysis.")
            return
        try:
            clip_id, frames = None, None
            shape_configs = animation_configs = None
            if batch:
                shape_configs = [self.clothing_fit_shapes.item(index).data(Qt.ItemDataRole.UserRole)
                                 for index in range(self.clothing_fit_shapes.count())
                                 if self.clothing_fit_shapes.item(index).checkState() == Qt.CheckState.Checked]
                if not shape_configs:
                    self.report_error("Check at least one shape sample before batch fit testing.")
                    return
                interval = self.clothing_fit_sample_interval.value()
                animation_configs = []
                if self.clothing_fit_include_neutral.isChecked():
                    animation_configs.append({"clip_id": None, "frames": [0.0]})
                selected_clips = [self.clothing_fit_clips.item(index).data(Qt.ItemDataRole.UserRole)
                                  for index in range(self.clothing_fit_clips.count())
                                  if self.clothing_fit_clips.item(index).checkState() == Qt.CheckState.Checked]
                for selected_clip in selected_clips:
                    clip = self.scene.animation_clips[selected_clip]
                    sampled = []
                    frame = float(clip.frame_start)
                    while frame < clip.frame_end:
                        sampled.append(frame)
                        frame += interval
                    sampled.append(float(clip.frame_end))
                    if len(sampled) > 256:
                        self.report_error("A clip would create more than 256 frame samples; increase the interval.")
                        return
                    animation_configs.append({"clip_id": selected_clip, "frames": sampled})
                if not animation_configs:
                    self.report_error("Check one or more clips or include the neutral pose.")
                    return
            scene_data = self.scene.to_dict()
            worker = _ClothingFitWorker(
                scene_data, body_id, garment_id, self.clothing_fit_threshold.value(),
                self._clothing_fit_completed, self._clothing_fit_progress,
                clip_id=clip_id, frames=frames, shape_configs=shape_configs,
                animation_configs=animation_configs,
            )
            worker.scene_fingerprint = self._scene_export_fingerprint(scene_data)
        except (ValueError, TypeError, KeyError, ArithmeticError) as exc:
            self.clothing_fit_report.setText(f"Fit analysis was not started: {exc}")
            return
        self._clothing_fit_report_data = None
        self._clothing_fit_batch_report_data = None
        self._clothing_fit_worker = worker
        message = "Sampling shape and animation configurations…" if batch else \
            "Analyzing current body and garment geometry…"
        dialog = QProgressDialog(message, "Cancel", 0, 0, self)
        dialog.setWindowTitle("Clothing Fit Diagnostics")
        dialog.setWindowModality(Qt.WindowModality.NonModal)
        dialog.setMinimumDuration(0)
        dialog.setAutoClose(False)
        dialog.setAutoReset(False)
        dialog.canceled.connect(worker.cancel_event.set)
        dialog.show()
        self._clothing_fit_progress_dialog = dialog
        self.clothing_fit_analyze_button.setEnabled(False)
        self.clothing_fit_batch_button.setEnabled(False)
        self.clothing_fit_cancel_button.setEnabled(True)
        self.clothing_fit_select_button.setEnabled(False)
        self.clothing_fit_report.setText("Analyzing sampled garment vertices; project geometry is unchanged…")
        self._export_pool.start(worker)

    @Slot(object, int, int, str)
    def _clothing_fit_progress(self, worker, done, total, phase):
        if worker is not self._clothing_fit_worker or self._clothing_fit_progress_dialog is None:
            return
        dialog = self._clothing_fit_progress_dialog
        if total > 0:
            dialog.setRange(0, 1000)
            dialog.setValue(min(1000, int(done * 1000 / total)))
            dialog.setLabelText(f"{phase} ({min(100, int(done * 100 / total))}%)")
        else:
            dialog.setRange(0, 0)
            dialog.setLabelText(phase)

    @Slot(object, object, object, bool)
    def _clothing_fit_completed(self, worker, report, error, cancelled):
        if worker is not self._clothing_fit_worker:
            return
        self._clothing_fit_worker = None
        dialog = self._clothing_fit_progress_dialog
        self._clothing_fit_progress_dialog = None
        if dialog is not None:
            dialog.close()
        self.clothing_fit_analyze_button.setEnabled(True)
        self.clothing_fit_batch_button.setEnabled(True)
        self.clothing_fit_cancel_button.setEnabled(False)
        if cancelled:
            self.clothing_fit_report.setText("Fit analysis cancelled; the scene was not changed.")
            return
        if error:
            self.clothing_fit_report.setText(f"Fit analysis failed safely: {error}")
            return
        try:
            current = self._scene_export_fingerprint(self.scene.to_dict())
        except (ValueError, TypeError, KeyError):
            current = None
        if current != worker.scene_fingerprint:
            self.clothing_fit_report.setText("Fit report discarded because the project changed during analysis.")
            return
        if isinstance(report, ClothingFitBatchReport):
            self._clothing_fit_report_data = None
            self._clothing_fit_batch_report_data = report
            self._fit_report_generation = None
            summary = report.summary()
            self.clothing_fit_report.setText(
                f"Sampled {summary['sample_count']} discrete shape/pose configurations; worst was "
                f"{summary['worst_shape']} / {summary['worst_animation_id'] or 'neutral'} at frame "
                f"{summary['worst_frame']:.3g}, with minimum surface distance "
                f"{summary['minimum_clearance']:.6g} m. Across sampled frames: "
                f"{summary['total_crossing_face_samples']} crossing-face samples, "
                f"{summary['total_below_threshold_samples']} below-threshold vertex samples, and "
                f"{summary['total_provisional_inside_samples']} provisional inside samples. "
                "Only selected discrete shapes and frames were tested; continuous motion and unsupported surface morphs were not tested."
            )
            worst = report.worst_report
            self.clothing_fit_select_button.setEnabled(bool(
                worst.inside_candidate_vertices or worst.insufficient_clearance_vertices
                or worst.intersecting_garment_vertices
            ))
            self.clothing_fit_select_faces_button.setEnabled(bool(
                worst.crossing_garment_faces or worst.coplanar_contact_garment_faces
            ))
            return
        self._clothing_fit_batch_report_data = None
        self._clothing_fit_report_data = report
        self._fit_report_generation = self._scene_generation
        summary = report.summary()
        qualification = report.body_qualification
        if qualification is not None and qualification.status == "suitable":
            status = (f"{summary['inside_by_parity_candidates']:,} ray-parity inside candidates on a closed-edge body; "
                      f"{summary['insufficient_clearance_vertices']:,} additional vertices below threshold; "
                      f"{summary['clear_vertices']:,} meet threshold.")
        else:
            reason = "; ".join(qualification.reasons[:3]) if qualification else "qualification unavailable"
            status = (f"Body is not qualified as a reliable solid ({reason}); inside/outside is unknown. "
                      f"{summary['insufficient_clearance_vertices']:,} vertices are below threshold; "
                      f"{summary['clear_vertices']:,} meet sampled distance threshold.")
        qualification_status = (
            f"Solid qualification: {qualification.status}; {len(qualification.reasons)} reason(s). "
            if qualification is not None else "Inside/outside is unqualified. "
        )
        self.clothing_fit_report.setText(
            f"{report.sampled_vertices:,} garment vertices sampled. {status} "
            f"Unsigned surface distance min/mean/max: {report.minimum_distance:.6g} / "
            f"{report.mean_distance:.6g} / {report.maximum_distance:.6g} m. "
            f"Triangle-triangle crossings: {len(report.crossing_garment_faces):,} confirmed faces; "
            f"{len(report.coplanar_contact_garment_faces):,} coplanar contact/overlap faces. "
            f"{qualification_status}Only the current evaluated pose is sampled."
        )
        self.clothing_fit_select_button.setEnabled(bool(
            report.inside_candidate_vertices or report.insufficient_clearance_vertices
            or report.intersecting_garment_vertices
        ))
        self.clothing_fit_select_faces_button.setEnabled(bool(
            report.crossing_garment_faces or report.coplanar_contact_garment_faces
        ))
        for canvas in self._canvases.values():
            canvas.update()

    def cancel_clothing_fit(self):
        worker = self._clothing_fit_worker
        if worker is not None:
            worker.cancel_event.set()
            self._clothing_fit_worker = None
        dialog = self._clothing_fit_progress_dialog
        self._clothing_fit_progress_dialog = None
        if dialog is not None:
            dialog.close()
        if hasattr(self, "clothing_fit_analyze_button"):
            self.clothing_fit_analyze_button.setEnabled(True)
            self.clothing_fit_batch_button.setEnabled(True)
            self.clothing_fit_cancel_button.setEnabled(False)
            self.clothing_fit_report.setText("Fit analysis cancelled; the scene was not changed.")

    def select_clothing_fit_vertices(self):
        report = (self._clothing_fit_report_data
                  or (self._clothing_fit_batch_report_data.worst_report
                      if self._clothing_fit_batch_report_data else None))
        if report is None:
            return
        indices = sorted(set(report.inside_candidate_vertices) | set(report.insufficient_clearance_vertices)
                         | set(report.intersecting_garment_vertices))
        if not indices:
            return
        garment_id = report.garment_id
        self.scene.set_component_selection(garment_id, "vertex", indices)
        self.refresh_scene()

    def select_clothing_fit_faces(self):
        report = (self._clothing_fit_report_data
                  or (self._clothing_fit_batch_report_data.worst_report
                      if self._clothing_fit_batch_report_data else None))
        if report is None:
            return
        indices = sorted(set(report.crossing_garment_faces)
                         | set(report.coplanar_contact_garment_faces))
        if not indices:
            return
        self.scene.set_component_selection(report.garment_id, "face", indices)
        self.refresh_scene()

    def _refresh_rig_transform_provenance(self, *_args):
        if not hasattr(self, "rig_transform_provenance"):
            return
        active_rig = self.scene.skeletons.get(self.rig_skeleton_combo.currentData())
        if active_rig is None:
            self.rig_transform_provenance.setText("No active skeleton transform data.")
            return
        provenance = transform_provenance_summary(active_rig)
        avastar_records = provenance["source_rig_properties_detected"]
        preserved_records = provenance["source_rig_properties_preserved"]
        unsupported_records = provenance["source_rig_properties_unsupported"]
        unsupported_details = [
            f"{bone.name}: {name} ({reason})"
            for bone in active_rig.bones
            for name, reason in (bone.source_rig_property_issues or {}).items()
        ][:4]
        avastar_status = (
            f"Blender matrix properties (Avastar-compatible): {avastar_records} detected, "
            f"{preserved_records} raw values preserved, {preserved_records} property meanings recognized, "
            f"{unsupported_records} unsupported/ambiguous. rest_mat and bind_mat identify original rest/bind "
            "matrices; the values are not applied to preview, and rigged DAE export is blocked."
            if avastar_records else
            "Blender matrix properties (Avastar-compatible): 0 detected, 0 raw values preserved, 0 meanings interpreted, "
            "0 unsupported records. Custom joint offsets are unknown unless explicit source data is available."
        )
        if unsupported_details:
            avastar_status += " Details: " + "; ".join(unsupported_details)
        self.rig_transform_provenance.setText(
            f"Imported rest transforms: {provenance['source_rest']}/{provenance['bones']}. "
            f"Source bind matrices: {provenance['source_bind']}; source inverse binds: "
            f"{provenance['source_inverse_bind']}; explicit joint offsets: "
            f"{provenance['source_joint_offsets']}. Missing bind/offset values remain unknown; "
            "Nexus does not infer Avastar bind poses from rest transforms. " + avastar_status
        )

    def _refresh_unresolved_skin_controls(self, *_args):
        if not hasattr(self, "unresolved_mesh_combo"):
            return
        self._refresh_unresolved_binding_review()
        previous = self.unresolved_mesh_combo.currentData()
        blocker = QSignalBlocker(self.unresolved_mesh_combo)
        self.unresolved_mesh_combo.clear()
        candidates = [obj for obj in self.scene.objects.values()
                      if obj.unresolved_skin is not None and obj.skin_binding is None]
        active = self.scene.objects.get(self.scene.active_object_id)
        self.unresolved_return_button.setEnabled(
            bool(active and active.unresolved_skin is not None and active.skin_binding is not None)
        )
        for obj in candidates:
            unresolved = obj.unresolved_skin
            self.unresolved_mesh_combo.addItem(
                f"{obj.name} ({len(unresolved.indexed_weights):,} vertices)", obj.id
            )
        preferred = self.scene.active_object_id if any(obj.id == self.scene.active_object_id for obj in candidates) else previous
        index = self.unresolved_mesh_combo.findData(preferred)
        self.unresolved_mesh_combo.setCurrentIndex(index if index >= 0 else (0 if candidates else -1))
        del blocker
        self._refresh_unresolved_skin_map()

    def _refresh_unresolved_binding_review(self):
        table = getattr(self, "unresolved_review_table", None)
        if table is None:
            return
        blocker = QSignalBlocker(table)
        table.clearContents()
        table.setRowCount(0)
        skeleton_id = self.rig_skeleton_combo.currentData()
        rows = []
        if skeleton_id in self.scene.skeletons:
            for obj in self.scene.objects.values():
                if obj.unresolved_skin is None:
                    continue
                try:
                    diagnostics = self.scene.unresolved_skin_diagnostics(obj.id, skeleton_id)
                except (KeyError, ValueError, TypeError):
                    continue
                for index, candidate in enumerate(diagnostics["candidates"]):
                    status = candidate["review_status"]
                    if obj.skin_binding is not None and status == "approved":
                        status = "creator approved"
                    elif status in {"plausible_unconfirmed", "unresolved"}:
                        status = "UNRESOLVED"
                    exact = candidate["exact_bone_name_matches"]
                    total = len(obj.unresolved_skin.group_maps[index])
                    if obj.unresolved_skin.source_linkage == "controller_instance":
                        evidence = (f"controller directly links its indexed weights to this DAE geometry; "
                                    f"{exact}/{total} palette names match; binding still requires creator review")
                    else:
                        evidence = (f"map owner missing; {exact}/{total} bone names match; "
                                    f"{obj.unresolved_skin.source_linkage.replace('_', ' ')} links armature only")
                    rows.append((obj, index, candidate, status, evidence))
        table.setRowCount(len(rows))
        for row, (obj, map_index, candidate, status, evidence) in enumerate(rows):
            values = (
                f"{obj.name} ({len(obj.mesh.vertices):,} vertices)",
                f"Candidate {map_index + 1} · {candidate['source_weight_map_id']}",
                status,
                evidence,
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                item.setData(Qt.ItemDataRole.UserRole, obj.id)
                item.setData(Qt.ItemDataRole.UserRole + 1, map_index)
                item.setToolTip(evidence if column == 3 else value)
                table.setItem(row, column, item)
        table.resizeColumnsToContents()
        del blocker

    def _select_unresolved_review_pair(self, row, _column, _previous_row, _previous_column):
        table = getattr(self, "unresolved_review_table", None)
        if table is None or row < 0 or table.item(row, 0) is None:
            return
        item = table.item(row, 0)
        object_id = item.data(Qt.ItemDataRole.UserRole)
        map_index = item.data(Qt.ItemDataRole.UserRole + 1)
        mesh_index = self.unresolved_mesh_combo.findData(object_id)
        if mesh_index < 0:
            return
        self.unresolved_mesh_combo.setCurrentIndex(mesh_index)
        candidate_index = self.unresolved_map_combo.findData(map_index)
        if candidate_index >= 0:
            self.unresolved_map_combo.setCurrentIndex(candidate_index)

    def _selected_unresolved_review_rows(self):
        table = getattr(self, "unresolved_review_table", None)
        if table is None:
            return []
        return sorted({index.row() for index in table.selectionModel().selectedRows()})

    def _cancel_batch_preview_on_selection_change(self):
        if getattr(self, "_unresolved_batch_preview", None) is not None:
            self.cancel_selected_unresolved_preview()

    def preview_selected_unresolved_pairs(self):
        """Preview selected mesh/map bindings using detached skinning data only."""
        self.cancel_selected_unresolved_preview()
        self._cancel_unresolved_skin_preview()
        try:
            selected_rows = self._selected_unresolved_review_rows()
            if not selected_rows:
                raise ValueError("Select one or more mesh/map rows in the review list first.")
            if len(selected_rows) > 32:
                raise ValueError("Select no more than 32 pairs per preview.")
            rows = []
            for row in selected_rows:
                item = self.unresolved_review_table.item(row, 0)
                rows.append((item.data(Qt.ItemDataRole.UserRole),
                             item.data(Qt.ItemDataRole.UserRole + 1)))
            skeleton_id = self.rig_skeleton_combo.currentData()
            rig = self.scene.skeletons.get(skeleton_id)
            if rig is None:
                raise ValueError("Select the source skeleton for the candidate maps.")
            if len({map_index for _, map_index in rows}) != 1:
                raise ValueError("For a shared assignment, select rows for the same candidate-map number.")
            map_index = rows[0][1]
            group_maps = []
            for object_id, selected_map in rows:
                obj = self.scene.objects.get(object_id)
                if (obj is None or obj.skin_binding is not None or obj.unresolved_skin is None
                        or selected_map != map_index or map_index >= len(obj.unresolved_skin.group_maps)):
                    raise ValueError("A selected mesh/map pair is no longer unresolved.")
                group_maps.append(obj.unresolved_skin.group_maps[map_index])
            if any(names != group_maps[0] for names in group_maps[1:]):
                raise ValueError("Selected meshes do not share the same ordered source map; preview them separately.")
            total_vertices = sum(len(self.scene.objects[object_id].mesh.vertices) for object_id, _ in rows)
            if total_vertices > 250_000:
                raise ValueError("Selected pairs exceed the 250,000-vertex preview safety limit.")

            # Reuse the creator-visible per-group mapping for the current row.
            current_object_id = self.unresolved_mesh_combo.currentData()
            if current_object_id in {object_id for object_id, _ in rows} and self.unresolved_map_combo.currentData() == map_index:
                object_id, current_skeleton_id, current_map, bone_ids = self._unresolved_skin_choices()
                if current_skeleton_id != skeleton_id or current_map != map_index:
                    raise ValueError("The selected group mapping no longer matches the review row.")
            else:
                bone_ids = []
                bone_by_name = {bone.name.casefold(): bone.id for bone in rig.bones}
                for source_name in group_maps[0]:
                    bone_id = bone_by_name.get(source_name.casefold())
                    if bone_id is None:
                        raise ValueError("Shared preview requires a complete explicit group-to-bone mapping.")
                    bone_ids.append(bone_id)
            if len(bone_ids) != len(group_maps[0]) or any(bone_id is None for bone_id in bone_ids):
                raise ValueError("Map every weighted source group to a target bone before preview.")

            assignments, summaries = [], []
            for object_id, _ in rows:
                obj = self.scene.objects[object_id]
                binding, report = self.scene.unresolved_skin_candidate(
                    object_id, skeleton_id, map_index, list(bone_ids)
                )
                preview_rig = copy.deepcopy(rig)
                pose_bone_id = self.rig_bone_combo.currentData()
                pose_bone = next((bone for bone in preview_rig.bones if bone.id == pose_bone_id), None)
                if pose_bone is not None:
                    unit_factor = self._unit_to_meters(self.display_unit)
                    pose_bone.pose_translation = tuple(
                        field.value() * unit_factor for field in self.rig_pose_translation
                    )
                    pose_bone.pose_rotation_degrees = tuple(
                        field.value() for field in self.rig_pose_rotation
                    )
                preview_vertices = deformed_vertices(preview_rig, binding)
                deltas = [math.dist(before, after)
                          for before, after in zip(obj.mesh.vertices, preview_vertices)]
                changed = sum(value > 1e-9 for value in deltas)
                maximum = max(deltas, default=0.0)
                mean = sum(deltas) / len(deltas) if deltas else 0.0
                rms = math.sqrt(sum(value * value for value in deltas) / len(deltas)) if deltas else 0.0
                assignments.append({
                    "object_id": object_id, "group_map_index": map_index,
                    "bone_ids": list(bone_ids), "expected_fingerprint": report["fingerprint"],
                })
                summaries.append(
                    f"{obj.name} ← candidate {map_index + 1}: {changed:,}/{len(deltas):,} vertices moved; "
                    f"max {maximum:.6g} m, mean {mean:.6g} m, RMS {rms:.6g} m; "
                    f"{report['mapped_groups']}/{report['source_groups']} groups mapped"
                )
            self._unresolved_batch_preview = {
                "scene": self.scene, "generation": self.engine.generation,
                "skeleton_id": skeleton_id, "assignments": assignments,
                "summary": summaries,
            }
            self.unresolved_batch_approve_button.setEnabled(True)
            self.unresolved_batch_cancel_button.setEnabled(True)
            message = ("DETACHED PROVISIONAL DEFORMATION PREVIEW — the active scene, raw source weights, and bindings "
                       "were not changed. A plausible deformation does not establish original map ownership.\n\n"
                       + "\n".join(summaries))
            self.unresolved_skin_status.setText(message)
            QMessageBox.information(self, "Detached Binding Preview", message)
        except (KeyError, ValueError, TypeError) as exc:
            self.report_error(f"Could not preview selected mesh/map pairs: {exc}")

    def cancel_selected_unresolved_preview(self):
        self._unresolved_batch_preview = None
        if hasattr(self, "unresolved_batch_approve_button"):
            self.unresolved_batch_approve_button.setEnabled(False)
            self.unresolved_batch_cancel_button.setEnabled(False)

    def approve_selected_unresolved_pairs(self):
        preview = self._unresolved_batch_preview
        if preview is None:
            self.report_error("Preview the selected mesh/map pairs before approval.")
            return
        if preview["scene"] is not self.scene or preview["generation"] != self.engine.generation:
            self.cancel_selected_unresolved_preview()
            self.report_error("The scene changed after preview; review and preview the assignments again.")
            return
        names = [self.scene.objects[item["object_id"]].name for item in preview["assignments"]
                 if item["object_id"] in self.scene.objects]
        if len(names) != len(preview["assignments"]):
            self.cancel_selected_unresolved_preview()
            self.report_error("A selected mesh disappeared after preview; review the candidate list again.")
            return
        confirmation = QMessageBox.question(
            self, "Approve Creator-Selected Skin Maps",
            "Approve this exact candidate map for the selected meshes?\n\n"
            + "\n".join(f"• {name}" for name in names)
            + "\n\nThis records a creator-confirmed assignment. It does not claim the mapping is the original Ruth2 ownership. "
              "Each mesh will receive the same explicitly selected ordered map and bone assignment. The operation is undoable.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if confirmation != QMessageBox.StandardButton.Yes:
            self.cancel_selected_unresolved_preview()
            return
        result = self._run("resolve_imported_skin_batch", {
            "skeleton_id": preview["skeleton_id"],
            "assignments": preview["assignments"],
            "object_ids": [item["object_id"] for item in preview["assignments"]],
            "confirmed": True,
        })
        self.cancel_selected_unresolved_preview()
        if result:
            self.unresolved_skin_status.setText(
                f"Creator approved {len(names)} mesh/map assignment(s). Source ownership is still not authoritatively proven. "
                "Use Undo to revert the complete batch."
            )
            self._refresh_unresolved_skin_controls()

    def _refresh_unresolved_skin_map(self, *_args):
        if not hasattr(self, "unresolved_group_table"):
            return
        object_id = self.unresolved_mesh_combo.currentData()
        obj = self.scene.objects.get(object_id)
        unresolved = obj.unresolved_skin if obj and obj.skin_binding is None else None
        self._cancel_unresolved_skin_preview()
        previous_map_index = self.unresolved_map_combo.currentData()
        map_blocker = QSignalBlocker(self.unresolved_map_combo)
        self.unresolved_map_combo.clear()
        self.unresolved_group_table.clearContents()
        self.unresolved_group_table.setRowCount(0)
        if unresolved is None:
            self.unresolved_map_combo.setEnabled(False)
            self.unresolved_group_table.setEnabled(False)
            self.unresolved_preview_button.setEnabled(False)
            self.unresolved_bind_button.setEnabled(False)
            self.unresolved_reject_button.setEnabled(False)
            active = self.scene.objects.get(self.scene.active_object_id)
            if active and active.skin_binding is not None and active.unresolved_skin is not None:
                decisions = active.unresolved_skin.review_decisions
                latest = next((entry for entry in reversed(decisions)
                               if entry["decision"] in {"approved", "returned_to_unresolved"}), None)
                self.unresolved_skin_status.setText(
                    f"{active.name}: user-approved binding is retained with raw imported group maps. "
                    "Use Return to Unresolved to remove the operational binding without discarding its source weights."
                    if latest and latest["decision"] == "approved" else
                    "No unresolved weighted meshes are waiting for a group-map decision."
                )
            else:
                blocked_controllers = [item for item in self.scene.objects.values()
                                       if item.collada_skin_controller is not None
                                       and item.collada_skin_controller.review_status == "blocked"]
                if blocked_controllers:
                    details = []
                    for item in blocked_controllers[:4]:
                        reasons = "; ".join(item.collada_skin_controller.review_blockers[:3])
                        details.append(f"{item.name}: {reasons or 'controller binding requires review'}")
                    self.unresolved_skin_status.setText(
                        "COLLADA controller weights are preserved but not available for binding review because "
                        "their hierarchy or bind-space relationship is incomplete. " + " | ".join(details)
                    )
                else:
                    self.unresolved_skin_status.setText("No unresolved weighted meshes are waiting for a group-map decision.")
            self._refresh_collada_bind_override_controls()
            del map_blocker
            return
        rig = self.scene.skeletons.get(self.rig_skeleton_combo.currentData())
        diagnostics = self.scene.unresolved_skin_diagnostics(obj.id, rig.id) if rig else None
        for map_index, group_map in enumerate(unresolved.group_maps):
            candidate = diagnostics["candidates"][map_index] if diagnostics else None
            marker = "unconfirmed" if candidate is None else candidate["confidence_classification"].replace("_", " ")
            self.unresolved_map_combo.addItem(
                f"Candidate {map_index + 1} ({len(group_map)} groups; {marker})", map_index
            )
        self.unresolved_map_combo.setEnabled(True)
        self.unresolved_group_table.setEnabled(True)
        selected_map_index = self.unresolved_map_combo.findData(previous_map_index)
        self.unresolved_map_combo.setCurrentIndex(selected_map_index if selected_map_index >= 0 else 0)
        del map_blocker
        map_index = self.unresolved_map_combo.currentData()
        names = unresolved.group_maps[map_index] if type(map_index) is int else []
        selected_candidate = diagnostics["candidates"][map_index] if diagnostics and type(map_index) is int else None
        candidate_valid = bool(selected_candidate and selected_candidate["preview_valid"])
        self.unresolved_preview_button.setEnabled(candidate_valid)
        self.unresolved_bind_button.setEnabled(candidate_valid)
        self.unresolved_reject_button.setEnabled(rig is not None)
        used_indices = {index for row in unresolved.indexed_weights for index in row}
        target_ids = {bone.name.casefold(): bone.id for bone in rig.bones} if rig else {}
        matched = sum(name.casefold() in target_ids for name in names)
        self.unresolved_group_table.setRowCount(len(names))
        for row, source_name in enumerate(names):
            self.unresolved_group_table.setItem(row, 0, QTableWidgetItem(str(row)))
            self.unresolved_group_table.setItem(row, 1, QTableWidgetItem(source_name))
            chooser = QComboBox()
            chooser.addItem("(unmapped)", None)
            if rig:
                for bone in rig.bones:
                    chooser.addItem(bone.name, bone.id)
                exact = target_ids.get(source_name.casefold())
                if exact:
                    chooser.setCurrentIndex(chooser.findData(exact))
            self.unresolved_group_table.setCellWidget(row, 2, chooser)
            if row not in used_indices:
                self.unresolved_group_table.item(row, 1).setToolTip("This source group has no stored vertex weights on this mesh.")
        self.unresolved_group_table.resizeColumnsToContents()
        weighted_vertices = sum(bool(row) for row in unresolved.indexed_weights)
        candidate = selected_candidate
        duplicate_warning = (" This candidate duplicates another detached map." if candidate
                             and candidate["duplicate_of_candidate"] is not None else "")
        latest = next((entry for entry in reversed(unresolved.review_decisions)
                       if candidate and entry["candidate_id"] == candidate["candidate_id"]), None)
        decision_text = f" Latest review: {latest['decision'].replace('_', ' ')}." if latest else ""
        evidence_text = " ".join(candidate["contradictions"][:2]) if candidate else ""
        if unresolved.source_linkage == "controller_instance":
            link_text = (" COLLADA source evidence directly associates this controller's indexed weights with "
                         "its own source geometry; no Blender mesh or detached Blender map is inferred.")
        elif unresolved.source_linkage != "missing":
            link_text = (f" Source {unresolved.source_linkage.replace('_', ' ')} links the mesh to armature "
                         f"{unresolved.source_armature_name!r}; this is not weight-map ownership evidence.")
        else:
            link_text = " No source mesh-to-armature link was retained."
        source_ids = (f" Source records: object {unresolved.source_object_record_id or 'unknown'}, "
                      f"mesh {unresolved.source_mesh_record_id or 'unknown'}, "
                      f"skeleton {unresolved.source_armature_record_id or 'unknown'}. ")
        repeated_set_count = (diagnostics or {}).get("same_detached_candidate_set_mesh_count", 0)
        repeated_set_text = (
            f" The same detached candidate-record set is present on {repeated_set_count} unresolved meshes; "
            "repetition does not establish map ownership."
            if repeated_set_count > 1 else ""
        )
        if unresolved.source_linkage == "controller_instance":
            ownership_text = (" Controller-to-geometry linkage is source-confirmed; no operational binding is "
                              "active until you review the joint mapping and explicitly approve it.")
        else:
            ownership_text = (" Ownership evidence: MISSING. Name matches and plausible deformation do not prove "
                              "which detached map originally belonged to this mesh.")
        controller_comparison_text = ""
        if unresolved.source_linkage != "controller_instance" and type(map_index) is int:
            for controller_obj in self.scene.objects.values():
                if controller_obj.collada_skin_controller is None:
                    continue
                try:
                    comparison = compare_collada_controller_to_unresolved_maps(
                        self.scene, controller_obj.id, obj.id)
                except (ValueError, TypeError, KeyError):
                    continue
                matching = next((item for item in comparison["candidate_maps"]
                                 if item["candidate_index"] == map_index), None)
                if matching is not None:
                    controller_comparison_text = (
                        f" Read-only comparison with DAE controller {controller_obj.name!r}: "
                        f"geometry order verified at max component residual "
                        f"{comparison['maximum_geometry_component_residual_m']:.6g} m; "
                        f"{matching['mismatching_vertices']:,}/{matching['rows_compared']:,} weight rows differ "
                        f"(max joint-weight difference "
                        f"{matching['maximum_absolute_joint_weight_difference']:.6g}). "
                        "This establishes a data comparison only, not original map ownership or approval."
                    )
                    break
        self.unresolved_skin_status.setText(
            f"{unresolved.reason}{link_text} Candidate {map_index + 1} ({candidate['source_weight_map_id'] if candidate else 'unknown'}) "
            f"has {matched}/{len(names)} exact bone-name matches and {len(used_indices)} weighted group indices "
            f"across {weighted_vertices:,} vertices.{ownership_text}{source_ids}{evidence_text}"
            f"{duplicate_warning}{decision_text}{repeated_set_text}{controller_comparison_text}"
        )
        self._refresh_collada_bind_override_controls()

    def _refresh_collada_bind_override_controls(self, *_args):
        if not hasattr(self, "collada_bind_override_status"):
            return
        object_id = self.unresolved_mesh_combo.currentData()
        skeleton_id = self.rig_skeleton_combo.currentData()
        bone_id = self.rig_bone_combo.currentData() if hasattr(self, "rig_bone_combo") else None
        obj = self.scene.objects.get(object_id)
        rig = self.scene.skeletons.get(skeleton_id)
        controller = obj.collada_skin_controller if obj else None
        bone = next((item for item in rig.bones if item.id == bone_id), None) if rig else None
        available = bool(controller and obj.unresolved_skin and obj.skin_binding is None and bone
                         and obj.unresolved_skin.source_linkage == "controller_instance"
                         and bone.name in controller.joint_names)
        for button_name in ("collada_save_bind_override_button", "collada_preview_bind_override_button",
                            "collada_reset_bind_override_button", "collada_approve_bind_override_button",
                            "collada_clear_bind_override_button"):
            button = getattr(self, button_name, None)
            if button is not None:
                button.setEnabled(False)
        self.collada_bind_override_matrix.setEnabled(available)
        if not available:
            self.collada_bind_override_details.clear()
            self.collada_bind_source_matrix.clear()
            for field in self.collada_bind_transform_fields:
                field.setEnabled(False)
            self.collada_apply_bind_trs_button.setEnabled(False)
            self.collada_bind_override_status.setText(
                "Select an unresolved COLLADA controller and one of its joints. Source matrices remain read-only."
            )
            return
        try:
            review = self.scene.collada_bind_override_review(obj.id, rig.id)
        except (KeyError, ValueError, TypeError) as exc:
            self.collada_bind_override_status.setText(f"Bind override review unavailable: {exc}")
            return
        record = controller.creator_bind_override
        values = (record["inverse_bind_matrices"].get(bone.name) if record else None)
        source_values = controller.inverse_bind_matrices[controller.joint_names.index(bone.name)]
        source_formatted = "\n".join(
            " ".join(f"{float(source_values[row * 4 + column]):.9g}" for column in range(4))
            for row in range(4)
        )
        if self.collada_bind_source_matrix.toPlainText() != source_formatted:
            self.collada_bind_source_matrix.setPlainText(source_formatted)
        if values is None:
            values = source_values
        formatted = "\n".join(" ".join(f"{float(values[row * 4 + column]):.9g}" for column in range(4))
                              for row in range(4))
        if self.collada_bind_override_matrix.toPlainText() != formatted:
            self.collada_bind_override_matrix.setPlainText(formatted)
        editable = not (record and record["approved"])
        self.collada_bind_override_matrix.setEnabled(editable)
        try:
            translation, rotation = decompose_rigid_affine_matrix(
                tuple(tuple(float(values[row * 4 + column]) for column in range(4)) for row in range(4))
            )
            if any(abs(value) > 1_000_000.0 for value in translation):
                raise ValueError("translation exceeds the numeric editor range; use exact matrix entry")
            for field, value in zip(self.collada_bind_transform_fields, (*translation, *rotation)):
                field.setValue(value)
                field.setEnabled(editable)
            self.collada_apply_bind_trs_button.setEnabled(editable)
            self.collada_bind_transform_info.setText(
                "Lossless rigid transform controls: COLLADA controller space, Z-up, meters; "
                "column-vector matrix displayed row-major; intrinsic XYZ Euler angles in degrees."
            )
        except ValueError as exc:
            for field in self.collada_bind_transform_fields:
                field.setEnabled(False)
            self.collada_apply_bind_trs_button.setEnabled(False)
            self.collada_bind_transform_info.setText(
                f"TRS editing unavailable ({exc}). Exact matrix entry remains available and preserves all components."
            )
        self.collada_save_bind_override_button.setEnabled(editable)
        self.collada_clear_bind_override_button.setEnabled(bool(record and not obj.skin_binding))
        self.collada_reset_bind_override_button.setEnabled(
            bool(record and not record["approved"] and bone.name in record["inverse_bind_matrices"])
        )
        self.collada_preview_bind_override_button.setEnabled(
            bool(review["override_count"] and not review["stale"] and review["effective_report"]["valid"])
        )
        self.collada_approve_bind_override_button.setEnabled(
            bool(not obj.skin_binding and review["override_count"] > 0 and not review["missing_joints"]
                 and review["effective_report"]["valid"] and not review["stale"] and not review["approved"])
        )
        source = review["source_report"]
        effective = review["effective_report"]
        details = []
        for item in source["mismatched_joint_details"]:
            details.append(
                f"{item['joint']}: {item.get('status', 'unknown')}; "
                f"residual {item.get('max_residual', 'unavailable')}; "
                f"joint global t={item.get('joint_global_translation', 'unavailable')}; "
                f"source inverse-bind t={item.get('inverse_bind_translation', 'unavailable')}; "
                f"product t={item.get('bind_product_translation', 'unavailable')}"
            )
        if source["valid"] and source.get("active_visual_scene_residual_max", 0.0) > source["tolerance"]:
            details.append(
                "Controller inverse-bind matrices define the bind context. The active visual-scene pose differs "
                f"(max residual {source['active_visual_scene_residual_max']:.6g}); this is informational and "
                "does not require a creator-authored correction."
            )
        self.collada_bind_override_details.setPlainText("\n".join(details))
        if review["stale"]:
            message = "STALE creator data: clear these overrides and review the changed source/geometry/skeleton again."
        else:
            message = (
                f"Source bind: {source['checked_joint_count']-source['mismatched_joint_count']}/"
                f"{source['joint_count']} pass. Creator-authored overrides: {review['override_count']}/"
                f"{review['joint_count']} total joints; {review['required_override_count']} source failures; "
                f"{len(review['missing_joints'])} required overrides still missing; effective neutral residual "
                f"{effective['matrix_residual_max']:.6g} (limit {effective['tolerance']:.6g}). "
                f"State: {'approved, creator-authored' if review['approved'] else 'unapproved; export blocked'}. "
                "Enter each reviewed 4x4 inverse-bind matrix explicitly; no correction is generated from residuals."
            )
        self.collada_bind_override_status.setText(message)

    def apply_collada_bind_trs_to_matrix(self):
        try:
            values = [field.value() for field in self.collada_bind_transform_fields]
            matrix = compose_rigid_affine_matrix(values[:3], values[3:])
            self.collada_bind_override_matrix.setPlainText(
                "\n".join(" ".join(f"{matrix[row][column]:.12g}" for column in range(4))
                         for row in range(4))
            )
            self.collada_bind_transform_info.setText(
                "TRS composed into the creator matrix editor only. Source data is unchanged; press Save Joint Override to store the draft."
            )
        except (KeyError, ValueError, TypeError) as exc:
            self.report_error(f"Could not compose bind transform: {exc}")

    def save_collada_bind_override(self):
        try:
            object_id = self.unresolved_mesh_combo.currentData()
            skeleton_id = self.rig_skeleton_combo.currentData()
            bone_id = self.rig_bone_combo.currentData()
            obj, rig = self.scene.objects[object_id], self.scene.skeletons[skeleton_id]
            bone = next(item for item in rig.bones if item.id == bone_id)
            review = self.scene.collada_bind_override_review(object_id, skeleton_id)
            tokens = self.collada_bind_override_matrix.toPlainText().replace(",", " ").split()
            values = [float(token) for token in tokens]
            if len(values) != 16:
                raise ValueError("Enter exactly 16 finite matrix values in row-major order.")
            self._run("set_collada_bind_override", {
                "object_id": object_id, "skeleton_id": skeleton_id, "joint_name": bone.name,
                "matrix_values": values, "expected_fingerprint": review["context_fingerprint"],
            })
            self._refresh_collada_bind_override_controls()
        except (KeyError, ValueError, TypeError, StopIteration) as exc:
            self.report_error(f"Could not save creator bind override: {exc}")

    def preview_collada_bind_override(self):
        self._cancel_unresolved_skin_preview()
        try:
            object_id = self.unresolved_mesh_combo.currentData()
            bone_id = self.rig_bone_combo.currentData()
            review = self.scene.collada_bind_override_review(
                object_id, self.rig_skeleton_combo.currentData()
            )
            result = self.scene.collada_controller_diagnostic_preview(
                object_id, bone_id, use_creator_bind_overrides=True,
                pose_rotation_degrees=(0.0, 0.0, 15.0),
            )
            obj = self.scene.objects[object_id]
            original, preview = list(obj.mesh.vertices), list(result["vertices"])
            self._unresolved_skin_preview_state = (
                self.scene, object_id, original, preview,
                f"creator-bind:{review['override_fingerprint']}",
            )
            self._unresolved_skin_preview_fingerprint = review["override_fingerprint"]
            obj.mesh.vertices = preview
            for canvas in self._canvases.values():
                canvas.update()
            self.collada_bind_override_status.setText(
                f"DETACHED creator-authored preview; no binding or source data changed. "
                f"{result['moved_vertices']:,}/{result['vertex_count']:,} vertices moved; "
                f"max/mean/RMS {result['max_displacement']:.6g} / "
                f"{result['mean_displacement']:.6g} / {result['rms_displacement']:.6g} m."
            )
        except (KeyError, ValueError, TypeError) as exc:
            self.report_error(f"Could not preview creator bind overrides: {exc}")

    def approve_collada_bind_override(self):
        state = self._unresolved_skin_preview_state
        if (state is None or state[0] is not self.scene or not state[4].startswith("creator-bind:")
                or state[4].removeprefix("creator-bind:") != self._unresolved_skin_preview_fingerprint):
            self.report_error("Preview the complete creator-authored bind override before approval.")
            return
        object_id = self.unresolved_mesh_combo.currentData()
        skeleton_id = self.rig_skeleton_combo.currentData()
        preview_fingerprint = self._unresolved_skin_preview_fingerprint
        # The viewport preview temporarily replaces displayed vertices. Restore
        # the immutable rest geometry before recomputing the stale-data hash.
        self._cancel_unresolved_skin_preview()
        try:
            review = self.scene.collada_bind_override_review(object_id, skeleton_id)
            if review["override_fingerprint"] != preview_fingerprint:
                raise ValueError("Bind matrices changed after preview; preview again.")
            if not review["effective_report"]["valid"] or review["missing_joints"]:
                raise ValueError("Every source-failing joint needs a valid creator-authored override before approval.")
        except (KeyError, ValueError, TypeError) as exc:
            self._cancel_unresolved_skin_preview()
            self.report_error(f"Cannot approve bind override: {exc}")
            return
        name = self.scene.objects[object_id].name
        if QMessageBox.question(
                self, "Approve Creator Bind Overrides",
                f"Bind {name!r} using {review['override_count']} creator-authored inverse-bind matrices?\n\n"
                "These matrices are not recovered source data and do not establish Viewer compatibility. "
                "The original controller matrices and attached DAE remain unchanged. This operation is undoable.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
            self._cancel_unresolved_skin_preview()
            return
        result = self._run("approve_collada_bind_override", {
            "object_id": object_id, "skeleton_id": skeleton_id,
            "expected_override_fingerprint": review["override_fingerprint"],
        })
        if result:
            self.collada_bind_override_status.setText(
                "Creator-authored bind override approved and bound. Source matrices remain separate; "
                "export uses the reviewed per-mesh override. Use Undo to revert."
            )

    def clear_collada_bind_overrides(self):
        self._cancel_unresolved_skin_preview()
        try:
            object_id = self.unresolved_mesh_combo.currentData()
            skeleton_id = self.rig_skeleton_combo.currentData()
            review = self.scene.collada_bind_override_review(object_id, skeleton_id)
            self._run("clear_collada_bind_overrides", {
                "object_id": object_id, "skeleton_id": skeleton_id,
                "expected_fingerprint": review["context_fingerprint"],
            })
            self._refresh_collada_bind_override_controls()
        except (KeyError, ValueError, TypeError) as exc:
            self.report_error(f"Could not clear creator bind overrides: {exc}")

    def reset_collada_bind_override_joint(self):
        self._cancel_unresolved_skin_preview()
        try:
            object_id = self.unresolved_mesh_combo.currentData()
            skeleton_id = self.rig_skeleton_combo.currentData()
            bone_id = self.rig_bone_combo.currentData()
            rig = self.scene.skeletons[skeleton_id]
            bone = next(item for item in rig.bones if item.id == bone_id)
            review = self.scene.collada_bind_override_review(object_id, skeleton_id)
            self._run("reset_collada_bind_override_joint", {
                "object_id": object_id, "skeleton_id": skeleton_id, "joint_name": bone.name,
                "expected_fingerprint": review["context_fingerprint"],
            })
            self._refresh_collada_bind_override_controls()
        except (KeyError, ValueError, TypeError, StopIteration) as exc:
            self.report_error(f"Could not reset selected creator bind override: {exc}")

    def _unresolved_skin_choices(self):
        object_id = self.unresolved_mesh_combo.currentData()
        obj = self.scene.objects.get(object_id)
        unresolved = obj.unresolved_skin if obj and obj.skin_binding is None else None
        map_index = self.unresolved_map_combo.currentData()
        skeleton_id = self.rig_skeleton_combo.currentData()
        if unresolved is None or type(map_index) is not int or not skeleton_id:
            raise ValueError("Select an unresolved mesh, source group map, and target skeleton.")
        group_map = unresolved.group_maps[map_index]
        bone_ids = []
        for row in range(len(group_map)):
            chooser = self.unresolved_group_table.cellWidget(row, 2)
            bone_ids.append(chooser.currentData() if chooser is not None else None)
        return object_id, skeleton_id, map_index, bone_ids

    def preview_unresolved_skin(self):
        self._cancel_unresolved_skin_preview()
        try:
            object_id, skeleton_id, map_index, bone_ids = self._unresolved_skin_choices()
            source_obj = self.scene.objects[object_id]
            if (source_obj.unresolved_skin is not None
                    and source_obj.unresolved_skin.source_linkage == "controller_instance"):
                selected_bone = self.rig_bone_combo.currentData()
                factor = self._unit_to_meters(self.display_unit)
                diagnostic = self.scene.collada_controller_diagnostic_preview(
                    object_id, selected_bone,
                    pose_rotation_degrees=tuple(field.value() for field in self.rig_pose_rotation),
                    pose_translation=tuple(field.value() * factor for field in self.rig_pose_translation),
                )
                if diagnostic["skeleton_id"] != skeleton_id:
                    raise ValueError("The active review skeleton changed; refresh the controller review.")
                original = list(source_obj.mesh.vertices)
                preview = list(diagnostic["vertices"])
                self._unresolved_skin_preview_state = (
                    self.scene, object_id, original, preview,
                    f"controller:{diagnostic['controller_id']}:{diagnostic['fingerprint']}",
                )
                self._unresolved_skin_preview_fingerprint = diagnostic["fingerprint"]
                source_obj.mesh.vertices = preview
                for canvas in self._canvases.values():
                    canvas.update()
                self.unresolved_skin_status.setText(
                    f"TEMPORARY controller preview only; no binding approved. "
                    f"{diagnostic['bone_name']} pose, {diagnostic['moved_vertices']:,}/"
                    f"{diagnostic['vertex_count']:,} vertices moved; max/mean/RMS "
                    f"{diagnostic['max_displacement']:.6g} / {diagnostic['mean_displacement']:.6g} / "
                    f"{diagnostic['rms_displacement']:.6g} m. Use Restore Preview or Undo to discard."
                )
                return
            binding, report = self.scene.unresolved_skin_candidate(object_id, skeleton_id, map_index, bone_ids)
            if not report["evidence"]["preview_valid"]:
                raise ValueError("Candidate data failed integrity checks and cannot be previewed safely.")
            rig = copy.deepcopy(self.scene.skeletons[skeleton_id])
            bone_id = self.rig_bone_combo.currentData()
            bone = next((item for item in rig.bones if item.id == bone_id), None)
            if bone is not None:
                factor = self._unit_to_meters(self.display_unit)
                bone.pose_translation = tuple(field.value() * factor for field in self.rig_pose_translation)
                bone.pose_rotation_degrees = tuple(field.value() for field in self.rig_pose_rotation)
            preview = deformed_vertices(rig, binding)
            obj = self.scene.objects[object_id]
            unresolved = obj.unresolved_skin
            if unresolved is None:
                raise ValueError("Imported skin source changed before its preview could be displayed.")
            self._unresolved_skin_preview_state = (self.scene, object_id, list(obj.mesh.vertices),
                                                   list(preview), report["candidate_id"])
            self._unresolved_skin_preview_fingerprint = report["fingerprint"]
            obj.mesh.vertices = preview
            for canvas in self._canvases.values():
                canvas.update()
            ownership_note = ("The DAE controller-to-geometry link is source-confirmed, but this preview does not "
                              "approve the operational binding. "
                              if unresolved.source_linkage == "controller_instance" else
                              "Ownership is unresolved and deformation does not establish original map ownership. ")
            self.unresolved_skin_status.setText(
                f"PROVISIONAL preview only; {ownership_note}"
                f"{report['mapped_groups']} groups mapped, "
                f"{report['unweighted_vertices']:,} unweighted vertices, "
                f"{report['normalized_rows']:,} rows will be normalized on approval. "
                f"Palette: {report['evidence']['joint_palette_size']} joints. Use Restore Preview to return to source geometry."
            )
        except (KeyError, ValueError, TypeError) as exc:
            self.report_error(f"Could not preview this skin-map candidate: {exc}")

    def preview_collada_diagnostic_pose(self):
        """Show a reversible pose preview without approving or mutating the imported rig."""
        self._cancel_unresolved_skin_preview()
        try:
            object_id, skeleton_id, _map_index, _bone_ids = self._unresolved_skin_choices()
            bone_id = self.rig_bone_combo.currentData()
            result = self.scene.collada_controller_diagnostic_preview(
                object_id, bone_id, pose_rotation_degrees=(0.0, 0.0, 15.0)
            )
            obj = self.scene.objects[object_id]
            if result["skeleton_id"] != skeleton_id:
                raise ValueError("The active review skeleton changed; refresh the controller review.")
            original = list(obj.mesh.vertices)
            preview = list(result["vertices"])
            self._unresolved_skin_preview_state = (
                self.scene, object_id, original, preview,
                f"controller:{result['controller_id']}:{result['fingerprint']}",
            )
            self._unresolved_skin_preview_fingerprint = result["fingerprint"]
            obj.mesh.vertices = preview
            for canvas in self._canvases.values():
                canvas.update()
            self.unresolved_skin_status.setText(
                f"TEMPORARY diagnostic pose only; no binding approved. {result['bone_name']} rotated 15 degrees. "
                f"{result['moved_vertices']:,}/{result['vertex_count']:,} vertices moved; "
                f"max/mean/RMS {result['max_displacement']:.6g} / "
                f"{result['mean_displacement']:.6g} / {result['rms_displacement']:.6g} m. "
                "Use Restore Preview or Undo to discard this display."
            )
        except (KeyError, ValueError, TypeError) as exc:
            self.report_error(f"Could not preview the COLLADA diagnostic pose: {exc}")

    def _cancel_unresolved_skin_preview(self):
        state = getattr(self, "_unresolved_skin_preview_state", None)
        if state is None:
            return
        scene, object_id, vertices, preview_vertices, _candidate_id = state
        if self.scene is scene and object_id in scene.objects:
            # A concurrent edit invalidates the temporary preview. Restore only
            # if the displayed geometry is still exactly the preview we made.
            if scene.objects[object_id].mesh.vertices == preview_vertices:
                scene.objects[object_id].mesh.vertices = vertices
            for canvas in getattr(self, "_canvases", {}).values():
                canvas.update()
        self._unresolved_skin_preview_state = None
        self._unresolved_skin_preview_fingerprint = None

    def approve_unresolved_skin(self):
        try:
            object_id, skeleton_id, map_index, bone_ids = self._unresolved_skin_choices()
            preview_fingerprint = self._unresolved_skin_preview_fingerprint
            self._cancel_unresolved_skin_preview()
            _binding, report = self.scene.unresolved_skin_candidate(object_id, skeleton_id, map_index, bone_ids)
            if preview_fingerprint is None or preview_fingerprint != report["fingerprint"]:
                raise ValueError("Preview this exact candidate and bone mapping before approval.")
        except (KeyError, ValueError, TypeError) as exc:
            self.report_error(f"Cannot bind imported skin: {exc}")
            return
        confirmation = QMessageBox.question(
            self, "Approve Imported Skin Binding",
            f"Bind {self.scene.objects[object_id].name!r} to {self.scene.skeletons[skeleton_id].name!r} "
            f"using source group map {map_index + 1}?\n\n"
            f"Mapped groups: {report['mapped_groups']}/{report['source_groups']}\n"
            f"Unweighted vertices: {report['unweighted_vertices']:,}\n"
            f"Weight rows normalized: {report['normalized_rows']:,}\n\n"
            "This is an undoable scene change. The embedded original file and raw project backup remain available.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if confirmation != QMessageBox.StandardButton.Yes:
            return
        result = self._run("resolve_imported_skin", {
            "object_id": object_id, "skeleton_id": skeleton_id,
            "group_map_index": map_index, "bone_ids": bone_ids,
            "expected_fingerprint": report["fingerprint"],
        })
        if result:
            self.unresolved_skin_status.setText(
                f"Binding approved and committed: {report['mapped_groups']} groups, "
                f"{report['unweighted_vertices']:,} unweighted vertices. Use Undo to revert."
            )

    def reject_unresolved_skin_candidate(self):
        self._cancel_unresolved_skin_preview()
        try:
            object_id, skeleton_id, map_index, bone_ids = self._unresolved_skin_choices()
            fingerprint = self.scene.unresolved_skin_fingerprint(object_id, skeleton_id, map_index, bone_ids)
            diagnostics = self.scene.unresolved_skin_diagnostics(object_id, skeleton_id)
            candidate = diagnostics["candidates"][map_index]
        except (KeyError, ValueError, TypeError) as exc:
            self.report_error(f"Cannot reject this imported skin candidate: {exc}")
            return
        result = self._run("reject_imported_skin_candidate", {
            "object_id": object_id, "skeleton_id": skeleton_id, "group_map_index": map_index,
            "bone_ids": bone_ids, "expected_fingerprint": fingerprint,
        })
        if result:
            self.unresolved_skin_status.setText(
                f"Candidate {candidate['candidate_id']} marked rejected. The mesh and raw source weights remain unresolved and unchanged."
            )

    def return_imported_skin_to_unresolved(self):
        obj = self.scene.objects.get(self.scene.active_object_id)
        if obj is None or obj.skin_binding is None or obj.unresolved_skin is None:
            self.report_error("Select a mesh with a previously approved imported-skin binding.")
            return
        skeleton_id = obj.skin_binding.skeleton_id
        result = self._run("return_imported_skin_to_unresolved", {
            "object_id": obj.id, "skeleton_id": skeleton_id,
        })
        if result:
            self._refresh_unresolved_skin_controls()

    def _refresh_rig_bones(self, *_args):
        if not hasattr(self, "rig_bone_combo"):
            return
        rig = self.scene.skeletons.get(self.rig_skeleton_combo.currentData())
        previous_bone = self.rig_bone_combo.currentData()
        previous_parent = self.rig_parent_combo.currentData()
        for combo in (self.rig_bone_combo, self.rig_parent_combo):
            blocker = QSignalBlocker(combo)
            combo.clear()
            if combo is self.rig_parent_combo:
                combo.addItem("No parent", None)
            if rig:
                for bone in rig.bones:
                    combo.addItem(bone.name, bone.id)
            del blocker
        if rig:
            self.rig_bone_combo.setCurrentIndex(max(0, self.rig_bone_combo.findData(previous_bone)))
            parent_index = self.rig_parent_combo.findData(previous_parent)
            if parent_index < 0:
                parent_index = self.rig_parent_combo.findData(rig.bones[0].id)
            if parent_index >= 0:
                self.rig_parent_combo.setCurrentIndex(parent_index)
        self.rig_hierarchy_tree.clear()
        if rig:
            by_parent = {}
            for bone in rig.bones:
                by_parent.setdefault(bone.parent_id, []).append(bone)

            def add_tree_bone(bone, parent_item=None):
                parent_name = next((item.name for item in rig.bones if item.id == bone.parent_id), "")
                item = QTreeWidgetItem([
                    bone.name, parent_name, ", ".join(f"{value:.3f}" for value in bone.head),
                    "Control" if bone.is_control else ("Deform" if bone.use_deform else "Non-deform"),
                ])
                item.setData(0, Qt.ItemDataRole.UserRole, bone.id)
                if parent_item is None:
                    self.rig_hierarchy_tree.addTopLevelItem(item)
                else:
                    parent_item.addChild(item)
                for child in by_parent.get(bone.id, ()):
                    add_tree_bone(child, item)

            for root in by_parent.get(None, ()):
                add_tree_bone(root)
            self.rig_hierarchy_tree.expandAll()
            self._select_rig_bone_in_tree()
        self._refresh_unresolved_skin_map()

    def _select_rig_bone_from_tree(self):
        items = self.rig_hierarchy_tree.selectedItems()
        if items:
            index = self.rig_bone_combo.findData(items[0].data(0, Qt.ItemDataRole.UserRole))
            if index >= 0:
                self.rig_bone_combo.setCurrentIndex(index)

    def _select_rig_bone_in_tree(self, *_args):
        bone_id = self.rig_bone_combo.currentData()
        if bone_id is None or not hasattr(self, "rig_hierarchy_tree"):
            return
        root = self.rig_hierarchy_tree.invisibleRootItem()

        def find(item):
            if item.data(0, Qt.ItemDataRole.UserRole) == bone_id:
                return item
            for index in range(item.childCount()):
                found = find(item.child(index))
                if found is not None:
                    return found
            return None

        for index in range(root.childCount()):
            found = find(root.child(index))
            if found is not None:
                self.rig_hierarchy_tree.setCurrentItem(found)
                return

    def create_skeleton(self):
        result = self._run("create_skeleton", {"name": self.rig_name.text().strip() or "Skeleton"})
        if result:
            self.rig_skeleton_combo.setCurrentIndex(self.rig_skeleton_combo.findData(result.details["skeleton_id"]))

    def preflight_active_rig(self):
        obj = self.scene.objects.get(self.scene.active_object_id)
        if obj is None:
            self.rig_status.setText("Select a mesh to validate rigged COLLADA export.")
            return None
        labels = [
            "Second Life Classic (26-joint canonical rig)",
            "Second Life Bento (extended joints)",
            "Second Life Fitted Mesh (collision-volume joints)",
            "OpenSim custom skeleton (confirm target-grid support)",
        ]
        label, accepted = QInputDialog.getItem(
            self, "Rigged COLLADA Preflight", "Target profile:", labels, 0, False
        )
        if not accepted:
            return None
        target_profile = EXPORT_PROFILES[labels.index(label)]
        try:
            report = rigged_collada_preflight(self.scene, obj, target_profile)
        except (ValueError, TypeError) as exc:
            self.rig_status.setText(f"Rigged DAE preflight failed: {exc}")
            return None
        message = (
            f"Rigged DAE structure passed: {report['vertex_count']:,} vertices, "
            f"{report['mesh_joint_count']}/{report['joint_count']} mesh/skeleton joints, "
            f"up to {report['maximum_influences']} influences per vertex. "
            "This checks export structure and weights, not fit quality or in-world deformation."
        )
        fitted = report.get("fitted_mesh_compatibility")
        if fitted is not None:
            weighted = fitted["weighted_collision_volume_joint_names"]
            reached = fitted["collision_effects_reaching_mesh_count"]
            total = fitted["supported_collision_effect_parameter_count"]
            message += (
                f" Fitted Mesh: {len(weighted)} collision-volume joints carry weights; "
                f"{reached}/{total} supported viewer-derived collision effects reach this mesh. "
                "This is not viewer shape-parity validation."
            )
            details = [
                f"Pinned shape reference: {fitted['viewer_shape_reference']}",
                "Weighted collision-volume joints: " + (", ".join(weighted) if weighted else "none"),
                "Supported collision-volume names absent from this skeleton "
                "(optional unless an active shape effect needs them): " + (
                    ", ".join(fitted["supported_collision_volume_names_absent_from_skeleton"])
                    or "none"
                ),
                f"Supported collision-effect parameters reaching this mesh: {reached}/{total}",
                "Legacy avatar surface morphs evaluated: no",
                "Shape deltas use scale/position encoded in the imported rest basis; "
                "the standard Viewer collision-volume baseline is not injected into imported rigs",
                "Viewer/grid shape parity verified: no",
            ]
            for effect in fitted["active_collision_effects"]:
                if effect["missing_skeleton_collision_volume_effects"]:
                    details.append(
                        f"Active parameter {effect['id']} ({effect['name']}) references absent skeleton "
                        "collision volumes: "
                        + ", ".join(effect["missing_skeleton_collision_volume_effects"])
                    )
                if effect["present_but_unweighted_collision_volume_effects"]:
                    details.append(
                        f"Active parameter {effect['id']} ({effect['name']}) has present but unweighted "
                        "collision volumes: "
                        + ", ".join(effect["present_but_unweighted_collision_volume_effects"])
                    )
                if not effect["mesh_uses_effect"]:
                    details.append(
                        f"Active parameter {effect['id']} ({effect['name']}) has no weighted "
                        "collision-volume effect on this mesh."
                    )
            if fitted["unhandled_active_shape_parameters"]:
                ids = ", ".join(item["id"] for item in fitted["unhandled_active_shape_parameters"])
                details.append("Preserved active shape values not evaluated: " + ids)
            if fitted["unsupported_driver_targets"]:
                details.append(
                    "Unsupported parameter-driver targets: "
                    + ", ".join(fitted["unsupported_driver_targets"])
                )
            details.extend(fitted["warnings"])
            self.rig_status.setToolTip("\n".join(details))
        else:
            self.rig_status.setToolTip("")
        if report["warnings"]:
            message += " " + " ".join(report["warnings"])
        self.rig_status.setText(message)
        return report

    def create_avatar_skeleton(self):
        result = self._run("create_avatar_skeleton", {
            "name": self.rig_name.text().strip() or "OpenSim Classic Avatar",
        })
        if result:
            self.rig_skeleton_combo.setCurrentIndex(self.rig_skeleton_combo.findData(result.details["skeleton_id"]))

    def import_avatar_skeleton(self):
        if not self._ensure_editable():
            return None
        path, _ = QFileDialog.getOpenFileName(
            self, "Import Skeleton",
            str(self.settings.value("standalone/last_project_directory", str(Path.home())) or Path.home()),
            "Skeleton files (*.blend *.dae *.ma);;Blender armature (*.blend);;COLLADA skeleton (*.dae);;Maya ASCII skeleton (*.ma)",
        )
        if not path:
            return None
        self.settings.setValue("standalone/last_project_directory", str(Path(path).parent))
        try:
            staged = import_skeleton_file(path)
            result = self.engine.merge_imported_skeleton(staged.skeleton, staged.source_format)
            self.mark_dirty()
            self._refresh_rig_controls()
            self.rig_skeleton_combo.setCurrentIndex(
                self.rig_skeleton_combo.findData(result.details["skeleton_id"])
            )
            self.statusBar().showMessage(
                f"Imported {result.details['bone_count']} bones from {Path(path).name}", 5000
            )
            warning = "\n\n".join(staged.warnings)
            self.rig_status.setText(
                f"Imported {staged.skeleton.name}: {result.details['bone_count']} joints. {warning}"
            )
            self.refresh_scene()
            return result
        except (SkeletonImportError, ValueError, KeyError, OSError) as exc:
            self.report_error(str(exc))
            return None

    def add_rig_bone(self):
        skeleton_id = self.rig_skeleton_combo.currentData()
        if not skeleton_id:
            self.report_error("Create or select a skeleton first.")
            return
        factor = self._unit_to_meters(self.display_unit)
        head = tuple(field.value() * factor for field in self.rig_bone_head)
        tail = tuple(field.value() * factor for field in self.rig_bone_tail)
        parameters = {"skeleton_id": skeleton_id, "name": self.rig_bone_name.text().strip() or "Bone",
                      "head": head, "tail": tail, "parent_id": self.rig_parent_combo.currentData()}
        result = self._run("add_bone", parameters)
        if result:
            self.rig_bone_combo.setCurrentIndex(self.rig_bone_combo.findData(result.details["bone_id"]))

    def bind_active_mesh(self):
        object_id, skeleton_id = self.scene.active_object_id, self.rig_skeleton_combo.currentData()
        if not object_id or not skeleton_id:
            self.report_error("Select a mesh and create or select a skeleton first.")
            return
        self._run("bind_mesh_to_skeleton", {"object_id": object_id, "skeleton_id": skeleton_id})

    def unbind_active_mesh(self):
        object_id = self.scene.active_object_id
        obj = self.scene.objects.get(object_id)
        if not obj or not obj.skin_binding:
            self.report_error("Select a mesh that is bound to a skeleton first.")
            return
        self._run("unbind_mesh_from_skeleton", {
            "object_id": object_id, "skeleton_id": obj.skin_binding.skeleton_id,
        })

    def assign_rig_weight(self):
        object_id, skeleton_id, bone_id = (
            self.scene.active_object_id, self.rig_skeleton_combo.currentData(), self.rig_bone_combo.currentData()
        )
        if not object_id or not skeleton_id or not bone_id:
            self.report_error("Select a bound mesh, skeleton, and bone first.")
            return
        if self.scene.selection_mode != "vertex" or self.scene.component_object_id != object_id:
            self.report_error("Switch to Vertex selection and select the mesh vertices to weight.")
            return
        self._run("edit_skin_weights", {
            "object_id": object_id, "skeleton_id": skeleton_id, "bone_id": bone_id,
            "vertex_indices": list(self.scene.selected_vertex_indices), "mode": "replace",
            "value": self.rig_weight.value(), "strength": 1.0,
            "locked_bone_ids": sorted(self._weight_locked_bone_ids),
        })

    def configure_weight_mirror_pair(self):
        skeleton_id = self.rig_skeleton_combo.currentData()
        rig = self.scene.skeletons.get(skeleton_id) if skeleton_id else None
        if rig is None or len(rig.bones) < 2:
            self.report_error("Select a skeleton with at least two bones before defining a mirror pair.")
            return
        names = [bone.name for bone in rig.bones]
        selected = self.rig_bone_combo.currentData()
        selected_name = next((bone.name for bone in rig.bones if bone.id == selected), names[0])
        source_name, accepted = QInputDialog.getItem(
            self, "Set Mirror Bone Pair", "Source-side bone:", names, names.index(selected_name), False,
        )
        if not accepted:
            return
        target_name, accepted = QInputDialog.getItem(
            self, "Set Mirror Bone Pair", "Mirrored bone:", names, 0, False,
        )
        if not accepted:
            return
        source = next(bone for bone in rig.bones if bone.name == source_name)
        target = next(bone for bone in rig.bones if bone.name == target_name)
        if source.id == target.id:
            self.report_error("Choose two different bones for the explicit mirror pair.")
            return
        self._weight_mirror_bone_pairs[(skeleton_id, source.id)] = target.id
        self.weight_mirror_status.setText(
            f"Explicit pair: {source.name} → {target.name}; geometric vertex matches are still required."
        )

    def _copy_selected_skin_weights(self):
        object_id = self.scene.active_object_id
        obj = self.scene.objects.get(object_id) if object_id else None
        if (obj is None or obj.skin_binding is None or obj.unresolved_skin is not None
                or self.scene.selection_mode != "vertex" or self.scene.component_object_id != obj.id
                or len(self.scene.selected_vertex_indices) != 1):
            self.report_error("Copy Weights requires exactly one selected vertex on a resolved, bound mesh.")
            return
        vertex = self.scene.selected_vertex_indices[0]
        row = obj.skin_binding.weights[vertex]
        if not row:
            self.report_error("The selected vertex has no weights to copy.")
            return
        self._weight_clipboard = (obj.skin_binding.skeleton_id, dict(row))
        self.weight_editor_summary.setText(
            f"Copied {len(row)} influences from vertex {vertex}; paste supports compatible meshes on the same skeleton."
        )

    def _paste_selected_skin_weights(self):
        object_id = self.scene.active_object_id
        obj = self.scene.objects.get(object_id) if object_id else None
        if self._weight_clipboard is None:
            self.report_error("Copy one weighted vertex before pasting.")
            return
        if (obj is None or obj.skin_binding is None or obj.unresolved_skin is not None
                or self.scene.selection_mode != "vertex" or self.scene.component_object_id != obj.id
                or not self.scene.selected_vertex_indices):
            self.report_error("Paste Weights requires selected vertices on a resolved, bound mesh.")
            return
        skeleton_id, row = self._weight_clipboard
        if obj.skin_binding.skeleton_id != skeleton_id:
            self.report_error("Weight copy/paste requires the exact same skeleton; no bone remapping is inferred.")
            return
        rows = {index: dict(row) for index in self.scene.selected_vertex_indices}
        self._run("paste_skin_weights", {
            "object_id": obj.id, "skeleton_id": skeleton_id, "vertex_weights": rows,
            "policy": self.weight_paste_policy.currentData(), "blend_amount": 0.5,
            "locked_bone_ids": sorted(self._weight_locked_bone_ids),
        })

    def _refresh_weight_editor(self):
        if not hasattr(self, "weight_editor_table"):
            return
        table = self.weight_editor_table
        blocker = QSignalBlocker(table)
        table.setRowCount(0)
        obj = self.scene.objects.get(self.scene.active_object_id)
        if (obj is None or obj.skin_binding is None or self.scene.selection_mode != "vertex"
                or self.scene.component_object_id != (obj.id if obj else None)
                or not self.scene.selected_vertex_indices):
            self.weight_editor_summary.setText(
                "Select one or more vertices on a confirmed bound mesh to inspect and edit influences."
            )
            del blocker
            return
        try:
            self.scene._require_editable_skin_binding(obj)
        except ValueError as exc:
            self.weight_editor_summary.setText(f"Weight editing is blocked: {exc}")
            del blocker
            return
        selected = list(self.scene.selected_vertex_indices)
        rig = self.scene.skeletons.get(obj.skin_binding.skeleton_id)
        names = {bone.id: bone.name for bone in rig.bones} if rig else {}
        limit = 500
        displayed = selected[:limit]
        row_count = sum(max(1, len(obj.skin_binding.weights[index])) for index in displayed)
        table.setRowCount(row_count)
        row_number = 0
        totals = []
        for vertex_index in displayed:
            weights = obj.skin_binding.weights[vertex_index]
            totals.append(sum(weights.values()))
            entries = sorted(weights.items(), key=lambda item: names.get(item[0], item[0]).casefold())
            if not entries:
                entries = [(None, 0.0)]
            for bone_id, weight in entries:
                vertex_item = QTableWidgetItem(str(vertex_index))
                vertex_item.setFlags(vertex_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                bone_item = QTableWidgetItem(names.get(bone_id, "(unweighted)"))
                bone_item.setFlags(bone_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                bone_item.setData(Qt.ItemDataRole.UserRole, (vertex_index, bone_id))
                weight_item = QTableWidgetItem(f"{weight:.6f}")
                weight_item.setData(Qt.ItemDataRole.UserRole, (vertex_index, bone_id))
                weight_item.setFlags(weight_item.flags() | Qt.ItemFlag.ItemIsEditable)
                lock_item = QTableWidgetItem()
                lock_item.setFlags((lock_item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                                   & ~Qt.ItemFlag.ItemIsEditable)
                lock_item.setCheckState(Qt.CheckState.Checked
                                        if bone_id in self._weight_locked_bone_ids and bone_id is not None
                                        else Qt.CheckState.Unchecked)
                lock_item.setData(Qt.ItemDataRole.UserRole, bone_id)
                lock_item.setToolTip("Lock this bone influence across weight edits and transfers")
                table.setItem(row_number, 0, vertex_item)
                table.setItem(row_number, 1, bone_item)
                table.setItem(row_number, 2, weight_item)
                table.setItem(row_number, 3, lock_item)
                row_number += 1
        prefix = f"{len(selected):,} selected vertices; showing {len(displayed):,}. "
        if len(displayed) == 1:
            prefix += f"Total weight: {totals[0]:.6f}. "
        elif totals:
            prefix += (f"Totals min/mean/max: {min(totals):.6f} / "
                       f"{sum(totals) / len(totals):.6f} / {max(totals):.6f}. ")
        if len(selected) > limit:
            prefix += f"Showing the first {limit} vertices. "
        if obj.unresolved_skin is not None:
            prefix += ("Reviewed COLLADA controller: editing this approved editable weight layer; "
                       "the original controller rows and attached DAE remain unchanged. ")
        self.weight_editor_summary.setText(prefix + "Edit a Weight cell to set that exact influence.")
        del blocker

    def _weight_editor_item_changed(self, item):
        if item.column() == 3:
            bone_id = item.data(Qt.ItemDataRole.UserRole)
            if bone_id:
                if item.checkState() == Qt.CheckState.Checked:
                    self._weight_locked_bone_ids.add(bone_id)
                else:
                    self._weight_locked_bone_ids.discard(bone_id)
            return
        if item.column() != 2:
            return
        metadata = item.data(Qt.ItemDataRole.UserRole)
        obj = self.scene.objects.get(self.scene.active_object_id)
        if not isinstance(metadata, (tuple, list)) or len(metadata) != 2 or obj is None or obj.skin_binding is None:
            self._refresh_weight_editor()
            return
        vertex_index, bone_id = metadata
        if not bone_id:
            self._refresh_weight_editor()
            return
        try:
            value = float(item.text())
            self.engine.execute("edit_skin_weights", {
                "object_id": obj.id, "skeleton_id": obj.skin_binding.skeleton_id,
                "bone_id": bone_id, "vertex_indices": [vertex_index],
                "mode": "replace", "value": value, "strength": 1.0,
                "locked_bone_ids": sorted(self._weight_locked_bone_ids),
            })
            self.mark_dirty()
            self.refresh_scene()
        except (ValueError, TypeError, KeyError, ArithmeticError) as exc:
            self.report_error(f"Weight value was rejected; the vertex was left unchanged: {exc}")
            self._refresh_weight_editor()

    def restore_original_weights(self):
        object_id = self.scene.active_object_id
        obj = self.scene.objects.get(object_id) if object_id else None
        if obj is None or obj.skin_binding is None:
            self.report_error("Select a confirmed, bound mesh before restoring source weights.")
            return
        self._run("restore_original_skin_weights", {
            "object_id": obj.id, "skeleton_id": obj.skin_binding.skeleton_id,
        })

    def _refresh_weight_transfer_controls(self):
        if not hasattr(self, "weight_transfer_source"):
            return
        if self._weight_transfer_worker is not None:
            self._weight_transfer_worker.cancel_event.set()
            self._weight_transfer_worker = None
            pending_dialog = self._weight_transfer_progress_dialog
            self._weight_transfer_progress_dialog = None
            if pending_dialog is not None:
                pending_dialog.close()
        target = self.scene.objects.get(self.scene.active_object_id)
        selected_skeleton_id = (target.skin_binding.skeleton_id if target is not None and target.skin_binding is not None
                                else self.rig_skeleton_combo.currentData()
                                if hasattr(self, "rig_skeleton_combo") else None)
        previous = self.weight_transfer_source.currentData()
        blocker = QSignalBlocker(self.weight_transfer_source)
        self.weight_transfer_source.clear()
        compatible = []
        if selected_skeleton_id and target is not None and target.mesh is not None and target.unresolved_skin is None:
            compatible = [obj for obj in self.scene.objects.values()
                          if obj.id != target.id and obj.skin_binding is not None
                          and (obj.unresolved_skin is None
                               or _collada_controller_review_approved(self.scene, obj))
                          and obj.skin_binding.skeleton_id == selected_skeleton_id]
        for obj in sorted(compatible, key=lambda item: item.name.casefold()):
            self.weight_transfer_source.addItem(obj.name, obj.id)
        index = self.weight_transfer_source.findData(previous)
        if index >= 0:
            self.weight_transfer_source.setCurrentIndex(index)
        del blocker
        rig = self.scene.skeletons.get(selected_skeleton_id) if selected_skeleton_id else None
        if hasattr(self, "weight_transfer_locked"):
            old_locked = {self.weight_transfer_locked.item(row).data(Qt.ItemDataRole.UserRole)
                          for row in range(self.weight_transfer_locked.count())
                          if self.weight_transfer_locked.item(row).checkState() == Qt.CheckState.Checked}
            self.weight_transfer_locked.clear()
            if rig is not None:
                for bone in rig.bones:
                    item = QListWidgetItem(bone.name)
                    item.setData(Qt.ItemDataRole.UserRole, bone.id)
                    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    item.setCheckState(Qt.CheckState.Checked if bone.id in old_locked
                                       else Qt.CheckState.Unchecked)
                    self.weight_transfer_locked.addItem(item)
        enabled = (target is not None and target.mesh is not None and target.unresolved_skin is None
                   and (target.skin_binding is None or target.skin_binding.skeleton_id == selected_skeleton_id)
                   and selected_skeleton_id in self.scene.skeletons)
        self.weight_transfer_source.setEnabled(enabled and bool(compatible))
        self.weight_transfer_method.setEnabled(enabled and bool(compatible))
        self.weight_transfer_policy.setEnabled(enabled and bool(compatible))
        self.weight_transfer_max_distance.setEnabled(enabled and bool(compatible))
        self.weight_transfer_blend.setEnabled(enabled and bool(compatible))
        self.weight_transfer_selected_only.setEnabled(enabled and bool(compatible))
        self.weight_transfer_locked.setEnabled(enabled and bool(compatible))
        self.weight_transfer_preview_button.setEnabled(enabled and bool(compatible))
        if self._weight_transfer_preview is not None:
            self._weight_transfer_preview = None
            self.weight_transfer_heatmap_toggle.blockSignals(True)
            self.weight_transfer_heatmap_toggle.setChecked(False)
            self.weight_transfer_deformation_toggle.setChecked(False)
            self.weight_transfer_heatmap_toggle.setEnabled(False)
            self.weight_transfer_deformation_toggle.setEnabled(False)
            self.weight_transfer_heatmap_toggle.blockSignals(False)
            self.weight_transfer_apply_button.setEnabled(False)
            self.weight_transfer_cancel_button.setEnabled(False)
            self.weight_transfer_report.setText("Scene or selection changed; transfer preview cleared.")
            self._refresh_weight_preview_view()

    def preview_skin_weight_transfer(self):
        target = self.scene.objects.get(self.scene.active_object_id)
        source_id = self.weight_transfer_source.currentData()
        source = self.scene.objects.get(source_id) if source_id else None
        skeleton_id = (target.skin_binding.skeleton_id if target is not None and target.skin_binding is not None
                       else self.rig_skeleton_combo.currentData())
        create_binding = target is not None and target.skin_binding is None
        if (target is None or source is None or source.skin_binding is None
                or (target.skin_binding is not None and target.skin_binding.skeleton_id != skeleton_id)
                or source.skin_binding.skeleton_id != skeleton_id or target.unresolved_skin is not None
                or (source.unresolved_skin is not None
                    and not _collada_controller_review_approved(self.scene, source))):
            self.report_error("Choose a confirmed source and a compatible target. New clothing uses the selected skeleton.")
            return
        selected_vertices = None
        if self.weight_transfer_selected_only.isChecked():
            if self.scene.selection_mode != "vertex" or self.scene.component_object_id != target.id \
                    or not self.scene.selected_vertex_indices:
                self.report_error("Select target vertices in Vertex mode, or turn off Selected target vertices only.")
                return
            selected_vertices = list(self.scene.selected_vertex_indices)
        locked = [self.weight_transfer_locked.item(row).data(Qt.ItemDataRole.UserRole)
                  for row in range(self.weight_transfer_locked.count())
                  if self.weight_transfer_locked.item(row).checkState() == Qt.CheckState.Checked]
        method, policy = self.weight_transfer_method.currentData(), self.weight_transfer_policy.currentData()
        controller_geometry_transfer = method == "verified_controller_geometry"
        if controller_geometry_transfer and not create_binding:
            self.report_error("Exact DAE-to-Blender correspondence is only available for an unbound Blender mesh.")
            return
        parameters = {
            "source_id": source.id, "target_id": target.id, "method": method, "policy": policy,
            "maximum_distance": self.weight_transfer_max_distance.value(),
            "selected_vertices": selected_vertices,
            "blend_amount": self.weight_transfer_blend.value(),
            "influence_limit": 4, "locked_bone_ids": locked,
        }
        if controller_geometry_transfer:
            parameters.pop("method", None)
            parameters.pop("policy", None)
            parameters.pop("maximum_distance", None)
            parameters.pop("blend_amount", None)
            parameters.pop("influence_limit", None)
            parameters.pop("locked_bone_ids", None)
            parameters["controller_geometry_transfer"] = True
            parameters["tolerance"] = 1e-5
        if create_binding:
            parameters["skeleton_id"] = skeleton_id
            parameters["create_binding"] = True
        try:
            scene_data = self.scene.to_dict()
            worker = _WeightTransferWorker(
                scene_data, parameters, self._weight_transfer_preview_completed,
                self._weight_transfer_preview_progress,
            )
        except (ValueError, TypeError, KeyError, ArithmeticError) as exc:
            self._weight_transfer_preview = None
            self.weight_transfer_apply_button.setEnabled(False)
            self.weight_transfer_report.setText(f"No preview was started: {exc}")
            return
        worker.scene_fingerprint = self._scene_export_fingerprint(scene_data)
        self._weight_transfer_worker = worker
        dialog = QProgressDialog("Preparing detached weight-transfer preview…", "Cancel", 0, 0, self)
        dialog.setWindowTitle("Weight Transfer Preview")
        dialog.setWindowModality(Qt.WindowModality.NonModal)
        dialog.setMinimumDuration(0)
        dialog.setAutoClose(False)
        dialog.setAutoReset(False)
        dialog.canceled.connect(worker.cancel_event.set)
        dialog.show()
        self._weight_transfer_progress_dialog = dialog
        self.weight_transfer_preview_button.setEnabled(False)
        self.weight_transfer_apply_button.setEnabled(False)
        self.weight_transfer_cancel_button.setEnabled(True)
        self.weight_transfer_report.setText("Building detached preview; project weights remain unchanged…")
        self._export_pool.start(worker)

    @Slot(object, int, int, str)
    def _weight_transfer_preview_progress(self, worker, done, total, phase):
        if worker is not self._weight_transfer_worker:
            return
        dialog = self._weight_transfer_progress_dialog
        if dialog is None:
            return
        if total > 0:
            dialog.setRange(0, 1000)
            dialog.setValue(min(1000, int(done * 1000 / total)))
            dialog.setLabelText(f"{phase} ({min(100, int(done * 100 / total))}%)")
        else:
            dialog.setRange(0, 0)
            dialog.setLabelText(phase)

    @Slot(object, object, object, bool)
    def _weight_transfer_preview_completed(self, worker, preview, error, cancelled):
        if worker is not self._weight_transfer_worker:
            return
        self._weight_transfer_worker = None
        dialog = self._weight_transfer_progress_dialog
        self._weight_transfer_progress_dialog = None
        if dialog is not None:
            dialog.close()
        self.weight_transfer_preview_button.setEnabled(self.weight_transfer_source.count() > 0)
        if cancelled:
            self._weight_transfer_preview = None
            self.weight_transfer_heatmap_toggle.setChecked(False)
            self.weight_transfer_deformation_toggle.setChecked(False)
            self.weight_transfer_heatmap_toggle.setEnabled(False)
            self.weight_transfer_deformation_toggle.setEnabled(False)
            self.weight_transfer_apply_button.setEnabled(False)
            self.weight_transfer_cancel_button.setEnabled(False)
            self.weight_transfer_report.setText("Transfer preview cancelled; project weights were not changed.")
            return
        if error:
            self._weight_transfer_preview = None
            self.weight_transfer_heatmap_toggle.setChecked(False)
            self.weight_transfer_deformation_toggle.setChecked(False)
            self.weight_transfer_heatmap_toggle.setEnabled(False)
            self.weight_transfer_deformation_toggle.setEnabled(False)
            self.weight_transfer_apply_button.setEnabled(False)
            self.weight_transfer_cancel_button.setEnabled(False)
            self.weight_transfer_report.setText(f"No preview was created: {error}")
            return
        try:
            current_fingerprint = self._scene_export_fingerprint(self.scene.to_dict())
        except (ValueError, TypeError, KeyError) as exc:
            self.weight_transfer_report.setText(f"Preview discarded because the current project could not be checked: {exc}")
            return
        if current_fingerprint != worker.scene_fingerprint:
            self._weight_transfer_preview = None
            self.weight_transfer_heatmap_toggle.setChecked(False)
            self.weight_transfer_deformation_toggle.setChecked(False)
            self.weight_transfer_heatmap_toggle.setEnabled(False)
            self.weight_transfer_deformation_toggle.setEnabled(False)
            self.weight_transfer_apply_button.setEnabled(False)
            self.weight_transfer_cancel_button.setEnabled(False)
            self.weight_transfer_report.setText("Project changed while previewing; discard it and preview again.")
            return
        self._weight_transfer_preview = (preview, worker.parameters)
        self.weight_transfer_heatmap_toggle.setEnabled(True)
        self.weight_transfer_deformation_toggle.setEnabled(True)
        self.weight_transfer_heatmap_toggle.setChecked(True)
        self.weight_transfer_deformation_toggle.setChecked(False)
        self._refresh_weight_preview_view()
        report = preview.report()
        source = self.scene.objects[preview.source_id]
        target = self.scene.objects[preview.target_id]
        correspondence = report.get("correspondence")
        correspondence_text = ""
        if correspondence is not None:
            correspondence_text = (
                f" Verified ordered vertices/topology: {correspondence['vertex_count']:,} vertices, "
                f"{correspondence['maximum_component_residual_m']:.6g} m maximum component residual "
                f"within {correspondence['tolerance_m']:.6g} m; "
                f"{correspondence['joint_count']} source joints. No Blender candidate map was selected."
            )
        self.weight_transfer_report.setText(
            f"Detached preview: {source.name} -> {target.name}; {preview.method.replace('_', ' ')}; "
            f"{report['affected_vertices']:,} vertices affected, {report['unmatched_vertices']:,} unmatched. "
            f"Distance min/mean/max: {report['minimum_distance']:.5g} / "
            f"{report['mean_distance']:.5g} / {report['maximum_distance']:.5g} m. "
            f"{report['over_influence_vertices']:,} vertices exceed the {report['influence_limit']} influence warning threshold. "
            f"Current-pose deformation delta max/mean/RMS: {report['deformation_max']:.5g} / "
            f"{report['deformation_mean']:.5g} / {report['deformation_rms']:.5g} m. "
            f"{correspondence_text} Review, then choose Apply Preview to approve one undoable transfer."
        )
        self.weight_transfer_apply_button.setEnabled(True)
        self.weight_transfer_cancel_button.setEnabled(True)

    def apply_skin_weight_transfer(self):
        pending = self._weight_transfer_preview
        if pending is None:
            self.report_error("Create a fresh weight-transfer preview before applying it.")
            return
        preview, parameters = pending
        answer = QMessageBox.question(
            self, "Apply Skin Weight Transfer",
            f"Apply the reviewed {preview.method.replace('_', ' ')} weights to "
            f"{self.scene.objects[preview.target_id].name}? This is one undoable scene operation.",
            QMessageBox.StandardButton.Apply | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Apply:
            return
        creates_binding = preview.creates_binding
        args = {key: value for key, value in parameters.items()
                if value is not None and key not in {"influence_limit", "create_binding"}}
        args.update({"maximum_distance": parameters["maximum_distance"],
                     "influence_limit": parameters["influence_limit"],
                     "expected_fingerprint": preview.fingerprint,
                     "vertex_weights": preview.vertex_weights})
        try:
            controller_geometry_transfer = preview.controller_geometry_transfer
            operation = ("approve_collada_geometry_transfer" if controller_geometry_transfer else
                         "approve_clothing_binding_transfer" if creates_binding else
                         "apply_skin_weight_transfer")
            if controller_geometry_transfer:
                args = {"source_id": preview.source_id, "target_id": preview.target_id,
                        "expected_fingerprint": preview.fingerprint,
                        "vertex_weights": preview.vertex_weights,
                        "tolerance": parameters.get("tolerance", 1e-5)}
            result = self.engine.execute(operation, args)
            self._weight_transfer_preview = None
            self.weight_transfer_heatmap_toggle.setChecked(False)
            self.weight_transfer_deformation_toggle.setChecked(False)
            self.weight_transfer_heatmap_toggle.setEnabled(False)
            self.weight_transfer_deformation_toggle.setEnabled(False)
            self._refresh_weight_preview_view()
            self.mark_dirty()
            self.refresh_scene()
            details = result.details
            self.statusBar().showMessage(
                f"Transferred weights to {details['transferred_vertices']:,} vertices; Undo restores the prior target weights.",
                6000,
            )
        except (ValueError, TypeError, KeyError, ArithmeticError) as exc:
            self._weight_transfer_preview = None
            self.weight_transfer_heatmap_toggle.setChecked(False)
            self.weight_transfer_deformation_toggle.setChecked(False)
            self.weight_transfer_heatmap_toggle.setEnabled(False)
            self.weight_transfer_deformation_toggle.setEnabled(False)
            self._refresh_weight_preview_view()
            self.weight_transfer_apply_button.setEnabled(False)
            self.weight_transfer_cancel_button.setEnabled(False)
            self.report_error(f"Transfer was rejected without changing the target: {exc}")

    def cancel_skin_weight_transfer(self):
        self._weight_transfer_preview = None
        if hasattr(self, "weight_transfer_heatmap_toggle"):
            self.weight_transfer_heatmap_toggle.setChecked(False)
            self.weight_transfer_deformation_toggle.setChecked(False)
            self.weight_transfer_heatmap_toggle.setEnabled(False)
            self.weight_transfer_deformation_toggle.setEnabled(False)
            self._refresh_weight_preview_view()
        worker = self._weight_transfer_worker
        if worker is not None:
            worker.cancel_event.set()
            self._weight_transfer_worker = None
        dialog = self._weight_transfer_progress_dialog
        self._weight_transfer_progress_dialog = None
        if dialog is not None:
            dialog.close()
        if hasattr(self, "weight_transfer_apply_button"):
            self.weight_transfer_preview_button.setEnabled(self.weight_transfer_source.count() > 0)
            self.weight_transfer_apply_button.setEnabled(False)
            self.weight_transfer_cancel_button.setEnabled(False)
            self.weight_transfer_report.setText("Transfer preview cancelled; no weights were changed.")

    def auto_weight_active_mesh(self):
        object_id, skeleton_id = self.scene.active_object_id, self.rig_skeleton_combo.currentData()
        if not object_id or not skeleton_id:
            self.report_error("Select a bound mesh and skeleton before automatic weighting.")
            return
        self._run("auto_weight_mesh", {"object_id": object_id, "skeleton_id": skeleton_id})

    def pose_active_bone(self):
        skeleton_id, bone_id = self.rig_skeleton_combo.currentData(), self.rig_bone_combo.currentData()
        rig = self.scene.skeletons.get(skeleton_id)
        if not rig or not bone_id or not rig.bound_object_ids():
            self.report_error("Bind a mesh to the selected skeleton before posing a bone.")
            return
        factor = self._unit_to_meters(self.display_unit)
        translation = tuple(field.value() * factor for field in self.rig_pose_translation)
        rotation_degrees = tuple(field.value() for field in self.rig_pose_rotation)
        self._run("pose_bone_transform", {
            "skeleton_id": skeleton_id, "bone_id": bone_id, "translation": translation,
            "rotation_degrees": rotation_degrees,
            "object_ids": rig.bound_object_ids(),
        })

    @staticmethod
    def _notice_page(message: str):
        page, layout = NexusMainWindow._page_layout("Standalone migration status")
        label = QLabel(message)
        label.setWordWrap(True)
        label.setStyleSheet("color: #ffca8a; padding: 8px")
        layout.addWidget(label)
        layout.addStretch(1)
        return page

    def _utilities_page(self):
        page, layout = self._page_layout("Project and Interchange")
        interchange_group = QGroupBox("Import, Export and Recovery")
        interchange_layout = QVBoxLayout(interchange_group)
        for label, callback in (("Import Model…", self.import_model),
                                ("Export OpenSim COLLADA (.dae)…", lambda: self.export_model("dae")),
                                ("Export Selected OBJ…", lambda: self.export_model("obj")),
                                ("Export Selected STL…", lambda: self.export_model("stl")),
                                ("Create Recovery Checkpoint…", self.write_checkpoint)):
            button = QPushButton(label)
            button.clicked.connect(callback)
            interchange_layout.addWidget(button)
        layout.addWidget(CollapsibleSection.from_group(interchange_group, expanded=True))
        live_mesh_group = QGroupBox("Aurora Viewer Live Mesh Preview")
        live_mesh_layout = QVBoxLayout(live_mesh_group)
        live_mesh_layout.addWidget(self._notice_label(
            "Choose the target grid in Aurora Viewer and log in there first. Nexus sends only to the Viewer's authenticated local preview; "
            "it does not log in to or contact a grid. The label below helps identify that Viewer session. "
            "Static geometry, UVs, diffuse colors, multiple materials, and supported images are sent; rig transfer is not implemented."
        ))
        live_mesh_target_row = QFormLayout()
        self.live_mesh_grid_label = QLineEdit(str(self.settings.value(
            "standalone/live_mesh_target_label", "Current Aurora Viewer grid"
        )))
        self.live_mesh_grid_label.setPlaceholderText("Grid / Viewer session label")
        self.live_mesh_grid_label.setToolTip(
            "Session label only. Select and log in to the actual grid inside Aurora Viewer before connecting."
        )
        self.live_mesh_grid_label.editingFinished.connect(self._save_live_mesh_preferences)
        live_mesh_target_row.addRow("Grid / Viewer label", self.live_mesh_grid_label)
        self.live_mesh_viewer_port = QSpinBox()
        self.live_mesh_viewer_port.setRange(1, 65535)
        self.live_mesh_viewer_port.setValue(int(self.settings.value(
            "standalone/live_mesh_viewer_port", 17655
        )))
        self.live_mesh_viewer_port.setToolTip("Port configured in the Aurora Viewer Live Mesh panel")
        self.live_mesh_viewer_port.valueChanged.connect(self._save_live_mesh_preferences)
        live_mesh_target_row.addRow("Viewer local port", self.live_mesh_viewer_port)
        live_mesh_layout.addLayout(live_mesh_target_row)
        self.live_mesh_status = QLabel("Stopped")
        self.live_mesh_status.setWordWrap(True)
        live_mesh_layout.addWidget(self.live_mesh_status)
        self.live_mesh_auto = QCheckBox("Automatically send selected edits (debounced)")
        self.live_mesh_auto.setToolTip(
            "Builds a scene snapshot in a worker thread after edits and sends it to the authenticated local Viewer connection."
        )
        self.live_mesh_auto.toggled.connect(self._set_live_mesh_auto)
        live_mesh_layout.addWidget(self.live_mesh_auto)
        live_mesh_buttons = QHBoxLayout()
        self.live_mesh_start_button = QPushButton("Start Preview")
        self.live_mesh_start_button.clicked.connect(self.start_live_mesh)
        self.live_mesh_send_button = QPushButton("Send Update")
        self.live_mesh_send_button.clicked.connect(self.send_live_mesh_update)
        self.live_mesh_stop_button = QPushButton("Stop")
        self.live_mesh_stop_button.clicked.connect(self.stop_live_mesh)
        for button in (self.live_mesh_start_button, self.live_mesh_send_button, self.live_mesh_stop_button):
            live_mesh_buttons.addWidget(button)
        live_mesh_layout.addLayout(live_mesh_buttons)
        layout.addWidget(CollapsibleSection.from_group(live_mesh_group))
        layout.addWidget(self._notice_label(
            "Available standalone formats: BLEND mesh subset, DAE, glTF/GLB, MA mesh subset, OBJ, STL and 3DS. "
            "MAX, FBX and STEP are not yet available in this shell."
        ))
        layout.addStretch(1)
        return page

    def start_live_mesh(self):
        if self._live_mesh_client is not None:
            self.report_error("A Live Mesh session is already running.")
            return
        port = self.live_mesh_viewer_port.value()
        self._save_live_mesh_preferences()
        try:
            # Validate and copy only the selected scene data before opening the
            # loopback connection; triangulation and encoding run in a worker.
            scene_data = capture_snapshot_source(self.scene)
            client = LiveMeshClient(port)
            self._live_mesh_client = client
            self._live_mesh_build_generation += 1
            self._live_mesh_manual_pending = True
            self._start_live_mesh_snapshot_build(scene_data)
            self._refresh_live_mesh_status()
        except Exception as exc:
            self.report_error(str(exc))

    def _save_live_mesh_preferences(self, *_args):
        if not hasattr(self, "live_mesh_viewer_port"):
            return
        self.settings.setValue("standalone/live_mesh_viewer_port", self.live_mesh_viewer_port.value())
        self.settings.setValue(
            "standalone/live_mesh_target_label",
            self.live_mesh_grid_label.text().strip() or "Current Aurora Viewer grid",
        )
        self.settings.sync()

    def send_live_mesh_update(self):
        if self._live_mesh_client is None:
            self.report_error("Start a Live Mesh preview first.")
            return
        self._request_live_mesh_snapshot(manual=True)

    def _set_live_mesh_auto(self, enabled: bool):
        if enabled and self._live_mesh_client is not None:
            self._request_live_mesh_snapshot()
        elif not enabled:
            self._live_mesh_build_timer.stop()
            if self._live_mesh_build_worker is not None:
                self._live_mesh_build_worker.cancel_event.set()
            self._live_mesh_build_generation += 1
            self._live_mesh_manual_pending = False
            self._refresh_live_mesh_status()

    def _request_live_mesh_snapshot(self, manual: bool = False):
        if self._live_mesh_client is None:
            if manual:
                self.report_error("Start a Live Mesh preview first.")
            return
        if not manual and not self.live_mesh_auto.isChecked():
            return
        self._live_mesh_snapshot_error = None
        if self._live_mesh_build_worker is not None:
            self._live_mesh_build_worker.cancel_event.set()
        self._live_mesh_build_generation += 1
        self._live_mesh_manual_pending = self._live_mesh_manual_pending or manual
        self._live_mesh_build_timer.start(0 if manual else 400)
        self._refresh_live_mesh_status()

    def _start_live_mesh_snapshot_build(self, scene_data: dict | None = None):
        if self._live_mesh_client is None or self._live_mesh_build_busy:
            return
        generation = self._live_mesh_build_generation
        try:
            if scene_data is None:
                scene_data = capture_snapshot_source(self.scene)
            worker = _LiveMeshBuildWorker(
                generation, scene_data, [], dict(self._project_assets),
                self._live_mesh_snapshot_completed,
            )
            self._live_mesh_build_busy = True
            self._live_mesh_build_worker = worker
            self._live_mesh_pool.start(worker)
            self._refresh_live_mesh_status()
        except Exception as exc:
            self._live_mesh_snapshot_completed(generation, None, str(exc))

    @Slot(int, object, object)
    def _live_mesh_snapshot_completed(self, generation: int, snapshot, error):
        self._live_mesh_build_busy = False
        if self._live_mesh_build_worker is not None and self._live_mesh_build_worker.generation == generation:
            self._live_mesh_build_worker = None
        current = generation == self._live_mesh_build_generation
        should_send = (current and self._live_mesh_client is not None
                       and (self._live_mesh_manual_pending or self.live_mesh_auto.isChecked()))
        if should_send and error is None:
            try:
                self._live_mesh_client.submit(snapshot)
                self._live_mesh_manual_pending = False
                self._live_mesh_snapshot_error = None
                self.statusBar().showMessage("Live Mesh update queued", 3000)
            except (LiveMeshError, OSError) as exc:
                error = str(exc)
        if error is not None and current:
            self._live_mesh_manual_pending = False
            self._live_mesh_snapshot_error = str(error)
            self.statusBar().showMessage("Live Mesh snapshot failed", 5000)
        if (self._live_mesh_client is not None
                and self._live_mesh_build_generation != generation
                and (self._live_mesh_manual_pending or self.live_mesh_auto.isChecked())):
            self._live_mesh_build_timer.start(0)
        self._refresh_live_mesh_status()

    def stop_live_mesh(self):
        self._live_mesh_build_timer.stop()
        if self._live_mesh_build_worker is not None:
            self._live_mesh_build_worker.cancel_event.set()
        self._live_mesh_build_generation += 1
        self._live_mesh_manual_pending = False
        client, self._live_mesh_client = self._live_mesh_client, None
        if client is not None:
            client.close()
        self._refresh_live_mesh_status()

    def _refresh_live_mesh_status(self):
        if not hasattr(self, "live_mesh_status"):
            return
        running = self._live_mesh_client is not None
        if not running:
            status = "Stopped"
        elif self._live_mesh_snapshot_error:
            status = f"Snapshot failed: {self._live_mesh_snapshot_error}"
        elif self._live_mesh_build_busy:
            status = "Preparing scene snapshot in background…"
        elif self._live_mesh_build_timer.isActive() or self._live_mesh_manual_pending:
            status = "Scene update queued…"
        else:
            status = self._live_mesh_client.status
        self.live_mesh_status.setText(status)
        self.live_mesh_start_button.setEnabled(not running)
        self.live_mesh_send_button.setEnabled(running)
        self.live_mesh_stop_button.setEnabled(running)

    @staticmethod
    def _notice_label(message: str):
        label = QLabel(message)
        label.setWordWrap(True)
        label.setStyleSheet("color: #9fb4bd; padding: 6px")
        return label

    def _build_alice_panel(self):
        self.alice_panel = QWidget()
        layout = QVBoxLayout(self.alice_panel)
        title = QLabel("ChatGPT workspace: not connected")
        title.setStyleSheet("color: #ffca8a; font-weight: bold")
        title.setWordWrap(True)
        self.alice_connection_status = title
        layout.addWidget(title)
        explanation = QLabel(
            "Continue with ChatGPT to authorize an account and workspace using Nexus Studio's existing browser sign-in. "
            "The standalone app keeps tokens in Windows-protected storage and never falls back to separately billed API usage. "
            "Manual API setup remains a separate, optional provider and is not enabled here."
        )
        explanation.setWordWrap(True)
        self.alice_connection_explanation = explanation
        layout.addWidget(explanation)
        account_row = QHBoxLayout()
        self.alice_account_button = QPushButton("ChatGPT Account Settings…")
        self.alice_account_button.clicked.connect(self.show_alice_account_settings)
        account_row.addWidget(self.alice_account_button)
        layout.addLayout(account_row)
        provider_row = QHBoxLayout()
        provider_row.addWidget(QLabel("Provider"))
        self.alice_provider_select = QComboBox()
        self.alice_provider_select.addItem("ChatGPT workspace", self._chatgpt_provider.provider_id)
        self.alice_provider_select.currentIndexChanged.connect(self._alice_provider_selected)
        provider_row.addWidget(self.alice_provider_select, 1)
        layout.addLayout(provider_row)
        self.alice_conversation = QTextBrowser()
        self.alice_conversation.setOpenExternalLinks(False)
        self.alice_conversation.setPlainText(
            "Sign in to your ChatGPT account and authorize the intended workspace to start a conversation. "
            "Account and workspace selection are available in ChatGPT Account Settings."
        )
        layout.addWidget(self.alice_conversation, 1)
        self.alice_composer = QPlainTextEdit()
        self.alice_composer.setPlaceholderText("Message Alice after connecting ChatGPT…")
        self.alice_composer.setMaximumHeight(100)
        layout.addWidget(self.alice_composer)
        controls = QHBoxLayout()
        self.alice_send_button = QPushButton("Send")
        self.alice_send_button.setEnabled(False)
        self.alice_send_button.clicked.connect(self.send_alice_message)
        controls.addWidget(self.alice_send_button)
        self.alice_stop_button = QPushButton("Stop")
        self.alice_stop_button.setEnabled(False)
        self.alice_stop_button.clicked.connect(self.stop_alice_request)
        controls.addWidget(self.alice_stop_button)
        self.alice_apply_button = QPushButton("Review and Apply Scene Change…")
        self.alice_apply_button.setEnabled(False)
        self.alice_apply_button.clicked.connect(self.apply_alice_proposal)
        controls.addWidget(self.alice_apply_button)
        self.alice_approval_label = QLabel("Proposed scene actions require review and approval.")
        self.alice_approval_label.setWordWrap(True)
        layout.addLayout(controls)
        layout.addWidget(self.alice_approval_label)
        layout.addStretch(1)
        self.alice_dock = self._dock("Alice", self.alice_panel, Qt.DockWidgetArea.RightDockWidgetArea)
        self.tabifyDockWidget(self.command_dock, self.alice_dock)
        self.command_dock.raise_()
        self.alice_dock.setMinimumHeight(150)
        self.refresh_alice_provider_status()

    def refresh_alice_provider_status(self):
        current_id = self.alice_service.selected_provider_id
        blocker = QSignalBlocker(self.alice_provider_select)
        self.alice_provider_select.clear()
        providers = self.alice_service.provider_statuses()
        if not providers:
            self.alice_provider_select.addItem("No provider configured", None)
        else:
            self.alice_provider_select.addItem("Select provider", None)
            for state in providers:
                suffix = "Connected" if state.connected else "Not connected"
                self.alice_provider_select.addItem(f"{state.display_name} — {suffix}", state.provider_id)
            index = self.alice_provider_select.findData(current_id)
            self.alice_provider_select.setCurrentIndex(index if index >= 0 else 0)
        del blocker
        status = self.alice_service.status()
        if status is None:
            self.alice_connection_status.setText("ChatGPT workspace: not connected")
            self.alice_send_button.setEnabled(False)
            self.alice_connection_status.setVisible(True)
            self.alice_connection_explanation.setVisible(True)
        else:
            self.alice_connection_status.setText(f"{status.display_name}: {status.detail}")
            self.alice_send_button.setEnabled(status.connected and self._alice_request_worker is None)
            self.alice_connection_status.setVisible(not status.connected)
            self.alice_connection_explanation.setVisible(not status.connected)

    def show_alice_account_settings(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Alice — ChatGPT Account and Workspace")
        dialog.resize(560, 260)
        outer = QVBoxLayout(dialog)
        status = QLabel(self._chatgpt_provider.status().detail)
        status.setWordWrap(True)
        outer.addWidget(status)
        outer.addWidget(QLabel(
            "Continue with ChatGPT opens the system browser. Choose the account and workspace there, "
            "then authorize Nexus Studio. Adding another account keeps existing profiles available."
        ))
        accounts = QComboBox()
        try:
            active, profiles = self._chatgpt_provider.accounts()
            for account_id, email, plan_allowed in profiles:
                marker = " • plan authorized" if plan_allowed else " • plan permission not granted"
                accounts.addItem(f"{email}{marker}", account_id)
            index = accounts.findData(active)
            if index >= 0:
                accounts.setCurrentIndex(index)
        except Exception as exc:
            status.setText(redact_error(exc))
        outer.addWidget(accounts)
        buttons = QHBoxLayout()
        continue_button = QPushButton("Continue with ChatGPT")
        add_button = QPushButton("Add account / workspace")
        select_button = QPushButton("Use selected account")
        signout_button = QPushButton("Sign out")
        cancel_auth_button = QPushButton("Cancel sign-in")
        cancel_auth_button.setEnabled(False)
        close_button = QPushButton("Close")
        for button in (continue_button, add_button, select_button, signout_button,
                       cancel_auth_button, close_button):
            buttons.addWidget(button)
        outer.addLayout(buttons)

        def select_account():
            account_id = accounts.currentData()
            if account_id:
                try:
                    self._chatgpt_provider.select_account(account_id)
                    status.setText(self._chatgpt_provider.status().detail)
                    self.refresh_alice_provider_status()
                except Exception as exc:
                    status.setText(redact_error(exc))

        continue_button.clicked.connect(lambda: self._start_alice_auth_action("signin", dialog, status))
        add_button.clicked.connect(lambda: self._start_alice_auth_action("add_account", dialog, status))
        signout_button.clicked.connect(lambda: self._start_alice_auth_action("signout", dialog, status))
        cancel_auth_button.clicked.connect(self.cancel_alice_auth_action)
        select_button.clicked.connect(select_account)
        close_button.clicked.connect(dialog.accept)
        dialog.finished.connect(lambda _result: setattr(self, "_alice_auth_dialog", None))
        self._alice_auth_dialog = dialog
        self._alice_auth_cancel_button = cancel_auth_button
        dialog.exec()

    def _start_alice_auth_action(self, action: str, dialog: QDialog, status_label: QLabel):
        if self._alice_auth_worker is not None:
            return
        self._alice_auth_dialog = dialog
        self._alice_auth_status = status_label
        self._alice_auth_cancel_event = threading.Event()
        status_label.setText("Waiting for ChatGPT authorization…" if action != "signout" else "Signing out…")
        for button in dialog.findChildren(QPushButton):
            button.setEnabled(False)
        if action in {"signin", "add_account"}:
            self._alice_auth_cancel_button.setEnabled(True)
        worker = _AliceAuthWorker(action, self._chatgpt_provider,
                                  self._alice_auth_cancel_event, self._alice_auth_completed)
        self._alice_auth_worker = worker
        self._alice_pool.start(worker)

    def cancel_alice_auth_action(self):
        if self._alice_auth_cancel_event is not None:
            self._alice_auth_cancel_event.set()
            if self._alice_auth_status is not None:
                self._alice_auth_status.setText("Cancelling ChatGPT sign-in…")
            self._alice_auth_cancel_button.setEnabled(False)

    @Slot(str, object, object)
    def _alice_auth_completed(self, action: str, result, error):
        self._alice_auth_worker = None
        self._alice_auth_cancel_event = None
        dialog, status = self._alice_auth_dialog, self._alice_auth_status
        self._alice_auth_status = None
        if status is not None:
            status.setText(redact_error(error) if error else str(result))
        if dialog is not None:
            for button in dialog.findChildren(QPushButton):
                button.setEnabled(True)
            self._alice_auth_cancel_button.setEnabled(False)
        self.refresh_alice_provider_status()
        if dialog is not None and not error and action in {"signin", "add_account"}:
            combo = dialog.findChild(QComboBox)
            if combo is not None:
                combo.clear()
                try:
                    active, profiles = self._chatgpt_provider.accounts()
                    for account_id, email, plan_allowed in profiles:
                        marker = " • plan authorized" if plan_allowed else " • plan permission not granted"
                        combo.addItem(f"{email}{marker}", account_id)
                    combo.setCurrentIndex(max(0, combo.findData(active)))
                except Exception:
                    pass
        if not error:
            self._append_alice_message("Alice status", str(result))

    def _alice_provider_selected(self, index: int):
        provider_id = self.alice_provider_select.itemData(index)
        if provider_id != self.alice_service.selected_provider_id:
            if self._alice_cancel_event is not None:
                self._alice_cancel_event.set()
            self._alice_pending_proposal = None
            self.alice_apply_button.setEnabled(False)
        try:
            self.alice_service.select_provider(provider_id)
        except AliceError as exc:
            self._append_alice_message("System", str(exc))
        self.refresh_alice_provider_status()

    def _append_alice_message(self, speaker: str, text: str):
        self.alice_conversation.append(f"<b>{speaker}</b><br>{text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace(chr(10), '<br>')}<br>")

    def send_alice_message(self):
        if self._alice_request_worker is not None:
            return
        prompt = self.alice_composer.toPlainText().strip()
        try:
            status = self.alice_service.status()
            if status is None or not status.connected:
                raise AliceError("No connected provider is selected. No request was sent.")
            api_billing_consent = False
            if status.billing_mode == "separate_api":
                if not self.settings.value(
                        "standalone/alice_allow_separate_api_billing", False, type=bool):
                    raise AliceError(
                        "Separately billed API use is disabled. Enable it in Preferences > Alice & AI "
                        "before selecting a manual API provider. No request was sent."
                    )
                answer = QMessageBox.question(
                    self,
                    "Confirm separately billed API request",
                    "This request will use a manually selected API provider and may incur separate charges. "
                    "Send this request?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                    QMessageBox.StandardButton.Cancel,
                )
                if answer != QMessageBox.StandardButton.Yes:
                    return
                api_billing_consent = True
            self.alice_cancel_event = threading.Event()
            worker = _AliceRequestWorker(
                self.alice_service, prompt, self.alice_cancel_event,
                api_billing_consent,
                self._alice_request_completed,
                self.engine, self.engine.generation,
            )
        except AliceError as exc:
            self._append_alice_message("Alice status", str(exc))
            return
        self._append_alice_message("You", prompt)
        self.alice_composer.clear()
        self._alice_pending_proposal = None
        self.alice_apply_button.setEnabled(False)
        self._alice_pending_generation = self.engine.generation
        self._alice_request_worker = worker
        self.alice_send_button.setEnabled(False)
        self.alice_stop_button.setEnabled(True)
        self.alice_connection_status.setText(f"{status.display_name}: working…")
        self._alice_pool.start(worker)

    def stop_alice_request(self):
        if self._alice_cancel_event is not None:
            self._alice_cancel_event.set()
            self.alice_connection_status.setText("Stopping Alice request…")
            self.alice_stop_button.setEnabled(False)

    def _alice_request_completed(self, worker, proposal, error):
        if worker is not self._alice_request_worker:
            return
        cancelled = self._alice_cancel_event is not None and self._alice_cancel_event.is_set()
        stale = (
            worker.engine is not self.engine
            or worker.generation != self.engine.generation
            or worker.provider_id != self.alice_service.selected_provider_id
        )
        self._alice_request_worker = None
        self._alice_cancel_event = None
        self.alice_stop_button.setEnabled(False)
        if cancelled:
            self._append_alice_message("Alice status", "Request cancelled; no scene changes were applied.")
        elif stale:
            self._append_alice_message("Alice status", "Project or scene changed while Alice was working; response discarded.")
        elif error:
            self._append_alice_message("Alice error", redact_error(error))
        else:
            self._append_alice_message("Alice", proposal.text)
            self._alice_pending_proposal = proposal if proposal.actions else None
            if proposal.actions:
                self._alice_pending_generation = worker.generation
                names = ", ".join(request.operation_id for request in proposal.actions)
                self.alice_approval_label.setText(f"Proposed actions: {names}. Review before applying.")
                self.alice_apply_button.setEnabled(True)
        self.refresh_alice_provider_status()

    def apply_alice_proposal(self):
        proposal = self._alice_pending_proposal
        if proposal is None or self._alice_pending_generation is None:
            return
        names = ", ".join(request.operation_id for request in proposal.actions)
        answer = QMessageBox.question(
            self, "Review Alice's proposal", f"Apply these validated scene operations?\n\n{names}",
            QMessageBox.StandardButton.Apply | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Apply:
            self._alice_pending_proposal = None
            self.alice_apply_button.setEnabled(False)
            self.alice_approval_label.setText("Proposal declined. The scene was not changed.")
            return
        try:
            results = self.alice_service.apply_proposal(
                self.engine, proposal, approved=True,
                expected_generation=self._alice_pending_generation,
            )
            self._alice_pending_proposal = None
            self.alice_apply_button.setEnabled(False)
            self.mark_dirty()
            self.refresh_scene()
            self._append_alice_message("Alice status", f"Applied {len(results)} operation(s). One undo restores the prior scene.")
        except Exception as exc:
            self._append_alice_message("Alice error", redact_error(exc))

    def _build_quick_access_toolbar(self):
        toolbar = QToolBar("Quick Access")
        toolbar.setObjectName("NexusQuickAccessToolbar")
        toolbar.setMovable(False)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, toolbar)
        toolbar.addAction(self._undo_action())
        toolbar.addAction(self._redo_action())
        toolbar.addSeparator()
        for mode, label in (("select", "Select"), ("move", "Move"),
                            ("rotate", "Rotate"), ("scale", "Scale")):
            action = QAction(label, self)
            action.setCheckable(True)
            action.setChecked(mode == "select")
            action.setToolTip({
                "select": "Select objects in the active viewport",
                "move": "Drag a move gizmo handle in the active viewport",
                "rotate": "Drag a rotation gizmo ring in the active viewport",
                "scale": "Drag a scale gizmo handle in the active viewport",
            }[mode])
            action.triggered.connect(lambda checked=False, selected=mode: self._set_transform_tool(selected))
            toolbar.addAction(action)
            self._quick_tool_actions[mode] = action
        toolbar.addSeparator()
        frame_selected = QAction("Frame Selected", self)
        frame_selected.setToolTip("Center and zoom the active view around selected objects")
        frame_selected.triggered.connect(self.frame_selected)
        toolbar.addAction(frame_selected)
        frame_all = QAction("Frame All", self)
        frame_all.setToolTip("Center and zoom the active view around all scene objects")
        frame_all.triggered.connect(self.frame_all)
        toolbar.addAction(frame_all)
        toolbar.addSeparator()
        knife = QAction("Knife Cut", self)
        knife.setToolTip("Cut the selected polygon across two opposite perimeter edges")
        knife.triggered.connect(self.knife_cut_selected_face)
        toolbar.addAction(knife)
        loop = QAction("Loop Cut", self)
        loop.setToolTip("Insert a quad loop from the currently selected edge")
        loop.triggered.connect(self.insert_loop_cut)
        toolbar.addAction(loop)
        toolbar.addSeparator()
        self.snap_toggle = QCheckBox("Snap")
        self.snap_toggle.setToolTip("Snap Move Handle translations to the world-space increment")
        toolbar.addWidget(self.snap_toggle)
        self.snap_spacing = self._number(0.25, 0.0001, 100_000.0)
        self.snap_spacing.setPrefix("m ")
        self.snap_spacing.setMaximumWidth(88)
        self.snap_spacing.setToolTip("World-space move increment in meters")
        toolbar.addWidget(self.snap_spacing)
        toolbar.addSeparator()
        toolbar.addWidget(QLabel("Shading"))
        self.shading = QComboBox()
        for label, value in (("Solid", "solid"), ("Wireframe", "wireframe"),
                             ("Material Color", "material")):
            self.shading.addItem(label, value)
        self.shading.setToolTip("Viewport shading for the active modeling view")
        self.shading.currentIndexChanged.connect(self.change_shading)
        self.shading.setMaximumWidth(150)
        toolbar.addWidget(self.shading)
        self.display_menu_button = QToolButton()
        self.display_menu_button.setText("Display ▾")
        self.display_menu_button.setToolTip("Viewport shading, grid, overlays and object visibility")
        self.display_menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.display_menu = QMenu(self.display_menu_button)
        self.grid_display_action = self.display_menu.addAction("Show Grid")
        self.grid_display_action.setCheckable(True)
        self.grid_display_action.toggled.connect(self._set_grid_visible)
        self.overlay_display_action = self.display_menu.addAction("Show Selection Overlays")
        self.overlay_display_action.setCheckable(True)
        self.overlay_display_action.toggled.connect(self._set_overlays_visible)
        self.display_menu.addSeparator()
        self.display_menu.addAction("Hide Selected Objects", lambda: self.set_selected_hidden(True))
        self.display_menu.addAction("Isolate Selected Objects", self.isolate_selected_objects)
        self.display_menu.addAction("Unhide All Objects", lambda: self._run("unhide_all", {}))
        self.display_menu_button.setMenu(self.display_menu)
        toolbar.addWidget(self.display_menu_button)
        self.quick_access_toolbar = toolbar


    def _focus_transform_control(self, key: str):
        self.command_tabs.setCurrentIndex(1)
        fields = self.transform_fields.get(key, ())
        if fields:
            fields[0].setFocus(Qt.FocusReason.ShortcutFocusReason)
            fields[0].selectAll()

    def _set_tool_mode(self, mode: str, active_action: QAction, other_action: QAction):
        # Compatibility wrapper for older UI callbacks.
        self._set_transform_tool(mode)

    def _transform_tool_changed(self, index: int):
        mode = self.transform_tool.itemData(index)
        if mode:
            self._sync_transform_tool_actions(mode)
            if mode != "select" and self.selection_mode.currentData() != "object":
                self.selection_mode.setCurrentIndex(0)
            for canvas in self._canvases.values():
                canvas.update()

    def _sync_transform_tool_actions(self, mode: str):
        for action_mode, action in getattr(self, "_quick_tool_actions", {}).items():
            blocker = QSignalBlocker(action)
            action.setChecked(action_mode == mode)
            del blocker

    def _set_transform_tool(self, mode: str):
        index = self.transform_tool.findData(mode)
        if index < 0:
            return
        self.transform_tool.setCurrentIndex(index)
        self._sync_transform_tool_actions(mode)
        self._schedule_session_save()
        if mode != "select" and self.selection_mode.currentData() != "object":
            self.selection_mode.setCurrentIndex(0)
        for canvas in self._canvases.values():
            canvas.update()

    def _build_menus(self):
        file_menu = self.menuBar().addMenu("File")
        self.file_actions = {}
        for key, label, shortcut, callback in (
            ("new", "New Project", "Ctrl+N", self.new_project),
            ("open", "Open Project…", "Ctrl+O", self.open_project),
            ("save", "Save Project", "Ctrl+S", self.save_project),
            ("save_as", "Save Project As…", "Ctrl+Shift+S", self.save_project_as),
        ):
            action = QAction(label, self)
            action.setShortcut(shortcut)
            action.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
            action.triggered.connect(callback)
            self.file_actions[key] = action
            file_menu.addAction(action)
        self.recent_projects_menu = file_menu.addMenu("Open Recent")
        self._refresh_recent_projects_menu()
        recovery_action = file_menu.addAction("Restore Automatic Recovery…")
        recovery_action.triggered.connect(self.recover_automatic_snapshot)
        export_source_action = file_menu.addAction("Export Preserved Original Source…")
        export_source_action.setToolTip("Write an imported original file retained in this .nexus project")
        export_source_action.triggered.connect(self.export_preserved_source)
        file_menu.addSeparator()
        for label, callback in (("Import Model…", self.import_model),
                                ("Export OpenSim COLLADA (.dae)…", lambda: self.export_model("dae")),
                                ("Export OBJ…", lambda: self.export_model("obj")),
                                ("Export STL…", lambda: self.export_model("stl"))):
            action = QAction(label, self)
            action.triggered.connect(callback)
            file_menu.addAction(action)
        file_menu.addSeparator()
        quit_action = QAction("Exit", self)
        quit_action.triggered.connect(self.close)
        file_menu.addAction(quit_action)
        edit_menu = self.menuBar().addMenu("Edit")
        edit_menu.addAction(self._undo_action())
        edit_menu.addAction(self._redo_action())
        edit_menu.addSeparator()
        preferences_action = edit_menu.addAction("Preferences…")
        preferences_action.triggered.connect(self.show_preferences)
        view_menu = self.menuBar().addMenu("View")
        for dock in self._docks.values():
            if dock is not self.command_dock:
                view_menu.addAction(dock.toggleViewAction())
        view_menu.addSeparator()
        reset_workspace = view_menu.addAction("Reset Workspace")
        reset_workspace.setToolTip("Restore the default panel arrangement and a usable window size")
        reset_workspace.triggered.connect(self.reset_workspace)
        help_menu = self.menuBar().addMenu("Help")
        about_action = help_menu.addAction("About Nexus Studio…")
        about_action.triggered.connect(self.show_about_dialog)

    def _recent_project_paths(self) -> list[str]:
        raw = self.settings.value("standalone/recent_projects", [])
        if isinstance(raw, str):
            raw = [raw] if raw else []
        if not isinstance(raw, (list, tuple)):
            return []
        result = []
        seen = set()
        for item in raw:
            if not isinstance(item, str) or not item.strip():
                continue
            path = str(Path(item).expanduser().resolve(strict=False))
            key = os.path.normcase(path)
            if key not in seen:
                result.append(path)
                seen.add(key)
            limit = int(self.settings.value("standalone/recent_project_limit", _MAX_RECENT_PROJECTS))
            if len(result) >= min(20, max(1, limit)):
                break
        return result

    def _remember_recent_project(self, path: str | Path):
        resolved = str(Path(path).expanduser().resolve(strict=False))
        key = os.path.normcase(resolved)
        recent = [item for item in self._recent_project_paths()
                  if os.path.normcase(item) != key]
        limit = int(self.settings.value("standalone/recent_project_limit", _MAX_RECENT_PROJECTS))
        self.settings.setValue("standalone/recent_projects", [resolved, *recent][:min(20, max(1, limit))])
        self.settings.setValue("standalone/last_project_directory", str(Path(resolved).parent))
        self.settings.sync()
        self._refresh_recent_projects_menu()

    def _refresh_recent_projects_menu(self):
        menu = getattr(self, "recent_projects_menu", None)
        if menu is None:
            return
        menu.clear()
        paths = self._recent_project_paths()
        if not paths:
            empty = menu.addAction("No Recent Projects")
            empty.setEnabled(False)
        else:
            for path in paths:
                project = Path(path)
                missing = not project.is_file()
                suffix = "  (Missing; select to remove)" if missing else ""
                action = menu.addAction(f"{project.name}  |  {project.parent}{suffix}")
                action.setToolTip(path)
                action.setData(path)
                action.setEnabled(True)
                action.triggered.connect(lambda _checked=False, target=path: self._open_recent_project(target))
        menu.addSeparator()
        clear = menu.addAction("Clear Recent Projects")
        clear.setEnabled(bool(paths))
        clear.triggered.connect(self._clear_recent_projects)

    def _clear_recent_projects(self):
        self.settings.remove("standalone/recent_projects")
        self.settings.sync()
        self._refresh_recent_projects_menu()

    def _dialog_start_path(self, default_name: str = "") -> str:
        if self.project_path is not None and self.project_path.parent.is_dir():
            return str(self.project_path.parent / default_name) if default_name else str(self.project_path.parent)
        saved = str(self.settings.value("standalone/last_project_directory", "") or "")
        directory = Path(saved).expanduser() if saved else Path.home()
        if not directory.is_dir():
            directory = Path.home()
        return str(directory / default_name) if default_name else str(directory)

    def _open_recent_project(self, path: str):
        project = Path(path)
        if not project.is_file():
            self._clear_missing_recent_project(path)
            self.report_error(f"Recent project could not be found and was removed from the list:\n{path}")
            return False
        return self._open_project_path(project)

    def _clear_missing_recent_project(self, path: str):
        key = os.path.normcase(str(Path(path).resolve(strict=False)))
        recent = [item for item in self._recent_project_paths()
                  if os.path.normcase(item) != key]
        self.settings.setValue("standalone/recent_projects", recent)
        self.settings.sync()
        self._refresh_recent_projects_menu()

    def _configure_recovery_timer(self):
        timer = getattr(self, "_auto_recovery_timer", None)
        if timer is None:
            return
        enabled = self.settings.value("standalone/auto_recovery_enabled", True, type=bool)
        if not enabled:
            timer.stop()
            return
        interval = int(self.settings.value("standalone/auto_recovery_interval_minutes", 5))
        timer.setInterval(min(60, max(1, interval)) * 60 * 1000)
        if not timer.isActive():
            timer.start()

    def _create_auto_recovery_snapshot(self):
        if (not self.dirty or self._auto_recovery_busy or self._read_only_assets
                or self._live_mesh_build_busy):
            return
        try:
            # Capture a detached owner-thread snapshot; archive compression, integrity
            # work, and disk writes are performed by the recovery worker.
            payload = {
                "scene_data": self.scene.to_dict(),
                "viewport_data": self.layout.to_dict(),
                "display_unit": self.display_unit,
                "assets": dict(self._project_assets),
                "media_types": dict(self._project_media_types),
                "source_documents": tuple(self._source_documents),
                "project_name": self.project_path.stem if self.project_path else "Untitled",
                "project_id": self.project_id,
                "created_at": self.created_at,
                "source_project_path": str(self.project_path) if self.project_path else None,
            }
            self.auto_recovery_store.retention = int(
                self.settings.value("standalone/auto_recovery_retention", 5)
            )
            worker = _AutoRecoveryWorker(
                self.auto_recovery_store, payload, self._auto_recovery_completed
            )
            self._auto_recovery_worker = worker
            self._auto_recovery_busy = True
            self._auto_recovery_pool.start(worker)
            self.statusBar().showMessage("Capturing an automatic recovery snapshot…")
        except (ValueError, TypeError, OSError) as exc:
            self.statusBar().showMessage(f"Automatic recovery could not capture this scene: {exc}", 10000)

    @Slot(object, object)
    def _auto_recovery_completed(self, entry, error):
        self._auto_recovery_busy = False
        self._auto_recovery_worker = None
        if error:
            self.statusBar().showMessage(f"Automatic recovery snapshot failed: {error}", 12000)
        else:
            self.statusBar().showMessage(
                f"Automatic recovery snapshot saved: {entry.display_name}", 6000
            )

    def recover_automatic_snapshot(self):
        entries = self.auto_recovery_store.entries()
        if not entries:
            QMessageBox.information(self, "Automatic Recovery", "No automatic recovery snapshots are available.")
            return
        labels = [f"{entry.display_name}  [{index + 1}]" for index, entry in enumerate(entries)]
        selected, accepted = QInputDialog.getItem(
            self, "Restore Automatic Recovery", "Choose a verified recovery snapshot:", labels, 0, False
        )
        if not accepted:
            return
        try:
            entry = entries[labels.index(selected)]
        except ValueError:
            return
        source = Path(entry.source_project_path) if entry.source_project_path else None
        restore_path = source if source is not None and source.is_file() else None
        self._open_project_path(
            entry.snapshot_path,
            resulting_path=restore_path,
            dirty_after_load=True,
            add_recent=restore_path is not None,
        )

    def reset_workspace(self):
        self.restoreState(self._default_workspace_state, 1)
        self.resize(1500, 940)
        self._ensure_window_visible()
        self._schedule_session_save()

    def show_preferences(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Nexus Studio Preferences")
        dialog.resize(500, 360)
        outer = QVBoxLayout(dialog)
        pages = QTabWidget(dialog)

        general = QWidget(dialog)
        general_form = QFormLayout(general)
        default_units = QComboBox(general)
        for label, unit in (("Meters (m)", "m"), ("Centimeters (cm)", "cm"), ("Inches (in)", "in")):
            default_units.addItem(label, unit)
        default_units.setCurrentIndex(default_units.findData(
            self.settings.value("standalone/default_display_unit", "m")
        ))
        recent_limit = QSpinBox(general)
        recent_limit.setRange(1, 20)
        recent_limit.setSuffix(" projects")
        recent_limit.setValue(int(self.settings.value("standalone/recent_project_limit", 10)))
        general_form.addRow("Default display units", default_units)
        general_form.addRow("Recent project history", recent_limit)
        general_form.addRow(self._notice_label("Nexus Midnight remains the application theme."))
        pages.addTab(general, "General")

        recovery = QWidget(dialog)
        recovery_form = QFormLayout(recovery)
        recovery_enabled = QCheckBox("Create automatic recovery snapshots", recovery)
        recovery_enabled.setChecked(self.settings.value("standalone/auto_recovery_enabled", True, type=bool))
        recovery_interval = QSpinBox(recovery)
        recovery_interval.setRange(1, 60)
        recovery_interval.setSuffix(" minutes")
        recovery_interval.setValue(int(self.settings.value("standalone/auto_recovery_interval_minutes", 5)))
        recovery_retention = QSpinBox(recovery)
        recovery_retention.setRange(1, 20)
        recovery_retention.setSuffix(" snapshots")
        recovery_retention.setValue(int(self.settings.value("standalone/auto_recovery_retention", 5)))
        recovery_form.addRow(recovery_enabled)
        recovery_form.addRow("Snapshot interval", recovery_interval)
        recovery_form.addRow("Maximum retained snapshots", recovery_retention)
        pages.addTab(recovery, "Projects & Recovery")

        alice = QWidget(dialog)
        alice_form = QFormLayout(alice)
        alice_api_billing = QCheckBox(
            "Allow separately billed usage from a manually selected API provider", alice
        )
        alice_api_billing.setChecked(self.settings.value(
            "standalone/alice_allow_separate_api_billing", False, type=bool
        ))
        alice_form.addRow(alice_api_billing)
        alice_form.addRow(self._notice_label(
            "Off by default. This applies only after you explicitly configure and select a manual API provider. "
            "It never changes the ChatGPT workspace provider or enables automatic fallback. No manual API provider is connected yet."
        ))
        pages.addTab(alice, "Alice & AI")
        outer.addWidget(pages, 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            parent=dialog,
        )
        apply_button = buttons.addButton("Apply", QDialogButtonBox.ButtonRole.ApplyRole)
        defaults_button = buttons.addButton("Restore Defaults", QDialogButtonBox.ButtonRole.ResetRole)

        def apply_changes():
            self.settings.setValue("standalone/default_display_unit", default_units.currentData())
            self.settings.setValue("standalone/recent_project_limit", recent_limit.value())
            self.settings.setValue("standalone/auto_recovery_enabled", recovery_enabled.isChecked())
            self.settings.setValue("standalone/auto_recovery_interval_minutes", recovery_interval.value())
            self.settings.setValue("standalone/auto_recovery_retention", recovery_retention.value())
            self.settings.setValue("standalone/alice_allow_separate_api_billing", alice_api_billing.isChecked())
            self.settings.sync()
            self._refresh_recent_projects_menu()
            selected_unit = self.units_combo.findData(default_units.currentData())
            if selected_unit >= 0 and selected_unit != self.units_combo.currentIndex():
                self.units_combo.setCurrentIndex(selected_unit)
            self._configure_recovery_timer()

        def restore_defaults():
            default_units.setCurrentIndex(default_units.findData(PREFERENCE_DEFAULTS["standalone/default_display_unit"]))
            recent_limit.setValue(PREFERENCE_DEFAULTS["standalone/recent_project_limit"])
            recovery_enabled.setChecked(PREFERENCE_DEFAULTS["standalone/auto_recovery_enabled"])
            recovery_interval.setValue(PREFERENCE_DEFAULTS["standalone/auto_recovery_interval_minutes"])
            recovery_retention.setValue(PREFERENCE_DEFAULTS["standalone/auto_recovery_retention"])
            alice_api_billing.setChecked(PREFERENCE_DEFAULTS["standalone/alice_allow_separate_api_billing"])

        apply_button.clicked.connect(apply_changes)
        defaults_button.clicked.connect(restore_defaults)
        buttons.accepted.connect(lambda: (apply_changes(), dialog.accept()))
        buttons.rejected.connect(dialog.reject)
        outer.addWidget(buttons)
        dialog.exec()

    def show_about_dialog(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("About Nexus Studio")
        dialog.setWindowIcon(self.windowIcon())
        dialog.resize(680, 520)
        layout = QVBoxLayout(dialog)
        heading = QLabel("Nexus Studio — 3D Modeling")
        heading.setStyleSheet("font-size: 18px; font-weight: 700; color: #53c8ba")
        layout.addWidget(heading)
        docs_root = Path(__file__).resolve().parents[1]
        build_info = {}
        build_info_path = docs_root / "nexus-build-info.json"
        if build_info_path.is_file():
            try:
                loaded_info = json.loads(build_info_path.read_text(encoding="utf-8"))
                if isinstance(loaded_info, dict):
                    build_info = loaded_info
            except (OSError, ValueError):
                pass
        commit = os.environ.get("NEXUS_BUILD_COMMIT") or build_info.get(
            "source_revision", "Not embedded in this development build"
        )
        build_date = os.environ.get("NEXUS_BUILD_DATE") or build_info.get("build_date", "Not embedded")
        details = (
            f"Standalone development build\nVersion {__version__}\n"
            f"Source revision: {commit}\nBuild date: {build_date}\n"
            f"Platform: {platform.platform()}\nPython: {platform.python_version()}\n"
            f"Qt: {qVersion()}\n\n"
            f"Persistent log folder: {self.log_directory}\n"
            "Local logs rotate at 2 MiB with three backups and omit scene contents and credentials.\n\n"
            "Nexus Studio owns this standalone scene, viewport, modeling and .nexus project implementation.\n"
            "Developed by Aurora Systems. Imagine it. Create it. Bring it to life."
        )
        detail_view = QTextBrowser(dialog)
        detail_view.setPlainText(details)
        detail_view.setOpenExternalLinks(False)
        tabs = QTabWidget(dialog)
        tabs.addTab(detail_view, "Application")
        for label, filename in (("README", "README.md"),
                                ("Standalone Guide", "NEXUS_STANDALONE_FOUNDATION.md")):
            browser = QTextBrowser(dialog)
            document = docs_root / filename
            browser.setPlainText(document.read_text(encoding="utf-8", errors="replace")
                                 if document.is_file() else f"{filename} is not included with this runtime.")
            tabs.addTab(browser, label)
        license_browser = QTextBrowser(dialog)
        license_parts = []
        for filename in ("COPYING", "doc/license/GPL-license.txt", "release/license/license.md"):
            document = docs_root / filename
            if document.is_file():
                license_parts.append(f"===== {filename} =====\n" +
                                     document.read_text(encoding="utf-8", errors="replace"))
        license_browser.setPlainText("\n\n".join(license_parts) or
                                     "License acknowledgments are not included with this runtime.")
        tabs.insertTab(1, license_browser, "Licenses")
        layout.addWidget(tabs, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, parent=dialog)
        copy = buttons.addButton("Copy Application Info", QDialogButtonBox.ButtonRole.ActionRole)
        copy.clicked.connect(lambda: QApplication.clipboard().setText(details))
        open_logs = buttons.addButton("Open Log Folder", QDialogButtonBox.ButtonRole.ActionRole)
        open_logs.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.log_directory))))
        buttons.rejected.connect(dialog.reject)
        buttons.accepted.connect(dialog.accept)
        layout.addWidget(buttons)
        dialog.exec()

    def _undo_action(self):
        if not hasattr(self, "_undo_menu_action"):
            self._undo_menu_action = QAction("Undo", self)
            self._undo_menu_action.setShortcut("Ctrl+Z")
            self._undo_menu_action.triggered.connect(self.undo)
        return self._undo_menu_action

    def _redo_action(self):
        if not hasattr(self, "_redo_menu_action"):
            self._redo_menu_action = QAction("Redo", self)
            self._redo_menu_action.setShortcut("Ctrl+Shift+Z")
            self._redo_menu_action.triggered.connect(self.redo)
        return self._redo_menu_action

    def refresh_viewports(self):
        while self.viewport_grid.count():
            self.viewport_grid.takeAt(0)
        visible = set(self.layout.visible_viewport_ids)
        if self.layout.maximized_viewport_id is not None:
            ids = visible
            placements = {next(iter(ids)): (0, 0)}
        else:
            placements = {self.layout.viewports[index].viewport_id: position
                          for index, position in zip((0, 1, 2, 3), ((0, 0), (0, 1), (1, 0), (1, 1)))
                          if self.layout.viewports[index].viewport_id in visible}
        for viewport_id, canvas in self._canvases.items():
            canvas.hide()
            if viewport_id in placements:
                self.viewport_grid.addWidget(canvas, *placements[viewport_id])
                canvas.show()
                canvas.update()
        self.mark_dirty()
        self.update_status()
        self._sync_display_controls()
        self._sync_active_view_control()

    def _sync_active_view_control(self):
        if not hasattr(self, "active_view_combo"):
            return
        active = next((state for state in self.layout.viewports
                       if state.viewport_id == self.layout.active_viewport_id), None)
        if active is None:
            return
        blocker = QSignalBlocker(self.active_view_combo)
        self.active_view_combo.setCurrentIndex(self.active_view_combo.findData(active.view_type))
        del blocker

    def _set_active_view_type(self, index: int):
        view_type = self.active_view_combo.itemData(index)
        active = next((state for state in self.layout.viewports
                       if state.viewport_id == self.layout.active_viewport_id), None)
        if active is None or view_type not in {"top", "bottom", "front", "back", "left", "right", "perspective"}:
            return
        if active.view_type == view_type:
            return
        active.view_type = view_type
        active.projection = "perspective" if view_type == "perspective" else "orthographic"
        active.validate()
        self.mark_dirty()
        self.update_status()
        for canvas in self._canvases.values():
            canvas.update()

    def _move_handle_position(self, canvas: ViewportCanvas):
        object_id = self.scene.active_object_id
        if object_id not in self.scene.objects:
            return None
        world_origin = object_world_origin(self.scene, object_id)
        projected = project_world_point(
            canvas.state, max(1, canvas.width()), max(1, canvas.height()), world_origin,
        )
        return projected[0] if projected is not None else None

    def _transform_gizmo(self, canvas: ViewportCanvas):
        object_id = self.scene.active_object_id
        if object_id not in self.scene.objects:
            return None, ()
        origin = object_world_origin(self.scene, object_id)
        projected = project_world_point(
            canvas.state, max(1, canvas.width()), max(1, canvas.height()), origin,
        )
        if projected is None:
            return None, ()
        center = projected[0]
        axes = []
        for axis in object_world_axes(self.scene, object_id):
            point = tuple(origin[index] + axis[index] for index in range(3))
            axis_projection = project_world_point(
                canvas.state, max(1, canvas.width()), max(1, canvas.height()), point,
            )
            if axis_projection is None:
                axes.append((None, axis, (0.0, 0.0), 0.0))
                continue
            delta = (axis_projection[0][0] - center[0], axis_projection[0][1] - center[1])
            pixels_per_unit = math.hypot(*delta)
            if pixels_per_unit <= 0.15:
                axes.append((None, axis, delta, pixels_per_unit))
                continue
            screen_axis = (delta[0] / pixels_per_unit, delta[1] / pixels_per_unit)
            endpoint = (center[0] + screen_axis[0] * 64.0,
                        center[1] + screen_axis[1] * 64.0)
            axes.append((endpoint, axis, screen_axis, pixels_per_unit))
        return center, tuple(axes)

    def _rotation_gizmo_rings(self, canvas: ViewportCanvas):
        object_id = self.scene.active_object_id
        if object_id not in self.scene.objects:
            return ()
        origin = object_world_origin(self.scene, object_id)
        basis = object_world_axes(self.scene, object_id)
        center_projection = project_world_point(
            canvas.state, max(1, canvas.width()), max(1, canvas.height()), origin,
        )
        if center_projection is None:
            return ()
        center = center_projection[0]
        projected_basis = []
        for axis in basis:
            projection = project_world_point(
                canvas.state, max(1, canvas.width()), max(1, canvas.height()),
                tuple(origin[i] + axis[i] for i in range(3)),
            )
            projected_basis.append(None if projection is None else
                                   (projection[0][0] - center[0], projection[0][1] - center[1]))
        rings = []
        for axis_index in range(3):
            # Cyclic basis order gives the right-handed local rotation direction.
            other = [(axis_index + 1) % 3, (axis_index + 2) % 3]
            vectors = [projected_basis[index] for index in other]
            lengths = [math.hypot(*vector) for vector in vectors if vector is not None]
            if not lengths or max(lengths) <= 0.15:
                rings.append(())
                continue
            world_radius = 46.0 / (sum(lengths) / len(lengths))
            points = []
            for step in range(65):
                angle = step * math.tau / 64
                point = tuple(origin[i] + world_radius * (
                    math.cos(angle) * basis[other[0]][i] + math.sin(angle) * basis[other[1]][i]
                ) for i in range(3))
                projection = project_world_point(
                    canvas.state, max(1, canvas.width()), max(1, canvas.height()), point,
                )
                if projection is None:
                    points = []
                    break
                points.append(projection[0])
            rings.append(tuple(points))
        return tuple(rings)

    def _begin_transform_drag(self, canvas: ViewportCanvas, point: QPointF) -> bool:
        tool = self.transform_tool.currentData()
        if (tool not in {"move", "rotate", "scale"} or self.selection_mode.currentData() != "object"
                or self.scene.active_object_id not in self.scene.selected_object_ids):
            return False
        object_id = self.scene.active_object_id
        object_ids = self._selected_transform_roots()
        if any(target in self.scene.protected_components for target in object_ids):
            self.statusBar().showMessage("A selected object is protected; transform cancelled.", 3500)
            return False
        center, axes = self._transform_gizmo(canvas)
        if center is None:
            return False
        center_distance = math.hypot(point.x() - center[0], point.y() - center[1])
        axis_index = None
        if tool == "rotate":
            candidates = []
            for index, ring in enumerate(self._rotation_gizmo_rings(canvas)):
                if not ring:
                    continue
                distance = min(
                    _distance_to_segment(point.x(), point.y(), *ring[i], *ring[i + 1])
                    for i in range(len(ring) - 1)
                )
                candidates.append((distance, index))
            if not candidates:
                return False
            error, axis_index = min(candidates)
            if error > 8.0:
                return False
        elif tool == "move" and center_distance <= 11.0:
            axis_index = None  # free move in the current view plane
        elif tool == "scale" and center_distance <= 10.0:
            axis_index = -1  # uniform scale
        else:
            distances = []
            for index, (endpoint, _axis, _screen_axis, _pixels) in enumerate(axes):
                if endpoint is not None:
                    distances.append((math.hypot(point.x() - endpoint[0], point.y() - endpoint[1]), index))
            if not distances:
                return False
            distance, axis_index = min(distances)
            if distance > 12.0:
                return False
        if tool == "rotate":
            start_angle = math.atan2(point.y() - center[1], point.x() - center[0])
            ring = self._rotation_gizmo_rings(canvas)[axis_index]
            first = (ring[0][0] - center[0], ring[0][1] - center[1])
            second = (ring[1][0] - center[0], ring[1][1] - center[1])
            ring_orientation = 1.0 if first[0] * second[1] - first[1] * second[0] >= 0 else -1.0
        else:
            start_angle = 0.0
            ring_orientation = 1.0
        self._move_drag = {
            "object_id": object_id,
            "object_ids": object_ids,
            "viewport_id": canvas.state.viewport_id,
            "tool": tool,
            "axis_index": axis_index,
            "start": point,
            "center": center,
            "origin": object_world_origin(self.scene, object_id),
            "axes": axes,
            "start_angle": start_angle,
            "last_pointer_angle": start_angle,
            "accumulated_angle": 0.0,
            "ring_orientation": ring_orientation,
            "original_states": {
                target: (self.scene.objects[target].position, self.scene.objects[target].rotation_degrees,
                         self.scene.objects[target].scale)
                for target in object_ids
            },
            "dirty_before": self.dirty,
            "previewed": False,
        }
        return True

    def _selected_transform_roots(self):
        """Return selected objects without descendants of selected parents."""
        selected = set(self.scene.selected_object_ids)
        roots = []
        for object_id in self.scene.objects:
            if object_id not in selected:
                continue
            parent_id = self.scene.objects[object_id].parent_id
            visited = set()
            nested = False
            while parent_id is not None and parent_id not in visited:
                visited.add(parent_id)
                if parent_id in selected:
                    nested = True
                    break
                parent = self.scene.objects.get(parent_id)
                parent_id = parent.parent_id if parent else None
            if not nested:
                roots.append(object_id)
        return roots

    # Kept for older integrations that called the first move-only gizmo helper.
    def _begin_move_drag(self, canvas: ViewportCanvas, point: QPointF) -> bool:
        return self._begin_transform_drag(canvas, point)

    def _finish_transform_drag(self, canvas: ViewportCanvas, point: QPointF):
        drag = self._move_drag
        self._move_drag = None
        if drag is None or canvas.state.viewport_id != drag["viewport_id"]:
            if drag is not None:
                self._restore_transform_drag(drag)
            return
        start = drag["start"]
        if math.hypot(point.x() - start.x(), point.y() - start.y()) < 2.0:
            self._restore_transform_drag(drag)
            self._refresh_transform_preview()
            return
        try:
            self._accumulate_rotation_drag(drag, point)
            operation_id, parameters = self._transform_operation(drag, canvas, point)
            self._restore_transform_drag(drag)
            if parameters is not None:
                self._run_transform_batch(operation_id, parameters)
        except (ValueError, KeyError) as exc:
            self._restore_transform_drag(drag)
            self.report_error(str(exc))
        self._refresh_transform_preview()

    def _run_transform_batch(self, operation_id: str, parameters: dict):
        if not self._ensure_editable():
            return
        object_ids = parameters.pop("object_ids")
        requests = [OperationRequest(operation_id, {**parameters, "object_id": object_id})
                    for object_id in object_ids]
        try:
            self.engine.execute_batch(requests)
            self.mark_dirty()
            self.refresh_scene()
            self.statusBar().showMessage(f"Transformed {len(object_ids)} object(s)", 3000)
        except (ValueError, KeyError, IndexError, OSError) as exc:
            self.report_error(str(exc))

    def _transform_operation(self, drag, canvas: ViewportCanvas, point: QPointF):
        dx, dy = point.x() - drag["start"].x(), point.y() - drag["start"].y()
        tool, axis_index = drag["tool"], drag["axis_index"]
        object_id = drag["object_id"]
        if tool == "move":
            if axis_index is None:
                delta = viewport_drag_delta(
                    canvas.state, max(1, canvas.width()), max(1, canvas.height()), drag["origin"], dx, dy,
                )
            else:
                _endpoint, axis, screen_axis, pixels_per_unit = drag["axes"][axis_index]
                scalar = (dx * screen_axis[0] + dy * screen_axis[1]) / pixels_per_unit
                delta = tuple(value * scalar for value in axis)
            if self.snap_toggle.isChecked():
                step = self.snap_spacing.value()
                delta = tuple(round((drag["origin"][axis] + value) / step) * step
                              - drag["origin"][axis] for axis, value in enumerate(delta))
            if not any(abs(value) > 1e-12 for value in delta):
                return "move_object_world", None
            return "move_object_world", {"object_ids": drag["object_ids"], "delta": delta}
        if tool == "rotate":
            delta_angle = drag["accumulated_angle"]
            if abs(delta_angle) < 1e-6:
                return "rotate_object", None
            delta = tuple(delta_angle if i == axis_index else 0.0 for i in range(3))
            return "rotate_object", {"object_ids": drag["object_ids"], "delta_degrees": delta}
        if axis_index == -1:
            exponent = max(-4.0, min(4.0, (dx - dy) / 180.0))
            factors = (math.exp(exponent),) * 3
        else:
            _endpoint, _axis, screen_axis, _pixels = drag["axes"][axis_index]
            exponent = max(-4.0, min(4.0, (dx * screen_axis[0] + dy * screen_axis[1]) / 100.0))
            factors = tuple(math.exp(exponent) if i == axis_index else 1.0 for i in range(3))
        if all(abs(value - 1.0) < 1e-8 for value in factors):
            return "scale_object", None
        return "scale_object", {"object_ids": drag["object_ids"], "factors": factors}

    def _restore_transform_drag(self, drag):
        for object_id, state in drag["original_states"].items():
            obj = self.scene.objects.get(object_id)
            if obj is not None:
                obj.position, obj.rotation_degrees, obj.scale = state
        self.dirty = drag["dirty_before"]
        self._update_window_title()

    def _preview_transform_drag(self, canvas: ViewportCanvas, point: QPointF):
        drag = self._move_drag
        if drag is None or canvas.state.viewport_id != drag["viewport_id"]:
            return
        try:
            self._accumulate_rotation_drag(drag, point)
            operation_id, parameters = self._transform_operation(drag, canvas, point)
            self._restore_transform_drag(drag)
            if parameters is not None:
                for object_id in drag["object_ids"]:
                    if operation_id == "move_object_world":
                        translate_object_world(self.scene, object_id, parameters["delta"])
                    elif operation_id == "rotate_object":
                        self.scene.rotate_object(object_id, parameters["delta_degrees"])
                    else:
                        self.scene.scale_object(object_id, parameters["factors"])
            drag["previewed"] = parameters is not None
            self.dirty = True
            self._update_window_title()
            self._scene_generation += 1
            for viewport in self._canvases.values():
                viewport.update()
        except (ValueError, KeyError) as exc:
            self._cancel_transform_drag(canvas)
            self.report_error(str(exc))

    @staticmethod
    def _accumulate_rotation_drag(drag, point: QPointF):
        if drag["tool"] != "rotate":
            return
        angle = math.atan2(point.y() - drag["center"][1], point.x() - drag["center"][0])
        delta = (angle - drag["last_pointer_angle"] + math.pi) % math.tau - math.pi
        drag["accumulated_angle"] += math.degrees(delta) * drag["ring_orientation"]
        drag["last_pointer_angle"] = angle

    def _cancel_transform_drag(self, canvas: ViewportCanvas | None = None):
        drag = self._move_drag
        self._move_drag = None
        if drag is None:
            return
        self._restore_transform_drag(drag)
        self._refresh_transform_preview()

    def _refresh_transform_preview(self):
        self._scene_generation += 1
        for canvas in self._canvases.values():
            canvas.update()

    def _finish_move_drag(self, canvas: ViewportCanvas, point: QPointF):
        return self._finish_transform_drag(canvas, point)

    def select_objects_in_rect(self, canvas: ViewportCanvas, rectangle: QRectF, additive: bool):
        left, right = sorted((rectangle.left(), rectangle.right()))
        top, bottom = sorted((rectangle.top(), rectangle.bottom()))
        hits = []
        try:
            projected_objects = projected_object_rects(
                self.scene, canvas.state, max(1, canvas.width()), max(1, canvas.height()),
            )
            for object_id, projected in projected_objects.items():
                x0, y0, x1, y1 = projected
                if x1 >= left and x0 <= right and y1 >= top and y0 <= bottom:
                    hits.append(object_id)
        except (ValueError, KeyError) as exc:
            self.report_error(str(exc))
            return
        selected = list(self.scene.selected_object_ids) if additive else []
        selected.extend(object_id for object_id in hits if object_id not in selected)
        active = self.scene.active_object_id if self.scene.active_object_id in selected else (
            hits[-1] if hits else (selected[-1] if selected else None)
        )
        self.scene.set_object_selection(selected, active)
        self.mark_dirty()
        self.refresh_scene()

    def select_components_in_rect(self, canvas: ViewportCanvas, rectangle: QRectF, additive: bool):
        mode = self.selection_mode.currentData()
        object_id = self.scene.component_object_id or self.scene.active_object_id
        if mode not in {"vertex", "edge", "face"} or object_id not in self.scene.objects:
            self.report_error("Select a mesh object and choose Vertex, Edge, or Polygon / Face mode first.")
            return
        try:
            hits = projected_components_in_rect(
                self.scene, canvas.state, max(1, canvas.width()), max(1, canvas.height()),
                object_id, mode,
                (rectangle.left(), rectangle.top(), rectangle.right(), rectangle.bottom()),
            )
            if additive and self.scene.component_object_id == object_id and self.scene.selection_mode == mode:
                current = {
                    "vertex": self.scene.selected_vertex_indices,
                    "edge": self.scene.selected_edges,
                    "face": self.scene.selected_face_indices,
                }[mode]
                combined = list(current)
                combined.extend(item for item in hits if item not in combined)
            else:
                combined = hits
            self.scene.set_component_selection(object_id, mode, combined)
        except (ValueError, KeyError) as exc:
            self.report_error(str(exc))
            return
        self.mark_dirty()
        self.refresh_scene()

    def frame_selected(self):
        hidden = hidden_object_ids(self.scene)
        ids = [item for item in self.scene.selected_object_ids
               if item in self.scene.objects and item not in hidden]
        if not ids:
            return
        try:
            bounds = [object_bounds(self.scene, item) for item in ids]
        except (ValueError, KeyError) as exc:
            self.report_error(str(exc))
            return
        minima = tuple(min(box[0][axis] for box in bounds) for axis in range(3))
        maxima = tuple(max(box[1][axis] for box in bounds) for axis in range(3))
        active_view = next((view for view in self.layout.viewports
                            if view.viewport_id == self.layout.active_viewport_id), None)
        if active_view is None:
            return
        active_view.target = tuple((minima[axis] + maxima[axis]) * 0.5 for axis in range(3))
        largest_dimension = max(maxima[axis] - minima[axis] for axis in range(3))
        active_view.distance = max(0.05, largest_dimension * 2.4)
        self.mark_dirty()
        canvas = self._canvases.get(active_view.viewport_id)
        if canvas is not None:
            canvas.update()

    def set_view_count(self, count: int):
        self.layout.set_visible_count(count)
        self.refresh_viewports()

    def maximize_active(self):
        if self.layout.maximized_viewport_id:
            self.layout.restore_layout()
        else:
            self.layout.maximize()
        self.refresh_viewports()

    def restore_layout(self):
        self.layout.restore_layout()
        self.refresh_viewports()

    def refresh_scene(self):
        if self._suspend_refresh:
            return
        self._cancel_weight_occlusion_preparation("scene changed")
        if self._weight_stroke is not None:
            self._finish_weight_stroke(cancel=True)
        self._scene_generation += 1
        self._suspend_refresh = True
        blocker = QSignalBlocker(self.explorer)
        self.explorer.clear()
        items = {}
        effectively_hidden = hidden_object_ids(self.scene)
        for obj in self.scene.objects.values():
            item = QTreeWidgetItem([obj.name])
            item.setData(0, Qt.ItemDataRole.UserRole, obj.id)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(0, Qt.CheckState.Unchecked if obj.id in effectively_hidden else Qt.CheckState.Checked)
            if obj.id in effectively_hidden and not obj.hidden:
                item.setToolTip(0, "Hidden because an ancestor object is hidden")
            items[obj.id] = item
            item.setSelected(obj.id in self.scene.selected_object_ids)
            if obj.id in self.scene.protected_components:
                item.setText(0, f"{obj.name}  [Protected]")
        for obj in self.scene.objects.values():
            parent_item = items.get(obj.parent_id, self.explorer.invisibleRootItem())
            parent_item.addChild(items[obj.id])
        self.explorer.expandAll()
        del blocker
        active = self.scene.objects.get(self.scene.active_object_id)
        self.object_name.setText(active.name if active else "")
        mode = self.scene.selection_mode if self.scene.selection_mode in ("object", "vertex", "edge", "face") else "object"
        mode_blocker = QSignalBlocker(self.selection_mode)
        self.selection_mode.setCurrentIndex(self.selection_mode.findData(mode))
        del mode_blocker
        if active:
            for label, values in (("Position (m)", tuple(value / self._unit_to_meters(self.display_unit) for value in active.position)),
                                  ("Rotation (°)", active.rotation_degrees), ("Scale", active.scale)):
                for field, value in zip(self.transform_fields[label], values):
                    field.setValue(value)
            self.face_index.setRange(0, max(0, len(active.mesh.faces) - 1))
            if self.scene.selection_mode == "face" and self.scene.selected_face_indices:
                self.face_index.setValue(self.scene.selected_face_indices[0])
        self._refresh_modifier_controls(active)
        self._sync_display_controls()
        self._refresh_uv_controls(active)
        self._refresh_material_controls(active)
        self._refresh_selection_set_controls()
        self._refresh_rig_controls()
        self._refresh_animation_controls()
        for canvas in self._canvases.values():
            canvas.update()
        if hasattr(self, "uv_canvas"):
            self.uv_canvas.update()
        self._suspend_refresh = False
        self.update_status()
        if getattr(self, "live_mesh_auto", None) is not None and self.live_mesh_auto.isChecked():
            self._request_live_mesh_snapshot()

    def _refresh_uv_controls(self, active):
        if not hasattr(self, "uv_map_select"):
            return
        blocker = QSignalBlocker(self.uv_map_select)
        self.uv_map_select.clear()
        if active is not None:
            for map_name in active.mesh.uv_maps:
                self.uv_map_select.addItem(map_name, map_name)
            if active.mesh.active_uv_map:
                self.uv_map_select.setCurrentIndex(self.uv_map_select.findData(active.mesh.active_uv_map))
        self.uv_map_select.setEnabled(active is not None and self.uv_map_select.count() > 0)
        del blocker
        if hasattr(self, "uv_info"):
            if active is None:
                self.uv_info.setText("UV Map: select a mesh object to inspect its mapping.")
            elif not active.mesh.uv_maps:
                self.uv_info.setText(
                    "UV Map: none. Choose a projection in UV / Materials, then create a map before assigning image textures."
                )
            else:
                map_name = active.mesh.active_uv_map or next(iter(active.mesh.uv_maps))
                faces = active.mesh.uv_maps.get(map_name, [])
                corners = sum(len(face) for face in faces)
                mapped_faces = sum(bool(face) for face in faces)
                self.uv_info.setText(
                    f"Active UV Map: {map_name}  |  {mapped_faces:,}/{len(active.mesh.faces):,} polygons  "
                    f"|  {corners:,} UV corners"
                )

    def _refresh_material_controls(self, active):
        if not hasattr(self, "material_select"):
            return
        previous_material_id = self.material_select.currentData()
        blocker = QSignalBlocker(self.material_select)
        self.material_select.clear()
        self.material_select.addItem("(No material)", None)
        for material in self.scene.materials.values():
            self.material_select.addItem(material.name, material.id)
        active_material_ids = ({active.material_id} | set(active.mesh.face_material_ids)) if active else set()
        preferred = previous_material_id if previous_material_id in active_material_ids else (
            active.material_id if active else None
        )
        index = self.material_select.findData(preferred) if preferred else 0
        self.material_select.setCurrentIndex(max(0, index))
        del blocker
        self._refresh_material_swatch()
        self._refresh_diffuse_texture_status()

    def _refresh_material_swatch(self):
        if not hasattr(self, "material_color_swatch"):
            return
        material = self.scene.materials.get(self.material_select.currentData())
        if material is not None:
            red, green, blue, alpha = material.diffuse_color
            self.material_color_swatch.setText(f"{material.name}  ·  diffuse color")
            self.material_color_swatch.setStyleSheet(
                f"background: rgba({round(red * 255)}, {round(green * 255)}, "
                f"{round(blue * 255)}, {round(alpha * 255)}); color: #f5f8fa; border: 1px solid #52636c;"
            )
        else:
            self.material_color_swatch.setText("No material selected")
            self.material_color_swatch.setStyleSheet("background: #17232c; color: #b9c7ce;")

    def _material_picker_changed(self, *_args):
        self._refresh_material_swatch()
        self._refresh_diffuse_texture_status()

    def set_uv_editor_tool(self, mode: str):
        self.uv_canvas.set_tool(mode)
        if hasattr(self, "uv_tool_buttons") and mode in self.uv_tool_buttons:
            self.uv_tool_buttons[mode].setChecked(True)
        help_text = {
            "select": "Click UV polygons; Shift-click adds or removes. Drag a selected corner for precise edits.",
            "move": "Drag selected UVs; the teal and vertical handles show the U and V axes.",
            "rotate": "Drag around the UV selection center to rotate the selected UVs.",
            "scale": "Drag toward or away from the UV selection center to scale uniformly.",
        }
        self.uv_transform_status.setText(help_text[mode])

    def _refresh_diffuse_texture_status(self, *_args):
        if hasattr(self, "material_map_role") and hasattr(self, "uv_map_role"):
            role = self.material_map_role.currentData()
            uv_index = self.uv_map_role.findData(role)
            if uv_index >= 0 and uv_index != self.uv_map_role.currentIndex():
                blocker = QSignalBlocker(self.uv_map_role)
                self.uv_map_role.setCurrentIndex(uv_index)
                del blocker
        if hasattr(self, "diffuse_texture_status"):
            material = self.scene.materials.get(self.material_select.currentData())
            role = self.material_map_role.currentData() if hasattr(self, "material_map_role") else "diffuse"
            role = role or "diffuse"
            roles = ("diffuse", "bump", "normal", "specular", "alpha")
            lines = []
            for map_role in roles:
                asset_id = material.texture_maps.get(map_role) if material else None
                state = ("MISSING asset" if asset_id not in self._project_assets else "assigned") if asset_id else "none"
                lines.append(f"{map_role.title()}: {state}" + (f" ({asset_id[:20]})" if asset_id else ""))
            asset_id = material.texture_maps.get(role) if material else None
            if asset_id and asset_id not in self._project_assets:
                lines.append(f"ERROR: selected {role} image is missing from the project assets.")
            active = self.active_object()
            if role == "diffuse" and asset_id and active and not active.mesh.uv_maps:
                lines.append("No UV map exists on the active object; choose a projection above and create a map to place this image.")
            lines.append(
                "Viewport preview: diffuse images only; GPU is preferred, and CPU fallback uses a bounded software preview."
            )
            lines.append("UV editor inspects the selected map as a raw image; this is not map shading.")
            lines.append("OBJ/MTL imports and exports all five roles. COLLADA import/export currently supports diffuse only.")
            self.diffuse_texture_status.setText("\n".join(lines))
        if hasattr(self, "uv_canvas"):
            self.uv_canvas.update()

    def _sync_uv_map_role(self, index: int):
        if hasattr(self, "material_map_role") and hasattr(self, "uv_map_role"):
            role = self.uv_map_role.itemData(index)
            material_index = self.material_map_role.findData(role)
            if material_index >= 0 and material_index != self.material_map_role.currentIndex():
                self.material_map_role.setCurrentIndex(material_index)

    def _refresh_selection_set_controls(self):
        if not hasattr(self, "selection_set_combo"):
            return
        current = self.selection_set_combo.currentData()
        blocker = QSignalBlocker(self.selection_set_combo)
        self.selection_set_combo.clear()
        for name in sorted(self.scene.selection_sets, key=str.casefold):
            self.selection_set_combo.addItem(name, name)
        if current is not None:
            index = self.selection_set_combo.findData(current)
            if index >= 0:
                self.selection_set_combo.setCurrentIndex(index)
        del blocker

    def save_selection_set(self):
        name = self.selection_set_name.text().strip()
        if not name:
            self.report_error("Enter a name for this selection set.")
            return
        self._run("save_selection_set", {"name": name})

    def create_selection_set_for_object(self, object_id: str):
        obj = self.scene.objects.get(object_id)
        if obj is None:
            return
        if object_id not in self.scene.selected_object_ids or self.scene.selection_mode != "object":
            self.scene.set_active(object_id)
            self.mark_dirty()
            self.refresh_scene()
        name, accepted = QInputDialog.getText(
            self, "Create Selection Set", "Selection set name:", text=obj.name,
        )
        if accepted and name.strip():
            self._run("save_selection_set", {"name": name.strip()})

    def apply_selection_set(self):
        name = self.selection_set_combo.currentData()
        if name is None:
            self.report_error("Choose a saved selection set first.")
            return
        self._run("apply_selection_set", {"name": name})

    def delete_selection_set(self):
        name = self.selection_set_combo.currentData()
        if name is None:
            self.report_error("Choose a saved selection set first.")
            return
        self._run("delete_selection_set", {"name": name})

    def invert_selection(self):
        self._run("invert_selection", {})

    def _scene_tree_selection_changed(self):
        if self._suspend_refresh:
            return
        ids = [item.data(0, Qt.ItemDataRole.UserRole) for item in self.explorer.selectedItems()]
        current = self.explorer.currentItem()
        current_id = current.data(0, Qt.ItemDataRole.UserRole) if current is not None else None
        active = current_id if current_id in ids else (ids[-1] if ids else None)
        self.scene.set_object_selection(ids, active)
        self.mark_dirty()
        self.refresh_scene()

    def _scene_explorer_item_changed(self, item, _column: int):
        object_id = item.data(0, Qt.ItemDataRole.UserRole)
        if object_id not in self.scene.objects:
            return
        hidden = item.checkState(0) != Qt.CheckState.Checked
        if hidden:
            targets = [object_id]
        else:
            targets = [object_id]
            parent_id = self.scene.objects[object_id].parent_id
            while parent_id is not None:
                targets.append(parent_id)
                parent_id = self.scene.objects[parent_id].parent_id
        if any(self.scene.objects[target].hidden != hidden for target in targets):
            self._run("set_objects_hidden", {"object_ids": targets, "hidden": hidden})

    def set_selected_hidden(self, hidden: bool):
        object_ids = [item for item in self.scene.selected_object_ids if item in self.scene.objects]
        if not object_ids:
            self.report_error("Select one or more objects first.")
            return
        self._run("set_objects_hidden", {"object_ids": object_ids, "hidden": hidden})

    def isolate_selected_objects(self):
        object_ids = [item for item in self.scene.selected_object_ids if item in self.scene.objects]
        if not object_ids:
            self.report_error("Select one or more objects to isolate.")
            return
        self._run("isolate_objects", {"object_ids": object_ids})

    def _set_selection_mode(self, index: int):
        mode = self.selection_mode.itemData(index)
        if self.scene.selection_mode != mode:
            active = self.active_object()
            if mode == "object":
                ids = self.scene.selected_object_ids
                active_id = self.scene.active_object_id
                self.scene.set_object_selection(ids, active_id)
            elif active is not None:
                self.scene.set_component_selection(active.id, mode, [])
            else:
                blocker = QSignalBlocker(self.selection_mode)
                self.selection_mode.setCurrentIndex(self.selection_mode.findData("object"))
                del blocker
                self.report_error("Select a mesh object before switching to component selection.")
                return
            self.mark_dirty()
            self.refresh_scene()

    def set_component_edit_mode(self, mode: str, object_id: str | None = None):
        if mode not in {"vertex", "edge", "face"}:
            self.report_error("Choose vertex, edge, or polygon editing mode.")
            return
        if object_id is not None and object_id in self.scene.objects:
            self.scene.set_active(object_id)
            self.mark_dirty()
            self.refresh_scene()
        if self.active_object() is None:
            self.report_error("Select a mesh object before entering component edit mode.")
            return
        self.command_tabs.setCurrentIndex(1)
        if hasattr(self, "modify_scroll"):
            self.modify_scroll.verticalScrollBar().setValue(0)
        self.selection_mode.setCurrentIndex(self.selection_mode.findData(mode))
        self.statusBar().showMessage(
            {"vertex": "Editable Mesh: Vertex mode", "edge": "Editable Mesh: Edge mode",
             "face": "Editable Poly: Polygon mode"}[mode], 3500,
        )

    def _rename_object_by_id(self, object_id: str):
        obj = self.scene.objects.get(object_id)
        if obj is None:
            return
        name, accepted = QInputDialog.getText(self, "Rename Object", "Object name:", text=obj.name)
        if accepted and name.strip():
            self._run("rename_object", {"object_id": object_id, "name": name.strip()})

    def delete_object_by_id(self, object_id: str):
        obj = self.scene.objects.get(object_id)
        if obj is None:
            return
        if QMessageBox.question(self, "Delete Object", f"Delete {obj.name!r}?") == QMessageBox.StandardButton.Yes:
            self._run("delete_object", {"object_id": object_id})

    def object_context_menu(self, object_id: str) -> QMenu:
        """Create bounded native edit actions for one scene object."""
        menu = QMenu(self)
        obj = self.scene.objects.get(object_id)
        if obj is None:
            return menu
        mesh = menu.addAction("Edit as Editable Mesh (Vertex Level)")
        mesh.setToolTip("Nexus stores geometry as an editable mesh; enter vertex-level editing.")
        mesh.triggered.connect(lambda: self.set_component_edit_mode("vertex", object_id))
        poly = menu.addAction("Edit as Editable Poly (Polygon Level)")
        poly.setToolTip("Keep polygon boundaries and enter polygon-level editing.")
        poly.triggered.connect(lambda: self.set_component_edit_mode("face", object_id))
        menu.addAction("Edit Vertices", lambda: self.set_component_edit_mode("vertex", object_id))
        menu.addAction("Edit Edges", lambda: self.set_component_edit_mode("edge", object_id))
        menu.addAction("Edit Polygons / Faces", lambda: self.set_component_edit_mode("face", object_id))
        menu.addAction("UV Mapping…", lambda: self._open_uv_editor_for_object(object_id))
        menu.addSeparator()
        menu.addAction("Save as Selection Set…", lambda: self.create_selection_set_for_object(object_id))
        menu.addAction("Hide Object", lambda: self._run("set_objects_hidden", {
            "object_ids": [object_id], "hidden": True,
        }))
        menu.addAction("Isolate This Object", lambda: self._run("isolate_objects", {
            "object_ids": [object_id],
        }))
        menu.addAction("Unhide All Objects", lambda: self._run("unhide_all", {}))
        menu.addSeparator()
        menu.addAction("Rename…", lambda: self._rename_object_by_id(object_id))
        menu.addAction("Duplicate", lambda: self._duplicate_object_by_id(object_id))
        delete = menu.addAction("Delete Object", lambda: self.delete_object_by_id(object_id))
        delete.setEnabled(object_id not in self.scene.protected_components)
        if any(item.parent_id == object_id for item in self.scene.objects.values()):
            delete.setToolTip("Unparent or delete child objects before deleting this parent.")
        return menu

    def _duplicate_object_by_id(self, object_id: str):
        obj = self.scene.objects.get(object_id)
        if obj is not None:
            self._run("duplicate_object", {
                "object_id": object_id, "name": f"{obj.name} Copy", "offset": (1.0, 0.0, 0.0),
            })

    def _open_uv_editor_for_object(self, object_id: str):
        obj = self.scene.objects.get(object_id)
        if obj is None:
            return
        self.scene.set_active(object_id)
        self.mark_dirty()
        self.refresh_scene()
        self.open_uv_editor()

    def _scene_explorer_context_menu(self, position):
        item = self.explorer.itemAt(position)
        if item is None:
            return
        object_id = item.data(0, Qt.ItemDataRole.UserRole)
        if object_id not in self.scene.objects:
            return
        if self.scene.active_object_id != object_id:
            self.scene.set_active(object_id)
            self.mark_dirty()
            self.refresh_scene()
        self.object_context_menu(object_id).exec(self.explorer.mapToGlobal(position))

    def show_viewport_context_menu(self, canvas: ViewportCanvas, position):
        try:
            object_id = pick_scene(
                self.scene, canvas.state, max(1, canvas.width()), max(1, canvas.height()),
                position.x(), position.y(), "object", validate_scene=False,
            )
        except (ValueError, KeyError) as exc:
            self.report_error(str(exc))
            return
        if object_id is None:
            active_id = self.scene.active_object_id
            if active_id not in self.scene.selected_object_ids:
                return
            object_id = active_id
        if self.scene.active_object_id != object_id or self.scene.selection_mode != "object":
            self.scene.set_active(object_id)
            self.mark_dirty()
            self.refresh_scene()
        self.object_context_menu(object_id).exec(canvas.mapToGlobal(position))

    def create_planar_uv(self):
        obj = self.active_object()
        if obj is None:
            self.report_error("Select a mesh object first.")
            return
        name = self.uv_map_name.text().strip()
        if name:
            self._run("create_planar_uv_map", {
                "object_id": obj.id, "map_name": name, "axis": self.uv_axis.currentData(),
                "projection": self.uv_projection.currentData() or "planar",
            })

    def set_active_uv_map_from_ui(self, _index: int = -1):
        obj = self.active_object()
        map_name = self.uv_map_select.currentData()
        if obj is not None and map_name is not None and obj.mesh.active_uv_map != map_name:
            self._run("set_active_uv_map", {"object_id": obj.id, "map_name": map_name})

    def apply_uv_transform(self):
        obj = self.active_object()
        map_name = self.uv_map_select.currentData()
        if obj is None or map_name is None:
            self.report_error("Select an object with a UV map first.")
            return
        self._run("transform_uv_map", {
            "object_id": obj.id,
            "map_name": map_name,
            "scale": tuple(field.value() for field in self.uv_scale),
            "rotation_degrees": self.uv_rotation.value(),
            "offset": tuple(field.value() for field in self.uv_offset),
        })

    def apply_selected_uv_transform(self):
        selection = self._selected_faces(require_disconnected=False)
        if selection is None:
            return
        obj, face_indices = selection
        map_name = self.uv_map_select.currentData()
        if map_name is None:
            self.report_error("Create or select a UV map first.")
            return
        self._run("transform_uv_faces", {
            "object_id": obj.id, "map_name": map_name, "face_indices": face_indices,
            "scale": tuple(field.value() for field in self.uv_scale),
            "rotation_degrees": self.uv_rotation.value(),
            "offset": tuple(field.value() for field in self.uv_offset),
        })

    def set_uv_diffuse_preview(self, enabled: bool):
        self.uv_canvas.show_diffuse_texture = bool(enabled)
        self.uv_canvas.update()

    def select_uv_islands(self):
        obj = self.active_object()
        face_indices = sorted(self.uv_canvas.selected_uv_faces)
        if not face_indices:
            selection = self._selected_faces(require_disconnected=False)
            if selection is None:
                return
            obj, face_indices = selection
        if obj is None:
            return
        map_name = self.uv_map_select.currentData()
        if map_name is None:
            self.report_error("Create or select a UV map first.")
            return
        result = self._run("select_uv_islands", {
            "object_id": obj.id, "map_name": map_name, "face_indices": face_indices,
        })
        if result is not None:
            self.uv_canvas.selected_uv_faces = set(result.details["face_indices"])
            self.uv_canvas.update()
            self.statusBar().showMessage(
                f"Selected {result.details['selected_faces']} faces across UV island(s)", 5000
            )

    def pack_uv_islands(self):
        obj = self.active_object()
        face_indices = sorted(self.uv_canvas.selected_uv_faces)
        if not face_indices:
            selection = self._selected_faces(require_disconnected=False)
            if selection is None:
                return
            obj, face_indices = selection
        if obj is None:
            return
        map_name = self.uv_map_select.currentData()
        if map_name is None:
            self.report_error("Create or select a UV map first.")
            return
        result = self._run("pack_uv_islands", {
            "object_id": obj.id, "map_name": map_name, "face_indices": face_indices,
            "padding": self.uv_padding.value(), "allow_rotation": self.uv_allow_rotation.isChecked(),
        })
        if result is not None:
            self.statusBar().showMessage(
                f"Packed {result.details['island_count']} UV islands "
                f"({len(result.details['face_indices'])} faces, "
                f"{result.details['rotated_islands']} rotated)", 5000
            )

    def open_uv_editor(self):
        self.uv_dock.show()
        self.uv_dock.raise_()
        self.uv_canvas.update()

    def create_assign_material(self):
        obj = self.active_object()
        if obj is None:
            self.report_error("Select an object before creating a material.")
            return
        name = self.material_name.text().strip() or f"{obj.name} Material"
        material = self._run("create_material", {
            "name": name,
            "diffuse_color": (0.45, 0.28, 0.13, 1.0),
        })
        if material is None:
            return
        assigned = self._run("assign_material", {
            "object_id": obj.id,
            "material_id": material.details["material_id"],
        })
        if assigned is None:
            self.undo()

    def create_assign_fabric(self):
        obj = self.active_object()
        if obj is None:
            self.report_error("Select a mesh object before assigning a fabric preset.")
            return
        preset = self.fabric_preset.currentData()
        if not isinstance(preset, tuple) or len(preset) != 2:
            self.report_error("Choose a fabric preset first.")
            return
        key, base_hex = preset
        base = QColor(base_hex)
        image = QImage(128, 128, QImage.Format.Format_RGB32)
        image.fill(base)
        painter = QPainter(image)
        # A small seamless cross-weave gives the preset a visible textile
        # grain while keeping the asset compact and self-contained.
        for y in range(0, 128, 8):
            painter.setPen(QPen(base.darker(118), 2))
            painter.drawLine(0, y, 127, y)
            painter.setPen(QPen(base.lighter(128), 2))
            painter.drawLine(0, y + 2, 127, y + 2)
        for x in range(0, 128, 8):
            for row, y in enumerate(range(0, 128, 8)):
                start = y + (0 if (row + x // 8) % 2 else 4)
                painter.setPen(QPen(base.darker(112), 2))
                painter.drawLine(x, start, x, min(start + 4, 127))
                painter.setPen(QPen(base.lighter(120), 1))
                painter.drawLine(x + 2, start, x + 2, min(start + 4, 127))
        painter.end()
        buffer = QBuffer()
        if not buffer.open(QIODevice.OpenModeFlag.WriteOnly) or not image.save(buffer, "PNG"):
            self.report_error("Could not generate the woven fabric texture.")
            return
        payload = bytes(buffer.data())
        asset_id = f"sha256:{hashlib.sha256(payload).hexdigest()}"
        if asset_id not in self._project_assets:
            current_bytes = sum(len(value) for value in self._project_assets.values())
            if current_bytes + len(payload) > _MAX_EDITABLE_PROJECT_ASSET_BYTES:
                self.report_error("The project asset store is full; the fabric texture was not added.")
                return
        self._project_assets[asset_id] = payload
        self._project_media_types[asset_id] = "image/png"

        if not obj.mesh.uv_maps:
            uv_result = self._run("create_planar_uv_map", {
                "object_id": obj.id, "map_name": "FabricUV", "axis": "Z",
            })
            if uv_result is None:
                self._remove_unreferenced_asset(asset_id)
                return
        material_id = str(uuid.uuid4())
        rgba = base.getRgbF()
        try:
            self.engine.execute_batch((
                OperationRequest("create_material", {
                    "name": f"{obj.name} - {self.fabric_preset.currentText()}",
                    "material_id": material_id,
                    "diffuse_color": rgba,
                }),
                OperationRequest("set_material_map", {
                    "material_id": material_id, "role": "diffuse", "asset_id": asset_id,
                }),
                OperationRequest("assign_material", {
                    "object_id": obj.id, "material_id": material_id,
                }),
            ))
            self.mark_dirty()
            self.refresh_scene()
            self.statusBar().showMessage(
                f"{self.fabric_preset.currentText()} created and assigned as an embedded diffuse texture.", 5000
            )
        except (ValueError, KeyError, IndexError, OSError) as exc:
            self._remove_unreferenced_asset(asset_id)
            self.report_error(str(exc))

    def _remove_unreferenced_asset(self, asset_id: str):
        if not any(asset_id in material.texture_maps.values()
                   for material in self.scene.materials.values()):
            self._project_assets.pop(asset_id, None)
            self._project_media_types.pop(asset_id, None)

    def assign_selected_material(self):
        obj = self.active_object()
        if obj is None:
            self.report_error("Select an object first.")
            return
        self._run("assign_material", {
            "object_id": obj.id,
            "material_id": self.material_select.currentData(),
        })

    def select_objects_using_material(self):
        material_id = self.material_select.currentData()
        if material_id not in self.scene.materials:
            self.report_error("Choose a material first.")
            return
        object_ids = [obj.id for obj in self.scene.objects.values()
                      if obj.material_id == material_id or material_id in obj.mesh.face_material_ids]
        if not object_ids:
            self.statusBar().showMessage("No objects use the selected material.", 4000)
            return
        active_id = self.scene.active_object_id if self.scene.active_object_id in object_ids else object_ids[0]
        self._run("select_objects", {"object_ids": object_ids, "active_object_id": active_id})

    def select_faces_using_material(self):
        obj = self.active_object()
        material_id = self.material_select.currentData()
        if obj is None:
            self.report_error("Select a mesh object first.")
            return
        if material_id not in self.scene.materials:
            self.report_error("Choose a material first.")
            return
        face_materials = obj.mesh.face_material_ids or [None] * len(obj.mesh.faces)
        face_indices = [index for index, face_material_id in enumerate(face_materials)
                        if (face_material_id or obj.material_id) == material_id]
        if not face_indices:
            self.statusBar().showMessage(f"{obj.name} has no faces using this material.", 4000)
            return
        self._run("select_components", {
            "object_id": obj.id, "mode": "face", "indices": face_indices,
        })

    def assign_material_to_selected_faces(self):
        obj = self.active_object()
        face_indices = list(self.scene.selected_face_indices)
        if (obj is None or self.scene.selection_mode != "face"
                or self.scene.component_object_id != getattr(obj, "id", None)
                or not face_indices):
            self.report_error("Switch to Face selection and select one or more faces first.")
            return
        material_id = self.material_select.currentData()
        if material_id not in self.scene.materials:
            self.report_error("Select or create a material first.")
            return
        self._run("assign_face_material", {
            "object_id": obj.id,
            "face_indices": face_indices,
            "material_id": material_id,
        })

    def reset_selected_face_material(self):
        obj = self.active_object()
        face_indices = list(self.scene.selected_face_indices)
        if (obj is None or self.scene.selection_mode != "face"
                or self.scene.component_object_id != getattr(obj, "id", None)
                or not face_indices):
            self.report_error("Switch to Face selection and select one or more faces first.")
            return
        self._run("assign_face_material", {
            "object_id": obj.id,
            "face_indices": face_indices,
            "material_id": None,
        })

    def choose_diffuse_color(self):
        material_id = self.material_select.currentData()
        if material_id is None or material_id not in self.scene.materials:
            self.report_error("Select or create a material first.")
            return
        material = self.scene.materials[material_id]
        current = QColor(*(round(component * 255) for component in material.diffuse_color))
        color = QColorDialog.getColor(current, self, "Traditional Diffuse Color",
                                      QColorDialog.ColorDialogOption.ShowAlphaChannel)
        if color.isValid():
            self._run("set_material_color", {
                "material_id": material_id,
                "diffuse_color": (color.redF(), color.greenF(), color.blueF(), color.alphaF()),
            })

    def load_material_map(self):
        if not self._ensure_editable():
            return
        material_id = self.material_select.currentData()
        if material_id is None or material_id not in self.scene.materials:
            self.report_error("Select or create a material before loading a map image.")
            return
        role = self.material_map_role.currentData() if hasattr(self, "material_map_role") else "diffuse"
        role = role or "diffuse"
        filename, _ = QFileDialog.getOpenFileName(
            self,
            f"Load {role.title()} Map Image",
            "",
            "Supported images (*.png *.jpg *.jpeg *.bmp *.tga *.jp2 *.j2k *.j2c)",
        )
        if not filename:
            return
        path = Path(filename)
        try:
            size = path.stat().st_size
            if size < 1 or size > _MAX_DIFFUSE_TEXTURE_BYTES:
                raise ValueError(f"Map image must be between 1 byte and {_MAX_DIFFUSE_TEXTURE_BYTES // (1024 * 1024)} MiB.")
            with path.open("rb") as stream:
                payload = stream.read(_MAX_DIFFUSE_TEXTURE_BYTES + 1)
            if len(payload) != size or len(payload) > _MAX_DIFFUSE_TEXTURE_BYTES:
                raise ValueError("Diffuse texture changed while it was being read or exceeded the import limit.")

            image_format = None
            if payload.startswith(b"\xff\x4f"):
                image_format = "j2c"
            elif payload[4:12] == b"jP  \r\n\x87\n":
                image_format = "jp2"
            if image_format is None:
                buffer = QBuffer()
                buffer.setData(QByteArray(payload))
                if not buffer.open(QIODevice.OpenModeFlag.ReadOnly):
                    raise ValueError("Could not inspect the selected image file.")
                reader = QImageReader(buffer)
                reader.setDecideFormatFromContent(True)
                if not reader.canRead():
                    detail = reader.errorString() or "unsupported or malformed image"
                    buffer.close()
                    raise ValueError(f"Could not read map image: {detail}")
                dimensions = reader.size()
                image_format = bytes(reader.format()).decode("ascii", errors="ignore").casefold()
                buffer.close()
                if not dimensions.isValid() or dimensions.width() < 1 or dimensions.height() < 1:
                    raise ValueError("Map image has invalid dimensions.")
                if dimensions.width() * dimensions.height() > _MAX_DIFFUSE_TEXTURE_PIXELS:
                    raise ValueError("Map image exceeds the 67-megapixel upload safety limit.")
            media_types = {
                "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
                "bmp": "image/bmp", "tga": "image/x-tga", "jp2": "image/jp2",
                "j2k": "image/j2k", "j2c": "image/j2c", "jpeg2000": "image/jp2",
            }
            media_type = media_types.get(image_format)
            if media_type is None:
                media_type = mimetypes.guess_type(path.name)[0]
            if media_type not in set(media_types.values()):
                raise ValueError("Map images must be PNG, JPEG, BMP, TGA or JPEG 2000.")

            asset_id = f"sha256:{hashlib.sha256(payload).hexdigest()}"
            if asset_id not in self._project_assets:
                current_bytes = sum(len(value) for value in self._project_assets.values())
                if current_bytes + len(payload) > _MAX_EDITABLE_PROJECT_ASSET_BYTES:
                    raise ValueError("Adding this texture would exceed the 512 MiB editable project asset limit.")
            self._project_assets[asset_id] = payload
            self._project_media_types[asset_id] = media_type
            result = self._run("set_material_map", {
                "material_id": material_id,
                "role": role,
                "asset_id": asset_id,
            })
            if result is None and not any(
                asset_id in material.texture_maps.values() for material in self.scene.materials.values()
            ):
                self._project_assets.pop(asset_id, None)
                self._project_media_types.pop(asset_id, None)
        except (OSError, ValueError) as exc:
            self.report_error(f"Could not load {role} map: {exc}")

    def load_diffuse_texture(self):
        """Compatibility wrapper for integrations that still call the old diffuse action."""
        if hasattr(self, "material_map_role"):
            self.material_map_role.setCurrentIndex(self.material_map_role.findData("diffuse"))
        self.load_material_map()

    def clear_material_map(self):
        material_id = self.material_select.currentData()
        if material_id is None or material_id not in self.scene.materials:
            self.report_error("Select a material first.")
            return
        role = self.material_map_role.currentData() if hasattr(self, "material_map_role") else "diffuse"
        self._run("set_material_map", {
            "material_id": material_id,
            "role": role or "diffuse",
            "asset_id": None,
        })

    def clear_diffuse_texture(self):
        """Compatibility wrapper for integrations that still call the old diffuse action."""
        if hasattr(self, "material_map_role"):
            self.material_map_role.setCurrentIndex(self.material_map_role.findData("diffuse"))
        self.clear_material_map()

    def _run(self, operation_id: str, parameters: dict):
        self._before_animation_edit()
        self._cancel_unresolved_skin_preview()
        if not self._ensure_editable():
            return None
        try:
            result = self.engine.execute(operation_id, parameters)
            self.mark_dirty()
            self.refresh_scene()
            self.statusBar().showMessage(f"{operation_id.replace('_', ' ').title()} complete", 3000)
            return result
        except (ValueError, KeyError, IndexError, OSError) as exc:
            self.report_error(str(exc))
            return None

    def _ensure_editable(self) -> bool:
        if getattr(self, "_read_only_assets", False):
            self.report_error(
                "This project contains more than 512 MiB of embedded media, above the current in-memory edit limit. "
                "It is open read-only so its assets cannot be lost."
            )
            return False
        return True

    def create_primitive(self, primitive: str):
        entered_name = self.create_name.text().strip() or "Object"
        use_generated_name = entered_name in ("Object", self._last_generated_create_name)
        name = primitive.title() if use_generated_name else entered_name
        factor = self._unit_to_meters(self.display_unit)
        x, y, z = (field.value() * factor for field in self.dimensions)
        operations = {
            "box": ("create_box", {"name": name, "dimensions": (x, y, z)}),
            "plane": ("create_plane", {"name": name, "width": x, "depth": y}),
            "sphere": ("create_sphere", {"name": name, "radius": max(x, y, z) / 2}),
            "cylinder": ("create_cylinder", {"name": name, "radius": min(x, y) / 2, "depth": z}),
            "cone": ("create_cone", {"name": name, "radius": min(x, y) / 2, "depth": z}),
            "torus": ("create_torus", {"name": name, "major_radius": max(x, y) / 2,
                                         "minor_radius": max(0.001, min(x, y, z) / 8)}),
            "capsule": ("create_capsule", {"name": name, "radius": min(x, y) / 2, "height": z}),
        }
        operation, parameters = operations[primitive]
        was_empty = not self.scene.objects
        result = self._run(operation, parameters)
        if result and result.created_object_ids:
            if was_empty:
                self.frame_all()
            if use_generated_name:
                self._last_generated_create_name = f"{primitive.title()}_{len(self.scene.objects) + 1:03}"
                self.create_name.setText(self._last_generated_create_name)

    def create_line_object(self):
        factor = self._unit_to_meters(self.display_unit)
        points = [tuple(field.value() * factor for field in self.line_start),
                  tuple(field.value() * factor for field in self.line_end)]
        name = self.create_name.text().strip()
        if not name or name == "Object":
            name = "Line"
        was_empty = not self.scene.objects
        result = self._run("create_line", {
            "name": name,
            "points": points,
            "radius": self.line_radius.value() * factor,
            "sides": self.line_sides.value(),
        })
        if was_empty and result and result.created_object_ids:
            self.frame_all()

    def choose_text_font(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose a Font for 3D Text", "", "Font Files (*.ttf *.otf)"
        )
        if path:
            self.font_path.setText(path)

    def create_text_object(self):
        if not self._ensure_editable():
            return
        if not self.font_path.text():
            self.report_error("Choose a TrueType or OpenType font file first.")
            return
        factor = self._unit_to_meters(self.display_unit)
        name = self.text_object_name.text().strip() or "3D Text"
        was_empty = not self.scene.objects
        try:
            mesh = create_text_mesh(
                self.font_path.text(), self.text_content.text(),
                self.text_height.value() * factor, self.text_depth.value() * factor, name,
            )
            result = self._run("create_custom_mesh", {
                "name": name,
                "vertices": mesh.vertices,
                "faces": mesh.faces,
            })
            if was_empty and result and result.created_object_ids:
                self.frame_all()
        except (OSError, ValueError) as exc:
            self.report_error(f"Could not create 3D text: {exc}")

    def active_object(self):
        return self.scene.objects.get(self.scene.active_object_id)

    def apply_transform(self):
        if not self._ensure_editable():
            return
        obj = self.active_object()
        if obj is None:
            self.report_error("Select an object first.")
            return
        factor = self._unit_to_meters(self.display_unit)
        position = tuple(field.value() * factor for field in self.transform_fields["Position (m)"])
        rotation = tuple(field.value() for field in self.transform_fields["Rotation (°)"])
        scale = tuple(field.value() for field in self.transform_fields["Scale"])
        requests = []
        delta = tuple(position[i] - obj.position[i] for i in range(3))
        turn = tuple(rotation[i] - obj.rotation_degrees[i] for i in range(3))
        factor = tuple(scale[i] / obj.scale[i] for i in range(3))
        if any(abs(value) > 1e-12 for value in delta):
            requests.append(OperationRequest("move_object", {"object_id": obj.id, "delta": delta}))
        if any(abs(value) > 1e-12 for value in turn):
            requests.append(OperationRequest("rotate_object", {"object_id": obj.id, "delta_degrees": turn}))
        if any(abs(value - 1.0) > 1e-12 for value in factor):
            requests.append(OperationRequest("scale_object", {"object_id": obj.id, "factors": factor}))
        if requests:
            try:
                self.engine.execute_batch(requests)
                self.mark_dirty()
                self.refresh_scene()
            except ValueError as exc:
                self.report_error(str(exc))

    def rename_active(self):
        obj = self.active_object()
        if obj:
            self._run("rename_object", {"object_id": obj.id, "name": self.object_name.text().strip()})

    def duplicate_active(self):
        obj = self.active_object()
        if obj:
            self._run("duplicate_object", {"object_id": obj.id, "name": obj.name + " Copy",
                                            "offset": (1.0, 0.0, 0.0)})

    def delete_active(self):
        obj = self.active_object()
        if obj and QMessageBox.question(self, "Delete Object", f"Delete {obj.name!r}?") == QMessageBox.StandardButton.Yes:
            self._run("delete_object", {"object_id": obj.id})

    def _selected_faces(self, *, require_disconnected: bool = True):
        obj = self.active_object()
        if obj is None:
            self.report_error("Select a polygon mesh first.")
            return None
        if self.scene.selection_mode == "face" and self.scene.selected_face_indices:
            indices = sorted(set(self.scene.selected_face_indices))
        else:
            indices = [self.face_index.value()]
        if any(not 0 <= index < len(obj.mesh.faces) for index in indices):
            self.report_error("The selected object has no polygon at that index.")
            return None
        if require_disconnected and len(indices) > 1:
            used_vertices: set[int] = set()
            for index in indices:
                vertices = set(obj.mesh.faces[index])
                if used_vertices & vertices:
                    self.report_error(
                        "Multi-polygon editing currently requires disconnected polygons; "
                        "shared-edge regions need region-aware topology operations."
                    )
                    return None
                used_vertices.update(vertices)
        return obj, indices

    def _apply_selected_face_operation(self, operation_id: str, value_name: str, value: float):
        selection = self._selected_faces()
        if selection is None:
            return
        obj, indices = selection
        requests = [OperationRequest(operation_id, {
            "object_id": obj.id, "face_index": index, value_name: value,
        }) for index in indices]
        try:
            self.engine.execute_batch(requests)
            self.mark_dirty()
            self.refresh_scene()
            count = len(indices)
            self.statusBar().showMessage(
                f"{operation_id.replace('_', ' ').title()} complete on {count} polygon{'s' if count != 1 else ''}", 4000
            )
        except ValueError as exc:
            self.report_error(str(exc))

    def extrude_selected_face(self):
        selection = self._selected_faces(require_disconnected=False)
        if selection is None:
            return
        obj, indices = selection
        distance = self.face_distance.value() * self._unit_to_meters(self.display_unit)
        if len(indices) == 1:
            result = self._run("extrude_face", {
                "object_id": obj.id, "face_index": indices[0], "distance": distance,
            })
            top_faces = [result.details["cap_face_index"]] if result is not None else []
        else:
            result = self._run("extrude_faces", {
                "object_id": obj.id, "face_indices": indices, "distance": distance,
            })
            top_faces = list(result.details["top_face_indices"]) if result is not None else []
        if top_faces and self.scene.selection_mode == "face":
            self.scene.set_component_selection(obj.id, "face", top_faces)
            self.mark_dirty()
            self.refresh_scene()

    def inset_selected_face(self):
        self._apply_selected_face_operation(
            "inset_face", "amount",
            self.inset_amount.value() * self._unit_to_meters(self.display_unit),
        )

    def triangulate_selected_faces(self):
        selection = self._selected_faces(require_disconnected=False)
        if selection is None:
            return
        obj, indices = selection
        result = self._run("triangulate_faces", {
            "object_id": obj.id, "face_indices": indices,
        })
        if result is not None:
            count = result.details["selected_count"]
            self.statusBar().showMessage(f"Triangulated selection into {count} polygons", 4000)

    def delete_selected_faces(self):
        selection = self._selected_faces(require_disconnected=False)
        if selection is None:
            return
        obj, indices = selection
        result = self._run("delete_mesh_faces", {
            "object_id": obj.id, "face_indices": indices,
        })
        if result is not None:
            removed = result.details.get("deleted_faces", 0)
            self.statusBar().showMessage(f"Deleted {removed} polygon{'s' if removed != 1 else ''}", 4000)

    def solidify_active_mesh(self):
        obj = self.active_object()
        if obj is None:
            self.report_error("Select a mesh object before adding a shell.")
            return
        thickness = self.shell_thickness.value() * self._unit_to_meters(self.display_unit)
        self._run("solidify_mesh", {"object_id": obj.id, "thickness": thickness})

    def make_selected_cloth(self):
        obj = self.active_object()
        if obj is None:
            self.report_error("Select a mesh object before enabling cloth simulation.")
            return
        pins = None
        if (self.scene.selection_mode == "vertex"
                and self.scene.component_object_id == obj.id
                and self.scene.selected_vertex_indices):
            pins = list(self.scene.selected_vertex_indices)
        parameters = {"object_id": obj.id, "gravity": self.cloth_gravity.value()}
        if pins is not None:
            parameters["pinned_vertices"] = pins
        result = self._run("make_cloth", parameters)
        if result is not None:
            pin_count = len(result.details["pinned_vertices"])
            self.statusBar().showMessage(
                f"Cloth enabled on {obj.name}; {pin_count} vertex pin(s). Simulate to bake a drape.", 6000
            )

    def create_cloth_sheet(self):
        name = self.create_name.text().strip() or "Cloth Sheet"
        factor = self._unit_to_meters(self.display_unit)
        result = self._run("create_cloth_sheet", {
            "name": name,
            "width": self.cloth_sheet_width.value() * factor,
            "depth": self.cloth_sheet_depth.value() * factor,
            "height": self.cloth_sheet_height.value() * factor,
            "segments": self.cloth_sheet_segments.value(),
        })
        if result is not None:
            self.statusBar().showMessage(
                f"Created cloth grid: {result.details['vertices']:,} vertices, "
                f"{result.details['faces']:,} faces. Select it and choose Simulate / Drape.", 6000
            )

    def simulate_selected_cloth(self):
        obj = self.active_object()
        if obj is None:
            self.report_error("Select a mesh object before simulating cloth.")
            return
        result = self._run("simulate_cloth", {
            "object_id": obj.id, "steps": self.cloth_steps.value(),
        })
        if result is not None:
            self.statusBar().showMessage(
                f"Cloth drape baked: {result.details['steps']} steps, "
                f"{result.details['vertices']:,} vertices. Undo restores the prior mesh.", 6000
            )

    def bevel_active_mesh(self):
        obj = self.active_object()
        if obj is None:
            self.report_error("Select a mesh object before beveling edges.")
            return
        width = self.bevel_width.value() * self._unit_to_meters(self.display_unit)
        self._run("bevel_mesh", {
            "object_id": obj.id, "width": width, "segments": self.bevel_segments.value(),
        })

    def bevel_selected_edges(self):
        obj = self.active_object()
        edges = list(self.scene.selected_edges)
        if (obj is None or self.scene.selection_mode != "edge"
                or self.scene.component_object_id != obj.id or not edges):
            self.report_error("Switch to Edge selection and select one or more edges to bevel.")
            return
        width = self.bevel_width.value() * self._unit_to_meters(self.display_unit)
        self._run("bevel_selected_edges", {
            "object_id": obj.id,
            "edges": [list(edge) for edge in edges],
            "width": width,
            "segments": self.bevel_segments.value(),
        })

    def boolean_selected_meshes(self):
        target = self.active_object()
        selected_ids = list(self.scene.selected_object_ids)
        cutters = [object_id for object_id in selected_ids if object_id != self.scene.active_object_id]
        if target is None or self.scene.active_object_id not in selected_ids or len(selected_ids) != 2 or len(cutters) != 1:
            self.report_error("Select exactly two mesh objects and make the target active; the other is the cutter.")
            return
        cutter_id = cutters[0]
        if target.id not in self.scene.objects or cutter_id not in self.scene.objects:
            self.report_error("Both selected objects must still exist in the scene.")
            return
        result = self._run("boolean_mesh", {
            "target_id": target.id,
            "cutter_id": cutter_id,
            "operation": self.boolean_mode.currentData(),
            "remove_cutter": self.boolean_remove_cutter.isChecked(),
        })
        if result is not None:
            self.statusBar().showMessage(
                f"Boolean {result.details['operation']} complete: "
                f"{result.details['faces']:,} triangles; source cutter "
                f"{'removed' if result.details['removed_cutter'] else 'retained'}", 6000,
            )

    def flip_selected_faces(self):
        selection = self._selected_faces(require_disconnected=False)
        if selection is None:
            return
        obj, indices = selection
        result = self._run("flip_face_winding", {
            "object_id": obj.id, "face_indices": indices,
        })
        if result is not None:
            flipped = result.details.get("flipped_faces", 0)
            self.statusBar().showMessage(f"Flipped winding on {flipped} polygon{'s' if flipped != 1 else ''}", 4000)

    def weld_active_mesh(self):
        obj = self.active_object()
        if obj is None:
            self.report_error("Select a mesh object before welding vertices.")
            return
        result = self._run("weld_vertices", {
            "object_id": obj.id,
            "distance": self.weld_distance.value() * self._unit_to_meters(self.display_unit),
        })
        if result is not None:
            welded = result.details.get("welded_vertices", 0)
            if welded:
                self.statusBar().showMessage(f"Welded {welded} vertices", 4000)
            else:
                self.statusBar().showMessage("No vertices were within the weld distance", 4000)

    def merge_selected_vertices(self):
        obj = self.active_object()
        indices = list(self.scene.selected_vertex_indices)
        if obj is None or self.scene.selection_mode != "vertex" or len(indices) < 2:
            self.report_error("Select at least two vertices in Vertex mode first.")
            return
        result = self._run("merge_vertices", {"object_id": obj.id, "vertex_indices": indices})
        if result is not None:
            merged = result.details["merged_vertices"]
            self.statusBar().showMessage(f"Merged {merged} vertices at their center", 4000)

    def move_selected_vertices(self):
        obj = self.active_object()
        indices = list(self.scene.selected_vertex_indices)
        if obj is None or self.scene.selection_mode != "vertex" or not indices:
            self.report_error("Select one or more vertices in Vertex mode first.")
            return
        factor = self._unit_to_meters(self.display_unit)
        delta = tuple(field.value() * factor for field in self.vertex_delta_fields)
        self._run("move_vertices", {"object_id": obj.id,
                                     "vertex_indices": indices,
                                     "delta": delta})

    def move_selected_edges(self):
        obj = self.active_object()
        edges = list(self.scene.selected_edges)
        if obj is None or self.scene.selection_mode != "edge" or not edges:
            self.report_error("Select one or more edges in Edge mode first.")
            return
        factor = self._unit_to_meters(self.display_unit)
        delta = tuple(field.value() * factor for field in self.vertex_delta_fields)
        self._run("move_edges", {"object_id": obj.id, "edges": edges, "delta": delta})

    def delete_selected_vertices(self):
        obj = self.active_object()
        indices = list(self.scene.selected_vertex_indices)
        if obj is None or self.scene.selection_mode != "vertex" or not indices:
            self.report_error("Select one or more vertices in Vertex mode first.")
            return
        result = self._run("delete_mesh_vertices", {"object_id": obj.id, "vertex_indices": indices})
        if result is not None:
            removed_faces = result.details.get("deleted_faces", 0)
            self.statusBar().showMessage(
                f"Deleted {len(indices)} vertices and {removed_faces} attached polygons", 4000
            )

    def fill_selected_boundary(self):
        obj = self.active_object()
        edges = list(self.scene.selected_edges)
        if obj is None or self.scene.selection_mode != "edge" or not edges:
            self.report_error("Select one closed boundary loop in Edge mode first.")
            return
        result = self._run("fill_mesh_boundary", {"object_id": obj.id, "edges": edges})
        if result is not None:
            self.statusBar().showMessage(
                f"Filled boundary as polygon {result.details['face_index']}", 4000
            )

    def extrude_selected_boundary_edges(self):
        obj = self.active_object()
        edges = list(self.scene.selected_edges)
        if obj is None or self.scene.selection_mode != "edge" or not edges:
            self.report_error("Select one or more closed boundary loops in Edge mode first.")
            return
        factor = self._unit_to_meters(self.display_unit)
        delta = tuple(field.value() * factor for field in self.vertex_delta_fields)
        result = self._run("extrude_boundary_edges", {
            "object_id": obj.id, "edges": edges, "delta": delta,
        })
        if result is not None:
            count = len(result.details["side_face_indices"])
            self.statusBar().showMessage(f"Extruded boundary loop into {count} wall polygons", 4000)

    def bridge_selected_boundaries(self):
        obj = self.active_object()
        edges = list(self.scene.selected_edges)
        if obj is None or self.scene.selection_mode != "edge" or not edges:
            self.report_error("Select two open boundary loops in Edge mode first.")
            return
        result = self._run("bridge_mesh_boundaries", {"object_id": obj.id, "edges": edges})
        if result is not None:
            count = len(result.details.get("bridge_face_indices", ()))
            self.statusBar().showMessage(f"Bridged boundaries with {count} polygons", 4000)

    def select_connected_element(self):
        obj = self.active_object()
        faces = list(self.scene.selected_face_indices)
        if obj is None or self.scene.selection_mode != "face" or not faces:
            self.report_error("Select one or more polygons in Polygon mode first.")
            return
        result = self._run("select_connected_element", {
            "object_id": obj.id, "face_indices": faces,
        })
        if result is not None:
            count = result.details["selected_count"]
            self.statusBar().showMessage(f"Selected connected element ({count} polygons)", 4000)

    def select_open_borders(self):
        obj = self.active_object()
        if obj is None:
            self.report_error("Select a mesh object before selecting its open borders.")
            return
        result = self._run("select_open_boundaries", {"object_id": obj.id})
        if result is not None:
            count = result.details["selected_count"]
            message = (f"Selected {count} open border edge{'s' if count != 1 else ''}"
                       if count else "Mesh has no open borders")
            self.statusBar().showMessage(message, 4000)

    def select_edge_loop(self):
        obj = self.active_object()
        if obj is None or self.scene.selection_mode != "edge" or not self.scene.selected_edges:
            self.report_error("Select one or more mesh edges first.")
            return
        result = self._run("select_edge_loop", {
            "object_id": obj.id, "edges": [list(edge) for edge in self.scene.selected_edges],
        })
        if result is not None:
            self.statusBar().showMessage(
                f"Selected edge loop ({result.details['selected_count']} edges)", 4000,
            )

    def knife_cut_selected_face(self):
        obj = self.active_object()
        if obj is None:
            self.report_error("Select a mesh object before using Knife Cut.")
            return
        face_index = (self.scene.selected_face_indices[0]
                      if self.scene.selection_mode == "face" and self.scene.selected_face_indices
                      else self.face_index.value())
        result = self._run("knife_cut_face", {
            "object_id": obj.id,
            "face_index": face_index,
            "first_edge_index": self.knife_first_edge.value(),
            "first_factor": self.knife_first_factor.value(),
            "second_edge_index": self.knife_second_edge.value(),
            "second_factor": self.knife_second_factor.value(),
        })
        if result is not None:
            self.statusBar().showMessage(
                f"Knife cut inserted; mesh now has {result.details['faces']} polygons", 4000,
            )

    def insert_loop_cut(self):
        obj = self.active_object()
        if obj is None or self.scene.selection_mode != "edge" or not self.scene.selected_edges:
            self.report_error("Select one or more quad mesh edges in Edge mode to start a loop cut.")
            return
        result = self._run("loop_cut", {
            "object_id": obj.id,
            "seed_edges": [list(edge) for edge in self.scene.selected_edges],
            "factor": self.loop_cut_factor.value(),
        })
        if result is not None:
            self.statusBar().showMessage(
                f"Loop cut inserted across {result.details['faces']} resulting polygons", 4000,
            )

    def subdivide_selected_edges(self):
        obj = self.active_object()
        edges = list(self.scene.selected_edges)
        if obj is None or self.scene.selection_mode != "edge" or not edges:
            self.report_error("Select one or more edges in Edge mode first.")
            return
        result = self._run("subdivide_edges", {
            "object_id": obj.id, "edges": edges,
            "segments": self.edge_subdivision_segments.value(),
        })
        if result is not None:
            count = len(result.details["created_vertex_indices"])
            self.statusBar().showMessage(f"Subdivided edges; created {count} vertices", 4000)

    def transform_selected_components(self):
        obj = self.active_object()
        mode = self.scene.selection_mode
        indices = list(self.scene.selected_vertex_indices)
        edges = list(self.scene.selected_edges)
        if obj is None or (mode == "vertex" and not indices) or (mode == "edge" and not edges):
            self.report_error("Select vertices or edges in component mode first.")
            return
        parameters = {
            "object_id": obj.id,
            "scale_factors": tuple(field.value() for field in self.vertex_scale_fields),
            "rotation_degrees": tuple(field.value() for field in self.vertex_rotation_fields),
        }
        if mode == "vertex":
            parameters["vertex_indices"] = indices
            operation_id = "transform_vertices"
        elif mode == "edge":
            parameters["edges"] = edges
            operation_id = "transform_edges"
        else:
            self.report_error("Component scale and rotation support Vertex and Edge modes.")
            return
        self._run(operation_id, parameters)

    def parent_selected(self):
        if not self._ensure_editable():
            return
        ids = [item.data(0, Qt.ItemDataRole.UserRole) for item in self.explorer.selectedItems()]
        parent = self.scene.active_object_id
        if parent is None or not ids:
            self.report_error("Select child objects and make the intended parent active.")
            return
        requests = [OperationRequest("set_parent", {"object_id": child_id, "parent_id": parent})
                    for child_id in ids if child_id != parent]
        if requests:
            try:
                self.engine.execute_batch(requests)
                self.mark_dirty()
                self.refresh_scene()
            except ValueError as exc:
                self.report_error(str(exc))

    def unparent_selected(self):
        if not self._ensure_editable():
            return
        ids = [item.data(0, Qt.ItemDataRole.UserRole) for item in self.explorer.selectedItems()]
        requests = [OperationRequest("set_parent", {"object_id": object_id, "parent_id": None})
                    for object_id in ids if self.scene.objects[object_id].parent_id is not None]
        if requests:
            try:
                self.engine.execute_batch(requests)
                self.mark_dirty()
                self.refresh_scene()
            except ValueError as exc:
                self.report_error(str(exc))

    def align_selected_to_active(self):
        reference_id = self.scene.active_object_id
        if reference_id is None:
            self.report_error("Choose the reference object and make it active in Scene Explorer.")
            return
        target_ids = [item.data(0, Qt.ItemDataRole.UserRole) for item in self.explorer.selectedItems()
                      if item.data(0, Qt.ItemDataRole.UserRole) != reference_id]
        axes = [axis for axis, checkbox in enumerate(self.align_axes) if checkbox.isChecked()]
        if not target_ids:
            self.report_error("Select at least one other object to align to the active object.")
            return
        if not axes:
            self.report_error("Choose at least one world axis.")
            return
        self._run("align_objects", {
            "object_ids": target_ids,
            "reference_id": reference_id,
            "axes": axes,
            "anchor": self.align_anchor.currentData(),
        })

    def distribute_selected(self):
        object_ids = [item.data(0, Qt.ItemDataRole.UserRole) for item in self.explorer.selectedItems()]
        if len(object_ids) < 3:
            self.report_error("Select at least three objects in Scene Explorer to distribute them.")
            return
        self._run("distribute_objects", {
            "object_ids": object_ids,
            "axis": self.distribute_axis.currentData(),
            "anchor": self.distribute_anchor.currentData(),
        })

    def _active_view(self):
        return next(state for state in self.layout.viewports
                    if state.viewport_id == self.layout.active_viewport_id)

    def change_shading(self, index: int):
        self._active_view().shading = self.shading.itemData(index)
        self.mark_dirty()
        self.refresh_viewports()

    def _sync_display_controls(self):
        if not hasattr(self, "shading"):
            return
        state = self._active_view()
        blocker = QSignalBlocker(self.shading)
        self.shading.setCurrentIndex(self.shading.findData(state.shading))
        del blocker
        if hasattr(self, "grid_display_action"):
            blocker = QSignalBlocker(self.grid_display_action)
            self.grid_display_action.setChecked(state.grid_visible)
            del blocker
        if hasattr(self, "overlay_display_action"):
            blocker = QSignalBlocker(self.overlay_display_action)
            self.overlay_display_action.setChecked(state.overlays_visible)
            del blocker

    def _set_grid_visible(self, visible: bool):
        state = self._active_view()
        if state.grid_visible == bool(visible):
            return
        state.grid_visible = bool(visible)
        self.mark_dirty()
        self.refresh_viewports()

    def _set_overlays_visible(self, visible: bool):
        state = self._active_view()
        if state.overlays_visible == bool(visible):
            return
        state.overlays_visible = bool(visible)
        self.mark_dirty()
        self.refresh_viewports()

    def toggle_grid(self):
        state = self._active_view()
        state.grid_visible = not state.grid_visible
        self.mark_dirty()
        self.refresh_viewports()

    def toggle_overlays(self):
        state = self._active_view()
        state.overlays_visible = not state.overlays_visible
        self.mark_dirty()
        self.refresh_viewports()

    def frame_all(self):
        bounds = scene_bounds(self.scene)
        if bounds is None:
            return
        minima, maxima = bounds
        center = tuple((minima[axis] + maxima[axis]) * 0.5 for axis in range(3))
        extent = max(maxima[axis] - minima[axis] for axis in range(3))
        # Fit every saved view, not just the active editor, so Quad View gives
        # immediate feedback after the first object is created or imported.
        distance = max(0.02, extent * 2.8)
        for viewport in self.layout.viewports:
            viewport.target = center
            viewport.distance = distance
        self.mark_dirty()
        self.refresh_viewports()

    def import_model(self):
        if getattr(self, "_read_only_assets", False):
            self.report_error("This project is read-only because its embedded media exceeds the current 512 MiB edit limit.")
            return
        if not self._ensure_editable():
            return
        if getattr(self, "_import_worker", None) is not None:
            self.statusBar().showMessage("An import is already in progress.", 4000)
            return
        path, _ = QFileDialog.getOpenFileName(self, "Import Model", "",
            "Supported Models (*.blend *.dae *.gltf *.glb *.ma *.obj *.stl *.3ds)")
        if not path:
            return
        try:
            current_asset_bytes = sum(len(payload) for payload in self._project_assets.values())
            checkpoint = self.engine.recovery.create(self.scene, f"Before import: {Path(path).name}")
        except (OSError, ValueError) as exc:
            self.report_error(f"Import failed: {exc}")
            return
        worker = _ImportWorker(
            path, max(0, _MAX_EDITABLE_PROJECT_ASSET_BYTES - current_asset_bytes),
            self._import_model_completed,
        )
        worker.checkpoint_name = checkpoint.name
        worker.scene_token = self.scene
        worker.engine_token = self.engine
        worker.supports_cooperative_cancel = Path(path).suffix.casefold() in {".dae", ".obj", ".stl"}
        self._import_worker = worker
        cancel_note = "" if worker.supports_cooperative_cancel else " (this format cannot stop mid-parse yet)"
        progress = QProgressDialog(f"Reading {Path(path).name}{cancel_note}…", "Cancel Import", 0, 0, self)
        progress.setWindowTitle("Import Model")
        progress.setWindowModality(Qt.WindowModality.NonModal)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        progress.canceled.connect(lambda: self._request_import_cancel(worker))
        self._import_progress = progress
        progress.show()
        self.statusBar().showMessage(f"Reading {Path(path).name}; the live scene is unchanged until import completes.")
        self._import_pool.start(worker)

    def _request_import_cancel(self, worker):
        worker.cancel_event.set()
        note = "Stopping at the next safe checkpoint." if worker.supports_cooperative_cancel else \
            "This format has no mid-file cancellation yet; its staged result will be discarded when parsing returns."
        self.statusBar().showMessage(
            f"{note} Staged data will be discarded; the live project remains unchanged."
        )

    @Slot(object, int, int, str)
    def _import_model_progress(self, worker, done: int, total: int, phase: str):
        if worker is not getattr(self, "_import_worker", None):
            return
        progress = getattr(self, "_import_progress", None)
        if progress is None:
            return
        if total > 0:
            progress.setRange(0, 1000)
            progress.setValue(min(1000, int(done * 1000 / total)))
            progress.setLabelText(f"{phase} ({min(100, int(done * 100 / total))}%)")
        else:
            progress.setRange(0, 0)
            progress.setLabelText(phase)

    @Slot(object, object, bool)
    def _import_model_completed(self, staged, result, cancelled: bool):
        worker = getattr(self, "_import_worker", None)
        progress = getattr(self, "_import_progress", None)
        if progress is not None:
            progress.close()
            progress.deleteLater()
        self._import_progress = None
        self._import_worker = None
        if worker is not None and (self.scene is not worker.scene_token or self.engine is not worker.engine_token):
            self.statusBar().showMessage(
                "Import stopped because the active project changed; its staged result was discarded.", 8000
            )
            return
        if cancelled:
            self.statusBar().showMessage(
                "Import cancelled; its staged result was discarded and the project was not changed.", 6000
            )
            return
        if isinstance(result, str) or staged is None or result is None:
            self.report_error(f"Import failed; the project was not changed: {result or 'invalid importer result'}")
            return
        if worker is None:
            self.statusBar().showMessage(
                "Import result discarded because the active project changed while the file was being read.", 8000
            )
            return
        try:
            source_name = Path(worker.path).name if worker is not None else "model"
            checkpoint_name = worker.checkpoint_name if worker is not None else "created"
            current_asset_bytes = sum(len(payload) for payload in self._project_assets.values())
            incoming_assets = result.assets or {}
            if not isinstance(incoming_assets, dict) or any(
                not isinstance(asset_id, str) or not asset_id
                or not isinstance(payload, bytes) or not payload
                for asset_id, payload in incoming_assets.items()
            ):
                raise ValueError("Importer returned invalid embedded asset data")
            for asset_id, payload in incoming_assets.items():
                existing_payload = self._project_assets.get(asset_id)
                if existing_payload is not None and existing_payload != payload:
                    raise ValueError(f"Imported asset identifier conflicts with existing project data: {asset_id}")
            incoming_size = sum(
                len(payload) for asset_id, payload in incoming_assets.items()
                if asset_id not in self._project_assets
            )
            if current_asset_bytes + incoming_size > _MAX_EDITABLE_PROJECT_ASSET_BYTES:
                raise ValueError(
                    "Imported textures exceed the project's 512 MiB embedded media limit; "
                    "the scene and project assets were left unchanged."
                )
            available_assets = set(self._project_assets) | set(incoming_assets)
            missing_assets = sorted({
                asset_id
                for material in staged.materials.values()
                for asset_id in material.texture_maps.values()
                if asset_id not in available_assets
            })
            if missing_assets:
                raise ValueError(
                    "Imported materials reference missing texture assets: " + ", ".join(missing_assets)
                )
            incoming_media_types = result.media_types or {}
            if not isinstance(incoming_media_types, dict) or any(
                key not in incoming_assets or not isinstance(value, str) or not value
                for key, value in incoming_media_types.items()
            ):
                raise ValueError("Importer returned invalid media type metadata")
            incoming_sources = result.source_documents
            if not isinstance(incoming_sources, tuple):
                raise ValueError("Importer returned invalid source-document metadata")
            for source in incoming_sources:
                if not isinstance(source, SourceDocument):
                    raise ValueError("Importer returned an invalid source-document record")
                source.validate()
                payload = incoming_assets.get(source.asset_id)
                if (not isinstance(payload, bytes) or len(payload) != source.size
                        or hashlib.sha256(payload).hexdigest() != source.sha256
                        or incoming_media_types.get(source.asset_id) not in {
                            "application/vnd.nexus.source-document", "application/vnd.aurora.source-document"}):
                    raise ValueError(f"Original source bytes are missing or damaged: {source.filename}")
            operation = self.engine.merge_imported_scene(staged, result.object_ids, result.format)
            for asset_id, payload in incoming_assets.items():
                self._project_assets.setdefault(asset_id, payload)
            self._project_media_types.update(incoming_media_types)
            existing_source_ids = {item.asset_id for item in self._source_documents}
            self._source_documents.extend(
                item for item in incoming_sources if item.asset_id not in existing_source_ids
            )
            self.mark_dirty()
            self.refresh_scene()
            self.statusBar().showMessage(
                f"Imported {len(operation.created_object_ids)} object(s) from {source_name}; "
                f"undo is available (checkpoint: {checkpoint_name}).", 8000
            )
            if result.warnings:
                QMessageBox.information(self, "Import completed with limitations", "\n".join(result.warnings))
        except (OSError, ValueError) as exc:
            self.report_error(f"Import failed; the project was not changed: {exc}")

    def export_model(self, extension: str):
        if extension not in {"dae", "obj", "stl"}:
            self.report_error(f"Export for .{extension} is not available.")
            return
        if (getattr(self, "_export_worker", None) is not None
                or getattr(self, "_weight_preview_worker", None) is not None):
            self.statusBar().showMessage("An export is already in progress.", 4000)
            return
        selected = tuple(self.scene.selected_object_ids) or None
        if not selected:
            self.report_error("Select an object to export.")
            return
        path, _ = QFileDialog.getSaveFileName(self, f"Export {extension.upper()}", "",
            f"{extension.upper()} (*.{extension})")
        if not path:
            return
        target_profile = "sl_classic"
        if extension == "dae" and any(self.scene.objects[item].skin_binding is not None for item in selected):
            labels = [
                "Second Life Classic (26-joint canonical rig)",
                "Second Life Bento (extended joints)",
                "Second Life Fitted Mesh (collision-volume joints)",
                "OpenSim custom skeleton (confirm target-grid support)",
            ]
            label, accepted = QInputDialog.getItem(
                self, "Rigged COLLADA Target", "Validate rigged output for:", labels, 0, False
            )
            if not accepted:
                return
            target_profile = EXPORT_PROFILES[labels.index(label)]
            if target_profile == "opensim_custom":
                confirm = QMessageBox.question(
                    self, "OpenSim Grid Compatibility",
                    "OpenSim grids can differ in mesh and skeleton support. The export will preserve the selected rig data, "
                    "but Nexus cannot guarantee that your target grid accepts custom joints. Continue?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                    QMessageBox.StandardButton.Cancel,
                )
                if confirm != QMessageBox.StandardButton.Yes:
                    return
        if extension == "dae" and self._selection_needs_weight_reduction(selected):
            tolerance, accepted = QInputDialog.getDouble(
                self, "Rigged DAE Weight Preview", "Flag vertices exceeding this displacement (meters):",
                0.01, 0.00001, 10.0, 5,
            )
            if not accepted:
                return
            self._start_weight_reduction_preview(path, selected, target_profile, tolerance)
            return
        self._start_model_export(extension, path, selected, target_profile)

    def _selection_needs_weight_reduction(self, object_ids):
        for object_id in object_ids:
            obj = self.scene.objects.get(object_id)
            binding = obj.skin_binding if obj else None
            if binding is None:
                continue
            if any(sum(weight > 0 for weight in row.values()) > 4 for row in binding.weights):
                return True
        return False

    def _scene_export_fingerprint(self, scene_data):
        payload = json.dumps(scene_data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()

    def _start_weight_reduction_preview(self, path, selected, target_profile, tolerance):
        scene_data = self.scene.to_dict()
        worker = _WeightPreviewWorker(scene_data, tuple(selected), tolerance,
                                      self._weight_reduction_preview_completed)
        worker.target = path
        worker.target_profile = target_profile
        worker.scene_fingerprint = self._scene_export_fingerprint(scene_data)
        self._weight_preview_worker = worker
        self._weight_preview_progress_dialog = QProgressDialog(
            "Measuring export-only weight reduction; the scene remains unchanged…",
            "Cancel Preview", 0, 0, self,
        )
        self._weight_preview_progress_dialog.setWindowTitle("Rigged DAE Export Preview")
        self._weight_preview_progress_dialog.setWindowModality(Qt.WindowModality.NonModal)
        self._weight_preview_progress_dialog.setMinimumDuration(0)
        self._weight_preview_progress_dialog.setAutoClose(False)
        self._weight_preview_progress_dialog.setAutoReset(False)
        self._weight_preview_progress_dialog.canceled.connect(worker.cancel_event.set)
        self._weight_preview_progress_dialog.show()
        self.statusBar().showMessage("Analyzing proposed four-influence export conversion; no project weights are being changed.")
        self._export_pool.start(worker)

    @Slot(object, int, int, str)
    def _weight_preview_progress(self, worker, done, total, phase):
        if worker is not getattr(self, "_weight_preview_worker", None):
            return
        dialog = getattr(self, "_weight_preview_progress_dialog", None)
        if dialog is None:
            return
        if total > 0:
            dialog.setRange(0, 1000)
            dialog.setValue(min(1000, int(done * 1000 / total)))
            dialog.setLabelText(f"{phase} ({min(100, int(done * 100 / total))}%)")
        else:
            dialog.setRange(0, 0)
            dialog.setLabelText(phase)

    @Slot(object, object, object, bool)
    def _weight_reduction_preview_completed(self, worker, report, error, cancelled):
        if worker is not getattr(self, "_weight_preview_worker", None):
            return
        dialog = getattr(self, "_weight_preview_progress_dialog", None)
        if dialog is not None:
            dialog.close()
            dialog.deleteLater()
        self._weight_preview_progress_dialog = None
        self._weight_preview_worker = None
        if cancelled:
            self.statusBar().showMessage("Weight-reduction preview cancelled; project and export destination are unchanged.", 6000)
            return
        if error or report is None:
            self.report_error(f"Could not preview rigged export weights: {error or 'unknown error'}")
            return
        if self._scene_export_fingerprint(self.scene.to_dict()) != worker.scene_fingerprint:
            self.report_error("The scene changed during the weight preview. Review and start the export again.")
            return
        lines = [
            f"Profile: {worker.target_profile}",
            f"Meshes requiring conversion: {len(report['meshes'])}",
            f"Affected vertices: {report['affected_vertex_count']:,}",
            f"Influences removed from the export copy: {report['removed_influence_count']:,}",
            f"Maximum displacement: {report['maximum_displacement_m']:.8g} m",
            f"Mean displacement: {report['mean_displacement_m']:.8g} m",
            f"RMS displacement: {report['rms_displacement_m']:.8g} m",
            f"Vertices over tolerance ({report['displacement_tolerance_m']:.6g} m): {report['vertices_over_tolerance']:,}",
            "",
            "Per-mesh affected vertices and diagnostic-pose error:",
        ]
        for mesh in report["meshes"]:
            lines.append(
                f"• {mesh['object_name']}: {mesh['affected_vertex_count']:,}/{mesh['vertex_count']:,}; "
                f"max {mesh['maximum_displacement_m']:.6g} m, RMS {mesh['rms_displacement_m']:.6g} m; "
                f"palette {mesh['original_palette_joint_count']} → {mesh['proposed_palette_joint_count']}; "
                f"weight sums {mesh['original_weight_sum_min']:.6g}–{mesh['original_weight_sum_max']:.6g} → "
                f"{mesh['proposed_weight_sum_min']:.6g}–{mesh['proposed_weight_sum_max']:.6g}"
            )
        lines.extend(("", "Representative bends are deterministic synthetic stress poses, not imported animations.",
                      "Only the temporary export snapshot will be reduced. The .nexus scene and original weights remain unchanged."))
        detail_lines = []
        remaining = 100
        for mesh in report["meshes"]:
            rig = self.scene.skeletons[self.scene.objects[mesh["object_id"]].skin_binding.skeleton_id]
            bone_names = {bone.id: bone.name for bone in rig.bones}
            detail_lines.append(f"[{mesh['object_name']}]")
            for changed in mesh["changed_vertices"][:remaining]:
                before = ", ".join(f"{bone_names.get(bone_id, bone_id)}={weight:.5f}"
                                    for bone_id, weight in changed["original"])
                after = ", ".join(f"{bone_names.get(bone_id, bone_id)}={weight:.5f}"
                                   for bone_id, weight in changed["proposed"])
                detail_lines.append(
                    f"vertex {changed['vertex_index']}: [{before}] → [{after}] "
                    f"(discarded mass {changed['discarded_weight']:.5f})"
                )
            remaining -= min(remaining, len(mesh["changed_vertices"]))
            if remaining <= 0:
                detail_lines.append("Additional changed vertices are included in the export preview metrics.")
                break
        prompt = QMessageBox(self)
        prompt.setWindowTitle("Approve export-only weight conversion?")
        prompt.setIcon(QMessageBox.Icon.Warning if report["vertices_over_tolerance"] else QMessageBox.Icon.Information)
        prompt.setText("The target format permits at most four influences per vertex. Review the measured conversion before exporting.")
        prompt.setInformativeText("Approve temporary strongest-weight retention and renormalization for this DAE export?")
        prompt.setDetailedText("\n".join(detail_lines))
        prompt.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
        prompt.setDefaultButton(QMessageBox.StandardButton.Cancel)
        prompt.button(QMessageBox.StandardButton.Yes).setText("Approve and Export")
        if prompt.exec() != QMessageBox.StandardButton.Yes:
            self.statusBar().showMessage("Weight conversion declined; project and destination are unchanged.", 6000)
            return
        self._start_model_export("dae", worker.target, worker.object_ids,
                                 worker.target_profile, weight_report=report)

    def _start_model_export(self, extension, path, selected, target_profile, *, weight_report=None):
        try:
            snapshot = Scene.from_dict(self.scene.to_dict())
            selected = tuple(selected)
            if weight_report is not None:
                apply_weight_reduction_to_export_snapshot(snapshot, weight_report)
                for object_id in selected:
                    obj = snapshot.objects.get(object_id)
                    if obj is not None and obj.skin_binding is not None:
                        rigged_collada_preflight(snapshot, obj, target_profile)
            worker = _ExportWorker(
                extension, path, snapshot, selected,
                dict(self._project_assets), dict(self._project_media_types),
                self._export_model_completed, target_profile,
            )
            worker.used_weight_reduction = weight_report is not None
            if weight_report is not None:
                worker.weight_reduction_summary = {
                    key: weight_report[key] for key in (
                        "affected_vertex_count", "removed_influence_count", "maximum_displacement_m",
                        "mean_displacement_m", "rms_displacement_m", "vertices_over_tolerance",
                    )
                }
            selected_materials = {
                material_id
                for object_id in selected
                for material_id in (
                    [snapshot.objects[object_id].material_id]
                    + list(snapshot.objects[object_id].mesh.face_material_ids)
                )
                if material_id in snapshot.materials
            }
            worker.has_diffuse = any(
                "diffuse" in snapshot.materials[material_id].texture_maps
                for material_id in selected_materials
            )
            worker.extra_maps = {
                role for material_id in selected_materials
                for role in snapshot.materials[material_id].texture_maps if role != "diffuse"
            }
            worker.obj_has_materials = any(
                snapshot.objects[object_id].material_id
                or any(snapshot.objects[object_id].mesh.face_material_ids)
                for object_id in selected
            )
            worker.obj_has_textures = any(
                asset_id in self._project_assets
                for material_id in selected_materials
                for asset_id in snapshot.materials[material_id].texture_maps.values()
            )
            self._export_worker = worker
            progress = QProgressDialog(
                f"Preparing {Path(path).name}… cancellation is checked during geometry serialization; staged output is discarded.",
                "Cancel Export", 0, 0, self,
            )
            progress.setWindowTitle(f"Export {extension.upper()}")
            progress.setWindowModality(Qt.WindowModality.NonModal)
            progress.setMinimumDuration(0)
            progress.setAutoClose(False)
            progress.setAutoReset(False)
            progress.canceled.connect(lambda: self._request_export_cancel(worker))
            self._export_progress = progress
            progress.show()
            self.statusBar().showMessage(f"Exporting a consistent scene snapshot to {Path(path).name}…")
            self._export_pool.start(worker)
        except (OSError, ValueError, TypeError) as exc:
            self.report_error(str(exc))

    def export_preserved_source(self):
        if not self._source_documents:
            QMessageBox.information(self, "Preserved Source Files", "This project has no preserved import sources.")
            return
        labels = [f"{item.filename} ({item.format}, {item.size:,} bytes)" for item in self._source_documents]
        selected, accepted = QInputDialog.getItem(
            self, "Export Preserved Original", "Choose the original source file:", labels, 0, False
        )
        if not accepted:
            return
        try:
            source = self._source_documents[labels.index(selected)]
            payload = self._project_assets.get(source.asset_id)
            if payload is None and self.project_path is not None:
                opened = load_scene_project(self.project_path)
                payload = opened.metadata.read_asset(source.asset_id, max_bytes=source.size)
            if (not isinstance(payload, bytes) or len(payload) != source.size
                    or hashlib.sha256(payload).hexdigest() != source.sha256):
                raise ValueError("The preserved source attachment is missing or failed its integrity check")
            path, _ = QFileDialog.getSaveFileName(
                self, "Export Original Source", source.filename,
                f"Original {source.format.upper()} (*{source.format});;All Files (*)",
            )
            if not path:
                return
            target = Path(path).expanduser().resolve()
            if self.project_path is not None and target == self.project_path.resolve():
                raise ValueError("Choose a different destination from the open .nexus project")
            target.parent.mkdir(parents=True, exist_ok=True)
            temp_name = None
            try:
                with tempfile.NamedTemporaryFile(prefix=f".{target.name}.", suffix=".tmp",
                                                 dir=target.parent, delete=False) as stream:
                    temp_name = stream.name
                    stream.write(payload)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temp_name, target)
                temp_name = None
            finally:
                if temp_name is not None:
                    Path(temp_name).unlink(missing_ok=True)
            self.statusBar().showMessage(f"Restored original source file: {target.name}", 6000)
        except (OSError, ValueError, IndexError) as exc:
            self.report_error(f"Could not export preserved original source: {exc}")

    @Slot(object, object, bool)
    def _export_model_completed(self, path, error, cancelled: bool):
        worker = getattr(self, "_export_worker", None)
        progress = getattr(self, "_export_progress", None)
        if progress is not None:
            progress.close()
            progress.deleteLater()
        self._export_progress = None
        self._export_worker = None
        if cancelled:
            self.statusBar().showMessage("Export cancelled; staged files were discarded.", 6000)
            return
        if error or not path:
            self.report_error(f"Export failed; staged output was discarded: {error or 'unknown export error'}")
            return
        message = f"Exported {Path(path).name}"
        if worker is not None and worker.extension == "dae":
            if getattr(worker, "used_weight_reduction", False):
                reduction = worker.weight_reduction_summary
                message += (
                    f" using a temporary four-influence conversion ({reduction['affected_vertex_count']:,} vertices; "
                    f"max/RMS error {reduction['maximum_displacement_m']:.6g}/"
                    f"{reduction['rms_displacement_m']:.6g} m); source weights remain unchanged"
                )
            if worker.has_diffuse:
                message += " with diffuse texture sidecar files"
            if worker.extra_maps:
                message += "; bump, normal, specular and alpha maps are not carried by the viewer upload workflow"
        elif worker is not None and worker.extension == "obj" and worker.obj_has_materials:
            message += " with a Wavefront material library"
            if worker.obj_has_textures:
                message += " and embedded texture sidecars"
        self.statusBar().showMessage(message, 8000)

    def _request_export_cancel(self, worker):
        worker.cancel_event.set()
        self.statusBar().showMessage(
            "Stopping export at the next serializer checkpoint; staged output will not be published."
        )

    @Slot(object, int, int, str)
    def _export_model_progress(self, worker, done: int, total: int, phase: str):
        if worker is not getattr(self, "_export_worker", None):
            return
        progress = getattr(self, "_export_progress", None)
        if progress is None:
            return
        if total > 0:
            progress.setRange(0, 1000)
            progress.setValue(min(1000, int(done * 1000 / total)))
            progress.setLabelText(f"{phase} ({min(100, int(done * 100 / total))}%)")
        else:
            progress.setRange(0, 0)
            progress.setLabelText(phase)

    def write_checkpoint(self):
        name, accepted = QInputDialog.getText(self, "Recovery Checkpoint", "Checkpoint name:")
        if not accepted or not name.strip():
            return
        try:
            checkpoint = self.engine.recovery.create(self.scene, name.strip())
            path, _ = QFileDialog.getSaveFileName(self, "Save Recovery Checkpoint", f"{name}.nrec",
                                                  "Nexus Recovery (*.nrec)")
            if path:
                self.engine.recovery.write(checkpoint.checkpoint_id, path)
                self.statusBar().showMessage(f"Recovery checkpoint saved: {Path(path).name}", 5000)
        except ValueError as exc:
            self.report_error(str(exc))

    def undo(self):
        self.stop_animation_playback()
        if self._weight_stroke is not None:
            self._finish_weight_stroke(cancel=True)
        if getattr(self, "_unresolved_skin_preview_state", None) is not None:
            self._cancel_unresolved_skin_preview()
            self.statusBar().showMessage("Diagnostic preview restored; no project edit was recorded.", 5000)
            return
        if not self._ensure_editable():
            return
        try:
            if self.engine.undo():
                self.mark_dirty()
                self.refresh_scene()
        except ValueError as exc:
            self.report_error(str(exc))

    def redo(self):
        self.stop_animation_playback()
        if self._weight_stroke is not None:
            self._finish_weight_stroke(cancel=True)
        if getattr(self, "_unresolved_skin_preview_state", None) is not None:
            self._cancel_unresolved_skin_preview()
            self.statusBar().showMessage("Diagnostic preview restored; no project edit was recorded.", 5000)
            return
        if not self._ensure_editable():
            return
        try:
            if self.engine.redo():
                self.mark_dirty()
                self.refresh_scene()
        except ValueError as exc:
            self.report_error(str(exc))

    def new_project(self):
        self._cancel_unresolved_skin_preview()
        if not self._confirm_discard():
            return
        self.close_viewer_morph_reference_preview()
        self.stop_animation_playback()
        last_layout = ViewportLayout.from_dict(self.layout.to_dict())
        self._cancel_import_for_project_change()
        self.scene = Scene()
        self.layout = last_layout
        self.engine = OperationEngine(self.scene)
        self._project_assets = {}
        self._project_media_types = {}
        self._source_documents = []
        self._read_only_assets = False
        self.command_dock.setEnabled(True)
        self.explorer_dock.setEnabled(True)
        self.create_name.setText("Object")
        self._last_generated_create_name = "Object"
        self.project_path = None
        self.project_id = None
        self.created_at = None
        self._reset_canvases()
        self.refresh_viewports()
        self.dirty = False
        self.refresh_scene()
        self._update_window_title()

    def open_project(self):
        self._cancel_unresolved_skin_preview()
        path, _ = QFileDialog.getOpenFileName(
            self, "Open Nexus Studio Project", self._dialog_start_path(), "Nexus Studio Project (*.nexus)"
        )
        if not path:
            return False
        return self._open_project_path(Path(path))

    def _open_project_path(
        self,
        path: Path,
        *,
        resulting_path: Path | None = None,
        dirty_after_load: bool = False,
        add_recent: bool = True,
    ):
        if not self._confirm_discard():
            return False
        self.close_viewer_morph_reference_preview()
        self.stop_animation_playback()
        try:
            opened = load_scene_project(path)
            project_assets: dict[str, bytes] = {}
            project_media_types: dict[str, str] = {}
            asset_bytes = 0
            read_only_reason = None
            for asset_id, record in opened.metadata.assets.items():
                asset_bytes += record.size
                if asset_bytes > _MAX_EDITABLE_PROJECT_ASSET_BYTES:
                    read_only_reason = (
                        "This project contains more than 512 MiB of embedded media. "
                        "The current desktop editor keeps large asset sets read-only to avoid excessive memory use."
                    )
                    break
                project_assets[asset_id] = opened.metadata.read_asset(
                    asset_id,
                    max_bytes=_MAX_EDITABLE_PROJECT_ASSET_BYTES,
                )
                project_media_types[asset_id] = record.media_type
            if read_only_reason:
                QMessageBox.warning(self, "Large Embedded Asset Set",
                    read_only_reason + " The source project is left unchanged.")
                project_assets = {}
                project_media_types = {}
            self._cancel_import_for_project_change()
            self.scene = opened.scene
            self.layout = opened.viewport_layout
            self.engine = OperationEngine(self.scene)
            self._project_assets = project_assets
            self._project_media_types = project_media_types
            self._source_documents = list(opened.source_documents)
            self._read_only_assets = read_only_reason is not None
            unit_index = self.units_combo.findData(opened.display_unit)
            if unit_index >= 0:
                self.units_combo.setCurrentIndex(unit_index)
                if self.display_unit != opened.display_unit:
                    self.change_display_unit(unit_index)
            self.project_path = resulting_path if dirty_after_load else Path(path)
            self.project_id = opened.metadata.project_id
            self.created_at = opened.metadata.created_at
            self._reset_canvases()
            self.refresh_viewports()
            self.dirty = False
            self.refresh_scene()
            self.command_dock.setEnabled(not self._read_only_assets)
            self.explorer_dock.setEnabled(True)
            if add_recent and self.project_path is not None:
                self._remember_recent_project(self.project_path)
            if dirty_after_load:
                self.mark_dirty()
            else:
                self._update_window_title()
            return True
        except (ValueError, OSError) as exc:
            self.report_error(f"Could not open project: {exc}")
            return False

    def _cancel_import_for_project_change(self):
        worker = getattr(self, "_import_worker", None)
        if worker is not None and not worker.cancel_event.is_set():
            worker.cancel_event.set()

    def save_project(self):
        self._cancel_unresolved_skin_preview()
        if self.project_path is None:
            return self.save_project_as()
        return self._save_to(self.project_path)

    def save_project_as(self):
        self._cancel_unresolved_skin_preview()
        path, _ = QFileDialog.getSaveFileName(
            self, "Save Nexus Project", self._dialog_start_path("Untitled.nexus"),
            "Nexus Studio Project (*.nexus)"
        )
        if not path:
            return False
        return self._save_to(Path(path))

    def _save_to(self, path: Path):
        self.stop_animation_playback()
        if self._read_only_assets:
            self.report_error(
                "Saving is disabled for this large-asset project to protect its embedded media. "
                "Streaming asset preservation is not yet implemented."
            )
            return False
        try:
            if path.suffix.casefold() != ".nexus":
                path = path.with_suffix(".nexus")
            project = save_scene_project(path, name=path.stem, scene=self.scene, project_id=self.project_id,
                                         created_at=self.created_at, viewport_layout=self.layout,
                                         display_unit=self.display_unit,
                                         assets=self._project_assets,
                                         media_types=self._project_media_types,
                                         source_documents=tuple(self._source_documents))
            self.project_path = path
            self.project_id = project.project_id
            self.created_at = project.created_at
            self.dirty = False
            self._remember_recent_project(path)
            self._update_window_title()
            self.statusBar().showMessage(f"Saved {path.name}", 4000)
            return True
        except (ValueError, OSError) as exc:
            self.report_error(f"Could not save project: {exc}")
            return False

    def _confirm_discard(self):
        if not self.dirty:
            return True
        answer = QMessageBox.question(self, "Unsaved Changes", "Save changes before continuing?",
                                      QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard |
                                      QMessageBox.StandardButton.Cancel)
        if answer == QMessageBox.StandardButton.Cancel:
            return False
        if answer == QMessageBox.StandardButton.Save:
            return bool(self.save_project())
        return True

    def _reset_canvases(self):
        while self.viewport_grid.count():
            item = self.viewport_grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
        self._canvases = {state.viewport_id: ViewportCanvas(self, state) for state in self.layout.viewports}

    def closeEvent(self, event):  # noqa: N802
        self._cancel_unresolved_skin_preview()
        if self._confirm_discard():
            self.close_viewer_morph_reference_preview()
            self._cancel_weight_occlusion_preparation("scene changed")
            self.stop_animation_playback()
            timer = getattr(self, "_session_save_timer", None)
            if timer is not None:
                timer.stop()
            self._save_application_session()
            self.stop_live_mesh()
            self._release_gpu_shared_buffers()
            event.accept()
        else:
            event.ignore()

    def mark_dirty(self):
        self.dirty = True
        self._update_window_title()
        self._schedule_session_save()

    def _update_window_title(self):
        title = self.project_path.name if self.project_path else "Untitled"
        marker = " *" if self.dirty else ""
        self.setWindowTitle(f"Nexus Studio \u2014 {title}{marker}")

    def update_status(self):
        if hasattr(self, "layout"):
            active = next((state for state in self.layout.viewports
                           if state.viewport_id == self.layout.active_viewport_id), None)
            view = active.view_type.title() if active else "No view"
            view_count = 1 if self.layout.maximized_viewport_id else self.layout.visible_count
            self.statusBar().showMessage(
                f"Nexus Studio  |  {len(self.scene.objects)} objects  |  {view}  |  "
                f"{view_count} view(s)"
            )

    def report_error(self, message: str):
        self.statusBar().showMessage(message, 10000)
        QMessageBox.warning(self, "Nexus Studio", message)


def main(argv: list[str] | None = None) -> int:
    # Request a broadly supported desktop OpenGL profile before Qt creates any
    # viewport contexts. The shader path intentionally targets GLSL 1.20.
    surface_format = QSurfaceFormat()
    surface_format.setRenderableType(QSurfaceFormat.RenderableType.OpenGL)
    surface_format.setVersion(2, 1)
    surface_format.setDepthBufferSize(24)
    QSurfaceFormat.setDefaultFormat(surface_format)
    software_graphics = software_graphics_requested(
        Path(__file__).resolve().parents[1], os.environ
    )
    if software_graphics:
        # Must be set before QApplication exists. Used by diagnostic builds only.
        QApplication.setAttribute(Qt.ApplicationAttribute.AA_UseSoftwareOpenGL)
    # Windows otherwise groups a Python-launched build under a generic host
    # process in the taskbar. Give Nexus its own stable shell identity.
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "NexusSystems.NexusStudio"
            )
        except (AttributeError, OSError):
            pass
    application = QApplication(argv if argv is not None else sys.argv)
    application.setApplicationName("Nexus Studio")
    application.setOrganizationName("Aurora Systems")
    app_data = Path(QStandardPaths.writableLocation(
        QStandardPaths.StandardLocation.AppDataLocation
    ))
    copy_missing_user_files(app_data.parent / "Aurora Nexus", app_data)
    log_directory = app_data / "logs"
    logger, _ = configure_diagnostics(log_directory)
    install_exception_logging(logger)
    logger.info("Nexus Studio standalone session started; version=%s platform=%s python=%s Qt=%s",
                __version__, sys.platform, platform.python_version(), qVersion())
    logger.info("Viewport graphics mode: %s",
                "software OpenGL (graphics driver bypassed)" if software_graphics else "graphics driver")
    application.aboutToQuit.connect(lambda: logger.info("Nexus Studio standalone session ended"))
    branding_candidates = tuple(filter(None, (
        Path(getattr(sys, "_MEIPASS")) / "nexus-art"
        if getattr(sys, "_MEIPASS", None) else None,
        Path(sys.executable).resolve().parent / "nexus-art",
        Path(__file__).resolve().parents[1] / "build_files" / "nexus_studio" / "branding",
    )))
    branding_dir = next((directory for directory in branding_candidates
                         if (directory / "Nexus_Emblem_Clean.png").is_file()), None)
    splash = None
    if branding_dir is not None:
        icon_file = branding_dir / "NS_Emblem_Clean.ico"
        if not icon_file.is_file():
            icon_file = branding_dir / "Nexus_Emblem_Clean.png"
        icon = QIcon(str(icon_file))
        application.setWindowIcon(icon)
        logo = QPixmap(str(branding_dir / "Nexus_Banner.png"))
        if not logo.isNull():
            splash_pixmap = QPixmap(1050, 420)
            splash_pixmap.fill(QColor("#090c16"))
            fitted_logo = logo.scaled(720, 281, Qt.AspectRatioMode.KeepAspectRatio,
                                      Qt.TransformationMode.SmoothTransformation)
            painter = QPainter(splash_pixmap)
            painter.drawPixmap((splash_pixmap.width() - fitted_logo.width()) // 2,
                               (splash_pixmap.height() - fitted_logo.height()) // 2, fitted_logo)
            version_font = QFont("Segoe UI")
            version_font.setPixelSize(17)
            painter.setFont(version_font)
            painter.setPen(QColor("#a9bdc8"))
            painter.drawText(splash_pixmap.rect().adjusted(0, 0, -24, -18),
                             Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom,
                             f"Version {__version__}")
            painter.end()
            splash = QSplashScreen(splash_pixmap, Qt.WindowType.WindowStaysOnTopHint)
            splash.show()
            application.processEvents()
    window = NexusMainWindow()
    if branding_dir is not None:
        window.setWindowIcon(icon)
    window.show()
    if splash is not None:
        # Draw the main window first, so the full delay follows a finished start.
        # Clicking the splash still closes it early.
        application.processEvents()
        QTimer.singleShot(_SPLASH_DELAY_MS, splash, splash.close)
    return application.exec()
