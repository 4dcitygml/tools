# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""scripts/repo_git.py: blob(), the one `git show <sha>:<path>` of the scripts (A9)."""
from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts import repo_git


class TestBlob(unittest.TestCase):
    def test_bytes_at_the_commit_or_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            run = lambda *a: subprocess.run(["git", "-C", tmp, *a], check=True, capture_output=True)
            run("init", "-q")
            (repo / "a.gml").write_bytes(b"<a/>\n")
            run("add", "a.gml")
            run("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "a")
            (repo / "a.gml").write_bytes(b"changed in the working tree")
            self.assertEqual(repo_git.blob(repo, "HEAD", "a.gml"), b"<a/>\n")
            self.assertIsNone(repo_git.blob(repo, "HEAD", "missing.gml"))
            self.assertIsNone(repo_git.blob(repo, "0" * 40, "a.gml"))


class TestTheGitProgram(unittest.TestCase):
    """#115 R2: where the tools ship their own git (Windows) a bare `git` is not on the PATH; the program is named in one
    place, `repo_git.EXE`, which the host sets with `use`, and judge_change.py runs the same one."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.log = Path(self.tmp.name) / "calls.log"
        self.exe = Path(self.tmp.name) / "my-git"
        self.exe.write_text(f'#!/bin/sh\necho "$@" >> {self.log}\ncase "$*" in *worktree*) exit 1;; esac\nexec git "$@"\n')
        self.exe.chmod(0o755)
        self.addCleanup(repo_git.use, repo_git.EXE)
        self.addCleanup(self.tmp.cleanup)

    def test_the_scripts_run_the_program_the_host_named(self):
        repo_git.use(str(self.exe))
        self.assertEqual(repo_git.git(self.tmp.name, "--version", strip=True)[:3], "git")
        self.assertIn("--version", self.log.read_text())
        repo_git.use(None)
        self.assertEqual(repo_git.EXE, "git")

    def test_judge_change_runs_that_program_too(self):
        from scripts import judge_change
        repo_git.use(str(self.exe))
        with self.assertRaises(subprocess.CalledProcessError):
            judge_change.judge_commit(self.tmp.name, "HEAD", "HEAD")
        self.assertIn("worktree add", self.log.read_text())
        self.assertEqual(judge_change.Analysis.__init__.__globals__["repo_git"].EXE, str(self.exe))


class TestJudgeCommitSaysWhetherItIsAProposal(unittest.TestCase):
    def test_as_proposal_reaches_the_judgement(self):
        from unittest import mock
        from scripts import judge_change
        with mock.patch.object(judge_change.subprocess, "run"), mock.patch.object(judge_change, "judge", return_value=[]) as judged:
            judge_change.judge_commit("repo", "HEAD", "HEAD")
            judge_change.judge_commit("repo", "HEAD", "HEAD", as_proposal=True)
        self.assertEqual([c.kwargs["as_proposal"] for c in judged.call_args_list], [False, True])


class TestPaths(unittest.TestCase):
    """W3: the names git lists are the names, not git's quoted form (non-ASCII, a quote, a backslash)."""

    NAMES = ["data/é.gml", "data/東京.gml", 'data/a"b.gml', "data/c\\d.gml", "data/plain.gml"]

    def test_a_listed_name_is_the_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            run = lambda *a: subprocess.run(["git", "-C", tmp, *a], check=True, capture_output=True)
            run("init", "-q")
            run("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "--allow-empty", "-m", "empty")
            (repo / "data").mkdir()
            for name in self.NAMES:
                (repo / name).write_text("<a/>")
            run("add", "-A")
            run("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "add")
            self.assertEqual(repo_git.changed(repo, "HEAD"), sorted(self.NAMES))
            self.assertEqual(repo_git.changed(repo, "HEAD~1", "HEAD", suffix=".gml"), sorted(self.NAMES))
            self.assertEqual(sorted(repo_git.paths(repo, "ls-tree", "-r", "--name-only", "HEAD")), sorted(self.NAMES))


if __name__ == "__main__":
    unittest.main()
