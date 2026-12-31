kind: manual
description: Fetch the Hadolint Dockerfile/Containerfile linter for lab-runner

build-depends:
- freedesktop-sdk.bst:bootstrap/bash.bst
- freedesktop-sdk.bst:bootstrap/coreutils.bst
- freedesktop-sdk.bst:bootstrap/glibc.bst
- freedesktop-sdk.bst:components/gcc-libs.bst

variables:
  strip-binaries: ""
  # renovate: datasource=github-releases depName=hadolint/hadolint
  hadolint_version: v2.20.0

sources:
- kind: remote
  (?):
  - arch == "x86_64":
      url: "https://github.com/hadolint/hadolint/releases/download/%{hadolint_version}/hadolint-linux-x86_64"
      ref: dd80566ef40c34262073b2a01cef83e1d7c7aabafcc389723cc8e2d8a1688c3a
  - arch == "aarch64":
      url: "https://github.com/hadolint/hadolint/releases/download/%{hadolint_version}/hadolint-linux-arm64"
      ref: 9c0791d5c7321fcfdf12ff0371bbda9ae21af41e64abd2b9fda2a2cc43b421f6
  filename: hadolint

config:
  install-commands:
  - |
    mkdir -p "%{install-root}/usr/bin"
    cp hadolint "%{install-root}/usr/bin/hadolint"
    chmod 755 "%{install-root}/usr/bin/hadolint"
