#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The reason section of a proposal's text and whether it is filled in (Exchange Contract A1).

One rule for the `reason` row of the city's checks (the run on the issue, a pull request the city
opens by hand) and the editors' checks before sending: one section under the anchor
(`pr_markers.SECTION_REASON`, its one owner), and it holds something once HTML comments are
taken out; "holds something" is a letter or a digit left once HTML comments (an unclosed one runs to the
end), tags and invisible format characters are taken out. An anchor inside a fenced code block is no section.
Nothing else is judged: not its length, not its words. Shipped with the hub as
`program/scripts/pr_reason.py` (scripts/build_bundle.py).

    python3 scripts/pr_reason.py "$GITHUB_EVENT_PATH"    # exit 0 filled in, 1 not, 2 error
"""
from __future__ import annotations

import json
import re
import sys
import unicodedata

try:
    from scripts import pr_markers
except ImportError:      # run by its path (scripts/ on sys.path, no package), or shipped beside pr_markers in the hub
    import pr_markers

_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_HEADING = re.compile(r"^ {0,3}##")           # a heading that may carry the anchor (as before, `###` too)
_NEXT = re.compile(r"^ {0,3}##(?:\s|$)")        # the heading that ends the section
_TAG = re.compile(r"</?[A-Za-z][^<>]*>")


def _plain(text: str) -> str:
    """The text without HTML comments, an unclosed one included (it runs to the end), stripped."""
    return re.sub(r"<!--.*$", "", re.sub(r"<!--.*?-->", "", text or "", flags=re.DOTALL), flags=re.DOTALL).strip()


def section(body: str) -> str:
    """The reason section's text without HTML comments; empty when the text has none. The section
    is the one under the first heading that holds the anchor outside a fenced code block, up to the
    next heading outside one."""
    fence, found, lines = None, False, []
    for line in (body or "").splitlines():
        opens = _FENCE.match(line)
        heading = ends = None
        if fence:
            if opens and opens.group(1)[0] == fence[0] and len(opens.group(1)) >= fence[1] and not line.strip().strip(fence[0]):
                fence = None
        elif opens:
            fence = (opens.group(1)[0], len(opens.group(1)))
        else:
            heading, ends = _HEADING.match(line), _NEXT.match(line)
        if found and ends:
            break
        if found:
            lines.append(line)
        elif heading and pr_markers.SECTION_REASON in line:
            found = True
    return _plain("\n".join(lines))


def filled(reason: str) -> bool:
    """Whether a reason says anything: a letter or a digit is left once comments, tags and invisible
    format characters (a zero-width space) are taken out."""
    visible = "".join(ch for ch in _TAG.sub("", _plain(reason)) if unicodedata.category(ch) != "Cf")
    return any(ch.isalnum() for ch in visible)


def acceptable(body: str) -> bool:
    return filled(section(body))


def main(argv: list[str]) -> int:
    event = json.load(open(argv[0], encoding="utf-8"))
    if acceptable(str(event.get("pull_request", {}).get("body") or "")):
        print("Description and evidence: OK")
        return 0
    print("::warning::Please describe the reason for the change and the supporting evidence. "
          "CI will comment with items to confirm.")
    return 1


if __name__ == "__main__":
    # the gate exit convention (scripts/gate_result.guarded), inline: this file ships alone with the hub
    try:
        code = main(sys.argv[1:])
    except Exception as exc:  # noqa: BLE001
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        code = 2
    sys.exit(code)
