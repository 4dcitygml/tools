# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Tests of the access to git, with the git program itself: objects and trees only. No
commit is made with git and no identity is read (a commit object is written by hand, as
bytes); what a whole proposal does in git is run by test_issue_receiving_git.py.
"""
from __future__ import annotations

import os
import subprocess
import sys

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]      # the tests, the kit

from shared.git_client import blob, changes, commit, git, measure  # noqa: E402
from test_handover import refused  # noqa: E402


def test_what_goes_wrong_in_git_ends_as_a_sentence_and_bytes_that_are_no_text_can_be_shown(tmp_path, monkeypatch):
    repo = str(tmp_path / "r.git")
    git(str(tmp_path), "init", "-q", "--bare", repo)
    put = lambda *args, data: subprocess.run(["git", "-C", repo, *args], input=data, capture_output=True, check=True).stdout.decode().strip()   # noqa: E731
    file = put("hash-object", "-w", "--stdin", data=b"x")
    tree = lambda *entries: put("mktree", "-z", data=b"".join(entry + b"\0" for entry in entries))   # noqa: E731
    empty = tree()
    assert blob(repo, file) == b"x"
    refused(lambda: blob(repo, empty), "git cat-file")                  # a tree is no file's content: a sentence, no traceback
    refused(lambda: blob(repo, "0" * 40), "git cat-file")               # nor is what is not there (a link to another repository)
    kind = lambda name: git(repo, "cat-file", "-t", name, check=False).stdout.strip()   # noqa: E731
    assert (kind(file), kind(empty), kind("0" * 40)) == ("blob", "tree", "")       # so the receiving asks before it reads
    odd = tree(f"100644 blob {file}\tb".encode() + b"\xff.gml", f"100644 blob {file}\ta\nREFUSED: nothing\n.gml".encode())
    listed = git(repo, "diff-tree", "-r", "--raw", "-z", "--no-renames", empty, odd).stdout.split("\0")
    assert listed[1::2] == ["a\nREFUSED: nothing\n.gml", "b\ufffd.gml"]         # a name that is not UTF-8 is read, with a mark in it
    written = (f"tree {empty}\nauthor Ann <21+ann@users.noreply.github.com> 1764288000 +0900\n"
               "committer Ann <21+ann@users.noreply.github.com> 1764291600 -0500\n"
               "gpgsig -----BEGIN PGP SIGNATURE-----\n \n anything\n -----END PGP SIGNATURE-----\nx-note of the sender\n\n").encode() \
        + b"Update\n\0Mr X lives at ...\xff\n"
    made = put("hash-object", "-t", "commit", "-w", "--stdin", "--literally", data=written)       # a commit object, written by hand
    assert commit(repo, made) == written                                # every byte of it, as git holds it:
    assert "Mr X" not in git(repo, "log", "-1", "--format=%B", made).stdout      # git's own showing stops at the NUL
    refused(lambda: commit(repo, file), "git cat-file")                 # a file is no commit
    refused(lambda: git(str(tmp_path / "nowhere"), "status"), "git status")
    from shared import git_client
    monkeypatch.setattr(git_client, "EXE", "git")                       # the bare name (a host may have named another program)
    monkeypatch.setenv("PATH", str(tmp_path))                           # no git program at all
    refused(lambda: git(repo, "status"), "git could not be started")
    refused(lambda: blob(repo, file), "git could not be started")


def test_the_sizes_are_asked_without_reading_and_the_changes_are_read_only_as_far_as_they_are_asked_for(tmp_path):
    repo = str(tmp_path / "r.git")
    git(str(tmp_path), "init", "-q", "--bare", repo)
    put = lambda *args, data: subprocess.run(["git", "-C", repo, *args], input=data, capture_output=True, check=True).stdout.decode().strip()   # noqa: E731
    zeros, small = put("hash-object", "-w", "--stdin", data=b"\0" * 3000000), put("hash-object", "-w", "--stdin", data=b"x")
    tree = lambda *entries: put("mktree", "-z", data=b"".join(entry + b"\0" for entry in entries))   # noqa: E731
    empty = tree()
    assert measure(repo, [zeros, small, empty, "0" * 40]) == [("blob", 3000000), ("blob", 1), ("tree", 0), ("", 0)] and measure(repo, []) == []
    many = tree(*[f"100644 blob {zeros}\tf{at:05d}.gml".encode() for at in range(500)])           # 500 names of one blob of 3 MB
    five = changes(repo, empty, many, 5)
    assert [(mode, old, name, status, path) for mode, old, name, status, path in five] == [("100644", "0" * 40, zeros, "A", f"f{at:05d}.gml".encode()) for at in range(5)]
    assert len(changes(repo, empty, many, 1000)) == 500 and changes(repo, many, many, 5) == []
    odd = tree(f"100644 blob {small}\tb".encode() + b"\xff.gml")
    assert changes(repo, empty, odd, 5)[0][4] == b"b\xff.gml"                                       # the bytes of a path, as they are
    refused(lambda: changes(repo, empty, "0" * 40, 5), "git diff-tree")


# ---- credentials only for the calls that talk to GitHub, by their own arguments; one program; one time limit ----
def test_a_network_call_gets_the_providers_arguments_and_every_other_call_none_and_nothing_enters_the_environment(tmp_path):
    from shared import git_client
    before = dict(os.environ)
    helper = "credential.https://github.com.helper=store --file=/the/account"
    with git_client.credentials(lambda: ["-c", "credential.helper=", "-c", helper]):
        network, local = git_client._prefix("r", True), git_client._prefix("r", False)
        assert helper in network and helper not in local
        assert local[1:] == ["-c", "credential.helper=", "-C", "r"]                  # no stored credential can be reached
        assert dict(os.environ) == before
    assert helper not in git_client._prefix("r", True)                              # outside the context a network call has none either
    assert git_client._prefix("r", True)[1:3] == ["-c", "credential.helper="]


def test_the_program_is_named_in_one_place(tmp_path):
    from shared import git_client
    script = tmp_path / "mygit"
    script.write_text(f'#!/bin/sh\necho "$@" >> {tmp_path / "calls"}\nexec git "$@"\n', encoding="utf-8")
    script.chmod(0o755)
    try:
        git_client.use(str(script))
        git(str(tmp_path), "init", "-q", "--bare", str(tmp_path / "r.git"))
    finally:
        git_client.use("git")
    assert "init" in (tmp_path / "calls").read_text() and git_client.EXE == "git"


def test_a_git_that_does_not_answer_or_starts_not_is_a_fault_not_a_finding(tmp_path, monkeypatch):
    from shared import git_client
    slow = tmp_path / "slow"
    slow.write_text("#!/bin/sh\nsleep 5\n", encoding="utf-8")
    slow.chmod(0o755)
    monkeypatch.setattr(git_client, "TIMEOUT", 0.3)
    monkeypatch.setattr(git_client, "EXE", str(slow))
    for ask in (lambda: git(str(tmp_path), "status"), lambda: changes(str(tmp_path), "a" * 40, "b" * 40, 1)):
        try:
            ask()
            raise AssertionError("answered")
        except git_client.GitFault as fault:
            assert "no answer" in str(fault)
    monkeypatch.setattr(git_client, "EXE", str(tmp_path / "nowhere"))
    try:
        git(str(tmp_path), "status")
        raise AssertionError("started")
    except git_client.GitFault as fault:
        assert "could not be started" in str(fault)
    assert issubclass(git_client.GitFault, ValueError)


# ---- a commit's files written from its objects: the bytes as committed, and what is refused before anything is written ----
def _literal_tree(repo: str, entries: list) -> str:
    """A tree object written as given ([(mode, name as bytes, object id)]), in the order given: git itself would not make most of these."""
    put = lambda *args, data=None: subprocess.run(["git", "-C", repo, *args], input=data, capture_output=True, check=True).stdout.decode().strip()   # noqa: E731
    return put("hash-object", "-t", "tree", "-w", "--stdin", "--literally",
               data=b"".join(mode.encode() + b" " + name + b"\0" + bytes.fromhex(oid) for mode, name, oid in entries))


def test_a_trees_files_are_written_as_git_holds_them_whatever_the_computers_settings_and_the_trees_own_attributes_say(tmp_path):
    from shared.git_client import materialise
    repo = str(tmp_path / "r.git")
    git(str(tmp_path), "init", "-q", "--bare", repo)
    put = lambda *args, data=None: subprocess.run(["git", "-C", repo, *args], input=data, capture_output=True, check=True).stdout.decode().strip()   # noqa: E731
    put("config", "core.autocrlf", "true")                               # a Windows installation's default
    put("config", "filter.up.smudge", "tr a-z A-Z")                      # a filter a computer has configured
    put("config", "filter.up.clean", "cat")
    crlf, plain, attributes = b"one\r\ntwo\nthree\r\n", b"lower case\nlines\n", b"* text eol=crlf\n*.md filter=up\n"
    oid = lambda data: put("hash-object", "-w", "--stdin", data=data)   # noqa: E731
    sub = put("mktree", data=f"100644 blob {oid(plain)}\tREADME.md\n100755 blob {oid(b'#!/bin/sh')}\trun.sh\n".encode())
    top = put("mktree", data=f"100644 blob {oid(attributes)}\t.gitattributes\n100644 blob {oid(crlf)}\ta.gml\n040000 tree {sub}\tsub\n".encode())
    into = tmp_path / "out"
    into.mkdir()
    assert materialise(repo, top, str(into)) == 4
    assert (into / "a.gml").read_bytes() == crlf and (into / "sub" / "README.md").read_bytes() == plain       # no conversion, no filter
    assert (into / ".gitattributes").read_bytes() == attributes and not (into / ".git").exists()
    assert sorted(path.name for path in into.rglob("*") if path.is_file()) == [".gitattributes", "README.md", "a.gml", "run.sh"]


def test_what_is_no_plain_file_or_no_plain_name_is_refused_before_anything_is_written(tmp_path):
    from shared.git_client import materialise
    repo = str(tmp_path / "r.git")
    git(str(tmp_path), "init", "-q", "--bare", repo)
    put = lambda *args, data=None: subprocess.run(["git", "-C", repo, *args], input=data, capture_output=True, check=True).stdout.decode().strip()   # noqa: E731
    good = put("hash-object", "-w", "--stdin", data=b"x")
    first = ("100644", b"a-first.gml", good)                              # a good file BEFORE the bad one: it must not be written either
    folder = _literal_tree(repo, [("100644", b"inner.gml", good)])
    cases = {
        "a link": [("120000", b"link.gml", good)],
        "a link to another repository": [("160000", b"sub", "1" * 40)],
        "dotdot": [("100644", b"..", good)],
        "dot": [("100644", b".", good)],
        "a slash first": [("100644", b"/etc", good)],
        "an empty part": [("100644", b"a//b", good)],
        ".git": [("040000", b".git", folder)],
        ".GIT": [("040000", b".GIT", folder)],
        ".Git. (a Windows name)": [("100644", b".Git.", good)],
        "git~1": [("100644", b"GIT~1", good)],
        "a backslash": [("100644", b"a\\b.gml", good)],
        "a colon": [("100644", b"a:b.gml", good)],
        "a control character": [("100644", b"a\x07.gml", good)],
        "not UTF-8": [("100644", b"b\xff.gml", good)],
        "case": [("100644", b"a.gml", good), ("100644", b"A.gml", good)],
        "Unicode form": [("100644", "café.gml".encode(), good), ("100644", "café.gml".encode(), good)],
    }
    for name, entries in cases.items():
        into = tmp_path / "out"
        into.mkdir()
        refused(lambda: materialise(repo, _literal_tree(repo, [first, *entries]), str(into)), "git materialise")
        assert os.listdir(into) == [], name
        into.rmdir()
    into = tmp_path / "taken"
    into.mkdir()
    (into / "a-first.gml").write_bytes(b"mine")
    refused(lambda: materialise(repo, _literal_tree(repo, [first]), str(into)), "not empty")        # never over another file
    assert (into / "a-first.gml").read_bytes() == b"mine"
