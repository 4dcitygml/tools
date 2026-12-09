#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The automatic inspection summary: one row per gate, the resubmission comment, inspection.json.

Called by ci/inspection_summary.sh (the city workflow's entry point) after the analysis
drivers. Each gate recorded its row as <run folder>/gates/<key>.json (scripts/gate_result.py,
S17): the status comes from there and nowhere else - no scan of the gates' Markdown for signs
(D15), and an error of the gate itself is its own status (D16). This script decides only
which rows apply, from the facts the driver recorded in the environment.

    python3 scripts/inspection_summary.py "$CITYGML_EVENT"     # exit 1 under STRICT_GATE=1 when a row blocks

Writes out/inspection.md, out/resubmission.md and out/inspection.json in the city checkout
(the working directory). The comment texts follow the city's language (ci catalogs); the
machine contract - the result signs - does not; the report's machine form
is the ci-report check run (A10), whose `state` replaced the resubmission comment's status lines.
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts import city_declaration  # noqa: E402
from scripts import gate_result, md_report  # noqa: E402
from tools.i18n import i18n_loader  # noqa: E402


def _contract():
    """The report contract master (tools/hub/operator_explanation.py): inspection.json's context
    is the one the trusted side compares with the live PR (S9: it was defined twice)."""
    spec = importlib.util.spec_from_file_location("operator_explanation", REPO_ROOT / "tools/hub/operator_explanation.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def ci_texts(city: Path):
    """T(key): the text of a ci catalog key in the city's language, laid over English as the
    screens' texts are (i18n_loader.load_catalog). The catalogs are the one home of every text,
    English included. The one fallback: a catalog that cannot be read never stops a city's run -
    an unreadable language gives English, unreadable English gives the key itself. {staff} names the staff of the
    city's `operator` (the declaration's, in the language of the text)."""
    catalog: dict = {}
    declaration = city_declaration.read(city)
    for lang in dict.fromkeys((declaration.language, "en")):
        try:
            catalog = i18n_loader.load_catalog("ci", lang, declaration.operator(lang))
            break
        except (OSError, ValueError):
            continue
    return lambda key: catalog.get(key, key)


def rows(runner_temp: Path, T) -> list[dict]:
    """Every row as its gate recorded it in the run folder. The driver alone decides which rows
    apply (it records the others as na); a row without a result is pending, never na (U2)."""
    out = []
    for row in gate_result.ROWS:
        entry = gate_result.read(runner_temp, row.key)
        out.append({"key": row.key, "label": T(row.label_key),
                    "status": entry["status"] if entry else "pending",
                    "severity": row.severity, "ran": bool(entry and entry.get("ran"))})
    return out


def inspection_comment(checks: list[dict], T) -> str:
    # the signs stay code-side (the hub and older clients match on them), the words localize
    labels = {"pass": "✅ " + T("ci.label_pass"),
              "warn": "⚠️ " + T("ci.label_warn"),
              "fail": "❌ " + T("ci.label_fail"),
              "error": "⚙️ " + T("ci.label_error"),
              "na": "− " + T("ci.label_na"),
              "pending": "… " + T("ci.label_pending")}
    # the heading carries the sign of the worst row (D-a8: it showed the pass sign whatever the rows said)
    worst = next((s for s in ("error", "fail", "pending", "warn") if any(c["status"] == s for c in checks)), "pass")
    lines = [
        "<!-- citygml-automatic-inspection -->",
        "## " + labels[worst].split(" ", 1)[0] + " " + T("ci.inspection_heading"),
        "",
        "| " + T("ci.col_check") + " | " + T("ci.col_result") + " |",
        "|---|---|",
    ]
    lines += [f"| {c['label']} | {labels[c['status']]} |" for c in checks]
    lines += ["", "<sub>" + T("ci.inspection_footnote") + "</sub>"]
    return "\n".join(lines) + "\n"


def resubmission_comment(checks: list[dict], runner_temp: Path, T) -> str:
    by_status = lambda status: [c for c in checks if c["status"] == status]
    failed, incomplete, system, warned = by_status("fail"), by_status("pending"), by_status("error"), by_status("warn")
    lines = ["<!-- citygml-auto-resubmission -->"]
    if system:
        # D16: a gate that could not judge says nothing about the data
        lines += [
            "## ⚙️ " + T("ci.error_heading"), "", T("ci.error_body"), "",
        ]
        lines += [f"- ⚙️ {c['label']}" for c in system]
    elif incomplete:
        lines += [
            "## " + T("ci.incomplete_heading"), "", T("ci.incomplete_body"), "",
        ]
        lines += [f"- {c['label']}" for c in incomplete]
    elif failed:
        lines += [
            "## 💬 " + T("ci.resubmit_heading"), "", T("ci.resubmit_intro"), "",
        ]
        lines += [f"- ❌ {c['label']}" for c in failed]
        try:
            repo_scope = json.loads((runner_temp / "citygml_repo_scope.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            repo_scope = {}
        if repo_scope.get("ok") is False and repo_scope.get("rejected"):
            # A11: name the files a city repository does not accept and say where they belong
            lines += ["", "### " + T("ci.repo_scope_heading"), "", T("ci.repo_scope_intro"), ""]
            lines += [f"- {md_report.code(r['path'])} — {md_report.inert(r.get('note') or r.get('category'))}" for r in repo_scope["rejected"]]
            lines += ["", T("ci.repo_scope_label_note")]
        lines += ["", T("ci.resubmit_outro")]
    else:
        lines += ["## ✅ " + T("ci.resolved_heading"), "", T("ci.resolved_body")]
    if warned:
        lines += ["", "### ⚠️ " + T("ci.warnings_heading"), "", T("ci.warnings_body")]
        lines += [f"- ⚠️ {c['label']}" for c in warned]
    return "\n".join(lines) + "\n"


def main(argv: list[str], env=os.environ, city: Path = Path(".")) -> int:
    event = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    pr = event.get("pull_request", {})   # the PR the gates judged (scripts/pr_event.py, D23)
    runner_temp = gate_result.run_folder(env)
    T = ci_texts(city)
    checks = rows(runner_temp, T)
    status = {c["key"]: c["status"] for c in checks}
    out = city / "out"
    out.mkdir(exist_ok=True)
    (out / "inspection.md").write_text(inspection_comment(checks, T), encoding="utf-8")
    try:
        lifecycle = json.loads((runner_temp / "citygml_commit_scope.json").read_text()).get("lifecycle", [])
    except (OSError, ValueError):
        lifecycle = []
    # structured evidence for the trusted report publisher (it never infers a status from a sign)
    (out / "inspection.json").write_text(json.dumps({
        "version": 1, "pr": pr.get("number"),
        "context": _contract().context(pr),
        "lang": city_declaration.read(city).language,   # the catalog language (D-a8: was raw, e.g. ja-JP)
        "checks": checks,
        # what the PR is, from the rows the driver decided: schema for CityGML files, reproduction for
        # a manifest-backed bulk PR, scope-reproducibility for a scope extraction
        "hasGml": status["schema"] != "na", "bulk": status["reproduction"] != "na",
        "scopeExtract": status["scope-reproducibility"] != "na",
        "lifecycle": lifecycle,
        "toolsRef": env.get("CITYGML_TOOLS_REF", ""),
    }, ensure_ascii=False), encoding="utf-8")
    (out / "resubmission.md").write_text(resubmission_comment(checks, runner_temp, T), encoding="utf-8")
    if any(c["status"] == "fail" for c in checks):
        print("Items to confirm were collected into a comment. The PR itself remains accepted.")
    # production merge gate: fail, error and pending block; warnings do not (maintainer, 2026-09-30).
    # The comment bodies are written first and are posted anyway (the wrapper uses always()).
    if env.get("STRICT_GATE") == "1" and any(c["status"] in gate_result.BLOCKS for c in checks):
        print("::error::STRICT_GATE: some checks need attention; failing the job so auto-merge stays blocked "
              "(see the inspection comment).")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
