# Repository migration

## Current status (2026-12-23)

- All work happens on `Nexus-Development`. `ROADMAP.md` sets the order: Phase 0 is nearly finished and part of Phase 1 is built.
- The assistant is now called **Nyx**. Some internal code names still say `alice` on purpose. The ChatGPT sign-in stays until a replacement works.
- Added December 22-23: Clothing Fit measurements and falloff, open-and-close command sections, the gradient title bar, Rotate View, ready-made Ruth2 v4 and Roth2 v2 weights, a shared garment list, body-aware cloth fitting, Dark Mode / Light Mode, and DAE export after Controlled Weight Transfer.
- Five pieces have moved out of `qt_app.py`: `clothing_fit_workers.py`, `weight_painting_workers.py`, `background_workers.py`, `panel_widgets.py` and `uv_editor_canvas.py`. About 11,900 lines remain, mostly the 3D viewport canvas and the main window.
- Full suite: 616 tests passed. Real garments, a Viewer upload and in-world use of the new clothing tools have not been checked.

Entries below are dated history. They describe the app as it was then, including the assistant under its earlier name, Alice.

## Current product identity

The application is now **Nexus Studio**, developed by Aurora Systems with
Nyx, the assistant formerly called Alice. Current standalone and native UI branding uses the owner-provided
`Nexus_Emblem_Clean.png`, `NS_Emblem_Clean.ico`, and `Nexus_Banner.png`.
Existing `.nexus` projects remain compatible; missing preferences and user
files are copied non-destructively to the Nexus Studio namespace. Existing
files and legacy credentials remain readable. Historical paths are retained
only where they identify untouched prior test artifacts. The GitHub repository
identity and `origin` remote remain `badwolf5213/Nexus-Studio`; `Aurora-Nexus`
is the local checkout directory.

## Ruth2 skin-map resolution workflow - source update (2026-12-18)

Preserved raw indexed weights and candidate detached group maps for Ruth2 instead of treating those weighted meshes as static-only. Added a user-reviewed map-to-bone binding flow with preview and undoable approval; `.nexus` retains the original indexed data. DAE export now blocks unresolved skin rather than emitting misleading static output. This resolves the data-loss path and enables explicit binding, but does not identify the original Ruth2 map ownership automatically or establish Avastar/Bento equivalence. Current test and GUI status is in `TEST_RESULTS.md`.

## Native rig binding and animation workflow increment - 2026-12-18

Added transient play/pause/stop preview, frame stepping, loop/speed controls, three test-animation slots, keyframe listing/editing, and animation UI regression coverage. The full disposable PySide6/offscreen suite passes 276 tests with zero skips. `Nexus_Rig_03.blend` now binds 19 meshes to its 208-bone armature using verified modifier pointers and identical detached group maps; two-key synthetic deformation and a `.nexus` round trip preserve weights, clip, geometry and source bytes. The Ruth2 fixture has 18 objects and 128 bones but unresolvable detached per-mesh group mappings and missing Armature modifiers; it imports unbound. Earlier Ruth2 deformation claims are withdrawn. No visual desktop or packaged runtime verification was performed. Full Avastar bind-pose semantics, shape keys, constraints/NLA, animation export, Bento/fitted export, and standalone FBX/MAX/STEP import remain incomplete. See `TEST_RESULTS.md`.


## Standalone foundation completion increment - 2026-12-17

Completed the standalone application-controls and project-safety slice: versioned Preferences and migration, automatic verified `.nexus` recovery with bounded retention and restore UI, local rotating diagnostics, resettable workspace and monitor-aware window restoration, plus nonblocking staged model import/export. Imports commit through the owner-thread operation engine as one undoable transaction; projects switched during parsing discard stale results. Exports stage complete OBJ/STL/DAE output sets, including DAE diffuse sidecars, and publish with rollback protection. Parser/serializer work is not cooperatively interruptible mid-file; cancellation discards the staged result when the current read/write returns. The exact full suite result and source-only verification are recorded in `TEST_RESULTS.md`. No build, package, installer, Actions workflow, or release was run for this increment; visual GUI acceptance remains unperformed.

Shared File menu actions, standard shortcuts, Open Recent, last-used folders, and Help > About with local documentation/license acknowledgments and copyable runtime details remain implemented. There is no standalone release version assigned; About labels this accurately. The packager's build metadata/document staging remains source-only and was not exercised in this increment.

### Resizable command panel and application session persistence — 2026-12-17

The command panel's seven pages now live in width-resizable scroll areas. This removes the child-form size-hint constraint that had forced the dock to roughly 1,000 pixels wide; the dock can shrink to 220 pixels and its width is adjustable alongside Scene Explorer and Alice. The main window has an explicit 720×560 minimum so oversized toolbar and viewport-control hints cannot expand it beyond the user's monitor. QSettings now stores/restores window geometry, dock/toolbar arrangement and sizes, command tab, transform and component modes, snapping, display units, create/text/line and modifier values, and the full independent viewport layout (count, active view, view direction, zoom, pan, shading, grid, overlays). Changes are debounced and state is saved again on accepted close. New projects reuse the last application viewport layout, while opening a `.nexus` project continues to use its saved layout. A regression uses isolated INI settings and verifies window/dock dimensions, tab, tool, unit, a creation value, text, and viewport restoration. Full runtime visual review remains pending.

### Interactive object transform gizmos — 2026-12-17

The standalone viewport now exposes Select, Move, Rotate, and Scale modes through both the compact left toolbar and the Quick Access bar. Move draws three projected object-local axis handles plus a center handle for view-plane movement; optional grid snapping applies to both. Rotate draws projected rings in the selected object's local-axis planes and maps ring drags to the matching Euler component. Scale provides local-axis handles and uniform scaling from the center. Dragging previews transforms continuously, Escape restores the starting state, and mouse release commits the full selection as one undoable batch. Selected descendants of selected parents are excluded to prevent double transforms; protected selection roots block the edit. Rotation and scaling operate around each object's origin; a shared group-pivot mode is not implemented. The isolated PySide6 suite passes all 177 tests; UI regressions exercise multi-object move preview/undo, single-object Move/Rotate/Scale, rotation undo/redo after the gizmo drag, and a 270-degree rotation. A fresh one-folder executable has been built for this source increment; visual desktop review remains outstanding.

### Selective edge bevel increment — 2026-12-17

Modify now has an undoable Bevel Selected Edges operation. It creates a segmented chamfer strip and endpoint caps only for selected, non-touching edges, preserves UV maps and per-face material assignments, and selects resulting bevel-band edges. The operation validates closed two-manifold topology and consistent winding, rejects concave/coplanar selected edges and overlapping widths, and checks that the generated result remains a consistently wound closed manifold before changing the mesh. The isolated PySide6 suite passed all 172 tests, including one- and two-edge topology, UV/material retention, undo, invalid selections, and box/sphere/cylinder/cone/capsule fixtures. The updated executable was built but not launched for visual review.

### Catmull-Clark modifier increment — 2026-12-17

The non-destructive modifier stack now includes Catmull-Clark subdivision with 1–3 levels. The evaluator computes shared face, edge, and vertex points, keeps boundary creases, expands each polygon into quads, carries UVs per face so seams remain seams, and copies source face-material assignments to child faces. The modifier is serialized in `.nexus` and runs through the existing evaluated viewport, picking, and export paths. It rejects non-manifold edges and bounds each pass to 500,000 vertices and faces. The full isolated PySide6 suite passed: 168 tests, including geometry counts, UV/material retention, project round-trip, undo, and invalid-input checks. The executable has not yet been rebuilt for this increment.

### Standalone modeling and Windows branding source increment — 2026-12-17

The standalone Modify panel now exposes a validated, per-object non-destructive stack for Mirror, Bevel, and Shell. Stack parameters and enable/order state serialize in `.nexus`; old projects default to an empty stack. Evaluated geometry is shown and picked in object mode and is used by COLLADA, OBJ, STL, and Live Mesh output. Vertex/edge/face editing intentionally continues against the base mesh so component indices remain stable. This first stack is limited to these three existing geometry algorithms; there is no subdivision, weighted/angle-limited bevel, crease system, or arbitrary modifier scripting. Python syntax validation and all 161 standalone source tests passed (11 optional-dependency cases skipped); `git diff --check` passed. The fresh packaged build was not launched for GUI review.

The branding defect was traced to PyInstaller 6's onedir `_internal` asset location: runtime lookup only checked beside the executable and the repository source path, so packaged logo and icon files were present but not found. Runtime lookup now checks `sys._MEIPASS/nexus-art`; the build stages the generated multi-size ICO there, Qt prefers it, and Windows receives the Nexus Studio AppUserModelID. The new local one-folder build at `C:\src\Aurora-Nexus-Standalone-Test-Build-20261217-ModifiersBranding\NexusStudio\NexusStudio.exe` completed successfully and contains the ICO, emblem, logo, and license files. It has not been launched, so taskbar/window icon appearance and splash behavior remain visually unverified. No installer, GitHub Actions run, Alpha distribution, or release was created.

### Standalone knife, loop-cut, and line geometry — 2026-12-17

Modify now has a polygon knife operation that splits one face between two selected perimeter-edge positions, inserts shared vertices on adjacent faces, interpolates per-corner UVs, retains face materials, and selects the new cut edge. Quad Loop Cut propagates through connected quads, inserts shared vertices, and splits each crossed face while interpolating UVs and retaining assignments. Non-quad faces terminate propagation. Create has an editable line tool that builds a closed, UV-mapped tube mesh between entered endpoints; the operation API also supports multi-point polylines. These are geometric mesh operations, not viewport freehand knife strokes or spline-curve objects. The isolated PySide6 environment ran all 166 standalone tests successfully; tests verify closed loop-cut topology, knife UV interpolation and undo, and editable line geometry. Runtime GUI launch and visual interaction remain unverified. The fresh one-folder development executable is `C:\src\Aurora-Nexus-Standalone-Test-Build-20261217-SelectiveBevel\NexusStudio\NexusStudio.exe`; it built successfully and has not been launched for visual review. It is not an installer or Alpha distribution.

The modeling Quick Access toolbar below the menu now exposes Undo/Redo, Select/Move/Rotate/Scale gizmo modes, Knife Cut, Loop Cut, and the existing world-grid Snap toggle and increment. Numeric per-axis transformations remain available in Modify.

Cloth now has a persisted object setup, vertex pinning, a bounded mass-spring drape operation, and a ready-to-drape subdivided sheet generator. Simulation is a one-shot undoable CPU bake, limited to 2,500 vertices and 600 operation steps (the UI caps it at 240). It does not yet provide timeline playback, self-collision, wind, or collision objects. Traditional fabric presets generate embedded diffuse weave textures for Cotton, Denim, Canvas, Silk, Wool, and Linen and assign them to the selected object; presets are editable starting textures, not production fabric scans. All 166 standalone tests passed in the isolated PySide6 environment, including new cloth persistence/pinning/undo and fabric texture UI checks. No graphical visual review of the generated drape or fabric appearance has been performed.

## Standalone product direction and Live Mesh requirement — 2026-12-16

The target is a standalone Nexus Studio application that does not require or call Blender at runtime, with an Nexus-owned, closely 3ds Max-inspired interface, selectable one-to-four viewport layouts, native `.nexus` projects, and Universal Model Import retaining `.blend` support without Blender. All existing Nexus features must be retained through migration. Live Mesh is a must-have; its Nexus-owned static sender is now partially implemented, while Viewer-runtime interoperability, rigging, and non-diffuse map transfer remain outstanding. See [NEXUS_LIVE_MESH.md](NEXUS_LIVE_MESH.md) and [NEXUS_STANDALONE_FOUNDATION.md](NEXUS_STANDALONE_FOUNDATION.md).

### Live Mesh source milestone — 2026-12-16

The standalone shell has a native Live Mesh static-geometry exporter and a local-only authenticated client, exposed in Utilities with Start Preview, Send Update, and Stop controls. It supports bounded packed triangle geometry, object transforms, UVs, diffuse color, per-face classic material surfaces, embedded diffuse image payloads, selected parent offsets, and opt-in automatic snapshots. Rigging/weights remain incomplete; non-triangle polygons use validated ear clipping, while faces over 1,024 corners fail explicitly. The client targets only `127.0.0.1` and the Viewer session-token file; it cannot connect to a grid. Viewer protocol acceptance and rendering remain **unverified**. No Viewer source was changed and no live-world operation was made. See `NEXUS_LIVE_MESH.md`.

### Standalone diffuse viewport and Live Mesh source pass — 2026-12-17

The OpenGL viewport now builds per-texture UV vertex batches and samples assigned diffuse image assets on faces. Image textures use a 16-megapixel per-image decode limit and a 128 MiB shared GPU cache; the CPU fallback still renders diffuse colors only. Geometry generation is cached on cache miss rather than rebuilt during each paint. The Live Mesh sender now separates polygons into up to 32 material surfaces per selected mesh, includes decoded diffuse RGBA images using the Viewer receiver's texture-index schema, and fails with an explicit error if an assigned diffuse image cannot be decoded. The worker decodes and downsizes images away from the UI thread, bounded to 1024 pixels on the longest edge, 16 images and 16 MiB decoded RGBA. New local tests cover UV GPU batches, per-face Live Mesh surfaces, diffuse image references and transfer limits, concave-face area preservation, self-intersection rejection, nested linkset flattening with ancestor transforms, and the local authenticated transport handshake. Python regression tests are source tests only: the installed environment does not include PySide6, so shader compilation, desktop GPU rendering and visual presentation remain unverified. A connection to the actual Northern Lights Viewer has not been performed. See `NEXUS_LIVE_MESH.md` for the remaining protocol and geometry limits.

The Live Mesh hierarchy pass additionally enforces the Viewer’s 65,536 m link-offset bound, rejects transformed geometry outside finite float32 range, and preserves triangle winding under reflections inherited from parent transforms. The standalone source suite contains 157 tests; the latest complete run is recorded in `TEST_RESULTS.md`. Generated textured and multi-material COLLADA fixtures also pass the Khronos 1.4.1 XSD. These checks use local synthetic data and a loopback protocol fixture; they do not certify compatibility with the actual Viewer runtime or an OpenSim grid.

The Copperwind tree on this machine contains 510 DAE files (4.646 GiB). A bounded import sweep of all 218 files at or below 1 MiB completed with no parser failures and processed 680,316 vertices / 607,904 faces; package-relative texture lookup loaded 754 image instances across the repeated/archived files. Three source files still reference absent image files. A real packaged flower model imported six diffuse images and round-tripped with 7,328 faces and all image payloads intact. The larger manor remains separately profiled at 443.6 MiB; the second-largest community house was not loaded during this sweep.

### Modeling context menus and UV / Materials panel — 2026-12-17

The standalone command panel now separates UV and traditional material tools into a dedicated tab. Scene Explorer and viewport object context menus expose component editing levels, UV access, selection-set creation, rename, duplicate, and guarded delete. Nexus's Editable Mesh/Poly choices select vertex or polygon edit levels on the shared editable mesh representation; they do not convert to separate storage formats. Modify sections are collapsible, and active UV-map changes run through the undoable operation engine. Active-view options now include Top, Bottom, Front, Back, Left, Right, and Perspective in single and multi-view layouts. Source validation: `compileall` and the full isolated Qt suite passed (159 tests). The GUI was not launched for this revision, so the visual interaction remains pending review. `lib/macos_arm64` remains an unrelated modified submodule and is untouched by this work.

### Viewport selection and visibility tools — 2026-12-17, source validation pending

Added Shift-toggle object selection, marquee selection using projected object bounds, a left-toolbar Move handle with optional meter-grid snapping, Frame Selected, persisted hide/isolate state, Scene Explorer visibility checkboxes, and a quad-based Select Edge Loop operation. Hidden objects are omitted from viewport rendering and picking. No tests, GUI launch, build, or packaging were run for this increment. The Move handle applies its view-plane translation on release without live drag preview; axis-specific numeric transforms remain available. A non-destructive modifier stack and additional Edit Poly tools remain future work.

The separate `Nexus-Development` branch now contains a Blender-free source prototype: a versioned, single-file `.nexus` container with atomic saves and content-addressed asset integrity; an Nexus-owned scene model with box, plane, cylinder, cone, torus, capsule and UV-sphere geometry, persistent object/vertex/edge/face selection, per-corner UV maps, planar projection and UV transforms, traditional diffuse/map assignment, object transforms, independent duplication, guarded deletion, and convex-face inset/extrusion; bounded OBJ polygon/UV, ASCII/binary STL, 3DS triangle-mesh, COLLADA polygon-mesh, glTF 2.0/GLB triangle-mesh, and initial `.blend` stored-mesh and Maya ASCII polygon-mesh import paths; a central standalone importer dispatcher for `.blend`, `.dae`, `.gltf`, `.glb`, `.ma`, `.obj`, `.stl`, and `.3ds`; OBJ/STL export; a typed scene/container bridge that checks packed material-texture references and stores independent viewport layouts; a `.blend` container inspector; and an initial bounded operation/recovery service with undo/redo, rollback, checkpoints, cancellation, generation guards, and serialized component protection. `.blend` import has been exercised without Blender on Blender 2.6–4.5 repository fixtures, including gzip compression and both legacy vertex/loop/polygon arrays and modern custom-data layers. It imports polygon meshes, transforms, mesh-object parent links and the first UV layer. It is not general `.blend` compatibility: modifiers, materials/textures, additional UV layers, non-mesh objects, linked libraries and collection state are omitted; Zstandard decoding needs an optional package not present here, while Blender 5 versioned headers and very old pre-2.5 big-endian files remain unsupported. The standalone COLLADA importer has synthetic source tests for triangle UVs, polygon lists, unit and up-axis conversion, node translation, and DTD rejection; real OpenSim compatibility remains unverified. The standalone glTF importer passes a repository `.gltf` fixture and a synthetic `.glb` fixture; it flattens node hierarchy and does not import materials/textures, skinning, animation, morph targets or sparse accessors. FBX, MAX, STEP/STP, and remaining Nexus-specific import workflows remain outstanding. Maya ASCII is now source-implemented as a bounded polygon-mesh subset with synthetic tests; real Maya-file compatibility, materials, skinning, animation, and other scene types remain unverified or unsupported. Local standard-library tests cover the source features. The initial PySide6 shell has been launched from an isolated local environment and visually smoke-checked: startup/title, docked panels, primitive creation/rendering, Single and Quad controls, and active-view maximization were observed. Restore, two-/three-view behavior, navigation, save/reopen and detailed editing still await GUI verification; the shell is not a test build. See the standalone status matrix for the supported subset and limitations. See the status matrix in `NEXUS_STANDALONE_FOUNDATION.md`.

### Standalone viewport GPU-sharing milestone — 2026-12-16

The standalone Qt OpenGL viewports share scene triangle, edge, and component VBOs across all contexts in the main window; grids and shader programs stay per view. A runtime probe displayed 50,000 triangles in four views using the same 6,000,000-byte triangle and 8,400,000-byte edge buffers. Interactive geometry preparation skips redundant full-scene validation; one timing sample measured 0.610 seconds versus 0.715 seconds with validation and produced identical streams. Click picking no longer constructs/sorts a full projected frame; optional NumPy vectorization checks face candidates directly. A single 50k synthetic pick measured 0.181 seconds, versus 2.046 seconds for full-frame projection plus picking, with the same selected object. These are single synthetic timings, not FPS or interactive-edit acceptance. The fresh local one-folder build includes direct picking; startup, box creation and a viewport click were visually checked. Eighty-five standalone source tests pass; Python compilation and diff checks pass. No Actions workflow or native engine build was started.

## Native validation progress — 2026-12-16

The latest completed run [49717455847](https://github.com/badwolf5213/Nexus-Studio/actions/runs/49717455847) passed pinned dependency retrieval/integrity, toolchain setup, and CMake configuration, then localized the `makesrna` crash to the Nexus enum `items()` call. The fixed-size `Span` arrays mistakenly contained null-identifier sentinels, which the builder dereferenced; those entries are removed. The root-cause correction awaits compilation in the one follow-up run requested by Nikki. Native runtime validation and packaging remain pending. The macOS submodule modification remains untouched.

Authorized run [49711931375](https://github.com/badwolf5213/Nexus-Studio/actions/runs/49711931375) confirms the official pinned Release LFS objects pass integrity checks, the standard runner toolchain/configuration work, and `makesrna.exe` builds. The generator then exposed a missing trailing separator in the early preflight's DNA directory argument; the preflight is corrected to append the native separator and verify the DNA header. The full native engine/runtime has not completed yet. See `TEST_RESULTS.md` and `BUILD_STATUS.md`.

Follow-up [run 49713754261](https://github.com/badwolf5213/Nexus-Studio/actions/runs/49713754261) passed DNA parsing but hit an access violation within the `rna_space.cc` registration callback. Per-property diagnostics are added to the Nexus `Space` RNA definition to identify the exact failing builder call. Native compilation remains blocked at the generator preflight.

The first authorized `windows-2022` native compile found and corrected three RNA builder API errors (`add_boolean` → `add_bool`; commits `02edbddc`, `3a43b9d2`). A later run retrieved and verified the pinned Release LFS dependencies and configured successfully, but `makesrna.exe` returned an access violation during RNA generation; compilation and runtime validation did not complete. The instrumented preflight then exposed a missing DLL search path (`0xc0000135`) in its standalone invocation, which is now corrected to mirror CMake's Windows `PLATFORM_ENV_BUILD`. See [BUILD_STATUS.md](BUILD_STATUS.md) and [TEST_RESULTS.md](TEST_RESULTS.md) for run links and runner measurements. Native runtime and graphical layout remain unvalidated. The macOS submodule worktree remains intentionally untouched.

## Native Windows build infrastructure repair — 2026-12-15

Preserved the native `SPACE_NEXUS` architecture and the existing ChatGPT authentication implementation. Corrected mirror selection ordering, added Release-only LFS filtering and integrity checking at the unchanged Windows pin, constrained LFS concurrency, removed only the isolated duplicate object cache after verification, and configured CMake for Release only. The workflow conditionally removes the documented Android SDK only when it is on a build volume, reports workspace/temp disk capacity without counting a shared drive twice, and uses one compile job for the private standard runner's 8 GiB memory.

VSCodium's GitHub Actions workflow support reported no Problems for the YAML; the extension lists the repository workflow. This is editor-level static validation only. No GitHub Actions dispatch, compile, package, installer, release or runtime test was performed. The minimum dependency transfer space is computed at runtime; full build/stage peak, elapsed time and memory remain unmeasured. Repository Settings showed no self-hosted runners. Private hosted usage consumes included minutes and could be charged beyond the account allowance; account usage/spending limit was not inspected.

## Native interface final completion pass — 2026-12-15

Continuing from `2bbc39474772b26af7458893e0067a64126d5558`, native `SPACE_NEXUS` is preserved. Source work replaces the ineffective Outliner-to-empty-Nexus toggle with boundary-based collapse/reopen, stores each screen's original boundary and synchronizes Explorer/Alice visibility between Modeling and Layout. Alice now has persistent Send/Stop header controls, a separate embedded account/project-context section, explicit scroll-to-latest on new messages and stream-follow only when already at the transcript bottom. The bounded dispatcher includes a narrow allowlist for Nexus's scene-dependent import/export, recovery, asset append, performance, preflight, skeleton and named Texture Studio operations, and reports cancelled operations.

The native background test is expanded for operator rejection/acceptance, boundary selection and editor/workspace save/reopen state. This test was prepared but not run. The workflow is now recognized without editor diagnostics in VSCodium's GitHub Actions extension; embedded PowerShell blocks parse under Windows PowerShell 5.1. The manual workflow renders artwork on Ubuntu, retries submodule retrieval, verifies selected Release LFS objects and reports live storage. GitHub documents standard private Windows runners as 2 vCPU/8 GiB RAM/14 GB SSD; the current Server 2022 image's D: ReFS capacity is not documented. Full compile/runtime/GUI verification remains deferred. No run or package/build/release was made. The dirty `lib/macos_arm64` submodule was preserved.

## Native Modeling interface and build preparation — 2026-12-15

Continuing from `fe85756b7fa84eda94cc4003882411d80235ffdf`, the native `SPACE_NEXUS` direction is retained. Source changes add View3D context routing for existing modeling-panel operations, explicit active-viewport selection, a Scene Explorer collapse/reopen mode, native Alice transcript autoscroll, and a multiline textbox submission option used by Alice (Enter sends; Shift+Enter inserts a newline). The unnamed-project startup initializer now schedules the native workspace builder. A native editor check was added, and existing smoke assertions now distinguish native and upstream-preview UI paths.

Added `.github/workflows/nexus-native-validation.yml` as a manual-only, compile/stage/test workflow. It verifies the unchanged Windows dependency pin and LFS data, records runner compiler/SDK versions, and runs without creating or uploading packages. `build_files/nexus_studio/prepare-native-runtime.ps1` prepares a temporary compiled runtime with Nexus modules, importers and branding resources for a later approved packaging step. The existing `nexus-studio-preview.yml` workflow is unchanged. **No workflow was dispatched; native C++ compilation, runtime, GUI and save/reopen checks remain deferred.**

Local blocker remains: `lib/windows_x64` is at its pinned revision but missing LFS objects; official Blender LFS hosts have previously returned HTTP 502. Local MSVC/CMake tools are unavailable. The hosted workflow retries the official endpoints but has not been run, so remote recovery is unverified. See `NEXUS_MODELING_INTERFACE.md` and `BUILD_STATUS.md`.

## Native Modeling interface second pass

Added a registered `SPACE_NEXUS` editor with persistent command/chat mode and tab state, a native top header, and a panel-only content region. Native workspace initialization now uses separate command and Alice areas while preserving the Outliner as Scene Explorer, and creates four physical View3D areas in the Modeling workspace. See [NEXUS_MODELING_INTERFACE.md](NEXUS_MODELING_INTERFACE.md) for the acceptance matrix. **Implemented in source; native compile, runtime and visual verification are deferred.** The upstream-runtime preview cannot include this editor. The local Windows toolchain is absent and the pinned Windows LFS library set is incomplete, so no compile or package was attempted.

Authoritative repository: https://github.com/badwolf5213/Nexus-Studio; active branch: main. All testing, full builds and installer packaging are owner-controlled and manual-only. The original Blender fork and historical run links remain recovery references.

## Alpha 1.0.8 interface reconstruction — source implementation

Starting from `141b9d0737f2897a2071a33f56bc4266d3976e33`. For new unnamed projects, the startup initializer now selects the single **Modeling** workspace, creates four physically separate 3D editor areas in Top / Front / Left / Perspective order, converts the right Properties area into an Nexus command host, and labels the existing Outliner as Scene Explorer. **Layout** is configured as the single-view workspace. Topbar buttons switch those workspaces and expose maximize/restore; each viewport has its own maximize control. Horizontal icon buttons in the command host switch Create, Modify, Hierarchy, Motion, Display and Utilities content. Alice is kept visible beneath the selected tools. Existing saved project screens are not rewritten at startup.

The precompiled Python UI still cannot register a native Blender editor type. The right command host uses a dedicated View3D area's resizable UI region and retains one vertical `Command` category strip; this is a functional improvement over merely rearranging the central viewport's sidebar, but it is not a fully native horizontal-tab editor. The four-area, workspace-switch and command-host source passed syntax and integration assertions but is **awaiting runtime and visual verification**. There is no installed Blender runtime in the checked executable locations; no runtime or GUI test was performed.

The native C++ Info Log and File View title strings now use Nexus Studio names. The Windows launcher source enumerates engine windows, applies Nexus Studio titles and the packaged Nexus icon at runtime; this applies to a future launcher build, not to the existing Alpha executable. These source changes have not been compiled or observed in a running package. No packaging workflow, installer, native engine build or release was started.

## Alpha 1.0.8 Test 3 corrections · source implementation

Starting point: 1.0.7 interactive findings and recovery correction commit `3608418b`. **Source changes are not runtime or visually verified.** The documented 1.0.7 preview packaging path remains authoritative and unchanged; no workflow was triggered, no 1.0.8 package/installer/release was created, and no native engine compilation was started.

- Alice's 3D View sidebar is chat-first, with a session conversation selector, new/rename/confirmed-delete, copy response/transcript, persistent draft, direct Send (no prompt popup), provider/mode controls, visible streaming output/errors/status, and the existing pause/stop/action approval controls. Authentication, accounts, local provider, reference and project-context management moved to **Alice Settings**. ChatGPT's model field is hidden and the already-supported empty-model discovery is used. Manual API billing consent resets after each attempted send. Session chat works in an unnamed project; saved memory remains opt-in.
- OAuth 401/403 errors now explain account/workspace authorization. The specific `3p_delegated_access_policy_denied` response explains delegated third-party access restrictions and states that API credits do not fix the policy. No paid fallback is introduced.
- Universal Import and Asset Library now skip Recovery for empty/default unnamed startup scenes, use protected Recovery snapshots for saved projects, and create a checksum-recorded temporary copy of meaningful unsaved scenes before import without changing the current project path. Detection recognizes modified startup geometry plus non-default objects/data. Regression coverage was added for the helper; it has not been executed.
- The Modeling topbar menu exposes Single View, Quad View, and Blender's full-area maximize/restore regardless of sidebar tab. Capsule creation is now parametric, UV-mapped geometry; common modifier parameters plus reorder/remove/viewport toggles are exposed in the Modify tab. Preview bundling now installs the Nexus product-version statusbar label.
- **Superseded interface status:** the second pass adds four physical viewport areas, a separate single-view workspace and a horizontal command host in the converted right-side area. The remaining native-editor and visual-verification limits are recorded above.
- **Verification:** the first pass received Python AST/source checks only. No GitHub Actions build/test run, application install, GUI test, live OAuth request, Rain operation, or OpenSim operation was performed. Nikki's visual acceptance remains required.

## Current blocker-resolution checkpoint · 2026-12-15

The requested starting commit was `fed71c297f6ca2c62a499b1b737ecbd9da000e6b` in `C:\src\Aurora-Nexus`. GitHub Desktop advanced local `main` to merge commit `8daf21965e2f98cf7cc6c77d640975d4f69db46a`; the subsequent local LFS checkout was interrupted by repeated HTTP 502 responses from Blender's LFS host. A new manual artifact-only Windows workflow is being prepared so Nikki can compile and test the portable build through GitHub Actions. Alice and Avatar Studio are not being redeveloped.

- **Implemented in source:** Autodesk MAX 1.9.4 and Autodesk 3DS 2.8.4 import add-ons from pinned Blender extension revisions are bundled under `scripts/addons_core`; universal import routes MAX into its native operator. Runtime compatibility and fixture coverage are **Verification deferred**.
- **Implemented in source:** Maya Scene IO's ASCII parser, scene model and builder are bundled at upstream revision `076671765ae70e732017dfc44fd2715bbef101ab` with a 512 MiB input limit. The optional Maya bridge, MEL, `.mb` parser and exporter are excluded; image reads are restricted to regular, non-linked files under the selected scene directory. Runtime compatibility and sample coverage are **Verification deferred**.
- **Blocked:** STEP importer candidate is GPL-3.0-or-later and Blender 5.1+, but the reviewed repository lacks its advertised Cascadio wheel artifacts; compatible, redistributable dependency packaging is unresolved.
- **Implemented in source, incomplete:** updater source includes resumable bounded package download, full/incremental signed package generation and fail-closed apply validation. Production key is unset; app handoff, save/close, startup health rollback and update history remain unfinished.
- **Build preparation:** `.github/workflows/nexus-windows-test-build.yml` is manual-only, builds the native Windows runtime, and uploads a portable ZIP plus checksum. It has no test, installer, install or release steps. It has not been run.
- **Environment:** The Windows x64 submodule pin is intact but local LFS materialization failed with upstream HTTP 502. The hosted workflow will fetch and validate that dependency itself. No local compiler installation, build or runtime test is needed for Nikki to start the hosted workflow.
- **Verification deferred:** no app/updater build, installer, release workflow, runtime/GUI test, live authentication, OpenSim operation or Rain operation was run. No installer or release was created.

Current authoritative blockers and next actions are in `BUILD_STATUS.md`, `KNOWN_ISSUES.md` and `NEXT_STEPS.md`; the roadmap matrix is in `MODULE_STATUS.md` and `IMPLEMENTATION_CHECKLIST.md`.

# Nexus OpenSim Studio development status
## Modeling workspace interface update · 2026-12-15

Source implementation now uses the existing Blender Modeling workspace as Nexus's unified modeling workspace, consolidates an exact `Nexus Modeling` duplicate, and removes the prior workspace-duplication behavior. Native sidebar panels are organized into Create, Modify, Hierarchy, Motion, Display, Utilities and Alice categories. Modeling controls include workspace-level single/quad switching with view-state persistence, requested top/front/left/perspective defaults, display and grid controls, object hierarchy/pivot/alignment controls, animation/keyframe controls, plus the existing modeling, OpenSim, recovery, asset, texture, Alice and GitHub panels. Startup changes are restricted to the empty factory startup and do not rename/delete workspaces in an opened project. Python AST parsing passed for all changed UI modules and `git diff --check` passed. Runtime and visual verification are deferred.

Known Blender UI limits: native quad viewport shading is shared across the four regions; maximize/restore uses Blender's native area toggle and does not implement a separate maximize toggle for one internal quad region. Blender's standard viewport header and controls remain to preserve native workflows.

Scope: Blender only, per latest owner instruction; Bforartists frozen. Baseline: 4f88a6bd9328c66a6df4cba8111c1bd6eba2ade1. Development branch nexus-studio-development. The existing 5.3 runtime preview is a verified published prerelease; full source build 49429672283 was compiling at baseline review. Neither is a production-certified OpenSim build.

Milestone 1: native OpenSim Studio sidebar with persistent profile selector, nine parameterized mesh primitives, native shape and scene creation buttons, ten non-destructive modifier equivalents, Editable Poly selection and editing buttons, numeric transforms, snapping, viewport controls and existing AI/DAE access. Source implementation, runtime verification pending until CI results are recorded. Original UI and keymaps retained. The profile selector controls the Studio panels, not full saved workspace layouts. No changes to Rain or NLG repositories.

Read IMPLEMENTATION_CHECKLIST.md for remaining scope. Private NLG references were consulted; no private asset or server credentials are copied into this public fork.

Milestone 1 tests: Windows and Linux passed, run 49433161649. Milestone 2: read-only preflight inspector, JSON reporting, issue-object focus, explicit workspace duplication. New module pending runtime CI. No live grid operations.

Milestone 2 module tests passed Windows and Linux (49433465683): source inspection, issue focus and report export. Workspace duplication control remains GUI-unverified. New Studio preview workflow publishes only after bundled startup and installer smoke tests. Full native compile remains independently in progress at this review.

Nexus Studio rebranding milestone: centralized 1.0.0 product identity, Alice labels/settings, About dialog, original SVG assets, Nexus Midnight preset, separate launcher and installer source, native title and Windows resource metadata changes. Tests pending. Full engine branding, project memory, GUI validation and native build remain incomplete.

Nexus branding baseline: original artwork renders and Windows/Linux module identity regression checks passed. Windows launcher compiled; complete launcher test failed, diagnostic rerun initiated. No Nexus installer verified or published at this checkpoint. Native engine title/resource changes await compilation. Master feature development remains active, not replaced by rebranding.

Alice direct modeling milestone: native validated action proposals and apply/discard workflow, create box/cylinder, move/rotate selected mesh, add bevel/shell/subdivision, local recovery copy and undo-enabled operator. Pending runtime tests. Reading ChatGPT Projects or chat history remains unsupported; that is separate from the working workspace sign-in and plan inference.

Nexus 1.0.1 published after successful direct Alice action regression and install/uninstall tests (49438756673). 1.0.2 adds masked setup credential prompt, Windows vault retrieval and Alice settings management. Runtime and installer tests pending.

1.0.3: official local ChatGPT plan OAuth, preferred provider, explicit per-request API billing consent, stream completion checks, encrypted Windows session records, renewal/revocation, account switching, scoped local project notes/history. Automated tests and live authorization pending. No ChatGPT project/history import API.

1.0.4: Native GitHub Workspace read-only preview, device flow, DPAPI, renewal, app-installation repo enumeration, project links, directory browsing and opt-in Alice document context. Actual app registration and live authorization pending.

## Development update · 2026-12-14

Alice can propose an assembly of up to 32 independent boxes, cylinders and spheres. Apply checks the plan, saves a recovery copy, builds UV meshes and checks solids and sizes. Project standards and approved decisions are editable. GitHub Workspace supports branch listing and local name filtering.

## Development update · 2026-12-15

Native Studio Materials / UVs panel: create and assign Principled materials with editable base color, metallic and roughness. Smart UV Project supports selected faces in Edit Mode and complete meshes in Object Mode. Source syntax compilation passed; Blender interactive behavior remains unverified.

## Phase 2 update · 2026-12-15

Expansion 01 update: Module Manager declares GitHub's Modeling prerequisite and now enforces declared dependencies when enabling or disabling modules. The panel shows effective availability and identifies disabled prerequisites. Unreadable JSON falls back to displayed defaults while writes are refused, preserving the settings file. Existing classes stay registered under Blender's built-in UI startup architecture, so lazy unloading is not implemented. Source changes are unverified; runtime preference and panel checks remain deferred until the owner-authorized testing phase.


## Phase 2 expansion roadmap

1. Module Manager and shared services
2. Project Version and Recovery Manager
3. Integrated Asset Library
4. GitHub and Git LFS asset integration
5. Rain local AI providers
6. Texture Studio
7. LSL Script Studio
8. Architectural Building Tools
9. OAR and IAR Archive Manager
10. Performance Analyzer
11. 3ds Max Migration Assistant
12. Automatic Update Manager
13. Integrated regression and Windows builds
14. Future Avatar and Clothing Studio

The previous roadmap remains active. Packaging is held until Nikki explicitly authorizes it.

## Phase 2 update

Phase 2 Expansion 02 implementation started: local project-version manager adds named manual checkpoints, timed auto snapshots, retention of automatic versions, protected milestones, SHA-256 verification, safe unprotected deletion and full-project restore after saving a protected recovery checkpoint. Restore is project-wide; selective component restoration remains future work.

## Expansion 03 progress

Phase 2 Expansion 03 implementation started. Asset Library stores configurable local/mounted roots, indexes supported extensions in a background worker, caches file metadata and hashes modest-size files for duplicate hints, searches cached names/types, reports offline roots and provides native import actions for supported Blender formats. Archive/script records are metadata only.

## Phase 2 implementation progress

Expansion 06 initial tools: Texture Studio can create and assign UV bake images, run native AO/diffuse/normal/emission baking, and save the active baked image. Expansion 07 initial tools: LSL Script Studio can create/open/save source and run conservative delimiter/default-state checks. These are not grid compiler or advanced image editor replacements.

LSL Studio source update: added open-script selection (including Blender auto-suffixed names), `.txt` notecard support, three starter templates, and a brace-indentation formatter that creates a separate text datablock and refuses malformed brace/quote input. No compiler, syntax highlighting or autocomplete is implied; GUI verification remains deferred.

## Expansion 10 progress

Expansion 10 initial implementation: Performance Analyzer reports actual source mesh object, unique mesh, vertex, polygon, triangle and material counts; file image dimensions; unloaded images; duplicate paths; and a labeled 4-byte-per-pixel decoded image estimate. It does not estimate land impact or viewer draw calls.

## Expansion 09 progress

Expansion 09 initial implementation: inspect OAR/IAR TAR archives, reject unsafe paths, links and special files, enforce entry and expanded-size bounds, and safely extract validated regular files/directories. No scripts are executed.

## Phase 2 implementation progress

Expansion 08 initial tool creates measured UV-mapped architectural wall segments with optional door or window openings and a Solidify thickness modifier. Texture Studio now includes classic diffuse, bump-height, tangent-normal and specular map assignment. No PBR workflow is introduced. COLLADA carries diffuse texture; viewer-specific normal/specular import/export packaging remains unresolved.

## Local provider progress

Expansion 05 initial implementation: Alice can use an explicitly selected OpenAI-compatible local chat endpoint. Endpoint/model settings are user-local, HTTP is restricted to localhost/private IPs, redirects are disabled, and failure reports state that no provider fallback occurred. Rain host details are not hardcoded.

## GitHub asset progress

GitHub asset retrieval now downloads one exact-path file from a repository authorized through the installed App, caps transfer at 100 MiB, caches it by repo/ref/path, blocks executable extensions and detects Git LFS pointers instead of saving pointer text as the asset. LFS object transfer is still outstanding.

## Migration progress

Expansion 11 initial implementation: batch interchange migration imports supported files from a chosen folder, makes a protected Recovery checkpoint first, reports per-file counts/failures, removes partial scene objects for failed imports, preserves source files, refuses existing destinations and saves to a new .blend.

## Update Manager progress

Expansion 12 initial implementation: read-only release discovery from the authorized Nexus Studio repository, channel selection, version comparison and release notes. Download and installation remain disabled during feature development; cryptographic publisher verification and rollback are not implemented. The Development channel reports the latest public `main` commit as source information only; matching the running build revision is unavailable.

## Recovery component progress

Recovery Manager now supports append-only restoration of one object from a checksum-verified snapshot. The object is appended under a recovered name after creating a new protected checkpoint. The current scene is preserved; parent/constraint relationships and selective material/texture restoration are not reconstructed automatically.

## Asset library progress

Asset Library now persists per-file approval state, favorite, tags and description across index refreshes and supports favorite filtering.

## Local provider credential progress

Local provider settings now include an optional endpoint token stored in Windows Credential Manager, explicit token removal, and a model-ID discovery control for OpenAI-compatible /models endpoints. No token is written to provider JSON settings.

## Git LFS progress

GitHub asset downloads now recognize standard Git LFS pointer files and request the actual object through the Git LFS batch API. Download URLs are HTTPS-host checked, transfer is capped at 100 MiB, and returned bytes must match pointer size and SHA-256 before cache write.

## Architecture component progress

Architecture tools now add stair runs, pitched gable roof slopes and railing assemblies from dimensions alongside the wall/opening generator. Each component is created as editable scene objects with type metadata.

## Recovery comparison progress

Recovery Manager can compare the current scene object-name set to a selected verified snapshot and reports objects found only in either version. This is a read-only name comparison, not geometry or material diffing.

## Project context transfer progress

Alice project context can be explicitly exported and imported as a versioned JSON file containing notes, modeling standards and approved decisions. Import writes only to the currently selected project/provider scope. Conversation history and credentials are excluded.

## Classic materials package progress

Texture Studio adds a classic-material package workflow. It bundles an existing COLLADA export, the selected objects’ tagged diffuse/normal/bump/specular image maps and a JSON manifest. Import validates package paths, formats and size limits, extracts maps locally, then applies them to selected objects with matching material names. It does not add viewer-specific face assignments to COLLADA; those remain explicit in the viewer after upload.

## Height map conversion progress

Texture Studio now converts a grayscale height/bump map into an OpenGL-style tangent normal map using wrapped central differences. It preserves the source and refuses to overwrite an existing generated image. It assigns the result to the active Blender material and it can be included in the classic materials package.

## Texture adjustment progress

Texture Studio now provides non-destructive Hue/Saturation/Value and Brightness/Contrast nodes for tagged diffuse maps, with controls in the Shader Editor side panel. The source image remains unchanged and adjustments can be removed.

## Offset preview progress

Texture Studio now creates a separate half-tile offset image for seam inspection in the Image Editor. The source image remains unchanged.

## Asset import safety progress

Asset Library .blend import now displays the available objects and appends or links a selected object with its dependencies, leaving the current project open. It no longer opens an asset project over the user’s current scene.

## Asset thumbnail progress

Asset Library displays generated thumbnails for indexed image files in its browser and keeps source images unchanged. Non-image 3D preview rendering is still pending.

## Recent asset view progress

Asset Library records the last successful import time and offers a Recently Used filter; indexed files can also be reviewed in newest-modified order.

## Door and window progress

Architecture tools now generate framed hinged door panels with a separate swing pivot and window assemblies with frame and glazing. The pivot can be rotated or animated separately.

## Classic map UV progress

Classic diffuse, normal, bump and specular image nodes now receive the mesh UV coordinate output explicitly, both when assigned directly and when restored from a classic materials package.

Texture Studio update: each classic map now routes through its own Blender Mapping node with repeat, rotation and offset controls in the Shader Editor sidebar. This is source-only and does not establish viewer map transfer support.

## Alice reference image progress

Alice Ask now supports one explicitly selected PNG/JPEG/WebP reference image per request. The image is sent only to the provider selected for that prompt, size-capped at 5 MiB, encoded in memory, and omitted from local conversation history.

## Component protection progress

Component Protection panel lets the user mark selected objects Protected or Approved. Both states set custom properties consumed by Alice’s existing target validator. Removing protection requires explicit confirmation.

## Architecture assembly progress

Architecture panel can group selected generated or existing parts into a named Collection assembly while preserving world transforms.

## Collection protection progress

Protection controls can optionally apply a selected protection state to all objects in the selected objects’ collections, covering multi-object assemblies when the user chooses that scope.

## Local connection check progress

Local AI provider settings now optionally perform an explicit test prompt against the configured endpoint/model and report whether a response was returned. The test never switches providers.

## GitHub Asset Library integration progress

Successfully downloaded authorized GitHub assets are registered in the local Asset Library cache with their repository/ref/path provenance and a draft status.

## Alice Live Creation Engine · 2026-12-15

Alice provider communication now runs in a background worker. ChatGPT streamed text is queued to a main-thread timer; local and manual API responses are currently delivered when complete. The Ask panel exposes Advisor, Review, Live Creator and Autonomous Project (bounded assembly) modes. Live Creator applies eligible validated single actions after a recovery copy. Autonomous mode creates a validated assembly one part per main-thread timer tick, with pause/resume, stop/rollback and scene/context conflict checks. Current registry scope remains bounded; see ALICE_LIVE_CREATION_ENGINE.md for implemented limits and remaining roadmap. Source inspection only; no runtime tests, builds, authentication or live provider operations were performed.

Alice's typed action registry now includes setting selected mesh dimensions with range checks and post-change verification; it restores the original scale if Blender cannot meet the requested dimensions. This source change has not been runtime verified.

Alice now has a local, saved-project reference catalog with view labels, optional known dimensions, notes and Source of Truth metadata. A user can explicitly choose one saved reference to attach to a request; it is sent only to the selected provider. Images remain external path references, and Source of Truth is not yet enforced by scene editing. Context export does not package images. Source-only implementation; runtime and provider routing remain unverified.

The standalone scene model now stores backward-compatible per-face material IDs, supports assignment to selected polygons through the validated operation engine, and shows assigned diffuse colors in both CPU and GPU viewport geometry. COLLADA import/export preserves multiple material bindings and diffuse image sidecars per face; focused source regression covers two distinct images through a DAE round trip and undo/persistence. Texture pixels are not yet sampled in the GPU viewport, and boolean results do not transfer face assignments. Source validation only; desktop runtime and actual Aurora Viewer/OpenSim upload remain unverified.

## Avatar Studio · 2026-12-15

Added a toggleable Avatar module and a separate duplicated Avatar Studio workspace. The panel can select a project armature, report basic skeleton structure, import BVH through Blender's bundled importer when available, and configure three project-persistent Action slots with independent names, speeds and loop settings. Preview temporarily assigns the Action and mutes NLA tracks; stop/end restores the prior Action, track mute states and scene frame. Existing COLLADA rig/fitted export and preflight are reused. This is not skeleton compatibility certification. No runtime, playback, importer or OpenSim tests were run. Details and remaining work: NEXUS_AVATAR_STUDIO.md.

Skeleton Manager source increment: added local versioned armature-only packages with bounded package size, sidecar source/license notes and structural metadata, SHA-256 validation, non-replacing append, preferred default selection and structural version comparison. Does not create avatar bodies, assign a skeleton to a project, migrate rigs or certify platform compatibility. Source inspection only; Blender runtime verification remains deferred.

Confirmed new-avatar setup now creates a Recovery Manager snapshot, appends the exact preferred skeleton version and stores its ID/version/checksum in Scene metadata. This is an armature starting point, not a body template. Source inspection only; Blender runtime verification remains deferred.

## Final development expansion · 2026-12-15

The active request narrows new feature implementation to Universal Model Import/Migration and the integrated Update Manager. Earlier Alice and Avatar work is preserved; it is not being restarted.

## Standalone OpenSim DAE support and high-poly import update (2026-12-16)

Added standalone static COLLADA 1.4.1 export in the File and Utilities menus for manual mesh upload through a compatible OpenSim viewer. Export writes meter units, Z-up, object transforms, polygon topology, active UV maps and diffuse colors, using a temporary file followed by atomic replacement. Expanded the importer to accept triangle fans and strips, raised guarded limits to 2 GiB / 10 million vertices / 10 million polygons / 60 million indices / 120 million floats per geometry, streamed mesh XML and removed the full-project copy during import commit. Local Copperwind files of 49.169, 71.197, 183.337 and 443.616 MiB imported. The manor imported 134 meshes, 4,353,726 vertices and 1,451,242 faces in 67.32 seconds; CPU viewport-buffer preparation took 16.60 seconds and free RAM bottomed at 3.98 GiB from 4.29 GiB at launch. A temporary 269.6 MiB exported manor DAE re-imported with identical object/vertex/face counts; total import/export/re-import time was 127.02 seconds. Standalone export is not schema- or viewer-validated; direct grid asset upload, LOD/physics generation, texture transfer, and rigged/fitted export remain incomplete. OpenSim-compatible viewers mediate DAE upload and apply their own LOD/physics workflow; arbitrary DAE files cannot be promised uploadable unchanged.

Initial Universal Import implementation status at that milestone (superseded by the current blocker-resolution checkpoint above): it replaced legacy FBX calls, added multi-file import, bounded BLEND append, Recovery snapshots and failed-import rollback. At that point MAX, Maya ASCII, 3DS and STEP were still blocked. The current source now bundles MAX, 3DS and narrowed Maya ASCII implementations; STEP remains blocked.

Update discovery now runs in a worker thread, handles stable/preview release channels and reports development commits as source-only. Help exposes a stable-channel check. New .NET 8 Windows updater source defines detached RSA signature verification, archive/path/size limits, per-file SHA-256 validation, staging, replacement backups, rollback and restart. The production public key is unset, and signed packages do not exist; the in-app install action remains disabled. This is not a working updater release.

Static integration review confirmed the importer and updater panels are included in the existing Studio registration tuple, File > Import exposes the shared importer operator, Asset Library model imports delegate to that implementation, and Help exposes the update check. Python AST parsing passed for six affected startup modules, the updater project XML parsed, and `git diff --check` passed. No Blender runtime behavior or C# compilation was verified. No installer, release, network authentication, or consolidated runtime/GUI test has been started. See `NEXUS_UNIVERSAL_IMPORT.md`, `NEXUS_UPDATER.md` and `BUILD_STATUS.md`.

## Approved COLLADA controller weight editing - 2026-12-20

Explicitly approved DAE controller weights are now editable through the normal paint/numeric/copy-paste operations. Original controller data and source weights remain immutable; stale source fingerprints fail closed. Both NLG-tested Ruth2 DAE fixtures pass edited normal export, save/reopen, independent parse and numerical checks. Detailed coverage and limitations are in `TEST_RESULTS.md`. Nikki reports that both exact Nexus-produced edited-controller DAEs, the Body and full-avatar outputs, uploaded and worked rigged in NLG. This is user-reported NLG acceptance, distinct from parser/numerical checks. No interactive desktop review was performed.

## Creator-approved DAE-to-Blender rig transfer - 2026-12-20

Added a verified ordered-geometry transfer from an explicitly approved DAE controller to an unbound Blender mesh. The verified pairs in unrigged `Ruth2v4Dev.blend` are `Ruth2v4.dae` -> `Ruth2v4` (10,708 vertices) and `Ruth2v4Body.dae` -> `Ruth2v4Body` (6,227 vertices). Maximum coordinate-component residuals are `5.0103e-6 m` and `5.0231e-6 m`; both pass the `1e-5 m` threshold. Neutral deformation is zero. Nonidentity object/parent transforms and targets with unresolved imported Blender weights remain blocked.

The Avatar weight-transfer UI has an exact verified controller-to-Blender mode and reports topology, vertex order, residual, and palette evidence before explicit approval. The approval is undoable and saved in `.nexus` with source controller and attachment provenance. Normal edited DAE export was independently parsed with `pycollada`; per-mesh palettes contain 97 actually weighted joints, weight error <=`5e-8`, inverse-bind difference <=`2e-6`, geometry <=`2e-6`, UV <=`1e-6`, and materials/face assignments match. The first Body cross-source output was later reported failed in NLG and remains preserved as failed; see the corrected Body acceptance record below.

Binding Review also displays read-only DAE-to-detached-map row comparisons. For Body candidates 0 and 1, 775/6,227 rows differ with maximum joint-weight difference `0.1815635235`. All 18 partial-fixture meshes remain unresolved. No ownership conclusion changed.


## Failed NLG DAE-to-Blender transfer and correction (2026-12-20)

Nikki reports that `Test Output/Ruth2v4Body_CreatorApprovedTransfer/Ruth2v4Body_CreatorApprovedTransfer.dae` failed NLG acceptance: the upload preview showed a sharply distorted arm and the worn body had grossly elongated limb geometry. Its prior verification report now records this failure; the DAE and saved project are preserved unchanged.

Raw XML and independent `pycollada==0.9.3` comparisons establish the cause in the cross-source export path. The DAE-to-Blender correspondence is an approximately 90-degree local-axis rotation. The failed exporter wrote the Blender-local geometry without applying the recorded target-to-controller transform, while retaining source-controller inverse binds and weights. The failed geometry differs from the source DAE by up to `0.686895795 m` in direct coordinates. The export also failed to carry the stored controller bind-global context: it emitted 25 weighted palette joints, 25 joint nodes and 23 skeleton references, while the accepted output has the complete 103-name palette and 26 references. The 25 weighted names and their vertex indices were semantically consistent; palette pruning alone is not established as the cause. The related exporter branch omitted both source-frame geometry conversion and bind-context preservation.

An independent file-based LBS calculation with a 15-degree `L_LOWER_ARM` pose found accepted-versus-failed pose-displacement max difference `4.10281201 m`, mean Euclidean difference `0.199925 m`, RMS `0.820279 m`. This is mathematical comparison of file data, not a viewer test.

The OpenSim Custom exporter now validates the persisted source controller approval, source/controller/binding fingerprints, original DAE attachment hash, bind-shape, object transforms and recomputed ordered geometry correspondence. For this transfer kind it serializes geometry in the DAE controller frame and preserves the exact 103-name source palette plus the controller-derived hierarchy. Stale or unsupported transfer contexts fail closed.

A corrected candidate is saved separately at `Test Output/Ruth2v4Body_CreatorApprovedTransfer_Corrected/`. It was saved/reopened as `.nexus`, exported through the normal serializer, and independently parsed. Positions differ from source ordered geometry by <=`5.0068e-6 m`; inverse binds are exact and all 103 exported global bind transforms match saved controller context within `4.7511e-9` (test tolerance `1e-7`). The palette and 26 skeleton references match the accepted output. In the same 15-degree diagnostic calculation, accepted-versus-corrected pose-displacement max difference is `7.3385e-8 m`, mean `1.7253e-9 m`, RMS `7.6776e-9 m`; this small difference includes the accepted file's prior one-row weight edit, which the corrected candidate intentionally does not include. Weights match the transferred layer within `5e-8`; raw source-row normalization difference is <=`1.0133e-6` (tolerance `2e-6`). UV, materials and face assignments pass independent checks.

Nikki subsequently reported that this exact corrected Body transfer DAE uploaded to NLG and worked perfectly rigged. This is user-reported acceptance of that file only, distinct from parser/numerical checks. Ruth2 Blender candidate-map ownership remains unresolved.

The regression run for the transfer export correction completed with 2/2 focused tests and 462/462 full standalone tests passing, with no failures or skips. Independent parser/numerical findings are limited to file-data checks. Nikki later reported NLG acceptance of the exact corrected Body DAE (SHA-256 `009A944F0FB70A63901EF1E832FD7B596440164683D1BBF9572BE650631A2946`).

A full-avatar transfer DAE is prepared under `Test Output/Ruth2_CreatorApprovedTransfer_FullAvatar/` (SHA-256 `3D78068041FCEE35544D90E9DFD58D61ED3D2EA804F25265F5120E31A536D7F0`; `.nexus` SHA-256 `5FCF4391D1633CB4A81A259E0B068562AEF525AB7175FF69BE394275C6BD900B`). It passed independent COLLADA checks. Nikki now reports that this exact DAE uploaded to NLG and works rigged in-world, and supplied a screenshot showing the avatar worn correctly. The transfer used explicitly approved DAE controller weights on geometry-matched Blender geometry; this does not establish original Blender map ownership. The matching Blender mesh has no armature or unresolved imported weight layer, so no Blender candidate weights were substituted. Parser/numerical, offscreen UI, and NLG evidence remain distinct; this result does not establish universal Avastar, fitted-clothing, or complete Viewer compatibility.

## Canonical SL Viewer BVH animation target (2026-12-20)

Added a distinct Motion animation target from the pinned Viewer 133-bone hierarchy, rooted at `mPelvis` and exported as `hip` through the Viewer alias set. It excludes the separate collision-volume records, remains unbound from mesh-controller skeletons, and rejects target hierarchy edits, extra roots, unsupported names, and unsupported translation channels. A two-second bilateral arm raise/return clip can be authored and exported as Viewer-profile BVH. `pybvh` parsing and FK checks validate structure, timing, converted root translation, raised poses, and return to neutral. Nikki later reported this exact generated BVH worked in NLG after removing her animation overrider (AO). Treat that as user-reported playback acceptance for this file only; it does not establish acceptance of other clips or Viewer configurations, and does not establish `.anim` runtime acceptance. Keep it distinct from the independent parser/FK and offscreen UI evidence.


## User-reported canonical arm-raise BVH acceptance

Nikki reports that `Test Output/SL_Viewer_Canonical_ArmRaise_BVH_Test/SL_Viewer_Canonical_ArmRaise.bvh` worked in Northern Lights Grid after she took off her animation overrider. SHA-256: `A0AAAE5D8D11087D22A363AC2ADF14E8BA931FC5C3DED7E9ECFAE44D5943A8FB`. This is exact-file, user-reported NLG playback evidence only. It is separate from `pybvh` parsing, synthetic sampled-pose validation, and offscreen UI results. No other BVH or `.anim` runtime acceptance is asserted.


## Prepared canonical Viewer looping walk BVH (2026-12-20)

Added a Motion-panel action and verification coverage for a one-second walk-in-place cycle on the independent pinned Viewer skeleton. The clip alternates left/right hip and knee motion, animates the ankles, includes a small vertical pelvis bob, and has no horizontal root travel. The generated BVH passed independent hierarchy, alias, channel, timing, sampled-pose, and endpoint checks. The artifact is available under `Test Output/SL_Viewer_Looping_Walk_BVH_Test/`. Nikki later reported that this exact walk BVH works in NLG; see the separate user-reported acceptance record below.


## User-reported NLG playback acceptance of the looping walk BVH

Nikki reports that `Test Output/SL_Viewer_Looping_Walk_BVH_Test/SL_Viewer_Looping_Walk.bvh` works in Northern Lights Grid. The file SHA-256 is `3CAE625B9C5B6D9B5D7DB8C9BE6CCA6A1E3BEF6E2F7E7480FC781EF0487840F2`. No additional upload conditions are asserted.

This user-reported in-world result applies to this exact BVH only. It is distinct from independent `pybvh` parsing, synthetic pose/FK validation, and offscreen Motion UI tests. The cycle's terminal pose matches its first motion sample, enabling seamless looping; BVH itself does not encode a loop flag, so looping is a separate upload setting. This does not claim acceptance of other clips, skeletons, or Viewer configurations, and does not establish `.anim` playback acceptance.

## Local `.anim` playback slice (2026-12-20)

Added Motion-panel import and local playback for supported Second Life `.anim` tracks on the separate pinned canonical Viewer skeleton. Exact joint-name resolution and target validation prevent accidental use with imported DAE controller rigs. A production playback regression samples five times through the same OperationEngine preview calls used by Motion: expected canonical walk poses change and return to neutral while a read-only imported `Ruth2v4Body.dae` remains unresolved, unbound, and unchanged. No `.anim` fixture was available; animation bytes are Nexus-generated. Focused tests: 50 passed; full standalone suite: 478 passed, with zero failures or skips. This is separate from user-authored file validation, desktop visual review, Viewer runtime, and NLG playback; none of those are claimed.
# Current product identity

The application is now **Nexus Studio**, developed by Aurora Systems with
Nyx, the assistant formerly called Alice. The current standalone UI and native source branding use this name and
the updated `Nexus_Emblem_Clean.png` / `Nexus_Banner.png` artwork. Existing data
keys and dated history remain under their original identifiers for
compatibility and accurate historical records.
