# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Every comment marker written or read anywhere in the repository is an entry of
scripts/pr_markers.py: the CI shell scripts and the contract document carry the same
strings as literals, and this test keeps them equal to the table."""
from __future__ import annotations

import importlib.util
import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("pr_markers", REPO_ROOT / "scripts" / "pr_markers.py")
pr_markers = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pr_markers)

LITERAL = re.compile(r"<!--\s*(?:citygml|plateau|val3dity|cesium|status|cp|sec)[^>]*?-->")
SCANNED = [*sorted((REPO_ROOT / "ci").glob("*.sh")),
           *sorted(p for p in (REPO_ROOT / "scripts").glob("*.py") if p.name != "pr_markers.py"),
           *sorted(p for p in (REPO_ROOT / "kit").rglob("*.py") if "tests" not in p.parts),
           REPO_ROOT / "tools" / "hub" / "app.py", REPO_ROOT / "tools" / "hub" / "session.py",
           REPO_ROOT / "docs" / "exchange-contract.md"]
PLACEHOLDERS = {"<!-- status:... -->", "<!--sec:key-->", "<!--cp:key-->"}   # prose that names the form, not a marker


def literals(path: Path) -> set:
    text = path.read_text(encoding="utf-8")
    found = set()
    for m in LITERAL.finditer(text):
        lit = m.group(0)
        if "{" in lit or "$" in lit or "([" in lit or "\\" in lit or lit in PLACEHOLDERS:
            continue   # a format string, a regex or a placeholder in prose, not a literal marker
        found.add(lit)
    return found


class TestMarkersAreTheTable(unittest.TestCase):
    def test_every_literal_is_an_entry_of_the_table(self):
        unknown = {}
        for path in SCANNED:
            for lit in literals(path):
                if lit in pr_markers.KNOWN:
                    continue
                unknown.setdefault(path.relative_to(REPO_ROOT).as_posix(), []).append(lit)
        self.assertEqual(unknown, {}, "markers outside scripts/pr_markers.py")

    def test_the_contract_names_every_comment_marker(self):
        doc = (REPO_ROOT / "docs" / "exchange-contract.md").read_text(encoding="utf-8")
        for marker in pr_markers.COMMENT_MARKERS:
            self.assertIn(marker, doc, marker)

    def test_the_report_is_no_comment(self):
        # the report travels in the ci-report check alone: neither side holds a marker for a report comment
        spec = importlib.util.spec_from_file_location("contract", REPO_ROOT / "tools" / "hub" / "operator_explanation.py")
        contract = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(contract)
        self.assertFalse(hasattr(pr_markers, "REVIEW_REPORT") or hasattr(contract, "REPORT_MARKER") or hasattr(contract, "bot"))

    def test_the_anchors_and_requests_nothing_reads_are_gone(self):
        # the per-row anchors of the inspection text and the marker of a re-inspection request had no reader
        self.assertFalse(hasattr(pr_markers, "RETRY_REQUEST") or hasattr(pr_markers, "checkpoint") or hasattr(pr_markers, "CHECKPOINT_RE"))
        self.assertNotIn("<!-- citygml-ci-retry-request -->", {*pr_markers.COMMENT_MARKERS})


if __name__ == "__main__":
    unittest.main()
