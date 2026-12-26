# Building Nexus Studio on Jenkins

The `Jenkinsfile` at the top of the repository makes the portable Windows test build. Jenkins keeps the
zip and its SHA-256 checksum with the build. It publishes a release only when asked to, and never makes an installer.

## One-time setup by a Jenkins administrator

1. Create a folder named `Nexus-Studio`.
2. Make a new SSH key pair for this job only. Keep the private half in a credential in that folder. Send
   the public half to the owner of the private GitHub repository `badwolf5213/Nexus-Studio`, who adds it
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
- Internet access to GitHub and PyPI. Nothing is installed system-wide.

## Making a build

1. Check `__version__` in `nexus_studio/__init__.py`. Versions are `release.feature.bugfix.commit`: raise the
   second number for a feature, the third for a bug fix or minor update. The build adds the Git commit ID,
   for example `0.1.59.5fbf3808`, and the splash screen and zip name show all four parts.
2. Press **Build with Parameters**. `SOFTWARE_GRAPHICS` makes a build whose 3D views skip the graphics card.
3. Download the zip from the finished build.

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
3. Run one normal build. Jenkins shows the new boxes from the second build on.

### Each release

1. Raise the version number and push. A version can be published once.
2. Press **Build with Parameters** and tick `PUBLISH_RELEASE`. Write what is new in `WHATS_NEW` if you like.
3. `SOFTWARE_GRAPHICS` decides, as always, whether the 3D views skip the graphics card. Such a zip ends in `-Safe-Graphics`.

Jenkins first checks the key and the version, then builds and starts the app once. The files go to a hidden
draft, and the release appears only after GitHub confirms their checksums. If publishing fails, the zip
stays in Jenkins and nothing is visible on GitHub. Versions before 1.0.0 are marked **Pre-release**.

While the repository is private, only its collaborators can see and download releases.

## Updates inside Nexus

Nexus reads a signed list of versions, `catalog.json`, and downloads the zip named in it. This works like the
updater of the NLG Viewer. It is **off** until both parts of `nexus_studio/data/update-sources.json` are filled in:

- `catalogs`: the web addresses of `catalog.json`, in the order to try. Nexus sends no key or name, so everybody
  must be able to open them. Releases in a private repository do not work for this.
- `public_keys`: the public half of the signing key.

`release_catalog.py --new-key FILE` makes the key once and prints the public half. The private half belongs in a
Jenkins credential and in one safe backup, never in the repository, an issue or a chat. Without it, no copy of
Nexus that is already out can be updated any more.

`release_catalog.py --folder portable-output --site SITE` adds a release build to a copy of the public folder. It
needs the `cryptography` package and the private key in `NEXUS_SIGNING_KEY`. Upload the zip before `catalog.json`.
The Jenkins job does not do this yet, because the public place has not been chosen.

## Building on a Windows PC instead

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File build_files\standalone\make-portable.ps1 -OutputRoot C:\NexusBuild -SoftwareGraphics
```
