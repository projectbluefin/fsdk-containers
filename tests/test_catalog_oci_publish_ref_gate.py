"""Ensure oci-images.yml only logs in and publishes from refs/heads/main (#752)."""

from pathlib import Path
import re
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_PATH = ROOT / ".github/workflows/oci-images.yml"


def eval_condition(condition, *, event, ref, build_result="success", cancelled=False):
    """Evaluate a GitHub Actions `if:` expression over event/ref/build state."""
    expression = condition.replace("!cancelled()", repr(not cancelled))
    expression = expression.replace("cancelled()", repr(cancelled))
    values = {
        "github.event_name": event,
        "github.ref": ref,
        "needs.build.result": build_result,
    }
    for name, value in values.items():
        expression = expression.replace(name, repr(value))
    expression = expression.replace("&&", " and ").replace("||", " or ")
    if not re.fullmatch(r"[\w\s'()/=!.-]+", expression):
        raise ValueError(f"Unsupported condition: {condition}")
    return bool(eval(expression, {"__builtins__": {}}, {}))


class OciPublishRefGateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workflow = yaml.safe_load(WORKFLOW_PATH.read_text())
        cls.jobs = cls.workflow["jobs"]
        cls.build_steps = {
            step["name"]: step
            for step in cls.jobs["build"]["steps"]
            if "name" in step
        }

    def test_all_three_publish_gates_require_main_ref(self):
        gates = {
            "build / Log in to ghcr": self.build_steps["Log in to ghcr"].get("if", ""),
            "build / Publish architecture image": self.build_steps[
                "Publish architecture image"
            ].get("if", ""),
            "manifest job": self.jobs["manifest"].get("if", ""),
        }
        for label, condition in gates.items():
            with self.subTest(gate=label):
                self.assertIn("refs/heads/main", condition)
                self.assertIn("github.ref == 'refs/heads/main'", condition)

    def test_non_main_manual_dispatch_verifies_without_publishing(self):
        self.assertNotIn(
            "if",
            self.build_steps["Build and verify image"],
            "non-main manual runs should still build and verify",
        )
        gates = (
            ("build / Log in to ghcr", self.build_steps["Log in to ghcr"]["if"]),
            (
                "build / Publish architecture image",
                self.build_steps["Publish architecture image"]["if"],
            ),
            ("manifest job", self.jobs["manifest"]["if"]),
        )
        for ref in ("refs/heads/feature", "refs/heads/main-test", "refs/tags/v1.0.0"):
            for event in ("workflow_dispatch", "push", "repository_dispatch"):
                for label, condition in gates:
                    with self.subTest(gate=label, event=event, ref=ref):
                        self.assertFalse(
                            eval_condition(condition, event=event, ref=ref),
                            f"{label} must stay disabled for {event} on {ref}",
                        )

    def test_main_push_and_dispatch_publish_while_repository_dispatch_skips(self):
        gates = (
            ("build / Log in to ghcr", self.build_steps["Log in to ghcr"]["if"]),
            (
                "build / Publish architecture image",
                self.build_steps["Publish architecture image"]["if"],
            ),
            ("manifest job", self.jobs["manifest"]["if"]),
        )
        for event in ("push", "workflow_dispatch"):
            for label, condition in gates:
                with self.subTest(gate=label, event=event):
                    self.assertTrue(
                        eval_condition(
                            condition, event=event, ref="refs/heads/main"
                        ),
                        f"{label} should run for {event} on refs/heads/main",
                    )

        for label, condition in gates:
            with self.subTest(gate=label, event="repository_dispatch"):
                self.assertFalse(
                    eval_condition(
                        condition,
                        event="repository_dispatch",
                        ref="refs/heads/main",
                    ),
                    f"{label} must skip repository_dispatch even when github.ref is main",
                )

    def test_manifest_still_requires_successful_uncancelled_build(self):
        condition = self.jobs["manifest"]["if"]
        self.assertFalse(
            eval_condition(
                condition,
                event="push",
                ref="refs/heads/main",
                build_result="failure",
            )
        )
        self.assertFalse(
            eval_condition(
                condition,
                event="workflow_dispatch",
                ref="refs/heads/main",
                cancelled=True,
            )
        )

    def test_every_build_registry_step_is_main_gated(self):
        for step in self.jobs["build"]["steps"]:
            run_script = step.get("run", "")
            if "podman login" in run_script or "push-staging" in run_script:
                with self.subTest(step=step.get("name")):
                    self.assertIn(
                        "github.ref == 'refs/heads/main'", step.get("if", "")
                    )


if __name__ == "__main__":
    unittest.main()
