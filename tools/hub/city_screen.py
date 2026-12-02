#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The hub's screen of the city's people: the proposals waiting on the city's issues, one at a time.

Everything about a proposal comes from the kit's issue stage (kit/issue_stage/issue_screen.py, laid down in
kit/interfaces/handover_screen.py): the list, what the commit brings, how the run on the issue stands, and the
four actions. The hub starts those functions and shows what they return; it receives the proposal in the
intake's OWN clone of the city (a bare clone beside the account's files), never in the person's copy of the
data, and it uses the account's own token: no other token, no other way in. Who may use the screen is the
intake's own test (issue_intake.of_the_city). What stays the hub's: the 3D view of the building (the person's
copy of the data), the building's history (read from git, the `Building:` trailers), and the plain list of the
city's own pull requests, which links to GitHub.
"""
from __future__ import annotations

import contextlib
import posixpath
import re
import tempfile
import threading
from pathlib import Path
from urllib.parse import urlencode

import runtime
import accounts
import building_identity
import city_declaration
import diff_citygml   # how the city's checks compare buildings: the item table
import intake
from interfaces import handover_pull_request
from issue_stage import issue_intake, issue_receiving, issue_screen, issue_showing
from shared.gh_client import GitHubBusy, GitHubError
from shared import git_client   # its git program is handed over by runtime.git_exe
import texture_check   # what an image is: its one owner
from shared.git_client import blob
tr = runtime.translator("hub")   # server-generated text of the hub in the display language
_SCREEN_LOCK = threading.RLock()  # its calls fill the store of what was received: one at a time; every read and write of the store (`_screen_kept`) holds it too
HISTORY = 20                     # how many commits of a building's history are shown
GEOMETRY = ("coords", "height", "base", "lod1top", "lod2", "tex")      # what of a building's model is its shape and textures
EARTH = "https://earth.google.com/web/@{at},0a,300d,35y,0h,60t,0r"      # Google Earth Web at the building: a tilted view from above, 300 m away, no ground height known
ITEMS = 200                      # buildings the item table shows at most; the line changes show the rest
STEP = re.compile(r"/(@?)([^/\[]*)(?:\[@name=(.*?)\])?(?:\[(\d+)\])?(?=/|$)", re.S)      # a step of diff_citygml's path: /@uom, /tag, /tag[@name=x], /tag[2]


def item_name(path: str, label) -> str:
    """The name of an item of diff_citygml's `path`, its tags named by `label`: a generic attribute by its own name, a repeated element
    with its number, a tag that only repeats the one above it (CityGML's property and its type) left out. A path that cannot be
    read so stands as it is."""
    steps, names, above = list(STEP.finditer(path)), [], ""
    if "".join(step[0] for step in steps) != path:
        return path
    for at, tag, name, index in (step.groups() for step in steps):
        if tag.lower() != above.lower() or name:
            names.append((f"({tag})" if at else name or label(tag)) + (f" ({int(index) + 1})" if index else ""))
        above = tag
    return " / ".join(names)


def attr_editor_module():
    """The attribute editor, bundled next to the hub (imported on first use: the screen borrows its
    3D model of a building)."""
    from attr_editor import app
    return app


class Screen:
    """The screen's side of a city's Hub: its clone (`root`), its session (`_session`), its editor model
    (`_screen_kept`, the one store of what was received for a proposal and of its 3D views: issue_screen keeps the bundle's report there) and its kit connection (`kit_github`)."""

    def _screen_identity(self) -> tuple:
        """(the kit's GitHub, the account's login, the city's owner/repo) of a connected account."""
        token, login = self._session.github_login()
        nwo = runtime.upstream_nwo(getattr(self, "root", None))
        if not nwo:
            raise RuntimeError(tr("hub.err_no_city"))
        if not token or not login:
            raise RuntimeError(tr("hub.err_connect_first"))
        return self.kit_github(token), login, nwo

    def _of_the_city(self) -> tuple:
        """_screen_identity, for an account that is of the city: the intake's own test of who the city's people are."""
        gh, login, nwo = self._screen_identity()
        try:
            of_the_city = issue_intake.of_the_city(gh, nwo, login)
        except GitHubError as exc:   # GitHub tells this to people who may write only: to anyone else it answers 403
            if exc.status != 403:
                raise
            of_the_city = False
        if not of_the_city:
            raise RuntimeError(tr("hub.screen_not_of_the_city"))
        return gh, login, nwo

    def screen_entry(self) -> dict:
        """Whether the dashboard offers the screen: to an account of the city only. Closed when not connected or unreachable."""
        try:
            self._of_the_city()
            return {"ok": True, "canReview": True}
        except Exception:   # noqa: BLE001
            return {"ok": True, "canReview": False}

    # ---- the intake's own clone, and the account's credentials for the kit's git ----
    def _intake_clone(self, nwo: str) -> str:
        """The intake's own clone of the city: a bare clone made on first use, beside the account's files."""
        path = runtime.home() / ".citygml" / "intake" / nwo.replace("/", "__")
        if not (path / "HEAD").is_file():
            path.parent.mkdir(parents=True, exist_ok=True)
            runtime._private(path.parent)
            runtime._private(path.parent.parent)      # ~/.citygml
            done = runtime.git(None, "clone", "--bare", "--no-tags", "-q", f"https://github.com/{nwo}.git", str(path),
                               net=True, store=accounts.store_for(self._session.login))
            if done.returncode:
                raise RuntimeError(tr("hub.screen_clone_failed",
                                      why=done.stderr.strip()))
        return str(path)

    @contextlib.contextmanager
    def _git_as_account(self):
        """The kit's network git calls (the fetch of the city's main, the push) get the account's credential store by their own
        arguments, for this thread's call only; every other git call of the kit gets none. The process's environment is not touched."""
        store = accounts.store_for(self._session.login)
        with _SCREEN_LOCK, git_client.credentials(lambda: runtime.git_args(net=True, store=store)[1:]):     # one call at a time
            yield

    # ---- the list ----
    def screen_queue(self) -> dict:
        """The proposals that wait for the city's people and those published that are stuck, the city's
        own open pull requests as a plain list (they are no proposals: their page is GitHub's), and the published copies left open on a
        closed issue (`maintenance`, issue_intake.forsaken), read of the same list of open pull requests."""
        gh, login, nwo = self._of_the_city()
        with self._git_as_account():
            found = issue_screen.lists(gh, nwo, self._intake_clone(nwo), intake.reviewers)
        code, data = runtime.github_api(f"/repos/{nwo}/pulls?state=open&per_page=50", self._session.github_login()[0])
        pulls = [{"number": p.get("number"), "title": issue_showing.shown(str(p.get("title") or ""), line=True), "author": issue_showing.shown(str((p.get("user") or {}).get("login") or ""), line=True), "url": p.get("html_url") or ""}
                 for p in (data if code == 200 and isinstance(data, list) else [])
                 if not handover_pull_request.made_here((p.get("head") or {}).get("ref") or "",
                                                        ((p.get("head") or {}).get("repo") or {}).get("full_name") != nwo)]
        maintenance = issue_intake.forsaken(gh, nwo, data if code == 200 and isinstance(data, list) else [])
        return {"ok": True, "nwo": nwo, "login": login, **found, "pulls": pulls, "maintenance": maintenance}

    # ---- one proposal, in parts the page asks for one by one: the head (GitHub alone), its content, its 3D views, its history ----
    def screen_detail(self, number: int) -> dict:
        """The head: what GitHub alone says, no git and no clone (issue_screen.head), or what became of a proposal on no list any more."""
        gh, login, nwo = self._of_the_city()
        try:
            shown = issue_screen.head(gh, nwo, number)
        except issue_screen.Gone as gone:      # on no list any more: no page to decide on, only what became of it
            return {"ok": True, "fate": gone.fate, "text": str(gone)}
        return {"ok": True, **shown, "building": shown["gid"], "url": f"https://github.com/{nwo}/issues/{number}", "self": shown["author"] == login}

    def _screen_kit(self, number: int, part):
        """`part(gh, repo, clone, number, reviewers, kept)` of the kit's issue stage, with the account's credentials: the commit is
        received once and kept in `_screen_kept` (one call at a time, so that a part asked for in parallel finds it there)."""
        gh, _login, nwo = self._of_the_city()
        clone = self._intake_clone(nwo)
        with self._git_as_account():
            return part(gh, nwo, clone, number, intake.reviewers, self._screen_kept), clone

    def screen_content(self, number: int) -> dict:
        """What the commit brings (issue_screen.content), with the building's id from the commit's `Building:` trailer."""
        shown, _clone = self._screen_kit(number, issue_screen.content)
        return {"ok": True, **shown, "building": next(iter(building_identity.trailer_buildings(building_identity.trailers(shown["message"]))), "")}

    def screen_items(self, number: int) -> dict:
        """The item table: of each building the commit touches, the items whose values differ from its parent's, as the city's
        checks compare them (diff_citygml, of the commit's own files: never the proposer's words). A repeated element is told
        apart by its name where it has one (a generic attribute's), else by its place; the shape is one row: whether it changed.
        At most ITEMS buildings (`more`: how many are left out); `unread`: the files that are no CityGML that can be read. The files
        are read here, after the kit's call and outside _SCREEN_LOCK: `sources` holds them as bytes of their own."""
        sources, _clone = self._screen_kit(number, issue_screen.sources)
        try:
            label = attr_editor_module().ui_label
        except Exception:   # noqa: BLE001  a broken editor module: the tags are the names
            label = str
        buildings, unread = [], []
        for path, before, after in sources["data"]:
            try:
                old, new = diff_citygml.load_buildings(before), diff_citygml.load_buildings(after)
            except Exception:   # noqa: BLE001  a sender's file, or its parent, that is no CityGML: said, and the line changes show it
                unread.append(issue_showing.shown(path, line=True))
                continue
            for entry in diff_citygml.diff_maps(old, new)["buildings"]:
                (was, was_shape), (now, now_shape) = old.get(entry.get("old_id", entry["id"]), ({}, None)), new.get(entry["id"], ({}, None))
                rows = [{"item": "gml:id", "was": entry["old_id"], "now": entry["id"]}] if "old_id" in entry else []
                rows += [{"item": item_name(diff["path"], label), "was": diff["old"] or "", "now": diff["new"] or ""} for diff in diff_citygml.attribute_diffs(was, now)]
                buildings.append({"id": issue_showing.shown(entry["id"], line=True), "shape": was_shape != now_shape,
                                  "rows": [{key: issue_showing.shown(value, line=key == "item") for key, value in row.items()} for row in rows]})
        return {"ok": True, "head": sources["head"], "buildings": buildings[:ITEMS], "more": max(0, len(buildings) - ITEMS), "unread": unread}

    def screen_history(self, number: int) -> dict:
        """The commits of the city's data that name the building in a `Building:` trailer (the proposal's, else the one it says it is about), newest first."""
        sources, _clone = self._screen_kit(number, issue_screen.sources)
        building = next(iter(building_identity.trailer_buildings(building_identity.trailers(sources["message"]))), "") or sources["gid"]
        return {"ok": True, "history": self._building_history(building) if building else []}

    def _building_history(self, building: str) -> list[dict]:
        """The commits of the city's data that name the building in a `Building:` trailer, newest first: when, by whom, what it said."""
        log = runtime.git_output(self.root, "log", "-n", "200", "-F", f"--grep=: {building}", "--format=%H%x1f%aI%x1f%an%x1f%s%x1f%B%x1e", "main")
        found = []
        for entry in log.split("\x1e"):
            sha, _, rest = entry.strip().partition("\x1f")
            when, author, subject, body = (rest.split("\x1f", 3) + ["", "", "", ""])[:4]
            if building in building_identity.trailer_buildings(building_identity.trailers(body)):
                found.append({"commit": sha[:10], "when": when, "author": author, "subject": subject})
        return found[:HISTORY]

    # ---- what is done with a proposal: the kit's actions, as the command line has them ----
    def screen_action(self, number: int, action: str, body: dict) -> dict:
        gh, _login, nwo = self._of_the_city()
        try:
            with self._git_as_account():
                done = issue_screen.act(gh, nwo, self._intake_clone(nwo), number, action, reviewed=str(body.get("reviewed") or ""), kept=self._screen_kept,
                                        answers={str(name): str(value) for name, value in (body.get("answers") or {}).items()}, checks=intake.checks, reviewers=intake.reviewers)
        except GitHubBusy:   # the hub's one sentence for it (app.github_busy)
            raise
        except Exception as exc:   # noqa: BLE001  the kit's refusals and GitHub's answers end in a sentence the screen shows
            raise ValueError(issue_screen.told(exc)) from None
        return {"ok": True, **done, "outcome": self._outcome(action, done)}

    def screen_maintain(self, number: int, body: dict) -> dict:
        """One published copy left open on a closed issue, closed and its branch deleted (issue_intake.let_go): nothing is written on the issue."""
        gh, _login, nwo = self._of_the_city()
        try:
            note = issue_intake.let_go(gh, nwo, number, int(body.get("pull") or 0))
        except GitHubBusy:
            raise
        except Exception as exc:   # noqa: BLE001  as screen_action: a sentence the screen shows
            raise ValueError(issue_screen.told(exc)) from None
        return {"ok": True, "note": note}

    @staticmethod
    def _outcome(action: str, done: dict) -> str:
        """What became of the proposal, for the page's own words (it does not read the kit's English): the action's name, and for `ok`
        "more" (OKs are still missing), or of a publication "published" (GitHub merges it by itself), "merged" (merged at once) or
        "waits" (GitHub would not merge it by itself)."""
        if action != "ok":
            return action
        return {None: "more", "auto": "published", "merged": "merged", "waits": "waits"}[done.get("merge")]

    # ---- the 3D views of a building, before and after the proposal: made from what the kit received, never from the person's copy ----
    def screen_views(self, number: int) -> dict:
        """The 3D views with the map: the building's model of each side is made from the CityGML files of the proposal's commit and its parent
        (SOURCES), kept with what was received (what the views will ask for), and said: {"views": {"before", "after", "compare"}, "center",
        "googleEarthUrl", "googleMapsEmbedUrl"}. One view is enough when the proposal changes neither the shape nor an image of the building."""
        sources, clone = self._screen_kit(number, issue_screen.sources)
        with _SCREEN_LOCK:
            kept = issue_screen.find(self._screen_kept, number)
            if kept is None or kept["head"] != sources["head"]:      # an action took the proposal's entry away meanwhile: nothing to show of it
                raise ValueError(tr("hub.err_bad_tile"))
            if "views" in kept:
                return kept["views"]
        tile, gid, sides = sources["tile"], sources["gid"], {}
        declaration = issue_receiving.declaration(clone, "refs/remotes/origin/main")
        for path, before, after in sources["data"] if tile and gid else []:
            for side, raw in (("before", before), ("after", after)):
                if raw is None or side in sides:
                    continue
                with tempfile.TemporaryDirectory(prefix="screen-") as tmp:
                    root = Path(tmp).resolve()
                    target = (root / path).resolve()
                    if not target.is_relative_to(root):
                        continue
                    (root / city_declaration.FILE).write_text(declaration, encoding="utf-8")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(raw)
                    try:
                        repo = attr_editor_module().Repo(root)
                        if tile in repo.tile_files():
                            sides[side] = {"model": repo.building_json(tile, gid), "dir": repo.bldg_dir.relative_to(root).as_posix()}
                    except Exception:   # noqa: BLE001  a sender's file that is no building data of this tile: no view of that side
                        pass
        shape = lambda side: {k: sides[side]["model"].get(k) for k in GEOMETRY}      # noqa: E731
        compare = len(sides) == 2 and (shape("before") != shape("after") or sources["images"])
        view = lambda side, role: "/viewer.html?" + urlencode({"tile": tile, "bid": gid, "from": f"/api/screen/{number}/{side}", **({"compare": role} if role else {})})   # noqa: E731
        shown_sides = ("before", "after") if compare else tuple(side for side in ("after", "before") if side in sides)[:1]
        center = next((sides[side]["model"].get("center") for side in ("after", "before") if side in sides), None)
        coordinates = f"{center[0]},{center[1]}" if isinstance(center, list) and len(center) == 2 else ""
        views = {"ok": True, "head": sources["head"], "views": {"compare": compare, **{side: view(side, side if compare else "") if side in shown_sides else "" for side in ("before", "after")}},
                 "googleEarthUrl": EARTH.format(at=coordinates) if coordinates else "",
                 "googleMapsEmbedUrl": "https://maps.google.com/maps?" + urlencode({"q": coordinates, "z": "20", "t": "k", "output": "embed"}) if coordinates else ""}
        with _SCREEN_LOCK:
            if issue_screen.find(self._screen_kept, number) is not kept:      # the commit changed while the views were made: they are of the old one
                raise ValueError(tr("hub.err_bad_tile"))
            kept.update(tile=tile, gid=gid, base=sources["base"], clone=clone, pictures=sources["pictures"], sides=sides, views=views)
        return views

    def _screen_side(self, number: int, side: str) -> dict:
        with _SCREEN_LOCK:
            kept = issue_screen.find(self._screen_kept, number)
            if side not in (kept or {}).get("sides", {}):
                raise FileNotFoundError(tr("hub.err_bad_tile"))
            return kept

    def screen_model(self, number: int, side: str, tile: str, gid: str) -> dict:
        """The building's model of one side of a proposal that the screen has shown, and nothing else."""
        kept = self._screen_side(number, side)
        if (tile, gid) != (kept["tile"], kept["gid"]):
            raise ValueError(tr("hub.err_bad_building_id"))
        return kept["sides"][side]["model"]

    def screen_picture(self, number: int, side: str, path: str) -> tuple[bytes, str]:
        """An image of the building's 3D view: of the commit for the `after` side when it brings the image, else of the parent, which
        the intake's clone holds. A path is read as an object of that commit's tree; no path of this computer is opened."""
        kept = self._screen_side(number, side)
        name = posixpath.normpath(posixpath.join(kept["sides"][side]["dir"], path))
        folder = kept["sides"][side]["dir"].rstrip("/")
        if path.startswith("/") or ".." in Path(path).parts or not texture_check.is_image(path) or not (not folder or name.startswith(folder + "/")):      # whole path components
            raise ValueError(tr("hub.err_not_appearance"))
        if side == "after" and name in kept["pictures"]:
            return kept["pictures"][name], runtime.media_type(name)
        try:
            return blob(kept["clone"], f"{kept['base']}:{name}"), runtime.media_type(name)
        except ValueError:
            raise FileNotFoundError(tr("hub.err_appearance_missing")) from None
