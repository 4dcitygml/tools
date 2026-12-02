#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The test suite in shards that run at the same time, each in its own process (ci/test-shards.json).

  python3 ci/test_shards.py list <n>            the test files of shard n (1-based), one per line
  python3 ci/test_shards.py check               every test file is in exactly one shard
  python3 ci/test_shards.py balance <log>...    shard again from pytest logs run with --durations=0

Every test file of tests/ and kit/tests/ is in exactly one shard; a new test file that is in none
makes `check` (and tests/test_shards.py) fail, so no file is left out of a sharded run. `balance`
puts the slowest files first, each into the shard with the least time so far; a file without a
time counts by its size."""
from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHARDS = ROOT / "ci" / "test-shards.json"
SECONDS_PER_LINE = 0.0165   # the suite's time over its lines in the last whole run (405 s, about 24,500 lines)


def test_files() -> list[str]:
    return sorted(p.relative_to(ROOT).as_posix() for d in ("tests", "kit/tests") for p in (ROOT / d).glob("test_*.py"))


def shards() -> list[list[str]]:
    return json.loads(SHARDS.read_text(encoding="utf-8"))["shards"]


def problems() -> list[str]:
    seen = defaultdict(list)
    for i, files in enumerate(shards(), 1):
        for f in files:
            seen[f].append(i)
    out = [f"{f}: in shards {ids}" for f, ids in sorted(seen.items()) if len(ids) > 1]
    out += [f"{f}: in no shard (add it to {SHARDS.relative_to(ROOT)})" for f in test_files() if f not in seen]
    out += [f"{f}: no such test file" for f in sorted(seen) if f not in test_files()]
    return out


def durations(logs: list[str]) -> dict[str, float]:
    """Seconds per test file from pytest's --durations lines ("1.23s call tests/x.py::T::t")."""
    took = defaultdict(float)
    for log in logs:
        for m in re.finditer(r"^([0-9.]+)s (?:call|setup|teardown)\s+([^:\s]+)::", Path(log).read_text(encoding="utf-8"), re.M):
            took[m.group(2)] += float(m.group(1))
    return took


def balance(took: dict[str, float], n: int) -> list[list[str]]:
    weight = {f: took.get(f) or len((ROOT / f).read_text(encoding="utf-8").splitlines()) * SECONDS_PER_LINE for f in test_files()}
    out, load = [[] for _ in range(n)], [0.0] * n
    for f in sorted(weight, key=lambda f: (-weight[f], f)):
        i = load.index(min(load))
        out[i].append(f)
        load[i] += weight[f]
    return [sorted(s) for s in out]


def main(argv: list[str]) -> int:
    if argv[:1] == ["list"] and len(argv) == 2:
        print("\n".join(shards()[int(argv[1]) - 1]))
        return 0
    if argv == ["check"]:
        found = problems()
        print("\n".join(found) or f"{len(shards())} shards, {len(test_files())} test files, each once")
        return 1 if found else 0
    if argv[:1] == ["balance"] and len(argv) > 1:
        data = json.loads(SHARDS.read_text(encoding="utf-8"))
        data["shards"] = balance(durations(argv[1:]), len(data["shards"]))
        SHARDS.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
