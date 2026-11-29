# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Tests of what the receiving does without git: finding the place where a data file
changed, and gathering the facts from what git answers (git is stood in for here: its
answers are written down as the receiving asks for them). Taking a bundle in, the real
answers and the push are run with real git in test_issue_receiving_git.py.
"""
from __future__ import annotations

import contextlib
import json
import os
import sys
import types

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]      # the tests, the kit

import bounded  # noqa: E402
from issue_stage import issue_publishable as publishable  # noqa: E402
from issue_stage import issue_receiving as receiving  # noqa: E402
from test_image_head import jpeg  # noqa: E402

PHONE = "03-1234" + "-5678"       # a telephone-like number, built so that the literal does not stand in the file



def test_a_city_that_names_no_data_folders_is_not_a_reason_to_refuse_a_proposal():
    assert receiving.data_dirs('{"data_dirs": ["citygml", "/textures/"]}') == ["citygml/", "textures/"]
    for declaration in ("", "{}", '{"data_dirs": []}', '{"data_dirs": 3}', "not json"):
        try:
            receiving.data_dirs(declaration)
            raise AssertionError(declaration)
        except receiving.NotReady as told:
            assert "for the city to put right" in str(told) and receiving.REFUSED not in str(told)


def test_the_place_of_a_change_is_shown_not_the_file():
    old = b"<a>" + b"x" * 300000 + b"<name>Old Hall</name>" + b"y" * 300000 + b"</a>"
    new = old.replace(b"Old Hall", f"Call {PHONE} or mail someone@example.invalid".encode())
    was, now = receiving.changed_text(old, new)
    assert "Old Hall" in was and PHONE in now and len(was) < 300 and len(now) < 300
    assert receiving.changed_text(b"abc", b"abc") == ("", "") and receiving.changed_text(b"abc", b"abcd")[1].endswith("d")
    assert receiving.changed_text(b"abc", b"abcd", around=0) == ("", "d")


def test_the_place_of_a_change_is_not_cut_in_the_middle_of_a_character():
    old = ("\u6771\u4eac\u99c5" * 40 + "<name>\u65e7\u9928</name>" + "\u4e38\u306e\u5185" * 40).encode()
    new = old.replace("\u65e7\u9928".encode(), "\u65b0\u9928".encode())           # one character changed, and only one of its bytes
    for around in range(0, 12):                                             # wherever the stretch begins and ends
        was, now = receiving.changed_text(old, new, around)
        assert "\u65e7" in was and "\u65b0" in now and publishable.UNREAD not in was + now, around
    assert publishable.alerts([("change", receiving.changed_text(old, new)[1], "a.gml")], []) == []       # no "bytes that are not text"
    assert publishable.UNREAD in receiving.changed_text(b"<a>x</a>", b"<a>\xff\xfe</a>")[1]              # and bytes that are none are still seen


NO_CHECKOUT = ("worktree", "checkout", "switch", "read-tree", "checkout-index", "archive", "restore", "clone")    # what applies this computer's hooks, filters and line ends
ADDRESS = "21+ann@users.noreply.github.com"
DATES = ("1764288000 +0900", "1764291600 -0500")


def commit_object(message: bytes = b"Update\n", names: tuple = ("Ann", "Ann"), more: bytes = b"") -> bytes:
    """A commit object as git holds it, written by hand: its headers, `more` after them, an empty line, the message."""
    who = [f"{role} {name} <{ADDRESS}> {date}\n".encode().replace(b"\\xff", b"\xff") for role, name, date in zip(("author", "committer"), names, DATES)]
    return b"tree " + b"a" * 40 + b"\nparent " + b"b" * 40 + b"\n" + who[0] + who[1] + more + b"\n" + message


def stand_in(monkeypatch, entries: list, raw: "bytes | None" = None, declared: str = '{"data_dirs": ["citygml"]}', rights: str = "",
             removed: tuple = ()) -> None:
    """Git, stood in for: one new commit on main's head that adds `entries`, each (mode, the
    type git says its object has, path, content). A link to another repository has an
    object git does not hold: type "" and no content. `raw` is the commit object, `declared`
    the city's declaration on its main, `removed` the paths of files the commit takes away."""
    held = {f"{at:040x}": (kind, content) for at, (_mode, kind, _path, content) in enumerate(entries, start=1)}

    def git(_repo, *args, check=True, **_more):
        said = lambda out="", code=0: types.SimpleNamespace(stdout=out, returncode=code)     # noqa: E731
        if args[0] == "rev-list":
            return said("c" * 40 + " " + "b" * 40 + "\n")
        if args[0] == "show":
            return said(declared)
        if args[0] == "ls-tree":
            return said("citygml/tex/old.jpg\0")
        if args[0] == "merge-base":
            return said(code=0 if args[2] == "b" * 40 else 1)
        if args[0] == "rev-parse":
            return said("the workflows' tree\n")
        raise ValueError(f"git {args[0]}: fatal: not asked for in this test {args}")

    def changes(_repo, _old, _new, _most):  # git_client.changes: what git says in the one reading of the changes, the paths as bytes
        return ([(mode, "0" * 40, f"{at:040x}", "A", path if isinstance(path, bytes) else path.encode()) for at, (mode, _kind, path, _content) in enumerate(entries, start=1)]
                + [("100644", "1" * 40, "0" * 40, "D", path.encode()) for path in removed])

    def measure(_repo, names):              # git_client.measure: the type and the size of each object, nothing read
        return [("commit", 200) if name == receiving.RECEIVED else (held[name][0], len(held[name][1])) if name in held and held[name][0] else ("", 0) for name in names]

    def blob(_repo, name):
        if name not in held:
            raise ValueError("git cat-file: fatal: an object that was never asked for")
        if held[name][0] != "blob":
            raise ValueError("git cat-file: fatal: bad file")
        return held[name][1]
    monkeypatch.setattr(receiving, "git", git)
    monkeypatch.setattr(receiving, "trailer", lambda _repo, _rev, key: rights if key == "Rights-Text" else "")     # git's own reading of the trailer: real git, in test_the_rights_text_is_read_from_the_commit
    monkeypatch.setattr(receiving, "blob", blob)
    monkeypatch.setattr(receiving, "changes", changes)
    monkeypatch.setattr(receiving, "measure", measure)
    monkeypatch.setattr(receiving, "commit", lambda _repo, _name: commit_object() if raw is None else raw)


def test_what_a_tree_names_that_is_no_file_is_refused_and_not_read(monkeypatch):
    stand_in(monkeypatch, [("160000", "", "citygml/sub.gml", None),                 # a link to another repository, named like data
                           ("160000", "commit", "citygml/tex/linked.jpg", b""),      # ... whose commit git happens to hold
                           ("100644", "tree", "citygml/odd.gml", b""),               # named a file, and is none
                           ("100644", "blob", "citygml/a.gml", b"<a/>")])
    found = receiving.inspect("repo", "main", "ann", 21, [])
    plain = publishable.REFUSALS["plain-file"][2]
    assert found["problems"] == [plain.format(path=path) for path in ("citygml/sub.gml", "citygml/tex/linked.jpg", "citygml/odd.gml")]
    assert found["texts"] == [("citygml/a.gml", "", "<a/>")] and found["images"] == [] and found["stored"] == [("citygml/a.gml", False, f"{4:040x}", None)]
    assert [(file["path"], file["content"], file["size"]) for file in found["facts"]["files"]][:2] == [("citygml/sub.gml", False, 0),
                                                                                                      ("citygml/tex/linked.jpg", False, 0)]


def test_the_version_of_the_rights_text_is_read_from_the_commit_by_git(tmp_path):
    from plumbing import write_commit
    from shared.git_client import git as real_git, trailer
    real_git(str(tmp_path), "init", "-q", "-b", "main")

    def made(message: str) -> str:
        tree = real_git(str(tmp_path), "write-tree").stdout.strip()
        return write_commit(str(tmp_path), f"tree {tree}\nauthor a <a@example.invalid> 0 +0000\ncommitter a <a@example.invalid> 0 +0000\n\n{message}".encode())
    assert trailer(str(tmp_path), made("Update\n\nBuilding: b1\nrights-text: 2026-11-29\nCreated-By: x\n"), "Rights-Text") == "2026-11-29"
    for message in ("Update\n\nBuilding: b1\n", "Rights-Text: 2026-11-29\n", "Update\n\nRights-Text:\n", "Update\n\nthe Rights-Text: 2026\nis in prose\n"):
        assert trailer(str(tmp_path), made(message), "Rights-Text") == "", message       # none, in the subject, empty, in prose: not named


def test_what_is_found_names_where_the_images_are_and_the_report_holds_the_images(monkeypatch):
    image = jpeg(80, 640, 480)
    stand_in(monkeypatch, [("100644", "blob", "citygml/tex/new.jpg", image), ("100644", "blob", "citygml/a.gml", b"<a/>")])
    found = receiving.inspect("repo", "main", "ann", 21, [("title", "Update")])
    assert set(found) == set(receiving.FOUND) and found["problems"] == [] and found["rights"] == ""
    assert found["stored"] == [("citygml/tex/new.jpg", True, f"{1:040x}", None), ("citygml/a.gml", False, f"{2:040x}", None)] and found["images"] == [("citygml/tex/new.jpg", 640, 480, 80)]

    @contextlib.contextmanager
    def received(_clone, _got, _checks=None):
        yield "repo", receiving.inspect("repo", "main", "ann", 21, [])
    monkeypatch.setattr(receiving, "received", received)
    report = receiving.report("clone", {})
    assert set(report) == set(receiving.REPORT) and report["pictures"] == [("citygml/tex/new.jpg", image)]
    assert report["data"] == [("citygml/a.gml", None, b"<a/>")]
    assert set(receiving.FOUND) ^ set(receiving.REPORT) == {"stored", "pictures", "earlier", "data"}       # what the report adds to what is found, and what it takes away


def test_a_path_a_name_or_a_message_that_was_not_utf8_is_refused_and_can_still_be_shown(monkeypatch):
    raw = commit_object(b"Update \xff\n", names=("Ann\\xff", "Ann"))
    stand_in(monkeypatch, [("100644", "blob", "citygml/b\ufffd.gml", b"<a/>")], raw)
    found = receiving.inspect("repo", "main", "ann", 21, [])          # git_client reads such bytes in a path as U+FFFD
    assert found["problems"] == [publishable.refusal("plain-name", path="citygml/b\ufffd.gml"), publishable.refusal("names"),
                                 publishable.refusal("message-text")]
    assert found["facts"]["message"] == "Update \ufffd\n" and found["texts"] and found["commit"] == raw       # the bytes themselves are kept


def test_the_whole_commit_object_is_read_and_nothing_of_it_is_left_out(monkeypatch):
    file = [("100644", "blob", "citygml/a.gml", b"<a/>")]
    stand_in(monkeypatch, file)
    found = receiving.inspect("repo", "main", "ann", 21, [])
    assert found["problems"] == [] and found["commit"] == commit_object() and found["dates"] == list(DATES)
    assert found["facts"]["headers"] == ["tree", "parent", "author", "committer"] and found["facts"]["message"] == "Update\n"
    assert (found["facts"]["author"], found["facts"]["committer"], found["facts"]["names"]) == (ADDRESS, ADDRESS, ["Ann", "Ann"])
    signature = b"gpgsig -----BEGIN PGP SIGNATURE-----\n \n anything at all, of any length\n -----END PGP SIGNATURE-----\n"
    hidden = b"Update\n\0Mr X lives at ...\n"
    for more, message, refusals in (
            (signature, b"Update\n", [publishable.refusal("signature", header="gpgsig")]),
            (signature.replace(b"gpgsig", b"gpgsig-sha256"), b"Update\n", [publishable.refusal("signature", header="gpgsig-sha256")]),
            (b"encoding ISO-8859-1\n", b"Update\n", [publishable.refusal("other-header", header="encoding")]),
            (b"x-note where, when and by whom\n", b"Update\n", [publishable.refusal("other-header", header="x-note")]),
            (b"author Someone Else <someone@example.invalid> 1 +0000\n", b"Update\n", None),      # a second author line: see below
            (b"", hidden, [publishable.refusal("message-nul")]),
            (signature + b"mergetag object x\n", hidden, [publishable.refusal("message-nul"), publishable.refusal("signature", header="gpgsig"),
                                                           publishable.refusal("other-header", header="mergetag")])):
        raw = commit_object(message, more=more)
        stand_in(monkeypatch, file, raw)
        found = receiving.inspect("repo", "main", "ann", 21, [])
        assert found["commit"] == raw and found["facts"]["message"] == message.decode(), more        # every byte; the message whole
        assert refusals is None or found["problems"] == refusals, (more, found["problems"])
    stand_in(monkeypatch, file, commit_object(more=b"author Someone Else <someone@example.invalid> 1 +0000\n"))
    twice = receiving.inspect("repo", "main", "ann", 21, [])["problems"]
    assert publishable.refusal("other-header", header="author") in twice and publishable.refusal("sender") in twice
    read = receiving.commit_words(commit_object(hidden, more=signature))
    assert read["headers"][-1] == ("gpgsig", "-----BEGIN PGP SIGNATURE-----\n\nanything at all, of any length\n-----END PGP SIGNATURE-----")
    assert read["message"] == hidden.decode() and [name for name, _ in read["headers"]] == ["tree", "parent", "author", "committer", "gpgsig"]
    stand_in(monkeypatch, file, commit_object(b"Update\n" + b"x" * 600))
    assert receiving.inspect("repo", "main", "ann", 21, [])["alerts"] == ["the commit message is long (607 characters): read all of it"]


def test_only_the_senders_own_noreply_address_is_left_out_of_the_alerts(monkeypatch):
    file = [("100644", "blob", "citygml/a.gml", b"<a/>")]
    stand_in(monkeypatch, file, commit_object(f"Update\n\nSigned-off-by: Ann <{ADDRESS}>\n".encode()))
    assert receiving.inspect("repo", "main", "ann", 21, [])["alerts"] == []
    other = "22+bob@users.noreply.github.com"
    stand_in(monkeypatch, file, commit_object(f"Update\n\nSigned-off-by: Bob <{other}>\n".encode()))
    assert receiving.inspect("repo", "main", "ann", 21, [])["alerts"] == [f"the commit message holds an e-mail address: {other!r}"]


def test_a_file_the_commit_removes_is_no_refusal_and_is_said_to_the_people_who_look(monkeypatch):
    file = [("100644", "blob", "citygml/a.gml", b"<a/>")]
    stand_in(monkeypatch, file, removed=("citygml/tex/old.jpg", "citygml/lists/usage.xml"))
    found = receiving.inspect("repo", "main", "ann", 21, [])
    assert [f["path"] for f in found["facts"]["files"] if f["status"] == "D"] == ["citygml/tex/old.jpg", "citygml/lists/usage.xml"]
    assert found["alerts"] == ["removes citygml/tex/old.jpg", "removes citygml/lists/usage.xml"]
    assert not [problem for problem in found["problems"] if "old.jpg" in problem and "removes" in problem]


def test_a_line_of_author_or_committer_that_is_not_as_git_writes_it_does_not_pass(monkeypatch):
    file = [("100644", "blob", "citygml/a.gml", b"<a/>")]
    plain = commit_object()
    for line in (f"author Ann <{ADDRESS}> yesterday".encode(), f"author Ann <{ADDRESS}> 1764288000 +0900 and more".encode(),
                 f"author Ann <{ADDRESS}> 1764288000".encode(), b"author Ann", b"author"):
        stand_in(monkeypatch, file, plain.replace(f"author Ann <{ADDRESS}> {DATES[0]}".encode(), line))
        found = receiving.inspect("repo", "main", "ann", 21, [])
        assert publishable.refusal("sender") in found["problems"], line                     # no address is read out of such a line
        assert found["facts"]["names"][0] == line.decode()[7:] and found["dates"] == ["", DATES[1]]     # all of it stands as the name
    for two, name in ((f"author A <x> B <{ADDRESS}>", "A <x> B"), (f"author Ann <{ADDRESS}> <x@example.invalid>", f"Ann <{ADDRESS}>")):
        stand_in(monkeypatch, file, plain.replace(f"author Ann <{ADDRESS}>".encode(), two.encode()))      # two addresses in a line: git and
        found = receiving.inspect("repo", "main", "ann", 21, [])                                           # GitHub may each take another
        assert publishable.refusal("names") in found["problems"] and found["facts"]["names"][0] == name


def test_how_many_people_look_is_read_by_the_reader_the_entry_hands_in(monkeypatch):
    read = []

    def reviewers(text):                                                    # a reader in the kit's form (REVIEWERS)
        read.append(text)
        value = json.loads(text).get("people")
        if value == 0:
            raise ValueError("gives 'people' as 0, which is not a number of people (1 or more)")
        return value
    assert receiving.asked(reviewers, '{"people": 3}') == 3 and read == ['{"people": 3}']      # the declaration's text, whole
    assert receiving.asked(reviewers, "{}") is None and receiving.asked(None, '{"people": 3}') is None   # silent; or no reader
    try:
        receiving.asked(reviewers, '{"people": 0}')
        raise AssertionError("a city that asks for nobody")
    except receiving.NotReady as told:                                      # never read as "nobody need look"
        assert str(told) == ("the intake cannot work yet: the city's declaration (4dcitygml.json on main) gives 'people' as 0, "
                             "which is not a number of people (1 or more). This is for the city to put right; the proposal "
                             "waits and is not refused")

    @contextlib.contextmanager
    def received(_clone, _got, _checks=None):
        yield "repo", {"problems": []}
    monkeypatch.setattr(receiving, "received", received)
    for declared, asked in (('{"data_dirs": ["citygml"], "people": 3}', 3), ('{"data_dirs": ["citygml"]}', None)):
        stand_in(monkeypatch, [], declared=declared)
        with receiving.gate("clone", None, reviewers)({}) as (push, city):  # the gate hands the city's number to whoever publishes
            assert city == asked and callable(push)
        with receiving.gate("clone")({}) as (push, city):                   # no reader handed in: the gate says nothing
            assert city is None
    stand_in(monkeypatch, [], declared='{"data_dirs": ["citygml"], "people": 0}')
    try:
        with receiving.gate("clone", None, reviewers)({}):
            raise AssertionError("a gate for a city that asks for nobody")
    except receiving.NotReady:
        pass


def test_the_citys_checks_judge_a_commits_files_written_from_its_objects_and_a_row_that_refuses_is_named(monkeypatch):
    stand_in(monkeypatch, [("100644", "blob", "citygml/a.gml", b"<a/>")])
    asked, handed, folders = [], [], []

    def materialise(repo, commit, into):
        folders.append((repo, commit, into, os.path.isdir(into)))
        return 0
    monkeypatch.setattr(receiving, "materialise", materialise)
    real_git = receiving.git
    monkeypatch.setattr(receiving, "git", lambda repo, *args, **how: asked.append(args) or real_git(repo, *args, **how))
    found = receiving.inspect("/tmp/x/received.git", "main", "ann", 21, [])
    assert found["checked"] is None                                       # the kit alone: nothing of the city's checks

    def checks(*given):
        handed.append(given)
        return [("CityGML format", True, ["a.gml: not well-formed"]), ("Minimal diff", False, ["churn"]), ("Model", True, [])]
    judged = receiving.judged("/tmp/x/received.git", found, checks, "Update: G1", "the text")
    assert len(handed) == 1 and handed[0][0] == "/tmp/x/received.git" and handed[0][2:] == ("b" * 40, "c" * 40, "Update: G1", "the text")   # the repository, then the folder
    assert folders == [("/tmp/x/received.git", "c" * 40, handed[0][1], True)] and not os.path.exists(handed[0][1])   # the commit's files, in a folder that is gone again
    assert judged["problems"] == [publishable.refusal("checks", rows="CityGML format, Model")]
    assert judged["checked"] == [("CityGML format", True, ["a.gml: not well-formed"]), ("Minimal diff", False, ["churn"]), ("Model", True, [])]
    assert not [args for args in asked if args[0] in NO_CHECKOUT]                  # no git call of `judged` puts a tree out the way a checkout does
    noted = receiving.judged("/tmp/x/received.git", found, lambda *_: [("Minimal diff", False, ["churn"])], "t", "x")
    assert noted["problems"] == [] and noted["checked"] == [("Minimal diff", False, ["churn"])]     # a note refuses nothing

    def broken(*_given):
        raise ValueError("the city's checks could not be run here")
    try:
        receiving.judged("/tmp/x/received.git", found, broken, "t", "x")
        raise AssertionError("judged without the checks")
    except ValueError as told:
        assert "could not be run" in str(told)
    assert not os.path.exists(folders[-1][2]) and not [args for args in asked if args[0] in NO_CHECKOUT]     # gone again all the same


def test_the_gate_refuses_with_the_checks_findings(monkeypatch):
    seen = []

    @contextlib.contextmanager
    def received(_clone, _got, checks=None):
        seen.append(checks)
        yield "repo", {"problems": [publishable.refusal("checks", rows="CityGML format")],
                       "checked": [("CityGML format", True, ["a.gml: not well-formed"])]}
    monkeypatch.setattr(receiving, "received", received)
    mine = lambda *_: []                                                    # noqa: E731
    try:
        with receiving.gate("clone", mine)({}):
            raise AssertionError("passed")
    except receiving.Refused as refused:
        assert str(refused).startswith(receiving.REFUSED + "the city's checks found") and refused.checked[0][2] == ["a.gml: not well-formed"]
    assert seen == [mine]                    # what the checks judge only when the machine passes it: with real git, test_issue_receiving_git.py


# ---- with real git: a proposal's commit written by hand into a repository, objects and trees only (no identity is read) ----------------------
def real_proposal(tmp_path, files: dict, declared: bytes = b'{"data_dirs": ["citygml"]}', message: bytes = b"Update\n") -> "tuple[str, str]":
    """A bare repository whose `main` holds the city's declaration and whose RECEIVED is one commit on it that adds `files`
    ({path as bytes: content as bytes}); the trees are written literally, so that a path may hold what git itself would not
    check out (`..`, a byte that is no UTF-8). Returns (the repository, main's commit)."""
    import subprocess
    from plumbing import write_commit
    from shared.git_client import git as real_git
    tmp_path.mkdir(exist_ok=True)
    repo = str(tmp_path / "r.git")
    real_git(str(tmp_path), "init", "-q", "--bare", repo)
    put = lambda *args, data: subprocess.run(["git", "-C", repo, *args], input=data, capture_output=True, check=True).stdout.decode().strip()   # noqa: E731
    oids: dict = {}

    def written(entries: dict) -> str:                    # {name: (mode, oid) or a dict of a folder}: a tree object, entries in git's order
        listed = sorted(((name, entry) for name, entry in entries.items()), key=lambda one: one[0] + (b"/" if isinstance(one[1], dict) else b""))
        return put("hash-object", "-t", "tree", "-w", "--stdin", "--literally",
                   data=b"".join((b"40000" if isinstance(entry, dict) else entry[0]) + b" " + name + b"\0"
                                 + bytes.fromhex(written(entry) if isinstance(entry, dict) else entry[1]) for name, entry in listed))

    def tree_of(paths: dict) -> str:
        root: dict = {}
        for path, (mode, oid) in paths.items():
            *folders, name = path.split(b"/")
            node = root
            for part in folders:
                node = node.setdefault(part, {})
            node[name] = (mode, oid)
        return written(root)
    blob_of = lambda content: oids.setdefault(content, put("hash-object", "-w", "--stdin", data=content))   # noqa: E731
    who = b"Ann <21+ann@users.noreply.github.com> 1764288000 +0000"
    commit_of = lambda tree, parent=None, said=b"Update\n": write_commit(   # noqa: E731
        repo, b"tree " + tree.encode() + b"\n" + (b"parent " + parent.encode() + b"\n" if parent else b"") + b"author " + who + b"\ncommitter " + who + b"\n\n" + said)
    kept = {b"4dcitygml.json": (b"100644", blob_of(declared))}
    main = commit_of(tree_of(kept))
    head = commit_of(tree_of({**kept, **{path: (b"100644", blob_of(content)) for path, content in files.items()}}), main, message)
    put("update-ref", "refs/heads/main", main, data=b"")
    put("update-ref", receiving.RECEIVED, head, data=b"")
    return repo, main


def no_content_is_read(monkeypatch) -> list:
    """Every blob that is read from now on is listed; the list stays empty when nothing is."""
    read: list = []
    real = receiving.blob
    monkeypatch.setattr(receiving, "blob", lambda repo, name: read.append(name) or real(repo, name))
    return read


def test_a_change_that_is_more_than_a_proposal_is_refused_before_a_file_is_read(tmp_path, monkeypatch):
    zeros = b"\0" * 2**20                                                   # one blob of zeros, named three times: a bundle of it is a few hundred bytes
    read = no_content_is_read(monkeypatch)
    repo, main = real_proposal(tmp_path / "zeros", {b"citygml/a%d.gml" % at: zeros for at in range(3)})
    with monkeypatch.context() as limit:
        limit.setattr(publishable, "MAX_TOTAL", 3 * 2**20)                  # exactly what the three are: allowed, and read
        found = receiving.inspect(repo, main, "ann", 21, [])
        assert found["problems"] == [] and len(read) == 3 and len(found["texts"]) == 3
        del read[:]
        limit.setattr(publishable, "MAX_TOTAL", 3 * 2**20 - 1)              # one byte less: refused, and nothing is read
        found = receiving.inspect(repo, main, "ann", 21, [])
        assert found["problems"] == [publishable.refusal("total-size", size=3 * 2**20)] and found["texts"] == [] and found["stored"] == [] and read == []
        assert [file["size"] for file in found["facts"]["files"]] == [2**20] * 3               # the sizes were asked of git
    repo, main = real_proposal(tmp_path / "many", {b"citygml/a%d.gml" % at: b"<a%d/>" % at for at in range(publishable.MAX_FILES + 1)})
    found = receiving.inspect(repo, main, "ann", 21, [])
    assert found["problems"] == [publishable.refusal("many-files")] and read == [] and found["texts"] == []
    repo, main = real_proposal(tmp_path / "few", {b"citygml/a%d.gml" % at: b"<a%d/>" % at for at in range(publishable.MAX_FILES)})
    assert receiving.inspect(repo, main, "ann", 21, [])["problems"] == [] and len(read) == publishable.MAX_FILES     # one file less: read
    assert publishable.MAX_TOTAL == 2 * publishable.MAX_DATA and publishable.MAX_FILES == 50                         # the numbers the contract names


def test_what_show_and_the_screen_receive_is_bounded_by_the_same_numbers(tmp_path, monkeypatch):
    read = no_content_is_read(monkeypatch)
    repo, main = real_proposal(tmp_path / "many", {b"citygml/a%d.gml" % at: b"<a%d/>" % at for at in range(publishable.MAX_FILES + 1)})

    @contextlib.contextmanager
    def received(_clone, _got, _checks=None):
        yield repo, receiving.inspect(repo, main, "ann", 21, [])
    monkeypatch.setattr(receiving, "received", received)
    shown = receiving.report("clone", {})
    assert shown["problems"] == [publishable.refusal("many-files")]
    assert shown["data"] == [] and shown["pictures"] == [] and shown["earlier"] == {} and read == []


def test_a_path_that_is_no_utf8_is_refused_with_a_sentence_and_nothing_asks_git_for_it_by_a_changed_name(tmp_path, monkeypatch):
    asked: list = []
    real = receiving.git
    monkeypatch.setattr(receiving, "git", lambda repo, *args, **how: asked.append(args) or real(repo, *args, **how))
    repo, main = real_proposal(tmp_path, {b"citygml/\xfe.gml": b"<one/>", b"citygml/\xff.gml": b"<two/>", b"citygml/fine.gml": b"<fine/>"})

    @contextlib.contextmanager
    def received(_clone, _got, _checks=None):
        yield repo, receiving.inspect(repo, main, "ann", 21, [])
    monkeypatch.setattr(receiving, "received", received)
    shown = receiving.report("clone", {})                                  # `show` used to end here with one line of git's complaint
    odd = publishable.refusal("plain-name", path="citygml/\ufffd.gml")
    assert shown["problems"] == [odd, odd]                                 # a sentence for each, and the person can see what was sent:
    assert sorted(shown["data"], key=lambda one: one[2]) == [("citygml/fine.gml", None, b"<fine/>"), ("citygml/\ufffd.gml", None, b"<one/>"),
                                                             ("citygml/\ufffd.gml", None, b"<two/>")]       # both files, each its own content
    assert not [args for args in asked if any("\ufffd" in str(arg) for arg in args)]            # no path of the sender's was asked of git again


def test_a_path_with_a_dot_or_dotdot_component_is_refused_by_the_gate_itself_without_the_citys_checks(tmp_path):
    repo, main = real_proposal(tmp_path, {b"citygml/../x.gml": b"<a/>", b"citygml/.GIT/b.gml": b"<b/>", b"citygml/ok.gml": b"<c/>"})
    found = receiving.inspect(repo, main, "ann", 21, [])                    # no `checks` anywhere: the kit alone
    assert sorted(found["problems"]) == sorted(publishable.refusal("plain-name", path=path) for path in ("citygml/../x.gml", "citygml/.GIT/b.gml"))


def test_a_commit_object_that_unpacks_huge_is_refused_before_it_is_read(tmp_path, monkeypatch):
    read = []
    real = receiving.commit
    monkeypatch.setattr(receiving, "commit", lambda repo, name: read.append(name) or real(repo, name))
    repo, main = real_proposal(tmp_path / "big", {b"citygml/a.gml": b"<a/>"}, message=b"Update\n\n" + b" " * (publishable.MAX_COMMIT + 1))     # a few hundred bytes in a bundle
    try:
        receiving.inspect(repo, main, "ann", 21, [])
        raise AssertionError("a commit of 256 KiB and more")
    except ValueError as told:
        assert str(told).startswith(receiving.REFUSED + "the proposal's commit is ") and "more than a commit of a proposal is" in str(told)
    assert read == []
    repo, main = real_proposal(tmp_path / "fine", {b"citygml/a.gml": b"<a/>"}, message=b"Update\n\n" + b" " * 100000)
    assert receiving.inspect(repo, main, "ann", 21, [])["problems"] == [] and len(read) == 1


def test_a_commit_object_of_a_stranger_is_taken_apart_in_time_linear_in_its_length():
    bounded.within(30, __name__, "a_commit_object_of_a_stranger_is_taken_apart_in_linear_time")


def a_commit_object_of_a_stranger_is_taken_apart_in_linear_time():
    n = 65000
    for line in ("<" * n, "<a>" * (n // 3), "x<" * (n // 2), "<" + "x" * n, "<x" * (n // 2), "<> 1" * (n // 4), " " * n + "<a> 1 +0000x", "a <" + "b> " * (n // 3)):
        receiving._WHO.fullmatch(line)
        receiving.commit_words(commit_object(more=f"author {line}\n".encode()))
    receiving.commit_words(b"tree " + b"a" * 40 + b"\ngpgsig x\n" + b" y\n" * 100000 + b"\n" + b"m")      # a header that goes on over many lines (a signature) is put together once, not once a line


def _fake_git(calls, fail):
    import types
    from shared.git_client import GitFault

    def fake(repo, *args, check=True, net=False):
        calls.append((args, net))
        if args[:1] == ("init",):
            os.makedirs(os.path.join(args[-1], "objects", "info"))
        if args[:2] == ("bundle", "list-heads"):
            if fail == "fault":
                raise GitFault("git bundle: no answer in time")
            if fail == "refuse":
                raise ValueError("git bundle: not a bundle")
        return types.SimpleNamespace(stdout="abc\n" if args[:1] == ("rev-parse",) else "abc refs/heads/x\n", returncode=0)
    return fake


def test_only_the_fetch_of_the_main_talks_to_github_and_the_bundle_is_fsck_checked(monkeypatch):
    calls = []
    monkeypatch.setattr(receiving, "git", _fake_git(calls, ""))
    monkeypatch.setattr(receiving, "inspect", lambda *_a: {"problems": []})
    with receiving.received("clone", {"cargo": b"", "head": "abc", "author": "a", "author_id": 1, "words": {"text": "", "title": ""}}):
        pass
    assert [args[0] for args, net in calls if net] == ["fetch"] and sum(net for _args, net in calls) == 1     # the one fetch of the city's main
    bundle = next(args for args, _net in calls if "fetch.fsckObjects=true" in args)
    assert "transfer.fsckObjects=true" in bundle and not any(net for args, net in calls if args is bundle)


def test_a_fault_of_git_is_an_error_that_closes_nothing_and_a_rejected_bundle_is_a_refusal(monkeypatch):
    from shared.git_client import GitFault
    got = {"cargo": b"", "head": "abc", "author": "a", "author_id": 1, "words": {"text": "", "title": ""}}
    monkeypatch.setattr(receiving, "git", _fake_git([], "fault"))
    try:
        with receiving.received("clone", got):
            raise AssertionError("received")
    except GitFault as fault:
        assert not str(fault).startswith(receiving.REFUSED)
    monkeypatch.setattr(receiving, "git", _fake_git([], "refuse"))
    try:
        with receiving.received("clone", got):
            raise AssertionError("received")
    except ValueError as refusal:
        assert str(refusal).startswith(receiving.REFUSED) and not isinstance(refusal, GitFault)
