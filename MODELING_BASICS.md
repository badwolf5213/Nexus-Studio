# 3D modeling basics

Nexus Studio should cover the basics a 3ds Max user expects when building homes, cars, furniture, clothing and avatars for virtual worlds. This list came from reading the standalone app's code on 2026-12-23, not from older status notes. New tools follow the 3ds Max way of working unless there is a clear reason not to. The Nexus tabs with their open-and-close groups stay as they are, every tool should make sense to a complete beginner, and OpenSim compatibility comes first.

**Gizmos first.** Every editing tool needs a handle to drag or a button in the row above the views. No buttons inside the views, apart from the view cube. A keyboard shortcut is an extra, never the only way.

A checked box means the tool exists in the code and has automatic tests. It does not mean someone has tried it in the running app.

## Stage 1: Hands-on editing

- [x] Move, Rotate and Scale handles on vertices, edges, borders, polygons and elements
- [x] 3ds Max style gizmos: arrows, two-axis squares, scale boxes, rings, yellow highlight, live values
- [x] Tool buttons above the views: Select, Move, Rotate, Scale, Copy, Size, Soft Selection, Smooth, Snap
- [x] Soft Selection gizmo: drag the Falloff ring, or the Falloff, Pinch and Bubble controls
- [x] Soft Selection: Falloff, Pinch, Bubble, Edge Distance, Affect Backfacing, color display
- [x] Keys Q W E R, 1 to 6, T B F L P, Z, G, S, F3, F4, Alt+W
- [x] Alt + middle-drag to rotate the view, Ctrl to add, Alt to remove
- [x] View cube in every view
- [x] Copy button or Shift + drag to copy whole objects, with a number of copies
- [x] Copy button or Shift + drag to copy selected polygons, as a new object or a loose piece
- [x] Draw primitives by dragging in a view
- [x] Change a primitive's size and segments after making it: Size button with handles, or the Modify tab
- [x] Segments for boxes and planes; sides and rings for round shapes
- [x] Right-click menu with the tools for the current edit level
- [x] Exact Values button above the views for the selected points, edges or polygons: position, move, turn, size and scale

## Stage 2: Accuracy and organizing

- [x] Snap switch above the views: grid, points, middles, edges, faces, face centers and pivots, while moving, copying, drawing and resizing; drag an object by one of its corners
- [x] Angle and percent snap
- [x] Pivot tools in the Hierarchy tab: Affect Pivot Only with the Move and Rotate handles, Center, Align to Object or World, Reset; the pivot can snap to corners and edges
- [x] World, Local, View and Parent axes: the Axes list beside Scale; each tool remembers its own choice
- [x] Attach and Detach in the Modify tab: Attach, Attach Selected, Detach (new object, copy or loose piece), Separate Pieces
- [x] Group, Ungroup, open and close groups, add to and remove from a group: Hierarchy tab, Group menu and right-click
- [x] Mirror as a tool: the Mirror button above the views flips objects or makes a flipped copy, with a square to drag for the distance
- [x] Array: the Array button above the views makes a row, grid or circle of copies, or copies along a line you drew, with squares to drag
- [x] Align and distribute whole objects
- [x] Freeze, and layers: Freeze in the Display menu and right-click menu; the Layers list under the Scene Explorer shows, hides and freezes whole layers
- [x] Measure Distance: the ruler icon in the top row; click two spots, drag the ends

## Stage 3: Polygon tools

- [x] Smoothing groups: Smooth button above the views, Auto Smooth with an Angle slider, Make Smooth, Make Sharp, all 32 groups, Select By Group
- [x] Smoothing kept through edits, `.nexus` files, import (BLEND, DAE, glTF, OBJ, 3DS, Maya ASCII), export (DAE, OBJ) and Live Mesh
- [x] Extrude, inset, bevel edges, bridge, cap, weld, loop cut, edge loop
- [x] Extrude, inset, bevel and chamfer by dragging, with a live preview: buttons above the views at the Polygon and Edge levels, orange handles in the view
- [x] Cut freely across several polygons: click spots along the way, on corners, edges or inside; a closed line cuts out a window
- [x] Grow, Shrink, Loop, Ring, Connect with a square to slide the new edges, Target Weld by dragging, Collapse, Relax, Make Planar: buttons above the views and in the Modify tab
- [x] Remove: take points or edges away without leaving a hole, in Tidy Up above the views
- [x] Constraints: moved points stay on their edges, on the surface or on their normal
- [x] Preserve UVs: pictures stay in place while points, edges and polygons move
- [x] Loop and Ring for polygons, and Target Weld for edges at open borders
- [x] Chamfer Depth: flat, round, sharp or hollow. Segments and Depth also change the chamfer you just made
- [x] Repeat Last: the last polygon change again, on what is selected now
- [x] Swift Loop: a new loop follows the mouse, and a click adds it. Loop Tools: Straight, Circle and Space for rows of edges
- [x] Turn and Split for edges, and Create to make a polygon by clicking its corners
- [x] Paint: a round brush that pulls, pushes and smooths a surface, or puts it back

## Stage 4: Shapes and modifiers

- [x] Draw splines in the views: Line (straight and curved), Rectangle, Circle, Arc; edit their points and curve handles by dragging
- [x] Ellipse, Polygon, Star, Helix and Text splines; Fillet rounds off selected corners with a square to drag
- [x] Break and Trim for splines: cut a line at its points, or click a piece that sticks out past another line
- [x] Weld for splines: drag one end onto another, or join all ends that touch
- [x] Extrude a spline: button above the views and an arrow to drag; the line stays editable, and Convert to Editable Poly makes it an ordinary model
- [x] Attach splines to each other; a closed outline inside another one makes a hole
- [x] Lathe a spline: button above the views, with squares to drag for the axis and the degrees
- [x] Sweep: run a ready-made shape or your own drawn shape along a spline, with squares to drag for the size and angle
- [x] Loft along a path: a surface through several drawn shapes, with squares to drag for the place, size and angle of each
- [x] Modifier list to click through: check boxes, dragging into another order, renaming, copying, and Collapse To or Collapse All
- [x] Mirror, Bevel, Shell and Subdivision modifiers
- [x] Bend, Twist, Taper and Stretch: the Deform button above the views, with squares to drag for every main setting
- [x] Symmetry: edit one half of a model and the other half follows; drag a square to move the mirror
- [x] Noise: random bumps for ground and rocks, with squares to drag for the strength and the width of the bumps
- [x] FFD 2x2x2, 3x3x3 and 4x4x4: a cage around the model with control points to drag
- [x] Edit Poly: edit points and polygons on top of other modifiers; the edits follow when something below changes
- [x] Tube, Pyramid, Prism, Wedge, Rounded Box and GeoSphere primitives, and domes

## Stage 5: Finishing for virtual worlds

- [x] UV projections, UV editor, island packing, material per face
- [x] Unwrap with seams, Relax, Stitch
- [x] Unwrap methods: Front, Back and Sides, Walk to closest or farthest face, Box, Box No Top, halves, Diamond, Flatten
- [x] Put Picture on Selected Polygons: several pictures on one object
- [x] UVW Map: Planar, Box, Cylindrical, Spherical and Face, with a frame to drag, Fit, Center, Tile and Flip
- [x] UV Editor like Edit UVWs: Freeform, Align, Straighten, Break, Weld, Pack, Rescale Elements and a Checker on the model
- [x] AO Map: one click makes a picture of the soft shadows in corners and folds
- [x] Lights: Omni, Spot and Direct with handles in the views, and Paint Light to keep their glow on a model
- [x] Reference pictures in the views, for cars and avatars: drag them into place, or click two spots and type the real distance
- [x] LOD models, physics shapes and a land impact estimate: one click in the Nexus tab
- [x] Walls, doors and windows: draw a room, then click doors and windows onto it. The wall opens by itself
- [x] Stairs and railings: straight, L-shaped, U-shaped and spiral stairs, and railings along a line or a staircase
- [x] Roofs: gable, hip, shed and flat. Click a room and the roof fits it and follows it
- [x] FBX import and export, for 3ds Max, Maya, Blender and Unity: models, groups, pictures, skeletons, weights and bone animation
