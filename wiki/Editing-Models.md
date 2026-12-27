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

## Use fewer polygons

Fewer polygons usually mean a lower land impact. **Optimize** takes out the ones you will miss least:

1. Right-click your model and choose **Optimize**. It is also in the **Modifier List** in the **Modify** tab.
2. Drag the **Keep** slider to the left. The views show the result while you drag, and **Triangles** shows how many are left. You can also type the number you want.
3. **Keep Open Edges** leaves the points around open sides in place, so parts that meet still fit.

Colors, pictures and smoothing come along. Your model stays as it was underneath, so you can change your mind at any time. To edit the points of the result, choose **Collapse > Collapse All**.

Use **Optimize** before you attach a model to a skeleton, because its bone weights would not fit afterwards.

## Check and repair a model

Holes, doubled polygons and polygons facing the wrong way often cause trouble in-world. To find them:

1. Select your model. With nothing selected, Nexus checks everything.
2. In the **Utilities** tab, under **Check Model**, click **Check Model**. You can also right-click the model and choose **Check Model**.
3. Click a problem in the list to see it on the model, in orange. **Next** takes you to them one by one.
4. Click **Repair** to fix what is safe to fix. One Undo brings everything back.

**Repair** does not close holes, because some are there on purpose, such as the openings of a shirt. Click the holes in the list, then **Next** until you see the right one, and click **Close This Hole**. **Close Holes** closes all of them.

Nexus cannot repair a model that is attached to a skeleton, or that is cloth. Repair it before that step.

## Edit half, get both

For anything with two equal sides, click **Mirror** above the views and choose **Symmetry**. Edit one half and the other follows.
