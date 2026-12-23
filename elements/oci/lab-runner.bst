# DO NOT EDIT. Generated from catalog/lab-runner.yaml by
# scripts/generate_image_elements.py (oci).
# Change the record, then run: just catalog-write

kind: script

build-depends:
  - freedesktop-sdk.bst:bootstrap/bash.bst
  - freedesktop-sdk.bst:bootstrap/coreutils.bst
  - freedesktop-sdk.bst:components/oci-builder.bst
  - base/base-init-script.bst
  - filename: lab-runner/lab-runner-runtime.bst
    config:
      location: /layer

variables:
  (@):
    - include/slim.yml
    - include/slim-git.yml
    - include/slim-python.yml
    - include/fsdk-version.yml

config:
  commands:
    - "%{slim-shell-enabled-commands}"
    - "%{slim-git-commands}"
    - "%{slim-python-commands}"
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
        layer: /layer
        comment: "fsdk-containers lab-runner image"
        config:
          Entrypoint: ['/usr/bin/bash']
          Env: ['PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin']
          User: '65532:65532'
          Labels:
            'org.opencontainers.image.title': 'lab-runner'
            'org.opencontainers.image.description': 'Shell-enabled CI utility container carved from freedesktop-sdk — bash, curl, git, jq, python3, openssh'
            'org.opencontainers.image.vendor': 'Project Bluefin'
            'org.opencontainers.image.licenses': 'Apache-2.0'
            'org.opencontainers.image.url': 'https://github.com/projectbluefin/fsdk-containers'
            'org.opencontainers.image.source': 'https://github.com/projectbluefin/fsdk-containers'
            'io.artifacthub.package.readme-url': 'https://raw.githubusercontent.com/projectbluefin/fsdk-containers/main/README.md'
            'io.artifacthub.package.logo-url': 'https://projectbluefin.io/logo.png'
            'io.artifacthub.package.license': 'Apache-2.0'
            'io.artifacthub.package.maintainers': '[{"name":"Project Bluefin","email":"maintainers@projectbluefin.io"}]'
            'io.artifacthub.package.keywords': 'freedesktop-sdk,bluefin,ci'
            'io.artifacthub.package.category': 'integration-delivery'
        index-annotations:
          'org.opencontainers.image.ref.name': 'ghcr.io/projectbluefin/lab-runner:%{fsdk-version}'
      EOF
