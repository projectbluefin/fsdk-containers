kind: manual
description: Stage objcopy from FSDK binutils without pulling the full devel split-domain.

build-depends:
- freedesktop-sdk.bst:public-stacks/runtime-gnu.bst
- freedesktop-sdk.bst:components/binutils.bst
- freedesktop-sdk.bst:bootstrap/coreutils.bst

depends:
- freedesktop-sdk.bst:components/binutils.bst

variables:
  strip-binaries: ""

config:
  install-commands:
  - |
    install -Dm755 /usr/bin/objcopy "%{install-root}/usr/bin/objcopy"
