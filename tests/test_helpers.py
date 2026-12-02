# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The shared test helpers do what the tests rely on: tests/machine.py, repos.py, citygml.py and support.py."""
from __future__ import annotations

import re
import struct
import sys
import unittest
import zlib
from unittest import mock
from xml.etree import ElementTree

from tests import citygml, machine
from tests.citygml import PNG_1PX, SQUARE, box_faces, building, city_model, plateau_tile, texture
from tests.repos import temp_repo
from tests.support import REPO_ROOT, catalog, catalog_file, github, load_app, route, runtime, serve


class TestMachine(unittest.TestCase):
    def test_a_missing_tool_fails_and_names_itself(self):
        with mock.patch("shutil.which", return_value=None):
            with self.assertRaises(AssertionError) as caught:
                machine.require("jq")
        self.assertEqual(str(caught.exception), "this test needs jq on PATH (the CI runner has it)")

    def test_a_missing_python_module_fails_and_names_itself(self):
        with mock.patch("importlib.util.find_spec", return_value=None):
            with self.assertRaises(AssertionError) as caught:
                machine.require("pyproj")
        self.assertEqual(str(caught.exception), "this test needs pyproj installed (the CI runner has it)")

    def test_a_platform_test_must_be_listed_and_skips_naming_where_it_runs(self):
        class Probe(unittest.TestCase):
            def test_it(self):
                pass
        name = "test_helpers." + Probe.__qualname__
        with self.assertRaisesRegex(AssertionError, "list it in tests/machine.py ONLY_ON"):
            machine.only_on("windows", "the Windows launcher")(Probe)
        with mock.patch.object(machine, "ONLY_ON", [(name, "windows", "the Windows launcher")]), \
                mock.patch.object(machine.sys, "platform", "darwin"):
            marked = machine.only_on("windows", "the Windows launcher")(Probe)
        self.assertEqual(marked.__unittest_skip_why__,
                         "runs on Windows only (the Windows launcher); listed in tests/machine.py ONLY_ON")


class TestGitRepo(unittest.TestCase):
    def test_write_commit_and_read_back(self):
        repo = temp_repo(self, city={"repo": "o/r"})
        first = repo.commit("Add two", {"a.txt": "one\n", "d/b.bin": b"\x00\x01", "c.json": {"k": 1}})
        self.assertEqual((repo.read("a.txt"), repo.read("c.json")), ("one\n", '{"k": 1}'))
        second = repo.commit("Remove a", {"a.txt": None})
        self.assertEqual(repo.run("ls-tree", "--name-only", "-r", second).split(), ["4dcitygml.json", "c.json", "d/b.bin"])
        self.assertEqual(repo.run("log", "--format=%an <%ae> %s", "-1", first), "Test <test@example.com> Add two")
        self.assertEqual(repo.run("config", "--local", "user.email"), "test@example.com")   # the repository's own

    def test_a_commit_of_nothing_is_empty_and_a_failing_git_names_itself(self):
        repo = temp_repo(self)
        sha = repo.commit("Only a message\n\nBuilding: b-1")
        self.assertEqual(repo.run("show", "-s", "--format=%B", sha), "Only a message\n\nBuilding: b-1")
        with self.assertRaisesRegex(AssertionError, r"git show nope:x failed \(128\)"):
            repo.run("show", "nope:x")


class TestCityGML(unittest.TestCase):
    def test_a_building_with_every_part_is_well_formed_citygml_2(self):
        faces = box_faces(SQUARE, 10.0)
        doc = city_model(building("b1", building_id="13101-bldg-1", city="13101", generic={"BIN": "7"}, height=10.0,
                                  storeys=3, lod0=SQUARE, lod1=faces, lod2=faces,
                                  appearance=texture("tex/a.png", {"b1-0": [(0, 0), (1, 0), (1, 1), (0, 1), (0, 0)]})))
        root = ElementTree.fromstring(doc)
        ns = citygml.NAMESPACES["2.0"]
        self.assertEqual(root.tag, "{%s}CityModel" % ns["core"])
        b = root.find("core:cityObjectMember/bldg:Building", ns)
        self.assertEqual(b.findtext("uro:buildingIDAttribute/uro:BuildingIDAttribute/uro:buildingID", namespaces=ns),
                         "13101-bldg-1")
        self.assertEqual(b.findtext("bldg:storeysAboveGround", namespaces=ns), "3")
        self.assertEqual(len(b.findall(".//bldg:lod1Solid//gml:Polygon", ns)), 6)              # ground, 4 walls, roof
        self.assertEqual([s.tag.split("}")[1] for s in b.findall("bldg:boundedBy/*", ns)],
                         ["GroundSurface", "WallSurface", "WallSurface", "WallSurface", "WallSurface", "RoofSurface"])
        ring = b.find(".//app:textureCoordinates", ns).get("ring")
        self.assertIsNotNone(b.find(f".//gml:LinearRing[@{{{ns['gml']}}}id='{ring[1:]}']", ns))   # the texture's ring exists
        pos = b.find("bldg:lod0FootPrint//gml:posList", ns).text.split()
        self.assertEqual((len(pos), pos[:3]), (15, pos[-3:]))                                 # closed: 4 points + the first

    def test_the_1_0_variant_uses_the_default_namespace(self):
        root = ElementTree.fromstring(city_model(building("g", generic={"BIN": "1"}, version="1.0"), version="1.0"))
        self.assertEqual(root.tag, "{http://www.opengis.net/citygml/1.0}CityModel")
        self.assertIsNotNone(root.find("{http://www.opengis.net/citygml/1.0}cityObjectMember"))

    def test_a_plateau_tile_keeps_given_gml_ids(self):
        self.assertEqual(re.findall(r'gml:id="([^"]+)"', plateau_tile([("a", "13101", 1), ("b", "13101", 2)])),
                         ["gml-a", "gml-b"])
        self.assertEqual(re.findall(r'gml:id="([^"]+)"', plateau_tile([("a", "13101", 1)], ("g1",))), ["g1"])

    def test_the_png_is_one_valid_pixel(self):
        self.assertEqual(PNG_1PX[:8], b"\x89PNG\r\n\x1a\n")
        width, height = struct.unpack(">II", PNG_1PX[16:24])
        self.assertEqual((width, height), (1, 1))
        length = struct.unpack(">I", PNG_1PX[8:12])[0]
        self.assertEqual(struct.unpack(">I", PNG_1PX[16 + length:20 + length])[0], zlib.crc32(PNG_1PX[12:16 + length]))


class TestSupport(unittest.TestCase):
    def test_load_app_reads_a_module_with_its_siblings_and_registers_it(self):
        self.addCleanup(sys.modules.pop, "pr_markers_probe", None)
        path = list(sys.path)
        mod = load_app("pr_markers_probe", "scripts/pr_markers.py", siblings=["scripts"], register=True)
        self.assertIs(sys.modules["pr_markers_probe"], mod)
        self.assertEqual(sys.path, path)                    # the siblings were on the path while it loaded only

    def test_route_finds_exactly_one(self):
        rows = [("GET", re.compile("/a"), "get-a"), ("POST", re.compile("/a"), "post-a")]
        self.assertEqual(route(rows, "/a", "POST"), "post-a")
        with self.assertRaisesRegex(AssertionError, "2 routes for any method /a, expected one"):
            route(rows, "/a")

    def test_catalogs(self):
        own = catalog_file("hub", "en")
        self.assertTrue(own and set(own) <= set(catalog("hub", "en")))
        self.assertTrue((REPO_ROOT / "tools/i18n/catalogs/hub/en.json").is_file())

    def test_the_fake_github_answers_the_tools_through_their_client(self):
        hub = github()
        with serve(hub):
            self.assertEqual(runtime.github_api("/user", "tok-b"), (200, {"login": "bob", "id": 2, "type": "User"}))
            self.assertEqual(runtime.github_api("/user", "nobody")[0], 401)
            self.assertEqual(runtime.github_api("/repos/4dcitygml/sample-tokyo-station", "tok-a")[0], 200)
            self.assertEqual(runtime.github_api("/repos/4dcitygml/sample-munich-station", "tok-a")[0], 404)
            hub.down = True
            with self.assertRaises(OSError):
                runtime.github_api("/user", "tok-a")
        self.assertEqual(hub.calls[0], ("GET", "/user"))
        self.assertEqual(len(hub.calls), 5)


if __name__ == "__main__":
    unittest.main()
