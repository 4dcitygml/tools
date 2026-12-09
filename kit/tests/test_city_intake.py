# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Test of the city's command line against the in-memory GitHub: every command that
needs no git is reached, and an error ends a command with its words. `show` and
`publish` with a clone, and `propose.py`, are run with real git in test_issue_receiving_git.py.
"""
from __future__ import annotations

import base64
import os
import sys

import pytest

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]      # the tests, the kit

from issue_stage import city_intake  # noqa: E402
from issue_stage import issue_intake, issue_showing  # noqa: E402
from interfaces import handover_pull_request as pr  # noqa: E402
from interfaces import handover_reply  # noqa: E402
from shared.gh_client import MAIL_WAIT  # noqa: E402
from plumbing import answer  # noqa: E402
from intake_world import BODY, REASON_HEADING, REPO, Intake  # noqa: E402
from test_handover import blob, commit_id  # noqa: E402



def test_the_command_line_reaches_every_command_that_needs_no_git(tmp_path):
    w = Intake()
    number = w.post(w.ann, blob(4000))
    newer = w.post(w.ann, blob(4000, "newer"))
    photo = b"\x89PNG\r\n\x1a\n" + blob(3000)
    posted = w.bob.rest("POST", f"/repos/{REPO}/issues", {"title": "look", "body": base64.b64encode(photo).decode()})["number"]
    said: list = []
    run = lambda who, *argv: city_intake.main(list(argv), gh=who, repo=REPO, say=said.append, sleep=w.waited.append)   # noqa: E731

    run(w.reviewer, "list")
    assert any(line.startswith(f"#{newer} ") and "proposal" in line and line.endswith("(run: success)") for line in said)
    assert any(line.startswith(f"#{number} ") and f"(its sender sent #{newer} after it; run: success)" in line for line in said)
    assert any(line.startswith(f"#{posted} ") and "off-format" in line for line in said)
    run(w.reviewer, "show", str(number), "--out", str(tmp_path))
    assert f"reviewed id: {commit_id(blob(4000))}" in said and "OKs so far: none" in said
    assert "the run on the issue (the gate): success" in said and issue_showing.OWN_LOOK not in said      # no clone: no look of this computer's
    assert f"            | {REASON_HEADING}" in said and not any("rights text agreed" in line for line in said)      # the rights text is read from a received commit
    assert "      title | Update textures: G1" in said                      # the title that becomes the pull request's, behind the bar
    run(w.reviewer, "show", str(posted), "--out", str(tmp_path))
    assert any(line.strip().endswith(f"issue{posted}_text0.txt") for line in said)
    run(w.reviewer, "return", str(number), "--reason", "quality", "target")        # one or more
    assert w.said(number)[-1]["body"] == handover_reply.RETURNED_LINE.format(reason=handover_reply.reason_text(["target", "quality"]))
    del said[:]
    run(w.reviewer, "list")
    assert any(line.startswith(f"#{number} ") and "(returned; its sender sent" in line for line in said)
    before = (len(w.hub.comments), len(w.waited))
    with pytest.raises(SystemExit, match="only an admin"):
        run(w.reviewer, "delete", str(posted), "--reason", "not-with-the-tool")   # an error ends the command with its words,
    assert (len(w.hub.comments), len(w.waited)) == before               # and before anything is written or waited for
    run(w.admin, "delete", str(posted), "--reason", "not-with-the-tool")
    assert posted not in w.hub.nodes and w.waited[-1] == MAIL_WAIT
    cid = w.bob.comment(REPO, number, "![x](https://example.invalid/x.jpg)")["id"]
    w.ann.rest("PATCH", f"/repos/{REPO}/issues/{newer}", {"state": "closed"})      # its sender closes one: nobody took it up
    del said[:]
    run(w.reviewer, "list")
    heading = said.index(issue_showing.CLEAN_UP)                   # the second group, under its own heading
    assert any(line.startswith(f"#{number} ") and f"delete-comment: [{cid}]" in line for line in said[:heading])       # open: with the others
    assert said[heading + 1].startswith(f"#{newer} ") and "to remove: the issue, with delete" in said[heading + 1] and said[heading + 2:] == [""]
    with pytest.raises(SystemExit, match="how many people must look is 1 or more, not 0"):
        run(w.second, "publish", str(number), "--reviewed", commit_id(blob(4000)), "--clone", str(tmp_path), "--needed", "0")
    run(w.admin, "delete-comment", str(cid))
    assert cid not in w.hub.comments
    run(w.admin, "delete", str(number))
    run(w.admin, "delete", str(newer))
    assert not w.hub.nodes


def test_an_issue_that_cannot_be_read_is_listed_with_its_reason_and_ends_no_command(tmp_path):
    w = Intake()
    number = w.post(w.ann, blob(4000))
    odd = w.bob.rest("POST", f"/repos/{REPO}/issues", {"title": "odd", "body": "<!-- proposal v" + "9" * 5000 + " -->"})["number"]
    deep = w.bob.rest("POST", f"/repos/{REPO}/issues", {"title": "deep", "body": '<!-- proposal v1 -->\n{"a": ' + "[" * 60000})["number"]
    said: list = []
    run = lambda who, *argv: city_intake.main(list(argv), gh=who, repo=REPO, say=said.append, sleep=w.waited.append)   # noqa: E731
    run(w.reviewer, "list")
    assert any(line.startswith(f"#{odd} ") and "unknown-format" in line and "(version)" in line for line in said)
    assert any(line.startswith(f"#{deep} ") and "unknown-format" in line and "(content)" in line for line in said)
    assert any(line.startswith(f"#{number} ") for line in said)                     # and the others are listed beside them
    run(w.reviewer, "show", str(deep), "--out", str(tmp_path))
    assert f"#{deep} kind=unknown-format content by=bob" in said
    with pytest.raises(SystemExit, match=f"issue #{odd} cannot be published"):
        run(w.reviewer, "publish", str(odd), "--reviewed", "0" * 40, "--clone", str(tmp_path))


def test_the_list_says_in_one_line_which_issues_were_not_read(monkeypatch):
    w = Intake()
    number, other = w.post(w.ann, blob(4000)), w.post(w.bob, blob(4000, "b"), gid="G2")
    w.hub.edit_page_size = 1                                                      # one version a page: a long history is many requests
    note = w.ann.comment(REPO, number, "a note")                                  # the proposer's own comment, edited often
    for n in range(8):
        w.ann.rest("PATCH", f"/repos/{REPO}/issues/comments/{note['id']}", {"body": f"a note {n}"})
    monkeypatch.setattr(issue_intake, "EDIT_REQUESTS", 3)
    said: list = []
    city_intake.main(["list"], gh=w.reviewer, repo=REPO, say=said.append, sleep=w.waited.append)
    assert said[-1] == f"not read here, 1 (too costly to read; for a person to look at on GitHub): #{number}"
    assert any(line.startswith(f"#{other} ") for line in said) and not any(line.startswith(f"#{number} ") for line in said)


def test_the_list_says_in_one_sentence_that_the_comments_of_an_issue_were_not_read(monkeypatch):
    w = Intake()
    number, other = w.post(w.ann, blob(4000)), w.post(w.bob, blob(4000, "b"), gid="G2")      # each holds one comment: its run's result
    monkeypatch.setattr(issue_intake, "COMMENTS", 1)
    w.bob.comment(REPO, number, "a note")                                         # one comment more than is read of a conversation
    said: list = []
    city_intake.main(["list"], gh=w.reviewer, repo=REPO, say=said.append, sleep=w.waited.append)
    sentence = "too much conversation to count the OKs and returns here: this issue is not published or merged; for a person to look at on GitHub"
    assert [sentence in line for line in said if line.startswith("#")] == [False, True]      # the newest first: the other issue, then this one
    assert [line for line in said if line.startswith(f"#{number} ")][0].split()[1] == "proposal" and not any("not read here" in line for line in said)


def test_an_error_ends_in_one_harmless_line_whatever_it_quotes(monkeypatch):
    w = Intake()

    def refuse(*_args, **_more):
        raise ValueError("the commit is refused: the image carries more than its picture (a part of kind \x1b[2K): a\nREFUSED: nothing\n.png")
    monkeypatch.setattr(issue_intake, "return_proposal", refuse)
    with pytest.raises(SystemExit) as ended:
        city_intake.main(["return", "1", "--reason", "quality"], gh=w.reviewer, repo=REPO, say=print)
    assert ended.value.code == "the commit is refused: the image carries more than its picture (a part of kind ?[2K): a?REFUSED: nothing?.png"


def test_a_return_the_proposer_will_not_see_as_the_citys_is_told_in_one_line():
    w = Intake()
    hidden = w.client(w.hub.add_user("t-private", "private-owner", 15, role="write", association="CONTRIBUTOR"))
    number = w.post(w.ann, blob(4000))
    said: list = []
    city_intake.main(["return", str(number), "--reason", "quality"], gh=hidden, repo=REPO, say=said.append)
    assert said[0] == f"issue #{number} returned" and len(said) == 2 and "will not show this return" in said[1]


def stood_in(monkeypatch, pushed: list, w: Intake):
    """The receiving with git stood in for: the machine passes every commit, the city's checks run on a "tree" that is
    none, a push is recorded, and the city's declaration does not say how many look."""
    import contextlib
    from issue_stage import issue_receiving as receiving
    from test_issue_showing import report_of

    def git(_repo, *args, check=True, **_more):
        if args[0] == "push":
            pushed.append(args[-1])
            w.hub.branches.add(args[-1].split("refs/heads/")[-1])
        return answer()

    @contextlib.contextmanager
    def received(_clone, got, checks=None):
        found = {**report_of(head=got["head"]), "stored": []}
        del found["pictures"], found["earlier"], found["data"]
        yield "repo", receiving.judged("repo", found, checks, got["words"]["title"], got["words"]["text"]) if checks else found
    monkeypatch.setattr(receiving, "git", git)
    monkeypatch.setattr(receiving, "received", received)


def test_a_commit_the_citys_checks_refuse_gets_no_ok_and_no_branch_and_the_row_is_named(monkeypatch, tmp_path):
    w, pushed, said, handed = Intake(), [], [], []
    stood_in(monkeypatch, pushed, w)
    number = w.post(w.ann, blob(4000), title="Update attributes: G1")
    head = commit_id(blob(4000))

    def checks(*given):
        handed.append(given)
        return [("CityGML format", True, ["citygml/a.gml: not well-formed (line 3)"]), ("Minimal diff", False, ["churn"])]
    run = lambda who, *argv: city_intake.main(list(argv), gh=who, repo=REPO, say=said.append, checks=checks)   # noqa: E731
    run(w.reviewer, "show", str(number), "--out", str(tmp_path), "--clone", str(tmp_path))
    assert said[0] == city_intake.IN_USE and city_intake.JUDGING in said
    assert "REFUSED: the city's checks found something that has to be put right: CityGML format" in said
    assert "  CityGML format | citygml/a.gml: not well-formed (line 3)" in said and "  Minimal diff | churn" in said
    assert handed[0][2:5] == ("b" * 40, head, "Update attributes: G1") and handed[0][5] == BODY       # the issue's words
    del said[:]
    with pytest.raises(SystemExit) as ended:
        run(w.reviewer, "publish", str(number), "--reviewed", head, "--clone", str(tmp_path))
    assert ended.value.code.splitlines() == ["the commit is refused: the city's checks found something that has to be put right: CityGML format",
                                             "  CityGML format | citygml/a.gml: not well-formed (line 3)"]        # the findings under it
    assert said == [city_intake.IN_USE, city_intake.JUDGING] and not pushed and w.hub.branches == {"main"}
    assert not [c for c in w.hub.comments.values() if "OK" in c["body"]]                              # no OK


def test_a_note_of_the_citys_checks_is_shown_and_holds_nothing_up(monkeypatch, tmp_path):
    w, pushed, said = Intake(), [], []
    stood_in(monkeypatch, pushed, w)
    number = w.post(w.ann, blob(4000))
    head = commit_id(blob(4000))
    checks = lambda *_given: [("Minimal diff", False, ["formatting-only changes"])]      # noqa: E731
    run = lambda who, *argv: city_intake.main(list(argv), gh=who, repo=REPO, say=said.append, checks=checks)   # noqa: E731
    run(w.reviewer, "show", str(number), "--out", str(tmp_path), "--clone", str(tmp_path))
    assert "NOTE: the city's checks note this in Minimal diff; it does not hold the proposal up:" in said
    assert "  Minimal diff | formatting-only changes" in said and "the commit passes the checks" in said
    for who in (w.reviewer, w.second):
        run(who, "publish", str(number), "--reviewed", head, "--clone", str(tmp_path))
    assert said[-1].startswith("pull request #") and pushed                       # published: two people, as the city does not say


def test_merge_and_close_on_the_command_line(monkeypatch, tmp_path):
    w, pushed, said = Intake(), [], []
    stood_in(monkeypatch, pushed, w)
    number, other = w.post(w.ann, blob(4000)), w.post(w.bob, blob(4000, "b"), gid="G2")
    head = commit_id(blob(4000))
    w.hub.head_of = lambda name: {pr.branch(number, head): head}.get(name, commit_id(blob(4000, "b")))     # what the stood-in push put there
    run = lambda who, *argv, **more: city_intake.main(list(argv), gh=who, repo=REPO, say=said.append, **more)   # noqa: E731
    with pytest.raises(SystemExit, match=f"issue #{number} has no open pull request made for it"):
        run(w.admin, "merge", str(number), "--clone", str(tmp_path))
    for issue, commit in ((number, head), (other, commit_id(blob(4000, "b")))):
        for who in (w.reviewer, w.second):
            run(who, "publish", str(issue), "--reviewed", commit, "--clone", str(tmp_path))
    pull, closed = (next(n["number"] for n in w.hub.nodes.values() if n["pull"] and n["head"] == pr.branch(issue, commit))
                    for issue, commit in ((number, head), (other, commit_id(blob(4000, "b")))))
    with pytest.raises(SystemExit, match="2 of 3 have given their OK"):          # the city's declaration, as the entry's reader reads it
        run(w.admin, "merge", str(number), "--clone", str(tmp_path), reviewers=lambda _declaration: 3)
    assert not w.hub.nodes[pull]["merged"]
    with pytest.raises(SystemExit, match="its check has not passed"):            # the tool refuses by itself: GitHub's rules are not leaned on
        run(w.admin, "merge", str(number), "--clone", str(tmp_path))
    w.hub.nodes[pull]["check"] = "success"
    run(w.admin, "merge", str(number), "--clone", str(tmp_path))
    assert said[-1] == f"pull request #{pull} merged; the merge commit names those who looked: @city-reviewer, @city-second"
    assert w.hub.nodes[pull]["merge"]["commit_message"] == "Reviewed-by: city-reviewer\nReviewed-by: city-second"
    w.hub.close_pull(closed, merged=False)
    del said[:]
    run(w.reviewer, "list")
    assert [line for line in said if line] == [next(line for line in said if line.startswith(f"#{other} "))] and said[0].endswith(f"({issue_showing.OVER})")
    with pytest.raises(SystemExit, match="was closed without merging: the proposal is over in this form"):
        run(w.reviewer, "publish", str(other), "--reviewed", commit_id(blob(4000, "b")), "--clone", str(tmp_path))
    run(w.reviewer, "close", str(other))
    assert said[-1] == f"issue #{other}: said that its pull request was closed without merging, and closed"
    assert w.hub.nodes[other]["state"] == "closed" and w.said(other)[-1]["body"] == handover_reply.CLOSED_LINE
    del said[:]
    run(w.reviewer, "list")
    assert said == []
    with pytest.raises(SystemExit, match="not an open issue whose pull request was closed without merging"):
        run(w.reviewer, "close", str(other))


def test_no_text_the_intake_writes_takes_words_a_person_types(monkeypatch):
    # Every line of the city's people is fixed, or filled from a fixed list or with the proposal's commit id: there is no
    # free text that could carry image data, and no command takes one (the day one does, it is refused before sending).
    import argparse
    from interfaces.handover_issue import has_image_data
    lines = [handover_reply.OK_LINE.format(token="a" * 40, words="b" * 40), handover_reply.CLOSED_LINE,
             *(line.format(reason=text) for line in (handover_reply.RETURNED_LINE, handover_reply.REMOVED_LINE) for text in handover_reply.REASONS.values())]
    assert not any(has_image_data(line) for line in lines)
    taken, plain = [], argparse.ArgumentParser.add_argument
    monkeypatch.setattr(argparse.ArgumentParser, "add_argument",
                        lambda self, *names, **how: (taken.append((self.prog.split()[-1], names[0], how)), plain(self, *names, **how))[1])
    city_intake._arguments(["list"])
    words = {(command, name) for command, name, how in taken if name != "-h" and how.get("type") is not int and "choices" not in how}
    assert words == {("show", "--out"), ("show", "--clone"), ("publish", "--reviewed"), ("publish", "--clone"), ("merge", "--clone")}      # folders, and the commit id


def test_the_kits_own_entry_without_the_checks_judges_as_before_and_says_so(monkeypatch, tmp_path):
    w, pushed, said = Intake(), [], []
    stood_in(monkeypatch, pushed, w)
    number = w.post(w.ann, blob(4000))
    head = commit_id(blob(4000))
    run = lambda who, *argv: city_intake.main(list(argv), gh=who, repo=REPO, say=said.append)   # noqa: E731
    run(w.reviewer, "show", str(number), "--out", str(tmp_path), "--clone", str(tmp_path))
    assert said[0] == city_intake.NOT_IN_USE and city_intake.JUDGING not in said
    assert not any(line.startswith(("NOTE", "REFUSED")) for line in said) and "the commit passes the checks" in said
    shown_before = said[1:]
    for who in (w.reviewer, w.second):
        run(who, "publish", str(number), "--reviewed", head, "--clone", str(tmp_path))
    assert said[-1].startswith("pull request #") and pushed
    del said[:]
    run(w.reviewer, "list")
    assert said[:1] != [city_intake.NOT_IN_USE] and shown_before[0].startswith(f"#{number} kind=proposal")    # only show and publish say it
