# Aurora Nexus Module Status

## Native Aurora Modeling editor — 2026-12-15

**Partially implemented in source; native compilation and runtime verification deferred.** `SPACE_AURORA` has persistent tabs/modes and now consumes an Alice scroll-to-bottom request after panel layout. The Alice textbox API supports opt-in Enter submission while Shift+Enter remains multiline; the Aurora composer enables this behavior. The Scene Explorer can be collapsed into a native Aurora area and reopened while retaining the Outliner space. Existing command-panel tool buttons in supported modeling namespaces route to the marked active View3D via a bounded property dispatcher. The GUI-only first-run initializer now schedules the native workspace builder.

Added native source-check coverage at `tests/python/aurora_interface_native_test.py` and a separate manual-only Windows compile/validation workflow at `.github/workflows/aurora-native-validation.yml`. No native build or GUI validation has run. The workflow has not been dispatched. Missing LFS objects at the pinned Windows dependency revision and the absent local MSVC toolchain remain unresolved externally.

## Modeling interface native editor update

`SPACE_AURORA` and its RNA, region, CMake and editor registration are **Implemented in source**. The command panel has six horizontal tabs and no View3D canvas; Alice is a distinct editor area with a multiline textbox. The Scene Explorer is the native Outliner. Four separate View3D areas are arranged in Modeling, with Layout as the single-view workspace. **Verification deferred**: no native build or GUI was available. Whole Scene Explorer collapse/reopen, auto-scroll/stream behavior and View3D-context routing for all hosted tools remain incomplete. Detailed status: `AURORA_MODELING_INTERFACE.md`.

Implementation status describes current source additions. **All Phase 2 runtime and UI testing is deferred** until Nikki says feature additions are complete.

| Module | Implementation | Verification | Remaining work |
|---|---|---|---|
| Module Manager | Partially implemented | Verification deferred | Shared services, dependency diagnostics beyond prerequisite status, full preference integration; lazy unloading is incompatible with current built-in class registration |
| Modeling / OpenSim Studio | Partially implemented | Source-integrated; runtime/visual verification deferred | New-project Modeling setup creates four independent VIEW_3D areas, converts the right Properties area into a horizontal-tab command host, retains Outliner Scene Explorer, and switches to/from Layout single view. The command host remains a Python View3D UI region with one vertical Command category strip; it is not a native editor. Saved-project layouts are not rewritten at startup. |
| Alice Assistant | Partially implemented | Source-integrated; runtime/visual verification deferred | Alice is also embedded below the active command tools so it remains visible while changing command tabs. The composer remains single-line, conversations are session-only, and scroll positioning, persistent thread restore, broader native operations, visual awareness and expanded protection remain |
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
