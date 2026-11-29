# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The proposer's side, before the issue stage: make the bundle and send it as an issue

What is sent is laid down in handover_issue.py. The sender knows nothing of what the
city does with it.
"""
from __future__ import annotations

import os
import tempfile
import time

from shared.gh_client import MAIL_WAIT, GitHub, GitHubError
from shared.git_client import git, trailer
from interfaces.handover_issue import DEFAULT_ENCODING, NO_RIGHTS, PLACEHOLDER, RIGHTS_TRAILER, TooLarge, build, rewritten, words

# Two edits in one request: the server carries them out one after the other, so the data is
# never left in sight because a connection broke between them.
EDIT_Q = ("mutation($id:ID!,$data:String!,$after:String!){{put:{0}(input:{{id:$id,body:$data}}){{clientMutationId}} "
          "hide:{0}(input:{{id:$id,body:$after}}){{clientMutationId}}}}")


CREATED, PART_IN = "the issue is created", "a part of the data is in"      # what `post` tells while it works
__all__ = ["CREATED", "EDIT_Q", "PART_IN", "TooLarge", "Unsure", "make_bundle", "post", "words"]


class Unsure(GitHubError):
    """The request that creates the issue got no answer: the issue may exist or not, and
    the sender cannot tell which. Anything else that fails before the issue exists is an
    ordinary refusal, and nothing was sent."""


def make_bundle(clone: str, base: str, branch: str) -> "tuple[bytes, str]":
    """(bundle, commit id): the commits of `branch` on top of `base` as a git bundle (the
    proposal's cargo), and the id of the branch's commit. ValueError, with a sentence, when that commit names no
    version of the rights text (the trailer RIGHTS_TRAILER, which the application that made the commit writes): this
    is where an agreement that was never written down is caught, and its value is not compared with anything."""
    if not trailer(clone, f"refs/heads/{branch}", RIGHTS_TRAILER):
        raise ValueError(NO_RIGHTS)
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "proposal.bundle")
        git(clone, "bundle", "create", "-q", path, f"{base}..refs/heads/{branch}")
        with open(path, "rb") as fh:
            return fh.read(), git(clone, "rev-parse", f"refs/heads/{branch}").stdout.strip()


def post(gh: GitHub, repo: str, said: dict, cargo: bytes, head: str, wait: int = MAIL_WAIT, sleep=time.sleep, say=lambda _event, **_facts: None,
         encoding: str = DEFAULT_ENCODING) -> int:
    """Create the issue with the description only, wait, then put the data in and
    take it out of sight again, text by text, each time in one request. The
    notification mail is written from the issue as created, so it holds no data;
    the data stays in the edit history, where the intake reads it. One way for
    every kind of proposal. `cargo` is the bundle of the commit `head`; `said` are the
    proposer's words (handover_issue.words). `say` is told the issue's number as soon as
    the issue exists: whatever fails after that, the caller knows what was created."""
    plan = build(said, cargo, head, encoding)   # refuses what is too large before anything is written
    try:
        made = gh.rest("POST", f"/repos/{repo}/issues", {"title": said["title"], "body": plan["first"]})
    except GitHubError as exc:
        if exc.unanswered:
            raise Unsure(exc.status, f"no answer to the request that creates the issue; it may exist all the same ({exc})") from exc
        raise
    number = made["number"]
    say(CREATED, number=number, seconds=wait, parts=len(plan["texts"]))
    nodes = [gh.comment(repo, number, stub)["node_id"] for stub in plan["stubs"]]
    sleep(wait)
    gh.gql(EDIT_Q.format("updateIssue"), id=made["node_id"], data=plan["texts"][0], after=rewritten(plan["texts"][0]))
    say(PART_IN, number=number, part=1, parts=len(plan["texts"]))
    for done, (node, text) in enumerate(zip(nodes, plan["texts"][1:]), start=2):
        gh.gql(EDIT_Q.format("updateIssueComment"), id=node, data=text, after=PLACEHOLDER)
        say(PART_IN, number=number, part=done, parts=len(plan["texts"]))
    return number
