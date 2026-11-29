# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""End-to-end account flows against a real hub HTTP server (hub-v1.2.1).

The hub is started in-process on a free port with GitHub stubbed out, and the
requests a browser would make are replayed: hand-over screen → account choice →
import from the city → dashboard; account switch; disconnect; revoked token; forget.
Files go to a temporary HOME-like directory only.
"""
from __future__ import annotations

import json
import shutil
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from tests.support import TOKYO, FakeGitHub, TempHome, accounts, fresh_hub, load_app, make_clone, runtime

hub = load_app("hub_flows", "tools/hub/app.py")


@unittest.skipUnless(shutil.which("git"), "git is required")
class TestAccountFlows(unittest.TestCase):
    def setUp(self):
        # account store, settings and the clone all live under a temporary HOME
        self._home = TempHome(city=TOKYO)
        self.home = self._home.__enter__()
        self.acc = accounts
        self.gh = FakeGitHub()
        self._patches = [
            self.gh.install(),
            patch.object(accounts, "machine_token", lambda run=None: "tok-m"),
            patch.object(hub.session, "oauth_client_id", lambda: "cid"),
        ]
        for p in self._patches:
            p.start()
        fresh_hub(hub)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), hub.Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        for p in reversed(self._patches):
            p.stop()
        fresh_hub(hub)
        self._home.__exit__(None, None, None)

    # -- helpers --
    def get(self, path, raw=False):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}", timeout=10) as r:
            data = r.read()
        return data.decode("utf-8") if raw else json.loads(data)

    def post(self, path, body=None):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=json.dumps(body or {}).encode(),
                                     headers={"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{self.port}"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def make_clone(self, origin=f"https://github.com/{TOKYO}.git"):
        return make_clone(self.home / "clone", TOKYO, origin=origin)

    def activate(self, root):
        hub.SESSION.start(root, TOKYO, sync=False)

    def test_the_screens_3d_view_reads_a_side_of_a_proposal_by_any_tile_code(self):
        # D-3a2: the route took mesh codes only (\d{8,9}); Munich's tile 690_5335_1 got a 404. Now a side of a proposal
        # the screen showed is asked for with its tile code, and the hub's screen answers only for that proposal.
        self.activate(self.make_clone())
        seen = []
        with patch.object(hub.Hub, "screen_model", lambda hub_, number, side, tile, gid: seen.append((number, side, tile, gid)) or {"ok": 1}):
            self.assertEqual(self.get("/api/screen/5/before/api/building/690_5335_1/DEBY_LOD2_1")["building"], {"ok": 1})
        self.assertEqual(seen, [(5, "before", "690_5335_1", "DEBY_LOD2_1")])

    def test_the_screens_parts_are_routes_of_their_own(self):
        self.activate(self.make_clone())
        parts = {part: (lambda name: lambda hub_, number: {"ok": True, "part": name, "number": number})(part) for part in ("detail", "content", "views", "history")}
        with patch.object(hub.Hub, "screen_detail", parts["detail"]), patch.object(hub.Hub, "screen_content", parts["content"]), \
                patch.object(hub.Hub, "screen_views", parts["views"]), patch.object(hub.Hub, "screen_history", parts["history"]):
            self.assertEqual([self.get(path)["part"] for path in ("/api/screen/5", "/api/screen/5/content", "/api/screen/5/views", "/api/screen/5/history")],
                             ["detail", "content", "views", "history"])
            self.assertEqual(self.get("/api/screen/5/views")["number"], 5)

    def test_the_setup_page_names_the_requested_city(self):
        # D-3a5 / D-3c2: "cannot reach {url}" always named the practice city (Munich), whatever
        # city the setup was started for
        hub.SESSION.start(None, TOKYO)
        page = self.get("/", raw=True)
        self.assertIn(f"https://github.com/{TOKYO}", page)
        self.assertNotIn("sample-munich-station", page)

    # -- setup mode: hand-over, choice, import --
    def test_setup_mode_hand_over_then_choice_then_import_from_the_city(self):
        runtime.legacy_credentials_path().write_text(accounts.store_line("y"))
        hub.SESSION.start(None, TOKYO)
        page = self.get("/", raw=True)
        self.assertIn('"MODE": "setup"', page)
        st = self.get("/api/setup/status")
        self.assertEqual((st["mode"], st["chosen"], st["login"]), ("setup", False, None))
        self.assertTrue(st["legacy"]["plainStore"])
        code, r = self.post("/api/auth/legacy", {"remove": True})
        self.assertEqual(r["removed"], ["plainStore"])
        self.assertTrue(r["status"]["legacyReviewed"])
        # this computer's CLI sign-in, on request only
        code, r = self.post("/api/auth/machine")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["status"]["login"], "mach")
        self.assertEqual(self.acc.city_login("4dcitygml/sample-tokyo-station"), "mach")
        self.assertNotIn("fork", r["status"])            # v3: no copy on GitHub, no step for one
        self.assertTrue(r["status"]["access"])
        self.assertNotEqual(self.post("/api/setup/fork")[0], 200)   # the endpoint is gone
        started = []
        with patch.object(hub.SESSION.setup, "start", lambda url, dest: started.append(url)):
            code, r = self.post("/api/setup/clone", {})
        self.assertTrue(r["ok"], r)
        self.assertEqual(started, [f"https://github.com/{TOKYO}.git"])   # cloned from the city itself
        self.assertFalse([c for c in self.gh.calls if c[0] != "GET"], self.gh.calls)   # nothing created on GitHub

    def test_the_import_waits_for_an_account(self):
        hub.SESSION.start(None, TOKYO)
        started = []
        with patch.object(hub.SESSION.setup, "start", lambda url, dest: started.append(url)):
            code, r = self.post("/api/setup/clone", {})
        self.assertEqual((code, r.get("error"), started), (400, "Connect to GitHub first", []))

    def test_unknown_and_revoked_choices_are_explained(self):
        hub.SESSION.start(None, TOKYO)
        code, r = self.post("/api/auth/use", {"login": "nobody"})
        self.assertFalse(r["ok"])
        self.assertIn("Choose one of the options", r["error"])
        self.acc.save_account("ghost", "dead-token", 9)
        code, r = self.post("/api/auth/use", {"login": "ghost"})
        self.assertFalse(r["ok"])
        self.assertIn("revoked", r["error"])
        self.assertEqual(self.acc.list_accounts(), [])
        self.gh.offline = True
        self.acc.save_account("alice", "tok-a", 1)
        code, r = self.post("/api/auth/use", {"login": "alice"})
        self.assertFalse(r["ok"])
        self.assertIn("press the same choice again", r["error"])
        self.assertEqual(self.acc.token_for("alice"), "tok-a")   # kept
        self.assertEqual(code, 200)                               # never a 500 offline
        self.gh.offline = False
        self.post("/api/auth/use", {"login": "alice"})
        self.gh.offline = True
        hub.SESSION.access.clear()
        st = self.get("/api/setup/status")                        # bound, but GitHub cannot be asked
        self.assertEqual((st["chosen"], st["bound"], st["access"]), (True, "alice", None))

    # -- account mode: an existing clone without a recorded account --
    def test_account_mode_choice_reaches_the_dashboard_and_origin_stays_the_city(self):
        # a clone of v2: origin is the person's fork; the hub makes it the city when it opens the clone
        root = self.make_clone(origin="https://github.com/olduser/sample-tokyo-station.git")
        self.acc.save_account("alice", "tok-a", 1)
        self.activate(root)
        self.assertEqual(hub.SESSION.hub.nwo(), TOKYO)
        self.assertIn('"MODE": "account"', self.get("/", raw=True))
        self.assertEqual(self.get("/api/status")["account"], None)
        code, r = self.post("/api/auth/use", {"login": "alice"})
        self.assertTrue(r["ok"], r)
        # the dashboard is served at once, identity is local
        self.assertIn("<header>", self.get("/", raw=True))
        status = self.get("/api/status")
        self.assertEqual((status["account"], status["gitUser"], status["gitEmail"], status["nwo"]),
                         ("alice", "alice", "1+alice@users.noreply.github.com", TOKYO))
        # switch to bob: the dashboard again, origin does not follow the account
        code, r = self.post("/api/auth/disconnect")
        self.assertIn('"MODE": "account"', self.get("/", raw=True))
        self.acc.save_account("bob", "tok-b", 2)
        code, r = self.post("/api/auth/use", {"login": "bob"})
        self.assertTrue(r["ok"], r)
        self.assertIn("<header>", self.get("/", raw=True))
        self.assertEqual(hub.SESSION.hub.nwo(), TOKYO)
        self.assertEqual(self.get("/api/status")["gitEmail"], "2+bob@users.noreply.github.com")
        self.assertFalse([c for c in self.gh.calls if c[0] != "GET"], self.gh.calls)

    def test_settings_and_forget(self):
        root = self.make_clone()
        self.acc.save_account("alice", "tok-a", 1)
        self.acc.bind_city_login("4dcitygml/sample-tokyo-station", "alice")
        runtime.save_config({"repo": str(root)})   # a hub-v1.3 settings file
        runtime.migrate_config()                    # as the hub does at start (S18)
        self.activate(root)
        self.assertEqual(hub.SESSION.login, "alice")         # recorded account adopted at start
        s = self.get("/api/settings")
        self.assertEqual((s["login"], Path(s["clone"]).resolve()), ("alice", root.resolve()))
        self.assertNotIn("fork", s)
        self.assertEqual(s["identity"]["email"], "1+alice@users.noreply.github.com")
        self.assertIn("Removing the tools", self.get("/settings.html", raw=True))
        self.gh.offline = True
        hub.SESSION.account.forget_user()
        s = self.get("/api/settings")                          # cannot be confirmed: no error, account kept
        self.assertEqual((s["chosen"], s["login"]), (True, None))
        self.gh.offline = False
        code, r = self.post("/api/settings/forget")
        cfg = runtime.read_config()
        self.assertIn("4dcitygml/sample-tokyo-station", cfg.get("cities", {}))      # the folder's registration stays (and with it the copies)
        self.assertIsNotNone(runtime.last_clone())
        self.assertFalse(runtime.read_config()["cities"]["4dcitygml/sample-tokyo-station"].get("login"))     # the account choice is forgotten
        self.assertIn('"MODE": "account"', self.get("/", raw=True))                  # the next start asks for an account

    def test_revoked_token_while_running_unbinds_and_explains(self):
        root = self.make_clone()
        self.acc.save_account("alice", "tok-a", 1)
        self.acc.bind_city_login("4dcitygml/sample-tokyo-station", "alice")
        self.activate(root)
        del self.gh.tokens["tok-a"]                          # revoked on GitHub
        st = self.get("/api/status")
        self.assertIsNone(st["github"]["login"])
        self.assertIn("no longer accepts", st["github"]["error"])
        self.assertEqual(self.acc.list_accounts(), [])
        self.assertIn('"MODE": "account"', self.get("/", raw=True))

    def test_delete_account_from_settings(self):
        self.acc.save_account("alice", "tok-a", 1)
        self.acc.save_account("bob", "tok-b", 2)
        hub.SESSION.start(None, TOKYO)
        self.post("/api/auth/use", {"login": "alice"})
        code, r = self.post("/api/accounts/delete", {"login": "bob"})
        self.assertEqual([a["login"] for a in self.acc.list_accounts()], ["alice"])
        code, r = self.post("/api/accounts/delete", {"login": "alice"})   # the bound one: unbinds too
        self.assertEqual(self.acc.list_accounts(), [])
        self.assertFalse(self.get("/api/setup/status")["chosen"])

    # -- B01: what GitHub said about reaching a city answers for one account and one city --
    def test_another_city_is_asked_for_its_own_access(self):
        self.acc.save_account("alice", "tok-a", 1)
        hub.SESSION.start(None, TOKYO)
        self.post("/api/auth/use", {"login": "alice"})
        self.assertTrue(hub.SESSION.upstream_ok())
        hub.SESSION.city = "4dcitygml/sample-munich-station"
        self.acc.bind_city_login(hub.SESSION.city, "alice")
        self.gh.calls.clear()
        self.assertFalse(hub.SESSION.upstream_ok())                    # FakeGitHub knows no Munich
        self.assertIn(("GET", "/repos/4dcitygml/sample-munich-station"), self.gh.calls)


if __name__ == "__main__":
    unittest.main()
