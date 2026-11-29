# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Issue stage, the machine's part, the receiving: take a proposal's bundle in with git
and gather the facts about its commit.

Nothing a sender writes is trusted: the ref name (the branch is named by whoever
publishes), the number of commits, the paths, the addresses, the names, the message.

A received bundle never enters the intake's clone. It is fetched into a throwaway
repository that borrows the clone's objects, and that repository is removed after
the look or the push. What a bundle is (its head, what it needs, whether it is whole)
is asked of git.

Everything a proposal brings that is new is gathered here, in one place, so that it
goes to the machine's judgement or before people and nothing goes neither (the lines
marked NEW in `inspect`): the content of every file its commit adds or changes, the
commit object as git holds it (every header, the names, addresses and dates of author
and committer, the message), and the words of the issue that are copied for the proposer
(description, title). The judging itself is issue_publishable.py. When the city's entry
hands in the city's checks (CHECKS), they judge the commit as well, its files written from
git's objects into a folder for the time it takes.

The city's declaration (4dcitygml.json on its main) is read here, in one place
(`declaration`): which folders hold data, and how many of the city's people look. The
second is read by the declaration's reader in the tools, which the entry hands in
(REVIEWERS): the kit takes the text from git and the number from that reader.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import tempfile

from interfaces.handover_pull_request import BASE
from shared import image_head
from interfaces.handover_issue import RIGHTS_TRAILER
from shared.git_client import GitFault, blob, changes, commit, git, materialise, measure, trailer
from issue_stage.issue_publishable import FACTS, FILE, MAX_COMMIT, MAX_DATA, MAX_FILES, MAX_IMAGE, alerts, excess, handed, judge, names_active_content, refusal

RECEIVED = "refs/intake/proposal"
# What `inspect` finds in a received commit ("stored": [(path, whether it is an image, object id, the earlier version's object id or
# None)], where git holds the images and the CityGML files that `report` reads: nothing when the change is more than a proposal is,
# `excess`), and what `report` hands to whoever shows it: the same with the images read out ("pictures": [(path, bytes)]).
# "earlier" is {path: bytes} of the same images as the commit's parent had them, for a path that was changed in place.
# "data" is [(path, before, after)] of every CityGML file the commit adds (before None) or changes, whole: what a 3D view is made of.
# Every file is read by the object id that git gave in the one reading of the commit's changes: a path of the sender's is never
# asked of git again (a path that is no UTF-8 would be asked for as another one).
# "facts" are the facts the judge was handed, whole (their names are issue_publishable's). "commit" is the commit
# object as git holds it, every byte; "dates" [the author's, the committer's], each as it stands in the object.
# "checked" is what the city's checks said, [(row, refuses, findings)], None when they did not judge the commit.
# "rights" is the version of the rights text the proposer agreed to, "" when the commit names none: its trailer (RIGHTS_TRAILER).
FOUND = ("head", "base", "commit", "dates", "facts", "rights", "texts", "images", "problems", "alerts", "checked", "stored")
REPORT = (*FOUND[:-1], "pictures", "earlier", "data")
TAKES = ("author", "author_id", "cargo", "head", "words")      # what this module reads of an issue's record
REFUSED = "the commit is refused: "
_REF = re.compile(r"refs/heads/[A-Za-z0-9._/-]+")
_WHO = re.compile(r"(.*?) ?<([^<>]*)> (\d+ [+-]\d{4})", re.S)       # a line of author or committer: name, address, date
# How many of the city's people look before a proposal is published, as an entry outside the kit hands it in:
# `reviewers(declaration)` takes the text of the city's declaration and returns the number it declares, None when it
# does not say, and raises ValueError, naming the entry, for one that is no number of people. Which entry of the
# declaration that is, is the declaration's reader's matter (the tools' scripts/city_declaration.py); without it the
# gate says nothing and the intake's default holds.
REVIEWERS = "reviewers(declaration) -> int | None"
# What the city's checks are, as an entry outside the kit hands them in: `checks(repo, tree, base, head, title, text)` judges
# the commit `head`, whose files are in the folder `tree` and which `repo` holds (a bare repository, with `base` too), against `base` with the proposal's title and text, and returns
# [(row, refuses, findings)]: every row with something to say, whether it refuses publication (else it is a note for
# people), and its findings as lines. ValueError when they cannot judge: nothing is refused for it and no OK is given.
# Which rows there are and how each judges is the checks' own matter: the kit reads nothing of their code, and without
# them the intake judges as the kit alone does.
CHECKS = "checks(repo, tree, base, head, title, text) -> [(row, refuses, findings)]"


class NotReady(ValueError):
    """The intake cannot work, and it is for the city to put right: no proposal is refused
    for it, and none gets an OK or is published until it is put right."""


class Refused(ValueError):
    """The gate's refusal: its sentence, and what the city's checks said ("checked", as in
    FOUND), for whoever shows the refusal to put the findings under it."""

    def __init__(self, sentence: str, checked: "list | None"):
        super().__init__(sentence)
        self.checked = checked


def data_dirs(declaration: str) -> list:
    """The city's data folders, from the text of its declaration (4dcitygml.json), each
    ending in a slash. NotReady when the declaration does not name them: then nobody can
    say which files are data."""
    try:
        dirs = [str(d).strip("/") + "/" for d in json.loads(declaration)["data_dirs"]]
    except (ValueError, KeyError, TypeError):
        dirs = []
    if not dirs:
        raise NotReady("the intake cannot work yet: the city's declaration (4dcitygml.json on main) names no data "
                       "folders. This is for the city to put right; the proposal waits and is not refused")
    return dirs


def asked(reviewers, declaration: str) -> "int | None":
    """How many of the city's people must look, as `reviewers` (REVIEWERS) reads it from the
    declaration's text; None without a reader, or when the city does not say. NotReady for
    an entry that is no number of people: nobody then knows how many the city wants."""
    try:
        return reviewers(declaration) if reviewers else None
    except ValueError as exc:
        raise NotReady(f"the intake cannot work yet: the city's declaration (4dcitygml.json on main) {exc}. This is for the city "
                       "to put right; the proposal waits and is not refused") from None


def declaration(repo: str, main: str = f"refs/heads/{BASE}") -> str:
    """The text of the city's declaration on its main, "" when there is none: the one place
    where it is read from git."""
    return git(repo, "show", f"{main}:4dcitygml.json", check=False).stdout


def commit_words(raw: bytes) -> dict:
    """A commit object taken apart, nothing of it left out: {"headers": [(name, value)] in
    their order (a value of several lines whole), "message": everything after the first
    empty line}. Bytes that are not UTF-8 become U+FFFD."""
    head, _, message = raw.decode("utf-8", "replace").partition("\n\n")
    headers: list = []
    for line in head.split("\n"):
        if line.startswith(" ") and headers:            # a header's value goes on (a signature has many lines)
            headers[-1] = (headers[-1][0], headers[-1][1] + "\n" + line[1:])
        else:
            headers.append(tuple(line.split(" ", 1)) if " " in line else (line, ""))
    return {"headers": headers, "message": message}


def inspect(repo: str, main: str, login: str, user_id, words: list) -> dict:
    """What a received proposal is, what `judge` says of it and what `alerts` raises: FOUND.
    `words` is [(kind, text)]: what the proposer wrote in the issue. "texts" is [(path, was,
    now)]: the new text of every data file the commit adds or changes; "images" [(path,
    width, height, quality or None)] of every image it adds or changes."""
    line = git(repo, "rev-list", "--parents", "-n", "1", RECEIVED).stdout.split()
    head, parents = line[0], line[1:]
    base = parents[0] if parents else main
    ((_kind, size),) = measure(repo, [RECEIVED])                        # the commit object is read whole below: its size is asked first
    if size > MAX_COMMIT:
        raise ValueError(REFUSED + refusal("commit-size", size=size))
    dirs = data_dirs(declaration(repo, main))
    files, texts, images = [], [], []
    rows = [(mode, old_name, name, status, path.decode("utf-8", "replace")) for mode, old_name, name, status, path in changes(repo, base, RECEIVED, MAX_FILES + 1)]
    # the size of every object is asked of git before any is read; a tree can name what is no file (a link to another repository)
    news = [at for at, (_mode, _old, _name, status, _path) in enumerate(rows) if status != "D"]
    olds = [at for at in news if rows[at][3] == "M" and not image_head.suffix(rows[at][4])]
    measured = measure(repo, [rows[at][2] for at in news] + [rows[at][1] for at in olds])
    new_ones, old_ones = dict(zip(news, measured)), dict(zip(olds, measured[len(news):]))
    for at, (mode, _old_name, _name, status, path) in enumerate(rows):
        kind, size = new_ones.get(at, ("", 0))
        held = kind == "blob"
        files.append(handed(FILE, status=status, mode=mode, path=path, content=held, image=bool(image_head.suffix(path)), begins=True, extras=[],
                            readable=True, active=False, size=size if held else 0, before=old_ones.get(at, ("", 0))[1] if held else 0))
    bulky = bool(excess(files))                                      # a change above what a proposal is: nothing of it is read
    for file, (_mode, old_name, name, status, path) in zip(files, rows):
        suffix = image_head.suffix(path)
        if bulky or not file["content"] or file["size"] > (MAX_IMAGE if suffix else MAX_DATA):
            continue                                                # nothing new, no file, or refused unread for its size
        content = blob(repo, name)                                  # NEW: the content of a file the commit adds or changes
        if suffix:
            file["begins"] = content.startswith(image_head.BEGINS[suffix])
            try:
                file["extras"] = image_head.extras(content)
                seen = image_head.describe(content)
                images.append((path, seen["width"], seen["height"], seen["quality"]))
            except ValueError:
                file["readable"] = False
                images.append((path, 0, 0, None))
        else:
            file["active"] = names_active_content(content)           # the bytes in hand: no second read
            if status == "M" and file["before"] <= MAX_DATA:
                texts.append((path, *changed_text(blob(repo, old_name), content)))
            else:
                texts.append((path, "", content.decode("utf-8", "replace")))
    # NEW: the commit's own words, all of them: the object as git holds it, and nothing of it is left out
    raw = commit(repo, RECEIVED)
    read = commit_words(raw)
    lines = {name: value for name, value in read["headers"] if name in ("author", "committer")}     # one given twice is refused by the headers
    # a line that is not "name <address> seconds zone" has no address, so it does not pass; all of it stands as the name
    (a_name, author, a_date), (c_name, committer, c_date) = (
        (_WHO.fullmatch(lines.get(who, "")) or re.fullmatch("(.*)()()", lines.get(who, ""), re.S)).groups() for who in ("author", "committer"))
    reaches = lambda commit: git(repo, "merge-base", "--is-ancestor", commit, main, check=False).returncode == 0   # noqa: E731
    tree = lambda commit: git(repo, "rev-parse", "-q", "--verify", f"{commit}:.github", check=False).stdout.strip()   # noqa: E731
    held = git(repo, "ls-tree", "-r", "--name-only", "-z", base).stdout.split("\0")[:-1] if any(file["status"] != "D" for file in files) else []   # one listing
    facts = handed(FACTS, files=files, held=held, author=author, committer=committer, names=[a_name, c_name], message=read["message"],
                   headers=[name for name, _value in read["headers"]],
                   one_new=len(parents) == 1 and reaches(base) and not reaches(head), workflows=tree(base) == tree(main))
    said = [*words, ("message", facts["message"]), ("author", a_name), ("committer", c_name)]
    said += [("change", now, path) for path, _was, now in texts]
    return handed(FOUND, head=head, base=base, commit=raw, dates=[a_date, c_date], facts=facts, rights=trailer(repo, RECEIVED, RIGHTS_TRAILER),
                  texts=texts, images=images,
                  problems=judge(facts, dirs, login, user_id), alerts=alerts(said, [image[:3] for image in images], login, user_id,
                                removed=[file["path"] for file in files if file["status"] == "D"]),
                  checked=None,
                  stored=[] if bulky else [(file["path"], file["image"], name, old_name if status == "M" else None)      # where `report` reads from
                                           for file, (_mode, old_name, name, status, _path) in zip(files, rows)
                                           if file["content"] and (file["size"] <= MAX_IMAGE if file["image"] else
                                                                   status in ("M", "A") and file["path"].lower().endswith(".gml") and file["size"] <= MAX_DATA)])


def changed_text(old: bytes, new: bytes, around: int = 80) -> "tuple[str, str]":
    """(was, now): what differs between two versions of a data file, with a little of what
    stands around it. One stretch from the first to the last difference: an edit of one
    building is in one place."""
    most, step, head, tail = min(len(old), len(new)), 1 << 16, 0, 0
    while head < most and old[head:head + step] == new[head:head + step]:      # whole blocks, then single bytes
        head += step
    head = min(head, most)
    while head < most and old[head] == new[head]:
        head += 1
    if head == len(old) == len(new):
        return "", ""
    most -= head
    while tail + step <= most and old[len(old) - tail - step:len(old) - tail] == new[len(new) - tail - step:len(new) - tail]:
        tail += step
    while tail < most and old[len(old) - tail - 1] == new[len(new) - tail - 1]:
        tail += 1
    start, shown = max(0, head - around), []
    while 0 < start < len(old) and old[start] & 0xC0 == 0x80:           # not from the middle of a character: it would read as not text
        start -= 1
    for side in (old, new):
        end = len(side) - tail + min(tail, around)
        while end < len(side) and side[end] & 0xC0 == 0x80:
            end += 1
        shown.append(side[start:end].decode("utf-8", "replace"))
    return tuple(shown)


def judged(repo: str, found: dict, checks, title: str, text: str) -> dict:
    """`found` with what the city's checks (CHECKS) say of its commit ("checked") and, when a
    row refuses, the refusal that names the rows. The commit's files are written into a folder of
    their own from git's objects (git_client.materialise: the bytes as committed, no checkout, so
    no hook, filter or end-of-line setting of this computer and no attribute of the stranger's
    tree is applied), the throwaway repository stays where the checks ask git, and the folder is
    gone again when this returns."""
    with tempfile.TemporaryDirectory() as tree:
        materialise(repo, found["head"], tree)
        checked = [(str(row), bool(refuses), [str(line) for line in findings])
                   for row, refuses, findings in checks(repo, tree, found["base"], found["head"], title, text)]
    refusing = [row for row, refuses, _findings in checked if refuses]
    return {**found, "checked": checked, "problems": found["problems"] + [refusal("checks", rows=", ".join(refusing))] * bool(refusing)}


def _main(clone: str) -> str:
    """The commit of the city's main, brought up to date in the intake's clone first."""
    git(clone, "fetch", "-q", "--no-tags", "origin", f"+refs/heads/{BASE}:refs/remotes/origin/{BASE}", net=True)
    return git(clone, "rev-parse", f"refs/remotes/origin/{BASE}").stdout.strip()


def declared(clone: str, reviewers) -> "int | None":
    """How many people the city's declaration on its main asks for today, as `reviewers`
    (REVIEWERS) reads it, for a decision that receives no proposal (the merge); None
    without a reader, and then nothing is read."""
    return asked(reviewers, declaration(clone, _main(clone))) if reviewers else None


@contextlib.contextmanager
def received(clone: str, got: dict, checks=None):
    """Yields (repository, found) for a proposal's bundle: the throwaway repository
    that holds it, and what the commit is with everything wrong with it (inspect), and
    what the city's checks say of it when they are given (CHECKS). They judge only a
    commit the machine does not refuse already: its tree may hold what is no plain file.
    `got` is the issue as the intake loaded it. The city's main is brought up to
    date first; nothing else is written into the clone.

    KNOWN LIMIT: what a delta in the bundle unpacks to is not bounded before the fetch has done it. Git has no argument for it
    (`index-pack --max-input-size` bounds the pack that comes in, not what it holds; `core.bigFileThreshold` streams a blob that is
    no delta; no setting bounds a delta's result, measured: two zero blobs of 300 MB in a 316 KB bundle took 630 MB of memory under
    every one of them). The size bounds (`inspect`) are asked of git afterwards, before any file is read; the time the fetch may take
    is bounded by git_client.TIMEOUT."""
    main = _main(clone)
    common = git(clone, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()
    with tempfile.TemporaryDirectory() as tmp:
        repo, path = os.path.join(tmp, "received.git"), os.path.join(tmp, "proposal.bundle")
        git(tmp, "init", "-q", "--bare", repo)
        with open(os.path.join(repo, "objects", "info", "alternates"), "w", encoding="utf-8") as fh:
            fh.write(os.path.join(common, "objects") + "\n")
        git(repo, "update-ref", f"refs/heads/{BASE}", main)       # a bundle must build on what is reachable from here
        with open(path, "wb") as fh:
            fh.write(got["cargo"])
        try:
            heads = [line.split(" ", 1) for line in git(repo, "bundle", "list-heads", path).stdout.splitlines()]
            if len(heads) != 1 or len(heads[0]) != 2 or not _REF.fullmatch(heads[0][1]):
                raise ValueError("it does not hold one branch")
            git(repo, "bundle", "verify", "-q", path)
            git(repo, "-c", "transfer.fsckObjects=true", "-c", "fetch.fsckObjects=true", "fetch", "-q", "--no-tags", path, f"+{heads[0][1]}:{RECEIVED}")
        except GitFault:
            raise                                               # git itself failed: an error that closes nothing, no finding on the bundle
        except ValueError:
            raise ValueError(REFUSED + refusal("bundle")) from None
        if git(repo, "rev-parse", RECEIVED).stdout.strip() != got["head"]:
            raise ValueError(REFUSED + refusal("named-commit"))
        found = inspect(repo, main, got["author"], got["author_id"],        # NEW: the issue's words
                        [("description", got["words"]["text"]), ("title", got["words"]["title"])])
        if checks and not found["problems"]:
            found = judged(repo, found, checks, got["words"]["title"], got["words"]["text"])
        yield repo, found


def report(clone: str, got: dict, checks=None) -> dict:
    """What a proposal brings, for putting before a person (REPORT): what `inspect` found,
    with "pictures": [(path, bytes)] of the images its commit adds or changes in place of
    where git holds them, "earlier" the same images as the commit's parent held them, and what
    the city's checks say when they are given. The bundle is received for this and gone again
    when it returns."""
    with received(clone, got, checks) as (repo, found):
        stored = found.pop("stored")
        return handed(REPORT, **found, pictures=[(path, blob(repo, name)) for path, image, name, _old in stored if image],
                      data=[(path, blob(repo, old) if old else None, blob(repo, name)) for path, image, name, old in stored if not image],
                      earlier={path: blob(repo, old) for path, image, _name, old in stored if image and old})


def gate(clone: str, checks=None, reviewers=None):
    """The receiving that issue_intake.publish asks for; what it is, is laid down there
    (issue_intake.GATE), once. This one receives the bundle beside `clone`, has the city's
    checks judge it when they are given (CHECKS), refuses (Refused) what it finds wrong,
    and says how many people the city's declaration asks for, as the reader handed in
    reads it (REVIEWERS). The gate that decides is the run on the issue; this judging is
    the intake's own, on the computer of one of the city's people."""
    @contextlib.contextmanager
    def passed(got: dict):
        with received(clone, got, checks) as (repo, found):
            if found["problems"]:
                raise Refused(REFUSED + "; ".join(found["problems"]), found["checked"])
            push = lambda branch: git(repo, "push", "-q", git(clone, "remote", "get-url", "origin").stdout.strip(),   # noqa: E731
                                      f"{RECEIVED}:refs/heads/{branch}", net=True)
            yield push, asked(reviewers, declaration(repo))
    return passed
