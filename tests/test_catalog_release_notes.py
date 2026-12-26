"""Unit tests for scripts/generate_release_notes.py and cliff.toml."""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "generate_release_notes.py"
WORKFLOW = ROOT / ".github" / "workflows" / "build.yml"

SPEC = importlib.util.spec_from_file_location("generate_release_notes", SCRIPT)
assert SPEC and SPEC.loader
MOD = importlib.util.module_from_spec(SPEC)
sys.modules["generate_release_notes"] = MOD
SPEC.loader.exec_module(MOD)


class ReleaseNotesTests(unittest.TestCase):
    def test_dry_run_dispatch_does_not_publish(self):
        # github.event.inputs values are strings; GitHub casts 'true' to NaN
        # when comparing with a boolean, so `!= true` never stops a dry run.
        workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
        publish = [
            step for step in workflow["jobs"]["release"]["steps"]
            if "gh release create" in step.get("run", "")
        ]
        self.assertEqual(len(publish), 1)
        self.assertRegex(
            publish[0]["if"],
            r"&&\s*\(github\.event_name != 'workflow_dispatch' \|\| github\.event\.inputs\.release_dry_run != 'true'\)\s*$",
        )

    def test_parse_fsdk_pin(self):
        text = "kind: git_repo\nsources:\n  - ref: freedesktop-sdk-26.08.6-0-gabcdef123456\n"
        self.assertEqual(
            MOD.parse_fsdk_pin(text),
            ("26.08.6", "freedesktop-sdk-26.08.6-0-gabcdef123456"),
        )

    def test_is_prerelease_and_minor_line(self):
        self.assertTrue(MOD.is_prerelease("26.08beta.3"))
        self.assertTrue(MOD.is_prerelease("26.08rc.1"))
        self.assertFalse(MOD.is_prerelease("26.08.6"))
        self.assertEqual(MOD.minor_line("26.08.6"), "26.08")
        self.assertEqual(MOD.minor_line("26.08beta.3"), "26.08")

    def test_extract_and_diff_renovate_pins(self):
        prev_tree = {
            "elements/buildah/buildah.bst": (
                "variables:\n"
                "  # renovate: datasource=github-tags depName=containers/buildah\n"
                "  buildah_version: '1.45.2'\n"
            ),
            "elements/node/node.bst": (
                "variables:\n"
                "  # renovate: datasource=node-version depName=node versioning=node\n"
                '  node_version: "26.15.0"\n'
            ),
        }
        curr_tree = {
            "elements/buildah/buildah.bst": (
                "variables:\n"
                "  # renovate: datasource=github-tags depName=containers/buildah\n"
                "  buildah_version: '1.45.2'\n"
            ),
            "elements/node/node.bst": (
                "variables:\n"
                "  # renovate: datasource=node-version depName=node versioning=node\n"
                '  node_version: "26.15.1"\n'
            ),
            "elements/lab-runner/yq.bst": (
                "variables:\n"
                "  # renovate: datasource=github-releases depName=mikefarah/yq\n"
                '  yq_version: "4.55.1"\n'
            ),
        }
        prev_pins = MOD.extract_renovate_pins(prev_tree)
        curr_pins = MOD.extract_renovate_pins(curr_tree)
        updates = MOD.diff_component_pins(prev_pins, curr_pins)
        self.assertEqual(
            updates,
            [
                {
                    "component": "mikefarah/yq",
                    "previous": "—",
                    "current": "4.55.1",
                    "targets": ["lab-runner"],
                },
                {
                    "component": "node",
                    "previous": "26.15.0",
                    "current": "26.15.1",
                    "targets": ["node"],
                },
            ],
        )

    def test_load_brew_version(self):
        self.assertEqual(MOD.load_brew_version("  track: 7.0.21\n"), "7.0.21")
        self.assertIsNone(MOD.load_brew_version("kind: manual\n"))

    def test_build_manifest_and_render_markdown_with_sysexts(self):
        targets = {
            "oci_images": ["base", "node"],
            "sysexts": [
                {
                    "name": "example-sysext",
                    "version": "1.2.3",
                    "format": "erofs raw",
                    "architectures": ["x86_64", "aarch64"],
                }
            ],
        }
        catalog = {
            "base": {"kind": "distroless", "export_description": "Minimal distroless base"},
            "node": {"kind": "distroless", "description": "Distroless Node.js"},
        }
        digests = {
            "oci_images": {
                "base": {"digest": "sha256:" + "a" * 64},
                "node": {"digest": "sha256:" + "b" * 64},
            },
            "layers": {
                "printing-runtime-layer": {"digest": "sha256:" + "c" * 64},
                "printing-base-devel": {"tags": ["x86_64-latest", "aarch64-latest"]},
            },
        }
        manifest = MOD.build_manifest(
            fsdk_version="26.08.7",
            fsdk_ref="freedesktop-sdk-26.08.7-0-g1234567",
            git_sha="deadbeef",
            prev_tag="v26.08.6",
            targets=targets,
            catalog_records=catalog,
            component_updates=[
                {"component": "node", "previous": "26.15.0", "current": "26.15.1", "targets": ["node"]}
            ],
            brew_version="7.0.21",
            digests=digests,
        )
        self.assertEqual(manifest["tag"], "v26.08.7")
        self.assertFalse(manifest["prerelease"])
        self.assertEqual(len(manifest["oci_images"]), 2)
        self.assertEqual(len(manifest["layers"]), 2)
        self.assertEqual(
            [item["name"] for item in manifest["machine_images_and_sysexts"]],
            ["brew", "example-sysext"],
        )

        md = MOD.render_markdown(manifest, changelog="### Features\n- feat: test (abc1234)\n")
        for needle in (
            "## Freedesktop-SDK `26.08.7`",
            "## Component & Runtime Updates (since `v26.08.6`)",
            "## Published OCI Containers",
            "`ghcr.io/projectbluefin/base:26.08.7`",
            "## Shared Runtime Layers & Build Bundles",
            "`printing-runtime-layer`",
            "`printing-base-devel`",
            "## Machine Images & Sysexts",
            "`brew`",
            "`example-sysext`",
            "## What's Changed Since `v26.08.6`",
            "cosign verify",
            "gh attestation verify",
            "oras discover",
        ):
            self.assertIn(needle, md)

    def test_cliff_toml_is_valid(self):
        cfg = tomllib.loads((ROOT / "cliff.toml").read_text(encoding="utf-8"))
        self.assertTrue(cfg["git"]["conventional_commits"])
        self.assertEqual(cfg["git"]["tag_pattern"], "v[0-9].*")
        groups = {p.get("group") for p in cfg["git"]["commit_parsers"]}
        self.assertIn("Component & Runtime Updates", groups)
        self.assertIn("Maintenance", groups)

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_detect_prev_tag_ranks_prereleases_below_final(self):
        # Regression for #724: git's plain version sort put v26.08rc.1 above
        # v26.08.5, so release notes diffed against an old test build.
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            env = {
                **os.environ,
                "GIT_AUTHOR_NAME": "test",
                "GIT_AUTHOR_EMAIL": "test@example.invalid",
                "GIT_COMMITTER_NAME": "test",
                "GIT_COMMITTER_EMAIL": "test@example.invalid",
            }

            def git(*args: str) -> None:
                subprocess.run(["git", *args], cwd=repo, env=env, check=True, capture_output=True)

            git("init", "-q")
            git("-c", "commit.gpgsign=false", "commit", "-q", "--allow-empty", "-m", "init")
            for tag in ("v26.08beta.3", "v26.08rc.1", "v26.08.5"):
                git("-c", "tag.gpgsign=false", "tag", tag)

            self.assertEqual(MOD._detect_prev_tag(repo, "v26.08.6"), "v26.08.5")
            # The tag being released is skipped even when it is the newest.
            git("-c", "tag.gpgsign=false", "tag", "v26.08.6")
            self.assertEqual(MOD._detect_prev_tag(repo, "v26.08.6"), "v26.08.5")


if __name__ == "__main__":
    unittest.main()
