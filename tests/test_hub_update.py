#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""hub-v1.2.0 tool updates: announced automatically, fetched on request, verified
against GitHub's digest, installed next to the running version, applied at the next start."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tests.test_screens_js import COMMON, DOM, page_part, run
from tests.support import TempHome, catalog_file, load_app, reset_git, runtime

REPO_ROOT = Path(__file__).resolve().parent.parent
hub = load_app("hub_update_app", "tools/hub/app.py")


def make_asset(path: Path) -> str:
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("citygml-hub/READ-ME-FIRST.html", "<p>x</p>")
        info = zipfile.ZipInfo("citygml-hub/start-mac.command"); info.external_attr = (0o755 & 0xFFFF) << 16
        z.writestr(info, "#!/bin/bash\n")
        z.writestr("citygml-hub/program/hub.py", "print('new')\n")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def release(tag, sha="00", **extra):
    """GitHub's latest release (GET /releases/latest): one object, both installers' assets."""
    ver = tag.removeprefix("hub-")
    return {"tag_name": tag, "draft": False, "prerelease": False, "html_url": f"https://example/{tag}",
            "assets": [{"name": f"citygml-hub-{ver}-macos.zip", "browser_download_url": f"https://example/{ver}-mac.zip", "digest": f"sha256:{sha}"},
                       {"name": f"citygml-hub-{ver}-windows-full.zip", "browser_download_url": f"https://example/{ver}-win.zip", "digest": f"sha256:{sha}"}],
            **extra}


class TestVersions(unittest.TestCase):
    def setUp(self):
        self._home = TempHome()
        self.tmp = self._home.__enter__()

    def tearDown(self):
        self._home.__exit__(None, None, None)

    def test_version_tuple(self):
        self.assertEqual(runtime.version_tuple("hub-v1.10.2"), (1, 10, 2))
        self.assertIsNone(runtime.version_tuple("tools-v1.1.0"))
        self.assertEqual(runtime.version_tuple("hub-v2.0.0-rc.1"), (2, 0, 0))   # D-5-1: a running prerelease hub has its version
        self.assertIsNone(runtime.version_tuple(""))

    def test_the_latest_release_is_githubs(self):
        # 5-5: GitHub chooses the latest release (the hub series alone is marked latest, never a prerelease)
        self.assertEqual(runtime.latest_hub_release(release("hub-v1.9.0")), {"tag": "hub-v1.9.0", "notesUrl": "https://example/hub-v1.9.0"})
        self.assertIsNone(runtime.latest_hub_release(release("hub-v1.9.0", draft=True)))
        self.assertIsNone(runtime.latest_hub_release(release("tools-v1.9.0")))
        self.assertIsNone(runtime.latest_hub_release([]))

    def test_the_check_asks_the_repository_the_launcher_installs_from(self):
        # D10: the check was fixed to 4dcitygml/tools while the launcher honoured CITYGML_TOOLS_REPO
        with patch.dict(os.environ, {"CITYGML_TOOLS_REPO": "", "CITYGML_RELEASES_API": ""}):
            self.assertEqual(runtime.releases_api(), "https://api.github.com/repos/4dcitygml/tools/releases/latest")
        with patch.dict(os.environ, {"CITYGML_TOOLS_REPO": "someone/tools-copy", "CITYGML_RELEASES_API": ""}):
            self.assertEqual(runtime.releases_api(), "https://api.github.com/repos/someone/tools-copy/releases/latest")
        with patch.dict(os.environ, {"CITYGML_TOOLS_REPO": "bad/../x?y", "CITYGML_RELEASES_API": ""}):
            self.assertIn("/repos/4dcitygml/tools/", runtime.releases_api())
        with patch.dict(os.environ, {"CITYGML_RELEASES_API": "http://127.0.0.1:9/releases"}):
            self.assertEqual(runtime.releases_api(), "http://127.0.0.1:9/releases")
        launcher = (REPO_ROOT / "install/release/citygml.sh").read_text(encoding="utf-8")
        self.assertIn('RELEASES_API="${CITYGML_RELEASES_API:-https://api.github.com/repos/${TOOLS_REPO}/releases/latest}"',
                      launcher)

    def test_running_tag_from_env_or_folder(self):
        with patch.dict(os.environ, {"CITYGML_HUB_TAG": "hub-v1.2.0"}):
            reset_git(runtime)
            self.assertEqual(runtime.running_hub_tag(), "hub-v1.2.0")
        with patch.dict(os.environ, {"CITYGML_HUB_TAG": ""}):
            reset_git(runtime)
            self.assertIsNone(runtime.running_hub_tag())   # source tree: tools/hub/.. is not a version folder


class TestFetchLatestHub(unittest.TestCase):
    """The hub's "Get it now" is the launcher's fetch mode, run from the copy shipped with
    the running version (the person's copy in the tools folder may be older)."""

    def setUp(self):
        self._home = TempHome()
        self._home.__enter__()

    def tearDown(self):
        self._home.__exit__(None, None, None)

    def _run(self, calls, returncode=0, stdout="Downloading the editing tools (hub-v1.3.0) …\nhub-v1.3.0\n", stderr=""):
        def run(cmd, **kw):
            calls.append((cmd, kw))
            return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)
        return run

    def test_runs_the_bundled_launcher_and_returns_the_last_line(self):
        calls = []
        self.assertEqual(runtime.fetch_latest_hub(run=self._run(calls)), "hub-v1.3.0")
        cmd, kw = calls[0]
        self.assertEqual(Path(cmd[1]), runtime.launcher_source())                 # never the person's copy
        self.assertIn("--fetch-latest" if not runtime.WINDOWS else "-FetchLatest", cmd)
        self.assertEqual(kw["env"]["CITYGML_TOOLS_DIR"], str(runtime.tools_dir()))

    def test_failure_names_the_launchers_last_line(self):
        with self.assertRaises(RuntimeError) as ctx:
            runtime.fetch_latest_hub(run=self._run([], returncode=1, stdout="", stderr="curl: (6) no host\nThe download failed."))
        self.assertEqual(str(ctx.exception), "The download failed.")
        with self.assertRaises(RuntimeError):
            runtime.fetch_latest_hub(run=self._run([], stdout="not a tag\n"))   # a tag is required


class TestUpdateManager(unittest.TestCase):
    def setUp(self):
        self._home = TempHome()
        self._home.__enter__()
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.asset = self.tmp / "asset.zip"
        self.sha = make_asset(self.asset)
        self.root = self.tmp / "citygml-hub"
        self.started = []            # the update threads the manager started, joined by _wait
        test, real = self, threading.Thread

        class Recorded(real):
            def start(self):
                if self.name.startswith("citygml-update"):
                    test.started.append(self)
                super().start()
        threads = patch.object(runtime.threading, "Thread", Recorded)
        threads.start()
        self.addCleanup(threads.stop)

    def tearDown(self):
        self._tmp.cleanup()
        self._home.__exit__(None, None, None)

    def _wait(self, um, key, want, timeout=10):
        """The update threads started so far end (each bounded by `timeout`, no polling), then the state is read once."""
        for t in self.started:
            t.join(timeout)
            if t.is_alive():
                self.fail(f"the update thread {t.name} did not end within {timeout} s: {um.snapshot()}")
        snap = um.snapshot()
        value = snap
        for part in key.split("."):
            value = value.get(part) if isinstance(value, dict) else None
        self.assertEqual(value, want, f"after the update threads ended, {key} is {value!r}, not {want!r}: {snap}")
        return snap

    def test_announce_only_then_fetch_on_request(self):
        with patch.dict(os.environ, {"CITYGML_HUB_TAG": "hub-v1.2.0"}), patch.object(runtime, "hubs_dir", return_value=self.root):
            reset_git(runtime)
            um = runtime.UpdateManager()
            um.check_async(fetch_json=lambda: release("hub-v1.3.0", self.sha))
            snap = self._wait(um, "checked", True)
            self.assertTrue(snap["available"]); self.assertEqual(snap["latest"], "hub-v1.3.0")
            self.assertEqual(snap["fetch"]["state"], "idle")
            self.assertFalse((self.root / "hub-v1.3.0").exists())          # nothing downloaded unasked
            fetched = []
            um.fetch_async(fetch=lambda: fetched.append(1) or "hub-v1.3.0")   # the launcher's fetch mode
            snap = self._wait(um, "fetch.state", "done")
            self.assertEqual((snap["fetch"]["tag"], fetched), ("hub-v1.3.0", [1]))

    def test_a_check_started_again_is_unanswered_until_it_ends(self):
        with patch.dict(os.environ, {"CITYGML_HUB_TAG": "hub-v1.2.0"}), patch.object(runtime, "hubs_dir", return_value=self.root):
            um = runtime.UpdateManager()
            um.check_async(fetch_json=lambda: release("hub-v1.2.0", self.sha))
            self.assertFalse(self._wait(um, "checked", True)["available"])
            answer = threading.Event()
            um.check_async(fetch_json=lambda: answer.wait(10) and release("hub-v1.3.0", self.sha))
            self.assertFalse(um.snapshot()["checked"], "a check started again shows as not yet answered")
            answer.set()
            self.assertEqual(self._wait(um, "checked", True)["latest"], "hub-v1.3.0", "the second answer is shown")

    def test_no_update_when_running_is_newest(self):
        with patch.dict(os.environ, {"CITYGML_HUB_TAG": "hub-v1.3.0"}), patch.object(runtime, "hubs_dir", return_value=self.root):
            reset_git(runtime)
            um = runtime.UpdateManager()
            um.check_async(fetch_json=lambda: release("hub-v1.3.0", self.sha))
            snap = self._wait(um, "checked", True)
            self.assertFalse(snap["available"])

    def test_below_min_hub_blocks_sending_and_is_judged_offline(self):
        # maintainer 2026-09-30: an older hub can view, not send or request a retry
        (self.tmp / "4dcitygml.json").write_text(json.dumps({"repo": "o/r", "min_hub": "hub-v1.5.0"}))
        with patch.dict(os.environ, {"CITYGML_HUB_TAG": "hub-v1.3.3"}):
            reset_git(runtime)
            self.assertEqual(runtime.below_min_hub(self.tmp), "hub-v1.5.0")
            with self.assertRaisesRegex(RuntimeError, "hub-v1.5.0"):
                runtime.require_min_hub(self.tmp)
            um = runtime.UpdateManager()
            um.set_min_hub(self.tmp)                     # no network needed (it used to wait for the releases)
            snap = um.snapshot()
            self.assertEqual((snap["minHubOk"], snap["minHub"], snap["minHubFinal"]), (False, "hub-v1.5.0", False))
        with patch.dict(os.environ, {"CITYGML_HUB_TAG": "hub-v1.5.0"}):
            reset_git(runtime)
            self.assertIsNone(runtime.below_min_hub(self.tmp))
            runtime.require_min_hub(self.tmp)
        with patch.dict(os.environ, {"CITYGML_HUB_TAG": ""}):
            reset_git(runtime)
            self.assertIsNone(runtime.below_min_hub(self.tmp))   # a tools checkout is never below

    def test_no_hub_older_than_v3_sends_to_a_city_that_has_moved_to_v3(self):
        # a city that takes proposals as issues names a v3 hub in `min_hub` (city_declaration.takes_issues), and
        # the editors refuse to send below it: no older hub's text (a reason of its own making) reaches such a city
        for min_hub in ("hub-v3.0.0", "hub-v3.0.0-rc.1"):
            (self.tmp / "4dcitygml.json").write_text(json.dumps({"repo": "o/r", "min_hub": min_hub}))
            for running in ("hub-v1.5.0", "hub-v2.0.0", "hub-v2.9.9"):
                with patch.dict(os.environ, {"CITYGML_HUB_TAG": running}), self.subTest(min_hub=min_hub, running=running):
                    reset_git(runtime)
                    self.assertEqual(runtime.below_min_hub(self.tmp), min_hub)
                    with self.assertRaisesRegex(RuntimeError, min_hub):
                        runtime.require_min_hub(self.tmp)
            with patch.dict(os.environ, {"CITYGML_HUB_TAG": min_hub}):
                reset_git(runtime)
                runtime.require_min_hub(self.tmp)

    def test_min_hub_is_judged_again_after_the_sync(self):
        # the sync may bring the city's new min_hub: hub-v1.3.3 saw it only from the second start
        import git_sync
        (self.tmp / "4dcitygml.json").write_text(json.dumps({"repo": "o/r"}))
        def sync(root, url, args, log):
            (Path(root) / "4dcitygml.json").write_text(json.dumps({"repo": "o/r", "min_hub": "hub-v1.5.0"}))
            return {"state": "updated", "head": "abc", "message": ""}
        with patch.dict(os.environ, {"CITYGML_HUB_TAG": "hub-v1.4.0"}), patch.object(git_sync, "sync_main", sync):
            reset_git(runtime)
            um = runtime.UpdateManager()
            um.set_min_hub(self.tmp)
            self.assertTrue(um.snapshot()["minHubOk"])
            job = git_sync.BackgroundSync(self.tmp, lambda: "u", lambda: None,
                                          on_done=lambda _s: um.set_min_hub(self.tmp, final=True)).start()
            self.assertTrue(job.done.wait(10))
            snap = um.snapshot()
            self.assertEqual((snap["minHubOk"], snap["minHub"], snap["minHubFinal"]), (False, "hub-v1.5.0", True))

    def test_the_editors_refuse_below_min_hub(self):
        # both editors send through the attribute editor's Repo.send_proposal (S10): below min_hub it refuses first
        attr = load_app("attr_min_hub", "tools/attr_editor/app.py")
        (self.tmp / "4dcitygml.json").write_text(json.dumps({"repo": "o/r", "min_hub": "hub-v9.0.0"}))
        with patch.dict(os.environ, {"CITYGML_HUB_TAG": "hub-v1.2.0"}):
            reset_git(runtime)
            refusal = runtime.min_hub_refusal(self.tmp)
            self.assertTrue(refusal)
            with self.assertRaises(RuntimeError) as ctx:
                attr.Repo.send_proposal(SimpleNamespace(root=self.tmp), "attribute", "t", "g", "r", None)
        self.assertEqual(str(ctx.exception), refusal)

    def test_offline_check_is_silent(self):
        with patch.dict(os.environ, {"CITYGML_HUB_TAG": "hub-v1.2.0"}):
            reset_git(runtime)
            um = runtime.UpdateManager()
            def boom():
                raise OSError("no network")
            um.check_async(fetch_json=boom)
            snap = self._wait(um, "checked", True)
            self.assertFalse(snap["available"]); self.assertIn("no network", snap["error"])

    def _install(self, tag):
        """A version installed next to the running one (the launcher's layout)."""
        (self.root / tag / "program").mkdir(parents=True)
        (self.root / tag / "program" / "hub.py").write_text("print('x')\n")

    def test_a_successful_check_clears_the_error_of_a_failed_one(self):
        # G3: one failed recheck left "Could not check for a newer version" for good
        with patch.dict(os.environ, {"CITYGML_HUB_TAG": "hub-v1.2.0"}), patch.object(runtime, "hubs_dir", return_value=self.root):
            um = runtime.UpdateManager()
            um.check_async(fetch_json=lambda: (_ for _ in ()).throw(OSError("no network")))
            self.assertIn("no network", self._wait(um, "checked", True)["error"])
            um.check_async(fetch_json=lambda: release("hub-v1.2.0", self.sha))
            self.assertEqual(self._wait(um, "checked", True)["error"], "", "the last check succeeded, its error is gone")

    def test_a_release_newer_than_the_one_fetched_is_offered_again(self):
        # G4: after A was fetched, a newer B found later was shown as "A is ready" with no "Get it now"
        with patch.dict(os.environ, {"CITYGML_HUB_TAG": "hub-v1.2.0"}), patch.object(runtime, "hubs_dir", return_value=self.root):
            um = runtime.UpdateManager()
            um.check_async(fetch_json=lambda: release("hub-v1.3.0", self.sha))
            self._wait(um, "checked", True)
            um.fetch_async(fetch=lambda: self._install("hub-v1.3.0") or "hub-v1.3.0")
            self._wait(um, "fetch.state", "done")
            um.check_async(fetch_json=lambda: release("hub-v1.4.0", self.sha))
            snap = self._wait(um, "fetch", {"state": "idle", "tag": None, "message": ""})
            self.assertEqual((snap["latest"], snap["available"]), ("hub-v1.4.0", True), snap)
            self._install("hub-v1.4.0")
            um.check_async(fetch_json=lambda: release("hub-v1.4.0", self.sha))
            self.assertEqual(self._wait(um, "fetch.state", "done")["fetch"]["tag"], "hub-v1.4.0")

    def test_an_installed_newer_version_is_ready_offline_after_a_restart(self):
        # G18: "ready" came only from a successful check; offline after a restart the band was empty
        self._install("hub-v1.3.0")
        self._install("hub-v1.1.0")                                 # older ones are not offered
        with patch.dict(os.environ, {"CITYGML_HUB_TAG": "hub-v1.2.0"}), patch.object(runtime, "hubs_dir", return_value=self.root):
            um = runtime.UpdateManager()                            # no check asked yet
            snap = um.snapshot()
            self.assertEqual((snap["latest"], snap["available"], snap["fetch"]["state"], snap["fetch"]["tag"]),
                             ("hub-v1.3.0", True, "done", "hub-v1.3.0"), snap)
            um.check_async(fetch_json=lambda: (_ for _ in ()).throw(OSError("no network")))
            snap = self._wait(um, "checked", True)
            self.assertEqual((snap["available"], snap["fetch"]["state"]), (True, "done"), "offline keeps it ready")
        with patch.dict(os.environ, {"CITYGML_HUB_TAG": "hub-v1.3.0"}), patch.object(runtime, "hubs_dir", return_value=self.root):
            self.assertEqual(runtime.UpdateManager().snapshot()["fetch"]["state"], "idle", "the running version is not 'ready'")
        with patch.dict(os.environ, {"CITYGML_HUB_TAG": ""}), patch.object(runtime, "hubs_dir", return_value=self.root):
            reset_git(runtime)
            self.assertFalse(runtime.UpdateManager().snapshot()["available"], "a tools checkout is not started by the launcher")

    def test_min_hub_is_judged_again_after_every_sync(self):
        # G5: only the first sync after the clone opened was judged; any later sync (the hub's or an editor's) is too
        cfg = self.tmp / "4dcitygml.json"
        cfg.write_text(json.dumps({"repo": "o/r"}))
        with patch.dict(os.environ, {"CITYGML_HUB_TAG": "hub-v1.4.0"}):
            reset_git(runtime)
            um = runtime.UpdateManager()
            um.set_min_hub(self.tmp, final=True)
            self.assertTrue(um.snapshot()["minHubOk"])
            cfg.write_text(json.dumps({"repo": "o/r", "min_hub": "hub-v1.5.0"}))       # a later sync brings it
            snap = um.snapshot()
            self.assertEqual((snap["minHubOk"], snap["minHub"]), (False, "hub-v1.5.0"), snap)
            cfg.write_text(json.dumps({"repo": "o/r", "min_hub": "hub-v1.4.0"}))
            self.assertTrue(um.snapshot()["minHubOk"])

    def test_the_min_hub_refusal_is_one_text(self):
        # G6: the send dialog says what the send would refuse with
        (self.tmp / "4dcitygml.json").write_text(json.dumps({"repo": "o/r", "min_hub": "hub-v1.5.0"}))
        with patch.dict(os.environ, {"CITYGML_HUB_TAG": "hub-v1.3.3"}):
            reset_git(runtime)
            said = runtime.min_hub_refusal(self.tmp)
            self.assertEqual(said, runtime.tr("hub", "hub.min_hub_blocked", tag="hub-v1.5.0", running="hub-v1.3.3"))
            with self.assertRaises(RuntimeError) as ctx:
                runtime.require_min_hub(self.tmp)
            self.assertEqual(str(ctx.exception), said)
        with patch.dict(os.environ, {"CITYGML_HUB_TAG": "hub-v1.5.0"}):
            reset_git(runtime)
            self.assertEqual(runtime.min_hub_refusal(self.tmp), "")

    def test_texts_of_the_update_path_come_from_the_catalog(self):
        # G16: the fallback of the fetch and "no newer version" were English in every language
        with patch.dict(os.environ, {"CITYGML_HUB_TAG": "hub-v1.2.0"}), patch.object(runtime, "ui_lang", return_value="ja"):
            um = runtime.UpdateManager()
            self.assertEqual(um.fetch_async(fetch=lambda: "x")["message"], runtime.tr("hub", "hub.update_none_known", lang="ja"))
            with self.assertRaises(RuntimeError) as ctx:
                runtime.fetch_latest_hub(run=lambda cmd, **kw: SimpleNamespace(returncode=1, stdout="", stderr=""))
            self.assertEqual(str(ctx.exception), runtime.tr("hub", "hub.update_fetch_failed", lang="ja"))
        for key in ("hub.update_none_known", "hub.update_fetch_failed", "hub.console_another_version", "hub.console_an_older_version"):
            self.assertNotEqual(runtime.tr("hub", key, lang="ja"), runtime.tr("hub", key, lang="en"), key)
        self.assertNotIn("Another version of the hub", (REPO_ROOT / "tools/hub/app.py").read_text(encoding="utf-8"))

    def test_min_hub_reads_clone_config(self):
        (self.tmp / "4dcitygml.json").write_text(json.dumps({"repo": "o/r", "min_hub": "hub-v1.3.0"}))
        self.assertEqual(runtime.min_hub(self.tmp), "hub-v1.3.0")
        (self.tmp / "4dcitygml.json").write_text(json.dumps({"repo": "o/r", "min_hub": "latest"}))
        self.assertIsNone(runtime.min_hub(self.tmp))


def tr(key: str, **values) -> str:
    return runtime.tr("hub", key, lang="en", **values)


class TestTheBand(unittest.TestCase):
    """What the dashboard's update band does (tools/hub/index.html, loadUpdate), run in Node."""

    def test_ready_offers_the_restart_and_keeps_the_block(self):
        # the band says the version is ready and restarts with it; G6: the min_hub sentence stays once fetched; while a
        # restart is under way the band stays as restartTools wrote it
        update = {"minHubOk": False, "minHub": "hub-v9.0.0", "minHubFinal": True, "checked": True, "error": "",
                  "available": True, "latest": "hub-v9.0.0", "notesUrl": "",
                  "fetch": {"state": "done", "tag": "hub-v9.0.0", "message": ""}}
        out = run(DOM + COMMON + "let updateDismissed = false;\n"
                  + page_part("tools/hub/index.html", "async function loadUpdate(", "function renderOlder(")
                  + "\nanswers['/api/update'] = reply(" + json.dumps(update) + ");\n" + """
for (const id of ['updateBanner', 'updateText', 'updateActions']) els[id] = element(id);
els.updateBanner.hidden = true;
(async () => {
  const r = {};
  await loadUpdate();
  r.text = els.updateText.innerHTML; r.actions = els.updateActions.innerHTML; r.shown = !els.updateBanner.hidden;
  toolRestarting = true; els.updateText.innerHTML = 'as restartTools wrote it';
  await loadUpdate();
  r.restarting = els.updateText.innerHTML;
  console.log(JSON.stringify(r));
})();""")
        self.assertEqual(out["text"], tr("hub.update_ready", tag="hub-v9.0.0") + " " + tr("hub.update_min_blocked", tag="hub-v9.0.0"))
        self.assertIn(f"restartTools($('updateText'))\">{tr('hub.restart')}</button>", out["actions"])
        self.assertNotIn("stopTools", out["actions"])
        self.assertNotIn(tr("hub.update_later"), out["actions"])      # below min_hub the band cannot be put away
        self.assertTrue(out["shown"])
        self.assertEqual(out["restarting"], "as restartTools wrote it")

    def test_an_open_page_asks_again_and_the_server_asks_github_only_when_old(self):
        # G1/G2: a page left open never asked again; now an hourly timer asks the server, which asks GitHub after 6 h.
        # The timer is the page's init wiring (kept as text: running init needs the whole dashboard)
        page = (REPO_ROOT / "tools/hub/index.html").read_text(encoding="utf-8")
        init = page[page.index("async function init("):]
        self.assertIn("setInterval(() => loadUpdate(true), 3600 * 1000)", init)
        self.assertLessEqual(3600, hub.session.UPDATE_RECHECK)
        asked = []
        me = SimpleNamespace(_update_asked=1000.0, updates=SimpleNamespace(check_async=lambda: asked.append(1)))
        for now, want in ((1000.0 + 3600, []), (1000.0 + hub.session.UPDATE_RECHECK + 1, [1])):
            with patch.object(hub.session.time, "monotonic", return_value=now):
                hub.session.Session.check_updates(me, stale_only=True)
            self.assertEqual(asked, want, f"at {now - 1000.0} s after the last check")


class TestReady(unittest.TestCase):
    """"Ready" is the tag and a Restart button, on the dashboard and in settings, in every language."""

    def test_ready_is_the_tag_and_the_restart_is_a_button_in_every_language(self):
        want = {"en": ("hub-v9.0.0 is ready.", "Restart"), "ja": ("hub-v9.0.0 の準備ができました。", "再起動する"),
                "de": ("hub-v9.0.0 ist bereit.", "Neu starten")}
        for lang, (ready, button) in want.items():
            self.assertEqual(runtime.tr("hub", "hub.update_ready", lang=lang, tag="hub-v9.0.0"), ready, lang)
            self.assertEqual(runtime.tr("hub", "hub.restart", lang=lang), button, lang)
            for key in ("hub.restart_waiting", "hub.restarting", "hub.restart_failed"):
                self.assertTrue(runtime.tr("hub", key, lang=lang, tag="T", command="C"), (lang, key))
            self.assertTrue(runtime.tr("hub", "hub.restart_failed", lang=lang, command="CMD").endswith("CMD"), lang)
            self.assertIn("hub-v9.0.0", runtime.tr("hub", "hub.restarting", lang=lang, tag="hub-v9.0.0"), lang)
        self.assertNotIn("hub.update_ready_command", catalog_file("hub", "en"))

    def test_both_pages_show_the_text_and_the_button(self):
        # the dashboard's band: TestTheBand; here the settings page's line, as its load() renders it
        update = {"available": True, "latest": "hub-v9.0.0", "fetch": {"state": "done", "tag": "hub-v9.0.0"}}
        out = run(DOM + COMMON + page_part("tools/hub/settings.html", "function row(", "\n}\n") + "\n}\n"
                  + "answers['/api/settings'] = reply({ok: true, update: " + json.dumps(update) + "});\n" + """
els.body = element('body');
(async () => { await load(); console.log(JSON.stringify({html: els.body.innerHTML})); })();""")
        self.assertIn(f'<span id="updateText">{tr("hub.update_ready", tag="hub-v9.0.0")} '
                      f'<button onclick="restartTools($(\'updateText\'))">{tr("hub.restart")}</button></span>', out["html"])
        for name in ("index.html", "settings.html"):     # the old command line is gone from both
            self.assertNotIn("update_ready_command", (REPO_ROOT / "tools/hub" / name).read_text(encoding="utf-8"), name)

    def test_the_page_follows_the_restart_without_the_stop_banner(self):
        # restartTools (common.js), run in Node with its timers and clock in hand: the server's words while it waits,
        # no heartbeat meanwhile, a reload once the hub went away and answers again, the failure after 60 s without one
        out = run(DOM + COMMON + """
const later = [];
globalThis.setTimeout = f => { later.push(f); return 0; };
const flush = async () => { for (let i = 0; i < 5; i++) await new Promise(r => setImmediate(r)); };
let now = 1000; Date.now = () => now;
const heads = [], base = globalThis.fetch;
globalThis.fetch = (path, o) => { if (o && o.method === 'HEAD') heads.push(path); return base(path, o); };
answers['/api/restart'] = reply({waiting: 'W', restarting: 'R', failed: 'F'});
(async () => {
  const r = {}, out = {textContent: ''}, out2 = {textContent: ''};
  let reloaded = 0; location.reload = () => { reloaded++; };
  els.stopBanner = element('stopBanner');
  await restartTools(out); await flush();
  r.waiting = out.textContent; r.banner = !!els.stopBanner;
  heartbeat(); await flush(); r.heads = heads.length;
  online = false; later.shift()(); await flush(); r.restarting = out.textContent;
  online = true; later.shift()(); await flush(); r.reloaded = reloaded;
  await restartTools(out2); await flush();
  online = false; later.shift()(); await flush();
  now += 60001; later.shift()(); await flush();
  r.failed = out2.textContent; r.left = later.length;
  console.log(JSON.stringify(r));
})();""")
        self.assertEqual(out, {"waiting": "W", "banner": False, "heads": 0, "restarting": "R", "reloaded": 1,
                               "failed": "F", "left": 0})


class TestRestart(unittest.TestCase):
    """After POST /api/restart the hub's process starts the city's launcher again (hub.restart; nothing really runs)."""
    CITY = "owner/city"

    def setUp(self):
        self._home = TempHome()
        self._home.__enter__()
        self.env = patch.dict(os.environ, {})
        self.env.start()
        os.environ.pop("CITYGML_NO_BROWSER", None)
        self.launcher = runtime.tools_dir() / runtime.LAUNCHER_NAME

    def tearDown(self):
        self.env.stop()
        self._home.__exit__(None, None, None)
        hub.RESTART.clear()

    def _restart(self, windows: bool, launcher="here", **kw):
        printed = []
        with patch.object(hub.runtime, "WINDOWS", windows), \
                patch.object(hub.shortcuts, "ensure_launcher", return_value=self.launcher if launcher == "here" else None), \
                patch.object(hub.os, "execv", **kw.get("execv", {})) as execv, \
                patch.object(hub.subprocess, "call", **kw.get("call", {})) as call, \
                patch("builtins.print", side_effect=lambda *a, **k: printed.append(" ".join(map(str, a)))):
            command = hub.shortcuts.start_command(self.CITY)
            try:
                hub.restart(self.CITY)
                code = None
            except SystemExit as e:
                code = e.code
        return SimpleNamespace(execv=execv, call=call, printed=printed, code=code, command=command)

    def test_posix_replaces_the_process_with_the_launcher_and_no_browser(self):
        got = self._restart(False)
        got.execv.assert_called_once_with("/bin/bash", ["bash", str(self.launcher), self.CITY])
        got.call.assert_not_called()
        self.assertEqual(os.environ.get("CITYGML_NO_BROWSER"), "1")
        self.assertEqual(got.printed, [])

    def test_windows_runs_the_start_command_and_ends_with_its_code(self):
        got = self._restart(True, call={"return_value": 3})
        got.call.assert_called_once_with(got.command)
        self.assertTrue(got.command.startswith("powershell -NoProfile -ExecutionPolicy Bypass -File "), got.command)
        self.assertEqual(got.code, 3)
        got.execv.assert_not_called()
        self.assertEqual(os.environ.get("CITYGML_NO_BROWSER"), "1")

    def test_a_launch_that_fails_says_how_to_start_again(self):
        for windows, kw in ((False, {"execv": {"side_effect": OSError("no bash")}}),
                            (True, {"call": {"side_effect": FileNotFoundError("powershell")}})):
            with patch.object(hub.runtime, "WINDOWS", windows):
                failed = runtime.tr("hub", "hub.restart_failed", command=hub.shortcuts.start_command(self.CITY))
            got = self._restart(windows, **kw)
            self.assertEqual(got.printed, [failed], f"windows={windows}")
            self.assertIsNone(got.code)
        got = self._restart(False, launcher=None)
        got.execv.assert_not_called()
        self.assertEqual(got.printed, [runtime.tr("hub", "hub.restart_failed", command=hub.shortcuts.start_command(self.CITY))])

    def _main(self, restart_asked: bool):
        served, restarted = [], []

        def serve(handler, port, banner, open_browser=True):
            served.append(open_browser)
            if restart_asked:
                hub.RESTART.set()
        session = SimpleNamespace(start=lambda root, city: None, hub=None, city=self.CITY, token=lambda: None)
        with patch.object(hub.sys, "argv", ["hub"]), patch.object(hub.runtime, "migrate_config"), \
                patch.object(hub.accounts, "migrate_tokens"), patch.object(hub.runtime, "requested_city", return_value=None), \
                patch.object(hub.runtime, "detect_repo", return_value=None), patch.object(hub.runtime, "last_clone", return_value=None), \
                patch.object(hub.runtime, "free_port", side_effect=lambda port: port), patch.object(hub.runtime, "serve", serve), \
                patch.object(hub, "SESSION", session), patch.object(hub, "restart", side_effect=restarted.append), \
                patch("builtins.print"):
            hub.main()
        return served, restarted

    def test_main_restarts_only_when_asked_and_opens_no_browser_after_a_restart(self):
        self.assertEqual(self._main(False), ([True], []))
        self.assertEqual(self._main(True), ([True], [self.CITY]))
        hub.RESTART.clear()
        os.environ["CITYGML_NO_BROWSER"] = "1"
        self.assertEqual(self._main(False), ([False], []))
        self.assertNotIn("CITYGML_NO_BROWSER", os.environ, "the next start from this process would open no browser")


if __name__ == "__main__":
    unittest.main()
