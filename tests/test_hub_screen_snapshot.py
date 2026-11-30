#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The hub's screens and their API answers, recorded (S13: the hub split moves code only, so
nothing a browser receives may change).

A real hub HTTP server over a fixture clone, GitHub stubbed: the setup screen without a clone,
then the dashboard, the city's screen and settings screens with an account and a clone, and every GET the
screens make. No city is read on the network: the screen's own clone of the city (its intake clone) is made
here from the fixture, so what the city declares is what the fixture declares. Machine-specific parts (the temporary HOME, git and Python, the port, local clock times) are normalised.
Regenerate after an intended change: CITYGML_SNAPSHOT_WRITE=1.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from tests.support import TOKYO, TempHome, accounts, fresh_hub, kit_fake, load_app, runtime

hub = load_app("hub_screen_snapshot", "tools/hub/app.py")
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "hub_screen_snapshot.json"
NWO = TOKYO
GML = ('<?xml version="1.0" encoding="UTF-8"?>'
       '<core:CityModel xmlns:core="http://www.opengis.net/citygml/2.0" '
       'xmlns:bldg="http://www.opengis.net/citygml/building/2.0" xmlns:gml="http://www.opengis.net/gml" '
       'xmlns:uro="https://www.geospatial.jp/iur/uro/3.2">'
       '<core:cityObjectMember><bldg:Building gml:id="bldg-object-1">'
       '<bldg:measuredHeight>10</bldg:measuredHeight>'
       '<uro:buildingID>13101-bldg-1</uro:buildingID>'
       '</bldg:Building></core:cityObjectMember></core:CityModel>')


def example_pr(number=123):
    """The city's own open pull request (a reset, a template sync): a branch the intake did not make."""
    return {"number": number, "title": "Reset the practice data", "user": {"login": "city-admin"}, "html_url": f"https://github.example/pull/{number}",
            "head": {"ref": "edit/old", "repo": {"full_name": NWO}}}


def github(path, token, method="GET", payload=None, timeout=30):
    """GitHub as the screens see it: one account, one open pull request of the city's own."""
    routes = {
        "/user": {"login": "alice", "id": 1},
        f"/repos/{NWO}": {"full_name": NWO, "permissions": {"admin": False, "maintain": False, "push": True, "triage": True, "pull": True}},
        f"/repos/{NWO}/pulls?state=open&per_page=50": [example_pr()],
    }
    return (200, routes[path]) if path in routes else (404, {"message": "Not Found"})


def kit_github():
    """The kit's GitHub as the dashboard's list sees it: one proposal of alice's waiting for the
    city's look, one made before proposals came as issues (her own pull request, open)."""
    gh, client = kit_fake(NWO)
    gh.today = "2026-10-01T00:00:00Z"
    gh.users["tok-a"]["role"] = "write"          # alice is of the city: the screen of the city's people is open to her
    made = gh.call(f"/repos/{NWO}/issues", "tok-a", "POST", {"title": "Update attributes: 13101-bldg-1", "body": "about\n\n<!-- proposal v1 -->\n"})[1]
    gh.call(f"/repos/{NWO}/issues/{made['number']}", "tok-a", "PATCH", {"body": "about\n\nreceived (pending review)"})
    gh.branches.add("edit/old")
    gh.call(f"/repos/{NWO}/pulls", "tok-a", "POST", {"title": example_pr()["title"], "head": "edit/old", "base": "main", "body": ""})
    return lambda _hub, token: client(token)


@unittest.skipUnless(shutil.which("git"), "git is required")
class TestScreenSnapshot(unittest.TestCase):
    def setUp(self):
        self._home = TempHome(city=TOKYO)
        self.home = self._home.__enter__()
        self._patches = [patch.object(runtime, "github_api", github), patch.object(hub.Hub, "kit_github", kit_github()),
                         patch.object(runtime, "fetch_latest_hub", lambda *a, **k: None),
                         patch.dict(os.environ, {"CITYGML_HUB_TAG": "hub-v9.9.9"})]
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

    def get(self, path):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}", timeout=20) as r:
                status, ctype, body = r.status, r.headers.get("Content-Type", ""), r.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            status, ctype, body = e.code, e.headers.get("Content-Type", ""), e.read().decode("utf-8")
        for real, name in ((runtime.git_exe() or "-", "<git>"), (runtime.python_exe(), "<python>"),
                           (str(self.home.resolve()), "<home>"), (str(self.home), "<home>")):
            body = body.replace(json.dumps(real)[1:-1], name).replace(real, name)
        body = body.replace(str(self.port), "<port>")
        body = re.sub(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d{4}", "<local time>", body)   # when an account was saved
        return {"status": status, "type": ctype,
                "body": json.loads(body) if ctype.startswith("application/json") else body}

    def clone(self) -> Path:
        root = self.home / "Documents" / "sample-tokyo-station"
        (root / "city/udx/bldg").mkdir(parents=True)
        (root / "city/udx/bldg/53394611_bldg_6697_op.gml").write_text(GML, encoding="utf-8")
        (root / "4dcitygml.json").write_text(json.dumps({
            "repo": NWO, "dialect": "plateau", "data_dirs": ["city"], "lang": "en",
            "name": {"en": "Tokyo Station (practice)"},
            "proposal_reviewers": 3}), encoding="utf-8")   # neither the intake's own number (2) nor any real city's: the row's "needed" is the fixture's
        git = ["git", "-C", str(root), "-c", "user.name=T", "-c", "user.email=t@example.com"]
        subprocess.run(["git", "init", "-q", "-b", "main", str(root)], check=True)
        subprocess.run([*git, "remote", "add", "origin", f"https://github.com/{NWO}.git"], check=True)
        subprocess.run([*git, "add", "."], check=True)
        subprocess.run([*git, "commit", "-q", "-m", "initial"], check=True,
                       env={**os.environ, "GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z",
                            "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z"})
        # the city as the screen fetches it: its intake clone exists already, a bare clone of the fixture (Screen._intake_clone
        # then clones nothing, and the fetch of the city's main reads the fixture)
        intake = self.home / ".citygml" / "intake" / NWO.replace("/", "__")
        intake.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "-q", "--bare", "--no-tags", str(root), str(intake)], check=True)
        return root

    def screens(self) -> dict:
        seen = {f"setup {p}": self.get(p) for p in ("/", "/api/setup/status")}
        accounts.save_account("alice", "tok-a", 1)
        accounts.bind_city_login(TOKYO, "alice")
        accounts.apply_clone_identity(root := self.clone(), "alice", 1)
        hub.SESSION.start(root, TOKYO, sync=False)
        for p in ("/", "/city-screen.html", "/settings.html", "/api/status", "/api/update", "/api/settings",
                  "/api/tools", "/api/contributions", "/api/screen/permission", "/api/screen", "/api/setup/status", "/no-such-page"):
            seen[p] = self.get(p)
        return seen

    def test_the_screens_are_as_recorded(self):
        seen = json.loads(json.dumps(self.screens(), ensure_ascii=False))
        if os.environ.get("CITYGML_SNAPSHOT_WRITE"):
            FIXTURE.write_text(json.dumps(seen, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        recorded = json.loads(FIXTURE.read_text(encoding="utf-8"))
        self.assertEqual(sorted(seen), sorted(recorded))
        for key in recorded:
            with self.subTest(screen=key):
                self.assertEqual(seen[key], recorded[key])


if __name__ == "__main__":
    unittest.main()
