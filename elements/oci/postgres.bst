# DO NOT EDIT. Generated from catalog/postgres.yaml by
# scripts/generate_image_elements.py (oci).
# Change the record, then run: just catalog-write

kind: script

build-depends:
  - freedesktop-sdk.bst:bootstrap/bash.bst
  - freedesktop-sdk.bst:bootstrap/coreutils.bst
  - freedesktop-sdk.bst:components/oci-builder.bst
  - base/base-init-script.bst
  - filename: postgres/postgres-runtime.bst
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
      # postgres requires PGDATA to be owned by the image user, and the build
      # sandbox cannot chown to it. Ship only a writable parent so data/ is not
      # pre-created as root and can be created or mounted owned by UID 65532.
      mkdir -p /layer/var/lib/postgresql
      rm -rf /layer/var/lib/postgresql/data
      chmod 0777 /layer/var/lib/postgresql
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
        comment: "fsdk-containers postgres image"
        config:
          Entrypoint: ['/usr/bin/postgres', '-D', '/var/lib/postgresql/data']
          User: '65532:65532'
          Labels:
            'org.opencontainers.image.title': 'postgres'
            'org.opencontainers.image.description': 'Distroless PostgreSQL database server built on freedesktop-sdk'
            'org.opencontainers.image.vendor': 'Project Bluefin'
            'org.opencontainers.image.licenses': 'Apache-2.0'
            'org.opencontainers.image.url': 'https://github.com/projectbluefin/fsdk-containers'
            'org.opencontainers.image.source': 'https://github.com/projectbluefin/fsdk-containers'
            'io.artifacthub.package.readme-url': 'https://raw.githubusercontent.com/projectbluefin/fsdk-containers/main/README.md'
            'io.artifacthub.package.logo-url': 'https://projectbluefin.io/logo.png'
            'io.artifacthub.package.license': 'Apache-2.0'
            'io.artifacthub.package.maintainers': '[{"name":"Project Bluefin","email":"maintainers@projectbluefin.io"}]'
            'org.opencontainers.image.base.name': 'ghcr.io/projectbluefin/base:%{fsdk-version}'
            'io.artifacthub.package.keywords': 'distroless,freedesktop-sdk,bluefin,postgres,postgresql'
            'io.artifacthub.package.category': 'integration-delivery'
        index-annotations:
          'org.opencontainers.image.ref.name': 'ghcr.io/projectbluefin/postgres:%{fsdk-version}'
      EOF
