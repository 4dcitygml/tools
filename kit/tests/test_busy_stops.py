# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""A busy stop (GitHubBusy: GitHub asked for more waiting than the action allows) ends the action and reaches the
caller, also where the kit takes any other failed request and carries on. Each place is asked twice: with a busy stop,
which must come through, and with another failure, which is still taken as before."""
from __future__ import annotations

import os
import sys

import pytest

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]      # the tests, the kit

from issue_stage import issue_intake as intake  # noqa: E402
from proposer import propose, proposal_status  # noqa: E402
from shared.gh_client import GitHubBusy, GitHubError  # noqa: E402

REPO = "city/data"
FAILURES = (GitHubBusy(60), GitHubError(500, "server error"))


class Failing:
    """A client whose writes fail with `failure`; it reads only who it is."""

    def __init__(self, failure: Exception):
        self.failure = failure

    def rest(self, method: str, path: str, payload=None):
        if (method, path) == ("GET", "/user"):
            return {"login": "city-admin"}
        raise self.failure

    def gql(self, *_args, **_kwargs):
        raise self.failure


def _raise(failure):
    def fail(*_args, **_kwargs):
        raise failure
    return fail


@pytest.mark.parametrize("failure", FAILURES, ids=["busy", "other"])
def test_a_branch_that_cannot_be_deleted(failure):
    if isinstance(failure, GitHubBusy):
        with pytest.raises(GitHubBusy):
            intake._drop_branch(Failing(failure), REPO, 3, "0123456789")
    else:
        assert intake._drop_branch(Failing(failure), REPO, 3, "0123456789").startswith("note: the branch "), "another failure is a note"


@pytest.mark.parametrize("failure", FAILURES, ids=["busy", "other"])
def test_a_copy_that_cannot_be_taken_back(failure, monkeypatch):
    monkeypatch.setattr(intake, "_open_copy", lambda *_args: {"number": 5, "node_id": "PR_5"})
    with pytest.raises(GitHubBusy if isinstance(failure, GitHubBusy) else ValueError):
        intake._take_back(Failing(failure), REPO, 3, "0123456789")


def _send(gh, monkeypatch) -> dict:
    """The last reply to a send whose commit and whose issue are stood in for (no git, nothing written)."""
    monkeypatch.setattr(propose, "make_bundle", lambda *_args: (b"bundle", "0" * 40))
    monkeypatch.setattr(propose, "post", lambda *_args: 7)
    replies: list = []
    propose.run({"op": "send", "id": "r1", "repository": REPO, "proposal": {"clone": "/kit/city", "branch": "b", "title": "Update", "text": "One value.\n", "reason": "Seen."}},
                gh, replies.append)
    return replies[-1]


# A send is the exception to this file's rule: its entry never raises, and it can be repeated. A look that cannot be made, busy or not,
# sends nothing and is an error of GitHub's; a close that cannot be made, busy or not, is an error of GitHub's too (the send is repeated and closes).
@pytest.mark.parametrize("failure", FAILURES, ids=["busy", "other"])
def test_the_look_before_a_send(failure, monkeypatch):
    monkeypatch.setattr(proposal_status, "arrived", _raise(failure))
    assert _send(Failing(failure), monkeypatch)["code"] == "github"


@pytest.mark.parametrize("failure", FAILURES, ids=["busy", "other"])
def test_the_close_after_a_send(failure, monkeypatch):
    monkeypatch.setattr(proposal_status, "arrived", lambda *_args: None)
    monkeypatch.setattr(proposal_status, "close_replaced", _raise(failure))
    last = _send(Failing(failure), monkeypatch)
    assert (last["kind"], last["code"], "receipt" in last) == ("error", "github", False), last
