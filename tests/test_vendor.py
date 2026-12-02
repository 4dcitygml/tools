#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The bundled browser libraries (tools/vendor): every file is the one THIRD_PARTY_NOTICES.md records
(SHA-256), every recorded file is there, the hub serves them at /vendor/... with plain names only, and
no page of the tools loads a script, stylesheet or module from another site."""
from __future__ import annotations

import hashlib
import json
import re
import unittest
from pathlib import Path

from tests.support import REPO_ROOT, load_app, runtime

TOOLS = REPO_ROOT / "tools"
VENDOR = TOOLS / "vendor"
RECORDED = re.compile(r"`(tools/vendor/[^`]+)` `([0-9a-f]{64})`")


def recorded() -> "dict[str, str]":
    return dict(RECORDED.findall((REPO_ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")))


def vendor_files() -> "list[str]":
    return sorted(p.relative_to(REPO_ROOT).as_posix() for p in VENDOR.rglob("*") if p.is_file())


class TestVendorFilesAreTheRecordedOnes(unittest.TestCase):
    def test_every_file_is_recorded_and_every_recorded_file_is_there(self):
        self.assertTrue(vendor_files(), "tools/vendor is empty")
        self.assertEqual(sorted(recorded()), vendor_files(),
                         "the files under tools/vendor differ from the list in THIRD_PARTY_NOTICES.md")

    def test_every_file_has_the_recorded_sha256(self):
        wrong = {rel: (sha, hashlib.sha256((REPO_ROOT / rel).read_bytes()).hexdigest())
                 for rel, sha in recorded().items()
                 if (REPO_ROOT / rel).is_file() and hashlib.sha256((REPO_ROOT / rel).read_bytes()).hexdigest() != sha}
        self.assertEqual(wrong, {}, "file: (recorded SHA-256, actual SHA-256)")

    def test_every_package_carries_its_licence(self):
        for package in sorted(p for p in VENDOR.iterdir() if p.is_dir()):
            self.assertTrue((package / "LICENSE").is_file(), f"{package.name} has no LICENSE")


class TestTheHubServesThem(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = load_app("hub_vendor_test", "tools/hub/app.py")

    def row(self, path: str):
        return [p.pattern for verb, p, _, _ in self.hub.ROUTES
                if verb == "GET" and p.pattern.startswith("/vendor/") and p.fullmatch(path)]

    def test_every_vendor_file_has_a_route_and_a_media_type(self):
        types = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".png": "image/png"}
        for rel in vendor_files():
            if Path(rel).name == "LICENSE":
                continue
            self.assertTrue(self.row("/" + rel.removeprefix("tools/")), rel)
            self.assertEqual(runtime.CONTENT_TYPES.get(Path(rel).suffix), types[Path(rel).suffix], rel)

    def test_only_plain_names_below_vendor(self):
        for path in ("/vendor/../runtime.py", "/vendor/three-0.160.0/../../runtime.py", "/vendor/.hidden",
                     "/vendor/a/./b.js", "/vendor/a//b.js", "/vendor/", "/vendor/a%2F..%2Fb.js", "/vendor/a\\b.js"):
            self.assertEqual(self.row(path), [], path)


SCRIPT_SRC = re.compile(r"<script\b[^>]*\bsrc\s*=\s*[\"']?\s*(?:https?:)?//", re.I)
LINK_HREF = re.compile(r"<link\b[^>]*\bhref\s*=\s*[\"']?\s*(?:https?:)?//", re.I)
MODULE = re.compile(r"\bimport\b\s*(?:[^;'\"]*?\bfrom\s*)?\(?\s*[\"'](?:https?:)?//")
CSS_IMPORT = re.compile(r"@import\s+(?:url\()?\s*[\"']?(?:https?:)?//", re.I)
IMPORT_MAP = re.compile(r"<script\b[^>]*type\s*=\s*[\"']?importmap[\"']?[^>]*>(.*?)</script>", re.I | re.S)


class TestNoPageLoadsFromAnotherSite(unittest.TestCase):
    def test_no_script_stylesheet_or_module_from_an_address(self):
        found = []
        for p in sorted(TOOLS.rglob("*")):
            if not p.is_file() or p.suffix not in (".html", ".js", ".css") or VENDOR in p.parents:
                continue
            src = p.read_text(encoding="utf-8")
            for name, pattern in (("script", SCRIPT_SRC), ("stylesheet", LINK_HREF), ("module", MODULE),
                                  ("css import", CSS_IMPORT)):
                found += [f"{p.relative_to(REPO_ROOT)}: {name}" for _ in pattern.finditer(src)]
            for block in IMPORT_MAP.findall(src):
                for spec, target in json.loads(block).get("imports", {}).items():
                    if not target.startswith("/vendor/"):
                        found.append(f"{p.relative_to(REPO_ROOT)}: import map {spec} -> {target}")
        self.assertEqual(found, [])

    def test_the_patterns_catch_what_they_are_for(self):
        for bad, pattern in (('<script src="https://example.org/a.js"></script>', SCRIPT_SRC),
                             ("<link rel=stylesheet href=//example.org/a.css>", LINK_HREF),
                             ("import * as X from 'https://example.org/x.js';", MODULE),
                             ('await import("http://example.org/x.js")', MODULE),
                             ("@import url(https://example.org/a.css);", CSS_IMPORT)):
            self.assertTrue(pattern.search(bad), bad)
        for good in ('<script src="/vendor/leaflet-1.9.4/dist/leaflet.js"></script>',
                     "import { OrbitControls } from 'three/addons/controls/OrbitControls.js';"):
            self.assertFalse(SCRIPT_SRC.search(good) or MODULE.search(good), good)


if __name__ == "__main__":
    unittest.main()
