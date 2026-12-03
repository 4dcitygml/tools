#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""tools/shortcuts.py: the city's app (a macOS .app in ~/Applications, a Windows Start menu entry) embeds
the city id and the per-user tools folder only — never the clone's path — so it works wherever it is moved."""
from __future__ import annotations

import io
import os
import plistlib
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

from tests.citygml import PNG_1PX
from tests.machine import only_on, require
from tests.support import TempHome, load_app, runtime

sc = load_app("shortcuts", "tools/shortcuts.py")


class TestNames(unittest.TestCase):
    def test_safe_name_keeps_scripts_and_drops_separators(self):
        self.assertEqual(sc.safe_name("Δοκιμή"), "Δοκιμή")
        self.assertEqual(sc.safe_name("Demo: Beispiel/Station"), "Demo Beispiel Station")
        self.assertEqual(sc.safe_name(""), "CityGML")


class TestLauncherCopy(unittest.TestCase):
    def test_ensure_launcher_copies_from_bundle_once(self):
        with TempHome() as home, tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "program"; bundle.mkdir()
            (bundle / runtime.LAUNCHER_NAME).write_text("#!/bin/bash\necho hi\n")
            with patch.object(runtime, "SHARED_DIR", bundle):
                self.assertTrue(sc.ensure_launcher(), "written: there was none")
                target = home / "Documents" / "citygml-tools" / runtime.LAUNCHER_NAME
                self.assertTrue(target.is_file())
                target.write_text("customized")
                self.assertFalse(sc.ensure_launcher(), "a source tree never overwrites")
            self.assertEqual(target.read_text(), "customized")   # a source tree never overwrites

    def test_installed_version_refreshes_a_stale_launcher(self):
        with TempHome() as home, tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "program"; bundle.mkdir()
            (bundle / runtime.LAUNCHER_NAME).write_text("#!/bin/bash\necho new\n")
            target = home / "Documents" / "citygml-tools" / runtime.LAUNCHER_NAME
            target.parent.mkdir(parents=True)
            target.write_text("#!/bin/bash\necho old\n")            # the copy of an earlier version
            with patch.object(runtime, "SHARED_DIR", bundle), patch.dict(os.environ, {"CITYGML_HUB_TAG": "hub-v1.3.0"}):
                self.assertTrue(sc.ensure_launcher(), "rewritten: it differed")
                self.assertFalse(sc.ensure_launcher(), "equal now: not written again")
            self.assertEqual(target.read_text(), "#!/bin/bash\necho new\n")   # kept in line with the installed version


    def test_a_failed_write_leaves_no_temporary_file_and_the_old_copy(self):
        with TempHome() as home, tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "program"; bundle.mkdir()
            (bundle / runtime.LAUNCHER_NAME).write_text("#!/bin/bash\necho new\n")
            target = home / "Documents" / "citygml-tools" / runtime.LAUNCHER_NAME
            target.parent.mkdir(parents=True)
            target.write_text("#!/bin/bash\necho old\n")
            real_unlink = Path.unlink
            for unlink_fails in (False, True):
                def unlink(path, *a, **k):
                    if unlink_fails:
                        raise PermissionError("the temporary file cannot go either")
                    return real_unlink(path, *a, **k)
                with patch.object(runtime, "SHARED_DIR", bundle), patch.dict(os.environ, {"CITYGML_HUB_TAG": "hub-v1.3.0"}), \
                        patch.object(sc.os, "replace", side_effect=OSError("launcher in use")), patch.object(Path, "unlink", unlink):
                    with self.assertRaisesRegex(OSError, "launcher in use", msg=f"unlink fails: {unlink_fails}"):
                        sc.ensure_launcher()
                left = sorted(p.name for p in target.parent.iterdir())
                self.assertEqual(target.read_text(), "#!/bin/bash\necho old\n", "the old copy stays")
                if not unlink_fails:
                    self.assertEqual(left, [runtime.LAUNCHER_NAME], "the temporary file was removed")


class TestHandOverCommand(unittest.TestCase):
    """Windows: the hand-over and the city's Start menu entry run the launcher copy as the one-line command runs the
    installer, as a scriptblock, so a machine policy for script files does not refuse them; -FromCopy makes the run a
    start from the file (what is installed starts, a download only when nothing is)."""

    def test_the_copy_runs_as_a_scriptblock_with_its_values_quoted(self):
        with TempHome(), patch.object(runtime, "WINDOWS", True):
            launcher = runtime.launcher_path()
            cmd = sc.hand_over_command("it's/city")
        self.assertEqual(cmd, ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
                               f"& ([scriptblock]::Create((Get-Content -Raw -LiteralPath {sc.ps_quote(launcher)}))) "
                               "'it''s/city' -FromCopy; exit $LASTEXITCODE"])
        self.assertNotIn("-File", cmd)
        self.assertNotIn('"', cmd[-1], "no double quote for the Windows command line to escape")

    def test_the_start_menu_entry_runs_the_hand_over_command(self):
        seen = []
        with TempHome(), patch.object(runtime, "WINDOWS", True), \
                patch.object(sc.subprocess, "run", lambda cmd, **kw: seen.append(cmd[-1])):
            lnk = sc.create_windows_shortcut(runtime.tools_dir(), "Demo", "it's/city")
            args = subprocess.list2cmdline(sc.hand_over_command("it's/city")[1:])
        self.assertEqual(len(seen), 1, "no logo: one PowerShell run, the shortcut")
        self.assertIn(f"$s = $ws.CreateShortcut({sc.ps_quote(lnk)}); ", seen[0])
        self.assertIn("$s.TargetPath = 'powershell.exe'; ", seen[0])
        self.assertIn(f"$s.Arguments = {sc.ps_quote(args)}; ", seen[0],
                      "the entry's arguments are hand_over_command's, as the Windows command line of the hand-over")
        self.assertNotIn("-File", seen[0])
        self.assertIn("-FromCopy", args)

    def test_the_launcher_starts_what_is_installed_when_run_from_the_copy(self):
        text = (Path(__file__).resolve().parent.parent / "install" / "release" / "citygml.ps1").read_text(encoding="utf-8")
        self.assertIn("[switch]$FromCopy", text)
        self.assertIn("$oneLine = -not $PSCommandPath -and -not $FromCopy", text)
        self.assertTrue(text.isascii(), "the shipped launcher is ASCII")


RECORD = "#!/bin/bash\nprintf '%s\\0' \"$@\" > \"$0.args\"\n"   # a stub that keeps its arguments


def _recorded(stub: Path) -> list:
    return Path(str(stub) + ".args").read_text(encoding="utf-8").split("\0")[:-1]


@only_on("macos", "a macOS .app bundle run through open and Terminal")
class TestMacLaunchRuns(unittest.TestCase):
    """Production 2026-12-02: the launch script of hubs up to v3.2.0 ran the city as a command and
    told Terminal to run an empty script; its test only read the text. Here the generated scripts
    RUN: the bundle's executable with a stub `open` on PATH (it must hand Terminal the bundle's
    start.command through LaunchServices, no Apple Events), then that start.command, as Terminal
    runs it, with a stub launcher: it must start the launcher with the city and nothing else."""

    def _run(self, home: Path, city: str) -> Path:
        home.mkdir()
        with patch.dict(os.environ, {"HOME": str(home)}):
            return self._run_in(home, city)

    def _run_in(self, home: Path, city: str) -> Path:
        stubs = home / "stubs"; stubs.mkdir()
        (stubs / "open").write_text(RECORD); (stubs / "open").chmod(0o755)
        launcher = runtime.launcher_path()
        launcher.parent.mkdir(parents=True, exist_ok=True)
        launcher.write_text(RECORD); launcher.chmod(0o755)
        app = sc.create_mac_app(launcher.parent, "Δοκιμή", city, logo=None, sign=False)
        exe, start = app / "Contents" / "MacOS" / "launch", app / "Contents" / "Resources" / sc.START
        for script in (exe, start):
            self.assertNotIn("osascript", script.read_text())
            if launcher.is_relative_to(home):
                self.assertNotIn(str(home), script.read_text())    # resolved from $HOME at run time
        env = {"PATH": f"{stubs}:/usr/bin:/bin", "HOME": str(home)}
        subprocess.run([str(exe)], env=env, check=True, timeout=30)
        opened = _recorded(stubs / "open")
        self.assertEqual(opened[:2], ["-a", "Terminal"], opened)
        self.assertEqual(len(opened), 3, opened)
        self.assertEqual(Path(opened[2]).resolve(), start.resolve(), opened)
        self.assertTrue(os.access(start, os.X_OK), "Terminal runs a .command only when it is executable")
        subprocess.run([str(start)], env=env, check=True, timeout=30)     # what Terminal runs (its #! line)
        self.assertEqual(_recorded(launcher), [city], start.read_text())
        return start

    def test_the_icon_starts_the_launcher_with_the_city(self):
        with TempHome() as tmp:
            start = self._run(tmp / "a home", "4dcitygml/sample-city")   # a space in $HOME
            self.assertIn('"$HOME"/Documents/citygml-tools/citygml.sh', start.read_text())

    def test_a_tools_folder_outside_home_with_a_space(self):
        with TempHome() as tmp, patch.dict(os.environ, {"CITYGML_TOOLS_DIR": str(tmp / "x" / "my tools")}):
            self._run(tmp / "h", "o/r")


@only_on("macos", "a macOS .app bundle")
class TestMacApp(unittest.TestCase):
    def test_bundle_metadata(self):
        with TempHome():
            tools = runtime.tools_dir(); tools.mkdir(parents=True)
            app = sc.create_mac_app(tools, "Δοκιμή", "4dcitygml/sample-city", logo=None, sign=False)
            self.assertEqual(app.name, "Δοκιμή.app")
            info = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
            self.assertEqual(info["CFBundleExecutable"], "launch")
            self.assertEqual((info["CFBundleVersion"], info["CFBundleShortVersionString"]), ("2", "2.0"))   # "1" / "1.0": the icons
            # hubs made before; older.remove_old_icons asks Spotlight for kMDItemVersion "1.0" and moves those to the trash unread
            self.assertEqual(info["CFBundleName"], "Δοκιμή")
            self.assertNotIn("CFBundleIconFile", info)                              # no logo given → no icon, still valid

    def test_bundle_gets_an_icon_from_a_png_logo(self):
        require("sips"), require("iconutil")
        with TempHome() as tmp:
            logo = tmp / "logo.png"
            logo.write_bytes(PNG_1PX)   # a minimal valid PNG (1x1) is enough for sips to scale
            tools = runtime.tools_dir(); tools.mkdir(parents=True)
            app = sc.create_mac_app(tools, "Demo", "o/r", logo=logo, sign=False)
            info = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
            self.assertEqual(info.get("CFBundleIconFile"), "icon")
            self.assertTrue((app / "Contents" / "Resources" / "icon.icns").is_file())


class TestPowerShellValues(unittest.TestCase):
    """D-3c3: the city's display name and the logo path went into single-quoted PowerShell as
    they were, so a name with ' (config, changeable by a merged PR) ran code when the shortcut
    was made. Every value is a quoted PowerShell string now."""

    def test_a_quote_never_ends_the_string(self):
        import re
        evil = "x'; Remove-Item -Recurse y; #"   # the old code ran this (checked against it)
        self.assertEqual(sc.ps_quote(evil), "'x''; Remove-Item -Recurse y; #'")
        seen = []
        with tempfile.TemporaryDirectory() as d:
            logo = Path(d) / "it'; Remove-Item z; #.png"
            logo.write_bytes(b"\x89PNG")
            with patch.object(sc.runtime, "WINDOWS", True), \
                    patch.object(sc.subprocess, "run", lambda cmd, **kw: seen.append(cmd[-1])):
                sc.create_windows_shortcut(Path(d), evil, "city/repo", logo)
        self.assertEqual(len(seen), 2)   # the icon, the shortcut
        for command in seen:
            outside = re.sub(r"'(?:[^']|'')*'", "<s>", command)   # what PowerShell reads as code
            self.assertNotIn("Remove-Item", outside, command)

    def test_typographic_single_quotes_never_end_the_string_either(self):
        """PowerShell reads U+2018, U+2019, U+201A and U+201B as single quotes too (safe_name keeps them):
        "Fisherman\u2019s Wharf" broke the shortcut, a crafted name ran code."""
        import re
        quotes = "'\u2018\u2019\u201a\u201b"
        self.assertEqual(sc.ps_quote("Fisherman\u2019s Wharf"), "'Fisherman\u2019\u2019s Wharf'")
        for q in quotes:
            evil = f"x{q}; Remove-Item -Recurse y; #"
            self.assertEqual(sc.safe_name(evil), evil)   # the name reaches PowerShell as it is
            quoted = sc.ps_quote(evil)
            outside = re.sub(f"[{quotes}](?:[^{quotes}]|[{quotes}][{quotes}])*[{quotes}]", "<s>", quoted)
            self.assertEqual(outside, "<s>", f"U+{ord(q):04X}: {quoted}")


class TestRegister(unittest.TestCase):
    """The hub registers the city's app when it is missing: ~/Applications on macOS, the Start menu on Windows."""
    CITY = "4dcitygml/sample-city"

    def _register(self, windows: bool, made: list) -> "Path | None":
        def make(folder, name, city, logo):
            path = folder / f"{name}{'.lnk' if windows else '.app'}"
            path.mkdir()
            made.append((path, city, logo))
            return path
        meta = {"name": {"en": "Sample City", "el": "Δοκιμή"}, "lang": "el"}
        with patch.object(sc.runtime, "WINDOWS", windows), patch.object(sc.sys, "platform", "win32" if windows else "darwin"), \
                patch.object(sc.runtime, "clone_city", return_value=self.CITY), patch.object(sc.runtime, "city_meta", return_value=meta), \
                patch.object(sc.runtime, "city_logo", return_value=None), patch.object(sc, "ensure_launcher"), \
                patch.object(sc, "create_windows_shortcut" if windows else "create_mac_app", make):
            return sc.register(Path("clone"))

    def test_macos_applications_once(self):
        with TempHome() as home:
            made = []
            app = self._register(False, made)
            self.assertEqual(made, [(Path(home) / "Applications" / "Δοκιμή.app", self.CITY, None)])
            self.assertEqual(app, made[0][0])
            self.assertIsNone(self._register(False, made))            # it exists: nothing
            self.assertEqual(len(made), 1)

    def test_windows_start_menu_once(self):
        with TempHome() as home, patch.dict(os.environ, {"APPDATA": str(Path(home) / "Roaming")}):
            made = []
            self._register(True, made)
            self.assertEqual(made[0][0], Path(home) / "Roaming" / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Δοκιμή.lnk")
            self.assertIsNone(self._register(True, made))
            self.assertEqual(len(made), 1)

    def test_a_failure_is_logged_not_raised(self):
        with TempHome(), patch.object(sc.sys, "platform", "darwin"), patch.object(sc.runtime, "WINDOWS", False), \
                patch.object(sc.runtime, "clone_city", return_value=self.CITY), patch.object(sc.runtime, "city_meta", return_value={}), \
                patch.object(sc, "ensure_launcher", side_effect=OSError("disk full")), redirect_stderr(io.StringIO()) as err:
            self.assertIsNone(sc.register(Path("clone")))
        self.assertIn("disk full", err.getvalue())

    def test_a_failed_signature_is_logged(self):
        failed = subprocess.CompletedProcess([], 1, b"", b"no identity")
        with patch.object(sc.shutil, "which", return_value="/usr/bin/codesign"), patch.object(sc.subprocess, "run", return_value=failed), \
                redirect_stderr(io.StringIO()) as err:
            sc._sign(Path("/x/Sample City.app"))
        self.assertEqual(err.getvalue().strip(), "codesign Sample City.app returned 1: no identity")


if __name__ == "__main__":
    unittest.main()
