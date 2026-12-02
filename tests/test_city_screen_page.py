#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The city's screen page (tools/hub/city-screen.html), its script run in Node against a small DOM stand-in: a panel with
a decision is shown only where a decision is possible (S1 the run has not passed, S2 the person's own proposal, S3 the person's OK
is given already: one line each; S5 else: one question with two answers for each point), a stuck row says why, and what is on no
list any more is not shown."""
from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path

from tests.machine import require
from tests.support import english_t

PAGE = (Path(__file__).resolve().parent.parent / "tools" / "hub" / "city-screen.html").read_text(encoding="utf-8")
SCRIPT = PAGE.split("<script>")[1].split("</script>")[0]

STAND_IN = r"""
const els = {}; let answered = [];
const decideCard = () => { let html = ''; return {get innerHTML() { return html; }, onclick: null, textContent: '', set innerHTML(v) {      // a new card has new buttons, as in a browser: they are on unless the markup says disabled
  html = v; for (const m of (v.split('<div class="actions">')[1] || '').matchAll(/<button\b([^>]*)>/g)) els[/\bid="(\w+)"/.exec(m[1])[1]] = {innerHTML: '', onclick: null, textContent: '', disabled: /\sdisabled\b/.test(m[1])}; }}; };
global.$ = id => els[id] || (els[id] = id === 'c-decide' ? decideCard() : {innerHTML: '', onclick: null, textContent: '', disabled: false});
const actionButtons = () => [...((els['c-decide'] || {innerHTML: ''}).innerHTML.split('<div class="actions">')[1] || '').matchAll(/<button\b[^>]*\bid="(\w+)"/g)].map(m => els[m[1]]);
let gl = true;
global.document = {querySelectorAll: sel => sel === '.ans:checked' ? answered : sel === '.actions button' ? actionButtons() : [], createElement: () => ({getContext: () => gl ? {} : null})};
global.window = {open() {}, addEventListener() {}};
global.confirm = () => true; global.toast = m => { els.toasted = m; };
global.esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
""" + english_t("hub") + r"""global.t = window.t;
const row = (n, run, extra = {}) => ({number: n, title: 'T' + n, author: 'ann', kind: 'proposal', run, returned: false, over: false, looked: 1, needed: 2, stuck: '', mergeable: false, ...extra});
const boxes = [['personal-data', 'rp'], ['rights', 'rr'], ['target', 'rt <x>'], ['quality', 'rq']].map(([name, reason]) => ({name, text: name, reason}));
const head = n => ({...row(n, 'success'), head: 'a'.repeat(40), oks: ['x'], pull: null, self: false, description: 'words of ' + n, rights: '', result: 'result of ' + n, building: 'G' + n, url: 'u'});
let contentHeads = [];      // the commits the next content answers are of; 'a' when none is said
const content = n => ({head: contentHeads.length ? contentHeads.shift() : 'a'.repeat(40), needed: 2, boxes, message: '', files: [], changes: [{path: n + '.gml', places: [['a', 'b'], ['', 'c']]}], images: [], alerts: [], problems: ['problem of ' + n], building: 'B' + n});
const items = {head: 'a'.repeat(40), buildings: [{id: 'B<1>', shape: true, rows: [{item: 'Height', was: '10', now: ''}]}], more: 3, unread: ['x<.gml']};
const views = {head: 'a'.repeat(40), views: {compare: false, before: '', after: '/v?after'}, googleEarthUrl: 'e', googleMapsEmbedUrl: 'm'};
const detail = {...head(5), ...content(5), history: [], ...views};
let waiting = [row(5, 'success'), row(6, ''), row(7, 'success', {author: 'me'})], stuckRows = [row(7, 'success', {stuck: 'conflict'})], sent = [], calls = [], outcomes = {}, held = {}, failing = {};     // a part held back until its promise is resolved, or failing
const heads = {5: head(5), 6: {...head(6), run: ''}, 7: {...head(7), self: true}, 9: {...head(9), oks: ['me']}, 10: {...head(10), run: 'error'}, 11: {...head(11), run: 'failure'},
  12: {...head(12), stuck: 'check-failed', pull: {number: 3, url: 'u', state: 'OPEN'}}, 13: {...head(13), stuck: 'auto-merge-off', mergeable: true, pull: {number: 4, url: 'u', state: 'OPEN'}}, 14: {...head(14), over: true}};
global.api = async (path, body) => { calls.push(path); if (body) sent.push([path, body]);
  if (failing[path]) throw new Error(failing[path]);
  if (held[path]) await held[path];
  const [, n, part] = path.match(/^\/api\/screen\/(\d+)(?:\/(\w+))?$/) || [];
  return path === '/api/screen' ? {login: 'me', nwo: 'o/r', waiting, stuck: stuckRows, pulls: []}
    : path === '/api/screen/8' ? {ok: true, fate: 'returned', text: 'issue #8 is handed back'}
    : n && !part ? heads[n] : part === 'content' ? content(n) : part === 'items' ? items : part === 'views' ? views : part === 'history' ? {history: [{when: '2026-01-02T00:00:00', subject: 'earlier', author: 'bob', commit: 'abc'}]} : {text: 'done @a, @b', note: null, outcome: outcomes[path.split('/').pop()]}; };
const hold = (...paths) => paths.forEach(path => { let release; held[path] = new Promise(r => { release = r; }); held[path].release = release; });
const tick = () => new Promise(r => setTimeout(r, 0));
const letGo = path => { const gate = held[path]; delete held[path]; gate.release(); };
eval(SCRIPT + '\n;globalThis.__t = {load, select, act, maintain, renderActions, syncAnswers, renderViews, noGl: () => { gl = false; }, get current() { return current; }, get queue() { return queue; }, set queue(v) { queue = v; }};');
const panel = d => { const h = __t.renderActions(d); return {html: h, ok: h.includes('id="ok"'), ret: h.includes('id="return"'), radios: (h.match(/class="ans"/g) || []).length, text: h.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()}; };
"""


def run(script: str) -> dict:
    out = subprocess.run([require("node"), "-e", "const SCRIPT = " + json.dumps(SCRIPT) + ";" + STAND_IN + script], capture_output=True, text=True, check=True, timeout=60)
    return json.loads(out.stdout.strip().splitlines()[-1])


class TestCityScreenPage(unittest.TestCase):
    def test_a_panel_with_a_decision_is_shown_only_where_a_decision_is_possible(self):
        out = run("""(async () => {
  await __t.load();
  const r = {s1: panel({...detail, run: ''}), s1x: panel({...detail, run: 'error'}), s2: panel({...detail, self: true}), s3: panel({...detail, oks: ['me']}), s5: panel(detail),
    published: panel({...detail, pull: {number: 9, url: 'u', state: 'OPEN'}, stuck: 'conflict'})};
  console.log(JSON.stringify(r));
})();""")
        for name, line in (("s1", "not given a result yet"), ("s1x", "did not finish"), ("s2", "your own proposal"), ("s3", "given your OK for this version of the proposal (1 of 2)")):
            self.assertEqual((out[name]["ok"], out[name]["ret"], out[name]["radios"]), (False, False, 0), name)      # no question, no button
            self.assertIn(line, out[name]["text"])
            self.assertNotIn("What you looked at", out[name]["text"])
        self.assertEqual((out["s5"]["ok"], out["s5"]["ret"], out["s5"]["radios"]), (True, True, 8))                # two answers for each of four points
        self.assertEqual((out["published"]["ok"], out["published"]["ret"], out["published"]["radios"]), (False, False, 0))

    def test_with_every_ok_there_and_nothing_published_one_who_gave_an_ok_can_press_again(self):
        out = run("""(async () => {
  await __t.load();
  console.log(JSON.stringify({done: panel({...detail, oks: ['me', 'x']}), other: panel({...detail, oks: ['x', 'y']}), waiting: panel({...detail, oks: ['me']})}));
})();""")
        self.assertEqual((out["done"]["ok"], out["done"]["radios"]), (True, 8))
        self.assertIn("Publishing stopped before it finished", out["done"]["text"])
        self.assertNotIn("OKs still missing", out["done"]["text"])
        self.assertNotIn("was not published", out["other"]["text"] + out["waiting"]["text"])
        self.assertFalse(out["waiting"]["ok"])

    def test_a_published_copy_that_only_waits_for_its_check_is_not_offered_for_closing(self):
        out = run("""(async () => {
  await __t.load();
  const at = {...detail, pull: {number: 4, url: 'u', state: 'OPEN'}, stuck: 'auto-merge-off', mergeable: false};
  console.log(JSON.stringify({waits: panel(at), failed: panel({...at, stuck: 'check-failed'}), conflict: panel({...at, stuck: 'conflict'})}));
})();""")
        self.assertNotIn('id="close"', out["waits"]["html"])
        self.assertNotIn('id="merge"', out["waits"]["html"])
        self.assertIn("its check has not finished", out["waits"]["text"])
        self.assertNotIn("Press &quot;Merge it&quot;", out["waits"]["text"])
        for name in ("failed", "conflict"):
            self.assertIn('id="close"', out[name]["html"], name)

    def test_a_later_send_of_the_sender_is_a_note_beside_the_decision_and_closing_is_one_more_action(self):
        out = run("""(async () => {
  await __t.load();
  const at = {...detail, later: 9}, r = {s5: panel(at), s1: panel({...at, run: ''}), s2: panel({...at, self: true}), plain: panel(detail), published: panel({...at, pull: {number: 9, url: 'u', state: 'OPEN'}})};
  r.dismiss = (h => h.includes('id="dismiss"'))(__t.renderActions(at));
  console.log(JSON.stringify(r));
})();""")
        self.assertEqual((out["s5"]["ok"], out["s5"]["ret"], out["s5"]["radios"]), (True, True, 8))                  # the decision is as it is without the note
        self.assertIn("sent #9 after this one", out["s5"]["text"])
        self.assertIn('id="dismiss"', out["s5"]["html"])
        for name, line in (("s1", "not given a result yet"), ("s2", "your own proposal")):
            self.assertIn(line, out[name]["text"])                                                                       # the one-line states stand as they are
            self.assertIn("sent #9 after this one", out[name]["text"])
            self.assertIn('id="dismiss"', out[name]["html"])
        self.assertNotIn('id="dismiss"', out["plain"]["html"] + out["published"]["html"])
        self.assertNotIn("after this one", out["plain"]["text"] + out["published"]["text"])

    def test_ok_needs_yes_everywhere_and_a_return_needs_a_no_whose_reasons_are_the_noes(self):
        out = run("""(async () => {
  const r = {}, at = (name, ...pairs) => { answered = pairs.map(([n, v]) => ({name: 'q-' + n, value: v})); __t.syncAnswers(detail);
    r[name] = {ok: els.ok.disabled, ret: els['return'].disabled, missing: els.missing.textContent, will: els.willReturn.textContent}; };
  at('none');
  at('all yes', ['personal-data', 'yes'], ['rights', 'yes'], ['target', 'yes'], ['quality', 'yes']);
  at('one no', ['target', 'no']);
  at('mixed', ['personal-data', 'yes'], ['rights', 'no'], ['target', 'no']);
  at('three yes', ['personal-data', 'yes'], ['rights', 'yes'], ['target', 'yes']);
  console.log(JSON.stringify(r));
})();""")
        self.assertEqual((out["none"]["ok"], out["none"]["ret"], out["none"]["will"]), (True, True, ""))          # neither before an answer
        self.assertIn("Answer each point", out["none"]["missing"])
        self.assertEqual((out["all yes"]["ok"], out["all yes"]["ret"], out["all yes"]["missing"]), (False, True, ""))
        self.assertEqual((out["one no"]["ok"], out["one no"]["ret"], out["one no"]["will"]), (True, False, "It will be handed back with: rt <x>"))
        self.assertEqual((out["mixed"]["ok"], out["mixed"]["ret"], out["mixed"]["will"]), (True, False, "It will be handed back with: rr; rt <x>"))   # a point not answered is no reason
        self.assertEqual((out["three yes"]["ok"], out["three yes"]["ret"]), (True, True))
        self.assertIn("Answer each point", out["three yes"]["missing"])

    def test_a_stuck_row_says_why_it_is_stuck_and_what_is_on_no_list_any_more_is_not_shown(self):
        out = run("""(async () => {
  await __t.load();
  const r = {list: els.lists.innerHTML};
  await __t.select(8);                                                       // a stale list: the kit says what became of it
  r.fate = els.main.innerHTML; r.selected = els.toasted;
  waiting = []; await __t.select(5); await __t.act('ok', 'ask', {answers: {}});   // the last OK: the proposal leaves the list
  r.after = els.main.innerHTML; r.toast = els.toasted; r.sent = sent;
  console.log(JSON.stringify(r));
})();""")
        self.assertIn("Cannot be merged", out["list"])
        self.assertNotIn("Checks passed", out["list"].split("Published, but stuck")[1])                              # the mark is the reason, not the run's result
        self.assertIn("Handed back.", out["fate"])
        self.assertNotIn('id="ok"', out["fate"])
        self.assertIn("done @a, @b", out["after"])                                                                  # the pane empties, the result stays
        self.assertNotIn('id="ok"', out["after"])
        self.assertEqual(out["sent"], [["/api/screen/5/ok", {"answers": {}}]])

    def test_nothing_is_shown_from_two_commits_and_the_ok_is_for_the_commit_of_the_content_shown(self):
        out = run("""(async () => {
  await __t.load();
  await __t.select(5);                                                       // the head and the content agree
  const r = {};
  await __t.act('ok', 'ask', {reviewed: __t.current.seen, answers: {}});
  r.sent = sent[sent.length - 1][1].reviewed;
  calls.length = 0; contentHeads = ['b'.repeat(40)];                         // the issue's commit changed between the head and the content
  await __t.select(5); for (let i = 0; i < 5; i++) await tick();
  r.calls = calls.filter(c => c === '/api/screen/5');
  r.said = els.toasted; r.note = els['c-notes'].innerHTML.includes('The proposal changed while you were looking at it');
  r.shows = els['c-notes'].innerHTML.includes('problem of 5');
  console.log(JSON.stringify(r));
})();""")
        self.assertEqual(out["sent"], "a" * 40)
        self.assertEqual(out["calls"], ["/api/screen/5", "/api/screen/5"])                                     # the proposal is loaded again
        self.assertIn("changed while you were looking", out["said"])
        self.assertTrue(out["note"] and out["shows"])                                                          # told in one line, then shown whole from the new commit

    def test_a_browser_without_webgl_gets_one_plain_line_instead_of_the_viewers(self):
        out = run("""(() => {
  const d = {...detail, views: {compare: true, before: '/v?b', after: '/v?a'}, googleMapsEmbedUrl: 'm', googleEarthUrl: 'e'};
  const r = {with: __t.renderViews(d)}; __t.noGl(); r.without = __t.renderViews(d); console.log(JSON.stringify(r));
})();""")
        self.assertEqual(out["with"].count("<iframe data-side"), 2)
        self.assertNotIn("<iframe data-side", out["without"])
        self.assertIn("The 3D model cannot be displayed.", out["without"])
        self.assertIn("Google Earth", out["without"])                                                    # the rest of the page is as it was

    def test_the_page_is_shown_at_once_and_filled_in_step_by_step(self):
        out = run("""(async () => {
  await __t.load();
  const r = {}, text = id => els['c-' + id].innerHTML.replace(/<[^>]+>/g, ' ').replace(/\\s+/g, ' ');
  hold('/api/screen/5', '/api/screen/5/content', '/api/screen/5/views', '/api/screen/5/history');
  const done = __t.select(5);
  r.once = els.main.innerHTML;                                                  // no answer yet: the head from the list's row, the empty cards, each with its mark
  letGo('/api/screen/5'); await tick();
  r.head = {run: text('run'), words: text('words'), decide: els['c-decide'].innerHTML, change: $('c-change').innerHTML, building: els['c-head'].innerHTML};
  letGo('/api/screen/5/content'); await tick();
  r.content = {decide: els['c-decide'].innerHTML, change: text('change'), changeHtml: els['c-change'].innerHTML, items: els['c-items'].innerHTML, notes: els['c-notes'].innerHTML, model: $('c-model').innerHTML, building: els['c-head'].innerHTML};
  letGo('/api/screen/5/views'); letGo('/api/screen/5/history'); await done;
  r.last = {model: els['c-model'].innerHTML, history: text('history')};
  console.log(JSON.stringify(r));
})();""")
        self.assertIn("T5", out["once"])
        self.assertEqual(out["once"].count("spinner"), 8)                                            # eight cards, each with its own mark
        self.assertNotIn('id="ok"', out["once"])
        self.assertIn("result of 5", out["head"]["run"])                                              # the first answer: what GitHub alone says
        self.assertIn("words of 5", out["head"]["words"])
        self.assertIn("G5", out["head"]["building"])
        self.assertIn("still being fetched", out["head"]["decide"])                                 # nobody decides before the content is there
        for gone in ('id="ok"', 'id="return"', 'class="ans"'):
            self.assertNotIn(gone, out["head"]["decide"])
        self.assertEqual(out["head"]["change"], "")                                                 # its card still holds the skeleton's mark
        self.assertIn('id="ok"', out["content"]["decide"])                                           # the second: the questions and the buttons
        self.assertEqual(out["content"]["decide"].count('class="ans"'), 8)
        self.assertIn("5.gml", out["content"]["change"])
        self.assertIn('<div class="path"><code>5.gml</code></div><table class="sides"><thead><tr><th>Before</th><th>After</th></tr></thead>'          # the path above, before and after as halves
                      '<tbody><tr><td class="before">a</td><td class="after">b</td></tr><tr><td class="before">(none)</td><td class="after">c</td></tr></tbody>',
                      out["content"]["changeHtml"])                                                  # one row per place, an empty side said
        self.assertIn('<code>B&lt;1&gt;</code>', out["content"]["items"])                              # the item table: per building, item, before, after
        self.assertIn('<tr><td>Height</td><td class="before">10</td><td class="after">(none)</td></tr><tr><td>Shape</td><td colspan="2">Changed</td></tr>',
                      out["content"]["items"])
        self.assertIn('<div class="warn">x&lt;.gml could not be read as building data. Look at its lines under "What changes".</div>', out["content"]["items"])   # a file not read is said
        self.assertIn('3 more buildings are not listed here: their lines are under "What changes".', out["content"]["items"])                     # the table is cut, and says so
        self.assertIn("problem of 5", out["content"]["notes"])
        self.assertIn("B5", out["content"]["building"])                                              # the building of the commit's trailer
        self.assertEqual(out["content"]["model"], "")                                                # the views are still on their way
        self.assertIn("/v?after", out["last"]["model"])
        self.assertIn("earlier", out["last"]["history"])

    def test_the_one_line_states_are_shown_after_the_first_answer_without_the_content(self):
        out = run("""(async () => {
  await __t.load();
  const r = {};
  hold('/api/screen/6/content', '/api/screen/7/content');
  const a = __t.select(6); await tick(); r.s1 = els['c-decide'].innerHTML; letGo('/api/screen/6/content'); await a;
  const b = __t.select(7); await tick(); r.s2 = els['c-decide'].innerHTML; letGo('/api/screen/7/content'); await b;
  r.s2after = els['c-decide'].innerHTML;
  console.log(JSON.stringify(r));
})();""")
        self.assertIn("not given a result yet", out["s1"])                                        # S1 at once, no content needed
        self.assertIn("your own proposal", out["s2"])                                          # S2 likewise
        for state in ("s1", "s2"):
            self.assertNotIn("still being fetched", out[state])
            self.assertNotIn('id="ok"', out[state])
        self.assertEqual(out["s2"], out["s2after"])                                                   # the content changes nothing of the line

    def test_a_part_that_fails_says_so_in_its_own_card_and_leaves_the_rest(self):
        out = run("""(async () => {
  await __t.load();
  const r = {};
  failing['/api/screen/5/views'] = 'models broke'; failing['/api/screen/5/history'] = 'log broke';
  await __t.select(5);
  r.views = {model: els['c-model'].innerHTML, map: els['c-map'].innerHTML, history: els['c-history'].innerHTML, change: els['c-change'].innerHTML, decide: els['c-decide'].innerHTML};
  failing = {'/api/screen/5/content': 'no commit'};
  await __t.select(5);
  r.content = {decide: els['c-decide'].innerHTML, model: els['c-model'].innerHTML, change: els['c-change'].innerHTML};
  console.log(JSON.stringify(r));
})();""")
        views = out["views"]
        for card in ("model", "map", "history"):
            self.assertIn("models broke" if card != "history" else "log broke", views[card])
        self.assertIn("5.gml", views["change"])                                                       # the rest of the page stands
        self.assertIn('id="ok"', views["decide"])                                                     # the decision does not depend on the 3D views, the map or the history
        self.assertIn("no commit", out["content"]["decide"])                                          # without the content there is nothing to decide on
        self.assertNotIn('id="ok"', out["content"]["decide"])
        self.assertIn("/v?after", out["content"]["model"])                                            # and the views are shown
        self.assertIn("no commit", out["content"]["change"])

    def test_a_late_answer_of_an_earlier_choice_is_dropped_for_every_part(self):
        out = run("""(async () => {
  await __t.load();
  const r = {};
  hold('/api/screen/5', '/api/screen/5/content', '/api/screen/5/views', '/api/screen/5/history');
  const first = __t.select(5); await tick();
  const second = __t.select(6); await second;                                                    // the person chose another proposal while 5 was loading
  const six = {main: els.main.innerHTML, change: els['c-change'].innerHTML, decide: els['c-decide'].innerHTML, model: els['c-model'].innerHTML};
  for (const part of ['', '/content', '/views', '/history']) letGo('/api/screen/5' + part);
  await first;
  r.after = {main: els.main.innerHTML, change: els['c-change'].innerHTML, decide: els['c-decide'].innerHTML, model: els['c-model'].innerHTML, head: els['c-head'].innerHTML, current: __t.current.number};
  r.six = six;
  hold('/api/screen/5/content');                                                                 // the head of 5 is here, its content late: then 6 is chosen
  const third = __t.select(5); await tick(); await __t.select(6);
  const before = els['c-change'].innerHTML; letGo('/api/screen/5/content'); await third;
  r.late = {before, after: els['c-change'].innerHTML, current: __t.current.number};
  console.log(JSON.stringify(r));
})();""")
        self.assertEqual(out["after"], {**out["six"], "head": out["after"]["head"], "current": 6})   # nothing of 5 was written
        self.assertIn("6.gml", out["after"]["change"])
        self.assertNotIn("5.gml", out["after"]["change"] + out["after"]["model"] + out["after"]["head"])
        self.assertEqual(out["late"], {"before": out["late"]["before"], "after": out["late"]["before"], "current": 6})
        self.assertIn("6.gml", out["late"]["after"])

    def test_an_action_is_judged_against_the_proposal_it_was_for_and_is_sent_once(self):
        out = run("""(async () => {
  await __t.load(); await __t.select(5);
  hold('/api/screen/5/ok');
  const first = __t.act('ok', 'ask', {answers: {}}); await tick();
  await __t.act('ok', 'ask', {answers: {}});                                                     // a second click while the first runs
  await __t.select(6);                                                                           // another proposal is opened while the answer is awaited
  letGo('/api/screen/5/ok'); await first;
  console.log(JSON.stringify({toast: els.toasted, sent, current: __t.current.number}));
})();""")
        self.assertIn("done @a, @b", out["toast"])
        self.assertNotIn("Not done", out["toast"])                                                 # a success stays a success
        self.assertEqual(out["sent"], [["/api/screen/5/ok", {"answers": {}}]])                    # sent once
        self.assertEqual(out["current"], 6)                                                        # the view of 6 is not taken over

    def test_the_buttons_of_a_card_shown_while_an_action_runs_are_off_and_come_on_as_the_card_wants(self):
        out = run("""(async () => {
  await __t.load(); await __t.select(5);
  hold('/api/screen/5/ok');
  const first = __t.act('ok', 'ask', {answers: {}}); await tick();
  await __t.select(13);                                                                          // another proposal is opened while the answer is awaited
  const r = {busy: actionButtons().map(b => b.disabled), n: actionButtons().length};
  letGo('/api/screen/5/ok'); await first;
  r.after = actionButtons().map(b => b.disabled); r.toast = els.toasted; r.current = __t.current.number;
  await els.merge.onclick();                                                                     // B's own button now sends B's action
  r.sent = sent.slice();                                                                         // what was sent up to here: the list goes on growing below
  await __t.select(5); r.own = [els.ok.disabled, els['return'].disabled];                      // a card whose rules disable its buttons
  hold('/api/screen/5/return');
  const second = __t.act('return', 'ask', {answers: {}}); await tick();
  r.held = actionButtons().map(b => b.disabled);
  letGo('/api/screen/5/return'); await second;
  r.restored = actionButtons().map(b => b.disabled);
  console.log(JSON.stringify(r));
})();""")
        self.assertEqual((out["n"], out["busy"]), (1, [True]))                                      # the merge button of the card opened during the wait
        self.assertEqual(out["after"], [False])                                                     # on again as the card wants
        self.assertIn("done @a, @b", out["toast"])                                                   # the first action's result was told
        self.assertEqual(out["current"], 13)
        self.assertEqual(out["sent"], [["/api/screen/5/ok", {"answers": {}}], ["/api/screen/13/merge", {}]])   # B's action sent once
        self.assertEqual(out["own"], [True, True])                                                   # no answers yet: OK and hand back are off
        self.assertTrue(all(out["held"]) and len(out["held"]) == 2)
        self.assertEqual(out["restored"], [True, True])                                              # never on where the card's rules say off

    def test_every_state_says_what_is_and_what_happens_next_with_its_own_look_and_heading(self):
        out = run("""(async () => {
  await __t.load();
  const r = {}, at = async n => { await __t.select(n); return {h: els['h-decide'].textContent, html: els['c-decide'].innerHTML, text: els['c-decide'].innerHTML.replace(/<[^>]+>/g, ' ').replace(/\\s+/g, ' ').trim()}; };
  for (const [name, n] of [['s1', 6], ['failure', 11], ['error', 10], ['s2', 7], ['s3', 9], ['s5', 5], ['check', 12], ['merge', 13], ['over', 14]]) r[name] = await at(n);
  console.log(JSON.stringify(r));
})();""")
        for name in ("s1", "failure", "s2", "s3"):                                                   # nothing to do: a quiet notice, never the red warning
            self.assertIn('class="notice"', out[name]["html"], name)
            self.assertNotIn('class="warn"', out[name]["html"], name)
            self.assertEqual(out[name]["h"], "Where it stands", name)
            if name != "s1":
                self.assertIn("Nothing", out[name]["text"].replace("nothing", "Nothing"), name)     # the line says that there is nothing to do (S1: you decide here when the result is there)
        self.assertIn("When they have, you decide here", out["s1"]["text"])
        self.assertIn("&quot;Refresh&quot; shows it", out["s1"]["text"])
        self.assertNotIn("edit", out["s1"]["text"] + out["failure"]["text"] + out["error"]["text"])         # no rerun is promised, by nobody
        self.assertNotIn("Actions", out["error"]["text"])
        self.assertIn("sends the proposal again", out["failure"]["text"])
        self.assertIn("another of the city's people", out["s2"]["text"].replace("&#39;", "'"))
        self.assertIn("OKs still missing: 1", out["s3"]["text"])                                      # 2 asked for, 1 given
        self.assertIn('class="notice"', out["error"]["html"])                                        # a run that did not finish: nothing to do here, nothing follows by itself
        self.assertNotIn('class="warn"', out["error"]["html"])
        self.assertIn("Nothing follows by itself: the proposer sends the proposal again, and it arrives here as a new one", out["error"]["text"])
        self.assertEqual(out["error"]["h"], "Where it stands")
        self.assertEqual(out["s5"]["h"], "Your decision")
        self.assertNotIn('class="notice"', out["s5"]["html"])
        for name in ("check", "merge", "over"):
            self.assertEqual(out[name]["h"], "Your decision", name)
            self.assertIn('class="warn"', out[name]["html"], name)
        self.assertIn("The check on the published copy failed.", out["check"]["text"])            # what happened ...
        self.assertIn("The button closes the published copy and the issue; the proposer is told on the issue", out["check"]["text"])   # ... and what the button does, and who is told
        self.assertIn('id="close"', out["check"]["html"])
        self.assertNotIn("Say so", out["check"]["text"])                                              # the words do not stand twice
        label = out["check"]["html"].split('id="close">')[1].split("<")[0]
        self.assertEqual(label, "Close the published copy")
        self.assertEqual(out["check"]["text"].count(label), 1)                                        # only on the button
        self.assertIn("auto-merge is not switched on for it", out["merge"]["text"])
        self.assertIn('id="merge"', out["merge"]["html"])
        self.assertIn("closed without being merged", out["over"]["text"])
        self.assertIn('id="close"', out["over"]["html"])

    def test_the_wait_for_the_content_is_a_notice_and_a_failed_part_offers_try_again_for_its_own_request(self):
        out = run("""(async () => {
  await __t.load();
  const r = {}, count = path => calls.filter(c => c === path).length;
  hold('/api/screen/5/content');
  const a = __t.select(5); await tick(); r.wait = els['c-decide'].innerHTML; letGo('/api/screen/5/content'); await a;
  failing = {'/api/screen/5/content': 'no commit', '/api/screen/5/views': 'models broke'};
  await __t.select(5);
  r.failed = {decide: els['c-decide'].innerHTML, change: els['c-change'].innerHTML, model: els['c-model'].innerHTML, map: els['c-map'].innerHTML, history: els['c-history'].innerHTML};
  r.buttons = ['decide', 'change', 'model', 'map'].map(id => typeof els['retry-' + id]?.onclick);
  r.before = {content: count('/api/screen/5/content'), views: count('/api/screen/5/views'), history: count('/api/screen/5/history')};
  failing = {'/api/screen/5/views': 'models broke'};
  els['retry-change'].onclick(); await tick(); await tick();
  r.afterContent = {decide: els['c-decide'].innerHTML, change: els['c-change'].innerHTML, content: count('/api/screen/5/content'), views: count('/api/screen/5/views')};
  const oldRetry = els['retry-model'].onclick;                      // a late "Try again" of an earlier choice writes nothing into the page of the next one
  await __t.select(6); const six = els['c-model'].innerHTML; failing = {}; oldRetry(); await tick(); await tick();
  r.late = {same: els['c-model'].innerHTML === six, six: __t.current.number};
  await __t.select(5); failing = {'/api/screen/5/views': 'again broke'}; await __t.select(5); failing = {};
  els['retry-model'].onclick(); await tick(); await tick();
  r.afterViews = {model: els['c-model'].innerHTML, map: els['c-map'].innerHTML, history: els['c-history'].innerHTML};
  console.log(JSON.stringify(r));
})();""")
        self.assertIn('class="notice"', out["wait"])                                                  # still on its way: no red
        self.assertNotIn('class="warn"', out["wait"])
        self.assertIn("still being fetched", out["wait"])
        self.assertIn('class="warn"', out["failed"]["decide"])                                        # failed: red, with its own button
        self.assertIn("no commit", out["failed"]["decide"])
        self.assertEqual(out["buttons"], ["function"] * 4)
        for card in ("change", "model", "map"):
            self.assertIn("Try again", out["failed"][card])
        self.assertNotIn("Try again", out["failed"]["history"])                                       # what loaded has no button
        self.assertEqual(out["afterContent"]["content"], out["before"]["content"] + 1)                # the same request, once more ...
        self.assertEqual(out["afterContent"]["views"], out["before"]["views"])                        # ... and no other
        self.assertIn('id="ok"', out["afterContent"]["decide"])                                       # the questions are there now
        self.assertIn("5.gml", out["afterContent"]["change"])
        self.assertTrue(out["late"]["same"])
        self.assertEqual(out["late"]["six"], 6)
        self.assertIn("/v?after", out["afterViews"]["model"])
        self.assertIn("Google Earth", out["afterViews"]["map"])

    def test_an_empty_list_says_what_it_means_and_what_an_action_leads_to_is_said_in_the_catalogs_words(self):
        out = run("""(async () => {
  waiting = []; stuckRows = [];
  await __t.load();
  const r = {list: els.lists.innerHTML, next: {}};
  for (const [action, outcome] of [['ok', 'more'], ['ok', 'published'], ['ok', 'merged'], ['ok', 'waits'], ['merge', 'merge'], ['return', 'return'], ['close', 'close'], ['ok', '']]) {
    outcomes = {[action]: outcome}; await __t.select(5); await __t.act(action, 'ask', {answers: {}}); r.next[action + ':' + outcome] = els.main.innerHTML;
  }
  console.log(JSON.stringify(r));
})();""")
        self.assertIn("Nothing is waiting for you", out["list"])
        self.assertIn("appears here", out["list"])
        nxt = out["next"]
        self.assertIn("1 missing", nxt["ok:more"])                                                    # 2 asked for, 1 given before, this is the second
        self.assertIn("Nothing more to do for you", nxt["ok:more"])
        self.assertIn("GitHub merges it by itself once its check has passed", nxt["ok:published"])
        self.assertIn("Merged into the city", nxt["merge:merge"])
        self.assertIn("Merged into the city", nxt["ok:merged"])
        self.assertIn("would not merge it by itself", nxt["ok:waits"])
        self.assertNotIn("GitHub merges it by itself", nxt["ok:merged"] + nxt["ok:waits"])
        self.assertIn("reads the reasons on the issue and can send the proposal again", nxt["return:return"])
        self.assertIn("reads on the issue that the published copy was closed", nxt["close:close"])
        for key, html in nxt.items():
            self.assertEqual("done @a, @b" in html, key != "ok:published", key)                      # what was done stays (the last OK: the sentence of the catalog says it all)
            self.assertIn("Select a proposal on the left", html, key)
        self.assertEqual(nxt["ok:"].count("<br>"), 1)                                                 # an outcome not told adds no sentence

    def test_the_maintenance_button_shows_only_with_cases_and_walks_them_one_at_a_time_until_cancel(self):
        out = run("""(async () => {
  const r = {};
  await __t.load(); r.none = els.maintain.hidden;
  let cases = [{number: 3, pull: 30}, {number: 4, pull: 40}, {number: 6, pull: 60}];
  const inner = api; global.api = async (path, body) => path === '/api/screen' ? {...await inner(path), maintenance: cases}
    : path.endsWith('/maintain') ? (sent.push([path, body]), path === '/api/screen/3/maintain' ? Promise.reject(new Error('being taken in')) : {ok: true, note: null}) : inner(path, body);
  await __t.load(); r.shown = [els.maintain.hidden, els.maintain.textContent];
  const asked = [], alerted = []; let answers = [true, true, false];
  global.confirm = m => { asked.push(m); return answers.shift(); }; global.alert = m => alerted.push(m);
  await __t.maintain();
  r.asked = asked; r.alerted = alerted; r.sent = sent;
  console.log(JSON.stringify(r));
})();""")
        self.assertTrue(out["none"])                                                                    # no case: no button
        self.assertEqual(out["shown"], [False, "Maintenance (3)"])
        self.assertEqual(out["asked"][0], "Issue #3 was closed, but its published copy (pull request #30) is still open. Close the published copy and delete the copy's branch in the city's repository?")
        self.assertEqual(len(out["asked"]), 3)                                                          # one confirmation a case, in order
        self.assertEqual(out["sent"], [["/api/screen/3/maintain", {"pull": 30}], ["/api/screen/4/maintain", {"pull": 40}]])      # Cancel on the third stops the walk
        self.assertEqual(out["alerted"], ["Not done: being taken in"])                                  # a copy being taken in is said, and the walk goes on


if __name__ == "__main__":
    unittest.main()
