# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The hub's screens over HTTP: what the setup, account, dashboard and settings pages read and send.

Every request goes through the address table of tests/screens_http.py with the headers a page of that
screen sends; the city's people's screen and the sends are in test_screens_http_send.py.
"""
from __future__ import annotations

import threading
import urllib.parse
from unittest.mock import patch

import pytest

from tests.machine import require

from tests.screens_http import (OPT_DICT, hub, OPT_STR, Screens, desktop, github_sign_in, machine_sign_in, refused, shape,
                                without_client_id)



@pytest.fixture(autouse=True)
def _git_installed():
    require("git")   # the hub's screens run git: missing, every test here fails

GITHUB_STATE = {"login": OPT_STR, "waiting": bool, "verifyUrl": str, "userCode": str, "clientId": bool, "error": OPT_STR}
SETUP_STATE = {**GITHUB_STATE, "accounts": list, "machine": OPT_DICT, "bound": OPT_STR, "legacy": OPT_DICT,
               "legacyReviewed": bool, "active": bool, "access": (bool, type(None)), "dest": str, "mode": str,
               "clone": {"done": bool, "gitAvailable": bool, "running": bool, "progress": OPT_DICT, "log": list,
                         "error": OPT_STR, "dest": OPT_STR}}
UPDATE = {"minHubOk": bool, "minHub": OPT_STR, "minHubFinal": bool, "checked": bool, "error": str, "available": bool,
          "latest": OPT_STR, "notesUrl": str, "fetch": {"state": str, "tag": OPT_STR, "message": str}}
LIST = {"ok": bool, "login": OPT_STR, "merged": int, "proposals": list, "issues": list,
        "badge": {"emoji": str, "name": str, "merged": int, "next": OPT_DICT}}


@pytest.fixture
def screens():
    with Screens() as s:
        yield s


@pytest.fixture
def first_setup():
    """The hub's first start for the city: an account chosen, no clone yet."""
    with Screens(clone=False) as s:
        yield s


@pytest.fixture
def no_account():
    """No account on this computer chosen for the city, no clone."""
    with Screens(signed_in=False, clone=False) as s:
        yield s


def html(answer, where):
    assert (answer.status, answer.type) == (200, "text/html"), f"{where}: {answer.status} {answer.type} {answer.body[:200]!r}"


# ---- before a clone: the setup screen ----

def test_before_a_clone_every_page_is_the_setup_screen_and_the_setup_state_says_so(no_account):
    s = no_account
    for route in ("page", "index", "settings_page", "status"):
        html(s.get("hub", route), f"GET {route} before a clone")
    state = s.get("hub", "setup_status").json
    shape(state, SETUP_STATE, "setup status")
    assert (state["mode"], state["active"], state["login"], state["chosen"]) == ("setup", False, None, False)
    assert state["accounts"] == ["bob"]


@pytest.mark.parametrize("route", ["refresh", "update_fetch", "shortcut", "restart"])
def test_before_a_clone_the_dashboards_actions_answer_409(first_setup, route):
    refused(first_setup.post("hub", route, {"tool": "attr_editor"}), 409, f"POST {route} before a clone")


def test_the_setup_screen_clones_the_city_and_the_hub_then_serves_it(first_setup):
    s = first_setup
    dest = s.home / "Documents" / "the city"
    assert s.post("hub", "setup_clone", {"dest": str(dest)}).json == {"ok": True}
    state = s.poll("hub", "setup_status", lambda j: j["active"] or j["clone"]["error"])
    assert state["clone"]["error"] is None and state["clone"]["done"] is True, state["clone"]
    status = s.get("hub", "status").json
    assert status["repo"] == str(dest.resolve())
    refused(s.post("hub", "setup_clone", {"dest": str(dest)}), 409, "a second clone")


def test_the_setup_screen_does_not_clone_before_an_account_is_chosen(no_account):
    refused(no_account.post("hub", "setup_clone", {}), 400, "clone without an account")
    assert no_account.get("hub", "setup_status").json["clone"]["done"] is False


def test_with_a_clone_but_no_account_the_start_page_is_the_account_screen():
    with Screens(signed_in=False) as s:
        html(s.get("hub", "page"), "GET / without an account")
        state = s.get("hub", "setup_status").json
        assert (state["mode"], state["active"], state["chosen"]) == ("account", True, False)


# ---- the account screen's choices ----

def test_a_new_sign_in_runs_the_device_flow_to_the_account(no_account):
    s = no_account
    with github_sign_in("tok-b") as asked:
        got = s.post("hub", "auth_start").json
        shape(got, {"ok": bool, "userCode": str, "verifyUrl": str}, "auth start")
        assert (got["ok"], got["userCode"]) == (True, "WDJB-MJHT")
        state = s.poll("hub", "setup_status", lambda j: j["login"] or j["error"])
    assert (state["login"], state["bound"], state["error"], state["waiting"]) == ("bob", "bob", None, False)
    assert asked == ["device", "token"]


def test_a_sign_in_that_cannot_start_says_why(no_account):
    with without_client_id():
        got = no_account.post("hub", "auth_start")
    assert got.status == 200
    shape(got.json, {"ok": bool, "error": str, "certificateReport": object}, "auth start without a client id")
    assert got.json["ok"] is False and got.json["error"]


def test_a_saved_account_is_chosen_and_an_unknown_one_is_refused(no_account):
    got = no_account.post("hub", "auth_use", {"login": "bob"}).json
    shape(got, {"ok": bool, "status": SETUP_STATE}, "auth use")
    assert (got["ok"], got["status"]["login"]) == (True, "bob")
    got = no_account.post("hub", "auth_use", {"login": "nobody"}).json
    assert got["ok"] is False and isinstance(got["error"], str) and got["error"]


def test_this_computers_github_sign_in_is_used_on_request(no_account):
    with machine_sign_in("tok-m"):
        got = no_account.post("hub", "auth_machine").json
    shape(got, {"ok": bool, "status": SETUP_STATE}, "auth machine")
    assert (got["ok"], got["status"]["login"]) == (True, "mach")


def test_the_old_sign_in_files_are_reviewed(no_account):
    got = no_account.post("hub", "auth_legacy", {"remove": False}).json
    shape(got, {"ok": bool, "removed": list, "status": SETUP_STATE}, "auth legacy")
    assert got["ok"] is True and got["status"]["legacyReviewed"] is True


# ---- settings ----

def test_the_settings_screen_reads_the_citys_values(screens):
    got = screens.get("hub", "settings").json
    shape(got, {"login": OPT_STR, "identity": {"name": str, "email": str}, "machineIdentity": {"name": str, "email": str},
                "update": {"available": bool, "fetch": {"state": str}, "latest": OPT_STR, "checked": bool, "error": str},
                "city": OPT_STR, "clone": OPT_STR, "hubTag": OPT_STR, "paths": {"tools": str, "config": str, "auth": str},
                "accounts": list}, "settings")
    assert (got["login"], got["clone"]) == ("alice", str(screens.clone))
    for row in got["accounts"]:
        shape(row, {"login": str, "name": str}, "settings.accounts[]")
    assert sorted(row["login"] for row in got["accounts"]) == ["alice", "bob"]


def test_disconnecting_drops_the_choice_and_with_delete_the_account(screens):
    assert screens.post("hub", "auth_disconnect", {}).json["ok"] is True
    state = screens.get("hub", "setup_status").json
    assert (state["chosen"], sorted(state["accounts"])) == (False, ["alice", "bob"])
    screens.post("hub", "auth_use", {"login": "alice"})
    assert screens.post("hub", "auth_disconnect", {"delete": True}).json["ok"] is True
    assert screens.get("hub", "setup_status").json["accounts"] == ["bob"]


def test_forgetting_the_city_keeps_the_saved_account(screens):
    assert screens.post("hub", "settings_forget", {}).json["ok"] is True
    state = screens.get("hub", "setup_status").json
    assert (state["chosen"], sorted(state["accounts"])) == (False, ["alice", "bob"])


def test_a_saved_account_is_deleted_and_a_nameless_delete_is_refused(screens):
    assert screens.post("hub", "accounts_delete", {"login": "bob"}).json["ok"] is True
    assert [row["login"] for row in screens.get("hub", "settings").json["accounts"]] == ["alice"]
    refused(screens.post("hub", "accounts_delete", {}), 400, "delete without a login")


# ---- the dashboard ----

@pytest.mark.parametrize("screen, route", [("hub", "page"), ("hub", "index"), ("hub", "settings_page"), ("city", "page"), ("city", "viewer")])
def test_the_hubs_pages_are_served(screens, screen, route):
    html(screens.get(screen, route), f"GET {screen} {route}")


def test_an_unknown_path_is_404(screens):
    refused(screens.get("hub", "missing"), 404, "an unknown path")


def test_the_dashboard_status(screens):
    got = screens.get("hub", "status").json
    shape(got, {"github": GITHUB_STATE, "account": OPT_STR, "gitUser": str, "gitEmail": str, "nwo": OPT_STR, "repo": str,
                "branch": str, "sync": OPT_DICT, "hubTag": OPT_STR, "issuesUrl": str}, "status")
    assert (got["account"], got["github"]["login"], got["repo"], got["branch"]) == ("alice", "alice", str(screens.clone), "main")


def test_the_update_band_before_any_check(screens):
    got = screens.get("hub", "update").json
    shape(got, UPDATE, "update")
    assert (got["available"], got["fetch"]["state"], got["minHubOk"]) == (False, "idle", True)


def test_a_newer_release_is_announced_and_fetched_on_request():
    s = Screens(sync=True)
    s.release = {"tag_name": "hub-v99.0.0", "html_url": "https://github.com/4dcitygml/tools/releases/tag/hub-v99.0.0"}
    with s:
        got = s.poll("hub", "update", lambda j: j["checked"])
        assert (got["available"], got["latest"], got["error"]) == (True, "hub-v99.0.0", ""), got
        s.post("hub", "update_fetch", {})
        got = s.poll("hub", "update", lambda j: j["fetch"]["state"] != "running")
        assert got["fetch"] == {"state": "done", "tag": "hub-v99.0.0", "message": ""}
        assert s.poll("hub", "status", lambda j: (j["sync"] or {}).get("state") not in (None, "pending", "running"))["sync"]["state"] == "up-to-date"


def test_an_opened_dashboard_checks_again_only_when_the_last_check_is_old():
    s = Screens(sync=True)
    s.release = {"tag_name": "hub-v99.0.0", "html_url": ""}
    with s:
        assert s.poll("hub", "update", lambda j: j["checked"])["latest"] == "hub-v99.0.0"
        s.release = {"tag_name": "hub-v100.0.0", "html_url": ""}
        asked = hub.SESSION._update_asked
        shape(s.get("hub", "update_opened").json, UPDATE, "update opened")
        assert hub.SESSION._update_asked == asked, "a dashboard opened soon after the last check started another check"
        hub.SESSION._update_asked = asked - hub.session.UPDATE_RECHECK - 1      # the last check is older than the limit
        s.get("hub", "update_opened")
        got = s.poll("hub", "update", lambda j: j["latest"] == "hub-v100.0.0")
        assert (got["latest"], got["available"]) == ("hub-v100.0.0", True), f"an old check was not made again: {got}"


def test_stop_answers_then_ends_the_one_server(screens):
    assert screens.post("hub", "stop", {}).json == {"ok": True}
    serving = screens.servers["hub"].serving
    serving.join(timeout=10)
    assert not serving.is_alive(), "POST /api/stop answered, but the server still serves after 10 s"


def test_restart_answers_then_waits_for_the_send_and_ends_the_one_server(screens):
    # the test holds the clone's lock as a running send does; the restart enters it only after the send let go
    real, entered = hub.git_sync.clone_lock, threading.Event()

    def lock(root):
        entered.set()
        return real(root)
    serving = screens.servers["hub"].serving
    try:
        with patch.object(hub.git_sync, "clone_lock", lock):
            with real(hub.SESSION.hub.root):
                got = screens.post("hub", "restart", {}).json
                shape(got, {"ok": bool, "waiting": str, "restarting": str, "failed": str}, "restart")
                assert entered.wait(10), "POST /api/restart answered, but no thread asked for the clone's lock within 10 s"
                assert serving.is_alive() and not hub.RESTART.is_set(), "the server ended while a send held the clone's lock"
            serving.join(timeout=10)
        assert not serving.is_alive(), "the send let go of the clone's lock, but the server still serves after 10 s"
        assert hub.RESTART.is_set(), "the server ended, but main() was not told to start the launcher again"
    finally:
        hub.RESTART.clear()


def test_a_fetch_with_no_newer_release_known_fails_at_once(screens):
    got = screens.post("hub", "update_fetch", {}).json
    shape(got, {"ok": bool, "fetch": {"state": str, "tag": OPT_STR, "message": str}}, "update fetch")
    assert got["fetch"]["state"] == "failed"


def test_the_chooser_offers_the_two_editors_and_their_pages_open(screens):
    page = screens.get("chooser", "page")
    assert (page.status, page.type) == (200, "text/html")
    for url in ("/attr/", "/tex/"):                                          # the hub's tools, handed to the chooser
        assert f'"url": "{url}"' in page.body.decode("utf-8"), f"the chooser does not offer {url}"
        address = urllib.parse.urljoin(screens.url("hub", "page"), url)
        served = screens.raw("GET", address, screens.page_headers("hub"))
        assert (served.status, served.type) == (200, "text/html"), f"the tool {address} answered {served.status}"


def test_the_proposal_list_of_an_account_with_none(screens):
    for got in (screens.get("hub", "contributions").json, screens.post("hub", "refresh", {}).json):
        shape(got, LIST, "contributions")
        assert (got["ok"], got["login"], got["proposals"], got["merged"]) == (True, "alice", [], 0)


def test_the_proposal_list_without_an_account_says_so():
    with Screens(signed_in=False) as s:
        got = s.get("hub", "contributions").json
    shape(got, {**LIST, "reason": str}, "contributions without an account")
    assert (got["ok"], got["login"]) == (False, None)


def test_the_screen_of_the_citys_people_is_offered_to_its_people_only(screens):
    assert screens.get("hub", "screen_permission").json == {"ok": True, "canReview": True}
    screens.github.users["tok-a"]["role"] = "read"
    assert screens.get("hub", "screen_permission").json == {"ok": True, "canReview": False}


def test_a_desktop_launcher_is_made_for_the_city(screens):
    made = []

    def create(dest_dir, display_name, city, logo=None):
        made.append((display_name, city, logo is not None))
        return screens.home / "Desktop" / f"{display_name}.app"

    def cannot(*_args, **_kw):
        raise OSError("no desktop")
    with desktop(create):
        got = screens.post("hub", "shortcut", {}).json
    shape(got, {"ok": bool, "name": str, "path": str}, "shortcut")
    assert made == [("sample-tokyo-station", "4dcitygml/sample-tokyo-station", True)]
    with desktop(cannot):
        refused(screens.post("hub", "shortcut", {}), 400, "a launcher that cannot be made")


# ---- requests from elsewhere ----

GUARDED = [("hub", "status", "refresh"), ("attr", "status", "preview"), ("tex", "status", "preview")]


@pytest.mark.parametrize("screen, get_route, post_route", GUARDED)
def test_a_request_of_another_site_is_refused(screens, screen, get_route, post_route):
    s = screens
    get_url, post_url, body = s.url(screen, get_route), s.url(screen, post_route), b"{}"
    port = s.base(screen).rsplit(":", 1)[1]
    assert s.raw("GET", get_url, {**s.page_headers(screen), "Host": f"localhost:{port}"}).status == 200
    refused(s.raw("GET", get_url, {**s.page_headers(screen), "Host": f"evil.example:{port}"}), 403, "a foreign Host")
    refused(s.raw("GET", get_url, {**s.page_headers(screen), "Origin": "http://evil.example"}), 403, "a foreign Origin")
    post = s.page_headers(screen, post=True)
    refused(s.raw("POST", post_url, {**post, "Origin": "http://evil.example"}, body), 403, "a POST of another site")
    refused(s.raw("POST", post_url, {k: v for k, v in post.items() if k != "Origin"}, body), 403, "a POST without Origin or Referer")
    refused(s.raw("POST", post_url, {**post, "Content-Type": "text/plain"}, body), 403, "a POST that is not JSON")
    referer = {**{k: v for k, v in post.items() if k != "Origin"}, "Referer": s.url(screen, "page")}
    assert s.raw("POST", post_url, referer, body).status != 403, "a POST of the screen's own page (Referer) was refused"
