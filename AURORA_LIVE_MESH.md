# Aurora Nexus Live Mesh

## Requirement

Live Mesh is a required feature of the standalone Aurora Nexus application. The workflow must integrate with Aurora Viewer and the user's virtual world. It requires both:

- Aurora Nexus support for creating, updating and managing Live Mesh content.
- A new Aurora Viewer plugin for the Aurora Nexus workflow, comparable to the existing Blender plugin.

All existing Aurora Nexus creation features remain in scope. Live Mesh support must not require Blender at runtime.

## Status

**Not started.** The repository roadmap now tracks this feature. No Aurora Viewer plugin or Live Mesh protocol implementation has been added or validated in this repository.

## Required investigation before implementation

1. Locate and review the existing Blender Live Mesh plugin and its license.
2. Inspect Aurora Viewer's source, supported plugin extension points, and Live Mesh implementation.
3. Establish the actual message/data protocol, supported mesh and material data, update semantics, permissions, and version compatibility from those authoritative sources.
4. Define an Aurora-owned interface so Live Mesh can use the standalone scene/model APIs without depending on Blender APIs.
5. Build and validate the Aurora Nexus and Aurora Viewer sides using local or synthetic test data before any live-world testing.

Do not claim compatibility or invent protocol details before this review. Do not connect to or modify live regions without explicit authorization.
