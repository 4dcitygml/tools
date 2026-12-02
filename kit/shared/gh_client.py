# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""A small GitHub client for the kit: REST, GraphQL, pages, pauses and retries.

`exchange` is the one place that reaches GitHub, for the product's tools too (its
device sign-in and release check): how a connection is verified (`https_context`),
the name the tools give (USER_AGENT) and how long one request may take (TIMEOUT).
`call(path, token, method, payload) -> (status, data, headers)` is the API's request on
it; tests pass the fake's `call` instead. A caller may cap the waits of one action (a
pause GitHub asks for, a pause between writes, a pause before a read is asked again):
past `longest` seconds in all the action stops with GitHubBusy. The tools pass
LONGEST_WAIT; the city's workflows pass nothing and wait as long as GitHub asks.
Standard library only.
"""
from __future__ import annotations

import email.utils
import http.client
import json
import os
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.github.com"
USER_AGENT = "4dcitygml-tools"
TIMEOUT = 60         # seconds one request may take: a send puts up to a part's full text into one request
LONGEST_WAIT = 60    # seconds one action of the tools waits for GitHub in all; beyond that it stops (GitHubBusy), kind to GitHub
MACOS_CA_FILE = "/etc/ssl/cert.pem"
MAIL_WAIT = 120      # seconds a text must stand before GitHub writes its mail: before data goes in, before a deletion


class _NotJson:
    """What `http_call` gives as the data of an answer whose body was there and could not be read as JSON (cut, or not JSON)."""
    def __repr__(self) -> str:
        return "NOT_JSON"


NOT_JSON = _NotJson()
TRIES = 5            # how often a read is asked at most: GET and GraphQL queries only, after a reset, a bad gateway (502, 503, 504) or an unreadable answer
_AGAIN = (502, 503, 504)


class GitHubError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(f"{status} {message}")
        self.status = status
        # No answer of GitHub's own (no connection, or a server that failed): whether the request was carried out is not known.
        self.unanswered = status == 0 or status >= 500


class GitHubBusy(GitHubError):
    """GitHub asked for a pause that would take this action past the waiting its caller allows: it stops here, and the
    client asks nothing more. A GitHubError, so every caller's path for a failed request takes it; screens may name it."""
    def __init__(self, longest: float = LONGEST_WAIT):
        super().__init__(429, f"GitHub asked us to slow down; this action waits at most {longest:.0f} s, so it stopped here")


class _WritesStay(urllib.request.HTTPRedirectHandler):
    """A request that writes is not sent on to another address: urllib would ask there with
    GET and give that answer for the write's. And no request is sent on to another host:
    urllib would take the token along. The 3xx itself comes back, and is an error."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        place = lambda url: urllib.parse.urlsplit(url)[:2]      # noqa: E731  (scheme, host and port)
        if req.get_method() not in ("GET", "HEAD") or place(newurl) != place(req.full_url):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def https_context() -> ssl.SSLContext:
    """Keep Python's verified TLS; supply macOS roots when its default store is empty.

    python.org installations can have no CA file until a separate setup script is
    run. macOS already ships a root bundle, independently of that Python install.
    Never modify the user's files or SSL globals, retry insecurely, or override an
    explicit SSL_CERT_FILE / SSL_CERT_DIR. A configured lazy CA directory also
    remains authoritative. This is the OS root bundle, not the user's Keychain.
    """
    return load_macos_roots(ssl.create_default_context())


def load_macos_roots(context: ssl.SSLContext) -> ssl.SSLContext:
    if (sys.platform == "darwin"
            and not os.environ.get("SSL_CERT_FILE")
            and not os.environ.get("SSL_CERT_DIR")
            and not context.cert_store_stats()["x509_ca"]
            and not ssl.get_default_verify_paths().capath):
        try:
            context.load_verify_locations(cafile=MACOS_CA_FILE)
        except (OSError, ssl.SSLError):
            raise ssl.SSLCertVerificationError("The macOS root certificate bundle could not be loaded") from None
    return context


def _open(req, timeout):
    return urllib.request.build_opener(_WritesStay, urllib.request.HTTPSHandler(context=https_context())).open(req, timeout=timeout)


def exchange(url: str, method: str = "GET", headers=None, body: "bytes | None" = None) -> "tuple[int, bytes, dict]":
    """One HTTPS exchange with GitHub -> (status, body bytes, headers with lower-case names). An HTTP error status is
    returned, not raised; being unable to reach the host raises URLError / OSError."""
    req = urllib.request.Request(url, data=body, method=method, headers={"User-Agent": USER_AGENT, **(headers or {})})
    try:
        with _open(req, timeout=TIMEOUT) as res:
            status, raw, head = res.status, res.read(), res.headers
    except urllib.error.HTTPError as exc:
        status, raw, head = exc.code, exc.read() or b"", exc.headers or {}
    return status, raw, {k.lower(): v for k, v in dict(head).items()}


def http_call(path: str, token: str, method: str = "GET", payload=None) -> "tuple[int, object, dict]":
    """A request of GitHub's API: `path` under API, or a whole address of it (the release check's may be set)."""
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    if payload is not None:
        headers["Content-Type"] = "application/json"
    status, raw, heads = exchange(path if "://" in path else API + path, method, headers,
                                  None if payload is None else json.dumps(payload).encode("utf-8"))
    try:
        data = json.loads(raw.decode("utf-8")) if raw else None
    except ValueError:
        data = NOT_JSON
    if 300 <= status < 400:              # not followed (_WritesStay): say so, and where it pointed
        data = {"message": f"GitHub sends this request to another address ({heads.get('location', 'not named')}); it is not "
                           "followed: a write is not sent twice, and the token goes to no other host"}
    return status, data, heads


class GitHub:
    """One client for one action (a send, a screen's step, a look): its waits add up (`waited`), to at most `longest`
    seconds when the caller gives it (the tools: LONGEST_WAIT), else without a limit.
    `again=False`: a read is not asked again after a failed connection or a bad gateway (a check the screen repeats itself);
    a pause GitHub asks for is kept all the same. `sleep` and `clock` are the tests' seams."""
    def __init__(self, token: str, call=http_call, pause: float = 1.0, sleep=time.sleep, clock=time.time, again: bool = True,
                 longest: "float | None" = None):
        self.token, self.call, self.pause, self.sleep, self.clock, self.again = token, call, pause, sleep, clock, again
        self.longest = longest
        self.headers: dict = {}
        self.waited, self.busy = 0.0, False

    def _wait(self, seconds: float) -> None:
        """Every wait of the action: GitHubBusy instead, when it would take the action past `longest`, and from then on."""
        seconds = max(0.0, seconds)
        if self.busy or (self.longest is not None and self.waited + seconds > self.longest):
            self.busy = True
            raise GitHubBusy(self.longest)
        self.waited += seconds
        self.sleep(seconds)

    def _asked_pause(self) -> float:
        """The pause GitHub asks for: `retry-after` in seconds or as an HTTP date; else, with no requests left, until
        `x-ratelimit-reset` when the action has a limit (one without waits a minute, as the workflows always did); else a
        minute (GitHub's documented advice for a secondary limit)."""
        after = (self.headers.get("retry-after") or "").strip()
        if after.isdigit():
            return float(after)
        try:
            if after:
                return email.utils.parsedate_to_datetime(after).timestamp() - self.clock()
            if self.headers.get("x-ratelimit-remaining") == "0" and self.longest is not None:
                return float(self.headers["x-ratelimit-reset"]) - self.clock()
        except (KeyError, TypeError, ValueError):
            pass
        return 60.0

    @staticmethod
    def _is_read(method: str, path: str, payload) -> bool:
        """A request that asks and changes nothing: only these are sent again when the answer did not come or is not usable."""
        return method == "GET" or (path == "/graphql" and not (payload or {}).get("query", "").lstrip().startswith("mutation"))

    def _send(self, method: str, path: str, payload=None):
        read = self._is_read(method, path, payload) and self.again
        if self.busy:
            raise GitHubBusy(self.longest)
        for attempt in range(TRIES):
            last = attempt == TRIES - 1
            try:
                status, data, self.headers = self.call(path, self.token, method, payload)
            except http.client.InvalidURL as exc:           # never sent: a repository's name that is no part of an address
                raise ValueError(f"not an address GitHub can be asked: {path!r}") from exc
            except (urllib.error.URLError, OSError, http.client.HTTPException) as exc:
                # a write is not sent again: the first may have arrived
                if last or not read:
                    raise GitHubError(0, f"connection failed: {exc}") from exc
                self._wait(5 * (attempt + 1))
                continue
            # GitHub says in its headers when a limit was met; a refusal for lack of permission is not retried
            if status in (403, 429) and not last and (self.headers.get("retry-after") or self.headers.get("x-ratelimit-remaining") == "0"):
                self._wait(self._asked_pause())
                continue
            if (status in _AGAIN or (200 <= status < 300 and data is NOT_JSON)) and read and not last:
                self._wait(5 * (attempt + 1))
                continue
            if not 200 <= status < 300:                     # a 3xx too: what was asked was not done
                raise GitHubError(status, str(data.get("message", "")) if isinstance(data, dict) else "the request was not carried out")
            if data is NOT_JSON:                            # carried out, and what came back cannot be read: never taken for "nothing"
                raise GitHubError(status, "GitHub's answer is not JSON (it may be cut): what it said is not known")
            return data
        raise GitHubError(0, "no answer")

    def rest(self, method: str, path: str, payload=None):
        if method != "GET":
            self._wait(self.pause)           # many writes in a row get the connection cut
        return self._send(method, path, payload)

    def pages(self, path: str):
        """Every item of a list endpoint, page after page."""
        page = 1
        while True:
            items = self._send("GET", f"{path}{'&' if '?' in path else '?'}per_page=100&page={page}") or []
            yield from items
            if len(items) < 100:
                return
            page += 1

    def comment(self, repo: str, number: int, body: str) -> dict:
        return self.rest("POST", f"/repos/{repo}/issues/{number}/comments", {"body": body})

    def comments(self, repo: str, number: int):
        """Every comment on an issue."""
        return self.pages(f"/repos/{repo}/issues/{number}/comments")

    def gql(self, query: str, repo: "str | None" = None, **variables):
        """`repo` (owner/name) fills the query's $owner and $name."""
        if repo:
            variables["owner"], _, variables["name"] = repo.partition("/")
            if not variables["owner"] or not variables["name"] or "/" in variables["name"]:
                raise ValueError(f"not a repository's name (owner/name): {repo!r}")
        if query.lstrip().startswith("mutation"):
            self._wait(self.pause)
        out = self._send("POST", "/graphql", {"query": query, "variables": variables}) or {}
        if out.get("errors"):
            first = out["errors"][0]
            raise GitHubError({"FORBIDDEN": 403, "NOT_FOUND": 404}.get(first.get("type"), 422), str(first.get("message", "GraphQL error")))
        return out["data"]


def of_the_city(gh: GitHub, repo: str, login: str) -> bool:
    """Whether an account may write to the city repository (GitHub's permission `admin` or `write`; its documented `maintain` is mapped
    to `write`): the one test of who the city's people are, for the intake and for the proposer's list. An answer that cannot be had is
    an error, never a "no": a return must not fall away because GitHub did not answer. 404: no such account on this repository."""
    try:
        return gh.rest("GET", f"/repos/{repo}/collaborators/{login}/permission").get("permission") in ("admin", "write")
    except GitHubError as exc:
        if exc.status == 404:
            return False
        raise
