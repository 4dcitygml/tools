#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The text of a proposal's pull request (#96): the closing line, then the proposer's text as the editors wrote it.

Since v3 the city's intake opens a proposal's pull request from `intake/<issue>-<commit>`
(kit/interfaces/handover_pull_request.py) with the proposal's own title, and a text that
begins with the city's record. Nothing judges by the title or the branch: the kind of a change
is read from the change (scripts/judge_change.py), so what is held here is the text.
"""
from __future__ import annotations

import json
import subprocess
import sys
import unittest

from tests.support import REPO_ROOT

from scripts import pr_markers, pr_reason  # noqa: E402

from interfaces import handover_pull_request, handover_run  # noqa: E402  (the kit, on the hub's path)
from issue_stage import issue_intake  # noqa: E402

INTAKE = handover_pull_request.branch(12, "abcdef1234" + "0" * 30)


class TestTheClosingLineHidesNothing(unittest.TestCase):
    """The text issue_intake.description makes: the closing line, then the proposer's
    text as the editors wrote it (tests/fixtures/editor_pr_snapshot.json)."""

    def bodies(self):
        snapshot = json.loads((REPO_ROOT / "tests" / "fixtures" / "editor_pr_snapshot.json").read_text(encoding="utf-8"))
        for cls in ("attribute", "texture"):
            issue = snapshot[cls]["issue"]
            # a PLATEAU building ID, so the city's pack finds it in free text as the hub does
            text = issue["text"].replace("bldg-1", "13101-bldg-1")
            said = {"text": text}
            yield cls, issue["title"], text, issue_intake.description(12, said)

    def test_the_closing_line_comes_first(self):
        for _cls, _title, _text, body in self.bodies():
            self.assertTrue(body.startswith("Closes #12\n\n"))

    def test_the_reason_section_is_found_and_filled(self):
        for cls, _title, text, body in self.bodies():
            with self.subTest(cls=cls):
                self.assertIn(pr_markers.SECTION_REASON, body)
                self.assertEqual(pr_reason.section(body), handover_run.inert(pr_reason.section(text)))      # the reason stands in a code block
                self.assertTrue(pr_reason.section(body))
                self.assertTrue(pr_reason.acceptable(body))

    def test_the_checks_reason_row_reads_it(self):
        import os
        import tempfile
        for cls, title, _text, body in self.bodies():
            with tempfile.TemporaryDirectory() as tmp, self.subTest(cls=cls):
                event = os.path.join(tmp, "event.json")
                with open(event, "w", encoding="utf-8") as f:
                    json.dump({"pull_request": {"title": title, "body": body, "head": {"ref": INTAKE}}}, f)
                done = subprocess.run([sys.executable, str(REPO_ROOT / "scripts" / "pr_reason.py"), event],
                                      capture_output=True, text=True)
                self.assertEqual(done.returncode, 0, done.stdout)


if __name__ == "__main__":
    unittest.main()
