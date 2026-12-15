# Aurora Nexus modeling interface reconstruction

## Native editor architecture

The source now defines a dedicated `SPACE_AURORA` editor. Its saved `SpaceAurora` state selects one of six command sections and distinguishes the command editor from the Alice conversation editor. The editor has a native header region and a panel-only window region; it does not create or draw a 3D viewport canvas. Horizontal header tabs are backed by the editor's RNA state. Existing Aurora tools are hosted from the new editor where their panel and operator context supports it.

The default factory Modeling workspace converts the existing right-side Properties area to the command editor and splits it into separately resizable command and Alice areas. The existing Outliner remains the Scene Explorer. Four viewport areas are constructed using Blender's area splitting system, so each is a real independent View3D editor with its own stored view and shading state. Layout remains the single-view workspace. Existing saved `.blend` screens are not rewritten.

This editor requires a native Aurora engine build. The successful upstream-runtime Alpha packaging workflow uses an already compiled Blender 5.3 runtime and therefore cannot contain the new `SPACE_AURORA` C++ editor. The runtime-preview UI retains its prior legacy command host as a compatibility fallback; that fallback is not the reconstructed native interface.

## Acceptance status

| Requirement | Source status | Validation status |
| --- | --- | --- |
| Six horizontal Create/Modify/Hierarchy/Motion/Display/Utilities tabs | Implemented in native header/RNA source | Native compile and visual verification deferred |
| Dedicated command area with no embedded View3D canvas or vertical category strip | Implemented as a native panel-host editor region | Native compile and visual verification deferred |
| Separate resizable Alice editor area | Implemented as an independent native editor area with chat panel | Native compile/runtime verification deferred |
| Scene Explorer | Existing Outliner retained and labeled; normal area resizing is available | Whole-area collapse/reopen control not implemented; visual verification deferred |
| Four independent viewports | Workspace source creates four physical View3D areas, with requested orientations | Runtime verification deferred |
| Single/Quad switching and maximize/restore | Workspace switch buttons and viewport-area full-screen/restore controls are present | Runtime and state-preservation verification deferred |
| Aurora Midnight/theme and branding | Existing theme, identity, launcher title/icon handling retained; Aurora editor uses Blender's theme panel colors | Native runtime and secondary-window icon verification deferred |
| Alice history and controls | Full session transcript is drawn in a scrollable editor region; the native editor uses Blender's multiline textbox; existing Send and generation handling are reused with a persistent Stop control | Enter/Shift+Enter behavior, auto-scroll and stream redraw in this editor need runtime verification |
| Contextual operation behavior | Existing creation, modifier, geometry, UV and utility tools are reused | Operators requiring a View3D-specific context may need context routing; runtime verification is required |

Alice conversations remain session-local for unnamed projects under the existing conversation model. No local project data is transmitted except through the existing user-controlled provider and context settings.

## Native Windows build gate

The current Windows host has no `cl`, CMake, Ninja, or Visual Studio `vswhere` in PATH and no Visual Studio Installer locator at the standard path. The source requires CMake 3.21 minimum; the repository's selected Windows build setup pins CMake 3.31.7. The compatible build configuration is Visual Studio 2022/MSBuild (the documented local selection is 17.14.47 with MSVC 19.44.35216 or newer) and Windows SDK 10.0.26100. The embedded Python and native dependencies come from the pinned Windows library checkout, including Python 3.13.13. The project pins those libraries at `lib/windows_x64` revision `877c39f494ea17402a1d9ce8cc078bddb754cc74`; `git lfs fsck` reports missing local LFS objects. No native compile has been attempted. The repository's Windows native workflow also proceeds to staging and packaging, so it is not a compile-only verification path and must not be dispatched under the current build hold.

The dependable next native validation gate needs an isolated Windows 2022 runner with Visual Studio 2022 C++ tools/MSBuild, Windows SDK, CMake, Python 3.13 and a successful checkout plus LFS integrity check for the exact pinned `lib/windows_x64` revision. A dedicated compile-and-runtime-validation workflow must stop before ZIP/EXE/installer creation; the existing successful upstream-runtime preview workflow remains unchanged for changes that can run in that runtime.

## Verification performed for this source pass

Source inspection and build-configuration review only. No native build, Alpha preview, installer, release, application launch, GUI test, live authentication, Rain operation or OpenSim operation was run. Source presence does not certify the acceptance criteria above as runtime-complete.
