# DO NOT EDIT. Generated from catalog/nfs-ganesha.yaml by
# scripts/generate_image_elements.py (stack).
# Change the record, then run: just catalog-write

kind: stack
description: Distroless NFS-Ganesha userspace NFSv4 server built on freedesktop-sdk

depends:
  - base/base-stack.bst
  - nfs-ganesha/nfs-ganesha.bst
