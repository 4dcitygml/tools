# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""A time bound for a test that guards against a pattern a stranger can make run for days. A test that times itself
afterwards does not fail when the pattern is wrong, it hangs (a regex that is quadratic in a long run of letters took
more than six CPU minutes); this runs the guard in a child interpreter that is killed at the bound, standard library
only and no plugin. The guard is a function of a test module that takes no arguments and asserts what it must."""
from __future__ import annotations

import os
import subprocess
import sys

TESTS = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.dirname(TESTS)


def within(seconds: float, module: str, function: str) -> None:
    """Run `function` of the test module `module` in a fresh interpreter; AssertionError when it ends with an error or does not end in
    `seconds` (the child is killed then). The bound is of the whole child, its start included, so it is generous: the guards take under a second."""
    code = f"import sys; sys.path[:0] = [{TESTS!r}, {KIT!r}]; import {module}; {module}.{function}()"
    try:
        done = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, timeout=seconds)
    except subprocess.TimeoutExpired:
        raise AssertionError(f"{module}.{function} did not end in {seconds} seconds and was killed: a pattern that is not linear in the length of what it reads") from None
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")[-3000:]
