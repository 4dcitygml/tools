# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Interface A: what an application hands to the kit and gets back.

Plain data that can be written as JSON, whatever carries it: a command line's standard
input and output, a function call, later a local HTTP request. An application knows
proposals, receipts and states. It does not know how a submission travels (the issue's
layout, the bundle): that is interface 1.

This definition is the one owner of the fields, their types and the fixed names. The
check of both sides (`check`) and the tables of the documents (`tables`) are derived
from it; a document that differs from it fails a test.

Compatibility, as for interface 1: an addition is not a breaking change, and a reader
does not pass on what it does not know (`check` returns the known fields only). A
reader refuses an operation, a kind or a fixed name it does not know.

This file holds nothing else and reads nothing of this work.
"""
from __future__ import annotations

import re

FORMAT = "app v1"
TEXT, NUMBER = "text", "number"
BASE = "origin/main"        # what a proposal builds on when it does not say
_TYPES = {TEXT: str, NUMBER: int}
REPOSITORY = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")      # owner/name, as the city's schema (schemas/city/4dcitygml.schema.json, `repo`) takes it: its owner
COMMIT = re.compile(r"[0-9a-f]{40}")
TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:Z|[+-]\d{2}:\d{2})")      # a time with its offset, as GitHub or Python writes it

STAGES = {
    "bundle": "The proposal's commit is being packed",
    "waiting": "The issue exists (the receipt is known); the kit waits before it adds the data",
    "data": "The data is being added, part by part",
}
# The issue is where the proposer and the city talk: its number is the receipt. The pull request is the city's fair
# copy; once there is one, `pull_request` is the way to it, to look at and not to answer on.
STATUSES = {
    "sending": "The issue exists, its data is not in yet",
    "checking": "The data is in; the checks on the issue have not given a result yet",
    "screening": "The checks found nothing to put right; waiting for the city's people",
    "stalled": ("The checks did not finish (they said so, or gave no result, or the data was not all in, two hours after the issue was made). "
                "Nothing follows by itself: it can be sent again"),
    "failed": "The checks found something to put right; what they found is included. It will not be taken up as it is; it can be sent again",
    "returned": "The city handed it back; the reason is included. It will not be published; it can be sent again",
    "public": "The city opened the pull request, the published copy; its address is included",
    "merged": "The pull request was merged: the proposal is taken in. Its address is included, the way to the published copy",
    "closed": "The pull request was closed without a merge. The proposal is not taken up as it is; it can be sent again",
    "dropped": "Closed without being taken in: the issue was closed with no pull request, no return and no failure. It can be sent again",
    "removed": "The city deleted the issue; if it gave a reason, GitHub has mailed it to the user",
}
# What comes next for each state: one owner for every application that shows a proposal (the kit decides, the applications show).
NEXT = {"wait": "Nothing to do: it moves on by itself", "again": "The one action is to send the proposal again", "done": "Nothing more to do: it is taken in or gone"}
NEXT_OF = {"sending": "wait", "checking": "wait", "screening": "wait", "public": "wait", "stalled": "again", "failed": "again", "returned": "again",
           "closed": "again", "dropped": "again", "merged": "done", "removed": "done"}
assert set(NEXT_OF) == set(STATUSES) and set(NEXT_OF.values()) <= set(NEXT)
INVALID, REFUSED, GITHUB, UNKNOWN = "invalid-request", "refused", "github", "outcome-unknown"   # the codes by name, for the one who carries replies
ERRORS = {
    INVALID: "The request does not keep this definition. Nothing was sent; correct the request",
    REFUSED: "The kit refuses the proposal (for example too large, or no commit to send). Nothing was sent; show the reason",
    GITHUB: "GitHub refused the request, or could not be reached by a request that creates nothing. Nothing was sent; try again later",
    UNKNOWN: ("The connection broke while sending. With a receipt: the issue exists; ask for the state before sending again. "
              "Without one: the issue may or may not have been created; look at the repository's issues before sending again"),
}

# kind: (who writes it, what it is, [(field, type, required, meaning, what it may hold)]); what a field may hold is
# its fixed names, a form the whole value has (a pattern), or None for anything of its type.
# The version of the rights text the user agreed to is no field: it is a trailer of the proposal's commit (`Rights-Text:`),
# written by the application that makes the commit, which the kit hands on unchanged and refuses to send without it.
MESSAGES = {
    "send": ("app", "Send a prepared proposal", [
        ("op", TEXT, True, "The operation", ("send",)),
        ("id", TEXT, True, "Chosen by the application; every reply carries it", None),
        ("repository", TEXT, True, "The city repository, as owner/name", REPOSITORY),
        ("proposal", "proposal", True, "The prepared proposal", None),
        ("earlier", TEXT, False, "The commit id of the earlier send this one follows (the application keeps a copy of what it sent). It is a send of the same building. "
                                 "The kit then looks whether the commit being sent has already arrived (an issue of this account in this repository that carries it as its "
                                 "head and holds all its data), and sends nothing if it has; "
                                 "a corrected commit is another commit and is sent", COMMIT),
        ("earlier_receipt", NUMBER, False, "The earlier send's receipt, when it is known (with `earlier`): that issue is read by its number for the look, and once this send is made "
                                           "the kit closes it (as not planned, no comment) if it is the account's own proposal of `earlier`, open, and still waits to be sent again. "
                                           "Without it the kit closes the issue its look found for `earlier`, under the same conditions", None),
        ("earlier_time", TEXT, False, "When the earlier send was made (a time with its offset, like 2026-11-29T10:00:00Z or 2026-11-29T19:00:00+09:00): the kit looks among the "
                                      "issues made since the day before, in UTC; without it, among all of the account's. A look that cannot find out ends in the error "
                                      "outcome-unknown and nothing is sent: the person looks at the issues, or sends it again without `earlier`", TIME)]),
    "proposal": ("app", "A prepared proposal, as the kit saves it", [
        ("clone", TEXT, True, "The kit's copy of the city repository that holds the proposal's commit", None),
        ("branch", TEXT, True, "The branch of that copy whose one new commit is the proposal", None),
        ("base", TEXT, False, f"The commit of the city's main it builds on (default: {BASE})", None),
        ("tile", TEXT, False, "The data file or tile the proposal is about", None),
        ("building", TEXT, False, "The building the proposal is about", None),
        ("title", TEXT, True, "The proposal's title; it becomes the pull request's title", None),
        ("text", TEXT, True, "What the user proposes; it becomes the pull request's text. The reason is not in it: the kit adds it as the last section", None),
        ("reason", TEXT, True, "Why the user proposes it and what was checked; the kit writes it into the text as the section the city's checks read for a reason. Empty is refused", None)]),
    "status": ("app", "Ask how a submission stands", [
        ("op", TEXT, True, "The operation", ("status",)),
        ("id", TEXT, True, "Chosen by the application; the reply carries it", None),
        ("repository", TEXT, True, "The city repository, as owner/name", REPOSITORY),
        ("receipt", NUMBER, True, "The receipt a send returned", None)]),
    "progress": ("kit", "Where a send stands", [
        ("kind", TEXT, True, "The kind of reply", ("progress",)),
        ("id", TEXT, True, "The request's id", None),
        ("stage", TEXT, True, "One of the stages below", STAGES),
        ("receipt", NUMBER, False, "The receipt, as soon as the issue exists", None),
        ("seconds", NUMBER, False, "How long the kit waits, with the stage waiting", None),
        ("part", NUMBER, False, "The part just added, with the stage data", None),
        ("parts", NUMBER, False, "How many parts there are", None)]),
    "sent": ("kit", "A send is complete", [
        ("kind", TEXT, True, "The kind of reply", ("sent",)),
        ("id", TEXT, True, "The request's id", None),
        ("receipt", NUMBER, True, "The receipt: ask for the state with it", None),
        ("commit", TEXT, True, "The id of the commit that was sent", None),
        ("earlier_receipt", NUMBER, False, "With not_closed: the earlier issue that was left open (`earlier_receipt`, or the one the look found for `earlier`)", None),
        ("arrived", NUMBER, False, "The commit being sent had arrived already: this is its receipt (`commit` is that commit), and nothing was sent now", None),
        ("closed", NUMBER, False, "The earlier issue (`earlier_receipt`, or the one the look found for `earlier`) the kit closed because this send replaces it", None),
        ("not_closed", TEXT, False, "Why the earlier issue was not closed (it is missing, not the account's, not that send's, closed already, or not waiting to be sent again), in plain English; the send itself stands", None)]),
    "state": ("kit", "How a submission stands", [
        ("kind", TEXT, True, "The kind of reply", ("state",)),
        ("id", TEXT, True, "The request's id", None),
        ("receipt", NUMBER, True, "The receipt asked about", None),
        ("status", TEXT, True, "One of the states below", STATUSES),
        ("reason", TEXT, False, "With returned: the city's reason, in its words. With failed: the checks' result, as the run wrote it for people", None),
        ("pull_request", TEXT, False, "With public, merged, closed: the pull request's address", None),
        ("commit", TEXT, False, "Once the checks have answered: the id of the commit they judged, which is the commit that was sent", None),
        ("next", TEXT, False, "What comes next for this state, one of the names below: the application shows it and keeps no table of its own", NEXT)]),
    "error": ("kit", "A request failed", [
        ("kind", TEXT, True, "The kind of reply", ("error",)),
        ("id", TEXT, True, "The request's id (empty when the request had none)", None),
        ("code", TEXT, True, "One of the codes below; act on the code, not on the message", ERRORS),
        ("message", TEXT, True, "What happened, in plain English, to show or to log", None),
        ("receipt", NUMBER, False, "With outcome-unknown: the receipt, when the issue is known to exist", None),
        ("status", NUMBER, False, "With github: the HTTP status GitHub answered (401 and 403 mean the account is the step; none when GitHub was not reached)", None),
        ("size", NUMBER, False, "With refused, when the proposal is too large: the size of its bundle in bytes", None),
        ("limit", NUMBER, False, "With size: how many bytes of bundle a proposal with this text can carry", None)]),
}
REQUESTS = ("send", "status")


def check(kind: str, message) -> dict:
    """`message` as this definition knows it: the known fields only. ValueError, naming the
    field, when one is missing, of another type, or holds a fixed name that is not known."""
    if not isinstance(message, dict):
        raise ValueError(f"{kind}: not an object")
    out = {}
    for name, type_, required, meaning, names in MESSAGES[kind][2]:
        value = message.get(name)
        if value is None:
            if required:
                raise ValueError(f"{kind}: {name!r} is missing")
            continue
        if type_ in MESSAGES:
            value = check(type_, value)
        elif not isinstance(value, _TYPES[type_]) or isinstance(value, bool):
            raise ValueError(f"{kind}: {name!r} is not a {type_}")
        if isinstance(names, re.Pattern):
            if not names.fullmatch(value):
                raise ValueError(f"{kind}: {name!r} holds {value!r}, which is not what it must be ({meaning})")
        elif names is not None and value not in names:
            raise ValueError(f"{kind}: {name!r} holds {value!r}, which this version does not know")
        out[name] = value
    return out


def request(message) -> dict:
    """A request of an application, checked. ValueError for an operation that is not known."""
    op = message.get("op") if isinstance(message, dict) else None
    if op not in REQUESTS:
        raise ValueError(f"the operation {op!r} is not known (known: {', '.join(REQUESTS)})")
    return check(op, message)


def reply(kind: str, **fields) -> dict:
    """A reply of the kit, checked on its way out: the kit cannot say what is not defined."""
    return check(kind, {"kind": kind, **{name: value for name, value in fields.items() if value is not None}})


def tables() -> dict:
    """The tables of the documents, by name, each as (column heads, rows, a sentence before
    it): one for every message, and one for each list of fixed names."""
    out = {}
    for kind, (writer, what, fields) in MESSAGES.items():
        out[kind] = (("Field", "Type", "Required", "Meaning"),
                     [(f"`{name}`", type_, "yes" if required else "no", meaning + (f': `"{names[0]}"`' if isinstance(names, tuple) else ""))
                      for name, type_, required, meaning, names in fields], f"{what} (written by the {writer}).")
    for name, column, values in (("stages", "Stage", STAGES), ("next", "Next", NEXT), ("errors", "Code", ERRORS)):
        out[name] = ((column, "Meaning"), [(f"`{key}`", meaning) for key, meaning in values.items()])
    out["statuses"] = (("Status", "Next", "Meaning"), [(f"`{key}`", f"`{NEXT_OF[key]}`", meaning) for key, meaning in STATUSES.items()])
    return out
