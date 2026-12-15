# Aurora Nexus Modeling Workspace

Aurora Nexus uses Blender's existing **Modeling** workspace as its unified modeling environment. The older **Aurora Modeling** duplicate is consolidated into that workspace at startup. Studio controls are docked in the 3D View sidebar (`N`) under Create, Modify, Hierarchy, Motion, Display, Utilities and Alice. The default Max-Inspired OpenSim Studio profile enables the four-view layout; choose Standard Blender in Utilities to return to a single viewport and hide Studio controls. Blender's standard menus, headers, shortcuts and tools remain available.

The Display panel switches between single and quad view and exposes maximize/restore, shading, grid and overlay controls. Quad layout defaults to Top, Front, Left and Perspective by screen quadrant, with per-view navigation state saved on the workspace when toggling back to single view. Blender shares shading settings across its native quad view. GUI behavior and session persistence have not been runtime-tested; see development status.

Create: choose a named primitive, enter dimensions/radius and segments, confirm. Modify: add familiar non-destructive modifier equivalents and adjust their native settings. Editable Poly: click Vertex, Edge, Border, Polygon or Element; Border selects open edges and Element expands selected connected geometry. The panel exposes native editing buttons and transform/snap controls. Viewport includes axis views, zoom extents, quad-view toggle and shading.

Preflight: inspect selection, active collection or scene. The report identifies source-mesh geometry, UV, material, transform and supported rig weight issues. Click object names to focus, export JSON for all findings, and reinspect after changes. No automatic repair or viewer certification. Open boundary and duplicate-position warnings may be intentional. Export DAE via the native File > Export menu or Studio panel.

On the development branch, open Alice and choose Continue with ChatGPT. In Ask Alice enable Model with Alice and request a pedestal with a box base, cylindrical stem and spherical finial. Review the dimensions and centers for each part, then apply or discard. Apply saves a recovery copy. Manual API use is optional and separately billed. Local modeling and export work offline.

This is an experimental 5.3 runtime preview, not the compiled 5.4 Alpha fork. Install alongside your current Blender; use disposable project copies. Existing full source build remains separate. No native package builder, Rain transfer or live region installation in this milestone.
