# List available commands
[group('info')]
default:
    @just --list

# -- Configuration ---------------------------------------------------------
export image_name := env("BUILD_IMAGE_NAME", "base")
export image_registry := env("BUILD_IMAGE_REGISTRY", "ghcr.io/projectbluefin")
# The tag the local build/verify/push recipes hand between each other. It is
# never published: keeping it distinct from any registry tag means a local
# working image can never be mistaken for, or accidentally pushed as, a
# released one.
local_tag := "build"

# Same bst2 container image FSDK/dakota CI uses. The tag names the source
# commit for readability, but a tag is mutable on the registry -- the digest
# is the immutable pin podman actually pulls by. When bumping the tag,
# refresh the digest too: skopeo inspect --format '{{.Digest}}' docker://<image>:<tag>
export bst2_image := env("BST2_IMAGE", "registry.gitlab.com/freedesktop-sdk/infrastructure/freedesktop-sdk-docker-images/bst2:64eb0b4930d57a92710822898fb73af6cc1ae35d@sha256:2ca3b449b594e9284bd60f436a4efad1365116b7d3d7129fd08b7a4f459d3561")

_check-bst2-image:
    #!/usr/bin/env bash
    set -euo pipefail
    if [[ ! "${bst2_image}" =~ ^[A-Za-z0-9._/:-]+@sha256:[0-9a-f]{64}$ ]]; then
        echo "ERROR: bst2_image must use an immutable @sha256 digest" >&2
        exit 1
    fi

# OCI metadata (dynamic labels), injected at export time.
export OCI_IMAGE_CREATED := env("OCI_IMAGE_CREATED", "")
export OCI_IMAGE_REVISION := env("OCI_IMAGE_REVISION", "")

# Prefix for podman calls: empty when rootless podman works, "sudo" otherwise.
sudo_cmd := if `podman info >/dev/null 2>&1 && echo 1 || echo 0` == "1" { "" } else { "sudo" }

# FSDK release parsed from the pinned junction ref — the single source of truth
# for image versioning. e.g. "25.08.14", "26.08beta.1", or "26.08.0".
export fsdk_version := `grep -E '^\s*ref:' elements/freedesktop-sdk.bst | head -1 | sed -E 's/.*freedesktop-sdk-//; s/-[0-9]+-g[0-9a-f]+$//'`
# Exact junction commit ref (full ref: value), for provenance.
export fsdk_ref := `grep -E '^\s*ref:' elements/freedesktop-sdk.bst | head -1 | sed -E 's/^\s*ref:\s*//'`

# -- BuildStream wrapper ------------------------------------------------------
# Runs any bst command inside the bst2 container via podman.
# Baseline x86_64 (no x86_64_v3) so the base image runs on the widest CPU set.
#
# All builds run in the local bst2 container via podman.
[group('dev')]
bst *ARGS: _check-bst2-image
    #!/usr/bin/env bash
    set -euo pipefail
    # BST_CACHE_DIR selects another local cache, e.g. the clean cache
    # `printing-base-bundle` builds its bundle from.
    cache_dir="${BST_CACHE_DIR:-${HOME}/.cache/buildstream}"
    mkdir -p "${cache_dir}"
    # Regenerated on every invocation from {{fsdk_version}} (this Justfile's
    # own single source of truth, parsed from elements/freedesktop-sdk.bst's
    # pinned ref) so BuildStream elements can consume the exact point
    # release via `(@): include/fsdk-version.yml` without re-parsing it
    # independently. Gitignored; never hand-edited. See
    # docs/skills/vm-podman-guest/SKILL.md.
    cat > include/fsdk-version.yml <<'EOF'
    fsdk-version: "{{fsdk_version}}"
    EOF
    echo "==> BuildStream container execution" >&2
    # shellcheck disable=SC2086
    {{sudo_cmd}} podman run --rm \
        --privileged \
        --device /dev/fuse \
        --network=host \
        -v "{{justfile_directory()}}:/src:rw" \
        -v "${cache_dir}:/root/.cache/buildstream:rw" \
        -w /src \
        "${bst2_image}" \
        bash -c 'bst --colors "$@"' -- --no-interactive ${BST_FLAGS:-} {{ARGS}}

# Print the tag set derived from the FSDK release: minor line and point
# release/beta tag. Deliberately no "latest": a mutable rolling alias invites
# consumers to deploy an unpinned image and silently changes what they run.
# Every published tag here is either immutable (the point release) or moves
# only within a declared minor line, so a consumer always states how much
# drift they accept. Pin by digest when even that is too much.
[group('info')]
tags:
    #!/usr/bin/env bash
    set -euo pipefail
    V="{{fsdk_version}}"
    MINOR="$(echo "$V" | grep -oE '^[0-9]+\.[0-9]+')"
    if [ "$V" = "$MINOR" ]; then
        printf '%s\n' "$V"
    else
        printf '%s\n%s\n' "$MINOR" "$V"
    fi

# Preview release notes for the current FSDK version (offline, no GHCR lookup).
[group('info')]
release-notes:
    python3 scripts/generate_release_notes.py

# Print the OCI image names from the canonical manifest (elements/targets.json),
# one per line. Single source of truth for the GHA build/manifest matrices,
# `just validate`, and `just sbom`/`sboms` -- add a package here once, nowhere else.
[group('info')]
image-list:
    @jq -r '.oci_images[]' elements/targets.json

# Print the OCI image names as a JSON array, for GitHub Actions `fromJson()` matrices.
[group('info')]
image-matrix:
    @jq -c '.oci_images' elements/targets.json

# Print the build targets affected by the changes between BASE and HEAD as one
# JSON object: {"oci_images":[...],"printing":true|false,"vm_guest":true|false}.
# This is the pull-request build gate: a PR builds and verifies only what it
# can break, instead of nothing at all (the previous behaviour, which let
# broken elements reach main and only fail post-merge) or all images times two
# architectures (not viable per PR). Path ownership lives in
# elements/targets.json, never in a workflow.
[group('info')]
changed-targets BASE HEAD="HEAD":
    #!/usr/bin/env bash
    set -euo pipefail
    MANIFEST=elements/targets.json

    # Compare against the merge base so a PR is judged on its own changes, not
    # on whatever landed on the base branch since it was opened.
    MERGE_BASE="$(git merge-base "{{BASE}}" "{{HEAD}}")"
    mapfile -t FILES < <(git diff --name-only "${MERGE_BASE}" "{{HEAD}}")

    # A prefix ending in '/' matches everything beneath it; anything else must
    # match the path exactly, so `elements/oci/base.bst` never matches
    # `elements/oci/base-extra.bst`.
    matches_any() {
        local file="$1"; shift
        local prefix
        for prefix in "$@"; do
            case "${prefix}" in
                */) [[ "${file}" == "${prefix}"* ]] && return 0 ;;
                *)  [[ "${file}" == "${prefix}" ]] && return 0 ;;
            esac
        done
        return 1
    }

    mapfile -t SHARED < <(jq -r '.shared_paths[]' "${MANIFEST}")
    mapfile -t PRINTING_PATHS < <(jq -r '.printing_paths[]' "${MANIFEST}")
    mapfile -t VM_PATHS < <(jq -r '.vm_guest_paths[]' "${MANIFEST}")
    CANARY="$(jq -r '.canary_image' "${MANIFEST}")"

    SELECTED=()
    PRINTING=false
    VM_GUEST=false
    SHARED_HIT=false
    for file in "${FILES[@]:-}"; do
        [ -n "${file}" ] || continue
        if matches_any "${file}" "${PRINTING_PATHS[@]}"; then
            PRINTING=true
        fi
        if matches_any "${file}" "${VM_PATHS[@]}"; then
            VM_GUEST=true
        fi
        if matches_any "${file}" "${SHARED[@]}"; then
            SHARED_HIT=true
        fi
        while IFS= read -r img; do
            mapfile -t IMG_PATHS < <(jq -r --arg i "${img}" '.image_paths[$i][]' "${MANIFEST}")
            if matches_any "${file}" "${IMG_PATHS[@]}"; then
                SELECTED+=("${img}")
            fi
        done < <(jq -r '.oci_images[]' "${MANIFEST}")
    done

    if [ "${SHARED_HIT}" = true ]; then
        SELECTED+=("${CANARY}")
    fi

    # Deduplicate while keeping manifest order, so the matrix is stable.
    # `grep` legitimately matches nothing when no target is selected, which is
    # not an error under `set -e`.
    SELECTED_LINES="$(printf '%s\n' "${SELECTED[@]:-}" | grep -v '^$' || true)"
    OCI_JSON="$(printf '%s' "${SELECTED_LINES}" \
        | jq -Rsc --slurpfile m <(jq '{oci_images}' "${MANIFEST}") \
            'split("\n") | map(select(length > 0)) | unique as $sel
             | $m[0].oci_images | map(select(. as $i | $sel | index($i)))')"

    jq -cn --argjson oci "${OCI_JSON}" --argjson printing "${PRINTING}" --argjson vm "${VM_GUEST}" \
        '{oci_images: $oci, printing: $printing, vm_guest: $vm}'

# ── Validate ──────────────────────────────────────────────────────────
[group('build')]
catalog-write:
    python3 scripts/generate_image_elements.py --write

[group('test')]
catalog-check:
    python3 scripts/generate_image_elements.py --check
    python3 -m unittest discover -s tests -p 'test_catalog*.py' -v
    python3 -m unittest discover -s tests -p 'test_generated*.py' -v
    python3 -m unittest discover -s tests -p 'test_verify_contract*.py' -v
    python3 -m unittest discover -s tests -p 'test_slim*.py' -v
    python3 -m unittest discover -s tests -p 'test_printing*.py' -v

[group('test')]
skill-catalog-check:
    python3 scripts/generate_skill_index.py --check
    python3 -m unittest discover -s tests -p 'test_skill_index*.py' -v

# Track source references: x86_64 first, then aarch64 for arch-conditional elements.
# Usage: just track lab-runner/kubectl.bst
[group('dev')]
track *ELEMENTS:
    #!/usr/bin/env bash
    set -euo pipefail
    # Arch-independent sources resolve one ref per arch; track them once.
    # Arch-conditional sources (kind:remote per-arch downloads) need a second
    # aarch64 track or one ref goes stale -- see check_multiarch_refs parity.
    just bst -o arch x86_64 source track {{ELEMENTS}}
    arch_dependent=()
    for e in {{ELEMENTS}}; do
        # Elements are addressable either way (`lab-runner/kubectl.bst` or
        # `elements/lab-runner/kubectl.bst`); normalise before reading the
        # file, and fail loudly rather than misclassify a path we cannot read.
        f="elements/${e#elements/}"
        if [ ! -f "${f}" ]; then
            echo "track: no such element file: ${f}" >&2
            exit 1
        fi
        # Any `arch` conditional (==, !=, in) makes the refs arch-dependent.
        if grep -qE '\barch[[:space:]]*(==|!=)|\barch[[:space:]]+in[[:space:]]' "${f}"; then
            arch_dependent+=("$e")
        fi
    done
    if [ "${#arch_dependent[@]}" -gt 0 ]; then
        just bst -o arch aarch64 source track "${arch_dependent[@]}"
    fi

# Check that multi-arch element source refs were updated symmetrically.
# Usage: just check-refs [BASE]
[group('test')]
check-refs BASE="HEAD":
    python3 scripts/check_multiarch_refs.py --base "{{BASE}}"

[group('dev')]
validate:
    #!/usr/bin/env bash
    set -euo pipefail
    ELEMENTS=()
    while IFS= read -r img; do
        ELEMENTS+=("oci/${img}.bst")
    done < <(just image-list)
    for arch in x86_64 aarch64; do
        just bst -o arch "${arch}" show --deps all "${ELEMENTS[@]}" podman-vm/podman-vm-efi.bst printing/base.bst printing/foomatic-db.bst printing/mutool.bst oci/printing-runtime-layer.bst
    done

# ── Build ─────────────────────────────────────────────────────────────
# Build one OCI image (controlled by BUILD_IMAGE_NAME) and load into podman.
# gitlab.gnome.org (the gnome-build-meta junction fetch) intermittently hits
# a read timeout under CI network conditions (see #336). That junction uses
# the git_repo source plugin (buildstream-plugins-community), whose fetch
# failures are raised as SourceError with temporary=False
# (_git_utils.py's CONNECTION_ERRORS handling never sets temporary=True), so
# BuildStream's own --network-retries scheduler-level retry never triggers
# for it; passing that flag would build without ever actually retrying this
# failure. Retry the *fetch* from the outside instead, then build once, so a
# deterministic build failure (compile error, bad ref, stale patch) still
# reports red on the first attempt instead of being rebuilt five times.
[group('build')]
build:
    #!/usr/bin/env bash
    set -euo pipefail
    echo "==> Fetching gnome-build-meta junction..."
    for attempt in 1 2 3 4 5; do
        if just bst source fetch gnome-build-meta.bst; then
            break
        fi
        echo "bst source fetch failed (attempt ${attempt}/5)" >&2
        if [[ "$attempt" -eq 5 ]]; then exit 1; fi
        sleep 15
    done
    echo "==> Building oci/{{image_name}}.bst with BuildStream..."
    just bst build "oci/{{image_name}}.bst"
    just export

# ── Export ────────────────────────────────────────────────────────────
# Checkout the built OCI image into podman and apply the dynamic labels.
[group('build')]
export:
    #!/usr/bin/env bash
    set -euo pipefail
    FINAL_REF="{{image_registry}}/{{image_name}}:{{local_tag}}"

    echo "==> Exporting OCI image -> ${FINAL_REF}..."
    rm -rf .build-out
    just bst artifact checkout "oci/{{image_name}}.bst" --directory /src/.build-out

    IMAGE_ID=$({{sudo_cmd}} podman pull -q oci:.build-out)
    rm -rf .build-out

    # The published description comes from the catalog record: export_description
    # when the published string predates the record's description, else
    # description. No case statement — adding an image never edits this recipe.
    DESC="$(python3 -c "import yaml; d = yaml.safe_load(open('catalog/{{image_name}}.yaml')); print(d.get('export_description', d['description']))")"

    LABEL_ARGS=()
    [ -n "${OCI_IMAGE_CREATED}" ]  && LABEL_ARGS+=(--label "org.opencontainers.image.created=${OCI_IMAGE_CREATED}")
    [ -n "${OCI_IMAGE_REVISION}" ] && LABEL_ARGS+=(--label "org.opencontainers.image.revision=${OCI_IMAGE_REVISION}")
    LABEL_ARGS+=(--label "org.opencontainers.image.version={{fsdk_version}}")
    LABEL_ARGS+=(--label "org.opencontainers.image.title={{image_name}}")
    LABEL_ARGS+=(--label "org.opencontainers.image.description=${DESC}")
    LABEL_ARGS+=(--label "org.opencontainers.image.source=https://github.com/projectbluefin/fsdk-containers")
    LABEL_ARGS+=(--label "org.opencontainers.image.documentation=https://github.com/projectbluefin/fsdk-containers#readme")
    LABEL_ARGS+=(--label "org.opencontainers.image.licenses=Apache-2.0")
    LABEL_ARGS+=(--label "io.projectbluefin.fsdk.version={{fsdk_version}}")
    LABEL_ARGS+=(--label "io.projectbluefin.fsdk.ref={{fsdk_ref}}")

    # Apply dynamic labels. No --squash-all: images built on oci/base.bst keep
    # base's layer as their first layer so pulls share it; a label-only build
    # adds no layer.
    printf 'FROM %s\n' "$IMAGE_ID" \
      | {{sudo_cmd}} podman build --pull=never "${LABEL_ARGS[@]}" -t "${FINAL_REF}" -f - .
    echo "==> Built ${FINAL_REF}"

# Push the locally built image under all derived tags to a given repo ref.
# The FSDK point-release tag (e.g. :25.08.13) is treated as immutable: if it
# already exists at the destination it is skipped, never overwritten.
# Usage: just tag-push ghcr.io/projectbluefin/base
[group('build')]
tag-push REPO:
    #!/usr/bin/env bash
    set -euo pipefail
    SRC="{{image_registry}}/{{image_name}}:{{local_tag}}"
    while read -r t; do
        if [ "$t" = "{{fsdk_version}}" ] && skopeo inspect --no-tags "docker://{{REPO}}:$t" >/dev/null 2>&1; then
            echo "==> skipping {{REPO}}:$t (point-release tag already published, immutable)"
            continue
        fi
        {{sudo_cmd}} podman tag "$SRC" "{{REPO}}:$t"
        {{sudo_cmd}} podman push "{{REPO}}:$t"
        echo "==> pushed {{REPO}}:$t"
    done < <(just tags)

# Push the locally built image to Quay.io with zstd:chunked compression.
# Usage: just push-quay quay.io/yourusername/base
[group('build')]
push-quay REPO:
    #!/usr/bin/env bash
    set -euo pipefail
    SRC="{{image_registry}}/{{image_name}}:{{local_tag}}"
    while read -r t; do
        echo "==> Tagging $SRC to {{REPO}}:$t..."
        {{sudo_cmd}} podman tag "$SRC" "{{REPO}}:$t"
        echo "==> Pushing {{REPO}}:$t with zstd:chunked compression..."
        {{sudo_cmd}} podman push --compression-format zstd:chunked --force-compression "{{REPO}}:$t"
    done < <(just tags)

# ── Verify ────────────────────────────────────────────────────────────
# Assert the image meets its contract. Gates are derived from
# the catalog record via scripts/verify_contract.py — adding an image no
# longer requires editing this recipe.
[group('test')]
verify:
    #!/usr/bin/env bash
    set -euo pipefail
    REF="{{image_registry}}/{{image_name}}:{{local_tag}}"
    IMG="{{image_name}}"

    # Derive gates and smoke-test args from the catalog record.
    # IMG_KIND, FORBID_NAMES, FORBID_PATTERNS, REQUIRE_PATHS,
    # REQUIRE_BINARIES, FORBID_PATHS, FORBID_BINARIES, SMOKE_OPTS,
    # SMOKE_ARGS, SHELL_PROBE are all set here.
    # Capture first: `eval "$(cmd)"` swallows cmd's exit status (it would
    # evaluate the empty string and continue); assignment preserves it.
    CONTRACT_ENV=$(python3 scripts/verify_contract.py "$IMG" --env)
    eval "$CONTRACT_ENV"

    {{sudo_cmd}} podman create --name verify-base "$REF" /verify-placeholder >/dev/null
    trap '{{sudo_cmd}} podman rm -f verify-base >/dev/null 2>&1 || true' EXIT
    LISTING="$(mktemp)"
    {{sudo_cmd}} podman export verify-base | tar -tf - > "$LISTING"

    # NOTE: these loops use here-strings, not `... | while read`. A piped while
    # loop runs in a subshell, so an `exit 1` inside it exits only the subshell.
    # That construction happens to abort under `set -e` because the pipeline
    # returns non-zero, but a merge gate must not depend on that subtlety. The
    # here-string keeps the loop in the current shell, so `failed=1` propagates.
    failed=0

    # Forbidden-pattern gates: each name+pattern pair on a tab-separated line.
    while IFS=$'\t' read -r gate pattern; do
        [ -n "$gate" ] || continue
        if grep -qE "$pattern" "$LISTING"; then
            echo "FAIL: gate '$gate' violated — matched $pattern" >&2
            failed=1
        else
            echo "OK: $gate"
        fi
    done <<< "$(paste -d$'\t' <(printf '%s\n' "$FORBID_NAMES") <(printf '%s\n' "$FORBID_PATTERNS"))"

    # Required-path gates: each entry must appear verbatim in the tar listing.
    while read -r p; do
        [ -n "$p" ] || continue
        if ! grep -qxF -- "$p" "$LISTING"; then
            echo "FAIL: required path missing: /$p" >&2
            failed=1
        else
            echo "OK: /$p present"
        fi
    done <<< "$REQUIRE_PATHS"

    # Any-of-paths gate: at least one alternative must be present (CA certs).
    # Models the old recipe's: grep -qE '^etc/(pki/tls/certs/ca-bundle\.crt|ssl/certs/...)$'
    if [ -n "$REQUIRE_ANY_PATHS" ]; then
        any_matched=0
        while read -r p; do
            [ -n "$p" ] || continue
            if grep -qxF -- "$p" "$LISTING"; then
                echo "OK: CA alternative present: /$p"
                any_matched=1
                break
            fi
        done <<< "$REQUIRE_ANY_PATHS"
        if [ "$any_matched" -eq 0 ]; then
            echo "FAIL: none of the required CA alternatives found" >&2
            failed=1
        fi
    fi

    # Required-binary gates: each name must appear as a filename in the listing.
    while read -r b; do
        [ -n "$b" ] || continue
        if ! grep -qE "(^|/)${b}$" "$LISTING"; then
            echo "FAIL: required binary missing: $b" >&2
            failed=1
        else
            echo "OK: $b present"
        fi
    done <<< "$REQUIRE_BINARIES"

    # Forbidden-path gates (issue #421): per-image slim.extra removals declare
    # the path here so a record that promises a CLI is gone proves it. Matched
    # verbatim with `grep -qxF` so a substring like "bash" cannot accidentally
    # satisfy a path like "usr/bin/bash-completion". Empty by default; the
    # global FORBIDDEN regex gates above cover what the shared slim recipe
    # already removes.
    if [ -n "$FORBID_PATHS" ]; then
        while read -r p; do
            [ -n "$p" ] || continue
            if grep -qxF -- "$p" "$LISTING"; then
                echo "FAIL: forbidden path present: /$p" >&2
                failed=1
            else
                echo "OK: /$p absent"
            fi
        done <<< "$FORBID_PATHS"
    fi

    # Forbidden-binary gates: like forbid_paths but matched by basename
    # anywhere in the rootfs, so a record that says "no `dmesg`" does not
    # need to know whether it lives in usr/bin or usr/sbin. Basenames are
    # projected with awk and matched with `grep -qxF` (fixed string, whole
    # line) so `dmesg` does not match `dmesg-something` and a basename with
    # regex metacharacters (e.g. `[`) cannot error out and fail open.
    if [ -n "$FORBID_BINARIES" ]; then
        BASENAMES="$(awk -F/ '{print $NF}' "$LISTING")"
        while read -r b; do
            [ -n "$b" ] || continue
            if grep -qxF -- "$b" <<< "$BASENAMES"; then
                echo "FAIL: forbidden binary present: $b" >&2
                failed=1
            else
                echo "OK: $b absent"
            fi
        done <<< "$FORBID_BINARIES"
    fi

    # Shell-enabled images must ship a complete terminfo database. The specific
    # entries are already in REQUIRE_PATHS; this count check proves nothing was
    # accidentally dropped from the bulk database (#105).
    # x/xterm-ghostty is not in ncurses (upstream names the entry "ghostty");
    # it is compiled in by base/terminfo-ghostty.bst.
    if [ "$IMG_KIND" = "shell-enabled" ]; then
        TERMINFO_COUNT="$(grep -cE '^usr/share/terminfo/./[^/]+$' "$LISTING" || true)"
        if [ "$TERMINFO_COUNT" -lt 1000 ]; then
            echo "FAIL: terminfo database looks incomplete ($TERMINFO_COUNT entries)" >&2
            failed=1
        else
            echo "OK: full terminfo database present ($TERMINFO_COUNT entries)"
        fi
    fi

    [ "$failed" -eq 0 ] || { echo "FAIL: $IMG failed one or more gates" >&2; exit 1; }

    # Smoke test: execute a binary to prove shared-library linkage is intact.
    # SMOKE_OPTS contains podman options (e.g. --entrypoint /usr/bin/skopeo)
    # that must precede the image reference; SMOKE_ARGS are the CMD arguments
    # that follow it. Both are empty for images with no declared smoke test
    # (base, static), in which case we skip this step entirely.
    # Both arrive newline-delimited (one argument per line) and are read into
    # arrays with mapfile, so an argument containing a space or a glob
    # character stays exactly one argument — unquoted $SMOKE_ARGS would
    # word-split and glob it apart.
    SMOKE_OPTS_ARR=()
    if [ -n "$SMOKE_OPTS" ]; then
        mapfile -t SMOKE_OPTS_ARR <<< "$SMOKE_OPTS"
    fi
    SMOKE_ARGS_ARR=()
    if [ -n "$SMOKE_ARGS" ]; then
        mapfile -t SMOKE_ARGS_ARR <<< "$SMOKE_ARGS"
    fi
    if [ "${#SMOKE_OPTS_ARR[@]}" -gt 0 ] || [ "${#SMOKE_ARGS_ARR[@]}" -gt 0 ]; then
        echo "==> smoke test (executing binary)"
        # stdout only, matching the old recipe's smoke arms. Do NOT add 2>&1:
        # on failure the container's stderr is the only clue why, and the next
        # line prints nothing but "smoke test failed".
        if ! {{sudo_cmd}} podman run --rm "${SMOKE_OPTS_ARR[@]}" "$REF" "${SMOKE_ARGS_ARR[@]}" >/dev/null; then
            echo "FAIL: $IMG smoke test failed" >&2; exit 1
        fi
        echo "OK: $IMG executes successfully"
    fi

    # Shell-enabled images run additional execution probes inside the shell.
    # These probes rely on bash being the entrypoint; they are guarded by kind
    # rather than by image name so any future shell-enabled image inherits them.
    if [ "$IMG_KIND" = "shell-enabled" ]; then
        # shell_probe from the record: tools that the lab-runner contract requires.
        if [ -n "$SHELL_PROBE" ]; then
            if ! {{sudo_cmd}} podman run --rm "$REF" -c "$SHELL_PROBE" >/dev/null; then
                echo "FAIL: shell_probe failed" >&2; exit 1
            fi
            echo "OK: shell_probe passed"
        fi

        if ! {{sudo_cmd}} podman run --rm "$REF" -c "shellcheck --version >/dev/null && hadolint --version >/dev/null && actionlint --version >/dev/null" >/dev/null; then
            echo "FAIL: lab-runner linters failed to execute"; exit 1
        fi
        echo "OK: linter suite executes successfully"

        # Presence in the rootfs listing does not prove a working binary: a
        # missing shared library or interpreter shows up only on execution.
        if ! {{sudo_cmd}} podman run --rm "$REF" -c "which which >/dev/null && echo x | xargs echo >/dev/null && find /usr/bin -maxdepth 0 >/dev/null && awk 'BEGIN{exit 0}' && ps --version >/dev/null && tar --version >/dev/null && diff --version >/dev/null && cmp --version >/dev/null && diff3 --version >/dev/null && patch --version >/dev/null && less --version >/dev/null && file --version >/dev/null && gzip --version >/dev/null && bwrap --version >/dev/null" >/dev/null; then
            echo "FAIL: lab-runner standard userland failed to execute"; exit 1
        fi
        echo "OK: standard userland executes successfully"

        # skopeo --version proves the binary loads, not that the inspect code
        # path review's landing agent depends on works (issue #164). Build a
        # minimal OCI layout and inspect it via the oci: transport — the same
        # code path as `skopeo inspect docker://<image>:stable` minus the
        # network, which the gate must not require. Digests are precomputed
        # over the fixed payloads, so no sha256sum is needed at verify time.
        if ! {{sudo_cmd}} podman run --rm "$REF" -c "d=\$(mktemp -d) && cd \"\$d\" && mkdir -p blobs/sha256 && printf '%s' '{}' > blobs/sha256/44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a && printf '%s' '{\"schemaVersion\":2,\"mediaType\":\"application/vnd.oci.image.manifest.v1+json\",\"config\":{\"mediaType\":\"application/vnd.oci.image.config.v1+json\",\"digest\":\"sha256:44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a\",\"size\":2},\"layers\":[]}' > blobs/sha256/f20c43161d73848408ef247f0ec7111b19fe58ffebc0cbcaa0d2c8bda4967268 && printf '%s' '{\"schemaVersion\":2,\"mediaType\":\"application/vnd.oci.image.index.v1+json\",\"manifests\":[{\"mediaType\":\"application/vnd.oci.image.manifest.v1+json\",\"digest\":\"sha256:f20c43161d73848408ef247f0ec7111b19fe58ffebc0cbcaa0d2c8bda4967268\",\"size\":246}]}' > index.json && printf '%s' '{\"imageLayoutVersion\":\"1.0.0\"}' > oci-layout && skopeo inspect \"oci:\$d\" >/dev/null && cd / && rm -rf \"\$d\"" >/dev/null; then
            echo "FAIL: lab-runner skopeo cannot inspect a local OCI layout"; exit 1
        fi
        echo "OK: skopeo OCI layout inspect works"

        # tar --version passing does not prove tar can read .tar.gz: GNU tar
        # execs gzip as a child process for the codec, so this only fails if
        # gzip is missing or broken (the exact regression from issue #87).
        if ! {{sudo_cmd}} podman run --rm "$REF" -c "d=\$(mktemp -d) && echo hi > \"\$d/f\" && tar -czf \"\$d/f.tar.gz\" -C \"\$d\" f && tar -xzf \"\$d/f.tar.gz\" -C \"\$d\" && rm -rf \"\$d\"" >/dev/null; then
            echo "FAIL: lab-runner cannot create/extract .tar.gz — gzip missing or broken"; exit 1
        fi
        echo "OK: tar.gz round-trip works"

        # projectbluefin/review sandboxes agent commands with
        # `bwrap --ro-bind / / true` (read-only root, private /tmp) inside a
        # rootless podman run of this image (issue #109). `bwrap --version`
        # passing does not prove sandboxing works: nested bwrap needs
        # unprivileged user namespaces to be usable from inside this
        # container, so probe review's exact command. The probe adds
        # --cap-add SYS_ADMIN because the verify container's own outer
        # runtime (rootful podman, default cap set) denies nested userns
        # creation otherwise — the gate proves the image's bwrap works, not
        # the outer runtime's default confinement.
        if ! {{sudo_cmd}} podman run --rm --cap-add SYS_ADMIN "$REF" -c "bwrap --ro-bind / / true" >/dev/null; then
            echo "FAIL: lab-runner bwrap cannot create a sandbox (bwrap --ro-bind / / true failed)"; exit 1
        fi
        echo "OK: bwrap sandbox works"

        echo "OK: lab-runner tools execute successfully"
    fi

    echo "==> verify passed (${IMG})"

# -- Donate-clanker VM guest disk image --------------------------------------
# Full-OS, shell-enabled bootable EFI/raw donate-clanker guest (see
# docs/skills/vm-podman-guest/SKILL.md). NOT an OCI image: never loaded into
# Podman, only checked out and published as versioned GitHub Release assets.

# Host-side checks for the guest bootstrap contract: no VM, no BuildStream.
# Unit-covers elements/podman-vm/files/donate-clanker-bootstrap.py and runs the
# tests/podman-vm-contract.sh pin/shape assertions.
[group('test')]
podman-vm-check:
    python3 -m unittest discover -s tests -p 'test_donate_clanker*.py' -v
    tests/podman-vm-contract.sh

# Build the podman-vm-efi.bst element (BuildStream build only, no export).
[group('vm')]
build-podman-vm:
    just bst build podman-vm/podman-vm-efi.bst

# Check out ONLY the element's install-root -- the raw disk plus its .sha256
# manifest -- into dist-vm/. Deliberately does NOT load it into Podman as an
# OCI image (this is a bootable VM disk, not a container layer).
[group('vm')]
export-podman-vm: build-podman-vm
    #!/usr/bin/env bash
    set -euo pipefail
    rm -rf dist-vm
    just bst artifact checkout podman-vm/podman-vm-efi.bst --directory dist-vm
    echo "==> wrote:" && ls -lh dist-vm/

# Convert the exported raw disk to QCOW2 alongside it (requires the
# `qemu-img` binary from the `qemu-utils` package on the runner/host -- this
# is a lightweight format conversion, not a BuildStream build, so it is a
# plain Just recipe rather than its own element). Produces
# donate-clanker-vm-<version>-<arch>.qcow2 plus its own
# `sha256sum --binary` manifest, matching the raw disk's checksum shape.
[group('vm')]
export-podman-vm-qcow2: export-podman-vm
    #!/usr/bin/env bash
    set -euo pipefail
    command -v qemu-img >/dev/null 2>&1 || { echo "FAIL: qemu-img not found -- install the 'qemu-utils' package" >&2; exit 1; }
    shopt -s nullglob
    raws=(dist-vm/donate-clanker-vm-*.raw)
    shopt -u nullglob
    if [ "${#raws[@]}" -ne 1 ]; then
        echo "FAIL: expected exactly one raw VM disk in dist-vm/ (run 'just export-podman-vm' first), found ${#raws[@]}" >&2
        exit 1
    fi
    raw="$(basename "${raws[0]}")"
    qcow2="${raw%.raw}.qcow2"
    echo "==> converting ${raw} -> ${qcow2}..."
    qemu-img convert -f raw -O qcow2 "dist-vm/${raw}" "dist-vm/${qcow2}"
    ( cd dist-vm && sha256sum --binary "${qcow2}" > "${qcow2}.sha256" )
    echo "==> wrote:" && ls -lh "dist-vm/${qcow2}" "dist-vm/${qcow2}.sha256"

# Compress the exported disk images with zstd for release publication.
# GitHub Release assets are hard-capped at 2 GiB each and the raw disk is
# larger than that (an observed aarch64 build produced a 2.3G raw), so the
# uncompressed disk can never be an asset: an upload attempt is rejected with
# `HTTP 422 ... size must be less than 2147483648` AFTER the small checksum
# sidecar in the same `gh release upload` invocation has already landed. Both
# originals are kept (--keep) so the boot test, checksum verification, and the
# artifact attestations still operate on the real disks.
#
# The published contract per architecture is therefore:
#   donate-clanker-vm-<version>-<arch>.raw.zst         (the download)
#   donate-clanker-vm-<version>-<arch>.raw.zst.sha256  (verifies the download)
#   donate-clanker-vm-<version>-<arch>.raw.sha256      (verifies the disk after
#                                                       decompression)
# and the same three names for .qcow2 when a QCOW2 was exported. This is the
# shape donate-clanker already fetches -- see docs/skills/vm-podman-guest/SKILL.md.
[group('vm')]
compress-podman-vm:
    #!/usr/bin/env bash
    set -euo pipefail
    command -v zstd >/dev/null 2>&1 || { echo "FAIL: zstd not found -- install the 'zstd' package" >&2; exit 1; }
    shopt -s nullglob
    disks=(dist-vm/donate-clanker-vm-*.raw dist-vm/donate-clanker-vm-*.qcow2)
    shopt -u nullglob
    if [ "${#disks[@]}" -eq 0 ]; then
        echo "FAIL: no VM disk images in dist-vm/ (run 'just export-podman-vm' first)" >&2
        exit 1
    fi
    for disk in "${disks[@]}"; do
        echo "==> compressing $(basename "$disk") with zstd..."
        zstd --quiet --force --keep -T0 -12 "$disk" -o "${disk}.zst"
        ( cd dist-vm && sha256sum --binary "$(basename "${disk}.zst")" > "$(basename "${disk}.zst").sha256" )
    done
    echo "==> wrote:" && ls -lh dist-vm/

# Publish this architecture's VM guest assets to the current FSDK
# point-release tag (vX.Y.Z) as an all-or-nothing transaction.
#
# Publication is per architecture by design (see docs/skills/ci-tooling/SKILL.md,
# "Independent architecture asset publication"), so the unit of atomicity is
# one architecture's complete asset set: the compressed disks, their download
# checksums, the decompressed-disk checksums, and the SBOM. The rules:
#
#   * Preflight. Every file must exist and be under GitHub's 2 GiB per-asset
#     limit before anything is uploaded. An oversized asset fails here, loudly,
#     instead of half-way through the upload loop.
#   * Rollback. Every asset uploaded by this invocation is recorded; any
#     failure deletes them again before exiting non-zero, so a run can never
#     leave a checksum on the release without its disk.
#   * Repair. A release carrying only PART of this architecture's set is the
#     debris of an earlier failed publish, not a published artifact: the
#     orphans are deleted and the full set re-uploaded. A COMPLETE set is
#     immutable and is never overwritten.
#   * Post-verify. After uploading, the release is re-read and every expected
#     name must be present with the expected byte size, or the run rolls back
#     and fails.
#
# Operates on whatever is already in dist-vm/ (from `just export-podman-vm`,
# `just export-podman-vm-qcow2`, and `just compress-podman-vm`) rather than
# forcing a rebuild. Never publishes a mutable "latest" URL for launcher
# consumption -- see docs/skills/vm-podman-guest/SKILL.md. Requires `gh`
# authenticated with `contents: write` on THIS repo (the workflow's default
# GITHUB_TOKEN is sufficient -- this is a same-repo release upload, not a
# cross-repo write, so the org's PAT ban / Mergeraptor requirement does not
# apply; see docs/skills/ci-tooling/SKILL.md).
[group('vm')]
publish-podman-vm:
    #!/usr/bin/env bash
    set -euo pipefail
    TAG="v{{fsdk_version}}"
    # GitHub rejects any release asset of 2 GiB or more (HTTP 422).
    LIMIT=2147483648
    shopt -s nullglob
    raws=(dist-vm/donate-clanker-vm-*.raw)
    qcow2s=(dist-vm/donate-clanker-vm-*.qcow2)
    shopt -u nullglob
    if [ "${#raws[@]}" -ne 1 ]; then
        echo "FAIL: expected exactly one raw VM disk in dist-vm/ (run 'just export-podman-vm' first), found ${#raws[@]}" >&2
        exit 1
    fi
    if [ "${#qcow2s[@]}" -gt 1 ]; then
        echo "FAIL: expected at most one QCOW2 VM disk in dist-vm/, found ${#qcow2s[@]}" >&2
        exit 1
    fi

    # The architecture this leg publishes, derived from the disk name
    # (donate-clanker-vm-<version>-<arch>.raw) so the SBOM asset and the
    # rollback set can never straddle two architectures.
    raw_base="$(basename "${raws[0]}")"
    arch="${raw_base%.raw}"; arch="${arch##*-}"
    if [ -z "$arch" ]; then
        echo "FAIL: could not derive architecture from ${raw_base}" >&2
        exit 1
    fi

    # This architecture's complete asset set. The uncompressed disks are NOT
    # assets: they exceed GitHub's per-asset limit (see compress-podman-vm).
    assets=("${raws[0]}.zst" "${raws[0]}.zst.sha256" "${raws[0]}.sha256")
    if [ "${#qcow2s[@]}" -eq 1 ]; then
        assets+=("${qcow2s[0]}.zst" "${qcow2s[0]}.zst.sha256" "${qcow2s[0]}.sha256")
    fi
    assets+=("dist-vm/podman-vm-${arch}.spdx.json")

    for f in "${assets[@]}"; do
        if [ ! -f "$f" ]; then
            echo "FAIL: $f not found -- run 'just export-podman-vm-qcow2', 'just sbom podman-vm' and 'just compress-podman-vm' first" >&2
            exit 1
        fi
        size="$(stat -c %s "$f")"
        if [ "$size" -ge "$LIMIT" ]; then
            echo "FAIL: $f is ${size} bytes; GitHub rejects release assets of ${LIMIT} bytes or more. Increase compression in 'just compress-podman-vm' or shrink the disk." >&2
            exit 1
        fi
    done

    if ! gh release view "$TAG" >/dev/null 2>&1; then
        echo "==> creating release $TAG (none exists yet)"
        gh release create "$TAG" --title "Release ${TAG}" \
            --notes "Freedesktop-SDK {{fsdk_version}} container image release."
    fi

    EXISTING="$(gh release view "$TAG" --json assets --jq '.assets[].name')"
    present=()
    missing=()
    for f in "${assets[@]}"; do
        name="$(basename "$f")"
        if printf '%s\n' "$EXISTING" | grep -qxF "$name"; then
            present+=("$name")
        else
            missing+=("$name")
        fi
    done

    if [ "${#missing[@]}" -eq 0 ]; then
        echo "==> skipping ${arch} (complete point-release asset set already published, immutable)"
        exit 0
    fi

    if [ "${#present[@]}" -gt 0 ]; then
        echo "==> WARNING: release ${TAG} carries a PARTIAL ${arch} asset set from a failed publish:" >&2
        printf '    %s\n' "${present[@]}" >&2
        echo "==> deleting the orphans and republishing the complete ${arch} set" >&2
        for name in "${present[@]}"; do
            gh release delete-asset "$TAG" "$name" --yes
        done
    fi

    # Rollback: anything this invocation uploaded is removed again if any later
    # step fails, so a partial ${arch} set can never survive a failed run.
    uploaded=()
    rollback() {
        status=$?
        if [ "${#uploaded[@]}" -gt 0 ]; then
            echo "==> FAIL: publication of the ${arch} asset set failed; rolling back ${#uploaded[@]} uploaded asset(s)" >&2
            for name in "${uploaded[@]}"; do
                gh release delete-asset "$TAG" "$name" --yes || \
                    echo "==> WARNING: could not delete ${name}; release ${TAG} may need manual cleanup" >&2
            done
        fi
        exit "$status"
    }
    trap rollback ERR

    for f in "${assets[@]}"; do
        name="$(basename "$f")"
        gh release upload "$TAG" "$f"
        uploaded+=("$name")
        echo "==> uploaded ${name} to release ${TAG}"
    done

    # Post-verify: every asset must be on the release at its full size.
    PUBLISHED="$(gh release view "$TAG" --json assets --jq '.assets[] | "\(.name) \(.size)"')"
    for f in "${assets[@]}"; do
        name="$(basename "$f")"
        want="$(stat -c %s "$f")"
        got="$(printf '%s\n' "$PUBLISHED" | awk -v n="$name" '$1 == n { print $2 }')"
        if [ "$got" != "$want" ]; then
            echo "FAIL: ${name} is ${got:-absent} on release ${TAG}, expected ${want} bytes" >&2
            false
        fi
    done
    trap - ERR
    echo "==> published the complete ${arch} asset set to release ${TAG}"

# -- Printing base CAS bundle ------------------------------------------------
# The printing/base.bst artifacts no configured remote serves, published as
# ghcr.io/<owner>/printing-base-devel so the printer applications can seed
# their BuildStream cache with them (docs/skills/printing-base.md). This is
# build-time only: a cache fragment, never a runnable image, never a base layer.

# Print the full cache key of printing/base.bst for the host architecture.
# scripts/bst-key.sh strips the wrapper's colors, retries a transient junction
# fetch, and fails with bst's own error instead of printing an empty key.
[group('printing')]
printing-base-key:
    @scripts/bst-key.sh printing/base.bst

# Host-side unit tests for scripts/printing_base_bundle.py, which picks the
# refs and CAS objects the bundle ships. Runs before the multi-hour build so a
# broken selector fails in seconds.
[group('test')]
printing-base-check:
    python3 -m unittest discover -s tests -p 'test_printing_base_bundle*.py' -v

# Build printing/base.bst and printing/foomatic-db.bst in a clean local cache,
# then load the artifacts that the build had to build as the single-layer image
# TAG. BST_CACHE_DIR can name the cache to use (it must hold no artifacts yet);
# without it, a temporary cache is created.
[group('printing')]
printing-base-bundle TAG: printing-base-check
    #!/usr/bin/env bash
    set -euo pipefail
    work="$(mktemp -d "${TMPDIR:-/var/tmp}/printing-base.XXXXXX")"
    trap '{{sudo_cmd}} rm -rf "${work}"' EXIT
    export BST_CACHE_DIR="${BST_CACHE_DIR:-${work}/cache}"
    if [ -n "$(find "${BST_CACHE_DIR}/artifacts" -type f -print -quit 2>/dev/null)" ]; then
        echo "ERROR: ${BST_CACHE_DIR} already holds artifacts; the bundle must start from a clean cache" >&2
        exit 1
    fi
    # In a clean cache `bst build` pulls whatever a configured remote serves
    # and builds only what no remote has: the patched printing stack, pappl,
    # pappl-retrofit, base, and FSDK elements outside base whose keys the
    # patch moved (foomatic-db). Only those built artifacts are bundled.
    # Consumers pull the rest from the same remotes, so no `--deps all` pull is
    # needed. Sources come from cache.projectbluefin.io or upstream, because
    # the FSDK source cache stalls.
    targets=(printing/base.bst printing/foomatic-db.bst)
    # --network-retries only covers errors marked temporary by the plugin.
    # git_repo fetch failures use SourceError(temporary=False), so this flag
    # does not retry them (see docs/skills/printing-base.md).
    just bst --network-retries 5 build \
        --ignore-project-source-remotes \
        --source-remote url=https://cache.projectbluefin.io:11001,push=false \
        "${targets[@]}"
    key="$(just printing-base-key)"
    mkdir -p "${work}/ctx"
    just bst show --deps all --format '%{name}@@%{full-key}' "${targets[@]}" 2>/dev/null \
        | sed 's/\x1b\[[0-9;]*m//g' > "${work}/closure.txt"
    # The artifact refs of the elements built in this cache, plus the CAS
    # objects BuildStream needs to call them cached (scripts/printing_base_bundle.py).
    {{sudo_cmd}} podman run --rm \
        -v "{{justfile_directory()}}:/src:ro" \
        -v "${BST_CACHE_DIR}:/cache:ro" \
        -v "${work}:/work:ro" \
        "${bst2_image}" \
        python3 /src/scripts/printing_base_bundle.py /cache /work/closure.txt > "${work}/files.txt"
    {{sudo_cmd}} tar -C "${BST_CACHE_DIR}" -cf "${work}/ctx/bundle.tar" -T "${work}/files.txt"
    printf 'FROM scratch\nADD bundle.tar /\n' > "${work}/ctx/Containerfile"
    {{sudo_cmd}} podman build \
        --label "org.opencontainers.image.title=printing-base-devel" \
        --label "org.opencontainers.image.description=BuildStream artifacts of fsdk-containers printing/base.bst and printing/foomatic-db.bst that no remote serves (build-time only, not runnable)" \
        --label "org.opencontainers.image.source=https://github.com/projectbluefin/fsdk-containers" \
        --label "io.projectbluefin.printing-base.key=${key}" \
        --label "io.projectbluefin.fsdk.version=${fsdk_version}" \
        --label "io.projectbluefin.fsdk.ref=${fsdk_ref}" \
        -t "{{TAG}}" "${work}/ctx"
    echo "key=${key}"
    echo "bundle_bytes=$(stat -c %s "${work}/ctx/bundle.tar")"

# -- Shared printing runtime layer -------------------------------------------
# printing/runtime-layer.bst chisels printing/runtime-stack.bst down to runtime.
# oci/printing-runtime-layer.bst builds the shared OCI base layer.

# Print the full cache key of oci/printing-runtime-layer.bst for host arch.
# scripts/bst-key.sh strips the wrapper's colors, retries a transient junction
# fetch, and fails with bst's own error instead of printing an empty key.
[group('printing')]
printing-runtime-layer-key:
    @scripts/bst-key.sh oci/printing-runtime-layer.bst

# Build oci/printing-runtime-layer.bst and check out to owned .build-out scratch.
# Output is strictly restricted to owned .build-out; rejects symlinks to prevent
# deleting arbitrary paths.
[group('printing')]
build-printing-runtime-layer:
    #!/usr/bin/env bash
    set -euo pipefail
    out=".build-out"
    if [ -L "${out}" ]; then
        echo "ERROR: ${out} is a symlink, refusing to remove" >&2
        exit 1
    fi
    rm -rf "${out}"
    just bst --network-retries 5 build \
        --ignore-project-source-remotes \
        --source-remote url=https://cache.projectbluefin.io:11001,push=false \
        oci/printing-runtime-layer.bst
    just bst artifact checkout oci/printing-runtime-layer.bst --directory "${out}"

# -- Homebrew nspawn machine image -------------------------------------------
# NOT distroless: a full dev-environment raw EROFS machine plus the compatible
# machinectl import-tar rootfs (see docs/skills/nspawn-machine-image.md).
# Release pin lives in elements/brew/brew-prefix.bst (`track:`); Renovate bumps it there.
brew_version := `sed -n 's/^  track: //p' elements/brew/brew-prefix.bst`
brew_commit := `grep '^  ref:' elements/brew/brew-prefix.bst | cut -d g -f 2`

# Consumer/source behavior tests only; no image build.
[group('brew')]
brew-check:
    python3 -m unittest discover -s tests -p 'test_brew*.py' -v

# Build both Brew machine formats (not OCI).
[group('brew')]
build-brew:
    #!/usr/bin/env bash
    set -euo pipefail
    echo "==> Fetching gnome-build-meta junction..."
    for attempt in 1 2 3 4 5; do
        if just bst source fetch gnome-build-meta.bst; then
            break
        fi
        echo "bst source fetch failed (attempt ${attempt}/5)" >&2
        if [[ "$attempt" -eq 5 ]]; then exit 1; fi
        sleep 15
    done
    just bst build oci/brew-nspawn.bst

# Export raw EROFS + the existing rootfs tar + SHA256SUMS to dist/.
[group('brew')]
export-brew: build-brew
    rm -rf dist
    just bst artifact checkout oci/brew-nspawn.bst --directory dist
    @echo "==> wrote:" && ls -lh dist/

# Verify actual rootfs symlink targets, Git identity, Ruby and ELF closure in both.
[group('brew')]
verify-brew: export-brew
    python3 scripts/verify_brew.py dist "{{brew_version}}" "{{brew_commit}}"

# Boot the raw machine with no external network; exercise real guest user scopes.
[group('brew')]
verify-brew-boot: verify-brew
    sudo tests/brew-boot.sh "dist/homebrew-env-{{brew_version}}.raw.zst"

# Install and configure the local brew nspawn container (requires sudo).
[group('brew')]
install-brew format="raw": verify-brew
    #!/usr/bin/env bash
    set -euo pipefail
    case "{{format}}" in raw|tar) ;; *) echo 'format must be raw or tar' >&2; exit 1;; esac
    T="dist/homebrew-env-{{brew_version}}.{{format}}.zst"
    [ -f "$T" ] || { echo "FAIL: $T not found"; exit 1; }

    # Seed only a pristine prefix, never overwrite the owner's installed tools.
    sudo mkdir -p /home/linuxbrew/.linuxbrew
    if ! sudo test -x /home/linuxbrew/.linuxbrew/bin/brew; then
        if [[ -n $(sudo find /home/linuxbrew/.linuxbrew -mindepth 1 -print -quit) ]]; then
            echo 'Existing nonempty Linuxbrew prefix is not initialized; refusing overwrite' >&2
            exit 1
        fi
        stage=$(mktemp -d)
        trap 'sudo rm -rf "$stage"' EXIT
        if [[ "{{format}}" == raw ]]; then
            zstd -dc "$T" > "$stage/machine.raw"
            fsck.erofs --extract="$stage/root" "$stage/machine.raw"
            seed="$stage/root/usr/share/bluefin/homebrew-seed"
        else
            mkdir -p "$stage/root"
            tar --zstd --no-same-owner -xf "$T" -C "$stage/root"
            seed="$stage/root/home/linuxbrew/.linuxbrew"
        fi
        sudo cp -a "$seed/." /home/linuxbrew/.linuxbrew/
    fi
    sudo chown -R 1001:1001 /home/linuxbrew

    echo "==> Importing brew container as machine 'homebrew'..."
    if sudo machinectl list-images --no-legend | grep -q "^homebrew\b"; then
        echo "==> Removing existing homebrew machine image..."
        sudo machinectl terminate homebrew >/dev/null 2>&1 || true
        sudo machinectl remove homebrew || true
    fi
    sudo machinectl import-{{format}} "$T" homebrew

    echo "==> Setting up nspawn configuration at /etc/systemd/nspawn/homebrew.nspawn..."
    sudo mkdir -p /etc/systemd/nspawn
    { \
        echo "[Exec]"; \
        echo "PrivateUsers=no"; \
        echo "ResolvConf=bind-host"; \
        echo "DropCapability=CAP_SYS_ADMIN CAP_SYS_PTRACE CAP_NET_ADMIN CAP_SYS_RAWIO CAP_SYS_MODULE CAP_AUDIT_CONTROL"; \
        echo "SystemCallFilter=~@mount @reboot @swap @obsolete"; \
        echo "NoNewPrivileges=yes"; \
        echo ""; \
        echo "[Files]"; \
        echo "Volatile=overlay"; \
        echo "Bind=/home/linuxbrew"; \
        echo ""; \
        echo "[Network]"; \
        echo "VirtualEthernet=no"; \
    } | sudo tee /etc/systemd/nspawn/homebrew.nspawn >/dev/null

    # The host bind supplies the single writable owner; the image stays immutable.

    echo "==> Starting homebrew container..."
    sudo machinectl start homebrew
    echo "==> Waiting for systemd inside the container to boot..."
    sleep 3
    echo "==> Homebrew container successfully installed and booted!"
    echo "==> You can now run brew commands using: just run-brew <command>"

# Run a brew command inside the imported homebrew container (e.g. just run-brew install hello).
[group('brew')]
[positional-arguments]
run-brew *ARGS:
    #!/usr/bin/env bash
    set -euo pipefail
    if ! sudo machinectl list --no-legend | grep -q "^homebrew\b"; then
        if sudo machinectl list-images --no-legend | grep -q "^homebrew\b"; then
            echo "==> Starting homebrew container..."
            sudo machinectl start homebrew
            sleep 2
        else
            echo "ERROR: homebrew container is not installed. Run 'just install-brew' first." >&2
            exit 1
        fi
    fi
    sudo systemd-run --quiet --pipe --wait --machine=homebrew --uid=linuxbrew \
        --expand-environment=no --working-directory=/home/linuxbrew \
        --setenv=HOME=/home/linuxbrew --setenv=HOMEBREW_NO_INSTALL_CLEANUP=1 \
        -- /home/linuxbrew/.linuxbrew/bin/brew "$@"

# Stop and remove the homebrew container and its files (requires sudo).
[group('brew')]
uninstall-brew:
    #!/usr/bin/env bash
    set -euo pipefail
    echo "==> Stopping homebrew container..."
    sudo machinectl terminate homebrew >/dev/null 2>&1 || true
    echo "==> Removing homebrew machine image..."
    sudo machinectl remove homebrew >/dev/null 2>&1 || true
    echo "==> Cleaning up /etc/systemd/nspawn/homebrew.nspawn..."
    sudo rm -f /etc/systemd/nspawn/homebrew.nspawn
    echo "==> Done. Note: /home/linuxbrew is left intact. Remove it manually if desired."

# Generate a BST-native SBOM (SPDX 2.3) using buildstream-sbom. `variant` is
# any name from the elements/targets.json manifest, or the special value
# "podman-vm" for the VM guest disk (not part of the OCI manifest).
[group('test')]
sbom variant="base":
    #!/usr/bin/env bash
    set -euo pipefail
    if [ "{{variant}}" = "podman-vm" ]; then
        just _sbom-run "podman-vm/podman-vm-efi.bst=podman-vm"
    elif jq -e --arg v "{{variant}}" '.oci_images | index($v) != null' elements/targets.json >/dev/null; then
        just _sbom-run "oci/{{variant}}.bst={{variant}}"
    else
        echo "ERROR: unknown variant '{{variant}}' (not in elements/targets.json, not 'podman-vm')" >&2
        exit 1
    fi

# Generate BuildStream-native SBOMs for all images in a single optimized container run
[group('test')]
sboms:
    #!/usr/bin/env bash
    set -euo pipefail
    # Read the manifest on the host (jq is a GHA-runner/host dependency, not a
    # bst2-container one) so the container loop never needs its own copy of
    # the image list.
    mapfile -t PAIRS < <(jq -r '.oci_images[] | "oci/\(.).bst=\(.)"' elements/targets.json)
    just _sbom-run "${PAIRS[@]}"

# The one SBOM pipeline behind `sbom` and `sboms`. Each argument is an
# `<element>=<spdx-name>` pair; every pair is generated in a single bst2
# container start and written to `<spdx-name>.spdx.json`. Arguments arrive
# positionally and reach the container as an environment variable, never as
# a Just interpolation inside the privileged script.
[positional-arguments]
_sbom-run +pairs: _check-bst2-image
    #!/usr/bin/env bash
    set -euo pipefail
    PAIRS="$*"
    for pair in ${PAIRS}; do
        if [[ ! "${pair}" =~ ^[A-Za-z0-9._/-]+\.bst=[A-Za-z0-9._-]+$ ]]; then
            echo "ERROR: invalid SBOM pair '${pair}' (want <element>.bst=<spdx-name>)" >&2
            exit 1
        fi
    done
    mkdir -p "${HOME}/.cache/buildstream"
    mkdir -p "${HOME}/.cache/pip"
    # buildstream-sbom invokes BuildStream directly rather than through `just
    # bst`, so regenerate the same gitignored version include first.
    printf 'fsdk-version: "%s"\n' "{{fsdk_version}}" > include/fsdk-version.yml
    GIT_SHA="$(git rev-parse HEAD 2>/dev/null || echo unknown)"

    {{sudo_cmd}} podman run --rm \
        --privileged \
        --device /dev/fuse \
        --network=host \
        -v "{{justfile_directory()}}:/src:rw" \
        -v "${HOME}/.cache/buildstream:/root/.cache/buildstream:rw" \
        -v "${HOME}/.cache/pip:/root/.cache/pip:rw" \
        -w /src \
        -e PAIRS="${PAIRS}" \
        -e GIT_SHA="${GIT_SHA}" \
        -e FSDK_VERSION="${fsdk_version}" \
        -e FSDK_REF="${fsdk_ref}" \
        "${bst2_image}" \
        bash -c '
            for attempt in 1 2 3; do
                pip install --quiet \
                    git+https://gitlab.com/BuildStream/buildstream-sbom.git@0706fec3bedf6f73bd9d2fed32c2aed585feef8d \
                    && break
                echo "buildstream-sbom install failed (attempt ${attempt}/3); retrying in 5s..."
                [ "${attempt}" -lt 3 ] && sleep 5
            done
            for pair in ${PAIRS}; do
                ELEMENT="${pair%%=*}"
                SPDX_NAME="${pair#*=}"
                echo "==> Generating SBOM for ${SPDX_NAME} (${ELEMENT})..."
                buildstream-sbom "${ELEMENT}" \
                    --spdx-name "${SPDX_NAME}" \
                    --spdx-namespace "https://github.com/projectbluefin/fsdk-containers/sbom/${GIT_SHA}/${SPDX_NAME}" \
                    --spdx-creator "Tool: buildstream-sbom" \
                    --spdx-creator "Organization: projectbluefin" \
                    --spdx-creator "Organization: io.projectbluefin.fsdk.version=${FSDK_VERSION}" \
                    --spdx-creator "Organization: io.projectbluefin.fsdk.ref=${FSDK_REF}" \
                    --deps all \
                    --output "/src/${SPDX_NAME}.spdx.json"
            done
        '

    # The FSDK provenance creators above are the whole point of the SBOM being
    # signed evidence rather than a package list (#128), and no published-image
    # gate ever reads them back. Assert them here so a silent drop fails the
    # job that generates the SBOM instead of shipping provenance-free.
    for pair in ${PAIRS}; do
        OUTFILE="${pair#*=}.spdx.json"
        jq -e --arg v "io.projectbluefin.fsdk.version=${fsdk_version}" \
              --arg r "io.projectbluefin.fsdk.ref=${fsdk_ref}" '
            (.creationInfo.creators // []) as $c
            | ($c | index("Organization: " + $v)) != null
              and ($c | index("Organization: " + $r)) != null
        ' "${OUTFILE}" >/dev/null || {
            echo "ERROR: ${OUTFILE} is missing io.projectbluefin.fsdk provenance in creationInfo.creators" >&2
            exit 1
        }
        echo "==> FSDK provenance verified in ${OUTFILE} (version=${fsdk_version})"
    done
