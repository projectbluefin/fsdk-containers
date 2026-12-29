---
name: ci-tooling
version: "1.9"
last_updated: 2026-12-11
id: ci-tooling
one_line_purpose: Write and debug the GitHub Actions workflows that build and publish images.
entry_point: docs/skills/ci-tooling/SKILL.md
category: ci-ops
mcp_compliance_level: partial
optimization_status: draft
status: active
dependencies: []
tags: [ci, github-actions, workflows, publishing, scaling, attestation]
description: "CI workflow conventions for fsdk-containers. Use when writing or editing .github/workflows/*.yml, debugging a failing build job, adding a new CI step, or checking a change against the org-wide CI job budget."
metadata:
  type: reference
---

# CI Tooling

## When to Use

- Writing a new workflow or job
- Adding a new action dependency
- Debugging a CI failure in the build, verify, or manifest job
- Adding images to the catalog, or changing how many jobs a run fans out into

## When NOT to Use

- Debugging a BST build failure (see `bump-fsdk-version.md`)
- Debugging `just verify` gate logic (see `verify-distroless/SKILL.md`)

## Org Conventions

### Reviewing and merging workflow changes

Keep onboarding changes separate from test-gate or documentation cleanup; a
workflow migration must not implicitly remove existing build or smoke coverage.
For Prow, follow the shared [label workflow](https://github.com/projectbluefin/common/blob/main/docs/skills/label-workflow.md).

Before each merge, read the live branch protection and rulesets. Strict required
checks can make an otherwise green PR stale after another PR merges, and updating
its branch can dismiss approvals. Update against the current base, observe the
new head's required checks and applicable runtime verification, then obtain a
fresh independent approval. Pin the merge to the reviewed head SHA; do not use
an administrator bypass to work around stale checks or missing approval.

A green, approved workflow PR can still fail to merge when the OAuth credential
lacks `workflow` scope. Read the API error rather than treating the CLI's generic
policy message as a CI failure. Obtain explicitly authorized workflow-capable
credentials or merge through GitHub's UI; do not bypass repository protections.

### Merge queue checks and publication

`merge_group` runs `validate` and `changed-targets`, using the queue's `base_sha`
for both diff consumers. PR builds stay PR-only; publishing jobs allow only push
and dispatch events. Keep the queue's temporary `github.ref` in the concurrency
group. See GitHub's [merge_group reference](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#merge_group).

`PR builds` aggregates changed-target selection and the PR-only build jobs into
one stable check. It accepts skipped builds but fails on failed or cancelled
dependencies; on merge groups the builds are skipped, so the PR run is the
actual build gate. A maintainer must configure this check as required. Printing
is gated via `pr-build-printing`; the separate brew nspawn workflow is excluded.

### Prow reviewer-request failures are not build failures

If `prow / prow` fails with `could not request reviewers` and HTTP 422
(`Reviews may only be requested from collaborators`), inspect the failed run
before changing application code. Prow's blunderbuss reviewer selection can
choose an OWNERS candidate who lacks collaborator access. The pinned action
requests reviewers on `opened` and `ready_for_review`, not `synchronize`, so a
later green run does not prove the access mismatch has been repaired.

`OWNERS` is generated from `projectbluefin/.project`'s `maintainers.yaml`, and
Prow reads ownership from the base branch. Do not edit generated OWNERS on a
feature branch, disable Prow, or remove approval requirements to clear this
error. Ask an organization maintainer to reconcile the source roster with
repository access, then have an eligible reviewer review the PR normally.
Use `gh pr checks` to distinguish the latest check result from an older failed
run; a new head must still pass its own applicable checks.

### Action pins — always use SHA, never mutable tags

Pin every `uses:` line to a full commit SHA and use its exact release tag in the
version comment. A moving major tag can stop resolving to the pin and fail the audit.

```yaml
# correct
- uses: actions/create-github-app-token@64ab729a6294000f5aa4a4bc0b73d1f32bc45510 # v3.3.0

# wrong — mutable tag, supply-chain risk
- uses: taiki-e/install-action@v2
```

The exception is a first-party `projectbluefin/actions` `v1` pin, which keeps
its full SHA and adds an inline `ref-version-mismatch` suppression with the
reason above it: see [workflow-structure.md](references/workflow-structure.md).

Copy pins from [the workflows](../../../.github/workflows/), not these examples; refresh the examples when a pin changes.

### Installing `just` — taiki-e/install-action, not snap/cargo/apt

Install `just` with `taiki-e/install-action` at its pinned SHA
(`with: tool: just`), never snap, cargo, or apt.

### `sudo` scope

Use rootless podman in build and verify jobs wherever possible. Only use `sudo
podman` when the step genuinely requires root (e.g. BST artifact cache access).
Do not mix `sudo podman` and plain `podman` within the same job — pick one
based on what the runner supports and stay consistent.

The `sudo_cmd` Just variable auto-detects at recipe startup:

```just
sudo_cmd := if `podman info >/dev/null 2>&1 && echo 1 || echo 0` == "1" { "" } else { "sudo" }
```

### Personal Access Tokens (PAT) Ban & Mergeraptor Bot
Personal Access Tokens (PATs) are strictly banned in this organization. To perform cross-repository operations, trigger other workflows, or write back to branches, always generate a GitHub App installation token using the **Mergeraptor** app:

```yaml
- name: Get mergeraptor token
  id: app-token
  uses: actions/create-github-app-token@bcd2ba49218906704ab6c1aa796996da409d3eb1 # v3
  with:
    app-id: ${{ secrets.MERGERAPTOR_APP_ID }}
    private-key: ${{ secrets.MERGERAPTOR_PRIVATE_KEY }}
    # Name only what the following steps do with the token. Without any
    # permission-* input the token carries the installation's full set.
    permission-contents: write
```

Use the form above in this repo and in every non-fork repo: the action
resolves the installation through `GET /repos/{owner}/{repo}/installation`, so
the token is scoped to the calling repository alone. Repository scope is only
half of it: always add the `permission-*` inputs for what the job actually
does (`permission-contents: write` to push a branch or send a
`repository_dispatch`, `permission-pull-requests: write` to open or comment on
a PR). The `Audit GitHub Actions` check (zizmor, `github-app` audit) fails a
mint with no `permission-*` input.

Never name the app key in a job that runs PR code, even in a later step: see
[workflow-structure.md](references/workflow-structure.md#never-name-the-app-key-in-a-job-that-runs-pr-code).

#### Forked repositories — pass `owner:` or the mint 404s

In a **fork**, that same resolution returns
`Not Found - get-a-repository-installation-for-the-authenticated-app` and the
step dies — `actions/create-github-app-token` retries only 5xx and network
errors, so a 404 fails on the first attempt.

The **app is not missing**: `mergeraptor[bot]` is already opening Renovate PRs
in those repos, and `projectbluefin/renovate-config` mints successfully against
them because it passes `owner:`. What fails is the per-repository lookup —
GitHub resolves it through the fork's upstream network (`OpenPrinting/*`, where
this app is not installed), which the owner-level lookup never consults. It
took down `update-base.yml` in all four projectbluefin printer-app forks
(hplip, gutenprint, ghostscript, ps) — #331. **Check for a fork before
escalating to an org admin**; there is usually nothing for them to fix.

Pass `owner:` **instead of** `repositories:`:

```yaml
- name: Mint mergeraptor token
  id: app-token
  uses: actions/create-github-app-token@bcd2ba49218906704ab6c1aa796996da409d3eb1 # v3.2.0
  with:
    app-id: ${{ secrets.MERGERAPTOR_APP_ID }}
    private-key: ${{ secrets.MERGERAPTOR_PRIVATE_KEY }}
    owner: ${{ github.repository_owner }}
    # `owner:` widens the token to every repo in the installation, so take
    # back with permission-* what the job does not need.
    permission-contents: write
    permission-pull-requests: write
```

`owner:` alone switches the action to
`GET /users/{username}/installation` (works for orgs), which is the only path
that resolves in a fork. **`owner:` + `repositories:` does not help**: with
both set the action is back on the per-repository endpoint, so it 404s the
same way. `owner:` alone returns a token for the whole installation —
`permission-*` inputs are what keep it from being a blank cheque.
`projectbluefin/renovate-config` uses this form and writes into the forks
successfully.

### Atomic BuildStream source updates

`renovate.json` has one `custom.regex` manager driven by `# renovate:
datasource=... depName=...` annotations in `.bst` files and the Justfile. For
`git_repo` sources the annotation sits on `track:` (e.g. `buildah.bst`:
`datasource=github-tags depName=containers/buildah`); Renovate bumps the tag,
then `refresh-bst-refs.yml` re-runs `bst source track` on the PR branch to
write the matching commit `ref:` — neither tool does both halves alone. See
`track-upstream-versions.md` for the full contract.

Archive and remote binary sources pin a sha256 `ref:` refreshed by the same
workflow. Do not restore the old generic regex manager: a release version
alone cannot identify or verify the exact archive artifact.

### Regenerating `.github/requirements` hashes

On pull requests and merge groups, required `Build images / validate` installs
each `.github/requirements/*.txt` into a fresh target to expose stale hashes.
Other jobs install `.github/requirements/verify.txt` as follows:

```yaml
run: python3 -m pip install --user --require-hashes --only-binary=:all: -r .github/requirements/verify.txt
```

`--only-binary=:all:` is not decoration. If a requirement lists only its sdist
hash, pip picks the sdist — the one link whose hash is allowed — and builds it,
and build isolation then downloads ~11 unpinned, unhashed build backends
(hatchling, setuptools-scm, trove-classifiers, ...) that execute arbitrary code
inside `oci-images.yml`'s verify job, which holds `packages: write`,
`attestations: write` and `id-token: write`. So every requirement carries its
**wheel** hash, and the flag makes an sdist fallback impossible even if a wheel
hash is ever dropped.

Renovate's `pip_requirements` manager (enabled in `renovate.json` for
`.github/requirements/*.txt`) regenerates hashes with `hashin` on a version bump.
A bump that adds or drops a transitive dependency still needs the manual
procedure below (whole closure must be hashed). Renovate's automerge setting does
not stop the hive merging trusted-bot PRs; do not rely on review as gate.

1. Re-resolve the transitive closure in a throwaway venv. A bump can add or
   drop a dependency and `--require-hashes` needs the *whole* closure:

   ```console
   $ python3 -m venv /tmp/reqgen
   $ /tmp/reqgen/bin/pip install -q "pyyaml==<new>" "jsonschema==<new>"
   $ /tmp/reqgen/bin/pip freeze
   ```

2. Emit one block per requirement from the PyPI JSON API, each `--hash=` on its
   own ` \`-continued line (Renovate skips a requirement whose hashes share its
   line, #581). Keep `py3-none-any` + `manylinux` wheels + sdist only: runners
   are glibc `ubuntu-24.04`/`-arm`, so musllinux/macOS/Windows are excluded.

   ```console
   $ python3 - <<'EOF'
   import json, urllib.request
   PINS = [("pyyaml", "6.0.3"), ("jsonschema", "4.26.0")]  # from pip freeze
   for pkg, ver in PINS:
       urls = json.load(urllib.request.urlopen(
           f"https://pypi.org/pypi/{pkg}/{ver}/json"))["urls"]
       hashes = [u["digests"]["sha256"] for u in urls
                 if u["filename"].endswith(("-none-any.whl", ".tar.gz"))
                 or "manylinux" in u["filename"]]
       print(" \\\n".join([f"{pkg}=={ver}", *(f"    --hash=sha256:{h}" for h in hashes)]))
   EOF
   ```

3. Prove the result resolves to wheels only:

   ```console
   $ /tmp/reqgen/bin/pip download --no-deps --require-hashes --only-binary=:all: \
       -r .github/requirements/verify.txt -d /tmp/reqcheck
   $ ls /tmp/reqcheck   # every entry must be a .whl, never a .tar.gz
   ```

Do not hand-patch one hash out of the Renovate diff. Regenerate the whole block:
a version bump changes every per-platform wheel hash, not just one.

### Triggering Workflows (Pushes vs. Repository Dispatch)
Pushes made with the default `GITHUB_TOKEN` do **not** trigger other GitHub Actions workflows. To trigger downstream workflows or standard build runs from an automated update:
1. Push updates to an automated branch (e.g. `auto/update-fsdk`) and create a Pull Request using the Mergeraptor token.
2. Trigger the build workflow via a `repository_dispatch` event (e.g. `fsdk-updated`) using the Mergeraptor token as the authorization token.
3. Configure the build workflow's checkout step to accept a custom branch ref passed via `client_payload`:
   ```yaml
   - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683 # v4.2.2
     with:
       ref: ${{ github.event.client_payload.ref || github.sha }}
   ```

### One publish run, one commit

`build.yml` passes `github.sha`, never `github.ref`, to checkouts and to
`oci-images.yml`. A branch name resolves when each job starts, so a merge during
a long build would give the SBOM job different source than the build jobs. The
`oci-images.yml` concurrency group stays keyed on the branch so that two commits
cannot publish one image at once. Because a re-run keeps its old commit, the
`manifest` job refuses to publish on a re-run once `main` has moved; start a new
`build.yml` run instead.

### The CI job budget — 60 concurrent jobs, org-wide

**The constraint is concurrency, not the 256-job matrix limit.** This trips people up because
the matrix limit is the documented number everyone quotes.

| Limit | Value | Raisable? |
|---|---|---|
| Job matrix | 256 jobs / workflow run | No |
| **Concurrent jobs, Team plan** | **60, shared across the whole org** | Yes, support ticket |
| Job execution time (GH-hosted) | 6 hours | No |
| Unique reusable workflows / top-level file | 50 (nesting 10 deep) | — |

`projectbluefin` is on the **Team** plan, so all 60 concurrent job slots are shared by every
repository in the org — not 60 per repo, and not 60 per workflow.

**Each OCI image costs 5 jobs**: `build` x2 arch, `manifest` x1, `publish-smoke` x2 arch. With
~2 jobs of non-OCI overhead per run (`matrix`, `summary`), a full catalog run
saturates the org at roughly **11 images**:

```
(60 - 2 overhead) / 5 jobs per image ≈ 11 images
```

Failure here does not look like a failure. Jobs **queue** rather than error, so the symptom is
every other repo in the org waiting behind a catalog build, with nothing pointing at the cause.
Watch the job count, not just the red X.

Most images build in 1-4 minutes against a 180-minute job timeout; the
exceptions are the uncached elements in "Slow elements, main-run concurrency,
and the shared cache" below. Fan-out is mostly scheduling overhead.

Today the `matrix` job resolves `oci_images` from `elements/targets.json` and
the build fans out **one reusable call per image** — adding image N+1 changes
no workflow file. The agreed remedy (#127) if the budget binds is **sharding**:
matrix entries become batches of ~10 images, giving `jobs = 5 x ceil(N / 10)`.
Re-derive the batch size when any single image's build exceeds ~18 minutes.

When batching a loop over images, **do not `set -e` out of the loop.** Collect per-image
results, print one line per image, and exit non-zero at the end — otherwise one bad image hides
the other nine behind a single click.

### Slow elements, main-run concurrency, and the shared cache

`project.conf`'s remotes are pull-only and anything no remote serves is
compiled from scratch in every run. Measured (runs 37962030576, 37401968758, 37245550972):

| Element | Job | x86_64 | aarch64 |
|---|---|---|---|
| `node/node.bst` | `node` (measured on retired `review-runtime`) | 97-127 min | 86 min |

`build.yml` never cancels a run: cancelling on each push used to kill the ~2h
`node.bst` leg before it finished. `printing-base.yml` cancels only on non-main
refs (`ci.yml` cancels superseded PRs; `oci-images.yml` inherits the caller).

**Opt-in artifact push.** `.github/actions/bst-cache-config` (a port of
projectbluefin/dakota's `generate-bst-ci-config`) runs before non-PR BuildStream
jobs (`oci-images.yml` and `brew-nspawn.yml`). Pull-request jobs do not invoke it;
they pull anonymously via `project.conf` over port 11001 so the mTLS private
key is never materialised on PR branches. `printing-base.yml` is also excluded
(it builds a clean-cache bundle). When the repository variable `CASD_CLIENT_CERT`
and secret `CASD_CLIENT_KEY` are both set it writes `.casd/buildstream.conf` and
exports `BST_FLAGS=--config /src/.casd/buildstream.conf`, which the `just bst`
wrapper forwards. That adds `https://cache.projectbluefin.io:11002` (mTLS) as a
global artifact and source remote — `push: true` only for `push`/`workflow_dispatch`/`schedule`
on `refs/heads/main`, pull-only everywhere else (`repository_dispatch`, other refs).
Global remotes add to project remotes, so junctioned FSDK elements (`linux.bst`)
are covered too. Without both values — forks,
or before provisioning — the action is a no-op and CI behaves as before.
`project.conf` stays pull-only: anonymous pulls use port 11001 of the same
CAS.

Provisioning is a human step (needs repo admin; the key cannot be read back
from dakota):

```console
$ gh variable get CASD_CLIENT_CERT -R projectbluefin/dakota \
    | gh variable set CASD_CLIENT_CERT -R projectbluefin/fsdk-containers
$ gh secret set CASD_CLIENT_KEY -R projectbluefin/fsdk-containers < client.key
```

`client.key` is the private key matching that certificate, held by whoever
administers `cache.projectbluefin.io` (it is the one dakota uses). A different
certificate must first be added to the CAS's trusted client list.

### Debugging a failed job — check for artifacts before concluding "no logs"

`gh run view --log` / `--log-failed` show only what a step printed to stdout. Anything a job
uploads with `actions/upload-artifact` — captured serial consoles, core dumps, test output — is
**not in the logs** and must be downloaded separately:

```console
$ gh run view <run-id> --json jobs --jq '.jobs[] | select(.conclusion=="failure") | .name'
$ gh run download <run-id> -n <artifact-name>
```

This is not hypothetical. #110 (`podman-vm` guest fails its boot test under FSDK 26.08) sat
undiagnosed for ~12 hours with `main` red, recorded as *"CI logs for this job could not be
retrieved [...] without the captured serial console there was nothing to diagnose from"* — while
`vm-guest.yml` had been uploading `vm-boot-serial-<arch>` on every single failure. The whole
diagnosis was one `gh run download` away.

**Before writing "cannot reproduce" or "no logs available", list the run's artifacts.** If a job
captures diagnostic state on failure, say so in the failure message itself so the next person
does not have to know the artifact exists:

```console
FAIL: guest did not reach its ready point within 300s
      (serial console uploaded as artifact 'vm-boot-serial-x86_64')
```

### Transient `gnome-build-meta` fetch timeouts — retry `bst source fetch`

A `just build`/`just verify` matrix leg can fail with:

```
failed to fetch: HTTPSConnectionPool(host='gitlab.gnome.org', port=443): Read timed out. (read timeout=30.0)
```

This is a transient network blip while fetching the `gnome-build-meta`
junction, not a code or config bug (#336). **`--network-retries` does not fix
this**, even though `just bst` forwards it ahead of the subcommand: BuildStream
only retries a job when the underlying error is raised with `temporary=True`,
and the `gnome-build-meta` junction uses the `git_repo` source plugin
(`buildstream-plugins-community`), whose `_git_utils.py` raises fetch failures
(including this read timeout) as `SourceError` with the default
`temporary=False`. So passing the flag builds without ever actually retrying
the failure. `printing-base-bundle` keeps `--network-retries 5` for temporary
errors, and wraps its whole `bst build` in `scripts/retry-backoff.sh` (5 attempts, 15/30/60/120s; reruns reuse its cache).

Retry the *fetch* from the outside instead, then build once — the way
`ps-printer-app`'s `fetch` recipe does. For a single-shot build leg, do **not**
wrap `bst build` in the retry loop: that also retries deterministic failures
(compile error, bad ref, stale patch), rebuilding the failing element up to
five times and risking the 180-minute job timeout before the leg reports red.

```just
for attempt in 1 2 3 4 5; do
    if just bst source fetch gnome-build-meta.bst; then
        break
    fi
    echo "bst source fetch failed (attempt ${attempt}/5)" >&2
    if [[ "$attempt" -eq 5 ]]; then exit 1; fi
    sleep 15
done
just bst build "oci/{{image_name}}.bst"
```

If `validate` or `verify` show the same intermittent failure, retry the fetch externally rather than using `--network-retries`.

## Common Rationalizations

| Rationalization | Reality |
|---|---|
| "It's just a minor version tag, supply-chain risk is low." | One compromised tag push owns every repo using it. Pin to SHA. |
| "I'll check what SHA other repos use later." | Check now — it's one `gh api` call and takes 10 seconds. |
| "`just validate` passes, the PR is fine." | Graph resolution is not a build. Every red `main` push in this repo's history was green at PR time for exactly this reason. |
| "Building on PRs is too expensive." | Building *everything* is. The gate builds only what the diff can break, and a shared-path change builds one canary. |
| "We're nowhere near the 256-job matrix limit." | 256 is the wrong number. 60 concurrent jobs, shared org-wide, binds ~23x earlier — at ~11 images. |
| "Adding one image only costs one job." | It costs **five**: build x2, manifest, publish-smoke x2. |
| "CI is slow, so shrink the build." | Measure first. The full catalog builds in 40 min/arch; the cost is job scheduling, not compilation. |
| "The build didn't fail, so we're within limits." | Exceeding concurrency queues jobs, it doesn't fail them. The damage lands on other repos in the org. |
| "The publish step is skipped on PRs anyway." | An `if:` is one careless edit from being wrong. PR jobs have no publish code path at all. |
| "GITHUB_TOKEN is fine for the bot's push." | It cannot trigger workflows, so the resulting PR carries no checks — and Renovate was set to auto-merge those. |
| "Mergeraptor needs new permissions for that." | It is an org-level app; the permissions and secrets already exist. Reuse them. |
| "The mint 404s, so an org admin must grant the app access to this repo." | Check whether the repo is a fork first. In a fork the app already has access and `mergeraptor[bot]` is probably already opening PRs there — the failing thing is the per-repository *lookup*. Pass `owner:` (above) before escalating to an admin. |
| "The logs are empty, so there is nothing to diagnose." | Check `gh run download`. Artifacts are not in the logs, and #110 stalled 12 hours on exactly this. |
| "`--require-hashes` already locks the install down." | Only against the artifacts you hashed. An sdist-only hash makes pip *build* the package, pulling ~11 unpinned build backends into a `packages: write` job. Hash the wheel and pass `--only-binary=:all:`. |

## Red Flags

- Any `uses:` line with a mutable ref (`@v2`, `@main`, `@latest`)
- `sudo podman` in one job and plain `podman` in another job doing the same operation
- A new action not already pinned in `.github/workflows/` — check upstream first and resolve the release tag to its commit SHA yourself
- A publish, sign, or release step reachable from a `pull_request` event
- An automated push, PR, or dispatch using `secrets.GITHUB_TOKEN` instead of a Mergeraptor token
- A `secrets.*` reference in a job that also runs code from a PR branch, even in a later step
- A `create-github-app-token` step in a **forked** repo with no `owner:` — the mint 404s on the per-repository installation lookup, and 404 is not retried
- A new image added to `oci_images` without a matching `image_paths` entry — its PRs would build nothing
- A change that multiplies jobs per image — check it against the 60-job org-wide budget first
- A loop over images that runs under `set -e` — the first failure masks every image after it
- `actions/attest` with `push-to-registry: true` given anything but one subject
- A documented `gh attestation verify` command with no `--signer-workflow`/`--signer-repo`
- `actions/checkout` without `persist-credentials: false` in a job that does not push
- A rootfs vulnerability scanner pointed at a distroless image ref
- A `pip install` of `.github/requirements/*.txt` without `--require-hashes --only-binary=:all:`
- A requirement in `.github/requirements/*.txt` whose only hash is its `.tar.gz`
- A CI-input path missing from a filtered workflow's `paths:` — the change it guards may run nothing
- A Justfile recipe that splices an `env()`/`--set`-overridable value into shell as `"{{var}}"` — just substitutes text before bash parses it, so a value containing `"` injects commands past any validation. Export the variable and use `"${var}"` (see `_check-bst2-image`)

## Verification

Workflow regression tests must match a discovery pattern in `ci.yml`
(`image-catalog`) and the Justfile (for example, `test_catalog*.py`); `test_catalog_gate_coverage.py`
rejects modules that no gate discovers.

- [ ] Every `uses:` line has a full 40-char SHA and its exact release tag in the comment, or, for a first-party `projectbluefin/actions` `v1` pin, the inline `ref-version-mismatch` exception explained in [workflow-structure.md](references/workflow-structure.md)
- [ ] Required checks run on every PR and `merge_group`; do not path-filter PRs.
  Keep filtered `push` triggers where appropriate. See [GitHub's merge group event](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#merge_group).
- [ ] `actionlint` passes (`actionlint` locally, or the `actionlint` workflow)
- [ ] `Audit GitHub Actions` (zizmor) passes in CI, or run `zizmor --min-severity=medium --min-confidence=medium .` locally and with `--no-config`: fix findings or document an inline exception; never pin exceptions to lines or whole files.
- [ ] `just verify` passes locally (or in CI) after workflow changes
- [ ] `just changed-targets <base> HEAD` selects the targets you expect
- [ ] No new secret name: automation writes go through Mergeraptor
- [ ] `pip download --no-deps --require-hashes --only-binary=:all: -r .github/requirements/verify.txt -d <tmp>` yields only `.whl` files

### GitHub artifact attestations

The manifest job uses SHA-pinned `actions/attest` with `contents: read`,
`packages: write`, `attestations: write`, `id-token: write`; the subject is the
fully-qualified repo name plus resolved multi-arch digest, pushed to the
registry. For the gotchas that constrain CI authoring — mandatory
`--signer-repo` on verify (reusable-workflow signer), `push-to-registry`'s
single-subject limit vs. the `subject-checksums` escape hatch, and the VM
disk's `subject-path` pattern — see
[signing-and-sbom.md](../signing-and-sbom.md). The single-subject limit is why
any batching of the publish path must loop `oras`/`cosign` in shell instead
(see the job budget above).

## Reference material

- [`references/retrying-registry-publishing.md`](references/retrying-registry-publishing.md) — Retry transient errors while publishing shared registry artifacts.
- [`references/workflow-structure.md`](references/workflow-structure.md) — CI Tooling — Workflow Structure
- [`references/build-and-manifest-notes.md`](references/build-and-manifest-notes.md) — CI Tooling — Build-time Deps and Manifest Annotations
