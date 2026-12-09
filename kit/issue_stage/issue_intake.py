# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Issue stage: the city's staff at work on GitHub.

Reads what senders handed over (handover_issue.py) back from the issues' edit
histories, with what the run on the issue wrote there (handover_run.py), and writes
down what the city's staff decide: an OK, a return, a deletion, the publication, by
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
its state, the run's result, the comments of the city's staff and the pull request
GitHub ties to it.
"""
from __future__ import annotations

import functools
import itertools
import time

from interfaces import handover_pull_request, handover_run
from shared.gh_client import MAIL_WAIT, GitHub, GitHubBusy, GitHubError, of_the_city      # of_the_city: the one test of who the city's staff are (the hub reads it here)
from interfaces.handover_issue import DATA_RE, INCOMPLETE, MARK_RE, PROPOSAL, REASON_ANCHOR, REASON_HEADING, TEXT, TEXT_LIMIT, has_image_data, own_version, parse, words_of
from issue_stage.issue_publishable import noreply
from issue_stage.issue_showing import CROWDED, Refused, Said
from interfaces.handover_reply import CLOSED_LINE, OF_THE_CITY, OK_RE, REASONS, REMOVED_LINE, RETURNED, RETURNED_LINE, ok_line, reason_text, words_digest

# An edit history, a page of it: the newest version first. No history has a fixed length: `_histories` reads each to its end.
_EDITS = "userContentEdits(first:%d%s){pageInfo{hasNextPage endCursor} nodes{editor{login __typename} diff}}"
_ISSUE = """
  id number title state stateReason createdAt author{login ... on User{databaseId}} editor{login __typename}
  """ + handover_pull_request.TIED + _EDITS % (50, "") + """
  comments(first:100,after:$after){totalCount pageInfo{hasNextPage endCursor} nodes{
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
# The merge, by one of the city's staff: the one merge there is (the kit asks GitHub for no auto-merge: GitHub refuses one that carries the
# noreply address). A GraphQL mutation because GitHub's REST merge takes no address for the merge commit. It carries the acting
# account's noreply address (`_own_address`), so that the address GitHub would otherwise choose stays out of the history.
MERGE_Q = ("mutation($id:ID!,$head:GitObjectID!,$title:String!,$body:String!,$email:String!){mergePullRequest(input:{pullRequestId:$id,"
           "mergeMethod:MERGE,expectedHeadOid:$head,commitHeadline:$title,commitBody:$body,authorEmail:$email}){pullRequest{mergeCommit{oid}}}}")
NO_AUTO_MERGE_Q = "mutation($id:ID!){disablePullRequestAutoMerge(input:{pullRequestId:$id}){clientMutationId}}"
# A published pull request as GitHub holds it now (one owner of reading it, `stuck`): whether it conflicts, and its one check run by name
# (`handover_pull_request.CHECK`): status and conclusion, as GitHub documents them. No text of GitHub's is matched anywhere.
PULL_Q = ("query($owner:String!,$name:String!,$num:Int!){repository(owner:$owner,name:$name){pullRequest(number:$num){"
          "mergeable commits(last:1){nodes{commit{checkSuites(first:20){nodes{"
          "checkRuns(first:5,filterBy:{checkName:\"" + handover_pull_request.CHECK + "\"}){nodes{status conclusion}}}}}}}}}}")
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
# owner as the proposer's list, so that the city's screen and the proposer's list say the same of it (a reading that counts no decisions
# knows of no return); None for a crowded issue without a pull request (its result and its returns were not read: how it stands is not known).
# "crowded": the issue holds more conversation than is read of one (COMMENTS, PERMISSION_READS): none of it is read, so "ok", "reworded", "foreign" are
# empty, "returned" is False and "result" None, whatever stands there; it is the proposal it is, and nothing is published or merged of it.
GOT = ("number", "id", "author", "author_id", "words", "head", "kind", "why", "cargo", "pulls", "returned", "reworded", "texts", "foreign",
       "abandoned", "closed", "defect", "result", "pull", "over", "ok", "state", "crowded")
OWN = ("id", "pulls", "pull", "ok", "state", "reworded")
# What `publish` is handed as `gate`, the receiving on this computer: `with gate(got) as (push, asked):`. Entering
# receives the proposal and judges it here, and raises ValueError for what it refuses; `push(branch)` then puts
# the commit, unchanged, on that branch of the city repository. Which branch is this module's matter, not the gate's.
# `asked` is how many people the city's declaration asks for, None when it does not say: the gate reads the
# declaration (it reads git), this module does not. The gate that decides is another: the run's result on the issue.
GATE = "with gate(got) as (push, asked): push(branch)"
OPEN, MERGED, CLOSED = "OPEN", "MERGED", "CLOSED"      # a pull request's state, as handover_pull_request.ours gives it
NEEDED = 2           # how many of the city's staff look before a proposal is published, unless the city says otherwise
CLEANUP_DAYS = 90    # how far back closed issues are read for what is still to clean up: those updated in so many days
# What is read of an issue, in two parts.
# THE PROPOSAL is its author's own texts and nothing else: the issue's text and its author's comments among the issue's first 100, where a
# send writes them (at most handover_issue.MAX_TEXTS texts), each with its edit history. What the issue is, whether it is whole, its commit
# and its data come from these alone: a fixed place and amount, and nobody else can add to it. Its histories may cost EDIT_REQUESTS further
# requests (a page of a history each); only the proposer can spend them, and past that the issue is not read (`TooMuch`).
# THE CONVERSATION, every comment, is no part of the proposal: no comment changes whether the proposal is whole. It is read for what the
# city's staff decided, for the run's result and for the clean-up, up to COMMENTS comments and up to PERMISSION_READS accounts, the
# proposer aside, whose comment reads as an OK or a return; an issue that holds more of either stays the proposal it is, with its
# conversation unread ("crowded"). The histories of its comments get what the proposal left of EDIT_REQUESTS; a comment not read to its
# end is that comment's matter alone ("foreign").
# Who is of the city is asked of GitHub for one account at a time (gh_client.of_the_city), each account once for a load, and never read
# from a comment. A reading that counts no decisions (`load` with `decisions` False) asks about nobody: of the conversation it reads the
# run's result alone, up to COMMENTS comments, and no history of a comment that is not the proposal's.
EDIT_REQUESTS = 40
PERMISSION_READS = 25
COMMENTS = 1000
_HANDED_BACK = "returned: it has to be sent again"
# `why` of an issue that is no proposal to be read because someone other than its proposer edited its text last.
EDITED = ("the text of this issue was last edited by {login}, not by its proposer: it is read as no proposal; "
          "the proposer's own next edit of it makes it the proposer's again")
_NOT_SHOWN = ("note: the proposer's side will not show this {what} as the city's: GitHub does not name you on it as an owner, "
              "a member or a collaborator (your membership of the organisation is not public, or you are no collaborator "
              "of the repository)")
# Why a proposal gets no OK and is not published or merged, by how the run stands for its commit ("": no result yet); its code
# (handover_screen.SAID) by the same key.
_NOT_PASSED_CODE = {"": "run-none", handover_run.FAILURE: "run-failure", handover_run.ERROR: "run-error"}
_NOT_PASSED = {
    "": "the run on issue #{number} has written no result for this commit yet: no OK and no publication before it has passed",
    handover_run.FAILURE: "the run on issue #{number} found something to put right in this commit: no OK and no publication; the proposer proposes again",
    handover_run.ERROR: "the run on issue #{number} could not finish judging this commit: no OK and no publication. " + handover_run.NOTHING_FOLLOWS,
}
_TAKEN_UP = "already taken up: pull request #{pull}"
_CHANGED = "the proposal changed after it was shown; look at it again"
_IS_CLOSED = "issue #{number} is closed: a closed proposal gets no OK and is not published or merged"
_COPY_STAYS = ("the published copy of issue #{number} (pull request #{pull}) could not be taken back ({why}): it is already being taken in, "
               "or GitHub did not answer; nothing was written on the issue")
_IS_OVER = ("pull request #{pull}, made for issue #{number}, was closed without merging: the proposal is over in this form and is not "
            "published again; say so on the issue and close it (close)")


class TooMuch(Refused):
    """A proposal whose own edit histories cost more to read than one load may spend (EDIT_REQUESTS): not read, and
    said so. `head`: the commit of the proposal when the issue is known to be a whole one from what was read of its `texts` (the issue
    and its author's comments, in their order, as far as their histories were read when the reading stopped), "" for any other: only a
    whole issue is a proposal, and by its commit the run on the issue says that it could not finish (issue_run). Known means: the texts
    before the first whose own version the unread rest of its history could change (`_settled`) are a whole proposal by themselves;
    no later text changes that (handover_issue.parse takes each part where it stands first)."""

    def __init__(self, why: str, texts: list = ()):
        super().__init__("too-much", "{why}", why=why)
        author = _login(texts[0]) if texts else ""
        read = parse([original(node, author) for node in itertools.takewhile(lambda node: _settled(node, author), texts)])
        whole = read["kind"] == PROPOSAL and not any(handover_run.edited_by_other(node, author) for node in texts)
        self.head = read["meta"]["head"] if whole else ""


# ---- reading issues back ----------------------------------------------------
def _login(node: dict) -> str:
    return (node.get("author") or {}).get("login") or ""


def _current(node: dict) -> list:
    """The text of a comment as it stands, as a list that is empty when someone other than its author edited it last."""
    return [] if handover_run.edited_by_other(node, _login(node)) else [node.get("body") or ""]


def original(node: dict, author: str) -> str:
    """A text as GitHub answers it, with its history, in `author`'s own version (handover_issue.own_version, the one owner)."""
    return own_version(node["userContentEdits"]["nodes"], node.get("body"), author)


def _settled(node: dict, author: str) -> bool:
    """Whether the rest of a text's edit history cannot change which version is its author's own (handover_issue.own_version takes the
    newest with a proposal or image data): the history was read to its end, or a version of the author's with either is among those read."""
    page = node["userContentEdits"]
    text = own_version(page["nodes"], "", author)
    return not page["pageInfo"]["hasNextPage"] or bool(MARK_RE.search(text)) or has_image_data(text)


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


def _histories(gh: GitHub, repo: str, issue: dict, nodes: list, spent: list, own: bool) -> list:
    """Read the edit histories of `nodes` (the issue, comments of it) to their end: the version with the data, or a comment's author's
    own version, may stand on any page. `spent`: the further requests of this load so far, one list for the proposal and the conversation.
    Past EDIT_REQUESTS a text of the proposal (`own`) makes the issue unread (`TooMuch`); any other comment stays as far as it was read,
    and returned are the `databaseId`s of those."""
    unread: list = []

    def counted(ask, node):
        def go(at):
            if len(spent) >= EDIT_REQUESTS:
                if own:
                    raise TooMuch(f"issue #{issue['number']} needs more than {EDIT_REQUESTS} further requests to read its edit histories: "
                                  "it is not read here; for a person to look at on GitHub", nodes)
                unread.append(node["databaseId"])
                return None
            spent.append(at)
            return ask(at)
        return go
    for node in nodes:
        ask = ((lambda at: (gh.gql(EDITS_Q, repo, num=issue["number"], edits=at)["repository"]["issue"] or {}).get("userContentEdits")) if node is issue
               else (lambda at, c=node: (gh.gql(COMMENT_EDITS_Q, id=c["id"], edits=at)["node"] or {}).get("userContentEdits")))
        node["userContentEdits"] = {"nodes": _rest(node["userContentEdits"], counted(ask, node)), "pageInfo": {"hasNextPage": False}}
    return unread


def _conversation(gh: GitHub, repo: str, issue: dict, decisions: bool) -> "list | None":
    """Every comment of an issue, from the first page it was read with on; None for an issue whose conversation is not read: it holds more
    than COMMENTS comments (GitHub's own count), or, where `decisions` are counted, more than PERMISSION_READS accounts, the proposer aside,
    wrote a line on it that reads as an OK or a return (whether each is of the city would have to be asked)."""
    page = issue["comments"]
    if page["totalCount"] > COMMENTS:
        return None
    comments = list(page["nodes"])
    while page["pageInfo"]["hasNextPage"]:
        there = gh.gql(ISSUE_Q, repo, num=issue["number"], after=page["pageInfo"]["endCursor"])["repository"]["issue"]
        if there is None:
            raise GitHubError(404, f"no issue #{issue['number']}")
        page = there["comments"]
        comments += page["nodes"]
    deciding = {_login(c) for c in comments if any(_decision(c))} - {"", _login(issue)}
    return comments if not decisions or len(deciding) <= PERMISSION_READS else None


def _loaded(gh: GitHub, repo: str, issue: dict, city=None) -> dict:
    """An issue as GitHub answers it with its first page of comments, read back: the proposal, then the conversation (see COMMENTS).
    Nothing here is a label: `pulls` are the pull requests GitHub ties to the issue (read to their end: the city's may stand on any
    page), `returned` says that one of the city's staff handed it back in a comment. `city(login)` says whether an account is of the
    city's staff (`_city`). Without it no decision is counted and nobody is asked about, for the run on the issue and the check of a
    proposal's pull request (their tokens may not ask who is of the city): `returned`, `ok` and `reworded` are None, of the conversation the
    run's result alone is read, with the state that follows from it, and nothing is foreign."""
    number, author = issue["number"], _login(issue)
    spent: list = []
    # the proposal: the issue's text and its author's comments among the first page, in their author's own versions
    own = [c for c in issue["comments"]["nodes"] if _login(c) == author]
    _histories(gh, repo, issue, [issue, *own], spent, own=True)
    texts = [original(issue, author)] + [original(c, author) for c in own]
    read = parse(texts)
    # A proposal is read in its current form by its last editor: a text of it that someone else edited last makes the issue no
    # proposal to read. The history above still serves the clean-up.
    other = next(filter(None, [handover_run.edited_by_other(node, author) for node in (issue, *own)]), None)
    seen = {"kind": TEXT, "why": EDITED.format(login=other), "meta": None, "cargo": None} if other else read
    head = (seen["meta"] or {}).get("head", "")
    words = words_of(issue["title"], texts[0], seen["meta"])
    pulls = handover_pull_request.ours(number, issue, lambda at: gh.gql(TIED_Q, repo, num=number, tied=at)["repository"]["issue"])
    pull = next((pull for state in (MERGED, OPEN, CLOSED) for pull in reversed(pulls) if pull["state"] == state), None)
    # the conversation
    talk = _conversation(gh, repo, issue, bool(city))
    crowded, talk = talk is None, talk or []
    mine, looked = {id(c) for c in own}, talk if city else []      # no decisions counted: the comments are read for the run's result alone
    unread = _histories(gh, repo, issue, [c for c in looked if id(c) not in mine], spent, own=False)
    # Image data in a comment that is not the proposal's own: anyone's comment that is no text of the proposal, the proposer's
    # besides the data blocks in one that is (without a mark, the proposer's image data is the issue itself, off-format); and a
    # comment that may hold some unread
    marked = bool(MARK_RE.search(texts[0]))
    foreign = [c["databaseId"] for c in looked
               if c["databaseId"] in unread or (_login(c) != author and has_image_data(original(c, _login(c))))
               or (_login(c) == author and marked and has_image_data(DATA_RE.sub("", original(c, author)) if id(c) in mine else original(c, author)))]
    said = (_screened(talk, author, city, words, head) if city and not crowded
            else {"ok": {}, "returned": False, "reworded": []} if city else {"ok": None, "returned": None, "reworded": None})
    # the run's results: a comment in its current form (its writer's, or nobody's but its writer's), with what GitHub says of the writer
    written = [(now[0], _login(c), (c.get("author") or {}).get("__typename") or "") for c in talk for now in [_current(c)] if now]
    result = handover_run.result(written, head) if head else None
    closed = issue["state"] == "CLOSED"
    return {"number": number, "id": issue["id"], "words": words,
            "head": head, "kind": seen["kind"], "why": seen["why"], "cargo": seen["cargo"],
            "author": author, "author_id": (issue.get("author") or {}).get("databaseId"), "pulls": [one["number"] for one in pulls],
            "returned": said["returned"], "ok": said["ok"], "reworded": said["reworded"], "texts": texts, "foreign": foreign,
            "abandoned": closed and not pulls and read["kind"] != TEXT, "closed": closed,
            "defect": closed and (issue.get("stateReason") or "").lower() == handover_run.NOT_PLANNED and handover_run.closes(result),
            "result": result, "pull": pull and {name: pull[name] for name in ("number", "url", "state")},
            "over": not closed and bool(pull) and pull["state"] == CLOSED, "crowded": crowded,
            "state": None if crowded and not pull else handover_run.stands(
                pull=pull and pull["state"], returned=bool(said["returned"]), outcome=result and result["outcome"], created=issue.get("createdAt") or "")}


def _city(gh: GitHub, repo: str):
    """`city(login)` for a load, of one issue or of a list: whether the account is of the city's staff (gh_client.of_the_city), asked of
    GitHub once for each account, when its first decision is read."""
    return functools.cache(lambda login: of_the_city(gh, repo, login))


def load(gh: GitHub, repo: str, number: int, decisions: bool = True) -> dict:
    """One issue, read back. `decisions` False: the proposal and the run's result, with no decision counted and nobody asked about
    (see `_loaded`), for the run on the issue, which judges a commit and needs nobody's OK, and for the check of a proposal's pull request."""
    issue = gh.gql(ISSUE_Q, repo, num=number, after=None)["repository"]["issue"]
    if issue is None:
        raise GitHubError(404, f"no issue #{number}")
    return _loaded(gh, repo, issue, _city(gh, repo) if decisions else None)


def _page(gh: GitHub, repo: str, states: list, city, cursor: "str | None", since: "str | None" = None, skipped: "list | None" = None) -> tuple:
    """(the issues of one page of LIST_Q, read back, the newest first; the cursor of the next page, None after the last). One query reads
    a page of issues with their first comments and histories; `city` is the one of the whole list (`_city`). An issue that costs too much
    to read (`TooMuch`) is left out, and (its number, why) is put into `skipped`: one account's issue does not stop the list for everyone."""
    page = gh.gql(LIST_Q, repo, cursor=cursor, after=None, states=states, since=since)["repository"]["issues"]
    read = []
    for issue in page["nodes"]:
        try:
            read.append(_loaded(gh, repo, issue, city))
        except TooMuch as exc:
            (skipped if skipped is not None else []).append((issue["number"], str(exc)))
    return read, page["pageInfo"]["endCursor"] if page["pageInfo"]["hasNextPage"] else None


def _issues(gh: GitHub, repo: str, states: list, city, since: "str | None" = None, skipped: "list | None" = None):
    """Every issue in one of `states` (updated at or after `since`, when given), read back, a page (`_page`) at a time."""
    cursor = None
    while True:
        read, cursor = _page(gh, repo, states, city, cursor, since, skipped)
        yield from read
        if cursor is None:
            return


def record(gh: GitHub, repo: str, cursor: "str | None" = None, skipped: "list | None" = None) -> tuple:
    """One page of every issue, open or closed, the newest first (LIST_Q's page of 50), read back as `load` reads one: (the issues, the
    cursor of the next page or None). `skipped` as `_page`."""
    return _page(gh, repo, ["OPEN", "CLOSED"], _city(gh, repo), cursor, None, skipped)


def intake_list(gh: GitHub, repo: str, now: "float | None" = None, closed: bool = True, skipped: "list | None" = None) -> "tuple[list, list, list]":
    """(what the intake has to deal with, what is still to clean up, what is published and waits for
    its merge), each the newest first.

    To deal with: the open issues that hold a proposal or image data and have no pull
    request yet, and those whose pull request was closed without merging ("over": to say
    so on the issue and close it). The intake closes nothing that nobody took up: a proposal stays
    here until it is taken up or an admin deletes it; the run on the issue closes one for which it wrote `failure` (that is "defect" below).
    An issue that was opened as a proposal and is not whole (INCOMPLETE) is on no list while it is open: it is no proposal, nobody
    decides on it and no later send follows it.

    To clean up: issues that are taken up or closed and still hold what only an admin can
    remove: a comment with image data that is not the proposal's ("foreign"), or, closed and never
    taken up, a proposal or image data in the edit history ("abandoned"). Closed issues
    are read as far back as CLEANUP_DAYS: those updated since.

    To merge: the open issues of a published proposal whose pull request is open.

    `closed=False` leaves the closed issues unread (nothing is then to clean up of what is closed): the
    screen of the city's staff has no use for them. An issue that costs too much to read is not on the lists; (its number, why)
    is put into `skipped` when a list is given.

    On none: what is done. A proposal the run closed for a defect ("defect") is done as
    a merged one is: the proposer proposes again."""
    waiting, cleanup, published, city = [], [], [], _city(gh, repo)
    back = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime((time.time() if now is None else now) - CLEANUP_DAYS * 86400))
    for states, since in ((["OPEN"], None), (["CLOSED"], back))[:1 + closed]:
        for got in _issues(gh, repo, states, city, since, skipped):
            if not got["over"] and ((got["abandoned"] and not got["defect"]) or (got["foreign"] and (got["pulls"] or since))):
                cleanup.append(got)
            elif not since and (got["over"] or not got["pulls"]) and (got["kind"] != TEXT or got["foreign"]) and got["kind"] != INCOMPLETE:
                waiting.append(got)
            elif not since and got["pull"] and got["pull"]["state"] == OPEN and got["kind"] == PROPOSAL:
                published.append(got)
    newest_first = lambda issues: sorted(issues, key=lambda got: -got["number"])      # noqa: E731
    return newest_first(waiting), newest_first(cleanup), newest_first(published)


# ---- people's decisions: OK, publish, merge, return, close, delete ----------------
def _screened(comments: list, proposer: str, city, words: "dict | None" = None, head: str = "") -> dict:
    """What the city's staff wrote about a proposal: {"ok": {commit id: [logins]}, "reworded": [logins of the OKs for words that
    are not the issue's now], "returned": handed back}. An OK counts for the commit it names while the digest it carries is that of
    the issue's title and text now (`words`). Never the proposer's own words, and each comment in its
    author's latest own version: what someone else made of it is not theirs. Whose words they are is `city(login)`'s to say (`_city`:
    whether the account may write to the repository, asked once for each account that wrote a decision): a line of anyone else counts
    for nothing, whatever the comment says of its writer."""
    ok: dict = {}
    returned, reworded = False, set()
    for comment in comments:
        login, (token, back) = _login(comment), _decision(comment)
        if (token or back) and login and login != proposer and city(login):      # no login: a deleted account, of nobody's
            if token:
                if words is None or token[1] == words_digest(token[0], words["title"], words["text"]):
                    ok.setdefault(token[0], set()).add(login)
                elif token[0] == head:
                    reworded.add(login)
            returned = returned or back
    return {"ok": {token: sorted(logins) for token, logins in ok.items()}, "returned": returned, "reworded": sorted(reworded - set(ok.get(head, [])))}


def _crowded(got: dict) -> "Refused | None":
    """Why nothing is published or merged of an issue whose conversation was not read (CROWDED); None for any other."""
    return Refused("crowded", "issue #{number}: " + CROWDED, number=got["number"]) if got["crowded"] else None


def _held_back(got: dict) -> "Refused | None":
    """Why a proposal gets no OK and is not published or merged as it stands on its issue; None
    when the run's newest result for its commit is `success` and the issue is open. Closed is
    closed: no result on a closed issue counts, so that none can count by mistake (a newer
    `failure` deleted, an older `success` left)."""
    if got["closed"]:
        return Refused("is-closed", _IS_CLOSED, number=got["number"])
    if got["crowded"]:
        return _crowded(got)
    if handover_run.passed(got["result"]) != got["head"]:
        outcome = got["result"]["outcome"] if got["result"] else ""
        return Refused(_NOT_PASSED_CODE[outcome], _NOT_PASSED[outcome], number=got["number"])
    return None


CUT_NOTE = "(Part of the text above is cut to fit what a pull request holds; the whole of it is in issue #{number}.)"


def description(number: int, said: dict) -> str:
    """The text of a pull request made for a proposal: the closing line, an empty line, the
    proposer's own text, and nothing else; it stands in code blocks (handover_run.inert; the tool's own heading of the reason section between
    two of them), so that no mention, reference, link, image or tag in it is made anything of; closing keywords are defused as well (handover_pull_request.defused), and the
    text stays readable. A text that would pass GitHub's limit for a pull request's text (TEXT_LIMIT) once made inert is cut, and CUT_NOTE follows. The closing line stands first, where nothing the
    text opens (a code block left open, a comment) can take it out of GitHub's reading.
    `said` are the proposer's words as the issue stage hands them on; "text" is read of them."""
    heading = f"## {REASON_HEADING} {REASON_ANCHOR}"      # the tool's own line (`laid_out`), left as it is: the city's check finds the reason section by it
    before, found, after = handover_pull_request.defused(said["text"]).partition("\n" + heading + "\n")

    def made(before: str, after: str, note: str = "") -> str:
        parts = [handover_run.inert(before) if before.strip() else "", heading if found else "", handover_run.inert(after) if after.strip() else "", note]
        return handover_pull_request.closes_line(number) + "\n\n" + "\n\n".join(part for part in parts if part)
    body = made(before, after)
    note = CUT_NOTE.format(number=number)
    while len(body) > TEXT_LIMIT:      # making a text inert makes it longer (up to three times): the longer part is cut, the issue holds the whole
        cut = lambda part: part[:len(part) - len(part) * (len(body) - TEXT_LIMIT) // len(body) - 1]      # noqa: E731  its share of what is too much, and one more
        before, after = (cut(before), after) if len(before) >= len(after) else (before, cut(after))
        body = made(before, after, note)
    return body


def title(said: dict) -> str:
    """The title of a pull request made for a proposal: the issue's title as one line that GitHub makes nothing of
    (handover_run.inert_line)."""
    return handover_run.inert_line(said["title"], handover_pull_request.TITLE_LIMIT)


def publish(gh: GitHub, repo: str, number: int, reviewed: str, gate, more: "int | None" = None, seen: "str | None" = None) -> dict:
    """Give this account's OK for the commit that was looked at and, once as many people
    of the city as the city asks for have given theirs, publish it: hand it to the pull
    request stage. The publication makes the pull request and nothing more: it never merges,
    whatever GitHub says of the copy; a person takes it in with `merge`.

    The gate is the run on the issue: its newest result for the commit must be `success`
    and the issue open (`_held_back`), asked before the OK and again before the publication.

    How many is the city's to say, not the publisher's: the number of its declaration (the
    receiving hands it over), NEEDED when the declaration does not say. `more` is the
    publisher's own number: it can ask for more people and never for fewer than the city.

    `gate` is the receiving on this computer (GATE): it takes the commit in to push it, and
    a commit it refuses gets no OK either. What is handed over is laid down in
    handover_pull_request.py: the pull request is the fair copy, its text the closing line
    and the proposer's text.
    The OK written holds for the commit and the words it saw: the issue's title and text as they are now (handover_reply.ok_line); with
    `seen` (the digest of the words the person was shown, handover_reply.words_digest) it is refused when the words are not those, and the
    person looks again. Others' OKs for words that changed since do not count; "reworded" names them.
    A proposal is published once its pull request exists: one that has a pull request is "already taken up". One whose last OK was
    written and whose pull request was not made (the publication was cut) is completed by the next OK, which writes no second line.
    Returns {"pull", "looked", "needed", "reworded"}, and with a pull request "url"; "pull" is None while OKs are missing."""
    if more is not None and more < 1:
        raise ValueError(f"how many people must look is 1 or more, not {more}")
    got = load(gh, repo, number)
    me = gh.rest("GET", "/user")["login"]
    taken = got["pull"] or {"number": 0}
    for wrong, why in ((got["over"], Refused("is-over", _IS_OVER, pull=taken["number"], number=number)),
                       (got["pulls"], Refused("taken-up", _TAKEN_UP, pull=taken["number"])),
                       (got["kind"] != PROPOSAL, Refused("cannot-publish", "issue #{number} cannot be published (kind: {kind}{detail})",
                                                         number=number, kind=got["kind"], detail=(", " + got["why"]) * bool(got["why"]))),
                       (got["crowded"], _crowded(got)),
                       (got["returned"], Refused("handed-back", _HANDED_BACK)),
                       (me == got["author"], Refused("own-publish", "a proposal is looked at and published by someone other than its proposer")),
                       (not gh.rest("GET", f"/repos/{repo}")["permissions"].get("push"),
                        Refused("no-push", "only people who may write to the city repository publish a proposal")),
                       (got["head"] != reviewed or _unseen(got, seen), Refused("changed", _CHANGED)),
                       (_held_back(got), _held_back(got))):
        if wrong:
            raise why
    with gate(got) as (push, asked):
        needed = max(asked or NEEDED, more or 0)
        now = load(gh, repo, number)                            # asked again: the receiving took its time
        if now["head"] == reviewed and now["pull"] and now["pull"]["state"] in (OPEN, MERGED):      # someone else's last OK was through meanwhile: theirs stands, nothing is pushed or made again
            return {"pull": now["pull"]["number"], "url": now["pull"]["url"], "looked": now["ok"].get(reviewed, []), "needed": needed, "reworded": now["reworded"]}
        for wrong, why in ((now["head"] != reviewed or _unseen(now, seen), Refused("changed", _CHANGED)),
                           (now["over"], Refused("is-over", _IS_OVER, pull=(now["pull"] or {}).get("number"), number=number)),
                           (_held_back(now), _held_back(now)),  # closed or judged anew in the meantime
                           (now["returned"], Refused("handed-back", _HANDED_BACK))):    # handed back in the meantime: no OK, no publication
            if wrong:
                raise why
        looked = now["ok"].get(reviewed, [])
        if me not in looked and len(looked) < needed:      # as many have given theirs as are asked for: this is the publication that was cut after the last OK, completed, no line of its own
            gh.comment(repo, number, ok_line(reviewed, now["words"]["title"], now["words"]["text"]))
            looked = sorted([*looked, me])
        reworded = [login for login in now["reworded"] if login not in looked]       # whose old OK is for other words and who gave none since
        if len(looked) < needed:
            return {"pull": None, "looked": looked, "needed": needed, "reworded": reworded}
        branch = handover_pull_request.branch(number, reviewed)
        push(branch)
        words = {"title": title(now["words"]), "body": description(number, now["words"])}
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
            if pull is None:
                raise Refused("not-tied", "pull request #{pull} is open for the branch {branch} and is not tied to issue #{number}: for a "
                              "person to put right (close it, or put the line '{line}' into its text)", pull=there[0]["number"], branch=branch,
                              number=number, line=handover_pull_request.closes_line(number)) from None
    return {"pull": pull["number"], "url": pull.get("html_url"), "looked": looked, "needed": needed, "reworded": reworded}


def _unseen(got: dict, seen: "str | None") -> bool:
    """Whether the words (title and text) that go into the pull request are not those a person was shown (`seen`: their digest)."""
    return seen is not None and seen != words_digest(got["head"], got["words"]["title"], got["words"]["text"])


def _own_address(gh: GitHub) -> str:
    """The noreply address of the account that asks GitHub for a merge. ValueError when it has none: no merge is asked without it."""
    user = gh.rest("GET", "/user")
    address = noreply(user.get("login"), user.get("id"))
    if address is None:
        raise Refused("no-noreply", "GitHub names no account id for this token, so it has no noreply address: no merge is asked")
    return address


def stuck(gh: GitHub, repo: str, pull: int) -> dict:
    """How a published copy stands, of what GitHub says of it: {"check": PENDING | PASSED | FAILED_CHECK, "conflict": it cannot be
    merged because main moved, "stuck": "" | "check-failed" | "conflict" (what holds it back from being taken in), "mergeable": its check
    has passed and GitHub says it has no conflict (`merge` is of use); while GitHub has not worked that out yet (UNKNOWN) it is neither}. The check is the pull request's one check run by its name: none yet, or not
    completed, is pending; completed with success is passed; completed with anything else is failed."""
    there = gh.gql(PULL_Q, repo, num=pull)["repository"]["pullRequest"] or {}
    suites = ((((there.get("commits") or {}).get("nodes") or [{}])[0].get("commit") or {}).get("checkSuites") or {}).get("nodes") or []
    runs = [run for suite in suites for run in (suite.get("checkRuns") or {}).get("nodes") or []]
    last = runs[-1] if runs else {}
    check = PENDING if last.get("status") != "COMPLETED" else PASSED if last.get("conclusion") == "SUCCESS" else FAILED_CHECK
    conflict = there.get("mergeable") == "CONFLICTING"      # UNKNOWN (GitHub works it out after it is asked) is neither: not known yet
    return {"check": check, "conflict": conflict, "stuck": "check-failed" if check == FAILED_CHECK else "conflict" if conflict else "",
            "mergeable": check == PASSED and there.get("mergeable") == "MERGEABLE"}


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
    for wrong, why in ((got["closed"], Refused("is-closed", _IS_CLOSED, number=number)),
                       (got["over"], Refused("is-over", _IS_OVER, pull=(got["pull"] or {}).get("number"), number=number)),
                       (not pull, Refused("no-open-pull", "issue #{number} has no open pull request made for it: only a published proposal is merged", number=number)),
                       (got["crowded"], _crowded(got)),
                       (got["returned"], Refused("handed-back", _HANDED_BACK))):
        if wrong:
            raise why
    there = gh.rest("GET", f"/repos/{repo}/pulls/{pull['number']}")
    head, base = there["head"], there["base"]
    from_a_fork = (head.get("repo") or {}).get("full_name") != base["repo"]["full_name"]
    why = handover_pull_request.fair_copy(number, head["ref"], from_a_fork, head["sha"], handover_run.passed(got["result"]))
    if why:
        raise Refused("not-fair-copy", "pull request #{pull} is not merged: {why}", pull=pull["number"], why=why)
    looked, needed = got["ok"].get(head["sha"], []), asked or NEEDED
    if len(looked) < needed:
        raise Refused("oks-missing", "pull request #{pull} is not merged: {n} of {needed} have given their OK for its commit ({names})",
                      pull=pull["number"], n=len(looked), needed=needed, looked=list(looked), names=", ".join(looked) or "nobody")
    if not stuck(gh, repo, pull["number"])["mergeable"]:         # the tool does not lean on the repository's rules: the check must have passed
        raise Refused("check-not-passed", "pull request #{pull} is not merged: its check has not passed, or it cannot be merged because main moved",
                      pull=pull["number"])
    done = gh.gql(MERGE_Q, id=there["node_id"], head=head["sha"], title=handover_pull_request.merge_title(pull["number"], repo.split("/")[0], number, head["sha"]),
                  body=handover_pull_request.merge_message(looked), email=_own_address(gh))
    commit = (((done or {}).get("mergePullRequest") or {}).get("pullRequest") or {}).get("mergeCommit") or {}
    return {"pull": pull["number"], "looked": looked, "sha": commit.get("oid")}


def _note(written: "dict | None", what: str) -> "Said | None":
    """A line for the writer of one of the city's lines when the comment, as GitHub answers
    it, does not say that its writer is of the city (OF_THE_CITY): the proposer's side reads
    that alone. None otherwise."""
    return None if (written or {}).get("author_association") in OF_THE_CITY else Said("not-shown-" + what, _NOT_SHOWN, what=what)


def _open_copy(gh: GitHub, repo: str, number: int, head: str) -> "dict | None":
    """The open pull request made for the issue and this commit, as GitHub's own list of pull requests for a branch gives it (not the
    search of an issue's references, which may lag): None when there is none."""
    there = gh.rest("GET", f"/repos/{repo}/pulls?state=open&head={repo.split('/')[0]}:{handover_pull_request.branch(number, head)}")
    return next((one for one in there or [] if handover_pull_request.tied(number, one.get("body"))), None)


def _take_back(gh: GitHub, repo: str, number: int, head: str) -> None:
    """Before a return, a dismissal or a close is written: if the copy of the proposal is open, close it. ValueError, with nothing
    written, when that cannot be done: the copy is being taken in already, or GitHub did not answer."""
    copy = _open_copy(gh, repo, number, head)
    if copy is None:
        return
    try:
        if copy.get("auto_merge"):      # a copy published with auto-merge by an earlier version: its request is taken off first
            gh.gql(NO_AUTO_MERGE_Q, id=copy["node_id"])
        gh.rest("PATCH", f"/repos/{repo}/pulls/{copy['number']}", {"state": "closed"})
    except GitHubBusy:
        raise
    except GitHubError as exc:
        raise Refused("copy-stays", _COPY_STAYS, number=number, pull=copy["number"], why=str(exc)) from exc


def _drop_branch(gh: GitHub, repo: str, number: int, head: str) -> "Said | None":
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
        return Said("branch-stays", "note: the branch {branch} could not be deleted ({why}): delete it on GitHub", branch=name, why=str(exc))
    return None


def _case(got: dict, state: "dict | None") -> "tuple | None":
    """The maintenance case of an open issue as read back, with `stuck` of its open copy (None without one): (case, what its OK does), None
    for none. An issue handed back is done once no copy is open on it: its closed copy is no case."""
    if got["returned"]:
        return ("returned", "let-go") if state else None
    if got["over"]:
        return ("over", "close")
    return ("check-failed", "close") if state and state["check"] == FAILED_CHECK else None


def forsaken(gh: GitHub, repo: str, pulls: list, issues: list = ()) -> list:
    """The cases of the maintenance walk, each with what its OK does ("does": the function that does it), the oldest issue first:
    [{"number": the issue, "pull", "case", "does"}].
    "left-open": a published copy left open on a closed issue: of `pulls`, the open pull requests as GitHub's REST list gives them, those
    made for an issue (`handover_pull_request.issue_of`, and tied to it) whose issue is closed; an issue that is gone (deleted) is not
    asked about. Its OK is `let_go`: the copy is closed and its branch deleted, nothing is written on the issue.
    "check-failed" and "over": of `issues`, [(an open issue as read back, `stuck` of its open copy or None)], a published copy whose check
    failed, and a pull request closed without a merge while its issue stays open. Their OK is `close_unmerged`: the proposer is told,
    the copy (when open) and the issue are closed.
    "returned": of `issues`, a copy open on an issue handed back (the return was written while the copy was made). Its OK is `let_go`:
    the copy is closed and its branch deleted; the issue stays as the return left it."""
    found = [{"number": got["number"], "pull": got["pull"]["number"], "case": case[0], "does": case[1]} for got, state in issues for case in [_case(got, state)] if case]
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
            found.append({"number": number, "pull": pull["number"], "case": "left-open", "does": "let-go"})
    return sorted(found, key=lambda one: one["number"])


def let_go(gh: GitHub, repo: str, number: int, pull: int) -> "str | None":
    """Close a published copy left open on a closed issue or on one handed back (`forsaken`) and delete its branch, as a return does
    (`_take_back`, `_drop_branch`); nothing is written on the issue. Refused when the pull request is no open copy made for the issue,
    or the issue is open and not handed back; ValueError
    from `_take_back` when the copy is being taken in already. Returns `_drop_branch`'s line."""
    there = gh.rest("GET", f"/repos/{repo}/pulls/{pull}")
    ref, fork = there["head"]["ref"], (there["head"].get("repo") or {}).get("full_name") != repo
    if (handover_pull_request.issue_of(ref, fork) != number or there.get("state") != "open"
            or (gh.rest("GET", f"/repos/{repo}/issues/{number}")["state"] != "closed" and not load(gh, repo, number)["returned"])):
        raise Refused("not-a-copy", "pull request #{pull} is not an open copy made for issue #{number}, or the issue is open and not handed "
                      "back: nothing is done", pull=pull, number=number)
    head = ref[len(handover_pull_request.branch(number, "")):]     # the commit as the branch names it, which is all `branch` takes of it
    _take_back(gh, repo, number, head)
    return _drop_branch(gh, repo, number, head)


_joined = Said.joined


def return_proposal(gh: GitHub, repo: str, number: int, reasons: list) -> "str | None":
    """Hand a proposal back with one or several fixed reasons, as a comment. It stays open, is not
    published any more, and waits for an admin to delete it; the proposer may send it again.
    Returns a line for its writer when the proposer's side will not show the return (`_note`)."""
    if not reasons or not set(reasons) <= set(REASONS):
        raise Refused("reasons-needed", "a return names one or more of the fixed reasons ({reasons})", reasons=", ".join(REASONS))
    got = load(gh, repo, number)
    if got["closed"] or got["returned"]:
        raise Refused("is-closed", _IS_CLOSED, number=number) if got["closed"] else Refused("handed-back", _HANDED_BACK)
    if got["pulls"] or not got["head"]:
        raise Refused("not-returnable", "only a proposal that is not yet published can be returned")
    _take_back(gh, repo, number, got["head"])               # published since it was read: the copy goes first, then the line
    note = _note(gh.comment(repo, number, RETURNED_LINE.format(reason=reason_text(reasons))), "return")
    _take_back(gh, repo, number, got["head"])               # and once more: a copy made while the line was written (its maker reads the line, or this sees the copy)
    return _joined(note, _drop_branch(gh, repo, number, got["head"]))


def close_unmerged(gh: GitHub, repo: str, number: int) -> "str | None":
    """For a published proposal whose pull request was closed without merging, or is open and stuck (`stuck`: its check
    failed or it conflicts; the copy is closed first): say so on
    the issue, in the city's fixed line (handover_reply.CLOSED_LINE), and close the issue
    as not planned. The proposal is over in that form; the proposer is told where the
    proposer reads and may propose again. Returns a line for its writer as a return does.
    Someone who may not write to the repository is refused by GitHub when the issue is read
    back (who gave the OKs is asked there), before anything is written."""
    got = load(gh, repo, number)
    open_pull = got["pull"] if got["pull"] and got["pull"]["state"] == OPEN and not got["closed"] else None
    if not got["over"] and not (open_pull and stuck(gh, repo, open_pull["number"])["stuck"]):
        raise Refused("not-closable", "issue #{number} is not an open issue whose pull request was closed without merging, or is stuck: "
                      "there is nothing to say on it and it is not closed here", number=number)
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
    for wrong, why in ((got["closed"], Refused("is-closed", _IS_CLOSED, number=number)),
                       (got["pulls"], Refused("taken-up", _TAKEN_UP, pull=(got["pull"] or {}).get("number"))),
                       (got["returned"], Refused("handed-back", _HANDED_BACK)),
                       (got["kind"] != PROPOSAL, Refused("not-a-proposal", "issue #{number} is no proposal (kind: {kind})", number=number, kind=got["kind"]))):
        if wrong:
            raise why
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
