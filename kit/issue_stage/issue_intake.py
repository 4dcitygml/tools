# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Issue stage: the city's people at work on GitHub.

Reads what senders handed over (handover_issue.py) back from the issues' edit
histories, with what the run on the issue wrote there (handover_run.py), and writes
down what the city's people decide: an OK, a return, a deletion, the publication, by
which a commit goes to a branch and a pull request is opened as
handover_pull_request.py lays down, and the merge of that pull request, which writes
into git who looked.

The gate is the run's result on the issue: an OK is given and a proposal is published
or merged only when the newest result for the commit says `success`, and never on a
closed issue, whoever closed it and whatever results stand on it. What a proposal's
commit brings is not looked into here: `publish` is handed the receiving of the
commit on this computer (issue_receiving.py), which pushes it, and putting things
before a person is issue_showing.py.

No labels. Issues are closed here in two cases: that of a published proposal whose pull request
was closed without merging (`close_unmerged`), and one that a later send of its sender follows (`close_earlier`); the run on the issue
closes one it judged `failure` (handover_run.py). What an issue is follows from its text,
its state, the run's result, the comments of the city's people and the pull request
GitHub ties to it.
"""
from __future__ import annotations

import time

from interfaces import handover_pull_request, handover_run
from shared.gh_client import MAIL_WAIT, GitHub, GitHubBusy, GitHubError, of_the_city      # of_the_city: the one test of who the city's people are (the hub reads it here)
from interfaces.handover_issue import DATA_RE, INCOMPLETE, MARK_RE, PROPOSAL, TEXT, has_image_data, parse, words_of
from issue_stage.issue_publishable import noreply
from interfaces.handover_reply import CLOSED_LINE, OF_THE_CITY, OK_RE, REASONS, REMOVED_LINE, RETURNED, RETURNED_LINE, ok_line, reason_text, words_digest

# An edit history, a page of it: the newest version first. No history has a fixed length: `_whole` reads each to its end.
_EDITS = "userContentEdits(first:%d%s){pageInfo{hasNextPage endCursor} nodes{editor{login __typename} diff}}"
_ISSUE = """
  id number title state stateReason createdAt author{login ... on User{databaseId}} editor{login __typename}
  """ + handover_pull_request.TIED + _EDITS % (50, "") + """
  comments(first:100,after:$after){pageInfo{hasNextPage endCursor} nodes{
    id databaseId body author{login __typename} editor{login __typename} """ + _EDITS % (10, "") + "}}"
_OF_ONE = "query($owner:String!,$name:String!,$num:Int!,%s){repository(owner:$owner,name:$name){issue(number:$num){%s}}}"     # a query declares what it uses
ISSUE_Q = _OF_ONE % ("$after:String," + handover_pull_request.TIED_FROM, _ISSUE)
EDITS_Q = _OF_ONE % ("$edits:String", _EDITS % (100, ",after:$edits"))                       # the pages after the first: of the body's history,
TIED_Q = _OF_ONE % (handover_pull_request.TIED_FROM, handover_pull_request.TIED)             # of the pull requests tied to the issue,
COMMENT_EDITS_Q = "query($id:ID!,$edits:String){node(id:$id){... on IssueComment{" + _EDITS % (100, ",after:$edits") + "}}}"    # of a comment's history
LIST_Q = ("query($owner:String!,$name:String!,$cursor:String,$after:String,$states:[IssueState!],$since:DateTime," + handover_pull_request.TIED_FROM + "){"
          "repository(owner:$owner,name:$name){issues(first:50,states:$states,filterBy:{since:$since},after:$cursor,"
          "orderBy:{field:CREATED_AT,direction:DESC}){pageInfo{hasNextPage endCursor} nodes{" + _ISSUE + "}}}}")
DELETE_Q = "mutation($id:ID!){deleteIssue(input:{issueId:$id}){clientMutationId}}"
# GitHub merges a pull request by itself once the checks it waits for have passed (the one check of a proposal's pull request).
AUTO_MERGE_Q = ("mutation($id:ID!,$head:GitObjectID!,$title:String!,$body:String!,$email:String!){enablePullRequestAutoMerge(input:{pullRequestId:$id,"
                "mergeMethod:MERGE,expectedHeadOid:$head,commitHeadline:$title,commitBody:$body,authorEmail:$email}){clientMutationId}}")
# The merge by hand. A GraphQL mutation because GitHub's REST merge takes no address for the merge commit. Both mutations carry the
# acting account's noreply address (`_own_address`), so that the address GitHub would otherwise choose stays out of the history.
MERGE_Q = ("mutation($id:ID!,$head:GitObjectID!,$title:String!,$body:String!,$email:String!){mergePullRequest(input:{pullRequestId:$id,"
           "mergeMethod:MERGE,expectedHeadOid:$head,commitHeadline:$title,commitBody:$body,authorEmail:$email}){pullRequest{mergeCommit{oid}}}}")
# A published pull request as GitHub holds it now (one owner of reading it): whether it conflicts, how it could be merged
# (`mergeStateStatus`, GitHub's documented enum: CLEAN means nothing is pending), whether auto-merge is on, and its one check run by name
# (`handover_pull_request.CHECK`): status and conclusion, as GitHub documents them. No text of GitHub's is matched anywhere.
PULL_Q = ("query($owner:String!,$name:String!,$num:Int!){repository(owner:$owner,name:$name){pullRequest(number:$num){"
          "mergeable mergeStateStatus autoMergeRequest{enabledAt} commits(last:1){nodes{commit{checkSuites(first:20){nodes{"
          "checkRuns(first:5,filterBy:{checkName:\"" + handover_pull_request.CHECK + "\"}){nodes{status conclusion}}}}}}}}}}")
# Takes the auto-merge off a pull request (GitHub: people with write permission may disable auto-merge).
DISABLE_AUTO_MERGE_Q = "mutation($id:ID!){disablePullRequestAutoMerge(input:{pullRequestId:$id}){clientMutationId}}"
CLEAN = "CLEAN"
PENDING, PASSED, FAILED_CHECK = "pending", "passed", "failed"

# What `load` and the list give about an issue. OWN is for this module and the entry that starts it; what another module reads of the
# rest it says itself (its TAKES), and a test holds each to it. "kind" is one of handover_issue.KINDS, for people
# to read; "cargo" is None for everything but a proposal, and by that the others know one without the kinds' names.
# "foreign": the comments with image data that is not the proposal's (anyone else's, or the proposer's besides the data
# blocks), and anyone else's whose edit history was not read to its end (it may hold some). "abandoned": closed without having been taken up, with a proposal or image data in its history (only deleting the
# issue removes that). "closed": the issue is closed. "defect": closed as not planned with the run's `failure` for its
# commit: done, the proposer proposes again. "result": what the run wrote for the commit (handover_run.RESULT), None when
# it has written nothing for it. "pull": the pull request made for the issue that stands for it ({"number", "url",
# "state"}: a merged one before an open one before the newest closed one), None without one; "pulls" are the numbers of
# all of them. "over": open, and its pull request was closed without merging. "ok": {commit: [the logins of the city's
# people whose OK counts for it]}: an OK counts while the issue's title and text are the ones it was given for (handover_reply.words_digest);
# "reworded": the logins of those whose OK for the commit stands but no longer counts, because the words changed since. "state": how the proposal stands (handover_app.STATUSES), by handover_run.stands: the same
# owner as the proposer's list, so that the city's screen and the proposer's list say the same of it.
GOT = ("number", "id", "author", "author_id", "words", "head", "kind", "why", "cargo", "pulls", "returned", "reworded", "texts", "foreign",
       "abandoned", "closed", "defect", "result", "pull", "over", "ok", "state")
OWN = ("id", "pulls", "pull", "ok", "state", "reworded")
# What `publish` is handed as `gate`, the receiving on this computer: `with gate(got) as (push, asked):`. Entering
# receives the proposal and judges it here, and raises ValueError for what it refuses; `push(branch)` then puts
# the commit, unchanged, on that branch of the city repository. Which branch is this module's matter, not the gate's.
# `asked` is how many people the city's declaration asks for, None when it does not say: the gate reads the
# declaration (it reads git), this module does not. The gate that decides is another: the run's result on the issue.
GATE = "with gate(got) as (push, asked): push(branch)"
OPEN, MERGED, CLOSED = "OPEN", "MERGED", "CLOSED"      # a pull request's state, as handover_pull_request.ours gives it
NEEDED = 2           # how many of the city's people look before a proposal is published, unless the city says otherwise
CLEANUP_DAYS = 90    # how far back closed issues are read for what is still to clean up: those updated in so many days
# What one load of an issue may cost, whoever wrote on the issue: so many further requests for edit histories (a page of a history each),
# and so many distinct accounts whose permission is asked. Past it the issue is not read (`TooMuch`): it is for a person to look at on GitHub.
# Only the proposal's own texts (the issue's, its author's comments) can spend the first past it: anyone else's comment gets what they leave.
EDIT_REQUESTS = 40
PERMISSION_READS = 25
_HANDED_BACK = "returned: it has to be sent again"
# `why` of an issue that is no proposal to be read because someone other than its proposer edited its text last.
EDITED = ("the text of this issue was last edited by {login}, not by its proposer: it is read as no proposal; "
          "the proposer's own next edit of it makes it the proposer's again")
_NOT_SHOWN = ("note: the proposer's side will not show this {what} as the city's: GitHub does not name you on it as an owner, "
              "a member or a collaborator (your membership of the organisation is not public, or you are no collaborator "
              "of the repository)")
# Why a proposal gets no OK and is not published or merged, by how the run stands for its commit ("": no result yet).
_NOT_PASSED = {
    "": "the run on issue #{number} has written no result for this commit yet: no OK and no publication before it has passed",
    handover_run.FAILURE: "the run on issue #{number} found something to put right in this commit: no OK and no publication; the proposer proposes again",
    handover_run.ERROR: "the run on issue #{number} could not finish judging this commit: no OK and no publication. " + handover_run.NOTHING_FOLLOWS,
}
_IS_CLOSED = "issue #{number} is closed: a closed proposal gets no OK and is not published or merged"
_COPY_STAYS = ("the published copy of issue #{number} (pull request #{pull}) could not be taken back ({why}): it is already being taken in, "
               "or GitHub did not answer; nothing was written on the issue")
_RETURNED_WHILE = "issue #{number} was {what} while its copy was being published: the copy is closed and not merged"
_CHANGED_WHILE = "issue #{number} changed while its copy was being published: the copy is closed and not merged; look at the proposal again"
_IS_OVER = ("pull request #{pull}, made for issue #{number}, was closed without merging: the proposal is over in this form and is not "
            "published again; say so on the issue and close it (close)")


class TooMuch(ValueError):
    """An issue that costs more to read than one load may spend (EDIT_REQUESTS, PERMISSION_READS): not read, and said so."""


# ---- reading issues back ----------------------------------------------------
def _login(node: dict) -> str:
    return (node.get("author") or {}).get("login") or ""


def _current(node: dict) -> list:
    """The text of a comment as it stands, as a list that is empty when someone other than its author edited it last."""
    return [] if handover_run.edited_by_other(node, _login(node)) else [node.get("body") or ""]


def _own(node: dict, author: str) -> list:
    """`author`'s own versions of a text, the newest first (as the API lists them): a
    version by any other editor, or by none that can be named (a deleted account), is
    passed over. The text itself when it was never edited; [] when no version is theirs."""
    edits = node["userContentEdits"]["nodes"]
    if not edits:
        return [node.get("body") or ""]
    return [e["diff"] for e in edits if (e.get("editor") or {}).get("login") == author and e.get("diff") is not None]


def original(node: dict, author: str) -> str:
    """The latest version in which `author` wrote a proposal or image data; the version
    that took it out of sight again is not it."""
    mine = _own(node, author) or [node.get("body") or ""]
    marked = [d for d in mine if MARK_RE.search(d) or has_image_data(d)]
    return (marked or mine)[0]


def _decision(comment: dict) -> tuple:
    """What a comment decides, read in its current form, which counts only when the one who edited it last is its author or
    nobody: ((the commit id of an OK, the digest of the words it was given for) or None, whether it hands the proposal back). A comment
    someone else edited last decides nothing."""
    own = _current(comment)
    text = (own[0] if own else "").strip()
    given = OK_RE.fullmatch(text)
    return given and given.groups(), text.startswith(RETURNED)


def _rest(first: dict, ask) -> list:
    """Every node of something GitHub answers a page at a time, from its first page on:
    `ask(cursor)` gives the page after, or None when the thing is gone meanwhile."""
    nodes, page = list(first["nodes"]), first
    while page and page["pageInfo"]["hasNextPage"]:
        page = ask(page["pageInfo"]["endCursor"])
        nodes += page["nodes"] if page else []
    return nodes


def _whole(gh: GitHub, repo: str, issue: dict, comments: list) -> list:
    """Read the histories of an issue and its comments to their end: the version with the
    data, or a comment's author's own version, may stand on any page. The proposal's texts (the issue's, its author's comments)
    come first and are read whole, or the issue is not read (`TooMuch`); anyone else's comment is read with what is left of
    EDIT_REQUESTS, and one that is not read to its end is that comment's matter alone: returned are the `databaseId`s of those."""
    again = lambda query, **place: gh.gql(query, repo, num=issue["number"], **place)["repository"]["issue"]      # noqa: E731
    author, spent, unread = _login(issue), [], []

    def counted(ask, node):
        def go(at):
            if len(spent) >= EDIT_REQUESTS:
                if node is issue or _login(node) == author:
                    raise TooMuch(f"issue #{issue['number']} needs more than {EDIT_REQUESTS} further requests to read its edit histories: "
                                  "it is not read here; for a person to look at on GitHub")
                unread.append(node["databaseId"])
                return None
            spent.append(at)
            return ask(at)
        return go
    for node, ask in [(issue, lambda at: (again(EDITS_Q, edits=at) or {}).get("userContentEdits"))] + sorted([
            (c, lambda at, c=c: (gh.gql(COMMENT_EDITS_Q, id=c["id"], edits=at)["node"] or {}).get("userContentEdits")) for c in comments],
            key=lambda one: _login(one[0]) != author):
        node["userContentEdits"] = {"nodes": _rest(node["userContentEdits"], counted(ask, node)), "pageInfo": {"hasNextPage": False}}
    return unread


def _loaded(gh: GitHub, repo: str, issue: dict, comments: list, decisions: bool = True) -> dict:
    """An issue with its original texts, its text for people ("description") and what it
    is. Nothing here is a label: `pulls`
    are the pull requests GitHub ties to the issue, `returned` says that one of the city's
    people handed it back in a comment. Histories and tied pull requests are read to their
    end first: the city's pull request, too, may stand on any page. `decisions` False leaves the
    city's people's lines unread (`returned` and `ok` are None then, and the state does not know of a return):
    reading them asks GitHub who is of the city, which the token of the run on the issue may not."""
    number, author = issue["number"], _login(issue)
    again = lambda query, **place: gh.gql(query, repo, num=number, **place)["repository"]["issue"]      # noqa: E731
    unread = _whole(gh, repo, issue, comments)
    texts = [original(issue, author)] + [original(c, author) for c in comments if _login(c) == author]
    # Image data in a comment that is not the proposal's own: anyone else's, or the proposer's besides the data blocks of a
    # proposal (without a mark, the proposer's image data is the issue itself, off-format); and a comment that may hold some unread
    marked = bool(MARK_RE.search(texts[0]))
    foreign = [c["databaseId"] for c in comments
               if c["databaseId"] in unread or (_login(c) != author and has_image_data(original(c, _login(c))))
               or (_login(c) == author and marked and has_image_data(DATA_RE.sub("", original(c, author))))]
    read = parse(texts)
    # A proposal is read in its current form by its last editor: a text of it (the issue's, a data comment of the proposer's)
    # that someone else edited last makes the issue no proposal to read. The history above still serves the clean-up.
    other = next(filter(None, [handover_run.edited_by_other(issue, author)] + [handover_run.edited_by_other(c, author) for c in comments if _login(c) == author]), None)
    seen = {"kind": TEXT, "why": EDITED.format(login=other), "meta": None, "cargo": None} if other else read
    head = (seen["meta"] or {}).get("head", "")
    words = words_of(issue["title"], texts[0], seen["meta"])
    said = _screened(gh, repo, comments, author, number, words, head) if decisions else {"ok": None, "returned": None, "reworded": None}
    pulls = handover_pull_request.ours(number, issue, lambda at: again(TIED_Q, tied=at))
    pull = next((pull for state in (MERGED, OPEN, CLOSED) for pull in reversed(pulls) if pull["state"] == state), None)
    # the run's results: a comment in its current form (its writer's, or nobody's but its writer's), with what GitHub says of the writer
    written = [(own[0], _login(c), (c.get("author") or {}).get("__typename") or "") for c in comments for own in [_current(c)] if own]
    result = handover_run.result(written, head) if head else None
    closed = issue["state"] == "CLOSED"
    return {"number": number, "id": issue["id"], "words": words,
            "head": head, "kind": seen["kind"], "why": seen["why"], "cargo": seen["cargo"],
            "author": author, "author_id": (issue.get("author") or {}).get("databaseId"), "pulls": [one["number"] for one in pulls],
            "returned": said["returned"], "ok": said["ok"], "reworded": said["reworded"], "texts": texts, "foreign": foreign,
            "abandoned": closed and not pulls and read["kind"] != TEXT, "closed": closed,
            "defect": closed and (issue.get("stateReason") or "").lower() == handover_run.NOT_PLANNED and handover_run.closes(result),
            "result": result, "pull": pull and {name: pull[name] for name in ("number", "url", "state")},
            "over": not closed and bool(pull) and pull["state"] == CLOSED,
            "state": handover_run.stands(pull=pull and pull["state"], returned=bool(said["returned"]), unfinished=seen["kind"] == INCOMPLETE,
                                         outcome=result and result["outcome"], created=issue.get("createdAt") or "")}


def _read(gh: GitHub, repo: str, number: int) -> tuple:
    """One issue's first page and every page of its comments."""
    first, comments, after = None, [], None
    while True:
        page = gh.gql(ISSUE_Q, repo, num=number, after=after)["repository"]["issue"]
        if page is None:
            raise GitHubError(404, f"no issue #{number}")
        first = first or page
        comments += page["comments"]["nodes"]
        if not page["comments"]["pageInfo"]["hasNextPage"]:
            return first, comments
        after = page["comments"]["pageInfo"]["endCursor"]


def load(gh: GitHub, repo: str, number: int, decisions: bool = True) -> dict:
    """One issue, with every page of its comments. `decisions` False: without the city's people's lines (see `_loaded`), for the run
    on the issue, which judges a commit and needs nobody's OK."""
    return _loaded(gh, repo, *_read(gh, repo, number), decisions)


def _issues(gh: GitHub, repo: str, states: list, since: "str | None" = None, skipped: "list | None" = None):
    """Every issue in one of `states` (updated at or after `since`, when given), read back.
    One query reads a page of issues with their comments and histories; only an issue with
    more than a page of comments is read alone. An issue that costs too much to read (`TooMuch`) is left out of the
    list, and (its number, why) is put into `skipped`: one account's issue does not stop the list for everyone."""
    cursor = None
    while True:
        page = gh.gql(LIST_Q, repo, cursor=cursor, after=None, states=states, since=since)["repository"]["issues"]
        for issue in page["nodes"]:
            more = issue["comments"]["pageInfo"]["hasNextPage"]
            try:
                got = load(gh, repo, issue["number"]) if more else _loaded(gh, repo, issue, issue["comments"]["nodes"])
            except TooMuch as exc:
                (skipped if skipped is not None else []).append((issue["number"], str(exc)))
                continue
            yield got
        if not page["pageInfo"]["hasNextPage"]:
            return
        cursor = page["pageInfo"]["endCursor"]


def intake_list(gh: GitHub, repo: str, now: "float | None" = None, closed: bool = True, skipped: "list | None" = None) -> "tuple[list, list, list]":
    """(what the intake has to deal with, what is still to clean up, what is published and waits for
    its merge), each the newest first.

    To deal with: the open issues that hold a proposal or image data and have no pull
    request yet, and those whose pull request was closed without merging ("over": to say
    so on the issue and close it). The intake closes nothing that nobody took up: a proposal stays
    here until it is taken up or an admin deletes it; the run on the issue closes one for which it wrote `failure` (that is "defect" below).

    To clean up: issues that are taken up or closed and still hold what only an admin can
    remove: a comment with image data that is not the proposal's ("foreign"), or, closed and never
    taken up, a proposal or image data in the edit history ("abandoned"). Closed issues
    are read as far back as CLEANUP_DAYS: those updated since.

    To merge: the open issues of a published proposal whose pull request is open.

    `closed=False` leaves the closed issues unread (nothing is then to clean up of what is closed): the
    screen of the city's people has no use for them. An issue that costs too much to read is not on the lists; (its number, why)
    is put into `skipped` when a list is given.

    On none: what is done. A proposal the run closed for a defect ("defect") is done as
    a merged one is: the proposer proposes again."""
    waiting, cleanup, published = [], [], []
    back = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime((time.time() if now is None else now) - CLEANUP_DAYS * 86400))
    for states, since in ((["OPEN"], None), (["CLOSED"], back))[:1 + closed]:
        for got in _issues(gh, repo, states, since, skipped):
            if not got["over"] and ((got["abandoned"] and not got["defect"]) or (got["foreign"] and (got["pulls"] or since))):
                cleanup.append(got)
            elif not since and (got["over"] or not got["pulls"]) and (got["kind"] != TEXT or got["foreign"]):
                waiting.append(got)
            elif not since and got["pull"] and got["pull"]["state"] == OPEN and got["kind"] == PROPOSAL:
                published.append(got)
    newest_first = lambda issues: sorted(issues, key=lambda got: -got["number"])      # noqa: E731
    return newest_first(waiting), newest_first(cleanup), newest_first(published)


# ---- people's decisions: OK, publish, merge, return, close, delete ----------------
def _screened(gh: GitHub, repo: str, comments: list, proposer: str, number: int = 0, words: "dict | None" = None, head: str = "") -> dict:
    """What the city's people wrote about a proposal: {"ok": {commit id: [logins]}, "reworded": [logins of the OKs for words that
    are not the issue's now], "returned": handed back}. An OK counts for the commit it names while the digest it carries is that of
    the issue's title and text now (`words`). Never the proposer's own words, and each comment in its
    author's latest own version: what someone else made of it is not theirs. Whose words
    they are is asked only of those who wrote a decision."""
    ok: dict = {}
    returned, known, reworded = False, {}, set()
    for comment in comments:
        login, (token, back) = _login(comment), _decision(comment)
        if (token or back) and login and login != proposer:      # no login: a deleted account, of nobody's
            if login not in known:
                if len(known) >= PERMISSION_READS:
                    raise TooMuch(f"issue #{number}: more than {PERMISSION_READS} accounts wrote an OK or a return: it is not read here; "
                                  "for a person to look at on GitHub")
                known[login] = of_the_city(gh, repo, login)
            if known[login] and token:
                if words is None or token[1] == words_digest(token[0], words["title"], words["text"]):
                    ok.setdefault(token[0], set()).add(login)
                elif token[0] == head:
                    reworded.add(login)
            returned = returned or (known[login] and back)
    return {"ok": {token: sorted(logins) for token, logins in ok.items()}, "returned": returned, "reworded": sorted(reworded - set(ok.get(head, [])))}


def _held_back(got: dict) -> "str | None":
    """Why a proposal gets no OK and is not published or merged as it stands on its issue; None
    when the run's newest result for its commit is `success` and the issue is open. Closed is
    closed: no result on a closed issue counts, so that none can count by mistake (a newer
    `failure` deleted, an older `success` left)."""
    if got["closed"]:
        return _IS_CLOSED.format(number=got["number"])
    if handover_run.passed(got["result"]) != got["head"]:
        return _NOT_PASSED[got["result"]["outcome"] if got["result"] else ""].format(number=got["number"])
    return None


def publish(gh: GitHub, repo: str, number: int, reviewed: str, gate, more: "int | None" = None, seen: "str | None" = None) -> dict:
    """Give this account's OK for the commit that was looked at and, once as many people
    of the city as the city asks for have given theirs, publish it: hand it to the pull
    request stage.

    The gate is the run on the issue: its newest result for the commit must be `success`
    and the issue open (`_held_back`), asked before the OK and again before the publication.

    How many is the city's to say, not the publisher's: the number of its declaration (the
    receiving hands it over), NEEDED when the declaration does not say. `more` is the
    publisher's own number: it can ask for more people and never for fewer than the city.

    `gate` is the receiving on this computer (GATE): it takes the commit in to push it, and
    a commit it refuses gets no OK either. What is handed over is laid down in
    handover_pull_request.py: the pull request is the fair copy, its text the closing line
    and the proposer's text.
    With a pull request, the last OK also asks GitHub to merge it once its check has passed (`_merge_by_itself`).
    The OK written holds for the commit and the words it saw: the issue's title and text as they are now (handover_reply.ok_line); with
    `seen` (the digest of the words the person was shown, handover_reply.words_digest) it is refused when the words are not those, and the
    person looks again. Others' OKs for words that changed since do not count; "reworded" names them.
    A copy that is open for this commit without auto-merge (GitHub refused it after the copy was made) is not "already taken up": the
    publication goes through the same OK and count, makes no second copy, takes the title and text a fresh copy would have (once complete) and asks
    again (`_published`); a copy with auto-merge on, or a merged one, is.
    Returns {"pull", "looked", "needed", "reworded"}, and with a pull request "url", "merge" and "why" (as `_merge_by_itself`
    says); "pull" is None while OKs are missing."""
    if more is not None and more < 1:
        raise ValueError(f"how many people must look is 1 or more, not {more}")
    got = load(gh, repo, number)
    me = gh.rest("GET", "/user")["login"]
    taken = got["pull"] or {"number": 0}
    unfinished = bool(got["pulls"] and not got["over"] and taken.get("state") == OPEN and got["head"] == reviewed
                      and (_open_copy(gh, repo, number, reviewed) or {}).get("number") == taken["number"] and not _pull(gh, repo, taken["number"])["auto"])
    for wrong, why in ((got["over"], _IS_OVER.format(pull=taken["number"], number=number)),
                       (got["pulls"] and not unfinished, f"already taken up: pull request #{taken['number']}"),
                       (got["kind"] != PROPOSAL, f"issue #{number} cannot be published (kind: {got['kind']}{(', ' + got['why']) * bool(got['why'])})"),
                       (got["returned"], _HANDED_BACK),
                       (me == got["author"], "a proposal is looked at and published by someone other than its proposer"),
                       (not gh.rest("GET", f"/repos/{repo}")["permissions"].get("push"),
                        "only people who may write to the city repository publish a proposal"),
                       (got["head"] != reviewed or _unseen(got, seen), "the proposal changed after it was shown; look at it again"),
                       (_held_back(got), _held_back(got))):
        if wrong:
            raise ValueError(why)
    with gate(got) as (push, asked):
        needed = max(asked or NEEDED, more or 0)
        now = load(gh, repo, number)                            # asked again: the receiving took its time
        if now["head"] == reviewed and now["pull"] and now["pull"]["state"] in (OPEN, MERGED) and not unfinished:
            return _published(gh, repo, number, now, reviewed, needed)      # someone else's last OK was through meanwhile: theirs stands, nothing is pushed or made again
        for wrong, why in ((now["head"] != reviewed or _unseen(now, seen), "the proposal changed after it was shown; look at it again"),
                           (now["over"], _IS_OVER.format(pull=(now["pull"] or {}).get("number"), number=number)),
                           (_held_back(now), _held_back(now)),  # closed or judged anew in the meantime
                           (now["returned"], _HANDED_BACK)):    # handed back in the meantime: no OK, no publication
            if wrong:
                raise ValueError(why)
        looked = now["ok"].get(reviewed, [])
        if me not in looked and len(looked) < needed:      # as many have given theirs as are asked for: this is the publication that failed after the last OK, completed, no line of its own
            gh.comment(repo, number, ok_line(reviewed, now["words"]["title"], now["words"]["text"]))
            looked = sorted([*looked, me])
        reworded = [login for login in now["reworded"] if login not in looked]       # whose old OK is for other words and who gave none since
        words = {"title": handover_pull_request.title(now["words"]), "body": handover_pull_request.description(number, now["words"])}
        if unfinished:      # the copy exists: the same OK and count as above, then only GitHub is asked again (no push, no second copy)
            return _published(gh, repo, number, {**now, "ok": {**now["ok"], reviewed: looked}, "reworded": reworded}, reviewed, needed, me, words)
        if len(looked) < needed:
            return {"pull": None, "looked": looked, "needed": needed, "reworded": reworded}
        branch = handover_pull_request.branch(number, reviewed)
        push(branch)
        by_another = False
        try:
            pull = gh.rest("POST", f"/repos/{repo}/pulls", {**words, "head": branch, "base": handover_pull_request.BASE})
        except GitHubBusy:           # GitHub asked for more waiting than the action allows: it ends here, and the caller says so
            raise
        except GitHubError:
            # GitHub takes one pull request for a branch: if someone else published the
            # proposal in the same moment, theirs stands. Theirs is one that is tied to the
            # issue; any other on this branch would leave the issue in the intake for ever.
            there = gh.rest("GET", f"/repos/{repo}/pulls?state=open&head={repo.split('/')[0]}:{branch}")
            if not there:
                raise
            pull = next((one for one in there if handover_pull_request.tied(number, one.get("body"))), None)
            by_another = pull is not None
            if pull is None:
                raise ValueError(f"pull request #{there[0]['number']} is open for the branch {branch} and is not tied to issue "
                                 f"#{number}: for a person to put right (close it, or put the line "
                                 f"'{handover_pull_request.closes_line(number)}' into its text)") from None
    return {"pull": pull["number"], "url": pull.get("html_url"), "looked": looked, "needed": needed, "reworded": reworded,
            **(_merge_by_itself(gh, repo, number, pull, reviewed, looked, needed, me) if not (by_another and _pull(gh, repo, pull["number"])["auto"]) else {"merge": "auto"})}


def _published(gh: GitHub, repo: str, number: int, now: dict, reviewed: str, needed: int, me: "str | None" = None, words: "dict | None" = None) -> dict:
    """What `publish` answers to one who finds the proposal published already (the issue as just read): the copy that stands, and how it
    goes on. Its auto-merge, once on, is not asked again: the second request would put its own list of who looked in place of the first's.
    `words` (completing an unfinished copy): the title and body a fresh copy would get; an open copy that has others takes them before
    auto-merge is asked, and when GitHub refuses that, auto-merge is not asked: the copy waits, with GitHub's reason."""
    pull, looked = now["pull"], now["ok"].get(reviewed, [])
    said = {"pull": pull["number"], "url": pull["url"], "looked": looked, "needed": needed, "reworded": now["reworded"]}
    if pull["state"] == MERGED or _pull(gh, repo, pull["number"])["auto"]:
        return {**said, "merge": "merged" if pull["state"] == MERGED else "auto"}
    if len(looked) < needed:      # published by someone else's last OK, and more are asked for now: GitHub is asked nothing
        return {**said, "merge": "waits", "why": f"{len(looked)} of {needed} have given their OK"}
    there = gh.rest("GET", f"/repos/{repo}/pulls/{pull['number']}")
    if words and there.get("state") == "open" and {key: there.get(key) for key in words} != words:
        try:
            gh.rest("PATCH", f"/repos/{repo}/pulls/{pull['number']}", words)
        except GitHubBusy:           # GitHub asked for more waiting than the action allows: it ends here, and the caller says so
            raise
        except GitHubError as exc:      # the OKs are for the new words: no auto-merge for the old ones; a later publication tries again
            return {**said, "merge": "waits", "why": str(exc)}
    return {**said, **_merge_by_itself(gh, repo, number, there, reviewed, looked, needed, me)}


def _unseen(got: dict, seen: "str | None") -> bool:
    """Whether the words (title and text) that go into the pull request are not those a person was shown (`seen`: their digest)."""
    return seen is not None and seen != words_digest(got["head"], got["words"]["title"], got["words"]["text"])


def _merge_text(pull: int, repo: str, number: int, head: str, looked: list) -> tuple:
    """(the first line, the message) of the merge commit: the one owner, for the merge by hand and for GitHub's own."""
    return (handover_pull_request.merge_title(pull, repo.split("/")[0], number, head), handover_pull_request.merge_message(looked))


def _own_address(gh: GitHub) -> str:
    """The noreply address of the account that asks GitHub for a merge. ValueError when it has none: no merge is asked without it."""
    user = gh.rest("GET", "/user")
    address = noreply(user.get("login"), user.get("id"))
    if address is None:
        raise ValueError("GitHub names no account id for this token, so it has no noreply address: no merge is asked")
    return address


def _merge_by_itself(gh: GitHub, repo: str, number: int, pull: dict, head: str, looked: list, needed: int, me: "str | None" = None) -> dict:
    """After the last OK nobody decides any more: ask GitHub to merge the copy once its check has passed (auto-merge, as a merge
    commit with `_merge_text`). Right before it asks, the issue is read once more: handed back or closed meanwhile, or changed (another commit,
    the run's result no longer passing this one, or fewer than `needed` OKs standing for it: the OKs are bound to the words, so other words
    drop them; `me`, who has just written a line, is counted though that line may not be read back yet), the copy is closed instead and
    ValueError says so (the person who wrote the line did not know of the copy). A copy that has nothing to wait for (GitHub's `mergeStateStatus` is CLEAN and its check has passed already)
    is merged at once, as `merge` does. {"merge": "auto" | "merged" | "waits", "why"}: "waits" when GitHub would not, for whatever
    reason (the repository does not allow auto-merge, the token may not): the copy stays published, and shows as stuck (`stuck`);
    GitHub's words are shown to the person and not read."""
    try:
        again = load(gh, repo, number)
    except GitHubBusy:           # GitHub asked for more waiting than the action allows: it ends here, and the caller says so
        raise
    except GitHubError as exc:      # the copy exists: a failed re-read is "waits" too
        return {"merge": "waits", "why": str(exc)}
    if again["returned"] or (again["closed"] and (again["pull"] or {}).get("state") != MERGED):
        _take_back(gh, repo, number, head)
        raise ValueError(_RETURNED_WHILE.format(number=number, what="handed back" if again["returned"] else "closed"))
    standing = set(again["ok"].get(head, [])) | ({me} if me in looked else set())
    if again["head"] != head or (not again["closed"] and _held_back(again)) or len(standing) < needed or not set(looked) - {me} <= set(again["ok"].get(head, [])):
        _take_back(gh, repo, number, head)
        raise ValueError(_CHANGED_WHILE.format(number=number))
    try:
        title, body = _merge_text(pull["number"], repo, number, head, looked)      # inside: a fault here, after the copy exists, is "waits"
        there = _pull(gh, repo, pull["number"])
        if there["state"] == CLEAN and there["check"] == PASSED:      # CLEAN with the check not passed (nothing requires it): GitHub is asked below
            merge(gh, repo, number, needed)
            return {"merge": "merged"}
        gh.gql(AUTO_MERGE_Q, id=pull["node_id"], head=head, title=title, body=body, email=_own_address(gh))      # also for UNKNOWN: GitHub merges when it can
        return {"merge": "auto"}
    except GitHubBusy:
        raise
    except (GitHubError, ValueError) as exc:
        return {"merge": "waits", "why": str(exc)}


def _pull(gh: GitHub, repo: str, pull: int) -> dict:
    """A published pull request as GitHub holds it: {"state": mergeStateStatus, "conflict", "auto" (auto-merge is on), "check": PENDING |
    PASSED | FAILED_CHECK}. The check is the pull request's one check run by its name: none yet, or not completed, is pending; completed
    with success is passed; completed with anything else is failed."""
    there = gh.gql(PULL_Q, repo, num=pull)["repository"]["pullRequest"] or {}
    suites = ((((there.get("commits") or {}).get("nodes") or [{}])[0].get("commit") or {}).get("checkSuites") or {}).get("nodes") or []
    runs = [run for suite in suites for run in (suite.get("checkRuns") or {}).get("nodes") or []]
    last = runs[-1] if runs else {}
    check = PENDING if last.get("status") != "COMPLETED" else PASSED if last.get("conclusion") == "SUCCESS" else FAILED_CHECK
    return {"state": there.get("mergeStateStatus"), "conflict": there.get("mergeable") == "CONFLICTING", "auto": bool(there.get("autoMergeRequest")), "check": check}


def stuck(gh: GitHub, repo: str, pull: int) -> dict:
    """Whether a published copy cannot go on by itself, of what GitHub says of it: {"stuck": "" | "check-failed" | "conflict" |
    "auto-merge-off", "mergeable": its check has passed and it has no conflict (the merge by hand is of use)}."""
    there = _pull(gh, repo, pull)
    why = "check-failed" if there["check"] == FAILED_CHECK else "conflict" if there["conflict"] else "" if there["auto"] else "auto-merge-off"
    return {"stuck": why, "mergeable": there["check"] == PASSED and not there["conflict"]}


def merge(gh: GitHub, repo: str, number: int, asked: "int | None" = None) -> dict:
    """Merge the pull request made for a proposal, as a merge commit that says who looked:
    its first line is GitHub's own and its message names those whose OK counts for the
    commit (handover_pull_request.merge_title, merge_message). The proposer's commit goes
    in unchanged.

    Refused here: a closed issue, an issue without an open pull request of its own, a
    proposal handed back, a pull request that is not the fair copy of what the run passed
    (handover_pull_request.fair_copy: its branch, its head, the run's result), and OKs
    that are missing: as many as the city asks for (`asked`, the number of its
    declaration; NEEDED when it does not say), and a copy whose check has not passed (`stuck` reads it). Whatever else holds a merge back (an
    approval the repository's rules ask for, a main that moved) is GitHub's to say: its
    answer ends the merge. Returns {"pull", "looked", "sha": the merge commit}."""
    got = load(gh, repo, number)
    pull = got["pull"] if got["pull"] and got["pull"]["state"] == OPEN else None
    for wrong, why in ((got["closed"], _IS_CLOSED.format(number=number)),
                       (got["over"], _IS_OVER.format(pull=(got["pull"] or {}).get("number"), number=number)),
                       (not pull, f"issue #{number} has no open pull request made for it: only a published proposal is merged"),
                       (got["returned"], _HANDED_BACK)):
        if wrong:
            raise ValueError(why)
    there = gh.rest("GET", f"/repos/{repo}/pulls/{pull['number']}")
    head, base = there["head"], there["base"]
    from_a_fork = (head.get("repo") or {}).get("full_name") != base["repo"]["full_name"]
    why = handover_pull_request.fair_copy(number, head["ref"], from_a_fork, head["sha"], handover_run.passed(got["result"]))
    if why:
        raise ValueError(f"pull request #{pull['number']} is not merged: {why}")
    looked, needed = got["ok"].get(head["sha"], []), asked or NEEDED
    if len(looked) < needed:
        raise ValueError(f"pull request #{pull['number']} is not merged: {len(looked)} of {needed} have given their OK for its commit "
                         f"({', '.join(looked) or 'nobody'})")
    if not stuck(gh, repo, pull["number"])["mergeable"]:         # the tool does not lean on the repository's rules: the check must have passed
        raise ValueError(f"pull request #{pull['number']} is not merged: its check has not passed, or it cannot be merged because main moved")
    title, message = _merge_text(pull["number"], repo, number, head["sha"], looked)
    done = gh.gql(MERGE_Q, id=there["node_id"], head=head["sha"], title=title, body=message, email=_own_address(gh))
    commit = (((done or {}).get("mergePullRequest") or {}).get("pullRequest") or {}).get("mergeCommit") or {}
    return {"pull": pull["number"], "looked": looked, "sha": commit.get("oid")}


def _note(written: "dict | None", what: str) -> "str | None":
    """A line for the writer of one of the city's lines when the comment, as GitHub answers
    it, does not say that its writer is of the city (OF_THE_CITY): the proposer's side reads
    that alone. None otherwise."""
    return None if (written or {}).get("author_association") in OF_THE_CITY else _NOT_SHOWN.format(what=what)


def _open_copy(gh: GitHub, repo: str, number: int, head: str) -> "dict | None":
    """The open pull request made for the issue and this commit, as GitHub's own list of pull requests for a branch gives it (not the
    search of an issue's references, which may lag): None when there is none."""
    there = gh.rest("GET", f"/repos/{repo}/pulls?state=open&head={repo.split('/')[0]}:{handover_pull_request.branch(number, head)}")
    return next((one for one in there or [] if handover_pull_request.tied(number, one.get("body"))), None)


def _take_back(gh: GitHub, repo: str, number: int, head: str) -> None:
    """Before a return, a dismissal or a close is written: if the copy of the proposal is open, take its auto-merge off and close it, in this
    order (two mutations GitHub documents; what closing alone does to an auto-merge on the copy it does not say). ValueError, with nothing
    written, when that cannot be done: the copy is being taken in already."""
    copy = _open_copy(gh, repo, number, head)
    if copy is None:
        return
    try:
        if _pull(gh, repo, copy["number"])["auto"]:
            gh.gql(DISABLE_AUTO_MERGE_Q, id=copy["node_id"])
        gh.rest("PATCH", f"/repos/{repo}/pulls/{copy['number']}", {"state": "closed"})
    except GitHubBusy:
        raise
    except GitHubError as exc:
        raise ValueError(_COPY_STAYS.format(number=number, pull=copy["number"], why=str(exc))) from exc


def _drop_branch(gh: GitHub, repo: str, number: int, head: str) -> "str | None":
    """After a return or a close: delete the branch the copy was pushed to, if there is one (GitHub: 422 for a reference that does not exist, which is
    done). A line for the person when it could not be deleted, else None. The pull request's own refs stay with GitHub."""
    name = handover_pull_request.branch(number, head)
    try:
        gh.rest("DELETE", f"/repos/{repo}/git/refs/heads/{name}")
    except GitHubError as exc:
        if exc.status in (404, 422):
            return None
        if isinstance(exc, GitHubBusy):
            raise
        return f"note: the branch {name} could not be deleted ({exc}): delete it on GitHub"
    return None


def forsaken(gh: GitHub, repo: str, pulls: list) -> list:
    """The published copies left open on a closed issue: of `pulls`, the open pull requests as GitHub's REST list gives them, those made
    for an issue (`handover_pull_request.issue_of`, and tied to it) whose issue is closed. [{"number": the issue, "pull"}], the oldest issue
    first. An issue that is gone (deleted) is not asked about here."""
    found = []
    for pull in pulls:
        number = handover_pull_request.issue_of((pull.get("head") or {}).get("ref") or "", ((pull.get("head") or {}).get("repo") or {}).get("full_name") != repo)
        if number is None or pull.get("state", "open") != "open" or not handover_pull_request.tied(number, pull.get("body")):
            continue
        try:
            closed = gh.rest("GET", f"/repos/{repo}/issues/{number}")["state"] == "closed"
        except GitHubError as exc:
            if exc.status not in (404, 410):
                raise
            continue
        if closed:
            found.append({"number": number, "pull": pull["number"]})
    return sorted(found, key=lambda one: one["number"])


def let_go(gh: GitHub, repo: str, number: int, pull: int) -> "str | None":
    """Close a published copy left open on a closed issue (`forsaken`) and delete its branch, as a return does (`_take_back`, `_drop_branch`);
    nothing is written on the issue. Refused when the pull request is no open copy made for the issue or the issue is open; ValueError
    from `_take_back` when the copy is being taken in already. Returns `_drop_branch`'s line."""
    there = gh.rest("GET", f"/repos/{repo}/pulls/{pull}")
    ref, fork = there["head"]["ref"], (there["head"].get("repo") or {}).get("full_name") != repo
    if (handover_pull_request.issue_of(ref, fork) != number or there.get("state") != "open"
            or gh.rest("GET", f"/repos/{repo}/issues/{number}")["state"] != "closed"):
        raise ValueError(f"pull request #{pull} is not an open copy made for issue #{number}, or the issue is open: nothing is done")
    head = ref[len(handover_pull_request.branch(number, "")):]     # the commit as the branch names it, which is all `branch` takes of it
    _take_back(gh, repo, number, head)
    return _drop_branch(gh, repo, number, head)


def _joined(*notes: "str | None") -> "str | None":
    return " ".join(note for note in notes if note) or None


def return_proposal(gh: GitHub, repo: str, number: int, reasons: list) -> "str | None":
    """Hand a proposal back with one or several fixed reasons, as a comment. It stays open, is not
    published any more, and waits for an admin to delete it; the proposer may send it again.
    Returns a line for its writer when the proposer's side will not show the return (`_note`)."""
    if not reasons or not set(reasons) <= set(REASONS):
        raise ValueError(f"a return names one or more of the fixed reasons ({', '.join(REASONS)})")
    got = load(gh, repo, number)
    if got["closed"] or got["returned"]:
        raise ValueError(_IS_CLOSED.format(number=number) if got["closed"] else _HANDED_BACK)
    if got["pulls"] or not got["head"]:
        raise ValueError("only a proposal that is not yet published can be returned")
    _take_back(gh, repo, number, got["head"])               # published since it was read: the copy goes first, then the line
    note = _note(gh.comment(repo, number, RETURNED_LINE.format(reason=reason_text(reasons))), "return")
    _take_back(gh, repo, number, got["head"])               # and once more: a copy made while the line was written (its maker reads the line, or this sees the copy)
    return _joined(note, _drop_branch(gh, repo, number, got["head"]))


def close_unmerged(gh: GitHub, repo: str, number: int) -> "str | None":
    """For a published proposal whose pull request was closed without merging, or is open and stuck (`stuck`: its check
    failed, it conflicts, auto-merge is not on it; the copy is closed first): say so on
    the issue, in the city's fixed line (handover_reply.CLOSED_LINE), and close the issue
    as not planned. The proposal is over in that form; the proposer is told where the
    proposer reads and may propose again. Returns a line for its writer as a return does.
    Someone who may not write to the repository is refused by GitHub when the issue is read
    back (who gave the OKs is asked there), before anything is written."""
    got = load(gh, repo, number)
    open_pull = got["pull"] if got["pull"] and got["pull"]["state"] == OPEN and not got["closed"] else None
    if not got["over"] and not (open_pull and stuck(gh, repo, open_pull["number"])["stuck"]):
        raise ValueError(f"issue #{number} is not an open issue whose pull request was closed without merging, or is stuck: there is "
                         "nothing to say on it and it is not closed here")
    if open_pull and not got["over"]:
        _take_back(gh, repo, number, got["head"])
    me = gh.rest("GET", "/user")["login"]
    mine = [c for c in gh.comments(repo, number) if (c.get("user") or {}).get("login") == me]
    said = mine[-1] if mine and mine[-1]["body"] == CLOSED_LINE else gh.comment(repo, number, CLOSED_LINE)   # a retried close writes it once
    note = _note(said, "line")
    gh.rest("PATCH", f"/repos/{repo}/issues/{number}", {"state": "closed", "state_reason": handover_run.NOT_PLANNED})
    return _joined(note, _drop_branch(gh, repo, number, got["head"]))


def close_earlier(gh: GitHub, repo: str, number: int) -> None:
    """Close an issue that a later send of its sender follows, as not planned, with no comment (its sender sent the proposal
    again, and the tool that did could not close it; the proposal is over in that form). Which issue a later send follows is
    the caller's to know (issue_screen); refused here: an issue that is closed, or has a pull request, or is handed back."""
    got = load(gh, repo, number)
    for wrong, why in ((got["closed"], _IS_CLOSED.format(number=number)), (got["pulls"], f"already taken up: pull request #{(got['pull'] or {}).get('number')}"),
                       (got["returned"], _HANDED_BACK), (got["kind"] != PROPOSAL, f"issue #{number} is no proposal (kind: {got['kind']})")):
        if wrong:
            raise ValueError(why)
    _take_back(gh, repo, number, got["head"])
    gh.rest("PATCH", f"/repos/{repo}/issues/{number}", {"state": "closed", "state_reason": handover_run.NOT_PLANNED})
    _take_back(gh, repo, number, got["head"])
    _drop_branch(gh, repo, number, got["head"])             # best effort: the issue is closed, a branch that stays is for a person to delete


def delete_issue(gh: GitHub, repo: str, number: int, reason: "str | None" = None,
                 wait: int = MAIL_WAIT, sleep=time.sleep) -> None:
    """Delete an issue for good, with its edit history (admin permission). With a reason
    the proposer is told first: the reason is written, and the deletion waits until the
    mail for it is on its way (an issue deleted at once takes the mail with it). Whether
    this account may delete is asked first: nothing is written and no time passes for
    someone who may not."""
    if not gh.rest("GET", f"/repos/{repo}")["permissions"].get("admin"):
        raise GitHubError(403, "only an admin of the city repository deletes an issue")     # as GitHub would say in the end
    try:                     # an issue that does not exist is done: the purpose is that it is gone (also when a retry finds it gone)
        node = gh.rest("GET", f"/repos/{repo}/issues/{number}")["node_id"]
        if reason:
            gh.comment(repo, number, REMOVED_LINE.format(reason=REASONS[reason]))
            sleep(wait)
        try:
            gh.gql(DELETE_Q, id=node)
        except GitHubError as exc:
            if not exc.unanswered:
                raise
            gh.rest("GET", f"/repos/{repo}/issues/{number}")      # a write is not sent again: whether it arrived is asked; gone is done (404, 410 below), else the error stands
            raise
    except GitHubError as exc:
        if exc.status not in (404, 410):     # not found; gone (GitHub's answer for an issue that was deleted)
            raise
