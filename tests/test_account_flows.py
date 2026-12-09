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
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from tests.machine import require
from tests.support import SAMPLE_CITY, TempHome, github, serve, accounts, fresh_hub, load_app, make_clone, runtime

hub = load_app("hub_flows", "tools/hub/app.py")


class TestAccountFlows(unittest.TestCase):
    def setUp(self):
        require("git")
        # account store, settings and the clone all live under a temporary HOME
        self._home = TempHome(city=SAMPLE_CITY)
        self.home = self._home.__enter__()
        self.acc = accounts
        self.gh = github()
        self._patches = [
            serve(self.gh),
            patch.object(accounts, "machine_token", lambda run=None: "tok-m"),
            patch.object(hub.session, "oauth_client_id", lambda: "cid"),
        ]
        for p in self._patches:
            p.start()
        fresh_hub(hub)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), hub.Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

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

    def make_clone(self, origin=f"https://github.com/{SAMPLE_CITY}.git"):
        return make_clone(self.home / "clone", SAMPLE_CITY, origin=origin)

    def activate(self, root):
        hub.SESSION.start(root, SAMPLE_CITY, sync=False)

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
        hub.SESSION.start(None, SAMPLE_CITY)
        page = self.get("/", raw=True)
        self.assertIn(f"https://github.com/{SAMPLE_CITY}", page)
        self.assertNotIn("sample-munich-station", page)

    # -- setup mode: choice, import --
    def test_setup_mode_choice_then_import_from_the_city(self):
        hub.SESSION.start(None, SAMPLE_CITY)
        page = self.get("/", raw=True)
        self.assertIn('"MODE": "setup"', page)
        st = self.get("/api/setup/status")
        self.assertEqual((st["mode"], st["chosen"], st["login"]), ("setup", False, None))
        # this computer's CLI sign-in, on request only
        code, r = self.post("/api/auth/machine")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["status"]["login"], "mach")
        self.assertEqual(self.acc.city_login("4dcitygml/sample-city"), "mach")
        self.assertNotIn("fork", r["status"])            # v3: no copy on GitHub, no step for one
        self.assertTrue(r["status"]["access"])
        self.assertNotEqual(self.post("/api/setup/fork")[0], 200)   # the endpoint is gone
        started = []
        with patch.object(hub.SESSION.setup, "start", lambda url, dest: started.append(url)):
            code, r = self.post("/api/setup/clone", {})
        self.assertTrue(r["ok"], r)
        self.assertEqual(started, [f"https://github.com/{SAMPLE_CITY}.git"])   # cloned from the city itself
        self.assertFalse([c for c in self.gh.calls if c[0] != "GET"], self.gh.calls)   # nothing created on GitHub

    def test_open_again_after_an_open_error_opens_the_same_folder_and_starts_no_import(self):
        hub.SESSION.start(None, SAMPLE_CITY)
        session, real_open = hub.SESSION, hub.SESSION.open_clone
        session.setup.done, session.setup.dest = True, str(self.make_clone())
        cause, started = [RuntimeError("the city data is not readable")], []

        def opening(dest, sync=False):
            if cause:
                raise cause[0]
            return real_open(dest, sync=False)

        with patch.object(session, "open_clone", opening), \
                patch.object(session.setup, "start", lambda url, dest: started.append(url)):
            failed = self.get("/api/setup/status")
            cause.clear()                                   # what kept the folder from opening is gone
            waiting = self.get("/api/setup/status")         # a poll alone does not try again
            code, answer = self.post("/api/setup/open")
            opened = self.get("/api/setup/status")
        self.assertEqual((failed["active"], failed["clone"]["done"], failed["clone"]["error"]),
                         (False, True, "RuntimeError: the city data is not readable"), "the open error is not on the last step")
        self.assertEqual((waiting["active"], waiting["clone"]["error"]), (False, failed["clone"]["error"]),
                         "a status poll opened the folder again without the button")
        self.assertEqual((code, answer.get("ok")), (200, True), answer)
        self.assertEqual((opened["active"], opened["clone"]["error"], opened["clone"]["dest"]),
                         (True, None, session.setup.dest), "open again did not end on the done screen for the same folder")
        self.assertEqual(started, [], "open again started an import")

    def test_the_import_waits_for_an_account(self):
        hub.SESSION.start(None, SAMPLE_CITY)
        started = []
        with patch.object(hub.SESSION.setup, "start", lambda url, dest: started.append(url)):
            code, r = self.post("/api/setup/clone", {})
        self.assertEqual((code, r.get("error"), started), (400, "Connect to GitHub first", []))

    def test_unknown_and_revoked_choices_are_explained(self):
        hub.SESSION.start(None, SAMPLE_CITY)
        code, r = self.post("/api/auth/use", {"login": "nobody"})
        self.assertFalse(r["ok"])
        self.assertIn("Choose one of the options", r["error"])
        self.acc.save_account("ghost", "dead-token", 9)
        code, r = self.post("/api/auth/use", {"login": "ghost"})
        self.assertFalse(r["ok"])
        self.assertIn("revoked", r["error"])
        self.assertEqual(self.acc.list_accounts(), [])
        self.gh.down = True
        self.acc.save_account("alice", "tok-a", 1)
        code, r = self.post("/api/auth/use", {"login": "alice"})
        self.assertFalse(r["ok"])
        self.assertIn("press the same choice again", r["error"])
        self.assertEqual(self.acc.token_for("alice"), "tok-a")   # kept
        self.assertEqual(code, 200)                               # never a 500 offline
        self.gh.down = False
        self.post("/api/auth/use", {"login": "alice"})
        self.gh.down = True
        hub.SESSION.access.clear()
        st = self.get("/api/setup/status")                        # bound, but GitHub cannot be asked
        self.assertEqual((st["chosen"], st["bound"], st["access"]), (True, "alice", None))

    # -- account mode: an existing clone without a recorded account --
    def test_account_mode_choice_reaches_the_dashboard_and_origin_stays_the_city(self):
        # a clone of v2: origin is the person's fork; the hub makes it the city when it opens the clone
        root = self.make_clone(origin="https://github.com/olduser/sample-city.git")
        self.acc.save_account("alice", "tok-a", 1)
        self.activate(root)
        self.assertEqual(hub.SESSION.hub.nwo(), SAMPLE_CITY)
        self.assertIn('"MODE": "account"', self.get("/", raw=True))
        self.assertEqual(self.get("/api/status")["account"], None)
        code, r = self.post("/api/auth/use", {"login": "alice"})
        self.assertTrue(r["ok"], r)
        # the dashboard is served at once, identity is local
        self.assertIn("<header>", self.get("/", raw=True))
        status = self.get("/api/status")
        self.assertEqual((status["account"], status["gitUser"], status["gitEmail"], status["nwo"]),
                         ("alice", "alice", "1+alice@users.noreply.github.com", SAMPLE_CITY))
        # switch to bob: the dashboard again, origin does not follow the account
        code, r = self.post("/api/auth/disconnect")
        self.assertIn('"MODE": "account"', self.get("/", raw=True))
        self.acc.save_account("bob", "tok-b", 2)
        code, r = self.post("/api/auth/use", {"login": "bob"})
        self.assertTrue(r["ok"], r)
        self.assertIn("<header>", self.get("/", raw=True))
        self.assertEqual(hub.SESSION.hub.nwo(), SAMPLE_CITY)
        self.assertEqual(self.get("/api/status")["gitEmail"], "2+bob@users.noreply.github.com")
        self.assertFalse([c for c in self.gh.calls if c[0] != "GET"], self.gh.calls)

    def test_settings_and_forget(self):
        root = self.make_clone()
        self.acc.save_account("alice", "tok-a", 1)
        self.acc.bind_city_login("4dcitygml/sample-city", "alice")
        self.activate(root)
        self.assertEqual(hub.SESSION.login, "alice")         # recorded account adopted at start
        s = self.get("/api/settings")
        self.assertEqual((s["login"], Path(s["clone"]).resolve()), ("alice", root.resolve()))
        self.assertNotIn("fork", s)
        self.assertEqual(s["identity"]["email"], "1+alice@users.noreply.github.com")
        self.assertIn("Removing the tools", self.get("/settings.html", raw=True))
        self.gh.down = True
        hub.SESSION.account.forget_user()
        s = self.get("/api/settings")                          # cannot be confirmed: no error, account kept
        self.assertEqual((s["chosen"], s["login"]), (True, None))
        self.gh.down = False
        code, r = self.post("/api/settings/forget")
        cfg = runtime.read_config()
        self.assertIn("4dcitygml/sample-city", cfg.get("cities", {}))      # the folder's registration stays (and with it the copies)
        self.assertIsNotNone(runtime.last_clone())
        self.assertFalse(runtime.read_config()["cities"]["4dcitygml/sample-city"].get("login"))     # the account choice is forgotten
        self.assertIn('"MODE": "account"', self.get("/", raw=True))                  # the next start asks for an account

    def test_revoked_token_while_running_unbinds_and_explains(self):
        root = self.make_clone()
        self.acc.save_account("alice", "tok-a", 1)
        self.acc.bind_city_login("4dcitygml/sample-city", "alice")
        self.activate(root)
        del self.gh.users["tok-a"]                          # revoked on GitHub
        st = self.get("/api/status")
        self.assertIsNone(st["github"]["login"])
        self.assertIn("no longer accepts", st["github"]["error"])
        self.assertEqual(self.acc.list_accounts(), [])
        self.assertIn('"MODE": "account"', self.get("/", raw=True))

    def test_delete_account_from_settings(self):
        self.acc.save_account("alice", "tok-a", 1)
        self.acc.save_account("bob", "tok-b", 2)
        hub.SESSION.start(None, SAMPLE_CITY)
        self.post("/api/auth/use", {"login": "alice"})
        code, r = self.post("/api/accounts/delete", {"login": "bob"})
        self.assertEqual([a["login"] for a in self.acc.list_accounts()], ["alice"])
        code, r = self.post("/api/accounts/delete", {"login": "alice"})   # the bound one: unbinds too
        self.assertEqual(self.acc.list_accounts(), [])
        self.assertFalse(self.get("/api/setup/status")["chosen"])

    # -- B01: what GitHub said about reaching a city answers for one account and one city --
    def test_another_city_is_asked_for_its_own_access(self):
        self.acc.save_account("alice", "tok-a", 1)
        hub.SESSION.start(None, SAMPLE_CITY)
        self.post("/api/auth/use", {"login": "alice"})
        self.assertTrue(hub.SESSION.upstream_ok())
        hub.SESSION.city = "4dcitygml/sample-munich-station"
        self.acc.bind_city_login(hub.SESSION.city, "alice")
        self.gh.calls.clear()
        self.assertFalse(hub.SESSION.upstream_ok())                    # FakeGitHub knows no Munich
        self.assertIn(("GET", "/repos/4dcitygml/sample-munich-station"), self.gh.calls)


if __name__ == "__main__":
    unittest.main()
