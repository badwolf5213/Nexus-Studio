# Build status

## Current status (2026-12-23)

- Newest test build: portable **0.1.58**, a diagnostic build that skips the graphics card. It is a private draft release on GitHub and has a local copy in `Test Builds/Nexus-Studio-Test-Build-20261223-9-Safe-Graphics`. It opened normally on the Windows laptop.
- Known problem in 0.1.58: clicking a visibility checkbox in the Scene Explorer can crash it. Fixed in the source, not yet in a build.
- Not in any build yet: that crash fix, faster editing, and the view rotation arrows and rings.
- GitHub Actions minutes are used up, so builds move to Jenkins or a Windows PC. See `build_files/standalone/JENKINS.md`.
- The next test build will be 0.1.59 plus its Git commit ID, for example `0.1.59.5fbf3808`. Versions are `release.feature.bugfix.commit`; the finished foundation becomes 1.0.0. There is no installer; installers wait until features are finished.
- A build that uses the graphics card still needs a careful check on Windows.

Entries below are dated history. They describe the app as it was then, including the assistant under its earlier name, Alice.

## Standalone Windows test build - 2026-12-17

Built local one-folder executable from `Nexus-Development` commit `3d893c229488fd4b5cef479cc5ccd44fa8b9de05` using the pinned isolated Python environment and `build_files/standalone/build-standalone.ps1`. Output: `C:\src\Aurora-Nexus-Standalone-Test-Build-20261217\NexusStudio\NexusStudio.exe` (5,321,019 bytes); 259 runtime files, 146,317,230 bytes total. The build includes Qt OpenGL, NumPy, Zstandard, Mapbox Earcut, the Manifold3D compiled extension, Nexus artwork and runtime license notices. PyInstaller emitted its optional-module analysis report and warned that `manifold3d` is a compiled module rather than a package; its required `.pyd` is present in the output. No Blender executable/runtime is staged by this build script. The executable has not been launched after this build, so startup, graphics-driver behavior and interactive modeling remain for Nikki's test. This is an unpackaged local development build, not an Alpha ZIP, installer or release. No GitHub Actions workflow was dispatched.

Authorized native validation [run 49717455847](https://github.com/badwolf5213/Nexus-Studio/actions/runs/49717455847) passed dependency integrity, toolchain setup, and CMake configuration, then pinpointed the `makesrna` access violation to registering `SpaceNexus.active_tab` enum items. The items were declared as fixed-size arrays passed to Blender's length-delimited `Span` API but incorrectly included a null-identifier C sentinel; the builder indexes every Span entry and dereferences that null identifier. Removed the sentinels from both Nexus enum item arrays. This is the root-cause source correction; it awaits the single authorized follow-up native run. The exact library pin remains `877c39f494ea17402a1d9ce8cc078bddb754cc74`. The engine, runtime and interface tests did not run in #11. No application package, installer, or release was created.

## Authorized native compilation results — 2026-12-15/16

The corrected preflight in [run 49711931375](https://github.com/badwolf5213/Nexus-Studio/actions/runs/49711931375) passed checkout, retrieval and `git lfs fsck` of the exact pinned Windows Release libraries, runner/toolchain checks, CMake setup and native configuration. It built `makesrna.exe` successfully and the corrected DLL search path allowed the generator to start. Preflight then failed because its manually supplied DNA directory omitted the trailing path separator; `parse_dna_headers` concatenates that directory and `DNA_ID.h`, producing `...makesdnaDNA_ID.h`. The ordinary CMake custom command already passes the separator. The workflow preflight now adds the platform directory separator and checks `DNA_ID.h` before invocation. Full engine compilation and runtime tests were skipped in this run. This source correction requires another authorized manual run.

The next [run 49713754261](https://github.com/badwolf5213/Nexus-Studio/actions/runs/49713754261) confirmed the separator fix: `makesrna` parsed DNA and reached RNA definitions through `rna_sequencer.cc`, then raised an access violation while defining `rna_space.cc`. This narrows the remaining generator fault to that RNA definition stage (the detailed Nexus-specific trace was not yet present). Full compilation and runtime tests remained skipped. Opt-in markers around each Nexus `Space` registration/property definition are now added so the next run identifies the exact failing operation.

Two manual validation runs have now reached the native Release compile; both stopped before runtime staging. [Run 49691157112](https://github.com/badwolf5213/Nexus-Studio/actions/runs/49691157112) exposed three source API errors (`StructBuilder` / `FunctionBuilder` do not provide `add_boolean`). Those calls were corrected to Blender's supported `add_bool` API and committed as `02edbddc` and `3a43b9d2`.

[Run 49698776230](https://github.com/badwolf5213/Nexus-Studio/actions/runs/49698776230) passed the complete dependency and configuration gate, built `makesrna.exe`, then the RNA generator exited with a Windows `Access violation` while generating `rna_ID_gen.cc` and the remaining RNA outputs. MSBuild continued unrelated targets for about another 45 minutes before failing the install build. The standard runner exposed 8 GiB RAM and 71.1 GiB free before LFS retrieval (68.39 GiB after verified checkout and temporary LFS-cache removal); the exact pinned Release dependency set, 704 LFS objects / 2.21 GiB, passed `git lfs fsck` at `877c39f494ea17402a1d9ce8cc078bddb754cc74`. Visual Studio 2022/MSVC, Windows SDK, CMake 3.31.7, Python 3.13.13 and native CMake configuration all passed.

The follow-up [run 49709509711](https://github.com/badwolf5213/Nexus-Studio/actions/runs/49709509711) exercised the early preflight. It built `makesrna.exe`, then the standalone invocation exited with `0xc0000135` (required DLL not found) because it did not yet reproduce CMake's Windows `PLATFORM_ENV_BUILD` PATH. The workflow now reconstructs that PATH from the selected MSVC toolset, pinned `lib/windows_x64` DLL directories and runner PATH before running `makesrna`. The opt-in `NEXUS_MAKESRNA_TRACE` remains enabled to report the exact registration or generated-file boundary. This correction is source-only and awaits the next authorized-workflow attempt. No native runtime was staged, so smoke/interface tests remain unrun; no Alpha package, installer or release was created. The manual workflow still uses only the standard `windows-2022` runner and exact dependency pin.

## Native Windows validation attempt — 2026-12-15

The authorized manual workflow run [49689192669](https://github.com/badwolf5213/Nexus-Studio/actions/runs/49689192669) reached dependency setup. The standard `windows-2022` runner accepted the 7.5-GiB memory guard, removed the unrelated Android SDK, retrieved the exact Windows library pin `877c39f494ea17402a1d9ce8cc078bddb754cc74`, and passed LFS integrity verification. It also passed the MSVC/Windows SDK checks. Configuration and compilation did not start: PyPI does not publish `cmake==3.31.7`; pip left the runner's CMake 3.31.6 executable on PATH and the version gate correctly stopped the job.

The CMake step now retrieves the exact Kitware v3.31.7 Windows x64 ZIP and official SHA-256 list, verifies the archive hash before extraction, then prepends only that verified executable to PATH. This source correction has not yet been exercised by a workflow. There is no compilation or runtime test result yet. The workflow remains manual-only and has no package, installer or release step.

## Native Windows build infrastructure — 2026-12-15

Historical pre-dispatch assessment; superseded by the attempt recorded above. GitHub Actions extension 0.34.0 in VSCodium recognized the workflow and reported no Problems; this validates editor/schema diagnostics only, not server execution.

The Windows dependency pin remains exactly `877c39f494ea17402a1d9ce8cc078bddb754cc74`. Source inspection counted 1,260 LFS objects (6.97 GiB total). A Release-only checkout excludes 556 debug/symbol objects (about 4.76 GiB) and verifies all selected objects with Git LFS integrity checks. The remaining Release LFS payload is about 2.21 GiB. The workflow limits LFS transfer concurrency, removes the verified duplicate LFS cache after checkout, and computes the transfer floor dynamically. Release-only CMake configuration is selected; Debug libraries and Debug runtime installation are not requested.

The mirror bug is fixed: `git submodule sync` runs once before selecting mirrors, because it resets the local URL to `.gitmodules`; the workflow now applies both the superproject URL override and initialized submodule `origin` after that synchronization. It retries both official Blender Git/LFS endpoints and rejects any revision mismatch.

Runner sizes are plan/repository dependent: this private repository's `windows-2022` job gets 2 vCPU and 8 GiB RAM. GitHub documents 14 GB SSD for standard private Windows runners. The Windows Server 2022 image changelog confirms a D: ReFS volume, but does not guarantee its size or free capacity; older 150 GB/147 GB measurements are historical and are not used as a current guarantee. The workflow measures actual workspace/temp volumes before and after LFS checkout and recognizes when roots share a volume; it removes the documented Android SDK only if it shares a build volume. A repository Settings check found no configured self-hosted runners.

**Disk minimum:** the selected 2.211-GiB LFS payload plus a 0.129-GiB largest object yields a 4.551-GiB dependency-transfer floor (object store + hydrated working files + one in-flight object). This is additional to the already checked-out source, and it assumes sequential LFS transfers. The cache is then removed, leaving about 2.211 GiB of hydrated libraries. If source and build use the same physical volume, all checkout, build-tree and temporary runtime bytes compete for that same free-space pool. The CMake intermediate and installed-runtime peak has not been measured because native compilation is on hold; the workflow logs actual volume capacity, but no verified total build minimum can be stated before an authorized compile. The previous 18/25 GiB floors were unsupported and are removed.

**Cost:** standard hosted runners do not require purchasing a larger runner. Because this repository is private, usage draws on the account's included Actions minutes and may be billed after the allowance; remaining allowance/budget was not exposed in the repository settings check. A no-additional-charge run therefore depends on available included minutes and spending limits.

The exact Windows library pin and all existing Nexus source/authentication/branding remain unchanged. No compile, workflow dispatch, package, installer or release was initiated. The preview workflow is unchanged.

## Native editor compilation gate — 2026-12-15

The initial manual-only workflow revision checked the exact pin and tried the official mirrors; the current revision also includes storage guards and a separate artwork-rendering job whose only artifact is temporary artwork. It contains no application archive, installer or release step. **Not dispatched.**

Pinned libraries: `877c39f494ea17402a1d9ce8cc078bddb754cc74`. Local `git lfs fsck` finds absent objects; official sources previously returned HTTP 502. The native workflow also needs an adequately provisioned runner as described above. Local compiler/toolchain is absent. Actual dependency retrieval and native compilation remain pending.

The temporary runtime helper `build_files/nexus_studio/prepare-native-runtime.ps1` verifies the installed Nexus modules and MAX/3DS/Maya ASCII importers and integrates existing theme/startup/artwork resources. It makes no archive or installer. The successful upstream preview workflow was not changed.

## Native interface build gate

The native interface source adds a Blender editor type and therefore cannot be verified through the established precompiled-runtime preview alone. This checkout has no `cl`, CMake, Ninja or `vswhere`. The selected native Windows setup is Visual Studio 2022/MSBuild 17.14.47, MSVC 19.44.35216+, Windows SDK 10.0.26100, CMake 3.31.7 and the pinned embedded Python 3.13.13 in `lib/windows_x64` revision `877c39f494ea17402a1d9ce8cc078bddb754cc74`. Local `git lfs fsck` found absent library objects. The existing `nexus-windows-test-build.yml` continues through staging/package steps and is not a compile-only verification workflow. Do not dispatch it for this source change under the current build hold. A compile-only isolated Windows workflow must first be prepared or the dependency and toolchain must be made available on a separately authorized runner. The known successful upstream-runtime preview remains preserved and unchanged, but it cannot contain `SPACE_NEXUS`.

## Alpha 1.0.8 interface reconstruction — 2026-12-15

The documented upstream-runtime preview packaging workflow remains unchanged. The second-pass source now prepares independent four-area Modeling and single-view Layout workspaces, replaces the new-project right Properties area with a horizontal-tab command host, and updates both C++ window captions and Windows launcher branding logic. Python syntax, source integration assertions, bundler insertion checks and whitespace checks passed. No package, installer, release, preview workflow, or native compile was run. The launcher changes apply only when a later authorized preview recompiles `NexusLauncher.cs`; C++ title edits require native engine compilation to take effect. Runtime and visual validation are deferred because no compatible local Blender runtime was available.

## Alpha 1.0.8 Test 3 corrections · 2026-12-15

The 1.0.7 interactive corrections are being implemented against source. Preserve the proven 1.0.7 Alpha preview workflow described in [ALPHA_BUILD_HOWTO.md](ALPHA_BUILD_HOWTO.md); do not use the native Windows compile workflow for the 1.0.8 test artifact. **No Actions workflow was triggered and no package, installer or release was created.** The bundler source now overlays the changed statusbar module and exposes a persistent Modeling menu in the topbar. The preview workflow itself and its trigger conditions were not modified. Run the established preview workflow only after Nikki authorizes 1.0.8 packaging.

Local standard-path inspection found no installed `blender.exe`; therefore this turn can provide source checks but not Blender runtime or visual verification. Added regression cases are pending execution by the authorized preview workflow.

**For all routine Windows Alpha test builds, follow [ALPHA_BUILD_HOWTO.md](https://github.com/badwolf5213/Nexus-Studio/blob/main/ALPHA_BUILD_HOWTO.md).** Use the successful preview packaging workflow, not the separate native engine compilation workflow.


## Current final-development gate - 2026-12-15

The following is a historical toolchain inventory from the prior Windows build-preparation pass; its reported per-user installations were rechecked during the current native interface pass and are corrected below.

### Exact Windows toolchain

| Tool | Required/current selection | State |
| --- | --- | --- |
| Visual Studio / MSVC / MSBuild | VS 2022, MSVC >=19.44.35216, MSBuild | Current host has no `vswhere`, `cl`, or `msbuild` on PATH or in the standard VS install path |
| Windows SDK | 10.0.26100 | `C:\Program Files (x86)\Windows Kits\10\Include` is absent on the current host |
| CMake | 3.31.7 | Not on PATH; prior expected per-user `cmake.exe` path is absent |
| .NET SDK | 10.0.405 for updater/launcher work; not needed for Blender engine C++ compile | `dotnet.exe` host exists, but `dotnet --version` reports no installed SDK |
| Inno Setup | 7.1.1 for installer work; outside this task's build scope | Per-user `ISCC.exe` exists; no installer was built |
| Host Python | Python 3.13.13 for Blender's dependency tooling | Current PATH Python is 3.11.9; native workflow sets up 3.13.13 |
| Blender Windows libraries | Exact pinned submodule `877c39f494ea17402a1d9ce8cc078bddb754cc74` | Gitlink is correct; `git lfs fsck` reports missing LLVM/debug LFS objects; ~6.97 GiB total LFS payload |

The previously authorized Visual Studio installation did not occur. Do not install or alter the machine toolchain during this source-only pass. The workflow reports live capacity from its actual workspace and temporary volumes; compile-space peak remains unmeasured until an authorized run.

Earlier local install commands below in the historical work log are not current evidence of installed compiler/SDK tools. This pass does not provide an installation workaround or request elevation.

### Host and isolation

Windows 11 Home x64; MSI Cyborg A17 AI B2HWEKG; Ryzen 7 260 (8 cores/16 threads); 16 GB RAM; Radeon 780M plus NVIDIA RTX 5050 Laptop GPU (4 GB); 1 TB NVMe with approximately 468 GB free at inspection. No existing VM, Windows Sandbox, VMware/VirtualBox install or WSL GUI distribution was found. The hypervisor-present flag is inconclusive; no BIOS or Windows virtualization settings were changed. The host is not an approved GUI test target. If no authorized remote GUI environment becomes available, Nikki must approve a dedicated local test install using separate app/config paths, temporary project data and synthetic user data before installation.

Five platform-library submodules point to Blender's official upstream project and pinned commits. GitHub Desktop advanced local `main` from `fed71c29` to merge commit `8daf2196`. The interrupted local recursive checkout left three dependency worktrees incomplete; the Windows x64 LFS endpoint returned HTTP 502, and the official staging mirror did not complete its reference fetch. No pin was changed. The new workflow checks out only the required Windows x64 submodule on the GitHub runner and verifies its LFS objects. No build or test workflow has been triggered; no installer, release, normal-user install, live grid or Rain operation occurred.

### Run the owner-controlled artifact workflow

After pushing the prepared commit to `main` through GitHub Desktop, open **Actions → Nexus Studio Windows native test build → Run workflow**. When it succeeds, download the `NexusStudio-Windows-x64-Testing-<commit>` artifact, verify `SHA256SUMS.txt`, extract the portable ZIP to a separate test folder, and launch `NexusStudio.exe`. That launcher selects isolated `portable-user-resources` beside the extracted application. The workflow does not install or runtime-test the app; the native engine executable is `blender.exe` in the same folder.

The complete native library version table is `lib/windows_x64/deps.md`, pinned with that submodule revision. The clean-VM helper `build_files/build_environment/windows/vmprep.cmd.txt` also lists Meson 1.9.1, CUDA 12.8.0, HIP SDK 7.1.51803 and a legacy VS 2010 redistributable for dependency-building scenarios. It explicitly targets a clean VM and must not be run on this laptop. Do not install these optional dependency-build tools unless source configuration proves they are needed for the selected application build.

- Baseline published runtime preview: https://github.com/badwolf5213/blender/releases/tag/nexus-runtime-preview-4f88a6bd9328-49431466693-1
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

## Standalone undo correction test build - 2026-12-17

Built the corrected source with the pinned isolated Python environment using `build_files/standalone/build-standalone.ps1`. Test executable: `C:\src\Aurora-Nexus-Standalone-Test-Build-20261217-PointerRecovery\NexusStudio\NexusStudio.exe`. Packaging completed; the executable was not launched, so packaged GUI/runtime behavior remains unverified. No installer, Alpha distribution, GitHub Actions run, or release was created.

## Viewport pointer correction test build - 2026-12-17

One-folder standalone test executable: `C:\src\Aurora-Nexus-Standalone-Test-Build-20261217-PointerRecovery\NexusStudio\NexusStudio.exe`. Built successfully from the pointer fix. Not launched; interactive mouse behavior still needs desktop verification. No installer, Alpha distribution, workflow run, or release was created.
