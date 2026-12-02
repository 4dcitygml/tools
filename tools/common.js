// Copyright (c) 2026 4dcitygml
// SPDX-License-Identifier: Apache-2.0
// What every screen of the tools shares. runtime.page puts it into each screen after the language pack.
'use strict';

const $ = id => document.getElementById(id);

// Without an injected language pack: the key, with the parameters filled in
window.t = window.t || ((k, p) => {
  let s = k;
  if (p) for (const key in p) s = s.split('{' + key + '}').join(p[key]);
  return s;
});

// Text for HTML, in content and in attribute values
function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
}

// A call to the tool's own server: GET, or POST of `body` as JSON. A failed call throws an
// Error whose `data` is the server's answer (null when there was none).
async function api(path, body) {
  const r = await fetch(path, body === undefined ? undefined
    : {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  const j = await r.json().catch(() => null);
  if (!r.ok || !j || (j.ok === false && j.error)) {
    const e = new Error((j && j.error) || `HTTP ${r.status}`);
    e.data = j;
    throw e;
  }
  return j;
}

// A short note in the page's #toast element
function toast(msg) {
  const el = document.getElementById('toast'); if (!el) return;
  el.textContent = msg; el.style.display = 'block';
  clearTimeout(el._h); el._h = setTimeout(() => el.style.display = 'none', 3500);
}

function ago(iso) {
  if (!iso) return '';
  const sec = (Date.now() - new Date(iso).getTime()) / 1000;
  if (sec < 3600) return t('common.ago_min', {n: Math.max(0, Math.floor(sec / 60))});
  if (sec < 86400) return t('common.ago_hour', {n: Math.floor(sec / 3600)});
  return t('common.ago_day', {n: Math.floor(sec / 86400)});
}

// The pixel box a face's UVs cover in a w×h atlas (CityGML's UV origin is bottom-left, a canvas's
// top-left): the texture editor paints into it, the 3D view cuts it out
function uvBox(uvs, iw, ih) {
  let u0 = Infinity, u1 = -Infinity, v0 = Infinity, v1 = -Infinity;
  for (const [u, v] of uvs) {
    if (u < u0) u0 = u;
    if (u > u1) u1 = u;
    if (v < v0) v0 = v;
    if (v > v1) v1 = v;
  }
  return {
    x: Math.round(u0 * iw), y: Math.round((1 - v1) * ih),
    w: Math.max(1, Math.round((u1 - u0) * iw)),
    h: Math.max(1, Math.round((v1 - v0) * ih)),
  };
}

// The desktop icon for this city; the result goes into #shortcutResult
async function makeShortcut() {
  const out = document.getElementById('shortcutResult');
  const show = text => { if (out) out.textContent = ' ' + text; };
  show('…');
  try {
    const r = await api('/api/shortcut', {});
    show(t('common.shortcut_done', {name: r.name}));
  } catch (e) {
    show(t('common.shortcut_failed', {reason: e.message}));
  }
}

// Restart with the installed newer version (the hub's "ready" band, on the dashboard and in settings): the server lets a
// running send finish, ends, and its launcher starts the new version in the same terminal. `out` shows the server's words
// for where that stands; the page reloads once the hub went away and answers again, or says after about 60 s without
// one how to start the tools by hand.
let toolRestarting = false;   // meanwhile the stop banner and the error banner stay away
async function restartTools(out) {
  toolRestarting = true; $('stopBanner')?.remove();
  let said;
  try { said = await api('/api/restart', {}); } catch (e) { toolRestarting = false; out.textContent = e.message; return; }
  out.textContent = said.waiting;
  let gone = 0;
  const poll = async () => {
    const answered = await api('/api/status').then(() => true, () => false);
    if (answered && gone) return location.reload();   // the hub went away and answers again
    if (!answered && !gone) { gone = Date.now(); out.textContent = said.restarting; }
    if (gone && Date.now() - gone > 60000) { out.textContent = said.failed; return; }
    setTimeout(poll, 1000);
  };
  poll();
}

// Unexpected errors on screen, so they are seen without opening the console
window.addEventListener('error', ev => showErrBanner(ev.message));
window.addEventListener('unhandledrejection', ev => showErrBanner(String(ev.reason)));
function showErrBanner(msg) {
  if (toolStopped || toolRestarting) return;   // the stop banner or the restart says why every call fails
  banner('errBanner', t('common.err_banner', {msg})).onclick = ev => ev.currentTarget.remove();
}
function banner(id, text) {   // its look: common.css
  let b = $(id);
  if (!b) {
    b = document.createElement('div');
    b.id = id;
    document.body.appendChild(b);
  }
  b.textContent = text;
  return b;
}

// The tool is a program running in a terminal window: when that window is closed, the page
// stays but nothing works. Any answer of the page's own server means it runs; only a failed
// connection means it stopped (no route of its own: the page itself is asked).
let toolStopped = false;
function heartbeat() {
  if (toolRestarting) return;   // restartTools follows the server meanwhile
  fetch(location.pathname, {method: 'HEAD', cache: 'no-store'}).then(() => {
    toolStopped = false;
    $('stopBanner')?.remove();
  }, () => {
    toolStopped = true;
    $('errBanner')?.remove();
    banner('stopBanner', t('common.tool_stopped'));
  });
}

// An editor's page links back to the hub (its values name the hub's page: "/" of the same server)
function hubBackLink() {
  const hub = window.CITYGML && window.CITYGML.hub;
  if (!hub) return;
  const a = document.createElement('a');
  a.href = hub;
  a.className = 'hubBack';
  a.textContent = t('common.back_to_hub');
  (document.querySelector('header, #header') || document.body).prepend(a);
}

window.addEventListener('DOMContentLoaded', () => {
  hubBackLink();
  setInterval(heartbeat, 5000);
});
