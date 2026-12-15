# Build status

## Current final-development gate - 2026-12-15

The owner-authorized sequence permits compiling only after Universal Import and updater implementation plus integration review are complete. That gate is not yet cleared. No native compile, updater compile, installer build, release workflow, installation or GUI test has been started in this phase.

Environment discovery: Windows 11 Home x64; no msbuild, iscc, Blender executable or .NET SDK was detected. dotnet is present but reports no installed SDK. Five required library submodules remain uninitialized and git lfs ls-files lists no tracked LFS objects. No dedicated VM, Windows Sandbox, WSL GUI or hypervisor environment was found; optional Windows feature discovery required elevation and was not changed. Do not populate submodules or install system-wide build tooling as part of source work.

The host installation is not an approved test target. If stronger isolation remains unavailable after build tools are provisioned, request Nikki's explicit approval before any dedicated local install. No installer should be run on the ordinary Windows environment.

- Baseline published runtime preview: https://github.com/badwolf5213/blender/releases/tag/aurora-runtime-preview-4f88a6bd9328-49431466693-1
- Baseline runtime preview CI: https://github.com/badwolf5213/blender/actions/runs/49431466693 (build and publish succeeded).
- Full source build: https://github.com/badwolf5213/blender/actions/runs/49429672283 (asset recovery and dependency stage completed; compiling at review time).
- Development branch: main. Only module smoke workflow triggers on this branch; no automatic full compilation or release from routine changes.

Studio milestone 2 CI succeeded on Windows/Linux. New Studio preview packaging uses verified upstream 5.3.0 runtime with native startup integration and tests installed application. Full source build from previous branch remains independent; no automatic full recompile on development branch.

Prior Studio preview run 49433621459 succeeded; full native build 49429672283 was still compiling. Nexus packaging is a separate workflow and does not cancel the existing builds.

### Nexus 1.0.0 preview
Prior Studio release remains available, unchanged. Branding source e44870c; packaging 9e8193f; launcher diagnostic 1a600f8. Initial Nexus packaging run 49436477245 failed before installer generation; publish skipped. Retry with diagnostic logging: https://github.com/badwolf5213/blender/actions/runs/49436710088. Full earlier native compile 49429672283 remains independent. No Bforartists changes.

1.0.2 installer failed in C# compilation due to relative source path (run 49440061700); corrected absolute path in 1.0.3. 1.0.3 adds packaged JWT/cryptography dependencies matched to bundled Python version. Build pending.

1.0.4 Windows preview build requested after GitHub source commit. Prior 1.0.3 build left running; no cancellations.

**Current development gate:** After the current feature implementation and integration review are complete, the attached directive authorizes source/regression verification, native Windows compilation, updater compilation and installer work, subject to available tools and isolated environment requirements. Older hold entries below are historical and superseded by this conditional directive.

Checkout inspection: all five `lib/` platform-library submodules are declared but uninitialized in this clone. `git lfs ls-files` reports no tracked LFS objects. Populate only the required library submodule when full native build work is authorized.

## Development update · 2026-12-14

Blender 4.3.2 headless module tests only. No builds, workflow edits or packaging. The hold remains in effect.

## Development update · 2026-12-15

Materials / UV source milestone added. Python syntax compilation passed. No installer or release build was started. Packaging hold remains active.

## Phase 2 update · 2026-12-15

Phase 2 Module Manager source committed without launching any build or packaging workflow. Python syntax compilation completed locally. Packaging hold remains active.

Module dependency correction: GitHub Workspace now declares its Modeling prerequisite. Module toggles enable required modules and disable enabled dependents when a prerequisite is disabled. The manager reports when stored settings leave a module unavailable. Source inspection only; runtime verification remains deferred. No build, test, or packaging workflow was started.

Recovery correction: unreadable module settings now display defaults but refuse writes, preserving the file until repaired. Runtime verification remains deferred.

Update Manager source correction: the Development channel now displays the latest public `main` commit and labels it as source-only. No download/install behavior was added. Source inspection only; runtime network behavior remains unverified.

Alice Live Creation Engine source increment: provider calls moved off Blender's UI thread; ChatGPT deltas are forwarded to the main-thread UI; Advisor/Review/Live Creator/bounded Autonomous modes are selectable; bounded assemblies execute one part per main-thread timer with pause, stop, conflict checks and rollback. Runtime and GUI testing remains deferred. No build or package was started.

Alice typed actions now include selected-mesh dimension edits with bounded input and restore-on-verification-failure. Runtime verification remains deferred.

Alice has a project-local external reference catalog with optional dimensions and Source of Truth metadata; a single image is attached only after request-level selection. No images are embedded into the .blend or automatically transmitted. Runtime verification remains deferred.

Alice's typed action registry now creates and assigns a new traditional diffuse-color material to a selected mesh after a recovery copy; shared mesh data and material-name replacement are rejected. Runtime verification remains deferred.

Avatar Studio source increment: toggleable module, duplicated workspace, structural armature summary, guarded BVH import through Blender's bundled importer, and three persistent project Action slots with speed/loop controls and temporary preview/restore. No animation/runtime test, build or package was run.

Avatar Studio skeleton library increment: armature-only version packages, sidecar source/license and structural metadata, SHA-256 validation, safe non-replacing append, preferred local default and structural version comparison. Source review only; no Blender runtime test, build or package was run.

Avatar setup increment: confirmed setup checkpoints the saved project, appends the exact preferred skeleton version and stores its ID/version/checksum as project scene metadata. It creates an armature starting point only. Source review only; no runtime verification, build or package was run.

## Phase 2 update

Recovery Manager source development committed. No build or packaging workflow started. Testing is intentionally deferred until the implementation work is complete.

## Expansion 03 progress

Asset Library and Recovery Manager source changes committed without running build workflows. Testing remains deferred until implementation milestones are added.

## Phase 2 implementation progress

LSL Script Studio and Texture Studio source modules added. No builds or packaging workflows started. Testing remains deferred until feature implementation is complete.

LSL Studio update: added multi-text selection, notecard open/save, starter templates and a separate-copy formatter. Source inspection only; tests and GUI behavior remain deferred.

## Expansion 10 progress

Performance Analyzer source module added; no build or packaging workflow started. Testing remains deferred.

## Expansion 09 progress

Safe OAR/IAR archive inspection source added. No build or packaging workflow started.

## Phase 2 implementation progress

Architecture wall tool and classic texture map assignment added to source. No tests or builds started.

## Local provider progress

Local AI endpoint source added. No service activation, server changes, builds or packaging occurred.

## GitHub asset progress

GitHub asset download source added. No live authorization or network transfer has been tested; no build or packaging workflow started.

## Migration progress

Batch migration source added. No builds or packaging started.

## Update Manager progress

Update discovery source added. No packaging or release workflows started.

## Recovery component progress

Append-only recovery component source added. No tests/builds started.

## Asset library progress

Asset metadata and favorite controls added without builds or packaging.

## Local provider credential progress

Protected local endpoint token storage and model discovery source added. No tests or builds started.

## Git LFS progress

Git LFS object fetch and integrity checks added to source. No tests or live GitHub operations were run.

## Architecture component progress

Additional architecture generators added. No tests or builds started.

## Recovery comparison progress

Snapshot object-list comparison added. No tests or builds started.

## Project context transfer progress

Alice context transfer controls added; no test/build/package action.

## Classic materials package progress

Classic map package export/import source added. No testing, builds or packaging workflows started.

## Height map conversion progress

Height-to-normal converter added to source. No tests or builds started.

## Texture adjustment progress

Non-destructive diffuse adjustment source added. No tests or builds started.

## Offset preview progress

Texture offset preview source added. No tests/builds started.

## Asset import safety progress

Safe .blend object import added to Asset Library. No testing or builds started.

## Asset thumbnail progress

Image thumbnail display added. No tests/builds started.

## Recent asset view progress

Asset recency controls added. No tests/builds started.

## Door and window progress

Door and window generators added. No tests/builds started.

## Classic map UV progress

UV coordinate wiring added to classic map assignment/import. No testing/builds started.

Independent diffuse/bump/normal/specular map transform nodes and UI controls are now present in source. Runtime, undo and viewer appearance checks remain deferred.

## Alice reference image progress

Single-image Alice vision input added. No builds or tests started.

## Component protection progress

Component Protection UI added. No testing/builds started.

## Architecture assembly progress

Collection assembly grouping added. No testing/builds started.

## Collection protection progress

Collection-scope protection added. No tests/builds started.

## Local connection check progress

Explicit local endpoint test action added. No live endpoint request or tests performed.

## GitHub Asset Library integration progress

GitHub download registration in Asset Library added. No live transfers/tests/builds.
