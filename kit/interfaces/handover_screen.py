# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Interface: what the screen of the city's staff is handed by the issue stage, and what it asks.

The screen is the hub's (a person looks at a proposal on its issue); the command line is the
same functions without it. Plain data that can be written as JSON. The words of a sender are
handed with what could move a cursor or turn the writing taken out (issue_showing.shown).

This file is the one owner of the fields and of the actions; the issue stage fills them
(issue_screen.py), a screen reads them. It holds nothing else and reads nothing of this work.
"""
from __future__ import annotations

# The pages of the screen, one a step (issue_screen.lists): where each proposal stands, placed by the kit. An open proposal is on one
# step at most; the record holds every proposal, open or closed.
PAGES = {
    "person": "[[row]]: the page of person n is the n-th list, n = 1 .. the OKs the city asks for: open proposals the run passed, with no pull request, that n-1 of the city's staff have given their OK for this commit; one with every OK given and no pull request (the publication was cut) is on the last, `unfinished`",
    "final": "[row]: open proposals, not handed back, whose published copy is open: taken in with `merge` once `mergeable`; one that `conflict`s or whose `check` failed can only be closed (`close`, which tells the proposer); any other waits for its check or for GitHub to know whether it conflicts",
    "maintenance": "[{number, pull, case, does}]: what the maintenance walk shows one at a time, each with what its OK does (MAINTENANCE)",
    "record": "[row]: every proposal, open or closed, the newest first, 50 issues a read; `progress` and `open` say how each stands",
    "cursor": "The record's next page, to be handed back to read it; None after the last",
    "open": "How many proposals are open",
    "skipped": "[number]: issues that are no proposal, or whose texts or conversation are more than is read of one: on no page, for a person to look at on GitHub's page",
}
# The cases of the maintenance walk (issue_intake.forsaken): `case` and what its OK does (`does`).
MAINTENANCE = {
    "left-open": "A published copy left open on a closed issue. `let-go`: the copy is closed and its branch deleted; nothing is written on the issue",
    "check-failed": "A published copy whose check failed. `close`: the copy is closed, the proposer is told and the issue is closed",
    "over": "A pull request closed without a merge while its issue stays open. `close`: the proposer is told and the issue is closed",
    "returned": "A published copy open on an issue handed back (the return was written while the copy was made). `let-go`: the copy is closed and its branch deleted; the issue stays as the return left it",
}
# A line of a page: one proposal.
ROW = {
    "number": "The issue's number",
    "title": "The proposal's title",
    "author": "The proposer's login",
    "kind": "What the issue is (handover_issue.KINDS): only a `proposal` is looked at on the screen",
    "why": "With a kind that is no proposal: why it is none",
    "tile": "The data file or tile the proposal says it is about, empty when it does not say",
    "gid": "The building the proposal says it is about, empty when it does not say",
    "run": "How the run on the issue stands for the commit: its outcome (success, failure, error), empty while it has written none",
    "progress": "What the record says of it: `running` (the run on the issue, or the published copy's check, has not ended), `passed`, `to-fix` (the run or the check found something), `did-not-finish` (the run did not finish: it said so, or wrote nothing in two hours)",
    "open": "The issue is open",
    "state": "How the proposal stands (handover_app.STATUSES), by the one owner the proposer's list has too: `stalled` is a run that did not finish, or none in two hours. None for a proposal with too much conversation (`crowded`) and no pull request: its result and its returns were not read",
    "later": "The number of a later issue of the same sender for the same building, 0 when none: a note beside the row's own decision, which it leaves as it is, with `dismiss` as one more action",
    "returned": "One of the city's staff handed the proposal back",
    "over": "Its published copy was closed without a merge: it is to be closed with `close`",
    "crowded": "The issue holds more conversation than is read of one (comments, or accounts that wrote an OK or a return): its OKs and returns are not counted and nothing is published of it",
    "looked": "How many of the city's staff have given their OK for this commit",
    "needed": "How many OKs the city asks for before a proposal is published",
    "unfinished": "Every OK the city asks for is given and there is no pull request: the publication was cut, and an OK (also by one who gave it) completes it",
    "check": "The published copy's one check: `pending`, `passed` or `failed`; empty without an open published copy",
    "conflict": "The open published copy cannot be merged because main moved",
    "mergeable": "The open published copy's check has passed and it has no conflict: `merge` is of use",
}
# One proposal comes in parts, so that a screen can show each as soon as it is there. HEAD is what GitHub alone says (issue_intake.load):
# the row (`needed` and what follows from it are the list's) and the proposer's words, no git and no look at the commit.
HEAD = {
    **{name: text for name, text in ROW.items() if name not in ("needed", "later", "unfinished")},
    "description": "What the proposer wrote for the pull request's text",
    "head": "The commit the issue holds now: the content answer's `head` is the one `ok` is given for",
    "oks": "The logins of the city's staff whose OK counts for this commit",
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
    "changes": "[{path, places}]: of every data file the commit adds or changes, [(lines removed, lines added)] place by place, \"\" for a side with nothing there",
    "images": "[{path, width, height, quality, media, before, after}]: every image the commit adds or changes, as base64; `before` is empty for a new one",
    "alerts": "What the machine asks the person to judge",
    "problems": "What is wrong with the commit as it stands (the kit's own judging); with one the proposal gets no OK",
}
# What the city's staff do with a proposal, the same functions on the command line: `ok` gives this account's OK for `reviewed`
# (the commit shown) and, with the last OK the city asks for, publishes: it makes the pull request and never merges; `merge` is a
# person's, once the copy's check has passed;
# `return` takes one or more of handover_reply.REASONS. On the screen both come with `answers`, {point: "yes" | "no"}: an OK needs
# every point that applies answered yes, and a return names the points that apply and are answered no.
ACTIONS = {
    "ok": "Give an OK for the commit that was looked at; the last one publishes the proposal (makes its pull request)",
    "merge": "Take the published copy in, once its check has passed and it has no conflict; the merge commit names those who looked",
    "return": "Hand the proposal back, with one or more of the fixed reasons",
    "close": "Say that a published copy was closed without a merge, or that its check failed or it conflicts (its copy is closed then), and close the issue",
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
# What the issue stage says to a person, as codes: a refusal (an exception) carries `parts`, a line said after an action is the reply's
# `said`; each part is {"code", "values", "text"}, `text` the kit's English sentence (the command line, and what is written on GitHub).
# A screen words a part from its code and values in its own language, and shows `text` only for a code it does not know (an older or
# newer kit). Values that name accounts are lists of logins (`looked`, `reworded`); `why` is GitHub's or git's own words.
SAID = {
    # refusals of an action
    "not-a-proposal": "{number}, {kind}: the issue is no proposal; it is for a person to look at on GitHub's page",
    "gone-returned": "{number}: the proposal is on no page any more, it was handed back (Gone, `fate` returned)",
    "gone-taken-in": "{number}: the proposal is on no page any more, it was taken into the city's data (Gone, `fate` taken-in)",
    "gone-closed": "{number}: the proposal is on no page any more, it was closed (Gone, `fate` closed)",
    "changed": "The proposal changed since it was shown: it is looked at again",
    "not-seen": "The OK is for a commit whose content was not shown here: the proposal is opened again",
    "own-return": "A proposal is not handed back by its proposer",
    "own-publish": "A proposal is not published by its proposer",
    "already": "This account gave its OK for this commit already; others are still awaited",
    "not-yes": "An OK needs every point answered yes",
    "no-no": "A return needs a point answered no",
    "not-followed": "{number}: no later send of its sender follows this issue, so it is not closed here",
    "unknown-action": "{action}, {known}: the action is not known",
    "handed-back": "The proposal was handed back: its proposer sends it again",
    "is-closed": "{number}: the issue is closed; a closed proposal gets no OK and is not published or taken in",
    "is-over": "{pull}, {number}: its published copy was closed without a merge; the issue is to be closed (`close`)",
    "copy-stays": "{number}, {pull}, {why}: the published copy could not be closed (it is being taken in, or GitHub did not answer); nothing was written",
    "taken-up": "{pull}: the proposal is published already",
    "cannot-publish": "{number}, {kind}: the issue is no proposal that can be published",
    "no-push": "Only people who may write to the city repository publish a proposal",
    "crowded": "{number}: too much conversation to count the OKs and returns here; for a person on GitHub's page",
    "too-much": "The issue's edit histories are more than is read here; for a person on GitHub's page",
    "run-none": "{number}: the run on the issue has no result for this commit yet",
    "run-failure": "{number}: the run on the issue found something to put right; the proposer proposes again",
    "run-error": "{number}: the run on the issue could not finish; the proposer sends again",
    "not-tied": "{pull}, {branch}, {number}, {line}: a pull request on the copy's branch is not tied to the issue; for a person to put right",
    "no-noreply": "GitHub names no account id for this token: no merge is asked",
    "no-open-pull": "{number}: the issue has no open published copy; only a published proposal is taken in",
    "not-fair-copy": "{pull}, {why}: the pull request is not the fair copy of what the run passed; not taken in",
    "oks-missing": "{pull}, {n}, {needed}, {looked}: OKs are missing for its commit; not taken in",
    "check-not-passed": "{pull}: its check has not passed, or it conflicts; not taken in",
    "reasons-needed": "{reasons}: a return names one or more of the fixed reasons",
    "not-returnable": "Only a proposal that is not yet published is handed back",
    "not-closable": "{number}: no published copy of the issue was closed without a merge or is stuck; nothing is done",
    "not-a-copy": "{pull}, {number}: the pull request is no open copy made for the issue, or the issue is open and not handed back; nothing is done",
    "not-ready-folders": "The intake cannot work yet: the city's declaration names no data folders; for the city to put right, the proposal waits and is not refused",
    "not-ready-reviewers": "{why}: the intake cannot work yet, the city's declaration says this of how many people look; for the city to put right, the proposal waits and is not refused",
    "commit-refused": "{problems}: the commit is refused; `problems` is the kit's own English sentences, or the city's checks' (as `why` is GitHub's words)",
    # what an action did (the reply's `said`, beside `outcome`)
    "ok-more": "{n}, {needed}, {looked}: the OK is written; more OKs are awaited",
    "reworded": "{reworded}: their OKs were given for other words of the proposal and do not count",
    "published": "{pull}, {url}: the proposal is published (its pull request is made)",
    "dismissed": "{number}: the issue is closed; a later send of its sender follows it",
    "merged": "{pull}, {looked}: taken in; the merge commit names those who looked",
    "returned": "{number}: handed back",
    "closed": "{number}: said on the issue that its published copy was closed without a merge, and closed",
    # lines for the writer, after a return or a close (the reply's `said` after the action's own part, and `let_go`'s line)
    "not-shown-return": "The proposer's side will not show this return as the city's: GitHub does not name the account as of the city on it",
    "not-shown-line": "The proposer's side will not show this line as the city's: GitHub does not name the account as of the city on it",
    "branch-stays": "{branch}, {why}: the copy's branch could not be deleted; delete it on GitHub",
}
