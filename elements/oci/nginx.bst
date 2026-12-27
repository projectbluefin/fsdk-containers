# DO NOT EDIT. Generated from catalog/nginx.yaml by
# scripts/generate_image_elements.py (oci).
# Change the record, then run: just catalog-write

kind: script

build-depends:
  - freedesktop-sdk.bst:bootstrap/bash.bst
  - freedesktop-sdk.bst:bootstrap/coreutils.bst
  - freedesktop-sdk.bst:components/oci-builder.bst
  - base/base-init-script.bst
  - filename: nginx/nginx-runtime.bst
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
      mkdir -p /layer/var/cache/nginx /layer/run
      chown -R 65532:65532 /layer/var/cache/nginx /layer/run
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
        comment: "fsdk-containers nginx image"
        config:
          Entrypoint: ['/usr/bin/nginx', '-g', 'daemon off;']
          User: '65532:65532'
          Labels:
            'org.opencontainers.image.title': 'nginx'
            'org.opencontainers.image.description': 'Distroless nginx HTTP server and reverse proxy built on freedesktop-sdk'
            'org.opencontainers.image.vendor': 'Project Bluefin'
            'org.opencontainers.image.licenses': 'Apache-2.0'
            'org.opencontainers.image.url': 'https://github.com/projectbluefin/fsdk-containers'
            'org.opencontainers.image.source': 'https://github.com/projectbluefin/fsdk-containers'
            'io.artifacthub.package.readme-url': 'https://raw.githubusercontent.com/projectbluefin/fsdk-containers/main/README.md'
            'io.artifacthub.package.logo-url': 'https://projectbluefin.io/logo.png'
            'io.artifacthub.package.license': 'Apache-2.0'
            'io.artifacthub.package.maintainers': '[{"name":"Project Bluefin","email":"maintainers@projectbluefin.io"}]'
            'org.opencontainers.image.base.name': 'ghcr.io/projectbluefin/base:%{fsdk-version}'
            'io.artifacthub.package.keywords': 'distroless,freedesktop-sdk,bluefin,nginx'
            'io.artifacthub.package.category': 'integration-delivery'
        index-annotations:
          'org.opencontainers.image.ref.name': 'ghcr.io/projectbluefin/nginx:%{fsdk-version}'
      EOF
