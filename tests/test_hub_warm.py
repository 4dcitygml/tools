# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The hub reads every tile's footprints in the background (Hub.warm), so that the chooser does not wait for them:
once when the clone is opened, and again after the sync (which reads only what the sync changed). The texture index is
not part of it: the chooser starts a tile's texture index when it loads the tile (tests/test_tile_footprints.py)."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.support import load_app

hub_app = load_app("hub_warm_app", "tools/hub/app.py")
hub_session = hub_app.session


class FakeRepo:
    def __init__(self, codes, broken=()):
        self.codes, self.broken, self.read = codes, set(broken), []

    def tile_files(self):
        return {c: Path(c + ".gml") for c in self.codes}

    def footprints(self, code):
        self.read.append(code)
        if code in self.broken:
            raise ValueError("not CityGML")
        return {"code": code}

    def tile(self, code):
        raise AssertionError(f"the background reading parsed the whole tile {code}")

    def textures(self, code):
        raise AssertionError(f"the background reading read the textures of {code}")


class TestWarm(unittest.TestCase):
    def hub(self, repo):
        root = tempfile.TemporaryDirectory()   # its own folder, not the computer's temp folder
        self.addCleanup(root.cleanup)
        h = hub_app.Hub(Path(root.name), session=None)
        h._editor = repo   # the editors' one Repo, as editor() would have made it
        return h

    def test_every_tiles_footprints_are_read_once_in_the_background(self):
        repo = FakeRepo(["a", "b", "c"])
        self.hub(repo).warm().join(10)
        self.assertEqual(repo.read, ["a", "b", "c"])

    def test_a_tile_that_cannot_be_read_does_not_stop_the_others(self):
        repo = FakeRepo(["a", "b", "c"], broken=["b"])
        with mock.patch("builtins.print") as said:
            self.hub(repo).warm().join(10)
        self.assertEqual(repo.read, ["a", "b", "c"])
        self.assertIn("b: not read in advance (ValueError)", said.call_args.args[0])


    def test_a_clone_whose_tiles_cannot_be_listed_ends_the_reading_quietly(self):
        class NoTiles(FakeRepo):
            def tile_files(self):
                raise FileNotFoundError("udx/bldg")
        repo = NoTiles(["a"])
        with mock.patch("builtins.print") as said:
            self.hub(repo).warm().join(10)
        self.assertEqual(repo.read, [])
        self.assertIn("not read in advance (FileNotFoundError)", said.call_args.args[0])


class TestWhenTheHubWarms(unittest.TestCase):
    def test_after_the_sync_the_tiles_are_read_again(self):
        s = hub_session.Session.__new__(hub_session.Session)
        s.hub = mock.Mock(root=Path("x"))
        s.updates = mock.Mock()
        s._city_synced({"state": "done"})
        s.hub.warm.assert_called_once_with()

    def test_opening_a_clone_reads_its_tiles(self):
        s = hub_session.Session.__new__(hub_session.Session)
        s.hub_class, s.account, s.updates = mock.Mock(), mock.Mock(), mock.Mock()
        runtime = hub_session.runtime
        with mock.patch.object(hub_session.git_sync, "origin_to_city"), \
                mock.patch.object(runtime, "upstream_url", return_value=None), \
                mock.patch.object(runtime, "clone_city", return_value=None), \
                mock.patch.object(runtime, "remember_clone"):
            opened = s.open_clone(Path("x"), sync=False)
        opened.warm.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
