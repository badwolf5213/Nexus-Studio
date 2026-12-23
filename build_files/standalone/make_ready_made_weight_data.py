# SPDX-License-Identifier: GPL-2.0-or-later
"""Rebuild the ready-made weight data from the official Ruth2 v4 and Roth2 v2 files.

Usage: make_ready_made_weight_data.py ruth2|roth2 FOLDER OUTPUT.npz

FOLDER holds the unmodified DAE files listed in SOURCES. See
licenses/RUTH2_ROTH2_ATTRIBUTION.md for where they come from and their license.
"""
from __future__ import annotations

import hashlib
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

SOURCES = {"ruth2": {
    "body": ("Ruth2v4.dae", "734d5885cc26e6a63c3943331302cf11e81c1f4b6ea4d43dd75268a2e94d3f99"),
    "flat": ("Ruth2v4FeetFlat.dae", "e2099597494b7c6fd914d865b8981114ff4f3faa78ea21e5192b44ebf2f7f510"),
    "medium": ("Ruth2v4FeetMedium.dae", "0ddba9ae7276b30dcec780fb722f67ef9d9dfbda0ba923d8e1ba298cba6f5d18"),
    "high": ("Ruth2v4FeetHigh.dae", "eaa8a321f20d3f7e90577c0d7e62398636edbf060d5433b1d645320a06277158"),
}, "roth2": {
    "body": ("Roth2-v2-Full_Body-Feet-Hands-Head.dae",
             "280cdaf9bc37a5e3310306f8a8870c92751030f64c9f4a7da282402e45fff87c"),
}}
C = "{http://www.collada.org/2005/11/COLLADASchema}"


def _inputs(element):
    return {item.get("semantic"): (item.get("source")[1:], int(item.get("offset", 0)))
            for item in element.findall(C + "input")}


def _floats(element):
    return np.array(element.find(C + "float_array").text.split(), dtype=np.float64)


def read_part(raw: bytes):
    root = ET.fromstring(raw)
    if root.findtext(f".//{C}up_axis") != "Z_UP" or float(root.find(f".//{C}unit").get("meter")) != 1.0:
        raise SystemExit("Expected Z-up files measured in meters")
    (geometry,), (controller,) = list(root.iter(C + "geometry")), list(root.iter(C + "controller"))
    mesh, skin = geometry.find(C + "mesh"), controller.find(C + "skin")
    position = _inputs(mesh.find(C + "vertices"))["POSITION"][0]
    sources = {item.get("id"): item for item in [*mesh.findall(C + "source"), *skin.findall(C + "source")]}
    vertices = _floats(sources[position]).reshape(-1, 3)
    triangles = []
    for kind in ("triangles", "polylist"):
        for block in mesh.findall(C + kind):
            inputs = _inputs(block)
            stride = max(int(item.get("offset")) for item in block.findall(C + "input")) + 1
            corners = np.array(block.findtext(C + "p").split(), dtype=np.int64).reshape(-1, stride)
            corners = corners[:, inputs["VERTEX"][1]]
            counts = ([3] * (len(corners) // 3) if kind == "triangles"
                      else [int(value) for value in block.findtext(C + "vcount").split()])
            start = 0
            for count in counts:
                face = corners[start:start + count]
                triangles.extend((face[0], face[i], face[i + 1]) for i in range(1, count - 1))
                start += count
    if not np.allclose(np.array(skin.findtext(C + "bind_shape_matrix").split(), float), np.eye(4).ravel()):
        raise SystemExit("Expected an identity bind shape")
    joints = _inputs(skin.find(C + "joints"))
    names = sources[joints["JOINT"][0]].find(C + "Name_array").text.split()
    inverse = _floats(sources[joints["INV_BIND_MATRIX"][0]]).reshape(-1, 4, 4)
    weights = skin.find(C + "vertex_weights")
    inputs = _inputs(weights)
    values = _floats(sources[inputs["WEIGHT"][0]])
    counts = [int(value) for value in weights.findtext(C + "vcount").split()]
    pairs = np.array(weights.findtext(C + "v").split(), dtype=np.int64).reshape(-1, 2)
    rows, start = [], 0
    for count in counts:
        rows.append([(names[pair[inputs["JOINT"][1]]], values[pair[inputs["WEIGHT"][1]]])
                     for pair in pairs[start:start + count]])
        start += count
    if len(rows) != len(vertices) or max(counts) > 4 or min(counts) < 1:
        raise SystemExit("Expected 1-4 bones on every vertex")
    return vertices, np.array(triangles), names, inverse, rows


def main() -> int:
    if len(sys.argv) != 4 or sys.argv[1] not in SOURCES:
        print(__doc__, file=sys.stderr)
        return 2
    output = {}
    joint_names = None
    for part, (name, digest) in SOURCES[sys.argv[1]].items():
        raw = (Path(sys.argv[2]) / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            raise SystemExit(f"{name} is not the expected official file")
        vertices, triangles, names, inverse, rows = read_part(raw)
        if joint_names is None:
            joint_names = names
            output["joint_names"] = np.array(names)
            output["inverse_binds"] = inverse
        else:
            for index, joint in enumerate(names):
                if not np.array_equal(inverse[index], output["inverse_binds"][joint_names.index(joint)]):
                    raise SystemExit(f"{name}: {joint} does not share the body's bind position")
        joints = np.zeros((len(rows), 4), dtype=np.uint8)
        weights = np.zeros((len(rows), 4), dtype=np.float32)
        for index, row in enumerate(rows):
            for slot, (joint, weight) in enumerate(row):
                joints[index, slot], weights[index, slot] = joint_names.index(joint), weight
        output[part + "_vertices"] = vertices.astype(np.float32)
        output[part + "_triangles"] = triangles.astype(np.uint16)
        output[part + "_joints"] = joints
        output[part + "_weights"] = weights
    np.savez_compressed(sys.argv[3], **output)
    data = Path(sys.argv[3]).read_bytes()
    print(f"{len(data):,} bytes, SHA-256 {hashlib.sha256(data).hexdigest()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
