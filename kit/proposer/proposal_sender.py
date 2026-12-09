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

from shared.gh_client import MAIL_WAIT, GitHub
from shared.git_client import GitFault, git, trailer
from interfaces.handover_run import NOT_PLANNED
from interfaces.handover_issue import DEFAULT_ENCODING, NO_RIGHTS, PLACEHOLDER, RIGHTS_TRAILER, TooLarge, build, rewritten, words

# Two edits in one request: the server carries them out one after the other, so the data is
# never left in sight because a connection broke between them.
EDIT_Q = ("mutation($id:ID!,$data:String!,$after:String!){{put:{0}(input:{{id:$id,body:$data}}){{clientMutationId}} "
          "hide:{0}(input:{{id:$id,body:$after}}){{clientMutationId}}}}")

__all__ = ["EDIT_Q", "TooLarge", "build", "make_bundle", "post", "words"]


def make_bundle(clone: str, base: str, branch: str, ref: "str | None" = None) -> "tuple[bytes, str]":
    """(bundle, commit id): the commits of `branch` on top of `base` as a git bundle (the
    proposal's cargo), and the id of the branch's commit. `ref` names what is packed when it is not the branch (an application
    that asks before it makes the branch says which ref holds the commit). ValueError, with a sentence, when that commit names no
    version of the rights text (the trailer RIGHTS_TRAILER, which the application that made the commit writes): this
    is where an agreement that was never written down is caught, and its value is not compared with anything. ValueError
    too when `ref` or `base` names no commit, and when the commit holds nothing that `base` lacks: each is an answer git
    gave (`_commit`, a count of 0). A git call that fails otherwise is a GitFault: no finding on the proposal."""
    ref = ref or f"refs/heads/{branch}"
    head = _commit(clone, ref)
    _commit(clone, base)
    cargo = b""
    try:
        agreed = trailer(clone, ref, RIGHTS_TRAILER)
        new = git(clone, "rev-list", "--count", f"{base}..{ref}").stdout.strip() != "0"
        if agreed and new:
            with tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, "proposal.bundle")
                git(clone, "bundle", "create", "-q", path, f"{base}..{ref}")
                with open(path, "rb") as fh:
                    cargo = fh.read()
    except GitFault:
        raise
    except ValueError as exc:      # git was asked what it can answer of these two commits, and failed
        raise GitFault(str(exc)) from exc
    if not agreed:
        raise ValueError(NO_RIGHTS)
    if not new:
        raise ValueError(f"git rev-list: {ref} holds no commit that {base} lacks")
    return cargo, head


def _commit(clone: str, rev: str) -> str:
    """The id of the commit `rev` names. ValueError when it names none, which git says itself (`rev-parse --verify --quiet`
    ends with 1); GitFault for any other end that is no answer."""
    done = git(clone, "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}", check=False)
    if done.returncode == 1:
        raise ValueError(f"git rev-parse: {rev} names no commit")
    if done.returncode:
        raise GitFault(f"git rev-parse: {done.stderr.strip() or done.stdout.strip()}")
    return done.stdout.strip()


def post(gh: GitHub, repo: str, said: dict, cargo: bytes, head: str, wait: int = MAIL_WAIT, sleep=time.sleep, encoding: str = DEFAULT_ENCODING) -> int:
    """Create the issue with the description only, wait, then put the data in and
    take it out of sight again, text by text, each time in one request. The
    notification mail is written from the issue as created, so it holds no data;
    the data stays in the edit history, where the intake reads it. One way for
    every kind of proposal. `cargo` is the bundle of the commit `head`; `said` are the
    proposer's words (handover_issue.words). ValueError only before anything is written. A send that
    breaks, wherever, is not taken up again: the issue it leaves is no proposal (its data is
    not all there), and the caller's next send starts from the beginning. Such an issue is closed here,
    once and as far as GitHub lets it, so that a send that breaks again and again leaves no row of open issues."""
    plan = build(said, cargo, head, encoding)   # refuses what is too large before anything is written
    made = gh.rest("POST", f"/repos/{repo}/issues", {"title": said["title"], "body": plan["first"]})
    number = made["number"]
    if not isinstance(number, int):     # an answer GitHub must not give; a number makes every later address one that can be asked
        raise TypeError(f"the issue's number is {number!r}")
    try:
        nodes = [gh.comment(repo, number, stub)["node_id"] for stub in plan["stubs"]]
        sleep(wait)
        gh.gql(EDIT_Q.format("updateIssue"), id=made["node_id"], data=plan["texts"][0], after=rewritten(plan["texts"][0]))
        for node, text in zip(nodes, plan["texts"][1:]):
            gh.gql(EDIT_Q.format("updateIssueComment"), id=node, data=text, after=PLACEHOLDER)
    except Exception:  # noqa: BLE001 - whatever broke is raised again below
        try:
            gh.rest("PATCH", f"/repos/{repo}/issues/{number}", {"state": "closed", "state_reason": NOT_PLANNED})
        except Exception:  # noqa: BLE001 - what stays open, the next send closes
            pass
        raise
    return number
