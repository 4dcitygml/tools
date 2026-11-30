# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Tests of the proposer's entry on a send, against the in-memory GitHub: what an
application is told when a send stops, wherever it stops. (The entry on a request for the
state is in test_proposal_status.py; a whole send with git is run in test_issue_receiving_git.py.)
"""
from __future__ import annotations

import http.client
import os
import sys

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]      # the tests, the kit

from interfaces import handover_app as app  # noqa: E402
from interfaces import handover_issue as fmt  # noqa: E402
from issue_stage import issue_intake as intake  # noqa: E402
from proposer import propose  # noqa: E402
from shared.gh_client import GitHubError  # noqa: E402
from intake_world import REPO, Intake  # noqa: E402
from test_handover import blob, commit_id  # noqa: E402


def send(who, cargo: bytes = blob(273000), text: str = "One value.\n", repo: str = REPO, reason: "str | None" = "Seen on site.", **earlier) -> list:
    """Every reply to one send, each as interface A lays it down; the bundle is stood in for (no git here)."""
    replies: list = []
    real, propose.make_bundle = propose.make_bundle, lambda _clone, _base, _branch: (cargo, commit_id(cargo))
    try:
        propose.run({"op": "send", "id": "r1", "repository": repo, "proposal": {"clone": "/kit/city", "branch": "b", "title": "Update: G1", "text": text,
                                                                                             **({} if reason is None else {"reason": reason})}, **earlier},
                    who, replies.append, sleep=lambda _seconds: None)
    finally:
        propose.make_bundle = real
    assert all(app.check(reply["kind"], reply) == reply for reply in replies)
    return replies


def test_a_send_that_stops_after_the_issue_exists_is_told_with_its_receipt():
    for writes in (1, 3, 7, 9):                        # at the first comment, at a later one, at the body's data, at a comment's
        w = Intake()
        w.hub.writes_left = writes
        replies = send(w.ann)
        (number,) = list(w.hub.nodes)
        assert replies[-1]["code"] == app.UNKNOWN and replies[-1]["receipt"] == number, (writes, replies[-1])    # not "nothing was sent"
        assert {"kind": "progress", "id": "r1", "stage": "waiting", "receipt": number, "seconds": 120, "parts": 6} in replies
    w = Intake()
    assert send(w.ann)[-1] == {"kind": "sent", "id": "r1", "receipt": 1, "commit": commit_id(blob(273000))}


def test_a_send_whose_creating_request_got_no_answer_is_not_told_that_nothing_was_sent():
    for broken in ({"writes_left": 0}, {"out_of_order": "/issues"}):
        w = Intake()
        vars(w.hub).update(broken)
        last = send(w.ann)[-1]
        assert last["code"] == app.UNKNOWN and "receipt" not in last and "may exist" in last["message"], last
    for broken in (http.client.IncompleteRead(b""), http.client.BadStatusLine("x")):      # the entry never raises for what GitHub does
        w = Intake()
        cut = w.client("t-ann")

        def lost(path, token, method="GET", payload=None, broken=broken):
            raise broken
        cut.call = lost
        assert send(cut)[-1]["code"] == app.UNKNOWN
        said: list = []
        propose.run({"op": "status", "id": "r2", "repository": REPO, "receipt": 1}, cut, said.append)
        assert said[0]["code"] == app.GITHUB                                               # asking creates nothing


def test_what_is_refused_before_anything_is_created_says_that_nothing_was_sent():
    w = Intake()
    assert send(w.client("not a token"))[-1]["code"] == app.GITHUB                         # GitHub said no
    for text in ("see " + fmt.MARK, "word " * 14000):                                      # the kit says no: a mark, too long
        assert send(w.ann, text=text)[-1]["code"] == app.REFUSED
    asked: list = []
    cut = w.client("t-ann")

    def no_address(path, token, method="GET", payload=None):
        asked.append(path)
        raise http.client.InvalidURL("URL can't contain control characters")
    cut.call = no_address
    for repo in ("owner/na me", "owner", "owner/repo/x"):                                  # not owner/name: the request is not valid,
        assert send(cut, repo=repo) == [{"kind": "error", "id": "r1", "code": app.INVALID,
                                         "message": f"send: 'repository' holds {repo!r}, which is not what it must be (The city repository, as owner/name)"}]
        said: list = []
        propose.run({"op": "status", "id": "r2", "repository": repo, "receipt": 1}, cut, said.append)
        assert said[0]["code"] == app.INVALID
    assert not asked and not w.hub.nodes                                                   # and nothing is asked of GitHub for it
    assert send(cut)[-1]["code"] == app.REFUSED and asked                                  # an address that cannot be asked, found on the way


def test_the_reason_is_a_field_of_its_own_and_nothing_is_sent_without_it():
    w = Intake()
    (missing,) = send(w.ann, reason=None)                                  # an application of before: the reason in the text, no field
    assert (missing["code"], missing["message"]) == (app.INVALID, "proposal: 'reason' is missing")
    for text, reason in (("One value.\n", ""), ("One value.\n", " \n"), ("## Why <!--sec:reason-->\n\nSeen.\n", ""),
                         ("## Why <!--sec:reason-->\n\nSeen.\n", "Seen on site.")):
        last = send(w.ann, text=text, reason=reason)[-1]
        assert last["code"] == app.REFUSED and "`reason`" in last["message"], last
    assert not w.hub.nodes and not w.hub.writes                            # nothing was written for any of them
    assert send(w.ann)[-1]["kind"] == "sent"
    assert fmt.laid_out(fmt.words("t", "One value.\n", "Seen on site.")) in w.hub.nodes[1]["versions"][0][1]


def test_a_proposal_too_large_is_told_with_its_size_and_the_limit_and_nothing_is_written():
    w = Intake()
    last = send(w.ann, cargo=blob(600000))[-1]
    assert (last["code"], last["size"], "at most 10" in last["message"]) == (app.REFUSED, 600000, True), last
    assert 0 < last["limit"] < 600000 and not w.hub.nodes and not w.hub.writes


def test_an_answer_that_says_done_and_lacks_what_it_must_hold_is_an_error_reply_and_no_exception():
    w = Intake()
    for answer in ({}, [], None, {"number": 7}, "done"):                # 201, and no issue number, or no node id, in it
        odd = w.client("t-ann")
        odd.call = lambda path, token, method="GET", payload=None, answer=answer: (201, answer, {})
        last = send(odd)[-1]
        assert last["code"] == app.UNKNOWN and "did not hold what it must" in last["message"], (answer, last)      # it may exist
    for answer in ({}, {"data": None}, {"data": {}}, {"data": {"repository": None}}, {"data": {"repository": {"issue": {}}}},
                   {"data": {"repository": {"issue": {"body": "x", "author": None, "closedByPullRequestsReferences": {"nodes": [{}]}}}}}):
        odd = w.client("t-ann")
        odd.call = lambda path, token, method="GET", payload=None, answer=answer: (200, answer, {})
        said: list = []
        propose.run({"op": "status", "id": "r2", "repository": REPO, "receipt": 1}, odd, said.append)
        assert len(said) == 1 and said[0]["code"] == app.GITHUB and "did not hold what it must" in said[0]["message"], (answer, said)


# ---- a send that follows an earlier one (BC13, decided points 3 and 4) -------------------------------------------------------
SINCE = "2026-11-29T10:00:00Z"
LATER = blob(4000, "later")


def test_before_a_second_send_of_unknown_outcome_the_kit_looks_whether_the_earlier_one_arrived():
    w = Intake()
    first = send(w.ann, blob(4000, "first"))[-1]
    assert first["kind"] == "sent" and len(w.hub.nodes) == 1
    asked: list = []
    plain = w.ann.gql
    w.ann.gql = lambda query, *repo, **variables: (asked.append(variables.get("q")), plain(query, *repo, **variables))[1]
    again = send(w.ann, blob(4000, "first"), earlier=first["commit"], earlier_time=SINCE)[-1]
    assert again == {"kind": "sent", "id": "r1", "receipt": first["receipt"], "commit": first["commit"], "arrived": first["receipt"]}
    assert len(w.hub.nodes) == 1                                              # arrived: nothing was sent
    assert asked == [f"repo:{REPO} author:ann type:issue created:>=2026-11-28"]      # one search of this account's issues, from the day before (a copy is stamped after the send)
    local = send(w.ann, blob(4000, "first"), earlier=first["commit"], earlier_time="2026-11-29T08:00:00+09:00")[-1]       # a time of Japan: 2026-11-28T23:00:00Z
    assert local["kind"] == "sent" and local["arrived"] == first["receipt"] and asked[-1].endswith("created:>=2026-11-27")
    other = send(w.ann, LATER, earlier=commit_id(b"never sent"), earlier_time=SINCE)[-1]     # not found: it is sent
    assert other["kind"] == "sent" and "arrived" not in other and len(w.hub.nodes) == 2
    unseen = send(w.bob, LATER, earlier=first["commit"], earlier_time=SINCE)[-1]             # an issue of someone else is not this proposer's
    assert unseen["kind"] == "sent" and "arrived" not in unseen


def test_a_corrected_commit_after_an_earlier_send_that_arrived_and_was_returned_is_sent_and_the_earlier_issue_is_closed():
    w = Intake()
    first = send(w.ann, blob(4000, "first"))[-1]                                 # arrived; the reply was lost: the application kept no receipt
    intake.return_proposal(w.reviewer, REPO, first["receipt"], ["quality"])
    again = send(w.ann, LATER, earlier=first["commit"], earlier_time=SINCE)[-1]       # the corrected commit is another one
    assert again["kind"] == "sent" and "arrived" not in again and again["commit"] == commit_id(LATER) and len(w.hub.nodes) == 2
    assert again["receipt"] != first["receipt"] and again["closed"] == first["receipt"]
    assert (w.hub.nodes[first["receipt"]]["state"], w.hub.nodes[first["receipt"]]["state_reason"]) == ("closed", "not_planned")
    same = send(w.ann, LATER, earlier=first["commit"], earlier_time=SINCE)[-1]        # the corrected commit sent once more, the reply lost again
    assert same == {"kind": "sent", "id": "r1", "receipt": again["receipt"], "commit": again["commit"], "arrived": again["receipt"]} and len(w.hub.nodes) == 2


def test_the_same_commit_sent_again_after_a_send_cut_short_is_sent_and_not_told_to_have_arrived():
    w = Intake()
    cargo = blob(273000)                                                         # several parts: the issue can hold the head and still lack data
    w.hub.writes_left = 7                                                        # the send stops after the body's data, before the comments'
    cut = send(w.ann, cargo)[-1]
    w.hub.writes_left, w.hub.down = None, False                                  # the connection is back
    (stopped,) = list(w.hub.nodes)
    assert cut["kind"] == "error" and cut["receipt"] == stopped and intake.load(w.admin, REPO, stopped)["kind"] == "incomplete"
    again = send(w.ann, cargo, earlier=commit_id(cargo), earlier_time=SINCE)[-1]       # the very commit, as the kit's command line sends it
    assert again["kind"] == "sent" and "arrived" not in again and again["commit"] == commit_id(cargo)
    assert again["receipt"] != stopped and len(w.hub.nodes) == 2 and intake.load(w.admin, REPO, again["receipt"])["kind"] == "proposal"
    assert "closed" in again or "not_closed" in again                           # the incomplete one is dealt with by the closing step, which says what came of it
    same = send(w.ann, cargo, earlier=commit_id(cargo), earlier_time=SINCE)[-1]        # now the issue is whole: this is "arrived"
    assert same == {"kind": "sent", "id": "r1", "receipt": again["receipt"], "commit": again["commit"], "arrived": again["receipt"]} and len(w.hub.nodes) == 2


def watched(client):
    """The GraphQL queries a client makes, in order (a list that fills as the client is used)."""
    asked: list = []
    plain = client.gql
    client.gql = lambda query, *repo, **variables: (asked.append(query), plain(query, *repo, **variables))[1]
    return asked


def test_a_look_that_cannot_tell_sends_nothing_and_says_so_with_the_two_ways_on():
    w = Intake()
    first = send(w.ann, blob(4000, "first"))[-1]
    plain = w.ann.gql

    def broken(query, *repo, **variables):
        if "search(" in query:
            raise GitHubError(502, "bad gateway")
        return plain(query, *repo, **variables)
    w.ann.gql = broken
    again = send(w.ann, blob(4000, "first"), earlier=first["commit"], earlier_time=SINCE)[-1]
    assert again["kind"] == "error" and again["code"] == app.UNKNOWN and len(w.hub.nodes) == 1          # nothing was sent on a guess
    assert "bad gateway" in again["message"] and "send" in again["message"] and "issues" in again["message"]    # why, and the two ways on
    w.ann.gql = lambda query, *repo, **variables: (lambda got: {"search": {"pageInfo": {}, "nodes": [{}]}} if "search(" in query else got)(plain(query, *repo, **variables))
    odd = send(w.ann, blob(4000, "first"), earlier=first["commit"], earlier_time=SINCE)[-1]            # an answer that lacks what it must hold
    assert odd["kind"] == "error" and odd["code"] == app.UNKNOWN and "did not hold" in odd["message"] and len(w.hub.nodes) == 1


def test_a_look_that_would_need_too_many_requests_cannot_tell():
    w = Intake()
    first = send(w.ann, blob(4000, "first"))[-1]
    for at in range(40):
        w.ann.rest("PATCH", f"/repos/{REPO}/issues/{first['receipt']}", {"body": f"edited {at}"})
    w.hub.edit_page_size = 1                                                   # every page holds one version: 40 pages for one issue
    asked = watched(w.ann)
    again = send(w.ann, blob(4000, "other"), earlier=commit_id(b"nothing"), earlier_time=SINCE)[-1]
    assert again["kind"] == "error" and again["code"] == app.UNKNOWN and "30 requests" in again["message"] and len(w.hub.nodes) == 1
    assert len(asked) == 30                                                    # the bound: a search and 29 pages of the history


def test_a_known_receipt_is_read_by_its_number_and_not_searched_for():
    w = Intake()
    first = send(w.ann, blob(4000, "first"))[-1]
    plain = w.ann.gql
    w.ann.gql = lambda query, *repo, **variables: ({"search": {"pageInfo": {"hasNextPage": False}, "nodes": []}} if "search(" in query else plain(query, *repo, **variables))   # the search lags
    asked = watched(w.ann)
    again = send(w.ann, blob(4000, "first"), earlier=first["commit"], earlier_receipt=first["receipt"], earlier_time=SINCE)[-1]
    assert again == {"kind": "sent", "id": "r1", "receipt": first["receipt"], "commit": first["commit"], "arrived": first["receipt"]} and len(w.hub.nodes) == 1
    assert len(asked) == 1 and "search(" not in asked[0]                         # one read of that issue
    sent = send(w.ann, LATER, earlier=first["commit"], earlier_receipt=first["receipt"], earlier_time=SINCE)[-1]     # not that commit: sent
    assert sent["kind"] == "sent" and "arrived" not in sent and len(w.hub.nodes) == 2
    w.ann.gql = lambda query, *repo, **variables: (_ for _ in ()).throw(GitHubError(500, "boom")) if "num" in variables else plain(query, *repo, **variables)
    broken = send(w.ann, LATER, earlier=first["commit"], earlier_receipt=first["receipt"], earlier_time=SINCE)[-1]
    assert broken["kind"] == "error" and broken["code"] == app.UNKNOWN and broken["receipt"] == first["receipt"] and len(w.hub.nodes) == 2


def test_a_send_that_follows_a_known_earlier_issue_closes_it_after_the_new_one_exists():
    w = Intake()
    earlier = send(w.ann, blob(4000, "first"))[-1]["receipt"]
    intake.return_proposal(w.reviewer, REPO, earlier, ["quality"])               # waits to be sent again, and stays open
    paths: list = []
    plain = w.ann.call
    w.ann.call = lambda path, token, method="GET", payload=None: (paths.append((method, path.split("/repos/")[-1].split("?")[0], payload)), plain(path, token, method, payload))[1]
    done = send(w.ann, LATER, earlier=commit_id(blob(4000, "first")), earlier_receipt=earlier)[-1]
    assert done["kind"] == "sent" and done["closed"] == earlier and "arrived" not in done and "not_closed" not in done
    node = w.hub.nodes[earlier]
    assert (node["state"], node["state_reason"]) == ("closed", "not_planned") and len(w.hub.nodes) == 2
    made = next(at for at, (method, path, _) in enumerate(paths) if (method, path) == ("POST", f"{REPO}/issues"))
    closed = next(at for at, (method, path, _) in enumerate(paths) if (method, path) == ("PATCH", f"{REPO}/issues/{earlier}"))
    assert made < closed                                                    # the earlier issue is closed after the new one exists


def test_only_the_senders_own_proposal_of_the_earlier_commit_that_waits_to_be_sent_again_is_closed():
    w = Intake()
    mine = send(w.ann, blob(4000, "first"))[-1]
    intake.return_proposal(w.reviewer, REPO, mine["receipt"], ["quality"])
    bobs = send(w.bob, blob(4000, "bobs"))[-1]["receipt"]
    intake.return_proposal(w.reviewer, REPO, bobs, ["quality"])
    plain = w.ann.rest("POST", f"/repos/{REPO}/issues", {"title": "A bug", "body": "It crashes."})["number"]      # her own, no proposal
    w.hub.nodes[plain]["created"] = "2020-01-01T00:00:00Z"                        # long enough ago to read as "stalled", which waits to be sent again
    paths: list = []
    real = w.ann.call
    w.ann.call = lambda path, token, method="GET", payload=None: (paths.append((method, path)), real(path, token, method, payload))[1]
    named = {"earlier": mine["commit"], "earlier_time": SINCE}
    for receipt, commit, why in ((bobs, mine["commit"], "not yours"), (plain, mine["commit"], "not the proposal"), (mine["receipt"], commit_id(b"another"), "not the proposal"),
                                 (99, mine["commit"], "no such issue")):
        done = send(w.ann, blob(4000, f"new{receipt}"), **{**named, "earlier": commit, "earlier_receipt": receipt})[-1]
        assert done["kind"] == "sent" and "closed" not in done and why in done["not_closed"] and done["earlier_receipt"] == receipt, (receipt, done)
    assert not [path for method, path in paths if method == "PATCH"]              # nothing was closed, and none was tried
    ok = send(w.ann, blob(4000, "new"), **named, earlier_receipt=mine["receipt"])[-1]
    assert ok["closed"] == mine["receipt"] and w.hub.nodes[mine["receipt"]]["state"] == "closed"
    again = send(w.ann, blob(4000, "newer"), **named, earlier_receipt=mine["receipt"])[-1]       # closed already: not "closed now"
    assert "closed" not in again and "already" in again["not_closed"] and again["earlier_receipt"] == mine["receipt"]
    nameless = send(w.ann, blob(4000, "nameless"), earlier_receipt=mine["receipt"])[-1]          # no commit named: no way to tell it is that send's
    assert nameless["kind"] == "sent" and "closed" not in nameless and "`earlier`" in nameless["not_closed"] and nameless["earlier_receipt"] == mine["receipt"]


def test_an_earlier_issue_that_is_not_waiting_to_be_sent_again_is_left_open_and_a_failure_to_close_is_told():
    w = Intake()
    under_review = send(w.ann, blob(4000, "first"))[-1]["receipt"]               # the checks passed: the city's people look at it
    done = send(w.ann, LATER, earlier=commit_id(blob(4000, "first")), earlier_receipt=under_review)[-1]
    assert done["kind"] == "sent" and "closed" not in done and "screening" in done["not_closed"] and w.hub.nodes[under_review]["state"] == "open"
    intake.return_proposal(w.reviewer, REPO, under_review, ["quality"])
    plain = w.ann.call

    def refuse(path, token, method="GET", payload=None):
        if method == "PATCH":
            raise GitHubError(403, "Resource not accessible")
        return plain(path, token, method, payload)
    w.ann.call = refuse
    done = send(w.ann, blob(4000, "third"), earlier=commit_id(blob(4000, "first")), earlier_receipt=under_review)[-1]
    assert done["kind"] == "sent" and "closed" not in done and "did not close it" in done["not_closed"] and done["earlier_receipt"] == under_review and len(w.hub.nodes) == 3
