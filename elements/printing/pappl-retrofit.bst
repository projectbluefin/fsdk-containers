kind: manual
description: pappl-retrofit, the CUPS driver retrofit layer for PAPPL printer applications.

# Pin a reviewed master commit for fixes newer than the 1.0b3 release.
# `just track printing/pappl-retrofit.bst` moves it to master's HEAD;
# review the upstream diff like any other bump.
sources:
- kind: git_repo
  url: github:OpenPrinting/pappl-retrofit.git
  track: master
  ref: c05249d7c5778d0543543aa9b43a7585e70d16e4
# child-log-relay.patch is upstream commit 76003c6. Filters run in fork()ed
# children of the threaded application, and their log calls took PAPPL locks
# another thread could hold at fork() time, so a print job could freeze
# before its last bytes were sent (#788). Drop the patch once the pin contains
# 76003c6.
- kind: patch_queue
  path: patches/printing/pappl-retrofit

build-depends:
- freedesktop-sdk.bst:public-stacks/buildsystem-autotools.bst

depends:
- printing/pappl.bst
- freedesktop-sdk.bst:components/cups.bst
- freedesktop-sdk.bst:components/libcupsfilters.bst
- freedesktop-sdk.bst:components/libppd.bst

config:
  configure-commands:
  - ./autogen.sh
  - ./configure --prefix=/usr --libdir="%{libdir}"
  build-commands:
  - make -j2
  # Upstream's regression test for child-log-relay.patch.
  - make check check_PROGRAMS=test_child_log TESTS=test_child_log VERBOSE=1
  install-commands:
  - make DESTDIR="%{install-root}" install

public:
  bst:
    split-rules:
      devel:
        (>):
        # The default devel rule only matches the .pc files, so the empty
        # directory would survive a runtime-only compose.
        - '%{libdir}/pkgconfig'
