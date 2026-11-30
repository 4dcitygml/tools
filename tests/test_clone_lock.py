# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""One lock for git's work in a clone, between the hub's sync and both editors (D18, S18).

The three are separate processes on one working tree. Each used to lock only itself, so a
send could check out its branch while the sync merged main, or while the other editor sent.
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
import textwrap
import threading
import unittest
from pathlib import Path

from tests.support import REPO_ROOT

import git_sync   # noqa: E402  (tests.support puts tools/ on sys.path)

# holds the clone's lock until told to let go, and leaves a mark just before it does (still holding it): whoever takes the lock
# after it finds the mark, whoever took it while it was held does not. No clock decides the result.
HOLDER = textwrap.dedent("""
    import sys
    from pathlib import Path
    sys.path.insert(0, {tools!r})
    import git_sync
    with git_sync.clone_lock({clone!r}):
        print("held", flush=True)
        sys.stdin.readline()
        Path({mark!r}).write_text("about to let go")
    print("released", flush=True)
""")


class TestCloneLock(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.clone = Path(self.temp.name) / "clone"
        (self.clone / ".git").mkdir(parents=True)

    def tearDown(self):
        self.temp.cleanup()

    def test_another_process_waits_for_the_lock(self):
        # the other editor, or the hub's sync, as a second process holding the clone's lock
        mark = Path(self.temp.name) / "holder-lets-go"
        holder = subprocess.Popen(
            [sys.executable, "-c", HOLDER.format(tools=str(REPO_ROOT / "tools"), clone=str(self.clone), mark=str(mark))],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        # the other process is told to let go a moment after this one asks for the lock; the moment only gives a lock that
        # does not wait the chance to be taken first (a slow computer can hide that defect, never fail a working lock)
        let_go = threading.Timer(0.5, lambda: (holder.stdin.write("go\n"), holder.stdin.flush()))
        try:
            self.assertEqual(holder.stdout.readline().strip(), "held")
            let_go.start()
            with git_sync.clone_lock(self.clone):
                taken_after_release = mark.exists()
            self.assertTrue(taken_after_release, "the lock was taken while the other process still held it")
            self.assertEqual(holder.stdout.readline().strip(), "released")
        finally:
            let_go.cancel()
            if let_go.is_alive():
                let_go.join(10)
            holder.stdin.close()
            holder.wait(10)
        self.assertTrue((self.clone / ".git" / "citygml.lock").exists())

    def test_the_holding_thread_may_take_it_again(self):
        # send_proposal holds it and _fresh_pr_base may sync main inside the same send
        with git_sync.clone_lock(self.clone):
            with git_sync.clone_lock(self.clone):
                pass
        with git_sync.clone_lock(self.clone):   # released completely afterwards
            pass

    def test_every_writer_takes_it(self):
        attr_src = (REPO_ROOT / "tools/attr_editor/app.py").read_text(encoding="utf-8")
        self.assertNotIn("_git_lock", attr_src)
        send = attr_src[attr_src.index("    def send_proposal("):attr_src.index("    def create_pr(")]
        # the lock first, then the one-account pin (D-3c6, B04)
        self.assertIn("with git_sync.clone_lock(self.root), self._one_account():", send)
        sync = (REPO_ROOT / "tools/git_sync.py").read_text(encoding="utf-8")
        body = sync[sync.index("def sync_main("):]
        self.assertIn("with clone_lock(root):", body[:body.index('run("merge", "--ff-only"')])
        body = sync[sync.index("def origin_to_city("):]                     # the hub's one write (v2 clones)
        self.assertIn("with clone_lock(root):", body[:body.index('"set-url"')])


if __name__ == "__main__":
    unittest.main()
