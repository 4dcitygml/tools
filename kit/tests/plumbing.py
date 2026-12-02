# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Git's plumbing for the kit's tests that build repositories by hand: objects and trees only. No commit is made with
git and no identity is read: a commit object is written as bytes, with the invented author it names. The git run here
reads no configuration of the computer's (no global or system file), so a test sees the same git everywhere."""
from __future__ import annotations

import os
import subprocess
import types

from kit_machine import needs

ANN = b"Ann <21+ann@users.noreply.github.com> 1764288000 +0000"      # the invented proposer a test's commit objects name
_ALONE = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


def raw(repo, *args, data: bytes = b"") -> bytes:
    """What `git -C repo args` writes, as bytes; a failure raises."""
    return subprocess.run(["git", "-C", str(repo), *args], input=data, capture_output=True, check=True, env={**os.environ, **_ALONE}).stdout


def put(repo, *args, data: bytes = b"") -> str:
    """What `git -C repo args` writes, as text without the line end."""
    return raw(repo, *args, data=data).decode().strip()


def repository(path, bare: bool = False) -> str:
    """A new repository at `path` whose branch is `main` (whatever the computer's default); fails when git is missing."""
    needs("git")
    put(os.path.dirname(str(path)) or ".", "init", "-q", "-b", "main", *(["--bare"] if bare else []), str(path))
    return str(path)


def write_commit(repo, raw_commit: bytes) -> str:
    """Write a commit object, given as the bytes `git cat-file commit` returns, into the repository and give its id.
    No identity is read: what the object says of author and committer is its own."""
    return put(repo, "hash-object", "-t", "commit", "-w", "--stdin", data=raw_commit)


def commit(repo, tree: str, parents=(), message: bytes = b"Update\n", who: bytes = ANN) -> str:
    """A commit object of `tree` on `parents`, by `who` (author and committer), written by hand."""
    return write_commit(repo, b"tree " + tree.encode() + b"\n" + b"".join(b"parent " + p.encode() + b"\n" for p in parents if p)
                        + b"author " + who + b"\ncommitter " + who + b"\n\n" + message)


def literal_tree(repo, entries: list) -> str:
    """A tree object written as given ([(mode, name as bytes, object id)]), in the order given: git itself would not make most of these."""
    return put(repo, "hash-object", "-t", "tree", "-w", "--stdin", "--literally",
               data=b"".join((mode if isinstance(mode, bytes) else mode.encode()) + b" " + name + b"\0" + bytes.fromhex(oid) for mode, name, oid in entries))


def answer(out: str = "", code: int = 0):
    """What a stand-in for the kit's git gives back: the two fields of a finished git the kit reads."""
    return types.SimpleNamespace(stdout=out, returncode=code)


def staged_tree(repo) -> str:
    """The tree of a work tree's files as they are now (git add, then write-tree)."""
    put(repo, "add", ".")
    return put(repo, "write-tree")
