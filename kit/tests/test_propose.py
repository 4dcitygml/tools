# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Tests of the proposer's entry on a send, against the in-memory GitHub. A send is one act that can be
repeated: it asks GitHub first whether the commit's proposal is there, sends it from the beginning when
it is not, closes what it replaces and asks once more; only a proposal that is open and whole then is "sent". (The entry on a request for the state is in
test_proposal_status.py; a whole send with git is run in test_issue_receiving_git.py.)
"""
from __future__ import annotations

import http.client
import os
import sys

import pytest

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]      # the tests, the kit

from interfaces import handover_app as app  # noqa: E402
from interfaces import handover_issue as fmt  # noqa: E402
from issue_stage import issue_intake as intake  # noqa: E402
from proposer import propose, proposal_status  # noqa: E402
from shared.gh_client import GitHubError  # noqa: E402
from shared.git_client import GitFault  # noqa: E402
from intake_world import REPO, Intake  # noqa: E402
from test_handover import blob, commit_id  # noqa: E402

LARGE = blob(273000)                # a proposal in six texts: the issue's and five comments
FIRST, LATER = blob(4000, "first"), blob(4000, "later")
HERE = ("T1", "G1")                 # the tile and the building a proposal is about


def send(who, cargo: bytes = LARGE, text: str = "One value.\n", repo: str = REPO, reason: "str | None" = "Seen on site.", about: tuple = HERE) -> list:
    """Every reply to one send, each as interface A lays it down; the bundle is stood in for (no git here)."""
    replies: list = []
    real, propose.make_bundle = propose.make_bundle, lambda *_args: (cargo, commit_id(cargo))
    try:
        propose.run({"op": "send", "id": "r1", "repository": repo,
                     "proposal": {"clone": "/kit/city", "branch": "b", "title": "Update: G1", "text": text, "tile": about[0], "building": about[1],
                                  **({} if reason is None else {"reason": reason})}},
                    who, replies.append, sleep=lambda _seconds: None)
    finally:
        propose.make_bundle = real
    assert all(app.check(reply["kind"], reply) == reply for reply in replies)
    return replies


def sent(who, cargo: bytes, **more) -> int:
    """The receipt of a send that is told as sent."""
    last = send(who, cargo, **more)[-1]
    assert last["kind"] == "sent", last
    return last["receipt"]


def cut(w, writes: int, cargo: bytes = LARGE) -> dict:
    """The last reply to a send whose connection is lost after `writes` writes; the connection is back afterwards."""
    w.hub.writes_left = writes
    last = send(w.ann, cargo)[-1]
    w.hub.writes_left, w.hub.down = None, False
    return last


def states(w) -> dict:
    """Every issue of the repository with its state and GitHub's reason for it."""
    return {number: (node["state"], node["state_reason"]) for number, node in w.hub.nodes.items() if not node["pull"]}


OPEN, REPLACED = ("open", None), ("closed", "not_planned")
CUTS = (1, 3, 7, 9)                 # the connection is lost while the comments are made, and while the data goes in


# ---- the replies ------------------------------------------------------------------------------------------------
def test_a_send_gives_one_reply_sent_with_the_issue_and_the_commit():
    w = Intake()
    assert send(w.ann) == [{"kind": "sent", "id": "r1", "receipt": 1, "commit": commit_id(LARGE)}]


# ---- named by content, asked of GitHub --------------------------------------------------------------------------
def test_the_same_commit_sent_twice_makes_one_issue():
    w = Intake()
    first, again = send(w.ann)[-1], send(w.ann)[-1]
    assert (again, list(w.hub.nodes)) == (first, [first["receipt"]])


def test_the_same_commit_sent_again_writes_nothing():
    w = Intake()
    send(w.ann)
    asked: list = []
    plain = w.ann.call
    w.ann.call = lambda path, token, method="GET", payload=None: (asked.append((method, path, "mutation" in str((payload or {}).get("query")))), plain(path, token, method, payload))[1]
    send(w.ann)
    assert asked[0] == ("GET", "/user", False), asked                    # who the account is, then only looks: nothing is written
    assert [one for one in asked if one[0] != "GET" and one[1:] != ("/graphql", False)] == [], asked


def test_a_commit_whose_proposal_was_closed_is_sent_again_as_a_new_issue():
    w = Intake()
    first = sent(w.ann, FIRST)
    w.ann.rest("PATCH", f"/repos/{REPO}/issues/{first}", {"state": "closed", "state_reason": "not_planned"})
    assert sent(w.ann, FIRST) != first


def test_someone_elses_proposal_of_the_same_commit_is_not_this_accounts():
    w = Intake()
    assert sent(w.bob, FIRST) != sent(w.ann, FIRST)


def test_a_look_that_fails_sends_nothing():
    w = Intake()
    plain = w.ann.gql

    def broken(query, *repo, **variables):
        if "issues(" in query:
            raise GitHubError(502, "bad gateway")
        return plain(query, *repo, **variables)
    w.ann.gql = broken
    last = send(w.ann)[-1]
    assert (last["code"], last["status"], list(w.hub.nodes)) == (app.GITHUB, 502, [])


def test_a_look_whose_answer_lacks_what_it_must_hold_sends_nothing():
    w = Intake()
    plain = w.ann.gql
    w.ann.gql = lambda query, *repo, **variables: {"repository": {"issues": {"pageInfo": {}, "nodes": []}}} if "issues(" in query else plain(query, *repo, **variables)
    last = send(w.ann)[-1]
    assert (last["code"], "did not hold what it must" in last["message"], list(w.hub.nodes)) == (app.GITHUB, True, [])


# ---- whole or nothing -------------------------------------------------------------------------------------------
@pytest.mark.parametrize("writes", CUTS)
def test_a_send_that_was_cut_is_an_error_of_githubs_and_names_no_receipt(writes):
    last = cut(Intake(), writes)
    assert (last["code"], "receipt" in last) == (app.GITHUB, False)


def test_a_send_whose_creating_request_got_no_answer_is_an_error_of_githubs():
    assert cut(Intake(), 0)["code"] == app.GITHUB


@pytest.mark.parametrize("writes", CUTS)
def test_a_send_cut_after_the_issue_was_made_and_sent_again_makes_a_second_issue_that_is_whole(writes):
    w = Intake()
    cut(w, writes)
    again = sent(w.ann, LARGE)
    assert (again, intake.load(w.admin, REPO, again)["kind"]) == (2, fmt.PROPOSAL)


@pytest.mark.parametrize("writes", CUTS)
def test_the_issue_a_cut_send_left_is_closed_by_the_send_that_follows(writes):
    w = Intake()
    cut(w, writes)
    sent(w.ann, LARGE)
    assert states(w) == {1: REPLACED, 2: OPEN}


def test_the_issue_a_cut_send_left_is_closed_by_a_later_send_of_another_building_too():
    w = Intake()
    cut(w, 7)
    sent(w.ann, LATER, about=("T1", "G2"))
    assert states(w) == {1: REPLACED, 2: OPEN}


def test_a_send_cut_before_the_issue_was_made_and_sent_again_makes_the_one_issue():
    w = Intake()
    cut(w, 0)
    assert (sent(w.ann, LARGE), list(w.hub.nodes)) == (1, [1])


# ---- closed last: what the send replaces ------------------------------------------------------------------------
@pytest.mark.parametrize("run", (False, True), ids=("checking", "screening"))
def test_a_new_send_about_the_same_tile_and_building_closes_the_earlier_open_proposal(run):
    w = Intake(run=run)
    first = sent(w.ann, FIRST)
    later = sent(w.ann, LATER)
    assert states(w) == {first: REPLACED, later: OPEN}


def test_the_earlier_proposal_is_closed_after_the_new_one_is_whole():
    w = Intake()
    first = sent(w.ann, FIRST)
    writes: list = []
    plain = w.ann.call

    def watched(path, token, method="GET", payload=None):
        if method != "GET" and (path != "/graphql" or "mutation" in payload["query"]):
            writes.append((method, path.split("/repos/")[-1]))
        return plain(path, token, method, payload)
    w.ann.call = watched
    sent(w.ann, LATER)
    assert writes == [("POST", f"{REPO}/issues"), ("POST", "/graphql"), ("PATCH", f"{REPO}/issues/{first}")]      # made, its data put in, and then the close


def test_a_proposal_with_a_pull_request_of_the_citys_is_not_closed():
    w = Intake()
    first = sent(w.ann, FIRST)
    w.take(w.admin, first)
    sent(w.ann, LATER)
    assert states(w)[first] == OPEN


def test_a_proposal_the_city_returned_is_not_closed():
    w = Intake()
    first = sent(w.ann, FIRST)
    intake.return_proposal(w.reviewer, REPO, first, ["quality"])
    sent(w.ann, LATER)
    assert states(w)[first] == OPEN


def test_a_proposal_about_another_building_is_not_closed():
    w = Intake()
    first = sent(w.ann, FIRST)
    sent(w.ann, LATER, about=("T1", "G2"))
    assert states(w)[first] == OPEN


@pytest.mark.parametrize("about", (("", ""), ("T1", ""), ("", "G1")))
def test_a_send_that_does_not_say_its_tile_and_building_closes_no_proposal(about):
    w = Intake()
    first, same = sent(w.ann, FIRST), sent(w.ann, blob(4000, "same"), about=about)
    sent(w.ann, LATER, about=about)
    assert (states(w)[first], states(w)[same]) == (OPEN, OPEN)


def test_someone_elses_proposal_about_the_same_building_is_not_closed():
    w = Intake()
    bobs = sent(w.bob, FIRST)
    sent(w.ann, LATER)
    assert states(w)[bobs] == OPEN


def test_the_accounts_issue_that_is_no_proposal_is_not_closed():
    w = Intake()
    plain = w.ann.rest("POST", f"/repos/{REPO}/issues", {"title": "A question", "body": "Why is this roof flat?"})["number"]
    sent(w.ann, LATER)
    assert states(w)[plain] == OPEN


def no_close(w, failure: GitHubError):
    """From here on GitHub carries out no close for ann (every PATCH fails with `failure`); returns what puts that right again."""
    plain = w.ann.call

    def refuse(path, token, method="GET", payload=None):
        if method == "PATCH":
            raise failure
        return plain(path, token, method, payload)
    w.ann.call = refuse
    return lambda: setattr(w.ann, "call", plain)


def test_a_close_that_failed_is_an_error_of_githubs_and_names_no_receipt():
    w = Intake()
    first = sent(w.ann, FIRST)
    no_close(w, GitHubError(403, "Resource not accessible"))
    last = send(w.ann, LATER)[-1]
    assert (last["kind"], last["code"], last["status"], "receipt" in last) == ("error", app.GITHUB, 403, False), last
    assert states(w) == {first: OPEN, first + 1: OPEN}                   # the new proposal is whole; what it replaces is still open


def test_what_one_send_could_not_close_the_next_send_closes():
    w = Intake()
    first = sent(w.ann, FIRST)
    again = no_close(w, GitHubError(403, "no"))
    assert send(w.ann, LATER)[-1]["code"] == app.GITHUB
    again()
    third = sent(w.ann, blob(4000, "third"))
    assert states(w) == {first: REPLACED, first + 1: REPLACED, third: OPEN}


def test_a_send_cut_between_whole_and_the_close_closes_what_it_replaces_when_it_is_repeated():
    w = Intake()
    first = sent(w.ann, FIRST)
    again = no_close(w, GitHubError(0, "connection failed"))
    assert send(w.ann, LATER)[-1]["code"] == app.GITHUB                  # whole, and the close did not happen: not "sent"
    second = first + 1
    assert states(w) == {first: OPEN, second: OPEN}
    again()
    assert (sent(w.ann, LATER), states(w)) == (second, {first: REPLACED, second: OPEN})      # the same act again: nothing sent, the close made


def test_a_repeated_send_closes_the_issue_a_cut_send_left_too():
    w = Intake()
    cut(w, 7)
    again = no_close(w, GitHubError(0, "connection failed"))
    assert send(w.ann, LARGE)[-1]["code"] == app.GITHUB
    again()
    assert (sent(w.ann, LARGE), states(w)) == (2, {1: REPLACED, 2: OPEN})


@pytest.mark.parametrize("arrived", (None, 7), ids=("sent now", "there already"))
@pytest.mark.parametrize("failure", (GitHubError(502, "bad gateway"), ValueError("not an address GitHub can be asked"), KeyError("state")), ids=lambda failure: type(failure).__name__)
def test_whatever_the_close_raises_is_an_error_of_githubs_and_never_a_refusal(arrived, failure, monkeypatch):
    w = Intake()
    monkeypatch.setattr(proposal_status, "arrived", lambda *_args: arrived)
    monkeypatch.setattr(proposal_status, "close_replaced", lambda *_args: (_ for _ in ()).throw(failure))
    (last,) = send(w.ann, FIRST)
    assert (last["kind"], last["code"], "receipt" in last) == ("error", app.GITHUB, False), last


# ---- the act ends by asking again -------------------------------------------------------------------------------
def test_a_proposal_closed_while_it_was_sent_is_an_error_of_githubs_and_the_repeated_send_makes_it_anew(monkeypatch):
    w = Intake()
    real = proposal_status.close_replaced

    def closed_by_another_send(gh, repo, login, made, about):            # another send of the same account took the issue for what a cut send left
        gh.rest("PATCH", f"/repos/{repo}/issues/{made}", {"state": "closed", "state_reason": "not_planned"})
        return []
    monkeypatch.setattr(proposal_status, "close_replaced", closed_by_another_send)
    last = send(w.ann, FIRST)[-1]
    assert (last["kind"], last["code"], "receipt" in last, states(w)) == ("error", app.GITHUB, False, {1: REPLACED}), last
    monkeypatch.setattr(proposal_status, "close_replaced", real)
    assert (sent(w.ann, FIRST), states(w)) == (2, {1: REPLACED, 2: OPEN})


def test_the_last_request_of_a_send_is_a_look_made_after_the_close():
    w = Intake()
    sent(w.ann, FIRST)
    asked: list = []
    plain = w.ann.call

    def watched(path, token, method="GET", payload=None):
        query = str((payload or {}).get("query"))
        asked.append("close" if method == "PATCH" else "look" if "issues(" in query else "other")
        return plain(path, token, method, payload)
    w.ann.call = watched
    sent(w.ann, LATER)
    assert (asked.count("look"), asked.index("close") < len(asked) - 1, asked[-1]) == (3, True, "look"), asked      # before the send, for the close, after it


def test_the_receipt_told_is_the_one_github_holds_after_the_close(monkeypatch):
    w = Intake()
    looks = iter((None, 7))
    monkeypatch.setattr(proposal_status, "arrived", lambda *_args: next(looks))
    monkeypatch.setattr(proposal_status, "close_replaced", lambda *_args: [])
    assert send(w.ann, FIRST) == [{"kind": "sent", "id": "r1", "receipt": 7, "commit": commit_id(FIRST)}]


# ---- a send that broke leaves no open issue where GitHub still answers --------------------------------------------
def data_refused(w):
    """GitHub answers, and refuses to put the data in: every request that edits a text fails."""
    plain = w.ann.gql

    def refuse(query, *repo, **variables):
        if query.lstrip().startswith("mutation"):
            raise GitHubError(502, "bad gateway")
        return plain(query, *repo, **variables)
    w.ann.gql = refuse


def test_a_send_that_broke_after_its_issue_was_made_closes_that_issue():
    w = Intake()
    data_refused(w)
    last = send(w.ann, FIRST)[-1]
    assert (last["code"], last["status"], states(w)) == (app.GITHUB, 502, {1: REPLACED}), last


def test_sends_that_break_again_and_again_leave_no_open_issue():
    w = Intake()
    data_refused(w)
    for _again in range(3):
        send(w.ann, FIRST)
    assert states(w) == {1: REPLACED, 2: REPLACED, 3: REPLACED}


def test_a_close_of_the_broken_sends_issue_that_fails_too_leaves_the_first_error():
    w = Intake()
    data_refused(w)
    no_close(w, GitHubError(403, "Resource not accessible"))
    last = send(w.ann, FIRST)[-1]
    assert (last["code"], last["status"], states(w)) == (app.GITHUB, 502, {1: OPEN}), last


def test_the_close_is_asked_with_the_receipt_and_what_the_request_says_the_proposal_is_about(monkeypatch):
    w = Intake()
    first, asked = sent(w.ann, FIRST), []
    monkeypatch.setattr(proposal_status, "close_replaced", lambda _gh, repo, login, made, about: asked.append((repo, login, made, about)) or [])
    send(w.ann, FIRST)                                                   # there already
    send(w.ann, LATER)                                                   # sent now
    assert asked == [(REPO, "ann", first, HERE), (REPO, "ann", first + 1, HERE)]


# ---- refused before anything is written -------------------------------------------------------------------------
def test_an_account_github_does_not_know_is_an_error_of_githubs():
    w = Intake()
    last = send(w.client("not a token"))[-1]
    assert (last["code"], last["status"], list(w.hub.nodes)) == (app.GITHUB, 401, [])


@pytest.mark.parametrize("text", ("see " + fmt.MARK, "word " * 14000), ids=("a mark", "too long"))
def test_a_text_the_kit_refuses_is_refused_and_no_issue_is_made(text):
    w = Intake()
    assert (send(w.ann, text=text)[-1]["code"], list(w.hub.nodes)) == (app.REFUSED, [])


@pytest.mark.parametrize("repo", ("owner/na me", "owner", "owner/repo/x"))
def test_a_repository_that_is_not_owner_and_name_is_an_invalid_request_and_github_is_not_asked(repo):
    w = Intake()
    w.ann.call = lambda path, token, method="GET", payload=None: (_ for _ in ()).throw(AssertionError(f"asked: {method} {path}"))
    assert send(w.ann, repo=repo) == [{"kind": "error", "id": "r1", "code": app.INVALID,
                                       "message": f"send: 'repository' holds {repo!r}, which is not what it must be (The city repository, as owner/name)"}]


def test_an_address_that_cannot_be_asked_is_refused():
    w = Intake()
    w.ann.call = lambda path, token, method="GET", payload=None: (_ for _ in ()).throw(http.client.InvalidURL("URL can't contain control characters"))
    assert send(w.ann)[-1]["code"] == app.REFUSED


def test_a_proposal_without_the_field_reason_is_an_invalid_request():
    (missing,) = send(Intake().ann, reason=None)                           # an application of before: the reason in the text, no field
    assert (missing["code"], missing["message"]) == (app.INVALID, "proposal: 'reason' is missing")


@pytest.mark.parametrize("text, reason", (("One value.\n", ""), ("One value.\n", " \n"), ("## Why <!--sec:reason-->\n\nSeen.\n", ""),
                                          ("## Why <!--sec:reason-->\n\nSeen.\n", "Seen on site.")))
def test_nothing_is_sent_without_the_reason_in_its_own_field(text, reason):
    w = Intake()
    last = send(w.ann, text=text, reason=reason)[-1]
    assert (last["code"], "`reason`" in last["message"], list(w.hub.nodes)) == (app.REFUSED, True, [])


def test_the_reason_is_written_into_the_issue_as_the_kit_lays_it_out():
    w = Intake()
    send(w.ann)
    assert fmt.laid_out(fmt.words("t", "One value.\n", "Seen on site.")) in w.hub.nodes[1]["versions"][0][1]


def test_a_proposal_too_large_is_told_with_its_size_and_no_issue_is_made():
    w = Intake()
    last = send(w.ann, cargo=blob(600000))[-1]
    assert (last["code"], last["size"], "at most 10" in last["message"], list(w.hub.nodes)) == (app.REFUSED, 600000, True, [])


def test_a_proposal_too_large_is_told_how_much_fits():
    assert 0 < send(Intake().ann, cargo=blob(600000))[-1]["limit"] < 600000


# ---- the same refusal, asked without GitHub ---------------------------------------------------------------------
PREPARED = {"clone": "/kit/city", "branch": "b", "title": "Update: G1", "text": "One value.\n", "reason": "Seen on site.", "tile": "T1", "building": "G1"}


def refusal(cargo: bytes, monkeypatch, **changed) -> "dict | None":
    packed: list = []
    monkeypatch.setattr(propose, "make_bundle", lambda *args: (packed.append(args), (cargo, commit_id(cargo)))[1])
    answer = propose.refusal({**PREPARED, **changed}, "refs/kept/b")
    assert packed == [("/kit/city", app.BASE, "b", "refs/kept/b")], packed      # packed once, from the ref the caller names
    assert answer is None or app.check("error", answer) == answer
    return answer


def test_a_proposal_that_fits_is_not_refused(monkeypatch):
    assert refusal(LARGE, monkeypatch) is None


def test_a_proposal_too_large_is_refused_with_the_numbers_a_send_would_give(monkeypatch):
    asked = refusal(blob(600000), monkeypatch)
    told = send(Intake().ann, cargo=blob(600000))[-1]
    assert (asked["code"], asked["size"]) == (app.REFUSED, 600000) and asked == {**told, "id": ""}


def test_a_proposal_without_a_reason_is_refused_with_the_sentence_and_no_size(monkeypatch):
    asked = refusal(LARGE, monkeypatch, reason=" ")
    assert (asked["code"], "`reason`" in asked["message"], "size" in asked, "limit" in asked) == (app.REFUSED, True, False, False)


def test_what_cannot_be_packed_is_refused_with_its_sentence(monkeypatch):
    monkeypatch.setattr(propose, "make_bundle", lambda *_args: (_ for _ in ()).throw(ValueError(fmt.NO_RIGHTS)))
    assert propose.refusal(PREPARED) == {"kind": "error", "id": "", "code": app.REFUSED, "message": fmt.NO_RIGHTS}


# ---- git itself did not work: no finding on the proposal ----------------------------------------------------------
def no_answer(*_args):
    raise GitFault("git bundle: no answer in time")


def test_a_fault_of_git_while_a_send_packs_is_not_sent_to_be_repeated_and_never_a_refusal(monkeypatch):
    w, replies = Intake(), []
    asked = len(w.hub.calls)
    monkeypatch.setattr(propose, "make_bundle", no_answer)
    propose.run({"op": "send", "id": "r1", "repository": REPO, "proposal": PREPARED}, w.ann, replies.append, sleep=lambda _seconds: None)
    assert replies == [{"kind": "error", "id": "r1", "code": app.GITHUB, "message": "git bundle: no answer in time"}]
    assert app.check("error", replies[0]) == replies[0] and len(w.hub.calls) == asked      # GitHub was not asked anything


def test_a_fault_of_git_is_no_answer_to_the_question_before_a_send(monkeypatch):
    monkeypatch.setattr(propose, "make_bundle", no_answer)
    with pytest.raises(GitFault):
        propose.refusal(PREPARED)


# ---- the entry never raises for what GitHub does ------------------------------------------------------------------
@pytest.mark.parametrize("answer", ({}, [], None, {"number": 7}, "done"), ids=repr)
def test_an_answer_to_a_send_that_lacks_what_it_must_hold_is_an_error_reply(answer):
    odd = Intake().client("t-ann")
    odd.call = lambda path, token, method="GET", payload=None: (201, answer, {})
    last = send(odd)[-1]
    assert (last["code"], "did not hold what it must" in last["message"]) == (app.GITHUB, True), last


@pytest.mark.parametrize("answer", ({}, {"data": None}, {"data": {}}, {"data": {"repository": None}}, {"data": {"repository": {"issue": {}}}},
                                    {"data": {"repository": {"issue": {"body": "x", "author": None, "closedByPullRequestsReferences": {"nodes": [{}]}}}}}), ids=repr)
def test_an_answer_about_the_state_that_lacks_what_it_must_hold_is_an_error_reply(answer):
    odd = Intake().client("t-ann")
    odd.call = lambda path, token, method="GET", payload=None: (200, answer, {})
    said: list = []
    propose.run({"op": "status", "id": "r2", "repository": REPO, "receipt": 1}, odd, said.append)
    assert [(reply["code"], "did not hold what it must" in reply["message"]) for reply in said] == [(app.GITHUB, True)], said


@pytest.mark.parametrize("broken", (http.client.IncompleteRead(b""), http.client.BadStatusLine("x")), ids=("cut", "garbled"))
def test_a_connection_that_breaks_is_an_error_reply_to_a_send(broken):
    lost = Intake().client("t-ann")
    lost.call = lambda path, token, method="GET", payload=None: (_ for _ in ()).throw(broken)
    assert send(lost)[-1]["code"] == app.GITHUB


def test_a_connection_that_breaks_is_an_error_reply_to_a_request_for_the_state():
    lost = Intake().client("t-ann")
    lost.call = lambda path, token, method="GET", payload=None: (_ for _ in ()).throw(http.client.IncompleteRead(b""))
    said: list = []
    propose.run({"op": "status", "id": "r2", "repository": REPO, "receipt": 1}, lost, said.append)
    assert [reply["code"] for reply in said] == [app.GITHUB]
