#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Proposals through issues, the city's side: the intake's command line.

    GH_TOKEN=... REPO=owner/name python3 issue_stage/city_intake.py list
    GH_TOKEN=... REPO=owner/name python3 issue_stage/city_intake.py show    <number> --out out --clone <intake's clone>
    GH_TOKEN=... REPO=owner/name python3 issue_stage/city_intake.py publish <number> --reviewed <commit id> --clone <intake's clone> [--needed 3]
    GH_TOKEN=... REPO=owner/name python3 issue_stage/city_intake.py merge   <number> --clone <intake's clone>
    GH_TOKEN=... REPO=owner/name python3 issue_stage/city_intake.py return  <number> --reason quality
    GH_TOKEN=... REPO=owner/name python3 issue_stage/city_intake.py close   <number>
    GH_TOKEN=... REPO=owner/name python3 issue_stage/city_intake.py delete  <number> [--reason personal-data]
    GH_TOKEN=... REPO=owner/name python3 issue_stage/city_intake.py delete-comment <id>

Two stages, and what is handed from one to the next:

    proposer's side --(handover_issue.py)--> issue stage --(handover_pull_request.py)--> pull request stage

    propose.py, proposal_sender.py   the proposer's side: the bundle, the issue
    issue_out_of_sight.py   the repository's workflow: nothing with image data stays in sight
    pull_request_lock.py    the repository's workflow: a pull request's conversation is the city's staff's
    issue_run.py            the repository's workflow: the run that judges a proposal on its issue
    issue_intake.py         the city's staff on GitHub: read back, OK, publish, merge, return, close, delete
    issue_showing.py        the city's staff: lines and files for a person
    issue_screen.py         the city's staff: the screen's list, one proposal and the actions (the command line uses the actions)
    issue_receiving.py      the machine's part: take the bundle in, gather what the proposal brings
    issue_publishable.py    the machine's part: may this commit stand in the repository for ever?
    (pull request stage)    the fair copy: one check, then the merge; nothing of it is here

The gate is the run on the issue: `list` and `show` say how it stands for each proposal,
and `publish` and `merge` refuse a commit it has not passed, and every closed issue.
The judging on this computer stays, for a look before the run has finished and for a
short way to a defect: `show` puts it under a line of its own, and what it refuses
gets no OK either, but it passes nothing by itself.

This entry starts things, hands one module what another found, and prints what it is
given. An entry outside the kit may start it with the city's checks (`main(checks=...)`,
in the form issue_receiving.CHECKS lays down): then `show` and `publish` have them judge
the commit too. Started by itself, it judges with the kit's own checks only; `show` and
`publish` say in their first line which of the two it is. The same entry hands in the
reader of the city's declaration (`main(reviewers=...)`, issue_receiving.REVIEWERS):
started by itself, `publish` and `merge` ask for the intake's default number of people
(`publish` also takes `--needed`). The intake's clone is a clone of the city repository
whose `origin` the publisher may push to. Every string written to GitHub is neutral
English, and each is fixed: none takes words that one of the city's staff types.
"""
from __future__ import annotations

import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))      # the kit's folder, when this file is run by itself

from issue_stage import issue_receiving, issue_screen
from shared.gh_client import GitHub, GitHubError
from interfaces.handover_reply import REASONS
from issue_stage.issue_intake import delete_issue, intake_list, load
from issue_stage.issue_showing import list_lines, show_lines

IN_USE = "the city's checks: in use on this computer, for the intake's own look; the gate is the run on the issue"
NOT_IN_USE = ("the city's checks: not in use on this computer (the intake was started without them); only the kit's own checks "
              "judge the commit here; the gate is the run on the issue")
JUDGING = "the city's checks are judging the commit (about half a minute on a tile of 70 MB) ..."


# ---- command line: one function a command ------------------------------------------
def _list(_args, gh, repo, say, _sleep) -> None:
    skipped: list = []
    for line in list_lines(*intake_list(gh, repo, skipped=skipped), skipped):
        say(line)


def _judging(checks, say):
    """The city's checks as they were handed in, saying first that they run: they take their time."""
    def judge(*handed):
        say(JUDGING)
        return checks(*handed)
    return judge if checks else None


def _show(args, gh, repo, say, _sleep) -> None:
    say(IN_USE if args.checks else NOT_IN_USE)
    got = load(gh, repo, args.number)
    oks = got["ok"].get(got["head"], [])
    report = (issue_receiving.report(args.clone, got, _judging(args.checks, say))
              if args.clone and got["cargo"] is not None else None)         # a proposal: it has a cargo
    for line in show_lines(got, oks, args.out, report):
        say(line)


def _do(action: str):
    """The command for one of the actions the screen has too (issue_screen.act): what is said of it, and a line for its writer."""
    def command(args, gh, repo, say, _sleep) -> None:
        if action == "ok":
            say(IN_USE if args.checks else NOT_IN_USE)
        done = issue_screen.act(gh, repo, getattr(args, "clone", ""), args.number, action, reviewed=getattr(args, "reviewed", ""), reasons=getattr(args, "reason", None) or (),
                                needed=getattr(args, "needed", None), checks=_judging(args.checks, say), reviewers=args.reviewers)
        for line in (done["text"], done["note"]):
            if line:
                say(line)
    return command


def _delete(args, gh, repo, say, sleep) -> None:
    delete_issue(gh, repo, args.number, args.reason, sleep=sleep)
    say(f"issue #{args.number} deleted for good")


def _delete_comment(args, gh, repo, say, _sleep) -> None:
    gh.rest("DELETE", f"/repos/{repo}/issues/comments/{args.id}")
    say(f"comment {args.id} deleted")


def _arguments(argv) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    def command(name: str, run):
        parser = sub.add_parser(name)
        parser.set_defaults(run=run)
        return parser
    command("list", _list)
    p = command("show", _show)
    p.add_argument("number", type=int)
    p.add_argument("--out", default="out")
    p.add_argument("--clone", help="the intake's clone: also receive the bundle and check the commit")
    p = command("publish", _do("ok"))
    p.add_argument("number", type=int)
    p.add_argument("--reviewed", required=True, help="the commit id that `show` printed")
    p.add_argument("--clone", required=True, help="the intake's clone of the city repository")
    p.add_argument("--needed", type=int, help="ask for more people's OK than the city's declaration does (never fewer; "
                                              "without it, as many as the city declares when the entry reads its "
                                              "declaration, or the intake's default)")
    p = command("merge", _do("merge"))
    p.add_argument("number", type=int)
    p.add_argument("--clone", required=True, help="the intake's clone: the city's declaration on main says how many must have looked")
    command("close", _do("close")).add_argument("number", type=int)
    p = command("return", _do("return"))
    p.add_argument("number", type=int)
    p.add_argument("--reason", required=True, nargs="+", choices=sorted(REASONS), help="one or more")
    p = command("delete", _delete)
    p.add_argument("number", type=int)
    p.add_argument("--reason", choices=sorted(REASONS), help="tell the proposer first, then wait, then delete")
    command("delete-comment", _delete_comment).add_argument("id", type=int)
    return ap.parse_args(argv)


def main(argv=None, gh: "GitHub | None" = None, repo: "str | None" = None, say=print, sleep=time.sleep, checks=None,
         reviewers=None) -> None:
    """The command line. `gh`, `repo`, `say` and `sleep` are given by tests; otherwise the
    environment's GH_TOKEN and REPO, print and the clock. `checks` are the city's checks
    (issue_receiving.CHECKS) and `reviewers` the reader of how many people the city's
    declaration asks for (issue_receiving.REVIEWERS), handed in by an entry that has them;
    None: the kit's own checks only, and the intake's default number."""
    args = _arguments(argv)
    args.checks, args.reviewers = checks, reviewers
    for name in () if gh else ("GH_TOKEN", "REPO"):
        if not os.environ.get(name):
            sys.exit(f"{name} is not set")
    try:
        args.run(args, gh or GitHub(os.environ["GH_TOKEN"]), repo or os.environ["REPO"], say, sleep)
    except (GitHubError, ValueError) as exc:      # a sentence may quote a sender's file (a path, a part's kind) or what git said
        sys.exit(issue_screen.told(exc))


if __name__ == "__main__":
    main()
