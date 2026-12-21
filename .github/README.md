# Nexus Studio â€” Development Notes

<p align="center">
  <img src="../build_files/nexus_studio/branding/Nexus_Emblem_Clean.png" alt="Nexus Studio emblem" width="140">
</p>
<p align="center">
  <img src="../build_files/nexus_studio/branding/Nexus_Banner.png" alt="Nexus Studio â€” Imagine it. Create it. Bring it to life." width="500">
</p>

Nexus Studio is being redesigned as a **standalone 3D creation application** by Aurora Systems. The standalone product is intended to own its UI, viewport, scene/modeling services, and `.nexus` project format, without installing, bundling, linking, or calling Blender.

This branch, `Nexus-Development`, contains the standalone prototype. The default `main` branch still holds the legacy Blender-derived application as a temporary feature and behavior reference. Development notes and workflow guidance here apply to this branch; they do not authorize running a workflow, build, package, installer, or release.

## Current prototype

The standalone source includes a PySide6 desktop shell, Nexus-owned GLSL/OpenGL viewport, saved one-to-four viewport layouts, initial mesh editing, a versioned `.nexus` project container, limited Blender-free import readers, font-to-mesh creation, and a local Live Mesh sender prototype.

The foundation report records 82 passing source tests and a local Windows executable smoke check that rendered a small mesh. This does not establish feature parity, high-poly performance, full save/reopen reliability, or cross-machine/driver compatibility. The app is not a feature-complete Alpha or production release. Alice and authentication, Motion/animation, texture display, modifier stack, transform gizmos, full import/export, recovery automation, and multiple runtime checks remain incomplete or unverified.

Read the [root README](../README.md) for a concise overview and source setup. See the [standalone foundation report](../NEXUS_STANDALONE_FOUNDATION.md) for architecture, test evidence, limitations, and migration requirements, and [branding notes](../NEXUS_BRANDING.md) for the canonical emblem and logo.

## Workflows and releases

This README does not direct users to the legacy Blender-based Alpha build workflow as a way to build the standalone prototype. Follow the standalone foundation's local source and prototype-build instructions only when working in an appropriate isolated development environment. A successful prototype test build is not a signed installer or release.

Do not dispatch GitHub Actions or start a build, package, installer, or release unless Nikki has explicitly authorized that specific action. No payment information or paid hosted runner is part of this project workflow.

## Artwork and licensing

Canonical Nexus artwork is stored in `../build_files/nexus_studio/branding`: `Nexus_Emblem_Clean.png` is the raster app/interface emblem and `Nexus_Banner.png` is the startup banner and wordmark.

The standalone executable prototype does not call or bundle a Blender runtime. However, this repository still contains Blender-derived legacy code and third-party components. That repository content remains subject to its existing GPL and other applicable license terms. Preserve notices and follow each component's license; consult the repository license files and [Blender licensing information](https://www.blender.org/about/license/). Nexus Studio is independent and is not an official Blender Foundation product.

---

**Nexus Studio | Developed by Aurora Systems**
