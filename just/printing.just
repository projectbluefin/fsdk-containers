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
    # does not retry them (see docs/skills/printing-base.md). So the whole
    # `bst build` is retried with backoff; a rerun in the same cache reuses
    # what already built and fetched.
    scripts/retry-backoff.sh just bst --network-retries 5 build \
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

