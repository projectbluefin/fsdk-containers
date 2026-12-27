# DO NOT EDIT. Generated from catalog/postgres.yaml by
# scripts/generate_image_elements.py (stack).
# Change the record, then run: just catalog-write

kind: stack
description: Distroless PostgreSQL database server built on freedesktop-sdk

depends:
  - base/base-stack.bst
  - postgres/postgres.bst
