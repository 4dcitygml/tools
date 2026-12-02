# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The editors' screens over HTTP: what the attribute and the texture editor's pages read from the clone.

Every request goes through the address table of tests/screens_http.py with the headers a page of that
screen sends. The sends and the copies of what was sent are in test_screens_http_send.py.
"""
from __future__ import annotations

import urllib.parse

import pytest

from tests.machine import require
from tests.screens_http import ATTRIBUTE_EDIT, GID, JPEG_1PX, OPT_DICT, OPT_STR, PICTURE, TILE, Screens, refused, shape

@pytest.fixture(autouse=True)
def _git_on_path():
    require("git")      # the screens' clone is a git repository: without git the test fails, naming it (rule 12)
EDITORS = ["attr", "tex"]


@pytest.fixture(scope="module")
def screens():
    """One start for the module: nothing here writes (the sends have their own file)."""
    with Screens() as s:
        yield s


@pytest.mark.parametrize("screen", EDITORS)
@pytest.mark.parametrize("route", ["page", "viewer"])
def test_the_editors_pages_are_served(screens, screen, route):
    got = screens.get(screen, route)
    assert (got.status, got.type) == (200, "text/html"), f"{screen} {route}: {got.status} {got.type}"


@pytest.mark.parametrize("screen", EDITORS)
def test_the_citys_logo(screens, screen):
    got = screens.get(screen, "logo")
    assert (got.status, got.type) == (200, "image/png") and got.body.startswith(b"\x89PNG")


def test_the_chooser_page_and_its_tiles(screens):
    got = screens.get("chooser", "page")
    assert (got.status, got.type) == (200, "text/html"), f"chooser page: {got.status} {got.type}"
    got = screens.get("chooser", "tiles").json
    shape(got, {"tiles": list}, "tiles")
    (tile,) = got["tiles"]
    shape(tile, {"code": str, "bounds": list, "size": int}, "tiles[]")
    assert tile["code"] == TILE and len(tile["bounds"]) == 4 and all(isinstance(v, float) for v in tile["bounds"])


def test_a_tile_with_its_footprints_for_the_chooser(screens):
    got = screens.get("chooser", "tile", tile=TILE).json
    shape(got, {"tile": {"code": str, "bounds": list, "buildings": list}}, "tile")
    (building,) = got["tile"]["buildings"]
    assert sorted(building) == ["buildingID", "center", "footprint", "gid"], sorted(building)   # what the map draws, no more
    assert (building["gid"], building["buildingID"]) == (GID, "bldg-1")
    refused(screens.get("chooser", "tile", tile="99999999"), 404, "a tile that is not there")


@pytest.mark.parametrize("screen", EDITORS)
def test_the_evidence_documents(screens, screen):
    got = screens.get(screen, "building", tile=TILE, gid=GID).json
    (resource,) = got["resources"]
    shape(resource, {"path": str, "name": str}, "resources[]")
    link = urllib.parse.urljoin(screens.url(screen, "page"), resource["path"])     # the page's link to it
    doc = screens.raw("GET", link, screens.page_headers(screen))
    assert (doc.status, doc.body) == (200, b"evidence\n"), f"the evidence link {resource['path']} answered {doc.status}"


@pytest.mark.parametrize("screen", EDITORS)
def test_the_code_lists(screens, screen):
    got = screens.get(screen, "codelists").json
    assert got == {"DataQualityAttribute_thematicSrcDesc.xml": {"801": got["DataQualityAttribute_thematicSrcDesc.xml"]["801"]}}
    assert isinstance(got["DataQualityAttribute_thematicSrcDesc.xml"]["801"], str)


@pytest.mark.parametrize("screen", EDITORS)
def test_the_clones_state(screens, screen):
    got = screens.get(screen, "status").json
    shape(got, {"branch": str, "dirty": list}, "status")
    assert (got["branch"], got["dirty"]) == ("main", [])


@pytest.mark.parametrize("screen", EDITORS)
def test_what_a_send_would_do(screens, screen):
    got = screens.get(screen, "submission").json
    shape(got, {"account": OPT_STR, "identity": {"name": str, "email": str}, "upstream": OPT_STR,
                "policy": OPT_DICT, "blocked": str}, "submission")
    shape(got["policy"], {"version": str, "text": str}, "submission.policy")
    assert (got["account"], got["upstream"], got["blocked"], got["policy"]["version"]) == \
        ("alice", "4dcitygml/sample-tokyo-station", "", "2026-11-29")


@pytest.mark.parametrize("screen", EDITORS)
def test_a_building_with_its_attributes(screens, screen):
    building = screens.get(screen, "building", tile=TILE, gid=GID).json["building"]
    shape(building, {"gid": str, "buildingID": str, "codelists": dict, "items": list}, "building")
    assert (building["gid"], building["buildingID"]) == (GID, "bldg-1")
    leaves = [leaf for item in building["items"] for leaf in item["leaves"]]
    for leaf in leaves:
        shape(leaf, {"tag": str, "index": int, "value": str, "label": str, "qname": str, "readonly": bool}, "items[].leaves[]")
    assert {"tag": "storeysAboveGround", "value": "2"}.items() <= next(leaf for leaf in leaves if leaf["tag"] == "storeysAboveGround").items()


@pytest.mark.parametrize("screen", EDITORS)
def test_a_building_for_the_3d_view(screens, screen):
    got = screens.get(screen, "building", tile=TILE, gid=GID).json
    shape(got, {"building": {"lod2": list, "tex": dict, "coords": list, "base": float, "height": float,
                             "buildingID": str, "gid": str}}, "building")
    assert len(got["building"]["lod2"]) == 5          # the ground and four walls
    for face in got["building"]["lod2"]:
        shape(face, {"id": str, "pts": list}, "building.lod2[]")


@pytest.mark.parametrize("screen", EDITORS)
def test_a_texture_image_and_the_evidence_folder_stay_inside_the_data(screens, screen):
    got = screens.get(screen, "texture", path=PICTURE)
    assert (got.status, got.type, got.body) == (200, "image/jpeg", JPEG_1PX)
    refused(screens.get(screen, "texture", path="..%2F..%2F..%2F4dcitygml.json"), 403, "a texture path out of the data")
    refused(screens.get(screen, "raw", path="..%2F4dcitygml.json"), 403, "an evidence path out of the data")


@pytest.mark.parametrize("screen", EDITORS)
@pytest.mark.parametrize("route, parts", [("building", {"tile": "99999999", "gid": GID}), ("building", {"tile": TILE, "gid": "no-such-building"}),
                                          ("copy", {"commit": "0" * 40}), ("missing", {})])
def test_what_is_not_there_is_404(screens, screen, route, parts):
    refused(screens.get(screen, route, **parts), 404, f"{screen} {route} of what is not there")


def test_the_texture_editors_standard_tone(screens):
    got = screens.get("tex", "tone_standard").json
    shape(got, {"ok": bool, "standard": OPT_DICT}, "tone standard")


def test_the_faces_of_a_building_for_the_texture_editor(screens):
    got = screens.get("tex", "faces", tile=TILE, gid=GID).json
    shape(got, {"faces": list, "newAtlas": dict, "atlases": dict, "walls": list}, "faces")
    assert len(got["faces"]) == 4                      # the walls
    for face in got["faces"]:
        shape(face, {"pid": str, "img": str, "uv": list, "ring2d": list, "ring3d": list, "was": type(None), "shared": int, "wall": int}, "faces[]")
    shape(got["newAtlas"], {"img": str}, "faces.newAtlas")
    for wall in got["walls"]:
        shape(wall, {"id": int, "faces": list}, "walls[]")
    refused(screens.get("tex", "faces", tile=TILE, gid="no-such-building"), 404, "the faces of no building")


@pytest.mark.parametrize("screen", EDITORS)
def test_the_checks_before_a_send(screens, screen):
    got = screens.post(screen, "pretest", ATTRIBUTE_EDIT).json
    shape(got, {"passed": bool, "checks": list, "note": str}, "pretest")
    assert got["passed"] is True
    for check in got["checks"]:
        shape(check, {"status": str, "label": str, "detail": str}, "pretest.checks[]")


@pytest.mark.parametrize("screen", EDITORS)
def test_the_reason_text_before_a_send(screens, screen):
    got = screens.post(screen, "preview", ATTRIBUTE_EDIT).json
    shape(got, {"summary": str, "repoLang": str, "city": str}, "pr-preview")
    assert got["repoLang"] == "en" and got["summary"]


@pytest.mark.parametrize("screen", EDITORS)
def test_a_send_without_its_tile_and_an_unknown_post_are_refused(screens, screen):
    refused(screens.post(screen, "send", {"reason": "x"}), 400, "a send without its tile")
    refused(screens.raw("POST", screens.url(screen, "missing"), screens.page_headers(screen, post=True), b"{}"), 404, "an unknown POST")


@pytest.mark.parametrize("screen", EDITORS)
def test_without_an_account_the_send_is_blocked_before_anything_is_written(screen):
    with Screens(signed_in=False) as s:
        got = s.get(screen, "submission").json
        assert got["account"] is None and isinstance(got["blocked"], str) and got["blocked"]
        refused(s.post(screen, "send", ATTRIBUTE_EDIT if screen == "attr" else {**ATTRIBUTE_EDIT, "consentCC0": True}), 400, "a send without an account")
        got = s.get(screen, "status").json
        assert (got["branch"], got["dirty"]) == ("main", [])
