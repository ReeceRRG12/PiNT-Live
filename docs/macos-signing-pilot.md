# PiNT Live protected macOS builds

This manual workflow prepares two stable DMGs from the same reviewed main
commit. It cannot publish. It follows PiNT Desktop at
561ac3742f5e364a663b11c12cd4fc9a1a000cd6. Live uses the existing macOS 12
build checks, pinned native Python and frozen GUI smoke test. Hardened runtime
uses no exception entitlements. Keep library validation enabled.

## Before any run

With Reece's approval, create and verify the GitHub environment
`macos-signing-live` **before** dispatch. Restrict deployments to the branch
`main` only, no tags. Require review by Reece, disable administrator bypass
and allow the owner to approve their own manual deployment if acting alone.
Review the exact SHA, workflow and helper at the deployment gate. Stop if
protections are missing. Configure only these environment secrets using
GitHub's secure settings, never chat, logs or source files.

- `MACOS_CERTIFICATE_P12_BASE64` and `MACOS_CERTIFICATE_PASSWORD`
- `APPLE_TEAM_ID`, `APPLE_ID` and `APPLE_APP_SPECIFIC_PASSWORD`
- `PILOT_ARCHIVE_PASSWORD` (unique random passphrase of at least 24 characters)

After separate dispatch approval, ReeceRRG12 selects Protected PiNT Live
macOS signing on main and supplies the full reviewed main SHA as
`release_sha`. Start a fresh run for retries. The unsigned candidate ZIPs
and artifact metadata are public. Only the signed payloads are encrypted.
Artifacts expire after one day. The ZIP submitted to Apple transports the
app only. Live distributes no ZIP.

## Release boundary

Open each encrypted image privately. Compare receipt commit and both
notary IDs, verify the SHA-256 sidecar, Gatekeeper and stapling on the DMG
and mounted app, then open the app on the matching Mac. Retain receipts
privately. Only the two DMGs and matching .sha256.txt files belong alongside
the normal Windows x64 EXE and its checksum from the same commit.

**Do not push a v* tag for signed releases.** The existing tag workflow
automatically rebuilds and publishes unsigned Mac packages. A separately
approved release handoff must use the verified signed files and preserve
the six-asset manifest. Do not replace v2.2.2. Prepare the next version and
release notes separately, then obtain all release and website approvals.
