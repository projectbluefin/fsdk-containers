kind: manual
description: Fetch virtctl static binary for lab-runner

build-depends:
- freedesktop-sdk.bst:public-stacks/runtime-gnu.bst

variables:
  strip-binaries: ""
  # renovate: datasource=github-releases depName=kubevirt/kubevirt
  virtctl_version: v1.10.0

sources:
- kind: remote
  (?):
  - arch == "x86_64":
      url: "https://github.com/kubevirt/kubevirt/releases/download/%{virtctl_version}/virtctl-%{virtctl_version}-linux-amd64"
      ref: a46a344917e7131c5bdebcc186804b16127b9b6606525e39beacfbb9e326e737
  - arch == "aarch64":
      url: "https://github.com/kubevirt/kubevirt/releases/download/%{virtctl_version}/virtctl-%{virtctl_version}-linux-arm64"
      ref: 4295a93ec83fef3a236fdc2e2aa2bd45eebafc43070411f370678a21399984a5
  filename: virtctl

config:
  install-commands:
  - |
    mkdir -p "%{install-root}/usr/bin"
    cp virtctl "%{install-root}/usr/bin/virtctl"
    chmod +x "%{install-root}/usr/bin/virtctl"
