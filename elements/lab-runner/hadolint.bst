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
  hadolint_version: v2.17.0

sources:
- kind: remote
  (?):
  - arch == "x86_64":
      url: "https://github.com/hadolint/hadolint/releases/download/%{hadolint_version}/hadolint-linux-x86_64"
      ref: f6b18723466c74b16396a3d9a7018a7822592978a7246ddb6f4e2de1357706b3
  - arch == "aarch64":
      url: "https://github.com/hadolint/hadolint/releases/download/%{hadolint_version}/hadolint-linux-arm64"
      ref: 10253e832d05a2a0abeae267260d2b046517b7e6249340f55672b6eb300f6ecf
  filename: hadolint

config:
  install-commands:
  - |
    mkdir -p "%{install-root}/usr/bin"
    cp hadolint "%{install-root}/usr/bin/hadolint"
    chmod 755 "%{install-root}/usr/bin/hadolint"
