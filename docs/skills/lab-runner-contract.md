---
name: lab-runner-contract
version: "1.0"
last_updated: 2026-09-20
id: lab-runner-contract
one_line_purpose: Define the lab-runner tool contract that just verify enforces.
entry_point: docs/skills/lab-runner-contract.md
category: ci-ops
mcp_compliance_level: partial
optimization_status: draft
status: active
dependencies: [container-standards]
tags: [lab-runner, contract, ci, tooling]
description: "The lab-runner shell-enabled capability contract — what ships, what is excluded. Use when adding or removing a tool in elements/lab-runner/."
metadata:
  type: policy
---

# Lab-Runner Capability Contract

`lab-runner` is the shell-enabled CI utility image for Argo Workflow steps — the
documented exception to distroless (see
[container-standards.md](container-standards.md), which states the policy; this
file is the authoritative tool inventory). The enforced gates live in the
Justfile `verify` recipe — **if this file and `just verify` disagree, the gate
is right and this file is stale.** All additions/removals update this file and
the gate in the same commit.

## Included

Sourced from `elements/lab-runner/lab-runner-stack.bst`:

| Tool | Source | Gated in `just verify` |
|------|--------|------------------------|
| bash, coreutils, terminfo db | base-stack | bash present; terminfo entries incl. `x/xterm-256color`, `t/tmux-256color`, `s/screen-256color`, `x/xterm-ghostty` |
| curl, git, jq, python3 (+pyyaml), openssh | FSDK components | — |
| diffutils (`diff`, `cmp`, `diff3`), file, findutils (`find`, `xargs`), gawk, gzip, less, patch, procps, tar, which | FSDK components | standard-userland gate (all named commands); gzip additionally via a real `.tar.gz` round trip (#74) |
| shellcheck, hadolint, actionlint | `lab-runner/*.bst` | linter-suite gate (all three execute) |
| argo, just, kubectl, virtctl | `lab-runner/*.bst` | CLI-contract gate (`--entrypoint` execution) |
| yq | `lab-runner/yq.bst` | — |
| nginx | `lab-runner/nginx.bst` | — |
| zstd | `freedesktop-sdk.bst:components/zstd.bst` | `zstd` compress/decompress round-trip |
| util-linux (`sfdisk`, `losetup`, `lsblk`, `mount`) | `freedesktop-sdk.bst:components/util-linux-full.bst` | standard-userland gate (all named commands); `sfdisk` partition-table round-trip on a temp file |
| mtools (`mcopy`, `mmd`, `mformat`) | `freedesktop-sdk.bst:components/mtools.bst` | `mformat`/`mmd`/`mcopy` round-trip on a temp FAT image |
| gnupg (`gpg`, `gpgv`) | `freedesktop-sdk.bst:components/gnupg.bst` | standard-userland gate; `gpgv --version` |
| binutils (`objcopy`) | `lab-runner/objcopy.bst` | standard-userland gate; `objcopy --version` |
| dosfstools (`mkfs.vfat`), e2fsprogs (`mkfs.ext4`), xfsprogs (`mkfs.xfs`) | `freedesktop-sdk.bst:components/dosfstools.bst`, `e2fsprogs.bst`, `xfsprogs.bst` | standard-userland gate; `mkfs.vfat` on a temp FAT image; `mkfs.xfs -q` on a 300 MiB sparse image |
| helm | `lab-runner/helm.bst` | standard-userland gate; `helm version --short` |
| oras | `lab-runner/oras.bst` | standard-userland gate; `oras version` |
| headless KVM+slirp+TPM QEMU (`qemu-system-<arch>`, `qemu-img`) | `lab-runner/qemu.bst` | `qemu-img` in standard-userland gate; `qemu-system-<arch> --version` and `-tpmdev help` emulator check |
| swtpm (`swtpm`, `swtpm_setup`, `libtpms`) | `lab-runner/swtpm.bst` | standard-userland gate; `swtpm --version` and `swtpm_setup --version` |
| Secure Boot OVMF firmware | `freedesktop-sdk.bst:components/ovmf-maybe.bst` | non-empty `OVMF_CODE.fd`/`OVMF_VARS.fd` (x86_64) or `QEMU_EFI.fd`/`QEMU_VARS.fd` (aarch64) under `/usr/share/ovmf/` (upstream FSDK builds only this Secure Boot variant — no `OVMF_CODE_INSECURE.fd` or `OVMF_VARS_FOREIGN.fd`) |

`gzip` is not optional beside `tar`: GNU tar execs the `gzip` binary for
`.tar.gz` streams, so `tar --version` passing says nothing about `tar -xzf`
(#87). The gate therefore round-trips a real archive.

## Explicitly excluded

Re-adding one of these requires new rationale here first.

| Tool | Reason |
|------|--------|
| pre-commit | Framework overhead for single-step CI; hooks belong in the checkout environment, not the runner |
| Any runtime package manager (apk/apt/dnf/pip) | Shell-enabled does not mean mutable; a missing tool is a contract change, not a runtime install |

## Not machine-readable (yet)

Issue #94 asks for a `capabilities.yml` that *generates* the gate's tool lists
instead of hardcoded `for tool in ...` loops in the Justfile. Until that lands,
this markdown is the contract and the Justfile loops are the enforcement.

## Red Flags

- A tool added to `lab-runner-stack.bst` with no row here, or a row here whose
  tool is not in the stack.
- A `--version`-only probe for a tool with pluggable back-ends (compressors,
  sandboxing) — probe the operation end to end (#87, #109).

## Verification

- [ ] Every row's tool appears in `lab-runner-stack.bst` and vice versa.
- [ ] `just verify` green for lab-runner on both architectures.
- [ ] Contract and gate changed in the same commit.
