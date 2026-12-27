# Making Objects

## Draw a shape

Open the **Create** tab, keep **Geometry** on, and choose a group from the list.

| Group | Shapes |
|---|---|
| Standard Primitives | Box, Sphere, GeoSphere, Cylinder, Cone, Plane, Torus, Tube, Pyramid |
| Extended Primitives | Capsule, Prism, Wedge, Rounded Box |

**Domes and other balls:** GeoSphere is a ball without poles. In the **Modify** tab choose its **Type** (three kinds of triangles, honeycomb or squares), its **Segments**, and tick **Hemisphere (dome)** for the upper half. A normal Sphere has **Hemisphere (%)** there: 50 leaves half of it. **Size** above the views shows a square for that as well.

Click a shape, then drag in a view. To make it an exact size instead, open **Keyboard Entry**, type the size, and click the button there.

Click **Size** above the views to change it later. **Size** also works on walls, doors, windows, stairs, railings and roofs.

## Copy

- **One copy or a few:** click **Copy** above the views, then drag a handle. Holding Shift while you drag does the same.
- **Many at once:** click **Array** and choose **Row**, **Grid**, **Circle** or **Along a Line**.
- **A flipped copy:** click **Mirror**.
- **Into another project:** right-click the object and choose **Copy**. Open the other project, then choose **Edit > Paste**. Its materials and pictures go along, but not its skeleton.

## Place things exactly

Tick **Snap** above the views, then open **Snaps** beside it to choose what to stick to: the grid, corners, edges, faces and more. **Angle Snap** turns in even steps, and **Percent Snap** scales in even steps.

**The boxes at the bottom of the window** show the X, Y and Z of what is selected. With Move they show its place, with Rotate its turn and with Scale its size. Type a number and press Enter. The button beside them says **Absolute**: the number is the new place. Click it for **Offset**: the number is added.

**Drop to Ground** puts an object with its lowest point on the ground. Right-click the object to find it, or open the **Edit** menu.

**Measure Distance** (the ruler in the top row) shows how far apart two spots are.

## Keep things together

Select several objects, open the **Hierarchy** tab and click **Group**. One click then selects them all. **Open Group** lets you change one object inside, and **Ungroup** takes the group apart.

## Bend the whole object

Click **Deform** above the views and choose **Bend**, **Twist**, **Taper**, **Stretch**, **Noise** or an FFD cage. Then drag the orange squares. You can change or remove it later in the **Modify** tab.

## Join or cut objects with each other

**Boolean** joins two solid objects, cuts one out of the other, or keeps only where they overlap.

1. Select both objects. The one you select last is the one that stays.
2. In the **Create** tab, choose **Compound Objects** from the list.
3. Choose **Union**, **Difference** or **Intersection**, then click **Boolean**.

Both objects must be closed, without holes in their surface.

## Lights

In the **Create** tab, click **Lights**, then place an **Omni** (a bulb), a **Spot** (a flashlight) or a **Direct** light (sunlight).

Lights stay in Nexus. To keep their glow on a model in-world, use **Paint Light**: see [Materials and UVs](Materials-and-UVs.md).
