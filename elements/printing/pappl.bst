kind: manual
description: PAPPL, the printer application framework, built against the printing stack's CUPS.

# Shared by every printer application consuming printing/base.bst. The
# compiled-in state/socket dirs are only used when a PAPPL app runs as root
# (state in /var/lib/<app>.state, spool in /var/spool/<app>, socket in
# /run/<app>.sock, where <app> is the application's own base name). The
# printer application images run as nonroot, so these are neutral defaults,
# not per-application paths.
sources:
- kind: git_repo
  url: github:michaelrsweet/pappl.git
  # renovate: datasource=github-tags depName=michaelrsweet/pappl
  track: v1.4.13
  ref: v1.4.13-0-g33e5c2fd340d4b65631e60df235ae744551df8d5
# listener-pause.patch is the v1.4.x fix for michaelrsweet/pappl#457: v1.4.13
# paused the listening sockets after every accepted client, so each new
# connection waited for the 30-second poll timeout. The fix is upstream commit
# b96c430, not yet in a release (newest upstream tag is v1.4.13). Drop the patch
# once a release containing b96c430 is pinned.
# The security-*.patch files are upstream v1.4.x fixes for crashes and hangs a
# print client can trigger, also not in a release yet. Drop 1 to 3 once a release
# containing their commits is pinned. security-4 has local changes, so check it
# against the new release first. The commits and the check are in
# docs/skills/printing-base/references/pappl-security-backports.md.
- kind: patch_queue
  path: patches/printing/pappl

build-depends:
- freedesktop-sdk.bst:public-stacks/buildsystem-autotools.bst

depends:
- freedesktop-sdk.bst:components/avahi-libs.bst
- freedesktop-sdk.bst:components/cups.bst
- freedesktop-sdk.bst:components/gnutls.bst
- freedesktop-sdk.bst:components/jpeg.bst
- freedesktop-sdk.bst:components/libpng.bst
- freedesktop-sdk.bst:components/libusb.bst

config:
  configure-commands:
  - |
    ./configure \
      --prefix=/usr \
      --libdir="%{libdir}" \
      --disable-libpam \
      --disable-static \
      --enable-shared \
      --enable-libjpeg \
      --enable-libpng \
      --enable-libusb \
      --with-dnssd=avahi \
      --with-tls=gnutls \
      --with-papplstatedir=/var \
      --with-papplsockdir=/run
  build-commands:
  - make -j2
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
