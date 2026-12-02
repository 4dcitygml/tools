# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The local server (tools/runtime.py LocalHandler, which the hub and both editors are) takes requests from its own pages only."""
from __future__ import annotations

import http.client
import json
import threading
import unittest
from http.server import ThreadingHTTPServer

from tests.support import load_app, runtime


class Echo(runtime.LocalHandler):
    def do_GET(self):
        self._json({"ok": True, "method": "GET"})

    do_HEAD = do_GET

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        self._json({"ok": True, "method": "POST", "body": body})


class TestOwnPagesOnly(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Echo)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def ask(self, method="GET", headers=None, body=None):
        """(status, response headers) of a request with exactly these headers (Host is this server's own unless given)."""
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        sent = {"Host": f"127.0.0.1:{self.port}", **(headers or {})}
        conn.putrequest(method, "/x", skip_host=True, skip_accept_encoding=True)
        for name, value in sent.items():
            conn.putheader(name, value)
        data = json.dumps(body).encode() if body is not None else b""
        conn.putheader("Content-Length", str(len(data)))
        conn.endheaders(data)
        response = conn.getresponse()
        response.read()
        conn.close()
        return response.status, response

    own = lambda self: f"http://127.0.0.1:{self.port}"    # noqa: E731
    post = lambda self, **headers: self.ask("POST", {"Content-Type": "application/json", **headers}, {})    # noqa: E731

    def test_a_get_with_the_own_host_is_answered(self):
        self.assertEqual(self.ask()[0], 200)
        self.assertEqual(self.ask(headers={"Host": f"localhost:{self.port}"})[0], 200)
        self.assertEqual(self.ask("HEAD")[0], 200)

    def test_another_host_is_refused_whatever_the_method(self):
        for host in ("evil.example", f"evil.example:{self.port}", f"127.0.0.1:{self.port + 1}", f"localhost.evil.example:{self.port}", ""):
            self.assertEqual(self.ask(headers={"Host": host})[0], 403, host)
            self.assertEqual(self.post(Host=host, Origin=self.own())[0], 403, host)

    def test_a_post_of_the_own_page_is_answered(self):
        self.assertEqual(self.post(Origin=self.own())[0], 200)
        self.assertEqual(self.post(Origin=f"http://localhost:{self.port}", Host=f"localhost:{self.port}")[0], 200)

    def test_a_post_without_origin_needs_the_own_referer(self):
        self.assertEqual(self.post(Referer=f"{self.own()}/city-screen.html")[0], 200)
        self.assertEqual(self.post()[0], 403)
        self.assertEqual(self.post(Referer="https://evil.example/page")[0], 403)
        self.assertEqual(self.post(Referer=f"http://127.0.0.1:{self.port}.evil.example/")[0], 403)

    def test_a_foreign_origin_is_refused_for_every_method(self):
        for origin in ("https://evil.example", "null", "http://127.0.0.1", f"http://127.0.0.1:{self.port + 2}", f"https://127.0.0.1:{self.port}"):
            self.assertEqual(self.ask("GET", {"Origin": origin})[0], 403, origin)
            self.assertEqual(self.post(Origin=origin)[0], 403, origin)
            self.assertEqual(self.post(Origin=origin, Referer=self.own() + "/")[0], 403, origin)

    def test_a_body_is_taken_as_json_only_when_it_says_so(self):
        for kind in ("text/plain", "application/x-www-form-urlencoded", "multipart/form-data; boundary=x", ""):
            self.assertEqual(self.ask("POST", {"Origin": self.own(), "Content-Type": kind}, {})[0], 403, kind)
        self.assertEqual(self.ask("POST", {"Origin": self.own()}, {})[0], 403)
        self.assertEqual(self.ask("POST", {"Origin": self.own(), "Content-Type": "application/json; charset=utf-8"}, {})[0], 200)

    def test_no_cors_header_is_ever_sent(self):
        for status, response in (self.ask(), self.post(Origin=self.own()), self.ask(headers={"Origin": "https://evil.example"}), self.post(Origin="https://evil.example")):
            self.assertEqual([h for h, _ in response.getheaders() if h.lower().startswith("access-control-")], [], status)

    def test_the_one_server_with_both_editors_is_this_handler(self):
        hub = load_app("hub_origin", "tools/hub/app.py")
        self.assertIs(hub.Handler.parse_request, runtime.LocalHandler.parse_request)
        pages = [row[1].pattern for row in hub.Handler.ROUTES if row[0] == "GET"]
        self.assertIn("/choose/", pages)
        self.assertIn("/attr/", pages)
        self.assertIn("/tex/", pages)


if __name__ == "__main__":
    unittest.main()
