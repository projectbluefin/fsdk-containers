"""The catalog schema is the contract for an image record."""

from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import catalog  # noqa: E402


def valid_record(**overrides):
    """A minimal record that passes validation.

    Negative tests start from this and change exactly one thing, so a test can
    only pass for the reason it names. An earlier draft used
    description: "x", which independently violated the schema's minLength and
    made three negative tests pass vacuously.
    """
    record = {
        "name": "probe",
        "kind": "distroless",
        "description": "A valid record used as a negative-test baseline",
        "stack": {"depends": []},
        "smoke": "none",
    }
    record.update(overrides)
    return record


class SchemaTests(unittest.TestCase):
    def test_the_baseline_fixture_is_actually_valid(self):
        """Guards every negative test below: if this fails, they prove nothing."""
        self.assertEqual(catalog.validate(valid_record())["name"], "probe")

    def test_base_record_is_valid(self):
        record = catalog.load_record(ROOT / "catalog" / "base.yaml")
        self.assertEqual(record["name"], "base")
        self.assertEqual(record["kind"], "distroless")

    def test_missing_required_field_is_rejected(self):
        record = valid_record()
        del record["kind"]
        with self.assertRaises(catalog.CatalogError) as ctx:
            catalog.validate(record)
        self.assertIn("kind", str(ctx.exception))

    def test_unknown_field_is_rejected(self):
        with self.assertRaises(catalog.CatalogError):
            catalog.validate(valid_record(nonsense=True))

    def test_name_must_match_filename(self):
        with self.assertRaises(catalog.CatalogError) as ctx:
            catalog.load_record(ROOT / "catalog" / "base.yaml", expect_name="python")
        self.assertIn("filename", str(ctx.exception))

    def test_compose_exclude_is_canonical_by_default(self):
        record = catalog.load_record(ROOT / "catalog" / "base.yaml")
        self.assertEqual(catalog.compose_exclude(record), catalog.CANONICAL_EXCLUDE)

    def test_exclude_omit_requires_a_reason(self):
        record = valid_record(compose={"exclude_omit": [{"domain": "devel"}]})
        with self.assertRaises(catalog.CatalogError):
            catalog.validate(record)

    def test_shell_probe_is_rejected_on_a_distroless_record(self):
        record = valid_record(smoke={"args": [], "shell_probe": "true"})
        with self.assertRaises(catalog.CatalogError) as ctx:
            catalog.validate(record)
        self.assertIn("shell-enabled", str(ctx.exception))

    def test_an_empty_shell_probe_is_also_rejected(self):
        """Presence, not truthiness. An empty string is still a shell probe."""
        record = valid_record(smoke={"args": [], "shell_probe": ""})
        with self.assertRaises(catalog.CatalogError):
            catalog.validate(record)

    def test_shell_probe_is_allowed_on_a_shell_enabled_record(self):
        record = valid_record(kind="shell-enabled", smoke={"args": [], "shell_probe": "true"})
        self.assertEqual(catalog.validate(record)["kind"], "shell-enabled")

    def test_a_record_may_omit_entrypoint(self):
        """base and static have none today; the schema must not force one."""
        record = valid_record()
        self.assertNotIn("entrypoint", record)
        catalog.validate(record)

    def test_smoke_no_exec_is_the_explicit_opt_out(self):
        """base and static declare smoke: no-exec rather than omitting smoke."""
        for name in ("base", "static"):
            with self.subTest(image=name):
                record = catalog.load_record(ROOT / "catalog" / f"{name}.yaml")
                self.assertEqual(record["smoke"], "no-exec")

    def test_smoke_cannot_be_omitted(self):
        """Every record must say what its smoke test is, even if that's none.

        Omission used to default silently to the trivial probe, which made a
        forgotten smoke block indistinguishable from a deliberate opt-out.
        """
        record = valid_record()
        del record["smoke"]
        with self.assertRaises(catalog.CatalogError) as ctx:
            catalog.validate(record)
        self.assertIn("smoke", str(ctx.exception))

    def test_slim_includes_accepts_a_valid_fragment(self):
        record = valid_record(slim={"includes": ["slim-python.yml"]})
        catalog.validate(record)

    def test_slim_extra_still_valid(self):
        record = valid_record(slim={"extra": "set -eu\necho hi\n"})
        catalog.validate(record)

    def test_slim_includes_rejects_a_non_slip_fragment_name(self):
        record = valid_record(slim={"includes": ["foo.yml"]})
        with self.assertRaises(catalog.CatalogError) as ctx:
            catalog.validate(record)
        self.assertIn("slim", str(ctx.exception))

    def test_slim_includes_rejects_a_missing_yml_suffix(self):
        record = valid_record(slim={"includes": ["slim-python"]})
        with self.assertRaises(catalog.CatalogError) as ctx:
            catalog.validate(record)
        self.assertIn("slim", str(ctx.exception))

    def test_forbid_paths_rejects_a_non_string_entry(self):
        """forbid_paths entries are rootfs paths; the schema rejects numbers,
        nulls, or objects to keep the gate engine simple (grep -qxF)."""
        record = valid_record(gates={"forbid_paths": [42]})
        with self.assertRaises(catalog.CatalogError):
            catalog.validate(record)

    def test_forbid_binaries_rejects_a_non_string_entry(self):
        record = valid_record(gates={"forbid_binaries": [None]})
        with self.assertRaises(catalog.CatalogError):
            catalog.validate(record)

    def test_forbid_paths_rejects_a_leading_slash(self):
        """The tar listing has no leading slash, so '/usr/bin/dmesg' could
        never match and the gate would silently pass; reject it up front."""
        record = valid_record(gates={"forbid_paths": ["/usr/bin/dmesg"]})
        with self.assertRaises(catalog.CatalogError):
            catalog.validate(record)

    def test_forbid_paths_rejects_an_empty_entry(self):
        record = valid_record(gates={"forbid_paths": [""]})
        with self.assertRaises(catalog.CatalogError):
            catalog.validate(record)

    def test_forbid_binaries_rejects_a_path(self):
        """forbid_binaries matches basenames, which never contain '/', so a
        path entry like 'usr/bin/dmesg' would fail open; reject it."""
        for entry in ("usr/bin/dmesg", "/dmesg", "dmesg/", ""):
            with self.subTest(entry=entry):
                record = valid_record(gates={"forbid_binaries": [entry]})
                with self.assertRaises(catalog.CatalogError):
                    catalog.validate(record)

    def test_user_override_accepts_numeric_uid_gid_with_reason(self):
        record = valid_record(
            user={"value": "0:0", "reason": "Requires root for kernel namespace setup."}
        )
        catalog.validate(record)

    def test_user_override_rejects_named_user_or_missing_reason(self):
        for bad in (
            {"value": "nonroot", "reason": "Named users fail kubelet runAsNonRoot."},
            {"value": "0:0"},
        ):
            with self.subTest(bad=bad):
                record = valid_record(user=bad)
                with self.assertRaises(catalog.CatalogError):
                    catalog.validate(record)

    def test_entrypoint_accepts_absolute_binary_with_default_flags(self):
        for ep in (
            ["/usr/bin/ganesha.nfsd"],
            ["/usr/bin/ganesha.nfsd", "-F", "-L", "STDERR"],
        ):
            with self.subTest(entrypoint=ep):
                catalog.validate(valid_record(entrypoint=ep))

    def test_entrypoint_rejects_relative_binary_or_empty_flag(self):
        for bad in (
            [],
            ["ganesha.nfsd"],
            ["ganesha.nfsd", "-F"],
            ["/usr/bin/ganesha.nfsd", ""],
        ):
            with self.subTest(entrypoint=bad):
                with self.assertRaises(catalog.CatalogError):
                    catalog.validate(valid_record(entrypoint=bad))

    def test_smoke_daemon_accepts_valid_block(self):
        for daemon in (
            {"tcp_port": 2049},
            {"tcp_port": 2049, "timeout_seconds": 15},
            {"args": [], "tcp_port": 2049},
            {
                "args": ["-F", "-L", "STDERR", "-f", "/etc/ganesha/ganesha.conf"],
                "tcp_port": 2049,
                "timeout_seconds": 15,
            },
        ):
            with self.subTest(daemon=daemon):
                record = valid_record(smoke={"args": ["-v"], "daemon": daemon})
                catalog.validate(record)

    def test_smoke_daemon_rejects_missing_fields_or_invalid_port(self):
        for bad in (
            {"args": ["-F"]},
            {"tcp_port": 0},
            {"tcp_port": 70000},
            {"tcp_port": 2049, "timeout_seconds": 0},
            {"tcp_port": 2049, "extra": True},
        ):
            with self.subTest(bad=bad):
                record = valid_record(smoke={"args": ["-v"], "daemon": bad})
                with self.assertRaises(catalog.CatalogError):
                    catalog.validate(record)


if __name__ == "__main__":
    unittest.main()
