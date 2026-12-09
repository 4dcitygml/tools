# CityGML Attribute Editor

A lightweight local tool specialized for viewing and editing building attributes.
It provides just one flow — "pick a building on a 2D map → see all its attributes →
fix them and send a proposal" — as a front-end for submitters (review is handled by the
existing CI and GitHub).

## Launch

The editor is a page of the hub's local server (`/attr/`): start the hub
(`python3 tools/hub/app.py --repo <clone>` from a checkout) and press "Open".

> **For residents and city staff**: the editor is started from the hub, which the
> one-line command in your city's README installs (see the hub's README). The hub
> holds the GitHub account the city uses, keeps the data current and launches this
> editor with it. There is no separate download of the editor any more (the earlier
> standalone zips were retired with hub-v1.2).

- The UI loads Leaflet and three.js (0.160.0) from CDNs (everything except map tiles works offline).
- The change proposal is a commit that the kit (`kit/`) sends to the city as an issue
  carrying it as a git bundle, with the account the hub recorded for the city
  (`~/.citygml/auth/<login>.json`); the computer's own GitHub sign-ins are never used.
  Without an account the send stops before anything happens and the screen points to
  the hub's settings. The editor hands the proposal to the hub and answers at once; the hub sends it in the
  background (a few minutes), one proposal at a time, and again at its next start when a send was cut. A proposal
  is at most 10 texts (about 470 KB).
- Every send leaves a copy of what the editor was given (`~/.citygml/copies/<owner>__<repo>.json`, one file per
  city, written right after the commit, never deleted). The proposal's branch is the order to send it: it is
  made under `refs/heads/` once the checks on this computer passed, and stays there until the proposal is on GitHub;
  `refs/citygml/copies/` keeps the commit for the copy. A send that the checks on this computer stopped, or one that is too large, keeps your edits on the screen and has no branch. `?tile=&bid=&copy=<commit>` opens the editor on a copy: what still fits today's data is put back (nothing
  is written to the clone), each value that no longer matches is named, and the next send names that copy.
- If there are multiple data packages, the largest is selected automatically
  (`--data 13101` to specify explicitly).

## Usage

1. Click a mesh frame on the map → building footprints appear (first parse takes a few
   seconds)
2. Click a building → a **3D preview at its actual position** appears under the map and
   an attribute card in the right panel
   (LOD1/LOD2 switchable; for buildings without LOD2, the LOD2 and texture buttons are
   grayed out. Shareable via `?tile=&bid=` in the URL)
3. Click a value for inline editing (code lists use dropdowns) → changes are shown in
   yellow
4. When you confirm a value, a **required source-selection field** opens in the same
   row → pick the document you checked
   ("unknown" and "not yet created" cannot be chosen as the source of a new change.
   Sending is blocked while even one attribute has no selection)
5. When you pick a source code, an item-specific note is added to the building's source set
   following the resolution rules in
   [source recording rules](https://github.com/4dcitygml/city-template/blob/main/docs/provenance-rules.md). Codes absent upstream are
   also auto-appended to `thematicSrcDesc` = R2-8.
   For attributes with duplicate names that cannot take item-specific notes, the
   building-level source is synchronized and the attribute mapping is kept in the PR
   body
6. "Send your changes" → add URLs or notes if needed → pass the **pre-submission
   check** (single target building, XML format, changed-file scope, source linkage) →
   the change proposal for the maintainer is created automatically

The proposal's title and text are generated automatically from the changed items, the
before/after values, and the selected sources. For example, it produces readable text like
"Checked the field survey and corrected the storeys above ground from 2 to 3", so maintainers 
who do not know XML tag names can still read the reason for the change. This generated
text is written in the **repository's working language** (`lang` in `4dcitygml.json`),
because its readers are the city's reviewers; when that differs from your screen
language, a note above the preview says so (see the hub README's "Language policy"). The sources of all
attributes are re-validated not only in the UI but also in the submission API, so a
values-only change proposal cannot be created.

## Structure and design

| File | Role |
|---|---|
| `app.py` | Local HTTP server (GML parsing, JSON API, leaf-value replacement, commit, the send through the kit) |
| `index.html` | 2D map + attribute panel + editing + send UI |
| `viewer.html` | Single-building 3D view with three.js, on the city's basemap (3x3 tiles, and 3x3 three zooms lower around them) (`?tile=<mesh>&bid=<gml:id>`) |

- Mesh selection is intentionally explicit: the user clicks a mesh frame before its
  building footprints are loaded. Panning or zooming the map does not automatically
  switch meshes, which prevents an unintended parse of a large GML file and keeps the
  selected work target stable.
- Editing does not re-serialize the XML; it **replaces only leaf values in the original
  byte stream by string substitution**
  (preserving UTF-8 BOM, CRLF, indentation, and element order; consistent with the W6
  minimal-diff gate).
- `gml:id`, geometry, the building ID leaf (`buildingID`), and `core:creationDate` are always read-only.
- PRs are **one building each** (multi-building changes are machine-rejected by CI, so
  the UI never creates them in the first place).
- The pre-submission check completes locally and inspects the post-change state without
  rewriting files. The same check is re-run at submission time; details such as full
  XSD validation are checked by CI after submission.
- Commits follow the format `attr-fix(<attribute-name>): <old> → <new>` plus a `Building: <building ID>`
  trailer (the city's building ID rule, `building_id` in 4dcitygml.json; the same convention as `scripts/suggest_commit.py`;
  `git log --grep "Building: <id>"` works).
  Both editors also write a `Rights-Text: <version>` trailer: the version of the data contribution policy the
  proposer agrees to by sending: the date in the line `version: <date>` of the city's `docs/data-contribution-policy.md`
  (a city whose policy has no such line cannot be sent to from the editors).
