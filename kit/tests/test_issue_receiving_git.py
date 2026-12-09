# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The receiving with real git: a proposal is a real bundle, taken in by `issue_receiving.received` into a
throwaway repository, and what git and the machine say of it is what is asserted. Each rule of the receiving that
the stand-in tests cannot hold has its case here: one new commit on the city's main, the workflows as the city has
them, a bundle that is whole and builds on the city, one branch with a safe name, the objects check of the fetch, the
commit the issue names, and what the machine refuses in the commit itself (the cases a manual cycle script used to
run). No commit is made with git: commit objects are written by hand (plumbing.commit), so no identity is read.
"""
from __future__ import annotations

import contextlib
import os
import struct
import sys
from unittest import mock
from xml.etree import ElementTree

import pytest

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]      # the tests, the kit

from issue_stage import issue_publishable as publishable  # noqa: E402
from issue_stage import issue_receiving as receiving  # noqa: E402
from issue_stage import issue_showing as showing  # noqa: E402
from shared.git_client import joined  # noqa: E402
from workflow import issue_run  # noqa: E402
import plumbing  # noqa: E402
from plumbing import ANN, put, raw, repository  # noqa: E402
from test_image_head import jpeg  # noqa: E402

DECLARATION = b'{"data_dirs": ["citygml"]}'
GML = b"<a><n>%d</n></a>"
PICTURE = jpeg(80, 640, 480)
CAMERA = PICTURE[:2] + b"\xff\xe1" + struct.pack(">H", 16) + b"Exif\x00\x00MM\x00*\x00\x00\x00\x08" + PICTURE[2:]      # as a camera writes it


class World:
    """The sender's repository, the city (a bare clone of it) and the intake's clone of the city, all in one folder."""

    def __init__(self, tmp_path):
        self.root = tmp_path
        self.sender, self.city, self.clone = (str(tmp_path / name) for name in ("sender.git", "city.git", "clone"))
        repository(self.sender, bare=True)
        self.files = {"4dcitygml.json": DECLARATION, ".github/workflows/ci.yml": b"on: push\n", "citygml/a.gml": GML % 2, "citygml/tex/old.jpg": PICTURE}
        self.main = self.commit(self.files)
        put(self.sender, "update-ref", "refs/heads/main", self.main)
        put(tmp_path, "clone", "-q", "--bare", self.sender, self.city)
        put(tmp_path, "clone", "-q", "--no-checkout", self.city, self.clone)

    def tree(self, files: dict) -> str:
        """A tree object from {path: content or (mode, content)}, folders made as needed."""
        root: dict = {}
        for path, entry in files.items():
            *folders, name = path.split("/")
            node = root
            for folder in folders:
                node = node.setdefault(folder, {})
            node[name] = entry if isinstance(entry, tuple) else ("100644", entry)

        def written(node: dict) -> str:
            lines = [f"040000 tree {written(entry)}\t{name}" if isinstance(entry, dict)
                     else f"{entry[0]} blob {put(self.sender, 'hash-object', '-w', '--stdin', data=entry[1])}\t{name}" for name, entry in node.items()]
            return put(self.sender, "mktree", data=("\n".join(lines) + "\n").encode())
        return written(root)

    def commit(self, files: dict, parents=(), message: bytes = b"Update\n", who: bytes = ANN) -> str:
        return plumbing.commit(self.sender, self.tree(files), parents, message, who)

    def propose(self, changes: dict, ref: str = "refs/heads/x", base=None, message: bytes = b"Update\n", who: bytes = ANN) -> tuple:
        """(bundle, the commit): one commit that makes `changes` ({path: content or None to take away}) on `base` (the city's main when not given),
        as the bundle the editors send: the commit and what the city lacks of its history."""
        base = base or self.main
        files = {path: content for path, content in {**self.tree_files(base), **changes}.items() if content is not None}
        head = self.commit(files, [base], message, who)
        return self.bundle([ref], [base], {ref: head}), head

    def tree_files(self, commit: str) -> dict:
        names = put(self.sender, "ls-tree", "-r", "-z", "--name-only", commit).split("\0")[:-1]
        return {name: raw(self.sender, "cat-file", "blob", f"{commit}:{name}") for name in names}

    def bundle(self, refs: list, prerequisites: list, pointing: dict) -> bytes:
        for ref, commit in pointing.items():
            if ref != "HEAD":
                put(self.sender, "update-ref", ref, commit)
        path = str(self.root / "out.bundle")
        if os.path.exists(path):
            os.remove(path)
        put(self.sender, "bundle", "create", "-q", path, *refs, *(f"^{p}" for p in prerequisites))
        with open(path, "rb") as fh:
            return fh.read()

    def city_moves(self, files: dict) -> str:
        """The city's main moves on (one more commit of its own), and the intake's clone does not know it yet."""
        main = plumbing.commit(self.sender, self.tree({**self.files, **files}), [self.main], b"City\n")
        self.city_takes(main)
        return main

    def city_takes(self, commit: str) -> None:
        put(self.sender, "update-ref", f"refs/taken/{commit}", commit)
        put(self.city, "fetch", "-q", self.sender, f"refs/taken/{commit}:refs/taken/{commit}")
        put(self.city, "update-ref", "refs/heads/main", commit)

    def got(self, cargo: bytes, head: str, author: str = "ann", author_id: int = 21) -> dict:
        return {"cargo": cargo, "head": head, "author": author, "author_id": author_id, "words": {"text": "Counted on site.\n", "title": "Update building info"}}

    def receive(self, cargo: bytes, head: str, checks=None, **who):
        """What the receiving makes of it: (the problems it found, the facts) or, when it refuses outright, ([the sentence], None)."""
        try:
            with receiving.received(self.clone, self.got(cargo, head, **who), checks) as (_repo, found):
                return found["problems"], found
        except receiving.Refused as refused:
            return [str(refused)], None
        except ValueError as refused:
            return [str(refused)], None


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def refused_with(problems: list, word: str) -> None:
    assert len(problems) == 1 and word in problems[0], problems


BUNDLE = receiving.REFUSED + publishable.refusal("bundle")


def test_a_sound_proposal_passes_with_real_git(world):
    cargo, head = world.propose({"citygml/a.gml": GML % 3})
    problems, found = world.receive(cargo, head)
    assert problems == [] and found["head"] == head and found["base"] == world.main
    assert found["facts"]["one_new"] is True and found["facts"]["workflows"] is True and found["facts"]["headers"] == ["tree", "parent", "author", "committer"]


def test_exactly_one_new_commit_on_the_citys_main_is_asked_of_git(world):
    one_new = publishable.refusal("one-commit")
    first, first_head = world.propose({"citygml/a.gml": GML % 3})                                   # two commits, the second on the first
    second = world.commit({**world.tree_files(first_head), "citygml/a.gml": GML % 4}, [first_head])
    two = world.bundle(["refs/heads/two"], [world.main], {"refs/heads/two": second})
    assert world.receive(two, second)[0] == [one_new]
    root = world.commit({**world.files, "citygml/a.gml": GML % 3})                                    # a commit on no parent
    assert world.receive(world.bundle(["refs/heads/root"], [], {"refs/heads/root": root}), root)[0] == [one_new]
    side = world.commit({**world.files, "citygml/a.gml": GML % 5}, [world.main])                      # a merge of the city's main and a commit it lacks
    merge = world.commit({**world.files, "citygml/a.gml": GML % 5}, [world.main, side])
    assert world.receive(world.bundle(["refs/heads/merge"], [world.main], {"refs/heads/merge": merge}), merge)[0] == [one_new]
    cargo, head = world.propose({"citygml/a.gml": GML % 6})                                           # one the city has meanwhile taken in
    world.city_takes(head)
    assert world.receive(cargo, head)[0] == [one_new]
    cargo, head = world.propose({"citygml/a.gml": GML % 7}, base=head)                                # and a new one on that main is fine
    assert world.receive(cargo, head)[0] == []


def test_a_proposal_made_before_the_city_changed_its_workflows_is_refused_and_one_before_other_changes_is_not(world):
    cargo, head = world.propose({"citygml/a.gml": GML % 3})
    world.city_moves({"citygml/other.gml": GML % 9})                                                  # a change of data: the base is still the city's
    assert world.receive(cargo, head)[0] == []
    world.city_moves({".github/workflows/of-the-city.yml": b"on: push\n"})
    refused_with(world.receive(cargo, head)[0], "workflows have changed since")


def test_in_a_run_a_proposal_is_judged_on_the_main_the_run_read_whatever_the_city_did_since(world):
    cargo, head = world.propose({"citygml/a.gml": GML % 3})
    read = world.main                                                                                 # the main the run's first job checked out
    world.city_moves({".github/workflows/of-the-city.yml": b"on: push\n"})                            # on the main of this moment it would be refused
    with receiving.received(world.clone, world.got(cargo, head), None, read) as (_repo, found):
        assert found["problems"] == [], found["problems"]


def test_outside_a_run_the_intake_judges_on_the_citys_main_of_this_moment(world):
    moved = world.city_moves({"citygml/other.gml": GML % 9})                                          # the intake's clone has not seen it yet
    cargo, head = world.propose({"citygml/a.gml": GML % 3}, base=moved)
    problems, found = world.receive(cargo, head)                                                      # no base handed in: the main is fetched first
    assert (problems, found and found["base"]) == ([], moved)


def test_the_judging_step_works_in_a_checkout_by_commit_id_that_has_no_branch(world, tmp_path):
    cargo, head = world.propose({"citygml/a.gml": GML % 3})
    runner = repository(str(tmp_path / "runner"))                                                     # the runner's checkout, made by commit id:
    put(runner, "fetch", "-q", world.city, "+refs/heads/*:refs/remotes/origin/*")                     # the city's branches as remote ones only,
    put(runner, "update-ref", "--no-deref", "HEAD", world.main)                                       # and HEAD on the commit itself
    assert put(runner, "for-each-ref", "refs/heads") == ""
    event, output = tmp_path / "event.json", tmp_path / "output"
    event.write_text('{"action": "edited", "issue": {"number": 7}}', encoding="utf-8")
    (tmp_path / issue_run.KEPT).write_text(issue_run.kept({**world.got(cargo, head), "number": 7}), encoding="utf-8")
    env = {"GITHUB_EVENT_PATH": str(event), "GITHUB_REPOSITORY": "owner/repo", "GITHUB_OUTPUT": str(output), "RUNNER_TEMP": str(tmp_path),
           "GITHUB_WORKSPACE": runner}
    with mock.patch.dict(os.environ, env):
        issue_run.main(["judge"], received=receiving.received, refused=receiving.REFUSED)
    assert output.read_text(encoding="utf-8") == "found=[]\n"                                         # judged, and nothing refused


def test_a_bundle_that_is_damaged_or_builds_on_what_the_city_lacks_is_refused(world):
    cargo, head = world.propose({"citygml/a.gml": GML % 3})
    assert world.receive(cargo[:-40], head)[0] == [BUNDLE] and world.receive(b"not a bundle at all\n", head)[0] == [BUNDLE]
    middle = world.commit({**world.files, "citygml/a.gml": GML % 4}, [world.main])                    # a commit the city does not have ...
    last = world.commit({**world.files, "citygml/a.gml": GML % 5}, [middle])
    lacking = world.bundle(["refs/heads/last"], [middle], {"refs/heads/last": last})                  # ... which the bundle builds on, and leaves out
    assert world.receive(lacking, last)[0] == [BUNDLE]


def test_a_bundle_holds_one_branch_and_a_safe_name_is_asked_of_it(world):
    base = world.commit({**world.files, "citygml/a.gml": GML % 3}, [world.main])
    for name, refs in (("a tag", ["refs/tags/v1"]), ("the head", ["HEAD"]), ("a sign git allows", ["refs/heads/a+b"]), ("a name that is no ascii", ["refs/heads/xé"]),
                       ("two branches", ["refs/heads/x", "refs/heads/y"])):
        pointing = {ref: base for ref in refs if ref != "HEAD"}
        if refs == ["HEAD"]:
            put(world.sender, "update-ref", "refs/heads/other", base)
            put(world.sender, "symbolic-ref", "HEAD", "refs/heads/other")
        assert world.receive(world.bundle(refs, [world.main], pointing), base)[0] == [BUNDLE], name
    assert world.receive(world.bundle(["refs/heads/f/a.b_c-d"], [world.main], {"refs/heads/f/a.b_c-d": base}), base)[0] == []   # the plain ones pass


def test_the_objects_of_a_bundle_are_checked_when_they_are_fetched(world):
    blob = bytes.fromhex(put(world.sender, "hash-object", "-w", "--stdin", data=GML % 3))
    twice = b"100644 a.gml\0" + blob + b"100644 a.gml\0" + blob                                       # a tree that names one file twice: git fsck's error
    bad_tree = put(world.sender, "hash-object", "-t", "tree", "-w", "--stdin", "--literally", data=twice)
    head = plumbing.commit(world.sender, bad_tree, [world.main])
    cargo = world.bundle(["refs/heads/x"], [world.main], {"refs/heads/x": head})
    assert world.receive(cargo, head)[0] == [BUNDLE]


def test_the_bundle_must_hold_the_commit_the_issue_names(world):
    cargo, head = world.propose({"citygml/a.gml": GML % 3})
    other, other_head = world.propose({"citygml/a.gml": GML % 4}, ref="refs/heads/y")
    assert world.receive(cargo, other_head)[0] == [receiving.REFUSED + publishable.refusal("named-commit")]
    assert world.receive(other, head)[0] == [receiving.REFUSED + publishable.refusal("named-commit")]
    assert world.receive(cargo, head)[0] == []


def test_what_the_machine_refuses_in_the_commit_itself_is_found_in_a_real_bundle(world):
    cases = (                                              # (what is sent, the sentence that must be in the one refusal)
        ({".github/workflows/x.yml": b"on: pull_request\n"}, "changes a file that is not data"),
        ({"elsewhere/a.gml": GML % 3}, "changes a file that is not data"),                              # data in no data folder
        ({"citygml/a.gml": b'<a><h:script xmlns:h="http://www.w3.org/1999/xhtml">alert(1)</h:script></a>'}, "names a web page namespace"),       # a tile that would act in a browser
        ({"citygml/b.gml": b"<a><svg xmlns='http://www.w3.org/2000/svg'/></a>"}, "names a web page namespace"),
        ({"citygml/a.gml": ("100755", GML % 3)}, "not a plain file"),
        ({"citygml/tex/from_a_camera.jpg": CAMERA}, "more than its picture (Exif or XMP)"),
        ({"citygml/tex/old.jpg": CAMERA}, "more than its picture (Exif or XMP)"),                       # an image of the city replaced by one from a camera
        ({"citygml/tex/OLD.jpg": PICTURE}, "differs only in case or in form"),                          # next to old.jpg: one overwrites the other on a Mac
    )
    for changes, word in cases:
        cargo, head = world.propose(changes)
        refused_with(world.receive(cargo, head)[0], word)
    cargo, head = world.propose({"citygml/a.gml": b"<a><!-- http://www.w3.org/1999/xhtml --></a>"})      # named in a comment, not as a value: passes
    assert world.receive(cargo, head)[0] == []
    cargo, head = world.propose({"citygml/a.gml": GML % 3})
    refused_with(world.receive(cargo, head, author="bob", author_id=22)[0], "noreply address of the account that sent the issue")
    cargo, head = world.propose({"citygml/tex/x.jpg": PICTURE, "citygml/tex/X.jpg": PICTURE})
    assert world.receive(cargo, head)[0] == [publishable.refusal("same-name", path=path) for path in ("citygml/tex/X.jpg", "citygml/tex/x.jpg")]
    cargo, head = world.propose({"citygml/tex/OLD.jpg": PICTURE, "citygml/tex/old.jpg": None})        # a rename of case only is one file
    assert world.receive(cargo, head)[0] == []


def test_the_citys_checks_judge_a_commit_the_machine_passes_and_are_not_asked_of_one_it_refuses(world):
    trees: list = []

    def checks(repo, tree, base, head, _title, _text):
        trees.append(tree)
        assert put(repo, "cat-file", "-t", head) == "commit" and not os.path.exists(os.path.join(tree, ".git"))
        bad = []
        for path in put(repo, "diff", "--name-only", base, head).split():
            if path.endswith(".gml"):
                try:
                    ElementTree.parse(os.path.join(tree, path))
                except ElementTree.ParseError as exc:
                    bad.append(f"{path}: not well-formed: {exc}")
        return [("CityGML format", True, bad)] * bool(bad)
    cargo, head = world.propose({"citygml/a.gml": (GML % 3)[:-5]})                                     # a data file whose end is cut off
    problems, found = world.receive(cargo, head, checks)
    refused_with(problems, "the city's checks found something that has to be put right: CityGML format")
    assert found["checked"][0][0] == "CityGML format" and "not well-formed" in found["checked"][0][2][0] and len(trees) == 1
    assert not os.path.exists(trees[0])      # the worktree is gone again
    cargo, head = world.propose({"citygml/tex/from_a_camera.jpg": CAMERA})                             # the machine refuses it first: not checked out
    refused_with(world.receive(cargo, head, checks)[0], "more than its picture")
    assert len(trees) == 1
    cargo, head = world.propose({"citygml/a.gml": GML % 3})
    assert world.receive(cargo, head, checks)[0] == [] and len(trees) == 2


def test_the_gate_pushes_the_commit_object_the_bundle_holds_and_no_other(world):
    cargo, head = world.propose({"citygml/a.gml": GML % 3})
    with contextlib.ExitStack() as stack:
        push, _asked = stack.enter_context(receiving.gate(world.clone)(world.got(cargo, head)))
        push("branch-of-the-city")
    assert put(world.city, "rev-parse", "refs/heads/branch-of-the-city") == head      # origin of the clone is the city
    pushed, sent = raw(world.city, "cat-file", "commit", head), raw(world.sender, "cat-file", "commit", head)
    assert pushed == sent                                                                              # every byte of the object
    changed, changed_head = world.propose({"citygml/a.gml": GML % 3}, ref="refs/heads/y", message=b"Update!\n")     # one byte more in the message: another commit
    assert changed_head != head
    with pytest.raises(ValueError) as told:                                                            # the bundle of the one, the name of the other
        with receiving.gate(world.clone)(world.got(changed, head)):
            raise AssertionError("taken in")
    assert str(told.value) == receiving.REFUSED + publishable.refusal("named-commit")


def test_a_small_bundle_that_unpacks_huge_is_refused_by_size_after_the_fetch_and_nothing_of_it_is_read(world, monkeypatch):
    # KNOWN LIMIT, shown: git has no argument that bounds what a delta unpacks to while a bundle is fetched (`index-pack --max-input-size`
    # bounds the pack that comes in, not what it holds; core.bigFileThreshold streams a blob that is no delta; no setting bounds a delta's
    # result), so the fetch does the expansion and `git_client.TIMEOUT` bounds its time. What holds is that the sizes are then asked of git
    # before any file is read: two blobs of zeros, the second a delta on the first, a few KB of bundle and 8 MB of content.
    zeros = 4 * 2**20
    cargo, head = world.propose({"citygml/a.gml": b"\0" * zeros, "citygml/b.gml": b"\0" * (zeros + 1)})
    assert len(cargo) < 30000
    read: list = []
    real = receiving.blob
    monkeypatch.setattr(receiving, "blob", lambda repo, name: read.append(name) or real(repo, name))
    monkeypatch.setattr(publishable, "MAX_TOTAL", 8 * 2**20)
    problems, found = world.receive(cargo, head)
    assert problems == [publishable.refusal("total-size", size=2 * zeros + 1 + len(GML % 2))] and read == [] and found["texts"] == [] and found["stored"] == []


def changed(world, old: bytes, new: bytes) -> dict:
    """What is found of a proposal that makes the city's data file `old` into `new`."""
    main = world.city_moves({"citygml/a.gml": old})
    cargo, head = world.propose({"citygml/a.gml": new}, base=main)
    problems, found = world.receive(cargo, head)
    assert problems == []
    return found


@pytest.mark.parametrize("end", [b"\n", b"\r\n"])
def test_two_edits_far_apart_show_their_lines_and_nothing_between_them(world, end):
    phone = b"03-1234" + b"-5678"                                                          # built so that the literal does not stand in the file
    between = [b"<t>%s http://example.invalid/%d</t>" % (phone, at) for at in range(200)]    # unchanged: neither shown nor pointed at
    old = [b"<a>", b"<name>Old</name>", *between, b"</a>", b""]
    new = [b"<a>", b"<name>New</name>", *between, b"<added/>", b"</a>", b""]
    found = changed(world, end.join(old), end.join(new))
    assert found["texts"] == [("citygml/a.gml", [("<name>Old</name>\n", "<name>New</name>\n"), ("", "<added/>\n")])]     # the n-th place before beside the n-th after
    assert joined(found["texts"][0][1]) == ("<name>Old</name>\n", "<name>New</name>\n\u2026\n<added/>\n")      # the text the city's check prints
    assert found["alerts"] == []


def test_a_change_that_only_adds_in_two_places_prints_in_the_check_as_it_did_before_the_places_were_aligned(world, tmp_path):
    found = changed(world, b"<a>\n<b>\n<c>\n", b"<a>\n<x/>\n<b>\n<y/>\n<c>\n")
    assert found["texts"] == [("citygml/a.gml", [("", "<x/>\n"), ("", "<y/>\n")])]                       # aligned for the screen
    lines = showing.look(7, {**found, "pictures": [], "earlier": {}, "data": []}, str(tmp_path))
    target = os.path.join(str(tmp_path), "issue7_text0.txt")
    at = lines.index(f"  new text in 'citygml/a.gml' (12 characters, all of it in {target}):")
    assert not any(line.startswith("    was") for line in lines)                                          # no place before is printed
    assert lines[at:at + 4] == [f"  new text in 'citygml/a.gml' (12 characters, all of it in {target}):", "    now | <x/>", "        | \u2026", "        | <y/>"]
    assert open(target, encoding="utf-8").read() == "<x/>\n\u2026\n<y/>\n" and not os.path.exists(os.path.join(str(tmp_path), "issue7_text0_was.txt"))


def test_changed_lines_are_read_whatever_they_hold(world):
    # a NUL byte, bytes that are no UTF-8 and no line end at all: still lines, and every added byte is seen
    found = changed(world, b"<a>x</a>", b"<a>\0\xff http://example.invalid</a>")
    assert found["texts"] == [("citygml/a.gml", [("<a>x</a>\n", "<a>\0\ufffd http://example.invalid</a>\n")])]
    assert [alert.split(":")[0] for alert in found["alerts"]] == ["the change of citygml/a.gml holds a web address",
                                                                  "the change of citygml/a.gml holds bytes that are not text (1 places)"]


def test_a_change_of_line_ends_alone_can_be_told_apart(world):
    found = changed(world, b"<a>\r\n</a>\r\n", b"<a>\n</a>\r\n")
    assert found["texts"] == [("citygml/a.gml", [("<a>\r\n", "<a>\n")])]
