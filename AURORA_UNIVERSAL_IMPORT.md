# Universal Model Import and Migration

## Current source status

The Universal Model Import operator is available from **File > Import** and the OpenSim Studio sidebar. It imports selected files into the active scene, supports multi-selection, and provides a folder-to-new-project workflow. The Asset Library reuses the same importer for model files. Before scene changes, the current saved project receives a protected Recovery snapshot. Failed imports remove data created by that import. Source files are never modified.

| Format | Current source support | Limitations |
| --- | --- | --- |
| `.blend` | Native append into a new collection; up to 50,000 objects and 2 GiB | Collection hierarchy is flattened; other project settings are not imported |
| `.fbx` | Blender `wm.fbx_import` operator | Engine-build availability and fidelity require runtime review |
| `.obj` | Blender native OBJ importer | MTL and image resolution depend on Blender importer behavior; missing images are reported when discoverable |
| `.stl` | Blender native STL importer | No source unit metadata; scale and axis options are explicit |
| `.abc` | Blender native Alembic importer | Operator availability depends on engine build |
| `.usd`, `.usda`, `.usdc` | Blender native USD importer | Operator availability and material fidelity depend on engine build |
| `.gltf`, `.glb` | Attempts to enable Blender's bundled glTF importer | Bundled module and registration are unverified in the Aurora engine build |
| `.dae` | Uses `wm.collada_import` if present | Importer may be absent; OpenSim DAE export is a separate supported workflow |
| `.3ds` | Bundled Blender `io_scene_3ds` importer | GPL-3.0-or-later upstream extension; scene fidelity remains unverified |
| `.max` | Bundled pure-Python Autodesk MAX importer | GPL-2.0-or-later source; supported MAX versions and fixture fidelity remain unverified; does not need Autodesk software |
| `.ma` | Bundled native Maya ASCII parser and scene builder; 512 MiB source limit | Does not include Maya bridge, MEL execution, binary `.mb` parser or exporter; texture loading is restricted to regular files under the selected scene directory; runtime coverage remains unverified |
| `.step`, `.stp` | Not implemented | No pinned, reviewed, redistributable CAD conversion dependency is integrated |

The import report records per-file outcomes, object/mesh counts, scale, source axes and discoverable missing texture paths. Scale and coordinate conversion operate on imported root transforms. Batch conversion is synchronous in bounded per-file steps; it reports progress between files but currently has no cancel/pause control. Drag-and-drop handling, rich unit conversion, conversion fidelity analysis, full material conversion, component hierarchy preservation and Alice operation-registry integration remain incomplete.

The code treats source files as untrusted and does not execute source scripts. This is not a sandbox: Blender's native format parsers still process the selected file. Do not interpret native importer availability as proof of complete format compatibility.

## Verification

The bundled 3DS importer is pinned to upstream revision `37ad42098d2b8b16b88695a9d7d117f33b57c4f3`; the MAX implementation is pinned to `6030f28430de432cf34354fc62c189d64e271e99`; the Maya ASCII parser/model/scene builder is pinned to `076671765ae70e732017dfc44fd2715bbef101ab`. They are bundled in `scripts/addons_core`, with legacy add-on metadata so Blender can discover and register them. MAX has no runtime Autodesk/olefile dependency; Maya ASCII has no runtime Maya dependency. The Maya integration excludes its external bridge and binary importer and restricts referenced texture reads to files beneath the selected scene directory.

Interactive format fixtures, rollback behavior, MTL behavior, binary/ASCII STL, MAX/Maya version coverage, material fidelity and installed-engine operator availability require the authorized Windows verification phase. Source integration does not verify compatibility or parser security, and no format is marked verified yet.
