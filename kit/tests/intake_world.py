# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Test support: the in-memory GitHub with a proposer's and the city's hands (no network,
no git). The cargo is arbitrary bytes and the commit ids are made up: the sender and the
intake do not look into a bundle. What git says about one, and the push, are run with
real git in test_issue_receiving_git.py.
"""
from __future__ import annotations

import contextlib

from interfaces import handover_issue as fmt
from interfaces import handover_reply
from issue_stage import issue_intake as intake
from proposer import proposal_sender as sender
from fake_github import World
from proposer.propose import SAMPLE_BODY, SAMPLE_REASON
from test_handover import commit_id

REPO = "owner/repo"
TEXT = SAMPLE_BODY + "\nNote: \u7406\u7531 ``` } --> end\n"       # what the application hands over as the text, with what could confuse a parser
BODY = fmt.laid_out(fmt.words("", TEXT, SAMPLE_REASON))             # the text of the issue and of the pull request: the kit adds the reason's section
REASON_HEADING = next(line for line in BODY.splitlines() if "<!--" in line)   # the heading the pull request's check looks for



class Intake(World):
    """The world, with a sender's and an importer's hands, and a record of what the workflow did.
    Where the repository's workflows run, the run on an issue runs too: its result is the
    intake's gate. `run=False` leaves that run out (the guard and the lock alone)."""

    def __init__(self, workflow: bool = True, run: bool = True):
        super().__init__(REPO, workflow, received=self.received if run else None, checks=lambda *handed: self.checks(*handed))
        self.pushed: list = []
        self.waited: list = []
        self.acted: list = []
        self.reviewers = 1           # what this city's declaration asks for (None: it does not say)
        self.problems: list = []     # what the kit's own judging refuses in every commit received (`received`)
        self.checks = lambda *_handed: []      # the city's checks (issue_receiving.CHECKS), stood in for: they find nothing
        if workflow:
            run = self.hub.workflow
            self.hub.workflow = lambda event: self.acted.append(run(event))

    def post(self, who, cargo: bytes, gid: str = "G1", about: "dict | None" = None, body: str = TEXT,
             title: "str | None" = None, reason: str = SAMPLE_REASON, **more) -> int:
        said = fmt.words(title or f"Update textures: {gid}", body, reason, ("T1", gid) if about is None else about)
        return sender.post(who, REPO, said, cargo, commit_id(cargo), sleep=self.waited.append, **more)

    def cut(self, who, gid: str = "G1") -> int:
        """The open issue a send in several parts leaves when it is cut: opened as a proposal, the first part of its data in, the rest never
        came. About the same tile and building as `post` says for `gid`."""
        cargo = b"cut " * 35000
        title = f"Update textures: {gid}"
        plan = fmt.build(fmt.words(title, TEXT, SAMPLE_REASON, ("T1", gid)), cargo, commit_id(cargo))
        assert len(plan["texts"]) > 1, "the cargo of a cut send needs more than one text"
        number = who.rest("POST", f"/repos/{REPO}/issues", {"title": title, "body": plan["first"]})["number"]
        who.rest("PATCH", f"/repos/{REPO}/issues/{number}", {"body": plan["texts"][0]})
        return number

    @contextlib.contextmanager
    def gate(self, got: dict):
        """The machine's part, stood in for: the commit passes; pushing makes the city branch,
        which holds the proposal's commit. The city of the tests declares that one of its
        people looks (`reviewers`)."""
        def push(branch: str) -> None:
            self.hub.branches.add(branch)
            self.hub.heads[branch] = got["head"]
            self.pushed.append(got["cargo"])
        yield push, self.reviewers

    @contextlib.contextmanager
    def received(self, _clone, got: dict, checks=None, _base: str = ""):
        """The receiving, stood in for (issue_receiving.received; no git here): the commit is the
        one the issue names, the kit refuses in it what `problems` says, and the city's checks
        judge a commit the kit does not refuse."""
        found = {"head": got["head"], "problems": list(self.problems), "checked": None}
        if checks and not found["problems"]:
            found["checked"] = checks("repo", "tree", "base", got["head"], got["words"]["title"], got["words"]["text"])
            found["problems"] = ["the city's checks found something that has to be put right"] * any(row[1] for row in found["checked"])
        yield None, found

    def results(self, number: int) -> list:
        """An issue's comments as handover_run.result takes them: (text, the writer's login, the writer's kind)."""
        return [(c["body"], c["user"]["login"], c["user"]["type"]) for c in self.admin.comments(REPO, number)]

    def said(self, number: "int | None" = None) -> list:
        """The comments people wrote (on one issue, or anywhere), the oldest first: the run's results are not among them."""
        return [c for _id, c in sorted(self.hub.comments.items()) if c["user"]["type"] != "Bot" and number in (None, c["number"])]

    def take(self, who, number: int, more: "int | None" = None, gate=None) -> dict:
        got = intake.load(who, REPO, number)
        return intake.publish(who, REPO, number, got["head"], gate or self.gate, more)

    def ok(self, number: int) -> str:
        """The OK line for an issue's commit with the words it holds now (what the tool writes)."""
        got = intake.load(self.admin, REPO, number)
        return handover_reply.ok_line(got["head"], got["words"]["title"], got["words"]["text"])

    def numbers(self) -> list:
        """The numbers on the intake's list, the newest first."""
        return [got["number"] for got in intake.intake_list(self.admin, REPO)[0]]

    def to_clean_up(self) -> list:
        """The numbers of the list's second group: taken up or closed, and something is left to remove."""
        return [got["number"] for got in intake.intake_list(self.admin, REPO)[1]]

    def in_sight(self) -> list:
        """Every text that anyone can read on the pages right now."""
        return [n["body"] for n in self.hub.nodes.values()] + [c["body"] for c in self.hub.comments.values()]
