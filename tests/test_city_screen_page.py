#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The city's screen page (tools/hub/city-screen.html), its script run in Node against a small DOM stand-in: a panel with
a decision is shown only where a decision is possible (S1 the run has not passed, S2 the person's own proposal, S3 the person's OK
is given already: one line each; S5 else: one question with two answers for each point), one page a step with its count, the record
only to look at, and what is on no page any more is not shown."""
from __future__ import annotations

import json
import re
import subprocess
import unittest
from pathlib import Path

from tests.machine import require
from tests.support import english_t

PAGE = (Path(__file__).resolve().parent.parent / "tools" / "hub" / "city-screen.html").read_text(encoding="utf-8")
HUB_EN = json.loads((Path(__file__).resolve().parent.parent / "tools" / "i18n" / "catalogs" / "hub" / "en.json").read_text(encoding="utf-8"))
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
const row = (n, run, extra = {}) => ({number: n, title: 'T' + n, author: 'ann', kind: 'proposal', run, returned: false, over: false, looked: 1, needed: 2,
  progress: {success: 'passed', '': 'running', failure: 'to-fix', error: 'did-not-finish'}[run], open: true, check: '', conflict: false, unfinished: false, mergeable: false, ...extra});
const boxes = [['personal-data', 'rp'], ['rights', 'rr'], ['target', 'rt <x>'], ['quality', 'rq']].map(([name, reason]) => ({name, text: name, reason}));
const head = n => ({...row(n, 'success'), head: 'a'.repeat(40), oks: ['x'], pull: null, self: false, description: 'words of ' + n, rights: '', result: 'result of ' + n, building: 'G' + n, url: 'u'});
let contentHeads = [];      // the commits the next content answers are of; 'a' when none is said
const content = n => ({head: contentHeads.length ? contentHeads.shift() : 'a'.repeat(40), needed: 2, boxes, message: '', files: [], changes: [{path: n + '.gml', places: [['a', 'b'], ['', 'c']]}], images: [], alerts: [], problems: ['problem of ' + n], building: 'B' + n});
const items = {head: 'a'.repeat(40), buildings: [{id: 'B<1>', shape: true, rows: [{item: 'Height', was: '10', now: ''}]}], more: 3, unread: ['x<.gml']};
const views = {head: 'a'.repeat(40), views: {compare: false, before: '', after: '/v?after'}, googleEarthUrl: 'e', googleMapsEmbedUrl: 'm'};
const detail = {...head(5), ...content(5), history: [], ...views};
let people = [[row(5, 'success'), row(6, ''), row(7, 'success', {author: 'me'})], [row(16, 'success')]],      // the pages of a city that asks for two OKs
  finalRows = [row(13, 'success', {check: 'passed', mergeable: true}), row(15, 'success', {check: 'passed', conflict: true})],
  recordRows = [row(21, 'failure', {open: false}), row(20, '', {check: 'pending', title: 'T<20>'}), row(13, 'success'), row(5, 'success')], cursor = null, moreRows = [], moreUnread = [], unread = [], sent = [], calls = [], outcomes = {}, held = {}, failing = {};     // a part held back until its promise is resolved, or failing
const heads = {5: head(5), 6: {...head(6), run: ''}, 7: {...head(7), self: true}, 9: {...head(9), oks: ['me']}, 10: {...head(10), run: 'error'}, 11: {...head(11), run: 'failure'},
  12: {...head(12), check: 'passed', conflict: true, pull: {number: 3, url: 'u', state: 'OPEN'}}, 13: {...head(13), check: 'passed', mergeable: true, pull: {number: 4, url: 'u', state: 'OPEN'}}, 16: head(16)};
global.api = async (path, body) => { calls.push(path); if (body) sent.push([path, body]);
  if (failing[path]) throw new Error(failing[path]);
  if (held[path]) await held[path];
  const [, n, part] = path.match(/^\/api\/screen\/(\d+)(?:\/(\w+))?$/) || [];
  return path === '/api/screen' ? {login: 'me', nwo: 'o/r', person: people, final: finalRows, record: recordRows, cursor, open: 3, maintenance: [], pulls: [], skipped: unread}
    : path.startsWith('/api/screen?cursor=') ? {login: 'me', nwo: 'o/r', person: [[], []], final: [], record: moreRows, cursor: null, open: 3, maintenance: [], pulls: [], skipped: moreUnread}
    : path === '/api/screen/8' ? {ok: true, fate: 'returned', text: 'issue #8 is handed back'}
    : n && !part ? heads[n] : part === 'content' ? content(n) : part === 'items' ? items : part === 'views' ? views : part === 'history' ? {history: [{when: '2026-01-02T00:00:00', subject: 'earlier', author: 'bob', commit: 'abc'}]} : {text: 'the kit English', note: null, shown: 'done @a, @b', outcome: outcomes[path.split('/').pop()]}; };
const hold = (...paths) => paths.forEach(path => { let release; held[path] = new Promise(r => { release = r; }); held[path].release = release; });
const tick = () => new Promise(r => setTimeout(r, 0));
const letGo = path => { const gate = held[path]; delete held[path]; gate.release(); };
eval(SCRIPT + '\n;globalThis.__t = {load, select, act, maintain, choose, more, renderActions, syncAnswers, renderViews, noGl: () => { gl = false; }, get current() { return current; }, get queue() { return queue; }, set queue(v) { queue = v; }};');
const panel = d => { const h = __t.renderActions(d); return {html: h, ok: h.includes('id="ok"'), ret: h.includes('id="return"'), radios: (h.match(/class="ans"/g) || []).length, text: h.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()}; };
"""


def run(script: str, before: str = "") -> dict:
    """`before` runs ahead of the page's script (what the browser holds when the page starts)."""
    out = subprocess.run([require("node"), "-e", "const SCRIPT = " + json.dumps(SCRIPT) + ";" + before + STAND_IN + script], capture_output=True, text=True, check=True, timeout=60)
    return json.loads(out.stdout.strip().splitlines()[-1])


class TestCityScreenPage(unittest.TestCase):
    def test_a_panel_with_a_decision_is_shown_only_where_a_decision_is_possible(self):
        out = run("""(async () => {
  await __t.load();
  const r = {s1: panel({...detail, run: ''}), s1x: panel({...detail, run: 'error'}), s2: panel({...detail, self: true}), s3: panel({...detail, oks: ['me']}), s5: panel(detail),
    published: panel({...detail, pull: {number: 9, url: 'u', state: 'OPEN'}, conflict: true})};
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

    def test_the_final_look_takes_in_a_copy_whose_check_passed_and_only_closes_one_that_conflicts_or_failed(self):
        out = run("""(async () => {
  await __t.load();
  const at = {...detail, pull: {number: 4, url: 'u', state: 'OPEN'}, check: 'passed', mergeable: true};
  console.log(JSON.stringify({take: panel(at), conflict: panel({...at, mergeable: false, conflict: true}), pending: panel({...at, check: 'pending', mergeable: false}),
    unknown: panel({...at, mergeable: false}), failed: panel({...at, check: 'failed', mergeable: false}), pendingConflict: panel({...at, check: 'pending', mergeable: false, conflict: true}),
    failedConflict: panel({...at, check: 'failed', mergeable: false, conflict: true})}));
})();""")
        self.assertIn('id="merge">Take it in<', out["take"]["html"])
        self.assertNotIn('id="close"', out["take"]["html"])
        self.assertIn(HUB_EN["screen.merge_does"], out["take"]["text"].replace("&#39;", "'"))
        self.assertIn('id="close"', out["conflict"]["html"])
        self.assertNotIn('id="merge"', out["conflict"]["html"])
        self.assertIn(HUB_EN["screen.stuck_conflict"], out["conflict"]["text"])
        for name in ("pending", "unknown"):                                                         # a check still running, or a conflict GitHub has not worked out
            for gone in ('id="merge"', 'id="close"', 'id="ok"'):                                   # nothing to do on it, and a line says why
                self.assertNotIn(gone, out[name]["html"], name)
            self.assertIn(HUB_EN["screen.final_waits"], out[name]["text"], name)
        for name in ("failed", "pendingConflict", "failedConflict"):                                # a failed check, or a conflict whatever the check says: only closed
            self.assertIn('id="close"', out[name]["html"], name)
            self.assertNotIn('id="merge"', out[name]["html"], name)
            self.assertNotIn(HUB_EN["screen.final_waits"], out[name]["text"], name)
        self.assertIn(HUB_EN["screen.stuck_check_failed"], out["failed"]["text"])                    # a failed check says why it is only closed
        self.assertIn(HUB_EN["screen.stuck_conflict"], out["pendingConflict"]["text"])
        # both: the failed check is named, as the kit names it first (issue_intake.stuck)
        self.assertIn(HUB_EN["screen.stuck_check_failed"], out["failedConflict"]["text"])
        self.assertNotIn(HUB_EN["screen.stuck_conflict"], out["failedConflict"]["text"])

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
        self.assertEqual((out["one no"]["ok"], out["one no"]["ret"], out["one no"]["will"]), (True, False, "It will be handed back for the points answered no: The change fits the building it names"))      # the catalog's labels, not the kit's English
        self.assertEqual((out["mixed"]["ok"], out["mixed"]["ret"], out["mixed"]["will"]), (True, False, "It will be handed back for the points answered no: The rights to the images are clear; The change fits the building it names"))   # a point not answered is no reason
        self.assertEqual((out["three yes"]["ok"], out["three yes"]["ret"]), (True, True))
        self.assertIn("Answer each point", out["three yes"]["missing"])

    def test_the_list_says_in_one_line_which_issues_could_not_be_read(self):
        out = run("""(async () => {
  await __t.load();
  const r = {none: els.lists.innerHTML};
  unread = [4, 12]; await __t.load();
  r.some = els.lists.innerHTML;
  console.log(JSON.stringify(r));
})();""")
        self.assertNotIn("not on these pages", out["none"])
        self.assertEqual(out["some"].count("Issues not on these pages (2): #4, #12. They are no proposal, or hold more than is read here; look at them on GitHub."), 1)

    def test_each_page_has_a_button_with_the_count_of_its_list_and_an_empty_page_says_so(self):
        out = run("""(async () => {
  await __t.load();
  const r = {pages: els.pages.innerHTML, one: els.lists.innerHTML};
  __t.choose('person2'); r.two = els.lists.innerHTML;
  people = [[], []]; await __t.load(); r.empty = els.lists.innerHTML;
  __t.choose('final'); r.final = els.lists.innerHTML;
  people = [[]]; __t.choose('person2'); await __t.load(); r.fewer = els.pages.innerHTML;      // the city asks for fewer OKs now: page 2 is gone, person 1's opens
  console.log(JSON.stringify(r));
})();""")
        labels = re.findall(r'data-page="([^"]+)">([^<]*)<', out["pages"])
        self.assertEqual(labels, [("record", "Record of automatic checks (3)"), ("person1", "Waiting for person 1 (3)"), ("person2", "Waiting for person 2 (1)"), ("final", "Final look (2)")])
        self.assertIn('class="page active" data-page="person1"', out["pages"])
        self.assertEqual(re.findall(r'data-n="(\d+)"', out["one"]), ["5", "6", "7"])                  # each person looks at their own page only
        self.assertEqual(re.findall(r'data-n="(\d+)"', out["two"]), ["16"])
        self.assertIn('No proposal is on this page. "Refresh" looks again.', out["empty"].replace("&quot;", '"'))
        self.assertEqual(re.findall(r'data-n="(\d+)"', out["final"]), ["13", "15"])
        self.assertEqual(out["final"].count("Cannot be taken in"), 1)                                   # the copy that conflicts is marked
        self.assertIn('class="page active" data-page="person1"', out["fewer"])

    def test_the_record_is_only_to_look_at_each_line_opens_its_issue_and_filters_sorts_and_reads_more(self):
        out = run("""(async () => {
  await __t.load(); __t.choose('record');
  const r = {first: els.main.innerHTML}, numbers = () => [...els.main.innerHTML.matchAll(/issues\\/(\\d+)"/g)].map(m => Number(m[1]));
  r.order = numbers();
  els.fOrder.value = 'oldest'; els.fOrder.onchange(); r.oldest = numbers();
  els.fOpen.value = 'false'; els.fOpen.onchange(); r.closed = numbers();
  els.fOpen.value = ''; els.fOpen.onchange(); els.fProgress.value = 'running'; els.fProgress.onchange(); r.running = numbers();
  els.fProgress.value = 'did-not-finish'; els.fProgress.onchange(); r.none = els.main.innerHTML;
  els.fProgress.value = ''; els.fProgress.onchange(); els.fOrder.value = 'newest'; els.fOrder.onchange();
  r.noMore = els.main.innerHTML.includes('id="more"');
  cursor = 'c/1+'; moreRows = [row(5, 'success'), row(4, 'error', {open: false})]; await __t.load();
  r.more = els.main.innerHTML.includes('id="more"');
  await __t.more(); r.after = numbers(); r.asked = calls.filter(c => c.includes('cursor')); r.end = els.main.innerHTML.includes('id="more"');
  console.log(JSON.stringify(r));
})();""")
        first = out["first"]
        self.assertNotIn('class="actions"', first)                                                   # no action on the record
        self.assertNotIn("<button", first.split('id="more"')[0])
        self.assertIn('<a class="item" href="https://github.com/o/r/issues/20" target="_blank" rel="noopener">', first)
        self.assertIn("T&lt;20&gt;", first)
        self.assertEqual(out["order"], [21, 20, 13, 5])                                               # the newest first
        self.assertEqual(out["oldest"], [5, 13, 20, 21])
        self.assertEqual(out["closed"], [21])
        self.assertEqual(out["running"], [20])
        self.assertIn("No line read so far matches the filters.", out["none"])
        for status in ("Automated checks found something to put right", "Automated checks have not finished", "Automated checks passed", ">Open<", ">Closed<"):
            self.assertIn(status, first, status)                                                     # two statuses a line: the check's progress and open or closed
        self.assertEqual(first.count(HUB_EN["screen.final_waits"]), 1)   # the open copy whose check runs
        self.assertEqual((out["noMore"], out["more"], out["end"]), (False, True, False))              # "read more" while there is a next page
        self.assertEqual(out["asked"], ["/api/screen?cursor=c%2F1%2B"])
        self.assertEqual(out["after"], [21, 20, 13, 5, 4])                                            # the next page added once, a line read twice kept once

    def test_what_is_on_no_page_any_more_is_not_shown(self):
        out = run("""(async () => {
  await __t.load();
  const r = {};
  await __t.select(8);                                                       // a stale list: the kit says what became of it
  r.fate = els.main.innerHTML; r.selected = els.toasted;
  people = [[], []]; await __t.select(5); await __t.act('ok', 'ask', {answers: {}});   // the proposal leaves the page
  r.after = els.main.innerHTML; r.toast = els.toasted; r.sent = sent;
  console.log(JSON.stringify(r));
})();""")
        self.assertIn("Handed back.", out["fate"])
        self.assertNotIn('id="ok"', out["fate"])
        self.assertIn("done @a, @b", out["after"])                                                                  # the pane empties, the result stays
        self.assertNotIn('id="ok"', out["after"])
        self.assertEqual(out["sent"], [["/api/screen/5/ok", {"answers": {}}]])

    def test_the_screen_opens_on_the_page_chosen_last_time_and_the_first_time_on_person_1(self):
        show = """(async () => { await __t.load(); const first = (els.pages.innerHTML.match(/class="page active" data-page="(\\w+)"/) || [])[1];
  __t.choose('final'); console.log(JSON.stringify({first, kept: globalThis.kept || null})); })();"""
        store = lambda held: "globalThis.kept = {}; globalThis.localStorage = {getItem: k => " + held + ", setItem: (k, v) => { kept[k] = v; }};"      # noqa: E731
        self.assertEqual(run(show, store("null")), {"first": "person1", "kept": {"cityScreen.page": "final"}})            # the first time: person 1; the choice is kept
        self.assertEqual(run(show, store("'person2'"))["first"], "person2")                                               # the next time: the page chosen last
        self.assertEqual(run(show, store("'<b>'"))["first"], "person1")                                                   # what is no page is not taken
        self.assertEqual(run(show)["first"], "person1")                                                                   # no storage at all: the page works
        throwing = "globalThis.localStorage = {getItem() { throw new Error('blocked'); }, setItem() { throw new Error('blocked'); }};"
        self.assertEqual(run(show, throwing), {"first": "person1", "kept": None})                                         # a storage that refuses: the page works

    def test_only_the_last_ok_and_take_it_in_ask_are_you_sure_every_other_confirmation_asks_continue(self):
        out = run("""(async () => {
  await __t.load();
  const asked = []; global.confirm = m => { asked.push(m); return false; };
  const press = async (n, page, ...ids) => { __t.choose(page); await __t.select(n); for (const id of ids) await els[id].onclick(); };
  heads[5] = {...heads[5], oks: []};                                                  // no OK given yet: this one is not the last
  await press(5, 'person1', 'ok', 'return');
  heads[5] = {...heads[5], later: 9}; people[0][0] = {...people[0][0], later: 9}; await __t.load(); await press(5, 'person1', 'dismiss');
  await press(16, 'person2', 'ok');
  await press(13, 'final', 'merge'); await press(12, 'final', 'close');
  console.log(JSON.stringify({asked, sent}));
})();""")
        ok, back, dismiss, last, take, close = out["asked"]
        self.assertEqual(ok, "You give your OK to this proposal as it is now. It goes on to the next person.\n\nContinue?")
        self.assertEqual(last, "This publishes the proposal: its data becomes public in the city's repository.\n\nAre you sure?")
        self.assertEqual(take, "This takes the proposal into the city's data. What is taken in stays in the history of the city's data.\n\nAre you sure?")
        for other in (back, dismiss, close):
            self.assertTrue(other.endswith("\n\nContinue?"), other)
        self.assertEqual(out["sent"], [])                                                            # Cancel sends nothing

    def test_whether_an_ok_is_the_last_is_decided_from_the_proposals_own_oks_when_it_is_given_not_from_the_page_read_before(self):
        out = run("""(async () => {
  await __t.load();
  const asked = []; global.confirm = m => { asked.push(m); return false; };
  heads[16] = {...heads[16], oks: []};                                                // on the last person's page of a stale list, but no OK given yet
  heads[5] = {...heads[5], oks: ['x']};                                               // on person 1's page of a stale list, but one of two OKs given already
  for (const [n, page] of [[16, 'person2'], [5, 'person1']]) { __t.choose(page); await __t.select(n); await els.ok.onclick(); }
  console.log(JSON.stringify(asked));
})();""")
        self.assertEqual([text.rsplit("\n\n", 1)[1] for text in out], ["Continue?", "Are you sure?"])

    def test_more_of_the_record_adds_its_unread_issues_and_a_refresh_keeps_the_rows_read(self):
        out = run("""(async () => {
  cursor = 'c1'; moreRows = [row(4, 'error', {open: false})]; moreUnread = [30];
  await __t.load(); __t.choose('record'); await __t.more();
  const numbers = () => __t.queue.record.map(r => r.number), r = {lists: els.lists.innerHTML, read: numbers()};
  await __t.load();                                                                   // after an action, or "Refresh"
  r.kept = numbers(); r.cursor = __t.queue.cursor; r.unread = __t.queue.skipped;
  console.log(JSON.stringify(r));
})();""")
        self.assertIn("#30", out["lists"])                                                            # said with the open issues' ones
        self.assertEqual(out["read"], [21, 20, 13, 5, 4])
        self.assertEqual((out["kept"], out["cursor"], out["unread"]), ([21, 20, 13, 5, 4], None, [30]))     # the rows read stay, "more" goes on after them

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
        self.assertNotIn("the kit English", out["toast"])                                          # the hub's sentence (`shown`), never the kit's English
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
  for (const [name, n] of [['s1', 6], ['failure', 11], ['error', 10], ['s2', 7], ['s3', 9], ['s5', 5], ['conflict', 12], ['merge', 13]]) r[name] = await at(n);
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
        self.assertIn("another of the staff", out["s2"]["text"].replace("&#39;", "'"))
        self.assertIn("OKs still missing: 1", out["s3"]["text"])                                      # 2 asked for, 1 given
        self.assertIn('class="notice"', out["error"]["html"])                                        # a run that did not finish: nothing to do here, nothing follows by itself
        self.assertNotIn('class="warn"', out["error"]["html"])
        self.assertIn("Nothing follows by itself: the proposer sends the proposal again, and it arrives here as a new one", out["error"]["text"])
        self.assertEqual(out["error"]["h"], "Where it stands")
        self.assertEqual(out["s5"]["h"], "Your decision")
        self.assertNotIn('class="notice"', out["s5"]["html"])
        for name in ("conflict", "merge"):
            self.assertEqual(out[name]["h"], "Your decision", name)
        self.assertIn('class="warn"', out["conflict"]["html"])
        self.assertNotIn('class="warn"', out["merge"]["html"])
        self.assertIn(HUB_EN["screen.stuck_conflict"], out["conflict"]["text"])     # what happened ...
        self.assertIn("The button closes the published copy and the issue; the proposer is told on the issue", out["conflict"]["text"])   # ... and what the button does, and who is told
        label = out["conflict"]["html"].split('id="close">')[1].split("<")[0]
        self.assertEqual(label, "Close the published copy")
        self.assertEqual(out["conflict"]["text"].count(label), 1)                                     # only on the button
        self.assertIn('id="merge"', out["merge"]["html"])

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

    def test_what_an_action_leads_to_is_said_in_the_catalogs_words(self):
        out = run("""(async () => {
  people = [[], []]; finalRows = [];
  await __t.load();
  const r = {next: {}};
  for (const [action, outcome] of [['ok', 'more'], ['ok', 'published'], ['merge', 'merge'], ['return', 'return'], ['close', 'close'], ['ok', '']]) {
    outcomes = {[action]: outcome}; await __t.select(5); await __t.act(action, 'ask', {answers: {}}); r.next[action + ':' + outcome] = els.main.innerHTML;
  }
  console.log(JSON.stringify(r));
})();""")
        nxt = {key: html.replace("&quot;", '"').replace("&#39;", "'") for key, html in out["next"].items()}
        self.assertIn('Your OK is recorded. The proposal is now on "Waiting for person 3". There is nothing more for you to do.', nxt["ok:more"])   # one OK before, this one: the third person's page
        self.assertIn('Published. When the automatic check of the published copy has passed, it is on "Final look".', nxt["ok:published"])
        self.assertIn("Taken into the city's data. There is nothing more to do.", nxt["merge:merge"])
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
  let cases = [{number: 3, pull: 30, case: 'left-open', does: 'let-go'}, {number: 4, pull: 40, case: 'check-failed', does: 'close'}, {number: 6, pull: 60, case: 'over', does: 'close'}, {number: 9, pull: 90, case: 'returned', does: 'let-go'}];
  const inner = api; global.api = async (path, body) => path === '/api/screen' ? {...await inner(path), maintenance: cases}
    : path.endsWith('/maintain') ? (sent.push([path, body]), path === '/api/screen/3/maintain' ? Promise.reject(new Error('being taken in')) : {ok: true, note: null}) : inner(path, body);
  await __t.load(); r.shown = [els.maintain.hidden, els.maintain.textContent];
  const asked = [], alerted = []; let answers = [true, true, true, false];
  global.confirm = m => { asked.push(m); return answers.shift(); }; global.alert = m => alerted.push(m);
  await __t.maintain();
  r.asked = asked; r.alerted = alerted; r.sent = sent;
  console.log(JSON.stringify(r));
})();""")
        self.assertTrue(out["none"])                                                                    # no case: no button
        self.assertEqual(out["shown"], [False, "Maintenance (4)"])
        self.assertEqual(out["asked"], [
            "Issue #3 was closed, but its published copy (pull request #30) is still open. Close the published copy and delete the copy's branch in the city's repository?",
            "The automatic check of the published copy of issue #4 (pull request #40) failed. Close the published copy and the issue? The proposer is told on the issue and can send the proposal again.",
            "The published copy of issue #6 (pull request #60) was closed without being taken in, but the issue is still open. Close the issue? The proposer is told on the issue and can send the proposal again.",
            "Issue #9 was handed back, but its published copy (pull request #90) is still open. Close the published copy and delete the copy's branch in the city's repository? The issue stays as it was handed back."])      # one confirmation a case, in order, each its own
        self.assertEqual(out["sent"], [["/api/screen/3/maintain", {"pull": 30}], ["/api/screen/4/close", {}], ["/api/screen/6/close", {}]])      # OK does the case's own action; Cancel on the fourth stops the walk
        self.assertEqual(out["alerted"], ["Not done: being taken in"])                                  # a copy being taken in is said, and the walk goes on


if __name__ == "__main__":
    unittest.main()
