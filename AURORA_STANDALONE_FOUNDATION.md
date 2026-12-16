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

- Prove the UI and viewport stack on the target laptop before locking dependencies; current recommendation is recorded below.
- Define the `.nexus` container internals and project asset-packing rules.
- Design and validate the Blender-free `.blend` import/conversion path; this is a required feature, not an optional compatibility decision.
- Confirm the exact Aurora Nexus Live Mesh sender interface against the Viewer protocol; change the Viewer only if its current receiver requires it.
- Confirm the first-release operating-system support target.

## UI and viewport technology decision — recommendation, proof still required

Use **C++ with Qt Widgets for the desktop shell** and an **Aurora-owned viewport renderer behind a narrow backend interface**. Use `QMainWindow`/dock widgets for the resizable 3ds Max-style command panel, Scene Explorer, and Alice; use a horizontal tab bar inside the command dock. Use distinct OpenGL widget areas for the one-to-four viewports, with each viewport holding its own camera, shading, grid, and overlay state. The scene model, operation engine, file formats, and modeling algorithms stay independent of Qt and OpenGL so either layer can be replaced without changing project data.

Qt 6.12 is a reasonable first pinned candidate because it is an LTS release with documented Windows 10 1809+ and Windows 11 x64 support using MSVC 2022, and the current Qt release table lists standard support through 2031-09-30. Qt's `QMainWindow` supplies menus, toolbars, status bar, and dock areas; `QOpenGLWidget` is designed for integrated rendering and can be used for separate viewports, provided the widgets use compatible OpenGL formats. Sources: [Qt Windows configurations](https://doc.qt.io/qt-6/windows.html), [Qt release support table](https://doc.qt.io/qt-6/qt-releases.html), [Qt main-window classes](https://doc.qt.io/qt-6/mainwindow.html), and [QOpenGLWidget](https://doc.qt.io/qt-6/qopenglwidget.html).

The no-cost Qt open-source route is compatible with Aurora's open-source application, but distribution must include the exact Qt license notices and corresponding Qt source, preserve users' rights to replace/relink Qt libraries, and pass a per-module/third-party license audit. Dynamic linking is the sensible deployment choice. Do not add modules until their license is checked; the Qt licensing list identifies some modules as GPL-only, and Qt's own documentation recommends tracking third-party component licenses. See [Qt's LGPL/GPL obligations](https://www.qt.io/development/open-source-lgpl-obligations) and [Qt module licensing](https://doc.qt.io/qt-6/licensing.html).

This is a technology recommendation, not a validated implementation. Qt's Windows OpenGL path uses the system's OpenGL implementation; Qt 6 does not provide the old ANGLE fallback for `QOpenGLWidget`. The laptop has AMD Radeon 780M and NVIDIA GeForce RTX 5050 Laptop graphics, but no OpenGL-context probe has been run. The vertical proof must check startup and context creation on both available adapters, test high-DPI behavior, and confirm four independent viewport state. Do not install Qt or a compiler just to perform this design pass. Until that proof succeeds, keep the renderer backend abstract and the selection reversible.

## Current implementation status — 2026-12-16

Work is being developed on the separate `Nexus-Development` branch. The existing Blender application on `main` remains the behavior and feature reference; this prototype does not replace it or change the preview packaging route.

| Area | State | Evidence / limits |
|---|---|---|
| `.nexus` container foundation | Implemented in source | `aurora_standalone/project_format.py` writes one ZIP64 file with versioned manifest, scene JSON, content-addressed assets, size and SHA-256 checks, atomic replacement, safe archive-member validation, and no extraction on open. `scene_project.py` connects typed Aurora scenes and independent viewport state to the container and validates packed texture references. It is a prototype schema, not yet a migration-stable public format. |
| Aurora-owned scene data | Implemented in source | `aurora_standalone/scene.py` models stable object/material IDs, polygon meshes, per-face-corner UV maps, metric dimensions, transforms, parenting, persisted Object/Vertex/Edge/Face selection, protected-component metadata, and traditional diffuse/bump/normal/specular/alpha map references. It currently supports box/plane/cylinder/cone/torus/capsule/UV-sphere creation, transforms, independent object duplication, guarded object deletion, vertex movement, planar UV projection, UV scale/rotation/offset, diffuse color and texture-map assignment, and single-polygon inset/extrusion. Inset currently rejects concave faces; sphere, torus and capsule generation have memory safety ceilings, with no general mesh polygon limit. This is not a production modeling engine. |
| Operation and recovery service | Implemented in source (initial core) | `aurora_standalone/operations.py` provides a bounded allowlist, trusted application-registered handlers, parameter validation, generation checks, synchronous batches with cancellation, rollback, undo/redo, checksummed recovery snapshots, and component protection enforced against handler changes. Scene edits are confined to the engine's owner thread. |
| `.blend` compatibility | Partially implemented | `aurora_standalone/blend_io.py` uses a vendored, attributed Blender SDNA reader after bounded block/SDNA validation. It imports stored polygon meshes, object names/transforms, mesh-object parent links, and the first UV layer from tested Blender 2.6–4.5 files, including gzip-compressed files; it handles both legacy `MVert`/`MLoop`/`MPoly` arrays and modern `CustomData` mesh layers without launching or linking Blender. It does not evaluate modifiers or import materials/textures, additional UV layers, curves, armatures, animation, linked libraries, or collection state. The source test corpus contains 2,207 `.blend` fixtures: 1,733 Zstandard-compressed, 172 gzip-compressed, and 302 uncompressed. Zstandard support is optional and requires the separately packaged `zstandard` decoder, which is not installed in the current development environment. Blender 5's versioned header and very old pre-2.5 big-endian files remain unsupported by the mesh converter. |
| Maya ASCII mesh import | Partially implemented | `maya_ascii_io.py` uses the GPL-3.0-or-later Maya Scene IO parser/model subset vendored with provenance and license, without its Blender scene builder, MEL execution, or `.mb` parser. It imports stored polygon geometry, transforms, rotation order, pivots/shear, joint orientation, and the first UV set; coordinates are converted from Maya units/Y-up to meters/Z-up. It rejects damaged or empty polygon meshes and bounds source size and per-mesh geometry. Maya references, materials, textures, skin weights, curves, animation, cameras/lights, hierarchy preservation, and Maya binary files are unsupported. Synthetic source tests pass; real Maya-generated fixture/runtime compatibility remains unverified. |
| UI shell, viewport and modeling engine | Partially implemented | `viewport.py` stores four independent view states, one-to-four visible layouts, active/maximized view and restore behavior; `.nexus` typed scene files preserve it. `viewport_render.py` now projects transformed scene polygons into top/front/left/perspective frames, emits grid/selection geometry, shades from traditional diffuse color, and provides screen-space object picking. It is renderer-independent geometry for a future desktop canvas; no GUI drawing backend, real-time GPU renderer, texture display, or interactive navigation controller exists or has been runtime-tested. |
| Import/export migration and feature parity | Partially implemented | The standalone dispatcher routes `.blend`, `.dae`, `.gltf`, `.glb`, `.ma`, `.obj`, `.stl`, and `.3ds` to bounded mesh readers. `collada_io.py` imports COLLADA 1.4.0/1.4.1 triangles, polylist and polygons, first texture-coordinate sets, unit scaling, axis conversion, and nested translate/rotate/scale/matrix node transforms; transforms are baked into vertices and hierarchy/materials/skinning/animation/cameras/lights are omitted. `gltf_io.py` imports glTF 2.0 JSON and GLB triangle/strip/fan primitives, UV0, local and embedded buffers, node instances and TRS/matrix transforms; hierarchy is flattened and materials, textures, skins, animation, cameras, lights, morph targets, sparse accessors and required extensions are not imported. It passes a repository `.gltf` fixture and a synthetic GLB fixture; broader extension coverage is not established. `obj_io.py` imports polygon groups with positive/negative OBJ indices and per-corner UVs, and exports selected unparented geometry atomically with object transforms applied; it omits MTL/materials, normals, hierarchy and line/point primitives. `stl_io.py` handles bounded ASCII and binary triangle meshes, recalculates normals, and writes transformed binary STL atomically; STL has no materials or UVs. `three_ds_io.py` reads bounded 3DS chunks and imports named triangle meshes and UVs with master scale; material assignments, smoothing groups, animation, cameras and lights remain unsupported. These routines are not yet connected to an application UI. Other existing Aurora importer implementations remain in the current Blender-based application and have not been ported. |
| Live Mesh | Not started | Protocol and sender licensing review is still required; no Viewer or grid operation was made. |
| Local validation | Source-validated | Standard-library `unittest` coverage includes the `.nexus` container, scene/UV model, synthetic and repository OBJ/STL fixtures, synthetic 3DS chunks and repository 3DS cube/trireme fixtures, synthetic Maya ASCII mesh/UV import and malformed-mesh rejection, viewport projection/picking in all four saved directions, operation validation/rollback/undo/redo, protected components, recovery serialization, viewport layout persistence, block-header inspection, and standalone mesh import from a real Blender 4.5 `.blend` fixture (including gzip). This does not validate GUI drawing, a GPU renderer, broad `.blend` compatibility, migration compatibility, full 3DS scene fidelity, performance or a release build. |

The standalone core is still a proof of concept. It snapshots the current scene for transactional rollback and is not optimized for large production scenes. Durable recovery currently writes an explicit checkpoint file; automatic crash snapshots, retention scheduling, project timelines, UI integration, and long-running responsive task scheduling remain unimplemented. Qt Widgets plus an Aurora-owned OpenGL viewport is the recommended Windows UI/rendering proof stack; local Qt/MSVC/CMake tooling is absent and no installation or runtime proof has been done. Continue with a small viewport vertical slice and confirm driver behavior before locking that stack. Do not promise feature parity until each existing workflow is migrated and validated.
