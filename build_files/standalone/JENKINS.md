# Building Nexus Studio on Jenkins

The `Jenkinsfile` at the top of the repository makes the Windows build: a zip that runs without installing, and a
Setup. Jenkins keeps them and their SHA-256 checksums with the build. It publishes a release only when asked to.

## One-time setup by a Jenkins administrator

1. Create a folder named `Nexus-Studio`.
2. Make a new SSH key pair for this job only. Keep the private half in a credential in that folder. Send
   the public half to the owner of the GitHub repository `badwolf5213/Nexus-Studio`, who adds it
   under **Settings > Deploy keys** with write access left off. Jenkins must also trust GitHub's SSH host key.
3. Create a Pipeline job named `Build-Portable`:
   - Definition: **Pipeline script from SCM**, Git
   - Repository: `git@github.com:badwolf5213/Nexus-Studio.git`, with the credential from step 2
   - Branch: `*/Nexus-Development`
   - Script path: `Jenkinsfile`
   - Lightweight checkout: on
   - No triggers. Builds start only when someone presses Build.
4. Give the user `nikki` **Job/Read**, **Job/Build** and **Job/Cancel** on this folder, so they can start builds and download them.

## What the build machine needs

- The label `rain-windows`. To use another Windows x64 machine, change the label in the `Jenkinsfile`.
- Git, and 64-bit Python 3.11 with the `py` launcher. Python 3.12 is used when 3.11 is missing.
- Internet access to GitHub and PyPI. The build itself installs nothing system-wide.

**Inno Setup does not have to be installed.** Like the build of Adaptive Resource Monitor, each build downloads the
official Inno Setup 7.1.1, checks its SHA-256, and unpacks a portable copy into its own temporary folder, which is
deleted at the end. It needs no administrator. If that fails, a release stops before building anything; a test build
goes on, but its log says `NO SETUP WAS MADE` and there is only a zip.

## Making a build

1. Check `__version__` in `nexus_studio/__init__.py`. Versions are `release.feature.bugfix.commit`: raise the
   second number for a feature, the third for a bug fix or minor update. The build adds the Git commit ID,
   for example `0.1.59.5fbf3808`, and the splash screen and zip name show all four parts.
2. Press **Build with Parameters**. `SOFTWARE_GRAPHICS` makes a build whose 3D views skip the graphics card.
3. Download the Setup or the zip from the finished build.

The build downloads only the files Nexus needs, about 8 MB, not the whole repository of about 1 GB. If that
does not work, the log says `The small download did not work` and the build uses the normal, slower checkout.

The build starts the finished app once with no visible window and checks its log. Nobody sees the app in
that check, so it says nothing about how the app looks.

## Publishing a release

### One-time setup

1. The owner of the repository makes a key on GitHub: **Settings > Developer settings > Personal access tokens >
   Fine-grained tokens > Generate new token**.
   - Repository access: **Only select repositories**, then `Nexus-Studio`
   - Permissions: **Contents**, **Read and write**. Nothing else.
   - Choose an expiry date and note it. After that date a new key is needed.
2. The Jenkins administrator saves it in the `Nexus-Studio` folder as a credential of the kind **Secret text**,
   with the ID `nexus-studio-github-release`. Send the key privately, never by issue, commit or chat log.
3. Set up the signing key, see **Updates inside Nexus** below.
4. Run one normal build. Jenkins shows the new boxes from the second build on.

### Each release

1. Raise the version number and push. A version can be published once.
2. Press **Build with Parameters** and tick `PUBLISH_RELEASE`. Write what is new in `WHATS_NEW` if you like.
3. `SOFTWARE_GRAPHICS` decides, as always, whether the 3D views skip the graphics card. Such a zip ends in `-Safe-Graphics`.

Jenkins first checks both keys and the version, then builds and starts the app once. The files go to a hidden
draft, and the release appears only after GitHub confirms their checksums. If publishing fails, the zip
stays in Jenkins and nothing is visible on GitHub. Versions before 1.0.0 are marked **Pre-release**.

The repository is public, so everybody can see and download releases.

## Updates inside Nexus

Nexus reads a signed list of versions, `catalog.json`, and downloads the zip named in it. This works like the
updater of the NLG Viewer. The list names the newest version only. It is the one file of a GitHub release with the
tag `updates`, which Jenkins makes at the first release and refreshes at every later one. Leave that release and
its tag in place: every Nexus looks there. Nexus sends no key or name when it looks.

`nexus_studio/data/update-sources.json` is built into every Nexus:

- `catalogs`: the web addresses of `catalog.json`, in the order to try.
- `public_keys`: the public half of the signing key. While this is empty, updates are **off** and Jenkins refuses
  to publish a release.

A Nexus that Setup put in Program Files downloads the new Setup instead of the zip, and Windows asks for permission.
A release without a Setup is not offered to it, so check that every release has one. Both halves of this are in
`nexus_studio/setup_update.py` and `nexus-setup.iss`.

### One-time setup of the signing key

1. `release_catalog.py --new-key FILE` makes the key and prints the public half, which goes into
   `update-sources.json`. FILE holds the private half, one line of 64 characters, and must be outside the project.
2. Save that line in the `Nexus-Studio` folder in Jenkins as **Secret text** with the ID `nexus-studio-signing-key`.
3. Keep one safe backup. The private half never goes into the repository, an issue or a chat. Without it, no copy
   of Nexus that is already out can be updated any more.

`release_catalog.py --check` runs before the build and `--folder portable-output` after it. The list is sent last. If
only that step fails, the release is out but Nexus does not offer it; raise the version number and publish again.

## Building on a Windows PC instead

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File build_files\standalone\make-portable.ps1 -OutputRoot C:\NexusBuild -SoftwareGraphics
```
