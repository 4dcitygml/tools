# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Interface: what the workflow run writes back on an issue.

A proposal's commit is judged where it was sent. A workflow run of the city's
repository judges it on the issue and writes its result there, as one comment:

    <!-- result v1 <outcome> <the commit judged> <the main it was judged against> -->
    <a sentence for people: what the outcome means for the proposal>

    <which rows found what, as text that nothing is made of>

That run is the gate. With `success` the city's people look at the proposal and give
their lines (handover_reply.py). With `failure` the run closes the issue as not planned
(GitHub's reason for an issue that is not taken up), and the proposer proposes again,
as a new issue. With `error` the run could not finish judging: nothing is closed and
nothing is decided, and nothing follows by itself: the proposer sends the proposal again,
as a new issue. The run writes the result (`comment`); the intake, the pull
request's one check and the proposer's side read it (`result`, `read`).

Whose comment is a result: the Actions bot's only (`by_the_run`), which the caller hands
in as GitHub says it of the comment's writer. Every workflow of the repository writes as
that bot, and the city's workflows are the city's. A person's comment that begins with
the mark is a comment.

Which result counts: the newest one for the commit the proposal holds now. A result for
another commit says nothing about this one. The run never edits a result; a later run
writes a new comment. An edited result is read as the city's lines are read: in the
latest version its writer, the bot, made itself; what anyone else made of it is passed
over. The proposer's side reads comments as they stand (it is not told who edited one):
it says how a proposal stands and decides nothing.

How a proposal stands is said here once (`stands`), of plain facts that each reader gathers
its own way (the proposer's side from the issue's comments, the intake from the issue's
histories): the one owner of the state, with what comes next (handover_app.NEXT_OF). A
proposal whose checks did not finish (an `error` result; no result, or data not all in,
after LATE seconds from the issue's creation) is ONE state, `stalled`, with ONE sentence,
NOTHING_FOLLOWS: the way out is that the proposer sends it again.

Compatibility: the mark names the version of this layout. A reader that meets a mark it
cannot read takes it for a run that did not finish judging (`error`), never for a pass.

The text for people is read by the proposer and by the city's people. Findings come from
the checks and may repeat words of the proposal, so they stand in a code block, where
GitHub makes nothing of them (no mention, no link, no image), each cut to one short
line; a line that would be taken for a part of a proposal (image data, or the proposal's
mark, as handover_issue.py knows them) is not shown.

No network, no git, standard library only. Of this work it reads handover_issue.py, for
what a part of a proposal is.
"""
from __future__ import annotations

import calendar
import re
import time

from interfaces.handover_issue import MARK_RE, has_image_data

FORMAT = 1
SUCCESS, FAILURE, ERROR = "success", "failure", "error"      # the names GitHub gives a commit status
OUTCOMES = {
    SUCCESS: "The checks judged the commit and found nothing that has to be put right. The city's people look at the proposal next",
    FAILURE: "The checks found something that has to be put right. The run closes the issue as not planned; the proposer proposes again",
    ERROR: "The run could not finish judging. Nothing is closed and nothing is decided, and nothing follows by itself: the proposer sends the proposal again",
}
LATE = 7200      # seconds after the issue was made: then a result, or the rest of the data, is not coming (the run's own limits are 60 and 5 minutes)
# The one sentence for a proposal whose checks did not finish: in the result, in the intake's refusals, on the city's screen and in the proposer's list.
NOTHING_FOLLOWS = "Nothing follows by itself: the proposer sends the proposal again."
NOT_PLANNED = "not_planned"      # GitHub's `state_reason` with which the run closes an issue whose result is `failure`
MARK = "<!-- result v{format} {outcome} {head} {base} -->"
_BEGINS = re.compile(r"<!-- result v(\d+) ")
_MARK_RE = re.compile(r"<!-- result v\d+ (\S+) ([0-9a-f]{40}) ([0-9a-f]{40}) -->")
_COMMIT = re.compile(r"[0-9a-f]{40}")

# What GitHub says of a comment's writer when the Actions bot wrote it: the account's kind (`user.type` in REST,
# `__typename` in GraphQL) and its login (REST names it with the suffix, GraphQL without).
BOT = "Bot"
ACTIONS_BOT = ("github-actions[bot]", "github-actions")

# The text for people. One sentence per outcome, addressed to nobody in particular; a proposer is told "proposal".
SAYS = {
    SUCCESS: "The checks found nothing to put right in this proposal. The city's people look at it next.",
    FAILURE: ("The checks found something to put right in this proposal. It is closed and will not be taken up as it is; "
              "put it right and propose again."),
    ERROR: ("The checks could not be finished for this proposal. That says nothing about the proposal. " + NOTHING_FOLLOWS
            + " The cause may lie with the city: if sending it again fails too, ask the city in its repository."),
}
FOUND = "What the checks found:"
NOTED = "The checks noted the following; it does not hold the proposal up:"
MORE = "(and {more} more)"
NOT_SHOWN = "(not shown here)"
MAX_LINES = 20      # findings shown of each kind, at most
LINE = 300          # characters of one finding, at most
TITLE_LIMIT = 256   # GitHub: characters in the title of an issue or a pull request

# What `read` and `result` give. "text" is the text for people; "why" is empty for a result this reader can read,
# and says what it does not know otherwise ("version", "content"), with the outcome `error` and no commit.
RESULT = ("outcome", "head", "base", "text", "why")


def by_the_run(login: str, kind: str) -> bool:
    """Whether a comment's writer is the Actions bot: `login` and `kind` as GitHub says them of the writer
    (ACTIONS_BOT, BOT). A person cannot take the bot's kind."""
    return kind == BOT and login in ACTIONS_BOT


def edited_by_other(node: dict, author: str) -> "str | None":
    """Who edited a text last when that is neither `author` nor nobody (`node` carries GraphQL `editor{login __typename}`, the
    actor of the last edit; GitHub names none for a text never edited, nor for a deleted account): a text counts as `author`'s,
    in its current form, only when this is None. The city's own Actions bot is nobody here: it only takes image data out of
    sight (issue_out_of_sight) and keeps what the proposer wrote."""
    editor = node.get("editor") or {}
    login = editor.get("login")
    return login if login not in (None, author) and not by_the_run(login, editor.get("__typename")) else None


# ---- the run's side ---------------------------------------------------------
def _plain(text: str, limit: int = LINE) -> str:
    """A finding as one short line (at most `limit` characters) that cannot end a code block."""
    line = " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", str(text)).split()).replace("`", "'")
    return line if len(line) <= limit else line[:limit - 3] + "..."


_FENCE = re.compile(r"`+")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def inert(text: str) -> str:
    """A stranger's text, several lines of it, as Markdown that GitHub makes nothing of: in a fenced code block, whose fence is longer than
    any run of backticks inside the text, so that nothing in the text can end it. No mention, reference, link, image or HTML is made of what
    stands in it, and it stays readable as written. The one owner, with `_plain` (a finding, one short line), of making a stranger's words
    inert: the pull request's text and title are made with it (handover_pull_request)."""
    body = _CONTROL.sub(" ", str(text or "").replace("\r\n", "\n").replace("\r", "\n")).strip("\n")
    fence = "`" * max(3, max((len(run) for run in _FENCE.findall(body)), default=0) + 1)
    return f"{fence}\n{body}\n{fence}"


def inert_line(text: str) -> str:
    """A stranger's title as one line GitHub makes nothing of: `_plain`'s line, in a code span when it holds what GitHub would act on (an @, a
    #, a link, a bracket or a tag); a title without such a thing stays as it is. At most TITLE_LIMIT characters, the span's included."""
    line = _plain(text, TITLE_LIMIT)
    return f"`{_plain(text, TITLE_LIMIT - 2)}`" if re.search(r"[@#<>\[\]&]|://|www\.", line) else line      # the span's two backticks stay within the title's limit


def _of_a_proposal(text: str) -> bool:
    """Whether a text would be taken for a part of a proposal: image data, or the proposal's mark."""
    return has_image_data(text) or bool(MARK_RE.search(text))


def _lines(found: list, refusing: bool) -> list:
    """The rows that refuse, or those that only note, each finding as `row: finding`."""
    lines = []
    for row, refuses, findings in found:
        if bool(refuses) is refusing:
            for finding in findings or [""]:
                whole = f"{row}: {finding}" if finding else str(row)
                lines.append(NOT_SHOWN if _of_a_proposal(whole) or _of_a_proposal(_plain(whole)) else _plain(whole))      # as given, and as cut
    return lines[:MAX_LINES] + [MORE.format(more=len(lines) - MAX_LINES)] * (len(lines) > MAX_LINES)


def comment(head: str, base: str, found: "list | None") -> str:
    """The result as the run writes it on the issue. `head` is the commit judged and `base`
    the commit of the city's main it was judged against, both as full ids. `found` is what
    the checks said, [(row, whether it refuses, its findings)], and None when the run could
    not finish judging. The outcome follows from it and is not handed in: a row that
    refuses makes a `failure`, none a `success`, None an `error`."""
    if not (_COMMIT.fullmatch(head or "") and _COMMIT.fullmatch(base or "")):
        raise ValueError("a result names the commit judged and the main it was judged against, each by its full id")
    outcome = ERROR if found is None else FAILURE if any(refuses for _, refuses, _ in found) else SUCCESS
    parts = [SAYS[outcome]]
    for lead, refusing in ((FOUND, True), (NOTED, False)):
        lines = _lines(found or [], refusing)
        if lines:
            parts.append(lead + "\n\n```text\n" + "\n".join(lines) + "\n```")
    if _of_a_proposal("\n\n".join(parts)):                  # lines that are harmless one by one, and not together
        parts = [SAYS[outcome], FOUND + " " + NOT_SHOWN] if outcome == FAILURE else [SAYS[outcome]]
    return MARK.format(format=FORMAT, outcome=outcome, head=head, base=base) + "\n" + "\n\n".join(parts) + "\n"


def closes(got: "dict | None") -> bool:
    """Whether the run closes the issue (as NOT_PLANNED) for a result: for a `failure` only."""
    return bool(got) and got["outcome"] == FAILURE


# ---- the readers' side ------------------------------------------------------
def read(text: str) -> "dict | None":
    """A comment read as a result (RESULT); None when it does not begin with the mark. Whose
    comment it is, is not asked here (`result` asks). A mark this reader cannot read gives
    the outcome `error` with "why": written by a later version, or damaged."""
    first, _, rest = (text or "").replace("\r\n", "\n").partition("\n")
    begins = _BEGINS.match(first)
    if not begins:
        return None
    out = dict(zip(RESULT, (ERROR, "", "", "", "content")))
    if len(begins.group(1)) > 9 or int(begins.group(1)) != FORMAT:      # more digits than any version, and more than Python converts
        return {**out, "why": "version"}
    mark = _MARK_RE.fullmatch(first.rstrip())
    if not mark or mark.group(1) not in OUTCOMES:
        return out
    return dict(zip(RESULT, (*mark.groups(), rest.strip("\n"), "")))


def result(comments, head: "str | None") -> "dict | None":
    """The result that counts for the commit `head`, of an issue's comments: the newest
    result of the run that is about this commit; None when the run has written none.
    `comments` are (text, its writer's login, its writer's kind), the oldest first, each
    text in its writer's latest own version. A result that cannot be read is about every
    commit: after it nothing older counts. `head` None: the newest result of the run,
    whatever commit it is about (the proposer's side, which does not read the commit
    back, says how a proposal stands by it)."""
    for text, login, kind in reversed(list(comments)):
        got = read(text) if by_the_run(login, kind) else None
        if got and (got["why"] or head is None or got["head"] == head):
            return got
    return None


def passed(got: "dict | None") -> "str | None":
    """The commit a result judged and passed, by its full id; None for any other result and
    for none."""
    return got["head"] if got and got["outcome"] == SUCCESS else None


def stands(*, pull: "str | None" = None, returned: bool = False, unfinished: bool = False, outcome: "str | None" = None,
           created: str = "", now: "float | None" = None) -> str:
    """How a proposal stands, as a name of interface A's STATUSES (handover_app), of what GitHub holds: the state of the pull request
    made for it (OPEN, MERGED, CLOSED; None without one), whether the city's people handed it back, whether its data is not all in,
    the outcome of the newest result that counts (SUCCESS, FAILURE, ERROR; None for no result) and the time the issue was made
    (GitHub's `2026-11-29T10:00:00Z`; empty when unknown, which is never late). `now` is the time of the reader, in seconds."""
    if pull:
        return {"OPEN": "public", "MERGED": "merged"}.get(pull, "closed")
    if returned:
        return "returned"
    try:
        late = (time.time() if now is None else now) - calendar.timegm(time.strptime(created, "%Y-%m-%dT%H:%M:%SZ")) > LATE
    except ValueError:                  # no time, or one that cannot be read: never late
        late = False
    if unfinished:
        return "stalled" if late else "sending"
    if outcome == FAILURE:
        return "failed"
    return {SUCCESS: "screening", ERROR: "stalled"}.get(outcome) or ("stalled" if late else "checking")


def is_a_row(*, closed: bool, pull: "str | None", returned: bool, outcome: "str | None") -> bool:
    """Whether an issue is a row of the proposer's list. One that is closed with no pull request, no return and no `failure` is none:
    nobody took it up and nothing was found in it (its sender closed it, or sent the proposal again); it stands with the other issues."""
    return not closed or bool(pull) or returned or outcome == FAILURE


def tables() -> dict:
    """The tables of the documents, by name, each as (column heads, rows)."""
    commit, main = "<the 40 characters of the commit id>", "<the 40 characters of main's commit id>"
    marks = [(f"`{name}`", meaning, f"`{MARK.format(format=FORMAT, outcome=name, head=commit, base=main)}`") for name, meaning in OUTCOMES.items()]
    said = [(f"`{name}`", sentence) for name, sentence in SAYS.items()] + [
        ("before the rows that refuse", FOUND), ("before the rows that only note", NOTED),
        (f"after {MAX_LINES} findings of one kind", MORE.format(more="<n>")), ("in place of a finding that would count as image data", NOT_SHOWN)]
    return {"outcomes": (("Outcome", "Meaning", "The comment's first line"), marks),
            "sentences": (("Where", "The text for people"), said)}
