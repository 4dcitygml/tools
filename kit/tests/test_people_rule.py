# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The people rule, held by tests: whose OK counts, whose return counts, who may publish, what an OK is for.

The release rehearsal runs with one GitHub account, so none of this is exercised on GitHub before the release: these tests are what
stands behind it. They run against the in-memory GitHub (`fake_github.py`) as `test_issue_intake.py` does. Where the double cannot
express a case, a small stand-in is written here, in the test, and said so:
  - a permission such as `maintain`, `triage` or `read` (the double knows admin / write / member -> read / none): `permissions`;
  - a permission answer that is an error: `permissions`;
  - a pull request whose head is in a fork, or whose branch is another: `pull_seen_as`;
  - the city's declaration on main and in the proposal, and git behind the receiving: `git_with` (no git runs here).
Each test names the rule it holds; the removal that proves it is in the report of the work, not in this file.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import sys
import types

import pytest

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]      # the tests, the kit

from interfaces import handover_issue as fmt  # noqa: E402
from interfaces import handover_pull_request as pr  # noqa: E402
from interfaces import handover_reply, handover_run  # noqa: E402
from issue_stage import issue_intake as intake  # noqa: E402
from issue_stage import issue_receiving as receiving  # noqa: E402
from shared.gh_client import GitHubError  # noqa: E402
from proposer.propose import SAMPLE_REASON  # noqa: E402
from intake_world import REPO, TEXT, Intake  # noqa: E402
from test_handover import blob, commit_id, refused  # noqa: E402

MAIN = "b" * 40
REFUSING = [("CityGML format", True, ["data/t.gml: not well-formed"])]
RETURN = intake.RETURNED_LINE.format(reason=intake.REASONS["rights"])
CARGO = blob(4000)


# ---- the world and its small stand-ins ------------------------------------------------------------------------------------------
def a_world(needed: "int | None" = 2, proposer=None, **more):
    """An intake world in which `needed` people must look, and one proposal (by ann unless `proposer` says another) the run has passed."""
    w = Intake(**more)
    w.reviewers = needed
    return w, w.post(proposer or w.ann, CARGO)


def person(w, login: str, role: str = "none", at: int = 0):
    """A new account with the role of the double, and its client."""
    return w.client(w.hub.add_user(f"t-{login}", login, 100 + at + len(w.hub.users), role=role))


def ok_by(who, w, number: int) -> dict:
    return who.comment(REPO, number, w.ok(number))


def state(w, number: int) -> dict:
    return intake.load(w.admin, REPO, number)


def counted(w, number: int) -> list:
    """The logins whose OK counts for the commit the issue carries."""
    got = state(w, number)
    return got["ok"].get(got["head"], [])


def edit_comment(who, comment: dict, body: str) -> None:
    who.rest("PATCH", f"/repos/{REPO}/issues/comments/{comment['id']}", {"body": body})


def permissions(w, table: dict) -> None:
    """Stand-in for what the double lacks: the answers of `GET /collaborators/{login}/permission` by login. A value is the permission
    word GitHub would say (`maintain`, `triage`, `read` too) or an HTTP status for an error; logins not in the table are the double's own."""
    real = w.hub._permission

    def answer(user, payload, query, login):
        if login in table and user["role"] in ("write", "admin", "bot"):
            what = table[login]
            return (what, {"message": "stood in"}) if isinstance(what, int) else (200, {"permission": what})
        return real(user, payload, query, login)
    w.hub._permission = answer


def carry(w, number: int, cargo: bytes, title: str = "Update textures: G1", text: str = TEXT) -> None:
    """The proposer edits the issue so that it carries another commit (and, if given, other words): the same as a send again, in one issue."""
    said = fmt.words(title, text, SAMPLE_REASON, ("T1", "G1"))
    w.hub.nodes[number]["title"] = title
    w.ann.rest("PATCH", f"/repos/{REPO}/issues/{number}", {"body": fmt.build(said, cargo, commit_id(cargo))["texts"][0]})


def published(needed: int = 2, run: bool = True):
    """A proposal published by the first `needed` of the city's people, its copy's check passed: (world, issue, pull, head)."""
    w, number = a_world(needed, run=run)
    head = state(w, number)["head"]
    for who in (w.reviewer, w.second)[:needed]:
        done = w.take(who, number)
    w.hub.nodes[done["pull"]]["check"] = "success"
    return w, number, done["pull"], head


def pull_seen_as(w, change) -> None:
    """Stand-in for what the double lacks: `GET /pulls/{n}` as `change(view)` makes it (a head in a fork, another branch)."""
    real = w.hub._pull_get

    def get(user, payload, query, number):
        status, view = real(user, payload, query, number)
        return status, change(view) if status == 200 else view
    w.hub._pull_get = get
    w.hub._pull_get_real = real


def pull_seen_right(w) -> None:
    w.hub._pull_get = w.hub._pull_get_real


# ---- rule 1: who counts --------------------------------------------------------------------------------------------------------
KEPT = ("admin", "write")        # what the kit takes as counting: `permission` is admin or write (shared/gh_client.of_the_city)


def test_rule_1_only_an_account_with_write_permission_counts_for_an_ok():
    w, number = a_world()
    names = ("admin", "maintain", "write", "triage", "read", "none")
    people = {perm: person(w, f"p-{perm}") for perm in names}
    permissions(w, {f"p-{perm}": perm for perm in names} | {"p-gone": 404})
    people["gone"] = person(w, "p-gone")
    for who in (*people.values(), w.member, w.bob):                       # everyone writes the very words
        ok_by(who, w, number)
    assert counted(w, number) == sorted(f"p-{perm}" for perm in KEPT)      # maintain and triage as such do not count: only what GitHub's `permission` says
    assert w.said(number)[0]["body"] == w.ok(number)


def test_rule_1_only_an_account_with_write_permission_counts_for_a_return():
    for perm in ("admin", "maintain", "write", "triage", "read", "none", "gone", "member"):
        w, number = a_world()
        who = person(w, f"p-{perm}", role="member" if perm == "member" else "none")
        permissions(w, {f"p-{perm}": 404 if perm == "gone" else perm})
        who.comment(REPO, number, RETURN)
        assert state(w, number)["returned"] is (perm in KEPT), perm


def test_rule_1_an_answer_that_cannot_be_had_is_an_error_and_never_a_no():
    w, number = a_world()
    who = person(w, "p-unknown")
    permissions(w, {"p-unknown": 500})
    who.comment(REPO, number, RETURN)
    with pytest.raises(GitHubError):                   # a return must not fall away because GitHub did not answer
        state(w, number)


# ---- rule 2: the proposer ------------------------------------------------------------------------------------------------------
def test_rule_2_the_proposers_own_ok_and_return_never_count_whatever_their_permission():
    for role in ("write", "admin"):
        w = Intake()
        w.reviewers = 2
        mine = person(w, "p-mine", role=role)
        number = w.post(mine, CARGO)
        ok_by(mine, w, number)                                                      # theirs, with permission
        assert counted(w, number) == []
        done = w.take(w.reviewer, number)                                           # one other person: not enough
        assert done["pull"] is None and done["looked"] == ["city-reviewer"], role
        mine.comment(REPO, number, RETURN)                                          # their own return stops nothing
        assert state(w, number)["returned"] is False
        assert w.take(w.second, number)["pull"], role


def test_rule_2_the_proposer_cannot_publish_and_writes_nothing():
    for role in ("write", "admin"):
        w = Intake()
        w.reviewers = 1
        mine = person(w, "p-mine", role=role)
        number = w.post(mine, CARGO)
        before = len(w.said())
        refused(lambda: w.take(mine, number), "a proposal is looked at and published by someone other than its proposer")
        assert len(w.said()) == before and not w.pushed and state(w, number)["pulls"] == []


# ---- rule 3: once per person ---------------------------------------------------------------------------------------------------
def test_rule_3_an_ok_counts_once_per_person():
    w, number = a_world()
    ok_by(w.reviewer, w, number)
    ok_by(w.reviewer, w, number)                                                    # two OK lines of one person
    assert counted(w, number) == ["city-reviewer"]
    done = w.take(w.reviewer, number)                                               # and a third by publishing
    assert done["pull"] is None and done["looked"] == ["city-reviewer"] and done["needed"] == 2 and not w.pushed
    stale = w.second.comment(REPO, number, handover_reply.OK_LINE.format(token=state(w, number)["head"], words="0" * 40))
    assert counted(w, number) == ["city-reviewer"]                                  # an OK for no words counts for nothing
    edit_comment(w.second, stale, w.ok(number))                                     # an OK edited into the right one counts, once
    edit_comment(w.second, stale, w.ok(number))
    assert counted(w, number) == ["city-reviewer", "city-second"]


def test_rule_3_ok_return_ok_of_one_person_is_one_person_and_the_return_stands():
    w, number = a_world()
    ok_by(w.reviewer, w, number)
    w.reviewer.comment(REPO, number, RETURN)
    ok_by(w.reviewer, w, number)
    got = state(w, number)
    assert got["ok"][got["head"]] == ["city-reviewer"] and got["returned"] is True      # the later OK does not take the return back
    refused(lambda: w.take(w.second, number), "returned")


# ---- rule 4: an OK is for exactly one commit -------------------------------------------------------------------------------------
def test_rule_4_an_ok_for_commit_a_does_not_count_for_b_at_publication():
    w, number = a_world()
    first = state(w, number)["head"]
    ok_by(w.reviewer, w, number)
    ok_by(w.second, w, number)                                                      # two OKs for A
    carry(w, number, blob(4000, "b"))                                               # the same words, another commit
    got = state(w, number)
    assert got["head"] != first and set(got["ok"]) == {first} and got["result"]["head"] == got["head"]
    done = w.take(w.admin, number)                                                  # B has none of them
    assert done["pull"] is None and done["looked"] == ["city-admin"] and not w.pushed


def test_rule_4_an_ok_for_commit_a_does_not_count_for_b_at_the_merge():
    w, number = a_world(1)
    ok_by(w.reviewer, w, number)
    ok_by(w.second, w, number)
    carry(w, number, blob(4000, "b"))
    done = w.take(w.admin, number)                                                  # published for B: the city asked for one, the admin's
    assert done["pull"] and done["looked"] == ["city-admin"]
    w.hub.nodes[done["pull"]]["check"] = "success"
    refused(lambda: intake.merge(w.admin, REPO, number, 2), f"pull request #{done['pull']} is not merged: 1 of 2 have given their OK for its commit (city-admin)")
    assert not w.hub.nodes[done["pull"]]["merged"]


# ---- rule 5: the words ---------------------------------------------------------------------------------------------------------
def test_rule_5_an_ok_holds_only_for_the_title_and_text_it_was_given_for():
    w, number = a_world()
    ok_by(w.reviewer, w, number)
    assert counted(w, number) == ["city-reviewer"]
    w.hub.nodes[number]["title"] = "Another title"                                    # title changed
    assert counted(w, number) == [] and state(w, number)["reworded"] == ["city-reviewer"]
    w.hub.nodes[number]["title"] = "Update textures: G1"                            # restored: the old OK counts again
    assert counted(w, number) == ["city-reviewer"] and state(w, number)["reworded"] == []
    ok_by(w.second, w, number)
    assert counted(w, number) == ["city-reviewer", "city-second"]
    carry(w, number, CARGO, text=TEXT + "\nAnd one more thing.")                    # text changed (the same commit)
    got = state(w, number)
    assert got["ok"] == {} and got["reworded"] == ["city-reviewer", "city-second"]
    carry(w, number, CARGO)                                                         # restored
    assert counted(w, number) == ["city-reviewer", "city-second"] and state(w, number)["reworded"] == []
    w.hub.nodes[number]["title"] = "Another title"                                  # both changed ...
    carry(w, number, CARGO, title="Another title", text=TEXT + "\nAnd one more thing.")
    assert counted(w, number) == []
    w.hub.nodes[number]["title"] = "Update textures: G1"                            # ... and both restored
    carry(w, number, CARGO)
    assert counted(w, number) == ["city-reviewer", "city-second"]


def test_rule_5_the_publication_after_a_change_of_words_needs_new_oks():
    w, number = a_world()
    ok_by(w.reviewer, w, number)
    w.hub.nodes[number]["title"] = "Another title"
    done = w.take(w.second, number)
    assert done["pull"] is None and done["looked"] == ["city-second"] and done["reworded"] == ["city-reviewer"] and not w.pushed


# ---- rule 6: what only looks like an OK ----------------------------------------------------------------------------------------------
def test_rule_6_a_text_that_only_looks_like_an_ok_line_does_not_count():
    w, number = a_world()
    ok = w.ok(number)
    ok_by(w.bob, w, number)                                                         # written by a stranger
    ok_by(w.member, w, number)                                                      # by a member without write permission
    for body in (f"I agree.\n{ok}", f"> {ok}", f"{ok}\nand a word more", f"```\n{ok}\n```", f"`{ok}`", f"{ok} thanks", f"{ok}.",
                 f"So: {ok}", f"{ok}\n\n{ok}"):
        w.reviewer.comment(REPO, number, body)                                      # in a city person's longer comment, in a code block, with trailing words
        assert counted(w, number) == [], body
    sure = w.reviewer.comment(REPO, number, ok)                                     # the line itself
    assert counted(w, number) == ["city-reviewer"]
    edit_comment(w.second, sure, ok + " ")                                          # edited by someone else (also a writer): the text is not theirs
    assert state(w, number)["ok"] == {} or counted(w, number) == []
    own = w.second.comment(REPO, number, "placeholder")
    edit_comment(w.second, own, ok)                                                 # the author's own edit counts
    assert counted(w, number) == ["city-second"]
    edit_comment(w.admin, own, ok + "\n")                                           # the same comment, last edited by another
    assert counted(w, number) == []


def test_rule_6_a_return_that_only_looks_like_one_does_not_count():
    w, number = a_world()
    for who, body in ((w.bob, RETURN), (w.reviewer, "Please do not " + RETURN), (w.reviewer, "> " + RETURN), (w.reviewer, "```\n" + RETURN + "\n```"),
                      (w.reviewer, "I will look. " + RETURN)):
        who.comment(REPO, number, body)
    assert state(w, number)["returned"] is False                                    # a stranger's; and none begins the comment
    mine = w.reviewer.comment(REPO, number, "placeholder")
    edit_comment(w.reviewer, mine, RETURN)
    edit_comment(w.second, mine, RETURN + " ")                                      # last edited by someone else
    assert state(w, number)["returned"] is False


# ---- rule 7: returns -------------------------------------------------------------------------------------------------------------
def test_rule_7_a_return_by_a_city_person_stops_publication_before_the_receiving_even_when_another_ok_stands():
    w, number = a_world()
    ok_by(w.reviewer, w, number)                                                    # an OK stands
    w.second.comment(REPO, number, RETURN)                                          # another city person hands it back
    entered, before = [], len(w.said())

    @contextlib.contextmanager
    def gate(got):
        entered.append(got["head"])
        with w.gate(got) as both:
            yield both
    refused(lambda: w.take(w.admin, number, gate=gate), "returned: it has to be sent again")
    assert entered == [] and not w.pushed and len(w.said()) == before              # the receiving is not even started, no OK is written


def test_rule_7_a_return_that_arrives_while_the_commit_is_received_stops_publication():
    w, number = a_world()
    ok_by(w.reviewer, w, number)

    @contextlib.contextmanager
    def gate(got):
        with w.gate(got) as both:
            w.second.comment(REPO, number, RETURN)                                  # while the machine takes its time
            yield both
    before = len(w.said())
    refused(lambda: w.take(w.admin, number, gate=gate), "returned: it has to be sent again")
    assert not w.pushed and len(w.said()) == before + 1 and state(w, number)["pulls"] == []      # only the return itself was written


def test_rule_7_a_return_by_a_city_person_stops_the_merge_even_when_the_oks_stand():
    w, number, pull, _head = published()
    w.second.comment(REPO, number, RETURN)                                          # written by hand after the publication
    assert len(counted(w, number)) == 2
    refused(lambda: intake.merge(w.admin, REPO, number), "returned: it has to be sent again")
    assert not w.hub.nodes[pull]["merged"]


def test_rule_7_a_return_by_an_account_that_is_not_of_the_city_stops_nothing():
    w, number = a_world()
    ok_by(w.reviewer, w, number)
    for who in (w.bob, w.member, w.ann):                                            # a stranger, a member without write, the proposer
        who.comment(REPO, number, RETURN)
    assert state(w, number)["returned"] is False
    done = w.take(w.second, number)
    assert done["pull"] and done["looked"] == ["city-reviewer", "city-second"]
    w.hub.nodes[done["pull"]]["check"] = "success"
    assert intake.merge(w.admin, REPO, number)["pull"] == done["pull"]


# ---- rule 8: the run's result ------------------------------------------------------------------------------------------------------
def test_rule_8_nothing_is_published_without_the_runs_success_for_this_commit_by_the_actions_bot():
    w, number = a_world(run=False)                                                  # the run has written nothing
    head = state(w, number)["head"]
    bot = w.client("bot-token")
    asked, entered = [len(w.said())], []

    @contextlib.contextmanager
    def gate(got):
        entered.append(got["head"])
        with w.gate(got) as both:
            yield both

    def stopped(why: str) -> None:
        refused(lambda: w.take(w.second, number, gate=gate), why)
        assert not w.pushed and state(w, number)["pulls"] == [] and len(w.said()) == asked[0]      # refused before any OK is written
        assert entered == []                                                        # and before the receiving is started
    stopped("has written no result for this commit yet")
    for stranger in (w.ann, w.bob, w.reviewer, w.admin, w.member):                  # a comment that only looks like the result
        stranger.comment(REPO, number, handover_run.comment(head, MAIN, []))
    asked[0] = len(w.said())
    stopped("has written no result for this commit yet")
    bot.comment(REPO, number, handover_run.comment(commit_id(b"another"), MAIN, []))      # a success for another commit
    stopped("has written no result for this commit yet")
    bot.comment(REPO, number, handover_run.comment(head, MAIN, REFUSING))           # failure
    stopped("found something to put right in this commit")
    bot.comment(REPO, number, handover_run.comment(head, MAIN, None))               # error
    stopped("could not finish judging this commit")
    good = bot.comment(REPO, number, handover_run.comment(head, MAIN, []))
    edit_comment(w.reviewer, good, handover_run.comment(head, "c" * 40, []))        # its text still reads as a success, but someone else edited it last
    stopped("could not finish judging this commit")                                 # the older result stands
    bot.comment(REPO, number, handover_run.comment(head, MAIN, []))                 # the bot's own, newest
    assert w.take(w.second, number)["looked"] == ["city-second"]                    # now an OK is given


def test_rule_8_a_result_that_turns_into_a_failure_while_the_commit_is_received_stops_publication():
    w, number = a_world()
    head = state(w, number)["head"]
    ok_by(w.reviewer, w, number)

    @contextlib.contextmanager
    def gate(got):
        with w.gate(got) as both:
            w.client("bot-token").comment(REPO, number, handover_run.comment(head, MAIN, REFUSING))      # the run judges anew meanwhile
            yield both
    before = len(w.said())
    refused(lambda: w.take(w.second, number, gate=gate), "found something to put right in this commit")
    assert not w.pushed and len(w.said()) == before and state(w, number)["pulls"] == []


def test_rule_8_a_result_that_is_no_success_stops_the_merge_and_a_strangers_success_does_not_undo_it():
    w, number, pull, head = published()
    bot = w.client("bot-token")
    bot.comment(REPO, number, handover_run.comment(head, MAIN, REFUSING))           # the run found something after all
    w.bob.comment(REPO, number, handover_run.comment(head, MAIN, []))               # a stranger writes a success
    refused(lambda: intake.merge(w.admin, REPO, number), "has not judged this commit and passed it")
    bot.comment(REPO, number, handover_run.comment(head, MAIN, []))
    assert intake.merge(w.admin, REPO, number)["pull"] == pull


# ---- rule 9: how many look ---------------------------------------------------------------------------------------------------------
def test_rule_9_with_two_asked_one_ok_does_not_publish():
    w, number = a_world(2)
    first = w.take(w.reviewer, number)
    assert first["pull"] is None and first["needed"] == 2 and first["looked"] == ["city-reviewer"] and not w.pushed
    assert w.take(w.reviewer, number)["pull"] is None                               # and the same person again
    assert w.take(w.second, number)["pull"]


def test_rule_9_a_declaration_that_says_nothing_asks_for_the_kits_two():
    w, number = a_world(None)
    first = w.take(w.reviewer, number)
    assert first["needed"] == intake.NEEDED == 2 and first["pull"] is None


def git_with(monkeypatch, w, main: str, proposal: str, stale: str = ""):
    """Stand-in for git behind the receiving (no git runs): the city's declaration as the city's main holds it (`main`, which is what the
    clone's `origin/main` is), as the proposal's own commit holds it (`proposal`), and a stale local main (`stale`)."""
    held = {"refs/heads/main": main, receiving.RECEIVED: proposal, "m" * 40: main, "refs/remotes/origin/main": main}
    held["refs/heads/main@clone"] = stale
    shown = []
    clone = {"is": False}

    def git(repo, *args, check=True, **how):
        said = lambda out="": types.SimpleNamespace(stdout=out, returncode=0)       # noqa: E731
        if args[0] == "show":
            ref = args[1].split(":")[0]
            shown.append(ref)
            return said(held["refs/heads/main@clone"] if (repo == "clone" and ref == "refs/heads/main") else held.get(ref, ""))
        if args[0] == "rev-parse":
            return said("m" * 40 + "\n")
        if args[0] == "remote":
            return said("url\n")
        if args[0] == "push":
            branch = args[-1].split("refs/heads/")[1]
            w.hub.branches.add(branch)
            w.hub.heads[branch] = clone.get("head", "")
            return said()
        return said()
    monkeypatch.setattr(receiving, "git", git)

    @contextlib.contextmanager
    def received(_clone, got, _checks=None):
        clone["head"] = got["head"]
        yield "repo", {"problems": [], "checked": None}
    monkeypatch.setattr(receiving, "received", received)
    return shown


def reader(text: str) -> "int | None":
    """The reader of the city's declaration the entry hands in (receiving.REVIEWERS): a number of people, 1 or more; none when absent."""
    value = json.loads(text or "{}").get("proposal_reviewers")
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"gives 'proposal_reviewers' as {value!r}, which is not a number of people (1 or more)")
    return value


def test_rule_9_the_number_is_read_from_the_citys_main_not_from_the_proposal(monkeypatch):
    w, number = a_world(2)
    shown = git_with(monkeypatch, w, main='{"proposal_reviewers": 2}', proposal='{"proposal_reviewers": 1}')
    gate = receiving.gate("clone", None, reader)
    head = state(w, number)["head"]
    first = intake.publish(w.reviewer, REPO, number, head, gate)
    assert first["needed"] == 2 and first["pull"] is None and "refs/heads/main" in shown and receiving.RECEIVED not in shown      # the proposal's own 1 is not read
    assert intake.publish(w.second, REPO, number, head, gate)["pull"]


def test_rule_9_a_declaration_without_the_number_is_the_kits_two_and_an_invalid_one_stops_the_publication(monkeypatch):
    w, number = a_world(2)
    git_with(monkeypatch, w, main="{}", proposal='{"proposal_reviewers": 1}')
    head = state(w, number)["head"]
    gate = receiving.gate("clone", None, reader)
    first = intake.publish(w.reviewer, REPO, number, head, gate)
    assert first["needed"] == 2 and first["pull"] is None                           # silent: NEEDED
    before = len(w.said())
    for wrong in ('{"proposal_reviewers": 0}', '{"proposal_reviewers": "2"}', '{"proposal_reviewers": true}', '{"proposal_reviewers": 1.5}',
                  '{"proposal_reviewers": -1}'):
        git_with(monkeypatch, w, main=wrong, proposal="{}")
        with pytest.raises(receiving.NotReady):                                     # never "nobody need look": the proposal waits, nothing is written
            intake.publish(w.second, REPO, number, head, receiving.gate("clone", None, reader))
        assert len(w.said()) == before and not w.pushed and state(w, number)["pulls"] == [], wrong


def test_rule_9_the_merge_reads_the_number_from_origins_main_not_from_the_local_one(monkeypatch):
    w, _number = a_world(2)
    git_with(monkeypatch, w, main='{"proposal_reviewers": 2}', proposal="{}", stale='{"proposal_reviewers": 1}')
    assert receiving.declared("clone", reader) == 2 and receiving.declared("clone", None) is None
    git_with(monkeypatch, w, main='{"proposal_reviewers": 0}', proposal="{}")
    with pytest.raises(receiving.NotReady):
        receiving.declared("clone", reader)


# ---- rule 10: the merge refuses a copy that is not the judged commit's own ---------------------------------------------------------
def test_rule_10_the_merge_refuses_a_pull_request_from_a_fork():
    for repo in ({"full_name": "somebody/repo"}, None):                             # a fork; a fork that was deleted
        w, number, pull, _head = published()
        pull_seen_as(w, lambda view: {**view, "head": {**view["head"], "repo": repo}})
        refused(lambda: intake.merge(w.admin, REPO, number), f"pull request #{pull} is not merged: this is not the pull request made for issue #{number}")
        assert "merge" not in w.hub.nodes[pull] and not w.hub.nodes[pull]["merged"]
        pull_seen_right(w)
        assert intake.merge(w.admin, REPO, number)["pull"] == pull                  # the same copy, from the city's own repository, is merged


def test_rule_10_the_merge_refuses_a_pull_request_whose_head_is_not_the_judged_commit():
    w, number, pull, head = published()
    pull_seen_as(w, lambda view: {**view, "head": {**view["head"], "sha": commit_id(b"one more commit")}})
    refused(lambda: intake.merge(w.admin, REPO, number), "is not merged: the head is not the commit the branch names")
    pull_seen_right(w)
    w.hub.heads[pr.branch(number, head)] = commit_id(b"one more commit")           # and the branch moved on GitHub's side
    refused(lambda: intake.merge(w.admin, REPO, number), "is not merged")
    assert not w.hub.nodes[pull]["merged"]
    w.hub.heads[pr.branch(number, head)] = head
    assert intake.merge(w.admin, REPO, number)["pull"] == pull


def test_rule_10_the_merge_refuses_a_head_that_the_run_did_not_judge():
    w, number, pull, head = published()
    bot = w.client("bot-token")
    bot.comment(REPO, number, handover_run.comment(head, MAIN, REFUSING))
    refused(lambda: intake.merge(w.admin, REPO, number), "has not judged this commit and passed it")
    assert not w.hub.nodes[pull]["merged"]


def test_rule_10_the_merge_refuses_a_branch_that_names_another_commit():
    w, number, pull, head = published()
    other = pr.branch(number, commit_id(b"another commit"))
    pull_seen_as(w, lambda view: {**view, "head": {**view["head"], "ref": other}})     # the head commit is the judged one, the branch is named for another
    refused(lambda: intake.merge(w.admin, REPO, number), "the head is not the commit the branch names")
    assert not w.hub.nodes[pull]["merged"]


def test_rule_10_the_merge_refuses_a_branch_that_is_not_the_proposals_intake_branch():
    for name in ("docs/entrance", pr.branch(99, "a" * 40), "main"):
        w, number, pull, _head = published()
        pull_seen_as(w, lambda view: {**view, "head": {**view["head"], "ref": name}})
        refused(lambda: intake.merge(w.admin, REPO, number), "is not merged: ")
        assert not w.hub.nodes[pull]["merged"], name


# ---- rule 11: who the merge names --------------------------------------------------------------------------------------------------------
def a_crowd(by: str):
    """A proposal whose OK lines are written by: an admin for words that change afterwards, the proposer (a person of the city), a stranger,
    and then the two who count. Returns (world, issue, pull); the copy is merged `by` hand or by GitHub itself."""
    w = Intake()
    w.reviewers = 2
    mine = person(w, "p-proposer", role="write")
    number = w.post(mine, CARGO)
    ok_by(w.admin, w, number)                                                       # for the old title
    w.hub.nodes[number]["title"] = "Update textures: G1 (reworded)"
    ok_by(mine, w, number)                                                          # the proposer's own
    ok_by(w.bob, w, number)                                                         # a stranger's
    ok_by(w.member, w, number)                                                      # a member without write permission
    assert w.take(w.reviewer, number)["pull"] is None
    pull = w.take(w.second, number)["pull"]
    return w, number, pull


def test_rule_11_the_merge_commit_names_exactly_the_people_whose_oks_counted_by_hand():
    w, number, pull = a_crowd("hand")
    w.hub.nodes[pull]["check"] = "success"
    w.hub.nodes[pull].pop("auto", None)
    done = intake.merge(w.admin, REPO, number)
    assert done["looked"] == ["city-reviewer", "city-second"]
    assert w.hub.nodes[pull]["merge"]["commit_message"] == "Reviewed-by: city-reviewer\nReviewed-by: city-second"


def test_rule_11_the_merge_commit_names_exactly_the_people_whose_oks_counted_by_github_itself():
    w, number, pull = a_crowd("auto")
    assert w.hub.nodes[pull]["auto"]["body"] == "Reviewed-by: city-reviewer\nReviewed-by: city-second"
    w.hub.check_run(pull, "success")
    assert w.hub.nodes[pull]["merged"] and w.hub.nodes[pull]["merge"]["commit_message"] == "Reviewed-by: city-reviewer\nReviewed-by: city-second"
