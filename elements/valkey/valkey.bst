kind: manual
description: Build valkey (Redis fork) from source for the distroless valkey server image.

# --- Wave 0 feasibility spike (issue #146) — the four answers ---------------
# 1. MECHANISM: tarball + `kind: manual` Makefile build. The FSDK junction
#    (freedesktop-sdk-26.08rc.1) was checked first: no `components/valkey.bst`
#    and no `components/redis.bst` exist upstream (both 404 at the pinned ref),
#    so there is nothing to `depends:` on. This CONFIRMS #113's "tarball source
#    build" assumption for valkey — no mechanism correction needed.
# 2. DEPENDENCY SET — build: public-stacks/runtime-gnu.bst (shell+core
#    runtime), components/{gcc,make,sed,grep,gawk}.bst, bootstrap/coreutils.bst
#    (uname/expr/tr/install for jemalloc's unchecked autoconf shell-outs).
#    Runtime: base-stack glibc only; jemalloc/libvalkey/lua are vendored and
#    linked statically (see build-commands), so nothing else is needed.
# 3. RESOLVES/BUILDS: yes — `just bst build valkey/valkey-stack.bst` built on
#    the ghost BuildBarn grid (remote execution) 2026-08-21: artifact c255b92c
#    SUCCESS, remote compile ~58 min, 0 failures. Payload checked out and
#    verified: /usr/bin/valkey-server, /usr/bin/valkey-cli,
#    /etc/valkey/valkey.conf, /data.
# 4. UPSTREAM VERSION + REF: the spike pinned the then-latest upstream
#    release; the current version is `valkey_version` under `variables:` and
#    its sha256 is the `ref:` below. Source is the GitHub auto-generated tag
#    archive; valkey does not publish detached signatures, so the pinned
#    sha256 is the verifiable ref. Renovate tracks github-tags
#    valkey-io/valkey and bumps the version; refresh-bst-refs.yml then
#    re-tracks the ref (docs/skills/track-upstream-versions.md).
# ----------------------------------------------------------------------------

sources:
- kind: tar
  url: https://github.com/valkey-io/valkey/archive/refs/tags/%{valkey_version}.tar.gz
  ref: 5cf90c3d46a482aaa9e4b73fdd56ed08efde5a84f79ade9ce6f40f019fc8b66b

build-depends:
- freedesktop-sdk.bst:public-stacks/runtime-gnu.bst
- freedesktop-sdk.bst:components/gcc.bst
- freedesktop-sdk.bst:components/make.bst
  # valkey's Makefiles shell out to `sh -c 'uname -s'`, and the vendored
  # jemalloc's autoconf configure runs sed/grep/awk and coreutils (uname,
  # expr, tr, install) without checking for them. As with nginx
  # (elements/lab-runner/nginx.bst), declare every tool or the build fails
  # obscurely at dep-configure or link time.
- freedesktop-sdk.bst:components/sed.bst
- freedesktop-sdk.bst:components/grep.bst
- freedesktop-sdk.bst:components/gawk.bst
- freedesktop-sdk.bst:bootstrap/coreutils.bst

variables:
  strip-binaries: ""
  # renovate: datasource=github-tags depName=valkey-io/valkey
  valkey_version: 9.2.2
  hardening-flags: ""
  (?):
  - arch == "x86_64":
      hardening-flags: "-fstack-protector-strong -fstack-clash-protection -D_FORTIFY_SOURCE=3 -fcf-protection=full"
  - arch == "aarch64":
      hardening-flags: "-fstack-protector-strong -fstack-clash-protection -D_FORTIFY_SOURCE=3 -mbranch-protection=standard"

# Nocache job count: an inline %{max-jobs} would put the host's core count
# in the cache key.
environment:
  MAXJOBS: "%{max-jobs}"
environment-nocache:
- MAXJOBS

config:
  build-commands:
    # deps/ vendors jemalloc, libvalkey (hiredis fork), lua, linenoise,
    # fpconv and hdr_histogram, all linked statically. FSDK has no jemalloc
    # or libvalkey component and its lua is not a drop-in for valkey's
    # patched fork, so building vendored is the upstream-tested configuration
    # and there is nothing sensible to swap out. MALLOC=jemalloc is the
    # upstream Linux default (fragmentation resistance for a long-running
    # cache process); keep it explicit so a future bump of upstream defaults
    # cannot silently change the allocator.
  - make -j"${MAXJOBS}" MALLOC=jemalloc CFLAGS="%{hardening-flags}"

  install-commands:
    # make install honours PREFIX; binaries land in PREFIX/bin (merged-usr:
    # /usr/sbin is a symlink, so nothing may target sbin — see
    # elements/lab-runner/nginx.bst). USE_REDIS_SYMLINKS=no skips the
    # redis-server/redis-cli compatibility symlinks. A distroless server
    # image needs only valkey-server and valkey-cli (kubectl exec probes:
    # `valkey-cli ping`); sentinel mode is reachable as
    # `valkey-server /etc/valkey/sentinel.conf --sentinel`, so the
    # sentinel/check-* symlinks and the benchmark stay out.
  - make install PREFIX="%{install-root}/usr" USE_REDIS_SYMLINKS=no
  - |
    rm -f "%{install-root}/usr/bin/valkey-benchmark" \
          "%{install-root}/usr/bin/valkey-sentinel" \
          "%{install-root}/usr/bin/valkey-check-rdb" \
          "%{install-root}/usr/bin/valkey-check-aof"
   # /data is the working dir (rdb/aof); non-root wiring (65532:65532 +
    # /etc/passwd entry, issue #120) is Wave 3 — Kubernetes mounts a volume
    # here. protected-mode stays on, so until the default user has a password
    # the server answers every non-loopback client with -DENIED, whatever
    # `bind` says. That is deliberate: the image must not serve
    # unauthenticated remote clients by default. README.md tells users how to
    # allow them.
  - mkdir -p "%{install-root}/etc/valkey" "%{install-root}/data"
  - |
    cat > "%{install-root}/etc/valkey/valkey.conf" <<'EOF'
    port 6379
    bind 0.0.0.0 -::*
    protected-mode yes
    dir /data
    appendonly no
    EOF
