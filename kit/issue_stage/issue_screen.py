# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Issue stage: the proposals as the screen of the city's staff shows them, and what that screen does.

One owner of both ways in (the hub's screen and the command line): the lists, one page a step (handover_screen.PAGES), one
proposal with what its commit brings and how the run on the issue stands, and the actions. It reads what
issue_intake.py read back and what issue_receiving.py found, hands them over as handover_screen.py lays
down, and calls the functions that write (issue_intake.publish, merge, return_proposal, close_unmerged).
Nothing here decides: the gate is the run on the issue, kept by issue_intake.

A sender's words are handed with what could move a cursor or turn the writing taken out
(issue_showing.shown); the screen puts them in as text, never as markup.
"""
from __future__ import annotations

import base64

from interfaces import handover_reply, handover_run, handover_screen as laid
from interfaces.handover_reply import words_digest
from issue_stage import issue_intake, issue_receiving
from issue_stage.issue_publishable import handed
from issue_stage.issue_showing import Refused, Said, findings, followed, shown

ROW, HEAD, CONTENT, SOURCES = tuple(laid.ROW), tuple(laid.HEAD), tuple(laid.CONTENT), tuple(laid.SOURCES)
KEPT = 4        # for how many proposals what was received is kept (`kept`): the screen asks for the parts one at a time
NOT_A_PROPOSAL = "issue #{number} is no proposal (kind: {kind}): it is for a person to look at on GitHub's page"
PUBLISHED = "published: once its check has passed, one of the city's staff takes it in (merge)"
NOT_YES = "an OK is given when every point is answered yes"
NO_NO = "a proposal is handed back for a point answered no: there is none"
ALREADY = "you have given your OK for this commit already: the others it waits for are not given yet"
NOT_SEEN = "your OK is for a commit whose content was not shown to you here: open the proposal again and look at it"
REWORDED = "; the proposal's title or text changed since {who} gave an OK: that OK does not count, it has to be given again"
CHANGED = "the proposal has changed since you looked at it: open it again and look at what it is now"
OWN = "a proposal is looked at and handed back by someone other than its proposer"
NOT_FOLLOWED = "issue #{number} is not one that a later send of its sender follows: it is not closed here"
UNKNOWN = "the action {action} is not known (known: {known})"
_MEDIA = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png"}


# What the record says of a proposal (ROW `progress`): of its published copy's check while one is open, else of the run on the issue.
_OF_CHECK = {issue_intake.PENDING: "running", issue_intake.PASSED: "passed", issue_intake.FAILED_CHECK: "to-fix"}
_OF_RUN = {handover_run.SUCCESS: "passed", handover_run.FAILURE: "to-fix", handover_run.ERROR: "did-not-finish"}


def row(got: dict, needed: int, state: "dict | None" = None, later: int = 0) -> dict:
    """A line of a list (ROW) for an issue as issue_intake read it back; `state` is `issue_intake.stuck` of its open published copy (None
    without one), `later` the number of the same sender's later issue for the same building (0: none)."""
    about = got["words"]["about"] or ("", "")
    outcome = got["result"]["outcome"] if got["result"] else ""
    looked = len(got["ok"].get(got["head"], []))
    progress = _OF_CHECK[state["check"]] if state else "did-not-finish" if got["state"] == "stalled" else _OF_RUN.get(outcome, "running")
    return handed(ROW, number=got["number"], title=shown(got["words"]["title"], line=True), author=got["author"], kind=got["kind"],
                  why=shown(got["why"] or "", line=True), tile=shown(about[0], line=True), gid=shown(about[1], line=True), run=outcome,
                  state=got["state"], progress=progress, open=not got["closed"], later=later, returned=bool(got["returned"]), over=bool(got["over"]),
                  crowded=got["crowded"], looked=looked, needed=needed, unfinished=0 < needed <= looked and not got["pulls"],
                  check=state["check"] if state else "", conflict=bool(state and state["conflict"]), mergeable=bool(state and state["mergeable"]))


def _needed(clone: str, reviewers) -> int:
    """How many OKs the city asks for: its declaration, else the intake's number."""
    return issue_receiving.declared(clone, reviewers) or issue_intake.NEEDED


def _copy(gh, repo: str, got: dict) -> "dict | None":
    """`issue_intake.stuck` of the issue's open published copy, None without one."""
    return issue_intake.stuck(gh, repo, got["pull"]["number"]) if got["pull"] and got["pull"]["state"] == issue_intake.OPEN else None


def _proposal(got: dict) -> bool:
    """Whether an issue is a proposal a page shows: one whose conversation was read (a crowded one is for a person on GitHub's page)."""
    return got["cargo"] is not None and got["kind"] == issue_intake.PROPOSAL and not got["crowded"]


def lists(gh, repo: str, clone: str, reviewers=None, pulls: list = (), cursor: "str | None" = None) -> dict:
    """The pages of the screen, one a step (laid.PAGES): {"person": [the rows of person 1 .. needed], "final", "maintenance", "record",
    "cursor", "open", "skipped"}. `pulls` are the repository's open pull requests as GitHub's REST list gives them (for the copies left
    open on a closed issue), `cursor` the record's page (None: its first). Every open issue is read for the steps; the record is one page
    (issue_intake.record). Nothing here decides: each proposal is placed by what the kit read of it."""
    skipped: list = []
    waiting, _cleanup, published = issue_intake.intake_list(gh, repo, closed=False, skipped=skipped)
    later = followed(waiting)
    needed = _needed(clone, reviewers)
    person, final, issues = [[] for _ in range(needed)], [], []
    aside = [got["number"] for got in waiting + published if not _proposal(got)]
    for got in sorted(filter(_proposal, waiting + published), key=lambda got: -got["number"]):
        state = _copy(gh, repo, got)
        issues.append((got, state))
        line = row(got, needed, state, later.get(got["number"], 0))
        if state and not got["returned"]:
            final.append(line)                         # every open copy: taken in once its check passed, closed when it conflicts or failed, else it waits
        elif not got["pulls"] and not got["returned"] and handover_run.passed(got["result"]) == got["head"]:
            person[min(line["looked"], needed - 1)].append(line)      # n-1 OKs given: person n; every OK given, no pull request: the last, unfinished
    page, after = issue_intake.record(gh, repo, cursor, skipped)
    aside += [got["number"] for got in page if got["cargo"] is not None and got["crowded"]]
    record = [row(got, needed, _copy(gh, repo, got), later.get(got["number"], 0)) for got in page if _proposal(got)]
    return {"person": person, "final": final, "maintenance": issue_intake.forsaken(gh, repo, list(pulls), issues), "record": record,
            "cursor": after, "open": len(issues), "skipped": sorted({*aside, *(number for number, _why in skipped)})}


def _image(path: str, after: bytes, before: "bytes | None", size: tuple) -> dict:
    text = lambda raw: base64.b64encode(raw).decode("ascii") if raw else ""      # noqa: E731
    return {"path": shown(path, line=True), "width": size[0], "height": size[1], "quality": size[2],
            "media": _MEDIA.get(path[path.rfind("."):].lower(), "application/octet-stream"), "before": text(before), "after": text(after)}


FATES = {"returned": "handed back to its proposer", "taken-in": "taken into the city's data", "closed": "closed"}


class Gone(Refused):
    """The issue is on no list any more: nobody has anything to decide on it. `fate` says what became of it (FATES); its code is
    "gone-" and the fate (handover_screen.SAID)."""

    def __init__(self, number: int, fate: str):
        super().__init__("gone-" + fate, "issue #{number} is {what}: there is nothing to decide on it", number=number, what=FATES[fate])
        self.fate = fate


def _fate(got: dict, state: "dict | None") -> str:
    """What became of a proposal that is on no step of the screen (a person's, the final one, the maintenance walk), "" when it is on one."""
    if got["pull"] and got["pull"]["state"] == issue_intake.MERGED:
        return "taken-in"
    if got["closed"]:
        return "closed"
    return "returned" if got["returned"] else ""


def _looked_at(gh, repo: str, number: int) -> tuple:
    """(the issue as issue_intake read it back, the state of its published copy or None), for a proposal that is on a list of the
    screen. ValueError for an issue that is no proposal, `Gone` for one that is on no list any more."""
    got = issue_intake.load(gh, repo, number)
    if got["cargo"] is None or got["kind"] != issue_intake.PROPOSAL:
        raise Refused("not-a-proposal", NOT_A_PROPOSAL, number=number, kind=got["kind"])
    state = _copy(gh, repo, got)
    if fate := _fate(got, state):
        raise Gone(number, fate)
    return got, state


def head(gh, repo: str, number: int) -> dict:
    """One proposal as GitHub alone says it (HEAD): its row, the words that become the pull request, how the run stands and what it
    wrote. No git is started and the commit is not looked at: what a person may decide without the content is shown from this
    (the run has not passed, one's own proposal, the OK given, how a published copy stands). ValueError and `Gone` as `_looked_at`."""
    got, state = _looked_at(gh, repo, number)
    return handed(HEAD, **{name: value for name, value in row(got, 0, state).items() if name in HEAD}, description=shown(got["words"]["text"]),
                  head=got["head"], oks=got["ok"].get(got["head"], []), pull=got["pull"],
                  result=shown(got["result"]["text"]) if got["result"] else "")


def _entry(gh, repo: str, clone: str, number: int, reviewers, kept: "dict | None") -> tuple:
    """(the issue, what was received of its commit: {"head", "report", "needed"}). `kept` is a dict the caller holds (and guards with
    one lock: the kit takes none) and puts nothing else into but its own keys: the bundle is received once for a commit and the entry is
    found there afterwards, by issue number AND commit id, so that a commit is never shown with what another commit brought; a new
    commit on the issue replaces the entry, and no more than KEPT proposals stay (`drop` takes an entry away when an action changes the
    proposal's state; `find` finds the entry of an issue, whatever its commit). Without `kept` the bundle is received for each call."""
    got, _state = _looked_at(gh, repo, number)
    entry = _received(clone, got, reviewers, kept)
    entry["words"] = words_digest(got["head"], got["words"]["title"], got["words"]["text"])      # what the person is shown now: an OK given from it is for these words
    return got, entry


def find(kept: dict, number: int) -> "dict | None":
    """The entry kept for an issue: what was received of the commit it was shown with last, None when there is none."""
    return next((entry for (n, _head), entry in kept.items() if n == number), None)


def drop(kept: "dict | None", number: int) -> None:
    """Take every entry of an issue away (its state changed)."""
    for key in [key for key in kept or {} if key[0] == number]:
        del kept[key]


def _received(clone: str, got: dict, reviewers, kept: "dict | None") -> dict:
    key = (got["number"], got["head"])
    entry = (kept or {}).get(key)
    if entry is None:
        entry = {"head": got["head"], "report": issue_receiving.report(clone, got), "needed": _needed(clone, reviewers)}
    if kept is not None:
        kept.pop(key, None)
        drop(kept, got["number"])                  # a new commit on the issue replaces what was kept of the old one
        kept[key] = entry                           # the last looked at is the newest
        for old in list(kept)[:-KEPT]:
            del kept[old]
    return entry


def content(gh, repo: str, clone: str, number: int, reviewers=None, kept: "dict | None" = None) -> dict:
    """What the commit of a proposal brings (CONTENT), received in `clone` (once for a commit, see `_entry`). The city's checks are not run
    here: the run on the issue is the one result. ValueError and `Gone` as `_looked_at`."""
    got, entry = _entry(gh, repo, clone, number, reviewers, kept)
    report, facts = entry["report"], entry["report"]["facts"]
    sizes = {path: (width, height, quality) for path, width, height, quality in report["images"]}
    return handed(CONTENT, head=entry["head"], needed=entry["needed"], boxes=[{"name": name, "text": handover_reply.BOXES[name], "reason": handover_reply.REASONS[name]}
                                                           for name in handover_reply.boxes(bool(report["images"]))],
                  message=shown(facts["message"]), rights=shown(report["rights"], line=True),
                  files=[{"status": file["status"], "path": shown(file["path"], line=True), "size": file["size"]} for file in facts["files"]],
                  changes=[{"path": shown(path, line=True), "places": [(shown(was), shown(now)) for was, now in places]} for path, places in report["texts"]],
                  images=[_image(path, raw, report["earlier"].get(path), sizes[path]) for path, raw in report["pictures"]],
                  alerts=[shown(alert, line=True) for alert in report["alerts"]], problems=[shown(text, line=True) for text in report["problems"]])


def sources(gh, repo: str, clone: str, number: int, reviewers=None, kept: "dict | None" = None) -> dict:
    """What a 3D view of the building is made of, and which building it is (SOURCES), from the same received commit as `content`."""
    got, entry = _entry(gh, repo, clone, number, reviewers, kept)
    report, about = entry["report"], got["words"]["about"] or ("", "")
    return handed(SOURCES, tile=shown(about[0], line=True), gid=shown(about[1], line=True), message=shown(report["facts"]["message"]), images=bool(report["images"]),
                  head=got["head"], base=report["base"], data=report["data"], pictures=dict(report["pictures"]))


def _names(logins: list) -> str:
    return ", ".join("@" + login for login in logins) or "nobody"


def _answered(gh, repo: str, clone: str, number: int, action: str, answers: dict, reviewers, kept, reviewed: str = "", more: "int | None" = None) -> list:
    """The screen's questions, one per point that applies (handover_reply.BOXES; what the commit brings is read here, not taken
    from the browser). An `ok` needs every one answered "yes" and is refused to one who gave it already; a `return` is for the
    points answered "no", and there must be one. Both are refused to the proposer. An OK is refused to one who gave it already only
    while others are still awaited: once as many OKs stand as are asked for (`more`: the publisher's own number) and no pull request was made, a
    publication that failed after the OK was written is completed by pressing again (`issue_intake.publish` adds no second line).
    Returns the reasons of a return."""
    got = issue_intake.load(gh, repo, number)
    if action == "ok" and reviewed != got["head"]:
        raise Refused("changed", CHANGED)                  # before anything is received: the commit that is there now is not the one looked at
    received = _received(clone, got, reviewers, kept)
    applicable = handover_reply.boxes(bool(received["report"]["images"]))
    me = gh.rest("GET", "/user")["login"]
    if me == got["author"] and action == "return":
        raise Refused("own-return", OWN)
    looked = got["ok"].get(got["head"], [])
    if action == "ok" and me in looked and len(looked) < max(received["needed"], more or 0):
        raise Refused("already", ALREADY)
    no = [name for name in applicable if answers.get(name) == "no"]
    if action == "ok" and any(answers.get(name) != "yes" for name in applicable):
        raise Refused("not-yes", NOT_YES)
    if action == "return" and not no:
        raise Refused("no-no", NO_NO)
    return no


def act(gh, repo: str, clone: str, number: int, action: str, *, reviewed: str = "", reasons: list = (), answers: "dict | None" = None,
        needed: "int | None" = None, checks=None, reviewers=None, kept: "dict | None" = None) -> dict:
    """Do one of laid.ACTIONS for an issue: {"text": what is said of it, "note": a line for its writer or None, "outcome": the action's name,
    or for an `ok` "published" (its pull request is made) or "more" (OKs are still missing), "said": the parts of the text and the note
    (handover_screen.SAID)}: a screen words them from `outcome` and `said`; `text` and `note` are the command line's. `checks`
    and `reviewers` are the entry's (issue_receiving.CHECKS, REVIEWERS); `needed` only for `ok`. `answers` is the screen's
    {point: "yes" | "no"} (`_answered`): a dict, empty when nothing is answered; None on the command line, which names the
    reasons itself. `kept` is what `content` keeps: an action that changes the proposal's state (the last OK, a merge, a return,
    a close) drops its entry. ValueError, or GitHubError, for what the kit refuses; `told` puts it in words."""
    if answers is not None and action == "ok" and kept is not None and (number, reviewed) not in kept:
        raise Refused("not-seen", NOT_SEEN)                 # an OK is for what was shown: the entry kept for this commit is what the screen handed out
    if answers is not None and action in ("ok", "return"):
        reasons = _answered(gh, repo, clone, number, action, answers, reviewers, kept, reviewed, needed)
    if action == "ok":
        seen = (kept or {}).get((number, reviewed), {}).get("words") if answers is not None else None      # the words this person was shown
        done = issue_intake.publish(gh, repo, number, reviewed, issue_receiving.gate(clone, checks, reviewers), needed, seen)
        if done["pull"] is None:
            changed = Said("reworded", REWORDED, who=_names(done["reworded"]), reworded=list(done["reworded"])) if done["reworded"] else None
            return _reply(Said.joined(Said("ok-more", "your OK is written; {n} of {needed} have looked: {names}", n=len(done["looked"]), needed=done["needed"],
                                           names=_names(done["looked"]), looked=list(done["looked"])), changed, sep=""), None, "more")
        drop(kept, number)
        return _reply(Said("published", "pull request #{pull} {url}: " + PUBLISHED, pull=done["pull"], url=done["url"] or ""), None, "published")
    if action == "dismiss":
        if number not in followed(issue_intake.intake_list(gh, repo, closed=False)[0]):
            raise Refused("not-followed", NOT_FOLLOWED, number=number)
        issue_intake.close_earlier(gh, repo, number)
        drop(kept, number)
        return _reply(Said("dismissed", "issue #{number} closed: a later send of its sender follows it", number=number), None, action)
    if action == "merge":
        done = issue_intake.merge(gh, repo, number, issue_receiving.declared(clone, reviewers))
        drop(kept, number)
        return _reply(Said("merged", "pull request #{pull} merged; the merge commit names those who looked: {names}", pull=done["pull"],
                           names=_names(done["looked"]), looked=list(done["looked"])), None, action)
    if action in ("return", "close"):
        note = issue_intake.return_proposal(gh, repo, number, list(reasons)) if action == "return" else issue_intake.close_unmerged(gh, repo, number)
        drop(kept, number)
        text = (Said("returned", "issue #{number} returned", number=number) if action == "return"
                else Said("closed", "issue #{number}: said that its pull request was closed without merging, and closed", number=number))
        return _reply(text, note, action)
    raise Refused("unknown-action", UNKNOWN, action=shown(action, line=True), known=", ".join(laid.ACTIONS))


def _reply(text: Said, note: "Said | None", outcome: str) -> dict:
    return {"text": str(text), "note": str(note) if note else None, "outcome": outcome, "said": text.parts + (note.parts if note else [])}


def told(exc: Exception) -> str:
    """What went wrong, in words that are safe to print or show: a sentence may quote a sender's file (a path, a part's
    kind) or what git said, and with a refusal by the city's checks, their findings come under it."""
    return "\n".join([shown(str(exc), line=True), *findings(getattr(exc, "checked", None), refusing=True)])
