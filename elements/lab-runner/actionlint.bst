kind: manual
description: Build the actionlint GitHub Actions workflow linter with the FSDK Go toolchain

build-depends:
  - freedesktop-sdk.bst:public-stacks/runtime-gnu.bst
  - freedesktop-sdk.bst:components/go.bst

variables:
  strip-binaries: ""
  # Keep the CLI version stamp in sync with the tracked tag and vendor manifest.
  # renovate: datasource=github-tags depName=rhysd/actionlint extractVersion=^v(?<version>.+)$
  actionlint_version: 1.7.12

environment:
  GOROOT: "%{libdir}/go"
  GOPATH: "%{build-root}/.gopath"
  GOCACHE: "%{build-root}/.gocache"
  GOFLAGS: "-mod=vendor -buildvcs=false"
  CGO_ENABLED: "0"

sources:
  - kind: git_repo
    url: github:rhysd/actionlint.git
    # renovate: datasource=github-tags depName=rhysd/actionlint
    track: v1.7.12
    ref: v1.7.12-0-g914e7df21a07ef503a81201c76d2b11c789d3fca
  - kind: go_module
    url: github:bmatcuk/doublestar.git
    module: github.com/bmatcuk/doublestar/v4
    ref:
      go-version: v4.10.0
      git-ref: v4.10.0-0-ga9ad9e0ef4d6b7e4443090e9a7201d847a881711
      explicit: true
  - kind: go_module
    url: github:clipperhouse/uax29.git
    module: github.com/clipperhouse/uax29/v2
    ref:
      go-version: v2.7.0
      git-ref: v2.7.0-0-gb03477d1fbba89df95a6b55da0a222b2e2228610
      explicit: true
  - kind: go_module
    url: github:fatih/color.git
    module: github.com/fatih/color
    ref:
      go-version: v1.19.0
      git-ref: v1.19.0-0-gca25f6e17f118a5a259f3c2c0d395949d1103a5a
      explicit: true
  - kind: go_module
    url: github:google/go-cmp.git
    module: github.com/google/go-cmp
    ref:
      go-version: v0.7.0
      git-ref: v0.7.0-0-g9b12f366a942ebc7254abc7f32ca05068b455fb7
      explicit: true
  - kind: go_module
    url: github:mattn/go-colorable.git
    module: github.com/mattn/go-colorable
    ref:
      go-version: v0.1.14
      git-ref: v0.1.14-0-g1f71342c1ee78c126bcb69cd26ed8c2be7e016b3
      explicit: true
  - kind: go_module
    url: github:mattn/go-isatty.git
    module: github.com/mattn/go-isatty
    ref:
      go-version: v0.0.20
      git-ref: v0.0.20-0-ga7c02353c47bc4ec6b30dc9628154ae4fe760c11
      explicit: true
  - kind: go_module
    url: github:mattn/go-runewidth.git
    module: github.com/mattn/go-runewidth
    ref:
      go-version: v0.0.21
      git-ref: v0.0.21-0-gb7b94fb7ad3f110e74dc776907d1eb1663baef90
      explicit: true
  - kind: go_module
    url: github:mattn/go-shellwords.git
    module: github.com/mattn/go-shellwords
    ref:
      go-version: v1.0.12
      git-ref: v1.0.12-0-g973b9d5391598d4ee601db46fa32f6e186a356ac
      explicit: true
  - kind: go_module
    url: github:robfig/cron.git
    module: github.com/robfig/cron/v3
    ref:
      go-version: v3.0.1
      git-ref: v3.0.1-0-gccba498c397bb90a9c84945bbb0f7af2d72b6309
      explicit: true
  - kind: go_module
    url: github:yuin/goldmark.git
    module: github.com/yuin/goldmark
    ref:
      go-version: v1.7.17
      git-ref: v1.7.17-0-gcb46bbc4eca29d55aa9721e04ad207c23ccc44f9
      explicit: true
  - kind: go_module
    url: https://go.googlesource.com/net
    module: golang.org/x/net
    ref:
      go-version: v0.52.0
      git-ref: v0.52.0-0-g316e20ce34d380337f7983808c26948232e16455
      explicit: true
  - kind: go_module
    url: https://go.googlesource.com/sync
    module: golang.org/x/sync
    ref:
      go-version: v0.20.0
      git-ref: v0.20.0-0-gec11c4a93de22cde2abe2bf74d70791033c2464c
      explicit: true
  - kind: go_module
    url: https://go.googlesource.com/sys
    module: golang.org/x/sys
    ref:
      go-version: v0.42.0
      git-ref: v0.42.0-0-geaaaaee1dc1aacededf4a89bc4544558f425d5f1
      explicit: true
  # go_module 2.3.1 cannot track the dotted prerelease v4.0.0-rc.3.
  - kind: tar
    url: github:yaml/go-yaml/archive/e99d6a6e928a797feb752a3f839e0a7e45a46ddc.tar.gz
    ref: 224cceda11efd39ed3efc116d090871341133f0258638c23724d5d7a1cbf19e2
    directory: vendor/go.yaml.in/yaml/v4
  - kind: local
    path: elements/lab-runner/files/actionlint-modules.txt

config:
  build-commands:
    - mv -f actionlint-modules.txt vendor/modules.txt
    - |
      go build -trimpath -ldflags "-s -w -X github.com/rhysd/actionlint.version=%{actionlint_version}" \
        -o actionlint ./cmd/actionlint
    - |
      version="$(./actionlint --version)"
      echo "$version"
      test "${version%%$'\n'*}" = "%{actionlint_version}"

  install-commands:
    - install -Dm755 actionlint "%{install-root}%{bindir}/actionlint"
