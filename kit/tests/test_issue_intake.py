# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Tests of the city's people at work on GitHub, against the in-memory GitHub: reading
the issues back, the run's result as the gate, the OKs, publication (handover 2), the
merge, return, the close of what was closed unmerged, deletion. The run on the issue is
the test world's (it passes a commit unless a test says otherwise); the receiving on
the intake's computer is stood in for by a gate that lets the commit pass.
"""
from __future__ import annotations

import base64
import contextlib
import os
import sys

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]      # the tests, the kit

from interfaces import handover_issue as fmt  # noqa: E402
from interfaces import handover_pull_request as pr  # noqa: E402
from interfaces import handover_reply, handover_run  # noqa: E402
from issue_stage import issue_intake as intake  # noqa: E402
from workflow import issue_run  # noqa: E402
from shared.gh_client import MAIL_WAIT  # noqa: E402
from intake_world import BODY, REASON_HEADING, REPO, Intake  # noqa: E402
from test_handover import ABOUT, a_later_version, blob, built, commit_id, refused  # noqa: E402

MAIN = "b" * 40                    # the city's main in a world without git
REFUSING = [("CityGML format", True, ["data/t.gml: not well-formed"])]



def test_a_later_encoding_is_an_addition_on_the_whole_way():
    w = Intake()                                                    # the city's intake is today's
    with a_later_version():
        number = w.post(w.ann, blob(120000), encoding="base32768")  # a sender of a later version
    assert not any(fmt.has_image_data(text) for text in w.in_sight())
    got = intake.load(w.admin, REPO, number)
    assert (got["kind"], got["why"]) == ("unknown-format", "encoding") and w.numbers() == [number]   # listed, named
    refused(lambda: intake.publish(w.admin, REPO, number, "", w.gate), "cannot be published")
    older = w.post(w.bob, blob(7000, "b"), gid="G2")                # base64 goes on working beside it
    with a_later_version():                                         # the city's people update: both are taken up
        w.take(w.admin, number)
        w.take(w.admin, older)
    assert w.pushed == [blob(120000), blob(7000, "b")]


def test_proposal_from_send_to_merge():
    w = Intake()
    cargo = blob(273000)
    number = w.post(w.ann, cargo)
    hub = w.hub
    assert w.waited == [MAIL_WAIT]
    assert not any(fmt.has_image_data(mail) for mail in hub.emails)             # the mails hold the description only
    body = hub.nodes[number]["body"]
    assert body.startswith("## Change") and REASON_HEADING in body.splitlines() and body.endswith(fmt.PLACEHOLDER)
    assert fmt.MARK not in body and not any(fmt.has_image_data(text) for text in w.in_sight())   # the text for people stays, the data goes
    assert [who for who, _text in hub.nodes[number]["versions"]] == ["ann", "ann", "ann"]   # created, data in, out of sight
    assert w.numbers() == [number]

    got = intake.load(w.reviewer, REPO, number)
    assert got["kind"] == "proposal" and got["cargo"] == cargo and got["author"] == "ann" and got["pulls"] == []
    refused(lambda: w.take(w.ann, number), "someone other than its proposer")
    done = w.take(w.reviewer, number)
    pull = hub.nodes[done["pull"]]
    assert pull["head"] == pr.branch(number, commit_id(cargo)) and pull["title"] == "Update textures: G1"   # what handover 2 lays down
    lines = pull["body"].splitlines()
    assert lines[0] == pr.closes_line(number) and REASON_HEADING in lines and all(line in pull["body"] for line in BODY.splitlines())
    assert pull["body"] == intake.description(number, got["words"]) and pull["body"].startswith(pr.closes_line(number) + "\n\n")      # the fair copy: nothing of the city's record
    assert "city-reviewer" not in pull["body"] and "Rights-Text" not in pull["body"] and set(got["words"]) == set(fmt.WORDS)
    assert w.ok(number) in [c["body"] for c in hub.comments.values()]
    assert w.pushed == [cargo]                                                  # the proposer's commit, byte for byte
    assert intake.load(w.admin, REPO, number)["pulls"] == [done["pull"]] and hub.nodes[number]["state"] == "open"
    assert w.numbers() == []                                                    # off the intake list: GitHub ties the pull request to it
    refused(lambda: w.take(w.admin, number), "already taken up")
    refused(lambda: intake.return_proposal(w.admin, REPO, number, ["quality"]), "not yet published")
    hub.close_pull(done["pull"], merged=True)
    assert hub.nodes[number]["state"] == "closed" and hub.nodes[number]["state_reason"] == "completed"


def test_as_many_people_look_as_the_city_asks_for():
    w = Intake()
    w.reviewers = None                                                                  # this city's declaration does not say
    number = w.post(w.ann, blob(4000))
    token = intake.load(w.admin, REPO, number)["head"]
    for anyone in (w.bob, w.member):                                                    # anyone can write the words;
        anyone.comment(REPO, number, w.ok(number))                 # a member of the organisation is not yet of the city
    first = intake.publish(w.reviewer, REPO, number, token, w.gate)             # no number given: the default
    assert first["needed"] == intake.NEEDED == 2 and first["pull"] is None and first["looked"] == ["city-reviewer"]
    assert w.take(w.reviewer, number)["looked"] == ["city-reviewer"] and not w.pushed   # the same person twice is one
    assert sum(c["body"] == w.ok(number) for c in w.hub.comments.values()) == 3   # theirs and one of the reviewer's
    refused(lambda: w.take(w.second, number, more=0), "how many people must look is 1 or more, not 0")
    assert w.take(w.second, number, more=3)["pull"] is None                             # the publisher may ask for more people,
    assert sum(c["body"] == w.ok(number) for c in w.hub.comments.values()) == 4 and not w.pushed
    done = w.take(w.second, number, more=1)                                             # and never for fewer than the city
    assert done["pull"] and done["needed"] == 2 and done["looked"] == ["city-reviewer", "city-second"] and len(w.pushed) == 1
    assert "city-" not in w.hub.nodes[done["pull"]]["body"]                              # who looked is the merge commit's to say
    own = w.post(w.reviewer, blob(4000, "own"), gid="G3")                              # one of the city's people proposes
    refused(lambda: w.take(w.reviewer, own), "someone other than its proposer")
    before = len(w.hub.comments)
    for outsider in (w.bob, w.member):
        refused(lambda: w.take(outsider, own), "only people who may write")              # and writes no OK on the way
    assert len(w.hub.comments) == before


def test_how_many_must_look_is_the_citys_to_say_not_the_publishers():
    for declared, more, needed in ((None, None, 2), (None, 1, 2), (None, 3, 3), (1, None, 1), (1, 2, 2), (3, None, 3), (3, 1, 3), (3, 2, 3), (3, 4, 4)):
        w = Intake()
        w.reviewers = declared
        number = w.post(w.ann, blob(4000))
        people = [w.reviewer, w.second, w.admin, w.client(w.hub.add_user("t-fourth", "city-fourth", 15, role="write"))]
        told = [w.take(who, number, more=more) for who in people[:needed]]
        assert [done["needed"] for done in told] == [needed] * needed, (declared, more)
        assert [bool(done["pull"]) for done in told] == [False] * (needed - 1) + [True], (declared, more)      # not one person sooner
    for wrong in (0, -1):                                           # refused before anything is asked or written
        w = Intake()
        number = w.post(w.ann, blob(4000))
        refused(lambda: w.take(w.reviewer, number, more=wrong), "how many people must look is 1 or more")
        assert not w.said() and not w.pushed
    assert intake.NEEDED == 2 and "(push, asked)" in intake.GATE


def test_an_ok_is_for_the_commit_that_was_looked_at():
    w = Intake()
    number = w.post(w.ann, blob(4000))
    reviewed = intake.load(w.admin, REPO, number)["head"]
    again = built(ABOUT, blob(4000, "other"))
    w.ann.rest("PATCH", f"/repos/{REPO}/issues/{number}", {"body": again["texts"][0]})   # the author edits afterwards
    refused(lambda: intake.publish(w.admin, REPO, number, reviewed, w.gate), "changed")
    assert not w.pushed and w.numbers() == [number]


def test_a_commit_the_machine_refuses_gets_no_ok_and_stays_in_the_intake():
    w = Intake()
    number = w.post(w.ann, blob(4000))

    @contextlib.contextmanager
    def refuse(_got):
        raise ValueError("the commit is refused: changes a file that is not data")
        yield
    refused(lambda: w.take(w.admin, number, gate=refuse), "not data")
    assert w.numbers() == [number] and not [n for n in w.hub.nodes.values() if n["pull"]]
    assert not w.said()                                          # no OK stands for it


def test_two_who_take_it_up_at_once_leave_one_pull_request():
    w = Intake()
    number = w.post(w.ann, blob(4000))

    @contextlib.contextmanager
    def overtaken(got):
        w.take(w.second, number)                 # the other one is through while this one still checks the commit
        with w.gate(got) as push:
            yield push
    done = w.take(w.reviewer, number, gate=overtaken)
    pulls = [n["number"] for n in w.hub.nodes.values() if n["pull"]]
    assert pulls == [done["pull"]] and intake.load(w.admin, REPO, number)["pulls"] == pulls and w.numbers() == []


def test_a_closing_line_of_the_proposer_closes_nothing():
    w = Intake()
    victim = w.post(w.bob, blob(4000, "v"), gid="G7")               # someone else's proposal, still to be looked at
    text = f"My change.\n\n{pr.closes_line(victim)}\nFixes: owner/repo#{victim} and see #{victim}.\n"
    mine = w.post(w.ann, blob(4000, "m"), gid="G8", body=text)
    done = w.take(w.admin, mine)
    body = w.hub.nodes[done["pull"]]["body"]
    assert body.splitlines()[0] == pr.closes_line(mine) and len(pr.CLOSES_RE.findall(body)) == 1
    assert f"Closes&nbsp;#{victim}" in body and f"Fixes:&nbsp;owner/repo#{victim} and see #{victim}." in body     # the words stay, a plain mention too
    assert w.numbers() == [victim]                                # GitHub ties my pull request to my issue only
    w.hub.close_pull(done["pull"], merged=True)
    assert {n: w.hub.nodes[n]["state"] for n in (victim, mine)} == {victim: "open", mine: "closed"}


def test_a_returned_proposal_is_not_taken_up_and_waits_to_be_deleted():
    w = Intake()
    number = w.post(w.ann, blob(4000))
    for anyone in (w.bob, w.member):                               # the words alone hand nothing back
        anyone.comment(REPO, number, intake.RETURNED_LINE.format(reason="x"))
    assert not intake.load(w.admin, REPO, number)["returned"] and w.numbers() == [number]
    intake.return_proposal(w.reviewer, REPO, number, ["quality"])
    assert w.hub.nodes[number]["state"] == "open" and intake.load(w.admin, REPO, number)["returned"]
    assert any("returned - reason: an image cannot be used as it is" in mail for mail in w.hub.emails)
    refused(lambda: w.take(w.admin, number), "returned")           # it has to be sent again
    again = w.post(w.ann, blob(4000, "better"))
    assert w.hub.nodes[number]["state"] == "open" and w.numbers() == [again, number]   # nothing is closed that nobody took up
    assert w.take(w.admin, again)["pull"] and w.numbers() == [number]                  # the returned one waits for an admin
    intake.delete_issue(w.admin, REPO, number)
    assert w.numbers() == []
    plain = w.bob.rest("POST", f"/repos/{REPO}/issues", {"title": "entrance", "body": "It moved north."})["number"]
    refused(lambda: intake.return_proposal(w.reviewer, REPO, plain, ["quality"]), "only a proposal")


def test_a_proposer_is_told_before_a_deletion():
    w = Intake()
    number = w.post(w.ann, blob(4000))
    waited: list = []
    seen: list = []
    intake.delete_issue(w.admin, REPO, number, "personal-data", sleep=lambda s: (waited.append(s), seen.append(number in w.hub.nodes)))
    assert waited == [MAIL_WAIT] and seen == [True]            # the issue stands while the mail goes out
    assert any("will be removed - reason: an image or a text may show a person" in mail for mail in w.hub.emails)
    assert number not in w.hub.nodes and w.numbers() == []


def test_an_issue_that_is_gone_already_counts_as_deleted():
    w = Intake()
    number = w.post(w.ann, blob(4000))
    admin, lost = w.client("t-admin"), []

    def answer_lost(path, token, method="GET", payload=None):
        answered = w.hub.call(path, token, method, payload)
        if "deleteIssue" in str((payload or {}).get("query")) and not lost:
            lost.append(path)
            raise ConnectionError("the answer did not come back")          # carried out all the same
        return answered
    admin.call = answer_lost
    intake.delete_issue(admin, REPO, number)                                 # asked again, GitHub knows the issue no more: done
    assert lost and number not in w.hub.nodes
    waited, before = [], len(w.hub.comments)
    intake.delete_issue(w.admin, REPO, number, "personal-data", sleep=waited.append)     # gone already: nothing written, no wait
    assert waited == [] and len(w.hub.comments) == before
    refused(lambda: intake.delete_issue(w.reviewer, REPO, number), "only an admin")       # who may not delete is still told so


def test_image_in_a_comment_by_someone_else_is_shown_to_the_intake():
    w = Intake()
    number = w.bob.rest("POST", f"/repos/{REPO}/issues", {"title": "entrance", "body": "It moved north."})["number"]
    cid = w.ann.comment(REPO, number, "![x](https://example.invalid/x.jpg)")["id"]
    assert w.hub.comments[cid]["body"] == fmt.PLACEHOLDER
    got = intake.load(w.admin, REPO, number)
    assert got["kind"] == "text" and got["foreign"] == [cid] and w.numbers() == [number]


def test_image_data_in_a_comment_of_the_proposer_besides_the_data_blocks_is_shown_and_cleaned_up_like_another_s():
    w = Intake()
    number = w.post(w.ann, blob(120000))                            # three texts: the body and two comments with data blocks
    assert intake.load(w.admin, REPO, number)["foreign"] == []      # its own data blocks are the proposal, not something besides
    cid = w.ann.comment(REPO, number, "and a photo: ![x](https://example.invalid/x.jpg)")["id"]
    assert w.hub.comments[cid]["body"] == fmt.PLACEHOLDER           # out of sight, and still in the comment's edit history
    got = intake.load(w.admin, REPO, number)
    assert got["kind"] == "proposal" and got["cargo"] == blob(120000) and got["foreign"] == [cid] and w.numbers() == [number]
    w.take(w.admin, number)
    assert (w.numbers(), w.to_clean_up()) == ([], [number])         # taken up, and the photo is left for an admin
    plain = w.bob.rest("POST", f"/repos/{REPO}/issues", {"title": "look", "body": "my photo"})["number"]
    w.bob.comment(REPO, plain, "![x](https://example.invalid/x.jpg)")
    assert intake.load(w.admin, REPO, plain)["foreign"] == []       # no proposal: its author's image data is the issue itself (off-format)


def test_the_list_is_read_a_page_at_a_time_and_long_issues_alone():
    w = Intake()
    cargo = blob(400000)                                # nine texts: the issue's and eight comments of the proposer, then the run's result
    long_one = w.post(w.ann, cargo)
    others = [w.post(w.bob, blob(4000, str(n)), gid=f"G{n}") for n in (2, 3, 4)]
    assert len(w.said(long_one)) == 8 and len(w.results(long_one)) == 9
    # a proposal is its author's texts on the first page of comments (a send writes at most fmt.MAX_TEXTS texts, a page holds 100):
    # the pages are made small only as far as that stays so, the proposer's eight comments the first page and the result on the next
    assert len(w.said(long_one)) < fmt.MAX_TEXTS
    w.hub.page_size, w.hub.issue_page_size = len(w.said(long_one)), 2
    assert intake.load(w.admin, REPO, long_one)["cargo"] == cargo
    queries = []
    counted = w.client("t-admin")
    plain = counted.gql
    counted.gql = lambda query, *repo, **variables: (queries.append("issues(" in query), plain(query, *repo, **variables))[1]
    listed = intake.intake_list(counted, REPO)[0]
    assert [g["number"] for g in listed] == [*reversed(others), long_one] and listed[-1]["cargo"] == cargo
    assert listed == intake.intake_list(w.admin, REPO)[0] and intake.intake_list(w.admin, REPO)[1] == []
    assert queries.count(True) == 3 and queries.count(False) == 1      # two pages of the open ones, one of the closed; the long issue alone, its second page of comments


def test_several_proposals_for_one_building_are_the_pull_requests_matter():
    w = Intake()
    first = w.post(w.ann, blob(4000, "a"))
    second = w.post(w.ann, blob(4000, "b"))                    # the same account sends again: both stay
    third = w.post(w.bob, blob(4000, "c"))
    other = w.post(w.bob, blob(4000, "d"), gid="G2")
    assert w.numbers() == [other, third, second, first]    # all of them wait, the newest first
    taken = [w.take(w.admin, number)["pull"] for number in (third, second)]
    assert len(set(taken)) == 2 and w.numbers() == [other, first]      # each becomes a pull request of its own:
    assert all(w.hub.nodes[n]["state"] == "open" for n in (first, second, third, other))   # which one is merged is decided there


def test_only_the_citys_own_pull_request_takes_a_proposal_up():
    w = Intake()
    number = w.post(w.ann, blob(4000))
    w.hub.branches.add("docs/entrance")                         # anyone's pull request may say that it closes the issue
    by_hand = w.admin.rest("POST", f"/repos/{REPO}/pulls", {"title": "Docs", "head": "docs/entrance", "base": "main",
                                                            "body": pr.closes_line(number)})["number"]
    assert intake.load(w.admin, REPO, number)["pulls"] == [] and w.numbers() == [number]
    done = w.take(w.admin, number)
    assert intake.load(w.admin, REPO, number)["pulls"] == [done["pull"]] != [by_hand] and w.numbers() == []


def test_a_return_stands_when_github_does_not_answer():
    w = Intake()
    number = w.post(w.ann, blob(4000))
    intake.return_proposal(w.reviewer, REPO, number, ["personal-data"])
    w.hub.out_of_order = "/collaborators"                       # who the city's people are cannot be asked just now
    refused(lambda: w.take(w.admin, number), "502")             # an error, not "nobody returned it"
    assert not w.pushed and not [n for n in w.hub.nodes.values() if n["pull"]]
    w.hub.out_of_order = ""
    refused(lambda: w.take(w.admin, number), "returned")


def test_a_published_proposal_closed_without_merging_is_over_and_the_city_says_so_and_closes_the_issue():
    w = Intake()
    number, other, fresh = w.post(w.ann, blob(4000)), w.post(w.bob, blob(4000, "b"), gid="G2"), w.post(w.bob, blob(4000, "c"), gid="G3")
    done, open_one = w.take(w.admin, number), w.take(w.admin, other)
    assert w.numbers() == [fresh] and not intake.load(w.admin, REPO, number)["over"]
    for not_over in (other, fresh):                                          # an open pull request, and a proposal not yet published
        refused(lambda: intake.close_unmerged(w.reviewer, REPO, not_over), "not an open issue whose pull request was closed without merging")
    w.hub.close_pull(done["pull"], merged=False)
    got = intake.load(w.admin, REPO, number)
    assert w.hub.nodes[number]["state"] == "open" and got["over"] and got["pull"]["state"] == intake.CLOSED
    assert w.numbers() == [fresh, number]                                    # back before the city's people: one thing is left to do
    refused(lambda: w.take(w.admin, number), f"pull request #{done['pull']}, made for issue #{number}, was closed without merging")
    refused(lambda: intake.merge(w.admin, REPO, number, 1), "was closed without merging")       # not published again, not merged,
    refused(lambda: intake.return_proposal(w.admin, REPO, number, ["quality"]), "not yet published")      # and not returned: it was not handed back
    before = len(w.said(number))
    w.reviewer.comment(REPO, number, handover_reply.CLOSED_LINE)             # an earlier try wrote the line and did not close the issue
    assert intake.close_unmerged(w.reviewer, REPO, number) is None           # a collaborator: nothing to add
    (line,) = w.said(number)[before:]                                        # the retried close wrote no second line
    assert line["body"] == handover_reply.CLOSED_LINE and line["user"]["login"] == "city-reviewer"
    assert handover_reply.CLOSED_LINE in w.hub.emails                        # the proposer is told where the proposer reads
    assert (w.hub.nodes[number]["state"], w.hub.nodes[number]["state_reason"]) == ("closed", handover_run.NOT_PLANNED)
    assert (w.numbers(), w.to_clean_up()) == ([fresh], []) and open_one["pull"]              # done: on neither list
    refused(lambda: intake.close_unmerged(w.reviewer, REPO, number), "not an open issue")     # said once
    refused(lambda: w.take(w.admin, number), "already taken up")
    hidden = w.client(w.hub.add_user("t-private", "private-owner", 15, role="write", association="CONTRIBUTOR"))
    w.hub.close_pull(open_one["pull"], merged=False)
    note = intake.close_unmerged(hidden, REPO, other)
    assert note.startswith("note: the proposer's side will not show this line as the city's") and w.hub.nodes[other]["state"] == "closed"
    third = w.post(w.ann, blob(4000, "d"), gid="G4")
    w.hub.close_pull(w.take(w.admin, third)["pull"], merged=False)
    w.hub.users["t-second"]["role"] = "none"                                 # someone who may no longer write: nothing is written
    refused(lambda: intake.close_unmerged(w.second, REPO, third), "403")
    assert w.hub.nodes[third]["state"] == "open" and not [c for c in w.said(third) if c["body"].startswith(handover_reply.CLOSED)]


def test_the_runs_result_is_the_gate_for_an_ok_and_for_publication():
    w = Intake(run=False)                                                    # the run has not written yet
    number = w.post(w.ann, blob(4000))
    head = commit_id(blob(4000))
    got = intake.load(w.admin, REPO, number)
    assert got["result"] is None and not got["closed"] and w.numbers() == [number]
    refused(lambda: w.take(w.reviewer, number), f"the run on issue #{number} has written no result for this commit yet")
    for person in (w.ann, w.reviewer, w.admin):                              # a person who writes the mark has written a comment
        person.comment(REPO, number, handover_run.comment(head, MAIN, [], issue_run._of_a_proposal))
    refused(lambda: w.take(w.second, number), "has written no result for this commit yet")
    bot = w.client("bot-token")
    bot.comment(REPO, number, handover_run.comment(commit_id(b"another"), MAIN, [], issue_run._of_a_proposal))          # a result for another commit says nothing of this one
    refused(lambda: w.take(w.second, number), "has written no result for this commit yet")
    assert not [c for c in w.said(number) if intake.OK_RE.fullmatch(c["body"])] and not w.pushed      # refused before any OK
    bot.comment(REPO, number, handover_run.comment(head, MAIN, None, issue_run._of_a_proposal))        # the run could not finish
    refused(lambda: w.take(w.second, number), f"the run on issue #{number} could not finish judging this commit")
    passed = bot.comment(REPO, number, handover_run.comment(head, MAIN, [], issue_run._of_a_proposal))
    assert intake.load(w.admin, REPO, number)["result"]["outcome"] == handover_run.SUCCESS
    w.reviewer.rest("PATCH", f"/repos/{REPO}/issues/comments/{passed['id']}", {"body": handover_run.comment(head, MAIN, REFUSING, issue_run._of_a_proposal)})
    assert intake.load(w.admin, REPO, number)["result"]["outcome"] == handover_run.ERROR      # a result someone else edited last does not count: the one before it stands
    bot.comment(REPO, number, handover_run.comment(head, MAIN, REFUSING, issue_run._of_a_proposal))    # the newest result counts
    refused(lambda: w.take(w.second, number), f"the run on issue #{number} found something to put right in this commit")
    bot.comment(REPO, number, handover_run.comment(head, MAIN, [], issue_run._of_a_proposal))
    assert w.take(w.second, number)["pull"] and w.pushed == [blob(4000)]


def test_a_result_that_changes_while_the_commit_is_received_is_not_passed_over():
    w = Intake()
    number = w.post(w.ann, blob(4000))
    head = commit_id(blob(4000))

    @contextlib.contextmanager
    def slow(got):
        w.client("bot-token").comment(REPO, number, handover_run.comment(head, MAIN, REFUSING, issue_run._of_a_proposal))      # a newer run ends meanwhile
        with w.gate(got) as push:
            yield push
    refused(lambda: w.take(w.reviewer, number, gate=slow), "found something to put right")
    assert not w.said() and not w.pushed


def test_a_proposal_with_a_defect_is_done_and_a_closed_issue_is_never_published():
    w = Intake()
    w.checks = lambda *_handed: REFUSING
    number = w.post(w.ann, blob(4000))
    got = intake.load(w.admin, REPO, number)
    assert got["closed"] and got["defect"] and got["result"]["outcome"] == handover_run.FAILURE and got["abandoned"]
    assert (w.numbers(), w.to_clean_up()) == ([], [])                        # done: the proposer proposes again; nothing waits, nothing to remove
    refused(lambda: w.take(w.reviewer, number), f"issue #{number} is closed")
    stray = w.bob.comment(REPO, number, "![x](https://example.invalid/x.jpg)")["id"]
    assert w.to_clean_up() == [number] and intake.intake_list(w.admin, REPO)[1][0]["foreign"] == [stray]      # what someone left on it is still to remove
    w.admin.rest("DELETE", f"/repos/{REPO}/issues/comments/{stray}")
    w.admin.rest("PATCH", f"/repos/{REPO}/issues/{number}", {"state": "open"})            # reopened by a person: the result still stands
    assert w.numbers() == [number]
    refused(lambda: w.take(w.reviewer, number), "found something to put right in this commit")

    # closed is closed, whoever closed it and whatever results stand on it
    w = Intake()
    number = w.post(w.ann, blob(4000))                                       # the run passes it,
    head = commit_id(blob(4000))
    w.checks = lambda *_handed: REFUSING
    w.ann.rest("PATCH", f"/repos/{REPO}/issues/{number}", {"body": "One more word.\n" + w.hub.nodes[number]["body"]})
    outcomes = [handover_run.read(text)["outcome"] for text, login, kind in w.results(number) if handover_run.by_the_run(login, kind)]
    assert outcomes == [handover_run.SUCCESS, handover_run.FAILURE] and w.hub.nodes[number]["state"] == "closed"      # then a later run finds a defect
    newer = [c for c in w.hub.comments.values() if c["user"]["type"] == "Bot"][-1]
    w.admin.rest("DELETE", f"/repos/{REPO}/issues/comments/{newer['id']}")    # someone deletes the newer result: the older `success` counts again
    got = intake.load(w.admin, REPO, number)
    assert handover_run.passed(got["result"]) == head and got["closed"] and not got["defect"]
    for person in (w.reviewer, w.admin):
        refused(lambda: w.take(person, number), f"issue #{number} is closed: a closed proposal gets no OK and is not published or merged")
    assert not w.said() and not w.pushed and w.to_clean_up() == [number]     # closed without a defect that stands: its data is an admin's to remove
    w = Intake()
    number = w.post(w.ann, blob(4000))
    w.ann.rest("PATCH", f"/repos/{REPO}/issues/{number}", {"state": "closed"})             # the proposer closes a proposal that passed
    refused(lambda: w.take(w.reviewer, number), f"issue #{number} is closed")


def test_the_merge_writes_who_looked_into_the_merge_commit():
    w = Intake()
    w.reviewers = None                                                       # two must look
    number = w.post(w.ann, blob(4000))
    head = commit_id(blob(4000))
    refused(lambda: intake.merge(w.admin, REPO, number), f"issue #{number} has no open pull request made for it")
    w.hub.branches.add("docs/entrance")                                      # anyone's pull request that says it closes the issue is not ours
    w.admin.rest("POST", f"/repos/{REPO}/pulls", {"title": "Docs", "head": "docs/entrance", "base": "main", "body": pr.closes_line(number)})
    refused(lambda: intake.merge(w.admin, REPO, number), "has no open pull request made for it")
    assert w.take(w.reviewer, number)["pull"] is None
    pull = w.take(w.second, number)["pull"]
    refused(lambda: intake.merge(w.admin, REPO, number, 3), f"pull request #{pull} is not merged: 2 of 3 have given their OK for its commit (city-reviewer, city-second)")
    refused(lambda: intake.merge(w.bob, REPO, number), "403")               # who may not write cannot ask who is of the city
    w.hub.nodes[pull]["check"] = "success"
    w.hub.merge_refused = "At least 1 approving review is required by reviewers with write access."
    refused(lambda: intake.merge(w.admin, REPO, number), "422 At least 1 approving review is required")      # GitHub's own gate, in GitHub's words
    w.hub.merge_refused = ""
    branch = pr.branch(number, head)
    w.hub.heads[branch] = commit_id(b"one more commit")                      # a commit added to the branch is not what was judged
    refused(lambda: intake.merge(w.admin, REPO, number), f"pull request #{pull} is not merged: the head is not the commit the branch names")
    w.hub.heads[branch] = head
    bot = w.client("bot-token")
    bot.comment(REPO, number, handover_run.comment(head, MAIN, REFUSING, issue_run._of_a_proposal))    # the result that counts is no pass any more
    refused(lambda: intake.merge(w.admin, REPO, number), f"the run on issue #{number} has not judged this commit and passed it")
    bot.comment(REPO, number, handover_run.comment(head, MAIN, [], issue_run._of_a_proposal))
    ok = next(c for c in w.said(number) if c["user"]["login"] == "city-second")
    w.second.rest("PATCH", f"/repos/{REPO}/issues/comments/{ok['id']}", {"body": "On second thoughts, no."})          # an OK taken back
    refused(lambda: intake.merge(w.admin, REPO, number), "1 of 2 have given their OK for its commit (city-reviewer)")
    w.second.rest("PATCH", f"/repos/{REPO}/issues/comments/{ok['id']}", {"body": w.ok(number)})
    assert not w.hub.nodes[pull]["merged"] and "merge" not in w.hub.nodes[pull]              # nothing was asked of GitHub so far
    w.hub.nodes[pull]["check"] = None
    refused(lambda: intake.merge(w.admin, REPO, number), "its check has not passed")           # pending: the tool refuses by itself
    w.hub.check_run(pull, "failure")
    refused(lambda: intake.merge(w.admin, REPO, number), "its check has not passed")           # failed
    w.hub.nodes[pull].update(check="success")
    w.hub.nodes[pull]["conflicting"] = True
    refused(lambda: intake.merge(w.admin, REPO, number), "main moved")
    w.hub.nodes[pull]["conflicting"] = False
    done = intake.merge(w.admin, REPO, number)
    asked = w.hub.nodes[pull]["merge"]
    assert asked == {"merge_method": "merge", "sha": head, "commit_title": pr.merge_title(pull, "owner", number, head),
                     "commit_message": "Reviewed-by: city-reviewer\nReviewed-by: city-second", "by": "city-admin",
                     "author_email": own_address(w, "city-admin")}
    assert pr.merged(asked["commit_title"] + "\n\n" + asked["commit_message"]) == {
        "pull": pull, "issue": number, "commit": head[:10], "looked": ["city-reviewer", "city-second"]}                # what lasts in git
    assert done == {"pull": pull, "looked": ["city-reviewer", "city-second"], "sha": "c" * 40}
    assert w.hub.nodes[pull]["merged"] and (w.hub.nodes[number]["state"], w.hub.nodes[number]["state_reason"]) == ("closed", "completed")
    refused(lambda: intake.merge(w.admin, REPO, number), f"issue #{number} is closed")        # merged once
    assert (w.numbers(), w.to_clean_up()) == ([], [])

    w = Intake()                                                             # a closed issue is not merged, whatever stands on it
    number = w.post(w.ann, blob(4000))
    pull = w.take(w.reviewer, number)["pull"]
    w.ann.rest("PATCH", f"/repos/{REPO}/issues/{number}", {"state": "closed"})
    refused(lambda: intake.merge(w.admin, REPO, number, 1), f"issue #{number} is closed: a closed proposal gets no OK and is not published or merged")
    w.admin.rest("PATCH", f"/repos/{REPO}/issues/{number}", {"state": "open"})                # reopening is a deliberate act
    w.second.comment(REPO, number, intake.RETURNED_LINE.format(reason=intake.REASONS["rights"]))
    refused(lambda: intake.merge(w.admin, REPO, number, 1), "returned")          # handed back in a line written by hand: it counts
    assert not w.hub.nodes[pull]["merged"]


def own_address(w, login: str) -> str:
    return f"{next(u['id'] for u in w.hub.users.values() if u['login'] == login)}+{login}@users.noreply.github.com"


def test_the_merge_by_hand_carries_the_acting_accounts_noreply_address():
    w = Intake()
    number = w.post(w.bob, blob(4000, "b"), gid="G2")                        # by hand: the address of the one who merges
    pull = w.take(w.reviewer, number)["pull"]
    w.hub.nodes[pull]["check"] = "success"
    w.hub.email_refused = "The author email is not accepted"                 # refused: said as any refusal, and nothing is merged without it
    refused(lambda: intake.merge(w.admin, REPO, number, 1), "422 The author email is not accepted")
    assert not w.hub.nodes[pull]["merged"] and "merge" not in w.hub.nodes[pull]
    w.hub.email_refused = ""
    assert intake.merge(w.admin, REPO, number, 1)["sha"] == "c" * 40
    assert w.hub.nodes[pull]["merge"]["author_email"] == own_address(w, "city-admin")


def test_the_last_ok_makes_the_pull_request_and_never_merges_also_when_its_check_has_passed_already():
    w = Intake()
    number = w.post(w.ann, blob(4000))
    head = commit_id(blob(4000))
    asked: list = []
    graphql = w.hub._graphql
    w.hub._graphql = lambda user, payload: (asked.append(payload["query"]), graphql(user, payload))[1]
    made = w.hub._pull_create

    def passed(user, payload, query):                                        # the check has passed when the copy is made: nothing is pending
        status, data = made(user, payload, query)
        w.hub.nodes[data["number"]]["check"] = "success"
        return status, data
    w.hub._pull_create = passed
    done = w.take(w.reviewer, number)
    pull = done["pull"]
    assert set(done) == {"pull", "url", "looked", "needed", "reworded"} and done["looked"] == ["city-reviewer"]
    assert not w.hub.nodes[pull]["merged"] and w.hub.nodes[pull]["state"] == "open" and w.hub.nodes[number]["state"] == "open"
    assert not [query for query in asked if query.lstrip().startswith("mutation")], f"the last OK asked GitHub to merge: {asked}"
    assert intake.stuck(w.reviewer, REPO, pull) == {"check": intake.PASSED, "conflict": False, "stuck": "", "mergeable": True}
    w.hub.check_run(pull, "success")                                         # the check ending merges nothing either
    assert not w.hub.nodes[pull]["merged"]
    refused(lambda: w.take(w.second, number), f"already taken up: pull request #{pull}")      # published: a further OK makes nothing
    done = intake.merge(w.admin, REPO, number, 1)                            # the one merge: a person's, by hand
    asked_merge = w.hub.nodes[pull]["merge"]
    assert done["pull"] == pull and w.hub.nodes[pull]["merged"] and w.hub.nodes[number]["state"] == "closed"
    assert (asked_merge["commit_title"], asked_merge["commit_message"]) == (pr.merge_title(pull, "owner", number, head), "Reviewed-by: city-reviewer")


def test_an_open_copy_for_the_commit_is_the_publication_and_a_later_ok_changes_nothing_of_it():
    w = Intake()
    number = w.post(w.ann, blob(4000))
    pull = w.take(w.reviewer, number)["pull"]
    w.ann.rest("PATCH", f"/repos/{REPO}/issues/{number}", {"title": "A different title"})        # the words change after the publication
    old = {key: w.hub.nodes[pull][key] for key in ("title", "body")}
    pushed, comments = len(w.pushed), len(w.hub.comments)
    for who in (w.reviewer, w.second):
        refused(lambda: w.take(who, number), f"already taken up: pull request #{pull}")
    assert {key: w.hub.nodes[pull][key] for key in ("title", "body")} == old and len(w.pushed) == pushed and len(w.hub.comments) == comments
    assert [n["number"] for n in w.hub.nodes.values() if n["pull"]] == [pull]
    w.hub.nodes[pull]["check"] = "success"                                   # the OK was for the old words: the merge counts none for these
    refused(lambda: intake.merge(w.admin, REPO, number, 1), "0 of 1 have given their OK for its commit")


def test_a_published_copy_is_stuck_when_its_check_failed_or_it_conflicts_and_mergeable_when_its_check_passed():
    w = Intake()
    pulls = [w.take(w.reviewer, w.post(w.ann, blob(4000, str(n)), gid=f"G{n}"))["pull"] for n in range(4)]
    waiting, failed, conflicting, passed = pulls
    assert intake.stuck(w.reviewer, REPO, waiting) == {"check": "pending", "conflict": False, "stuck": "", "mergeable": False}      # its check has not ended
    w.hub.check_run(failed, "failure")
    assert intake.stuck(w.reviewer, REPO, failed) == {"check": "failed", "conflict": False, "stuck": "check-failed", "mergeable": False}
    w.hub.nodes[conflicting].update(check="success", conflicting=True)
    assert intake.stuck(w.reviewer, REPO, conflicting) == {"check": "passed", "conflict": True, "stuck": "conflict", "mergeable": False}
    w.hub.check_run(passed, "success")                                       # its check has passed: a person merges it
    assert intake.stuck(w.reviewer, REPO, passed) == {"check": "passed", "conflict": False, "stuck": "", "mergeable": True}
    number = issue_of(w, passed)
    for stuck_one in (failed, conflicting):                                  # the copy is closed, the proposer is told, the issue is closed
        issue = issue_of(w, stuck_one)
        assert intake.close_unmerged(w.reviewer, REPO, issue) is None
        assert w.hub.nodes[stuck_one]["state"] == "closed" and not w.hub.nodes[stuck_one]["merged"] and w.hub.nodes[issue]["state"] == "closed"
        assert w.said(issue)[-1]["body"] == handover_reply.CLOSED_LINE
    refused(lambda: intake.close_unmerged(w.reviewer, REPO, issue_of(w, waiting)), "or is stuck")      # one whose check runs is left alone
    refused(lambda: intake.merge(w.admin, REPO, issue_of(w, waiting), 1), "its check has not passed")
    assert intake.merge(w.admin, REPO, number, 1)["pull"] == passed and w.hub.nodes[passed]["merged"]


def test_a_copy_whose_conflict_github_has_not_worked_out_yet_is_neither_mergeable_nor_stuck():
    w = Intake()
    number = w.post(w.ann, blob(4000))
    pull = w.take(w.reviewer, number)["pull"]
    w.hub.nodes[pull].update(check="success", mergeable="UNKNOWN")          # GitHub answers UNKNOWN until it has worked it out
    assert intake.stuck(w.reviewer, REPO, pull) == {"check": "passed", "conflict": False, "stuck": "", "mergeable": False}
    refused(lambda: intake.merge(w.admin, REPO, number, 1), "its check has not passed")
    refused(lambda: intake.close_unmerged(w.reviewer, REPO, number), "or is stuck")
    w.hub.nodes[pull]["mergeable"] = None                                     # worked out: no conflict
    assert intake.stuck(w.reviewer, REPO, pull)["mergeable"] is True


def test_a_copy_published_with_auto_merge_by_an_earlier_version_has_it_taken_off_before_it_is_closed():
    w = Intake()
    number = w.post(w.ann, blob(4000))
    pull = w.take(w.reviewer, number)["pull"]
    w.hub.nodes[pull]["auto_merge"] = {"merge_method": "merge"}
    w.hub.check_run(pull, "failure")                                          # a published copy is closed when it is stuck
    intake.close_unmerged(w.reviewer, REPO, number)
    assert w.hub.auto_merge_off == [(pull, "open")]                           # taken off while the copy was still open
    assert w.hub.nodes[pull]["auto_merge"] is None and w.hub.nodes[pull]["state"] == "closed" and not w.hub.nodes[pull]["merged"]
    other = w.post(w.bob, blob(4000, "b"), gid="G2")                          # a copy without one: nothing is asked
    second = w.take(w.reviewer, other)["pull"]
    w.hub.check_run(second, "failure")
    intake.close_unmerged(w.reviewer, REPO, other)
    assert w.hub.auto_merge_off == [(pull, "open")]


def issue_of(w, pull: int) -> int:
    return int(pr.CLOSES_RE.search(w.hub.nodes[pull]["body"]).group(1))


def test_a_return_may_name_several_fixed_reasons():
    w = Intake()
    number = w.post(w.ann, blob(4000))
    refused(lambda: intake.return_proposal(w.reviewer, REPO, number, []), "one or more of the fixed reasons")
    refused(lambda: intake.return_proposal(w.reviewer, REPO, number, ["quality", "other"]), "one or more of the fixed reasons")
    intake.return_proposal(w.reviewer, REPO, number, ["target", "personal-data"])
    assert w.said(number)[-1]["body"] == intake.RETURNED_LINE.format(reason="; ".join([intake.REASONS["personal-data"], intake.REASONS["target"]]))
    assert intake.load(w.reviewer, REPO, number)["returned"]


def test_what_is_no_proposal_is_read_back_not_published_and_deleted_by_an_admin_only():
    w = Intake()
    b64 = base64.b64encode(b"\xff\xd8\xff\xe0" + blob(30000)).decode()
    number = w.bob.rest("POST", f"/repos/{REPO}/issues", {"title": "look", "body": "my photo of the east wall\n\n" + b64})["number"]
    got = intake.load(w.reviewer, REPO, number)
    assert got["kind"] == "off-format" and got["texts"] == ["my photo of the east wall\n\n" + b64]    # as it was written
    refused(lambda: intake.publish(w.admin, REPO, number, "", w.gate), "cannot be published")
    refused(lambda: intake.delete_issue(w.reviewer, REPO, number), "only an admin")     # write permission is not enough
    intake.delete_issue(w.admin, REPO, number)
    assert number not in w.hub.nodes and w.numbers() == []


def test_who_may_not_delete_writes_nothing_and_waits_for_nothing():
    w = Intake()
    number = w.post(w.ann, blob(4000))
    waited: list = []
    mails = len(w.hub.emails)
    for anyone in (w.reviewer, w.bob):
        refused(lambda: intake.delete_issue(anyone, REPO, number, "personal-data", sleep=waited.append), "only an admin")
    assert not waited and not w.said() and len(w.hub.emails) == mails and number in w.hub.nodes


def test_a_return_that_comes_while_the_machine_checks_is_not_passed_over():
    w = Intake()
    number = w.post(w.ann, blob(4000))
    head = intake.load(w.admin, REPO, number)["head"]
    intake.publish(w.reviewer, REPO, number, head, w.gate, 2)

    @contextlib.contextmanager
    def slow(got):
        intake.return_proposal(w.admin, REPO, number, ["personal-data"])      # the gate takes its time, and someone hands it back
        with w.gate(got) as push:
            yield push
    refused(lambda: intake.publish(w.second, REPO, number, head, slow, 2), "returned: it has to be sent again")
    assert not w.pushed and not [n for n in w.hub.nodes.values() if n["pull"]]
    assert [c["user"]["login"] for c in w.hub.comments.values() if intake.OK_RE.fullmatch(c["body"])] == ["city-reviewer"]   # and no OK of the second


def test_a_pull_request_on_the_branch_that_is_not_tied_to_the_issue_is_not_taken_for_the_citys():
    w = Intake()
    number = w.post(w.ann, blob(4000))
    branch = pr.branch(number, intake.load(w.admin, REPO, number)["head"])
    w.hub.branches.add(branch)                                  # someone opened one by hand on the very branch, without the closing line
    stray = w.admin.rest("POST", f"/repos/{REPO}/pulls", {"title": "By hand", "head": branch, "base": "main", "body": "See the issue."})["number"]
    refused(lambda: w.take(w.reviewer, number), f"pull request #{stray} is open for the branch {branch} and is not tied to issue #{number}")
    assert intake.load(w.admin, REPO, number)["pulls"] == [] and w.numbers() == [number]      # said, and the proposal stays in the intake
    w.admin.rest("PATCH", f"/repos/{REPO}/issues/{stray}", {"body": pr.closes_line(number) + "\n\nSee the issue."})     # a person puts it right
    assert intake.load(w.admin, REPO, number)["pulls"] == [stray] and w.numbers() == []
    assert pr.tied(12, "Closes #12\n\ntext") and pr.tied(12, "text\nCloses #12") and not pr.tied(12, "Closes #123") and not pr.tied(12, None)


def test_what_is_left_on_an_issue_that_is_taken_up_or_closed_is_listed_to_clean_up():
    w = Intake()
    taken = w.post(w.ann, blob(4000))
    w.take(w.admin, taken)
    assert (w.numbers(), w.to_clean_up()) == ([], [])                       # taken up, nothing left: on neither list
    stray = w.bob.comment(REPO, taken, "![x](https://example.invalid/x.jpg)")["id"]      # someone posts image data on it afterwards
    assert intake.load(w.admin, REPO, taken)["foreign"] == [stray] and (w.numbers(), w.to_clean_up()) == ([], [taken])
    dropped = w.post(w.bob, blob(4000, "c"), gid="G5")                      # a proposal its sender closes: nobody took it up,
    w.bob.rest("PATCH", f"/repos/{REPO}/issues/{dropped}", {"state": "closed"})
    got = intake.load(w.admin, REPO, dropped)
    assert got["cargo"] == blob(4000, "c") and got["abandoned"]             # and its bundle is still in the edit history
    assert (w.numbers(), w.to_clean_up()) == ([], [dropped, taken])         # not waiting any more, and not forgotten
    photo = w.bob.rest("POST", f"/repos/{REPO}/issues", {"title": "look", "body": base64.b64encode(blob(3000)).decode()})["number"]
    plain = w.bob.rest("POST", f"/repos/{REPO}/issues", {"title": "entrance", "body": "It moved north."})["number"]
    noted = w.ann.comment(REPO, plain, "![x](https://example.invalid/x.jpg)")["id"]
    quiet = w.bob.rest("POST", f"/repos/{REPO}/issues", {"title": "roof", "body": "It is flat."})["number"]
    assert w.numbers() == [plain, photo]                                    # open and not taken up: as before, in the first group
    for number in (photo, plain, quiet):
        w.admin.rest("PATCH", f"/repos/{REPO}/issues/{number}", {"state": "closed"})
    waiting, cleanup, _published = intake.intake_list(w.admin, REPO)
    assert waiting == [] and [(g["number"], g["abandoned"], g["foreign"]) for g in cleanup] == [
        (plain, False, [noted]), (photo, True, []), (dropped, True, []), (taken, False, [stray])]      # an ordinary closed issue is not there
    merged = w.post(w.ann, blob(4000, "m"), gid="G6")
    w.hub.close_pull(w.take(w.admin, merged)["pull"], merged=True)          # closed by its pull request: taken up, nothing to remove
    assert w.hub.nodes[merged]["state"] == "closed" and merged not in w.to_clean_up()
    w.admin.rest("DELETE", f"/repos/{REPO}/issues/comments/{stray}")
    w.admin.rest("DELETE", f"/repos/{REPO}/issues/comments/{noted}")
    intake.delete_issue(w.admin, REPO, dropped)
    intake.delete_issue(w.admin, REPO, photo)
    assert w.to_clean_up() == []                                            # an admin removed it: the list is empty again


def test_an_open_issue_that_is_not_whole_is_read_as_incomplete():
    w = Intake()
    assert intake.load(w.admin, REPO, w.cut(w.ann))["kind"] == fmt.INCOMPLETE


def test_an_open_issue_that_is_not_whole_is_not_on_the_waiting_list():
    w = Intake()
    whole = w.post(w.bob, blob(4000, "b"), gid="G2")
    w.cut(w.ann)
    assert w.numbers() == [whole]


def test_an_open_issue_that_is_not_whole_is_on_none_of_the_lists():
    w = Intake()
    w.cut(w.ann)
    assert intake.intake_list(w.admin, REPO) == ([], [], [])


def test_an_open_issue_that_is_not_whole_is_on_none_of_the_lists_when_someone_put_image_data_on_it():
    w = Intake()
    w.bob.comment(REPO, w.cut(w.ann), "![x](https://example.invalid/x.jpg)")
    assert intake.intake_list(w.admin, REPO) == ([], [], [])


def test_an_issue_that_is_not_whole_is_on_the_clean_up_list_once_it_is_closed():
    w = Intake()
    cut = w.cut(w.ann)
    w.ann.rest("PATCH", f"/repos/{REPO}/issues/{cut}", {"state": "closed"})
    assert (w.numbers(), w.to_clean_up()) == ([], [cut])


def test_an_admin_removes_an_open_issue_that_is_not_whole_with_delete():
    w = Intake()
    intake.delete_issue(w.admin, REPO, w.cut(w.ann))
    assert not w.hub.nodes and w.to_clean_up() == []


def test_closed_issues_are_read_as_far_back_as_the_intake_says_and_a_page_at_a_time():
    w = Intake()
    w.hub.issue_page_size = 2
    w.hub.today = "2026-08-01T00:00:00Z"                                    # long ago: closed then and not touched since
    old = w.post(w.bob, blob(4000, "old"), gid="G1")
    w.bob.rest("PATCH", f"/repos/{REPO}/issues/{old}", {"state": "closed"})
    w.hub.today = "2026-11-20T00:00:00Z"
    recent = [w.post(w.bob, blob(4000, str(n)), gid=f"G{n}") for n in (2, 3, 4)]
    for number in recent:
        w.bob.rest("PATCH", f"/repos/{REPO}/issues/{number}", {"state": "closed"})
    day = 86400
    now = 1764288000 + 365 * day                                            # 2026-11-28T00:00:00Z
    asked: list = []
    counted = w.client("t-admin")
    plain = counted.gql
    counted.gql = lambda query, *repo, **variables: (asked.append((variables.get("states"), variables.get("since"))), plain(query, *repo, **variables))[1]
    waiting, cleanup, _published = intake.intake_list(counted, REPO, now=now)
    assert waiting == [] and [g["number"] for g in cleanup] == [*reversed(recent)]            # three, on two pages; the old one is not read
    assert asked == [(["OPEN"], None), (["CLOSED"], "2026-08-30T00:00:00Z"), (["CLOSED"], "2026-08-30T00:00:00Z")] and intake.CLEANUP_DAYS == 90
    assert [g["number"] for g in intake.intake_list(w.admin, REPO, now=now - 30 * day)[1]] == [*reversed(recent), old]      # within ninety days then
    w.hub.today = "2026-11-27T00:00:00Z"
    w.ann.comment(REPO, old, "Is this still wanted?")                       # touched again: GitHub counts it as updated
    assert old in [g["number"] for g in intake.intake_list(w.admin, REPO, now=now)[1]]
    assert w.numbers() == []                                                # a closed proposal is not listed as waiting (the fake once ignored the state asked for)


def test_the_version_with_the_data_is_found_on_any_page_of_an_edit_history():
    w = Intake()
    w.hub.edit_page_size = 2
    cargo = blob(120000)                                                    # three texts: the body and two comments
    number = w.post(w.ann, cargo)
    for n in range(5):                                                      # the sender goes on editing the text for people
        body = w.hub.nodes[number]["body"]
        w.ann.rest("PATCH", f"/repos/{REPO}/issues/{number}", {"body": body.replace(fmt.PLACEHOLDER, f"(edit {n})\n\n" + fmt.PLACEHOLDER)})
    assert len(w.hub.nodes[number]["versions"]) == 8                        # the data is the seventh version back: on the fourth page
    got = intake.load(w.admin, REPO, number)
    assert got["kind"] == "proposal" and got["cargo"] == cargo and w.numbers() == [number]
    w.hub.edit_page_size = 1                                                # a comment's history too: stub, data, out of sight
    assert intake.load(w.admin, REPO, number)["cargo"] == cargo and intake.intake_list(w.admin, REPO)[0][0]["cargo"] == cargo
    cid = w.bob.comment(REPO, number, "![x](https://example.invalid/x.jpg)")["id"]
    for n in range(3):
        w.admin.rest("PATCH", f"/repos/{REPO}/issues/comments/{cid}", {"body": f"removed by the city ({n})"})
    assert intake.load(w.admin, REPO, number)["foreign"] == [cid]           # what someone else posted, however often it was edited since
    asked: list = []
    counted = w.client("t-admin")
    plain = counted.gql
    counted.gql = lambda query, *repo, **variables: (asked.append(query), plain(query, *repo, **variables))[1]
    w.hub.edit_page_size = 100
    intake.load(counted, REPO, number)
    assert asked == [intake.ISSUE_Q]                                        # and no further question when the first page holds all


def test_the_citys_pull_request_is_found_on_any_page_of_those_tied_to_the_issue():
    w = Intake()
    w.hub.tied_page_size = 1
    number = w.post(w.ann, blob(4000))
    for n in range(3):                                                      # anyone's pull requests say that they close the issue
        w.hub.branches.add(f"docs/{n}")
        w.bob.rest("POST", f"/repos/{REPO}/pulls", {"title": "Docs", "head": f"docs/{n}", "base": "main", "body": pr.closes_line(number)})
    assert intake.load(w.admin, REPO, number)["pulls"] == [] and w.numbers() == [number]
    done = w.take(w.admin, number)                                          # the city's is the fourth, on the fourth page
    assert intake.load(w.admin, REPO, number)["pulls"] == [done["pull"]] and w.numbers() == []
    refused(lambda: w.take(w.admin, number), "already taken up")            # not published a second time
    assert "$tied" in pr.TIED and pr.TIED_FROM in intake.ISSUE_Q and pr.TIED_FROM in intake.LIST_Q
    for query in (intake.ISSUE_Q, intake.LIST_Q, intake.EDITS_Q, intake.TIED_Q, intake.COMMENT_EDITS_Q):       # a query declares what it uses, no more
        head, _, rest = query.partition("){")
        declared = [part.split(":")[0] for part in head.split("(", 1)[1].split(",")]
        assert all(rest.count(name) >= 1 for name in declared) and sorted(set(declared)) == sorted(declared), (query[:60], declared)
        assert set(part for part in __import__("re").findall(r"\$\w+", rest)) == set(declared), query[:60]


def test_a_screening_comment_counts_in_its_current_form_when_its_last_editor_is_its_author_or_nobody():
    # Someone with write permission can edit a colleague's comment. An OK or a return counts as it stands now, and only when the
    # one who edited it last is its author (or nobody: GitHub names no editor of a text never edited, nor of a deleted account).
    w = Intake()
    w.reviewers = None                                                                  # two must look
    number = w.post(w.ann, blob(4000))
    head = intake.load(w.admin, REPO, number)["head"]
    edit = lambda who, comment, body: who.rest("PATCH", f"/repos/{REPO}/issues/comments/{comment['id']}", {"body": body})   # noqa: E731
    later = w.second.comment(REPO, number, "I will look at it tomorrow.")
    edit(w.reviewer, later, w.ok(number))                          # a colleague's words made an OK
    assert intake.load(w.admin, REPO, number)["ok"] == {}
    assert w.take(w.reviewer, number)["pull"] is None and not w.pushed                  # one OK of two: the reviewer's own
    back = w.second.comment(REPO, number, intake.RETURNED_LINE.format(reason=intake.REASONS["quality"]))
    assert intake.load(w.admin, REPO, number)["returned"]
    edit(w.reviewer, back, "fine")                                                      # a colleague's edit of a return: it does not count
    assert not intake.load(w.admin, REPO, number)["returned"]
    edit(w.second, back, intake.RETURNED_LINE.format(reason=intake.REASONS["quality"]))        # its author's own edit makes it theirs again
    assert intake.load(w.admin, REPO, number)["returned"]
    edit(w.second, back, "fine after all")                                              # its author takes it back
    edit(w.second, later, w.ok(number) + "\n")                     # and makes their own words an OK
    got = intake.load(w.admin, REPO, number)
    assert (got["ok"], got["returned"]) == ({head: ["city-reviewer", "city-second"]}, False)


def test_a_comment_whose_editor_github_does_not_name_counts_as_its_authors():
    # A deleted account's edit is named by no editor: nobody's, so the comment's own text stands (an OK, a return).
    w = Intake()
    number = w.post(w.ann, blob(4000))
    head = intake.load(w.admin, REPO, number)["head"]
    for text in (w.ok(number), intake.RETURNED_LINE.format(reason=intake.REASONS["rights"])):
        cid = w.second.comment(REPO, number, "later")["id"]
        w.hub.comments[cid].update(body=text, versions=[(None, "later"), (None, text)])
    got = intake.load(w.admin, REPO, number)
    assert (got["ok"], got["returned"]) == ({head: ["city-second"]}, True)


def test_a_proposal_is_read_in_its_current_form_by_its_last_editor():
    # I31: a text of the proposal (the issue's, a data comment of the proposer's) that someone other than the proposer edited
    # last makes the issue no proposal to be read, and the run writes nothing for it; the proposer's next edit restores it.
    w = Intake()
    number = w.post(w.ann, blob(70000))                                      # data in a comment too
    got = intake.load(w.admin, REPO, number)
    assert got["kind"] == "proposal" and got["cargo"] and len(w.said(number)) == 1
    body = w.hub.nodes[number]["body"]
    w.reviewer.rest("PATCH", f"/repos/{REPO}/issues/{number}", {"body": body + "\n\nOK from me."})   # a person with write permission
    got = intake.load(w.admin, REPO, number)
    assert got["kind"] == "text" and got["cargo"] is None and got["head"] == "" and "reviewer" in got["why"].lower()
    assert "city-reviewer" in got["why"] and "proposer's own next edit" in got["why"]
    assert issue_run.proposal({"issue": {"number": number, "body": body}}, REPO, w.admin, intake.load) is None    # the run writes nothing
    w.ann.rest("PATCH", f"/repos/{REPO}/issues/{number}", {"body": body})                # the proposer's own edit: theirs again
    assert intake.load(w.admin, REPO, number)["kind"] == "proposal"
    comment = next(c for c in w.said(number) if c["user"]["login"] == "ann")
    cid, kept = comment["id"], comment["body"]
    w.reviewer.rest("PATCH", f"/repos/{REPO}/issues/comments/{cid}", {"body": kept + " "})   # a data comment edited by another
    assert intake.load(w.admin, REPO, number)["kind"] == "text"
    w.ann.rest("PATCH", f"/repos/{REPO}/issues/comments/{cid}", {"body": kept})
    assert intake.load(w.admin, REPO, number)["kind"] == "proposal"


def test_a_return_that_the_proposer_will_not_see_as_the_citys_is_told_to_its_writer():
    # Check 12: the proposer's side takes a comment as the city's by what it says of its writer. One of the city's people
    # whose membership is private (or who is no collaborator) is told so; the intake counts the return all the same: it asks the
    # repository who may write, and reads nothing of what the comment says of its writer.
    w = Intake()
    hidden = w.client(w.hub.add_user("t-private", "private-owner", 15, role="write", association="CONTRIBUTOR"))
    number, other = w.post(w.ann, blob(4000)), w.post(w.bob, blob(4000, "b"))
    assert intake.return_proposal(w.reviewer, REPO, number, ["quality"]) is None          # a collaborator: nothing to say
    note = intake.return_proposal(hidden, REPO, other, ["quality"])
    assert note.startswith("note: the proposer's side will not show this return as the city's") and "not public" in note
    assert "\n" not in note and intake.load(w.admin, REPO, other)["returned"]


def test_an_issue_is_read_without_the_citys_lines_for_a_token_that_cannot_ask_who_is_of_the_city():
    from shared.gh_client import GitHub, GitHubError
    w = Intake()
    number = w.post(w.ann, blob(4000))
    head = commit_id(blob(4000))
    w.reviewer.comment(REPO, number, w.ok(number))
    asked: list = []

    def call(path, token, method="GET", payload=None):
        asked.append(path)
        return (403, {"message": "Must have push access"}, {}) if "/collaborators" in path else w.hub.call(path, token, method, payload)
    refusing = GitHub("t-ann", pause=0, sleep=lambda _seconds: None, call=call)
    got = intake.load(refusing, REPO, number, decisions=False)
    assert (got["head"], got["ok"], got["returned"], got["state"]) == (head, None, None, "screening") and not [p for p in asked if "/collaborators" in p]      # no decision counted, nobody asked about
    try:
        intake.load(refusing, REPO, number)                      # the decisions are what asks: an answer that cannot be had is an error, never a "no"
        raise AssertionError("nothing was refused")
    except GitHubError as exc:
        assert exc.status == 403
    assert intake.load(w.admin, REPO, number)["ok"] == {head: ["city-reviewer"]}


def test_the_state_of_a_proposal_is_the_one_the_proposers_list_says():
    from proposer import proposal_status
    w = Intake(run=False)
    number = w.post(w.ann, blob(4000))
    assert intake.load(w.admin, REPO, number)["state"] == proposal_status.status(w.ann, REPO, number)["status"] == "checking"
    w.client("bot-token").comment(REPO, number, handover_run.comment(commit_id(blob(4000)), MAIN, None, issue_run._of_a_proposal))
    assert intake.load(w.admin, REPO, number)["state"] == proposal_status.status(w.ann, REPO, number)["status"] == "stalled"
    intake.return_proposal(w.reviewer, REPO, number, ["quality"])
    assert intake.load(w.admin, REPO, number)["state"] == proposal_status.status(w.ann, REPO, number)["status"] == "returned"


def test_the_one_check_is_read_by_its_name_and_decides_alone():
    w = Intake()
    pulls = [w.take(w.reviewer, w.post(w.ann, blob(4000, str(n)), gid=f"G{n}"))["pull"] for n in range(4)]
    none, running, skipped, success = pulls
    w.hub.nodes[running]["check"], w.hub.nodes[skipped]["check"] = "running", "skipped"
    w.hub.check_run(success, "success")
    assert [intake.stuck(w.reviewer, REPO, n)["check"] for n in pulls] == [intake.PENDING, intake.PENDING, intake.FAILED_CHECK, intake.PASSED]
    assert intake.stuck(w.reviewer, REPO, skipped)["stuck"] == "check-failed"          # completed, and not success: failed
    assert "check_name" not in intake.PULL_Q and pr.CHECK == "ci-report" and '"ci-report"' in intake.PULL_Q


def test_what_a_stranger_controls_in_the_cost_of_a_load_is_capped_with_a_stated_stop(monkeypatch):
    w = Intake()
    number, other = w.post(w.ann, blob(4000)), w.post(w.bob, blob(4000, "b"), gid="G2")
    head = intake.load(w.admin, REPO, number)["head"]
    w.hub.edit_page_size = 1                                                # one version a page: a long history is many requests
    comment = w.ann.comment(REPO, number, "a note")
    for n in range(8):
        w.ann.rest("PATCH", f"/repos/{REPO}/issues/comments/{comment['id']}", {"body": f"a note {n}"})
    asked: list = []
    original = w.admin.call
    w.admin.call = lambda path, token, method="GET", payload=None: (asked.append(path), original(path, token, method, payload))[1]
    monkeypatch.setattr(intake, "EDIT_REQUESTS", 3)
    refused(lambda: intake.load(w.admin, REPO, number), f"issue #{number} needs more than 3 further requests to read its edit histories")
    assert intake.load(w.admin, REPO, other)["number"] == other              # the other issue is read as ever
    skipped: list = []
    seen = [got["number"] for got in intake.intake_list(w.admin, REPO, skipped=skipped)[0]]
    assert seen == [other] and [n for n, _why in skipped] == [number] and "edit histories" in skipped[0][1]    # one issue does not stop the list


def _edited(w, who, number: int, text: str, times: int = 11) -> int:
    """A comment of `who` on an issue that began as `text` and was edited `times` times since: its id."""
    cid = who.comment(REPO, number, text)["id"]
    for n in range(times):
        who.rest("PATCH", f"/repos/{REPO}/issues/comments/{cid}", {"body": f"hello {n}"})
    return cid


def test_comments_of_others_however_many_and_however_often_edited_do_not_stop_the_reading_of_a_proposal():
    w = Intake()
    cargo = blob(120000)                                                     # three texts: the body and two comments of the proposer
    number = w.post(w.ann, cargo)
    w.hub.edit_page_size = 10                                                # a comment's history as the intake asks for it: ten versions first
    stranger = w.client(w.hub.add_user("t-x", "stranger", 50))
    theirs = [_edited(w, stranger, number, "hello") for _ in range(intake.EDIT_REQUESTS + 1)]      # each needs a further request
    asked: list = []
    counted = w.client("t-admin")
    plain = counted.gql
    counted.gql = lambda query, *repo, **variables: (asked.append(query), plain(query, *repo, **variables))[1]
    got = intake.load(counted, REPO, number)
    assert (got["kind"], got["cargo"], got["state"]) == ("proposal", cargo, "screening")      # read and judged as without them
    assert asked.count(intake.COMMENT_EDITS_Q) == intake.EDIT_REQUESTS and intake.EDITS_Q not in asked      # the cost of a load stays capped
    assert got["foreign"] == theirs[-1:]                                     # the one that was not read to its end: that comment's matter, and said
    assert intake.load(w.admin, REPO, number, decisions=False)["head"] == got["head"]      # the run on the issue reads it too
    assert issue_run.proposal({"issue": {"number": number, "body": w.hub.nodes[number]["body"]}}, REPO, w.admin, intake.load)["head"] == got["head"]
    skipped: list = []
    assert [g["number"] for g in intake.intake_list(w.admin, REPO, skipped=skipped)[0]] == [number] and skipped == []
    done = w.take(w.admin, number)                                           # and it is published as ever
    assert done["pull"] and w.to_clean_up() == [number]                      # what is left on it is for an admin to remove


def test_the_proposals_own_texts_are_read_before_anyone_elses_and_whole_or_not_at_all(monkeypatch):
    w = Intake()
    number = w.post(w.ann, blob(4000))
    w.hub.edit_page_size = 10
    stranger = w.client(w.hub.add_user("t-x", "stranger", 50))
    monkeypatch.setattr(intake, "EDIT_REQUESTS", 3)
    theirs = [_edited(w, stranger, number, "hello") for _ in range(3)]       # they would spend all of it
    own = _edited(w, w.ann, number, "a note")                                # written after theirs: read first, to its end
    got = intake.load(w.admin, REPO, number)
    assert got["kind"] == "proposal" and got["foreign"] == theirs[-1:] and own not in got["foreign"]
    _edited(w, w.ann, number, "a second note", times=31)                     # the proposer's own texts need four further requests
    refused(lambda: intake.load(w.admin, REPO, number), f"issue #{number} needs more than 3 further requests to read its edit histories")


def _named(w, number: int) -> str:
    """The commit that a reading stopped for its cost names ("" for none)."""
    try:
        intake.load(w.admin, REPO, number)
    except intake.TooMuch as stopped:
        return stopped.head
    raise AssertionError(f"issue #{number} was read: its own histories did not cost too much")


def test_a_reading_stopped_for_its_cost_names_a_commit_only_for_an_issue_known_to_be_whole(monkeypatch):
    w = Intake()
    cargo = blob(120000)                                                     # three texts: the body and two comments of the proposer
    whole, cut, hidden = w.post(w.ann, cargo), w.cut(w.ann, gid="G2"), w.post(w.ann, cargo, gid="G3")
    w.hub.edit_page_size = 10
    _edited(w, w.ann, whole, "a note")                                       # the proposer's note after the data: its history is the one too long
    _edited(w, w.ann, cut, "a note")
    data = min(c["id"] for c in w.hub.comments.values() if c["number"] == hidden and any(fmt.DATA_MARK in text for _who, text in c["versions"]))
    for n in range(11):                                                      # the first data comment, edited until its data is on the second page
        w.ann.rest("PATCH", f"/repos/{REPO}/issues/comments/{data}", {"body": f"hello {n}"})
    monkeypatch.setattr(intake, "EDIT_REQUESTS", 0)
    assert _named(w, whole) == commit_id(cargo), "a whole proposal with a long history after its data is not named by its commit"
    assert _named(w, cut) == "", "an issue whose parts are missing is named by a commit: it is no proposal"
    assert _named(w, hidden) == "", "an issue whose data was not read is named by a commit: it is not known to be whole"


def test_image_data_in_the_history_of_anyones_comment_is_found_or_the_comment_is_named_unread(monkeypatch):
    w = Intake()
    number = w.post(w.ann, blob(4000))
    w.hub.edit_page_size = 10
    stranger = w.client(w.hub.add_user("t-x", "stranger", 50))
    plain = _edited(w, stranger, number, "hello")
    hidden = _edited(w, stranger, number, "![x](https://example.invalid/x.jpg)")      # the image is the twelfth version back: on the second page
    assert intake.load(w.admin, REPO, number)["foreign"] == [hidden]         # read to its end: the one with the image, not the one without
    monkeypatch.setattr(intake, "EDIT_REQUESTS", 1)
    assert intake.load(w.admin, REPO, number)["foreign"] == [hidden]         # not read to its end: named all the same, never passed over
    monkeypatch.setattr(intake, "EDIT_REQUESTS", 0)
    assert intake.load(w.admin, REPO, number)["foreign"] == [plain, hidden]


def test_the_merge_commit_names_a_managed_account_by_its_login():
    w = Intake()
    number = w.post(w.ann, blob(4000))
    emu = w.client(w.hub.add_user("t-emu", "mona-cat_octo", 70, role="write"))      # a managed account: an underscore and the shortcode
    pull = w.take(emu, number)["pull"]
    w.hub.check_run(pull, "success")
    intake.merge(w.admin, REPO, number, 1)
    assert w.hub.nodes[pull]["merge"]["commit_message"] == "Reviewed-by: mona-cat_octo"


def test_two_who_give_the_last_ok_at_once_leave_one_pull_request_and_the_later_sees_it_published():
    w = Intake()
    number = w.post(w.ann, blob(4000))

    @contextlib.contextmanager
    def overtaken(got):
        w.take(w.second, number)                 # the other one is through while this one still checks the commit
        with w.gate(got) as push:
            yield push
    done = w.take(w.reviewer, number, gate=overtaken)
    pulls = [n["number"] for n in w.hub.nodes.values() if n["pull"]]
    assert pulls == [done["pull"]] and done["looked"] == ["city-second"] and len(w.pushed) == 1 and not w.hub.nodes[done["pull"]]["merged"]
    assert [c["user"]["login"] for c in w.hub.comments.values() if intake.OK_RE.search(c["body"])] == ["city-second"]

    other = w.post(w.bob, blob(4000, "b"), gid="G2")             # the other's copy is taken in meanwhile: the later one makes no second

    @contextlib.contextmanager
    def overtaken_by_a_merge(got):
        pull = w.take(w.second, other)["pull"]
        w.hub.check_run(pull, "success")
        intake.merge(w.admin, REPO, other, 1)
        with w.gate(got) as push:
            yield push
    done = w.take(w.reviewer, other, gate=overtaken_by_a_merge)
    assert len([n for n in w.hub.nodes.values() if n["pull"] and pr.branch(other, intake.load(w.admin, REPO, other)["head"]) == n["head"]]) == 1
    assert w.hub.nodes[done["pull"]]["merged"] and len(w.pushed) == 2


def _before(client, fire, *, path: str, method: str = "GET") -> None:
    """Make `client` run `fire()` once, just before its first request for `path` goes out: another person's step in between."""
    inner, done = client.call, []

    def call(at, token, how="GET", payload=None):
        if not done and how == method and at.startswith(path):
            done.append(1)
            fire()
        return inner(at, token, how, payload)
    client.call = call


def test_a_return_that_comes_after_the_publication_takes_the_copy_back_first():
    w = Intake()
    w.reviewers = 1
    number = w.post(w.ann, blob(4000))
    gone = w.client("t-second")
    pulls: list = []
    _before(gone, lambda: pulls.append(w.take(w.reviewer, number)["pull"]), path=f"/repos/{REPO}/pulls?state=open")     # published while this return was being made
    intake.return_proposal(gone, REPO, number, ["quality"])
    (pull,) = pulls
    assert w.hub.nodes[pull]["state"] == "closed" and not w.hub.nodes[pull]["merged"]                    # the copy closed, before the line
    assert intake.load(w.admin, REPO, number)["returned"] and w.hub.nodes[number]["state"] == "open"

    other = w.post(w.bob, blob(4000, "b"), gid="G2")                      # the copy cannot be taken back: the person is told, and nothing is written
    done = w.take(w.reviewer, other)["pull"]
    again = w.client("t-second")
    before = len(w.said(other))
    w.hub.nodes[done]["check"] = "failure"                                 # stuck: a person closes it
    w.hub.out_of_order = f"/pulls/{done}"                                  # the closing of the copy fails
    refused(lambda: intake.close_unmerged(again, REPO, other), "already being taken in")
    assert len(w.said(other)) == before and w.hub.nodes[done]["state"] == "open"
    w.hub.out_of_order = ""


def test_words_edited_while_the_copy_is_made_leave_the_copy_published_and_the_merge_counts_no_ok_for_other_words():
    w = Intake()
    w.reviewers = None                                                      # two must look
    number = w.post(w.ann, blob(4000))
    assert w.take(w.reviewer, number)["pull"] is None
    original = w.hub._pull_create

    def made(user, payload, query):
        status, data = original(user, payload, query)
        w.ann.rest("PATCH", f"/repos/{REPO}/issues/{number}", {"title": "Reworded while the copy was made"})
        return status, data
    w.hub._pull_create = made
    pull = w.take(w.second, number)["pull"]                                 # the copy is made; nothing is merged by it
    assert w.hub.nodes[pull]["state"] == "open" and not w.hub.nodes[pull]["merged"]
    w.hub.check_run(pull, "success")
    refused(lambda: intake.merge(w.admin, REPO, number), "0 of 2 have given their OK for its commit")      # the OKs were for the old words
    assert not w.hub.nodes[pull]["merged"]


def test_a_return_written_while_the_copy_is_made_leaves_a_copy_that_is_never_merged():
    w = Intake()
    w.reviewers = 1
    number = w.post(w.ann, blob(4000))
    handed = lambda: w.second.comment(REPO, number, handover_reply.RETURNED_LINE.format(reason=handover_reply.reason_text(["quality"])))      # noqa: E731
    original = w.hub._pull_create
    state = {}

    def made(user, payload, query):
        status, data = original(user, payload, query)
        state["pull"] = data["number"]
        handed()                                                           # written by a person who read the issue before the copy was made
        return status, data
    w.hub._pull_create = made
    assert intake.publish(w.reviewer, REPO, number, intake.load(w.admin, REPO, number)["head"], w.gate)["pull"] == state["pull"]
    w.hub.check_run(state["pull"], "success")
    refused(lambda: intake.merge(w.admin, REPO, number, 1), "returned")       # handed back: the merge refuses it
    assert not w.hub.nodes[state["pull"]]["merged"]


def test_an_ok_holds_for_the_words_it_was_given_for_and_a_later_edit_of_them_leaves_the_oks_behind():
    w = Intake()
    w.reviewers = None                                                      # two must look
    number = w.post(w.ann, blob(4000))
    got = intake.load(w.admin, REPO, number)
    head, title, text = got["head"], got["words"]["title"], got["words"]["text"]
    assert w.take(w.reviewer, number)["pull"] is None
    (line,) = [c["body"] for c in w.said(number) if handover_reply.OK_RE.fullmatch(c["body"])]
    assert line == f"Screening: OK `{head}` for the words `{handover_reply.words_digest(head, title, text)}`" == handover_reply.ok_line(head, title, text)
    assert intake.load(w.admin, REPO, number)["ok"] == {head: ["city-reviewer"]}
    w.ann.rest("PATCH", f"/repos/{REPO}/issues/{number}", {"title": "A different title"})        # the proposer words it anew, the commit stays
    got = intake.load(w.admin, REPO, number)
    assert got["head"] == head and got["ok"] == {} and got["reworded"] == ["city-reviewer"]
    done = w.take(w.second, number)                                         # the second one's OK is for the new words: one of two
    assert done["pull"] is None and done["looked"] == ["city-second"] and done["reworded"] == ["city-reviewer"]
    shown = handover_reply.words_digest(head, title, text)                  # a person who was shown the old words is told to look again
    refused(lambda: intake.publish(w.admin, REPO, number, head, w.gate, 2, shown), "changed after it was shown")
    done = w.take(w.reviewer, number)                                       # the first gives theirs again: no second OK of theirs for the old words stands
    assert done["pull"] and w.hub.nodes[done["pull"]]["title"] == "A different title" and done["reworded"] == []
    assert not w.said(number)[-1]["body"].endswith("`" + shown + "`")

    w = Intake()                                                            # a line written before the words were bound counts for nothing
    number = w.post(w.ann, blob(4000))
    head = intake.load(w.admin, REPO, number)["head"]
    w.reviewer.comment(REPO, number, f"Screening: OK `{head}`")
    got = intake.load(w.admin, REPO, number)
    assert got["ok"] == {} and got["reworded"] == []
    assert w.take(w.reviewer, number)["pull"] and len([c for c in w.said(number) if "Screening: OK" in c["body"]]) == 2       # the person gives it again


def test_the_pull_request_carries_the_words_the_oks_digest_was_made_of_when_the_title_changes_between_the_two_reads():
    w = Intake()
    number = w.post(w.ann, blob(4000))
    head = intake.load(w.admin, REPO, number)["head"]
    gate = w.gate

    @contextlib.contextmanager
    def reworded_meanwhile(got):                                            # the receiving takes its time: the proposer words the issue anew meanwhile
        with gate(got) as given:
            w.ann.rest("PATCH", f"/repos/{REPO}/issues/{number}", {"title": "Reworded while the gate ran"})
            yield given
    done = intake.publish(w.reviewer, REPO, number, head, reworded_meanwhile)      # the command line: no `seen`
    (line,) = [c["body"] for c in w.said(number) if handover_reply.OK_RE.fullmatch(c["body"])]
    assert line == handover_reply.ok_line(head, "Reworded while the gate ran", intake.load(w.admin, REPO, number)["words"]["text"])
    assert w.hub.nodes[done["pull"]]["title"] == "Reworded while the gate ran"      # the words the OK is for are the words published


def test_the_branch_of_a_copy_is_deleted_after_a_return_or_a_close_and_what_is_gone_is_done():
    w = Intake()
    number = w.post(w.ann, blob(4000))
    head = intake.load(w.admin, REPO, number)["head"]
    branch = pr.branch(number, head)
    w.hub.branches.add(branch)                                                   # pushed, and the publication did not go on: a branch with no pull request
    assert intake.return_proposal(w.reviewer, REPO, number, ["quality"]) is None
    assert branch not in w.hub.branches and "main" in w.hub.branches
    other = w.post(w.bob, blob(4000, "b"), gid="G2")
    assert intake.return_proposal(w.reviewer, REPO, other, ["quality"]) is None      # none was pushed: nothing to delete, nothing said
    third = w.post(w.ann, blob(4000, "c"), gid="G3")
    pull = w.take(w.reviewer, third)["pull"]
    w.hub.check_run(pull, "failure")
    assert intake.close_unmerged(w.reviewer, REPO, third) is None
    assert pr.branch(third, intake.load(w.admin, REPO, third)["head"]) not in w.hub.branches and w.hub.nodes[pull]["state"] == "closed"
    fourth = w.post(w.bob, blob(4000, "d"), gid="G4")
    (earlier,) = (fourth,)
    w.hub.branches.add(pr.branch(earlier, intake.load(w.admin, REPO, earlier)["head"]))
    intake.close_earlier(w.reviewer, REPO, earlier)
    assert pr.branch(earlier, intake.load(w.admin, REPO, earlier)["head"]) not in w.hub.branches
    fifth = w.post(w.ann, blob(4000, "e"), gid="G5")                             # a branch that cannot be deleted is said, after the line
    w.hub.branches.add(pr.branch(fifth, intake.load(w.admin, REPO, fifth)["head"]))
    w.hub.out_of_order = "/git/refs/heads/"
    note = intake.return_proposal(w.reviewer, REPO, fifth, ["quality"])
    assert note and "could not be deleted" in note and "\n" not in note and intake.load(w.admin, REPO, fifth)["returned"]


def test_a_copy_left_open_on_a_closed_issue_is_found_and_let_go_with_nothing_written_on_the_issue():
    w = Intake()
    number, other, open_one = w.post(w.ann, blob(4000)), w.post(w.bob, blob(4000, "b"), gid="G2"), w.post(w.ann, blob(4000, "c"), gid="G3")
    first, second, _third = (w.take(w.reviewer, n)["pull"] for n in (number, other, open_one))
    w.hub.branches.add("docs/entrance")                                          # the city's own pull request, closing a closed issue: not a copy
    w.admin.rest("POST", f"/repos/{REPO}/pulls", {"title": "Docs", "head": "docs/entrance", "base": "main", "body": pr.closes_line(number)})
    for closed, who in ((number, w.ann), (other, w.bob)):
        who.rest("PATCH", f"/repos/{REPO}/issues/{closed}", {"state": "closed"})
    pulls = lambda: w.reviewer.rest("GET", f"/repos/{REPO}/pulls?state=open&per_page=50")      # noqa: E731
    left = lambda issue, pull: {"number": issue, "pull": pull, "case": "left-open", "does": "let-go"}      # noqa: E731
    assert intake.forsaken(w.reviewer, REPO, pulls()) == [left(number, first), left(other, second)]
    branch = pr.branch(number, intake.load(w.admin, REPO, number)["head"])
    assert branch in w.hub.branches
    sent, inner = [], w.reviewer.call

    def call(at, token, how="GET", payload=None):
        sent.append((how, at, (payload or {}).get("query", "") if at == "/graphql" else ""))
        if how == "PATCH" and at.endswith(f"/pulls/{second}"):
            return 502, {"message": "Bad Gateway"}, {}                           # the copy cannot be closed: it is being taken in
        return inner(at, token, how, payload)
    w.reviewer.call = call
    issue = dict(w.hub.nodes[number])
    assert intake.let_go(w.reviewer, REPO, number, first) is None
    assert (w.hub.nodes[first]["state"], w.hub.nodes[first]["merged"]) == ("closed", False)
    assert branch not in w.hub.branches
    assert {k: w.hub.nodes[number][k] for k in ("state", "state_reason", "body", "title")} == {k: issue[k] for k in ("state", "state_reason", "body", "title")}
    assert not [one for one in sent if f"/issues/{number}" in one[1] and one[0] != "GET"]       # nothing written on the issue: no comment, no change
    assert not [one for one in sent if one[0] == "POST" and one[1] == "/graphql" and "mutation" in one[2]]      # the copy closed by REST, nothing else
    refused(lambda: intake.let_go(w.reviewer, REPO, other, second), "already being taken in")
    assert w.hub.nodes[second]["state"] == "open" and pr.branch(other, intake.load(w.admin, REPO, other)["head"]) in w.hub.branches
    assert intake.forsaken(w.reviewer, REPO, pulls()) == [left(other, second)]
    refused(lambda: intake.let_go(w.reviewer, REPO, open_one, _third), "the issue is open and not handed back: nothing is done")
    refused(lambda: intake.let_go(w.reviewer, REPO, open_one, second), "not an open copy made for issue")


def test_a_copy_open_on_an_issue_handed_back_while_it_was_made_is_a_maintenance_case_whose_ok_closes_the_copy_only():
    w = Intake()
    number = w.post(w.ann, blob(4000))
    original, made = w.hub._pull_create, {}

    def returned_meanwhile(user, payload, query):                           # the return is written by a person who read the issue before the copy was made
        status, data = original(user, payload, query)
        made["pull"] = data["number"]
        w.second.comment(REPO, number, handover_reply.RETURNED_LINE.format(reason=handover_reply.reason_text(["quality"])))
        return status, data
    w.hub._pull_create = returned_meanwhile
    pull = w.take(w.reviewer, number)["pull"]
    w.hub._pull_create = original
    w.hub.check_run(pull, "success")
    got = intake.load(w.admin, REPO, number)
    assert got["returned"] and pull == made["pull"] and w.hub.nodes[pull]["state"] == "open"
    assert intake.forsaken(w.reviewer, REPO, [], [(got, intake.stuck(w.reviewer, REPO, pull))]) == [
        {"number": number, "pull": pull, "case": "returned", "does": "let-go"}]
    branch = pr.branch(number, got["head"])
    issue, said = {k: w.hub.nodes[number][k] for k in ("state", "state_reason", "body", "title")}, len(w.said(number))
    assert intake.let_go(w.reviewer, REPO, number, pull) is None
    assert (w.hub.nodes[pull]["state"], w.hub.nodes[pull]["merged"]) == ("closed", False) and branch not in w.hub.branches
    assert {k: w.hub.nodes[number][k] for k in issue} == issue and len(w.said(number)) == said      # the issue stays as the return left it
    again = intake.load(w.admin, REPO, number)
    assert intake.forsaken(w.reviewer, REPO, [], [(again, None)]) == []                            # the case is done


def _strangers_write(w, number: int, line: str, many: int = 30) -> None:
    for n in range(many):
        w.client(w.hub.add_user(f"t-x{n}", f"stranger-{n}", 50 + n)).comment(REPO, number, line)


def _asked(w, before: int) -> list:
    """The accounts GitHub was asked about since `before`, whether each is of the city: one login for each request."""
    return [path.split("/collaborators/")[1].split("/")[0] for _method, path in w.hub.calls[before:] if "/collaborators/" in path]


def test_thirty_strangers_ok_lines_make_the_issue_crowded_and_it_stays_a_proposal_on_the_list():
    w = Intake()
    number = w.post(w.ann, blob(4000))
    _strangers_write(w, number, w.ok(number))
    assert intake.PERMISSION_READS == 25
    before = len(w.hub.calls)
    got = intake.load(w.admin, REPO, number)
    assert (got["kind"], got["head"], got["cargo"], got["crowded"]) == ("proposal", commit_id(blob(4000)), blob(4000), True)      # the proposal it is
    assert (got["ok"], got["returned"], got["reworded"], got["result"], got["foreign"]) == ({}, False, [], None, [])      # nothing of the conversation
    assert got["state"] is None, "a crowded issue stands in a way although its result and its returns were not read"
    assert _asked(w, before) == []                                           # and nobody was asked about
    skipped: list = []
    (listed,) = intake.intake_list(w.admin, REPO, skipped=skipped)[0]
    assert (listed["number"], listed["kind"], listed["crowded"], skipped) == (number, "proposal", True, [])


def test_twenty_five_accounts_that_decided_are_each_asked_once_and_the_citys_ok_among_them_counts():
    w = Intake()
    number = w.post(w.ann, blob(4000))
    line = w.ok(number)
    _strangers_write(w, number, line, 12)
    w.reviewer.comment(REPO, number, line)
    for n in range(12, 24):
        w.client(w.hub.add_user(f"t-x{n}", f"stranger-{n}", 50 + n)).comment(REPO, number, line)
    w.client("t-x0").comment(REPO, number, handover_reply.RETURNED_LINE.format(reason=handover_reply.reason_text(["quality"])))      # a second line of one of them
    w.ann.comment(REPO, number, line)                                        # the proposer's own line: nobody is asked about the proposer
    before = len(w.hub.calls)
    got = intake.load(w.admin, REPO, number)
    assert (got["kind"], got["crowded"], got["ok"], got["returned"]) == ("proposal", False, {got["head"]: ["city-reviewer"]}, False)
    assert sorted(_asked(w, before)) == sorted(["city-reviewer", *(f"stranger-{n}" for n in range(24))])      # 25 accounts, each once


def test_a_list_of_issues_asks_once_about_each_account_that_decided():
    w = Intake()
    for n in range(3):
        _strangers_write(w, w.post(w.ann, blob(4000, str(n)), gid=f"G{n}"), "Screening: returned - reason: none", 2)
    before = len(w.hub.calls)
    assert len(intake.intake_list(w.admin, REPO)[0]) == 3
    assert sorted(_asked(w, before)) == ["stranger-0", "stranger-1"]


def test_a_reading_without_decisions_gives_the_runs_result_and_asks_about_nobody():
    # the check of a proposal's pull request reads the issue so: the commit the run judged and passed, with a token that may not ask who is of the city
    w = Intake()
    cargo = blob(120000)                                                     # three texts: the body and two comments of the proposer
    number = w.post(w.ann, cargo)
    head = commit_id(cargo)
    w.hub.page_size = len(w.said(number))                                    # the run's result stands on a later page of the comments
    w.reviewer.comment(REPO, number, w.ok(number))
    before = len(w.hub.calls)
    got = intake.load(w.ann, REPO, number, decisions=False)
    assert _asked(w, before) == [], "a reading without decisions asked who is of the city"
    assert handover_run.passed(got["result"]) == head, "a reading without decisions does not give the result the run wrote for the commit"
    assert got["result"] == intake.load(w.admin, REPO, number)["result"], "the result differs from the one a reading with decisions gives"
    assert (got["state"], got["closed"], got["defect"], got["crowded"]) == ("screening", False, False, False)
    assert (got["ok"], got["returned"], got["reworded"], got["foreign"]) == (None, None, None, [])      # no decision is counted
    pull = w.take(w.reviewer, number)["pull"]
    before = len(w.hub.calls)
    got = intake.load(w.ann, REPO, number, decisions=False)
    assert (handover_run.passed(got["result"]), got["state"], got["pulls"]) == (head, "public", [pull])
    assert _asked(w, before) == [], "a reading without decisions asked who is of the city"


def test_a_reading_without_decisions_asks_about_nobody_however_many_wrote_a_decision():
    w = Intake()
    number = w.post(w.ann, blob(4000))
    _strangers_write(w, number, w.ok(number))                                # more accounts than are asked about where decisions are counted
    before = len(w.hub.calls)
    got = intake.load(w.ann, REPO, number, decisions=False)
    assert _asked(w, before) == [], "a reading without decisions asked who is of the city"
    assert (handover_run.passed(got["result"]), got["crowded"], got["ok"]) == (commit_id(blob(4000)), False, None)      # nobody is asked: nothing is too many


def test_a_reading_without_decisions_gives_no_result_of_an_issue_with_1001_comments(monkeypatch):
    w = Intake()
    number = w.post(w.ann, blob(4000))                                       # it holds one comment: its run's result
    assert handover_run.passed(intake.load(w.ann, REPO, number, decisions=False)["result"]) == commit_id(blob(4000))
    monkeypatch.setattr(intake, "COMMENTS", 1)
    w.bob.comment(REPO, number, "a note")
    asked: list = []
    counted = w.client("t-ann")
    plain = counted.gql
    counted.gql = lambda query, *repo, **variables: (asked.append(query), plain(query, *repo, **variables))[1]
    before = len(w.hub.calls)
    got = intake.load(counted, REPO, number, decisions=False)
    assert (got["kind"], got["head"], got["crowded"]) == ("proposal", commit_id(blob(4000)), True)      # the proposal it is
    assert (got["result"], got["state"], got["defect"]) == (None, None, False), "a result was read of a conversation that is not read"
    assert asked == [intake.ISSUE_Q] and _asked(w, before) == []             # no page of it was asked for, and about nobody


def test_an_issue_on_which_nobody_but_its_proposer_decided_asks_nobody_who_is_of_the_city():
    w = Intake()
    number = w.post(w.ann, blob(4000))
    w.ann.comment(REPO, number, w.ok(number))
    before = len(w.hub.calls)
    assert intake.load(w.admin, REPO, number)["ok"] == {} and _asked(w, before) == []


def test_who_may_write_counts_whatever_the_comment_says_of_its_writer():
    w = Intake()
    number = w.post(w.ann, blob(4000))
    line = w.ok(number)
    hidden = w.client(w.hub.add_user("t-hidden", "hidden-writer", 60, role="write", association="NONE"))      # may write; the comment says nothing of it
    named = w.client(w.hub.add_user("t-named", "named-owner", 61, association="OWNER"))                       # may not; the comment says owner
    for who in (hidden, named):
        who.comment(REPO, number, line)
    got = intake.load(w.admin, REPO, number)
    assert got["ok"] == {got["head"]: ["hidden-writer"]}


def test_an_issue_with_1001_comments_stays_a_proposal_whose_conversation_is_not_read():
    w = Intake(workflow=False)                                               # no run writes on the issue: every comment is counted here
    number = w.post(w.ann, blob(4000))
    head = commit_id(blob(4000))
    assert intake.COMMENTS == 1000
    w.reviewer.comment(REPO, number, w.ok(number))
    for n in range(intake.COMMENTS - 1):
        w.bob.comment(REPO, number, f"a note {n}")
    got = intake.load(w.admin, REPO, number)                                 # a thousand are read
    assert (got["kind"], got["crowded"], got["ok"]) == ("proposal", False, {head: ["city-reviewer"]})
    w.bob.comment(REPO, number, "one more")
    asked: list = []
    counted = w.client("t-admin")
    plain = counted.gql
    counted.gql = lambda query, *repo, **variables: (asked.append(query), plain(query, *repo, **variables))[1]
    got = intake.load(counted, REPO, number)
    assert (got["kind"], got["head"], got["cargo"], got["crowded"]) == ("proposal", head, blob(4000), True)      # the proposal it is
    assert (got["ok"], got["returned"], got["reworded"], got["result"], got["foreign"]) == ({}, False, [], None, [])      # nothing of the conversation
    assert asked == [intake.ISSUE_Q]                                         # and no page of it was asked for


def test_the_run_reads_the_proposal_of_an_issue_with_1001_comments_as_of_any_other(monkeypatch):
    w = Intake(workflow=False)
    number = w.post(w.ann, blob(4000))
    monkeypatch.setattr(intake, "COMMENTS", 3)
    for n in range(4):
        w.bob.comment(REPO, number, f"a note {n}")
    got = issue_run.proposal({"issue": {"number": number, "body": w.hub.nodes[number]["body"]}}, REPO, w.admin, intake.load)
    assert (got["head"], got["cargo"]) == (commit_id(blob(4000)), blob(4000))


def test_the_list_holds_an_issue_with_1001_comments_as_a_proposal_with_the_fact(monkeypatch):
    w = Intake()
    number = w.post(w.ann, blob(4000))                                       # it holds one comment: its run's result
    monkeypatch.setattr(intake, "COMMENTS", 1)
    w.bob.comment(REPO, number, "a note")
    skipped: list = []
    (got,) = intake.intake_list(w.admin, REPO, skipped=skipped)[0]
    assert (got["number"], got["kind"], got["crowded"], skipped) == (number, "proposal", True, [])


def test_nothing_is_published_or_merged_of_an_issue_with_1001_comments(monkeypatch):
    w = Intake()
    number, published = w.post(w.ann, blob(4000)), w.post(w.bob, blob(4000, "b"), gid="G2")
    pull = w.take(w.reviewer, published)["pull"]                             # published while its conversation was read: this city asks for one OK
    monkeypatch.setattr(intake, "COMMENTS", 1)                               # each holds more now: the run's result, and an OK or a note
    w.bob.comment(REPO, number, "a note")
    sentence = "too much conversation to count the OKs and returns here: this issue is not published or merged; for a person to look at on GitHub"
    stand = [intake.load(w.admin, REPO, n)["state"] for n in (number, published)]
    assert stand == [None, "public"], "of a crowded issue only what its pull request says is known of how it stands"
    before = len(w.hub.comments)
    refused(lambda: w.take(w.reviewer, number), f"issue #{number}: {sentence}")
    refused(lambda: intake.merge(w.admin, REPO, published), f"issue #{published}: {sentence}")
    assert pull and len(w.hub.comments) == before and len(w.pushed) == 1 and not w.hub.nodes[pull]["merged"]
