#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Issue stage, the repository's side: what the workflow does, as one script it calls.

When an issue's or a pull request's text, or a comment in the conversation of either,
is written with image data in it, the workflow reads it again and, if the data is still
in sight, takes it out of sight ("received"). A proposal sent with the tool is out of
sight already by then; what is left is a send whose second edit did not arrive, and
what was posted without the tool. A pull request is guarded as an issue is (v3): its
conversation is locked to the city's people when it is opened
(pull_request_lock.py), and what they write there is kept out of sight all the same.

The events (intake.yml): `issues` (an issue's text), `pull_request_target` (a pull
request's text) and `issue_comment` (a comment on either; GitHub names a pull
request's conversation an issue and marks it with `pull_request`). To GitHub's API a
pull request is an issue, so its text and comments are read and rewritten at the
issues' paths. Reviews and comments on a pull request's lines are other events, which
the workflow does not take.

The event is read as data from GITHUB_EVENT_PATH; nothing of it is executed and nothing
of a pull request's head is read. No labels are written and nothing is closed: what an
issue is follows from its text, its comments and its pull request.
"""
from __future__ import annotations

import json
import os

import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))      # the kit's folder, when this file is run by itself

from shared.gh_client import GitHub, GitHubError
from interfaces.handover_issue import has_image_data, rewritten
from interfaces.handover_pull_request import closing


def target(repo: str, event: dict) -> "str | None":
    """The text an event may have brought into sight, as its API path; None when there is
    none. Pure: no network. A comment counts only as `issue_comment` brings it (with an
    issue); an issue's or a pull request's own text, when the event brings no comment."""
    comment, issue = event.get("comment"), event.get("issue")
    item = issue if comment else issue or event.get("pull_request")
    if not item or not has_image_data((comment or item).get("body") or ""):
        return None
    return f"/repos/{repo}/issues/comments/{comment['id']}" if comment else f"/repos/{repo}/issues/{item['number']}"


def kept(text: str, pull: bool) -> str:
    """What stands in a text once its data is out of sight: a pull request's text keeps its
    closing line when it begins with one (which ties it to the issue), and the rest goes as
    any text does (`rewritten`)."""
    split = closing(text) if pull else None
    return split[0] + rewritten(split[1]) if split else rewritten(text)


def run(event: dict, repo: str, gh: GitHub) -> "str | None":
    """Take out of sight what an event left in sight: returns the path rewritten, or None."""
    path = target(repo, event)
    try:
        now = gh.rest("GET", path)["body"] if path else ""
    except GitHubError as exc:
        if exc.status not in (404, 410):                   # not found; gone (GitHub's answer for a deleted issue)
            raise                                          # GitHub failed or refused: the data may be in sight, the job fails
        return None                                        # deleted in the meantime
    if not has_image_data(now):
        return None                                        # nothing came, or the sender took it out of sight itself
    pull = not (event.get("comment") or event.get("issue"))           # the event brought a pull request's own text
    gh.rest("PATCH", path, {"body": kept(now, pull)})
    return path


def main() -> None:
    with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as fh:
        event = json.load(fh)
    print("rewritten:", run(event, os.environ["GITHUB_REPOSITORY"], GitHub(os.environ["GH_TOKEN"], pause=0)))


if __name__ == "__main__":
    main()
