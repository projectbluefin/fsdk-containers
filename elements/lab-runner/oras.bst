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
      ref: a3f9600ede822fa0eacc1160cb27243c1253f62cf2ddada7bebe203c551e6bb6
  - arch == "aarch64":
      url: "https://github.com/oras-project/oras/releases/download/v%{oras_version}/oras_%{oras_version}_linux_arm64.tar.gz"
      ref: 26a0cc897d9237b828c997b767d096798cdb46184183e20765d623edaf3eba95
  filename: oras.tar.gz

config:
  install-commands:
  - |
    mkdir -p "%{install-root}/usr/bin"
    tar -xzf oras.tar.gz --no-same-owner -C "%{install-root}/usr/bin" oras
    chmod 755 "%{install-root}/usr/bin/oras"
