# CI Tooling — Workflow Structure

Detail referenced from [`../SKILL.md`](../SKILL.md). Read the skill first.

## Workflow Structure

`build.yml` is a thin orchestrator; the two artifact classes live in their
own reusable workflows so a failure in one never blocks or obscures the
other in the Actions UI:

| File | Called by | Purpose |
|---|---|---|
| `build.yml` | GitHub triggers | `validate` + the pull-request build gate (`changed-targets`, `pr-build-oci`, `pr-build-printing`, `pr-guest-contract`, `pr-build-vm-guest`, `pr-builds`), `matrix` (resolves the OCI image list once), fans out one `oci-images.yml` call per image, calls `vm-guest.yml`, then a `summary` job |
| `oci-images.yml` | `build.yml` via `workflow_call`, `image` input | `build` + `manifest` jobs for exactly one OCI distroless image |
| `vm-guest.yml` | `build.yml` via `workflow_call` | `guest-contract` job gating a `build` job (matrix arch) for the podman-vm guest disk lane |
| `printing-base.yml` | push to `main`, nightly, dispatch (never `pull_request`) | builds `printing/base.bst` per arch from a clean cache and publishes its artifact closure as the signed `printing-base-devel` CAS bundle ([printing-base.md](../../printing-base.md)) |
| `printing-runtime-layer.yml` | push to `main`, nightly, dispatch (never `pull_request`) | builds, publishes, and signs the shared `printing-runtime-layer` OCI base ([printing-base.md](../../printing-base.md)) |
| `.github/actions/apt-update` | `build.yml`, `vm-guest.yml`, `brew-nspawn.yml`, `printing-base.yml`, `printing-runtime-layer.yml`, and `.github/actions/vm-boot-test` | composite action: refresh Ubuntu package lists, retrying up to five times with 30 seconds between attempts |
| `.github/actions/vm-boot-test` | `vm-guest.yml` and `build.yml` | composite action: install QEMU + UEFI firmware for one arch and run `tests/vm-boot.sh`, so the PR gate cannot drift from the release check |
| `.github/actions/bst-cache-config` | `oci-images.yml`, `vm-guest.yml`, and `brew-nspawn.yml` | composite action: when `CASD_CLIENT_CERT`/`CASD_CLIENT_KEY` are set, adds `cache.projectbluefin.io:11002` via `BST_FLAGS=--config`; push only on main push/dispatch/schedule, else pull; no-op without them; excluded from PR jobs to keep mTLS key off PR runners (see SKILL.md "Slow elements, main-run concurrency, and the shared cache") |
| `.github/actions/seed-printing-base` | printer application repos (consumers), pinned by full SHA | composite action: cosign-verifies the signed `printing-base-devel` bundle for one arch and seeds the consumer's BuildStream cache with `fsdk-containers.bst:printing/base.bst` (consumer contract rule 4); never fails the job, warns and falls back to a local build ([printing-base.md](../../printing-base.md)) |

Supporting workflows, none of which touch publication:

| File | Trigger | Purpose |
|---|---|---|
| `actionlint.yml` | every PR and merge group; filtered push to `main` | lints and audits the pipeline itself |
| `validate-renovate.yml` | PR/push touching `renovate.json` | thin caller into `projectbluefin/actions` |
| `scorecard.yml` | weekly, push to `main`, branch-protection changes | OpenSSF Scorecard into code scanning |
| `vulnerability-scan.yml` | weekly, dispatch | Grype over the **published SPDX SBOM**, not the rootfs (see below) |
| `ghcr-cleanup.yml` | weekly, dispatch | prunes untagged manifests for this repo's packages only, keeps the newest 5 tagged `printing-base-devel` bundles per arch, deletes `printing-runtime-layer` run-/test- tags older than 14 days (key tags are kept), and removes bare `:latest` tags (dry-run on schedule; real delete only via `workflow_dispatch` with `dry_run` unchecked) |
| `ci-alert.yml` | completed `Build images`, `Printing base bundle` or `Printing runtime layer` push or schedule run on `main` | on failure reopens that workflow's CI alert issue listing `failure`/`cancelled`/`timed_out` jobs (excluding `skipped` jobs); ignores runs cancelled before any job started; on success closes the same issue (only if the green run is current `main` HEAD) with a link to the run |
| `auto-update-fsdk.yml` | nightly, dispatch | FSDK bump branch + PR + verification dispatch |
| `image-catalog.yml` | every PR and merge group; filtered push to `main` | the generation gate: proves the committed `elements/oci/*.bst` are what `catalog/<name>.yaml` generates, and runs the `test_catalog*`/`test_generated*`/`test_verify_contract*`/`test_slim*`, `test_printing_base_bundle*` and `test_printing_runtime_layer*` suites. The only workflow that runs the Python tests |
| `skill-catalog.yml` | every PR and merge group; filtered push to `main` | proves `docs/skills/index.json`/`index.md` match the skills' front matter, and enforces the 500-line hard cap on a skill file |
| `refresh-bst-refs.yml` | `pull_request` touching `elements/**/*.bst` | runs `bst source track` for a version bump Renovate cannot resolve a `ref:` for, and pushes the recomputed refs back onto the PR branch. The only workflow here that writes to a branch |
| `brew-nspawn.yml` | relevant brew/shared-input PRs, weekly, dispatch | PR source/seed behavioral tests and native artifact inspection; native x86_64/aarch64 `just verify-brew-boot` (both formats and offline user scopes) weekly/on demand |
| `prow.yml` | `issues`, `issue_comment`, `pull_request_target`, `pull_request_review`, `check_suite`, four-hour reconciliation at minute 17, Sunday 03:17 UTC label sync, dispatch, repository-config push | Prow slash commands (`/kind`, `/area`, `/hold`, `/lgtm`, `/approve`, `/triage`, `/priority`), reviewers/approvers from `OWNERS`, and label sync; `lgtm` on events, `sweep lgtm` on reconciliation |
| `release.yml` | completed successful `Build images` push on `main`, dispatch | publishes a GitHub Release (`v<fsdk_version>`) with multi-lane inventory of OCI containers, shared runtime layers, machine images, and sysexts, component version diffs, grouped `git-cliff` changelog, and `release-manifest.json` |

The four-hour merge backstop trades lower scheduled runner use for up to four
hours of reconciliation delay, plus GitHub scheduling delays. Weekly label
sync is separate; manual dispatch and repository-config pushes still sync labels.

For the zizmor audit, fix findings where possible; otherwise place a reason
above an inline `# zizmor: ignore[rule]` at the finding. Never use line-number
or whole-file exceptions: edits can shift the former and the latter hide new
findings. Run with `--no-config` to check inline exceptions independently.

The one shared exception is a first-party `projectbluefin/actions` pin such as
`find-alert-issue` or `validate-renovate.yml`. That repository advances its
managed `v1` tag on every merge, so the tag is ahead of the pin until Renovate's
next digest update and `ref-version-mismatch` fires on an otherwise correct pin.
Keep the full SHA and `# v1`, add `# zizmor: ignore[ref-version-mismatch]` on the
same line, and state the reason in a comment above it. Every such pin carries
the exception, so a `v1` move never reddens an unrelated PR.

Both tables above are a gated inventory, not a summary.
`tests/test_catalog_ci_inventory.py` fails if a file in
`.github/workflows/` or a composite action in `.github/actions/` is not named
here, and fails if this document names a workflow file that no longer exists.
Adding a workflow means adding its row in the same change.

| Job | Trigger | Purpose |
|---|---|---|
| `validate` (`build.yml`) | `pull_request` only | `bst show` element graph resolution, no build |
| `changed-targets` (`build.yml`) | `pull_request` and `merge_group` | `just changed-targets` against the merge base: which OCI images, printing targets, and/or the VM guest this PR can break |
| `pr-build-oci` (`build.yml`) | `pull_request`, affected images only | build + `just verify` per affected image per architecture. No login, push, sign, or attest step exists in this job |
| `pr-build-printing` (`build.yml`) | `pull_request`, when printing is affected | build `oci/printing-runtime-layer.bst` (`printing/base.bst`, `pappl`, `pappl-retrofit`, `slim-printing` gate), `printing/foomatic-db.bst`, and `printing/mutool.bst`, plus offline runtime smoke tests per architecture. No login, push, sign, or OIDC permissions |
| `pr-guest-contract` (`build.yml`) | `pull_request`, when the VM guest is affected | `just podman-vm-check`: unit tests for `donate-clanker-bootstrap.py` plus `tests/podman-vm-contract.sh`'s pin/shape assertions. No VM, no BuildStream |
| `pr-build-vm-guest` (`build.yml`) | `pull_request`, when the VM guest is affected | build, checksum, and QEMU boot-test the guest disk. No release upload exists in this job |
| `matrix` (`build.yml`) | not on `pull_request` | reads `elements/targets.json` (`just image-matrix`) once and optionally narrows it to a validated manual-dispatch image |
| `oci-images` (`build.yml`) | after `matrix` | matrix-calls `oci-images.yml` once per selected image |
| `build` (`oci-images.yml`) | called for `push`/`workflow_dispatch`/`repository_dispatch` | matrix per architecture (x86_64 + aarch64) for that one image: build + verify + tag-push |
| `manifest` (`oci-images.yml`) | after that image's `build` matrix on `push`/`workflow_dispatch` | assemble and push the image's multi-arch manifest, sign, attach SBOM, publish GitHub provenance attestation |
| `publish-smoke` (`oci-images.yml`) | after `manifest` succeeds | native-runner pull of each architecture tag, OCI-config smoke execution, manifest signature verification, and SBOM referrer discovery |
| `build` (`vm-guest.yml`) | called for `push`/`workflow_dispatch`/`repository_dispatch`, after `guest-contract` | matrix arch (x86_64 + aarch64): builds the `podman-vm-efi.bst` VM guest disk, converts it to QCOW2, checksums both, generates an SPDX SBOM, boot-tests the disk under plain QEMU (`tests/vm-boot.sh`, both architectures), then (only `push`/`workflow_dispatch`) publishes the zstd-compressed disks (`.raw.zst`, `.qcow2.zst`) + checksum sidecars + SBOM as GitHub Release assets and attests them |
| `summary` (`build.yml`) | `always()`, not on `pull_request` | queries the Jobs API for the run and renders a target/status/duration table to the step summary |

Cold x86_64 builds of `node` and `review-runtime` share the expensive Node
compile. Their OCI build jobs allow 330 minutes, below GitHub's six-hour
limit; other image/architecture jobs retain 180 minutes.

The **canonical manifest** for the OCI image lane is `elements/targets.json`
(`oci_images` list). Adding a package means adding one entry there —
`build.yml`'s `matrix` job reads it directly, and `just image-list`/
`image-matrix`/`validate`/`sbom`/`sboms` all derive their image lists from it.
Nothing else hand-maintains a copy of the image list.

`repository_dispatch` (used by the automated FSDK bump PR check) is
**verification-only**: it checks out the payload branch and runs both native
architecture builds plus `just verify`, but it must not log in, push per-arch
images, assemble manifests, sign, or publish attestations. This prevents
unreviewed bump branches from moving minor production tags. The
same caution applies to the VM guest's publish step: it only runs on
`push`/`workflow_dispatch`, never `repository_dispatch`.

### Main build alerts

`ci-alert.yml` listens for completed `Build images`, `Printing base bundle` and
`Printing runtime layer` push or schedule runs on `main`.
Failure, cancellation, or timeout opens or reopens the canonical
`[CI] NAME failed on main` issue for the workflow named NAME, except that a run cancelled before
any job started (replaced by a newer push) is ignored. It fetches every jobs
API page to count all jobs and records only `failure`, `cancelled`, and
`timed_out` job links — never `skipped`. GitHub's Jobs and Check Runs APIs
report `conclusion: "skipped"` with `steps: []` and null `output` fields
alike whether a job's own `if:` excluded it (such as PR-only `verify` in
`printing-runtime-layer.yml` or the six PR-gate jobs in `build.yml` on every
`main` run) or an upstream `needs:` failed, and any failed/cancelled/timed-out
run already has at least one root-cause job with one of those three
conclusions. A failed jobs lookup prevents any issue mutation.
On success it closes the same issue (if open) with a
comment linking the green run, but only when the run's `head_sha` is still
the current `main` HEAD — a re-run or late finish of an older commit must
not close an alert a newer commit raised. The guard reads `/commits/main`
with `contents: read` and leaves the alert open if the `head_sha` differs; if
the `/commits/main` lookup itself fails the step fails and the `ci-alert` run
goes red, so check that run when an alert unexpectedly stays open. Recovery
comments use the run's `html_url`; the `workflow_run` payload has no
`head_url`. Keep the concurrency group:
without it, simultaneous failed runs can each observe no open issue and create
duplicates. It searches all issue states and reapplies the `kind/bug` and
`priority/critical-urgent` labels whenever it reopens the issue.

The canonical alert lookup delegates to
`projectbluefin/actions/actions/find-alert-issue` (pinned by full commit SHA
with `# v1`), which paginates the repository Issues API with `state=all` and
matches both the full title and the creator (`github-actions[bot]`) exactly,
excluding pull requests and issues opened by other accounts. Do not take the
first title-search result or match on title alone: search is fuzzy and an
outsider can open a same-titled issue to shadow or block alerting. API errors
or multiple exact matches created by the trusted account fail the workflow
before any issue mutation; only a successful empty lookup permits creating a
new alert.

`gh api` rejects combining `--slurp` with `--jq` or `--template`. Pipe the raw
`--paginate --slurp` JSON into external `jq -r` under `set -euo pipefail` so
even a later-page API failure after partial output prevents issue mutation.
Exercise the actual read-only lookup with the installed CLI as well as fixtures;
a fake CLI must not silently accept combinations the real CLI rejects.

### Per-image OCI fan-out

`build.yml` resolves `oci_images` only once, then uses a GitHub Actions matrix
to call `oci-images.yml` independently for each image. The reusable workflow
accepts one image name, so its `manifest` job waits only for that image's two
architecture legs. Never pass the whole target list into a reusable workflow
whose manifest job has `needs: build`: that makes every image's publication
wait for the slowest or failed unrelated matrix leg.
The caller explicitly passes the optional `CASD_CLIENT_KEY`,
`ARTIFACT_HUB_KEY_ID`, and `ARTIFACT_HUB_KEY_SECRET` secrets declared by the
reusable workflow; it does not inherit all repository secrets.

Manual `workflow_dispatch` exposes an optional `image` text input. An empty
value builds the whole canonical manifest; a non-empty value is validated
against `elements/targets.json` before it is fanned out. Targeted runs use a
separate parent concurrency group, while `oci-images.yml` serializes only
conflicting publication for the same ref and image. This lets distinct targets
run at the same time without racing their tags.

When a reusable workflow job needs a repository/image string at the **job**
`env:` level, compose it directly from contexts allowed there (for example
`github`, `inputs`, `matrix`, `needs`, `vars`). Do **not** reference
`${{ env.* }}` inside `jobs.<job_id>.env`: GitHub validates that key before
runner startup, and an invalid context there can prevent the caller workflow
from instantiating any jobs at all.

BuildStream's shared artifact and source pull caches in `project.conf` are the
CI cache layer for this fan-out. They are available to every native runner as
soon as it starts; a GitHub Actions local cache cannot provide artifacts to
sibling matrix jobs until the producing job finishes. Use a private remote CAS
for shared push caching, not a monolithic local cache, when public pull caches
are insufficient.

Source-verified against GitHub Actions: [Using a matrix strategy with a
reusable workflow](https://docs.github.com/en/actions/how-tos/reuse-automations/reuse-workflows#using-a-matrix-strategy-with-a-reusable-workflow)
and [Control concurrency of workflows and
jobs](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency).

`brew-nspawn` (raw EROFS machine + compatible rootfs tar) is verified by
`.github/workflows/brew-nspawn.yml`: behavioral unit tests and native artifact
inspection for relevant PRs, plus two-architecture artifact and offline boot
checks weekly/on demand. Its paths filter covers brew sources, the base stack,
junctions, plugins, includes, patches, verification scripts/tests, project
configuration, Justfile, and workflow; unrelated OCI-only edits skip it.
Artifact inspection does not need a systemd host; the boot check requires
systemd/root. See [nspawn-machine-image](../../nspawn-machine-image.md) for filter
maintenance. `podman-vm` (bootable VM disk) is
deliberately excluded from the OCI publishing matrix — see
[vm-podman-guest](../../vm-podman-guest/SKILL.md) for the VM guest's own build/test/publish
pipeline.

### The pull-request build gate

`just validate` only resolves the element graph. For a long time that was the
*only* thing a PR ran, so a PR could be green in 45 seconds while the merge
commit turned `main` red — which is exactly what happened, on push after push,
because the two failures (a `tar` ownership error in `lab-runner/just.bst` and
a QEMU TCG assertion on the aarch64 boot test) only existed in jobs that never
ran before merge.

Building all seven images on two architectures per PR is not viable, so the
gate is scoped by path ownership declared in `elements/targets.json`:

| Key | Meaning |
|---|---|
| `image_paths` | prefixes each image owns; touching one selects that image |
| `shared_paths` | project-wide files (`project.conf`, `include/`, the FSDK junction, `Justfile`, workflows) — these select `canary_image` instead of all seven |
| `canary_image` | the image every other image is carved from (`base`) |
| `printing_paths` | selects the shared printing runtime layer + opt-in printing stacks build and smoke test |
| `vm_guest_paths` | selects the VM guest build + boot test |

`just changed-targets BASE HEAD` resolves them against the **merge base** and
prints `{"oci_images":[...],"printing":bool,"vm_guest":bool}`. Run it locally to predict what a
branch will build. Add a new image's paths there in the same commit that adds
it to `oci_images`, or its PRs will silently build nothing.

**The PR jobs deliberately do not call `oci-images.yml` or `vm-guest.yml`.**
They are separate jobs with `permissions: contents: read` and no login, tag,
push, sign, attest, or release step anywhere in them. Gating publication with
an `if:` inside a shared job means one edit away from a fork PR publishing to
GHCR; gating it by *not having the code path* does not. Keep it that way.

### Test-gate coverage counts `run: just <recipe>`

`tests/test_catalog_gate_coverage.py` proves every `tests/test_*.py` is really
executed somewhere. A workflow reaches the Python suite in two ways and both
count: spelling the `unittest discover` invocation itself, as
`image-catalog.yml` and `skill-catalog.yml` do, or `run: just <recipe>` and
letting the recipe spell it, as `pr-guest-contract` does with
`just podman-vm-check`. Recipe names are resolved against the `Justfile`
transitively across recipe dependencies, so adding a `run: just` step is a
legitimate way to close a coverage hole — not only a literal discovery step.

That model reads workflow *text* and does not evaluate a job's `if:`, so a
recipe invoked only from a conditional job still scores as covered. Close that
gap in `elements/targets.json` rather than in the model: `vm_guest_paths` lists
`tests/test_donate_clanker_bootstrap.py` itself, because `pr-guest-contract` is
the only job that runs it and that job is skipped unless `vm_guest` is
selected. A new test module reachable only from a path-gated job needs the same
entry, and `test_vm_guest_paths_select_every_module_its_job_runs` fails if it
is missing.

### Automation tokens — everything that writes uses Mergeraptor

Neither a push nor a PR made with the default `GITHUB_TOKEN` triggers another
workflow. That is not a style point: Renovate ran with `github.token` while
`renovate.json` asked for non-major action bumps to be auto-merged, so bumps
could merge with **no checks having run at all**, and the nightly FSDK bump
branch was pushed the same way.

The FSDK bump branch push, its PR, and its `repository_dispatch` mint a
Mergeraptor installation token. Renovate runs org-wide from
`projectbluefin/renovate-config` with the Mergeraptor app. Mergeraptor is an
org-level GitHub App whose permissions are already
granted, so this is a reuse of the existing `MERGERAPTOR_APP_ID` /
`MERGERAPTOR_PRIVATE_KEY` secrets: **never request a PAT, a new secret, or new
permissions for this.** Workflows that write only through that token drop their
own `permissions:` to `contents: read`.

That token mint is **repo-scoped and fork-hostile**: with no `owner:` input the
action calls `GET /repos/{owner}/{repo}/installation`, which 404s on a fork
(`Not Found - get-a-repository-installation-for-the-authenticated-app`) even
when the app is installed org-wide and already writing to that same repo. The
fix in a fork is `owner: ${{ github.repository_owner }}` **alone** — adding
`repositories:` alongside it puts the action back on the per-repository
endpoint. See [../SKILL.md](../SKILL.md)
("Forked repositories — pass `owner:` or the mint 404s") and #331.

Push with the token explicitly, because `persist-credentials: false` is now the
default for every checkout. Authenticate with an
`http.https://github.com/.extraheader` — the same mechanism `actions/checkout`
uses — so the token never appears in a URL. **Never embed the token in the
push URL** (`https://x-access-token:${GH_TOKEN}@github.com/...`): the URL form
leaks into git's error messages, `GIT_TRACE`/`GIT_CURL_VERBOSE` output, and the
config of any clone made with it.

```bash
BASIC=$(echo -n "x-access-token:${GH_TOKEN}" | base64 -w0)
echo "::add-mask::${BASIC}"
git -c http.https://github.com/.extraheader="AUTHORIZATION: basic ${BASIC}" \
  push --force "https://github.com/${REPOSITORY}.git" \
  "HEAD:refs/heads/${BRANCH}"
```

Two details in that snippet are load-bearing. `base64 -w0`: GNU `base64` wraps
at 76 columns, and a token long enough to cross that boundary puts a newline
mid-header that command substitution does not strip. The `::add-mask::`:
GitHub's log masking knows the raw token but not its base64 encoding, so if git
ever prints the resolved config the header value leaks unmasked — mask it the
way `actions/checkout` does with `core.setSecret()`.

Renovate runs org-wide from `projectbluefin/renovate-config` and reads this
repo's `renovate.json`. Do not add a second local runner: it would compete
for the same dependency update branches.

`platformAutomerge` is disabled in `renovate.json`: GitHub's auto-merge queue
needs branch protection this repo does not have, so Renovate merges on its own
check results. Major updates keep `automerge: false`.

The publishing workflows are the exception to that. `build.yml`,
`oci-images.yml`, `vm-guest.yml`, `printing-base.yml` and
`printing-runtime-layer.yml` are the publication paths, so updates to them get
the `publishing-workflows-` branch prefix and `automerge: false`. Renovate
opens them as a PR of their own and never merges them itself — its own merge
would skip the hold these files carry. The hive's pin-only exception merges a
pin-only update; anything else, a major included, waits for a person.

### Scanning a distroless image

Do not add a rootfs vulnerability scanner. There is no RPM or dpkg database in
these images, so Grype/Trivy against the image ref report one package or none
(docs/skills/signing-and-sbom.md). `vulnerability-scan.yml` instead resolves
the manifest-list digest with `skopeo`, finds the SPDX referrer that the
publish pipeline attached with `oras discover --format json` (`.referrers[]`,
not `.manifests[]`), pulls it, and scans that. It reports; it never gates — a
CVE in an FSDK component is fixed by bumping FSDK, not by failing this repo.

### In-manifest but not yet published

A target belongs in `elements/targets.json` from the day its catalog record and
elements land, not from its first publish — that is what makes the PR gate and
`just changed-targets` see it at all. So there is always a window in which a
target is canonical but GHCR has nothing under its name, and the two scheduled
workflows must absorb it rather than fail:

- `ghcr-cleanup.yml` filters the candidate list to packages GHCR actually has
  before handing it to `dataaxiom/ghcr-cleanup-action`, whose lookup 404s the
  whole run otherwise. To distinguish a brand-new unpublished package from a
  token scope/visibility regression (both return HTTP 404), it probes the
  versions endpoint of one known-published canary package — the one named by
  `canary_image` in `elements/targets.json` — once before the loop
  (projectbluefin/fsdk-containers#306). That probe failing means *either* the
  token cannot read this org's packages *or* the canary itself is unpublished;
  both are treated the same way, as a hard failure that prunes nothing.
  An all-unpublished manifest yields an empty list, and the
  `if: steps.packages.outputs.list != ''` guard makes that a clean no-op.
- `vulnerability-scan.yml` treats skopeo's `manifest unknown` exactly like "no
  SBOM referrer": warn, set `found=false`, and skip the downstream steps.

Both skips are **narrow on purpose, and the narrowness is the hard part.**
Absorbing "not published yet" must never widen into absorbing "could not
tell". A blanket `2>/dev/null … || true`, or a classifier that matches only on
message text, converts an expired credential, a registry 5xx, a rate limit or a
scoped-token 403 into a green job that pruned nothing and scanned nothing —
week after week, under a warning that names the wrong cause. Require **both**
a non-zero exit status *and* the specific diagnostic string, and fail the step
on every other error:

```bash
ERR="$(mktemp)"
set +e
INSPECT="$(skopeo inspect --no-tags "docker://${REF}" 2>"${ERR}")"
RC=$?
set -e
if [[ "${RC}" -ne 0 ]]; then
  if grep -qi 'manifest unknown' "${ERR}"; then
    echo "::warning::image ${REF} is not published yet (manifest unknown) -- nothing to scan"
    echo "found=false" >> "$GITHUB_OUTPUT"
    exit 0
  fi
  echo "::error::skopeo inspect failed for ${REF}: $(cat "${ERR}")"
  exit 1
fi
```

Load-bearing details:

- **`jq -r '.Digest'` prints the literal string `null`** when the key is
  absent, which `[[ -z … ]]` does not catch; `${REGISTRY}/${IMAGE}@null` then
  reaches `oras discover`. Always use `.Digest // empty`.
- **`gh api` needs a credential in scope.** `actions/checkout` runs with
  `persist-credentials: false`, and a token on a later `uses:` step is not in
  the environment of a `run:` step, so the step needs its own
  `env: GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}`.

`bash -n` cannot catch any of this: it is a parser, not an evaluator, and no
`set -e` interaction is visible to it. Prove a classifier by extracting the
step's `run:` block from the YAML and executing it against stub binaries on
`PATH` that reproduce each failure mode — the benign one, and at least one
that must *not* be absorbed.

### Repository settings that make the gate real (admin, not in git)

Branch protection on `main` (verify: `gh api
repos/projectbluefin/fsdk-containers/branches/main/protection`):

- Required status checks: **`validate` and `changed-targets` only** — the PR
  build jobs (`pr-build-oci`/`pr-build-vm-guest`) are *not* required (they are
  path-scoped and would wedge PRs that skip them), so a red gate job does not
  block the merge button. Read the full rollup before merging.
- **Strict mode**: the head branch must be up to date with `main`, so every
  merge invalidates the remaining queue — update-branch → checks → merge,
  serially. There is no merge queue and repo-level auto-merge is off.
- **`enforce_admins` is on**: `--admin` does not bypass anything.
- Reviews: 0 approvals required, but a changes-requested review from a writer
  blocks merging, and approvals dismiss stale on new pushes.
- Squash merges only; force pushes disabled on `main`.

Merge-time gotchas observed in practice:

- Right after `PUT /pulls/N/update-branch` the PR's check rollup still shows
  the *old* head's results for ~a minute — require green twice ~30s apart
  before merging.
- Some branches (forks, bot pushes) land their workflow runs in
  `action_required` — visible as zero check runs on the head commit — until a
  maintainer approves them (`POST /actions/runs/<id>/approve`;
  `gh run approve` prompts interactively, the API does not).
- A push to a PR branch occasionally produces **zero** workflow runs (event
  dropped, no error). Verify with
  `gh api repos/.../actions/runs?head_sha=<sha>` and retrigger with an empty
  commit or a close/reopen.
- A draft PR fails merge with "Pull Request is still a draft" even when every
  check is green — `gh pr ready` first.
- A stacked PR (base is another PR's branch, not `main`) merges *into that
  branch*, collapsing the stack — check `baseRefName` before assuming a merge
  landed on `main`, and verify with `git log origin/main`.
- After resolving conflicts in a Justfile recipe, `just --summary` is not
  enough — it does not parse recipe bodies. Extract the recipe, substitute
  `{{...}}` placeholders, and `bash -n` it; a dropped `fi` ships red.

### Point-release tag immutability

FSDK point-release tags (e.g. `:25.08.13`) are immutable once published.
Existing point-release tags are skipped; a new point-release manifest is signed
and attested before its point tag becomes visible.

The manifest job only runs after both required architectures (`x86_64` and
`aarch64`) have successfully built and published their staging images. It
requires both references before it can publish any tag, including an immutable
point release; a partial manifest is not a valid release. Do not add
`always()` to this job: it overrides GitHub Actions' default `needs: build`
success dependency and can promote a partial matrix. Publication signs and
attests the manifest by digest before exposing the immutable point tag.

The `podman-vm` release assets follow the same immutability shape one level
up: there is no rolling equivalent at all (GitHub Release assets
are inherently tied to their tag), and `just publish-podman-vm` publishes
an architecture's asset set as an all-or-nothing transaction with preflight
size checks, cleanup of partial/orphaned sets, immutability skipping for complete
sets, rollback on failure, and post-verification. An aggregate `verify-release`
job enforces that both architectures publish their complete asset sets.
See [vm-podman-guest](../../vm-podman-guest/SKILL.md).

Set `fail-fast: false` on image and architecture matrices to prevent a single
container build failure from canceling unrelated container builds.
