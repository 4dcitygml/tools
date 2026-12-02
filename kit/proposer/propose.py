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
from shared.gh_client import MAIL_WAIT, GitHub, GitHubBusy, GitHubError
from proposer import proposal_sender
from proposer import proposal_status
from proposer.proposal_sender import TooLarge, make_bundle, post, words

# The one place where the modules' own words become the names of interface A (a state has its name from the start: handover_run.stands).
STAGE_OF = {proposal_sender.CREATED: "waiting", proposal_sender.PART_IN: "data"}
assert {"bundle", *STAGE_OF.values()} == set(handover_app.STAGES)

# a proposal's text and reason, for trying things out
SAMPLE_BODY = """## Change (sample)

One value corrected.
"""
SAMPLE_REASON = "Seen on site; sample reason text."



def looked_for(gh: GitHub, asked: dict, head: str) -> "tuple[int | None, int | None]":
    """(the issue that holds the commit being sent, when it arrived; else the issue that holds the earlier send's commit, the one this
    send takes the place of). Only a send that follows an earlier one (`earlier`) looks. With the earlier send's receipt that issue is read
    by its number; without one the account's issues are searched, and the issue of `earlier` is found there too. CannotTell, with what
    GitHub said, when the look cannot find out: that is not "not found", and nothing is sent on it."""
    if not asked.get("earlier"):
        return None, None
    login = gh.rest("GET", "/user")["login"]            # the account is the step when this fails: it is an error of GitHub's, as for any request
    try:
        found, before = proposal_status.arrived(gh, asked["repository"], login, head, asked.get("earlier_time"), asked["earlier"], asked.get("earlier_receipt"))
    except GitHubBusy:      # GitHub asked for more waiting than the action allows: it ends here, and the caller says so
        raise
    except GitHubError as exc:
        raise proposal_status.CannotTell(str(exc)) from exc
    return found, before


def closing(gh: GitHub, asked: dict, before: "int | None" = None) -> dict:
    """What came of closing the earlier send's issue once the new one exists (`closed`, or `not_closed` with why and the issue's number in
    `earlier_receipt`): the issue of
    `earlier_receipt`, else the one the look found for `earlier` (`before`); nothing is closed without one. `closed` is said only
    when this call closed it. A failure to close is told and does not undo the send."""
    receipt = asked.get("earlier_receipt") or before
    if not receipt:
        return {}
    if not asked.get("earlier"):
        why = "the commit of the earlier send (`earlier`) was not named: it cannot be told that the issue is that send's"
    else:
        try:
            why = proposal_status.close_earlier(gh, asked["repository"], receipt, asked["earlier"], gh.rest("GET", "/user")["login"])
        except GitHubBusy:
            raise
        except (GitHubError, proposal_status.CannotTell) as exc:
            why = f"GitHub did not close it ({exc})"
    return {"earlier_receipt": receipt, "not_closed": why} if why else {"closed": receipt}


def run(message, gh: GitHub, say, sleep=time.sleep, wait: int = MAIL_WAIT) -> None:
    """Carry one request of an application to the proposer's side and give every reply to
    `say`, as data of interface A. Never raises for what a request or GitHub does: an
    answer of GitHub's that lacks what it must hold is an error reply too."""
    ident = message.get("id") if isinstance(message, dict) and isinstance(message.get("id"), str) else ""
    told: dict = {}

    def tell(kind: str, **fields) -> None:
        say(handover_app.reply(kind, id=ident, **fields))

    def progress(event: str, number: "int | None" = None, **facts) -> None:
        told.update(receipt=number) if number else None
        tell("progress", stage=STAGE_OF.get(event, event), receipt=number, **facts)
    try:
        asked = handover_app.request(message)
    except ValueError as exc:
        return tell("error", code=handover_app.INVALID, message=str(exc))
    try:
        if asked["op"] == "status":
            return tell("state", receipt=asked["receipt"], **proposal_status.status(gh, asked["repository"], asked["receipt"]))
        proposal = asked["proposal"]
        progress("bundle")
        cargo, head = make_bundle(proposal["clone"], proposal.get("base", handover_app.BASE), proposal["branch"])
        found, before = looked_for(gh, asked, head)
        if found:                                   # this very commit had arrived: nothing is sent a second time
            return tell("sent", receipt=found, commit=head, arrived=found)
        said = words(proposal["title"], proposal["text"], proposal["reason"], (proposal.get("tile", ""), proposal.get("building", "")))
        receipt = post(gh, asked["repository"], said, cargo, head, wait, sleep, progress)
        tell("sent", receipt=receipt, commit=head, **closing(gh, asked, before))
    except TooLarge as exc:                         # before anything is written: how large, and how much fits
        tell("error", code=handover_app.REFUSED, message=str(exc), size=exc.size, limit=exc.limit)
    except proposal_status.CannotTell as exc:       # before anything is written: not "not found", so no send on a guess
        tell("error", code=handover_app.UNKNOWN, receipt=asked.get("earlier_receipt"),
             message=f"It could not be found out whether the earlier send arrived ({exc}). Nothing was sent now. Look at the city repository's issues, "
                     "or send it again anyway.")
    except proposal_sender.Unsure as exc:           # no receipt, and yet not "nothing was sent"
        tell("error", code=handover_app.UNKNOWN, message=str(exc))
    except ValueError as exc:
        tell("error", code=handover_app.UNKNOWN if "receipt" in told else handover_app.REFUSED, message=str(exc), receipt=told.get("receipt"))
    except GitHubError as exc:
        tell("error", code=handover_app.UNKNOWN if "receipt" in told else handover_app.GITHUB, message=str(exc), receipt=told.get("receipt"),
             status=exc.status or None)
    except (LookupError, TypeError, AttributeError) as exc:      # GitHub said "done" and the answer lacks what it must hold
        # asking creates nothing; of a send nobody can say what was created: the creating request itself may be the one
        tell("error", code=handover_app.GITHUB if asked["op"] == "status" else handover_app.UNKNOWN, receipt=told.get("receipt"),
             message=f"an answer of GitHub's did not hold what it must ({type(exc).__name__}: {exc})")


def mine(gh: GitHub, repo: str, login: str, copies: "list | None" = None) -> dict:
    """An account's proposals and its other issues in a city repository (proposal_status.mine),
    each proposal's state in the names of interface A (`status`) with what comes next (`next`).
    With `copies` (what the application kept of its sends) the rows say their copy and the copies without a row are listed
    as "unsent" (proposal_status.with_copies). GitHubError when GitHub cannot be asked."""
    found = proposal_status.mine(gh, repo, login)
    return found if copies is None else proposal_status.with_copies(found, copies)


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
