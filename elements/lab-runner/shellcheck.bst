kind: manual
description: Fetch the ShellCheck shell script linter for lab-runner

build-depends:
- freedesktop-sdk.bst:bootstrap/bash.bst
- freedesktop-sdk.bst:bootstrap/coreutils.bst
- freedesktop-sdk.bst:bootstrap/glibc.bst
- freedesktop-sdk.bst:components/gcc-libs.bst
- freedesktop-sdk.bst:components/tar.bst
- freedesktop-sdk.bst:components/xz.bst

variables:
  strip-binaries: ""
  # renovate: datasource=github-releases depName=koalaman/shellcheck
  shellcheck_version: v0.12.0

sources:
- kind: remote
  (?):
  - arch == "x86_64":
      url: "https://github.com/koalaman/shellcheck/releases/download/%{shellcheck_version}/shellcheck-%{shellcheck_version}.linux.x86_64.tar.xz"
      ref: 28827970d4166f58329182a0593f506ea54b40e34f18414ff43392baff9dc754
  - arch == "aarch64":
      url: "https://github.com/koalaman/shellcheck/releases/download/%{shellcheck_version}/shellcheck-%{shellcheck_version}.linux.aarch64.tar.xz"
      ref: ce1d8583a588c1065afc6808ee2d80746d463228323281e625300b3c5df35491

  filename: shellcheck.tar.xz

config:
  install-commands:
  - |
    tar --no-same-owner -xf shellcheck.tar.xz --strip-components=1 "shellcheck-%{shellcheck_version}/shellcheck"
    mkdir -p "%{install-root}/usr/bin"
    cp shellcheck "%{install-root}/usr/bin/shellcheck"
    chmod 755 "%{install-root}/usr/bin/shellcheck"
