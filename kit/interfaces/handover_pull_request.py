# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Handover 2: what the issue stage hands to the pull request stage.

A pull request made for a proposal is the fair copy of what was settled on its issue
(the run's checks, handover_run.py). Back across the line comes one fact, held by GitHub:
a pull request whose text closes an issue is tied to it. An issue with such a pull request
is taken up. This file is the whole agreement between the two stages: no network, no git.
The pull request is one the city's people could have opened by hand:

    branch   intake/<issue>-<commit>, holding the proposer's commit, unchanged (`branch`)
    title    the issue's title as one line that GitHub makes nothing of (`title`): line
             breaks as spaces, a backtick as ', in a code span when it holds an @, a #, an &,
             a < or >, a bracket or a link; at most 256 characters, the span included, a
             longer one cut and ended with ...
    body     the closing line, an empty line, the proposer's text (`description`) in code
             blocks (the reason section's heading between them), in which closing keywords of
             its own are made harmless; a text too long for a pull request is cut and
             followed by the note on the cut
    checks   one: the pull request is the one made for its issue and its head is the
             commit the issue's run judged and passed (`fair_copy`). No second analysis.
             A pull request that was not made here (`made_here`) is the city's own, opened
             by hand, and keeps its analysis
    merge    a merge commit. Its first line is GitHub's own (`merge_title`), which names
             the issue through the branch; its body names those whose OK counted, as
             `Reviewed-by:` trailers (`merge_message`); `merged` reads both back

What lasts is in git: the proposer is the author of the unchanged commit, the people who
looked are in the merge commit, the issue's number is in its first line. Nothing here
writes into a pull request's conversation: what a proposer is told or asked is on the
issue.
"""
from __future__ import annotations

import re

from interfaces import handover_run
from interfaces.handover_issue import REASON_ANCHOR, REASON_HEADING, TEXT_LIMIT

BASE = "main"        # the city's main: the pull request is opened on it, and the issue stage judges a commit against it
CHECK = "ci-report"   # the name of the pull request's one check (a check run): the city's template writes it under this same name, the tools read it by it
PREFIX = "intake/"   # every branch this handover makes begins so
_BRANCH = re.compile(re.escape(PREFIX) + r"(\d{1,9})-([0-9a-f]{10})")      # a branch as `branch` names it: the issue, the commit
CLOSES_RE = re.compile(r"^Closes #(\d+)\s*$", re.M)
_CLOSING = re.compile(r"(?i)\b(close[sd]?|fix(?:e[sd])?|resolve[sd]?)[^\S\n]*(:?)[^\S\n]+")       # a closing keyword and the space after it
# What GitHub reads as an issue after a closing keyword, in its documented forms and no more: `#12`, `owner/repo#12`, `GH-12`, and the address of an
# issue or a pull request of GitHub; a number is a whole one (`#3F` is no reference), and any other link is none.
_REFERENCE = re.compile(r"(?i)(?:#\d+|GH-\d+|[\w.-]+/[\w.-]+#\d+|https?://(?:www\.)?github\.com/[\w.-]+/[\w.-]+/(?:issues|pull)/\d+)(?![\w])")
_MENTION = re.compile(r"(?<![\w@./+%'\[\]-])@[A-Za-z0-9]")      # an account named after an @ that stands in no word, address (a.b@c, [bot]@c) or link (/@user)


def branch(number: int, head: str) -> str:
    """The same proposal gives the same name, and GitHub takes one pull request for a
    branch: two who publish at once leave one."""
    return f"{PREFIX}{number}-{head[:10]}"


def made_here(name: str, from_a_fork: bool) -> bool:
    """Whether a pull request is one this handover made, for any issue: opened by one of the
    city's people for someone's proposal, from a branch of the city repository."""
    return not from_a_fork and (name or "").startswith(PREFIX)


def is_ours(number: int, name: str, from_a_fork: bool) -> bool:
    """Whether a pull request that GitHub ties to an issue is the one this handover made:
    from a branch of the city repository that is named for the issue. Anyone may write
    "Closes #12" into a pull request of their own; that takes nothing up."""
    return made_here(name, from_a_fork) and name.startswith(f"{PREFIX}{number}-")


def issue_of(name: str, from_a_fork: bool) -> "int | None":
    """The issue a pull request was made for, read of its branch as `branch` names it; None
    for a pull request that was not made here."""
    named = _BRANCH.fullmatch(name or "") if made_here(name, from_a_fork) else None
    return int(named.group(1)) if named else None


def fair_copy(number: int, name: str, from_a_fork: bool, head: str, passed: "str | None") -> "str | None":
    """The one check on a pull request made for a proposal: None when it is the fair copy of
    what was settled on issue `number`, and why not otherwise, for the city's people to read
    in the check's output. `name`, `from_a_fork` and `head` are the pull request's branch,
    whether it comes from a fork, and its head commit's full id; `passed` is the commit the
    issue's result judged and passed (handover_run.passed of the result that counts for
    `head`), None when there is none. A commit added to the branch is not what was judged:
    a proposal that needs a change is proposed again."""
    if not is_ours(number, name, from_a_fork):
        return f"this is not the pull request made for issue #{number}"
    if name != branch(number, head):
        return "the head is not the commit the branch names: a pull request made for a proposal holds the proposer's commit and nothing after it"
    if passed != head:
        return f"the run on issue #{number} has not judged this commit and passed it"
    return None


# What to ask GitHub about an issue (a part of a GraphQL query) to know the pull requests tied to it. GitHub answers a
# page at a time: a query that holds TIED declares TIED_FROM among its variables and gives `tied` (None for the first page).
_TIED = "closedByPullRequestsReferences"
TIED = _TIED + "(first:20,after:$tied,includeClosedPrs:true){pageInfo{hasNextPage endCursor} nodes{number url state headRefName isCrossRepository}}"
TIED_FROM = "$tied:String"


def ours(number: int, issue: dict, ask) -> list:
    """The pull requests this handover made for an issue, of what GitHub answered to TIED:
    [{"number", "url", "state": OPEN, MERGED or CLOSED}], the oldest first. Every page is
    read: `ask(tied)` asks GitHub about the same issue again from that place on and returns
    the issue as answered (None when it is gone meanwhile). No network here: the caller asks."""
    page, tied = issue[_TIED], []
    while True:
        tied += page["nodes"]
        more = ask(page["pageInfo"]["endCursor"]) if page["pageInfo"]["hasNextPage"] else None
        if more is None:
            return sorted((pull for pull in tied if is_ours(number, pull["headRefName"], pull["isCrossRepository"])), key=lambda pull: pull["number"])
        page = more[_TIED]


def closes_line(number: int) -> str:
    """The line by which GitHub ties a pull request to its issue and closes the issue on merge."""
    return f"Closes #{number}"


def tied(number: int, text: str) -> bool:
    """Whether a pull request's text holds the closing line for the issue (closes_line), by
    which GitHub ties the two."""
    return str(number) in CLOSES_RE.findall(text or "")


def defused(text: str) -> str:
    """A proposer's text as it may stand in a pull request the city opens: the space after
    every closing keyword ("Closes #12", "fixes: GH-12", "resolves <a link>") is written
    as `&nbsp;`, after which GitHub reads no reference, whatever form the reference has
    (checked on GitHub, 2026-11-28). The words stay and look the same."""
    return _CLOSING.sub(lambda m: f"{m.group(1)}{m.group(2)}&nbsp;", text)


def closes_an_issue(text: str) -> bool:
    """Whether a text holds a closing keyword (the one `defused` knows) with an issue after it: GitHub closes that issue when a
    commit with such a message reaches the default branch. A commit is taken unchanged, so its message cannot be defused:
    the gate refuses one that holds it. Every closing keyword is looked at, and what stands right after its space."""
    return any(_REFERENCE.match(text, found.end()) for found in _CLOSING.finditer(text or ""))


def mentions(text: str) -> bool:
    """Whether a text names an account with an @ (GitHub notifies the account); an e-mail address is no mention."""
    return bool(_MENTION.search(text or ""))


_LOOK_TRAILER = re.compile(r"(?im)^[ \t]*(?:reviewed|signed-off|acked|tested|reported|approved)-by[ \t]*:")      # git reads a trailer's name in any case


def claims_a_look(text: str) -> bool:
    """Whether a message holds a line that reads as someone's look or approval (`Reviewed-by:` and its kin, as git trailers): the merge commit
    names those whose OK counted by `Reviewed-by:` (`merge_message`), so a proposer's own line of that kind must not stand beside them. A
    commit is taken unchanged, so the gate refuses one that holds it."""
    return bool(_LOOK_TRAILER.search(text or ""))


CUT_NOTE = "(Part of the text above is cut to fit what a pull request holds; the whole of it is in issue #{number}.)"


def description(number: int, said: dict) -> str:
    """The text of a pull request made for a proposal: the closing line, an empty line, the
    proposer's own text, and nothing else; it stands in code blocks (handover_run.inert; the tool's own heading of the reason section between
    two of them), so that no mention, reference, link, image or tag in it is made anything of; closing keywords are defused as well, and the
    text stays readable. A text that would pass GitHub's limit for a pull request's text (TEXT_LIMIT) once made inert is cut, and CUT_NOTE follows. The closing line stands first, where nothing the
    text opens (a code block left open, a comment) can take it out of GitHub's reading.
    `said` are the proposer's words as the issue stage hands them on; "text" is read of them."""
    heading = f"## {REASON_HEADING} {REASON_ANCHOR}"      # the tool's own line (`laid_out`), left as it is: the city's check finds the reason section by it
    before, found, after = defused(said["text"]).partition("\n" + heading + "\n")

    def made(before: str, after: str, note: str = "") -> str:
        parts = [handover_run.inert(before) if before.strip() else "", heading if found else "", handover_run.inert(after) if after.strip() else "", note]
        return closes_line(number) + "\n\n" + "\n\n".join(part for part in parts if part)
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
    return handover_run.inert_line(said["title"])


_CLOSING_FIRST = re.compile(r"\ACloses #\d+(?:\r?\n\r?\n|[^\S\n]*\Z)")      # description's first line; GitHub's editor writes \r\n


def closing(text: str) -> "tuple[str, str] | None":
    """A pull request's text split into the closing line, as `description` writes it before
    the proposer's text, and the rest; None when the text does not begin with it."""
    found = _CLOSING_FIRST.match(text or "")
    return (found.group(0), text[found.end():]) if found else None


# ---- the merge: what lasts in git ---------------------------------------------
REVIEWED_BY = "Reviewed-by"      # git's own trailer for someone who looked at a change
# An account's login as GitHub gives it: alphanumeric characters and single dashes, none at either end, at most 39 characters (with a managed
# account's underscore and its enterprise's shortcode of 3 to 8 alphanumeric characters), and `[bot]` after an app's name.
_LOGIN = re.compile(r"[A-Za-z0-9](?:-?[A-Za-z0-9])*(?:_[A-Za-z0-9]{3,8})?(?:\[bot\])?")
_LOGIN_LONGEST = 39


def is_login(text: str) -> bool:
    """Whether a text is an account's login as GitHub gives it (the one statement of that rule in the kit; the tools' own pattern is held to
    it by a test): alphanumeric characters and single dashes, none at either end; a managed account's `_` and shortcode; an app's `[bot]`;
    at most 39 characters before `[bot]`."""
    return isinstance(text, str) and bool(_LOGIN.fullmatch(text)) and len(text.removesuffix("[bot]")) <= _LOGIN_LONGEST
_MERGE = re.compile(r"Merge pull request #(\d{1,9}) from [A-Za-z0-9-]+/" + _BRANCH.pattern)
_TRAILER = re.compile(r"(?i:" + REVIEWED_BY + r")[ \t]*:[ \t]*(" + _LOGIN.pattern + r")[ \t]*")      # git reads a trailer's name in any case


def merge_title(pull: int, owner: str, number: int, head: str) -> str:
    """The first line of the merge commit of pull request `pull`: the one GitHub writes by
    itself for a merge commit, which names the issue through the branch. Handed to GitHub
    with the merge all the same, so that a repository's setting for the default message
    does not change what lasts. `owner` is the city repository's owner."""
    return f"Merge pull request #{pull} from {owner}/{branch(number, head)}"


def merge_message(looked: list) -> str:
    """The merge commit's message after its first line: one `Reviewed-by:` trailer for each
    of those whose OK counted, by their logins, in the order given. ValueError when there is
    nobody, or for a login that is none."""
    if not looked or not all(is_login(login) for login in looked):
        raise ValueError("a merge names those whose OK counted, each by a login")
    return "\n".join(f"{REVIEWED_BY}: {login}" for login in dict.fromkeys(looked))


def merged(message: str) -> "dict | None":
    """A merge commit's message read back: {"pull", "issue" (their numbers), "commit" (the
    first ten characters of the proposer's commit), "looked" (the logins of its
    `Reviewed-by:` trailers, as git reads trailers: of the last paragraph)}. None when the
    first line is not `merge_title`'s: not the merge of a pull request made here."""
    first, _, rest = (message or "").replace("\r\n", "\n").strip("\n").partition("\n")
    found = _MERGE.fullmatch(first.strip())
    if not found:
        return None
    last = rest.strip("\n").split("\n\n")[-1].split("\n")
    looked = [line.group(1) for line in map(_TRAILER.fullmatch, last) if line]
    return {"pull": int(found.group(1)), "issue": int(found.group(2)), "commit": found.group(3), "looked": looked}


def tables() -> dict:
    """The tables of the documents, by name, as (column heads, rows): what this handover lays
    down, shown with an issue 12 and made by the functions above. "fair-copy" is the handover
    with the checks on the issue."""
    head = "0123456789abcdef0123456789abcdef01234567"
    copy = [("Branch in the city repository, holding the proposer's commit unchanged", f"`{branch(12, head)}` (the issue, then the commit's first ten characters)"),
            ("Title", "The issue's title as one line (line breaks as spaces, a backtick as `'`), in a code span when it holds an `@`, a `#`, "
                      f"an `&`, a `<` or `>`, a bracket or a link; at most {handover_run.TITLE_LIMIT} characters, the span included, a longer one cut and ended with `...`"), ("Body, line 1", f"`{closes_line(12)}`"),
            ("Body, after an empty line", "The proposer's text in code blocks (the reason section's heading between them); the space after a closing keyword is written as "
             "an entity, e.g. `` " + defused("Closes #7") + " ``; a text too long for a pull request is cut and followed by the note on the cut"),
            ("The one check", "The head is the commit the issue's run judged and passed"),
            ("Merge commit, first line", f"`{merge_title(34, '<owner>', 12, head)}` (GitHub's own, for pull request 34)"),
            ("Merge commit, a trailer for each whose OK counted", f"`{merge_message(['reviewer'])}`")]
    return {"fair-copy": (("Part", "Value"), copy)}
