# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Interface: what the screen of the city's people is handed by the issue stage, and what it asks.

The screen is the hub's (a person looks at a proposal on its issue); the command line is the
same functions without it. Plain data that can be written as JSON. The words of a sender are
handed with what could move a cursor or turn the writing taken out (issue_showing.shown).

This file is the one owner of the fields and of the actions; the issue stage fills them
(issue_screen.py), a screen reads them. It holds nothing else and reads nothing of this work.
"""
from __future__ import annotations

# A line of the list: one proposal, or one issue that is none (its `kind` says so and the city's people
# look at it on GitHub's page).
ROW = {
    "number": "The issue's number",
    "title": "The proposal's title",
    "author": "The proposer's login",
    "kind": "What the issue is (handover_issue.KINDS): only a `proposal` is looked at on the screen",
    "why": "With a kind that is no proposal: why it is none",
    "tile": "The data file or tile the proposal says it is about, empty when it does not say",
    "gid": "The building the proposal says it is about, empty when it does not say",
    "run": "How the run on the issue stands for the commit: its outcome (success, failure, error), empty while it has written none",
    "state": "How the proposal stands (handover_app.STATUSES), by the one owner the proposer's list has too: `stalled` is a run that did not finish, or none in two hours",
    "later": "The number of a later issue of the same sender for the same building, 0 when none: a note beside the row's own decision, which it leaves as it is, with `dismiss` as one more action",
    "returned": "A person of the city handed the proposal back",
    "over": "Its published copy was closed without a merge: it is to be closed with `close`",
    "looked": "How many of the city's people have given their OK for this commit",
    "needed": "How many OKs the city asks for before a proposal is published",
    "stuck": "A published copy that cannot go on by itself, empty otherwise: `check-failed`, `conflict` (main moved) or `auto-merge-off`",
    "mergeable": "A published copy whose check has passed and that has no conflict: `merge` is of use",
}
# One proposal comes in parts, so that a screen can show each as soon as it is there. HEAD is what GitHub alone says (issue_intake.load):
# the row (`needed` is the list's) and the proposer's words, no git and no look at the commit.
HEAD = {
    **{name: text for name, text in ROW.items() if name not in ("needed", "later")},
    "description": "What the proposer wrote for the pull request's text",
    "head": "The commit the issue holds now: the content answer's `head` is the one `ok` is given for",
    "oks": "The logins of the city's people whose OK counts for this commit",
    "pull": "The published copy ({number, url, state}), None before there is one",
    "result": "The run's text on the issue for this commit, empty when it has written none",
}
# CONTENT is what the received commit brings (issue_receiving.report): nobody decides before it is there.
CONTENT = {
    "head": "The commit this content is of: the OK is given for it, and the page shows nothing from another commit",
    "needed": ROW["needed"],
    "boxes": "[{name, text, reason}]: the points the person answers yes or no, only those that apply (handover_reply.BOXES); `reason` is what a return says for an unticked one",
    "message": "The commit's message",
    "rights": "The version of the rights text the proposer agreed to: the `Rights-Text:` trailer of the commit's message, empty when it names none",
    "files": "[{status, path, size}]: every file the commit adds, changes or removes",
    "changes": "[{path, was, now}]: of every data file the commit adds or changes, the lines removed and the lines added, one place set off from the next by a line `\u2026`",
    "images": "[{path, width, height, quality, media, before, after}]: every image the commit adds or changes, as base64; `before` is empty for a new one",
    "alerts": "What the machine asks the person to judge",
    "problems": "What is wrong with the commit as it stands (the kit's own judging); with one the proposal gets no OK",
}
# What the city's people do with a proposal, the same functions on the command line: `ok` gives this account's OK for `reviewed`
# (the commit shown) and, with the last OK the city asks for, publishes and has GitHub merge the copy once its check has passed;
# `return` takes one or more of handover_reply.REASONS. On the screen both come with `answers`, {point: "yes" | "no"}: an OK needs
# every point that applies answered yes, and a return names the points that apply and are answered no.
ACTIONS = {
    "ok": "Give an OK for the commit that was looked at; the last one publishes the proposal",
    "merge": "Merge the published copy; the merge commit names those who looked",
    "return": "Hand the proposal back, with one or more of the fixed reasons",
    "close": "Say that a published copy was closed without a merge or is stuck (its copy is closed then), and close the issue",
    "dismiss": "Close an issue that a later issue of the same sender for the same building follows, as not planned, with no comment; refused for any other",
}
# What the screen needs besides HEAD and CONTENT and cannot carry as JSON (bytes): where a 3D view of the building before and after the
# proposal is made from, and which building the proposal is about. `data` is [(path, the file before or None, the file after)] of the CityGML files the commit adds or changes;
# `pictures` is {path: bytes} of the images it adds or changes; `base` is the parent commit, which the intake's own clone holds, so that
# every image the commit leaves as it was is read there.
SOURCES = {
    "tile": "The data file or tile the proposal says it is about, empty when it does not say",
    "gid": "The building the proposal says it is about, empty when it does not say",
    "message": "The commit's message (the building's id is in its `Building:` trailer)",
    "images": "Whether the commit adds or changes an image",
    "head": "The commit that is shown",
    "base": "Its parent: what the building was before",
    "data": "[(path, before, after)]: the CityGML files the commit adds (before None) or changes, whole",
    "pictures": "{path: bytes}: the images the commit adds or changes, as the commit has them",
}
