# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Tests of the proposer's side against the in-memory GitHub: what is refused before
anything is sent, and what a send leaves that stopped half way.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]      # the tests, the kit

from interfaces import handover_issue as fmt  # noqa: E402
from issue_stage import issue_intake as intake  # noqa: E402
from proposer import proposal_sender as sender  # noqa: E402
from shared.gh_client import GitHubError  # noqa: E402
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
        assert w.numbers() == [number] and not any(fmt.has_image_data(text) for text in w.in_sight())
        intake.delete_issue(w.admin, REPO, number)


def test_the_issue_is_told_as_soon_as_it_exists():
    for writes in (1, 3, 7):                           # lost at the first comment, at a later one, while the data goes in
        w = Intake()
        w.hub.writes_left = writes
        told: list = []
        refused(lambda: w.post(w.ann, blob(273000), say=lambda event, **facts: told.append((event, facts["number"]))), "connection")
        (number,) = list(w.hub.nodes)
        assert told[0] == (sender.CREATED, number), (writes, told)      # whatever failed after it: the caller knows what exists


def test_no_answer_to_the_request_that_creates_is_not_a_refusal():
    for broken in ({"writes_left": 0}, {"out_of_order": "/issues"}):   # the connection lost; a server that failed
        w = Intake()
        vars(w.hub).update(broken)
        with pytest.raises(sender.Unsure, match="it may exist all the same"):
            w.post(w.ann, blob(4000))
    w = Intake()
    with pytest.raises(GitHubError, match="401") as told:               # GitHub said no: nothing was created
        w.post(w.client("not a token"), blob(4000))
    assert not isinstance(told.value, sender.Unsure) and not w.hub.nodes


def test_the_rooms_of_a_proposal_bound_its_bundle_and_not_the_size_of_a_file_in_it(tmp_path):
    # Why the intake's two limits of a file (issue_publishable.MAX_IMAGE, MAX_DATA) stay: the room (handover_issue.bundle_room)
    # bounds the bytes of the bundle, which git compresses, so an image far above MAX_IMAGE (zeros, here) travels in a few KB
    # and the receiving side meets it as a file of that size. The commits are written as objects (no identity is read).
    from issue_stage import issue_publishable as publishable
    from plumbing import write_commit
    from shared.git_client import git
    git(str(tmp_path), "init", "-q", "-b", "main")

    def commit(parent: str, message: str) -> str:
        git(str(tmp_path), "add", ".")
        tree = git(str(tmp_path), "write-tree").stdout.strip()
        raw = f"tree {tree}\n" + (f"parent {parent}\n" if parent else "") + "author t <t@example.invalid> 0 +0000\ncommitter t <t@example.invalid> 0 +0000\n\n" + message + "\n\nRights-Text: 2026-11-29\n"
        return write_commit(str(tmp_path), raw.encode())
    (tmp_path / "a.txt").write_text("a\n")
    base = commit("", "base")
    git(str(tmp_path), "update-ref", "refs/heads/main", base)
    (tmp_path / "big.jpg").write_bytes(bytes(publishable.MAX_IMAGE + 2**20))
    git(str(tmp_path), "update-ref", "refs/heads/proposal", commit(base, "image"))
    cargo, _head = sender.make_bundle(str(tmp_path), "main", "proposal")
    assert len(cargo) < fmt.bundle_room(8192) and (tmp_path / "big.jpg").stat().st_size > publishable.MAX_IMAGE


def test_a_commit_that_names_no_version_of_the_rights_text_is_not_sent(tmp_path):
    # the kit only bundles the proposer's own commit, so this is where an agreement that was never written down is caught;
    # the value is not compared with anything (the commits are written as objects: no identity is read)
    from plumbing import write_commit
    from shared.git_client import git
    git(str(tmp_path), "init", "-q", "-b", "main")
    (tmp_path / "a.txt").write_text("a\n")
    git(str(tmp_path), "add", ".")
    tree = git(str(tmp_path), "write-tree").stdout.strip()
    who = "author t <t@example.invalid> 0 +0000\ncommitter t <t@example.invalid> 0 +0000\n"
    base = write_commit(str(tmp_path), f"tree {tree}\n{who}\nbase\n".encode())
    git(str(tmp_path), "update-ref", "refs/heads/main", base)
    for name, message, sent in (("none", "Update\n\nBuilding: b1\n", False), ("prose", "Update\n\nRights-Text: 1\nand more words\n", False),
                                ("any value", "Update\n\nBuilding: b1\nRights-Text: whatever\n", True)):
        git(str(tmp_path), "update-ref", f"refs/heads/{name.replace(' ', '-')}", write_commit(str(tmp_path), f"tree {tree}\nparent {base}\n{who}\n{message}".encode()))
        if sent:
            assert sender.make_bundle(str(tmp_path), "main", name.replace(" ", "-"))[1]
        else:
            refused(lambda: sender.make_bundle(str(tmp_path), "main", name), "no `Rights-Text:` trailer")
