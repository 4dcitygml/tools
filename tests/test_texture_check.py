#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Tests for texture_check / gc_textures (R3, (a), image-to-building, GC).

Verifies localization under immutable operation (R1+R3), retexture detection ((a)), and unreferenced-image collection (GC).
Run: python -m unittest tests.test_texture_check
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from scripts.texture_check import (
    appearance_changed_buildings,
    dangling_image_uris,
    image_to_buildings,
    referenced_image_uris,
)
from scripts.gc_textures import orphans

NS = (
    'xmlns:core="http://www.opengis.net/citygml/2.0" '
    'xmlns:bldg="http://www.opengis.net/citygml/building/2.0" '
    'xmlns:app="http://www.opengis.net/citygml/appearance/2.0" '
    'xmlns:gml="http://www.opengis.net/gml"'
)


def _building(bid: str, poly: str) -> str:
    return f"""
  <core:cityObjectMember><bldg:Building gml:id="{bid}">
    <bldg:lod2Solid><gml:Solid><gml:exterior><gml:CompositeSurface><gml:surfaceMember>
      <gml:Polygon gml:id="{poly}"><gml:exterior><gml:LinearRing>
        <gml:posList>0 0 0 1 0 0 1 1 0 0 0 0</gml:posList>
      </gml:LinearRing></gml:exterior></gml:Polygon>
    </gml:surfaceMember></gml:CompositeSurface></gml:exterior></gml:Solid></bldg:lod2Solid>
  </bldg:Building></core:cityObjectMember>"""


def _texture(img: str, poly: str, uv: str = "0 0 1 0 1 1 0 0") -> str:
    return f"""
    <app:surfaceDataMember><app:ParameterizedTexture>
      <app:imageURI>{img}</app:imageURI>
      <app:target uri="#{poly}"><app:TexCoordList>
        <app:textureCoordinates ring="#r_{poly}">{uv}</app:textureCoordinates>
      </app:TexCoordList></app:target>
    </app:ParameterizedTexture></app:surfaceDataMember>"""


def _model(buildings: str, textures: str) -> bytes:
    xml = (
        f'<?xml version="1.0" encoding="UTF-8"?>\n<core:CityModel {NS}>'
        f"{buildings}"
        f"<app:appearanceMember><app:Appearance>{textures}</app:Appearance></app:appearanceMember>"
        f"</core:CityModel>"
    )
    return xml.encode("utf-8")


APP = "tile_appearance"


class TestReferences(unittest.TestCase):
    def test_referenced_uris_and_image_to_buildings(self):
        raw = _model(
            _building("A", "polyA") + _building("B", "polyB"),
            _texture(f"{APP}/img1.jpg", "polyA") + _texture(f"{APP}/img2.jpg", "polyB"),
        )
        self.assertEqual(referenced_image_uris(raw), {f"{APP}/img1.jpg", f"{APP}/img2.jpg"})
        i2b = image_to_buildings(raw)
        self.assertEqual(i2b[f"{APP}/img1.jpg"], {"A"})
        self.assertEqual(i2b[f"{APP}/img2.jpg"], {"B"})


class TestAppearanceChanged(unittest.TestCase):
    def test_imageuri_change_flags_only_that_building(self):
        base = _model(
            _building("A", "polyA") + _building("B", "polyB"),
            _texture(f"{APP}/img1.jpg", "polyA") + _texture(f"{APP}/img2.jpg", "polyB"),
        )
        # Point A's imageURI at a new image (simulates immutable add-new)
        head = _model(
            _building("A", "polyA") + _building("B", "polyB"),
            _texture(f"{APP}/img1_new.jpg", "polyA") + _texture(f"{APP}/img2.jpg", "polyB"),
        )
        self.assertEqual(appearance_changed_buildings(base, head), ["A"])

    def test_uv_change_is_detected(self):
        base = _model(_building("A", "polyA"), _texture(f"{APP}/img1.jpg", "polyA", "0 0 1 0 1 1 0 0"))
        head = _model(_building("A", "polyA"), _texture(f"{APP}/img1.jpg", "polyA", "0 0 1 0 1 1 0 1"))
        self.assertEqual(appearance_changed_buildings(base, head), ["A"])

    def test_no_change_no_flag(self):
        raw = _model(_building("A", "polyA"), _texture(f"{APP}/img1.jpg", "polyA"))
        self.assertEqual(appearance_changed_buildings(raw, raw), [])


class TestDanglingAndGC(unittest.TestCase):
    def _write_tile(self, d: Path, images: list[str], referenced: list[str]) -> Path:
        """Create tile.gml in d (with imageURI references to `referenced`) plus tile_appearance/ (actual `images` files)."""
        app = d / APP
        app.mkdir()
        for img in images:
            (app / img).write_bytes(b"\xff\xd8\xff\xe0jpegbytes")  # dummy image
        textures = "".join(_texture(f"{APP}/{r}", f"poly{i}") for i, r in enumerate(referenced))
        buildings = "".join(_building(f"B{i}", f"poly{i}") for i in range(len(referenced)))
        gml = d / "tile.gml"
        gml.write_bytes(_model(buildings, textures))
        return gml

    def test_dangling_detected(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            # img1 exists; img_missing is referenced but the file is absent
            gml = self._write_tile(d, images=["img1.jpg"], referenced=["img1.jpg", "img_missing.jpg"])
            miss = dangling_image_uris(gml, d)
            self.assertEqual(miss, [f"{APP}/img_missing.jpg"])

    def test_no_dangling_when_all_present(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            gml = self._write_tile(d, images=["img1.jpg", "img2.jpg"], referenced=["img1.jpg", "img2.jpg"])
            self.assertEqual(dangling_image_uris(gml, d), [])

    def _tile_referring(self, d: Path, uri: str) -> Path:
        gml = d / "city" / "data" / "t.gml"
        gml.parent.mkdir(parents=True, exist_ok=True)
        gml.write_bytes(_model(_building("b1", "p1"), _texture(uri, "p1")))
        return gml

    def test_an_image_outside_the_folder_is_no_image_of_the_city(self):
        # the proposer's text is the path: a file that exists beyond the folder still counts as missing, wherever it is
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            city = d / "city"
            outside = d / "secret.jpg"
            outside.write_bytes(b"\xff\xd8\xff")
            for uri in ("../../secret.jpg", str(outside), outside.as_uri(), "file:///etc/hosts", "C:/secret.jpg",
                        "..\\..\\secret.jpg", "//host/share/a.jpg"):
                gml = self._tile_referring(d, uri)
                self.assertEqual(dangling_image_uris(gml, city), [uri], uri)

    def test_a_path_that_leaves_and_comes_back_is_judged_by_where_it_ends(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            city = d / "city"
            (city / "tex").mkdir(parents=True)
            (city / "tex" / "a.jpg").write_bytes(b"\xff\xd8\xff")
            gml = self._tile_referring(d, "../../city/tex/a.jpg")          # out of the folder, back in, and the image is there
            self.assertEqual(dangling_image_uris(gml, city), [])
            self.assertEqual(dangling_image_uris(gml, city / "data"), ["../../city/tex/a.jpg"])   # the narrower folder: outside
            gml = self._tile_referring_again(gml, "../tex/a.jpg")          # a sibling folder of the tiles: inside the city
            self.assertEqual(dangling_image_uris(gml, city), [])
            gml = self._tile_referring_again(gml, "../tex/b.jpg")          # inside, but no such file: missing as before
            self.assertEqual(dangling_image_uris(gml, city), ["../tex/b.jpg"])

    def _tile_referring_again(self, gml: Path, uri: str) -> Path:
        gml.write_bytes(_model(_building("b1", "p1"), _texture(uri, "p1")))
        return gml

    def test_the_command_line_takes_the_folder_and_says_the_same_finding(self):
        import contextlib
        import io
        from scripts import texture_check
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / "secret.jpg").write_bytes(b"\xff\xd8\xff")
            gml = self._tile_referring(d, "../../secret.jpg")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                rc = texture_check.main(["--dangling", str(gml), "--within", str(d / "city")])
            self.assertEqual(rc, 1)
            self.assertIn("dangling imageURI in", err.getvalue())
            self.assertIn("../../secret.jpg (referenced image file not found)", err.getvalue())

    def test_gc_finds_orphan(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            # img_orphan.jpg exists but nothing references it
            self._write_tile(d, images=["img1.jpg", "img_orphan.jpg"], referenced=["img1.jpg"])
            orph = orphans(d)
            self.assertEqual([p.name for p in orph], ["img_orphan.jpg"])



class TestAnyPrefix(unittest.TestCase):
    """U8 / D-c5: the appearance walk used byte regexes with fixed gml: / app: prefixes, so data
    with other prefixes got no dangling check and its re-texturing was invisible to the scope,
    and an escaped URI (&amp;) read as a missing file. It is namespace-aware now (citygml_faces)."""

    def other_prefixes(self, img: str, uv: str = "0 0 1 0 1 1 0 0") -> bytes:
        raw = _model(_building("b1", "p1"), _texture(img, "p1", uv)).decode()
        raw = raw.replace("xmlns:app=", "xmlns:a=").replace("xmlns:gml=", "xmlns:g=")
        raw = raw.replace("<app:", "<a:").replace("</app:", "</a:").replace("<gml:", "<g:").replace("</gml:", "</g:")
        return raw.replace("gml:id=", "g:id=").encode()

    def test_other_prefixes_and_escaped_uris(self):
        base = self.other_prefixes("tex/a&amp;b.jpg")
        self.assertEqual(referenced_image_uris(base), {"tex/a&b.jpg"})
        self.assertEqual(image_to_buildings(base), {"tex/a&b.jpg": {"b1"}})
        self.assertEqual(appearance_changed_buildings(base, self.other_prefixes("tex/a&amp;b.jpg", "0 0 1 0 1 1 0 1")), ["b1"])
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "tex").mkdir()
            (Path(tmp) / "tex" / "a&b.jpg").write_bytes(b"\xff\xd8\xff")
            (Path(tmp) / "t.gml").write_bytes(base)
            self.assertEqual(dangling_image_uris(Path(tmp) / "t.gml", Path(tmp)), [])

    def test_one_list_of_image_suffixes(self):
        from scripts import gc_textures, texture_check
        self.assertEqual(set(texture_check.IMAGE_SUFFIXES), {".jpg", ".jpeg", ".png"})
        self.assertIs(gc_textures.texture_images, texture_check.texture_images)   # one walk of the image folders (W2)
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "x_appearance").mkdir()
            for name in ("a.JPG", "b.png", "c.tif", "d.txt"):
                (Path(d) / "x_appearance" / name).write_bytes(b"x")
            self.assertEqual([p.name for p in texture_check.texture_images(Path(d))], ["a.JPG", "b.png"])      # no .tif: not an image a proposal may bring

    def test_the_kits_list_of_images_is_this_one(self):
        """#115: what an image is has one owner here; the kit (which ships without scripts/) holds a copy, equal by this test."""
        import sys
        from scripts import texture_check
        kit = Path(__file__).resolve().parents[1] / "kit"
        sys.path.insert(0, str(kit))
        try:
            from shared import image_head
        finally:
            sys.path.remove(str(kit))
        self.assertEqual(set(image_head.BEGINS), set(texture_check.IMAGE_SUFFIXES))
        for suffix, begins in image_head.BEGINS.items():     # the kit's first bytes are the owner's
            self.assertIn(begins, texture_check._IMAGE_MAGIC[suffix], suffix)

if __name__ == "__main__":
    unittest.main()
