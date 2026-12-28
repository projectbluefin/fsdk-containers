---
name: printing-base
version: "1.9"
last_updated: 2026-12-09
id: printing-base
one_line_purpose: Build, publish, and consume the shared printing base (printing/base.bst) for the printer applications.
entry_point: docs/skills/printing-base.md
category: ci-ops
mcp_compliance_level: partial
optimization_status: draft
status: active
dependencies: [bst-junctions, signing-and-sbom]
tags: [buildstream, printing, cups, junctions, cache-keys, supply-chain, github-runners, apparmor]
description: "The shared printing base for the printer applications: printing/base.bst, cache-key isolation of its FSDK patch, the signed printing-base-devel bundle, the consumer contract, the shared slim recipe, and the ubuntu-24.04 runner pin."
metadata:
  type: reference
  context7-sources:
    - /apache/buildstream
    - /sigstore/cosign
---

# Printing base

`elements/printing/base.bst` is the one CUPS provider for the printer
applications (ghostscript, gutenprint, hplip, ps). It is a `kind: stack` of:

| Element | Source |
|---|---|
| `freedesktop-sdk.bst:components/cups-daemon-only.bst` (+ `cups.bst`) | FSDK, patched |
| `freedesktop-sdk.bst:components/cups-filters.bst`, `libcupsfilters.bst` | FSDK, patched |
| `freedesktop-sdk.bst:components/ghostscript.bst` | FSDK, patched (headless `--without-x`, no GhostPDL PCL/XPS) |
| `freedesktop-sdk.bst:components/libppd.bst` | FSDK, patched |
| `freedesktop-sdk.bst:components/avahi-printing.bst` | added by the patch |
| `printing/pappl.bst` (tag pin), `printing/pappl-retrofit.bst` (commit pin) | this repo |

The retrofit element tracks a reviewed master commit rather than a release when
post-release fixes are needed. Review upstream changes, including configure and
install rules, before moving its ref; upstream's PPD upload and form regression
tests exercise the web fixes.
Renovate does not move this ref (it has no `# renovate:` comment), so upstream
fixes arrive only by a manual bump.

Print filters run in `fork()`ed children of the multithreaded printer
application, without `exec()`. A child that takes a lock another thread held at
the fork waits forever, and the job stays at "processing". Two parts of this are
fixed here: pappl-retrofit from `76ec6aa` relays child log messages through a
pipe instead of calling PAPPL, and
`patches/printing/libcupsfilters/avoid-global-option-lock-after-fork.patch`
avoids the libcups string-pool lock in `cfFilterExternal()`. Other libcups calls
in children can still block; see OpenPrinting/pappl-retrofit#35. That
pappl-retrofit version also relies on `cfFilterChain()` closing its input and
output descriptors, so recheck that when libcupsfilters moves.

Opt-in elements outside `base.bst`:
- `printing/foomatic-db.bst`: FSDK `components/foomatic-db.bst` stack. Built
  against the patched CUPS. Deliberately not in `base.bst`: only applications
  that ship PPDs (ghostscript, ps) depend on it.
- `printing/mutool.bst`: FSDK `components/mutool.bst` stack. Moved out of
  `base.bst` to avoid shipping ~39 MiB into every appliance. Applications that
  prove a job needs the MuPDF renderer (`cfFilterMuPDFToPWG`) can depend on
  `fsdk-containers.bst:printing/mutool.bst` explicitly.

The customizations are `patches/freedesktop-sdk/0002-printing-*.patch`
(ghostscript-printer-app's `0001-customize-cups-for-printer-application.patch`
at the same FSDK pin) plus the source patch queues in `patches/printing/`,
staged into the junction by `elements/freedesktop-sdk.bst`. Ghostscript is
built without X11 (`--without-x`, dropping `xorg-lib-xt.bst`) and without
GhostPDL's PCL/XPS binaries (`--without-pcl`, `--without-xps`, `--without-gpdl`).
Since FSDK 26.08.5 upstream itself defaults to `--with-local-zlib=yes` and
carries a comment above `conf-local`, so the ghostscript hunk no longer touches
that option; re-check it if the comment or either option set changes.

The source queues carry two OpenPrinting audit fixes until FSDK moves each
library to a release containing the corresponding upstream commit:

- libcupsfilters OCU-01-016 caps PNG dimensions (OpenPrinting/libcupsfilters
  commit `b722e1ce07fb7fcb455471b0e303d81156b19d09`).
- libppd OCU-01-002 rejects a wrong-tag `output-bin-default`
  (OpenPrinting/libppd commit `522af8dd135f4dde66b1aac8b9d067808bbe122d`).

Recheck and remove each patch separately when its upstream commit is included
in the FSDK-pinned release.

## Why no other image's cache key moves

A junction patch changes the key of the elements whose files it changes and
their reverse dependencies, nothing else. No image here depends on cups,
cups-filters, libcupsfilters, libppd or ghostscript. It does depend on avahi:
`_private/avahi-base.bst` -> `avahi-libs` -> `ostree` -> `skopeo` feeds
`oci/skopeo.bst` and `oci/lab-runner.bst`. So the patch never edits
`avahi-base.bst`. It adds `_private/avahi-printing-base.bst`, which includes
`avahi-base.bst` with `(@)` and only overrides `conf-local`, and
`avahi-printing.bst`, which filters it. Included elements still need their own
`kind:`, because BuildStream reads `kind` before it processes includes.

Re-prove it after any change to the patch. With the patch removed and then
applied, run this on both arches for every element under `elements/` except
the junctions. The two outputs must be identical:

```bash
just bst -o arch x86_64 show --deps all --format '%{name}@@%{full-key}' <elements...>
```

Measured 2026-09-25: all 514 keys were unchanged on x86_64 and aarch64.
Patching `avahi-base.bst` in place instead moved 12 keys, including
`oci/skopeo.bst` and `oci/lab-runner.bst`.

Do not stage `components/avahi.bst` alongside `avahi-printing.bst`: both
install `avahi-daemon`.

## printing-base-devel bundle

`.github/workflows/printing-base.yml` runs on path-filtered pushes to `main`, nightly, and
`workflow_dispatch`. It never runs on pull requests; instead, pull requests
touching `printing_paths` in `elements/targets.json` build `printing/base.bst`
(via `oci/printing-runtime-layer.bst`), `printing/foomatic-db.bst`, and
`printing/mutool.bst` in `ci.yml`'s `pr-build-printing` job under the
required `PR builds` check. For each arch, `just printing-base-bundle` runs
`bst build printing/base.bst printing/foomatic-db.bst` in a clean cache. That pulls whatever a
configured remote serves and builds the rest. Only the artifacts that were
built go into the bundle: an element is bundled when the cache holds a build
log for its key. `scripts/printing_base_bundle.py` walks each bundled
artifact's proto and lists its refs (strong and weak key) plus the CAS
objects `Artifact.query_cache()` needs: the `files` tree, the metadata, the
public data and the logs. That list is tarred as the single layer of a
`FROM scratch` image. `tests/test_printing_base_bundle.py` covers that
selection on the host with stand-in protos; `just printing-base-check` runs
it, and `printing-base-bundle` runs it first.

`printing/foomatic-db.bst` goes in the same bundle. Of the 51 FSDK elements
referenced by the four apps, the patch moves exactly cups, cups-daemon-only,
cups-filters, libcupsfilters, libppd, ghostscript and foomatic-db (checked
2026-09-25 by comparing `bst show --deps none --format '%{full-key}'` with and
without the patch on both arches). A consumer adding another affected FSDK
element needs a `printing/` stack here and a bundle target in
`just printing-base-bundle`. Consumers use
`fsdk-containers.bst:printing/foomatic-db.bst`; the tag carries only `base.bst`'s
key, so an isolated edit to `printing/foomatic-db.bst` does not change the tag.

The bundle bypasses the stalled FSDK source cache for `cache.projectbluefin.io`
(or upstream).

The recipe keeps `--network-retries 5` for errors marked temporary, but that
flag does **not** cover `git_repo` fetch failures. In the pinned
`buildstream-plugins-community` 2.3.1, `_git_utils.py` raises connection errors
(including read timeouts) as `SourceError` without `temporary=True`; the
[BuildStream SourceError API](https://docs.buildstream.build/master/buildstream.source.html#buildstream.source.SourceError)
defaults that field to `False`. Because `--network-retries` cannot cover these
errors, the recipe retries the whole `bst build` invocation through
`scripts/retry-backoff.sh` (5 attempts, sleeping 15/30/60/120s between them).
Each rerun uses the same local cache, so it reuses what already fetched and
built.

Everything else stays on gbm.gnome.org, cache.freedesktop-sdk.io and
cache.projectbluefin.io; consumers pull it from there as usual.

- `ghcr.io/projectbluefin/printing-base-devel:<arch>-<full-key>` and
  `<arch>-latest`, from `main` only. Any other ref pushes
  `<arch>-test-<run_id>`.
- The `bst build`, ghcr login and push, plus keyless `cosign sign` and
  `cosign verify`, are wrapped in `scripts/retry-backoff.sh`: transient Git
  fetch failures (see above) and registry or Sigstore (Fulcio/Rekor) 5xx
  outages (seen on #678) must not fail an otherwise-good build. Cosign's built-in HTTP client gives up after two attempts (~1s),
  which is too short to ride out a brief Rekor 500.
- Keyless cosign signature on the digest (GitHub OIDC).
- `ghcr-cleanup.yml` keeps the newest 5 tagged bundles per arch.

Build-time only: it keeps all split domains (headers, `.pc`, static libs).
It is never runnable or a base layer, and has no catalog record.

## Shared printing runtime layer (the base layer, #342)

`printing-base-devel` is a devel-time cache fragment, never a runtime base.
`oci/printing-runtime-layer.bst` instead publishes the slimmed runtime from
`printing/runtime-stack.bst`: `printing/base.bst`, OS runtime, Python, catatonit
and D-Bus. The compose excludes devel/debug domains; `include/slim-printing.yml`
applies its removals and filesystem gate before OCI assembly.

Pull requests touching `printing_paths` in `elements/targets.json` build and
smoke-test `oci/printing-runtime-layer.bst` (alongside `printing/foomatic-db.bst`
and `printing/mutool.bst`) on both native architectures in `ci.yml`'s
`pr-build-printing` job (aggregated into the required `PR builds` check) with
only `contents: read`: no login, push, signing, or OIDC.
`.github/workflows/printing-runtime-layer.yml` runs on path-filtered pushes to `main`, nightly,
and `workflow_dispatch` to publish `ghcr.io/projectbluefin/printing-runtime-layer`:
- Main publishes `<arch>-<full-key>` and the multi-arch `run-<run_id>` index.
- Other dispatched refs publish `<arch>-test-<run_id>` and `test-<run_id>`.
- Every publication also creates `<arch>-run-<run_id>` for same-run index inputs.
  The index requires both architecture jobs to succeed; main runs never cancel.
- No `latest` aliases. Per-arch and index digests have keyless cosign signatures.
- Consumers pin keyed tags, then resolve and verify by digest. Existing keyed
  digests must already verify against this exact workflow/ref **before** copying
  aliases; never bless an unsigned registry image with a new workflow signature.
  Only freshly built/pushed content is eligible for new signing.
- Key tags must be retained. `ghcr-cleanup.yml` prunes only the run-/test-
  tags (index and per-arch) once they are older than 14 days (#376).

Pull-request build coverage: `just changed-targets` never selects a target for
`elements/printing/`, because `elements/targets.json` lists only the distroless
GHCR images, so `pr-build-oci` is skipped for printing-only changes. This
workflow's `verify` job is the pull-request build gate for printing elements
instead. It triggers on `elements/**` and builds
`oci/printing-runtime-layer.bst`, so it builds from source every uncached element
in that closure: `printing/base.bst` (PAPPL, pappl-retrofit, CUPS and the rest
of the devel stack), `printing/runtime-stack.bst`,
`printing/entrypoint-common.bst` and `printing/runtime-layer.bst`.
`printing/foomatic-db.bst` and `printing/mutool.bst` are outside that closure
and no pull-request job builds them: run
`just bst build printing/foomatic-db.bst printing/mutool.bst` locally before
moving their refs.

`just printing-runtime-layer-key` (and `just printing-base-key`) prints the
host-arch key through `scripts/bst-key.sh`. That helper retries a `bst show`
whose junction fetch fails -- `--network-retries` does not cover those -- and
prints bst's own error before exiting non-zero, so a failed resolution can never
reach the workflow as an empty key. It reads the key from bst's stdout only, so
a warning on stderr after the key cannot hide a resolved lookup.
`just build-printing-runtime-layer` builds and checks out to `.build-out`,
refusing symlink outputs. It uses the devel bundle's source-cache stall
workarounds.

**Consumer wiring.** `parent.image` is a verified OCI layout; `layer` is the
**full final rootfs**, not an app-only subset. FSDK's `build-oci` diff builder skips
identical files and emits whiteouts for removals. Use `gzip: gzip`, not `disabled`
(and not `enabled`): the pinned [OCI builder](https://gitlab.com/freedesktop-sdk/freedesktop-sdk/-/blob/d0c0b597d58f8cc14ee26c427aec1be13c6a313e/files/oci/oci_builder/image_builder.py)
copies a gzip-compressed parent blob byte-for-byte only in gzip mode.

```yaml
mode: oci
gzip: gzip
images:
- os: linux
  architecture: "%{go-arch}"
  parent:
    image: /parent
  layer: /layer
```

Resolve once, verify and copy the **same digest**; abort on any failed command:
```sh
set -eu
repo=ghcr.io/projectbluefin/printing-runtime-layer
tag='x86_64-<full-key>'
digest="$(skopeo inspect --format '{{.Digest}}' "docker://${repo}:${tag}")"
ref="${repo}@${digest}"
cosign verify \
  --certificate-identity https://github.com/projectbluefin/fsdk-containers/.github/workflows/printing-runtime-layer.yml@refs/heads/main \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com "${ref}"
skopeo copy --preserve-digests "docker://${ref}" oci:/parent:layer
```

Build the child with the configuration above, then publish its OCI layout directly
with `skopeo copy --preserve-digests oci:<child-layout> docker://<child-image>:<tag>`.
Do not round-trip it through container storage, which may recompress Layer 0.
Compare `skopeo inspect --raw docker://<ref> | jq -r '.layers[0].digest'` for parent
and child: they must match. Four-family adoption and pull-time dedup remain #342's
consumer-side acceptance criteria; a producer build alone does not complete them.

**Rule:** the keyed shared-layer digest only moves on a printing runtime bump
(stack, compose, slim recipe, patches, or FSDK junction); already-signed keyed
images are reused without re-pushing, independent of runner compressor changes.

## Consumer contract

1. Junction fsdk-containers at a pinned commit. Add no patches, no
   `overrides`, and no options besides `arch: '%{arch}'`. Reference FSDK only
   through `fsdk-containers.bst:freedesktop-sdk.bst:...`. A second FSDK
   junction would be a second CUPS.
2. Build-depend on `fsdk-containers.bst:printing/base.bst` (devel). Compose
   the final OCI element from runtime domains only: `exclude` at least
   `devel`, `debug`, `doc`, `static-blocklist`.
3. Keys must match. Per arch, these two commands print the same value:
   `bst show --deps none --format '%{full-key}' printing/base.bst` in
   fsdk-containers at the pinned ref, and
   `bst show --deps none --format '%{full-key}' fsdk-containers.bst:printing/base.bst`
   in the consumer. This was verified 2026-09-25 against a scratch consumer
   project (both arches equal).
4. Seed the cache only from a verified digest. If verification fails, build
   locally and never extract. In GitHub Actions, use the shared step instead
   of copying the commands below; it installs cosign and never fails the job:

   ```yaml
   - name: Seed printing base
     uses: projectbluefin/fsdk-containers/.github/actions/seed-printing-base@<commit> # pin a full SHA
     with:
       arch: ${{ matrix.arch }}
   ```

   It runs [`seed-printing-base/seed.sh`](../../.github/actions/seed-printing-base/seed.sh)
   in the consumer's checkout, so `just bst` must resolve the consumer's
   junction and `skopeo` and `jq` must be installed. Outside Actions, the
   equivalent commands:

   ```bash
   REPO=ghcr.io/projectbluefin/printing-base-devel
   DIGEST="$(skopeo inspect --format '{{.Digest}}' "docker://${REPO}:${ARCH}-${KEY}")"
   if cosign verify \
        --certificate-identity 'https://github.com/projectbluefin/fsdk-containers/.github/workflows/printing-base.yml@refs/heads/main' \
        --certificate-oidc-issuer https://token.actions.githubusercontent.com \
        "${REPO}@${DIGEST}" >/dev/null; then
     skopeo copy "docker://${REPO}@${DIGEST}" dir:/tmp/bundle
     layer="$(jq -r '.layers[0].digest' /tmp/bundle/manifest.json | cut -d: -f2)"
     tar -C ~/.cache/buildstream -xf "/tmp/bundle/${layer}"   # tar detects the gzip
     rm -rf /tmp/bundle
   fi   # else: fall through to a normal local build; never fail the job here
   ```

   This never touches podman storage. `skopeo copy` by digest checks every
   blob against the signed manifest.
   BuildStream trusts `artifacts/refs` as given, so the signature is the
   trust boundary. Name the signer exactly: only `printing-base.yml` on
   `main` signs the bundle, and an identity regexp over this repository's
   workflows would also accept other workflows and other branches.
5. Add a no-devel-content check to `just verify`. License texts under
   `/usr/share/licenses` are pruned from the check and never deleted:

   ```bash
   root="$(mktemp -d)"; podman export "$(podman create "${IMAGE}" /none)" | tar -C "${root}" -xf -
   bad="$(cd "${root}" && find . -path ./usr/share/licenses -prune -o \( -path ./usr/include \
         -o -name '*.a' -o -name '*.la' -o -type d -name pkgconfig -o -type d -name cmake \) -print -quit)"
   [ -z "${bad}" ] || { echo "devel content in ${IMAGE}: ${bad}" >&2; exit 1; }
   ```
6. Apply the shared slim recipe and keep its gate. Include
   `include/slim-printing.yml` across the junction in the OCI script
   element and run its two variables before `build-oci`:

   ```yaml
   variables:
     (@):
       - fsdk-containers.bst:include/slim-printing.yml
   config:
     commands:
       - "%{slim-printing-commands}"
       - "%{slim-printing-gate-commands}"
       - |
         ... the app's own edits to /layer, then build-oci ...
   ```

   The gate fails the element if any path in
   `%{slim-printing-forbidden-paths}` survived, so a bump that stages a
   removed file again fails at build time on both arches. `just verify` must
   re-check the same list against the exported rootfs; the list is read from
   the element, so it moves with the junction pin:

   ```bash
   just bst show --deps none --format '%{vars}' oci/<app>.bst \
     | python3 -c 'import sys, yaml; print(yaml.safe_load(sys.stdin)["slim-printing-forbidden-paths"])' \
     > _slim-forbidden        # project-relative: the bst container only sees /src
   root="$(mktemp -d)"; podman export "$(podman create "${IMAGE}" /none)" | tar -C "${root}" -xf -
   shopt -s nullglob globstar; bad=0
   while IFS= read -r pattern; do
     [ -n "${pattern}" ] || continue
     for match in "${root}"/${pattern}; do
       # nullglob drops unmatched globs, not literal entries such as usr/bin/uconv
       [ -e "${match}" ] || [ -L "${match}" ] || continue
       echo "forbidden path in ${IMAGE}: ${match#"${root}"}" >&2; bad=1
     done
   done < _slim-forbidden
   rm -f _slim-forbidden; [ "${bad}" -eq 0 ]
   ```

   Put the app's own removals in the OCI element *after* the shared recipe
   and pair each with a line in the app's own forbidden list, never by
   editing the shared one.
7. Add a forbidden-path check to `just verify`. Enforce that interpreters and
   renderers never executed by the appliance (`gpcl6`, `gxps`, `mutool`) and
   Ghostscript's X11 toolkit dependency (`libXt`) are absent from the runtime rootfs:

   ```bash
   bad="$(cd "${root}" && find . \( -name gpcl6 -o -name gxps -o -name mutool -o -name 'libXt.so*' \) -print -quit)"
   [ -z "${bad}" ] || { echo "forbidden binary/library in ${IMAGE}: ${bad}" >&2; exit 1; }
   ```

   Note that `libX11` remains in the runtime closure through cairo (needed by
   poppler, cups-filters, and HPLIP's pycairo), so `libX11.so*` is not forbidden
   here. Configuring Ghostscript `--without-x` removes its direct X11 link
   and drops `xorg-lib-xt` (`libXt.so*`).

8. Source `/usr/libexec/printer-app/entrypoint-common.sh` from the app's bash
   entrypoint (`set -euo pipefail`). `printing/runtime-stack.bst` ships it via
   `printing/entrypoint-common.bst`; consumers using their own stack must add that
   element explicitly. Keep only app-specific driver seeding, environment paths
   (including PPD paths), and `SYSTEM_NAME` locally. See the
   [shared startup API and example](../printing-entrypoint.md) for validation,
   private-state handling, CUPS defaults and supervision. Adoption in the four
   app repositories is follow-up work; do not copy the library into consumers.
   PAPPL 1.4 checks the peer address for localhost-only administration: a
   loopback-published container port can still arrive from a non-loopback peer.
   For host-network deployments, `PRINTER_APP_LISTEN_HOSTNAME=localhost` binds
   the listener to loopback without weakening PAPPL's checks.
   For daily active-installation reporting, invoke
   `printer_app_start_countme "$state" "$app"` immediately before supervision;
   the shared cleanup stops it without making reporting a fatal child. Persist
   `/var/lib/<app>` across restarts: `.countme_day` tracks UTC reporting days,
   while `.countme.lock` must retain its inode. Create `.countme_disabled` in
   STATE (`/var/lib/<app>` inside the container) to opt out; ChairLift persists
   STATE at `~/printer-workspaces/<family>/<name>`. See the
   [countme opt-out instructions](https://docs.projectbluefin.io/analytics).
   This counts reporting app installations, never hosts, printers or jobs.
   Python and CA runtime dependencies come from `printing/runtime-stack.bst`,
   which includes `printing/entrypoint-common.bst`, not from individual
   consumers, including otherwise Python-free Gutenprint. Validate offline with
   `python3 -m unittest discover -s tests -p 'test_printing_runtime_layer_countme.py'`;
   never send valid production test pings or add telemetry PIDs to `wait -n`.

The shared slim gate unconditionally requires
`usr/libexec/printer-app/entrypoint-common.sh` and `usr/bin/dbus-send` (used by
`printer_app_supervise` to wait until Avahi answers on the system bus before
starting PAPPL), including in images without Python. Keep both in the synthetic
layer keep-list in `tests/test_slim_printing.py` so the tests cover both
preservation by the recipe and rejection when missing.

## Shared slim recipe — `include/slim-printing.yml`

The printer appliances are not distroless (bash entrypoint, pyppd PPD
archives are Python executables), so they cannot use
`slim-distroless-commands`. `include/slim-printing.yml` is their family
recipe: the OS-layer block of `include/slim.yml` minus the shell removal,
plus the runtime-closure bloat every printer app inherits from
`public-stacks/runtime-gnu.bst`. Measured 2026-09-26 against the published
amd64 images (rootfs extracted from the registry, removed bytes uncompressed):

| Removed | ghostscript | hplip | gutenprint |
|---|---|---|---|
| ICU (`libicudata` 31.6 MiB) + `libxml2` + `libharfbuzz-icu`, their CLIs and Python bindings | 42.3 | 42.3 | 42.3 |
| gcc sanitizer / Fortran / quadmath runtimes | 9.2 | 9.2 | 9.2 |
| Python `.opt-1.pyc` / `.opt-2.pyc` | 19.6 | 25.9 | — |
| Python stdlib tail (`ensurepip`, `_pyrepl`, `pydoc_data`, `unittest`, …) + `setuptools`/`mako`/`markdown`/`markupsafe` | 4.1 | 12.6 | — |
| gconv long tail, `usr/share/i18n` localedef inputs, `locale-archive` | 7.8 | 7.8 | 22.8 |
| runtime-gnu CLIs no printer path executes (ICU/gi/fc/hb/jpeg/tiff/webp/gnutls/selinux tools, `sqlite3`, `openssl`, …) | 13.2 | 13.2 | 13.0 |
| libraries outside every app's NEEDED closure (`libhwy_contrib`, `libturbojpeg`, `libharfbuzz-subset`, `libsepol`, C++ wrappers, xcb extensions, …) | 11.9 | 11.9 | 11.9 |
| **Total** | **108.0** | **122.8** | **99.2** |

Rootfs 407 → 299 MiB (ghostscript), 499 → 375 (hplip), 419 → 320
(gutenprint). After the recipe every remaining ELF's `NEEDED` still
resolves, and `gs`, `foomatic-rip`, `pdftops`, `ippfind`, `dbus-daemon`,
`avahi-daemon`, `curl`, `gpg`, `hp-probe`, the pyppd archives (`list`/`cat`)
and `python3` importing `distro`, `dbus`, `gi`, `cairo`, `PIL` behave the
same before and after.

Why ICU can go: its only consumers are the ICU CLIs, `libharfbuzz-icu` and
`libxml2`, and `libxml2`'s only consumers are `xmllint`/`xmlcatalog` and the
Python bindings. Gutenprint parses XML with its bundled mxml; fontconfig,
avahi, dbus and pyexpat link expat. A `readelf -d` NEEDED walk over every
executable, filter, backend and Python extension in the three images shows
nothing else reaching it.

What the shared recipe deliberately does **not** touch, because at least one
app needs it: `libcairo`/`libpixman`/`libgio`/`libgobject`/`libgirepository`
(HPLIP's pygobject + pycairo), `libgcrypt` and `libsqlite3` (HPLIP's gpg),
poppler's CLIs (`pdftops` is cups-filters' hybrid renderer), `libX11`
(pulled by cairo for poppler/cups-filters and pycairo; Ghostscript's direct X devices dropped in #340), `usr/share/locale` (gutenprint keeps the
domain for translated PPDs), `usr/share/misc/magic.mgc` (`file`, ghostscript
only), perl and `which` (HPLIP). Those are per-app removals for the app's own
OCI element. glibc NSS modules, p11-kit trust modules, OpenSSL providers and
`libmvec` are dlopen'd and invisible to a NEEDED walk: never add them.

The remaining lever is the closure itself: every consumer stack depends on
`public-stacks/runtime-gnu.bst` wholesale, so the recipe deletes what a
narrower component set would never stage. Replacing it with the components
each app actually needs is consumer work, measured per app with
`podman export` + `readelf -d`, and it shrinks the recipe's job rather than
changing its contract.

`tests/test_slim_printing.py` runs the recipe and the gate against a
synthetic layer holding one instance of every forbidden glob plus a keep-list
of what the apps need, and proves the gate fails closed. It is the only thing
in this repository that executes the fragment; `just catalog-check` and
`ci.yml` run it.

## Consumer CI wiring — the junction tracker

Each consumer carries one `update-base.yml`: it runs
`just bst source track fsdk-containers.bst`, rewrites the junction `ref:`, and
opens or refreshes the bump PR. It writes with a Mergeraptor installation
token, never `GITHUB_TOKEN` — a PR opened with the latter runs no checks at all.

All four printer apps are **forks** of `OpenPrinting/*`, and that is what breaks
the mint there. With only `app-id`/`private-key`, `create-github-app-token`
resolves the installation through `GET /repos/{owner}/{repo}/installation`,
which 404s on a fork (`Not Found -
get-a-repository-installation-for-the-authenticated-app`) even though the app is
installed org-wide and `mergeraptor[bot]` is already opening Renovate PRs in
that same repo. Pass `owner:` — and *only* `owner:`:

```yaml
- name: Mint Mergeraptor token
  id: app-token
  uses: actions/create-github-app-token@bcd2ba49218906704ab6c1aa796996da409d3eb1 # v3.2.0
  with:
    app-id: ${{ secrets.MERGERAPTOR_APP_ID }}
    private-key: ${{ secrets.MERGERAPTOR_PRIVATE_KEY }}
    owner: ${{ github.repository_owner }}
    permission-contents: write
    permission-pull-requests: write
```

`owner:` + `repositories:` does not fix it: as soon as `repositories:` is set
the action is back on the per-repository endpoint and 404s the same way.
`owner:` alone mints for the whole installation, so the `permission-*` inputs
are what keep the token narrow. No org-admin change is needed. Symptom,
evidence and the four affected repos: #331.

## Consumer CI runners: keep BuildStream jobs on ubuntu-24.04

Pin consumer BuildStream jobs to `ubuntu-24.04`: Ubuntu 26.04’s enforcing
AppArmor Ghostscript profile blocks access to the BuildStream build root.
See [consumer runner guidance](printing-base/references/consumer-runners.md)
for the diagnosis, Renovate cap, evidence, and workaround when 26.04 is required.
