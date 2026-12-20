# DO NOT EDIT. Generated from catalog/nfs-ganesha.yaml by
# scripts/generate_image_elements.py (compose).
# Change the record, then run: just catalog-write

kind: compose
description: Chisel the nfs-ganesha stack down to runtime-only, distroless.

build-depends:
  - nfs-ganesha/nfs-ganesha-stack.bst

config:
  exclude:
    - debug
    - devel
    - doc
    - locale
    - shells
    - static-blocklist
    - tests
    - vm-only
