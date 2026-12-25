kind: autotools
description: Build libtpms from source for swtpm in lab-runner

build-depends:
- freedesktop-sdk.bst:public-stacks/buildsystem-autotools.bst
- freedesktop-sdk.bst:components/pkg-config.bst

depends:
- freedesktop-sdk.bst:components/openssl.bst

variables:
  # renovate: datasource=github-releases depName=stefanberger/libtpms
  libtpms_version: 0.10.3
  # libtpms's autogen.sh runs autoreconf in the source tree.
  build-dir: ''
  autogen: NOCONFIGURE=1 ./autogen.sh
  conf-local: >-
    --with-tpm2
    --with-openssl
    --disable-static

public:
  bst:
    split-rules:
      devel:
        (>):
        - '%{libdir}/libtpms.so'

sources:
- kind: tar
  url: "github:stefanberger/libtpms/archive/refs/tags/v%{libtpms_version}.tar.gz"
  ref: 624b1bb12f0c491c1bcad7ea5255997a3b2620a05daae3d6ad0f803891cb4723
