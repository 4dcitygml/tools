# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The proposer's side: how a submission stands, from its receipt.

Nothing is kept for this and nothing is asked of the city's tool: the state follows
from what GitHub holds anyway (the issue, the run's result and the comments of the
city's staff on it, the pull request tied to the issue). It says so in its own words;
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

Only an issue whose data is all there is a proposal (`_read`): its texts, in their author's
own versions, read by the kit's one reader (handover_issue.parse) as the kind PROPOSAL. An
issue that was opened as a proposal and is not whole is what a send that was cut left: it
is in no list and has no state. The same reading serves a send, which asks first whether
GitHub holds the commit's proposal (`arrived`), closes what it replaces (`close_replaced`) and asks once more
at its end; nothing of a send is kept on the computer. A send reads the account's open issues from the
repository's own list of issues (by their creator), not from the search: a search can be behind an issue made a moment ago.
"""
from __future__ import annotations

from interfaces import handover_app, handover_pull_request, handover_run
from shared.gh_client import GitHub, GitHubError, of_the_city
from interfaces.handover_issue import MARK_RE, PROPOSAL, own_version, parse, words_of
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


def _login(node: dict) -> "str | None":
    return (node.get("author") or {}).get("login")


def _stands(receipt: int, issue: dict, comments, ask, now: "float | None" = None, city=None) -> "tuple[dict, bool]":
    """(how an issue stands, whether it is a row of the proposer's list), of what GitHub answered about it (`issue` holds its body,
    author, state, creation time and TIED; `ask` as handover_pull_request.ours takes it). The state is handover_run.stands, the one owner, except
    for an issue that is no row (handover_run.is_a_row: closed, with nothing taken up or found): `dropped`, never one that waits.
    `comments` are (text, what its writer is to the repository, its writer's login, its writer's kind, its last editor), in order; one that someone other than its writer edited last counts for nothing. "commit" is the
    commit the run judged, which is the one that was sent: said once the run has answered. Whether the data is all in is not asked here:
    an issue that is not whole is no proposal, and its readers leave it out before they ask how it stands. A return counts when its writer is of the city by what
    the comment says of them and, where `city` (`_city`) can say it, may write to the repository: the intake's test, and never the proposer's own."""
    author, handed_back, written = _login(issue), None, []
    codes = []
    for body, association, login, kind, editor in comments:
        if handover_run.edited_by_other({"editor": editor}, login):
            continue
        reasons = returned_reasons(body)
        if reasons is not None and association in OF_THE_CITY and login != author and (city is None or city(login) is not False):
            if handed_back is None:
                handed_back, codes = reason_text(reasons), list(reasons)
        written.append((body, login, kind))
    got = handover_run.result(written, None)
    outcome = got and got["outcome"]
    ours = handover_pull_request.ours(receipt, issue, ask)        # every page of them: the city's may stand on any
    pull = ours[-1] if ours else None
    row = handover_run.is_a_row(closed=issue.get("state") == "CLOSED", pull=pull and pull["state"], returned=handed_back is not None, outcome=outcome)
    status = "dropped" if not row else handover_run.stands(pull=pull and pull["state"], returned=handed_back is not None, outcome=outcome,
                                                           created=issue.get("createdAt") or "", now=now)
    facts = {"commit": got["head"]} if got and got["head"] else {}
    facts |= {"pull_request": pull["url"]} if pull else {}
    facts |= {"reason": handed_back, "reason_codes": codes} if status == "returned" else {"reason": got["text"]} if status == "failed" else {}
    return _said(status, **facts), row


COMMENTS_Q = ("query($owner:String!,$name:String!,$num:Int!,$after:String){repository(owner:$owner,name:$name){issue(number:$num){"
              "comments(first:100,after:$after){pageInfo{hasNextPage endCursor} nodes{" + _COMMENT + "}}}}}")


def _row(c: dict) -> tuple:
    return c["body"], c["authorAssociation"], *((c.get("author") or {}).get(name) for name in ("login", "__typename")), c.get("editor")


def _rest(gh, repo: str, number: int):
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


# An account's issues and its pull requests, as GitHub's search finds them, a page at a time. An issue comes with its text, a page of
# its versions and its first comments with theirs: the data of a proposal stands in the histories (the sender's own comments are the
# first of the issue).
_SEARCH = "search(query:$q,type:ISSUE,first:100,after:$after){pageInfo{hasNextPage endCursor} nodes{"
_EDITS = "userContentEdits(first:%d%s){pageInfo{hasNextPage endCursor} nodes{diff editor{login}}}"
_ISSUE = ("id number title url state updatedAt body createdAt author{login} editor{login __typename} " + _EDITS % (50, "") + " "
          "comments(first:100){totalCount pageInfo{hasNextPage} nodes{id " + _COMMENT + " " + _EDITS % (10, "") + "}} " + handover_pull_request.TIED)
MINE_Q = "query($q:String!,$after:String," + handover_pull_request.TIED_FROM + "){" + _SEARCH + "... on Issue{" + _ISSUE + "}}}}"
OPEN_Q = ("query($owner:String!,$name:String!,$by:String!,$cursor:String," + handover_pull_request.TIED_FROM + "){repository(owner:$owner,name:$name){"
          "issues(first:100,after:$cursor,states:OPEN,filterBy:{createdBy:$by}){pageInfo{hasNextPage endCursor} nodes{" + _ISSUE + "}}}}")
PULLS_Q = "query($q:String!,$after:String){" + _SEARCH + "... on PullRequest{number title url state updatedAt headRefName isCrossRepository}}}}"
EDITS_Q = "query($id:ID!,$edits:String){node(id:$id){... on Issue{" + _EDITS % (100, ",after:$edits") + "} ... on IssueComment{" + _EDITS % (100, ",after:$edits") + "}}}"


def _found(gh, query: str, search: str):
    after = None
    while True:
        page = gh.gql(query, q=search, after=after)["search"]
        yield from (node for node in page["nodes"] if node)
        if not page["pageInfo"]["hasNextPage"]:
            return
        after = page["pageInfo"]["endCursor"]


def _versions(gh, node: dict) -> list:
    """Every version of a text (an issue's, a comment's) as GitHub lists them, the newest first, to the last page; none for a text never edited."""
    edits = node["userContentEdits"]
    versions = list(edits["nodes"])
    while edits["pageInfo"]["hasNextPage"]:
        edits = gh.gql(EDITS_Q, id=node["id"], edits=edits["pageInfo"]["endCursor"])["node"]["userContentEdits"]
        versions += edits["nodes"]
    return versions


def _read(gh, issue: dict) -> "tuple[bool, dict | None]":
    """(whether an issue was opened as a proposal, the proposal's JSON when the issue is a whole proposal), of an issue as MINE_Q answers it.
    Opened as a proposal: the oldest version of its text, which nobody's later edit changes, holds the mark (handover_issue), and its
    texts (its own, its author's comments) stand as their author or the city's bot left them (handover_run.edited_by_other). Whole: these
    texts, each in its author's own version (handover_issue.own_version), are a proposal for the kit's one reader (handover_issue.parse gives PROPOSAL): every part
    of the data is there and is what the proposal declares. The author's comments are read among the first 100, where a send writes them."""
    author, versions = _login(issue), _versions(gh, issue)
    texts = [c for c in issue["comments"]["nodes"] if _login(c) == author]
    if not MARK_RE.search((versions[-1]["diff"] if versions else issue["body"]) or "") or any(handover_run.edited_by_other(node, author) for node in (issue, *texts)):
        return False, None
    read = parse([own_version(versions, issue["body"], author)] + [own_version(_versions(gh, c), c["body"], author) for c in texts])
    return True, read["meta"] if read["kind"] == PROPOSAL else None


def _standing(gh, repo: str, issue: dict, now: "float | None", city) -> "tuple[dict, bool]":
    """`_stands` of an issue as MINE_Q answers it: its comments past the first page and its tied pull requests past theirs are asked for."""
    number, listed = issue["number"], issue["comments"]
    comments = _rest(gh, repo, number) if listed["pageInfo"]["hasNextPage"] else map(_row, listed["nodes"])
    ask = lambda tied=None: gh.gql(STATUS_Q, repo, num=number, tied=tied)["repository"]["issue"]     # noqa: E731
    return _stands(number, issue, comments, ask, now, city)


def mine(gh: GitHub, repo: str, login: str, now: "float | None" = None) -> dict:
    """What `login` wrote in the city repository `repo`, each list the latest first:

    proposals  its proposals, each {"receipt" (the issue; None for a pull request it opened
               before proposals came as issues), "number" (the receipt, or that pull request's),
               "title", "url" (the issue's, where the city and the proposer talk; such a pull
               request's own), "issue" (the same; None for such a pull request), "updated",
               and what `status` says (with "commit", "reason" and "pull_request" where there
               is one)}; a pull request one of the city's staff opened for someone's
               proposal is that proposer's, not the opener's
    other      its issues that are no proposal, and the proposals that are none any more (closed, with no pull request, no
               return and no `failure`: its sender closed it, or sent the proposal again): {"number", "title", "state", "url", "comments", "updated"}

    An issue is a proposal when it was opened as one and its data is all there (`_read`). One that was opened as a proposal and is
    not whole is in neither list: a send that was cut left it, and the next send closes it. GitHubError when GitHub cannot be asked."""
    proposals, other, city = [], [], _city(gh, repo)
    for issue in _found(gh, MINE_Q, f"repo:{repo} author:{login} type:issue"):
        opened, whole = _read(gh, issue)
        if opened and not whole:
            continue
        stands, row = _standing(gh, repo, issue, now, city) if whole else ({}, False)
        if not row:
            other.append({"number": issue["number"], "title": issue["title"], "state": issue["state"], "url": issue["url"],
                          "comments": issue["comments"]["totalCount"], "updated": issue["updatedAt"]})
            continue
        proposals.append({"receipt": issue["number"], "number": issue["number"], "title": issue["title"], "url": issue["url"], "issue": issue["url"],
                          "updated": issue["updatedAt"], **stands, "commit": whole["head"]})      # named by the commit its data holds, from the first moment: the newest result may be about another
    for pull in _found(gh, PULLS_Q, f"repo:{repo} author:{login} type:pr"):
        if not handover_pull_request.made_here(pull["headRefName"], pull["isCrossRepository"]):
            proposals.append({"receipt": None, "number": pull["number"], "title": pull["title"], "url": pull["url"], "issue": None,
                              "updated": pull["updatedAt"], **_pulled(pull)})
    latest = lambda rows: sorted(rows, key=lambda row: row["updated"], reverse=True)      # noqa: E731
    return {"proposals": latest(proposals), "other": latest(other)}


# ---- a send: asked first and last, closed in between ---------------------------------------------
def _open(gh: GitHub, repo: str, login: str):
    """The open issues of `login` in `repo`, each (the issue, whether it was opened as a proposal, its proposal's JSON when it is whole):
    the repository's list of issues by their creator (OPEN_Q), read as the search's answer is."""
    cursor = None
    while True:
        page = gh.gql(OPEN_Q, repo, by=login, cursor=cursor)["repository"]["issues"]
        for issue in page["nodes"]:
            yield (issue, *_read(gh, issue))
        if not page["pageInfo"]["hasNextPage"]:
            return
        cursor = page["pageInfo"]["endCursor"]


def arrived(gh: GitHub, repo: str, login: str, commit: str) -> "int | None":
    """The open issue of `login` in `repo` that is the whole proposal of `commit` (its head), by its number; None when GitHub holds none.
    GitHubError when GitHub cannot be asked: that is not "none"."""
    return next((issue["number"] for issue, _opened, whole in _open(gh, repo, login) if whole and whole["head"] == commit), None)


def close_replaced(gh: GitHub, repo: str, login: str, made: int, about: "tuple | None", now: "float | None" = None) -> list:
    """Close what the send that made the issue `made` replaces, among the open issues of `login` in `repo` (as not planned, no comment;
    their author may), and return their numbers: the other whole proposals about the same tile and building (`about`, as the proposal's
    words carry it; one that does not say both is of no building and replaces nothing) that the city has not taken up, which is no pull
    request of the city's for it and no return, whatever the checks say; and the issues that were opened as a proposal and are not
    whole, which sends that were cut left. GitHubError when GitHub cannot be asked: what is left open, the next send closes."""
    city, closed = _city(gh, repo), []
    for issue, opened, whole in _open(gh, repo, login):
        if issue["number"] == made or not opened:
            continue
        if whole:
            if not (about and all(about)) or words_of(issue["title"], issue["body"], whole)["about"] != tuple(about):
                continue
            stands, _row_of_list = _standing(gh, repo, issue, now, city)
            if "pull_request" in stands or stands["status"] == "returned":
                continue
        gh.rest("PATCH", f"/repos/{repo}/issues/{issue['number']}", {"state": "closed", "state_reason": handover_run.NOT_PLANNED})
        closed.append(issue["number"])
    return closed
