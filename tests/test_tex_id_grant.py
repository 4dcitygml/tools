#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Granting new textures to polygons without IDs (#16, newyork-style data).

For LOD2 data whose polygons have no gml:id, verify with a small synthetic
box-shaped building GML that (1) parse assigns deterministic planned IDs
(<gid>_p<n>) and faces/newAtlas work, (2) on apply the gml:id values are
materialized and appearance target/ring references resolve, and (3) the result is well-formed.
"""
from __future__ import annotations

import base64
import io
import json
import struct
import unittest
import tempfile
from unittest.mock import patch
import xml.etree.ElementTree as ET
from pathlib import Path

from tests.citygml import header, pos_list as _ring
from tests.repos import git
from tests.support import load_app

tex = load_app("tex_app_idgrant", "tools/tex_editor/app.py")


def _wall(p1, p2, z0, z1) -> str:
    """One vertical wall face between two points (no gml:id)."""
    (a1, b1), (a2, b2) = p1, p2
    pts = [(a1, b1, z0), (a2, b2, z0), (a2, b2, z1), (a1, b1, z1)]
    return (
        "<bldg:boundedBy><bldg:WallSurface><bldg:lod2MultiSurface>"
        "<gml:MultiSurface><gml:surfaceMember><gml:Polygon><gml:exterior>"
        f"<gml:LinearRing><gml:posList>{_ring(pts)}</gml:posList></gml:LinearRing>"
        "</gml:exterior></gml:Polygon></gml:surfaceMember></gml:MultiSurface>"
        "</bldg:lod2MultiSurface></bldg:WallSurface></bldg:boundedBy>"
    )


def _idless_gml(gid: str = "gml_TESTBLDG1") -> str:
    """One box-shaped building (10m square, 10m tall), CityGML 2.0 with no polygon IDs."""
    s, w, n, e = 35.0, 135.0, 35.00009, 135.00011
    ground = [(s, w, 0.0), (s, e, 0.0), (n, e, 0.0), (n, w, 0.0)]
    walls = (
        _wall((s, w), (s, e), 0.0, 10.0)
        + _wall((s, e), (n, e), 0.0, 10.0)
        + _wall((n, e), (n, w), 0.0, 10.0)
        + _wall((n, w), (s, w), 0.0, 10.0)
    )
    return f"""<?xml version="1.0" encoding="UTF-8"?>
{header()}
<gml:boundedBy><gml:Envelope srsDimension="3">
<gml:lowerCorner>{s} {w} 0</gml:lowerCorner>
<gml:upperCorner>{n} {e} 10</gml:upperCorner>
</gml:Envelope></gml:boundedBy>
<core:cityObjectMember>
<bldg:Building gml:id="{gid}">
<bldg:measuredHeight uom="m">10.0</bldg:measuredHeight>
<bldg:boundedBy><bldg:GroundSurface><bldg:lod2MultiSurface>
<gml:MultiSurface><gml:surfaceMember><gml:Polygon><gml:exterior>
<gml:LinearRing><gml:posList>{_ring(ground)}</gml:posList></gml:LinearRing>
</gml:exterior></gml:Polygon></gml:surfaceMember></gml:MultiSurface>
</bldg:lod2MultiSurface></bldg:GroundSurface></bldg:boundedBy>
{walls}
</bldg:Building>
</core:cityObjectMember>
</core:CityModel>
"""


_JPEG_1PX = base64.b64decode(
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0a"
    "HBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/wAALCAABAAEBAREA/8QAFAABAAAAAAAA"
    "AAAAAAAAAAAACf/EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AVN//2Q==")


class TestIdGrantNewTexture(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        (root / "citygml").mkdir()
        (root / "citygml" / "box.gml").write_text(_idless_gml(), encoding="utf-8")
        (root / "4dcitygml.json").write_text(json.dumps({
            "id": "test-city", "building_id": {"type": "gml:id"},
            "lang": "en", "data_dirs": ["citygml"], "crs": "EPSG:6697",   # lat/lon data: the city says so
        }), encoding="utf-8")
        self.repo = tex.TexRepo(root)

    def tearDown(self):
        self._tmp.cleanup()

    def test_faces_json_synthesizes_ids_and_new_atlas(self):
        res = self.repo.faces_json("box", "gml_TESTBLDG1")
        self.assertTrue(res["faces"], "wall surfaces are enumerated")
        self.assertIsNotNone(res["newAtlas"])
        for f in res["faces"]:
            self.assertRegex(f["pid"], r"^gml_TESTBLDG1_p\d+$")
            self.assertIsNone(f["was"])

    def test_apply_grants_ids_and_inserts_consistent_appearance(self):
        res = self.repo.faces_json("box", "gml_TESTBLDG1")
        out = self.repo.apply_textures(
            "box", "gml_TESTBLDG1",
            [{"orig": res["newAtlas"]["img"],
              "data": base64.b64encode(_JPEG_1PX).decode()}])
        self.assertTrue(out["ok"] and out.get("new"))
        self.assertTrue(out["idsAdded"], "gml:id is assigned")

        raw = (Path(self._tmp.name) / "citygml" / "box.gml").read_bytes()
        root = ET.fromstring(raw)  # well-formed
        text = raw.decode("utf-8")
        # Granted IDs actually exist and all appearance references resolve
        for pid in out["idsAdded"]:
            self.assertIn(f'gml:id="{pid}"', text)
            self.assertIn(f'<app:target uri="#{pid}">', text)
            self.assertIn(f'gml:id="{pid}_r0"', text)
            self.assertIn(f'ring="#{pid}_r0"', text)
        # Image was also added (R1: new addition)
        self.assertTrue(any(
            p.name.startswith("tex_") for p in
            (Path(self._tmp.name) / "citygml").rglob("*.jpg")))
        # On re-parse it appears as textured (replace mode)
        res2 = self.repo.faces_json("box", "gml_TESTBLDG1")
        self.assertIsNone(res2["newAtlas"])
        self.assertTrue(all(f["img"] != res["newAtlas"]["img"] for f in res2["faces"]))



    def test_a_refused_item_writes_no_image(self):
        # D-3b1: each image was written as soon as its item passed, so a later item's refusal
        # left the earlier images in the tree (untracked, outside any rollback)
        res = self.repo.faces_json("box", "gml_TESTBLDG1")
        self.repo.apply_textures("box", "gml_TESTBLDG1", [
            {"orig": res["newAtlas"]["img"], "data": base64.b64encode(_JPEG_1PX).decode()}])
        atlas = self.repo.faces_json("box", "gml_TESTBLDG1")["faces"][0]["img"]
        folder = Path(self._tmp.name) / "citygml"
        before = sorted(folder.rglob("*")), (folder / "box.gml").read_bytes()
        with self.assertRaises(ValueError):
            self.repo.apply_textures("box", "gml_TESTBLDG1", [
                {"orig": atlas, "data": base64.b64encode(_JPEG_1PX + b"other").decode()},
                {"orig": "missing.jpg", "data": base64.b64encode(_JPEG_1PX).decode()}])
        self.assertEqual((sorted(folder.rglob("*")), (folder / "box.gml").read_bytes()), before)

def _jpeg(quality: int, width: int, height: int) -> bytes:
    """The head of a JPEG as libjpeg writes it at a quality (its table, its frame), no picture."""
    head = tex.image_head
    table = bytes(head.scaled_table(quality)[index] for index in head._ZIGZAG)
    dqt = b"\xff\xdb" + struct.pack(">H", 2 + 65) + b"\x00" + table
    sof = b"\xff\xc0" + struct.pack(">HBHHB", 8 + 3, 8, height, width, 1) + b"\x01\x11\x00"
    return b"\xff\xd8" + dqt + sof + b"\xff\xd9"


class TestTheImageAsTheRuleAsks(unittest.TestCase):
    """#89: the page writes each atlas at the size and quality the server names for it (a
    replacement: the replaced image's; a new atlas: at most 2048 pixels, the city's quality), and
    the server reads back what the browser made and says both, refusing nothing for it."""

    setUp, tearDown = TestIdGrantNewTexture.setUp, TestIdGrantNewTexture.tearDown

    def _textured(self, image: bytes) -> str:
        res = self.repo.faces_json("box", "gml_TESTBLDG1")
        self.repo.apply_textures("box", "gml_TESTBLDG1", [
            {"orig": res["newAtlas"]["img"], "data": base64.b64encode(image).decode()}])
        return self.repo.faces_json("box", "gml_TESTBLDG1")["faces"][0]["img"]

    def test_a_new_atlas_is_at_most_the_long_side_at_the_citys_quality(self):
        res = self.repo.faces_json("box", "gml_TESTBLDG1")
        target = res["atlases"][res["newAtlas"]["img"]]
        self.assertEqual(target["quality"], tex.image_head.NEW_QUALITY)
        self.assertEqual(set(res["atlases"]), {res["newAtlas"]["img"]})
        with patch.object(tex.image_head, "NEW_LONG_SIDE", 64):    # one owner: the layout reads the kit's value
            small = self.repo.faces_json("box", "gml_TESTBLDG1")["atlases"][res["newAtlas"]["img"]]
        self.assertGreater(max(target["width"], target["height"]), 64)
        self.assertLessEqual(max(small["width"], small["height"]), 64)

    def test_a_new_atlas_names_the_bytes_its_proposal_carries_for_the_image(self):
        # #89: the page writes the image with fewer pixels until it is at most `bytes`; the figure follows
        # from the kit's limit (handover_issue.bundle_room) less the rest of the bundle, per wall face
        res = self.repo.faces_json("box", "gml_TESTBLDG1")
        target = res["atlases"][res["newAtlas"]["img"]]
        self.assertEqual(target["bytes"], tex.image_room(len(res["faces"])))
        self.assertEqual(tex.image_room(0) - tex.image_room(10), 10 * tex._DELTA_PER_FACE)
        self.assertLess(tex.image_room(0), tex.handover_issue.bundle_room(0))
        self.assertGreater(tex.image_room(545), 400_000)            # the most walls of a lab city's building
        with patch.object(tex.handover_issue, "MAX_TEXTS", 5):     # one owner: the kit's limit
            fewer = self.repo.faces_json("box", "gml_TESTBLDG1")["atlases"][res["newAtlas"]["img"]]["bytes"]
        self.assertAlmostEqual(target["bytes"] - fewer, 5 * (tex.handover_issue.BUDGET - tex.handover_issue.BLOCK_OVERHEAD) * 3 / 4, delta=3)

    def test_a_replacement_keeps_the_replaced_images_size_and_quality(self):
        img = self._textured(_jpeg(87, 300, 200))
        size = (self.repo.bldg_dir / img).stat().st_size
        self.assertEqual(self.repo.faces_json("box", "gml_TESTBLDG1")["atlases"],
                         {img: {"width": 300, "height": 200, "quality": 87, "size": size, "bytes": tex.image_room(0)}})

    def test_a_replacement_names_its_images_size_beside_what_a_proposal_carries(self):
        # NOTES-v3.2.0 19 (4): a replacement keeps the size of the image it replaces, so the page refuses a photo
        # on an atlas whose image is larger than a proposal carries when the photo is put on, not at the send
        img = self._textured(_jpeg(87, 300, 200))
        size = (self.repo.bldg_dir / img).stat().st_size
        with patch.object(tex, "image_room", lambda faces: size - 1):
            target = self.repo.faces_json("box", "gml_TESTBLDG1")["atlases"][img]
        self.assertGreater(target["size"], target["bytes"])
        page = (Path(tex.__file__).parent / "index.html").read_text(encoding="utf-8")
        self.assertIn("at.size > at.bytes", page)
        self.assertIn("tex.err_replacement_too_large", page)

    def test_an_image_without_a_quality_is_replaced_at_the_citys(self):
        img = self._textured(_JPEG_1PX)
        (self.repo.bldg_dir / img).write_bytes(b"\x89PNG\r\n\x1a\n" + struct.pack(">I4sII", 13, b"IHDR", 40, 30) + bytes(9))
        self.assertEqual(self.repo.faces_json("box", "gml_TESTBLDG1")["atlases"][img],
                         {"width": 40, "height": 30, "quality": tex.image_head.NEW_QUALITY,
                          "size": (self.repo.bldg_dir / img).stat().st_size, "bytes": tex.image_room(0)})
        (self.repo.bldg_dir / img).write_bytes(b"not an image")
        self.assertEqual(self.repo.faces_json("box", "gml_TESTBLDG1")["atlases"][img],
                         {"width": None, "height": None, "quality": tex.image_head.NEW_QUALITY})

    def test_what_the_browser_made_is_read_back_and_not_refused(self):
        res = self.repo.faces_json("box", "gml_TESTBLDG1")
        out = self.repo.apply_textures("box", "gml_TESTBLDG1", [
            {"orig": res["newAtlas"]["img"], "data": base64.b64encode(_jpeg(80, 120, 90)).decode()}])
        self.assertEqual(out["replaced"][0]["asked"], res["atlases"][res["newAtlas"]["img"]])
        self.assertEqual(out["replaced"][0]["made"], {"width": 120, "height": 90, "quality": 80, "exact": True})
        img = out["replaced"][0]["new"]
        size = (self.repo.bldg_dir / img).stat().st_size
        out = self.repo.apply_textures("box", "gml_TESTBLDG1", [
            {"orig": img, "data": base64.b64encode(_jpeg(92, 640, 480)).decode()}])     # not what was asked
        self.assertEqual(out["replaced"][0]["asked"], {"width": 120, "height": 90, "quality": 80,
                                                       "size": size, "bytes": tex.image_room(0)})
        self.assertEqual(out["replaced"][0]["made"], {"width": 640, "height": 480, "quality": 92, "exact": True})
        self.assertTrue((self.repo.bldg_dir / out["replaced"][0]["new"]).is_file())


class TestRingIds(unittest.TestCase):
    """Polygons with IDs whose rings have none (Munich): new textures failed with
    'exterior ring has no gml:id'. The exterior ring gets <pid>_r0; an existing ring ID is kept."""

    def test_rings_get_an_id_and_nothing_else_changes(self):
        raw = ('<B gml:id="b"><gml:Polygon gml:id="P1"><gml:exterior><gml:LinearRing>'
               '<gml:posList>0 0 0</gml:posList></gml:LinearRing></gml:exterior><gml:interior><gml:LinearRing>'
               '</gml:LinearRing></gml:interior></gml:Polygon>'
               '<gml:Polygon gml:id="P2"><gml:exterior><gml:LinearRing gml:id="own">'
               '</gml:LinearRing></gml:exterior></gml:Polygon></B>').encode()
        out, ids = tex.grant_ring_ids(raw, 0, len(raw), ["P1", "P2", "P3"])
        self.assertEqual(ids, {"P1": "P1_r0", "P2": "own"})
        self.assertEqual(out, raw.replace(b"<gml:exterior><gml:LinearRing>", b'<gml:exterior><gml:LinearRing gml:id="P1_r0">', 1))


if __name__ == "__main__":
    unittest.main()


class TestAReplacementRemovesTheImageItReplaces(unittest.TestCase):
    """R26 (BC20): the commit that replaces an image removes the old one when no .gml refers to it any more; one that another
    .gml of the image folder still names stays. New texturing has no old image."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "citygml").mkdir()
        (self.root / "citygml" / "box.gml").write_text(_idless_gml(), encoding="utf-8")
        (self.root / "4dcitygml.json").write_text(json.dumps({
            "id": "test-city", "building_id": {"type": "gml:id"}, "lang": "en", "data_dirs": ["citygml"], "crs": "EPSG:6697"}), encoding="utf-8")
        self.repo = tex.TexRepo(self.root)
        res = self.repo.faces_json("box", "gml_TESTBLDG1")
        self.old = self.repo.apply_textures("box", "gml_TESTBLDG1", [{"orig": res["newAtlas"]["img"], "data": base64.b64encode(_JPEG_1PX).decode()}])
        self.assertEqual(self.old["removed"], [])                   # new texturing: no old image
        self.old = self.old["added"][0]
        for args in (("init", "-q", "-b", "main"), ("add", "-A")):
            git(self.root, *args)
        self.repo = tex.TexRepo(self.root)

    def tearDown(self):
        self._tmp.cleanup()

    def replace(self) -> dict:
        return self.repo.apply_textures("box", "gml_TESTBLDG1", [{"orig": self.old, "data": base64.b64encode(_JPEG_1PX + b"other").decode()}])

    def test_the_old_image_goes_when_nothing_else_refers_to_it(self):
        out = self.replace()
        self.assertEqual(out["removed"], [self.old])
        self.assertFalse((self.repo.bldg_dir / self.old).exists())
        self.assertTrue((self.repo.bldg_dir / out["added"][0]).is_file() and out["added"][0] != self.old)

    def test_the_old_image_stays_when_another_gml_names_it(self):
        other = self.root / "citygml" / "other.gml"
        other.write_text(_idless_gml("gml_OTHER").replace("</core:CityModel>", f"<app:imageURI>{self.old}</app:imageURI></core:CityModel>"), encoding="utf-8")
        out = self.replace()
        self.assertEqual(out["removed"], [])
        self.assertTrue((self.repo.bldg_dir / self.old).is_file())
        other.write_text(other.read_text(encoding="utf-8").replace(self.old, "../citygml/" + self.old), encoding="utf-8")   # a different way to the same file
        self.assertEqual(self.repo._nothing_refers_to(self.old, self.root / "citygml" / "box.gml"), False)

    def test_an_image_that_is_not_in_the_repository_is_not_removed(self):
        git(self.root, "rm", "-q", "--cached", str(self.repo.bldg_dir / self.old))
        self.assertEqual(self.replace()["removed"], [])
        self.assertTrue((self.repo.bldg_dir / self.old).is_file())
