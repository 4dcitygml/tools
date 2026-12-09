# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""scripts/intake.py: the kit's intake with the city's checks (#106). A proposal is sent as the
editors send it (a bundle in an issue, on the kit's in-memory GitHub) and taken up with real git:
a commit that fails a row is refused, gets no OK and no branch, and the row is named with its
findings; a commit that passes is published."""
from __future__ import annotations

import contextlib
import re
import subprocess
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from tests.repos import git
from tests.support import REPO_ROOT, accounts, clone_author, on_path

on_path("kit", "kit/tests")

from fake_github import World  # noqa: E402
from interfaces import handover_pull_request  # noqa: E402
from issue_stage import city_intake  # noqa: E402
from proposer import proposal_sender  # noqa: E402
from scripts import intake  # noqa: E402

REPO = "city/data"
GML = ('<?xml version="1.0" encoding="UTF-8"?><core:CityModel xmlns:core="http://www.opengis.net/citygml/2.0" '
       'xmlns:bldg="http://www.opengis.net/citygml/building/2.0" xmlns:gml="http://www.opengis.net/gml">'
       '<core:cityObjectMember><bldg:Building gml:id="b1"><bldg:storeysAboveGround>{n}</bldg:storeysAboveGround>'
       '</bldg:Building></core:cityObjectMember></core:CityModel>')
TITLE = "Update building info: Storeys"
TEXT = "## Change\n\nThe storeys, corrected.\n"


def a_city(test, tmp: str) -> tuple:
    """(src, city, base): a proposer's clone with the branches `good` and `malformed`, each one commit on the
    city's main; the city as GitHub holds it (a bare repository); the commit of its main."""
    src, city = Path(tmp, "src"), Path(tmp, "city.git")
    (src / "data").mkdir(parents=True)
    (src / "4dcitygml.json").write_text('{"data_dirs": ["data"], "proposal_reviewers": 1}', encoding="utf-8")   # one look
    (src / "data" / "t.gml").write_text(GML.format(n=2), encoding="utf-8")
    (src / "data" / "tex").mkdir()
    (src / "data" / "tex" / "old.jpg").write_bytes(b"\xff\xd8\xff" + b"0" * 64)
    git(src, "init", "-q", "-b", "main")
    test.assertTrue(clone_author(src, "ann", 21))      # as the editors' clones have it: ann's noreply address
    git(src, "add", ".")
    git(src, "commit", "-qm", "initial")
    base = git(src, "rev-parse", "HEAD")
    git(tmp, "clone", "-q", "--bare", str(src), str(city))
    for branch, text in (("good", GML.format(n=3)), ("malformed", GML.format(n=3)[:-5])):
        git(src, "switch", "-q", "-c", branch, base)
        (src / "data" / "t.gml").write_text(text, encoding="utf-8")
        git(src, "commit", "-qam", "Update attributes (Storeys): 2 -> 3\n\nBuilding: b1\nRights-Text: 2026-11-29")
    git(src, "switch", "-q", "-c", "good2", base)                       # the same change with one byte more in its message: another commit
    (src / "data" / "t.gml").write_text(GML.format(n=3), encoding="utf-8")
    git(src, "commit", "-qam", "Update attributes (Storeys): 2 -> 3.\n\nBuilding: b1\nRights-Text: 2026-11-29")
    git(src, "switch", "-q", "-c", "removes", base)
    git(src, "rm", "-q", "data/tex/old.jpg")
    git(src, "commit", "-qm", "Remove an image nothing refers to\n\nRights-Text: 2026-11-29")
    return src, city, base


def send(w, src, base: str, branch: str) -> tuple:
    """(the issue's number, the commit): a branch of the proposer's clone sent as the editors send it."""
    cargo, head = proposal_sender.make_bundle(str(src), base, branch)
    number = proposal_sender.post(w.ann, REPO, proposal_sender.words(TITLE, TEXT, "Counted on site.", ("t", "b1")), cargo, head, sleep=lambda _seconds: None)
    return number, head


class TestTheIntakeJudgesWithTheCitysChecks(unittest.TestCase):
    def test_a_commit_that_fails_a_row_is_refused_and_one_that_passes_is_published(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, city, base = a_city(self, tmp)
            clone, out = Path(tmp, "intake"), Path(tmp, "out")
            git(tmp, "clone", "-q", "--no-checkout", str(city), str(clone))

            @contextlib.contextmanager
            def passes(_clone, got, checks=None, _base=""):        # the run on the issue, stood in for: it passes every commit
                yield None, {"head": got["head"], "problems": [], "checked": None}     # (nothing is published without its `success`; the intake judges again itself)

            w = World(REPO, received=passes)
            w.hub.branch_exists = lambda name: subprocess.run(["git", "-C", str(city), "rev-parse", "-q", "--verify", f"refs/heads/{name}"],
                                                              capture_output=True).returncode == 0
            said: list = []
            run = lambda who, *argv: intake.main([str(a) for a in argv], gh=who, repo=REPO, say=said.append)   # noqa: E731

            sent = lambda branch: send(w, src, base, branch)   # noqa: E731

            number, head = sent("malformed")
            run(w.reviewer, "show", number, "--out", out, "--clone", clone)
            self.assertEqual(said[0], city_intake.IN_USE)
            self.assertIn(city_intake.JUDGING, said)
            refused = [line for line in said if line.startswith("REFUSED: ")]
            self.assertEqual(len(refused), 1, said)                                         # one refusal, naming the rows
            self.assertTrue(refused[0].startswith("REFUSED: the city's checks found something that has to be put right: "), refused)
            self.assertIn("CityGML format", refused[0])
            under = said[said.index(refused[0]) + 1:said.index("OKs so far: none")]         # the rows' findings under it
            self.assertIn("  CityGML format | data/t.gml: not well-formed: unclosed token: line 1, column 340", under)
            self.assertEqual(git(clone, "worktree", "list").count("\n"), 0)                # no worktree is left beside the clone
            del said[:]
            with self.assertRaises(SystemExit) as ended:
                run(w.reviewer, "publish", number, "--reviewed", head, "--clone", clone)
            told = ended.exception.code.splitlines()
            self.assertEqual(told[0], refused[0].replace("REFUSED: ", "the commit is refused: "))
            self.assertEqual(told[1:], [line for line in under if not line.startswith("NOTE")])
            self.assertEqual(git(city, "for-each-ref", "--format=%(refname)", "refs/heads"), "refs/heads/main")   # no branch
            self.assertFalse([c for c in w.hub.comments.values() if "OK" in c["body"]])                          # no OK

            number, head = sent("good")
            del said[:]
            run(w.reviewer, "show", number, "--out", out, "--clone", clone)
            self.assertIn("the commit passes the checks", said)
            self.assertFalse([line for line in said if line.startswith("REFUSED")], said)
            run(w.reviewer, "publish", number, "--reviewed", head, "--clone", clone)   # the declaration's one look publishes
            self.assertTrue(said[-1].startswith("pull request #"), said)
            pushed = handover_pull_request.branch(number, head)
            self.assertEqual(git(city, "rev-parse", f"refs/heads/{pushed}"), head)
            raw = lambda where, name: subprocess.run(["git", "-C", str(where), "cat-file", "commit", name], capture_output=True, check=True).stdout   # noqa: E731
            self.assertEqual(raw(city, f"refs/heads/{pushed}"), raw(src, head))      # the commit OBJECT, every byte, not only its name

    def test_a_commit_that_a_middleman_changed_by_one_byte_is_not_the_one_the_issue_names_and_is_not_published(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, city, base = a_city(self, tmp)
            clone = Path(tmp, "intake")
            git(tmp, "clone", "-q", "--no-checkout", str(city), str(clone))

            @contextlib.contextmanager
            def passes(_clone, got, checks=None, _base=""):        # the run on the issue, stood in for: it passes every commit
                yield None, {"head": got["head"], "problems": [], "checked": None}

            w = World(REPO, received=passes)
            said: list = []
            run = lambda who, *argv: intake.main([str(a) for a in argv], gh=who, repo=REPO, say=said.append)   # noqa: E731
            _cargo, head = proposal_sender.make_bundle(str(src), base, "good")
            other, other_head = proposal_sender.make_bundle(str(src), base, "good2")      # what the middleman put in its place
            self.assertNotEqual(head, other_head)
            number = proposal_sender.post(w.ann, REPO, proposal_sender.words(TITLE, TEXT, "Counted on site.", ("t", "b1")), other, head, sleep=lambda _s: None)
            with self.assertRaises(SystemExit) as ended:
                run(w.reviewer, "publish", number, "--reviewed", head, "--clone", clone)
            self.assertIn("the proposal's data is not whole", str(ended.exception))
            self.assertEqual(git(city, "for-each-ref", "--format=%(refname)", "refs/heads"), "refs/heads/main")       # nothing was pushed

    def test_a_commit_is_judged_the_same_from_a_checkout_and_from_its_objects_and_a_bad_code_value_fails_in_both(self):
        # the city's checks read the declaration and the code lists "of the repository" by file path in three scripts: with a bare
        # repository and a folder written from objects they must read the folder and the objects, else a row would PASS for want of a file
        from issue_stage import issue_receiving  # noqa: F401
        from scripts import judge_change
        from shared import git_client
        coded = lambda value: GML.format(n=2).replace("</bldg:Building>", f'<bldg:function codeSpace="codes.xml">{value}</bldg:function></bldg:Building>')   # noqa: E731
        codes = ('<?xml version="1.0" encoding="UTF-8"?><gml:Dictionary xmlns:gml="http://www.opengis.net/gml" gml:id="c">'
                 + "".join(f"<gml:dictionaryEntry><gml:Definition gml:id=\"c{n}\"><gml:name>{n}</gml:name></gml:Definition></gml:dictionaryEntry>" for n in (1, 2))
                 + "</gml:Dictionary>")
        with tempfile.TemporaryDirectory() as tmp:
            src, _city, base = a_city(self, tmp)
            git(src, "switch", "-q", "-c", "coded", base)
            (src / "data" / "codes.xml").write_text(codes, encoding="utf-8")
            (src / "4dcitygml.json").write_text('{"data_dirs": ["data"], "proposal_reviewers": 1, "crs": "EPSG:6697"}', encoding="utf-8")
            (src / "data" / "t.gml").write_text(coded(1), encoding="utf-8")
            git(src, "add", "-A")
            git(src, "commit", "-qm", "A code list and a value that is in it")
            first = git(src, "rev-parse", "HEAD")
            heads = {}
            for name, value in (("fine", 2), ("bad", 99)):
                git(src, "switch", "-q", "-c", name, first)
                (src / "data" / "t.gml").write_text(coded(value), encoding="utf-8")
                (src / "data" / "tex" / "new.jpg").write_bytes(b"\xff\xd8\xff" + b"1" * 64)     # a file that is data only because the declaration names its folder
                git(src, "add", "-A")
                git(src, "commit", "-qam", f"Update attributes (Function): 1 -> {value}\n\nBuilding: b1\nRights-Text: 2026-11-29")
                heads[name] = git(src, "rev-parse", "HEAD")
            bare = Path(tmp, "bare.git")
            git(tmp, "clone", "-q", "--bare", str(src), str(bare))
            from scripts import val3dity_gate
            seen = []
            with mock.patch.object(val3dity_gate, "_validate_ids", lambda _bytes, _ids, _work, _crs, declared: seen.append(declared) or {}):
                val3dity_gate.gate_ci(bare, first, heads["fine"], ["data/t.gml"])               # the declaration, from the objects of a repository with no files
            self.assertEqual(seen, ["EPSG:6697", "EPSG:6697"])
            for name, head in heads.items():
                old = judge_change.judge_commit(src, head, first, TITLE, TEXT)                    # the checkout, as before
                folder = Path(tmp, f"files-{name}")
                folder.mkdir()
                git_client.materialise(str(bare), head, str(folder))
                new = judge_change.judge(folder, first, head, TITLE, TEXT, repo=str(bare))        # the objects, a bare repository
                self.assertEqual([(r["key"], r["status"], r["messages"]) for r in new], [(r["key"], r["status"], r["messages"]) for r in old], name)
                status = {r["key"]: r["status"] for r in new}
                self.assertEqual(status["code-list"], "fail" if name == "bad" else "pass", new)     # a value that is not in its list FAILS, it does not pass unread
                self.assertEqual(status["file-scope"], "pass", new)                                    # the declaration was read, not found empty
                self.assertFalse((folder / ".git").exists())

    def test_the_run_on_the_issue_judges_with_the_same_checks_and_pushes_nothing(self):
        # #115: the workflow run (kit/workflow/proposal-checks.yml) as the kit's in-memory GitHub goes through it, with real
        # git and the checks this entry hands in: the result is on the issue, a defect closes it, and no commit goes anywhere
        from interfaces import handover_run
        from issue_stage import issue_receiving
        with tempfile.TemporaryDirectory() as tmp:
            src, city, base = a_city(self, tmp)
            runner = Path(tmp, "runner")                               # the runner's checkout of the city's main
            git(tmp, "clone", "-q", str(city), str(runner))
            w = World(REPO, received=issue_receiving.received, checks=intake.checks, city=str(runner))
            result = lambda number, head: handover_run.result(                                                           # noqa: E731
                [(c["body"], c["user"]["login"], c["user"]["type"]) for c in w.admin.comments(REPO, number)], head)

            number, head = send(w, src, base, "malformed")
            got = result(number, head)
            self.assertEqual((got["outcome"], got["head"], got["base"]), (handover_run.FAILURE, head, base), w.failed)
            self.assertIn("CityGML format: data/t.gml: not well-formed: unclosed token: line 1, column 340", got["text"])
            self.assertEqual((w.hub.nodes[number]["state"], w.hub.nodes[number]["state_reason"]), ("closed", handover_run.NOT_PLANNED))

            number, head = send(w, src, base, "good")
            got = result(number, head)
            self.assertEqual((got["outcome"], handover_run.passed(got), w.hub.nodes[number]["state"]), (handover_run.SUCCESS, head, "open"), got)
            self.assertEqual([how for _number, how in w.runs if how != "cancelled"], [handover_run.FAILURE, handover_run.SUCCESS])
            self.assertEqual(w.failed, [])
            for repository in (city, runner):                          # nothing pushed, nothing left: the commit went nowhere
                self.assertEqual(git(repository, "for-each-ref", "--format=%(refname)").split(),
                                 ["refs/heads/main"] + ["refs/remotes/origin/HEAD", "refs/remotes/origin/main"] * (repository == runner))
                self.assertNotEqual(subprocess.run(["git", "-C", str(repository), "cat-file", "-e", head], capture_output=True).returncode, 0)
            self.assertEqual(git(runner, "worktree", "list").count("\n"), 0)

    def test_a_removal_is_said_on_the_way_to_the_people_who_look_and_in_the_result_the_run_writes(self):
        # R26: an image the commit removes and nothing refers to passes, and is told twice: as an alert on what the intake
        # shows ("removes <path>"), and as a note of `file-scope` in the result of the run on the issue
        from interfaces import handover_run
        from issue_stage import issue_receiving
        with tempfile.TemporaryDirectory() as tmp:
            src, city, base = a_city(self, tmp)
            runner = Path(tmp, "runner")
            git(tmp, "clone", "-q", str(city), str(runner))
            w = World(REPO, received=issue_receiving.received, checks=intake.checks, city=str(runner))
            number, head = send(w, src, base, "removes")
            got = handover_run.result([(c["body"], c["user"]["login"], c["user"]["type"]) for c in w.admin.comments(REPO, number)], head)
            self.assertEqual((got["outcome"], handover_run.passed(got)), (handover_run.SUCCESS, head), (got, w.failed))
            self.assertIn(handover_run.NOTED, got["text"])
            self.assertIn("Changed file scope: data/tex/old.jpg: removed (nothing refers to it)", got["text"])
            clone, out, said = Path(tmp, "intake"), Path(tmp, "out"), []
            git(tmp, "clone", "-q", "--no-checkout", str(city), str(clone))
            intake.main(["show", str(number), "--out", str(out), "--clone", str(clone)], gh=w.reviewer, repo=REPO, say=said.append)
            self.assertIn("ALERT: removes data/tex/old.jpg", said)
            self.assertIn("NOTE: the city's checks note this in Changed file scope; it does not hold the proposal up:", said)
            self.assertIn("the commit passes the checks", said)

    def test_in_the_run_a_row_that_cannot_be_judged_is_an_error_and_closes_nothing(self):
        # #115: the run is the gate and judges every row; a row that should run there and cannot is no pass, and no finding
        # either (list I4): the result is an `error`, nothing is closed, the issue waits for a run that finishes.
        # Here: the toolchain's commands are not there.
        import functools
        from interfaces import handover_run
        from issue_stage import issue_receiving
        from scripts import judge_change
        with tempfile.TemporaryDirectory() as tmp:
            src, city, base = a_city(self, tmp)
            runner = Path(tmp, "runner")
            git(tmp, "clone", "-q", str(city), str(runner))
            absent = {name: str(Path(tmp, "absent", name)) for name in judge_change.TOOLCHAIN}
            w = World(REPO, received=issue_receiving.received, checks=functools.partial(intake.checks, toolchain=absent), city=str(runner))
            number, head = send(w, src, base, "good")                       # what passes on a person's computer
            got = handover_run.result([(c["body"], c["user"]["login"], c["user"]["type"]) for c in w.admin.comments(REPO, number)], head)
            self.assertEqual((got["outcome"], got["head"], handover_run.passed(got)), (handover_run.ERROR, head, None), got)
            self.assertEqual([name for name, _why in w.failed], ["judge"])  # the judging step ended red, which the result tells
            self.assertEqual((w.hub.nodes[number]["state"], w.hub.nodes[number].get("state_reason")), ("open", None))   # closed by nobody

    def test_the_entry_starts_the_runs_steps_and_hands_in_what_the_kits_folder_does_not_read(self):
        import os
        from unittest import mock
        from issue_stage import issue_intake, issue_receiving
        from scripts import judge_change
        from workflow import issue_run
        # the workflow's judging step names the toolchain's commands; an empty or missing name is left to the check to look for
        for set_, toolchain in (({"CITYGML_TOOLS": "/t/citygml-tools", "VAL3DITY_CMD": "/t/val3dity"},) * 2,
                                ({"CITYGML_TOOLS": "", "PATH": os.environ["PATH"]}, {})):
            with mock.patch.object(issue_run, "main") as started, mock.patch.object(city_intake, "main") as command_line, \
                    mock.patch.dict(os.environ, set_, clear=True):
                intake.main(["run", "judge"])
            started.assert_called_once_with(["judge"], load=issue_intake.load, received=issue_receiving.received,
                                            refused=issue_receiving.REFUSED, checks=mock.ANY)
            # the same checks, told that they are in the run: there every row is judged, also with no command named
            handed = started.call_args.kwargs["checks"]
            self.assertEqual((handed.func, handed.args, handed.keywords), (intake.checks, (), {"toolchain": toolchain}))
            command_line.assert_not_called()
        self.assertEqual(tuple(set_), judge_change.TOOLCHAIN[:1] + ("PATH",))
        with mock.patch.object(intake.judge_change, "judge", return_value=[]) as judged:
            handed("repo", "tree", "b", "h", "t", "x")                              # as the kit calls the checks (issue_receiving.CHECKS)
            intake.checks("repo", "tree", "b", "h", "t", "x")               # on a person's computer
        self.assertEqual([call.kwargs for call in judged.call_args_list], [{"toolchain": {}, "as_proposal": True, "repo": "repo"}, {"toolchain": None, "as_proposal": True, "repo": "repo"}])   # both are a proposal sent as an issue
        for script in sorted((REPO_ROOT / "kit" / "workflow").glob("*.py")):      # the kit's folder reads interfaces/ and shared/ only
            read = re.findall(r"^(?:from|import) (\w+)", script.read_text(encoding="utf-8"), re.M)
            self.assertFalse({"issue_stage", "proposer", "scripts", "tools"} & set(read), script.name)

    def test_the_commands_push_goes_out_as_the_api_account_by_a_helper_that_reads_the_token_where_git_runs(self):
        from shared import git_client
        seen = {}
        with mock.patch.object(city_intake, "main", lambda *_a, **_k: seen.update(net=git_client._prefix("r", True))):
            intake.main(["list"])
        helper = [word for word in seen["net"] if word.startswith("credential.https://github.com.helper=")]
        self.assertEqual(len(helper), 1)
        self.assertIn("$GH_TOKEN", helper[0])                                  # read where git runs it: no token on any command line
        self.assertEqual(seen["net"][1:3], ["-c", "credential.helper="])        # and no other helper answers
        self.assertEqual(git_client._prefix("r", True)[1:], ["-c", "credential.helper=", "-C", "r"])   # after the command nothing is left

    def test_the_entry_hands_in_the_declarations_one_reader(self):
        # how many people look is read by scripts/city_declaration.py; the kit takes the number from it
        from unittest import mock
        with mock.patch.object(city_intake, "main") as started:
            intake.main(["list"])
        self.assertIs(started.call_args.kwargs["reviewers"], intake.reviewers)
        self.assertIs(started.call_args.kwargs["checks"], intake.checks)
        self.assertEqual(intake.reviewers('{"repo": "o/r", "proposal_reviewers": 3}'), 3)
        self.assertIsNone(intake.reviewers('{"repo": "o/r"}'))
        with self.assertRaisesRegex(ValueError, "not a number of people"):
            intake.reviewers('{"proposal_reviewers": 0}')
        kit = "\n".join(p.read_text(encoding="utf-8") for p in (REPO_ROOT / "kit").rglob("*.py") if "tests" not in p.parts)
        self.assertNotIn("proposal_reviewers", kit)                          # the entry's name has one reader, outside the kit

    def test_the_rows_come_in_the_kits_form(self):
        rows = [{"key": "schema", "label": "CityGML format", "status": "fail", "messages": ["t.gml: not well-formed"], "comment": ""},
                {"key": "minimal-diff", "label": "Minimal diff", "status": "warn", "messages": [], "comment": "## Lint\n<!-- m -->\nchurn\n"},
                {"key": "reason", "label": "Description and evidence", "status": "pass", "messages": [], "comment": ""}]
        from unittest import mock
        with mock.patch.object(intake.judge_change, "judge", return_value=rows):
            self.assertEqual(intake.checks("repo", "tree", "b", "h", "t", "x"),
                             [("CityGML format", True, ["t.gml: not well-formed"]), ("Minimal diff", False, ["churn"])])
        with mock.patch.object(intake.judge_change, "judge", side_effect=OSError("no git")):
            with self.assertRaisesRegex(ValueError, r"could not be run on this computer \(OSError: no git\): no proposal is refused"):
                intake.checks("repo", "tree", "b", "h", "t", "x")
        # a row that could not be judged refuses on a person's computer, as one that failed
        rows = [{"key": "topology", "label": "Topological consistency", "status": "error", "messages": ["could not run"], "comment": ""}]
        with mock.patch.object(intake.judge_change, "judge", return_value=rows):
            self.assertEqual(intake.checks("repo", "tree", "b", "h", "t", "x"), [("Topological consistency", True, ["could not run"])])

    def test_a_row_that_could_not_run_in_the_run_is_no_finding(self):
        from unittest import mock
        failed = {"key": "schema", "label": "CityGML format", "status": "fail", "messages": ["t.gml: not well-formed"], "comment": ""}
        not_run = {"key": "topology", "label": "Topological consistency", "status": "error", "messages": ["could not run"], "comment": ""}
        with mock.patch.object(intake.judge_change, "judge", return_value=[not_run]):
            with self.assertRaisesRegex(ValueError, r"could not judge every row \(Topological consistency\)"):
                intake.checks("repo", "tree", "b", "h", "t", "x", toolchain={})            # in the run: the judging did not finish
        with mock.patch.object(intake.judge_change, "judge", return_value=[failed, not_run]):
            self.assertEqual(intake.checks("repo", "tree", "b", "h", "t", "x", toolchain={}),   # a row that fails is a finding all the same
                             [("CityGML format", True, ["t.gml: not well-formed"]), ("Topological consistency", True, ["could not run"])])

    def test_why_a_row_could_not_be_judged_stands_on_the_runs_page(self):
        import io
        not_run = {"key": "topology", "label": "Topological consistency", "status": "error",
                   "messages": ["a.gml: no coordinate reference system is known (100% of 1 building)"], "comment": ""}
        said = {}
        for where, environment in (("run", {"GITHUB_ACTIONS": "true"}), ("computer", {"GITHUB_ACTIONS": ""})):
            said[where] = io.StringIO()
            with mock.patch.dict(intake.os.environ, environment), contextlib.redirect_stderr(said[where]), \
                    mock.patch.object(intake.judge_change, "judge", return_value=[not_run]):
                with self.assertRaisesRegex(ValueError, r"could not judge every row \(Topological consistency\)"):
                    intake.checks("repo", "tree", "b", "h", "t", "x", toolchain={})
        self.assertEqual(said["run"].getvalue(),        # an annotation of the run, escaped as a workflow command's data
                         "::error::Topological consistency: a.gml: no coordinate reference system is known (100%25 of 1 building)\n")
        self.assertEqual(said["computer"].getvalue(),   # outside GitHub Actions: the same line, plain
                         "Topological consistency: a.gml: no coordinate reference system is known (100% of 1 building)\n")
        with mock.patch.dict(intake.os.environ, {"GITHUB_ACTIONS": "true"}):
            self.assertEqual(intake.annotation("a\r\nb"), "::error::a%0D%0Ab")


if __name__ == "__main__":
    unittest.main()
