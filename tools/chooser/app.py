# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The building chooser: the city's map, its tiles and their buildings' footprints. Its one output is a
building reference (tile code, gml:id), handed to a tool as `<tool url>?tile=<code>&bid=<gml:id>`.

It knows no tool and parses nothing: the hub hands it the data owner (`repo()`: map_config, tiles_json,
tile_json, textures) and the list of tools (`tools()`: key, label, desc, icon, url), so the map side changes alone."""
from __future__ import annotations

import threading
from pathlib import Path

import runtime

APP_DIR = Path(__file__).resolve().parent
PAGE = "/choose/"   # the chooser's page on the hub's server

tr = runtime.translator("chooser")


def _failed(h, e: Exception) -> bool:
    if isinstance(e, FileNotFoundError):
        h._error(tr("chooser.err_tile_not_found", exc=e), 404)
        return True
    return False


def _read_textures(data, code: str) -> None:
    try:
        data.textures(code)
    except Exception as e:  # noqa: BLE001 - the editor says it when the tile is opened
        print(f"  {code}: textures not read in advance ({type(e).__name__})")


def _tile(h, data, code: str) -> None:
    """The tile's footprints; its texture index is read in the background, so that the editors find it read when a
    building of the tile is opened (the data owner's per-tile lock makes a second start wait, not read again)."""
    tile = data.tile_json(code)
    threading.Thread(target=_read_textures, args=(data, code), name="citygml-textures", daemon=True).start()
    h._json({"ok": True, "tile": tile})


def routes(repo, tools) -> list:
    """The chooser's page (the map's values and the tools as `window.CITYGML`) and the two reads it makes."""
    return [
        runtime.route("GET", PAGE, lambda h, m: h.serve_file(
            APP_DIR / "index.html", {"hub": "/", "map": repo().map_config(), "tools": tools()}, "chooser"), _failed),
        runtime.route("GET", r"/api/tiles", lambda h, m: h._json({"ok": True, "tiles": repo().tiles_json()}), _failed),
        runtime.route("GET", r"/api/tile/([^/]+)", lambda h, m: _tile(h, repo(), m[1]), _failed),
    ]
