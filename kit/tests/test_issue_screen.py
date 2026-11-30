# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The screen's side of the issue stage against the in-memory GitHub: the list, one proposal with what its
commit brings, the actions the screen and the command line share, and what is told of a refusal. Receiving
a bundle is stood in for here (real git is run in test_issue_receiving_git.py)."""
from __future__ import annotations

import base64
import contextlib
import json
import os
import sys

import pytest

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]      # the tests, the kit

from interfaces import handover_pull_request as pr  # noqa: E402
from interfaces import handover_reply, handover_run, handover_screen  # noqa: E402
from issue_stage import issue_intake, issue_receiving as receiving  # noqa: E402
from issue_stage import issue_screen as screen  # noqa: E402
from intake_world import REPO, Intake  # noqa: E402
from test_city_intake import stood_in  # noqa: E402
from test_handover import blob, commit_id  # noqa: E402
from test_issue_showing import report_of  # noqa: E402

HEAD = commit_id(blob(4000))


def look_at(monkeypatch, **found) -> None:
    """The receiving of a bundle, stood in for: the report is what a test says it is."""
    monkeypatch.setattr(receiving, "report", lambda _clone, got, _checks=None: report_of(head=got["head"], **found))
    monkeypatch.setattr(receiving, "declared", lambda _clone, reviewers: reviewers("{}") if reviewers else None)


def test_the_list_holds_what_waits_for_the_city_and_only_the_published_copies_that_are_stuck(monkeypatch):
    look_at(monkeypatch)
    w = Intake()
    one, two = w.post(w.ann, blob(4000)), w.post(w.bob, blob(4000, "b"), gid="G2", title="Two\x1b[2K")
    w.take(w.reviewer, two)
    w.reviewer.comment(REPO, one, w.ok(one))                  # one OK of two: still waiting
    lists = lambda: screen.lists(w.reviewer, REPO, "clone", lambda _declaration: 3)      # noqa: E731
    got = lists()
    assert [row["number"] for row in got["waiting"]] == [one] and got["stuck"] == []        # GitHub merges `two` by itself: nothing to do with it
    first = got["waiting"][0]
    assert set(first) == set(screen.ROW) == set(handover_screen.ROW)
    assert (first["run"], first["looked"], first["needed"], first["tile"], first["gid"], first["kind"], first["author"]) == ("success", 1, 3, "T1", "G1", "proposal", "ann")
    pull = issue_intake.load(w.reviewer, REPO, two)["pull"]["number"]
    w.hub.check_run(pull, "failure")
    (stuck,) = lists()["stuck"]
    assert (stuck["number"], stuck["title"], stuck["stuck"], stuck["mergeable"]) == (two, "Two?[2K", "check-failed", False)      # nothing in a title moves a cursor
    w.hub.nodes[pull].update(check="success", conflicting=True)
    assert [(row["stuck"], row["mergeable"]) for row in lists()["stuck"]] == [("conflict", False)]
    w.hub.nodes[pull].update(conflicting=False, auto=None)
    assert [(row["stuck"], row["mergeable"]) for row in lists()["stuck"]] == [("auto-merge-off", True)]
    json.dumps(got)                                                                # plain data
    w.ann.rest("PATCH", f"/repos/{REPO}/issues/{one}", {"state": "closed"})
    w.bob.comment(REPO, one, "![x](https://example.invalid/x.jpg)")                  # something to clean up on a closed issue
    assert lists()["waiting"] == []
    assert issue_intake.intake_list(w.admin, REPO)[1] and issue_intake.intake_list(w.admin, REPO, closed=False)[1] == []      # the screen does not read what is closed


def test_one_proposal_is_handed_in_parts_the_head_from_github_alone_then_what_its_commit_brings(monkeypatch):
    w = Intake()
    number = w.post(w.ann, blob(4000))
    facts = {"message": "Update\n‮evil", "files": [{"status": "M", "path": "citygml/tex/a.jpg", "size": 3}]}
    look_at(monkeypatch, facts=facts, texts=[("citygml/a.gml", "<n>Old</n>", "<n>New\x1b</n>")], images=[("citygml/tex/a.jpg", 640, 480, 80)],
            pictures=[("citygml/tex/a.jpg", b"NEW")], earlier={"citygml/tex/a.jpg": b"OLD"}, data=[("citygml/a.gml", b"<a/>", b"<b/>")], alerts=["look at it enlarged"], problems=["a problem"])
    monkeypatch.setattr(receiving, "report", lambda *_a: pytest.fail("the head receives nothing"))      # no bundle, no git: GitHub alone
    head = screen.head(w.reviewer, REPO, number)
    assert set(head) == set(screen.HEAD) == set(handover_screen.HEAD) and "needed" not in head           # the list's row holds `needed`
    assert (head["head"], head["oks"], head["run"], head["tile"], head["gid"], head["pull"]) == (HEAD, [], "success", "T1", "G1", None)
    assert "rights" not in head                                           # the rights text is the commit's: it comes with the content
    assert head["result"] and head["description"]
    look_at(monkeypatch, rights="rights v2", facts=facts, texts=[("citygml/a.gml", "<n>Old</n>", "<n>New\x1b</n>")], images=[("citygml/tex/a.jpg", 640, 480, 80)],
            pictures=[("citygml/tex/a.jpg", b"NEW")], earlier={"citygml/tex/a.jpg": b"OLD"}, data=[("citygml/a.gml", b"<a/>", b"<b/>")], alerts=["look at it enlarged"], problems=["a problem"])
    shown = screen.content(w.reviewer, REPO, "clone", number, reviewers=lambda _declaration: 3)
    assert set(shown) == set(screen.CONTENT) == set(handover_screen.CONTENT)
    assert set(shown) | set(head) == set(handover_screen.HEAD) | set(handover_screen.CONTENT) and shown["needed"] == 3
    assert shown["rights"] == "rights v2" and shown["message"] == "Update\n?evil" and shown["changes"] == [{"path": "citygml/a.gml", "was": "<n>Old</n>", "now": "<n>New?</n>"}]
    image = shown["images"][0]
    assert (base64.b64decode(image["after"]), base64.b64decode(image["before"]), image["media"], image["width"], image["quality"]) == (b"NEW", b"OLD", "image/jpeg", 640, 80)
    assert shown["alerts"] == ["look at it enlarged"] and shown["problems"] == ["a problem"]
    assert screen.content(w.reviewer, REPO, "clone", number)["needed"] == 2             # the city says nothing: the intake's number
    json.dumps([head, shown])
    sources = screen.sources(w.reviewer, REPO, "clone", number)
    assert set(sources) == set(screen.SOURCES) == set(handover_screen.SOURCES) and sources["head"] == HEAD and sources["base"] == "b" * 40
    assert (sources["tile"], sources["gid"], sources["images"], sources["message"]) == ("T1", "G1", True, "Update\n?evil")
    assert sources["data"] == [("citygml/a.gml", b"<a/>", b"<b/>")] and sources["pictures"] == {"citygml/tex/a.jpg": b"NEW"}
    photo = w.bob.rest("POST", f"/repos/{REPO}/issues", {"title": "look", "body": base64.b64encode(b"\x89PNG\r\n\x1a\n" + blob(3000)).decode()})["number"]
    for part in (lambda: screen.head(w.reviewer, REPO, photo), lambda: screen.content(w.reviewer, REPO, "clone", photo), lambda: screen.sources(w.reviewer, REPO, "clone", photo)):
        with pytest.raises(ValueError, match=f"issue #{photo} is no proposal"):
            part()


def test_what_was_received_for_a_commit_is_kept_once_and_dropped_when_the_proposal_changes(monkeypatch, tmp_path):
    w, pushed, received = Intake(), [], []
    stood_in(monkeypatch, pushed, w)
    number, other = w.post(w.ann, blob(4000)), w.post(w.bob, blob(4000, "b"), gid="G2")
    heads = {number: HEAD, other: commit_id(blob(4000, "b"))}
    w.hub.head_of = lambda name: {pr.branch(n, head): head for n, head in heads.items()}.get(name, "")
    look_at(monkeypatch, images=[("citygml/tex/a.jpg", 640, 480, 80)], pictures=[("citygml/tex/a.jpg", b"NEW")])
    inner = receiving.report
    monkeypatch.setattr(receiving, "report", lambda clone, got, checks=None: received.append(got["number"]) or inner(clone, got, checks))
    kept = {}
    ask = lambda part, n=number: part(w.reviewer, REPO, "clone", n, kept=kept)      # noqa: E731
    ask(screen.content), ask(screen.sources), ask(screen.content)
    assert received == [number] and list(kept) == [(number, HEAD)]                                    # the parts share one receiving, keyed by issue and commit
    answers = {name: "yes" for name in ("personal-data", "rights", "target", "quality")}
    act = lambda who, n, action, **more: screen.act(who, REPO, str(tmp_path), n, action, kept=kept, **more)      # noqa: E731
    with pytest.raises(ValueError, match="every point is answered yes"):
        act(w.reviewer, number, "ok", answers={}, reviewed=HEAD)                                          # the points that apply are read from what is kept
    assert received == [number]
    kept[(number, "0" * 40)] = kept.pop((number, HEAD))                                                   # a new commit on the issue: what was kept is no longer its
    ask(screen.content)
    assert received == [number, number] and list(kept) == [(number, HEAD)]                               # replaced, never shown with the old one's content
    kept.update({(n, ""): {"head": ""} for n in range(1000, 1000 + screen.KEPT)})                        # more proposals than are kept: the oldest go
    ask(screen.content, other)
    assert received == [number, number, other] and len(kept) == screen.KEPT and (other, heads[other]) in kept and (1000, "") not in kept
    kept[(number, HEAD)] = {"head": HEAD, "report": inner("clone", issue_intake.load(w.reviewer, REPO, number)), "needed": 2}
    screen.act(w.reviewer, REPO, str(tmp_path), number, "ok", answers=answers, reviewed=HEAD, needed=2, kept=kept)      # the OK is written, nothing is published
    assert screen.find(kept, number)
    published = act(w.second, number, "ok", answers=answers, reviewed=HEAD)                               # the last OK publishes: the state changed, the entry goes
    assert published["merge"] in ("auto", "merged", "waits")                                             # said as data: a screen words it from this
    assert screen.find(kept, number) is None
    act(w.reviewer, other, "return", answers={"target": "no"})
    assert screen.find(kept, other) is None


def test_an_ok_is_for_the_commit_whose_content_the_person_was_shown(monkeypatch, tmp_path):
    w, pushed = Intake(), []
    stood_in(monkeypatch, pushed, w)
    number = w.post(w.ann, blob(4000))
    other = commit_id(blob(4000, "b"))
    look_at(monkeypatch)
    answers = {name: "yes" for name in ("personal-data", "rights", "target", "quality")}
    kept = {}
    ok = lambda reviewed, **more: screen.act(w.reviewer, REPO, str(tmp_path), number, "ok", answers=answers, reviewed=reviewed, needed=2, kept=kept, **more)      # noqa: E731
    with pytest.raises(ValueError, match="was not shown to you"):
        ok(HEAD)                                                                                        # nothing was shown: no OK
    shown = screen.content(w.reviewer, REPO, "clone", number, kept=kept)
    assert shown["head"] == HEAD
    with pytest.raises(ValueError, match="was not shown to you"):
        ok(other)                                                                                       # the content is of the issue's commit, not of this one
    kept[(number, other)] = kept.pop((number, HEAD))                                                    # the hub showed the content of ANOTHER commit than the issue holds now
    with pytest.raises(ValueError, match="has changed since you looked"):
        ok(other)
    with pytest.raises(ValueError, match="was not shown to you"):
        ok(HEAD)
    assert not issue_intake.load(w.reviewer, REPO, number)["ok"]                                       # nothing was written
    screen.content(w.reviewer, REPO, "clone", number, kept=kept)                                         # shown again: the entry of the commit the issue holds
    assert list(kept) == [(number, HEAD)]
    assert "your OK is written" in ok(HEAD)["text"] and issue_intake.load(w.reviewer, REPO, number)["ok"][HEAD] == ["city-reviewer"]      # a matching pair is written


def test_the_report_holds_what_the_parent_had_of_a_file_the_commit_changed_in_place_and_the_citygml_files_whole(monkeypatch):
    file = lambda path, status, image=False: {"status": status, "path": path, "size": 1, "content": True, "image": image}      # noqa: E731
    found = {**report_of(facts={"files": [file("a.jpg", "M", True), file("b.jpg", "A", True), file("t.gml", "M"), file("n.gml", "A"), file("x.txt", "A")]}),
             "stored": [("a.jpg", True, "oa", "pa"), ("b.jpg", True, "ob", None), ("t.gml", False, "ot", "pt"), ("n.gml", False, "on", None)]}
    for name in ("pictures", "earlier", "data"):
        del found[name]

    @contextlib.contextmanager
    def received(_clone, _got, _checks=None):
        yield "repo", found
    monkeypatch.setattr(receiving, "received", received)
    monkeypatch.setattr(receiving, "blob", lambda _repo, name: name.encode())
    report = receiving.report("clone", {})
    assert report["pictures"] == [("a.jpg", b"oa"), ("b.jpg", b"ob")] and report["earlier"] == {"a.jpg": b"pa"}         # read by the object ids the commit's changes gave
    assert report["data"] == [("t.gml", b"pt", b"ot"), ("n.gml", None, b"on")]


def test_the_actions_are_the_commands_the_command_line_has(monkeypatch, tmp_path):
    w, pushed = Intake(), []
    stood_in(monkeypatch, pushed, w)
    number, other = w.post(w.ann, blob(4000)), w.post(w.bob, blob(4000, "b"), gid="G2")
    w.hub.head_of = lambda name: {pr.branch(number, HEAD): HEAD}.get(name, commit_id(blob(4000, "b")))
    act = lambda who, issue, action, **more: screen.act(who, REPO, str(tmp_path), issue, action, **more)   # noqa: E731
    assert act(w.reviewer, number, "ok", reviewed=HEAD)["text"] == f"your OK is written; 1 of 2 have looked: @city-reviewer"
    assert "pull request #" in act(w.second, number, "ok", reviewed=HEAD)["text"]
    pull = next(n["number"] for n in w.hub.nodes.values() if n["pull"])
    w.hub.nodes[pull]["check"] = "success"
    assert act(w.admin, number, "merge")["text"] == f"pull request #{pull} merged; the merge commit names those who looked: @city-reviewer, @city-second"
    assert act(w.reviewer, other, "return", reasons=["quality"]) == {"text": f"issue #{other} returned", "note": None}
    with pytest.raises(ValueError, match="the action delete is not known"):          # the admin's commands are not the screen's
        act(w.admin, other, "delete")
    assert set(handover_screen.ACTIONS) == {"ok", "merge", "return", "close", "dismiss"}


def test_each_point_is_a_question_with_two_answers_and_the_kit_mirrors_it(monkeypatch, tmp_path):
    w, pushed = Intake(), []
    stood_in(monkeypatch, pushed, w)
    number = w.post(w.ann, blob(4000))
    w.hub.head_of = lambda name: {pr.branch(number, HEAD): HEAD}.get(name, "")
    act = lambda action, answers, who=None, **more: screen.act(who or w.reviewer, REPO, str(tmp_path), number, action, answers=answers, **more)      # noqa: E731
    everything = ["personal-data", "rights", "target", "quality"]
    yes = {name: "yes" for name in everything}
    look_at(monkeypatch, images=[("citygml/tex/a.jpg", 640, 480, 80)], pictures=[("citygml/tex/a.jpg", b"NEW")])       # an image: all four points apply
    shown = screen.content(w.reviewer, REPO, "clone", number)
    assert [box["name"] for box in shown["boxes"]] == everything and all(box["text"] and box["reason"] for box in shown["boxes"])
    for answers in ({}, {"target": "yes"}, {**yes, "rights": "no"}, {**yes, "rights": "maybe"}):                 # not every point yes: no OK
        with pytest.raises(ValueError, match="every point is answered yes"):
            act("ok", answers, reviewed=HEAD)
    assert not [c for c in w.said(number) if "OK" in c["body"]]
    for answers in ({}, yes, {"rights": "maybe"}):                                                                # no point answered no: nothing to hand back for
        with pytest.raises(ValueError, match="answered no: there is none"):
            act("return", answers)
    with pytest.raises(ValueError, match="other than its proposer"):                                              # the proposer neither hands it back nor
        act("return", {"target": "no"}, who=w.ann)
    act("return", {"rights": "no", "target": "yes", "personal-data": "", "unknown": "no"})                          # a point not answered is no reason
    assert handover_reply.returned_reasons(w.said(number)[-1]["body"]) == ["rights"]
    other = w.post(w.bob, blob(4000, "b"), gid="G2")
    look_at(monkeypatch, images=[])                                                                               # no image: the image points do not apply
    assert [box["name"] for box in screen.content(w.reviewer, REPO, "clone", other)["boxes"]] == ["target"]
    with pytest.raises(ValueError, match="every point is answered yes"):
        screen.act(w.reviewer, REPO, str(tmp_path), other, "ok", answers={"rights": "yes"}, reviewed=commit_id(blob(4000, "b")))
    screen.act(w.reviewer, REPO, str(tmp_path), other, "return", answers={"target": "no", "rights": "no"})
    assert handover_reply.returned_reasons(w.said(other)[-1]["body"]) == ["target"]                               # an image point is no reason here
    last = w.post(w.bob, blob(4000, "c"), gid="G3")
    head = commit_id(blob(4000, "c"))
    w.hub.head_of = lambda name: {pr.branch(last, head): head}.get(name, "")
    okay = lambda who: screen.act(who, REPO, str(tmp_path), last, "ok", answers={"target": "yes", "unknown": "no"}, reviewed=head, needed=2)["text"]      # noqa: E731
    assert okay(w.reviewer).startswith("your OK is written")
    with pytest.raises(ValueError, match="you have given your OK for this commit already"):                       # a second OK of the same person is no OK
        okay(w.reviewer)
    assert okay(w.second).endswith("published; GitHub merges it by itself once its check has passed")             # the last OK: nobody decides after it


def test_a_proposal_that_is_on_no_list_any_more_is_not_shown_and_nothing_can_be_done_with_it(monkeypatch, tmp_path):
    w, pushed = Intake(), []
    stood_in(monkeypatch, pushed, w)
    look_at(monkeypatch)
    published, merged, closed, returned = (w.post(w.bob, blob(4000, c), gid=f"G{c}") for c in "abcd")
    w.hub.head_of = lambda name: {pr.branch(n, commit_id(blob(4000, c))): commit_id(blob(4000, c)) for n, c in zip((published, merged, closed, returned), "abcd")}.get(name, "")
    heads = {n: commit_id(blob(4000, c)) for n, c in zip((published, merged, closed, returned), "abcd")}
    for number in (published, merged):
        for who in (w.reviewer, w.second):
            screen.act(who, REPO, str(tmp_path), number, "ok", reviewed=heads[number])
    pull = lambda number: issue_intake.load(w.reviewer, REPO, number)["pull"]["number"]
    w.hub.check_run(pull(merged), "success")
    w.bob.rest("PATCH", f"/repos/{REPO}/issues/{closed}", {"state": "closed"})
    screen.act(w.reviewer, REPO, str(tmp_path), returned, "return", reasons=["quality"])
    assert returned not in [r["number"] for r in screen.lists(w.reviewer, REPO, "clone")["waiting"]]
    for number, fate in ((published, "merging"), (merged, "taken-in"), (closed, "closed"), (returned, "returned")):
        with pytest.raises(screen.Gone) as gone:
            screen.head(w.reviewer, REPO, number)
        assert gone.value.fate == fate and screen.FATES[fate] in str(gone.value)
        for action, more in (("ok", {"reviewed": heads[number]}), ("return", {"reasons": ["quality"]}), ("merge", {}), ("close", {})):
            with pytest.raises(ValueError):                                      # the kit refuses what is sent for it, as ever
                screen.act(w.reviewer, REPO, str(tmp_path), number, action, **more)
    w.hub.check_run(pull(published), "failure")                                  # stuck: back on the list, shown with its page
    assert screen.head(w.reviewer, REPO, published)["stuck"] == "check-failed"
    for part in (screen.content, screen.sources):                                  # the other parts refuse what is on no list as the head does
        with pytest.raises(screen.Gone):
            part(w.reviewer, REPO, "clone", returned)


def test_a_refusal_is_told_in_one_harmless_line_with_the_findings_of_the_checks_under_it():
    class Refusal(ValueError):
        checked = [("Schema", True, ["line 3\x1b[2K"])]
    told = screen.told(Refusal("the commit is refused: a\nb"))
    assert told.splitlines()[0] == "the commit is refused: a?b" and "\x1b" not in told and "Schema" in told and "line 3" in told


def test_a_row_that_a_later_send_of_its_sender_follows_is_a_notice_with_one_action_to_close_it(monkeypatch):
    look_at(monkeypatch)
    w = Intake(run=False)
    first = w.post(w.ann, blob(4000))
    w.client("bot-token").comment(REPO, first, handover_run.comment(HEAD, "b" * 40, None))      # its checks did not finish
    other = w.post(w.bob, blob(4000, "b"), gid="G2")
    second = w.post(w.ann, blob(4000, "again"))                                                  # the same sender sends the same building again
    rows = {row["number"]: row for row in screen.lists(w.reviewer, REPO, "clone")["waiting"]}
    assert (rows[first]["later"], rows[first]["state"]) == (second, "stalled") and rows[second]["later"] == 0 == rows[other]["later"]
    with pytest.raises(ValueError, match="not one that a later send"):                          # refused for anything else
        screen.act(w.reviewer, REPO, "clone", second, "dismiss")
    assert w.hub.nodes[second]["state"] == "open"
    before = len(w.said(first))
    done = screen.act(w.reviewer, REPO, "clone", first, "dismiss")
    assert done["note"] is None and len(w.said(first)) == before                                 # no comment is written
    assert (w.hub.nodes[first]["state"], w.hub.nodes[first]["state_reason"]) == ("closed", "not_planned")
    assert sorted(row["number"] for row in screen.lists(w.reviewer, REPO, "clone")["waiting"]) == sorted([second, other])      # it is off the list
    with pytest.raises(ValueError, match="is closed"):
        issue_intake.close_earlier(w.reviewer, REPO, first)
    intake_returned = w.post(w.bob, blob(4000, "c"), gid="G3")
    w.post(w.bob, blob(4000, "d"), gid="G3")
    issue_intake.return_proposal(w.reviewer, REPO, intake_returned, ["quality"])
    with pytest.raises(ValueError, match="returned: it has to be sent again"):
        screen.act(w.reviewer, REPO, "clone", intake_returned, "dismiss")


def test_a_publication_that_failed_after_the_ok_was_written_is_completed_by_the_same_person_pressing_again_and_by_anyone(monkeypatch, tmp_path):
    w, pushed = Intake(), []
    stood_in(monkeypatch, pushed, w)
    look_at(monkeypatch)
    answers = {name: "yes" for name in ("personal-data", "rights", "target", "quality")}
    ones = {1: lambda _declaration: 1, 2: lambda _declaration: 2}
    first, second = w.post(w.ann, blob(4000)), w.post(w.bob, blob(4000, "b"), gid="G2")
    heads = {first: HEAD, second: commit_id(blob(4000, "b"))}
    w.hub.head_of = lambda name: {pr.branch(n, head): head for n, head in heads.items()}.get(name, "")
    inner = receiving.git
    broken = [True]

    def git(repo, *args, check=True, **_more):
        if args[0] == "push" and broken:
            broken.pop()
            raise ValueError("the push did not go through")
        return inner(repo, *args, check=check)
    monkeypatch.setattr(receiving, "git", git)
    kept: dict = {}
    ok = lambda who, number, **more: screen.act(who, REPO, str(tmp_path), number, "ok", answers=answers, reviewed=heads[number], kept=kept, reviewers=ones[1], **more)      # noqa: E731
    for number in heads:
        screen.content(w.reviewer, REPO, "clone", number, ones[1], kept)
    with pytest.raises(ValueError, match="the push did not go through"):
        ok(w.reviewer, first)                                       # the OK line is written, the push fails
    lines = lambda number: [c for c in w.said(number) if handover_reply.OK_RE.fullmatch(c["body"])]      # noqa: E731
    assert len(lines(first)) == 1 and not [n for n in w.hub.nodes.values() if n["pull"]]
    assert "pull request #" in ok(w.reviewer, first)["text"]        # the same person presses again: the publication is completed
    assert len(lines(first)) == 1                                   # and there is no second OK line
    broken.append(True)
    with pytest.raises(ValueError, match="the push did not go through"):
        ok(w.reviewer, second)
    assert "pull request #" in ok(w.second, second)["text"] and len(lines(second)) == 1      # someone else looking later completes it, and adds no line either
    pull = next(n["number"] for n in w.hub.nodes.values() if n["pull"] and n["head"] == pr.branch(second, heads[second]))
    assert w.hub.nodes[pull]["auto"]["body"] == "Reviewed-by: city-reviewer"
    third = w.post(w.ann, blob(4000, "c"), gid="G3")
    heads[third] = commit_id(blob(4000, "c"))
    screen.content(w.reviewer, REPO, "clone", third, ones[2], kept)
    screen.act(w.reviewer, REPO, str(tmp_path), third, "ok", answers=answers, reviewed=heads[third], kept=kept, reviewers=ones[2])
    with pytest.raises(ValueError, match="you have given your OK for this commit already"):      # one of two OKs given: pressing again has nothing to do
        screen.act(w.reviewer, REPO, str(tmp_path), third, "ok", answers=answers, reviewed=heads[third], kept=kept, reviewers=ones[2])


def test_an_ok_on_the_screen_is_for_the_words_that_were_shown_and_says_whose_ok_the_words_overtook(monkeypatch, tmp_path):
    w, pushed = Intake(), []
    stood_in(monkeypatch, pushed, w)
    look_at(monkeypatch)
    number = w.post(w.ann, blob(4000))
    w.hub.head_of = lambda name: {pr.branch(number, HEAD): HEAD}.get(name, "")
    answers = {name: "yes" for name in ("personal-data", "rights", "target", "quality")}
    kept: dict = {}
    ok = lambda who, **more: screen.act(who, REPO, str(tmp_path), number, "ok", answers=answers, reviewed=HEAD, kept=kept, **more)      # noqa: E731
    screen.content(w.reviewer, REPO, "clone", number, kept=kept)
    assert "your OK is written" in ok(w.reviewer, needed=2)["text"]
    w.ann.rest("PATCH", f"/repos/{REPO}/issues/{number}", {"title": "Worded anew"})
    with pytest.raises(ValueError, match="changed after it was shown"):
        ok(w.reviewer, needed=2)                                                  # the OK is not given for words not seen (kept holds the old ones until shown again)
    screen.content(w.second, REPO, "clone", number, kept=kept)                    # shown again, with the new words
    said = ok(w.second, needed=2)["text"]
    assert "1 of 2 have looked: @city-second" in said and "changed since @city-reviewer gave an OK" in said
