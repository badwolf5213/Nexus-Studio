# Aurora Nexus Standalone Foundation

## Product requirements

- Aurora Nexus runs without installing, bundling, or calling Blender at runtime.
- Aurora owns the application interface, scene/project model, viewport, modeling operations, and native project format.
- The interface and workflows should follow 3ds Max as closely as practical: familiar creation and editing flow, command panel, Scene Explorer, modifier stack, transforms/pivots, rigging, and import/export.
- The viewport supports selectable one-, two-, three-, and four-viewport layouts, with independent view controls and preserved settings.
- Universal Model Import retains `.blend` support along with the other currently supported formats, without invoking or requiring Blender.
- All existing Aurora Nexus features remain in scope and migrate onto Aurora-owned services and APIs.
- Live Mesh remains a required workflow with Northern Lights Grid Viewer compatibility.

## Native project format

**User-facing extension: `.nexus`.** This is the native Aurora Nexus project format; it must not serialize Blender DNA, RNA, or `.blend` data structures.

Design target: one versioned `.nexus` project container with a manifest, scene/object data, materials, UVs, rigs/animation data where supported, and project references. Support packing required project assets while allowing managed Asset Library references. Define schema versions, checksums, migrations, atomic saves, and recovery snapshots before relying on it for user projects.

Existing file import/export workflows remain in scope. `.blend` import compatibility must not make the native `.nexus` save/open path depend on Blender; its standalone reader or migration route needs separate feasibility work.

## 3ds Max workflow and viewport requirements

- Provide a dedicated, horizontal-tab command panel; a collapsible Scene Explorer; a compact modeling toolbar; and dockable/resizable Alice and utility areas.
- Keep familiar Create, Modify, Hierarchy, Motion, Display, and Utilities command tabs.
- Support primitive and architectural creation, Editable Poly-style vertex/edge/border/polygon/element editing, modifier stack workflows, numeric transforms, pivot/origin controls, snapping/alignment, materials/UVs, rigging, and animation.
- Provide explicit one-, two-, three-, and four-viewport layouts. Preserve each viewport's orientation, navigation, shading, grid, and overlay state when switching layouts or maximizing/restoring a viewport.
- Use Max-familiar terminology and interaction where it helps migration, while keeping all operations native to Aurora.

These are acceptance requirements for Aurora's own UI and modeling engine, not a Blender workspace preset.

## Foundation architecture

1. **Aurora project and scene core:** stable object/component IDs, hierarchy, metric units, mesh/curve/material/image/UV data, rigs, and explicit versioned serialization.
2. **Operation and recovery service:** typed validated commands, undo/redo transactions, checkpoints, cancellation, protection rules, and results shared by UI tools and Alice.
3. **Viewport and modeling engine:** selection, independent view state, mesh display/editing, transformations, snapping, materials, and the first modeling operators.
4. **Aurora UI shell:** dockable/resizable panels, horizontal Create/Modify/Hierarchy/Motion/Display/Utilities tabs, Scene Explorer, Alice, compact left toolbar, status area, and selectable one-, two-, three-, and four-viewport layouts.
5. **Feature services and adapters:** provider/authentication, memory, GitHub, assets, import/export, OpenSim, Live Mesh, scripting, avatar/animation, recovery, and updates consume Aurora APIs rather than host APIs.

## First standalone acceptance slice

On a clean Windows machine with no Blender installation or Blender runtime files:

- Launch Aurora Nexus with Aurora branding and the 3ds Max-inspired default workspace.
- Create a project, add/select/transform/edit a mesh, and switch among one-, two-, three-, and four-viewport layouts with independent view controls.
- Use undo/redo and a recovery checkpoint.
- Save and reopen a `.nexus` project with geometry, hierarchy, and a traditional diffuse material intact.
- Verify the app process does not load Blender libraries or call Blender APIs.

## Feature-parity acceptance

- Universal Model Import still accepts `.blend` and the other existing supported formats. `.blend` import is implemented as a standalone parser/converter or another validated Blender-free route; launching Blender or linking its runtime is not an acceptable fallback.
- The 3ds Max-inspired creation, editing, rigging, import/export, and one-to-four viewport workflows are documented and individually validated before a feature is considered migrated.

## Migration rules

- Keep the current application as a behavioral and format reference during migration.
- Do not remove a feature until its Aurora-native replacement reaches documented feature parity.
- Preserve supported import/export capabilities through independently validated adapters.
- Review third-party dependencies and licenses before adopting or porting implementation code.
- Validate with local/synthetic data first; live authentication and virtual-world operations remain separately authorized.
- Avoid paid hosted compilation during foundation design. Do not dispatch Actions, compile, package, or install without the relevant authorization.

## Open technical decisions

- Run and visually inspect the initial Qt desktop shell on the target laptop before treating the UI stack as validated; renderer performance and packaging remain open.
- Define the `.nexus` container internals and project asset-packing rules.
- Design and validate the Blender-free `.blend` import/conversion path; this is a required feature, not an optional compatibility decision.
- Confirm the exact Aurora Nexus Live Mesh sender interface against the Viewer protocol; change the Viewer only if its current receiver requires it.
- Confirm the first-release operating-system support target.

## UI and viewport implementation - source complete, runtime proof pending

The first desktop shell is implemented in `aurora_standalone/qt_app.py` using PySide6 Essentials 6.12.1, Qt Widgets docks/tabs, and a QWidget/QPainter canvas over the renderer-independent `viewport_render.py` projection layer. Launch source with `python -m aurora_standalone` after installing `requirements-standalone-ui.txt`. The shell has a dark Aurora Midnight palette, a left Scene Explorer, dockable right Command Panel with six horizontal tabs, a separate Alice dock, one-to-four view controls, per-view grid/shading/orbit/zoom/pan state, scene selection, primitive creation, numeric transforms, face inset/extrusion, hierarchy links, undo/redo, `.nexus` read/write, importer dispatch, and OBJ/STL export.

This is an initial functional shell, not a finished modeling studio. A local PySide6 6.12.1 environment outside the repository launched it successfully. Visual inspection confirmed the Aurora Midnight window, command tabs, Explorer and Alice docks, perspective grid, object rendering and creation, the Single and Quad controls, active viewport maximization, and live creation of a text mesh using a font selected from the user's font folder. At the default 2 cm text height the mesh was too small to see from the startup camera distance; larger dimensions plus Frame All made it visible. The source now frames the first created object in an empty scene and scales Frame All down to centimeter-sized geometry, but this adjustment still needs a restarted GUI check. The temporary visual-test meshes were undone. Focused Qt offscreen validation has also generated and validated extruded text geometry, and checked inch/centimeter input conversions. Restore after maximize, two-/three-view layouts, navigation, component edits, import, and `.nexus` save/reopen have not yet been exercised in the GUI. The QWidget canvas uses CPU-side QPainter rendering and has not been performance-tested or packaged. Text is baked into editable mesh geometry; changing its wording/font afterward requires rebuilding it, and the original font file is not embedded. Display units are stored in `.nexus` project metadata and in the local preference for new projects; scene coordinates remain meters, and older projects without the optional unit field open in meters. The shell does not yet render image textures or provide transform gizmos, vertex/edge editing, or modifier stacks. Embedded project assets up to a 512 MiB combined working set are now read and verified on open and passed back into `.nexus` saves; larger embedded asset sets remain read-only to cap memory use. This asset-bearing edit/save path is implemented in source but still needs a dedicated round-trip validation. Motion and standalone Alice are clearly marked as not migrated; the existing ChatGPT authentication and Alice services remain in the current application and are not called by this shell.

The UI dependency is pinned to the PySide6 Essentials wheel `6.12.1`, which provides the Qt modules used here without the separate Qt Addons bundle. Qt 6.12 documents Windows 10 1809+ and Windows 11 x64 configurations and is its last release line supporting Windows 10. See [Qt for Windows](https://doc.qt.io/qtforpython-6/overviews/qtdoc-windows.html), [PySide6 Essentials on PyPI](https://pypi.org/project/PySide6-Essentials/), and the [Qt for Python licensing overview](https://doc.qt.io/qtforpython-6/). Distribution must include applicable Qt/PySide LGPL/GPL notices and satisfy the selected license obligations; dynamic linking and a complete license audit are required before packaging.

## Current implementation status — 2026-12-16

Work is being developed on the separate `Nexus-Development` branch. The existing Blender application on `main` remains the behavior and feature reference; this prototype does not replace it or change the preview packaging route.

| Area | State | Evidence / limits |
|---|---|---|
| `.nexus` container foundation | Implemented in source | `aurora_standalone/project_format.py` writes one ZIP64 file with versioned manifest, scene JSON, content-addressed assets, size and SHA-256 checks, atomic replacement, safe archive-member validation, and no extraction on open. `scene_project.py` connects typed Aurora scenes and independent viewport state to the container and validates packed texture references. It is a prototype schema, not yet a migration-stable public format. |
| Aurora-owned scene data | Implemented in source | `aurora_standalone/scene.py` models stable object/material IDs, polygon meshes, per-face-corner UV maps, metric dimensions, transforms, parenting, persisted Object/Vertex/Edge/Face selection, protected-component metadata, and traditional diffuse/bump/normal/specular/alpha map references. It currently supports box/plane/cylinder/cone/torus/capsule/UV-sphere creation, transforms, independent object duplication, guarded object deletion, vertex movement, planar UV projection, UV scale/rotation/offset, diffuse color and texture-map assignment, and single-polygon inset/extrusion. Inset currently rejects concave faces; sphere, torus and capsule generation have memory safety ceilings, with no general mesh polygon limit. This is not a production modeling engine. |
| Operation and recovery service | Implemented in source (initial core) | `aurora_standalone/operations.py` provides a bounded allowlist, trusted application-registered handlers, parameter validation, generation checks, synchronous batches with cancellation, rollback, undo/redo, checksummed recovery snapshots, and component protection enforced against handler changes. Scene edits are confined to the engine's owner thread. |
| `.blend` compatibility | Partially implemented | `aurora_standalone/blend_io.py` uses a vendored, attributed Blender SDNA reader after bounded block/SDNA validation. It imports stored polygon meshes, object names/transforms, mesh-object parent links, and the first UV layer from tested Blender 2.6–4.5 files, including gzip-compressed files; it handles both legacy `MVert`/`MLoop`/`MPoly` arrays and modern `CustomData` mesh layers without launching or linking Blender. It does not evaluate modifiers or import materials/textures, additional UV layers, curves, armatures, animation, linked libraries, or collection state. The source test corpus contains 2,207 `.blend` fixtures: 1,733 Zstandard-compressed, 172 gzip-compressed, and 302 uncompressed. `zstandard==0.26.0` is now pinned in the standalone dependency list to cover compressed files; it has not been installed in this environment or validated through the bundled runtime. Blender 5's versioned header and very old pre-2.5 big-endian files remain unsupported by the mesh converter. |
| Maya ASCII mesh import | Partially implemented | `maya_ascii_io.py` uses the GPL-3.0-or-later Maya Scene IO parser/model subset vendored with provenance and license, without its Blender scene builder, MEL execution, or `.mb` parser. It imports stored polygon geometry, transforms, rotation order, pivots/shear, joint orientation, and the first UV set; coordinates are converted from Maya units/Y-up to meters/Z-up. It rejects damaged or empty polygon meshes and bounds source size and per-mesh geometry. Maya references, materials, textures, skin weights, curves, animation, cameras/lights, hierarchy preservation, and Maya binary files are unsupported. Synthetic source tests pass; real Maya-generated fixture/runtime compatibility remains unverified. |
| UI shell, viewport and modeling engine | Implemented in source; limited local runtime and visual smoke check | `qt_app.py` supplies the initial PySide6 dock/tab shell and QPainter viewport, connected to the scene/operation/project services. Startup, primitive creation/rendering, actual font selection and text-mesh creation, Single, Quad and active viewport maximization were visually inspected. Restore, 2-/3-view, navigation, import, save/reopen and detailed editing remain unverified in the GUI. `viewport.py` persists four view states; `viewport_render.py` projects transformed polygons, grid and selection geometry and supports object/face picking. GPU rendering, texture display, transform gizmos, vertex/edge editing, modifier stacks, scalable high-detail performance, standalone Alice and Motion remain incomplete. |
| Font import and 3D text | Implemented in source; focused Qt offscreen validation passed | The Create tab accepts user-selected `.ttf`/`.otf` files and converts text outlines to extruded, editable scene mesh through Qt font outlines, Mapbox Earcut, and the validated custom-mesh operation. A local Arial check created a 2,310-vertex / 3,437-face “Aurora Nexus” mesh and passed scene validation. The font is not embedded and text is no longer parametric after creation; uncommon/degenerate glyph contours still need broader font testing. |
| Display units | Implemented in source; focused Qt offscreen and GUI control inspection passed | The viewport header offers meters, centimeters, and inches. Primitive size, position, face edit distances and text height/depth fields convert for display/input while scene coordinates remain meters. The choice is saved in `.nexus` project metadata and local QSettings; older project files lacking this optional field default to meters. A GUI text creation used centimeters and showed the converted value. |
| Import/export migration and feature parity | Partially implemented | The standalone dispatcher routes `.blend`, `.dae`, `.gltf`, `.glb`, `.ma`, `.obj`, `.stl`, and `.3ds` to bounded mesh readers. `collada_io.py` imports COLLADA 1.4.0/1.4.1 triangles, polylist and polygons, first texture-coordinate sets, unit scaling, axis conversion, and nested translate/rotate/scale/matrix node transforms; transforms are baked into vertices and hierarchy/materials/skinning/animation/cameras/lights are omitted. `gltf_io.py` imports glTF 2.0 JSON and GLB triangle/strip/fan primitives, UV0, local and embedded buffers, node instances and TRS/matrix transforms; hierarchy is flattened and materials, textures, skins, animation, cameras, lights, morph targets, sparse accessors and required extensions are not imported. It passes a repository `.gltf` fixture and a synthetic GLB fixture; broader extension coverage is not established. `obj_io.py` imports polygon groups with positive/negative OBJ indices and per-corner UVs, reads local MTL diffuse colors, transparency and traditional diffuse/bump/normal/specular/alpha texture references, and returns verified texture bytes for `.nexus` embedding. MTL/texture reads are bounded to the selected OBJ folder and reject path escapes. Its exporter still writes geometry/UVs only, atomically, for unparented objects; normals, hierarchy and line/point primitives are omitted. The new MTL import path has source syntax validation only; controlled fixtures and UI round-trip remain pending. `stl_io.py` handles bounded ASCII and binary triangle meshes, recalculates normals, and writes transformed binary STL atomically; STL has no materials or UVs. `three_ds_io.py` reads bounded 3DS chunks and imports named triangle meshes and UVs with master scale; material assignments, smoothing groups, animation, cameras and lights remain unsupported. The dispatcher is connected to the standalone Import Model UI; interactive imports remain unverified. Other existing Aurora importer implementations remain in the current Blender-based application and have not been ported. |
| Live Mesh | Not started | Protocol and sender licensing review is still required; no Viewer or grid operation was made. |
| Local validation | Source-validated | Standard-library `unittest` coverage includes the `.nexus` container, scene/UV model, synthetic and repository OBJ/STL fixtures, synthetic 3DS chunks and repository 3DS cube/trireme fixtures, synthetic Maya ASCII mesh/UV import and malformed-mesh rejection, viewport projection/picking in all four saved directions, operation validation/rollback/undo/redo, protected components, recovery serialization, viewport layout persistence, block-header inspection, and standalone mesh import from a real Blender 4.5 `.blend` fixture (including gzip). This does not validate GUI drawing, a GPU renderer, broad `.blend` compatibility, migration compatibility, full 3DS scene fidelity, performance or a release build. |

The standalone core is still a proof of concept. It snapshots the current scene for transactional rollback and is not optimized for large production scenes. Durable recovery currently writes an explicit checkpoint file; automatic crash snapshots, retention scheduling, project timelines, UI integration, and long-running responsive task scheduling remain unimplemented. Qt Widgets plus an Aurora-owned OpenGL viewport is the recommended Windows UI/rendering proof stack; local Qt/MSVC/CMake tooling is absent and no installation or runtime proof has been done. Continue with a small viewport vertical slice and confirm driver behavior before locking that stack. Do not promise feature parity until each existing workflow is migrated and validated.
