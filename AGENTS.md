# AGENTS.md

`fsdk-containers` brings **distroless patterns to [freedesktop-sdk](https://gitlab.com/freedesktop-sdk/freedesktop-sdk) (FSDK)**.
It is a [BuildStream 2](https://buildstream.build/) project. No Containerfiles for
the images themselves, no package managers in the output — BST elements that carve
runtime-only, slim-by-default OCI images out of FSDK `components/*`.

Load **[docs/SKILL.md](docs/SKILL.md)** for the skill routing table.
Only load the docs relevant to your task.

> **Before using any tool or library: look up its docs via Context7 first. Always.**
> BuildStream, oci-builder, podman, GitHub Actions, FSDK split-rules — every tool
> has live, authoritative docs. Pattern: `resolve-library-id` → `get-library-docs`
> → implement → cite the section. Guessing and trial-and-error are banned.

## What this repo is

- **Focus:** apply the distroless playbook (carve runtime, strip bloat, ship slim)
  to FSDK's already-patched components.
- **Inheritance, not reinvention:** images get FSDK's CVE patching and reproducible
  builds for free. We never maintain a separate package set.
- **Slim by default:** there is no "batteries" tier. The default image is the slim
  image. Keep only cheap crash-preventers (tzdata, common charsets, CA certs).
- **One documented exception — machine images.** A non-distroless lane exists for
  full dev-environment containers booted by `systemd-nspawn`/`machinectl` (e.g.
  `brew`): a rootfs `.tar.zst`, with shell/init/locale kept and the SLIM recipe NOT
  applied. This is deliberate and scoped — see
  [docs/skills/nspawn-machine-image.md](docs/skills/nspawn-machine-image.md). Do not
  generalise it to the OCI images.

## Hard rules

1. **Compose from `components/*`, never `platform.bst`.** `platform.bst` drags in
   Wayland/Mesa/PipeWire desktop bloat. Always target the minimum component set.
2. **No `x86_64_v3`.** This is a broad-compatibility baseline (diverges from dakota).
   Do not re-add the v3 micro-arch option.
3. **Don't duplicate upstream.** If a tool already ships an official, maintained
   CNCF/upstream distroless image (e.g. `kubectl`), consume that — do not rebuild
   it here. This is a contributor guideline, not the repo's headline; the headline
   is "distroless patterns for FSDK".
4. **Distroless means no shell.** The bash binary lives in the FSDK `runtime`
   domain, not the `shells` domain, so `compose exclude: shells` does NOT remove it.
   The SLIM recipe `rm`s it explicitly. Keep `just verify` green.

## Build / test commands (verified)

BuildStream runs inside the FSDK `bst2` container via the `just bst` wrapper —
so you only need `podman` and [`just`](https://github.com/casey/just) to run BuildStream.

For `just build` and `just verify`, check that `python3 --version` reports
Python 3.12 or newer before installing the pinned dependencies below.
The pinned `rpds-py` requires at least Python 3.12. The same `python3` must
be able to import `pyyaml` and `jsonschema` to read the image catalog.
Install the same versions as CI:

```
python3 -m pip install --user --require-hashes --only-binary=:all: -r .github/requirements/verify.txt
```

That is the exact line all four CI install steps run, and the file carries the
full transitive closure with wheel hashes, one backslash-continued `--hash=`
line each (Renovate's `pip_requirements` manager skips a requirement whose
hashes share its line). Renovate regenerates the hashes when it bumps a
version; a bump that adds or drops a transitive dependency needs the manual
procedure in [docs/skills/ci-tooling/SKILL.md](docs/skills/ci-tooling/SKILL.md)
("Regenerating `.github/requirements` hashes").

All builds run in GitHub Actions or locally in the container wrapper via podman.

```
just validate   # resolve the element graph (no build)
just build      # build + load ghcr.io/projectbluefin/base:build
just verify     # per-image contract: gates + smoke test
just tags       # show FSDK-derived tags
```

`just verify` is the contract. All gates must pass before merge.

## Versioning

The version axis is the **FSDK release**, parsed from the pinned junction ref in
`elements/freedesktop-sdk.bst`: `:26.08` (FSDK minor line — the most rolling
tag published; there is deliberately no `:latest`), `:26.08beta.3` (point
release or pre-release, immutable). Every image self-declares its base via
`io.projectbluefin.fsdk.version` and `io.projectbluefin.fsdk.ref` labels. Follow
the FSDK lifecycle — see [docs/skills/bump-fsdk-version.md](docs/skills/bump-fsdk-version.md).

## Custom Builds and Caching

When you clone or fork this repository, you can configure your own custom builds and maintain them in GitHub Actions.

1. **GNOME and FSDK Pull-Caches:** BuildStream is pre-configured in `project.conf` to pull from public, read-only cache servers. This is enabled automatically for all local and CI/CD builds, preventing the need to compile freedesktop-sdk components from scratch.
2. **Custom Target Registry:** The GHA workflow (`.github/workflows/build.yml`) publishes OCI images to `ghcr.io/${{ github.repository_owner }}/<image>` dynamically. Ensure the target repository's GHA workflow has "Read and write permissions" enabled.
3. **Custom Push Cache Configuration:** To push compiled artifacts to your own cache server or speed up builds in GitHub Actions, see the setup instructions in **[docs/skills/custom-builds-and-caching.md](docs/skills/custom-builds-and-caching.md)**.

## The self-improvement loop

Every session produces two outputs:

1. **The work** — the element, fix, or image.
2. **The learning** — what a future agent needs to know, written into `docs/skills/`.

Output 1 without Output 2 leaves the project no smarter. Before handoff, update or
add the relevant skill file. See [docs/skills/skill-improvement.md](docs/skills/skill-improvement.md).

## Agent skills

### Issue tracker

GitHub Issues on `projectbluefin/fsdk-containers`, via the `gh` CLI.
See [docs/agents/issue-tracker.md](docs/agents/issue-tracker.md).

### Triage labels and Prow commands

Follows the org Prow workflow and configuration from `projectbluefin/.project`.
Humans triage with `/triage accepted`, review with `/lgtm`, and approve with
`/approve`. See [docs/agents/triage-labels.md](docs/agents/triage-labels.md) and
[`label-workflow`](https://github.com/projectbluefin/common/blob/main/docs/skills/label-workflow.md).

### Domain docs

Single-context: `CONTEXT.md` + `docs/adr/` at the repo root, created lazily by
`/domain-modeling`. See [docs/agents/domain.md](docs/agents/domain.md).
