# DO NOT EDIT. Generated from catalog/nfs-ganesha.yaml by
# scripts/generate_image_elements.py (oci).
# Change the record, then run: just catalog-write

kind: script

build-depends:
  - freedesktop-sdk.bst:bootstrap/bash.bst
  - freedesktop-sdk.bst:bootstrap/coreutils.bst
  - freedesktop-sdk.bst:components/oci-builder.bst
  - base/base-init-script.bst
  - filename: nfs-ganesha/nfs-ganesha-runtime.bst
    config:
      location: /layer
  - filename: oci/base.bst
    config:
      location: /parent

variables:
  (@):
    - include/slim.yml
    - include/fsdk-version.yml

config:
  commands:
    - "%{slim-distroless-commands}"
    - |
      rm -rf /layer/usr/share/misc/magic.mgc /layer/usr/share/bash-completion
      rm -f /layer/usr/bin/{bits,blkid,blkpr,blockdev,cal,capsh,chcpu,chmem,choom,chrt} \
        /layer/usr/bin/{col,colcrt,colrm,column,copyfilerange,coresched,ctrlaltdel} \
        /layer/usr/bin/{econftool,eject,enosys,exch,fadvise,fallocate,file,fincore} \
        /layer/usr/bin/{findfs,findmnt,flock,getcap,getino,getopt,getpcaps,hardlink} \
        /layer/usr/bin/{hexdump,hwclock,i386,ionice,ipcmk,ipcrm,ipcs,irqtop,isosize} \
        /layer/usr/bin/{last,lastb,lastlog2,ldattach,linux32,linux64,logger,look} \
        /layer/usr/bin/{lsblk,lsclocks,lscpu,lsfd,lsipc,lsirq,lslocks,lsmem,lsns} \
        /layer/usr/bin/{mcookie,mesg,more,mountpoint,namei,nsenter,openssl,pipesz} \
        /layer/usr/bin/{prlimit,readprofile,rename,renice,rev,rfkill,rtcwake,script} \
        /layer/usr/bin/{scriptlive,scriptreplay,setarch,setcap,setpgid,setsid,setterm} \
        /layer/usr/bin/{sqlite3,swaplabel,taskset,uclampset,ul,uname26,unshare,unzstd} \
        /layer/usr/bin/{utmpdump,uuidd,uuidgen,uuidparse,waitpid,wdctl,whereis,x86_64} \
        /layer/usr/bin/{zramctl,zstd,zstdcat,zstdgrep,zstdless,zstdmt}
      chmod 1777 /layer/run/ganesha /layer/var/lib/nfs/ganesha
    - |
      if [ -d /initial_scripts ]; then
        for i in /initial_scripts/*; do
          "${i}" /layer
        done
      fi
    - |
      cd "%{install-root}"
      build-oci <<EOF
      mode: oci
      gzip: disabled
      images:
      - os: linux
        architecture: "%{go-arch}"
        parent:
          image: /parent
        layer: /layer
        comment: "fsdk-containers nfs-ganesha image"
        config:
          Entrypoint: ['/usr/bin/ganesha.nfsd', '-F', '-L', 'STDERR']
          User: '65532:65532'
          Labels:
            'org.opencontainers.image.title': 'nfs-ganesha'
            'org.opencontainers.image.description': 'Distroless NFS-Ganesha userspace NFSv4 server built on freedesktop-sdk'
            'org.opencontainers.image.vendor': 'Project Bluefin'
            'org.opencontainers.image.licenses': 'Apache-2.0'
            'org.opencontainers.image.url': 'https://github.com/projectbluefin/fsdk-containers'
            'org.opencontainers.image.source': 'https://github.com/projectbluefin/fsdk-containers'
            'io.artifacthub.package.readme-url': 'https://raw.githubusercontent.com/projectbluefin/fsdk-containers/main/README.md'
            'io.artifacthub.package.logo-url': 'https://projectbluefin.io/logo.png'
            'io.artifacthub.package.license': 'Apache-2.0'
            'io.artifacthub.package.maintainers': '[{"name":"Project Bluefin","email":"maintainers@projectbluefin.io"}]'
            'org.opencontainers.image.base.name': 'ghcr.io/projectbluefin/base:%{fsdk-version}'
            'io.artifacthub.package.keywords': 'distroless,freedesktop-sdk,bluefin,nfs-ganesha,nfs'
            'io.artifacthub.package.category': 'integration-delivery'
        index-annotations:
          'org.opencontainers.image.ref.name': 'ghcr.io/projectbluefin/nfs-ganesha:%{fsdk-version}'
      EOF
