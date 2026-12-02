# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""What a kit test needs of the computer it runs on, said in one place (the kit's own: the kit's tests import nothing
from the tools' tests).

needs(tool): a program (git) the CI runner has. A test that needs one and does not find it FAILS, naming it: a skip
would hide the test.

only_on(platform, why): a test that can only run on one kind of computer. It skips elsewhere with a message that names
where it runs, and it must be listed in ONLY_ON below.

listed_skip(test, why): a test that cannot run where the kit stands alone; it must be listed in ELSEWHERE below with
its reason. Both lists together are every test of the kit that may not run on a computer.
"""
from __future__ import annotations

import shutil
import sys

import pytest

# Every kit test that runs on one kind of computer only: (module.test, platform, why).
ONLY_ON: list = [
    ("test_git_client.test_the_program_is_named_in_one_place", "not-windows", "a shell script stands in for git"),
    ("test_git_client.test_a_git_that_does_not_answer_or_starts_not_is_a_fault_not_a_finding", "not-windows", "a shell script stands in for git"),
]

# Every kit test that skips where something beside the kit is missing: (module.test, why).
ELSEWHERE: list = [
    ("test_handover.test_the_toolss_login_pattern_accepts_what_the_kits_rule_accepts",
     "it compares the kit's login rule with the tools' accounts.py, which stands beside the kit only in the tools' repository"),
]

PLATFORMS = {
    "not-windows": ("macOS and Linux", lambda: sys.platform != "win32"),
}


def needs(tool: str) -> str:
    """The path of `tool` on PATH; fails the test when it is missing."""
    found = shutil.which(tool)
    if not found:
        raise AssertionError(f"this test needs {tool} on PATH (the CI runner has it)")
    return found


def _name(test) -> str:
    return test.__module__ + "." + test.__qualname__


def only_on(platform: str, why: str):
    """Decorator for a test that runs only on `platform` (a key of PLATFORMS); it must be listed in ONLY_ON with that platform."""
    where, here = PLATFORMS[platform]

    def mark(test):
        name = _name(test)
        if not any(entry[:2] == (name, platform) for entry in ONLY_ON):
            raise AssertionError(f"{name} runs on {where} only: list it in kit/tests/kit_machine.py ONLY_ON as ({name!r}, {platform!r}, ...)")
        return pytest.mark.skipif(not here(), reason=f"runs on {where} only ({why}); listed in kit/tests/kit_machine.py ONLY_ON")(test)
    return mark


def listed_skip(name: str) -> None:
    """Skip the running test `name` (module.test), which must be listed in ELSEWHERE; the message carries the listed reason."""
    why = [entry[1] for entry in ELSEWHERE if entry[0] == name]
    if not why:
        raise AssertionError(f"{name} skips: list it in kit/tests/kit_machine.py ELSEWHERE with its reason")
    pytest.skip(f"{why[0]}; listed in kit/tests/kit_machine.py ELSEWHERE")
