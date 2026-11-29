# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Git's plumbing for the tests that write commits by hand."""
from __future__ import annotations

import subprocess


def write_commit(repo: str, raw: bytes) -> str:
    """Write a commit object, given as the bytes `git cat-file commit` returns, into the repository and give its id.
    No identity is read: what the object says of author and committer is its own."""
    return subprocess.run(["git", "-C", str(repo), "hash-object", "-t", "commit", "-w", "--stdin"], input=raw, capture_output=True, check=True).stdout.decode("ascii").strip()
