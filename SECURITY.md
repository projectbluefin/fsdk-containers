# Security Policy

## Supported images

Only images published to `ghcr.io/projectbluefin/*` from the `main` branch of
this repository are supported. Only the minor-line tag of the freedesktop-sdk
line pinned in `elements/freedesktop-sdk.bst` (e.g. `:26.08`) receives rebuilds
as freedesktop-sdk ships CVE fixes. When the pin moves to a new minor line, the
old line's tag is no longer rebuilt (`:25.08` stopped on 2026-08-09).
Point-release tags (e.g. `:26.08.4`) are immutable snapshots and are **not**
patched — consumers pinning point releases should track the current minor line
for security updates.

## Reporting a vulnerability

Please report vulnerabilities privately via
[GitHub private vulnerability reporting](https://github.com/projectbluefin/fsdk-containers/security/advisories/new).
Do not open public issues for security reports.

For vulnerabilities in the underlying packages (glibc, Python, etc.), report
upstream to [freedesktop-sdk](https://gitlab.com/freedesktop-sdk/freedesktop-sdk)
— these images inherit their CVE patching from FSDK and pick up fixes on the
next FSDK point release.

## Verification

Every newly published tag from `main` is keyless-signed with cosign and carries
an attached SPDX SBOM. Some exact-version tags published before the fix for
#610 have no signature — check one with `cosign verify` before pinning it, and
see the "Verify signatures" section of the README.
