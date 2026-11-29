# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Tests of the machine's judgement: facts in, sentences out. Nothing else is needed for
them: no GitHub, no git, no file.
"""
from __future__ import annotations

import os
import sys

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]      # the tests, the kit

import bounded  # noqa: E402
from issue_stage import issue_publishable as publishable  # noqa: E402

PHONE = "03-1234" + "-5678"       # a telephone-like number, built so that the literal does not stand in the file
LOOKALIKE = ".evil" + ".org"        # an address that only starts like GitHub's noreply address



def test_what_the_machine_refuses_and_what_it_leaves_to_the_pull_request():
    ann = "21+ann@users.noreply.github.com"

    def file(status, mode, path, **more):
        return publishable.handed(publishable.FILE, **{"status": status, "mode": mode, "path": path, "size": 4000, "before": 0, "content": True, "image": path.endswith(".jpg"),
                                                       "begins": True, "extras": [], "readable": True, "active": False, **more})
    fine = {"one_new": True, "workflows": True, "author": ann, "committer": ann, "names": ["Ann", "Ann"],
            "headers": ["tree", "parent", "author", "committer"],
            "message": "Update textures: G1\n\nBuilding: G1",
            "files": [file("M", "100644", "citygml/a.gml"), file("A", "100644", "citygml/tex/new.jpg")],
            "held": ["4dcitygml.json", "citygml/a.gml", "citygml/tex/old.jpg", "citygml/tex/Other.jpg"]}
    judge = lambda **change: publishable.judge(publishable.handed(publishable.FACTS, **{**fine, **change}), ["citygml/"], "ann", 21)   # noqa: E731
    said: list = []
    assert judge() == []
    assert judge(files=[file("A", "100644", "citygml/533946114_bldg-6697.op v2.gml"), file("D", "100644", "citygml/../old.gml")]) == []      # plain names pass
    for change, word in (                                   # may it stand in the repository for ever?
            ({"one_new": False}, "not one new commit"),
            ({"workflows": False}, "workflows have changed since"),
            ({"names": ["Ann", "Ann\nReviewed-by: the city"]}, "name is not one short plain line"),
            ({"names": ["A" * 61, "Ann"]}, "name is not one short plain line"),
            ({"names": ["", "Ann"]}, "name is not one short plain line"),
            ({"files": [file("M", "100644", "citygml/tex/old.jpg", extras=["Exif or XMP"])]}, "more than its picture"),     # a replaced image is new all the same
            ({"files": [file("A", "100644", "citygml/tex/odd.jpg", readable=False)]}, "cannot be read"),
            ({"files": [file("A", "100644", ".github/workflows/x.yml")]}, "not data"),
            ({"files": [file("M", "100644", "4dcitygml.json")]}, "not data"),
            ({"files": [file("A", "100644", "citygml/run.sh")]}, "not data"),
            ({"files": [file("A", "100644", "/citygml/a.gml")]}, "not data"),                                   # a leading slash
            ({"files": [file("A", "100644", "elsewhere/a.gml")]}, "not data"),
            ({"files": [file("A", "100644", "citygml/a\x1b[2K.jpg")]}, "unusual characters"),
            ({"files": [file("T", "120000", "citygml/a.gml")]}, "not a plain file"),
            ({"files": [file("M", "100755", "citygml/a.gml")]}, "not a plain file"),
            ({"files": [file("A", "120000", "citygml/tex/link.jpg")]}, "not a plain file"),
            ({"files": [file("A", "160000", "citygml/sub.gml", size=0, content=False)]}, "not a plain file"),     # a link to another repository
            ({"files": [file("A", "100644", "citygml/odd.gml", size=0, content=False)]}, "not a plain file"),     # named a file, and git holds none
            ({"files": [file("A", "100644", "citygml/b\ufffd.gml")]}, "unusual characters"),                      # a name that was not UTF-8
            *[({"files": [file("A", "100644", path)]}, "unusual characters") for path in (          # a tree may hold these; a checkout will not
                "citygml/../a.gml", "citygml/./a.gml", "citygml//a.gml", "citygml/.../a.gml", "citygml/ /a.gml", "citygml/a/../../.github/x.gml",
                "citygml/.git/a.gml", "citygml/.GIT/a.gml", "citygml/.Git./a.gml", "citygml/GIT~1/a.gml", "citygml/a\\b.gml", "citygml/a\0b.gml",
                "citygml/a\x07.gml", "citygml/a\n.gml", "citygml/tex/../b.jpg")],
            ({"names": ["Ann\ufffd", "Ann"]}, "name is not one short plain line"),
            ({"message": "Update \ufffd\ufffd"}, "message is not text that can be read"),
            ({"files": [file("A", "100644", "citygml/tex/huge.jpg", size=publishable.MAX_IMAGE + 1)]}, "too large"),
            ({"files": [file("A", "100644", f"citygml/tex/a{at}.jpg") for at in range(publishable.MAX_FILES + 1)]}, f"changes more than {publishable.MAX_FILES} files"),
            ({"files": [file("A", "100644", "citygml/a.gml", size=publishable.MAX_DATA), file("M", "100644", "citygml/b.gml", size=publishable.MAX_DATA, before=publishable.MAX_DATA)]},
             "the changed files are 1610612736 bytes together"),                 # each below its own limit; a modified file is read in both versions
            ({"files": [file("A", "100644", "citygml/tex/page.jpg", begins=False)]}, "not the kind of image its name says"),
            ({"files": [file("A", "100644", "citygml/tex/camera.jpg", extras=["Exif or XMP"])]}, "more than its picture (Exif or XMP)"),
            ({"author": "22+bob@users.noreply.github.com"}, "noreply address"),
            ({"committer": "someone@example.invalid"}, "noreply address"),
            ({"author": "", "committer": ""}, "noreply address"),
            ({"message": "Update\n\nco-authored-by: x <x@example.invalid>"}, "co-author line"),
            ({"message": "Update\n\nFixes #12"}, "closing keyword with an issue after it"),                      # GitHub closes it when the city merges
            ({"message": "Update\n\nthis closes: GH-3"}, "closing keyword with an issue after it"),
            ({"message": "Update\n\nRESOLVED  : owner/repo#4"}, "closing keyword with an issue after it"),
            ({"message": "Update\n\nfix https://github.com/owner/repo/issues/1"}, "closing keyword with an issue after it"),
            ({"message": "Update\n\nThanks @someone"}, "names an account with an @"),                        # GitHub notifies it
            ({"message": "(@some-org/team) Update"}, "names an account with an @"),
            ({"message": "Update\n\nReviewed-by: Someone <s@example.invalid>"}, "reads as someone's review"),
            ({"message": "Update\0Mr X lives at ..."}, "holds a NUL byte"),                                          # git shows it up to there
            ({"headers": ["tree", "parent", "author", "committer", "gpgsig"]}, "carries a signature (gpgsig)"),
            ({"headers": ["tree", "parent", "author", "committer", "gpgsig-sha256", "gpgsig-sha256"]}, "carries a signature (gpgsig-sha256)"),
            ({"headers": ["tree", "parent", "author", "committer", "encoding"]}, "data besides the change itself, or in the wrong place: 'encoding'"),
            ({"headers": ["tree", "parent", "author", "committer", "mergetag"]}, "in the wrong place: 'mergetag'"),
            ({"headers": ["tree", "parent", "author", "committer", "x-note\x1b[2K"]}, "in the wrong place: 'x-note\\x1b[2K'"),
            ({"headers": ["tree", "parent", "author", "author", "committer"]}, "in the wrong place: 'author'"),             # one of them twice
            ({"headers": ["tree", "parent", "committer", "author"]}, "in the wrong place: 'author'"),
            ({"headers": ["tree", "parent", "author", "committer", "tree"]}, "in the wrong place: 'tree'"),
            ({"files": [file("A", "100644", "citygml/tex/OLD.jpg")]}, "differs only in case or in form from another file of the city"),      # old.jpg is the city's
            ({"files": [file("A", "100644", "citygml/tex/k.jpg")], "held": ["citygml/tex/\u212a.jpg"]}, "differs only in case or in form"),   # the Kelvin sign folds to k
            ({"files": [file("A", "100644", "citygml/tex/ss.jpg")], "held": ["citygml/tex/\u00df.jpg"]}, "differs only in case or in form"),    # and the sharp s to ss
            ({"files": [file("A", "100644", "citygml/b.gml", active=True)]}, "names a web page namespace (XHTML or SVG)"),
            ({"files": [file("M", "100644", "citygml/a.gml", active=True)]}, "a city's data is published as it is"),
            ({"headers": [""]}, "in the wrong place: ''")):
        found = judge(**change)
        assert len(found) == 1 and word in found[0], (change, found)
        said.append(found[0])
    for message in ("Update attributes (Name): Fixed roof \u2192 Closed 3 gaps\n\n- Name: a \u2192 b\n\nChecked \"city@example.invalid\" and corrected \"Use\" from \"1\" to \"2\".\n\n"
                    "Building: G1\nRights-Text: 2026-11-29\nCreated-By: citygml-attr-editor/1.6.0",       # what the editors and the connector write
                    "Add textures (6 faces): G1\n\n- (no existing texture) \u2192 tex/a.jpg\n\nThe wall was fixed up, see 12 and #12 as a number.\n\nBuilding: G1\nRights-Text: 2026-11-29\nCreated-By: citygml-tex-editor",
                    "Update attributes from 3DCityDB: BLD_0001\n\nBuilding: BLD_0001\nRights-Text: 2026-11-29",
                    "Update\n\nContact: Ann <21+ann@users.noreply.github.com>", "Fixes the roof; resolve it later; closes a gap #"):
        assert judge(message=message) == [], message            # a word that closes nothing, an address, an @ inside a word: nothing GitHub acts on
    for login, user_id, address in (("some-app", None, "None+some-app@users.noreply.github.com"), ("", None, "None+@users.noreply.github.com"),
                                    ("ann", True, "True+ann@users.noreply.github.com"), ("ann", "21", ann)):
        facts = publishable.handed(publishable.FACTS, **{**fine, "author": address, "committer": address})
        assert publishable.judge(facts, ["citygml/"], login, user_id) == [publishable.refusal("sender")], login   # an account without an id has no such address
    for name, (ground, _asked, sentence) in publishable.REFUSALS.items():     # every refusal there is has been seen above
        seen = name in publishable.AT_RECEIVING or any(told.startswith(sentence.split("{")[0]) for told in said)   # (two are git's: the cycle)
        assert ground in publishable.GROUNDS and seen, name
    assert all(any(told.startswith(s.split("{")[0]) for _g, _a, s in publishable.REFUSALS.values()) for told in said)   # and no other
    both = judge(files=[file("A", "100644", "citygml/tex/x.jpg"), file("A", "100644", "citygml/tex/X.jpg")])      # two of one change: each is named
    assert both == [publishable.refusal("same-name", path=path) for path in ("citygml/tex/x.jpg", "citygml/tex/X.jpg")]
    assert judge(files=[file("D", "000000", "citygml/tex/old.jpg"), file("A", "100644", "citygml/tex/OLD.jpg")]) == []   # a rename of case only leaves one file
    assert judge(files=[file("M", "100644", "citygml/tex/Other.jpg")], held=["citygml/tex/Other.jpg"]) == []             # a change of a file is no second file
    assert publishable.folded("citygml/caf\u00e9.gml") == publishable.folded("CITYGML/cafe\u0301.GML") and publishable.folded("a") != publishable.folded("b")
    for change in (                                         # is it right? Not asked here: the pull request's checks say
            {"files": [file("M", "100644", "citygml/tex/old.jpg")]},          # an existing image replaced
            {"files": [file("D", "000000", "citygml/tex/old.jpg")]},          # a file taken away
            {"files": []},                                                    # nothing changed
            {"headers": ["tree", "author", "committer"]},                     # no parent, two parents: "not one new commit" says it
            {"headers": ["tree", "parent", "parent", "author", "committer"]},
            {"message": "no building named, no reason given"}):
        assert judge(**change) == [], change


def test_what_names_a_web_page_namespace_is_found_as_a_quoted_value_only():
    for text in (b'<a xmlns="http://www.w3.org/1999/xhtml"/>', b"<a xmlns:h='http://www.w3.org/1999/xhtml'/>", b'<svg xmlns="http://www.w3.org/2000/svg"/>',
                 b'<x>' + b'z' * 100000 + b'<s xmlns="http://www.w3.org/2000/svg"/></x>'):
        assert publishable.names_active_content(text), text[-60:]
    for text in (b"<!-- see http://www.w3.org/1999/xhtml -->", b'<a b="http://www.w3.org/1999/xhtml/more"/>', b'<a xmlns="http://www.opengis.net/gml"/>', b""):
        assert not publishable.names_active_content(text), text


def test_what_only_people_can_judge_is_said_to_them():
    now = f"<name>Call {PHONE} or mail someone@example.invalid</name>"
    raised = publishable.alerts([("message", "see https://example.invalid/x"), ("change", now, "a.gml"),
                              ("change", "z" * 600, "b.gml"), ("description", "nothing of note 35.6812 139.7671"), ("title", "z" * 600)],
                             [("tex/small.jpg", 190, 130), ("tex/wall.jpg", 2048, 1024)], removed=["tex/old.jpg"])
    assert [alert.split(":")[0] for alert in raised] == [
        "the commit message holds a web address", "the change of a.gml holds an e-mail address",
        "the change of a.gml holds a telephone number, as it seems", "the change of b.gml is long (600 characters)",
        "a large image (2048 x 1024 pixels), look at it enlarged", "removes tex/old.jpg"]
    own = {"login": "ann", "user_id": 21}                       # the sender's own noreply address is no one else's
    assert publishable.alerts([("message", "by 21+ann@users.noreply.github.com.")], [], **own) == []
    for other in ("22+bob@users.noreply.github.com", "a@users.noreply.github.com" + LOOKALIKE, "21+ann@users.noreply.github.com" + LOOKALIKE):
        assert publishable.alerts([("message", f"by {other}")], [], **own) == [f"the commit message holds an e-mail address: {other!r}"], other
    assert publishable.alerts([("message", "by 21+ann@users.noreply.github.com")], []) != []      # with no sender known, every address
    packed = "QUJD" * 300                                          # 1200 characters of base64, as they stand in a data file
    wrapped = "\n".join("    " + packed[at:at + 76] for at in range(0, len(packed), 76))
    pointed = publishable.alerts([("change", "<a>caf\ufffd\ufffd</a>", "c.gml"), ("change", f"<bin>{packed[:1000]}</bin>", "d.gml")], [])
    assert pointed == ["the change of c.gml holds bytes that are not text (2 places)", "the change of d.gml is long (1011 characters): read all of it",
                       "the change of d.gml holds a long run of base64 (1000 characters)"]          # pointed at, not refused
    raised += [pointed[0], pointed[2]]
    assert all(sum(words in alert for alert in raised) == 1 for words in publishable.ALERTS)       # each alert there is, once
    assert publishable.alerts([("change", f"<bin>\n{wrapped}\n</bin>", "d.gml")], []) == [
        "the change of d.gml is long (1292 characters): read all of it", "the change of d.gml holds a long run of base64 (1200 characters)"]
    assert publishable.alerts([("message", "Update\n" + "x" * 600)], []) == ["the commit message is long (607 characters): read all of it"]
    for quiet in (packed[:999], "The building at the corner was rebuilt after the fire and has four storeys now. " * 40,
                  "<gml:posList>" + "35.681236 139.767125 3.25 " * 400 + "</gml:posList>", "0123456789abcdef0123456789abcdef01234567\n" * 20 + "x"):
        assert not [alert for alert in publishable.alerts([("change", quiet, "e.gml")], []) if "base64" in alert], quiet[:30]
    assert publishable.alerts([("description", packed), ("message", "caf\ufffd"), ("title", packed)], []) == []      # asked of changed data only
    assert publishable.BASE64_RUN == 1000
    assert set(publishable.tables()) == {"refusals", "alerts"}


def test_an_address_is_found_as_the_pattern_finds_it_and_a_long_run_of_letters_takes_no_time():
    bounded.within(30, __name__, "an_address_is_found_in_linear_time")


def an_address_is_found_in_linear_time():
    import random
    import re
    pattern = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")           # what is looked for; by itself it is slow on long runs
    random.seed(7)
    texts = ["".join(random.choice("ab.+-@_ \n1\u7406") for _ in range(random.randint(0, 40))) for _ in range(5000)]
    texts += ["mail someone@example.invalid.", "<a>x@y</a> then first.last+tag@sub-domain.example.org, more", "@example.org", "a@b", "a@@b.c d@e.f"]
    for text in texts:
        found = pattern.search(text)
        assert publishable._address(text) == (found.group(0) if found else None), text
    for long in ("A" * 40000, "A" * 400000 + " x@example.invalid", "@" * 100000, "a@" * 100000, "@" + "a" * 200000, ("a" * 50 + "@" + "b" * 50 + " ") * 2000,
                 ("A" * 999 + ".") * 2000, ("A" * 19 + " ") * 100000, ("A" * 20 + "\n") * 49 + "." + ("A" * 20 + "\n") * 100000):
        raised = publishable.alerts([("change", long, "a.gml")], [])
        assert ("e-mail" in raised[0]) == ("x@example.invalid" in long), long[:20]


def test_what_a_stranger_wrote_is_looked_at_in_time_linear_in_its_length():
    bounded.within(30, __name__, "what_a_stranger_wrote_is_looked_at_in_linear_time")


def what_a_stranger_wrote_is_looked_at_in_linear_time():
    """65,000 characters of the worst input for each pattern the judge and the alerts run on a stranger's text: well under a second
    (the bound is generous, for a loaded machine)."""
    n = 65000
    worst = ["@" * n, "a@" * (n // 2), "@a" * (n // 2), "a" * n + "@b", "@" + "a." * (n // 2), "x@b.c " * (n // 6), "a@b" * (n // 3), "http:/" * (n // 6),
             "1" * n, "1 " * (n // 2), "12-34-" * (n // 6), "a" * 20 + " " * n + "b", ("a" * 19 + " ") * (n // 20), ("a" * 20 + "=" * 10 + " ") * (n // 31),
             "a" * 20 + "=" * n, "a" * 20 + " " * (n // 2) + "=" * (n // 2), "co-authored-by" * (n // 14), "\n" * n, "a" * n + "\n", "close " * (n // 6), "@" + "a" * n,
             "citygml/" + "a/" * (n // 2) + ".gml", "citygml/" + "." * n + ".gml", "citygml/" + " " * n + ".gml", "citygml/" + "../" * (n // 3) + "a.gml"]
    ann = "21+ann@users.noreply.github.com"
    fact = lambda path, text: publishable.handed(publishable.FACTS, one_new=True, workflows=True, headers=["tree", "parent", "author", "committer"], author=ann,
                                                 committer=ann, names=[text[:60], "Ann"], message=text, held=[], files=[publishable.handed(
                                                     publishable.FILE, status="A", mode="100644", path=path, size=1, before=0, content=True, image=False,
                                                     begins=True, extras=[], readable=True, active=False)])
    for text in worst:
        publishable.alerts([("description", text), ("message", text), ("change", text, "a.gml")], [], "ann", 21)
        publishable.judge(fact(text if text.startswith("citygml/") else "citygml/a.gml", text), ["citygml/"], "ann", 21)
