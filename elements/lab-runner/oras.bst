kind: manual
description: Fetch the ORAS CLI for lab-runner

build-depends:
- freedesktop-sdk.bst:public-stacks/runtime-gnu.bst
- freedesktop-sdk.bst:components/tar.bst
- freedesktop-sdk.bst:components/gzip.bst
- freedesktop-sdk.bst:bootstrap/coreutils.bst

variables:
  strip-binaries: ""
  # renovate: datasource=github-releases depName=oras-project/oras
  oras_version: 1.5.0

sources:
- kind: remote
  (?):
  - arch == "x86_64":
      url: "https://github.com/oras-project/oras/releases/download/v%{oras_version}/oras_%{oras_version}_linux_amd64.tar.gz"
      ref: 66fb0ad7206f3f6fa77ed5b552049d364ccf4b50b1684554f731f76302b52ca0
  - arch == "aarch64":
      url: "https://github.com/oras-project/oras/releases/download/v%{oras_version}/oras_%{oras_version}_linux_arm64.tar.gz"
      ref: b84269e78dfc2d5329a4aab373da3200de95e6c138338cf6c66c10c0a3f248c1
  filename: oras.tar.gz

config:
  install-commands:
  - |
    mkdir -p "%{install-root}/usr/bin"
    tar -xzf oras.tar.gz --no-same-owner -C "%{install-root}/usr/bin" oras
    chmod 755 "%{install-root}/usr/bin/oras"
