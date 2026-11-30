#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""A send is one request of minutes. The computer is kept from idle sleep while it runs
(runtime.keep_awake), and a request that ends without any answer says that the proposal may have
been sent and does not leave sending again one click away (attr_editor/editor.js unanswered).
No test starts the real caffeinate."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from tests.support import REAL_HOLD_AWAKE, REPO_ROOT, load_app, runtime

SENTENCE = ('No answer came back from the editor. Your proposal may have been sent, or may still be on its way. '
            'Wait a few minutes and look under "My proposals" in the hub before you send it again.')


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

    def test_a_send_runs_inside_it(self):
        attr = load_app("attr_awake", "tools/attr_editor/app.py")
        held = []

        def hold():
            held.append("held")
            return lambda: held.append("released")
        with patch.object(runtime, "_hold_awake", hold), patch.object(runtime, "require_min_hub", side_effect=RuntimeError("stop")):
            for _ in range(2):   # arranged anew for each send
                with self.assertRaisesRegex(RuntimeError, "stop"):
                    attr.Repo.send_proposal(SimpleNamespace(root=None), "attribute", "t", "g", "r", None)
        self.assertEqual(held, ["held", "released"] * 2)


class TestASendWithoutAnAnswer(unittest.TestCase):
    def test_only_a_request_without_an_answer_is_called_so(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js is required")
        common = (REPO_ROOT / "tools" / "common.js").read_text(encoding="utf-8")
        editor = (REPO_ROOT / "tools" / "attr_editor" / "editor.js").read_text(encoding="utf-8")
        stubs = """
globalThis.window = globalThis;
globalThis.addEventListener = () => {};
globalThis.location = {search: ''};
globalThis.t = (key, text) => text;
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
        self.assertIn("submitBlocked = true;   // received", tex)


class TestWhileASendRuns(unittest.TestCase):
    def test_nothing_cancels_or_sends_again_and_leaving_asks_until_it_ends(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js is required")
        editor = (REPO_ROOT / "tools" / "attr_editor" / "editor.js").read_text(encoding="utf-8")
        stubs = """
globalThis.window = globalThis;
globalThis.addEventListener = () => {};
globalThis.location = {search: ''};
const els = {btnCancel: {style: {display: ''}}, prReason: {disabled: false}, ccAgree: {disabled: false}};
globalThis.$ = id => els[id] || null;
const behind = [{id: 'app'}, {id: 'modalBack'}];
globalThis.document = {body: {children: behind}};
"""
        cases = """
const seen = () => {
  let asked = false;
  const ev = {preventDefault: () => { asked = true; }};
  if (window.onbeforeunload) window.onbeforeunload(ev);
  return [els.btnCancel.style.display, els.prReason.disabled, els.ccAgree.disabled, behind.map(e => Boolean(e.inert)), asked];
};
whileSending(true);
const during = seen();
whileSending(false);
const after = seen();
delete els.ccAgree;   // the attribute editor has no consent box
whileSending(true);
console.log(JSON.stringify([during, after]));
"""
        run = subprocess.run([node, "-e", stubs + editor + cases],
                             capture_output=True, text=True, encoding="utf-8", check=True)
        self.assertEqual(json.loads(run.stdout.strip().splitlines()[-1]),
                         [["none", True, True, [True, False], True], ["", False, False, [False, False], False]])

    def test_both_editors_hold_it_from_the_press_until_either_end(self):
        for page in ("attr_editor", "tex_editor"):
            html = (REPO_ROOT / "tools" / page / "index.html").read_text(encoding="utf-8")
            send = html[html.index("$('btnSubmit').onclick"):]
            self.assertLess(send.index("whileSending(true);"), send.index("await "), page)
            self.assertIn(".catch(unanswered);\n    whileSending(false);\n", send, page)
            self.assertIn("} catch (e) {\n    whileSending(false);\n", send, page)


if __name__ == "__main__":
    unittest.main()
