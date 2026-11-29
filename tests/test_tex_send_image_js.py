#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The image the texture editor sends (#89), run in Node against a canvas stand-in: it is written
at the pixel size and the JPEG quality the server names for its atlas, and the quality handed to
the browser lands on the one asked whether an engine rounds or truncates it. A new texture written
larger than its proposal carries is written again with fewer pixels, down to a floor; the bytes
written decide (the stand-in writes as many as `bytesOf` says)."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PAGE = (REPO_ROOT / "tools" / "tex_editor" / "index.html").read_text(encoding="utf-8")
SEND = re.search(r"\nfunction jpegBlob\(.*?\nasync function canvasToBase64\(.*?\n}\n", PAGE, re.S)[0]

STAND_IN = """
const made = [];
let bytesOf = () => 3;
function canvas(width, height) {
  const c = {width, height, drawn: [],
    getContext: () => ({drawImage: (...args) => c.drawn.push(args.length)}),
    toBlob: (done, type, quality) => { made.push({width: c.width, height: c.height, type, quality, drawn: c.drawn}); done({size: bytesOf(c.width, c.height)}); }};
  return c;
}
globalThis.document = {createElement: () => canvas(0, 0)};
globalThis.FileReader = class { readAsDataURL() { this.result = 'data:image/jpeg;base64,QUJD'; this.onload(); } };
"""


def run(script: str):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("Node.js is required")
    out = subprocess.run([node, "-e", STAND_IN + SEND + script], capture_output=True, text=True, check=True, timeout=60)
    return json.loads(out.stdout.strip().splitlines()[-1])


class TestTheSentImage(unittest.TestCase):
    def test_it_is_written_at_the_size_and_quality_named_for_its_atlas(self):
        got = run("""
(async () => {
  const {data, smaller} = await canvasToBase64(canvas(300, 200), {width: 300, height: 200, quality: 87});
  await canvasToBase64(canvas(300, 200), {width: 600, height: 400, quality: 57});
  await canvasToBase64(canvas(300, 200), {width: null, height: null, quality: 100});
  console.log(JSON.stringify({data, smaller, made}));
})();""")
        self.assertEqual((got["data"], got["smaller"]), ("QUJD", False))
        same, scaled, unknown = got["made"]
        self.assertEqual((same["width"], same["height"], same["type"], same["drawn"]), (300, 200, "image/jpeg", []))
        self.assertEqual((scaled["width"], scaled["height"], scaled["drawn"]), (600, 400, [5]))   # drawn scaled into a canvas of its own
        self.assertEqual((unknown["width"], unknown["height"], unknown["quality"]), (300, 200, 1))
        for asked, item in ((87, same), (57, scaled), (100, unknown)):
            self.assertLessEqual(item["quality"], 1)
            self.assertEqual(int(item["quality"] * 100), asked)          # an engine that truncates
            self.assertEqual(int(item["quality"] * 100 + 0.5), asked)    # one that rounds (Chromium)


class TestANewTextureIsMadeSmallerUntilItFits(unittest.TestCase):
    """#89, second piece: a proposal carries about 476 KB, and a new texture at 2048 pixels and quality 80
    is often more; the page writes it again with fewer pixels until the bytes written fit `bytes`."""

    def written(self, target: dict, per_pixel: str = "w * h / 10", source=(2048, 1024)) -> dict:
        return run(f"""
bytesOf = (w, h) => {per_pixel};
(async () => {{
  const got = await canvasToBase64(canvas({source[0]}, {source[1]}), {json.dumps(target)});
  console.log(JSON.stringify({{smaller: got.smaller, made}}));
}})();""")

    def test_it_steps_down_until_the_bytes_written_fit(self):
        # 2048 x 1024 writes 209715 bytes, 1792 x 896 160563, 1536 x 768 117964
        got = self.written({"width": 2048, "height": 1024, "quality": 80, "bytes": 120000})
        self.assertTrue(got["smaller"])
        self.assertEqual([(m["width"], m["height"]) for m in got["made"]], [(2048, 1024), (1792, 896), (1536, 768)])
        self.assertEqual({int(m["quality"] * 100) for m in got["made"]}, {80})            # the quality stays
        self.assertEqual([m["drawn"] for m in got["made"]], [[], [5], [5]])               # each from the full canvas

    def test_it_stops_at_the_floor_and_leaves_the_rest_to_the_kit(self):
        got = self.written({"width": 2048, "height": 1024, "quality": 80, "bytes": 1})
        self.assertTrue(got["smaller"])
        self.assertEqual([m["width"] for m in got["made"]], [2048, 1792, 1536, 1280, 1024])   # 1024: the floor

    def test_steps_above_the_atlas_are_skipped_and_proportions_kept(self):
        got = self.written({"width": 700, "height": 1500, "quality": 80, "bytes": 60000}, source=(700, 1500))
        self.assertEqual([(m["width"], m["height"]) for m in got["made"]], [(700, 1500), (597, 1280), (478, 1024)])

    def test_what_fits_is_written_once(self):
        got = self.written({"width": 2048, "height": 1024, "quality": 80, "bytes": 476000})
        self.assertEqual((got["smaller"], len(got["made"])), (False, 1))

    def test_a_replacement_is_never_made_smaller(self):
        # the server names no `bytes` for a replacement: it keeps the pixel size of the image it replaces
        got = self.written({"width": 2048, "height": 1024, "quality": 87}, per_pixel="10 ** 9")
        self.assertEqual((got["smaller"], [(m["width"], m["height"]) for m in got["made"]]), (False, [(2048, 1024)]))


if __name__ == "__main__":
    unittest.main()
