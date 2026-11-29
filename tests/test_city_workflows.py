# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Contract between tools/ci and the thin wrapper workflows shipped in city-template
(mirrored into sample cities when they adopt that tools version).

Runs only when the sibling repositories are checked out next to tools/ (the
public layout: <root>/tools, <root>/city-template, <root>/sample-*-station).
"""
from __future__ import annotations

import importlib.util
import json
import re
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from tests import city_checkouts

REPO_ROOT = Path(__file__).resolve().parents[1]
ROOT = REPO_ROOT.parent
SIBLING_SUFFIX = REPO_ROOT.name.removeprefix("tools")   # sibling checkouts share this checkout's suffix
TEMPLATE = ROOT / ("city-template" + SIBLING_SUFFIX)
SAMPLES = sorted(ROOT.glob("sample-*-station" + SIBLING_SUFFIX))
for _folder in (REPO_ROOT / "kit", REPO_ROOT / "kit" / "tests"):      # the kit's rules and its in-memory GitHub, as tests/test_intake.py reads them
    if str(_folder) not in sys.path:
        sys.path.insert(0, str(_folder))


@city_checkouts.skip_unless(TEMPLATE.is_dir() and bool(SAMPLES), "sibling city repositories not checked out")
class CityWorkflowContractTest(unittest.TestCase):
    def _wf(self, repo: Path, name: str) -> str:
        return (repo / ".github" / "workflows" / name).read_text(encoding="utf-8")

    def test_tools_repository_defaults_to_4dcitygml_for_federated_city_repos(self) -> None:
        """A city repository hosted outside the 4dcitygml organization (a
        municipality's own org) must still fetch the shared CI logic; deriving the
        owner from the city repository would point at a non-existent <org>/tools."""
        wf = self._wf(TEMPLATE, "pr-analysis.yml")
        self.assertNotIn("github.repository_owner", wf)
        self.assertIn("CITYGML_TOOLS_REPO: ${{ vars.CITYGML_TOOLS_REPO || '4dcitygml/tools' }}", wf)

    def test_posting_workflow_writes_the_report_into_the_check_and_no_comment(self) -> None:
        # The posting logic is one script the thin workflow calls; it knows its files by name, writes no comment
        # and shortens each per-check text to its share of the check's room (the contract master owns the limit).
        wf = self._wf(TEMPLATE, "pr-comment.yml")
        self.assertIn("python .github/scripts/post_comments.py", wf)
        import importlib.util, sys
        from unittest.mock import patch
        scripts = TEMPLATE / ".github" / "scripts"
        spec = importlib.util.spec_from_file_location("post_comments", scripts / "post_comments.py")
        post = importlib.util.module_from_spec(spec)
        with patch.object(sys, "path", [str(scripts), *sys.path]):   # it imports its siblings by name
            spec.loader.exec_module(post)
        for gone in ("MARKERS", "COMMENT_LIMIT", "TRUNCATED", "truncated", "post"):
            self.assertFalse(hasattr(post, gone), gone)
        self.assertEqual(post.ARTIFACT_LIMIT, 4194304)       # absurd sizes are still rejected
        source = (scripts / "post_comments.py").read_text(encoding="utf-8") + (scripts / "github_api.py").read_text(encoding="utf-8")
        self.assertNotIn("upsert_comment", source)
        self.assertNotIn("/comments", source)
        # S4: the token holds what the scripts use and no more: the only writes are the check
        written = [call for call in re.findall(r'checked\(f?"([^"]+)"(?:, "(POST|PATCH|PUT|DELETE)")?', source) if call[1]]
        self.assertEqual(sorted(path.split("/", 3)[3].split("/")[0] + ":" + method for path, method in written), ["check-runs:PATCH", "check-runs:PATCH", "check-runs:POST"])
        granted = re.findall(r"^  ([a-z-]+): (read|write)\b", wf.split("\npermissions:\n", 1)[1].split("\n\n", 1)[0], re.M)
        # actions: read is what lets the poster download the ANALYSIS run's artifact (another run's); without it the download is refused
        self.assertEqual(granted, [("contents", "read"), ("pull-requests", "read"), ("checks", "write"), ("actions", "read")])
        for city in SAMPLES:
            self.assertEqual((city / ".github" / "scripts" / "post_comments.py").read_bytes(),
                             (scripts / "post_comments.py").read_bytes(), city.name)

    def _template_script(self, folder: str, name: str):
        """A script of the template, read as the workflow reads it: its siblings by name, the tools' kit at CITYGML_TOOLS_DIR."""
        scripts = TEMPLATE / ".github" / folder
        spec = importlib.util.spec_from_file_location(name, scripts / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        kit = REPO_ROOT / "kit"
        with patch.object(sys, "path", [str(scripts), str(scripts.parent / "scripts"), str(kit), str(kit / "tests"), *sys.path]), \
                patch.dict(os.environ, {"CITYGML_TOOLS_DIR": str(REPO_ROOT)}):
            spec.loader.exec_module(module)
        return module

    def test_a_pull_request_made_for_a_proposal_has_one_check(self) -> None:
        # The check is the kit's rule (fair_copy) read through the run's result on the issue; the workflows that
        # start and skip things name the branches by the same prefix the kit makes them with.
        from interfaces import handover_pull_request as proposal
        for name, expected in (("pr-analysis.yml", "pull_request.head.ref, '"), ("pr-comment.yml", "workflow_run.head_branch, '")):
            self.assertIn(f"startsWith(github.event.{expected}{proposal.PREFIX}')", self._wf(TEMPLATE, name), name)
        self.assertNotIn("pr-recheck.yml", {path.name for path in (TEMPLATE / ".github" / "workflows").iterdir()})
        from intake_world import REPO, Intake
        from test_handover import blob, commit_id
        copy = self._template_script("scripts", "proposal_copy")
        w = Intake(run=True)
        number = w.post(w.ann, blob(4000))
        head = commit_id(blob(4000))
        branch = proposal.branch(number, head)

        def pull(ref=branch, sha=head, repo=REPO):
            return {"head": {"ref": ref, "sha": sha, "repo": {"full_name": repo}}}
        with patch.dict(os.environ, {"GITHUB_TOKEN": "x"}), patch.object(copy, "GitHub", lambda token, pause=0: w.admin):
            passed = copy.verdict(REPO, pull())
            self.assertEqual((passed["conclusion"], passed["reason"]), ("success", "current"))
            self.assertEqual(json.loads(passed["text"]), {"version": 2, "reason": "current", "report": None})
            self.assertIn(copy.PASSED, passed["summary"])
            other = "c" * 40
            for why, got in (("added commit", copy.verdict(REPO, pull(sha=other))),                       # not the commit the branch names
                             ("another commit", copy.verdict(REPO, pull(ref=proposal.branch(number, other), sha=other))),   # not the one the run judged
                             ("no issue", copy.verdict(REPO, pull(ref="intake/x")))):
                self.assertEqual((got["conclusion"], got["reason"]), ("failure", "not-the-fair-copy"), why)
            self.assertEqual(copy.verdict(REPO, pull(ref="intake/x"))["summary"].split("\n")[0], copy.NO_ISSUE)
            # the city's own pull request, opened by hand, or from a fork: no verdict here (it keeps its analysis)
            self.assertIsNone(copy.verdict(REPO, pull(ref="docs/fix")))
            self.assertIsNone(copy.verdict(REPO, pull(repo="someone/fork")))
            # a proposal whose run found a defect did not pass: its pull request is not the fair copy
            failing = Intake(run=True)
            failing.checks = lambda *_handed: [("CityGML format", True, ["data/t.gml: not well-formed"])]
            bad = failing.post(failing.ann, blob(4000))
            with patch.object(copy, "GitHub", lambda token, pause=0: failing.admin):
                self.assertEqual(copy.verdict(REPO, pull(ref=proposal.branch(bad, head)))["conclusion"], "failure")

    def test_the_practice_reset_notes_the_issue_of_a_proposal_it_closes(self) -> None:
        from interfaces import handover_pull_request as proposal
        reset = self._template_script("practice", "practice_reset")
        head = "0123456789abcdef0123456789abcdef01234567"
        for ref in (proposal.branch(12, head), proposal.branch(7, head), "intake/12", "intake/x-" + head[:10], "intake/12-" + head[:9],
                    proposal.branch(12, head) + "-more", "x/" + proposal.branch(12, head), "docs/fix"):
            made = reset.PROPOSAL.fullmatch(ref)
            self.assertEqual(int(made.group(1)) if made else None, proposal.issue_of(ref, False), ref)   # the same branches, the same issue
        self.assertEqual((reset.CLOSES.pattern, reset.CLOSES.flags), (proposal.CLOSES_RE.pattern, proposal.CLOSES_RE.flags))   # the same closing line
        closing = lambda number: f"Closes #{number}\n\nThe proposer's text.\n"
        pulls = [{"number": 31, "body": closing(12), "head": {"ref": proposal.branch(12, head), "repo": {"full_name": "o/r"}}},
                 {"number": 32, "body": closing(13), "head": {"ref": proposal.branch(13, head), "repo": {"full_name": "fork/r"}}},
                 {"number": 33, "body": None, "head": {"ref": "docs/fix", "repo": {"full_name": "o/r"}}},
                 {"number": 34, "body": closing(14), "head": {"ref": proposal.branch(14, head), "repo": {"full_name": "o/r"}}},
                 {"number": 35, "body": "no closing line", "head": {"ref": proposal.branch(15, head), "repo": {"full_name": "o/r"}}},     # the branch alone names no issue
                 {"number": 36, "body": closing(99), "head": {"ref": proposal.branch(16, head), "repo": {"full_name": "o/r"}}}]            # another issue than the line
        files = {31: ["data/a.gml"], 32: ["data/b.gml"], 33: ["data/c.gml"], 34: ["README.md"], 35: ["data/d.gml"], 36: ["data/e.gml"]}
        calls = []
        with patch.object(reset.gh, "city_language", lambda repo: "en"), \
                patch.object(reset.gh, "pages", lambda path: pulls if path.endswith("state=open") else [{"filename": f} for f in files[int(path.split("/")[5])]]), \
                patch.object(reset.gh, "checked", lambda path, method="GET", payload=None: calls.append((method, path, payload))):
            reset.close("o/r", ["data"])
        note = reset.texts.language("en")["reset_closed"]
        self.assertEqual(calls, [("POST", "/repos/o/r/issues/12/comments", {"body": note}),                  # the issue is told first
                                 ("PATCH", "/repos/o/r/issues/12", {"state": "closed", "state_reason": "not_planned"}),
                                 ("PATCH", "/repos/o/r/pulls/31", {"state": "closed"}),
                                 ("PATCH", "/repos/o/r/pulls/32", {"state": "closed"}),      # from a fork: no proposal of this city
                                 ("PATCH", "/repos/o/r/pulls/33", {"state": "closed"}),      # the city's own: closed, nobody to tell; #34 keeps (not data only)
                                 ("PATCH", "/repos/o/r/pulls/35", {"state": "closed"}),      # a branch that no closing line backs: no issue is touched
                                 ("PATCH", "/repos/o/r/pulls/36", {"state": "closed"})])
        # a note that cannot be written stops the run with the pull request still open (a re-run finds it)
        calls.clear()

        def failing(path, method="GET", payload=None):
            calls.append((method, path))
            if path.endswith("/comments"):
                raise RuntimeError("GitHub API failed: HTTP 403")
        with patch.object(reset.gh, "city_language", lambda repo: "en"), \
                patch.object(reset.gh, "pages", lambda path: pulls if path.endswith("state=open") else [{"filename": f} for f in files[int(path.split("/")[5])]]), \
                patch.object(reset.gh, "checked", failing), self.assertRaises(RuntimeError):
            reset.close("o/r", ["data"])
        self.assertEqual(calls, [("POST", "/repos/o/r/issues/12/comments")])


def tracked(repo: Path) -> set[str]:
    out = subprocess.run(["git", "-C", str(repo), "ls-files", "-z"], capture_output=True, check=True).stdout
    return {name for name in out.decode("utf-8").split("\0") if name}


def template_differences(template: Path, city: Path, allowed: dict) -> list[str]:
    """Every file of a practice city that breaks .github/practice/allowed-differences.json of the template."""
    meta = json.loads((city / "4dcitygml.json").read_text(encoding="utf-8"))
    ours, theirs = tracked(template), tracked(city)
    expected = {name: template / name for name in ours}
    expected.update({name: template / source for name, source in allowed.get("activated", {}).items()})
    template_only = set(allowed.get("template_only", {}))   # files the practice cities do not carry
    for name in template_only:
        expected.pop(name, None)
    pr_template = template / ".github/PULL_REQUEST_TEMPLATE" / f"{meta.get('lang', 'en')}.md"
    if pr_template.is_file():
        expected[".github/PULL_REQUEST_TEMPLATE.md"] = pr_template
    free = set(allowed.get("replaced", {})) - {".github/PULL_REQUEST_TEMPLATE.md"}
    added = set(allowed.get("added", []))
    lang = str(meta.get("lang") or "en").split("-")[0].lower()
    if lang != "en":   # e.g. docs/<lang>/getting-started.md, in the city's working language only
        added |= {path.replace("<lang>", lang) for path in allowed.get("added_in_city_language", [])}
    data = tuple(f"{d.rstrip('/')}/" for d in [*(meta.get("data_dirs") or []), "provenance"])
    folders = data + tuple(a for a in added if a.endswith("/"))   # an `added` entry ending in / adds the whole folder
    problems = [f"missing: {name}" for name in sorted(set(expected) - theirs)]
    for name in sorted(theirs):
        if name in free or name in added or name.startswith(folders):
            continue
        if name in template_only:
            problems.append(f"template only: {name}")
        elif name not in expected:
            problems.append(f"not in the template: {name}")
        elif (city / name).read_bytes() != expected[name].read_bytes():
            problems.append(f"differs from {expected[name].relative_to(template)}: {name}")
    return problems


ALLOWED = TEMPLATE / ".github" / "practice" / "allowed-differences.json"   # CI configuration (A11)


@city_checkouts.skip_unless(ALLOWED.is_file() and bool(SAMPLES), "template without .github/practice/allowed-differences.json")
class PracticeCityTemplateTest(unittest.TestCase):
    # S15: a practice city is the template plus its data (rebuilt from the template in v1.5.0).
    def test_practice_cities_carry_the_template(self) -> None:
        allowed = json.loads(ALLOWED.read_text(encoding="utf-8"))
        problems = {city.name: template_differences(TEMPLATE, city, allowed) for city in SAMPLES}
        self.assertEqual({name: p for name, p in problems.items() if p}, {})

    def test_the_rule_itself(self) -> None:
        import tempfile
        with tempfile.TemporaryDirectory() as t:
            template, city = Path(t) / "template", Path(t) / "city"
            files = {"a.txt": "a", ".github/PULL_REQUEST_TEMPLATE.md": "en", ".github/PULL_REQUEST_TEMPLATE/de.md": "de",
                     ".github/practice/manual-reset.yml": "reset", "README.md": "template"}
            only = {".github/dependabot.yml": "version: 2"}   # template_only: the cities do not carry it
            for root, extra in ((template, only),
                                (city, {".github/PULL_REQUEST_TEMPLATE.md": "de", "README.md": "city",
                                        "docs/de/getting-started.md": "Erste Schritte",
                                        "docs/practice-photos/front.jpg": "jpg",
                                        ".github/workflows/manual-reset.yml": "reset", "lod2/x.gml": "x",
                                        "4dcitygml.json": json.dumps({"lang": "de", "data_dirs": ["lod2"]})})):
                for name, text in {**files, **extra}.items():
                    (root / name).parent.mkdir(parents=True, exist_ok=True)
                    (root / name).write_text(text, encoding="utf-8")
                subprocess.run(["git", "init", "-q", str(root)], check=True)
                subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
            allowed = {"replaced": {"README.md": "", ".github/PULL_REQUEST_TEMPLATE.md": ""}, "added": ["4dcitygml.json", "docs/practice-photos/"],
                       "added_in_city_language": ["docs/<lang>/getting-started.md"],
                       "activated": {".github/workflows/manual-reset.yml": ".github/practice/manual-reset.yml"},
                       "template_only": {".github/dependabot.yml": ""}}
            self.assertEqual(template_differences(template, city, allowed), [])
            (city / "a.txt").write_text("changed", encoding="utf-8")
            (city / "extra.txt").write_text("", encoding="utf-8")
            (city / "docs/practice-photos-old").mkdir()
            (city / "docs/practice-photos-old/x.jpg").write_text("", encoding="utf-8")   # a sibling folder is not added
            (city / ".github/PULL_REQUEST_TEMPLATE.md").write_text("en", encoding="utf-8")
            (city / ".github/dependabot.yml").write_text("version: 2", encoding="utf-8")
            subprocess.run(["git", "-C", str(city), "add", "-A"], check=True)
            self.assertEqual(template_differences(template, city, allowed),
                             ["differs from .github/PULL_REQUEST_TEMPLATE/de.md: .github/PULL_REQUEST_TEMPLATE.md",
                              "template only: .github/dependabot.yml",
                              "differs from a.txt: a.txt", "not in the template: docs/practice-photos-old/x.jpg",
                              "not in the template: extra.txt"])


if __name__ == "__main__":
    unittest.main()
