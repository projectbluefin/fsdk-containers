# DO NOT EDIT. Generated from catalog/valkey.yaml by
# scripts/generate_image_elements.py (stack).
# Change the record, then run: just catalog-write

kind: stack
description: Distroless Valkey in-memory key-value store built on freedesktop-sdk

depends:
  - base/base-stack.bst
  - valkey/valkey.bst
