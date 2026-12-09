# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The editor's send path with and without an account (hub-v1.2.1), on real git repos.

Reuses the upstream/clone fixture of test_upstream_sync: a local upstream, a clone,
and a proposal payload. GitHub is the kit's in-memory one (the send goes through the
kit, interface A, as an issue); git runs for real.
"""
from __future__ import annotations

import contextlib
import io
import os
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from tests import test_upstream_sync as fx
from interfaces import handover_issue as fmt
from tests.repos import git
from tests.support import REPO_ROOT, SAMPLE_CITY, accounts, kit_github, ready_to_send, clone_author, runtime
from attr_editor import copies as copy_store  # noqa: E402

attr = fx.attr


CODELIST_411 = ('<gml:Dictionary xmlns:gml="http://www.opengis.net/gml"><gml:dictionaryEntry><gml:Definition>'
                '<gml:name>411</gml:name><gml:description>residential</gml:description>'
                '</gml:Definition></gml:dictionaryEntry></gml:Dictionary>')

PAYLOAD = {
    "tile": "53394611", "gid": "gml-bldg-1",
    "reason": "The storeys were confirmed on the field survey form.",
    "changes": [{"key": "storeysAboveGround#0", "tag": "storeysAboveGround", "index": 0,
                 "old": "2", "new": "3", "label": "Floors above ground"}],
    "sourceSelections": [{"key": "storeysAboveGround#0", "code": "801"}],
}


JPEG = b"\xff\xd8\xff"   # what the checks take an image named .jpg to begin with (scripts/texture_check.py)


def post_send(repo, payload: dict) -> dict:
    """POST /api/send/attr through the server's route table (no socket): {"obj", "status"} of the answer."""
    import io
    import json
    handler = runtime.LocalHandler.__new__(runtime.LocalHandler)
    handler.ROUTES = attr.routes(lambda: repo, lambda: {"chooser": "/choose/", "tools": []})
    body = json.dumps(payload).encode()
    handler.headers = {"Content-Length": str(len(body))}
    handler.rfile, handler.path = io.BytesIO(body), "/api/send/attr"
    sent = {}
    handler._json = lambda obj, status=200: sent.update(obj=obj, status=status)
    handler.answer("POST")
    return sent


def in_building(gml: str, text: str) -> str:
    """A stand-in for a texture edit: text written into the one building of the fixture tile (the
    checks judge a proposal that changes one building, #106)."""
    return gml.replace("</bldg:Building>", text + "</bldg:Building>", 1)


class _PushFixture(fx._SyncFixture):
    """The clone under a temporary HOME (account store, settings; English UI); both editors' sends
    go to the kit's in-memory GitHub (`self.hub`), where alice (tok-a) and bob (tok-b) have accounts."""

    def setUp(self):
        super().setUp()
        self.acc = accounts
        from attr_editor import app as shared_attr   # the texture editor's base, a module of its own
        kit = kit_github(attr.Repo, shared_attr.Repo, users=(("tok-a", "alice", 1), ("tok-b", "bob", 2)))
        self.hub = kit.__enter__()
        self.addCleanup(kit.__exit__, None, None, None)
        self.repo = attr.Repo(self.clone)
        self.payload = dict(PAYLOAD)

    def issues_by(self) -> list:
        """Who created each issue, in order."""
        return [node["user"]["login"] for node in self.hub.nodes.values()]

    def deliver(self, result: dict, repo=None) -> bool:
        """What the hub's sender does next with the order a send made (Repo.send_order of that order): whether the
        order is none any more. An editor's own request sends nothing."""
        repo = repo or self.repo
        orders = [order for order in repo.orders() if order["commit"] == result["commit"]]
        self.assertEqual(len(orders), 1, f"the send left no order for its commit {result['commit']}: {repo.orders()}")
        return repo.send_order(orders[0])

    def receipt(self, result: dict, repo=None) -> int:
        """The number GitHub gave the proposal of a send, once its order was sent."""
        self.assertTrue(self.deliver(result, repo), "the order's send left the order")
        return max(self.hub.nodes)      # the issue made last


class TestPushWithoutAccount(_PushFixture):
    """No account: never the computer's credentials; a failed push explains the way out."""

    def test_a_send_without_an_account_stops_before_anything_is_written(self):
        # P1: the send checks the confirmation's rule itself; it used to push and fail at the push
        git(self.clone, "remote", "set-url", "origin", str(Path(self.temp.name) / "nowhere.git"))
        head = git(self.clone, "rev-parse", "HEAD")
        gml = self.clone / "city/udx/bldg/53394611_bldg_6697_op.gml"
        before = gml.read_text(encoding="utf-8")
        self.assertIsNone(accounts.login_for_clone(self.clone))
        with self.assertRaises(RuntimeError) as ctx:
            self.repo.send(attr.ATTRIBUTE, self.payload)
        self.assertIn("choose the GitHub account for this city", str(ctx.exception))
        self.assertIn("Settings", str(ctx.exception))
        # nothing happened: on main, no edit branch, file untouched
        self.assertEqual(git(self.clone, "rev-parse", "--abbrev-ref", "HEAD"), "main")
        self.assertEqual(git(self.clone, "rev-parse", "HEAD"), head)
        self.assertEqual(gml.read_text(encoding="utf-8"), before)
        self.assertNotIn("edit/", git(self.clone, "branch", "--list"))

    def test_a_detached_clone_comes_back_where_it_was(self):
        # D-3b5: the way back was `rev-parse --abbrev-ref HEAD`, which says "HEAD" when detached;
        # checking that out again left the clone on the edit branch
        git(self.clone, "remote", "set-url", "origin", str(Path(self.temp.name) / "nowhere.git"))
        head = git(self.clone, "rev-parse", "HEAD")
        git(self.clone, "checkout", "-q", "--detach")
        with patch.object(attr.Repo, "_fresh_base", lambda self, rel: head), self.assertRaises(RuntimeError):
            self.repo.send(attr.ATTRIBUTE, self.payload)
        self.assertEqual(git(self.clone, "rev-parse", "--abbrev-ref", "HEAD"), "HEAD")
        self.assertEqual(git(self.clone, "rev-parse", "HEAD"), head)

    def test_texture_editor_without_an_account_explains_the_way_out(self):
        # hub-v1.4.0 D2: the texture editor asked attr.current_login(), which does not exist, so a
        # send without an account raised AttributeError (a 500) instead of this message
        from tests.support import load_app
        tex = load_app("tex_push_paths", "tools/tex_editor/app.py")
        git(self.clone, "remote", "set-url", "origin", str(Path(self.temp.name) / "nowhere.git"))
        head = git(self.clone, "rev-parse", "HEAD")
        repo = tex.TexRepo(self.clone)
        gml = self.clone / "city/udx/bldg/53394611_bldg_6697_op.gml"

        def apply_textures(self, code, gid, images):   # the texturing itself is not under test
            gml.write_text(gml.read_text(encoding="utf-8") + "<!-- textured -->", encoding="utf-8")
            return {"added": [], "replaced": [], "new": True}
        with patch.object(tex.TexRepo, "_fresh_base", lambda self, rel: head), \
                patch.object(tex.TexRepo, "apply_textures", apply_textures):
            with self.assertRaises(RuntimeError) as ctx:
                repo.send(tex.TEXTURE, {"tile": "53394611", "gid": "gml-bldg-1", "images": [], "faceCount": 1,
                                    "consentCC0": True, "reason": "Facade photo taken on site"})
        self.assertIn("choose the GitHub account for this city", str(ctx.exception))
        self.assertEqual(git(self.clone, "rev-parse", "--abbrev-ref", "HEAD"), "main")

    def test_a_texture_proposal_needs_its_reason(self):
        # D-3b8: the texture send had no reason check; an empty reason went out and failed in CI
        from tests.support import load_app
        tex = load_app("tex_reason", "tools/tex_editor/app.py")
        repo, applied = tex.TexRepo(self.clone), []
        with patch.object(tex.TexRepo, "apply_textures", lambda self, *a: applied.append(a)):
            for reason in ("", "   ", "<!-- a hint -->"):
                with self.assertRaises(ValueError) as ctx:
                    repo.send(tex.TEXTURE, {"tile": "53394611", "gid": "gml-bldg-1", "images": [{}], "faceCount": 1,
                                    "consentCC0": True, "reason": reason})
                self.assertIn("Write why you changed the texture and what you checked", str(ctx.exception))
        self.assertEqual(applied, [])

    def test_network_git_never_consults_the_computers_helpers(self):
        args = runtime.git_args(net=True, store=accounts.store_for(accounts.login_for_clone(self.clone)))
        self.assertIn("credential.helper=", args)
        self.assertNotIn("manager", " ".join(args))

    def test_confirmation_blocks_the_send_before_anything_happens(self):
        info = self.repo.submission_info()
        self.assertIsNone(info["account"])
        self.assertIn("choose the GitHub account", info["blocked"])   # V6: the server says why, for both editors



class TestOtherChanges(_PushFixture):
    """D-3b2: the check for other changed data files before a send. It looked at one folder
    (the package that holds the buildings), missed git's quoted names (non-ASCII ones), and on
    Windows counted the target itself, whose path came with backslashes."""

    TARGET = "city/udx/bldg/53394611_bldg_6697_op.gml"

    def commit(self, rel: str, text: str = "x") -> None:
        (self.clone / rel).parent.mkdir(parents=True, exist_ok=True)
        (self.clone / rel).write_text(text, encoding="utf-8")
        git(self.clone, "add", rel)
        git(self.clone, "commit", "-qm", rel)

    def test_the_target_is_never_another_change(self):
        (self.clone / self.TARGET).write_text("changed", encoding="utf-8")
        self.assertEqual(self.repo._other_data_changes(self.TARGET), [])
        self.assertEqual(self.repo._other_data_changes(self.TARGET.replace("/", "\\")), [])   # Windows

    def test_every_declared_folder_and_every_name_counts(self):
        self.commit("4dcitygml.json", (self.clone / "4dcitygml.json").read_text(encoding="utf-8")
                    .replace('"data_dirs": ["city"]', '"data_dirs": ["city", "more"]'))
        self.commit("more/b.gml")
        self.commit("city/udx/bldg/Grünfläche.gml")
        self.commit("docs/note.txt")
        for rel in ("more/b.gml", "city/udx/bldg/Grünfläche.gml", "docs/note.txt"):
            (self.clone / rel).write_text("changed", encoding="utf-8")
        (self.clone / "more/new.gml").write_text("untracked", encoding="utf-8")
        self.assertEqual(sorted(attr.Repo(self.clone)._other_data_changes(self.TARGET)),
                         ["city/udx/bldg/Grünfläche.gml", "more/b.gml"])


class TestTheShownId(_PushFixture):
    """D-3b3: the card, the tooltip and the texture editor showed the uro:buildingID leaf, while
    the branch, the trailer and the pretest used the city's rule. One rule for all of them."""

    def shown(self, rule: str) -> str:
        gml = self.clone / "city/udx/bldg/53394611_bldg_6697_op.gml"   # the ID as PLATEAU nests it
        gml.write_text(gml.read_text(encoding="utf-8").replace(
            "<uro:buildingID>bldg-1</uro:buildingID>",
            "<uro:buildingIDAttribute><uro:BuildingIDAttribute><uro:buildingID>bldg-1</uro:buildingID>"
            "</uro:BuildingIDAttribute></uro:buildingIDAttribute>"), encoding="utf-8")
        cfg = self.clone / "4dcitygml.json"
        cfg.write_text(cfg.read_text(encoding="utf-8").replace('{"type": "uro:buildingID"}', rule),
                       encoding="utf-8")
        return attr.Repo(self.clone).building_json("53394611", "gml-bldg-1")["buildingID"]

    def test_the_card_shows_the_citys_id(self):
        self.assertEqual(self.shown('{"type": "uro:buildingID"}'), "bldg-1")
        self.assertEqual(self.shown('{"type": "gml:id"}'), "gml-bldg-1")
        self.assertEqual(self.shown('{"type": "uro:buildingID", "invalid_values": ["bldg-1"]}'), "gml-bldg-1")



class TestSourcesAreTheDialects(_PushFixture):
    def test_a_plain_city_records_no_sources(self):
        # the source-note convention (the set, its code list) is the PLATEAU pack's (Pack.sources)
        tile = "53394611"
        self.assertIsNotNone(self.repo.building(tile, "gml-bldg-1")["src"])
        cfg = self.clone / "4dcitygml.json"
        cfg.write_text(cfg.read_text(encoding="utf-8").replace('"dialect": "plateau", "data_dirs": ["city"]',
                                                               '"data_dirs": ["city/udx/bldg"]'), encoding="utf-8")
        import shutil
        shutil.copytree(self.clone / "city/codelists", self.clone / "city/udx/bldg/codelists")   # the code list is there
        plain = attr.Repo(self.clone)
        self.assertIn("DataQualityAttribute_thematicSrcDesc.xml", plain.codelists())
        self.assertIsNone(plain.building("53394611_bldg_6697_op", "gml-bldg-1")["src"])

class TestTheCodeListOfAValue(_PushFixture):
    """The editor finds a value's list as CI does (scripts/codelists.resolve): the relative codeSpace against
    the .gml file's folder, wherever the file is; no list (external, missing, broken) is free input."""

    def leaves(self, usage_spaces):
        gml = self.clone / "city/udx/bldg/53394611_bldg_6697_op.gml"
        coded = "".join(f'<bldg:usage codeSpace="{cs}">411</bldg:usage>' for cs in usage_spaces)
        gml.write_text(gml.read_text(encoding="utf-8").replace("</bldg:Building>", coded + "</bldg:Building>"),
                       encoding="utf-8")
        repo = attr.Repo(self.clone)
        building = repo.building("53394611", "gml-bldg-1")
        return repo, [lf for g in building["items"] for lf in g["leaves"] if lf["tag"] == "usage"]

    def write_list(self, rel, text=CODELIST_411):
        path = self.clone / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_the_standard_layout_keeps_its_key(self):
        self.write_list("city/codelists/Building_usage.xml")
        repo, (leaf,) = self.leaves(["../../codelists/Building_usage.xml"])
        self.assertEqual(leaf["codelist"], "Building_usage.xml")
        self.assertEqual(repo.codelists()["Building_usage.xml"], {"411": "residential"})

    def test_a_list_outside_the_codelists_folder_is_reached_by_the_relative_codespace(self):
        self.write_list("shared/Other.xml")
        repo, (leaf,) = self.leaves(["../../../shared/Other.xml"])
        self.assertIsNotNone(leaf["codelist"])
        self.assertNotIn(leaf["codelist"], repo.codelists())          # not under <data_root>/codelists
        building = repo.building_json("53394611", "gml-bldg-1")
        self.assertEqual(building["codelists"], {leaf["codelist"]: {"411": "residential"}})   # the page gets its table

    def test_no_list_is_free_input_exactly_where_ci_checks_nothing(self):
        self.write_list("city/codelists/Building_usage.xml")
        self.write_list("city/codelists/Broken.xml", "<gml:Dictionary")
        self.write_list("city/codelists/WithDoctype.xml", '<!DOCTYPE x [<!ENTITY a "b">]>' + CODELIST_411)
        _, leaves = self.leaves(["../../codelists/Missing.xml", "http://example.com/Building_usage.xml",
                                 "../../codelists/Broken.xml", "../../codelists/WithDoctype.xml",
                                 "Building_usage.xml"])    # the file name alone is not a path to the list
        self.assertEqual([lf["codelist"] for lf in leaves], [None] * 5)


class TestTheTileCache(_PushFixture):
    def test_a_file_changed_by_another_process_is_read_again(self):
        # D-3c9: a tile parsed once stayed cached after the hub's sync (another process) changed it
        gml = self.clone / "city/udx/bldg/53394611_bldg_6697_op.gml"
        self.assertEqual(self.repo.building_json("53394611", "gml-bldg-1")["buildingID"], "bldg-1")
        gml.write_text(gml.read_text(encoding="utf-8").replace(">bldg-1<", ">bldg-22<"), encoding="utf-8")
        self.assertEqual(self.repo.building_json("53394611", "gml-bldg-1")["buildingID"], "bldg-22")

class TestTheReasonOfAnAttributeProposal(_PushFixture):
    """What the attribute editor puts in a proposal's reason, in each way it can be sent (R1, BC15): a changed value with
    its source (the server writes the sentence, the proposer's words are optional notes under it), only the source
    recorded, and a city whose data records no source per attribute (the reason is asked)."""
    SENTENCE = 'Checked "現地調査" and corrected "Storeys Above Ground" to "3".'

    def setUp(self):
        super().setUp()
        ready_to_send(self.repo)

    def section(self, result: dict) -> str:
        from scripts import pr_reason
        return pr_reason.section(fmt.human_part(self.hub.nodes[self.receipt(result)]["versions"][0][1]))

    def test_the_reason_is_written_from_the_source_and_the_notes_come_under_it(self):
        result = self.repo.send(attr.ATTRIBUTE, {**self.payload, "reason": "Survey sheet no. 4"})
        self.assertEqual(self.section(result), self.SENTENCE + "\n\nSurvey sheet no. 4")
        message = git(self.clone, "log", "-1", "--format=%B", result["commit"])
        self.assertIn(self.SENTENCE + "\n\nSurvey sheet no. 4\n\nBuilding:", message)       # the commit carries them as well
        # no value from before the edit is in the message (the data may hold an @name or "fix #3",
        # which the city's gate refuses in a message); the subject names the item and its new value
        self.assertTrue(message.startswith("Update attributes (Storeys Above Ground): 3\n"), message)
        self.assertNotIn("2", message.split("\n\nBuilding:")[0], message)

    def test_no_words_are_asked_when_a_source_is_chosen(self):
        payload = {**self.payload, "reason": ""}
        checks = {item["key"]: item for item in self.repo.pretest(payload)["checks"]}
        self.assertNotIn("reason", checks)                                                    # folded into the source's item
        self.assertEqual(checks["source"]["status"], "pass")
        self.assertTrue(self.repo.pretest(payload)["passed"])
        self.assertEqual(self.section(self.repo.send(attr.ATTRIBUTE, payload)), self.SENTENCE)
        self.assertEqual(self.repo.send_preview(payload)["summary"], self.SENTENCE)             # the dialog shows what is sent

    def test_a_changed_item_without_a_source_is_refused(self):
        result = self.repo.pretest({**self.payload, "sourceSelections": []})
        self.assertFalse(result["passed"])
        self.assertEqual(next(item for item in result["checks"] if item["key"] == "source")["status"], "fail")
        with self.assertRaises(ValueError):
            self.repo.send(attr.ATTRIBUTE, {**self.payload, "sourceSelections": []})

    def test_a_source_only_update_gets_a_sentence_of_its_own(self):
        changes = [{"kind": "src", "qname": "bldg:storeysAboveGround", "old": "", "new": "801", "label": "Source (Storeys)"}]
        payload = {**self.payload, "changes": changes, "sourceSelections": [], "reason": "Survey sheet no. 4"}
        self.assertEqual(self.section(self.repo.send(attr.ATTRIBUTE, payload)),
                         'Recorded the source "801" for "Source (Storeys)".\n\nSurvey sheet no. 4')

    def test_a_city_without_a_source_list_asks_for_the_reason(self):
        git(self.clone, "rm", "-q", "city/codelists/DataQualityAttribute_thematicSrcDesc.xml")
        git(self.clone, "commit", "-qm", "no source list")
        repo = attr.Repo(self.clone)
        ready_to_send(repo)
        payload = {**self.payload, "sourceSelections": []}
        checks = {item["key"]: item for item in repo.pretest(payload)["checks"]}
        self.assertEqual((checks["source"]["status"], checks["reason"]["status"]), ("na", "pass"))
        self.assertTrue(repo.pretest(payload)["passed"])
        empty = {**payload, "reason": " "}
        self.assertFalse(repo.pretest(empty)["passed"])
        self.assertEqual(next(item for item in repo.pretest(empty)["checks"] if item["key"] == "reason")["status"], "fail")
        result = repo.send(attr.ATTRIBUTE, payload)
        self.assertEqual(self.section(result), PAYLOAD["reason"])                              # no sentence: nothing was chosen
        text = fmt.human_part(self.hub.nodes[1]["versions"][0][1])
        self.assertIn("| Item | Before | After |\n", text)                                      # and no column for a source
        self.assertNotIn("Checked", text)


class TestPushWithAccount(_PushFixture):
    """An account bound to the clone's city: identity in the clone, the send through the kit."""

    def setUp(self):
        super().setUp()
        ready_to_send(self.repo)

    def test_send_uses_the_account_end_to_end(self):
        info = self.repo.submission_info()
        self.assertEqual((info["account"], info["upstream"]), ("alice", runtime.upstream_nwo(self.clone)))
        self.assertEqual(info["identity"], {"name": "alice", "email": "1+alice@users.noreply.github.com"})
        result = self.repo.send(attr.ATTRIBUTE, self.payload)
        self.assertEqual(result["commit"], git(self.clone, "rev-parse", f"refs/heads/{result['branch']}"))   # the order to send it
        self.assertEqual(self.receipt(result), 1)
        # the commit carries the account's identity, not the computer's
        author = git(self.clone, "log", "-1", "--format=%an <%ae>", result["commit"])
        self.assertEqual(author, "alice <1+alice@users.noreply.github.com>")
        # the proposal was sent with the account's token
        self.assertEqual(self.issues_by(), ["alice"])

    def test_the_version_recorded_is_the_one_the_citys_policy_names(self):
        # one owner: the date in the policy's text (the tools keep no constant); a city that dates its policy anew is recorded anew
        fx.advance_upstream(self.up, "docs/data-contribution-policy.md", "# Policy\n\nversion: 2027-03-01\n")   # the send is built on the city's fetched main
        result = self.repo.send(attr.ATTRIBUTE, self.payload)
        self.assertEqual(git(self.clone, "log", "-1", "--format=%(trailers:key=Rights-Text,valueonly)", result["branch"]).strip(), "2027-03-01")

    def test_a_policy_without_a_version_stops_the_confirmation_and_the_send_before_anything_is_written(self):
        (self.clone / "docs/data-contribution-policy.md").write_text("# Policy\n\nno version here\n", encoding="utf-8")
        git(self.clone, "commit", "-qam", "a policy without its version")
        self.assertIn("has no line \"version: <date>\"", self.repo.submission_info()["blocked"])   # the dialog says so first
        fx.advance_upstream(self.up, "docs/data-contribution-policy.md", "# Policy\n\nno version here\n")
        applied = []
        with self.assertRaises(RuntimeError) as ctx:
            self.repo.send_proposal("attribute", "53394611", "gml-bldg-1", "city/udx/bldg/53394611_bldg_6697_op.gml",
                                    lambda: applied.append(1))
        self.assertIn("so your agreement cannot be recorded", str(ctx.exception))
        self.assertEqual((applied, self.hub.nodes, git(self.clone, "status", "--porcelain")), ([], {}, ""))

    def test_a_rebind_mid_send_does_not_split_commit_and_send(self):
        # D-3c6: the editor read the login three times a send; a rebind by the hub in between
        # pushed as one account and opened the PR as another. One read per send now.
        self.acc.save_account("bob", "tok-b", 2)
        real = self.repo._write_commit

        def commit_then_rebind(*args, **kw):
            made = real(*args, **kw)
            self.acc.bind_city_login(SAMPLE_CITY, "bob")   # the hub rebinds the city meanwhile
            return made
        with patch.object(self.repo, "_write_commit", commit_then_rebind):
            result = self.repo.send(attr.ATTRIBUTE, self.payload)
        self.assertEqual(git(self.clone, "log", "-1", "--format=%ae", result["commit"]), "1+alice@users.noreply.github.com")
        self.assertEqual(self.repo.login, "bob")                      # after the send: the new binding
        self.assertEqual(self.repo.orders(), [])                      # the commit is alice's: it is no order of bob's, and nothing is sent as bob
        self.acc.bind_city_login(SAMPLE_CITY, "alice")
        self.assertEqual(self.receipt(result), 1)
        self.assertEqual(self.issues_by(), ["alice"])                # sent as the account that committed

    def test_overlapping_sends_keep_their_own_account(self):
        # B04: the account was pinned on the shared Repo before the send lock was taken; a second
        # request (each runs in its own server thread) overwrote the first send's account, and the
        # first send's end cleared the second's. Now the lock comes first and the pin is the thread's.
        self.acc.save_account("bob", "tok-b", 2)
        inside, release = threading.Event(), threading.Event()
        real = self.repo._other_data_changes
        results = {}

        def held_in_first(rel):
            if threading.current_thread().name == "first":
                inside.set()
                release.wait(10)
            return real(rel)

        def send(name):
            try:
                results[name] = self.repo.send(attr.ATTRIBUTE, dict(self.payload))
            except Exception as exc:   # reported by the assertions below
                results[name] = exc
        ticks = iter(range(10))

        class Clock(attr.datetime):   # two sends within one second would name the same branch
            @classmethod
            def now(cls, tz=None):
                return attr.datetime(2026, 10, 6, 12, 0, next(ticks), tzinfo=tz)
        with patch.object(self.repo, "_other_data_changes", held_in_first), patch.object(attr, "datetime", Clock):
            first = threading.Thread(target=send, args=("first",), name="first")
            first.start()
            self.assertTrue(inside.wait(10))
            self.acc.bind_city_login(SAMPLE_CITY, "bob")                  # the hub rebinds the city meanwhile
            second = threading.Thread(target=send, args=("second",), name="second")
            second.start()
            self.assertEqual(self.repo.login, "bob")                # another request reads the binding
            release.set()
            first.join(30)
            second.join(30)
        self.assertNotIsInstance(results["first"], Exception, results["first"])
        self.assertEqual(git(self.clone, "log", "-1", "--format=%ae %ce", results["first"]["commit"]),
                         "1+alice@users.noreply.github.com 1+alice@users.noreply.github.com")       # the first entirely as alice
        # the second reads bob under the lock, and its commit is given bob's noreply address: one account for
        # the commit and the send (nothing is read from the clone's config for it)
        self.assertNotIsInstance(results["second"], Exception, results["second"])
        self.assertEqual(git(self.clone, "log", "-1", "--format=%ae %ce", results["second"]["branch"]),
                         "2+bob@users.noreply.github.com 2+bob@users.noreply.github.com")
        self.assertEqual(self.repo.login, "bob")

    def test_a_failed_send_leaves_no_account_pinned(self):
        with self.assertRaises(RuntimeError), patch.object(self.repo, "_other_data_changes", lambda rel: ["x.gml"]):
            self.repo.send(attr.ATTRIBUTE, self.payload)
        self.acc.save_account("bob", "tok-b", 2)
        self.acc.bind_city_login(SAMPLE_CITY, "bob")
        self.assertEqual(self.repo.login, "bob")

    def test_the_confirmation_is_ready_only_when_the_send_is(self):
        # V6: the server decides with the send's own rule, an account bound to the city; the clone's config plays no part
        self.assertEqual(self.repo.submission_info()["blocked"], "")
        self.assertEqual(self.repo.submission_info()["identity"], {"name": "alice", "email": "1+alice@users.noreply.github.com"})
        self.acc.bind_city_login(SAMPLE_CITY, None)
        self.assertIn("choose the GitHub account", self.repo.submission_info()["blocked"])

    def test_a_missing_account_stops_the_send_before_the_edit_is_written(self):
        self.acc.bind_city_login(SAMPLE_CITY, None)
        written = []
        with self.assertRaises(RuntimeError) as ctx:
            self.repo.send_proposal("attribute", "53394611", "gml-bldg-1",
                                    "city/udx/bldg/53394611_bldg_6697_op.gml", lambda: written.append(1))
        self.assertIn("choose the GitHub account", str(ctx.exception))
        self.assertEqual(written, [])

    def test_a_failed_send_keeps_a_tracked_image_it_reused(self):
        # D-3b1: images are named by their content, so an edit can name an image main already
        # has; the rollback deleted it with the new ones
        tracked = "city/udx/bldg/53394611_bldg_6697_appearance/tex_same.jpg"
        (self.clone / tracked).parent.mkdir(parents=True, exist_ok=True)
        (self.clone / tracked).write_bytes(b"\xff\xd8\xff\xd9")
        git(self.clone, "add", tracked)
        git(self.clone, "commit", "-qm", "an image")
        fresh = "city/udx/bldg/53394611_bldg_6697_appearance/tex_new.jpg"
        rel = "city/udx/bldg/53394611_bldg_6697_op.gml"

        def apply():
            (self.clone / fresh).write_bytes(b"\xff\xd8\xff\xd9")
            (self.clone / rel).write_text((self.clone / rel).read_text(encoding="utf-8") + "<!-- x -->",
                                          encoding="utf-8")
            return attr.Edit(lambda bid, rights: ("m", "t", "b", "r"), added=[tracked, fresh])
        self.hub.users.pop("tok-a")                                  # GitHub refuses the send
        head = git(self.clone, "rev-parse", "HEAD")
        with patch.object(attr.Repo, "_fresh_base", lambda self, rel: head), self.assertRaises(RuntimeError):
            self.repo.send_proposal("attribute", "53394611", "gml-bldg-1", rel, apply)
        self.assertTrue((self.clone / tracked).is_file())
        self.assertFalse((self.clone / fresh).exists())
        self.assertEqual(git(self.clone, "status", "--porcelain"), "")

    def test_shell_identity_overrides_do_not_reach_the_commit(self):
        # A terminal that exports GIT_AUTHOR_EMAIL (or VS Code's askpass) must not steer git:
        # the editors scrub these at start; here the scrubber is applied to the test process.
        saved = {k: os.environ.get(k) for k in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL", "GIT_ASKPASS")}
        os.environ.update({"GIT_AUTHOR_NAME": "Other Person", "GIT_AUTHOR_EMAIL": "other@example.com",
                           "GIT_COMMITTER_EMAIL": "other@example.com", "GIT_ASKPASS": "/usr/bin/false"})
        try:
            own = {k: v for k, v in os.environ.items() if k.startswith("GIT_CONFIG")}
            runtime.scrub_git_env()
            os.environ.update(own)   # the scrub removes them too; the tests' own configuration files stay in force
            result = self.repo.send(attr.ATTRIBUTE, self.payload)
            author = git(self.clone, "log", "-1", "--format=%an <%ae> %cn <%ce>", result["branch"])
            self.assertEqual(author, "alice <1+alice@users.noreply.github.com> alice <1+alice@users.noreply.github.com>")
            self.assertEqual(os.environ.get("GIT_TERMINAL_PROMPT"), "0")
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            os.environ.pop("GIT_TERMINAL_PROMPT", None)

    def test_no_gh_cli_fallback_ever(self):
        for path in ("tools/attr_editor/app.py", "tools/tex_editor/app.py"):
            src = (REPO_ROOT / path).read_text(encoding="utf-8")
            self.assertNotIn('"gh", "pr", "create"', src, path)
            self.assertNotIn("gh pr create", src, path)

    def test_where_the_clone_came_from_does_not_block_a_send(self):
        # v3: nothing is pushed, the proposal goes to the clone's city; origin was the account's
        # fork in v2 and blocked the send otherwise. Now the city, someone's fork, SSH, a local
        # path or no origin at all: the confirmation is ready and the send goes to the city.
        for url in (f"https://github.com/{SAMPLE_CITY}.git", "https://github.com/someone/sample-city.git",
                    "git@github.com:alice/sample-city.git", "/srv/mirror"):
            git(self.clone, "remote", "set-url", "origin", url)
            info = self.repo.submission_info()
            self.assertEqual((info["blocked"], info["upstream"]), ("", runtime.upstream_nwo(self.clone)), url)
            self.assertFalse({"origin", "originOk"} & info.keys())
        git(self.clone, "remote", "remove", "origin")
        self.assertEqual(self.repo.submission_info()["blocked"], "")
        result = self.repo.send(attr.ATTRIBUTE, self.payload)
        self.assertEqual(self.receipt(result), 1)

    def test_city_binding_beats_the_launch_environment(self):
        import json as _json
        (self.clone / "4dcitygml.json").write_text(_json.dumps({"repo": "4dcitygml/sample-city"}))
        self.acc.save_account("bob", "tok-b", 2)
        self.acc.bind_city_login("4dcitygml/sample-city", "bob")   # the hub rebound the city
        self.assertEqual(accounts.login_for_clone(self.clone), "bob")                        # env still says alice
        self.acc.bind_city_login("4dcitygml/sample-city", None)    # disconnected in the hub
        self.assertIsNone(accounts.login_for_clone(self.clone))                              # the launch value does not revive it



class TestSendThroughTheKit(_PushFixture):
    """Step 3 of #85: after the commit, the kit sends the proposal to the city as an issue that
    carries the commit as a git bundle (interface A). The editor's request hands the order over and returns;
    the order's send (Repo.send_order, repeated by the hub's sender) is what reaches GitHub."""

    RUN = "city/udx/bldg/53394611_bldg_6697_op.gml"

    def setUp(self):
        super().setUp()
        ready_to_send(self.repo)
        self.head = git(self.clone, "rev-parse", "HEAD")

    def sent_bundle(self, number: int = 1) -> bytes:
        node = self.hub.nodes[number]
        texts = [node["versions"][1][1]] + [c["versions"][1][1] for _, c in sorted(self.hub.comments.items()) if c["number"] == number]
        got = fmt.parse(texts)
        self.assertEqual(got["kind"], "proposal", got)
        return got["cargo"]

    def as_before(self) -> None:
        """The user's clone as before the send: on main at the same commit, nothing changed or left."""
        self.assertEqual(git(self.clone, "rev-parse", "--abbrev-ref", "HEAD"), "main")
        self.assertEqual(git(self.clone, "rev-parse", "HEAD"), self.head)
        self.assertEqual(git(self.clone, "status", "--porcelain"), "")

    def test_a_send_is_received_with_its_number_and_the_clone_is_as_before(self):
        result = self.repo.send(attr.ATTRIBUTE, self.payload)
        self.assertEqual((result["ok"], self.hub.nodes, self.hub.writes), (True, {}, 0))   # the request returns before anything is sent
        self.assertNotIn("receipt", result)
        self.assertNotIn("checks", result)                            # the city's checks had nothing to note (#106)
        self.assertEqual(self.receipt(result), 1)
        self.assertEqual(self.hub.waits, [120])                       # the kit's wait, not slept here
        issue = self.hub.nodes[1]
        self.assertEqual(issue["title"], "Update building info: Storeys Above Ground")
        self.assertIn("The storeys were confirmed on the field survey form.", fmt.human_part(issue["body"]))
        self.assertIn(result["commit"].encode(), self.sent_bundle())
        self.as_before()
        # fulfilled: the branch orders nothing any more, and its commit is kept for the copy to open again
        self.assertEqual(git(self.clone, "branch", "--list", result["branch"]), "")
        self.assertEqual(git(self.clone, "rev-parse", f"refs/citygml/copies/{result['branch']}"), result["commit"])
        self.assertEqual(self.repo.orders(), [])
        self.assertEqual(self.repo.reopen(attr.ATTRIBUTE, result["commit"])["reason"], self.payload["reason"])

    def test_the_bundle_holds_the_edit_alone_though_origin_main_is_stale(self):
        # origin/main may be days old (the sync moves main, not origin/main); the bundle starts after the city's
        # main the edit was built on (fetched just now), so it carries one commit
        new = fx.advance_upstream(self.up)
        stale = git(self.clone, "rev-parse", "origin/main")
        self.assertNotEqual(stale, new)
        result = self.repo.send(attr.ATTRIBUTE, self.payload)
        self.receipt(result)
        header = self.sent_bundle().split(b"\n\n", 1)[0].decode()
        self.assertEqual([line.split()[0] for line in header.splitlines() if line.startswith("-")], [f"-{new}"])
        self.assertEqual(git(self.clone, "rev-parse", f"{result['commit']}~1"), new)
        self.assertEqual(git(self.clone, "rev-list", "--count", f"{new}..{result['commit']}"), "1")

    def too_large(self):
        """A texture send whose image git cannot make smaller and that does not fit a proposal: (the texture editor's
        Repo, what its request raised)."""
        from tests.support import load_app
        tex = load_app("tex_too_large", "tools/tex_editor/app.py")
        repo = tex.TexRepo(self.clone)
        ready_to_send(repo)
        image = "53394611_bldg_6697_appearance/tex_large.jpg"
        gml = self.clone / self.RUN

        def apply_textures(self, code, gid, images):
            gml.write_text(in_building(gml.read_text(encoding="utf-8"), "<!-- textured -->"), encoding="utf-8")
            (self.bldg_dir / image).parent.mkdir(parents=True, exist_ok=True)
            (self.bldg_dir / image).write_bytes(JPEG + os.urandom(600_000 - len(JPEG)))
            return {"added": [image], "replaced": [{"orig": "(none)", "new": image}], "new": True}
        with patch.object(tex.TexRepo, "_fresh_base", lambda _repo, rel, head=self.head: head), \
                patch.object(tex.TexRepo, "apply_textures", apply_textures), self.assertRaises(RuntimeError) as ctx:
            repo.send(tex.TEXTURE, {"tile": "53394611", "gid": "gml-bldg-1", "images": [], "faceCount": 1,
                                    "consentCC0": True, "reason": "Photographed from the street on 2026-09-01."})
        return repo, ctx.exception

    def test_a_proposal_too_large_is_told_in_the_editors_request(self):
        _repo, told = self.too_large()
        self.assertRegex(str(told), r"^This proposal is too large to send \(6\d\d KB; at most 48\d KB can be sent\)\.$")

    def test_a_proposal_too_large_names_its_copy_so_that_the_page_keeps_the_work(self):
        _repo, told = self.too_large()
        self.assertEqual(getattr(told, "commit", None), git(self.clone, "for-each-ref", "--format=%(objectname)", "refs/citygml/copies/"))

    def test_a_proposal_too_large_is_no_order(self):
        repo, _told = self.too_large()
        self.assertEqual((git(self.clone, "branch", "--list", "tex/*"), repo.orders()), ("", []))

    def test_a_proposal_too_large_writes_nothing_to_github_and_leaves_the_clone_as_before(self):
        self.too_large()
        self.assertEqual((self.hub.nodes, self.hub.writes), ({}, 0))
        self.as_before()

    def test_a_new_texture_at_the_bytes_named_for_it_is_sent(self):
        # #89: the budget the page is given for a new texture's image (image_room) holds in a real bundle:
        # 545 wall faces (the most of a lab city's building) of appearance written into the data file, an
        # image of exactly that many bytes that git cannot make smaller, and a reason of 1000 characters
        from tests.support import load_app
        import random
        tex = load_app("tex_fits", "tools/tex_editor/app.py")
        repo = tex.TexRepo(self.clone)
        ready_to_send(repo)
        image = "53394611_bldg_6697_appearance/tex_fits.jpg"
        gml = self.clone / self.RUN
        faces, rnd = 545, random.Random(89)
        block = "".join(f'<app:target uri="#gml-bldg-1_p{i}"><app:TexCoordList><app:textureCoordinates ring="#gml-bldg-1_p{i}_r0">'
                        + " ".join(f"{rnd.random():.6f}" for _ in range(12)) + "</app:textureCoordinates></app:TexCoordList></app:target>\n"
                        for i in range(faces))

        def apply_textures(self, code, gid, images):
            gml.write_text(in_building(gml.read_text(encoding="utf-8"), "<!--\n" + block + "-->"), encoding="utf-8")
            (self.bldg_dir / image).parent.mkdir(parents=True, exist_ok=True)
            (self.bldg_dir / image).write_bytes(JPEG + rnd.randbytes(tex.image_room(faces) - len(JPEG)))
            return {"added": [image], "replaced": [{"orig": "(none)", "new": image}], "new": True}
        with patch.object(tex.TexRepo, "_fresh_base", lambda _repo, rel, head=self.head: head), \
                patch.object(tex.TexRepo, "apply_textures", apply_textures):
            result = repo.send(tex.TEXTURE, {"tile": "53394611", "gid": "gml-bldg-1", "images": [], "faceCount": faces,
                                     "consentCC0": True, "reason": "ḞḯḗḹḓṡṻṝṽḗẏḞḯḗḹḓṡṻṝṽḗẏ" * 50})   # 1100 letters of three bytes each
        self.assertEqual(self.receipt(result, repo), 1)
        first = self.hub.nodes[1]["versions"][1][1]
        self.assertLessEqual(len(first[:first.index(fmt.DATA_MARK)].encode()), tex._HEAD_ROOM)   # the head allowed for
        cargo = self.sent_bundle()
        self.assertLessEqual(len(cargo) - tex.image_room(faces), tex._BUNDLE_FRAME + tex._DELTA_PER_FACE * faces)

    # ---- one order for one tile and building ----
    def changed(self, new: str) -> dict:
        """A send about the fixture's building with a value of its own: the editor's result."""
        return self.repo.send(attr.ATTRIBUTE, {**self.payload, "changes": [{**PAYLOAD["changes"][0], "new": new}]})

    def ordered(self) -> list:
        """The commits of the clone's orders, oldest first."""
        return [order["commit"] for order in self.repo.orders()]

    def test_a_newer_order_about_the_same_tile_and_building_ends_the_older_one(self):
        older, newer = self.changed("3"), self.changed("4")
        self.assertEqual(self.ordered(), [newer["commit"]])
        self.assertEqual(git(self.clone, "for-each-ref", "--format=%(refname)", "refs/heads/edit"), f"refs/heads/{newer['branch']}")
        self.assertEqual(self.receipt(newer), 1)
        self.assertEqual(len(self.hub.nodes), 1)                       # the older one was never sent

    def test_the_older_order_that_ended_keeps_its_commit_and_its_copy_opens_again(self):
        older = self.changed("3")
        self.changed("4")
        self.assertEqual(git(self.clone, "rev-parse", f"refs/citygml/copies/{older['branch']}"), older["commit"])
        self.assertEqual(self.repo.reopen(attr.ATTRIBUTE, older["commit"])["reason"], self.payload["reason"])

    def test_a_newer_order_leaves_an_order_about_another_building(self):
        older = self.changed("3")
        copy_store.update(SAMPLE_CITY, older["commit"], building="another-building")     # as an order about another building of the tile
        newer = self.changed("4")
        self.assertEqual(self.ordered(), [older["commit"], newer["commit"]])

    def test_an_older_order_that_a_newer_one_follows_is_ended_and_not_sent_when_its_turn_comes(self):
        older, newer = self.changed("3"), self.changed("4")
        git(self.clone, "update-ref", f"refs/heads/{older['branch']}", older["commit"])      # an order the editor did not end
        first, _second = self.repo.orders()
        self.assertEqual((first["commit"], self.ordered()), (older["commit"], [older["commit"], newer["commit"]]))
        self.assertIs(self.repo.send_order(first), True)
        self.assertEqual((self.hub.nodes, self.ordered()), ({}, [newer["commit"]]))
        self.assertEqual(git(self.clone, "rev-parse", f"refs/citygml/copies/{older['branch']}"), older["commit"])

    def test_an_order_that_ended_after_the_orders_were_read_is_not_sent(self):
        self.changed("3")
        (read,) = self.repo.orders()                                   # the sender read the orders, and the editor made a newer one meanwhile
        newer = self.changed("4")
        self.assertIs(self.repo.send_order(read), True)
        self.assertEqual((self.hub.nodes, self.ordered()), ({}, [newer["commit"]]))

    def test_an_edit_made_earlier_whose_checks_end_later_leaves_the_order_to_the_edit_made_later(self):
        real, later = self.repo.judge, []

        def judge(*commit):      # while the first edit is judged, outside the lock, a second request about the building runs to its end (another tab)
            if not later:
                later.append(None)
                later[0] = self.changed("4")
            return real(*commit)
        self.repo.judge = judge
        earlier = self.changed("3")
        self.assertEqual(self.ordered(), [later[0]["commit"]], "the edit made earlier took the order from the edit made later")
        self.assertEqual(git(self.clone, "for-each-ref", "--format=%(refname)", "refs/heads/edit"), f"refs/heads/{later[0]['branch']}")
        self.assertIs(earlier["ok"], True)                              # it answers as an order that a later one ended
        self.assertEqual(git(self.clone, "rev-parse", f"refs/citygml/copies/{earlier['branch']}"), earlier["commit"])      # its copy opens again
        self.assertEqual(self.receipt(later[0]), 1)
        self.assertIn(later[0]["commit"].encode(), self.sent_bundle())

    def test_an_order_the_editor_ended_while_it_was_sent_is_none_and_its_send_is_not_called_unsent(self):
        self.changed("3")
        (read,) = self.repo.orders()
        real, newer = self.repo.kit_send, []

        def kit_send(request, token, say):      # the send reaches GitHub, and before it is back the editor makes a newer order about the building
            real(request, token, say)
            newer.append(self.changed("4"))
        self.repo.kit_send = kit_send
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            self.assertIs(self.repo.send_order(read), True)
        self.assertNotIn("not sent", said.getvalue())
        self.assertEqual((len(self.hub.nodes), self.ordered()), (1, [newer[0]["commit"]]))
        self.assertEqual(git(self.clone, "rev-parse", f"refs/citygml/copies/{read['branch']}"), read["commit"])

    # ---- a copy from before is no order ----
    OLD_BRANCH = "edit/bldg-1-20261001-101010"

    def a_send_of_before(self, **more) -> None:
        """A branch and its copy as hub 3.2.1 left them after a send: the branch stayed under refs/heads/, and the copy
        held the clone, the branch and the receipt and none of the proposal's words (`more`: fields added to it)."""
        git(self.clone, "update-ref", f"refs/heads/{self.OLD_BRANCH}", self.head)
        copy_store.update(SAMPLE_CITY, self.head, version=1, kind="attribute", time="2026-10-01T10:10:10+00:00", clone=str(self.clone), login="alice",
                          tile="53394611", building="gml-bldg-1", branch=self.OLD_BRANCH, base=self.head, receipt=12, earlier=None,
                          input=dict(self.payload), images=[], removed=[], replaced=[], **more)

    def test_a_branch_whose_copy_holds_none_of_the_proposals_words_is_no_order(self):
        self.a_send_of_before()
        self.assertEqual(self.repo.orders(), [])

    def test_a_copy_that_lacks_one_of_the_proposals_words_is_no_order(self):
        words = {"title": "Update building info", "text": "One value.\n", "reason": "Seen on site."}
        for missing in attr.WORDS:
            with self.subTest(missing=missing):
                self.a_send_of_before(**{word: None if word == missing else said for word, said in words.items()})
                self.assertEqual(self.repo.orders(), [])
        self.a_send_of_before(**words)                                  # with all three it is one
        self.assertEqual(self.ordered(), [self.head])

    def test_the_branch_of_a_send_of_before_is_left_alone_by_a_new_send_about_its_building(self):
        self.a_send_of_before()
        result = self.changed("3")
        self.assertEqual(self.ordered(), [result["commit"]])
        self.assertEqual(self.receipt(result), 1)
        self.assertEqual(git(self.clone, "rev-parse", f"refs/heads/{self.OLD_BRANCH}"), self.head)
        self.assertEqual(git(self.clone, "for-each-ref", "refs/citygml/copies/" + self.OLD_BRANCH), "")

    def broken(self) -> dict:
        """A send whose order GitHub does not take: the editor's result."""
        result = self.repo.send(attr.ATTRIBUTE, self.payload)
        self.assertFalse(self.deliver(result), "the order's send did not leave the order")
        return result

    def the_one_order(self) -> str:
        (order,) = self.repo.orders()
        return order["commit"]

    def test_a_connection_lost_after_the_issue_was_made_leaves_the_order(self):
        self.hub.writes_left = 1                                       # the issue is created, then the line breaks
        result = self.broken()
        self.assertEqual(self.the_one_order(), result["commit"])

    def test_no_answer_from_github_leaves_the_order(self):
        self.hub.down = True                                           # the line breaks before GitHub answers
        result = self.broken()
        self.assertEqual(self.the_one_order(), result["commit"])

    def test_a_send_that_broke_keeps_its_branch_the_order_to_send_its_commit(self):
        self.hub.writes_left = 1
        result = self.broken()
        self.assertEqual(git(self.clone, "rev-parse", f"refs/heads/{result['branch']}"), result["commit"])

    def test_an_order_github_did_not_take_is_sent_when_its_send_is_repeated(self):
        self.hub.writes_left = 1
        result = self.broken()
        self.hub.writes_left, self.hub.down = None, False
        self.assertIsInstance(self.receipt(result), int)
        self.assertEqual((self.repo.orders(), git(self.clone, "branch", "--list", "edit/*")), ([], ""))

    def test_a_send_that_broke_leaves_the_clone_as_before(self):
        self.hub.writes_left = 1
        self.broken()
        self.as_before()

    def test_an_account_github_refuses_leaves_the_order_and_the_users_tree_and_branch_as_before(self):
        self.hub.users.pop("tok-a")                                    # GitHub refuses the account
        result = self.broken()
        self.as_before()
        self.assertEqual(self.the_one_order(), result["commit"])       # the branch stays: it is the order to send its commit
        self.assertEqual(self.hub.nodes, {})

    def test_a_check_that_fails_stops_the_send_with_nothing_written_to_github(self):
        # #106: the city's checks judge the commit before the kit sends it; a row the pull request would fail
        # (here the format: the edit leaves the file malformed) stops the send, and the clone is as before
        from tests.support import load_app
        tex = load_app("tex_checked", "tools/tex_editor/app.py")
        repo = tex.TexRepo(self.clone)
        ready_to_send(repo)
        gml = self.clone / self.RUN

        def apply_textures(self, code, gid, images):
            gml.write_text(in_building(gml.read_text(encoding="utf-8"), "<!-- textured "), encoding="utf-8")
            return {"added": [], "replaced": [], "new": True}
        with patch.object(tex.TexRepo, "_fresh_base", lambda _repo, rel, head=self.head: head), \
                patch.object(tex.TexRepo, "apply_textures", apply_textures), self.assertRaises(RuntimeError) as ctx:
            repo.send(tex.TEXTURE, {"tile": "53394611", "gid": "gml-bldg-1", "images": [], "faceCount": 1,
                            "consentCC0": True, "reason": "Photographed from the street on 2026-09-01."})
        said = str(ctx.exception).splitlines()
        self.assertEqual(said[0], "Your proposal was not sent: the check before sending found something to put right. Put it right and send again.")
        self.assertIn("• CityGML format", said)                                    # the row's label
        self.assertTrue(any("not well-formed" in line for line in said), said)      # and its finding
        self.assertEqual((self.hub.nodes, self.hub.writes), ({}, 0))              # nothing was written to GitHub
        self.as_before()
        self.assertEqual(git(self.clone, "branch", "--list", "tex/*"), "")   # a commit that will not be sent keeps no branch
        self.assertEqual(git(self.clone, "worktree", "list").count("\n"), 0)       # the judged tree is gone

    def test_checks_that_cannot_run_send_nothing(self):
        # #106: a proposal the checks could not judge is not sent; the clone is as before
        def broken(*_args, **_kw):
            raise OSError("no room left")
        with patch.object(attr.judge_change, "judge_commit", broken), self.assertRaises(RuntimeError) as ctx:
            self.repo.send(attr.ATTRIBUTE, self.payload)
        self.assertEqual(str(ctx.exception), "Your proposal was not sent: the check before sending could not be run on this computer.\n"
                                             "OSError: no room left")      # the error's own text, no "try again" (it need not help)
        self.assertEqual((self.hub.nodes, self.hub.writes), ({}, 0))
        self.as_before()
        self.assertEqual(git(self.clone, "branch", "--list", "edit/*"), "")   # not judged, not sent: no branch orders a send

    @staticmethod
    def no_answer(*_args, **_kw):
        """Git itself does not work (the kit's GitFault): no finding on the proposal."""
        from shared.git_client import GitFault
        raise GitFault("git bundle: no answer in time")

    def test_a_fault_of_git_at_the_question_before_the_order_is_told_as_not_run_and_makes_no_order(self):
        # the kit could not say whether it would refuse the proposal: that is no refusal, and no order is made on a guess
        with patch.object(attr.propose, "make_bundle", self.no_answer), self.assertRaises(attr.SendError) as ctx:
            self.repo.send(attr.ATTRIBUTE, self.payload)
        self.assertEqual(str(ctx.exception), "Your proposal was not sent: the check before sending could not be run on this computer.\n"
                                             "GitFault: git bundle: no answer in time")
        self.assertEqual((self.hub.nodes, self.hub.writes, self.repo.orders()), ({}, 0, []))
        self.assertEqual(git(self.clone, "branch", "--list", "edit/*"), "")
        self.assertEqual(self.repo.reopen(attr.ATTRIBUTE, ctx.exception.commit)["reason"], self.payload["reason"])      # the copy opens again

    def test_a_fault_of_git_while_the_order_is_sent_keeps_the_order_and_prints_no_refusal(self):
        # the kit answered every ValueError as a refusal: the order ended, and the person was told nothing
        result = self.repo.send(attr.ATTRIBUTE, self.payload)
        printed = io.StringIO()
        with patch.object(attr.propose, "make_bundle", self.no_answer), contextlib.redirect_stdout(printed):
            self.assertIs(self.deliver(result), False)
        self.assertEqual((printed.getvalue(), self.hub.nodes, self.the_one_order()), ("", {}, result["commit"]))
        self.assertEqual(self.receipt(result), 1)                           # git works again: the same order is sent

    def test_a_check_with_a_note_is_shown_and_the_send_goes_on(self):
        # #106: an advisory row (here: 250 storeys, above what the plausibility check expects) does not stop the send
        payload = {**self.payload, "changes": [{**self.payload["changes"][0], "new": "250"}]}
        result = self.repo.send(attr.ATTRIBUTE, payload)
        said = result["checks"].splitlines()
        self.assertEqual(self.receipt(result), 1)
        self.assertEqual(said[0], "The check before sending noted the following; it does not hold your proposal up:")
        self.assertIn("• Attribute value plausibility", said)
        self.as_before()

    def test_the_texture_editor_names_the_policy_in_the_text_and_the_version_in_the_commit_only(self):
        from tests.support import load_app
        tex = load_app("tex_consent", "tools/tex_editor/app.py")
        repo = tex.TexRepo(self.clone)
        ready_to_send(repo)
        gml = self.clone / self.RUN

        def apply_textures(self, code, gid, images):
            gml.write_text(in_building(gml.read_text(encoding="utf-8"), "<!-- textured -->"), encoding="utf-8")
            return {"added": [], "replaced": [], "new": True}
        with patch.object(tex.TexRepo, "_fresh_base", lambda _repo, rel, head=self.head: head), \
                patch.object(tex.TexRepo, "apply_textures", apply_textures):
            result = repo.send(tex.TEXTURE, {"tile": "53394611", "gid": "gml-bldg-1", "images": [], "faceCount": 1,
                                     "consentCC0": True, "reason": "Photographed from the street on 2026-09-01."})
        meta = fmt.parse([self.hub.nodes[self.receipt(result, repo)]["versions"][1][1]])["meta"]
        self.assertEqual((set(meta), meta["about"]), ({"encoding", "about", "head", "sha256", "parts"}, {"tile": "53394611", "gid": "gml-bldg-1"}))   # no `consent`
        self.assertEqual(git(self.clone, "log", "-1", "--format=%(trailers:key=Rights-Text,valueonly)", result["commit"]).strip(), "2026-11-29")
        self.assertIn("Data Contribution Policy](../blob/main/docs/data-contribution-policy.md) 2026-11-29)", self.hub.nodes[1]["body"])


class TestTheSendKeepsWhatItNeeds(_PushFixture):
    """R1 and the copy of a send (the proposer-flow request, batches 1 and 2): whatever raises from the edit on leaves the tree as it was;
    the copy is written right after the commit, once, with the words of the send, and is never deleted; nothing in it says how the
    send stands. A kept branch is the order to send its commit."""
    RUN = "city/udx/bldg/53394611_bldg_6697_op.gml"

    def setUp(self):
        super().setUp()
        ready_to_send(self.repo)
        self.head = git(self.clone, "rev-parse", "HEAD")

    def the_one_copy(self) -> tuple:
        copies = copy_store.read(SAMPLE_CITY)
        self.assertEqual(len(copies), 1, copies)
        return next(iter(copies.items()))

    def test_a_failure_between_the_edit_and_the_commit_leaves_the_written_file_out_of_the_tree(self):
        # R1: about twelve lines (the stable ID, the branch name, the message) sat between apply() and the try
        before = (self.clone / self.RUN).read_bytes()

        def apply():
            (self.clone / self.RUN).write_bytes(before + b"<!-- written -->")
            return attr.Edit(lambda bid, rights: 1 / 0)                 # describe() raises
        with patch.object(attr.Repo, "_fresh_base", lambda _repo, rel, head=self.head: head), self.assertRaises(ZeroDivisionError):
            self.repo.send_proposal("attribute", "53394611", "gml-bldg-1", self.RUN, apply)
        self.assertEqual((self.clone / self.RUN).read_bytes(), before)
        self.assertEqual(git(self.clone, "status", "--porcelain"), "")
        self.assertEqual((copy_store.read(SAMPLE_CITY), self.hub.nodes), ({}, {}))     # nothing was committed: no copy, nothing sent

    def test_the_copy_is_written_once_and_before_anything_is_sent(self):
        written = []
        real = copy_store.update

        def watching(city, commit, **fields):
            written.append((commit, len(self.hub.nodes)))                   # how many issues exist at that moment
            return real(city, commit, **fields)
        with patch.object(copy_store, "update", watching):
            result = self.repo.send(attr.ATTRIBUTE, self.payload)
        self.assertEqual(written, [(result["commit"], 0)])

    def test_the_copy_holds_the_editors_input_without_the_images(self):
        self.repo.send(attr.ATTRIBUTE, {**self.payload, "images": ["not kept"]})
        self.assertEqual(self.the_one_copy()[1]["input"], dict(self.payload))

    def test_the_copy_holds_no_word_on_how_the_send_stands(self):
        self.repo.send(attr.ATTRIBUTE, self.payload)
        self.assertEqual(sorted(self.the_one_copy()[1]), sorted([
            "version", "kind", "time", "login", "input", "images", "removed", "replaced",        # what the editor opens on again
            "base", "tile", "building", "title", "text", "reason"]))                              # the proposal of interface A, less what the ref says (the clone, the branch)

    def test_the_copy_names_the_account_and_the_base_of_its_commit(self):
        self.repo.send(attr.ATTRIBUTE, self.payload)
        commit, copy = self.the_one_copy()
        self.assertEqual({k: copy[k] for k in ("version", "kind", "login", "tile", "building", "base")},
                         {"version": 1, "kind": "attribute", "login": "alice", "tile": "53394611", "building": "gml-bldg-1", "base": self.head})

    def test_the_order_is_said_by_the_ref_alone_whatever_an_older_copy_says_of_the_clone_and_the_branch(self):
        result = self.repo.send(attr.ATTRIBUTE, self.payload)
        copy_store.update(SAMPLE_CITY, result["commit"], clone="/another/place", branch="edit/another-name")      # a copy of before held both
        self.assertEqual([(order["commit"], order["branch"]) for order in self.repo.orders()], [(result["commit"], result["branch"])])
        self.assertEqual(self.receipt(result), 1)                       # sent from this clone and the ref's branch

    def test_the_copys_time_is_utc(self):
        self.repo.send(attr.ATTRIBUTE, self.payload)
        self.assertRegex(self.the_one_copy()[1]["time"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00$")

    def test_the_copy_holds_the_title_github_got(self):
        self.receipt(self.repo.send(attr.ATTRIBUTE, self.payload))
        copy = self.the_one_copy()[1]
        self.assertEqual(copy["title"], self.hub.nodes[1]["title"])

    def test_the_same_send_is_repeated_from_the_copy_and_the_kept_branch_alone(self):
        result = self.repo.send(attr.ATTRIBUTE, self.payload)
        self.hub.down = True
        self.assertFalse(self.deliver(result))
        self.hub.down = False
        commit, copy = self.the_one_copy()
        replies = []
        self.repo.kit_send({"op": "send", "id": "again", "repository": SAMPLE_CITY,
                            "proposal": self.repo._proposal(copy, result["branch"])}, "tok-a", replies.append)
        self.assertEqual({k: replies[-1].get(k) for k in ("kind", "receipt", "commit")}, {"kind": "sent", "receipt": 1, "commit": commit})

    def test_sends_for_one_building_in_one_second_each_get_a_branch_of_their_own(self):
        class Still(attr.datetime):   # the clock of the branch's name stands still
            @classmethod
            def now(cls, tz=None):
                return attr.datetime(2026, 11, 29, 15, 49, 21, tzinfo=tz)
        with patch.object(attr, "datetime", Still):
            sent = [self.repo.send(attr.ATTRIBUTE, {**self.payload, "changes": [{**PAYLOAD["changes"][0], "new": new}]}) for new in ("3", "4", "5")]
        name = "edit/bldg-1-20261129-154921"                                 # the first keeps the name a send has always had
        self.assertEqual([one["branch"] for one in sent], [name, name + "-2", name + "-3"])
        for one in sent[:-1]:                                               # each newer send ended the order before it: the commit is kept under its own name, for its copy
            self.assertEqual(git(self.clone, "rev-parse", f"refs/citygml/copies/{one['branch']}"), one["commit"])
        self.assertEqual({order["commit"]: order["branch"] for order in self.repo.orders()}, {sent[-1]["commit"]: sent[-1]["branch"]})
        self.assertEqual(git(self.clone, "rev-parse", sent[-1]["branch"]), sent[-1]["commit"])
        self.assertEqual(self.receipt(sent[-1]), 1)

    def test_a_copy_that_cannot_be_written_is_told_and_nothing_is_sent(self):
        def full(*_a, **_k):
            raise OSError("disk full")
        with patch.object(copy_store, "update", full), patch.object(attr.Repo, "kit_send", lambda *a: self.fail("sent")), \
                self.assertRaises(RuntimeError) as ctx:
            self.repo.send(attr.ATTRIBUTE, self.payload)
        self.assertEqual(str(ctx.exception), "Your proposal was not sent: this computer could not keep a copy of it (OSError: disk full). "
                                             "Your edits remain on this screen.")
        self.assertFalse(isinstance(ctx.exception, attr.SendError))        # there is no copy to name
        self.assertEqual(git(self.clone, "status", "--porcelain"), "")
        self.assertEqual(git(self.clone, "rev-parse", "--abbrev-ref", "HEAD"), "main")

    def stopped_by_the_checks(self) -> str:
        """A send the checks could not judge: the commit of its copy, as the error names it."""
        def broken(*_a, **_k):
            raise OSError("no room left")
        with patch.object(attr.judge_change, "judge_commit", broken), self.assertRaises(attr.SendError) as ctx:
            self.repo.send(attr.ATTRIBUTE, self.payload)
        return ctx.exception.commit

    def test_a_checks_stop_leaves_a_copy_and_names_it(self):
        self.assertEqual(self.stopped_by_the_checks(), self.the_one_copy()[0])

    def test_a_checks_stop_writes_no_mark_into_the_copy(self):
        self.stopped_by_the_checks()
        self.assertEqual({"stopped", "not_sent", "receipt"} & set(self.the_one_copy()[1]), set())

    def test_while_the_checks_judge_a_commit_it_has_no_branch_and_its_copys_ref_keeps_it(self):
        seen = []

        def judging(_root, commit, *_a, **_k):
            seen.append((git(self.clone, "branch", "--list", "edit/*"),
                         git(self.clone, "for-each-ref", "--format=%(objectname)", "refs/citygml/copies/") == commit))
            return []
        with patch.object(attr.judge_change, "judge_commit", judging):
            self.repo.send(attr.ATTRIBUTE, self.payload)
        self.assertEqual(seen, [("", True)])

    def test_a_checks_stop_keeps_no_branch_since_a_kept_branch_is_the_order_to_send(self):
        self.stopped_by_the_checks()
        self.assertEqual(git(self.clone, "branch", "--list", "edit/*"), "")

    def test_the_editor_still_opens_on_the_copy_of_a_send_the_checks_stopped(self):
        commit = self.stopped_by_the_checks()
        self.assertEqual(self.repo.reopen(attr.ATTRIBUTE, commit)["reason"], self.payload["reason"])

    def test_the_commit_of_a_send_the_checks_stopped_is_kept_for_its_copy_and_orders_nothing(self):
        commit = self.stopped_by_the_checks()
        self.assertEqual(git(self.clone, "for-each-ref", "--format=%(objectname)", "refs/citygml/copies/"), commit)
        self.assertEqual(self.repo.orders(), [])

    def test_the_server_names_the_copy_in_the_answer_to_a_send_the_checks_stopped(self):
        def broken(*_a, **_k):
            raise OSError("no room left")
        with patch.object(attr.judge_change, "judge_commit", broken):
            sent = post_send(self.repo, self.payload)
        self.assertEqual((sent["status"], sent["obj"]["ok"], sent["obj"]["copy"]), (400, False, next(iter(copy_store.read(SAMPLE_CITY)))))

    def test_the_server_answers_a_send_at_once_and_github_has_nothing_yet(self):
        self.hub.down = True                                           # the request does not reach GitHub at all
        sent = post_send(self.repo, self.payload)
        self.assertEqual((sent["status"], sent["obj"]["ok"], sent["obj"]["commit"]), (200, True, next(iter(copy_store.read(SAMPLE_CITY)))))
        self.assertEqual(self.hub.nodes, {})

    def test_the_editor_opens_on_a_copy_and_leaves_out_and_names_a_value_that_no_longer_matches(self):
        result = self.repo.send(attr.ATTRIBUTE, {**self.payload, "reason": "my notes"})
        copy = self.repo.reopen(attr.ATTRIBUTE, result["commit"])
        self.assertEqual((copy["tile"], copy["building"], copy["reason"], copy["left"]), ("53394611", "gml-bldg-1", "my notes", []))
        self.assertEqual([c["key"] for c in copy["changes"]], ["storeysAboveGround#0"])
        self.assertEqual(copy["sourceSelections"], self.payload["sourceSelections"])
        self.assertEqual(git(self.clone, "status", "--porcelain"), "")
        gml = self.clone / self.RUN                                        # the city changes the same value meanwhile
        gml.write_text(gml.read_text(encoding="utf-8").replace(">2</bldg:storeysAboveGround>", ">5</bldg:storeysAboveGround>"), encoding="utf-8")
        again = attr.Repo(self.clone).reopen(attr.ATTRIBUTE, result["commit"])
        self.assertEqual((again["changes"], again["sourceSelections"]), ([], []))
        self.assertEqual(again["left"], [{"label": "Floors above ground", "old": "2", "new": "3", "now": "5"}])   # named, not put back
        self.assertEqual(git(self.clone, "status", "--porcelain"), f"M {self.RUN}")                  # opening wrote nothing: only the change made above

    def test_only_a_copy_kept_on_this_computer_by_this_editor_opens(self):
        with self.assertRaises(copy_store.NoCopy) as ctx:
            self.repo.reopen(attr.ATTRIBUTE, "0" * 40)
        self.assertEqual(str(ctx.exception), "This computer holds no copy of that proposal: a copy is kept only on the computer that sent it.")
        result = self.repo.send(attr.ATTRIBUTE, self.payload)
        from tests.support import load_app
        tex = load_app("tex_copy_other", "tools/tex_editor/app.py")
        with self.assertRaises(copy_store.NoCopy) as ctx:
            tex.TexRepo(self.clone).reopen(tex.TEXTURE, result["commit"])
        self.assertEqual(str(ctx.exception), "That copy was made by the other editor.")


class _SendFixture(_PushFixture):
    """The clone of #122's review of the send (F1, F2, F8, F9, F17), with an edit the tests write by hand."""
    RUN = "city/udx/bldg/53394611_bldg_6697_op.gml"
    IMG = "city/udx/bldg/53394611_bldg_6697_appearance/tex_old.jpg"
    NEW = "city/udx/bldg/53394611_bldg_6697_appearance/tex_new.jpg"

    def setUp(self):
        super().setUp()
        ready_to_send(self.repo)
        (self.clone / self.IMG).parent.mkdir(parents=True, exist_ok=True)
        (self.clone / self.IMG).write_bytes(b"\xff\xd8\xff\xd9")
        git(self.clone, "add", self.IMG)
        git(self.clone, "commit", "-qm", "an image")
        self.head = git(self.clone, "rev-parse", "HEAD")
        self.fresh = patch.object(attr.Repo, "_fresh_base", lambda _repo, rel, head=self.head: head)
        self.fresh.start()
        self.addCleanup(self.fresh.stop)

    def state(self) -> tuple:
        """Everything a person could notice in the clone: branch, branches, index, working tree, untracked files."""
        return (git(self.clone, "rev-parse", "--abbrev-ref", "HEAD"), git(self.clone, "branch", "--list"),
                git(self.clone, "diff", "--cached", "--name-status"), git(self.clone, "diff", "--name-status"), git(self.clone, "ls-files", "--others", "--exclude-standard"),
                (self.clone / self.RUN).read_bytes())

    @staticmethod
    def describe(bid, rights):
        return (f"Update attributes (x): 1 → 2\n\nBuilding: {bid}\n{attr.building_identity.rights_text_trailer(rights)}",
                "Update attributes (x)", "text", "why")

    def edit(self, *, then=None, replace=False):
        """An apply() that writes the tile and a new image (and, with replace, removes the old image), then does `then`."""
        def apply():
            (self.clone / self.NEW).write_bytes(b"\xff\xd8\xff\xd9new")
            (self.clone / self.RUN).write_text(in_building((self.clone / self.RUN).read_text(encoding="utf-8"), "<!-- x -->"), encoding="utf-8")
            if replace:
                (self.clone / self.IMG).unlink()
            if then:
                then()
            return attr.Edit(self.describe, added=[self.NEW], removed=[self.IMG] if replace else [])
        return apply

    def send(self, apply):
        return self.repo.send_proposal("attribute", "53394611", "gml-bldg-1", self.RUN, apply)


class TestASendDestroysNothingItDidNotWrite(_SendFixture):
    """F1: the tile the person changed is never rolled back from the index."""
    def test_a_tile_with_changes_of_its_own_is_never_touched_and_the_send_does_not_start(self):
        # F1: apply() failed for an ordinary reason and the rollback restored the tile from the index: the hand change was gone
        tile = self.clone / self.RUN
        tile.write_text(in_building(tile.read_text(encoding="utf-8"), "<!-- mine -->"), encoding="utf-8")
        before, called = self.state(), []
        with self.assertRaises(RuntimeError) as ctx:
            self.send(lambda: called.append(1))
        self.assertIn(self.RUN, str(ctx.exception))
        self.assertIn("changes", str(ctx.exception))
        self.assertEqual((called, self.state()), ([], before))
        git(self.clone, "add", self.RUN)                                    # staged is as much the person's as unstaged
        before = self.state()
        with self.assertRaises(RuntimeError):
            self.send(lambda: called.append(1))
        self.assertEqual((called, self.state()), ([], before))


class TestASendLeavesNothingBehind(_SendFixture):
    """F2, F8, F9, F17: whatever stops a send between its first write and its end leaves the clone as before (index, working tree,
    branch); the commit is built without touching either."""

    def test_a_failed_apply_leaves_what_it_wrote_out_of_the_clone_and_the_clone_on_its_branch(self):
        # F9: a file written, an image removed, then the write fails: the image stayed deleted and blocked every later send
        before = self.state()

        def fails():
            raise PermissionError("in use")
        with self.assertRaises(PermissionError):
            self.send(self.edit(then=fails, replace=True))
        self.assertEqual(self.state(), before)
        self.assertTrue((self.clone / self.IMG).is_file())
        self.assertEqual(git(self.clone, "status", "--porcelain"), "")

    def test_a_commit_that_cannot_be_made_leaves_nothing_staged_and_no_branch(self):
        # F2, F17: the edit stayed staged and in the tree, and the branch stayed
        before = self.state()
        with patch.object(attr.Repo, "_write_commit", side_effect=RuntimeError("no commit")), self.assertRaises(RuntimeError):
            self.send(self.edit(replace=True))
        self.assertEqual(self.state(), before)
        self.assertEqual(copy_store.read(SAMPLE_CITY), {})

    def test_a_copy_that_cannot_be_kept_leaves_no_branch(self):
        before = self.state()
        with patch.object(copy_store, "update", side_effect=OSError("disk full")), self.assertRaises(RuntimeError):
            self.send(self.edit())
        self.assertEqual(self.state(), before)

    def test_the_clone_never_leaves_its_branch_and_its_index_and_tree_are_never_written_by_the_commit(self):
        # F8: a kill between `checkout -b` and `checkout prev` left the clone on the edit branch: there is no checkout now
        seen = []
        real = attr.Repo._write_commit

        def watching(repo, *args, **kwargs):
            seen.append((git(self.clone, "rev-parse", "--abbrev-ref", "HEAD"), git(self.clone, "diff", "--cached", "--name-status")))
            return real(repo, *args, **kwargs)
        with patch.object(attr.Repo, "_write_commit", watching), patch.object(attr.Repo, "kit_send", lambda *a: self.fail("sent")):
            self.send(self.edit(replace=True))      # the request makes the commit and its order and returns: it sends nothing
        self.assertEqual(seen, [("main", "")])

    def test_the_commit_holds_the_edit_alone_on_the_fetched_base(self):
        result = self.send(self.edit(replace=True))
        self.assertEqual(sorted(git(self.clone, "diff", "--name-status", "--no-renames", self.head, result["branch"]).splitlines()),
                         sorted([f"A\t{self.NEW}", f"D\t{self.IMG}", f"M\t{self.RUN}"]))
        self.assertEqual(git(self.clone, "rev-parse", result["branch"] + "^"), self.head)
        self.assertEqual(git(self.clone, "status", "--porcelain"), "")
        self.assertEqual(git(self.clone, "log", "-1", "--format=%an <%ae>", result["branch"]), "alice <1+alice@users.noreply.github.com>")

    def test_the_message_reaches_git_as_utf8_bytes_with_lf_line_ends_whatever_the_computer_uses(self):
        # text mode without an encoding writes in the computer's own encoding and line ends (cp1252 and CRLF on
        # Windows); this computer's happen to be UTF-8 and LF, so what the child is given is looked at as well
        message = ("Update attributes (Grünfläche): 2 → 3\n\n- Ærø: Wohnhaus → Laden\n\n"
                   "Building: {bid}\n{rights}")
        given, real = [], attr.subprocess.run

        def watching(cmd, **kw):
            if kw.get("input") is not None:   # the plumbing commands that write to git (every git of the tools is passed `input`)
                given.append((cmd, kw))
            return real(cmd, **kw)
        def describe(bid, rights):
            nonlocal message
            message = message.format(bid=bid, rights=attr.building_identity.rights_text_trailer(rights))
            return message, "t", "text", "why"
        self.describe = describe
        with patch.object(attr.subprocess, "run", watching):
            result = self.send(self.edit())
        self.assertTrue(given)
        for cmd, kw in given:   # bytes both ways: no encoding and no line end is left to the computer
            self.assertFalse(kw.get("text") or kw.get("universal_newlines") or kw.get("encoding"), cmd)
            self.assertIsInstance(kw["input"], (bytes, type(None)), cmd)
        self.assertEqual([kw["input"] for cmd, kw in given if "commit-tree" in cmd], [(message + "\n").encode("utf-8")])
        kept = real([runtime.git_exe(), "-C", str(self.clone), "cat-file", "commit", result["commit"]], capture_output=True).stdout
        self.assertEqual(kept.split(b"\n\n", 1)[1], (message + "\n").encode("utf-8"))
        self.assertNotIn(b"\r", kept)

    def test_a_send_that_changes_nothing_says_so_and_leaves_nothing(self):
        before = self.state()
        with self.assertRaises(ValueError) as ctx:
            self.send(lambda: attr.Edit(self.describe))
        self.assertIn("no change", str(ctx.exception).lower())
        self.assertEqual(self.state(), before)

    def test_a_send_started_on_a_clone_a_killed_send_left_dirty_puts_it_right_and_goes_on(self):
        # F2, F8, F9: the process was killed after the edit was written (nothing ran the way back)
        before = self.state()
        with patch.object(attr.Repo, "_put_back", lambda *a, **k: None), self.assertRaises(PermissionError):
            self.send(self.edit(then=lambda: (_ for _ in ()).throw(PermissionError("killed")), replace=True))
        self.assertNotEqual(self.state(), before)                          # the clone was left dirty
        result = self.send(self.edit())
        self.assertEqual(sorted(git(self.clone, "diff", "--name-status", "--no-renames", self.head, result["branch"]).splitlines()),
                         sorted([f"A\t{self.NEW}", f"M\t{self.RUN}"]))   # the earlier edit is not in it, the image it removed is back
        self.assertEqual(git(self.clone, "status", "--porcelain"), "")


class TestWordsTheCityRefusesAreRefusedAtOnce(_PushFixture):
    """The kit's gate refuses a message that closes an issue or names an account; the editor asks the kit's own two functions
    about the reason and each value before anything is written, and names the field."""

    def setUp(self):
        super().setUp()
        ready_to_send(self.repo)
        self.head = git(self.clone, "rev-parse", "HEAD")

    def refused(self, payload) -> str:
        with patch.object(attr.Repo, "_fresh_base", lambda _repo, rel, head=self.head: self.fail("started")), \
                self.assertRaises(ValueError) as ctx:
            self.repo.send(attr.ATTRIBUTE, payload)
        self.assertEqual(git(self.clone, "status", "--porcelain"), "")
        return str(ctx.exception)

    def test_a_reason_that_closes_an_issue_is_refused_naming_the_reason(self):
        said = self.refused({**self.payload, "reason": "fixes #12"})
        self.assertIn("reason", said.lower())
        self.assertIn("#12", said)

    def test_a_value_with_an_at_name_is_refused_naming_its_label(self):
        change = {**PAYLOAD["changes"][0], "new": "Bar @Station"}
        said = self.refused({**self.payload, "changes": [change]})
        self.assertIn("Floors above ground", said)
        self.assertIn("@", said)

    def test_ordinary_words_are_not_in_the_way(self):
        for text in ("Marienplatz #8", "info@example.org"):
            self.assertIsNone(attr.Repo._check_words(self.repo, [("x", text)]), text)

    def test_the_texture_editor_asks_the_same_about_its_reason(self):
        from tests.support import load_app
        tex = load_app("tex_words", "tools/tex_editor/app.py")
        with patch.object(tex.TexRepo, "apply_textures", lambda *a: self.fail("written")), self.assertRaises(ValueError) as ctx:
            tex.TexRepo(self.clone).send(tex.TEXTURE, {"tile": "53394611", "gid": "gml-bldg-1", "images": [{}], "faceCount": 1,
                                               "consentCC0": True, "reason": "closes #3 and thanks @someone"})
        self.assertIn("reason", str(ctx.exception).lower())


class TestTheKitsAnswerToASend(_PushFixture):
    """The editors' side of interface A: the request is the operation, an id, the city and the proposal, nothing else;
    `sent` fulfils the order; an error of GitHub's keeps the order (the send is repeated); a refusal of the kit's or a
    request it calls invalid, which the editor's request should have told, drops it with one printed line."""

    SENT = {"kind": "sent", "receipt": 7, "commit": "c" * 40}

    def setUp(self):
        super().setUp()
        # the checks before a send pass without being run: what they judge is held by the classes above
        judged = patch.object(attr.judge_change, "judge_commit", lambda *_a, **_k: [])
        judged.start()
        self.addCleanup(judged.stop)
        ready_to_send(self.repo)
        self.requests = []
        self.printed = io.StringIO()

    def send(self, *replies) -> tuple:
        """One send whose order the kit answers with `replies`: (the editor's result, how the order's send ended);
        the request the kit was given is kept, and what the order's send printed (`printed`; the editor's request
        before it prints lines of its own, of the fetch)."""
        def kit_send(repo, request, token, say):
            self.requests.append(request)
            for reply in replies:
                say({"id": request["id"], **reply})
        with patch.object(attr.Repo, "kit_send", kit_send):
            result = self.repo.send(attr.ATTRIBUTE, dict(self.payload))
            self.assertEqual(self.requests, [])                           # the editor's request asks nothing of the kit
            with contextlib.redirect_stdout(self.printed):
                return result, self.deliver(result)

    def failing(self, code: str, message: str) -> tuple:
        return self.send({"kind": "error", "code": code, "message": message})

    def branches(self) -> str:
        return git(self.clone, "branch", "--list", "edit/*")

    def test_the_request_holds_the_operation_an_id_the_city_and_the_proposal_only(self):
        self.send(self.SENT)
        self.assertEqual(sorted(self.requests[0]), ["id", "op", "proposal", "repository"])

    def test_the_proposal_handed_to_the_kit_is_what_the_copy_holds(self):
        result, _ended = self.send(self.SENT)
        copy = copy_store.read(SAMPLE_CITY)[result["commit"]]
        self.assertEqual(self.requests[0]["proposal"],
                         {"clone": str(self.clone.resolve()), "branch": result["branch"],      # as the ref says them
                          **{k: copy[k] for k in ("base", "tile", "building", "title", "text", "reason")}})

    def test_sent_answers_that_the_order_is_none_any_more(self):
        self.assertIs(self.send(self.SENT)[1], True)

    def test_sent_fulfils_the_order(self):
        self.send(self.SENT)
        self.assertEqual((self.branches(), self.repo.orders()), ("", []))

    def test_an_error_of_githubs_keeps_the_branch(self):
        result, _ended = self.failing(attr.handover_app.GITHUB, "no line")
        self.assertEqual(git(self.clone, "rev-parse", f"refs/heads/{result['branch']}"), result["commit"])

    def test_an_error_of_githubs_answers_that_the_order_stays(self):
        self.assertIs(self.failing(attr.handover_app.GITHUB, "no line")[1], False)

    def test_a_refusal_of_the_kits_keeps_no_branch(self):
        self.failing(attr.handover_app.REFUSED, "no commit to send")
        self.assertEqual(self.branches(), "")

    def test_a_refusal_of_the_kits_prints_one_line_in_the_kits_words(self):
        self.failing(attr.handover_app.REFUSED, "no commit to send")
        self.assertEqual(self.printed.getvalue().splitlines(), ["  a proposal was not sent: the kit refuses it (no commit to send)"])

    def test_a_request_the_kit_calls_invalid_keeps_no_branch(self):
        self.failing(attr.handover_app.INVALID, "no such field")
        self.assertEqual(self.branches(), "")

    def test_the_copy_of_a_refused_commit_still_opens(self):
        result, _ended = self.failing(attr.handover_app.REFUSED, "no commit to send")
        self.assertEqual(self.repo.reopen(attr.ATTRIBUTE, result["commit"])["reason"], self.payload["reason"])


class TestSmallThingsOfTheEditorsFiles(_PushFixture):
    """Review F13, F16 and the 3D view's file (#122)."""

    def test_a_copy_is_named_by_a_commit_id_only(self):
        for bad in ("../x", "--output=x", "abc", "G" * 40):
            with self.assertRaises(copy_store.NoCopy):
                copy_store.kept(self.repo.root, bad, "attribute")

    def test_a_git_failure_shown_to_the_person_names_no_folder_of_the_computer(self):
        with self.assertRaises(RuntimeError) as ctx:
            self.repo._git("checkout", "no-such-branch-" + str(self.repo.root))
        self.assertNotIn(str(self.repo.root), str(ctx.exception))
        self.assertNotIn(str(runtime.home()), str(ctx.exception))

    def test_the_answer_to_a_refused_send_names_no_home_folder(self):
        repo = self.repo
        repo.send = lambda kind, body: (_ for _ in ()).throw(RuntimeError(f"failed at {runtime.home()}/x"))
        sent = post_send(repo, self.payload)
        self.assertEqual(sent["status"], 400)
        self.assertNotIn(str(runtime.home()), sent["obj"]["error"])

    def test_a_tile_with_a_doctype_is_refused_by_the_shared_safe_parser(self):
        gml = self.clone / "city/udx/bldg/53394611_bldg_6697_op.gml"
        raw = gml.read_bytes()
        gml.write_bytes(raw.replace(b"?>", b'?>\n<!DOCTYPE x [<!ENTITY a "b">]>', 1) if b"?>" in raw else b'<!DOCTYPE x [<!ENTITY a "b">]>' + raw)
        with self.assertRaises(attr.ET.ParseError):
            self.repo.building("53394611", "gml-bldg-1")


class TestWhatThePersonAgreesToIsTheCitysPolicy(_PushFixture):
    """The dialog shows the city's own policy text and version, the send records that version, and the tools keep no
    paraphrase of their own (review x-privacy 10, 11; x-three-languages 10.2)."""
    POLICY = "docs/data-contribution-policy.md"

    def setUp(self):
        super().setUp()
        ready_to_send(self.repo)
        self.head = git(self.clone, "rev-parse", "HEAD")

    def test_the_confirmation_carries_the_policy_text_and_version_the_send_reads(self):
        info = self.repo.submission_info()
        self.assertEqual(info["policy"]["version"], "2026-11-29")
        self.assertEqual(info["policy"]["text"], (self.clone / self.POLICY).read_text(encoding="utf-8"))

    def test_a_policy_that_changed_since_the_dialog_is_refused_before_anything_is_written(self):
        gml = self.clone / "city/udx/bldg/53394611_bldg_6697_op.gml"
        before = gml.read_bytes()
        with patch.object(attr.Repo, "_fresh_base", lambda _repo, rel, head=self.head: head), \
                self.assertRaises(RuntimeError) as ctx:
            self.repo.send(attr.ATTRIBUTE, {**self.payload, "policyVersion": "2026-01-01"})
        self.assertIn("2026-01-01", str(ctx.exception))
        self.assertIn("2026-11-29", str(ctx.exception))
        self.assertEqual(gml.read_bytes(), before)
        self.assertEqual(copy_store.read(SAMPLE_CITY), {})

    def test_the_version_the_dialog_showed_is_the_version_recorded(self):
        result = self.repo.send(attr.ATTRIBUTE, {**self.payload, "policyVersion": "2026-11-29"})
        self.assertIn("Rights-Text: 2026-11-29", git(self.clone, "log", "-1", "--format=%B", result["branch"]))

    def test_the_tools_keep_no_paraphrase_of_the_policy(self):
        for path in ("tools/tex_editor/app.py", "tools/tex_editor/index.html", "tools/attr_editor/app.py"):
            self.assertNotIn("practice-photos", (REPO_ROOT / path).read_text(encoding="utf-8"), path)
        for lang in ("en", "ja", "de"):
            text = (REPO_ROOT / f"tools/i18n/catalogs/tex_editor/{lang}.json").read_text(encoding="utf-8")
            for key in ("tex.cc0_text", "proposal.rights_body"):
                self.assertNotIn(f'"{key}"', text, (lang, key))


class TestOnlyTheNoreplyIdentityIsPublished(_PushFixture):
    """The commit travels in the public bundle: its author and committer are the account's noreply address (the gate's rule)
    and it carries no signature, or the editor refuses before anything is sent."""
    NOREPLY = "1+alice@users.noreply.github.com"

    def setUp(self):
        super().setUp()
        ready_to_send(self.repo)
        self.head = git(self.clone, "rev-parse", "HEAD")

    def commit_text(self, email: str, extra: str = "") -> str:
        """A commit object of the clone's tree, written as text (no identity is needed to store it)."""
        tree = git(self.clone, "rev-parse", "HEAD^{tree}")
        body = (f"tree {tree}\nparent {self.head}\nauthor alice <{email}> 1 +0000\ncommitter alice <{email}> 1 +0000\n"
                f"{extra}\nm\n")
        return git(self.clone, "hash-object", "-t", "commit", "-w", "--stdin", input=body)

    def test_the_commit_of_the_accounts_noreply_address_passes(self):
        self.assertIsNone(self.repo._identity_problem(self.commit_text(self.NOREPLY), "alice", 1))

    def test_a_real_address_in_the_commit_is_refused_naming_the_email(self):
        said = self.repo._identity_problem(self.commit_text("real.person@example.com"), "alice", 1)
        self.assertIn("email", said)

    def test_a_signed_commit_is_refused(self):
        signed = self.commit_text(self.NOREPLY, "gpgsig -----BEGIN PGP SIGNATURE-----\n \n abc\n -----END PGP SIGNATURE-----\n")
        self.assertIn("signature", self.repo._identity_problem(signed, "alice", 1))

    def test_the_clones_own_config_plays_no_part_in_the_commit(self):
        # an author in the clone's config (one an earlier version wrote, or the person's own)
        # is not the commit's: the commit is given the sending account's name and noreply address
        clone_author(self.clone, "bob", 2)
        result = self.repo.send(attr.ATTRIBUTE, self.payload)
        self.assertEqual(git(self.clone, "log", "-1", "--format=%an %ae %cn %ce", result["branch"]),
                         "alice 1+alice@users.noreply.github.com alice 1+alice@users.noreply.github.com")

    def test_a_commit_that_does_not_pass_leaves_no_branch_and_nothing_sent(self):
        with patch.object(attr.Repo, "_identity_problem", lambda *a: "the commit carries a signature"), \
                patch.object(attr.Repo, "kit_send", lambda *a: self.fail("sent")), self.assertRaises(RuntimeError) as ctx:
            self.repo.send(attr.ATTRIBUTE, self.payload)
        self.assertIn("signature", str(ctx.exception))
        self.assertEqual(git(self.clone, "branch", "--list", "edit/*"), "")
        self.assertEqual((git(self.clone, "status", "--porcelain"), copy_store.read(SAMPLE_CITY)), ("", {}))


class TestAReplacementRemovesTheImageItReplaces(_PushFixture):
    """R26 (BC20), on the editor's commit: a replacement sent from the texture editor is one commit that adds the new image and
    removes the old one, unless another .gml of the image folder still refers to it. The texturing itself is the editor's own."""
    RUN = "city/udx/bldg/53394611_bldg_6697_op.gml"

    def setUp(self):
        super().setUp()
        import base64
        from tests import test_tex_id_grant as grant
        from tests.support import load_app
        self.grant, self.tex = grant, load_app("tex_removal", "tools/tex_editor/app.py")
        (self.clone / self.RUN).write_text(grant._idless_gml("gml-bldg-1"), encoding="utf-8")
        repo = self.tex.TexRepo(self.clone)
        res = repo.faces_json("53394611", "gml-bldg-1")
        self.old = repo.apply_textures("53394611", "gml-bldg-1", [{"orig": res["newAtlas"]["img"], "data": base64.b64encode(grant._JPEG_1PX).decode()}])["added"][0]
        git(self.clone, "add", "-A")
        git(self.clone, "commit", "-qm", "a textured building")
        self.head = git(self.clone, "rev-parse", "HEAD")
        self.repo = self.tex.TexRepo(self.clone)
        ready_to_send(self.repo)

    def send(self, **more) -> dict:
        import base64
        with patch.object(self.tex.TexRepo, "_fresh_base", lambda _repo, rel, head=self.head: head):
            return self.repo.send(self.tex.TEXTURE, {"tile": "53394611", "gid": "gml-bldg-1", "faceCount": 1, "consentCC0": True, "reason": "ok",
                                        "images": [{"orig": self.old, "data": base64.b64encode(self.grant._JPEG_1PX + b"other").decode()}], **more})

    def changes(self, result: dict) -> list:
        return sorted(git(self.clone, "diff", "--name-status", "--no-renames", self.head, result["branch"]).splitlines())

    def test_one_image_is_removed_and_one_added(self):
        result = self.send()
        new = result["added"][0]
        old_path = f"city/udx/bldg/{self.old}"
        self.assertEqual(self.changes(result), sorted([f"A\tcity/udx/bldg/{new}", f"D\t{old_path}", f"M\t{self.RUN}"]))
        self.assertEqual(result["removed"], [self.old])
        self.assertEqual(git(self.clone, "show", f"{result['commit']}:{self.RUN}").count(new), 1)
        self.assertEqual(git(self.clone, "status", "--porcelain", "--untracked-files=no"), "")     # the clone is as it was
        self.assertTrue((self.clone / old_path).is_file())                                         # and holds the old image again
        self.assertIn(f"`{self.old}` is removed in this proposal", fmt.human_part(self.hub.nodes[self.receipt(result)]["versions"][0][1]))
        self.assertEqual(git(self.clone, "log", "-1", "--format=%an", result["commit"]), "alice")

    def test_an_image_another_gml_still_names_stays(self):
        other = self.clone / "city/udx/bldg/other.gml"
        other.write_text(self.grant._idless_gml("gml-other").replace("</core:CityModel>", f"<app:imageURI>{self.old}</app:imageURI></core:CityModel>"), encoding="utf-8")
        git(self.clone, "add", "-A")
        git(self.clone, "commit", "-qm", "another tile names it")
        self.head = git(self.clone, "rev-parse", "HEAD")
        result = self.send()
        self.assertEqual(sorted(line[0] for line in self.changes(result)), ["A", "M"])            # added and changed, nothing removed
        self.assertTrue((self.clone / f"city/udx/bldg/{self.old}").is_file())


    def test_the_texture_editor_opens_on_a_copy_whose_images_it_reads_from_the_commit(self):
        # batch 2: the replaced image is removed by the commit; the sent one is read from it, and a face that no longer
        # belongs to the atlas it was changed in is left out and named
        pids = [f["pid"] for f in self.repo.faces_json("53394611", "gml-bldg-1")["faces"] if f["img"] == self.old]
        self.assertTrue(pids)
        result = self.send(faces=pids + ["gone-face"])
        copy = self.repo.reopen(self.tex.TEXTURE, result["commit"])
        self.assertEqual((copy["faces"], copy["left"], copy["reason"]), (pids, ["gone-face"], "ok"))
        self.assertEqual(copy["images"], [{"orig": self.old, "path": f"city/udx/bldg/{result['added'][0]}"}])
        sent = copy_store.image(self.repo.root, result["commit"], f"city/udx/bldg/{result['added'][0]}")
        self.assertEqual(sent, self.grant._JPEG_1PX + b"other")                            # the sent bytes, from the commit
        self.assertEqual(git(self.clone, "status", "--porcelain", "--untracked-files=no"), "")   # nothing written to the clone
        with self.assertRaises(copy_store.NoCopy):
            copy_store.image(self.repo.root, result["commit"], "city/udx/bldg/other.jpg")              # only the images the copy lists
        copy_store.update(SAMPLE_CITY, result["commit"], images=["city/udx/bldg/missing.jpg"],
                            replaced=[{"orig": self.old, "new": "city/udx/bldg/missing.jpg"}])
        with self.assertRaises(copy_store.NoCopy) as ctx:                                  # the commit can no longer be read
            self.repo.reopen(self.tex.TEXTURE, result["commit"])
        self.assertIn("can no longer be read on this computer", str(ctx.exception))

    def test_a_texture_copy_still_opens_with_its_images_once_its_order_is_fulfilled(self):
        result = self.send()
        self.receipt(result)
        self.assertEqual(git(self.clone, "branch", "--list", "tex/*"), "")                         # the ref has left refs/heads/
        copy = self.repo.reopen(self.tex.TEXTURE, result["commit"])
        self.assertEqual(copy["images"], [{"orig": self.old, "path": f"city/udx/bldg/{result['added'][0]}"}])
        self.assertEqual(copy_store.image(self.repo.root, result["commit"], copy["images"][0]["path"]), self.grant._JPEG_1PX + b"other")

    def test_a_path_is_given_to_git_with_forward_slashes_on_any_system(self):
        # `git show <commit>:<path>` takes forward slashes only; on Windows a path made with relative_to has backslashes
        from pathlib import PureWindowsPath
        with patch.object(self.repo, "root", PureWindowsPath("C:/clone")):
            self.assertEqual(self.repo._rel(PureWindowsPath("C:/clone/city/udx/bldg/tex_ab12.jpg")), "city/udx/bldg/tex_ab12.jpg")


class TestACityThatHasNotMoved(_PushFixture):
    """B1 (#99): these editors send a proposal as an issue, which only a city that has moved to v3
    takes in (its declaration names a hub of v3 or later in `min_hub`). To any other city nothing
    is sent, before anything is fetched or written; viewing and editing stay possible."""

    RUN = "city/udx/bldg/53394611_bldg_6697_op.gml"
    SAID = ("This city does not take proposals from this version of the tool yet. You can view and edit; "
            "sending will work once the city has moved to version 3; ask the city when.")

    def setUp(self):
        super().setUp()
        ready_to_send(self.repo)

    def declare(self, min_hub: "str | None") -> None:
        """The clone's declaration with this `min_hub` (none when None), committed in the clone."""
        import json as _json
        cfg = self.clone / "4dcitygml.json"
        data = _json.loads(cfg.read_text(encoding="utf-8"))
        data.pop("min_hub", None)
        data.update({"min_hub": min_hub} if min_hub else {})
        cfg.write_text(_json.dumps(data), encoding="utf-8")
        git(self.clone, "commit", "-q", "--allow-empty", "-am", f"min_hub {min_hub}")
        self.head = git(self.clone, "rev-parse", "HEAD")

    def refused(self, repo, send) -> None:
        before = (self.clone / self.RUN).read_bytes()
        fetched = []
        with patch.object(type(repo), "_fresh_base", lambda _repo, rel: fetched.append(rel)), \
                self.assertRaises(RuntimeError) as ctx:
            send()
        self.assertEqual(str(ctx.exception), self.SAID)
        self.assertEqual(fetched, [])                                   # before anything is fetched
        self.assertEqual((self.hub.nodes, self.hub.writes), ({}, 0))    # nothing sent
        self.assertEqual(git(self.clone, "rev-parse", "HEAD"), self.head)
        self.assertEqual(git(self.clone, "status", "--porcelain"), "")
        self.assertEqual((self.clone / self.RUN).read_bytes(), before)
        self.assertEqual(git(self.clone, "branch", "--list", "edit/*", "tex/*"), "")

    def test_a_v2_city_or_one_without_min_hub_is_sent_nothing_by_either_editor(self):
        from tests.support import load_app
        tex = load_app("tex_not_moved", "tools/tex_editor/app.py")
        for min_hub in ("hub-v2.0.0", "hub-v2.0.0-rc.2", None):
            with self.subTest(min_hub=min_hub):
                self.declare(min_hub)
                self.refused(self.repo, lambda: self.repo.send(attr.ATTRIBUTE, dict(self.payload)))
                repo = tex.TexRepo(self.clone)
                ready_to_send(repo)
                self.refused(repo, lambda: repo.send(tex.TEXTURE, {"tile": "53394611", "gid": "gml-bldg-1", "images": [],
                                                           "faceCount": 1, "consentCC0": True,
                                                           "reason": "Photographed from the street."}))
                # the confirmation says so and offers no send; the building is still shown
                self.assertEqual(self.repo.submission_info()["blocked"], self.SAID)
                self.assertEqual(self.repo.building_json("53394611", "gml-bldg-1")["buildingID"], "bldg-1")

    def test_the_confirmation_says_the_min_hub_refusal_the_send_would_give(self):
        # G6: the dialog's `blocked` did not carry min_hub; the person met it only when pressing send
        self.declare("hub-v3.5.0")
        with patch.dict(os.environ, {"CITYGML_HUB_TAG": "hub-v3.0.0"}):
            said = runtime.min_hub_refusal(self.clone)
            self.assertIn("hub-v3.5.0", said)
            self.assertEqual(self.repo.submission_info()["blocked"], said)
            with self.assertRaises(RuntimeError) as ctx:
                self.repo.send(attr.ATTRIBUTE, dict(self.payload))
            self.assertEqual(str(ctx.exception), said)
        with patch.dict(os.environ, {"CITYGML_HUB_TAG": "hub-v3.5.0"}):
            self.assertEqual(self.repo.submission_info()["blocked"], "")

    def test_a_v3_city_and_a_prerelease_of_v3_are_sent_to(self):
        ticks = iter(range(10))

        class Clock(attr.datetime):   # two sends within one second would name the same branch
            @classmethod
            def now(cls, tz=None):
                return attr.datetime(2026, 11, 28, 12, 0, next(ticks), tzinfo=tz)
        for number, min_hub in ((1, "hub-v3.0.0"), (2, "hub-v3.0.0-rc.2"), (3, "hub-v4.1.0")):
            with self.subTest(min_hub=min_hub), patch.object(attr, "datetime", Clock):
                self.declare(min_hub)
                self.assertEqual(self.repo.submission_info()["blocked"], "")
                self.assertEqual(self.receipt(self.repo.send(attr.ATTRIBUTE, dict(self.payload))), number)


class TestEditorsAreStartedWithAClone(unittest.TestCase):
    """S12: the editors' own first-run setup (a copy of the hub's clone job) was never reached from
    the hub; the editors are now route groups of the hub's server over its clone."""

    def test_the_texture_editor_posts_through_the_shared_handler(self):
        src = (REPO_ROOT / "tools/tex_editor/app.py").read_text(encoding="utf-8")
        self.assertNotIn("def do_POST", src)          # its copy of the error handling is gone (C6)
        self.assertNotIn("sync_upstream_main(", src)   # no sync at start racing the hub's (S12)
        attr_src = (REPO_ROOT / "tools/attr_editor/app.py").read_text(encoding="utf-8")
        for gone in ('"/api/setup"', '"/api/edit"', '"/api/revert"', '"/codelists/"', "CloneJob("):
            self.assertNotIn(gone, attr_src)


if __name__ == "__main__":
    unittest.main()
