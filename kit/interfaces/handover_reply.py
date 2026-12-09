# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Interface: what the city's staff write back on an issue.

A decision about a proposal is a comment of one of the city's staff that begins
"Screening:", read in its author's latest own version. The intake writes these lines;
the proposer's side reads them to say how a submission stands. The city's staff are
the public members of the city's organisation and the collaborators of its repository:
what a comment says of its writer (OF_THE_CITY), which the proposer's side reads when it
may not ask more. The intake reads no such word: it counts those who may write to the
repository, asked of GitHub for each account that wrote a decision (gh_client.of_the_city),
and tells one of its people whose comment does not say so.

This file holds nothing else and reads nothing of this work. The reasons are written
for the public: no detail of what was seen.
"""
from __future__ import annotations

import hashlib
import json
import re

# An OK is for what the person saw: the commit AND the proposer's words that go into the pull request (the issue's title and its text).
# The line, which the tool writes, names both: the commit, and a digest of the commit's id, the title and the text (`words_digest`). An OK
# counts only while the issue's words give the same digest; a line without one (written before this) counts for nothing. The run's result
# is about the commit alone and carries no digest.
OK_RE = re.compile(r"Screening: OK `([0-9a-f]{40})` for the words `([0-9a-f]{40})`")
OK_LINE = "Screening: OK `{token}` for the words `{words}`"
RETURNED = "Screening: returned"
RETURNED_LINE = RETURNED + " - reason: {reason}. A proposal handed back is not taken up as it is; send it again."
SEPARATOR = "; "      # between the reasons of one return (a return may name several)
REMOVED_LINE = "This issue will be removed - reason: {reason}."
# A proposal that was published and then closed without being taken in is over in that form: the city's staff say so
# here, where the proposer reads, and close the issue. The line takes no words of its writer's.
CLOSED = "Screening: closed"
CLOSED_REASON = ("the published copy of this proposal was closed without being taken into the city's data. "
                 "The proposal is not taken up as it is; it can be sent again.")      # also the reason the proposer's list shows for such a proposal
CLOSED_LINE = CLOSED + " - " + CLOSED_REASON
OF_THE_CITY = ("OWNER", "MEMBER", "COLLABORATOR")     # a comment's `author_association` when its writer is of the city
REASONS = {
    "personal-data": "an image or a text may show a person or personal information",
    "rights": "the rights to an image are not clear",
    "target": "the change does not fit the building it names",
    "quality": "an image cannot be used as it is",
    "not-with-the-tool": "it was sent in another way than with the editing tools: please send it with the Attribute Editor or the Texture Editor",
    "not-acceptable": "the proposal does not keep the rules (one building, data files only, sent from your own account)",
}
# What a person ticks when looking at a proposal: each reason a person judges, said the other way round (the same names as REASONS;
# `not-with-the-tool` and `not-acceptable` are found by the machine and are no boxes). A proposal is given an OK when every box that
# applies is ticked, and handed back with the reasons of the boxes that are not. The image boxes apply when the commit brings an image.
BOXES = {
    "personal-data": "no person or personal information can be seen",
    "rights": "the rights to the images are clear",
    "target": "the change fits the building it names",
    "quality": "the images can be used as they are",
}
IMAGE_BOXES = ("personal-data", "rights", "quality")


def words_digest(token: str, title: str, text: str) -> str:
    """What an OK holds for: 40 hexadecimal characters of SHA-256 over the commit's id, the issue's title and the text that becomes the pull
    request's (the words of handover_issue.words_of), as JSON, so that no title and text can be moved into one another."""
    return hashlib.sha256(json.dumps([token, title, text], ensure_ascii=False).encode("utf-8")).hexdigest()[:40]


def ok_line(token: str, title: str, text: str) -> str:
    """The OK for a commit with the words it was looked at with."""
    return OK_LINE.format(token=token, words=words_digest(token, title, text))


def boxes(with_image: bool) -> list:
    """The names of the boxes that apply to a proposal whose commit brings an image or not."""
    return [name for name in BOXES if with_image or name not in IMAGE_BOXES]


def reason_text(names: list) -> str:
    """The words of a return for these fixed reasons, in the order of REASONS."""
    return SEPARATOR.join(text for name, text in REASONS.items() if name in names)


def returned_reasons(body: str) -> "list | None":
    """The names of the reasons when a comment hands a proposal back (an empty list when its
    reasons are not the fixed ones, one or several, as `reason_text` writes them); None for any other comment."""
    body = body.strip()
    if not body.startswith(RETURNED):
        return None
    head, tail = RETURNED_LINE.split("{reason}")
    if not (body.startswith(head) and body.endswith(tail)):
        return []
    names, rest = [], body[len(head):len(body) - len(tail)]
    while rest:
        found = next((name for name, text in REASONS.items() if name not in names and (rest == text or rest.startswith(text + SEPARATOR))), None)
        if found is None:
            return []
        names.append(found)
        rest = rest[len(REASONS[found]) + len(SEPARATOR):]
    return names


def tables() -> dict:
    """The tables of the documents, by name, each as (column heads, rows)."""
    commit = "<the 40 characters of the commit id>"
    decisions = [("OK, for the commit and the words that were looked at", OK_LINE.format(token=commit, words="<the 40 characters of the digest of the commit, the title and the text>")),
                 ("Return", RETURNED_LINE.format(reason="<reason>")), ("Before a deletion", REMOVED_LINE.format(reason="<reason>")),
                 ("Published, then closed without being taken in", CLOSED_LINE)]
    return {"decisions": (("Decision", "The comment"), [(name, f"`` {line} ``") for name, line in decisions]),
            "reasons": (("Reason", "Its words"), [(f"`{name}`", text) for name, text in REASONS.items()])}
