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
    monkeypatch.setattr(intake, "_pull", lambda *_args: {"auto": False})
    with pytest.raises(GitHubBusy if isinstance(failure, GitHubBusy) else ValueError):
        intake._take_back(Failing(failure), REPO, 3, "0123456789")


@pytest.mark.parametrize("failure", FAILURES, ids=["busy", "other"])
def test_a_published_copy_that_cannot_be_read_again(failure, monkeypatch):
    monkeypatch.setattr(intake, "load", _raise(failure))
    merging = lambda: intake._merge_by_itself(Failing(failure), REPO, 3, {"number": 5, "node_id": "PR_5"}, "0123456789", [], 2)  # noqa: E731
    if isinstance(failure, GitHubBusy):
        with pytest.raises(GitHubBusy):
            merging()
    else:
        assert merging()["merge"] == "waits", "another failure leaves the copy waiting"


@pytest.mark.parametrize("failure", FAILURES, ids=["busy", "other"])
def test_the_look_for_an_earlier_send(failure, monkeypatch):
    monkeypatch.setattr(proposal_status, "arrived", _raise(failure))
    with pytest.raises(GitHubBusy if isinstance(failure, GitHubBusy) else proposal_status.CannotTell):
        propose.looked_for(Failing(failure), {"repository": REPO, "earlier": "0123456789"}, "abcdef0123")


@pytest.mark.parametrize("failure", FAILURES, ids=["busy", "other"])
def test_closing_the_earlier_send(failure, monkeypatch):
    monkeypatch.setattr(proposal_status, "close_earlier", _raise(failure))
    asked = {"repository": REPO, "earlier": "0123456789", "earlier_receipt": 7}
    if isinstance(failure, GitHubBusy):
        with pytest.raises(GitHubBusy):
            propose.closing(Failing(failure), asked)
    else:
        assert propose.closing(Failing(failure), asked)["not_closed"].startswith("GitHub did not close it"), "another failure is told"
