#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Topological-consistency gate (official engine val3dity, diff-based).

Topology is checked with **val3dity's error codes (100-405)**, the common
reference for 3D city model validators, and **only for the buildings changed
by the PR**.

**Why a diff gate (important)**: official city data itself already contains
topological defects (measured on one official LOD2 dataset: ~0.09%,
originating from the source data). Therefore
requiring "100% pass overall" would fail unrelated PRs on pre-existing defects.
This gate compares base/head and warns **only about invalids newly introduced
by the PR (before valid or newly added -> after invalid)** (same philosophy as
the existing lint's changed-buildings-only scope). Pre-existing defects are
tolerated as the baseline.

Toolchain (all OSS, no FME needed):
    Extract changed buildings -> project the city's CRS (4dcitygml.json `crs`) to a metric UTM zone when it is not
    already a metric projection (pyproj) -> convert to CityJSON (citygml-tools)
    -> val3dity (--planarity_d2p_tol 0.03 = compliant with §6.3 L12) -> compare report validity per building

External tools are specified via environment variables (CI provides them; if unset, default names on PATH):
    CITYGML_TOOLS      citygml-tools executable (default: "citygml-tools")
    VAL3DITY_CMD       val3dity executable (default: "val3dity")
When the external tools / pyproj are unavailable, a local run exits normally doing nothing; in CI (--file-list), where the
toolchain step provides them, that is exit 2: the gate could not judge.

Usage:
    # CI: validate only changed buildings of changed .gml files (warn only on base->head regressions)
    val3dity_gate.py --file-list L --base-sha B --head-sha H --repo R
    # Local: validate all buildings in the files (baseline health check)
    val3dity_gate.py FILE.gml [FILE2.gml ...]
exit code: 0 by default (advisory). Only with --enforce, 1 if there are regressions.
2 when a building could not be judged (the converter failed, val3dity wrote no report or one that cannot be
read, no CRS is known): that is no pass. In CI the reason is an ::error:: line on stderr, which names the file,
the buildings and why, so the row's findings carry it. A file with no building to judge is skipped, as before.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Optional


REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts import md_report  # noqa: E402
from scripts.md_report import changed_list  # noqa: E402
from scripts.citygml_constants import VAL3DITY_MARKER, VAL3DITY_PLANARITY_D2P_M  # noqa: E402
from scripts import city_declaration  # noqa: E402
from scripts.citygml_xml import gml_id as _gml_id, qname as _local  # noqa: E402
from scripts.diff_citygml import buildings_at, changed_ids, load_buildings  # noqa: E402
from scripts.safe_xml import fromstring, tostring  # noqa: E402

CITYGML_TOOLS = os.environ.get("CITYGML_TOOLS", "citygml-tools")
VAL3DITY_CMD = os.environ.get("VAL3DITY_CMD", "val3dity")
_COORD_TAGS = {"posList", "pos", "lowerCorner", "upperCorner"}

# val3dity error code -> label (for report display; source: val3dity/geometry-validator).
_CODE_LABEL = {
    "101": "too few points", "102": "consecutive points too close", "103": "consecutive points too close", "104": "ring self-intersection",
    "105": "collapsed geometry", "201": "inner/outer ring intersection", "202": "duplicated rings", "203": "non-planar (distance to plane)",
    "204": "non-planar (normals deviation)", "205": "inner ring touches outer", "206": "hole outside the outer ring",
    "207": "nested holes", "208": "wrong face orientation", "300": "not 2-manifold", "301": "too few faces",
    "302": "shell not closed", "303": "faces intersect", "305": "disconnected components", "306": "shell self-intersection",
    "307": "wrong face orientation", "308": "inconsistent face orientation", "309": "unused vertices",
    "401": "shells intersect", "402": "duplicated shells", "403": "inner shell outside", "404": "interior disconnected",
    "405": "wrong solid orientation", "601": "building-level anomaly", "609": "building without a Solid",
}


def _tools_available() -> Optional[str]:
    """Whether the external tools / pyproj are all available. Returns a reason string if something is missing, None if complete."""
    try:
        import pyproj  # noqa: F401
    except Exception:
        return "pyproj not installed"
    for cmd, name in ((CITYGML_TOOLS, "citygml-tools"), (VAL3DITY_CMD.split()[0], "val3dity")):
        from shutil import which
        if which(cmd) is None and not Path(cmd).exists():
            return f"{name} not found ({cmd})"
    return None


# --- Extract changed buildings (pruning at cityObjectMember granularity) -----
def _subset_root(xml_bytes: bytes, ids: set) :
    """Return a CityModel keeping only the Buildings whose ids are in `ids` (None if none remain).

    Namespaces, Envelope, and srsName are kept as in the original (val3dity/citygml-tools need the coordinate system).
    """
    root = fromstring(xml_bytes)
    kept = 0
    for member in list(root):
        if _local(member)[1] != "cityObjectMember":
            continue
        bid = None
        for el in member.iter():
            if _local(el)[1] in ("Building",) and _gml_id(el):
                bid = _gml_id(el)
                break
        if bid in ids:
            kept += 1
        else:
            root.remove(member)
    return root if kept else None


def _city_crs(repo: Path, rev: Optional[str] = None) -> Optional[str]:
    """The CRS the city's data is written in (its declaration's `crs`), or None when it declares none. With `rev` the declaration
    is read from that commit's objects, so a repository without files of its own (the intake's bare clone) gives the real one."""
    return city_declaration.read(repo, rev).crs


def _file_crs(root) -> Optional[str]:
    """The file's own CRS (its Envelope's srsName) when pyproj knows it, else None."""
    from pyproj import CRS
    for el in root.iter():
        if _local(el)[1] == "Envelope" and el.get("srsName"):
            try:
                CRS(el.get("srsName"))
            except Exception:
                return None
            return el.get("srsName")
    return None


def _z_factor(crs: str) -> float:
    """Metres per unit of the heights: a projected CRS in feet has its heights in feet too
    (EPSG:2263); a geographic CRS carries heights in metres."""
    from pyproj import CRS
    src = CRS(crs)
    return float(src.axis_info[0].unit_conversion_factor) if src.is_projected else 1.0


def _lat_first(crs: str) -> bool:
    """Whether coordinates in the data are written latitude first (a geographic CRS such as EPSG:4326 is lat lon; projected CRSs are x y z)."""
    from pyproj import CRS
    return str(CRS(crs).axis_info[0].direction).lower().startswith("north")


def _first_point(root) -> Optional[tuple]:
    """A representative coordinate triple as written (Envelope corner or the first posList/pos)."""
    for tag in ("lowerCorner", "posList", "pos"):
        for el in root.iter():
            if _local(el)[1] == tag and el.text:
                t = el.text.split()
                if len(t) >= 3:
                    return (float(t[0]), float(t[1]), float(t[2]))
    return None


def _target_crs(src_crs: str, root) -> Optional[str]:
    """The metric CRS val3dity should see: None when the data is already a metric projection
    (nothing to do), else the UTM zone of the data's location."""
    from pyproj import CRS, Transformer
    src = CRS(src_crs)
    if src.is_projected and str(src.axis_info[0].unit_name).lower().startswith("met"):
        return None
    point = _first_point(root)
    if point is None:
        return None
    x, y = (point[1], point[0]) if _lat_first(src_crs) else (point[0], point[1])
    lon, lat = Transformer.from_crs(src, "EPSG:4326", always_xy=True).transform(x, y)
    return _utm_epsg(lon, lat)


def _utm_epsg(lon: float, lat: float) -> str:
    from pyproj.aoi import AreaOfInterest
    from pyproj.database import query_utm_crs_info
    info = query_utm_crs_info(
        datum_name="WGS 84",
        area_of_interest=AreaOfInterest(lon - 0.01, lat - 0.01, lon + 0.01, lat + 0.01),
    )
    return f"EPSG:{info[0].code}"


def _reproject(root, src_crs: str, dst_epsg: str) -> None:
    """Project posList etc. from the city's CRS to dst_epsg (meters, x y z; heights in feet become
    metres too), and name dst_epsg in every srsName."""
    from pyproj import Transformer
    tr = Transformer.from_crs(src_crs, dst_epsg, always_xy=True)
    lat_first = _lat_first(src_crs)
    zf = _z_factor(src_crs)
    for el in root.iter():
        if not isinstance(el.tag, str) or _local(el)[1] not in _COORD_TAGS or not el.text:
            continue
        t = el.text.split()
        if not t or len(t) % 3:
            continue
        a = [float(t[i]) for i in range(0, len(t), 3)]
        b = [float(t[i + 1]) for i in range(0, len(t), 3)]
        hs = [float(t[i + 2]) * zf for i in range(0, len(t), 3)]
        xs, ys = (b, a) if lat_first else (a, b)
        xs, ys, zs = tr.transform(xs, ys, hs)
        el.text = " ".join(f"{v:.4f}" for xyz in zip(xs, ys, zs) for v in xyz)
    for el in root.iter():
        if isinstance(el.tag, str) and el.get("srsName"):
            el.set("srsName", dst_epsg)


# --- Running val3dity -------------------------------------------------------
def _source_crs(root, explicit: Optional[str] = None, declared: Optional[str] = None) -> Optional[str]:
    """The CRS the data is written in: an explicit one (--crs), then the file's own srsName, then the
    city's declared crs, the order the editors and the preview use (D-c8: the declaration came first)."""
    return explicit or _file_crs(root) or declared


class Unjudged(Exception):
    """The buildings could not be judged (a tool failed, the report cannot be read, no CRS is known)."""


# Neither --crs, nor the file's srsName (one that pyproj knows), nor the city's declaration: who can put it right, and where.
NO_CRS = ("no coordinate reference system is known: the city's declaration names none and the file names none that is known. "
          'The city declares it as "crs" in its 4dcitygml.json')


def _validate_ids(xml_bytes: bytes, ids: set, work: Path, src_crs: Optional[str] = None,
                  declared: Optional[str] = None) -> Optional[dict]:
    """Extract the buildings in `ids` -> project to meters when needed -> CityJSON -> val3dity,
    returning {building_id: {"valid":bool,"codes":[...]}}.

    None when there is nothing to extract (no such building in the data: skipped). Unjudged when the
    buildings are there but could not be judged. Each call has its own folder under work, so a run
    that writes no report never reads another call's (D-c3).
    """
    work = Path(tempfile.mkdtemp(dir=work))
    root = _subset_root(xml_bytes, ids)
    if root is None:
        return None
    src_crs = _source_crs(root, src_crs, declared)
    if src_crs is None:
        raise Unjudged(NO_CRS)   # never guessed
    target = _target_crs(src_crs, root)
    if target is not None:
        _reproject(root, src_crs, target)
    gml = work / "subset.gml"
    gml.write_bytes(tostring(root))
    # CityGML → CityJSON
    r = subprocess.run([CITYGML_TOOLS, "to-cityjson", f"--output={work}/", str(gml)],
                       capture_output=True)
    cj = work / "subset.json"
    if r.returncode != 0 or not cj.is_file():
        raise Unjudged(f"citygml-tools could not convert it (exit {r.returncode})")
    # val3dity (report JSON)
    rep = work / "report.json"
    cmd = VAL3DITY_CMD.split() + [str(cj), "--planarity_d2p_tol", str(VAL3DITY_PLANARITY_D2P_M),
                                  "--report", str(rep)]
    subprocess.run(cmd, capture_output=True)
    if not rep.is_file():
        raise Unjudged("val3dity wrote no report")
    try:
        data = json.loads(rep.read_text())
    except ValueError as exc:
        raise Unjudged(f"the val3dity report cannot be read ({exc})") from exc
    if not isinstance(data, dict):
        raise Unjudged("the val3dity report cannot be read (it is not a JSON object)")
    out: dict = {}
    for feat in data.get("features", []):
        codes = sorted({str(e.get("code")) for e in feat.get("errors", [])})
        out[feat.get("id")] = {"valid": feat.get("validity") is not False, "codes": codes}
    return out


# --- CI: base->head regression detection ------------------------------------
def gate_ci(repo: Path, base_sha: str, head_sha: str, gml_files: list, crs: Optional[str] = None) -> dict:
    """Validate the changed buildings of each changed .gml and collect invalids (regressions) introduced by the PR."""
    from scripts.repo_git import blob

    regressions: list = []
    checked = 0
    skipped = 0
    unjudged: list = []
    declared = _city_crs(repo, head_sha)
    with tempfile.TemporaryDirectory() as td:
        work = Path(td)
        for rel in gml_files:
            head_bytes = blob(repo, head_sha, rel)
            if head_bytes is None:
                continue
            base_bytes = blob(repo, base_sha, rel)
            old_map = buildings_at(repo, base_sha, rel)
            changed = changed_ids(old_map, buildings_at(repo, head_sha, rel))
            if not changed:
                continue
            try:
                head_v = _validate_ids(head_bytes, changed, work, crs, declared)
                if head_v is None:
                    skipped += 1
                    continue
                # the base's state of the buildings it has; not judged there -> the file is not judged (D-c4)
                in_base = changed & set(old_map)
                base_v = _validate_ids(base_bytes, in_base, work, crs, declared) if in_base else {}
            except Unjudged as why:
                unjudged.append({"file": rel, "ids": sorted(changed), "why": str(why)})
                continue
            if base_v is None:
                skipped += 1
                continue
            checked += len(head_v)
            regressions.extend(find_regressions(head_v, base_v, rel))
    return {"regressions": regressions, "checked": checked, "skipped": skipped,
            "unjudged": unjudged}


def unjudged_line(where: str, ids: list, why: str) -> str:
    """The sentence for buildings that could not be judged: where, the buildings (the first five) and why."""
    more = f" and {len(ids) - 5} more" if len(ids) > 5 else ""
    return f"The geometry check could not judge {where} ({', '.join(ids[:5])}{more}): {why}"


def find_regressions(head_v: dict, base_v: dict, rel: str) -> list:
    """Of the invalid buildings in head, return **only the regressions introduced by the PR** (pure function, testable).

    Regression = (absent in base = newly added and invalid) or (was valid in base but became invalid).
    Buildings already invalid in base (= pre-existing source defects) are excluded by the diff approach.
    """
    regs: list = []
    for bid, hv in head_v.items():
        if hv["valid"]:
            continue
        bv = base_v.get(bid)
        if bv is None or bv.get("valid"):
            regs.append({"file": rel, "id": bid, "codes": hv["codes"],
                         "was": "new" if bv is None else "valid in base"})
    return regs


def render(result: dict) -> str:
    """The advisory comment of new invalids; "" when there are none (a clean check posts nothing)."""
    regs = result["regressions"]
    if not regs:
        return ""
    lines = [VAL3DITY_MARKER, "## 🧱 Topological consistency gate (official val3dity engine, diff-based)", ""]
    lines.append(f"**⚠️ This PR introduces new topological inconsistencies ({len(regs)} building(s)).**"
                 " These are not pre-existing data defects but invalids caused/added by the change.")
    lines.append("")
    for r in regs:
        codes = ", ".join(f"{c} {_CODE_LABEL.get(c, '')}".strip() for c in r["codes"]) or "unknown"
        lines.append(f"- {md_report.code(r['id'])} ({md_report.code(r['file'])}, {md_report.inert(r['was'])}): {codes}")
    lines += ["", "<sub>Uses the same error-code system as official val3dity (100-405)."
              f" Planarity tolerance is {VAL3DITY_PLANARITY_D2P_M} m."
              " Pre-existing defects of the source data are excluded by the diff-based approach.</sub>"]
    return md_report.fit("\n".join(lines).rstrip() + "\n")


def _local_files(paths: list, work: Path, src_crs: Optional[str] = None, declared: Optional[str] = None) -> dict:
    """Local: validate all buildings of each file (baseline health)."""
    total = invalid = 0
    per_file = []
    for p in paths:
        b = Path(p).read_bytes()
        ids = set(load_buildings(b))
        try:
            v = _validate_ids(b, ids, work, src_crs, declared)
        except Unjudged as why:
            per_file.append((p, None, unjudged_line(str(p), sorted(ids), str(why)))); continue
        if v is None:
            per_file.append((p, None, None)); continue
        inv = [(k, x["codes"]) for k, x in v.items() if not x["valid"]]
        total += len(v); invalid += len(inv)
        per_file.append((p, len(v), inv))
    return {"total": total, "invalid": invalid, "per_file": per_file}


def main(argv: Optional[list] = None) -> int:
    p = argparse.ArgumentParser(description="val3dity topological consistency gate (diff-based)")
    p.add_argument("files", nargs="*", type=Path)
    p.add_argument("--repo", type=Path, default=REPO_ROOT)
    p.add_argument("--base-sha", default=None)
    p.add_argument("--head-sha", default=None)
    p.add_argument("--file-list", type=Path, default=None)
    p.add_argument("--enforce", action="store_true", help="Exit 1 if regressions found (default: advisory)")
    p.add_argument("--crs", default=None, help="CRS of the data (default: the srsName of each file, else `crs` in <repo>/4dcitygml.json)")
    args = p.parse_args(argv)

    missing = _tools_available()
    if missing:
        sys.stderr.write(f"[val3dity_gate] Skipped ({missing}). Advisory in environments without tools.\n")
        # in CI (--file-list) the toolchain step should have provided them: the gate could not
        # judge, which is a system error, not a pass (D16)
        return 2 if args.file_list is not None else 0

    if args.file_list is not None:
        if not (args.base_sha and args.head_sha):
            p.error("--base-sha and --head-sha required when using --file-list.")
        gml_files = changed_list(args.file_list)
        result = gate_ci(args.repo, args.base_sha, args.head_sha, gml_files, args.crs)   # D-c8: --crs counts in CI too
        sys.stdout.write(render(result))
        for u in result["unjudged"]:   # an annotation: what the row's findings are read from (judge_change.ANNOTATION)
            sys.stderr.write("::error::" + unjudged_line(u["file"], u["ids"], u["why"]) + "\n")
        if result["unjudged"]:
            return 2   # the gate could not judge: not a pass, an error row (S17)
        return 1 if (args.enforce and result["regressions"]) else 0

    if args.files:
        with tempfile.TemporaryDirectory() as td:
            res = _local_files(args.files, Path(td), args.crs, _city_crs(args.repo))
        for path, n, inv in res["per_file"]:
            if n is None:
                print(inv or f"{path}: Skipped (no building to judge)"); continue
            print(f"{path}: {n} buildings · {len(inv)} invalid")
            for k, codes in inv[:20]:
                print(f"    - {k}: {' · '.join(codes)}")
        print(f"### Total: {res['total']} buildings · {res['invalid']} invalid")
        if any(n is None and inv for _, n, inv in res["per_file"]):
            return 2
        return 1 if (args.enforce and res["invalid"]) else 0

    p.error("Specify .gml or --file-list (CI).")


if __name__ == "__main__":
    from scripts.gate_result import guarded
    raise SystemExit(guarded(main))
