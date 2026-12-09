#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""4dcitygml hub — the local screen a contributor starts from.

One process serves one city clone: it keeps the clone's main in line with the city
repository (git_sync), serves the attribute and texture editors (/attr/, /tex/) on the
same server, holds the GitHub account the city is bound to (accounts), lists the person's own
proposals, offers the screen of the city's staff, and announces newer tool versions (applied at
Restart or the next start). At start it hands over once through the launcher copy when it had to
rewrite it, tidies what older versions left (tools/hub/older.py) and registers the city's app when
it is missing. Everything it needs travels in its own folder (runtime.py and the other shared
modules); a city clone carries no code.

Standard library only. GitHub is reached over HTTPS with the account's token (OAuth
device flow for a new sign-in); the GitHub CLI is consulted only when the person
explicitly chooses "use this computer's GitHub".

Usage:
    python3 hub.py --city <owner/repo>              # started by the launcher (CITYGML_UPSTREAM selects the clone)
    python3 tools/hub/app.py --repo <clone> [--port 8760] [--no-browser]
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

APP_DIR = Path(__file__).resolve().parent
# The shared runtime (program/runtime.py in the bundle, tools/runtime.py in the source
# tree) holds every fact the tools share and puts the other shared modules on sys.path.
_SHARED = next((d for d in (APP_DIR, APP_DIR.parent) if (d / "runtime.py").is_file()), None)
if _SHARED is None:
    sys.exit("runtime.py is missing next to the hub: install the tools again with the one-line command")
sys.path.insert(0, str(_SHARED))
sys.path.insert(1, str(APP_DIR))   # the hub's own modules (the city's screen, the report contract): one folder in the bundle
import runtime  # noqa: E402
import accounts  # noqa: E402
import git_sync  # noqa: E402
import shortcuts  # noqa: E402
import city_screen  # noqa: E402  (the screen of the city's staff on the issue, next to the hub)
import session  # noqa: E402  (the account side and the process state, next to the hub)
import older  # noqa: E402  (what a start tidies: older versions, this version already running; next to the hub)
import sender  # noqa: E402  (the one sender of the editors' orders, next to the hub)
from attr_editor import app as attr  # noqa: E402  (the editors: route groups of this server)
from tex_editor import app as tex  # noqa: E402
from chooser import app as chooser  # noqa: E402  (the building chooser: the map, handed the data owner and the tools)
from attr_editor import copies  # noqa: E402  (the copies of the editors' sends)
from proposer import propose  # noqa: E402  (the kit, put on sys.path by runtime: how a proposal stands)
from issue_stage import issue_showing  # noqa: E402  (a sender's words, as they may be shown)
from shared.gh_client import LONGEST_WAIT, GitHub, GitHubBusy, GitHubError  # noqa: E402
from session import github_busy  # noqa: E402  (its one owner)

DEFAULT_PORT = 8760


tr = runtime.translator("hub")   # server-generated text of the hub in the display language


# ---- One clone per city ----
# The environment variable set by the city's start script only selects WHICH clone
# to use; the clone's own 4dcitygml.json defines the city (sync target, where proposals go,
# logo, theme). The two must agree, otherwise the clone is not adopted. Clones are
# remembered per city under `cities[<owner/repo>]` (runtime.city_entry).


# The editors: route groups of this server, each with its page opened on one building (`?tile=&bid=`); the chooser
# offers them; name and description as (catalog key, English)
TOOLS = {
    "attr_editor": {
        "label": "hub.tool_attr_label",
        "desc": "hub.tool_attr_desc",
        "url": attr.PAGE,
        "icon": "\U0001f3e2",
    },
    "tex_editor": {
        "label": "hub.tool_tex_label",
        "desc": "hub.tool_tex_desc",
        "url": tex.PAGE,
        "icon": "\U0001f5bc\ufe0f",
    },
}


# Merged proposals → achievement badge (threshold, emoji, name's key). Evaluated in descending order
BADGES = [
    (30, "🏛️", "hub.badge_maintainer"),
    (10, "🌳", "hub.badge_veteran"),
    (3, "🌿", "hub.badge_regular"),
    (1, "🌱", "hub.badge_first"),
    (0, "✨", "hub.badge_newcomer"),
]


def badge_for(merged: int) -> dict:
    for i, (lo, emoji, name) in enumerate(BADGES):
        if merged >= lo:
            nxt = BADGES[i - 1] if i > 0 else None
            return {"emoji": emoji, "name": tr(name), "merged": merged,
                    "next": {"at": nxt[0], "emoji": nxt[1], "name": tr(nxt[2])} if nxt else None}


class Hub(city_screen.Screen):
    """One city's dashboard over its clone. `session` is who it works as: `login`, `github_login()` (token, login) and the clone's `sync`."""

    def __init__(self, root: Path, session):
        self.root = root.resolve()
        self._session = session
        self._screen_kept: dict = {}   # what the screen received for the proposals it showed last, and their 3D views (city_screen)
        self._editor = None   # the editors' one Repo over this clone (editor)
        self._editor_lock = threading.Lock()
        self._warm_lock = threading.Lock()
        self._contributions = runtime.Memo()   # the account's proposals / issues, for that account
        self.sender = sender.Sender(self._orders, self._send_order)   # the editors' orders, sent one at a time

    # ---- Repository / account status ----
    def nwo(self) -> "str | None":
        """The clone's city, owner/repo (for GitHub links and the API)."""
        return runtime.clone_city(self.root)

    def status(self) -> dict:
        git_exe, git_bundled = runtime.git_exe(), runtime.git_bundled()
        py_exe, py_bundled = runtime.python_exe(), runtime.python_bundled()
        clone = runtime.clone_state(self.root)
        return {
            "ok": True,
            "repo": str(self.root),
            "branch": clone["branch"],
            "dirty": clone["dirty"],   # the attribute editor shows it
            # what the account's commits carry, as the editors' confirmation shows it
            **dict(zip(("gitUser", "gitEmail"), accounts.commit_identity(self._session.login).values())),
            "nwo": self.nwo(),
            # the city's own "new issue" page (its issue forms, when the organisation has them)
            "issuesUrl": f"https://github.com/{city}/issues/new/choose" if (city := runtime.upstream_nwo(self.root)) else "",
            "account": self._session.login,
            "hubTag": runtime.running_hub_tag(),
            "sync": self._session.sync.state if self._session.sync is not None else None,
            "runtime": {
                "git": {"path": git_exe, "bundled": git_bundled},
                "python": {"path": py_exe, "bundled": py_bundled},
            },
        }

    def editor(self) -> "tex.TexRepo":
        """The editors' one Repo over this clone, made at its first request and shared by both editors' requests after
        it (an editor's kind is data of its routes: its copies, its send)."""
        with self._editor_lock:
            if self._editor is None:
                self._editor = tex.TexRepo(self.root)
                self._editor.ordered = self._ordered
            return self._editor

    def _ordered(self) -> None:
        """An order was made: the remembered list lacks its row, and the sender is woken."""
        self._contributions.clear()
        self.sender.wake()

    def _send_order(self, order: dict) -> bool:
        """The sender's send of one order; an order that is none any more changed the list, so the remembered one is forgotten."""
        ended = self.editor().send_order(order)
        if ended:
            self._contributions.clear()
        return ended

    def _orders(self) -> list:
        """The clone's orders to send (the editors' Repo.orders); none from a clone the editors cannot read."""
        try:
            return self.editor().orders()
        except Exception as e:  # noqa: BLE001 - such a clone says so when an editor is opened
            print(f"  the proposals waiting to be sent were not read ({type(e).__name__})")
            return []

    def send_orders(self) -> bool:
        """Wake the sender, which repeats the send of every order of the clone: at the hub's start, once the city is
        synced and the account is known. False without an account (nothing is sent as nobody)."""
        if not self._session.login:
            return False
        self.sender.wake()
        return True

    def warm(self) -> threading.Thread:
        """Read every tile's footprints in the background (a streaming read of the map data only), so that the chooser
        finds them read when the person opens it; a tile's textures wait until the chooser loads that tile. One warming
        at a time; a tile already read and unchanged is not read again (the cache checks each file), so warming again
        after a sync reads only what the sync changed."""
        def run() -> None:
            with self._warm_lock:
                try:
                    repo = self.editor()
                    codes = list(repo.tile_files())
                except Exception as e:  # noqa: BLE001 - a clone the editors cannot read says so when it is opened
                    print(f"  the tiles were not read in advance ({type(e).__name__})")
                    return
                for code in codes:
                    try:
                        repo.footprints(code)
                    except Exception as e:  # noqa: BLE001 - a tile that cannot be read says so when it is opened
                        print(f"  {code}: not read in advance ({type(e).__name__})")
        thread = threading.Thread(target=run, name="citygml-warm", daemon=True)
        thread.start()
        return thread

    def tools(self) -> list[dict]:
        return [{"key": key, "label": tr(t["label"]), "desc": tr(t["desc"]), "icon": t["icon"], "url": t["url"]}
                for key, t in TOOLS.items()]

    # ---- Contributions (proposals / issues) ----
    def contributions(self, force: bool = False) -> dict:
        login = self._session.login
        fresh, data = self._contributions.get(login)
        if not fresh or force:
            data = self._contributions.set(self._fetch_contributions(), 30, key=login)
            if any(p["status"] == "order" for p in data["proposals"]):
                self.sender.wake()   # GitHub was read just now and the list holds an order: the sender is woken (it returns at once; the send runs behind the answer)
        return data

    def kit_github(self, token: str) -> GitHub:
        """The kit's GitHub client for one action, the one way the list and the screen reach GitHub (tests hand in the
        kit's in-memory GitHub). It keeps the pauses GitHub asks for, up to the client's limit for one action (GitHubBusy)."""
        return GitHub(token, longest=LONGEST_WAIT)

    # A proposal that has to be sent again (the kit says so: `next` is "again") opens in its editor on the copy of what was sent, where this
    # computer holds one. The orders to send are listed before the proposals, read from the refs and the copies at each refresh; an order
    # whose commit GitHub holds as a whole proposal is that proposal's row only. No table of states here.

    def _fetch_contributions(self) -> dict:
        """The account's proposals and how each stands, as the kit reads them (propose.mine), and
        its other issues. A proposal is its issue: the row leads there, and the city's copy
        (the pull request) is only a way beside it. A connection that fails is raised: the
        screen says so and keeps the tools usable."""
        # Proposals and issues live on the city repository (upstream).
        nwo = runtime.upstream_nwo(self.root)
        token, login = self._session.github_login()
        empty = {"proposals": [], "issues": [], "merged": 0, "badge": badge_for(0)}
        if not nwo:   # a clone that names no city has no proposals anywhere
            return {"ok": False, "reason": tr("hub.err_no_city"), "login": login or None, **empty}
        if not token or not login:
            reason = tr("hub.err_gh_not_connected")
            return {"ok": False, "reason": reason, "login": None, **empty}
        try:
            found = propose.mine(self.kit_github(token), nwo, login)
        except GitHubBusy:
            return {"ok": False, "reason": github_busy(), "login": login, **empty}
        except GitHubError as exc:
            if exc.status == 0:
                raise
            if exc.status in (401, 403):      # the account is the step
                return {"ok": False, "reason": tr("hub.err_fetch_account", login=login, status=exc.status), "login": login, **empty}
            return {"ok": False, "reason": tr("hub.err_fetch_failed", reason=str(exc)), "login": login, **empty}
        for p in found["proposals"] + found["other"]:      # a title or a reason is somebody's words: nothing in it moves a cursor or turns the writing round
            p["title"] = issue_showing.shown(str(p["title"]), line=True)
            if "reason" in p:
                p["reason"] = issue_showing.shown(str(p["reason"] or ""))
        kept = copies.read(nwo)      # the editors' saved input, by commit: what "Open again" opens on
        for p in found["proposals"]:
            p["open"] = self._opening(p.get("commit"), kept.get(p.get("commit"))) if p["next"] == "again" else None
        proposals = self._order_rows({p.get("commit") for p in found["proposals"]}) + found["proposals"]
        merged = sum(p["status"] == "merged" for p in proposals)
        return {"ok": True, "login": login, "nwo": nwo,
                "proposals": proposals, "issues": found["other"], "merged": merged, "badge": badge_for(merged)}

    def _order_rows(self, held: set) -> list:
        """The rows of what this computer has still to send, none of them a proposal yet (no number, no link), the latest first as the
        proposals under them: each order with the one line "order". An order whose commit is in `held` (GitHub holds its proposal)
        has that proposal's row."""
        return [{"receipt": None, "number": None, "url": None, "issue": None, "status": "order", "next": "wait", "open": None,
                 "title": issue_showing.shown(str(o["copy"].get("title") or o["commit"][:8]), line=True), "updated": str(o["copy"].get("time") or "")}
                for o in self._orders() if o["commit"] not in held][::-1]

    def _opening(self, commit: "str | None", copy: "dict | None") -> "dict | None":
        """Where "Open again" goes for the copy of `commit`: {"url" (the editor's page), "tile", "bid", "copy"}, or None when it cannot be opened on
        this computer: no copy here, or a texture copy whose commit this clone no longer holds (the editor reads the sent images from it)."""
        if not copy:
            return None
        tool = "tex_editor" if copy.get("kind") == "texture" else "attr_editor"
        if tool == "tex_editor" and runtime.git(self.root, "cat-file", "-e", "--", f"{commit}^{{commit}}").returncode:
            return None
        return {"url": TOOLS[tool]["url"], "tile": copy.get("tile") or "", "bid": copy.get("building") or "", "copy": commit}


# --------------------------------------------------------------------------
# HTTP server
# --------------------------------------------------------------------------


def _setup_screen(h, m) -> "bool | None":
    """While there is no clone, every GET but the setup's own status is the setup screen; with a clone but no
    account chosen for its city, the start page is the account screen. Otherwise the next rows answer."""
    s = SESSION
    if s.hub is None:
        s.try_activate()
    if m[0] == "/api/setup/status" or (s.hub is not None and (s.login or m[0] not in ("/", "/index.html"))):
        return False
    city = s.upstream()   # the city this session is for
    h._file("setup.html", {"UPSTREAM": f"https://github.com/{city}" if city else "", "DEFAULT_DEST": s.default_dest(),
                           "MODE": "setup" if s.hub is None else "account", "START": shortcuts.start_command(city) if city else ""})


def _auth_start(h, m) -> None:
    try:
        h._json({"ok": True, **SESSION.account.start()})
    except RuntimeError as e:
        h._json({"ok": False, "error": str(e), "certificateReport": SESSION.account.certificate_report})


def _chosen(h, err: "str | None") -> None:
    h._json({"ok": err is None, "error": err, "status": SESSION.setup_state()})


def _delete_account(h, m) -> None:
    login = str(h.body().get("login") or "")
    if not login:
        h._error(tr("hub.err_account_unknown"))
        return
    if login == SESSION.account.login:
        SESSION.account.disconnect(delete=True)
    else:
        accounts.delete_account(login)
    h._json({"ok": True})


def _forget(h, delete: bool) -> None:
    """Forget this city's account choice (and with `delete` the stored account). The clone's registration and
    the copies of what was sent stay (the next start asks for an account)."""
    SESSION.account.disconnect(delete=delete)
    h._json({"ok": True})


def _setup_clone(h, m) -> None:
    s = SESSION
    if s.hub is not None:
        h._error(tr("hub.err_setup_done"), 409)
        return
    city = s.upstream()
    if not city or not s.account.state().get("login"):
        h._error(tr("hub.err_connect_first"))
        return
    s.setup.start(f"https://github.com/{city}.git", (h.body().get("dest") or "").strip() or s.default_dest())   # the city itself
    h._json({"ok": True})


def _setup_open(h, m) -> None:
    SESSION.open_again()
    h._json({"ok": True})


def _needs_clone(h, m) -> "bool | None":
    if SESSION.hub is not None:
        return False
    h._error(tr("hub.err_setup_incomplete"), 409)


def _busy_failed(h, e: Exception) -> bool:
    if not isinstance(e, GitHubBusy):
        return False
    h._error(github_busy())
    return True


def _post_failed(h, e: Exception) -> bool:
    if _busy_failed(h, e):
        return True
    if not isinstance(e, (ValueError, RuntimeError, FileNotFoundError)):
        return False
    h._error(str(e))
    return True


def _dashboard_opened(h, m) -> None:
    """The dashboard was opened or reloaded: the version check runs again when the last one is old (session.UPDATE_RECHECK)."""
    SESSION.check_updates(stale_only=True)
    h._json({"ok": True, **SESSION.updates.snapshot()})


def _stop(h, m) -> None:
    """End this server after the answer: its loop stops, the process ends (the launcher starts it again). The open pages
    then say that the tool has stopped (common.js heartbeat)."""
    h._json({"ok": True})
    threading.Thread(target=h.server.shutdown, name="citygml-stop", daemon=True).start()


RESTART = threading.Event()   # POST /api/restart asked for it: main() ends with RESTART_CODE once the server ended
RESTART_CODE = 75   # the launcher (install/release/citygml.sh, .ps1) then starts the newest installed version again


def _restart(h, m) -> None:
    """Restart with the installed newer version (the "ready" band): answer at once with what the page says; then,
    holding the clone's lock so that an editor's request that writes the clone finishes first, end the server (a
    proposal being sent in the background is cut and sent again at the start that follows). main() ends with RESTART_CODE, the
    launcher starts the newest installed version, and it opens a new tab as any start does."""
    city = SESSION.city
    h._json({"ok": True, "said": tr("hub.restart_new_tab", command=shortcuts.start_command(city)) if city else ""})

    def end() -> None:
        with git_sync.clone_lock(SESSION.hub.root):
            RESTART.set()
            h.server.shutdown()
    threading.Thread(target=end, name="citygml-restart", daemon=True).start()


def _get(path: str, function) -> tuple:
    return runtime.route("GET", path, function, _busy_failed)


def _post(path: str, function) -> tuple:
    return runtime.route("POST", path, function, _post_failed)


ROUTES = [
    _get(r".*", _setup_screen),
    _get(r"/api/setup/status", lambda h, m: h._json(SESSION.setup_state())),
    _get(r"/(index\.html)?", lambda h, m: h._file("index.html")),
    _get(r"/city-screen\.html", lambda h, m: h._file("city-screen.html")),
    _get(r"/settings\.html", lambda h, m: h._file("settings.html")),
    _get(r"/city-logo", lambda h, m: h._city_logo()),
    # the browser libraries the screens load (tools/vendor, listed in THIRD_PARTY_NOTICES.md): plain names only
    _get(r"/vendor/((?:[A-Za-z0-9][A-Za-z0-9_.-]*/)*[A-Za-z0-9][A-Za-z0-9_.-]*)", lambda h, m: h.serve_file(runtime.SHARED_DIR / "vendor" / m[1])),
    # the authentication progress (userCode / waiting / login) beside the clone's, so the dashboard can show "Connect"
    _get(r"/api/status", lambda h, m: h._json({**SESSION.hub.status(), "github": SESSION.account.state()})),
    _get(r"/api/update", lambda h, m: h._json({"ok": True, **SESSION.updates.snapshot()})),
    _get(r"/api/update/opened", _dashboard_opened),
    _get(r"/api/settings", lambda h, m: h._json(SESSION.settings_payload())),
    _get(r"/api/contributions", lambda h, m: h._json({"ok": True, **SESSION.hub.contributions()})),
    _get(r"/api/screen/permission", lambda h, m: h._json(SESSION.hub.screen_entry())),
    _get(r"/api/screen", lambda h, m: h._json(SESSION.hub.screen_queue(parse_qs(urlsplit(h.path).query).get("cursor", [None])[0]))),      # the record's next page
    _get(r"/api/screen/(\d+)", lambda h, m: h._json(SESSION.hub.screen_detail(int(m[1])))),
    _get(r"/api/screen/(\d+)/(content|items|views|history)", lambda h, m: h._json(getattr(SESSION.hub, "screen_" + m[2])(int(m[1])))),
    _get(r"/api/screen/(\d+)/(before|after)/api/building/([^/]+)/([^/]+)",
         lambda h, m: h._json({"ok": True, "building": SESSION.hub.screen_model(int(m[1]), m[2], unquote(m[3]), unquote(m[4]))})),
    _get(r"/api/screen/(\d+)/(before|after)/textures/(.+)", lambda h, m: h._bytes(*SESSION.hub.screen_picture(int(m[1]), m[2], unquote(m[3])))),
    # Setup and the account screen: every choice is an explicit click
    _post(r"/api/auth/start", _auth_start),
    _post(r"/api/auth/use", lambda h, m: _chosen(h, SESSION.account.use_saved(str(h.body().get("login") or "")))),
    _post(r"/api/auth/machine", lambda h, m: _chosen(h, SESSION.account.use_machine())),
    _post(r"/api/auth/disconnect", lambda h, m: _forget(h, bool(h.body().get("delete")))),
    _post(r"/api/accounts/delete", _delete_account),
    _post(r"/api/settings/forget", lambda h, m: _forget(h, False)),
    _post(r"/api/setup/clone", _setup_clone),
    _post(r"/api/setup/open", _setup_open),
    _post(r"/api/stop", _stop),
    _post(r".*", _needs_clone),
    _post(r"/api/restart", _restart),
    _post(r"/api/update/fetch", lambda h, m: h._json({"ok": True, "fetch": SESSION.updates.fetch_async()})),
    _post(r"/api/refresh", lambda h, m: h._json({"ok": True, **SESSION.hub.contributions(force=True)})),
    _post(r"/api/screen/(\d+)/maintain", lambda h, m: h._json(SESSION.hub.screen_maintain(int(m[1]), h.body()))),
    _post(r"/api/screen/(\d+)/(ok|merge|return|close|dismiss)", lambda h, m: h._json(SESSION.hub.screen_action(int(m[1]), m[2], h.body()))),
    # the chooser (handed the data owner and the tools) and the editors (handed the way back to it and the other tools):
    # their pages, the city's data they read, their copies and sends, over this clone
    *chooser.routes(lambda: SESSION.hub.editor(), lambda: SESSION.hub.tools()),
    *attr.routes(lambda: SESSION.hub.editor(), lambda: {"chooser": chooser.PAGE, "tools": SESSION.hub.tools()}),
    *tex.routes(lambda: SESSION.hub.editor(), lambda: {"chooser": chooser.PAGE, "tools": SESSION.hub.tools()}),
]


class Handler(runtime.LocalHandler):
    APP_ID = "hub"
    ROUTES = ROUTES

    @property
    def root(self) -> "Path | None":
        return SESSION.hub.root if SESSION.hub is not None else None

    def _file(self, name: str, values: "dict | None" = None) -> None:
        """One of the hub's screens (a file next to hub.py)."""
        self.serve_file(APP_DIR / name, values)


# One session per process (the setup screen, the dashboard and the editors share it).

class Session(session.Session):
    hub_class = Hub   # the session opens this module's dashboard on its clone


SESSION = Session()


def console_messages(city: "str | None", setup: bool, saved_auth: bool) -> list[str]:
    """What the terminal says under the hub's address, in the screen's language: in every start,
    that closing this window stops the tools and how to start them again (the window is the
    tools' only process); during the first setup, that the wait is normal."""
    lines = ["  " + tr("common.keep_terminal_open")]
    if city:
        lines.append("  " + tr("hub.console_next_time",
                               command=shortcuts.start_command(city)))
    if setup:
        lines.append("  " + tr("hub.console_setup_running"))
        if saved_auth:
            lines.append("  " + tr("hub.console_saved_auth"))
        lines.append("  " + tr("hub.console_follow_browser"))
    return lines


def quietly(job, *args):
    """What old things leave never stops a start: any exception of job is swallowed without a word."""
    try:
        return job(*args)
    except Exception:
        return None


def hand_over(city: "str | None") -> None:
    """An installed version keeps the person's launcher equal to its own (the city's app runs it). When it had to
    rewrite it and knows the city, it starts again through that launcher and ends; the second start finds the launcher
    equal, so once only. From source, without a city or when the launcher cannot be written: it starts as usual."""
    try:
        if runtime.running_hub_tag() and shortcuts.ensure_launcher() and city:
            if runtime.WINDOWS:
                try:
                    code = subprocess.run(shortcuts.hand_over_command(city)).returncode
                except KeyboardInterrupt:   # Ctrl+C while the launcher runs: the start ends quietly
                    code = 130
                sys.exit(code)
            os.execv("/bin/bash", ["bash", str(runtime.launcher_path()), city])
    except OSError:
        pass


def main() -> None:
    runtime.console_safe()
    # Nothing from the person's shell may steer git (identity overrides, askpass programs,
    # repository routing): the clone's config and the city's account are the only sources.
    runtime.scrub_git_env()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, help="local clone of the city repository (auto-detected if omitted)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--city", help="the city the launcher started (owner/repo): how a later start knows this one")
    args = parser.parse_args()

    # Clone location: explicit → ancestor detection → the remembered clone OF THIS CITY.
    # A remembered clone of another city is never adopted (the start script's city
    # selects the clone; the clone's 4dcitygml.json defines the city).
    city = runtime.requested_city()
    hand_over(city)
    running = quietly(older.tidy, city)   # older versions closed; this version already serving this city is opened instead
    if running:
        print(f"citygml-hub already running for this city: {running}")
        if not args.no_browser:
            webbrowser.open(running)
        return
    repo_root = args.repo or runtime.detect_repo()
    if repo_root is not None and args.repo is None and city and runtime.clone_city(repo_root) != city:
        repo_root = None
    if repo_root is None:
        repo_root = runtime.saved_clone_for(city) if city else runtime.last_clone()

    if repo_root is None or not runtime.has_building_data(Path(repo_root)):
        repo_root = None   # start in initial-setup mode (the clone runs from the browser)

    # One session: the clone (data sync in the background, one version check) and the
    # account recorded for the city — chosen on the account screen when none is recorded.
    SESSION.start(repo_root, city)
    if SESSION.hub is not None:
        print(f"  Repository: {SESSION.hub.root}")

    # Another city's hub may hold the default port.
    port = runtime.free_port(args.port)
    if port != args.port:
        print(f"Port {args.port} is in use (another city?); using {port}")
    banner = ["citygml-hub: {url}", *console_messages(SESSION.city, SESSION.hub is None, bool(SESSION.token()))]
    runtime.serve(Handler, port, banner, open_browser=not args.no_browser, started=lambda: threading.Thread(
        target=quietly, args=(older.remove_older_folders,), name="citygml-older-folders", daemon=True).start())   # only a hub that serves
    if RESTART.is_set():
        sys.exit(RESTART_CODE)


if __name__ == "__main__":
    main()
