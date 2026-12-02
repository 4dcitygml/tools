# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""No whole-tile XML tree: the chooser's tiles come from a streaming read of the map data (Repo.footprints), a
building from its own bytes (Repo.building), the textures from a streaming index of the tile's appearance
(Repo.textures). Each gives what the whole-tree parse gave (computed here, in the test, from ET.fromstring of the
file), each is cached by the file's stamp, and the chooser starts the texture index when it loads a tile."""
from __future__ import annotations

import json
import tempfile
import xml.etree.ElementTree as ET
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.screens_http import GID, building_gml
from tests.citygml import NAMESPACES
from tests.support import load_app, route

tex = load_app("tex_app_footprints", "tools/tex_editor/app.py")
attr = tex.attr
faces_module = attr.citygml_faces
chooser = load_app("chooser_app_footprints", "tools/chooser/app.py")

V2 = " ".join(f'xmlns:{p}="{NAMESPACES["2.0"][p]}"' for p in ("core", "bldg", "app", "gml", "uro"))
V2_APP = V2  # the appearance namespace is declared on the root
V1 = " ".join(f'xmlns:{p or "core"}="{NAMESPACES["1.0"][p]}"' for p in ("", "bldg", "gml"))   # 1.0 with the core: prefix


def ring(*points) -> str:
    return ("<gml:LinearRing><gml:posList>" + " ".join(f"{x} {y} {z}" for x, y, z in [*points, points[0]])
            + "</gml:posList></gml:LinearRing>")


def square(x, y, d, z=0.0):
    return ring((x, y, z), (x + d, y, z), (x + d, y + d, z), (x, y + d, z))


def lod0(r):
    return f"<bldg:lod0RoofEdge><gml:MultiSurface><gml:surfaceMember><gml:Polygon><gml:exterior>{r}</gml:exterior></gml:Polygon></gml:surfaceMember></gml:MultiSurface></bldg:lod0RoofEdge>"


def lod1(*rings):
    faces = "".join(f"<gml:surfaceMember><gml:Polygon><gml:exterior>{r}</gml:exterior></gml:Polygon></gml:surfaceMember>" for r in rings)
    return f"<bldg:lod1Solid><gml:Solid><gml:exterior><gml:CompositeSurface>{faces}</gml:CompositeSurface></gml:exterior></gml:Solid></bldg:lod1Solid>"


def ground(r):
    return f"<bldg:boundedBy><bldg:GroundSurface><bldg:lod2MultiSurface><gml:MultiSurface><gml:surfaceMember><gml:Polygon><gml:exterior>{r}</gml:exterior></gml:Polygon></gml:surfaceMember></gml:MultiSurface></bldg:lod2MultiSurface></bldg:GroundSurface></bldg:boundedBy>"


def member(gid, body, bid=None):
    ident = f' gml:id="{gid}"' if gid else ""
    tail = f"<uro:buildingID>{bid}</uro:buildingID>" if bid else ""
    return f"<core:cityObjectMember><bldg:Building{ident}>{body}{tail}</bldg:Building></core:cityObjectMember>"


def city_model(ns, srs, *members, extra=""):
    env = (f'<gml:boundedBy><gml:Envelope srsName="{srs}" srsDimension="3"><gml:lowerCorner>0 0 0</gml:lowerCorner>'
           f'<gml:upperCorner>1 1 1</gml:upperCorner></gml:Envelope></gml:boundedBy>') if srs else ""
    return f'<?xml version="1.0" encoding="UTF-8"?><core:CityModel {ns}>{env}{"".join(members)}{extra}</core:CityModel>'


def poly(pid, points, ring_id="", hole=None, hole_id=""):
    rid = f' gml:id="{ring_id}"' if ring_id else ""
    inner = ""
    if hole:
        hid = f' gml:id="{hole_id}"' if hole_id else ""
        inner = "<gml:interior>" + ring(*hole).replace("<gml:LinearRing>", f"<gml:LinearRing{hid}>") + "</gml:interior>"
    return (f'<gml:surfaceMember><gml:Polygon gml:id="{pid}"><gml:exterior>'
            + ring(*points).replace("<gml:LinearRing>", f"<gml:LinearRing{rid}>") + f"</gml:exterior>{inner}</gml:Polygon></gml:surfaceMember>")


def surface(kind, *polys):
    return (f"<bldg:boundedBy><bldg:{kind}><bldg:lod2MultiSurface><gml:MultiSurface>{''.join(polys)}"
            f"</gml:MultiSurface></bldg:lod2MultiSurface></bldg:{kind}></bldg:boundedBy>")


def wall(lat, lon, d=0.0001, h=10.0):
    return [(lat, lon, 0.0), (lat, lon + d, 0.0), (lat, lon + d, h), (lat, lon, h)]


def coords(n, ring_id=""):
    attr_ = f' ring="#{ring_id}"' if ring_id else ""
    vals = " ".join(f"{(i % 2) * 0.5 + 0.125} {(i // 2) * 0.25}" for i in range(n + 1))
    return f"<app:textureCoordinates{attr_}>{vals}</app:textureCoordinates>"


def texture(img, *targets):
    return (f"<app:surfaceDataMember><app:ParameterizedTexture><app:imageURI>{img}</app:imageURI>"
            + "".join(f'<app:target uri="#{pid}"><app:TexCoordList>{"".join(cs)}</app:TexCoordList></app:target>' for pid, cs in targets)
            + "</app:ParameterizedTexture></app:surfaceDataMember>")


# Two textured buildings and one without textures; the appearance is tile-wide at the end, as in the Tokyo-station data:
# a.jpg is building A's own (a ring target, and a face with a hole), b.jpg building B's own (a polygon target: its
# rings carry no id), shared.jpg one atlas of both (each building's faces on it are laid out afresh on an image of its own).
HOLE = [(35.6800, 139.76502, 2.0), (35.6800, 139.76508, 2.0), (35.6800, 139.76508, 8.0), (35.6800, 139.76502, 8.0)]
TEXTURED = city_model(
    V2_APP, "EPSG:6697",
    member("tex-a", surface("GroundSurface", poly("a-g", [(35.68, 139.765, 0), (35.68, 139.7651, 0), (35.6801, 139.7651, 0)], "a-g-r"))
           + surface("WallSurface", poly("a-w1", wall(35.6801, 139.765), "a-w1-r"))
           + surface("WallSurface", poly("a-w2", wall(35.6800, 139.765), "a-w2-r", HOLE, "a-w2-h"))
           + surface("WallSurface", poly("a-w3", wall(35.6802, 139.765), "a-w3-r")), "A"),
    member("tex-b", surface("WallSurface", poly("b-w1", wall(35.6810, 139.766)))
           + surface("WallSurface", poly("b-w2", wall(35.6811, 139.766))), "B"),
    member("tex-none", surface("WallSurface", poly("n-w1", wall(35.6820, 139.767)))
           + surface("WallSurface", poly("n-w2", [(35.6820, 139.7671, 0), (35.6821, 139.7671, 0), (35.6821, 139.7671, 10), (35.6820, 139.7671, 10)])), "N"),
    extra="<app:appearanceMember><app:Appearance><app:theme>rgbTexture</app:theme>"
          + texture("a.jpg", ("a-w1", [coords(4, "a-w1-r")]), ("a-w2", [coords(4, "a-w2-r"), coords(4, "a-w2-h")]))
          + texture("b.jpg", ("b-w1", [coords(4)]))
          + "</app:Appearance></app:appearanceMember>"
          + "<app:appearanceMember><app:Appearance><app:theme>rgbTexture</app:theme>"
          + texture("shared.jpg", ("a-w3", [coords(4, "a-w3-r")]), ("b-w2", [coords(4)]))
          + "</app:Appearance></app:appearanceMember>")

# The byte scan of the appearance meets what the tree never saw: CityGML 1.0, the appearance namespace declared on
# the appearance only (as the texture editor writes a new one), a target split over lines with its uri last in single
# quotes, an image with spaces around it, a target without coordinates, an empty texture, a texture with attributes.
APPEARANCE_10 = "http://www.opengis.net/citygml/appearance/1.0"
TEXTURED_10 = city_model(
    V1, "EPSG:6697",
    member("v1-tex", surface("WallSurface", poly("w1", wall(35.6890, 139.774), "r1"))
           + surface("WallSurface", poly("w2", wall(35.6891, 139.774), "r2"))),
    extra=f'<ap:appearanceMember xmlns:ap="{APPEARANCE_10}"><ap:Appearance><ap:surfaceDataMember><ap:ParameterizedTexture/>'
          '</ap:surfaceDataMember><ap:surfaceDataMember>\n<ap:ParameterizedTexture gml:id="pt-1">\n'
          '\t<ap:imageURI> v1.jpg </ap:imageURI>\n'
          f"\t<ap:target\n\t\tother='x'\n\t\turi='#w1'\n\t><ap:TexCoordList>\n{coords(4, 'r1').replace('app:', 'ap:')}\n</ap:TexCoordList></ap:target>\n"
          '\t<ap:target uri="#w2"/>\n'
          '</ap:ParameterizedTexture></ap:surfaceDataMember></ap:Appearance></ap:appearanceMember>')

TILES = {
    # the fixture city's building of the screens' tests: the ground surface only
    "53394611": building_gml(),
    # every footprint source, in their order of precedence, and members that are not read
    "53394612": city_model(
        V2, "http://www.opengis.net/def/crs/EPSG/0/6697",
        member("lod0-and-lod1", lod1(square(35.681, 139.766, 0.0002, 5), square(35.69, 139.77, 0.0002, 9))
               + lod0(square(35.682, 139.767, 0.0001)), "b-1"),
        member("lod1-first-ring", lod1(square(35.683, 139.768, 0.0002, 5), square(35.684, 139.769, 0.0003, 9)), "b-2"),
        member("ground-in-a-part", "<bldg:consistsOfBuildingPart><bldg:BuildingPart>"
               + ground(square(35.685, 139.770, 0.0001)) + "</bldg:BuildingPart></bldg:consistsOfBuildingPart>"),
        member("no-geometry", "<bldg:storeysAboveGround>2</bldg:storeysAboveGround>", "b-4"),
        member("", ground(square(35.686, 139.771, 0.0001))),   # no gml:id: not a building of the tile
        '<core:cityObjectMember><bldg:BuildingInstallation gml:id="not-a-building"/></core:cityObjectMember>',
        extra='<app:appearanceMember><app:Appearance><app:surfaceDataMember><app:X3DMaterial gml:id="m"/>'
              '</app:surfaceDataMember></app:Appearance></app:appearanceMember>'),
    # a projected file: the transform its Envelope names (UTM zone 32)
    "53394613": city_model(V2, "EPSG:25832", member("utm", ground(square(691000.0, 5335000.0, 12.0)))),
    # no Envelope: the CRS the city declares (EPSG:6697)
    "53394614": city_model(V2, "", member("declared", lod0(square(35.687, 139.772, 0.0001)))),
    # a CRS the tools do not know: no footprint, never read as latitude and longitude
    "53394621": city_model(V2, "EPSG:9999", member("unknown-crs", ground(square(1000.0, 2000.0, 10.0)))),
    # CityGML 1.0
    "53394622": city_model(V1, "EPSG:6697", member("v1", lod1(square(35.688, 139.773, 0.0002, 3)))),
    "53394623": TEXTURED,
    "53394624": TEXTURED_10,
}


def make_city(root: Path) -> Path:
    bldg = root / "city" / "udx" / "bldg"
    bldg.mkdir(parents=True)
    (root / "city" / "codelists").mkdir()
    (root / "4dcitygml.json").write_text(json.dumps({
        "repo": "4dcitygml/sample-tokyo-station", "building_id": {"type": "uro:buildingID"}, "dialect": "plateau",
        "data_dirs": ["city"], "crs": "EPSG:6697", "min_hub": "hub-v3.0.0"}), encoding="utf-8")
    for code, text in TILES.items():
        (bldg / f"{code}_bldg_6697_op.gml").write_text(text, encoding="utf-8")
    return root


class WholeTree:
    """The old path, here only: the whole file as one tree (ET.fromstring), every building of it parsed with the
    same _parse_building, the tile-wide texture map (texture_rings + face_texture over every face)."""

    def __init__(self, repo, code):
        path = repo.tile_path(code)
        raw = path.read_bytes()
        spans = attr.building_spans(raw)
        root = ET.fromstring(raw)
        ns = attr.ns_for_root(root)
        tf = attr.citygml_dialect.file_transformer(root, ns, repo._crs or "")
        self.code, self.bounds, self.order, self.buildings, self.codelists, keys = code, repo._tile_bounds(code, path), [], {}, {}, {}
        for m in root.findall(f"{{{ns['core']}}}cityObjectMember"):
            bel = m.find(f"{{{ns['bldg']}}}Building")
            gid = bel.get(f"{{{ns['gml']}}}id", "") if bel is not None else ""
            if gid and gid in spans:
                s, e = spans[gid]
                self.buildings[gid] = repo._parse_building(bel, raw[s:e], ns, tf, path.parent, self.codelists, keys)
                self.order.append(gid)
        by_ring, by_poly = faces_module.texture_rings(root, ns)
        self.texmap = {f["id"]: t for b in self.buildings.values() for f in b["lod2"]
                       if (t := faces_module.face_texture(f, by_ring, by_poly)) is not None}
        self.pid2gid = {f["id"]: gid for gid, b in self.buildings.items() for f in b["lod2"] if f["id"]}
        self.img_pids = {}
        self.targets = {}   # image -> its distinct targets (what "shared" counts, decided 2026-12-02)
        for img, pid, _ in faces_module.textures(root, ns):
            self.targets.setdefault(img, {})[pid] = None
        self.targets = {img: list(pids) for img, pids in self.targets.items()}
        for pid, info in self.texmap.items():
            self.img_pids.setdefault(info["img"], []).append(pid)

    def tile_json(self):
        return {"code": self.code, "bounds": self.bounds,
                "buildings": [{k: self.buildings[g][k] for k in ("gid", "buildingID", "footprint", "center")} for g in self.order]}


def old_repo(repo, code):
    """The same TexRepo answering from the whole tree, as the editors did before: building_json and faces_json run
    their own code over it."""
    old = WholeTree(repo, code)
    patched = lambda: mock.patch.multiple(  # noqa: E731  (a fresh patch for each use)
        repo,
        building=lambda c, gid: {**old.buildings[gid], "codelists": old.codelists},
        texmap=lambda c, faces: {f["id"]: old.texmap[f["id"]] for f in faces if f["id"] in old.texmap},
        textures=lambda c: {"targets": old.targets},
        _owners=lambda c, gid, faces, img: {old.pid2gid.get(p) for p in old.img_pids[img]} - {None},
    )
    return old, patched


class FootprintsFixture(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = tex.TexRepo(make_city(Path(temp.name)))


class TestTheStreamingReadGivesWhatTheFullParseGives(FootprintsFixture):
    def test_every_tile_of_the_fixture_city_matches_the_full_parse(self):
        self.assertEqual(set(self.repo.tile_files()), set(TILES))
        for code in TILES:
            with self.subTest(tile=code):
                self.assertEqual(self.repo.tile_json(code), WholeTree(self.repo, code).tile_json())

    def test_every_building_and_its_faces_match_the_whole_tree(self):
        for code in TILES:
            old, patched = old_repo(self.repo, code)
            for gid in old.order:
                with self.subTest(tile=code, building=gid):
                    with patched():
                        before = (self.repo.building_json(code, gid), self.repo.faces_json(code, gid))
                    self.assertEqual((self.repo.building_json(code, gid), self.repo.faces_json(code, gid)), before)

    def test_the_appearance_fixture_has_a_shared_atlas_a_ring_a_polygon_and_a_hole(self):
        code = "53394623"
        a = {f["pid"]: f for f in self.repo.faces_json(code, "tex-a")["faces"]}
        b = {f["pid"]: f for f in self.repo.faces_json(code, "tex-b")["faces"]}
        self.assertEqual({p: (f["img"], f["shared"], (f["was"] or {}).get("img")) for p, f in {**a, **b}.items()},
                         {"a-w1": ("a.jpg", 2, None), "a-w2": ("a.jpg", 2, None), "a-w3": ("__new__/tex-a", 1, "shared.jpg"),
                          "b-w1": ("b.jpg", 1, None), "b-w2": ("__new__/tex-b", 1, "shared.jpg")})
        tex_a = self.repo.building_json(code, "tex-a")["tex"]
        self.assertEqual(len(tex_a["a-w2"]["holes"]), 1)
        self.assertEqual(self.repo.faces_json(code, "tex-none")["newAtlas"], {"img": "__new__/tex-none"})

    def test_the_byte_scan_reads_a_10_appearance_declared_on_itself_and_split_over_lines(self):
        code = "53394624"
        self.assertEqual(self.repo.textures(code)["targets"], {"v1.jpg": ["w1", "w2"]})
        self.assertEqual(set(self.repo.building_json(code, "v1-tex")["tex"]), {"w1"})
        self.assertEqual([(f["pid"], f["img"], f["shared"], f["was"]) for f in self.repo.faces_json(code, "v1-tex")["faces"]],
                         [("w1", "v1.jpg", 2, None)])

    def test_a_building_is_parsed_from_its_own_bytes(self):
        code = "53394623"
        size = self.repo.tile_path(code).stat().st_size
        with mock.patch.object(attr.safe_xml, "fromstring", wraps=attr.safe_xml.fromstring) as parsed:
            self.repo.building(code, "tex-b")
        self.assertEqual(parsed.call_count, 1)
        self.assertLess(len(parsed.call_args.args[0]), size / 2)
        with self.assertRaises(KeyError):
            self.repo.building(code, "no-such-building")

    def test_a_buildings_textures_are_parsed_from_its_targets_only(self):
        code = "53394623"
        size = self.repo.tile_path(code).stat().st_size
        self.repo.building(code, "tex-b")
        with mock.patch.object(attr.safe_xml, "fromstring", wraps=attr.safe_xml.fromstring) as parsed:
            self.assertEqual(set(self.repo.building_json(code, "tex-b")["tex"]), {"b-w1", "b-w2"})
        self.assertEqual(parsed.call_count, 1)
        self.assertLess(len(parsed.call_args.args[0]), size / 4)
        self.assertNotIn("by_ring", self.repo.textures(code))

    def test_the_fixture_covers_each_footprint_source_and_the_transforms(self):
        got = {b["gid"]: b for code in TILES for b in self.repo.tile_json(code)["buildings"]}
        self.assertEqual(set(got), {GID, "lod0-and-lod1", "lod1-first-ring", "ground-in-a-part", "no-geometry",
                                    "utm", "declared", "unknown-crs", "v1", "tex-a", "tex-b", "tex-none", "v1-tex"})
        self.assertEqual(got["lod0-and-lod1"]["footprint"][0], [35.682, 139.767])   # lod0RoofEdge before lod1Solid
        self.assertEqual(got["lod1-first-ring"]["footprint"][0], [35.683, 139.768])  # the solid's first ring
        self.assertEqual(got["ground-in-a-part"]["center"], [35.68505, 139.77005])
        self.assertEqual((got["no-geometry"]["footprint"], got["no-geometry"]["center"]), ([], None))
        self.assertEqual(got["lod0-and-lod1"]["buildingID"], "b-1")
        lat, lon = got["utm"]["center"]
        self.assertTrue(48.0 < lat < 48.3 and 11.5 < lon < 11.7, got["utm"]["center"])
        self.assertEqual(got["declared"]["footprint"][0], [35.687, 139.772])
        self.assertEqual(got["unknown-crs"]["footprint"], [])
        self.assertEqual(got["v1"]["footprint"][0], [35.688, 139.773])


class TestFootprintsAreCachedByTheFilesStamp(FootprintsFixture):
    def test_read_once_and_again_only_when_the_file_changes(self):
        code = "53394612"
        with mock.patch.object(self.repo, "_read_footprints", wraps=self.repo._read_footprints) as read:
            first = self.repo.footprints(code)
            self.assertIs(self.repo.footprints(code), first)
            self.assertEqual(read.call_count, 1)
            path = self.repo.tile_path(code)
            path.write_text(city_model(V2, "EPSG:6697", member("only-one", lod0(square(35.6, 139.7, 0.0001)))), encoding="utf-8")
            self.assertEqual([b["gid"] for b in self.repo.footprints(code)["buildings"]], ["only-one"])
            self.assertEqual(read.call_count, 2)

    def test_the_texture_index_and_a_building_are_read_once_until_the_file_changes(self):
        code = "53394623"
        with mock.patch.object(self.repo, "_read_textures", wraps=self.repo._read_textures) as textures, \
                mock.patch.object(self.repo, "_read_building", wraps=self.repo._read_building) as building:
            self.repo.building_json(code, "tex-a")
            self.repo.faces_json(code, "tex-a")
            self.assertEqual((textures.call_count, building.call_count), (1, 1))
            self.repo.tile_path(code).write_text(TEXTURED.replace("a.jpg", "a2.jpg"), encoding="utf-8")
            self.assertEqual(self.repo.building_json(code, "tex-a")["tex"]["a-w1"]["img"], "a2.jpg")
            self.assertEqual((textures.call_count, building.call_count), (2, 2))


class TestTheChoosersTileStartsTheTextureIndex(unittest.TestCase):
    def test_loading_a_tile_answers_its_footprints_and_reads_its_textures_in_the_background(self):
        data = SimpleNamespace(tile_json=lambda code: {"code": code}, textures=mock.Mock())
        started, answered = [], []

        class Thread:
            def __init__(self, target, args, name, daemon):
                started.append((name, daemon))
                self.run = lambda: target(*args)

            def start(self):
                self.run()

        tile = route(chooser.routes(lambda: data, lambda: []), r"/api/tile/([^/]+)")
        with mock.patch.object(chooser.threading, "Thread", Thread):
            tile(SimpleNamespace(_json=answered.append), ["/api/tile/53394611", "53394611"])
        self.assertEqual(answered, [{"ok": True, "tile": {"code": "53394611"}}])
        self.assertEqual(started, [("citygml-textures", True)])
        data.textures.assert_called_once_with("53394611")

    def test_a_tile_whose_textures_cannot_be_read_is_only_said(self):
        data = SimpleNamespace(textures=mock.Mock(side_effect=ValueError("not CityGML")))
        with mock.patch("builtins.print") as said:
            chooser._read_textures(data, "t")
        self.assertIn("t: textures not read in advance (ValueError)", said.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
