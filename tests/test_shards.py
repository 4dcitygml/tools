# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The shards of the suite (ci/test-shards.json) hold every test file exactly once, so a sharded run
leaves no file out; balancing keeps every file and puts the slowest first."""
from __future__ import annotations

import unittest

from tests.support import load_app

shards = load_app("test_shards", "ci/test_shards.py")


class TestShards(unittest.TestCase):
    def test_every_test_file_is_in_exactly_one_shard(self):
        self.assertEqual(shards.problems(), [])

    def test_balancing_keeps_every_file_once_and_spreads_the_time(self):
        files = shards.test_files()
        took = {f: 100.0 if i == 0 else 1.0 for i, f in enumerate(files)}
        out = shards.balance(took, 10)
        self.assertEqual(sorted(f for s in out for f in s), files)
        self.assertEqual([len(s) for s in out if files[0] in s], [1])   # the slow file has a shard of its own

    def test_times_are_read_from_pytest_durations(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "run.log"
            log.write_text("1.50s call     tests/test_a.py::T::t\n0.25s setup    tests/test_a.py::T::t\n2.00s call kit/tests/test_b.py::t\n", encoding="utf-8")
            self.assertEqual(dict(shards.durations([str(log)])), {"tests/test_a.py": 1.75, "kit/tests/test_b.py": 2.0})


if __name__ == "__main__":
    unittest.main()
