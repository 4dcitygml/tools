# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Tests of the run that judges a proposal on its issue (proposal-checks.yml,
workflow/issue_run.py) against the in-memory GitHub: what starts it, what it writes and
closes, and what crosses between its two jobs. The receiving is stood in for here (no git:
intake_world.Intake.received); with real git and the tools' checks the run is tried in the
tools' tests/test_intake.py. Nothing here is evidence about GitHub itself.
"""
from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]      # the tests, the kit

from interfaces import handover_issue as fmt  # noqa: E402
from interfaces import handover_run  # noqa: E402
from interfaces import handover_reply  # noqa: E402
from issue_stage import issue_intake as intake  # noqa: E402
from issue_stage import issue_receiving as receiving  # noqa: E402
from workflow import issue_run  # noqa: E402
from intake_world import REPO, TEXT, Intake  # noqa: E402
from test_handover import blob, built, commit_id, refused  # noqa: E402

MAIN = "b" * 40                    # the city's main in a world without git
REFUSING = [("CityGML format", True, ["data/t.gml: not well-formed"]), ("Minimal diff", False, ["churn"])]


def by_the_bot(w: Intake, number: int) -> list:
    """The results the run wrote on an issue, as their readers read them, the oldest first."""
    return [handover_run.read(text) for text, login, kind in w.results(number) if handover_run.by_the_run(login, kind)]


def went(w: Intake) -> list:
    """How the runs that judged or failed ended; a run cancelled by a newer one, and one that found nothing to judge, are left out."""
    return [how for _number, how in w.runs if how not in ("cancelled", "quiet")]


def test_a_proposal_that_passes_gets_one_result_and_stays_open():
    w = Intake(run=True)
    number = w.post(w.ann, blob(273000))                                   # several parts: the body, then comments
    head = commit_id(blob(273000))
    assert went(w) == [handover_run.SUCCESS] and w.runs[-1] == (number, handover_run.SUCCESS) and w.failed == []
    assert ("quiet" in [how for _n, how in w.runs]) and ("cancelled" in [how for _n, how in w.runs])      # parts still to come; the edit before the one that hides
    (got,) = by_the_bot(w, number)                                         # one comment a run
    assert (got["outcome"], got["head"], got["base"], got["text"]) == (handover_run.SUCCESS, head, MAIN, handover_run.SAYS[handover_run.SUCCESS])
    assert handover_run.passed(handover_run.result(w.results(number), head)) == head
    assert (w.hub.nodes[number]["state"], w.hub.nodes[number]["state_reason"]) == ("open", None)
    again = intake.load(w.admin, REPO, number)                             # the result is no part of the proposal, and nothing to clean up
    assert again["kind"] == fmt.PROPOSAL and again["foreign"] == [] and w.numbers() == [number]
    assert not any(fmt.has_image_data(text) for text in w.in_sight())


def test_a_proposal_with_a_defect_gets_its_result_and_is_closed_as_not_planned():
    w = Intake(run=True)
    w.checks = lambda *_handed: REFUSING
    number = w.post(w.ann, blob(4000))
    (got,) = by_the_bot(w, number)
    assert went(w) == [handover_run.FAILURE] and got["outcome"] == handover_run.FAILURE and w.failed == []
    assert "CityGML format: data/t.gml: not well-formed" in got["text"] and "Minimal diff: churn" in got["text"]
    assert (w.hub.nodes[number]["state"], w.hub.nodes[number]["state_reason"]) == ("closed", handover_run.NOT_PLANNED)
    w.ann.rest("PATCH", f"/repos/{REPO}/issues/{number}", {"body": "I disagree.\n" + w.hub.nodes[number]["body"]})
    assert went(w) == [handover_run.FAILURE, "skipped"] and len(by_the_bot(w, number)) == 1      # closed: judged no more
    # what the kit itself refuses stands as one row, and the city's checks are not asked
    w, asked = Intake(run=True), []
    w.problems, w.checks = ["not one new commit on a commit of the city's main", "the message carries a co-author line"], lambda *handed: asked.append(handed) or []
    number = w.post(w.ann, blob(4000))
    (got,) = by_the_bot(w, number)
    assert got["outcome"] == handover_run.FAILURE and not asked and w.hub.nodes[number]["state_reason"] == handover_run.NOT_PLANNED
    assert f"{issue_run.OWN_ROW}: not one new commit on a commit of the city's main\n{issue_run.OWN_ROW}: the message carries a co-author line" in got["text"]


def test_the_rows_of_a_result():
    got = {"head": "a" * 40, "words": {"title": "t", "text": "x"}}

    @contextlib.contextmanager
    def received(_clone, _got, checks=None, problems=(), checked=None, error=None):
        if error:
            raise error
        yield None, {"problems": list(problems), "checked": checked}
    judge = lambda **found: issue_run.judge(got, None, lambda *handed: received(*handed, **found), receiving.REFUSED, None)   # noqa: E731
    assert judge() == []                                                   # nothing refused, no checks handed in: a pass
    assert judge(checked=REFUSING, problems=["the city's checks found something"]) == REFUSING       # the checks' rows, and not their summary beside them
    assert judge(problems=["a", "b"]) == [(issue_run.OWN_ROW, True, ["a", "b"])]
    bundle = receiving.REFUSED + receiving.refusal("bundle")               # refused when the bundle is taken in: the same row
    assert judge(error=ValueError(bundle)) == [(issue_run.OWN_ROW, True, [receiving.refusal("bundle")])]
    for cannot in (receiving.NotReady("the intake cannot work yet"), ValueError("git fetch: fatal"), ValueError("the city's checks could not be run")):
        refused(lambda: judge(error=cannot), str(cannot))                   # not judged: no refusal is made of it


def test_a_run_that_cannot_finish_says_so_and_closes_nothing():
    w = Intake(run=True)

    def broken(*_handed):
        raise ValueError("the city's checks could not be run on this computer")
    w.checks = broken
    number = w.post(w.ann, blob(4000))
    head = commit_id(blob(4000))
    (got,) = by_the_bot(w, number)
    assert went(w) == [handover_run.ERROR] and (got["outcome"], got["head"], got["text"]) == (handover_run.ERROR, head, handover_run.SAYS[handover_run.ERROR])
    assert w.failed == [("judge", "the city's checks could not be run on this computer")]           # the job is red for the city's people
    assert w.hub.nodes[number]["state"] == "open" and handover_run.passed(handover_run.result(w.results(number), head)) is None
    # a person who writes the mark has written a comment: nothing is counted of it, and a new comment starts no run
    runs = len(w.runs)
    said = w.ann.comment(REPO, number, handover_run.comment(head, MAIN, []))
    w.reviewer.comment(REPO, number, handover_run.comment(head, MAIN, []))
    assert handover_run.result(w.results(number), head)["outcome"] == handover_run.ERROR and len(w.runs) == runs
    kinds = {c["author"]["login"]: c["author"]["__typename"] for c in intake._read(w.admin, REPO, number)[1]}        # as GraphQL says the writers
    assert [login for login, kind in kinds.items() if handover_run.by_the_run(login, kind)] == ["github-actions"] and len(kinds) == 3
    # the run goes again with the proposer's next edit (here of the proposer's own comment), and writes a new result
    w.checks = lambda *_handed: []
    w.ann.rest("PATCH", f"/repos/{REPO}/issues/comments/{said['id']}", {"body": "Please look again."})
    assert went(w) == [handover_run.ERROR, handover_run.SUCCESS] and [r["outcome"] for r in by_the_bot(w, number)] == [handover_run.ERROR, handover_run.SUCCESS]
    assert handover_run.passed(handover_run.result(w.results(number), head)) == head


def test_an_edit_of_an_issue_that_carries_the_citys_lines_is_judged_without_asking_who_is_of_the_city():
    w = Intake(run=True)
    number = w.post(w.ann, blob(4000))
    head = commit_id(blob(4000))
    w.reviewer.comment(REPO, number, w.ok(number))                    # the run's token cannot ask GitHub who wrote these (403, measured)
    w.second.comment(REPO, number, handover_reply.RETURNED_LINE.format(reason=handover_reply.REASONS["quality"]))
    said = w.ann.comment(REPO, number, "A note.")
    w.ann.rest("PATCH", f"/repos/{REPO}/issues/comments/{said['id']}", {"body": "A better note."})  # the proposer's edit starts the run
    assert not w.failed and went(w) == [handover_run.SUCCESS, handover_run.SUCCESS], (w.failed, went(w))


def test_what_is_no_complete_proposal_gets_nothing():
    w = Intake(run=True)
    plain = w.bob.rest("POST", f"/repos/{REPO}/issues", {"title": "entrance", "body": "It moved north in 2025."})["number"]
    w.bob.rest("PATCH", f"/repos/{REPO}/issues/{plain}", {"body": "It moved north in 2026."})
    plan = built({"tile": "T1", "gid": "G2"}, blob(140000, "half"), TEXT)
    half = w.bob.rest("POST", f"/repos/{REPO}/issues", {"title": "Update: G2", "body": plan["first"]})["number"]
    w.bob.rest("PATCH", f"/repos/{REPO}/issues/{half}", {"body": plan["texts"][0]})           # the first part, and the send stopped
    assert intake.load(w.admin, REPO, half)["kind"] == fmt.INCOMPLETE
    assert w.runs == [(plain, "quiet"), (half, "quiet")] and not w.hub.comments and w.failed == []

    def never(*_asked):
        raise AssertionError("an issue that cannot be a proposal is not read from GitHub")
    assert not issue_run.may_be({"issue": {"number": plain, "body": "It moved north in 2026."}})
    assert issue_run.proposal({"issue": {"number": plain, "body": "thanks"}}, REPO, w.admin, never) is None
    gone = {"issue": {"number": 99, "body": fmt.PLACEHOLDER}}
    assert issue_run.may_be(gone) and issue_run.proposal(gone, REPO, w.admin, intake.load) is None          # deleted in the meantime
    # taken up already: the issue's stage is over, and its result stands
    number = w.post(w.ann, blob(4000))
    w.take(w.reviewer, number)
    w.ann.rest("PATCH", f"/repos/{REPO}/issues/{number}", {"body": "A word more.\n" + w.hub.nodes[number]["body"]})
    assert w.runs[-1] == (number, "quiet") and len(by_the_bot(w, number)) == 1


def test_only_the_proposers_edit_of_the_proposers_own_text_starts_a_run():
    w = Intake(run=True)
    number = w.post(w.ann, blob(4000))
    runs, body = len(w.runs), w.hub.nodes[number]["body"]
    ok = w.reviewer.comment(REPO, number, "Looks right to me.")                              # a line of the city's people: a new comment
    w.reviewer.rest("PATCH", f"/repos/{REPO}/issues/comments/{ok['id']}", {"body": "Looks right."})     # ... and its edit
    w.second.rest("PATCH", f"/repos/{REPO}/issues/{number}", {"body": "Tidied.\n" + body})    # the city's people edit the issue's text
    result = next(c for c in w.hub.comments.values() if c["user"]["type"] == "Bot")
    w.reviewer.rest("PATCH", f"/repos/{REPO}/issues/comments/{result['id']}", {"body": result["body"] + "\nseen"})     # ... or the result
    assert len(w.runs) == runs and len(by_the_bot(w, number)) == 1
    pull = w.take(w.reviewer, w.post(w.bob, blob(5000)))["pull"]
    runs = len(w.runs)
    w.reviewer.rest("PATCH", f"/repos/{REPO}/issues/{pull}", {"body": w.hub.nodes[pull]["body"] + "\nA note."})       # a pull request: another event
    said = w.reviewer.comment(REPO, pull, "merged soon")
    w.reviewer.rest("PATCH", f"/repos/{REPO}/issues/comments/{said['id']}", {"body": "merged tomorrow"})    # its conversation, by the one who opened it
    assert w.runs[runs:] == [(pull, "skipped")] and not [c for c in w.hub.comments.values() if c["number"] == pull and c["user"]["type"] == "Bot"]


def test_a_second_event_while_the_first_runs_leaves_one_result():
    w = Intake(run=True)
    asked: list = []

    def checks(_repo, _tree, _base, _head, _title, text):
        asked.append(text)
        if len(asked) == 1:                                                # while the first run judges:
            now = w.hub.nodes[1]["body"]
            w.second.rest("PATCH", f"/repos/{REPO}/issues/1", {"body": now + "\n"})                  # someone else's edit cancels nothing
            w.ann.rest("PATCH", f"/repos/{REPO}/issues/1", {"body": "One more word.\n" + now})       # the proposer's starts a newer run
            return REFUSING                                                # what the older run found is written nowhere
        return []
    w.checks = checks
    number = w.post(w.ann, blob(4000))
    assert len(asked) == 2 and asked[0] == asked[1]                        # judged twice; the text is read in the version that holds the data
    assert [how for n, how in w.runs if n == number][-2:] == [handover_run.SUCCESS, "cancelled"]      # the newer ended first; the older wrote nothing
    assert [r["outcome"] for r in by_the_bot(w, number)] == [handover_run.SUCCESS] and w.hub.nodes[number]["state"] == "open"


def test_the_job_that_judges_writes_nowhere_and_the_one_that_writes_takes_only_rows():
    w = Intake(run=True)
    number = w.post(w.ann, blob(4000))
    head, bot = commit_id(blob(4000)), w.client("bot-token")
    written = lambda: len(by_the_bot(w, number))      # noqa: E731
    assert written() == 1
    rows = issue_run.crossing(REFUSING)
    assert "\n" not in rows and issue_run.rows(rows) == REFUSING and issue_run.rows("") is None and issue_run.rows("[]") == []
    # what is not rows: the result says that the run did not finish, nothing is closed, and the job ends red
    for crossed in ("not json", '{"row": 1}', '[["row", "yes", []]]', '[["row", true, "finding"]]', '[["row", true, [1]]]', '[["row", true]]',
                    json.dumps([handover_run.comment(head, MAIN, [])]), "[" * 100000):
        before = written()
        refused(lambda: issue_run.write(bot, REPO, number, head, MAIN, crossed), "could not be read")
        assert written() == before + 1 and by_the_bot(w, number)[-1]["outcome"] == handover_run.ERROR and w.hub.nodes[number]["state"] == "open"
    # commit ids that are none: nothing is written at all
    before = written()
    for ids in ((head[:10], MAIN), (head, "main"), ("", ""), (head + "\n<!-- data 1 -->", MAIN)):
        refused(lambda: issue_run.write(bot, REPO, number, *ids, rows), "full id")
    assert written() == before and w.hub.nodes[number]["state"] == "open"
    # rows made to look like a result or like a proposal are findings: text in a block, or not shown
    hostile = issue_run.crossing([("x", False, ["<!-- result v1 success " + "c" * 40 + " " + MAIN + " -->", fmt.MARK, "@city-admin ![x](http://e.invalid/a.png)"])])
    assert issue_run.write(bot, REPO, number, head, MAIN, hostile) == handover_run.SUCCESS
    last = w.results(number)[-1][0]
    assert handover_run.read(last)["head"] == head and not fmt.has_image_data(last) and fmt.parse([last])["kind"] == fmt.TEXT
    before = len(w.results(number))                                                          # (asked while the issue is open: nothing is written on a closed one)
    refused(lambda: issue_run.write(w.bob, REPO, number, head, MAIN, rows), "403")           # written, and who may not close does not close
    assert len(w.results(number)) == before + 1 and w.hub.nodes[number]["state"] == "open"
    assert issue_run.write(bot, REPO, number, head, MAIN, rows) == handover_run.FAILURE and w.hub.nodes[number]["state_reason"] == handover_run.NOT_PLANNED
    # what is too long to cross is cut as a result would cut it, and what is still too long is cut again, with its verdict kept
    long = [("row", True, ["word " * 2000] * 40)]
    assert len(json.dumps(long)) > issue_run.CROSSES and issue_run.rows(issue_run.crossing(long)) == [("row", True, [("word " * 2000)[:handover_run.LINE]] * 40)]
    again = issue_run.rows(issue_run.crossing([("row", True, ["x" * 300] * 400), ("note", False, ["a"] * 3)]))      # 120,000 characters: cut, not an error
    assert again == [("row", True, ["x" * 300] * (handover_run.MAX_LINES - 1) + [handover_run.MORE.format(more=400 - handover_run.MAX_LINES + 1)]),
                     ("note", False, ["a"] * 3)]
    # what is kept between the steps is the proposal as the receiving takes it
    got = intake.load(w.admin, REPO, number)
    kept = issue_run.taken(issue_run.kept(got))
    assert set(kept) == set(issue_run.TAKES) >= set(receiving.TAKES) and all(kept[name] == got[name] for name in receiving.TAKES if name != "words")
    assert kept["words"]["title"] == got["words"]["title"] and kept["words"]["text"] == got["words"]["text"]


def test_findings_of_300000_characters_are_cut_and_the_proposal_with_a_defect_is_still_closed():
    many = [("CityGML format", True, [f"data/t.gml: element {at} is not valid" + " x" * 40 for at in range(3000)]), ("Minimal diff", False, ["churn"] * 2000),
            ("Model", True, [])]
    assert len(json.dumps(many)) > 300000
    crossed = issue_run.crossing(many)
    cut = issue_run.rows(crossed)
    assert len(crossed) <= issue_run.CROSSES and [(row, refuses) for row, refuses, _ in cut] == [(row, refuses) for row, refuses, _ in many]      # every verdict kept
    assert cut[0][2][-1] == handover_run.MORE.format(more=3000 - handover_run.MAX_LINES + 1) and cut[0][2][0] == many[0][2][0]                  # the cut is told
    assert issue_run.rows(issue_run.crossing([("row", True, ["x" * 400000])])) == [("row", True, ["x" * handover_run.LINE])]       # one finding of 400,000 characters
    # through the run: a `failure` result, the issue closed as not planned (it was an `error` that closed nothing)
    w = Intake(run=True)
    w.checks = lambda *_handed: many
    number = w.post(w.ann, blob(4000))
    (got,) = by_the_bot(w, number)
    assert went(w) == [handover_run.FAILURE] and got["outcome"] == handover_run.FAILURE and w.failed == []
    assert f"(and {3000 - handover_run.MAX_LINES + 1} more)" in got["text"] and "CityGML format: data/t.gml: element 0 is not valid" in got["text"]
    assert (w.hub.nodes[number]["state"], w.hub.nodes[number]["state_reason"]) == ("closed", handover_run.NOT_PLANNED)


def test_a_run_that_ends_after_its_issue_was_closed_writes_nothing(tmp_path, capsys):
    # the issue's state is asked when the result is written, not when the run began
    rows, bot_token = issue_run.crossing(REFUSING), "bot-token"
    # taken in while a second run of the same commit judged: the merge closed the issue as completed, and it stays so
    w = Intake(run=True)
    number, head = w.post(w.ann, blob(4000)), commit_id(blob(4000))
    w.hub.check_run(w.take(w.reviewer, number)["pull"], "success")
    was = (w.hub.nodes[number]["state"], w.hub.nodes[number]["state_reason"], len(w.results(number)))
    assert was[:2] == ("closed", "completed")
    for crossed in (rows, issue_run.crossing([]), "", "not json"):         # a defect, a pass, a judging that did not finish, what is not rows
        assert issue_run.write(w.client(bot_token), REPO, number, head, MAIN, crossed) is None
    assert (w.hub.nodes[number]["state"], w.hub.nodes[number]["state_reason"], len(w.results(number))) == was
    got = intake.load(w.admin, REPO, number)
    assert not got["defect"] and got["state"] == "merged" and handover_run.passed(got["result"]) == head
    refused(lambda: issue_run.write(w.client(bot_token), REPO, number, head[:10], MAIN, rows), "full id")      # ids that are none are still refused first
    # closed by its proposer while the run judged: no result, and the issue is not closed a second time with the run's reason
    w = Intake(run=True)

    def checks(*_handed):
        w.ann.rest("PATCH", f"/repos/{REPO}/issues/1", {"state": "closed"})
        return REFUSING
    w.checks = checks
    number = w.post(w.ann, blob(4000))
    assert w.runs[-1] == (number, "quiet") and went(w) == [] and w.failed == [] and by_the_bot(w, number) == []
    assert (w.hub.nodes[number]["state"], w.hub.nodes[number]["state_reason"]) == ("closed", None)
    # the step, as the workflow starts it, says so and ends green
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"action": "edited", "issue": {"number": number}}), encoding="utf-8")
    env = {"GITHUB_EVENT_PATH": str(event), "GITHUB_REPOSITORY": REPO, "GH_TOKEN": bot_token, "HEAD": commit_id(blob(4000)), "BASE": MAIN, "FOUND": rows}
    with mock.patch.object(issue_run, "GitHub", lambda token, pause: w.client(token)), mock.patch.dict(os.environ, env):
        issue_run.main(["write"])
    assert capsys.readouterr().out == "written: nothing: the issue is closed\n" and by_the_bot(w, number) == []
    # an issue that is open gets its result as before
    w.ann.rest("PATCH", f"/repos/{REPO}/issues/{number}", {"state": "open"})
    assert issue_run.write(w.client(bot_token), REPO, number, commit_id(blob(4000)), MAIN, rows) == handover_run.FAILURE
    assert (w.hub.nodes[number]["state"], w.hub.nodes[number]["state_reason"]) == ("closed", handover_run.NOT_PLANNED)


def test_the_steps_as_the_workflow_starts_them(tmp_path):
    w = Intake(workflow=False)
    number = w.post(w.ann, blob(4000))
    head = commit_id(blob(4000))
    city = str(tmp_path / "city")                                          # the runner's checkout: a commit written by hand, no identity read
    put = lambda *args, data=b"": subprocess.run(["git", "-C", city, *args], input=data, capture_output=True, check=True).stdout.decode().strip()   # noqa: E731
    subprocess.run(["git", "init", "-q", "-b", "main", city], check=True, capture_output=True)
    made = put("hash-object", "-t", "commit", "-w", "--stdin", data=(
        f"tree {put('mktree')}\nauthor Ann <21+ann@users.noreply.github.com> 1764288000 +0000\n"
        "committer Ann <21+ann@users.noreply.github.com> 1764288000 +0000\n\nfirst\n").encode())
    put("update-ref", "refs/heads/main", made)
    event, output = tmp_path / "event.json", tmp_path / "output"
    event.write_text(json.dumps({"action": "edited", "issue": {"number": number, "body": w.hub.nodes[number]["body"]}}), encoding="utf-8")
    seen: dict = {}

    @contextlib.contextmanager
    def received(clone, got, checks=None):
        origin = subprocess.run(["git", "-C", clone, "remote", "get-url", "origin"], capture_output=True, text=True, check=True).stdout.strip()
        seen.update(got=got, checks=checks, origin=os.path.realpath(origin), main=issue_run.git(clone, "rev-parse", "refs/remotes/origin/main").stdout.strip(),
                    git={name: os.environ.get(name) for name in issue_run.GIT_READS}, token=os.environ.get("GH_TOKEN"))
        yield None, {"problems": [], "checked": REFUSING}
    outputs = lambda: dict(line.split("=", 1) for line in output.read_text(encoding="utf-8").splitlines())      # noqa: E731
    env = {"GITHUB_EVENT_PATH": str(event), "GITHUB_REPOSITORY": REPO, "GITHUB_OUTPUT": str(output), "RUNNER_TEMP": str(tmp_path),
           "GITHUB_WORKSPACE": city}
    handed = {"load": intake.load, "received": received, "refused": receiving.REFUSED, "checks": "the city's checks"}
    with mock.patch.object(issue_run, "GitHub", lambda token, pause: w.client(token)):
        with mock.patch.dict(os.environ, {**env, "GH_TOKEN": "bot-token"}):
            issue_run.main(["read"], **handed)
        assert outputs() == {"head": head, "base": made}
        with mock.patch.dict(os.environ, env):                             # the step that judges holds no token
            os.environ.pop("GH_TOKEN", None)
            issue_run.main(["judge"], **handed)
        assert seen["got"]["cargo"] == blob(4000) and seen["got"]["head"] == head and seen["checks"] == "the city's checks"
        assert seen["origin"] == os.path.realpath(city) and seen["main"] == made and seen["token"] is None      # a clone of the checkout; nothing reaches GitHub
        assert seen["git"] == issue_run.GIT_READS and seen["git"]["GIT_CONFIG_VALUE_0"] == os.devnull              # no hook, no configuration of the runner's
        assert issue_run.rows(outputs()["found"]) == REFUSING
        with mock.patch.dict(os.environ, {**env, "GH_TOKEN": "bot-token", "HEAD": outputs()["head"], "BASE": outputs()["base"], "FOUND": outputs()["found"]}):
            issue_run.main(["write"])                                      # by itself: nothing of the issue stage is handed in
        (got,) = by_the_bot(w, number)
        assert (got["outcome"], got["head"], got["base"]) == (handover_run.FAILURE, head, made) and w.hub.nodes[number]["state"] == "closed"
        output.write_text("", encoding="utf-8")
        event.write_text(json.dumps({"action": "edited", "issue": {"number": number, "body": "thanks"}}), encoding="utf-8")
        with mock.patch.dict(os.environ, {**env, "GH_TOKEN": "bot-token"}):
            issue_run.main(["read"], **handed)                             # nothing to judge: no output, and the later steps do not run
            assert outputs() == {}
            refused_exit = None
            try:
                issue_run.main(["publish"])
            except SystemExit as ended:
                refused_exit = str(ended.code)
            assert refused_exit == "not a step of the run: publish"
