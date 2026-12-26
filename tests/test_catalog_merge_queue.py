"""Protect the required queue checks from accidentally publishing images."""

from pathlib import Path
import os
import subprocess
import re
import unittest

import yaml


WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/ci.yml"
BUILD_WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/build.yml"


def enabled(condition, event, any_oci=True, printing=True, matrix_any_oci=True,
            matrix_result="success", release_only=False, ref="refs/heads/main"):
    """Evaluate the workflow's simple event and changed-target conditions."""
    expression = condition.replace("always()", "True").replace("!cancelled()", "True")
    values = {
        "github.event_name": event,
        "github.ref": ref,
        "github.event.inputs.release_only": str(release_only).lower(),
        "needs.changed-targets.outputs.any_oci": str(any_oci).lower(),
        "needs.changed-targets.outputs.printing": str(printing).lower(),
        "needs.matrix.outputs.any_oci": str(matrix_any_oci).lower(),
        "needs.matrix.result": matrix_result,
        "needs.oci-images.result": "success" if matrix_any_oci else "skipped",
    }
    for name, value in values.items():
        expression = expression.replace(name, repr(value))
    expression = expression.replace("&&", " and ").replace("||", " or ")
    if not re.fullmatch(r"[\w\s'()=!/]+", expression):
        raise ValueError(f"Unsupported job condition: {condition}")
    return eval(expression, {"__builtins__": {}}, {})


class MergeQueueTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workflow = yaml.safe_load(WORKFLOW.read_text())
        cls.jobs = cls.workflow["jobs"]
        cls.build_workflow = yaml.safe_load(BUILD_WORKFLOW.read_text())
        cls.build_jobs = cls.build_workflow["jobs"]

    def active_jobs(self, event, jobs=None, **kwargs):
        return {name for name, job in (jobs or self.jobs).items()
                if enabled(job.get("if", "True"), event, **kwargs)}

    def test_queue_runs_only_required_checks(self):
        # PyYAML's YAML 1.1 parser interprets the unquoted `on` key as True.
        self.assertIn("merge_group", self.workflow[True])
        self.assertEqual(
            {"actionlint", "zizmor", "image-catalog", "skill-catalog",
             "validate", "changed-targets", "pr-builds"},
            self.active_jobs("merge_group"),
        )

    def test_existing_event_job_selection(self):
        base_pr = {"actionlint", "zizmor", "image-catalog", "skill-catalog",
                   "validate-renovate", "validate", "changed-targets", "pr-builds"}
        self.assertEqual(base_pr | {"pr-build-oci", "pr-build-printing"},
                         self.active_jobs("pull_request"))
        self.assertEqual(base_pr,
                         self.active_jobs("pull_request", any_oci=False,
                                          printing=False))
        self.assertEqual(base_pr | {"pr-build-printing"},
                         self.active_jobs("pull_request", any_oci=False,
                                          printing=True))

        # build.yml is publish-only: no pull_request or merge_group triggers.
        self.assertNotIn("pull_request", self.build_workflow[True])
        self.assertNotIn("merge_group", self.build_workflow[True])
        self.assertEqual({"matrix", "oci-images", "release", "summary"},
                         self.active_jobs("push", jobs=self.build_jobs))
        self.assertEqual({"matrix", "release", "summary"},
                         self.active_jobs("push", jobs=self.build_jobs,
                                          matrix_any_oci=False))
        self.assertNotIn("release",
                         self.active_jobs("push", jobs=self.build_jobs,
                                          matrix_any_oci=False,
                                          matrix_result="failure"))
        self.assertEqual({"matrix", "oci-images", "summary"},
                         self.active_jobs("repository_dispatch", jobs=self.build_jobs))
        self.assertEqual({"matrix", "oci-images", "release", "summary"},
                         self.active_jobs("workflow_dispatch", jobs=self.build_jobs))
        self.assertEqual({"release", "summary"},
                         self.active_jobs("workflow_dispatch", jobs=self.build_jobs,
                                          release_only=True, matrix_any_oci=False))
        self.assertEqual({"actionlint", "zizmor", "image-catalog", "skill-catalog"},
                         self.active_jobs("unexpected_event"))
        self.assertEqual({"matrix", "oci-images", "summary"},
                         self.active_jobs("unexpected_event", jobs=self.build_jobs))

    def test_pr_builds_aggregate_dependency_results(self):
        job = self.jobs["pr-builds"]
        step = job["steps"][0]
        expected = {
            "CHANGED_TARGETS": "changed-targets",
            "OCI_BUILD": "pr-build-oci",
            "PRINTING_BUILD": "pr-build-printing",
        }
        self.assertEqual(set(expected.values()), set(job["needs"]))
        for variable, dependency in expected.items():
            self.assertEqual(f"${{{{ needs.{dependency}.result }}}}", step["env"][variable])
        for bad in (None, *expected):
            for result in (["success", "skipped"] if bad is None else ["failure", "cancelled"]):
                with self.subTest(dependency=bad, result=result):
                    values = dict.fromkeys(expected, "success")
                    if bad is None:
                        values["OCI_BUILD"] = result
                    else:
                        values[bad] = result
                    completed = subprocess.run(
                        ["bash", "-c", step["run"]],
                        env={**os.environ, **values}, capture_output=True,
                    )
                    self.assertEqual(completed.returncode == 0, bad is None)

    def test_both_diff_consumers_use_queue_base(self):
        steps = self.jobs["changed-targets"]["steps"]
        consumers = [step for step in steps if "BASE_SHA" in step.get("env", {})]
        self.assertEqual(2, len(consumers))
        for step in consumers:
            self.assertEqual(
                "${{ github.event.pull_request.base.sha || github.event.merge_group.base_sha }}",
                step["env"]["BASE_SHA"],
            )


if __name__ == "__main__":
    unittest.main()
