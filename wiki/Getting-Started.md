# Getting Started

## Install Nexus

1. Double-click the file that ends in `-Setup.exe`.
2. Windows asks whether it may make changes. Choose **Yes**.
3. Follow the steps and click **Install**. You can choose another folder and whether you want an icon on the desktop.

Nexus goes to `C:\Program Files\Nexus Studio`. It gets a place in the Start menu, and a double-click on a `.nexus` project opens it. To remove it, open Windows **Settings > Apps > Installed apps**, find Nexus Studio and choose **Uninstall**. Your projects and settings stay.

### Your work folder

The first time it opens, Nexus makes the folder `Documents\Nexus Studio`, with a folder each for **Scenes**, **Import**, **Export**, **Pictures**, **Animations** and **Avatars**. Nexus looks there first when you open or save something. You can use any other folder too, and Nexus remembers it. **File > Open Work Folder** shows it.

## Use Nexus without installing

1. **Extract the whole zip** to a normal folder. Nexus cannot run from inside the zip window.
2. Keep everything in that folder together.
3. Double-click `NexusStudio.exe`.

That is enough to use Nexus. To remove it, delete the folder.

### Install it without an administrator

1. In the same folder, double-click **Install Nexus Studio**. Inside Nexus, **Help > Install Nexus Studio…** does the same.
2. Choose whether you also want an icon on the desktop, and click **Install**.

You do not need an administrator, and only you get it. To remove it, open Windows **Settings > Apps > Installed apps**, find Nexus Studio and choose **Uninstall**. Your projects and settings stay.

## Updates

When Nexus opens, it looks for a new version. If there is one, it shows what is new and asks:

- **Update** downloads it while you keep working. Then **Restart and Update** closes Nexus, updates it and opens it again. If something is not saved yet, Nexus asks you first.
- **Not Now** asks again the next time you open Nexus.
- **Skip This Version** stays quiet until there is a newer one.

If you installed Nexus with Setup, Windows asks for permission at each update. Choose **Yes**. If you use the zip and the new version does not open on your computer, Nexus goes back to the one you had.

To look yourself, choose **Help > Check for Updates…**. To change when Nexus asks, choose **Edit > Preferences… > Updates**.

Version 0.1.116 and older cannot find updates. Download a newer one yourself once; from then on Nexus does it.

If Windows shows a blue "Windows protected your PC" box, click **More info**, then **Run anyway**. It appears because test builds are not signed with a paid certificate.

## Make your first object

1. In the column on the right, open the **Create** tab. Rest the mouse on the icons at the top to read their names.
2. Click **Box**.
3. In the Perspective view, drag out the bottom of the box. Let go, move the mouse up for the height, and click.

After one shape, the mouse selects again. To draw several, turn on **Draw several in a row** first.

## Change it

1. Click the box to select it.
2. In the top row, click **Move**, **Rotate** or **Scale**, then drag the handles on the box.
3. To change its measurements, click **Size** in the row above the views and drag the orange squares. You can also type sizes in the **Modify** tab.

Made a mistake? Click **Undo** in the top row.

## Look around

- Drag with the right mouse button in the Perspective view to turn it.
- Turn the mouse wheel to zoom.
- Click **Focus** in the top row to fill the view with what you selected.

## Save your work

- **File > Save Project** saves your project as one `.nexus` file with its pictures inside. You can choose any folder, also one on another drive or another computer in your network.
- **File > Save Next Number** makes a new file and keeps the old one: House01, House02, House03.
- **File > Autosave and Saving…** has the choices:
  - **Autosave:** off, or every 5, 10 or 30 minutes. It keeps separate copies and never changes your project file.
  - **Also copy autosaves to:** a second place, such as a folder on another computer.
  - **Increment on Save:** every Save makes the next number by itself.

If somebody else changed the same project since you opened it, Nexus asks before it replaces their file.

Next: [Finding Your Way Around](Finding-Your-Way-Around.md)
