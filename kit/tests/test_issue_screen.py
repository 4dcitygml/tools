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
from workflow import issue_run  # noqa: E402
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


def test_each_open_proposal_is_on_the_page_of_its_step_and_every_one_is_on_the_record(monkeypatch):
    look_at(monkeypatch)
    w = Intake()
    w.reviewers = 1                                                                 # one OK publishes here; the pages are those of a city of two
    names = ("none", "one", "cut", "pending", "passed", "conflict", "failed", "over", "returned", "left")
    n = {name: w.post(w.ann, blob(4000, name), gid=f"G-{name}", title="One\x1b[2K" if name == "none" else None) for name in names}
    w.reviewer.comment(REPO, n["one"], w.ok(n["one"]))                              # one OK of two
    for who in (w.reviewer, w.second):                                              # every OK given, and the pull request never made
        who.comment(REPO, n["cut"], w.ok(n["cut"]))
    pull = {name: w.take(w.reviewer, n[name])["pull"] for name in ("pending", "passed", "conflict", "failed", "over", "left")}
    w.hub.check_run(pull["passed"], "success")
    w.hub.nodes[pull["conflict"]].update(check="success", conflicting=True)
    w.hub.check_run(pull["failed"], "failure")
    w.hub.close_pull(pull["over"], merged=False)                                     # closed without a merge, its issue stays open
    w.ann.rest("PATCH", f"/repos/{REPO}/issues/{n['left']}", {"state": "closed"})      # its copy left open on a closed issue
    issue_intake.return_proposal(w.reviewer, REPO, n["returned"], ["quality"])
    open_pulls = w.reviewer.rest("GET", f"/repos/{REPO}/pulls?state=open&per_page=50")
    got = screen.lists(w.reviewer, REPO, "clone", lambda _declaration: 2, open_pulls)
    json.dumps(got)                                                                  # plain data
    numbered = lambda rows: [row["number"] for row in rows]                          # noqa: E731
    assert [numbered(page) for page in got["person"]] == [[n["none"]], [n["cut"], n["one"]]]      # person n: n-1 OKs given; every OK given: the last page
    assert [(row["looked"], row["needed"], row["unfinished"]) for row in got["person"][1]] == [(2, 2, True), (1, 2, False)]
    first = got["person"][0][0]
    assert set(first) == set(screen.ROW) == set(handover_screen.ROW)
    assert (first["title"], first["run"], first["tile"], first["gid"], first["kind"], first["author"], first["check"]) == ("One?[2K", "success", "T1", "G-none", "proposal", "ann", "")
    assert [(row["number"], row["check"], row["conflict"], row["mergeable"]) for row in got["final"]] == [
        (n["failed"], "failed", False, False), (n["conflict"], "passed", True, False), (n["passed"], "passed", False, True),
        (n["pending"], "pending", False, False)]          # every open copy: a failed check or a conflict is closed there, a pending one waits
    assert got["maintenance"] == [{"number": n["failed"], "pull": pull["failed"], "case": "check-failed", "does": "close"},
                                  {"number": n["over"], "pull": pull["over"], "case": "over", "does": "close"},
                                  {"number": n["left"], "pull": pull["left"], "case": "left-open", "does": "let-go"}]
    assert set(handover_screen.MAINTENANCE) == {"left-open", "check-failed", "over", "returned"} and set(got) == set(handover_screen.PAGES)
    assert numbered(got["record"]) == sorted(n.values(), reverse=True) and got["cursor"] is None and got["skipped"] == []
    record = {row["number"]: row for row in got["record"]}
    assert {name: (record[n[name]]["progress"], record[n[name]]["open"]) for name in names} == {
        "none": ("passed", True), "one": ("passed", True), "cut": ("passed", True), "pending": ("running", True), "passed": ("passed", True),
        "conflict": ("passed", True), "failed": ("to-fix", True), "over": ("passed", True), "returned": ("passed", True), "left": ("running", False)}
    assert got["open"] == len(names) - 1                                             # the open proposals: all but the closed one
    w.ann.rest("PATCH", f"/repos/{REPO}/issues/{n['none']}", {"state": "closed"})
    w.bob.comment(REPO, n["none"], "![x](https://example.invalid/x.jpg)")             # something to clean up on a closed issue
    assert numbered(screen.lists(w.reviewer, REPO, "clone", lambda _declaration: 2)["person"][0]) == []
    assert issue_intake.intake_list(w.admin, REPO)[1] and issue_intake.intake_list(w.admin, REPO, closed=False)[1] == []      # the screen does not read what is closed for the steps


def test_a_city_of_one_person_has_one_page_for_its_people_and_a_cut_publication_is_on_it(monkeypatch):
    look_at(monkeypatch)
    w = Intake()
    first, second = w.post(w.ann, blob(4000)), w.post(w.bob, blob(4000, "b"), gid="G2")
    w.reviewer.comment(REPO, second, w.ok(second))                                 # its one OK given and no pull request: the publication was cut
    got = screen.lists(w.reviewer, REPO, "clone", lambda _declaration: 1)
    assert [[(row["number"], row["looked"], row["unfinished"]) for row in page] for page in got["person"]] == [[(second, 1, True), (first, 0, False)]]
    assert (got["final"], got["maintenance"], got["open"]) == ([], [], 2)


def test_the_record_is_read_fifty_issues_at_a_time_with_a_cursor_and_the_open_proposals_are_counted(monkeypatch):
    look_at(monkeypatch)
    w = Intake()
    oldest = w.post(w.ann, blob(4000))
    for count in range(50):                                                         # issues that are no proposal: no row, on no page
        w.bob.rest("POST", f"/repos/{REPO}/issues", {"title": f"Question {count}", "body": "A question."})
    newest = w.post(w.ann, blob(4000, "b"), gid="G2")
    w.ann.rest("PATCH", f"/repos/{REPO}/issues/{oldest}", {"state": "closed"})
    assert "issues(first:50," in issue_intake.LIST_Q
    first = screen.lists(w.reviewer, REPO, "clone")
    assert [(row["number"], row["open"]) for row in first["record"]] == [(newest, True)] and first["cursor"]
    assert (first["open"], first["skipped"]) == (1, [])
    later = screen.lists(w.reviewer, REPO, "clone", cursor=first["cursor"])
    assert [(row["number"], row["open"]) for row in later["record"]] == [(oldest, False)] and later["cursor"] is None and later["open"] == 1


def test_one_proposal_is_handed_in_parts_the_head_from_github_alone_then_what_its_commit_brings(monkeypatch):
    w = Intake()
    number = w.post(w.ann, blob(4000))
    facts = {"message": "Update\n‮evil", "files": [{"status": "M", "path": "citygml/tex/a.jpg", "size": 3}]}
    look_at(monkeypatch, facts=facts, texts=[("citygml/a.gml", [("<n>Old</n>", "<n>New\x1b</n>"), ("", "<n>Added</n>")])], images=[("citygml/tex/a.jpg", 640, 480, 80)],
            pictures=[("citygml/tex/a.jpg", b"NEW")], earlier={"citygml/tex/a.jpg": b"OLD"}, data=[("citygml/a.gml", b"<a/>", b"<b/>")], alerts=["look at it enlarged"], problems=["a problem"])
    monkeypatch.setattr(receiving, "report", lambda *_a: pytest.fail("the head receives nothing"))      # no bundle, no git: GitHub alone
    head = screen.head(w.reviewer, REPO, number)
    assert set(head) == set(screen.HEAD) == set(handover_screen.HEAD) and "needed" not in head           # the list's row holds `needed`
    assert (head["head"], head["oks"], head["run"], head["tile"], head["gid"], head["pull"]) == (HEAD, [], "success", "T1", "G1", None)
    assert "rights" not in head                                           # the rights text is the commit's: it comes with the content
    assert head["result"] and head["description"]
    look_at(monkeypatch, rights="rights v2", facts=facts, texts=[("citygml/a.gml", [("<n>Old</n>", "<n>New\x1b</n>"), ("", "<n>Added</n>")])], images=[("citygml/tex/a.jpg", 640, 480, 80)],
            pictures=[("citygml/tex/a.jpg", b"NEW")], earlier={"citygml/tex/a.jpg": b"OLD"}, data=[("citygml/a.gml", b"<a/>", b"<b/>")], alerts=["look at it enlarged"], problems=["a problem"])
    shown = screen.content(w.reviewer, REPO, "clone", number, reviewers=lambda _declaration: 3)
    assert set(shown) == set(screen.CONTENT) == set(handover_screen.CONTENT)
    assert set(shown) | set(head) == set(handover_screen.HEAD) | set(handover_screen.CONTENT) and shown["needed"] == 3
    assert shown["rights"] == "rights v2" and shown["message"] == "Update\n?evil" and shown["changes"] == [{"path": "citygml/a.gml", "places": [("<n>Old</n>", "<n>New?</n>"), ("", "<n>Added</n>")]}]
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
    assert published["outcome"] == "published"                                                           # said as data: a screen words it from this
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
    assert act(w.reviewer, other, "return", reasons=["quality"]) == {"text": f"issue #{other} returned", "note": None, "outcome": "return",
                                                                     "said": [{"code": "returned", "values": {"number": other}, "text": f"issue #{other} returned"}]}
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
    assert okay(w.second).endswith(screen.PUBLISHED)                                                          # the last OK publishes; the merge is a person's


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
    pull = lambda number: issue_intake.load(w.reviewer, REPO, number)["pull"]["number"]      # noqa: E731
    w.hub.check_run(pull(merged), "success")
    screen.act(w.admin, REPO, str(tmp_path), merged, "merge")                       # taken in by a person
    w.bob.rest("PATCH", f"/repos/{REPO}/issues/{closed}", {"state": "closed"})
    screen.act(w.reviewer, REPO, str(tmp_path), returned, "return", reasons=["quality"])
    pages = screen.lists(w.reviewer, REPO, "clone")
    assert returned not in [row["number"] for page in (*pages["person"], pages["final"]) for row in page]
    assert screen.head(w.reviewer, REPO, published)["check"] == "pending"          # its check runs: on the final look, waiting
    assert published in [row["number"] for row in pages["final"]]
    for number, fate in ((merged, "taken-in"), (closed, "closed"), (returned, "returned")):
        with pytest.raises(screen.Gone) as gone:
            screen.head(w.reviewer, REPO, number)
        assert gone.value.fate == fate and screen.FATES[fate] in str(gone.value)
        for action, more in (("ok", {"reviewed": heads[number]}), ("return", {"reasons": ["quality"]}), ("merge", {}), ("close", {})):
            with pytest.raises(ValueError):                                      # the kit refuses what is sent for it, as ever
                screen.act(w.reviewer, REPO, str(tmp_path), number, action, **more)
    w.hub.check_run(pull(published), "failure")                                  # its check failed: a case of the maintenance walk, shown with its page
    assert screen.head(w.reviewer, REPO, published)["check"] == "failed"
    for part in (screen.content, screen.sources):                                  # the other parts refuse what is on no list as the head does
        with pytest.raises(screen.Gone):
            part(w.reviewer, REPO, "clone", returned)


def test_every_code_the_issue_stage_gives_is_laid_down_and_carried_with_its_english():
    import re
    from issue_stage import issue_showing
    kit = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    source = "".join(open(os.path.join(kit, "issue_stage", name), encoding="utf-8").read() for name in ("issue_intake.py", "issue_screen.py", "issue_receiving.py"))
    given = set(re.findall(r'(?:Refused|Said|NotReady)\("([a-z-]+)"', source)) | set(issue_intake._NOT_PASSED_CODE.values())
    given |= {"too-much"} | {"gone-" + fate for fate in screen.FATES} | {"not-shown-" + what for what in ("return", "line")}
    assert given - {"not-shown-", "gone-"} == set(handover_screen.SAID)
    refused = issue_showing.Refused("is-closed", issue_intake._IS_CLOSED, number=7)
    assert isinstance(refused, ValueError) and refused.parts == [{"code": "is-closed", "values": {"number": 7}, "text": str(refused)}] and "#7" in str(refused)
    note = issue_showing.Said.joined(issue_showing.Said("not-shown-return", issue_intake._NOT_SHOWN, what="return"), None,
                                     issue_showing.Said("branch-stays", "branch {branch}", branch="b"))
    assert note.endswith(" branch b") and [part["code"] for part in note.parts] == ["not-shown-return", "branch-stays"]
    assert issue_showing.Said.joined(None) is None


def test_a_refusal_is_told_in_one_harmless_line_with_the_findings_of_the_checks_under_it():
    class Refusal(ValueError):
        checked = [("Schema", True, ["line 3\x1b[2K"])]
    told = screen.told(Refusal("the commit is refused: a\nb"))
    assert told.splitlines()[0] == "the commit is refused: a?b" and "\x1b" not in told and "Schema" in told and "line 3" in told


def test_a_row_that_a_later_send_of_its_sender_follows_is_a_notice_with_one_action_to_close_it(monkeypatch):
    look_at(monkeypatch)
    w = Intake(run=False)
    first = w.post(w.ann, blob(4000))
    w.client("bot-token").comment(REPO, first, handover_run.comment(HEAD, "b" * 40, None, issue_run._of_a_proposal))      # its checks did not finish
    other = w.post(w.bob, blob(4000, "b"), gid="G2")
    second = w.post(w.ann, blob(4000, "again"))                                                  # the same sender sends the same building again
    rows = {row["number"]: row for row in screen.lists(w.reviewer, REPO, "clone")["record"]}
    assert (rows[first]["later"], rows[first]["state"]) == (second, "stalled") and rows[second]["later"] == 0 == rows[other]["later"]
    with pytest.raises(ValueError, match="not one that a later send"):                          # refused for anything else
        screen.act(w.reviewer, REPO, "clone", second, "dismiss")
    assert w.hub.nodes[second]["state"] == "open"
    before = len(w.said(first))
    done = screen.act(w.reviewer, REPO, "clone", first, "dismiss")
    assert done["note"] is None and len(w.said(first)) == before                                 # no comment is written
    assert (w.hub.nodes[first]["state"], w.hub.nodes[first]["state_reason"]) == ("closed", "not_planned")
    assert sorted(row["number"] for row in screen.lists(w.reviewer, REPO, "clone")["record"] if row["open"]) == sorted([second, other])      # it is closed
    with pytest.raises(ValueError, match="is closed"):
        issue_intake.close_earlier(w.reviewer, REPO, first)
    intake_returned = w.post(w.bob, blob(4000, "c"), gid="G3")
    w.post(w.bob, blob(4000, "d"), gid="G3")
    issue_intake.return_proposal(w.reviewer, REPO, intake_returned, ["quality"])
    with pytest.raises(ValueError, match="returned: it has to be sent again"):
        screen.act(w.reviewer, REPO, "clone", intake_returned, "dismiss")


def test_an_issue_that_is_not_whole_is_no_row_and_no_later_send_of_an_older_proposal(monkeypatch):
    look_at(monkeypatch)
    w = Intake()
    first = w.post(w.ann, blob(4000))
    w.cut(w.ann)                                                                 # the same sender, the same building, later, and not whole
    assert [(row["number"], row["later"]) for row in screen.lists(w.reviewer, REPO, "clone")["record"]] == [(first, 0)]


def test_a_proposal_is_not_dismissed_for_an_issue_that_is_not_whole(monkeypatch):
    look_at(monkeypatch)
    w = Intake()
    first = w.post(w.ann, blob(4000))
    w.cut(w.ann)
    with pytest.raises(ValueError, match="not one that a later send"):
        screen.act(w.reviewer, REPO, "clone", first, "dismiss")


def test_a_publication_that_failed_after_the_ok_was_written_is_completed_by_the_same_person_pressing_again_and_by_anyone(monkeypatch, tmp_path):
    w, pushed = Intake(), []
    stood_in(monkeypatch, pushed, w)
    look_at(monkeypatch)
    answers = {name: "yes" for name in ("personal-data", "rights", "target", "quality")}
    ones = {1: lambda _declaration: 1}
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
    assert w.hub.nodes[pull]["state"] == "open" and not w.hub.nodes[pull]["merged"]            # published, not merged
    # a second OK of the same person is no OK: held by test_each_point_is_a_question_with_two_answers_and_the_kit_mirrors_it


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


def test_the_list_names_the_issues_that_could_not_be_read(monkeypatch):
    look_at(monkeypatch)
    w = Intake()
    number, other = w.post(w.ann, blob(4000)), w.post(w.bob, blob(4000, "b"), gid="G2")
    w.hub.edit_page_size = 1                                                      # one version a page: a long history is many requests
    note = w.ann.comment(REPO, number, "a note")                                  # the proposer's own comment, edited often
    for n in range(8):
        w.ann.rest("PATCH", f"/repos/{REPO}/issues/comments/{note['id']}", {"body": f"a note {n}"})
    monkeypatch.setattr(issue_intake, "EDIT_REQUESTS", 3)
    got = screen.lists(w.reviewer, REPO, "clone")
    assert got["skipped"] == [number] and [row["number"] for row in got["person"][0]] == [other]


def test_a_crowded_issue_is_on_no_page_and_its_number_is_named(monkeypatch):
    look_at(monkeypatch)
    w = Intake()
    number, other = w.post(w.ann, blob(4000)), w.post(w.bob, blob(4000, "b"), gid="G2")      # each holds one comment: its run's result
    monkeypatch.setattr(issue_intake, "COMMENTS", 1)
    w.reviewer.comment(REPO, number, w.ok(number))                                # one comment more than is read of a conversation: an OK
    got = screen.lists(w.reviewer, REPO, "clone")
    assert got["skipped"] == [number] and [row["number"] for row in got["person"][0]] == [other]
    assert [row["number"] for row in got["record"]] == [other] and got["open"] == 1


