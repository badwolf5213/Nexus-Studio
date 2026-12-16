# Aurora Nexus Live Mesh

## Requirement

Live Mesh is a required Blender-free workflow between Aurora Nexus, the local
Aurora Viewer, and the user's virtual world. Preview updates are local to the
Viewer until the user separately chooses Viewer upload or placement actions.
Aurora Nexus must never contact a live region as part of mesh preview.

## Implementation status

**Partially implemented in source; Viewer interoperability and runtime behavior
are unverified.** `aurora_standalone/live_mesh.py` implements an Aurora-owned
static-mesh exporter and authenticated loopback sender. The Utilities tab has
Start Preview, Send Update, and Stop controls. The user selects the desired
objects and starts a connection to the Viewer (default port 17655). Updates are
explicit; edits do not yet auto-sync. The sender retries a local connection and
reports the receiver response in the panel.

The sender uses the Viewer receiver protocol observed in the read-only local
`NLG-Veiwer` checkout at commit `5b30a0fc`: `AURBLD2\n`, the 64-byte session
token stored under the Viewer user's local data folder, newline-delimited
protocol-1 capability response, and little-endian length-prefixed JSON mesh
snapshots. It connects only to `127.0.0.1`; it does not open a network listener
or send data to a grid. It checks the static-mesh and packed-geometry features
before sending, and bounds the transfer to 32 objects, 600,000 triangle
corners, and the Viewer 64 MiB frame limit. Geometry uses packed finite float
records and includes object rotation/scale, UV coordinates when present, object
diffuse color, and selected parent offsets.

The current connector supports static mesh previews only. It does not yet send
rigs/skin weights, image textures, multiple material surfaces, or automatic
change notifications. Polygons are fan-triangulated, which is suitable for the
current primitive and extruded text meshes but may be wrong for concave faces.
Stopping the sender closes its connection; use the Viewer Live Mesh **Stop and
remove** control to clear an already received local preview. Successful JSON
source generation is not evidence that the Viewer accepted or rendered the
mesh.

## Viewer and licensing findings

The local Viewer has a receiver and bundles a GPL-3.0-or-later Blender sender
extension. The standalone implementation was written against the receiver's
documented/inspected wire contract; it does not import or copy the Blender
extension. No Viewer source changes or separate Viewer plugin appear necessary
for the static preview path. This remains subject to local-runtime validation
against the exact Viewer build Nikki uses. Both local repository worktrees were
left unchanged by this implementation.

## Required next work

1. Validate token-path discovery and handshake with a synthetic local receiver,
   then with the user's Viewer after the standalone shell can be launched.
2. Add robust polygon triangulation and per-face material batching.
3. Stream project image assets and traditional diffuse/normal/bump/specular
   maps using the receiver's verified material/image schema.
4. Add incremental/automatic update scheduling with cancellation and status,
   while keeping user control over what is synchronized.
5. Add rig, joint, weight and inverse-bind export after Aurora's standalone rig
   model is available.
6. Validate linksets, texture handling, static objects and rigged avatars using
   synthetic/local Viewer data. Only separately authorized Viewer actions may
   upload assets or affect a live region.

No standalone package, Viewer connection, live-region operation, or runtime
validation was performed for this milestone.
