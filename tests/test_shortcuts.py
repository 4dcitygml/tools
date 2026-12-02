#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""tools/shortcuts.py: desktop launchers embed the city id and the per-user tools
folder only — never the clone's path — so they work wherever they are moved."""
from __future__ import annotations

import os
import plistlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.citygml import PNG_1PX
from tests.machine import only_on, require
from tests.support import TempHome, load_app, runtime

sc = load_app("shortcuts", "tools/shortcuts.py")


class TestNames(unittest.TestCase):
    def test_safe_name_keeps_scripts_and_drops_separators(self):
        self.assertEqual(sc.safe_name("東京駅デモ"), "東京駅デモ")
        self.assertEqual(sc.safe_name("Demo: Tokio/Station"), "Demo Tokio Station")
        self.assertEqual(sc.safe_name(""), "CityGML")


class TestLauncherCopy(unittest.TestCase):
    def test_ensure_launcher_copies_from_bundle_once(self):
        with TempHome() as home, tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "program"; bundle.mkdir()
            (bundle / runtime.LAUNCHER_NAME).write_text("#!/bin/bash\necho hi\n")
            with patch.object(runtime, "SHARED_DIR", bundle):
                target = sc.ensure_launcher()
                self.assertEqual(target, home / "Documents" / "citygml-tools" / runtime.LAUNCHER_NAME)
                self.assertTrue(target.is_file())
                target.write_text("customized")
                sc.ensure_launcher()
            self.assertEqual(target.read_text(), "customized")   # a source tree never overwrites

    def test_installed_version_refreshes_a_stale_launcher(self):
        with TempHome() as home, tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "program"; bundle.mkdir()
            (bundle / runtime.LAUNCHER_NAME).write_text("#!/bin/bash\necho new\n")
            target = home / "Documents" / "citygml-tools" / runtime.LAUNCHER_NAME
            target.parent.mkdir(parents=True)
            target.write_text("#!/bin/bash\necho old\n")            # the copy of an earlier version
            with patch.object(runtime, "SHARED_DIR", bundle), patch.dict(os.environ, {"CITYGML_HUB_TAG": "hub-v1.3.0"}):
                self.assertEqual(sc.ensure_launcher(), target)
            self.assertEqual(target.read_text(), "#!/bin/bash\necho new\n")   # kept in line with the installed version


@only_on("macos", "a macOS .app bundle")
class TestMacApp(unittest.TestCase):
    def test_bundle_embeds_city_not_clone_path(self):
        with TempHome() as tmp:
            tools = runtime.tools_dir()
            tools.mkdir(parents=True)
            app = sc.create_mac_app(tools, "東京駅デモ", "4dcitygml/sample-tokyo-station", logo=None, sign=False)
            self.assertEqual(app.name, "東京駅デモ.app")
            script = (app / "Contents" / "MacOS" / "launch").read_text()
            self.assertIn("4dcitygml/sample-tokyo-station", script)
            self.assertIn('"$HOME/Documents/citygml-tools/citygml.sh"', script)   # resolved at run time
            self.assertNotIn(str(tmp), script)                                      # no absolute machine path
            info = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
            self.assertEqual(info["CFBundleExecutable"], "launch")
            self.assertEqual(info["CFBundleName"], "東京駅デモ")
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

if __name__ == "__main__":
    unittest.main()
