# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Issue stage, the machine's part, the judging: may this commit stand in the city's
repository for ever?

That is the question asked before publication, by the machine here and by people in
issue_intake.py, with one more: is there anything its proposer has to put right while
they still can? Whether the change is wanted is not asked here. It is found out on the
pull request, which stays the last word with all of the city's checks.

A commit must be turned away before it is published when
  - it could not be taken back: an address, a name, a picture's camera data, a file
    that has no place in a data repository;
  - the publication itself would do harm: a pull request from a city branch runs the
    city's workflows with its secrets, so nothing but data may be in it;
  - it is not what the people looked at: exactly one new commit, by the account that
    sent it;
  - it could not be put right after publication: the proposer cannot change a published
    pull request, so what the city's checks find (when the city's entry hands them in,
    issue_receiving.CHECKS) is refused before it.
`judge` decides what a machine can decide. `alerts` says what only people can judge.

This module judges facts that are handed to it. It reads no repository and no network
(issue_receiving.py gathers the facts) and of this work interface 1, for what a piece
of wrapped base64 is, and interface 2, for what GitHub acts on in a commit's message
(a closing keyword and an @mention: handover_pull_request.py owns both).

The kinds of file a city accepts are known to the city's CI, which the
intake calls for it (one owner); here they are a copy.
"""
from __future__ import annotations

import re
import unicodedata

from interfaces.handover_issue import B64_PIECE
from interfaces.handover_pull_request import claims_a_look, closes_an_issue, mentions

DATA_SUFFIX = ".gml"            # besides images, the kind of file that is data
MAX_IMAGE = 30 * 2**20       # bytes; the editors refuse a larger image as well
MAX_DATA = 512 * 2**20       # bytes of one data file
# What a proposal is, in the whole: one building's change in one tile, and a few images (the texture editor: the data file and the atlas it
# made, the old one taken away). The observed tiles of the sample cities are up to 72 MB; a modified file is read in both its versions.
# So 1 GiB, twice the largest single data file (MAX_DATA), is a total no real proposal reaches, and 50 files are ten times the dozen
# a proposal comes to. Whoever asks git for the size of every file first (`excess`) reads nothing of a change that is above either.
MAX_FILES = 50
MAX_COMMIT = 256 * 2**10     # bytes of the commit object (its message is at most an issue's 65,536 characters in the editors' words, and a few lines of headers)
MAX_TOTAL = 2 * MAX_DATA     # bytes of the changed files together, each modified file in both its versions
NOREPLY = "@users.noreply.github.com"
_PLAIN_PATH = re.compile(r"[A-Za-z0-9._/ -]+")
_GIT_FOLDER = (".git", "git~1")      # what a clone takes for git's own folder, as git's checkout does (case and the dots and spaces that end a name on Windows)
UNREAD = "\ufffd"               # stands in a text where the bytes were not UTF-8 (git_client reads them so)
_PLAIN_NAME = re.compile(r"[^\x00-\x1f\x7f<>" + UNREAD + "]{1,60}")
# The lines a commit object begins with (its headers), as the editors' git writes them: these and no other, in this order.
PLAIN_HEADERS = ("tree", "parent", "author", "committer")
SIGNATURES = ("gpgsig", "gpgsig-sha256")


# ---- what the machine decides ---------------------------------------------------
# The four grounds for asking a thing before publication, and nothing else is asked here.
GROUNDS = {
    "back": "It could not be taken back after publication",
    "harm": "The publication itself would do harm",
    "looked": "What is published must be what people looked at",
    "fix": "It could not be put right after publication: the proposer cannot change a published pull request",
}
# Every refusal: its name, its ground, what is asked, and the sentence a person reads.
REFUSALS = {
    "bundle": ("looked", "The bundle is whole and builds on a commit of the city's main (asked of git, when the bundle is taken in)",
               "the proposal's data is damaged, or it builds on data that is not in the city's current data: send the proposal again from the editing tool after reloading it"),
    "named-commit": ("looked", "The bundle holds the commit the issue names (asked when the bundle is taken in)",
                     "the proposal's data is not whole: send the proposal again"),
    "commit-size": ("looked", f"The commit object is at most {MAX_COMMIT // 2**10} KiB (asked of git before it is read)",
                    "the proposal's commit is {size} bytes: more than a commit of a proposal is, at most " + str(MAX_COMMIT) + " bytes"),
    "one-commit": ("looked", "Exactly one new commit, on a commit of the city's main",
                   "not one new commit on a commit of the city's main"),
    "workflows": ("harm", "The city's workflows are the ones the commit was made on (an old base would bring old workflows back)",
                  "the city's workflows have changed since the proposal was made: it has to be sent again"),
    "data-only": ("harm", "Every changed file lies in a data folder and is `.gml` or an image (a workflow file would run with the city's secrets)",
                  "changes a file that is not data: {path!r}"),
    "plain-name": ("harm", "File names of plain characters", "a file name with unusual characters: {path!r}"),
    "same-name": ("looked", "No file name differs only in case or in Unicode form from another file of the change or of the city (a checkout on a computer that does not tell them apart would let one overwrite the other)",
                  "a file name that differs only in case or in form from another file of the city or of this proposal: {path!r}; on a computer that does not tell them apart one would overwrite the other"),
    "active-content": ("harm", "A data file names no web page namespace (XHTML, SVG) as a quoted value: the city's Pages site serves a tile as `application/gml+xml`, "
                               "a browser takes the elements of such a namespace in it as live, and a script could run on the city's own site",
                       "the data names a web page namespace (XHTML or SVG): a city's data is published as it is, so such content could act in a reader's browser; "
                       "take it out and send the proposal again: {path}"),
    "plain-file": ("harm", "Plain files: no link, nothing executable", "makes something that is not a plain file: {path}"),
    "size": ("harm", f"No image above {MAX_IMAGE // 2**20} MB, no data file above {MAX_DATA // 2**20} MB",
             "a file of {size} bytes is too large: {path}"),
    "many-files": ("harm", f"No more than {MAX_FILES} changed files (a proposal is one building's change and a few images)",
                   "changes more than " + str(MAX_FILES) + " files: a proposal is one building's change and a few images"),
    "total-size": ("harm", f"The changed files together are no more than {MAX_TOTAL // 2**20} MB (a modified file counts in both its versions)",
                   "the changed files are {size} bytes together: more than a proposal is, at most " + str(MAX_TOTAL) + " bytes"),
    "image-kind": ("back", "An image begins as its name says", "is not the kind of image its name says: {path}"),
    "image-extras": ("back", "An image carries nothing besides its picture (no Exif, XMP, comment, thumbnail, nothing after its end; "
                             "no part of another size than its format lays down, no part of a PNG whose CRC is not its own)",
                     "the image carries more than its picture ({extras}): {path}"),
    "image-readable": ("back", "An image can be read to its end", "an image with a structure that cannot be read: {path}"),
    "sender": ("back", "Author and committer are the noreply address of the account that sent the issue",
               "author or committer is not the noreply address of the account that sent the issue"),
    "names": ("back", "The author's and the committer's name are one short plain line",
              "the author's or committer's name is not one short plain line"),
    "co-author": ("back", "No co-author line in the message", "the message carries a co-author line"),
    "message-closes": ("harm", "The commit's message holds no closing keyword with an issue after it (the commit is taken unchanged, and GitHub closes that issue when the city merges it)",
                       "the reason or a value you entered holds a closing keyword with an issue after it (as in `fixes #12`): GitHub would close that issue when the proposal is taken in; take it out and send the proposal again"),
    "message-mention": ("harm", "The commit's message names no account with an @ (GitHub notifies it when the city merges the commit)",
                        "the reason or a value you entered names an account with an @: GitHub would send it a notification when the proposal is taken in; take the @ and the name out and send the proposal again"),
    "message-look": ("harm", "The commit's message holds no line that reads as someone's review (Reviewed-by, Signed-off-by, ...)",
                     "a line in the reason or a value you entered reads as someone's review (Reviewed-by, Signed-off-by, ...): take it out and send the proposal again"),
    "message-text": ("looked", "The commit's message is text that can be read (UTF-8)",
                     "the proposal's message is not text that can be read (UTF-8)"),
    "message-nul": ("back", "The commit's message holds no NUL byte (git and GitHub show a message up to the first one only)",
                    "the proposal's message holds a NUL byte: what follows it would not be shown"),
    "signature": ("back", "The commit carries no signature (people cannot judge what a signature holds)",
                  "the proposal carries a signature ({header})"),
    "other-header": ("back", "The commit object has no header besides tree, parent, author and committer, each as git writes it "
                             "(an `encoding` header is one besides them)",
                     "the proposal holds data besides the change itself, or in the wrong place: {header!r}"),
    "checks": ("fix", "The city's checks find nothing in the commit that its pull request would fail (asked when the city's entry "
                      "hands them in, of a commit the machine does not refuse already)",
               "the city's checks found something that has to be put right: {rows}"),
}


AT_RECEIVING = ("bundle", "named-commit", "commit-size", "checks")      # said by issue_receiving.py, which asks git and the city's checks


FACTS = ("one_new", "workflows", "headers", "author", "committer", "names", "message", "files", "held")
FILE = ("status", "mode", "path", "size", "before", "content", "image", "begins", "extras", "readable", "active")
ACTIVE = tuple(quote + uri + quote for uri in (b"http://www.w3.org/1999/xhtml", b"http://www.w3.org/2000/svg") for quote in (b'"', b"'"))


def handed(laid: tuple, /, **values) -> dict:
    """What a module is handed, with exactly the names laid down: ValueError for one too many or too few."""
    if set(values) != set(laid):
        raise ValueError(f"handed {sorted(set(values) ^ set(laid))} besides what is laid down")
    return values


def refusal(name: str, **what) -> str:
    """The sentence of a refusal."""
    return REFUSALS[name][2].format(**what)


def noreply(login: str, user_id) -> "str | None":
    """The noreply address of the account that sent the issue; None for an account without an id (an app, a deleted
    account), which has none."""
    return f"{user_id}+{login}{NOREPLY}" if type(user_id) is int and login else None


def plain_path(path: str) -> bool:
    """Whether a path is made of plain names: the plain characters, and in every component (between the slashes) something besides
    dots and spaces (so no empty component, no leading slash, no `.` and no `..`: a tree may hold them, a checkout will not) that
    is not git's own folder (`.git`, in any case). Decided here, whatever the city's checks say."""
    names = [part.rstrip(". ") for part in path.split("/")]
    return bool(_PLAIN_PATH.fullmatch(path)) and all(name and name.lower() not in _GIT_FOLDER for name in names)


def names_active_content(content: bytes) -> bool:
    """Whether a data file names the XHTML or the SVG namespace as a quoted value (either quote): a byte search of the bytes in hand, no
    XML parsing (a tile is up to MAX_DATA bytes). A DOCTYPE, with which an entity could write the name, is refused when data is read."""
    return any(name in content for name in ACTIVE)


def folded(path: str) -> str:
    """A path as a disk that does not tell case and Unicode form apart reads it (macOS, Windows): one name for what such a disk makes one file."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", path).casefold())


def excess(files: list) -> list:
    """The refusals (sentences) for a change that is more than a proposal can be: more than MAX_FILES files, or files that
    together (`size`, and `before` for the earlier version of a modified file) are more than MAX_TOTAL. Decided of the sizes
    that git states, so before any content is read; whoever reads content asks this first and reads nothing when it says."""
    total = sum(file["size"] + file["before"] for file in files)
    return ([refusal("many-files")] * (len(files) > MAX_FILES) + [refusal("total-size", size=total)] * (total > MAX_TOTAL))


def judge(facts: dict, dirs: list, login: str, user_id) -> list:
    """Everything for which a received commit must not be published, as short sentences
    (those of REFUSALS); [] when it may. No git here. `facts` holds FACTS ("one_new": exactly
    one commit that the city's main does not have, on one that it has; "workflows": the
    same there as on main now; "headers": the names of the commit object's headers, in
    their order; addresses, names, message; "held": every path of the parent's tree, one listing) and "files", each with FILE
    ("content": git holds a file's content for it, which it does not for a link to another
    repository; "image": by its name; "begins": as its name says; "extras": besides its
    picture; "readable": to its end; "size", "before": the bytes of the file and of its earlier version,
    which `excess` adds up). `dirs` are the city's data folders; `login` and
    `user_id` are those of the account that sent the issue; an account without an id (an
    app, a deleted account) has no noreply address, so its commit does not pass."""
    problems, expected = excess(facts["files"]), noreply(login, user_id)
    # one map of what a checkout would hold: the parent's paths less those the change takes away, and the paths it brings
    taken = {file["path"] for file in facts["files"] if file["status"] == "D"}
    names: dict = {}
    for path in [*(path for path in facts["held"] if path not in taken), *(file["path"] for file in facts["files"] if file["status"] != "D")]:
        names.setdefault(folded(path), set()).add(path)
    if not facts["one_new"]:
        problems.append(refusal("one-commit"))
    elif not facts["workflows"]:
        problems.append(refusal("workflows"))
    for file in facts["files"]:
        path, image = file["path"], file["image"]
        if not any(path.startswith(d) for d in dirs) or not (image or path.lower().endswith(DATA_SUFFIX)):
            problems.append(refusal("data-only", path=path))
        elif file["status"] == "D":
            continue                                  # taking a file away exposes nothing: no refusal, `alerts` says it to people
        elif not plain_path(path):
            problems.append(refusal("plain-name", path=path))
        elif names[folded(path)] != {path}:
            problems.append(refusal("same-name", path=path))
        elif file["mode"] != "100644" or not file["content"]:
            problems.append(refusal("plain-file", path=path))
        elif file["size"] > (MAX_IMAGE if image else MAX_DATA):
            problems.append(refusal("size", size=file["size"], path=path))
        elif file["active"]:
            problems.append(refusal("active-content", path=path))
        elif image and not file["begins"]:
            problems.append(refusal("image-kind", path=path))
        elif image and file["extras"]:
            problems.append(refusal("image-extras", extras=", ".join(file["extras"]), path=path))
        elif image and not file["readable"]:
            problems.append(refusal("image-readable", path=path))
    if facts["author"] != expected or facts["committer"] != expected:
        problems.append(refusal("sender"))
    if not all(_PLAIN_NAME.fullmatch(name) for name in facts["names"]):
        problems.append(refusal("names"))
    if re.search(r"(?im)^co-authored-by:", facts["message"]):
        problems.append(refusal("co-author"))
    if closes_an_issue(facts["message"]):
        problems.append(refusal("message-closes"))
    if mentions(facts["message"]):
        problems.append(refusal("message-mention"))
    if claims_a_look(facts["message"]):
        problems.append(refusal("message-look"))
    if UNREAD in facts["message"]:
        problems.append(refusal("message-text"))
    if "\0" in facts["message"]:
        problems.append(refusal("message-nul"))
    plain, at = [name for name in facts["headers"] if name not in SIGNATURES], 0
    problems += [refusal("signature", header=name) for name in dict.fromkeys(facts["headers"]) if name in SIGNATURES]
    for name in plain:              # tree, then any parents, then author, then committer: each of the others once
        while at < len(PLAIN_HEADERS) and PLAIN_HEADERS[at] != name:
            at += 1
        if at == len(PLAIN_HEADERS):
            problems.append(refusal("other-header", header=name))
            break
        at += name != "parent"
    return problems


# ---- what is said to people ------------------------------------------------------
_LOCAL, _DOMAIN = re.compile(r"[\w.+-]"), re.compile(r"[\w-]+\.[\w.-]+")


def _address(text: str, own: "str | None" = None) -> "str | None":
    """The first e-mail address in a text: what the pattern [\\w.+-]+@[\\w-]+\\.[\\w.-]+ finds first,
    passing over `own` (the sender's own noreply address, a full stop after it included).
    Looked for from each "@": the pattern by itself tries every start in a long run of
    letters again, and a long data file would take minutes."""
    at = text.find("@")
    while at >= 0:
        start, domain = at, _DOMAIN.match(text, at + 1)
        while domain and start and _LOCAL.match(text[start - 1]):
            start -= 1
        if start < at and text[start:domain.end()].rstrip(".") != own:
            return text[start:domain.end()]
        at = text.find("@", at + 1)
    return None


def _first(pattern: str):
    found = re.compile(pattern).search
    return lambda text, _own=None: (found(text) or [None])[0]


_HINTS = (("an e-mail address", _address), ("a web address", _first(r"(?i)https?://")),
          ("a telephone number, as it seems", _first(r"(?<!\d)\+?\d{2,4}[- ]\d{2,4}[- ]\d{3,4}(?!\d)")))
LONG = 500       # characters of changed text or of a commit message from which a person is asked to read all of it
LARGE = 1024     # pixels on the long side from which a person or a plate can be made out
# Characters of base64 in one run from which changed data is pointed at. The same number as interface 1 uses for image
# data in an issue, on purpose, and owned here all the same: the judge reads no other file of this work.
BASE64_RUN = 1000
_BASE64 = re.compile(rf"[A-Za-z0-9+/]{{{B64_PIECE},}}(?:=*\s+[A-Za-z0-9+/]{{{B64_PIECE},}})*")      # wrapped into lines, one run; prose is not: its words are short
_IS_LONG, _NOT_TEXT, _BASE64_RUN = "is long", "holds bytes that are not text", "holds a long run of base64"


# Every alert: the words it begins with or holds, and what a person is asked to do.
ALERTS = {
    "holds an e-mail address": "An address in the proposer's words or in changed data: does it name a person?",
    "holds a web address": "A link: where does it lead, and may it stand in the data?",
    "holds a telephone number, as it seems": "Digits in the shape of a telephone number",
    _IS_LONG: f"A change or a commit message of more than {LONG} characters: read all of it, in the file that is written out",
    _NOT_TEXT: "Changed data that could not be read as UTF-8 (U+FFFD stands in their place): it may be binary content; open the file itself",
    _BASE64_RUN: f"{BASE64_RUN} characters or more of base64 in changed data: a file may be packed in it, which cannot be looked at here",
    "a large image": f"An image of {LARGE} pixels or more on its long side: a person or a plate can be made out; look at it enlarged",
    "removes": "A file the commit takes away: is it meant to go? For an image, the result of the checks says whether anything still refers to it",
}


# Where a text of the proposer stands: the kind decides what is asked of it, the words are for people.
WHERE = {"description": "the description", "title": "the title", "message": "the commit message",
         "author": "the author's name", "committer": "the committer's name", "change": "the change of {path}"}


def alerts(texts: list, images: list, login: str = "", user_id=None, removed=()) -> list:
    """What a machine cannot decide, said to the people who look. `texts` is [(kind of
    WHERE, text, path for a change)] of what the proposer wrote; `images` is [(path,
    width, height)] of the added images; `login` and `user_id` are those of the account
    that sent the issue, whose own noreply address is no address to point at; `removed`
    are the paths of the files the commit takes away (it does not refuse them: whether an image is
    still referred to is the city's checks' finding, in the result of the run)."""
    out, own = [], noreply(login, user_id)
    for kind, text, *path in texts:
        where = WHERE[kind].format(path="".join(path))
        for name, first in _HINTS:
            found = first(text, own)
            if found:
                out.append(f"{where} holds {name}: {found[:60]!r}")
        if kind in ("change", "message") and len(text) > LONG:
            out.append(f"{where} {_IS_LONG} ({len(text)} characters): read all of it")
        if kind == "change" and UNREAD in text:
            out.append(f"{where} {_NOT_TEXT} ({text.count(UNREAD)} places)")
        if kind == "change":
            longest = max((len("".join(run.group(0).split())) for run in _BASE64.finditer(text)
                           if run.end() - run.start() >= BASE64_RUN), default=0)
            if longest >= BASE64_RUN:
                out.append(f"{where} {_BASE64_RUN} ({longest} characters)")
    for path, width, height in images:
        if max(width, height) >= LARGE:
            out.append(f"a large image ({width} x {height} pixels), look at it enlarged: {path}")
    return out + [f"removes {path}" for path in removed]


def tables() -> dict:
    """The tables of the documents, by name, each as (column heads, rows)."""
    said = lambda sentence: sentence.format(path="<file>", size="<n>", extras="<what>", header="<header>", rows="<rows>")     # noqa: E731
    return {"refusals": (("Name", "Asked before publication", "Because", "Said when refused"),
                         [(f"`{name}`", asked, GROUNDS[ground], said(sentence)) for name, (ground, asked, sentence) in REFUSALS.items()]),
            "alerts": (("An alert that ...", "Asks a person"), list(ALERTS.items()))}
