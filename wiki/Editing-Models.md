# Editing Models

Every model is made of points, edges and polygons. Change those, and you change its form.

## Choose what to edit

Select an object, open the **Modify** tab, and click a level:

| Level | What you select |
|---|---|
| **Vertex** | Single points |
| **Edge** | The lines between points |
| **Border** | The rim of an opening |
| **Polygon** | Single faces |
| **Element** | A whole loose piece |
| **Object** | The object itself. Click this when you are finished |

Select a part, then use Move, Rotate or Scale from the top row. The row above the views shows the tools for that level.

A shape you just drew keeps its size settings. To edit it freely, right-click it and choose **Convert to Editable Poly**. To keep the size settings as well, choose **Add Edit Poly** instead.

## Tools for polygons

| Tool | What it does |
|---|---|
| **Extrude** | Pulls polygons out, or pushes them in |
| **Inset** | Makes a smaller polygon inside |
| **Bevel** | Pulls out, then makes the end smaller or larger |
| **Cut** | Cuts along a line you click |

## Tools for edges

| Tool | What it does |
|---|---|
| **Chamfer** | Cuts off or rounds an edge |
| **Connect** | Puts new edges between the selected ones |
| **Swift Loop** | Adds a loop of edges where you click |

## Tools for points

| Tool | What it does |
|---|---|
| **Target Weld** | Joins two points when you drag one onto the other |
| **Connect** | Puts an edge between two points of the same polygon |

## Useful at every level

- **Select** has **Grow**, **Shrink**, **Loop** and **Ring**, to select more with one click.
- **Soft Selection** lets nearby points follow along, for smooth bumps and curves.
- **Tidy Up** removes parts without leaving a hole, and makes parts flat, straight, round or even.
- **Exact** lets you type a position, turn or size. The X, Y and Z boxes at the bottom of the window do that too.
- **X-Ray**, under **Display** in the top row, lets you see and click the points and edges at the back.
- **Paint** shapes the model with a brush, like clay.
- **Smooth** rounds the look of curves, or keeps edges hard.

## Join and split objects

In the **Modify** tab, under **Edit Geometry**:

- **Attach:** turn it on, then click other objects to join them to this one.
- **Detach:** splits the selected polygons off.
- **Separate Pieces:** makes every loose piece its own object.

## Edit half, get both

For anything with two equal sides, click **Mirror** above the views and choose **Symmetry**. Edit one half and the other follows.
