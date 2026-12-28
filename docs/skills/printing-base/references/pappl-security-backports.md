# PAPPL security backports

`patches/printing/pappl/security-*.patch` backports fixes from PAPPL's `v1.4.x`
branch that v1.4.13 lacks. Remove them when `printing/pappl.bst` moves to a
release that contains the commits:

| Patch | Upstream commits | Fixes |
|---|---|---|
| `security-1-subscription-group-loop.patch` | `2143b33` | GHSA-32m3-mgjc-h7cr |
| `security-2-orientation-default-range.patch` | `c1b63de` | GHSA-prgm-7p9m-mv3x |
| `security-3-image-scaling.patch` | `3f647f7`, `ecd8285` | CVE-2026-144437, CVE-2026-144438 |

`3f647f7` alone divides by zero for images that declare no resolution, so keep
`ecd8285` with it. The upstream fix for GHSA-p26g-8x48-74jq (`48463f7`) is left
out on purpose: its media check overwrites earlier validation failures, and it
rejects jobs whose unsupported paper size used to be ignored.
