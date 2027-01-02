---
name: signing-and-sbom
version: "1.3"
last_updated: 2026-10-26
id: signing-and-sbom
one_line_purpose: Sign published images and attach SPDX SBOMs as OCI referrers.
entry_point: docs/skills/signing-and-sbom.md
category: ci-ops
mcp_compliance_level: partial
optimization_status: draft
status: active
dependencies: []
tags: [signing, sbom, cosign, supply-chain]
description: "Guides supply chain security implementation for fsdk-containers, focusing on BuildStream-native SBOM generation (via buildstream-sbom) and keyless image/SBOM signing with Sigstore Cosign."
metadata:
  type: runbook
---

# Supply Chain Security: Keyless Signing and SBOMs

Use this skill when auditing, debugging, or extending fsdk-containers' supply chain security, specifically image signing, SBOM generation, or ORAS attachment/verification pipelines.

## Context: Why Standard Scanners Fail
Since `fsdk-containers` OCI images are strictly distroless with no package manager databases (no RPM or dpkg database present in the rootfs), standard post-build scanners like Syft or Trivy cannot accurately map the packages. They will report 0 or 1 package.
To produce authoritative, high-integrity SBOMs, we generate them directly from BuildStream's build-graph using `buildstream-sbom`. This captures all 500+ package definitions, point-release versions, and patch levels from upstream freedesktop-sdk metadata.

FSDK provenance (`io.projectbluefin.fsdk.version` / `io.projectbluefin.fsdk.ref`) is encoded into the SBOM's `creationInfo.creators` at generation time (`just sbom`/`just sboms` in the Justfile, both of which delegate to the single private `_sbom-run` pipeline that owns the `buildstream-sbom` pin, the creators and the provenance assertion), so the signed SBOM evidences which FSDK release and junction ref it was carved from -- matching the image labels without relying on mutable OCI labels alone (#128).

The FSDK version/ref travel into the bst2 container as `-e FSDK_VERSION` / `-e FSDK_REF` environment variables, never as Just `{{...}}` interpolation inside the single-quoted `bash -c` script of that `--privileged` run: the values come from the junction `ref:` line of `elements/freedesktop-sdk.bst`, which update automation rewrites.

Do not revert these `--spdx-creator` lines back to graph-only output. `oci-images.yml` verifies only that an `application/vnd.spdx+json` referrer exists, never its `creationInfo.creators`, and `just sbom` is unreachable from pull-request jobs -- so two gates cover the drop instead: `_sbom-run` `jq -e`-asserts every SBOM it writes before the signing job can publish it, and `tests/test_catalog_sbom_provenance.py` ratchets the flags, the assertion, the env-var passing, the single generator pin, and that `sbom`/`sboms` delegate rather than fork the pipeline, at pull-request time.

---

## Signing and SBOM Architecture

The pipeline consists of three phases:

```
[Build & Verify] ──> [Assemble Manifests] ──> [Sign Manifest] ──> [Attach SBOM] ──> [Sign SBOM] ──> [Provenance Attestation]
```

1. **SBOM Generation:** Runs `just sbom <image>` locally or in CI. This runs `buildstream-sbom` inside the cached `bst2` builder container and writes `<image>.spdx.json`.
2. **Keyless Signing:** Uses Sigstore Cosign in keyless mode (OIDC via GitHub Actions as the issuer with `id-token: write` permissions).
3. **GitHub Provenance & In-Toto SBOM Attestation:** Uses `actions/attest` with the resolved multi-arch digest and `push-to-registry: true` for both SLSA build provenance and in-toto SPDX SBOM attestation (`sbom-path`); independently verifiable with `gh attestation verify`.
4. **ORAS Attachment:** Binds the SPDX SBOM to the published OCI multi-arch manifest list as a referrer.
5. **Referrer Signing:** Signs the attached SBOM OCI artifact, ensuring the entire graph (image + metadata) is cryptographically bound and verifiable.

The shared `printing-runtime-layer` base layer likewise promotes OCI/FSDK labels to index annotations, attaches `actions/attest` SLSA provenance, and tags its `main` multi-arch index with FSDK version tags alongside `run-<run_id>`.

Each published tag has a distinct index digest because its `ref.name`
annotation names that tag. Sign and attach a signed SBOM and a separate
registry attestation to each newly published digest. Already-published point
tags remain immutable and are not retroactively signed. The scheduled scan
defaults to the rolling first tag, not the last (point-release) tag.

---

## Local Verification Runbook

To generate and inspect a BuildStream-native SBOM locally:

```bash
# 1. Generate the SBOM for an image (e.g. base)
just sbom base

# 2. Check JSON validity and package counts
jq '.packages | length' base.spdx.json

# 3. Check for specific FSDK components (e.g. glibc, openssl)
jq -r '.packages[].name' base.spdx.json | grep -E "glibc|openssl"

# 4. Verify FSDK provenance is attested in the SBOM (not merely a label on the
#    image). The version/ref are encoded as SPDX creators at SBOM generation
#    time (Justfile `sbom`/`sboms`), so the signed SBOM evidences which FSDK
#    release and junction ref it was carved from -- matching the image labels.
jq -r '.creationInfo.creators[] | select(test("io.projectbluefin.fsdk"))' base.spdx.json
```

To verify published OCI artifacts (runner and appliance images) and their signature/attestation:

```bash
# Verify the keyless signature of an image (pin to manifest digest)
cosign verify \
  --certificate-identity-regexp="https://github.com/projectbluefin/fsdk-containers/.github/workflows/" \
  --certificate-oidc-issuer="https://token.actions.githubusercontent.com" \
  ghcr.io/projectbluefin/base:26.08
  # Or with digest: ghcr.io/projectbluefin/base@sha256:<digest>

# Discover and retrieve the attached SPDX SBOM referrer
oras discover ghcr.io/projectbluefin/base:26.08

# Verify GitHub provenance attestation for the OCI image
gh attestation verify oci://ghcr.io/projectbluefin/base:26.08 \
  -R projectbluefin/fsdk-containers \
  --signer-repo projectbluefin/fsdk-containers
```

---

## CI / CD Pipeline Requirements

When modifying `.github/workflows/oci-images.yml` or writing new publish jobs, maintain these strict standards:

### Cosign version

Every `sigstore/cosign-installer` step, in workflows and composite actions,
sets `cosign-release`. Without it the installer picks its own default, which
can lag behind Cosign releases that fix security flaws. Renovate proposes newer
releases. `tests/test_catalog_cosign_version.py` accepts any exact `vX.Y.Z` at
or above its `MINIMUM`, and steps may differ while updates are in flight. Raise
`MINIMUM` when an older release must no longer be used.

### 1. Workflow Permissions
The job performing the signing must explicitly request:
```yaml
permissions:
  contents: read
  packages: write
  attestations: write  # GitHub artifact provenance
  id-token: write      # Fulcio keyless OIDC and attestations
```

### 2. Compatibility Auth File (Blocking Gotcha)
`podman login` writes credentials to podman's container storage, but the `oras` CLI relies on `~/.docker/config.json`. You **must** populate the compat auth file:
```yaml
- name: Log in to ghcr
  run: |
    mkdir -p ~/.docker
    echo "${{ secrets.GITHUB_TOKEN }}" | podman login ghcr.io -u "${{ github.actor }}" --password-stdin
    echo "${{ secrets.GITHUB_TOKEN }}" | podman login ghcr.io -u "${{ github.actor }}" --password-stdin --compat-auth-file ~/.docker/config.json
```

### 3. Signing the Manifest List (Index) Digest (Blocking Gotcha)
Always sign the manifest list/index digest, never the mutable tag. Push the
index by digest, then sign it, attach and sign the SBOM, and attest it before
adding the tag with `oras tag`. Do not resolve the digest from the tag: before
tagging, it is missing or still names the previous index.
```bash
docker buildx imagetools create --dry-run -t "${REPO}:${t}" "${ANNOTATION_ARGS[@]}" "${SOURCES[@]}" > index.json
DIGEST="sha256:$(sha256sum index.json | cut -d' ' -f1)"
oras manifest push --media-type application/vnd.oci.image.index.v1+json "${REPO}@${DIGEST}" index.json
cosign sign -y "${REPO}@${DIGEST}"
```

**Every newly published tag's digest is signed.** Since the per-tag `ref.name`
index annotation landed (2026-08-20, #166), each tag has its own index digest.
Before the fix for #610, only the rolling tag's digest was signed, so some
immutable point-release tags (e.g. `:26.08.0`–`:26.08.4`) remain unsigned.
Tags published before that annotation (`:25.08.13`–`:25.08.15`)
shared the signed index digest and do verify, but the certificate identity is
whichever workflow signed at publication time: `build.yml` before signing moved
into `oci-images.yml` on 2026-08-01 (#32), and `oci-images.yml` after. So
`:25.08.13` and `:25.08.14` verify with the `build.yml` identity, as does
`:25.08.15` for every other image that published it; `lab-runner`'s
`:25.08.15` was published on 2026-08-04 and verifies with the
`oci-images.yml` identity. The README and SECURITY.md state this for consumers.

### 4. Pip Wheel Cache
Always cache the pip wheel for `buildstream-sbom` in CI, pinned to the exact commit hash:
```yaml
- name: Restore pip cache for buildstream-sbom
  uses: actions/cache@2c8a9bd7457de244a408f35966fab2fb45fda9c8 # v6
  with:
    path: ~/.cache/pip
    key: pip-sbom-0706fec3bedf6f73bd9d2fed32c2aed585feef8d
    restore-keys: pip-sbom-
```

### 5. Multi-image SBOM Optimization (Speed + Uniqueness)
To generate SBOMs for multiple images efficiently and correctly in CI:
- **Avoid calling `pip install` inside GHA loops.** Running `pip install` inside a loop for each container spins up the container multiple times and repeats dependency resolution.
- Use `just sboms` (plural) **when one job generates several SBOMs**. Since the
  per-image fan-out (`oci-images.yml` is called once per image), each `manifest`
  job legitimately generates exactly one SBOM with `just sbom <image>`; that is
  one container start per job, not a loop, and the pinned pip cache below covers
  the install. Reach for `sboms` again only if a single job ever needs more than
  one image's SBOM.
- **Enforce Unique SPDX Namespaces.** Ensure each image variant receives a unique SPDX document namespace (as required by the SPDX spec) by appending the image name to the namespace URL: `https://github.com/projectbluefin/fsdk-containers/sbom/${GIT_SHA}/${SPDX_NAME}`.

### 6. The SBOM is the vulnerability-scan input
`vulnerability-scan.yml` consumes what this pipeline publishes: it resolves the
manifest-list digest with `skopeo`, finds the SPDX referrer with `oras discover
--format json` (the referrer list is `.referrers[]`), pulls it, and scans it
with Grype. This is the only way to see system components here, because there is
no RPM or dpkg database. It also means a break in SBOM attachment silently degrades
scanning, so treat a "no SPDX SBOM referrer found" warning as a publish bug,
not a scanner quirk.

The SBOM has one entry per BuildStream element, so it lists nothing compiled into
a prebuilt program. A second Grype pass reads the image by digest
(`registry:` [source](https://github.com/anchore/grype#supported-sources)) and
uploads under `grype-programs-<image>`. Its limits, measured with Grype 0.122.1
on `lab-runner:26.08`:

- A Go binary with no module list in its build info (`virtctl`) is not listed
  at all. An empty result does not clear it.
- Grype drops advisories whose vulnerable symbols are absent from the binary.
  `govulncheck -mode=binary` cannot do that on a stripped binary and reports by
  Go version instead: 47 advisories for `actionlint`, which does not link
  `net/http` or `crypto/tls`, against none from Grype. Compare with care.
- It also matches `curl`, `openssl` and `python` by version string, which can
  repeat SBOM findings and ignores backported fixes.

Grype's SBOM-only SARIF can contain nonempty `locations` arrays whose
`physicalLocation.artifactLocation.uri` is empty. Code Scanning ingestion
requires an artifact location even when the upload action succeeds. The
`Patch SARIF with an artifact location` step must cover both absent/null/empty
location arrays and empty/missing URIs within existing locations. Use the SBOM
path as the fallback while preserving valid URIs, regions, and other metadata.
Keep regression coverage in `tests/test_catalog_vulnerability_scan.py` executing
the workflow's actual shell step, so CI exercises the deployed jq filter.
See jq's [update assignment](https://jqlang.org/manual/v1.7/#update-assignment)
and [alternative operator](https://jqlang.org/manual/v1.7/#alternative-operator)
for the nested update and null fallback semantics.

The same scan matrix includes the published Ghostscript, Gutenprint, HPLIP and
PS printer apps under `ghcr.io/projectbluefin`, independently of `oci_images`.
These consumers always scan `:stable`, the tag they publish, including on manual runs with an FSDK
tag override. Their SBOM signatures must match each consumer's exact
`registry-actions.yml@refs/heads/main` identity; the FSDK workflow identity
remains unchanged for catalog images.
All entries share the Monday schedule, medium cutoff, report-only Grype policy,
and existing warning/skip behavior for unpublished images or missing SBOMs.

Matrix expansion follows GitHub's [matrix include documentation](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/run-job-variations#expanding-or-adding-matrix-configurations).
Consumer signature verification uses Cosign's [certificate identity check](https://docs.sigstore.dev/cosign/verifying/verify/).

### 7. Attestation constraints (blocking gotchas)

- **The signer flag is not optional.** Images are attested from the *reusable*
  workflow `oci-images.yml`, so the reusable workflow is the signer:
  `gh attestation verify oci://IMAGE:TAG -R projectbluefin/fsdk-containers
  --signer-repo projectbluefin/fsdk-containers`. A bare `-R` fails.
- **`push-to-registry: true` takes a single subject.** `actions/attest`
  requires one fully-qualified digest subject, and GHA has no step-level loop.
  The OCI image job has one attestation step per possible tag (at most two);
  both push their own registry referrer. For other jobs handling N images, the
  multi-subject escape hatch is `subject-checksums` with
  `push-to-registry: false` — verification still works (`gh attestation
  verify` fetches via the GitHub API by default); only the
  registry-referrer/`--bundle-from-oci` path is lost.
- **The VM guest disk has no registry**, so it uses `actions/attest` with
  `subject-path` (glob over `.raw`/`.qcow2`/`.raw.zst`/`.qcow2.zst`) and `push-to-registry: false`,
  plus a second call with `sbom-path` for the SPDX file — per arch, matching
  the independent-per-arch publication pattern.
  Consumers verify the downloaded asset file with
  `gh attestation verify <asset-file> -R projectbluefin/fsdk-containers --signer-repo projectbluefin/fsdk-containers`.
  Note that `subject-path` attests both uncompressed and compressed disks, but only
  compressed `.zst` files, checksum sidecars, and SPDX SBOMs are published to GitHub Releases
  because uncompressed disks exceed GitHub's 2 GiB per-asset limit.

