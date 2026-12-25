# Nexus Studio Live Mesh

## Requirement

Live Mesh is a required Blender-free workflow between Nexus Studio, the local
Aurora Viewer, and the user's virtual world. Preview updates are local to the
Viewer until the user separately chooses Viewer upload or placement actions.
Nexus Studio must never contact a live region as part of mesh preview.

## Implementation status

**Partially implemented in source; Viewer interoperability and runtime behavior
are unverified.** `nexus_studio/live_mesh.py` implements an Nexus-owned
static-mesh exporter and authenticated loopback sender. The Utilities tab has
Start Preview, Send Update, and Stop controls. The user selects the desired
objects, records a grid/session label, and starts a connection to the Viewer at
the configured local port (default port 17655). Updates are
explicit by default; the user can opt into debounced automatic snapshots. The
sender retries a local connection and reports the receiver response in the
panel.

The sender uses the Viewer receiver protocol observed in the read-only local
`NLG-Veiwer` checkout at commit `5b30a0fc`: `AURBLD2\n`, the 64-byte session
token stored under the Viewer user's local data folder (see "Where the key is" below), newline-delimited
protocol-1 capability response, and little-endian length-prefixed JSON mesh
snapshots. It connects only to `127.0.0.1`; it does not open a network listener
or send data to a grid. The label is informational. The actual grid is selected
by logging into that grid in Aurora Viewer before starting the preview; this
protocol cannot switch the Viewer account or grid. It checks the static-mesh and packed-geometry features
before sending, and bounds the transfer to 32 objects, 600,000 triangle
corners, and the Viewer 64 MiB frame limit. Geometry uses packed finite float
records and includes world-baked object and ancestor rotation/scale, UV
coordinates when present, diffuse material data, and selected root-relative
offsets. Selected nested parts are flattened into root linksets. Linked offsets
over the Viewer limit of 65,536 meters and transformed vertices outside its
finite 32-bit float range are rejected before sending.

The sender supports static meshes, up to 32 per-face material surfaces per
object, per-face diffuse colors, and embedded diffuse images referenced by
those surfaces. Image decoding runs in the cancellable snapshot worker, limits
source images to 16 megapixels, scales the longest edge to 1024 pixels, and
enforces the Viewer limits of 16 images and 16 MiB decoded RGBA per snapshot.
Missing or undecodable assigned diffuse images fail the snapshot with a clear
error rather than being silently omitted. Bump, normal, specular maps, rigging
and skin weights are not sent. Non-triangle faces use Nexus's validated
ear-clipping operation, preserving UV corners. Self-intersecting, degenerate,
non-planar, or over-1,024-corner polygons fail clearly rather than being
triangulated inaccurately. Automatic updates remain opt-in. Stopping the
sender closes its connection; use the Viewer Live Mesh **Stop and remove**
control to clear an already received local preview. Source tests establish
snapshot structure and a local authenticated receiver handshake only; they do
not prove that the actual Viewer accepted or rendered the mesh.

## Where the key is

Each Viewer writes its key to `data/blender-live/<port>.token` in its own folder
under `%LOCALAPPDATA%`. Since 0.1.100 Nexus looks in all of these. Keep them all:

| Folder | Used by |
|---|---|
| `NLG/NLGViewer` | Northern Lights Grid Viewer |
| `Aurora/AuroraViewer` | Aurora Viewer (from its source, `token.rs`) |
| `Nexus/AuroraViewer` | Where Nexus 0.1.99 and older looked; kept at Nikki's request |

The newest key is tried first. A Viewer hangs up on a wrong key, and Nexus then
tries the next one. On 2026-12-25 the source connected to a running Northern
Lights Grid Viewer 0.6.16.57_dev. No model was sent, and Aurora Viewer was not tried.

## Viewer and licensing findings

The local Viewer has a receiver and bundles a GPL-3.0-or-later Blender sender
extension. The standalone implementation was written against the receiver's
documented/inspected wire contract; it does not import or copy the Blender
extension. No Viewer source changes or separate Viewer plugin appear necessary
for the static preview path. This remains subject to local-runtime validation
against the exact Viewer build Nikki uses. Both local repository worktrees were
left unchanged by this implementation.

## Required next work

1. Validate static multi-surface image receipt with Nikki's exact Viewer build
   when it can be tested locally without contacting a grid.
2. Add an efficient triangulation path for very large collections of small polygons if profiling shows per-face validation overhead.
3. Add normal/bump/specular transfer only after matching receiver semantics to
   Nexus's traditional material model.
4. Add rig, joint, weight and inverse-bind export after Nexus's standalone rig
   model is available.
5. Validate linksets, texture handling, static objects and rigged avatars with
   local Viewer data. Only separately authorized Viewer actions may upload
   assets or affect a live region.

No standalone package, Viewer connection, live-region operation, or runtime
validation was performed for this milestone. The repository tests exercise
per-face surface generation, image-reference encoding and transfer-limit
rejection; actual Viewer interoperability remains unverified.
