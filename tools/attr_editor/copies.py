# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The copies of the editors' sends, one store for both editors: the send writes them, the hub's list reads
them, an editor opens on one again. One file per city beside the settings (copies[<commit>]); a copy's `kind`
says which editor made it. Copies are never deleted."""
from __future__ import annotations

import re
from pathlib import Path

import runtime

tr = runtime.translator("attr_editor")
tex_tr = runtime.translator("tex_editor")


class NoCopy(LookupError):
    """The copy a page was asked to open on cannot be opened (not kept on this computer, made by the other editor, no longer readable)."""


def path(city) -> Path:
    """The file of a city's copies, under the person's files like the settings."""
    return runtime.home() / ".citygml" / "copies" / (str(city).lower().replace("/", "__") + ".json")


def read(city) -> dict:
    """The copies of a city, commit id -> record ({} when there are none; an entry that is no copy is passed over)."""
    copies = runtime.read_json(path(city)).get("copies")
    return {c: r for c, r in copies.items() if re.fullmatch(r"[0-9a-f]{40}", c) and isinstance(r, dict)} if isinstance(copies, dict) else {}


def update(city, commit: str, **fields) -> dict:
    """Merge fields into the copy of `commit` (made when new), under the file's lock, atomically.
    OSError when the file cannot be written: a copy that is not kept is told, never ignored."""
    def mutate(data: dict) -> None:
        copies = data.setdefault("copies", {})
        copies[commit] = {**(copies.get(commit) if isinstance(copies.get(commit), dict) else {}), **fields}
    return runtime.update_json(path(city), mutate, tell=True, valid=lambda data: isinstance(data.get("copies", {}), dict),
                               private=True)["copies"][commit]


def kept(root, commit: str, kind: str) -> dict:
    """The copy of a send to the clone's city that an editor of `kind` can open; NoCopy, one sentence, when there is none."""
    copy = read(runtime.github_nwo(runtime.city_of(root))).get(str(commit or ""))
    if copy is None:
        raise NoCopy(tr("editor.err_no_copy"))
    if copy.get("kind") != kind:
        raise NoCopy(tr("editor.err_copy_other_editor"))
    return copy


def unreadable() -> NoCopy:
    """The images a texture copy names can no longer be read from its commit."""
    return NoCopy(tex_tr("tex.err_copy_unreadable"))


def image(root, commit: str, name: str) -> bytes:
    """One image of a texture copy's commit (only the images the copy lists), as it was sent."""
    if name not in (kept(root, commit, "texture").get("images") or []):
        raise unreadable()
    shown = runtime.git(root, "show", f"{commit}:{name}", binary=True)
    if shown.returncode != 0:
        raise unreadable()
    return shown.stdout
