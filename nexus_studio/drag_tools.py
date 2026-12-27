# SPDX-License-Identifier: GPL-2.0-or-later
"""Extrude, Inset, Bevel and Chamfer by dragging in a view, and Extrude, Lathe, Sweep and Loft for a whole line.
Bend, Twist, Taper and Stretch for a whole model are switched on here too; their handles are in deform_tools.py.
So are Mirror and Symmetry, whose handles are in mirror_tools.py, and Array in array_tools.py.

A drag only shows a preview. The scene changes once, as one undo step, when the mouse
button is let go. Bevel has a second handle that reshapes the outline of the last bevel.
"""

from __future__ import annotations

from dataclasses import replace
import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF

from .along_tools import LABEL as ALONG, TIP as ALONG_TIP, TODO as ALONG_TODO, AlongTool
from .array_tools import TIP as ARRAY_TIP, ArrayTool
from .cut_tools import TIP as CUT_TIP, CutTool
from .deform_tools import TIPS as DEFORM_TIPS, WORDS as DEFORM_WORDS, DeformHandles
from .deforms import NAMES as DEFORMS
from .ffd_tools import TIP as FFD_TIP, FfdTool
from .groups import selection_target
from .line_corners import corners, largest, round_corners
from .loop_clicks import CREATE_TIP, SWIFT_TIP, CreatePolygon, SwiftLoop
from .line_models import LEAST, lathe_places, surface_maker, with_maker
from .loft_tools import nearest_place
from .lofts import MAX_ANGLE, changed, loft_places, loft_track, room
from .mirror_tools import MIRROR_TIP, SYMMETRY_TIP, MirrorTool, SymmetryHandles
from .mesh_ops import _add, _area_normal, _cross, _dot3, _edge, _sub, _unit
from .paint_tools import TIP as PAINT_TIP, PaintTool
from .poly_tool_panels import TargetWeld
from .poly_tools import connect_edges, edge_places, slide_room
from .slice_tools import SLICE_TIP, SliceHandles
from .shape_drawing import _START, _size, _travel_along
from .splines import controls, curves, record
from .sweeps import CUSTOM, measure, resized, sweep_places
from .viewport_render import _transform_point, object_world_matrix, pick_scene, project_world_point

GRAB = 11.0
_ARROW = 62.0  # pixels
_COLOR = QColor("#ffb347")
_LIT = QColor("#ffe14d")
PARTS = "part"  # works on points, edges and polygons alike
TOOLS = {  # name -> (label, selection it works on, button tip, what to do)
    "extrude": ("Extrude", "face", "Pull polygons out or push them in",
                "Drag the orange arrow, or drag any polygon."),
    "inset": ("Inset", "face", "Make a smaller polygon inside the selected ones",
              "Drag the orange square inward, or drag any polygon up."),
    "bevel": ("Bevel", "face", "Pull polygons out, then make their end smaller or larger",
              "Drag the orange arrow for the height. Then drag the orange square to make the end smaller or larger."),
    "along": (ALONG, "face", ALONG_TIP, ALONG_TODO),
    "chamfer": ("Chamfer", "edge", "Cut off or round the selected edges",
                "Drag the orange square away from the edge, or drag any edge up."),
    "connect": ("Connect", "edge", "Put new edges between the selected ones. Ring selects edges that fit together",
                "Drag the orange square to slide the new edges. Segments sets how many there are."),
    "target": ("Target Weld", ("vertex", "edge"), "Join two points, or two edges at open borders",
               "Drag one onto the other, or click one and then the other."),
    "cut": ("Cut", PARTS, CUT_TIP, "Click where the cut starts, then where it goes. A right click finishes it."),
    "swift": ("Swift Loop", PARTS, SWIFT_TIP, "Point at an edge: the line shows where the new loop goes. Click to add it."),
    "create": ("Create", PARTS, CREATE_TIP,
               "Click the marked points around the gap one after the other, then the first one again."),
    "paint": ("Paint", PARTS, PAINT_TIP, "Drag over the model. Choose Pull, Push, Smooth Out or Put Back above the views."),
    "fillet": ("Fillet", "vertex", "Round off the selected corners of this line",
               "Drag the orange square away from the corner, or drag any corner up. Ctrl + click selects more corners."),
    "raise": ("Extrude", "object", "Give this line a height, so it becomes a model",
              "Drag the orange arrow. The line stays, so you can still change its points and size."),
    "lathe": ("Lathe", "object", "Spin this line around an axis, for vases, glasses and table legs",
              "Drag the Axis square to move the axis, or the Degrees square to turn less than all the way round."),
    "sweep": ("Sweep", "object", "Run a shape along this line, for pipes, railings, frames and trim",
              "Drag the Size square to make it thicker or thinner. Choose another shape with Section."),
    "loft": ("Loft", "object", "Stretch a surface over several shapes along this line, for vases, sleeves and car parts",
             "Drag a shape's square along the line. Drag the Size and Angle squares to change that shape."),
    "bend": ("Bend", "object", DEFORM_TIPS["bend"],
             "Drag the Angle square to bend, and the Direction square to choose which way."),
    "twist": ("Twist", "object", DEFORM_TIPS["twist"], "Drag the Angle square around the model."),
    "taper": ("Taper", "object", DEFORM_TIPS["taper"],
              "Drag the Amount square in or out. Drag the Curve square to round the sides."),
    "stretch": ("Stretch", "object", DEFORM_TIPS["stretch"], "Drag the Stretch square away from the model or toward it."),
    "noise": ("Noise", "object", DEFORM_TIPS["noise"],
              "Drag a Strength square away from the model. Drag the Scale square for wider or smaller bumps."),
    "mirror": ("Mirror", "object", MIRROR_TIP,
               "Drag the Offset square to move the result. Done keeps it, Cancel takes it back."),
    "symmetry": ("Symmetry", "object", SYMMETRY_TIP,
                 "Drag the Mirror square to move the mirror. Then edit the points of one half; the other half follows."),
    "slice": ("Slice", "object", SLICE_TIP,
              "Drag the Slice square to move the sheet, and a Tilt square to lean it over. Slice Type is in the Modify tab."),
    "ffd": ("FFD", "object", FFD_TIP, "Drag a control point. Ctrl + click chooses more of them, and dragging over an empty "
                                      "spot chooses all points inside the box."),
    "array": ("Array", "object", ARRAY_TIP, "Drag the orange squares. Done keeps the copies, Cancel takes them back."),
}
MIRRORS = ("mirror", "symmetry")
_FOR_LINES = ("raise", "lathe", "sweep", "loft")
_MAKERS = {"amount": "extrude", "axis": "lathe", "degrees": "lathe", "size": "sweep", "angle": "sweep",
           "place": "loft", "loft_size": "loft", "loft_angle": "loft"}
_LOFT = {"place": "place", "loft_size": "scale", "loft_angle": "angle"}  # handle -> setting of a shape
_KEPT = ("amount", "degrees", "size", "angle", "slide", *_LOFT)  # these start from the value they have
_WORDS = {"extrude": "Extrude", "inset": "Inset", "height": "Height", "outline": "Outline", "chamfer": "Chamfer",
          "fillet": "Radius", "amount": "Extrude", "axis": "Axis", "degrees": "Degrees", "size": "Size", "angle": "Angle", "slide": "Slide",
          "offset": "Offset", "plane": "Mirror", "slice": "Slice", "tilt": "Tilt",
          "place": "Place", "loft_size": "Size", "loft_angle": "Angle",
          "along_size": "Taper", "along_angle": "Twist", "along_turn": "Rotation"}
CLICKING = ("target", "cut", "swift", "create", "paint", "ffd")  # these have no handles of their own
_ARROWS = ("extrude", "height", "amount")


class DragTools:
    """One per window. ``tool`` stays on until Done, a right click, Escape or another tool."""

    def __init__(self, window):
        self.window = window
        self.tool = None
        self.separate = False
        self.picking = False  # the next click chooses the section of Sweep or a shape for Loft
        self.loft_shape = 0  # the shape of Loft whose squares are shown
        self.drag = None
        self._last = None  # the newest Bevel or Connect, while it can still be changed
        self.segments, self.pinch = 1, 0.0  # of Connect
        self.radius = 0.1  # of Fillet, in meters
        self.weld = TargetWeld(window)
        self.cutter = CutTool(window)
        self.swift = SwiftLoop(window)
        self.creator = CreatePolygon(window)
        self.painter = PaintTool(window)
        self.deforms = DeformHandles(window)
        self.ffd = FfdTool(window)
        self.mirror = MirrorTool(window)
        self.symmetry = SymmetryHandles(window)
        self.slicer = SliceHandles(window)
        self.array = ArrayTool(window)
        self.along = AlongTool(window)

    @property
    def line(self):
        """The tool that collects clicked spots until it is finished: Cut or Create."""
        return self.creator if self.tool == "create" else self.cutter

    # -- choosing ---------------------------------------------------------

    def fits(self, tool: str) -> bool:
        scene = self.window.scene
        if TOOLS[tool][1] == PARTS:
            obj = scene.objects.get(scene.component_object_id)
            return scene.selection_mode in ("vertex", "edge", "face") and obj is not None and obj.spline is None
        level = TOOLS[tool][1]
        if scene.selection_mode not in (level if isinstance(level, tuple) else (level,)):
            return False
        if tool in ("target", "fillet"):  # lines have points of their own kind
            obj = scene.objects.get(scene.component_object_id)
            return obj is not None and (obj.spline is None) == (tool == "target")
        if tool in ("mirror", "array"):
            return bool(self.mirror.selected())
        if tool in DEFORMS or tool in ("symmetry", "slice", "ffd"):
            return self.deforms.model() is not None
        return tool not in _FOR_LINES or self._line() is not None

    def _line(self):
        """The selected line, or ``None``."""
        scene = self.window.scene
        obj = scene.objects.get(scene.active_object_id)
        return obj if obj is not None and obj.spline is not None and obj.id in scene.selected_object_ids else None

    def toggle(self, tool: str):
        wanted = None if self.tool == tool else tool
        if tool == "connect":
            self._connect_now(wanted is None)
            return
        self.window._leave_view_tools()
        if wanted == "along":
            self.along.start()
        if wanted == "paint" and self.window.scene.selection_mode == "object":
            self.window.set_edit_level("vertex")
        if wanted in DEFORMS:
            self.start_deform(wanted)
            return
        if wanted == "symmetry":
            self.start_symmetry()
            return
        if wanted == "slice":
            self.start_slice()
            return
        if wanted == "ffd":
            self.start_ffd()
            return
        if wanted == "mirror":
            if self.window.scene.selection_mode != "object":
                self.window.set_edit_level("object")
            if self.mirror.start():
                self.set_tool("mirror")
            return
        line = self._line()
        if wanted == "fillet" and line is not None and self.window.scene.selection_mode != "vertex":
            self.window.set_edit_level("vertex")
        if wanted in _FOR_LINES and line is not None:
            if self.window.scene.selection_mode != "object":
                self.window.set_edit_level("object")
            if wanted in ("lathe", "sweep") and not self._made(line, wanted):
                if self.window._run(f"{wanted}_spline", {"object_id": line.id}) is None:
                    return
            if wanted == "loft" and surface_maker(line, "loft") and not self._made(line, "loft"):  # switched off
                if self.window._run("loft_spline", {"object_id": line.id}) is None:
                    return
        self.set_tool(wanted)
        if self.tool == "loft" and not self._made(self._line(), "loft"):
            self._pick(True)  # there is nothing to show before the first shape

    # -- Bend, Twist, Taper and Stretch ----------------------------------------

    def start_deform(self, kind: str, new: bool = False):
        """Show the handles of one of these, and put it on the selected model when it has none yet."""
        window = self.window
        if window.scene.selection_mode != "object":
            window.set_edit_level("object")
        self.set_tool(None)
        item = None if new else self.deforms.item(kind)
        if item is None:
            if not self.deforms.add(kind):
                return
        elif not item["enabled"] and window._run("deform_object", {
                "object_id": window.scene.active_object_id, "kind": kind, "modifier_id": item["id"]}) is None:
            return
        else:
            self.deforms.choose(item["id"])
        said = window.statusBar().currentMessage() if item is None else ""
        self.set_tool(kind)
        if said.startswith("This model has few"):  # that matters more than what to drag
            window.statusBar().showMessage(said, 12000)

    def start_ffd(self, size: int | None = None, new: bool = False):
        """Show the control points, and put FFD on the selected model when it has none of this size yet."""
        window = self.window
        window._leave_view_tools()
        if window.scene.selection_mode != "object":
            window.set_edit_level("object")
        self.set_tool(None)
        item = None if new else self.ffd.item(size)
        if item is None or not item["enabled"]:
            wanted = {"object_id": window.scene.active_object_id, **(
                {"new": True, "size": size or 2} if item is None else {"modifier_id": item["id"]})}
            result = window._run("ffd_object", wanted) if self.deforms.model() is not None else None
            if result is None:
                return
            self.deforms.choose(result.details["modifier_id"])
        else:
            self.deforms.choose(item["id"])
        self.set_tool("ffd")

    def start_symmetry(self, new: bool = False):
        """Show the mirror, and put Symmetry on the selected model when it has none yet."""
        self._start_plane("symmetry", self.symmetry, new)

    def start_slice(self, new: bool = False):
        """Show the sheet, and put Slice on the selected model when it has none yet."""
        self._start_plane("slice", self.slicer, new)

    def _start_plane(self, tool: str, handles, new: bool):
        window = self.window
        if window.scene.selection_mode != "object":
            window.set_edit_level("object")
        self.set_tool(None)
        obj = self.deforms.model()
        item = None if new else handles.item()
        if item is None or not item["enabled"]:
            wanted = {"object_id": window.scene.active_object_id, **({"new": True} if item is None else
                                                                     {"modifier_id": item["id"]})}
            result = window._run(f"{tool}_object", wanted) if obj is not None else None
            if result is None:
                return
            self.deforms.choose(result.details["modifier_id"])
        else:
            self.deforms.choose(item["id"])
        self.set_tool(tool)

    # -- Array ----------------------------------------------------------------

    def start_array(self, kind: str):
        """Show a row, grid or circle of copies at once, or ask for the line to put them along."""
        window = self.window
        if self.tool == "array":  # another kind instead
            self.array.abandon()
        window._leave_view_tools()
        if window.scene.selection_mode != "object":
            window.set_edit_level("object")
        if not self.array.start(kind):
            return
        self.set_tool("array")
        if self.tool == "array":
            window.statusBar().showMessage(self.array.hint(), 12000)
            self._pick(kind == "path")

    def pick_for_array(self):
        """The next click chooses the line, or the object in the middle of the circle. Asking again stops it."""
        self._pick(not self.picking and self.tool == "array")

    # -- Connect -------------------------------------------------------------

    def _connect_now(self, was_on: bool):
        """The button: connect the selected edges, and leave a square to slide the new ones."""
        fresh, edges = self._last is None, list(self.window.scene.selected_edges)
        self.window._leave_view_tools()
        if was_on and not (fresh and edges):
            return
        if not edges:
            self.window.report_error("Select two or more edges of the same polygon first. Ring selects edges that fit together.")
            return
        obj = self.window.scene.objects.get(self.window.scene.component_object_id)
        if obj is not None and self._connect(obj, replace(obj.mesh), edges, 0.0):
            last = self._last
            self.set_tool("connect")
            self._last = last
            self.window._refresh_transform_preview()

    def _connect(self, obj, base, edges, slide: float) -> bool:
        result = self.window._run("connect_edges", {"object_id": obj.id, "edges": [list(edge) for edge in edges],
                                                    "segments": self.segments, "pinch": self.pinch, "slide": slide})
        self._last = None
        if result is None:
            return False
        self._last = {"mesh": base, "parts": edges, "slide": slide, "generation": self.window.engine.generation,
                      "made": list(self.window.scene.selected_edges)}
        return True

    def set_connect(self, segments: int | None = None, pinch: float | None = None):
        """Change the newest Connect, or how the next one starts."""
        self.segments = self.segments if segments is None else segments
        self.pinch = self.pinch if pinch is None else pinch
        last, obj = self._last, self._parts()[0]
        if self.tool == "connect" and last is not None and obj is not None:
            self.window.engine.undo()
            self._connect(self.window.scene.objects[obj.id], last["mesh"], last["parts"], last["slide"])
            self.window._refresh_transform_preview()

    # -- Fillet --------------------------------------------------------------

    def round_off(self):
        """The button: give the selected corners the typed radius."""
        obj, parts = self._parts()
        if self.tool == "fillet" and parts:
            self.window._run("fillet_spline_points", {"object_id": obj.id, "points": parts, "radius": self.radius})

    def _corner_at(self, canvas, point: QPointF) -> bool:
        """Select the point of the line under the mouse, unless it is one of the selected ones."""
        window, lines = self.window, self.window.line_tools
        obj = lines.editing()
        number = lines.point_at(canvas, obj, point)
        if number is None:
            return False
        if number not in lines.numbers():
            window.scene.set_component_selection(obj.id, "vertex", [3 * number])
            window.mark_dirty()
            window.refresh_scene()
        return True

    # -- the section of Sweep ----------------------------------------------

    def set_section(self, name: str):
        """Choose a ready-made section, or the picked one again."""
        line = self._line()
        if line is None:
            return
        old = surface_maker(line, "sweep")
        if name == CUSTOM and (old is None or old["parameters"]["shape"] is None):
            self.start_picking()
            return
        self._pick(False)
        self.window._run("sweep_spline", {"object_id": line.id, "section": name})

    def start_picking(self):
        """The next click on another line makes it the section. Asking again stops it."""
        wanted = not self.picking
        if self.tool != "sweep":
            self.toggle("sweep")
        self._pick(wanted and self.tool == "sweep")

    def _pick(self, on: bool):
        if on == self.picking:
            return
        self.picking = on
        self.window.statusBar().showMessage(
            "" if not on else "Click the object that should be in the middle." if self.array.kind == "circle" else
            "Click the line to put the copies along." if self.tool == "array" else "Click the line to extrude along." if self.tool == "along" else "Click the line whose form should run along this one." if self.tool != "loft" else
            "Click a line to use as the next shape." if self._made(self._line(), "loft") else
            "Click the line to use as the shape at the start.", 15000)
        self.window._refresh_tool_row()
        self.window.sweep_panel.refresh()
        self.window.loft_panel.refresh()

    # -- the shapes of Loft --------------------------------------------------

    def add_shape(self):
        """The next click on another line adds it as a shape. Asking again stops it."""
        wanted = not self.picking
        if self.tool != "loft":
            self.toggle("loft")
        self._pick(wanted and self.tool == "loft")

    def shapes(self) -> list:
        """The shapes on the selected path."""
        line = self._line()
        maker = surface_maker(line, "loft") if line is not None else None
        return maker["parameters"]["shapes"] if maker else []

    def choose_shape(self, index: int):
        self.loft_shape = index
        self.window._refresh_tool_row()
        self.window.loft_panel.refresh()

    def change_loft(self, obj, **values):
        """Change Loft, and keep the same shape chosen when that changes their order."""
        index = values.get("index")
        old = surface_maker(obj, "loft")["parameters"]["shapes"]
        if self.window._run("loft_spline", {"object_id": obj.id, **values}) is None:
            return
        if index is not None and "place" in values:
            self.choose_shape(sum(item["place"] < values["place"] for number, item in enumerate(old) if number != index))

    def remove_shape(self):
        line, shapes = self._line(), self.shapes()
        if line is None or not shapes:
            return
        index = min(self.loft_shape, len(shapes) - 1)
        if self.window._run("loft_spline", {"object_id": line.id, "index": index, "remove": True}) is not None:
            self.choose_shape(max(0, index - 1))

    def _shape_picked(self, line, object_id: str):
        before = {item["place"] for item in self.shapes()}
        if self.window._run("loft_spline", {"object_id": line.id, "section_id": object_id}) is None:
            return
        shapes = self.shapes()
        self.choose_shape(next(index for index, item in enumerate(shapes) if item["place"] not in before))
        if len(shapes) > 1:
            self._pick(False)
        else:
            self.window.statusBar().showMessage(
                "Now click the line for the other end. The same line works too. Or click Done to keep one shape.", 15000)

    def _picked(self, object_id: str):
        if self.tool == "along":
            self.along.picked(object_id)
            return
        if self.tool == "array":
            if self.array.picked(object_id):
                self._pick(False)
                self.window.statusBar().showMessage(self.array.hint(), 12000)
            return
        line, other = self._line(), self.window.scene.objects.get(object_id)
        if other is None or other.spline is None or other is line:
            self.window.statusBar().showMessage("Click another line or line shape.", 6000)
            return
        if self.tool == "loft":
            self._shape_picked(line, object_id)
            return
        if self.window._run("sweep_spline", {"object_id": line.id, "section_id": object_id}) is not None:
            self._pick(False)

    @staticmethod
    def _made(obj, kind: str):
        """The settings of a working Extrude, Lathe, Sweep or Loft, or ``None``."""
        found = surface_maker(obj, kind)
        return found["parameters"] if found and found["enabled"] else None

    def set_tool(self, tool: str | None):
        if tool is not None and not self.fits(tool):
            tool = None
        if tool == self.tool:
            return
        self.cancel()
        if self.tool == "mirror":
            self.mirror.stop()
        self._pick(False)
        if self.tool == "array":
            self.array.stop()
        if self.tool == "along":
            self.along.stop()
        self.weld.clear()
        for clicked in (self.cutter, self.swift, self.creator):
            clicked.clear()
        self.painter.stop()
        self.ffd.clear()
        self.tool, self._last, self.picking = tool, None, tool == "along"
        if tool == "paint":
            self.painter.start()
        if tool == "ffd":
            self.ffd.refresh()
        for canvas in self.window._canvases.values():
            canvas._edit_gizmos.hover = None
            canvas._edit_gizmos._plain_cursor()
        self.window._refresh_tool_row()
        if tool:
            self.window.statusBar().showMessage(TOOLS[tool][3], 10000)
        self.window.deform_panel.refresh()
        self.window.symmetry_panel.refresh()
        self.window.slice_panel.refresh()
        self.window.ffd_panel.refresh()
        self.window.poly_panel.refresh()

    def set_separate(self, on: bool):
        self.separate, self._last = bool(on), None
        self.window._refresh_transform_preview()

    def refresh(self):
        """The scene or the selection changed."""
        if self.tool is not None and not self.fits(self.tool):
            self.set_tool(None)
        if self.tool in DEFORMS and self.deforms.item(self.tool) is None:  # undone, removed, or another model
            self.set_tool(None)
        if self.tool == "ffd":
            self.ffd.refresh()
        if (self.tool == "symmetry" and self.symmetry.item() is None
                or self.tool == "slice" and self.slicer.item() is None
                or self.tool == "ffd" and self.ffd.item() is None
                or self.tool == "mirror" and self.mirror.finished()
                or self.tool == "array" and self.array.finished()):
            self.set_tool(None)
        if self._last is not None and self._last["generation"] != self.window.engine.generation:
            self._last = None
        if self.tool in ("connect", "chamfer") and self._last is not None and self.window.scene.selected_edges != self._last["made"]:
            self._last = None  # other edges were selected
        self.loft_shape = max(0, min(self.loft_shape, len(self.shapes()) - 1))
        if self.tool == "along":
            self.along.refresh()

    # -- handles ----------------------------------------------------------

    def _parts(self):
        """Return (object, selected polygons or edges)."""
        if self.tool in _FOR_LINES:
            return self._line(), [0]
        if self.tool == "array":
            return self.array.object(), [0]
        if self.tool == "mirror":
            made = self.mirror.state["made"] if self.mirror.state else []
            return self.window.scene.objects.get(made[0]) if made else None, [0]
        if self.tool in DEFORMS or self.tool in ("symmetry", "slice", "ffd"):
            return self.deforms.model(), [0]
        scene = self.window.scene
        obj = scene.objects.get(scene.component_object_id)
        if obj is None or self.tool is None or not self.fits(self.tool):
            return None, []
        if self.tool == "fillet":
            return obj, list(corners(controls(obj.mesh.vertices), obj.spline, self.window.line_tools.numbers()))
        return obj, list(scene.selected_edges if TOOLS[self.tool][1] == "edge" else scene.selected_face_indices)

    def _places(self):
        """Return [(what it changes, place, direction)] in the object's own space. Moving along
        ``direction`` by its length changes the value by one."""
        obj, parts = self._parts()
        if obj is None or not parts or self.tool in CLICKING:
            return []
        if self.tool in DEFORMS:
            return self.deforms.places(self.tool)
        if self.tool == "array":
            return self.array.places()
        if self.tool == "slice":
            return self.slicer.places()
        if self.tool == "along":
            return self.along.places()
        if self.tool in MIRRORS:
            return self.mirror.places() if self.tool == "mirror" else self.symmetry.places()
        points, faces = obj.mesh.vertices, obj.mesh.faces
        if self.tool == "fillet":  # on the last selected corner, along the stretch after it
            corner = corners(controls(points), obj.spline, parts)[parts[-1]]
            return [("fillet", tuple(corner.spot.tolist()), tuple((corner.ahead * corner.reach).tolist())),
                    ("fillet", tuple(corner.spot.tolist()), tuple((corner.back * corner.reach).tolist()))]
        if self.tool == "raise":  # in the middle of the end that moves
            line = np.concatenate([part.points for part in curves(points, obj.spline)])
            settings = self._made(obj, "extrude") or {"amount": 0.0, "direction": (0, 0, 1)}
            way = _unit(settings["direction"])
            middle = tuple(((line.min(axis=0) + line.max(axis=0)) / 2.0).tolist())
            return [("amount", _add(middle, way, settings["amount"]), way)]
        if self.tool == "lathe":
            if not self._made(obj, "lathe"):
                return []
            found = lathe_places(obj)
            return [("axis", found["axis"], found["across"]), ("degrees", found["corner"], found["turn"])]
        if self.tool == "sweep":
            return sweep_places(obj)["handles"] if self._made(obj, "sweep") else []
        if self.tool == "loft":
            if not self._made(obj, "loft"):
                return []
            found = loft_places(obj, self.loft_shape)
            return [*((f"place:{index}", spot, (0.0, 0.0, 1.0)) for index, spot in enumerate(found["middles"])),
                    *found["handles"]]
        if self.tool == "connect":
            if self._last is None:
                return []
            start, end = (self._last["mesh"].vertices[index] for index in self._last["parts"][0])
            room, along = slide_room(edge_places(self.segments, self.pinch)), _sub(end, start)
            return [("slide", _add(start, along, 0.5 + room * self._last["slide"]),
                     tuple(part * room for part in along))]
        if self.tool == "chamfer":
            edge = parts[-1]
            middle = tuple((points[edge[0]][i] + points[edge[1]][i]) / 2.0 for i in range(3))
            found = []
            for face in faces:
                for start, end in zip(face, face[1:] + face[:1]):
                    if _edge(start, end) == edge:
                        normal = _unit(_area_normal([points[index] for index in face]))
                        found.append(_unit(_cross(normal, _sub(points[end], points[start]))))
            return [("chamfer", middle, direction) for direction in found] if len(found) == 2 else []
        chosen = [faces[index] for index in parts]
        areas = [_area_normal([points[index] for index in face]) for face in chosen]
        weight = sum(math.sqrt(_dot3(area, area)) for area in areas) or 1.0
        middle, total = (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)
        for face, area in zip(chosen, areas):
            part = math.sqrt(_dot3(area, area)) / weight / len(face)
            total = _add(total, area)
            for index in face:
                middle = _add(middle, points[index], part)
        try:
            normal = _unit(total)
        except ValueError:  # selected all around: use one of them
            normal = _unit(areas[-1])
        if self.tool in ("extrude", "bevel"):
            found = [("extrude" if self.tool == "extrude" else "height", middle, normal)]
            if self.tool == "extrude" or self._last is None:
                return found
        else:
            found = []
        # The square sits on an outer side of the last polygon.
        uses: dict = {}
        for face in chosen if not self.separate else chosen[-1:]:
            for start, end in zip(face, face[1:] + face[:1]):
                uses[_edge(start, end)] = uses.get(_edge(start, end), 0) + 1
        for face, area in reversed(list(zip(chosen, areas))):
            sides = [(start, end) for start, end in zip(face, face[1:] + face[:1]) if uses.get(_edge(start, end)) == 1]
            if sides:
                start, end = max(sides, key=lambda side: math.dist(points[side[0]], points[side[1]]))
                place = tuple((points[start][i] + points[end][i]) / 2.0 for i in range(3))
                inward = _unit(_cross(_unit(area), _sub(points[end], points[start])))
                found.append(("inset", place, inward) if self.tool == "inset"
                             else ("outline", place, tuple(-part for part in inward)))
                break
        return found

    def handles(self, canvas):
        """Return [(what, screen spot, foot on the screen, world place, world direction)]."""
        obj, _parts = self._parts()
        if obj is None or self.window.rotate_view_action.isChecked():
            return []
        try:
            places = self._places()
        except (ValueError, IndexError):
            return []
        matrix = (np.eye(4) if self.tool in ("mirror", "array", "along") else  # its places are in the world
                  object_world_matrix(self.window.scene, obj.id))
        found = []
        for what, place, direction in places:
            world = _transform_point(matrix, place)
            along = tuple(sum(matrix[row][column] * direction[column] for column in range(3)) for row in range(3))
            foot = project_world_point(canvas.state, *_size(canvas), world)
            if foot is None:
                continue
            foot = spot = foot[0]
            if what in _ARROWS:
                step = canvas.state.distance / 1000.0 / max(1e-9, math.sqrt(_dot3(along, along)))
                tip = project_world_point(canvas.state, *_size(canvas), _add(world, along, step))
                dx, dy = (0.0, 0.0) if tip is None else (tip[0][0] - foot[0], tip[0][1] - foot[1])
                length = math.hypot(dx, dy)
                if length < 1e-6 or _travel_along(canvas, world, along, QPointF(), QPointF(1, 1)) is None:
                    dx, dy, length = 0.0, -1.0, 1.0  # it points at the viewer, so the arrow stands up
                spot = (foot[0] + _ARROW * dx / length, foot[1] + _ARROW * dy / length)
            elif self.tool == "sweep" or what in ("loft_size", "loft_angle", "along_size", "along_angle", "along_turn"):
                # a thin pipe has its squares far enough apart to grab
                middle = project_world_point(canvas.state, *_size(canvas), _transform_point(
                    matrix, sweep_places(obj)["middle"] if self.tool == "sweep" else
                    self.along.middle() if self.tool == "along" else
                    places[min(self.loft_shape, len(places) - 3)][1]))
                dx, dy = (0.0, 0.0) if middle is None else (foot[0] - middle[0][0], foot[1] - middle[0][1])
                length, least = math.hypot(dx, dy), 28.0 if what.endswith("size") else 58.0
                if middle is not None and length < least:
                    if length < 1e-6:
                        dx, dy, length = (1.0, 0.0, 1.0) if what.endswith("size") else (0.0, -1.0, 1.0)
                    spot = (middle[0][0] + least * dx / length, middle[0][1] + least * dy / length)
            elif what.startswith("tilt") and found and math.dist(foot, found[0][1]) < 30.0:
                continue  # seen end-on it would cover the Slice square
            elif what in ("chamfer", "fillet") and found:
                continue  # one of the two sides is enough
            elif what in ("chamfer", "fillet") and _travel_along(canvas, world, along, QPointF(), QPointF(1, 1)) is None:
                if (what, place, direction) != places[-1]:
                    continue  # the other side is easier to see
            found.append((what, spot, foot, world, along))
        return self.deforms.spread(found) if self.tool in DEFORMS or self.tool == "array" else found

    def handle_at(self, canvas, point: QPointF):
        for what, spot, foot, _world, _along in reversed(self.handles(canvas)):
            if math.hypot(point.x() - spot[0], point.y() - spot[1]) <= GRAB:
                return what
        return None

    # -- dragging ---------------------------------------------------------

    def press(self, canvas, point: QPointF, sizing: bool = False) -> bool:
        """Start on a handle, or on a polygon or edge, which is selected first when needed."""
        if self.tool in ("cut", "swift", "create"):
            return self._own(self.tool).press(canvas, point)
        if self.tool == "paint":
            used = self.painter.press(canvas, point, sizing)
            if self.painter.stroke is not None or sizing and used:
                self.drag = {"canvas": canvas, "what": "paint", "moving": False}
            return used
        if self.tool == "ffd":
            used = self.ffd.press(canvas, point, sizing)
            if self.ffd.drag is not None:
                self.drag = {"canvas": canvas, "what": "ffd", "moving": False}
            return used
        if self.tool == "target":
            used = self.weld.press(canvas, point)
            if self.weld.start is not None:
                self.drag = {"canvas": canvas, "what": "target", "moving": False}
            canvas.update()
            return used
        what = None if self.picking else self.handle_at(canvas, point)
        if what is not None:
            self._begin(canvas, what, point, True)
            return True
        if self.tool == "fillet":
            if not self._corner_at(canvas, point):
                return False
            if self.window.line_tools.numbers()[-1] not in self._parts()[1]:
                self.window.statusBar().showMessage(
                    "Fillet needs a corner with a straight piece on both sides.", 6000)
            self._begin(canvas, "fillet", point, False)
            return True
        scene, mode = self.window.scene, "object" if self.tool == "along" else TOOLS[self.tool][1]
        try:
            hit = pick_scene(scene, canvas.state, *_size(canvas), point.x(), point.y(), mode, validate_scene=False)
        except (ValueError, KeyError):
            return False
        if hit is None:
            return False
        if self.tool == "along":  # a click on the model chooses other polygons, and one on a line follows it
            if hit == scene.component_object_id:
                canvas._select_at(point)
            else:
                self._picked(hit)
            return True
        if self.picking:
            self._picked(hit if isinstance(hit, str) else hit[0])
            return True
        if self.tool == "connect":  # choose other edges, then click Connect again
            canvas._select_at(point)
            return True
        if self.tool == "array" and selection_target(scene, hit) in scene.selected_object_ids:
            return True
        if self.tool in _FOR_LINES or self.tool in DEFORMS or self.tool in MIRRORS or self.tool in ("array", "slice"):
            if selection_target(scene, hit) != selection_target(scene, scene.active_object_id):
                canvas._select_at(point)
            elif self.tool == "raise":
                self._begin(canvas, "amount", point, False)
            return True
        obj, parts = self._parts()
        if obj is None or hit[0] != obj.id or hit[1] not in parts:
            canvas._select_at(point)
        first = {"bevel": "height"}.get(self.tool, self.tool)
        # The press already selected something, so it is used up even when nothing can be dragged.
        self._begin(canvas, first, point, False)
        return True

    def hover(self, canvas, point: QPointF):
        """The mouse moves without a button."""
        if self.tool in ("cut", "swift", "create") and not self.window.rotate_view_action.isChecked():
            self._own(self.tool).hover(canvas, point)
        elif self.tool == "paint" and not self.window.rotate_view_action.isChecked():
            self.painter.hover(canvas, point)
        elif self.tool == "ffd" and not self.window.rotate_view_action.isChecked():
            self.ffd.hover(canvas, point)

    def refusal(self, obj) -> str:
        """Why the polygons of an object cannot change, or nothing."""
        return ("This object is protected." if obj.id in self.window.scene.protected_components else
                "This object is attached to a skeleton, so its polygons can't change." if (
                    obj.skin_binding is not None or obj.unresolved_skin is not None
                    or obj.collada_skin_controller is not None) else
                "This object is cloth. Change its polygons before turning it into cloth."
                if obj.cloth_settings is not None else "")

    def _begin(self, canvas, what, point, on_handle) -> bool:
        window = self.window
        obj, parts = self._parts()
        if what.startswith("place:"):
            self.choose_shape(int(what[6:]))  # its other squares move there
        found = next((item for item in self.handles(canvas) if item[0] == what), None)
        what, _colon, part = what.partition(":")
        if obj is None or found is None:
            return False
        reason = self.refusal(obj)
        if reason:
            window.statusBar().showMessage(reason, 5000)
            return False
        base, height = obj.mesh, 0.0
        if what == "outline":
            base, parts, height = self._last["mesh"], self._last["parts"], self._last["height"]
        elif what == "slide":
            base, parts = self._last["mesh"], self._last["parts"]
        begin = self._last["outline"] if what == "outline" else self._last["slide"] if what == "slide" else 0.0
        if what in _KEPT and what != "slide":
            settings = self._made(obj, _MAKERS[what]) or {}
            begin = (settings[measure(settings)] if what == "size" else
                     settings["shapes"][self.loft_shape][_LOFT[what]] if what in _LOFT else settings.get(what, 0.0))
        self.drag = {"canvas": canvas, "what": what, "spline": obj.spline,
                     "points": list(window.scene.selected_vertex_indices), "modifiers": obj.modifiers, "start": point, "world": found[3], "along": found[4],
                     "on_handle": on_handle, "object": obj, "shown": obj.mesh, "base": base, "parts": parts,
                     "height": height, "value": begin if what in _KEPT else 0.0, "begin": begin,
                     "edges": list(window.scene.selected_edges), "moving": False}
        if what == "fillet":
            self.drag["most"] = largest(controls(base.vertices), obj.spline, parts)
        elif what == "deform":
            self.deforms.begin(self.drag, part)
        elif what == "array":
            self.array.begin(self.drag, part)
        elif what.startswith("along"):
            self.along.begin(self.drag)
        elif what == "plane":
            self.symmetry.begin(self.drag)
        elif what in ("slice", "tilt"):
            self.slicer.begin(self.drag, part)
        elif what == "offset":
            self.drag.update(value=self.mirror.offset, begin=self.mirror.offset)
            self.mirror.restore(self.drag)
        return True

    def _amount(self, point: QPointF) -> float:
        drag = self.drag
        canvas, start = drag["canvas"], drag["start"]
        if drag["on_handle"] or drag["what"] in _ARROWS:
            travel = _travel_along(canvas, drag["world"], drag["along"], start, point)
            if travel is not None:
                return travel
        place = self.window._gizmo_place(canvas, drag["world"])
        length = math.sqrt(_dot3(drag["along"], drag["along"]))
        return (start.y() - point.y()) * place[1] / length if place and length else 0.0

    def _request(self, value: float):
        """Return (operation, settings) for a value, or ``None`` when it changes nothing."""
        drag, what = self.drag, self.drag["what"]
        target = {"object_id": drag["object"].id}
        if what == "deform":
            return self.deforms.request(drag, value)
        if what == "plane":
            return self.symmetry.request(drag, value)
        if what in ("slice", "tilt"):
            return self.slicer.request(drag, value)
        if what == "amount":
            return ("extrude_spline", {**target, "amount": value}) if abs(value) >= LEAST else None
        if what == "degrees":
            return "lathe_spline", {**target, "degrees": value}
        if what == "axis":
            return "lathe_spline", {**target, "axis": self._axis(value)}
        if what in _LOFT:
            return "loft_spline", {**target, "index": self.loft_shape, _LOFT[what]: value}
        if what in ("size", "angle"):
            return "sweep_spline", {**target, **self._section_change(value)}
        if what == "slide":
            return "connect_edges", {**target, "edges": [list(edge) for edge in drag["parts"]],
                                     "segments": self.segments, "pinch": self.pinch, "slide": value}
        if what == "fillet":
            return ("fillet_spline_points", {**target, "points": drag["parts"], "radius": value}) if value > 0.0 else None
        if what == "chamfer":
            return ("bevel_selected_edges", {**target, "edges": [list(edge) for edge in drag["parts"]], "width": value,
                                             "segments": self.window.bevel_segments.value(),
                                             "depth": self.window.bevel_depth.value() / 100.0}) if value > 0.0 else None
        height, outline = {"inset": (0.0, -value), "outline": (drag["height"], value)}.get(what, (value, 0.0))
        if height == 0.0 and outline >= 0.0:
            return None
        return "bevel_faces", {**target, "face_indices": list(drag["parts"]), "height": height, "outline": outline,
                               "separate": self.separate}

    def _section_change(self, value: float) -> dict:
        if self.drag["what"] == "angle":
            return {"angle": value}
        return resized(next(item for item in self.drag["modifiers"] if item["type"] == "sweep")["parameters"], value)

    def _loft_shapes(self) -> list:
        """The shapes as they were when the drag started."""
        return next(item for item in self.drag["modifiers"] if item["type"] == "loft")["parameters"]["shapes"]

    def _place(self, point: QPointF) -> float:
        """The percent of the path under the mouse, between the neighbors of the shape."""
        drag, scene = self.drag, self.window.scene
        canvas, obj = drag["canvas"], drag["object"]
        if "track" not in drag:
            matrix = object_world_matrix(scene, obj.id)
            drag["track"] = [(percent, _transform_point(matrix, spot)) for percent, spot in loft_track(obj)]
            foot = project_world_point(canvas.state, *_size(canvas), drag["world"])[0]
            drag["grip"] = (foot[0] - drag["start"].x(), foot[1] - drag["start"].y())

        def project(spot):
            seen = project_world_point(canvas.state, *_size(canvas), spot)
            return None if seen is None else seen[0]

        found = nearest_place(drag["track"], project, (point.x() + drag["grip"][0], point.y() + drag["grip"][1]))
        if found is None:  # the path points at the viewer: up is further along
            found = drag["begin"] + (drag["start"].y() - point.y()) / 2.0
        low, high = room(self._loft_shapes(), self.loft_shape, obj.spline["closed"])
        return min(high, max(low, float(round(found))))

    def _axis(self, value: float) -> list[float]:
        drag = self.drag
        if "across" not in drag:
            drag["across"] = lathe_places(drag["object"])["across"]
        start = next(item for item in drag["modifiers"] if item["type"] == "lathe")["parameters"]["axis"]
        return list(_add(start, drag["across"], value))

    def _build(self, value: float):
        """Return the mesh a value leads to, or ``None`` when it goes too far."""
        request = self._request(value)
        mesh = replace(self.drag["base"])
        if request is None:
            return mesh
        settings = request[1]
        try:
            if request[0] == "connect_edges":
                connect_edges(mesh, self.drag["parts"], self.segments, self.pinch, value)
            elif request[0] == "bevel_selected_edges":
                mesh.bevel_selected_edges(list(self.drag["parts"]), settings["width"], settings["segments"], settings["depth"])
            else:
                mesh.bevel_faces(settings["face_indices"], settings["height"], settings["outline"],
                                 settings["separate"])
        except ValueError as exc:
            self.drag["problem"] = str(exc)
            return None
        return mesh

    def move(self, point: QPointF):
        drag, window = self.drag, self.window
        if drag["what"] in CLICKING:
            self._own(drag["what"]).move(point)
            return
        if not drag["moving"]:
            away = point - drag["start"]
            if math.hypot(away.x(), away.y()) < _START:
                return
            drag["moving"] = True
        if drag["what"] == "deform":
            drag["value"] = self.deforms.value(drag, point)
            self.deforms.preview(drag, drag["value"])
            window._refresh_transform_preview()
            return
        if drag["what"] == "array":
            self.array.move(drag, point)
            window._refresh_transform_preview()
            return
        if drag["what"].startswith("along"):
            self.along.preview(drag, self.along.value(drag, drag["begin"] + self._amount(point)))
            window._refresh_transform_preview()
            return
        value = self._place(point) if drag["what"] == "place" else drag["begin"] + self._amount(point)
        if drag["what"] in ("degrees", "angle", "loft_angle", "tilt"):
            step = window.angle_step.value() if window.angle_snap.isChecked() else 1.0
            value = round(value / step) * step
            if drag["what"] == "loft_angle":  # more than one turn twists the model further
                value = min(MAX_ANGLE, max(-MAX_ANGLE, value))
            else:
                value = min(360.0, max(1.0, value)) if drag["what"] == "degrees" else (value + 180.0) % 360.0 - 180.0
        elif drag["what"] == "slide":
            value = min(1.0, max(-1.0, value))
        elif window.snap_toggle.isChecked() and not self._in_percent() and drag["what"] != "place":
            value = window.snapping.step(value)
        if drag["what"] in ("slice", "tilt"):
            drag["value"] = self.slicer.value(drag, value)
            self.slicer.preview(drag, drag["value"])
            window._refresh_transform_preview()
            return
        if drag["what"] in ("offset", "plane"):
            owner = self.mirror if drag["what"] == "offset" else self.symmetry
            drag["value"] = value if drag["what"] == "offset" else self.symmetry.value(drag, value)
            owner.preview(drag, drag["value"])
            window._refresh_transform_preview()
            return
        if drag["what"] in ("size", "loft_size"):  # never thinner than a tenth of a millimeter, or one percent
            value = max(0.01 if self._in_percent() else 0.0001, value)
        if drag["what"] in ("inset", "chamfer", "fillet"):
            value = max(0.0, value)
        if drag["what"] == "fillet":
            drag["value"] = min(value, drag["most"])
            self._preview_fillet(drag)
            window._refresh_transform_preview()
            return
        if drag["what"] in _MAKERS:
            drag["value"] = value
            settings = ({"shapes": changed(self._loft_shapes(), self.loft_shape, **{_LOFT[drag["what"]]: value})}
                        if drag["what"] in _LOFT else self._section_change(value) if drag["what"] in ("size", "angle") else
                        {drag["what"]: self._axis(value) if drag["what"] == "axis" else value})
            drag["object"].modifiers = with_maker(drag["modifiers"], _MAKERS[drag["what"]], **settings)
            window._refresh_transform_preview()
            return
        mesh = self._build(value)
        if mesh is None and len(drag["base"].faces) <= 20_000:  # go as far as the shape allows
            near, far = drag["value"] if drag["value"] * value > 0.0 else 0.0, value
            for _step in range(10):
                middle = (near + far) / 2.0
                tried = self._build(middle)
                if tried is None:
                    far = middle
                else:
                    near, mesh = middle, tried
            value = near
        if mesh is None:
            window.statusBar().showMessage(drag.get("problem", ""), 4000)
            return
        drag["value"] = value
        drag["object"].mesh = mesh
        if drag["what"] == "chamfer":
            window.scene.selected_edges = []  # their numbers do not fit the preview
        window._refresh_transform_preview()

    def _preview_fillet(self, drag):
        obj, scene = drag["object"], self.window.scene
        self._restore()
        if drag["value"] > 0.0:
            points, types, parts, fresh = round_corners(controls(drag["base"].vertices), drag["spline"],
                                                        dict.fromkeys(drag["parts"], drag["value"]))
            obj.mesh = replace(drag["base"], vertices=list(map(tuple, points.reshape(-1, 3).tolist())))
            obj.spline = record(types, steps=drag["spline"]["steps"], parts=parts)
            scene.selected_vertex_indices = [3 * number for number in fresh]

    def _in_percent(self) -> bool:
        """Whether the size of a picked section is being dragged."""
        if self.drag["what"] != "size":
            return self.drag["what"] == "loft_size"
        return next(item for item in self.drag["modifiers"] if item["type"] == "sweep")["parameters"]["section"] == CUSTOM

    def _own(self, tool: str):
        """What looks after the mouse for one of the ``CLICKING`` tools."""
        return {"cut": self.cutter, "swift": self.swift, "create": self.creator, "paint": self.painter, "target": self.weld, "ffd": self.ffd}[tool]

    def _restore(self):
        self.drag["object"].mesh, self.drag["object"].modifiers = self.drag["shown"], self.drag["modifiers"]
        self.drag["object"].spline = self.drag["spline"]
        self.window.scene.selected_edges = self.drag["edges"]
        self.window.scene.selected_vertex_indices = list(self.drag["points"])
        if self.drag["what"] == "offset":
            self.mirror.restore(self.drag)
        if self.drag["what"] == "array":
            self.array.restore(self.drag)

    def finish(self):
        """Apply what the preview shows, as one undo step."""
        drag, window = self.drag, self.window
        if drag["what"] in CLICKING:
            self.drag = None
            self._own(drag["what"]).finish()
            return
        self._restore()
        if drag["what"] == "offset":
            self.drag = None
            if drag["moving"]:
                self.mirror.change(offset=drag["value"])
            window._refresh_transform_preview()
            return
        if drag["what"] == "array":
            self.drag = None
            window.snapping.clear()
            self.array.finish(drag)
            window._refresh_transform_preview()
            return
        if drag["what"].startswith("along"):
            self.drag = None
            self.along.finish(drag)
            window._refresh_transform_preview()
            return
        request = self._request(drag["value"]) if drag["moving"] and drag["value"] != drag["begin"] else None
        self.drag = None
        if request is None:
            window._refresh_transform_preview()
            return
        if drag["what"] == "slide":
            window.engine.undo()
            self._connect(window.scene.objects[drag["object"].id], drag["base"], drag["parts"], drag["value"])
            window._refresh_transform_preview()
            return
        if drag["what"] == "fillet":
            self.radius = drag["value"]
        base = replace(drag["base"])  # the operation changes the mesh object itself
        if drag["what"] == "outline":  # the same bevel again, so take back the first one
            window.engine.undo()
        result = window._run(*request)
        self._last = None
        if result is not None and self.tool == "bevel":
            self._last = {"mesh": base, "parts": drag["parts"], "height": request[1]["height"],
                          "outline": request[1]["outline"], "generation": window.engine.generation}
            if drag["what"] == "height":
                window.statusBar().showMessage("Drag the orange square to make the end smaller or larger.", 8000)
        elif result is not None and drag["what"] == "chamfer":
            self._remember_chamfer(base, drag["parts"], drag["value"])
        window._refresh_transform_preview()

    def _remember_chamfer(self, base, parts, width: float):
        window = self.window
        self._last = {"mesh": base, "parts": parts, "width": width, "generation": window.engine.generation,
                      "made": list(window.scene.selected_edges)}

    def redo_chamfer(self):
        """Segments or Depth changed: make the newest chamfer again with them."""
        last, obj, window = self._last, self._parts()[0], self.window
        if self.tool != "chamfer" or last is None or obj is None or self.drag is not None:
            return
        window.engine.undo()
        if window._run("bevel_selected_edges", {
                "object_id": obj.id, "edges": [list(edge) for edge in last["parts"]], "width": last["width"],
                "segments": window.bevel_segments.value(), "depth": window.bevel_depth.value() / 100.0}) is None:
            self._last = None  # the old one stays
            window.redo()
        else:
            self._remember_chamfer(last["mesh"], last["parts"], last["width"])
        window._refresh_transform_preview()

    def cancel(self) -> bool:
        if self.drag is None:
            return False
        if self.drag["what"] == "target":
            self.weld.clear()
        elif self.drag["what"] in ("paint", "ffd"):
            self._own(self.drag["what"]).cancel()
        else:
            self._restore()
        self.drag = None
        self.window._refresh_transform_preview()
        return True

    # -- drawing ----------------------------------------------------------

    def readout(self) -> str:
        window, drag = self.window, self.drag
        if drag is None or not drag["moving"]:
            return ""
        if drag["what"] == "deform":
            return self.deforms.readout(drag)
        if drag["what"] == "array":
            return self.array.readout(drag)
        if drag["what"].startswith("along"):
            return self.along.readout(drag)
        if drag["what"] == "degrees":
            return f"Degrees {drag['value']:.0f}\u00b0"
        if drag["what"] == "place":
            return f"Place {drag['value']:.0f}%"
        if drag["what"] in ("angle", "loft_angle"):
            return f"Angle {drag['value']:.0f}\u00b0"
        if drag["what"] == "tilt":
            return f"Tilt {drag['value']:.0f}\u00b0"
        if drag["what"] == "slide":
            return f"Slide {100.0 * drag['value']:.0f}"
        if self._in_percent():
            return f"Size {100.0 * drag['value']:.0f}%"
        value = drag["value"] / window._unit_to_meters(window.display_unit)
        word = _WORDS[drag["what"]]
        if drag["what"] == "size":
            word = measure(self._made(drag["object"], "sweep")).capitalize()
        return f"{word} {value:.3f} {window.display_unit}"

    def _draw_axis(self, painter: QPainter, canvas):
        obj = self._line() if self.tool == "lathe" else None
        if obj is None or not self._made(obj, "lathe"):
            return
        matrix = object_world_matrix(self.window.scene, obj.id)
        ends = [project_world_point(canvas.state, *_size(canvas), _transform_point(matrix, end))
                for end in lathe_places(obj)["ends"]]
        if None not in ends:
            painter.setPen(QPen(_COLOR, 1.6, Qt.PenStyle.DashLine))
            painter.drawLine(QPointF(*ends[0][0]), QPointF(*ends[1][0]))

    def draw(self, painter: QPainter, canvas, hover, pill):
        drag = self.drag
        self._draw_axis(painter, canvas)
        if self.tool in DEFORMS:
            self.deforms.draw(painter, canvas, self.tool, _COLOR)
        if self.tool == "symmetry":
            self.symmetry.draw(painter, canvas)
        if self.tool == "slice":
            self.slicer.draw(painter, canvas)
        if self.tool == "mirror":
            self.mirror.draw(painter, canvas, drag["value"] if drag else None)
        if self.tool == "array":
            self.array.draw(painter, canvas, drag)
        if self.tool in CLICKING:
            self._own(self.tool).draw(painter, canvas, pill)
            return
        if drag is not None:
            if drag["moving"] and drag["canvas"] is canvas:
                spot = project_world_point(canvas.state, *_size(canvas), drag["world"])
                if spot is not None:
                    pill(painter, QPointF(spot[0][0] + 16, spot[0][1] + 18), self.readout())
            return
        for what, spot, foot, _world, _along in self.handles(canvas):
            color = _LIT if hover == what else _COLOR
            tip = QPointF(*spot)
            if what in _ARROWS:
                dx, dy = (spot[0] - foot[0]) / _ARROW, (spot[1] - foot[1]) / _ARROW
                painter.setPen(QPen(color, 4 if hover == what else 3))
                painter.drawLine(QPointF(*foot), tip)
                painter.setPen(QPen(QColor("#101820"), 1))
                painter.setBrush(color)
                painter.drawPolygon(QPolygonF([
                    QPointF(tip.x() + 13 * dx, tip.y() + 13 * dy),
                    QPointF(tip.x() - 6 * dx - 9 * dy, tip.y() - 6 * dy + 9 * dx),
                    QPointF(tip.x() - 6 * dx + 9 * dy, tip.y() - 6 * dy - 9 * dx)]))
            else:
                painter.setPen(QPen(QColor("#101820"), 1.6))
                painter.setBrush(color)
                painter.drawRect(QRectF(tip.x() - 6, tip.y() - 6, 12, 12))
            pill(painter, QPointF(tip.x() + 14, tip.y() - 10),
                 f"Shape {int(what[6:]) + 1}" if what.startswith("place:") else
                 self.array.label(what) if what.startswith("array:") else
                 DEFORM_WORDS[what[7:]] if what.startswith("deform:") else _WORDS[what.partition(":")[0]])

    @staticmethod
    def cursor():
        return Qt.CursorShape.CrossCursor
