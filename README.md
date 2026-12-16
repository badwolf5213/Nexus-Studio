# Aurora Nexus

**For approved routine Windows Alpha preview builds, follow [ALPHA_BUILD_HOWTO.md](https://github.com/badwolf5213/Aurora-Nexus/blob/main/ALPHA_BUILD_HOWTO.md).** The separate native engine validation workflow is manual-only and must not be dispatched without Nikki's authorization.

The native `SPACE_AURORA` Modeling editor is the active interface architecture. Its command tabs, independent viewport workspace, collapsible Scene Explorer/Alice areas, View3D context routing and transcript-follow behavior are **implemented in source; native compilation and GUI validation remain pending**. The existing upstream-runtime preview does not contain this C++ editor. The manual native workflow preserves the pinned Windows dependency revision, selects and verifies Release LFS files (~2.21 GiB instead of ~6.97 GiB including Debug assets), fixes official mirror selection and reports actual runner disk capacity. GitHub documents standard private Windows runners as 2 vCPU/8 GiB RAM/14 GB SSD; current free scratch capacity and native build peak are unknown until a permitted workflow run. See [AURORA_MODELING_INTERFACE.md](AURORA_MODELING_INTERFACE.md) and [BUILD_STATUS.md](BUILD_STATUS.md). No build or workflow was started for this development pass.


**Imagine it. Create it. Bring it to life.**

Aurora Nexus is an independent, AI-powered 3D creation studio developed by **Aurora Systems**, built upon the open-source Blender codebase and designed especially for virtual-world creators, builders, merchants and artists.

Our goal is to bring modeling, texturing, scripting, animation, asset management and virtual-world export into one cohesive creative environment, with Alice as an integrated AI assistant.

## Development focus

Aurora Nexus uses the owner-provided `AN_Emblem.png` for its application and
interface icon artwork, and `AN_Logo.png` for the startup splash and full
wordmark. See [AURORA_BRANDING.md](AURORA_BRANDING.md).

| Area | Scope |
| --- | --- |
| Alice AI | Docked, session-local conversation UI with ChatGPT plan, local AI and explicitly authorized API providers; validated scene-edit modes and project memory |
| Modeling and architecture | Creative modeling controls, protected world-space alignment and even distribution, shift-additive component selection, vertex/edge editing and centroid-pivot transforms, boundary filling, transactional polygon inset/extrusion, UV-preserving vertex/polygon deletion and normal flipping, mesh weld-by-distance, architectural building tools and reusable components |
| Modeling workspace | Native Aurora command editor with horizontal tabs, separate Alice area, Scene Explorer and four independent View3D areas; native runtime validation is pending |
| Texture Studio | Traditional diffuse textures, bump/normal and specular maps, with virtual-world material workflows |
| Virtual-world exports | Static, rigged and fitted COLLADA (DAE), OpenSim preflight and asset validation |
| Live Mesh | Opt-in authenticated local Viewer preview with manual and debounced automatic static-mesh updates; full rig, texture and plugin support remains in development |
| Avatar Studio | Checkpointed setup from local versioned skeletons, BVH import and project animation previews; body/clothing workflows remain in development |
| Asset Library | Reusable meshes, textures, sounds, animations and project assets |
| Project recovery | Project versioning, backups and recovery-first workflows |
| LSL Script Editor | Scripting tools for OpenSimulator and compatible virtual worlds |
| OpenSim integration | OAR/IAR workflows and native asset pipeline development |
| Performance | Mesh and asset analysis, optimization and export diagnostics |
| Creator migration | Workflows for creators moving from 3ds Max and other modeling tools |
| GitHub integration | Repository access and project development workflows |
| Aurora interface | Aurora Nexus branding, Aurora Midnight theme and integrated studio tools |

These areas describe the development scope, not a certification that every feature is finished or production-ready. Avatar and clothing workflows remain partially implemented; see the Avatar Studio roadmap.

Standalone development begins in [AURORA_STANDALONE_FOUNDATION.md](AURORA_STANDALONE_FOUNDATION.md). Its source prototype includes a PySide6 desktop shell, an Aurora-owned OpenGL viewport renderer, a one-to-four viewport workspace, basic mesh creation/editing, versioned `.nexus` save/open, Blender-free import paths including a limited `.blend` mesh converter, user-selected TrueType/OpenType font import for extruded 3D text, and meter/centimeter/inch dimension display. Mesh rasterization uses GPU vertex buffers and GLSL; CPU projection remains for picking and as an OpenGL fallback. Shader/driver startup and high-poly performance are still unverified, and mesh-buffer preparation currently runs synchronously after edits. The standalone dependency manifest pins a Zstandard decoder for compressed `.blend` files; its bundled runtime import is not yet validated. Focused offscreen validation passed for generated text geometry and unit conversion; live GUI inspection also created text from a font in the user's font folder and showed it in the viewport. Earlier interactive smoke checks confirmed startup, docked panels, primitive creation/rendering, Single and Quad controls, and active-view maximization, but those observations predate the OpenGL renderer. Restore, two-/three-view behavior, navigation, general save/reopen and broader editing remain unverified. Embedded media up to 512 MiB combined is retained for edits/saves in source, but that path has not been round-trip validated; larger asset sets remain read-only pending streaming support. Alice and animation are not migrated, and the product is not ready for a test build. Existing Aurora features remain in the current application until standalone replacements are migrated and validated.

## Alice AI

Alice is intended to help creators develop, refine and troubleshoot their work directly within Aurora Nexus.

The preferred authentication design is official Sign in with ChatGPT where supported and authorized, with manual API-key configuration as an optional alternative. Separately billed API usage must not be enabled automatically without explicit user consent. Live authentication, permissions and service compatibility require verification.

## Project status

Aurora Nexus development has moved from the original Blender fork's development branch into this dedicated repository.

- **Development branches:** `main` retains the current Blender-based application; `Nexus-Development` holds the separate Blender-free product foundation
- **Current phase:** standalone architecture proof of concept; the current application remains the feature reference while Aurora-owned project and scene foundations are developed
- **Release status:** pre-release; no production-ready installer is claimed

Alpha 1.0.8 interface work now includes a native `SPACE_AURORA` editor, a routed modeling-operation path, Alice send/scroll behavior, and Scene Explorer collapse/reopen controls. These changes await native build and GUI verification. The established upstream-runtime preview workflow cannot include that C++ editor, so it is not evidence or a delivery path for this interface. No new package, installer or release has been generated. See [the interface status](AURORA_MODELING_INTERFACE.md) for exact limits and the separate native-build gate.

Universal Model Import uses Blender-native operators where available and bundles upstream implementations for Autodesk `.max`, `.3ds` and Maya ASCII `.ma`. STEP import remains blocked on a verified redistributable runtime. The Update Manager discovers releases asynchronously; installation stays locked until production signing and the update lifecycle are ready. See the [Universal Import status](AURORA_UNIVERSAL_IMPORT.md) and [Updater status](AURORA_UPDATER.md).

The native Windows application build, independent updater build, installer, isolated installation and interactive acceptance checks have not been completed for this source state. Build and GUI verification depend on Windows build tools and an isolated test environment. No production-ready installer or verified updater is claimed.

## Development resources

- [Alice Live Creation Engine roadmap](ALICE_LIVE_CREATION_ENGINE.md)
- [Avatar, Clothing and Animation Studio roadmap](AURORA_AVATAR_STUDIO.md)
- [Universal Model Import and Migration](AURORA_UNIVERSAL_IMPORT.md)
- [Update Manager and Updater](AURORA_UPDATER.md)
- [Aurora Nexus repository](https://github.com/badwolf5213/Aurora-Nexus)
- [Aurora Nexus issue tracker](https://github.com/badwolf5213/Aurora-Nexus/issues)
- [Aurora Systems](https://github.com/badwolf5213/Aurora_Systems)

Aurora Nexus inherits much of Blender's native build infrastructure. The [upstream build handbook](https://developer.blender.org/docs/handbook/building_blender/) and [developer documentation](https://developer.blender.org/docs/) remain useful technical references; Aurora-specific configuration and dependencies may differ.

## Attribution and licensing

Aurora Nexus is an independent derivative of [Blender](https://www.blender.org/), made possible by the work of the Blender Foundation and its worldwide contributor community. It is not an official Blender Foundation product.

The inherited Blender codebase is licensed under the GNU General Public License, version 3, with individual files and third-party components subject to their applicable licenses. Existing copyright notices, license terms and attribution must be preserved. See the repository's license files and [Blender licensing information](https://www.blender.org/about/license/) for details.

---

**Aurora Nexus | Developed by Aurora Systems**

Imagine it. Create it. Bring it to life.
