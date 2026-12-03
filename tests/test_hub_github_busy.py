# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""When GitHub asks for a longer pause than one action waits (the one client's GitHubBusy), the hub's
screens say so in one sentence: the city screen's calls and the proposals list. The hub's client waits."""
from __future__ import annotations

import contextlib
import time
import types
import unittest
from unittest.mock import patch

from tests.support import SAMPLE_CITY, load_app, runtime

hub = load_app("hub_github_busy_app", "tools/hub/app.py")

from shared.gh_client import GitHubBusy  # noqa: E402

SENTENCE = "GitHub asked us to slow down, so this stopped here. Wait a few minutes, open this page again and try once more."


class _Handler:
    def _error(self, msg, status=400):
        self.said = (msg, status)


class TestTheHubSaysGitHubIsBusy(unittest.TestCase):
    def test_the_hubs_client_waits_at_most_a_minute(self):
        client = hub.Hub.kit_github(None, "t")
        self.assertEqual((client.sleep, client.longest), (time.sleep, 60))

    def test_the_question_who_a_token_is_names_it_and_is_not_asked_again_at_once(self):
        asked = []

        def busy(token):
            asked.append(token)
            raise GitHubBusy()
        fake = types.SimpleNamespace(_user=runtime.Memo(), USER_TTL=20)
        with patch.object(runtime, "github_api", lambda *a, **k: (_ for _ in ()).throw(GitHubBusy())):
            with self.assertRaises(GitHubBusy):
                runtime.github_user_status("t")                 # not "could not be reached"
        with patch.object(runtime, "github_user_status", busy):
            for _ in range(2):
                with self.assertRaises(GitHubBusy):
                    hub.session.AuthManager.who(fake, "t")
        self.assertEqual(asked, ["t"])

    def test_a_post_of_a_screen_says_the_sentence(self):
        h = _Handler()
        self.assertTrue(hub._post_failed(h, GitHubBusy()))
        self.assertEqual(h.said, (SENTENCE, 400))

    def test_every_get_says_the_sentence_and_nothing_else(self):
        fail = hub._get(r"/api/screen", lambda h, m: None)[3]
        h = _Handler()
        self.assertTrue(fail(h, GitHubBusy()))
        self.assertEqual(h.said, (SENTENCE, 400))
        self.assertFalse(fail(_Handler(), ValueError("other")))

    def test_a_screen_action_lets_it_through_to_the_route(self):
        fake = types.SimpleNamespace(_of_the_city=lambda: (None, "ann", SAMPLE_CITY), _git_as_account=contextlib.nullcontext,
                                     _intake_clone=lambda nwo: "/nowhere", _screen_kept={})
        with patch.object(hub.city_screen.issue_screen, "act", side_effect=GitHubBusy()):
            with self.assertRaises(GitHubBusy):
                hub.city_screen.Screen.screen_action(fake, 3, "ok", {})
        with patch.object(hub.city_screen.issue_intake, "let_go", side_effect=GitHubBusy()):
            with self.assertRaises(GitHubBusy):
                hub.city_screen.Screen.screen_maintain(fake, 3, {"pull": 4})

    def test_the_proposals_list_says_the_sentence(self):
        fake = types.SimpleNamespace(root="/nowhere", _session=types.SimpleNamespace(github_login=lambda: ("t", "ann")),
                                     _kept_copies=lambda nwo: [], kit_github=lambda token: None)
        with patch.object(runtime, "upstream_nwo", lambda root: SAMPLE_CITY), \
                patch.object(hub.propose, "mine", side_effect=GitHubBusy()):
            said = hub.Hub._fetch_contributions(fake)
        self.assertEqual((said["ok"], said["reason"], said["login"]), (False, SENTENCE, "ann"))


if __name__ == "__main__":
    unittest.main()
