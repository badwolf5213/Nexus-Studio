# Aurora Nexus native modeling interface

## Architecture

The native `SPACE_AURORA` editor remains the command and conversation host. It has no embedded View3D canvas. Its saved editor state records the selected command tab, view mode and Alice transcript scroll request. Native RNA exposes these values; DNA initialization, duplication and blend serialization retain the state without storing transient pointers. The window and header regions use the native panel and header systems.

For new unnamed sessions, the launcher startup initializer selects the existing Modeling workspace and schedules the native layout builder. It keeps one Outliner as Scene Explorer, creates separate Aurora command and Alice editor areas, and builds four physically separate View3D areas. The Layout workspace remains a single-view alternative. Existing saved project layouts are not rewritten. A viewport header control marks the target viewport for commands; stale targets fall back to the largest remaining viewport.

The native command host embeds existing Aurora panels and routes context-sensitive `view3d`, `mesh`, `object`, `uv`, `curve`, armature, pose, transform and related operators through a bounded dispatcher. The dispatcher accepts only those registered Blender operator namespaces, validates the JSON property payload and runs the operation with a temporary override to the selected View3D. It does not expose Python, shell, file or network execution. Operators outside those namespaces retain their original UI behavior.

## Implementation and validation status

| Requirement | Source status | Validation status |
| --- | --- | --- |
| Native command editor with six horizontal tabs and no View3D canvas | Implemented in C++ editor and Python panels | Native compilation and GUI inspection deferred |
| Dedicated Alice editor area alongside command tools | Implemented; panels share existing chat, provider and task logic | Runtime layout and resizing deferred |
| Alice scroll-to-latest during response streaming | Implemented through a saved native scroll request consumed after panel layout; Python redraw tags the native region | Native runtime and GUI verification deferred |
| Enter sends; Shift+Enter inserts a newline | Implemented as opt-in behavior for multiline text boxes; Alice composer enables it | Native runtime key-event verification deferred |
| Scene Explorer collapse/reopen | Implemented by changing the Outliner area to a dedicated collapsed Aurora editor mode and restoring that area's retained Outliner space | Runtime verification of Blender area-space retention deferred |
| Operator context routing from native command panels | Implemented using active View3D targeting and a namespace-limited dispatcher | Native operator coverage/runtime verification deferred; custom `wm.*` tools keep their existing contexts |
| Single and four independent viewport areas | Startup builds real View3D areas; separate workspaces preserve command, Explorer and Alice areas | Runtime orientation/navigation/shading verification deferred |
| Aurora Midnight theme and product identity | Existing theme, startup and launcher identity sources retained; native editor uses Blender's themed panel drawing | Compiled runtime and secondary-window branding verification deferred |
| C++ editor lifecycle and persistence | Create/init/free/duplicate and blend-write callbacks are defined; DNA uses value-only state | Compile, save/reopen and editor switching verification deferred |

Alice stays session-local for unnamed projects under the current conversation model. Project memory and provider data sharing keep their existing explicit controls. Enter handling is added to the native multiline text-box API with a default-off option, preserving existing text-box behavior elsewhere. Shift+Enter continues to insert a newline.

## Native Windows build gate

The exact dependency gitlink remains `lib/windows_x64@877c39f494ea17402a1d9ce8cc078bddb754cc74`. Local `git lfs fsck` reports absent objects in the pinned Windows dependency checkout, including LLVM libraries. Earlier attempts against the official Blender Git LFS servers returned HTTP 502. The local host has no usable MSVC `cl`, CMake, Ninja or Visual Studio `vswhere`; this pass did not install tools or retrieve the large library set.

The dedicated workflow `.github/workflows/aurora-native-validation.yml` uses a Windows 2022 runner, requires the unchanged pin, retries the two official Blender LFS endpoints, verifies all LFS objects, records Visual Studio/MSVC and SDK versions, installs CMake 3.31.7, configures and compiles the native engine, temporarily stages it, then runs existing and native editor Python checks. It is manual-only and has no archive, installer, release or artifact-upload step. **It was not dispatched.** If either official endpoint remains unavailable, its exact pinned LFS content is still the build blocker; it will fail closed rather than use mismatched libraries.

The runtime integration helper `build_files/aurora/prepare-native-runtime.ps1` checks the compiled install for the current Aurora startup modules and bundled importers, then overlays the Aurora artwork, first-run setup and theme into that temporary runtime. It creates no archive or installer. Future approved Alpha packaging must use this compiled native runtime as its engine input; the established upstream-runtime preview workflow remains unchanged and cannot contain `SPACE_AURORA`.

## Verification performed for this source pass

Source inspection, dependency-pin/LFS integrity inspection and edits to the native editor/UI/build sources only. Python syntax checks, C++ compilation, native runtime checks, save/reopen checks, launcher execution and graphical inspection have not yet run. No workflow was dispatched; no engine build, Alpha package, installer or release was generated. These source changes must not be called runtime- or visually validated.
