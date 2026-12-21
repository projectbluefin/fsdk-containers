#!/usr/bin/env python3
"""Generate multi-lane release notes and release-manifest.json for fsdk-containers.

Covers every artifact lane published by this repository:
  1. Upstream Freedesktop-SDK provenance (version, ref, GitLab release link)
  2. Component & runtime version diffs (parsed from `# renovate:` pins in elements/)
  3. Published OCI containers (elements/targets.json + catalog/*.yaml + digests)
  4. Shared runtime layers & build bundles (printing-runtime-layer, printing-base-devel)
  5. Machine images & sysexts (brew + any future sysexts/machine_images in targets.json)
  6. Grouped changelog from git-cliff (if provided)
  7. Signature, SLSA provenance, and SBOM verification commands
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent

FSDK_REF_RE = re.compile(r"^\s*(?:-\s+)?ref:\s*(\S+)\s*$", re.MULTILINE)
FSDK_VERSION_SUFFIX_RE = re.compile(r"-[0-9]+-g[0-9a-f]+$")
MINOR_LINE_RE = re.compile(r"^([0-9]+\.[0-9]+)")
RENOVATE_RE = re.compile(
    r"#\s*renovate:\s*datasource=(?P<datasource>\S+)\s+depName=(?P<dep>\S+)"
    r"(?:[^\n]*)\n[^\S\n]*(?!kind:)[\w-]+[:=]\s*\"?(?P<version>[\w][\w.+-]*)\"?",
    re.MULTILINE,
)
TRACK_RE = re.compile(r"^\s*track:\s*\"?([^\s\"#]+)\"?", re.MULTILINE)

DEFAULT_LAYERS = [
    {
        "name": "printing-runtime-layer",
        "kind": "oci-layer",
        "description": "Shared slimmed printing runtime base (CUPS, cups-filters, ghostscript, PAPPL, python3, bash)",
    },
    {
        "name": "printing-base-devel",
        "kind": "cas-bundle",
        "description": "Build-time BuildStream CAS artifact bundle for printing/base.bst",
    },
]


def parse_fsdk_pin(text: str) -> tuple[str, str]:
    """Parse (fsdk_version, fsdk_ref) from elements/freedesktop-sdk.bst text."""
    match = FSDK_REF_RE.search(text)
    if not match:
        raise ValueError("elements/freedesktop-sdk.bst is missing a `ref:` line")
    fsdk_ref = match.group(1)
    version = fsdk_ref
    if "freedesktop-sdk-" in version:
        version = version.split("freedesktop-sdk-", 1)[1]
    version = FSDK_VERSION_SUFFIX_RE.sub("", version)
    return version, fsdk_ref


def is_prerelease(version: str) -> bool:
    """Return True for beta/rc pre-release FSDK versions."""
    lower = version.lower()
    return "beta" in lower or "rc" in lower


def minor_line(version: str) -> str:
    """Extract YY.MM minor line from an FSDK version string."""
    match = MINOR_LINE_RE.match(version)
    return match.group(1) if match else version


def extract_renovate_pins(tree_files: dict[str, str]) -> dict[str, tuple[str, set[str]]]:
    """Extract `# renovate:` component pins from elements/**/*.bst content.

    Returns a mapping of depName -> (version, set_of_element_subdirs).
    """
    pins: dict[str, tuple[str, set[str]]] = {}
    for rel_path, content in sorted(tree_files.items()):
        parts = Path(rel_path).parts
        target = parts[1] if len(parts) >= 3 and parts[0] == "elements" else parts[0]
        for match in RENOVATE_RE.finditer(content):
            dep = match.group("dep")
            ver = match.group("version")
            if dep in pins:
                existing_ver, existing_targets = pins[dep]
                existing_targets.add(target)
                pins[dep] = (existing_ver, existing_targets)
            else:
                pins[dep] = (ver, {target})
    return pins


def diff_component_pins(
    prev_pins: dict[str, tuple[str, set[str]]],
    curr_pins: dict[str, tuple[str, set[str]]],
) -> list[dict[str, Any]]:
    """Compute sorted component version changes between two pin maps."""
    updates: list[dict[str, Any]] = []
    all_deps = sorted(set(prev_pins) | set(curr_pins))
    for dep in all_deps:
        prev_entry = prev_pins.get(dep)
        curr_entry = curr_pins.get(dep)
        prev_ver = prev_entry[0] if prev_entry else "—"
        curr_ver = curr_entry[0] if curr_entry else "removed"
        if prev_ver == curr_ver:
            continue
        targets = sorted(
            (prev_entry[1] if prev_entry else set())
            | (curr_entry[1] if curr_entry else set())
        )
        updates.append(
            {
                "component": dep,
                "previous": prev_ver,
                "current": curr_ver,
                "targets": targets,
            }
        )
    return updates


def load_brew_version(text: str) -> str | None:
    """Read the pinned Homebrew release version from brew-prefix.bst."""
    match = TRACK_RE.search(text)
    if not match:
        return None
    return match.group(1)


def _git(repo_root: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=check,
    )


def _detect_prev_tag(repo_root: Path, exclude_tag: str) -> str | None:
    # Without versionsort.suffix, git's version sort ranks prerelease tags such
    # as v26.08rc.1 above the final v26.08.6, so the "previous release" would
    # be an old test build. Keep in step with the same query in release.yml.
    proc = _git(
        repo_root,
        "-c", "versionsort.suffix=alpha",
        "-c", "versionsort.suffix=beta",
        "-c", "versionsort.suffix=rc",
        "tag", "--merged", "HEAD", "--sort=-v:refname", "--list", "v[0-9]*",
        check=False,
    )
    if proc.returncode != 0:
        return None
    for line in proc.stdout.splitlines():
        tag = line.strip()
        if tag and tag != exclude_tag:
            return tag
    return None


def _read_bst_tree_at_ref(repo_root: Path, ref: str) -> dict[str, str]:
    ls = _git(repo_root, "ls-tree", "-r", "--name-only", ref, "--", "elements/", check=False)
    if ls.returncode != 0:
        return {}
    files: dict[str, str] = {}
    for rel in ls.stdout.splitlines():
        if not rel.endswith(".bst"):
            continue
        show = _git(repo_root, "show", f"{ref}:{rel}", check=False)
        if show.returncode == 0:
            files[rel] = show.stdout
    return files


def _read_file_at_ref(repo_root: Path, ref: str, rel_path: str) -> str | None:
    show = _git(repo_root, "show", f"{ref}:{rel_path}", check=False)
    if show.returncode != 0:
        return None
    return show.stdout


def build_manifest(
    *,
    fsdk_version: str,
    fsdk_ref: str,
    git_sha: str,
    prev_tag: str | None,
    targets: dict[str, Any],
    catalog_records: dict[str, dict[str, Any]],
    component_updates: list[dict[str, Any]],
    brew_version: str | None = None,
    digests: dict[str, Any] | None = None,
    repo: str = "projectbluefin/fsdk-containers",
    registry: str = "ghcr.io/projectbluefin",
) -> dict[str, Any]:
    """Assemble the structured release-manifest.json dictionary."""
    digests = digests or {}
    image_digests = digests.get("oci_images", {})
    layer_digests = digests.get("layers", {})
    minor = minor_line(fsdk_version)
    tags = [minor] if fsdk_version == minor else [minor, fsdk_version]

    oci_images: list[dict[str, Any]] = []
    for name in targets.get("oci_images", []):
        rec = catalog_records.get(name, {})
        meta = image_digests.get(name, {})
        description = rec.get("export_description") or rec.get("description") or ""
        oci_images.append(
            {
                "name": name,
                "kind": rec.get("kind", "distroless"),
                "description": description,
                "tags": tags,
                "reference": f"{registry}/{name}:{fsdk_version}",
                "digest": meta.get("digest"),
                "sbom_digest": meta.get("sbom_digest"),
                "architectures": ["amd64", "arm64"],
            }
        )

    layers: list[dict[str, Any]] = []
    for layer in DEFAULT_LAYERS:
        name = layer["name"]
        meta = layer_digests.get(name, {})
        layers.append(
            {
                "name": name,
                "kind": layer["kind"],
                "description": layer["description"],
                "reference": f"{registry}/{name}",
                "digest": meta.get("digest"),
                "tags": meta.get("tags", []),
                "architectures": ["amd64", "arm64"],
            }
        )

    machine_and_sysexts: list[dict[str, Any]] = []
    if brew_version is not None:
        machine_and_sysexts.append(
            {
                "name": "brew",
                "type": "machine-image",
                "version": brew_version,
                "format": "tar.zst, erofs raw",
                "architectures": ["x86_64", "aarch64"],
                "reference": f"{registry}/brew",
            }
        )
    for key, item_type in (("machine_images", "machine-image"), ("sysexts", "sysext")):
        for entry in targets.get(key, []):
            if isinstance(entry, str):
                machine_and_sysexts.append(
                    {
                        "name": entry,
                        "type": item_type,
                        "version": fsdk_version,
                        "format": "erofs raw" if item_type == "sysext" else "tar.zst",
                        "architectures": ["x86_64", "aarch64"],
                        "reference": f"{registry}/{entry}",
                    }
                )
            elif isinstance(entry, dict):
                machine_and_sysexts.append(
                    {
                        "name": entry["name"],
                        "type": entry.get("type", item_type),
                        "version": entry.get("version", fsdk_version),
                        "format": entry.get("format", "erofs raw" if item_type == "sysext" else "tar.zst"),
                        "architectures": entry.get("architectures", ["x86_64", "aarch64"]),
                        "reference": entry.get("reference", f"{registry}/{entry['name']}"),
                    }
                )

    return {
        "schema_version": 1,
        "repository": repo,
        "registry": registry,
        "tag": f"v{fsdk_version}",
        "prerelease": is_prerelease(fsdk_version),
        "fsdk_version": fsdk_version,
        "fsdk_ref": fsdk_ref,
        "minor_tag": minor,
        "git_sha": git_sha,
        "prev_tag": prev_tag,
        "component_updates": component_updates,
        "oci_images": oci_images,
        "layers": layers,
        "machine_images_and_sysexts": machine_and_sysexts,
    }


def _short_digest(digest: str | None) -> str:
    if not digest:
        return "—"
    if digest.startswith("sha256:") and len(digest) > 19:
        return f"`{digest[:19]}…`"
    return f"`{digest}`"


def render_markdown(manifest: dict[str, Any], changelog: str = "") -> str:
    """Render structured release notes Markdown from a manifest dict."""
    ver = manifest["fsdk_version"]
    ref = manifest["fsdk_ref"]
    minor = manifest["minor_tag"]
    repo = manifest["repository"]
    registry = manifest["registry"]
    prev_tag = manifest.get("prev_tag")

    lines: list[str] = [
        f"## Freedesktop-SDK `{ver}`",
        "",
        f"- **FSDK release:** [`freedesktop-sdk-{ver}`](https://gitlab.com/freedesktop-sdk/freedesktop-sdk/-/releases/freedesktop-sdk-{ver})",
        f"- **Junction ref:** `{ref}`",
        f"- **Published tags:** `:{minor}` (rolling minor line), `:{ver}` (immutable point release)",
        "",
        "> All base OS CVE fixes and library updates are inherited from upstream Freedesktop-SDK — see the upstream release notes linked above for component-level CVE details.",
        "",
    ]

    updates = manifest.get("component_updates", [])
    if updates:
        header = (
            f"## Component & Runtime Updates (since `{prev_tag}`)"
            if prev_tag
            else "## Component & Runtime Updates"
        )
        lines.extend(
            [
                header,
                "",
                "| Component | Previous | New | Affected Targets |",
                "| --- | --- | --- | --- |",
            ]
        )
        for upd in updates:
            targets_str = ", ".join(f"`{t}`" for t in upd.get("targets", [])) or "—"
            lines.append(
                f"| `{upd['component']}` | `{upd['previous']}` | `{upd['current']}` | {targets_str} |"
            )
        lines.append("")

    oci_images = manifest.get("oci_images", [])
    if oci_images:
        lines.extend(
            [
                "## Published OCI Containers",
                "",
                "| Image | Reference | Digest | Kind | Description |",
                "| --- | --- | --- | --- | --- |",
            ]
        )
        for img in oci_images:
            lines.append(
                f"| `{img['name']}` | `{img['reference']}` | {_short_digest(img.get('digest'))} | `{img['kind']}` | {img['description']} |"
            )
        lines.append("")

    layers = manifest.get("layers", [])
    if layers:
        lines.extend(
            [
                "## Shared Runtime Layers & Build Bundles",
                "",
                "| Artifact | Reference | Digest / Tags | Type | Description |",
                "| --- | --- | --- | --- | --- |",
            ]
        )
        for layer in layers:
            digest = layer.get("digest")
            tags = layer.get("tags", [])
            ref_info = _short_digest(digest) if digest else (
                ", ".join(f"`{t}`" for t in tags) if tags else "—"
            )
            lines.append(
                f"| `{layer['name']}` | `{layer['reference']}` | {ref_info} | `{layer['kind']}` | {layer['description']} |"
            )
        lines.append("")

    ext_items = manifest.get("machine_images_and_sysexts", [])
    if ext_items:
        lines.extend(
            [
                "## Machine Images & Sysexts",
                "",
                "| Artifact | Type | Version | Format | Architectures |",
                "| --- | --- | --- | --- | --- |",
            ]
        )
        for item in ext_items:
            arches = ", ".join(f"`{a}`" for a in item.get("architectures", []))
            lines.append(
                f"| `{item['name']}` | `{item['type']}` | `{item['version']}` | {item['format']} | {arches} |"
            )
        lines.append("")

    changelog_clean = changelog.strip()
    if changelog_clean:
        heading = f"## What's Changed Since `{prev_tag}`" if prev_tag else "## What's Changed"
        lines.extend([heading, "", changelog_clean, ""])

    lines.extend(
        [
            "<details>",
            "<summary>Verify Signatures, SLSA Provenance & SBOMs</summary>",
            "",
            "```bash",
            "# Keyless Sigstore signature (Cosign v3 / OCI 1.1 bundle)",
            f"cosign verify {registry}/base:{ver} \\",
            f"  --certificate-identity-regexp='^https://github\\.com/{repo}/\\.github/workflows/oci-images\\.yml@' \\",
            "  --certificate-oidc-issuer='https://token.actions.githubusercontent.com'",
            "",
            "# SLSA build provenance attestation",
            f"gh attestation verify oci://{registry}/base:{ver} -R {repo} --signer-repo {repo}",
            "",
            "# Discover attached SPDX 2.3 SBOM referrer",
            f"oras discover {registry}/base:{ver}",
            "```",
            "</details>",
            "",
        ]
    )

    return "\n".join(lines)


def _load_repo_state(
    repo_root: Path,
    head: str,
    prev_tag: str | None,
) -> dict[str, Any]:
    fsdk_text = _read_file_at_ref(repo_root, head, "elements/freedesktop-sdk.bst")
    if fsdk_text is None:
        fsdk_text = (repo_root / "elements/freedesktop-sdk.bst").read_text(encoding="utf-8")
    fsdk_version, fsdk_ref = parse_fsdk_pin(fsdk_text)

    sha_proc = _git(repo_root, "rev-parse", head, check=False)
    git_sha = sha_proc.stdout.strip() if sha_proc.returncode == 0 else "unknown"

    if prev_tag is None:
        prev_tag = _detect_prev_tag(repo_root, f"v{fsdk_version}")

    targets_text = (repo_root / "elements/targets.json").read_text(encoding="utf-8")
    targets = json.loads(targets_text)

    catalog_records: dict[str, dict[str, Any]] = {}
    catalog_dir = repo_root / "catalog"
    for name in targets.get("oci_images", []):
        path = catalog_dir / f"{name}.yaml"
        if path.exists():
            catalog_records[name] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}

    curr_pins = extract_renovate_pins(_read_bst_tree_at_ref(repo_root, head))
    prev_pins = extract_renovate_pins(_read_bst_tree_at_ref(repo_root, prev_tag)) if prev_tag else {}
    component_updates = diff_component_pins(prev_pins, curr_pins)

    brew_text = _read_file_at_ref(repo_root, head, "elements/brew/brew-prefix.bst")
    brew_version = load_brew_version(brew_text) if brew_text else None

    return {
        "fsdk_version": fsdk_version,
        "fsdk_ref": fsdk_ref,
        "git_sha": git_sha,
        "prev_tag": prev_tag,
        "targets": targets,
        "catalog_records": catalog_records,
        "component_updates": component_updates,
        "brew_version": brew_version,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prev-tag", default=None, help="Previous release tag for diffs")
    parser.add_argument("--head", default="HEAD", help="Git ref representing this release")
    parser.add_argument("--digests-json", type=Path, default=None, help="Optional JSON file with registry digests")
    parser.add_argument("--changelog", type=Path, default=None, help="Optional git-cliff changelog markdown")
    parser.add_argument("--output-md", type=Path, default=None, help="Write Markdown release notes here (default: stdout)")
    parser.add_argument("--output-json", type=Path, default=None, help="Write release-manifest.json here")
    parser.add_argument("--repo", default="projectbluefin/fsdk-containers")
    parser.add_argument("--registry", default="ghcr.io/projectbluefin")
    args = parser.parse_args(argv)

    state = _load_repo_state(REPO_ROOT, args.head, args.prev_tag)
    digests = json.loads(args.digests_json.read_text(encoding="utf-8")) if args.digests_json else {}
    changelog = args.changelog.read_text(encoding="utf-8") if args.changelog else ""

    manifest = build_manifest(
        fsdk_version=state["fsdk_version"],
        fsdk_ref=state["fsdk_ref"],
        git_sha=state["git_sha"],
        prev_tag=state["prev_tag"],
        targets=state["targets"],
        catalog_records=state["catalog_records"],
        component_updates=state["component_updates"],
        brew_version=state["brew_version"],
        digests=digests,
        repo=args.repo,
        registry=args.registry,
    )
    markdown = render_markdown(manifest, changelog=changelog)

    if args.output_json:
        args.output_json.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    if args.output_md:
        args.output_md.write_text(markdown, encoding="utf-8")
    else:
        sys.stdout.write(markdown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
