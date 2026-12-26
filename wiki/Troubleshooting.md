# Troubleshooting

## Nexus does not start

- **Extract the whole zip first.** Opening Nexus from inside the zip window does not work.
- Keep all files from the zip together in one folder.
- **"LoadLibrary failed with error 126"** usually points to the graphics driver. Newer versions (0.1.112 and later) are made to notice when a start fails and to leave the graphics card alone the next time, so try opening Nexus again.

## Everything works, but slowly

Nexus may be drawing without your graphics card. To try the card again, choose **Help > Try the Graphics Card Again**, then close Nexus and open it. That choice only appears when Nexus has turned the card off.

## I can't find my object

1. Click its name in the **Scene Explorer**, then click **Focus** in the top row.
2. If **Isolate** is lit, click it to bring everything back.
3. If it is hidden, choose **Unhide All** in the **Display** tab.

## I can't select an object

It may be frozen. Choose **Unfreeze All** in the **Display** tab.

## I can only select points, not the object

Click **Object** in the **Modify** tab.

## The windows are in a mess

Choose **View > Reset Workspace**.

## I lost work

Choose **File > Restore Autosave…** and pick a copy. To change how often Nexus makes one, choose **File > Autosave and Saving…**.

## Nexus cannot save to another computer or drive

Check that it is switched on, and open the folder once in Windows, which may ask for a password. Then click **Try Again**, or **Save Somewhere Else**. Nexus keeps a copy on this computer in the meantime.

## Report a problem

Open **Issues** on the Nexus Studio GitHub page, click **New issue** and choose the form that fits. You need a free GitHub account. Include:

- your Nexus version, from **Help > About Nexus Studio…**
- what you did, step by step
- what you expected, and what happened instead

Take passwords, keys and personal details out of pictures before you attach them.
