# Aurora Nexus Live Mesh

## Requirement

Live Mesh is a required feature of the standalone Aurora Nexus application. The workflow must integrate with Aurora Viewer and the user's virtual world. It requires both:

- Aurora Nexus support for creating, updating and managing Live Mesh content.
- A first-class Aurora Nexus Live Mesh connector, comparable to the existing Blender add-on. Add or change a Viewer-side plugin only if the Viewer extension architecture requires it.

All existing Aurora Nexus creation features remain in scope. Live Mesh support must not require Blender at runtime.

## Status

**Not started.** A read-only review of the local `NLG-Veiwer` clone at `5b30a0fc` found that the Viewer already implements the Live Mesh receiver and bundles a Blender-side sender add-on. No Aurora Nexus connector or Live Mesh integration has been added or validated in this repository. The NLG-Veiwer worktree was clean during inspection and was not modified.

## Initial architecture findings

- The Viewer receives Live Mesh over an opt-in loopback TCP connection. The sender presents a per-session token before the Viewer returns protocol version, supported joints, transfer limits and negotiated capabilities.
- The current wire format carries bounded mesh snapshots, with optional image/material data and features such as static meshes, object links and compressed geometry.
- `NLG-Veiwer/blender/aurora_live/client.py` contains transport/encoding logic that does not import `bpy`, making it a candidate for protocol reference or careful adaptation, subject to license review.
- Blender-specific scene capture and conversion live elsewhere in the add-on and must be replaced with an Aurora-owned scene exporter for the standalone application.
- The Viewer may already accept a compatible sender without Viewer-side changes. Confirm the intended extension point and whether an additional Viewer plugin is actually needed before implementation.

## Required investigation before implementation

1. Review the sender add-on's license and identify which transport/encoding pieces can be reused or must be reimplemented.
2. Confirm the Live Mesh wire protocol, capability negotiation, mesh/material data, update semantics, permissions, and version compatibility from the Viewer implementation and tests.
3. Define an Aurora-owned scene-export interface and Live Mesh connector without Blender APIs.
4. Confirm whether the Viewer needs a separate plugin or whether its existing receiver supports the Aurora connector directly.
5. Build and validate both sides with local or synthetic data before any live-world testing.

Do not claim compatibility beyond the reviewed protocol or invent unsupported behavior. Do not connect to or modify live regions without explicit authorization.
