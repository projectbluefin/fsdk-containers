"""Verification gates are derived from the record, not hand-written."""

import contextlib
import io
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import yaml

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import catalog  # noqa: E402
import verify_contract as vc  # noqa: E402

# The python image's smoke probe exercises real stdlib (see catalog/python.yaml):
# it is not the trivial --version, so the two assertions below pin it here.
PYTHON_SMOKE = [
    "-c",
    "import sys, json, ssl, ctypes, sqlite3, zoneinfo; print(sys.version.split()[0])",
]


class GateDerivationTests(unittest.TestCase):
    def test_distroless_images_forbid_a_shell(self):
        record = catalog.load_record(ROOT / "catalog" / "base.yaml")
        gates = vc.gates_for(record)
        self.assertIn("no-shell", gates["forbid"])

    def test_shell_enabled_images_require_a_shell(self):
        record = catalog.load_record(ROOT / "catalog" / "lab-runner.yaml")
        gates = vc.gates_for(record)
        self.assertNotIn("no-shell", gates["forbid"])
        self.assertIn("bash", gates["require_binaries"])

    def test_tzdata_and_ca_are_gated_on_every_distroless_image(self):
        """Regression: static declares no require_paths, and deriving the
        baseline from the record silently dropped its tzdata check."""
        for record in catalog.load_all():
            if record["kind"] != "distroless":
                continue
            with self.subTest(image=record["name"]):
                paths = vc.require_paths_for(record)
                self.assertIn("usr/share/zoneinfo/UTC", paths)
                # CA check uses any-of alternatives, not a single fixed path
                any_paths = vc.require_any_paths_for(record)
                self.assertIn("etc/pki/tls/certs/ca-bundle.crt", any_paths)
                self.assertIn("etc/ssl/certs/ca-certificates.crt", any_paths)

    def test_distroless_images_forbid_debug_symbols(self):
        """The `debug` split domain leaks separated DWARF into every
        base-derived image (include/slim.yml now removes it). Every
        distroless image must carry the no-debug-symbols gate."""
        for record in catalog.load_all():
            if record["kind"] != "distroless":
                continue
            with self.subTest(image=record["name"]):
                self.assertIn("no-debug-symbols", vc.gates_for(record)["forbid"])

    def test_distroless_images_forbid_base_userland(self):
        """include/slim.yml removes base's usr/bin; every distroless image
        carries the gate, and the gate matches what the recipe removes."""
        pattern = vc.FORBIDDEN["no-base-userland"]
        for record in catalog.load_all():
            if record["kind"] != "distroless":
                continue
            with self.subTest(image=record["name"]):
                self.assertIn("no-base-userland", vc.gates_for(record)["forbid"])
        for path in ("usr/bin/ls", "usr/bin/getent", "usr/libexec/p11-kit/p11-kit-server"):
            self.assertRegex(path, pattern)
        for path in ("usr/bin/python3", "usr/bin/git", "usr/lib/x86_64-linux-gnu/pkcs11/p11-kit-trust.so"):
            self.assertNotRegex(path, pattern)

    def test_lab_runner_has_no_distroless_only_gates(self):
        """Finding 1: lab-runner must not have no-sanitizers, no-locale-archive,
        or no-debug-symbols. The old recipe ran none of these in its
        lab-runner branch, and adding any would be a new gate."""
        record = catalog.load_record(ROOT / "catalog" / "lab-runner.yaml")
        gates = vc.gates_for(record)
        self.assertNotIn("no-sanitizers", gates["forbid"])
        self.assertNotIn("no-locale-archive", gates["forbid"])
        self.assertNotIn("no-debug-symbols", gates["forbid"])
        self.assertNotIn("no-base-userland", gates["forbid"])

    def test_lab_runner_has_no_ca_any_paths(self):
        """Finding 2: the old recipe applied no CA gate to lab-runner."""
        record = catalog.load_record(ROOT / "catalog" / "lab-runner.yaml")
        self.assertEqual(vc.require_any_paths_for(record), [])

    def test_shell_enabled_images_keep_their_old_baseline(self):
        """The old recipe applied neither check to lab-runner; adding them
        would be a new gate, which this plan forbids."""
        record = catalog.load_record(ROOT / "catalog" / "lab-runner.yaml")
        paths = vc.require_paths_for(record)
        self.assertNotIn("usr/share/zoneinfo/UTC", paths)

    def test_smoke_command_uses_the_entrypoint_by_default(self):
        record = catalog.load_record(ROOT / "catalog" / "python.yaml")
        self.assertEqual(vc.smoke_argv(record), PYTHON_SMOKE)

    def test_smoke_command_honours_an_override(self):
        """skopeo has no entrypoint; its smoke test must use the positional form."""
        record = catalog.load_record(ROOT / "catalog" / "skopeo.yaml")
        argv = vc.smoke_argv(record)
        # No --entrypoint override; skopeo is CMD, proving PATH resolution
        self.assertNotIn("--entrypoint", argv)
        self.assertEqual(argv, ["skopeo", "--version"])

    def test_static_forbids_libc_and_executables(self):
        """#116: static shipped full glibc while claiming 'no libc'. Its
        record-level gates must catch any shared object or binary dir."""
        record = catalog.load_record(ROOT / "catalog" / "static.yaml")
        forbid = vc.gates_for(record)["forbid"]
        self.assertIn("no-shell", forbid)  # built-ins kept
        leaks = [
            "usr/lib/x86_64-linux-gnu/libc.so.6",
            "usr/lib/x86_64-linux-gnu/ld-linux-x86-64.so.2",
            "usr/lib/aarch64-linux-gnu/ld-linux-aarch64.so.1",
            "usr/bin/true",
        ]
        for path in leaks:
            with self.subTest(path=path):
                self.assertTrue(any(re.search(p, path) for p in forbid.values()))
        for path in ("etc/ssl/certs", "usr/share/zoneinfo/UTC", "etc/passwd"):
            with self.subTest(path=path):
                self.assertFalse(any(re.search(p, path) for p in forbid.values()))

    def test_record_forbid_cannot_redefine_a_builtin_gate(self):
        record = catalog.load_record(ROOT / "catalog" / "static.yaml")
        record["gates"]["forbid"] = {"no-shell": "^nothing$"}
        with self.assertRaises(ValueError):
            vc.gates_for(record)

    def test_no_exec_only_for_executable_free_images(self):
        """Only base and static declare smoke: no-exec (nothing to run)."""
        for record in catalog.load_all():
            with self.subTest(image=record["name"]):
                out = io.StringIO()
                with mock.patch.object(sys, "argv", ["vc", record["name"], "--env"]), \
                        contextlib.redirect_stdout(out):
                    vc.main()
                want = "NO_EXEC=1" if record["name"] in ("base", "static") else "NO_EXEC=0"
                self.assertIn(want, out.getvalue().splitlines())


class SmokeSplitTests(unittest.TestCase):
    """smoke_split separates podman options (before the image ref) from the
    CMD arguments (after it)."""

    def test_no_smoke_block_gives_empty_lists(self):
        for name in ("base", "static"):
            with self.subTest(image=name):
                record = catalog.load_record(ROOT / "catalog" / f"{name}.yaml")
                self.assertEqual(vc.smoke_split(record), ([], []))

    def test_todays_records_split_where_expected(self):
        expected = {
            # podman run --rm "$REF" -c "import sys, json, ssl, ctypes,
            # sqlite3, zoneinfo; ..." — exercises real stdlib, not --version.
            "python": ([], PYTHON_SMOKE),
            # podman run --rm "$REF" skopeo --version
            "skopeo": ([], ["skopeo", "--version"]),
            # podman run --rm --entrypoint /usr/bin/argo "$REF" version --short
            "lab-runner": (
                ["--entrypoint", "/usr/bin/argo"],
                ["version", "--short"],
            ),
        }
        for name, want in expected.items():
            with self.subTest(image=name):
                record = catalog.load_record(ROOT / "catalog" / f"{name}.yaml")
                self.assertEqual(vc.smoke_split(record), want)

    def test_split_preserves_the_full_argv(self):
        for record in catalog.load_all():
            with self.subTest(image=record["name"]):
                opts, cmd_args = vc.smoke_split(record)
                self.assertEqual(opts + cmd_args, vc.smoke_argv(record))


class SmokeArgBoundaryTests(unittest.TestCase):
    """Finding 4: smoke arguments must reach podman with their boundaries
    intact. SMOKE_OPTS/SMOKE_ARGS are emitted newline-delimited (one argument
    per line) and the Justfile reads them with mapfile into bash arrays, so a
    multi-word argument or a glob character survives as exactly one argument.
    """

    def _env_output(self, record: dict) -> str:
        """The --env text verify_contract emits for a synthetic record."""
        with mock.patch.object(vc.catalog, "load_record", return_value=record):
            argv = sys.argv
            sys.argv = ["verify_contract.py", "synthetic", "--env"]
            try:
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    vc.main()
            finally:
                sys.argv = argv
        return buf.getvalue()

    def _bash_roundtrip(self, env_output: str, cwd: str) -> tuple[list[str], list[str]]:
        """Replay exactly what the Justfile does: eval the --env output, then
        mapfile the newline-delimited vars into arrays. Returns (opts, args)."""
        script = (
            'eval "$1"\n'
            "O=()\n"
            'if [ -n "$SMOKE_OPTS" ]; then mapfile -t O <<< "$SMOKE_OPTS"; fi\n'
            "A=()\n"
            'if [ -n "$SMOKE_ARGS" ]; then mapfile -t A <<< "$SMOKE_ARGS"; fi\n'
            'for x in "${O[@]}"; do printf "%s\\0" "$x"; done\n'
            'printf "%s\\0" "--REF--"\n'
            'for x in "${A[@]}"; do printf "%s\\0" "$x"; done\n'
        )
        out = subprocess.run(
            ["bash", "-c", script, "bash", env_output],
            check=True, capture_output=True, cwd=cwd,
        ).stdout
        fields = [f.decode() for f in out.split(b"\0")]
        if fields and fields[-1] == "":
            fields.pop()  # trailing NUL after the last field
        sep = fields.index("--REF--")
        return fields[:sep], fields[sep + 1:]

    @staticmethod
    def _record(args: list[str], override: list[str] | None = None) -> dict:
        record = {
            "name": "synthetic",
            "kind": "distroless",
            "description": "synthetic record for smoke boundary tests",
            "stack": {"depends": []},
            "smoke": {"args": args},
        }
        if override:
            record["smoke"]["entrypoint_override"] = override
        return record

    def test_argument_with_a_space_stays_one_argument(self):
        env = self._env_output(self._record(["echo", "hello world"]))
        opts, args = self._bash_roundtrip(env, cwd=str(ROOT))
        self.assertEqual(opts, [])
        self.assertEqual(args, ["echo", "hello world"])

    def test_glob_character_is_never_expanded(self):
        # Run the roundtrip in a directory where *.tar.gz WOULD match, so any
        # unquoted expansion (the old behaviour) is caught, not just missed.
        with tempfile.TemporaryDirectory(dir=ROOT) as d:
            Path(d, "a.tar.gz").touch()
            env = self._env_output(self._record(["--include", "*.tar.gz"]))
            opts, args = self._bash_roundtrip(env, cwd=d)
        self.assertEqual(opts, [])
        self.assertEqual(args, ["--include", "*.tar.gz"])

    def test_entrypoint_override_with_a_space_stays_one_option(self):
        env = self._env_output(
            self._record(["serve", "--title", "a b"], override=["/opt/my tool/run"])
        )
        opts, args = self._bash_roundtrip(env, cwd=str(ROOT))
        self.assertEqual(opts, ["--entrypoint", "/opt/my tool/run"])
        self.assertEqual(args, ["serve", "--title", "a b"])

    def test_no_smoke_block_yields_empty_arrays(self):
        record = self._record(["--version"])
        del record["smoke"]
        env = self._env_output(record)
        opts, args = self._bash_roundtrip(env, cwd=str(ROOT))
        self.assertEqual(opts, [])
        self.assertEqual(args, [])


class DaemonSmokeContractTests(unittest.TestCase):
    def test_records_without_daemon_block_return_empty(self):
        record = catalog.load_record(ROOT / "catalog" / "python.yaml")
        self.assertEqual(vc.daemon_smoke_for(record), ([], None, 0))

    def test_nfs_ganesha_declares_foreground_daemon_probe_and_root_override(self):
        record = catalog.load_record(ROOT / "catalog" / "nfs-ganesha.yaml")
        self.assertEqual(
            record["entrypoint"],
            ["/usr/bin/ganesha.nfsd", "-F", "-L", "STDERR"],
        )
        self.assertEqual(vc.user_for(record), "0:0")
        self.assertTrue(vc.allow_root_for(record))
        args, port, timeout = vc.daemon_smoke_for(record)
        self.assertEqual(args, [])
        self.assertEqual(port, 2049)
        self.assertEqual(timeout, 15)
        paths = vc.require_paths_for(record)
        self.assertIn("etc/netconfig", paths)
        self.assertIn("exports/", paths)
        self.assertIn("run/ganesha/", paths)
        self.assertIn("var/lib/nfs/ganesha/", paths)

    def test_daemon_smoke_for_preserves_explicit_args(self):
        record = {
            "smoke": {
                "args": ["-v"],
                "daemon": {"args": ["--foreground"], "tcp_port": 8080},
            }
        }
        self.assertEqual(vc.daemon_smoke_for(record), (["--foreground"], 8080, 15))

    def test_nfs_ganesha_install_commands_do_not_fold_shell_continuations(self):
        """Regression: plain YAML multiline strings fold `\\` + newline into
        `\\ ` (an escaped space), which silently skipped creating
        `/var/lib/nfs/ganesha` in `elements/nfs-ganesha/nfs-ganesha.bst`."""
        element = yaml.safe_load((ROOT / "elements/nfs-ganesha/nfs-ganesha.bst").read_text())
        for section in ("configure-commands", "build-commands", "install-commands"):
            for cmd in element["config"].get(section, []):
                self.assertNotIn(
                    "\\ ",
                    cmd,
                    f"{section} command contains a YAML-folded backslash continuation: {cmd!r}",
                )

    def test_env_emits_daemon_variables(self):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["vc", "nfs-ganesha", "--env"]), \
                contextlib.redirect_stdout(out):
            vc.main()
        lines = out.getvalue().splitlines()
        self.assertIn("DAEMON_ARGS=''", lines)
        self.assertIn("DAEMON_TCP_PORT=2049", lines)
        self.assertIn("DAEMON_TIMEOUT=15", lines)
        self.assertIn("EXPECTED_USER=0:0", lines)
        self.assertIn("ALLOW_ROOT=1", lines)

    def test_env_emits_empty_daemon_variables_when_absent(self):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["vc", "base", "--env"]), \
                contextlib.redirect_stdout(out):
            vc.main()
        lines = out.getvalue().splitlines()
        self.assertIn("DAEMON_ARGS=''", lines)
        self.assertIn("DAEMON_TCP_PORT=''", lines)
        self.assertIn("DAEMON_TIMEOUT=0", lines)


if __name__ == "__main__":
    unittest.main()
