# Slim an Image — Per-Runtime-Family Recipes

Detail referenced from [`../SKILL.md`](../SKILL.md). Read the skill first.

The shared `include/slim.yml` carves the **OS layer** (shells, sanitizers, locale,
gconv, pcre) for every image. The **payload layer** — the interpreter, its
libraries, and the app's own footprint — is where most of a fat image's mass
lives, and it differs per runtime family. #130 established a family recipe for
each, measured, and generalised the reusable parts into `include/`.

> **Scope boundary (hold this line): remove only what cannot be used at runtime.**
> Anything that changes what the application *can do* is out of scope. A `jlink`
>ed JVM was tested and **failed** (`FindException: Module jdk.incubator.vector`,
> the module Lucene uses for SIMD vector search). Hand-picking modules removes
> capabilities silently and fails at *runtime*, not at build. The same rule
> forbids pruning Python `site-packages` by guesswork, tree-shaking
> `node_modules`, or dropping "unused" shared libraries. Measure, strip the
> provably-dead tail, prove it with a real smoke test — never re-architect.

## The family table

| Family | Strip (runtime-only) | Keep | Measured win | Images |
| --- | --- | --- | --- | --- |
| **JVM** | `jmods`, `ct.sym`, `src.zip`, `include/`, `man/`, JDK dev binaries (`javac`, `jshell`, `jdb`) | `java`, `keytool`, JRE runtime | 429 → 334 MB uncompressed, 243 → 158.6 MB gzip | opensearch, jre |
| **Python** | test suite, `ensurepip`, `tkinter`/`idlelib`, `lib2to3`, `pydoc_data`, `config-*`, `.a` archives | interpreter + stdlib, tzdata, CA certs | (see below) | python, cloud-custodian, in-toto |
| **Node** | devDependencies, bundled test suites, source maps, prebuilt binaries for other platforms | `node`, production `node_modules`, system ICU (see below) | measure per image | node |
| **Go** | confirm `-trimpath` / `-buildvcs=false`; strip symbols only if debuggability allows | the single static binary | usually already minimal | skopeo, buildah, lab-runner |
| **C daemons** | what FSDK split-rules already cover vs what leaks through the runtime domain | the daemon binary + its libs | check valkey/nginx/postgres/mariadb | valkey, nginx, postgres, mariadb |
| **Git** (`include/slim-git.yml`) | perl (`usr/lib/perl5`, `perl*` + perl CLIs), gitweb, perl-scripted porcelain (svn/cvs/arch, send-email, instaweb, request-pull) | git + its C builtins and `git-remote-http(s)` | 337.2 → 276.5 MB unpacked (−60.7), 122.8 → 106.7 MB gzip (measured on retired review-runtime) | lab-runner |
| **Printing** (shell-enabled appliances, junction consumers) | ICU + `libxml2`, sanitizer/Fortran runtimes, Python `.opt-N.pyc` + stdlib tail + build-only site-packages, gconv/i18n tail, unreachable runtime-gnu CLIs and libs | bash + coreutils, python3 + plain `.pyc` + lzma, curl, gpg, NSS/p11-kit/OpenSSL modules, tzdata, CA certs, terminfo, `usr/share/locale` | 407 → 299 MiB rootfs (ghostscript), 499 → 375 (hplip), 419 → 320 (gutenprint) | ghostscript-, hplip-, gutenprint-, ps-printer-app |

The JVM and Python rows are the big levers — distribution choice + build-time
artifact removal measured at ~750 MB on the fat-image path (#130), dwarfing the
~40 MB FSDK-base-vs-AlmaLinux swap.

Go tools still drag runtime helpers whose FSDK closure is bigger than the tool
needs. Buildah (measured 2026-10-09): FSDK `containers-common` leaves the
storage `driver` unset, so buildah silently falls back to `vfs`; overlay needs an
explicit `/etc/containers/storage.conf` plus `components/fuse-overlayfs.bst`.
buildah also refuses every working-container command (`from`, `commit`) unless
`netavark` exists, so `components/netavark.bst` is required, not optional. RUN
steps in an unprivileged container need `BUILDAH_ISOLATION=chroot` (catalog
`env`); crun only works with `--privileged`, and its default bridge network
would also need pasta and nftables. The closure of fuse3 (util-linux-full) and
crun (systemd-libs) adds about 130 CLIs, libmagic's 10.8 MB `magic.mgc`, bash
completions, and `aardvark-dns`. None of them is exec'd, so
`catalog/buildah.yaml` `slim.extra` removes them by name.

## The Python recipe is implemented

`catalog/python.yaml` now composes `include/slim-python.yml` (via
`slim.includes`), which defines `%{slim-python-commands}`. This is the first
family recipe lifted out of an inline `slim.extra` block and into `include/`.
It strips the Python test suite, `ensurepip` (+ pip/setuptools/wheel tail),
GUI front-ends, dead interpreter machinery, and static `.a` archives — the
interpreter and stdlib the app links are kept.

The next Python levers (`__pycache__/` bytecode caches, `pip`/`setuptools`/`wheel`
in `site-packages` where the app installs nothing at runtime, `.dist-info` extras,
vendored wheels) are **measured candidates, not yet applied** — each needs a
smoke test proving the target app's real functionality still runs first. They
are documented in the header comment of `include/slim-python.yml` so the work is
visible without a build.

## The git recipe is implemented

Perl reaches an image only as `components/git.bst`'s dependency. Git 2.55 does
clone, fetch, diff, log, `add -i`/`-p`, rebase and submodule in C, so
`include/slim-git.yml` removes perl and only the porcelain that is written in
perl or calls it. Any image that ships git adds `slim-git.yml` to
`slim.includes`. Today `lab-runner` consumes `slim-git.yml`, and its
`shell_probe` verifies `/usr/bin/perl` and `/usr/lib/perl5` are absent while
running `git init`/`commit`/`diff`/`log` in a temp dir. One trap: `git clone <local path>` runs
`git-upload-pack` through `/bin/sh`, so in a distroless image it fails even
with perl present. HTTPS clones work, and the smoke test clones a local repo
through a bundle instead.

## Node keeps system ICU (measured, do not retry small-icu)

`libicudata` is 33 MB of `node`, and node is its only consumer.
`--with-intl=small-icu` would drop it, but node's `tools/icu/icu_small.json`
strips the break-iterator data. Without it, `new Intl.Segmenter().segment()`
segfaults instead of throwing (nodejs/node#51752, still open; reproduced on
Fedora's small-icu node 22, ICU 78.2). That is a hard crash on a standard
ECMA-402 API that terminal-width libraries call. The configure default
(`full-icu`) builds offline from the tarball's `deps/icu-small`, which holds the
full data, but it embeds the same ~32 MB in `node` and loses FSDK's ICU patching.
`catalog/node.yaml`'s smoke test exercises `Intl.DateTimeFormat('de', ...)` and
`Intl.Segmenter()` so a switch to small-icu fails `just verify`
(`nodejs/node#51752`).

## Where recipes live

Family recipes are `include/slim-<family>.yml` fragments, each defining a
`%{slim-<family>-commands}` variable. A record composes them with `slim.includes`
in its catalog record; the generator (scripts/generate_image_elements.py) emits
both `- include/<fragment>` in the element's `variables: (@)` and the
`%{slim-<family>-commands}` reference in `config.commands`, after the shared OS
recipe. This keeps the OS-level SLIM recipe shared and the payload-family
recipes per-family, without per-image copy/paste. A future family = a new
fragment + one line in `slim.includes`.

A fragment can also be consumed by another BuildStream project across a
junction: `include/slim-printing.yml` is included by the printer applications
as `fsdk-containers.bst:include/slim-printing.yml`, and no catalog record here
names it. Such fragments are self-contained (one file is what the consumer
pins and reviews), carry their own `%{slim-<family>-forbidden-paths}` list
and `%{slim-<family>-gate-commands}` build-time gate, are listed in
`JUNCTION_CONSUMED` in `tests/test_catalog_slim_includes.py` with the skill
that states their consumer contract, and get a `tests/test_slim_<family>.py`
that runs the recipe against a synthetic layer — nothing else in this
repository ever executes them. The printing one and its measured numbers are
in [`../../printing-base.md`](../../printing-base.md).

## Proving a strip is safe

Every family recipe needs a smoke test that exercises **real functionality**,
not just `--version`. The #130 jlink failure passed `--version` and would have
shipped broken. `catalog/python.yaml`'s smoke now imports the modules a container
Python runtime must support — `json`, `ssl`, `ctypes`, `sqlite3`, `zoneinfo` —
and prints the version, so a regression in the stripped stdlib fails the contract
(`just verify`) rather than the running app.

## Measurement methodology

A family recipe is not done until it ships with before/after numbers:

1. `just build` the image under test (`BUILD_IMAGE_NAME=<name> just build`).
2. Record uncompressed **and** gzip-compressed local podman size before and after
   the strip: `podman image inspect --format '{{.Size}}'` (uncompressed) plus
   `podman save | gzip -9 | wc -c` (transfer size). The JVM row's numbers above
   are the template.
3. Run `just verify` so the family's smoke test and content gates pass. Record
   the measured size in the PR body to make regressions visible during review.
4. Lock the removal in a `just verify` gate (a forbidden-path/forbidden-name
   assertion) so the bloat cannot creep back on the next version bump. For
   per-image `slim.extra` removals, declare the path in
   `catalog/<name>.yaml` under `gates.forbid_paths` (or `gates.forbid_binaries`
   for the basename-only shorthand) so `just verify` proves the file is gone;
   the shared SLIM recipe's `no-shell`/`no-sanitizers`/`no-locale-archive`/
   `no-debug-symbols` regex gates are unconditional, but `forbid_paths` is
   the per-image equivalent for CLIs the binary's closure pulls in but the
   binary never executes (issue #421).

## Compression — the remaining free bytes (needs a maintainer decision)

The stripped tree transfers cheaper under zstd than gzip. Measured on the
stripped Python/JVM trees: **zstd-19 ≈ 128 MB vs gzip ≈ 158.6 MB** — a further
~19% off transfer size, with no functional risk. Today every `elements/oci/*.bst`
sets `gzip: disabled` in `build-oci`, so the OCI output uses the oci-builder
default. zstd:chunked *can* be pushed (`just push-quay` already does), but
end-to-end support — registry, podman pull, and Kubernetes runtimes decompressing
zstd:chunked at startup — is not uniformly guaranteed, and the pull-latency win
at the kubelet is the unmeasured variable. **This is a maintainer decision, not
something to land blindly:** confirm the runtimes decompress zstd:chunked before
switching `build-oci` off its default. Until then, the recipe change stands on its
own uncompressed-size win.
