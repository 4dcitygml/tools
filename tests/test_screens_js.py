#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The screens' shared behaviour, run in Node against a small DOM stand-in: the stop banner when
the tool's terminal was closed and the link back to the hub (#57), and a setup screen that is
written only where it changed, so a click is never lost to the 2-second poll (#58)."""
from __future__ import annotations

import json
import re
import subprocess
import unittest
from pathlib import Path

from tests.machine import require
from tests.support import english_t

REPO_ROOT = Path(__file__).resolve().parent.parent
# common.js after the English language pack the hub injects into its pages (the pages name catalog keys only)
COMMON = english_t("hub") + (REPO_ROOT / "tools" / "common.js").read_text(encoding="utf-8")
SETUP = re.search(r"<script>\n(.*?)</script>", (REPO_ROOT / "tools" / "hub" / "setup.html").read_text(encoding="utf-8"),
                  re.S)[1]

DOM = """
globalThis.window = globalThis;
globalThis.addEventListener = () => {};
const els = {}, writes = {};
function element(id) {
  let html = '';
  return {id, style: {}, children: [],
    get innerHTML() { return html; },
    set innerHTML(v) { writes[this.id] = (writes[this.id] || 0) + 1; html = v; },
    prepend(c) { this.children.unshift(c); },
    remove() { delete els[this.id]; }};
}
globalThis.document = {
  getElementById: id => els[id] || null,
  createElement: () => element(''),
  querySelector: () => els.header || null,
  body: {appendChild: c => { els[c.id] = c; }, prepend: c => { els.body = c; }},
  addEventListener: () => {}, visibilityState: 'visible', title: '',
};
globalThis.location = {pathname: '/', replace: () => {}};
const answers = {};
let online = true;
globalThis.fetch = async path => { if (!online) throw new TypeError('Failed to fetch'); return answers[path] || {ok: true, status: 200, json: async () => ({ok: true})}; };
const reply = body => ({ok: true, status: 200, json: async () => body});
const settle = () => new Promise(r => setTimeout(r, 20));
"""


def run(script: str) -> dict:
    out = subprocess.run([require("node"), "-e", script], capture_output=True, text=True, check=True, timeout=60)
    return json.loads(out.stdout.strip().splitlines()[-1])


def page_part(page: str, start: str, end: str) -> str:
    """A page's script from `start` up to `end` (the page relative to the repository), to run its functions in Node."""
    text = (REPO_ROOT / page).read_text(encoding="utf-8")
    at = text.index(start)
    return text[at:text.index(end, at)]


class TestStopBannerAndHubLink(unittest.TestCase):
    def test_a_stopped_tool_is_said_once_and_cleared_when_it_answers(self):
        out = run(DOM + COMMON + """
(async () => {
  const r = {};
  online = false; heartbeat(); await settle();
  r.stopped = els.stopBanner && els.stopBanner.innerHTML === '' && !!els.stopBanner.textContent;
  r.text = els.stopBanner.textContent;
  showErrBanner('Failed to fetch');               // every call fails now: no second, misleading banner
  r.errBanner = !!els.errBanner;
  online = true; heartbeat(); await settle();
  r.cleared = !els.stopBanner;
  console.log(JSON.stringify(r));
})();
""")
        self.assertTrue(out["stopped"])
        self.assertIn("If you closed its terminal window", out["text"])
        self.assertFalse(out["errBanner"])
        self.assertTrue(out["cleared"])

    def test_an_editor_links_back_only_when_the_hub_launched_it(self):
        out = run(DOM + COMMON + """
els.header = element('header');
hubBackLink();
const none = els.header.children.length;
window.CITYGML = {hub: '/'};    // the editors' pages name the hub's page of the same server (one origin)
hubBackLink();
console.log(JSON.stringify({none, href: els.header.children[0].href, text: els.header.children[0].textContent}));
""")
        self.assertEqual(out["none"], 0)
        self.assertEqual(out["href"], "/")
        self.assertEqual(out["text"], "← Back to the hub")


def setup_screens(*statuses) -> list:
    """The setup page after each status answer in turn: its screen, its buttons and how often the screen was written."""
    return run(DOM + COMMON + """
for (const id of ['prog', 'screen', 'nav']) els[id] = element(id);
window.CITYGML = {UPSTREAM: 'https://github.com/4dcitygml/sample-munich-station', DEFAULT_DEST: '/d', MODE: 'setup', START: 'cmd'};
const statuses = %s;
answers['/api/setup/status'] = reply(statuses[0]);
""" % json.dumps(statuses) + SETUP + """
(async () => {
  await settle();
  const out = [];
  for (const s of statuses) {
    answers['/api/setup/status'] = reply(s);
    await poll();
    out.push({screen: els.screen.innerHTML, nav: els.nav.innerHTML, writes: writes.screen});
  }
  console.log(JSON.stringify(out));
  process.exit(0);
})();
""")


STATUS = {"ok": True, "clientId": True, "login": None, "chosen": False, "accounts": ["alice"], "machine": None,
          "clone": {}, "access": None, "mode": "setup"}


class TestTheSetupScreen(unittest.TestCase):
    def test_an_unchanged_state_writes_nothing(self):
        # #58: every poll replaced the whole screen, so a press and its release could land on two
        # different buttons and the click was lost
        out = run(DOM + COMMON + """
for (const id of ['prog', 'screen', 'nav']) els[id] = element(id);
window.CITYGML = {UPSTREAM: 'https://github.com/4dcitygml/sample-munich-station', DEFAULT_DEST: '/d', MODE: 'setup', START: 'cmd'};
answers['/api/setup/status'] = reply(%s);
""" % json.dumps(STATUS) + SETUP + """
(async () => {
  await settle();
  const first = {...writes};
  await poll(); await poll();
  const same = {...writes};
  answers['/api/setup/status'] = reply({...%s, accounts: ['alice', 'bob']});
  await poll();
  const changed = {...writes};
  online = false; await poll();
  const offline = {...writes};
  console.log(JSON.stringify({first, same, changed, offline, screen: els.screen.innerHTML}));
  process.exit(0);
})();
""" % json.dumps(STATUS))
        self.assertEqual(out["first"], {"prog": 1, "screen": 1, "nav": 1})
        self.assertEqual(out["same"], out["first"])                        # nothing replaced, the buttons stay
        self.assertEqual(out["changed"]["screen"], 2)                      # a new saved account: written again
        self.assertEqual(out["changed"]["nav"], 1)
        self.assertEqual(out["offline"], out["changed"])                   # no answer: the screen stays as it was
        self.assertIn("https://github.com/signup", out["screen"])         # a new person can make an account
        self.assertNotIn('class="ghost" id="go"', out["screen"])           # the new sign-in looks like a button

    def test_the_import_shows_three_steps_what_was_measured_and_a_sign_that_moves_only_with_growth(self):
        def importing(progress, **clone):
            return {**STATUS, "login": "alice", "access": True,
                    "clone": {"gitAvailable": True, "running": True, "done": False, "error": None, "log": [], "dest": "/d",
                              "progress": progress, **clone}}
        receiving = {"step": 1, "bytes": 1234567, "ticks": 3, "waiting": False, "files": None}
        writing = {"step": 2, "bytes": 52000000, "ticks": 4, "waiting": False, "files": {"percent": 40, "done": 2, "total": 5}}
        got = setup_screens(
            importing(receiving), importing(receiving), importing({**receiving, "waiting": True}), importing(writing),
            importing({"step": 3}, running=False, done=True),
            importing({"step": 3}, running=False, done=True, error="RuntimeError: the city data is not readable"),
            {**importing({"step": 3}, running=False, done=True), "active": True})
        first, same, waiting, wrote, opening, failed, done = (g["screen"] for g in got)
        sign = '<div class="sign"><i class=""></i><i class=""></i><i class=""></i><i class="lit"></i><i class=""></i></div>'
        # receiving: the amount and the sign, no ratio (no total is known)
        self.assertIn('<li class="now">1. Receive</li><li class="">2. Write</li><li class="">3. Open</li>', first)
        self.assertIn("Received so far: <b>1.2 MB</b>", first)
        self.assertIn(sign, first)
        self.assertNotIn('class="bar"', first)
        self.assertNotIn("%", first)
        self.assertEqual(got[1]["writes"], got[0]["writes"])               # nothing grew: nothing on the screen moves
        self.assertNotIn("waiting for an answer", first)
        self.assertIn("The import has not finished: this screen is waiting for an answer.", waiting)
        self.assertIn(sign, waiting)
        # writing: git's own ratio as a bar, the amount written beside it, the sign one further
        self.assertIn('<li class="past">1. Receive</li><li class="now">2. Write</li><li class="">3. Open</li>', wrote)
        self.assertIn('<div class="bar"><i style="width:40%"></i></div>', wrote)
        self.assertIn("Written so far: <b>52.0 MB</b>. Files written: 2 of 5 (40%).", wrote)
        self.assertIn('<i class=""></i><i class="lit"></i></div>', wrote)
        # opening: the sign only; an error while opening is said there
        self.assertIn('<li class="past">2. Write</li><li class="now">3. Open</li>', opening)
        self.assertIn('class="sign"', opening)
        self.assertNotIn('class="bar"', opening)
        self.assertIn("The data arrived, but it could not be opened.</b><br>RuntimeError: the city data is not readable", failed)
        self.assertIn('<li class="now">3. Open</li>', failed)
        self.assertNotIn('class="sign"', failed)
        self.assertIn("Ready to go", done)


CITY_SCREEN = (REPO_ROOT / "tools" / "hub" / "city-screen.html").read_text(encoding="utf-8")
ACT = re.search(r"\nlet acting = false;\n.*?\n(?=// The maintenance cases)", CITY_SCREEN, re.S)[0]
ACT_STAGE = """
globalThis.document = {querySelectorAll: () => []};
globalThis.confirm = () => true;
const calls = {toast: [], load: 0, select: 0};
let current = {number: 7}, selected = 7, api;
const t = key => key;
function toast(m) { calls.toast.push(m); }
async function load() { calls.load++; }
async function select() { calls.select++; }
const page = 'person1', rowsOf = () => [{number: 7}], empty = () => {}, syncAnswers = () => {}, nextAfter = () => '';
"""


class TestCityScreenActionOutcome(unittest.TestCase):
    def act(self, answer: str) -> dict:
        return run(ACT_STAGE + ACT + "api = " + answer + """;
(async () => { await act('ok', 'ask', {}); console.log(JSON.stringify(calls)); })();""")

    def test_a_lost_answer_says_the_outcome_is_unknown_and_reads_the_proposal_again(self):
        out = self.act("async () => { throw new Error('Failed to fetch'); }")
        self.assertEqual(out, {"toast": ["screen.act_unknown"], "load": 1, "select": 1},
                         "a lost answer: the toast says the outcome is unknown and the proposal is read again")

    def test_a_refusal_says_not_done_and_reads_nothing_again(self):
        out = self.act("async () => { const e = new Error('no'); e.data = {ok: false, error: 'no'}; throw e; }")
        self.assertEqual(out, {"toast": ["screen.act_errorno"], "load": 0, "select": 0},
                         "a refusal: the toast says it was not done and nothing is read again")

    def test_an_answer_is_said_and_the_proposal_read_again(self):
        out = self.act("async () => ({ok: true, shown: 'Done.', outcome: 'ok'})")   # the answer as tools/hub/city_screen.py words it
        self.assertEqual(out, {"toast": ["Done."], "load": 1, "select": 1},
                         "an answer: the toast is the answer's `shown` text and the proposal is read again")


if __name__ == "__main__":
    unittest.main()
