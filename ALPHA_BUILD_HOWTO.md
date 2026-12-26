# Nexus Studio: authoritative Alpha Windows build procedure

**Read this first whenever Nikki requests another test EXE, Alpha build, or Windows preview.** This procedure supersedes older native-build instructions for ordinary Alpha testing.

**Native editor status update (2026-12-15):** `SPACE_NEXUS` requires a native Nexus engine; the established upstream-runtime preview below cannot contain it. The separate native workflow is manual-only and was not dispatched. Its LFS fetch selects Release-required assets at the unchanged Windows pin, verifies their hashes, and applies the official-mirror retry fix. The workflow reports actual workspace/temp capacity and removes verified temporary LFS duplicates. Standard private Windows runners are documented as 2 vCPU/8 GiB RAM/14 GB SSD; the Windows Server 2022 image notes a D: ReFS volume but does not guarantee its capacity. Native CMake/staging peak remains unmeasured. Private Actions usage may exceed included compute allowance, so no-charge eligibility depends on account usage and spending limits. Do not treat a preview as native-editor validation or dispatch any workflow without Nikki's authorization.

## Proven build history

- Alpha 1.0.4 and 1.0.6: built through GitHub Actions and tested by Nikki.
- Successful version-aware launcher packaging baseline: commit [68318506](https://github.com/badwolf5213/Nexus-Studio/commit/68318506f495236440f1b0b03789a6bf138f56ed), [run 49527820355](https://github.com/badwolf5213/Nexus-Studio/actions/runs/49527820355).
- Alpha 1.0.7 (third test build): [run 49548466703](https://github.com/badwolf5213/Nexus-Studio/actions/runs/49548466703), trigger commit b50f8da9b6445ce0d62e87739bb555737b976ae7. Both jobs and all automated regression, installer and uninstall checks succeeded. Interactive testing is separate.

## Correct workflow

Repository: `badwolf5213/Nexus-Studio`. These steps are for the old Blender-based builds; the `main` branch they used was removed on 2026-12-26.

Use **Nexus Studio Windows preview**, `.github/workflows/nexus-studio-preview.yml`.

[Open workflow](https://github.com/badwolf5213/Nexus-Studio/actions/workflows/nexus-studio-preview.yml)

It downloads the checksum-verified upstream Blender 5.3.0 Windows x64 runtime, integrates Nexus's Python modules and UI, builds the branded launcher, runs version-aware regressions, creates a portable ZIP and setup EXE, tests installation and uninstallation, and uploads the artifacts. This is not a full custom C++ engine compilation.

**Do not use `nexus-windows-test-build.yml` for routine Alpha packaging.** That separate native compilation path has encountered Windows library/LFS and toolchain blockers. Do not retry old native builds or rerun a successful old commit to package new changes.

## Procedure for each new Alpha

1. Fetch the current main HEAD, review the latest changes and inspect relevant source, registration, and compatibility with the pinned runtime. Fix genuine blockers and commit them before packaging.
2. Read `build_files/nexus_studio/bundle-runtime-preview.py`. Confirm new Nexus modules are copied AND their UI registration is included. Preserve the clean docked Modeling interface; do not reintroduce the obsolete injected viewport header controls. The repair in commit 78fccaf55f012bb9eb00bf9ea229947951195c50 is the known working baseline.
3. Read `scripts/startup/bl_ui/nexus_identity.py`. Increment VERSION to the next agreed unused Alpha version; do not reuse a tested version. The workflow derives the launcher metadata and output filenames from this file.
4. Inspect `tests/python/nexus_native_smoke.py` and `tests/python/nexus_studio_launch_test.py`. Keep the version-aware assertion using NEXUS_VERSION, isolated configuration, credential vault, JWT validation, theme and blend save/reopen checks. Extend tests where needed for new features.
5. Commit fixes and version changes to main. Use the **preview workflow** manual dispatch if available. If the ChatGPT GitHub connector lacks dispatch, use its working push-trigger method: fetch the current workflow file and SHA, update only the human-readable version-aware launcher test step name to reflect the new Alpha version, and commit it to main. The workflow is configured to trigger on pushes changing its own path. Verify that trigger still exists before using this method. Example commit message: "Start Alpha 1.0.8 packaging with version-aware launcher regression test". Do not alter the workflow's functional behavior just to trigger it. Do not trigger twice.
6. Retrieve workflow runs for the resulting trigger commit SHA with event "push" (or "workflow_dispatch" for manual dispatch). Confirm the correct workflow, branch and new commit. If no run appears yet, report trigger committed, not build running; recheck when requested.
7. Inspect the run's jobs and step conclusions. If it fails, obtain the failed job logs, diagnose the actual error, correct it and start a new build from the corrected commit. Do not blindly retry.
8. On success, list the run artifacts. Select **nexus-windows-preview**, not nexus-artwork. Confirm it is not expired and belongs to the expected commit. Give Nikki the direct authenticated GitHub artifact link: https://github.com/badwolf5213/Nexus-Studio/actions/runs/RUN_ID/artifacts/ARTIFACT_ID and the run report. Avoid unnecessarily downloading the large artifact into the chat environment.
9. Expected contents: NexusStudio-VERSION-Windows-x64-Setup.exe, NexusStudio-VERSION-Windows-x64-Portable.zip and SHA256SUMS.txt. Report automated checks actually observed, and distinguish them from interactive testing by Nikki. Do not claim completion before the artifact exists.

## Last verified successful artifact

- Version: 1.0.7 Alpha, Test Build 3
- Date: 2026-12-15
- Workflow run: 49548466703
- Artifact ID: 16884645605
- [Download artifact](https://github.com/badwolf5213/Nexus-Studio/actions/runs/49548466703/artifacts/16884645605)
- SHA-256 of GitHub artifact archive: 048a94a612b69bac07940ce07ed2ec0d5d4f45d560b72084b29acbc15c72f59c
- All automated steps passed; GUI acceptance remains separate.

## Standing instructions

When Nikki asks for a new test build, do the work using this procedure. Do not ask her to reconstruct the build history, switch to Codex merely because workflow dispatch is unavailable, or substitute native compilation. Use the existing GitHub push trigger when necessary. Build only when requested. No public release, automatic deployment, or changes to unrelated repositories are implied.

Nexus Studio | Aurora Systems

## Native Nexus editor validation (separate, manually authorized gate)

`SPACE_NEXUS` is C++ engine code and is absent from the precompiled Blender runtime used by the preview workflow above. The compile-only/development-validation workflow is `.github/workflows/nexus-native-validation.yml`. It is manually dispatched only, checks the pinned Windows libraries and LFS objects, builds/stages a temporary native runtime, runs source-integrated regression checks, and creates no Alpha ZIP, installer, public release or downloadable artifact. **Do not dispatch it without Nikki's explicit authorization.**

If that validation succeeds and Nikki later approves an Alpha build, the native engine install stage is the required engine input. Run `build_files/nexus_studio/prepare-native-runtime.ps1` with the native install root and generated Nexus artwork directory to integrate the existing launcher startup script, Nexus Midnight theme, artwork and verify the installed Nexus modules/importers. This is staging only. Keep the existing preview workflow unchanged for upstream-runtime preview requests; it cannot validate the native editor.
