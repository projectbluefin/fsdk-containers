kind: manual
description: Compile headless KVM+slirp QEMU system emulator and qemu-img for lab-runner.

sources:
- kind: tar
  url: https://download.qemu.org/qemu-%{qemu_version}.tar.xz
  ref: 2ec793f6eb71425797906837e05f7539df2ba580810d5bcfcbb06f2dc9b07458

build-depends:
- freedesktop-sdk.bst:public-stacks/runtime-gnu.bst
- freedesktop-sdk.bst:components/pkg-config.bst
- freedesktop-sdk.bst:components/python3.bst
- freedesktop-sdk.bst:components/python3-distlib.bst
- freedesktop-sdk.bst:components/python3-setuptools.bst
- freedesktop-sdk.bst:components/python3-packaging.bst
- freedesktop-sdk.bst:components/python3-wheel.bst
- freedesktop-sdk.bst:components/python3-pip.bst
- freedesktop-sdk.bst:components/ninja.bst
- freedesktop-sdk.bst:components/meson.bst
- freedesktop-sdk.bst:components/grep.bst
- freedesktop-sdk.bst:components/sed.bst
- freedesktop-sdk.bst:components/gcc.bst
- freedesktop-sdk.bst:components/diffutils.bst
- freedesktop-sdk.bst:components/make.bst
- freedesktop-sdk.bst:components/which.bst

depends:
- freedesktop-sdk.bst:components/glib.bst
- freedesktop-sdk.bst:components/pixman.bst
- freedesktop-sdk.bst:components/libslirp.bst
- freedesktop-sdk.bst:components/dtc.bst

variables:
  strip-binaries: ""
  # renovate: datasource=custom.qemu-downloads depName=qemu extractVersion=qemu-(?<version>[0-9][^/]*)\.tar\.xz$
  qemu_version: 11.1.4
  hardening-flags: ""
  qemu-target: ""
  (?):
  - arch == "x86_64":
      hardening-flags: "-fstack-protector-strong -fstack-clash-protection -D_FORTIFY_SOURCE=3 -fcf-protection=full"
      qemu-target: "x86_64-softmmu"
  - arch == "aarch64":
      hardening-flags: "-fstack-protector-strong -fstack-clash-protection -D_FORTIFY_SOURCE=3 -mbranch-protection=standard"
      qemu-target: "aarch64-softmmu"

config:
  configure-commands:
  - |
    ./configure \
      --prefix=/usr \
      --extra-cflags="%{hardening-flags}" \
      --enable-system \
      --target-list="%{qemu-target}" \
      --disable-user \
      --enable-tools \
      --enable-kvm \
      --enable-slirp \
      --enable-tpm \
      --disable-docs \
      --disable-download \
      --disable-guest-agent \
      --disable-werror \
      --disable-sdl \
      --disable-gtk \
      --disable-vnc \
      --disable-virtfs \
      --disable-vde \
      --disable-brlapi \
      --disable-cap-ng \
      --disable-curl \
      --disable-libiscsi \
      --disable-libnfs \
      --disable-mpath \
      --disable-numa \
      --disable-opengl \
      --disable-rbd \
      --disable-rdma \
      --disable-spice \
      --disable-usb-redir \
      --disable-vhost-net \
      --disable-vte \
      --disable-xen \
      --audio-drv-list=

  build-commands:
  - |
    ninja -C build

  install-commands:
  - |
    DESTDIR="%{install-root}" ninja -C build install
