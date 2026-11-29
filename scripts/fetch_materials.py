#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Fetch the materials declared in a bulk-submission provenance manifest so CI
can reproduce the conversion (docs/bulk-submission-provenance.md §4).

Each material is a whole file (``uri`` = https URL, a public host), a blob of the city
repository itself (``git:<40 hex commit>:<path>``, e.g. the file at the parent commit), or an
archive with ``members`` (``uri`` = https URL of a ZIP; members are fetched
by HTTP Range, scripts/range_zip.py). Every fetched
byte string is checked against the declared sha256 before it is written.

Usage:
    python3 scripts/fetch_materials.py --manifest provenance/identity-baseline/X.json --outdir .materials
Prints one line per material: ``<name>\\t<local path>``.
"""
from __future__ import annotations

import argparse
import ipaddress
import json
import os
import re
import socket
import sys
import urllib.parse
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts import provenance_manifest, repo_git  # noqa: E402
from scripts import range_zip  # noqa: E402


def inside(outdir: Path, rel: str) -> Path:
    """outdir / rel when that stays inside outdir (D-4a4: a manifest names its files, the PR that
    carries it chooses the names); SystemExit otherwise."""
    base = Path(outdir).resolve()
    target = (base / rel).resolve()
    if not rel or Path(rel).is_absolute() or "\\" in rel or not target.is_relative_to(base) or target == base:
        raise SystemExit(f"{rel!r}: a material may only write inside the materials folder")
    return target


_GIT_URI = re.compile(r"git:([0-9a-f]{40}|[0-9a-f]{64}):([^\x00-\x1f\x7f\\]+)")
TIMEOUT = 60   # seconds a request of the analysis may wait for the host
MAX_WHOLE_FILE = 512 * 2**20   # bytes of a material fetched whole (an archive is read by Range and may be larger)


def _public_host(url: str) -> None:
    """SystemExit unless url is https to a host whose every address is public (the analysis runs on a
    runner: a manifest must not make it ask its own machine, its network or a metadata address)."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise SystemExit(f"{url!r}: a material is fetched by https only")
    try:
        found = {info[4][0] for info in socket.getaddrinfo(parsed.hostname, parsed.port or 443, type=socket.SOCK_STREAM)}
    except OSError as e:
        raise SystemExit(f"{url!r}: the host cannot be resolved ({e})")
    if not found or not all(ipaddress.ip_address(a.split("%")[0]).is_global for a in found):
        raise SystemExit(f"{url!r}: a material is fetched from a public host only")


class _Checked(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _public_host(urllib.parse.urljoin(req.full_url, newurl))
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(request, timeout: int = TIMEOUT):
    """urlopen for the analysis: https to public hosts only, also after a redirect."""
    url = request.full_url if isinstance(request, urllib.request.Request) else request
    _public_host(url)
    return urllib.request.build_opener(_Checked).open(request, timeout=timeout)


def fetch_material(material: dict, outdir: Path, repo: Path | None = None, allow_local: bool = False) -> Path:
    """What a manifest may name (docs/exchange-contract.md, bulk submissions): a blob of the city's own
    repository (`git:<40 hex commit>:<relative path>`) or an https URL, whole or as an archive with
    members. `file:` is for an operator's own run (allow_local), never for the analysis of a pull request."""
    uri = material["uri"]
    name = material.get("name") or os.path.basename(urllib.parse.urlparse(uri).path)
    if not name or "/" in name or "\\" in name or name in (".", ".."):
        raise SystemExit(f"{name!r}: a material name is a plain file name (no folder, no ..)")
    parsed = urllib.parse.urlparse(uri)
    members = material.get("members") or []
    if uri.startswith("git:"):
        found = _GIT_URI.fullmatch(uri)
        parts = found.group(2).split("/") if found else []
        if not found or found.group(2).startswith("/") or any(p in ("", ".", "..") for p in parts):
            raise SystemExit(f"{name}: a git material is git:<full commit id>:<relative path>")
        sha, path = found.groups()
        try:
            data = repo_git.git(repo or Path.cwd(), "show", "--end-of-options", f"{sha}:{path}", binary=True)
        except repo_git.GitError as e:
            raise SystemExit(f"{name}: git object {sha}:{path} not found ({e})")
        if provenance_manifest.sha256_hex(data) != material["sha256"]:
            raise SystemExit(f"{name}: digest mismatch for {uri}")
        target = inside(outdir, name)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return target
    if parsed.scheme == "file":
        if not allow_local:
            raise SystemExit(f"{name}: a file: material is read by an operator's own run only (not by the analysis)")
        source = Path(urllib.request.url2pathname(parsed.path))
        data = source.read_bytes()
        if provenance_manifest.sha256_hex(data) != material["sha256"]:
            raise SystemExit(f"{name}: local file digest mismatch")
        return source
    _public_host(uri)
    if not members:
        limit = min(int(material.get("bytes", MAX_WHOLE_FILE)), MAX_WHOLE_FILE)
        with _open(urllib.request.Request(uri)) as response:
            data = response.read(limit + 1)
        if len(data) > limit:
            raise SystemExit(f"{name}: the download is larger than the declared size ({limit} bytes)")
        if provenance_manifest.sha256_hex(data) != material["sha256"]:
            raise SystemExit(f"{name}: digest mismatch for {uri}")
        target = inside(outdir, name)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return target
    # ZIP archive: fetch only the listed members by Range
    with range_zip.open_zip(uri, _open) as archive:
        if material.get("bytes") not in (None, archive.size):
            raise SystemExit(f"{name}: archive size {archive.size} != declared {material.get('bytes')}")
        names = set(archive.namelist())
        for member in members:
            inside(outdir, member["path"])   # a member path is relative and stays inside the folder
            if member["path"] not in names:
                raise SystemExit(f"{name}: member {member['path']} not in archive")
        range_zip.extract(archive, [m["path"] for m in members], outdir)
    first = None
    for member in members:
        local = inside(outdir, member["path"])
        data = local.read_bytes()
        if provenance_manifest.sha256_hex(data) != member["sha256"]:
            raise SystemExit(f"{name}: member digest mismatch for {member['path']}")
        first = first or local
    return first


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--outdir", required=True, type=Path)
    parser.add_argument("--repo", type=Path, default=None, help="city repository for git:<sha>:<path> materials (default: cwd)")
    parser.add_argument("--allow-local", action="store_true", help="an operator's own run: read file: materials")
    args = parser.parse_args(argv)
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    # every kind is checked against the schema before anything is fetched (D-4a4; before, only
    # the semantic correction validated first)
    errors = provenance_manifest.validate(manifest)
    if errors:
        raise SystemExit("manifest does not conform to the schema: " + "; ".join(errors[:5]))
    args.outdir.mkdir(parents=True, exist_ok=True)
    for material in manifest["materials"]:
        local = fetch_material(material, args.outdir, args.repo, args.allow_local)
        print(f"{material.get('name')}\t{local}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
