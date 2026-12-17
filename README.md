# Aurora Nexus

<p align="center">
  <img src="build_files/aurora/branding/AN_Emblem.png" alt="Aurora Nexus emblem" width="150">
</p>
<p align="center">
  <img src="build_files/aurora/branding/AN_Logo.png" alt="Aurora Nexus — Imagine it. Create it. Bring it to life." width="520">
</p>

**Imagine it. Create it. Bring it to life.**

Aurora Nexus is an AI-assisted 3D creation studio in development by **Aurora Systems** for virtual-world creators, builders, merchants, and artists.

## Standalone direction

Aurora Nexus is being redesigned as a **standalone application**. The target application owns its interface, scene and project data, viewport, modeling tools, and native `.nexus` project format. It must run without installing, bundling, linking, or calling Blender.

The repository's `Nexus-Development` branch contains the standalone prototype. The legacy application on `main` remains a temporary feature and behavior reference during migration; it is not the runtime for the standalone app.

## Current progress

The standalone foundation is a functional technical prototype, not a feature-complete release. The current source includes:

- A PySide6 desktop shell with Aurora Midnight styling, File/Edit/View/Help menus, shared New/Open/Save/Save As actions with standard shortcuts, persistent Open Recent and last-used project folders, and a copyable About view. It also has a resizable Scene Explorer and command panel, a dockable Alice area, a Quick Access bar below the menus, and one-to-four viewport layouts. Command tabs scroll within the dock so long forms no longer force it above 1,000 pixels; its 220-pixel minimum and resized width are retained.
- A right-side command panel with Create, Modify, UV / Materials, Hierarchy, Motion, Display and Utilities tabs. Modify sections can collapse independently; right-clicking a scene object or a picked viewport object offers editable component modes, UV access, selection-set creation, rename, duplicate and delete.
- Basic viewport workflows include Shift-add/toggle selection, projected-bounds marquee selection, Frame Selected, and persistent hide/isolate visibility controls in Scene Explorer and Display. Select, Move, Rotate, and Scale are available in the left toolbar and Quick Access bar. Move has view-plane and local-axis handles with optional meter-grid snapping; Rotate has projected local-axis rings; Scale has local-axis and uniform handles. Dragging previews the actual scene transform continuously and records one validated, undoable operation on release; Escape cancels the preview.
- An Aurora-owned GLSL/OpenGL viewport with per-view navigation state, selection, primitive creation, numeric transforms, and editable mesh operations including bridge, boundary extrusion, edge subdivision with UV interpolation, quad loop cuts, polygon knife cuts, concave polygon triangulation, a dockable UV editor with a diffuse image preview, per-corner dragging, and selected-face transforms, plus vertex merge, shell, and segmented bevel. Selected-edge bevel supports non-touching edges on closed convex manifold meshes with UV/material propagation. Create includes editable UV-mapped line tube geometry. The Modify panel has a persistent, undoable Mirror / Bevel / Shell / Catmull-Clark modifier stack; evaluated geometry appears in the viewport, COLLADA/OBJ/STL exports, and Live Mesh snapshots. Subdivision preserves per-face UV seams and material IDs and is bounded to three levels and 500,000 elements.
- A versioned `.nexus` project container with scene data, packed assets, integrity checks, and atomic saves.
- Initial modeling operations, including seam-aware UV island selection/packing and closed-manifold mesh union, difference, and intersection; undo/redo transactions, protected components, and explicit recovery checkpoints.
- Early Blender-free import readers for formats including `.blend`, `.dae`, `.gltf`/`.glb`, `.ma`, `.obj`, `.stl`, and `.3ds`. Static COLLADA 1.4.1 export is available for manual upload through a compatible OpenSim viewer. Assigned diffuse textures are written beside the DAE as referenced sidecars; keep those image files with it. Aurora does not upload them directly to a grid, and viewer acceptance still depends on mesh, LOD, physics and grid rules. See the foundation report for format limits and test results.
- Traditional diffuse, bump/normal, and specular map data in the scene model. The dockable UV editor displays and edits UV corners, expands mesh-face seeds across seam-connected UV islands, and shelf-packs selected islands into the 0–1 tile with configurable padding. Texture-backed preview and full material workflows remain incomplete.
- User-selected TrueType/OpenType font extrusion into editable mesh geometry.
- Cloth workflows include a subdivided, UV-mapped sheet generator, bounded undoable mass-spring drape for meshes, vertex pinning, gravity/floor handling, and embedded Cotton, Denim, Canvas, Silk, Wool, and Linen diffuse weave presets. The initial solver is a one-shot CPU bake without timeline playback, self-collision, wind, or collision objects.
- An opt-in local Live Mesh sender for the Aurora Viewer, including static mesh updates, up to 32 per-face diffuse material surfaces per object, and bounded embedded diffuse images. Viewer interoperability remains unverified; rigged mesh and other classic map types are not yet sent.

The 179-test suite passes completely in the isolated PySide6 UI environment. File workflow regressions cover shared shortcut actions, recent-project persistence/deduplication, last-used folder selection, missing-file handling, and recent-project save/open. The About regression checks development/build metadata, local license content, and copyable application details. New UI wiring checks cover command tabs, Scene Explorer context actions, and Editable Poly entry; new gizmo checks cover live preview, Move/Rotate/Scale commits, and rotation undo/redo; a session test covers window, dock, tab, tool, unit, and viewport restoration; an operation test covers active UV-map selection and undo. Boolean coverage uses Manifold3D; multi-segment bevel coverage checks closed topology on the box, sphere, cylinder, cone, and capsule, UV face counts, curvature samples, invalid-input rejection, torus rejection, and undo. Qt tests verify embedded diffuse-image decoding, cache reuse, missing-image reporting, UV-canvas drawing, and the preview toggle. Base-Python runs skip cases requiring optional Manifold3D, Qt, or Zstandard dependencies. Visual desktop review of the latest tools remains outstanding. The UV Editor previews the active object's embedded diffuse image behind UVs, with a 16-megapixel decode cap; the GPU viewport now previews diffuse images on assigned faces when OpenGL is available, using active-face UV coordinates, a 16-megapixel per-image cap and a 128 MiB cache. The CPU fallback continues to show material colors only. Per-face classic materials and diffuse image assignment are implemented in the scene model and COLLADA import/export. The Live Mesh snapshot builder now emits separate surfaces for per-face material assignments and embeds bounded diffuse RGBA images according to the inspected Viewer receiver schema; source tests cover surface splitting, texture indices, and missing-image errors, but no Viewer connection has been run. The CPU fallback still shows diffuse colors. Boolean operations require closed oriented manifold inputs, carry UV channels through the result, retain the target material, and keep the cutter unless deletion is selected. Boolean results still retain only the target object material and do not transfer source face assignments. Multi-segment all-edge bevel remains destructive and applies to supported convex closed meshes. Selective-edge bevel is destructive, supports non-touching edges on closed convex manifold meshes, and rejects overlapping or unsupported concave selections. The 80-step undo history now stores losslessly compressed snapshots; a 20,000-triangle move check used 0.60 MiB for both retained snapshots versus 2.38 MiB as uncompressed JSON, with a 0.29-second total operation sample. This is one local sample, not a performance guarantee. UV packing uses a basic uniform-scale shelf algorithm with optional quarter-turn rotation and island bounding boxes; it does not perform arbitrary-angle rotation or advanced overlap optimization. An earlier local Windows prototype executable launched and rendered a small mesh through OpenGL, and its shell was visually checked in one-, two-, three-, and four-viewport layouts. That executable predates the recent modeling tools and is not current for them. These checks do not establish production performance, full project round-trip reliability, feature parity, or compatibility across machines and graphics drivers. A fresh local one-folder test executable is available at `C:\src\Aurora-Nexus-Standalone-Test-Build-20261217-PanelResizeFinal\AuroraNexus\AuroraNexus.exe`; it was packaged successfully but has not been launched for GUI review.

The standalone DAE reader now supports large static meshes and COLLADA triangles, polygons, triangle fans and strips. A 443.6 MiB Copperwind manor imported 4.35 million vertices and 1.45 million faces in 67.3 seconds; CPU viewport-buffer preparation took 16.6 seconds. Aurora exported it to a temporary 269.6 MiB DAE and re-imported it with identical object and geometry counts in 127 seconds total. This is an Aurora reader/writer round-trip, not viewer upload verification. Diffuse texture sidecar generation and COLLADA bindings have source-level regression coverage, but viewer parsing, texture resolution, OpenSim upload, rigged/fitted export, and LOD/physics generation remain unvalidated.

## Artwork

The owner-provided artwork in `build_files/aurora/branding` is canonical:

- `AN_Emblem.png` — application, window, and interface icon.
- `AN_Logo.png` — full wordmark and tagline for startup and larger presentations.
- `AN_Logo.jpg` — alternate supplied copy.

The application uses the emblem for its icon and the full logo for its startup screen. See [AURORA_BRANDING.md](AURORA_BRANDING.md).

## Run the standalone shell from source

Use Python 3.11 in an isolated environment. From the repository root:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-standalone-ui.txt
.\.venv\Scripts\python.exe -m aurora_standalone
```

The UI dependencies are pinned. For a local one-folder Windows test build, see [build_files/standalone/build-standalone.ps1](build_files/standalone/build-standalone.ps1). That script builds a test executable; it does not produce a signed installer or release.

## Work still underway

The standalone app does not yet replace the legacy application. Major work remains on Alice and authentication, Motion and animation, traditional material editing beyond diffuse assignment, complete import/export parity, avatar/clothing workflows, automatic recovery, shared group-pivot transforms, and production-scale scene performance. Many implemented operations and import paths still need interactive runtime validation.

The native project format is an evolving prototype schema. The standalone Blender-file reader imports a limited subset of stored mesh data; it does not evaluate Blender modifiers or provide general Blender feature compatibility. No Blender runtime is used by the standalone reader.

See [AURORA_STANDALONE_FOUNDATION.md](AURORA_STANDALONE_FOUNDATION.md) for architecture, verified behavior, constraints, and migration requirements. Other project documents:

- [Branding and artwork](AURORA_BRANDING.md)
- [Alice live-creation roadmap](ALICE_LIVE_CREATION_ENGINE.md)
- [Avatar, clothing, and animation roadmap](AURORA_AVATAR_STUDIO.md)
- [Universal model import](AURORA_UNIVERSAL_IMPORT.md)
- [Updater design](AURORA_UPDATER.md)
- [Aurora Viewer Live Mesh requirements](AURORA_LIVE_MESH.md)

## Project and licensing

Development of the standalone prototype is on `Nexus-Development`. Existing features should remain in the legacy application until their standalone replacements are implemented and validated. See [the development branch](https://github.com/badwolf5213/Aurora-Nexus/tree/Nexus-Development) for current source.

This repository includes code inherited from Blender as well as Aurora-specific work and third-party components. Preserve existing notices and follow the applicable license for each part; consult the repository license files and [Blender's licensing information](https://www.blender.org/about/license/). Aurora Nexus is an independent project, not an official Blender Foundation product.

---

**Aurora Nexus | Developed by Aurora Systems**
