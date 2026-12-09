# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The analysis judges the PR as GitHub holds it (scripts/pr_event.py). Found in a rehearsal,
2026-10-02: a PR reopened after main moved kept the event's old base in the inspection context,
the poster refused it, and a re-run read the same payload. D23 (v2.0.0): the gates read the same
live PR as the report's context, so a re-run after main moved judges the new base."""
from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import inspection_summary
from scripts.pr_event import live_pr as current_pr, main as write_event

REPO_ROOT = Path(__file__).resolve().parent.parent

PAYLOAD = {"number": 20, "head": {"sha": "h1"}, "base": {"sha": "72a5bf1"}, "title": "t"}
ENV = {"GITHUB_REPOSITORY": "o/city", "GITHUB_TOKEN": "tok"}


class TestCurrentPr(unittest.TestCase):
    def test_one_file_feeds_the_gates_and_the_context(self):
        with tempfile.TemporaryDirectory() as tmp:
            payload = Path(tmp) / "event.json"
            payload.write_text(json.dumps({"action": "synchronize", "pull_request": PAYLOAD}))
            live = {**PAYLOAD, "base": {"sha": "c8f1285"}, "title": "edited"}
            self.assertEqual(write_event([str(payload)], {**ENV, "RUNNER_TEMP": tmp}, fetch=lambda url: live), 0)
            event = json.loads((Path(tmp) / "citygml" / "event.json").read_text())   # in the run folder (U3)
        self.assertEqual((event["action"], event["pull_request"]), ("synchronize", live))
        # every step of the analysis reads that file, not the payload (D23)
        driver = (REPO_ROOT / "ci" / "pr_analysis_main.sh").read_text(encoding="utf-8")
        self.assertIn('EVENT="$("$PY" "$TOOLS_DIR/scripts/pr_event.py" "${GITHUB_EVENT_PATH:?}")"', driver)
        self.assertLess(driver.index("scripts/pr_event.py"), driver.index("BASE_SHA="))
        for later in ("topology_gate.sh", "inspection_summary.sh"):
            text = (REPO_ROOT / "ci" / later).read_text(encoding="utf-8")
            self.assertIn("${CITYGML_EVENT:-", text, later)
        for script in sorted((REPO_ROOT / "ci").glob("*.sh")):
            text = script.read_text(encoding="utf-8")
            reads = text.count("GITHUB_EVENT_PATH") - text.count("${CITYGML_EVENT:-") - text.count("scripts/pr_event.py")
            self.assertLessEqual(reads, 0, script.name)   # no step reads the payload on its own

    def test_the_live_base_while_the_head_is_the_analysed_one(self):
        urls = []
        live = {**PAYLOAD, "base": {"sha": "c8f1285"}}
        got = current_pr(PAYLOAD, ENV, fetch=lambda url: urls.append(url) or live)
        self.assertEqual(got["base"]["sha"], "c8f1285")
        self.assertEqual(urls, ["https://api.github.com/repos/o/city/pulls/20"])

    def test_a_newer_head_keeps_the_payload(self):
        # the run analysed h1; a report for h2 would claim a commit nobody inspected
        got = current_pr(PAYLOAD, ENV, fetch=lambda url: {**PAYLOAD, "head": {"sha": "h2"}, "base": {"sha": "x"}})
        self.assertIs(got, PAYLOAD)

    def test_the_payload_when_github_cannot_be_read(self):
        def fail(url):
            raise OSError("offline")
        self.assertIs(current_pr(PAYLOAD, ENV, fetch=fail), PAYLOAD)
        self.assertIs(current_pr(PAYLOAD, {}, fetch=lambda url: self.fail("no repository, no call")), PAYLOAD)


class NoTextOffersWhatIsNotThere(unittest.TestCase):
    """#115: nothing is re-run on request and there is no review screen; the texts reach the city's own pull requests."""

    def test_no_text_names_a_rerun_a_retry_or_a_review_screen(self):
        import re
        from pathlib import Path
        root = Path(__file__).resolve().parents[1]
        texts = [(root / "scripts/inspection_summary.py").read_text(encoding="utf-8")]
        texts += [p.read_text(encoding="utf-8") for p in (root / "tools/i18n/catalogs/ci").glob("*.json")]
        for text in texts:
            self.assertIsNone(re.search(r"re-run|review screen|Retry the failed|Review-Bildschirm", text, re.I))


CATALOGS = REPO_ROOT / "tools/i18n/catalogs/ci"


def catalog(lang: str) -> dict:
    return json.loads((CATALOGS / f"{lang}.json").read_text(encoding="utf-8"))


def city(folder: str, lang: str) -> Path:
    """A city folder that declares its language."""
    (Path(folder) / "4dcitygml.json").write_text(json.dumps({"lang": lang}), encoding="utf-8")
    return Path(folder)


class TheCatalogsAreTheOneHomeOfTheTexts(unittest.TestCase):
    """English is read from ci/en.json as the other languages are read from theirs: the script holds no text."""

    def test_an_english_city_gets_the_footnote_of_the_catalog(self):
        with tempfile.TemporaryDirectory() as tmp:
            comment = inspection_summary.inspection_comment([], inspection_summary.ci_texts(city(tmp, "en")))
        self.assertIn("<sub>" + catalog("en")["ci.inspection_footnote"] + "</sub>", comment,
                      "an English city's check table does not end with the footnote of ci/en.json")

    def test_a_failed_check_ends_with_the_catalogs_words_on_sending_again(self):
        failed = [{"key": "schema", "label": "x", "status": "fail"}]
        with tempfile.TemporaryDirectory() as tmp:
            comment = inspection_summary.resubmission_comment(failed, Path(tmp), inspection_summary.ci_texts(city(tmp, "en")))
        self.assertEqual(comment.splitlines()[-1], catalog("en")["ci.resubmit_outro"],
                         "the comment on a failed check does not end with ci.resubmit_outro of ci/en.json")

    def test_the_comment_speaks_of_a_pull_request_and_never_of_sending_a_proposal(self):
        # the analysis runs for a pull request opened by hand and for no other: a proposal is judged on its issue, not here
        rows = lambda status: [{"key": "schema", "label": "x", "status": status}]      # noqa: E731
        with tempfile.TemporaryDirectory() as tmp:
            T = inspection_summary.ci_texts(city(tmp, "en"))
            failed = inspection_summary.resubmission_comment(rows("fail"), Path(tmp), T)
            unfinished = inspection_summary.resubmission_comment(rows("pending"), Path(tmp), T)
        self.assertEqual(failed.splitlines()[-1], "Put these right in the pull request and push again.",
                         "the comment on a failed check does not end with the sentence for a pull request")
        self.assertIn("Some checks did not finish; nothing is decided on the data. Run the checks again.", unfinished.splitlines(),
                      "the comment on unfinished checks does not hold the sentence for a pull request")

    def test_the_script_writes_no_text_beside_a_key(self):
        source = (REPO_ROOT / "scripts/inspection_summary.py").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r'\bT\(\s*"ci\.[a-z_]+"\s*,', source), [],
                         "scripts/inspection_summary.py carries a text of its own beside a catalog key")

    def test_every_key_the_script_reads_is_in_the_english_catalog(self):
        source = (REPO_ROOT / "scripts/inspection_summary.py").read_text(encoding="utf-8")
        missing = sorted(set(re.findall(r'\bT\(\s*"(ci\.[a-z_]+)"', source)) - set(catalog("en")))
        self.assertEqual(missing, [], "keys scripts/inspection_summary.py reads that ci/en.json does not have")

    def test_a_language_whose_catalog_cannot_be_read_gets_english(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "ci").mkdir()
            (Path(tmp) / "ci" / "en.json").write_text('{"ci.label_pass": "Pass"}', encoding="utf-8")
            (Path(tmp) / "ci" / "ja.json").write_text("{not json", encoding="utf-8")
            with patch.object(inspection_summary.i18n_loader, "CATALOG_DIR", Path(tmp)):
                T = inspection_summary.ci_texts(city(tmp, "ja"))
        self.assertEqual(T("ci.label_pass"), "Pass", "a broken ja catalog did not leave the English text")

    def test_no_catalog_at_all_shows_the_key_and_stops_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(inspection_summary.i18n_loader, "CATALOG_DIR", Path(tmp) / "none"):
                T = inspection_summary.ci_texts(city(tmp, "en"))
        self.assertEqual(T("ci.label_pass"), "ci.label_pass", "without a catalog the key itself is not what is shown")


if __name__ == "__main__":
    unittest.main()
