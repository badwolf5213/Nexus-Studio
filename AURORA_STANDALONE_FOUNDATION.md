# Aurora Nexus Standalone Foundation

## Product requirements

- Aurora Nexus runs without installing, bundling, or calling Blender at runtime.
- Aurora owns the application interface, scene/project model, viewport, modeling operations, and native project format.
- The interface follows the agreed 3ds Max-inspired layout.
- All existing Aurora Nexus features remain in scope and migrate onto Aurora-owned services and APIs.
- Live Mesh remains a required workflow with Northern Lights Grid Viewer compatibility.

## Native project format

**User-facing extension: `.nexus`.** This is the native Aurora Nexus project format; it must not serialize Blender DNA, RNA, or `.blend` data structures.

Design target: one versioned `.nexus` project container with a manifest, scene/object data, materials, UVs, rigs/animation data where supported, and project references. Support packing required project assets while allowing managed Asset Library references. Define schema versions, checksums, migrations, atomic saves, and recovery snapshots before relying on it for user projects.

Existing file import/export workflows remain in scope. `.blend` import compatibility must not make the native `.nexus` save/open path depend on Blender; its standalone reader or migration route needs separate feasibility work.

## Foundation architecture

1. **Aurora project and scene core:** stable object/component IDs, hierarchy, metric units, mesh/curve/material/image/UV data, rigs, and explicit versioned serialization.
2. **Operation and recovery service:** typed validated commands, undo/redo transactions, checkpoints, cancellation, protection rules, and results shared by UI tools and Alice.
3. **Viewport and modeling engine:** selection, independent view state, mesh display/editing, transformations, snapping, materials, and the first modeling operators.
4. **Aurora UI shell:** dockable/resizable panels, horizontal Create/Modify/Hierarchy/Motion/Display/Utilities tabs, Scene Explorer, Alice, compact left toolbar, status area, and Single/Quad viewport layouts.
5. **Feature services and adapters:** provider/authentication, memory, GitHub, assets, import/export, OpenSim, Live Mesh, scripting, avatar/animation, recovery, and updates consume Aurora APIs rather than host APIs.

## First standalone acceptance slice

On a clean Windows machine with no Blender installation or Blender runtime files:

- Launch Aurora Nexus with Aurora branding and the 3ds Max-inspired default workspace.
- Create a project, add/select/transform/edit a mesh, and inspect it in four independently navigable viewports.
- Use undo/redo and a recovery checkpoint.
- Save and reopen a `.nexus` project with geometry, hierarchy, and a traditional diffuse material intact.
- Verify the app process does not load Blender libraries or call Blender APIs.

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
- Determine the independent `.blend` import/migration path.
- Confirm the exact Aurora Nexus Live Mesh sender interface against the Viewer protocol; change the Viewer only if its current receiver requires it.
- Confirm the first-release operating-system support target.

## Status

Planning baseline recorded. Standalone core, `.nexus` serialization, custom UI shell, and native modeling engine are **Not started**. No standalone implementation or build has been claimed.
