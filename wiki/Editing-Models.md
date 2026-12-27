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
| **Extrude Along Spline** | Pulls polygons out along a line you drew |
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

## Pull polygons out along a line

**Extrude Along Spline** makes handles, spouts, horns and branches in one go.

1. Draw a line in the form you want, with **Line** in the **Create** tab. It must be open and in one piece. It does not have to touch the model.
2. Select your model. In the **Modify** tab, click **Polygon**, then click the polygons that should grow.
3. Under **Edit Polygons**, click **Extrude Along Spline**. Then click the line in a view.
4. Drag the orange squares at the end: **Taper** makes the end smaller or larger, and **Twist** turns it.
5. Click **Done**.

The row above the views has the same settings as numbers, and **Segments** for a smoother curve. The **Modify** tab has a few more:

- **Taper Curve** makes the middle thicker or thinner.
- **Align to Face Normal** makes the line start straight out of the polygons. It turns itself on when your line does not lead away from them. **Rotation** then turns the whole curve around.
- **Start at Other End** follows the line from its other end.

The line stays in your scene and you can delete it afterward. Changing the line later does not change the model.

## Cut a model with a flat sheet

**Slice** cuts straight through a whole model, for example to halve a wall or to add a line of edges for a window.

1. Select your model. In the **Modify** tab, choose **Slice** in the **Modifier List**. You can also right-click the model and choose **Slice**.
2. Drag the orange **Slice** square to move the sheet. Drag a **Tilt** square to lean it over. **Axis** in the row above the views turns it to face another way.
3. In the **Modify** tab, choose the **Slice Type**:
   - **Refine Mesh** only adds edges where the sheet goes through.
   - **Split Mesh** cuts the model into two halves.
   - **Remove Top** and **Remove Bottom** take one side away.

**Cap** closes the model where it was cut. Your model stays whole underneath, so you can move the sheet again later. To make the cut permanent, choose **Collapse > Collapse All**.

## Keep edges sharp when a model is rounded

**Subdivision** rounds everything. **Crease** keeps the edges you choose sharp, such as the rim of a cup.

1. In the **Modify** tab, click **Edge** and select the edges in a view.
2. Under **Edit Edges**, drag the **Crease** slider. 0% is round and 100% is fully sharp. Creased edges turn blue.
3. Click **Object** to see the rounded model. If it is not round yet, add **Subdivision** from the **Modifier List**.

You can also right-click selected edges and choose **Crease** or **Remove Crease**. **Select Creased** finds them all again.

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
