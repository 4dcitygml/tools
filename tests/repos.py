# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The one git repository of the tests, and the one git runner.

    repo = temp_repo(self, city=PLATEAU_CITY)       # a new repository in a folder removed after the test
    sha = repo.commit("Storeys 2 -> 3", {"tile.gml": text})
    repo.read("tile.gml", sha)

A repository made here gives its own commits an invented author in its own configuration (never
the global one: the test session's global file is empty, see conftest.py). git must be on PATH:
a test that needs it fails when it is missing (machine.require).
"""
from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

from tests.machine import require

AUTHOR = ("Test", "test@example.com")       # the invented author of a test repository's commits


def git(root, *args: str, input: "str | None" = None, check: bool = True, strip: bool = True) -> str:
    """git -C root <args> -> its output (without the closing blanks unless strip=False); a failure raises with
    git's own words."""
    done = subprocess.run([require("git"), "-C", str(root), *args], input=input, text=True,
                          capture_output=True)
    if check and done.returncode:
        raise AssertionError(f"git {' '.join(args)} failed ({done.returncode}): {done.stderr.strip()}")
    return done.stdout.strip() if strip else done.stdout


class GitRepo:
    """A git repository for one test: init with the invented author, write files, commit, read back.

    city: a 4dcitygml.json to commit first ("Declare the city"); files: more files for that first commit."""

    def __init__(self, root: Path, city: "dict | None" = None, files: "dict | None" = None):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.run("init", "-q", "-b", "main")
        self.run("config", "user.name", AUTHOR[0])
        self.run("config", "user.email", AUTHOR[1])
        first = dict(files or {})
        if city is not None:
            first["4dcitygml.json"] = city
        if first:
            self.commit("Declare the city", first)

    def run(self, *args: str, input: "str | None" = None) -> str:
        """git in this repository (see git())."""
        return git(self.root, *args, input=input)

    def write(self, files: dict) -> None:
        """Write files by path relative to the repository: str as UTF-8, bytes as they are, dict or list as JSON;
        None removes the file. Each is staged."""
        for rel, content in files.items():
            path = self.root / rel
            if content is None:
                self.run("rm", "-q", "--", rel)
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, (dict, list)):
                content = json.dumps(content)
            if isinstance(content, bytes):
                path.write_bytes(content)
            else:
                path.write_text(content, encoding="utf-8")
            self.run("add", "--", rel)

    def commit(self, message: str, files: "dict | None" = None) -> str:
        """Write `files` (see write) and commit what is staged with `message`; without files, what is staged, and
        an empty commit when nothing is. -> the new commit's id."""
        if files:
            self.write(files)
        self.run("commit", "-q", *(() if files else ("--allow-empty",)), "-m", message)
        return self.head()

    def commit_text(self, content: str, message: str, path: str = "tile.gml") -> str:
        """One file's new text, committed."""
        return self.commit(message, {path: content})

    def head(self, rev: str = "HEAD") -> str:
        return self.run("rev-parse", rev)

    def read(self, rel: str, rev: str = "HEAD") -> str:
        """A file's text as commit `rev` holds it."""
        return git(self.root, "show", f"{rev}:{rel}", strip=False)


def temp_repo(test, city: "dict | None" = None, files: "dict | None" = None) -> GitRepo:
    """A GitRepo in a new temporary folder that is removed when `test` (a unittest.TestCase) ends."""
    folder = tempfile.TemporaryDirectory()
    test.addCleanup(folder.cleanup)
    return GitRepo(Path(folder.name), city=city, files=files)
