"""Workflow security and publication contract tests.

Validates safety invariants in .github/workflows/ and Justfile:
- printing-runtime-layer.yml: needs.build.result == 'success' requirement,
  same-run immutable index assembly, per-arch signing on all refs (including
  removal-of-signing mutations),
  compat-auth-file login for cosign, and safe Justfile cleanup.
"""

from pathlib import Path
import json
import os
import re
import subprocess
import tempfile
import unittest
import yaml


ROOT = Path(__file__).parents[1]
WORKFLOW_DIR = ROOT / ".github" / "workflows"
JUSTFILE = ROOT / "just" / "printing.just"


def _job(name):
    doc = yaml.safe_load((WORKFLOW_DIR / "printing-runtime-layer.yml").read_text())
    return doc["jobs"][name]


def _step_script(job, step):
    return next(s["run"] for s in _job(job)["steps"] if s.get("name") == step)


class PrintingRuntimeLayerContractTests(unittest.TestCase):
    """Contracts for printing runtime layer workflow and recipes."""

    def _run_script(self, script, ref="refs/heads/producer-proof", extra_env=None,
                    expect_failure=False, output_symlink=False):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            binary = work / "bin"
            protected = work / "protected"
            protected.mkdir()
            marker = protected / "keep"
            marker.write_text("do not remove")
            if output_symlink:
                (work / ".build-out").symlink_to(protected, target_is_directory=True)
            else:
                (work / ".build-out").mkdir()
                (work / ".build-out/stale").write_text("old output")
            binary.mkdir()
            # Workflow steps call this helper; run the command once without sleeping.
            retry = work / "scripts" / "retry-backoff.sh"
            retry.parent.mkdir()
            retry.write_text('#!/bin/bash\nexec "$@"\n')
            retry.chmod(0o755)
            home = work / "home"
            (home / ".docker").mkdir(parents=True)
            (home / ".docker/config.json").write_text('{"auths": {}}')
            stub = binary / "command"
            stub.write_text(
                "#!/usr/bin/env python3\n"
                "import json, os, sys\n"
                "from pathlib import Path\n"
                "name = Path(sys.argv[0]).name\n"
                "args = sys.argv[1:]\n"
                "log = Path(os.environ['CALLS'])\n"
                "prior = [json.loads(l) for l in log.read_text().splitlines()] if log.exists() else []\n"
                "with open(log, 'a') as stream:\n"
                "    stream.write(json.dumps([name, *args]) + '\\n')\n"
                "def tags():\n"
                "    out = set(os.environ.get('PUBLISHED', '').split())\n"
                "    for c in prior:\n"
                "        if c[:2] == ['podman', 'push'] or c[:2] == ['skopeo', 'copy']:\n"
                "            out.add(c[-1].rsplit(':', 1)[-1])\n"
                "        elif c[:3] == ['docker', 'buildx', 'imagetools']:\n"
                "            out.add(c[c.index('-t') + 1].rsplit(':', 1)[-1])\n"
                "    return out\n"
                "if name == 'podman' and args[0] == 'pull':\n"
                "    print('fixture-image')\n"
                "elif name == 'skopeo' and args[0] == 'inspect':\n"
                "    json.loads(Path(args[args.index('--authfile') + 1]).read_text())\n"
                "    ref = args[-1]\n"
                "    if '@' not in ref and ref.rsplit(':', 1)[-1] not in tags():\n"
                "        sys.exit(1)\n"
                "    print(json.dumps({'Digest': 'sha256:' + 'a' * 64}))\n"
                "elif name == 'cosign' and args[0] == 'sign' and os.environ.get('FAIL_SIGN'):\n"
                "    sys.exit(1)\n"
                "elif name == 'cosign' and args[0] == 'verify':\n"
                "    if not (os.environ.get('SIGNED_IDENTITY') == args[args.index('--certificate-identity') + 1] or any(c[:2] == ['cosign', 'sign'] for c in prior)):\n"
                "        sys.exit(1)\n"
            )
            stub.chmod(0o755)
            for command in ("podman", "docker", "cosign", "skopeo", "just"):
                (binary / command).symlink_to(stub)
            env = dict(
                os.environ, PATH=f"{binary}:{os.environ['PATH']}", HOME=str(home),
                CALLS=str(work / "calls"), REF=ref, RUN_ID="42",
                KEY_TAG="", TAGS="x86_64-run-42", LAYER_REPO="example.invalid/printing",
                SIGNER=f"https://github.com/projectbluefin/fsdk-containers/.github/workflows/printing-runtime-layer.yml@{ref}",
                GITHUB_STEP_SUMMARY=str(work / "summary"),
            )
            if extra_env:
                env.update(extra_env)
            script = script.replace("${{ github.actor }}", "fixture-user")
            script = script.replace("${{ secrets.GITHUB_TOKEN }}", "fixture-token")
            result = subprocess.run(
                ["bash", "-euo", "pipefail", "-c", script],
                cwd=work, env=env, check=not expect_failure, capture_output=True, text=True,
            )
            if expect_failure:
                self.assertNotEqual(result.returncode, 0)
            self.assertEqual(marker.read_text(), "do not remove")
            calls = work / "calls"
            return [json.loads(line) for line in calls.read_text().splitlines()] if calls.exists() else []

    def test_publish_scripts_sign_and_verify_on_main_and_proof_refs(self):
        doc = yaml.safe_load((WORKFLOW_DIR / "printing-runtime-layer.yml").read_text())
        for job, step in (
            ("build", "Push architecture image and sign"),
            ("manifest", "Assemble multi-arch index, sign, and verify"),
        ):
            script = next(s["run"] for s in doc["jobs"][job]["steps"] if s.get("name") == step)
            for ref in ("refs/heads/main", "refs/heads/producer-proof"):
                with self.subTest(job=job, ref=ref):
                    calls = self._run_script(script, ref)
                    self.assertIn(
                        ["cosign", "sign", "-y", "example.invalid/printing@sha256:" + "a" * 64],
                        calls,
                    )
                    verifies = [call for call in calls if call[:2] == ["cosign", "verify"]]
                    self.assertTrue(verifies)
                    for call in verifies:
                        self.assertIn("--certificate-identity", call)
                        self.assertNotIn("--certificate-identity-regexp", call)

    def test_build_push_reuses_existing_key_tag_without_repushing(self):
        """When KEY_TAG is already published, build job must copy by digest, not podman push."""
        script = _step_script("build", "Push architecture image and sign")
        key_tag = "x86_64-" + "b" * 64
        tags = f"x86_64-run-42 {key_tag}"
        calls = self._run_script(
            script,
            "refs/heads/main",
            extra_env={"KEY_TAG": key_tag, "TAGS": tags, "PUBLISHED": key_tag,
                       "SIGNED_IDENTITY": "https://github.com/projectbluefin/fsdk-containers/.github/workflows/printing-runtime-layer.yml@refs/heads/main"},
        )
        self.assertFalse(any(call[:2] == ["podman", "push"] for call in calls))
        self.assertFalse(any(call[:2] == ["cosign", "sign"] for call in calls))
        copies = [call for call in calls if call[:2] == ["skopeo", "copy"]]
        self.assertEqual(len(copies), 1)
        for call in copies:
            self.assertIn("--preserve-digests", call)

    def test_existing_unsigned_key_is_not_signed_or_realiased(self):
        script = _step_script("build", "Push architecture image and sign")
        key_tag = "x86_64-" + "b" * 64
        calls = self._run_script(
            script, "refs/heads/main", expect_failure=True,
            extra_env={"KEY_TAG": key_tag, "TAGS": f"x86_64-run-42 {key_tag}",
                       "PUBLISHED": key_tag},
        )
        self.assertTrue(any(call[:2] == ["cosign", "verify"] for call in calls))
        self.assertFalse(any(call[:2] in (["cosign", "sign"], ["skopeo", "copy"],
                                        ["podman", "push"]) for call in calls))

    def test_existing_proof_signature_cannot_authorize_main_reuse(self):
        script = _step_script("build", "Push architecture image and sign")
        key_tag = "x86_64-" + "b" * 64
        calls = self._run_script(
            script, "refs/heads/main", expect_failure=True,
            extra_env={"KEY_TAG": key_tag, "TAGS": f"x86_64-run-42 {key_tag}",
                       "PUBLISHED": key_tag,
                       "SIGNED_IDENTITY": "https://github.com/projectbluefin/fsdk-containers/.github/workflows/printing-runtime-layer.yml@refs/heads/producer-proof"},
        )
        self.assertFalse(any(call[:2] in (["cosign", "sign"], ["skopeo", "copy"])
                             for call in calls))

    def test_build_push_pushes_and_signs_when_key_tag_missing(self):
        """A new key is signed under its per-run tag before the keyed tag is created."""
        script = _step_script("build", "Push architecture image and sign")
        key_tag = "x86_64-" + "b" * 64
        tags = f"x86_64-run-42 {key_tag}"
        calls = self._run_script(
            script,
            "refs/heads/main",
            extra_env={"KEY_TAG": key_tag, "TAGS": tags},
        )
        repo = "example.invalid/printing"
        digest = f"{repo}@sha256:" + "a" * 64
        writes = [(*call[:2], call[-1]) for call in calls
                  if call[:2] in (["podman", "push"], ["cosign", "sign"], ["skopeo", "copy"])]
        self.assertEqual(writes, [
            ("podman", "push", f"{repo}:x86_64-run-42"),
            ("cosign", "sign", digest),
            ("skopeo", "copy", f"docker://{repo}:{key_tag}"),
        ])
        copy = next(call for call in calls if call[:2] == ["skopeo", "copy"])
        self.assertIn("--preserve-digests", copy)
        self.assertEqual(copy[-2], f"docker://{digest}")

    def test_failed_signature_leaves_no_keyed_tag(self):
        """An unsigned keyed tag would make every later run with that key fail (#815)."""
        script = _step_script("build", "Push architecture image and sign")
        key_tag = "x86_64-" + "b" * 64
        calls = self._run_script(
            script, "refs/heads/main", expect_failure=True,
            extra_env={"KEY_TAG": key_tag, "TAGS": f"x86_64-run-42 {key_tag}",
                       "FAIL_SIGN": "1"},
        )
        self.assertTrue(any(call[:2] == ["cosign", "sign"] for call in calls))
        writes = [call for call in calls
                  if call[:2] in (["podman", "push"], ["skopeo", "copy"])]
        self.assertEqual([call[-1] for call in writes],
                         ["example.invalid/printing:x86_64-run-42"])

    def test_publish_scripts_fail_when_signing_is_removed(self):
        """Dropping `cosign sign` must make verification, and the job, fail."""
        for job, step in (
            ("build", "Push architecture image and sign"),
            ("manifest", "Assemble multi-arch index, sign, and verify"),
        ):
            script = _step_script(job, step)
            mutated = re.sub(r"cosign sign\b[^\n]*", "true", script)
            self.assertNotEqual(mutated, script)
            with self.subTest(job=job):
                with self.assertRaises(subprocess.CalledProcessError) as failure:
                    self._run_script(mutated, "refs/heads/main")
                self.assertNotIn("syntax error", failure.exception.stderr)
                self._run_script(script, "refs/heads/main")

    def test_publish_scripts_keep_credentials_off_skopeo_argv(self):
        doc = yaml.safe_load((WORKFLOW_DIR / "printing-runtime-layer.yml").read_text())
        for job, step in (
            ("build", "Push architecture image and sign"),
            ("manifest", "Assemble multi-arch index, sign, and verify"),
        ):
            script = next(s["run"] for s in doc["jobs"][job]["steps"] if s.get("name") == step)
            with self.subTest(job=job):
                calls = [call for call in self._run_script(script) if call[0] == "skopeo"]
                self.assertTrue(calls)
                for call in calls:
                    self.assertNotIn("--creds", call)
                    self.assertFalse(any("fixture-token" in arg for arg in call))
                    self.assertIn("--authfile", call)

    def test_build_recipe_uses_working_source_cache_options(self):
        content = JUSTFILE.read_text()
        recipe = re.search(
            r"^build-printing-runtime-layer:\n(?P<body>(?:[ \t]+[^\n]*(?:\n|$)|\n)+)",
            content, re.MULTILINE | re.DOTALL,
        )
        self.assertIsNotNone(recipe)
        calls = self._run_script(recipe.group("body"))
        build = next(call for call in calls if call[:2] == ["just", "bst"] and "build" in call)
        self.assertEqual(build, [
            "just", "bst", "--network-retries", "5", "build",
            "--ignore-project-source-remotes",
            "--source-remote", "url=https://cache.projectbluefin.io:11001,push=false",
            "oci/printing-runtime-layer.bst",
        ])


    def test_manifest_assembles_from_immutable_same_run_refs(self):
        """Each ref gets its own index tag and same-run architecture inputs."""
        for ref, index_tag in (("refs/heads/main", "run-42"),
                               ("refs/heads/producer-proof", "test-42")):
            with self.subTest(ref=ref):
                calls = self._run_script(_step_script(
                    "manifest", "Assemble multi-arch index, sign, and verify"), ref)
                creates = [call for call in calls if call[:3] == ["docker", "buildx", "imagetools"]]
                self.assertEqual(len(creates), 1)
                self.assertEqual(creates[0][creates[0].index("-t") + 1],
                                 f"example.invalid/printing:{index_tag}")
                self.assertEqual(creates[0][-2:], [
                    "example.invalid/printing:x86_64-run-42",
                    "example.invalid/printing:aarch64-run-42",
                ])

    def test_build_pushes_same_run_tag_on_main_and_proof_refs(self):
        """build job must publish the <arch>-run-<run_id> tag the manifest consumes."""
        step = next(s for s in _job("build")["steps"] if s.get("id") == "tags")
        for ref in ("refs/heads/main", "refs/heads/producer-proof"):
            with self.subTest(ref=ref), tempfile.TemporaryDirectory() as directory:
                out = Path(directory) / "out"
                out.touch()
                script = step["run"].replace('"$(just printing-runtime-layer-key)"', '"' + "b" * 64 + '"')
                subprocess.run(
                    ["bash", "-euo", "pipefail", "-c", script], check=True, capture_output=True,
                    env=dict(os.environ, REF=ref, RUN_ID="42", ARCH="x86_64", GITHUB_OUTPUT=str(out)),
                )
                outputs = dict(line.split("=", 1) for line in out.read_text().splitlines())
                self.assertEqual(outputs["tags"].split(), [
                    "x86_64-run-42",
                    "x86_64-" + "b" * 64 if ref == "refs/heads/main" else "x86_64-test-42",
                ])


    def test_key_recipes_use_the_shared_retrying_helper(self):
        """Both key recipes must delegate, so neither can mask a failed bst show."""
        content = JUSTFILE.read_text()
        for recipe, element in (
            ("printing-base-key", "printing/base.bst"),
            ("printing-runtime-layer-key", "oci/printing-runtime-layer.bst"),
        ):
            with self.subTest(recipe=recipe):
                body = re.search(
                    rf"^{re.escape(recipe)}:\n(?P<body>(?:[ \t]+[^\n]*(?:\n|$)|\n)+)",
                    content, re.MULTILINE | re.DOTALL,
                )
                self.assertIsNotNone(body)
                self.assertIn(f"scripts/bst-key.sh {element}", body.group("body"))
                self.assertNotIn("2>/dev/null", body.group("body"))

    def _run_bst_key(self, failures, success_stderr=""):
        script = ROOT / "scripts" / "bst-key.sh"
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            binary = work / "bin"
            binary.mkdir()
            counter = work / "count"
            counter.write_text("0")
            fake = binary / "just"
            fake.write_text(
                "#!/usr/bin/env bash\n"
                "set -euo pipefail\n"
                'n=$(( $(cat "${FAKE_JUST_COUNT}") + 1 ))\n'
                'printf \'%s\\n\' "${n}" > "${FAKE_JUST_COUNT}"\n'
                'if [[ "${n}" -le "${FAKE_JUST_FAILURES}" ]]; then\n'
                "  echo 'ERROR: junction fetch timed out' >&2\n"
                "  exit 1\n"
                "fi\n"
                "printf '%064d\\n' 0\n"
                'if [[ -n "${FAKE_JUST_SUCCESS_STDERR}" ]]; then\n'
                '  printf \'%s\\n\' "${FAKE_JUST_SUCCESS_STDERR}" >&2\n'
                "fi\n"
            )
            fake.chmod(0o755)
            env = dict(
                os.environ, PATH=f"{binary}:{os.environ['PATH']}",
                BST_KEY_RETRY_DELAYS="0 0",
                FAKE_JUST_COUNT=str(counter),
                FAKE_JUST_FAILURES=str(failures),
                FAKE_JUST_SUCCESS_STDERR=success_stderr,
            )
            result = subprocess.run(
                [str(script), "printing/base.bst"], env=env,
                capture_output=True, text=True,
            )
            return result, int(counter.read_text().strip())

    def test_bst_key_retries_a_transient_failure(self):
        result, attempts = self._run_bst_key(failures=2)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "0" * 64 + "\n")
        self.assertEqual(attempts, 3)
        self.assertIn("failed (attempt 1/3)", result.stderr)

    def test_bst_key_keeps_a_stderr_warning_out_of_the_key(self):
        """Only stdout can carry the key: a warning on stderr after it must not
        make the helper retry, or fail, a lookup that already resolved."""
        result, attempts = self._run_bst_key(
            failures=0, success_stderr="WARNING: cache server is slow",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "0" * 64 + "\n")
        self.assertEqual(attempts, 1)

    def test_bst_key_fails_loudly_after_the_last_attempt(self):
        """A failed resolution must not print an empty key with a success status."""
        result, attempts = self._run_bst_key(failures=99)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertEqual(attempts, 3)
        self.assertIn("junction fetch timed out", result.stderr)
        self.assertIn("has no full key after 3 attempts", result.stderr)

    def test_build_recipe_rejects_symlink_without_touching_target(self):
        content = JUSTFILE.read_text()
        recipe = re.search(
            r"^build-printing-runtime-layer:\n(?P<body>(?:[ \t]+[^\n]*(?:\n|$)|\n)+)",
            content, re.MULTILINE | re.DOTALL,
        )
        calls = self._run_script(recipe.group("body"), output_symlink=True,
                                 expect_failure=True)
        self.assertEqual(calls, [])

    def test_pr_gate_lives_in_ci_yml_without_publication_privileges(self):
        """Pull-request printing builds run under ci.yml's required
        `PR builds` gate, never in printing-runtime-layer.yml (#656)."""
        publisher = yaml.safe_load(
            (WORKFLOW_DIR / "printing-runtime-layer.yml").read_text()
        )
        # PyYAML parses `on:` as boolean True.
        self.assertNotIn("pull_request", publisher[True])
        self.assertNotIn("verify", publisher["jobs"])

        ci_wf = yaml.safe_load((WORKFLOW_DIR / "ci.yml").read_text())
        pr_job = ci_wf["jobs"]["pr-build-printing"]
        self.assertEqual(pr_job["permissions"], {"contents": "read"})
        self.assertEqual(
            pr_job["strategy"]["matrix"]["arch"],
            ["x86_64", "aarch64"],
        )
        run_step = next(s["run"] for s in pr_job["steps"] if "run" in s)
        calls = self._run_script(run_step)
        self.assertIn(["just", "bst", "source", "fetch", "gnome-build-meta.bst"], calls)
        self.assertIn(["just", "build-printing-runtime-layer"], calls)
        self.assertIn([
            "just", "bst", "--network-retries", "5", "build",
            "--ignore-project-source-remotes",
            "--source-remote", "url=https://cache.projectbluefin.io:11001,push=false",
            "printing/foomatic-db.bst", "printing/mutool.bst",
        ], calls)
        podman_runs = [c for c in calls if c[:2] == ["podman", "run"]]
        self.assertEqual(len(podman_runs), 3)
        for call in podman_runs:
            self.assertIn("--network", call)
            self.assertEqual(call[call.index("--network") + 1], "none")
        self.assertFalse(
            any(
                c[:2] in (["podman", "login"], ["podman", "push"], ["skopeo", "copy"])
                or c[0] == "cosign"
                for c in calls
            )
        )


if __name__ == "__main__":
    unittest.main()
