# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""A building's textures are its own (decided 2026-12-02): a shared image is a placeholder (a generic wall texture,
on which several faces of this and other buildings map onto the same region). The faces of a building on such an
image are laid out afresh on a new image of the building's own, as an untextured building's walls are (_new_layout):
a region each, none overlapping, the image the layout's size. The page fills each moved face first with what it shows
today (its region of the shared image, resampled into its new place); the send moves the faces' targets out of the
shared texture into the new one. The shared image and the other building stay as they were, and the city's checks
(judge_change, as the send runs them) take the commit."""
from __future__ import annotations

import base64
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.screens_http import JPEG_1PX
from tests.machine import require
from tests.repos import git
from tests.support import REPO_ROOT, clone_author, on_path
from tests.test_tile_footprints import V2_APP, city_model, make_city, member, poly, surface, tex, wall

on_path(".")
from scripts import judge_change, texture_check  # noqa: E402

CODE = "53394625"
NEW = "__new__/gen-a"
REGION = "0.25 0.25 0.75 0.25 0.75 0.75 0.25 0.75 0.25 0.25"   # the one region of the generic image every face maps onto
FACES = ("g-w1", "g-w2", "g-w3", "g-r")


def generic(*pids):
    return ("<app:surfaceDataMember><app:ParameterizedTexture><app:imageURI>generic.jpg</app:imageURI>"
            + "".join(f'<app:target uri="#{p}"><app:TexCoordList><app:textureCoordinates ring="#{p}-r">{REGION}'
                      "</app:textureCoordinates></app:TexCoordList></app:target>" for p in pids)
            + "</app:ParameterizedTexture></app:surfaceDataMember>")


# Building GA: two parallel walls at different depths (their wall coordinates overlap), a wall across them and a
# flat roof; building GB: one wall. Every face maps onto the same region of generic.jpg.
GENERIC = city_model(
    V2_APP, "EPSG:6697",
    member("gen-a", surface("WallSurface", poly("g-w1", wall(35.6830, 139.768), "g-w1-r"))
           + surface("WallSurface", poly("g-w2", wall(35.6831, 139.768), "g-w2-r"))
           + surface("WallSurface", poly("g-w3", [(35.6830, 139.768, 0.0), (35.6831, 139.768, 0.0), (35.6831, 139.768, 10.0),
                                                  (35.6830, 139.768, 10.0)], "g-w3-r"))
           + surface("RoofSurface", poly("g-r", [(35.6830, 139.768, 10.0), (35.6830, 139.7681, 10.0), (35.6831, 139.7681, 10.0),
                                                 (35.6831, 139.768, 10.0)], "g-r-r")), "GA"),
    member("gen-b", surface("WallSurface", poly("h-w1", wall(35.6840, 139.769), "h-w1-r")), "GB"),
    extra="<app:appearanceMember><app:Appearance><app:theme>rgbTexture</app:theme>" + generic(*FACES, "h-w1")
          + "</app:Appearance></app:appearanceMember>")

PAGE = (REPO_ROOT / "tools" / "tex_editor" / "index.html").read_text(encoding="utf-8")
FILL = "".join(re.search(rf"\n(?:async )?function {name}\(.*?\n}}\n", PAGE, re.S)[0] for name in ("affineLSQ", "fillMoved"))
# A canvas stand-in that records what fillMoved draws: the clip path and the transform of each drawImage
STAND_IN = """
const drawn = [];
globalThis.loadImage = async url => ({url, naturalWidth: SHARED[0], naturalHeight: SHARED[1]});
function canvas(width, height) {
  const s = {path: [], clip: null, T: null};
  const ctx = {save() {}, restore() { s.T = null; s.clip = null; }, beginPath() { s.path = []; },
    moveTo(x, y) { s.path.push([x, y]); }, lineTo(x, y) { s.path.push([x, y]); }, closePath() {}, clip() { s.clip = s.path; },
    setTransform(a, b, c, d, e, f) { s.T = [a, b, c, d, e, f]; }, drawImage(img) { drawn.push({url: img.url, clip: s.clip, T: s.T}); }};
  return {width, height, getContext: () => ctx};
}
"""


def px(uv, w, h):
    return [(u * w, (1 - v) * h) for u, v in uv]


def sample(points):
    """A point inside a convex face, off its middle: a quarter of the way from the vertices' mean to the first one."""
    cx, cy = sum(x for x, _ in points) / len(points), sum(y for _, y in points) / len(points)
    return cx + 0.25 * (points[0][0] - cx), cy + 0.25 * (points[0][1] - cy)


class _GenericCity(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = make_city(Path(temp.name))
        self.repo = tex.TexRepo(self.root)
        (self.repo.bldg_dir / f"{CODE}_bldg_6697_op.gml").write_text(GENERIC, encoding="utf-8")
        (self.repo.bldg_dir / "generic.jpg").write_bytes(JPEG_1PX)
        self.git("init", "-q", "-b", "main")
        clone_author(self.root, "tester", 1)
        self.git("add", ".")
        self.git("commit", "-qm", "initial")
        self.base = self.git("rev-parse", "HEAD")
        self.tile = self.repo.tile_path(CODE)
        self.before = self.tile.read_bytes()
        self.got = self.repo.faces_json(CODE, "gen-a")

    def git(self, *args: str) -> str:
        return git(self.root, *args)


class TestTheFacesAreLaidOutAfresh(_GenericCity):
    def test_every_face_on_the_shared_image_moves_to_the_buildings_own_layout(self):
        faces = {f["pid"]: f for f in self.got["faces"]}
        self.assertEqual({p: (f["img"], f["was"]["img"]) for p, f in faces.items()}, {p: (NEW, "generic.jpg") for p in FACES})
        self.assertIsNone(self.got["newAtlas"])                                     # not an untextured building
        layout = self.repo._new_layout(CODE, "gen-a")
        self.assertEqual(self.got["atlases"][NEW]["width"], layout["width"])         # the layout's size, not the shared image's
        self.assertEqual(self.got["atlases"][NEW]["height"], layout["height"])
        self.assertLessEqual(max(layout["width"], layout["height"]), tex.image_head.NEW_LONG_SIDE)
        self.assertGreater(layout["width"] * layout["height"], 1)
        boxes = {p: (min(u for u, _ in f["uv"]), min(v for _, v in f["uv"]), max(u for u, _ in f["uv"]), max(v for _, v in f["uv"]))
                 for p, f in faces.items()}
        for p, q in [(p, q) for p in boxes for q in boxes if p < q]:
            a, b = boxes[p], boxes[q]
            self.assertFalse(a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3], f"{p} and {q} overlap: {a} {b}")
        self.assertEqual([f["was"] for f in self.repo.faces_json(CODE, "gen-b")["faces"]][0]["img"], "generic.jpg")

    def test_the_page_fills_each_moved_face_with_what_it_showed(self):
        node = require("node")
        size, shared = self.got["atlases"][NEW], (512, 256)
        moved = [f for f in self.got["faces"] if f["was"]]
        script = (f"const SHARED = {json.dumps(shared)};" + STAND_IN + FILL
                  + f"(async () => {{ await fillMoved(canvas({size['width']}, {size['height']}), {json.dumps(moved)});"
                  " console.log(JSON.stringify(drawn)); })();")
        drawn = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True, timeout=60).stdout)
        self.assertEqual(len(drawn), len(moved))
        for f, d in zip(moved, drawn):
            n = len(f["uv"])                              # the former coordinates repeat the first point at the end
            new, old = px(f["uv"], size["width"], size["height"]), px(f["was"]["uv"][:n], *shared)
            self.assertEqual((d["url"], [tuple(p) for p in d["clip"]]), ("/textures/generic.jpg", new[:len(d["clip"])]))
            a, b, c, dd, e, ff = d["T"]                   # shared image pixel -> new atlas pixel
            x, y = sample(new)
            det = a * dd - b * c
            back = ((dd * (x - e) - c * (y - ff)) / det, (a * (y - ff) - b * (x - e)) / det)
            want = sample(old)
            self.assertAlmostEqual(back[0], want[0], places=6, msg=f"{f['pid']}: x of the shared image's pixel it shows")
            self.assertAlmostEqual(back[1], want[1], places=6, msg=f"{f['pid']}: y of the shared image's pixel it shows")


class TestTheSendMovesTheTargets(_GenericCity):
    def setUp(self):
        super().setUp()
        self.layout = self.repo._new_layout(CODE, "gen-a")
        body = {"tile": CODE, "gid": "gen-a", "images": [{"orig": NEW, "data": base64.b64encode(JPEG_1PX + b"\0").decode()}],
                "faceCount": 1, "consentCC0": True, "reason": "Photographed from the street on 2026-09-01."}
        self.edit = tex._texture_send(self.repo, body)[1]()
        self.new = self.edit.extra["added"][0]

    def test_the_faces_target_the_new_image_and_the_rest_stays(self):
        self.assertEqual((self.edit.extra["removed"], [(r["orig"], r["new"], r["split"]) for r in self.edit.extra["replaced"]]),
                         ([], [(NEW, self.new, ["generic.jpg"])]))
        self.assertEqual(self.repo.textures(CODE)["targets"], {"generic.jpg": ["h-w1"], self.new: list(FACES)})
        self.assertEqual((self.repo.bldg_dir / "generic.jpg").read_bytes(), JPEG_1PX)        # the shared image stays
        self.assertEqual((self.repo.bldg_dir / self.new).read_bytes(), JPEG_1PX + b"\0")
        before, after = (texture_check.building_appearance_sig(raw) for raw in (self.before, self.tile.read_bytes()))
        self.assertEqual(after["gen-b"], before["gen-b"])                                     # the other building as it was
        written = self.repo.texmap(CODE, self.repo.building(CODE, "gen-a")["lod2"])          # the layout's coordinates (texmap reads 4 places)
        self.assertEqual({p: [tuple(q) for q in t["uv"][:len(self.layout["uv"][p])]] for p, t in written.items()},
                         {p: [(round(u, 4), round(v, 4)) for u, v in uv] for p, uv in self.layout["uv"].items()})

    def test_the_proposal_explains_the_move_alone_and_the_citys_checks_take_it(self):
        message, title, text, reason = self.edit.describe("GA", "1.0")
        lang = self.repo._repo_lang
        self.assertNotIn(tex.tr_lang(lang, "proposal.tex_mechanism_update"), text)
        self.assertIn(tex.tr_lang(lang, "proposal.tex_split", orig="generic.jpg", new=self.new), text)
        self.assertTrue(message.startswith(f"Update textures (1 faces): GA\n\n- generic.jpg → {self.new}\n"), message)
        self.git("add", "-A")
        self.git("commit", "-qm", message)
        head = self.git("rev-parse", "HEAD")
        self.assertEqual(set(self.git("diff", "--name-status", self.base, head).splitlines()),   # nothing removed, the shared image kept
                         {f"M\tcity/udx/bldg/{self.tile.name}", f"A\tcity/udx/bldg/{self.new}"})
        issue = tex.handover_issue.laid_out(tex.handover_issue.words(title, text, reason))     # the text the send judges (Repo.send)
        rows = judge_change.judge_commit(self.root, head, self.base, title, issue, as_proposal=True)
        self.assertEqual([(r["key"], r["status"], r["messages"]) for r in judge_change.blocking(rows)], [])


if __name__ == "__main__":
    unittest.main()
