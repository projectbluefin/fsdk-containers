kind: manual
description: Fetch the Helm CLI for lab-runner

build-depends:
- freedesktop-sdk.bst:public-stacks/runtime-gnu.bst
- freedesktop-sdk.bst:components/tar.bst
- freedesktop-sdk.bst:components/gzip.bst
- freedesktop-sdk.bst:bootstrap/coreutils.bst

variables:
  strip-binaries: ""
  # renovate: datasource=github-releases depName=helm/helm
  helm_version: 3.22.2
  helm-arch: ""
  (?):
  - arch == "x86_64":
      helm-arch: "amd64"
  - arch == "aarch64":
      helm-arch: "arm64"

sources:
- kind: remote
  (?):
  - arch == "x86_64":
      url: "https://get.helm.sh/helm-v%{helm_version}-linux-amd64.tar.gz"
      ref: ceb5ab7ba9f8e973a79c23fe68b5932dbf4f943cb2de0679aaf54e68794a9ffd
  - arch == "aarch64":
      url: "https://get.helm.sh/helm-v%{helm_version}-linux-arm64.tar.gz"
      ref: 1206981b10ab2ec836a94c9b9041712baf465d58bf89841d57366d4e04c80e7d
  filename: helm.tar.gz

config:
  install-commands:
  - |
    mkdir -p "%{install-root}/usr/bin"
    tar -xzf helm.tar.gz --no-same-owner --strip-components=1 -C "%{install-root}/usr/bin" "linux-%{helm-arch}/helm"
    chmod 755 "%{install-root}/usr/bin/helm"
