# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Confirmation before the send (hub-v1.2.1).

The send is one action; before it runs, both editors show the account, the name
recorded with the change and the city the proposal is sent to, and require an
explicit "Send as shown".
"""
from __future__ import annotations

import os
import unittest

from tests.machine import require
from tests.support import REPO_ROOT, SAMPLE_CITY, TempHome, accounts, load_app, make_clone

attr = load_app("attr_confirm", "tools/attr_editor/app.py")


class TestSubmissionInfo(unittest.TestCase):
    def setUp(self):
        require("git")
        self._home = TempHome()
        home = self._home.__enter__()
        self.root = make_clone(home / "clone", SAMPLE_CITY, origin="https://github.com/someone/sample-city.git")

    def tearDown(self):
        self._home.__exit__(None, None, None)

    def test_without_account_the_send_is_blocked_with_facts(self):
        info = attr.Repo(self.root).submission_info()
        self.assertIsNone(info["account"])
        self.assertEqual(info["identity"], {"name": "", "email": ""})
        self.assertEqual(info["upstream"], SAMPLE_CITY)
        self.assertIn("choose the GitHub account", info["blocked"])
        self.assertNotIn("origin", info)                                   # v3: where the clone came from is not asked

    def test_with_the_citys_account_everything_is_named(self):
        accounts.save_account("tester", "tok", 42)
        accounts.bind_city_login(SAMPLE_CITY, "tester")
        info = attr.Repo(self.root).submission_info()
        self.assertEqual(info["account"], "tester")
        self.assertEqual(info["identity"], {"name": "tester", "email": "42+tester@users.noreply.github.com"})

    def test_the_citys_binding_decides_not_the_launch_value(self):
        # S18, F5: the settings file is the one owner; a login handed over at launch revived an
        # account the city no longer has (forgotten, or never bound)
        accounts.save_account("fromhub", "tok2", 7)
        os.environ["CITYGML_ACCOUNT"] = "fromhub"
        self.assertIsNone(attr.Repo(self.root).submission_info()["account"])
        accounts.bind_city_login(SAMPLE_CITY, "fromhub")
        self.assertEqual(attr.Repo(self.root).submission_info()["account"], "fromhub")

    def test_tex_editor_shares_the_confirmation(self):
        tex = load_app("tex_confirm", "tools/tex_editor/app.py")
        paths = lambda routes: [row[1].pattern for row in routes(lambda: None, lambda: {"chooser": "/choose/", "tools": []})]   # noqa: E731
        self.assertIn("/api/submission", paths(attr.routes))        # served once, at the root, for both editors' pages
        self.assertNotIn("/api/submission", paths(tex.routes))
        self.assertTrue(issubclass(tex.TexRepo, tex.attr.Repo))   # submission_info is the base's


class TestConfirmationScreens(unittest.TestCase):
    """The editors' screens show the facts and require an explicit "Send as shown" (hub-v1.2.1)."""

    def test_attribute_editor_requires_review_then_send(self):
        h = (REPO_ROOT / "tools" / "attr_editor" / "index.html").read_text(encoding="utf-8")
        for token in ('id="btnReview"', 'id="submitConfirm"', "/api/submission", "editor.btn_review",
                      "editor.btn_send_confirmed", "submissionRows(s, [", "s.blocked"):
            self.assertIn(token, h, token)
        # the send button is hidden until the review shows the facts; the review needs the pre-check
        self.assertIn('id="btnSubmit" class="primary" disabled style="display:none"', h)
        self.assertIn("$('btnReview').disabled = !pretestPassed;", h)
        self.assertIn("$('btnSubmit').disabled = blocked;", h)
        self.assertNotIn("editor.btn_send'", h)

    def test_texture_editor_shows_the_facts_before_consent(self):
        h = (REPO_ROOT / "tools" / "tex_editor" / "index.html").read_text(encoding="utf-8")
        for token in ('id="submitConfirm"', "/api/submission", "tex.btn_send_confirmed", "submissionRows(s, [", "s.blocked"):
            self.assertIn(token, h, token)
        self.assertIn("submitBlocked || !$('ccAgree').checked", h)
        self.assertLess(h.index('id="submitConfirm"'), h.index('id="btnSubmit"'))


class TestTheRowsAreShared(unittest.TestCase):
    def test_one_list_of_facts_for_both_editors(self):
        # T0: both editors listed account, author, copy, city and proposal with their own keys
        js = (REPO_ROOT / "tools" / "attr_editor" / "editor.js").read_text(encoding="utf-8")
        for key in ("common.confirm_account", "common.confirm_identity", "common.confirm_destination"):
            self.assertIn(key, js)
        for page in ("attr_editor", "tex_editor"):   # and both lay them out, the destination as a line of its own
            self.assertIn("confirmRow(row", (REPO_ROOT / "tools" / page / "index.html").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
