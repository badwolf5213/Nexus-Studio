# Aurora Nexus Standalone Foundation

## Product requirements

- Aurora Nexus runs without installing, bundling, or calling Blender at runtime.
- Aurora owns the application interface, scene/project model, viewport, modeling operations, and native project format.
- The interface and workflows should follow 3ds Max as closely as practical: familiar creation and editing flow, command panel, Scene Explorer, modifier stack, transforms/pivots, rigging, and import/export.
- The viewport supports selectable one-, two-, three-, and four-viewport layouts, with independent view controls and preserved settings.
- Universal Model Import retains `.blend` support along with the other currently supported formats, without invoking or requiring Blender.
- All existing Aurora Nexus features remain in scope and migrate onto Aurora-owned services and APIs.
- Live Mesh remains a required workflow with Northern Lights Grid Viewer compatibility.

## Native project format

**User-facing extension: `.nexus`.** This is the native Aurora Nexus project format; it must not serialize Blender DNA, RNA, or `.blend` data structures.

Design target: one versioned `.nexus` project container with a manifest, scene/object data, materials, UVs, rigs/animation data where supported, and project references. Support packing required project assets while allowing managed Asset Library references. Define schema versions, checksums, migrations, atomic saves, and recovery snapshots before relying on it for user projects.

Existing file import/export workflows remain in scope. `.blend` import compatibility must not make the native `.nexus` save/open path depend on Blender; its standalone reader or migration route needs separate feasibility work.

## 3ds Max workflow and viewport requirements

- Provide a dedicated, horizontal-tab command panel; a collapsible Scene Explorer; a compact modeling toolbar; and dockable/resizable Alice and utility areas.
- Keep familiar Create, Modify, Hierarchy, Motion, Display, and Utilities command tabs.
- Support primitive and architectural creation, Editable Poly-style vertex/edge/border/polygon/element editing, modifier stack workflows, numeric transforms, pivot/origin controls, snapping/alignment, materials/UVs, rigging, and animation.
- Provide explicit one-, two-, three-, and four-viewport layouts. Preserve each viewport's orientation, navigation, shading, grid, and overlay state when switching layouts or maximizing/restoring a viewport.
- Use Max-familiar terminology and interaction where it helps migration, while keeping all operations native to Aurora.

These are acceptance requirements for Aurora's own UI and modeling engine, not a Blender workspace preset.

## Foundation architecture

1. **Aurora project and scene core:** stable object/component IDs, hierarchy, metric units, mesh/curve/material/image/UV data, rigs, and explicit versioned serialization.
2. **Operation and recovery service:** typed validated commands, undo/redo transactions, checkpoints, cancellation, protection rules, and results shared by UI tools and Alice.
3. **Viewport and modeling engine:** selection, independent view state, mesh display/editing, transformations, snapping, materials, and the first modeling operators.
4. **Aurora UI shell:** dockable/resizable panels, horizontal Create/Modify/Hierarchy/Motion/Display/Utilities tabs, Scene Explorer, Alice, compact left toolbar, status area, and selectable one-, two-, three-, and four-viewport layouts.
5. **Feature services and adapters:** provider/authentication, memory, GitHub, assets, import/export, OpenSim, Live Mesh, scripting, avatar/animation, recovery, and updates consume Aurora APIs rather than host APIs.

## First standalone acceptance slice

On a clean Windows machine with no Blender installation or Blender runtime files:

- Launch Aurora Nexus with Aurora branding and the 3ds Max-inspired default workspace.
- Create a project, add/select/transform/edit a mesh, and switch among one-, two-, three-, and four-viewport layouts with independent view controls.
- Use undo/redo and a recovery checkpoint.
- Save and reopen a `.nexus` project with geometry, hierarchy, and a traditional diffuse material intact.
- Verify the app process does not load Blender libraries or call Blender APIs.

## Feature-parity acceptance

- Universal Model Import still accepts `.blend` and the other existing supported formats. `.blend` import is implemented as a standalone parser/converter or another validated Blender-free route; launching Blender or linking its runtime is not an acceptable fallback.
- The 3ds Max-inspired creation, editing, rigging, import/export, and one-to-four viewport workflows are documented and individually validated before a feature is considered migrated.

## Migration rules

- Keep the current application as a behavioral and format reference during migration.
- Do not remove a feature until its Aurora-native replacement reaches documented feature parity.
- Preserve supported import/export capabilities through independently validated adapters.
- Review third-party dependencies and licenses before adopting or porting implementation code.
- Validate with local/synthetic data first; live authentication and virtual-world operations remain separately authorized.
- Avoid paid hosted compilation during foundation design. Do not dispatch Actions, compile, package, or install without the relevant authorization.

## Open technical decisions

- Select UI, viewport/rendering, and mesh-editing technologies after a license/build feasibility review and a small vertical proof of concept.
- Define the `.nexus` container internals and project asset-packing rules.
- Design and validate the Blender-free `.blend` import/conversion path; this is a required feature, not an optional compatibility decision.
- Confirm the exact Aurora Nexus Live Mesh sender interface against the Viewer protocol; change the Viewer only if its current receiver requires it.
- Confirm the first-release operating-system support target.

## Status

Planning baseline recorded. Standalone core, `.nexus` serialization, custom UI shell, and native modeling engine are **Not started**. No standalone implementation or build has been claimed.
