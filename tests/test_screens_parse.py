#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Every script written into a screen's HTML parses. The English text of a screen sits in its
scripts as the default next to each key, inside quotes; an apostrophe in a new sentence
("the city's ...") ended a single-quoted string and stopped the whole screen. Only a test that
runs that screen's script would notice, and not every screen has one, so each inline script is
handed to Node's own syntax check."""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCREENS = sorted(ROOT.glob("tools/**/*.html"))
INLINE = re.compile(r"<script(?![^>]*\bsrc=)([^>]*)>(.*?)</script>", re.S)


class TestTheScreensScriptsParse(unittest.TestCase):

    def test_there_are_screens_to_check(self):
        self.assertGreaterEqual(len(SCREENS), 7, "the screens of the hub and the editors were not found")

    def test_every_inline_script_of_every_screen_parses(self):
        node = shutil.which("node")
        if not node:
            raise unittest.SkipTest("Node.js is required")
        with tempfile.TemporaryDirectory() as tmp:
            for screen in SCREENS:
                for n, (attrs, body) in enumerate(INLINE.findall(screen.read_text(encoding="utf-8"))):
                    if "json" in attrs or "importmap" in attrs:
                        continue
                    name = screen.relative_to(ROOT).as_posix()
                    with self.subTest(screen=name, script=n):
                        path = Path(tmp, f"script{n}" + (".mjs" if "module" in attrs else ".js"))
                        path.write_text(body, encoding="utf-8")
                        done = subprocess.run([node, "--check", str(path)], capture_output=True, text=True, timeout=60)
                        where = "\n".join(done.stderr.splitlines()[1:3])
                        self.assertEqual(done.returncode, 0, f"{name}, script {n} does not parse:\n{where}")


if __name__ == "__main__":
    unittest.main()
