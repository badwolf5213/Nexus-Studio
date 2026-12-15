# SPDX-License-Identifier: GPL-2.0-or-later
"""STEP tessellation through an explicitly installed Open CASCADE Python runtime.

Coordinates are returned in metres (OCCT system unit is millimetres).
This is a polygonal conversion, not a parametric CAD editor.
"""
import math
from pathlib import Path

import bpy

MAX_BYTES = 256 * 1024 * 1024
MAX_VERTICES = 6_000_000
MAX_TRIANGLES = 10_000_000
QUALITY = {
    "DRAFT": (1.0, 0.6),
    "STANDARD": (0.25, 0.35),
    "HIGH": (0.05, 0.2),
    "ULTRA": (0.01, 0.1),
}


def import_step(path, quality="HIGH", linear=None, angular=None):
    path = Path(path)
    if not path.is_file() or path.stat().st_size > MAX_BYTES:
        raise RuntimeError("STEP input is missing or exceeds 256 MiB.")
    try:
        from OCP.STEPControl import STEPControl_Reader
        from OCP.IFSelect import IFSelect_RetDone
        from OCP.BRepMesh import BRepMesh_IncrementalMesh
        from OCP.BRep import BRep_Tool
        from OCP.TopExp import TopExp_Explorer
        from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
        from OCP.TopoDS import TopoDS
        from OCP.TopLoc import TopLoc_Location
    except (ImportError, OSError) as exc:
        raise RuntimeError("Compatible Open CASCADE runtime unavailable: " + str(exc)[:200]) from None

    if quality == "CUSTOM":
        if linear is None or angular is None:
            raise ValueError("Specify custom linear and angular tessellation tolerances.")
    else:
        linear, angular = QUALITY[quality]
    if not (math.isfinite(linear) and 0.001 <= linear <= 100 and
            math.isfinite(angular) and 0.01 <= angular <= 1.5):
        raise ValueError("Invalid STEP tessellation tolerances.")

    reader = STEPControl_Reader()
    if reader.ReadFile(str(path)) != IFSelect_RetDone:
        raise RuntimeError("Open CASCADE could not read this STEP file.")
    # OCCT transfer units: one millimetre. Fail rather than silently guess scale.
    reader.SetSystemLengthUnit(1.0)
    if reader.TransferRoots() <= 0:
        raise RuntimeError("STEP file contains no transferable shapes.")
    shape = reader.OneShape()
    if shape.IsNull():
        raise RuntimeError("STEP transfer produced an empty shape.")
    mesher = BRepMesh_IncrementalMesh(shape, linear, False, angular, False)
    if not mesher.IsDone():
        raise RuntimeError("STEP tessellation failed.")

    vertices = []
    triangles = []
    explorer = TopExp_Explorer(shape, TopAbs_FACE)
    while explorer.More():
        face = TopoDS.Face_s(explorer.Current())
        location = TopLoc_Location()
        mesh = BRep_Tool.Triangulation_s(face, location)
        if mesh is not None:
            if len(vertices) + mesh.NbNodes() > MAX_VERTICES or len(triangles) + mesh.NbTriangles() > MAX_TRIANGLES:
                raise RuntimeError("STEP tessellation exceeds geometry limits; choose a coarser quality.")
            offset = len(vertices)
            transform = location.Transformation()
            for i in range(1, mesh.NbNodes() + 1):
                point = mesh.Node(i).Transformed(transform)
                xyz = (point.X() * 0.001, point.Y() * 0.001, point.Z() * 0.001)
                if not all(math.isfinite(value) for value in xyz):
                    raise RuntimeError("STEP tessellation contains nonfinite coordinates.")
                vertices.append(xyz)
            reversed_face = face.Orientation() == TopAbs_REVERSED
            for i in range(1, mesh.NbTriangles() + 1):
                a, b, c = mesh.Triangle(i).Get()
                if not all(1 <= n <= mesh.NbNodes() for n in (a, b, c)):
                    raise RuntimeError("Invalid STEP triangle index.")
                if len({a, b, c}) != 3:
                    continue
                indices = (offset + a - 1, offset + b - 1, offset + c - 1)
                triangles.append(indices[::-1] if reversed_face else indices)
        explorer.Next()
    if not vertices or not triangles:
        raise RuntimeError("STEP transfer produced no polygonal geometry.")
    data = bpy.data.meshes.new(path.stem)
    data.from_pydata(vertices, [], triangles)
    data.validate()
    data.update()
    obj = bpy.data.objects.new(path.stem, data)
    bpy.context.collection.objects.link(obj)
    obj["aurora_step_source"] = str(path)
    obj["aurora_step_quality"] = quality
    obj["aurora_step_linear_mm"] = linear
    obj["aurora_step_angular_rad"] = angular
    obj["aurora_step_unit"] = "metre"
    return {'FINISHED'}
