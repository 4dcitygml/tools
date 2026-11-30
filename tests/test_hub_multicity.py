#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""hub-v1.2.0: one clone per city, the start script's city only selects the clone,
the clone's own 4dcitygml.json defines the city; ports step aside; a running hub is
reused."""
from __future__ import annotations

import importlib.util
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from tests.support import make_clone, TempHome, runtime

REPO_ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("hub_multicity_app", REPO_ROOT / "tools" / "hub" / "app.py")
hub = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hub)

TOKYO = "4dcitygml/sample-tokyo-station"
MUNICH = "4dcitygml/sample-munich-station"


class _ConfigSandbox(unittest.TestCase):
    def setUp(self):
        self._home = TempHome()
        self.tmp = self._home.__enter__()

    def tearDown(self):
        self._home.__exit__(None, None, None)


class TestConfigPerCity(_ConfigSandbox):
    def test_city_key_normalizes_every_form(self):
        for form in (TOKYO, "https://github.com/" + TOKYO, "git@github.com:" + TOKYO + ".git", TOKYO.upper()):
            self.assertEqual(runtime.city_key(form), TOKYO)
        self.assertIsNone(runtime.city_key("/Users/someone/clone"))
        self.assertIsNone(runtime.city_key(""))

    def test_save_config_merges_instead_of_overwriting(self):
        runtime.save_config({"lang": "ja"})
        runtime.save_config({"repo": "/x"})
        self.assertEqual(runtime.read_config(), {"lang": "ja", "repo": "/x"})

    def test_remember_and_find_clone_per_city(self):
        tokyo = make_clone(self.tmp / "tokyo", TOKYO)
        munich = make_clone(self.tmp / "munich", MUNICH)
        runtime.remember_clone(TOKYO, tokyo)
        runtime.remember_clone(MUNICH, munich)
        cfg = runtime.read_config()
        self.assertNotIn("repo", cfg)                                 # no single slot any more (S18)
        self.assertEqual(runtime.last_clone(), munich)                # last used, from the city entries
        self.assertEqual(set(cfg["cities"]), {TOKYO, MUNICH})
        self.assertEqual(runtime.saved_clone_for(TOKYO), tokyo)
        self.assertEqual(runtime.saved_clone_for(MUNICH), munich)

    def test_another_citys_clone_is_never_adopted(self):
        tokyo = make_clone(self.tmp / "tokyo", TOKYO)
        runtime.save_config({"repo": str(tokyo)})                          # legacy single slot, tokyo
        self.assertIsNone(runtime.saved_clone_for(MUNICH))                 # munich must go to setup, not reuse tokyo
        runtime.save_config({"cities": {MUNICH: {"repo": str(tokyo)}}})    # even a wrong per-city entry is verified
        self.assertIsNone(runtime.saved_clone_for(MUNICH))

    def test_a_hub_v1_3_settings_file_is_migrated_once(self):
        # S18 (maintainer, 2026-09-30): one migration at start instead of fallbacks in every reader
        tokyo = make_clone(self.tmp / "tokyo", TOKYO)
        munich = make_clone(self.tmp / "munich", MUNICH)
        v13 = {"repo": str(tokyo), "lang": "de", "legacyReviewed": "2026-09-01",
               "cities": {"4DCityGML/Sample-Tokyo-Station": {"login": "alice"},             # other spelling
                          MUNICH: {"repo": str(munich), "login": "bob", "last_used": "2026-09-02T10:00:00+0000"},
                          "someone/forgotten-city": {"repo": str(self.tmp / "gone")}}}
        runtime.save_config(v13)
        self.assertTrue(runtime.migrate_config())
        cfg = runtime.read_config()
        self.assertEqual(cfg["version"], runtime.CONFIG_VERSION)
        self.assertNotIn("repo", cfg)
        self.assertEqual(cfg["cities"][TOKYO]["repo"], str(tokyo))          # the single slot, into its city
        self.assertEqual(cfg["cities"][TOKYO]["login"], "alice")            # merged with the other spelling
        self.assertEqual(cfg["cities"][MUNICH]["login"], "bob")
        self.assertIn("someone/forgotten-city", cfg["cities"])              # kept: its clone may come back
        self.assertEqual((cfg["lang"], cfg["legacyReviewed"]), ("de", "2026-09-01"))   # nothing else dropped
        backup = runtime.config_path().with_name(runtime.config_path().name + ".v1.bak")
        self.assertEqual(json.loads(backup.read_text(encoding="utf-8"))["repo"], str(tokyo))
        self.assertEqual(runtime.saved_clone_for(TOKYO), tokyo)
        self.assertFalse(runtime.migrate_config())                           # once
        self.assertFalse(runtime.migrate_config.__doc__ is None)

    def test_a_settings_file_first_written_by_this_version_is_never_migrated(self):
        self.assertFalse(runtime.migrate_config())                            # the first start: no file yet
        runtime.save_config({"lang": "ja"})                                   # a write of this version
        self.assertFalse(runtime.migrate_config())                            # the next start
        self.assertEqual(runtime.read_config(), {"version": runtime.CONFIG_VERSION, "lang": "ja"})
        self.assertFalse(runtime.config_path().with_name(runtime.config_path().name + ".v1.bak").exists())

    def test_one_writer_of_a_city_entry(self):
        # 3c-1: the cities[] entry was written in four places (remember_clone, the binding, the
        # forget route, the migration); runtime.city_entry writes it, merged, never replaced
        runtime.city_entry(TOKYO, repo="/x", custom="kept")
        runtime.city_entry(TOKYO.upper(), login="alice")
        self.assertEqual(runtime.read_config()["cities"][TOKYO.lower()], {"repo": "/x", "custom": "kept", "login": "alice"})
        self.assertEqual(runtime.city_entry(TOKYO, login=None), {"repo": "/x", "custom": "kept"})
        runtime.city_entry(TOKYO, forget=True)
        self.assertNotIn(TOKYO.lower(), runtime.read_config()["cities"])
        import re
        for rel in ("tools/hub/app.py", "tools/hub/city_screen.py", "tools/hub/session.py", "tools/accounts.py", "tools/attr_editor/app.py", "tools/tex_editor/app.py"):
            src = (REPO_ROOT / rel).read_text(encoding="utf-8")
            self.assertEqual(re.findall(r'cities\[[^\]]+\] = |cities\.pop\(', src), [], rel)

    def test_clone_city_reads_the_clone_not_the_environment(self):
        tokyo = make_clone(self.tmp / "tokyo", TOKYO)
        os.environ["CITYGML_UPSTREAM"] = MUNICH
        self.assertEqual(runtime.clone_city(tokyo), TOKYO)
        self.assertEqual(runtime.requested_city(), MUNICH)
        # The sync target is the clone's own city, whatever the start script asked for (V1, F7).
        self.assertEqual(runtime.upstream_url(tokyo), "https://github.com/" + TOKYO)

    def test_default_dest_is_named_after_the_city(self):
        session = hub.Session()                                    # HOME is the empty temp folder
        session.city = MUNICH
        self.assertTrue(session.default_dest().endswith("CityGML Data (sample-munich-station)"))
        session.city = None
        self.assertTrue(session.default_dest().endswith("CityGML Data"))


class TestPortsAndReuse(unittest.TestCase):
    def setUp(self):
        self._home = TempHome()
        self.tmp = self._home.__enter__()

    def tearDown(self):
        self._home.__exit__(None, None, None)

    def test_free_port_steps_past_a_listener(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            s.listen(1)
            busy = s.getsockname()[1]
            self.assertEqual(runtime.free_port(busy), busy + 2)

    def test_running_hub_for_matches_only_the_same_clone(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            class H(BaseHTTPRequestHandler):
                def do_GET(self):
                    body = json.dumps({"ok": True, "repo": str(root), "hubTag": "hub-v1.0.2"}).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

                def log_message(self, *a):
                    pass

            srv = HTTPServer(("127.0.0.1", 0), H)
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                self.assertEqual(hub.running_hub_for(root, port, tries=1), (f"http://localhost:{port}/", "hub-v1.0.2"))
                self.assertIsNone(hub.running_hub_for(root / "other", port, tries=1))
            finally:
                srv.shutdown()


class TestStartupSelectsTheRightClone(_ConfigSandbox):
    """End to end: a Munich start with only a Tokyo clone remembered opens the setup
    screen (import) instead of adopting — and rewriting — the Tokyo clone."""

    def _start(self, env_city: str, port: int) -> str:
        env = dict(os.environ, CITYGML_UPSTREAM=env_city, HOME=str(self.tmp), CITYGML_LANG="en")
        proc = subprocess.Popen(
            [sys.executable, "-u", str(REPO_ROOT / "tools" / "hub" / "app.py"), "--no-browser", "--port", str(port)],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env, cwd=str(self.tmp))
        lines = []
        watchdog = threading.Timer(20, proc.kill)   # the server never exits by itself
        watchdog.start()
        try:
            for line in proc.stdout:
                lines.append(line.rstrip())
                if line.startswith("citygml-hub"):
                    break
        finally:
            watchdog.cancel()
            proc.kill()
            proc.wait()
        return "\n".join(lines)

    def test_munich_start_does_not_touch_the_tokyo_clone(self):
        tokyo = make_clone(self.tmp / "tokyo", TOKYO)
        before = sorted(p.name for p in tokyo.iterdir())
        (self.tmp / ".citygml_hub.json").write_text(json.dumps({"repo": str(tokyo)}), encoding="utf-8")
        # The subprocess reads ~/.citygml_attr_editor.json under HOME=self.tmp
        (self.tmp / ".citygml_attr_editor.json").write_text(json.dumps({"repo": str(tokyo)}), encoding="utf-8")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        out = self._start(MUNICH, port)
        self.assertNotIn("Repository:", out, out)          # setup mode, no clone adopted
        self.assertIn("citygml-hub:", out, out)
        self.assertEqual(sorted(p.name for p in tokyo.iterdir()), before)
        self.assertEqual(json.loads((tokyo / "4dcitygml.json").read_text())["repo"], TOKYO)


if __name__ == "__main__":
    unittest.main()
