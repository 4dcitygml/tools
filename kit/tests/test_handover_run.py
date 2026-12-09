# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Tests of what the workflow run writes back on an issue: the result the run writes is the
result the intake, the pull request's one check and the proposer's side read. No network,
no git, no GitHub."""
from __future__ import annotations

import base64
import calendar
import os
import re
import sys

import pytest

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]      # the tests, the kit

import bounded  # noqa: E402
from interfaces import handover_app as app  # noqa: E402
from interfaces import handover_issue as fmt  # noqa: E402
from interfaces import handover_pull_request as pr  # noqa: E402
from interfaces import handover_reply as reply  # noqa: E402
from interfaces import handover_run as run  # noqa: E402
from workflow import issue_run  # noqa: E402
from test_handover import blob  # noqa: E402

HEAD, OTHER, MAIN = "a" * 40, "c" * 40, "b" * 40
BOT = ("github-actions[bot]", "Bot")                    # as REST says it of a comment's writer
REFUSING = [("commit-scope", True, ["Exactly one building is changed.", "The message names another building."]), ("quality", False, ["A wall has no texture."])]
NOTING = [("quality", False, ["A wall has no texture."])]


def test_what_the_run_writes_is_what_the_others_read():
    for found, outcome in ((REFUSING, run.FAILURE), (NOTING, run.SUCCESS), ([], run.SUCCESS), (None, run.ERROR)):
        text = run.comment(HEAD, MAIN, found, issue_run._of_a_proposal)
        got = run.read(text)
        assert list(got) == list(run.RESULT) and (got["outcome"], got["head"], got["base"], got["why"]) == (outcome, HEAD, MAIN, "")
        assert text.splitlines()[0] == run.MARK.format(format=run.FORMAT, outcome=outcome, head=HEAD, base=MAIN)
        assert got["text"].startswith(run.SAYS[outcome]) and text.endswith("\n") and got["text"] == text.split("\n", 1)[1].strip("\n")
        assert run.read(text.replace("\n", "\r\n")) == got                              # as GitHub's editor would save it
        assert run.closes(got) is (outcome == run.FAILURE)                              # a defect closes; a run that failed closes nothing
        assert run.passed(got) == (HEAD if outcome == run.SUCCESS else None)
    assert set(run.OUTCOMES) == set(run.SAYS) == {run.SUCCESS, run.FAILURE, run.ERROR} and run.NOT_PLANNED == "not_planned"
    assert not run.closes(None) and run.passed(None) is None
    for wrong in ((HEAD[:10], MAIN), (HEAD, "main"), ("", MAIN), (None, None)):
        with pytest.raises(ValueError, match="full id"):
            run.comment(*wrong, [], issue_run._of_a_proposal)


def test_the_text_for_people_says_which_rows_found_what():
    text = run.read(run.comment(HEAD, MAIN, REFUSING, issue_run._of_a_proposal))["text"]
    assert text == (run.SAYS[run.FAILURE] + "\n\n" + run.FOUND + "\n\n```text\ncommit-scope: Exactly one building is changed.\n"
                    "commit-scope: The message names another building.\n```\n\n" + run.NOTED + "\n\n```text\nquality: A wall has no texture.\n```")
    noted = run.read(run.comment(HEAD, MAIN, NOTING, issue_run._of_a_proposal))["text"]
    assert noted == run.SAYS[run.SUCCESS] + "\n\n" + run.NOTED + "\n\n```text\nquality: A wall has no texture.\n```"
    assert run.read(run.comment(HEAD, MAIN, [], issue_run._of_a_proposal))["text"] == run.SAYS[run.SUCCESS]
    assert run.read(run.comment(HEAD, MAIN, None, issue_run._of_a_proposal))["text"] == run.SAYS[run.ERROR]
    assert "```text\nstructure\n```" in run.comment(HEAD, MAIN, [("structure", True, [])], issue_run._of_a_proposal)      # a row that says no more than that it refuses
    many = run.comment(HEAD, MAIN, [("structure", True, [f"finding {at}" for at in range(run.MAX_LINES + 5)])], issue_run._of_a_proposal)
    assert f"structure: finding {run.MAX_LINES - 1}\n" + run.MORE.format(more=5) + "\n```" in many and f"finding {run.MAX_LINES}\n" not in many
    long = run.comment(HEAD, MAIN, [("structure", True, ["word " * 1000])], issue_run._of_a_proposal)
    assert max(map(len, long.splitlines())) == run.LINE and "...\n```" in long


def test_a_proposer_is_told_proposal_in_the_words_this_interface_writes():
    for sentence in (*run.SAYS.values(), run.FOUND, run.NOTED, run.MORE, run.NOT_SHOWN):
        assert not re.search(r"(?i)pull request|issue|fork|push|branch|commit", sentence), sentence
    assert all("proposal" in sentence for sentence in run.SAYS.values())


def test_findings_are_text_that_nothing_is_made_of():
    hostile = ["two\nlines and a\ttab", "a fence ``` closed early", "@someone see ![photo](https://example.invalid/a.jpg)",
               '<img src="x">', "<!-- data 1 -->", "https://github.com/user-attachments/assets/1", base64.b64encode(blob(3000)).decode(),
               "<!-- result v1 success " + OTHER + " " + MAIN + " -->", fmt.MARK, "nul \0 and bell \a"]
    text = run.comment(HEAD, MAIN, [("structure", True, hostile), ("quality ```", False, hostile)], issue_run._of_a_proposal)
    got = run.read(text)
    assert (got["outcome"], got["head"]) == (run.FAILURE, HEAD)                      # a mark among the findings is a finding
    assert not fmt.has_image_data(text) and len(text) <= fmt.TEXT_LIMIT              # the guard leaves it, and the intake does not list it
    blocks = re.findall(r"```text\n(.*?)\n```", text, re.S)
    assert len(blocks) == 2 and text.count("```") == 4 and all("`" not in block for block in blocks)   # nothing ends a block early
    lines = blocks[0].split("\n")
    assert lines[:2] == ["structure: two lines and a tab", "structure: a fence ''' closed early"]
    assert lines[2:7] == [run.NOT_SHOWN] * 5 and lines[9] == "structure: nul and bell" and len(lines) == len(hostile)      # image data: not cut, not shown
    assert lines[7] == "structure: <!-- result v1 success " + OTHER + " " + MAIN + " -->" and lines[8] == run.NOT_SHOWN       # the proposal's mark
    assert fmt.parse([text])["kind"] == fmt.TEXT                                       # and it is no proposal
    # lines that are harmless one by one and count as image data together are not shown at all
    pieces = [("A" * 280, True, []) for _ in range(run.MAX_LINES)]
    together = run.comment(HEAD, MAIN, pieces, issue_run._of_a_proposal)
    assert not fmt.has_image_data(together) and run.read(together)["text"] == run.SAYS[run.FAILURE] + "\n\n" + run.FOUND + " " + run.NOT_SHOWN
    assert run.read(run.comment(HEAD, MAIN, [(row, False, []) for row, _, _ in pieces], issue_run._of_a_proposal))["text"] == run.SAYS[run.SUCCESS]


def test_only_the_actions_bot_writes_a_result():
    assert run.by_the_run("github-actions[bot]", "Bot") and run.by_the_run("github-actions", "Bot")      # as REST names it, as GraphQL does
    for login, kind in (("github-actions", "User"), ("github-actions[bot]", "User"), ("dependabot[bot]", "Bot"), ("ann", "User"),
                        ("github-actions", ""), ("", "Bot"), (None, None), ("city-reviewer", "Organization")):
        assert not run.by_the_run(login, kind)
    passes = run.comment(HEAD, MAIN, [], issue_run._of_a_proposal)
    assert run.result([(passes, "ann", "User")], HEAD) is None                       # the proposer's own "result" is a comment
    assert run.result([(passes, "city-reviewer", "User")], HEAD) is None             # ... and so is one of the city's people's
    assert run.result([(passes, "github-actions", "User")], HEAD) is None
    assert run.passed(run.result([(passes, *BOT)], HEAD)) == HEAD
    assert run.result([("Thanks. " + passes, *BOT)], HEAD) is None                   # the mark begins the comment, or it is none
    assert run.read(reply.OK_LINE.format(token=HEAD, words="b" * 40)) is None and run.read("") is None and run.read(None) is None


def test_the_newest_result_for_the_commit_the_proposal_holds_counts():
    passes, fails, broke = run.comment(HEAD, MAIN, [], issue_run._of_a_proposal), run.comment(HEAD, OTHER, REFUSING, issue_run._of_a_proposal), run.comment(HEAD, MAIN, None, issue_run._of_a_proposal)
    by_the_bot = lambda *texts: [(text, *BOT) for text in texts]      # noqa: E731
    assert run.result(by_the_bot(), HEAD) is None and run.result([], HEAD) is None
    assert run.result(by_the_bot(passes, fails), HEAD)["outcome"] == run.FAILURE     # judged again, against a main that moved
    assert run.result(by_the_bot(fails, passes), HEAD)["base"] == MAIN
    assert run.passed(run.result(by_the_bot(passes, broke), HEAD)) is None           # a run that failed after a pass: not passed now
    assert run.result(by_the_bot(broke, passes), HEAD)["outcome"] == run.SUCCESS     # run again, and it finished
    other = run.comment(OTHER, MAIN, REFUSING, issue_run._of_a_proposal)
    assert run.result(by_the_bot(passes, other), HEAD)["outcome"] == run.SUCCESS     # a result for another commit says nothing here
    assert run.result(by_the_bot(passes), OTHER) is None                             # the proposal holds another commit now: not judged
    said = [(passes, *BOT), (fails, "ann", "User"), (reply.OK_LINE.format(token=HEAD, words="b" * 40), "city-reviewer", "User"), ("received (pending review)", *BOT)]
    assert run.result(iter(said), HEAD)["outcome"] == run.SUCCESS                    # other comments between, read as they come


def test_how_a_proposal_stands_is_never_that_it_is_being_sent():
    made = calendar.timegm((2026, 11, 29, 10, 0, 0))
    said = {run.stands(pull=pull, returned=returned, outcome=outcome, created=created, now=made + waited)
            for pull in (None, "OPEN", "MERGED", "CLOSED") for returned in (False, True) for outcome in (None, *run.OUTCOMES)
            for created in ("", "2026-11-29T10:00:00Z") for waited in (1, run.LATE + 1)}
    assert said <= set(app.STATUSES) - {"sending"} and "stalled" in said


def test_whether_the_data_is_all_in_is_not_asked_of_how_a_proposal_stands():
    with pytest.raises(TypeError):
        run.stands(unfinished=True)


def test_late_is_for_checks_that_never_answer():
    made = calendar.timegm((2026, 11, 29, 10, 0, 0))
    assert [run.stands(created="2026-11-29T10:00:00Z", now=made + waited) for waited in (run.LATE - 1, run.LATE + 1)] == ["checking", "stalled"]


def test_an_edited_result_counts_in_the_bots_own_latest_version():
    # The caller hands each comment in its writer's latest own version (as the city's lines are read): what a person
    # made of the bot's comment is passed over, so the text handed in is still the bot's.
    passes, fails = run.comment(HEAD, MAIN, [], issue_run._of_a_proposal), run.comment(HEAD, MAIN, REFUSING, issue_run._of_a_proposal)
    assert run.result([(fails, *BOT)], HEAD)["outcome"] == run.FAILURE               # a person rewrote it to a pass: the bot's version is handed in
    assert run.result([("received (pending review)", *BOT)], HEAD) is None           # the bot's own later version is no result: none
    assert run.result([(passes, *BOT), ("received (pending review)", *BOT)], HEAD)["outcome"] == run.SUCCESS      # the one before it counts again


def test_a_mark_this_reader_cannot_read_is_never_a_pass():
    passes = run.comment(HEAD, MAIN, [], issue_run._of_a_proposal)
    for text, why in ((passes.replace("result v1", "result v2"), "version"), ("<!-- result v2 passed with-other-things -->\nfine", "version"),
                      ("<!-- result v" + "9" * 5000 + " success -->", "version"), (passes.replace("success", "passed"), "content"),
                      (passes.replace(HEAD, HEAD[:39]), "content"), (passes.replace(" -->", ""), "content"),
                      (passes.replace(MAIN, MAIN + " extra"), "content"), ("<!-- result v1 -->", "content")):
        got = run.read(text)
        assert (got["outcome"], got["head"], got["base"], got["text"], got["why"]) == (run.ERROR, "", "", "", why), text[:60]
        assert run.passed(got) is None and not run.closes(got)
        assert run.passed(run.result([(passes, *BOT), (text, *BOT)], HEAD)) is None      # about every commit: the older pass does not count
        assert run.passed(run.result([(text, *BOT), (passes, *BOT)], HEAD)) == HEAD      # a readable result after it does
    assert run.read("<!-- result -->") is None and run.read("<!-- results v1 x -->") is None


def test_the_one_check_on_a_pull_request_made_for_a_proposal():
    name = pr.branch(12, HEAD)
    judged = lambda *texts: run.passed(run.result([(text, *BOT) for text in texts], HEAD))      # noqa: E731
    assert pr.fair_copy(12, name, False, HEAD, judged(run.comment(HEAD, MAIN, NOTING, issue_run._of_a_proposal))) is None      # judged and passed: the fair copy
    for texts in ((), (run.comment(HEAD, MAIN, REFUSING, issue_run._of_a_proposal),), (run.comment(HEAD, MAIN, None, issue_run._of_a_proposal),), (run.comment(OTHER, MAIN, [], issue_run._of_a_proposal),),
                  (run.comment(HEAD, MAIN, [], issue_run._of_a_proposal), run.comment(HEAD, MAIN, REFUSING, issue_run._of_a_proposal))):
        assert pr.fair_copy(12, name, False, HEAD, judged(*texts)) == "the run on issue #12 has not judged this commit and passed it"
    # a commit added to the branch: the name stays and the head moves, whatever the issue says of the new head
    assert pr.fair_copy(12, name, False, OTHER, OTHER).startswith("the head is not the commit the branch names")
    assert pr.fair_copy(12, name, False, OTHER, HEAD).startswith("the head is not the commit the branch names")
    twin = HEAD[:10] + "d" * 30                                                      # ten characters cannot tell two commits apart:
    assert pr.branch(12, twin) == name                                               # the full id of the result does
    assert pr.fair_copy(12, name, False, twin, HEAD) == "the run on issue #12 has not judged this commit and passed it"
    for number, branch, fork in ((13, name, False), (12, name, True), (12, "docs/x", False), (1, name, False)):
        assert pr.fair_copy(number, branch, fork, HEAD, HEAD) == f"this is not the pull request made for issue #{number}"


def test_the_tables_of_the_documents_are_made_of_what_is_in_use():
    tables = run.tables()
    assert set(tables) == {"outcomes", "sentences"} and [row[0] for row in tables["outcomes"][1]] == [f"`{name}`" for name in run.OUTCOMES]
    assert all(len(row) == len(heads) for heads, rows in tables.values() for row in rows)
    assert {row[1] for row in tables["sentences"][1]} >= set(run.SAYS.values()) | {run.FOUND, run.NOTED, run.NOT_SHOWN}


def test_the_readers_of_a_text_that_a_stranger_wrote_take_time_linear_in_its_length():
    bounded.within(30, __name__, "the_readers_of_a_text_that_a_stranger_wrote_take_linear_time")


def the_readers_of_a_text_that_a_stranger_wrote_take_linear_time():
    """65,000 characters (and four times as many, where a finding is looked at before it is cut) of the worst input for each pattern of
    the result's, the pull request's and the city's lines finish in well under a second; the bound (of the whole child, bounded.within) is
    generous (a loaded machine), and a pattern that is not linear is killed at it instead of hanging."""
    n, spaces = 65000, " " * 65000
    first = f"<!-- result v1 error {HEAD} {MAIN}"
    checked = {
        "result": [lambda t: run.read(t), lambda t: run._plain(t), lambda t: issue_run._of_a_proposal(t)],
        "pull request": [pr.CLOSES_RE.findall, pr.defused, pr.closing, pr.merged, pr.closes_an_issue, pr.mentions],
        "city's lines": [reply.OK_RE.search, reply.returned_reasons]}
    worst = ["<!-- result v" + "1" * n, first + spaces + "x", "<!-- result v1 " + "x " * (n // 2), "\x01" * n, "![" * (4 * n), "![a" * n,
             "Closes #" + "1" * n + "x", "Closes #1" + spaces + "x", "Closes #1 \n" * (n // 11), "Closes #1" + "\n" * n + "x", "close" + spaces + ":x",
             "close " * (n // 6), "close:" * (n // 6), "close " + "a/" * (n // 2), "@" * n, "a@" * n, "Merge pull request #1 from a/" + "a" * n,
             "Merge pull request #1 from a/intake/1-0123456789\n\nReviewed-by: " + "a-" * (n // 2) + "!", "Screening: OK `" * (n // 15),
             "Screening: returned" + spaces, "Screening: returned - reason: " + (reply.REASONS["rights"] + "; ") * 3000]
    for readers in checked.values():
        for reader in readers:
            for text in worst:
                reader(text)
    run.comment(HEAD, MAIN, [("row", True, ["![" * (4 * n), "x " * n, first + spaces])], issue_run._of_a_proposal)      # a finding is looked at whole before it is cut to a line
