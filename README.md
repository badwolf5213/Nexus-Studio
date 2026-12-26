# Nexus Studio 


<p align="center">
  <img src="build_files/nexus_studio/branding/Nexus_Emblem_Clean.png" alt="Nexus Studio emblem" width="150">
</p>
<p align="center">
  <img src="build_files/nexus_studio/branding/Nexus_Banner.png" alt="Nexus Studio — Imagine it. Create it. Bring it to life." width="520">
</p>

**Imagine it. Create it. Bring it to life.**

Nexus Studio is an AI-assisted 3D creation studio in development by **Aurora Systems** for virtual-world creators, builders, merchants, and artists.

## Standalone direction

Nexus Studio is being redesigned as a **standalone application**. The target application owns its interface, scene and project data, viewport, modeling tools, and native `.nexus` project format. It must run without installing, bundling, linking, or calling Blender.

`Nexus-Development` is the only branch, and it contains the standalone prototype. The legacy Blender-based application is kept in its history (last state: commit `d1292646`) as a feature and behavior reference during migration; it is not the runtime for the standalone app.

## Current progress

See [ROADMAP.md](ROADMAP.md) for the order of work and [NEXT_STEPS.md](NEXT_STEPS.md) for details.

Added in the most recent work (December 22-24, 2026):

- **Shapes** in the Create tab: draw a Line, Rectangle, Circle, Arc, Ellipse, Polygon, Star, Helix (a spiral) or Text in the views. **Edit Points** shows the points and green curve handles to drag.
- **Extrude** for lines: drag an arrow to turn a line into a model. The line stays editable, and **Convert to Editable Poly** makes it an ordinary model.
- **Attach** for lines: click a closed line inside another one to make a hole, such as a window frame.
- **Lathe** for lines: spin half an outline around an axis to make a vase, glass or ring.
- **Sweep** for lines: run a shape along a line to make pipes, railings, frames and trim. Use a ready-made shape or one you drew.
- **Loft** for lines: stretch a surface over several drawn shapes along a path, for vases, sleeves, car parts and twisted columns.
- **Mirror and Symmetry**: flip objects or make flipped copies, or edit one half of a model while the other half follows.
- **Array**: make a row, grid or circle of copies at once, or put copies along a line you drew. With Rise a row becomes stairs.
- **Modifier list**: click through the modifiers of an object, turn them on or off, drag them into another order, rename, copy or collapse them.
- **Noise**: make ground, rocks and old wood uneven by dragging squares.
- **FFD**: put a cage around a model and drag its points to push the model into another form.
- **Edit Poly**: edit points and polygons on top of other modifiers, and still change the size, line or modifiers below.
- **Unwrap**: lay a model flat for its texture with one click, or mark seams yourself. **Relax** evens out stretched parts and **Stitch** joins two pieces.
- **AO Map**: one click makes a picture of the soft shadows in corners and folds, to save or to put on the model.
- **Lights**: place an Omni, Spot or Direct light and drag it to where it should shine. **Paint Light** puts its glow and shadows into the picture of a model, so they stay with it in-world.
- **Walls, Doors and Windows**: click the corners of a room, then click doors and windows onto the walls. The openings cut themselves and follow when you move or resize a door.
- **Stairs and Railings**: drag out straight, L-shaped, U-shaped or spiral stairs, and put railings on them or along a line you draw.
- **Roofs**: click a room to put a gable, hip, shed or flat roof on it. The roof follows when the room changes.
- **FBX**: open and save FBX files for 3ds Max, Maya, Blender and Unity, with pictures, groups, skeletons, weights and bone animation.
- **LOD and Physics**: one click makes the simpler models for far away and the shape avatars bump into, estimates the land impact, and exports all files for the Viewer.
- **Cut**: click spots on a model to cut across as many polygons as you like, or cut a window out of one.
- **Swift Loop**: point at a model to see a new loop of edges, and click to add it. **Loop Tools** make a row of edges straight, round or evenly spaced.
- **Turn, Split and Create**: turn an edge the other way, open a model along edges, and click corners to make a missing polygon.
- **Paint**: shape a model with a round brush that pulls, pushes, smooths or puts back.
- **Freeze and layers**: lock finished objects so clicks go past them, and sort objects into layers to show, hide or freeze together.
- **Reference Pictures**: put photos or drawings behind the model in each view, drag, size and turn them, and set their true size with two clicks.
- **Weld** for lines: drag the end of one line onto another, or join all ends that touch, to get one closed outline.
- **Break and Trim** for lines: cut a line at a point, or click a piece that sticks out past another line.
- **Fillet** for lines: round off the selected corners by dragging a square, or type the radius.
- **New starter shapes**: Tube, Pyramid, Prism (a gable roof), Wedge (a ramp) and Rounded Box.
- **Copy polygons**: the Copy button or Shift + drag works on selected polygons too.
- **Exact Values**: type the position, turn or size of selected points, edges or polygons.
- **Right-click** while editing points, edges or polygons for the tools that fit.
- **Measure Distance**: click two spots to see how far apart they are.
- The **splash screen** shows what is loading, with a progress bar.
- **Bend, Twist, Taper and Stretch**: reshape a whole model by dragging squares. You can change or remove them later.
- **Remove, Constraints and Repeat Last**: take points or edges away without a hole, slide them along the model, and do the last change again.
- **The column on the right** works like the command panel of 3ds Max: icons at the top, and Modify shows only what fits your selection. **Command**, **Nexus** and **Nyx** are at its bottom.
- **UV Editor**: laid out like Edit UVWs in 3ds Max, with one frame to move, resize and turn, and a **Checker** that shows on the model.
- **Preserve UVs**: pictures on a model stay in place while you move its points, edges or polygons.
- **Rounder chamfers**: choose from hollow, flat, round and sharp, and change it afterwards.
- **Polygon tools**: Grow, Shrink, Loop, Ring, Connect, Target Weld, Collapse, Make Planar and Relax.
- One row of **icons** under the menus for tools, views and shading. Rest the mouse on an icon to read its name.
- **Dark Mode / Light Mode** button in the toolbar and View menu. Dark is the default; light uses an off-white background.
- **Ready-made weights** in the Avatar tab for Ruth2 v4 and Roth2 v2, without importing either body. Choose Shirt, Bra, Underwear, Boxers, Socks, Shorts, Pants or Skirt.
- **Fit Garment to Body** in Nexus > Cloth, using the same garment list, so each garment hangs or fits snugly as it should.
- Clothing Fit previews with measurements, falloff and clearance colors.
- **Rotate View** with turning rings, and arrow buttons in the Perspective view.
- Much faster selecting, editing and undo on detailed models.
- Open-and-close sections on every command tab, a Nexus gradient title bar, and the version number on the splash screen.
- DAE export for garments weighted with Controlled Weight Transfer.

The ready-made weights and garment fitting have been checked with synthetic garments only, not with real clothing, a Viewer upload or in-world.

Recent standalone UI corrections add click-drag marquee selection for vertices, edges and faces; visible teal menu-item hover feedback; Nyx (the AI assistant, formerly Alice) tabbed underneath the Command Panel by default; and actionable OpenGL fallback details in the viewport tooltip, status message and local diagnostics log. New mesh, line, cloth and generated 3D text objects start without UV maps. The UV / Materials tab offers Planar, Box, Cylindrical and Spherical projection when users choose to create a named UV map; imported UV data is preserved.
The UV Editor selects points, edges, polygons or whole pieces directly in the map (Ctrl adds, Alt takes away), with Freeform, Move, Rotate and Scale tools. Dragging one arrow of Move keeps the motion level or upright; transforms preview while dragging and commit through the undoable operation engine. The material panel shows the selected material color and can select objects or faces by material.

The standalone foundation is a functional technical prototype, not a feature-complete release. The current source includes:

- A PySide6 desktop shell with Nexus Midnight styling, File/Edit/View/Help menus, shared New/Open/Save/Save As actions with standard shortcuts, persistent Open Recent and last-used project folders, and a copyable About view. It also has a resizable Scene Explorer and command panel, a dockable Nyx area, one horizontal Quick Access bar below the menus, and one-to-four viewport layouts. Command tabs scroll within the dock so long forms no longer force it above 1,000 pixels; its 220-pixel minimum and resized width are retained.
- A right-side command panel with Create, Modify, UV / Materials, Hierarchy, Motion, Display, Utilities and Avatar tabs, and a Nexus tab for Live Mesh, LOD and Physics, and Cloth. The top Quick Access toolbar contains viewport shading and a Display dropdown for grid, overlays, hide, isolate and unhide controls. Modify sections can collapse independently; right-clicking a scene object or a picked viewport object offers editable component modes, UV access, selection-set creation, rename, duplicate and delete.
- Basic viewport workflows include Shift-add/toggle selection, projected-bounds marquee selection, Frame Selected/Frame All, and persistent hide/isolate visibility controls in Scene Explorer and the toolbar Display menu. Select, Move, Rotate, Scale, framing, undo/redo, snapping, Knife Cut and Loop Cut are available from the single top Quick Access bar. Move has view-plane and local-axis handles with optional meter-grid snapping; Rotate has projected local-axis rings; Scale has local-axis and uniform handles. Dragging previews the actual scene transform continuously and records one validated, undoable operation on release; Escape cancels the preview.
- A Nexus-owned GLSL/OpenGL viewport with per-view navigation state, selection, primitive creation, numeric transforms, and editable mesh operations including bridge, boundary extrusion, edge subdivision with UV interpolation when a map exists, quad loop cuts, polygon knife cuts, concave polygon triangulation, a dockable UV editor with direct UV-polygon selection, Shift-add, Select All/Clear, Select/Move/Rotate/Scale gizmos, per-corner dragging, and undoable selected-face transforms, plus vertex merge, shell, and segmented bevel. New objects have no generated UV map; the UV tab creates a named Planar, Box, Cylindrical or Spherical projection on user request. Selected-edge bevel supports non-touching edges on closed convex manifold meshes with UV/material propagation. Create includes editable line tube geometry. The Modify panel has a persistent, undoable Mirror / Bevel / Shell / Catmull-Clark modifier stack; evaluated geometry appears in the viewport, COLLADA/OBJ/STL exports, and Live Mesh snapshots. Subdivision preserves existing per-face UV seams and material IDs and is bounded to three levels and 500,000 elements.
- A versioned `.nexus` project container with scene data, packed assets, integrity checks, and atomic saves.
- Initial modeling operations, including seam-aware UV island selection/packing and closed-manifold mesh union, difference, and intersection; undo/redo transactions, protected components, and explicit recovery checkpoints.
- Early Blender-free import readers for formats including `.blend`, `.dae`, `.gltf`/`.glb`, `.ma`, `.obj`, `.stl`, and `.3ds`. Static COLLADA 1.4.1 export is available for manual upload through a compatible OpenSim viewer. Assigned diffuse textures are written beside the DAE as referenced sidecars; keep those image files with it. Nexus does not upload them directly to a grid, and viewer acceptance still depends on mesh, LOD, physics and grid rules. See the foundation report for format limits and test results.
- Traditional diffuse, bump, normal, specular, and alpha images can be assigned, replaced, and removed; all five roles persist in `.nexus` and are supported by OBJ/MTL. GPU viewport shading samples diffuse maps; CPU fallback previews diffuse maps on UV-mapped faces with a 50,000-triangle frame cap. The UV Editor can inspect any assigned role as a raw image, not non-diffuse shading. Standalone COLLADA carries diffuse only, and viewer transfer of other roles remains unverified. The dockable UV editor displays and edits UV corners, expands mesh-face seeds across seam-connected UV islands, and shelf-packs selected islands into the 0–1 tile with configurable padding. Map assignment and raw-image UV inspection are implemented in source; non-diffuse shading is not implemented and visual review remains pending.
- User-selected TrueType/OpenType font extrusion into editable mesh geometry.
- Cloth workflows include a subdivided, UV-mapped sheet generator, bounded undoable mass-spring drape for meshes, vertex pinning, gravity/floor handling, and embedded Cotton, Denim, Canvas, Silk, Wool, and Linen diffuse weave presets. The initial solver is a one-shot CPU bake without timeline playback, self-collision or wind. Fit Garment to Body also collides with the built-in Ruth2 or Roth2 body in its neutral pose, for meshes of up to 20,000 points.
- An opt-in authenticated localhost Live Mesh sender for Aurora Viewer, including static mesh updates, up to 32 per-face diffuse material surfaces per object, and bounded embedded diffuse images. The target grid is the grid selected in the Viewer; Nexus does not log in to or contact a grid. A saved grid/session label and Viewer port are available in Utilities. Viewer interoperability remains unverified; rigged mesh and other classic map types are not yet sent.

The latest full standalone suite recorded in `TEST_RESULTS.md` passes 1,498 tests with no failures or skips on Windows, without a visible window. File workflow regressions cover shared shortcut actions, recent-project persistence/deduplication, last-used folder selection, missing-file handling, and recent-project save/open. Foundation coverage now includes versioned preference migration, recovery snapshots that retain assets and stay within an aggregate disk cap, recovery of unsaved work, transactional background model import with undo and project-switch protection, staged background export, and local rotating diagnostics. The About regression checks development/build metadata, local license content, and copyable application details. New UI wiring checks cover command tabs, Scene Explorer context actions, and Editable Poly entry; new gizmo checks cover live preview, Move/Rotate/Scale commits, and rotation undo/redo; a session test covers window, dock, tab, tool, unit, and viewport restoration; an operation test covers active UV-map selection and undo. Boolean coverage uses Manifold3D; multi-segment bevel coverage checks closed topology on the box, sphere, cylinder, cone, capsule, and torus, UV face counts, curvature samples, invalid-input rejection, and undo. Qt tests verify embedded diffuse-image decoding, cache reuse, missing-image reporting, UV-canvas drawing, and the preview toggle. Base-Python runs skip cases requiring optional Manifold3D, Qt, or Zstandard dependencies. The latest tools have not been reviewed in the running app. The UV Editor previews the active object's embedded diffuse image behind UVs, with a 16-megapixel decode cap; the GPU viewport previews diffuse images on assigned faces when OpenGL is available, using active-face UV coordinates, a 16-megapixel per-image cap and a 128 MiB cache. The CPU fallback now previews diffuse images on UV-mapped faces with a 50,000-triangle frame cap. Per-face classic materials and diffuse image assignment are implemented in the scene model and COLLADA import/export. The Live Mesh snapshot builder emits separate surfaces for per-face material assignments and bounded diffuse RGBA images, but the actual Viewer receiver was not available for a connection test; local protocol tests use a synthetic receiver. Boolean operations require closed oriented manifold inputs and preserve only the target object's material assignment. Bevel and UV packing have the geometry and algorithm limits documented in `KNOWN_ISSUES.md`. The 80-step undo history uses compressed snapshots; the local 20,000-triangle sample is not a performance guarantee. These checks do not establish production performance, full feature parity, or compatibility across machines and graphics drivers. The newest test build is portable version 0.1.65 (2026-12-23), a diagnostic build that skips the graphics card. There is no installer or public release.

The standalone DAE reader now supports large static meshes and COLLADA triangles, polygons, triangle fans and strips. A 443.6 MiB Copperwind manor imported 4.35 million vertices and 1.45 million faces in 67.3 seconds; CPU viewport-buffer preparation took 16.6 seconds. Nexus exported it to a temporary 269.6 MiB DAE and re-imported it with identical object and geometry counts in 127 seconds total. This is a Nexus reader/writer round-trip, not viewer upload verification. Diffuse texture sidecar generation and COLLADA bindings have source-level regression coverage, but viewer parsing, texture resolution, OpenSim upload, rigged/fitted export, and LOD/physics generation remain unvalidated.

## Artwork

The owner-provided artwork in `build_files/nexus_studio/branding` is canonical:

- `Nexus_Emblem_Clean.png`: raster application and interface icon source.
- `NS_Emblem_Clean.ico`: exact Windows application icon.
- `Nexus_Banner.png`: Nexus Studio wordmark and startup banner.

The app copies the ICO without conversion, derives raster sizes from the clean emblem PNG, and uses the banner on its startup screen. See [NEXUS_BRANDING.md](NEXUS_BRANDING.md).

## Run the standalone shell from source

Use Python 3.11 in an isolated environment. From the repository root:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-standalone-ui.txt
.\.venv\Scripts\python.exe -m nexus_studio
```

The UI dependencies are pinned. For a local one-folder Windows test build, see [build_files/standalone/build-standalone.ps1](build_files/standalone/build-standalone.ps1). That script builds a test executable; it does not produce a signed installer or release.

## Work still underway

The standalone app does not yet replace the legacy application. Nyx's provider boundary includes a standalone source port of Nexus's previously tested ChatGPT workspace sign-in, with browser authorization, account/workspace profiles, plan permission checks, DPAPI-protected session storage, refresh and sign-out. The Blender-based sign-in remains unchanged. Offline test doubles cover the migrated flow; no live sign-in or inference was performed in this source increment, and standalone Windows runtime verification remains pending. Nyx has a bounded scene-operation allowlist and review-gated undoable edits. The manual API billing opt-in is located in Preferences > Nyx & AI and defaults off; every separately billed request additionally requires an explicit per-request confirmation. Manual API and local AI providers are not connected, and no automatic API-billing fallback exists. When ChatGPT connects, the introductory status/explanation block hides and the provider selector keeps a compact connection indicator. Non-diffuse viewport shading and broader texture editing, fuller motion, rigging, avatar and clothing workflows, complete import/export parity, shared group-pivot transforms, and production-scale scene performance remain incomplete. Many operations and import paths still need packaged-runtime and interactive validation. Automatic recovery and staged import/export are source-tested, but have not been fully reviewed in the running Windows app.

The native project format is an evolving prototype schema. The standalone Blender-file reader imports a limited subset of stored mesh data; it does not evaluate Blender modifiers or provide general Blender feature compatibility. No Blender runtime is used by the standalone reader.

See [NEXUS_STANDALONE_FOUNDATION.md](NEXUS_STANDALONE_FOUNDATION.md) for architecture, verified behavior, constraints, and migration requirements. Other project documents:

- [Roadmap](ROADMAP.md)
- [Test results](TEST_RESULTS.md)
- [Known issues](KNOWN_ISSUES.md)
- [Branding and artwork](NEXUS_BRANDING.md)
- [Nyx live-creation roadmap](ALICE_LIVE_CREATION_ENGINE.md)
- [Avatar, clothing, and animation roadmap](NEXUS_AVATAR_STUDIO.md)
- [Universal model import](NEXUS_UNIVERSAL_IMPORT.md)
- [Updater design](NEXUS_UPDATER.md)
- [Aurora Viewer Live Mesh requirements](NEXUS_LIVE_MESH.md)

## Project and licensing

Development of the standalone prototype is on `Nexus-Development`. Existing features should remain in the legacy application until their standalone replacements are implemented and validated. See [the development branch](https://github.com/badwolf5213/Nexus-Studio/tree/Nexus-Development) for current source.

This repository includes code inherited from Blender as well as Nexus-specific work and third-party components. Preserve existing notices and follow the applicable license for each part; consult the repository license files and [Blender's licensing information](https://www.blender.org/about/license/). Nexus Studio is an independent project, not an official Blender Foundation product.

---

**Nexus Studio | Developed by Aurora Systems**
