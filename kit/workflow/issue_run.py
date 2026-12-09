#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Issue stage, the repository's side: the workflow run that judges a proposal on its issue.

When the last part of a proposal's data is in, a run of the city's repository
(proposal-checks.yml) takes the proposer's commit out of the issue, judges it beside the
city's main and writes what it found on the issue, as handover_run.py lays down: one new
comment a run, and an issue whose proposal has a defect is closed as not planned. Three
commands, one a step:

    read    (a token that reads) the issue is read back in the proposer's own versions; a
            complete proposal is kept for the next step, anything else ends the run quietly;
            an issue that costs too much to read and is known, from what was read of it, to be
            a whole proposal is kept as that with its commit, and the judging ends on it, so that
            the result says that the run could not finish; for any other such issue the step ends
            with the error of the reading
    judge   (no token) the bundle is taken in beside a clone of the runner's checkout of the
            city's main, and the checks judge its commit on the commit of main that is checked
            out (the one `read` named); nothing is fetched and nothing is pushed anywhere
    write   (another job, a token that writes issues) what the judging found is written on
            the issue, and the issue is closed when a row refuses; nothing is written on an
            issue that was closed or got its pull request while the run judged

The proposer's commit is data. Nothing of it is run: git reads it with hooks off and with
no configuration but git's own, its files are written from git's objects into a folder only for the checks to read (nothing is checked out), and
the checks run from the pinned tools.

This folder reads interfaces/ and shared/ only. What the issue stage does for the run is
handed in by an entry outside the kit (the tools' scripts/intake.py: `run read`, `run judge`):

    load(gh, repo, number, decisions=False)
                                   the issue read back (issue_intake.load); of what it gives,
                                   TAKES and "kind", "pulls", "abandoned" are read
    received(clone, got, checks, base)
                                   the bundle taken in beside `clone` and judged on `base`, the
                                   commit of the city's main the run works on, as a context that
                                   gives (repository, found) (issue_receiving.received); of
                                   `found`, "problems" and "checked" are read
    refused                        what a ValueError of `received` begins with when the bundle
                                   itself is refused (issue_receiving.REFUSED)
    checks                         the city's checks (issue_receiving.CHECKS)

`write` needs none of them: the job that writes fetches the kit alone.
"""
from __future__ import annotations

import base64
import contextlib
import json
import os
import tempfile

import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))      # the kit's folder, when this file is run by itself

from interfaces import handover_pull_request, handover_run
from interfaces.handover_issue import MARK_RE, PLACEHOLDER, PROPOSAL, TEXT_LIMIT, has_image_data
from shared.gh_client import GitHub, GitHubError
from shared.git_client import git

# The row under which the kit's own refusals stand in a result, beside the rows of the city's checks: what a proposal
# may hold at all (one commit of the account that sent it, data files only, nothing besides a picture in an image).
OWN_ROW = "The proposal itself"
TAKES = ("number", "author", "author_id", "head", "words", "cargo")      # what is kept of the issue's record for the judging
KEPT = "proposal.json"       # the proposal between the steps `read` and `judge`, in the runner's temporary folder
UNREAD = "unread"            # in KEPT, in place of a proposal: why the issue was not read (it costs too much); `judge` ends on it
# What `write` asks of the issue right before it writes: its state, and the pull requests tied to it (a page of them; handover_pull_request.ours reads on).
NOW_Q = ("query($owner:String!,$name:String!,$num:Int!," + handover_pull_request.TIED_FROM + "){repository(owner:$owner,name:$name){issue(number:$num){state "
         + handover_pull_request.TIED + "}}}")
CROSSES = 100000             # characters of rows that cross to the job that writes: it takes them as one environment variable (Linux: 128 KB)
# git, while it reads a proposer's commit: no hook, and no configuration of the runner's (a filter or a template named there)
GIT_READS = {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_COUNT": "1",
             "GIT_CONFIG_KEY_0": "core.hooksPath", "GIT_CONFIG_VALUE_0": os.devnull}


# ---- read: is there a complete proposal? --------------------------------------
def may_be(event: dict) -> bool:
    """Whether the issue of an event may hold a proposal, asked of the event alone, before
    anything is read from GitHub: its text holds the proposal's mark (the data is going in)
    or ends as a text whose data is out of sight."""
    body = (event.get("issue") or {}).get("body") or ""
    return bool(MARK_RE.search(body)) or body.rstrip().endswith(PLACEHOLDER)


def proposal(event: dict, repo: str, gh: GitHub, load) -> "dict | None":
    """The proposal to judge, as `load` reads the issue back; None when there is nothing to
    judge: no proposal, one whose parts are not all in yet (the event of its last part
    starts another run), one that is taken up or closed already, an issue that is gone.
    The limits of a proposal (its mark, the number and size of its texts) are those of
    handover_issue.parse, which says what a proposal is."""
    if not may_be(event):
        return None
    try:
        got = load(gh, repo, int(event["issue"]["number"]), decisions=False)      # the run needs nobody's OK, and its token may not ask who is of the city
    except GitHubError as exc:
        if exc.status not in (404, 410):
            raise
        return None
    return got if got["kind"] == PROPOSAL and not got["pulls"] and not got["abandoned"] else None


def named(event: dict, repo: str, gh: GitHub, load) -> tuple:
    """(the commit to judge, what is kept of it for `judge`); ("", "") when there is nothing to judge. An issue that costs too much to
    read (a ValueError of `load` that names the commit of the whole proposal it is known to be: its `head`) is no proposal to judge and not nothing: the
    commit is named, and what is kept says why it was not read (UNREAD). `taken` ends the judging on that, and `write`, handed no
    rows, writes for the commit that the run could not finish; nothing is closed."""
    try:
        got = proposal(event, repo, gh, load)
    except ValueError as exc:
        if not getattr(exc, "head", ""):
            raise
        return exc.head, json.dumps({UNREAD: str(exc)})
    return (got["head"], kept(got)) if got else ("", "")


def kept(got: dict) -> str:
    """A proposal as it is kept between two steps of the job: TAKES of it, as text."""
    return json.dumps({**{name: got[name] for name in TAKES}, "cargo": base64.b64encode(got["cargo"]).decode("ascii")})


def taken(text: str) -> dict:
    got = json.loads(text)
    if UNREAD in got:
        raise ValueError(got[UNREAD])
    return {**got, "cargo": base64.b64decode(got["cargo"])}


# ---- judge: beside the city's main, with nothing pushed ------------------------
@contextlib.contextmanager
def cloned(city: str):
    """A clone of the runner's checkout of the city's main, for the time the judging takes:
    its `origin` is that checkout, a folder of the runner, so nothing here can reach GitHub.
    It holds the commit that is checked out there and what that commit builds on, also when
    the checkout was made by commit id and has no branch."""
    with tempfile.TemporaryDirectory() as tmp:
        git(tmp, "clone", "-q", "--no-checkout", os.path.abspath(city), os.path.join(tmp, "city"))
        yield os.path.join(tmp, "city")


def judge(got: dict, clone: str, received, refused: str, checks, base: str) -> list:
    """What the checks say of a proposal's commit, judged on `base` (the commit of the
    city's main the run works on, which `clone` holds), as handover_run.comment takes it:
    [(row, whether it refuses, its findings)]. The kit's own refusals are one row
    (OWN_ROW); the city's checks judge only a commit the kit does not refuse, and then
    the rows are theirs. ValueError when the judging could not be done (the city's
    declaration, the checks, git): that is no refusal."""
    try:
        with received(clone, got, checks, base) as (_repository, found):
            if found["checked"] is not None:
                return list(found["checked"])
            return [(OWN_ROW, True, list(found["problems"]))] if found["problems"] else []
    except ValueError as exc:
        if not str(exc).startswith(refused):
            raise
        return [(OWN_ROW, True, [str(exc)[len(refused):]])]


def _cut(findings: list, keep: int) -> list:
    """The first `keep` lines of findings, the last of them (one of the `keep`) the statement of the cut: `(and n more)`, as a result
    says it, with the number of findings that are left out. All of them when they are no more than `keep`."""
    return findings if len(findings) <= keep else [*findings[:max(keep - 1, 0)], handover_run.MORE.format(more=len(findings) - max(keep - 1, 0))]


def crossing(found: list) -> str:
    """The rows as they cross to the job that writes: one line of JSON. Rows too long to cross are cut, never dropped and never an
    error: first each finding to the length a result shows of it, then each row's findings to the number a result shows (and fewer
    until it fits), the cut told as `(and n more)`; the verdict of every row stays (a result that cannot cross is an `error`, and
    an error never closes a proposal that has a defect)."""
    text = json.dumps(found)
    for keep in (None, handover_run.MAX_LINES, 5, 1, 0):       # each time from the findings as they were: the number of the cut is true
        if len(text) <= CROSSES:
            break
        text = json.dumps([(str(row)[:handover_run.LINE], refuses, _cut([line[:handover_run.LINE] for line in findings], len(findings) if keep is None else keep))
                           for row, refuses, findings in found])
    if len(text) > CROSSES:                                   # every verdict is kept with the name of its row, which is the city's own: no cut reaches here
        raise ValueError(f"the findings are too many to hand on ({len(text)} characters)")
    return text


# ---- write: the job that holds the token ---------------------------------------
def rows(crossed: str) -> "list | None":
    """What crossed from the judging job, read as data: the rows, or None when nothing
    crossed (the judging did not finish). ValueError for anything that is not rows."""
    if not crossed:
        return None
    found = json.loads(crossed)
    if not (isinstance(found, list) and all(
            isinstance(row, list) and len(row) == 3 and isinstance(row[0], str) and isinstance(row[1], bool)
            and isinstance(row[2], list) and all(isinstance(line, str) for line in row[2]) for row in found)):
        raise ValueError("what crossed from the judging job is not rows of findings")
    return [tuple(row) for row in found]


def _of_a_proposal(text: str) -> bool:
    """Whether a text would be taken for a part of a proposal: image data, or the proposal's mark."""
    return has_image_data(text) or bool(MARK_RE.search(text))


def write(gh: GitHub, repo: str, number: int, head: str, base: str, crossed: str) -> "str | None":
    """Write the result on the issue, as a new comment, and close the issue as not planned
    when it says so; returns the outcome written. The text is made here, of the commit ids
    and the rows that crossed, and read back with the interface's reader before it is
    written. Rows that are none give the result of a run that could not finish, and a
    ValueError after it is written; ids that are none give a ValueError and nothing written.
    The issue's state and the pull requests tied to it are asked right before the writing,
    not taken from the event that started the run: on an issue that is closed by now (taken
    in, closed by its proposer or by the city meanwhile) or has a pull request made for it
    (handover_pull_request.ours: it is taken up, and what counts from then on is the pull
    request's own check) nothing is written and nothing is closed, as a run that started
    now would find nothing to judge; None then."""
    try:
        text, wrong = handover_run.comment(head, base, rows(crossed), _of_a_proposal), None
    except (ValueError, RecursionError) as exc:
        text, wrong = handover_run.comment(head, base, None, _of_a_proposal), exc
    got = handover_run.read(text)
    if not got or got["why"] or (got["head"], got["base"]) != (head, base) or len(text) > TEXT_LIMIT or has_image_data(text):
        raise ValueError("the result is not one its readers take: nothing is written")
    ask = lambda tied=None: gh.gql(NOW_Q, repo, num=number, tied=tied)["repository"]["issue"]      # noqa: E731
    issue = ask()
    if issue["state"] != "OPEN" or handover_pull_request.ours(number, issue, ask):
        return None
    gh.comment(repo, number, text)
    if handover_run.closes(got):
        gh.rest("PATCH", f"/repos/{repo}/issues/{number}", {"state": "closed", "state_reason": handover_run.NOT_PLANNED})
    if wrong:
        raise ValueError(f"what the judging job handed on could not be read ({wrong}): the result says that the run did not finish")
    return got["outcome"]


def _output(**values: str) -> None:
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as fh:
        fh.write("".join(f"{name}={value}\n" for name, value in values.items()))


def main(argv=None, load=None, received=None, refused: str = "", checks=None) -> None:
    """The steps of the workflow: `read` and `judge` as the tools' entry starts them, with
    what the issue stage does handed in; `write` as this file is run by itself."""
    command, env = (sys.argv[1:] if argv is None else argv)[0], os.environ
    with open(env["GITHUB_EVENT_PATH"], encoding="utf-8") as fh:
        event = json.load(fh)
    repo, held = env["GITHUB_REPOSITORY"], os.path.join(env.get("RUNNER_TEMP", ""), KEPT)
    if command == "read":
        head, text = named(event, repo, GitHub(env["GH_TOKEN"], pause=0), load)
        if head:
            with open(held, "w", encoding="utf-8") as fh:
                fh.write(text)
            _output(head=head, base=git(env["GITHUB_WORKSPACE"], "rev-parse", "HEAD").stdout.strip())
        print("a proposal to judge:", head or "none")
    elif command == "judge":
        env.update(GIT_READS)
        with open(held, encoding="utf-8") as fh:
            got = taken(fh.read())
        with cloned(env["GITHUB_WORKSPACE"]) as clone:       # judged on the commit that is checked out: the one `read` named
            found = judge(got, clone, received, refused, checks, git(env["GITHUB_WORKSPACE"], "rev-parse", "HEAD").stdout.strip())
        _output(found=crossing(found))
        print("rows:", [(row, refuses, len(findings)) for row, refuses, findings in found])
    elif command == "write":
        print("written:", write(GitHub(env["GH_TOKEN"], pause=0), repo, int(event["issue"]["number"]),
                                env.get("HEAD", ""), env.get("BASE", ""), env.get("FOUND", "")) or "nothing: the issue is closed or has a pull request")
    else:
        sys.exit(f"not a step of the run: {command}")


if __name__ == "__main__":
    main()
