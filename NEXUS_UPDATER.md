# Nexus Studio Update Manager and Updater

> These notes describe the updater of the older, Blender-based Nexus. The standalone Nexus has its own: see
> [Updates inside Nexus](build_files/standalone/JENKINS.md#updates-inside-nexus).

## Current source status

The integrated Update Manager performs bounded release discovery without blocking Blender's UI thread, compares semantic release versions, shows release notes and publication time, and reports public development commits as source-only information. Stable and Preview release discovery is available in the Viewport sidebar; the stable check is also available from Help. Release metadata is constrained to the Nexus Studio GitHub repository and HTTPS release asset links. The source can download explicitly named `.nexus-update.zip` release assets with progress, pause/resume, a 4 GiB limit, and GitHub SHA-256 digest validation when the API provides one. Partial files stay in the established Aurora Systems/Nexus Studio per-user configuration directory so the rename preserves existing data paths. Installation remains disabled.

The independent `build_files/nexus_studio/updater` Windows x64 source targets .NET 10 and pins SDK 10.0.405 in `global.json`. The source now includes a package generator for full and base-version-specific incremental ZIP packages. Its signed manifest carries file hashes, an optional exact base version and an explicit deletion list. The updater checks the detached RSA-SHA256 signature against a public key compiled into the updater, bounds package and expansion sizes, rejects traversal and protected user-data paths, verifies file hashes, backs up replaced or deleted files and rolls back install-time failures. This is source implementation only; neither project has been compiled or exercised. Startup health rollback is not implemented.

## Production blocker

The production trusted public key is intentionally empty and therefore package application fails closed. Nexus Studio does not yet have a production signing identity, a protected private key workflow, signed release manifests, signed Windows packages, package release automation, or a published package schema. Do not add a private key to source control. Until those release inputs exist, the application's **Update** control is disabled and no download/install path is claimed. Ordinary commits and repository source archives are never installable updates.

The updater is not integrated with the application executable or a verified installer layout. App-to-updater handoff, safe application save/close coordination, post-launch health confirmation and rollback, manual restore UI, preference migration and update history remain incomplete. Package deletion support is limited to files absent from the chosen base staging tree; package policy and final installer layout still require release engineering review. Configuration, credentials and projects must stay outside replaceable application files; that separation has not been verified against a final installer layout.

## Release engineering inputs

### Signing setup procedure

1. Aurora Systems should create a dedicated production RSA key of at least 3072 bits using a managed signing service or an offline, encrypted release machine. Prefer a non-exportable managed/HSM key. Restrict signing to named release administrators and retain audit records.
2. Keep private signing operations and any exportable private key outside Git, build workspaces, the application, installer, CI variables and ordinary developer laptops. If export is unavoidable, keep it encrypted on offline media under the organization's key-custody policy, with a separately controlled recovery copy.
3. Export only the public key as PEM. Verify its fingerprint over a separate trusted channel, then embed that public key in the versioned updater source. The current verifier uses RSA-SHA256 with PKCS#1 v1.5 padding; package tooling must produce the same signature format.
4. Use a separate development key and trust configuration for package-verification exercises. Keep the test private key under the developer's local profile, excluded from Git and artifacts. Production updater builds must never trust the test key, and test-signed packages must never be installable by a production updater.
5. Define the signed manifest schema, package compatibility/version policy and base-version rules. Generate full packages first, then incremental packages against an explicit base version. Finalize file hashes and metadata before signing the exact manifest bytes. Publish the package, manifest, detached signature and release notes together through the official HTTPS release channel.
6. Before production enablement, verify rejection/rollback for modified files, truncated packages, wrong keys, downgrades, traversal paths, protected-data paths, interrupted transfers and failed startup in an isolated Windows environment. Document key rotation and revocation before the first production release.

Production install remains disabled until Aurora Systems provisions the production trust root, package creation and app download/application integration are implemented, and the complete failure-recovery lifecycle is verified. Configuration, credentials and projects must stay outside replaceable application files.

No update signing keys or credentials are stored in this repository.
