# SPDX-License-Identifier: GPL-2.0-or-later
"""Measure Blender-free import and CPU viewport-buffer preparation on a model folder."""

from __future__ import annotations

import argparse
import csv
from pathlib import Path
import statistics
import sys
from time import perf_counter

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from aurora_standalone.gpu_viewport import build_mesh_geometry
from aurora_standalone.scene import Scene
from aurora_standalone.universal_import import UniversalImportError, import_asset
from aurora_standalone.viewport import ViewportLayout


_MODEL_SUFFIXES = frozenset({
    ".blend", ".dae", ".fbx", ".max", ".ma", ".obj", ".stl", ".3ds",
    ".gltf", ".glb", ".step", ".stp",
})
_COLUMNS = (
    "file", "format", "file_mib", "import_seconds", "objects", "vertices", "faces",
    "buffer_prepare_seconds_median", "buffer_prepare_seconds_samples", "triangle_mib",
    "edge_mib", "point_mib", "warnings", "result",
)


def benchmark_file(path: Path, repeats: int) -> dict[str, str]:
    result_row = {column: "" for column in _COLUMNS}
    result_row["file"] = str(path)
    result_row["format"] = path.suffix.casefold().lstrip(".")
    result_row["file_mib"] = f"{path.stat().st_size / (1024 * 1024):.3f}"
    scene = Scene()
    started = perf_counter()
    try:
        imported = import_asset(path, scene)
    except (OSError, ValueError) as exc:
        result_row["import_seconds"] = f"{perf_counter() - started:.6f}"
        result_row["result"] = f"IMPORT ERROR: {exc}"
        return result_row

    result_row["import_seconds"] = f"{perf_counter() - started:.6f}"
    result_row["objects"] = str(len(imported.object_ids))
    result_row["vertices"] = str(sum(len(scene.objects[object_id].mesh.vertices)
                                     for object_id in imported.object_ids))
    result_row["faces"] = str(sum(len(scene.objects[object_id].mesh.faces)
                                  for object_id in imported.object_ids))
    result_row["warnings"] = " | ".join(imported.warnings)
    if imported.object_ids:
        scene.set_object_selection(list(imported.object_ids), imported.object_ids[0])

    samples = []
    geometry = None
    viewport = ViewportLayout().viewports[0]
    for _ in range(repeats):
        started = perf_counter()
        geometry = build_mesh_geometry(scene, viewport, validate_scene=False)
        samples.append(perf_counter() - started)
    assert geometry is not None
    result_row["buffer_prepare_seconds_median"] = f"{statistics.median(samples):.6f}"
    result_row["buffer_prepare_seconds_samples"] = ";".join(f"{sample:.6f}" for sample in samples)
    result_row["triangle_mib"] = f"{len(geometry.triangles) / (1024 * 1024):.3f}"
    edge_bytes = len(geometry.selected_edges) + len(geometry.regular_edges)
    result_row["edge_mib"] = f"{edge_bytes / (1024 * 1024):.3f}"
    result_row["point_mib"] = f"{len(geometry.points) / (1024 * 1024):.3f}"
    result_row["result"] = "OK"
    return result_row


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model_folder", type=Path,
                        help="Model file or folder of models to import recursively")
    parser.add_argument("--repeats", type=int, default=1,
                        help="Number of CPU buffer-preparation samples per imported file (default: 1)")
    args = parser.parse_args()
    target = args.model_folder.expanduser().resolve()
    if not target.exists() or not (target.is_file() or target.is_dir()):
        parser.error(f"model file or folder does not exist: {target}")
    if not 1 <= args.repeats <= 10:
        parser.error("--repeats must be between 1 and 10")

    if target.is_file():
        if target.suffix.casefold() not in _MODEL_SUFFIXES:
            parser.error(f"unsupported benchmark file suffix: {target.suffix or '(none)'}")
        files = [target]
    else:
        files = sorted(path for path in target.rglob("*")
                       if path.is_file() and path.suffix.casefold() in _MODEL_SUFFIXES)
    writer = csv.DictWriter(sys.stdout, fieldnames=_COLUMNS, lineterminator="\n")
    writer.writeheader()
    failures = 0
    for path in files:
        try:
            result = benchmark_file(path, args.repeats)
        except Exception as exc:  # Keep processing the rest of the local corpus.
            result = {column: "" for column in _COLUMNS}
            result["file"] = str(path)
            result["format"] = path.suffix.casefold().lstrip(".")
            result["result"] = f"BENCHMARK ERROR: {type(exc).__name__}: {exc}"
        writer.writerow(result)
        if result["result"] != "OK":
            failures += 1
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
