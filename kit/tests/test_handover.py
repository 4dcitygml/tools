# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Tests of the two handover definitions: what a sender hands to the city (the issue),
and what the issue stage hands to the pull request stage. No network, no git, no GitHub.

    <venv>/bin/python -m pytest -q -p no:cacheprovider
"""
from __future__ import annotations

import base64
import contextlib
import hashlib
import os
import re
import sys

import pytest

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]      # the tests, the kit

import bounded  # noqa: E402
from kit_machine import listed_skip  # noqa: E402
from interfaces import handover_issue as fmt  # noqa: E402
from interfaces import handover_pull_request as pr  # noqa: E402
from issue_stage import issue_intake as intake  # noqa: E402
from shared.gh_client import GitHubError  # noqa: E402

ABOUT = {"tile": "T1", "gid": "G1"}
BODY = "## Change\n\nNote: \u7406\u7531 ``` } --> end\n"       # a description with what could confuse a parser


def blob(size: int, seed: str = "x") -> bytes:
    """Bytes that look like nothing in particular, the same every run."""
    return b"".join(hashlib.sha256(f"{seed}{at}".encode()).digest() for at in range(0, size, 32))[:size]


def commit_id(cargo: bytes) -> str:
    return hashlib.sha1(cargo).hexdigest()


def built(about: dict, cargo: bytes, human: str = "about\n", **more) -> dict:
    said = fmt.words("Update", human, more.pop("reason", "Counted on site."), (about.get("tile", ""), about.get("gid", "")))
    return fmt.build(said, cargo, commit_id(cargo), **more)


def refused(action, word: str) -> None:
    with pytest.raises((ValueError, GitHubError), match=re.escape(word)):
        action()


def test_the_names_in_the_documents_are_the_names_in_use():
    plan = built(ABOUT, blob(100000))
    assert list(plan["meta"]) == list(fmt.ENTRIES) and plan["stubs"] and all(fmt.is_stub(stub) for stub in plan["stubs"])
    assert not fmt.is_stub("data part 2/3 (to follow) and more")
    assert {fmt.parse(texts)["kind"] for texts in ([""], ["x " + "A" * 2000], [plan["first"]], plan["texts"])} == {"text", "off-format", "incomplete", "proposal"}
    assert set(fmt.KINDS) == {"proposal", "incomplete", "mismatch", "unknown-format", "off-format", "text"}


def test_round_trip_gives_back_the_cargo():
    for size in (2600, 7000, 120000, 480000):
        cargo = blob(size)
        plan = built(ABOUT, cargo)
        assert all(len(text) <= fmt.TEXT_LIMIT for text in plan["texts"])
        assert len(plan["stubs"]) == len(plan["texts"]) - 1
        got = fmt.parse(plan["texts"])
        assert (got["kind"], got["why"], got["cargo"]) == ("proposal", "", cargo)
        assert got["meta"] == {"encoding": "base64", "about": ABOUT, "head": commit_id(cargo),   # nothing else is written down
                               "sha256": hashlib.sha256(cargo).hexdigest(), "parts": len(plan["texts"])}
    assert len(built({}, blob(2600))["texts"]) == 1
    assert len(built({}, blob(480000))["texts"]) == fmt.MAX_TEXTS == 10
    refused(lambda: built({}, blob(4000), "word " * 14000), "does not fit")
    refused(lambda: built({}, b""), "nothing to send")
    refused(lambda: fmt.build(fmt.words("Update", "about", "why"), blob(10), "not-a-commit-id"), "nothing to send")
    refused(lambda: built({}, blob(48000 * 160)), "too large")


def test_too_large_says_the_size_and_exactly_what_fits():
    for human in ("about\n", "word " * 12000):                                      # what fits depends on the description
        with pytest.raises(fmt.TooLarge) as told:
            built({}, blob(1000000), human)
        assert told.value.size == 1000000 and "at most 10" in str(told.value)
        assert len(built({}, blob(told.value.limit), human)["texts"]) == fmt.MAX_TEXTS
        refused(lambda: built({}, blob(told.value.limit + 1), human), "too large to send")
        # the one owner of the limit, which a sender asks ahead (the texture editor's image): the head is the
        # description, the mark and the JSON
        assert fmt.bundle_room(len(human.encode()) + 1000) <= told.value.limit <= fmt.bundle_room(len(human.encode()))


def test_first_chunk_takes_what_the_body_has_left():
    plan = built({}, blob(40000), "word " * 12000)     # 60000 characters of description
    assert len(plan["texts"]) == 2 and len(plan["texts"][0]) <= fmt.TEXT_LIMIT
    assert fmt.parse(plan["texts"])["kind"] == "proposal"


def test_kinds_of_unusable_issues():
    texts = built(ABOUT, blob(120000))["texts"]
    kind = lambda t: (fmt.parse(t)["kind"], fmt.parse(t)["why"])   # noqa: E731
    assert kind(texts[:-1]) == ("incomplete", "")
    assert kind(["about\n\n" + fmt.MARK + "\n"]) == ("incomplete", "")              # created, the data never came
    swapped = texts[-1].replace("A", "B", 1) if "A" in texts[-1] else texts[-1].replace("B", "A", 1)
    assert kind(texts[:-1] + [swapped]) == ("mismatch", "")
    assert kind([*texts[:-1], swapped, texts[-1]]) == ("mismatch", "")                # two copies of a part: the SHA-256 decides
    other = built({}, blob(120000, "other"))["texts"]
    assert kind([texts[0]] + other[1:]) == ("mismatch", "")
    assert kind([texts[0].replace("proposal v1", "proposal v2")] + texts[1:]) == ("unknown-format", "version")
    assert kind([texts[0].replace('"parts": 3', '"parts": "3"')] + texts[1:]) == ("unknown-format", "content")
    assert kind([texts[0].replace('"head": "', '"head": "zz')] + texts[1:]) == ("unknown-format", "content")
    assert kind([texts[0].replace('"about": {', '"consent": "v2", "about": {')] + texts[1:]) == ("proposal", "")        # an entry it does not know (a proposal of before has `consent`) is passed over
    assert kind([base64.b64encode(blob(3000)).decode()]) == ("off-format", "")
    assert kind(["The entrance moved to the north side in 2025."]) == ("text", "")
    assert kind([]) == ("text", "")


def test_the_words_github_acts_on_are_known_by_the_one_owner_of_closing_keywords():
    for text in ("Fixes #12", "closes: GH-3", "this RESOLVED  :  owner/repo#4", "fix\t#1", "Close https://github.com/city/data/issues/7", "a\nResolve #7", "Resolves https://github.com/o/r/pull/12.", "fixed #12abc".replace("abc", "."), "Fix: #3, #4"):
        assert pr.closes_an_issue(text) and pr.defused(text) != text, text            # what is refused in a message is what is defused in a text
    for text in ("Fixes the roof", "closed 3 gaps", "prefix #12", "fixes\n#12", "unfixed #3", "", None):
        assert not pr.closes_an_issue(text), text
    for text in ("Fixed https://www.city.chiyoda.lg.jp/a.pdf says 12 m", "Fix: https://example.org checked", "fixed #3F label", "Reason: Corrected height; fixed #3F label",
                 "Close https://example.invalid/x", "fixes #12a", "resolve https://github.com/o/r/tree/main"):
        assert not pr.closes_an_issue(text), text                                       # a link counts when it is an issue's or pull request's, `#n` as a whole number
        assert pr.defused(text) != text                                                 # a text in a pull request is defused whatever follows the keyword
    for text in ("Bar @Station", "(@home) near station", "Update attributes (Name): Bar @Station -> x"):
        assert pr.mentions(text), text                                                  # what GitHub notifies stays refused
    for text in ("https://medium.com/@user/post", "Co-authored: <41898282+github-actions[bot]@users.noreply.github.com>", "a.b+c@example.org", "x-@y", "see www.example.org/@name"):
        assert not pr.mentions(text), text                                              # an @ inside an address or a link is no mention
    assert [pr.mentions(text) for text in ("@ann", "hi (@org/team)", "a @b", "ann@example.invalid", "@@x", "mail me @ noon", "@", "\u7406@\u7531")] \
        == [True, True, True, False, False, False, False, False]
    # that closes_an_issue reads a stranger's text in linear time is held by test_handover_run.py (the readers of a text that a stranger wrote)


def test_what_a_stranger_writes_is_read_in_linear_time():
    bounded.within(30, __name__, "what_a_stranger_writes_is_read_in_linear_time")


def what_a_stranger_writes_is_read_in_linear_time():
    """65,000 characters (a comment's room) of the worst input for each reader finish in well under a second; the bound (of the whole child,
    bounded.within) is generous, so that a loaded machine does not fail it, and a pattern that is not linear is killed at it instead of hanging.
    A block that is opened and never closed, a mark that never ends, `![` with no end, long almost-base64."""
    n = 65000
    spaces, head = " " * n, '<!-- proposal v1 -->\n{"encoding":"base64","about":{},"head":"' + "a" * 40 + '","sha256":"x","parts":1}\n'
    worst = {"data block never closed": ["<!-- data 1 -->```" + spaces, "<!-- data 1 -->```" + spaces + "x", "<!-- data 1 -->```" + "x" * n,
                                         "<!-- data 1 -->" + spaces + "x", "<!-- data 1 -->``" * (n // 17), "<!-- data 1 -->```x " * (n // 20)],
             "mark": ["<!-- proposal v" + "1" * n, "<!-- proposal v11 " * (n // 18)],
             "embedded image": ["![" * (n // 2), "![a" * (n // 3), "![a]" * (n // 4), "![" * (4 * n)],      # the last: a finding of a check is not cut when it is looked at
             "base64": [("a" * 999 + "-") * (n // 1000), ("a" * 19 + " ") * (n // 20), "a" * 20 + " " * n + "b"]}
    for texts in worst.values():
        for text in texts:
            for reader in (fmt.has_image_data, fmt.MARK_RE.search, fmt.DATA_RE.findall, (lambda t: fmt.DATA_RE.sub("", t)),
                           lambda t: fmt.parse([head + t]), lambda t: fmt.parse([head, t]), fmt.human_part, fmt.rewritten, fmt.is_stub):
                reader(text)


def test_a_data_block_is_read_as_it_always_was():
    old = re.compile(r"<!-- data (\d{1,9}) -->\s*```\s*([^`]*?)\s*```")       # the pattern before it was made linear
    block = lambda number, chunk: f"<!-- data {number} -->\n```\n{chunk}\n```\n"      # noqa: E731
    for text in ("x " + block(1, "AAAA\nBBBB") + block(2, "  CC  ") + "<!-- data 3 -->\n```\nnever closed" + block(4, "DD"),
                 block(1, "") + block(12, "A B") + "<!-- data 1234567890 -->```Z```", "<!-- data 1 -->``x```", "<!-- data 2 -->  \n\t```a``` ```b```",
                 "<!-- data 1 -->```a`b```", "<!-- data 1 -->```a``", "<!-- data 1 --> a ```b```"):
        assert [(number, "".join(chunk.split())) for number, chunk in fmt.DATA_RE.findall(text)] == [(number, "".join(chunk.split())) for number, chunk in old.findall(text)], text
        assert fmt.DATA_RE.sub("", text) == old.sub("", text), text
    assert fmt.DATA_RE.sub("", block(1, "AA") + "kept") == "\nkept"


def test_a_number_or_a_depth_that_cannot_be_read_makes_the_issue_unreadable_and_never_raises():
    kind = lambda t: (fmt.parse(t)["kind"], fmt.parse(t)["why"])   # noqa: E731
    assert kind(["<!-- proposal v" + "9" * 5000 + " -->"]) == ("unknown-format", "version")      # more digits than Python converts
    assert kind([fmt.MARK + '\n{"a": ' + "[" * 60000]) == ("unknown-format", "content")          # deeper than the JSON reader goes
    texts = built(ABOUT, blob(4000))["texts"]
    assert kind([texts[0] + "\n<!-- data " + "9" * 5000 + " -->\n```\nQUJD\n```\n"]) == ("proposal", "")   # no part of this proposal


def test_image_data_is_recognised():
    b64 = base64.b64encode(blob(3000)).decode()
    wrapped = "\n".join(b64[i:i + 76] for i in range(0, len(b64), 76))
    assert fmt.has_image_data(b64) and fmt.has_image_data(wrapped) and fmt.has_image_data("> " + b64)
    assert fmt.has_image_data("see ![photo](https://example.invalid/a.jpg)")
    assert fmt.has_image_data('<IMG src="x">') and fmt.has_image_data("https://github.com/user-attachments/assets/1")
    assert fmt.has_image_data("<!-- data 1 -->\n```\nQUJD\n```\n")                # a tiny last part
    prose = "The building at the corner was rebuilt after the fire and has four storeys now. " * 40
    assert not fmt.has_image_data(prose) and not fmt.has_image_data("") and not fmt.has_image_data(b64[:900])
    assert not fmt.has_image_data("see https://example.invalid/photos/2025/entrance.jpg for the new entrance")
    assert not fmt.has_image_data(built({}, blob(10), BODY)["first"])   # the first text of a send
    for before in ("internationalization (", "a hash 0123456789abcdef0123456789abcdef \"", "see\n"):      # whatever stands before it
        assert fmt.has_image_data(before + b64 + ")") and list(fmt.base64_runs(before + b64 + ")"))[-1] == b64


def test_what_is_handed_to_the_pull_request_stage():
    head = commit_id(b"x")
    assert pr.branch(12, head) == f"intake/12-{head[:10]}"            # the same proposal, the same name; no kind in it
    for tying in ("Closes [#7](https://github.com/o/r/issues/7)", "closes <https://github.com/o/r/issues/7>", "Fixes \\#7",
                  "resolved\t#7", "Closes : #7", "closes [the issue](https://github.com/o/r/issues/7)", "CLOSED \u3000#7"):
        made = pr.defused(tying)                                      # forms GitHub ties, or may tie, when they stand as written
        assert "&nbsp;" in made and not re.search(r"(?i)(close[sd]?|fix(e[sd])?|resolve[sd]?)[^\S\n]*:?[^\S\n&]", made), made
    assert pr.defused("it closes\n\n## Next") == "it closes\n\n## Next" and pr.defused("encloses #7") == "encloses #7"
    assert pr.is_ours(12, pr.branch(12, head), False)                 # taken up: the pull request this handover made
    assert not pr.is_ours(12, pr.branch(12, head), True) and not pr.is_ours(12, "docs/x", False) and not pr.is_ours(1, pr.branch(12, head), False)


def test_a_pull_request_made_for_a_proposal_is_the_fair_copy():
    head = commit_id(b"x")
    text = "My text.\n\nCloses #7\nfixes owner/repo#8.\n\n```\na code block left open"
    made = intake.description(12, fmt.words("Update", text, "why", ("T1", "G1")))
    assert made == "Closes #12\n\n````\nMy text.\n\nCloses&nbsp;#7\nfixes&nbsp;owner/repo#8.\n\n```\na code block left open\n````"      # the closing line, the text in a block no text of its own can end, nothing else
    assert pr.CLOSES_RE.findall(made) == ["12"] and pr.tied(12, made) and "Rights-Text" not in made and "Proposed by" not in made
    assert pr.closing(made) == ("Closes #12\n\n", made[len("Closes #12\n\n"):]) and "".join(pr.closing(made)) == made
    assert pr.closing(made.replace("\n", "\r\n"))[0] == "Closes #12\r\n\r\n"            # as GitHub's editor saves it
    assert intake.description(12, fmt.words("Update", "", "")) == "Closes #12\n\n" and pr.closing("Closes #12") == ("Closes #12", "")
    for none in ("", None, "My text.\n\nCloses #12\n", " Closes #12\n\nx", "Closes #12 and more\n\nx", "closes #12\n\nx"):
        assert pr.closing(none) is None
    assert pr.issue_of(pr.branch(12, head), False) == 12 and pr.issue_of(pr.branch(7, head), False) == 7
    for name, fork in ((pr.branch(12, head), True), ("docs/x", False), ("intake/12", False), ("intake/x-" + head[:10], False), ("", False), (None, False),
                       (pr.branch(12, head) + "-more", False), ("intake/12-" + head[:9], False), ("x/" + pr.branch(12, head), False)):
        assert pr.issue_of(name, fork) is None, name                                  # not made here: the city's own, with its own checks
    assert set(pr.tables()) == {"fair-copy"}


def test_the_merge_commit_names_the_issue_and_those_whose_ok_counted():
    head = commit_id(b"x")
    title, message = pr.merge_title(34, "city", 12, head), pr.merge_message(["city-reviewer", "city-second"])
    assert title == f"Merge pull request #34 from city/intake/12-{head[:10]}"         # GitHub's own first line for a merge commit
    assert message == "Reviewed-by: city-reviewer\nReviewed-by: city-second" and pr.REVIEWED_BY == "Reviewed-by"
    want = {"pull": 34, "issue": 12, "commit": head[:10], "looked": ["city-reviewer", "city-second"]}
    assert pr.merged(title + "\n\n" + message) == pr.merged(title + "\r\n\r\n" + message.replace("\n", "\r\n") + "\r\n") == want
    assert pr.merged(title + "\n\nUpdate attributes\n\nreviewed-by:  city-reviewer \nReviewed-by: city-second\n") == want     # as git reads trailers
    assert pr.merged(title) == {**want, "looked": []} and pr.merged(title + "\n\nUpdate attributes")["looked"] == []       # merged by hand on GitHub
    assert pr.merged(title + "\n\nReviewed-by: city-reviewer\n\nUpdate attributes")["looked"] == []                       # the last paragraph only
    assert pr.merged(title + "\n\nReviewed-by: someone <someone@example.invalid>")["looked"] == []                         # a login, nothing else
    assert pr.merge_message(["bob", "bob", "ann"]) == "Reviewed-by: bob\nReviewed-by: ann"                                  # each once
    for none in ("", None, "Update attributes\n\n" + message, f"Merge pull request #34 from city/docs/x\n\n{message}",
                 f"Merge branch 'main' into intake/12-{head[:10]}", title + " and more", f"Merge pull request #34 from city/intake/12-{head[:9]}"):
        assert pr.merged(none) is None                                               # not the merge of a pull request made here
    for wrong in ([], None, ["ann", ""], ["ann\nCo-authored-by: x"], ["ann <ann@example.invalid>"], ["-ann"], ["ann-"], ["a--b"], [12], ["city reviewer"]):
        refused(lambda: pr.merge_message(wrong), "each by a login")


def _dense(raw: bytes) -> str:
    """Test stand-in for an encoding added later: 15 bits in one character (as
    base32768 does; not its real set of characters). 15 bytes become 8 characters."""
    out = [f"{len(raw)}:"]
    for at in range(0, len(raw), 15):
        value = int.from_bytes(raw[at:at + 15].ljust(15, b"\0"), "big")
        out.append("".join(chr(0x4E00 + ((value >> (15 * (7 - i))) & 0x7FFF)) for i in range(8)))
    return "".join(out)


def _undense(text: str) -> bytes:
    size, _, chars = text.partition(":")
    raw = b"".join(sum((ord(c) - 0x4E00) << (15 * (7 - i)) for i, c in enumerate(chars[at:at + 8])).to_bytes(15, "big")
                   for at in range(0, len(chars), 8))
    return raw[:int(size)]


@contextlib.contextmanager
def a_later_version():
    """A reader and sender that also know the added encoding."""
    fmt.ENCODINGS["base32768"] = (_dense, _undense)
    try:
        yield
    finally:
        del fmt.ENCODINGS["base32768"]


def test_a_later_encoding_is_an_addition_for_the_format():
    cargo = blob(120000)
    old = built(ABOUT, cargo)["texts"]
    with a_later_version():
        new = built(ABOUT, cargo, encoding="base32768")["texts"]
        assert fmt.parse(new)["cargo"] == cargo                     # the later reader reads the new
        assert fmt.parse(old)["cargo"] == cargo                     # ... and still the old
        assert len(new) == 1 and len(old) == 3                      # the gain: one text where base64 needs three
        assert len(built({}, blob(1100000), encoding="base32768")["texts"]) == 10      # base64 would need 23: refused
    assert fmt.MARK in new[0] and fmt.MARK in old[0]                # the same mark: no new format version
    today = fmt.parse(new)                                          # today's reader on the later encoding:
    assert (today["kind"], today["why"], today["cargo"]) == ("unknown-format", "encoding", None)   # says so, reads nothing
    assert today["meta"]["about"] == ABOUT                          # ... and can still say what it is about
    assert all(fmt.has_image_data(text) for text in new)            # today's workflow still recognises every text
    assert all(len(run) < 1000 for text in new for run in fmt._B64_RUN.findall(text))     # ... by the mark, not by the alphabet


def test_a_description_that_holds_a_mark_of_the_layout_is_refused_before_it_is_sent():
    for text in ("see <!-- proposal v1 --> {here}", "as in <!-- proposal v2 -->", "like <!-- data 1 -->\n```\nQUJD\n```\n"):
        refused(lambda: built({}, blob(100), text), "the description holds a mark of this layout")      # it would be read as the proposal itself
    plan = built({}, blob(100), "A heading and <!-- proposal --> are no marks.\n")
    got = fmt.parse(plan["texts"])
    assert got["kind"] == fmt.PROPOSAL and got["cargo"] == blob(100)
    refused(lambda: built({}, blob(100), reason="Checked.\n<!-- proposal v1 -->"), "the description holds a mark of this layout")     # the reason is laid into the text


def test_the_reason_is_written_by_the_kit_as_the_one_section_the_checks_read():
    said = fmt.words("Update", "## Change\n\nOne value.\n", "  Counted on site.\n", ("T1", "G1"))
    text = fmt.laid_out(said)
    assert text == "## Change\n\nOne value.\n\n## Reason and supporting evidence <!--sec:reason-->\n\nCounted on site.\n"    # last, trimmed, with its anchor
    assert fmt.human_part(built(ABOUT, blob(100), "## Change\n\nOne value.\n", reason="Counted on site.")["texts"][0]) == text
    got = fmt.words_of("Update", built(ABOUT, blob(100))["texts"][0], fmt.parse(built(ABOUT, blob(100))["texts"])["meta"])
    assert got["reason"] == "" and got["text"].count(fmt.REASON_ANCHOR) == 1               # read back, the reason is part of the text
    refused(lambda: built({}, blob(100), reason=""), "hand it over as `reason`")             # an empty reason is refused before anything is written
    refused(lambda: built({}, blob(100), reason=" \n"), "hand it over as `reason`")
    # an application that still writes the section itself (and one that writes it and gives a reason too) is told which field to use
    for old in ("## Reason <!--sec:reason-->\n\nCounted.\n", "A text.\n\n## Why <!--sec:reason-->\nx"):
        refused(lambda: built({}, blob(100), old), "take the section under <!--sec:reason--> out of `text` and hand it over as `reason`")
        refused(lambda: built({}, blob(100), old, reason="Counted."), "hand it over as `reason`")


def test_the_kinds_have_one_owner_and_no_other_file_writes_their_names():
    import ast
    import glob
    here = os.path.dirname(os.path.abspath(__file__))
    names = (fmt.PROPOSAL, fmt.INCOMPLETE, fmt.MISMATCH, fmt.UNKNOWN_FORMAT, fmt.OFF_FORMAT, fmt.TEXT)
    assert set(names) == set(fmt.KINDS) and len(names) == len(fmt.KINDS)
    assert all(kind == fmt.PROPOSAL or got is None for kind, got in ((fmt.parse(t)["kind"], fmt.parse(t)["cargo"]) for t in (
        [""], ["x " + "A" * 2000], [built({}, blob(10))["first"]], built({}, blob(10))["texts"])))      # a cargo: a proposal, and nothing else
    for path in glob.glob(os.path.join(os.path.dirname(here), "*", "*.py")):
        name = os.path.basename(path)
        if os.path.basename(os.path.dirname(path)) in ("tests", "tools") or name == "__init__.py":
            continue
        with open(path, encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        compared = [side.value for node in ast.walk(tree) if isinstance(node, ast.Compare)
                    for side in (node.left, *node.comparators) if isinstance(side, ast.Constant) and side.value in names]
        written = [node.value for node in ast.walk(tree) if isinstance(node, ast.Constant) and node.value in names and node.value != fmt.TEXT]
        if name == "handover_issue.py":
            assert not compared and sorted(written) == sorted(set(names) - {fmt.TEXT}), written     # each once, where it is named
        else:
            assert not compared, f"{name} compares with the name of a kind written out: {compared}"


def test_a_merge_names_every_login_github_gives_and_refuses_the_rest():
    # GitHub: user names are alphanumeric characters and single dashes, not starting or ending with one, at most 39 characters;
    # a managed account has an underscore and its enterprise's shortcode (3 to 8 alphanumeric characters) after the name;
    # an app's account is `name[bot]`.
    head = commit_id(b"x")
    for login in ("a", "octo-cat_acme", "mona-cat_octo", "dependabot[bot]", "github-actions[bot]", "Ab1-c2", "x" * 39):
        assert pr.merge_message([login]) == f"Reviewed-by: {login}"
        assert pr.merged(pr.merge_title(3, "city", 4, head) + "\n\n" + pr.merge_message([login]))["looked"] == [login]      # and is read back
    for wrong in ("octo_ab", "octo_abcdefghi", "_octo_acme", "octo_acme_", "oct_o_acme", "a[bot", "[bot]", "a[bot]x", "x" * 40, "a_b c", "ann_acme\n"):
        refused(lambda: pr.merge_message([wrong]), "each by a login")


def test_a_trailer_in_a_proposers_message_that_reads_as_someone_elses_look_is_known_by_the_one_owner():
    for text in ("Update\n\nReviewed-by: Mayor <mayor@city.example>", "reviewed-by:x", "Update\n\n  Signed-off-by: A <a@b.c>", "x\nACKED-BY :y", "Tested-by: z",
                 "Update\r\nApproved-by: q", "Reported-by: r"):
        assert pr.claims_a_look(text), text
    for text in ("Update attributes (Name): reviewed by the city", "Building: G1\nRights-Text: 2026-11-29\nCreated-By: citygml-attr-editor/1.6.0",
                 "The roof was reviewed-by hand", "Co-reviewed: x", "", None):
        assert not pr.claims_a_look(text), text


LOGINS = ("a", "ann", "Ab1-c2", "x" * 39, "octo-cat_acme", "dependabot[bot]", "x" * 40, "a--b", "-a", "a-", "a_b", "ann_ab", "ann\n", "a b", "", "a[bot]x", "[bot]")


def test_the_kits_login_rule_is_stated_once_and_the_toolss_pattern_is_held_to_it():
    assert [pr.is_login(login) for login in LOGINS] == [True, True, True, True, True, True, False, False, False, False, False, False, False, False, False, False, False]
    for login in LOGINS:                       # the trailer of a merge reads back every login it writes
        if pr.is_login(login):
            assert pr.merged(pr.merge_title(3, "o", 4, "a" * 40) + "\n\n" + pr.merge_message([login]))["looked"] == [login]


def test_the_toolss_login_pattern_accepts_what_the_kits_rule_accepts():
    import importlib
    parent = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "tools")
    sys.path.insert(0, parent)
    try:
        accounts = importlib.import_module("accounts")
    except ImportError:
        listed_skip(f"{__name__}.test_the_toolss_login_pattern_accepts_what_the_kits_rule_accepts")
    finally:
        sys.path.remove(parent)
    def takes(login) -> bool:
        try:
            return accounts.safe_login(login) == login
        except ValueError:
            return False
    assert [takes(login) for login in LOGINS] == [pr.is_login(login) for login in LOGINS]


HOSTILE = ("@org/team please check", "see org/repo#4 and #12", "![a][r]\n\n[r]: https://evil.example/p.png", '<picture><source srcset="https://evil.example/p.png"></picture>',
           "fixes#12", "Fixes\n#12", "**Fixes** #5", "fixes​ #5", "[click](https://evil.example)", "<img src=x onerror=1>", "```\n@all\n```\n@x", "`````\nclose #1\n`````",
           "line\r\n~~~\r\n@y", "<!-- hidden -->", "\x1b[2Kx", "Closes #7\n## Next")


def _outside_of_code(body: str) -> str:
    """What GitHub reads as Markdown of a body: the lines that stand outside fenced code blocks."""
    out, fence = [], None
    for line in body.replace("\r\n", "\n").split("\n"):
        opens = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if fence:
            fence = None if opens and opens.group(1)[0] == fence[0] and len(opens.group(1)) >= len(fence) and not line.strip().strip(fence[0]) else fence
        elif opens:
            fence = opens.group(1)
        else:
            out.append(line)
    return "\n".join(out)


def test_a_text_in_its_authors_own_version_is_the_one_with_the_data_not_the_one_that_took_it_out_of_sight():
    with_data = "about\n\n" + fmt.MARK + "\n"
    versions = [{"diff": fmt.PLACEHOLDER, "editor": {"login": "ann"}}, {"diff": with_data, "editor": {"login": "ann"}}]      # the newest first
    assert fmt.own_version(versions, fmt.PLACEHOLDER, "ann") == with_data


def test_a_version_that_someone_else_made_is_not_its_authors_own():
    versions = [{"diff": "about\n\n" + fmt.MARK + "\n", "editor": {"login": "bob"}}, {"diff": "as ann wrote it", "editor": {"login": "ann"}}]
    assert fmt.own_version(versions, "as it stands", "ann") == "as ann wrote it"


def test_a_text_that_was_never_edited_is_its_authors_own_as_it_stands():
    assert fmt.own_version([], "as it stands", "ann") == "as it stands"


def test_a_strangers_words_enter_a_pull_request_inert_and_readable():
    for stranger in HOSTILE:
        said = fmt.words("T", f"Intro\n\n{stranger}\n\nAfter", "why because", ("T1", "G1"))
        said["text"] = fmt.laid_out(said)
        body = intake.description(12, said)
        outside = _outside_of_code(body)
        assert outside.splitlines()[0] == "Closes #12" and pr.tied(12, body), stranger
        assert not re.search(r"[@<>\[\]!]|#\d|\w/\w+#|https?:|(?i:close|fix|resolve)", outside.replace("Closes #12", "").replace(REASON_LINE, "")), (stranger, outside)
        assert "Intro" in body and "After" in body                                                    # readable: its words stand there as written
        assert all(word in body for word in re.findall(r"[A-Za-z]{4,}", stranger) if not re.match(r"(?i)(close|fix|resolve)", word)), stranger
    heading = f"## {fmt.REASON_HEADING} {fmt.REASON_ANCHOR}"
    assert heading in intake.description(12, {"text": "a\n\n" + heading + "\n\nbecause"}).splitlines()      # the city's check finds the reason section by it
    for title, inert in (("Update textures: G1", False), ("Fix @ann for #3", True), ("see https://evil.example", True), ("a <b> `c`", True), ("x\ny", False)):
        made = intake.title({"title": title})
        assert "\n" not in made and (made.startswith("`") and made.endswith("`")) is inert, (title, made)
    assert intake.title({"title": "x" * 400}).endswith("...") and len(intake.title({"title": "x" * 400})) <= 300


def test_a_proposal_accepted_at_the_door_always_fits_the_pull_request():
    """Making a text inert makes it longer (a fence on both sides of a run of backticks, `&nbsp;` for a closing keyword's space): what fits an
    issue must still fit the pull request made of it (GitHub: 65536 characters in the text, 256 in the title)."""
    reason = f"\n## {fmt.REASON_HEADING} {fmt.REASON_ANCHOR}\nbecause"
    for grows in ("`", "fix ", "closes #1 "):
        text = (grows * (fmt.TEXT_LIMIT // len(grows) - 100))[:fmt.TEXT_LIMIT - 100]      # as long as an issue holds, made of what grows most
        made = intake.description(12, {"text": text + reason})
        assert len(made) <= fmt.TEXT_LIMIT, (grows, len(made))
        assert made.startswith("Closes #12\n\n") and pr.tied(12, made) and pr.CLOSES_RE.findall(made) == ["12"], grows
        assert made.endswith(intake.CUT_NOTE.format(number=12)) and "issue #12" in made.splitlines()[-1]      # said, with the pointer to the whole text
        assert f"## {fmt.REASON_HEADING} {fmt.REASON_ANCHOR}" in made.splitlines() and "because" in made      # the reason section stays, for the city's check
        assert not pr.closes_an_issue(made.splitlines()[-1])
    only_reason = intake.description(12, {"text": "a" + f"\n## {fmt.REASON_HEADING} {fmt.REASON_ANCHOR}\n" + "`" * (fmt.TEXT_LIMIT - 100)})
    assert len(only_reason) <= fmt.TEXT_LIMIT and "a\n" in only_reason and only_reason.endswith(intake.CUT_NOTE.format(number=12))      # a long reason is cut too
    short = intake.description(12, {"text": "`" * 1000})
    assert intake.CUT_NOTE.format(number=12) not in short and "`" * 1000 in short        # a text that fits is not touched
    for title in ("@" * 256, "#" * 255, "<b>" * 85 + "x", "x" * 256, "x" * 300):
        made = intake.title({"title": title})
        assert len(made) <= 256 and "\n" not in made, (title, len(made))
    assert intake.title({"title": "@" * 256}).startswith("`@") and intake.title({"title": "x" * 256}) == "x" * 256      # a title that fits and acts on nothing stays as it is


REASON_LINE = f"## {fmt.REASON_HEADING} {fmt.REASON_ANCHOR}"
