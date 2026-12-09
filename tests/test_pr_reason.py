# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""One rule for the reason section: CI's `reason` row, the editors' checks before sending (S5)."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scripts import pr_markers, pr_reason
from tests.support import REPO_ROOT, catalog_file


class TestPrReason(unittest.TestCase):
    def test_only_the_anchored_section_is_the_reason(self):
        body = "## Summary of changes\n\nold\n\n## Grund <!--sec:reason-->\nBauakte 2026 <!-- hidden -->\n## Next\nx"
        self.assertEqual(pr_reason.section(body), "Bauakte 2026")
        self.assertEqual(pr_reason.section("no sections at all"), "")
        self.assertIn(pr_markers.SECTION_REASON, body)       # the anchor is its one owner's

    def test_a_heading_without_the_anchor_is_no_reason(self):
        # the eight headings of earlier templates are not read any more (BC2)
        ja = catalog_file("attr_editor", "ja")   # a Japanese city's headings, as its catalog writes them
        for heading in ("Reason and supporting evidence", "Summary of changes", ja["editor.reason_label"], ja["proposal.heading_details"],
                        "Begründung und Belege"):
            self.assertEqual(pr_reason.section(f"## {heading}\n\nBauakte 2026, Blatt 3\n"), "", heading)
            self.assertFalse(pr_reason.acceptable(f"## {heading}\n\nBauakte 2026, Blatt 3\n"), heading)

    def test_only_an_empty_section_is_no_reason(self):
        # nothing else is judged: a word that looks like a placeholder, or two letters, is a reason (BC1)
        for text in ("TODO", "ok", "(please fill in)", "(bitte ausfüllen)", "2026 field survey sheet"):
            self.assertTrue(pr_reason.filled(text), text)
        for text in ("", "   ", "\n", "<!-- a hint the proposer left in -->"):
            self.assertFalse(pr_reason.filled(text), text)
        self.assertFalse(pr_reason.acceptable("## Reason <!--sec:reason-->\n<!-- fill in -->\n## Next\nx"))
        self.assertTrue(pr_reason.acceptable("## Reason <!--sec:reason-->\nok\n"))

    def test_text_that_is_no_reason_is_none(self):
        # W7: an unclosed comment, invisible characters and tags hold nothing; letters and digits of any script do
        for text in ("<!-- TODO", "\u200b", "\u200b\u200d\ufeff", "<br>", "<br/>\n<p></p>", "--", "* \u00a0", "<!-- a --> <b></b>"):
            self.assertFalse(pr_reason.filled(text), repr(text))
        for text in ("<!-- c --> 1", "<b>x</b>", "\u200bx", "<br> \u6839\u62e0", "a < b", "x <!-- c -->", "text <!-- not closed\nstill the comment"):
            self.assertTrue(pr_reason.filled(text), repr(text))
        self.assertFalse(pr_reason.acceptable("## R <!--sec:reason-->\n<!-- TODO"))
        self.assertFalse(pr_reason.acceptable("## R <!--sec:reason-->\n\u200b\n## Next\nx"))

    def test_an_anchor_inside_a_fenced_code_block_is_not_the_section(self):
        example = "Write it like this:\n\n```\n## Reason <!--sec:reason-->\nan example\n```\n"
        empty = "## Reason <!--sec:reason-->\n\n"
        self.assertFalse(pr_reason.acceptable(example + empty))                       # the real section is empty
        self.assertFalse(pr_reason.acceptable("~~~\n## Reason <!--sec:reason-->\nx\n~~~\n"))
        self.assertTrue(pr_reason.acceptable(example + empty + "Counted on site.\n"))
        # a fence inside the reason: its `## ` is no heading, and its text counts
        inside = "## Reason <!--sec:reason-->\n```\n## not a heading\nsurvey\n```\n## Next\n"
        self.assertEqual(pr_reason.section(inside), "```\n## not a heading\nsurvey\n```")
        self.assertEqual(pr_reason.section("   ## Reason <!--sec:reason-->\nok\n"), "ok")       # indented by up to three spaces
        self.assertEqual(pr_reason.section("    ## Reason <!--sec:reason-->\nok\n"), "")        # four: a code block

    def test_the_kit_writes_the_anchor_its_owner_names(self):
        # the kit reads nothing of the tools, so the anchor it writes is its own literal, kept equal to the owner's
        from interfaces import handover_issue
        self.assertEqual(handover_issue.REASON_ANCHOR, pr_markers.SECTION_REASON)
        text = handover_issue.laid_out(handover_issue.words("t", "A text.\n", "Counted on site."))
        self.assertEqual(pr_reason.section(text), "Counted on site.")     # what the kit lays out is what the checks read
        self.assertTrue(pr_reason.acceptable(text))

    def test_cli_follows_the_gate_exit_convention(self):
        def run(event):
            with tempfile.TemporaryDirectory() as t:
                path = Path(t) / "event.json"
                path.write_text(event, encoding="utf-8")
                return subprocess.run([sys.executable, str(REPO_ROOT / "scripts/pr_reason.py"), str(path)],
                                      capture_output=True, text=True).returncode
        body = lambda text: json.dumps({"pull_request": {"body": f"## Reason <!--sec:reason-->\n{text}\n"}})
        self.assertEqual(run(body("2026 field survey sheet")), 0)
        self.assertEqual(run(body("TODO")), 0)
        self.assertEqual(run(body("")), 1)
        self.assertEqual(run("{not json"), 2)        # it crashed: an error, not the proposer's text

    def test_the_editor_uses_it(self):
        for path, call in (("tools/attr_editor/app.py", "pr_reason.filled("), ("tools/tex_editor/app.py", "pr_reason.filled(")):
            self.assertIn(call, (REPO_ROOT / path).read_text(encoding="utf-8"), path)


if __name__ == "__main__":
    unittest.main()
