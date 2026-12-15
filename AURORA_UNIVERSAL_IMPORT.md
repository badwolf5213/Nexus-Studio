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
| `.3ds` | Attempts Blender module `io_scene_3ds` | Import extension is not bundled in this checkout |
| `.max` | Not implemented | Candidate parser and `olefile` dependency have not been pinned, reviewed, or integrated |
| `.ma` | Not implemented | Safe non-executing parser is not integrated; embedded MEL/Python must remain inert |
| `.step`, `.stp` | Not implemented | No pinned, reviewed, redistributable CAD conversion dependency is integrated |

The import report records per-file outcomes, object/mesh counts, scale, source axes and discoverable missing texture paths. Scale and coordinate conversion operate on imported root transforms. Batch conversion is synchronous in bounded per-file steps; it reports progress between files but currently has no cancel/pause control. Drag-and-drop handling, rich unit conversion, conversion fidelity analysis, full material conversion, component hierarchy preservation and Alice operation-registry integration remain incomplete.

The code treats source files as untrusted and does not execute source scripts. This is not a sandbox: Blender's native format parsers still process the selected file. Do not interpret native importer availability as proof of complete format compatibility.

## Verification

Source-level integration review and syntax validation are recorded in `DEVELOPMENT_STATUS.md`. Interactive format fixtures, error rollback, MTL behavior, binary/ASCII STL, material fidelity and installed-engine operator availability require the authorized Windows verification phase. No format is marked verified yet.
