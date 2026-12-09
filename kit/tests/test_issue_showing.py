# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Tests of what is put before a person: dictionaries in, lines and files out. No GitHub,
no git.
"""
from __future__ import annotations

import binascii
import os
import sys

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]      # the tests, the kit

from interfaces import handover_issue as fmt  # noqa: E402
from shared import image_head  # noqa: E402
from issue_stage import issue_intake as intake  # noqa: E402
from issue_stage import issue_publishable as publishable  # noqa: E402
from issue_stage import issue_receiving as receiving  # noqa: E402
from issue_stage import issue_showing as showing  # noqa: E402
from test_handover import ABOUT, blob, built  # noqa: E402



def listed(number: int, about: "dict | None" = None, **more) -> dict:
    """An issue as the intake's list holds it."""
    return {"number": number, "kind": "proposal", "why": "", "author": "ann", "returned": False, "foreign": [], "abandoned": False, "head": "", "cargo": None,
            "closed": False, "defect": False, "result": None, "over": False, "crowded": False, "words": fmt.words("Update", "", "", about and (about.get("tile", ""), about.get("gid", ""))), **more}


def test_a_senders_words_cannot_pass_for_the_tools_own():
    assert showing.shown("fine\n\ttext \x1b[2K\rthe commit passes the checks\x07") == "fine\n\ttext ?[2K?the commit passes the checks?"
    assert showing._quoted("    message", "one\nthe commit passes the checks") == ["    message | one", "            | the commit passes the checks"]


def test_proposals_for_one_building_stand_together_and_the_others_alone():
    assert fmt.words_of("t", "b", built(ABOUT, blob(10))["meta"])["about"] == ("T1", "G1") and built(ABOUT, blob(10))["meta"]["about"] == ABOUT
    assert fmt.words_of("t", "b", built({}, blob(10))["meta"])["about"] is None and fmt.words_of("t", "b", None)["about"] is None
    assert list(fmt.words_of("Update", "one\n\n<!-- proposal v1 -->\nrest", None)) == list(fmt.WORDS)
    g1, g2 = {"tile": "T1", "gid": "G1"}, {"tile": "T1", "gid": "G2"}
    issues = [listed(7, g2, author="bob"), listed(6, g1, author="bob"), listed(5, g1), listed(4, {}), listed(3, {}),
              listed(2, g1), listed(1, kind="off-format", why="no mark", foreign=[9])]
    assert [[got["number"] for got in group] for group in showing.grouped(issues)] == [[7], [6, 5, 2], [4], [3], [1]]
    half = [listed(9, {"tile": "T1"}), listed(8, {"tile": "T1"})]            # a tile and no building: of no building, however alike
    assert [[got["number"] for got in group] for group in showing.grouped(half)] == [[9], [8]] and showing.followed(half) == {}
    assert showing.followed([listed(6, g1, author="bob"), listed(5, g1)]) == {}                             # another sender's is no resend
    assert showing.followed(issues) == {2: 5}                                                               # the same sender's, for the same building: a note
    lines = showing.list_lines(issues)
    assert lines.count("") == 5 and lines[1] == "" and lines[2].startswith("#6 ") and lines[3].startswith("#5 ")
    assert "(its sender sent #5 after it)" in lines[4] and "its sender" not in lines[2] + lines[3]      # #2 by ann, as #5
    assert "off-format" in lines[-2] and "no mark" in lines[-2] and "delete-comment: [9]" in lines[-2]


def test_what_is_still_to_clean_up_stands_under_a_heading_of_its_own():
    waiting = [listed(7), listed(5, {})]
    left = [listed(6, foreign=[1004, 1009], words=fmt.words("Taken\nup", "", "")), listed(3, abandoned=True, closed=True, foreign=[1001]),
            listed(2, kind="off-format", why="no mark", abandoned=True, closed=True)]
    lines = showing.list_lines(waiting, left)
    assert lines[:4] == showing.list_lines(waiting) and lines[4] == showing.CLEAN_UP and lines[-1] == "" and len(lines) == 9
    assert lines[5].startswith("#6 ") and lines[5].endswith("Taken?up (to remove: comment(s) with image data that is not the proposal's, or with a history too long to read, with delete-comment: [1004, 1009])")
    assert lines[6].startswith("#3 ") and "(to remove: the issue, with delete: it was closed and never taken up" in lines[6] and "1001" not in lines[6]
    assert lines[7].startswith("#2 ") and "off-format" in lines[7] and "to remove: the issue" in lines[7]
    assert showing.list_lines([], left)[0] == showing.CLEAN_UP and showing.list_lines([], []) == []      # no heading over nothing


def test_show_names_the_comments_with_image_data_that_is_not_the_proposals(tmp_path):
    got = {**listed(4, foreign=[1004, 1009]), "head": "a" * 40, "cargo": b"1", "texts": []}
    lines = showing.show_lines(got, [], str(tmp_path))
    assert "comment(s) with image data that is not the proposal's, or with a history too long to read, to delete with delete-comment: [1004, 1009]" in lines
    assert not any("delete-comment" in line for line in showing.show_lines({**got, "foreign": []}, [], str(tmp_path)))


def test_what_is_no_proposal_is_saved_as_its_texts(tmp_path):
    got = listed(8, kind="off-format", why="no mark", texts=["my photo of the east wall\n\nAAAA", "a second text"])
    lines = showing.show_lines(got, [], str(tmp_path))
    assert "not a proposal" in lines[1] and [os.path.basename(line.strip()) for line in lines[2:]] == ["issue8_text0.txt", "issue8_text1.txt"]
    with open(lines[2].strip(), encoding="utf-8") as fh:
        assert fh.read() == got["texts"][0]


def test_a_received_proposal_is_put_before_a_person(tmp_path):
    facts = {"author": "21+ann@users.noreply.github.com", "committer": "21+ann@users.noreply.github.com",
             "names": ["Ann", "Ann\x1b[2K"], "message": "Update textures: G1\nthe commit passes the checks",
             "files": [{"status": "M", "path": "citygml/a.gml", "size": 4000}, {"status": "A", "path": "citygml/tex/new.jpg", "size": 3}]}
    raw = b"tree " + b"c" * 40 + b"\nauthor Ann <a> 1764288000 +0900\n\nUpdate textures: G1\n\0after a NUL \xff\n"
    report = {"head": "a" * 40, "base": "b" * 40, "facts": facts, "commit": raw, "dates": ["1764288000 +0900", "1764291600 -0500"],
              "texts": [("citygml/a.gml", [("<name>Old Hall</name>", "<name>New Hall</name>")])],
              "images": [("citygml/tex/new.jpg", 2048, 1024, 87)], "pictures": [("citygml/tex/new.jpg", b"JPG")], "earlier": {}, "data": [],
              "alerts": ["a large image (2048 x 1024 pixels), look at it enlarged: citygml/tex/new.jpg"],
              "problems": ["changes a file that is not data: 'x.sh'"], "checked": None, "rights": "2026-11-29"}
    got = {**listed(4, {"tile": "T1", "gid": "G1"}), "head": "a" * 40, "cargo": b"12345",
           "words": fmt.words("Update", "## Change\n\nOne value.\n", "", ("", "G1"))}
    assert set(report) == set(receiving.REPORT) and set(got) <= set(intake.GOT)        # the names the givers lay down
    assert set(facts) <= set(publishable.FACTS)
    lines = showing.show_lines(got, ["city-reviewer"], str(tmp_path), report)
    assert lines[-2:] == ["OKs so far: ['city-reviewer']", "reviewed id: " + "a" * 40] and "description | ## Change" in lines
    assert "      title | Update" in lines and "            | One value." in lines      # the words that become the pull request's
    assert "    message | Update textures: G1" in lines and "            | the commit passes the checks" in lines   # behind the bar
    assert "  rights text agreed (the commit's `Rights-Text:` trailer): 2026-11-29" in lines
    assert "  rights text agreed (the commit's `Rights-Text:` trailer): (not stated)" in showing.look(4, {**report, "rights": ""}, str(tmp_path))
    assert "  committer: 'Ann?[2K' <21+ann@users.noreply.github.com>" in lines
    assert "  author's date and time zone: 2025-11-28 09:00:00 +0900" in lines and "  committer's date and time zone: 2025-11-27 20:00:00 -0500" in lines
    whole = os.path.join(str(tmp_path), "issue4_commit.txt")
    assert f"  the commit object as git holds it, all of it: {whole} ({len(raw)} bytes)" in lines
    with open(whole, "rb") as fh:
        assert fh.read() == raw                                         # every byte, what follows a NUL and what is no text too
    assert "    was | <name>Old Hall</name>" in lines and "    now | <name>New Hall</name>" in lines
    assert any("2048 x 1024 pixels, JPEG quality 87" in line for line in lines) and "the commit passes the checks" not in lines
    assert lines[-4:-2] == ["ALERT: " + report["alerts"][0], "REFUSED: " + report["problems"][0]]
    with open(os.path.join(str(tmp_path), "issue4_image0.jpg"), "rb") as image, open(os.path.join(str(tmp_path), "issue4_text0.txt")) as text:
        assert image.read() == b"JPG" and text.read() == "<name>New Hall</name>"
    assert lines.index(showing.OWN_LOOK) == lines.index(showing.RUN.format(stands=showing.NO_RESULT)) + 1 == lines.index("commit " + "a" * 40 + " on " + "b" * 10) - 1
    alone = showing.show_lines(got, [], str(tmp_path))                                               # without the commit received:
    assert alone[-4] == "bundle: 5 bytes, SHA-256 matches" and showing.OWN_LOOK not in alone           # no look of this computer's is announced


def test_each_module_reads_of_an_issues_record_what_it_says_it_takes():
    import re
    for module in (showing, receiving):
        with open(module.__file__, encoding="utf-8") as source:
            read = set(re.findall(r"""\bg(?:ot|)\[['"](\w+)['"]\]""", source.read()))
        assert read == set(module.TAKES) <= set(intake.GOT) - set(intake.OWN), (module.__name__, read ^ set(module.TAKES))
    assert set(showing.TAKES) | set(receiving.TAKES) | set(intake.OWN) == set(intake.GOT)        # nothing is given that nobody reads
    assert set(showing.TAKES) & set(receiving.TAKES) == {"author", "cargo", "head", "words"}


def report_of(**found) -> dict:
    """A report on a received proposal with nothing in it but what a test puts there."""
    facts = {"author": "a", "committer": "a", "names": ["A", "A"], "message": "m", "files": [], **found.pop("facts", {})}
    report = {"head": "a" * 40, "base": "b" * 40, "facts": facts, "texts": [], "images": [], "pictures": [], "earlier": {}, "data": [], "alerts": [], "problems": [],
              "commit": b"", "dates": ["0 +0000", "0 +0000"], "checked": None, "rights": "", **found}
    assert set(report) == set(receiving.REPORT)
    return report


def test_nothing_in_a_senders_words_moves_the_screen_turns_the_writing_or_begins_a_line():
    hostile = "a\x85b\x9b2J\u202eevil\u2066x\u2069\u2028y\u2029z\x7f\ud800"      # the second set of control characters, direction, separators
    assert showing.shown(hostile) == "a?b?2J?evil?x??y?z??"
    unseen = "\u200e\u200f\u061c\u200b\u2060\ufeff"       # direction marks, the space and the joiner of no width, the byte order mark
    assert showing.shown("a" + unseen + "b") == "a" + "?" * len(unseen) + "b" and showing.shown(unseen, line=True) == "?" * len(unseen)
    for written in ("\u0915\u094d\u200d\u0937", "\u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645", "\U0001f469\u200d\U0001f4bb"):
        assert showing.shown(written) == written, f"the joiners U+200C and U+200D are part of {written!r} and stay"
    assert showing.shown("one\n\ttwo") == "one\n\ttwo" and showing.shown("one\r\n\ttwo", line=True) == "one???two"
    assert showing._quoted("x", "one\u2028two\x0bthree\x85four") == ["x | one?two?three?four"]     # nothing else breaks a line behind the bar
    title = "Update\nREFUSED: nothing\x1b[2K"
    assert showing.list_lines([listed(3, words=fmt.words(title, "", ""))])[0].endswith("Update?REFUSED: nothing?[2K")


def test_what_the_machine_says_is_one_line_each_whatever_a_senders_file_put_into_it(tmp_path):
    chunk = lambda kind: (0).to_bytes(4, "big") + kind + binascii.crc32(kind).to_bytes(4, "big")      # noqa: E731
    extras = image_head.extras(image_head.PNG + chunk(b"\x1b[2K") + chunk(b"IEND"))     # a part's kind is the sender's to choose
    path = "citygml/b\nREFUSED: nothing\n.png"
    alerts = publishable.alerts([("change", "see http://x", "citygml/a\nthe commit passes the checks\n.gml")], [(path, 2000, 10)])
    problems = [publishable.refusal("image-extras", extras=", ".join(extras), path=path)]
    assert "\x1b" in problems[0] and "\n" in problems[0] and "\n" in alerts[0] and "\n" in alerts[1]      # as the producers hand them on
    lines = showing.look(7, report_of(alerts=alerts, problems=problems), str(tmp_path))
    assert lines[-3:] == ["ALERT: the change of citygml/a?the commit passes the checks?.gml holds a web address: 'http://'",
                          "ALERT: a large image (2000 x 10 pixels), look at it enlarged: citygml/b?REFUSED: nothing?.png",
                          "REFUSED: the image carries more than its picture (a part of kind ?[2K): citygml/b?REFUSED: nothing?.png"]
    assert not any(ch in line for line in lines for ch in "\n\x1b")
    files = [{"status": "A", "path": "citygml/a\nthe commit passes the checks\n.gml", "size": 3}]
    lines = showing.look(7, report_of(facts={"files": files, "names": ["A\nB", "A"], "author": "x\ny"},
                                      texts=[(files[0]["path"], [("", "new")])]), str(tmp_path))
    assert lines.count("the commit passes the checks") == 1 == len([line for line in lines if not line.startswith((" ", "commit"))])


def test_a_date_that_cannot_be_read_is_shown_as_it_stands_and_begins_no_line(tmp_path):
    lines = showing.look(7, report_of(dates=["", "99999999999999999999 +0900\nREFUSED: nothing\x1b[2K"]), str(tmp_path))
    assert "  author's date and time zone: not a date that can be read: ''" in lines
    assert "  committer's date and time zone: not a date that can be read: '99999999999999999999 +0900?REFUSED: nothing?[2K'" in lines
    assert showing._date("0 +0000") == "1970-01-01 00:00:00 +0000" and showing._date("86399 -0130") == "1970-01-01 22:29:59 -0130"
    assert all("not a date" in showing._date(odd) for odd in ("1764288000", "now +0900", "1 +09", "1 0900 x", "1 +ab00", "1 09000", "1 +2500"))


def test_a_text_is_cut_in_print_only_when_all_of_it_is_in_a_file_and_the_line_says_which(tmp_path):
    out = str(tmp_path)
    message = "Update\n" + "x" * showing.SHOWN + "\nthe tail: who lives where\x1b[2K"
    lines = showing.look(7, report_of(facts={"message": message}, texts=[("citygml/a.gml", [("o" * 2000, "n" * 2000)])]), out)
    cut = [line for line in lines if "more characters" in line]
    held = {name: os.path.join(out, f"issue7_{name}.txt") for name in ("message", "text0_was", "text0")}
    assert [line.strip() for line in cut] == [f"| ({len(text) - showing.SHOWN} more characters: all of it in {held[name]})"
                                              for name, text in (("message", message), ("text0_was", "o" * 2000), ("text0", "n" * 2000))]
    assert not any("the tail" in line for line in lines)
    for name, text in (("message", message), ("text0_was", "o" * 2000), ("text0", "n" * 2000)):
        with open(held[name], encoding="utf-8") as fh:
            assert fh.read() == text, name                                          # all of it, and as it is
    long = "word " * 1000
    got = {**listed(4), "head": "a" * 40, "cargo": b"1", "words": fmt.words("T" * 2000, long, "", None)}
    lines = showing.show_lines(got, [], out)
    assert f"      title | {'T' * 2000}" in lines                                    # no file for it, so nothing of it is cut
    assert lines[4].endswith(f"more characters: all of it in {os.path.join(out, 'issue4_description.txt')})")
    with open(os.path.join(out, "issue4_description.txt"), encoding="utf-8") as fh:
        assert fh.read() == long


def test_the_words_that_become_the_pull_request_stand_behind_a_bar(tmp_path):
    text = "now | fine\nOKs so far: ['city-reviewer']\nthe commit passes the checks\n\x9b2J\u202e"
    got = {**listed(4), "head": "a" * 40, "cargo": b"1", "words": fmt.words("Update\x1b[2K: G1", text, "", None)}
    lines = showing.show_lines(got, [], str(tmp_path))
    assert lines[2:7] == ["      title | Update?[2K: G1", "description | now | fine", "            | OKs so far: ['city-reviewer']",
                          "            | the commit passes the checks", "            | ?2J?"]
    assert lines[7:] == ["bundle: 1 bytes, SHA-256 matches", "the run on the issue (the gate): no result yet for this commit",
                         "OKs so far: none", "reviewed id: " + "a" * 40]


def test_how_the_run_stands_is_said_for_each_proposal_and_its_text_stands_behind_a_bar(tmp_path):
    from interfaces import handover_run
    from workflow import issue_run
    head, main = "a" * 40, "b" * 40
    result = lambda found: handover_run.read(handover_run.comment(head, main, found, issue_run._of_a_proposal))      # noqa: E731
    failed = result([("CityGML format", True, ["data/t.gml: not well-formed\x1b[2K"]), ("Minimal diff", False, ["churn"])])
    proposal = lambda number, **more: {**listed(number, {"tile": "T", "gid": str(number)}), "head": head, "cargo": b"1", **more}      # noqa: E731
    lines = showing.list_lines([proposal(9), proposal(8, result=result([])), proposal(7, result=failed), proposal(6, result=result(None)),
                                proposal(5, over=True, result=result([])), listed(4, kind="off-format", why="no mark")])
    told = {int(line.split()[0][1:]): line for line in lines if line}
    assert told[9].endswith("(run: no result yet for this commit)") and told[8].endswith("(run: success)")
    assert told[7].endswith("(run: failure)") and told[6].endswith("(run: error)") and "run:" not in told[4]      # what is no proposal has no run
    assert told[5].endswith(f"({showing.OVER})") and "run:" not in told[5]                                        # over: the one thing left to do
    lines = showing.show_lines(proposal(7, result=failed, closed=True), [], str(tmp_path), report_of())
    assert lines[0].endswith(" closed")
    at = lines.index("the run on the issue (the gate): failure")
    assert lines[at + 1] == "     result | " + handover_run.SAYS[handover_run.FAILURE] and "            | CityGML format: data/t.gml: not well-formed [2K" in lines
    look = lines.index(showing.OWN_LOOK)                                    # which is which: the run's result first, this computer's look under its own line
    assert at < look and all(line.startswith(("     result |", "            |")) for line in lines[at + 1:look])
    assert lines[look + 1].startswith("commit ") and lines[-3] == "the commit passes the checks"
    passed = showing.show_lines(proposal(8, result=result([])), ["city-reviewer"], str(tmp_path))
    assert passed[-4:] == ["the run on the issue (the gate): success", "     result | " + handover_run.SAYS[handover_run.SUCCESS],
                           "OKs so far: ['city-reviewer']", "reviewed id: " + head]


def test_a_crowded_proposal_is_shown_with_its_sentence_and_nothing_of_a_run_that_was_not_read(tmp_path):
    crowded = {**listed(9, {"tile": "T", "gid": "9"}, crowded=True), "head": "a" * 40, "cargo": b"1", "texts": []}
    (line, _gap) = showing.list_lines([crowded])
    assert line.endswith(f"({showing.CROWDED})"), "the list's line of a crowded proposal says more than the crowded sentence"
    shown = showing.show_lines(crowded, [], str(tmp_path))
    assert showing.CROWDED in shown and not any("the run on the issue" in text for text in shown), "a crowded proposal is shown with a line on its run"


def test_an_issue_the_run_closed_for_a_defect_is_not_one_to_delete_for_its_data():
    left = [listed(3, abandoned=True, defect=True, closed=True, foreign=[1001]), listed(2, abandoned=True, closed=True)]
    lines = showing.list_lines([], left)
    assert "to remove: comment(s) with image data that is not the proposal's, or with a history too long to read, with delete-comment: [1001]" in lines[1]     # what is left on it
    assert "to remove: the issue, with delete" in lines[2]


def test_what_the_citys_checks_say_is_put_before_a_person_each_with_its_row(tmp_path):
    refused = publishable.refusal("checks", rows="CityGML format")
    checked = [("CityGML format", True, ["citygml/a.gml: not well-formed (line 3)\nREFUSED: nothing", "a second finding"]),
               ("Minimal diff", False, ["formatting-only changes in citygml/a.gml"]), ("Model", False, [])]
    lines = showing.look(7, report_of(alerts=["an alert"], problems=[refused], checked=checked), str(tmp_path))
    assert lines[-9:] == ["ALERT: an alert",
                          "NOTE: the city's checks note this in Minimal diff; it does not hold the proposal up:",
                          "  Minimal diff | formatting-only changes in citygml/a.gml",
                          "NOTE: the city's checks note this in Model; it does not hold the proposal up:",
                          "  Model | (no finding given)",
                          "REFUSED: the city's checks found something that has to be put right: CityGML format",
                          "  CityGML format | citygml/a.gml: not well-formed (line 3)",                   # under its refusal, behind a bar
                          "                 | REFUSED: nothing",
                          "                 | a second finding"]
    noted = showing.look(7, report_of(checked=checked[1:]), str(tmp_path))
    assert noted[-1] == "the commit passes the checks" and sum(line.startswith("NOTE: ") for line in noted) == 2     # a note holds nothing up
    assert showing.findings(None, refusing=True) == [] == showing.findings(checked[1:], refusing=True)
