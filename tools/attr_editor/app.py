#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""CityGML attribute editor: routes of the hub's server (page /attr/).

Serves the browser UI (index.html / viewer.html) over the hub's city clone, to
browse/edit building attributes and send proposals.

- GML parsing happens server-side; the browser only gets lightweight JSON (memory cache).
- Edits never re-serialize the XML: only leaf values in the original byte stream
  are replaced via string substitution (UTF-8 BOM, CRLF, indentation and element
  order preserved byte-for-byte; consistent with the W6 minimal-diff gate).
- A change proposal is a commit (Building: trailer) on a branch of the clone; the kit
  (kit/, interface A) sends it to the city as an issue that carries it as a git bundle,
  with the account the hub connected for the city (never the computer's GitHub CLI).
"""
from __future__ import annotations

import contextlib
import html
import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from array import array
from datetime import datetime, timezone
from typing import Callable, NamedTuple
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree as ET
from xml.sax.saxutils import quoteattr

APP_DIR = Path(__file__).resolve().parent
# The shared runtime (program/runtime.py in the bundle, tools/runtime.py in the source
# tree) holds every fact the tools share and puts the other shared modules on sys.path.
_SHARED = next((d for d in (APP_DIR, APP_DIR.parent) if (d / "runtime.py").is_file()), None)
if _SHARED is None:
    sys.exit("runtime.py is missing next to the editor: install the tools again with the one-line command")
sys.path.insert(0, str(_SHARED))
import runtime  # noqa: E402
try:   # the one parser of a file that can be a stranger's (as scripts/citygml_xml.py imports it)
    from scripts import safe_xml  # noqa: E402
except ImportError:
    import safe_xml  # noqa: E402
import building_identity  # noqa: E402
import dialects  # noqa: E402
import citygml_dialect  # noqa: E402
import codelists as codelist_files  # noqa: E402
import citygml_faces  # noqa: E402
import pr_reason  # noqa: E402
import judge_change  # noqa: E402  (how the city's checks judge a change, #106)
import accounts  # noqa: E402
import git_sync  # noqa: E402
from attr_editor import copies  # noqa: E402  (the copies of the sends, both editors')
from interfaces import handover_app, handover_issue, handover_pull_request  # noqa: E402  (the kit, put on sys.path by runtime)
from proposer import propose  # noqa: E402
from shared.gh_client import LONGEST_WAIT, GitHub  # noqa: E402
from shared.git_client import GitFault  # noqa: E402


tr = runtime.translator("attr_editor")          # server-generated text in the display language
tr_lang = runtime.translator_in("attr_editor")  # repository-facing text in the city's working language

# ---- Theme pack (tools/themes/theme_loader.py via runtime; a broken theme.json is ignored) ----


_OSM = {"url": "https://tile.openstreetmap.org/{z}/{x}/{y}.png", "maxZoom": 19,
        "attribution": '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'}


def _gsi(layer: str, ext: str = "png") -> dict:
    return {"url": f"https://cyberjapandata.gsi.go.jp/xyz/{layer}/{{z}}/{{x}}/{{y}}.{ext}", "maxZoom": 18,
            "attribution": tr("editor.gsi_attribution")}


def basemaps(tiles: "str | None") -> dict:
    """The background layers of the screens for a city's `map.tiles`: `plan` under the editors'
    2D map, `street` and `photo` (None: no aerial layer) in the 3D view. OpenStreetMap unless the
    city declares GSI's tiles, which cover Japan only."""
    if tiles == "gsi":
        return {"plan": _gsi("pale"), "street": _gsi("std"), "photo": _gsi("seamlessphoto", "jpg")}
    return {"plan": _OSM, "street": _OSM, "photo": None}


def city_map_config(repo_root) -> dict:
    """The map the screens open on, from the clone's 4dcitygml.json: the background layers and,
    when the city sets them, the centre and zoom (only validated values are adopted; without
    them the screens start from a world view and fit the tiles)."""
    m = runtime.city_meta(repo_root).get("map") if repo_root is not None else None
    if not isinstance(m, dict):
        m = {}
    out: dict = {"basemaps": basemaps(m.get("tiles"))}
    c = m.get("center")
    if (isinstance(c, list) and len(c) == 2
            and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in c)
            and -90 <= c[0] <= 90 and -180 <= c[1] <= 180):
        out["center"] = [float(c[0]), float(c[1])]
    z = m.get("zoom")
    if isinstance(z, (int, float)) and not isinstance(z, bool) and 1 <= z <= 19:
        out["zoom"] = int(z)
    return out


# ---- Language pack (tools/i18n/i18n_loader.py via runtime; a broken catalog falls back to English) ----


def created_by_trailer(root: "Path | str", app: str) -> str:
    """Client-identification commit trailer (exchange contract Part B, SHOULD).

    `Created-By: <app>/<version>` - the version of the running hub (hub-v1.5.0 -> 1.5.0;
    maintainer decision 8, 2026-10-01), omitted when this runs from a tools checkout. It was
    read from the clone's install/tools-release.json, which a city repository does not carry
    (A11), so no version was ever written. Third-party clients emit their own name here; we
    emit ours for the same reason (reachability and ecosystem credit)."""
    tag = runtime.running_hub_tag() or ""
    version = tag.removeprefix("hub-v")
    return f"Created-By: {app}/{version}" if version else f"Created-By: {app}"


def sync_upstream_main(root) -> "str | None":
    """Bring the machine-managed local main in line with the upstream city repo.

    Delegates to the shared git_sync module: one cheap ls-remote round trip, then a
    fetch with git's progress-based abort (no wall-clock cut-off — a large annual
    update may take minutes and must be allowed to finish). Fail-open: offline or
    not a clone leaves the data as it is. Returns the new main commit when an
    update happened, else None.
    """
    result = git_sync.sync_main(Path(root).resolve(), runtime.upstream_url(root),
                                accounts.store_for(accounts.login_for_clone(root)), log=print)
    return result.get("head") if result.get("state") in ("updated", "ref-moved") else None


NS = citygml_dialect.NS
crs_transformer = citygml_dialect.crs_transformer
ns_for_root = citygml_dialect.ns_for_root


# For QName reconstruction (namespace URI → conventional prefix), both CityGML versions.
# Used for source-note keys
PREFIX_BY_URI = {
    **{uri: prefix for ns in (citygml_dialect.NS, citygml_dialect.NS10) for prefix, uri in ns.items()},
    "http://www.opengis.net/citygml/relief/2.0": "dem",
    "urn:oasis:names:tc:ciq:xsdschema:xAL:2.0": "xAL",
}

# Source recording (docs/provenance-rules.md): the convention is the dialect pack's (Pack.sources)
_THEMATIC_RE = re.compile(
    rb"<((?:\w+:)?)thematicSrcDesc\b([^>]*)>([^<]*)</(?:\w+:)?thematicSrcDesc>"
)
_CREATION_RE = re.compile(rb"<(?:\w+:)?creationDate>[^<]*</(?:\w+:)?creationDate>")


# Always read-only leaves (spec §3: gml:id, geometry, buildingID, creationDate)
READONLY_TAGS = {"creationDate"}   # and the leaf of the city's stable ID (building_identity.identity_leaf)
# Geometry tags (safety net rejected by the edit API; not shown in the UI)
GEOMETRY_TAGS = {"posList", "pos", "lowerCorner", "upperCorner"}
# The branch a proposal is committed on, named by the editor that makes it: wording only, nothing judges by it
BRANCH_PREFIX = {"attribute": "edit/", "texture": "tex/"}
WORDS = ("title", "text", "reason")   # a proposal's words in its copy: the editor writes them since the send is an order (a copy without them is of a send of before)
COPY_REF = "refs/citygml/copies/"      # + the proposal's branch name: keeps a proposal's commit and its images in the clone, and orders nothing


def _about(copy: dict) -> tuple:
    """The tile and the building a copy's proposal is about, as the kit is told them."""
    return copy.get("tile"), copy.get("building")


def _change_key(change: dict) -> str:
    """Stable edit key for an attribute leaf, shared between browser and server."""
    if change.get("key"):
        return str(change["key"])
    try:
        return f"{change['tag']}#{int(change['index'])}"
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(tr(
            "editor.err_change_ident",
        )) from exc


def validate_source_selections(
    changes: list[dict], source_selections: list[dict], code_table: dict[str, str],
    not_sources: frozenset = frozenset(),
) -> dict[str, dict[str, str]]:
    """Verify that every attribute value change has an explicitly selected, valid source
    (`not_sources`: codes that are never one; still shown for existing data). A city whose
    dialect records no sources, or whose data lacks the code list, records none."""
    leaf_changes = [c for c in changes if c.get("kind") != "src"]
    if not leaf_changes or not code_table:
        return {}

    selected: dict[str, dict[str, str]] = {}
    for item in source_selections:
        key = str(item.get("key") or "")
        code = str(item.get("code") or "").strip()
        if not key:
            raise ValueError(tr(
                "editor.err_source_target_ident",
            ))
        if key in selected:
            raise ValueError(tr(
                "editor.err_source_duplicate",
            ))
        if not code or code not in code_table:
            raise ValueError(tr(
                "editor.err_source_not_in_list",
            ))
        if code in not_sources:
            raise ValueError(tr(
                "editor.err_source_unknown_code",
            ))
        selected[key] = {"code": code, "label": str(code_table[code])}

    missing = [str(c.get("label") or c.get("tag") or tr("editor.attr_fallback"))
               for c in leaf_changes if _change_key(c) not in selected]
    if missing:
        raise ValueError(tr(
            "editor.err_source_missing",
            list=tr("editor.list_sep").join(dict.fromkeys(missing)),
        ))
    return selected


def _md_text(value: object) -> str:
    """Make user input safe as a single-line string embedded in the proposal text."""
    return (
        str(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        .replace("\r", " ").replace("\n", " ").strip()
    )


def _md_cell(value: object, blank: str = "(blank)") -> str:
    return _md_text(value).replace("|", "\\|") or blank


def _change_label(lang: str, change: dict) -> str:
    """Repo-language label of a change row (known tags translate; data names pass through)."""
    tag = str(change.get("tag") or "")
    return _md_text(label_in(lang, tag, str(change.get("label") or tag)))


def proposal_summary(
    leaf_changes: list[dict],
    selected_sources: dict[str, dict[str, str]],
    lang: str = "en",
) -> str:
    """Human summary paragraphs of the proposal text.

    Shared by proposal_text() and the send-dialog preview endpoint, so the
    preview is rendered by the same code as the text that is sent and cannot drift."""
    blank = tr_lang(lang, "proposal.blank")
    grouped: dict[str, dict] = {}
    for change in leaf_changes:
        src = selected_sources[_change_key(change)]
        group = grouped.setdefault(
            src["code"], {"label": src["label"], "changes": []}
        )
        group["changes"].append(change)

    summary_parts: list[str] = []
    for group in grouped.values():
        src_label = _md_text(group["label"])
        grouped_changes = group["changes"]
        if len(grouped_changes) == 1:
            change = grouped_changes[0]
            summary_parts.append(tr_lang(
                lang, "proposal.corrected_one",
                source=src_label, label=_change_label(lang, change),
                new=_md_text(change["new"]) or blank,
            ))
        else:
            lines = [tr_lang(lang, "proposal.checked_many",
                             source=src_label)]
            lines.extend(
                tr_lang(lang, "proposal.corrected_item",
                        label=_change_label(lang, c),
                        new=_md_text(c["new"]) or blank)
                for c in grouped_changes
            )
            summary_parts.append("\n".join(lines))
    return "\n\n".join(summary_parts)


def reason_text(
    leaf_changes: list[dict],
    selected_sources: dict[str, dict[str, str]],
    src_changes: list[dict],
    notes: str,
    lang: str = "en",
) -> str:
    """The proposal's reason, as the server writes it (R1, BC15): a sentence for each source the proposer chose
    ("Checked <source> and corrected <item> to <new>"), or, when only sources are recorded and no
    value changes, a sentence for each of them; then the proposer's own notes, which are optional. In a city
    that records no source per attribute there are no sentences, and the notes are the reason (they are asked).
    The send dialog's preview and the proposal are made by this one function, so they cannot differ."""
    sourced = [c for c in leaf_changes if _change_key(c) in selected_sources]
    if sourced:
        sentences = proposal_summary(sourced, selected_sources, lang)
    elif not leaf_changes:
        blank = tr_lang(lang, "proposal.blank")
        sentences = "\n\n".join(
            tr_lang(lang, "proposal.source_noted",
                    label=_md_text(c["label"]), new=_md_text(c["new"]) or blank)
            for c in src_changes)
    else:
        sentences = ""
    return "\n\n".join(part for part in (sentences, _md_text(notes)) if part)


def proposal_text(
    building_id: str,
    gid: str,
    leaf_changes: list[dict],
    selected_sources: dict[str, dict[str, str]],
    r28_codes: list[str] | None = None,
    lang: str = "en",
) -> str:
    """Build a proposal text readable by non-engineers from the changed values and sources.

    Repo-facing text: all prose and known attribute labels resolve in `lang`
    (the repository's working language), independent of the editor's UI
    language. The reason is not in it: it is a field of the proposal, which the kit
    writes into the text as the section the city's checks read (handover_issue.laid_out)."""

    def lbl(change: dict) -> str:
        return _change_label(lang, change)

    blank = tr_lang(lang, "proposal.blank")

    def cell(text: str) -> str:
        return text.replace("|", "\\|") or blank

    sourced = bool(selected_sources)       # a city that records no source per attribute has no column for it
    rows = "\n".join(
        "| " + cell(lbl(c)) + " | " + _md_cell(c["old"], blank) + " | "
        + _md_cell(c["new"], blank) + " | "
        + (tr_lang(lang, "proposal.source_cell",
                   label=_md_cell(selected_sources[_change_key(c)]["label"], blank),
                   code=_md_cell(selected_sources[_change_key(c)]["code"], blank)) + " |" if sourced else "")
        for c in leaf_changes
    )
    source_note = ""
    if r28_codes:
        codes = ", ".join(dict.fromkeys(r28_codes))
        source_note = "\n" + tr_lang(
            lang, "proposal.source_added", codes=codes) + "\n"
    return (
        f"## {tr_lang(lang, 'proposal.heading_target')}\n\n"
        + f"- {tr_lang(lang, 'proposal.label_building_id')}: {_md_text(building_id)}\n"
        + f"- {tr_lang(lang, 'proposal.label_internal_id')}: `{_md_text(gid)}`\n\n"
        + f"## {tr_lang(lang, 'proposal.heading_details')}\n\n"
        + (tr_lang(lang, "proposal.details_columns") + "\n|---|---|---|---|\n"
           if sourced else tr_lang(lang, "proposal.details_columns3") + "\n|---|---|---|\n")
        + rows
        + "\n"
        + source_note
    )


def _english_labels(prefix: str) -> dict:
    """Display names in English: the catalog's label.* entries, their one owner. Undefined tags display the tag name as-is."""
    try:
        en = json.loads((runtime.i18n_loader.CATALOG_DIR / "attr_editor" / "en.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):   # a broken catalog shows tag names, never stops the editor
        return {}
    return {k[len(prefix):]: v for k, v in en.items()
            if k.startswith(prefix) and (prefix != "label." or not k.startswith("label.risk_"))}


LABELS = _english_labels("label.")   # localname → English display name

# localname directly under Building → attribute-card group
_GROUP_BY_TOPTAG = {
    "class": "basic",
    "usage": "basic",
    "measuredHeight": "basic",
    "storeysAboveGround": "basic",
    "storeysBelowGround": "basic",
    "roofType": "basic",
    "yearOfConstruction": "basic",
    "buildingDetailAttribute": "detail",
    "buildingIDAttribute": "ident",
    "creationDate": "ident",
    "stringAttribute": "addr",
    "genericAttributeSet": "addr",
    "address": "addr",
    "bldgDisasterRiskAttribute": "risk",
    "bldgKeyValuePairAttribute": "kv",
    "bldgDataQualityAttribute": "quality",
}

_RISK_TITLES = _english_labels("label.risk_")   # risk attribute → English title


def ui_label(tag: str) -> str:
    """Attribute display name in the user's UI language (label.* catalog keys)."""
    return tr(f"label.{tag}", LABELS.get(tag, tag))


def label_in(lang: str, tag: str, fallback: str = "") -> str:
    """Attribute display name in an explicit language.

    Used with lang="en" for commit messages (history stays greppable English)
    and with the repo language for the proposal text. Unknown tags keep the caller's
    fallback (data-derived names are not translated)."""
    if tag in LABELS:
        return tr_lang(lang, f"label.{tag}", LABELS[tag])
    return fallback or tag


# --------------------------------------------------------------------------
# Byte spans and leaf-value replacement (same approach as reconstruct_minimal.py)
# --------------------------------------------------------------------------
building_spans = building_identity.building_spans   # gml:id -> [start, end) of each member

# The appearance's parts, found in the bytes (as building_spans finds the members): the namespace prefix is the file's
_TEXTURE = re.compile(rb"<((?:[\w.-]+:)?)ParameterizedTexture\b([^>]*)>")
_IMAGE = re.compile(rb"<(?:[\w.-]+:)?imageURI\b[^>]*>([^<]*)<")
_TARGET = re.compile(rb"<((?:[\w.-]+:)?)target\b([^>]*)>")
_URI = re.compile(rb"""\buri\s*=\s*(?:"([^"]*)"|'([^']*)')""")


def texture_spans(raw: bytes) -> list:
    """[(image, [(target polygon id, start, end of its target element), ...]), ...] of each ParameterizedTexture that
    names an image, in file order (what citygml_faces.textures yields, with where each target is)."""
    out = []
    for m in _TEXTURE.finditer(raw):
        if m.group(2).endswith(b"/"):
            continue
        end = raw.find(b"</" + m.group(1) + b"ParameterizedTexture>", m.end())
        if end < 0:
            break
        uri = _IMAGE.search(raw, m.end(), end)
        img = html.unescape(uri.group(1).decode("utf-8")).strip() if uri else ""
        if img:
            targets = []
            for t in _TARGET.finditer(raw, m.end(), end):
                u = _URI.search(t.group(2))
                pid = html.unescape((u.group(1) or u.group(2) or b"").decode("utf-8")).lstrip("#") if u else ""
                close = b"</" + t.group(1) + b"target>"
                targets.append((pid, t.start(), t.end() if t.group(2).endswith(b"/") else raw.index(close, t.end()) + len(close)))
            out.append((img, targets))
    return out


def _wrapper(declared: dict, inner: bytes) -> bytes:
    """`inner` (a part of a file) as a document of its own, with the file root's namespace declarations."""
    names = "".join(f" xmlns{':' + p if p else ''}={quoteattr(uri)}" for p, uri in declared.items())
    return f"<w{names}>".encode("utf-8") + inner + b"</w>"

# A building's footprint: the first ring's posList below the first of these that has one (LoD2-only data such as
# munich/newyork has only the ground surface). The full parse and the chooser's streaming read both take it from here.
FOOTPRINT_SOURCES = ("lod0RoofEdge", "lod1Solid", "GroundSurface")


def footprint(pos_text: "str | None", tf) -> list[list[float]]:
    """The footprint [[lat, lon], ...] of a ring's posList text; [] for an unknown CRS (no map), never lat/lon."""
    coords: list[list[float]] = []
    if pos_text:
        nums = [float(x) for x in pos_text.split()]
        if tf is not None:
            coords = [[round(v, 7) for v in tf(nums[i], nums[i + 1])] for i in range(0, len(nums) - 2, 3)]
    return coords


def footprint_center(coords: list) -> "list[float] | None":
    """The middle of a footprint's bounding box, None without a footprint."""
    if not coords:
        return None
    lats = [c[0] for c in coords]
    lons = [c[1] for c in coords]
    return [round((min(lats) + max(lats)) / 2, 7), round((min(lons) + max(lons)) / 2, 7)]


def _xml_escape(text: str) -> bytes:
    return (
        text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    ).encode("utf-8")


def _local(elem: ET.Element) -> str:
    tag = elem.tag
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _qname(elem: ET.Element, prefixes: "dict | None" = None) -> str:
    """The element's QName (prefix:local) by `prefixes` (PREFIX_BY_URI and the dialect pack's).
    Used for source-note keys."""
    tag = elem.tag
    if not isinstance(tag, str):
        return ""
    if tag.startswith("{"):
        uri, local = tag[1:].split("}", 1)
        prefix = (prefixes or PREFIX_BY_URI).get(uri)
        return f"{prefix}:{local}" if prefix else local
    return tag


def _line_indent(data: bytes, pos: int) -> bytes:
    """Return the indentation (tabs/spaces) from line start up to pos (the tag-opening '<')."""
    line_start = data.rfind(b"\n", 0, pos) + 1
    ws = data[line_start:pos]
    return ws if not ws.strip() else b""


# --------------------------------------------------------------------------
# Repository
# --------------------------------------------------------------------------
class Edit:
    """An edit written into the working tree, ready to send (send_proposal)."""

    def __init__(self, describe, added: "list[str] | None" = None, extra: "dict | None" = None, removed: "list[str] | None" = None,
                 can_shrink: bool = True):
        self.describe = describe        # (building ID, version of the rights text) -> (commit message, proposal's title, proposal's text, proposal's reason)
        self.added = list(added or [])  # new files the commit adds (repository paths)
        self.removed = list(removed or [])   # files the commit removes (repository paths): written as deleted in the working tree
        self.extra = dict(extra or {})  # facts the screen shows after sending
        self.can_shrink = can_shrink    # False: an image the edit adds cannot be made smaller (a replacement keeps the size of the image it replaces): the sentence of a proposal too large


class Kind(NamedTuple):
    """What one editor brings to the one send and the copy store: the kind of its copies (and branches); `prepare(repo,
    body)` -> (the words the proposer typed, as (label, text); apply(), which writes the edit inside the send lock and
    returns an Edit); `reopen(repo, copy, commit)` -> what its page needs to open on a copy."""
    name: str
    prepare: Callable
    reopen: Callable


def commit_message(lines: list, reason: str, building_id: str, rights: str, root, client: str) -> str:
    """A proposal's commit message: the editor's lines, the proposal's reason, and the trailers both editors write."""
    return "\n".join([*lines, *([reason, ""] if reason else []), f"Building: {building_id}",
                      building_identity.rights_text_trailer(rights), created_by_trailer(root, client)])


class SendError(RuntimeError):
    """A send that did not end as received, after its commit and its copy exist: `commit` names the copy
    (the page keeps the work, and a reload opens on this copy)."""

    def __init__(self, message: str, commit: str):
        super().__init__(message)
        self.commit = commit


_sending = threading.local()   # the account a sending thread pinned (Repo._one_account)


ci_tr = runtime.translator("ci")   # the checks' own catalog: their names


def row_label(row: dict) -> str:
    """A check's name in the display language."""
    return ci_tr(row["labelKey"], row["label"])


class Repo:
    def __init__(self, root: Path, data: str | None = None):
        self.root = root.resolve()
        # The data folders the city declares (data_dirs); inside one, its dialect pack may keep the
        # buildings in a folder of their own. No folder is guessed: an undeclared city is told to declare one.
        self._pack = runtime.city(self.root).pack
        self._prefixes = {**PREFIX_BY_URI, **dict(self._pack.namespaces)}
        packages = {
            bldg: d for d in runtime.data_dirs(self.root)
            for bldg in [dialects.buildings_dir(d, self._pack)]
            if (not data or data in d.name) and any(bldg.glob("*.gml"))
        }
        candidates = list(packages)
        if not candidates:
            raise RuntimeError(tr(
                "editor.err_no_bldg_data",
                root=self.root,
            ))
        # With multiple packages, use the one with the most data (total .gml bytes) (--data can override)
        self.bldg_dir = max(
            candidates,
            key=lambda d: sum(p.stat().st_size for p in d.glob("*.gml")),
        )
        # The data package: the declared folder that holds them (never above the clone: /raw/ serves
        # files below it)
        self.data_root = packages[self.bldg_dir]
        if len(candidates) > 1:
            print(f"Data package candidates: {', '.join(d.name for d in packages.values())}\n  → using "
                  f"{self.data_root.name}")
        # City metadata (4dcitygml.json): building ID type and display-language default
        meta = runtime.city_meta(self.root)
        self._id_rule = building_identity.rule_from_config(meta)
        self._crs = runtime.city(self.root).crs           # the files' CRS when they name none
        # Repo working language (4dcitygml.json "lang"): the language of repo-facing
        # generated text (the proposal's title and text). UI labels follow the user's language via tr().
        self._repo_lang = runtime.repo_lang(self.root)
        self.codelists_dir = self.data_root / "codelists"
        self._tile_cache: dict[str, dict] = {}
        self._tile_locks: dict[str, threading.Lock] = {}
        self._locks_guard = threading.Lock()
        self._codelists: dict | None = None

    # ---- File listing ----
    def tile_files(self) -> dict[str, Path]:
        return runtime.tile_files(self.bldg_dir, self._pack)

    def tile_path(self, code: str) -> Path:
        """The file of tile `code`; FileNotFoundError when the clone has no such tile."""
        path = self.tile_files().get(code)
        if path is None:
            raise FileNotFoundError(code)
        return path

    def _tile_bounds(self, code: str, path: Path) -> "list[float] | None":
        """The tile's frame: the dialect pack's frame of a tile it names (a mesh cell), else the
        file's own Envelope (a numeric file name elsewhere is not a mesh code)."""
        pack = self._pack
        if pack.tile_frame and pack.tile_name and re.fullmatch(pack.tile_name, path.name):
            return pack.tile_frame(code) or self._envelope_bounds(path)
        return self._envelope_bounds(path)

    def _envelope_bounds(self, path: Path) -> "list[float] | None":
        """Compute [south, west, north, east] from the gml:Envelope at the top of the file.

        For tile-frame display of international data without mesh codes
        (munich/newyork etc.). Projected coordinate systems are converted to
        WGS84 via crs_transformer.
        """
        try:
            with path.open("rb") as f:
                head = f.read(8192).decode("utf-8", "replace")
        except OSError:
            return None
        low = re.search(r"<gml:lowerCorner>([-\d.eE ]+)</gml:lowerCorner>", head)
        up = re.search(r"<gml:upperCorner>([-\d.eE ]+)</gml:upperCorner>", head)
        if not (low and up):
            return None
        try:
            lo = [float(x) for x in low.group(1).split()]
            hi = [float(x) for x in up.group(1).split()]
        except ValueError:
            return None
        if len(lo) < 2 or len(hi) < 2:
            return None
        m = re.search(r'srsName="([^"]*)"', head)
        tf = crs_transformer((m.group(1) if m else "") or (self._crs or ""))
        if tf is None:   # a CRS the tools do not know: no frame, never read as lat/lon
            return None
        s, w = tf(lo[0], lo[1])
        n, e = tf(hi[0], hi[1])
        return [round(min(s, n), 7), round(min(w, e), 7),
                round(max(s, n), 7), round(max(w, e), 7)]

    def map_config(self) -> dict:
        """The map the chooser opens on (city_map_config of this clone)."""
        return city_map_config(self.root)

    def tiles_json(self) -> list[dict]:
        return [
            {
                "code": code,
                "size": p.stat().st_size,
                "bounds": self._tile_bounds(code, p),
            }
            for code, p in self.tile_files().items()
        ]

    def resources_json(self) -> list[dict]:
        """Primary documents (specification/ and metadata/) linked from the evidence card."""
        out = []
        for sub in ("specification", "metadata"):
            d = self.data_root / sub
            if d.is_dir():
                out += [
                    {"name": p.name, "path": f"/raw/{sub}/{p.name}"}
                    for p in sorted(d.iterdir())
                    if p.is_file() and not p.name.startswith(".")
                ]
        return out

    # ---- Code lists ----
    def list_key(self, path: Path) -> str:
        """The page's key of a code list file: its path below <data_root>/codelists (edition folders
        included), else its own path."""
        try:
            return path.relative_to(self.codelists_dir.resolve()).as_posix()
        except ValueError:
            return path.as_posix()

    def codelists(self) -> dict:
        """The lists of <data_root>/codelists (the source list and the pack's default lists live there)."""
        if self._codelists is None:
            files = sorted(self.codelists_dir.resolve().rglob("*.xml")) if self.codelists_dir.is_dir() else []
            tables = {self.list_key(p): codelist_files.read(p) for p in files}
            self._codelists = {k: t for k, t in tables.items() if t is not None}
        return self._codelists

    # ---- Tile loading (parse + cache) ----
    @staticmethod
    def _stamp(path: Path) -> "tuple | None":
        try:
            st = path.stat()
        except OSError:
            return None
        return st.st_mtime_ns, st.st_size

    def _cached_tile(self, key: tuple) -> "dict | None":
        """A read of a tile (key: (what, code, ...)) while its file is as read: the hub's sync and the other editor
        change files without telling this one."""
        cached = self._tile_cache.get(key)
        if cached is None or cached["_stamp"] != self._stamp(self.root / cached["relpath"]):
            return None
        return cached

    def _read_once(self, key: tuple, read) -> dict:
        """`read(*key[1:])`, cached under `key` by the stamp of tile key[1]'s file; one read at a time per key (a second
        caller waits for the first one's result instead of reading again)."""
        cached = self._cached_tile(key)
        if cached is not None:
            return cached
        with self._locks_guard:
            lock = self._tile_locks.setdefault(key, threading.Lock())
        with lock:
            cached = self._cached_tile(key)
            if cached is None:
                path = self.tile_files().get(key[1])
                stamp = self._stamp(path) if path is not None else None   # before reading: a change meanwhile reads again
                cached = {**read(*key[1:]), "_stamp": stamp}
                self._tile_cache[key] = cached
            return cached

    def _forget(self, code: str) -> None:
        """Drop every read of tile `code` (its file was just written)."""
        for key in [k for k in self._tile_cache if k[1] == code]:
            self._tile_cache.pop(key, None)

    def building(self, code: str, gid: str) -> dict:
        """One building of a tile (geometry, attributes, and the code lists outside <data_root>/codelists its values
        name: "codelists"), parsed from its own bytes: no tile is read into a tree. KeyError: no such building."""
        return self._read_once(("building", code, gid), self._read_building)

    def footprints(self, code: str) -> dict:
        """The tile as the chooser draws it, from one streaming read of the file (no tree is kept)."""
        return self._read_once(("footprints", code), self._read_footprints)

    def textures(self, code: str) -> dict:
        """The tile's appearance index, from a byte scan: "targets": image -> the polygon ids it textures (the texture
        editor's shared-atlas check), and "spans": image -> (target ids, where each target element starts in the
        file, where each ends). No texture coordinates are kept: texmap reads those of the faces it is asked for."""
        return self._read_once(("textures", code), self._read_textures)

    def texmap(self, code: str, faces: list) -> dict:
        """Face id -> {img, uv[, holes]} of these faces, by the face's own rings (scripts/citygml_faces.py): only
        the target elements naming these faces are parsed, in file order (so texture_rings' precedence holds)."""
        t = self.textures(code)
        ids = {f["id"] for f in faces}
        chosen = sorted((start, end, img) for img, (pids, starts, ends) in t["spans"].items()
                        for pid, start, end in zip(pids, starts, ends) if pid in ids)
        if not chosen:
            return {}
        path = self.root / t["relpath"]
        _, ns, declared = self._head(path)
        frags = []
        with path.open("rb") as f:
            parts = [(f.seek(start), f.read(end - start))[1] for start, end, _img in chosen]
        for part in parts:
            own = _TARGET.match(part).group(1)[:-1].decode("utf-8")   # the target's prefix, declared as the appearance namespace where the root does not
            frags.append(b"<n" + (b"" if declared.get(own) == ns["app"] else f" xmlns{':' + own if own else ''}={quoteattr(ns['app'])}".encode("utf-8"))
                         + b">" + part + b"</n>")
        doc = safe_xml.fromstring(_wrapper(declared, b"".join(frags)))
        by_ring: dict = {}
        by_poly: dict = {}
        for (_start, _end, img), n in zip(chosen, doc):
            texture = ET.Element(f"{{{ns['app']}}}ParameterizedTexture")
            ET.SubElement(texture, f"{{{ns['app']}}}imageURI").text = img
            texture.extend(n)
            citygml_faces.texture_rings(texture, ns, by_ring, by_poly)
        return {f["id"]: tex for f in faces
                if (tex := citygml_faces.face_texture(f, by_ring, by_poly)) is not None}

    @staticmethod
    def _head(path: Path) -> tuple:
        """(root, ns, the root's namespace declarations) from the file's head, streamed up to its first member (a
        DOCTYPE is refused); the root holds its Envelope."""
        root, ns, depth, declared = None, NS, 0, {}
        for event, el in safe_xml.iterparse(path, events=("start-ns", "start", "end")):
            if event == "start-ns":
                if root is None:
                    declared.setdefault(*el)
            elif event == "end":
                depth -= 1
            else:
                depth += 1
                if root is None:
                    root, ns = el, ns_for_root(el)
                elif depth == 2 and el.tag != f"{{{ns['gml']}}}boundedBy":
                    break
        return root, ns, declared

    def _read_building(self, code: str, gid: str) -> dict:
        path = self.tile_path(code)
        raw = path.read_bytes()
        spans = building_spans(raw)
        if gid not in spans:
            raise KeyError(gid)
        root, ns, declared = self._head(path)
        if root is None:
            raise KeyError(gid)
        # Projected systems (UTM, state plane, etc.) are converted to WGS84 lat/lon
        tf = citygml_dialect.file_transformer(root, ns, self._crs or "")
        s, e = spans[gid]
        member = safe_xml.fromstring(_wrapper(declared, raw[s:e]))[0]
        bel = member.find(f"{{{ns['bldg']}}}Building")
        if bel is None or bel.get(f"{{{ns['gml']}}}id", "") != gid:
            raise KeyError(gid)
        outside: dict[str, dict] = {}   # the lists the values name that are not under <data_root>/codelists
        b = self._parse_building(bel, raw[s:e], ns, tf, path.parent, outside, {})
        return {**b, "relpath": self._rel(path), "codelists": outside}

    def _read_footprints(self, code: str) -> dict:
        """{code, relpath, bounds, buildings: [{gid, buildingID, footprint, center}] in file order}, the same values
        the building's own read gives (_parse_building), with each element dropped once it has ended."""
        path = self.tile_path(code)
        raw = path.read_bytes()
        spans = building_spans(raw)
        stack: list[str] = []
        root = None
        found = None   # in a building: source tag -> its first ring's posList text
        rings: list[tuple] = []   # (gid, posList text) of each building, in file order
        for event, el in safe_xml.iterparse(raw, events=("start", "end")):
            if event == "start":
                if root is None:
                    root, ns = el, ns_for_root(el)
                    member, building = f"{{{ns['core']}}}cityObjectMember", f"{{{ns['bldg']}}}Building"
                    ring, pos, bounded = (f"{{{ns['gml']}}}{t}" for t in ("LinearRing", "posList", "boundedBy"))
                    sources = [f"{{{ns['bldg']}}}{s}" for s in FOOTPRINT_SOURCES]
                stack.append(el.tag)
                if len(stack) == 3 and stack[1] == member and el.tag == building:
                    found = {}
                continue
            if found is not None:
                if el.tag == pos and stack[-2] == ring:
                    for s in sources:
                        if s not in found and s in stack[3:-2]:   # below the building, above the ring
                            found[s] = el.text
                elif len(stack) == 3:   # the building ends
                    gid = el.get(f"{{{ns['gml']}}}id", "")
                    if gid and gid in spans:
                        rings.append((gid, next((found[s] for s in sources if s in found), None)))
                    found = None
            stack.pop()
            if len(stack) == 1 and el.tag != bounded:
                root.remove(el)   # a member read: nothing of it is kept
            elif len(stack) > 1 and stack[1] != bounded:
                el.clear()
        tf = citygml_dialect.file_transformer(root, ns, self._crs or "")   # the root keeps only its Envelope
        buildings = []
        for gid, text in rings:
            coords = footprint(text, tf)
            s, e = spans[gid]
            buildings.append({"gid": gid, "buildingID": self.stable_id(raw[s:e], gid),
                              "footprint": coords, "center": footprint_center(coords)})
        return {"code": code, "relpath": self._rel(path), "bounds": self._tile_bounds(code, path), "buildings": buildings}

    def _read_textures(self, code: str) -> dict:
        path = self.tile_path(code)
        spans: dict = {}
        for img, targets in texture_spans(path.read_bytes()):
            pids, starts, ends = spans.setdefault(img, ([], array("q"), array("q")))
            for pid, start, end in targets:
                pids.append(pid)
                starts.append(start)
                ends.append(end)
        return {"relpath": self._rel(path), "spans": spans,
                "targets": {img: list(dict.fromkeys(pids)) for img, (pids, *_) in spans.items()}}

    def _parse_building(self, bel: ET.Element, span: bytes, ns: dict = NS,
                        tf=None, gml_dir: "Path | None" = None, outside: "dict | None" = None,
                        list_keys: "dict | None" = None) -> dict:
        gid = bel.get(f"{{{ns['gml']}}}id", "")

        # ---- Geometry (same extraction as extract_building_preview.py) ----
        height_el = bel.find(f"{{{ns['bldg']}}}measuredHeight")
        height = 0.0
        if height_el is not None and height_el.text:
            try:
                height = float(height_el.text)
            except ValueError:
                pass

        zs = getattr(tf, "z_scale", 1.0) if tf is not None else 1.0
        pos_el = next((el for source in FOOTPRINT_SOURCES if (el := bel.find(
            f".//{{{ns['bldg']}}}{source}//{{{ns['gml']}}}LinearRing/{{{ns['gml']}}}posList")) is not None), None)
        coords = footprint(pos_el.text if pos_el is not None else None, tf)

        base = 0.0
        lod1_pos = bel.find(
            f".//{{{ns['bldg']}}}lod1Solid//{{{ns['gml']}}}LinearRing/{{{ns['gml']}}}posList"
        )
        if lod1_pos is None:
            # LoD2-only data uses the ground surface elevation as the base
            lod1_pos = bel.find(
                f".//{{{ns['bldg']}}}GroundSurface//{{{ns['gml']}}}LinearRing/{{{ns['gml']}}}posList"
            )
        if lod1_pos is not None and lod1_pos.text:
            parts = lod1_pos.text.split()
            if len(parts) >= 3:
                base = float(parts[2]) * zs

        lod1top = None
        lod1 = bel.find(f".//{{{ns['bldg']}}}lod1Solid")
        if lod1 is not None:
            pls = lod1.findall(f".//{{{ns['gml']}}}posList")
            if pls and pls[-1].text:
                parts = pls[-1].text.split()
                if len(parts) >= 3:
                    lod1top = round(float(parts[2]) * zs, 3)

        # LOD2 faces (BuildingParts included; holes kept as holes): scripts/citygml_faces.py
        lod2 = citygml_faces.lod2_faces(bel, ns, tf, zs, gid) if tf is not None else []   # unknown CRS: no faces

        # ---- Attribute tree (enumerate non-geometry leaves) ----
        # Edit address = (tag localname, occurrence index of that tag within the span).
        # Occurrence order is matched against the regex match sequence on the original bytes (values verified too).
        tag_matches: dict[str, list] = {}
        tag_ptr: dict[str, int] = {}
        id_leaf = building_identity.identity_leaf(span, self._id_rule)

        def leaf_index(tag: str, value: str) -> int | None:
            if tag not in tag_matches:
                tag_matches[tag] = list(building_identity.leaf_pattern(tag).finditer(span))
                tag_ptr[tag] = 0
            want = _xml_escape(value)
            ms = tag_matches[tag]
            i = tag_ptr[tag]
            while i < len(ms):
                if ms[i].group(2) == want:
                    tag_ptr[tag] = i + 1
                    return i
                i += 1
            return None

        codelists = self.codelists()
        items: list[dict] = []
        # Source info (resolution rule of docs/provenance-rules.md: note > upper thematicSrcDesc > unknown)
        src_upper: list[str] = []
        src_specific: dict[str, str] = {}
        sources = self._pack.sources
        src_codelist = sources.codelist if sources else ""

        defaults = dict(self._pack.default_codelists)

        def codelist_of(el: ET.Element) -> "str | None":
            """The page's key of the code list of a value: the file its codeSpace names relative to the
            .gml file, as CI reads it (codelist_files.resolve); a value without codeSpace gets the pack's
            list for the element from <data_root>/codelists. None: no list, free input."""
            cs = el.get("codeSpace")
            if not cs:
                key = defaults.get(_local(el))
                return key if key in codelists else None
            if list_keys is not None and cs in list_keys:
                return list_keys[cs]
            path = codelist_files.resolve(cs, gml_dir) if gml_dir is not None else None
            key = self.list_key(path) if path else None
            if key is not None and key not in codelists:
                table = codelist_files.read(path)
                if table is None:
                    key = None
                elif outside is not None:
                    outside[key] = table
            if list_keys is not None:
                list_keys[cs] = key
            return key

        def leaf(el: ET.Element) -> dict:
            ln = _local(el)
            idx = leaf_index(ln, (el.text or ""))
            return {
                "tag": ln,
                "label": ui_label(ln),
                "value": (el.text or "").strip(),
                "index": idx,
                "codelist": codelist_of(el),
                "uom": el.get("uom"),
                "readonly": ln in READONLY_TAGS or ln in GEOMETRY_TAGS or idx is None or (ln, idx) == id_leaf,
                "qname": _qname(el, self._prefixes),
            }

        def collect_leaves(elem: ET.Element, out: list[dict]) -> None:
            for child in elem:
                ln = _local(child)
                if not ln or ln.startswith("lod") or ln == "boundedBy":
                    continue
                if len(child) > 0:
                    collect_leaves(child, out)
                else:
                    out.append(leaf(child))

        for top in bel:
            ln = _local(top)
            if not ln or ln.startswith("lod") or ln == "boundedBy":
                continue
            if sources and ln == "genericAttributeSet" and top.get("name") == sources.set_name:
                # Source-note set: not shown on cards; feeds the resolution rule.
                # Consume leaf indexes (keeps edit addresses of later same-tag leaves correct)
                for entry in top:
                    name = entry.get("name") or ""
                    for v in entry:
                        leaf_index(_local(v), (v.text or ""))
                        if _local(v) == "value" and not (sources.evidence_prefix and name.startswith(sources.evidence_prefix)):
                            src_specific[name] = (v.text or "").strip()
                continue
            if ln == "bldgDataQualityAttribute":
                for el in top.iter():
                    if _local(el) == "thematicSrcDesc":
                        code = (el.text or "").strip()
                        if code:
                            src_upper.append(code)
                        src_codelist = codelist_of(el) or src_codelist
            group = _GROUP_BY_TOPTAG.get(ln, "other")
            title = ""
            if ln in ("stringAttribute", "genericAttributeSet"):
                title = top.get("name") or ""
            elif ln == "bldgDisasterRiskAttribute" and len(top) > 0:
                child_ln = _local(top[0])
                title = tr(f"label.risk_{child_ln}",
                           _RISK_TITLES.get(child_ln, child_ln))
            elif ln == "address":
                title = tr("editor.addr_group")
            leaves: list[dict] = []
            if len(top) == 0:   # direct leaves (class / usage / creationDate etc.)
                leaves.append(leaf(top))
            else:
                collect_leaves(top, leaves)
            if group == "quality":
                for lf in leaves:
                    lf["readonly"] = True
            if leaves:
                items.append({"group": group, "title": title, "leaves": leaves})

        return {
            "gid": gid,
            "buildingID": self.stable_id(span, gid),   # the city's rule, as the send uses
            "footprint": coords,
            "center": footprint_center(coords),
            "height": height,
            "base": base,
            "lod1top": lod1top,
            "lod2": lod2,
            "items": items,
            # None when the city's data has no source code list: no source is asked or written
            "src": {
                "upper": src_upper,
                "specific": src_specific,
                "codelist": src_codelist,
            } if sources and codelists.get(src_codelist) else None,
        }

    @property
    def _not_sources(self) -> frozenset:
        return self._pack.sources.not_sources if self._pack.sources else frozenset()

    def _source_table(self, building: dict) -> dict:
        """The source code table of a building ({} when the city's data has none)."""
        src = building.get("src")
        return (self.codelists().get(str(src["codelist"])) or {}) if src else {}

    # ---- Response shaping ----
    def tile_json(self, code: str) -> dict:
        """A tile as the chooser draws it: its frame and its buildings' footprints."""
        t = self.footprints(code)
        return {k: t[k] for k in ("code", "bounds", "buildings")}

    def building_json(self, code: str, gid: str) -> dict:
        b = self.building(code, gid)
        return {
            "tile": code,
            "gid": gid,
            "buildingID": b["buildingID"],
            "coords": b["footprint"],
            "center": b["center"],
            "height": b["height"],
            "base": b["base"],
            "lod1top": b["lod1top"],
            "lod2": [citygml_faces.public_face(f) for f in b["lod2"]],
            "tex": self.texmap(code, b["lod2"]),
            "items": b["items"],             # the attribute editor's cards
            "src": b["src"],
            "codelists": b["codelists"],     # the lists outside <data_root>/codelists that its values name
        }

    # ---- Editing (byte-preserving leaf replacement + source-note insert/update) ----
    def _edited_bytes(
        self,
        code: str,
        gid: str,
        changes: list[dict],
        source_selections: list[dict] | None = None,
    ) -> "tuple[Path, bytes, list[str]]":
        """Assemble the post-edit byte stream in memory (the file is not written yet)."""
        path = self.tile_path(code)
        raw = path.read_bytes()
        spans = building_spans(raw)
        if gid not in spans:
            raise KeyError(gid)
        s, e = spans[gid]
        span = raw[s:e]

        # Apply leaf replacements first (note insertion can shift same-tag leaf order, so it is batched later)
        leaf_changes = [c for c in changes if c.get("kind") != "src"]
        src_changes = [c for c in changes if c.get("kind") == "src"]

        id_leaf = building_identity.identity_leaf(span, self._id_rule)
        for ch in leaf_changes:
            tag = str(ch["tag"])
            idx = int(ch["index"])
            old = str(ch["old"])
            new = str(ch["new"])
            if tag in READONLY_TAGS or tag in GEOMETRY_TAGS or (tag, idx) == id_leaf:
                raise ValueError(tr("editor.err_readonly", tag=tag))
            if new == old:
                continue
            matches = list(building_identity.leaf_pattern(tag).finditer(span))
            if idx >= len(matches):
                raise ValueError(tr(
                    "editor.err_leaf_not_found",
                    tag=tag, idx=idx,
                ))
            m = matches[idx]
            if m.group(2) != _xml_escape(old):
                raise ValueError(tr(
                    "editor.err_leaf_mismatch",
                    tag=tag, idx=idx, old=repr(old),
                ))
            span = span[: m.start(2)] + _xml_escape(new) + span[m.end(2) :]

        r28: list[str] = []
        for ch in src_changes:
            span = self._apply_src_change(
                raw, span, str(ch["qname"]), str(ch.get("old") or ""), str(ch["new"])
            )
            span, synced = self._sync_upper_src(span, str(ch["new"]))
            if synced:
                r28.append(str(ch["new"]))

        # Attributes with duplicate QNames cannot get a per-item note, but the selected
        # code is always reflected in the building-level source list. The item mapping itself remains in the proposal text.
        for selection in source_selections or []:
            code_value = str(selection.get("code") or "")
            if not code_value:
                continue
            span, synced = self._sync_upper_src(span, code_value)
            if synced:
                r28.append(code_value)

        new_raw = raw[:s] + span + raw[e:]
        # Self-check: the building span structure is not broken
        if set(building_spans(new_raw)) != set(spans):
            raise RuntimeError(tr(
                "editor.err_postedit_verify",
            ))
        return path, new_raw, r28

    def apply_edits(
        self,
        code: str,
        gid: str,
        changes: list[dict],
        source_selections: list[dict] | None = None,
    ) -> dict:
        path, new_raw, r28 = self._edited_bytes(
            code, gid, changes, source_selections
        )
        try:
            safe_xml.fromstring(new_raw)
        except ET.ParseError as exc:
            raise RuntimeError(tr(
                "editor.err_postedit_xml",
                exc=exc,
            ))
        path.write_bytes(new_raw)
        self._forget(code)  # its reads are read again next time
        return {
            "ok": True,
            "relpath": self._rel(path),
            "applied": len(changes),
            "r28": list(dict.fromkeys(r28)),
        }

    def stable_id(self, span: bytes, gid: str) -> str:
        """A building's ID under the city's rule: shown, checked and sent alike."""
        return building_identity.stable_id(span, gid, self._id_rule)

    def _other_data_changes(self, rel: str) -> list[str]:
        """Tracked files other than `rel` changed under any declared data folder (all
        declared folders, names read with -z, `rel` compared with forward slashes)."""
        folders = [d.relative_to(self.root).as_posix() for d in runtime.data_dirs(self.root)]
        if not folders:
            return []
        out = self._git("status", "--porcelain", "-z", "--untracked-files=no", "--", *folders).stdout
        target, others, entries = rel.replace("\\", "/"), [], iter(out.split("\0"))
        for entry in entries:
            if entry[:1] in ("R", "C"):
                next(entries, None)   # -z: a rename's source path follows as its own entry
            if entry and entry[3:] != target:
                others.append(entry[3:])
        return others

    def _pretest(self, body: dict) -> dict:
        """Run safe pre-submission checks that the distributed build alone can execute."""
        code = str(body.get("tile") or "")
        gid = str(body.get("gid") or "")
        changes = body.get("changes") or []
        reason = str(body.get("reason") or "").strip()
        checks: list[dict] = []

        def add(key: str, label: str, passed: bool, detail: str) -> None:
            checks.append({
                "key": key,
                "label": label,
                "status": "pass" if passed else "fail",
                "detail": detail,
            })

        add(
            "changes", tr("editor.check_changes_label"), bool(changes),
            tr("editor.check_changes_pass", n=len(changes))
            if changes else tr("editor.check_changes_fail"),
        )

        path = self.tile_files().get(code)
        if path is None:
            add("building", tr("editor.check_building_label"), False,
                tr("editor.check_building_missing"))
            return {"ok": True, "passed": False, "checks": checks}
        rel = self._rel(path)
        source_selections = [dict(s) for s in (body.get("sourceSelections") or [])]
        try:
            building = self.building(code, gid)
            source_table = self._source_table(building)
            validate_source_selections(changes, source_selections, source_table, self._not_sources)
            if not source_table:   # nothing to write the reason from: it is asked (R1; the reason is the record of this city's edits)
                add(
                    "reason", tr("editor.check_reason_label"),
                    pr_reason.filled(reason),
                    tr("editor.check_reason_pass", clone=self.root)
                    if pr_reason.filled(reason)
                    else tr("editor.check_reason_fail", clone=self.root),
                )
            checks.append({
                "key": "source",
                "label": tr("editor.th_source"),
                "status": "pass" if source_table else "na",
                "detail": tr(
                    "editor.check_source_pass",
                ) if source_table else tr(
                    "editor.check_source_none",
                ),
            })
            _path, new_raw, r28 = self._edited_bytes(
                code, gid, changes, source_selections
            )
            spans = building_spans(new_raw)
            building_id = gid
            if gid in spans:
                building_id = self.stable_id(new_raw[slice(*spans[gid])], gid)
            add("building", tr("editor.check_building_label"),
                gid in spans,
                tr("editor.check_building_pass",
                   id=building_id))
        except (KeyError, TypeError, ValueError, RuntimeError) as exc:
            if not any(item["key"] == "source" for item in checks):
                checks.append({
                    "key": "source",
                    "label": tr("editor.th_source"),
                    "status": "fail",
                    "detail": str(exc),
                })
            add("building", tr("editor.check_building_label"),
                False, str(exc))
            return {"ok": True, "passed": False, "checks": checks}

        others = self._other_data_changes(rel)
        add(
            "scope", tr("editor.check_scope_label"), not others,
            tr("editor.check_scope_pass")
            if not others
            else tr("editor.check_scope_fail"),
        )
        if r28:
            checks.append({
                "key": "source-sync",
                "label": tr("editor.check_srcsync_label"),
                "status": "pass",
                "detail": tr(
                    "editor.check_srcsync_pass",
                ),
            })
        else:
            checks.append({
                "key": "source-sync",
                "label": tr("editor.check_srcsync_label"),
                "status": "na",
                "detail": tr("editor.check_srcsync_na"),
            })
        passed = all(item["status"] in ("pass", "na") for item in checks)
        return {
            "ok": True,
            "passed": passed,
            "checks": checks,
            "buildingID": building_id,
            "note": tr(
                "editor.pretest_server_note",
            ),
        }

    def pretest(self, body: dict) -> dict:
        with git_sync.clone_lock(self.root):   # one lock with the other editor and the hub's sync
            return self._pretest(body)

    def _apply_src_change(self, raw: bytes, span: bytes, qname: str, old: str, new: str) -> bytes:
        """Replace the source-note value (the pack's set of notes), or insert one per convention if absent.

        - the set has the pack's fixed name, at most 1 per building (append to an existing one)
        - with no set, insert immediately after core:creationDate
        - Indentation and line endings are copied from surrounding lines (consistent with byte preservation)
        """
        if not re.fullmatch(r"[A-Za-z_][\w.-]*(:[\w.-]+)?", qname):
            raise ValueError(tr(
                "editor.err_src_qname",
                qname=repr(qname),
            ))
        eol = b"\r\n" if b"\r\n" in span else b"\n"
        qb = qname.encode("utf-8")
        newb = _xml_escape(new)
        set_name = self._pack.sources.set_name.encode("utf-8")
        m_set = re.search(b'<gen:genericAttributeSet name="' + re.escape(set_name) + rb'"[^>]*>.*?</gen:genericAttributeSet>',
                          span, re.S)
        entry_re = re.compile(
            rb'(<gen:stringAttribute name="' + re.escape(qb) + rb'">\s*<gen:value>)'
            rb"([^<]*)(</gen:value>)",
            re.S,
        )
        if m_set:
            m = entry_re.search(span, m_set.start(), m_set.end())
            if m:
                if m.group(2) != _xml_escape(old):
                    raise ValueError(tr(
                        "editor.err_src_mismatch",
                        qname=qname, old=repr(old),
                    ))
                return span[: m.start(2)] + newb + span[m.end(2) :]
            if old:
                raise ValueError(tr(
                    "editor.err_src_not_found",
                    qname=qname,
                ))
            # Insert the entry just before the existing set's closing tag (line start incl. indentation)
            set_indent = _line_indent(span, m_set.start())
            close_at = span.rfind(b"</gen:genericAttributeSet>", m_set.start(), m_set.end())
            ws_start = close_at
            while ws_start > 0 and span[ws_start - 1 : ws_start] in (b"\t", b" "):
                ws_start -= 1
            entry = (
                set_indent + b"\t<gen:stringAttribute name=\"" + qb + b"\">" + eol
                + set_indent + b"\t\t<gen:value>" + newb + b"</gen:value>" + eol
                + set_indent + b"\t</gen:stringAttribute>" + eol
            )
            return span[:ws_start] + entry + span[ws_start:]
        if old:
            raise ValueError(tr(
                "editor.err_src_not_found",
                qname=qname,
            ))
        anchor = _CREATION_RE.search(span)
        if anchor is None:
            raise ValueError(tr(
                "editor.err_src_no_creation",
            ))
        indent = _line_indent(span, anchor.start())
        xmlns = (   # the generics module of the file's own version (always 2.0)
            b""
            if b"xmlns:gen=" in raw[: raw.find(building_identity.member_markers(raw)[0])]
            else b' xmlns:gen="' + citygml_dialect.ns_for_bytes(raw)["gen"].encode("utf-8") + b'"'
        )
        block = (
            indent + b'<gen:genericAttributeSet name="' + set_name + b'"' + xmlns + b">" + eol
            + indent + b"\t<gen:stringAttribute name=\"" + qb + b"\">" + eol
            + indent + b"\t\t<gen:value>" + newb + b"</gen:value>" + eol
            + indent + b"\t</gen:stringAttribute>" + eol
            + indent + b"</gen:genericAttributeSet>"
        )
        return span[: anchor.end()] + eol + block + span[anchor.end() :]

    def _sync_upper_src(self, span: bytes, code: str) -> "tuple[bytes, bool]":
        """Append the note code to the upper thematicSrcDesc if missing (within the same proposal).

        Clones an existing thematicSrcDesc element (prefix, codeSpace) as the template.
        Does nothing for buildings lacking the container (DataQualityAttribute) itself.
        """
        ms = list(_THEMATIC_RE.finditer(span))
        if not ms:
            return span, False
        codeb = code.encode("utf-8")
        if any(m.group(3).strip() == codeb for m in ms):
            return span, False
        last = ms[-1]
        eol = b"\r\n" if b"\r\n" in span else b"\n"
        indent = _line_indent(span, last.start())
        new_el = (
            b"<" + last.group(1) + b"thematicSrcDesc" + last.group(2) + b">"
            + codeb
            + b"</" + last.group(1) + b"thematicSrcDesc>"
        )
        return span[: last.end()] + eol + indent + new_el + span[last.end() :], True

    # ---- git / send ----
    @property
    def login(self) -> "str | None":
        """The account this editor works as for this clone (accounts.login_for_clone), read
        fresh, except in a sending thread: one account for the fetch, the commit and the send."""
        pinned = getattr(_sending, "login", None)
        return pinned[0] if pinned else accounts.login_for_clone(self.root)

    @contextlib.contextmanager
    def _one_account(self):
        """A send reads the clone's account once, under the send lock: a rebind mid-send cannot
        split the commit's author and the account that sends it. The pin belongs to the sending
        thread alone, so a second request (the server answers each in its own thread) neither
        overwrites it nor clears it (B04)."""
        _sending.login = (accounts.login_for_clone(self.root),)
        try:
            yield
        finally:
            _sending.login = None

    def _git(self, *args: str, check: bool = True, **how) -> subprocess.CompletedProcess:
        r = runtime.git(self.root, *args, **how)   # local only: the fetch goes through git_sync, the send through the kit
        if check and r.returncode != 0:
            stderr = r.stderr if isinstance(r.stderr, str) else r.stderr.decode("utf-8", "replace")
            raise RuntimeError(tr("editor.err_git_failed", args=" ".join(args[:1]),
                                  stderr=self._scrub(stderr.strip())))
        return r

    def _fetch_upstream_main(self) -> "str | None":
        """Freshly fetched commit of the upstream city's main (None when offline).

        Runs right before a submission, so it is allowed to take as long as the
        transfer needs; only a stalled transfer is cut (git_sync's low-speed abort)."""
        return git_sync.fetch_main(self.root, runtime.upstream_url(self.root), accounts.store_for(self.login), log=print)

    def _fresh_base(self, rel: str) -> "str | None":
        """Commit to cut the edit branch from: the upstream city's main as fetched just now.

        The city asks of a proposal's base only that it is a commit of its main and that
        `.github` is unchanged since (kit/issue_stage/issue_receiving.py), so the fetch is
        not there to keep the base from going stale: it shows whether upstream changed the
        target file itself. None (offline etc.) falls back to branching from the local HEAD.
        When upstream moved the target file itself, the browser edit was made
        against old bytes: sync main so a page reload serves the latest data,
        and ask the user to redo the edit.
        """
        base = self._fetch_upstream_main()
        if base is None:
            return None
        diff = self._git("diff", "--name-only", "HEAD", base, "--", rel, check=False)
        if diff.stdout.strip():
            sync_upstream_main(self.root)
            self._tile_cache.clear()
            raise ValueError(tr(
                "editor.err_upstream_advanced",
            ))
        return base

    def _plumb(self, *args: str, env: "dict | None" = None, text: "str | None" = None) -> str:
        """One git plumbing command in the clone (stdout, stripped); RuntimeError with the same sentence as _git
        when it fails. `env`: variables added for this one command (a temporary index). `text` reaches git as UTF-8
        bytes exactly as given, and git's answer is read as UTF-8: in bytes, so neither depends on the computer's
        encoding or line ends."""
        r = self._git(*args, binary=True, input=None if text is None else text.encode("utf-8"), env=env)
        return r.stdout.decode("utf-8", "replace").strip()

    def _rel(self, path: Path) -> str:
        """The repository path of `path`, as git names it (forward slashes on every system: `<commit>:<path>` takes no other)."""
        return path.relative_to(self.root).as_posix()

    def _scrub(self, text: str) -> str:
        """An error text for the page without the clone's path and the home folder (they carry the OS user name)."""
        for root in sorted({str(self.root), str(self.root.resolve())}, key=len, reverse=True):
            text = text.replace(root, "<clone>")
        return runtime.public_message(RuntimeError(text))

    def _write_commit(self, base: str, branch: str, paths: "list[str]", message: str) -> str:
        """The proposal's commit, built without touching the person's index, working tree or branch: a temporary index
        read from `base`, the edit's paths taken from the working tree into it, a tree written from it, a commit on
        `base` and, to keep it in the clone, the copy's ref (COPY_REF) pointing at it (`update-ref` refuses a name that
        exists). No branch is made: a branch is the order to send, made once the checks passed. Nothing needs rolling back.
        The commit's author and committer are the sending account's name and noreply address, given to this one
        `commit-tree` (accounts.commit_identity); no configuration is written or read for them."""
        who = accounts.commit_identity(self.login)
        identity = {"GIT_AUTHOR_NAME": who["name"], "GIT_AUTHOR_EMAIL": who["email"],
                    "GIT_COMMITTER_NAME": who["name"], "GIT_COMMITTER_EMAIL": who["email"]}
        tmp = Path(tempfile.mkdtemp(prefix="citygml-index-"))
        try:
            env = {"GIT_INDEX_FILE": str(tmp / "index")}
            self._plumb("read-tree", base, env=env)
            self._plumb("update-index", "--add", "--remove", "--", *paths, env=env)
            tree = self._plumb("write-tree", env=env)
            if tree == self._plumb("rev-parse", base + "^{tree}"):
                raise ValueError(tr("editor.err_nothing_changed"))
            lines = [ln.rstrip() for ln in message.strip().splitlines()]
            clean = "\n".join(ln for i, ln in enumerate(lines) if ln or (lines[i - 1] if i else "")) + "\n"   # as `git commit -m` leaves it
            commit = self._plumb("commit-tree", tree, "-p", base, text=clean, env=identity)
            self._plumb("update-ref", COPY_REF + branch, commit, "")
            return commit
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    # ---- the way back: what a send wrote, and nothing else ----
    def _scope(self, rel: str) -> "list[str]":
        """The places a send may write: the declared data folders and the tile's own folder."""
        return sorted({*(d.relative_to(self.root).as_posix() for d in runtime.data_dirs(self.root)), Path(rel).parent.as_posix()})

    def _untracked(self, scope: "list[str]") -> "set[str]":
        return {p for p in self._git("ls-files", "--others", "--exclude-standard", "-z", "--", *scope).stdout.split("\0") if p}

    def _journal(self) -> Path:
        return Path(self._plumb("rev-parse", "--absolute-git-dir")) / "citygml-send.json"

    def _put_back(self, rel: str, before: "set[str]") -> None:
        """Return the data folders to what they were before the edit was written: tracked files that differ from the index
        come back from it (the tile and every other tracked file there were clean when the send began), files that were not
        there before are removed (and a folder the edit made, when empty). Not hidden: a failure here raises."""
        scope = self._scope(rel)
        changed = [p for p in self._git("diff", "--name-only", "-z", "--", *scope).stdout.split("\0") if p]
        if changed:
            self._git("checkout", "--", *changed)
        tile_dir = (self.root / rel).parent
        for name in sorted(self._untracked(scope) - before):
            path = self.root / name
            path.unlink(missing_ok=True)
            if path.parent != tile_dir and path.parent.is_dir() and not any(path.parent.iterdir()):
                path.parent.rmdir()   # a folder the edit created (new texturing's appearance folder)
        self._tile_cache.clear()
        self._journal().unlink(missing_ok=True)   # the way back is done: nothing is left to recover

    def _recover(self) -> None:
        """A send killed after it wrote the edit (the journal it kept is still there) left the data folders dirty: put them
        back to what they were when it began, before this send looks at them."""
        journal = self._journal()
        if not journal.is_file():
            return
        try:
            kept = json.loads(journal.read_text(encoding="utf-8"))
            rel, before = str(kept["rel"]), {str(p) for p in kept["untracked"]}
        except (OSError, ValueError, KeyError, TypeError):
            journal.unlink(missing_ok=True)   # nothing says what was there: the checks that follow judge the folders as they are
            return
        print(f"A send that did not finish left changes in {rel} and its folder; they are put back before this send.")
        self._put_back(rel, before)

    def submission_info(self) -> dict:
        """What a send would do, for the confirmation shown before it.

        Everything here is read from the clone and the account store; nothing is
        guessed from the computer's global Git configuration."""
        login = self.login
        return {
            "ok": True,
            "account": login,
            "identity": accounts.commit_identity(login),
            "upstream": runtime.upstream_nwo(self.root),
            "blocked": runtime.min_hub_refusal(self.root) or runtime.not_moved(self.root) or self._send_blocked(login),
            "policy": self.policy(),   # what the person agrees to by sending: the city's own text, and the version the send records
        }

    def policy(self) -> "dict | None":
        """The city's data contribution policy as the send reads it (rights_version): its version and its text; None when it names no version."""
        try:
            version = self.rights_version()
            return {"version": version, "text": (self.root / building_identity.POLICY_PATH).read_text(encoding="utf-8")}
        except (RuntimeError, OSError, ValueError):
            return None

    def rights_version(self, rev: "str | None" = None) -> str:
        """The version of the rights text a send records: the date the city's data contribution policy
        names (`version: <date>`, the one owner), in the policy of `rev` (the commit a proposal is built
        on) or of the working tree. RuntimeError, one sentence, when the policy names none: an agreement
        to a text without a version cannot be recorded."""
        if rev:
            shown = self._git("show", f"{rev}:{building_identity.POLICY_PATH}", check=False)
            text = shown.stdout if shown.returncode == 0 else ""
        else:
            try:
                text = (self.root / building_identity.POLICY_PATH).read_text(encoding="utf-8")
            except (OSError, ValueError):
                text = ""
        version = building_identity.policy_version(text)
        if not version:
            raise RuntimeError(tr("editor.err_no_policy_version", path=building_identity.POLICY_PATH))
        return version

    def _send_blocked(self, login: "str | None") -> str:
        """Why nothing can be sent yet ("" when a send can go): the one rule the confirmation shows
        and the send itself checks under its lock: a send never goes without an account. The commit
        carries that account's name and noreply address (_write_commit), so it is the sender's whatever
        the clone's or the computer's git configuration says. The city it goes to is the clone's own,
        checked before; where the clone was cloned from plays no part."""
        if not login:
            return tr("editor.confirm_blocked")
        try:
            self.rights_version()
        except RuntimeError as exc:
            return str(exc)
        return ""

    def _identity_problem(self, commit: str, login: str, user_id) -> "str | None":
        """Why the commit may not travel in the public bundle, None when it may: author and committer must be the account's
        noreply address (the gate's rule, kit/issue_stage/issue_publishable.py) and the commit must carry no signature."""
        head = self._plumb("cat-file", "commit", commit).split("\n\n", 1)[0]
        expected = accounts.noreply_email(login, user_id).lower()
        for line in head.splitlines():
            key, _, rest = line.partition(" ")
            if key in ("gpgsig", "gpgsig-sha256"):
                return tr("editor.err_commit_signature")
            if key in ("author", "committer"):
                found = re.search(r"<([^>]*)>", rest)
                if not found or found.group(1).lower() != expected:
                    return tr("editor.err_commit_email")
        return None

    def send_preview(self, body: dict) -> dict:
        """Dry-run of the proposal's reason for the send dialog.

        Rendered by the same reason_text() as the proposal's reason (repo
        language), so the preview cannot drift from the real text. Lenient by
        design: changes without a selected source are skipped here; send
        still enforces full validation before anything is sent."""
        code = str(body.get("tile") or "")
        gid = str(body.get("gid") or "")
        changes = [c for c in (body.get("changes") or []) if isinstance(c, dict)]
        selections = [s for s in (body.get("sourceSelections") or [])
                      if isinstance(s, dict)]
        rlang = self._repo_lang
        source_table: dict = {}
        try:
            building = self.building(code, gid)
            source_table = self._source_table(building)
        except Exception:
            pass  # preview only: missing context degrades to code-only source names
        by_key = {str(s.get("key") or ""): str(s.get("code") or "").strip()
                  for s in selections}
        leaf_changes: list[dict] = []
        selected_sources: dict[str, dict[str, str]] = {}
        for c in changes:
            if c.get("kind") == "src":
                continue
            try:
                key = _change_key(c)
            except (KeyError, TypeError, ValueError):
                continue
            source_code = by_key.get(key)
            if not source_code:
                continue
            leaf_changes.append(c)
            selected_sources[key] = {
                "code": source_code,
                "label": str(source_table.get(source_code) or source_code),
            }
        summary = reason_text(leaf_changes, selected_sources, [c for c in changes if c.get("kind") == "src"],
                              str(body.get("reason") or ""), rlang)
        # City display name in the UI language, for the "written in <lang>" note
        city = ""
        try:
            meta = runtime.city_meta(self.root)
            names = meta.get("name") or {}
            ui = runtime.ui_lang()
            if isinstance(names, dict):
                city = str(names.get(ui) or names.get("en") or meta.get("id") or "")
            else:
                city = str(names or meta.get("id") or "")
        except Exception:
            pass
        return {"ok": True, "summary": summary, "repoLang": rlang, "city": city}

    def judge(self, base: str, commit: str, title: str, text: str) -> list:
        """The rows the city's analysis judges from the commit alone, on the commit before it is sent
        (scripts/judge_change.py, in a worktree of its own beside the clone)."""
        return judge_change.judge_commit(self.root, commit, base, title, text, as_proposal=True)

    def kit_send(self, request: dict, token: str, say) -> None:
        """The kit's send (interface A), the one place an editor reaches GitHub: tests hand in the
        kit's in-memory GitHub and a wait that does not sleep. It keeps the pauses GitHub asks for, up to the
        client's limit for one action (GitHubBusy), as the hub does."""
        propose.run(request, GitHub(token, longest=LONGEST_WAIT), say)

    def send_proposal(self, kind: str, code: str, gid: str, rel: str, apply, body: "dict | None" = None) -> dict:
        """The one way both editors send a proposal. Under the send lock: a base fetched just now, no other
        change in the data folders, `apply()` validates and writes the edit and returns an Edit; a branch named by
        `kind`; a path-limited commit with the Building and Rights-Text trailers; the copy of the send (the
        editor's input, kept beside the settings and never deleted); back on the branch the clone was on. Any
        failure from `apply()` on returns the clone to where it was (R1). Then, outside the lock, the city's checks
        judge the commit (a failing row stops the send, with a SendError naming the copy, so the page keeps the work).
        So does what the kit would refuse without asking GitHub (too large), said here in the page's own sentence.
        Only then the commit gets its branch under refs/heads/, which is the order to send it; the hub's sender is woken
        (`ordered`) and the request returns at once: the proposal is sent in the background (`send_order`).
        Every such branch is an order and nothing else on this computer says how a send stands: it stays until the
        proposal is on GitHub and while a send breaks (the same send is repeated from the copy and the branch alone).
        A commit that was stopped never has one: its copy's ref (COPY_REF) alone keeps it, for the page to open on.
        `body` is the page's input, kept in the copy without the images."""
        runtime.require_min_hub(self.root)
        city = runtime.github_nwo(runtime.city_of(self.root))
        if not city:   # a clone that names no city sends nowhere
            raise RuntimeError(tr("editor.no_city"))
        not_moved = runtime.not_moved(self.root)   # before anything is fetched or written (B1)
        if not_moved:
            raise RuntimeError(not_moved)
        body = dict(body or {})
        body.pop("images", None)
        with git_sync.clone_lock(self.root), self._one_account():   # one lock with the other editor and the hub's sync
            self._recover()   # a send that was killed after it wrote the edit: put right before this one looks at the folders
            # The edit branch is cut from the upstream main as fetched just now. The city asks of a base only that it is
            # on its main with .github unchanged since; the fetch tells whether the tile itself changed upstream.
            fresh = self._fresh_base(rel)
            # Working-tree check: no tracked file in the data folders changed other than the target
            # (the commit takes only its own paths, so other and untracked changes are tolerated)
            others = self._other_data_changes(rel)
            if others:
                raise RuntimeError(tr(
                    "editor.err_data_dirty",
                    list="\n".join(others[:10]),
                ))
            # The tile itself holds nothing of the person's: a send never destroys what it did not write (F1)
            if self._git("status", "--porcelain", "-z", "--untracked-files=no", "--", rel).stdout.strip("\0"):
                raise RuntimeError(tr("editor.err_tile_dirty", path=rel))
            # The confirmation's rule, under the lock with the pinned account, before the edit is
            # written: an account, whose name and noreply address the commit is given.
            blocked = self._send_blocked(self.login)
            if blocked:
                raise RuntimeError(blocked)
            rights = self.rights_version(fresh)   # the policy of the commit the proposal is built on
            shown = str(body.pop("policyVersion", "") or "")   # what the dialog showed: the person agreed to that text
            if shown and shown != rights:
                raise RuntimeError(tr("editor.err_policy_changed",
                                      now=rights, shown=shown))

            # What was there before the edit is written: the way back is exactly this (`_put_back`), kept in a journal
            # beside the clone's git files so that a kill cannot leave it unknown
            scope = self._scope(rel)
            before = self._untracked(scope)
            self._journal().write_text(json.dumps({"rel": rel, "untracked": sorted(before)}), encoding="utf-8")
            edit = None
            try:   # from the edit on: whatever raises (a kill apart) leaves the folders as they were; the commit touches neither the index, the tree nor the branch
                edit = apply()

                # The stable building ID, from the written file (same rule as suggest_commit.py)
                raw = (self.root / rel).read_bytes()
                spans = building_spans(raw)
                building_id = gid
                if gid in spans:
                    s, e = spans[gid]
                    building_id = self.stable_id(raw[s:e], gid)
                safe_bid = re.sub(r"[^A-Za-z0-9._-]", "-", building_id)
                stamp = f"{BRANCH_PREFIX[kind]}{safe_bid}-{datetime.now():%Y%m%d-%H%M%S}"
                branch, n = stamp, 1
                while self._plumb("for-each-ref", f"refs/heads/{branch}", COPY_REF + branch):   # two for one building in one second (as runtime._set_aside names them)
                    n += 1
                    branch = f"{stamp}-{n}"
                message, title, text, reason = edit.describe(building_id, rights)
                paths = [rel] + list(edit.added) + list(edit.removed)
                base = fresh or self._plumb("rev-parse", "HEAD")
                commit = self._write_commit(base, branch, paths, message)
                problem = self._identity_problem(commit, self.login, (accounts.load_account(self.login) or {}).get("id"))
                if problem:
                    self._plumb("update-ref", "-d", COPY_REF + branch, commit)   # nothing that would publish an address stays
                    raise RuntimeError(problem)
                try:   # the copy, right after the commit and before the local checks: what a later "open again" starts from, and the words of the send
                    copy = copies.update(city, commit, version=1, kind=kind, time=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                         login=self.login, tile=code, building=gid, base=base,
                                         title=title, text=text, reason=reason, input=body, images=list(edit.added), removed=list(edit.removed),
                                         replaced=[{"orig": r.get("orig"), "new": r.get("new")} for r in edit.extra.get("replaced") or [] if isinstance(r, dict)])
                except OSError as exc:
                    self._plumb("update-ref", "-d", COPY_REF + branch, commit)   # no copy, no commit left behind
                    raise RuntimeError(tr("editor.err_copy_not_kept", error=f"{type(exc).__name__}: {runtime.public_message(exc)}")) from exc
            finally:
                self._put_back(rel, before)   # on success too: the edit is the branch's commit now, not the tree's

        # The city's checks judge the commit before anything is sent, as they will on the pull
        # request (#106): a row that would fail there stops the send, and the clone is as after any
        # send that did not go; a row's note is shown with the result.
        try:
            rows = self.judge(base, commit, title, handover_issue.laid_out(handover_issue.words(title, text, reason)))
        except Exception as exc:  # noqa: BLE001 - not judged, not sent
            rows, failed = [], tr("editor.checks_not_run", error=f"{type(exc).__name__}: {exc}")
        else:
            failed = (judge_change.explain(tr("editor.checks_not_sent"), judge_change.blocking(rows),
                                           row_label) if judge_change.blocking(rows) else "")
        if not failed:   # what the kit refuses before it asks GitHub anything is said here, not by a send in the background
            try:
                refused = propose.refusal(self._proposal(copy, branch), COPY_REF + branch) or {"message": ""}     # packed from the copy's ref, there is no branch yet (its longer name: a few bytes larger, never smaller)
            except GitFault as exc:      # git did not work: whether the kit would refuse is not known, and no order is made on a guess
                refused = {"message": tr("editor.checks_not_run", error=f"{type(exc).__name__}: {exc}")}
            if refused.get("size"):
                say = {"size": -(-refused["size"] // 1000), "limit": refused["limit"] // 1000}
                failed = tr("editor.err_too_large", **say) if edit.can_shrink else tr("editor.err_too_large_replacement", **say)
            else:
                failed = refused["message"]
        if failed:   # no order was made; the copy stays, and the page opens on it again
            raise SendError(failed, commit)
        with git_sync.clone_lock(self.root):
            # One order for one tile and building, that of the edit made last: an older one, sent after it, would close its proposal as replaced.
            # Which was made last is the copies' own order: each copy is added under this lock right after its commit, so no two share a
            # place (two times could). An edit whose checks ended after a later edit's makes no order: it answers as an order the later one ended.
            place = {made: at for at, made in enumerate(copies.read(city))}
            same = [o for o in self.orders() if _about(o["copy"]) == (code, gid)]
            if not any(place.get(o["commit"], -1) > place.get(commit, len(place)) for o in same):
                for older in same:
                    self._no_order(older["branch"], older["commit"])
                self._plumb("update-ref", f"refs/heads/{branch}", commit, "")   # the order: from here on the hub's sender sends it
        self.ordered()
        result: dict = {"ok": True, "branch": branch, "commit": commit, "buildingID": building_id, **edit.extra}
        if judge_change.noted(rows):
            result["checks"] = judge_change.explain(tr("editor.checks_notes"), judge_change.noted(rows), row_label)
        return result

    def _proposal(self, copy: dict, branch: str) -> dict:
        """The proposal of interface A for a copy: its words and its base as the copy holds them, the clone and the branch as
        the ref says them (the ref lives in this clone, and its name is the branch)."""
        return handover_app.check("proposal", {**copy, "clone": str(self.root), "branch": branch})

    def ordered(self) -> None:
        """An order to send was made: the hub puts its sender's `wake` here. An editor without a hub wakes nobody; the
        order waits as a branch."""

    def orders(self) -> list:
        """The orders to send that this clone holds for its account, oldest first: {"commit", "branch", "copy"}.
        An order is a branch an editor made for a proposal (BRANCH_PREFIX) under refs/heads/ that points at the commit of
        a copy this account made, a copy that holds the proposal's words (WORDS): a branch whose copy lacks them was made by
        a hub of before for a send of its own and orders nothing. Read from the refs and the copies each time; nothing is stored about them."""
        kept, login, found = copies.read(runtime.github_nwo(runtime.city_of(self.root))), self.login, []
        refs = self._plumb("for-each-ref", "--sort=committerdate", "--format=%(objectname) %(refname:lstrip=2)",
                           *(f"refs/heads/{prefix}" for prefix in BRANCH_PREFIX.values()))
        for commit, branch in (line.split(" ", 1) for line in refs.splitlines()):
            copy = kept.get(commit)
            if copy and copy.get("login") == login and all(isinstance(copy.get(word), str) for word in WORDS):      # the ref says the clone and the branch; the account alone can differ
                found.append({"commit": commit, "branch": branch, "copy": copy})
        return found

    def send_order(self, order: dict) -> bool:
        """Repeat the send of one order (`orders`) through the kit, as the account its copy names. True: the order is none
        any more and its branch has left refs/heads/ (the proposal is on GitHub, whether this send put it there or an earlier
        one had). False: it broke somewhere, the proposal is not there yet and the order stays. What the kit refuses was
        said in the editor's request; should the kit refuse an order all the same, a line is printed and the order is none.
        An order that is none any more when its turn comes, or that a newer order of this clone about the same tile and
        building follows (the editor ends such an order when it makes the newer one; here once more), is not sent."""
        commit, branch, copy = order["commit"], order["branch"], order["copy"]
        with self._one_account():
            if self.login != copy.get("login"):      # the account changed since the orders were read: not this account's to send
                return False
            token = accounts.token_for(self.login)
        same = [o["commit"] for o in self.orders() if o["commit"] == commit or (all(_about(copy)) and _about(o["copy"]) == _about(copy))]
        if commit not in same:
            return True
        if same[-1] != commit:
            with git_sync.clone_lock(self.root):
                self._no_order(branch, commit)
            return True
        replies: list = []
        # the same send is repeated from the copy and its branch alone
        self.kit_send({"op": "send", "id": branch, "repository": runtime.github_nwo(runtime.city_of(self.root)),
                       "proposal": self._proposal(copy, branch)}, token, replies.append)
        last = replies[-1]
        if last["kind"] != "sent" and last["code"] == handover_app.GITHUB:
            return False
        with git_sync.clone_lock(self.root):
            if self._plumb("for-each-ref", "--format=%(objectname)", f"refs/heads/{branch}") != commit:
                return True      # the editor ended this order during the send (a newer one about the same tile and building): nothing is left to end
            if last["kind"] != "sent":
                print(f"  a proposal was not sent: the kit refuses it ({self._scrub(last['message'])})")
            self._no_order(branch, commit)
        return True

    def _no_order(self, branch: str, commit: str) -> None:
        """An order is none any more (under the clone's lock): the copy's ref keeps the commit, for the copy to open again."""
        self._plumb("update-ref", COPY_REF + branch, commit)
        self._plumb("update-ref", "-d", f"refs/heads/{branch}", commit)

    def _check_words(self, fields: "list[tuple[str | None, str]]") -> None:
        """The words the proposer typed (`fields`: label, text) before they are written into the commit message: the
        kit's gate refuses a message that closes an issue or names an account, so the editor asks the kit's own two
        functions and names the field, at once, before anything is written."""
        for label, text in fields:
            label = label if label is not None else tr("editor.field_reason")   # None: the reason
            if handover_pull_request.closes_an_issue(text):
                raise ValueError(tr("editor.err_words_closes", field=label))
            if handover_pull_request.mentions(text):
                raise ValueError(tr("editor.err_words_mention", field=label))

    def send(self, kind: Kind, body: dict) -> dict:
        """A proposal from either editor's page: what its editor makes of the input (`kind.prepare`), the words the
        proposer typed checked, then the one send of its tile."""
        fields, apply = kind.prepare(self, body)
        self._check_words(fields)
        path = self.tile_path(body["tile"])
        return self.send_proposal(kind.name, body["tile"], body["gid"], self._rel(path), apply, body)

    def reopen(self, kind: Kind, commit: str) -> dict:
        """What the page of `kind`'s editor needs to open on a copy of a send (nothing is written, not to the clone either)."""
        return kind.reopen(self, copies.kept(self.root, commit, kind.name), commit)


def _attribute_reopen(repo: Repo, copy: dict, commit: str) -> dict:
    """The attribute editor's page opens on a copy (Kind.reopen) with the copy's
    building, the proposer's notes, and each change and source of it that still fits today's data. A value
    that no longer matches (the data now says something else, or the value is gone) is left out and named in
    `left`, never put back silently."""
    body = copy.get("input") or {}
    try:
        building = repo.building(str(copy["tile"]), str(copy["building"]))
    except (KeyError, FileNotFoundError) as exc:
        raise copies.NoCopy(tr("common.err_copy_building")) from exc
    today = {f"{lf['tag']}#{lf['index']}": lf for item in building["items"] for lf in item["leaves"]
             if lf.get("index") is not None and not lf.get("readonly")}
    notes = (building.get("src") or {}).get("specific") or {}
    keep, left, owned = [], [], []
    for change in body.get("changes") or []:
        if not isinstance(change, dict):
            continue
        if change.get("kind") == "src":
            owned.append(change)   # a source's note follows the change that chose it; one chosen alone is judged below
            continue
        try:
            now = today[_change_key(change)]["value"]
        except (KeyError, ValueError):
            now = None
        if now is not None and now == str(change.get("old") or ""):
            keep.append(change)
        else:
            left.append({"label": str(change.get("label") or change.get("tag") or ""), "old": str(change.get("old") or ""),
                         "new": str(change.get("new") or ""), "now": now})
    kept_keys = {_change_key(c) for c in keep}
    for change in owned:
        alone = not change.get("ownerKey")
        if alone and str(notes.get(str(change.get("qname")) or "") or "") == str(change.get("old") or ""):
            keep.append(change)
        elif alone:
            left.append({"label": str(change.get("label") or ""), "old": str(change.get("old") or ""),
                         "new": str(change.get("new") or ""), "now": str(notes.get(str(change.get("qname")) or "") or "")})
        elif change["ownerKey"] in kept_keys and str(notes.get(str(change.get("qname")) or "") or "") == str(change.get("old") or ""):
            keep.append(change)    # its source is chosen again with the change; where the note changed meanwhile the send writes it anew
    return {"ok": True, "tile": copy["tile"], "building": copy["building"], "reason": str(body.get("reason") or ""),
            "changes": keep, "left": left,
            "sourceSelections": [s for s in body.get("sourceSelections") or [] if isinstance(s, dict) and s.get("key") in kept_keys]}


def _attribute_send(repo: Repo, body: dict) -> tuple:
    """The attribute editor's proposal (Kind.prepare): its changes, their sources and the reason, written by apply()."""
    code = body["tile"]
    gid = body["gid"]
    changes = [dict(c) for c in (body.get("changes") or [])]
    source_selections = [dict(s) for s in (body.get("sourceSelections") or [])]
    reason = (body.get("reason") or "").strip()
    if not changes:
        raise ValueError(tr("editor.err_no_changes"))

    def apply() -> Edit:
        # inside the send lock, on the freshly fetched base: validate, then write the edit
        pretest = repo._pretest(body)
        if not pretest.get("passed"):
            failed = [
                item.get("detail") or item.get("label")
                or tr("editor.check_needed")
                for item in pretest.get("checks", [])
                if item.get("status") == "fail"
            ]
            raise ValueError(tr(
                "editor.err_pretest_not_passed",
                list=tr("editor.fail_sep").join(failed),
            ))

        # Value changes require an explicitly selected source. Validate here too,
        # using real data leaves and the code table, not relying on the browser alone.
        building = repo.building(code, gid)
        selected_sources = validate_source_selections(
            changes, source_selections, repo._source_table(building), repo._not_sources
        )
        leaf_lookup: dict[str, dict] = {}
        qname_counts: dict[str, int] = {}
        for item in building["items"]:
            for leaf in item["leaves"]:
                if leaf.get("index") is not None:
                    leaf_lookup[f"{leaf['tag']}#{leaf['index']}"] = leaf
                qname = str(leaf.get("qname") or "")
                if qname:
                    qname_counts[qname] = qname_counts.get(qname, 0) + 1

        leaf_changes = [c for c in changes if c.get("kind") != "src"]
        normalized_selections: list[dict] = []
        existing_src_changes = {
            str(c.get("qname") or ""): c
            for c in changes if c.get("kind") == "src"
        }
        for change in leaf_changes:
            key = _change_key(change)
            leaf = leaf_lookup.get(key)
            if leaf is None or leaf.get("readonly"):
                raise ValueError(tr(
                    "editor.err_not_editable",
                    label=change.get("label") or change.get("tag")
                    or tr("editor.attr_fallback"),
                ))
            # Display name and edit address are fixed from the current building, never trusting user input.
            change.update(
                key=key,
                tag=leaf["tag"],
                index=leaf["index"],
                label=leaf["label"],
            )
            source = selected_sources.get(key)
            if source is None:
                continue   # the city records no sources
            qname = str(leaf.get("qname") or "")
            normalized_selections.append(
                {"key": key, "code": source["code"], "qname": qname}
            )

            # For uniquely addressable attributes, the server also fills in the gen "出典" note.
            # With duplicate names, apply_edits reflects it in the upper source list, and the mapping stays in the proposal text.
            if qname and qname_counts.get(qname) == 1:
                original = str(building["src"]["specific"].get(qname) or "")
                present = existing_src_changes.get(qname)
                if present and str(present.get("new") or "") != source["code"]:
                    raise ValueError(tr(
                        "editor.err_source_conflict",
                        label=leaf["label"],
                    ))
                if original != source["code"] and present is None:
                    generated = {
                        "kind": "src",
                        "qname": qname,
                        "old": original,
                        "new": source["code"],
                        # English on purpose: this label surfaces in the commit body (history contract)
                        "label": f"Source ({label_in('en', leaf['tag'], leaf['label'])})",
                    }
                    changes.append(generated)
                    existing_src_changes[qname] = generated

        # Apply the changes (preserving original bytes)
        applied = repo.apply_edits(code, gid, changes, normalized_selections)

        def describe(building_id: str, rights: str) -> "tuple[str, str, str, str]":
            # Commit message: Update attributes (<attr name>): <new>, a line "- <attr name>: <new>" for each
            # change when there are several, the reason, and the trailers (Building: ...). No value from before
            # the edit is in it: the data may hold words the city's gate refuses in a message (an @name, "fix #3"),
            # which only the values the proposer typed are checked for (_check_words); the issue's table shows
            # them. History stays English (greppable, language-independent contract), so labels
            # resolve as "en" here even when the repo/UI language differs.
            def commit_label(c: dict) -> str:
                return label_in("en", str(c.get("tag") or ""),
                                str(c.get("label") or c.get("tag") or ""))

            described_changes = leaf_changes or changes
            first = described_changes[0]
            if len(described_changes) == 1:
                subject = f"Update attributes ({commit_label(first)}): {first['new']}"
            else:
                subject = (f"Update attributes ({commit_label(first)}"
                           f" and {len(described_changes) - 1} more)")
            lines = [subject, ""]
            if len(changes) > 1:
                lines += [f"- {commit_label(c)}: {c['new']}" for c in changes]
                lines.append("")
            # The proposal's reason is written here, once, in the repository's working language: the
            # sentences of the sources the proposer chose and, under them, the proposer's own notes.
            # The commit message carries it, and the proposal's `reason` field is the same text.
            rlang = repo._repo_lang
            reason_out = reason_text(leaf_changes, selected_sources, [c for c in changes if c.get("kind") == "src"], reason, rlang)
            message = commit_message(lines, reason_out, building_id, rights, repo.root, "citygml-attr-editor")

            # The proposal's title and text are repo-facing: both resolve in the repository's
            # working language (4dcitygml.json "lang"), independent of the UI
            # language. Classification stays safe in any language via the edit/
            # branch prefix; the ja/de title prefixes also match hub/CI title
            # fallbacks for manual PRs. Commit subject stays English (above).
            if leaf_changes:
                title_label = label_in(rlang, str(first.get("tag") or ""),
                                       str(first.get("label") or ""))
                if len(leaf_changes) > 1:
                    title = tr_lang(rlang, "proposal.title_attr_many",
                                       label=title_label, n=len(leaf_changes) - 1)
                else:
                    title = tr_lang(rlang, "proposal.title_attr",
                                       label=title_label)
                text = proposal_text(
                    building_id,
                    gid,
                    leaf_changes,
                    selected_sources,
                    applied.get("r28") or [],
                    lang=rlang,
                )
            else:
                # Keep the legacy operation of only maintaining source notes without changing values.
                legacy_label = str(first.get("label") or "")
                if len(changes) == 1:
                    title = tr_lang(rlang, "proposal.title_source_only",
                                       label=legacy_label,
                                       old=first["old"], new=first["new"])
                else:
                    title = tr_lang(rlang, "proposal.title_source_only_many",
                                       label=legacy_label, n=len(changes) - 1)
                blank = tr_lang(rlang, "proposal.blank")
                rows = "\n".join(
                    f"| {_md_cell(c['label'], blank)} | {_md_cell(c['old'], blank)} |"
                    f" {_md_cell(c['new'], blank)} |"
                    for c in changes
                )
                text = (
                    f"## {tr_lang(rlang, 'proposal.heading_source_update')}"
                    f" ({_md_text(building_id)} / `{_md_text(gid)}`)\n\n"
                    + tr_lang(rlang, "proposal.details_columns3")
                    + f"\n|---|---|---|\n{rows}\n"
                )
            return message, title, text, reason_out

        return Edit(describe)

    return [(None, reason)] + [(str(c.get("label") or c.get("tag") or c.get("qname") or ""), str(c.get("new") or ""))
                               for c in changes], apply


ATTRIBUTE = Kind("attribute", _attribute_send, _attribute_reopen)


# --------------------------------------------------------------------------
# Routes: the hub's server serves them for its clone (`repo()` is the clone's Repo)
# --------------------------------------------------------------------------


PAGE = "/attr/"   # the attribute editor's page on the hub's server


def page_transform(data: bytes) -> bytes:
    """Both editors' screens get what they share, inline like common.js / common.css: editor.css first
    in the head (the page's own style wins over it), editor.js (only definitions the pages call)."""
    data = runtime.after_head_start(data, b'<style id="citygml-editor-style">\n'
                                    + (APP_DIR / "editor.css").read_bytes() + b"</style>\n")
    return data.replace(b"</head>", b'<script id="citygml-editor">\n'
                        + (APP_DIR / "editor.js").read_bytes().replace(b"</", b"<\\/") + b"</script>\n</head>", 1)


def screen(h, path: Path, app: str, values: "dict | None" = None) -> None:
    """A screen of the editors (or a file one shows): the city's map and what both editors share."""
    h.serve_file(path, {"map": city_map_config(h.root), **(values or {})}, app, page_transform)


def _get_failed(h, e: Exception) -> bool:
    if isinstance(e, copies.NoCopy):
        h._error(runtime.public_message(e), 404)
    elif isinstance(e, FileNotFoundError):
        h._error(tr("editor.err_tile_not_found", exc=e), 404)
    elif isinstance(e, KeyError):
        h._error(tr("editor.err_building_not_found", exc=e), 404)
    else:
        return False
    return True


def _post_failed(h, e: Exception) -> bool:
    if isinstance(e, (ValueError, RuntimeError)):
        h._json({"ok": False, "error": runtime.public_message(e), **({"copy": e.commit} if isinstance(e, SendError) else {})}, 400)
    elif isinstance(e, FileNotFoundError):
        h._error(tr("editor.err_tile_not_found", exc=e), 404)
    elif isinstance(e, KeyError):
        h._error(tr("editor.err_missing_field", exc=e), 400)
    else:
        return False
    return True


def GET(path: str, function) -> tuple:
    """A route row of the editors' GETs (their error answers)."""
    return runtime.route("GET", path, function, _get_failed)


def POST(path: str, function) -> tuple:
    """A route row of the editors' POSTs (their error answers)."""
    return runtime.route("POST", path, function, _post_failed)


def _file_in(h, base: Path, rel: str) -> None:
    """A file below `base` (the buildings' folder; the data package for the documents resources_json links), never above it."""
    p = h._safe_child(base, rel)
    h.serve_file(p) if p else h._error("forbidden", 403)


def routes(repo, nav) -> list:
    """The attribute editor's page and send, and the city's data both editors read (served once, at the root);
    `nav()` is the chooser and the tools the editors' headers link to."""
    return [
        GET(PAGE, lambda h, m: screen(h, APP_DIR / "index.html", "attr_editor", {"hub": "/", "nav": nav()})),
        GET(r"/viewer\.html", lambda h, m: screen(h, APP_DIR / "viewer.html", "attr_editor")),
        GET(r"/api/codelists", lambda h, m: h._json(repo().codelists())),
        GET(r"/api/submission", lambda h, m: h._json(repo().submission_info())),
        GET(r"/api/copy/attr/([^/]+)", lambda h, m: h._json(repo().reopen(ATTRIBUTE, m[1]))),
        GET(r"/api/building/([^/]+)/([^/]+)", lambda h, m: h._json({"ok": True, "building": repo().building_json(m[1], unquote(m[2])),
                                                                   "resources": repo().resources_json()})),
        GET(r"/textures/(.+)", lambda h, m: _file_in(h, repo().bldg_dir, m[1])),
        GET(r"/raw/(.+)", lambda h, m: _file_in(h, repo().data_root, m[1])),
        POST(r"/api/pretest", lambda h, m: h._json(repo().pretest(h.body()))),
        POST(r"/api/send-preview", lambda h, m: h._json(repo().send_preview(h.body()))),
        POST(r"/api/send/attr", lambda h, m: h._json(repo().send(ATTRIBUTE, h.body()))),
    ]
