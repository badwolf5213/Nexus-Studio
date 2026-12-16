# Aurora Nexus Module Status

## Blender-free desktop transition — 2026-12-16

**Initial UI shell implemented in source; limited local runtime and visual smoke check complete.** A PySide6 Essentials 6.12.1 desktop launched in an isolated temporary environment. Startup, docked Scene Explorer/command/Alice panels, six horizontal command tabs, a rendered and created box, Single/Quad controls, maximize, and restore were observed. Four separate renderer-independent viewport states drive the canvases. This is an early shell, not a user test build: CPU QPainter performance, navigation, 2-/3-view behavior, save/reopen, import, editing beyond primitive creation, and deployment remain to be checked. Alice and Motion are honestly marked as not yet migrated; the existing Alice authentication/inference path has not been connected to the standalone runtime. Embedded-media projects open read-only. See `AURORA_STANDALONE_FOUNDATION.md` for feature coverage and known gaps.

**Additional standalone source milestone — font text and display units (2026-12-16):** The Create tab accepts local TrueType/OpenType font files and creates extruded editable text meshes. The viewport header selects meters, centimeters, or inches; dimensional controls convert on unit changes while scene values remain meters. The choice is kept in local settings and saved in new `.nexus` files; older files without the optional field default to meters. A Qt offscreen check created and validated a 2,310-vertex text mesh, confirmed closed edge topology for several real-font strings, and confirmed unit conversions. The full standalone source suite passed 78 tests, including project unit round-trip/legacy defaults, custom-mesh result, undo/redo, and invalid-geometry rollback. Font diversity and the updated controls still need visual GUI review. Text is baked geometry and the source font is not packed; see the foundation and known-issues documents.

## Native Aurora Modeling editor — final source pass — 2026-12-15

**Implemented in source; native runtime verification deferred.** Scene Explorer and Alice collapse through shared boundary movement, retain their actual editor areas, restore the saved boundary, and synchronize visibility between the Modeling and Layout workspaces. Alice header Send/Stop controls stay accessible, account/context settings are separate from conversation, and streamed content follows only when the reader was already at the latest message. View3D dispatch now has a narrow allowlist for scene-dependent Aurora import/export, recovery, asset append, performance, preflight, skeleton and named Texture Studio operations, with generic image operations excluded. Background save/reopen and dispatch regression coverage is prepared, not executed. Native GUI behavior, minimum-area geometry, multi-workspace panel restoration and actual operations remain unverified.

The native Windows validation workflow remains manual-only and was not dispatched. The pinned libraries require ~6.97 GiB for LFS objects before working-copy/build storage; documented standard hosted Windows runners provide 14 GB SSD. Adequate non-billed Windows runner capacity and successful retrieval of exact pinned LFS objects remain blockers. See `AURORA_MODELING_INTERFACE.md` and `BUILD_STATUS.md`.

## Native Aurora Modeling editor — 2026-12-15

**Partially implemented in source; native compilation and runtime verification deferred.** `SPACE_AURORA` has persistent tabs/modes and now consumes an Alice scroll-to-bottom request after panel layout. The Alice textbox API supports opt-in Enter submission while Shift+Enter remains multiline; the Aurora composer enables this behavior. The Scene Explorer can be collapsed into a native Aurora area and reopened while retaining the Outliner space. Existing command-panel tool buttons in supported modeling namespaces route to the marked active View3D via a bounded property dispatcher. The GUI-only first-run initializer now schedules the native workspace builder.

Added native source-check coverage at `tests/python/aurora_interface_native_test.py` and a separate manual-only Windows compile/validation workflow at `.github/workflows/aurora-native-validation.yml`. No native build or GUI validation has run. The workflow has not been dispatched. Missing LFS objects at the pinned Windows dependency revision and the absent local MSVC toolchain remain unresolved externally.

## Modeling interface native editor update

`SPACE_AURORA` and its RNA, region, CMake and editor registration are **Implemented in source**. The command panel has six horizontal tabs and no View3D canvas; Alice is a distinct editor area with a multiline textbox. The Scene Explorer is the native Outliner. Four separate View3D areas are arranged in Modeling, with Layout as the single-view workspace. **Verification deferred**: no native build or GUI was available. Whole Scene Explorer collapse/reopen, auto-scroll/stream behavior and View3D-context routing for all hosted tools remain incomplete. Detailed status: `AURORA_MODELING_INTERFACE.md`.

Implementation status describes current source additions. **All Phase 2 runtime and UI testing is deferred** until Nikki says feature additions are complete.

| Module | Implementation | Verification | Remaining work |
|---|---|---|---|
| Live Mesh / Aurora Viewer integration | Not started | Not verified | Must-have standalone feature. Initial read-only review found the local NLG Viewer already implements a loopback Live Mesh receiver and bundles a Blender-side sender add-on. Build an Aurora-owned sender/exporter against its verified protocol; determine whether Viewer-side plugin changes are actually required. Review licensing, capabilities, compatibility and safe test requirements before implementation. See `AURORA_LIVE_MESH.md`. |
| Module Manager | Partially implemented | Verification deferred | Shared services, dependency diagnostics beyond prerequisite status, full preference integration; lazy unloading is incompatible with current built-in class registration |
| Modeling / OpenSim Studio | Partially implemented | Native source integrated; compile/runtime/visual verification deferred | Native SPACE_AURORA command editor has six horizontal tabs, separate Alice area, Outliner Scene Explorer and separate four-view/single-view workspaces. Collapse/reopen now moves shared boundaries and synchronizes per-project visibility; viewport settings and saved project layouts remain native. Actual modeling/import/export operations require runtime coverage. |
| Alice Assistant | Partially implemented | Native source integrated; compile/runtime/visual verification deferred | Dedicated conversation area, session-local history, multiline composer with Enter/Shift+Enter source handling, conditional stream-follow, persistent header Send/Stop, provider/mode controls and separate account/context settings. Keyboard, stream, provider continuation during collapse, task operations and GUI behavior remain unverified. |
| ChatGPT sign-in | Implemented in source | Live account test pending | Business workspace eligibility and Windows interactive verification |
| Local AI | Partial | Not tested | Live Rain connection, capability discovery, streaming and local-only routing controls |
| GitHub Workspace | Partially implemented | Live App authorization pending | Review/branch workflows, push and commit, progress/cancel, transfer limits and platform validation |
| Project Recovery | Partial | Not tested | Component groups/relationships, geometry/material diff, crash recovery, NAS backups, thumbnails |
| Asset Library | Partially implemented | Verification deferred | 3D previews, persistent thumbnail cache, collections, dependency tracking, stronger duplicate detection |
| Texture Studio | Partially implemented | Verification deferred | Layered image editing, masks/recoloring, seamless edge repair, atlas tools and viewer validation of classic material packages |
| LSL Script Studio | Partially implemented | Verification deferred | Syntax highlighting, autocomplete, function reference, reusable libraries, configurable compiler and grid validation |
| Architecture Tools | Partial | Not tested | Modular buildings, detailed doors/windows/trim, collision, assemblies and alignment validation |
| OAR/IAR Archive Manager | Partial | Not tested | Object/asset reconstruction, permissions, dependency resolution, round-trip validation |
| Performance Analyzer | Partial | Not tested | Evaluated geometry, LOD, physics, texture-content deduplication, verified viewer data |
| Universal Model Import | Partially implemented | Verification deferred | Empty/untouched unnamed scenes now import without saving; meaningful unsaved scenes create a temporary verified recovery copy, saved projects get a protected snapshot, and Asset Library shares this path. Runtime recovery test remains unrun. STEP remains blocked pending a verified redistributable runtime; drag/drop, cancellation, detailed conversion reports and fidelity validation remain |
| Update Manager / Updater | Partially implemented | Verification deferred | Async stable/preview/development discovery, resumable package download, full/incremental signed package generation and fail-closed apply source exist; trusted production key, signed package publishing, app handoff, compilation, startup health rollback, preferences/history remain blocked or incomplete |
| Avatar, Clothing and Animation Studio | Partially implemented | Verification deferred | Body templates, NAS/Asset Library/GitHub sources, safe migration, clothing/rigging workflows, reusable cross-project animation defaults, deformation inspection, Alice operations and verified animation export. Local armature-only packages, checksum/default/version comparison and confirmed checkpointed new-avatar armature setup with project assignment record are in source. |

## Current boundaries

- No test phase has begun for the Phase 2 additions.
- ChatGPT and GitHub live account operations have not been certified.
- Rain has not been contacted or modified.
- The GitHub Workspace declares Modeling as a prerequisite. Enabling a dependent enables its prerequisites; disabling a prerequisite disables active dependents. Runtime persistence and visibility checks remain deferred.
- If the module settings JSON is unreadable, defaults are displayed and module toggles refuse to overwrite the file. Repair behavior still needs runtime review.
- Normal/specular map node assignment exists, while viewer-specific OpenSim package transfer remains unresolved. No PBR workflow is planned.
- Update Manager discovers stable/preview releases, downloads matching update ZIP assets with pause/resume, and reports the latest public `main` commit as source information for the development channel. It cannot compare the running build's source revision. Separate packer/updater source supports full and base-specific incremental signed packages, deletions, fail-closed RSA verification and install-error rollback; production signing, app handoff, health rollback and preference migration are incomplete.
- Alice's current bounds and the continuation roadmap are tracked in ALICE_LIVE_CREATION_ENGINE.md.
- Avatar Studio source scope and deferred implementation are tracked in AURORA_AVATAR_STUDIO.md.
- OAR/IAR tooling currently inspects and safely extracts archives without reconstructing region objects.
- Autodesk MAX, 3DS and narrowed Maya ASCII upstream importer source is bundled and routed through Universal Import; runtime/fixture verification is deferred. STEP remains blocked pending a verified redistributable CAD dependency. See `AURORA_UNIVERSAL_IMPORT.md`.
- Build tools and testing environment status is maintained in `BUILD_STATUS.md`; source integration remains unverified until runtime validation.
