#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Lightweight tests for first-time setup of the integrated frontend (hub) (#59 / #86).

Verifies what can be checked without touching the network or real GitHub:
- Token substitution in the setup screen HTML (no unreplaced `%%` remains)
- Auth (device flow) state machine: start guard, pending approval, success, failure, timeout
  (HTTP is stubbed out; nothing goes over the network)
- No fork: the clone is made from the city itself, and a clone of v2 gets the city as origin
- Automatic clone-destination selection (never asks the user)
A real clone from GitHub is never made."""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from tests.machine import require
from tests.repos import GitRepo, git
from tests.support import (MUNICH, EnglishEnv, TempHome, accounts, catalog_file, fake_git, i18n_loader, kit_fake,
                           load_app, reset_git, runtime)
import dialects

PLATEAU_NOT_SOURCES = dialects.dialect("plateau").sources.not_sources   # 898 unknown, 999 not created

REPO_ROOT = Path(__file__).resolve().parent.parent
hub = load_app("hub_app", "tools/hub/app.py")
attr = load_app("attr_app", "tools/attr_editor/app.py")
tex = load_app("tex_app", "tools/tex_editor/app.py")


def setup_html(mode="setup"):
    """The setup / account screen as the hub serves it (values injected, English)."""
    with TempHome():
        return runtime.page((hub.APP_DIR / "setup.html").read_bytes(), "hub", None, {
            "UPSTREAM": "https://github.com/4dcitygml/sample-munich-station", "DEFAULT_DEST": "/tmp/dest", "MODE": mode,
        }).decode("utf-8")


_EnglishEnv = EnglishEnv   # the display language pinned to en (tests/support.py)

# The English a person reads: the pages and the tools name catalog keys only (no inline English, 274782f), so a
# sentence is seen when the page names a key whose English catalog entry says it.
EN = {}
for _catalog in sorted((REPO_ROOT / "tools" / "i18n" / "catalogs").glob("*/en.json")):
    EN.update(json.loads(_catalog.read_text(encoding="utf-8")))


def seen(source: str) -> str:
    """The page or code as a person reads it in English: the text itself, then the English of every catalog key it names
    (quoted, as t('key'), tr("key") or data-i18n="key")."""
    return "\n".join([source] + [text for key, text in EN.items()
                                  if isinstance(text, str) and (f"'{key}'" in source or f'"{key}"' in source)])


class TestSetupHtml(unittest.TestCase):
    def test_no_token_left(self):
        self.assertNotIn("%%", setup_html())

    def test_invite_flow_is_removed(self):
        # Public operation only (#9): no invitation wait, application flow, or mode branching
        h = setup_html()
        for token in ("%%INVITE%%", "copyInvite", "Waiting for an invitation"):
            self.assertNotIn(token, h)
        self.assertIn("The city data cannot be reached", h)

    def test_two_steps_three_screens_and_no_url_input(self):
        # v3: connect, then import from the city; no step that finds or creates a copy on GitHub
        h = setup_html()
        for fn in ("screenConnect", "screenClone", "screenDone"):
            self.assertIn(fn, h)
        for gone in ("screenFork", "doFork", "/api/setup/fork", "s.fork", "forkError", "hub.setup_step_fork"):
            self.assertNotIn(gone, h)
        self.assertIn("const STEPS = [t('hub.setup_step_connect'),\n  t('hub.setup_step_clone')];", h)
        self.assertEqual((EN["hub.setup_step_connect"], EN["hub.setup_step_clone"]), ("Connect", "Import"))
        # Zero input fields as a rule; only the destination override (folded into "Advanced
        # settings").
        self.assertEqual(h.count("<input"), 1)
        self.assertIn('id="dest"', h)
        self.assertNotIn("fork URL", h)

    def test_device_flow_explains_tab_round_trip_before_opening_github(self):
        h = setup_html()
        self.assertIn("Copy the code and open GitHub", h)
        self.assertIn("close the GitHub tab", h)
        self.assertIn("← Return here", h)
        self.assertIn("document.visibilityState === 'hidden'", h)
        # Never auto-jump to another tab right after connecting; open only via the explicit button after reading the explanation.
        self.assertNotIn("window.open(r.verifyUrl", h)
        self.assertIn("function openVerification", h)

    def test_oauth_security_email_is_explained(self):
        h = setup_html()
        self.assertIn("A third-party OAuth application has been added to your account", h)
        self.assertIn("It is unrelated to any Mac prompt", h)
        self.assertIn("no reply or action inside the email is needed", h)

    def test_account_is_an_explicit_choice_never_a_silent_reuse(self):
        # hub-v1.2.1: a saved connection, this computer's GitHub CLI and a new sign-in are
        # three buttons on the account screen; nothing connects without a click.
        h = setup_html()
        self.assertNotIn("s.reusedAuth", h)
        for fn in ("doUse(", "doMachine()"):
            self.assertIn(fn, h)
        for key in ("hub.account_use_machine", "hub.account_use_saved", "hub.account_use_new", "hub.account_title"):
            self.assertIn(key, h)
        self.assertIn("Which GitHub account should this city use?", h)
        # The clone-exists case shows the account screen, then goes to the dashboard.
        self.assertIn("if (MODE === 'account' && st && st.login) { location.replace('/'); return; }", h)
        self.assertIn("if (!s || MODE === 'account') return 0;", h)

    def test_template_values_are_json_escaped(self):
        # A Windows destination with backslashes must survive as a JS string literal, and a
        # value must not be able to close the script block.
        html = runtime.page(b"<html><head></head><body></body></html>", "hub", None,
                            {"DEFAULT_DEST": "C:\\Users\\someone\\Documents\\CityGML Data (x)", "X": "</script><b>"}).decode("utf-8")
        self.assertIn('window.CITYGML = {"DEFAULT_DEST": "C:\\\\Users\\\\someone', html)
        self.assertNotIn("</script><b>", html)
        self.assertIn("const { UPSTREAM, DEFAULT_DEST, MODE, START } = window.CITYGML;", setup_html())

    def test_clone_steps_explain_waiting_and_safe_retry(self):
        h = seen(setup_html())
        self.assertNotIn("Creating (up to 1 minute)", h)   # the copy on GitHub (v2) is gone
        self.assertIn("Received so far: <b>{amount}</b>", h)   # what was measured, not a size said in advance (#58)
        for step in ("hub.setup_phase_receive", "hub.setup_phase_write", "hub.setup_phase_open"):
            self.assertIn(f"t('{step}')", h)
        self.assertNotIn("animation:slide", h)               # no bar that moves by itself: it would hide a real stop
        self.assertNotIn("several GB", h)
        self.assertIn("Import again to an empty location", h)
        self.assertIn("The partial data is kept, not deleted", h)
        self.assertIn("st.dest !== c.dest", h)

    def test_completion_waits_for_explicit_start_and_sets_welcome(self):
        h = seen(setup_html())
        self.assertIn('first press "Open" on "Choose a building"', h)
        self.assertIn("location.href='/?welcome=1'", h)
        self.assertNotIn("if (st.active) { location.href = '/';", h)
        self.assertIn("if (st.active && MODE !== 'account') { clearTimeout(timer);", h)

    def test_status_poll_keeps_current_screen_on_temporary_error(self):
        h = setup_html()
        self.assertIn("try {\n    const s = await api('/api/setup/status');", h)   # a failed answer throws (common.js)
        self.assertNotIn("Check your internet connection and wait", h)   # #57: a stopped hub is not the internet
        self.assertIn("Checking the connection status", h)


class TestPostSetupDashboard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = seen((REPO_ROOT / "tools" / "hub" / "index.html").read_text(encoding="utf-8"))

    def test_first_dashboard_has_one_recommended_action(self):
        self.assertIn('id="welcome"', self.html)
        self.assertIn("Ready to go — what to do first", self.html)
        self.assertIn("Attribute Editor", self.html)
        self.assertIn("Start here", self.html)
        self.assertIn("opens in a new tab", self.html)
        self.assertIn("firstSession ? '/choose/?welcome=1' : '/choose/'", self.html)   # the welcome moves to the chooser

    def test_welcome_can_be_dismissed_and_query_removed(self):
        self.assertIn('id="welcomeDismiss"', self.html)
        self.assertIn("history.replaceState", self.html)
        self.assertIn("hubQuery.delete('welcome')", self.html)

    def test_admin_panel_only_for_reviewers_and_hidden_by_demo_query(self):
        # hidden until the account's permission says it can approve; residents never see it
        self.assertIn('<section id="reviewEntry" hidden>', self.html)
        self.assertIn("api('/api/screen/permission')", self.html)
        self.assertIn("if (connected && showAdminPanel)", self.html)
        self.assertIn("$('reviewEntry').hidden = !can", self.html)
        self.assertIn("if (!!g.login !== ghWasConnected) loadReviewEntry(!!g.login)", self.html)
        self.assertIn("const adminPanelMode = (hubQuery.get('admin') || 'on').toLowerCase()", self.html)
        self.assertIn("!['off', '0', 'false'].includes(adminPanelMode)", self.html)
        self.assertIn("queryString ? `?${queryString}`", self.html)

    def test_github_failure_does_not_block_local_tools(self):
        self.assertIn("The tools remain fully usable.", self.html)
        self.assertIn("const statusTask", self.html)
        self.assertIn("Promise.all", self.html)
        self.assertIn('id="openChooser"', self.html)   # the one tool entry is in the page itself, no request can fail it

    def test_the_proposers_list_leads_to_the_issue_and_offers_no_re_run(self):
        # v3: a proposal is its issue; the city's script takes a re-run only from the city's people, and the proposer's
        # row has no checks of the city's copy to show
        for gone in ("/retry", "data-retry", "retryCi", "hub.retry_ci", "hub.retry_confirm", "it.retry", "checksHint", "it.checks", "it.reacted"):
            self.assertNotIn(gone, self.html)
        self.assertIn('href="${esc(it.url)}"', self.html)
        self.assertIn("function againPart(it)", self.html)
        self.assertNotIn("/again'", self.html)      # the old way (a branch `again/<n>` made by the hub) is gone

    def test_each_state_of_a_proposal_is_shown_with_what_follows_from_it(self):
        # the row: the issue is the link; taken in, the published copy beside it; to be sent again, what the checks
        # found and the way to open it again
        node = require("node")
        common = (REPO_ROOT / "tools" / "common.js").read_text(encoding="utf-8")
        body = self.html[self.html.index("function statePill(it, proposal) {"):self.html.index("// Open the editor on the copy of what was sent")]
        script = ("globalThis.window = globalThis; globalThis.addEventListener = () => {}; globalThis.document = {addEventListener() {}};\n" + common
                  + "\nconst EN = " + json.dumps(EN) + ";\nconst t = (key) => key + '|' + (EN[key] ?? '(no English)');\n" + body + """
const row = (extra) => rows([{number: 4, title: 'T', url: 'https://example.invalid/c/issues/4', updated: 'x', status: 'screening', next: 'wait', ...extra}], 'proposal');
console.log(JSON.stringify({
  waiting: row({}), merged: row({status: 'merged', next: 'done', pull_request: 'https://example.invalid/c/pull/9'}),
  public: row({status: 'public', pull_request: 'https://example.invalid/c/pull/9'}),
  failed: row({status: 'failed', next: 'again', reason: 'What it found <b>x</b>', open: {url: '/attr/', tile: '53394611', bid: 'bldg-1', copy: 'c0ffee'}}),
  returned: row({status: 'returned', next: 'again', reason: 'a reason', open: null}),
  closed: row({status: 'closed', next: 'again', reason: 'the fixed line', open: {url: '/tex/', tile: 'T', bid: 'B', copy: 'c1'}}),
  stalled: row({status: 'stalled', next: 'again', open: null}),
  ordered: row({number: null, url: null, status: 'order', next: 'wait', open: null}),
  issue: rows([{number: 5, title: 'Q', url: 'u', updated: 'x', state: 'open', comments: 2}], 'issue')}));""")
        run = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)
        out = json.loads(run.stdout.strip().splitlines()[-1])
        self.assertNotIn("<button", "".join(out[name] for name in ("waiting", "merged", "public", "returned", "stalled", "ordered", "issue")))
        self.assertIn('href="https://example.invalid/c/issues/4"', out["waiting"])
        for name, pill in (("waiting", "wait"), ("public", "wait"), ("merged", "done"), ("failed", "again"), ("returned", "again"), ("closed", "again"), ("stalled", "again"),
                           ("ordered", "wait")):
            self.assertIn(f'class="pill {pill}">hub.pill_{pill}|', out[name], name)       # three pills, by what the kit says comes next
        self.assertIn("hub.line_merged|", out["merged"])                                  # and one line that says which case
        self.assertIn('href="https://example.invalid/c/pull/9"', out["merged"])
        self.assertIn("hub.proposal_copy|Published copy", out["merged"] + out["public"])  # the copy is linked whenever there is one
        self.assertNotIn("pull/9", out["waiting"])
        self.assertIn("hub.line_stalled|", out["stalled"])
        self.assertIn("hub.line_failed|", out["failed"])
        self.assertIn("What it found &lt;b&gt;x&lt;/b&gt;", out["failed"])         # the run's result, as text
        # "Open again" opens the editor on the copy: the editor's page, the building and the copy are on the button
        self.assertIn('<button class="again" data-url="/attr/" data-tile="53394611" data-bid="bldg-1" data-copy="c0ffee">hub.proposal_again|Open again</button>', out["failed"])
        self.assertIn('data-url="/tex/"', out["closed"])
        self.assertNotIn("hub.line_not_kept", out["failed"] + out["closed"])   # a copy that opens says nothing of "not kept"
        self.assertIn("hub.line_not_kept|", out["returned"] + out["stalled"])                           # one this computer cannot open says so, and offers nothing
        # what this computer has still to send: one line, no number, no link and nothing to press
        self.assertEqual(out["ordered"].count('<div class="line">'), 1)
        self.assertIn('<div class="line">hub.line_order|Not on GitHub yet: the hub sends it.', out["ordered"])
        self.assertIn('<span class="num"></span>', out["ordered"])
        self.assertNotIn("<a href", out["ordered"])
        self.assertIn('<div class="line">hub.line_closed|It was not taken up. Send the proposal again.</div>', out["closed"])      # a closed one shows the translated line, not the kit's English reason
        self.assertIn("hub.reply_yes|", out["issue"])

    def test_the_proposers_words_name_no_github_mechanics(self):
        # a proposer is told "proposal", never the mechanics; GitHub is named only as the place of the link
        # the Japanese words for these mechanics are the catalogs' own: the branch row of the hub's status, and the
        # katakana words of the checks' closing line (pull request, push)
        ja_words = [catalog_file("hub", "ja")["hub.stat_branch"]] + re.findall("[\u30a0-\u30ff]+", catalog_file("ci", "ja")["ci.resubmit_outro"])
        banned = re.compile(r"pull request|\bPR\b|\bissue|\bfork|\bpush|\bbranch|\bcommit|Pull Request|"
                            + "|".join(map(re.escape, ja_words))
                            + r"|Branch|Commit|Fork|Zweig|Ticket", re.IGNORECASE)
        for lang in ("en", "ja", "de"):
            catalog = catalog_file("hub", lang)
            for key in ("hub.pill_wait", "hub.pill_again", "hub.pill_done", "hub.line_checking", "hub.line_screening", "hub.line_public",
                        "hub.line_merged", "hub.line_stalled", "hub.line_failed", "hub.line_returned", "hub.line_closed", "hub.proposal_copy", "hub.proposal_result",
                        "hub.proposal_again", "hub.line_order", "hub.line_not_kept"):
                with self.subTest(lang=lang, key=key):
                    self.assertIsNone(banned.search(catalog[key]))
            for key in ("hub.line_sending", "hub.line_nothing_sent", "hub.line_may_not_have_arrived",      # no row says them any more
                        "hub.retry_ci", "hub.retry_confirm", "hub.retry_requesting", "hub.retry_accepted",
                        "hub.retry_accepted_toast", "hub.retry_failed_prefix", "hub.checks_fix_label", "hub.checks_own_fix_label"):
                self.assertNotIn(key, catalog)

    def test_feedback_is_written_on_github(self):
        # V4: the in-hub form (about 250 lines) goes; the hub links to the city's own issue page,
        # whose forms (the organisation's .github) are GitHub's
        self.assertIn('id="feedbackOpen"', self.html)
        self.assertIn("s.issuesUrl", self.html)
        self.assertNotIn("feedbackBack", self.html)
        self.assertNotIn("/api/feedback", self.html)
        self.assertFalse(hasattr(hub.Hub, "submit_feedback"))


class TestChooserFirstUse(unittest.TestCase):
    """The first session's guide is the chooser's (item 38): the hub opens it with ?welcome=1."""
    @classmethod
    def setUpClass(cls):
        cls.html = seen((
            REPO_ROOT / "tools" / "chooser" / "index.html"
        ).read_text(encoding="utf-8"))

    def test_welcome_query_opens_beginner_guide(self):
        self.assertIn('id="firstGuide"', self.html)
        self.assertIn("q.get('welcome') !== '1'", self.html)
        self.assertIn("Getting started", self.html)
        self.assertIn("Start with the map", self.html)

    def test_guide_explains_two_stage_selection_and_safe_editing(self):
        self.assertIn("blue square", self.html)
        self.assertIn("light-blue building", self.html)
        self.assertIn("Wait until the buildings finish loading.", self.html)
        self.assertIn("Opening a building does not send anything.", self.html)
        self.assertIn("press its send button", self.html)

    def test_guide_can_be_closed_without_returning_on_refresh(self):
        self.assertIn("history.replaceState(null, '', location.pathname + (q.toString() ? '?' + q : ''))", self.html)   # the address keeps tile and bid only
        self.assertIn("guide.hidden = true", self.html)

    def test_two_stage_hint_remains_after_guide(self):
        self.assertIn("Select a blue square on the map", self.html)                          # before a tile
        self.assertIn("t('chooser.hint_pick_building', {code: tile.code})", self.html)      # after it
        self.assertIn("Choose a building on the map. Then the tools that open it appear here.", self.html)


class TestAttributeEditorFirstUse(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = seen((
            REPO_ROOT / "tools" / "attr_editor" / "index.html"
        ).read_text(encoding="utf-8"))

    def test_each_state_shows_one_next_action(self):
        self.assertIn("Next: click a value on the right that you want to change", self.html)
        self.assertIn('Next: press "Send proposal" at the bottom right', self.html)

    def test_sending_uses_beginner_language(self):
        self.assertIn("Send your proposal to the city", self.html)
        self.assertIn("The city data is not changed directly", self.html)
        self.assertNotIn("Create pull request", self.html)     # the GitHub screen of the removed fallback

    def test_local_pretest_runs_before_submission(self):
        self.assertIn('id="btnPretest"', self.html)
        self.assertIn("Check before sending", self.html)
        self.assertIn("/api/pretest", self.html)
        self.assertIn("pretestPassed", self.html)
        self.assertIn('id="btnSubmit" class="primary" disabled', self.html)

    def test_success_state_offers_a_clear_return_to_editor(self):
        self.assertIn('id="btnDoneClose"', self.html)
        self.assertIn("Close and return to the Attribute Editor", self.html)
        self.assertIn("$('modalResult').innerHTML = sentHtml(res);", self.html)
        self.assertIn("$('btnDoneClose').style.display = ''", self.html)
        self.assertIn("$('btnDoneClose').focus()", self.html)
        self.assertIn("$('btnDoneClose').onclick = closePrModal", self.html)

    def test_changed_attributes_require_an_explicit_source_before_sending(self):
        self.assertIn("Next, choose the source you checked for this change (required)", self.html)
        self.assertIn("sourceSelections = new Map()", self.html)
        self.assertIn("missingSourceKeys()", self.html)
        self.assertIn("n === 0 || missing > 0", self.html)
        self.assertIn("sourceSelections: [...sourceSelections.values()]", self.html)
        self.assertIn("code === '898' || code === '999'", self.html)

    def test_proposal_preview_is_server_rendered(self):
        # The preview is fetched from /api/send-preview (same code path as the
        # proposal text that is sent), so the client no longer duplicates the sentences.
        self.assertIn('id="prPreview"', self.html)
        self.assertIn("loadPrPreview", self.html)
        self.assertIn("/api/send-preview", self.html)
        self.assertNotIn("automaticSummary", self.html)
        self.assertIn("editor.pr_lang_note", self.html)  # repo-language mismatch note
        self.assertIn("Reason and evidence (required)", self.html)


class TestOneDistribution(unittest.TestCase):
    def test_the_hub_zip_is_the_only_client_distribution(self):
        # hub-v1.2: cities distribute no code and the editors travel inside the hub zip;
        # the earlier standalone attribute-editor zips (release-attr-editor.yml) are retired.
        # The tools-v series (release-tools.yml) carries city processing, not a client; release-publish.yml
        # is the one publishing job both call.
        workflows = sorted(p.name for p in (REPO_ROOT / ".github" / "workflows").glob("release-*.yml"))
        self.assertEqual(workflows, ["release-hub.yml", "release-publish.yml", "release-tools.yml"])
        self.assertFalse((REPO_ROOT / "tools" / "attr_editor" / "packaging").exists())
        self.assertFalse((REPO_ROOT / "tools" / "hub" / "packaging").exists())   # the installer's launchers replaced them (#59)


class TestEditor3DPreviews(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.attr_index = seen((
            REPO_ROOT / "tools" / "attr_editor" / "index.html"
        ).read_text(encoding="utf-8"))
        cls.viewer = seen((
            REPO_ROOT / "tools" / "attr_editor" / "viewer.html"
        ).read_text(encoding="utf-8"))
        cls.tex_index = (
            REPO_ROOT / "tools" / "tex_editor" / "index.html"
        ).read_text(encoding="utf-8")

    def test_attribute_editor_labels_3d_preview_and_skips_missing_lod2(self):
        self.assertNotIn("pane3dLabel", self.attr_index)          # the view's own label says the level; nothing covers its buttons
        self.assertIn("...(hasLod2 ? ['lod2', 'tex'] : [])", self.viewer)
        self.assertIn("if (lod === 'lod2' && !hasLod2) return", self.viewer)

    def test_texture_comparison_places_3d_above_flat_images(self):
        three_d = self.tex_index.index("3D comparison: before and after")
        flat = self.tex_index.index("Flat image comparison: before and after")
        face_grid = self.tex_index.index('id="faceGrid"')
        self.assertLess(three_d, flat)
        self.assertLess(flat, face_grid)
        self.assertIn('id="viewerBefore"', self.tex_index)
        self.assertIn('id="viewerAfter"', self.tex_index)

    def test_texture_comparison_syncs_camera_and_replays_changed_textures(self):
        self.assertIn("type: 'viewerCamera'", self.viewer)
        self.assertIn("m.type === 'setCamera'", self.viewer)
        self.assertIn("comparisonCameraDriver", self.tex_index)
        self.assertIn("target.postMessage({ type: 'setCamera'", self.tex_index)
        self.assertIn("function syncComparisonViewer(role)", self.tex_index)
        self.assertIn("function changedFacePreview(f)", self.tex_index)

    def test_texture_comparison_flies_to_static_building_bounds(self):
        self.assertIn("function buildingGeoPoints()", self.viewer)
        self.assertIn("const points = buildingGeoPoints().map(toLocal);", self.viewer)
        self.assertIn("new THREE.Sphere().setFromPoints(points)", self.viewer)
        self.assertIn("await flyToBuilding(1.0)", self.viewer)
        self.assertNotIn("shown.children", self.viewer)   # never the drawn objects, which texture redraws swap out

    def test_texture_comparison_renders_before_and_after_flat_canvases(self):
        self.assertIn("function renderFlatComparisons()", self.tex_index)
        self.assertIn("wallThumb(wall, 260, 130, 'before')", self.tex_index)
        self.assertIn("wallThumb(wall, 260, 130, 'after')", self.tex_index)
        self.assertIn("version === 'before' ? atlas.image", self.tex_index)

    def test_flat_comparison_has_independent_display_tone_sliders(self):
        self.assertIn("const flatTones = new Map()", self.tex_index)   # T0: one map per slider (shown, committed, pids)
        self.assertIn("toneInput.type = 'range'", self.tex_index)
        self.assertIn("? t('tex.tone_display') : t('tex.tone_submit')", self.tex_index)
        self.assertEqual((EN["tex.tone_display"], EN["tex.tone_submit"]), ("Display tone", "Tone to send"))
        self.assertIn("canvas.style.filter = `brightness(", self.tex_index)
        self.assertIn("the After tone is also applied to the sent data and the 3D preview", seen(self.tex_index))
        self.assertIn("function applySubmittedTone(pids, value)", self.tex_index)
        self.assertIn("workCanvas(face.img).getContext('2d').drawImage(adjusted", self.tex_index)
        self.assertIn("syncComparisonViewer('after')", self.tex_index)
        self.assertIn("function restoreFlatToneBases(pids)", self.tex_index)
        self.assertIn("function reapplyCommittedTones(pids)", self.tex_index)

    def test_camera_alignment_replays_vertex_mode_and_marks_selection_orange(self):
        self.assertIn("let vertexModeRequested = false", self.viewer)
        self.assertIn("if (vertexModeRequested) setVertexMode(true)", self.viewer)
        self.assertIn("marker.el.classList.toggle('selected', marker === pendingMarker || matchedIndex >= 0)", self.viewer)
        self.assertIn(".mark.selected { width: 18px; height: 18px; background: #ffa500;", self.viewer)
        self.assertIn("ev.source === $('viewerFrame').contentWindow", self.tex_index)

    def test_camera_alignment_numbers_matched_points_in_both_views(self):
        self.assertIn("m.type === 'setMatchedPoints'", self.viewer)
        self.assertIn("function circledPointNumber", self.viewer)
        self.assertIn("`${index + 1}`", self.viewer)
        self.assertIn("marker.el.firstChild.textContent = matchedIndex >= 0 ? circledPointNumber(matchedIndex)", self.viewer)
        self.assertIn("function syncCameraMarkers()", self.tex_index)
        self.assertIn("pt: camPendingPoint && camPendingPoint.slice()", self.tex_index)
        self.assertIn("syncCameraMarkers();", self.tex_index)


class TestAttributeEditorSourceAndProposalText(_EnglishEnv):
    def setUp(self):
        super().setUp()
        self.changes = [{
            "key": "storeysAboveGround#0",
            "tag": "storeysAboveGround",
            "index": 0,
            "old": "2",
            "new": "3",
            "label": "Floors above ground",
        }]
        self.codes = {"201": "Planning survey", "801": "Field survey",
                      "898": "Unknown", "999": "Not created"}

    def test_server_rejects_value_change_without_source(self):
        with self.assertRaisesRegex(ValueError, "Floors above ground"):
            attr.validate_source_selections(self.changes, [], self.codes)

    def test_server_rejects_unknown_and_uncreated_as_new_evidence(self):
        for code in ("898", "999"):
            with self.subTest(code=code), self.assertRaisesRegex(ValueError, "cannot be chosen"):
                attr.validate_source_selections(
                    self.changes,
                    [{"key": "storeysAboveGround#0", "code": code}],
                    self.codes, PLATEAU_NOT_SOURCES,
                )

    def test_server_resolves_selected_code_to_authoritative_label(self):
        selected = attr.validate_source_selections(
            self.changes,
            [{"key": "storeysAboveGround#0", "code": "801"}],
            self.codes,
        )
        self.assertEqual(
            selected["storeysAboveGround#0"],
            {"code": "801", "label": "Field survey"},
        )

    def test_proposal_text_is_plain_english_and_includes_source_column(self):
        body = attr.proposal_text(
            "13101-bldg-1",
            "bldg-1",
            self.changes,
            {"storeysAboveGround#0": {"code": "801", "label": "Field survey"}},
        )
        reason = attr.reason_text(self.changes, {"storeysAboveGround#0": {"code": "801", "label": "Field survey"}}, [], "Photo: https://example.test/evidence")
        self.assertEqual(reason, 'Checked "Field survey" and corrected "Storeys Above Ground" to "3".\n\nPhoto: https://example.test/evidence')
        self.assertNotIn("Checked", body)             # the sentence stands once, in the reason
        self.assertIn("| Item | Before | After | Confirmed source |", body)
        self.assertIn("Field survey (801)", body)
        self.assertNotIn("storeysAboveGround", body)
        self.assertNotIn("<!--sec:reason-->", body)   # the reason is a field of the proposal: the kit writes its section

    def test_proposal_text_follows_repo_language_not_ui_language(self):
        # Repo-facing text follows the repository language (lang param from
        # 4dcitygml.json), NOT the user's UI language: even with an English UI,
        # lang="ja" yields Japanese prose and Japanese attribute labels.
        self.assertEqual(os.environ.get("CITYGML_LANG"), "en")  # UI stays en
        body = attr.proposal_text(
            "13101-bldg-1",
            "bldg-1",
            self.changes,
            {"storeysAboveGround#0": {"code": "801", "label": "Field survey"}},
            lang="ja",
        )
        ja = catalog_file("attr_editor", "ja")
        self.assertEqual(attr.reason_text(self.changes, {"storeysAboveGround#0": {"code": "801", "label": "Field survey"}}, [], "", "ja"),
                         i18n_loader.translate("attr_editor", "proposal.corrected_one", lang="ja", source="Field survey",
                                               label=ja["label.storeysAboveGround"], new="3"))
        self.assertIn(ja["proposal.details_columns"], body)
        self.assertIn(i18n_loader.translate("attr_editor", "proposal.source_cell", lang="ja", label="Field survey", code="801"), body)
        self.assertNotIn("(please fill in)", body)   # no placeholder is written: the editors refuse an empty reason before they send

    def test_proposal_text_groups_multiple_changes_using_same_source(self):
        changes = self.changes + [{
            "key": "usage#0", "tag": "usage", "index": 0,
            "old": "401", "new": "402", "label": "Usage",
        }]
        sources = {
            "storeysAboveGround#0": {"code": "201", "label": "Planning survey"},
            "usage#0": {"code": "201", "label": "Planning survey"},
        }
        body = attr.reason_text(changes, sources, [], "")
        self.assertEqual(body.count('Checked "Planning survey"'), 1)
        self.assertIn("corrected the following:", body)

    def test_selected_source_is_synced_to_building_source_list(self):
        xml = b'''<?xml version="1.0" encoding="UTF-8"?>
<core:CityModel xmlns:core="http://www.opengis.net/citygml/2.0"
 xmlns:bldg="http://www.opengis.net/citygml/building/2.0"
 xmlns:gml="http://www.opengis.net/gml"
 xmlns:uro="https://www.geospatial.jp/iur/uro/3.2">
 <core:cityObjectMember>
  <bldg:Building gml:id="bldg-1">
   <core:creationDate>2026-01-01</core:creationDate>
   <bldg:measuredHeight uom="m">10</bldg:measuredHeight>
   <uro:bldgDataQualityAttribute><uro:DataQualityAttribute>
    <uro:thematicSrcDesc codeSpace="../../codelists/DataQualityAttribute_thematicSrcDesc.xml">201</uro:thematicSrcDesc>
   </uro:DataQualityAttribute></uro:bldgDataQualityAttribute>
  </bldg:Building>
 </core:cityObjectMember>
</core:CityModel>'''
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / "tile.gml"
            path.write_bytes(xml)
            repo = object.__new__(attr.Repo)
            repo.root = root
            repo._tile_cache = {}
            repo._id_rule = attr.building_identity.IdentityRule("uro:buildingID")
            repo.tile_files = lambda: {"tile": path}
            result = repo.apply_edits(
                "tile",
                "bldg-1",
                [{"tag": "measuredHeight", "index": 0, "old": "10", "new": "12"}],
                [{"key": "measuredHeight#0", "code": "801"}],
            )
            updated = path.read_text(encoding="utf-8")
        self.assertIn(">12</bldg:measuredHeight>", updated)
        self.assertIn(">801</uro:thematicSrcDesc>", updated)
        self.assertEqual(result["r28"], ["801"])


class TestBothEditorsSendOneWay(unittest.TestCase):
    def test_both_editors_make_their_order_and_wake_the_one_sender(self):
        # S10: both editors send through the attribute editor's send_proposal, which makes the order, wakes the sender and reaches GitHub nowhere
        attr_src = (REPO_ROOT / "tools" / "attr_editor" / "app.py").read_text(encoding="utf-8")
        send = attr_src[attr_src.index("    def send_proposal("):attr_src.index("    def _proposal(")]
        self.assertIn("self.ordered()", send)
        self.assertNotIn("kit_send", send)
        self.assertNotIn("keep_awake", send)
        self.assertNotIn('"branch", "-D"', attr_src)      # a branch that orders nothing any more is moved, never deleted with its commit (BC6)


class TestAttributeEditorPretest(_EnglishEnv):
    def setUp(self):
        super().setUp()
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        (root / "4dcitygml.json").write_text('{"building_id": {"type": "uro:buildingID"}, "dialect": "plateau", "data_dirs": ["city"], "crs": "EPSG:6697"}', encoding="utf-8")   # PLATEAU data
        bldg = root / "city/udx/bldg"
        bldg.mkdir(parents=True)
        codelists = root / "city/codelists"
        codelists.mkdir(parents=True)
        (codelists / "DataQualityAttribute_thematicSrcDesc.xml").write_text(
            '<gml:Dictionary xmlns:gml="http://www.opengis.net/gml">'
            '<gml:dictionaryEntry><gml:Definition>'
            '<gml:name>801</gml:name><gml:description>Field survey</gml:description>'
            '</gml:Definition></gml:dictionaryEntry></gml:Dictionary>',
            encoding="utf-8",
        )
        self.gml = bldg / "53394611_bldg_6697_op.gml"
        self.gml.write_text(
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<core:CityModel xmlns:core="http://www.opengis.net/citygml/2.0" '
            'xmlns:bldg="http://www.opengis.net/citygml/building/2.0" '
            'xmlns:gml="http://www.opengis.net/gml" '
            'xmlns:uro="https://www.geospatial.jp/iur/uro/3.2">'
            '<core:cityObjectMember><bldg:Building gml:id="gml-bldg-1">'
            '<bldg:storeysAboveGround>2</bldg:storeysAboveGround>'
            '<uro:buildingID>bldg-1</uro:buildingID>'
            '</bldg:Building></core:cityObjectMember></core:CityModel>',
            encoding="utf-8",
        )
        self.git = GitRepo(root)
        self.git.run("add", ".")
        self.git.commit("initial")
        self.repo = attr.Repo(root)
        self.payload = {
            "tile": "53394611", "gid": "gml-bldg-1",
            "reason": "Confirmed the number of storeys above ground from the field survey sheet.",
            "changes": [{
                "key": "storeysAboveGround#0",
                "tag": "storeysAboveGround", "index": 0, "old": "2", "new": "3",
                "label": "Number of storeys above ground",
            }],
            "sourceSelections": [{"key": "storeysAboveGround#0", "code": "801"}],
        }

    def tearDown(self):
        self.temp.cleanup()
        super().tearDown()

    def test_pretest_checks_proposed_bytes_without_writing_file(self):
        before = self.gml.read_bytes()
        result = self.repo.pretest(self.payload)
        self.assertTrue(result["passed"])
        self.assertEqual(result["buildingID"], "bldg-1")
        self.assertEqual(self.gml.read_bytes(), before)
        self.assertEqual(
            [item["label"] for item in result["checks"]],
            ["Changes", "Source", "Target building",
             "Changed file scope", "Source list sync"],   # the reason is written from the source: no item of its own   # the format is the checks' row before sending (#106)
        )

    def test_pretest_names_the_building_by_the_city_rule(self):
        # A city that identifies buildings by a generic attribute (building_id.type gen:<NAME>):
        # the "Target building" line names that id, like the buildingID the proposal carries.
        root = Path(self.temp.name)
        (root / "4dcitygml.json").write_text('{"building_id": {"type": "gen:BIN"}, "dialect": "plateau", "data_dirs": ["city"]}', encoding="utf-8")
        self.gml.write_text(
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<core:CityModel xmlns:core="http://www.opengis.net/citygml/2.0" '
            'xmlns:bldg="http://www.opengis.net/citygml/building/2.0" '
            'xmlns:gml="http://www.opengis.net/gml" '
            'xmlns:gen="http://www.opengis.net/citygml/generics/2.0">'
            '<core:cityObjectMember><bldg:Building gml:id="gml-bldg-1">'
            '<bldg:storeysAboveGround>2</bldg:storeysAboveGround>'
            '<gen:stringAttribute name="BIN"><gen:value>1001234</gen:value></gen:stringAttribute>'
            '</bldg:Building></core:cityObjectMember></core:CityModel>',
            encoding="utf-8",
        )
        self.git.run("add", ".")
        self.git.commit("gen id")
        repo = attr.Repo(root)
        result = repo.pretest(self.payload)
        self.assertTrue(result["passed"], result["checks"])
        self.assertEqual(result["buildingID"], "1001234")
        target = next(item for item in result["checks"] if item["label"] == "Target building")
        self.assertIn("1001234", target["detail"])
        self.assertNotIn("gml-bldg-1", target["detail"])

    def test_pretest_asks_no_reason_where_the_sources_write_it(self):
        # R1, BC15: the reason is written from the chosen sources; the proposer's words are optional notes
        self.payload["reason"] = ""
        result = self.repo.pretest(self.payload)
        self.assertTrue(result["passed"], result["checks"])
        self.assertNotIn("reason", [item["key"] for item in result["checks"]])

    def test_pretest_rejects_missing_source_before_submission(self):
        self.payload["sourceSelections"] = []
        result = self.repo.pretest(self.payload)
        self.assertFalse(result["passed"])
        source = next(item for item in result["checks"] if item["key"] == "source")
        self.assertEqual(source["status"], "fail")


class TestAttrServerMessagesJapanese(_EnglishEnv):
    """Wave 3b regression: with CITYGML_LANG=ja, server-generated messages keep returning the original Japanese."""

    def setUp(self):
        super().setUp()
        os.environ["CITYGML_LANG"] = "ja"
        self.changes = [{
            "key": "storeysAboveGround#0", "tag": "storeysAboveGround",
            "index": 0, "old": "2", "new": "3", "label": "Floors above ground",
        }]
        self.codes = {"801": "Field survey", "898": "Unknown", "999": "Not created"}
        self.ja = catalog_file("attr_editor", "ja")

    def test_unknown_code_message_matches_legacy_japanese(self):
        with self.assertRaises(ValueError) as ctx:
            attr.validate_source_selections(
                self.changes,
                [{"key": "storeysAboveGround#0", "code": "898"}],
                self.codes, PLATEAU_NOT_SOURCES,
            )
        self.assertEqual(
            str(ctx.exception),
            self.ja["editor.err_source_unknown_code"],
        )

    def test_missing_source_message_matches_legacy_japanese(self):
        with self.assertRaises(ValueError) as ctx:
            attr.validate_source_selections(self.changes, [], self.codes)
        self.assertEqual(
            str(ctx.exception),
            self.ja["editor.err_source_missing"].replace("{list}", "Floors above ground"),
        )

    def test_pretest_note_matches_legacy_japanese(self):
        self.assertEqual(
            attr.tr("editor.pretest_server_note",
                    "Detailed schema checks and more run again in the automated"
                    " checks after you send"),
            self.ja["editor.pretest_server_note"],
        )


class TestTexServerMessagesJapanese(_EnglishEnv):
    """Wave 3b regression: with CITYGML_LANG=ja, tex_editor server-generated messages keep returning the original Japanese."""

    def setUp(self):
        super().setUp()
        os.environ["CITYGML_LANG"] = "ja"

    def test_server_messages_match_legacy_japanese(self):
        self.assertEqual(
            tex.attr.tr("editor.err_too_large",   # the shared send (S10) speaks from the attribute catalog
                   "This proposal is too large to send ({size} KB; at most {limit} KB can be sent).",
                   size=600, limit=480),
            catalog_file("attr_editor", "ja")["editor.err_too_large"].replace("{size}", "600").replace("{limit}", "480"),
        )
        # list values in params are filled with the same repr as the original f-string
        self.assertEqual(
            tex.tr("tex.err_unknown_imageuri", "This imageURI does not exist in this tile: {orig}", orig=["b1"]),
            catalog_file("tex_editor", "ja")["tex.err_unknown_imageuri"].replace("{orig}", "['b1']"),
        )


class TestReleaseZipIsInstallerPayload(unittest.TestCase):
    def test_release_zip_is_an_installer_payload(self):
        # hub-v1.2.0: no entrance page and no top-level launchers are bundled; the zip
        # holds program/ only and carries the per-user launchers for the installer.
        from tests.test_bundle import build_bundle
        wf = (REPO_ROOT / ".github" / "workflows" / "release-hub.yml").read_text(encoding="utf-8")
        self.assertNotIn("%%BUNDLE_OS%%", wf)
        self.assertNotIn("READ-ME-FIRST", wf)
        for name in ("citygml.sh", "citygml.ps1", "runtime.py", "accounts.py", "git_sync.py", "shortcuts.py",
                     "scripts/pr_markers.py", "scripts/building_identity.py"):
            self.assertIn(f"{build_bundle.LIB}/{name}", build_bundle.required("macos"), name)
        self.assertFalse((REPO_ROOT / "tools" / "hub" / "getting-started.html").exists())   # the entrance page is gone


class TestReleaseWorkflowsAreGated(unittest.TestCase):
    def test_publishing_is_one_job_gated_by_the_production_environment(self):
        # docs/production-protection.md: builds and smoke tests run unattended; the
        # only job that touches a Release waits for the production approval.
        publish = (REPO_ROOT / ".github" / "workflows" / "release-publish.yml").read_text(encoding="utf-8")
        self.assertEqual(publish.count("environment: production"), 1)
        self.assertEqual(publish.count("gh release upload"), 1)
        self.assertEqual(publish.count("gh release create"), 1)
        for name in ("release-hub.yml", "release-tools.yml"):
            workflow = (REPO_ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
            release_job = workflow[workflow.index("\n  release:\n"):]
            self.assertIn("uses: ./.github/workflows/release-publish.yml", release_job, name)
            self.assertNotIn("gh release", workflow, name)
            self.assertIn("release_tag:", workflow, name)
            self.assertIn("tag: ${{ inputs.release_tag || github.ref_name }}", release_job, name)


class TestWindowsBundle(unittest.TestCase):
    """MinGit layout of the all-in-one Windows distribution and the Git selection rules."""

    @classmethod
    def setUpClass(cls):
        cls.workflow = (
            REPO_ROOT / ".github" / "workflows" / "release-hub.yml"
        ).read_text(encoding="utf-8")

    def test_the_bundle_is_defined_once_and_tested_here(self):
        # A7: the city clone carries no tools/, so the editors and the packs travel inside the
        # hub zip. What travels is the manifest in scripts/build_bundle.py (tests/test_bundle.py
        # builds and verifies it from this tree); the workflow only calls the two scripts.
        self.assertIn("scripts/build_bundle.py", self.workflow)
        self.assertIn("scripts/verify_bundle.py", self.workflow)
        rt = (REPO_ROOT / "tools" / "runtime.py").read_text(encoding="utf-8")
        self.assertIn("from i18n import i18n_loader", rt)
        self.assertIn("from themes import theme_loader", rt)
        hub_src = (REPO_ROOT / "tools" / "hub" / "app.py").read_text(encoding="utf-8")
        self.assertIn("from attr_editor import app as attr", hub_src)   # the editors are imported from next to the hub, never from a clone

    def test_release_uses_pinned_mingit_and_python(self):
        # A5/A7: build-time downloads are pinned by version URL + SHA-256 and verified before
        # extraction; no moving releases/latest reference; bundled-Python zip only (2026-08-28).
        for marker in ("MINGIT_URL:", "MINGIT_SHA256:", "PYEMBED_URL:", "PYEMBED_SHA256:", "Fetch-Verified", "Expand-Archive"):
            self.assertIn(marker, self.workflow)
        self.assertNotIn("releases/latest", self.workflow)
        self.assertNotIn("pip install pyinstaller", self.workflow)
        self.assertIn("needs: [windows, macos-zip]", self.workflow)
        self.assertIn("uses: ./.github/workflows/release-publish.yml", self.workflow)

    def test_program_folder_is_the_one_shared_location(self):
        # program/ in the bundle, tools/ in the source tree: the folder that holds runtime.py
        self.assertEqual(runtime.SHARED_DIR, REPO_ROOT / "tools")
        self.assertEqual(hub.APP_DIR.parent, runtime.SHARED_DIR)
        self.assertEqual(attr.APP_DIR.parent, runtime.SHARED_DIR)

    def test_git_is_resolved_from_the_program_folder(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            bundled = root / "PortableGit" / "cmd" / ("git.exe" if runtime.WINDOWS else "git")
            bundled.parent.mkdir(parents=True)
            bundled.touch()
            with patch.object(runtime, "SHARED_DIR", root), patch.object(runtime.shutil, "which", lambda _n: None):
                reset_git(runtime)
                self.assertEqual(Path(runtime.git_exe()), bundled)
                self.assertTrue(runtime.git_bundled())
            reset_git(runtime)

    def test_bundled_git_is_preferred_when_present(self):
        # hub-v1.2.1 writes the identity into the clone and hands credentials over per command,
        # so the computer's git configuration no longer decides which git runs: the bundle first.
        with tempfile.TemporaryDirectory() as d:
            bundled = Path(d) / "PortableGit" / "cmd" / ("git.exe" if runtime.WINDOWS else "git")
            bundled.parent.mkdir(parents=True)
            bundled.touch()
            system = str(Path(d) / "system" / "git")
            with patch.object(runtime, "SHARED_DIR", Path(d)), patch.object(runtime.shutil, "which", lambda _n: system):
                reset_git(runtime)
                self.assertEqual(runtime.git_exe(), str(bundled))
                self.assertTrue(runtime.git_bundled())
            reset_git(runtime)

    def test_path_git_is_used_without_a_bundle(self):
        with tempfile.TemporaryDirectory() as d:
            system = str(Path(d) / "system" / "git")
            with patch.object(runtime, "SHARED_DIR", Path(d)), patch.object(runtime.shutil, "which", lambda _n: system):
                reset_git(runtime)
                self.assertEqual(runtime.git_exe(), system)
                self.assertFalse(runtime.git_bundled())
            reset_git(runtime)

    def test_without_an_account_the_computers_credentials_are_never_used(self):
        # hub-v1.2.1: no account → helpers reset (anonymous fetch works, a push fails plainly);
        # the keychain / manager / global store of the computer is never consulted.
        for exe, bundled in (("C:/Program Files/Git/cmd/git.exe", False), ("C:/bundle/git.exe", True)):
            with fake_git(exe, bundled):
                self.assertEqual(runtime.git_args(net=True, store=accounts.store_for(None)), [exe, "-c", "credential.helper="])
                self.assertEqual(runtime.git_args(net=False), [exe])
                self.assertNotIn("manager", " ".join(runtime.git_args(net=True)))

    def test_network_git_uses_only_the_accounts_store_on_every_platform(self):
        # hub-v1.2.1: system Git and bundled Git alike — the account's store, the
        # computer's helper list reset, the token never in argv.
        with TempHome() as home:
            accounts.save_account("tester", "secret-token", 1)
            self.assertEqual(accounts.credentials_path("tester").read_text(encoding="utf-8"),
                             accounts.store_line("secret-token"))
            store = accounts.store_for("tester")
            self.assertEqual(store, home / ".citygml" / "auth" / "tester.git-credentials")
            for exe, bundled in (("C:/bundle/git.exe", True), ("/usr/bin/git", False)):
                with fake_git(exe, bundled):
                    args = runtime.git_args(net=True, store=store)
                    self.assertEqual(args[0], exe)
                    self.assertIn("credential.helper=", args)
                    self.assertTrue(any(a.startswith("credential.https://github.com.helper=store --file=") for a in args))
                    self.assertNotIn("secret-token", " ".join(args))
                    self.assertEqual(runtime.git_args(net=False), [exe])
            # a store path with a space is quoted for git's helper line
            spaced = home / "git credentials" / "tester.git-credentials"
            spaced.parent.mkdir()
            spaced.write_text("x")
            self.assertTrue(any("'" in a for a in runtime.git_args(net=True, store=spaced)))


class TestAuthFlow(_EnglishEnv):
    """Verifies the device-flow state machine and the account choices with HTTP stubbed out."""

    def setUp(self):
        super().setUp()
        self._home = TempHome()
        self._home.__enter__()
        self.acc = accounts
        for target, name, value in (
            (hub.session, "oauth_client_id", lambda: "test-client-id"),
            (runtime, "github_user_status", lambda token: ((200, {"login": "tester", "id": 1}) if token and token != "dead"
                                                          else (401, None) if token == "dead" else (0, None))),
            (runtime, "post_form", lambda url, f, timeout=15: {"error": "expired_token"}),
            (runtime, "git_exe", lambda: None),
        ):
            self.patch(target, name, value)
        self.session = hub.Session()
        self.session.city = "4dcitygml/sample-munich-station"
        self.mgr = self.session.account

    def tearDown(self):
        self._home.__exit__(None, None, None)
        super().tearDown()

    def patch(self, target, name, value):
        p = patch.object(target, name, value)
        p.start()
        self.addCleanup(p.stop)

    def test_requires_client_id(self):
        self.patch(hub.session, "oauth_client_id", lambda: "")
        with self.assertRaises(RuntimeError):
            self.mgr.start()

    def test_start_returns_user_code(self):
        def fake(url, f, timeout=15):
            if url == hub.session.DEVICE_CODE_URL:
                return {"device_code": "dc", "user_code": "ABCD-1234",
                        "verification_uri": "https://github.com/login/device",
                        "interval": 30, "expires_in": 900}
            return {"error": "authorization_pending"}
        runtime.post_form = fake
        # the polling thread would outlive this test (every 30 s for 15 minutes, by then against the
        # real token endpoint): it is replaced, and the test checks what start hands to it
        polled = threading.Event()
        poll = Mock(side_effect=lambda *a: polled.set())
        with patch.object(self.mgr, "_poll", poll):
            r = self.mgr.start()
            self.assertTrue(polled.wait(10), "start did not start the polling of the token endpoint")
        poll.assert_called_once_with("test-client-id", "dc", 30, 900)
        self.assertEqual(r["userCode"], "ABCD-1234")
        st = self.mgr.state()
        self.assertTrue(st["waiting"])
        self.assertTrue(st["clientId"])

    def _poll_with(self, responses):
        """Runs _poll directly to reach a final state (no threads, no waiting)."""
        seq = list(responses)
        runtime.post_form = lambda url, f, timeout=15: seq.pop(0) if seq else {"error": "expired_token"}
        self.mgr._poll("cid", "dc", 0, 1)
        return self.mgr.state()

    def test_success_sets_login_and_binds_the_city(self):
        st = self._poll_with([{"error": "authorization_pending"}, {"access_token": "tok"}])
        self.assertFalse(st["waiting"])
        self.assertIsNone(st["error"])
        self.assertEqual(st["login"], "tester")
        self.assertTrue(st["chosen"])
        self.assertEqual(self.mgr.token(), "tok")
        self.assertEqual(self.acc.token_for("tester"), "tok")
        self.assertEqual(self.acc.city_login("4dcitygml/sample-munich-station"), "tester")

    def test_saved_account_is_offered_not_used(self):
        self.acc.save_account("tester", "saved-token", 1)
        st = self.mgr.state()
        self.assertIsNone(st["login"])
        self.assertFalse(st["chosen"])
        self.assertEqual(st["accounts"], ["tester"])
        self.assertEqual(self.mgr.token(), "")

    def test_choosing_a_saved_account_binds_it(self):
        self.acc.save_account("tester", "saved-token", 1)
        self.assertIsNone(self.mgr.use_saved("tester"))
        st = self.mgr.state()
        self.assertEqual((st["login"], st["chosen"]), ("tester", True))
        self.assertEqual(self.mgr.token(), "saved-token")
        self.assertIsNotNone(self.mgr.use_saved("../etc"))
        self.assertIsNotNone(self.mgr.use_saved("nobody"))

    def test_revoked_saved_account_is_dropped_with_a_reason(self):
        self.acc.save_account("tester", "dead", 1)
        err = self.mgr.use_saved("tester")
        self.assertIn("revoked", err)
        self.assertEqual(self.acc.list_accounts(), [])

    def test_machine_sign_in_is_used_only_on_request(self):
        self.patch(accounts, "machine_token", lambda run=None: "gho_machine")
        st = self.mgr.state()
        self.assertFalse(st["chosen"])
        self.assertIsNone(self.mgr.use_machine())
        self.assertEqual(self.mgr.state()["login"], "tester")
        self.assertEqual(self.acc.token_for("tester"), "gho_machine")

    def test_machine_sign_in_missing_is_explained(self):
        self.assertIn("is not signed in", self.mgr.use_machine())

    def test_recorded_account_is_adopted_at_start(self):
        self.acc.save_account("tester", "saved-token", 1)
        self.acc.bind_city_login("4dcitygml/sample-munich-station", "tester")
        session = hub.Session()
        session.start(None, "4dcitygml/sample-munich-station")
        self.assertEqual(session.login, "tester")
        self.assertEqual(session.token(), "saved-token")
        other = hub.Session()
        other.start(None, "4dcitygml/sample-city")
        self.assertIsNone(other.login)   # another city never inherits the account

    def test_disconnect_unbinds_and_can_delete(self):
        self.acc.save_account("tester", "saved-token", 1)
        self.mgr.use_saved("tester")
        self.mgr.disconnect()
        self.assertIsNone(self.mgr.login)
        self.assertIsNone(self.acc.city_login("4dcitygml/sample-munich-station"))
        self.assertEqual(self.acc.list_accounts()[0]["login"], "tester")
        self.mgr.use_saved("tester")
        self.mgr.disconnect(delete=True)
        self.assertEqual(self.acc.list_accounts(), [])

    def test_clone_appearing_later_records_the_binding(self):
        self.acc.save_account("tester", "saved-token", 1)
        session = hub.Session()
        session.start(None, None)         # started by hand: no city known yet
        self.assertIsNone(session.account.use_saved("tester"))
        self.assertIsNone(self.acc.city_login("4dcitygml/sample-munich-station"))
        with tempfile.TemporaryDirectory() as d:
            Path(d, "4dcitygml.json").write_text(json.dumps({"repo": "4dcitygml/sample-munich-station"}))
            session.open_clone(d)
        self.assertEqual(session.city, "4dcitygml/sample-munich-station")
        self.assertEqual(self.acc.city_login("4dcitygml/sample-munich-station"), "tester")

    def test_the_hub_follows_a_rebind_by_another_process(self):
        # V2 / D-3c5: the hub kept login and token in memory, so a rebind (or a forgotten
        # account) by another hub or tool was not seen; it reads the settings and the store
        self.acc.save_account("tester", "saved-token", 1)
        self.acc.save_account("other", "other-token", 2)
        self.assertIsNone(self.mgr.use_saved("tester"))
        self.assertEqual((self.mgr.login, self.mgr.token()), ("tester", "saved-token"))
        self.acc.bind_city_login(self.mgr.city, "other")            # written by another process
        self.assertEqual((self.mgr.login, self.mgr.token()), ("other", "other-token"))
        self.acc.delete_account("other")
        self.assertEqual((self.mgr.login, self.mgr.token()), (None, ""))

    def test_renamed_or_recased_account_keeps_one_file(self):
        self.acc.save_account("Tester", "saved-token", 1)      # stored under the old spelling
        self.assertIsNone(self.mgr.use_saved("Tester"))        # GitHub answers "tester"
        self.assertEqual([a["login"] for a in self.acc.list_accounts()], ["tester"])
        self.assertEqual(self.mgr.login, "tester")

    def test_settings_payload_survives_offline(self):
        self.acc.save_account("tester", "saved-token", 1)
        self.mgr.use_saved("tester")
        def offline(*a, **k):
            raise hub.session.urllib.error.URLError("no network")
        with patch.object(runtime, "github_api", offline):
            payload = self.session.settings_payload()
        self.assertEqual(payload["login"], "tester")
        self.assertNotIn("fork", payload)

    def test_unwritable_account_folder_is_explained(self):
        self.acc.save_account("tester", "saved-token", 1)
        orig = self.acc.save_account
        def failing(*a, **k):
            raise OSError("Permission denied")
        self.acc.save_account = failing
        try:
            err = self.mgr.use_saved("tester")
            self.assertIn("could not be saved", err)
            self.assertIn("Permission denied", err)
            self.assertIsNone(self.mgr.login)
            st = self._poll_with([{"access_token": "tok"}])
            self.assertIn("could not be saved", st["error"])
            self.assertFalse(st["waiting"])
        finally:
            self.acc.save_account = orig

    def test_binding_survives_the_clone_registration_at_start(self):
        # Session.start() registers the clone (runtime.remember_clone) right before account.attach(): the
        # city's entry must be merged, or the account chosen last time is lost at every start.
        self.acc.save_account("tester", "saved-token", 1)
        self.acc.bind_city_login("4dcitygml/sample-munich-station", "tester")
        runtime.remember_clone("4dcitygml/sample-munich-station", "/x/clone")
        runtime.save_config({"lang": "ja"})
        session = hub.Session()
        session.start(None, "4dcitygml/sample-munich-station")
        self.assertEqual(session.login, "tester")
        entry = runtime.read_config()["cities"]["4dcitygml/sample-munich-station"]
        self.assertEqual((entry["repo"], entry["login"]), ("/x/clone", "tester"))
        self.assertEqual(runtime.read_config()["lang"], "ja")

    def test_stale_401_never_deletes_a_newer_binding(self):
        self.acc.save_account("dead-one", "dead", 1)
        self.acc.save_account("tester", "saved-token", 2)
        self.acc.bind_city_login(self.mgr.city, "dead-one")   # the binding in the settings is the login
        real = runtime.github_user_status
        def slow_then_rebound(token):
            if token == "dead":
                self.mgr._bind("tester", "saved-token")   # the person chose another account meanwhile
                return 401, None
            return real(token)
        runtime.github_user_status = slow_then_rebound
        self.mgr.user()
        self.assertEqual(self.mgr.login, "tester")
        self.assertEqual({a["login"] for a in self.acc.list_accounts()}, {"dead-one", "tester"})
        self.assertEqual(self.acc.city_login("4dcitygml/sample-munich-station"), "tester")

    def test_machine_label_never_touches_github_or_the_token(self):
        self.patch(accounts, "machine_login_from_config", lambda: "mach")
        self.patch(accounts, "machine_token", lambda run=None: self.fail("the token is read only after the click"))
        runtime.github_user_status = lambda token: self.fail("no network for a label")
        st = self.mgr.state()
        self.assertEqual(st["machine"], {"login": "mach"})

    def test_sign_in_offline_is_a_plain_sentence(self):
        def fake(url, f, timeout=15):
            raise hub.session.urllib.error.URLError("no network")
        runtime.post_form = fake
        with self.assertRaises(RuntimeError) as ctx:
            self.mgr.start()
        self.assertIn("Check the internet connection", str(ctx.exception))
        self.assertNotIn("URLError", str(ctx.exception))

    def test_every_dead_end_names_the_way_out(self):
        # Each failure on the account screen ends in an instruction, not just a diagnosis.
        self.acc.save_account("tester", "dead", 1)
        self.assertIn("Choose one of the options", self.mgr.use_saved("tester"))
        self.assertIn("Choose one of the options", self.mgr.use_saved("nobody"))
        self.assertIn("Choose one of the other options", self.mgr.use_machine())
        runtime.github_user_status = lambda token: (0, None)
        self.acc.save_account("tester", "saved", 1)
        self.assertIn("press the same choice again", self.mgr.use_saved("tester"))
        self.assertEqual(self.acc.token_for("tester"), "saved")   # offline never deletes

    def test_access_denied_is_explained(self):
        st = self._poll_with([{"error": "access_denied"}])
        self.assertFalse(st["waiting"])
        self.assertIn("canceled", st["error"])

    def test_expired_is_explained(self):
        st = self._poll_with([{"error": "expired_token"}])
        self.assertIn("time limit expired", st["error"])


class TestNoFork(unittest.TestCase):
    def test_no_code_path_creates_or_looks_for_a_fork(self):
        # v3: contributors have no fork; nothing in the tools asks GitHub for one or points origin at one
        for folder in ("tools", "scripts", "kit"):
            for path in (REPO_ROOT / folder).rglob("*"):
                if path.suffix not in (".py", ".js", ".html") or "tests" in path.parts or "vendor" in path.parts:
                    continue
                src = path.read_text(encoding="utf-8")
                for token in ("/forks", "create_fork", "find_fork", "fork_nwo", "ensure_origin", "/api/setup/fork"):
                    self.assertNotIn(token, src, f"{path}: {token}")

    def test_upstream_nwo(self):
        with TempHome(), patch.dict(os.environ, {"CITYGML_UPSTREAM": "4dcitygml/sample-munich-station"}):
            self.assertEqual(runtime.upstream_nwo(), "4dcitygml/sample-munich-station")


class TestUpstreamAccess(unittest.TestCase):
    """Upstream access check (public operation: no invitation flow; removed in #9)."""

    def setUp(self):
        self._api = runtime.github_api
        home = TempHome(city="4dcitygml/sample-munich-station")   # the city as the launcher names it; the settings of an empty HOME
        home.__enter__()
        self.addCleanup(home.__exit__, None, None, None)
        self.session = hub.Session()
        self.session.account.login = "tester"

    def tearDown(self):
        runtime.github_api = self._api

    def test_upstream_ok_caches_success(self):
        seq = iter([(200, {})])
        runtime.github_api = lambda *a, **k: next(seq)
        self.assertTrue(self.session.upstream_ok())
        # once reachable, the API is never called again
        runtime.github_api = lambda *a, **k: self.fail("must not call API after access is confirmed")
        self.assertTrue(self.session.upstream_ok())

    def test_upstream_ok_is_none_when_not_logged_in(self):
        runtime.github_api = lambda *a, **k: self.fail("must not call API when not connected")
        self.session.account.login = None
        self.assertIsNone(self.session.upstream_ok())

    def test_no_access_is_cached_briefly(self):
        # 404 → False. Repeat calls within the TTL never hit the API
        seq = iter([(404, {})])
        runtime.github_api = lambda *a, **k: next(seq)
        self.assertFalse(self.session.upstream_ok())
        runtime.github_api = lambda *a, **k: self.fail("must not call API within TTL")
        self.assertFalse(self.session.upstream_ok())

    def test_setup_screen_explains_unreachable_upstream(self):
        # Public operation: no access shows "unpublished/unreachable" guidance, not an invitation wait (#9)
        h = setup_html()
        self.assertIn("The city data cannot be reached", h)
        self.assertIn("Check again", h)


class TestSetupConsole(_EnglishEnv):
    def test_waiting_is_described_as_running_not_stopped(self):
        text = "\n".join(hub.console_messages(MUNICH, True, False))
        self.assertIn("normal — not stopped", text)
        self.assertIn("closing it stops the tools", text)
        self.assertIn("citygml-tools/citygml.sh 4dcitygml/sample-munich-station", text)   # the real way back (#59)
        self.assertNotIn("launcher file", text)
        for key in ("hub.console_setup_running", "hub.console_saved_auth", "hub.console_follow_browser"):
            self.assertNotIn(catalog_file("hub", "ja")[key], text)   # an English console shows no Japanese line

    def test_every_start_says_the_window_must_stay_open(self):
        # #57: a normal start printed only the address, and a person closed the window
        lines = hub.console_messages(MUNICH, False, True)
        self.assertIn("closing it stops the tools", lines[0])
        self.assertNotIn("initial setup", "\n".join(lines))
        self.assertEqual(len(hub.console_messages(None, False, False)), 1)   # no city: no command to name

    def test_saved_auth_explains_skipped_code_screen(self):
        text = "\n".join(hub.console_messages(MUNICH, True, True))
        self.assertIn("The account recorded for this city is used", text)
        self.assertIn("account screen may be skipped", text)

    def test_console_messages_keep_japanese_when_lang_ja(self):
        # Regression: with CITYGML_LANG=ja the original Japanese terminal guidance is returned
        os.environ["CITYGML_LANG"] = "ja"
        text = "\n".join(hub.console_messages(MUNICH, True, True))
        ja = catalog_file("hub", "ja")
        for key in ("hub.console_setup_running", "hub.console_saved_auth", "hub.console_follow_browser"):
            self.assertIn(ja[key], text)


class TestDest(unittest.TestCase):
    def test_default_dest_is_not_asked(self):
        with TempHome() as home:
            d = Path(hub.Session().default_dest())
        self.assertEqual(d, home / "Documents" / "CityGML Data")

    def test_partial_clone_is_preserved_and_next_empty_dest_is_selected(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d) / "CityGML Data"
            base.mkdir()
            (base / "Teildaten-Grünfläche").write_text("keep", encoding="utf-8")
            self.assertEqual(hub.session.next_available_dest(base), Path(d) / "CityGML Data2")
            self.assertTrue((base / "Teildaten-Grünfläche").is_file())

    def test_file_at_default_path_is_also_avoided(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d) / "CityGML Data"
            base.write_text("do not overwrite", encoding="utf-8")
            self.assertEqual(hub.session.next_available_dest(base), Path(d) / "CityGML Data2")


class TestOpeningTheClone(unittest.TestCase):
    def finished(self, d, has_data: bool, opening):
        """The clone job's state after the setup screen's clone into `d` ended and two status polls tried to open it."""
        session = hub.Session()
        session.setup.done, session.setup.dest = True, d
        with patch.object(hub.session.runtime, "has_building_data", return_value=has_data), \
             patch.object(session, "open_clone", side_effect=opening) as opened:
            session.try_activate()
            session.try_activate()
        return session, session.setup.state(), opened.call_count

    def test_a_clone_that_cannot_be_opened_says_so_at_the_last_step_and_is_tried_once(self):
        with TempHome(), tempfile.TemporaryDirectory() as d:
            session, clone, opened = self.finished(d, True, RuntimeError("the city data is not readable"))
        self.assertEqual((clone["done"], clone["error"], clone["progress"]),
                         (True, "RuntimeError: the city data is not readable", {"step": 3}))
        self.assertEqual((opened, session.hub), (1, None))

    def test_a_clone_without_building_data_is_the_retry_screen_and_its_folder_stays(self):
        with TempHome(), tempfile.TemporaryDirectory() as d:
            (Path(d) / "4dcitygml.json").write_text("{}", encoding="utf-8")
            session, clone, opened = self.finished(d, False, None)
            kept = (Path(d) / "4dcitygml.json").is_file()
        self.assertEqual((clone["done"], clone["progress"], opened, kept), (False, None, 0, True))
        self.assertIn("no building data", clone["error"])


class TestGitConfig(unittest.TestCase):
    def test_hub_has_no_global_git_writer(self):
        # the commit identity is given to the commit alone (accounts.commit_identity); nothing writes
        # `git config --global`.
        for name in ("git_config_set", "apply_git_identity", "write_git_credentials", "save_token", "load_token"):
            self.assertFalse(any(hasattr(m, name) for m in (hub, hub.city_screen, hub.session)), name)
        src = "".join((REPO_ROOT / "tools" / "hub" / f).read_text(encoding="utf-8") for f in ("app.py", "city_screen.py", "session.py"))
        self.assertNotIn('"config", "--global", key, val', src)
        self.assertNotIn("gh\", \"auth\", \"token", src)

    def test_git_choice_ignores_the_computers_git_configuration(self):
        # hub-v1.2.1: identity lives in the clone, credentials are handed over per command,
        # so whether the person configured git globally does not decide which git runs.
        with tempfile.TemporaryDirectory() as d:
            bin_dir = Path(d, "bin")
            bin_dir.mkdir()
            exe = bin_dir / "git"                      # the git on PATH: a stand-in, not this computer's
            exe.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            exe.chmod(0o755)
            config = Path(d, "gitconfig")
            config.write_text("[user]\n\tname = someone\n[credential]\n\thelper = store\n", encoding="utf-8")
            try:
                with patch.dict(os.environ, {"PATH": str(bin_dir), "GIT_CONFIG_GLOBAL": str(config)}):
                    reset_git(runtime)
                    self.assertEqual(runtime.git_exe(), str(exe))
            finally:
                reset_git(runtime)

    def test_attr_config_write_failure_does_not_break_activation(self):
        with TempHome():
            runtime.config_path().mkdir()   # write_text on a directory raises OSError
            runtime.save_config({"repo": "C:/data/sample-munich-station"})


class _FakeAuth:
    def __init__(self, token="", login=None):
        self._token, self._login = token, login
        self.login = login

    def token(self):
        return self._token

    def user(self):
        return {"login": self._login, "id": 1} if self._login else None


class TestContributions(_EnglishEnv):
    """The dashboard's own proposals and issues: the kit says how each proposal stands (propose.mine),
    against the kit's in-memory GitHub; the hub adds CI's verdict for a public one."""

    CITY = "4dcitygml/sample-munich-station"

    def setUp(self):
        super().setUp()
        self._auth = hub.SESSION.account
        self._clone = tempfile.TemporaryDirectory()   # a clone that names its city (V1: no fallback)
        (Path(self._clone.name) / "4dcitygml.json").write_text(json.dumps({"repo": self.CITY}), encoding="utf-8")
        self.hub_obj = hub.Hub(Path(self._clone.name), hub.SESSION)
        self.gh, client = kit_fake(self.CITY, (("tok", "tester", 1),))
        self.gh.add_user("tok-city", "city-admin", 2, role="admin")
        self.asked = []
        plain = self.gh.call
        self.gh.call = lambda path, *rest: (self.asked.append(path), plain(path, *rest))[1]
        self.hub_obj.kit_github = self._client = client
        self.hub_obj._orders = lambda: []               # this folder is no clone of a city: what waits to be sent is written by each test
        self.kept = {}                                  # the copies of this computer (attr_editor/copies.py), by commit
        self._read_copies = hub.copies.read
        kept = patch.object(hub.copies, "read", lambda nwo: dict(self.kept))
        kept.start()
        self.addCleanup(kept.stop)

    def tearDown(self):
        hub.SESSION.account = self._auth
        self._clone.cleanup()
        super().tearDown()

    def _write(self, token, path, payload, method="POST"):
        status, data, _ = self.gh.call(f"/repos/{self.CITY}{path}", token, method, payload)
        assert status in (200, 201), data
        return data

    def _proposal(self, title, head=None):
        """A whole proposal, sent as the kit sends it (proposal_sender.post): opened with the mark, then its data in and out of sight."""
        import hashlib
        from interfaces import handover_issue
        from proposer import proposal_sender
        cargo = title.encode()
        said = handover_issue.words(title, "about", "a reason", ("T", hashlib.sha1(cargo).hexdigest()[:8]))
        return proposal_sender.post(self._client("tok"), self.CITY, said, cargo, head or hashlib.sha1(cargo).hexdigest(), sleep=lambda _s: None)

    def _cut(self, title):
        """What a send that was cut leaves: an issue opened as a proposal whose data never came."""
        from interfaces import handover_issue
        return self._write("tok", "/issues", {"title": title, "body": "about\n\n" + handover_issue.MARK + "\n"})["number"]

    def _published(self, number, head):
        """The city's pull request for a proposal (handover_pull_request), opened by one of its people."""
        from interfaces import handover_pull_request as handover
        branch = handover.branch(number, head * 40)
        self.gh.branches.add(branch)
        return self._write("tok-city", "/pulls", {"title": "t", "head": branch, "base": "main", "body": handover.closes_line(number)})["number"]

    def test_disconnected_returns_reason_without_network(self):
        hub.SESSION.account = _FakeAuth(token="")
        self.hub_obj.kit_github = lambda token: self.fail("must not call GitHub when not connected")
        r = self.hub_obj._fetch_contributions()
        self.assertFalse(r["ok"])
        self.assertIsNone(r["login"])
        self.assertIn("GitHub is not connected", r["reason"])
        self.assertEqual((r["proposals"], r["badge"]), ([], hub.badge_for(0)))

    def _result(self, number, head, found=None):
        """The run's result on a proposal's issue, written as the Actions bot writes it."""
        from interfaces import handover_run
        from workflow import issue_run
        self._write("bot-token", f"/issues/{number}/comments", {"body": handover_run.comment(head if len(head) == 40 else head * 40, "b" * 40, found, issue_run._of_a_proposal)})

    def test_the_titles_of_the_list_are_shown_as_a_sender_s_words_are_shown(self):
        hub.SESSION.account = _FakeAuth(token="tok", login="tester")
        proposal = self._proposal("one\x1b[2K\u202etwo")
        opinion = self._write("tok", "/issues", {"title": "a\x07question\u2028", "body": "why?"})["number"]
        found = self.hub_obj._fetch_contributions()
        self.assertEqual([p["title"] for p in found["proposals"] if p["number"] == proposal], ["one?[2K?two"])
        self.assertEqual([p["title"] for p in found["issues"] if p["number"] == opinion], ["a?question?"])

    def test_the_list_shows_each_proposal_with_its_state_as_the_kit_reads_it(self):
        from interfaces.handover_reply import REASONS, RETURNED_LINE
        hub.SESSION.account = _FakeAuth(token="tok", login="tester")
        waiting = self._proposal("waiting")
        self._write("tok", f"/issues/{waiting}/comments", {"body": RETURNED_LINE.format(reason=REASONS["rights"])})   # not the city's
        checking = self._proposal("checking")
        failed = self._proposal("failed")
        self._result(failed, "f", [("CityGML format", True, ["data/t.gml: not well-formed"])])
        returned = self._proposal("returned")
        self._write("tok-city", f"/issues/{returned}/comments", {"body": RETURNED_LINE.format(reason=REASONS["quality"])})
        public = self._proposal("public")
        pull = self._published(public, "a")
        merged = self._proposal("merged")
        taken = self._published(merged, "b")
        self.gh.close_pull(taken, merged=True)
        self.gh.branches.add("edit/old")                                     # a proposal made before v3: the user's pull request
        old = self._write("tok", "/pulls", {"title": "old", "head": "edit/old", "base": "main", "body": ""})["number"]
        self.gh.close_pull(old, merged=True)
        opinion = self._write("tok", "/issues", {"title": "a question", "body": "why?"})["number"]
        for number, head in ((waiting, "c"), (returned, "d")):
            self._result(number, head, [])
        del self.asked[:]
        r = self.hub_obj._fetch_contributions()
        self.assertTrue(r["ok"])
        rows = {p["number"]: p for p in r["proposals"]}
        self.assertEqual({n: p["status"] for n, p in rows.items()},
                         {waiting: "screening", checking: "checking", failed: "failed", returned: "returned", public: "public", merged: "merged", old: "merged"})
        self.assertEqual(rows[returned]["reason"], REASONS["quality"])
        self.assertIn("data/t.gml: not well-formed", rows[failed]["reason"])                         # what the run found, to read in the row
        # every proposal leads to its issue, where the proposer and the city talk; the city's copy is a way beside it
        for number in (waiting, checking, failed, returned, public, merged):
            self.assertTrue(rows[number]["url"].endswith(f"/issues/{number}") and rows[number]["issue"] == rows[number]["url"])
        self.assertTrue(rows[public]["pull_request"].endswith(f"/pull/{pull}") and rows[merged]["pull_request"].endswith(f"/pull/{taken}"))
        self.assertTrue(rows[old]["url"].endswith(f"/pull/{old}") and rows[old]["issue"] is None)    # one made before proposals came as issues
        self.assertTrue(all(key not in row for row in rows.values() for key in ("checkStatus", "checks", "reacted", "pull")))
        # to be sent again: no copy is kept here, so nothing opens (the row says so); the rest is not to be sent again
        self.assertTrue(all(rows[number]["open"] is None for number in rows))
        self.assertEqual([i["number"] for i in r["issues"]], [opinion])
        self.assertEqual((r["merged"], r["badge"]), (2, hub.badge_for(2)))  # whoever opened the pull request
        self.assertEqual(len(self.asked), 3)                                 # two searches and one read of who may write (asked once for the one login), and nothing of the city's copies

    def test_a_proposal_to_be_sent_again_opens_on_the_copy_of_its_commit(self):
        # a row is matched to the copy this computer kept by the issue's own commit, the one that was sent and that the checks judged
        hub.SESSION.account = _FakeAuth(token="tok", login="tester")
        failed = self._proposal("failed", head="f" * 40)
        self._result(failed, "f", [("CityGML format", True, ["x"])])
        self.kept = {"f" * 40: {"time": "2026-11-29T09:00:00+00:00", "kind": "attribute", "tile": "T1", "building": "G1"},
                     "1" * 40: {"time": "2026-11-29T09:10:00+00:00", "kind": "attribute", "tile": "T2", "building": "G2"}}      # a copy no row names: not listed
        rows = self.hub_obj._fetch_contributions()["proposals"]
        self.assertEqual([(p["number"], p["open"]) for p in rows], [(failed, {"url": "/attr/", "tile": "T1", "bid": "G1", "copy": "f" * 40})])
        # a texture copy opens only where this clone still holds its commit (the editor reads the sent images from it)
        self.kept = {"f" * 40: {"kind": "texture", "tile": "T2", "building": "G2"}}
        self.assertIsNone(self.hub_obj._fetch_contributions()["proposals"][0]["open"])          # a folder that is no clone
        put = lambda *args, data=None: git(self._clone.name, *args, input=data)   # noqa: E731
        put("init", "-q")
        who = "A <1+a@users.noreply.github.com> 1764288000 +0000"
        held = put("hash-object", "-t", "commit", "-w", "--stdin", data=f"tree {put('mktree', data='')}\nauthor {who}\ncommitter {who}\n\nUpdate\n")
        self.assertEqual(self.hub_obj._opening(held, {"kind": "texture", "tile": "T2", "building": "G2"}),
                         {"url": "/tex/", "tile": "T2", "bid": "G2", "copy": held})

    def _order(self, commit, **copy):
        copy = {"kind": "attribute", "tile": "T1", "building": "G1", "title": f"Update {commit[0]}", "time": "2026-11-29T09:00:00+00:00",
                "login": "tester", **copy}
        self.kept[commit] = copy
        return {"commit": commit, "branch": f"edit/{commit[0]}", "copy": copy}

    def _order_rows(self):
        return [(p["status"], p["next"], p["title"], p["open"] and p["open"]["copy"]) for p in self.hub_obj._fetch_contributions()["proposals"]
                if p["number"] is None]

    def test_what_this_computer_has_still_to_send_is_listed_with_one_line_each(self):
        hub.SESSION.account = _FakeAuth(token="tok", login="tester")
        orders = [self._order("a" * 40), self._order("b" * 40)]
        self.hub_obj._orders = lambda: orders
        self.assertEqual(self._order_rows(), [("order", "wait", "Update b", None), ("order", "wait", "Update a", None)])      # the latest first

    def test_an_order_is_no_proposal_yet_and_has_no_number_and_no_link(self):
        hub.SESSION.account = _FakeAuth(token="tok", login="tester")
        self.hub_obj._orders = lambda: [self._order("a" * 40)]
        (row,) = self.hub_obj._fetch_contributions()["proposals"]
        self.assertEqual((row["receipt"], row["number"], row["url"], row["issue"]), (None, None, None, None))

    def test_the_list_is_read_anew_each_time_and_keeps_nothing_of_an_order(self):
        hub.SESSION.account = _FakeAuth(token="tok", login="tester")
        orders = [self._order("a" * 40)]
        self.hub_obj._orders = lambda: orders
        self.assertEqual(len(self._order_rows()), 1)
        del orders[:]                                    # its branch has left refs/heads/
        self.assertEqual(self._order_rows(), [])

    def test_an_order_whose_commit_github_holds_as_a_proposal_shows_as_that_proposal_only(self):
        hub.SESSION.account = _FakeAuth(token="tok", login="tester")
        number = self._proposal("held", head="e" * 40)
        self._result(number, "e", [])                    # the checks answered on the commit that was sent
        orders = [self._order("e" * 40), self._order("a" * 40)]
        self.hub_obj._orders = lambda: orders
        rows = self.hub_obj._fetch_contributions()["proposals"]
        self.assertEqual([(p["number"], p.get("commit")) for p in rows if p["number"] is not None], [(number, "e" * 40)])
        self.assertEqual([p["title"] for p in rows if p["number"] is None], ["Update a"])

    def test_an_issue_that_is_not_whole_is_in_no_list(self):
        hub.SESSION.account = _FakeAuth(token="tok", login="tester")
        whole, cut = self._proposal("whole"), self._cut("cut")
        found = self.hub_obj._fetch_contributions()
        self.assertEqual([p["number"] for p in found["proposals"]], [whole])
        self.assertNotIn(cut, [i["number"] for i in found["issues"]])

    def _woken_by_reading_the_list(self, orders: list) -> list:
        """The wakes of the sender while the list of the account's proposals is read anew, the clone holding `orders`."""
        hub.SESSION.account = _FakeAuth(token="tok", login="tester")
        woken = []
        self.hub_obj.sender.wake = lambda: woken.append(1)
        self.hub_obj._orders = lambda: orders
        self.hub_obj.contributions(force=True)
        return woken

    def test_reading_the_list_wakes_the_sender_when_the_list_holds_an_order(self):
        self.assertEqual(self._woken_by_reading_the_list([self._order("a" * 40)]), [1])

    def test_reading_the_list_wakes_nobody_when_the_list_holds_no_order(self):
        self._proposal("whole")
        self.assertEqual(self._woken_by_reading_the_list([]), [])

    def test_reading_the_list_wakes_nobody_for_an_order_whose_proposal_github_holds(self):
        self._proposal("held", head="e" * 40)
        self.assertEqual(self._woken_by_reading_the_list([self._order("e" * 40)]), [])

    def test_the_list_answered_from_what_was_read_before_wakes_nobody(self):
        self.assertEqual(self._woken_by_reading_the_list([self._order("a" * 40)]), [1])      # GitHub was read just now
        woken = []
        self.hub_obj.sender.wake = lambda: woken.append(1)
        read = self.hub_obj._contributions.get("tester")[1]
        self.hub_obj._contributions.set(read, 10 ** 9, key="tester")     # kept, and far from its end whatever the clock says
        self.hub_obj._fetch_contributions = lambda: self.fail("GitHub was read again")
        self.assertEqual([p["status"] for p in self.hub_obj.contributions()["proposals"]], ["order"])
        self.assertEqual(woken, [])

    def test_an_order_made_and_an_order_the_sender_ended_forget_the_list_that_was_read_before(self):
        woken, ends = [], {"ended": True, "stays": False}
        self.hub_obj.sender.wake = lambda: woken.append(1)
        self.hub_obj.editor = lambda: type("Editor", (), {"send_order": staticmethod(lambda order: ends[order])})
        for what, act, kept in (("an order was made", self.hub_obj._ordered, False),
                                ("the sender ended an order", lambda: self.hub_obj._send_order("ended"), False),
                                ("the sender left an order", lambda: self.hub_obj._send_order("stays"), True)):
            self.hub_obj._contributions.set({"proposals": []}, 10 ** 9, key="tester")     # kept, and far from its end whatever the clock says
            act()
            self.assertEqual(self.hub_obj._contributions.get("tester")[0], kept, what)
        self.assertEqual(woken, [1])                                                      # the order that was made wakes the sender, as before

    def test_the_start_wakes_the_sender_only_with_an_account(self):
        woken = []
        self.hub_obj.sender.wake = lambda: woken.append(1)
        hub.SESSION.account = _FakeAuth(token="")
        self.assertFalse(self.hub_obj.send_orders())
        hub.SESSION.account = _FakeAuth(token="tok", login="tester")
        self.assertTrue(self.hub_obj.send_orders())
        self.assertEqual(woken, [1])

    def test_the_copies_this_computer_kept_are_read_from_its_file_of_the_city(self):
        with tempfile.TemporaryDirectory() as home:
            where = Path(home) / ".citygml" / "copies"
            where.mkdir(parents=True)
            (where / "4dcitygml__sample-munich-station.json").write_text(json.dumps({"copies": {"c" * 40: {"kind": "attribute"}, "d": "broken", "--batch": {"kind": "texture"}, "e" * 39: {}, "F" * 40: {}}}), encoding="utf-8")
            with patch.object(hub.runtime, "home", lambda: Path(home)):
                self.assertEqual(self._read_copies(self.CITY), {"c" * 40: {"kind": "attribute"}})
                self.assertEqual(self._read_copies("4dcitygml/other"), {})

    def test_a_city_that_has_not_moved_shows_the_old_pull_requests(self):
        hub.SESSION.account = _FakeAuth(token="tok", login="tester")
        self.gh.branches.add("edit/1")
        self._write("tok", "/pulls", {"title": "old", "head": "edit/1", "base": "main", "body": ""})
        r = self.hub_obj._fetch_contributions()
        self.assertEqual([(p["status"], p["receipt"], p["open"]) for p in r["proposals"]], [("public", None, None)])

    def test_a_refusal_of_githubs_is_reported_and_no_connection_is_raised(self):
        hub.SESSION.account = _FakeAuth(token="tok", login="tester")
        self.gh.out_of_order = "/graphql"
        r = self.hub_obj._fetch_contributions()
        self.assertFalse(r["ok"])
        self.assertIn("Fetch failed: 502", r["reason"])
        self.assertEqual(r["login"], "tester")
        self.gh.down = True
        from shared.gh_client import GitHubError
        with self.assertRaises(GitHubError):                               # the screen says: check the connection
            self.hub_obj._fetch_contributions()

    def test_status_does_not_depend_on_gh(self):
        # presence of gh does not appear in status (the connection state comes from the session's account)
        st = self.hub_obj.status()
        self.assertNotIn("gh", st)
        self.assertIn("runtime", st)


class TestIssuesLink(_EnglishEnv):
    def test_the_status_names_the_citys_issue_page(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "4dcitygml.json").write_text('{"repo": "4dcitygml/sample-munich-station"}', encoding="utf-8")
            self.assertEqual(hub.Hub(Path(d), hub.SESSION).status()["issuesUrl"],
                             "https://github.com/4dcitygml/sample-munich-station/issues/new/choose")
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(hub.Hub(Path(d), hub.SESSION).status()["issuesUrl"], "")   # a clone that names no city (V1)

class TestPreset(unittest.TestCase):
    def test_shipped_preset_has_client_id(self):
        # The preset.json bundled in the distribution zip (tools/hub/preset.json) must be readable.
        # Without it the device flow cannot start and first-time setup stalls.
        cid = hub.session.load_preset().get("oauthClientId")
        if not cid:
            # This skip disappears once the value is set after creating the 4dcitygml OAuth App (M4 of the launch steps).
            # Must be set before the first Release (this test is the distribution gate).
            self.skipTest("oauthClientId not set (set in preset.json after creating the OAuth App)")
        self.assertEqual(hub.session.oauth_client_id(), cid)

    def test_preset_has_no_client_secret(self):
        # The device flow needs no client_secret; keep it out (prevents leakage).
        self.assertNotIn("oauthClientSecret", hub.session.load_preset())

    def test_preset_has_no_mode(self):
        # Public operation only (private/invitation modes removed in #9); no mode key at all.
        self.assertNotIn("mode", hub.session.load_preset())


if __name__ == "__main__":
    unittest.main()
