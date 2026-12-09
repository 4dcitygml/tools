# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Handover 1: what a sender hands to the city. A proposal carried in an issue.

Written by the sender (build), read by the city's intake (parse); the repository's
workflow and the sender share what "in sight" means (has_image_data, rewritten).
This file is the whole agreement between them: no network, no git, standard library
only. Nothing here knows what happens once a proposal is published; that is handover
2 (handover_pull_request.py).

A proposal is the proposer's own commit, carried as a git bundle (git's standard
file for handing commits over without a connection):

    issue body   <text for people: what the pull request's body will be>
                 <!-- proposal v1 -->
                 ```json
                 {"encoding": "base64", "about": {"tile", "gid", ...},
                  "head": <commit id>, "sha256": <of the bundle>, "parts": <count>}
                 ```
                 <!-- data 1 -->  the bundle as text, in a code fence
    comments     further data blocks, as many as needed

The JSON holds nothing that someone else already holds: the format's version is in
the mark, the size follows from the SHA-256, and what kind of change it is the pull
request's checks find out.

The version of the rights text the proposer agreed to is not written here: it is a trailer
of the proposer's own commit (RIGHTS_TRAILER), written by the application that makes the
commit, and lasts in git with it. The sender refuses a commit without it; whoever shows
it reads it from the commit.

Compatibility (the contract's rule: an addition is not breaking, a reader does not
pass what it does not know): the mark names the version of this layout, `encoding`
names how the bundle became text (a later one may compress or encrypt as well). A
reader takes only what it knows; anything else makes the proposal unreadable for
it, never misread. Marks, fence and part numbers do not depend on the encoding, so
an older workflow still recognises a proposal in an encoding added later. A sender
uses `base64` unless the city says it reads more.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re

FORMAT = 1
ENCODINGS = {     # name -> (bytes to text, text to bytes); the text holds no backtick and no whitespace
    "base64": (lambda raw: base64.b64encode(raw).decode("ascii"),
               lambda text: base64.b64decode(text, validate=True)),
}
DEFAULT_ENCODING = "base64"
MARK = f"<!-- proposal v{FORMAT} -->"
MARK_RE = re.compile(r"<!-- proposal v(\d+) -->")
DATA_MARK = "<!-- data "
# One block: its number (more digits are no part of anything), one fence, the chunk (whitespace around it comes with it: the reader
# takes all whitespace out), one fence. Every part either has one way to match or ends at a character that cannot match: the reading
# is linear in the text's length (two adjacent `\s*` around a lazy `[^`]*?` took cubic time on a block that is never closed).
DATA_RE = re.compile(r"<!-- data (\d{1,9}) -->\s*```([^`]*)```")
_COMMIT = re.compile(r"[0-9a-f]{40}")

TEXT_LIMIT = 65536      # GitHub: characters in one issue body or comment
BUDGET = 65000          # what build() fills: the head in UTF-8 bytes (never fewer than characters), a chunk in characters
MIN_CHUNK = 1000        # no data block shorter than this, unless it is the last
BLOCK_OVERHEAD = 64     # marker line and fence around one chunk, generous
MAX_TEXTS = 10          # each text after the body is a comment, and a mail to all who watch (maintainer, 2026-11-28: about 470 KB)

PLACEHOLDER = "received (pending review)"

B64_PIECE = 20         # characters from which a word is base64, and wrapped lines of it are joined into one run
_B64_RUN = re.compile(r"[A-Za-z0-9+/=]+")
_B64_TOKEN = re.compile(rf"[A-Za-z0-9+/=]{{{B64_PIECE},}}")
_HOSTED = ("user-attachments/", "user-images.githubusercontent.com", "data:image/", "<img")


# ---- what is in sight ---------------------------------------------------------
def has_image_data(text: str) -> bool:
    """Whether a body or comment holds image data: a data block of this format, an
    attachment, an embedded image, or base64 of 1000 characters or more. Base64
    wrapped into lines counts (the lines are joined); prose does not, because its
    words are short."""
    text = text or ""
    low = text.lower()
    if DATA_MARK in text or _embeds(text) or any(mark in low for mark in _HOSTED):
        return True
    return any(len(run) >= 1000 for run in base64_runs(text))


def _embeds(text: str) -> bool:
    """Whether a text holds an embedded image, `![alt](`. Looked for with `find`: the first `]` after a `![` decides, and the
    next `![` that can be one comes after it, so every character is read once (a pattern would read to the end for each `![`)."""
    at = text.find("![")
    while at >= 0:
        end = text.find("]", at + 2)
        if end < 0:
            return False
        if text.startswith("(", end + 1):
            return True
        at = text.find("![", end + 1)
    return False


def base64_runs(text: str):
    """Stretches of base64 in a text, with the line breaks inside them taken out:
    neighbouring words that are base64 of B64_PIECE characters or more are one stretch."""
    run = ""
    for token in (text or "").split():
        if _B64_TOKEN.fullmatch(token):
            run += token
            continue
        if run:
            yield run
        run = ""
        inner = next((one.group(0) for one in _B64_RUN.finditer(token) if one.end() - one.start() >= 1000), None)   # glued to other characters, as in "(AAAA...)"
        if inner:
            yield inner
    if run:
        yield run


def human_part(body: str) -> str:
    """The text for people: what stands before the mark."""
    mark = MARK_RE.search(body or "")
    return (body[:mark.start()] if mark else body or "").rstrip() + "\n"


def rewritten(text: str) -> str:
    """What stands in a body or comment once its data is out of sight: a proposal keeps
    its text for people, anything else that holds image data goes entirely. The sender
    writes this right after the data; the workflow does the same for what is still in sight."""
    kept = human_part(text) if MARK_RE.search(text or "") else ""
    return PLACEHOLDER if not kept.strip() or has_image_data(kept) else kept + "\n" + PLACEHOLDER


def own_version(versions: list, body: "str | None", author: str) -> str:
    """A text (an issue's, a comment's) in its author's own version: the latest version in which `author` wrote a proposal or image
    data (the version that took the data out of sight again is not it), else the author's latest. `versions` are the text's edits as
    GitHub lists them, the newest first, each {"diff", "editor": {"login"}}; one by any other editor, or by none that can be named (a
    deleted account), is passed over. The text as it stands (`body`) when it was never edited or no version is the author's."""
    own = [v["diff"] for v in versions if (v.get("editor") or {}).get("login") == author and v.get("diff") is not None] or [body or ""]
    return next((text for text in own if MARK_RE.search(text) or has_image_data(text)), own[0])


# ---- the names of this layout, with what they mean (the documents' tables are written from here) ----
ENTRIES = {
    "encoding": "How the bundle became text. Today `base64`; a later name is an addition",
    "about": "What the proposal says it is about (`tile`, `gid`; both empty when it does not say); used to show the proposals for one building together",
    "head": "The id of the commit the bundle holds",
    "sha256": "Of the bundle's bytes",
    "parts": "How many data blocks there are",
}
PROPOSAL, INCOMPLETE, MISMATCH, UNKNOWN_FORMAT, OFF_FORMAT, TEXT = "proposal", "incomplete", "mismatch", "unknown-format", "off-format", "text"
KINDS = {
    PROPOSAL: "Mark, JSON and every data block are there, and the SHA-256 matches. Shown, checked, can be published",
    INCOMPLETE: "Parts are missing: a send that stopped half way. On no list of the city's tools while it is open; closed without having been taken up, it is on the clean-up list until an admin deletes it",
    MISMATCH: "The data is not what the proposal declares. Listed, not published",
    UNKNOWN_FORMAT: "The mark is there, but this reader does not know its version, content or encoding. Listed with the reason, never decoded by guess",
    OFF_FORMAT: "No mark, but image data: posted without the tool. For a person; taken up by hand if of use",
    TEXT: "No mark and no image data: an ordinary issue. Left alone, not listed",
}
ABOUT = ("tile", "gid")      # the names inside `about`: the data file or tile, and the building


# The proposer's words: what goes with a proposal's commit from the application to the pull request, as one set.
# "title" and "text" become the pull request's title and text, "reason" is why the proposer proposes it and what was
# checked: the kit writes it into the text as the one section the city's checks read for a reason (laid_out), "about"
# is (tile, building) or None when the proposal does not say. The version of the rights text agreed to is no word of
# the proposer's: it stands in the proposer's own commit, as the trailer RIGHTS_TRAILER.
WORDS = ("title", "text", "reason", "about")
RIGHTS_TRAILER = "Rights-Text"      # the trailer of the proposer's commit that names the version agreed (scripts/building_identity.py is its owner; a test keeps the two equal)
NO_RIGHTS = f"the proposal's commit has no `{RIGHTS_TRAILER}:` trailer: the application that makes the commit writes there the version of the rights text the user agreed to"
# The reason section's anchor is written here and read by the city's checks (scripts/pr_markers.SECTION_REASON, its owner;
# a test keeps the two equal, since the kit reads nothing of the tools). Its heading is only for people: any words will do.
REASON_ANCHOR = "<!--sec:reason-->"
REASON_HEADING = "Reason and supporting evidence"
NO_REASON = "a proposal needs its reason: hand it over as `reason`"
REASON_IN_TEXT = "the reason has a field of its own: take the section under {anchor} out of `text` and hand it over as `reason`"


def words(title: str, text: str, reason: str, about: "tuple | None" = None) -> dict:
    """The proposer's words, as they are handed on."""
    return dict(zip(WORDS, (title, text, reason, about if about and any(about) else None)))


def words_of(title: str, body: str, meta: "dict | None") -> dict:
    """The proposer's words read back from an issue: its title, its body and, for a proposal, its JSON. The reason
    is not told apart there: it is a section of the text (an older proposal has its own in the same place)."""
    named = tuple(str(meta["about"].get(name) or "") for name in ABOUT) if meta else None
    return words(title, human_part(body), "", named)


def laid_out(said: dict) -> str:
    """The text for people of a proposal: the application's text, then the reason as the section the city's checks
    read, the one writer of it. ValueError, with a sentence that names the field, for a text that holds the anchor
    itself (the reason has its field) and for an empty reason."""
    text, reason = said["text"], (said["reason"] or "").strip()
    if REASON_ANCHOR in text:
        raise ValueError(REASON_IN_TEXT.format(anchor=REASON_ANCHOR))
    if not reason:
        raise ValueError(NO_REASON)
    return text.rstrip("\n") + f"\n\n## {REASON_HEADING} {REASON_ANCHOR}\n\n{reason}\n"


STUB = "data part {part}/{parts} (to follow)"
_STUB_RE = re.compile(r"data part \d+/\d+ \(to follow\)")


def is_stub(text: str) -> bool:
    """Whether a comment still waits for its data: the send has not finished."""
    return bool(_STUB_RE.fullmatch((text or "").strip()))


def tables() -> dict:
    """The tables of the documents, by name, each as (column heads, rows)."""
    rows = lambda head, values: ((head, "Meaning"), [(f"`{k}`", v) for k, v in values.items()])   # noqa: E731
    limits = [("Characters in one body or comment (GitHub)", TEXT_LIMIT), ("Characters this layout fills", BUDGET),
              ("Texts of one proposal at most (body and comments)", MAX_TEXTS),
              ("What stands on the page once the data is out of sight", f"`{PLACEHOLDER}`"),
              ("The mark of a proposal", f"`{MARK}`"), ("The mark of data block i", f"`{DATA_MARK}i -->`")]
    return {"entries": rows("JSON entry", ENTRIES), "kinds": rows("Kind", KINDS),
            "limits": (("Fixed thing", "Value"), limits)}


# ---- the sender's side ------------------------------------------------------
def _opening(human: str) -> str:
    """The text for people and the mark: all there is until the data goes in."""
    return human.rstrip("\n") + "\n\n" + MARK + "\n"


def bundle_room(head: int) -> int:
    """Bytes of bundle a proposal carries at most (MAX_TEXTS texts) when the issue body's head (the
    text for people, the mark and the JSON) takes `head` bytes: the one owner of that limit."""
    in_body = BUDGET - head - BLOCK_OVERHEAD
    return ((in_body if in_body >= MIN_CHUNK else 0) + (MAX_TEXTS - 1) * (BUDGET - BLOCK_OVERHEAD)) // 4 * 3   # base64: four characters for three bytes


class TooLarge(ValueError):
    """A proposal that needs more than MAX_TEXTS texts, refused before anything is written:
    `size` is its bundle's size, `limit` how much bundle fits with its description, in bytes."""

    def __init__(self, texts: int, size: int, limit: int):
        super().__init__(f"too large to send: its bundle of {size} bytes needs {texts} texts, and a proposal is at most "
                         f"{MAX_TEXTS} ({limit} bytes with this description)")
        self.size, self.limit = size, limit


def build(said: dict, cargo: bytes, head: str, encoding: str = DEFAULT_ENCODING) -> dict:
    """Lay a proposal out as texts: texts[0] is the issue body, the rest are comments.

    `cargo` is the git bundle of the proposal's commit and `head` that commit's id (the
    intake has git confirm that the bundle holds it); `said` are the proposer's words
    (WORDS; the title is the issue's own title and is not laid out here; a text that holds
    one of this layout's marks is refused). Returns {"first",
    "stubs", "texts", "meta"}: create the issue with `first` and one comment per stub,
    wait, then put the texts in."""
    if not cargo or not _COMMIT.fullmatch(head or ""):
        raise ValueError("nothing to send: a bundle and its commit id are needed")
    human = laid_out(said)
    if MARK_RE.search(human) or DATA_MARK in human:
        # the reader takes the first mark for the proposal's own, and a data mark takes the whole text out of sight
        raise ValueError(f"the description holds a mark of this layout ('{MARK}' or '{DATA_MARK}i -->'): "
                         "it would be read as the proposal itself; take it out")
    meta = {"encoding": encoding, "about": dict(zip(ABOUT, said["about"] or ("", ""))), "head": head,
            "sha256": hashlib.sha256(cargo).hexdigest(), "parts": MAX_TEXTS}
    head_of = lambda: _opening(human) + "```json\n" + json.dumps(meta, ensure_ascii=False, indent=1) + "\n```\n"   # noqa: E731
    text = ENCODINGS[encoding][0](cargo)

    # The body also holds the text for people and the JSON: the first chunk takes what is left.
    head = len(head_of().encode("utf-8"))    # parts are at their widest here
    room = BUDGET - head
    if room < 0:
        raise ValueError("the description does not fit one issue body")
    texts, pos = [[]], 0
    while pos < len(text):
        fit = room - BLOCK_OVERHEAD
        if fit < min(MIN_CHUNK, len(text) - pos):
            texts.append([])
            room = BUDGET
            continue
        texts[-1].append(text[pos:pos + fit])
        pos += fit
        room -= fit + BLOCK_OVERHEAD
    if len(texts) > MAX_TEXTS:
        raise TooLarge(len(texts), len(cargo), bundle_room(head))
    chunks = [chunk for part in texts for chunk in part]
    meta["parts"] = len(chunks)
    numbered = iter(enumerate(chunks, start=1))
    laid = [(head_of() if at == 0 else "") + "\n".join(f"{DATA_MARK}{next(numbered)[0]} -->\n```\n{chunk}\n```\n" for chunk in part)
            for at, part in enumerate(texts)]
    # The mark alone goes into the first text: a send that stops before the data is in
    # is then still known to the intake (as incomplete), and the mail shows nothing of it.
    return {"first": _opening(human), "texts": laid, "meta": meta,
            "stubs": [STUB.format(part=i, parts=len(laid)) for i in range(2, len(laid) + 1)]}


# ---- the intake's side ------------------------------------------------------
def parse(texts: list) -> dict:
    """Read a proposal back from its texts (body first). Returns {"kind", "why",
    "meta", "cargo"}; `cargo` is the bundle's bytes, set only for the kind "proposal" and
    None for every other (by that, whoever is handed the result knows a proposal).

    proposal        every part there and the SHA-256 matches (whether the bytes are a
                    bundle that holds the named commit is for git to say)
    incomplete      parts missing (a send that stopped half way)
    mismatch        the data is not what the proposal declares
    unknown-format  the mark is there, but this reader cannot read it; `why` says what
                    it does not know ("version", "content", "encoding"): written by a
                    newer tool, or damaged
    off-format      no mark, but image data (posted without the tool)
    text            no mark and no image data: not a matter for the intake
    """
    body = texts[0] if texts else ""
    out = {"kind": UNKNOWN_FORMAT, "why": "", "meta": None, "cargo": None}
    mark = MARK_RE.search(body)
    if not mark:
        out["kind"] = OFF_FORMAT if any(has_image_data(t) for t in texts) else TEXT
        return out
    start = body.find("{", mark.end())
    if len(mark.group(1)) > 9 or int(mark.group(1)) != FORMAT:        # more digits than any version, and more than Python converts
        out["why"] = "version"
        return out
    if start < 0:
        out["kind"] = INCOMPLETE     # created, and the data never came
        return out
    try:
        meta, used = json.JSONDecoder().raw_decode(body[start:])
        shaped = (isinstance(meta["about"], dict) and isinstance(meta["sha256"], str) and bool(_COMMIT.fullmatch(meta["head"]))
                  and type(meta["parts"]) is int and 1 <= meta["parts"] <= MAX_TEXTS and isinstance(meta["encoding"], str))
    except (ValueError, KeyError, TypeError, RecursionError):         # RecursionError: nested deeper than the reader goes
        shaped = False
    if not shaped:
        out["why"] = "content"
        return out
    out["meta"] = meta
    if meta["encoding"] not in ENCODINGS:
        out["why"] = "encoding"
        return out
    got = {}
    for text in [body[start + used:], *texts[1:]]:
        for number, chunk in DATA_RE.findall(text):
            got.setdefault(int(number), re.sub(r"\s+", "", chunk))
    chunks = [got.get(number) for number in range(1, meta["parts"] + 1)]
    if None in chunks:
        out["kind"] = INCOMPLETE
        return out
    try:
        raw = ENCODINGS[meta["encoding"]][1]("".join(chunks))
    except (binascii.Error, ValueError):
        raw = b""
    if hashlib.sha256(raw).hexdigest() != meta["sha256"]:
        out["kind"] = MISMATCH
        return out
    out.update(kind=PROPOSAL, cargo=raw)
    return out
