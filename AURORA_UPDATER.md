# Aurora Nexus Update Manager and Updater

## Current source status

The integrated Update Manager performs bounded release discovery without blocking Blender's UI thread, compares semantic release versions, shows release notes and publication time, and reports public development commits as source-only information. Stable and Preview release discovery is available in the Viewport sidebar; the stable check is also available from Help. Release metadata is constrained to the Aurora Nexus GitHub repository and HTTPS release asset links.

The independent `build_files/aurora/updater` .NET 8 Windows x64 source defines a signed-package format and application process for verified updates. It validates a detached RSA-SHA256 signature against a trusted key compiled into the updater, bounds package and expansion sizes, rejects path traversal and protected user-data paths, verifies every listed file hash, stages under local application data, backs up replaced files, performs transactional replacement, rolls back failures, and restarts the application. It does not execute update scripts or delete obsolete files.

## Production blocker

The production trusted public key is intentionally empty and therefore package application fails closed. Aurora Nexus does not yet have a production signing identity, a protected private key workflow, signed release manifests, signed Windows packages, package release automation, or a published package schema. Do not add a private key to source control. Until those release inputs exist, the application's **Update** control is disabled and no download/install path is claimed. Ordinary commits and repository source archives are never installable updates.

The updater source is not compiled. Its operation is not yet integrated with a verified installer layout or in-application download manager. Startup health confirmation, automatic restoration after a post-launch crash, manual Restore Previous Version UI, progress/cancel/resume, authorized private release asset transport, incremental manifests, preference migrations and update history remain incomplete. Configuration, credentials and projects must remain outside replaceable application files; this separation has not been verified against a final installer layout.

## Release engineering inputs

Before enabling production installation, release engineering must provision a protected signing key, embed only its public key in a versioned updater, define and sign a manifest schema, publish full Windows x64 packages with checksums and compatibility metadata, integrate authenticated/private release retrieval, connect the app's save/close and restart coordination, then verify backup/rollback and startup health in an isolated Windows environment. Test signing trust must be isolated from production builds.

No update signing keys or credentials are stored in this repository.
