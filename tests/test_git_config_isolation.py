# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""A git started from a test reads the tests' own configuration only (conftest.py): no system file,
no global file but the session's empty one, so no hooks or hooksPath of this computer run in a test.

No value of any configuration is printed or compared: only scopes, origins inside or outside the
session's folder, and the names of the hook files in a fresh repository."""
from __future__ import annotations

from pathlib import Path

from tests.repos import git


def test_a_git_started_from_a_test_sees_no_configuration_of_this_computer(git_session_dir, tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    session = Path(git_session_dir).resolve()

    # every entry: "<scope>\t<origin>\t<key>" (names only, no values)
    entries = [line.split("\t") for line in
               git(repo, "config", "--show-scope", "--show-origin", "--name-only", "--list").splitlines()]
    system = [e for e in entries if e[0] == "system"]
    assert not system, f"{len(system)} setting(s) come from the system git configuration"
    outside = [e for e in entries if e[0] == "global"
               and not Path(e[1].removeprefix("file:")).resolve().is_relative_to(session)]
    assert not outside, f"{len(outside)} global setting(s) come from a file outside the tests' own folder"
    assert not [e for e in entries if e[0] == "global"], "the tests' global git file is not empty"
    assert "core.hookspath" not in {e[-1].lower() for e in entries}, "a git started from a test has a core.hooksPath"

    hooks = Path(git(repo, "rev-parse", "--path-format=absolute", "--git-path", "hooks"))
    active = sorted(p.name for p in hooks.iterdir() if not p.name.endswith(".sample")) if hooks.is_dir() else []
    assert not active, f"a fresh repository of a test has active hooks: {active}"
