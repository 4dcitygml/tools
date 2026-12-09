#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""A send takes minutes, in the background: the editor's request makes the order, wakes the hub's sender and returns.
The computer is kept from idle sleep while the sender sends (runtime.keep_awake), not during the request; a request
that ends without any answer says that the proposal may already be kept for sending and does not leave sending again one click
away (attr_editor/editor.js unanswered); nothing on the pages is blocked while the proposal is on its way.
No test starts the real caffeinate."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from tests.machine import require
from tests.support import REAL_HOLD_AWAKE, REPO_ROOT, english_t, load_app, runtime

SENTENCE = ('The editor got no answer. Your proposal may already be kept for sending: '
            'look under "My proposals" in the hub. Sending again is safe.')


class TestTheComputerStaysAwake(unittest.TestCase):
    def setUp(self):
        real = patch.object(runtime, "_hold_awake", REAL_HOLD_AWAKE)
        real.start()
        self.addCleanup(real.stop)

    def on(self, platform: str, windows: bool = False):
        for p in (patch.object(runtime.sys, "platform", platform), patch.object(runtime, "WINDOWS", windows)):
            p.start()
            self.addCleanup(p.stop)

    def test_macos_holds_caffeinate_for_this_process_and_ends_it_on_every_way_out(self):
        self.on("darwin")
        with patch.object(runtime.subprocess, "Popen") as popen:
            with self.assertRaises(KeyError), runtime.keep_awake():
                popen.return_value.terminate.assert_not_called()
                raise KeyError("the send failed")
        self.assertEqual(popen.call_args.args[0], ["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())])
        popen.return_value.terminate.assert_called_once_with()
        popen.return_value.wait.assert_called_once()

    def test_windows_sets_the_state_and_takes_it_back(self):
        self.on("win32", windows=True)
        kernel32 = MagicMock()
        with patch.dict(sys.modules, {"ctypes": SimpleNamespace(windll=SimpleNamespace(kernel32=kernel32))}):
            with runtime.keep_awake():
                pass
        self.assertEqual([c.args for c in kernel32.SetThreadExecutionState.call_args_list], [(0x80000001,), (0x80000000,)])

    def test_nothing_elsewhere(self):
        self.on("linux")
        with patch.object(runtime.subprocess, "Popen") as popen, runtime.keep_awake():
            pass
        popen.assert_not_called()

    def test_a_failure_to_arrange_or_end_it_stops_nothing(self):
        self.on("darwin")
        done = []
        with patch.object(runtime.subprocess, "Popen", side_effect=OSError("not there")), runtime.keep_awake():
            done.append(1)
        with patch.object(runtime.subprocess, "Popen") as popen:
            popen.return_value.wait.side_effect = subprocess.TimeoutExpired("caffeinate", 5)
            with runtime.keep_awake():
                done.append(2)
        self.assertEqual(done, [1, 2])

    def test_the_editors_request_does_not_hold_it(self):
        attr = load_app("attr_awake", "tools/attr_editor/app.py")
        held = []
        with patch.object(runtime, "_hold_awake", lambda: held.append("held")), patch.object(runtime, "require_min_hub", side_effect=RuntimeError("stop")):
            with self.assertRaisesRegex(RuntimeError, "stop"):
                attr.Repo.send_proposal(SimpleNamespace(root=None), "attribute", "t", "g", "r", None)
        self.assertEqual(held, [])

    def test_the_sender_holds_it_while_a_send_runs(self):
        sender = load_app("sender_awake", "tools/hub/sender.py")
        held, orders = [], [{"commit": "a"}]

        def hold():
            held.append("held")
            return lambda: held.append("released")

        def send(order):
            held.append("sending")
            orders.clear()
            return True
        made = sender.Sender(lambda: list(orders), send)
        with patch.object(runtime, "_hold_awake", hold):      # the test runs the rounds itself: no worker is started
            made.step()
            made.step()                  # nothing left to send: nothing is held
        self.assertEqual(held, ["held", "sending", "released"])


class TestASendWithoutAnAnswer(unittest.TestCase):
    def test_only_a_request_without_an_answer_is_called_so(self):
        node = require("node")
        common = (REPO_ROOT / "tools" / "common.js").read_text(encoding="utf-8")
        editor = (REPO_ROOT / "tools" / "attr_editor" / "editor.js").read_text(encoding="utf-8")
        stubs = """
globalThis.window = globalThis;
globalThis.addEventListener = () => {};
globalThis.location = {search: ''};
""" + english_t("attr_editor") + """
let answer;
globalThis.fetch = async () => { if (!answer) throw new TypeError('Failed to fetch'); return answer; };
"""
        cases = """
(async () => {
  const send = () => api('/api/pr', {}).catch(unanswered).catch(e => [e.message, Boolean(e.noAnswer)]);
  const out = [await send()];
  answer = {ok: false, status: 400, json: async () => ({ok: false, error: 'refused'})};
  out.push(await send());
  answer = {ok: false, status: 502, json: async () => { throw new Error('not JSON'); }};
  out.push(await send());
  console.log(JSON.stringify(out));
})();
"""
        run = subprocess.run([node, "-e", stubs + common + editor + cases], capture_output=True, text=True,
                             encoding="utf-8", check=True)
        self.assertEqual(json.loads(run.stdout.strip().splitlines()[-1]),
                         [[SENTENCE, True], ["refused", False], ["HTTP 502", False]])

    def test_both_editors_leave_sending_again_to_a_newly_opened_dialog(self):
        attr = (REPO_ROOT / "tools" / "attr_editor" / "index.html").read_text(encoding="utf-8")
        tex = (REPO_ROOT / "tools" / "tex_editor" / "index.html").read_text(encoding="utf-8")
        for page in (attr, tex):
            self.assertIn(".catch(unanswered);", page)
        self.assertIn("if (e.noAnswer) {", attr)
        self.assertIn("if (e.noAnswer) submitBlocked = true;", tex)
        self.assertIn("submitBlocked = true;   // handed over", tex)


class TestWhileAProposalIsOnItsWay(unittest.TestCase):
    def test_nothing_on_the_pages_is_blocked_and_the_result_says_where_to_follow_it(self):
        editor = (REPO_ROOT / "tools" / "attr_editor" / "editor.js").read_text(encoding="utf-8")
        self.assertNotIn("onbeforeunload", editor)
        self.assertNotIn(".inert", editor)
        self.assertIn("t('common.send_handed_over')", editor)
        for page in ("attr_editor", "tex_editor"):
            html = (REPO_ROOT / "tools" / page / "index.html").read_text(encoding="utf-8")
            self.assertNotIn("whileSending", html, page)
            self.assertIn("sentHtml(res)", html, page)

    def test_the_result_names_my_proposals_in_every_language(self):
        quoted = {"en": '"My proposals"', "de": "„Meine Vorschläge“"}
        for lang in ("en", "ja", "de"):
            catalogs = REPO_ROOT / "tools" / "i18n" / "catalogs"
            said = json.loads((catalogs / "common" / f"{lang}.json").read_text(encoding="utf-8"))["common.send_handed_over"]
            section = json.loads((catalogs / "hub" / f"{lang}.json").read_text(encoding="utf-8"))["hub.prs_section"]
            self.assertIn(section, said, lang)                       # the hub's own name of the list
            self.assertIn(quoted.get(lang, section), said, lang)


if __name__ == "__main__":
    unittest.main()
