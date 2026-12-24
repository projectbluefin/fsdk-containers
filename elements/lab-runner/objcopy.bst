kind: manual
description: Stage objcopy and its binutils runtime libraries without pulling the full devel split-domain.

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
    install -d "%{install-root}%{libdir}"
    for lib in "%{libdir}"/libbfd-*.so "%{libdir}"/libopcodes-*.so "%{libdir}"/libsframe.so.* "%{libdir}"/libctf.so.*; do
      [ -e "${lib}" ] || continue
      cp -a "${lib}" "%{install-root}%{libdir}/"
    done
