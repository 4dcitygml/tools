#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""CityGML LOD2 texture editor: routes of the hub's server (page /tex/; sister of the attribute editor).

Specializes in replacing and newly adding building exterior photos (LOD2
textures) (#119). The editing method is **atlas baking**:

- The browser perspective-corrects the user photo and bakes it into the UV
  region of a copy of the original atlas image
- The server **adds** the new image under a content-addressed name
  (tex_<sha256 first 12>.jpg) and replaces exactly one GML `app:imageURI` leaf
  value with a uniqueness-verified match (UV and XML structure unchanged); the
  faces of an image another building shares are laid out afresh on an image of
  the building's own, as an untextured building's walls are (_new_layout), and
  the shared image and its other targets stay

This stays consistent with the repository conventions (never overwrite
existing images / imageURI must exist / one building at a time) and the
minimal diff. Shared machinery (GML parsing, leaf replacement, git and the send,
first-run setup) is reused by importing tools/attr_editor/app.py.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import sys
from pathlib import Path, PurePosixPath
from urllib.parse import parse_qs, unquote, urlsplit

APP_DIR = Path(__file__).resolve().parent
# The shared runtime (program/runtime.py in the bundle, tools/runtime.py in the source
# tree) holds every fact the tools share and puts the other shared modules on sys.path.
_SHARED = next((d for d in (APP_DIR, APP_DIR.parent) if (d / "runtime.py").is_file()), None)
if _SHARED is None:
    sys.exit("runtime.py is missing next to the editor: install the tools again with the one-line command")
sys.path.insert(0, str(_SHARED))
import runtime  # noqa: E402
import building_identity  # noqa: E402
import citygml_dialect  # noqa: E402
import pr_reason  # noqa: E402
from attr_editor import app as attr  # noqa: E402  — the attribute editor is the shared base
from attr_editor import copies  # noqa: E402  — the copies of the sends, both editors'
from shared import image_head  # noqa: E402  — the kit: what an image is, and the rule for textures
from interfaces import handover_issue  # noqa: E402  — the kit: how much a proposal carries


tr = runtime.translator("tex_editor")          # server-generated text in the display language
tr_lang = runtime.translator_in("tex_editor")  # repository-facing text in the city's working language

_IMAGE_MAX_BYTES = 30 * 1024 * 1024  # cap on the baked atlas size (safety net)

# Wall clustering thresholds
_WALL_MAX_NZ = 0.3        # a "wall" if the normal's vertical component is below this (otherwise roof etc.)
_WALL_DOT_MIN = 0.96      # normal-azimuth agreement to treat faces as the same wall (facade)

# New-texture mode (#119: for LOD2 data without appearance)
_VIRTUAL_PREFIX = "__new__/"  # virtual atlas name = __new__/<gid> (the frontend substitutes a locally generated one)
_NEW_PPM = 40.0               # target resolution of a new atlas [px/m] (auto-shrinks if it does not fit)
_NEW_GUTTER = 4               # gutter between wall regions [px] (prevents bleeding)

# What a new texture's proposal holds beside its image (image_room), from bundles of the lab cities' tiles
# (22 to 72 MB): the issue body's head this editor writes (its text, the reason, the JSON), allowed for; the
# bundle's header, commit, trees and pack framing (1.3 to 2.7 KB in the attribute edits of their history);
# the data file's delta for each wall face (the appearance target and, where missing, the polygon and ring
# IDs: 47 to 90 bytes a face, Munich and New York, the buildings with the most walls)
_HEAD_ROOM = 8192
_BUNDLE_FRAME = 4096
_DELTA_PER_FACE = 128


def image_room(faces: int) -> int:
    """Bytes of image a new texture's proposal can carry for a building of `faces` wall faces: what the
    kit carries (handover_issue.bundle_room) less the rest of the bundle. The page writes the image
    smaller until it fits; the kit's own refusal stays the last word."""
    return handover_issue.bundle_room(_HEAD_ROOM) - _BUNDLE_FRAME - _DELTA_PER_FACE * faces


def _wall_clusters(faces_geo: list) -> "tuple[dict, list]":
    """Group LOD2 faces into normal-azimuth clusters (= walls / facades).

    Real building facades are sets of "parallel planes at different depths" due
    to setbacks and balconies (measured: 0.3–5 m plane offsets at the same
    azimuth). For texturing it is natural to paste photos by orthographic
    projection onto a parallel plane, so faces are grouped **by azimuth only,
    never by plane distance**. s (horizontal position along the wall) can be
    shared across differing planes as long as the azimuth matches.

    faces_geo: [{"pid": str, "pts": [[lon, lat, z], ...]}] (pts are rings with the closing point removed)
    Returns: (pid -> {"wall": wall_id|None, "ring2d": [[s, h], ...]}, walls)
      ring2d is in wall coordinates [m] (s = horizontal position along the wall,
      h = elevation). Vertex order equals pts (= also corresponds to
      textureCoordinates). Non-wall faces get wall=None and ring2d=None.
      "flat" is every face's ring in its own plane [m] (a wall's: ring2d), what a
      fresh layout of single faces lays out (_new_layout); None for a degenerate face.
    """
    import math

    if not faces_geo:
        return {}, []
    lon0, lat0 = faces_geo[0]["pts"][0][0], faces_geo[0]["pts"][0][1]
    if abs(lon0) > 360 or abs(lat0) > 90:
        # Projected systems (UTM, state plane, etc.): already in meters, no conversion
        kx = ky = 1.0
    else:
        kx = 111320.0 * math.cos(math.radians(lat0))
        ky = 110540.0

    clusters: list = []  # {"n": (nx,ny,nz), "d": float, "faces": [(pid, P)]}
    result: dict = {}

    for f in faces_geo:
        P = [((p[0] - lon0) * kx, (p[1] - lat0) * ky, p[2]) for p in f["pts"]]
        # Normal via Newell's method
        nx = ny = nz = 0.0
        for i in range(len(P)):
            x1, y1, z1 = P[i]
            x2, y2, z2 = P[(i + 1) % len(P)]
            nx += (y1 - y2) * (z1 + z2)
            ny += (z1 - z2) * (x1 + x2)
            nz += (x1 - x2) * (y1 + y2)
        norm = math.sqrt(nx * nx + ny * ny + nz * nz)
        if norm < 1e-9:
            result[f["pid"]] = {"wall": None, "ring2d": None, "flat": None}
            continue
        n = (nx / norm, ny / norm, nz / norm)
        if abs(n[2]) >= _WALL_MAX_NZ:   # a roof etc.: its own plane, along the slope's level line where it has one
            k = math.hypot(n[0], n[1])
            e1 = (-n[1] / k, n[0] / k, 0.0) if k > 1e-9 else (1.0, 0.0, 0.0)
            e2 = (n[1] * e1[2] - n[2] * e1[1], n[2] * e1[0] - n[0] * e1[2], n[0] * e1[1] - n[1] * e1[0])
            flat = [[round(sum(a * b for a, b in zip(p, e1)), 3), round(sum(a * b for a, b in zip(p, e2)), 3)] for p in P]
            result[f["pid"]] = {"wall": None, "ring2d": None, "flat": flat}
            continue

        home = None
        for c in clusters:
            dot = n[0] * c["n"][0] + n[1] * c["n"][1] + n[2] * c["n"][2]
            if dot > _WALL_DOT_MIN:
                home = c
                break
        if home is None:
            home = {"n": n, "faces": []}
            clusters.append(home)
        home["faces"].append((f["pid"], P))

    walls: list = []
    for c in clusters:
        n = c["n"]
        tlen = math.hypot(n[0], n[1])
        t = (-n[1] / tlen, n[0] / tlen)  # horizontal direction along the wall
        wid = len(walls)
        s0 = h0 = float("inf")
        s1 = h1 = float("-inf")
        for pid, P in c["faces"]:
            ring2d = [[round(p[0] * t[0] + p[1] * t[1], 3), round(p[2], 3)] for p in P]
            result[pid] = {"wall": wid, "ring2d": ring2d, "flat": ring2d}
            for s, h in ring2d:
                s0, s1 = min(s0, s), max(s1, s)
                h0, h1 = min(h0, h), max(h1, h)
        walls.append(
            {
                "id": wid,
                "faces": [pid for pid, _ in c["faces"]],
                "s0": round(s0, 3),
                "s1": round(s1, 3),
                "h0": round(h0, 3),
                "h1": round(h1, 3),
            }
        )
    return result, walls


def grant_polygon_ids(raw: bytes, s: int, e: int, gid: str,
                      needed: "set[str]") -> "tuple[bytes, list[str]]":
    """Materialize gml:id on polygons that lack one (newyork etc., #16).

    needed holds planned IDs of the form `<gid>_p<n>` (n = document order of
    Polygons under boundedBy within the building span; same counting as attr's
    _parse_building). IDs that already exist are left alone. Inserts gml:id
    into each target Polygon's opening tag (its exterior ring's ID is
    grant_ring_ids'). Coordinates and element structure are unchanged
    (gml:id is a standard GML attribute, XSD-conformant).
    Returns: (updated raw, list of granted IDs).
    """
    span = raw[s:e]
    to_add = {p for p in needed
              if re.search(rb'gml:id="' + re.escape(p.encode()) + rb'"', span) is None
              and p.startswith(f"{gid}_p")}
    if not to_add:
        return raw, []
    idx = {int(p.rsplit("_p", 1)[1]): p for p in to_add}

    bounded_re = re.compile(rb"<(?:\w+:)?boundedBy\b.*?</(?:\w+:)?boundedBy>", re.DOTALL)
    poly_open_re = re.compile(rb"<(?:\w+:)?Polygon\b[^>]*>")
    inserts: list = []  # (offset within span, bytes to insert)
    n = 0
    for bm in bounded_re.finditer(span):
        block = bm.group(0)
        for pm in poly_open_re.finditer(block):
            pid = idx.get(n)
            n += 1
            if pid is None:
                continue
            open_tag = pm.group(0)
            if b"gml:id=" in open_tag:
                continue  # real ID present (a mismatch with the planned ID is left alone)
            # Insert gml:id just before the ">" of <gml:Polygon ...>
            tag_end = bm.start() + pm.end() - 1
            inserts.append((tag_end, f' gml:id="{pid}"'.encode()))
    if not inserts:
        return raw, []
    return insert_into_span(raw, s, e, inserts), sorted(idx[k] for k in idx if idx[k] in to_add)


def insert_into_span(raw: bytes, s: int, e: int, inserts: list) -> bytes:
    """raw with each (offset within the span [s, e), bytes) inserted; the offsets are those of the
    unchanged span (the ids granted above and in grant_ring_ids)."""
    span = raw[s:e]
    for off, ins in sorted(inserts, reverse=True):
        span = span[:off] + ins + span[off:]
    return raw[:s] + span + raw[e:]


class TexRepo(attr.Repo):
    """Adds texture editing to the attribute editor's Repo: one object serves both editors of a clone."""

    # ---- New texturing (#119): one-atlas-per-building UV layout ----
    def _new_layout(self, code: str, gid: str) -> dict:
        """Deterministically compute the one-atlas-per-building layout: of an untextured building, or of the faces of a
        building whose images another building shares ("moved": face -> the shared image it leaves; decided 2026-12-02).

        Stacks a rectangular region per piece vertically, and normalizes the piece's rings (in metres) into the
        region to get UVs: an untextured building's pieces are its wall clusters (_wall_clusters, ring2d s×h; walls
        only, roofs etc. are not textured), the moved faces are a piece each (their own plane, "flat"), so that no
        two of them share pixels. Consistency is guaranteed because faces_json (the browser's baking coordinates)
        and apply (the GML textureCoordinates) use the same result.
        """
        import math

        b = self.building(code, gid)
        wall_info, walls = _wall_clusters(
            [{"pid": f["id"], "pts": f["pts"]} for f in b["lod2"] if f["id"]]
        )
        moved = self._shared_faces(code, gid, b["lod2"])
        if moved:
            ring = "flat"
            order = [{"id": pid, "faces": [pid], "s0": min(s for s, _ in fl), "s1": max(s for s, _ in fl),
                      "h0": min(h for _, h in fl), "h1": max(h for _, h in fl)}
                     for pid in moved if (fl := wall_info[pid]["flat"])]
        elif self.texmap(code, b["lod2"]):
            raise ValueError(tr(
                "tex.err_already_textured"))
        else:
            ring = "ring2d"
            order = [w for w in walls if w["faces"]]
        if not order:
            raise ValueError(tr("tex.err_no_walls"))

        # Stack by descending height (ties broken deterministically by width and id). Lower resolution until it fits
        order = sorted(
            order,
            key=lambda w: (-(w["h1"] - w["h0"]), -(w["s1"] - w["s0"]), w["id"]),
        )
        ppm = _NEW_PPM
        width = height = 0
        for _ in range(6):
            width = max(int(math.ceil((w["s1"] - w["s0"]) * ppm)) for w in order)
            height = sum(
                int(math.ceil((w["h1"] - w["h0"]) * ppm)) for w in order
            ) + _NEW_GUTTER * (len(order) - 1)
            if max(width, height) <= image_head.NEW_LONG_SIDE:
                break
            ppm *= image_head.NEW_LONG_SIDE / max(width, height) * 0.999

        uv: dict = {}
        y = 0
        for w in order:
            hpx = int(math.ceil((w["h1"] - w["h0"]) * ppm))
            for pid in w["faces"]:
                uv[pid] = [
                    [
                        round((s - w["s0"]) * ppm / width, 6),
                        round(1.0 - (y + (w["h1"] - h) * ppm) / height, 6),
                    ]
                    for s, h in wall_info[pid][ring]
                ]
            y += hpx + _NEW_GUTTER
        return {
            "img": _VIRTUAL_PREFIX + gid,
            "width": width,
            "height": height,
            "walls": walls,
            "wall_info": wall_info,
            "uv": uv,
            "moved": {pid: moved[pid] for pid in uv if pid in moved},
        }

    def _shared_faces(self, code: str, gid: str, faces: list) -> dict:
        """Face -> its image, of the building's faces whose image another building shares (in face order)."""
        texmap, shared = self.texmap(code, faces), {}
        for f in faces:
            img = texmap.get(f["id"], {}).get("img")
            if img is not None and img not in shared:
                shared[img] = self._owners(code, gid, faces, img) != {gid}
        return {f["id"]: texmap[f["id"]]["img"] for f in faces if f["id"] in texmap and shared[texmap[f["id"]]["img"]]}

    # ---- Face listing ----
    def _owners(self, code: str, gid: str, faces: list, img: str) -> set:
        """The buildings whose faces the image `img` textures (its atlas is shared when that is not just `gid`): a target
        among `faces` (building gid's) is gid's; any other is the building whose member holds that gml:id in the file's
        bytes (none: it counts for no building)."""
        targets = self.textures(code)["targets"].get(img, [])
        mine = {f["id"] for f in faces}
        others = [p for p in targets if p not in mine]
        owners = {gid} if len(others) < len(targets) else set()
        if others:
            raw = self.tile_path(code).read_bytes()
            spans = building_identity.building_spans(raw).items()
            for pid in others:
                m = re.search(rb":id=[\"']" + re.escape(pid.encode("utf-8")) + rb"[\"']", raw)
                owners |= {g for g, (s, e) in spans if m and s <= m.start() < e}
        return owners

    def faces_json(self, code: str, gid: str) -> dict:
        b = self.building(code, gid)
        targets = self.textures(code)["targets"]
        texmap = self.texmap(code, b["lod2"])
        # Compute coplanar clusters (walls) (classified by geometry, textured or not)
        wall_info, walls = _wall_clusters(
            [{"pid": f["id"], "pts": f["pts"]} for f in b["lod2"] if f["id"]]
        )
        # A building's faces on an image another building shares, and an untextured building's walls, are laid out
        # afresh on a virtual atlas (#119; decided 2026-12-02: a building's textures are its own). The page makes that
        # atlas at its size (atlases), fills a moved face first with what it shows today ("was": its image and its
        # coordinates there), and bakes on it as on any other atlas
        new_atlas = layout = None
        if b["lod2"] and (not texmap or self._shared_faces(code, gid, b["lod2"])):
            try:
                layout = self._new_layout(code, gid)
            except ValueError:
                layout = None  # no walls etc. → "nothing editable" as before
        fresh = layout["uv"] if layout else {}
        faces = []
        for f in b["lod2"]:
            pid = f["id"]
            info = texmap.get(pid)
            if pid in fresh:
                img, uv = layout["img"], fresh[pid]
            elif info and not (layout and layout["moved"] and info["img"] in layout["moved"].values()):
                img, uv = info["img"], info["uv"]
            else:
                continue  # untextured (roofs etc. of a new layout), or a degenerate face of a shared image
            w = wall_info.get(pid, {"wall": None, "ring2d": None})
            faces.append(
                {
                    "pid": pid,
                    "img": img,
                    "uv": uv,
                    "shared": len(targets.get(img, [])) or 1,
                    "was": {"img": info["img"], "uv": info["uv"]} if pid in fresh and info else None,
                    "wall": w["wall"],
                    "ring2d": w["ring2d"],
                    # 3D ring for camera-alignment mode [[lon, lat, z], ...] (vertex order matches uv)
                    "ring3d": f["pts"],
                }
            )
        if layout is not None and not texmap:
            new_atlas = {"img": layout["img"]}

        # Rebuild the wall face lists with textured faces only (exclude geometry-only faces)
        tex_pids = {f["pid"] for f in faces}
        walls = [
            {**w, "faces": [p for p in w["faces"] if p in tex_pids]}
            for w in walls
        ]
        walls = [w for w in walls if len(w["faces"]) > 0]
        return {
            "tile": code,
            "gid": gid,
            "buildingID": b["buildingID"],
            "faces": faces,
            "walls": walls,
            "newAtlas": new_atlas,
            # the image the page is to write for each atlas: its pixel size and JPEG quality
            "atlases": {img: self._target(img, layout) for img in {f["img"] for f in faces}},
        }

    def _target(self, img: str, layout: "dict | None" = None) -> dict:
        """{"width", "height", "quality"} of the image to write for an atlas, as the rule asks
        (kit/shared/image_head.py): a replacement keeps the pixel size and the JPEG quality of the
        image it replaces; a new atlas (layout) is the layout's size, at most image_head.NEW_LONG_SIDE
        on its long side, at the city's quality, and `bytes`, at most what its proposal carries
        (image_room): the page writes it with fewer pixels until it fits. An image without a quality
        (a PNG) is replaced at the city's quality; one that cannot be read leaves the size to the page
        (None). A replacement is never made smaller (it keeps the pixel size of the one it replaces), so
        it names `size`, the bytes of the image it replaces, and `bytes`, what a proposal carries: the page
        refuses a photo on an atlas whose image is larger than that when the photo is put on (the kit's own
        refusal at the send stays the last word)."""
        target = {"width": None, "height": None, "quality": image_head.NEW_QUALITY}
        if layout is not None:
            return {**target, "width": layout["width"], "height": layout["height"], "bytes": image_room(len(layout["uv"]))}
        path = (self.bldg_dir / img).resolve()
        try:
            if not path.is_relative_to(self.bldg_dir.resolve()):
                return target
            raw = path.read_bytes()
            seen = image_head.describe(raw)
        except (OSError, ValueError):
            return target
        return {"width": seen["width"], "height": seen["height"], "quality": seen["quality"] or target["quality"],
                "size": len(raw), "bytes": image_room(0)}

    # ---- Texture apply (add new image + replace imageURI leaf value) ----
    def _new_image(self, b64, folder: str) -> "tuple[bytes, str, Path, dict | None]":
        """A baked image checked for the data folder: (bytes, path relative to the buildings'
        folder, absolute path, what it is as read back: image_head.describe), named by its
        content (R1: existing images are never changed). What the browser made is taken as it
        is, also where it differs from what was asked (the reply says both); whether it is the
        image its name says is the texture check's, before the proposal is sent (#106)."""
        data = base64.b64decode(str(b64))
        if len(data) > _IMAGE_MAX_BYTES:
            raise ValueError(tr("tex.err_image_too_large"))
        newrel = str(PurePosixPath(folder) / f"tex_{hashlib.sha256(data).hexdigest()[:12]}.jpg")
        newpath = (self.bldg_dir / newrel).resolve()
        if not newpath.is_relative_to(self.bldg_dir.resolve()):
            raise ValueError(tr("tex.err_bad_image_path"))
        if newpath.exists() and newpath.read_bytes() != data:   # practically never happens
            raise RuntimeError(tr("tex.err_hash_collision", path=newrel))
        try:
            made = image_head.describe(data)
        except ValueError:
            made = None
        return data, newrel, newpath, made

    def apply_textures(self, code: str, gid: str, images: list) -> dict:
        """Apply images: [{"orig": current imageURI, "data": base64 of the baked JPEG}].

        An image of the building's own is replaced in place; the virtual atlas (__new__/<gid>: an untextured
        building's walls, or the faces of images another building shares, laid out afresh) is written by
        _apply_new_texture (#119), at most one, after the replacements.
        """
        if not images:
            raise ValueError(tr("tex.err_no_changes"))
        new = [i for i in images if str(i.get("orig", "")).startswith(_VIRTUAL_PREFIX)]
        if len(new) > 1:
            raise ValueError(tr(
                "tex.err_new_single_image"))
        own = [i for i in images if i not in new]
        done = self._replace_in_place(code, gid, own) if own else None
        if not new:
            return done
        made = self._apply_new_texture(code, gid, new[0])
        if done:
            made = {**made, "added": done["added"] + made["added"], "removed": done["removed"],
                    "replaced": done["replaced"] + made["replaced"]}
        return made

    def _replace_in_place(self, code: str, gid: str, images: list) -> dict:
        path = self.tile_path(code)
        faces = self.building(code, gid)["lod2"]
        targets = self.textures(code)["targets"]

        raw = path.read_bytes()
        writes: dict = {}   # every item is checked before any image is written
        replaced: list = []
        for item in images:
            orig = str(item["orig"])
            if orig not in targets:
                raise ValueError(tr(
                    "tex.err_unknown_imageuri", orig=orig))
            owners = self._owners(code, gid, faces, orig)
            if owners != {gid}:   # never offered: its faces are laid out afresh (faces_json)
                raise ValueError(tr(
                    "tex.err_shared_atlas",
                    orig=orig, owners=sorted(owners),
                ))
            asked = self._target(orig)
            data, newrel, newpath, made = self._new_image(item["data"], str(PurePosixPath(orig).parent))

            # Replace the imageURI leaf value (verified unique within the file. R1: existing images untouched)
            pat = re.compile(
                rb"(<(?:\w+:)?imageURI>)" + re.escape(orig.encode("utf-8")) + rb"(</(?:\w+:)?imageURI>)"
            )
            hits = list(pat.finditer(raw))
            if len(hits) != 1:
                raise ValueError(tr(
                    "tex.err_imageuri_match_count",
                    n=len(hits), orig=orig))
            m = hits[0]
            raw = raw[: m.start()] + m.group(1) + newrel.encode("utf-8") + m.group(2) + raw[m.end() :]

            writes[newrel] = (newpath, data)
            replaced.append({"orig": orig, "new": newrel, "asked": asked, "made": made})

        removed = [r["orig"] for r in replaced if self._nothing_refers_to(r["orig"], path)]
        for newpath, data in writes.values():
            newpath.write_bytes(data)
        path.write_bytes(raw)
        for orig in removed:       # the replaced image goes with the commit that replaces it (R26): nothing refers to it any more
            (self.bldg_dir / orig).unlink()
        self._forget(code)
        return {
            "ok": True,
            "relpath": self._rel(path),
            "added": list(writes),
            "removed": removed,
            "replaced": replaced,
        }

    def _nothing_refers_to(self, orig: str, tile: Path) -> bool:
        """Whether the image `orig` (relative to the buildings' folder) can go with a replacement in `tile`: it is a file of the
        repository, and no other .gml beside it names it as an image (the tile itself was seen to name it once, and the replacement
        takes that name away). Tiles share an image folder, so every .gml below the buildings' folder is looked at; the file's
        name is looked for at the end of a value (whatever path leads to it), so that a doubt keeps the image. No XML is read."""
        image = self.bldg_dir / orig
        if not image.is_file() or not self._git("ls-files", "--", self._rel(image), check=False).stdout.strip():
            return False
        name = re.compile(rb">[^<]*" + re.escape(PurePosixPath(orig).name.encode("utf-8")) + rb"\s*<")
        return not any(name.search(other.read_bytes()) for other in self.bldg_dir.rglob("*.gml") if other.resolve() != tile.resolve())

    def _apply_new_texture(self, code: str, gid: str, item: dict) -> dict:
        """New texturing (#119): add a one-per-building atlas and insert an appearance block.

        - Coordinates are unchanged. Only references to existing polygon gml:id /
          exterior ring gml:id. For data without IDs (newyork etc., #16),
          gml:id is granted to the target building's polygons first (standard
          GML attribute; deterministic document-order IDs)
        - Images are added new under content-addressed names (R1); committed
          together with the GML for R3 consistency
        - Elements use the fixed app: prefix (consistent with the check regexes
          of scripts/texture_check.py); xmlns:app is declared locally on the
          element (the root opening tag is untouched); BOM/CRLF preserved
        - From the 2nd building in the same tile onward, surfaceDataMember is
          appended inside the existing app:Appearance
        - Faces moved off an image another building shares (layout["moved"]):
          their target elements leave the shared textures, whose image and other
          targets stay, and the new texture goes into the appearance they stood in
        """
        path = self.tile_path(code)
        orig = str(item["orig"])
        if orig != _VIRTUAL_PREFIX + gid:
            raise ValueError(tr(
                "tex.err_virtual_name_mismatch",
                orig=orig))
        layout = self._new_layout(code, gid)
        # Image path: <the tile's appearance folder>/tex_<sha256 first 12>.jpg (the dialect pack names
        # the folder after its own file names; else <file stem>_appearance)
        folder = (self._pack.appearance_dir or (lambda stem: f"{stem}_appearance"))(path.stem)
        data, newrel, newpath, made = self._new_image(item["data"], folder)

        raw = path.read_bytes()
        spans = building_identity.building_spans(raw)
        if gid not in spans:
            raise KeyError(gid)
        s, e = spans[gid]

        # Materialize gml:id on polygons lacking one (newyork etc., #16).
        # Spans shift after granting, so refetch them
        raw, ids_added = grant_polygon_ids(raw, s, e, gid, set(layout["uv"]))
        if ids_added:
            spans = building_identity.building_spans(raw)
            s, e = spans[gid]

        # textureCoordinates ring target = each polygon's exterior ring gml:id; an exterior ring
        # without one (polygons with IDs, rings without: Munich etc.) gets <pid>_r0
        raw, ring_ids = grant_ring_ids(raw, s, e, list(layout["uv"]))
        for pid in layout["uv"]:
            if pid not in ring_ids:
                raise ValueError(tr(
                    "tex.err_ring_no_id",
                    pid=pid))

        moved, at = layout["moved"], None   # at: where the first moved target stood
        if moved:
            gone = sorted((start, end) for img, targets in attr.texture_spans(raw) if img in set(moved.values())
                          for pid, start, end in targets if pid in moved)
            keep, last = [], 0
            for start, end in gone:
                while start > last and raw[start - 1] in b" \t\r\n":
                    start -= 1      # a target goes with its indentation
                keep.append(raw[last:start])
                last = end
            at = len(keep[0])
            raw = b"".join(keep + [raw[last:]])

        # surfaceDataMember block (targets in building face order; first UV repeated at the end to close the ring)
        eol = "\r\n" if b"\r\n" in raw[:4096] else "\n"
        lines = [
            f"<app:surfaceDataMember><app:ParameterizedTexture>"
            f"<app:imageURI>{newrel}</app:imageURI>",
            "\t\t\t\t\t<app:mimeType>image/jpg</app:mimeType>",
        ]
        for f in self.building(code, gid)["lod2"]:
            pid = f["id"]
            uv = layout["uv"].get(pid)
            if not uv:
                continue
            coords = " ".join(f"{u:.6f} {v:.6f}" for u, v in uv + [uv[0]])
            lines += [
                f'\t\t\t\t\t<app:target uri="#{pid}">',
                "\t\t\t\t\t\t<app:TexCoordList>",
                f'\t\t\t\t\t\t\t<app:textureCoordinates ring="#{ring_ids[pid]}">'
                f"{coords}</app:textureCoordinates>",
                "\t\t\t\t\t\t</app:TexCoordList>",
                "\t\t\t\t\t</app:target>",
            ]
        lines.append("\t\t\t\t</app:ParameterizedTexture></app:surfaceDataMember>")
        sdm = eol.join(lines)

        if at is not None or b"<app:appearanceMember" in raw:
            # Append to the Appearance the moved targets stood in, else the existing one (this tool creates one per tile)
            anchor = b"</app:Appearance>"
            opened = raw.rfind(b"<app:Appearance", 0, at) if at is not None else 0
            i = raw.find(anchor, at) if at is not None else raw.find(anchor)
            if (opened < 0 or i < 0 or (raw.rfind(anchor, 0, at) > opened if at is not None
                                        else raw.count(anchor) != 1)):
                raise ValueError(tr(
                    "tex.err_appearance_not_unique"))
            insert = ("\t" + sdm + eol + "\t\t").encode("utf-8")
        else:
            # New: just before the first cityObjectMember (directly under CityModel, where delivered data keeps it)
            m = re.search(rb"<(?:\w+:)?cityObjectMember\b", raw)
            if not m:
                raise ValueError(tr(
                    "tex.err_no_cityobjectmember"))
            i = m.start()
            # the appearance module of the file's own CityGML version (1.0 data reads appearance/1.0)
            app_ns = citygml_dialect.ns_for_bytes(raw)["app"]
            block = eol.join(
                [
                    f'<app:appearanceMember xmlns:app="{app_ns}">'
                    "<app:Appearance><app:theme>rgbTexture</app:theme>",
                    "\t\t\t" + sdm,  # lines 2+ of sdm carry their own indentation
                    "\t\t</app:Appearance></app:appearanceMember>",
                ]
            )
            insert = (block + eol + "\t").encode("utf-8")
        raw = raw[:i] + insert + raw[i:]

        newpath.parent.mkdir(parents=True, exist_ok=True)
        newpath.write_bytes(data)
        path.write_bytes(raw)
        self._forget(code)
        return {
            "ok": True,
            "relpath": self._rel(path),
            "added": [newrel],
            "removed": [],      # new texturing has no old image; a shared image stays
            "replaced": [{"orig": orig, "new": newrel, "asked": self._target(orig, layout), "made": made,
                          **({"split": sorted(set(moved.values()))} if moved else {})}],
            "new": not moved,
            "idsAdded": ids_added,
        }


def _texture_reopen(repo: TexRepo, copy: dict, commit: str) -> dict:
    """The texture editor's page opens on a copy (Kind.reopen) with its building, the proposer's notes, the images the commit holds
    (read through copies.image) and the changed faces that still belong to the atlas they were changed in. A
    face that is gone or now sits in another atlas is left out and named in `left`. A copy whose commit can
    no longer be read (another clone of the city, a clone made anew, a practice city's reset) cannot be opened."""
    body = copy.get("input") or {}
    images = [{"orig": r["orig"], "path": repo._rel(repo.bldg_dir / r["new"])} for r in copy.get("replaced") or []
              if isinstance(r, dict) and isinstance(r.get("new"), str) and (repo.bldg_dir / r["new"]).is_relative_to(repo.root)]
    if not images or any(repo._git("cat-file", "-e", f"{commit}:{img['path']}", check=False).returncode != 0 for img in images):
        raise copies.unreadable()
    try:
        today = {f["pid"]: f for f in repo.faces_json(str(copy["tile"]), str(copy["building"]))["faces"]}
    except (KeyError, FileNotFoundError) as exc:
        raise copies.NoCopy(tr("common.err_copy_building")) from exc
    sent_in = {img["orig"] for img in images}
    keep = [pid for pid in body.get("faces") or [] if pid in today and today[pid]["img"] in sent_in]
    left = [pid for pid in body.get("faces") or [] if pid not in keep]
    return {"ok": True, "tile": copy["tile"], "building": copy["building"], "reason": str(body.get("reason") or ""),
            "faces": keep, "left": left, "images": images}


def _texture_send(repo: TexRepo, body: dict) -> tuple:
    """The texture editor's proposal (Kind.prepare): its images and the reason, written by apply()."""
    code = body["tile"]
    gid = body["gid"]
    images = body.get("images") or []
    face_count = int(body.get("faceCount") or 0) or len(images)
    reason = (body.get("reason") or "").strip()
    if not body.get("consentCC0"):
        raise ValueError(tr(
            "tex.err_cc0_required"))
    if not pr_reason.filled(reason):   # the proposal's reason section, which the city's check reads
        raise ValueError(tr(
            "tex.err_reason"))

    def apply() -> "attr.Edit":
        # inside the send lock, on the freshly fetched base
        result_apply = repo.apply_textures(code, gid, images)
        added = result_apply["added"]
        removed = result_apply.get("removed", [])
        is_new = bool(result_apply.get("new"))  # new texturing (#119) or replacement
        split = [r for r in result_apply["replaced"] if r.get("split")]   # faces moved off shared images
        was = lambda r: ", ".join(r["split"]) if r.get("split") else r["orig"]  # noqa: E731

        def describe(building_id: str, rights: str) -> "tuple[str, str, str, str]":
            verb = "Add" if is_new else "Update"
            subject = f"{verb} textures ({face_count} faces): {building_id}"
            lines = [subject, ""]
            lines += [
                f"- {'(no existing texture)' if is_new else was(r)} → {r['new']}"
                for r in result_apply["replaced"]
            ]
            lines.append("")
            message = attr.commit_message(lines, reason, building_id, rights, repo.root, "citygml-tex-editor")

            # The proposal's title and text are repo-facing: they resolve in the repository's
            # working language (4dcitygml.json "lang"). The commit subject above
            # stays English (history contract). The ja/de title prefixes
            # (pr.title_tex_* catalog values) match hub/CI title fallbacks —
            # contract-tested; classification is branch-first (tex/) anyway.
            rlang = repo._repo_lang
            no_texture = tr_lang(rlang, "proposal.tex_no_existing")
            rows = "\n".join(
                (f"| {no_texture} | `" + r["new"] + "` |")
                if is_new
                else f"| `{was(r)}` | `{r['new']}` |"
                for r in result_apply["replaced"]
            )
            ids_note = (
                " " + tr_lang(rlang, "proposal.tex_ids_note")
                if result_apply.get("idsAdded") else ""
            )
            mechanism = (
                tr_lang(rlang, "proposal.tex_mechanism_new")
                + ids_note
                if is_new
                else " ".join(
                    [tr_lang(rlang, "proposal.tex_mechanism_update")] * (len(split) < len(result_apply["replaced"]))
                    + [tr_lang(rlang, "proposal.tex_removed", path=path) for path in removed]
                    + [tr_lang(rlang, "proposal.tex_split", orig=was(r), new=r["new"]) for r in split])
            )
            heading = (tr_lang(rlang, "proposal.heading_tex_new")
                       if is_new else
                       tr_lang(rlang, "proposal.heading_tex_update"))
            if is_new:
                title = tr_lang(rlang, "proposal.title_tex_add",
                                   n=face_count, bid=building_id)
            else:
                title = tr_lang(rlang, "proposal.title_tex_update",
                                   n=face_count, bid=building_id)
            text = (
                f"## {heading} ({building_id} / `{gid}` / {face_count} faces)\n\n"
                + tr_lang(rlang, "proposal.tex_columns")
                + f"\n|---|---|\n{rows}\n\n"
                f"{mechanism}\n\n"
                f"## {tr_lang(rlang, 'proposal.heading_rights')}\n\n"
                + tr_lang(rlang, "proposal.rights_agreed",
                          url="../blob/main/docs/data-contribution-policy.md", version=rights)
                + "\n"
            )

            return message, title, text, reason

        return attr.Edit(describe, added=[repo._rel(repo.bldg_dir / a) for a in added],
                         removed=[repo._rel(repo.bldg_dir / a) for a in removed],
                         extra={"added": added, "removed": removed, "replaced": result_apply["replaced"]}, can_shrink=is_new or len(split) == len(result_apply["replaced"]))

    return [(None, reason)], apply


TEXTURE = attr.Kind("texture", _texture_send, _texture_reopen)


def grant_ring_ids(raw: bytes, s: int, e: int, pids: list) -> "tuple[bytes, dict]":
    """The exterior ring gml:id of each polygon pid in the building span [s, e); a ring without
    one gets gml:id="<pid>_r0" (nothing else changes). Returns (raw, {pid: ring id}); a pid whose
    polygon is not found is absent."""
    ids: dict = {}
    inserts: list = []
    span = raw[s:e]
    for pid in pids:
        pm = re.search(rb'<(?:\w+:)?Polygon\b[^>]*\sgml:id="' + re.escape(pid.encode("utf-8")) + rb'"[^>]*>', span)
        if pm is None:
            continue
        rm = re.search(rb"<(?:\w+:)?LinearRing\b([^>]*)>", span[pm.end():])
        if rm is None:
            continue
        own = re.search(rb'gml:id="([^"]+)"', rm.group(1))
        if own:
            ids[pid] = own.group(1).decode("utf-8")
            continue
        inserts.append((pm.end() + rm.start(1), f' gml:id="{pid}_r0"'.encode()))
        ids[pid] = f"{pid}_r0"
    return insert_into_span(raw, s, e, inserts), ids


PAGE = "/tex/"   # the texture editor's page on the hub's server


def _tone_standard() -> "dict | None":
    """The city's standard tone (tone_standard.json), None when there is none."""
    std = APP_DIR / "tone_standard.json"
    return json.loads(std.read_text(encoding="utf-8")) if std.is_file() else None


def routes(repo, nav) -> list:
    """The texture editor's page, copies and send (`repo()` is the clone's TexRepo; `nav()` the chooser and the
    tools its header links to); the city's data it reads is the attribute editor's (attr.routes)."""
    return [
        attr.GET(PAGE, lambda h, m: attr.screen(h, APP_DIR / "index.html", "tex_editor", {"hub": "/", "nav": nav()})),
        attr.GET(r"/api/tonestandard", lambda h, m: h._json({"ok": True, "standard": _tone_standard()})),
        attr.GET(r"/api/copy/tex/([^/]+)", lambda h, m: h._json(repo().reopen(TEXTURE, m[1]))),
        attr.GET(r"/api/copy/tex/([^/]+)/image", lambda h, m: h._bytes(
            copies.image(repo().root, m[1], (parse_qs(urlsplit(h.path).query).get("path") or [""])[0]), "image/jpeg", "no-store")),
        attr.GET(r"/api/faces/([^/]+)/([^/]+)", lambda h, m: h._json({"ok": True, **repo().faces_json(m[1], unquote(m[2]))})),
        attr.POST(r"/api/send/tex", lambda h, m: h._json(repo().send(TEXTURE, h.body()))),
    ]
