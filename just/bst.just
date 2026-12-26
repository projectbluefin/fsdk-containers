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
