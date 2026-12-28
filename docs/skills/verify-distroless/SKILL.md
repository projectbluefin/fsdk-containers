---
name: verify-distroless
version: "1.3"
last_updated: "2026-12-28"
id: verify-distroless
one_line_purpose: Run and extend the per-image verify contract that gates every merge.
entry_point: docs/skills/verify-distroless/SKILL.md
category: test-authoring
mcp_compliance_level: partial
optimization_status: draft
status: active
dependencies: []
tags: [verification, testing, distroless, gates]
description: "Run and understand the distroless + slim verification gates. Use when validating an image before merge, debugging a failed gate, or adding a new gate."
metadata:
  type: procedure
---

# Verify Distroless

`just verify` is the merge contract. It builds nothing — it inspects the loaded
`ghcr.io/projectbluefin/<name>:build` image. All gates must pass.

## When to Use

- Validating an image locally before opening or merging a PR.
- Debugging a failed gate: a shell binary found in the rootfs, a missing CA bundle
  or `zoneinfo/UTC`, or reappeared slim bloat.
- Debugging a red `pr-build-oci (<image>, <arch>)` job — that job runs `just build`
  then `just verify`, so a gate failure surfaces there.
- Adding a gate after cutting something new in the SLIM recipe.
- Adding a new image or runtime component, or moving to a new FSDK series, and
  extending coverage to match.

Not for deciding *what* to cut — that is
[`../slim-an-image/SKILL.md`](../slim-an-image/SKILL.md).

## Local quality gates on top of upstream

`fsdk-containers` adds distroless-specific checks via `just verify`. For
distroless images (everything except the shell-enabled `lab-runner`):

1. **No shell binary in rootfs.** Exports the container filesystem and greps for
   `(ba)?sh` in the path list. The bash binary lives in FSDK's `runtime` domain
   (NOT `shells`), so it is removed by explicit `rm` in the SLIM recipe, not by a
   compose exclude.
2. **CA certificates present** — `etc/(ssl|pki)/.*(ca-bundle|cert)` in the rootfs.
3. **tzdata present** — `usr/share/zoneinfo/UTC`. A kept crash-preventer.
4. **Slim bloat removed** — fails if sanitizer/Fortran runtimes,
   locale archives/charmaps, the en_US.utf8 compiled locale, leaked
   locale/build tools, or extra PCRE2 widths reappear. Regression guard for the
   shared SLIM recipe. (terminfo is NOT bloat: it has been deliberately kept in
   every image since #101 — see
   [`references/terminfo-seam.md`](references/terminfo-seam.md).)
5. **No base userland** (`no-base-userland`) — fails if coreutils, glibc
   tools, SELinux/acl CLIs, ncurses tools, or p11-kit/ca-trust CLIs reappear in
   `usr/bin`/`usr/libexec`. `base` ships no executables at all, like
   distroless/base-debian12.
6. **Per-image slim.extra removals** — `gates.forbid_paths` and
   `gates.forbid_binaries` in the catalog record (issue #421). The shared SLIM
   recipe covers the OS layer; per-image `slim.extra` removes CLIs that the
   record's runtime closure pulls in but the binary never executes. The record
   declares those removals here so `just verify` asserts the file is gone. Use
   `forbid_paths` (e.g. `usr/bin/dmesg`) when the absolute path is part of the
   contract; use `forbid_binaries` (e.g. `dmesg`) when only the basename
   matters and the binary might live in `usr/bin` or `usr/sbin`. For a
   pattern rather than a fixed path, use `gates.forbid` (gate name -> extended
   regex that must match nothing in the tar listing; e.g. `static` forbids
   `\.so` files).
7. **Non-root default (`#120`)** — `just verify` inspects `Config.User` (must
   match `EXPECTED_USER`, be numeric `uid:gid`, and not UID 0 unless the
   catalog record declares an explicit `user` override), verifies `etc/passwd`,
   `etc/group`, and `home/nonroot/` exist (with `nonroot:x:65532:65532:` and
   `nonroot:x:65532:` entries), and passes `--passwd=false` on every
   `podman run` smoke probe. Documented `0:0` overrides: `buildah` (needs
   subuid ranges / newuidmap for rootless) and `nfs-ganesha` (FSAL VFS needs
   `CAP_DAC_READ_SEARCH` for `open_by_handle_at(2)` plus credential-switching
   caps, which OCI/Kubernetes runtimes do not make effective for non-root UIDs
   without file or ambient capabilities).
8. **Foreground daemon readiness probe (`smoke.daemon`)** — for server images
   where a one-shot flag like `-v` does not exercise startup (config parsing,
   state directories, `/etc/netconfig`, or socket binding), a catalog record may
   declare `smoke.daemon: { tcp_port, timeout_seconds?, args? }`. `just verify`
   starts the image detached with `--passwd=false` as its configured user (using
   the image's default `entrypoint` unless optional `args` are supplied),
   checks `/proc/<pid>/net/tcp` and `/proc/<pid>/net/tcp6` for state `0A`
   (`TCP_LISTEN`) on `tcp_port` (avoiding host port collisions and
   userland-proxy false positives), confirms the process stays up briefly after
   binding, and cleans up the container on exit. Put foreground and stderr flags
   (such as `-F -L STDERR`) in the image's `entrypoint` rather than in
   `smoke.daemon.args` so the probe exercises what `podman run <image>` actually
   runs. A pass proves the port is listening, not that a remote client is
   served: valkey passes while its `protected-mode` answers every non-loopback
   client with `-DENIED` until a password is set. Document such defaults in the
   image's README row.

`lab-runner` is an explicit shell-enabled exception: it asserts that `bash` is
present, that `argo`, `just`, `kubectl`, `shellcheck`, `hadolint`, and
`actionlint` are on disk and executable, and that the full terminfo database
is present — the direct-color pairs (`xterm-direct`/`tmux-direct`,
`xterm-256color`/`screen-256color`), a >=1000-entry completeness floor, and
`xterm-ghostty` (see [`references/terminfo-seam.md`](references/terminfo-seam.md)).

## Run it

```
just verify
```

Rootless podman works; the recipe auto-detects and only uses `sudo` if `podman
info` fails.

## Debugging a failure

Export the rootfs and inspect directly. Distroless images have no CMD or
ENTRYPOINT in their OCI config — `podman create` requires a placeholder command
to succeed (it does not validate whether the command exists in the image):

```
cid=$(podman create ghcr.io/projectbluefin/<name>:build /nonexistent)
podman export "$cid" | tar -tf - | grep -E '<thing you expect/don.t expect>'
podman rm "$cid"
```

`--version` proves a binary loads, not that it works without a shell: programs
that call `popen(3)`/`system(3)` need `/bin/sh` only once they do real work.
`postgres` shipped an `initdb` that passed `--version` and could never create a
database (#783). Make the smoke run the real operation when it is one command,
as `catalog/postgres.yaml` does.

A functional smoke test (loader + libc) on a distroless image — run the image's
own payload binary, not a shell. `base` has no executable to run (that is the
point), so prove its loader through a dependent:

```
podman run --rm ghcr.io/projectbluefin/python:build -c pass
```

## Red Flags

- **Relying on `compose exclude: shells` to make an image distroless.** The `shells`
  split-rule domain covers only `/usr/share/fish` and `/usr/share/zsh` data dirs; the
  bash binary (`/usr/bin/bash`, `/usr/bin/sh -> bash`) lives in the FSDK `runtime`
  domain. The SLIM recipe `rm`s it explicitly (`include/slim.yml`); see hard rule 4 in
  [`../../../AGENTS.md`](../../../AGENTS.md) and the NOTE in
  `elements/nginx/nginx-runtime.bst`.
- **Deleting terminfo as "bloat".** It is deliberately kept in every `base-stack`
  image since #101 and asserted by the `lab-runner` gate. The slim gate explicitly
  does not treat it as bloat.
- **Smoke-testing a distroless image through a shell** (`podman run … /bin/sh -c …`).
  There is no shell. Execute a real binary; execution is the only proof that the
  dynamic dependencies survived `compose`.
- **Cutting something in the SLIM recipe without adding a matching negative `grep`
  assertion** to the verify gates — the bloat creeps back silently on the next FSDK
  point release.
- **Smoke-testing on one architecture only.** A library that moved domains can pass
  `bst show` and still fail at runtime on the other architecture.

## Verification

`just verify` is itself the verification command — it is the merge contract, not a
convenience wrapper:

```
just validate                                  # graph resolves, junction + patches valid
BUILD_IMAGE_NAME=<image> just build
BUILD_IMAGE_NAME=<image> just verify           # content gates + smoke test
just sbom <image>                              # SPDX inventory for the same element
```

CI runs exactly these two lines per image/arch inside the `pr-build-oci` job
(`.github/workflows/ci.yml`, the "Build and verify" step), so **a green
`pr-build-oci (<image>, <arch>)` is the verify contract for that image on that
architecture.** Nothing else proves it — `just validate` only resolves the graph.

To re-derive the gate set rather than trusting this doc:

```
python3 scripts/verify_contract.py <image> --env   # the image's gates
grep -n 'FORBIDDEN' -A 20 scripts/verify_contract.py
grep -n 'just build\|just verify' .github/workflows/ci.yml
grep -n 'bash' include/slim.yml                    # the explicit shell removal
```

`--env` emits one shell variable per gate set: `FORBID_PATTERNS` / `FORBID_NAMES`
(the global regex gates the shared SLIM recipe enforces), `REQUIRE_PATHS` /
`REQUIRE_ANY_PATHS` / `REQUIRE_BINARIES` (the presence gates the record
declares), and `FORBID_PATHS` / `FORBID_BINARIES` (the per-image slim.extra
gates added in #421). When adding `slim.extra` to a record, declare the
removed files in one of those last two lists so `just verify` proves they are
gone. This is a convention, not an automated check: nothing cross-checks
`slim.extra` against the gates, and both gates are skipped when empty.

`require_binaries` matches only `usr/bin/<name>` and `usr/sbin/<name>`. Its
opposite, `forbid_binaries`, matches the basename anywhere. The asymmetry is
deliberate: a presence gate fails open when it matches too much (it once
reported `mount` present in an image without the `mount` command, #736), while an absence gate fails open when it matches too little. The gate
reads names only, so it does not prove the file is executable or runs; the
smoke test does that.

Literal path and basename gates must use `grep -qxF -- "$entry"`: fixed-string
matching does not stop grep from interpreting a leading `-` as an option.
Without `--`, a grep error in a forbidden-path condition is mistaken for
absence and fails open. Keep present/absent leading-dash cases in the real
verify-recipe harness (`tests/test_catalog_verify_recipe.py`); these exercise
the gate logic with a controlled rootfs tar, not an actual image contract.

## Reference material

| File | Contents |
|---|---|
| [`references/inherited-upstream-coverage.md`](references/inherited-upstream-coverage.md) | What upstream Freedesktop-SDK CI already proves about every artifact we pull, plus local graph validation and the post-build supply-chain attestations. |
| [`references/terminfo-seam.md`](references/terminfo-seam.md) | Why terminfo is kept in every `base-stack` image (#101) and how the vendored `xterm-ghostty` entry works (#105). |
| [`references/extending-coverage.md`](references/extending-coverage.md) | Extending the contract: adding a new runtime component or image, moving to a new FSDK series, and adding a gate. |
