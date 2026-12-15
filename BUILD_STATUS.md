# Build status

## Current final-development gate - 2026-12-15

The owner authorized compiling after Universal Import and updater implementation plus integration review are complete. That source gate remains open. No native compile, updater compile, installer build, release workflow, Aurora Nexus installation or GUI test has been started.

### Exact Windows toolchain

| Tool | Required/current selection | State |
| --- | --- | --- |
| Visual Studio Build Tools | 2022 17.14.47; MSVC toolset at least 19.44.35216; MSBuild; repo `build_files/build_environment/windows/vsconfig` | Not installed; machine-wide admin action required |
| Windows SDK | 10.0.26100 (serviced package 10.0.26100.9457) | Included in requested Build Tools workload; `.vsconfig` corrected from stale 22621 to 26100 |
| CMake | 3.31.7 (Blender Windows dependency setup pin) | Installed per-user under `%LOCALAPPDATA%\Aurora-Nexus\BuildTools\cmake` and version checked |
| .NET SDK | 10.0.405, pinned by updater `global.json` | Installed per-user under `%LOCALAPPDATA%\Aurora-Nexus\BuildTools\dotnet` and version checked |
| Inno Setup | 7.1.1 | Installed per-user. Commercial use requires a commercial license; obtain it before compiling the Aurora Nexus installer |
| Python | Bundled Python 3.13.13 from `lib/windows_x64`; CMake requires >=3.13 | Library checkout still in progress. System Python 3.11.9 is not the target build Python |
| Native dependencies | Blender's pinned Windows x64 library submodule plus compiler/SDK components selected by repo configuration | Checkout still in progress; do not build until complete |

Visual Studio installation command (run in an **Administrator PowerShell** opened by Nikki):

```powershell
winget install --id Microsoft.VisualStudio.2022.BuildTools --exact --version 17.14.47 --scope machine --source winget --accept-source-agreements --accept-package-agreements --disable-interactivity --override '--wait --quiet --norestart --installPath "C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools" --config "C:\src\Aurora-Nexus\build_files\build_environment\windows\vsconfig"'
```

Nikki authorized this installation, but the session's execution policy rejected the elevated request before the installer ran. Do not use an alternate privilege mechanism.

The already installed user-scope tools were installed without changing the machine PATH. Inno Setup reinstall command, if needed:

```powershell
winget install --id JRSoftware.InnoSetup.7 --exact --version 7.1.1 --scope user --source winget --accept-source-agreements --accept-package-agreements --disable-interactivity
```

CMake 3.31.7 came from Kitware's official Windows x64 portable ZIP and was checked against the published SHA-256 before extraction. .NET SDK 10.0.405 came from Microsoft's official `dotnet-install.ps1` with `-Version 10.0.405 -NoPath`. Both versions were queried after installation.

### Host and isolation

Windows 11 Home x64; MSI Cyborg A17 AI B2HWEKG; Ryzen 7 260 (8 cores/16 threads); 16 GB RAM; Radeon 780M plus NVIDIA RTX 5050 Laptop GPU (4 GB); 1 TB NVMe with approximately 468 GB free at inspection. No existing VM, Windows Sandbox, VMware/VirtualBox install or WSL GUI distribution was found. The hypervisor-present flag is inconclusive; no BIOS or Windows virtualization settings were changed. The host is not an approved GUI test target. If no authorized remote GUI environment becomes available, Nikki must approve a dedicated local test install using separate app/config paths, temporary project data and synthetic user data before installation.

Five platform-library submodules point to Blender's official upstream project and pinned commits. During this work, GitHub Desktop fast-forwarded local `main` from requested base `fed71c29` to merge commit `8daf2196` and started a recursive submodule checkout. That user-initiated operation is still active; do not start another submodule command. Exact revisions are recorded in the parent gitlinks, but populated contents and LFS integrity remain **Verification deferred** until GitHub Desktop finishes. No build or consolidated test was run. No paid cloud resources, normal-user install, live grid or Rain operation occurred.

The complete native library version table is `lib/windows_x64/deps.md`, pinned with that submodule revision. The clean-VM helper `build_files/build_environment/windows/vmprep.cmd.txt` also lists Meson 1.9.1, CUDA 12.8.0, HIP SDK 7.1.51803 and a legacy VS 2010 redistributable for dependency-building scenarios. It explicitly targets a clean VM and must not be run on this laptop. Do not install these optional dependency-build tools unless source configuration proves they are needed for the selected application build.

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
