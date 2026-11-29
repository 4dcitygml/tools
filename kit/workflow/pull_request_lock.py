#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The pull request stage, the repository's side: when a pull request is opened, whoever
opened it, its conversation is locked to the city's people (GitHub's lock: those who may
write still comment and review). The talk with a proposer is on the proposal's issue,
where image data is kept out of sight; a pull request is the city's fair copy.

The workflow (intake.yml) calls this on `pull_request_target` `opened`, with a token that
may write pull requests (`pull-requests: write`). Of the event only the pull request's
number is read; nothing of its head is read or run. A pull request that is locked already
is left as it is.
"""
from __future__ import annotations

import json
import os

import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))      # the kit's folder, when this file is run by itself

from shared.gh_client import GitHub


def run(event: dict, repo: str, gh: GitHub) -> "str | None":
    """Lock the pull request the event names: returns the path written, or None when it was
    locked already. GitHub's answer is asked, not the event's, which a re-run replays."""
    path = f"/repos/{repo}/issues/{int(event['pull_request']['number'])}"
    if gh.rest("GET", path).get("locked"):
        return None
    gh.rest("PUT", f"{path}/lock", {})                  # no reason given; `{}` gives the request the length GitHub asks of a PUT
    return f"{path}/lock"


def main() -> None:
    with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as fh:
        event = json.load(fh)
    print("locked:", run(event, os.environ["GITHUB_REPOSITORY"], GitHub(os.environ["GH_TOKEN"], pause=0)))


if __name__ == "__main__":
    main()
