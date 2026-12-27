# DO NOT EDIT. Generated from catalog/nginx.yaml by
# scripts/generate_image_elements.py (stack).
# Change the record, then run: just catalog-write

kind: stack
description: Distroless nginx HTTP server and reverse proxy built on freedesktop-sdk

depends:
  - base/base-stack.bst
  - nginx/nginx.bst
