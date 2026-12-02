# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Tests of the access to GitHub: a rate limit is waited out, and what creates something
is not sent a second time.
"""
from __future__ import annotations

import email.utils
import http.client
import os
import sys

import pytest

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]      # the tests, the kit

from shared import gh_client  # noqa: E402
from intake_world import REPO, Intake  # noqa: E402
from test_handover import refused  # noqa: E402



def test_a_rate_limit_is_waited_out():
    w = Intake()
    slept: list = []
    patient = w.client("t-ann")
    patient.sleep = slept.append
    w.hub.limited = 2
    assert patient.rest("GET", "/user")["login"] == "ann" and slept == [7, 7]
    w.hub.limited = 9                                   # it does not go on for ever
    refused(lambda: patient.rest("GET", "/user"), "rate limit")


def test_what_creates_something_is_not_sent_twice():
    w = Intake()
    calls: list = []

    def lost(path, token, method="GET", payload=None):
        calls.append(method)
        raise ConnectionError("no answer")
    unlucky = w.client("t-ann")
    unlucky.call = lost
    refused(lambda: unlucky.rest("POST", f"/repos/{REPO}/issues", {"title": "x", "body": "y"}), "connection")
    assert calls == ["POST"]                                    # the first may have arrived: a second would make two issues
    refused(lambda: unlucky.rest("GET", "/user"), "connection")
    assert calls == ["POST"] + ["GET"] * 5


def test_whatever_breaks_on_the_way_is_this_clients_error():
    import http.client
    w = Intake()
    calls: list = []
    for broken in (http.client.IncompleteRead(b""), http.client.BadStatusLine("x"), http.client.RemoteDisconnected("closed")):
        unlucky = w.client("t-ann")                     # one client is one action: its waits add up
        def lost(path, token, method="GET", payload=None, broken=broken):
            calls.append(method)
            raise broken
        unlucky.call = lost
        del calls[:]
        try:
            unlucky.rest("POST", f"/repos/{REPO}/issues", {"title": "x", "body": "y"})
            raise AssertionError("no error")
        except gh_client.GitHubError as told:
            assert "connection failed" in str(told) and told.unanswered and calls == ["POST"]     # not known whether it arrived
        unlucky = w.client("t-ann")
        unlucky.call = lost
        refused(lambda: unlucky.rest("GET", "/user"), "connection")
        assert calls == ["POST"] + ["GET"] * 5

    def no_address(path, token, method="GET", payload=None):
        calls.append(path)
        raise http.client.InvalidURL("URL can't contain control characters")
    unlucky.call = no_address
    del calls[:]
    refused(lambda: unlucky.rest("GET", "/repos/owner/na me"), "not an address GitHub can be asked: '/repos/owner/na me'")
    assert calls == ["/repos/owner/na me"]                              # never sent, so not tried again


def test_an_answer_that_sends_a_write_elsewhere_is_not_a_success():
    import urllib.request
    w = Intake()
    moved = w.client("t-ann")
    moved.call = lambda path, token, method="GET", payload=None: (301, {"message": "Moved Permanently"}, {})
    for write in (lambda: moved.rest("POST", f"/repos/{REPO}/issues", {"title": "x"}), lambda: moved.comment(REPO, 1, "x"),
                  lambda: moved.gql("mutation{x}")):
        try:
            write()
            raise AssertionError("a 301 was taken for the answer to a write")
        except gh_client.GitHubError as told:
            assert told.status == 301 and "Moved Permanently" in str(told) and not told.unanswered     # GitHub answered: not done
    asked = lambda method: urllib.request.Request("https://api.example.invalid/repos/a/b/issues", method=method, data=b"{}")   # noqa: E731
    stays = gh_client._WritesStay()                                     # and the transport does not follow it with a GET of its own
    assert all(stays.redirect_request(asked(method), None, 302, "Found", {}, "https://example.invalid/elsewhere") is None
               for method in ("POST", "PATCH", "DELETE"))
    assert stays.redirect_request(asked("GET"), None, 302, "Found", {}, "https://api.example.invalid/elsewhere").full_url.endswith("/elsewhere")


def test_the_connection_is_verified_by_the_one_owner_and_redirects_stay(monkeypatch):
    """Every request goes over the context of `https_context` (the owner the product reads too),
    through an opener with `_WritesStay`. Nothing is sent: the connection is stood in for."""
    import ssl
    import urllib.error
    import urllib.request
    made = ssl.create_default_context()
    monkeypatch.setattr(gh_client, "https_context", lambda: made, raising=False)
    openers, contexts = [], []
    build = urllib.request.build_opener
    monkeypatch.setattr(urllib.request, "build_opener", lambda *handlers: openers.append(build(*handlers)) or openers[-1])

    class NotSent:                                  # http.client.HTTPSConnection, as urllib makes it
        debuglevel = 0

        def __init__(self, host, **kw):
            contexts.append(kw.get("context"))

        def request(self, *args, **kw):
            raise OSError("not sent in a test")

        def __getattr__(self, name):
            return lambda *args, **kw: None
    monkeypatch.setattr(http.client, "HTTPSConnection", NotSent)
    try:
        gh_client.http_call("/user", "secret")
        raise AssertionError("no error")
    except urllib.error.URLError as told:
        assert "not sent in a test" in str(told)
    assert contexts == [made]
    assert len(openers) == 1 and any(isinstance(handler, gh_client._WritesStay) for handler in openers[0].handlers)


def test_the_token_does_not_follow_an_answer_to_another_host(monkeypatch):
    import io
    import urllib.error
    import urllib.request
    stays = gh_client._WritesStay()
    ask = urllib.request.Request("https://api.example.invalid/repos/a/b", headers={"Authorization": "Bearer secret"})
    for elsewhere in ("https://evil.example.invalid/repos/a/b", "http://api.example.invalid/repos/a/b", "https://api.example.invalid:8443/x"):
        assert stays.redirect_request(ask, None, 302, "Found", {}, elsewhere) is None, elsewhere      # another host, or no longer https
    followed = stays.redirect_request(ask, None, 301, "Moved", {}, "https://api.example.invalid/repositories/7")
    assert followed.get_header("Authorization") == "Bearer secret"                         # the same host: a renamed repository

    def not_followed(req, timeout=None):                # what urllib does when the handler gives no request to go on with
        raise urllib.error.HTTPError(req.full_url, 302, "Found", {"Location": "https://evil.example.invalid/x"}, io.BytesIO(b""))
    monkeypatch.setattr(gh_client, "_open", not_followed)
    status, data, heads = gh_client.http_call("/repos/a/b", "secret")
    assert status == 302 and "https://evil.example.invalid/x" in data["message"] and "the token goes to no other host" in data["message"]
    gh = gh_client.GitHub("secret", sleep=lambda _seconds: None)
    refused(lambda: gh.rest("GET", "/repos/a/b"), "302 GitHub sends this request to another address (https://evil.example.invalid/x)")


def test_a_repository_that_is_not_owner_and_name_is_said_in_a_sentence():
    w = Intake()
    for wrong in ("owner", "owner/", "/name", "owner/name/more", "/"):
        refused(lambda: w.ann.gql("query{x}", wrong), f"not a repository's name (owner/name): {wrong!r}")
    assert w.hub.writes == 0


def _scripted(answers: list, seen: list):
    """A `call` that gives the answers in turn (an Exception is raised) and notes what was asked."""
    def call(path, token, method="GET", payload=None):
        seen.append((method, path, (payload or {}).get("query", "")[:8]))
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer
    return call


def test_an_answer_that_is_not_json_is_an_error_with_a_sentence_and_ends_no_listing():
    import urllib.request
    w = Intake()
    seen: list = []
    cut = w.client("t-ann")
    cut.call = _scripted([(200, gh_client.NOT_JSON, {})] * 15, seen)
    refused(lambda: cut.rest("GET", "/user"), "not JSON")
    cut = w.client("t-ann")                             # one client is one action: its waits add up
    cut.call = _scripted([(200, gh_client.NOT_JSON, {})] * 15, seen)
    refused(lambda: list(cut.pages("/repos/a/b/issues/1/comments")), "not JSON")        # a listing is never ended as if whole
    cut.call = _scripted([(200, gh_client.NOT_JSON, {})], seen)
    refused(lambda: cut.rest("PATCH", "/repos/a/b/issues/1", {"state": "closed"}), "not JSON")    # a write: done, and not retried
    assert [m for m, _p, _q in seen].count("PATCH") == 1

    class Answer:                                   # what http_call reads: a 200 whose body is cut
        status, headers = 200, {}
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b'{"login": "an'
    original = gh_client._open
    gh_client._open = lambda req, timeout: Answer()
    try:
        assert gh_client.http_call("/user", "t")[1] is gh_client.NOT_JSON
    finally:
        gh_client._open = original


def test_a_read_is_tried_again_after_a_bad_gateway_or_a_reset_and_a_write_never():
    w = Intake()
    for query in ("query{x}", None):                                # a GraphQL query, and a GET
        seen: list = []
        slept: list = []
        flaky = w.client("t-ann")
        flaky.sleep = slept.append
        flaky.call = _scripted([(502, {"message": "Bad Gateway"}, {}), (504, {}, {}), ConnectionResetError("reset"), (200, {"data": {"x": 1}, "login": "ann"}, {})], seen)
        got = flaky.gql(query) if query else flaky.rest("GET", "/user")
        assert got and len(seen) == 4 and len(slept) == 3
    for write in (lambda g: g.rest("PATCH", "/repos/a/b/issues/1", {"x": 1}), lambda g: g.rest("DELETE", "/repos/a/b/git/refs/heads/x"),
                  lambda g: g.rest("PUT", "/repos/a/b/pulls/1/merge", {}), lambda g: g.gql("mutation{x}"), lambda g: g.rest("POST", "/repos/a/b/pulls", {})):
        for answer in ((503, {"message": "Service Unavailable"}, {}), ConnectionResetError("reset")):
            seen = []
            flaky = w.client("t-ann")
            flaky.call = _scripted([answer, (200, {"data": {}}, {})], seen)
            try:
                write(flaky)
                raise AssertionError("a write was sent again")
            except gh_client.GitHubError as told:
                assert len(seen) == 1 and told.unanswered, (answer, len(seen))      # whether it arrived is not known
    seen = []
    always = w.client("t-ann")
    always.call = _scripted([(502, {"message": "Bad Gateway"}, {})] * 9, seen)
    refused(lambda: always.rest("GET", "/user"), "502 Bad Gateway")
    assert len(seen) == 5                                          # bounded


class _Clock:
    """The tests' clock and sleep: a sleep moves the clock on and is written down; nothing really waits."""
    def __init__(self):
        self.now, self.slept = 1_800_000_000.0, []

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds

    def time(self):
        return self.now


def _answering(*answers, **options):
    """A client whose requests get `answers` (status, headers) in turn; (client, clock, the methods asked). A client of
    the tools (LONGEST_WAIT) unless `longest` is given (None: a workflow's)."""
    options.setdefault("longest", gh_client.LONGEST_WAIT)
    clock, asked, left = _Clock(), [], list(answers)

    def call(path, token, method="GET", payload=None):
        asked.append(method)
        status, heads = left.pop(0)
        return status, ({"login": "ann", "number": 1} if status < 300 else {"message": "slow down"}), heads
    return gh_client.GitHub("t", call=call, sleep=clock.sleep, clock=clock.time, **options), clock, asked


def test_a_pause_asked_in_seconds_as_a_date_or_until_the_reset_is_kept():
    gh, clock, _ = _answering((429, {"retry-after": "7"}), (200, {}))
    assert gh.rest("GET", "/user")["login"] == "ann" and clock.slept == [7.0]
    gh, clock, _ = _answering((429, {"retry-after": email.utils.formatdate(_Clock().now + 30, usegmt=True)}), (200, {}))
    assert gh.rest("GET", "/user")["login"] == "ann" and clock.slept == [30.0]
    gh, clock, _ = _answering((403, {"x-ratelimit-remaining": "0", "x-ratelimit-reset": str(int(_Clock().now) + 20)}), (200, {}))
    assert gh.rest("GET", "/user")["login"] == "ann" and clock.slept == [20.0]
    gh, clock, _ = _answering((429, {"retry-after": "soon"}), (200, {}))      # unreadable: GitHub's documented minute
    assert gh.rest("GET", "/user")["login"] == "ann" and clock.slept == [60.0]


def test_one_action_waits_at_most_a_minute_in_all_then_stops_and_asks_nothing_more():
    gh, clock, asked = _answering((429, {"retry-after": "61"}))
    try:
        gh.rest("GET", "/user")
        raise AssertionError("a pause past the limit was waited")
    except gh_client.GitHubBusy as exc:
        assert isinstance(exc, gh_client.GitHubError) and exc.status == 429 and not exc.unanswered
    assert clock.slept == [] and asked == ["GET"]
    gh, clock, asked = _answering((429, {"retry-after": "40"}), (429, {"retry-after": "30"}), (200, {}))
    refused(lambda: gh.rest("GET", "/user"), "slow down")
    assert clock.slept == [40.0] and asked == ["GET", "GET"]
    refused(lambda: gh.rest("GET", "/user"), "slow down")                   # the action has stopped: nothing is asked
    assert asked == ["GET", "GET"]


def test_the_pause_between_writes_counts_toward_the_minute():
    gh, clock, asked = _answering((201, {}), (201, {}), (201, {}), pause=30)
    gh.rest("POST", f"/repos/{REPO}/issues", {"title": "x"})
    gh.rest("POST", f"/repos/{REPO}/issues", {"title": "y"})
    refused(lambda: gh.rest("POST", f"/repos/{REPO}/issues", {"title": "z"}), "slow down")
    assert clock.slept == [30.0, 30.0] and asked == ["POST", "POST"]


def test_a_check_that_is_not_asked_again_still_keeps_a_pause_github_asks_for():
    gh, clock, asked = _answering((429, {"retry-after": "3"}), (200, {}), again=False)
    assert gh.rest("GET", "/user")["login"] == "ann" and clock.slept == [3.0]
    gh, clock, asked = _answering((502, {}), again=False)
    refused(lambda: gh.rest("GET", "/user"), "502")
    assert clock.slept == [] and asked == ["GET"]


def test_every_request_names_the_tools_and_one_timeout(monkeypatch):
    seen = {}

    def opened(req, timeout):
        seen.update(agent=req.get_header("User-agent"), timeout=timeout)
        raise ConnectionError("no network in a test")
    monkeypatch.setattr(gh_client, "_open", opened)
    with pytest.raises(ConnectionError):
        gh_client.exchange("https://example.invalid/x")
    assert seen == {"agent": "4dcitygml-tools", "timeout": gh_client.TIMEOUT}


def test_a_workflows_client_has_no_limit_and_waits_a_minute_for_a_spent_limit_as_before():
    gh, clock, _ = _answering((429, {"retry-after": "120"}), (429, {"retry-after": "90"}), (200, {}), longest=None)
    assert gh.rest("GET", "/user")["login"] == "ann" and clock.slept == [120.0, 90.0]
    reset = str(int(_Clock().now) + 1800)
    gh, clock, _ = _answering((403, {"x-ratelimit-remaining": "0", "x-ratelimit-reset": reset}), (200, {}), longest=None)
    assert gh.rest("GET", "/user")["login"] == "ann" and clock.slept == [60.0]
    gh, clock, _ = _answering((403, {"x-ratelimit-remaining": "0", "x-ratelimit-reset": reset}))     # the tools: stop at once
    refused(lambda: gh.rest("GET", "/user"), "slow down")
    assert clock.slept == []
