# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Tests of the repository's workflow against the in-memory GitHub: what still shows
image data is taken out of sight, and nothing else is touched.
"""
from __future__ import annotations

import base64
import json
import os
import sys

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]      # the tests, the kit

from interfaces import handover_issue as fmt  # noqa: E402
from interfaces import handover_pull_request as pr  # noqa: E402
from issue_stage import issue_intake as intake  # noqa: E402
from workflow import issue_out_of_sight as out_of_sight  # noqa: E402
from workflow import pull_request_lock as lock  # noqa: E402
from fake_github import LOCKED  # noqa: E402
from intake_world import REPO, TEXT, Intake  # noqa: E402
from test_handover import blob, built, refused  # noqa: E402



# HAND-WRITTEN event payloads, after the shapes GitHub documents for its webhook events (not
# captured from a run): the fields the scripts read, and a few beside them that they must not read.
# `issues` and `issue_comment` as the repository's workflows read them today (pr-recheck.yml reads
# `github.event.issue.pull_request`); `pull_request_target` with the `pull_request` that
# scripts/pr_event.py and the analysis read (number, body, head, base). The review events are named
# here only to show that the guard leaves what it does not take; nothing in this repository reads them.
HEAD = {"ref": "intake/5-" + "a" * 40, "sha": "a" * 40, "repo": {"full_name": "someone/fork"}}
EVENTS = {
    "issues opened": {"action": "opened", "issue": {"number": 5, "body": "{data}", "user": {"login": "ann"}},
                      "sender": {"login": "ann"}},
    "issue_comment on an issue": {"action": "created", "issue": {"number": 5, "body": "text"},
                                  "comment": {"id": 9, "body": "{data}", "user": {"login": "bob"}}},
    "issue_comment on a pull request": {"action": "edited", "issue": {"number": 7, "body": "text", "pull_request": {
        "url": f"https://api.github.com/repos/{REPO}/pulls/7"}}, "comment": {"id": 9, "body": "{data}"}},
    "pull_request_target opened": {"action": "opened", "number": 7, "pull_request": {
        "number": 7, "body": "{data}", "locked": False, "head": HEAD, "base": {"ref": "main", "sha": "b" * 40}}},
    "pull_request_target edited": {"action": "edited", "number": 7, "changes": {"body": {"from": "text"}},
                                   "pull_request": {"number": 7, "body": "{data}", "head": HEAD}},
    "pull_request_review submitted": {"action": "submitted", "review": {"id": 3, "body": "{data}"},
                                      "pull_request": {"number": 7, "body": "text", "head": HEAD}},
    "pull_request_review_comment created": {"action": "created", "comment": {"id": 4, "body": "{data}", "path": "a.gml"},
                                            "pull_request": {"number": 7, "body": "text", "head": HEAD}},
}


def event(name: str, data: str) -> dict:
    """A hand-written payload of EVENTS, with `data` where it says {data}."""
    return json.loads(json.dumps(EVENTS[name]).replace("{data}", data))


def test_workflow_looks_only_where_data_can_have_come_into_sight():
    data = base64.b64encode(blob(3000)).decode()
    target = lambda name, text=data: out_of_sight.target(REPO, event(name, text))   # noqa: E731
    assert target("issues opened") == f"/repos/{REPO}/issues/5"
    assert target("issue_comment on an issue") == target("issue_comment on a pull request") == f"/repos/{REPO}/issues/comments/9"
    assert target("pull_request_target opened") == target("pull_request_target edited") == f"/repos/{REPO}/issues/7"
    for name in EVENTS:
        assert target(name, "thanks") is None, name                         # no image data: nothing to look at
    for name in ("pull_request_review submitted", "pull_request_review_comment created"):
        assert target(name) is None, name                                   # events the workflow does not take: no path of another kind's
    with_data = {"issue": {"number": 5, "body": data}, "comment": {"id": 9, "body": "thanks"}}
    assert out_of_sight.target(REPO, with_data) is None                    # a comment's event: the comment is looked at, not the issue


def test_workflow_acts_when_the_data_is_still_in_sight():
    w = Intake()
    number = w.post(w.ann, blob(273000))                             # sent with the tool: out of sight already
    assert w.acted and not any(w.acted)                              # the workflow looked each time and did nothing
    assert all(who == "ann" for who, _text in w.hub.nodes[number]["versions"])   # no rewrite of its own in the history
    del w.acted[:]
    plan = built({"tile": "T1", "gid": "G2"}, blob(4000, "half"), TEXT)
    half = w.bob.rest("POST", f"/repos/{REPO}/issues", {"title": "Update: G2", "body": plan["first"]})["number"]
    w.bob.rest("PATCH", f"/repos/{REPO}/issues/{half}", {"body": plan["texts"][0]})   # the data went in, the second edit never came
    assert w.acted == [None, f"/repos/{REPO}/issues/{half}"]
    assert w.hub.nodes[half]["body"] == fmt.rewritten(plan["texts"][0]) and not any(fmt.has_image_data(text) for text in w.in_sight())
    assert intake.load(w.admin, REPO, half)["cargo"] == blob(4000, "half")              # and the intake still reads it


def test_only_a_text_that_is_gone_is_taken_for_gone_and_any_other_failure_fails_the_job():
    from shared.gh_client import GitHubError
    from test_handover import refused

    class Answering:
        def __init__(self, status):
            self.status, self.written = status, []

        def rest(self, method, path, payload=None):
            if method == "GET":
                raise GitHubError(self.status, "as GitHub answered")
            self.written.append(path)
    event = {"issue": {"number": 5, "body": base64.b64encode(blob(3000)).decode()}}
    for status in (404, 410):
        gone = Answering(status)
        assert out_of_sight.run(event, REPO, gone) is None and gone.written == []  # deleted in the meantime: nothing to hide
    for status in (500, 502, 403):                                                 # GitHub failed or refused: the data may still be in sight
        refused(lambda: out_of_sight.run(event, REPO, Answering(status)), str(status))


def test_text_only_issue_is_left_alone():
    w = Intake()
    number = w.bob.rest("POST", f"/repos/{REPO}/issues", {"title": "entrance", "body": "It moved north in 2025."})["number"]
    w.ann.comment(REPO, number, "Confirmed on site.")
    assert w.hub.nodes[number]["body"] == "It moved north in 2025." and w.acted == [None, None]
    assert w.numbers() == []


def test_a_proposal_needs_the_run_on_its_issue():
    w = Intake(workflow=False)                         # no workflow runs, and still nothing is in sight
    number = w.post(w.ann, blob(273000))
    assert w.hub.nodes[number]["body"].endswith(fmt.PLACEHOLDER) and not any(fmt.has_image_data(text) for text in w.in_sight())
    assert w.numbers() == [number] and intake.load(w.admin, REPO, number)["kind"] == "proposal"
    refused(lambda: w.take(w.admin, number), "no result")           # nothing is published without the run's success
    assert w.pushed == []


def test_an_image_posted_without_the_tool_is_taken_out_of_sight():
    w = Intake()
    b64 = base64.b64encode(b"\xff\xd8\xff\xe0" + blob(30000)).decode()
    wrapped = "\n".join(b64[i:i + 76] for i in range(0, len(b64), 76))
    number = w.bob.rest("POST", f"/repos/{REPO}/issues", {"title": "look", "body": "my photo of the east wall\n\n" + wrapped})["number"]
    assert w.hub.nodes[number]["body"] == fmt.PLACEHOLDER and w.acted == [f"/repos/{REPO}/issues/{number}"]
    assert w.numbers() == [number]                                       # and it waits for the city's people


def published(w: Intake) -> int:
    """A proposal taken up by the city (one look, as the world's city declares): the number of its pull request."""
    return w.take(w.reviewer, w.post(w.ann, blob(4000)))["pull"]


def test_a_pull_request_is_locked_when_it_is_opened_and_its_texts_are_guarded():
    w = Intake()
    pull = published(w)
    assert w.hub.nodes[pull]["locked"]                                       # the intake opened it; the workflow locked it
    data = base64.b64encode(b"\xff\xd8\xff\xe0" + blob(30000)).decode()
    refused(lambda: w.bob.comment(REPO, pull, "my photo\n\n" + data), "locked")    # who may not write cannot comment at all
    said = w.reviewer.comment(REPO, pull, "the photo the proposer sent\n\n" + data)    # the city's people still can
    # ... and the guard cannot rewrite a comment in a locked pull request conversation (GitHub, 2026-11-29): the job ends
    # red, and the data stays in sight until one of the city's people takes it away
    assert w.hub.comments[said["id"]]["body"].endswith(data) and w.acted[-1] is None
    assert w.failed == [("issue_out_of_sight", "403 " + LOCKED)]
    refused(lambda: out_of_sight.run({"issue": {"number": pull}, "comment": said}, REPO, w.client("bot-token")), "403 " + LOCKED)
    refused(lambda: w.client("bot-token").comment(REPO, pull, "a report"), "403 " + LOCKED)       # nor can the bot write a comment of its own there
    w.second.rest("PATCH", f"/repos/{REPO}/issues/{pull}", {"body": w.hub.nodes[pull]["body"] + "\n![east wall](data:image/png;base64,AAAA)"})
    assert w.acted[-1] == f"/repos/{REPO}/issues/{pull}" and len(w.failed) == 1                    # the pull request's own text it can rewrite
    assert [text for text in w.in_sight() if fmt.has_image_data(text)] == [w.hub.comments[said["id"]]["body"]]
    w.reviewer.rest("PATCH", f"/repos/{REPO}/issues/comments/{said['id']}", {"body": "the photo is with the proposal"})
    assert not any(fmt.has_image_data(text) for text in w.in_sight())                               # a person who may write puts it right


def test_a_pull_request_s_text_with_an_image_keeps_the_closing_line_and_stays_tied():
    w = Intake()
    pull = published(w)
    number = int(pr.CLOSES_RE.search(w.hub.nodes[pull]["body"]).group(1))
    head = pr.closing(w.hub.nodes[pull]["body"])[0]
    for newline in ("\n", "\r\n"):                                          # GitHub's editor writes \r\n
        text = (head + "my photo\n\n![east wall](data:image/png;base64,AAAA)").replace("\n", newline)
        w.second.rest("PATCH", f"/repos/{REPO}/issues/{pull}", {"body": text})
        now = w.hub.nodes[pull]["body"]
        assert now == head.replace("\n", newline) + fmt.PLACEHOLDER and pr.tied(number, now) and w.acted[-1] == f"/repos/{REPO}/issues/{pull}"
    assert w.numbers() == [] and not any(fmt.has_image_data(text) for text in w.in_sight())   # still taken up: not offered again


def test_a_text_that_does_not_begin_with_the_closing_line_goes_whole():
    data = "my photo\n\n![east wall](data:image/png;base64,AAAA)"
    made = intake.description(12, {"text": ""})
    assert out_of_sight.kept(data, True) == fmt.PLACEHOLDER                  # a pull request one of the city's people opened by hand
    assert out_of_sight.kept("note\n" + made + data, True) == fmt.PLACEHOLDER    # the closing line not at the start
    assert out_of_sight.kept(made + data, False) == fmt.rewritten(made + data) == fmt.PLACEHOLDER   # an issue or a comment: as before
    w = Intake()
    number = w.reviewer.rest("POST", f"/repos/{REPO}/pulls", {"title": "t", "head": "main", "body": "Closes #3\n" + data})["number"]
    assert w.hub.nodes[number]["body"] == fmt.PLACEHOLDER and w.acted[-1] == f"/repos/{REPO}/issues/{number}"


def test_the_lock_reads_only_the_number_and_leaves_a_locked_pull_request_alone():
    class Recording:
        def __init__(self, locked):
            self.locked, self.asked = locked, []

        def rest(self, method, path, payload=None):
            self.asked.append((method, path, payload))
            return {"number": 7, "locked": self.locked} if method == "GET" else None
    for name in ("pull_request_target opened", "pull_request_target edited"):
        gh = Recording(False)
        assert lock.run(event(name, "text"), REPO, gh) == f"/repos/{REPO}/issues/7/lock"
        assert gh.asked == [("GET", f"/repos/{REPO}/issues/7", None), ("PUT", f"/repos/{REPO}/issues/7/lock", {})]
    gh = Recording(True)
    assert lock.run(event("pull_request_target opened", "text"), REPO, gh) is None and [m for m, _p, _x in gh.asked] == ["GET"]
    gh = Recording(False)
    assert lock.run({"pull_request": {"number": 7}}, REPO, gh)               # no head, no base: the number is all it needs


def test_the_lock_fails_the_job_when_the_token_may_not_lock():
    w = Intake(workflow=False)
    number = w.reviewer.rest("POST", f"/repos/{REPO}/pulls", {"title": "t", "head": "main", "body": "x"})["number"]
    refused(lambda: lock.run({"pull_request": {"number": number}}, REPO, w.bob), "403")
    assert not w.hub.nodes[number]["locked"]
    assert lock.run({"pull_request": {"number": number}}, REPO, w.client("bot-token")) and w.hub.nodes[number]["locked"]
