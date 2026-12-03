#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""install/release/citygml.sh: the installer / per-user launcher (macOS), and install/citygml.sh,
the one-line command's bootstrap that fetches it from the latest hub release.

Runs the real script with the test hooks (no network): a fake releases payload and
a local asset stand in for the GitHub API and the download, and the launcher's loop runs
tests/fixtures/stand_in_hub.py as the installed program/hub.py (it prints STAND-IN <tag> <arguments>)."""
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
STAND_IN = (REPO_ROOT / "tests" / "fixtures" / "stand_in_hub.py").read_text(encoding="utf-8")


def make_asset(path: Path) -> str:
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("citygml-hub/READ-ME-FIRST.html", "<p>x</p>")
        z.writestr("citygml-hub/program/hub.py", STAND_IN)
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

    def run_script(self, *args, script=SCRIPT, cwd=None, **env_over):
        env = dict(os.environ, HOME=str(self.home), CITYGML_TOOLS_DIR=str(self.tools), CITYGML_RELEASES_JSON=str(self.rel),
                   CITYGML_ASSET_FILE=str(self.asset), LANG="en_US.UTF-8")
        env.update(env_over)
        return subprocess.run(["bash", str(script), *args], capture_output=True, text=True, env=env, cwd=cwd)

    def run_one_line(self, *args, **env_over):
        """The README's one-line command: the script text runs through `bash -c`, so no file
        stands behind it (BASH_SOURCE is empty), exactly as with curl."""
        env = dict(os.environ, HOME=str(self.home), CITYGML_TOOLS_DIR=str(self.tools), CITYGML_RELEASES_JSON=str(self.rel),
                   CITYGML_ASSET_FILE=str(self.asset), LANG="en_US.UTF-8")
        env.update(env_over)
        return subprocess.run(["bash", "-c", SCRIPT.read_text(encoding="utf-8"), "--", *args],
                              capture_output=True, text=True, env=env)

    def _installed(self, tag: str) -> Path:
        folder = self.tools / "citygml-hub" / tag / "program"
        folder.mkdir(parents=True)
        (folder / "hub.py").write_text(STAND_IN, encoding="utf-8")
        return folder

    def _restart_once(self, newer: str, code: int) -> None:
        """The stand-in's next run copies its version folder to `newer` and ends with `code`; the copy ends with 0."""
        (self.tools / "citygml-hub" / "restart-once").write_text(f"{newer} {code}", encoding="utf-8")

    @staticmethod
    def runs(r) -> list:
        return [line for line in r.stdout.splitlines() if line.startswith("STAND-IN ")]

    def test_exit_code_75_starts_the_newest_installed_version_again(self):
        self._installed("hub-v1.3.0")
        self._restart_once("hub-v1.4.0", 75)
        r = self.run_script("o/r")
        self.assertEqual((r.returncode, self.runs(r)), (0, ["STAND-IN hub-v1.3.0 --city o/r", "STAND-IN hub-v1.4.0 --city o/r"]), r.stderr)

    def test_any_other_exit_code_ends_the_launcher_with_it(self):
        self._installed("hub-v1.3.0")
        self._restart_once("hub-v1.4.0", 1)
        r = self.run_script("o/r")
        self.assertEqual((r.returncode, self.runs(r)), (1, ["STAND-IN hub-v1.3.0 --city o/r"]), r.stderr)

    def test_first_run_installs_the_latest_release_and_hands_over(self):
        r = self.run_script("4dcitygml/sample-munich-station")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((self.tools / "citygml-hub" / "hub-v1.3.0" / "program" / "hub.py").is_file())
        self.assertEqual(self.runs(r), ["STAND-IN hub-v1.3.0 --city 4dcitygml/sample-munich-station"])
        self.assertFalse((self.tools / "citygml.sh").exists(), "the launcher copies nothing: the hub writes that copy")

    def test_digest_mismatch_installs_nothing(self):
        latest_json(self.rel, "hub-v1.3.0", "deadbeef")
        r = self.run_script("o/r")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("SHA-256", r.stderr)
        self.assertFalse((self.tools / "citygml-hub").exists() and any((self.tools / "citygml-hub").glob("hub-v*")))

    def test_second_run_uses_newest_installed_without_network(self):
        self.run_script("o/r")
        self._installed("hub-v1.4.0")
        r = self.run_script("o/r", CITYGML_RELEASES_JSON="/nonexistent")      # API must not be needed
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("STAND-IN hub-v1.4.0 --city o/r", r.stdout)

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
        self.assertIn("STAND-IN hub-v1.3.0 --city o/r", r.stdout)                        # not 1.1.0, not the flat 1.0.2
        self.assertTrue((hubs / "hub-v1.3.0" / "program" / "hub.py").is_file())
        for untouched in ("program/hub.py", "start-mac.command", ".release-tag", "hub-v1.1.0/program/hub.py"):
            self.assertTrue((hubs / untouched).is_file(), untouched)
        self.assertNotIn("Moved", r.stdout)

    def test_older_generation_without_network_fails_and_names_the_next_step(self):
        hubs = self._older_generation()
        r = self.run_script("o/r", CITYGML_RELEASES_JSON="/nonexistent")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("Check the internet connection", r.stderr)
        self.assertEqual(self.runs(r), [])
        self.assertTrue((hubs / "program" / "hub.py").is_file())                # still untouched

    def test_self_updating_version_is_started_without_network(self):
        self._installed("hub-v1.2.0")
        r = self.run_script("o/r", CITYGML_RELEASES_JSON="/nonexistent")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("STAND-IN hub-v1.2.0 --city o/r", r.stdout)

    # ---- the one-line command run again (2026-09-11): it updates, the icon does not ----

    def test_one_line_command_run_again_installs_the_newer_release(self):
        self._installed("hub-v1.2.0")
        latest_json(self.rel, "hub-v1.4.0", self.sha)
        r = self.run_one_line("o/r")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("STAND-IN hub-v1.4.0 --city o/r", r.stdout)
        self.assertIn("Updated the editing tools: hub-v1.4.0 installed next to hub-v1.2.0", r.stdout)
        self.assertTrue((self.tools / "citygml-hub" / "hub-v1.4.0" / "program" / "hub.py").is_file())
        self.assertTrue((self.tools / "citygml-hub" / "hub-v1.2.0" / "program" / "hub.py").is_file())  # left in place

    def test_one_line_command_when_up_to_date_downloads_nothing(self):
        self._installed("hub-v1.3.0")
        r = self.run_one_line("o/r", CITYGML_ASSET_FILE="/nonexistent")       # a download would fail
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("STAND-IN hub-v1.3.0 --city o/r", r.stdout)
        self.assertIn("up to date (hub-v1.3.0)", r.stdout)

    def test_one_line_command_without_network_starts_the_installed_version(self):
        self._installed("hub-v1.3.0")
        r = self.run_one_line("o/r", CITYGML_RELEASES_JSON="/nonexistent")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("STAND-IN hub-v1.3.0 --city o/r", r.stdout)
        self.assertIn("Could not check for a newer version; starting the installed hub-v1.3.0", r.stdout)

    def test_one_line_command_without_network_and_nothing_installed_fails(self):
        r = self.run_one_line("o/r", CITYGML_RELEASES_JSON="/nonexistent")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("Check the internet connection", r.stderr)
        self.assertEqual(self.runs(r), [])

    def _github_answers(self, status: int, headers: str):
        """A curl on PATH that answers the release lookup with this status and these headers (no network)."""
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir(exist_ok=True)
        curl = bin_dir / "curl"
        curl.write_text("#!/bin/bash\n"
                        'while [ $# -gt 0 ]; do case "$1" in -D) head="$2"; shift;; -o) out="$2"; shift;; esac; shift; done\n'
                        f"printf 'HTTP/2 {status}\\r\\n{headers}\\r\\n' > \"$head\"\n"
                        "printf '{\"message\": \"refused\"}' > \"$out\"\n"
                        f"printf '{status}'\n", encoding="utf-8")
        curl.chmod(0o755)
        return self.run_script("o/r", CITYGML_RELEASES_JSON="", TZ="UTC", PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}")

    def test_githubs_limit_on_anonymous_requests_is_named_not_the_connection(self):
        # 1767225600 is 2026-01-01 00:00 UTC
        r = self._github_answers(403, "x-ratelimit-remaining: 0\\r\\nx-ratelimit-reset: 1767225600\\r\\n")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("GitHub limits how often it answers requests without an account. Try again after 00:00.", r.stderr)
        self.assertNotIn("internet connection", r.stderr)
        self.assertEqual(self.runs(r), [])
        r = self._github_answers(429, "retry-after: 60\\r\\n")
        self.assertIn("GitHub limits how often it answers requests without an account. Try again later.", r.stderr)
        r = self._github_answers(403, "x-ratelimit-remaining: 12\\r\\n")    # a refusal that is no limit
        self.assertIn("Check the internet connection", r.stderr)
        self.assertNotIn("GitHub limits", r.stderr)

    def test_the_python3_stub_of_a_mac_without_command_line_tools_gets_the_friendly_message(self):
        bin_dir = self.tmp / "stub"
        bin_dir.mkdir()
        stub = bin_dir / "python3"     # /usr/bin/python3 without Command Line Tools: found, but runs nothing
        stub.write_text("#!/bin/sh\necho 'xcrun: error: invalid active developer path' >&2\nexit 1\n", encoding="utf-8")
        stub.chmod(0o755)
        r = subprocess.run(["/bin/bash", str(SCRIPT), "o/r"], capture_output=True, text=True,
                           env={"HOME": str(self.home), "PATH": str(bin_dir), "CITYGML_TOOLS_DIR": str(self.tools)})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("python3 was not found. Install Apple's Command Line Tools (xcode-select --install)", r.stderr)
        self.assertNotIn("xcrun", r.stderr)
        self.assertFalse(self.tools.exists(), "nothing is written before the check")

    def test_launcher_run_from_a_file_does_not_look_for_updates(self):
        # the desktop icon runs the copy in the tools folder: what is installed starts, the hub
        # announces newer versions itself
        self._installed("hub-v1.2.0")
        latest_json(self.rel, "hub-v1.4.0", self.sha)
        r = self.run_script("o/r")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("STAND-IN hub-v1.2.0 --city o/r", r.stdout)
        self.assertFalse((self.tools / "citygml-hub" / "hub-v1.4.0").exists())


    def test_release_source_defaults_are_stable_and_overridable(self):
        # Installed launchers (copies of this script) keep working: with nothing set, the
        # script names the production repository exactly as before; CITYGML_TOOLS_REPO
        # redirects the releases API (development copies).
        defs = 'eval "$(sed -n "/^TOOLS_REPO=/,/^RELEASES_API=/p" "$0")"; echo "$RELEASES_API"'
        clean = {k: v for k, v in os.environ.items()
                 if k not in ("CITYGML_TOOLS_REPO", "CITYGML_RELEASES_API", "CITYGML_INSTALLER_URL")}
        out = subprocess.run(["bash", "-c", defs, str(SCRIPT)], capture_output=True, text=True, env=clean).stdout.split()
        self.assertEqual(out, ["https://api.github.com/repos/4dcitygml/tools/releases/latest"])
        out = subprocess.run(["bash", "-c", defs, str(SCRIPT)], capture_output=True, text=True,
                             env=dict(clean, CITYGML_TOOLS_REPO="o/r")).stdout.split()
        self.assertEqual(out, ["https://api.github.com/repos/o/r/releases/latest"])
        ps1 = (SCRIPT.parent / "citygml.ps1").read_text(encoding="utf-8")
        self.assertIn('$toolsRepo = if ($env:CITYGML_TOOLS_REPO) { $env:CITYGML_TOOLS_REPO } else { "4dcitygml/tools" }', ps1)
        self.assertIn('api.github.com/repos/$toolsRepo/releases/latest', ps1)

    def test_a_latest_release_that_is_no_hub_release_is_refused(self):
        for tag, extra in (("tools-v1.3.0", {}), ("hub-v1.3.0", {"draft": True})):
            latest_json(self.rel, tag, self.sha, **extra)
            r = self.run_script("o/r")
            self.assertNotEqual(r.returncode, 0, tag)
            self.assertEqual(self.runs(r), [])

    # ---- the bootstrap at install-v1 (W8): it fetches the latest release's installer and runs it ----

    def run_bootstrap(self, *args, **env_over):
        env = dict(os.environ, HOME=str(self.home), CITYGML_TOOLS_DIR=str(self.tools), CITYGML_RELEASES_JSON=str(self.rel),
                   CITYGML_ASSET_FILE=str(self.asset), LANG="en_US.UTF-8",
                   CITYGML_INSTALLER_URL=SCRIPT.as_uri())
        env.update(env_over)
        return subprocess.run(["bash", "-c", BOOTSTRAP.read_text(encoding="utf-8"), "--", *args],
                              capture_output=True, text=True, env=env)

    def test_the_bootstrap_runs_the_installer_as_the_one_line_command(self):
        self._installed("hub-v1.2.0")
        r = self.run_bootstrap("o/r")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Updated the editing tools: hub-v1.3.0 installed next to hub-v1.2.0", r.stdout)   # it updates
        self.assertIn("STAND-IN hub-v1.3.0 --city o/r", r.stdout)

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
        self.assertEqual(self.runs(r), [])                                                          # nothing started
        # already installed: the tag is printed without a download
        r = self.run_script("--fetch-latest", CITYGML_ASSET_FILE="/nonexistent")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip().splitlines()[-1], "hub-v1.3.0")

    def test_fetch_latest_reads_a_file_url_answer_as_the_release_workflow_does(self):
        """.github/workflows/release-hub.yml (macos-zip) hands the API's answer as a file:// URL: curl reports
        http_code 000 and succeeds, which counts as an answer; a file that is not there is still a failure."""
        r = self.run_script("--fetch-latest", CITYGML_RELEASES_JSON="", CITYGML_RELEASES_API=self.rel.as_uri())
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip().splitlines()[-1], "hub-v1.3.0")
        r = self.run_script("--fetch-latest", CITYGML_RELEASES_JSON="", CITYGML_RELEASES_API=(self.tmp / "none.json").as_uri())
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("Could not reach GitHub", r.stderr)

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
        r = self.run_script("sample-city")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("owner/repo", r.stderr)

    def test_shell_syntax(self):
        for script in (SCRIPT, BOOTSTRAP):
            self.assertEqual(subprocess.run(["bash", "-n", str(script)], capture_output=True).returncode, 0, script)


if __name__ == "__main__":
    unittest.main()
