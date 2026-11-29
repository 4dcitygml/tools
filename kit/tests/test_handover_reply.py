# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Test of what the city writes back on an issue: the lines the intake writes are the
lines the proposer's side reads."""
from __future__ import annotations

import os
import sys

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]      # the tests, the kit

from interfaces import handover_reply as reply  # noqa: E402


def test_what_the_city_writes_is_what_the_proposer_reads():
    for name, text in reply.REASONS.items():
        assert reply.returned_reasons(reply.RETURNED_LINE.format(reason=text) + "\n") == [name]        # a return with one reason, as it was written before
    assert reply.returned_reasons(reply.RETURNED + " - for another reason") == []        # handed back all the same
    assert reply.returned_reasons("Thanks. " + reply.RETURNED) is None and reply.returned_reasons(reply.OK_LINE.format(token="a" * 40, words="b" * 40)) is None
    assert reply.returned_reasons(reply.RETURNED_LINE.format(reason=reply.REASONS["rights"] + "; nothing")) == []     # one that is not a fixed reason spoils it
    assert reply.OK_RE.fullmatch(reply.OK_LINE.format(token="a" * 40, words="b" * 40)).group(1) == "a" * 40


def test_a_published_proposal_closed_without_being_taken_in_is_said_in_one_fixed_line():
    assert reply.CLOSED_LINE == f"{reply.CLOSED} - {reply.CLOSED_REASON}"         # the reason the proposer's list shows is the line's own words
    assert reply.returned_reasons(reply.CLOSED_LINE) is None and not reply.OK_RE.fullmatch(reply.CLOSED_LINE)      # no other decision is read of it
    assert "{" not in reply.CLOSED_LINE and reply.CLOSED_LINE.isascii()                                         # fixed: no words of its writer's
    for word in ("pull request", "issue", "fork", "push", "branch", "commit", "merge"):                         # a proposer is told "proposal"
        assert word not in reply.CLOSED_LINE.lower()
    assert f"`` {reply.CLOSED_LINE} ``" in [line for _name, line in reply.tables()["decisions"][1]]


def test_a_return_may_name_several_reasons_and_each_is_read_back():
    names = ["personal-data", "target", "not-with-the-tool"]            # `not-with-the-tool` has a semicolon in its words
    line = reply.RETURNED_LINE.format(reason=reply.reason_text(names))
    assert reply.returned_reasons(line) == names and reply.reason_text(["target", "personal-data"]) == reply.reason_text(["personal-data", "target"])
    assert all(reply.REASONS[name] in line for name in names) and reply.returned_reasons(line.replace("; ", ", ")) == []


def test_the_boxes_are_the_reasons_a_person_judges_said_the_other_way_round():
    assert set(reply.BOXES) < set(reply.REASONS) and set(reply.REASONS) - set(reply.BOXES) == {"not-with-the-tool", "not-acceptable"}
    assert reply.boxes(False) == ["target"] and reply.boxes(True) == ["personal-data", "rights", "target", "quality"]
    assert len({*reply.BOXES.values(), *reply.REASONS.values()}) == len(reply.BOXES) + len(reply.REASONS)
