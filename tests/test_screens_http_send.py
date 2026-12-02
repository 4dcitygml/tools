# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""A send from each editor over HTTP, end to end against the in-memory GitHub, and what the hub then shows:
the editor's copy of what was sent reopens it, the proposal is in the hub's list, and the screen of the
city's people shows it in its parts (head, content, 3D views and their models and images, history) and
answers its actions. Every request goes through the address table of tests/screens_http.py.
"""
from __future__ import annotations

import base64
import urllib.parse

import pytest

from tests.machine import require
from tests.screens_http import ATTRIBUTE_EDIT, GID, JPEG_1PX, OPT_STR, PICTURE, TILE, Screens, refused, shape

@pytest.fixture(autouse=True)
def _git_on_path():
    require("git")      # the screens' clone is a git repository: without git the test fails, naming it (rule 12)

SENT = {"ok": bool, "receipt": int, "issueUrl": str, "commit": str}
ROW = {"number": int, "title": str, "url": str, "status": str, "next": str, "updated": str, "copy": str}
QUEUE_ROW = {"number": int, "kind": str, "title": str, "author": str, "run": str, "state": str, "stuck": str,
             "looked": int, "needed": int, "over": bool, "later": int, "gid": str}
HEAD = {"head": str, "number": int, "title": str, "author": str, "run": str, "state": str, "result": str,
        "description": str, "building": str, "returned": bool, "over": bool, "self": bool, "oks": list, "mergeable": bool, "looked": int}
ACTED = {"ok": bool, "text": str, "note": OPT_STR, "outcome": str}


@pytest.fixture
def screens():
    with Screens() as s:
        yield s


def texture_send(s) -> dict:
    """The texture editor's send of a new photo on the first wall, as its page sends it."""
    faces = s.get("tex", "faces", tile=TILE, gid=GID).json
    return {"tile": TILE, "gid": GID, "faceCount": 1, "faces": [faces["faces"][0]["pid"]], "consentCC0": True,
            "policyVersion": "2026-11-29", "reason": "Photographed from the street.",
            "images": [{"orig": faces["newAtlas"]["img"], "data": base64.b64encode(JPEG_1PX).decode()}]}


def listed(s, commit: str) -> dict:
    """The hub's list row of the proposal whose copy is `commit` (the page's refresh)."""
    got = s.post("hub", "refresh", {}).json
    rows = [row for row in got["proposals"] if row["copy"] == commit]
    assert len(rows) == 1, f"the hub's list does not hold the proposal sent as {commit}: {got['proposals']}"
    shape(rows[0], ROW, "contributions.proposals[]")
    return rows[0]


def test_an_attribute_proposal_is_sent_reopened_and_listed(screens):
    s = screens
    assert s.get("attr", "submission").json["blocked"] == ""
    sent = s.post("attr", "send", ATTRIBUTE_EDIT).json
    shape(sent, SENT, "send")
    copy = s.get("attr", "copy", commit=sent["commit"]).json
    shape(copy, {"tile": str, "building": str, "reason": str, "changes": list, "sourceSelections": list, "left": list}, "copy")
    assert (copy["tile"], copy["building"], copy["reason"]) == (TILE, GID, ATTRIBUTE_EDIT["reason"])
    assert [(c["key"], c["new"]) for c in copy["changes"]] == [("storeysAboveGround#0", "3")]
    assert copy["sourceSelections"] == ATTRIBUTE_EDIT["sourceSelections"]
    row = listed(s, sent["commit"])
    assert (row["number"], row["next"]) == (sent["receipt"], "wait")
    queue = s.get("city", "queue").json
    assert [r["number"] for r in queue["waiting"]] == [sent["receipt"]]
    shape(queue["waiting"][0], QUEUE_ROW, "screen.waiting[]")


def test_a_texture_proposal_is_sent_and_its_copy_reopens_with_its_images(screens):
    s = screens
    sent = s.post("tex", "send", texture_send(s)).json
    shape(sent, SENT, "send")
    copy = s.get("tex", "copy", commit=sent["commit"]).json
    shape(copy, {"tile": str, "building": str, "reason": str, "faces": list, "images": list, "left": list}, "copy")
    (image,) = copy["images"]
    shape(image, {"orig": str, "path": str}, "copy.images[]")
    got = s.get("tex", "copy_image", commit=sent["commit"], path=urllib.parse.quote(image["path"]))
    assert (got.status, got.type) == (200, "image/jpeg") and got.body.startswith(b"\xff\xd8\xff")
    refused(s.get("tex", "copy_image", commit="0" * 40, path=urllib.parse.quote(image["path"])), 404, "an image of no copy")
    listed(s, sent["commit"])


def test_a_send_cut_off_keeps_its_copy_and_the_send_again_names_the_earlier_one(screens):
    s = screens
    s.github.writes_left = 1                          # the connection is lost after the issue was made
    failed = s.post("attr", "send", ATTRIBUTE_EDIT)
    refused(failed, 400, "a send that lost its connection")
    shape(failed.json, {"copy": str}, "the failed send")
    s.github.writes_left, s.github.down = None, False
    copy = s.get("attr", "copy", commit=failed.json["copy"]).json
    assert copy["reason"] == ATTRIBUTE_EDIT["reason"]
    again = s.post("attr", "send", {**ATTRIBUTE_EDIT, "earlier": failed.json["copy"]}).json
    shape(again, {**SENT, "earlierNote": str}, "the send again")
    listed(s, again["commit"])


def test_the_citys_people_see_a_texture_proposal_in_its_parts(screens):
    s = screens
    sent = s.post("tex", "send", texture_send(s)).json
    number = sent["receipt"]
    assert s.post("hub", "auth_use", {"login": "bob"}).json["ok"] is True       # one of the city's people looks at alice's proposal
    detail = s.get("city", "detail", number=number).json
    shape(detail, HEAD, "screen detail")
    assert (detail["head"], detail["author"], detail["self"]) == (sent["commit"], "alice", False)
    content = s.get("city", "content", number=number).json
    shape(content, {"head": str, "building": str, "rights": str, "changes": list, "images": list, "files": list, "boxes": list}, "screen content")
    assert content["head"] == detail["head"]
    assert sorted(f["status"] for f in content["files"]) == ["A", "M"]
    for box in content["boxes"]:
        shape(box, {"name": str, "text": str, "reason": str}, "content.boxes[]")
    items = s.get("city", "items", number=number).json
    shape(items, {"head": str, "buildings": list}, "screen items")
    assert (items["head"], items["buildings"]) == (detail["head"], [])         # a texture proposal changes no item of the building
    views = s.get("city", "views", number=number).json
    shape(views, {"head": str, "views": {"before": str, "after": str, "compare": bool}, "googleMapsEmbedUrl": str, "googleEarthUrl": str}, "screen views")
    assert views["views"]["compare"] is True
    for side in ("before", "after"):
        viewer = s.raw("GET", urllib.parse.urljoin(s.url("city", "page"), views["views"][side]), s.page_headers("city"))
        assert (viewer.status, viewer.type) == (200, "text/html"), f"the {side} view's page answered {viewer.status}"
        model = s.get("city", "model", number=number, side=side, tile=TILE, gid=GID).json
        shape(model, {"building": {"lod2": list, "tex": dict, "coords": list}}, f"the {side} model")
    after = s.get("city", "model", number=number, side="after", tile=TILE, gid=GID).json["building"]["tex"]
    (new_image,) = {face["img"] for face in after.values()}
    got = s.get("city", "picture", number=number, side="after", path=new_image)
    assert (got.status, got.type) == (200, "image/jpeg") and got.body.startswith(b"\xff\xd8\xff")
    got = s.get("city", "picture", number=number, side="before", path=PICTURE)
    assert (got.status, got.type, got.body) == (200, "image/jpeg", JPEG_1PX)
    refused(s.get("city", "picture", number=number, side="before", path="..%2F4dcitygml.json"), 500, "a picture out of the data")
    refused(s.get("city", "model", number=number, side="after", tile=TILE, gid="other"), 500, "the model of another building")
    history = s.get("city", "history", number=number).json
    shape(history, {"history": list}, "screen history")


def test_the_citys_people_act_on_a_proposal(screens):
    s = screens
    sent = s.post("attr", "send", ATTRIBUTE_EDIT).json
    number = sent["receipt"]
    s.post("hub", "auth_use", {"login": "bob"})
    content = s.get("city", "content", number=number).json
    yes = {box["name"]: "yes" for box in content["boxes"]}
    # before the city's run has passed, no OK and nothing to merge, close or dismiss: each refusal is a sentence the page shows
    refused(s.post("city", "action", {"reviewed": content["head"], "answers": yes}, number=number, action="ok"), 400, "an OK before the run")
    for action in ("merge", "close", "dismiss"):
        refused(s.post("city", "action", {}, number=number, action=action), 400, f"{action} of a proposal that is not ready for it")
    refused(s.post("city", "maintain", {"pull": 99}, number=number), 400, "maintenance of no published copy")
    returned = s.post("city", "action", {"answers": {name: "no" for name in yes}}, number=number, action="return").json
    shape(returned, ACTED, "return")
    assert returned["outcome"] == "return"
    assert s.get("city", "queue").json["waiting"] == []


def test_the_screen_of_the_citys_people_is_closed_to_others(screens):
    s = screens
    s.github.users["tok-a"]["role"] = "read"
    refused(s.get("city", "queue"), 500, "the queue for someone not of the city")
    refused(s.get("city", "detail", number=1), 500, "a proposal for someone not of the city")
