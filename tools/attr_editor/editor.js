// Copyright (c) 2026 4dcitygml
// SPDX-License-Identifier: Apache-2.0
// What the attribute and the texture editor share (T0; before, each page kept its own copy): the one building the
// page works on, named by the address (`?tile=&bid=`, from the building chooser, or a copy's), the header's ways out
// and the send's common parts. attr_editor/app.py puts it into both editors' screens (Handler.page_transform). It works
// on the globals both pages keep under the same names: selected, confirmDiscard and openBuilding.
'use strict';

const place = { tile: '', bid: '' };   // the building the page is opened on

// The address keeps naming the building (and a tone label, and the copy the next send takes the place of), so a
// reload comes back to them
function updateUrl() {
  const q = new URLSearchParams({ tile: place.tile, bid: place.bid });
  if (window._toneLabel) q.set('label', window._toneLabel);
  if (earlier) q.set('copy', earlier);
  history.replaceState(null, '', '?' + q.toString());
}

// The header's ways out (the hub hands them in window.CITYGML.nav): back to the chooser on this building's tile, and
// the other tools on this building; with unsent edits each asks first (the page's confirmDiscard)
function headerLinks() {
  const q = `?tile=${encodeURIComponent(place.tile)}&bid=${encodeURIComponent(place.bid)}`;
  const nav = window.CITYGML.nav;
  const links = [[t('common.choose_other_building'), nav.chooser + q],
    ...nav.tools.filter(x => x.url !== location.pathname).map(x => [t('common.open_in_tool', { tool: x.label }), x.url + q])];
  for (const [text, href] of links) {
    const a = document.createElement('a');
    a.className = 'hubBack';
    a.textContent = text;
    a.href = href;
    a.onclick = e => { if (!confirmDiscard()) e.preventDefault(); };
    $('header').appendChild(a);
  }
}

// The copy the next send takes the place of (the draft's 3.16): the copy the page was opened on (`&copy=<commit>`),
// else the last send that did not end as received; a received send leaves none. The page sends it as `earlier`.
let earlier = new URLSearchParams(location.search).get('copy') || '';
function earlierAfter(e) { if (e && e.data && e.data.copy) earlier = e.data.copy; }

// A line above the change bar about the copy the page was opened on: what is shown and what was left out
function copyNote(lines) {
  let el = $('copyNote');
  if (!el) {
    el = document.createElement('div');
    el.id = 'copyNote';
    $('changeBar').before(el);
  }
  el.textContent = lines.join('\n');
}

// At start: the building the address names (or the copy's); without one the person is sent to the chooser. On a copy,
// the page's showCopy(copy) puts what was sent back (nothing is sent by it)
async function openFromUrl() {
  const q = new URLSearchParams(location.search);
  let tile = q.get('tile'), bid = q.get('bid'), copy = null;
  if (earlier) {
    try {
      copy = await api('/api/copy' + location.pathname + encodeURIComponent(earlier));   // the page's own: /attr/ or /tex/
      tile = copy.tile;       // a copy opens on its own building: another tile or building in the address is not used with it
      bid = copy.building;
    } catch (e) {
      earlier = '';   // nothing to take the place of
      copyNote([e.message]);
    }
  }
  if (!tile || !bid) {
    location.replace(window.CITYGML.nav.chooser);
    return;
  }
  Object.assign(place, { tile, bid });
  headerLinks();
  updateUrl();
  if (await openBuilding() && copy) await showCopy(copy);
}

// What a send will do, from /api/submission: [label, HTML] rows (account, author, then the page's
// own rows) and the city it goes to as a line of its own ([HTML]); each editor lays them out its own way
function submissionRows(s, own) {
  const idn = s.identity || {};
  return [
    [t('common.confirm_account'), s.account ? `<b>@${esc(s.account)}</b>`
      : `<span style="color:var(--danger)">${t('common.confirm_no_account')}</span>`],
    [t('common.confirm_identity'), (idn.name || idn.email)
      ? `${esc(idn.name)} &lt;${esc(idn.email)}&gt;` : t('common.confirm_identity_unset')],
    ...own,
    [t('common.confirm_destination', {city: `<b>${esc(s.upstream || '')}</b>`})],
  ];
}

// What the person agrees to by sending: the city's own policy text at the version the send records (from /api/submission);
// the version is sent back with the proposal, so the record is the text that was shown
let shownPolicy = '';
function policyHtml(s) {
  shownPolicy = (s.policy && s.policy.version) || '';
  if (!s.policy) return '';
  return `<div class="policyBox"><b>${t('common.agree_policy', {version: esc(s.policy.version)})}</b>` +
    `<pre style="white-space:pre-wrap;max-height:12em;overflow:auto;font-size:11px;margin:4px 0">${esc(s.policy.text)}</pre></div>`;
}

// One row of the confirmation: a label and its value, or a line of its own
function confirmRow([k, v], th = '<th>', td = '<td>') {
  return v === undefined ? `<tr><td colspan="2">${k}</td></tr>` : `<tr>${th}${k}</th>${td}${v}</td></tr>`;
}

// While a send runs (one request, two minutes and more: the kit waits before the data goes in)
function sendingHtml() {
  return '<span class="spinner"></span> ' +
    t('common.send_sending');
}

// While a send runs, nothing looks like cancelling it or can start another (it goes on whatever the page shows, and
// its return clears the edits): Cancel is gone, the dialog's fields and all behind the dialog take no input, and
// leaving or reloading the tab asks first. The pages call it with false as soon as the send has ended either way.
function whileSending(on) {
  $('btnCancel').style.display = on ? 'none' : '';
  for (const id of ['prReason', 'ccAgree']) if ($(id)) $(id).disabled = on;
  for (const el of document.body.children) if (el.id !== 'modalBack') el.inert = on;
  window.onbeforeunload = on ? e => { e.preventDefault(); e.returnValue = ''; } : null;
}

// A send whose request ended without any answer (the computer slept, the connection broke) may still have gone:
// api() puts `data` on every error the server answered, so one without it had no answer. The pages then leave
// sending again to a newly opened dialog.
function unanswered(e) {
  if (!('data' in e)) {
    e = new Error(t('common.send_no_answer'));
    e.noAnswer = true;
  }
  throw e;
}

// What the page says once a send is received (POST /api/send/attr or /api/send/tex): its number and the address on GitHub. A send that
// did not end as received is an error with a sentence of its own (the page keeps the work: earlierAfter)
function sentHtml(res) {
  earlier = '';
  const head = res.arrived
    ? t('common.send_arrived', {n: res.arrived})
    : t('common.send_received', {n: res.receipt});
  return `<b>${head}</b>` +
    `<br><a href="${esc(res.issueUrl)}" target="_blank" rel="noopener">${t('common.sent_view_github')}</a>` +
    (res.earlierNote ? '<br>' + esc(res.earlierNote) : '') +
    (res.checks ? '<br>' + esc(res.checks) : '');   // the checks' notes (#106), composed by the server
}
