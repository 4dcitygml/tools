# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Issue stage: put before a person what the intake read back.

Lines to read and files to open: the list, one proposal with what its commit brings,
and what is no proposal. This module reads no other file of this work, asks nothing
of GitHub or git and decides nothing: it is handed what issue_intake.py read and, for
a proposal, what issue_receiving.py found in its commit. This is the
intake's screen.

A sender's words are never printed as they come: control characters are taken out,
and they stand behind a bar so that they cannot pass for the tool's own lines. Where
the tool writes one line of its own with such words in it (the list, an alert, a
refusal), they cannot begin a new line. A text is cut in print only when all of it is
in a file, and the line says which.
"""
from __future__ import annotations

import datetime
import json
import os

from interfaces.handover_issue import RIGHTS_TRAILER
from shared.git_client import joined

# What this module reads of an issue's record (the names are issue_intake.GOT's).
TAKES = ("number", "kind", "why", "author", "returned", "foreign", "abandoned", "words", "cargo", "head", "texts",
         "closed", "defect", "result", "over", "crowded")
SHOWN = 1500         # characters of a text that are printed, when all of it is in a file; no text is cut otherwise
# Besides the control characters below the space: DEL and the second set of control characters, what turns the
# direction of writing (embeddings, overrides, isolates and the marks LRM, RLM, ALM), the space of no width, the word
# joiner and the byte order mark, the two separators that break a line, and halves of a character that cannot be printed.
# The joiners U+200C and U+200D stay: some scripts and emoji are written with them.
_UNSEEN = {0x7F, *range(0x80, 0xA0), *range(0x202A, 0x202F), *range(0x2066, 0x206A), 0x200E, 0x200F, 0x061C,
           0x200B, 0x2060, 0xFEFF, 0x2028, 0x2029, *range(0xD800, 0xE000)}


def shown(text: str, line: bool = False) -> str:
    """A sender's words as they may be printed: nothing in them moves the cursor, clears the
    screen or turns the writing round; "?" stands for what was taken out. With `line`, for
    a line of the tool's own, nothing in them begins a new line either."""
    kept = "" if line else "\n\t"
    return "".join(ch if ch in kept or (ord(ch) >= 32 and ord(ch) not in _UNSEEN) else "?" for ch in text)


def _saved(out: str, name: str, text: str) -> str:
    """Write a text into a file of `out`, all of it and as it is, and return the file's path."""
    os.makedirs(out, exist_ok=True)
    path = os.path.join(out, name)
    with open(path, "w", encoding="utf-8", errors="backslashreplace") as fh:
        fh.write(text)
    return path


def _quoted(label: str, text: str, whole: str = "") -> list:
    """Lines that cannot be taken for the tool's own: each begins with the label and a bar.
    `whole` is the file that holds all of the text; only then is a long text cut in print."""
    cut = bool(whole) and len(text) > SHOWN
    more = [f"{'':>{len(label)}} | ({len(text) - SHOWN} more characters: all of it in {whole})"] if cut else []
    return [f"{label if n == 0 else '':>{len(label)}} | {line}"
            for n, line in enumerate(shown(text[:SHOWN] if cut else text).splitlines() or [""])] + more


def grouped(listed: list) -> list:
    """The issues of the intake's list, newest first, with the proposals for one building
    put together (`about`, as the intake read it): the group stands where its newest issue
    stands. A proposal that does not say both its tile and its building is of no building: it
    stands alone."""
    groups: dict = {}
    for got in listed:
        about = got["words"]["about"]
        groups.setdefault(about if about and all(about) else got["number"], []).append(got)
    return list(groups.values())


def followed(listed: list) -> dict:
    """{number: the number of the same sender's newer issue for the same building} for the issues of the intake's list that one follows:
    the one owner of "a later send follows it" for the command line's note and the screen's notice."""
    return {got["number"]: newer for group in grouped(listed) for place, got in enumerate(group)
            for newer in [next((g["number"] for g in group[:place] if g["author"] == got["author"]), None)] if newer}


COMMENTS = "comment(s) with image data that is not the proposal's, or with a history too long to read"      # anyone else's, or the proposer's besides the data
RUN = "the run on the issue (the gate): {stands}"
NO_RESULT = "no result yet for this commit"
OWN_LOOK = "this computer's own look at the commit (not the gate):"
OVER = "its pull request was closed without merging: say so on the issue and close it, with close"


def stands(got: dict) -> str:
    """How the run on the issue stands for a proposal's commit: the outcome of its result, as
    the result names it, or that there is none yet."""
    return got["result"]["outcome"] if got["result"] else NO_RESULT
CLEAN_UP = "to clean up (taken up or closed, and something is left that only an admin can remove):"


def _line(got: dict, notes: list) -> str:
    return (f"#{got['number']:<5} {got['kind']:<14} by {got['author']:<20} {shown(got['words']['title'], line=True)}"
            + (f" ({'; '.join(notes)})" if notes else ""))


# What the issue stage says to a person comes in two forms: its English sentence (the command line, and what is written on GitHub) and a
# code with its values, which a screen words in its own language (handover_screen.SAID). The kit holds no catalog.
class Refused(ValueError):
    """A refusal of the issue stage: str() is its English sentence; `parts` is [{"code", "values", "text"}] (handover_screen.SAID)."""

    def __init__(self, code: str, text: str, **values):
        super().__init__(text.format(**values))
        self.parts = [{"code": code, "values": values, "text": str(self)}]


class Said(str):
    """A line of the issue stage for its reader: the English sentence as a str, and `parts` as `Refused` has them. `joined` puts
    several lines into one, `sep` between them (their parts in order); None when there is none."""

    def __new__(cls, code: str, text: str, **values):
        said = super().__new__(cls, text.format(**values))
        said.parts = [{"code": code, "values": values, "text": str(said)}]
        return said

    @classmethod
    def joined(cls, *lines: "Said | None", sep: str = " ") -> "Said | None":
        lines = [line for line in lines if line]
        if not lines:
            return None
        said = str.__new__(cls, sep.join(lines))
        said.parts = [part for line in lines for part in line.parts]
        return said


# Of an issue that holds more conversation than the intake reads of one (issue_intake.COMMENTS, PERMISSION_READS): the one sentence, on
# the list and in a refusal.
CROWDED = ("too much conversation to count the OKs and returns here: this issue is not published or merged; "
           "for a person to look at on GitHub")
SKIPPED = "not read here, {n} (too costly to read; for a person to look at on GitHub): {numbers}"
PUBLISHED = "published, to merge when enough have given their OK (merge):"


def list_lines(listed: list, cleanup: list = (), published: list = (), skipped: list = ()) -> list:
    """The intake's list: a line an issue, proposals for one building together, an empty
    line between the groups. Then, under a heading of its own, what is published and waits for its
    merge (`published`), and what is still to clean up (`cleanup`): issues that are taken up or
    closed, each with what there is to remove. Last, in one line, the issues that were not
    read (`skipped`: (number, why) as issue_intake.intake_list gives them)."""
    lines, later = [], followed(listed)
    for group in grouped(listed):
        for got in group:
            newer = later.get(got["number"])
            notes = [got["why"]] * bool(got["why"]) + ["returned"] * got["returned"]
            notes += [f"its sender sent #{newer} after it"] * bool(newer)
            notes += [CROWDED] * got["crowded"]
            notes += [f"{COMMENTS}, to delete with delete-comment: {got['foreign']}"] * bool(got["foreign"])
            notes += [OVER] if got["over"] else [f"run: {stands(got)}"] * (got["cargo"] is not None and not got["crowded"])      # crowded: the result was not read
            lines.append(_line(got, notes))
        lines.append("")
    for got in published:
        lines += [PUBLISHED] * (got is published[0]) + [_line(got, ["its pull request is open"])] + [""] * (got is published[-1])
    for got in cleanup:
        what = ("the issue, with delete: it was closed and never taken up, and its data stays in the edit history"
                if got["abandoned"] and not got["defect"] else f"{COMMENTS}, with delete-comment: {got['foreign']}")
        lines += [CLEAN_UP] * (got is cleanup[0]) + [_line(got, ["to remove: " + what])] + [""] * (got is cleanup[-1])
    numbers = sorted(number for number, _why in skipped)
    return lines + [SKIPPED.format(n=len(numbers), numbers=", ".join(f"#{number}" for number in numbers))] * bool(numbers)


def show_lines(got: dict, oks: list, out: str, report: "dict | None" = None) -> list:
    """One issue of the intake: a proposal with its title and description (the words that
    become the pull request's), how the run on the issue stands for its commit, with the
    result's text, and, when the report on its received commit is given, what the commit
    brings (`look`), under a line that says that this look is not the gate; anything else
    with its original texts saved for a person. `oks` are the OKs given so far for its commit."""
    lines = [f"#{got['number']} kind={got['kind']} {got['why']} by={got['author']}" + (" returned" if got["returned"] else "")
             + (" closed" if got["closed"] else "")]
    if got["cargo"] is None:              # the intake's record holds a cargo for a proposal and for nothing else
        lines.append("not a proposal: for a person to look at and, if it is of use, to take up by hand")
        return lines + ["   " + path for path in save_originals(got, out)]
    said = got["words"]
    lines.append(f"about: {json.dumps(said['about'], ensure_ascii=True)}")
    lines += _quoted("      title", said["title"])
    lines += _quoted("description", said["text"].strip(), _saved(out, f"issue{got['number']}_description.txt", said["text"]))
    lines.append(f"bundle: {len(got['cargo'])} bytes, SHA-256 matches")
    lines += [f"{COMMENTS}, to delete with delete-comment: {got['foreign']}"] * bool(got["foreign"])
    lines += [CROWDED] if got["crowded"] else [RUN.format(stands=stands(got))]      # crowded: the result was not read, so nothing is said of the run
    lines += _quoted("     result", got["result"]["text"]) if got["result"] else []
    lines += [OWN_LOOK, *look(got["number"], report, out)] if report else []
    return lines + [f"OKs so far: {oks or 'none'}", f"reviewed id: {got['head']}"]


def _date(written: str) -> str:
    """A date of a commit object ("seconds zone") as a person reads it, in the zone it names."""
    try:
        seconds, zone = written.split()
        if len(zone) != 5 or zone[0] not in "+-":
            raise ValueError(zone)
        minutes = (int(zone[1:3]) * 60 + int(zone[3:5])) * (-1 if zone[0] == "-" else 1)
        told = datetime.datetime.fromtimestamp(int(seconds), datetime.timezone(datetime.timedelta(minutes=minutes)))
        return f"{told:%Y-%m-%d %H:%M:%S} {zone}"
    except (ValueError, OverflowError, OSError, IndexError):
        return f"not a date that can be read: {shown(written, line=True)!r}"


NOTE = "NOTE: the city's checks note this in {row}; it does not hold the proposal up:"


def findings(checked: "list | None", refusing: bool) -> list:
    """What the city's checks said (issue_receiving.FOUND's "checked"), the rows that refuse
    or the rows that note: each row's findings behind a bar with the row as the label, and
    for a note a line of its own before them. The findings may quote a sender's words."""
    lines = []
    for row, refuses, found in checked or []:
        if refuses == refusing:
            lines += [] if refuses else [NOTE.format(row=shown(row, line=True))]
            lines += _quoted(f"  {row}", "\n".join(found) or "(no finding given)")
    return lines


def look(number: int, report: dict, out: str) -> list:
    """What a received proposal brings, put before a person: the commit and who made it
    and when, the commit object itself (every byte, in a file), its message, the new text
    of every data file and every image the commit adds or changes (each also written to
    `out` in full), what the machine asks the person to judge (ALERT) and what the city's
    checks note (NOTE), and last the verdict, with the findings of the city's checks under
    their refusal. `report` is issue_receiving.report."""
    os.makedirs(out, exist_ok=True)
    lines = [f"commit {report['head']} on {report['base'][:10]}"]
    facts = report["facts"]
    for who, name, date in zip(("author", "committer"), facts["names"], report["dates"]):
        address = facts[who]
        lines.append(f"  {who}: {shown(name, line=True)!r} <{shown(address, line=True)}>")
        lines.append(f"  {who}'s date and time zone: {_date(date)}")
    whole = os.path.join(out, f"issue{number}_commit.txt")
    with open(whole, "wb") as fh:
        fh.write(report["commit"])
    lines.append(f"  the commit object as git holds it, all of it: {whole} ({len(report['commit'])} bytes)")
    lines += _quoted("    message", facts["message"], _saved(out, f"issue{number}_message.txt", facts["message"]))
    lines.append(f"  rights text agreed (the commit's `{RIGHTS_TRAILER}:` trailer): {shown(report['rights'], line=True) or '(not stated)'}")
    lines += [f"  {file['status']} {file['path']!r} ({file['size']} bytes)" for file in facts["files"]]
    for index, (path, places) in enumerate(report["texts"]):
        was, now = joined(places)
        target = _saved(out, f"issue{number}_text{index}.txt", now)
        lines += [f"  new text in {path!r} ({len(now)} characters, all of it in {target}):",
                  *(_quoted("    was", was, _saved(out, f"issue{number}_text{index}_was.txt", was)) if was else []),
                  *_quoted("    now", now, target)]
    sizes = {path: f"{width} x {height} pixels" + (f", JPEG quality {quality}" if quality else "") if width else "size not read"
             for path, width, height, quality in report["images"]}
    for index, (path, raw) in enumerate(report["pictures"]):
        target = os.path.join(out, f"issue{number}_image{index}{os.path.splitext(path)[1]}")
        with open(target, "wb") as fh:
            fh.write(raw)
        lines.append(f"  image to look at: {target} ({path!r}, {len(raw)} bytes, {sizes[path]})")
    lines += [f"ALERT: {shown(alert, line=True)}" for alert in report["alerts"]]      # a path, a part's kind: the sender's too
    lines += findings(report["checked"], refusing=False)
    refused = [f"REFUSED: {shown(problem, line=True)}" for problem in report["problems"]]
    return lines + (refused + findings(report["checked"], refusing=True) if refused else ["the commit passes the checks"])


def save_originals(got: dict, out: str) -> list:
    """What is not a proposal is handled by a person: write the original texts of an
    issue to files and return the paths. Nothing is taken out of them: attachments and
    embedded images are links to places outside the repository, and stand in the texts."""
    return [_saved(out, f"issue{got['number']}_text{index}.txt", text) for index, text in enumerate(got["texts"])]
