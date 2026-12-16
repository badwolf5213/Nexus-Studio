# Aurora Nexus

The native `SPACE_AURORA` Modeling interface and its compile/runtime verification status are documented in [AURORA_MODELING_INTERFACE.md](../AURORA_MODELING_INTERFACE.md). The manual native validation workflow was not dispatched. It renders official artwork on Ubuntu and transfers only artwork source images to Windows; it creates no application distribution, installer or release. It now checks disk capacity before LFS retrieval because the pinned Windows libraries are about 6.97 GiB while standard hosted Windows runners document 14 GB SSD. Native compilation and GUI verification remain pending. The upstream-runtime preview cannot demonstrate the native editor.

**For approved routine Windows Alpha preview builds, follow [ALPHA_BUILD_HOWTO.md](https://github.com/badwolf5213/Aurora-Nexus/blob/main/ALPHA_BUILD_HOWTO.md).** The separate native engine validation workflow is manual-only and requires Nikki's authorization before dispatch.


**Imagine it. Create it. Bring it to life.**

Aurora Nexus is an independent, AI-powered 3D creation studio developed by **Aurora Systems**, built upon the open-source Blender codebase and designed especially for virtual-world creators, builders, merchants and artists.

Our goal is to bring modeling, texturing, scripting, animation, asset management and virtual-world export into one cohesive creative environment, with Alice as an integrated AI assistant.

## Development focus

| Area | Scope |
| --- | --- |
| Alice AI | Docked, session-local conversation UI with ChatGPT plan, local AI and explicitly authorized API providers; validated scene-edit modes and project memory |
| Modeling and architecture | Creative modeling controls, architectural building tools and reusable components |
| Modeling workspace | Factory Modeling workspace with four independent 3D editor areas, a separate single-view Layout workspace, a right-side horizontal command panel, Scene Explorer and Alice conversation |
| Texture Studio | Traditional diffuse textures, bump/normal and specular maps, with virtual-world material workflows |
| Virtual-world exports | Static, rigged and fitted COLLADA (DAE), OpenSim preflight and asset validation |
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

## Alice AI

Alice is intended to help creators develop, refine and troubleshoot their work directly within Aurora Nexus.

The preferred authentication design is official Sign in with ChatGPT where supported and authorized, with manual API-key configuration as an optional alternative. Separately billed API usage must not be enabled automatically without explicit user consent. Live authentication, permissions and service compatibility require verification.

## Project status

Aurora Nexus development has moved from the original Blender fork's development branch into this dedicated repository.

- **Development branch:** `main`
- **Current phase:** native interface completion and native Windows validation preparation; compilation and graphical verification remain pending
- **Release status:** pre-release; no production-ready installer is claimed

Alpha 1.0.8 interface corrections are implemented in source; source checks passed and runtime/visual verification awaits Nikki's next preview. No 1.0.8 package, installer or release has been generated. Routine Alpha packaging continues to use the documented successful preview workflow in `ALPHA_BUILD_HOWTO.md`; it is not triggered by this work.

Universal Model Import uses Blender-native operators where available and bundles upstream implementations for Autodesk `.max`, `.3ds` and Maya ASCII `.ma`. STEP import remains blocked on a verified redistributable runtime. The Update Manager discovers releases asynchronously; installation stays locked until production signing and the update lifecycle are ready. See the [Universal Import status](../AURORA_UNIVERSAL_IMPORT.md) and [Updater status](../AURORA_UPDATER.md).

The native Windows application build, independent updater build, installer, isolated installation and interactive acceptance checks have not been completed for this source state. CMake 3.31.7, .NET SDK 10.0.405 and Inno Setup 7.1.1 are installed per-user; Visual Studio Build Tools still requires an administrator installation that this session cannot launch. No isolated Windows GUI environment is available. No production-ready installer or verified updater is claimed.

## Development resources

- [Alice Live Creation Engine roadmap](../ALICE_LIVE_CREATION_ENGINE.md)
- [Avatar, Clothing and Animation Studio roadmap](../AURORA_AVATAR_STUDIO.md)
- [Universal Model Import and Migration](../AURORA_UNIVERSAL_IMPORT.md)
- [Update Manager and Updater](../AURORA_UPDATER.md)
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
