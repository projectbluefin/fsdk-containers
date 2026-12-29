# PAPPL security backports

`patches/printing/pappl/security-*.patch` backports fixes from PAPPL's `v1.4.x`
branch that v1.4.13 lacks. Remove patches 1 to 3 when `printing/pappl.bst` moves
to a release that contains their commits. Patch 4 has local changes, so a release
with its commits is not enough to remove it:

| Patch | Upstream commits | Fixes |
|---|---|---|
| `security-1-subscription-group-loop.patch` | `2143b33` | GHSA-32m3-mgjc-h7cr |
| `security-2-orientation-default-range.patch` | `c1b63de` | GHSA-prgm-7p9m-mv3x |
| `security-3-image-scaling.patch` | `3f647f7`, `ecd8285` | CVE-2026-144437, CVE-2026-144438 |
| `security-4-job-attribute-groups.patch` | `48463f7`, `bcec0cf`, changed | GHSA-p26g-8x48-74jq |

`3f647f7` alone divides by zero for images that declare no resolution, so keep
`ecd8285` with it.

Before moving the pin, read
[PAPPL media validation](pappl-media-validation.md). It lists how patch 4 differs
from upstream and what to check in the new release.
