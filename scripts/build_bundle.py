#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Assemble the hub's distribution zip — the payload of the one-line installer.

The one manifest of what travels to a resident's computer. The release workflow and
the tests call this; nothing else lists these files (see docs/client-runtime-contract.md §5).

    python3 scripts/build_bundle.py --flavor macos --tag hub-v1.3.0 --out tools/hub/dist
    python3 scripts/build_bundle.py --flavor windows --tag hub-v1.3.0 --portable tools/hub/dist --out tools/hub/dist

Layout: the only top-level item is citygml-hub/program/; the installer unpacks it into
citygml-tools/citygml-hub/<tag>/ and starts program/hub.py. program/ carries the hub and
its screens, the editors, the language and theme packs, the shared modules, the per-user
launchers, the licences and — in the Windows flavor — PortableGit/ (MinGit) and
PythonPortable/ (the python.org embeddable package), fetched and verified by the workflow
before this script runs. Cities distribute no code: nothing here comes from a city clone.

Python's zipfile is used so that non-ASCII names always get the UTF-8 flag and the
launcher keeps its execute bit. Standard library only.
"""
from __future__ import annotations

import argparse
import os
import sys
import zipfile
from pathlib import Path

try:
    from scripts import release_tags
except ImportError:   # run from scripts/ (the workflow, verify_bundle under the bundled Python)
    import release_tags

ROOT = "citygml-hub"
LIB = f"{ROOT}/program"
FLAVORS = {"macos": "macos", "windows": "windows-full"}
BUNDLE_DIRS = ("PortableGit", "PythonPortable")        # Windows flavor only
PACK_SUFFIXES = {".py", ".html", ".json", ".js", ".css"}
# What scripts/judge_change.py runs and imports (its rows, standard library only), beside the
# shared modules below; tests/test_bundle.py judges a proposal from the bundle's layout alone.
JUDGE_SCRIPTS = ("judge_change.py", "gate_result.py", "commit_building_scope.py", "repo_scope.py", "repo_git.py",
                 "md_report.py", "texture_check.py", "validate_citygml.py", "extract_municipality.py",
                 "reconstruct_minimal.py", "suggest_commit.py", "extract_building_preview.py", "reviewability_lint.py",
                 "citygml_lint.py", "plausibility_lint.py", "diff_citygml.py", "citygml_constants.py",
                 "provenance_manifest.py", "lifecycle_manifest.py")
WINDOWS_SIZE_LIMIT = 70 * 1024 * 1024
EXEC = 0o755
PLAIN = 0o644


def repo_root_default() -> Path:
    return Path(__file__).resolve().parents[1]


def version_from_tag(tag: str) -> str:
    """hub-v1.3.0 → v1.3.0 (a prerelease suffix such as hub-v1.4.0-rc1 is kept: the one tag
    grammar, scripts/release_tags.py); anything else (a PR build) → dev."""
    return tag.removeprefix("hub-") if release_tags.version_key(tag, "hub") else "dev"


def artifact_name(flavor: str, version: str) -> str:
    return f"citygml-hub-{version}-{FLAVORS[flavor]}.zip"


def manifest(repo_root: Path, flavor: str) -> "list[tuple[Path, str, int]]":
    """(source file, archive name, mode) for everything that comes from the source tree."""
    repo_root = Path(repo_root)
    hub = repo_root / "tools" / "hub"
    entries: list[tuple[Path, str, int]] = [(hub / "app.py", f"{LIB}/hub.py", PLAIN)]
    entries += [(p, f"{LIB}/{p.name}", PLAIN) for p in sorted(hub.glob("*.html"))]   # every screen of the hub
    entries.append((hub / "preset.json", f"{LIB}/preset.json", PLAIN))
    entries.append((hub / "city_screen.py", f"{LIB}/city_screen.py", PLAIN))   # the screen of the city's staff on the issue
    entries.append((hub / "session.py", f"{LIB}/session.py", PLAIN))   # the account side and the process state
    entries.append((hub / "older.py", f"{LIB}/older.py", PLAIN))   # what a start tidies (older versions, this one running)
    entries.append((hub / "sender.py", f"{LIB}/sender.py", PLAIN))   # the one sender of the editors' orders
    # the shared modules, in program/scripts/ as in the source tree (runtime.py puts the folder on
    # sys.path): the A10 marker table and the building identity rule
    # are shared with CI, and the rows the editors judge a proposal by before they send are CI's own
    # (judge_change.py and the scripts it runs, #106)
    for name in ("__init__.py", "pr_markers.py", "pr_reason.py", "building_identity.py", "citygml_dialect.py",
                 "citygml_faces.py", "codelists.py", "safe_xml.py", "citygml_xml.py", "city_declaration.py", "release_tags.py", "intake.py",
                 *JUDGE_SCRIPTS):
        entries.append((repo_root / "scripts" / name, f"{LIB}/scripts/{name}", PLAIN))
    # the dialect packs' interface and answers (the declaration reader asks them for the identity
    # and CRS defaults, the editors for their data layout, the plausibility row for a pack's
    # values that mean "unknown"); a pack's operator tools stay out
    entries += [(p, f"{LIB}/{p.relative_to(repo_root).as_posix()}", PLAIN)
                for p in [repo_root / "dialects" / "__init__.py", *sorted((repo_root / "dialects").glob("*/pack.py")),
                          *sorted((repo_root / "dialects").glob("*/sentinels.py"))]]
    # the schemas the judged rows read: the declaration's (file-scope), the manifests' (commit-scope)
    for rel in ("schemas/city/4dcitygml.schema.json", "schemas/provenance/lifecycle.schema.json",
                "schemas/provenance/bulk-manifest.schema.json"):
        entries.append((repo_root / rel, f"{LIB}/{rel}", PLAIN))
    for name in ("runtime.py", "accounts.py", "git_sync.py", "shortcuts.py", "common.js", "common.css"):
        entries.append((repo_root / "tools" / name, f"{LIB}/{name}", PLAIN))
    # the kit's packages that runtime.py (how a connection to GitHub is verified), the editors'
    # send and the hub's list of proposals (interface A, proposer/propose.py, and what it reads), the screen of the
    # city's staff (issue_stage/issue_screen.py, and what it reads) and the texture editor (shared/image_head.py: the
    # quality and pixel size of the image it writes) import
    for rel in ("shared/__init__.py", "shared/gh_client.py", "shared/git_client.py", "shared/image_head.py", "interfaces/__init__.py",
                "interfaces/handover_app.py", "interfaces/handover_issue.py", "interfaces/handover_pull_request.py",
                "interfaces/handover_reply.py", "interfaces/handover_run.py", "interfaces/handover_screen.py", "issue_stage/__init__.py",
                "issue_stage/issue_intake.py", "issue_stage/issue_publishable.py", "issue_stage/issue_receiving.py",
                "issue_stage/issue_screen.py", "issue_stage/issue_showing.py", "proposer/__init__.py", "proposer/propose.py",
                "proposer/proposal_sender.py", "proposer/proposal_status.py"):
        entries.append((repo_root / "kit" / rel, f"{LIB}/kit/{rel}", PLAIN))
    # the per-user launchers the hub copies into the tools folder (citygml.sh keeps its execute bit)
    entries.append((repo_root / "install" / "release" / "citygml.sh", f"{LIB}/citygml.sh", EXEC))
    entries.append((repo_root / "install" / "release" / "citygml.ps1", f"{LIB}/citygml.ps1", PLAIN))
    for name in ("LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md"):
        entries.append((repo_root / name, f"{LIB}/{name}", PLAIN))
    # the chooser, the editors, the language pack and the theme pack travel with the hub
    for sub in ("chooser", "attr_editor", "tex_editor", "i18n", "themes"):
        base = repo_root / "tools" / sub
        for p in sorted(base.rglob("*")):
            if p.is_file() and p.suffix in PACK_SUFFIXES and "__pycache__" not in p.parts:
                entries.append((p, f"{LIB}/{sub}/{p.relative_to(base).as_posix()}", PLAIN))
    # the browser libraries the screens load, unchanged with their licences (THIRD_PARTY_NOTICES.md)
    entries += [(p, f"{LIB}/{p.relative_to(repo_root / 'tools').as_posix()}", PLAIN)
                for p in sorted((repo_root / "tools" / "vendor").rglob("*")) if p.is_file()]
    return entries


def supported_languages(repo_root: "Path | None" = None) -> "tuple[str, ...]":
    """The languages the tools speak: SUPPORTED of tools/i18n/i18n_loader.py, the one list (read
    from the file, as this script runs before the tools are on sys.path)."""
    import ast
    tree = ast.parse(((repo_root or repo_root_default()) / "tools" / "i18n" / "i18n_loader.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "SUPPORTED" for t in node.targets):
            return tuple(ast.literal_eval(node.value))
    raise RuntimeError("tools/i18n/i18n_loader.py defines no SUPPORTED")


def required(flavor: str) -> "list[str]":
    """Archive names a distribution zip must contain (checked after assembly and by tests): what
    the source tree gives (manifest()) and, for
    Windows, the bundled Python and Git."""
    names = [arc for _, arc, _ in manifest(repo_root_default(), flavor)]
    if flavor == "windows":
        names += [f"{LIB}/PythonPortable/python.exe", f"{LIB}/PythonPortable/LICENSE.txt",
                  f"{LIB}/PortableGit/cmd/git.exe", f"{LIB}/PortableGit/LICENSE.txt"]
    return names


def _add(z: zipfile.ZipFile, src: Path, arc: str, mode: int) -> None:
    info = zipfile.ZipInfo(arc)
    info.external_attr = (mode & 0xFFFF) << 16
    info.compress_type = zipfile.ZIP_DEFLATED
    z.writestr(info, src.read_bytes())


def build(repo_root, flavor: str, version: str, out_dir, portable_dir=None) -> Path:
    """Write the zip and return its path. portable_dir holds PortableGit/ and PythonPortable/
    (Windows flavor; required)."""
    if flavor not in FLAVORS:
        raise ValueError(f"unknown flavor {flavor!r}")
    repo_root, out_dir = Path(repo_root), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    artifact = out_dir / artifact_name(flavor, version)
    with zipfile.ZipFile(artifact, "w", zipfile.ZIP_DEFLATED) as z:
        for src, arc, mode in manifest(repo_root, flavor):
            if not src.is_file():
                raise FileNotFoundError(f"manifest source missing: {src}")
            _add(z, src, arc, mode)
        if flavor == "windows":
            if portable_dir is None:
                raise ValueError("the Windows flavor needs --portable (PortableGit/ and PythonPortable/)")
            for bundle in BUNDLE_DIRS:
                base = Path(portable_dir) / bundle
                if not base.is_dir():
                    raise FileNotFoundError(f"{bundle}/ not found under {portable_dir}")
                for p in sorted(base.rglob("*")):
                    if p.is_file():
                        _add(z, p, f"{LIB}/{bundle}/{p.relative_to(base).as_posix()}", PLAIN)
    if flavor == "windows" and artifact.stat().st_size > WINDOWS_SIZE_LIMIT:
        raise RuntimeError(f"Windows bundle exceeds 70 MiB: {artifact.stat().st_size / (1024 * 1024):.2f} MiB")
    return artifact


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--flavor", choices=sorted(FLAVORS), required=True)
    ap.add_argument("--tag", default="", help="release tag (hub-vX.Y.Z); anything else builds 'dev'")
    ap.add_argument("--out", default=None, help="output folder (default: tools/hub/dist)")
    ap.add_argument("--portable", default=None, help="folder holding PortableGit/ and PythonPortable/ (Windows)")
    ap.add_argument("--repo", default=None, help="repository root (default: the parent of scripts/)")
    args = ap.parse_args(argv)
    repo_root = Path(args.repo) if args.repo else repo_root_default()
    out = Path(args.out) if args.out else repo_root / "tools" / "hub" / "dist"
    artifact = build(repo_root, args.flavor, version_from_tag(args.tag), out, args.portable)
    print(f"{artifact} ({artifact.stat().st_size / (1024 * 1024):.2f} MiB)")
    if os.environ.get("GITHUB_OUTPUT"):   # the workflow's steps take the asset from here, not from a name of their own
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
            out.write(f"asset={artifact.name}\npath={artifact.resolve()}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
