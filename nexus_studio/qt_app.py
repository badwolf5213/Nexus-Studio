# SPDX-License-Identifier: GPL-2.0-or-later
"""Initial Nexus-owned desktop shell for the standalone modeling foundation."""

from __future__ import annotations

import math
import re
import hashlib
import itertools
import json
import logging
import copy
import mimetypes
import os
import platform
import subprocess
import sys
import tempfile
import threading
import uuid
from collections import defaultdict
from pathlib import Path

try:
    from PySide6.QtCore import (
        QByteArray, QBuffer, QEvent, QIODevice, QPointF, QRect, QRectF, QSettings, QSize, QUrl,
        QStandardPaths, QThreadPool, Qt, QSignalBlocker, QTimer, Slot, qVersion,
    )
    from PySide6.QtGui import (
        QStandardItem, QStandardItemModel, QAction, QBrush, QColor, QDesktopServices, QFont, QIcon, QImage, QImageReader, QKeySequence, QLinearGradient,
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
        QToolButton, QToolTip,
        QTableWidget, QTableWidgetItem, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget, QSlider,
    )
except ImportError as exc:  # pragma: no cover - requires optional desktop dependency
    raise RuntimeError(
        "The Nexus standalone desktop needs PySide6. Install the optional UI dependency "
        "from requirements-standalone-ui.txt."
    ) from exc

from .auto_recovery import AutoRecoveryEntry, AutoRecoveryStore
from .nyx_openrouter import OpenRouterProvider
from .nyx_openrouter_panel import OpenRouterPanel
from .background_workers import (
    _AliceAuthWorker, _AliceRequestWorker, _AutoRecoveryWorker, _ExportWorker, _ImportWorker,
    _LiveMeshBuildWorker, _MAX_UV_PREVIEW_IMAGE_PIXELS,
)
from .appearance import style_color, style_sheet, view_color
from .panel_widgets import CollapsibleSection, _ButtonGrid, _STYLE, _TITLE_BAR_COLORS
from .garment_cloth_panel import GarmentClothPanel
from .ready_made_weights_panel import ReadyMadeWeightsPanel
from .shapes import SHAPES, shape_name
from .attach_tools import AttachTools
from .axis_tools import AxisTools
from .constraints import Constraint
from .preserve_uvs import KeptUvs, MOVES as PRESERVING
from .group_tools import GroupTools
from .groups import selection_target, selection_targets, surfaces_of
from .light_tools import LightBox, LightPanel, LightTools
from .lights import FRAGMENT as LIGHT_FRAGMENT, MOST as MOST_LIGHTS, VERTEX as LIGHT_VERTEX, uniforms as light_uniforms
from .line_models import is_flat, surface_maker
from .pivot_tools import PivotTools
from .type_in import TypeIn
from .select_tools import ALL_TIP, DROP_TIP, INVERT_TIP, NONE_TIP, SelectTools
from .snap_tools import SnapTools
from .tool_row import ToolRow
from .splash import StartupSplash
from .toolbar_icons import toolbar_icon
from .focus_tools import (
    ISOLATE_TIP, FocusButton, everything_bounds, focus_view, in_sight, middle, selection_bounds, selection_size,
)
from .view_menu import ViewsButton
from .deform_tools import DeformPanel
from .deforms import DEFAULTS as DEFORMS, NAMES as DEFORM_NAMES
from .drag_tools import DragTools
from .array_tools import TIPS as ARRAY_TIPS
from .arrays import KINDS as ARRAYS
from .measuring import TIP as MEASURE_TIP, MeasureTool
from .picture_tools import TIP as PICTURES_TIP, PictureTools
from .mirror_tools import SymmetryPanel
from .edit_levels import stack as modifier_rows
from .ffd import NAMES as CAGES
from .ffd_tools import FfdPanel
from .modifier_list import ModifierActions, ModifierList
from .modifier_stack import base_name
from .edit_gizmos import CENTER, EditGizmos, RING, SIZE, handle_at
from .smoothing_tools import SmoothingPanel, SmoothingTools
from .layer_tools import LayerPanel
from .layers import frozen_object_ids, how_to_unfreeze, layer_of
from .line_tools import LinePanel, LineTools, line_weights
from .roof_tools import RoofBox, RoofPanel
from .stair_tools import RailingPanel, StairBox
from .wall_tools import WallBox, WallPanel
from .walls import shown_scene as with_openings, together
from .shape_drawing import ShapeDrawing, ShapeSettingsPanel, ShapeSizer, draw_in_view_box, font_box
from .soft_selection import (
    SoftSelection, farthest_distance, component_vertices, local_points, selection_weights, transformed_points, world_points,
)
from .view_rotation_controls import ViewRotationControls
from . import command_column
from .uv_checker import CHECKER, CheckerView, checker_picture
from .main_prim_panel import MainPrimPanel, TIP as MAIN_TIP
from .uv_editor_window import UvEditorWindow, help_for
from .lod_tools import LodPanel, LodTools
from .optimize import OPTIMIZE
from .optimize_tools import OPTIMIZE_TIP, OptimizePanel, patiently
from .slice_tools import SLICE_TIP, SlicePanel
from .crease_tools import CreaseTools
from . import setup_update, work_folders
from .check_tools import CHECK_TIP, CheckPanel, CheckTools
from .upload_models import companions, refusal as upload_refusal
from . import uv_page
from .uv_layouts import MAP_NAME, refusal
from .uv_pictures import MOST_MATERIALS, with_picture
from .uv_tools import UvTools
from .uvw_tools import UvwTools
from .user_data_migration import copy_missing_settings, copy_missing_user_files
from .anim_export import AnimExportError, export_sl_anim
from .bvh_export import BvhExportError, export_bvh
from .alice_service import AliceError, AliceProposal, AliceService, ChatGPTWorkspaceProvider, redact_error
from .diagnostics import configure_diagnostics, install_exception_logging
from .graphics_mode import SOFTWARE_GRAPHICS_VARIABLE, software_graphics_requested
from .start_check import StartCheck, load_software_opengl
from .collada_export import (
    EXPORT_PROFILES, rigged_collada_preflight,
    _collada_controller_review_approved,
)
from .operations import OperationEngine, OperationRequest
from .part_tools import PartTools
from .poly_tool_panels import PolyPanel, PolyTools
from .preferences import DEFAULTS as PREFERENCE_DEFAULTS, Preferences
from .scene import Scene
from .loft_tools import LoftPanel
from .sweep_tools import SweepPanel
from .rigging import (
    Skeleton, decompose_rigid_affine_matrix, compose_rigid_affine_matrix,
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
from .scene_project import load_scene_project
from .source_documents import SourceDocument
from .fbx_options import FbxOptions
from .skeleton_import import SkeletonImportError, import_skeleton_file
from .live_mesh import LiveMeshClient, LiveMeshError, capture_snapshot_source
from .text_geometry import create_text_mesh
from .build_version import full_version
from . import saving, update_install
from .saving_tools import Saving, SavingPage
from .update_window import (
    MODE as UPDATE_MODE, MODES as UPDATE_MODES, InstallWindow, Updates, run_helper, run_install, run_uninstall,
)
from .viewport import ViewportLayout, ViewportState
from .viewport_render import (
    ViewportRenderError, _transform_point, _world_matrices, object_world_matrix,
    object_world_origin,
    pick_scene, project_reference_surface, project_reference_surfaces, project_scene, project_world_point,
    hidden_object_ids, orbit_viewport, projected_components_in_rect, projected_object_rects, project_mesh_preview_edges,
    scene_bounds, view_axes, viewport_drag_delta,
    rotate_object_world, translate_object_world,
)
from .weight_painting_workers import (
    _WeightOcclusionWorker, _WeightPreviewWorker, _WeightStrokeOcclusionWorker, _WeightTransferWorker,
    _weight_brush_stamps,
)
from .weight_reduction import (
    WeightReductionError, apply_weight_reduction_to_export_snapshot,
)
from .skin_transfer import (
    _TriangleTree,
    compare_collada_controller_to_unresolved_maps,
)
from .weight_occlusion import (
    MAX_VISIBLE_SURFACE_TRIANGLES, MAX_VISIBLE_SURFACE_VERTICES,
    VisibilityTreeCache,
)
from .clothing_fit import ClothingFitBatchReport, fit_vertex_states, _fit_fingerprint
from .clothing_fit_workers import _ClothingFitWorker, _GeometryFitWorker
from .skin_mirror import match_mirrored_vertices
from .gpu_viewport import (
    MeshDisplayCache, _triangulate, build_grid_buffer, build_mesh_geometry, point_pull, view_projection,
)


# How long the splash screen stays up once the main window is open.
_SPLASH_DELAY_MS = 3000
_START_CHECK_MS = 2000


# Embedded project media is kept in memory so a scene edit can be saved without
# dropping textures. Keep this UI-side working set bounded until project assets
# are streamed directly between archives.
_MAX_EDITABLE_PROJECT_ASSET_BYTES = 512 * 1024 * 1024
_MAX_DIFFUSE_TEXTURE_BYTES = 256 * 1024 * 1024
_MAX_DIFFUSE_TEXTURE_PIXELS = 67_108_864
_MAX_GPU_TEXTURE_CACHE_BYTES = 128 * 1024 * 1024
_MAX_GPU_TEXTURE_CACHE_IMAGES = 16
_MAX_CPU_TEXTURE_TRIANGLES_PER_FRAME = 50_000
_MAX_RECENT_PROJECTS = 10
MAX_SYNC_VISIBLE_STROKE_TRIANGLES = 20_000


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


def lit_program(owner):
    """The shader program of lights.py, or ``None`` when the graphics driver does not take it."""
    program = QOpenGLShaderProgram(owner)
    if not (program.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Vertex, LIGHT_VERTEX)
            and program.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Fragment, LIGHT_FRAGMENT)):
        return None
    for place, name in enumerate(("a_position", "a_normal", "a_color", "a_uv")):
        program.bindAttributeLocation(name, place)
    return program if program.link() else None


XRAY = 0.3  # how much of a surface is left in the X-Ray view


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
        self._orbit = None
        self._view_controls = ViewRotationControls(self)
        self._edit_gizmos = EditGizmos(self)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self._frame = None
        self._cpu_texture_note = None
        self._program = None
        self._gl = None
        self._gpu_ready = False
        self._gpu_error = ""
        self._gpu_error_logged = False
        self._light_program = None  # made when the first light shines; False when the driver cannot
        self._geometry_signature = None
        self._geometry = None
        self._grid_signature = None
        self._grid_vertices = 0
        self._grid_buffer = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)
        self._picture_buffer = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)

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
                uniform float u_point_size;
                uniform float u_point_pull;
                varying vec2 v_uv;
                varying vec4 v_color;
                void main() {
                    gl_Position = u_mvp * vec4(a_position, 1.0);
                    gl_Position.z -= u_point_pull;
                    gl_PointSize = u_point_size;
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
            if not self._picture_buffer.create():
                raise RuntimeError("OpenGL could not allocate the reference picture buffer")
            self._picture_buffer.setUsagePattern(QOpenGLBuffer.UsagePattern.DynamicDraw)
            self.context().aboutToBeDestroyed.connect(self._cleanup_gl)
            self._gpu_ready = True
            self.window._log_graphics_details(self._gl)
        except Exception as exc:  # Driver/API failures must not prevent project access.
            self._record_gpu_failure("initialization", exc)
            self._gpu_ready = False

    def _lit_program(self):
        """The program that shines the lights of the scene, or ``None`` for the usual even light."""
        lamps = self.window.light_tools.lamps() if self.state.shading == "solid" else []
        if not lamps or self._light_program is False:
            return None
        if self._light_program is None:
            self._light_program = lit_program(self) or False
            if not self._light_program:
                logging.getLogger("nexus_studio").warning("The lights cannot be shown in the views on this computer")
                self.window.statusBar().showMessage("This computer cannot show lights in the views. Paint Light still works.", 15000)
                return None
        program = self._light_program
        program.bind()
        program.setUniformValue("u_mvp", QMatrix4x4(*sum(view_projection(
            self.state, max(1, self.width()), max(1, self.height())), ())))
        program.setUniformValue1f("u_background", self.window.scene.background_light)
        program.setUniformValue1i("u_light_count", min(len(lamps), MOST_LIGHTS))
        for name, values in light_uniforms(lamps).items():
            program.setUniformValue(name, QVector4D(*values))
        program.setUniformValue1i("u_use_texture", 0)
        return program

    def _draw_surfaces(self, triangle_buffer, textured_buffers):
        """The models themselves, plain ones first and then those that wear a picture."""
        self._program.setUniformValue1i("u_lighting", 0 if self.state.shading == "material" else 1)
        if self.state.xray:  # as thin as glass, and nothing behind it is hidden
            self._gl.glEnable(0x0BE2)
            self._gl.glBlendColor(0.0, 0.0, 0.0, XRAY)
            self._gl.glBlendFuncSeparate(0x8003, 0x8004, 0, 1)  # by the constant alpha; the view itself stays solid
            self._gl.glDepthMask(False)
        try:
            self._draw_models(triangle_buffer, textured_buffers)
        finally:
            if self.state.xray:
                self._gl.glDepthMask(True)
                self._gl.glDisable(0x0BE2)

    def _draw_models(self, triangle_buffer, textured_buffers):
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
        if self._picture_buffer.isCreated():
            self._picture_buffer.destroy()
        for program in (self._program, self._light_program):
            if program:
                program.removeAllShaders()
        self._light_program = None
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
            grid_signature = (self.state.view_type, self.state.grid_visible, self.state.grid_square,
                              self.state.target, self.state.distance, self.window.light_mode)
            if self._grid_signature != grid_signature:
                grid_data, self._grid_vertices = (
                    build_grid_buffer(self.state, self._view_color_f(57, 67, 81))
                    if self.window.light_mode else build_grid_buffer(self.state))
                self._upload(self._grid_buffer, grid_data)
                self._grid_signature = grid_signature
            self._gl.glClearColor(*self._view_color_f(27, 33, 43))
            self._gl.glClear(0x00004000 | 0x00000100)
            self._gl.glEnable(0x0B71)  # depth test
            self._gl.glDisable(0x0B44)  # keep open surfaces visible from either side
            matrix = view_projection(self.state, max(1, self.width()), max(1, self.height()))
            self._program.bind()
            self._program.setUniformValue("u_mvp", QMatrix4x4(*sum(matrix, ())))
            self._program.setUniformValue1i("u_lighting", 0)
            self._program.setUniformValue1i("u_use_texture", 0)
            self._draw_pictures(front=False)
            if self._grid_vertices:
                self._gl.glDisable(0x0B71)  # grid is a background guide, not an occluder
                self._draw(self._grid_buffer, self._grid_vertices, 7, 0x0001, 0, 0, 3)
                self._gl.glEnable(0x0B71)
            if self.state.shading != "wireframe" and (
                self._geometry.triangle_vertices or self._geometry.textured_vertex_counts
            ):
                usual = self._program
                self._program = self._lit_program() or usual
                try:
                    self._draw_surfaces(triangle_buffer, textured_buffers)
                finally:
                    self._program = usual
                    self._program.bind()
            if self._geometry.edge_vertices:
                self._gl.glDepthFunc(0x0203)  # GL_LEQUAL keeps coplanar selection edges visible
                if self._geometry.regular_edges:
                    self._draw(regular_edge_buffer, len(self._geometry.regular_edges) // 12,
                               3, 0x0001, 0, 0, 0, (0.10, 0.13, 0.17, 1.0))
                if self._geometry.selected_edges:
                    self._draw(selected_edge_buffer, len(self._geometry.selected_edges) // 12,
                               3, 0x0001, 0, 0, 0,
                               self._view_color_f(36, 207, 193) if self.window.light_mode
                               else (0.14, 0.82, 0.76, 1.0))
                self._gl.glDepthFunc(0x0201)  # restore GL_LESS for the next frame's geometry
            if self._geometry.point_vertices:
                # QOpenGLFunctions has no glPointSize; the shader sets the size.
                self._gl.glEnable(0x8642)  # GL_PROGRAM_POINT_SIZE
                count = self._geometry.point_vertices
                point_size = 7.0 if count <= 1000 else 4.0 if count <= 4000 else 2.0  # keep dense meshes visible
                self._program.setUniformValue1f("u_point_pull", point_pull(
                    self.state, max(1, self.width()), max(1, self.height()), point_size))
                if self.window.light_mode:
                    # Pale points need a dark rim on a pale background.
                    self._gl.glDepthFunc(0x0203)
                    self._program.setUniformValue1f("u_point_size", point_size + 3.0 if point_size > 4.0 else point_size + 1.0)
                    self._draw(point_buffer, self._geometry.point_vertices, 7, 0x0000, 0, 0, 0,
                               (0.05, 0.08, 0.11, 1.0))
                self._program.setUniformValue1f("u_point_size", point_size)
                self._draw(point_buffer, self._geometry.point_vertices, 7, 0x0000, 0, 0, 3)
                self._program.setUniformValue1f("u_point_pull", 0.0)
                self._gl.glDepthFunc(0x0201)
            self._draw_pictures(front=True)
            self._program.release()
            self._draw_labels()
        except Exception as exc:
            self._record_gpu_failure("rendering", exc)
            self._gpu_ready = False
            self._paint_cpu_fallback()

    def _draw_pictures(self, front: bool):
        """Reference pictures, behind everything or over everything. They never hide a model by depth."""
        pictures = self.window.picture_tools.triangles(self, front)
        if not pictures:
            return
        self._gl.glDisable(0x0B71)
        self._gl.glEnable(0x0BE2)  # blending; the view itself stays solid
        self._gl.glBlendFuncSeparate(0x0302, 0x0303, 1, 0x0303)
        for asset_id, opacity, data in pictures:
            texture, error = self.window._gpu_texture_for(asset_id)
            if texture is None:
                if error:
                    self.window._gpu_texture_errors[asset_id] = error
                continue
            self._upload(self._picture_buffer, data)
            texture.bind(0)
            self._program.bind()
            self._program.setUniformValue1i("u_use_texture", 1)
            self._program.setUniformValue1i("u_diffuse_texture", 0)
            self._draw(self._picture_buffer, 6, 12, 0x0004, 0, 3, 6, (1.0, 1.0, 1.0, opacity), uv_offset=10)
            texture.release()
        self._program.setUniformValue1i("u_use_texture", 0)
        self._gl.glDisable(0x0BE2)
        self._gl.glEnable(0x0B71)

    def _view_color(self, *rgb) -> QColor:
        return QColor(*view_color(rgb, self.window.light_mode))

    def _view_color_f(self, *rgb) -> tuple[float, float, float, float]:
        red, green, blue = view_color(rgb, self.window.light_mode)
        return red / 255, green / 255, blue / 255, 1.0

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
                painter.setPen(QPen(self._view_color(*line.color), line.width))
                painter.drawLine(QPointF(*line.start), QPointF(*line.end))
        if self.window._gpu_texture_errors:
            painter.setPen(self._view_color(255, 198, 109))
            reason = next(iter(self.window._gpu_texture_errors.values()))
            painter.drawText(10, 44, f"Texture preview: {reason[:100]}")
        if self.window.layout.active_viewport_id == self.state.viewport_id:
            painter.setPen(QPen(self._view_color(57, 201, 183), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(self.rect().adjusted(1, 1, -2, -2))
        self._draw_interaction_overlay(painter)
        self._draw_weight_legend(painter)
        self._draw_fit_legend(painter)
        self._view_controls.draw(painter)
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
            painter.setPen(QPen(self._view_color(67, 210, 194), 1, Qt.PenStyle.DashLine))
            painter.setBrush(QColor(54, 191, 178, 42))
            painter.drawRect(rectangle)
        self.window.crease_tools.draw(painter, self)
        self.window.uv_tools.draw(painter, self)
        self._edit_gizmos.draw(painter)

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
            painter.fillRect(self.rect(), self._view_color(*frame.background))
            for line in frame.grid:
                painter.setPen(QPen(self._view_color(*line.color), line.width))
                painter.drawLine(QPointF(*line.start), QPointF(*line.end))
            for face in frame.faces:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(_color(face.color))
                painter.drawPolygon(QPolygonF([QPointF(*point) for point in face.points]))
            for line in frame.edges:
                painter.setPen(QPen(self._view_color(*line.color), line.width))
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
            self._view_controls.draw(painter)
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
                self.window._drawn_scene(), self.state,
                max(1, self.width()), max(1, self.height()),
                weight_visualization=weight_view, weight_values=weight_values,
                fit_visualization=fit_view, gray_frozen=self.window.gray_frozen,
                all_points=self.window.drag_tools.tool != "paint", scene_lights=self.window.light_tools.shown,
            )
            self._frame = frame
            painter.fillRect(self.rect(), self._view_color(*frame.background))
            self.window.picture_tools.paint(painter, self, front=False)
            for line in frame.grid:
                painter.setPen(QPen(self._view_color(*line.color), line.width))
                painter.drawLine(QPointF(*line.start), QPointF(*line.end))
            if self.state.shading != "wireframe":
                painter.setOpacity(XRAY if self.state.xray else 1.0)
                for face in frame.faces:
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(_color(face.color))
                    painter.drawPolygon(QPolygonF([QPointF(*point) for point in face.points]))
                self._cpu_texture_note = self._paint_cpu_texture_faces(painter, frame)
                painter.setOpacity(1.0)
            for line in frame.edges:
                painter.setPen(QPen(self._view_color(*line.color), line.width))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawLine(QPointF(*line.start), QPointF(*line.end))
            if preview_edges is not None:
                for line in project_mesh_preview_edges(
                        self.window.scene, preview_edges[0], preview_edges[1], self.state,
                    max(1, self.width()), max(1, self.height()), color=preview_edges[2],
                    vertex_states=preview_edges[3]):
                    painter.setPen(QPen(self._view_color(*line.color), line.width))
                    painter.drawLine(QPointF(*line.start), QPointF(*line.end))
            for vertex in frame.vertices:
                painter.setPen(QPen(QColor("#0d141c"), 1))
                painter.setBrush(QColor("#39c9b7") if vertex.selected else QColor("#e4f2f4"))
                painter.drawEllipse(QPointF(*vertex.point), 4.0, 4.0)
            self.window.picture_tools.paint(painter, self, front=True)
            painter.fillRect(7, 7, 94, 22, QColor(13, 20, 28, 218))
            painter.setPen(QColor("#d8e9ed"))
            painter.drawText(15, 23, frame.view_name.upper())
            if self._gpu_error:
                painter.setPen(self._view_color(230, 185, 111))
                painter.drawText(10, 44, "OpenGL unavailable; CPU fallback (hover for details)")
                if self._cpu_texture_note:
                    painter.drawText(10, 62, self._cpu_texture_note)
            if self.window.layout.active_viewport_id == self.state.viewport_id:
                painter.setPen(QPen(self._view_color(57, 201, 183), 2))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(self.rect().adjusted(1, 1, -2, -2))
            self._draw_interaction_overlay(painter)
            self._draw_weight_legend(painter)
            self._draw_fit_legend(painter)
            self._view_controls.draw(painter)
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
        scene = self.window._drawn_scene()
        triangles_drawn = 0
        saw_missing_uv = False
        saw_bad_image = None
        for projected_face in frame.faces:
            obj = scene.objects.get(projected_face.object_id)
            if obj is None:
                continue
            mesh = (obj.shown_mesh()
                    if obj.spline is not None or not (scene.component_object_id == obj.id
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
        if self._view_controls.press(event) or self._edit_gizmos.press(event):
            return
        if self.window._viewer_morph_reference_preview is not None:
            self._press_point = None
            self._selection_rect = None
            self._right_press_point = None
            self._drag_button = event.button()
            self._last = event.position()
            self._orbit = ({"pivot": None, "moved": False, "axis": self._ring_pressed(event)}
                           if self._is_orbit_press(event) else None)
            if self.isVisible():
                self.grabMouse()
            event.accept()
            return
        self.window.activate_viewport(self.state.viewport_id)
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
        self._orbit = None
        if self._is_orbit_press(event):
            self._begin_orbit(event)
        elif event.button() == Qt.MouseButton.LeftButton and self.window.shape_drawing.active:
            self.window.shape_drawing.press(self, event.position(), **self._drawing_keys(event))
        elif event.button() == Qt.MouseButton.LeftButton:
            if self.window._weight_paint_enabled:
                self.window._begin_weight_stroke(self, event.position())
                self._press_point = None
            else:
                self._press_point = event.position()
                self._press_additive = self._selection_change(event)
                # Ctrl and Alt always mean "change the selection", even on top of a handle.
                changing = event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)
                copying = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
                if not changing and self.window._begin_transform_drag(self, event.position(), copying=copying):
                    self._press_point = None
        if self.isVisible():
            self.grabMouse()
        event.accept()

    def _is_orbit_press(self, event) -> bool:
        """Alt + middle-drag as in 3ds Max, right-drag, or left-drag while Rotate View is on."""
        if event.button() == Qt.MouseButton.RightButton:
            return True
        if event.button() == Qt.MouseButton.MiddleButton:
            return bool(event.modifiers() & Qt.KeyboardModifier.AltModifier)
        return event.button() == Qt.MouseButton.LeftButton and self.window.rotate_view_action.isChecked()

    @staticmethod
    def _drawing_keys(event) -> dict[str, bool]:
        return {"square": bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier),
                "straight": bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)}

    @staticmethod
    def _selection_change(event):
        """Ctrl adds or takes away one by one, Alt only takes away. Shift still adds."""
        if event.modifiers() & Qt.KeyboardModifier.AltModifier:
            return "remove"
        return bool(event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier))

    def _ring_pressed(self, event) -> str | None:
        """Return the turning ring a left press landed on; it limits the drag to one direction."""
        if event.button() != Qt.MouseButton.LeftButton:
            return None
        return self._view_controls.ring_at(event.position())

    def _begin_orbit(self, event):
        axis = self._ring_pressed(event)
        self._orbit = {"press": event.position(), "pivot": None, "moved": False, "axis": axis,
                       "click_selects": (event.button() == Qt.MouseButton.LeftButton and axis is None
                                         and not self.window._weight_paint_enabled),
                       "additive": self._selection_change(event)}
        if event.button() == Qt.MouseButton.RightButton:
            self._right_press_point = event.position()

    def _orbit_moved(self, position: QPointF) -> bool:
        """Turn the view for one mouse move; a tiny wobble still counts as a click."""
        orbit = self._orbit
        if not orbit["moved"]:
            travel = position - orbit["press"]
            if math.hypot(travel.x(), travel.y()) < 5.0:
                return False
            orbit["moved"] = True
            if self.state.view_type != "perspective":
                self.window.statusBar().showMessage(
                    f"{self.state.view_type.title()} is a flat view and stays still. "
                    "Drag the view cube in its corner to turn it.", 5000)
            else:
                orbit["pivot"] = self.window.orbit_pivot(self)
        delta = position - self._last
        self._last = position
        if not orbit_viewport(self.state, max(1, self.width()), max(1, self.height()),
                              0.0 if orbit["axis"] == "over" else delta.x(),
                              0.0 if orbit["axis"] == "around" else delta.y(), orbit["pivot"]):
            return False
        self.window.mark_dirty()
        return True

    def mouseMoveEvent(self, event):  # noqa: N802
        if self._view_controls.move(event) or self._edit_gizmos.move(event):
            return
        if self.window._viewer_morph_reference_preview is not None:
            state = self.window._viewer_reference_viewport(self.state.viewport_id)
            if state is None:
                return
            if self._drag_button == Qt.MouseButton.MiddleButton:
                delta = event.position() - self._last
                self._pan(delta.x(), delta.y(), state=state)
            elif self._orbit is not None and state.view_type == "perspective":
                delta = event.position() - self._last
                axis = self._orbit["axis"]
                orbit_viewport(state, max(1, self.width()), max(1, self.height()),
                               0.0 if axis == "over" else delta.x(),
                               0.0 if axis == "around" else delta.y())
            else:
                return
            self._last = event.position()
            self.update()
            event.accept()
            return
        if self._orbit is not None:
            if self._orbit_moved(event.position()):
                self.update()
                self.window.update_status()
            event.accept()
            return
        if self.window.shape_drawing.active and self._drag_button in (
                Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton):
            self.window.shape_drawing.move(self, event.position(), **self._drawing_keys(event))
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
        else:
            return
        self._last = event.position()
        self.update()
        self.window.update_status()
        event.accept()

    def mouseReleaseEvent(self, event):  # noqa: N802
        button = event.button()
        if self._view_controls.release(event) or self._edit_gizmos.release(event):
            return
        if self.window._viewer_morph_reference_preview is not None:
            self._press_point = None
            self._selection_rect = None
            self._right_press_point = None
            self._orbit = None
            self._drag_button = Qt.MouseButton.NoButton
            if QWidget.mouseGrabber() is self:
                self.releaseMouse()
            self.update()
            event.accept()
            return
        show_context_menu = False
        orbit, self._orbit = self._orbit, None
        try:
            if orbit is not None and button == Qt.MouseButton.LeftButton:
                if orbit["click_selects"] and not orbit["moved"]:
                    self._select_at(event.position(), additive=orbit["additive"])
            elif button == Qt.MouseButton.LeftButton and self.window.shape_drawing.active:
                self.window.shape_drawing.release(self, event.position(), **self._drawing_keys(event))
            elif button == Qt.MouseButton.LeftButton:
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
                    if not self.window._finish_transform_drag(self, event.position()):
                        self._select_under_gizmo(event.position())
            elif button == Qt.MouseButton.RightButton and self._right_press_point is not None:
                start = self._right_press_point
                show_context_menu = not (orbit is not None and orbit["moved"]) and math.hypot(
                    event.position().x() - start.x(), event.position().y() - start.y()
                ) < 5.0
                if show_context_menu and self.window.shape_drawing.active:
                    show_context_menu = False
                    self.window.shape_drawing.step_back(drop=False)
                elif show_context_menu and self.window.line_tools.clicking:
                    show_context_menu = False
                    self.window.line_tools.set_adding(False)
                elif show_context_menu and self.window.measuring.on:
                    show_context_menu = False
                    self.window.measuring.set_on(False)
                elif show_context_menu and self.window.picture_tools.on:
                    show_context_menu = False
                    self.window.picture_tools.set_on(False)
                elif show_context_menu and self.window.drag_tools.tool:
                    show_context_menu = False
                    if not self.window.drag_tools.line.finish():  # the first right click ends the cut, as in 3ds Max
                        self.window.drag_tools.set_tool(None)
                elif show_context_menu and self.window.attach_tools.on:
                    show_context_menu = False
                    self.window.attach_tools.set_on(False)
                elif show_context_menu and self.window.rotate_view_action.isChecked():
                    show_context_menu = False
                    self.window.rotate_view_action.setChecked(False)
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
        if event.key() == Qt.Key.Key_Escape and self._edit_gizmos.cancel():
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape and self.window.shape_drawing.active:
            self.window.shape_drawing.step_back()
            event.accept()
            return
        if self.window.shape_drawing.penned and self.window.shape_drawing.pen.points:
            if event.key() == Qt.Key.Key_Backspace:
                self.window.shape_drawing.pen.undo_point()
                event.accept()
                return
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.window.shape_drawing.pen.end()
                event.accept()
                return
        if self.window.drag_tools.line.first is not None and event.key() in (
                Qt.Key.Key_Escape, Qt.Key.Key_Backspace, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            cutter = self.window.drag_tools.line
            {Qt.Key.Key_Escape: cutter.drop, Qt.Key.Key_Backspace: cutter.undo_point}.get(event.key(), cutter.finish)()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape and self.window.line_tools.clicking:
            self.window.line_tools.set_adding(False)
            event.accept()
            return
        if self.window.picture_tools.on and event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Escape):
            if event.key() == Qt.Key.Key_Delete:
                self.window.picture_tools.remove()
            else:
                self.window.picture_tools.step_back()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape and self.window.uvw_tools.on:
            self.window.uvw_tools.set_on(False)
            event.accept()
            return
        if (event.key() == Qt.Key.Key_Delete and self.window.line_tools.numbers()
                and not self.window.shape_drawing.active):
            self.window.line_tools.delete_points()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Delete:
            if (self.window._move_drag is None and self.window.drag_tools.drag is None and self._drag_button == Qt.MouseButton.NoButton
                    and self.window._weight_stroke is None and self.window.shape_drawing.canvas is None
                    and not self.window.shape_drawing.pen.points):
                self.window.delete_selection()
            event.accept()
            return
        if (event.key() == Qt.Key.Key_Backspace and not self.window.shape_drawing.active
                and self.window._move_drag is None and self.window.drag_tools.drag is None
                and self.window.scene.selection_mode in ("vertex", "edge") and self.window.poly_tools.selection()):
            self.window.poly_tools.remove()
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
        if event.key() == Qt.Key.Key_Escape and self.window.measuring.on:
            self.window.measuring.step_back()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape and self.window.drag_tools.tool:
            if self.window.drag_tools.tool == "mirror":
                self.window.drag_tools.mirror.abandon()
            if self.window.drag_tools.tool == "array":
                self.window.drag_tools.array.abandon()
            self.window.drag_tools.set_tool(None)
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape and self.window.attach_tools.on:
            self.window.attach_tools.set_on(False)
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape and self.window.rotate_view_action.isChecked():
            self.window.rotate_view_action.setChecked(False)
            event.accept()
            return
        super().keyPressEvent(event)

    def contextMenuEvent(self, event):  # noqa: N802
        """Context menus are handled on right-button release to avoid platform ambiguity."""
        event.ignore()

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip and self._edit_gizmos.tip():
            QToolTip.showText(event.globalPos(), self._edit_gizmos.tip(), self)
            return True
        return super().event(event)

    def leaveEvent(self, event):  # noqa: N802
        self._view_controls.leave()
        self._edit_gizmos.leave()
        super().leaveEvent(event)

    def focusOutEvent(self, event):  # noqa: N802
        self._view_controls.stop()
        self._edit_gizmos.stop()
        self._orbit = None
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

    def _select_under_gizmo(self, point):
        """A plain click on a handle picks the part behind it, but never clears the selection."""
        mode = self.window.selection_mode.currentData()
        if mode not in {"vertex", "edge", "face"}:
            return
        try:
            hit = pick_scene(self.window.scene, self.state, max(1, self.width()), max(1, self.height()),
                             point.x(), point.y(), mode, validate_scene=False)
        except (ValueError, KeyError):
            return
        if hit is not None:
            self._select_at(point)

    def _select_at(self, point, additive=False):
        """Select what is under the pointer. ``additive`` is False, True or "remove"."""
        try:
            mode = self.window.selection_mode.currentData()
            hit = pick_scene(self.window.scene, self.state, max(1, self.width()), max(1, self.height()),
                             point.x(), point.y(), mode, validate_scene=False)
            if mode == "object":
                hit = selection_target(self.window.scene, hit)
                if self.window.attach_tools.on:
                    self.window.attach_tools.clicked(hit)
                    return
            if mode in {"face", "vertex", "edge"}:
                if hit is None:
                    if not additive:
                        self.window.scene.set_component_selection(
                            self.window.scene.component_object_id or self.window.scene.active_object_id, mode, [])
                else:
                    parts = (self.window.whole_part(*hit) if self.window._whole_part is not None
                             and mode in {"face", "edge"} else [hit[1]])
                    if (additive and self.window.scene.component_object_id == hit[0]
                            and self.window.scene.selection_mode == mode):
                        current = {
                            "vertex": self.window.scene.selected_vertex_indices,
                            "edge": self.window.scene.selected_edges,
                            "face": self.window.scene.selected_face_indices,
                        }[mode]
                        combined = list(current)
                        if additive == "remove" or (parts and hit[1] in combined):
                            taken = set(parts)
                            combined = [item for item in combined if item not in taken]
                        else:
                            present = set(combined)
                            combined.extend(item for item in parts if item not in present)
                    else:
                        combined = [] if additive == "remove" else list(parts)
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
                    elif additive != "remove":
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
            state.target = (tx, ty + dx * units_per_pixel, tz + dy * units_per_pixel)
        elif state.view_type == "bottom":
            tx, ty, tz = state.target
            state.target = (tx + dx * units_per_pixel, ty + dy * units_per_pixel, tz)
        elif state.view_type == "back":
            tx, ty, tz = state.target
            state.target = (tx + dx * units_per_pixel, ty, tz + dy * units_per_pixel)
        elif state.view_type == "right":
            tx, ty, tz = state.target
            state.target = (tx, ty - dx * units_per_pixel, tz + dy * units_per_pixel)
        else:
            # Slide along the screen, whichever way the camera has been turned.
            move = viewport_drag_delta(state, max(1, self.width()), max(1, self.height()),
                                       state.target, -dx, -dy)
            state.target = tuple(state.target[axis] + move[axis] for axis in range(3))
        if state is self.state:
            self.window.mark_dirty()


_LINE_HAS_POINTS = "A line has points, but no edges or polygons. Choose Vertex, or click Edit Points."
_MADE_FROM_LINE = ("This model is made from a line, so its polygons and edges are not editable yet. "
                   "Right-click it and choose Add Edit Poly, or Convert to Editable Poly, first.")


class NexusMainWindow(QMainWindow):
    def __init__(self, report=None):
        """``report(what, part done from 0 to 1)`` is called while the window is being made."""
        super().__init__()
        self._report_start = report or (lambda _what, _done: None)
        self._report_start("Reading your settings", 0.03)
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
        self.light_mode = self.settings.value("standalone/appearance", "dark") == "light"
        self._scene_generation = 0
        self._component_weight_cache = (None, None)
        self._edged_faces = False
        self.gray_frozen = True  # Display > Show Frozen in Gray
        self._whole_part = None  # "border" or "element" when a click takes all of it
        self._move_drag = None
        self.line_tools = LineTools(self)
        self.shape_drawing = ShapeDrawing(self)
        self.shape_sizer = ShapeSizer(self)
        self.light_tools = LightTools(self)
        self.smoothing_tools = SmoothingTools(self)
        self.snapping = SnapTools(self)
        self.pivot_tools = PivotTools(self)
        self.axis_tools = AxisTools(self)
        self.group_tools = GroupTools(self)
        self.select_tools = SelectTools(self)
        self.attach_tools = AttachTools(self)
        self.drag_tools = DragTools(self)
        self.poly_tools = PolyTools(self)
        self.part_tools = PartTools(self)
        self.crease_tools = CreaseTools(self)
        self.uv_tools = UvTools(self)
        self.uvw_tools = UvwTools(self)
        self.checker_view = CheckerView(self)
        self.lod_tools = LodTools(self)
        self.check_tools = CheckTools(self)
        self.measuring = MeasureTool(self)
        self.picture_tools = PictureTools(self)
        self._copy_next = False  # the Copy button: the next drag leaves the original behind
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
        self._openrouter_provider = OpenRouterProvider(alice_auth_root.with_name("OpenRouter"))
        self.alice_service.register_provider(self._openrouter_provider)
        chosen = self.settings.value("standalone/nyx_provider", self._chatgpt_provider.provider_id)
        self.alice_service.select_provider(
            chosen if chosen == self._openrouter_provider.provider_id else self._chatgpt_provider.provider_id)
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
        self._mesh_display_cache = MeshDisplayCache()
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
        self._report_start("Preparing the 3D views", 0.05)
        self._canvases = {state.viewport_id: ViewportCanvas(self, state) for state in self.layout.viewports}
        self._build_viewport_center()
        self._build_scene_explorer()
        self._build_command_panel()
        self._report_start("Setting up the UV editor and Nyx", 0.75)
        self._build_uv_editor()
        self._build_alice_panel()
        self._report_start("Adding menus and tool buttons", 0.76)
        self._build_menus()
        self._build_quick_access_toolbar()
        self._build_tool_row()
        self.type_in = TypeIn(self)
        self.statusBar().addPermanentWidget(self.type_in)
        self._build_view_keys()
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
        self.saving = Saving(self)
        self._auto_recovery_worker = None
        self._auto_recovery_busy = False
        self._auto_recovery_timer = QTimer(self)
        self._auto_recovery_timer.timeout.connect(self._create_auto_recovery_snapshot)
        self._configure_recovery_timer()
        self._apply_display_unit_ranges()
        self._report_start("Applying colors", 0.8)
        self._apply_appearance()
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
        # As in 3ds Max, leaving the Hierarchy tab makes the handles move objects again.
        self.command_tabs.currentChanged.connect(
            lambda index: self.command_tabs.tabText(index) == "Hierarchy" or self.pivot_tools.set_on(False))
        self.command_tabs.currentChanged.connect(self._page_changed)
        self.command_tabs.currentChanged.connect(  # and the frame of UVW Map stays with its tab
            lambda index: self.command_tabs.widget(index) is self.uv_material_scroll or self.uvw_tools.set_on(False))
        for section in self._command_sections().values():
            section.toggle.toggled.connect(lambda _expanded: self._schedule_session_save())
        self._report_start("Restoring your last layout", 0.94)
        self._restore_application_session()
        self._session_restoring = False

    def set_light_mode(self, enabled: bool):
        """Switch between the dark and light looks and remember the choice."""
        self.light_mode = bool(enabled)
        self.settings.setValue("standalone/appearance", "light" if self.light_mode else "dark")
        self._apply_appearance()

    def _apply_appearance(self):
        self.setStyleSheet(style_sheet(_STYLE, self.light_mode))
        self.appearance_action.setText("Dark Mode" if self.light_mode else "Light Mode")
        self.appearance_action.setToolTip(
            "Dark Mode\nSwitch Nexus back to dark colors" if self.light_mode
            else "Light Mode\nSwitch Nexus to a soft off-white background")
        for target, name in self._toolbar_icons:
            if target is self.appearance_action:
                name = "dark" if self.light_mode else "light"
            target.setIcon(toolbar_icon(name, self.light_mode))
        self.views_button.draw_icons()
        self.focus_button.draw_icons()
        self.command_tabs.show_icons(lambda name: toolbar_icon(name, self.light_mode))
        self._refresh_material_swatch()
        for canvas in (*self._canvases.values(), self.uv_canvas):
            canvas.update()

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
            if not self.settings.value("standalone/has_nexus_tab", False, type=bool):  # saved before there was a Nexus tab
                if not self.command_dock.isFloating():
                    self.tabifyDockWidget(self.command_dock, self.nexus_dock)
                    if self.alice_dock in self.tabifiedDockWidgets(self.command_dock):
                        self.tabifyDockWidget(self.nexus_dock, self.alice_dock)
                    self.command_dock.raise_()
        self._ensure_window_visible()
        try:
            index = int(self.settings.value("standalone/command_tab", 0))
            if index > 4 and not self.settings.value("standalone/has_nexus_tab", False, type=bool):
                index += 1  # Display came in front of these
            if 0 <= index < self.command_tabs.count():
                self.command_tabs.setCurrentIndex(index)
        except (TypeError, ValueError):
            pass
        self.axis_tools.load(self.settings)
        mode = str(self.settings.value("standalone/transform_tool", "select"))
        self._set_transform_tool(mode if mode in {"select", "move", "rotate", "scale"} else "select")
        # Vertex, edge and polygon modes need a selected model, and Nexus starts without one,
        # so the last selection mode is deliberately not restored.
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
        """Map "tab/section" titles to the sections of every command tab and of the Nexus tab."""
        pages = [(self.command_tabs.tabText(index), self.command_tabs.widget(index))
                 for index in range(self.command_tabs.count())] + [("Nexus", self.nexus_scroll)]
        return {f"{title}/{section.name}": section
                for title, page in pages for section in page.findChildren(CollapsibleSection)}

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
        self.settings.setValue("standalone/has_nexus_tab", True)
        self.settings.setValue("standalone/command_tab", self.command_tabs.currentIndex())
        self.settings.setValue(
            "standalone/command_panel", json.dumps(self._command_panel_state(), separators=(",", ":")))
        self.axis_tools.save(self.settings)
        self.settings.setValue("standalone/transform_tool", self.transform_tool.currentData() or "select")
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
            "create/draw_in_view": self.draw_in_view,
            "create/draw_several": self.draw_several,
            "line/click_type": self.line_click_type,
            "line/text": self.line_text,
            "line/radius": self.line_radius,
            "line/sides": self.line_sides,
            "text/content": self.text_content,
            "text/name": self.text_object_name,
            "text/font": self.font_path,
            "text/height": self.text_height,
            "text/depth": self.text_depth,
            "soft/enabled": self.soft_enabled,
            "soft/falloff": self.soft_falloff,
            "soft/pinch": self.soft_pinch,
            "soft/bubble": self.soft_bubble,
            "soft/use_edges": self.soft_use_edges,
            "soft/edge_distance": self.soft_edge_distance,
            "soft/backfacing": self.soft_backfacing,
            **{f"snap/{kind}": box for kind, box in self.snap_kinds.items()},
            "snap/angle": self.angle_snap,
            "snap/angle_step": self.angle_step,
            "snap/percent": self.percent_snap,
            "snap/percent_step": self.percent_step,
            "modifier/axis": self.modifier_axis,
            "modifier/mirror_merge": self.modifier_mirror_merge,
            "modifier/bevel_width": self.modifier_bevel_width,
            "modifier/bevel_segments": self.modifier_bevel_segments,
            "modifier/shell_thickness": self.modifier_shell_thickness,
            "modifier/subdivision_levels": self.modifier_subdivision_levels,
            "modifier/extrude_amount": self.modifier_extrude_amount,
            "modifier/extrude_segments": self.modifier_extrude_segments,
            "modifier/cap_start": self.modifier_cap_start,
            "modifier/cap_end": self.modifier_cap_end,
            "modifier/lathe_degrees": self.modifier_lathe_degrees,
            "modifier/lathe_segments": self.modifier_lathe_segments,
            "modifier/lathe_flip": self.modifier_lathe_flip,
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

    def _drawn_scene(self):
        """The scene as the views show it, with stand-ins for models that are being previewed."""
        return self.checker_view.shown_scene(
            self.lod_tools.shown_scene(self.ready_made_weights.shown_scene(with_openings(self.scene))))

    @property
    def _view_assets(self):
        """The pictures of the project, and the checker of the UV Editor."""
        return {**self._project_assets, CHECKER: checker_picture()} if self.checker_view.on else self._project_assets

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
        soft_view = self._soft_selection_view()
        weight_values = (transfer_view[2] if transfer_view is not None else
                         (self._weight_stroke.get("preview_values")
                          if self._weight_stroke and weight_view
                          and self._weight_stroke["object_id"] == weight_view[0] else None))
        key = (self._scene_generation, geometry_style, viewport.overlays_visible, selection_signature,
               weight_view, fit_view, self._weight_preview_generation,
               self._soft_selection_key(), self._edged_faces, self.gray_frozen,
               self.drag_tools.tool == "paint", self.lod_tools.showing and self.lod_tools.level, self.checker_view.on)
        geometry = self._gpu_geometry_cache.pop(key, None)
        if geometry is None:
            for old_key in tuple(self._gpu_geometry_cache):
                if old_key[0] != key[0]:
                    self._gpu_geometry_cache.pop(old_key)
            # Project loading and scene-edit transactions validate the model.
            # Avoid walking every vertex/face/UV again on the interactive
            # render path, especially when several viewport styles are active.
            geometry = build_mesh_geometry(
                self._drawn_scene(), viewport, validate_scene=False, assets=self._view_assets,
                weight_visualization=weight_view, weight_values=weight_values,
                fit_visualization=fit_view, cache=self._mesh_display_cache,
                soft_weights=soft_view, edged_faces=self._edged_faces, gray_frozen=self.gray_frozen,
                all_points=self.drag_tools.tool != "paint",
            )
        self._gpu_geometry_cache[key] = geometry
        while len(self._gpu_geometry_cache) > 4:
            self._gpu_geometry_cache.pop(next(iter(self._gpu_geometry_cache)))
        return key, geometry

    def _soft_settings(self) -> SoftSelection | None:
        if not hasattr(self, "soft_enabled") or not self.soft_enabled.isChecked():
            return None
        return SoftSelection(
            self.soft_falloff.value(), self.soft_pinch.value(), self.soft_bubble.value(),
            self.soft_edge_distance.value() if self.soft_use_edges.isChecked() else None,
            self.soft_backfacing.isChecked())

    def _soft_selection_key(self):
        scene = self.scene
        if scene.selection_mode == "object" or self._soft_settings() is None:
            return None
        return (self._soft_settings(), scene.component_object_id, scene.selection_mode,
                tuple(scene.selected_vertex_indices), tuple(scene.selected_edges),
                tuple(scene.selected_face_indices))

    def _component_weights(self):
        """Return (world matrix, world points, moved vertices, strengths) for the component selection."""
        scene = self.scene
        obj = scene.objects.get(scene.component_object_id)
        selected = component_vertices(scene)
        if obj is None or not selected:
            return None
        key = (self._scene_generation, scene.component_object_id, self._soft_settings(), tuple(selected))
        if self._component_weight_cache[0] != key:
            matrix = object_world_matrix(scene, obj.id)
            points = world_points(matrix, obj.mesh.vertices)
            if obj.spline is not None:  # handles go wherever their point goes
                parts = line_weights(points, selected, self._soft_settings())
            else:
                parts = selection_weights(points, obj.mesh.faces, selected, self._soft_settings())
            self._component_weight_cache = (key, (matrix, points, *parts))
        return self._component_weight_cache[1]

    def _soft_selection_view(self):
        if self._soft_selection_key() is None:
            return None
        part = self._move_drag.get("component") if self._move_drag else None
        try:
            _matrix, _points, indices, weights = part or self._component_weights() or (None, None, (), ())
        except ValueError:
            return None
        return (self.scene.component_object_id, indices, weights) if len(indices) else None

    def _soft_selection_changed(self, *_args):
        on = self.soft_enabled.isChecked()
        for widget in (self.soft_falloff, self.soft_pinch, self.soft_bubble, self.soft_use_edges,
                       self.soft_backfacing):
            widget.setEnabled(on)
        self.soft_edge_distance.setEnabled(on and self.soft_use_edges.isChecked())
        for canvas in self._canvases.values():
            canvas.update()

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
        ready_made = self.ready_made_weights.weight_view() if hasattr(self, "ready_made_weights") else None
        if ready_made is not None:
            return ready_made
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
        self._stop_rotate_view()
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
            if stale_id not in self._view_assets:
                self._gpu_texture_cache.pop(stale_id).destroy()
                self._gpu_texture_cache_bytes -= self._gpu_texture_cache_sizes.pop(stale_id, 0)
        for stale_id in tuple(self._gpu_texture_errors):
            if stale_id not in self._view_assets:
                self._gpu_texture_errors.pop(stale_id, None)
        cached = self._gpu_texture_cache.get(asset_id)
        if cached is not None:
            return cached, None
        if asset_id in self._gpu_texture_errors:
            return None, self._gpu_texture_errors[asset_id]
        payload = self._view_assets.get(asset_id)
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
            if stale_id not in self._view_assets:
                self._cpu_texture_cache.pop(stale_id)
                self._cpu_texture_cache_bytes -= self._cpu_texture_cache_sizes.pop(stale_id, 0)
        for stale_id in tuple(self._cpu_texture_errors):
            if stale_id not in self._view_assets:
                self._cpu_texture_errors.pop(stale_id, None)
        image = self._cpu_texture_cache.get(asset_id)
        if image is not None:
            return image, None
        if asset_id in self._cpu_texture_errors:
            return None, self._cpu_texture_errors[asset_id]
        payload = self._view_assets.get(asset_id)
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
        self.active_view_combo = QComboBox()
        for label, view_type in (("Perspective", "perspective"), ("Top", "top"), ("Bottom", "bottom"),
                                 ("Front", "front"), ("Back", "back"),
                                 ("Left", "left"), ("Right", "right")):
            self.active_view_combo.addItem(label, view_type)
        self.active_view_combo.setToolTip("Change the active viewport to an orthographic or perspective view")
        self.active_view_combo.currentIndexChanged.connect(self._set_active_view_type)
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
        self.units_combo = QComboBox()
        self.units_combo.setToolTip("Units: how sizes and positions are shown")
        for label, unit in (("Meters (m)", "m"), ("Centimeters (cm)", "cm"), ("Inches (in)", "in")):
            self.units_combo.addItem(label, unit)
        self.units_combo.setCurrentIndex(self.units_combo.findData(self.display_unit))
        self.units_combo.currentIndexChanged.connect(self.change_display_unit)
        self.viewport_grid_host = QWidget(central)
        self.viewport_grid = QGridLayout(self.viewport_grid_host)
        self.viewport_grid.setContentsMargins(0, 0, 0, 0)
        self.viewport_grid.setSpacing(3)
        layout.addWidget(self.viewport_grid_host, 1)
        self.setCentralWidget(central)
        self.refresh_viewports()

    def _dock(self, title: str, widget: QWidget, area: Qt.DockWidgetArea, object_name: str = ""):
        dock = QDockWidget(title, self)
        # Saved window layouts find panels by object name, so a renamed panel keeps its first one.
        dock.setObjectName(object_name or f"NexusDock{title.replace(' ', '')}")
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
        self._explorer_items = {}
        self._explorer_structure = None
        self.explorer = QTreeWidget()
        self.explorer.setHeaderLabels(["Scene Explorer"])
        self.explorer.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        self.explorer.itemSelectionChanged.connect(self._scene_tree_selection_changed)
        self.explorer.itemChanged.connect(self._scene_explorer_item_changed)
        self.explorer.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.explorer.customContextMenuRequested.connect(self._scene_explorer_context_menu)
        delete_key = QShortcut(QKeySequence(Qt.Key.Key_Delete), self.explorer)
        delete_key.setContext(Qt.ShortcutContext.WidgetShortcut)
        delete_key.activated.connect(self.delete_selected_objects)
        self.layer_panel = LayerPanel(self)
        self.layer_section = CollapsibleSection("Layers", self.layer_panel, expanded=True)
        holder = QWidget()
        column = QVBoxLayout(holder)
        column.setContentsMargins(0, 0, 0, 0)
        column.addWidget(self.explorer, 3)
        column.addWidget(self.layer_section, 2)
        self.layer_section.toggle.toggled.connect(lambda opened: column.setStretch(1, 2 if opened else 0))
        self.explorer_dock = self._dock("Scene Explorer", holder, Qt.DockWidgetArea.LeftDockWidgetArea)
        self.explorer_dock.setMinimumWidth(165)

    def _build_command_panel(self):
        tabs = command_column.IconTabs()
        self._report_start("Building the Create tab", 0.07)
        tabs.add(self._command_scroll(self._create_page()), "Create")
        # A wrapped form label can be squeezed narrower than its longest word.
        self.dimensions_label.setWordWrap(False)
        self._report_start("Building the Modify tab", 0.08)
        modify_scroll = self._command_scroll(self._modify_page())
        self.modify_scroll = modify_scroll
        tabs.add(modify_scroll, "Modify")
        self._report_start("Building the UV and Materials tab", 0.12)
        uv_material_scroll = self._command_scroll(uv_page.build(self, "UV / Materials"))
        self.uv_material_scroll = uv_material_scroll
        tabs.add(uv_material_scroll, "UV / Materials")
        self._report_start("Building the Hierarchy tab", 0.13)
        tabs.add(self._command_scroll(self._hierarchy_page()), "Hierarchy")
        self._report_start("Building the Motion tab", 0.14)
        tabs.add(self._command_scroll(self._motion_page()), "Motion")
        tabs.add(self._command_scroll(command_column.display_page(self, *self._page_layout("Display"))), "Display")
        self._report_start("Building the Utilities tab", 0.17)
        self.utilities_scroll = self._command_scroll(self._utilities_page())
        tabs.add(self.utilities_scroll, "Utilities")
        self._report_start("Building the Avatar tab", 0.18)
        tabs.add(self._command_scroll(self._avatar_page()), "Avatar")
        self.command_tabs = tabs
        tabs.currentChanged.connect(lambda _index: self.uv_tools.update_views())
        self.command_dock = self._dock("Command", tabs, Qt.DockWidgetArea.RightDockWidgetArea,
                                       object_name="NexusDockCommandPanel")
        # Keep the command panel useful without letting its pages force the
        # dock to the widest child control's size hint.
        self.command_dock.setMinimumWidth(220)
        self.nexus_scroll = self._command_scroll(self._nexus_page())
        self.nexus_dock = self._dock("Nexus", self.nexus_scroll, Qt.DockWidgetArea.RightDockWidgetArea)
        self.nexus_dock.setMinimumWidth(220)
        for dock in (self.command_dock, self.nexus_dock):
            dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetMovable |
                             QDockWidget.DockWidgetFeature.DockWidgetFloatable)
        self.setTabPosition(Qt.DockWidgetArea.RightDockWidgetArea, QTabWidget.TabPosition.South)
        self.tabifyDockWidget(self.command_dock, self.nexus_dock)
        self.nexus_in_front = False
        self.nexus_dock.visibilityChanged.connect(self._nexus_shown)

    def _page_changed(self, index: int):
        """As in 3ds Max, leaving Create ends drawing, and leaving Modify ends the tools for parts."""
        name = self.command_tabs.tabText(index)
        if name != "Create":
            self.shape_drawing.stop()
        if name != "Modify":
            self.attach_tools.set_on(False)
            if self.drag_tools.tool and self.scene.selection_mode != "object":
                self.drag_tools.line.finish()  # keeps a cut that was begun
                self.drag_tools.set_tool(None)

    def _nexus_shown(self, shown: bool):
        """The Nexus tab came to the front, or another one did."""
        self.nexus_in_front = bool(shown)
        if shown:
            self.shape_drawing.stop()
        if self.lod_tools.level != "high":  # its simpler models are only drawn while its box is there
            self.lod_tools.update_views()

    def show_nexus_tab(self):
        self.nexus_dock.raise_()
        self._nexus_shown(True)

    def show_command_tab(self):
        self.command_dock.raise_()
        self._nexus_shown(False)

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
        self.uv_window = UvEditorWindow(self)
        self.uv_window.shown.connect(self._uv_editor_shown)

    @staticmethod
    def _page_layout(title: str):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(QLabel(title))
        return page, layout

    def _create_page(self):
        page, layout = self._page_layout("Create")
        self.create_name = QLineEdit("Object")
        self.create_name.setToolTip("What the next object is called")
        form = QFormLayout()
        # Drop the three dimension fields below their label when space is tight.
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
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
        self._last_primitive = "box"
        basic, more = QWidget(), QWidget()
        grids = QGridLayout(basic), QGridLayout(more)
        for grid in grids:
            grid.setContentsMargins(0, 0, 0, 0)
        extended = ("capsule", "prism", "wedge", "rounded_box")
        for label, op, tip in (
            ("Box", "box", ""),
            ("Sphere", "sphere", "A globe with rings and sides. Modify > Hemisphere cuts it to a dome"),
            ("GeoSphere", "geosphere", "A ball without poles, for domes. Choose the Type in the Modify tab: "
                                       "triangles, honeycomb or squares"),
            ("Cylinder", "cylinder", ""),
            ("Cone", "cone", ""), ("Plane", "plane", ""), ("Torus", "torus", ""),
            ("Capsule", "capsule", ""), ("Tube", "tube", "A pipe with a wall, for rings and round frames"),
            ("Pyramid", "pyramid", "Four sides that meet in a point, for roofs and spikes"),
            ("Prism", "prism", "A gable roof. The Size button has a square to move its ridge"),
            ("Wedge", "wedge", "A ramp or a roof that slopes one way"),
            ("Rounded Box", "rounded_box", "A box with soft edges, the ChamferBox of 3ds Max. The Size button has a square "
                                           "for the rounding"),
        ):
            button = QPushButton(label)
            button.setToolTip(tip)
            button.clicked.connect(lambda checked=False, operation=op, name=label: self._primitive_clicked(operation, name))
            grid = grids[op in extended]
            grid.addWidget(button, grid.count() // 2, grid.count() % 2)
        self.draw_in_view = draw_in_view_box()
        self.draw_several = QCheckBox("Draw several in a row")
        self.draw_several.setToolTip("Off: after one shape the mouse selects again.\n"
                                     "On: go on drawing the same kind until you right-click or choose another tool")
        splines = QGroupBox()
        spline_grid = QGridLayout(splines)
        for index, (label, kind, tip) in enumerate((
                ("Line", "line", "Click for corners, press and drag for curves. Click the first point to close it"),
                ("Rectangle", "rectangle", "Drag from corner to corner. Ctrl makes a square"),
                ("Circle", "circle", "Drag from the middle outward"),
                ("Arc", "arc", "Drag from end to end, then move the mouse to bend it and click"),
                ("Ellipse", "ellipse", "An oval. Drag from corner to corner"),
                ("Polygon", "polygon", "Drag from the middle outward. The Modify tab sets how many sides it has"),
                ("Star", "star", "Drag from the middle to a tip, then move the mouse for the inner corners and click"),
                ("Helix", "helix", "A spiral for springs and spiral stairs. Drag the bottom circle, then move the "
                                   "mouse up and click. Sweep turns it into a model"),
                ("Text", "text", "Letters as lines, for signs. Drag from the middle outward. Extrude makes them solid"))):
            button = QPushButton(label)
            button.setToolTip(tip)
            button.clicked.connect(lambda checked=False, chosen=kind: self.shape_drawing.start(chosen))
            spline_grid.addWidget(button, index // 2, index % 2)
        self.line_click_type = QComboBox()
        self.line_click_type.addItem("Corner", "corner")
        self.line_click_type.addItem("Smooth", "smooth")
        self.line_click_type.setToolTip("What a click makes while drawing a Line. Dragging always makes a curve")
        spline_grid.addWidget(QLabel("A click makes"), 5, 0)
        spline_grid.addWidget(self.line_click_type, 5, 1)
        self.line_text = QLineEdit("Text")
        self.line_text.setMaxLength(256)
        self.line_text.setToolTip("What the Text button writes. You can change it later in the Modify tab")
        self.line_font = font_box()
        self.line_font.setToolTip("The font of the Text button. You can change it later in the Modify tab")
        spline_grid.addWidget(QLabel("Text"), 6, 0)
        spline_grid.addWidget(self.line_text, 6, 1)
        spline_grid.addWidget(QLabel("Font"), 7, 0)
        spline_grid.addWidget(self.line_font, 7, 1)
        self.wall_box = WallBox(self)
        self.roof_box = RoofBox(self)
        self.stair_box = StairBox(self)
        line_group = QGroupBox()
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
        text_group = QGroupBox()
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
        for made in (self.wall_box, self.roof_box, self.stair_box):
            made.setTitle("")  # the list above already says it
        self.object_types = command_column.ObjectTypes([
            ("Geometry", "Standard Primitives", basic), ("Geometry", "Extended Primitives", more),
            ("Geometry", "Compound Objects", self._boolean_box()),
            ("Geometry", "Walls, Doors and Windows", self.wall_box), ("Geometry", "Roofs", self.roof_box),
            ("Geometry", "Stairs and Railings", self.stair_box), ("Geometry", "3D Text", text_group),
            ("Geometry", "Straight Tube", line_group), ("Shapes", "Lines and Curves", splines),
            ("Lights", "Standard", LightBox(self))])
        layout.addWidget(self.object_types)
        boxes = self.object_types.for_shapes
        boxes.append(CollapsibleSection("Name", command_column.plain(self.create_name), expanded=True))
        self.draw_in_view.setToolTip("On: click a shape, then drag it in a view. "
                                     "Off: a click makes it at once, at the size in Keyboard Entry")
        boxes.append(CollapsibleSection("Creation Method", command_column.plain(self.draw_in_view, self.draw_several), expanded=True))
        self.create_by_size = command_column.button(
            "Create Box", "Make the shape you clicked last, exactly this size", lambda: self.create_primitive(self._last_primitive))
        boxes.append(CollapsibleSection("Keyboard Entry", command_column.plain(form, self.create_by_size), expanded=True))
        for box in boxes:
            layout.addWidget(box)
        layout.addStretch(1)
        return page

    def _boolean_box(self) -> QGroupBox:
        boolean_group = QGroupBox()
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
        boolean_button = QPushButton("Boolean")
        boolean_button.setToolTip(
            "Use the active object as target and the other selected mesh as cutter. "
            "Both objects must be closed shapes with no holes. Each surface keeps its material, and UV data is carried through the result."
        )
        boolean_button.clicked.connect(self.boolean_selected_meshes)
        boolean_layout.addRow(boolean_button)
        return boolean_group

    def _primitive_clicked(self, primitive: str, label: str):
        self._last_primitive = primitive
        self.create_by_size.setText(f"Create {label}")
        if self.draw_in_view.isChecked():
            self.shape_drawing.start(primitive)
        else:
            self.create_primitive(primitive)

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
        self.wall_box.show_unit()
        self.stair_box.show_unit()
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
                                   ("Merge distance", "Bevel width", "Shell thickness", "Extrude amount")):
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
        if hasattr(self, "modifier_extrude_amount"):
            self.modifier_extrude_amount.setRange(-100_000.0 / factor, 100_000.0 / factor)
        for field in getattr(self, "vertex_delta_fields", []):
            field.setRange(-100_000.0 / factor, 100_000.0 / factor)
        for field in (getattr(self, "rig_bone_head", []) + getattr(self, "rig_bone_tail", [])
                      + getattr(self, "rig_pose_translation", [])):
            field.setRange(-100_000.0 / factor, 100_000.0 / factor)

    def _refresh_modifier_controls(self, active):
        if not hasattr(self, "modifier_stack"):
            return
        if active is None or active.group or active.light is not None:
            self.modifier_stack.show_object(None, [], None)
        else:
            self.modifier_stack.show_object(active.id, modifier_rows(active), base_name(self.scene, active))
            self.modifier_actions.show_level()
        self.modifier_collapse.setEnabled(active is not None and bool(active.modifiers or active.below))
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
        chosen = self.modifier_actions.chosen()
        enabled = modifier is not None
        self.modifier_enabled.setEnabled(enabled)
        self.modifier_enabled.setEnabled(chosen is not None)
        blocker = QSignalBlocker(self.modifier_enabled)
        self.modifier_enabled.setChecked(bool(chosen and chosen["enabled"]))
        del blocker
        for widget, kind in (
            (self.modifier_axis, "mirror"), (self.modifier_mirror_merge, "mirror"),
            (self.modifier_bevel_width, "bevel"), (self.modifier_bevel_segments, "bevel"),
            (self.modifier_shell_thickness, "shell"),
            (self.modifier_subdivision_levels, "subdivision"),
            (self.modifier_extrude_amount, "extrude"), (self.modifier_extrude_segments, "extrude"),
            (self.modifier_cap_start, "extrude lathe"), (self.modifier_cap_end, "extrude lathe"),
            (self.modifier_lathe_degrees, "lathe"), (self.modifier_lathe_segments, "lathe"),
            (self.modifier_lathe_flip, "lathe"),
        ):
            widget.setEnabled(enabled and modifier["type"] in kind.split())
        self.sweep_panel.refresh()
        self.loft_panel.refresh()
        self.wall_panel.refresh()
        self.railing_panel.refresh()
        self.roof_panel.refresh()
        self.deform_panel.refresh()
        self.symmetry_panel.refresh()
        self.slice_panel.refresh()
        self.ffd_panel.refresh()
        self.optimize_panel.refresh()
        self.modifier_form.setRowVisible(self.edit_poly_note, chosen is not None and chosen["type"] == "edit_poly")
        for row, kinds in self.modifier_rows:  # only what belongs to the chosen modifier
            self.modifier_form.setRowVisible(row, enabled and modifier["type"] in kinds)
        self.modifier_apply.setVisible(enabled and modifier["type"] not in ("sweep", "loft", "wall", "railing", "roof", "symmetry", "ffd", "optimize", "slice", *DEFORMS))  # these work at once
        self.modify_boxes.refresh()
        if self.drag_tools.tool in (*DEFORMS, "symmetry", "slice", "ffd"):  # another one of the same kind may be chosen now
            self._refresh_tool_row()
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
        elif modifier["type"] == "extrude":
            self.modifier_extrude_amount.setValue(params["amount"] / factor)
            self.modifier_extrude_segments.setValue(params["segments"])
            self.modifier_cap_start.setChecked(params["cap_start"])
            self.modifier_cap_end.setChecked(params["cap_end"])
        elif modifier["type"] == "lathe":
            self.modifier_lathe_degrees.setValue(params["degrees"])
            self.modifier_lathe_segments.setValue(params["segments"])
            self.modifier_lathe_flip.setChecked(params["flip"])
            self.modifier_cap_start.setChecked(params["cap_start"])
            self.modifier_cap_end.setChecked(params["cap_end"])

    def _modifier_clicked(self, *_args):
        if self.drag_tools.drag is None and not self.modifier_actions.follow():
            self._load_modifier_controls()

    def _modifier_switched(self, on: bool):
        chosen = self.modifier_actions.chosen()
        if chosen is not None and chosen["type"] == "edit_poly":
            self.modifier_actions.change(chosen["id"], enabled=on)
        else:
            self.apply_modifier_parameters()

    def add_modifier(self):
        obj = self.active_object()
        if obj is None:
            self.report_error("Select an object before adding a modifier.")
            return
        kind = self.modifier_type.currentData()
        if kind is None:
            return
        if kind == "edit_poly":
            self.add_edit_poly(obj.id)
            return
        factor = self._unit_to_meters(self.display_unit)
        if kind == "extrude":
            if surface_maker(obj, "extrude") is None:
                self._run("extrude_spline", {"object_id": obj.id, "amount": factor})
            else:
                self.report_error("This line already has Extrude. Choose it in the list above to change it.")
            return
        if kind == "lathe":
            if surface_maker(obj, "lathe") is None:
                self._run("lathe_spline", {"object_id": obj.id})
            else:
                self.report_error("This line already has Lathe. Choose it in the list above to change it.")
            return
        if kind == "sweep":
            if surface_maker(obj, "sweep") is None:
                self._run("sweep_spline", {"object_id": obj.id})
            else:
                self.report_error("This line already has Sweep. Choose it in the list above to change it.")
            return
        if kind == "wall":
            if surface_maker(obj, "wall") is None:
                self._run("wall_spline", {"object_id": obj.id})
            else:
                self.report_error("This line already is a Wall. Choose it in the list above to change it.")
            return
        if kind == "roof":
            if surface_maker(obj, "roof") is None:
                self._run("roof_spline", {"object_id": obj.id})
            else:
                self.report_error("This line already is a Roof. Choose it in the list above to change it.")
            return
        if kind == "railing":
            if surface_maker(obj, "railing") is None:
                self._run("railing_spline", {"object_id": obj.id})
            else:
                self.report_error("This line already is a Railing. Choose it in the list above to change it.")
            return
        if kind == "loft":
            if surface_maker(obj, "loft") is None:
                if self.drag_tools.tool != "loft":
                    self.drag_tools.toggle("loft")  # it asks for the first shape
                if self.drag_tools.tool != "loft":
                    self.report_error("Loft works on a line. Select the line that should be the path.")
            else:
                self.report_error("This line already has Loft. Choose it in the list above to change it.")
            return
        if kind in DEFORMS:
            self.drag_tools.start_deform(kind, new=True)
            return
        if kind == "symmetry":
            self.drag_tools.start_symmetry(new=True)
            return
        if kind == "slice":
            self.drag_tools.start_slice(new=True)
            return
        if kind == "ffd":
            self.drag_tools.start_ffd(new=True)
            return
        parameters = {
            "mirror": {"axis": "X", "merge_distance": 0.0001 * factor},
            "bevel": {"width": 0.05 * factor, "segments": 1},
            "shell": {"thickness": 0.05 * factor},
            "subdivision": {"levels": 1},
            "optimize": dict(OPTIMIZE["optimize"]),
        }[kind]
        name = {"mirror": "Mirror", "bevel": "Bevel", "shell": "Shell",
                "subdivision": "Catmull-Clark", "optimize": "Optimize"}[kind]
        modifiers = [dict(item, parameters=dict(item["parameters"])) for item in obj.modifiers]
        if kind == "bevel" and obj.spline is None:  # letters and other small parts need less than the usual width
            fitting = self._fitting_bevel(obj, parameters["width"])
            if fitting < parameters["width"]:
                parameters["width"] = fitting
                self.statusBar().showMessage("The Bevel was made narrower, so it fits the small parts of this object", 6000)
        modifiers.append({"id": str(uuid.uuid4()), "name": name, "type": kind,
                          "enabled": True, "parameters": parameters})
        request = {"object_id": obj.id, "modifiers": modifiers}
        if kind == "optimize":
            patiently(lambda: self._run("set_object_modifiers", request))
        else:
            self._run("set_object_modifiers", request)

    @staticmethod
    def _fitting_bevel(obj, width: float) -> float:
        """The width, halved until the bevel fits. The same width when none does, to show why."""
        from .mesh_ops import TOO_FAR
        from .scene import SceneError
        shown, tried = obj.shown_mesh(), width
        for _ in range(8):
            try:
                copy.deepcopy(shown).bevel_all_edges(tried)
                return tried
            except SceneError as exc:
                if str(exc) != TOO_FAR:
                    return width
                tried /= 2.0
        return width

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
        elif selected["type"] == "extrude":
            selected["parameters"].update(
                amount=self.modifier_extrude_amount.value() * factor, segments=self.modifier_extrude_segments.value(),
                cap_start=self.modifier_cap_start.isChecked(), cap_end=self.modifier_cap_end.isChecked())
        elif selected["type"] == "lathe":
            selected["parameters"].update(
                degrees=self.modifier_lathe_degrees.value(), segments=self.modifier_lathe_segments.value(),
                flip=self.modifier_lathe_flip.isChecked(),
                cap_start=self.modifier_cap_start.isChecked(), cap_end=self.modifier_cap_end.isChecked())
        self._run("set_object_modifiers", {"object_id": obj.id, "modifiers": modifiers})

    def remove_modifier(self):
        if self.modifier_actions.chosen() is not None:
            self.modifier_actions.remove(self.modifier_stack.currentData())

    def add_edit_poly(self, object_id: str):
        """Edit points and polygons on top of the modifiers, which stay as they are."""
        self._leave_view_tools()
        if self._run("add_edit_poly", {"object_id": object_id}) is not None:
            self.statusBar().showMessage("Now edit points, edges or polygons. Click another row in the Modifier Stack to "
                                         "change what is below.", 12000)

    def _set_lathe(self, **values):
        obj = self.active_object()
        if obj is not None and surface_maker(obj, "lathe") is not None:
            self._run("lathe_spline", {"object_id": obj.id, **values})

    def move_modifier(self, delta: int):
        """One place up in the list, or down with -1."""
        if self.modifier_actions.chosen() is not None:
            self.modifier_actions.move(self.modifier_stack.currentData(), delta)

    def _modify_page(self):
        page, layout = self._page_layout("Modify")
        nothing = QLabel("Select an object to change it.")
        layout.addWidget(nothing)
        self.object_name = QLineEdit()
        self.object_name.setPlaceholderText("Name")
        self.object_name.setToolTip("The name of the selected object. Type another one and press Enter")
        self.object_name.editingFinished.connect(self._name_typed)
        layout.addWidget(self.object_name)
        boxes = {}
        self.shape_panel = ShapeSettingsPanel(self)
        boxes["shape"] = CollapsibleSection("Parameters", self.shape_panel, expanded=True)
        self.line_panel = LinePanel(self)
        boxes["light"] = CollapsibleSection("Light", LightPanel(self), expanded=True)
        boxes["line"] = CollapsibleSection("Line", self.line_panel, expanded=True)
        self.modifier_stack = ModifierList()
        self.modifier_actions = ModifierActions(self)
        self.modifier_type = QComboBox()
        self.modifier_type.setToolTip("Choose a modifier to put it on the selected object")
        self.modifier_type.setMaxVisibleItems(24)
        self.modifier_type.addItem("Modifier List", None)
        for label, value in (("Edit Poly", "edit_poly"), ("Mirror", "mirror"), ("Symmetry", "symmetry"), ("Bevel", "bevel"),
                             ("Shell", "shell"), ("Subdivision", "subdivision"), ("Optimize", "optimize"), ("Slice", "slice"),
                             *((label, kind) for kind, label in DEFORM_NAMES.items()), ("FFD (cage)", "ffd"),
                             ("Extrude (lines)", "extrude"),
                             ("Lathe (lines)", "lathe"), ("Sweep (lines)", "sweep"),
                             ("Loft (lines)", "loft"), ("Wall (lines)", "wall"), ("Railing (lines)", "railing"), ("Roof (closed lines)", "roof")):
            self.modifier_type.addItem(label, value)
        self.modifier_type.activated.connect(self._modifier_picked)
        layout.addWidget(self.modifier_type)
        layout.addWidget(self.modifier_stack)
        order_row = QHBoxLayout()
        for label, tip, action in (("Up", "Move the chosen modifier up in the list", lambda: self.move_modifier(1)),
                                   ("Down", "Move the chosen modifier down in the list", lambda: self.move_modifier(-1)),
                                   ("Remove", "Take the chosen modifier away", self.remove_modifier)):
            order_row.addWidget(command_column.button(label, tip, action))  # the newest modifier is on top
        self.modifier_collapse = QPushButton("Collapse")
        self.modifier_collapse.setToolTip("Make modifiers permanent, so what they made can be edited")
        collapse_menu = QMenu(self.modifier_collapse)
        collapse_menu.aboutToShow.connect(lambda: self.modifier_actions.fill_collapse_menu(collapse_menu))
        self.modifier_collapse.setMenu(collapse_menu)
        order_row.addWidget(self.modifier_collapse)
        layout.addLayout(order_row)
        self.modifier_enabled = QCheckBox("Enabled")
        self.modifier_enabled.setChecked(True)
        self.modifier_enabled.toggled.connect(self._modifier_switched)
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
                                         for label in ("Merge distance", "Bevel width", "Shell thickness",
                                                       "Extrude amount")]
        modifier_form.addRow(self.modifier_distance_labels[0], self.modifier_mirror_merge)
        modifier_form.addRow(self.modifier_distance_labels[1], self.modifier_bevel_width)
        modifier_form.addRow("Bevel segments", self.modifier_bevel_segments)
        modifier_form.addRow(self.modifier_distance_labels[2], self.modifier_shell_thickness)
        modifier_form.addRow("Subdivision levels", self.modifier_subdivision_levels)
        self.modifier_extrude_amount = self._number(1.0, -100_000.0, 100_000.0)
        self.modifier_extrude_amount.setToolTip("How far the line is pulled. Below zero pulls it the other way")
        self.modifier_extrude_segments = QSpinBox()
        self.modifier_extrude_segments.setRange(1, 200)
        self.modifier_extrude_segments.setToolTip("How many rows of polygons the sides get")
        self.modifier_cap_start, self.modifier_cap_end = QCheckBox("Cap Start"), QCheckBox("Cap End")
        for box, end in ((self.modifier_cap_start, "where the line is"), (self.modifier_cap_end, "at the far end")):
            box.setChecked(True)
            box.setToolTip(f"Close the model {end}. Only a closed line can be filled")
        caps = QHBoxLayout()
        caps.addWidget(self.modifier_cap_start)
        caps.addWidget(self.modifier_cap_end)
        modifier_form.addRow(self.modifier_distance_labels[3], self.modifier_extrude_amount)
        modifier_form.addRow("Extrude segments", self.modifier_extrude_segments)
        modifier_form.addRow(caps)
        self.modifier_lathe_degrees = QDoubleSpinBox()
        self.modifier_lathe_degrees.setRange(1.0, 360.0)
        self.modifier_lathe_degrees.setDecimals(1)
        self.modifier_lathe_degrees.setValue(360.0)
        self.modifier_lathe_degrees.setToolTip("How far the line is spun. 360 goes all the way round")
        self.modifier_lathe_segments = QSpinBox()
        self.modifier_lathe_segments.setRange(3, 200)
        self.modifier_lathe_segments.setValue(16)
        self.modifier_lathe_segments.setToolTip("How many pieces there are around the axis. More looks rounder")
        self.modifier_lathe_flip = QCheckBox("Flip Normals")
        self.modifier_lathe_flip.setToolTip("Turn the surface inside out, when you see the wrong side")

        def lathe_choices(setting, names, tip):
            row, self.modifier_lathe_buttons[setting] = QHBoxLayout(), {}
            for name in names:
                made = QPushButton(name)
                made.setToolTip(tip)
                made.clicked.connect(lambda _checked=False, value=name.lower(): self._set_lathe(**{setting: value}))
                self.modifier_lathe_buttons[setting][name.lower()] = made
                row.addWidget(made)
            return row

        self.modifier_lathe_buttons = {}
        modifier_form.addRow("Degrees", self.modifier_lathe_degrees)
        modifier_form.addRow("Lathe segments", self.modifier_lathe_segments)
        modifier_form.addRow("Direction", lathe_choices(
            "direction", ("X", "Y", "Z"), "Which way the axis runs, along the line's own directions"))
        modifier_form.addRow("Align", lathe_choices(
            "align", ("Min", "Center", "Max"), "Put the axis at one side of the line, in its middle, or at the other side"))
        modifier_form.addRow(self.modifier_lathe_flip)
        self.sweep_panel = SweepPanel(self)
        modifier_form.addRow(self.sweep_panel)
        self.loft_panel = LoftPanel(self)
        modifier_form.addRow(self.loft_panel)
        self.wall_panel = WallPanel(self)
        modifier_form.addRow(self.wall_panel)
        self.railing_panel = RailingPanel(self)
        modifier_form.addRow(self.railing_panel)
        self.roof_panel = RoofPanel(self)
        modifier_form.addRow(self.roof_panel)
        self.deform_panel = DeformPanel(self)
        modifier_form.addRow(self.deform_panel)
        self.symmetry_panel = SymmetryPanel(self)
        modifier_form.addRow(self.symmetry_panel)
        self.ffd_panel = FfdPanel(self)
        modifier_form.addRow(self.ffd_panel)
        self.optimize_panel = OptimizePanel(self)
        modifier_form.addRow(self.optimize_panel)
        self.slice_panel = SlicePanel(self)
        modifier_form.addRow(self.slice_panel)
        self.edit_poly_note = QLabel("Choose Vertex, Edge or Polygon and change the model with any tool. The modifiers below "
                                     "stay, and your edits follow when you change them.")
        self.edit_poly_note.setWordWrap(True)
        modifier_form.addRow(self.edit_poly_note)
        self.modifier_form = modifier_form
        kinds = (("mirror",), ("mirror",), ("bevel",), ("bevel",), ("shell",), ("subdivision",), ("extrude",),
                 ("extrude",), ("extrude", "lathe"), *((("lathe",),) * 5), ("sweep",), ("loft",), ("wall",), ("railing",), ("roof",), tuple(DEFORMS),
                 ("symmetry",), ("ffd",), ("optimize",), ("slice",))
        self.modifier_rows = tuple(enumerate(kinds))
        apply_modifier = QPushButton("Apply Modifier Settings")
        apply_modifier.clicked.connect(self.apply_modifier_parameters)
        self.modifier_apply = apply_modifier
        self.modifier_stack.currentIndexChanged.connect(self._modifier_clicked)
        self.modifier_stack.setMaximumHeight(130)
        boxes["modifier"] = CollapsibleSection("Modifier Settings", command_column.plain(
            self.modifier_enabled, modifier_form, apply_modifier), expanded=True)
        self.selection_mode = QComboBox()
        self.selection_mode.addItem("Object", "object")
        self.selection_mode.addItem("Vertex", "vertex")
        self.selection_mode.addItem("Edge", "edge")
        self.selection_mode.addItem("Polygon / Face", "face")
        self.selection_mode.currentIndexChanged.connect(self._set_selection_mode)
        edit_level_buttons, self.level_buttons = QGridLayout(), {}
        for index, (label, level, key) in enumerate((
                ("Vertex", "vertex", "1"), ("Edge", "edge", "2"), ("Border", "border", "3"),
                ("Polygon", "face", "4"), ("Element", "element", "5"), ("Object", "object", "6"))):
            button = command_column.button(label, f"{label} level (key {key})", lambda chosen=level: self.set_edit_level(chosen))
            button.setCheckable(True)
            self.level_buttons[level] = button
            edit_level_buttons.addWidget(button, index // 3, index % 3)
        self.poly_panel = PolyPanel(self)
        self.selection_mode.hide()  # the buttons do its work; it only remembers the level
        boxes["selection"] = CollapsibleSection("Selection", command_column.plain(
            self.selection_mode, edit_level_buttons, self.poly_panel.select), expanded=True)
        boxes["soft"] = CollapsibleSection("Soft Selection", self._soft_selection_panel())
        self.smoothing_panel = SmoothingPanel(self)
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
        boxes["transform"] = CollapsibleSection("Transform", transform_content, expanded=True)
        selection_sets = QGroupBox()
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
        invert_selection.setToolTip(INVERT_TIP)
        invert_selection.clicked.connect(self.invert_selection)
        selection_set_layout.addLayout(command_column.pairs(
            command_column.button("Select All", ALL_TIP, self.select_tools.select_all),
            command_column.button("Select None", NONE_TIP, self.select_tools.select_none)))
        selection_set_layout.addWidget(invert_selection)
        self.selection_set_box = selection_sets  # in the Utilities tab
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
        face_content_layout.addLayout(face_buttons)
        unify = QPushButton("Unify Normals")
        unify.setToolTip("Turn every polygon that faces the wrong way, in the whole object. "
                         "Use it when Shell or Bevel says that polygons face the wrong way")
        unify.clicked.connect(self.unify_normals)
        check_model = QPushButton("Check Model")
        check_model.setToolTip(f"{CHECK_TIP}.\nThe list opens in the Utilities tab")
        check_model.clicked.connect(lambda _checked=False: self.check_tools.open())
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
        cloth_content = QWidget()
        cloth_layout = QVBoxLayout(cloth_content)
        cloth_layout.setContentsMargins(0, 0, 0, 0)
        self.garment_cloth = GarmentClothPanel(self)
        cloth_layout.addWidget(self.garment_cloth)
        cloth_layout.addWidget(self._notice_label(
            "For a loose sheet, such as a curtain or tablecloth: cloth uses a bounded CPU mass-spring drape. Use a subdivided, open sheet for useful folds. "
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
        self.cloth_box = cloth_content  # in the Nexus tab
        shell_group = QGroupBox()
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
        weld_group = QGroupBox()
        weld_layout = QFormLayout(weld_group)
        self.bevel_width = self._number(0.05, 0.000001, 100_000.0)
        self.bevel_width_label = QLabel(f"Bevel width ({self.display_unit})")
        weld_layout.addRow(self.bevel_width_label, self.bevel_width)
        self.bevel_segments = QSpinBox()
        self.bevel_segments.setRange(1, 16)
        self.bevel_segments.setValue(1)
        self.bevel_segments.setToolTip("More segments create a smoother multi-step bevel profile.")
        weld_layout.addRow("Bevel segments", self.bevel_segments)
        self.bevel_depth = QSpinBox()
        self.bevel_depth.setRange(-100, 100)
        self.bevel_depth.setSingleStep(10)
        self.bevel_depth.setSuffix(" %")
        self.bevel_depth.setValue(50)
        self.bevel_depth.setToolTip("Depth: 0 is flat, 50 is round, 100 keeps the sharp corner, below zero makes a hollow. "
                                    "Needs two or more segments. Works on selected edges")
        weld_layout.addRow("Bevel depth", self.bevel_depth)
        bevel_button = QPushButton("Bevel All Edges")
        bevel_button.setToolTip(
            "Cut off or round every corner of the object. Flat places stay as they are."
        )
        bevel_button.clicked.connect(self.bevel_active_mesh)
        weld_layout.addRow(bevel_button)
        selected_bevel = QPushButton("Bevel Selected Edges")
        selected_bevel.setToolTip(
            "Cut off or round the selected edges. They may touch each other. "
            "The Chamfer button above the views does the same by dragging."
        )
        selected_bevel.clicked.connect(self.bevel_selected_edges)
        weld_layout.addRow(selected_bevel)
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
        vertex_group = QGroupBox()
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
        # The same work as the buttons, but with typed numbers. Each belongs to some levels.
        self.number_boxes = {("face",): face_content, ("vertex", "edge"): vertex_group}
        boxes["part"] = CollapsibleSection("Edit Part", command_column.plain(
            self.poly_panel, CollapsibleSection("Type Numbers", command_column.plain(face_content, vertex_group))), expanded=True)
        boxes["geometry"] = CollapsibleSection("Edit Geometry", command_column.plain(
            self.attach_tools.panel(), self.poly_panel.geometry_box, unify, check_model,
            CollapsibleSection("Bevel, Weld and Shell", command_column.plain(weld_group, shell_group))), expanded=True)
        boxes["smoothing"] = CollapsibleSection("Smoothing Groups", self.smoothing_panel)
        object_buttons = QHBoxLayout()
        duplicate = QPushButton("Duplicate")
        duplicate.clicked.connect(self.duplicate_active)
        delete = QPushButton("Delete")
        delete.setToolTip("Delete everything that is selected (Delete key). Undo brings it back")
        delete.clicked.connect(self.delete_selected_objects)
        object_buttons.addWidget(duplicate)
        object_buttons.addWidget(delete)
        object_actions = QWidget()
        object_actions.setLayout(object_buttons)
        boxes["object"] = CollapsibleSection("Object Actions", object_actions, expanded=True)
        for name in ("light", "shape", "line", "modifier", "selection", "soft", "part", "geometry", "smoothing", "transform", "object"):
            layout.addWidget(boxes[name])
        self.modify_boxes = command_column.ModifyBoxes(self, nothing, boxes)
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
        page, layout = self._page_layout("Hierarchy")
        layout.addWidget(CollapsibleSection.from_group(self.pivot_tools.panel(), expanded=True))
        layout.addWidget(CollapsibleSection.from_group(self.group_tools.panel(), expanded=True))
        parent_group = QGroupBox("Link")
        parent_layout = QVBoxLayout(parent_group)
        parent_layout.addWidget(QLabel("Select one or more child objects in Scene Explorer, then select a parent."))
        parent = QPushButton("Link Selected to Active")
        parent.clicked.connect(self.parent_selected)
        unparent = QPushButton("Unlink Selected")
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
        align_layout.addWidget(command_column.button("Drop to Ground", DROP_TIP, self.select_tools.drop))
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
        page, layout = self._page_layout("Motion")
        layout.addWidget(self._notice_label(
            "Make a clip, pose a bone in the Avatar tab, then click Key Selected Bone Pose here. "
            "Try exported animations in your Viewer first: they were not tested in-world yet."
        ))
        groups = {}

        def group_form(title: str) -> QFormLayout:
            groups[title] = QGroupBox(title)
            return QFormLayout(groups[title])

        clip_form = group_form("Animation Clip")
        play_form, key_form = group_form("Playback"), group_form("Key Info")
        file_form, example_form = group_form("Import and Export"), group_form("Second Life Examples")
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
        example_form.addRow("Canonical SL target", target_buttons)
        self.motion_bone_combo = QComboBox()
        key_form.addRow("Target joint for pose key", self.motion_bone_combo)
        self.animation_frame_control = self._number(1.0, -1_000_000.0, 1_000_000.0)
        play_form.addRow("Frame", self.animation_frame_control)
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
        play_form.addRow(playback)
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
        play_form.addRow("Playback options", playback_options)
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
        file_form.addRow("Second Life export", export_options)
        export_anim = QPushButton("Export Second Life .anim…")
        export_anim.clicked.connect(self.export_sl_animation)
        file_form.addRow(export_anim)
        import_anim = QPushButton("Import Second Life .anim to selected target…")
        import_anim.setToolTip(
            "Imports supported Viewer rotation and mPelvis position tracks onto the explicitly selected, "
            "canonical Viewer animation skeleton. Imported DAE controller skeletons are not retargeted."
        )
        import_anim.clicked.connect(self.import_sl_animation)
        file_form.addRow(import_anim)
        self.bvh_target_combo = QComboBox()
        self.bvh_target_combo.addItem("General BVH (Z-up, meters)", "generic")
        self.bvh_target_combo.addItem("SL-style BVH (Z-up, inches; verify target)", "sl_upload")
        self.bvh_target_combo.addItem("Pinned SL Viewer animation skeleton (inches, hip root)", "sl_viewer")
        self.bvh_sample_rate = self._number(30.0, 1.0, 240.0)
        bvh_options = QHBoxLayout()
        bvh_options.addWidget(self.bvh_target_combo, 2)
        bvh_options.addWidget(QLabel("Sample rate"))
        bvh_options.addWidget(self.bvh_sample_rate, 1)
        file_form.addRow("BVH target", bvh_options)
        export_bvh_button = QPushButton("Export BVH…")
        export_bvh_button.clicked.connect(self.export_bvh_animation)
        file_form.addRow(export_bvh_button)
        key_pose = QPushButton("Key Selected Bone Pose")
        key_pose.setToolTip("Store the selected bone's current translation and Euler rotation as six editable animation curves.")
        key_pose.clicked.connect(self.key_selected_bone_pose)
        key_form.addRow(key_pose)
        set_frame = QPushButton("Evaluate Frame")
        set_frame.clicked.connect(self.evaluate_animation_frame)
        play_form.addRow(set_frame)
        self.animation_status = QLabel("No animation clips in this project.")
        self.animation_status.setWordWrap(True)
        clip_form.addRow(self.animation_status)
        for title, made in groups.items():
            layout.addWidget(CollapsibleSection.from_group(made, expanded=title in ("Animation Clip", "Playback", "Key Info")))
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
            self, "Export Second Life Animation",
            work_folders.start(self.settings, work_folders.ANIMATIONS, f"{clip.name}.anim"), "Second Life Animation (*.anim)"
        )
        if not path:
            return
        work_folders.used(self.settings, work_folders.ANIMATIONS, path)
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
            self, "Import Second Life Animation", work_folders.start(self.settings, work_folders.ANIMATIONS),
            "Second Life Animation (*.anim)"
        )
        if not path:
            return
        work_folders.used(self.settings, work_folders.ANIMATIONS, path)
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
        path, _ = QFileDialog.getSaveFileName(self, "Export BVH Animation",
                                               work_folders.start(self.settings, work_folders.ANIMATIONS, f"{clip.name}.bvh"),
                                               "BioVision Hierarchy (*.bvh)")
        if not path:
            return
        work_folders.used(self.settings, work_folders.ANIMATIONS, path)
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
            "Import a joint hierarchy from FBX (.fbx), Blender (.blend), Maya ASCII (.ma), or COLLADA (.dae). "
            "This imports bone rest data, not mesh weights or animation. OBJ has no skeleton; .max files are not supported; export them from 3ds Max as FBX."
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

        self.ready_made_weights = ReadyMadeWeightsPanel(self)
        # One garment choice for both cloth and weights.
        self.garment_cloth.garment.currentIndexChanged.connect(self.ready_made_weights.garment.setCurrentIndex)
        self.ready_made_weights.garment.currentIndexChanged.connect(self.garment_cloth.garment.setCurrentIndex)
        layout.addWidget(CollapsibleSection.from_group(self.ready_made_weights, expanded=True))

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
        path, _ = QFileDialog.getOpenFileName(self, "Import Second Life Avatar Shape", work_folders.start(self.settings, work_folders.AVATARS),
                                              "Avatar shape XML (*.xml);;All files (*.*)")
        if not path:
            return
        work_folders.used(self.settings, work_folders.AVATARS, path)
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
        path, _ = QFileDialog.getSaveFileName(self, title, work_folders.start(self.settings, work_folders.AVATARS, "Nexus Avatar Shape.xml"),
                                              "Avatar shape XML (*.xml)")
        if not path:
            return
        work_folders.used(self.settings, work_folders.AVATARS, path)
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
        path, _ = QFileDialog.getSaveFileName(self, "Save Avatar Shape Preset", work_folders.start(self.settings, work_folders.AVATARS, "Avatar Shape.json"),
                                              "Nexus shape preset (*.json)")
        if not path:
            return
        work_folders.used(self.settings, work_folders.AVATARS, path)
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
        path, _ = QFileDialog.getOpenFileName(self, "Load Avatar Shape Preset", work_folders.start(self.settings, work_folders.AVATARS),
                                              "Nexus shape preset (*.json)")
        if not path:
            return
        work_folders.used(self.settings, work_folders.AVATARS, path)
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
        self._refresh_rig_bones(refresh_map=False)  # _refresh_unresolved_skin_controls does it below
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
        self.ready_made_weights.refresh()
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
            self, "Add Shape Sample", work_folders.start(self.settings, work_folders.AVATARS),
            "Shape presets and Linden XML (*.json *.xml);;All files (*.*)")
        if not path:
            return
        work_folders.used(self.settings, work_folders.AVATARS, path)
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

    def _fill_unresolved_group_table(self, names, rig, used_indices):
        """Show one row per source group, each set to the bone with the same name."""
        table = self.unresolved_group_table
        bones = [(bone.name, bone.id) for bone in rig.bones] if rig else []
        contents = (list(names), bones)
        if getattr(self, "_unresolved_group_contents", None) != contents:
            table.clearContents()
            table.setRowCount(0)
            table.setRowCount(len(names))
            # All rows offer the same bones, so they share one list.
            choices = QStandardItemModel(table)
            for label, bone_id in [("(unmapped)", None), *bones]:
                item = QStandardItem(label)
                item.setData(bone_id, Qt.ItemDataRole.UserRole)
                choices.appendRow(item)
            for row, source_name in enumerate(names):
                table.setItem(row, 0, QTableWidgetItem(str(row)))
                table.setItem(row, 1, QTableWidgetItem(source_name))
                chooser = QComboBox()
                chooser.setModel(choices)
                table.setCellWidget(row, 2, chooser)
            previous = getattr(self, "_unresolved_group_choices", None)
            self._unresolved_group_choices, self._unresolved_group_contents = choices, contents
            if previous is not None:
                previous.deleteLater()
            table.resizeColumnsToContents()
        positions = {}
        for position, (label, _bone_id) in enumerate(bones, start=1):
            positions[label.casefold()] = position
        for row, source_name in enumerate(names):
            table.cellWidget(row, 2).setCurrentIndex(positions.get(source_name.casefold(), 0))
            table.item(row, 1).setToolTip(
                "" if row in used_indices else "This source group has no stored vertex weights on this mesh."
            )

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
        if unresolved is None:
            self._fill_unresolved_group_table([], None, set())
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
        self._fill_unresolved_group_table(names, rig, used_indices)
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

    def _refresh_rig_bones(self, *_args, refresh_map=True):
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
        if refresh_map:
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
            work_folders.start(self.settings, work_folders.AVATARS),
            "Skeleton files (*.fbx *.blend *.dae *.ma);;FBX skeleton (*.fbx);;Blender armature (*.blend);;COLLADA skeleton (*.dae);;Maya ASCII skeleton (*.ma)",
        )
        if not path:
            return None
        work_folders.used(self.settings, work_folders.AVATARS, path)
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
        label.setProperty("nexusRole", "notice")
        layout.addWidget(label)
        layout.addStretch(1)
        return page

    def _utilities_page(self):
        page, layout = self._page_layout("Utilities")
        interchange_group = QGroupBox("Import, Export and Recovery")
        interchange_layout = QVBoxLayout(interchange_group)
        for label, callback in (("Import Model…", self.import_model),
                                ("Export OpenSim COLLADA (.dae)…", lambda: self.export_model("dae")),
                                ("Export Selected FBX…", lambda: self.export_model("fbx")),
                                ("Export Selected OBJ…", lambda: self.export_model("obj")),
                                ("Export Selected STL…", lambda: self.export_model("stl")),
                                ("Create Recovery Checkpoint…", self.write_checkpoint)):
            button = QPushButton(label)
            button.clicked.connect(callback)
            interchange_layout.addWidget(button)
        layout.addWidget(CollapsibleSection.from_group(interchange_group, expanded=True))
        layout.addWidget(self._notice_label(
            "Available standalone formats: FBX, BLEND mesh subset, DAE, glTF/GLB, MA mesh subset, OBJ, STL and 3DS. "
            "MAX and STEP files cannot be opened. Export them as FBX in the program they come from."
        ))
        check = CheckPanel(self.check_tools)
        check.section = CollapsibleSection("Check Model", check, expanded=True)
        layout.addWidget(check.section)
        layout.addWidget(CollapsibleSection("Selection Sets", self.selection_set_box, expanded=True))
        layout.addStretch(1)
        return page

    def _nexus_page(self):
        """What only this program has. Large extras, such as a script builder, get a tab of their own beside it."""
        page, layout = self._page_layout("Nexus")
        live_mesh_group = QGroupBox("Live Mesh")
        live_mesh_layout = QVBoxLayout(live_mesh_group)
        live_mesh_layout.addWidget(self._notice_label(
            "Works with Northern Lights Grid Viewer and Aurora Viewer. Log in to your grid there first and turn on the preview in its Live Mesh window. Nexus sends only to the Viewer's authenticated local preview; "
            "it does not log in to or contact a grid. The label below helps identify that Viewer session. "
            "Static geometry, UVs, diffuse colors, multiple materials, and supported images are sent; rig transfer is not implemented."
        ))
        live_mesh_target_row = QFormLayout()
        self.live_mesh_grid_label = QLineEdit(str(self.settings.value(
            "standalone/live_mesh_target_label", "Current Viewer grid"
        )))
        self.live_mesh_grid_label.setPlaceholderText("Grid / Viewer session label")
        self.live_mesh_grid_label.setToolTip(
            "Session label only. Select and log in to the actual grid inside the Viewer before connecting."
        )
        self.live_mesh_grid_label.editingFinished.connect(self._save_live_mesh_preferences)
        live_mesh_target_row.addRow("Grid / Viewer label", self.live_mesh_grid_label)
        self.live_mesh_viewer_port = QSpinBox()
        self.live_mesh_viewer_port.setRange(1, 65535)
        self.live_mesh_viewer_port.setValue(int(self.settings.value(
            "standalone/live_mesh_viewer_port", 17655
        )))
        self.live_mesh_viewer_port.setToolTip("The port shown in the Live Mesh window of the Viewer")
        self.live_mesh_viewer_port.valueChanged.connect(self._save_live_mesh_preferences)
        live_mesh_target_row.addRow("Viewer local port", self.live_mesh_viewer_port)
        live_mesh_layout.addLayout(live_mesh_target_row)
        self.live_mesh_status = QLabel("Stopped")
        self.live_mesh_status.setWordWrap(True)
        live_mesh_layout.addWidget(self.live_mesh_status)
        self.live_mesh_auto = QCheckBox("Send my changes automatically")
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
        layout.addWidget(CollapsibleSection.from_group(live_mesh_group, expanded=True))
        self.main_prim_panel = MainPrimPanel(self)
        layout.addWidget(CollapsibleSection("Main Prim", self.main_prim_panel, expanded=True))
        layout.addWidget(CollapsibleSection("LOD and Physics", LodPanel(self.lod_tools), expanded=True))
        layout.addWidget(CollapsibleSection("Cloth", self.cloth_box))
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
            self.live_mesh_grid_label.text().strip() or "Current Viewer grid",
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
        label.setProperty("nexusRole", "hint")
        return label

    def _build_alice_panel(self):
        self.alice_panel = QWidget()
        layout = QVBoxLayout(self.alice_panel)
        title = QLabel("ChatGPT workspace: not connected")
        title.setProperty("nexusRole", "warning-title")
        title.setWordWrap(True)
        self.alice_connection_status = title
        layout.addWidget(title)
        explanation = QLabel(
            "Continue with ChatGPT to authorize an account and workspace using Nexus Studio's existing browser sign-in. "
            "The standalone app keeps tokens in Windows-protected storage and never falls back to separately billed API usage. "
            "To use OpenRouter instead, with free and paid models, choose it under Provider."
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
        self.openrouter_panel = OpenRouterPanel(self._openrouter_provider, self.settings, self._alice_pool, self)
        self.openrouter_panel.changed.connect(self.refresh_alice_provider_status)
        self.openrouter_panel.said.connect(lambda text: self._append_alice_message("Nyx status", text))
        self.openrouter_panel.new_chat.connect(self.new_nyx_chat)
        layout.addWidget(self.openrouter_panel)
        self.alice_conversation = QTextBrowser()
        self.alice_conversation.setOpenExternalLinks(False)
        self.alice_conversation.setPlainText(
            "Choose a provider above and connect it to start a conversation."
        )
        layout.addWidget(self.alice_conversation, 1)
        self.alice_composer = QPlainTextEdit()
        self.alice_composer.setPlaceholderText("Message Nyx…")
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
        self.alice_dock = self._dock("Nyx", self.alice_panel, Qt.DockWidgetArea.RightDockWidgetArea,
                                     object_name="NexusDockAlice")
        self.tabifyDockWidget(self.nexus_dock, self.alice_dock)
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
        openrouter = current_id == self._openrouter_provider.provider_id
        self.openrouter_panel.setVisible(openrouter)
        self.openrouter_panel.refresh(busy=self._alice_request_worker is not None)
        self.alice_account_button.setVisible(not openrouter)
        status = self.alice_service.status()
        if status is None:
            self.alice_connection_status.setText("No provider is chosen")
            self.alice_send_button.setEnabled(False)
            self.alice_connection_status.setVisible(True)
            self.alice_connection_explanation.setVisible(True)
        else:
            connecting = openrouter and self.openrouter_panel.connecting
            self.alice_connection_status.setText(
                "Waiting for you in the web browser…" if connecting
                else f"{status.display_name}: working…" if self._alice_request_worker is not None
                else f"{status.display_name}: {status.detail}")
            self.alice_send_button.setEnabled(status.connected and self._alice_request_worker is None)
            self.alice_connection_status.setVisible(
                connecting or not status.connected or self._alice_request_worker is not None)
            self.alice_connection_explanation.setVisible(not status.connected and not openrouter)

    def show_alice_account_settings(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Nyx — ChatGPT Account and Workspace")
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
            self._append_alice_message("Nyx status", str(result))

    def _alice_provider_selected(self, index: int):
        provider_id = self.alice_provider_select.itemData(index)
        if provider_id != self.alice_service.selected_provider_id:
            if self._alice_cancel_event is not None:
                self._alice_cancel_event.set()
            self._alice_pending_proposal = None
            self.alice_apply_button.setEnabled(False)
        try:
            self.alice_service.select_provider(provider_id)
            if provider_id is not None:
                self.settings.setValue("standalone/nyx_provider", provider_id)
        except AliceError as exc:
            self._append_alice_message("System", str(exc))
        self.refresh_alice_provider_status()

    def new_nyx_chat(self):
        self._openrouter_provider.new_chat()
        self.alice_conversation.clear()
        self._alice_pending_proposal = None
        self.alice_apply_button.setEnabled(False)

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
            if status.provider_id == self._openrouter_provider.provider_id:
                if not self.openrouter_panel.allow_cost():
                    return
                api_billing_consent = True
            elif status.billing_mode == "separate_api":
                if not self.settings.value(
                        "standalone/alice_allow_separate_api_billing", False, type=bool):
                    raise AliceError(
                        "Separately billed API use is disabled. Enable it in Preferences > Nyx & AI "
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
            self._alice_cancel_event = threading.Event()
            worker = _AliceRequestWorker(
                self.alice_service, prompt, self._alice_cancel_event,
                api_billing_consent,
                self._alice_request_completed,
                self.engine, self.engine.generation,
            )
        except AliceError as exc:
            self._append_alice_message("Nyx status", str(exc))
            return
        self._append_alice_message("You", prompt)
        self.alice_composer.clear()
        self._alice_pending_proposal = None
        self.alice_apply_button.setEnabled(False)
        self._alice_pending_generation = self.engine.generation
        self._alice_request_worker = worker
        self.alice_send_button.setEnabled(False)
        self.alice_stop_button.setEnabled(True)
        self.openrouter_panel.refresh(busy=True)
        self.alice_connection_status.setText(f"{status.display_name}: working…")
        self.alice_connection_status.setVisible(True)
        self._alice_pool.start(worker)

    def stop_alice_request(self):
        if self._alice_cancel_event is not None:
            self._alice_cancel_event.set()
            self.alice_connection_status.setText("Stopping Nyx request…")
            self.alice_stop_button.setEnabled(False)

    def _alice_request_completed(self, worker, proposal, error):
        if worker is not self._alice_request_worker:
            return
        cancelled = self._alice_cancel_event is not None and self._alice_cancel_event.is_set()
        # Only a scene change depends on the scene. An answer in words still counts, and may have been paid for.
        stale = proposal is not None and bool(proposal.actions) and (
            worker.engine is not self.engine
            or worker.generation != self.engine.generation
            or worker.provider_id != self.alice_service.selected_provider_id
        )
        self._alice_request_worker = None
        self._alice_cancel_event = None
        self.alice_stop_button.setEnabled(False)
        if cancelled:
            self._append_alice_message("Nyx status", "Request cancelled; no scene changes were applied.")
        elif stale:
            self._append_alice_message("Nyx status", "Project or scene changed while Nyx was working; response discarded.")
        elif error:
            self._append_alice_message("Nyx error", redact_error(error))
        else:
            self._append_alice_message("Nyx", proposal.text)
            self.openrouter_panel.show_cost()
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
            self, "Review Nyx's proposal", f"Apply these validated scene operations?\n\n{names}",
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
            self._append_alice_message("Nyx status", f"Applied {len(results)} operation(s). One undo restores the prior scene.")
        except Exception as exc:
            self._append_alice_message("Nyx error", redact_error(exc))

    def _build_tool_row(self):
        self.snap_toggle = QCheckBox("Snap")
        self.snap_toggle.setToolTip("Move and draw in exact places: on the grid, or on the corners of other objects (S)")
        self.snap_spacing = self._number(0.25, 0.0001, 100_000.0)
        self.snap_spacing.setSuffix(" m")
        self.snap_spacing.setToolTip("Grid step for snapping, in meters")
        self.tool_row = ToolRow(self)
        self.centralWidget().layout().insertWidget(0, self.tool_row)

    def _toolbar_action(self, toolbar, icon_name: str, action: QAction):
        """Show an action as a small icon. Its name comes first in the tip that appears under the mouse."""
        tip = action.toolTip()
        if tip != action.text():
            action.setToolTip(f"{action.text()}\n{tip}")
        action.setIconVisibleInMenu(False)
        toolbar.addAction(action)
        self._toolbar_icons.append((action, icon_name))

    def _build_quick_access_toolbar(self):
        """The one row under the menus: icons for the tools and the views, lists for the rest."""
        self._toolbar_icons = []
        toolbar = QToolBar("Quick Access")
        toolbar.setIconSize(QSize(20, 20))
        toolbar.setObjectName("NexusQuickAccessToolbar")
        toolbar.setMovable(False)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, toolbar)
        self._toolbar_action(toolbar, "undo", self._undo_action())
        self._toolbar_action(toolbar, "redo", self._redo_action())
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
            self._toolbar_action(toolbar, mode, action)
            self._quick_tool_actions[mode] = action
        toolbar.addWidget(self.axis_tools.build())
        toolbar.addSeparator()
        self._toolbar_action(toolbar, "rotate_view", self.rotate_view_action)
        self.focus_button = FocusButton(self)
        toolbar.addWidget(self.focus_button)
        self.isolate_action = QAction("Isolate", self)
        self.isolate_action.setCheckable(True)
        self.isolate_action.setToolTip(ISOLATE_TIP)
        self.isolate_action.triggered.connect(lambda _checked=False: self.toggle_isolate())
        self._toolbar_action(toolbar, "isolate", self.isolate_action)
        toolbar.addSeparator()
        knife = QAction("Knife Cut", self)
        knife.setToolTip("Cut the selected polygon across two opposite perimeter edges")
        knife.triggered.connect(self.knife_cut_selected_face)
        self._toolbar_action(toolbar, "knife", knife)
        loop = QAction("Loop Cut", self)
        loop.setToolTip("Insert a quad loop from the currently selected edge")
        loop.triggered.connect(self.insert_loop_cut)
        self._toolbar_action(toolbar, "loop", loop)
        measure = QAction("Measure Distance", self)
        measure.setCheckable(True)
        measure.setToolTip(MEASURE_TIP)
        measure.triggered.connect(lambda checked=False: self.measuring.set_on(checked))
        self.measuring.action = measure
        self._toolbar_action(toolbar, "measure", measure)
        pictures = QAction("Reference Pictures", self)
        pictures.setCheckable(True)
        pictures.setToolTip(PICTURES_TIP)
        pictures.triggered.connect(lambda checked=False: self.picture_tools.set_on(checked))
        self.picture_tools.action = pictures
        self._toolbar_action(toolbar, "pictures", pictures)
        toolbar.addSeparator()
        self.shading = QComboBox()
        for label, value in (("Solid", "solid"), ("Wireframe", "wireframe"),
                             ("Material Color", "material")):
            self.shading.addItem(label, value)
        self.shading.setToolTip("Shading for the active modeling view")
        self.shading.currentIndexChanged.connect(self.change_shading)
        self.shading.setMaximumWidth(150)
        toolbar.addWidget(self.shading)
        self.display_menu_button = QToolButton()
        self.display_menu_button.setText("Display")
        self.display_menu_button.setToolTip("Display\nGrid, overlays and object visibility")
        self.display_menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.display_menu = QMenu(self.display_menu_button)
        self.grid_display_action = self.display_menu.addAction("Show Grid")
        self.grid_display_action.setCheckable(True)
        self.grid_display_action.toggled.connect(self._set_grid_visible)
        self.edged_faces_action = self.display_menu.addAction("Edged Faces (F4)")
        self.edged_faces_action.setCheckable(True)
        self.edged_faces_action.toggled.connect(self._toggle_edged_faces)
        self.xray_action = self.display_menu.addAction("X-Ray (Alt+X)")
        self.xray_action.setCheckable(True)
        self.xray_action.toggled.connect(self._set_xray)
        self.overlay_display_action = self.display_menu.addAction("Show Selection Overlays")
        self.overlay_display_action.setCheckable(True)
        self.overlay_display_action.toggled.connect(self._set_overlays_visible)
        self.pictures_display_action = self.display_menu.addAction("Show Reference Pictures")
        self.pictures_display_action.setCheckable(True)
        self.pictures_display_action.setChecked(True)
        self.pictures_display_action.toggled.connect(self.picture_tools.set_shown)
        self.scene_lights_action = self.display_menu.addAction("Use Scene Lights")
        self.scene_lights_action.setCheckable(True)
        self.scene_lights_action.setChecked(True)
        self.scene_lights_action.toggled.connect(self.light_tools.set_shown)
        self.display_menu.addSeparator()
        self.display_menu.addAction("Hide Selected Objects", lambda: self.set_selected_hidden(True))
        self.display_menu.addAction(self.isolate_action)
        self.display_menu.addAction("Unhide All Objects", lambda: self._run("unhide_all", {}))
        self.display_menu.addSeparator()
        self.display_menu.addAction("Freeze Selected Objects", self.layer_panel.freeze_selected)
        self.display_menu.addAction("Unfreeze All Objects", self.layer_panel.unfreeze_all)
        self.gray_frozen_action = self.display_menu.addAction("Show Frozen in Gray")
        self.gray_frozen_action.setCheckable(True)
        self.gray_frozen_action.setChecked(True)
        self.gray_frozen_action.toggled.connect(self._set_gray_frozen)
        self.display_menu_button.setMenu(self.display_menu)
        command_column.fill_display_boxes(self)
        toolbar.addWidget(self.display_menu_button)
        self._toolbar_icons.append((self.display_menu_button, "display"))
        toolbar.addSeparator()
        self.active_view_combo.setParent(toolbar)
        self.active_view_combo.hide()  # the Views list does its work; it only remembers the side
        self.views_button = ViewsButton(self)
        toolbar.addWidget(self.views_button)
        toolbar.addWidget(self.units_combo)
        toolbar.addSeparator()
        self._toolbar_action(toolbar, "light", self.appearance_action)
        self.quick_access_toolbar = toolbar


    def _rotate_view_toggled(self, enabled: bool):
        for canvas in self._canvases.values():
            canvas.update()
            canvas.setCursor(Qt.CursorShape.OpenHandCursor if enabled
                             else Qt.CursorShape.CrossCursor if self._weight_paint_enabled
                             else Qt.CursorShape.ArrowCursor)
        if enabled:
            self.statusBar().showMessage(
                "Rotate View is on: drag a ring in the Perspective view, or drag anywhere to look around. The view cube always works.", 6000)

    def orbit_pivot(self, canvas: ViewportCanvas):
        """The middle of the selection, wherever it is. With nothing selected the middle of everything, when in sight."""
        width, height = max(1, canvas.width()), max(1, canvas.height())
        try:
            bounds = selection_bounds(self.scene)
            if bounds is not None:
                if not in_sight(canvas.state, width, height, bounds):
                    self.statusBar().showMessage(
                        "The view turns around the selection, which is out of sight. Click Focus to see it", 6000)
                return middle(bounds)
            bounds = scene_bounds(self.scene)
            if bounds is None:
                return None
            center = middle(bounds)
            projected = project_world_point(canvas.state, width, height, center)
        except (ValueError, KeyError):
            return None
        if projected is None:
            return None
        (x, y), _depth = projected
        return center if 0.0 <= x <= width and 0.0 <= y <= height else None

    def _focus_transform_control(self, key: str):
        self.show_command_tab()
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
            self._leave_view_tools(keep_pivot=mode in ("move", "rotate"))
            if hasattr(self, "type_in"):
                self.type_in.refresh()
            for canvas in self._canvases.values():
                canvas.update()

    def _stop_rotate_view(self):
        """Picking another tool takes the left mouse button back from Rotate View."""
        if hasattr(self, "rotate_view_action"):
            self.rotate_view_action.setChecked(False)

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
        self._leave_view_tools(keep_pivot=mode in ("move", "rotate"))
        self._schedule_session_save()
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
            ("save_next", "Save Next Number", "Ctrl+Alt+S", self.save_next_number),
        ):
            action = QAction(label, self)
            action.setShortcut(shortcut)
            action.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
            action.triggered.connect(callback)
            self.file_actions[key] = action
            file_menu.addAction(action)
        self.recent_projects_menu = file_menu.addMenu("Open Recent")
        self._refresh_recent_projects_menu()
        self.file_actions["save_next"].setToolTip("Save a new file: House01, House02. The older ones stay")
        folder_action = file_menu.addAction("Open Work Folder")
        folder_action.setToolTip("Show Documents > Nexus Studio, with folders for your scenes, imports, exports and pictures")
        folder_action.triggered.connect(lambda _checked=False: work_folders.show())
        saving_action = file_menu.addAction("Autosave and Saving…")
        saving_action.setToolTip("Choose how often Nexus saves a copy by itself, where, and whether saves get numbers")
        saving_action.triggered.connect(lambda _checked=False: self.show_preferences("Saving"))
        recovery_action = file_menu.addAction("Restore Autosave…")
        recovery_action.triggered.connect(self.recover_automatic_snapshot)
        export_source_action = file_menu.addAction("Export Preserved Original Source…")
        export_source_action.setToolTip("Write an imported original file retained in this .nexus project")
        export_source_action.triggered.connect(self.export_preserved_source)
        file_menu.addSeparator()
        for label, callback in (("Import Model…", self.import_model),
                                ("Export OpenSim COLLADA (.dae)…", lambda: self.export_model("dae")),
                                ("Export FBX (.fbx)…", lambda: self.export_model("fbx")),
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
        self.select_tools.fill_edit_menu(edit_menu)
        edit_menu.addSeparator()
        edit_menu.addAction("Delete Selection\tDel", self.delete_selection)
        edit_menu.addAction("Delete All Objects…", self.delete_all_objects)
        edit_menu.addSeparator()
        preferences_action = edit_menu.addAction("Preferences…")
        preferences_action.triggered.connect(lambda _checked=False: self.show_preferences())
        group_menu = self.menuBar().addMenu("Group")
        group_menu.setToolTipsVisible(True)
        self.group_tools.menu_actions = self.group_tools.fill_menu(group_menu)
        view_menu = self.menuBar().addMenu("View")
        self.rotate_view_action = QAction("Rotate View", self)
        self.rotate_view_action.setCheckable(True)
        self.rotate_view_action.setToolTip(
            "Turn the camera around your model; the model itself does not move.\n"
            "Click this, then drag the blue ring to turn, the red ring to tilt, or anywhere else for both.\n"
            "Click it again or press Escape to stop. The cube in the corner of each view always works.\n"
            "Any time: hold Alt and drag with the middle button, or drag with the right button."
        )
        self.rotate_view_action.toggled.connect(self._rotate_view_toggled)
        view_menu.addAction(self.rotate_view_action)
        self.appearance_action = QAction("Light Mode", self)
        self.appearance_action.triggered.connect(lambda: self.set_light_mode(not self.light_mode))
        view_menu.addAction(self.appearance_action)
        view_menu.addSeparator()
        for dock in self._docks.values():
            if dock not in (self.command_dock, self.nexus_dock):
                view_menu.addAction(dock.toggleViewAction())
        view_menu.addAction(self.uv_window.toggle)
        view_menu.addSeparator()
        reset_workspace = view_menu.addAction("Reset Workspace")
        reset_workspace.setToolTip("Restore the default panel arrangement and a usable window size")
        reset_workspace.triggered.connect(self.reset_workspace)
        help_menu = self.menuBar().addMenu("Help")
        self.help_menu = help_menu
        self.updates = Updates(self, full_version(Path(__file__).resolve().parents[1]), self.log_directory.parent,
                               install=update_install.install_folder())
        update_action = help_menu.addAction("Check for Updates…")
        update_action.setToolTip("See whether there is a newer Nexus, and what is new in it")
        update_action.triggered.connect(lambda _checked=False: self.updates.look_now())
        folder = self.updates.install
        if (folder is not None and not setup_update.by_setup(folder)
                and not update_install.is_installed(folder, update_install.Places.usual())):
            install_action = help_menu.addAction("Install Nexus Studio…")
            install_action.setToolTip("Give Nexus its own place on this computer and an icon in the Start menu")
            install_action.triggered.connect(
                lambda _checked=False: InstallWindow(self, folder, self.updates.version).exec())
        help_menu.addSeparator()
        about_action = help_menu.addAction("About Nexus Studio…")
        about_action.triggered.connect(self.show_about_dialog)

    def offer_graphics_card(self, start_check):
        """Nexus repaired its start by leaving the graphics card alone. Help has the way back."""
        def again():
            start_check.try_card_again()
            action.setEnabled(False)
            self.statusBar().showMessage("Nexus will use the graphics card the next time you open it.", 10000)

        action = self.help_menu.addAction("Try the Graphics Card Again")
        action.setToolTip("The next start uses the graphics card. If that fails again, Nexus repairs itself again")
        action.triggered.connect(lambda _checked=False: again())
        self.statusBar().showMessage(
            "Nexus could not use the graphics card, so it draws without it. Everything works, only slower.", 20000)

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
            path = str(saving.full_path(item))
            key = os.path.normcase(path)
            if key not in seen:
                result.append(path)
                seen.add(key)
            limit = int(self.settings.value("standalone/recent_project_limit", _MAX_RECENT_PROJECTS))
            if len(result) >= min(20, max(1, limit)):
                break
        return result

    def _remember_recent_project(self, path: str | Path):
        resolved = str(saving.full_path(path))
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
                # Asking a computer that is switched off would stop Nexus for many seconds.
                missing = not saving.on_network(project) and not project.is_file()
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
        if self.project_path is not None and saving.folder_is_there(self.project_path.parent):
            return str(self.project_path.parent / default_name) if default_name else str(self.project_path.parent)
        saved = str(self.settings.value("standalone/last_project_directory", "") or "")
        directory = Path(saved).expanduser() if saved else work_folders.root() / work_folders.SCENES
        if not saving.folder_is_there(directory):
            directory = Path.home()
        return str(directory / default_name) if default_name else str(directory)

    def _open_recent_project(self, path: str):
        project = Path(path)
        if saving.on_network(project) and not saving.folder_is_there(project.parent):
            self.report_error(f"This place cannot be reached right now:\n{project.parent}\n\n"
                              "The project stays in the list. Try again when the other computer or drive is on.")
            return False
        if not project.is_file():
            self._clear_missing_recent_project(path)
            self.report_error(f"Recent project could not be found and was removed from the list:\n{path}")
            return False
        return self._open_project_path(project)

    def _clear_missing_recent_project(self, path: str):
        key = os.path.normcase(str(saving.full_path(path)))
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
        interval = int(self.settings.value("standalone/auto_recovery_interval_minutes", 5)) * 60 * 1000
        if timer.interval() != interval or not timer.isActive():
            timer.setInterval(interval)
            timer.start()

    def _snapshot_payload(self) -> dict:
        return {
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

    def _create_auto_recovery_snapshot(self):
        if (not self.dirty or self._auto_recovery_busy or self._read_only_assets
                or self._live_mesh_build_busy
                or self.drag_tools.drag is not None or self.shape_sizer.drag is not None or self.light_tools.drag is not None
                or self.line_tools.drag is not None or self.picture_tools.drag is not None
                or self.uvw_tools.drag is not None or self.uv_canvas.drag is not None):  # only a preview so far
            return
        try:
            # Capture a detached owner-thread snapshot; archive compression, integrity
            # work, and disk writes are performed by the recovery worker.
            payload = self._snapshot_payload()
            self.auto_recovery_store.retention = int(
                self.settings.value("standalone/auto_recovery_retention", 5)
            )
            worker = _AutoRecoveryWorker(
                self.saving.autosaves(), payload, self._auto_recovery_completed
            )
            self._auto_recovery_worker = worker
            self._auto_recovery_busy = True
            self._auto_recovery_pool.start(worker)
            self.statusBar().showMessage("Autosaving…")
        except (ValueError, TypeError, OSError) as exc:
            self.statusBar().showMessage(f"Autosave did not work: {exc}", 10000)

    @Slot(object, object)
    def _auto_recovery_completed(self, entry, error):
        problem = getattr(getattr(self._auto_recovery_worker, "store", None), "problem", "")
        self._auto_recovery_busy = False
        self._auto_recovery_worker = None
        if error:
            self.statusBar().showMessage(f"Autosave did not work: {error}", 12000)
        elif problem:
            self.statusBar().showMessage(f"Autosaved on this computer only. {problem}", 12000)
        else:
            self.statusBar().showMessage(
                f"Autosaved: {entry.display_name}", 6000
            )

    def recover_automatic_snapshot(self):
        entries = self.saving.autosaves().entries()
        if not entries:
            QMessageBox.information(self, "Restore Autosave", "There are no autosaves yet.")
            return
        labels = [f"{entry.display_name}  [{index + 1}]" for index, entry in enumerate(entries)]
        selected, accepted = QInputDialog.getItem(
            self, "Restore Autosave", "Choose a copy:", labels, 0, False
        )
        if not accepted:
            return
        try:
            entry = entries[labels.index(selected)]
        except ValueError:
            return
        source = Path(entry.source_project_path) if entry.source_project_path else None
        there = source is not None and saving.folder_is_there(source.parent) and source.is_file()
        restore_path = source if there else None
        self._open_project_path(
            entry.snapshot_path,
            resulting_path=restore_path,
            dirty_after_load=True,
            add_recent=restore_path is not None,
        )

    def reset_workspace(self):
        self.restoreState(self._default_workspace_state, 1)
        self.uv_window.forget_place()
        self.resize(1500, 940)
        self._ensure_window_visible()
        self._schedule_session_save()

    def show_preferences(self, page: str = ""):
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

        saving_page = SavingPage(dialog, self.settings, self._notice_label)
        pages.addTab(saving_page, "Saving")

        alice = QWidget(dialog)
        alice_form = QFormLayout(alice)
        alice_api_billing = QCheckBox(
            "Allow paid AI models from a manually selected API provider, such as OpenRouter", alice
        )
        alice_api_billing.setChecked(self.settings.value(
            "standalone/alice_allow_separate_api_billing", False, type=bool
        ))
        alice_form.addRow(alice_api_billing)
        alice_form.addRow(self._notice_label(
            "Off by default. Free models on OpenRouter always work. The first time you use a paid one, Nyx asks, and yes turns "
            "this on. Paid models use the credit on your own account. This never changes the ChatGPT workspace provider."
        ))
        pages.addTab(alice, "Nyx & AI")

        update_page = QWidget(dialog)
        update_form = QFormLayout(update_page)
        update_mode = QComboBox(update_page)
        for label, mode in UPDATE_MODES:
            update_mode.addItem(label, mode)
        update_mode.setCurrentIndex(update_mode.findData(self.settings.value(UPDATE_MODE, "ask")))
        update_form.addRow("New versions", update_mode)
        update_form.addRow(self._notice_label(
            "Nexus looks for a new version when it opens. It never installs one without asking you."))
        pages.addTab(update_page, "Updates")
        for index in range(pages.count()):
            if pages.tabText(index) == page:
                pages.setCurrentIndex(index)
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
            saving_page.store()
            self.settings.setValue("standalone/alice_allow_separate_api_billing", alice_api_billing.isChecked())
            self.settings.setValue(UPDATE_MODE, update_mode.currentData())
            self.settings.sync()
            self._refresh_recent_projects_menu()
            selected_unit = self.units_combo.findData(default_units.currentData())
            if selected_unit >= 0 and selected_unit != self.units_combo.currentIndex():
                self.units_combo.setCurrentIndex(selected_unit)
            self._configure_recovery_timer()

        def restore_defaults():
            default_units.setCurrentIndex(default_units.findData(PREFERENCE_DEFAULTS["standalone/default_display_unit"]))
            recent_limit.setValue(PREFERENCE_DEFAULTS["standalone/recent_project_limit"])
            saving_page.show_values(PREFERENCE_DEFAULTS.get)
            alice_api_billing.setChecked(PREFERENCE_DEFAULTS["standalone/alice_allow_separate_api_billing"])
            update_mode.setCurrentIndex(update_mode.findData(PREFERENCE_DEFAULTS[UPDATE_MODE]))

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
        heading.setProperty("nexusRole", "heading")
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
            f"Standalone development build\nVersion {full_version(docs_root)}\n"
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

    def activate_viewport(self, viewport_id: str):
        """Make a visible view the active one without rebuilding the view layout.

        Rebuilding hides every 3D view for a moment, which flickers and takes
        keyboard focus away in the middle of a click.
        """
        if self.layout.active_viewport_id == viewport_id:
            return
        self.layout.set_active(viewport_id)
        for canvas in self._canvases.values():
            canvas.update()
        self.mark_dirty()
        self.update_status()
        self._sync_display_controls()
        self._sync_active_view_control()

    def set_view_type(self, viewport_id: str, view_type: str):
        """Show another side, or Perspective, in one view and make it the active view."""
        self.activate_viewport(viewport_id)
        self.active_view_combo.setCurrentIndex(self.active_view_combo.findData(view_type))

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
        if hasattr(self, "views_button"):
            self.views_button.refresh()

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

    def _gizmo_origin(self, object_id: str):
        """The object's pivot, or the middle of the selected points, edges or polygons."""
        if self._move_drag and self._move_drag.get("pivot"):
            return self._move_drag["pivot"][0]
        if self.scene.selection_mode == "object" or self.scene.component_object_id != object_id:
            return object_world_origin(self.scene, object_id)
        if self._move_drag and "component" in self._move_drag and self._move_drag["tool"] != "move":
            return self._move_drag["origin"]
        selected = component_vertices(self.scene)
        if not selected:
            raise ValueError("Nothing is selected")
        if self.scene.objects[object_id].spline is not None:
            selected = [index for index in selected if index % 3 == 0]  # its points, without their handles
        vertices = self.scene.objects[object_id].mesh.vertices
        copied = self._move_drag.get("part_copy") if self._move_drag else None
        if copied is not None and copied[0].id in self.scene.objects:  # the handles go along with the copy
            vertices = copied[0].mesh.vertices
            selected = range(len(vertices))
        middle = tuple(sum(vertices[index][axis] for index in selected) / len(selected) for axis in range(3))
        return tuple(float(value) for value in world_points(object_world_matrix(self.scene, object_id), [middle])[0])

    def _gizmo_axes(self, canvas: ViewportCanvas, object_id: str):
        if self._move_drag and self._move_drag.get("pivot") and self._move_drag["pivot"][1]:
            return self._move_drag["pivot"][1]
        return self.axis_tools.axes(canvas.state, object_id)

    def _gizmo_tool(self) -> str | None:
        """The handles to show: the chosen tool, or Move while Select is on and part of a mesh is picked."""
        if (getattr(self, "transform_tool", None) is None
                or self.selection_mode.currentData() != self.scene.selection_mode
                or self.scene.active_object_id not in self.scene.selected_object_ids):
            return None
        if self.attach_tools.on or self.measuring.on or self.picture_tools.on or self.uvw_tools.shown() is not None or self.drag_tools.tool or self.shape_sizer.on and self.shape_sizer.shown() is not None:
            return None
        tool = self.transform_tool.currentData()
        if tool in {"move", "rotate", "scale"}:
            return tool
        return "move" if self.scene.selection_mode != "object" else None

    @staticmethod
    def _gizmo_place(canvas: ViewportCanvas, origin):
        """Return (screen point, meters per pixel) at ``origin``, or ``None`` when it is behind the camera."""
        size = max(1, canvas.width()), max(1, canvas.height())
        projected = project_world_point(canvas.state, *size, origin)
        if projected is None:
            return None
        right = view_axes(canvas.state)[0]
        # Measure over a tiny step, so a close-up never reaches behind the camera.
        step = canvas.state.distance / 1000.0
        beside = project_world_point(canvas.state, *size, tuple(origin[i] + step * right[i] for i in range(3)))
        if beside is None:
            return None
        length = math.hypot(beside[0][0] - projected[0][0], beside[0][1] - projected[0][1])
        return (projected[0], step / length) if length > 1e-9 else None

    @staticmethod
    def _gizmo_pixels(canvas: ViewportCanvas, full: float) -> float:
        return min(full, 0.3 * min(canvas.width(), canvas.height()))

    def _transform_gizmo(self, canvas: ViewportCanvas):
        """Return the middle and, per axis, (screen end, world axis, screen direction, pixels per meter)."""
        object_id = self.scene.active_object_id
        if object_id not in self.scene.objects:
            return None, ()
        origin = self._gizmo_origin(object_id)
        place = self._gizmo_place(canvas, origin)
        if place is None:
            return None, ()
        center, meters = place
        size = self._gizmo_pixels(canvas, SIZE)
        length = size * meters
        axes = []
        for axis in self._gizmo_axes(canvas, object_id):
            end = project_world_point(
                canvas.state, max(1, canvas.width()), max(1, canvas.height()),
                tuple(origin[index] + axis[index] * length for index in range(3)),
            )
            delta = (0.0, 0.0) if end is None else (end[0][0] - center[0], end[0][1] - center[1])
            pixels = math.hypot(*delta)
            if pixels < 0.16 * size:  # pointing at the viewer: dragging it would jump
                axes.append((None, axis, (0.0, 0.0), 0.0))
                continue
            axes.append((end[0], axis, (delta[0] / pixels, delta[1] / pixels), pixels / length))
        return center, tuple(axes)

    def _rotation_gizmo_rings(self, canvas: ViewportCanvas):
        object_id = self.scene.active_object_id
        if object_id not in self.scene.objects:
            return ()
        origin = self._gizmo_origin(object_id)
        place = self._gizmo_place(canvas, origin)
        if place is None:
            return ()
        radius = self._gizmo_pixels(canvas, RING) * place[1]
        rings = []
        for directions in self._ring_directions(canvas, object_id):
            points = []
            for direction in directions:
                projection = project_world_point(
                    canvas.state, max(1, canvas.width()), max(1, canvas.height()),
                    tuple(origin[i] + radius * direction[i] for i in range(3)),
                )
                if projection is None:
                    points = []
                    break
                points.append(projection[0])
            rings.append(tuple(points))
        return tuple(rings)

    def _ring_directions(self, canvas: ViewportCanvas, object_id: str):
        """65 directions around each axis; the cyclic order turns right-handed."""
        basis = self._gizmo_axes(canvas, object_id)
        turns = [(math.cos(step * math.tau / 64), math.sin(step * math.tau / 64)) for step in range(65)]
        return [[tuple(cosine * basis[(axis + 1) % 3][i] + sine * basis[(axis + 2) % 3][i] for i in range(3))
                 for cosine, sine in turns] for axis in range(3)]

    def _rotation_ring_depths(self, canvas: ViewportCanvas):
        """How far each ring point lies behind (+) or in front of (-) the middle."""
        forward = view_axes(canvas.state)[2]
        return [[sum(direction[i] * forward[i] for i in range(3)) for direction in directions]
                for directions in self._ring_directions(canvas, self.scene.active_object_id)]

    def _gizmo_handle_at(self, canvas: ViewportCanvas, point: QPointF):
        """Return the Move, Rotate or Scale handle under the pointer, or ``None``."""
        tool = self._gizmo_tool()
        if tool is None:
            return None
        try:
            center, axes = self._transform_gizmo(canvas)
            if center is None:
                return None
            if math.hypot(point.x() - center[0], point.y() - center[1]) > SIZE * 1.6:
                return None
            rings = self._rotation_gizmo_rings(canvas) if tool == "rotate" else ()
        except (ValueError, KeyError, ArithmeticError):
            return None  # nothing selected
        return handle_at(tool, center, axes, rings, point)

    def _soft_ring_shape(self, canvas: ViewportCanvas):
        """Return (screen point, radius, pixels per meter) of the area Soft Selection reaches."""
        if self._soft_settings() is None:
            return None
        parts = self._component_weights()
        if parts is None:
            return None
        origin = self._gizmo_origin(self.scene.component_object_id)
        place = self._gizmo_place(canvas, origin)
        if place is None:
            return None
        _matrix, points, indices, _weights = parts
        chosen = indices[:len(component_vertices(self.scene))]  # the rest only follows
        reach = farthest_distance(points[chosen], origin) + self.soft_falloff.value()
        return place[0], reach / place[1], 1.0 / place[1]

    def _begin_transform_drag(self, canvas: ViewportCanvas, point: QPointF, *, copying: bool = False) -> bool:
        tool = self._gizmo_tool()
        axis_index, grabbed = self._gizmo_handle_at(canvas, point), None
        if axis_index is None:
            grabbed = self.snapping.grab_at(canvas, point)  # a corner of the selection moves it freely
            if grabbed is None:
                return False
            axis_index = CENTER
        object_id = self.scene.active_object_id
        component = self.scene.selection_mode != "object"
        if component and (self.scene.component_object_id != object_id or not component_vertices(self.scene)):
            return False
        placing = self.pivot_tools.on and not component
        object_ids = ([object_id] if component else self.pivot_tools.begin() if placing
                      else self._selected_transform_roots())
        if not object_ids:
            return False
        if any(target in self.scene.protected_components for target in object_ids):
            self.statusBar().showMessage("A selected object is protected; transform cancelled.", 3500)
            return False
        center, axes = self._transform_gizmo(canvas)
        if center is None:
            return False
        start_angle, ring_orientation, ring_line = 0.0, 1.0, None
        if tool == "rotate":
            start_angle = math.atan2(point.y() - center[1], point.x() - center[0])
            ring = self._rotation_gizmo_rings(canvas)[axis_index]
            first = (ring[0][0] - center[0], ring[0][1] - center[1])
            second = (ring[1][0] - center[0], ring[1][1] - center[1])
            ring_orientation = 1.0 if first[0] * second[1] - first[1] * second[0] >= 0 else -1.0
            reach = [math.hypot(x - center[0], y - center[1]) for x, y in ring]
            if min(reach) < 0.3 * max(reach):
                # Seen from the side the ring is almost a line, so follow the pointer along it.
                depths = self._rotation_ring_depths(canvas)[axis_index]
                front = min(range(64), key=depths.__getitem__)
                before, after = ring[(front - 1) % 64], ring[front + 1]
                length = math.hypot(after[0] - before[0], after[1] - before[1])
                ring_line = ((after[0] - before[0]) / length / max(reach), (after[1] - before[1]) / length / max(reach))
        self._move_drag = {
            "object_id": object_id,
            "object_ids": object_ids,
            "viewport_id": canvas.state.viewport_id,
            "tool": tool,
            "axis_index": axis_index,
            "start": point,
            "center": center,
            "origin": self._gizmo_origin(object_id),
            "axes": axes,
            "start_angle": start_angle,
            "last_pointer_angle": start_angle,
            "accumulated_angle": 0.0,
            "ring_orientation": ring_orientation,
            "ring_line": ring_line,
            "readout": "",
            "source": grabbed.point if grabbed else self._gizmo_origin(object_id),
            "targets": None,
            "copying": (copying or self._copy_next) and not placing and (not component or self.part_tools.can_copy()),
            "stand_ins": {},
            "original_states": {
                target: (self.scene.objects[target].position, self.scene.objects[target].rotation_degrees,
                         self.scene.objects[target].scale)
                for target in (() if placing else object_ids)
            },
            "dirty_before": self.dirty,
            "previewed": False,
        }
        if placing:
            self.pivot_tools.show(self._move_drag, "", None)
        if component:
            obj = self.scene.objects[object_id]
            if (obj.skin_binding is not None
                    and list(obj.skin_binding.rest_vertices) != list(obj.mesh.vertices)):
                self._move_drag = None
                self.statusBar().showMessage(
                    "Reset the pose to its rest position before editing this rigged mesh.", 5000)
                return False
            try:
                self._move_drag["component"] = self._component_weights()
            except ValueError as exc:
                self._move_drag = None
                self.report_error(str(exc))
                return False
            self._move_drag["original_vertices"] = obj.mesh.vertices
            if self._move_drag["copying"] and not self.part_tools.begin_copy(self._move_drag):
                self._move_drag = None
                return True  # the press is used up, so the reason and the selection stay
            if self.poly_tools.preserve_uvs and obj.mesh.uv_maps and not self._move_drag["copying"]:
                _matrix, points, indices, _weights = self._move_drag["component"]
                self._move_drag["original_uvs"] = obj.mesh.uv_maps
                self._move_drag["kept_uvs"] = KeptUvs(points, obj.mesh.faces, obj.mesh.uv_maps, indices)
            kind = self.poly_tools.constraint
            if kind != "none" and obj.spline is None and not self._move_drag["copying"]:
                _matrix, points, indices, _weights = self._move_drag["component"]
                self._move_drag["constraint"] = Constraint(
                    kind, points, obj.mesh.faces, indices, component_vertices(self.scene))
        if tool == "move" and self.snapping.is_on():
            drag = self._move_drag
            # A copy may stick to the object it came from.
            drag["targets"] = self.snapping.others(
                [] if drag["copying"] or placing else object_ids,
                (object_id, drag["component"][2]) if component and not drag["copying"] else None)
        return True

    def _component_positions(self, drag, operation_id: str, parameters: dict):
        """Turn an object-style drag into new positions for the selected part of the mesh."""
        matrix, points, indices, weights = drag["component"]
        tool, value = {"move_object_world": ("move", parameters.get("delta")),
                       "rotate_object": ("rotate", parameters.get("delta_degrees")),
                       "scale_object": ("scale", parameters.get("factors"))}[operation_id]
        axes = [axis[1] for axis in drag["axes"]]
        if tool == "rotate":  # turn the way the rings are drawn, also when the axes are mirrored
            axes = [self._ring_axis(axes, index) for index in range(3)]
        moved = transformed_points(points[indices], weights, drag["origin"], axes, tool, value)
        if "constraint" in drag:
            moved = drag["constraint"].apply(moved)
        return indices.tolist(), local_points(matrix, moved)

    @staticmethod
    def _ring_axis(axes, index: int):
        """The world direction a ring turns around, right-handed."""
        a, b = axes[(index + 1) % 3], axes[(index + 2) % 3]
        normal = (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
        length = math.hypot(*normal)
        return tuple(value / length for value in normal)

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

    def _finish_transform_drag(self, canvas: ViewportCanvas, point: QPointF) -> bool:
        """Apply the drag. False means the pointer never moved, so it was only a click."""
        drag = self._move_drag
        self._move_drag = None
        if drag is not None:
            QTimer.singleShot(0, self, self.snapping.clear)
        if drag is None or canvas.state.viewport_id != drag["viewport_id"]:
            if drag is not None:
                self._restore_transform_drag(drag)
            return True
        start = drag["start"]
        if math.hypot(point.x() - start.x(), point.y() - start.y()) < 2.0:
            self._restore_transform_drag(drag)
            self._refresh_transform_preview()
            return False
        try:
            self._accumulate_rotation_drag(drag, point)
            operation_id, parameters = self._transform_operation(drag, canvas, point)
            self._restore_transform_drag(drag)
            if parameters is not None and "pivot" in drag:
                self.pivot_tools.finish(drag, operation_id, parameters)
            elif parameters is not None and drag["copying"]:
                self._copy_next = False
                self._refresh_tool_row()
                if "component" in drag:
                    places = self._component_positions(drag, operation_id, parameters)
                    QTimer.singleShot(0, self, lambda: self.part_tools.finish_copy(
                        drag["object_id"], drag["part_copy"][1], *places))
                    self._refresh_transform_preview()
                    return True
                change, value = {"move_object_world": ("move", "delta"), "rotate_object": ("rotate", "delta_degrees"),
                                 "rotate_object_world": ("rotate_world", "turn"),
                                 "scale_object": ("scale", "factors")}[operation_id]
                # Ask after the mouse button is fully released, or the view would keep the mouse.
                QTimer.singleShot(0, self, lambda: self._copy_selected(change, parameters[value]))
            elif parameters is not None and "component" in drag:
                indices, positions = self._component_positions(drag, operation_id, parameters)
                if self._run("set_component_positions", {
                        "object_id": drag["object_id"], "vertex_indices": indices, "positions": positions}):
                    self.statusBar().showMessage(f"Moved {len(indices):,} points", 3000)
            elif parameters is not None:
                self._run_transform_batch(operation_id, parameters)
        except (ValueError, KeyError) as exc:
            self._restore_transform_drag(drag)
            self.report_error(str(exc))
        self._refresh_transform_preview()
        return True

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
        tool, handle = drag["tool"], drag["axis_index"]
        used = handle if isinstance(handle, tuple) else () if handle == CENTER else (handle,)
        names = " ".join("XYZ"[index] for index in used)
        if tool == "move":
            target = self.snapping.target(canvas, point, drag["targets"]) if drag["targets"] is not None else None
            if target is not None:
                parts = self._travel_to(drag, used, target.point)
            elif handle == CENTER:
                delta = viewport_drag_delta(
                    canvas.state, max(1, canvas.width()), max(1, canvas.height()), drag["origin"], dx, dy,
                )
                world = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
                parts = [(axis, amount) for axis, amount in zip(world, delta) if abs(amount) > 1e-9]
            else:
                parts = self._axis_travel(drag, used, dx, dy)
            if target is None and self.snapping.is_on() and "grid" in self.snapping.kinds():
                parts = [(axis, self._snapped_travel(drag["source"], axis, amount)) for axis, amount in parts]
            delta = tuple(sum(axis[i] * amount for axis, amount in parts) for i in range(3))
            drag["readout"] = ("  ".join(f"{name} {amount:+.3f} m" for name, (_axis, amount)
                                         in zip((["XYZ"[i] for i in used]), parts)) if used else
                               f"{math.hypot(*delta):.3f} m")
            if not any(abs(value) > 1e-12 for value in delta):
                return "move_object_world", None
            return "move_object_world", {"object_ids": drag["object_ids"], "delta": delta}
        if tool == "rotate":
            delta_angle = drag["accumulated_angle"]
            if self.angle_snap.isChecked():
                step = self.angle_step.value()
                delta_angle = round(delta_angle / step) * step
            drag["readout"] = f"{names} {delta_angle:+.1f}\u00b0"
            if abs(delta_angle) < 1e-6:
                return "rotate_object", None
            if "component" not in drag and self.axis_tools.space() != "local":
                axis = self._ring_axis([item[1] for item in drag["axes"]], handle)
                return "rotate_object_world", {"object_ids": drag["object_ids"],
                                               "turn": tuple(delta_angle * value for value in axis)}
            delta = tuple(delta_angle if i == handle else 0.0 for i in range(3))
            return "rotate_object", {"object_ids": drag["object_ids"], "delta_degrees": delta, "local": True}
        if handle == CENTER:
            exponent = (dx - dy) / 180.0
            used = (0, 1, 2)
        else:
            along = [sum(drag["axes"][index][2][i] for index in used) for i in range(2)]
            exponent = (dx * along[0] + dy * along[1]) / (100.0 * max(1e-6, math.hypot(*along)))
        factor = math.exp(max(-4.0, min(4.0, exponent)))
        if self.percent_snap.isChecked():
            step = self.percent_step.value()
            factor = max(1.0, round(factor * 100.0 / step)) * step / 100.0
        factors = tuple(factor if i in used else 1.0 for i in range(3))
        drag["readout"] = f"{names} {factor * 100:.0f} %".strip()
        if abs(factor - 1.0) < 1e-8:
            return "scale_object", None
        return "scale_object", {"object_ids": drag["object_ids"], "factors": factors}

    @staticmethod
    def _axis_travel(drag, used, dx: float, dy: float):
        """Split a mouse move into meters along one or two of the gizmo's axes."""
        steps = [tuple(value * drag["axes"][index][3] for value in drag["axes"][index][2]) for index in used]
        world = [drag["axes"][index][1] for index in used]
        if len(used) == 1:
            (x, y), = steps
            return [(world[0], (dx * x + dy * y) / (x * x + y * y))]
        (ax, ay), (bx, by) = steps
        area = ax * by - ay * bx
        return [(world[0], (dx * by - dy * bx) / area), (world[1], (ax * dy - ay * dx) / area)]

    @staticmethod
    def _travel_to(drag, used, target):
        """How far to go so the held spot meets ``target``, or lines up with it on the dragged axes."""
        wanted = [target[i] - drag["source"][i] for i in range(3)]
        if not used:
            return [((1.0, 0.0, 0.0), wanted[0]), ((0.0, 1.0, 0.0), wanted[1]), ((0.0, 0.0, 1.0), wanted[2])]
        axes = [drag["axes"][index][1] for index in used]
        along = [sum(axis[i] * wanted[i] for i in range(3)) for axis in axes]
        if len(axes) == 1:
            return [(axes[0], along[0])]
        lean = sum(axes[0][i] * axes[1][i] for i in range(3))  # 0 unless a parent skews the axes
        return [(axes[0], (along[0] - lean * along[1]) / (1.0 - lean * lean)),
                (axes[1], (along[1] - lean * along[0]) / (1.0 - lean * lean))]

    def _snapped_travel(self, origin, axis, amount: float) -> float:
        """Snap along the dragged axis only, so the other directions never jump.

        Straight world directions land on the grid; a turned axis moves in even steps.
        """
        step = self.snap_spacing.value()
        main = max(range(3), key=lambda i: abs(axis[i]))
        if abs(axis[main]) < 0.999999:
            return round(amount / step) * step
        target = round((origin[main] + amount * axis[main]) / step) * step
        return (target - origin[main]) / axis[main]

    def _restore_transform_drag(self, drag):
        for object_id in drag["stand_ins"]:
            self.scene.objects.pop(object_id, None)
        for object_id, state in drag["original_states"].items():
            obj = self.scene.objects.get(object_id)
            if obj is not None:
                obj.position, obj.rotation_degrees, obj.scale = state
                if "original_vertices" in drag:
                    obj.mesh.vertices = drag["original_vertices"]
                if "original_uvs" in drag:
                    obj.mesh.uv_maps = drag["original_uvs"]
        self.dirty = drag["dirty_before"]
        self._update_window_title()

    def _preview_transform_drag(self, canvas: ViewportCanvas, point: QPointF):
        drag = self._move_drag
        if drag is None or canvas.state.viewport_id != drag["viewport_id"]:
            return
        try:
            self._accumulate_rotation_drag(drag, point)
            operation_id, parameters = self._transform_operation(drag, canvas, point)
            if "pivot" in drag:
                self.pivot_tools.show(drag, operation_id, parameters)
                for viewport in self._canvases.values():
                    viewport.update()
                return
            self._restore_transform_drag(drag)
            if parameters is not None and "part_copy" in drag:
                self.part_tools.show_copy(drag, self._component_positions(drag, operation_id, parameters)[1])
            elif parameters is not None and "component" in drag:
                vertices = list(drag["original_vertices"])
                for index, position in zip(*self._component_positions(drag, operation_id, parameters)):
                    vertices[index] = position
                mesh = self.scene.objects[drag["object_id"]].mesh
                mesh.vertices = vertices
                if "kept_uvs" in drag:
                    matrix, _points, indices, _weights = drag["component"]
                    mesh.uv_maps = drag["kept_uvs"].after(world_points(matrix, [vertices[index] for index in indices]))
            elif parameters is not None:
                if drag["copying"]:
                    self._show_originals(drag)
                for object_id in drag["object_ids"]:
                    if operation_id == "move_object_world":
                        translate_object_world(self.scene, object_id, parameters["delta"])
                    elif operation_id == "rotate_object_world":
                        rotate_object_world(self.scene, object_id, parameters["turn"])
                    elif operation_id == "rotate_object":
                        self.scene.rotate_object(object_id, parameters["delta_degrees"], local=True)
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

    def _show_originals(self, drag):
        """While a copy is dragged, stand-ins show the originals where they were."""
        if not drag["stand_ins"]:
            ids = together(self.scene, self.scene.selected_object_ids)
            for object_id in ids:
                twin = copy.copy(self.scene.objects[object_id])
                twin.id = str(uuid.uuid4())
                twin.skin_binding = twin.unresolved_skin = twin.cloth_settings = twin.collada_skin_controller = None
                drag["stand_ins"][twin.id] = twin
            twins = dict(zip(ids, drag["stand_ins"]))
            for twin in drag["stand_ins"].values():
                twin.parent_id = twins.get(twin.parent_id, twin.parent_id)
        self.scene.objects.update(drag["stand_ins"])

    @staticmethod
    def _accumulate_rotation_drag(drag, point: QPointF):
        if drag["tool"] != "rotate":
            return
        if drag["ring_line"] is not None:
            along = drag["ring_line"]
            drag["accumulated_angle"] = math.degrees((point.x() - drag["start"].x()) * along[0]
                                                     + (point.y() - drag["start"].y()) * along[1])
            return
        angle = math.atan2(point.y() - drag["center"][1], point.x() - drag["center"][0])
        delta = (angle - drag["last_pointer_angle"] + math.pi) % math.tau - math.pi
        drag["accumulated_angle"] += math.degrees(delta) * drag["ring_orientation"]
        drag["last_pointer_angle"] = angle

    def _cancel_transform_drag(self, canvas: ViewportCanvas | None = None):
        drag = self._move_drag
        self._move_drag = None
        self.snapping.clear()
        if drag is None:
            return
        self._restore_transform_drag(drag)
        self._refresh_transform_preview()

    def _refresh_transform_preview(self):
        self._scene_generation += 1
        self.type_in.refresh()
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
        frozen = frozen_object_ids(self.scene)
        hits = selection_targets(self.scene, [item for item in hits if item not in frozen])
        selected = list(self.scene.selected_object_ids) if additive else []
        if additive == "remove":
            selected = [object_id for object_id in selected if object_id not in hits]
            hits = []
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
                known, found = set(current), set(hits)
                combined = ([item for item in current if item not in found] if additive == "remove"
                            else [*current, *(item for item in hits if item not in known)])
            else:
                combined = [] if additive == "remove" else hits
            self.scene.set_component_selection(object_id, mode, combined)
        except (ValueError, KeyError) as exc:
            self.report_error(str(exc))
            return
        self.mark_dirty()
        self.refresh_scene()

    def frame_selected(self, every_view: bool = False, object_ids=None):
        """Fill the active view, or every view, with the selected parts or objects."""
        try:
            bounds = selection_bounds(self.scene, object_ids)
            if bounds is None:
                self.statusBar().showMessage(
                    "What you selected is hidden or empty" if self.scene.selected_object_ids
                    else "Select something to focus on first, or choose Whole Scene", 6000)
                return
            size = selection_size(self.scene, bounds, object_ids)
        except (ValueError, KeyError) as exc:
            self.report_error(str(exc))
            return
        self._focus_views(bounds, size * 2.4, every_view)

    def _focus_views(self, bounds, distance: float, every_view: bool):
        for state in self.layout.viewports:
            if every_view or state.viewport_id == self.layout.active_viewport_id:
                canvas = self._canvases.get(state.viewport_id)
                width, height = (canvas.width(), canvas.height()) if canvas is not None else (0, 0)
                focus_view(state, width, height, bounds, distance)
        self.mark_dirty()
        for canvas in self._canvases.values():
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

    def _sync_scene_explorer(self):
        """Match the object list to the scene.

        Entries are only recreated when objects were added, removed, or moved to
        another parent. A click on an entry leads here while Qt is still handling
        that click, and deleting the entry at that moment crashes the program.
        """
        role = Qt.ItemDataRole.UserRole
        hidden, frozen = hidden_object_ids(self.scene), frozen_object_ids(self.scene)
        structure = [(obj.id, obj.parent_id) for obj in self.scene.objects.values()]
        blocker = QSignalBlocker(self.explorer)
        if structure != self._explorer_structure:
            self.explorer.clear()
            self._explorer_items = {}
            for obj in self.scene.objects.values():
                item = QTreeWidgetItem([obj.name])
                item.setData(0, role, obj.id)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                self._explorer_items[obj.id] = item
            for obj in self.scene.objects.values():
                parent = self._explorer_items.get(obj.parent_id, self.explorer.invisibleRootItem())
                parent.addChild(self._explorer_items[obj.id])
            self.explorer.expandAll()
            self._explorer_structure = structure
        selected = set(self.scene.selected_object_ids)
        for obj in self.scene.objects.values():
            item = self._explorer_items[obj.id]
            label = obj.name if not obj.group else f"[{obj.name}]" + (" (open)" if obj.group == "open" else "")
            if obj.light is not None and not obj.light["on"]:
                label += "  (off)"
            if obj.main_prim:
                label += "  [Main]"
            if obj.id in self.scene.protected_components:
                label += "  [Protected]"
            if obj.id in frozen:
                label += "  [Frozen]"
            if item.text(0) != label:
                item.setText(0, label)
            state = Qt.CheckState.Unchecked if obj.id in hidden else Qt.CheckState.Checked
            if item.data(0, Qt.ItemDataRole.CheckStateRole) is None or item.checkState(0) != state:
                item.setCheckState(0, state)
            tip = ("" if obj.id not in hidden or obj.hidden else
                   f"Hidden with the layer {layer_of(self.scene, obj.id).name}" if layer_of(self.scene, obj.id).hidden
                   else "Hidden because an ancestor object is hidden")
            if item.toolTip(0) != tip:
                item.setToolTip(0, tip)
            if item.isSelected() != (obj.id in selected):
                item.setSelected(obj.id in selected)
        del blocker

    def refresh_scene(self):
        if self._suspend_refresh:
            return
        self._cancel_weight_occlusion_preparation("scene changed")
        if self._weight_stroke is not None:
            self._finish_weight_stroke(cancel=True)
        self._scene_generation += 1
        self._suspend_refresh = True
        self._sync_scene_explorer()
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
        self.isolate_action.setChecked(self.scene.isolated is not None)
        self.shape_panel.refresh()
        self.light_tools.refresh()
        self.smoothing_panel.refresh()
        self.pivot_tools.refresh()
        self.group_tools.refresh()
        self.attach_tools.refresh()
        self.drag_tools.refresh()
        self.measuring.refresh()
        self.picture_tools.refresh()
        self.layer_panel.refresh()
        self.poly_panel.refresh()
        self.line_tools.refresh()
        self.line_panel.refresh()
        self._refresh_tool_row()
        self.type_in.refresh()
        self._refresh_modifier_controls(active)
        self._sync_display_controls()
        self._refresh_uv_controls(active)
        self.lod_tools.refresh()
        self.main_prim_panel.refresh()
        self.check_tools.refresh()
        self._refresh_material_controls(active)
        self._refresh_selection_set_controls()
        self._refresh_rig_controls()
        self._refresh_animation_controls()
        for canvas in self._canvases.values():
            canvas.update()
        if hasattr(self, "uv_canvas"):
            self.uv_canvas.panel.refresh()
            self.uv_canvas.update()
        self._suspend_refresh = False
        self.update_status()
        if getattr(self, "live_mesh_auto", None) is not None and self.live_mesh_auto.isChecked():
            self._request_live_mesh_snapshot()

    def _refresh_uv_controls(self, active):
        if not hasattr(self, "uv_map_select"):
            return
        self.uv_tools.refresh()
        self.uvw_tools.refresh()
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
                self.uv_info.setText("Select a model first.")
            elif not active.mesh.uv_maps:
                self.uv_info.setText(
                    "No UV map yet. UVW Map, Auto Unwrap and Put Picture all make one."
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
        self.material_tiles.refresh()
        self.put_picture_button.setText("Put Picture on Selected Polygons…" if self.scene.selection_mode == "face"
                                        else "Put Picture on Object…")

    def _refresh_material_swatch(self):
        if not hasattr(self, "material_color_swatch"):
            return
        material = self.scene.materials.get(self.material_select.currentData())
        if material is not None:
            red, green, blue, alpha = material.diffuse_color
            self.material_color_swatch.setText(f"{material.name}")
            self.material_color_swatch.setStyleSheet(
                f"background: rgba({round(red * 255)}, {round(green * 255)}, "
                f"{round(blue * 255)}, {round(alpha * 255)}); "
                f"color: {'#101820' if 0.3 * red + 0.59 * green + 0.11 * blue > 0.55 else '#f5f8fa'}; border: 1px solid #52636c;"
            )
        else:
            self.material_color_swatch.setText("No material selected")
            self.material_color_swatch.setStyleSheet(
                f"background: {style_color('#17232c', self.light_mode)}; "
                f"color: {style_color('#b9c7ce', self.light_mode)};")

    def _material_picker_changed(self, *_args):
        self._refresh_material_swatch()
        self._refresh_diffuse_texture_status()
        self.material_tiles.refresh()

    def set_uv_editor_tool(self, mode: str):
        self.uv_canvas.set_tool(mode)
        if hasattr(self, "uv_tool_buttons") and mode in self.uv_tool_buttons:
            self.uv_tool_buttons[mode].setChecked(True)
        self.uv_transform_status.setText(help_for(mode))

    def _refresh_diffuse_texture_status(self, *_args):
        # The AO map stays in sight until another kind of map is chosen here or there.
        if hasattr(self, "material_map_role") and hasattr(self, "uv_map_role") and (
                _args or self.uv_map_role.currentData() not in ("ao", "checker")):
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
                lines.append(f"{map_role.title()}: {state}")
            asset_id = material.texture_maps.get(role) if material else None
            if asset_id and asset_id not in self._project_assets:
                lines.append(f"ERROR: selected {role} image is missing from the project assets.")
            active = self.active_object()
            if role == "diffuse" and asset_id and active and not active.mesh.uv_maps:
                lines.append("This model has no UV map yet, so the picture does not show. Click a button in UVW Map.")
            self.diffuse_texture_status.setText("\n".join(lines))
        if hasattr(self, "uv_canvas"):
            self.uv_canvas.update()

    def _sync_uv_map_role(self, index: int):
        if hasattr(self, "material_map_role") and hasattr(self, "uv_map_role"):
            role = self.uv_map_role.itemData(index)
            material_index = self.material_map_role.findData(role)
            if material_index >= 0 and material_index != self.material_map_role.currentIndex():
                self.material_map_role.setCurrentIndex(material_index)
        self._uv_editor_shown()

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
        frozen = [item for item in ids if item in frozen_object_ids(self.scene)]
        # Anything in a closed group stands for the whole group.
        self.scene.set_object_selection(selection_targets(self.scene, ids), selection_target(self.scene, active))
        self.mark_dirty()
        self.refresh_scene()
        if frozen:  # after the refresh, which writes its own line there
            self.statusBar().showMessage(f"{self.scene.objects[frozen[0]].name} is frozen and cannot be selected. "
                                         f"{how_to_unfreeze(self.scene, frozen[0]).removesuffix(' first')}.", 8000)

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
        own = layer_of(self.scene, object_id)
        if not hidden and own.hidden:
            self.statusBar().showMessage(f"It is in the layer {own.name}, which is hidden. "
                                         "Tick Show for that layer in the Layers list.", 8000)
        # Show the real state again when the change was refused or a parent keeps it hidden.
        self._sync_scene_explorer()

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

    def toggle_isolate(self):
        """Show only the selection, or bring back what was in sight before."""
        if self.scene.isolated is not None:
            self._run("end_isolate", {})
        elif self.scene.selected_object_ids:
            self.isolate_selected_objects()
            if self.scene.isolated is not None:
                self.frame_selected()
                self.statusBar().showMessage("Only the selection is in sight. Click Isolate again to bring the rest back", 8000)
        else:
            self.statusBar().showMessage("Select what you want to keep in sight, then click Isolate", 6000)
        self.isolate_action.setChecked(self.scene.isolated is not None)

    def focus_on_object(self, object_id: str):
        """Fill the active view with one object; it gets selected, so the view also turns around it."""
        if object_id not in self.scene.selected_object_ids:
            self.scene.set_object_selection([object_id], object_id)
            self.refresh_scene()
        self.frame_selected(object_ids=[object_id])

    def _set_selection_mode(self, index: int):
        self._whole_part = None
        mode = self.selection_mode.itemData(index)
        if self.scene.selection_mode != mode:
            active = self.active_object()
            if mode == "object":
                ids = self.scene.selected_object_ids
                active_id = self.scene.active_object_id
                self.scene.set_object_selection(ids, active_id)
            elif active is not None and not active.group and active.light is None and (active.spline is None or mode == "vertex"):
                self.scene.set_component_selection(active.id, mode, [])
            else:
                blocker = QSignalBlocker(self.selection_mode)
                self.selection_mode.setCurrentIndex(self.selection_mode.findData(self.scene.selection_mode))
                del blocker
                self.report_error("Select a mesh object before switching to component selection." if active is None
                                  else (_LINE_HAS_POINTS if is_flat(active) else _MADE_FROM_LINE)
                                  if active.spline is not None
                                  else "A light has no points, edges or polygons." if active.light is not None
                                  else "Open the group and select one object in it to change its points or polygons.")
                return
            self.mark_dirty()
            self.refresh_scene()

    def _soft_selection_panel(self) -> QWidget:
        panel = QWidget()
        form = QFormLayout(panel)
        form.setContentsMargins(0, 0, 0, 0)
        self.soft_enabled = QCheckBox("Use Soft Selection")
        self.soft_enabled.setToolTip("Points near the selection follow it, less and less with distance.\n"
                                     "Red moves fully, blue barely moves.")
        self.soft_falloff = self._number(0.25, 0.0001, 100_000.0)
        self.soft_falloff.setPrefix("m ")
        self.soft_falloff.setSingleStep(0.05)
        self.soft_falloff.setToolTip("How far the effect reaches from the selection, in meters")
        self.soft_pinch = self._number(0.0, -10.0, 10.0)
        self.soft_pinch.setSingleStep(0.1)
        self.soft_pinch.setToolTip("Sharpens the top into a point")
        self.soft_bubble = self._number(0.0, -10.0, 10.0)
        self.soft_bubble.setSingleStep(0.1)
        self.soft_bubble.setToolTip("Swells the sides outward")
        self.soft_use_edges = QCheckBox("Edge Distance")
        self.soft_use_edges.setToolTip("Only reach points this many edges away, so a hand never pulls the hip")
        self.soft_edge_distance = QSpinBox()
        self.soft_edge_distance.setRange(1, 10_000)
        self.soft_edge_distance.setValue(5)
        self.soft_backfacing = QCheckBox("Affect Backfacing")
        self.soft_backfacing.setChecked(True)
        self.soft_backfacing.setToolTip("Off: points facing away from the selection stay where they are")
        form.addRow(self.soft_enabled)
        form.addRow("Falloff", self.soft_falloff)
        form.addRow("Pinch", self.soft_pinch)
        form.addRow("Bubble", self.soft_bubble)
        form.addRow(self.soft_use_edges, self.soft_edge_distance)
        form.addRow(self.soft_backfacing)
        for box in (self.soft_enabled, self.soft_use_edges, self.soft_backfacing):
            box.toggled.connect(self._soft_selection_changed)
        for field in (self.soft_falloff, self.soft_pinch, self.soft_bubble, self.soft_edge_distance):
            field.valueChanged.connect(self._soft_selection_changed)
        self._soft_selection_changed()
        return panel

    def set_edit_level(self, level: str):
        """Object, or one of 3ds Max's five parts of a mesh."""
        if level == "object":
            self._leave_view_tools()  # a click selects again
            self._whole_part = None
            self.selection_mode.setCurrentIndex(0)
            return
        self.set_component_edit_mode({"border": "edge", "element": "face"}.get(level, level))
        if level in {"border", "element"} and self.scene.active_object_id is not None:
            self._whole_part = level
            self.statusBar().showMessage(
                "Border: click an open edge to select its whole border." if level == "border" else
                "Element: click a polygon to select everything connected to it.", 5000)
        self.modify_boxes.refresh()

    def whole_part(self, object_id: str, hit):
        """Return every edge of a clicked border, or every polygon of a clicked element."""
        faces = self.scene.objects[object_id].mesh.faces
        if self._whole_part == "border":
            uses: dict[tuple[int, int], int] = {}
            for face in faces:
                for first, second in zip(face, (*face[1:], face[0])):
                    edge = (min(first, second), max(first, second))
                    uses[edge] = uses.get(edge, 0) + 1
            links: dict[int, list] = {}
            for edge, count in uses.items():
                if count == 1:
                    for vertex in edge:
                        links.setdefault(vertex, []).append(edge)
            if uses.get(hit) != 1:
                self.statusBar().showMessage("That edge is not on an open border.", 4000)
                return []
            found, waiting = {hit}, [hit]
            while waiting:
                for vertex in waiting.pop():
                    for edge in links[vertex]:
                        if edge not in found:
                            found.add(edge)
                            waiting.append(edge)
            return sorted(found)
        owners: dict[int, list[int]] = {}
        for index, face in enumerate(faces):
            for vertex in face:
                owners.setdefault(vertex, []).append(index)
        found, waiting = {hit}, [hit]
        while waiting:
            for vertex in faces[waiting.pop()]:
                for index in owners.pop(vertex, ()):
                    if index not in found:
                        found.add(index)
                        waiting.append(index)
        return sorted(found)

    def _build_view_keys(self):
        """The keys 3ds Max users expect. Typing in a field still types."""
        def view(kind):
            return lambda: self.set_view_type(self.layout.active_viewport_id, kind)

        def shade():
            value = "solid" if self.shading.currentData() == "wireframe" else "wireframe"
            self.shading.setCurrentIndex(self.shading.findData(value))

        keys = {
            "Q": lambda: self._set_transform_tool("select"), "W": lambda: self._set_transform_tool("move"),
            "E": lambda: self._set_transform_tool("rotate"), "R": lambda: self._set_transform_tool("scale"),
            "T": view("top"), "B": view("bottom"), "F": view("front"), "L": view("left"), "P": view("perspective"),
            "Z": self.frame_selected_or_all, "Alt+Q": self.toggle_isolate, "Alt+W": self.maximize_active, "F3": shade,
            "F4": lambda: self.edged_faces_action.toggle(), "G": lambda: self.grid_display_action.toggle(),
            "S": lambda: self.snap_toggle.toggle(), "A": lambda: self.angle_snap.toggle(),
            "Ctrl+Shift+P": lambda: self.percent_snap.toggle(), "Ctrl+Y": self._redo_action().trigger,
            ";": self.poly_tools.repeat, "Alt+X": lambda: self.xray_action.toggle(),
            "Ctrl+A": self.select_tools.select_all, "Ctrl+D": self.select_tools.select_none,
            "Ctrl+I": self.invert_selection, "Ctrl+X": self.select_tools.cut, "Ctrl+C": self.select_tools.copy,
            "Ctrl+V": self.select_tools.paste,
        }
        for key, level in zip("123456", ("vertex", "edge", "border", "face", "element", "object")):
            keys[key] = lambda chosen=level: self.set_edit_level(chosen)
        self._view_keys = {}
        for key, action in keys.items():
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(action)
            self._view_keys[key] = shortcut

    def frame_selected_or_all(self):
        if selection_bounds(self.scene) is not None:
            self.frame_selected()
        else:
            self.frame_all(every_view=False)

    def _set_gray_frozen(self, on: bool):
        self.gray_frozen = on
        for canvas in self._canvases.values():
            canvas.update()

    def _toggle_edged_faces(self, shown: bool):
        self._edged_faces = shown
        for canvas in self._canvases.values():
            canvas.update()

    def set_component_edit_mode(self, mode: str, object_id: str | None = None):
        self._leave_view_tools()  # a click selects again
        self._whole_part = None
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
        if self.active_object().group:
            self.report_error("Open the group and select one object in it to change its points or polygons.")
            return
        if self.active_object().light is not None:
            self.report_error("A light has no points, edges or polygons.")
            return
        if self.active_object().spline is not None and mode != "vertex":
            self.report_error(_LINE_HAS_POINTS if is_flat(self.active_object()) else _MADE_FROM_LINE)
            return
        self.show_command_tab()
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
        self._delete_objects([object_id])

    def _delete_objects(self, object_ids: list[str]):
        """Without a question, as in 3ds Max: one Undo brings everything back."""
        name = self.scene.objects[object_ids[0]].name
        self._leave_view_tools()
        result = self._run("delete_objects", {"object_ids": object_ids})
        if result is not None:
            count = result.details["deleted_count"]
            self.statusBar().showMessage(
                f"Deleted {name if count == 1 else f'{count} objects'}. Undo (Ctrl+Z) brings {'it' if count == 1 else 'them'} back.",
                8000)

    def delete_selection(self):
        """The Delete key: the selected objects, or the selected points or polygons."""
        if self.scene.selection_mode in ("vertex", "face"):
            chosen = self.scene.selected_vertex_indices if self.scene.selection_mode == "vertex" else self.scene.selected_face_indices
            if self.line_tools.editing():
                self.line_tools.delete_points()
            elif chosen:
                self.poly_panel._delete()
            else:
                self.statusBar().showMessage("Select what to delete first.", 5000)
        elif self.scene.selection_mode == "edge":  # as in 3ds Max, the polygons at these edges go
            obj, edges = self.active_object(), {tuple(sorted(edge)) for edge in self.scene.selected_edges}
            faces = [index for index, face in enumerate(obj.mesh.faces)
                     if any(tuple(sorted(pair)) in edges for pair in zip(face, (*face[1:], face[0])))] if obj else []
            if faces and self._run("delete_mesh_faces", {"object_id": obj.id, "face_indices": faces}) is not None:
                self.statusBar().showMessage(
                    f"Deleted {len(faces)} polygon{'s' if len(faces) != 1 else ''}. Remove takes edges away without a hole.", 8000)
            elif not faces:
                self.statusBar().showMessage("Select what to delete first.", 5000)
        else:
            ids = [item for item in self.scene.selected_object_ids if item in self.scene.objects]
            if ids:
                self._delete_objects(ids)
            else:
                self.statusBar().showMessage("Select the objects to delete first.", 5000)

    def delete_all_objects(self):
        """Everything except what is frozen or protected. This asks once, because it also takes hidden objects."""
        kept = frozen_object_ids(self.scene) | set(self.scene.protected_components)
        ids = [item for item in self.scene.objects if not kept & set(together(self.scene, [item]))]
        if not ids:
            self.statusBar().showMessage("There is nothing to delete.", 5000)
            return
        hidden = len(set(ids) & hidden_object_ids(self.scene))
        extra = f" {hidden} of them {'is' if hidden == 1 else 'are'} hidden." if hidden else ""
        extra += " Frozen and protected objects stay." if len(ids) < len(self.scene.objects) else ""
        if QMessageBox.question(self, "Delete All", f"Delete all {len(ids)} objects?{extra} Undo brings them back.") == (
                QMessageBox.StandardButton.Yes):
            self._delete_objects(ids)

    def object_context_menu(self, object_id: str) -> QMenu:
        """Create bounded native edit actions for one scene object."""
        menu = QMenu(self)
        obj = self.scene.objects.get(object_id)
        if obj is None:
            return menu
        if self.layer_panel.is_frozen(object_id):
            return self.layer_panel.frozen_menu(menu, object_id)
        if obj.group or len(self.scene.selected_object_ids) > 1 or self.group_tools.usable() - {"group"}:
            self.group_tools.fill_menu(menu, only_usable=True)
            if len(self.scene.selected_object_ids) > 1 and not obj.group:
                menu.addAction("Attach Selected", self.attach_tools.attach_selected)
            menu.addSeparator()
        if obj.group:
            return self._general_object_actions(menu, object_id)
        if obj.light is not None:
            menu.addAction("Turn Off" if obj.light["on"] else "Turn On", lambda: self._run(
                "set_light", {"object_id": object_id, "settings": {"on": not obj.light["on"]}}))
            menu.addSeparator()
            return self._general_object_actions(menu, object_id)
        if obj.spline is not None:
            menu.addAction("Edit Points", lambda: self.set_component_edit_mode("vertex", object_id))
            menu.addAction("Open Line" if obj.spline["closed"] else "Close Line", lambda: self._run(
                "set_spline_closed", {"object_id": object_id, "closed": not obj.spline["closed"]}))
            menu.addAction("Extrude", lambda: self._line_tool(object_id, "raise"))
            menu.addAction("Lathe", lambda: self._line_tool(object_id, "lathe"))
            menu.addAction("Sweep", lambda: self._line_tool(object_id, "sweep"))
            menu.addAction("Loft", lambda: self._line_tool(object_id, "loft"))
            if surface_maker(obj, "wall") is None:
                menu.addAction("Wall", lambda: self._run("wall_spline", {"object_id": object_id}))
            if surface_maker(obj, "railing") is None:
                menu.addAction("Railing", lambda: self._run("railing_spline", {"object_id": object_id}))
            if obj.spline["closed"] and surface_maker(obj, "roof") is None:
                menu.addAction("Roof", lambda: self._run("roof_spline", {"object_id": object_id}))
            if "parts" in obj.spline:
                menu.addAction("Separate Lines", lambda: self._run("separate_pieces", {"object_id": object_id}))
            if is_flat(obj):
                if obj.spline["closed"]:
                    self._convert_actions(menu, object_id)
            else:
                self._edit_poly_action(menu, object_id)
                self._convert_actions(menu, object_id)
                self._deform_menu(menu, object_id)
            menu.addSeparator()
            return self._general_object_actions(menu, object_id)
        self._convert_actions(menu, object_id)
        menu.addAction("Edit Vertices", lambda: self.set_component_edit_mode("vertex", object_id))
        menu.addAction("Edit Edges", lambda: self.set_component_edit_mode("edge", object_id))
        menu.addAction("Edit Polygons / Faces", lambda: self.set_component_edit_mode("face", object_id))
        menu.addAction("UV Mapping…", lambda: self._open_uv_editor_for_object(object_id))
        self._deform_menu(menu, object_id)
        self._edit_poly_action(menu, object_id)
        menu.addSeparator()
        return self._general_object_actions(menu, object_id)

    def _convert_actions(self, menu: QMenu, object_id: str):
        for label, level, first in (("Convert to Editable Poly", "face", "polygons"),
                                    ("Convert to Editable Mesh", "vertex", "points")):
            made = menu.addAction(label, lambda chosen=level: self.convert_to_editable(object_id, chosen))
            made.setToolTip("Make the size settings, line and modifiers of this object permanent, "
                            f"and start editing its {first}")

    def convert_to_editable(self, object_id: str, level: str = "face"):
        """Make an object an ordinary model, as 3ds Max does, and open it at its polygons or points."""
        obj = self.scene.objects.get(object_id)
        if obj is None:
            return
        self._leave_view_tools()
        if ((obj.spline is not None or obj.shape is not None or obj.modifiers or obj.below)
                and self._run("convert_to_editable_poly", {"object_id": object_id}) is None):
            return
        self.set_component_edit_mode(level, object_id)

    def _edit_poly_action(self, menu: QMenu, object_id: str):
        made = menu.addAction("Add Edit Poly", lambda: self.add_edit_poly(object_id))
        made.setToolTip("Edit points and polygons without losing the size, line or modifiers the object is made from")

    def _deform_menu(self, menu: QMenu, object_id: str):
        """Bend, Twist, Taper and Stretch, with their handles."""
        deform = menu.addMenu("Deform")
        for kind, label in DEFORM_NAMES.items():
            deform.addAction(label, lambda chosen=kind: self._line_tool(object_id, chosen))
        deform.addSeparator()
        for size, label in CAGES.items():
            deform.addAction(label, lambda chosen=size: self._ffd(object_id, chosen))
        menu.addAction("Symmetry", lambda: self._line_tool(object_id, "symmetry"))
        menu.addAction("Slice", lambda: self._line_tool(object_id, "slice")).setToolTip(SLICE_TIP)
        menu.addAction("Optimize", lambda: self.optimize_object(object_id)).setToolTip(OPTIMIZE_TIP)

    def optimize_object(self, object_id: str):
        """Put Optimize on an object, or show the one it has, with its slider."""
        if self.scene.selection_mode != "object" or self.scene.active_object_id != object_id:
            self.scene.set_object_selection([object_id], object_id)
            self.refresh_scene()
        self.show_command_tab()
        self.command_tabs.setCurrentIndex(next(
            index for index in range(self.command_tabs.count()) if self.command_tabs.tabText(index) == "Modify"))
        found = next((item for item in reversed(self.scene.objects[object_id].modifiers) if item["type"] == "optimize"), None)
        if found is not None:
            self.modifier_stack.setCurrentIndex(self.modifier_stack.findData(found["id"]))
        else:
            self.modifier_type.setCurrentIndex(self.modifier_type.findData("optimize"))
            self.add_modifier()
            self.modifier_type.setCurrentIndex(0)

    def _ffd(self, object_id: str, size: int):
        if self.scene.selection_mode != "object" or self.scene.active_object_id != object_id:
            self.scene.set_object_selection([object_id], object_id)
            self.refresh_scene()
        self.drag_tools.start_ffd(size)

    def _line_tool(self, object_id: str, tool: str):
        if self.scene.selection_mode != "object" or self.scene.active_object_id != object_id:
            self.scene.set_object_selection([object_id], object_id)
            self.refresh_scene()
        if self.drag_tools.tool != tool:
            self.drag_tools.toggle(tool)

    def _array(self, object_id: str, kind: str):
        if object_id not in self.scene.selected_object_ids:
            self.scene.set_object_selection([object_id], object_id)
            self.refresh_scene()
        self.drag_tools.start_array(kind)

    def _general_object_actions(self, menu: QMenu, object_id: str) -> QMenu:
        """What every object offers, a group included."""
        menu.addAction("Focus on This Object", lambda: self.focus_on_object(object_id))
        menu.addAction("Mirror", lambda: self._line_tool(object_id, "mirror"))
        array = menu.addMenu("Array")
        array.setToolTipsVisible(True)
        for kind, label in ARRAYS.items():
            array.addAction(label, lambda chosen=kind: self._array(object_id, chosen)).setToolTip(ARRAY_TIPS[kind])
        menu.addAction("Save as Selection Set…", lambda: self.create_selection_set_for_object(object_id))
        menu.addSeparator()
        self.select_tools.fill_object_menu(menu, object_id)
        menu.addAction("Check Model", self.check_tools.open).setToolTip(CHECK_TIP)
        obj = self.scene.objects[object_id]
        if surfaces_of(self.scene, [object_id]) == [object_id]:
            menu.addAction("Clear Main Prim" if obj.main_prim else "Make Main Prim",
                           lambda: self.main_prim_panel.set(not obj.main_prim, object_id)).setToolTip(MAIN_TIP)
        menu.addSeparator()
        menu.addAction("Hide Object", lambda: self._run("set_objects_hidden", {
            "object_ids": [object_id], "hidden": True,
        }))
        menu.addAction("Isolate This Object", lambda: self._run("isolate_objects", {
            "object_ids": [object_id],
        }))
        if self.scene.isolated is not None:
            menu.addAction("End Isolate", self.toggle_isolate)
        menu.addAction("Unhide All Objects", lambda: self._run("unhide_all", {}))
        self.layer_panel.fill_menu(menu)
        menu.addSeparator()
        menu.addAction("Rename…", lambda: self._rename_object_by_id(object_id))
        menu.addAction("Duplicate", lambda: self._duplicate_object_by_id(object_id))
        delete = menu.addAction("Delete Object", lambda: self.delete_object_by_id(object_id))
        delete.setEnabled(object_id not in self.scene.protected_components)
        count = len(self.scene.selected_object_ids)
        if count > 1:
            menu.addAction(f"Delete Selection ({count} objects)", self.delete_selected_objects)
        menu.addAction("Delete All Objects…", self.delete_all_objects)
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
        if not self.layer_panel.is_frozen(object_id):
            object_id = selection_target(self.scene, object_id)
        if object_id not in self.scene.selected_object_ids and not self.layer_panel.is_frozen(object_id):
            self.scene.set_active(object_id)
            self.mark_dirty()
            self.refresh_scene()
        self.object_context_menu(object_id).exec(self.explorer.mapToGlobal(position))

    def show_viewport_context_menu(self, canvas: ViewportCanvas, position):
        if self.line_tools.editing():
            self.line_tools.fill_menu(QMenu(self)).exec(canvas.mapToGlobal(position))
            return
        if self.scene.selection_mode != "object" and self.scene.component_object_id in self.scene.objects:
            self.part_tools.fill_menu(QMenu(self)).exec(canvas.mapToGlobal(position))
            return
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
                menu = self.layer_panel.bring_back_menu(self.select_tools.fill_empty_menu(QMenu(self)))
                if menu.actions():  # frozen objects cannot be clicked, so this is also their way back
                    menu.exec(canvas.mapToGlobal(position))
                return
            object_id = active_id
        object_id = selection_target(self.scene, object_id)
        if object_id not in self.scene.selected_object_ids or self.scene.selection_mode != "object":
            self.scene.set_active(object_id)
            self.mark_dirty()
            self.refresh_scene()
        self.object_context_menu(object_id).exec(canvas.mapToGlobal(position))

    def copy_uv_map(self):
        """New Map: a copy of the UV map to go on with."""
        obj = self.active_object()
        name = obj.mesh.active_uv_map if obj is not None else None
        if name is None:
            self.report_error("This model has no UV map yet. Click a button in UVW Map, or Auto Unwrap.")
            return
        number = next(number for number in itertools.count(2) if f"{MAP_NAME} {number}" not in obj.mesh.uv_maps)
        self._run("set_uv_layout", {"object_id": obj.id, "map_name": f"{MAP_NAME} {number}",
                                    "uv_faces": obj.mesh.uv_maps[name]})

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
        self._uv_editor_shown()

    def open_uv_editor(self):
        self.uv_window.open()
        self._uv_editor_shown()

    def _uv_editor_shown(self):
        if self.uv_window.isHidden():
            self.uv_canvas.cancel()
        self.uv_canvas.panel.refresh()
        self.uv_canvas.update()
        for canvas in self._canvases.values():  # the checker comes and goes with the window
            canvas.update()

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

    def _store_asset(self, asset_id: str, payload: bytes, media_type: str):
        """Keep an image with the project, as long as there is room."""
        if asset_id in self._project_assets:
            return
        if sum(map(len, self._project_assets.values())) + len(payload) > _MAX_EDITABLE_PROJECT_ASSET_BYTES:
            raise ValueError("The project already holds 512 MB of pictures and textures.")
        self._project_assets[asset_id] = payload
        self._project_media_types[asset_id] = media_type

    def _remove_unreferenced_asset(self, asset_id: str):
        if asset_id not in self.scene.asset_ids():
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

    @staticmethod
    def _read_picture(filename) -> tuple[str, bytes, str]:
        """(asset ID, bytes, media type) of a picture file, after checking it."""
        path = Path(filename)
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
        return f"sha256:{hashlib.sha256(payload).hexdigest()}", payload, media_type

    def put_picture(self):
        """One click: a material with the picture, on the selected polygons or the object, laid out so all of it shows."""
        obj = self.active_object()
        if obj is None:
            self.report_error("Select an object first.")
            return
        wrong = refusal(obj)
        if wrong:
            self.report_error(f"{wrong}.")
            return
        if not self._ensure_editable():
            return
        chosen = uv_page.selected_polygons(self.scene, obj)
        if self.scene.selection_mode == "face" and not chosen:
            self.statusBar().showMessage(
                "Click the polygons for the picture. Hold Ctrl to add more. Then click Put Picture again.", 15000)
            return
        filename, _kind = QFileDialog.getOpenFileName(
            self, "Choose a Picture", work_folders.start(self.settings, work_folders.PICTURES),
            "Pictures (*.png *.jpg *.jpeg *.bmp *.tga *.jp2 *.j2k *.j2c)")
        if not filename:
            return
        work_folders.used(self.settings, work_folders.PICTURES, filename)
        asset_id = None
        try:
            asset_id, payload, media_type = self._read_picture(filename)
            requests = []
            material_id = next((item.id for item in self.scene.materials.values()  # the same picture needs no second one
                                if item.texture_maps == {"diffuse": asset_id}
                                and item.diffuse_color == (1.0, 1.0, 1.0, 1.0)), None)
            if material_id is None:
                material_id = str(uuid.uuid4())
                requests += [
                    OperationRequest("create_material", {"name": Path(filename).stem[:480] or "Picture", "material_id": material_id,
                                                         "diffuse_color": (1.0, 1.0, 1.0, 1.0)}),
                    OperationRequest("set_material_map", {"material_id": material_id, "role": "diffuse", "asset_id": asset_id})]
            every = list(range(len(obj.mesh.faces)))
            if not chosen:
                requests.append(OperationRequest("assign_material", {"object_id": obj.id, "material_id": material_id}))
            if chosen or any(obj.mesh.face_material_ids):
                requests.append(OperationRequest("assign_face_material", {
                    "object_id": obj.id, "face_indices": chosen or every, "material_id": material_id if chosen else None}))
            if chosen or not obj.mesh.uv_maps:  # a whole model keeps the UV map it has
                requests.append(OperationRequest("set_uv_layout", {
                    "object_id": obj.id, "map_name": obj.mesh.active_uv_map or MAP_NAME,
                    "uv_faces": with_picture(obj.mesh, chosen or every)}))
            self._store_asset(asset_id, payload, media_type)
            self.engine.execute_batch(requests)
        except (OSError, ValueError, KeyError, IndexError) as exc:
            if asset_id is not None:
                self._remove_unreferenced_asset(asset_id)
            self.report_error(f"The picture could not be used: {exc}")
            return
        self.mark_dirty()
        self.refresh_scene()
        self.material_select.setCurrentIndex(self.material_select.findData(material_id))
        obj = self.scene.objects[obj.id]
        count = len({item or obj.material_id for item in obj.mesh.face_material_ids})
        text = f"The picture is on {len(chosen):,} polygon{'' if len(chosen) == 1 else 's'}." if chosen else (
            f"The picture is on {obj.name}. UVW Map changes how it lies.")
        if count > MOST_MATERIALS:
            text += f" This object now has {count} materials, and Second Life and OpenSim allow {MOST_MATERIALS}."
        self.statusBar().showMessage(text, 10000)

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
            work_folders.start(self.settings, work_folders.PICTURES),
            "Supported images (*.png *.jpg *.jpeg *.bmp *.tga *.jp2 *.j2k *.j2c)",
        )
        if not filename:
            return
        work_folders.used(self.settings, work_folders.PICTURES, filename)
        try:
            asset_id, payload, media_type = self._read_picture(filename)
            self._store_asset(asset_id, payload, media_type)
            result = self._run("set_material_map", {
                "material_id": material_id,
                "role": role,
                "asset_id": asset_id,
            })
            if result is None:
                self._remove_unreferenced_asset(asset_id)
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
        if self.poly_tools.preserve_uvs and operation_id in PRESERVING:
            parameters = {**parameters, "preserve_uvs": True}
        try:
            result = self.engine.execute(operation_id, parameters)
            self.poly_tools.remember(operation_id, parameters)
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
        name, use_generated_name = self._new_shape_name(primitive)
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
        if primitive in operations:
            operation, parameters = operations[primitive]
        else:
            sizes = ({"radius": min(x, y) / 2, "inner_radius": min(x, y) * 0.4, "height": z} if primitive == "tube" else
                     {"width": x, "depth": y, "height": z})
            if primitive == "geosphere":
                sizes = {"radius": max(x, y, z) / 2}
            if primitive == "rounded_box":
                sizes["rounding"] = 0.1 * min(x, y, z)
            operation, parameters = "create_shape", {"kind": primitive, "name": name, "settings": sizes}
        was_empty = not self.scene.objects
        result = self._run(operation, parameters)
        if result and result.created_object_ids:
            if was_empty:
                self.frame_all()
            if use_generated_name:
                self._advance_shape_name(primitive)

    def _new_shape_name(self, kind: str) -> tuple[str, bool]:
        """Return the name for a new shape and whether Nexus made it up."""
        entered = self.create_name.text().strip() or "Object"
        # A name Nexus made up in an earlier session is not one the user chose.
        made_up = re.fullmatch(rf"({'|'.join(map(shape_name, (*SHAPES, 'line', 'wall', 'railing', 'roof')))})_\d{{3,}}", entered, re.IGNORECASE)
        if entered not in ("Object", self._last_generated_create_name) and not made_up:
            return entered, False
        taken = {obj.name for obj in self.scene.objects.values()}
        name, number = shape_name(kind), 1
        while name in taken:
            number += 1
            name = f"{shape_name(kind)}_{number:03}"
        return name, True

    def _advance_shape_name(self, kind: str):
        self._last_generated_create_name = f"{shape_name(kind)}_{len(self.scene.objects) + 1:03}"
        self.create_name.setText(self._last_generated_create_name)

    def apply_shape_setting(self, key: str, value):
        obj = self.active_object()
        if obj is None:
            return
        result = self._run("set_shape", {"object_id": obj.id, "settings": {key: value}})
        if result is None:
            self.shape_panel.refresh()  # show the size it still has
        elif result.details["uv_map_cleared"]:
            self.statusBar().showMessage(
                "New segments: the UV map no longer fits and was removed. Undo brings it back.", 8000)

    def _leave_view_tools(self, keep_pivot: bool = False):
        """End drawing, resizing, copying and pivot placing before another tool starts."""
        if not keep_pivot:
            self.pivot_tools.set_on(False)
        self.attach_tools.set_on(False)
        self.drag_tools.line.finish()
        self.drag_tools.set_tool(None)
        self.measuring.set_on(False)
        self.picture_tools.set_on(False)
        self.uvw_tools.set_on(False)
        self.line_tools.set_adding(False)
        self.shape_drawing.stop()
        self.shape_sizer.cancel()
        self.shape_sizer.on = False
        self._copy_next = False
        self.snapping.clear()
        self._stop_rotate_view()
        self._refresh_tool_row()

    def _refresh_tool_row(self):
        self.axis_tools.refresh()
        if hasattr(self, "tool_row"):  # built last
            self.tool_row.refresh()
            self.line_panel.refresh()  # it has some of the same buttons

    def toggle_copy_next(self):
        """The Copy button: the next drag with a handle makes copies."""
        wanted = not self._copy_next
        self._leave_view_tools()
        parts = self.scene.selection_mode != "object"  # these show the Move handles with Select as well
        if wanted and not parts and self.transform_tool.currentData() == "select":
            self._set_transform_tool("move")
        self._copy_next = wanted
        self._refresh_tool_row()
        self.statusBar().showMessage(f"Copy: drag an arrow, ring or box to place the {'' if parts else 'first '}copy" if wanted else "", 6000)

    def _ask_copies(self, name: str) -> tuple[int, str] | None:
        """Ask how many copies to make, as 3ds Max does after a Shift drag."""
        dialog = QDialog(self)
        dialog.setWindowTitle("Copy")
        form = QFormLayout(dialog)
        count = QSpinBox()
        count.setRange(1, 200)
        count.setToolTip("Each copy continues with the same step")
        form.addRow("Number of copies", count)
        title = QLineEdit(name)
        title.setMaxLength(500)
        form.addRow("Name", title)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        count.setFocus()
        count.selectAll()
        return (count.value(), title.text().strip()) if dialog.exec() == QDialog.DialogCode.Accepted else None

    def _copy_selected(self, change: str, value):
        chosen = [item for item in self.scene.selected_object_ids if item in self.scene.objects]
        if not chosen:
            return
        first = self.scene.objects[chosen[0]].name
        answer = self._ask_copies(first if len(chosen) == 1 else f"{len(chosen)} objects")
        if answer is None:
            return
        parameters = {"object_ids": chosen, "count": answer[0], "change": change, "value": value}
        if len(chosen) == 1 and answer[1] and answer[1] != first:
            parameters["name"] = answer[1]
        self._run("copy_objects", parameters)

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
                "face_smoothing": mesh.face_smoothing,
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

    def _name_typed(self):
        if self.object_name.isModified():  # not when the field was only left
            self.object_name.setModified(False)
            obj, name = self.active_object(), self.object_name.text().strip()
            if obj is not None and name and name != obj.name:
                self.rename_active()
            else:
                self.object_name.setText(obj.name if obj is not None else "")

    def _modifier_picked(self, _index: int):
        """As in 3ds Max: choosing a modifier in the list adds it."""
        if self.modifier_type.currentData() is not None:
            self.add_modifier()
            self.modifier_type.setCurrentIndex(0)

    def rename_active(self):
        obj = self.active_object()
        if obj:
            self._run("rename_object", {"object_id": obj.id, "name": self.object_name.text().strip()})

    def duplicate_active(self):
        obj = self.active_object()
        if obj:
            self._run("duplicate_object", {"object_id": obj.id, "name": obj.name + " Copy",
                                            "offset": (1.0, 0.0, 0.0)})

    def delete_selected_objects(self):
        """The Delete button below Object Actions: whole objects, also while their parts are edited."""
        ids = [item for item in self.scene.selected_object_ids if item in self.scene.objects]
        obj = self.active_object()
        if ids or obj:
            self._delete_objects(ids or [obj.id])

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
        selection = self._selected_faces(require_disconnected=False)
        if selection is not None:
            obj, indices = selection
            self._run("bevel_faces", {
                "object_id": obj.id, "face_indices": indices, "height": 0.0,
                "outline": -self.inset_amount.value() * self._unit_to_meters(self.display_unit)})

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
        if obj.spline is not None and not is_flat(obj):  # the line makes the surface, so Shell goes on top of it
            self._run("set_object_modifiers", {"object_id": obj.id, "modifiers": [*obj.modifiers, {
                "id": str(uuid.uuid4()), "name": "Shell", "type": "shell", "enabled": True,
                "parameters": {"thickness": thickness}}]})
            return
        if obj.spline is not None:
            self.report_error("This is still a flat line. Click Extrude to make it solid, or right-click it and choose "
                              "Convert to Editable Poly, and then add the Shell.")
            return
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
            "depth": self.bevel_depth.value() / 100.0,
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

    def unify_normals(self):
        obj = self.active_object()
        if obj is None:
            self.report_error("Select an object first.")
            return
        result = self._run("unify_normals", {"object_id": obj.id})
        if result is not None:
            turned = result.details["flipped_faces"]
            self.statusBar().showMessage(
                f"Turned {turned:,} polygon{'s' if turned != 1 else ''} the right way" if turned
                else "All polygons already face the right way", 5000)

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
        if obj.spline is not None:
            self.line_tools.delete_points()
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
                results = self.engine.execute_batch(requests)
                self.mark_dirty()
                self.refresh_scene()
                if not all(result.details["shape_kept"] for result in results):
                    self.statusBar().showMessage(
                        "Unlinked. A skewed object was straightened to the closest shape.", 6000)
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
        if hasattr(self, "xray_action"):
            blocker = QSignalBlocker(self.xray_action)
            self.xray_action.setChecked(state.xray)
            del blocker
        if hasattr(self, "overlay_display_action"):
            blocker = QSignalBlocker(self.overlay_display_action)
            self.overlay_display_action.setChecked(state.overlays_visible)
            del blocker
        command_column.sync_display_boxes(self)

    def _set_grid_visible(self, visible: bool):
        state = self._active_view()
        if state.grid_visible == bool(visible):
            return
        state.grid_visible = bool(visible)
        self.mark_dirty()
        self.refresh_viewports()

    def set_grid_square(self, meters: float):
        """The same size in every view, so they can be compared."""
        views = self.layout.viewports
        if all(state.grid_square == meters for state in views):
            return
        for state in views:
            state.grid_square = meters
        self.mark_dirty()
        self.refresh_viewports()

    def _set_xray(self, on: bool):
        state = self._active_view()
        if state.xray == bool(on):
            return
        state.xray = bool(on)
        self.mark_dirty()
        self.refresh_viewports()
        self.statusBar().showMessage("X-Ray: clicks also reach points and edges at the back." if on else
                                     "X-Ray is off: clicks only take what you can see.", 5000)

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

    def frame_all(self, every_view: bool = True):
        """Fill every view, or only the active one, with the whole scene."""
        bounds = everything_bounds(self.scene)
        if bounds is None:
            return
        extent = max(bounds[1][axis] - bounds[0][axis] for axis in range(3))
        self._focus_views(bounds, extent * 2.8 if extent > 0.0 else 6.0, every_view)

    def import_model(self):
        if getattr(self, "_read_only_assets", False):
            self.report_error("This project is read-only because its embedded media exceeds the current 512 MiB edit limit.")
            return
        if not self._ensure_editable():
            return
        if getattr(self, "_import_worker", None) is not None:
            self.statusBar().showMessage("An import is already in progress.", 4000)
            return
        path, _ = QFileDialog.getOpenFileName(self, "Import Model", work_folders.start(self.settings, work_folders.IMPORT),
            "Supported Models (*.fbx *.blend *.dae *.gltf *.glb *.ma *.obj *.stl *.3ds)")
        if not path:
            return
        work_folders.used(self.settings, work_folders.IMPORT, path)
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
        worker.supports_cooperative_cancel = Path(path).suffix.casefold() in {".dae", ".fbx", ".obj", ".stl"}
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

    def export_model(self, extension: str, versions: bool | None = None):
        """``versions`` adds the LOD and physics files; ``None`` does so for objects that have those settings."""
        if extension not in {"dae", "fbx", "obj", "stl"}:
            self.report_error(f"Export for .{extension} is not available.")
            return
        if (getattr(self, "_export_worker", None) is not None
                or getattr(self, "_weight_preview_worker", None) is not None):
            self.statusBar().showMessage("An export is already in progress.", 4000)
            return
        selected = tuple(surfaces_of(self.scene, self.scene.selected_object_ids)) or None
        if not selected:
            self.report_error("Select an object with a surface to export. A line gets one with Extrude."
                              if self.scene.selected_object_ids else "Select an object to export.")
            return
        if versions is None:
            versions = any(self.scene.objects[item].upload is not None for item in selected)
        versions = versions and extension == "dae"
        wrong = next(filter(None, (upload_refusal(self.scene.objects[item]) for item in selected)), None) if versions else None
        if wrong:
            self.report_error(wrong)
            return
        path, _ = QFileDialog.getSaveFileName(self, f"Export {extension.upper()}", work_folders.start(self.settings, work_folders.EXPORT),
            f"{extension.upper()} (*.{extension})")
        if not path:
            return
        work_folders.used(self.settings, work_folders.EXPORT, path)
        if versions:
            there = [item.name for item in companions(Path(path)).values() if item.exists()]
            if there and QMessageBox.question(
                    self, "Replace Files", "These files are already there and will be replaced:\n" + "\n".join(there),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                    QMessageBox.StandardButton.Yes) != QMessageBox.StandardButton.Yes:
                return
        self._export_versions = versions
        self._fbx_choices = {}
        if extension == "fbx":
            materials = {item for object_id in selected for item in (
                self.scene.objects[object_id].material_id, *self.scene.objects[object_id].mesh.face_material_ids)}
            rigs = {self.scene.objects[item].skin_binding.skeleton_id for item in selected
                    if self.scene.objects[item].skin_binding is not None}
            options = FbxOptions(
                self, self.settings,
                pictures=any(self.scene.materials[item].texture_maps for item in materials if item in self.scene.materials),
                animation=any(curve.skeleton_id in rigs for clip in self.scene.animation_clips.values()
                              for curve in clip.curves))
            if options.exec() != QDialog.DialogCode.Accepted:
                return
            self._fbx_choices = options.choices()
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
            worker.with_versions = getattr(self, "_export_versions", False) and extension == "dae"
            worker.fbx_options = dict(getattr(self, "_fbx_choices", {}))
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
            if worker.with_versions:
                message += " with its LOD and physics files"
            if worker.has_diffuse:
                message += " with diffuse texture sidecar files"
            if worker.extra_maps:
                message += "; bump, normal, specular and alpha maps are not carried by the viewer upload workflow"
        elif worker is not None and worker.extension == "fbx":
            if worker.obj_has_textures:
                message += (" with the pictures inside" if worker.fbx_options.get("embed", True)
                            else " with its pictures next to it")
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
        if self.shape_drawing.penned and self.shape_drawing.pen.points:
            self.shape_drawing.pen.undo_point()
            return
        if self.drag_tools.line.undo_point():
            return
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
            if self.project_path is not None:
                self.saving.remember(self.project_path)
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
        return not self._saving_disabled() and self.saving.save_again()

    def save_next_number(self):
        self._cancel_unresolved_skin_preview()
        self.stop_animation_playback()
        return not self._saving_disabled() and self.saving.save_next_number()

    def save_project_as(self):
        self._cancel_unresolved_skin_preview()
        path, _ = QFileDialog.getSaveFileName(
            self, "Save Nexus Project", self._dialog_start_path("Untitled.nexus"),
            "Nexus Studio Project (*.nexus)"
        )
        if not path:
            return False
        return self._save_to(Path(path))

    def _saving_disabled(self) -> bool:
        if self._read_only_assets:
            self.report_error(
                "Saving is disabled for this large-asset project to protect its embedded media. "
                "Streaming asset preservation is not yet implemented."
            )
        return self._read_only_assets

    def _save_to(self, path: Path):
        self.stop_animation_playback()
        if self._saving_disabled():
            return False
        return self.saving.save(Path(path))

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
        self._stop_rotate_view()
        self._canvases = {state.viewport_id: ViewportCanvas(self, state) for state in self.layout.viewports}

    def closeEvent(self, event):  # noqa: N802
        self._cancel_unresolved_skin_preview()
        if self._confirm_discard():
            self.close_viewer_morph_reference_preview()
            self.ready_made_weights.clear()
            self.garment_cloth.stop()
            self.uv_tools.stop()
            self._cancel_weight_occlusion_preparation("scene changed")
            self.stop_animation_playback()
            timer = getattr(self, "_session_save_timer", None)
            if timer is not None:
                timer.stop()
            self._save_application_session()
            self.stop_live_mesh()
            self.updates.stop()
            for event_to_stop in (self._alice_cancel_event, self._alice_auth_cancel_event):
                if event_to_stop is not None:
                    event_to_stop.set()
            self.openrouter_panel.cancel()
            self.uv_window.close()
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


def _close_splash_for_questions(splash: QSplashScreen) -> QTimer:
    """A message that waits for an answer comes to the front, and the splash goes away."""
    watcher = QTimer(splash)
    watcher.setInterval(100)

    def check():
        if not splash.isVisible():
            watcher.stop()
        elif QApplication.activeModalWidget() is not None:
            watcher.stop()
            splash.close()
            QApplication.activeModalWidget().raise_()
            QApplication.activeModalWidget().activateWindow()

    watcher.timeout.connect(check)
    watcher.start()
    return watcher


def _views_work(window) -> bool:
    shown = [canvas for canvas in window._canvases.values() if canvas.isVisible()]
    return not shown or window.isMinimized() or any(canvas.isValid() and canvas._gpu_ready for canvas in shown)


def _small_window(kind: str, arguments: list[str], application, folder: Path, version: str) -> int:
    """Install, uninstall, or change over to a new version, without opening Nexus itself."""
    # Only read: Nexus itself fills in the settings the first time it opens.
    light = QSettings("Aurora Systems", "Nexus Studio").value("standalone/appearance", "dark") == "light"
    application.setStyleSheet(style_sheet(_STYLE, light))
    art = folder / "_internal" / "nexus-art"
    application.setWindowIcon(QIcon(str(art / "NS_Emblem_Clean.ico")))
    if kind == update_install.INSTALL:
        return run_install(folder, version)
    if kind == update_install.UNINSTALL:
        return run_uninstall(folder)
    if len(arguments) != 3:
        return 2
    return run_helper(Path(arguments[2]), StartupSplash(QPixmap(str(art / "Nexus_Banner.png")), version))


def _project_argument(arguments: list[str]) -> Path | None:
    """The project Nexus was started for, when somebody double-clicked one."""
    found = arguments[1] if len(arguments) == 2 else ""
    return Path(found) if found.casefold().endswith(".nexus") and not found.startswith("-") else None


def _report_opened(window, report) -> QTimer:
    """An update waits until the new Nexus is open: its window stays for a moment, or it asks something."""
    watcher = QTimer(window)
    watcher.setInterval(250)
    shown = [0]

    def look():
        shown[0] += window.isVisible()
        if shown[0] * watcher.interval() > _START_CHECK_MS or QApplication.activeModalWidget() is not None:
            watcher.stop()
            report.say("opened")

    watcher.timeout.connect(look)
    watcher.start()
    return watcher


def _finish_start(application, window, start_check: StartCheck, logger):
    """The window has been open for a moment: are the views drawn? If not, start again without the graphics card."""
    if start_check.repaired:
        start_check.finish()
        window.offer_graphics_card(start_check)
    elif _views_work(window):
        start_check.finish()
    else:
        start_check.failed()
        logger.error("The graphics card cannot draw the views; Nexus starts again without it")
        if getattr(sys, "frozen", False):
            subprocess.Popen([sys.executable, *sys.argv[1:]], env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"})
            application.exit(0)


def main(argv: list[str] | None = None) -> int:
    # Request a broadly supported desktop OpenGL profile before Qt creates any
    # viewport contexts. The shader path intentionally targets GLSL 1.20.
    surface_format = QSurfaceFormat()
    surface_format.setRenderableType(QSurfaceFormat.RenderableType.OpenGL)
    surface_format.setVersion(2, 1)
    surface_format.setDepthBufferSize(24)
    QSurfaceFormat.setDefaultFormat(surface_format)
    build_info_directory = Path(__file__).resolve().parents[1]
    version = full_version(build_info_directory)
    # The names come first, because the folder for user files depends on them.
    QApplication.setApplicationName("Nexus Studio")
    QApplication.setOrganizationName("Aurora Systems")
    app_data = Path(QStandardPaths.writableLocation(
        QStandardPaths.StandardLocation.AppDataLocation
    ))
    copy_missing_user_files(app_data.parent / "Aurora Nexus", app_data)
    hidden = os.environ.get("QT_QPA_PLATFORM") == "offscreen"  # tests draw nothing
    arguments = list(argv if argv is not None else sys.argv)
    small_window = update_install.special_start(arguments)
    if small_window:
        return _small_window(small_window, arguments, QApplication(arguments[:1]), update_install.install_folder(), version)
    report = update_install.StartReport()
    software_graphics = software_graphics_requested(build_info_directory, os.environ)
    start_check = None
    if not (software_graphics or hidden or os.environ.get(SOFTWARE_GRAPHICS_VARIABLE, "").strip() == "0"):
        start_check = StartCheck(app_data, version)
        software_graphics = start_check.begin()
    own_library = software_graphics and not hidden and load_software_opengl(build_info_directory, app_data)
    if software_graphics:
        # Must be set before QApplication exists.
        QApplication.setAttribute(Qt.ApplicationAttribute.AA_UseDesktopOpenGL if own_library
                                  else Qt.ApplicationAttribute.AA_UseSoftwareOpenGL)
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
    log_directory = app_data / "logs"
    logger, _ = configure_diagnostics(log_directory)
    install_exception_logging(logger)
    logger.info("Nexus Studio standalone session started; version=%s platform=%s python=%s Qt=%s",
                version, sys.platform, platform.python_version(), qVersion())
    logger.info("Viewport graphics mode: %s",
                "software OpenGL (graphics driver bypassed)" if software_graphics else "graphics driver")
    if software_graphics and not hidden and not own_library:
        logger.warning("The drawing library of Nexus did not load by itself; Windows may still load the graphics driver")
    if start_check is not None and start_check.repaired:
        logger.warning("An earlier start failed with the graphics card, so Nexus draws without it")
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
            splash = StartupSplash(logo, version)
            splash.show()
            report.say("splash")
            _close_splash_for_questions(splash)
            application.processEvents()
    if update_install.install_folder() is not None and not hidden:
        work_folders.make()
    window = NexusMainWindow(report=splash.step if splash is not None else None)
    if branding_dir is not None:
        window.setWindowIcon(icon)
    if splash is not None:
        splash.step("Opening the window", 0.97)
    window.show()
    _report_opened(window, report)
    window.updates.failure = report.failure
    if update_install.install_folder() is not None:
        update_install.refresh_registration(update_install.install_folder(), version, update_install.Places.usual())
    QTimer.singleShot(_START_CHECK_MS, window, window.updates.start)
    if start_check is not None:
        QTimer.singleShot(_START_CHECK_MS, window, lambda: _finish_start(application, window, start_check, logger))
    if splash is not None:
        splash.stay_over(window)
        # Draw the main window first, so the full delay follows a finished start.
        # Clicking the splash still closes it early.
        application.processEvents()
        splash.step("Everything is loaded", 1.0, "Ready")
        QTimer.singleShot(_SPLASH_DELAY_MS, splash, splash.close)
    project = _project_argument(arguments)
    if project is not None:  # a double-clicked project
        QTimer.singleShot(0, window, lambda: window._open_recent_project(str(project)))
    result = application.exec()
    report.say("opened")  # closed again very quickly, which is no failure
    return result
