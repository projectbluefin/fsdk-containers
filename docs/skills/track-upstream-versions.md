---
name: track-upstream-versions
version: "1.0"
last_updated: 2026-10-28
id: track-upstream-versions
one_line_purpose: Keep every non-FSDK upstream package pinned at its latest release automatically.
entry_point: docs/skills/track-upstream-versions.md
category: ci-ops
mcp_compliance_level: partial
optimization_status: draft
status: active
dependencies: []
tags: [renovate, versioning, buildstream, dependencies]
description: "Keep every non-FSDK upstream package current automatically. Use when adding software to an image, or when a pin has drifted behind upstream."
metadata:
  type: runbook
  context7-sources:
    - /websites/renovatebot
    - /apache/buildstream
    - /casey/just
---
# Track Upstream Versions

## The rule

Every non-FSDK package used by a published target is pinned in a BuildStream element,
and its pin is discovered by Renovate and refreshed automatically (one known gap: the
`bst2` builder image — see the end of this doc).

FSDK itself is not covered here — its junction is tracked by
`.github/workflows/auto-update-fsdk.yml`. See [bump-fsdk-version.md](bump-fsdk-version.md).

## Why this needs two mechanisms

A BuildStream pin is always a **pair**: a human-readable version and an integrity `ref:`.

```yaml
variables:
  # renovate: datasource=github-releases depName=casey/just
  just_version: 1.58.0          # <- Renovate updates this
sources:
  - kind: remote
    url: "https://github.com/casey/just/releases/download/%{just_version}/..."
    ref: 4a5cc2f53e6f...        # <- Renovate CANNOT compute this
```

Renovate discovers versions but cannot compute a sha256 of a tarball it never downloads.
`bst source track` computes refs but cannot discover a new version behind a variable-built
URL. **Neither tool can do this alone**, so we run both:

| Step | Tool | Does |
|---|---|---|
| 1. Discover | Renovate custom manager | Bumps the version, opens a PR |
| 2. Refresh | `.github/workflows/refresh-bst-refs.yml` | Runs `bst source track` on the changed elements, pushes the corrected `ref:` back onto the PR branch |
| 3. Prove | `ci.yml` (`pr-build-oci` job) | `just verify` must pass before merge |

For `kind: git_repo` sources, `bst source track` resolves `track:` to a commit, so step 2
covers those too.

## When the refresh workflow is skipped (manual repair)

`refresh-bst-refs.yml` only acts when its job gate matches the PR author. If the gate
drifts from reality, the job reports **skipped** and the Renovate PR keeps a stale `ref:`,
failing CI with:

```
FAILURE ... File downloaded from <url> has sha256sum '<actual>', not '<pinned>'!
```

Known instance: Renovate here authenticates through the Mergeraptor GitHub App, so its PRs
are authored by `mergeraptor[bot]` while the workflow originally gated on `renovate[bot]`
— every run silently skipped until the gate was fixed (#158). If a renovate PR's refresh
job shows "skipped", re-check the gate against the *current* PR author first:

The general lesson: when a workflow gates on `github.event.pull_request.user.login`
(or any bot identity), verify it against the token/app that *actually opens* the PR, and
re-check after changing how a bot authenticates — the job "skipped" cleanly with no error,
so this went unnoticed for multiple bump cycles.

```
gh run list --workflow=refresh-bst-refs.yml --limit 20   # "skipped" on the renovate PR = gate miss
```

For `kind: git_repo` sources a stale `ref:` does **not** fail the fetch — the old
commit still exists, so the build silently compiles the previous release while the
element claims the new one. The first symptom can be a compile error far from the
cause: #234 tracked buildah v1.45.0 while pinning v1.44.1's commit, which surfaced
only when FSDK 26.08.0's Go 1.27 could not build the older vendored grpc/x/net
pair (`undefined: http2.TrailerPrefix`). Verify the pair against the live tag:

```
git ls-remote --tags https://github.com/<org>/<repo> "refs/tags/<track>^{}"
```

`tests/test_catalog_tracked_refs.py` (wired into `just catalog-check`) automates that check
for the exact-tag `git_repo` sources feeding the published OCI images.

Manual repair is exactly what `bst source track` does for `tar`/`remote` sources (it
downloads the URL and writes back the sha256 — see `/apache/buildstream`
`DownloadableFileSource.track`), so either works:

```
# Option A: compute the digest of the artefact at the BUMPED url and hand-edit ref:
curl -sL <url> | sha256sum

# Option B: on a checkout of the renovate branch (rewrites the file in
# BuildStream's canonical YAML style — expect whole-file reflow):
just track <element>
```

Then `just validate` and, to prove the fetch end-to-end, `just bst source fetch <element>`.

Two shortcuts worth knowing:

- The CI failure log prints the **actual** digest (`has sha256sum '<actual>'`); it is
  trustworthy, but recompute it yourself anyway — that check is the supply-chain
  guarantee, not a formality.
- When several Renovate PRs are stuck on the same drift, landing one PR on main that
  applies the bumps **with** correct refs makes the Renovate PRs obsolete; Renovate
  autocloses them on its next run. That is usually less churn than force-pushing fixes
  onto each bot branch.

## Multi-arch sources: tracking and ref parity

Multi-arch binary sources (`kubectl`, `argo`, `just`, etc.) use `(?)` conditionals with
`arch == "x86_64"` and `arch == "aarch64"`. A plain `bst source track` on an x86_64 runner
only evaluates the active architecture and leaves the other stale.

To prevent this:
- `.github/workflows/refresh-bst-refs.yml` tracks on x86_64 first, then classifies the
  changed elements: only those carrying an `arch` conditional get a second
  `just bst -o arch aarch64 source track` pass. Arch-independent sources (`go_module`,
  plain `git_repo`) resolve the same ref for every arch, so one pass is enough. Ref
  parity is verified before committing.
- The PR gate runs `scripts/check_multiarch_refs.py` (`just check-refs`) to fail fast if
  exactly one architecture's ref was updated. Its git plumbing and both CI invocation
  modes are covered by `tests/test_catalog_multiarch_refs_cli.py`, which drives `main()`
  over throwaway git repositories.
- For local manual updates, run `just track <element>`; it applies the same
  classify-then-retrack logic, so arch-conditional elements get both arches.

## Adding a new upstream package

Put the version in a **variable**, annotate it, and build the URL from it. Never hardcode a
version into a `url:` — a literal URL is invisible to Renovate, and that is exactly how
`qemu` silently fell three major versions behind.

```yaml
variables:
  # renovate: datasource=github-releases depName=<org>/<repo>
  <tool>_version: 1.2.3
sources:
  - kind: tar
    url: https://example.org/<tool>-%{<tool>_version}.tar.gz
    ref: <sha256>
```

The annotation is read by the single `customManagers` regex in `renovate.json`, which
matches any `# renovate:` comment on the line **before** the pinned value. It works in
`.bst` files and in the `Justfile`.

Unreachable experiments in `SPIKE_ELEMENTS` in `tests/test_catalog_element_reachability.py`
are excluded individually by `renovate.json`'s `ignorePaths`. The catalog gate requires
the two lists to match: when an element graduates, remove its exact path from both lists
so Renovate resumes tracking it. Do not exclude entire directories; a directory can
contain both published and experimental elements. That same test suite also enforces that
every published element's version variable under `variables:` carries a matching
`# renovate:` annotation, so a graduated spike cannot silently stay un-tracked.

Supported keys: `datasource` (required), `depName` (required), `versioning`, `extractVersion`.

### Choosing a datasource

| Upstream publishes | Use |
|---|---|
| GitHub releases | `datasource=github-releases depName=org/repo` |
| GitHub tags only | `datasource=github-tags depName=org/repo` |
| GitLab tags | `datasource=gitlab-tags depName=group/repo` |
| PyPI | `datasource=pypi depName=package` |
| A download index only | a `customDatasources` entry with `format: html` in `renovate.json`, then `datasource=custom.<name>` (see `qemu-downloads`, `postgresql-downloads`) |

When the tag is not a bare version, strip it with `extractVersion`:

```yaml
# renovate: datasource=github-tags depName=nginx/nginx extractVersion=^release-(?<version>.+)$
nginx_version: 1.29.8
```

When a major upgrade requires manual migration (such as PostgreSQL's on-disk data format),
scope `extractVersion` to the active major line (for example
`extractVersion=^v(?<version>18\.[0-9]+)/?$`) and quote two-part versions in YAML so
values like `"18.10"` are not parsed as floats.

A two-part version such as `"16.0"` is not valid semver, which is the default here, so
Renovate skips the pin without an error. Add `versioning=loose` to its annotation.

Do not repeat the version or sha256 in a comment (a spike header, a "pinned at"
note). The bump pipeline above rewrites only the annotated value and the `ref:`; a
copied version in prose goes stale on the next bump. Point at the variable instead.

### Getting the initial ref

```
just bst source track <element>          # writes the ref for you
```

Beware: `bst source track` rewrites the file in BuildStream's canonical YAML style, which
reflows indentation across the whole element. For a hand-edit, compute the hash directly
instead — `ref:` for `tar`/`remote` sources is a plain sha256 of the downloaded file:

```
curl -sL <url> | sha256sum
```

## Verifying your annotation actually matches

An annotation that the regex does not match is worse than none — it looks tracked and never
fires. Check it:

```
python3 - <<'PY'
import re, json, glob
cfg = json.load(open('renovate.json'))
rx = re.compile(cfg['customManagers'][0]['matchStrings'][0].replace('(?<', '(?P<'))
files = sorted(glob.glob('elements/**/*.bst', recursive=True)) + ['Justfile']
n = 0
for f in files:
    for m in rx.finditer(open(f).read()):
        n += 1
        print(f, m.groupdict()['depName'], m.groupdict()['currentValue'])
print('matched', n, 'of', sum(open(f).read().count('# renovate:') for f in files))
PY
```

The matched count **must** equal the annotation count. Then validate the config itself:

```
npx --yes --package renovate -- renovate-config-validator renovate.json
```

## Why these are never automerged

`renovate.json` sets `automerge: false` for the `custom.regex` manager. A version bump here
changes the contents of a shipped image: the ref must be refreshed, the build must succeed,
and `just verify` (gates + smoke test) must pass. GitHub Actions bumps are
automerged; upstream software is not.

## Known gap

`bst2_image` in `just/bst.just` is pinned by digest (`:tag@sha256:...`); the commit-SHA
tag (`.../bst2:64eb0b49...`) is kept only for readability. A `BST2_IMAGE` environment
override is allowed for builder testing, but `_check-bst2-image` rejects it unless it also
ends in an immutable `@sha256:<64 lowercase hex>` digest. Renovate cannot order SHA
tags, so the reference is **not** tracked automatically. When bumping the tag by hand,
refresh the digest alongside it. Keep the pin and wrapper together so changes to
this file select both the base canary and the printing PR build:

```bash
skopeo inspect --format '{{.Digest}}' docker://registry.gitlab.com/freedesktop-sdk/infrastructure/freedesktop-sdk-docker-images/bst2:<new-tag>
```
