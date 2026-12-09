# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Test of the kit's folder rule: `interfaces/` and `shared/` read nothing of this work.
A file there imports the standard library and nothing else, so that every other folder
may read them and no two of them hold each other. The tests (`kit/tests/`) are exempt:
a test reads whatever it tests. No network, no git, no GitHub."""
from __future__ import annotations

import ast
import os
import sys

KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))      # the kit
READ_NOTHING = ("interfaces", "shared")


def _imports(path: str):
    """Every import of a file, wherever it stands in it: (line, the name imported)."""
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read(), path)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from ((node.lineno, alias.name) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            yield node.lineno, "." * node.level + (node.module or "")


def test_the_interfaces_and_the_shared_code_read_nothing_of_this_work():
    wrong, seen = [], 0
    for folder in READ_NOTHING:
        for name in sorted(os.listdir(os.path.join(KIT, folder))):
            if not name.endswith(".py"):
                continue
            seen += 1
            for line, read in _imports(os.path.join(KIT, folder, name)):
                if read.startswith(".") or read.split(".")[0] not in sys.stdlib_module_names:
                    wrong.append(f"kit/{folder}/{name}:{line} imports {read}")
    assert seen, "no file was looked at: the folders are not where this test looks for them"
    assert not wrong, "interfaces/ and shared/ import the standard library only: " + "; ".join(wrong)
