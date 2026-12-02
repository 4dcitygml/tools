#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""install/release/citygml.sh: the installer / per-user launcher (macOS), and install/citygml.sh,
the one-line command's bootstrap that fetches it from the latest hub release.

Runs the real script with the test hooks (no network): a fake releases payload and
a local asset stand in for the GitHub API and the download; CITYGML_NO_EXEC prints
the hand-over instead of starting the hub."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

from tests.machine import only_on

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "install" / "release" / "citygml.sh"
BOOTSTRAP = REPO_ROOT / "install" / "citygml.sh"


def make_asset(path: Path, marker: str = "hub") -> str:
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("citygml-hub/READ-ME-FIRST.html", "<p>x</p>")
        z.writestr("citygml-hub/program/hub.py", f"print('{marker}')\n")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def latest_json(path: Path, tag: str, sha: str, **extra):
    """GitHub's latest release (GET /releases/latest): one object."""
    ver = tag.removeprefix("hub-")
    path.write_text(json.dumps({"tag_name": tag, "draft": False, "prerelease": False, "html_url": f"https://example/{tag}",
                                "assets": [{"name": f"citygml-hub-{ver}-macos.zip", "browser_download_url": f"https://example/{ver}.zip",
                                            "digest": f"sha256:{sha}"}], **extra}), encoding="utf-8")


@only_on("macos", "the per-user launcher is the macOS one")
class TestLauncher(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.home = self.tmp / "home"        # the scripts' HOME: an empty folder, not the computer's
        self.home.mkdir()
        self.tools = self.tmp / "tools"
        self.asset = self.tmp / "asset.zip"
        self.sha = make_asset(self.asset)
        self.rel = self.tmp / "releases.json"
        latest_json(self.rel, "hub-v1.3.0", self.sha)

    def tearDown(self):
        self._tmp.cleanup()

    def run_script(self, *args, **env_over):
        env = dict(os.environ, HOME=str(self.home), CITYGML_TOOLS_DIR=str(self.tools), CITYGML_RELEASES_JSON=str(self.rel),
                   CITYGML_ASSET_FILE=str(self.asset), CITYGML_NO_EXEC="1", LANG="en_US.UTF-8")
        env.update(env_over)
        return subprocess.run(["bash", str(SCRIPT), *args], capture_output=True, text=True, env=env)

    def run_one_line(self, *args, **env_over):
        """The README's one-line command: the script text runs through `bash -c`, so no file
        stands behind it (BASH_SOURCE is empty), exactly as with curl."""
        env = dict(os.environ, HOME=str(self.home), CITYGML_TOOLS_DIR=str(self.tools), CITYGML_RELEASES_JSON=str(self.rel),
                   CITYGML_ASSET_FILE=str(self.asset), CITYGML_NO_EXEC="1", LANG="en_US.UTF-8")
        env.update(env_over)
        return subprocess.run(["bash", "-c", SCRIPT.read_text(encoding="utf-8"), "--", *args],
                              capture_output=True, text=True, env=env)

    def _installed(self, tag: str, marker: str = "x") -> Path:
        folder = self.tools / "citygml-hub" / tag / "program"
        folder.mkdir(parents=True)
        (folder / "hub.py").write_text(f"print('{marker}')")
        return folder

    def test_first_run_installs_the_latest_release_and_hands_over(self):
        r = self.run_script("4dcitygml/sample-munich-station")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((self.tools / "citygml-hub" / "hub-v1.3.0" / "program" / "hub.py").is_file())
        self.assertIn("EXEC hub-v1.3.0 4dcitygml/sample-munich-station", r.stdout)
        self.assertTrue((self.tools / "citygml.sh").is_file())                                        # self-copied for the icon
        self.assertEqual(oct((self.tools / "citygml.sh").stat().st_mode & 0o777), "0o755")

    def test_digest_mismatch_installs_nothing(self):
        latest_json(self.rel, "hub-v1.3.0", "deadbeef")
        r = self.run_script("o/r")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("SHA-256", r.stderr)
        self.assertFalse((self.tools / "citygml-hub").exists() and any((self.tools / "citygml-hub").glob("hub-v*")))

    def test_second_run_uses_newest_installed_without_network(self):
        self.run_script("o/r")
        (self.tools / "citygml-hub" / "hub-v1.4.0" / "program").mkdir(parents=True)
        (self.tools / "citygml-hub" / "hub-v1.4.0" / "program" / "hub.py").write_text("print('new')")
        r = self.run_script("o/r", CITYGML_RELEASES_JSON="/nonexistent")      # API must not be needed
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("EXEC hub-v1.4.0 o/r", r.stdout)

    def _older_generation(self):
        """What a computer with hub-v1.0.x looks like: the flat layout the 1.0 zips used, and the
        version folder the 1.2.0 launcher made of it. Neither is this launcher's business."""
        hubs = self.tools / "citygml-hub"
        (hubs / "program").mkdir(parents=True)
        (hubs / "program" / "hub.py").write_text("print('old')")
        (hubs / "start-mac.command").write_text("old starter")
        (hubs / ".release-tag").write_text("hub-v1.0.2\n")
        (hubs / "hub-v1.1.0" / "program").mkdir(parents=True)
        (hubs / "hub-v1.1.0" / "program" / "hub.py").write_text("print('old')")
        return hubs

    def test_older_generation_is_left_in_place_and_the_latest_is_installed_next_to_it(self):
        hubs = self._older_generation()
        r = self.run_script("o/r")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("EXEC hub-v1.3.0 o/r", r.stdout)                        # not 1.1.0, not the flat 1.0.2
        self.assertTrue((hubs / "hub-v1.3.0" / "program" / "hub.py").is_file())
        for untouched in ("program/hub.py", "start-mac.command", ".release-tag", "hub-v1.1.0/program/hub.py"):
            self.assertTrue((hubs / untouched).is_file(), untouched)
        self.assertNotIn("Moved", r.stdout)

    def test_older_generation_without_network_fails_and_names_the_next_step(self):
        hubs = self._older_generation()
        r = self.run_script("o/r", CITYGML_RELEASES_JSON="/nonexistent")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("Check the internet connection", r.stderr)
        self.assertNotIn("EXEC", r.stdout)
        self.assertTrue((hubs / "program" / "hub.py").is_file())                # still untouched

    def test_self_updating_version_is_started_without_network(self):
        cur = self.tools / "citygml-hub" / "hub-v1.2.0" / "program"
        cur.mkdir(parents=True)
        (cur / "hub.py").write_text("print('cur')")
        r = self.run_script("o/r", CITYGML_RELEASES_JSON="/nonexistent")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("EXEC hub-v1.2.0 o/r", r.stdout)

    # ---- the one-line command run again (2026-09-11): it updates, the icon does not ----

    def test_one_line_command_run_again_installs_the_newer_release(self):
        self._installed("hub-v1.2.0", "cur")
        latest_json(self.rel, "hub-v1.4.0", self.sha)
        r = self.run_one_line("o/r")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("EXEC hub-v1.4.0 o/r", r.stdout)
        self.assertIn("Updated the editing tools: hub-v1.4.0 installed next to hub-v1.2.0", r.stdout)
        self.assertTrue((self.tools / "citygml-hub" / "hub-v1.4.0" / "program" / "hub.py").is_file())
        self.assertTrue((self.tools / "citygml-hub" / "hub-v1.2.0" / "program" / "hub.py").is_file())  # left in place

    def test_one_line_command_when_up_to_date_downloads_nothing(self):
        self._installed("hub-v1.3.0", "cur")
        r = self.run_one_line("o/r", CITYGML_ASSET_FILE="/nonexistent")       # a download would fail
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("EXEC hub-v1.3.0 o/r", r.stdout)
        self.assertIn("up to date (hub-v1.3.0)", r.stdout)

    def test_one_line_command_without_network_starts_the_installed_version(self):
        self._installed("hub-v1.3.0", "cur")
        r = self.run_one_line("o/r", CITYGML_RELEASES_JSON="/nonexistent")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("EXEC hub-v1.3.0 o/r", r.stdout)
        self.assertIn("Could not check for a newer version; starting the installed hub-v1.3.0", r.stdout)

    def test_one_line_command_without_network_and_nothing_installed_fails(self):
        r = self.run_one_line("o/r", CITYGML_RELEASES_JSON="/nonexistent")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("Check the internet connection", r.stderr)
        self.assertNotIn("EXEC", r.stdout)

    def test_launcher_run_from_a_file_does_not_look_for_updates(self):
        # the desktop icon runs the copy in the tools folder: what is installed starts, the hub
        # announces newer versions itself
        self._installed("hub-v1.2.0", "cur")
        latest_json(self.rel, "hub-v1.4.0", self.sha)
        r = self.run_script("o/r")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("EXEC hub-v1.2.0 o/r", r.stdout)
        self.assertFalse((self.tools / "citygml-hub" / "hub-v1.4.0").exists())

    def test_release_source_defaults_are_stable_and_overridable(self):
        # Installed launchers (copies of this script) keep working: with nothing set, the
        # script names the production repository exactly as before; CITYGML_TOOLS_REPO
        # redirects both the self-update URL and the releases API (development copies).
        defs = 'eval "$(sed -n "/^TOOLS_REPO=/,/^RELEASES_API=/p" "$0")"; echo "$SELF_URL"; echo "$RELEASES_API"'
        clean = {k: v for k, v in os.environ.items()
                 if k not in ("CITYGML_TOOLS_REPO", "CITYGML_RELEASES_API", "CITYGML_INSTALLER_URL")}
        out = subprocess.run(["bash", "-c", defs, str(SCRIPT)], capture_output=True, text=True, env=clean).stdout.split()
        self.assertEqual(out, ["https://github.com/4dcitygml/tools/releases/latest/download/citygml.sh",
                               "https://api.github.com/repos/4dcitygml/tools/releases/latest"])
        out = subprocess.run(["bash", "-c", defs, str(SCRIPT)], capture_output=True, text=True,
                             env=dict(clean, CITYGML_TOOLS_REPO="o/r")).stdout.split()
        self.assertEqual(out, ["https://github.com/o/r/releases/latest/download/citygml.sh",
                               "https://api.github.com/repos/o/r/releases/latest"])
        ps1 = (SCRIPT.parent / "citygml.ps1").read_text(encoding="utf-8")
        self.assertIn('$toolsRepo = if ($env:CITYGML_TOOLS_REPO) { $env:CITYGML_TOOLS_REPO } else { "4dcitygml/tools" }', ps1)
        self.assertIn('github.com/$toolsRepo/releases/latest/download/citygml.ps1', ps1)
        self.assertIn('api.github.com/repos/$toolsRepo/releases/latest', ps1)

    def test_a_latest_release_that_is_no_hub_release_is_refused(self):
        for tag, extra in (("tools-v1.3.0", {}), ("hub-v1.3.0", {"draft": True})):
            latest_json(self.rel, tag, self.sha, **extra)
            r = self.run_script("o/r")
            self.assertNotEqual(r.returncode, 0, tag)
            self.assertNotIn("EXEC", r.stdout)

    # ---- the bootstrap at install-v1 (W8): it fetches the latest release's installer and runs it ----

    def run_bootstrap(self, *args, **env_over):
        env = dict(os.environ, HOME=str(self.home), CITYGML_TOOLS_DIR=str(self.tools), CITYGML_RELEASES_JSON=str(self.rel),
                   CITYGML_ASSET_FILE=str(self.asset), CITYGML_NO_EXEC="1", LANG="en_US.UTF-8",
                   CITYGML_INSTALLER_URL=SCRIPT.as_uri())
        env.update(env_over)
        return subprocess.run(["bash", "-c", BOOTSTRAP.read_text(encoding="utf-8"), "--", *args],
                              capture_output=True, text=True, env=env)

    def test_the_bootstrap_runs_the_installer_as_the_one_line_command(self):
        self._installed("hub-v1.2.0", "cur")
        r = self.run_bootstrap("o/r")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Updated the editing tools: hub-v1.3.0 installed next to hub-v1.2.0", r.stdout)   # it updates
        self.assertIn("EXEC hub-v1.3.0 o/r", r.stdout)

    def test_the_bootstrap_names_a_failed_download(self):
        r = self.run_bootstrap("o/r", CITYGML_INSTALLER_URL=(self.tmp / "missing.sh").as_uri())
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("Could not download the installer", r.stderr)

    def test_default_city_follows_the_language(self):
        for lang, city in (("ja_JP.UTF-8", "sample-tokyo-station"), ("de_DE.UTF-8", "sample-munich-station"), ("en_US.UTF-8", "sample-newyork-station")):
            r = self.run_script(LANG=lang)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn(f"4dcitygml/{city}", r.stdout, lang)
            self.assertIn("practice city", r.stdout)

    def test_fetch_latest_installs_next_to_the_running_version_and_prints_the_tag(self):
        r = self.run_script("--fetch-latest")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip().splitlines()[-1], "hub-v1.3.0")
        self.assertTrue((self.tools / "citygml-hub" / "hub-v1.3.0" / "program" / "hub.py").is_file())
        self.assertNotIn("EXEC", r.stdout)                                                          # nothing started
        # already installed: the tag is printed without a download
        r = self.run_script("--fetch-latest", CITYGML_ASSET_FILE="/nonexistent")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip().splitlines()[-1], "hub-v1.3.0")

    def test_missing_digest_is_refused(self):
        rel = json.loads(self.rel.read_text(encoding="utf-8"))
        for a in rel["assets"]:
            a.pop("digest", None)
        self.rel.write_text(json.dumps(rel), encoding="utf-8")
        r = self.run_script("o/r")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("digest", r.stderr)
        self.assertFalse((self.tools / "citygml-hub").exists() and any((self.tools / "citygml-hub").glob("hub-v*")))

    def test_bad_city_argument_is_rejected(self):
        r = self.run_script("tokyo")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("owner/repo", r.stderr)

    def test_shell_syntax(self):
        for script in (SCRIPT, BOOTSTRAP):
            self.assertEqual(subprocess.run(["bash", "-n", str(script)], capture_output=True).returncode, 0, script)


if __name__ == "__main__":
    unittest.main()
