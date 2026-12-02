# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The 3D view (three.js) keeps its interface and each face's texture paired with its vertices.

The view shows one building on basemap tiles (3x3 at one zoom, 3x3 three zooms lower around them), in metres around the
building's centre; it loads the bundled three.js and nothing of Cesium. Its callers (the attribute editor, the texture
editor, the city screen's before/after views) talk to it by URL parameters and postMessage only, so those names are
checked here as text. What the page computes is run as the page defines it: its functions are taken out of viewer.html
and run in Node with the bundled three.js (run_page).
"""
from __future__ import annotations

import json
import math
import re
import subprocess
import unittest

from tests.machine import require
from tests.support import REPO_ROOT, catalog_file

VIEWER = REPO_ROOT / "tools" / "attr_editor" / "viewer.html"
TEX_PAGE = REPO_ROOT / "tools" / "tex_editor" / "index.html"


def viewer_source() -> str:
    return VIEWER.read_text(encoding="utf-8")


def import_map() -> dict:
    return json.loads(re.search(r'<script type="importmap">(.*?)</script>', viewer_source(), re.S)[1])["imports"]


def piece(start: str) -> str:
    """The top-level code of viewer.html that starts with `start`: a block opened at the end of its first line runs to
    the closing brace at the start of a line (a comment after the opening brace allowed); otherwise the one line."""
    src = viewer_source()
    found = re.search(rf"^{re.escape(start)}[^\n]*$", src, re.M)
    assert found, f"viewer.html has no top-level line starting with {start!r}"
    if not re.sub(r"\s*//.*$", "", found[0]).endswith("{"):   # a line's closing comment does not count
        return found[0]
    end = re.compile(r"^\}$", re.M).search(src, found.end())
    return src[found.start():end.end()]


def run_page(pieces, body: str, prelude: str = ""):
    """Run `body` (an async function's body that returns JSON-able data) in Node after `prelude` (stand-ins for the
    page's surroundings) and the page's own `pieces` (see piece), with THREE the bundled three.js."""
    three = REPO_ROOT / "tools" / import_map()["three"].lstrip("/")
    script = (f"import * as T from {json.dumps(three.as_uri())};\nconst THREE = {{ ...T }};\n{prelude}\n"
              + "\n".join(piece(p) for p in pieces)
              + f"\nconst out = await (async () => {{ {body} }})();\nconsole.log(JSON.stringify(out));")
    done = subprocess.run([require("node"), "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, f"node failed: {done.stderr.strip()[-800:]}"
    return json.loads(done.stdout.strip().splitlines()[-1])


LOCAL = ("const M_PER_DEG", "let origin = ", "function setOrigin(", "const toLocal = ")


def run_uv(face: dict, tex: dict):
    return run_page(["function uvTexCoords("], f"return uvTexCoords({json.dumps(face)}) || null;",
                    prelude=f"const bldg = {{ tex: {json.dumps(tex)} }};")


class TestWhatTheViewDoesNotHold(unittest.TestCase):
    def test_nothing_of_cesium_and_no_address_of_another_site(self):
        src = viewer_source()
        self.assertNotIn("cesium", src.lower())
        self.assertEqual(re.findall(r"https?://[^\s\"'`]+", src), [])

    def test_every_module_it_imports_is_a_bundled_file(self):
        imports = import_map()
        named = re.findall(r"^import .*? from '([^']+)';$", viewer_source(), re.M)
        self.assertEqual(sorted(named), ["three", "three/addons/controls/OrbitControls.js"])
        for spec in named:
            prefix = max((k for k in imports if spec == k or (k.endswith("/") and spec.startswith(k))), key=len)
            target = imports[prefix] + spec[len(prefix):]
            self.assertTrue(target.startswith("/vendor/"), target)
            self.assertTrue((REPO_ROOT / "tools" / target.lstrip("/")).is_file(), f"{spec} -> {target} is not bundled")


class TestTheInterfaceItsCallersUse(unittest.TestCase):
    """Wiring between pages: the names on both sides of postMessage and of the address (nothing runs both pages)."""

    def test_the_messages_and_parameters_its_callers_use(self):
        src = viewer_source()
        for received in ("highlightFace", "previewTexture", "setPreviewTextures", "clearPreviews",
                         "setPreviewsOn", "showTexture", "vertexMode", "pendingPoint",
                         "setMatchedPoints", "flyToBuilding", "setCamera"):
            self.assertIn(f"m.type === '{received}'", src)
        for sent in ("type: 'viewerCamera', role: compareRole", "type: 'vertexPick', pt: mark.pt, kind: mark.kind",
                     "type: 'facePick', pid", "type: 'viewerReady', role: compareRole"):
            self.assertIn(sent, src)
        for param in ("pageQuery.get('compare')", "pageQuery.get('from')", "pageQuery.get('tile')", "pageQuery.get('bid')"):
            self.assertIn(param, src)
        self.assertIn(r"/^\/api\/screen\/\d+\/(before|after)$/", src)
        self.assertIn("api(`${dataFrom}/api/building/${tile}/${encodeURIComponent(bid)}`)", src)
        self.assertIn("`${dataFrom}/textures/${imgRef}`", src)
        self.assertIn("Object.assign(window, { setLayer, cycleLod });", src)   # the inline toolbar handlers reach them
        self.assertIn("const CITY_MAP = window.CITYGML.map;", src)              # the server's map values

    def test_the_attribute_editor_asks_for_the_click_cycle_and_the_texture_editor_for_the_highest_level(self):
        attr = (REPO_ROOT / "tools" / "attr_editor" / "index.html").read_text(encoding="utf-8")
        tex = TEX_PAGE.read_text(encoding="utf-8")
        self.assertIn("/viewer.html?v=2&click=cycle&", attr)
        self.assertNotIn("click=cycle", tex)                                 # a click on the building keeps the level there
        self.assertIn("/viewer.html?v=3&start=highest&tile=", tex)
        self.assertIn("const clickCycles = pageQuery.get('click') === 'cycle';", viewer_source())


class TestLocalMetresAndTheGround(unittest.TestCase):
    def test_a_point_is_metres_east_north_and_up_from_the_origin(self):
        got = run_page(LOCAL, """
            setOrigin(139.765, 35.68, 3);
            const at = p => { const v = toLocal(p); return [v.x, v.y, v.z]; };
            return [at([139.765, 35.68, 3]), at([139.766, 35.68, 3]), at([139.765, 35.681, 5])];""")
        self.assertEqual(got[0], [0, 0, 0])
        east = math.radians(0.001) * 6378137 * math.cos(math.radians(35.68))
        self.assertAlmostEqual(got[1][0], east, places=6)
        self.assertEqual(got[1][1:], [0, 0])
        self.assertAlmostEqual(got[2][1], math.radians(0.001) * 6378137, places=6)
        self.assertEqual((got[2][0], got[2][2]), (0, 2))

    def test_the_ground_is_3x3_tiles_and_3x3_three_zooms_lower_drawn_first_without_depth(self):
        quads = run_page([*LOCAL, "function groundTiles("], """
            setOrigin(139.7655, 35.6805, 0);
            const g = groundTiles({url: '{z}/{x}/{y}', maxZoom: 18}, 30);
            return g.children.map((q, i) => ({url: loaded[i], order: q.renderOrder, depth: [q.material.depthTest, q.material.depthWrite],
              x: q.position.x, y: q.position.y, z: q.position.z, w: q.geometry.parameters.width, h: q.geometry.parameters.height}));""",
            prelude="const redraw = () => {}; const controls = {}; const camera = {far: 1, updateProjectionMatrix() {}};\n"
                    "const loaded = []; THREE.TextureLoader = class { load(url) { loaded.push(url); return {}; } };")
        self.assertEqual(len(quads), 18)
        outer, inner = quads[:9], quads[9:]
        zoom = {q["url"].split("/")[0] for q in inner}
        self.assertEqual(({q["url"].split("/")[0] for q in outer}, len(zoom)), ({str(int(next(iter(zoom))) - 3)}, 1))
        for ring in (outer, inner):
            self.assertEqual(len({q["url"] for q in ring}), 9)                               # 3x3 different tiles
            self.assertEqual(len({q["url"].split("/")[1] for q in ring}), 3)
        self.assertEqual([q["order"] for q in quads], [-2] * 9 + [-1] * 9)                    # the outer ring first
        self.assertEqual({tuple(q["depth"]) for q in quads}, {(False, False)})                # never hides the building
        self.assertEqual({q["z"] for q in quads}, {-0.05})                                    # just under its lowest point
        middle = inner[4]                                                                     # the building's own tile
        self.assertTrue(abs(middle["x"]) <= middle["w"] / 2 and abs(middle["y"]) <= middle["h"] / 2, middle)
        box = lambda ring: (min(q["x"] - q["w"] / 2 for q in ring), max(q["x"] + q["w"] / 2 for q in ring),   # noqa: E731
                            min(q["y"] - q["h"] / 2 for q in ring), max(q["y"] + q["h"] / 2 for q in ring))
        (ox0, ox1, oy0, oy1), (ix0, ix1, iy0, iy1) = box(outer), box(inner)
        self.assertTrue(ox0 < ix0 < ix1 < ox1 and oy0 < iy0 < iy1 < oy1, (box(outer), box(inner)))   # inside the outer ring


class TestViewerTexturedFaces(unittest.TestCase):
    def test_a_face_is_its_own_triangles_with_its_hole_left_out_and_vertex_i_keeps_uv_i(self):
        got = run_page(["function newell(", "function faceGeometry("], """
            const V = (x, y, z) => new THREE.Vector3(x, y, z);
            const outer = [V(0, 0, 0), V(4, 0, 0), V(4, 0, 3), V(0, 0, 3)], hole = [V(1, 0, 1), V(2, 0, 1), V(2, 0, 2)];
            const tcs = [[0, 0], [1, 0], [1, 1], [0, 1], [0.25, 0.25], [0.5, 0.25], [0.5, 0.5]];
            const g = faceGeometry([outer, hole], tcs), plain = faceGeometry([outer], null);
            return {pos: Array.from(g.attributes.position.array), uv: Array.from(g.attributes.uv.array),
                    index: Array.from(g.index.array), plain: Array.from(plain.attributes.uv.array),
                    line: faceGeometry([[V(0, 0, 0), V(1, 0, 0), V(2, 0, 0)]], null)};""")
        points = [(0, 0, 0), (4, 0, 0), (4, 0, 3), (0, 0, 3), (1, 0, 1), (2, 0, 1), (2, 0, 2)]
        self.assertEqual(got["pos"], [c for p in points for c in p])                         # the rings in order
        self.assertEqual(got["uv"], [0, 0, 1, 0, 1, 1, 0, 1, 0.25, 0.25, 0.5, 0.25, 0.5, 0.5])
        area = 0.0
        for i in range(0, len(got["index"]), 3):
            a, b, c = (points[k] for k in got["index"][i:i + 3])
            u, v = [b[j] - a[j] for j in range(3)], [c[j] - a[j] for j in range(3)]
            area += math.dist((0, 0, 0), (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])) / 2
        self.assertAlmostEqual(area, 4 * 3 - 0.5)                                            # the hole stays a hole
        self.assertEqual(sorted(zip(got["plain"][::2], got["plain"][1::2])), [(0, 0), (0, 1), (1, 0), (1, 1)])   # its own plane, scaled
        self.assertIsNone(got["line"])                                                       # no plane, no face

    def test_uvs_keep_citygml_orientation_within_the_face_region(self):
        # CityGML v grows upward; three.js samples the image (flipY) with v = 1 at its top row
        face = {"id": "w", "pts": [[0, 0, 0], [1, 0, 0], [1, 0, 50], [0, 0, 50]]}
        tex = {"w": {"img": "a.jpg", "uv": [[0.0, 0.0], [0.125, 0.0], [0.125, 1.0], [0.0, 1.0], [0.0, 0.0]]}}
        self.assertEqual(run_uv(face, tex), [[0, 0], [1, 0], [1, 1], [0, 1]])
        face = {"id": "p", "pts": [[0, 0, 0], [1, 0, 0], [1, 0, 5]]}
        tex = {"p": {"img": "a.jpg", "uv": [[0.5, 0.25], [0.75, 0.25], [0.75, 0.5], [0.5, 0.25]]}}
        self.assertEqual(run_uv(face, tex), [[0, 0], [1, 0], [1, 1]])

    def test_hole_uvs_follow_the_outer_ring_in_its_frame(self):
        # positions are the outer ring then each hole (faceRings); the UVs come in that order,
        # normalized by the outer ring's region of the atlas
        face = {"id": "r", "pts": [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]],
                "holes": [[[0.4, 0.4, 0], [0.6, 0.4, 0], [0.6, 0.6, 0]]]}
        tex = {"r": {"img": "a.jpg", "uv": [[0.5, 0.5], [1, 0.5], [1, 1], [0.5, 1], [0.5, 0.5]],
                     "holes": [[[0.6, 0.6], [0.8, 0.6], [0.8, 0.8], [0.6, 0.6]]]}}
        out = run_uv(face, tex)
        self.assertEqual(out[:4], [[0, 0], [1, 0], [1, 1], [0, 1]])
        self.assertEqual([[round(u, 6), round(v, 6)] for u, v in out[4:]], [[0.2, 0.2], [0.6, 0.2], [0.6, 0.6]])

    def test_a_hole_without_coordinates_leaves_the_face_untextured(self):
        face = {"id": "r", "pts": [[0, 0, 0], [1, 0, 0], [1, 1, 0]], "holes": [[[0.4, 0.4, 0], [0.6, 0.4, 0], [0.5, 0.6, 0]]]}
        tex = {"r": {"img": "a.jpg", "uv": [[0, 0], [1, 0], [1, 1], [0, 0]]}}
        self.assertIsNone(run_uv(face, tex))

    def test_markers_hidden_behind_a_face_are_not_shown(self):
        shown = run_page(["const ray = new THREE.Raycaster()", "function placeMarks("], """
            const V = (x, y, z) => new THREE.Vector3(x, y, z);
            marks.push(...[V(0, 3, 1), V(0, -2, 1), V(1, 0, 2)].map(at => ({at, el: {style: {}}})));
            placeMarks();
            return marks.map(m => [m.shown, m.el.style.display, Math.round(m.x), Math.round(m.y)]);""",
            prelude="""
            const view = {clientWidth: 200, clientHeight: 100};
            const camera = new THREE.PerspectiveCamera(50, 2, 0.1, 1000);
            camera.up.set(0, 0, 1); camera.position.set(0, -10, 1); camera.lookAt(0, 0, 1); camera.updateMatrixWorld();
            const wall = new THREE.Mesh(new THREE.PlaneGeometry(4, 4), new THREE.MeshBasicMaterial({side: THREE.DoubleSide}));
            wall.rotation.x = Math.PI / 2; wall.position.set(0, 0, 1); wall.updateMatrixWorld();
            const faceMeshes = [wall];
            const marks = [];""")
        self.assertEqual([m[:2] for m in shown], [[False, "none"], [True, ""], [True, ""]])   # behind; in front; on the face
        self.assertEqual(shown[1][2:], [100, 50])                                            # in the middle of the view


class TestAClickStepsTheLevelOfDetail(unittest.TestCase):
    """In the attribute editor a click on the building steps LOD0 -> LOD1 -> LOD2 -> textured; the label says what is
    shown and, where a click steps it, how to switch."""

    def test_the_cycle_goes_through_the_levels_there_are_and_the_label_follows(self):
        got = run_page(["function setLod(", "function showLodLabel(", "function cycleLod("], """
            const walk = (lod1, lod2, n) => {
              hasLod1 = lod1; hasLod2 = lod2; currentLod = 'lod0'; showTex = false;
              const seen = []; for (let i = 0; i < n; i++) { cycleLod(); seen.push(label.textContent); } return seen; };
            const out = {all: walk(true, true, 4), noLod2: walk(true, false, 2), noLod1: walk(false, true, 3)};
            clickCycles = false; showLodLabel(); out.still = label.textContent;
            hasLod2 = false; currentLod = 'lod1'; setLod('lod2'); out.refused = currentLod;
            return out;""",
            prelude="""
            let currentLod = 'lod0', showTex = false, hasLod1 = true, hasLod2 = true, clickCycles = true;
            const label = {}; const document = {getElementById: () => label};
            const t = k => ({'viewer.btn_texture': 'textured', 'viewer.click_to_switch': '(click)'})[k];
            function render() { showLodLabel(); }""")
        self.assertEqual(got["all"], ["LOD1 (click)", "LOD2 (click)", "LOD2 textured (click)", "LOD0 (click)"])
        self.assertEqual(got["noLod2"], ["LOD1 (click)", "LOD0 (click)"])
        self.assertEqual(got["noLod1"], ["LOD2 (click)", "LOD2 textured (click)", "LOD0 (click)"])
        self.assertEqual((got["still"], got["refused"]), ("LOD0", "lod1"))                  # no hint without the click

    def test_the_turn_buttons_switch_one_continuous_turn_on_and_off(self):
        got = run_page(["const SPIN = ", "let spin = 0", "function spinFrame(", "function setSpin(", "for (const [id, dir] of"], """
            const lit = () => ['btnRotL', 'btnRotR'].filter(id => buttons[id].classes.has('spinning'));
            const out = {};
            buttons.btnRotL.click(); out.left = [spin, lit(), frames.length];
            buttons.btnRotR.click(); out.right = [spin, lit(), frames.length];       // the other way: still one loop
            frames.shift()(performance.now() + 50); out.turned = turned.map(Math.sign);
            buttons.btnRotR.click(); out.stopped = [spin, lit()];                     // the lit button stops it
            frames.splice(0).forEach(f => f(performance.now() + 100)); out.after = turned.length;
            return out;""",
            prelude="""
            const buttons = {};
            const document = {getElementById: id => (buttons[id] ||= {classes: new Set(),
              classList: {toggle(c, on) { buttons[id].classes[on ? 'add' : 'delete'](c); }},
              addEventListener(_e, f) { buttons[id].click = f; }})};
            const frames = []; const requestAnimationFrame = f => frames.push(f);
            const turned = []; function orbitBy(r) { turned.push(r); } let flight = null;""")
        self.assertEqual(got["left"], [1, ["btnRotL"], 1])
        self.assertEqual(got["right"], [-1, ["btnRotR"], 1])
        self.assertEqual(got["turned"], [-1])
        self.assertEqual((got["stopped"], got["after"]), ([0, []], 1))                     # stopped: no further turn

    def test_a_chosen_face_is_seen_from_outside_and_never_from_under_the_ground(self):
        got = run_page([*LOCAL, "function newell(", "function faceRings(", "function buildingGeoPoints(",
                        "let flight = null;", "function endFlight(", "function flyToFaces("], """
            setOrigin(139.765, 35.68, 0);
            const [x0, y0, x1, y1] = [139.765, 35.68, 139.7651, 35.6801];
            const wall = (id, lat) => ({id, pts: [[x0, lat, 0], [x1, lat, 0], [x1, lat, 10], [x0, lat, 10]]});
            bldg = {height: 10, lod2: [wall('s', y0), wall('n', y1), {id: 'g', pts: [[x0, y0, 0], [x1, y0, 0], [x1, y1, 0], [x0, y1, 0]]}]};
            const seen = {};
            for (const id of ['s', 'n', 'g']) { flyToFaces(new Set([id])); const [p, c] = flight.to; seen[id] = [[p.x, p.y, p.z], [c.x, c.y, c.z]]; }
            return seen;""",
            prelude="let bldg = null; const camera = {position: new THREE.Vector3(0, -50, 20)};\n"
                    "const controls = {target: new THREE.Vector3()}; const redraw = () => {};")
        (sp, sc), (np_, nc), gp = got["s"], got["n"], got["g"][0]
        self.assertLess(sp[1], sc[1])            # the south wall from the south
        self.assertGreater(np_[1], nc[1])        # the north wall from the north
        self.assertEqual(gp[2], 1.5)             # the ground face from just above the ground, not from under it
        self.assertEqual(sc[2], 5)               # looking at the face's centre


class TestWiringInsideTheRenderAndTheHandlers(unittest.TestCase):
    """Not run: these sit inside load(), render() and the event handlers, which need a WebGL scene and a browser."""

    def test_the_render_and_the_click(self):
        src = viewer_source()
        self.assertIn("Math.min(...geo.map(p => p[2]))", src)   # z = 0 is the building's lowest point
        self.assertIn("document.getElementById('credit').innerHTML = b.attribution", src)
        self.assertIn("mesh.userData.pid = face.id || '';", src)   # picks as the face
        self.assertIn("showFaceTexture(cropUV(img, texInfo.uv))", src)
        self.assertIn("showFaceTexture(preview);", src)
        self.assertIn("if (!highlighted) line.visible = false;", src)   # white edges only on highlighted faces
        body = src[src.index("function render() {"):]
        self.assertTrue(body.startswith("function render() {\n  showLodLabel();"))   # every redraw keeps the label right
        self.assertLess(body.index("clearShown();"), body.index("shown.add("))
        self.assertIn("if (gen !== renderGen) { tex.dispose(); return; }", src)   # a late image does not land on an old render
        self.assertIn("marks.filter(m => m.shown && near(m)", src)                # a hidden marker is not picked
        self.assertIn("const onBuilding = ray.intersectObject(shown, true).length > 0;", src)
        self.assertIn("if (clickCycles) { cycleLod(); return; }", src)            # only a click on the building
        click = src[src.index("addEventListener('pointerup'"):src.index("if (clickCycles) { cycleLod(); return; }")]
        self.assertNotIn("window.parent === window) return", click)               # a view in a tab of its own steps too
        self.assertIn("if (!vertexModeRequested) flyToBuilding(0.8);", src)       # beside the building: the first view
        self.assertIn("if (m.front) flyToFaces(highlightPids);", src)
        self.assertIn('<span id="lodLabel" class="btn btn-lod active compareHide" onclick="cycleLod()">', src)

    def test_the_texture_editor_opens_on_the_highest_level(self):
        src = viewer_source()
        self.assertIn("if (hasLod2) { showTex = true; setLod('lod2'); } else setLod(hasLod1 ? 'lod1' : 'lod0');", src)
        self.assertIn("if (currentLod === 'lod1' && !hasLod1) currentLod = 'lod0';", src)
        self.assertIn("currentLod = hasLod2 ? 'lod2' : hasLod1 ? 'lod1' : 'lod0';", src)
        self.assertIn("showTex = hasLod2;", src)
        self.assertIn("LOD2 has to be generated for it first", catalog_file("tex_editor")["tex.no_lod2_walls"])

    def test_the_controls_sit_in_three_corners(self):
        src = viewer_source()
        self.assertIn("#toolbar { left: 10px; top: 10px; }", src)      # the level shown
        self.assertIn("#layers { right: 10px; top: 10px; }", src)      # the ground map
        self.assertIn("#viewbar { right: 10px; bottom: 26px; }", src)  # turning and full screen

    def test_the_texture_editors_cards_and_one_selection(self):
        tex = TEX_PAGE.read_text(encoding="utf-8")
        self.assertIn(".faceCard.selected { border-color: #d97706; box-shadow: 0 0 0 2px #fbbf2455; background: #ffe58f; }", tex)
        self.assertIn("fold.open = looseOpen || !!(selectedFace && loose.includes(selectedFace));", tex)
        self.assertIn("folded.appendChild(card);", tex)
        self.assertIn("grid.querySelector('.faceCard.selected')?.scrollIntoView({ block: 'nearest' });", tex)
        self.assertEqual(tex.count("selectedWall = (target && target.wall) || null;"), 1)   # the one place that sets it
        self.assertIn("card.onclick = () => select({ wall: w });", tex)
        self.assertIn("card.onclick = () => select({ face: f });", tex)
        self.assertIn("select(targetOf(m.pid));", tex)                     # a face picked in 3D
        self.assertIn("select(null);", tex)                                # the camera tool clears it on both sides
        self.assertIn(":root { --edit: #dcfce7; }", tex)                   # edited cards are not yellow
        self.assertIn("showSelectionIn3D(true);", tex)                     # select() asks for the front view
        self.assertIn("card.onmouseleave = () => showSelectionIn3D();", tex)   # hovering does not move the camera
        self.assertIn("surface(highlighted ? { map: tex, color: '#ffe066' } : { map: tex })", viewer_source())


if __name__ == "__main__":
    unittest.main()
