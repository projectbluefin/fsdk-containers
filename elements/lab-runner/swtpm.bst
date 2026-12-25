kind: autotools
description: Build swtpm (software TPM 2.0 emulator) from source for lab-runner

build-depends:
- freedesktop-sdk.bst:public-stacks/buildsystem-autotools.bst
- freedesktop-sdk.bst:components/pkg-config.bst
- freedesktop-sdk.bst:components/gawk.bst

depends:
- lab-runner/libtpms.bst
- freedesktop-sdk.bst:components/glib.bst
- freedesktop-sdk.bst:components/gnutls.bst
- freedesktop-sdk.bst:components/json-glib.bst
- freedesktop-sdk.bst:components/libseccomp.bst
- freedesktop-sdk.bst:components/libtasn1.bst
- freedesktop-sdk.bst:components/openssl.bst

variables:
  # renovate: datasource=github-releases depName=stefanberger/swtpm
  swtpm_version: 0.10.2
  # swtpm's autogen.sh runs autoreconf in the source tree.
  build-dir: ''
  autogen: NOCONFIGURE=1 ./autogen.sh
  conf-local: >-
    --without-cuse
    --without-selinux
    --with-seccomp
    --with-gnutls
    --with-openssl
    --with-tss-user=root
    --with-tss-group=root
    --enable-hardening
    --disable-tests

sources:
- kind: tar
  url: "github:stefanberger/swtpm/archive/refs/tags/v%{swtpm_version}.tar.gz"
  ref: f61cf6f1e9bbcb4cefb30b70cafaf1c4df54c6961e65cfa63830e8ad0e220134
