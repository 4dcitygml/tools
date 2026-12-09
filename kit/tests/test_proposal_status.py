# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Tests of how a submission stands, against the in-memory GitHub: every state follows from
what GitHub holds, and the entry carries requests and replies as interface A lays down."""
from __future__ import annotations

import calendar
import os
import sys
import time

import pytest

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]      # the tests, the kit

from interfaces import handover_app as app, handover_run  # noqa: E402
from workflow import issue_run  # noqa: E402
from issue_stage import issue_intake as intake  # noqa: E402
from proposer import propose  # noqa: E402
from interfaces.handover_reply import CLOSED_REASON, OF_THE_CITY, REASONS, RETURNED_LINE  # noqa: E402
from intake_world import REPO, Intake  # noqa: E402
from proposer import proposal_status  # noqa: E402
from shared.gh_client import GitHubError  # noqa: E402


def status(gh, repo, receipt) -> dict:
    """What an application is told: the module's words, put into the names of interface A as the entry does."""
    found = proposal_status.status(gh, repo, receipt)
    found.pop("commit", None)                                  # said once the run has answered; its own test says it
    assert found.pop("next") == app.NEXT_OF[found["status"]]   # every state says what comes next
    return found
from test_handover import blob, built, commit_id  # noqa: E402


def test_every_state_follows_from_what_github_holds():
    w = Intake()
    number = w.post(w.ann, blob(4000))
    assert status(w.ann, REPO, number) == {"status": "screening"}
    for anyone in (w.bob,):                                              # the words of an outsider hand nothing back
        anyone.comment(REPO, number, RETURNED_LINE.format(reason=REASONS["quality"]))
    assert status(w.ann, REPO, number) == {"status": "screening"}
    intake.return_proposal(w.reviewer, REPO, number, ["quality"])
    assert status(w.ann, REPO, number) == {"status": "returned", "reason": REASONS["quality"], "reason_codes": ["quality"]}
    several = w.post(w.ann, blob(4000, "several"))                       # a return may name several reasons: the proposer is told them all
    intake.return_proposal(w.reviewer, REPO, several, ["target", "rights"])
    assert status(w.ann, REPO, several) == {"status": "returned", "reason": f"{REASONS['rights']}; {REASONS['target']}", "reason_codes": ["rights", "target"]}
    again = w.post(w.ann, blob(4000, "better"))
    done = w.take(w.admin, again)
    public = status(w.ann, REPO, again)
    assert public["status"] == "public" and public["pull_request"].endswith(f"/pull/{done['pull']}")
    w.hub.close_pull(done["pull"], merged=True)
    assert status(w.ann, REPO, again)["status"] == "merged"
    third = w.post(w.ann, blob(4000, "third"))
    w.hub.close_pull(w.take(w.admin, third)["pull"], merged=False)
    assert status(w.ann, REPO, third)["status"] == "closed"
    intake.delete_issue(w.admin, REPO, number)
    assert status(w.ann, REPO, number) == {"status": "removed"}
    assert all(app.check("state", {"kind": "state", "id": "r", "receipt": 1, **status(w.ann, REPO, n)}) for n in (number, again, third))


def test_the_citys_pull_request_is_found_on_any_page_of_those_tied_to_the_issue():
    w = Intake()
    w.hub.tied_page_size = 1
    number = w.post(w.ann, blob(4000))
    for n in range(3):                                                   # anyone's pull requests say that they close the issue
        w.hub.branches.add(f"docs/{n}")
        w.bob.rest("POST", f"/repos/{REPO}/pulls", {"title": "Docs", "head": f"docs/{n}", "base": "main", "body": f"Closes #{number}"})
    assert status(w.ann, REPO, number) == {"status": "screening"}
    done = w.take(w.admin, number)                                       # the city's is the fourth of them
    public = status(w.ann, REPO, number)
    assert public["status"] == "public" and public["pull_request"].endswith(f"/pull/{done['pull']}")
    asked: list = []
    plain = w.ann.gql
    w.ann.gql = lambda query, *repo, **variables: (asked.append(variables.get("tied")) if "tied" in query else None, plain(query, *repo, **variables))[1]
    w.hub.close_pull(done["pull"], merged=True)
    assert status(w.ann, REPO, number)["status"] == "merged" and asked == [None, "1", "2", "3"]      # page after page, to the end


def test_the_entry_carries_requests_and_replies_and_nothing_else():
    w = Intake()
    number = w.post(w.ann, blob(4000))
    said: list = []
    propose.run({"op": "status", "id": "r2", "repository": REPO, "receipt": number}, w.ann, said.append)
    assert said == [{"kind": "state", "id": "r2", "receipt": number, "status": "screening", "next": "wait", "commit": commit_id(blob(4000))}]
    del said[:]
    propose.run({"op": "status", "id": "r3", "repository": REPO}, w.ann, said.append)
    propose.run("status", w.ann, said.append)
    assert [(reply["id"], reply["code"]) for reply in said] == [("r3", "invalid-request"), ("", "invalid-request")]
    del said[:]
    w.hub.out_of_order = "/graphql"
    propose.run({"op": "status", "id": "r4", "repository": REPO, "receipt": number}, w.ann, said.append)
    assert said[0]["code"] == "github" and said[0]["id"] == "r4" and said[0]["status"] == 502      # GitHub's own status, so that 401 and 403 can name the account
    del said[:]
    w.hub.out_of_order, w.hub.down = "", True
    propose.run({"op": "status", "id": "r5", "repository": REPO, "receipt": number}, w.ann, said.append)
    assert said[0]["code"] == "github" and "status" not in said[0]                                  # not reached: no status to name


def test_a_member_without_write_permission_is_of_the_city_for_the_proposer_only():
    # Only where GitHub does not let the proposer's token ask for the writer's permission (403, as measured for a token that does not push):
    # the proposer's side then reads what the comment says of its writer (author_association). Where it may ask, it asks, as the intake
    # does (the test below).
    w = Intake()
    number = w.post(w.ann, blob(4000))
    w.member.comment(REPO, number, RETURNED_LINE.format(reason=REASONS["quality"]))
    assert not intake.load(w.admin, REPO, number)["returned"] and w.numbers() == [number]       # the intake: not handed back
    assert status(w.ann, REPO, number) == {"status": "returned", "reason": REASONS["quality"], "reason_codes": ["quality"]}    # the proposer's side: handed back
    assert OF_THE_CITY == ("OWNER", "MEMBER", "COLLABORATOR")    # check 12: public members and collaborators


def test_a_return_by_one_of_the_citys_people_with_private_membership_is_not_shown_as_the_citys():
    # Decided 2026-11-28: nothing is built for private members; the intake tells such a person when they return.
    w = Intake()
    hidden = w.client(w.hub.add_user("t-private", "private-owner", 15, role="write", association="CONTRIBUTOR"))
    number = w.post(w.ann, blob(4000))
    intake.return_proposal(hidden, REPO, number, ["quality"])
    assert intake.load(w.admin, REPO, number)["returned"] and status(w.ann, REPO, number) == {"status": "screening"}


def test_an_accounts_proposals_and_how_each_stands_are_read_for_the_whole_list_at_once():
    w = Intake()
    waiting = w.post(w.ann, blob(4000, "waiting"))
    w.bob.comment(REPO, waiting, RETURNED_LINE.format(reason=REASONS["rights"]))      # returned-looking, by someone not of the city
    returned = w.post(w.ann, blob(4000, "returned"))
    intake.return_proposal(w.reviewer, REPO, returned, ["quality"])
    public = w.post(w.ann, blob(4000, "public"))
    opened = w.take(w.admin, public)["pull"]
    merged = w.post(w.ann, blob(4000, "merged"))
    w.hub.close_pull(w.take(w.admin, merged)["pull"], merged=True)
    w.hub.branches.add("edit/G7")                                                    # a proposal made before v3: the user's own pull request
    before = w.ann.rest("POST", f"/repos/{REPO}/pulls", {"title": "Old edit", "head": "edit/G7", "base": "main", "body": "x"})["number"]
    opinion = w.ann.rest("POST", f"/repos/{REPO}/issues", {"title": "A question", "body": "Why is this roof flat?"})["number"]
    asked: list = []
    plain = w.ann.call
    w.ann.call = lambda path, *rest: (asked.append(path), plain(path, *rest))[1]
    found = propose.mine(w.ann, REPO, "ann")
    assert [p for p in asked if "/collaborators/" not in p] == ["/graphql"] * 2                # two searches, whatever the list holds
    assert len(asked) == 2 + 1                                                         # and one read of permission for the one login that returned a proposal
    rows = {row["number"]: row for row in found["proposals"]}
    assert set(rows) == {waiting, returned, public, merged, before}
    assert rows[waiting]["status"] == "screening" and rows[waiting]["url"].endswith(f"/issues/{waiting}")
    assert (rows[returned]["status"], rows[returned]["reason"]) == ("returned", REASONS["quality"])
    assert rows[public]["status"] == "public" and rows[public]["pull_request"].endswith(f"/pull/{opened}")
    assert rows[public]["url"].endswith(f"/issues/{public}")                         # the row leads to the issue; the copy is a way beside it
    assert rows[merged]["status"] == "merged" and rows[merged]["receipt"] == merged and "/pull/" in rows[merged]["pull_request"]
    assert (rows[before]["status"], rows[before]["receipt"], rows[before]["url"].endswith(f"/pull/{before}")) == ("public", None, True)
    assert rows[waiting]["commit"] == commit_id(blob(4000, "waiting")) and "commit" not in rows[before]      # what was sent, once the run has answered
    assert rows[public]["issue"].endswith(f"/issues/{public}") and rows[before]["issue"] is None   # where the two talk
    assert [row["number"] for row in found["other"]] == [opinion] and found["other"][0]["comments"] == 0
    for number in (waiting, returned, public, merged):                              # what `status` says of each, one at a time
        alone = status(w.ann, REPO, number)
        assert {key: rows[number][key] for key in alone} == alone
    assert propose.mine(w.admin, REPO, "city-admin") == {"proposals": [], "other": []}   # the city's pull requests are the proposer's


def test_a_city_that_has_not_moved_shows_the_old_pull_requests_and_an_issue_edited_into_a_proposal_is_none():
    w = Intake()
    for n, merge in ((1, True), (2, False), (3, None)):
        w.hub.branches.add(f"edit/{n}")
        pull = w.ann.rest("POST", f"/repos/{REPO}/pulls", {"title": f"Edit {n}", "head": f"edit/{n}", "base": "main", "body": ""})["number"]
        if merge is not None:
            w.hub.close_pull(pull, merged=merge)
    plain = w.ann.rest("POST", f"/repos/{REPO}/issues", {"title": "Opinion", "body": "plain words"})["number"]
    w.admin.rest("PATCH", f"/repos/{REPO}/issues/{plain}", {"body": "<!-- proposal v1 -->"})       # someone else's later edit
    found = propose.mine(w.ann, REPO, "ann")
    assert sorted(row["status"] for row in found["proposals"]) == ["closed", "merged", "public"]
    assert [row["number"] for row in found["other"]] == [plain]


def test_a_long_list_is_read_page_after_page_and_an_issue_with_many_comments_on_its_own():
    w = Intake()
    w.hub.search_page_size, w.hub.page_size = 2, 2
    numbers = [w.post(w.ann, blob(4000, str(n))) for n in range(3)]
    for _ in range(3):
        w.bob.comment(REPO, numbers[0], "a word")
    intake.return_proposal(w.reviewer, REPO, numbers[0], ["target"])                  # on the comments' second page
    rows = {row["number"]: row["status"] for row in propose.mine(w.ann, REPO, "ann")["proposals"]}
    assert rows == {numbers[0]: "returned", numbers[1]: "screening", numbers[2]: "screening"}


def test_the_list_says_when_github_cannot_be_asked():
    w = Intake()
    w.post(w.ann, blob(4000))
    w.hub.down = True
    try:
        propose.mine(w.ann, REPO, "ann")
        raise AssertionError("nothing was said")
    except GitHubError as exc:
        assert exc.status == 0


MAIN = "b" * 40                    # the city's main in a world without git
REFUSING = [("CityGML format", True, ["data/t.gml: not well-formed"])]


def test_a_proposal_stands_by_the_run_on_its_issue_and_only_the_bots_word_counts():
    w = Intake(run=False)
    number = w.post(w.ann, blob(4000))
    assert status(w.ann, REPO, number) == {"status": "checking"}                  # the data is in, the run has not answered
    head = commit_id(blob(4000))
    w.bob.comment(REPO, number, handover_run.comment(head, MAIN, [], issue_run._of_a_proposal))             # a person's comment that looks like a result
    assert status(w.ann, REPO, number) == {"status": "checking"}
    w.client("bot-token").comment(REPO, number, handover_run.comment(head, MAIN, None, issue_run._of_a_proposal))      # the run could not finish: at once, nothing waits for it
    assert status(w.ann, REPO, number) == {"status": "stalled"}
    w.client("bot-token").comment(REPO, number, handover_run.comment(head, MAIN, [], issue_run._of_a_proposal))
    assert status(w.ann, REPO, number) == {"status": "screening"}
    w = Intake()
    w.checks = lambda *_handed: REFUSING
    number = w.post(w.ann, blob(4000))
    stood = status(w.ann, REPO, number)
    assert stood["status"] == "failed" and "put right" in stood["reason"] and "data/t.gml: not well-formed" in stood["reason"]
    row = propose.mine(w.ann, REPO, "ann")["proposals"][0]
    assert (row["status"], row["reason"]) == (stood["status"], stood["reason"]) and row["url"].endswith(f"/issues/{number}")
    assert row["commit"] == commit_id(blob(4000)) == proposal_status.status(w.ann, REPO, number)["commit"]      # the commit that was sent
    assert app.check("state", {"kind": "state", "id": "r", "receipt": number, **stood})


def test_a_row_of_the_list_is_named_by_the_commit_its_issue_holds_whatever_commit_the_newest_result_is_about():
    w = Intake()
    number = w.post(w.ann, blob(4000))
    w.client("bot-token").comment(REPO, number, handover_run.comment("f" * 40, MAIN, [], issue_run._of_a_proposal))      # a result about another commit, the newest
    (row,) = propose.mine(w.ann, REPO, "ann")["proposals"]
    assert row["commit"] == commit_id(blob(4000)), "the row of a proposal is named by the commit of a result and not by its own"


def test_a_returned_proposal_stays_returned_beside_a_result():
    w = Intake()
    number = w.post(w.ann, blob(4000))
    intake.return_proposal(w.reviewer, REPO, number, ["quality"])
    assert status(w.ann, REPO, number) == {"status": "returned", "reason": REASONS["quality"], "reason_codes": ["quality"]}


def test_a_proposal_whose_checks_did_not_finish_is_one_state_that_the_proposer_sends_again():
    w = Intake(run=False)
    w.hub.today = "2026-08-01T00:00:00Z"                                           # the clock of GitHub and of the reader: given, not read
    made = calendar.timegm(time.strptime(w.hub.today, "%Y-%m-%dT%H:%M:%SZ"))
    number = w.post(w.ann, blob(4000))
    head = commit_id(blob(4000))
    assert proposal_status.status(w.ann, REPO, number, now=made)["status"] == "checking"   # no result, and the issue is young
    assert proposal_status.status(w.ann, REPO, number, now=made + handover_run.LATE - 60)["status"] == "checking"
    for waited in (handover_run.LATE + 60,):                                       # no result two hours after the issue was made
        late = proposal_status.status(w.ann, REPO, number, now=made + waited)
        assert (late["status"], late["next"]) == ("stalled", "again")
    w.client("bot-token").comment(REPO, number, handover_run.comment(head, MAIN, None, issue_run._of_a_proposal))      # the same state for an `error` at once
    assert proposal_status.status(w.ann, REPO, number, now=made)["next"] == "again"
    assert propose.mine(w.ann, REPO, "ann")["proposals"][0]["status"] == "stalled"
    assert handover_run.NOTHING_FOLLOWS in handover_run.SAYS[handover_run.ERROR]    # one sentence in the result, the intake and the screen


def test_a_closed_proposal_shows_the_citys_fixed_line_and_every_state_says_what_comes_next():
    w = Intake()
    number = w.post(w.ann, blob(4000))
    done = w.take(w.admin, number)
    w.hub.close_pull(done["pull"], merged=False)
    got = status(w.ann, REPO, number)
    assert got["status"] == "closed" and got["reason"] == CLOSED_REASON and got["pull_request"].endswith(f"/pull/{done['pull']}")
    assert set(app.NEXT_OF) == set(app.STATUSES) and {app.NEXT_OF[name] for name in app.STATUSES} == {"wait", "again", "done"}
    assert [app.NEXT_OF[name] for name in ("failed", "returned", "closed", "stalled")] == ["again"] * 4 and app.NEXT_OF["merged"] == "done"


def test_an_issue_closed_with_no_pull_request_no_return_and_no_failure_is_no_proposal_row():
    w = Intake(run=False)
    dropped = w.post(w.ann, blob(4000, "dropped"))
    w.ann.rest("PATCH", f"/repos/{REPO}/issues/{dropped}", {"state": "closed", "state_reason": "not_planned"})       # its sender closes it (or sends again)
    broke = w.post(w.ann, blob(4000, "broke"))
    w.client("bot-token").comment(REPO, broke, handover_run.comment(commit_id(blob(4000, "broke")), MAIN, None, issue_run._of_a_proposal))
    w.ann.rest("PATCH", f"/repos/{REPO}/issues/{broke}", {"state": "closed", "state_reason": "not_planned"})        # closed after an `error`
    refused = w.post(w.ann, blob(4000, "refused"))
    w.client("bot-token").comment(REPO, refused, handover_run.comment(commit_id(blob(4000, "refused")), MAIN, REFUSING, issue_run._of_a_proposal))
    w.client("bot-token").rest("PATCH", f"/repos/{REPO}/issues/{refused}", {"state": "closed", "state_reason": "not_planned"})   # the run closes a `failure`
    found = propose.mine(w.ann, REPO, "ann")
    assert {row["number"]: row["status"] for row in found["proposals"]} == {refused: "failed"}
    assert sorted(row["number"] for row in found["other"]) == [dropped, broke] and all(row["state"] == "CLOSED" for row in found["other"])
    # asked by its receipt, such an issue is closed without being taken in, never waiting; a closed `failure` stays failed
    assert [status(w.ann, REPO, n) for n in (dropped, broke)] == [{"status": "dropped"}] * 2 and app.NEXT_OF["dropped"] == "again"
    assert status(w.ann, REPO, refused)["status"] == "failed"


def test_the_proposers_list_reads_texts_in_their_current_form_by_their_last_editor():
    # I31, as the intake reads: a return someone else edited last counts for nothing, and an issue whose text someone else edited
    # last is no proposal row (it stands under "other"); the proposer's own next edit makes it a row again.
    w = Intake()
    number = w.post(w.ann, blob(4000))
    intake.return_proposal(w.reviewer, REPO, number, ["quality"])
    edit = lambda who, path, body: who.rest("PATCH", f"/repos/{REPO}/{path}", {"body": body})      # noqa: E731
    comment = next(c for c in w.hub.comments.values() if c["number"] == number and c["body"].startswith(RETURNED_LINE.split("{")[0]))
    kept = comment["body"]
    assert propose.mine(w.ann, REPO, "ann")["proposals"][0]["status"] == "returned"
    edit(w.admin, f"issues/comments/{comment['id']}", "fine")                          # another edited the return away
    got = propose.mine(w.ann, REPO, "ann")["proposals"][0]
    assert got["status"] == "screening" and status(w.ann, REPO, number) == {"status": "screening"}
    edit(w.reviewer, f"issues/comments/{comment['id']}", kept)                         # its own writer's edit counts again
    assert propose.mine(w.ann, REPO, "ann")["proposals"][0]["status"] == "returned"
    body = w.hub.nodes[number]["body"]
    edit(w.admin, f"issues/{number}", body + "\n\nchanged")
    found = propose.mine(w.ann, REPO, "ann")
    assert found["proposals"] == [] and [row["number"] for row in found["other"]] == [number]
    edit(w.ann, f"issues/{number}", body)
    assert [row["number"] for row in propose.mine(w.ann, REPO, "ann")["proposals"]] == [number]


def test_a_return_counts_on_the_proposers_list_only_when_its_writer_may_write_by_the_one_test_the_intake_uses():
    w = Intake()
    w.hub.permission_open = True                                     # the proposer's token may ask who may write
    number, other = w.post(w.ann, blob(4000)), w.post(w.ann, blob(4000, "o"), gid="G2")
    w.member.comment(REPO, number, RETURNED_LINE.format(reason=REASONS["quality"]))         # an organisation member without write permission
    w.member.comment(REPO, number, RETURNED_LINE.format(reason=REASONS["quality"]))         # twice: asked once
    assert not intake.load(w.admin, REPO, number)["returned"]
    assert status(w.ann, REPO, number) == {"status": "screening"}                             # the intake and the list now say the same
    w.reviewer.comment(REPO, number, RETURNED_LINE.format(reason=REASONS["rights"]))
    assert status(w.ann, REPO, number) == {"status": "returned", "reason": REASONS["rights"], "reason_codes": ["rights"]}
    intake.return_proposal(w.reviewer, REPO, other, ["quality"])
    asked: list = []
    original = w.ann.call
    w.ann.call = lambda path, token, method="GET", payload=None: (asked.append(path), original(path, token, method, payload))[1]
    rows = proposal_status.mine(w.ann, REPO, "ann")["proposals"]
    assert sorted(row["status"] for row in rows) == ["returned", "returned"]
    assert len([p for p in asked if "/collaborators/" in p]) == 2                             # one read for each of the two logins, however many lines and issues
    w.hub.permission_open = False                                                              # a token that may not ask: the comment's own word on its writer stays the test
    w.member.comment(REPO, other, RETURNED_LINE.format(reason=REASONS["quality"]))
    assert status(w.ann, REPO, other)["status"] == "returned"


# ---- whole or nothing: what is a proposal, for the list and for a send's look ---------------------------------------------
def raw_issue(w, who, cargo: bytes, human: str = "about\n", **more) -> int:
    """A proposal as its sender's first request leaves it, never edited: the whole text is in the body, the history is empty."""
    text = built({"tile": "T1", "gid": "G1"}, cargo, human, **more)["texts"][0]
    return who.rest("POST", f"/repos/{REPO}/issues", {"title": "Update", "body": text})["number"]


def left_by_a_cut_send(w, writes: int) -> int:
    """The issue a send in several parts leaves when its connection is lost after `writes` writes; the connection is back afterwards."""
    w.hub.writes_left = writes
    try:
        w.post(w.ann, blob(273000))
    except GitHubError:
        pass
    w.hub.down, w.hub.writes_left = False, None
    return max(w.hub.nodes)


CUTS = (1, 3, 7, 9)                 # the connection is lost while the comments are made, and while the data goes in


@pytest.mark.parametrize("writes", CUTS)
def test_the_list_leaves_out_an_issue_whose_data_is_not_all_there(writes):
    w = Intake()
    whole = w.post(w.ann, blob(4000))
    left_by_a_cut_send(w, writes)
    found = propose.mine(w.ann, REPO, "ann")
    assert ([row["number"] for row in found["proposals"]], found["other"]) == ([whole], [])


@pytest.mark.parametrize("writes", CUTS)
def test_what_the_list_leaves_out_is_what_the_intake_reads_as_incomplete(writes):
    w = Intake()
    assert intake.load(w.admin, REPO, left_by_a_cut_send(w, writes))["kind"] == "incomplete"


@pytest.mark.parametrize("writes", CUTS)
def test_an_issue_whose_data_is_not_all_there_has_not_arrived(writes):
    w = Intake()
    left_by_a_cut_send(w, writes)
    assert proposal_status.arrived(w.ann, REPO, "ann", commit_id(blob(273000))) is None


def test_a_whole_proposal_has_arrived_for_its_commit():
    w = Intake()
    left_by_a_cut_send(w, 7)
    whole = w.post(w.ann, blob(273000))                                  # the same commit, sent from the beginning
    assert proposal_status.arrived(w.ann, REPO, "ann", commit_id(blob(273000))) == whole


def test_a_closed_proposal_has_not_arrived():
    w = Intake()
    number = w.post(w.ann, blob(4000))
    w.ann.rest("PATCH", f"/repos/{REPO}/issues/{number}", {"state": "closed", "state_reason": "not_planned"})
    assert proposal_status.arrived(w.ann, REPO, "ann", commit_id(blob(4000))) is None


def test_an_issue_that_was_never_edited_has_arrived():
    w = Intake(workflow=False)
    number = raw_issue(w, w.ann, blob(4000, "a"))                        # no history at all
    assert proposal_status.arrived(w.ann, REPO, "ann", commit_id(blob(4000, "a"))) == number


def test_a_commit_id_in_the_words_for_people_is_no_head():
    w = Intake(workflow=False)
    raw_issue(w, w.ann, blob(4000, "c"), human=f'about\n\n"head": "{commit_id(blob(4000, "never"))}"\n')
    assert proposal_status.arrived(w.ann, REPO, "ann", commit_id(blob(4000, "never"))) is None


@pytest.mark.parametrize("size", (100, 7))                               # the page size of GitHub's answer does not matter
def test_the_data_is_found_on_any_page_of_the_history(size):
    w = Intake(workflow=False)
    number = raw_issue(w, w.ann, blob(4000, "a"))
    for at in range(25):                                                 # the data is out of sight, then the text is edited again and again
        w.ann.rest("PATCH", f"/repos/{REPO}/issues/{number}", {"body": f"received (pending review) {at}"})
    w.hub.edit_page_size = size
    assert proposal_status.arrived(w.ann, REPO, "ann", commit_id(blob(4000, "a"))) == number


def test_a_sends_look_reads_the_repositorys_issues_by_their_creator_and_never_the_search():
    w = Intake()
    w.post(w.bob, blob(4000, "bobs"))
    number = w.post(w.ann, blob(4000))
    asked: list = []
    plain = w.ann.gql
    w.ann.gql = lambda query, *repo, **variables: (asked.append((query, variables)), plain(query, *repo, **variables))[1]
    assert proposal_status.arrived(w.ann, REPO, "ann", commit_id(blob(4000))) == number
    proposal_status.close_replaced(w.ann, REPO, "ann", number, ("T1", "G1"))
    lists = [(query, variables) for query, variables in asked if "issues(" in query]
    assert len(lists) == 2 and not any("search(" in query for query, _variables in asked), [query[:60] for query, _variables in asked]
    assert all("states:OPEN" in query and "filterBy:{createdBy:$by}" in query and variables["by"] == "ann" for query, variables in lists)


def test_someone_elses_whole_proposal_of_the_commit_has_not_arrived_for_this_account():
    w = Intake()
    w.post(w.bob, blob(4000))
    assert proposal_status.arrived(w.ann, REPO, "ann", commit_id(blob(4000))) is None


def test_a_sends_look_reads_every_page_of_the_accounts_open_issues():
    w = Intake()
    number = w.post(w.ann, blob(4000))
    for at in range(3):                                                  # newer issues of the account, each a page of its own
        w.ann.rest("POST", f"/repos/{REPO}/issues", {"title": f"A question {at}", "body": "Why is this roof flat?"})
    w.hub.issue_page_size = 1
    assert proposal_status.arrived(w.ann, REPO, "ann", commit_id(blob(4000))) == number


def test_what_a_send_replaces_is_closed_on_every_page_though_each_close_shortens_the_list():
    w = Intake()
    first, second, made = (w.post(w.ann, blob(4000, name)) for name in ("first", "second", "made"))      # three about one building
    w.hub.issue_page_size = 1
    assert sorted(proposal_status.close_replaced(w.ann, REPO, "ann", made, ("T1", "G1"))) == [first, second]
    assert [w.hub.nodes[number]["state"] for number in (first, second, made)] == ["closed", "closed", "open"]


def test_the_stand_in_lists_by_creator_only_for_a_query_that_asks_so():
    w = Intake()
    mine, theirs = w.post(w.ann, blob(4000, "mine")), w.post(w.bob, blob(4000, "theirs"))
    unfiltered = proposal_status.OPEN_Q.replace(",filterBy:{createdBy:$by}", "")
    assert unfiltered != proposal_status.OPEN_Q and "createdBy" not in unfiltered
    listed = lambda query: sorted(issue["number"] for issue in w.ann.gql(query, REPO, by="ann", cursor=None)["repository"]["issues"]["nodes"])      # noqa: E731
    assert (listed(proposal_status.OPEN_Q), listed(unfiltered)) == ([mine], [mine, theirs]), "a query that names no creator is answered as if it had"


def test_a_proposal_whose_text_someone_else_edited_last_is_not_closed_as_what_a_cut_send_left():
    w = Intake()
    number = w.post(w.ann, blob(4000))
    w.admin.rest("PATCH", f"/repos/{REPO}/issues/{number}", {"body": "changed by the city"})
    proposal_status.close_replaced(w.ann, REPO, "ann", 0, ("T1", "G1"))
    assert w.hub.nodes[number]["state"] == "open"


def test_no_state_is_named_for_a_send_that_is_under_way():
    assert "sending" not in app.STATUSES


def test_the_kit_takes_a_repository_name_exactly_as_the_citys_schema_does():
    import json
    import re
    schema = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "schemas", "city", "4dcitygml.schema.json")
    pattern = json.load(open(schema, encoding="utf-8"))["properties"]["repo"]["pattern"]
    owned = re.compile(pattern[1:-1] if pattern.startswith("^") and pattern.endswith("$") else pattern)         # `$` of a schema is the end of the text, not before a line break
    for name in ("owner/name", "_owner/name", ".github/x", "a.b/c_d.e", "-a/b", "a/b-c", "4dcitygml/sample.munich_station", "a/b/c", "a b/c", "/x", "a/", "", "ö/x", "a/b\n"):
        assert bool(app.REPOSITORY.fullmatch(name)) == bool(owned.fullmatch(name)), name
