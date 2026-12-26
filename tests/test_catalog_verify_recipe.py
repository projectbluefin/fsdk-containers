"""Executable coverage for the `verify` recipe in the Justfile.

`just verify` is the repo's headline contract gate: AGENTS.md hard rule 4 is
literally "Keep `just verify` green", and `build.yml` runs it on every image
before anything is pushed. `scripts/verify_contract.py` -- the half that
*derives* the gates from the catalog record -- is covered by
`tests/test_verify_contract.py`. The half that *enforces* them is ~190 lines of
bash inside the recipe, and nothing executed a single line of it.

That is the half that fails open. The gate loops accumulate into `failed` and
grep a tar listing; a mistyped `grep -qxF`, a `while ... | read` that loses its
`failed=1` in a subshell, or an `eval` that swallows the contract script's exit
status all produce a recipe that prints "verify passed" for an image that
violates its contract. The Python side cannot see any of that.

These tests run the recipe's real shell body, lifted out of the Justfile at test
time (a copy here would be a second implementation, which by construction cannot
catch the recipe diverging from it), against a stub `podman` and a stub
`scripts/verify_contract.py`. Stubbing the contract script keeps the assertions
about the recipe's behaviour rather than about today's catalog records, which
`tests/test_verify_contract.py` already owns.

Only `bash`, `tar`, `grep` and `paste` are needed -- all of which the recipe
itself already requires. `just` is not a dependency of this suite.
"""

import io
import os
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).parents[1]
JUSTFILE = ROOT / "Justfile"

RECIPE = "verify"

REGISTRY = "registry.invalid/projectbluefin"
LOCAL_TAG = "build"

# A tar listing with the same shape as `podman export | tar -tf -` output for a
# clean distroless image: relative paths, no leading slash.
NONROOT_LISTING = [
    "etc/passwd",
    "etc/group",
    "home/nonroot/",
]

CLEAN_LISTING = [
    "usr/bin/skopeo",
    "usr/lib/ld-linux-x86-64.so.2",
    "etc/ssl/certs/ca-certificates.crt",
    "usr/share/zoneinfo/UTC",
] + NONROOT_LISTING


def extract_recipe_body(text, name):
    """Return the shell body of `name` from a Justfile, as a runnable script.

    Raises AssertionError rather than returning something plausible-but-wrong: a
    silently empty body would make every test below pass vacuously.
    """
    lines = text.splitlines()
    start = None
    for i, line in enumerate(lines):
        if re.match(rf"^{re.escape(name)}(\s|:)", line) and line.rstrip().endswith(":"):
            start = i + 1
            break
    if start is None:
        raise AssertionError(
            f"recipe {name!r} not found in the Justfile -- it was renamed or "
            f"removed, and this test no longer covers the contract gate"
        )

    body = []
    for line in lines[start:]:
        if line.strip() == "":
            body.append("")
            continue
        if not line.startswith((" ", "\t")):
            break
        body.append(line[4:] if line.startswith("    ") else line.lstrip())

    if body and body[0].startswith("#!"):
        body = body[1:]

    script = "\n".join(body).strip("\n")
    if not script:
        raise AssertionError(f"recipe {name!r} has an empty body")

    script = script.replace("{{sudo_cmd}}", "")
    script = script.replace("{{image_registry}}", REGISTRY)
    script = script.replace("{{image_name}}", "${TEST_IMAGE_NAME}")
    script = script.replace("{{local_tag}}", LOCAL_TAG)

    leftover = re.findall(r"\{\{[^{].*?\}\}", script)
    if leftover:
        raise AssertionError(
            f"recipe {name!r} gained unsubstituted just interpolations "
            f"{leftover} -- this harness must learn them before it can claim "
            f"to cover the gate"
        )
    return "#!/usr/bin/env bash\n" + script + "\n"


RECIPE_BODY = extract_recipe_body(JUSTFILE.read_text(), RECIPE)


# A stand-in for `scripts/verify_contract.py <image> --env`. The recipe evals
# whatever this prints, so the fixture is the env block verbatim; the exit
# status is separately controllable to prove the recipe does not swallow it.
CONTRACT_STUB = """#!/usr/bin/env python3
import io
import os
import sys

sys.stdout.write(open(os.environ["STUB_CONTRACT_ENV"]).read())
sys.exit(int(os.environ.get("STUB_CONTRACT_EXIT", "0")))
"""

# A stand-in for podman. Only the verbs the recipe uses are implemented;
# anything else is a hard error so a new podman call in the recipe cannot pass
# silently. Every `run` invocation is appended to $STUB_RUN_LOG one argument
# per line with a record separator, which is how the argv-integrity assertions
# below see whether mapfile kept a spaced argument intact.
PODMAN_STUB = r"""#!/usr/bin/env bash
set -uo pipefail
verb="${1:-}"
case "$verb" in
    create)
        printf 'stub-container-id\n'
        ;;
    rm)
        ;;
    export)
        cat "${STUB_TAR}"
        ;;
    image)
        printf '[{"Config":{"User":"%s"}}]\n' "${STUB_IMAGE_USER:-65532:65532}"
        ;;
    inspect)
        running="${STUB_DAEMON_RUNNING:-true}"
        if [ -n "${STUB_DAEMON_RUNNING_SEQ:-}" ] && [ -f "${STUB_DAEMON_RUNNING_SEQ}" ]; then
            line="$(head -n1 "${STUB_DAEMON_RUNNING_SEQ}")"
            if [ -n "$line" ]; then
                running="$line"
                tail -n +2 "${STUB_DAEMON_RUNNING_SEQ}" > "${STUB_DAEMON_RUNNING_SEQ}.tmp" \
                    && mv "${STUB_DAEMON_RUNNING_SEQ}.tmp" "${STUB_DAEMON_RUNNING_SEQ}"
            fi
        fi
        printf '[{"State":{"Running":%s,"Pid":%s}}]\n' "$running" "${STUB_DAEMON_PID:-4242}"
        ;;
    logs)
        printf '%s\n' "${STUB_DAEMON_LOGS:-stub daemon log output}"
        ;;
    run)
        shift
        {
            for arg in "$@"; do printf '%s\n' "$arg"; done
            printf -- '--\n'
        } >> "${STUB_RUN_LOG}"
        if [ "${1:-}" = "-d" ]; then
            exit "${STUB_DAEMON_RUN_EXIT:-0}"
        fi
        exit "${STUB_RUN_EXIT:-0}"
        ;;
    *)
        printf 'stub podman: unhandled verb %s\n' "$verb" >&2
        exit 97
        ;;
esac
"""


def contract_env(**overrides):
    """Build a `verify_contract.py --env` block, defaulting to a passing image."""
    values = {
        "IMG_KIND": "distroless",
        "FORBID_NAMES": "no shell\nno package manager",
        "FORBID_PATTERNS": "(^|/)(ba|da|z)?sh$\n(^|/)(dnf|apt|rpm)$",
        "REQUIRE_PATHS": "usr/share/zoneinfo/UTC",
        "REQUIRE_ANY_PATHS": "etc/ssl/certs/ca-certificates.crt\netc/pki/tls/certs/ca-bundle.crt",
        "REQUIRE_BINARIES": "",
        "FORBID_PATHS": "",
        "FORBID_BINARIES": "",
        "SMOKE_OPTS": "",
        "SMOKE_ARGS": "",
        "SHELL_PROBE": "",
        "EXPECTED_USER": "65532:65532",
        "ALLOW_ROOT": "0",
        "DAEMON_ARGS": "",
        "DAEMON_TCP_PORT": "",
        "DAEMON_TIMEOUT": "0",
    }
    values.update(overrides)
    return "".join(
        "{}={}\n".format(key, shell_quote(value)) for key, value in values.items()
    )


def shell_quote(value):
    return "'" + str(value).replace("'", "'\\''") + "'"


class VerifyRecipeTestCase(unittest.TestCase):
    """Harness: real recipe body, stub podman, stub contract script."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.work = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

        self.script = self.work / "verify.sh"
        self.script.write_text(RECIPE_BODY)
        self.script.chmod(0o755)

        bindir = self.work / "bin"
        bindir.mkdir()
        podman = bindir / "podman"
        podman.write_text(PODMAN_STUB)
        podman.chmod(0o755)
        self.bindir = bindir

        # The recipe invokes `python3 scripts/verify_contract.py` relative to the
        # working directory, so the stub goes there rather than on PATH.
        scripts = self.work / "scripts"
        scripts.mkdir()
        contract = scripts / "verify_contract.py"
        contract.write_text(CONTRACT_STUB)
        contract.chmod(0o755)

        self.env_file = self.work / "contract.env"
        self.run_log = self.work / "run.log"
        self.run_log.touch()

    def make_tar(self, members):
        """Write a tar whose member names are exactly `members`."""
        path = self.work / "rootfs.tar"
        file_contents = {
            "etc/passwd": b"root:x:0:0:root:/root:/bin/sh\nnonroot:x:65532:65532:nonroot:/home/nonroot:/sbin/nologin\n",
            "etc/group": b"root:x:0:\nnonroot:x:65532:\n",
        }
        with tarfile.open(path, "w") as tf:
            for name in members:
                if name.endswith("/"):
                    info = tarfile.TarInfo(name)
                    info.type = tarfile.DIRTYPE
                    info.mode = 0o755
                    tf.addfile(info)
                else:
                    data = file_contents.get(name, b"")
                    info = tarfile.TarInfo(name)
                    info.size = len(data)
                    tf.addfile(info, io.BytesIO(data) if data else None)
        return path

    def run_verify(
        self,
        listing=None,
        run_exit="0",
        contract_exit="0",
        image="base",
        extra_env=None,
        **contract_overrides
    ):
        self.env_file.write_text(contract_env(**contract_overrides))
        tar_path = self.make_tar(CLEAN_LISTING if listing is None else listing)

        env = dict(os.environ)
        env.update(
            {
                "PATH": "{}:{}".format(self.bindir, env["PATH"]),
                "TEST_IMAGE_NAME": image,
                "STUB_CONTRACT_ENV": str(self.env_file),
                "STUB_CONTRACT_EXIT": str(contract_exit),
                "STUB_TAR": str(tar_path),
                "STUB_RUN_LOG": str(self.run_log),
                "STUB_RUN_EXIT": str(run_exit),
            }
        )
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            ["bash", str(self.script)],
            cwd=self.work,
            env=env,
            capture_output=True,
            text=True,
        )

    def run_invocations(self):
        """Return `podman run` argv lists, in call order."""
        raw = self.run_log.read_text().splitlines()
        calls, current = [], []
        for line in raw:
            if line == "--":
                calls.append(current)
                current = []
            else:
                current.append(line)
        return calls

    def assertPassed(self, result):
        self.assertEqual(
            result.returncode,
            0,
            "recipe failed unexpectedly\nstdout:\n{}\nstderr:\n{}".format(
                result.stdout, result.stderr
            ),
        )
        self.assertIn("verify passed", result.stdout)

    def assertFailed(self, result, needle):
        self.assertNotEqual(
            result.returncode,
            0,
            "recipe passed but should have failed\nstdout:\n{}".format(result.stdout),
        )
        self.assertIn(needle, result.stdout + result.stderr)
        self.assertNotIn("verify passed", result.stdout)


class ContractDerivationTests(VerifyRecipeTestCase):
    """The recipe must not swallow the contract script's exit status."""

    def test_clean_distroless_image_passes(self):
        self.assertPassed(self.run_verify())

    def test_contract_script_failure_aborts(self):
        # `eval "$(cmd)"` would discard cmd's status and verify every remaining
        # gate against an empty environment; the recipe assigns first for
        # exactly this reason.
        result = self.run_verify(contract_exit="3")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("verify passed", result.stdout)


class ForbiddenPatternGateTests(VerifyRecipeTestCase):
    def test_forbidden_shell_is_detected(self):
        result = self.run_verify(listing=CLEAN_LISTING + ["usr/bin/bash"])
        self.assertFailed(result, "gate 'no shell' violated")

    def test_gate_name_is_paired_with_its_own_pattern(self):
        # FORBID_NAMES and FORBID_PATTERNS are two parallel newline lists
        # stitched back together with paste; a misalignment reports the wrong
        # gate name and makes the failure unactionable.
        result = self.run_verify(listing=CLEAN_LISTING + ["usr/bin/dnf"])
        self.assertFailed(result, "gate 'no package manager' violated")
        self.assertNotIn("gate 'no shell' violated", result.stdout + result.stderr)

    def test_substring_match_does_not_trip_the_shell_gate(self):
        # `usr/bin/sshd` contains "sh" but is not a shell; the anchored pattern
        # must not fire on it.
        self.assertPassed(self.run_verify(listing=CLEAN_LISTING + ["usr/bin/sshd"]))

    def test_empty_gate_list_is_skipped(self):
        self.assertPassed(self.run_verify(FORBID_NAMES="", FORBID_PATTERNS=""))


class RequiredPathGateTests(VerifyRecipeTestCase):
    def test_missing_required_path_fails(self):
        self.assertFailed(
            self.run_verify(REQUIRE_PATHS="usr/share/zoneinfo/UTC\netc/os-release"),
            "required path missing: /etc/os-release",
        )

    def test_required_path_matches_whole_line_only(self):
        # grep -qxF, not grep -qF: a required path must be a tar member in its
        # own right, not a prefix of some deeper file.
        self.assertFailed(
            self.run_verify(
                listing=["usr/share/zoneinfo/UTC/inner"],
                REQUIRE_PATHS="usr/share/zoneinfo/UTC",
                REQUIRE_ANY_PATHS="",
            ),
            "required path missing",
        )

    def test_all_required_paths_present_passes(self):
        self.assertPassed(
            self.run_verify(
                REQUIRE_PATHS="usr/share/zoneinfo/UTC\nusr/bin/skopeo",
            )
        )


class RequireAnyPathGateTests(VerifyRecipeTestCase):
    def test_first_alternative_satisfies_the_gate(self):
        result = self.run_verify()
        self.assertPassed(result)
        self.assertIn("CA alternative present", result.stdout)

    def test_second_alternative_satisfies_the_gate(self):
        result = self.run_verify(
            listing=["usr/share/zoneinfo/UTC", "etc/pki/tls/certs/ca-bundle.crt"] + NONROOT_LISTING
        )
        self.assertPassed(result)
        self.assertIn("CA alternative present: /etc/pki/tls/certs/ca-bundle.crt", result.stdout)

    def test_no_alternative_present_fails(self):
        self.assertFailed(
            self.run_verify(listing=["usr/share/zoneinfo/UTC"] + NONROOT_LISTING),
            "none of the required CA alternatives found",
        )

    def test_empty_any_list_is_skipped(self):
        # Shell-enabled records declare no CA alternatives; an empty list must
        # not be read as "zero alternatives matched".
        self.assertPassed(
            self.run_verify(listing=["usr/share/zoneinfo/UTC"] + NONROOT_LISTING, REQUIRE_ANY_PATHS="")
        )


class RequiredBinaryGateTests(VerifyRecipeTestCase):
    def test_missing_binary_fails(self):
        self.assertFailed(
            self.run_verify(REQUIRE_BINARIES="skopeo\nhadolint"),
            "required binary missing: hadolint",
        )

    def test_binary_in_usr_bin_passes(self):
        self.assertPassed(self.run_verify(REQUIRE_BINARIES="skopeo"))

    def test_binary_in_usr_sbin_passes(self):
        self.assertPassed(
            self.run_verify(
                listing=CLEAN_LISTING + ["usr/sbin/losetup"],
                REQUIRE_BINARIES="losetup",
            )
        )

    def test_same_named_file_outside_the_bin_directories_fails(self):
        # Issue #736: the gate reported mount, losetup and sfdisk as present
        # for an image that shipped only same-named non-command files.
        for path in (
            "usr/share/bash-completion/completions/mount",
            "usr/lib/example/usr/bin/mount",
            "usr/bin/mount/",
            "usr/bin/nested/mount",
            "mount",
        ):
            with self.subTest(path=path):
                self.assertFailed(
                    self.run_verify(
                        listing=CLEAN_LISTING + [path],
                        REQUIRE_BINARIES="mount",
                    ),
                    "required binary missing: mount",
                )

    def test_binary_name_is_matched_literally(self):
        # A regex match would let "." stand for any character.
        self.assertFailed(
            self.run_verify(
                listing=CLEAN_LISTING + ["usr/bin/mkfsXext4"],
                REQUIRE_BINARIES="mkfs.ext4",
            ),
            "required binary missing: mkfs.ext4",
        )

    def test_binary_name_is_not_matched_as_a_suffix(self):
        # Whole-line match: a file called "notskopeo" must not satisfy "skopeo".
        self.assertFailed(
            self.run_verify(
                listing=["usr/share/zoneinfo/UTC", "etc/ssl/certs/ca-certificates.crt",
                         "usr/bin/notskopeo"],
                REQUIRE_BINARIES="skopeo",
            ),
            "required binary missing: skopeo",
        )


class ForbiddenPathGateTests(VerifyRecipeTestCase):
    """Issue #421: per-image slim.extra removals declare forbid_paths so the
    recipe asserts the file is gone. The gate matches the rootfs path
    verbatim with grep -qxF, so a substring like "bash" cannot accidentally
    satisfy a path like "usr/bin/bash-completion"."""

    def test_present_forbidden_path_fails(self):
        # A record that deletes usr/bin/dmesg in slim.extra declares it here;
        # the build still shipping dmesg fails the merge.
        self.assertFailed(
            self.run_verify(
                listing=CLEAN_LISTING + ["usr/bin/dmesg"],
                FORBID_PATHS="usr/bin/dmesg",
            ),
            "forbidden path present: /usr/bin/dmesg",
        )

    def test_absent_forbidden_path_passes(self):
        # The slim.extra actually did its job: dmesg is gone, the gate is
        # satisfied, the build passes.
        self.assertPassed(self.run_verify(FORBID_PATHS="usr/bin/dmesg"))

    def test_present_leading_dash_forbidden_path_fails(self):
        self.assertFailed(
            self.run_verify(
                listing=CLEAN_LISTING + ["-forbidden"],
                FORBID_PATHS="-forbidden",
            ),
            "forbidden path present: /-forbidden",
        )

    def test_absent_leading_dash_forbidden_path_passes(self):
        self.assertPassed(self.run_verify(FORBID_PATHS="-forbidden"))

    def test_substring_does_not_match_a_path(self):
        # "usr/bin/dmesg" must not be tripped by forbidding "usr/bin/dmesg-something";
        # a substring match would falsely claim success on a slim.extra that only
        # deleted the full path. grep -qxF is anchored on both ends.
        self.assertPassed(
            self.run_verify(
                listing=CLEAN_LISTING + ["usr/bin/dmesg-something"],
                FORBID_PATHS="usr/bin/dmesg",
            )
        )

    def test_empty_forbid_paths_is_skipped(self):
        # shell-enabled records and any image without a slim.extra declare no
        # forbid_paths; the gate must not run as "no paths absent -> fail".
        self.assertPassed(self.run_verify(FORBID_PATHS=""))

    def test_multiple_forbidden_paths_are_each_checked(self):
        self.assertFailed(
            self.run_verify(
                listing=CLEAN_LISTING + ["usr/bin/dmesg", "usr/bin/script"],
                FORBID_PATHS="usr/bin/dmesg\nusr/bin/script",
            ),
            "forbidden path present: /usr/bin/script",
        )


class ForbiddenBinaryGateTests(VerifyRecipeTestCase):
    """forbid_binaries is the basename-only shorthand for forbid_paths: a
    record that promises no `dmesg` does not have to know whether it lives in
    usr/bin or usr/sbin. The gate projects listing basenames with `awk -F/`
    and matches them with `grep -qxF` so a basename does not match a longer
    one (e.g. `find` does not match `find-something`) and a regex
    metacharacter in a basename (e.g. `[`) cannot error out and fail open.
    """

    def test_present_forbidden_binary_fails(self):
        self.assertFailed(
            self.run_verify(
                listing=CLEAN_LISTING + ["usr/bin/dmesg"],
                FORBID_BINARIES="dmesg",
            ),
            "forbidden binary present: dmesg",
        )

    def test_basename_match_in_alternate_directory_passes_only_when_actually_absent(self):
        # forbid_binaries matches the basename anywhere in the rootfs, so a
        # binary that lives in usr/sbin/ still trips the gate (mirroring the
        # slim.extra contract: "we do not ship dmesg at all").
        self.assertFailed(
            self.run_verify(
                listing=CLEAN_LISTING + ["usr/sbin/dmesg"],
                FORBID_BINARIES="dmesg",
            ),
            "forbidden binary present: dmesg",
        )

    def test_basename_does_not_match_a_longer_name(self):
        # `dmesg` must not be tripped by a file called "dmesg-something"; the
        # gate projects each entry's basename with awk and matches it whole-line
        # with `grep -qxF`, so only an exact basename counts.
        self.assertPassed(
            self.run_verify(
                listing=CLEAN_LISTING + ["usr/bin/dmesg-something"],
                FORBID_BINARIES="dmesg",
            )
        )

    def test_empty_forbid_binaries_is_skipped(self):
        self.assertPassed(self.run_verify(FORBID_BINARIES=""))


class GateAccumulationTests(VerifyRecipeTestCase):
    """Every gate is reported before the recipe exits, not just the first."""

    def test_all_failures_are_reported_in_one_run(self):
        result = self.run_verify(
            listing=["usr/bin/bash"],
            REQUIRE_PATHS="usr/share/zoneinfo/UTC",
            REQUIRE_BINARIES="skopeo",
        )
        combined = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("gate 'no shell' violated", combined)
        self.assertIn("required path missing", combined)
        self.assertIn("none of the required CA alternatives found", combined)
        self.assertIn("required binary missing: skopeo", combined)
        self.assertIn("failed one or more gates", combined)

    def test_failed_gates_skip_the_smoke_test(self):
        # A gate failure must abort before anything is executed: the smoke run
        # would otherwise report a second, confusing error.
        self.run_verify(listing=["usr/bin/bash"], SMOKE_ARGS="--version")
        self.assertEqual(self.run_invocations(), [])


class SmokeTestTests(VerifyRecipeTestCase):
    def test_no_smoke_declared_runs_nothing(self):
        self.assertPassed(self.run_verify())
        self.assertEqual(self.run_invocations(), [])

    def test_smoke_args_follow_the_image_reference(self):
        result = self.run_verify(image="skopeo", SMOKE_ARGS="--version")
        self.assertPassed(result)
        self.assertEqual(
            self.run_invocations(),
            [["--rm", "--passwd=false", "{}/skopeo:{}".format(REGISTRY, LOCAL_TAG), "--version"]],
        )

    def test_smoke_opts_precede_the_image_reference(self):
        result = self.run_verify(
            image="kubectl",
            SMOKE_OPTS="--entrypoint\n/usr/bin/kubectl",
            SMOKE_ARGS="version\n--client",
        )
        self.assertPassed(result)
        self.assertEqual(
            self.run_invocations(),
            [
                [
                    "--rm",
                    "--passwd=false",
                    "--entrypoint",
                    "/usr/bin/kubectl",
                    "{}/kubectl:{}".format(REGISTRY, LOCAL_TAG),
                    "version",
                    "--client",
                ]
            ],
        )

    def test_argument_containing_a_space_stays_one_argument(self):
        # The mapfile contract: unquoted $SMOKE_ARGS would word-split this into
        # two arguments and the smoke test would probe something else entirely.
        self.assertPassed(self.run_verify(SMOKE_ARGS="--flag\nwith space"))
        self.assertEqual(self.run_invocations()[0][-2:], ["--flag", "with space"])

    def test_argument_containing_a_glob_is_not_expanded(self):
        (self.work / "expanded-by-mistake.txt").touch()
        self.assertPassed(self.run_verify(SMOKE_ARGS="*.txt"))
        self.assertEqual(self.run_invocations()[0][-1], "*.txt")

    def test_smoke_failure_fails_the_recipe(self):
        self.assertFailed(
            self.run_verify(SMOKE_ARGS="--version", run_exit="1"), "smoke test failed"
        )


class ShellEnabledProbeTests(VerifyRecipeTestCase):
    """Probes gated on IMG_KIND, so any future shell-enabled image inherits them."""

    SHELL_LISTING = [
        "usr/bin/bash",
        "etc/passwd",
        "etc/group",
        "home/nonroot/",
    ] + [
        "usr/share/terminfo/{}/entry{}".format("abcdefgh"[i % 8], i) for i in range(1200)
    ]

    def shell_verify(self, **kwargs):
        kwargs.setdefault("listing", self.SHELL_LISTING)
        kwargs.setdefault("IMG_KIND", "shell-enabled")
        kwargs.setdefault("FORBID_NAMES", "")
        kwargs.setdefault("FORBID_PATTERNS", "")
        kwargs.setdefault("REQUIRE_PATHS", "")
        kwargs.setdefault("REQUIRE_ANY_PATHS", "")
        return self.run_verify(**kwargs)

    def test_complete_terminfo_database_passes(self):
        result = self.shell_verify()
        self.assertPassed(result)
        self.assertIn("full terminfo database present (1200 entries)", result.stdout)

    def test_truncated_terminfo_database_fails(self):
        listing = ["usr/bin/bash"] + [
            "usr/share/terminfo/x/entry{}".format(i) for i in range(999)
        ]
        self.assertFailed(
            self.shell_verify(listing=listing), "terminfo database looks incomplete"
        )

    def test_terminfo_is_not_checked_for_distroless_images(self):
        # A distroless image ships no terminfo at all; the count gate must be
        # gated on kind rather than firing on every image.
        result = self.run_verify(IMG_KIND="distroless")
        self.assertPassed(result)
        self.assertNotIn("terminfo", result.stdout)

    def test_shell_enabled_runs_every_execution_probe(self):
        result = self.shell_verify(SHELL_PROBE="true")
        self.assertPassed(result)
        calls = self.run_invocations()
        probes = [call[-1] for call in calls]
        self.assertIn("true", probes)
        self.assertTrue(
            any("shellcheck --version" in p for p in probes),
            "linter suite probe missing: {}".format(probes),
        )
        self.assertTrue(
            any("bwrap --ro-bind / / true" in p for p in probes),
            "bwrap sandbox probe missing: {}".format(probes),
        )
        self.assertTrue(
            any("skopeo inspect" in p for p in probes),
            "skopeo OCI layout probe missing: {}".format(probes),
        )
        self.assertTrue(
            any("tar -czf" in p for p in probes),
            "tar.gz round-trip probe missing: {}".format(probes),
        )

    def test_bwrap_probe_keeps_its_capability(self):
        # Nested user namespaces need SYS_ADMIN from the outer runtime; dropping
        # it would make the probe fail for a reason that has nothing to do with
        # the image.
        self.shell_verify(SHELL_PROBE="true")
        bwrap = [c for c in self.run_invocations() if "bwrap --ro-bind / / true" in c[-1]]
        self.assertEqual(len(bwrap), 1)
        self.assertIn("--cap-add", bwrap[0])
        self.assertIn("SYS_ADMIN", bwrap[0])

    def test_empty_shell_probe_is_skipped(self):
        result = self.shell_verify(SHELL_PROBE="")
        self.assertPassed(result)
        self.assertNotIn("OK: shell_probe passed", result.stdout)

    def test_failing_probe_fails_the_recipe(self):
        self.assertFailed(
            self.shell_verify(SHELL_PROBE="true", run_exit="1"), "FAIL"
        )

    def test_distroless_image_runs_no_shell_probes(self):
        self.assertPassed(self.run_verify())
        self.assertEqual(self.run_invocations(), [])


class NonRootContractGateTests(VerifyRecipeTestCase):
    def test_wrong_config_user_fails(self):
        old = os.environ.get("STUB_IMAGE_USER")
        os.environ["STUB_IMAGE_USER"] = "0:0"
        try:
            self.assertFailed(self.run_verify(), "Config.User is '0:0', expected '65532:65532'")
        finally:
            if old is None:
                os.environ.pop("STUB_IMAGE_USER", None)
            else:
                os.environ["STUB_IMAGE_USER"] = old

    def test_missing_home_nonroot_fails(self):
        listing = [p for p in CLEAN_LISTING if p != "home/nonroot/"]
        self.assertFailed(
            self.run_verify(listing=listing),
            "non-root contract path missing: /home/nonroot/",
        )

    def test_custom_nonroot_uid_missing_passwd_entry_fails(self):
        old = os.environ.get("STUB_IMAGE_USER")
        os.environ["STUB_IMAGE_USER"] = "1001:1001"
        try:
            self.assertFailed(
                self.run_verify(EXPECTED_USER="1001:1001"),
                "/etc/passwd missing entry for 1001:1001",
            )
        finally:
            if old is None:
                os.environ.pop("STUB_IMAGE_USER", None)
            else:
                os.environ["STUB_IMAGE_USER"] = old


class DaemonProbeTests(VerifyRecipeTestCase):
    """Foreground daemon readiness probe (issue #741)."""

    TCP_HEADER = "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"
    TCP6_HEADER = "  sl  local_address                         remote_address                        st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"

    def _make_proc(self, pid="4242", tcp_lines="", tcp6_lines=""):
        proc_root = self.work / "proc"
        net_dir = proc_root / pid / "net"
        net_dir.mkdir(parents=True, exist_ok=True)
        if tcp_lines is not None:
            (net_dir / "tcp").write_text(self.TCP_HEADER + tcp_lines)
        if tcp6_lines is not None:
            (net_dir / "tcp6").write_text(self.TCP6_HEADER + tcp6_lines)
        return proc_root

    def _daemon_env(self, proc_root, **overrides):
        env = {
            "VERIFY_PROC_ROOT": str(proc_root),
            "VERIFY_DAEMON_POLL_SECS": "0.05",
            "VERIFY_DAEMON_SETTLE_SECS": "0",
            "STUB_DAEMON_PID": "4242",
        }
        env.update(overrides)
        return env

    def test_default_entrypoint_daemon_passes_with_empty_args(self):
        # Issue #747: with empty DAEMON_ARGS, podman run must start the image
        # with its default entrypoint and pass no extra command arguments.
        proc_root = self._make_proc(
            tcp_lines="   0: 00000000:0801 00000000:0000 0A 00000000:00000000 00:00000000 00000000     0        0 12345\n"
        )
        result = self.run_verify(
            image="nfs-ganesha",
            extra_env=self._daemon_env(proc_root),
            DAEMON_ARGS="",
            DAEMON_TCP_PORT="2049",
            DAEMON_TIMEOUT="2",
        )
        self.assertPassed(result)
        self.assertIn("OK: nfs-ganesha daemon listens on TCP 2049", result.stdout)
        calls = self.run_invocations()
        self.assertEqual(len(calls), 1)
        self.assertIn("-d", calls[0])
        self.assertIn("--passwd=false", calls[0])
        self.assertEqual(calls[0][-1], "registry.invalid/projectbluefin/nfs-ganesha:build")

    def test_ipv4_listening_daemon_passes(self):
        # 2049 == 0x0801, state 0A == TCP_LISTEN
        proc_root = self._make_proc(
            tcp_lines="   0: 00000000:0801 00000000:0000 0A 00000000:00000000 00:00000000 00000000     0        0 12345\n"
        )
        result = self.run_verify(
            image="nfs-ganesha",
            extra_env=self._daemon_env(proc_root),
            DAEMON_ARGS="-F\n-L\nSTDERR\n-f\n/etc/ganesha/ganesha.conf",
            DAEMON_TCP_PORT="2049",
            DAEMON_TIMEOUT="2",
        )
        self.assertPassed(result)
        self.assertIn("OK: nfs-ganesha daemon listens on TCP 2049", result.stdout)
        calls = self.run_invocations()
        self.assertEqual(len(calls), 1)
        self.assertIn("-d", calls[0])
        self.assertIn("--passwd=false", calls[0])
        self.assertEqual(
            calls[0][-5:],
            ["-F", "-L", "STDERR", "-f", "/etc/ganesha/ganesha.conf"],
        )

    def test_ipv6_only_listening_daemon_passes_even_without_tcp_match(self):
        proc_root = self._make_proc(
            tcp_lines="",
            tcp6_lines="   0: 00000000000000000000000000000000:0801 00000000000000000000000000000000:0000 0A 00000000:00000000 00:00000000 00000000     0        0 12345\n",
        )
        result = self.run_verify(
            image="nfs-ganesha",
            extra_env=self._daemon_env(proc_root),
            DAEMON_ARGS="-F",
            DAEMON_TCP_PORT="2049",
            DAEMON_TIMEOUT="2",
        )
        self.assertPassed(result)

    def test_exited_daemon_fails_and_dumps_logs(self):
        proc_root = self._make_proc()
        result = self.run_verify(
            image="nfs-ganesha",
            extra_env=self._daemon_env(
                proc_root,
                STUB_DAEMON_RUNNING="false",
                STUB_DAEMON_LOGS="FATAL: open(/var/run/ganesha/ganesha.pid) Permission denied",
            ),
            DAEMON_ARGS="-F",
            DAEMON_TCP_PORT="2049",
            DAEMON_TIMEOUT="2",
        )
        self.assertFailed(result, "daemon exited before listening on TCP 2049")
        self.assertIn("Permission denied", result.stderr)

    def test_non_listen_state_does_not_satisfy_probe_and_times_out(self):
        # State 01 is ESTABLISHED, not 0A (LISTEN); must time out and fail.
        proc_root = self._make_proc(
            tcp_lines="   0: 0100007F:0801 0100007F:9999 01 00000000:00000000 00:00000000 00000000     0        0 12345\n"
        )
        result = self.run_verify(
            image="nfs-ganesha",
            extra_env=self._daemon_env(
                proc_root,
                STUB_DAEMON_LOGS="waiting on something",
            ),
            DAEMON_ARGS="-F",
            DAEMON_TCP_PORT="2049",
            DAEMON_TIMEOUT="1",
        )
        self.assertFailed(result, "did not listen on TCP 2049 within 1s")
        self.assertIn("waiting on something", result.stderr)

    def test_daemon_exiting_after_bind_fails_settle_check(self):
        proc_root = self._make_proc(
            tcp_lines="   0: 00000000:0801 00000000:0000 0A 00000000:00000000 00:00000000 00000000     0        0 12345\n"
        )
        seq = self.work / "running.seq"
        seq.write_text("true\nfalse\n")
        result = self.run_verify(
            image="nfs-ganesha",
            extra_env=self._daemon_env(
                proc_root,
                STUB_DAEMON_RUNNING_SEQ=str(seq),
                STUB_DAEMON_LOGS="crashed after bind",
            ),
            DAEMON_ARGS="-F",
            DAEMON_TCP_PORT="2049",
            DAEMON_TIMEOUT="2",
        )
        self.assertFailed(result, "exited right after binding TCP 2049")
        self.assertIn("crashed after bind", result.stderr)

    def test_daemon_args_preserve_spaces_and_globs(self):
        (self.work / "should-not-glob.conf").touch()
        proc_root = self._make_proc(
            tcp_lines="   0: 00000000:0801 00000000:0000 0A 00000000:00000000 00:00000000 00000000     0        0 12345\n"
        )
        result = self.run_verify(
            image="nfs-ganesha",
            extra_env=self._daemon_env(proc_root),
            DAEMON_ARGS="--cfg\nwith space\n*.conf",
            DAEMON_TCP_PORT="2049",
            DAEMON_TIMEOUT="2",
        )
        self.assertPassed(result)
        self.assertEqual(self.run_invocations()[0][-3:], ["--cfg", "with space", "*.conf"])


if __name__ == "__main__":
    unittest.main()
