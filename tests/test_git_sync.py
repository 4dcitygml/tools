#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""tools/git_sync.py: one ls-remote round trip, fetch only when main moved, no
wall-clock cut-off, fail-open, never discard local work."""
from __future__ import annotations

import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from tests import support
from tests.repos import AUTHOR, GitRepo, git

gs = support.load_app("git_sync", "tools/git_sync.py")


class TestSyncMain(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.up = tmp / "upstream.git"
        self.work = GitRepo(tmp / "work", files={"a.txt": "1\n"}).root
        git(tmp, "clone", "-q", "--bare", str(self.work), str(self.up))
        self.clone = tmp / "clone"
        git(tmp, "clone", "-q", str(self.up), str(self.clone))
        git(self.clone, "config", "user.name", AUTHOR[0])
        git(self.clone, "config", "user.email", AUTHOR[1])

    def tearDown(self):
        self._tmp.cleanup()

    def _push(self, text):
        (self.work / "a.txt").write_text(text)
        git(self.work, "commit", "-qam", text)
        git(self.work, "push", "-q", str(self.up), "main")

    def test_up_to_date_needs_no_fetch(self):
        result = gs.sync_main(self.clone, str(self.up), None)
        self.assertEqual(result["state"], "up-to-date")

    def test_fast_forward(self):
        self._push("2\n")
        result = gs.sync_main(self.clone, str(self.up), None)
        self.assertEqual(result["state"], "updated")
        self.assertEqual((self.clone / "a.txt").read_text(), "2\n")
        self.assertEqual(result["head"], git(self.clone, "rev-parse", "HEAD"))

    def test_diverged_upstream_is_followed(self):
        # practice repositories rewrite main; the local mirror follows (old state stays in reflog)
        git(self.clone, "commit", "-q", "--allow-empty", "-m", "local drift")
        self._push("3\n")
        result = gs.sync_main(self.clone, str(self.up), None)
        self.assertEqual(result["state"], "updated")
        self.assertEqual((self.clone / "a.txt").read_text(), "3\n")

    def test_dirty_tree_is_never_overwritten(self):
        (self.clone / "a.txt").write_text("my edit\n")
        self._push("4\n")
        result = gs.sync_main(self.clone, str(self.up), None)
        self.assertEqual(result["state"], "dirty")
        self.assertEqual((self.clone / "a.txt").read_text(), "my edit\n")

    def test_the_clones_state_has_one_owner_and_the_sync_reads_it(self):
        (self.clone / "b.txt").write_text("not tracked\n")
        self.assertEqual(gs.runtime.clone_state(self.clone), {"branch": "main", "dirty": ["?? b.txt"], "tracked": False})
        self._push("6\n")
        self.assertEqual(gs.sync_main(self.clone, str(self.up), None)["state"], "updated")   # an untracked file does not stop it
        (self.clone / "a.txt").write_text("my edit\n")
        state = gs.runtime.clone_state(self.clone)
        self.assertEqual((state["branch"], len(state["dirty"]), state["tracked"]), ("main", 2, True))
        self._push("7\n")
        self.assertEqual(gs.sync_main(self.clone, str(self.up), None)["state"], "dirty")

    def test_unreachable_upstream_is_offline_not_error(self):
        result = gs.sync_main(self.clone, str(self.clone.parent / "nope"), None)
        self.assertEqual(result["state"], "offline")

    def test_not_a_clone(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(gs.sync_main(d, str(self.up), None)["state"], "not-a-clone")

    def test_background_sync_reports_state(self):
        self._push("5\n")
        bg = gs.BackgroundSync(self.clone, lambda: str(self.up), lambda: None).start()
        self.assertTrue(bg.done.wait(30))
        self.assertEqual(bg.state["state"], "updated")
        self.assertIsNotNone(bg.state["finished"])

    def test_low_speed_args_are_git_config_not_a_wall_clock(self):
        calls = []
        real = gs.runtime.git

        def record(root, *args, **kw):
            calls.append((args, kw))
            return real(root, *args, **kw)
        self._push("two")
        with patch.object(gs.runtime, "git", record):
            gs.sync_main(self.clone, str(self.up), None)
        args, kw = next(c for c in calls if "fetch" in c[0])
        self.assertIn("http.lowSpeedLimit=1000", args)
        self.assertIn("http.lowSpeedTime=30", args)
        self.assertLess(args.index("http.lowSpeedTime=30"), args.index("fetch"))
        self.assertEqual((kw["net"], kw["timeout"]), (True, None))   # the network command, no wall clock



class TestTheFetchedCommit(TestSyncMain):
    """D-3c7: the sync merged FETCH_HEAD, which another process's fetch (an editor's, outside the
    clone's lock) may overwrite between the fetch and the merge; D-3c8: its own runner decoded
    without errors="replace". It merges the commit ls-remote named and runs git through runtime."""

    def test_an_overwritten_fetch_head_does_not_matter(self):
        old = git(self.clone, "rev-parse", "HEAD")
        self._push("newer")
        new = git(self.work, "rev-parse", "HEAD")
        real = gs._fetch

        def fetch_then_overwritten(root, url, sha, store=None, log=None):
            got = real(root, url, sha, store, log)
            (Path(root) / ".git" / "FETCH_HEAD").write_text(f"{old}\t\tbranch 'main' of elsewhere\n")
            return got
        with patch.object(gs, "_fetch", fetch_then_overwritten):
            result = gs.sync_main(self.clone, str(self.up), None)
        self.assertEqual((result["state"], git(self.clone, "rev-parse", "main")), ("updated", new))

    def test_one_runner(self):
        src = (Path(gs.__file__)).read_text(encoding="utf-8")
        self.assertNotIn("FETCH_HEAD\"", src)
        self.assertEqual(src.count("subprocess.run("), 0)   # runtime.git; the clone's progress stream is Popen


class TestCloneProgress(unittest.TestCase):
    """The setup screen shows what was measured: the bytes that arrived (the destination's .git/objects), then the
    bytes written (the working folder) beside git's own count of files; a sign of work that moves only when a poll
    found growth, and after STALL seconds without any, that the screen waits. Sizes and the clock are injected."""

    # a stand-in for git: its last argument is the destination, as in `git clone ... <url> <dest>`
    GIT_TALK = ("import sys, pathlib; w = sys.stdout.write; dest = pathlib.Path(sys.argv[-1]); "
                "(dest / '.git' / 'objects').mkdir(parents=True); "
                "w('Cloning into x...\\n'); "
                "w('Receiving objects:  10% (100/1000)\\r'); "
                "w('Empfange Objekte:  45% (450/1000), 12.30 MiB | 2.00 MiB/s\\r'); "
                "w('Resolving deltas: 100% (5/5), done.\\n'); ")
    GIT_WRITES = "(dest / 'a.gml').write_text('x'); w('Aktualisiere Dateien:  40% (2/5)\\r')"

    def polled(self, sizes, clock):
        """A clone job that runs (no git started), its destination and the sizes it is given, one per measure."""
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        asked = []

        def size(root, skip=()):
            asked.append((Path(root).relative_to(t.name).as_posix(), skip))
            return next(sizes)
        job = gs.CloneJob(lambda event, **p: event, lambda: [], lambda: True, clock=clock, size=size)
        job.dest, job.running = str(Path(t.name) / "dest"), True
        (Path(job.dest) / ".git" / "objects").mkdir(parents=True)
        return job, asked

    def ran(self, talk):
        """The clone job after the stand-in for git said `talk` and ended."""
        job = gs.CloneJob(lambda event, **p: event, lambda: [sys.executable, "-c", talk], lambda: True)
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        before = set(threading.enumerate())
        job.start("file:///nowhere", str(Path(t.name) / "dest"))
        for clone in [c for c in threading.enumerate() if c not in before and c.name == "citygml-clone"]:
            clone.join(30)                                 # the clone's own thread ends: no polling, no pause
            self.assertFalse(clone.is_alive(), "the clone thread did not end within 30 s")
        return job

    def test_a_folders_size_is_its_files_without_the_skipped_folders(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            (root / ".git" / "objects" / "pack").mkdir(parents=True)
            (root / ".git" / "objects" / "pack" / "tmp_pack_1").write_bytes(b"p" * 700)
            (root / "udx" / "bldg").mkdir(parents=True)
            (root / "udx" / "bldg" / "a.gml").write_bytes(b"g" * 50)
            (root / "4dcitygml.json").write_bytes(b"{}")
            self.assertEqual(gs.folder_size(root / ".git" / "objects"), 700)
            self.assertEqual(gs.folder_size(root, skip=(".git",)), 52)
            self.assertEqual(gs.folder_size(root / "not there"), 0)

    def test_receiving_shows_the_objects_size_and_the_sign_moves_only_with_growth(self):
        now = [0.0]
        job, asked = self.polled(iter([0, 100, 100, 250]), lambda: now[0])
        got = [job.state()["progress"] for _ in range(4)]
        self.assertEqual(asked, [("dest/.git/objects", ())] * 4)
        self.assertEqual([(p["step"], p["bytes"], p["ticks"]) for p in got], [(1, 0, 0), (1, 100, 1), (1, 100, 1), (1, 250, 2)])
        self.assertEqual([(p["waiting"], p["files"]) for p in got], [(False, None)] * 4)

    def test_after_the_stall_time_without_growth_the_screen_is_told_it_waits_until_data_arrives_again(self):
        now = [0.0]
        job, _ = self.polled(iter([100, 100, 100, 101]), lambda: now[0])
        waits = []
        for at in (1.0, gs.STALL + 0.5, gs.STALL + 1.0, gs.STALL + 3.0):   # growth at 1.0, none until STALL + 3.0
            now[0] = at
            waits.append(job.state()["progress"]["waiting"])
        self.assertEqual(waits, [False, False, True, False])

    def test_writing_shows_the_working_folders_size_and_is_itself_a_step_forward(self):
        now = [0.0]
        job, asked = self.polled(iter([900, 40, 40, 40]), lambda: now[0])
        first = job.state()["progress"]
        (Path(job.dest) / "a.gml").write_text("x")           # git began to write the files
        second, third = job.state()["progress"], job.state()["progress"]
        self.assertEqual([(p["step"], p["bytes"], p["ticks"]) for p in (first, second, third)], [(1, 900, 1), (2, 40, 2), (2, 40, 2)])
        job.files = {"percent": 40, "done": 2, "total": 5}   # git's count went on although the bytes did not
        fourth = job.state()["progress"]
        self.assertEqual(asked, [("dest/.git/objects", ())] + [("dest", (".git",))] * 3)
        self.assertEqual(fourth, {"step": 2, "bytes": 40, "ticks": 3, "waiting": False,
                                                   "files": {"percent": 40, "done": 2, "total": 5}})

    def test_a_slow_walk_of_the_working_folder_is_not_repeated_at_once(self):
        now, walks = [0.0], []

        def slow(root, skip=()):
            walks.append(now[0])
            now[0] += 2.0                                    # one walk takes 2 s
            return 10 * len(walks)
        job = gs.CloneJob(lambda event, **p: event, lambda: [], lambda: True, clock=lambda: now[0], size=slow)
        with tempfile.TemporaryDirectory() as t:
            job.dest, job.running = t, True
            (Path(t) / "a.gml").write_text("x")
            sizes = []
            for at in (0.0, 4.0, 9.0, 10.0, 13.0):           # the walk at 0 took 2 s: the next one is due at 10
                now[0] = at
                sizes.append(job.state()["progress"]["bytes"])
        self.assertEqual((walks, sizes), ([0.0, 10.0], [10, 10, 10, 20, 20]))
        self.assertEqual(gs.WALK_MAX_PAUSE, 10)

    def test_gits_ratio_counts_only_while_files_are_written(self):
        # "Receiving objects" and "Resolving deltas" carry a ratio too (git translates the words): none of them is the
        # files' ratio, which is the one git prints once the working folder holds a file
        self.assertIsNone(self.ran(self.GIT_TALK).files)
        job = self.ran(self.GIT_TALK + self.GIT_WRITES)
        self.assertEqual(job.files, {"percent": 40, "done": 2, "total": 5})
        state = job.state()
        self.assertEqual((state["done"], state["progress"], state["log"][0]), (True, {"step": 3}, "start"))

    def test_nothing_is_shown_before_a_clone_started(self):
        job = gs.CloneJob(lambda event, **p: event, lambda: [], lambda: True)
        self.assertIsNone(job.state()["progress"])

class TestTheCloneTakesTheLatestFiles(unittest.TestCase):
    """A city's clone takes every commit but only main's latest files; bringing it up to date later brings the new
    files whole, so they are there when the city's copy is gone."""

    def test_only_the_latest_files_arrive_and_updates_arrive_whole(self):
        from tests.machine import require
        with tempfile.TemporaryDirectory() as t:
            tmp = Path(t)
            work = GitRepo(tmp / "work", files={"a.txt": "1\n"})
            first_blob = work.run("rev-parse", "HEAD:a.txt")
            work.commit_text("2\n", "two", "a.txt")
            up = tmp / "upstream.git"
            git(tmp, "clone", "-q", "--bare", str(work.root), str(up))
            git(up, "config", "uploadpack.allowFilter", "true")   # as GitHub's server does
            job = gs.CloneJob(lambda event, **p: event, lambda: [require("git")], lambda: True)
            before = set(threading.enumerate())
            job.start(up.as_uri(), str(tmp / "clone"))
            for clone in [c for c in threading.enumerate() if c not in before and c.name == "citygml-clone"]:
                clone.join(30)
                self.assertFalse(clone.is_alive(), "the clone thread did not end within 30 s")
            self.assertTrue(job.state()["done"], job.state())
            clone = tmp / "clone"
            missing = git(clone, "rev-list", "--objects", "--missing=print", "HEAD").split()
            self.assertIn(f"?{first_blob}", missing, "the first commit's file was downloaded: the clone is whole")
            self.assertEqual(git(clone, "config", "--get", "remote.origin.partialclonefilter", check=False), "",
                             "the clone keeps a filter, so a later fetch would leave the new files on the server")

            work.commit_text("3\n", "three", "a.txt")
            git(work.root, "push", "-q", str(up), "main")
            git(clone, "config", "user.name", AUTHOR[0])
            git(clone, "config", "user.email", AUTHOR[1])
            self.assertEqual(gs.sync_main(clone, up.as_uri(), None)["state"], "updated")
            up.rename(tmp / "gone.git")                                  # no later fetch can reach it any more
            self.assertEqual((clone / "a.txt").read_text(), "3\n")
            self.assertEqual(git(clone, "show", "HEAD:a.txt"), "3", "the update's file did not arrive whole")


class TestOneGitProgram(unittest.TestCase):
    """The tools name their git in one place (runtime.git_exe); the kit's and the scripts' own runners, kept for the
    city's workflows, are handed the same program, under both names the scripts are imported by."""

    def runners(self):
        import repo_git
        from scripts import repo_git as scripts_repo_git
        from shared import git_client
        return [git_client.EXE, repo_git.EXE, scripts_repo_git.EXE]

    def test_the_kit_and_the_scripts_run_the_tools_git(self):
        with tempfile.TemporaryDirectory() as d:
            bundled = Path(d) / "PortableGit" / "cmd" / ("git.exe" if gs.runtime.WINDOWS else "git")
            bundled.parent.mkdir(parents=True)
            bundled.write_text("")
            try:
                with patch.object(gs.runtime, "SHARED_DIR", Path(d)):
                    support.reset_git(gs.runtime)
                    self.assertEqual(self.runners(), [str(bundled)] * 3)
            finally:
                support.reset_git(gs.runtime)
        self.assertEqual(self.runners(), [gs.runtime.git_exe() or "git"] * 3)

    def test_without_git_no_program_is_started_and_the_callers_answer_as_before(self):
        with tempfile.TemporaryDirectory() as d, patch.object(gs.runtime, "git_exe", return_value=None), \
                patch.object(gs.runtime.subprocess, "run", side_effect=AssertionError("a program was started")) as run:
            with self.assertRaises(FileNotFoundError):
                gs.runtime.git(d, "status")
            self.assertEqual(gs.runtime.git_output(d, "status"), "", "git_output answers '' without git")
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
