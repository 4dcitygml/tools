# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The proposer's side: how a submission stands, from its receipt.

Nothing is kept for this and nothing is asked of the city's tool: the state follows
from what GitHub holds anyway (the issue, the run's result and the comments of the
city's people on it, the pull request tied to the issue). It says so in its own words;
the entry puts them into the names an application is told (interface A). The issue is
where the proposer is told what there is to know; the pull request is the city's copy,
which the proposer may look at (`pull_request`) and is not addressed on.

Whose comment is the city's: here the proposer asks, who may not ask GitHub for
another account's permission. A comment says what its writer is to the repository
(owner, public member, collaborator: handover_reply.OF_THE_CITY); that is taken. An OK
for publication is counted by the intake, by permission. Whose comment is the run's
result: the Actions bot's (handover_run.by_the_run), read in the newest result whatever
commit it is about. Comments are read as they stand: neither REST nor the list says who
edited one (the intake reads its author's own version).

An account's proposals are read for a whole list at once (`mine`): one search of the
account's issues, which answers each with its comments and its tied pull requests, and
one of its pull requests (those opened before proposals came as issues). Only an issue
whose comments run past the first page is asked about alone. The same reading says how
each stands as `status` says it for one.
"""
from __future__ import annotations

import contextlib
import datetime

from interfaces import handover_app, handover_pull_request, handover_run
from shared.gh_client import GitHub, GitHubError, of_the_city
from interfaces.handover_issue import MARK_RE, PLACEHOLDER, is_stub, parse
from interfaces.handover_reply import CLOSED_REASON, OF_THE_CITY, reason_text, returned_reasons

_COMMENT = "body authorAssociation author{login __typename} editor{login __typename}"
STATUS_Q = ("query($owner:String!,$name:String!,$num:Int!," + handover_pull_request.TIED_FROM + "){repository(owner:$owner,name:$name){issue(number:$num){"
            "body state createdAt author{login} editor{login __typename} " + handover_pull_request.TIED + "}}}")


def _pulled(pull: dict) -> dict:
    """How a proposal stands once a pull request is there, of GitHub's state of it (OPEN, MERGED or CLOSED)."""
    return _said(handover_run.stands(pull=pull["state"]), pull_request=pull["url"])


def _said(status: str, **facts) -> dict:
    """A state with what comes next, and for a closed one the city's fixed reason (R6: the proposer is told why in the city's own words)."""
    return {"status": status, "next": handover_app.NEXT_OF[status], **({"reason": CLOSED_REASON} if status == "closed" else {}), **facts}


def _city(gh: GitHub, repo: str) -> "callable":
    """`city(login)` for a whole load: whether the account may write to the repository, by the intake's own test (gh_client.of_the_city), asked
    once for each login. None when GitHub does not let this token ask (403: it asks only those who push, as measured): the comment's own
    word on its writer (OF_THE_CITY) stays the test then."""
    known: dict = {}

    def city(login: str) -> "bool | None":
        if login not in known:
            try:
                known[login] = of_the_city(gh, repo, login)
            except GitHubError as exc:
                if exc.status != 403:
                    raise
                known[login] = None
        return known[login]
    return city


def _stub(author, body: str, login) -> bool:
    """Whether a comment is the sender's own and still waits for its data (the send has not finished)."""
    return login == author and is_stub(body)


def _stands(receipt: int, issue: dict, comments, ask, now: "float | None" = None, city=None) -> "tuple[dict, bool]":
    """(how an issue stands, whether it is a row of the proposer's list), of what GitHub answered about it (`issue` holds its body,
    author, state, creation time and TIED; `ask` as handover_pull_request.ours takes it). The state is handover_run.stands, the one owner, except
    for an issue that is no row (handover_run.is_a_row: closed, with nothing taken up or found): `dropped`, never one that waits.
    `comments` are (text, what its writer is to the repository, its writer's login, its writer's kind, its last editor), in order; one that someone other than its writer edited last counts for nothing. "commit" is the
    commit the run judged, which is the one that was sent: said once the run has answered. A return counts when its writer is of the city by what
    the comment says of them and, where `city` (`_city`) can say it, may write to the repository: the intake's test, and never the proposer's own."""
    author, waiting, handed_back, written = (issue.get("author") or {}).get("login"), not (issue["body"] or "").rstrip().endswith(PLACEHOLDER), None, []
    codes = []
    for body, association, login, kind, editor in comments:
        if handover_run.edited_by_other({"editor": editor}, login):
            continue
        reasons = returned_reasons(body)
        if reasons is not None and association in OF_THE_CITY and login != author and (city is None or city(login) is not False):
            if handed_back is None:
                handed_back, codes = reason_text(reasons), list(reasons)
        waiting = waiting or _stub(author, body, login)
        written.append((body, login, kind))
    got = handover_run.result(written, None)
    outcome = got and got["outcome"]
    ours = handover_pull_request.ours(receipt, issue, ask)        # every page of them: the city's may stand on any
    pull = ours[-1] if ours else None
    row = handover_run.is_a_row(closed=issue.get("state") == "CLOSED", pull=pull and pull["state"], returned=handed_back is not None, outcome=outcome)
    status = "dropped" if not row else handover_run.stands(pull=pull and pull["state"], returned=handed_back is not None, unfinished=waiting,
                                                           outcome=outcome, created=issue.get("createdAt") or "", now=now)
    facts = {"commit": got["head"]} if got and got["head"] else {}
    facts |= {"pull_request": pull["url"]} if pull else {}
    facts |= {"reason": handed_back, "reason_codes": codes} if status == "returned" else {"reason": got["text"]} if status == "failed" else {}
    return _said(status, **facts), row


COMMENTS_Q = ("query($owner:String!,$name:String!,$num:Int!,$after:String){repository(owner:$owner,name:$name){issue(number:$num){"
              "comments(first:100,after:$after){pageInfo{hasNextPage endCursor} nodes{" + _COMMENT + "}}}}}")


def _row(c: dict) -> tuple:
    return c["body"], c["authorAssociation"], *((c.get("author") or {}).get(name) for name in ("login", "__typename")), c.get("editor")


def _rest(gh: GitHub, repo: str, number: int):
    """Every comment of an issue, a page at a time."""
    after = None
    while True:
        page = (gh.gql(COMMENTS_Q, repo, num=number, after=after)["repository"]["issue"] or {"comments": {"nodes": [], "pageInfo": {"hasNextPage": False}}})["comments"]
        yield from map(_row, page["nodes"])
        if not page["pageInfo"]["hasNextPage"]:
            return
        after = page["pageInfo"]["endCursor"]


def status(gh: GitHub, repo: str, receipt: int, now: "float | None" = None) -> dict:
    """{"status": one of handover_app.STATUSES, "next": what comes next, and "reason", "commit" or "pull_request" where there is one}."""
    ask = lambda tied=None: gh.gql(STATUS_Q, repo, num=receipt, tied=tied)["repository"]["issue"]      # noqa: E731
    issue = ask()
    if issue is None:
        return _said("removed")
    return _stands(receipt, issue, _rest(gh, repo, receipt), ask, now, _city(gh, repo))[0]


# An account's issues and its pull requests, as GitHub's search finds them, a page at a time.
_SEARCH = "search(query:$q,type:ISSUE,first:100,after:$after){pageInfo{hasNextPage endCursor} nodes{"
MINE_Q = ("query($q:String!,$after:String," + handover_pull_request.TIED_FROM + "){" + _SEARCH + "... on Issue{number title url state updatedAt "
          "body createdAt author{login} editor{login __typename} userContentEdits(last:1){nodes{diff}} "
          "comments(first:100){totalCount pageInfo{hasNextPage} nodes{" + _COMMENT + "}} " + handover_pull_request.TIED + "}}}}")
PULLS_Q = "query($q:String!,$after:String){" + _SEARCH + "... on PullRequest{number title url state updatedAt headRefName isCrossRepository}}}}"


def _found(gh: GitHub, query: str, search: str):
    after = None
    while True:
        page = gh.gql(query, q=search, after=after)["search"]
        yield from (node for node in page["nodes"] if node)
        if not page["pageInfo"]["hasNextPage"]:
            return
        after = page["pageInfo"]["endCursor"]


def mine(gh: GitHub, repo: str, login: str, now: "float | None" = None) -> dict:
    """What `login` wrote in the city repository `repo`, each list the latest first:

    proposals  its proposals, each {"receipt" (the issue; None for a pull request it opened
               before proposals came as issues), "number" (the receipt, or that pull request's),
               "title", "url" (the issue's, where the city and the proposer talk; such a pull
               request's own), "issue" (the same; None for such a pull request), "updated",
               and what `status` says (with "commit", "reason" and "pull_request" where there
               is one)}; a pull request one of the city's people opened for someone's
               proposal is that proposer's, not the opener's
    other      its issues that are no proposal, and the proposals that are none any more (closed, with no pull request, no
               return and no `failure`: its sender closed it, or sent the proposal again): {"number", "title", "state", "url", "comments", "updated"}

    An issue is a proposal when the text it was opened with holds the mark (handover_issue):
    the oldest version of its body, which nobody's later edit changes. GitHubError when
    GitHub cannot be asked."""
    proposals, other, city = [], [], _city(gh, repo)
    for issue in _found(gh, MINE_Q, f"repo:{repo} author:{login} type:issue"):
        number, listed = issue["number"], issue["comments"]
        opened = (issue["userContentEdits"]["nodes"] or [{"diff": issue["body"]}])[-1]["diff"]
        row, stands = False, {}
        if MARK_RE.search(opened or "") and not handover_run.edited_by_other(issue, (issue.get("author") or {}).get("login")):      # its text read in its current form: see edited_by_other
            comments = _rest(gh, repo, number) if listed["pageInfo"]["hasNextPage"] else map(_row, listed["nodes"])
            ask = lambda tied=None, number=number: gh.gql(STATUS_Q, repo, num=number, tied=tied)["repository"]["issue"]     # noqa: E731
            stands, row = _stands(number, issue, comments, ask, now, city)
        if not row:
            other.append({"number": number, "title": issue["title"], "state": issue["state"], "url": issue["url"],
                          "comments": listed["totalCount"], "updated": issue["updatedAt"]})
            continue
        proposals.append({"receipt": number, "number": number, "title": issue["title"], "url": issue["url"], "issue": issue["url"],
                          "updated": issue["updatedAt"], **stands})
    for pull in _found(gh, PULLS_Q, f"repo:{repo} author:{login} type:pr"):
        if not handover_pull_request.made_here(pull["headRefName"], pull["isCrossRepository"]):
            proposals.append({"receipt": None, "number": pull["number"], "title": pull["title"], "url": pull["url"], "issue": None,
                              "updated": pull["updatedAt"], **_pulled(pull)})
    latest = lambda rows: sorted(rows, key=lambda row: row["updated"], reverse=True)      # noqa: E731
    return {"proposals": latest(proposals), "other": latest(other)}


# ---- rows and copies --------------------------------------------------------------
# What an application keeps of what it sent (a copy; the draft's batch 1) is not the kit's: the application hands the records in,
# each {"commit", "time", "receipt" (the issue, once it existed), "earlier" (the commit of the copy this one took the place of),
# "stopped" (the application's own checks stopped the send), ...}. A copy with no row of the list is told by one of these.
COPY_STATUSES = {"nothing_sent": "The application's own checks stopped the send: nothing was sent",
                 "may_not_have_arrived": "The send got no receipt: it may not have arrived"}


def _when(text) -> float:
    """A copy's time as seconds (a time without an offset is UTC); 0 for one that cannot be read."""
    try:
        at = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
        return (at if at.tzinfo else at.replace(tzinfo=datetime.timezone.utc)).timestamp()
    except (ValueError, AttributeError):
        return 0.0


def _kept(c) -> bool:
    """Whether a record of a copy has the shape the application writes: a commit, and text or nothing (a whole number or nothing for the receipt) elsewhere."""
    if not isinstance(c, dict) or not isinstance(c.get("commit"), str) or not c["commit"]:
        return False
    return (c.get("receipt") is None or type(c["receipt"]) is int) and all(isinstance(c.get(name) or "", str) for name in ("earlier", "time", "tile", "building"))


def _replaced_by(c: dict, held: dict) -> list:
    """The commits that the arrived copy `c` took the place of: the copy it names, and, as the editor's send does (tools/attr_editor/app.py,
    where it tells the kit the earlier send), the copies that one stands for: a copy of the same kind, tile and building with no receipt, of which
    nothing was sent, stands for the copy it named itself. The walk ends at the first copy that does not stand for another. `held`: commit -> copy."""
    same, names, past = (lambda p: tuple(p.get(k) or "" for k in ("kind", "tile", "building"))), [], c
    for _ in held:
        name = past.get("earlier")
        if not name or name == c["commit"] or name in names:
            break
        names.append(name)
        past = held.get(name)
        if not past or same(past) != same(c) or past.get("receipt") or not (past.get("stopped") or past.get("not_sent")):
            break
    return names


def with_copies(found: dict, copies: list) -> dict:
    """`found` (what `mine` gives) with the copies matched to its rows: a copy with a receipt to the row of that issue, a copy without one to the
    newest row of the commit the checks judged. Each row says its "copy" (the copy's commit, None without one), and "unsent" lists the copies that have no
    row and no receipt, each {"copy", "status" (COPY_STATUSES), "next": "again", "updated" (UTC), "tile", "building"}, the latest first. A row or
    a copy that a later copy names (its "earlier"), or that a copy named only through copies of the same kind, tile and building of which nothing was sent
    (_replaced_by), has been taken the place of and leaves the list, when that later copy has a receipt or a row, which says that it arrived; a copy with a receipt but no row is among `other` or not listed yet: it is not told here. A record of the wrong shape is skipped."""
    copies = sorted((c for c in copies if _kept(c)), key=lambda c: _when(c.get("time")))
    by_receipt = {row["receipt"]: row for row in found["proposals"] if row.get("receipt")}
    by_commit: dict = {}
    for row in found["proposals"]:                      # the latest first: the newest issue of a commit
        by_commit.setdefault(row.get("commit"), row)
    rows = {id(row): dict(row, copy=None) for row in found["proposals"]}
    held = {c["commit"]: c for c in copies}
    unsent, replaced = [], set()
    for c in copies:
        receipt = c.get("receipt")
        row = by_receipt.get(receipt) if receipt else by_commit.get(c["commit"])
        if row:
            rows[id(row)]["copy"] = c["commit"]
        elif not receipt:
            at = _when(c.get("time"))
            unsent.append({"copy": c["commit"], "status": "nothing_sent" if c.get("stopped") else "may_not_have_arrived", "next": "again",
                           "updated": datetime.datetime.fromtimestamp(at, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if at else "",
                           "tile": c.get("tile") or "", "building": c.get("building") or ""})
        if receipt or row:
            replaced.update(_replaced_by(c, held))
    return {**found, "proposals": [row for row in rows.values() if row["copy"] not in replaced],
            "unsent": [one for one in reversed(unsent) if one["copy"] not in replaced]}


# ---- an earlier send, looked for and closed ---------------------------------------
# The issues an account made since a day, each with its text and a page of its versions (the data of a proposal stands in its history, with
# its commit id, and GitHub does not say which end of the history comes first: every page is read).
_EDITS = "userContentEdits(first:50%s){pageInfo{hasNextPage endCursor} nodes{diff}}"
_FIRST_COMMENTS = "comments(first:100){nodes{" + _COMMENT + "}} "      # the stubs of a send are the first comments of the issue: the first page tells whether one is left
FIND_Q = ("query($q:String!,$after:String){" + _SEARCH + "... on Issue{id number state body author{login} " + _FIRST_COMMENTS + _EDITS % "" + "}}}}")
ISSUE_Q = ("query($owner:String!,$name:String!,$num:Int!){repository(owner:$owner,name:$name){issue(number:$num){id number state body author{login} "
           + _FIRST_COMMENTS + _EDITS % "" + "}}}}")
EDITS_Q = "query($id:ID!,$edits:String){node(id:$id){... on Issue{" + _EDITS % ",after:$edits" + "}}}"
LOOK_REQUESTS = 30      # the requests one look makes at most (the usual one: a search); a look that needs more cannot tell


class CannotTell(Exception):
    """A look that could not find out: GitHub did not answer, or answered what it must not, or the look would need more requests than
    it may make. Not "not found": the caller tells the person and does not send on a guess."""


class _Look:
    """The requests of one look, counted."""

    def __init__(self, gh: GitHub):
        self.gh, self.left = gh, LOOK_REQUESTS

    def ask(self, query: str, repo: "str | None" = None, **variables):
        if self.left <= 0:
            raise CannotTell(f"more than {LOOK_REQUESTS} requests would be needed to look")
        self.left -= 1
        return self.gh.gql(query, repo, **variables)


@contextlib.contextmanager
def _answer():
    """What GitHub answered is read inside: an answer that lacks what it must hold is a look that cannot tell."""
    try:
        yield
    except (KeyError, TypeError, AttributeError) as exc:
        raise CannotTell(f"an answer of GitHub's did not hold what it must ({type(exc).__name__}: {exc})") from exc


def _head_of(text: str) -> "str | None":
    """The commit id a text names as the head of its proposal: the whole value of the JSON that follows the mark, as the kit's own reader
    (handover_issue.parse) reads it. None for a text that is no proposal's."""
    return (parse([text or ""])["meta"] or {}).get("head")


def _heads(look: _Look, issue: dict) -> set:
    """The heads of all the texts an issue had: as it stands, and each version of its history, to the last page."""
    with _answer():
        heads, edits = {_head_of(issue["body"])}, issue["userContentEdits"]
        while True:
            heads |= {_head_of(edit["diff"]) for edit in edits["nodes"]}
            if not edits["pageInfo"]["hasNextPage"]:
                return heads
            edits = look.ask(EDITS_Q, id=issue["id"], edits=edits["pageInfo"]["endCursor"])["node"]["userContentEdits"]


def _whole(issue: dict) -> bool:
    """Whether the data of an issue's proposal is all in: none of the sender's comments still waits for its data (a send that was cut
    short leaves them). Said of the first 100 comments, where the sender's own are."""
    with _answer():
        author = (issue.get("author") or {}).get("login")
        return not any(_stub(author, body, login) for body, _association, login, _kind, _editor in map(_row, issue["comments"]["nodes"]))


def _day_before(since: str) -> str:
    """The UTC date before the one of `since` (a time with its offset): a copy is stamped after the send, which may have been the day before."""
    at = datetime.datetime.fromtimestamp(_when(since), datetime.timezone.utc)
    return (at - datetime.timedelta(days=1)).strftime("%Y-%m-%d")


def arrived(gh: GitHub, repo: str, login: str, commit: str, since: "str | None" = None, earlier: "str | None" = None,
            receipt: "int | None" = None) -> "tuple[int | None, int | None]":
    """(the number of the issue of `login` in `repo` that holds the proposal of `commit`, the number of the first that holds that of
    `earlier`); None for what there is none of. With the `receipt` of an issue, that one is read by its number (a search may not have it yet
    and is not asked). Else the issues made from the day of `since` (a UTC time; all, without one) on are looked at. Each is read in its
    text as it stands and in every version of its history; a text holds a proposal's commit when the kit's reader finds it as the head.
    An issue of a send that was cut short (a part of the data still to follow) has not "arrived": its commit is told only as the
    `earlier` one, which the new send replaces.
    GitHubError when GitHub cannot be asked, CannotTell when the look cannot be completed."""
    look, after, before = _Look(gh), None, None
    if receipt:
        with _answer():
            issue = look.ask(ISSUE_Q, repo, num=receipt)["repository"]["issue"]
            mine = issue and ((issue.get("author") or {}).get("login") or "").lower() == login.lower()
        return (receipt if mine and commit in _heads(look, issue) and _whole(issue) else None), None
    while True:
        with _answer():
            page = look.ask(FIND_Q, q=f"repo:{repo} author:{login} type:issue" + (f" created:>={_day_before(since)}" if since else ""), after=after)["search"]
            issues = [node for node in page["nodes"] if node]
        for issue in issues:
            heads = _heads(look, issue)
            if commit in heads and _whole(issue):
                return issue["number"], None
            before = before or (issue["number"] if earlier and earlier in heads else None)
        with _answer():
            if not page["pageInfo"]["hasNextPage"]:
                return None, before
            after = page["pageInfo"]["endCursor"]


def close_earlier(gh: GitHub, repo: str, number: int, commit: str, login: str) -> "str | None":
    """Close the issue of an earlier send that a later one replaces (as not planned, no comment; its author may). None when this call
    closed it; else why it was left as it is. It is closed only when it is all of: in `repo`, written by `login`, a proposal of the kit
    (its mark) that carries `commit` as its head, open, and in a state that waits to be sent again. GitHubError when GitHub cannot be
    asked, CannotTell when an answer lacks what it must hold."""
    look = _Look(gh)
    with _answer():
        found = look.ask(ISSUE_Q, repo, num=number)["repository"]["issue"]
        if found is None:
            return f"there is no such issue (#{number}) in {repo}"
        if ((found.get("author") or {}).get("login") or "").lower() != login.lower():
            return f"it is not yours (#{number})"
    if commit not in _heads(look, found):
        return f"it is not the proposal of that earlier send (#{number})"
    ask = lambda tied=None: gh.gql(STATUS_Q, repo, num=number, tied=tied)["repository"]["issue"]      # noqa: E731
    with _answer():
        issue = ask()
        if issue["state"] != "OPEN":
            return "it was closed already"
        stands, _row_of_list = _stands(number, issue, _rest(gh, repo, number), ask, None, _city(gh, repo))
    if stands["next"] != "again":
        return f"it is not waiting to be sent again (it is {stands['status']})"
    gh.rest("PATCH", f"/repos/{repo}/issues/{number}", {"state": "closed", "state_reason": handover_run.NOT_PLANNED})
    return None
