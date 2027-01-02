# fsdk-containers

[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/projectbluefin/fsdk-containers/badge)](https://scorecard.dev/viewer/?uri=github.com/projectbluefin/fsdk-containers)

**Bringing distroless patterns to [freedesktop-sdk](https://gitlab.com/freedesktop-sdk/freedesktop-sdk) (FSDK) containers.**

FSDK already maintains beautifully patched, reproducible builds of glibc and
every major runtime. This repo applies the distroless playbook to them — carve
out only the runtime, strip the bloat, ship slim by default — so you get a free,
OSS distroless suite that **inherits FSDK's CVE patching** instead of maintaining
a separate package set.

These containers are maintained for projectbluefin/fsdk usage for cluster ops, etc. Digital sovereignty isn't just for nations, this controls our supply chain. 

## Images

| Image | Size (gzip, amd64) | Description |
| ----- | ---- | ----------- |
| `ghcr.io/projectbluefin/base` | ~10 MB | Distroless base: glibc, CA certificates, timezone data, terminfo. No shell, no userland executables, no package manager. Multi-arch: linux/amd64, linux/arm64. [¹](#base-contract) |
| `ghcr.io/projectbluefin/static` | ~2 MB | Static-binary runner for `CGO_ENABLED=0` Go and static Rust binaries: CA certificates, tzdata, os-release, `/etc/passwd`/`/etc/group`. No libc, no shell, no executables at all. Multi-arch: linux/amd64, linux/arm64. |
| `ghcr.io/projectbluefin/python` | ~34 MB | Distroless Python 3: Python runtime + pip, with dev/testing bloat pruned. No shell, no package manager. Multi-arch: linux/amd64, linux/arm64. |
| `ghcr.io/projectbluefin/skopeo` | ~28 MB | Distroless Skopeo OCI image utility. No shell, no package manager. Multi-arch: linux/amd64, linux/arm64. |
| `ghcr.io/projectbluefin/buildah` | ~43 MB | Distroless Buildah: static Go binary compiled from source, linked against FSDK gpgme/libseccomp. Like `quay.io/buildah/stable`, it defaults to `overlay` storage through fuse-overlayfs and to `BUILDAH_ISOLATION=chroot`, so `buildah bud`/`run` RUN steps work in an unprivileged container. **`bud` requires `/dev/fuse`**: pass `--device /dev/fuse` (`--privileged` includes it). Without it, `info`/`from` still work but `bud` fails with `exec /usr/bin/fuse-overlayfs: exit status 1`; to build without FUSE use `-e STORAGE_DRIVER=vfs -e STORAGE_OPTS= --tmpfs /var/tmp` (vfs storage, slower and larger; buildah ≥ 1.44 overlays the build context under `/var/tmp`, so `STORAGE_DRIVER=vfs` alone is not enough). crun is included for `BUILDAH_ISOLATION=oci` under `--privileged` with `--network=host` or `none`. No shell, no package manager. Multi-arch: linux/amd64, linux/arm64. |
| `ghcr.io/projectbluefin/qemu-img` | ~20 MB | Distroless qemu-img disk image utility, compiled with OpenSSF-hardened flags. No shell, no package manager. Multi-arch: linux/amd64, linux/arm64. |
| `ghcr.io/projectbluefin/lab-runner` | — | **Deliberately shell-enabled** CI/CD utility container (bash, curl, git, jq, yq, python3 + PyYAML, kubectl) for Project Bluefin lab workflows. The one scoped exception to the no-shell rule among the OCI images. Multi-arch: linux/amd64, linux/arm64. |
| `ghcr.io/projectbluefin/node` | — | Distroless Node.js LTS built from source against FSDK openssl/zlib/icu. No npm, no shell, no package manager. Multi-arch: linux/amd64, linux/arm64. |
| `ghcr.io/projectbluefin/nfs-ganesha` | — | Distroless NFS-Ganesha userspace NFSv4 server (FSAL VFS) built from source against FSDK liburcu/libcap/libacl/openssl. Runs as UID `0:0` because FSAL VFS opens exported files by handle (`open_by_handle_at(2)`, requiring `CAP_DAC_READ_SEARCH`) and switches thread credentials (`CAP_SETUID`, `CAP_SETGID`, plus `CAP_DAC_OVERRIDE`, `CAP_FOWNER`, `CAP_CHOWN` for client file access); pass `--cap-add=DAC_READ_SEARCH` on Podman/Docker (or grant that capability set in Kubernetes), and optionally `CAP_SYS_RESOURCE` for `PR_SET_IO_FLUSHER` if removing `Allow_Set_Io_Flusher_Fail = true`. The baked `/etc/ganesha/ganesha.conf` denies export access by default (`Access_Type = None`, `Squash = Root_Squash`) and is a starting point to override. No shell, no package manager. Multi-arch: linux/amd64, linux/arm64. |
| `ghcr.io/projectbluefin/nginx` | — | Distroless nginx HTTP server and reverse proxy built from source against FSDK openssl/zlib/pcre2/libxcrypt. Listens on unprivileged port `8080`. No shell, no package manager. Multi-arch: linux/amd64, linux/arm64. |
| `ghcr.io/projectbluefin/postgres` | — | Distroless PostgreSQL database server built from source against FSDK openssl/zlib/lz4/zstd/icu/libxml2. Runs as UID `65532:65532` with `PGDATA` at `/var/lib/postgresql/data`; `/var/lib/postgresql` is shipped writable (`0777`) with no pre-created `data/` directory so a volume mounted at `/var/lib/postgresql` or `/var/lib/postgresql/data` can hold a cluster owned by UID `65532` (mode `0700`). Prefer mounting at `/var/lib/postgresql`: a brand-new volume mounted directly at `data/` can start out root-owned, and must then be changed to UID `65532`, mode `0700`, before use. Create the database once, before first start, with the `initdb` in this image: see [PostgreSQL first start](#postgres-first-start). No shell, no package manager. Multi-arch: linux/amd64, linux/arm64. |
| `ghcr.io/projectbluefin/valkey` | — | Distroless Valkey in-memory key-value store built from source with vendored jemalloc/libvalkey/lua. Listens on port `6379`. **Connections from other containers or hosts are refused (`DENIED`) until you set a password**: add `--requirepass <password>` after the image name, or mount your own `/etc/valkey/valkey.conf` (readable by UID `65532`) containing a `requirepass` line. Your file replaces the shipped one, so keep its `dir /data` line or snapshots fail and Valkey then rejects writes. No shell, no package manager. Multi-arch: linux/amd64, linux/arm64. |

<a name="base-contract"></a> **¹ Base image contract:** The base image ships no
executables at all, like distroless/base-debian12: no shell, no coreutils, no
glibc/SELinux/p11-kit CLIs. `public-stacks/runtime-gnu` is composed in only so the
ca-certificates and ldconfig integration scripts can run; the SLIM recipe
(`include/slim.yml`) then removes the shell and every `usr/bin` entry it brought.
An image that adds a shell on top of `base` must stage its own userland.

### <a name="postgres-first-start"></a>PostgreSQL first start

The server does not create its database by itself. Create it once in a volume
(this asks for the new `postgres` superuser's password), then start the server:

```
podman volume create pgdata
podman run --rm -it -v pgdata:/var/lib/postgresql --entrypoint /usr/bin/initdb \
  ghcr.io/projectbluefin/postgres:26.08 -D /var/lib/postgresql/data \
  -E UTF8 --locale=C.UTF-8 --username=postgres --auth=scram-sha-256 --pwprompt
podman run -d --name postgres -v pgdata:/var/lib/postgresql \
  ghcr.io/projectbluefin/postgres:26.08
```

As shipped by PostgreSQL, the new server accepts connections only from inside
its own container. To allow others, set `listen_addresses` in `postgresql.conf`
and add the clients to `pg_hba.conf`, both in the volume's `data/` directory.
Commands that PostgreSQL runs through a shell (such as `archive_command`) and
`pg_ctl start` still do not work in this image.

### Machine images (not distroless)

| Image | Size | Description |
| ----- | ---- | ----------- |
| `brew` (machine files, not an OCI registry image) | architecture-dependent | Homebrew developer environment as a **systemd-nspawn machine image**: immutable EROFS `.raw.zst` for `machinectl import-raw`, plus the compatible `.tar.zst` rootfs for `machinectl import-tar`. Includes bash, matched portable Ruby, git, openssh client, curl, gcc, patchelf, systemd, D-Bus/logind/NSS/PAM and a real Git-backed Linuxbrew seed; no formulae. Distroless/slim rules do **not** apply — see [docs/skills/nspawn-machine-image.md](docs/skills/nspawn-machine-image.md). Built with `just export-brew`. |

## How it works

Each image is composed from raw FSDK `components/*` (never `platform.bst`),
then chiseled with a BuildStream `compose` element that drops every non-runtime
split-rule domain, and finally run through the **SLIM recipe** in the OCI script
step. The slim recipe removes the large runtime-domain bloat that has no FSDK
domain to exclude it: shell binaries, gcc sanitizer/fortran runtimes,
the `gconv` charset long-tail, the glibc `locale-archive`, and leaked build tools.

It deliberately **keeps** the cheap crash-preventers — `tzdata`, a common charset
set, CA certificates — so `datetime`/TLS work out of the box without the wheel
gymnastics other distroless suites push onto you. It also keeps the `terminfo`
database.

Pipeline: `stack` (deps) -> `compose` (chisel) -> `script` (slim + oci-builder).
See [docs/skills/slim-an-image/SKILL.md](docs/skills/slim-an-image/SKILL.md) for the recipe.

## Verify signatures

Images published from `main` are keyless-signed with [cosign](https://docs.sigstore.dev/)
and ship an attached SPDX SBOM. Signing happens in the `oci-images.yml` reusable
workflow (called from `build.yml` — see docs/skills/ci-tooling/SKILL.md), so the
certificate identity below names that file, not `build.yml`. Verify a
main-branch build with:

    cosign verify ghcr.io/projectbluefin/base:26.08 \
      --certificate-identity "https://github.com/projectbluefin/fsdk-containers/.github/workflows/oci-images.yml@refs/heads/main" \
      --certificate-oidc-issuer "https://token.actions.githubusercontent.com"

(`oci-images.yml` publishes and signs only from `main`. Its manual builds from other
refs build and verify only, so they produce no published image or signature.)

**Some older exact-version tags carry no signature.** Every newly published tag
is signed. Between 2026-08-20 (#166) and the fix for #610, builds signed only
the rolling minor-line tag, and those point-release tags are immutable: for
example, `cosign verify` on `:26.08.0` through `:26.08.4` and `:26.08rc.1`
reports `no signatures found`.
Point-release tags published before 2026-08-20 shared one index digest and do
verify, but the certificate identity is whichever workflow signed at
publication time: `build.yml` before signing moved into `oci-images.yml` on
2026-08-01 (#32), and `oci-images.yml` after. `:25.08.13` and `:25.08.14`
therefore verify under the `build.yml` identity, as does `:25.08.15` for every
other image that published it; `lab-runner`'s `:25.08.15` was published on
2026-08-04 and verifies under the `oci-images.yml` identity. To check a
pre-2026-08-20 point release under `build.yml`:

    cosign verify ghcr.io/projectbluefin/base:25.08.14 \
      --certificate-identity "https://github.com/projectbluefin/fsdk-containers/.github/workflows/build.yml@refs/heads/main" \
      --certificate-oidc-issuer "https://token.actions.githubusercontent.com"

Check before you deploy: if the exact tag you want fails verification, use the
rolling tag or a digest that verifies, or treat the image as unverified.

GitHub also publishes a registry-backed build provenance attestation for the
same signed digest on builds from `:25.08.15` on (`:25.08.13` and `:25.08.14`
are signed but have none). Verify it with the GitHub CLI:

    gh attestation verify oci://ghcr.io/projectbluefin/base:26.08 \
      -R projectbluefin/fsdk-containers

For reproducible audits, replace the tag with the exact manifest digest.

## Versioning

There is no application version for a base image, so the version axis is the
FSDK release. We track upstream FSDK releases and active development/beta branches
so users can test upcoming FSDK features early. Tags are derived automatically from
the pinned junction ref in `elements/freedesktop-sdk.bst`:

- `:26.08` -- FSDK minor line (the most rolling tag published). **Only the
  currently pinned line moves.** `just tags` derives the whole tag set from the
  pinned junction ref, so when the pin crosses to a new minor line the old line
  stops being republished -- permanently, code-only changes included. `:25.08`
  froze this way on 2026-08-09 and is inert, not merely stale. Before reporting a
  merged change as missing from an image, check that you are probing the current
  line or a digest built after the change; see
  [`docs/skills/bump-fsdk-version.md`](docs/skills/bump-fsdk-version.md).
- `:25.08.14` -- FSDK point release (immutable: once published, CI never overwrites a point-release tag)
- `:26.08beta.1` / `:26.08rc.1` -- pre-release/beta tags (published for every upstream dev/beta branch)

There is deliberately **no `:latest`**. A rolling alias lets a consumer deploy
an unpinned image and have it change underneath them without any signal; the
minor line is the most permissive tag we publish, so every consumer has to
state how much drift it accepts. Pin the point release, or a digest, when even
that is too much -- and check that it is signed first (see
[Verify signatures](#verify-signatures)).

Every image self-declares its base via `io.projectbluefin.fsdk.version` and
`io.projectbluefin.fsdk.ref` labels.

## Build locally

Requires `podman` and [`just`](https://github.com/casey/just). BuildStream runs
inside the FSDK `bst2` container. For `just build` and `just verify`, use
Python 3.12 or newer and [install the pinned dependencies](AGENTS.md#build--test-commands-verified).

    just validate        # resolve the element graph
    just build           # build + load ghcr.io/projectbluefin/base:build
    just verify          # assert distroless + certs + tzdata
    just tags            # show derived tags

All image recipes are independently selectable from the canonical
`elements/targets.json` manifest; for example:

    BUILD_IMAGE_NAME=python just build
    BUILD_IMAGE_NAME=python just verify

The manual **Build images** workflow likewise accepts an optional `image`
input, so one target can fan out to native x86_64 and aarch64 runners without
building a separate repository or waiting for unrelated image targets.

By default `just bst` executes BuildStream in a container wrapper via podman.

## Homebrew systemd-nspawn container

For a full developer environment container booted by `systemd-nspawn` instead of a distroless OCI image, we provide the `brew` machine image.

### 1. Build and install

The build produces both raw EROFS and tar machine files. Installation defaults to raw (`just install-brew tar` retains the tar consumer), initializes a pristine `/home/linuxbrew/.linuxbrew` host prefix from the immutable seed, imports the image into `machinectl`, and configures a writable runtime overlay and persistent home bind (requires `sudo`, `fsck.erofs`, and an EROFS-enabled systemd host):

    just install-brew

This runs `build-brew`, `export-brew`, and `verify-brew` before importing it as a systemd machine named `homebrew`.

### 2. Run commands

Execute brew commands inside the sandboxed container from your host shell:

    just run-brew info
    just run-brew install hello

### 3. Uninstall

Stop the container, remove the machine image, and clean up sandbox settings:

    just uninstall-brew

Please report any issues or feedback you encounter while using the Homebrew nspawn container!

## Custom Builds and Caching

You can fork/clone this repository to run your own custom builds and maintain them in GitHub Actions.

The repository includes pre-configured public, read-only cache servers (from GNOME and Project Bluefin) in `project.conf` so you can build on top of pre-compiled freedesktop-sdk components without rebuilding everything from scratch.

For instructions on configuring your own push caches (local or remote CAS) or setting up GitHub Actions caching, see the **[Custom Builds and Caching Guide](docs/skills/custom-builds-and-caching.md)**.

## License

Apache-2.0.
