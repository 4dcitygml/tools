#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The published exchange contract (docs/exchange-contract.md) stays in sync
with the code that enforces it, and the Created-By client-identification
trailer behaves as specified (emitted by our editors, ignored by the gates)."""
from __future__ import annotations

import re
import sys
import tempfile
import unittest
from pathlib import Path

from scripts.building_identity import trailers as parse_trailers
from tests.support import KIT, REPO_ROOT, load_app, on_path

attr = load_app("attr_app", "tools/attr_editor/app.py")

DOC = (REPO_ROOT / "docs" / "exchange-contract.md").read_text(encoding="utf-8")


class TestCreatedByTrailer(unittest.TestCase):
    def test_the_running_hub_version(self):
        # maintainer decision 8: the running hub's version; a city carries no install/ (A11), so the
        # earlier source never gave one
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(attr.runtime, "running_hub_tag", return_value=None):   # a tools checkout
                self.assertEqual(attr.created_by_trailer(root, "citygml-attr-editor"), "Created-By: citygml-attr-editor")
            with patch.object(attr.runtime, "running_hub_tag", return_value="hub-v1.5.0"):
                self.assertEqual(attr.created_by_trailer(root, "citygml-attr-editor"),
                                 "Created-By: citygml-attr-editor/1.5.0")

    def test_commit_gate_ignores_created_by(self):
        # Part B says Created-By is convention, not enforcement: the commit
        # scope gate must keep parsing identity trailers and skip Created-By.
        message = ("Update attributes (Usage): 401 → 402\n\n"
                   "Building: 13101-bldg-1\n"
                   "Created-By: some-third-party-tool/9.9 (mail@example.com)\n")
        trailers = parse_trailers(message)
        self.assertEqual(trailers.get("Building"), ["13101-bldg-1"])
        self.assertNotIn("Created-By", trailers)


class TestContractDocMatchesCode(unittest.TestCase):
    """Light doc↔code sync pins: if an enforced literal changes, the published
    contract must be updated in the same change."""

    def test_version_and_rfc2119(self):
        self.assertIn("Exchange Contract v5.4.0", DOC)   # current version (title)
        self.assertIn("(this is v5.4.0;", DOC)
        for published in ("v5.4.0", "v5.3.0", "v5.2.0", "v5.1.0", "v5.0.0", "v4.0.0", "v3.1.0", "v3.0.0", "v2.1.0", "v2.0.0"):   # the changelog keeps every published version
            self.assertIn(f"**{published}**", DOC)

    def test_city_repository_scope_a11(self):
        # A11 mirrors scripts/repo_scope.py: the accepted categories, the pin rule, the label.
        from scripts import repo_scope as rs
        for token in ("### A11.", "`data_dirs`", "`provenance/`", "`.github/CODEOWNERS`", "the `tools` key of `4dcitygml.json`",
                      "`tools-v*`", "`tooling`", "`install/**`", "`tools/**`"):
            self.assertIn(token, DOC, token)
        for suffix in (".py", ".sh", ".command", ".ps1", ".bat", ".js"):
            self.assertIn(suffix, rs.CODE_SUFFIXES)
        self.assertEqual(rs.TOOLING_LABEL, "tooling")
        self.assertIn("RFC 2119", DOC)

    def test_contract_is_the_authority(self):
        # v3.0.0: the document outranks every tool, and the official tools are reference clients only.
        self.assertIn("highest authority", DOC)
        self.assertIn("reference clients", DOC)
        self.assertIn("re-implement a gate", DOC)
        self.assertIn("MUST show every open PR", DOC)
        self.assertNotIn("classification", DOC[:DOC.index("## Contract changelog")].replace("nothing has to be classified", ""))

    def test_trailers_read_by_the_scope_gate_are_all_documented(self):
        # Every trailer the commit scope gate parses must appear in the contract, and vice versa (A2).
        from scripts.building_identity import TRAILER_KEYS as names
        for name in names:
            self.assertIn(f"`{name}:`", DOC, name)
        self.assertIn("`Scope-Municipality:`", DOC)

    def test_reinspection_request_is_withdrawn(self):
        # A8: no marker, no authorization rule: nothing in the code reads a request (pr-recheck.yml is gone)
        a8 = DOC[DOC.index("### A8."):DOC.index("### A9.")]
        self.assertIn("Withdrawn.", a8)
        for token in ("citygml-ci-retry-request", "citygml-retry-workflow", "`OWNER`"):
            self.assertNotIn(token, a8)

    def test_labels_and_markers(self):
        for label in ("`texture-override`", "`identity-review`", "`tooling`"):
            self.assertIn(label, DOC)
        for marker in ("citygml-automatic-inspection", "citygml-change-summary",
                       "citygml-auto-resubmission",
                       "citygml-commit-scope", "citygml-reviewability-lint", "citygml-quality-lint"):
            self.assertIn(f"<!-- {marker} -->", DOC, marker)

    def test_bulk_submission_clause(self):
        # A7 (v2.1.0): bulk submissions carry a provenance manifest and are verified by reproduction.
        for token in ("### A7.", "Provenance-Manifest:", "bulk-manifest.schema.json",
                      "bulk-submission-provenance.md", "identity-baseline", "identity-correction",
                      "Building-ID-From:", "Building-ID-To:", "Identity-Evidence:"):
            self.assertIn(token, DOC, token)
        self.assertTrue((REPO_ROOT / "docs" / "bulk-submission-provenance.md").is_file())
        self.assertTrue((REPO_ROOT / "schemas" / "provenance" / "bulk-manifest.schema.json").is_file())

    def test_reason_contract(self):
        from scripts import pr_markers
        self.assertIn(pr_markers.SECTION_REASON, DOC)      # the anchor is the one thing of A1 the code still holds

    def test_the_one_merge_a2_accepts_is_the_gates(self):
        # T24: the one merge the gate accepts (two parents, one in the base's history, an empty remerge diff); the
        # gate and A2 name the same test, and no mechanism of GitHub's pull request page stands in the contract
        gate = (REPO_ROOT / "scripts" / "commit_building_scope.py").read_text(encoding="utf-8")
        for token in ('"--remerge-diff"', '"--is-ancestor"', "len(parents) != 2"):
            self.assertIn(token, gate)
        self.assertIn("`git show --remerge-diff`", DOC)
        for gone in ("Update branch", "behind_by"):
            self.assertNotIn(gone, DOC[:DOC.index("## Contract changelog")])

    def test_trailer_names(self):
        for trailer in ("Building:", "Building-Added:", "Building-Deleted:",
                        "Change-Type:", "Created-By:"):
            self.assertIn(trailer, DOC)
        for change_type in ("lifecycle", "layout", "source-baseline", "scope-extract"):
            self.assertIn(change_type, DOC)

    def test_inspection_keys(self):
        for key in ("reason", "commit-scope", "scope-reproducibility", "reproduction",
                    "file-scope", "schema", "minimal-diff", "texture", "structure",
                    "code-list", "plausibility", "topology", "model"):
            self.assertIn(f"`{key}`", DOC)


def ticks(text: str) -> "list[str]":
    """The `code` spans of a piece of the contract, in order."""
    import re
    return re.findall(r"`([^`]+)`", text)


def between(start: str, end: str) -> str:
    i = DOC.index(start)
    return DOC[i + len(start):DOC.index(end, i)]


class TestContractTablesFollowTheCode(unittest.TestCase):
    """Maintainer decision 9 (2026-10-01): the code is the master of every list the contract
    restates; these tests keep the two equal in both directions (no generated tables)."""

    def test_a2_change_types(self):
        from scripts.commit_building_scope import ACCEPTED_CHANGE_TYPES
        listed = set(ticks(between("The accepted values are exactly:", "Any other value")))
        self.assertEqual(listed, set(ACCEPTED_CHANGE_TYPES))

    def test_a2_trailers_the_gate_reads(self):
        from scripts.building_identity import TRAILER_KEYS as names
        listed = [t.rstrip(":") for t in ticks(between("The complete list of trailers the commit scope gate reads:",
                                                       "`Identity-Evidence:` is read"))]
        self.assertEqual(sorted(listed), sorted(names))

    def test_a6_rows_severity_and_statuses(self):
        from scripts import gate_result as g
        self.assertEqual(ticks(between("one row per check, in this order:", "(`reproduction` =")),
                         [r.key for r in g.ROWS])
        self.assertEqual(set(ticks(between("Four rows are advisory:", "(a 3D preview"))) - {"warn", "fail"},
                         {r.key for r in g.ROWS if r.severity == g.ADVISORY})
        table = [line for line in between("| Status | Sign | Meaning | Blocks |", "Four rows").splitlines()
                 if line.startswith("| `")]
        self.assertEqual([ticks(line)[0] for line in table], list(g.STATUSES))
        self.assertEqual({ticks(line)[0] for line in table if line.rstrip(" |").endswith("yes")}, set(g.BLOCKS))

    def test_a9_labels(self):
        from scripts import pr_markers, repo_scope
        table = between("| Label | Effect |", "No other label")
        self.assertEqual([ticks(line)[0] for line in table.splitlines() if line.startswith("| `")],
                         list(pr_markers.LABELS))
        self.assertEqual(repo_scope.TOOLING_LABEL, pr_markers.TOOLING_LABEL)
        master = load_app("contract_master", "tools/hub/operator_explanation.py")   # the tuple's owner: the contract master
        self.assertEqual(master.LABELS, pr_markers.LABELS)
        owner = (REPO_ROOT / "scripts" / "judge_change.py").read_text(encoding="utf-8")   # how the analysis judges (#106)
        for name in ("TEXTURE_OVERRIDE_LABEL", "IDENTITY_REVIEW_LABEL"):
            self.assertIn(f"pr_markers.{name} in self.labels", owner)

    def test_a10_markers_both_ways(self):
        import re
        from scripts import pr_markers
        table = between("| Marker | Meaning |", "A pull request made for a proposal is never updated")
        listed = set(re.findall(r"<!-- [a-z0-9-]+(?::[^>]*)? -->", table))
        self.assertEqual(listed, set(pr_markers.COMMENT_MARKERS))


on_path("kit")      # the kit's packages are top-level names (interfaces, issue_stage, shared)

# A12's tables: the block between `<!-- from MODULE: NAME -->` and `<!-- end -->` is the table NAME of MODULE's
# tables(), as the kit's definition writes it; the definition owns it, the contract never holds a copy of its own.
KIT_TABLES = {("handover_issue", "entries"), ("handover_issue", "limits"), ("handover_issue", "kinds"),
              ("handover_run", "outcomes"), ("issue_publishable", "refusals"),
              ("handover_reply", "decisions"), ("handover_reply", "reasons"), ("handover_pull_request", "fair-copy"),
              *(("handover_app", name) for name in ("send", "proposal", "status", "sent", "state", "error", "errors", "statuses"))}
_KIT_BLOCK = re.compile(r"(<!-- from ([a-z_]+): ([a-z-]+) -->\n).*?(<!-- end -->)", re.S)


def kit_definitions() -> dict:
    from interfaces import handover_app, handover_issue, handover_pull_request, handover_reply, handover_run
    from issue_stage import issue_publishable
    return {m.__name__.split(".")[-1]: m for m in (handover_app, handover_issue, handover_reply, handover_pull_request,
                                                    handover_run, issue_publishable)}


def kit_table(module: str, name: str) -> str:
    """A table of a kit definition as Markdown: (column heads, rows) or (column heads, rows, a sentence before it)."""
    heads, rows, *lead = kit_definitions()[module].tables()[name]
    lines = [lead[0], ""] if lead else []
    return "\n".join(lines + ["| " + " | ".join(heads) + " |", "|" + "---|" * len(heads)]
                     + ["| " + " | ".join(str(cell) for cell in row) + " |" for row in rows])


def kit_written(text: str) -> str:
    """`text` with every A12 block as the kit's definitions say it now."""
    return _KIT_BLOCK.sub(lambda m: m.group(1) + kit_table(m.group(2), m.group(3)) + "\n" + m.group(4), text)


class TestA12TablesAreTheKits(unittest.TestCase):
    """A12 (v5.0.0): the names and limits of a proposal sent as an issue have one owner, the kit's
    definitions (kit/interfaces/, kit/issue_stage/issue_publishable.py). The contract's tables are
    written from them (`python3 tests/test_exchange_contract.py --write-kit-tables`) and this test
    fails when one differs; the few facts A12 states in its sentences are held to their owners."""

    def test_the_tables_are_the_definitions(self):
        blocks = set(re.findall(r"<!-- from ([a-z_]+): ([a-z-]+) -->", DOC))
        self.assertEqual(blocks, KIT_TABLES)
        self.assertEqual(kit_written(DOC), DOC, "a table of A12 differs from the kit: run this file with --write-kit-tables")

    def test_the_facts_in_sentences_are_their_owners(self):
        from interfaces import handover_app, handover_issue, handover_pull_request, handover_reply, handover_run
        from issue_stage import issue_intake, issue_publishable
        from scripts import building_identity, city_declaration, pr_markers
        from shared.gh_client import MAIL_WAIT
        a12 = " ".join(between("### A12.", "## Part B").split())      # sentences, whatever their line breaks
        self.assertIn(f"Wait at least {MAIL_WAIT} seconds (the kit waits {MAIL_WAIT})", a12)
        self.assertIn("`" + handover_issue.STUB.format(part="i", parts="n") + "`", a12)
        self.assertIn(f"`<id>+<login>{issue_publishable.NOREPLY}`", a12)
        self.assertIn(f"`{handover_pull_request.PREFIX}<issue>-<commit>`", DOC)
        self.assertIn(", ".join(f"`{name}`" for name in handover_reply.OF_THE_CITY[:-1]) + f" or `{handover_reply.OF_THE_CITY[-1]}`", a12)
        self.assertIn(f"`{handover_reply.RETURNED}`", a12)
        self.assertIn(f"`{handover_reply.CLOSED}`", a12)
        self.assertEqual(handover_run.LATE, 2 * 3600)                              # "two hours": the time after which unfinished is stalled
        self.assertIn("two hours", a12)
        self.assertIn("2 when the city does not say", a12)
        self.assertEqual(issue_intake.NEEDED, 2)
        self.assertEqual(handover_run.OUTCOMES.keys(), {"success", "failure", "error"})
        states = between("| Status | What GitHub holds |", "\n\n")
        self.assertEqual([ticks(line)[0] for line in states.splitlines() if line.startswith("| `")], list(handover_app.STATUSES))
        self.assertIn(f"`hub-v{city_declaration.ISSUES_FROM}.0.0`", between("### A11.", "### A12."))
        # the one check of a proposal's pull request is named as the kit names it, and the trailer as the editors write it
        self.assertIn(f"`{handover_pull_request.CHECK}`", between("### A10.", "### A11."))
        self.assertEqual(handover_issue.RIGHTS_TRAILER, building_identity.rights_text_trailer("2026-11-29").split(":")[0])
        self.assertIn(handover_issue.REASON_ANCHOR, DOC)
        self.assertEqual(handover_issue.REASON_ANCHOR, pr_markers.SECTION_REASON)

    def test_the_reason_rule_is_the_codes(self):
        # A1: the section is found by the exact string and holds something once comments are out; nothing else is judged
        from scripts import pr_reason
        self.assertTrue(pr_reason.acceptable("## Why <!--sec:reason-->\n\nx"))
        self.assertFalse(pr_reason.acceptable("## Why <!--sec:reason-->\n\n<!-- note -->\n"))
        self.assertFalse(pr_reason.acceptable("## Summary of changes\n\nA long reason that has no anchor."))
        self.assertTrue(pr_reason.acceptable("## Why <!--sec:reason-->\n\nTODO"))

    def test_the_bounds_and_the_rules_of_a_commit_are_the_machines(self):
        # A12, the commit: the numbers in the sentences are the constants of the machine's judging
        from interfaces import handover_pull_request as pr
        from issue_stage import issue_publishable as ip
        commit = " ".join(between("**The commit.**", "**The text of a proposal.**").split())
        self.assertIn(f"at most {ip.MAX_FILES} changed files", commit)
        self.assertIn(f"no image above {ip.MAX_IMAGE // 2**20} MB and no data file above {ip.MAX_DATA // 2**20} MB", commit)
        self.assertIn(f"together at most {ip.MAX_TOTAL // 2**20} MB", commit)
        self.assertIn(f"commit object at most {ip.MAX_COMMIT // 2**10} KiB", commit)
        self.assertIn("1 to 60 characters", commit)
        self.assertTrue(ip._PLAIN_NAME.fullmatch("a" * 60) and not ip._PLAIN_NAME.fullmatch("a" * 61))
        for name in ("message-closes", "message-mention", "message-look", "message-nul", "message-text", "co-author", "signature", "other-header"):
            self.assertIn(name, ip.REFUSALS)
            self.assertIn(f"`{name}`", DOC)
        self.assertTrue(pr.closes_an_issue("fixes #12") and pr.mentions("cc @someone") and pr.claims_a_look("Reviewed-by: x"))
        self.assertTrue(ip.plain_path("a/b c.gml") and not ip.plain_path(".git/x") and not ip.plain_path("a//b"))
        # a proposal names no Change-Type: the commit-scope row refuses one (scripts/judge_change.py, OWN_WORK)
        judge = (REPO_ROOT / "scripts" / "judge_change.py").read_text(encoding="utf-8")
        self.assertIn("OWN_WORK.format(kinds", judge)

    def test_the_words_an_ok_holds_and_who_counts(self):
        # A12: the digest an OK names, who counts, and the limits one load of an issue may spend
        import hashlib
        import json
        from interfaces import handover_reply
        from issue_stage import issue_intake
        self.assertEqual(handover_reply.words_digest("c" * 40, "Título", "text"),
                         hashlib.sha256(json.dumps(["c" * 40, "Título", "text"], ensure_ascii=False).encode("utf-8")).hexdigest()[:40])
        a12 = " ".join(between("### A12.", "## Part B").split())
        self.assertIn("`json.dumps([id, title, text], ensure_ascii=False)`", a12)
        self.assertIn(f"more than {issue_intake.EDIT_REQUESTS} further requests", a12)
        self.assertIn(f"more than {issue_intake.PERMISSION_READS} accounts", a12)
        self.assertIn(f"more than {issue_intake.COMMENTS:,} comments", a12)      # past either the conversation is not read: no OK is counted
        import inspect
        from shared import gh_client
        self.assertIn('("admin", "write")', inspect.getsource(gh_client.of_the_city))     # `maintain` is GitHub's `write` in this answer

    def test_the_run_and_its_findings(self):
        # A12, the run: what its text holds and how it is cut; the workflow's start and its three jobs
        from interfaces import handover_run
        a12 = " ".join(between("**The run on the issue.**", "**What the city does.**").split())
        self.assertIn(f"at most {handover_run.LINE} characters", a12)
        self.assertIn(f"at most {handover_run.MAX_LINES} lines", a12)
        self.assertIn(handover_run.FOUND, a12)
        self.assertIn(handover_run.NOTED, a12)
        self.assertIn(handover_run.MORE.format(more="n"), a12)
        self.assertIn(handover_run.NOT_SHOWN, a12)
        workflow = (KIT / "workflow" / "proposal-checks.yml").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"^  (read|judge|write):$", workflow, re.M), ["read", "judge", "write"])
        self.assertEqual(re.findall(r"types: \[(\w+)\]", workflow), ["edited", "edited"])      # nothing else starts a run
        # "all three work on the commit of main that read named": the two later jobs check out read's base, not the branch
        refs = [ref for ref in re.findall(r"^ +ref: \$\{\{ (\S+) \}\}$", workflow, re.M) if not ref.startswith("env.")]      # the city's checkouts, a job each
        self.assertEqual(refs, ["github.event.repository.default_branch", "needs.read.outputs.base", "needs.read.outputs.base"])
        self.assertIn("All three work on the commit of `main` that `read` named", a12)
        self.assertEqual(handover_run.read("<!-- result v2 success x y -->")["outcome"], "error")    # a mark this reader cannot read is no pass

    def test_a_send_is_one_act_and_the_kits(self):
        # A12, a send and sending again: one request, one reply, one error for a send that broke; what an earlier
        # contract said of a send that follows another (its fields, its error, its state) is in no sentence
        from interfaces import handover_app
        self.assertEqual([name for name, *_ in handover_app.MESSAGES["send"][2]], ["op", "id", "repository", "proposal"])
        self.assertEqual([name for name, *_ in handover_app.MESSAGES["sent"][2]], ["kind", "id", "receipt", "commit"])
        self.assertEqual(set(handover_app.ERRORS), {handover_app.INVALID, handover_app.REFUSED, handover_app.GITHUB})
        self.assertNotIn("sending", handover_app.STATUSES)
        a12 = " ".join(between("**A send, and sending again.**", "**The state of a proposal.**").split())
        self.assertIn("The reply is one, `sent`", a12)
        self.assertIn(f"ends in the error `{handover_app.GITHUB}`", a12)
        sentences = _KIT_BLOCK.sub("", DOC[DOC.index("### A12."):DOC.index("## Part B")])      # A12 without the tables the kit owns
        for gone in ("earlier_receipt", "earlier_time", "outcome-unknown", "not_closed", "`sending`", "`progress`"):
            self.assertNotIn(gone, sentences, gone)

    def test_the_rows_only_the_pull_request_runs(self):
        # #106: scripts/judge_change.py owns which rows judge a proposal on a person's computer; A6 names the others
        from scripts import gate_result, judge_change
        only_there = [row.key for row in gate_result.ROWS if row.key not in judge_change.JUDGED]
        named = between("**Before sending.**", "This keeps the loop short")
        self.assertEqual(sorted(key for key in ticks(named) if key in {r.key for r in gate_result.ROWS} - {"schema"}), sorted(only_there))
        self.assertIn("the XSD part of `schema`", " ".join(named.split()))


if __name__ == "__main__":
    if sys.argv[1:] == ["--write-kit-tables"]:      # rewrite A12's tables from the kit's definitions, all of it at once
        path = REPO_ROOT / "docs" / "exchange-contract.md"
        path.write_text(kit_written(path.read_text(encoding="utf-8")), encoding="utf-8")
        sys.exit(0)
    unittest.main()
