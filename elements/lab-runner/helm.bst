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
  helm_version: 3.22.1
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
      ref: 896cf63684a42a723d61c980369d6e588330927deb13676ca0d85006dd6da0ea
  - arch == "aarch64":
      url: "https://get.helm.sh/helm-v%{helm_version}-linux-arm64.tar.gz"
      ref: 4c29e286b279d170fa048ddfc3e4e83dcd069ca9c52102766ba672d7149e694d
  filename: helm.tar.gz

config:
  install-commands:
  - |
    mkdir -p "%{install-root}/usr/bin"
    tar -xzf helm.tar.gz --no-same-owner --strip-components=1 -C "%{install-root}/usr/bin" "linux-%{helm-arch}/helm"
    chmod 755 "%{install-root}/usr/bin/helm"
