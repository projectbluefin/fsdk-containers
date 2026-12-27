"""Every published image has a record, and every record has an image."""

import json
from pathlib import Path
import sys
import unittest

import yaml

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import catalog  # noqa: E402

TARGETS = json.loads((ROOT / "elements" / "targets.json").read_text())


class CatalogCoverageTests(unittest.TestCase):
    def test_every_published_image_has_a_record(self):
        recorded = {r["name"] for r in catalog.load_all()}
        published = set(TARGETS["oci_images"])
        self.assertEqual(
            published - recorded,
            set(),
            "published images with no catalog record",
        )

    def test_every_record_is_a_published_image(self):
        recorded = {r["name"] for r in catalog.load_all()}
        published = set(TARGETS["oci_images"])
        self.assertEqual(
            recorded - published,
            set(),
            "catalog records for images not in targets.json oci_images",
        )

    def test_exactly_one_shell_enabled_image(self):
        shell_enabled = [
            r["name"] for r in catalog.load_all() if r["kind"] == "shell-enabled"
        ]
        self.assertEqual(
            shell_enabled,
            ["lab-runner"],
            "lab-runner is the only documented shell-enabled OCI exception",
        )


class AddingAnImageCostsOneFileTests(unittest.TestCase):
    """The headline success criterion: a new image is one record and nothing
    else. If this test needs editing to add an image, the plan failed."""

    def test_a_new_record_generates_all_three_elements(self):
        import generate_image_elements as gen

        record = {
            "name": "acceptance-probe",
            "kind": "distroless",
            "description": "Throwaway record proving generation needs no code",
            "entrypoint": ["/usr/bin/true"],
            "smoke": {"args": []},
            "keywords": "probe,acceptance",
            "stack": {
                "depends": [
                    "base/base-stack.bst",
                    "freedesktop-sdk.bst:components/coreutils.bst",
                ],
            },
        }
        catalog.validate(record)

        for renderer in (gen.render_stack, gen.render_compose, gen.render_oci):
            text = renderer(record)
            self.assertIn("DO NOT EDIT", text)
            rendered = yaml.safe_load(text)
            self.assertIsInstance(rendered, dict)

        stack = yaml.safe_load(gen.render_stack(record))
        self.assertEqual(stack["kind"], "stack")
        self.assertEqual(stack["depends"], record["stack"]["depends"])

        compose = yaml.safe_load(gen.render_compose(record))
        self.assertEqual(compose["kind"], "compose")
        self.assertEqual(
            compose["build-depends"],
            ["acceptance-probe/acceptance-probe-stack.bst"],
        )
        self.assertEqual(
            compose["config"]["exclude"],
            catalog.compose_exclude(record),
        )

        oci_text = gen.render_oci(record)
        oci = yaml.safe_load(oci_text)
        self.assertEqual(oci["kind"], "script")
        self.assertEqual(oci["config"]["commands"][0], "%{slim-distroless-commands}")
        self.assertIn("build-oci", oci["config"]["commands"][-1])
        self.assertIn("'io.artifacthub.package.keywords': 'probe,acceptance'", oci_text)
        self.assertIn("'org.opencontainers.image.title': 'acceptance-probe'", oci_text)
        self.assertIn(
            "'org.opencontainers.image.description': "
            "'Throwaway record proving generation needs no code'",
            oci_text,
        )

    def test_generation_depends_only_on_record_not_name(self):
        """Names must not grow per-image branches in the generator."""
        import generate_image_elements as gen

        base = {
            "name": "probe-alpha",
            "kind": "distroless",
            "description": "Throwaway record proving generation needs no code",
            "entrypoint": ["/usr/bin/true"],
            "smoke": {"args": []},
            "keywords": "probe,acceptance",
            "stack": {
                "depends": [
                    "base/base-stack.bst",
                    "freedesktop-sdk.bst:components/coreutils.bst",
                ],
            },
        }
        a = dict(base, name="python")
        b = dict(base, name="probe-beta")
        for renderer in (gen.render_stack, gen.render_compose, gen.render_oci):
            text_a = renderer(a).replace("python", "NAME")
            text_b = renderer(b).replace("probe-beta", "NAME")
            self.assertEqual(text_a, text_b)


def _element(*parts):
    return yaml.safe_load((ROOT / "elements" / Path(*parts)).read_text())


class RecordsDescribeRealityTests(unittest.TestCase):
    """A record that lies about its elements would silently change an image
    the moment the generator takes ownership. Assert agreement first."""

    def test_stack_depends_match_the_record(self):
        for record in catalog.load_all():
            with self.subTest(image=record["name"]):
                name = record["name"]
                committed = _element(name, f"{name}-stack.bst")
                self.assertEqual(
                    committed["depends"],
                    record["stack"]["depends"],
                    f"{name}-stack.bst depends do not match catalog/{name}.yaml",
                )

    def test_compose_exclude_matches_the_record(self):
        for record in catalog.load_all():
            with self.subTest(image=record["name"]):
                name = record["name"]
                committed = _element(name, f"{name}-runtime.bst")
                self.assertEqual(
                    sorted(committed["config"]["exclude"]),
                    sorted(catalog.compose_exclude(record)),
                    f"{name}-runtime.bst exclude set does not match "
                    f"catalog/{name}.yaml; declare the difference in "
                    f"compose.exclude_omit with a reason",
                )

    def test_slim_commands_match_the_committed_oci_element(self):
        """Family includes + inline extra are identified STRUCTURALLY, by
        position, not by substring.

        An earlier draft filtered commands with `"build-oci" not in c`, which a
        slim command merely mentioning that string would satisfy -- letting an
        undeclared extra vanish and the assertion pass vacuously. It also
        compared with .strip() on both sides while claiming byte-equality.

        Every oci element has the same shape, verified across all images:
            commands[0]   the shared slim macro
            commands[1:-2] family-recipe vars (slim.includes) + slim.extra
            commands[-2]  the /initial_scripts boilerplate
            commands[-1]  the build-oci heredoc
        """
        for record in catalog.load_all():
            with self.subTest(image=record["name"]):
                name = record["name"]
                committed = _element("oci", f"{name}.bst")
                commands = committed["config"]["commands"]

                # Assert the shape before trusting the slice, so a future
                # element that breaks this layout fails loudly here rather
                # than silently comparing the wrong commands.
                self.assertTrue(
                    commands[0].startswith("%{slim-"),
                    f"oci/{name}.bst: first command is not the slim macro",
                )
                self.assertIn(
                    "initial_scripts", commands[-2],
                    f"oci/{name}.bst: second-to-last command is not the "
                    f"initial_scripts boilerplate",
                )
                self.assertIn(
                    "build-oci", commands[-1],
                    f"oci/{name}.bst: last command is not the build-oci heredoc",
                )

                # The middle commands are the family recipes (each slim-*.yml
                # fragment contributes %{<stem>-commands}), then any inline
                # slim.extra. Order follows the generator: includes first.
                middle = commands[1:-2]
                expected = [
                    f"%{{{stem}-commands}}"
                    for stem in (
                        frag[:-len(".yml")]
                        for frag in record.get("slim", {}).get("includes", [])
                    )
                ]
                extra = record.get("slim", {}).get("extra")
                if extra is not None:
                    expected.append(extra)
                self.assertEqual(
                    middle, expected,
                    f"catalog/{name}.yaml slim includes/extra do not match the "
                    f"family + extra commands in oci/{name}.bst",
                )


class PathOwnershipTests(unittest.TestCase):
    """`image_paths` is the pull-request build gate's half of the manifest.

    `oci_images` and `image_paths` are two independent structures in
    elements/targets.json that must describe the same set of images. Only
    `oci_images` was cross-checked (against catalog/), so an image could be
    published with no path ownership at all: `just changed-targets` matches a
    changed file against `image_paths` only, and an image absent from it can
    never be selected. That fails open — the image's pull-request build gate
    is silently disabled rather than erroring.

    These tests close the loop: every published image owns paths, every owned
    path set belongs to a published image, and the paths an image owns
    actually cover the four files that define it — its catalog record and the
    three elements scripts/generate_image_elements.py generates from it.
    """

    def _owns(self, image, path):
        """Mirror the prefix/exact matching in the `changed-targets` recipe."""
        for prefix in TARGETS["image_paths"][image]:
            if prefix.endswith("/"):
                if path.startswith(prefix):
                    return True
            elif path == prefix:
                return True
        return False

    def test_every_published_image_owns_paths(self):
        published = set(TARGETS["oci_images"])
        owning = set(TARGETS["image_paths"])
        self.assertEqual(
            published - owning,
            set(),
            "images in oci_images with no image_paths entry: their "
            "pull-request build gate can never select them",
        )

    def test_every_path_owner_is_a_published_image(self):
        published = set(TARGETS["oci_images"])
        owning = set(TARGETS["image_paths"])
        self.assertEqual(
            owning - published,
            set(),
            "image_paths entries for images not in oci_images",
        )

    def test_image_paths_cover_the_files_that_define_the_image(self):
        for name in TARGETS["oci_images"]:
            with self.subTest(image=name):
                for path in (
                    f"catalog/{name}.yaml",
                    f"elements/oci/{name}.bst",
                    f"elements/{name}/{name}-runtime.bst",
                    f"elements/{name}/{name}-stack.bst",
                ):
                    self.assertTrue(
                        self._owns(name, path),
                        f"{name} does not own {path}: a change to it would "
                        f"select no build target",
                    )

    def test_image_paths_cover_every_reachable_local_element(self):
        """docs/skills/add-new-image.md: image_paths must cover every local
        element the image reaches, transitively, so a change to one selects
        the image. elements/base/ is the documented exemption (it selects the
        base canary), and shared_paths are covered by the canary too."""
        sys.path.insert(0, str(ROOT / "tests"))
        from test_catalog_element_reachability import dependency_closure

        exempt = ["elements/base/", *TARGETS["shared_paths"]]
        for name in TARGETS["oci_images"]:
            reachable = {
                f"elements/{rel}"
                for rel in dependency_closure({f"oci/{name}.bst"})
            }
            unowned = sorted(
                path
                for path in reachable
                if not self._owns(name, path)
                and not any(
                    path.startswith(p) if p.endswith("/") else path == p
                    for p in exempt
                )
            )
            with self.subTest(image=name):
                self.assertEqual(
                    unowned,
                    [],
                    f"{name} reaches these elements but image_paths does not "
                    f"own them, so a change to one never builds {name}",
                )

    def test_cross_image_ownership_matches_the_layering_rule(self):
        """Only images layered on base may own another image's files, and
        exactly base's OCI element and record (they change the generated
        parent dependency). Derived from the generator so a record that gains
        or loses base-stack cannot leave image_paths stale."""
        import generate_image_elements as gen

        for record in catalog.load_all():
            name = record["name"]
            expected = (
                {"elements/oci/base.bst", "catalog/base.yaml"}
                if gen.is_layered(record)
                else set()
            )
            owned = set()
            for other in TARGETS["oci_images"]:
                if other == name:
                    continue
                for path in (f"catalog/{other}.yaml", f"elements/oci/{other}.bst"):
                    if self._owns(name, path):
                        owned.add(path)
            with self.subTest(image=name):
                self.assertEqual(
                    owned,
                    expected,
                    f"{name} cross-image ownership does not match its "
                    f"generated OCI parent (layered={gen.is_layered(record)})",
                )
                self.assertEqual(
                    "filename: oci/base.bst" in gen.render_oci(record),
                    gen.is_layered(record),
                    f"{name}: render_oci disagrees with is_layered",
                )

    def test_shared_paths_cover_the_manifest_and_its_consumers(self):
        """A change to the gate's own inputs must still select the canary."""
        shared = set(TARGETS["shared_paths"])
        for path in (
            "elements/targets.json",
            "Justfile",
            "just/bst.just",
            "scripts/catalog.py",
            "scripts/generate_image_elements.py",
            "catalog/schema.json",
        ):
            self.assertIn(
                path,
                shared,
                f"{path} defines the build gate but is not a shared path",
            )

    def test_canary_image_is_published(self):
        self.assertIn(
            TARGETS["canary_image"],
            TARGETS["oci_images"],
            "canary_image is not a published image, so a shared-path change "
            "would select a target that cannot be built",
        )

    def test_printing_paths_cover_the_shared_builder(self):
        """A change to the builder pin or wrapper must test-build printing."""
        self.assertIn("just/bst.just", TARGETS["printing_paths"])

    def test_brew_workflow_paths_cover_the_shared_builder(self):
        """A change to the builder pin or wrapper must test-build Homebrew."""
        workflow = yaml.safe_load(
            (ROOT / ".github/workflows/brew-nspawn.yml").read_text()
        )
        for event in ("push", "pull_request"):
            with self.subTest(event=event):
                # PyYAML reads the `on:` key as boolean True.
                self.assertIn("just/bst.just", workflow[True][event]["paths"])

    def test_printing_paths_cover_every_reachable_printing_element_and_asset(self):
        """Every element, local file, include, and patch reachable from the
        printing targets must match `printing_paths` so `just changed-targets`
        selects `printing: true` and `PR builds` gates the change (#656)."""
        sys.path.insert(0, str(ROOT / "tests"))
        from test_catalog_element_reachability import dependency_closure

        prefixes = TARGETS["printing_paths"]

        def matches(path: str) -> bool:
            return any(
                path.startswith(p) if p.endswith("/") else path == p
                for p in prefixes
            )

        printing_roots = {
            "oci/printing-runtime-layer.bst",
            "printing/base.bst",
            "printing/foomatic-db.bst",
            "printing/mutool.bst",
        }
        required = {
            *(f"elements/{rel}" for rel in dependency_closure(printing_roots)),
            *(
                str(p.relative_to(ROOT))
                for p in (ROOT / "elements" / "printing").rglob("*")
                if p.is_file()
            ),
            *(
                str(p.relative_to(ROOT))
                for p in (ROOT / "patches" / "printing").rglob("*")
                if p.is_file()
            ),
            "include/slim-printing.yml",
        }
        unowned = sorted(path for path in required if not matches(path))
        self.assertEqual(
            unowned,
            [],
            "printing elements or assets not matched by `printing_paths` in "
            f"elements/targets.json: {unowned}",
        )

    def test_printing_paths_keep_the_paths_the_old_pr_trigger_watched(self):
        """The old `pull_request` trigger watched the runtime-layer workflow
        and the apt-update action; a change to either must still select the
        printing PR build (#669)."""
        prefixes = TARGETS["printing_paths"]

        def matches(path: str) -> bool:
            return any(
                path.startswith(p) if p.endswith("/") else path == p
                for p in prefixes
            )

        for path in (
            ".github/workflows/printing-runtime-layer.yml",
            ".github/actions/apt-update/action.yml",
        ):
            self.assertTrue(
                matches(path),
                f"{path} does not trigger the printing PR build",
            )


if __name__ == "__main__":
    unittest.main()
