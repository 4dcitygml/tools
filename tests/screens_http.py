# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The screens over HTTP: one harness for the behaviour tests of the hub and both editors.

Every test reaches the server only through ROUTES (screen and route -> path) and sends what a page
of that screen sends (`page_headers`). One server answers every screen: the hub, with the attribute
and the texture editor mounted on it (/attr/, /tex/).

A run has: a temporary HOME, a city made here (a local upstream repository and its clone with one
tile of one building with walls), the kit's in-memory GitHub behind every GitHub call, no network
(conftest.py refuses it), and the server in this process on a port the system picks (port 0).
Nothing waits for the clock: a background job is waited for by polling a route a bounded number of times.
"""
from __future__ import annotations

import base64
import contextlib
import http.client
import json
import subprocess
import tempfile
import threading
from dataclasses import dataclass
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from tests import test_upstream_sync as fx
from tests.support import SAMPLE_CITY, TempHome, accounts, bind_account, fresh_hub, kit_github, load_app, runtime

from attr_editor import app as attr          # noqa: E402  (tools/ is on sys.path through tests.support)

hub = load_app("screens_http_hub", "tools/hub/app.py")

# ---- the one address table ----------------------------------------------------------------------
# Which server answers a screen's pages and calls: the one server for every screen. "hub" holds the
# dashboard, setup and settings pages; "city" the city's people's screen; "attr", "tex" the editors.
SERVER_OF = {"hub": "hub", "city": "hub", "chooser": "hub", "attr": "hub", "tex": "hub"}

# (screen, logical route) -> path on that screen's server; {name} parts are filled by `url`.
ROUTES = {
    # hub pages and calls
    ("hub", "page"): "/",
    ("hub", "index"): "/index.html",
    ("hub", "settings_page"): "/settings.html",
    ("hub", "logo"): "/city-logo",
    ("hub", "setup_status"): "/api/setup/status",
    ("hub", "status"): "/api/status",
    ("hub", "update"): "/api/update",
    ("hub", "settings"): "/api/settings",
    ("hub", "contributions"): "/api/contributions",
    ("hub", "screen_permission"): "/api/screen/permission",
    ("hub", "auth_start"): "/api/auth/start",
    ("hub", "auth_use"): "/api/auth/use",
    ("hub", "auth_machine"): "/api/auth/machine",
    ("hub", "auth_disconnect"): "/api/auth/disconnect",
    ("hub", "accounts_delete"): "/api/accounts/delete",
    ("hub", "settings_forget"): "/api/settings/forget",
    ("hub", "setup_clone"): "/api/setup/clone",
    ("hub", "update_fetch"): "/api/update/fetch",
    ("hub", "update_opened"): "/api/update/opened",
    ("hub", "stop"): "/api/stop",
    ("hub", "restart"): "/api/restart",
    ("hub", "refresh"): "/api/refresh",
    ("hub", "missing"): "/no-such-page",
    # the city's people's screen
    ("city", "page"): "/city-screen.html",
    ("city", "viewer"): "/viewer.html",
    ("city", "queue"): "/api/screen",
    ("city", "detail"): "/api/screen/{number}",
    ("city", "content"): "/api/screen/{number}/content",
    ("city", "items"): "/api/screen/{number}/items",
    ("city", "views"): "/api/screen/{number}/views",
    ("city", "history"): "/api/screen/{number}/history",
    ("city", "model"): "/api/screen/{number}/{side}/api/building/{tile}/{gid}",
    ("city", "picture"): "/api/screen/{number}/{side}/textures/{path}",
    ("city", "maintain"): "/api/screen/{number}/maintain",
    ("city", "action"): "/api/screen/{number}/{action}",
}
for _screen in ("attr", "tex"):      # what both editors read: the city's data, served once at the root; their own pages, copies and sends under their name
    ROUTES.update({
        (_screen, "page"): f"/{_screen}/",
        (_screen, "viewer"): "/viewer.html",
        (_screen, "logo"): "/city-logo",
        (_screen, "codelists"): "/api/codelists",
        (_screen, "status"): "/api/status",
        (_screen, "submission"): "/api/submission",
        (_screen, "copy"): f"/api/copy/{_screen}/{{commit}}",
        (_screen, "building"): "/api/building/{tile}/{gid}",
        (_screen, "texture"): "/textures/{path}",
        (_screen, "raw"): "/raw/{path}",
        (_screen, "pretest"): "/api/pretest",
        (_screen, "preview"): "/api/send-preview",
        (_screen, "send"): f"/api/send/{_screen}",
        (_screen, "missing"): "/no-such-page",
    })
ROUTES.update({      # the building chooser: its page and the two reads it makes
    ("chooser", "page"): "/choose/",
    ("chooser", "tiles"): "/api/tiles",
    ("chooser", "tile"): "/api/tile/{tile}",
})
ROUTES.update({
    ("tex", "tone_standard"): "/api/tonestandard",
    ("tex", "copy_image"): "/api/copy/tex/{commit}/image?path={path}",
    ("tex", "faces"): "/api/faces/{tile}/{gid}",
})


@dataclass
class Answer:
    status: int
    type: str          # the media type, without parameters
    body: bytes

    @property
    def json(self):
        assert self.type == "application/json", f"expected a JSON answer, got {self.type!r} (status {self.status})"
        return json.loads(self.body)


# ---- the city of a run -------------------------------------------------------------------------------
TILE = "53394611"
GID = "gml-bldg-1"
GML_PATH = f"city/udx/bldg/{TILE}_bldg_6697_op.gml"
PICTURE = f"{TILE}_bldg_6697_appearance/front.jpg"
JPEG_1PX = base64.b64decode(        # a whole 1x1 JPEG
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0a"
    "HBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/wAALCAABAAEBAREA/8QAFAABAAAAAAAA"
    "AAAAAAAAAAAACf/EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AVN//2Q==")
LOGO = "docs/logo.png"
PNG_1PX = base64.b64decode(         # a whole 1x1 PNG
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg==")
# the accounts GitHub knows (token, login, id): alice and bob may write to the city, mach is this computer's GitHub CLI sign-in
USERS = (("tok-a", "alice", 1), ("tok-b", "bob", 2), ("tok-m", "mach", 3))
# the attribute editor's edit of the one building (as its page sends it)
ATTRIBUTE_EDIT = {
    "tile": TILE, "gid": GID, "reason": "Counted the storeys on site.",
    "changes": [{"key": "storeysAboveGround#0", "tag": "storeysAboveGround", "index": 0,
                 "old": "2", "new": "3", "label": "storeysAboveGround"}],
    "sourceSelections": [{"key": "storeysAboveGround#0", "code": "801"}],
}


def _ring(points) -> str:
    return " ".join(f"{lat} {lon} {z}" for lat, lon, z in [*points, points[0]])


def _surface(kind: str, points) -> str:
    return (f"<bldg:boundedBy><bldg:{kind}><bldg:lod2MultiSurface><gml:MultiSurface><gml:surfaceMember><gml:Polygon>"
            f"<gml:exterior><gml:LinearRing><gml:posList>{_ring(points)}</gml:posList></gml:LinearRing></gml:exterior>"
            f"</gml:Polygon></gml:surfaceMember></gml:MultiSurface></bldg:lod2MultiSurface></bldg:{kind}></bldg:boundedBy>")


def building_gml() -> str:
    """One box-shaped building (about 10 m, four walls without ids) with the attributes the edit changes."""
    s, w, n, e = 35.6800, 139.7650, 35.68009, 139.76511
    corners = [(s, w), (s, e), (n, e), (n, w)]
    walls = "".join(_surface("WallSurface", [(*a, 0.0), (*b, 0.0), (*b, 10.0), (*a, 10.0)])
                    for a, b in zip(corners, corners[1:] + corners[:1]))
    return ('<?xml version="1.0" encoding="UTF-8"?>'
            '<core:CityModel xmlns:core="http://www.opengis.net/citygml/2.0" '
            'xmlns:bldg="http://www.opengis.net/citygml/building/2.0" xmlns:gml="http://www.opengis.net/gml" '
            'xmlns:uro="https://www.geospatial.jp/iur/uro/3.2">'
            f'<gml:boundedBy><gml:Envelope srsName="http://www.opengis.net/def/crs/EPSG/0/6697" srsDimension="3">'
            f'<gml:lowerCorner>{s} {w} 0</gml:lowerCorner><gml:upperCorner>{n} {e} 10</gml:upperCorner></gml:Envelope></gml:boundedBy>'
            f'<core:cityObjectMember><bldg:Building gml:id="{GID}">'
            '<core:creationDate>2024-01-01</core:creationDate>'
            '<bldg:measuredHeight uom="m">10</bldg:measuredHeight>'
            '<bldg:storeysAboveGround>2</bldg:storeysAboveGround>'
            + _surface("GroundSurface", [(*c, 0.0) for c in corners]) + walls +
            '<uro:buildingID>bldg-1</uro:buildingID>'
            '</bldg:Building></core:cityObjectMember></core:CityModel>')


def make_city(base: Path, home: Path) -> Path:
    """The city's repository on this computer, standing in for GitHub's: every git under the temporary HOME reads
    https://github.com/ as a folder here (url.insteadOf in the git configuration the caller names in
    GIT_CONFIG_GLOBAL: HOME's .gitconfig, see Screens), so the hub's clone, the
    editors' fetch of the city's main and the screen's intake clone reach it, and nothing else. Returns the
    person's clone of the city (made as the setup screen makes it), with the intake's own bare clone beside the account's files."""
    owner = base / "github" / SAMPLE_CITY.split("/")[0]
    owner.mkdir(parents=True)
    up = fx.make_upstream(owner).rename(owner / SAMPLE_CITY.split("/")[1])
    (owner / (up.name + ".git")).symlink_to(up.name)
    (up / GML_PATH).write_text(building_gml(), encoding="utf-8")
    (up / "city/udx/bldg" / PICTURE).parent.mkdir(parents=True, exist_ok=True)
    (up / "city/udx/bldg" / PICTURE).write_bytes(JPEG_1PX)
    (up / "city/specification").mkdir(parents=True)
    (up / "city/specification/readme.txt").write_text("evidence\n", encoding="utf-8")
    (up / LOGO).write_bytes(PNG_1PX)
    declaration = json.loads((up / "4dcitygml.json").read_text(encoding="utf-8"))
    (up / "4dcitygml.json").write_text(json.dumps({**declaration, "logo": LOGO, "lang": "en"}), encoding="utf-8")
    fx.git(up, "add", ".")
    fx.git(up, "commit", "-q", "-m", "a building with walls")
    (home / ".gitconfig").write_text(f'[url "{(base / "github").as_posix()}/"]\n\tinsteadOf = https://github.com/\n', encoding="utf-8")
    clone = base / "clone"
    city = f"https://github.com/{SAMPLE_CITY}.git"
    subprocess.run(["git", "clone", "-q", city, str(clone)], check=True, capture_output=True)
    intake = home / ".citygml" / "intake" / SAMPLE_CITY.replace("/", "__")
    intake.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "clone", "-q", "--bare", "--no-tags", city, str(intake)], check=True, capture_output=True)
    return clone


def _serve(handler) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.serving = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)   # shutdown is seen at once
    server.serving.start()
    return server


class Screens:
    """The one server over one city, started in this process. `with Screens() as s:`.

    signed_in: alice's account is saved on this computer and chosen for the city (bob's is saved too);
    clone: the hub serves the clone (else it is in its first setup, the clone not yet made);
    sync: the hub starts as at a real start (the city's main fetched, the newer tools looked for)."""

    def __init__(self, *, signed_in: bool = True, clone: bool = True, sync: bool = False):
        self._signed_in, self._with_clone, self._sync = signed_in, clone, sync
        self._stack = contextlib.ExitStack()
        self.servers: dict = {}
        self.release: dict = {}       # GitHub's latest release of the tools as the update check reads it ({} none)
        self.sends_at_once = True     # the hub's sender sends the orders inside the call that wakes it; False: only when send_orders() is called

    # -- start and stop --
    def __enter__(self) -> "Screens":
        try:
            return self._enter()
        except BaseException:
            self._stack.close()
            raise

    def _enter(self) -> "Screens":
        stack = self._stack
        self.home = stack.enter_context(TempHome(city=SAMPLE_CITY))
        base = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        # every git of this server reads the temporary HOME's .gitconfig as its global file (the url rewrite
        # make_city writes), not the test session's empty one
        stack.enter_context(patch.dict("os.environ", {"GIT_CONFIG_GLOBAL": str(self.home / ".gitconfig")}))
        self.clone = make_city(base, self.home)
        # the newer tools: GitHub's release list and the launcher's fetch, stood in for
        stack.enter_context(patch.object(runtime, "fetch_releases", lambda url=None: dict(self.release)))
        stack.enter_context(patch.object(runtime, "fetch_latest_hub", lambda *a, **k: None))
        # GitHub: the kit's in-memory one, for the editors' send, the hub's lists and every REST call
        self.github = stack.enter_context(kit_github(attr.Repo, users=USERS))
        for token in ("tok-a", "tok-b"):
            self.github.users[token]["role"] = "write"     # of the city: the screen of the city's people is open to them
        from shared.gh_client import GitHub
        stack.enter_context(patch.object(hub.Hub, "kit_github", lambda _hub, token: GitHub(token, call=self.github.call, pause=0, sleep=lambda _s: None)))
        stack.enter_context(patch.object(runtime, "github_api", lambda path, token, method="GET", payload=None, timeout=30:
                                         self.github.call(path, token, method, payload)[:2]))
        # the hub's sender starts no thread here: a round runs where the test can see it has ended
        stack.enter_context(patch.object(hub.sender.Sender, "_start", lambda sender: sender.step() if self.sends_at_once else None))
        stack.callback(fresh_hub, hub)
        fresh_hub(hub)
        accounts.save_account("bob", "tok-b", 2)
        if self._signed_in:
            bind_account(SAMPLE_CITY, "alice", "tok-a", 1)
        hub.SESSION.start(self.clone if self._with_clone else None, SAMPLE_CITY, sync=self._sync)
        self._start("hub", hub.Handler)       # the one server: the hub with the editors mounted
        return self

    def _start(self, name: str, handler) -> None:
        server = _serve(handler)
        self.servers[name] = server
        self._stack.callback(server.server_close)
        self._stack.callback(server.shutdown)

    def __exit__(self, *exc):
        self._stack.close()
        return False

    def hub_session(self):
        """The hub's one session of this process (its hub, its account, its start's hooks)."""
        return hub.SESSION

    def send_orders(self) -> None:
        """One round of the hub's sender, as its worker runs it: every order of the clone is sent."""
        hub.SESSION.hub.sender.step()

    # -- addresses --
    def base(self, screen: str) -> str:
        """http://127.0.0.1:<port> of the server that holds the screen's pages."""
        return f"http://127.0.0.1:{self.servers[SERVER_OF.get(screen, screen)].server_address[1]}"

    def url(self, screen: str, route: str, **parts) -> str:
        return self.base(screen) + ROUTES[(screen, route)].format(**parts)

    def page_headers(self, screen: str, *, post: bool = False) -> dict:
        """What a page of the screen sends: its server as Host; a POST also its Origin and a JSON body
        (a same-origin GET carries a Referer, no Origin)."""
        base = self.base(screen)
        page = base + ROUTES[(screen, "page")]
        headers = {"Host": base.split("//", 1)[1]}
        if post:
            headers.update({"Origin": base, "Content-Type": "application/json"})
        else:
            headers["Referer"] = page
        return headers

    # -- requests --
    def raw(self, method: str, url: str, headers: dict, body: "bytes | None" = None) -> Answer:
        host_port = url.split("//", 1)[1].split("/", 1)[0]
        path = "/" + url.split("//", 1)[1].split("/", 1)[1] if "/" in url.split("//", 1)[1] else "/"
        conn = http.client.HTTPConnection(host_port, timeout=60)
        try:
            conn.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
            for name, value in headers.items():
                conn.putheader(name, value)
            if body is not None:
                conn.putheader("Content-Length", str(len(body)))
            conn.endheaders(body)
            r = conn.getresponse()
            return Answer(r.status, (r.headers.get("Content-Type") or "").split(";")[0].strip(), r.read())
        finally:
            conn.close()

    def get(self, screen: str, route: str, **parts) -> Answer:
        return self.raw("GET", self.url(screen, route, **parts), self.page_headers(screen))

    def post(self, screen: str, route: str, body: "dict | None" = None, **parts) -> Answer:
        return self.raw("POST", self.url(screen, route, **parts), self.page_headers(screen, post=True),
                        json.dumps({} if body is None else body).encode("utf-8"))

    def poll(self, screen: str, route: str, done, tries: int = 400, **parts):
        """GET a route until done(json) holds (a background job: no sleeping for time); its last answer."""
        for _ in range(tries):
            got = self.get(screen, route, **parts).json
            if done(got):
                return got
            threading.Event().wait(0.01)
        raise AssertionError(f"{screen} {route} did not reach the expected state: {got}")


# ---- what a page reads ----------------------------------------------------------------------------------
OPT_STR = (str, type(None))
OPT_INT = (int, type(None))
OPT_DICT = (dict, type(None))


def shape(value, expected: dict, where: str = "answer") -> None:
    """`value` is a JSON object holding every key of `expected` with a value of its type (a type or a tuple
    of types; a dict for a nested object checked the same way). Fails naming the key and what it held."""
    assert isinstance(value, dict), f"{where}: expected an object, got {type(value).__name__}: {value!r:.200}"
    for key, kind in expected.items():
        assert key in value, f"{where}: the key {key!r} is missing (keys: {sorted(value)})"
        if isinstance(kind, dict):
            shape(value[key], kind, f"{where}.{key}")
        else:
            assert isinstance(value[key], kind) and not (kind is int and isinstance(value[key], bool)), \
                f"{where}.{key}: expected {kind}, got {type(value[key]).__name__}: {value[key]!r:.200}"


def refused(answer: Answer, status: int, where: str) -> None:
    """An answer a page shows as a failure: the status and {"ok": false, "error": <text>}."""
    assert answer.status == status, f"{where}: expected HTTP {status}, got {answer.status}: {answer.body[:300]!r}"
    shape(answer.json, {"ok": bool, "error": str}, where)
    assert answer.json["ok"] is False and answer.json["error"], f"{where}: {answer.json}"


# ---- what cannot run here, stood in for at the program's own seams (one place to follow when they move) ----

@contextlib.contextmanager
def github_sign_in(token: str):
    """GitHub's device flow answers at once: a code for the person, then `token` on the first poll. Yields
    the addresses asked, in order (the device code's, then the token's)."""
    asked: list = []

    def form(url, fields, timeout=15):
        asked.append("device" if url == hub.session.DEVICE_CODE_URL else "token" if url == hub.session.ACCESS_TOKEN_URL else url)
        if url == hub.session.DEVICE_CODE_URL:
            return {"device_code": "dc", "user_code": "WDJB-MJHT", "verification_uri": "https://github.com/login/device",
                    "interval": 0, "expires_in": 60}
        return {"access_token": token}
    with patch.object(runtime, "post_form", form):
        yield asked


def without_client_id():
    """The tools carry no GitHub app id (preset.json): a new sign-in cannot start."""
    return patch.object(hub.session, "oauth_client_id", lambda: "")


def machine_sign_in(token: str):
    """This computer's GitHub CLI is signed in with `token`."""
    return patch.object(accounts, "machine_token", lambda run=None: token)


