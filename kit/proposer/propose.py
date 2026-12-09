#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Proposals through issues, the proposer's side: the kit's command line.

    echo '{"op": "send", "id": "r1", "repository": "owner/name", "proposal": {...}}' | GH_TOKEN=... python3 proposer/propose.py
    echo '{"op": "status", "id": "r2", "repository": "owner/name", "receipt": 12}'   | GH_TOKEN=... python3 proposer/propose.py

One request on standard input, replies as JSON lines on standard output. What a request
and a reply hold is laid down in handover_app.py (interface A); this file only carries
them, and `run` takes and gives the same data without a command line. Nothing of the
city's side is needed: the proposer's side is this file, proposal_sender.py,
proposal_status.py, the handovers it reads, gh_client.py and git_client.py. Every
string written to GitHub is neutral English.
"""
from __future__ import annotations

import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))      # the kit's folder, when this file is run by itself

from interfaces import handover_app
from shared.gh_client import MAIL_WAIT, GitHub, GitHubError
from shared.git_client import GitFault
from proposer import proposal_status
from proposer.proposal_sender import build, make_bundle, post, words

# a proposal's text and reason, for trying things out
SAMPLE_BODY = """## Change (sample)

One value corrected.
"""
SAMPLE_REASON = "Seen on site; sample reason text."


def _packed(proposal: dict, ref: "str | None" = None) -> tuple:
    """(the proposer's words, the bundle, the commit's id) of a prepared proposal; `ref` as make_bundle takes it."""
    said = words(proposal["title"], proposal["text"], proposal["reason"], (proposal.get("tile", ""), proposal.get("building", "")))
    return (said, *make_bundle(proposal["clone"], proposal.get("base", handover_app.BASE), proposal["branch"], ref))


def _refused(exc: ValueError) -> dict:
    """What an error reply says of a refusal; of a proposal too large (TooLarge), also how large it is and how much fits."""
    return {"code": handover_app.REFUSED, "message": str(exc), "size": getattr(exc, "size", None), "limit": getattr(exc, "limit", None)}


def refusal(proposal: dict, ref: "str | None" = None) -> "dict | None":
    """The error reply a send of this prepared proposal (interface A) would get from the kit itself, or None when the kit
    refuses nothing: the commit is packed and laid out as a send does it, and GitHub is not asked. For an application that
    tells a refusal (too large, with `size` and `limit`) before it hands the send over; `ref` as make_bundle takes it.
    GitFault when git itself did not work: nothing is known of the proposal then, and that is no answer."""
    try:
        build(*_packed(proposal, ref))
    except GitFault:
        raise
    except ValueError as exc:
        return handover_app.reply("error", id="", **_refused(exc))
    return None


def run(message, gh: GitHub, say, sleep=time.sleep, wait: int = MAIL_WAIT) -> None:
    """Carry one request of an application to the proposer's side and give every reply to
    `say`, as data of interface A. Never raises for what a request or GitHub does: an
    answer of GitHub's that lacks what it must hold is an error reply too.

    A send is one act that can be repeated, "make GitHub hold this commit's proposal": pack the commit, ask GitHub whether
    the account's open issues hold its proposal (then nothing is sent), send it from the beginning, close what it replaces,
    and ask once more: "sent" is said only of a proposal that is open and whole after the close. Nothing of a send is kept or
    taken up again; a send that was cut, wherever (the close too), is an error of GitHub's and is this same act once more."""
    ident = message.get("id") if isinstance(message, dict) and isinstance(message.get("id"), str) else ""

    def tell(kind: str, **fields) -> None:
        say(handover_app.reply(kind, id=ident, **fields))

    try:
        asked = handover_app.request(message)
    except ValueError as exc:
        return tell("error", code=handover_app.INVALID, message=str(exc))
    try:
        if asked["op"] == "status":
            return tell("state", receipt=asked["receipt"], **proposal_status.status(gh, asked["repository"], asked["receipt"]))
        proposal, repo = asked["proposal"], asked["repository"]
        said, cargo, head = _packed(proposal)
        login = gh.rest("GET", "/user")["login"]
        receipt = proposal_status.arrived(gh, repo, login, head) or post(gh, repo, said, cargo, head, wait, sleep)      # GitHub lacks it: sent from the beginning
        try:                                        # the last steps, whether the proposal was sent now or was there already
            proposal_status.close_replaced(gh, repo, login, receipt, said["about"])
            receipt = proposal_status.arrived(gh, repo, login, head)      # asked again: another send of the account may have closed it while it was filled
        except ValueError as exc:                   # no refusal once the proposal is written: the act is repeated
            raise GitHubError(0, f"the send could not be ended ({exc})") from exc
        if receipt is None:
            raise GitHubError(0, "the proposal's issue was closed while it was sent")
        tell("sent", receipt=receipt, commit=head)
    except GitFault as exc:                         # git itself did not work: no finding on the proposal, the act is repeated
        tell("error", code=handover_app.GITHUB, message=str(exc))
    except ValueError as exc:                       # always before anything is written (post raises none once the issue exists)
        tell("error", **_refused(exc))
    except GitHubError as exc:
        tell("error", code=handover_app.GITHUB, message=str(exc), status=exc.status or None)
    except (LookupError, TypeError, AttributeError) as exc:      # GitHub said "done" and the answer lacks what it must hold
        tell("error", code=handover_app.GITHUB, message=f"an answer of GitHub's did not hold what it must ({type(exc).__name__}: {exc})")


def mine(gh: GitHub, repo: str, login: str) -> dict:
    """An account's proposals and its other issues in a city repository (proposal_status.mine),
    each proposal's state in the names of interface A (`status`) with what comes next (`next`).
    GitHubError when GitHub cannot be asked."""
    return proposal_status.mine(gh, repo, login)


def main() -> None:
    if not os.environ.get("GH_TOKEN"):
        sys.exit("GH_TOKEN is not set")
    try:
        message = json.load(sys.stdin)
    except ValueError:
        message = None
    run(message, GitHub(os.environ["GH_TOKEN"]), lambda reply: print(json.dumps(reply), flush=True))


if __name__ == "__main__":
    main()
