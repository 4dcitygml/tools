#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""hub-v1.2.0: one clone per city, the start script's city only selects the clone,
the clone's own 4dcitygml.json defines the city; ports step aside (a running hub of the
same city is reused: tests/test_hub_older.py)."""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.support import SAMPLE_CITY, make_clone, TempHome, load_app, runtime

REPO_ROOT = Path(__file__).resolve().parent.parent
OTHER_CITY = "4dcitygml/sample-other-city"   # a second city beside SAMPLE_CITY
hub = load_app("hub_multicity_app", "tools/hub/app.py")



class _ConfigSandbox(unittest.TestCase):
    def setUp(self):
        self._home = TempHome()
        self.tmp = self._home.__enter__()

    def tearDown(self):
        self._home.__exit__(None, None, None)


class TestConfigPerCity(_ConfigSandbox):
    def test_city_key_normalizes_every_form(self):
        for form in (SAMPLE_CITY, "https://github.com/" + SAMPLE_CITY, "git@github.com:" + SAMPLE_CITY + ".git", SAMPLE_CITY.upper()):
            self.assertEqual(runtime.city_key(form), SAMPLE_CITY)
        self.assertIsNone(runtime.city_key("/Users/someone/clone"))
        self.assertIsNone(runtime.city_key(""))

    def test_save_config_merges_instead_of_overwriting(self):
        runtime.save_config({"lang": "ja"})
        runtime.save_config({"repo": "/x"})
        self.assertEqual(runtime.read_config(), {"lang": "ja", "repo": "/x"})

    def test_remember_and_find_clone_per_city(self):
        first = make_clone(self.tmp / "first", SAMPLE_CITY)
        other = make_clone(self.tmp / "other", OTHER_CITY)
        runtime.remember_clone(SAMPLE_CITY, first)
        runtime.remember_clone(OTHER_CITY, other)
        cfg = runtime.read_config()
        self.assertNotIn("repo", cfg)                                 # no single slot any more (S18)
        self.assertEqual(runtime.last_clone(), other)                # last used, from the city entries
        self.assertEqual(set(cfg["cities"]), {SAMPLE_CITY, OTHER_CITY})
        self.assertEqual(runtime.saved_clone_for(SAMPLE_CITY), first)
        self.assertEqual(runtime.saved_clone_for(OTHER_CITY), other)

    def test_another_citys_clone_is_never_adopted(self):
        first = make_clone(self.tmp / "first", SAMPLE_CITY)
        runtime.save_config({"cities": {SAMPLE_CITY: {"repo": str(first)}}})   # the first city's clone
        self.assertIsNone(runtime.saved_clone_for(OTHER_CITY))                 # the other city must go to setup, not reuse the first
        runtime.save_config({"cities": {OTHER_CITY: {"repo": str(first)}}})    # even a wrong per-city entry is verified
        self.assertIsNone(runtime.saved_clone_for(OTHER_CITY))

    def test_an_entry_an_older_hub_wrote_with_upper_case_letters_is_found_not_converted(self):
        """Hubs 1.2.0-1.3.3 may have written the key as the city was typed: it is read as it is and written back so."""
        clone = make_clone(self.tmp / "first", SAMPLE_CITY)
        old_key = SAMPLE_CITY.upper()
        runtime.save_config({"cities": {old_key: {"repo": str(clone), "login": "alice"}}})
        self.assertEqual(runtime.saved_clone_for(SAMPLE_CITY), clone)
        self.assertEqual(runtime.city_entry(SAMPLE_CITY, last_used="t"), {"repo": str(clone), "login": "alice", "last_used": "t"})
        self.assertEqual(runtime.read_config()["cities"], {old_key: {"repo": str(clone), "login": "alice", "last_used": "t"}},
                         "the old key is kept, no lower-case copy is added")
        runtime.city_entry(SAMPLE_CITY, forget=True)
        self.assertEqual(runtime.read_config()["cities"], {})

    def test_one_writer_of_a_city_entry(self):
        # 3c-1: the cities[] entry was written in four places (remember_clone, the binding, the
        # forget route, the migration); runtime.city_entry writes it, merged, never replaced
        runtime.city_entry(SAMPLE_CITY, repo="/x", custom="kept")
        runtime.city_entry(SAMPLE_CITY.upper(), login="alice")
        self.assertEqual(runtime.read_config()["cities"][SAMPLE_CITY.lower()], {"repo": "/x", "custom": "kept", "login": "alice"})
        self.assertEqual(runtime.city_entry(SAMPLE_CITY, login=None), {"repo": "/x", "custom": "kept"})
        runtime.city_entry(SAMPLE_CITY, forget=True)
        self.assertNotIn(SAMPLE_CITY.lower(), runtime.read_config()["cities"])
        import re
        for rel in ("tools/hub/app.py", "tools/hub/city_screen.py", "tools/hub/session.py", "tools/accounts.py", "tools/attr_editor/app.py", "tools/tex_editor/app.py"):
            src = (REPO_ROOT / rel).read_text(encoding="utf-8")
            self.assertEqual(re.findall(r'cities\[[^\]]+\] = |cities\.pop\(', src), [], rel)

    def test_clone_city_reads_the_clone_not_the_environment(self):
        first = make_clone(self.tmp / "first", SAMPLE_CITY)
        os.environ["CITYGML_UPSTREAM"] = OTHER_CITY
        self.assertEqual(runtime.clone_city(first), SAMPLE_CITY)
        self.assertEqual(runtime.requested_city(), OTHER_CITY)
        # The sync target is the clone's own city, whatever the start script asked for (V1, F7).
        self.assertEqual(runtime.upstream_url(first), "https://github.com/" + SAMPLE_CITY)

    def test_default_dest_is_named_after_the_city(self):
        session = hub.Session()                                    # HOME is the empty temp folder
        session.city = OTHER_CITY
        self.assertTrue(session.default_dest().endswith("CityGML Data (sample-other-city)"))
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


class TestStartupSelectsTheRightClone(_ConfigSandbox):
    """End to end: a start for another city with only the first city's clone remembered opens the setup
    screen (import) instead of adopting — and rewriting — the first city's clone."""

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

    def test_another_citys_start_does_not_touch_the_first_clone(self):
        first = make_clone(self.tmp / "first", SAMPLE_CITY)
        before = sorted(p.name for p in first.iterdir())
        (self.tmp / ".citygml_hub.json").write_text(json.dumps({"repo": str(first)}), encoding="utf-8")
        # The subprocess reads ~/.citygml_attr_editor.json under HOME=self.tmp
        (self.tmp / ".citygml_attr_editor.json").write_text(json.dumps({"repo": str(first)}), encoding="utf-8")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        out = self._start(OTHER_CITY, port)
        self.assertNotIn("Repository:", out, out)          # setup mode, no clone adopted
        self.assertIn("citygml-hub:", out, out)
        self.assertEqual(sorted(p.name for p in first.iterdir()), before)
        self.assertEqual(json.loads((first / "4dcitygml.json").read_text())["repo"], SAMPLE_CITY)


if __name__ == "__main__":
    unittest.main()
