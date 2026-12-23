kind: manual
description: Fetch the just command runner for lab-runner

build-depends:
- freedesktop-sdk.bst:public-stacks/runtime-gnu.bst
- freedesktop-sdk.bst:components/gzip.bst
- freedesktop-sdk.bst:components/tar.bst
- freedesktop-sdk.bst:bootstrap/coreutils.bst

variables:
  strip-binaries: ""
  # renovate: datasource=github-releases depName=casey/just
  just_version: 1.60.0

sources:
- kind: remote
  (?):
  - arch == "x86_64":
      url: "https://github.com/casey/just/releases/download/%{just_version}/just-%{just_version}-x86_64-unknown-linux-musl.tar.gz"
      ref: c8f0c3c43a4ad4061857a491dce23427f2828f24cff2ebb6dd8d8024ba79a131
  - arch == "aarch64":
      url: "https://github.com/casey/just/releases/download/%{just_version}/just-%{just_version}-aarch64-unknown-linux-musl.tar.gz"
      ref: 0f87f3faa0b6de4316e75e599543d9011476299702015191ad085870466125ca
  filename: just.tar.gz

config:
  install-commands:
  - |
    # --no-same-owner: the release tarball records uid/gid 1001, and
    # restoring that ownership is not permitted inside the BuildStream
    # sandbox ("Cannot change ownership to uid 1001, gid 1001"), which
    # makes tar exit non-zero even though the member extracted fine.
    tar --no-same-owner -xzf just.tar.gz just
    mkdir -p "%{install-root}/usr/bin"
    cp just "%{install-root}/usr/bin/just"
    chmod 755 "%{install-root}/usr/bin/just"
