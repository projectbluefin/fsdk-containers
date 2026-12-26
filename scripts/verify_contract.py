#!/usr/bin/env python3
"""Derive an image's verification contract from its catalog record.

The Justfile shells out to this so that adding an image never means editing a
case statement. Emits shell-quoted values for `eval`.

Usage:
    python3 scripts/verify_contract.py <image> --env
"""
from __future__ import annotations

import argparse
import shlex

import catalog

# Paths that must never appear in a distroless rootfs listing. These encode the
# five gates just verify has always applied, plus the leak checks the factory
# design calls for.
FORBIDDEN = {
    "no-shell": r"(^|/)(ba)?sh$",
    "no-sanitizers": r"/lib(asan|tsan|lsan|ubsan|hwasan|gfortran)\.so",
    "no-locale-archive": (
        r"usr/lib(/[^/]*)?/locale/(locale-archive$|en_US\.utf8/)|usr/share/i18n/charmaps/"
        r"|/(localedef|sln|iconvconfig|ldconfig|pcre2test|pcre2grep)$"
        r"|libpcre2-(16|32|posix)\.so"
    ),
    # Separated DWARF leaks the `debug` split domain too (same trap as bash
    # escaping `shells`): base-runtime.bst and static-runtime.bst list `debug`
    # under compose exclude:, yet ~905 KB still shipped in every base-derived
    # image. include/slim.yml now `rm`s it, so nothing at runtime reads
    # separated DWARF and the gate is satisfiable. Enforced on distroless
    # images only (DISTROLESS_ONLY_GATES) -- lab-runner never had this gate,
    # and adding one for it would be a new behaviour that plan forbids.
    "no-debug-symbols": r"^usr/lib/debug/",
    # Base userland (coreutils, glibc tools, SELinux/acl/attr CLIs, ncurses
    # tools, p11-kit/ca-trust CLIs) is removed by include/slim.yml. One
    # representative per source package: a regression re-adds a package, not
    # a single file.
    "no-base-userland": (
        r"^usr/bin/(ls|getent|setenforce|getfacl|infocmp|p11-kit|update-ca-trust)$"
        r"|^usr/libexec/(coreutils|p11-kit)/"
    ),
    # NOT YET ENABLED -- belongs to the Phase 3 pruning plan, which is what
    # makes it satisfiable:
    #   "no-element-names": r"\.bst($|/)",
}

# Required of every DISTROLESS image regardless of record contents, because
# these are the repo's documented distroless contract ("slim by default; keep
# tzdata + common charsets + CA certs"), not per-image choices.
#
# They must NOT be derived from gates.require_paths. The old hand-written
# recipe applied both to every non-lab-runner image; deriving them per record
# silently dropped the tzdata check for `static`, whose record declares no
# require_paths. A gate that stops checking is the exact failure this task is
# most at risk of, so the baseline is unconditional for the kind.
#
# They are NOT applied to shell-enabled images: the old recipe put both checks
# in its non-lab-runner branch, so adding them to lab-runner would be a new
# gate it never had.
BASELINE_PATHS_DISTROLESS = [
    "usr/share/zoneinfo/UTC",
]

# The old recipe accepted EITHER of these CA paths, not one fixed path:
#   grep -qE '^etc/(pki/tls/certs/ca-bundle\.crt|ssl/certs/ca-certificates\.crt)$'
# Narrowing to a single path asserts something the old gate never asserted.
# At least one of these must be present in every distroless image.
BASELINE_ANY_PATHS_DISTROLESS = [
    "etc/pki/tls/certs/ca-bundle.crt",
    "etc/ssl/certs/ca-certificates.crt",
]

# Gates that the old recipe applied ONLY in its non-lab-runner branch. A
# shell-enabled image never had them, so applying them would be a new gate --
# a behaviour change, which this plan forbids.
DISTROLESS_ONLY_GATES = (
    "no-sanitizers",
    "no-locale-archive",
    "no-debug-symbols",
    "no-base-userland",
)


def gates_for(record: dict) -> dict:
    """The full verification contract for one image."""
    forbid = dict(FORBIDDEN)
    if record["kind"] == "shell-enabled":
        del forbid["no-shell"]
        for gate in DISTROLESS_ONLY_GATES:
            forbid.pop(gate, None)
    for gate, pattern in record.get("gates", {}).get("forbid", {}).items():
        if gate in forbid:
            raise ValueError(f"{record['name']}: gates.forbid may not redefine built-in gate {gate!r}")
        forbid[gate] = pattern

    require_binaries = list(record.get("gates", {}).get("require_binaries", []))
    if record["kind"] == "shell-enabled" and "bash" not in require_binaries:
        require_binaries.insert(0, "bash")

    return {
        "name": record["name"],
        "kind": record["kind"],
        "forbid": forbid,
        "require_paths": list(record.get("gates", {}).get("require_paths", [])),
        "require_binaries": require_binaries,
    }


def forbid_paths_for(record: dict) -> list[str]:
    """Rootfs paths the image must NOT contain (issue #421).

    Per-image slim.extra removals declare the path here so `just verify` can
    assert the file is absent from the exported tar listing. The shared
    slim.yml/slim-printing.yml removals are still enforced by the global
    FORBIDDEN regex gates; this is the per-image equivalent, used when the
    shared recipe's regexes would be too narrow (a specific file path) or
    too broad (a directory the shared recipe leaves for one image but
    deletes for another). The list is taken verbatim from the record --
    the schema rejects anything but a plain string without a leading '/'
    (which could never match the listing and would fail open), and each entry is
    matched with `grep -qxF` (fixed string, whole line), so globs and
    regexes are NOT expanded: declare one exact path per line.
    """
    return list(record.get("gates", {}).get("forbid_paths", []))


def forbid_binaries_for(record: dict) -> list[str]:
    """Basenames the image must NOT contain anywhere in the rootfs.

    Matched as a fixed string against the last path component of every
    listing entry (`grep -qxF`), so `find` does not match `find-something`
    and `usr/bin/find` is correctly rejected when the basename `find` is
    forbidden. Regex metacharacters are taken literally. The schema rejects
    entries containing '/', since a path can never equal a basename and the
    gate would fail open. Use forbid_paths when the absolute path is part of the
    contract; forbid_binaries is the basename-only shorthand.
    """
    return list(record.get("gates", {}).get("forbid_binaries", []))


def require_paths_for(record: dict) -> list[str]:
    """Combined required-paths list for one image: record paths + kind baseline.

    dict.fromkeys preserves order and de-duplicates: several records already
    list usr/share/zoneinfo/UTC explicitly.
    """
    record_paths = list(record.get("gates", {}).get("require_paths", []))
    baseline = BASELINE_PATHS_DISTROLESS if record["kind"] == "distroless" else []
    return list(dict.fromkeys(record_paths + baseline))


def require_any_paths_for(record: dict) -> list[str]:
    """Paths of which at least one must be present.

    For distroless images this is the CA-cert alternatives; for shell-enabled
    images the old recipe checked neither, so the list is empty.
    """
    if record["kind"] == "distroless":
        return list(BASELINE_ANY_PATHS_DISTROLESS)
    return []


def smoke_argv(record: dict) -> list[str]:
    """Arguments to append to `podman run --rm <ref>` for the smoke test.

    Returns [] for an image whose smoke is "none" or "no-exec" (base,
    static) -- every record must say so explicitly now, there is no longer a
    silent-omission case. Post-publish CI falls back to a /usr/bin/true
    runnability probe for "none" and runs nothing for "no-exec" (NO_EXEC=1).
    """
    smoke = record.get("smoke")
    if not isinstance(smoke, dict):
        return []
    argv: list[str] = []
    override = smoke.get("entrypoint_override")
    if override:
        argv += ["--entrypoint", override[0]]
        argv += override[1:]
    argv += smoke["args"]
    return argv


def smoke_split(record: dict) -> tuple[list[str], list[str]]:
    """Split smoke_argv into podman OPTIONS (before REF) and CMD ARGS (after).

    "--entrypoint X" must precede the image reference; CMD args follow it.
    smoke_argv() returns them interleaved; we split at the end of --entrypoint.
    """
    full = smoke_argv(record)
    opts: list[str] = []
    cmd_args: list[str] = []
    i = 0
    while i < len(full):
        if full[i] == "--entrypoint" and i + 1 < len(full):
            opts += ["--entrypoint", full[i + 1]]
            i += 2
        elif full[i].startswith("--entrypoint="):
            opts.append(full[i])
            i += 1
        else:
            cmd_args = full[i:]
            break
    return opts, cmd_args


def user_for(record: dict) -> str:
    """Numeric uid:gid configured for the image (defaults to 65532:65532)."""
    return record.get("user", {}).get("value", "65532:65532")


def allow_root_for(record: dict) -> bool:
    """Whether the record explicitly documents a UID 0 override."""
    uid = user_for(record).split(":", 1)[0]
    return uid == "0"


def daemon_smoke_for(record: dict) -> tuple[list[str], int | None, int]:
    """Return (args, tcp_port, timeout_seconds) for a foreground daemon probe.

    Returns ([], None, 0) when the record declares no smoke.daemon block.
    """
    smoke = record.get("smoke")
    if not isinstance(smoke, dict) or "daemon" not in smoke:
        return [], None, 0
    daemon = smoke["daemon"]
    return (
        list(daemon.get("args", [])),
        int(daemon["tcp_port"]),
        int(daemon.get("timeout_seconds", 15)),
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image")
    parser.add_argument("--env", action="store_true", required=True)
    args = parser.parse_args()

    record = catalog.load_record(catalog.CATALOG_DIR / f"{args.image}.yaml")
    gates = gates_for(record)

    print(f"IMG_KIND={shlex.quote(gates['kind'])}")
    print(f"FORBID_PATTERNS={shlex.quote(chr(10).join(gates['forbid'].values()))}")
    print(f"FORBID_NAMES={shlex.quote(chr(10).join(gates['forbid'].keys()))}")
    print("REQUIRE_PATHS=" + shlex.quote(chr(10).join(require_paths_for(record))))
    print("REQUIRE_ANY_PATHS=" + shlex.quote(chr(10).join(require_any_paths_for(record))))
    print(f"REQUIRE_BINARIES={shlex.quote(chr(10).join(gates['require_binaries']))}")
    # Per-image slim.extra gate (issue #421). forbid_paths matches the rootfs
    # path verbatim (e.g. "usr/bin/dmesg"); forbid_binaries matches the
    # basename anywhere in the rootfs (e.g. "dmesg" -> "usr/bin/dmesg",
    # "usr/sbin/dmesg"). Both empty when the record does not declare them.
    print("FORBID_PATHS=" + shlex.quote(chr(10).join(forbid_paths_for(record))))
    print("FORBID_BINARIES=" + shlex.quote(chr(10).join(forbid_binaries_for(record))))
    opts, cmd_args = smoke_split(record)
    # One argument per line, exactly like FORBID_PATTERNS/REQUIRE_PATHS above:
    # the Justfile mapfiles these into bash arrays, so an argument containing
    # a space or a glob character survives podman run as exactly one argument.
    print(f"SMOKE_OPTS={shlex.quote(chr(10).join(opts))}")
    print(f"SMOKE_ARGS={shlex.quote(chr(10).join(cmd_args))}")
    # shell_probe is a bash one-liner declared in shell-enabled records; empty
    # string for distroless images, which have no shell to run probes in.
    smoke = record.get("smoke")
    shell_probe = smoke.get("shell_probe", "") if isinstance(smoke, dict) else ""
    print(f"SHELL_PROBE={shlex.quote(shell_probe)}")
    # Executable-free images (base, static) have nothing to execute, not even /usr/bin/true.
    print(f"NO_EXEC={1 if record.get('smoke') == 'no-exec' else 0}")
    print(f"EXPECTED_USER={shlex.quote(user_for(record))}")
    print(f"ALLOW_ROOT={1 if allow_root_for(record) else 0}")
    daemon_args, daemon_port, daemon_timeout = daemon_smoke_for(record)
    print(f"DAEMON_ARGS={shlex.quote(chr(10).join(daemon_args))}")
    print(f"DAEMON_TCP_PORT={shlex.quote('' if daemon_port is None else str(daemon_port))}")
    print(f"DAEMON_TIMEOUT={daemon_timeout}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
