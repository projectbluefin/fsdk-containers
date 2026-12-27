# DO NOT EDIT. Generated from catalog/nginx.yaml by
# scripts/generate_image_elements.py (compose).
# Change the record, then run: just catalog-write

kind: compose
description: Chisel the nginx stack down to runtime-only, distroless.

build-depends:
  - nginx/nginx-stack.bst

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
