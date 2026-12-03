# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""What a test needs of the computer it runs on, said in one place.

require(tool): a program (git, node, jq, openssl) or a Python module (pyproj) the CI runner has. A
test that needs one and does not find it FAILS, naming it: a skip would hide the test (rule 12).

only_on(platform, why): a test that can only run on one kind of computer (macOS, Windows, or any
but Windows). It skips elsewhere with a message that names where it runs, and it must be listed in
ONLY_ON below, so the reply of a run can name every test that did not run on that computer.
"""
from __future__ import annotations

import importlib.util
import shutil
import sys
import unittest

PYTHON_MODULES = ("pyproj",)      # needed as an importable module, not as a program on PATH

# Every test that runs on one kind of computer only: (test, platform, where it runs). `test` is
# "<module>.<class>" or "<module>.<class>.<method>" (module without the tests. prefix).
ONLY_ON: list = [
    ("test_city_logo.TestResolveLogo.test_symlink_escaping_root_rejected", "not-windows",
     "a symbolic link needs a privilege on Windows"),
    ("test_hub_older.TestOurs.test_a_linked_folder_names_the_same_tools_folder_on_either_side", "not-windows",
     "a symbolic link needs a privilege on Windows"),
    ("test_https_certificates.TestCertificateSelection.test_macos_roots_work_with_the_reported_empty_python_store",
     "macos", "reads the macOS system root bundle"),
    ("test_https_certificates.TestCertificateSelection.test_existing_roots_are_kept", "macos",
     "reads the macOS system root bundle"),
    ("test_https_certificates.TestPublicCertificateReport.test_report_uses_numeric_release_and_macos_fallback_counts",
     "macos", "reads the macOS system root bundle"),
    ("test_install_launcher.TestLauncher", "macos", "the per-user launcher is the macOS one"),
    ("test_runtime_copy_files.TestTheCopiesArePrivate", "not-windows", "Windows keeps its default access rules"),
    ("test_shortcuts.TestMacApp", "macos", "a macOS .app bundle"),
    ("test_shortcuts.TestMacLaunchRuns", "macos", "a macOS .app bundle run through open and Terminal"),
]

PLATFORMS = {
    "macos": ("macOS", lambda: sys.platform == "darwin"),
    "windows": ("Windows", lambda: sys.platform == "win32"),
    "not-windows": ("macOS and Linux", lambda: sys.platform != "win32"),
}


def require(tool: str) -> str:
    """The path of `tool` on PATH (or the module's origin for a Python module); fails the test when it is missing."""
    if tool in PYTHON_MODULES:
        spec = importlib.util.find_spec(tool)
        if spec is None:
            raise AssertionError(f"this test needs {tool} installed (the CI runner has it)")
        return spec.origin or tool
    found = shutil.which(tool)
    if not found:
        raise AssertionError(f"this test needs {tool} on PATH (the CI runner has it)")
    return found


def _name(obj) -> str:
    return obj.__module__.removeprefix("tests.") + "." + obj.__qualname__


def only_on(platform: str, why: str):
    """Decorator for a test class or method that runs only on `platform` (a key of PLATFORMS). It must be
    listed in ONLY_ON with the same platform: an unlisted one is refused when the test module is read."""
    where, here = PLATFORMS[platform]

    def mark(obj):
        name = _name(obj)
        if not any(entry[0] == name and entry[1] == platform for entry in ONLY_ON):
            raise AssertionError(f"{name} runs on {where} only: list it in tests/machine.py ONLY_ON "
                                 f"as ({name!r}, {platform!r}, ...)")
        return unittest.skipUnless(here(), f"runs on {where} only ({why}); listed in tests/machine.py ONLY_ON")(obj)
    return mark
