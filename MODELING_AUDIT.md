# Nexus Studio — Master 3D Modeling Tool Checklist

**Checked on 2026-12-23 against Nexus Studio 0.1.63 (3deff86e).** The 10 wrong results found then are fixed in 0.1.64. Snapping was added in 0.1.65, drawing lines in 0.1.72, Extrude for lines in 0.1.73, Lathe and holes for lines in 0.1.74, Sweep in 0.1.75, the everyday polygon tools in 0.1.76, Loft in 0.1.77, Bend, Twist, Taper and Stretch in 0.1.78, Mirror and Symmetry in 0.1.79, Array and Measure Distance in 0.1.80, copying polygons, exact values and right-click menus for selected parts in 0.1.81, Tube, Pyramid, Prism, Wedge and Rounded Box in 0.1.82, Ellipse, Polygon, Star, Helix and Text lines and Fillet in 0.1.83, Break and Trim for lines in 0.1.84, Weld for lines in 0.1.85, reference pictures in 0.1.86, Freeze and layers in 0.1.87, Cut and Paint in 0.1.88, the modifier list and Noise in 0.1.89, FFD in 0.1.90, Edit Poly in 0.1.91, unwrapping with seams and AO maps in 0.1.92, LOD models, physics shapes and the land impact estimate in 0.1.93, and walls, doors and windows in 0.1.94, stairs and railings in 0.1.95 and roofs in 0.1.96 (not separate lines in this list), FBX in 0.1.97, and Remove, Constraints, chamfer Depth and Repeat Last in 0.1.98, and Preserve UVs, Loop and Ring for polygons and Target Weld for edges in 0.1.99. Check Model with Repair and Close Holes was added in 0.1.120. Optimize was added in 0.1.121. Slice and Crease were added in 0.1.122. Extrude Along Spline was added in 0.1.128. Marked copy of the original checklist; the original wording is unchanged.

- `[x]` = done: found in the code. Main polygon tools, undo and saving were also run on simple test shapes. **It does not mean somebody tried it by hand in the running app.**
- 🟡 = partly there, with what is missing
- 🟠 = there, but gives a wrong result
- ⚪ = not needed
- empty box without a mark = missing

| Result | Items |
|---|---:|
| Done | 637 |
| 🟡 Partly | 111 |
| 🟠 Wrong | 0 |
| Missing | 597 |
| ⚪ Not needed | 68 |
| Total | 1413 |

**The most important question in this list, the mesh itself:** Nexus edits real polygons with any number of corners, not drawing triangles. That base is sound. UV seams and creases are stored on edges. A sharp edge of its own, apart from smoothing groups, is not there yet.


This is the baseline I would use to audit Nexus Studio against established modeling applications such as Blender, Maya, 3ds Max, Cinema 4D, and SketchUp.

I've included foundational tools, professional modeling essentials, editing operations, supporting functionality, and the less obvious tools that are frequently overlooked during development.

**This is a requirements checklist, not a claim that Nexus Studio currently lacks these tools.** I haven't inspected Claude's changes or the current codebase.

### Priority legend

- 🔴 **P0 — Fundamental.** Required for a usable polygon modeling application.
- 🟠 **P1 — Essential.** Expected in a professional modeling application.
- 🟡 **P2 — Extended.** Important for a comprehensive modeling application.

---

# 1. Primitive Creation 🔴

### Standard primitives

- [x] Cube / Box
- [x] Plane
- [x] Grid
- [x] UV Sphere
- [x] Icosphere
- [x] Cylinder
- [x] Cone
- [x] Truncated cone
- [x] Torus
- [ ] 🟡 Circle (partly: as a line, not as a filled surface)
- [ ] Disc
- [ ] Ring / Annulus
- [ ] Triangle
- [x] Rectangle
- [ ] 🟡 Polygon with adjustable sides (partly: the Polygon line; Extrude makes it a solid)
- [x] Pyramid
- [x] Capsule
- [x] Tube / Hollow cylinder
- [x] Hemisphere
- [ ] Empty mesh
- [ ] Single vertex
- [ ] Empty / Null object

### Primitive creation parameters

- [x] Width, height and depth
- [ ] 🟡 Radius and diameter (partly: radius yes, diameter no)
- [ ] Inner and outer radius
- [x] Segment count
- [x] Ring count
- [ ] 🟡 Subdivision count (partly: segments only)
- [x] Height segments
- [ ] Cap configuration
- [ ] Open-ended geometry
- [ ] Partial arc creation
- [ ] 🟡 Smooth or flat shading (partly: chosen after creation, not while creating)
- [ ] 🟡 Generate UV coordinates (partly: made afterwards with Create UV Map)
- [x] Creation position
- [ ] 🟡 Creation orientation (partly: follows the view you draw in)
- [x] Interactive viewport creation
- [x] Editable creation parameters
- [x] Numerical dimension entry
- [ ] Reset creation parameters

---

# 2. Modeling and Editing Modes 🔴

- [x] Object mode
- [x] Mesh edit mode
- [x] Vertex selection mode
- [x] Edge selection mode
- [x] Face selection mode
- [ ] Combined component selection
- [ ] Multi-object edit mode
- [x] Element / Mesh island selection
- [x] Boundary selection mode
- [x] Local / Isolation mode
- [x] Pivot editing mode
- [ ] Origin editing mode
- [x] Curve editing mode
- [ ] Sculpt mode 🟡
- [x] UV editing mode 🟠
- [ ] Vertex painting mode 🟡
- [x] Weight painting mode 🟡

---

# 3. Selection Tools 🔴

### Standard selection

- [x] Click selection
- [x] Add to selection
- [x] Subtract from selection
- [x] Toggle selection
- [x] Select all
- [x] Deselect all
- [x] Invert selection
- [x] Box selection
- [ ] Circle / Brush selection
- [ ] Lasso selection
- [ ] Paint selection
- [ ] 🟡 Select through geometry (partly: clicks go through with X-Ray; a box always goes through)
- [ ] 🟡 Visible-only selection (partly: clicks, not a box)
- [ ] Backface selection filtering
- [ ] Selection cycling through overlapping objects
- [ ] Selection history
- [ ] Active component identification
- [ ] Last selected element
- [ ] Selection lock

### Topology selection 🟠

- [x] Edge loop selection
- [x] Edge ring selection
- [x] Face loop selection
- [x] Face ring selection
- [x] Boundary loop selection
- [x] Connected geometry selection
- [x] Linked mesh selection
- [x] Mesh island selection
- [ ] Shortest path selection
- [x] Grow selection
- [x] Shrink selection
- [ ] Checker deselect
- [ ] Select every Nth element
- [ ] Select sharp edges
- [ ] Select smooth edges
- [ ] Select coplanar faces
- [ ] Select by face angle
- [ ] Select by normal direction
- [ ] Select similar
- [x] Select by material
- [ ] Select by vertex group
- [ ] Select by edge length
- [ ] Select by face area
- [ ] Select by vertex valence
- [ ] Select triangles
- [ ] Select quads
- [ ] Select N-gons
- [x] Select non-manifold geometry
- [x] Select loose geometry
- [ ] 🟡 Select overlapping geometry (partly: polygons that are exactly the same)
- [ ] Select interior faces
- [x] Select open boundaries
- [ ] Select UV seams
- [x] Select creased edges
- [ ] Mirror selection
- [ ] Convert selection between vertices, edges and faces
- [x] Save and recall selection sets

---

# 4. Transformation Tools 🔴

### Basic transformations

- [x] Move / Translate
- [x] Rotate
- [x] Scale
- [x] Uniform scale
- [x] Nonuniform scale
- [x] Negative scale
- [x] Mirror / Flip
- [ ] Shear
- [x] Transform individual components
- [x] Transform multiple objects simultaneously
- [x] Duplicate and transform
- [ ] Repeat last transformation
- [ ] Reset transformations
- [ ] Apply / Freeze transformations
- [ ] Clear location
- [ ] Clear rotation
- [ ] Clear scale
- [ ] Match transformations
- [ ] Copy and paste transformations

### Constraints

- [x] X-axis constraint
- [x] Y-axis constraint
- [x] Z-axis constraint
- [x] XY-plane constraint
- [x] XZ-plane constraint
- [x] YZ-plane constraint
- [ ] Axis exclusion
- [x] Local-axis constraint
- [ ] Normal-axis constraint
- [ ] Custom-axis constraint
- [ ] Lock individual transform channels
- [x] Preserve proportions

### Numerical transformations

- [x] Exact position entry
- [x] Exact rotation entry
- [x] Exact scale entry
- [ ] 🟡 Exact dimension entry (partly: only for starter shapes that were not edited yet)
- [x] Relative numerical entry
- [x] Absolute numerical entry
- [ ] Mathematical expression input
- [ ] 🟡 Incremental transformation (partly: Move only)
- [ ] Precision movement
- [ ] Configurable rotation increments
- [ ] Configurable scale increments
- [x] Live transformation readout
- [x] Confirm and cancel transformations

---

# 5. Transform Gizmos and Coordinate Systems 🔴

- [x] Move gizmo
- [x] Rotation gizmo
- [x] Scale gizmo
- [ ] Universal transform gizmo
- [x] Axis handles
- [x] Plane handles
- [x] Center handles
- [ ] Screen-space rotation
- [ ] Trackball rotation
- [ ] Gizmo size adjustment
- [ ] 🟡 Gizmo visibility toggle (partly: hidden while Select is on for objects)
- [x] Hover highlighting
- [x] Active-axis highlighting
- [x] Global / World coordinates
- [x] Local / Object coordinates
- [ ] Normal coordinates
- [x] View coordinates
- [x] Parent coordinates
- [ ] Gimbal coordinates
- [ ] Custom transform orientations
- [ ] Create orientation from selection
- [ ] Working plane / Construction plane
- [ ] Align working plane to face

---

# 6. Pivot Points and Object Origins 🔴

- [ ] 🟡 Median point pivot (partly: for selected parts only)
- [ ] Bounding box center pivot
- [ ] 🟡 Individual origins pivot (partly: believed to work this way, always on, no choice; not tested)
- [ ] Active element pivot
- [ ] World origin pivot
- [x] Custom pivot point
- [ ] 3D cursor or equivalent reference point
- [x] Move pivot independently
- [x] Rotate pivot independently
- [ ] Set origin to geometry
- [ ] Set geometry to origin
- [ ] Set origin to selection
- [ ] Set origin to cursor
- [ ] Set origin to world center
- [ ] Set origin to center of mass
- [x] Set origin to bounding box center
- [ ] Set origin to object base
- [x] Snap pivot to vertex
- [x] Snap pivot to edge
- [x] Snap pivot to face
- [x] Reset pivot orientation
- [ ] Temporary pivot override
- [x] Preserve geometry when changing origin

---

# 7. Snapping and Alignment 🔴

### Snapping

- [x] Grid snapping
- [x] Increment snapping
- [x] Absolute grid snapping
- [x] Vertex snapping
- [x] Edge snapping
- [x] Edge midpoint snapping
- [x] Face snapping
- [x] Face center snapping
- [x] Surface snapping
- [x] Object origin snapping
- [ ] Bounding box snapping
- [ ] Intersection snapping
- [ ] Perpendicular snapping
- [x] Angle snapping
- [x] Rotation snapping
- [x] Scale snapping
- [ ] Snap to cursor
- [ ] Cursor to selection
- [ ] Selection to cursor
- [ ] Selection to grid
- [ ] Selection to active element
- [ ] Align rotation to surface normal
- [ ] Project individual elements onto surface
- [ ] Snap while extruding
- [x] Snap while creating geometry
- [ ] Temporary snapping override
- [x] Configurable snapping distance
- [x] Snap target highlighting
- [x] Exclude selected geometry from snapping
- [x] Multiple snap targets

### Alignment 🟠

- [x] Align objects by minimum bounds
- [x] Align objects by maximum bounds
- [x] Align objects by center
- [ ] Align vertices along an axis
- [ ] Align components to a plane
- [x] Align object to another object
- [ ] Align object to face
- [ ] Align object to normal
- [ ] Align object to view
- [x] Distribute objects evenly
- [ ] Distribute components evenly
- [ ] 🟡 Equal spacing (partly: spaces the objects by one side or center, not by equal gaps)
- [x] Drop to ground
- [ ] Place on surface
- [ ] 🟡 Match position (partly: by Align, one side or center)
- [ ] Match rotation
- [ ] Match scale
- [ ] Match dimensions

---

# 8. Vertex Modeling Tools 🔴

- [ ] Create vertex
- [x] Delete vertex
- [x] Move vertex
- [ ] Duplicate vertex
- [ ] Extrude vertex
- [x] Connect vertices
- [ ] Connect vertex path
- [x] Merge vertices
- [x] Merge at center
- [ ] Merge at first selected
- [ ] Merge at last selected
- [ ] Merge at cursor
- [x] Merge by distance
- [x] Target weld
- [x] Interactive welding
- [ ] Automatic merging
- [ ] Split vertices
- [ ] Rip vertices
- [ ] Rip and fill
- [x] Dissolve vertices
- [x] Collapse vertices
- [x] Vertex slide
- [ ] Vertex bevel
- [ ] Vertex chamfer
- [ ] 🟡 Smooth vertices (partly: only in the clothing fit tools)
- [x] Relax vertices
- [x] Flatten vertices
- [ ] Straighten vertices
- [ ] Space vertices evenly
- [ ] Align vertices
- [ ] Project vertices onto surface
- [x] Snap vertices together
- [ ] 🟡 Shrink / Fatten along normals (partly: only in the clothing fit tools)
- [ ] Vertex crease
- [x] Vertex weight editing
- [x] Display vertex coordinates
- [x] Edit individual vertex coordinates

---

# 9. Edge Modeling Tools 🔴

- [ ] Create edge
- [ ] Delete edge
- [ ] Duplicate edge
- [x] Extrude edge
- [ ] 🟡 Extrude edge loop (partly: open borders only)
- [x] Connect edges
- [x] Subdivide edges
- [x] Insert edge loop
- [x] Insert multiple edge loops
- [x] Loop cut and slide
- [ ] Offset edge loop
- [x] Remove edge loop
- [x] Dissolve edge
- [x] Dissolve edge loop
- [x] Collapse edge
- [x] Split edge
- [ ] Rip edge
- [x] Edge slide
- [x] Edge rotation / Spin
- [x] Flip diagonal
- [x] Edge bevel
- [x] Edge chamfer
- [x] Bridge edges
- [x] Bridge edge loops
- [x] Fill edge loop
- [x] Weld edges
- [x] Straighten edges
- [ ] 🟡 Relax edge loops (partly: Relax works on selected edges, but does not keep them on their path)
- [x] Circularize edge loop
- [x] Space edge loops evenly
- [ ] 🟡 Set exact edge length (partly: with Exact Values, for edges that run along X, Y or Z)
- [x] Edge crease
- [ ] Bevel weight
- [ ] 🟡 Mark sharp (partly: by polygon, not by edge)
- [ ] 🟡 Clear sharp (partly: by polygon, not by edge)
- [x] Mark UV seam
- [x] Clear UV seam
- [ ] Display edge length
- [ ] Display edge angles

---

# 10. Face and Polygon Modeling Tools 🔴

- [x] Create face from selection
- [x] Create polygon interactively
- [x] Delete face
- [ ] Delete faces while preserving edges
- [x] Duplicate face
- [x] Extrude face
- [x] Extrude region
- [x] Extrude individual faces
- [x] Extrude along normals
- [ ] Extrude along axis
- [ ] Extrude to cursor
- [x] Extrude along path
- [x] Inset face
- [x] Inset region
- [x] Inset individual faces
- [ ] Outset faces
- [ ] 🟡 Push / Pull faces (partly: by typing a distance, not by dragging)
- [x] Bevel faces
- [ ] 🟡 Bridge faces (partly: delete the polygons first, then bridge the openings)
- [ ] Subdivide faces
- [ ] Poke face
- [x] Triangulate faces
- [ ] Convert triangles to quads
- [ ] 🟡 Create N-gons (partly: by filling a hole)
- [ ] Dissolve faces
- [ ] Limited dissolve
- [ ] Merge coplanar faces
- [ ] Split faces
- [x] Detach faces
- [ ] Extract faces
- [x] Separate faces into new object
- [x] Flip face normals
- [x] Make planar
- [x] Flatten faces
- [ ] 🟡 Solidify faces (partly: whole object only (Shell))
- [ ] Offset surface
- [x] Fill hole
- [ ] Grid fill
- [x] Cap boundary
- [ ] Beautify triangulation
- [x] Assign material to selected faces
- [ ] Display face area
- [ ] Display face centers
- [ ] Display face normals

---

# 11. Cutting and Topology Tools 🔴

- [x] Knife tool
- [x] Multi-cut tool
- [x] Straight-line cut
- [ ] 🟡 Freeform cut (partly: by clicking points, not by drawing)
- [ ] Angle-constrained cut
- [ ] Cut through geometry
- [x] Visible-surface-only cut
- [x] Midpoint cut
- [x] Loop cut
- [ ] Multiple loop cuts
- [ ] Plane cut
- [x] Bisect mesh
- [x] Bisect and fill
- [x] Slice object
- [ ] Split mesh
- [ ] Cross-section creation
- [ ] Knife projection
- [ ] 🟡 Cut using another object (partly: with Boolean only)
- [ ] Intersect faces
- [ ] Intersect and split
- [x] Connect selected components
- [ ] 🟡 Insert supporting edge loops (partly: one loop at a time)
- [ ] Remove supporting edge loops
- [ ] Rebuild edge flow
- [ ] Redirect edge flow
- [ ] 🟡 Subdivide (partly: edges, or the whole object as a modifier)
- [ ] Un-subdivide
- [ ] Adaptive subdivision 🟡
- [ ] Retriangulate
- [x] Preserve UVs during topology changes
- [x] Preserve materials during topology changes

---

# 12. Extrusion Controls 🔴

A functioning extrusion system needs more than a single Extrude button.

- [x] Region extrusion
- [x] Individual extrusion
- [ ] Vertex extrusion
- [x] Edge extrusion
- [x] Face extrusion
- [x] Normal-based extrusion
- [x] Average-normal extrusion
- [ ] Local-axis extrusion
- [ ] Global-axis extrusion
- [ ] Directional extrusion
- [ ] Path extrusion
- [x] Repeated extrusion
- [x] Tapered extrusion
- [ ] Extrude with scale
- [ ] Extrude with rotation
- [x] Exact extrusion distance
- [x] Negative extrusion
- [ ] Extrusion segment count
- [x] Keep faces together
- [x] Maintain connected boundaries
- [x] Prevent unintended internal faces
- [ ] Live preview
- [ ] Cancel without leftover geometry
- [ ] Adjustable last-operation parameters

---

# 13. Bevel and Chamfer Controls 🔴

- [ ] Vertex bevel
- [x] Edge bevel
- [ ] Face boundary bevel
- [x] Single-segment chamfer
- [x] Multi-segment bevel
- [x] Exact bevel width
- [ ] Percentage-based width
- [ ] Offset-based width
- [x] Adjustable segment count
- [x] Adjustable profile
- [x] Rounded profile
- [x] Concave profile
- [ ] Custom profile
- [ ] 🟡 Clamp overlap (partly: too wide is refused instead of limited)
- [ ] Angle-based bevel
- [ ] Weight-based bevel
- [ ] Vertex group bevel
- [ ] Inner miter controls
- [ ] Outer miter controls
- [ ] Harden normals
- [x] Material assignment
- [ ] 🟡 Preserve UV seams (partly: they stay, except on an edge that is beveled itself)
- [x] Live bevel preview
- [x] Non-destructive bevel modifier
- [ ] 🟡 Editable bevel after creation (partly: the newest chamfer, or when added as a modifier)

---

# 14. Boolean Modeling 🔴

- [x] Union
- [x] Difference / Subtract
- [x] Intersection
- [x] Slice
- [ ] Split
- [ ] Boolean trim
- [ ] Multiple cutter objects
- [ ] Boolean using collections
- [ ] Live Boolean preview
- [ ] Non-destructive Boolean modifier
- [x] Apply Boolean
- [ ] Remove Boolean
- [ ] Hide cutter
- [x] Preserve cutter
- [ ] Wireframe cutter display
- [x] Reverse Boolean operands
- [ ] Reorder Boolean operations
- [ ] Fast calculation mode
- [ ] Robust calculation mode
- [x] Coplanar surface handling
- [x] Overlapping geometry handling
- [x] Material transfer
- [x] Correct resulting normals
- [x] Result validation
- [x] Meaningful Boolean failure reporting
- [ ] Boolean cleanup tools

---

# 15. Mesh Construction Tools 🟠

- [x] Bridge edge loops
- [ ] Bridge with subdivision controls
- [ ] Bridge with twist controls
- [ ] Bridge with interpolation controls
- [ ] Grid fill
- [x] Fill holes
- [x] Cap ends
- [ ] Skin geometry from edges
- [x] Loft between profiles
- [x] Sweep profile along path
- [x] Revolve / Lathe
- [ ] Spin
- [ ] Screw / Helical extrusion
- [ ] 🟡 Pipe creation (partly: straight tube only)
- [ ] Tube creation from edges
- [ ] Wireframe geometry generation
- [ ] Convert edges to curves
- [x] Convert curves to mesh
- [x] Convert text to mesh
- [ ] Surface from boundary curves
- [ ] Patch creation
- [x] Shell / Thickness creation
- [ ] Duplicate along path
- [ ] Radial duplication
- [ ] 🟡 Geometry from selected boundaries (partly: extrude open borders)

---

# 16. Deformation Tools 🟠

- [x] Bend
- [x] Twist
- [x] Taper
- [x] Stretch
- [x] Squash (Stretch below zero)
- [ ] Shear
- [ ] Warp
- [ ] Bulge
- [ ] Spherize / To Sphere
- [x] Flatten
- [x] Circularize
- [ ] 🟡 Shrink / Fatten (partly: only in the clothing fit tools)
- [ ] Inflate
- [ ] Deflate
- [ ] 🟡 Smooth (partly: only in the clothing fit tools)
- [x] Relax
- [ ] Randomize
- [x] Noise displacement
- [ ] Texture displacement
- [x] Lattice deformation
- [ ] Curve deformation
- [ ] Surface deformation
- [ ] Mesh deformation
- [ ] Shrinkwrap
- [ ] 🟡 Conform to surface (partly: only in the clothing and cloth tools)
- [ ] Preserve volume
- [ ] Adjustable deformation origin
- [ ] Adjustable deformation limits
- [ ] Deform selected components only

---

# 17. Proportional and Soft Selection Editing 🟠

- [x] Enable / Disable proportional editing
- [x] Adjustable influence radius
- [x] Interactive radius adjustment
- [x] Influence visualization
- [x] Connected geometry only
- [ ] Projected distance mode
- [x] Smooth falloff
- [ ] 🟡 Linear falloff (partly: close to it with Pinch and Bubble)
- [ ] 🟡 Sharp falloff (partly: close to it with Pinch)
- [ ] Constant falloff
- [ ] 🟡 Sphere falloff (partly: close to it with Bubble)
- [ ] Root falloff
- [ ] Inverse-square falloff
- [ ] Random falloff
- [ ] 🟡 Custom falloff curve (partly: Pinch and Bubble shape the curve)
- [x] Proportional move
- [x] Proportional rotation
- [x] Proportional scale
- [ ] Soft selection masking
- [ ] Preserve boundaries

---

# 18. Symmetry and Mirroring 🔴

- [x] Mirror object
- [ ] Mirror selected geometry
- [x] Mirror across X
- [x] Mirror across Y
- [x] Mirror across Z
- [x] Multi-axis mirroring
- [ ] Mirror using custom object
- [ ] Mirror using custom plane
- [x] Symmetrize mesh
- [x] Positive-to-negative symmetry
- [x] Negative-to-positive symmetry (Flip)
- [x] Live symmetrical editing (edit one half; the other follows)
- [ ] Topology-based symmetry
- [x] Mirror modifier
- [x] Merge center vertices
- [x] Adjustable merge threshold
- [ ] Centerline clipping
- [x] Bisect before mirroring (Slice Along Mirror)
- [x] Flip mirror direction
- [x] Preserve UVs
- [ ] Mirror UVs
- [ ] Mirror vertex groups
- [x] Apply symmetry (Convert to Editable Poly)
- [x] Symmetry plane visualization

---

# 19. Duplication and Pattern Tools 🔴

- [x] Duplicate object
- [ ] 🟡 Duplicate selected geometry (partly: polygons, not single points or edges)
- [ ] Linked duplicate
- [x] Independent duplicate
- [ ] Instance creation
- [ ] Make instance unique
- [ ] Duplicate in place
- [x] Duplicate with offset
- [ ] Repeat last duplication
- [x] Linear array
- [x] Radial array
- [x] Grid array
- [x] Circular pattern
- [x] Pattern along curve
- [ ] Pattern on surface 🟡
- [ ] Relative offset
- [x] Constant offset
- [ ] Object-defined offset
- [x] Adjustable copy count
- [ ] Fit array to length
- [x] Fit array to curve
- [ ] Merge array boundaries
- [ ] ⚪ Apply array (not needed: copies are real objects right away)
- [ ] 🟡 Convert instances to objects (partly: copies are always real objects)

---

# 20. Non-Destructive Modifier System 🟠

This should be a core architectural feature of Nexus Studio if professional modeling is the goal.

### Modifier stack management

- [x] Add modifier
- [x] Remove modifier
- [x] Reorder modifiers
- [x] Duplicate modifier
- [x] Rename modifier
- [x] Enable / Disable modifier
- [ ] 🟡 Toggle viewport visibility (partly: same switch as on/off)
- [ ] Toggle render visibility
- [ ] Display modifier in edit mode
- [ ] Edit cage display
- [x] Apply modifier
- [x] Apply all modifiers
- [ ] Copy modifiers between objects
- [ ] Link modifier settings
- [x] Collapse modifier stack
- [ ] Save modifier presets
- [ ] 🟡 Live parameter updates (partly: after pressing Apply Modifier Settings)
- [x] Undo modifier changes
- [ ] 🟡 Dependency error reporting (partly: an error message, no details)

### Essential modifiers

- [ ] Array
- [x] Bevel
- [ ] Boolean
- [x] Mirror
- [x] Subdivision Surface
- [x] Solidify
- [ ] Weld
- [x] Decimate
- [ ] Remesh
- [ ] Triangulate
- [ ] Weighted Normal
- [ ] Edge Split
- [ ] Smooth
- [ ] Corrective Smooth
- [ ] Laplacian Smooth
- [ ] Shrinkwrap
- [x] Simple Deform
- [ ] Displace
- [ ] Curve
- [x] Lattice
- [ ] Screw
- [ ] Skin
- [ ] Wireframe
- [ ] Mask
- [ ] Data Transfer
- [ ] Normal Edit
- [ ] UV Project
- [ ] UV Warp
- [ ] Surface Deform
- [ ] Mesh Deform

---

# 21. Subdivision Surface Modeling 🟠

- [x] Catmull-Clark subdivision
- [ ] Simple subdivision
- [x] Adjustable subdivision levels
- [ ] Separate viewport and render levels
- [x] Subdivision preview toggle
- [ ] 🟡 Editable control cage (partly: shown while editing parts)
- [ ] Optimal edge display
- [ ] Edge creasing
- [ ] Vertex creasing
- [x] Adjustable crease weights
- [ ] Boundary interpolation controls
- [ ] UV smoothing controls
- [ ] Preserve sharp features
- [ ] Preserve custom normals where supported
- [ ] Apply subdivision
- [ ] Subdivide selected faces
- [ ] Un-subdivide
- [x] Supporting loop insertion
- [ ] Subdivision performance controls

---

# 22. Normals and Surface Shading 🔴

- [x] Flat shading
- [x] Smooth shading
- [x] Smooth by angle
- [x] Adjustable smoothing angle
- [x] Per-face shading
- [ ] Recalculate normals outside
- [ ] Recalculate normals inside
- [x] Flip normals
- [x] Unify normals
- [ ] Average normals
- [ ] 🟡 Split normals (partly: with smoothing groups)
- [ ] Merge normals
- [ ] Weighted normals
- [ ] Harden normals
- [ ] Custom normals editing
- [ ] Clear custom normals
- [ ] Transfer normals
- [ ] Point normals toward target
- [ ] 🟡 Mark sharp edges (partly: by polygon, not by edge)
- [ ] 🟡 Clear sharp edges (partly: by polygon, not by edge)
- [x] Smoothing groups
- [ ] Display vertex normals
- [ ] Display face normals
- [ ] Display split normals
- [ ] Adjustable normal display length
- [ ] Face orientation overlay
- [ ] Backface culling
- [x] Detect inverted faces

---

# 23. Mesh Cleanup and Repair 🔴

This is one of the most commonly underestimated areas of modeling software.

### Detection

- [x] Duplicate vertices
- [ ] Duplicate edges
- [x] Duplicate faces
- [ ] 🟡 Overlapping vertices (partly: along open edges)
- [ ] 🟡 Overlapping faces (partly: only when they are exactly the same)
- [x] Non-manifold edges
- [ ] Non-manifold vertices
- [x] Open boundaries
- [x] Holes
- [x] Loose vertices
- [ ] Loose edges
- [ ] 🟡 Disconnected geometry (partly: one connected part at a time)
- [ ] Internal faces
- [x] Inverted normals
- [x] Inconsistent normals
- [x] Zero-length edges
- [x] Zero-area faces
- [x] Degenerate polygons
- [ ] Self-intersections
- [ ] Non-planar faces
- [ ] Concave polygons
- [ ] Extremely thin triangles
- [x] Invalid mesh references
- [x] Invalid numerical coordinates

### Repair

- [x] Merge by distance
- [x] Remove doubles
- [x] Delete loose geometry
- [x] Remove duplicate faces
- [ ] Remove internal faces
- [x] Degenerate dissolve
- [ ] Limited dissolve
- [x] Fill holes
- [x] Cap boundaries
- [x] Repair normals
- [x] Weld boundaries
- [x] Make faces planar
- [ ] Split non-planar faces
- [ ] Split concave faces
- [ ] 🟡 Triangulate invalid polygons (partly: by hand with Triangulate)
- [x] Rebuild mesh connectivity
- [ ] Recalculate mesh data
- [ ] 🟡 Automated cleanup with preview (partly: problems are listed and marked first; no picture of the result)
- [ ] 🟡 Configurable cleanup tolerance (partly: weld distance only)
- [x] Select detected problems
- [x] Mesh integrity report
- [x] Watertight mesh validation

---

# 24. Remeshing and Retopology 🟠

- [ ] Voxel remesh
- [ ] Quad remesh
- [ ] Triangle remesh
- [ ] Adaptive remesh
- [ ] Adjustable target polygon count
- [ ] Adjustable voxel size
- [ ] Preserve sharp boundaries
- [ ] Preserve volume
- [ ] Preserve material boundaries
- [x] Decimate by ratio
- [x] Decimate by target count
- [ ] Planar decimation
- [ ] Un-subdivision decimation
- [ ] Manual retopology
- [ ] Quad drawing
- [ ] Surface-constrained vertex creation
- [ ] Surface-constrained edge extrusion
- [ ] Automatic surface projection
- [ ] Retopology overlay
- [ ] Retopology offset
- [ ] Relax projected geometry
- [ ] Shrinkwrap retopology
- [ ] Symmetrical retopology
- [ ] Edge flow adjustment
- [ ] Poly Build or equivalent tool
- [ ] Source mesh visibility controls

---

# 25. Curve and Spline Modeling 🟠

### Curve creation

- [x] Bézier curve
- [x] Bézier circle
- [ ] NURBS curve
- [ ] NURBS circle
- [x] Polyline
- [x] Straight line
- [x] Arc
- [x] Ellipse
- [x] Rectangle
- [x] Rounded rectangle
- [x] Polygon
- [x] Star
- [x] Spiral
- [x] Helix
- [ ] Freehand curve
- [x] Pen tool

### Curve editing

- [x] Add control point
- [x] Delete control point
- [ ] Extrude control point
- [x] Move control points
- [ ] Subdivide curve
- [x] Join curves
- [x] Split curve
- [x] Trim curve
- [ ] Extend curve
- [x] Close curve
- [x] Open curve
- [ ] Reverse curve direction
- [x] Smooth curve
- [ ] Simplify curve
- [ ] Offset curve
- [x] Fillet curve corners
- [x] Automatic handles
- [ ] Vector handles
- [x] Aligned handles
- [x] Free handles
- [ ] Adjust point radius
- [ ] Adjust point tilt
- [x] Adjust curve resolution
- [ ] Resample curve
- [ ] Convert spline type

### Curve geometry

- [x] Curve extrusion
- [ ] Curve bevel
- [ ] 🟡 Custom bevel profile (partly: Sweep runs a drawn line along a curve)
- [ ] Taper object
- [ ] Fill closed curve
- [x] Cap curve ends
- [x] Sweep along curve
- [x] Loft curves
- [x] Revolve curves
- [x] Convert curve to mesh
- [ ] Convert mesh edges to curve

---

# 26. Text Modeling 🟠

- [x] Create 3D text
- [ ] Edit text content
- [x] Import fonts
- [x] Font selection
- [x] Font size
- [ ] 🟡 Bold and italic variants (partly: by choosing a bold or italic font file)
- [ ] Character spacing
- [ ] Word spacing
- [ ] Line spacing
- [ ] Kerning
- [ ] Horizontal alignment
- [ ] Vertical alignment
- [x] Text extrusion
- [x] Text bevel
- [ ] Bevel resolution
- [x] Text thickness
- [ ] Text along curve
- [ ] Convert text to curve
- [x] Convert text to mesh
- [ ] Separate characters
- [ ] Preserve editable text parameters

---

# 27. Sculpting Tools 🟡

If Nexus Studio is intended to be a complete general-purpose 3D creation suite, these should also be included.

### Brushes

- [ ] Draw
- [ ] Draw Sharp
- [ ] Clay
- [ ] Clay Strips
- [x] Inflate
- [x] Deflate
- [ ] Grab
- [ ] Move
- [x] Smooth
- [ ] Flatten
- [ ] Scrape
- [ ] Fill
- [x] Crease
- [ ] Pinch
- [ ] Blob
- [ ] Snake Hook
- [ ] Elastic Deform
- [ ] Twist
- [ ] Pose
- [ ] Polish
- [ ] Layer
- [ ] Mask

### Sculpt controls

- [x] Brush size
- [x] Brush strength
- [ ] Brush hardness
- [ ] Brush falloff
- [ ] Brush spacing
- [ ] Brush textures and alphas
- [ ] Pen pressure support
- [ ] Stroke stabilization
- [ ] Symmetry
- [ ] Radial symmetry
- [ ] Dynamic topology
- [ ] Voxel remeshing
- [ ] Multiresolution sculpting
- [ ] Mask painting
- [ ] Invert mask
- [ ] Clear mask
- [ ] Grow and shrink mask
- [ ] Face sets
- [ ] Hide unmasked geometry
- [ ] Sculpt detail preservation

---

# 28. UV Mapping and Editing 🟠

### UV generation

- [x] Automatic unwrap
- [ ] Angle-based unwrap
- [x] Conformal unwrap
- [x] Smart UV projection
- [x] Planar projection
- [x] Box projection
- [x] Cylindrical projection
- [x] Spherical projection
- [ ] Project from view
- [ ] Follow active quads
- [ ] Lightmap UV generation
- [x] Mark seams
- [x] Clear seams
- [ ] Generate seams from islands
- [x] Multiple UV channels
- [ ] Rename UV channels
- [ ] Copy UV channels

### UV editing

- [x] Dedicated UV editor
- [ ] 🟡 UV vertex selection (partly: corners of selected polygons)
- [ ] UV edge selection
- [x] UV face selection
- [x] UV island selection
- [x] Synchronize mesh and UV selection
- [x] Move UVs
- [x] Rotate UVs
- [x] Scale UVs
- [ ] Mirror UVs
- [ ] Flip UVs
- [x] Stitch UVs
- [ ] Split UVs
- [ ] Weld UVs
- [ ] Pin and unpin UVs
- [x] Relax UVs
- [x] Minimize stretch
- [ ] Straighten UVs
- [ ] Align UVs
- [ ] Snap UVs
- [x] Pack UV islands
- [ ] 🟡 Average island scale (partly: Unwrap gives every piece its true size, but there is no button for pieces you scaled yourself)
- [x] Adjustable packing margins
- [ ] Texel density controls
- [ ] Overlapping UV detection
- [ ] Flipped UV detection
- [ ] UV distortion visualization
- [ ] Checker texture preview
- [ ] UDIM support 🟡
- [ ] Export UV layout

---

# 29. Object Management 🔴

- [x] Create object
- [x] Delete object
- [x] Rename object
- [ ] Batch rename
- [x] Duplicate object
- [x] Copy object
- [x] Cut object
- [x] Paste object
- [x] Join objects
- [x] Separate by selection
- [ ] Separate by material
- [x] Separate by loose parts
- [x] Group objects
- [x] Ungroup objects
- [x] Parent objects
- [x] Unparent objects
- [x] Preserve world transforms during parenting
- [ ] Parent to vertex
- [ ] Parent to three vertices
- [ ] Select hierarchy
- [ ] Select children
- [ ] Select parent
- [x] Hide selected
- [x] Hide unselected
- [x] Unhide all
- [x] Isolate selection
- [ ] Lock object
- [ ] Lock selection
- [ ] Lock transformations
- [x] Freeze object
- [ ] Convert object type
- [ ] Make data unique
- [ ] Link object data
- [ ] Replace object geometry
- [ ] 🟡 Object color assignment (partly: through a material)
- [ ] Object display type
- [ ] Bounding box display
- [ ] Display object names
- [ ] 🟡 Object properties inspector (partly: spread over the Modify sections)

---

# 30. Scene Hierarchy and Organization 🔴

- [x] Outliner / Scene hierarchy
- [x] Collections / Layers
- [ ] Nested collections
- [x] Create collection
- [x] Delete collection
- [ ] Duplicate collection
- [x] Rename collection
- [x] Move objects between collections
- [ ] Drag-and-drop hierarchy editing
- [x] Collection visibility
- [x] Collection locking
- [ ] Collection isolation
- [ ] Collection color coding
- [ ] Collection instances
- [ ] Search objects
- [ ] Filter by object type
- [ ] Filter by visibility
- [ ] Filter by selection
- [x] Hierarchy selection synchronization
- [x] Expand and collapse hierarchy
- [ ] Locate selected object
- [ ] Sort objects
- [x] Object visibility controls
- [ ] Object selectability controls
- [ ] Reference geometry controls
- [ ] Remove unused scene data

---

# 31. Viewport Navigation 🔴

- [x] Orbit
- [x] Pan
- [x] Zoom
- [ ] 🟡 Dolly (partly: same as Zoom)
- [ ] Zoom to cursor
- [x] Frame selected
- [x] Frame all
- [ ] Focus on component selection
- [x] Orbit around selection
- [ ] Orbit around cursor
- [x] Perspective view
- [x] Orthographic view
- [x] Front view
- [x] Back view
- [x] Left view
- [x] Right view
- [x] Top view
- [x] Bottom view
- [ ] Isometric view
- [ ] Camera view
- [ ] Align view to selected face
- [ ] Align view to active object
- [x] View navigation cube
- [ ] View axis gizmo
- [x] Quad view
- [x] Multiple viewports
- [x] Maximize viewport
- [ ] 🟡 Fullscreen viewport (partly: Maximize fills the view area, not the whole screen)
- [ ] Save custom views
- [ ] Restore custom views
- [ ] Previous view
- [ ] Reset view
- [ ] Adjustable clipping planes
- [ ] Adjustable field of view
- [ ] Adjustable navigation sensitivity
- [ ] Trackpad navigation
- [ ] Configurable mouse navigation

---

# 32. Viewport Display and Overlays 🔴

### Shading modes

- [ ] Bounding box mode
- [x] Wireframe mode
- [x] Solid mode
- [ ] 🟡 Material preview (partly: color and diffuse picture)
- [ ] Rendered preview
- [x] X-ray mode
- [ ] Adjustable X-ray opacity
- [ ] MatCap display
- [ ] Studio lighting
- [ ] Flat lighting
- [ ] Ambient occlusion
- [ ] Cavity shading
- [ ] Shadows
- [ ] Backface culling
- [ ] Transparency display

### Modeling overlays

- [x] Floor grid
- [ ] 🟡 Adaptive grid (partly: it follows the view, but its squares keep the size you choose)
- [x] Configurable grid spacing
- [ ] World axes
- [ ] Object origins
- [ ] 3D cursor
- [x] Selection outlines
- [ ] Active object outline
- [x] Vertex display
- [x] Edge display
- [x] Face display
- [ ] Face centers
- [x] Wireframe over solid
- [ ] Hidden edge display
- [ ] Vertex normals
- [ ] Face normals
- [ ] Face orientation colors
- [ ] Sharp edge colors
- [x] UV seam colors
- [x] Crease colors
- [ ] Bevel weight colors
- [x] Non-manifold highlighting
- [ ] Object names
- [ ] Relationship lines
- [ ] Dimensions
- [ ] Edge lengths
- [ ] Face areas
- [ ] Angles
- [ ] Selection statistics
- [ ] Polygon statistics
- [ ] Frame rate
- [x] Overlay master toggle
- [ ] Adjustable vertex and edge display size

---

# 33. Measurement and Precision Modeling 🔴

- [x] Ruler tool
- [x] Distance measurement
- [ ] Angle measurement
- [ ] Radius measurement
- [ ] Diameter measurement
- [ ] 🟡 Edge length measurement (partly: click both ends with Measure Distance)
- [ ] Face area measurement
- [ ] Surface area calculation
- [ ] Volume calculation
- [ ] Bounding box dimensions
- [ ] Thickness measurement
- [ ] 🟡 Persistent measurement annotations (partly: they stay until Measure Distance is switched off)
- [x] Snap measurement endpoints
- [ ] Editable measurement values
- [ ] 🟡 Exact dimension resizing (partly: starter shapes only)
- [ ] Set distance between vertices
- [ ] Set distance between objects
- [ ] Dimension labels
- [ ] Construction lines
- [ ] Construction planes
- [ ] Guide points
- [ ] Reference planes
- [ ] Cross-section visualization
- [ ] Scale using reference distance

### Unit systems

- [ ] Unitless
- [x] Metric
- [ ] 🟡 Imperial (partly: inches only, no feet)
- [ ] Millimeters
- [x] Centimeters
- [x] Meters
- [ ] Kilometers
- [x] Inches
- [ ] Feet
- [x] Degrees
- [ ] Radians
- [x] Automatic unit conversion
- [ ] Configurable numerical precision
- [ ] Scene scale configuration
- [ ] 🟡 Consistent import and export units (partly: converted on import and export; not checked for every format)

---

# 34. Reference Images and Modeling Guides 🟠

- [x] Import reference image
- [x] Front reference image
- [x] Side reference image
- [x] Top reference image
- [x] Image planes
- [x] Background images
- [x] Adjustable opacity
- [x] Image locking
- [x] Image scaling
- [x] Image rotation
- [x] Image positioning
- [ ] Image cropping
- [x] Image flipping
- [x] Maintain image aspect ratio
- [x] Reference image visibility by view
- [x] Display in front of geometry
- [x] Display behind geometry
- [x] Calibrate image using known dimensions
- [ ] Modeling annotations
- [ ] Draw viewport guides
- [ ] Erase viewport guides

---

# 35. Materials Supporting Modeling 🟠

- [x] Create material
- [ ] Rename material
- [ ] Duplicate material
- [ ] Delete material
- [ ] 🟡 Material slots (partly: per polygon; no slot list)
- [x] Multiple materials per mesh
- [x] Assign material to object
- [x] Assign material to selected faces
- [x] Select faces by material
- [ ] Remove unused material slots
- [ ] Copy materials between objects
- [ ] Material eyedropper
- [x] Base color
- [ ] ⚪ Metallic (not needed: PBR)
- [ ] ⚪ Roughness (not needed: PBR)
- [ ] 🟡 Specular (partly: the picture is stored, not shown on the model)
- [ ] 🟡 Transparency (partly: the picture is stored, not shown on the model)
- [ ] ⚪ Emission (not needed: PBR)
- [ ] 🟡 Normal maps (partly: the picture is stored, not shown on the model)
- [ ] 🟡 Bump maps (partly: the picture is stored, not shown on the model)
- [ ] Displacement maps
- [x] Ambient occlusion maps
- [x] Texture import
- [x] Texture scaling
- [x] Texture rotation
- [x] Texture offset
- [ ] Texture wrapping
- [x] UV channel selection
- [ ] 🟡 Material preview (partly: color swatch only)
- [ ] 🟡 Missing texture detection (partly: pictures are kept inside the project, so they seldom go missing)
- [ ] Relink missing textures

---

# 36. Mesh Data and Attributes 🟠

- [ ] 🟡 Vertex groups (partly: as bones)
- [ ] 🟡 Create vertex group (partly: by adding a bone)
- [x] Assign vertices to group
- [ ] 🟡 Remove vertices from group (partly: by setting the weight to 0)
- [ ] Select vertices by group
- [x] Vertex weight editing
- [x] Normalize weights
- [ ] Vertex colors
- [ ] Color attributes
- [ ] Per-vertex attributes
- [ ] Per-edge attributes
- [ ] 🟡 Per-face attributes (partly: materials and smoothing)
- [x] Per-face-corner attributes
- [ ] Custom attributes
- [x] Material indices
- [x] UV channels
- [x] Edge crease values
- [ ] Bevel weights
- [ ] Sharp edge flags
- [x] Seam flags
- [ ] 🟡 Transfer mesh attributes (partly: bone weights only)
- [ ] 🟡 Preserve attributes during editing (partly: Boolean works smoothing groups out again instead of keeping them)
- [ ] Shape keys / Morph targets 🟡

---

# 37. File Management 🔴

- [x] New project
- [x] Open project
- [x] Save project
- [x] Save As
- [ ] Save Copy
- [ ] Incremental save
- [x] Recent projects
- [x] Autosave
- [x] Configurable autosave interval
- [ ] 🟡 Backup files (partly: automatic recovery copies, not a backup next to your file)
- [x] Crash recovery
- [x] Recover previous session
- [x] Unsaved changes warning
- [ ] Revert to saved version
- [ ] Project templates
- [ ] Project settings
- [ ] Append objects from another project
- [ ] Link external objects
- [x] Pack external resources
- [ ] ⚪ Unpack external resources (not needed: everything stays inside the project file)
- [ ] ⚪ Relative file paths (not needed: everything stays inside the project file)
- [ ] Missing resource management
- [ ] 🟡 File version compatibility (partly: not checked with older versions in this audit)
- [ ] Scene thumbnail generation
- [x] Preserve modifier stack on save
- [x] Preserve editable mesh topology
- [x] Preserve materials and UVs
- [x] Preserve object hierarchy
- [x] Preserve scene units
- [ ] Preserve custom attributes

---

# 38. Import and Export 🔴

### Core formats

| Format | Import | Export | Priority |
|---|:---:|:---:|---|
| Nexus native project | ✅ | ✅ | 🔴 |
| OBJ / MTL | ✅ | ✅ | 🔴 |
| STL | ✅ | ✅ | 🔴 |
| glTF | ✅ | ❌ | 🔴 |
| GLB | ✅ | ❌ | 🔴 |
| FBX | ✅ | ✅ | 🟠 |
| PLY | ❌ | ❌ | 🟠 |
| 3MF | ⚪ | ⚪ | not needed |
| SVG | ❌ | ❌ | 🟠 |
| DXF | ❌ | ❌ | 🟠 |
| USD / USDA / USDC | ❌ | ❌ | 🟠 |
| USDZ | ❌ | ❌ | 🟡 |
| Alembic | ❌ | ❌ | 🟡 |
| COLLADA | ✅ | ✅ | 🟡 |
| STEP | ⚪ | ⚪ | not needed |
| IGES | ⚪ | ⚪ | not needed |

STEP and IGES require appropriate CAD geometry support for reliable native interchange.

### Import and export settings

- [x] Export selected objects only
- [ ] Export visible objects only
- [ ] Export collections
- [ ] Batch export
- [x] Apply modifiers on export
- [x] Apply transformations on export
- [ ] 🟡 Triangulate on export (partly: STL and FBX; use Triangulate for the rest)
- [x] Coordinate system conversion
- [x] Up-axis selection
- [ ] Forward-axis selection
- [x] Unit conversion
- [ ] Scale conversion
- [x] Preserve normals
- [x] Preserve UVs
- [ ] 🟡 Preserve materials (partly: FBX carries all maps, DAE the diffuse picture only)
- [ ] Preserve vertex colors
- [ ] 🟡 Preserve hierarchy (partly: not checked for every format)
- [x] Preserve object names
- [x] Embed textures where supported
- [x] Import validation
- [x] Export validation
- [ ] 🟡 Progress indicator (partly: messages only, no bar)
- [x] Cancel operation
- [x] Detailed error reporting

---

# 39. Undo, Redo and Operation History 🔴

- [x] Undo
- [x] Redo
- [x] Multiple undo levels
- [ ] Configurable undo depth
- [ ] Undo history panel
- [ ] Jump to previous history state
- [x] Undo mesh edits
- [x] Undo object transformations
- [x] Undo object deletion
- [x] Undo modifier operations
- [x] Undo Boolean operations
- [x] Undo material changes
- [x] Undo UV edits
- [x] Undo hierarchy changes
- [x] Undo numerical property changes
- [x] Group continuous interactions into one undo step
- [x] Cancel active operation
- [x] Restore exact pre-operation state
- [x] Repeat last operation
- [ ] Adjust last operation
- [ ] Reapply operation with different settings
- [x] Memory-efficient history
- [x] Prevent failed operations from corrupting history

---

# 40. Modeling User Interface 🔴

- [x] Modeling toolbar
- [x] Context-sensitive toolbar
- [x] Object context menu
- [x] Vertex context menu
- [x] Edge context menu
- [x] Face context menu
- [ ] 🟡 Properties inspector (partly: spread over the Modify sections)
- [x] Transform inspector
- [ ] Mesh properties panel
- [x] Modifier properties panel
- [ ] 🟡 Tool settings panel (partly: the numbers sit next to each button)
- [ ] Last operation panel
- [ ] Searchable command palette
- [ ] Tool search
- [x] Keyboard shortcuts
- [ ] Custom keyboard shortcuts
- [ ] Shortcut conflict detection
- [x] Tooltips
- [ ] 🟡 Shortcut hints (partly: only on some buttons)
- [ ] Context-sensitive help
- [x] Status bar
- [x] Active tool indicator
- [x] Current mode indicator
- [ ] Current selection count
- [x] Active constraint indicator
- [x] Numerical input feedback
- [ ] 🟡 Operation progress indicator (partly: messages only)
- [x] Error notifications
- [x] Warning notifications
- [x] User-configurable workspace
- [x] Dockable panels
- [x] Resizable panels
- [x] Collapsible panels
- [ ] Workspace presets
- [x] Save workspace layout
- [x] Restore default workspace
- [x] Dark and light themes
- [ ] UI scaling
- [ ] 🟡 High-DPI support (partly: not tested on a high-DPI screen)

---

# 41. Parametric and CAD-Style Modeling 🟡

**Not needed:** Nikki decided on 2026-12-25 that Nexus leaves out engineering tools.

These become particularly important if Nexus Studio targets product design, architecture, engineering or 3D printing.

- [x] Editable parametric primitives
- [ ] ⚪ Construction history
- [ ] ⚪ Editable modeling features
- [ ] ⚪ Dimension-driven geometry
- [ ] ⚪ 2D sketch mode
- [ ] ⚪ Sketch planes
- [ ] ⚪ Sketch extrusion
- [ ] ⚪ Sketch revolution
- [ ] ⚪ Sketch trimming
- [ ] ⚪ Sketch extension
- [ ] ⚪ Sketch offset
- [ ] ⚪ Horizontal constraint
- [ ] ⚪ Vertical constraint
- [ ] ⚪ Parallel constraint
- [ ] ⚪ Perpendicular constraint
- [ ] ⚪ Coincident constraint
- [ ] ⚪ Tangent constraint
- [ ] ⚪ Concentric constraint
- [ ] ⚪ Equal length constraint
- [ ] ⚪ Fixed constraint
- [ ] ⚪ Distance constraint
- [ ] ⚪ Angle constraint
- [ ] ⚪ Radius constraint
- [ ] ⚪ Diameter constraint
- [ ] ⚪ Symmetry constraint
- [ ] ⚪ Constraint solver
- [ ] ⚪ Under-constrained geometry detection
- [ ] ⚪ Over-constrained geometry detection
- [ ] ⚪ Parametric holes
- [ ] ⚪ Counterbore holes
- [ ] ⚪ Countersink holes
- [ ] ⚪ Threads
- [ ] ⚪ Fillets
- [ ] ⚪ Chamfers
- [x] Shell
- [ ] ⚪ Draft angles
- [ ] ⚪ Rib creation
- [ ] ⚪ Feature patterns
- [ ] ⚪ Feature suppression
- [ ] ⚪ Editable feature tree
- [ ] ⚪ Solid body operations
- [ ] ⚪ Surface stitching
- [ ] ⚪ Solid validation

---

# 42. 3D Printing Preparation 🟡

**Not needed:** Nikki decided on 2026-12-25 that Nexus leaves out 3D printing.

- [ ] ⚪ Watertight validation
- [ ] ⚪ Manifold validation
- [ ] ⚪ Minimum wall thickness analysis
- [ ] ⚪ Overhang analysis
- [ ] ⚪ Unsupported geometry detection
- [ ] ⚪ Self-intersection detection
- [ ] ⚪ Inverted normal detection
- [ ] ⚪ Automatic mesh repair
- [ ] ⚪ Hollowing
- [ ] ⚪ Drain hole creation
- [ ] ⚪ Model splitting
- [ ] ⚪ Alignment pin creation
- [ ] ⚪ Build plate visualization
- [ ] ⚪ Printer volume settings
- [ ] ⚪ Automatic orientation
- [ ] ⚪ Lay flat on selected face
- [ ] ⚪ Arrange objects on build plate
- [ ] ⚪ Model scale verification
- [ ] ⚪ Material volume estimation
- [x] STL export
- [ ] ⚪ 3MF export
- [ ] ⚪ Millimeter-accurate export

---

# 43. Performance, Stability and Geometry Integrity 🔴

These are underlying requirements that determine whether the modeling tools actually work reliably.

- [ ] 🟡 Editable mesh topology with vertex-edge-face connectivity (partly: real polygons; edges are worked out from them and cannot hold their own settings)
- [x] Reliable quad support
- [x] Reliable N-gon support
- [x] Correct triangulation for viewport rendering
- [x] Preserve editable polygons separately from rendering triangles
- [ ] 🟡 Stable component identification where possible (partly: numbers can change after an edit)
- [x] Correct adjacency information
- [x] Correct boundary detection
- [x] Correct connected-component detection
- [x] Efficient vertex picking
- [x] Efficient edge picking
- [x] Efficient face picking
- [ ] 🟡 Spatial acceleration structures (partly: only for weight painting)
- [ ] 🟡 Accurate raycasting (partly: can pick the wrong one where polygons overlap)
- [x] Correct selection with transformed objects
- [ ] 🟡 Correct selection with negative scales (partly: not tested)
- [x] Correct selection with parented objects
- [x] Correct local-to-world transformations
- [x] Correct world-to-local transformations
- [ ] 🟡 Numerical tolerance management (partly: fixed values)
- [ ] 🟡 Large-coordinate handling (partly: not tested)
- [ ] 🟡 Small-geometry precision (partly: not tested)
- [x] Degenerate geometry handling
- [x] Geometry validation after editing
- [x] Prevent invalid mesh states
- [ ] 🟡 Preserve mesh attributes during topology changes (partly: Boolean works smoothing groups out again instead of keeping them)
- [x] Recalculate normals when necessary
- [x] Update bounding boxes after editing
- [x] Update GPU buffers after editing
- [ ] 🟡 Incremental mesh updates (partly: for some edits)
- [ ] 🟡 Efficient large-mesh editing (partly: faster since 0.1.57, not measured on very large models)
- [ ] 🟡 Efficient large-scene navigation (partly: not tested)
- [x] Background processing for expensive operations
- [x] Cancel long-running calculations
- [ ] 🟡 Memory cleanup (partly: not measured)
- [x] GPU resource disposal
- [x] Graceful recovery from failed operations
- [x] No silent geometry loss
- [x] No silent file corruption

---

# 44. The Most Commonly Overlooked Modeling Features

**I would have Claude specifically audit these first.** They are easy to miss when development focuses on visible toolbar features.

| # | Feature | Priority | Nexus today |
|---:|---|:---:|
| 1 | True vertex, edge and face topology editing | 🔴 | ✅ Done |
| 2 | Edge loop selection | 🔴 | ✅ Done |
| 3 | Edge ring selection | 🔴 | ✅ Done |
| 4 | Loop cut and slide | 🔴 | ✅ Done: Ring, then Connect |
| 5 | Multiple loop cuts | 🔴 | ✅ Done: Ring, then Connect |
| 6 | Edge slide | 🔴 | ✅ Done: Constraints, Edge |
| 7 | Vertex slide | 🔴 | ✅ Done: Constraints, Edge |
| 8 | Individual face extrusion | 🔴 | ✅ Done |
| 9 | Extrusion along face normals | 🔴 | ✅ Done |
| 10 | Region extrusion without internal faces | 🔴 | ✅ Done |
| 11 | Individual face inset | 🔴 | ✅ Done |
| 12 | Adjustable bevel segments and profile | 🔴 | ✅ Done: Segments and Depth |
| 13 | Bridge edge loops | 🔴 | ✅ Done |
| 14 | Grid fill | 🟠 | ❌ Missing |
| 15 | Dissolve without deleting surrounding faces | 🔴 | ✅ Done: Remove |
| 16 | Merge by distance | 🔴 | ✅ Done |
| 17 | Target weld | 🔴 | ✅ Done |
| 18 | Knife and multi-cut | 🔴 | ✅ Done: Cut |
| 19 | Bisect and cap | 🟠 | ✅ Done |
| 20 | Separate by loose parts | 🔴 | ✅ Done |
| 21 | Select linked geometry | 🔴 | ✅ Done |
| 22 | Grow and shrink selection | 🔴 | ✅ Done |
| 23 | Shortest path selection | 🟠 | ❌ Missing |
| 24 | Proportional editing | 🟠 | ✅ Done |
| 25 | Individual origins transformation | 🔴 | 🟡 Partly: no choice; not tested |
| 26 | Custom pivot placement | 🔴 | ✅ Done |
| 27 | Editable object origin | 🔴 | ❌ Missing |
| 28 | Normal-based transform orientation | 🔴 | ❌ Missing |
| 29 | Custom transform orientations | 🟠 | ❌ Missing |
| 30 | Exact numerical dimensions | 🔴 | 🟡 Partly: starter shapes only |
| 31 | Vertex, edge and face snapping | 🔴 | ✅ Done |
| 32 | Apply transformations | 🔴 | ❌ Missing |
| 33 | Negative scale normal correction | 🔴 | ✅ Done |
| 34 | Live mirror with center clipping | 🔴 | 🟡 Partly: a modifier that joins the middle, no clipping |
| 35 | Non-destructive modifier stack | 🟠 | ✅ A list to click through with collapse, and Edit Poly on top of other modifiers |
| 36 | Non-destructive Boolean operations | 🟠 | ❌ Missing |
| 37 | Edge creasing | 🟠 | ❌ Missing |
| 38 | Weighted normals | 🟠 | ❌ Missing |
| 39 | Smooth shading by angle | 🔴 | ✅ Done |
| 40 | Non-manifold selection | 🔴 | ❌ Missing |
| 41 | Internal face detection | 🟠 | ❌ Missing |
| 42 | Duplicate geometry cleanup | 🔴 | ✅ Done |
| 43 | UV preservation during mesh editing | 🔴 | ✅ Done |
| 44 | Material preservation during mesh editing | 🔴 | ✅ Done |
| 45 | Per-face material assignment | 🔴 | ✅ Done |
| 46 | Editable last operation | 🟠 | ❌ Missing |
| 47 | Repeat last operation | 🔴 | ✅ Done: Repeat Last |
| 48 | Cancel without residual geometry | 🔴 | ✅ Done |
| 49 | Complete topology-aware undo and redo | 🔴 | ✅ Done |
| 50 | Save and reload editable geometry correctly | 🔴 | ✅ Done |

---

# 45. Definition of a Completed Modeling Tool

This is the standard I recommend using when comparing Claude's findings with what Nexus Studio already contains.

Every applicable tool should pass the following checks.

**Nexus today:** this standard applies to each tool separately, so the boxes stay empty here. No tool has passed the last two rows (tested by hand, tested in a real project).

| Requirement | Pass |
|---|:---:|
| Accessible through the intended interface | ☐ |
| Connected to a functioning implementation | ☐ |
| Works in the appropriate editing modes | ☐ |
| Works on single selections | ☐ |
| Works on multiple selections | ☐ |
| Works on transformed objects | ☐ |
| Works on rotated objects | ☐ |
| Works on nonuniformly scaled objects | ☐ |
| Works with parented objects | ☐ |
| Supports appropriate numerical input | ☐ |
| Provides appropriate interactive feedback | ☐ |
| Supports adjustable parameters | ☐ |
| Supports confirmation and cancellation | ☐ |
| Produces valid geometry for supported inputs | ☐ |
| Preserves relevant topology | ☐ |
| Preserves relevant UV data | ☐ |
| Preserves relevant materials | ☐ |
| Preserves relevant mesh attributes | ☐ |
| Updates viewport immediately | ☐ |
| Updates selection correctly | ☐ |
| Updates normals correctly | ☐ |
| Updates bounding boxes correctly | ☐ |
| Supports undo | ☐ |
| Supports redo | ☐ |
| Survives saving and reopening | ☐ |
| Handles invalid input gracefully | ☐ |
| Reports failures clearly | ☐ |
| Has automated regression tests | ☐ |
| Has been tested interactively | ☐ |
| Has been tested in a real modeling workflow | ☐ |

---

# 46. Real-World Modeling Acceptance Tests

Before declaring Nexus Studio's modeling functionality complete, I would require these projects to be built entirely within Nexus Studio.

**Nexus today:** none of these projects has been built in Nexus yet.

| Test project | Tools being validated |
|---|---|
| Simple wooden table | Primitives, transforms, duplication, alignment |
| Office chair | Extrusion, bevel, mirror, curves, hierarchy |
| Coffee mug with handle | Inset, bridge, subdivision, solidify |
| Wine glass | Curves, revolve, thickness, smooth shading |
| Hexagonal bolt and nut | Precision modeling, Boolean, screw, dimensions |
| Mechanical gear | Radial arrays, Boolean, bevel, precision |
| Computer keyboard | Arrays, duplication, bevel, text, materials |
| Smartphone enclosure | Rounded corners, shell, Boolean, measurement |
| House with doors and windows | Snapping, dimensions, openings, alignment |
| Staircase | Arrays, exact transformations, construction guides |
| Pipe with multiple bends | Curves, sweep, radius, thickness |
| Low-poly vehicle | Mesh editing, symmetry, topology, normals |
| Subdivision vehicle body | Edge flow, supporting loops, creases |
| Stylized character head | Symmetry, proportional editing, subdivision |
| Organic rock | Sculpting, remeshing, displacement |
| Game-ready textured crate | UV mapping, materials, normals, GLB export |
| 3D printable enclosure | Manifold checks, wall thickness, STL export |
| Logo converted into 3D geometry | SVG import, curves, extrusion, bevel |
| Damaged imported mesh | Cleanup, welding, normals, hole repair |
| Complex multi-object assembly | Hierarchy, parenting, instances, file persistence |

Each project should also survive saving, closing, reopening, further editing, undoing, redoing and exporting.

---

# 47. Recommended Audit Status System

Have Claude classify every tool using these statuses.

| Status | Meaning |
|---|---|
| 🟢 **Complete** | Implemented, functional and verified |
| 🟡 **Partial** | Functional with missing capabilities |
| 🟠 **Broken** | Implemented but produces incorrect results |
| 🔴 **Missing** | No implementation exists |
| 🟣 **Placeholder** | Interface exists without a working implementation |
| 🔵 **Unverified** | Implementation exists but has not been adequately tested |
| ⚫ **Blocked** | Depends on missing underlying functionality |
| ⚪ **Out of scope** | Intentionally excluded from the product |

---

# 48. Instructions to Give Claude

You can copy and paste the following directly into Claude alongside this checklist.

> Perform a comprehensive source-code and functional audit of Nexus Studio using the attached master 3D modeling checklist.
>
> Inspect the actual implementation of every applicable feature. Trace each tool from its user interface, command registration, keyboard shortcuts and event handlers through its geometry implementation, mesh data updates, viewport synchronization, undo/redo system and file persistence.
>
> Do not assume a feature is complete because a button, menu entry, function name, class, icon or placeholder exists.
>
> Classify every feature as Complete, Partial, Broken, Missing, Placeholder, Unverified, Blocked or Out of Scope.
>
> For each incomplete feature, document the relevant source files, existing implementation, missing functionality, dependencies, recommended fix, priority and acceptance tests.
>
> Identify architectural limitations that prevent professional mesh editing, particularly limitations involving mesh topology, vertex-edge-face connectivity, editable polygons, selection management, transformation mathematics, modifier evaluation, geometry integrity and undo/redo.
>
> Prioritize foundational architecture and P0 modeling operations before expanding into advanced features.
>
> Preserve existing working functionality. Avoid replacing established systems unnecessarily. Implement actual production-ready functionality with appropriate error handling, user controls, interactive feedback, cancellation, numerical input, undo/redo, persistence and regression tests.
>
> Maintain a persistent master audit document and update it as work progresses. Never mark a feature complete without evidence of functional verification.
>
> After implementation, perform real-world modeling acceptance tests and provide a remaining-gap report.

---

**My strongest recommendation for Nexus Studio is to verify the underlying mesh editing architecture first.**

If Nexus Studio primarily manipulates rendering triangles without a robust editable topology representation, features such as edge loops, insets, bevels, dissolves, extrusion, bridging and subdivision can become difficult to implement reliably.

A half-edge mesh, BMesh-style structure, or equivalent topology-aware architecture is worth evaluating early.

That architectural question could be more consequential than any individual missing toolbar tool. I would have Claude verify it before investing heavily in the remaining modeling features.
