// Copyright (c) 2026 4dcitygml
// SPDX-License-Identifier: Apache-2.0
// What the attribute and the texture editor share (T0; before, each page kept its own copy): the
// city's map with its tiles and buildings, and the page address that names the tile and the
// building. attr_editor/app.py puts it into both editors' screens (Handler.page_transform). It works on
// the globals both pages keep under the same names: map, tiles, currentTile, selected,
// footprintLayers, loadTile and selectBuilding.
'use strict';

const FOOTPRINT = { color: '#555', weight: 1, fillColor: '#4fc3f7', fillOpacity: 0.35 };
const FOOTPRINT_SELECTED = { color: '#d97706', weight: 2.5, fillColor: '#fbbf24', fillOpacity: 0.55 };

// The city's map (its centre, zoom and base layer from the server; a world view without them)
function editorMap() {
  const cfg = window.CITYGML.map;
  const m = L.map('map').setView(cfg.center || [20, 0], cfg.zoom || 2);
  const plan = cfg.basemaps.plan;
  L.tileLayer(plan.url, { maxZoom: plan.maxZoom, attribution: plan.attribution }).addTo(m);
  return m;
}

// The tiles as blue squares (label(tile) is the tooltip); a click opens the tile
function drawTiles(label) {
  const layer = L.layerGroup().addTo(map);
  for (const tile of tiles) {
    if (!tile.bounds) continue;
    const rect = L.rectangle([[tile.bounds[0], tile.bounds[1]], [tile.bounds[2], tile.bounds[3]]],
      { color: '#0969da', weight: 1, fillOpacity: 0.04 }).addTo(layer);
    rect.bindTooltip(label(tile), { sticky: true });
    rect.on('click', () => loadTile(tile.code));
  }
  return layer;
}

// The open tile's buildings as footprints (a click selects one); the map moves to the tile
function drawFootprints() {
  footprintLayers.forEach(l => map.removeLayer(l));
  footprintLayers.clear();
  for (const b of currentTile.buildings) {
    if (!b.footprint || b.footprint.length < 3) continue;
    const poly = L.polygon(b.footprint, FOOTPRINT).addTo(map);
    poly.on('click', () => selectBuilding(b));
    poly.bindTooltip(b.buildingID || b.gid, { sticky: true });
    footprintLayers.set(b.gid, poly);
  }
  const b0 = currentTile.bounds;
  if (b0) map.fitBounds([[b0[0], b0[1]], [b0[2], b0[3]]]);
}

function highlightFootprint(gid) {
  footprintLayers.forEach((poly, g) => poly.setStyle(g === gid ? FOOTPRINT_SELECTED : FOOTPRINT));
}

// The address names the open tile and building (and a tone label), so a reload comes back to them
function updateUrl() {
  const q = new URLSearchParams();
  if (currentTile) q.set('tile', currentTile.code);
  if (selected) q.set('bid', selected.gid);
  if (window._toneLabel) q.set('label', window._toneLabel);
  if (earlier) q.set('copy', earlier);   // a reload keeps naming the copy the next send takes the place of
  history.replaceState(null, '', '?' + q.toString());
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

// At start: the tile and building the address names (or the copy's), else the whole city in view; on a copy, the
// page's showCopy(copy) puts what was sent back (nothing is sent by it)
async function openFromUrl() {
  const q = new URLSearchParams(location.search);
  let tile = q.get('tile'), bid = q.get('bid'), copy = null;
  if (earlier) {
    try {
      copy = await api('/api/copy/' + encodeURIComponent(earlier));
      tile = copy.tile;       // a copy opens on its own building: another tile or building in the address is not used with it
      bid = copy.building;
    } catch (e) {
      earlier = '';   // nothing to take the place of
      copyNote([e.message]);
    }
  }
  if (tile) {
    await loadTile(tile);
    if (bid && currentTile) {
      const b = currentTile.buildings.find(x => x.gid === bid);
      if (b) {
        await selectBuilding(b, true);
        if (copy) await showCopy(copy);
      }
    }
  } else if (tiles.length) {
    const bs = tiles.map(tile => tile.bounds).filter(Boolean);
    if (bs.length) map.fitBounds(bs.map(b => [[b[0], b[1]], [b[2], b[3]]]).flat());
  }
}

// What a send will do, from /api/submission: [label, HTML] rows (account, author, then the page's
// own rows) and the city it goes to as a line of its own ([HTML]); each editor lays them out its own way
function submissionRows(s, own) {
  const idn = s.identity || {};
  return [
    [t('common.confirm_account', 'GitHub account'), s.account ? `<b>@${esc(s.account)}</b>`
      : `<span style="color:var(--danger)">${t('common.confirm_no_account', 'none connected for this city')}</span>`],
    [t('common.confirm_identity', 'Name recorded with the proposal'), (idn.name || idn.email)
      ? `${esc(idn.name)} &lt;${esc(idn.email)}&gt;` : t('common.confirm_identity_unset', '(not set — choose the account in the hub first)')],
    ...own,
    [t('common.confirm_destination', 'Sent to: {city}', {city: `<b>${esc(s.upstream || '')}</b>`})],
  ];
}

// What the person agrees to by sending: the city's own policy text at the version the send records (from /api/submission);
// the version is sent back with the proposal, so the record is the text that was shown
let shownPolicy = '';
function policyHtml(s) {
  shownPolicy = (s.policy && s.policy.version) || '';
  if (!s.policy) return '';
  return `<div class="policyBox"><b>${t('common.agree_policy', "By sending you agree to the city's data contribution policy (version {version}), shown here.", {version: esc(s.policy.version)})}</b>` +
    `<pre style="white-space:pre-wrap;max-height:12em;overflow:auto;font-size:11px;margin:4px 0">${esc(s.policy.text)}</pre></div>`;
}

// One row of the confirmation: a label and its value, or a line of its own
function confirmRow([k, v], th = '<th>', td = '<td>') {
  return v === undefined ? `<tr><td colspan="2">${k}</td></tr>` : `<tr>${th}${k}</th>${td}${v}</td></tr>`;
}

// While a send runs (one request, two minutes and more: the kit waits before the data goes in)
function sendingHtml() {
  return '<span class="spinner"></span> ' +
    t('common.send_sending', 'Sending. This takes about two minutes. Please keep this window open.');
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
    e = new Error(t('common.send_no_answer', 'No answer came back from the editor. Your proposal may have been sent, or may still be on its way. Wait a few minutes and look under "My proposals" in the hub before you send it again.'));
    e.noAnswer = true;
  }
  throw e;
}

// What the page says once a send is received (POST /api/pr): its number and the address on GitHub. A send that
// did not end as received is an error with a sentence of its own (the page keeps the work: earlierAfter)
function sentHtml(res) {
  earlier = '';
  const head = res.arrived
    ? t('common.send_arrived', 'Your earlier proposal had already arrived (No. {n}); nothing was sent a second time.', {n: res.arrived})
    : t('common.send_received', "Your proposal has been received (No. {n}) and can be read on GitHub. The automated checks run first, then the city's people look at it. Where it stands is shown under \"My proposals\" in the hub.", {n: res.receipt});
  return `<b>${head}</b>` +
    `<br><a href="${esc(res.issueUrl)}" target="_blank" rel="noopener">${t('common.sent_view_github', 'View your proposal on GitHub')}</a>` +
    (res.earlierNote ? '<br>' + esc(res.earlierNote) : '') +
    (res.checks ? '<br>' + esc(res.checks) : '');   // the checks' notes (#106), composed by the server
}
