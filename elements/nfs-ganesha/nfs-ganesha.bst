kind: manual
description: |
  Build NFS-Ganesha userspace NFSv4 server (FSAL VFS only) from the official
  upstream release tarballs for the distroless nfs-ganesha image.

  Modeled on izdock/nfs-ganesha's VFS build recipe, adapted for a shell-free
  distroless NFSv4-only container:
  - Pure NFSv4.0/4.1/4.2 on TCP port 2049 (NFSv3, NLM, RQUOTA, rpcbind,
    D-Bus, GSS, LTTng, and cluster FSALs all disabled).
  - -DALLOCATOR=libc (FSDK glibc).
  - -DUSE_MONITORING=ON (bundles header-only prometheus-cpp-lite).
  - -DUSE_NFSIDMAP=OFF (numeric owners + /etc/passwd, no nfs-utils).
  - ACLs OFF (avoids per-file ACL RPC overhead in `ls -l`), with
    -Wl,--no-as-needed,-lacl linker flag for Ganesha's src/os/linux/acl.c.

sources:
- kind: tar
  url: github:nfs-ganesha/nfs-ganesha/archive/refs/tags/V%{ganesha_version}.tar.gz
  ref: 9469f799a535f846435abadce929f7f1073f0f98e37863fe52eb2fec77805c11
- kind: tar
  url: github:nfs-ganesha/ntirpc/archive/refs/tags/v%{ntirpc_version}.tar.gz
  ref: 60f1101e9241660e27da71342b8e2b8c07912b9c67b278bcce084adf363d19dc
  directory: src/libntirpc
- kind: tar
  url: github:biaks/prometheus-cpp-lite/archive/%{prometheus_cpp_lite_commit}.tar.gz
  ref: f115ff5ba0194358a4784912b103521804db435f75a9cfa52bc4df3b1aa9e7b8
  directory: src/libntirpc/src/monitoring/prometheus-cpp-lite

build-depends:
- freedesktop-sdk.bst:public-stacks/runtime-gnu.bst
- freedesktop-sdk.bst:components/gcc.bst
- freedesktop-sdk.bst:components/cmake.bst
- freedesktop-sdk.bst:components/ninja.bst
- freedesktop-sdk.bst:components/bison.bst
- freedesktop-sdk.bst:components/flex.bst
- freedesktop-sdk.bst:components/pkg-config.bst
- freedesktop-sdk.bst:components/sed.bst
- freedesktop-sdk.bst:components/grep.bst
- freedesktop-sdk.bst:components/gawk.bst
- freedesktop-sdk.bst:bootstrap/coreutils.bst

depends:
- freedesktop-sdk.bst:components/liburcu.bst
- freedesktop-sdk.bst:components/libcap.bst
- freedesktop-sdk.bst:bootstrap/acl.bst
- freedesktop-sdk.bst:components/util-linux.bst
- freedesktop-sdk.bst:components/openssl.bst

variables:
  strip-binaries: ""
  # renovate: datasource=github-tags depName=nfs-ganesha/nfs-ganesha extractVersion=^V(?<version>.+)$
  ganesha_version: "15.12"
  # renovate: datasource=github-tags depName=nfs-ganesha/ntirpc extractVersion=^v(?<version>.+)$
  ntirpc_version: "15.11"
  prometheus_cpp_lite_commit: "48d09c45ee6deb90e02579b03037740e1c01fd27"
  hardening-flags: ""
  (?):
  - arch == "x86_64":
      hardening-flags: "-fstack-protector-strong -fstack-clash-protection -D_FORTIFY_SOURCE=3 -fcf-protection=full"
  - arch == "aarch64":
      hardening-flags: "-fstack-protector-strong -fstack-clash-protection -D_FORTIFY_SOURCE=3 -mbranch-protection=standard"

environment:
  MAXJOBS: "%{max-jobs}"
environment-nocache:
- MAXJOBS

config:
  configure-commands:
  - |
    cmake -S src -B build -G Ninja \
      -DCMAKE_BUILD_TYPE=Release \
      -Wno-dev \
      -DCMAKE_INSTALL_PREFIX=/usr \
      -DCMAKE_INSTALL_SBINDIR=bin \
      -DCMAKE_INSTALL_LIBDIR="%{libdir}" \
      -DLIB_INSTALL_DIR="%{libdir}" \
      -DCMAKE_INSTALL_RPATH="%{libdir}" \
      -DUSE_FSAL_CEPH=OFF \
      -DUSE_FSAL_GLUSTER=OFF \
      -DUSE_FSAL_LUSTRE=OFF \
      -DUSE_FSAL_LIZARDFS=OFF \
      -DUSE_FSAL_SAUNAFS=OFF \
      -DUSE_FSAL_XFS=OFF \
      -DUSE_FSAL_GPFS=OFF \
      -DUSE_FSAL_RGW=OFF \
      -DUSE_FSAL_KVSFS=OFF \
      -DUSE_FSAL_PROXY_V3=OFF \
      -DUSE_FSAL_PROXY_V4=OFF \
      -DRADOS_URLS=OFF \
      -DUSE_RADOS_RECOV=OFF \
      -D_MSPAC_SUPPORT=OFF \
      -DUSE_GSS=OFF \
      -DUSE_LTTNG=OFF \
      -DUSE_ADMIN_TOOLS=OFF \
      -DUSE_GUI_ADMIN_TOOLS=OFF \
      -DUSE_MAN_PAGE=OFF \
      -DUSE_UNWIND=OFF \
      -DUSE_DBUS=OFF \
      -DUSE_NFS3=OFF \
      -DUSE_NLM=OFF \
      -DUSE_RQUOTA=OFF \
      -DRPCBIND=OFF \
      -DUSE_MONITORING=ON \
      -DUSE_NFSIDMAP=OFF \
      -DALLOCATOR=libc \
      -DENABLE_VFS_POSIX_ACL=OFF \
      -DENABLE_RFC_ACL=OFF \
      -DUSE_NFSACL3=OFF \
      -DCMAKE_C_FLAGS="%{hardening-flags}" \
      -DCMAKE_CXX_FLAGS="%{hardening-flags}" \
      -DCMAKE_EXE_LINKER_FLAGS="-Wl,-z,relro,-z,now -Wl,-z,noexecstack" \
      -DCMAKE_MODULE_LINKER_FLAGS="-Wl,-z,relro,-z,now -Wl,-z,noexecstack" \
      -DCMAKE_SHARED_LINKER_FLAGS="-Wl,-z,relro,-z,now -Wl,-z,noexecstack -Wl,--no-as-needed,-lacl"

  build-commands:
  - ninja -C build -j"${MAXJOBS}"

  install-commands:
  - DESTDIR="%{install-root}" ninja -C build install
  - |
    if [ -d "%{install-root}/usr/sbin" ] && [ ! -L "%{install-root}/usr/sbin" ]; then
      mkdir -p "%{install-root}/usr/bin"
      mv "%{install-root}/usr/sbin/"* "%{install-root}/usr/bin/" 2>/dev/null || true
      rmdir "%{install-root}/usr/sbin"
    fi
    if [ -d "%{install-root}/usr/lib64" ] && [ ! -L "%{install-root}/usr/lib64" ]; then
      mkdir -p "%{install-root}%{libdir}"
      cp -a "%{install-root}/usr/lib64/." "%{install-root}%{libdir}/"
      rm -rf "%{install-root}/usr/lib64"
    fi
  # Block scalars on purpose: in a plain scalar YAML folds "\<newline>" to
  # "\ ", which the shell reads as an escaped space glued to the next path.
  - |
    rm -rf "%{install-root}/usr/include" "%{install-root}/usr/share/doc" \
      "%{install-root}/usr/lib/systemd" "%{install-root}/etc/sysconfig" \
      "%{install-root}/etc/logrotate.d" "%{install-root}/etc/dbus-1"
  - |
    mkdir -p "%{install-root}/exports" "%{install-root}/run/ganesha" \
      "%{install-root}/var/lib/nfs/ganesha" "%{install-root}/etc/ganesha"
  - ln -sf /proc/mounts "%{install-root}/etc/mtab"
  # ntirpc looks its transports up here; ganesha.nfsd exits at startup when the
  # udp or tcp entry is missing, even though only TCP is served.
  - |
    cat > "%{install-root}/etc/netconfig" <<'EOF'
    udp        tpi_clts      v     inet     udp     -       -
    tcp        tpi_cots_ord  v     inet     tcp     -       -
    udp6       tpi_clts      v     inet6    udp     -       -
    tcp6       tpi_cots_ord  v     inet6    tcp     -       -
    EOF
  - |
    cat > "%{install-root}/etc/ganesha/ganesha.conf" <<'EOF'
    # Secure-by-default starting point: denies export access until overridden
    # by mounting your own /etc/ganesha/ganesha.conf.
    NFS_Core_Param {
        Protocols = 4;
        NFS_Port = 2049;
        # PR_SET_IO_FLUSHER needs CAP_SYS_RESOURCE, which containers do not
        # get by default. Without this the server exits instead of warning.
        Allow_Set_Io_Flusher_Fail = true;
    }
    NFSv4 {
        Allow_Numeric_Owners = true;
    }
    EXPORT {
        Export_Id = 1;
        Path = /exports;
        Pseudo = /exports;
        Access_Type = None;
        Squash = Root_Squash;
        Protocols = 4;
        Transports = TCP;
        FSAL {
            Name = VFS;
        }
        # Grant access explicitly per client CIDR when overriding this config:
        # CLIENT {
        #     Clients = 10.0.0.0/8;
        #     Access_Type = RW;
        # }
    }
    EOF
