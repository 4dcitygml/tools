# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Tests of the proposer's side against the in-memory GitHub: what is refused before
anything is sent, and what a send leaves that stopped half way.
"""
from __future__ import annotations

import os
import sys
from types import SimpleNamespace

import pytest

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]      # the tests, the kit

from interfaces import handover_issue as fmt  # noqa: E402
from issue_stage import issue_intake as intake  # noqa: E402
from proposer import proposal_sender as sender  # noqa: E402
from shared import git_client  # noqa: E402
from shared.gh_client import GitHubError  # noqa: E402
from shared.git_client import GitFault  # noqa: E402
import plumbing  # noqa: E402
from intake_world import REPO, Intake  # noqa: E402
from test_handover import blob, refused  # noqa: E402



def test_too_large_is_refused_before_anything_is_sent():
    w = Intake()
    refused(lambda: w.post(w.ann, blob(48000 * 160)), "too large")
    assert not w.hub.nodes and not w.waited


def test_send_that_stopped_half_way_is_incomplete():
    for writes in (2, 7, 9):                           # lost while the comments are made, and while the data goes in
        w = Intake()
        w.hub.writes_left = writes
        refused(lambda: w.post(w.ann, blob(273000)), "connection")
        w.hub.down, w.hub.writes_left = False, None
        (number,) = list(w.hub.nodes)
        assert intake.load(w.admin, REPO, number)["kind"] == "incomplete", writes
        assert intake.intake_list(w.admin, REPO) == ([], [], []), writes      # no proposal: while it is open it is on none of the city's lists
        assert not any(fmt.has_image_data(text) for text in w.in_sight())
        intake.delete_issue(w.admin, REPO, number)


def test_a_number_that_is_none_is_no_refusal_once_the_issue_exists():
    # after the request that creates, nothing raises ValueError (which the entry tells as refused, nothing written)
    w = Intake()
    plain = w.ann.call
    w.ann.call = lambda path, token, method="GET", payload=None: (201, {"number": "1\n", "node_id": "N"}, {}) if method == "POST" and path.endswith(f"/repos/{REPO}/issues") else plain(path, token, method, payload)
    with pytest.raises(TypeError, match="number"):
        w.post(w.ann, blob(4000))


@pytest.mark.parametrize("broken, said", (({"writes_left": 0}, "connection"), ({"out_of_order": "/issues"}, "502")), ids=("the connection lost", "a server that failed"))
def test_no_answer_to_the_request_that_creates_is_githubs_failure_like_any_other(broken, said):
    w = Intake()
    vars(w.hub).update(broken)
    with pytest.raises(GitHubError, match=said):
        w.post(w.ann, blob(4000))


def test_a_token_github_does_not_know_creates_nothing():
    w = Intake()
    with pytest.raises(GitHubError, match="401"):
        w.post(w.client("not a token"), blob(4000))
    assert not w.hub.nodes


def test_the_rooms_of_a_proposal_bound_its_bundle_and_not_the_size_of_a_file_in_it(tmp_path):
    # Why the intake's two limits of a file (issue_publishable.MAX_IMAGE, MAX_DATA) stay: the room (handover_issue.bundle_room)
    # bounds the bytes of the bundle, which git compresses, so an image far above MAX_IMAGE (zeros, here) travels in a few KB
    # and the receiving side meets it as a file of that size. The commits are written as objects (no identity is read).
    from issue_stage import issue_publishable as publishable
    repo = plumbing.repository(tmp_path)
    commit = lambda parent, message: plumbing.commit(repo, plumbing.staged_tree(repo), [parent], f"{message}\n\nRights-Text: 2026-11-29\n".encode())   # noqa: E731
    (tmp_path / "a.txt").write_text("a\n")
    base = commit("", "base")
    plumbing.put(repo, "update-ref", "refs/heads/main", base)
    (tmp_path / "big.jpg").write_bytes(bytes(publishable.MAX_IMAGE + 2**20))
    plumbing.put(repo, "update-ref", "refs/heads/proposal", commit(base, "image"))
    cargo, _head = sender.make_bundle(str(tmp_path), "main", "proposal")
    assert len(cargo) < fmt.bundle_room(8192) and (tmp_path / "big.jpg").stat().st_size > publishable.MAX_IMAGE


def test_the_bundle_is_packed_from_the_ref_the_caller_names_when_there_is_no_branch(tmp_path):
    # an application asks whether a proposal fits before it makes the branch: the commit is held by another ref (written as objects: no identity is read)
    repo = plumbing.repository(tmp_path)
    (tmp_path / "a.txt").write_text("a\n")
    tree = plumbing.staged_tree(repo)
    base = plumbing.commit(repo, tree, message=b"base\n")
    plumbing.put(repo, "update-ref", "refs/heads/main", base)
    kept = plumbing.commit(repo, tree, [base], b"Update\n\nRights-Text: 2026-11-29\n")
    plumbing.put(repo, "update-ref", "refs/kept/proposal", kept)
    cargo, head = sender.make_bundle(str(tmp_path), "main", "proposal", "refs/kept/proposal")
    assert head == kept and f"{kept} refs/kept/proposal".encode() in cargo.split(b"\n\n", 1)[0].split(b"\n")      # a line of the bundle's header
    refused(lambda: sender.make_bundle(str(tmp_path), "main", "proposal"), "git")      # by default the branch is packed, and there is none


def _two_commits(tmp_path) -> tuple:
    """(the repository, its main's commit, a commit on it with the rights trailer), written as objects: no identity is read."""
    repo = plumbing.repository(tmp_path)
    (tmp_path / "a.txt").write_text("a\n")
    tree = plumbing.staged_tree(repo)
    base = plumbing.commit(repo, tree, message=b"base\n\nRights-Text: 2026-11-29\n")
    plumbing.put(repo, "update-ref", "refs/heads/main", base)
    return repo, base, plumbing.commit(repo, tree, [base], b"Update\n\nRights-Text: 2026-11-29\n")


def test_what_git_answers_about_the_commits_is_a_refusal_and_never_a_fault_of_git(tmp_path):
    repo, base, made = _two_commits(tmp_path)
    plumbing.put(repo, "update-ref", "refs/heads/nothing-new", base)
    plumbing.put(repo, "update-ref", "refs/heads/proposal", made)
    for name, start, word in (("no-such-branch", "main", "refs/heads/no-such-branch names no commit"), ("proposal", "no-such-base", "no-such-base names no commit"),
                              ("nothing-new", "main", "holds no commit that main lacks")):
        with pytest.raises(ValueError, match=word) as told:
            sender.make_bundle(str(tmp_path), start, name)
        assert not isinstance(told.value, GitFault), f"{name} on {start}: an answer of git's about the proposal is told as git not working"


@pytest.mark.parametrize("failing", ("rev-parse", "log", "rev-list", "bundle"))
def test_a_git_call_that_fails_while_the_bundle_is_made_is_a_fault_of_git_and_no_refusal(tmp_path, monkeypatch, failing):
    repo, _base, made = _two_commits(tmp_path)
    plumbing.put(repo, "update-ref", "refs/heads/proposal", made)
    real = git_client.git

    def git(clone, *args, check=True, **how):      # one command ends as git ends when it could not do its work (128, a sentence), every other runs
        if args[0] != failing:
            return real(clone, *args, check=check, **how)
        if check:
            raise ValueError(f"git {failing}: fatal: unable to read the object store")
        return SimpleNamespace(returncode=128, stdout="", stderr="fatal: unable to read the object store")
    monkeypatch.setattr(sender, "git", git)
    monkeypatch.setattr(git_client, "git", git)      # the trailer is read by git_client's own call
    with pytest.raises(GitFault, match="unable to read the object store"):
        sender.make_bundle(str(tmp_path), "main", "proposal")
    monkeypatch.undo()
    assert sender.make_bundle(str(tmp_path), "main", "proposal")[1] == made      # the same proposal is packed once git works


def test_a_commit_that_names_no_version_of_the_rights_text_is_not_sent(tmp_path):
    # the kit only bundles the proposer's own commit, so this is where an agreement that was never written down is caught;
    # the value is not compared with anything (the commits are written as objects: no identity is read)
    repo = plumbing.repository(tmp_path)
    (tmp_path / "a.txt").write_text("a\n")
    tree = plumbing.staged_tree(repo)
    base = plumbing.commit(repo, tree, message=b"base\n")
    plumbing.put(repo, "update-ref", "refs/heads/main", base)
    for name, message, sent in (("none", "Update\n\nBuilding: b1\n", False), ("prose", "Update\n\nRights-Text: 1\nand more words\n", False),
                                ("any value", "Update\n\nBuilding: b1\nRights-Text: whatever\n", True)):
        plumbing.put(repo, "update-ref", f"refs/heads/{name.replace(' ', '-')}", plumbing.commit(repo, tree, [base], message.encode()))
        if sent:
            assert sender.make_bundle(str(tmp_path), "main", name.replace(" ", "-"))[1]
        else:
            refused(lambda: sender.make_bundle(str(tmp_path), "main", name), "no `Rights-Text:` trailer")
