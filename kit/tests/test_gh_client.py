# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Tests of the access to GitHub: a rate limit is waited out, and what creates something
is not sent a second time.
"""
from __future__ import annotations

import http.client
import os
import sys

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
    unlucky = w.client("t-ann")
    for broken in (http.client.IncompleteRead(b""), http.client.BadStatusLine("x"), http.client.RemoteDisconnected("closed")):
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
