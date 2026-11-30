#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Upstream auto-sync of the machine-managed local main (checklist task 9).

Covers, without touching the network or real GitHub (upstreams are local paths):
- startup sync: fast-forward, hard reset after a history rewrite (daily practice
  reset), dirty-tree skip, untracked files not blocking, ref-only move when main
  is not checked out, fail-open on unreachable upstream / non-clone folders
  (attr_editor and the hub's self-contained copy behave identically)
- send flow: the edit branch is cut from the freshly fetched upstream main; when
  upstream moved the target file itself the user is asked to reload (and main is
  synced so the reload serves fresh bytes); offline falls back to the local HEAD.
"""
from __future__ import annotations

import subprocess
import tempfile
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.support import TempHome, kit_github, load_app, ready_to_send, runtime

attr = load_app("attr_app", "tools/attr_editor/app.py")

GML = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<core:CityModel xmlns:core="http://www.opengis.net/citygml/2.0" '
    'xmlns:bldg="http://www.opengis.net/citygml/building/2.0" '
    'xmlns:gml="http://www.opengis.net/gml" '
    'xmlns:uro="https://www.geospatial.jp/iur/uro/3.2">'
    '<core:cityObjectMember><bldg:Building gml:id="gml-bldg-1">'
    '<core:creationDate>2024-01-01</core:creationDate>'
    '<bldg:storeysAboveGround>2</bldg:storeysAboveGround>'
    '<uro:buildingID>bldg-1</uro:buildingID>'
    '</bldg:Building></core:cityObjectMember></core:CityModel>'
)
CODELIST = (
    '<gml:Dictionary xmlns:gml="http://www.opengis.net/gml">'
    '<gml:dictionaryEntry><gml:Definition>'
    '<gml:name>801</gml:name><gml:description>現地調査</gml:description>'
    '</gml:Definition></gml:dictionaryEntry></gml:Dictionary>'
)
GIT_USER = ["-c", "user.name=Test", "-c", "user.email=test@example.com"]


def git(cwd: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(cwd), *GIT_USER, *args],
                       capture_output=True, text=True, check=True)
    return r.stdout.strip()


def make_upstream(base: Path) -> Path:
    up = base / "upstream"
    (up / "city/udx/bldg").mkdir(parents=True)
    (up / "city/codelists").mkdir(parents=True)
    (up / "city/udx/bldg/53394611_bldg_6697_op.gml").write_text(GML, encoding="utf-8")
    (up / "city/codelists/DataQualityAttribute_thematicSrcDesc.xml").write_text(
        CODELIST, encoding="utf-8")
    # PLATEAU data: the city declares its dialect (v2.0.0: an undeclared building ID is the gml:id);
    # it has moved to v3, so the editors send to it (#99)
    (up / "docs").mkdir()
    (up / "docs/data-contribution-policy.md").write_text("# Data Contribution Policy\n\nversion: 2026-11-29\n", encoding="utf-8")   # the version the editors record (building_identity.policy_version)
    (up / "4dcitygml.json").write_text('{"repo": "4dcitygml/sample-tokyo-station", "building_id": {"type": "uro:buildingID"}, '
                                      '"dialect": "plateau", "data_dirs": ["city"], "crs": "EPSG:6697", '
                                      '"min_hub": "hub-v3.0.0"}', encoding="utf-8")
    subprocess.run(["git", "init", "-q", "-b", "main", str(up)], check=True)
    git(up, "add", ".")
    git(up, "commit", "-q", "-m", "initial")
    return up


def clone_of(up: Path, base: Path, name: str = "clone") -> Path:
    dest = base / name
    subprocess.run(["git", "clone", "-q", str(up), str(dest)],
                   capture_output=True, check=True)
    git(dest, "config", "user.name", "Test")
    git(dest, "config", "user.email", "test@example.com")
    return dest


def advance_upstream(up: Path, relpath: str = "docs/note.txt",
                     text: str = "hello") -> str:
    p = up / relpath
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    git(up, "add", relpath)
    git(up, "commit", "-q", "-m", f"update {relpath}")
    return git(up, "rev-parse", "HEAD")


class _SyncFixture(unittest.TestCase):
    """One upstream + one clone; the one shared sync implementation points at it.
    A temporary HOME: no account is bound, the UI is English."""

    def setUp(self):
        self._home = TempHome()
        self._home.__enter__()
        self.temp = tempfile.TemporaryDirectory()
        base = Path(self.temp.name)
        self.up = make_upstream(base)
        self.clone = clone_of(self.up, base)
        self._upstream = patch.object(runtime, "upstream_url", lambda root=None, _u=self.up, **_kw: str(_u))
        self._upstream.start()

    def point_upstream_at(self, url: str) -> None:
        self._upstream.stop()
        self._upstream = patch.object(runtime, "upstream_url", lambda root=None, **_kw: url)
        self._upstream.start()

    def tearDown(self):
        self._upstream.stop()
        self.temp.cleanup()
        self._home.__exit__(None, None, None)


class TestACloneWithoutACity(_SyncFixture):
    """V1 / D-3c1: a clone whose 4dcitygml.json names no city was synced to the practice city
    (ff failed, then main was reset to it) and its editor sent there. Now it is neither."""

    def test_it_is_not_synced_and_sends_nowhere(self):
        self._upstream.stop()                       # the real resolution, not the fixture's stand-in
        self._upstream = patch.dict(os.environ, {"CITYGML_UPSTREAM": str(self.up)})
        self._upstream.start()                      # had it fallen back to the launcher's city, it would sync
        (self.clone / "4dcitygml.json").write_text('{"dialect": "plateau", "data_dirs": ["city"]}', encoding="utf-8")
        git(self.clone, "commit", "-qam", "a declaration without its city")
        mine = git(self.clone, "rev-parse", "main")
        advance_upstream(self.up)
        self.assertIsNone(attr.sync_upstream_main(self.clone))
        self.assertEqual(git(self.clone, "rev-parse", "main"), mine)
        from tests.test_editor_push_paths import PAYLOAD   # (a local import: that module imports this one)
        with self.assertRaises(RuntimeError) as refused:
            attr.Repo(self.clone).create_pr(dict(PAYLOAD))
        self.assertIn("does not name its city", str(refused.exception))
        self.assertEqual(git(self.clone, "rev-parse", "--abbrev-ref", "HEAD"), "main")


class TestStartupSync(_SyncFixture):
    def test_fast_forward(self):
        new = advance_upstream(self.up, "docs/note.txt")
        got = attr.sync_upstream_main(self.clone)
        self.assertEqual(got, new)
        self.assertEqual(git(self.clone, "rev-parse", "main"), new)
        # A second run is a silent no-op
        self.assertIsNone(attr.sync_upstream_main(self.clone))

    def test_hard_reset_after_history_rewrite(self):
        old = git(self.clone, "rev-parse", "HEAD")
        git(self.up, "commit", "-q", "--amend", "-m", "rewritten (daily reset)")
        new = git(self.up, "rev-parse", "HEAD")
        self.assertNotEqual(old, new)
        got = attr.sync_upstream_main(self.clone)
        self.assertEqual(got, new)
        self.assertEqual(git(self.clone, "rev-parse", "main"), new)

    def test_dirty_tracked_file_skips_sync(self):
        advance_upstream(self.up)
        gml = self.clone / "city/udx/bldg/53394611_bldg_6697_op.gml"
        gml.write_text(GML + "<!-- local -->", encoding="utf-8")
        before = git(self.clone, "rev-parse", "main")
        self.assertIsNone(attr.sync_upstream_main(self.clone))
        self.assertEqual(git(self.clone, "rev-parse", "main"), before)
        self.assertIn("<!-- local -->", gml.read_text(encoding="utf-8"))

    def test_untracked_files_do_not_block(self):
        new = advance_upstream(self.up)
        extra = self.clone / "scratch.txt"
        extra.write_text("keep me", encoding="utf-8")
        self.assertEqual(attr.sync_upstream_main(self.clone), new)
        self.assertEqual(extra.read_text(encoding="utf-8"), "keep me")

    def test_on_branch_moves_main_ref_only(self):
        git(self.clone, "checkout", "-q", "-b", "edit/x")
        marker = self.clone / "wip.txt"
        marker.write_text("wip", encoding="utf-8")
        git(self.clone, "add", "wip.txt")
        new = advance_upstream(self.up)
        self.assertEqual(attr.sync_upstream_main(self.clone), new)
        self.assertEqual(git(self.clone, "rev-parse", "main"), new)
        self.assertEqual(git(self.clone, "rev-parse", "--abbrev-ref", "HEAD"), "edit/x")
        self.assertTrue(marker.is_file())  # the working tree was not touched

    def test_unreachable_upstream_is_silent(self):
        self.point_upstream_at(str(Path(self.temp.name) / "nope"))
        before = git(self.clone, "rev-parse", "main")
        self.assertIsNone(attr.sync_upstream_main(self.clone))
        self.assertEqual(git(self.clone, "rev-parse", "main"), before)

    def test_plain_folder_is_silent(self):
        plain = Path(self.temp.name) / "plain"
        plain.mkdir()
        self.assertIsNone(attr.sync_upstream_main(plain))


class TestPrBranchBase(_SyncFixture):
    """create_pr cuts the edit branch from the freshly fetched upstream main."""

    def setUp(self):
        super().setUp()
        self.repo = attr.Repo(self.clone)
        ready_to_send(self.repo)   # the send itself is not under test here: the kit's in-memory GitHub takes it
        kit = kit_github(attr.Repo)
        kit.__enter__()
        self.addCleanup(kit.__exit__, None, None, None)
        self.payload = {
            "tile": "53394611", "gid": "gml-bldg-1",
            "reason": "現地調査票で地上階数を確認しました。",
            "changes": [{
                "key": "storeysAboveGround#0",
                "tag": "storeysAboveGround", "index": 0, "old": "2", "new": "3",
                "label": "地上階数",
            }],
            "sourceSelections": [{"key": "storeysAboveGround#0", "code": "801"}],
        }

    def test_branch_cut_from_fresh_upstream_main(self):
        new = advance_upstream(self.up)  # unrelated upstream progress
        result = self.repo.create_pr(self.payload)
        self.assertEqual(result["receipt"], 1)
        # The commit's parent is the just-fetched upstream main, not the stale local HEAD
        self.assertEqual(git(self.clone, "rev-parse", f"{result['branch']}~1"), new)

    def test_overlap_asks_reload_and_syncs_main(self):
        new = advance_upstream(
            self.up, "city/udx/bldg/53394611_bldg_6697_op.gml",
            GML.replace(">2<", ">5<"))
        with self.assertRaises(ValueError) as ctx:
            self.repo.create_pr(self.payload)
        self.assertIn("updated in the city's repository", str(ctx.exception))
        # main was synced so that a page reload serves the latest bytes
        self.assertEqual(git(self.clone, "rev-parse", "main"), new)
        self.assertEqual(self.repo._tile_cache, {})

    def test_offline_falls_back_to_local_head(self):
        head = git(self.clone, "rev-parse", "HEAD")
        self.point_upstream_at(str(Path(self.temp.name) / "nope"))
        result = self.repo.create_pr(self.payload)
        self.assertTrue(result["ok"])
        self.assertEqual(git(self.clone, "rev-parse", f"{result['branch']}~1"), head)


if __name__ == "__main__":
    unittest.main()
