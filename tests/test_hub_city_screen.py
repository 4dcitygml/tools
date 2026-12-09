#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The hub's screen of the city's people (tools/hub/city_screen.py): who is let in, what the list and one proposal hand
over, where the receiving runs and with whose credentials, what an action does and says, and the building's history.
The kit's issue stage is stood in for by the kit's own in-memory GitHub; real git is run by the kit's test_issue_receiving_git.py."""
from __future__ import annotations

import json
import os
import stat
import types
import unittest
from unittest.mock import patch

from tests.support import SAMPLE_CITY, TempHome, kit_fake, load_app, on_path, runtime

hub = load_app("hub_city_screen_app", "tools/hub/app.py")
screen = hub.city_screen
on_path("kit", "kit/tests")
from issue_stage import issue_intake  # noqa: E402
from shared import git_client  # noqa: E402
from intake_world import REPO, Intake  # noqa: E402  (the kit's world: a proposer's and the city's hands)
from test_handover import blob, commit_id  # noqa: E402
from test_issue_showing import report_of  # noqa: E402


class Session:
    login = "city-reviewer"

    def github_login(self):
        return "tok", self.login


class FakeScreen(screen.Screen):
    """The screen's side of a Hub over the kit's in-memory GitHub, as the account `who` of an `Intake` world."""

    def __init__(self, world: Intake, who):
        self._session, self.root, self._who = Session(), "clone-of-the-data", who
        self._screen_kept = {}

    def kit_github(self, _token):
        return self._who


class TestCityScreen(unittest.TestCase):
    def setUp(self):
        self._home = TempHome()
        self.home = self._home.__enter__()
        self.addCleanup(self._home.__exit__, None, None, None)
        self.world = Intake()
        self.screen = FakeScreen(self.world, self.world.reviewer)
        self.patches = [patch.object(runtime, "upstream_nwo", lambda _root=None: REPO),
                        patch.object(screen.issue_screen.issue_receiving, "report",
                                     lambda _clone, got, _checks=None: report_of(head=got["head"], texts=[("city/a.gml", [("<n>Old</n>", "<n>New</n>")])],
                                                                                 facts={"message": "Update\n\nBuilding: 13101-bldg-1\n"})),
                        patch.object(screen.issue_screen.issue_receiving, "declared", lambda _clone, reviewers: reviewers('{"proposal_reviewers": 3}')),
                        patch.object(screen.Screen, "_intake_clone", lambda _self, _nwo: "the-intake-clone")]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def test_only_the_citys_people_are_let_in_by_the_intakes_own_test(self):
        self.assertEqual(self.screen.screen_entry(), {"ok": True, "canReview": True})
        outsider = FakeScreen(self.world, self.world.ann)
        self.assertEqual(outsider.screen_entry(), {"ok": True, "canReview": False})
        for call in (outsider.screen_queue, lambda: outsider.screen_detail(1), lambda: outsider.screen_action(1, "ok", {})):
            with self.assertRaisesRegex(RuntimeError, "Only people who may write"):
                call()

    def test_the_pages_are_the_kits_steps_and_a_plain_list_of_the_citys_own_pull_requests_stands_beside_them(self):
        waiting, published = self.world.post(self.world.ann, blob(4000)), self.world.post(self.world.bob, blob(4000, "b"), gid="G2")
        self.world.take(self.world.reviewer, published)
        mine = {"number": 7, "title": "Reset\x1b[2K\u202e", "user": {"login": "city-admin"}, "html_url": "https://github.example/7", "head": {"ref": "reset/x", "repo": {"full_name": REPO}}}
        ours = {"number": 8, "title": "Update", "user": {"login": "city-admin"}, "html_url": "u", "head": {"ref": "intake/1-aaaaaaaaaa", "repo": {"full_name": REPO}}}
        with patch.object(self.world.reviewer, "pages", lambda path: iter([mine, ours])):
            found = self.screen.screen_queue()
        self.assertEqual([[r["number"] for r in rows] for rows in found["person"]], [[waiting], [], []])         # a page for each of the three OKs
        self.assertEqual([(r["number"], r["check"], r["mergeable"]) for r in found["final"]], [(published, "pending", False)])      # on the final look, waiting for its check
        self.assertEqual([(r["number"], r["progress"], r["open"]) for r in found["record"]], [(published, "running", True), (waiting, "passed", True)])
        self.assertEqual((found["open"], found["cursor"]), (2, None))
        pull = issue_intake.load(self.world.reviewer, REPO, published)["pull"]["number"]
        self.world.hub.check_run(pull, "success")
        self.assertEqual([(r["number"], r["mergeable"]) for r in self.screen.screen_queue()["final"]], [(published, True)])
        self.assertEqual(found["pulls"], [{"number": 7, "title": "Reset?[2K?", "author": "city-admin", "url": "https://github.example/7"}])      # a proposal's copy is not listed here
        self.assertNotIn("reasons", found)                                                    # the reasons are the boxes of one proposal

    def test_the_kit_is_handed_the_open_pull_requests_once_read_and_the_records_cursor(self):
        seen = []
        lists = lambda *args, **more: seen.append((args[1], more)) or {"person": [], "final": [], "maintenance": [], "record": [], "cursor": None, "open": 0, "skipped": []}      # noqa: E731
        open_pulls = [{"number": 3, "title": "t", "user": {"login": "x"}, "html_url": "u", "head": {"ref": "intake/1-aaaaaaaaaa", "repo": {"full_name": REPO}}}]
        asked = []
        with patch.object(screen.issue_screen, "lists", lists), patch.object(screen.issue_screen.issue_intake, "forsaken", lambda *_a: self.fail("the kit reads the maintenance cases")), \
                patch.object(self.world.reviewer, "pages", lambda path: asked.append(path) or iter(open_pulls)):
            found = self.screen.screen_queue("the-cursor")
        self.assertEqual(asked, [f"/repos/{REPO}/pulls?state=open"])                          # every open pull request, page after page (gh_client.pages)
        self.assertEqual(seen, [(REPO, {"pulls": open_pulls, "cursor": "the-cursor"})])
        self.assertEqual((found["pulls"], found["maintenance"]), ([], []))
        self.world.hub.out_of_order = "/pulls"                                                # the list of pull requests cannot be read
        with patch.object(screen.issue_screen, "lists", lists), self.assertRaises(screen.GitHubError):
            self.screen.screen_queue()
        self.assertEqual(len(seen), 1)                                                        # an error, not an empty list handed to the kit

    def test_the_queue_carries_the_numbers_of_the_issues_that_could_not_be_read(self):
        number = self.world.post(self.world.ann, blob(4000))
        self.world.hub.edit_page_size = 1                                                         # one version a page: a long history is many requests
        note = self.world.ann.comment(REPO, number, "a note")                                     # the proposer's own comment, edited often
        for n in range(8):
            self.world.ann.rest("PATCH", f"/repos/{REPO}/issues/comments/{note['id']}", {"body": f"a note {n}"})
        with patch.object(screen.issue_screen.issue_intake, "EDIT_REQUESTS", 3):
            found = self.screen.screen_queue()
        self.assertEqual((found["skipped"], found["person"][0]), ([number], []))

    def test_an_issue_whose_comments_were_not_read_is_on_no_page_and_its_number_is_given_to_look_at_on_github(self):
        number = self.world.post(self.world.ann, blob(4000))                                      # it holds one comment: its run's result
        self.world.bob.comment(REPO, number, "a note")                                            # one comment more than is read of a conversation
        with patch.object(screen.issue_screen.issue_intake, "COMMENTS", 1):
            found = self.screen.screen_queue()
        self.assertEqual((found["person"][0], found["skipped"]), ([], [number]))

    def test_a_copy_left_open_on_a_closed_issue_is_listed_for_maintenance_and_let_go_from_the_screen(self):
        number = self.world.post(self.world.ann, blob(4000))
        pull = self.world.take(self.world.reviewer, number)["pull"]
        self.world.ann.rest("PATCH", f"/repos/{REPO}/issues/{number}", {"state": "closed"})
        found = self.screen.screen_queue()
        self.assertEqual((found["maintenance"], found["pulls"], found["person"][0], found["final"]), ([{"number": number, "pull": pull, "case": "left-open", "does": "let-go"}], [], [], []))
        with self.assertRaisesRegex(ValueError, "is not a published copy of issue"):
            self.screen.screen_maintain(number + 1, {"pull": pull})
        self.assertEqual(self.screen.screen_maintain(number, {"pull": pull}), {"ok": True, "note": None})
        self.assertEqual(self.world.hub.nodes[pull]["state"], "closed")
        self.assertEqual(self.screen.screen_queue()["maintenance"], [])

    def test_one_proposal_comes_in_parts_the_head_needs_no_clone_and_no_git_the_content_names_the_building_and_the_history_follows_it(self):
        number = self.world.post(self.world.ann, blob(4000))
        self.patches[-1].stop()                                                          # the intake's clone is not made for the head
        with patch.object(screen.Screen, "_intake_clone", lambda *_a: self.fail("the head needs no clone")), \
                patch.object(screen.issue_screen.issue_receiving, "report", lambda *_a: self.fail("the head receives nothing")):
            head = self.screen.screen_detail(number)
        self.patches[-1].start()
        self.assertEqual((head["building"], head["run"], head["self"], head["author"], head["oks"], head["pull"]), ("G1", "success", False, "ann", [], None))
        self.assertNotIn("changes", head)
        self.assertNotIn("needed", head)                                                 # the list's row holds it
        self.assertEqual(head["url"], f"https://github.com/{REPO}/issues/{number}")
        content = self.screen.screen_content(number)
        self.assertEqual((content["building"], content["needed"]), ("13101-bldg-1", 3))      # the trailer of the commit's message
        self.assertEqual(content["changes"], [{"path": "city/a.gml", "places": [("<n>Old</n>", "<n>New</n>")]}])     # by place, before beside after
        log = "a" * 40 + "\x1f2026-05-01T10:00:00+00:00\x1fBob\x1fFix storeys\x1fFix storeys\n\nBuilding: 13101-bldg-1\n\x1e"
        log += "b" * 40 + "\x1f2026-04-01T10:00:00+00:00\x1fCy\x1fOther\x1fOther\n\nBuilding: 13101-bldg-10\n\x1e"       # another building: not it
        with patch.object(runtime, "git_output", lambda root, *args, timeout=60: log):
            found = self.screen.screen_history(number)
        self.assertEqual(found, {"ok": True, "history": [{"commit": "a" * 10, "when": "2026-05-01T10:00:00+00:00", "author": "Bob", "subject": "Fix storeys"}]})

    def test_the_parts_receive_the_commit_once_and_an_action_that_changes_the_state_drops_it(self):
        number, seen = self.world.post(self.world.ann, blob(4000)), []
        inner = screen.issue_screen.issue_receiving.report
        with patch.object(screen.issue_screen.issue_receiving, "report", lambda *a, **k: seen.append(1) or inner(*a, **k)), \
                patch.object(runtime, "git_output", lambda *a, **k: ""):
            self.screen.screen_content(number), self.screen.screen_views(number), self.screen.screen_history(number), self.screen.screen_content(number)
            head = commit_id(blob(4000))
            self.assertEqual((len(seen), list(self.screen._screen_kept)), (1, [(number, head)]))     # one store, by issue and commit: the report and the views are in the same entry
            self.assertIn("views", self.screen._screen_kept[(number, head)])
            with patch.object(screen.issue_screen, "act", lambda *a, kept=None, **k: screen.issue_screen.drop(kept, number) or {"text": "done", "note": None}):
                self.screen.screen_action(number, "return", {})
        self.assertEqual(self.screen._screen_kept, {})

    def test_the_store_of_what_was_received_is_read_and_written_under_one_lock_with_the_kits_calls(self):
        import threading
        flat = {"coords": [], "height": 10, "base": 0, "lod1top": None, "lod2": [], "tex": {}, "center": None}
        number, _shown = self.views_of(flat, {**flat, "height": 12})
        done = []
        with screen._SCREEN_LOCK:                                                       # a kit call of another request is at work
            reader = threading.Thread(target=lambda: done.append(self.screen.screen_model(number, "after", "T1", "G1")))
            reader.start()
            reader.join(0.3)
            self.assertEqual(done, [])                                                  # a read waits for it
        reader.join(5)
        self.assertEqual(len(done), 1)

    def test_a_proposal_on_no_list_any_more_is_answered_with_what_became_of_it_and_no_page(self):
        number = self.world.post(self.world.ann, blob(4000))
        self.world.ann.rest("PATCH", f"/repos/{REPO}/issues/{number}", {"state": "closed"})
        self.assertEqual(self.screen.screen_detail(number), {"ok": True, "fate": "closed", "text": f"Issue #{number} is closed: there is nothing to decide on it."})

    def views_of(self, before: dict, after: dict, images=()):
        """The screen's views (screen_views) for a proposal whose CityGML file holds `before` and `after` as the model of the building
        (the attribute editor's Repo is stood in for: it reads a model from the file's JSON)."""
        number = self.world.post(self.world.ann, blob(4000))

        class Repo:
            def __init__(self, root):
                self.root, self.bldg_dir = root, root / "city" / "bldg"
                self.raw = (root / "city" / "bldg" / "T1.gml").read_text()

            def tile_files(self):
                return {"T1": self.root / "city" / "bldg" / "T1.gml"}

            def building_json(self, tile, gid):
                return json.loads(self.raw)
        report = lambda _clone, got, _checks=None: report_of(head=got["head"], facts={"message": "m"}, images=[(path, 1, 1, None) for path in images],   # noqa: E731
                                                              pictures=[(path, b"AFTER") for path in images], base="b" * 40,
                                                              data=[("city/bldg/T1.gml", json.dumps(before).encode(), json.dumps(after).encode())])
        with patch.object(screen.issue_screen.issue_receiving, "report", report), patch.object(screen, "attr_editor_module", lambda: types.SimpleNamespace(Repo=Repo)), \
                patch.object(runtime, "git_output", lambda *a, **k: ""):
            return number, self.screen.screen_views(number)

    def test_the_views_compare_before_and_after_when_the_shape_or_an_image_changes_else_one_view_is_enough(self):
        flat = {"coords": [], "height": 10, "base": 0, "lod1top": None, "lod2": [], "tex": {}, "center": [35.68, 139.76]}
        number, shown = self.views_of(flat, {**flat, "height": 12})
        views = shown["views"]
        self.assertTrue(views["compare"])
        self.assertIn(f"from=%2Fapi%2Fscreen%2F{number}%2Fbefore", views["before"])
        self.assertIn("compare=after", views["after"])
        self.assertIn("tile=T1&bid=G1", views["after"])
        self.assertIn("q=35.68%2C139.76", shown["googleMapsEmbedUrl"])                               # the place comes from the model read for the views
        self.assertEqual(shown["googleEarthUrl"], "https://earth.google.com/web/@35.68,139.76,0a,300d,35y,0h,60t,0r")      # Google Earth Web, tilted, at the building
        _number, same = self.views_of(flat, {**flat, "name": "attribute only"})                      # an attribute proposal: the shape is the same
        self.assertEqual((same["views"]["compare"], same["views"]["before"]), (False, ""))
        self.assertTrue(same["views"]["after"])
        self.assertNotIn("compare=", same["views"]["after"])
        _number, textured = self.views_of(flat, dict(flat), images=["city/bldg/tex/a.jpg"])           # an image changed in place: the sides differ
        self.assertTrue(textured["views"]["compare"])

    def test_a_model_or_an_image_is_served_only_for_a_proposal_the_screen_showed_and_only_from_its_commit_and_its_parent(self):
        flat = {"coords": [], "height": 10, "base": 0, "lod1top": None, "lod2": [], "tex": {}, "center": None}
        number, _shown = self.views_of(flat, {**flat, "height": 12}, images=["city/bldg/tex/a.jpg"])
        self.assertEqual(self.screen.screen_model(number, "after", "T1", "G1")["height"], 12)
        self.assertEqual(self.screen.screen_model(number, "before", "T1", "G1")["height"], 10)
        for call in (lambda: self.screen.screen_model(number + 1, "after", "T1", "G1"), lambda: self.screen.screen_picture(number + 1, "after", "tex/a.jpg")):
            with self.assertRaises(FileNotFoundError):                                                  # nothing was shown for that issue
                call()
        with self.assertRaisesRegex(ValueError, "Invalid building"):
            self.screen.screen_model(number, "after", "T1", "G2")
        asked = []
        with patch.object(screen, "blob", lambda clone, name: asked.append((clone, name)) or b"PARENT"):
            self.assertEqual(self.screen.screen_picture(number, "after", "tex/a.jpg")[0], b"AFTER")     # what the commit brings
            self.assertEqual(self.screen.screen_picture(number, "before", "tex/a.jpg")[0], b"PARENT")   # the parent's, read from the clone's objects
            self.assertEqual(self.screen.screen_picture(number, "after", "tex/other.png")[0], b"PARENT")   # what the commit leaves as it was
        self.assertEqual(asked, [("the-intake-clone", f"{'b' * 40}:city/bldg/tex/a.jpg"), ("the-intake-clone", f"{'b' * 40}:city/bldg/tex/other.png")])
        for bad in ("../../secret.png", "/etc/passwd.png", "tex/a.gml", "tex/../../x.jpg"):
            with self.assertRaisesRegex(ValueError, "Only facade images"):
                self.screen.screen_picture(number, "after", bad)

    @staticmethod
    def gml(height, names, x="0", bid="B1"):
        generic = "".join(f'<gen:stringAttribute name="{name}"><gen:value>{value}</gen:value></gen:stringAttribute>' for name, value in names)
        return (f'<core:CityModel xmlns:core="http://www.opengis.net/citygml/2.0" xmlns:bldg="http://www.opengis.net/citygml/building/2.0" '
                f'xmlns:gen="http://www.opengis.net/citygml/generics/2.0" xmlns:gml="http://www.opengis.net/gml"><core:cityObjectMember>'
                f'<bldg:Building gml:id="{bid}">{generic}<bldg:measuredHeight uom="m">{height}</bldg:measuredHeight>'
                f'<bldg:lod0RoofEdge><gml:MultiSurface><gml:surfaceMember><gml:Polygon><gml:exterior><gml:LinearRing>'
                f'<gml:posList>{x} 0 0 1 0 0 1 1 0 {x} 0 0</gml:posList></gml:LinearRing></gml:exterior></gml:Polygon></gml:surfaceMember>'
                f'</gml:MultiSurface></bldg:lod0RoofEdge></bldg:Building></core:cityObjectMember></core:CityModel>').encode()

    def items_of(self, before: "bytes | None", after: "bytes | None") -> dict:
        """The item table (screen_items) of a proposal whose CityGML file is `before` in the parent and `after` in the commit."""
        number = self.world.post(self.world.ann, blob(4000))
        report = lambda _clone, got, _checks=None: report_of(head=got["head"], facts={"message": "m"}, texts=[("city/a.gml", [("the proposer's", "own words")])],   # noqa: E731
                                                              data=[("city/bldg/T1.gml", before, after), ("city/bldg/no.gml", b"<not xml", b"<still not")])
        with patch.object(screen.issue_screen.issue_receiving, "report", report), \
                patch.object(screen, "attr_editor_module", lambda: types.SimpleNamespace(ui_label=lambda tag: tag.upper())):
            return self.screen.screen_items(number)

    def test_the_item_table_compares_the_commits_own_buildings_by_name_where_an_element_has_one_and_the_shape_in_one_row(self):
        gml = self.gml
        found = self.items_of(gml("10", [("a", "1"), ("b", "2")]), gml("12.0", [("new", "0"), ("a", "1"), ("b", "3")]))
        self.assertEqual(found["head"], commit_id(blob(4000)))
        self.assertEqual(found["buildings"], [{"id": "B1", "shape": False, "rows": [                  # one inserted before the others moves nothing
            {"item": "MEASUREDHEIGHT", "was": "10", "now": "12.0"},
            {"item": "b / VALUE", "was": "2", "now": "3"},
            {"item": "new / VALUE", "was": "", "now": "0"}]}])
        self.assertEqual(self.items_of(gml("10", []), gml("10.0", [], x="0.5"))["buildings"], [{"id": "B1", "shape": True, "rows": []}])   # the shape: whether, no detail
        added = self.items_of(None, gml("9", [], bid="B2"))["buildings"]
        self.assertEqual(added, [{"id": "B2", "shape": True, "rows": [{"item": "MEASUREDHEIGHT", "was": "", "now": "9"}, {"item": "MEASUREDHEIGHT / (uom)", "was": "", "now": "m"}]}])
        renamed = self.items_of(gml("9", []), gml("9", [], bid="B3"))["buildings"]
        self.assertEqual(renamed, [{"id": "B3", "shape": False, "rows": [{"item": "gml:id", "was": "B1", "now": "B3"}]}])
        same = self.items_of(gml("9", []), gml("9", []))
        self.assertEqual((same["buildings"], same["more"]), ([], 0))                                   # nothing changed
        self.assertEqual(same["unread"], ["city/bldg/no.gml"])                                          # a file that is no CityGML is named, not passed by

    def test_a_name_with_a_slash_or_a_value_of_several_lines_is_shown_as_it_stands(self):
        found = self.items_of(self.gml("9", [("a/b", "x")]), self.gml("9", [("a/b", "x\ny")]))
        self.assertEqual(found["buildings"][0]["rows"], [{"item": "a/b / VALUE", "was": "x", "now": "x\ny"}])
        self.assertEqual(screen.item_name("/odd[@name=a\nb]/[x", str), "/odd[@name=a\nb]/[x")      # a path that cannot be read stands as it is

    def test_the_item_table_shows_the_first_buildings_and_says_how_many_more(self):
        member = lambda height, bid: b"<core:cityObjectMember>" + self.gml(height, [], bid=bid).split(b"<core:cityObjectMember>")[1].split(b"</core:CityModel>")[0]   # noqa: E731
        many = lambda height: self.gml(height, []).replace(b"</core:CityModel>", member(height, "B2") + member(height, "B3") + b"</core:CityModel>")   # noqa: E731
        with patch.object(screen, "ITEMS", 2):
            found = self.items_of(many("9"), many("10"))
        self.assertEqual(([b["id"] for b in found["buildings"]], found["more"]), (["B1", "B2"], 1))

    def test_an_item_is_named_by_its_tags_a_generic_attribute_by_its_own_name_a_repeated_one_by_its_number(self):
        label = {"buildingDetailAttribute": "Details", "totalFloorArea": "Floor area"}.get
        self.assertEqual(screen.item_name("/buildingDetailAttribute/BuildingDetailAttribute/totalFloorArea[1]", lambda tag: label(tag, tag)), "Details / Floor area (2)")
        self.assertEqual(screen.item_name("/stringAttribute[@name=a]b]/value/@uom", str), "a]b / value / (uom)")

    def test_an_action_runs_the_kits_function_with_the_accounts_credentials_alone_and_says_what_it_did(self):
        seen = {}
        before = dict(os.environ)
        store = self.home / "the-store"
        store.write_text("a line of the account's store\n", encoding="utf-8")

        def act(gh, repo, clone, number, action, **more):
            seen.update(repo=repo, clone=clone, number=number, action=action, more=more, env=dict(os.environ), net=git_client._prefix("r", True), local=git_client._prefix("r", False))
            return {"text": "your OK is written", "note": None, "outcome": "more" if action == "ok" else action}
        with patch.object(screen.issue_screen, "act", act), \
                patch.object(screen.accounts, "store_for", lambda _login: str(store)):
            done = self.screen.screen_action(5, "ok", {"reviewed": "c" * 40, "reason": "quality", "reasons": ["quality"]})
        self.assertEqual(done, {"ok": True, "text": "your OK is written", "note": None, "outcome": "more", "shown": "your OK is written"})     # a kit without codes: its English; the page words what comes next from `outcome`
        self.assertEqual((seen["repo"], seen["clone"], seen["number"], seen["action"]), (REPO, "the-intake-clone", 5, "ok"))
        self.assertEqual(seen["more"]["reviewed"], "c" * 40)
        self.assertEqual(seen["more"]["answers"], {})                                  # nothing was answered: what else the browser says is not read
        self.assertNotIn("reasons", seen["more"])
        self.assertEqual(seen["more"]["reviewers"]('{"proposal_reviewers": 2}'), 2)
        self.assertEqual(seen["env"], before)                                                    # during the call the process environment is as it was
        self.assertEqual(dict(os.environ), before)
        self.assertEqual(seen["net"][1:3], ["-c", "credential.helper="])                         # the network calls reset the computer's helpers first
        self.assertEqual(seen["local"][1:], ["-c", "credential.helper=", "-C", "r"])             # every other call reaches no stored credential
        self.assertTrue(any(word.startswith("credential.https://github.com.helper=store --file=") and "the-store" in word for word in seen["net"]))
        self.assertFalse(any("helper=store" in word for word in seen["local"]))
        with patch.object(screen.issue_screen, "act", act):
            self.screen.screen_action(5, "return", {"answers": {"target": "no", "rights": 7}})
        self.assertEqual(seen["more"]["answers"], {"target": "no", "rights": "7"})

        def refuse(*_args, **_more):
            raise ValueError("the commit is refused: a\x1b[2K")
        with patch.object(screen.issue_screen, "act", refuse), self.assertRaisesRegex(ValueError, r"the commit is refused: a\?\[2K"):
            self.screen.screen_action(5, "ok", {})
        coded = screen.issue_screen.Refused("is-closed", "issue #{number} is closed", number=5)
        with patch.object(screen.issue_screen, "act", lambda *_a, **_k: (_ for _ in ()).throw(coded)), \
                patch.object(screen, "tr", lambda key, default=None, clone=None, **values: f"{key} {values}"), self.assertRaisesRegex(ValueError, r"^screen\.said_is_closed \{'number': '5'\}$"):
            self.screen.screen_action(5, "ok", {})                                                # a coded refusal: the catalog's sentence, not the kit's English
        said = [{"code": "returned", "values": {"number": 5}, "text": "issue #5 returned"}, {"code": "branch-stays", "values": {"branch": "b", "why": "x"}, "text": "note"}]
        with patch.object(screen.issue_screen, "act", lambda *_a, **_k: {"text": "issue #5 returned", "note": "note", "outcome": "return", "said": said}), \
                patch.object(screen, "tr", lambda key, default=None, **values: key):
            self.assertEqual(self.screen.screen_action(5, "return", {})["shown"], "screen.said_returned screen.said_branch_stays")
        self.assertEqual(screen.worded([{"code": "from-a-newer-kit", "values": {}, "text": "a sentence\x1b"}]), "a sentence?")      # an unknown code: the kit's English
        for outcome in ("published", "more"):                                                    # what the kit says of the OK, as it is
            with patch.object(screen.issue_screen, "act", lambda *_a, **_k: {"text": "published", "note": None, "outcome": outcome}):
                self.assertEqual(self.screen.screen_action(5, "ok", {})["outcome"], outcome)
        with patch.object(screen.issue_screen, "act", act):
            self.assertEqual(self.screen.screen_action(5, "close", {})["outcome"], "close")

    def test_an_ok_from_the_screen_refuses_what_the_local_checks_refuse_as_the_command_line_does(self):
        number = self.world.post(self.world.ann, blob(4000))
        head = commit_id(blob(4000))
        self.screen.screen_content(number)                                                  # an OK is for what was shown
        self.world.checks = lambda *_given: [("CityGML format", True, ["a.gml: not well-formed"])]
        handed = []
        self.assertIs(screen.intake.checks.__module__, "intake")             # the command line's own adapter: one owner

        def checks(*given):
            handed.append(given)
            return self.world.checks(*given)
        with patch.object(screen.issue_screen.issue_receiving, "received", self.world.received), patch.object(screen.intake, "checks", checks):
            with self.assertRaises(ValueError) as refused:
                self.screen.screen_action(number, "ok", {"reviewed": head, "answers": {name: "yes" for name in ("personal-data", "rights", "target", "quality")}})
        self.assertEqual(refused.exception.args[0].splitlines()[1], "  CityGML format | a.gml: not well-formed")      # the findings, as the command line prints them
        self.assertEqual(handed[0][3], head)           # (repo, tree, base, head, title, text)
        with self.assertRaisesRegex(ValueError, "needs yes for every point"):            # the server does not trust the browser: no answers, no OK
            self.screen.screen_action(number, "ok", {"reviewed": head})
        with self.assertRaisesRegex(ValueError, "answer at least one point with no"):
            self.screen.screen_action(number, "return", {"answers": {"target": "yes"}})
        self.assertFalse([c for c in self.world.said(number) if "OK" in c["body"]])           # no OK was written
        with self.assertRaisesRegex(ValueError, "whose content was not shown here"):                      # not a look at another commit's content
            self.screen.screen_action(number, "ok", {"reviewed": "f" * 40, "answers": {name: "yes" for name in ("personal-data", "rights", "target", "quality")}})

    def test_the_intake_has_its_own_bare_clone_made_once_with_the_accounts_credentials(self):
        self.patches[-1].stop()
        calls = []

        def git(root, *args, **how):
            calls.append((root, args, how))
            (runtime.home() / ".citygml" / "intake" / REPO.replace("/", "__")).mkdir(parents=True, exist_ok=True)
            (runtime.home() / ".citygml" / "intake" / REPO.replace("/", "__") / "HEAD").write_text("ref: refs/heads/main\n")
            return types.SimpleNamespace(returncode=0, stderr="")
        with patch.object(runtime, "git", git):
            first = self.screen._intake_clone(REPO)
            self.assertEqual(self.screen._intake_clone(REPO), first)
        self.assertEqual(len(calls), 1)                                                         # made once
        root, args, how = calls[0]
        self.assertTrue(first.endswith(REPO.replace("/", "__")) and root is None and how["net"] is True)
        self.assertEqual(args[:3], ("clone", "--bare", "--no-tags"))
        self.assertNotIn(str(self.home / "Documents"), first)                                    # never the person's own copy of the data
        if os.name != "nt":                                                                      # the person's alone
            for folder in (runtime.home() / ".citygml", runtime.home() / ".citygml" / "intake"):
                self.assertEqual(stat.S_IMODE(os.stat(folder).st_mode), 0o700)
        self.patches[-1].start()


if __name__ == "__main__":
    unittest.main()
