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

import importlib.util
import json
import os
import re
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import shutil

from tests.support import MUNICH, EnglishEnv, TempHome, accounts, fake_git, kit_fake, runtime
import dialects

PLATEAU_NOT_SOURCES = dialects.dialect("plateau").sources.not_sources   # 898 unknown, 999 not created

REPO_ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("hub_app", REPO_ROOT / "tools" / "hub" / "app.py")
hub = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hub)

_attr_spec = importlib.util.spec_from_file_location(
    "attr_app", REPO_ROOT / "tools" / "attr_editor" / "app.py")
attr = importlib.util.module_from_spec(_attr_spec)
_attr_spec.loader.exec_module(attr)

_tex_spec = importlib.util.spec_from_file_location(
    "tex_app", REPO_ROOT / "tools" / "tex_editor" / "app.py")
tex = importlib.util.module_from_spec(_tex_spec)
_tex_spec.loader.exec_module(tex)


def setup_html(mode="setup"):
    """The setup / account screen as the hub serves it (values injected, English)."""
    with TempHome():
        return runtime.page((hub.APP_DIR / "setup.html").read_bytes(), "hub", None, {
            "UPSTREAM": "https://github.com/4dcitygml/sample-munich-station", "DEFAULT_DEST": "/tmp/dest", "MODE": mode,
        }).decode("utf-8")


_EnglishEnv = EnglishEnv   # the display language pinned to en (tests/support.py)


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
        self.assertIn("const STEPS = [t('hub.setup_step_connect', 'Connect'),\n  t('hub.setup_step_clone', 'Import')];", h)
        # Zero input fields as a rule; only the destination override (folded into "Advanced
        # settings") and the hand-over screen's one checkbox (hub-v1.2.1).
        self.assertEqual(h.count("<input"), 2)
        self.assertIn('id="dest"', h)
        self.assertIn('type="checkbox" id="legacyRemove"', h)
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
        for fn in ("screenLegacy", "doUse(", "doMachine()", "doLegacy()"):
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

    def test_hand_over_screen_lists_traces_and_removes_only_our_own(self):
        h = setup_html()
        self.assertIn("Handover from the earlier version", h)
        self.assertIn("The Git settings of this computer are not changed", h)
        self.assertIn("only that; your own Git identity and sign-ins stay", h)
        self.assertIn("legacyPending ? screenLegacy", h)

    def test_clone_steps_explain_waiting_and_safe_retry(self):
        h = setup_html()
        self.assertNotIn("Creating (up to 1 minute)", h)   # the copy on GitHub (v2) is gone
        self.assertIn("Received so far: <b>{received}</b>", h)   # git's own count, not a size said in advance (#58)
        self.assertNotIn("several GB", h)
        self.assertIn("Import again to an empty location", h)
        self.assertIn("The partial data is kept, not deleted", h)
        self.assertIn("st.dest !== c.dest", h)

    def test_completion_waits_for_explicit_start_and_sets_welcome(self):
        h = setup_html()
        self.assertIn('first press "Launch" on the Attribute Editor', h)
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
        cls.html = (REPO_ROOT / "tools" / "hub" / "index.html").read_text(encoding="utf-8")

    def test_first_dashboard_has_one_recommended_action(self):
        self.assertIn('id="welcome"', self.html)
        self.assertIn("Ready to go — what to do first", self.html)
        self.assertIn("Attribute Editor", self.html)
        self.assertIn("Start here", self.html)
        self.assertIn("opens in a new tab", self.html)
        self.assertIn("t.key === 'attr_editor'", self.html)
        self.assertIn("?welcome=1", self.html)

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
        self.assertIn("const toolsTask", self.html)
        self.assertIn("Promise.all", self.html)
        self.assertIn("t('hub.tools_reload', 'Reload')", self.html)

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
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js is required")
        common = (REPO_ROOT / "tools" / "common.js").read_text(encoding="utf-8")
        body = self.html[self.html.index("function statePill(it, proposal) {"):self.html.index("// Start the editor on the copy of what was sent")]
        script = ("globalThis.window = globalThis; globalThis.addEventListener = () => {}; globalThis.document = {addEventListener() {}};\n" + common
                  + "\nconst t = (key, text) => key + '|' + text;\n" + body + """
const row = (extra) => rows([{number: 4, title: 'T', url: 'https://example.invalid/c/issues/4', updated: 'x', status: 'screening', next: 'wait', ...extra}], 'proposal');
console.log(JSON.stringify({
  waiting: row({}), merged: row({status: 'merged', next: 'done', pull_request: 'https://example.invalid/c/pull/9'}),
  public: row({status: 'public', pull_request: 'https://example.invalid/c/pull/9'}),
  failed: row({status: 'failed', next: 'again', reason: 'What it found <b>x</b>', open: {tool: 'attr_editor', tile: '53394611', bid: 'bldg-1', copy: 'c0ffee'}}),
  returned: row({status: 'returned', next: 'again', reason: 'a reason', open: null}),
  closed: row({status: 'closed', next: 'again', reason: 'the fixed line', open: {tool: 'tex_editor', tile: 'T', bid: 'B', copy: 'c1'}}),
  stalled: row({status: 'stalled', next: 'again', open: null}),
  unsent: row({number: null, url: null, title: 'bldg-2 53394611', status: 'may_not_have_arrived', next: 'again', open: {tool: 'attr_editor', tile: 'T', bid: 'B', copy: 'c2'}}),
  stopped: row({number: null, url: null, status: 'nothing_sent', next: 'again', open: null}),
  stoppedHere: row({number: null, url: null, status: 'nothing_sent', next: 'again', open: {tool: 'attr_editor', tile: 'T', bid: 'B', copy: 'c3'}}),
  issue: rows([{number: 5, title: 'Q', url: 'u', updated: 'x', state: 'open', comments: 2}], 'issue')}));""")
        run = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)
        out = json.loads(run.stdout.strip().splitlines()[-1])
        self.assertNotIn("<button", "".join(out[name] for name in ("waiting", "merged", "public", "returned", "stalled", "stopped", "issue")))
        self.assertIn('href="https://example.invalid/c/issues/4"', out["waiting"])
        for name, pill in (("waiting", "wait"), ("public", "wait"), ("merged", "done"), ("failed", "again"), ("returned", "again"), ("closed", "again"), ("stalled", "again"), ("unsent", "again"), ("stopped", "again")):
            self.assertIn(f'class="pill {pill}">hub.pill_{pill}|', out[name], name)       # three pills, by what the kit says comes next
        self.assertIn("hub.line_merged|", out["merged"])                                  # and one line that says which case
        self.assertIn('href="https://example.invalid/c/pull/9"', out["merged"])
        self.assertIn("hub.proposal_copy|Published copy", out["merged"] + out["public"])  # the copy is linked whenever there is one
        self.assertNotIn("pull/9", out["waiting"])
        self.assertIn("hub.line_stalled|", out["stalled"])
        self.assertIn("hub.line_failed|", out["failed"])
        self.assertIn("What it found &lt;b&gt;x&lt;/b&gt;", out["failed"])         # the run's result, as text
        # "Open again" starts the editor on the copy: the tool, the building and the copy are on the button
        self.assertIn('<button class="again" data-tool="attr_editor" data-tile="53394611" data-bid="bldg-1" data-copy="c0ffee">hub.proposal_again|Open again</button>', out["failed"])
        self.assertIn('data-tool="tex_editor"', out["closed"])
        self.assertNotIn("hub.line_not_kept", out["failed"] + out["closed"] + out["unsent"])            # a copy that opens says nothing of "not kept"
        self.assertIn("hub.line_not_kept|", out["returned"] + out["stalled"])                           # one this computer cannot open says so, and offers nothing
        self.assertIn("hub.line_may_not_have_arrived|", out["unsent"])                                  # a copy without a row: listed at once
        self.assertIn("hub.line_not_kept|", out["stopped"])
        self.assertIn("hub.line_nothing_sent|", out["stoppedHere"])                                      # one that opens says what happened
        self.assertNotIn("hub.line_nothing_sent", out["stopped"])                                       # a copy that cannot be opened is not invited to open
        self.assertIn('<span class="num"></span>', out["unsent"] + out["stopped"])                      # it has no number and no link
        self.assertNotIn("<a href", out["stopped"])
        self.assertIn('<div class="line">hub.line_closed|It was not taken up. Send the proposal again.</div>', out["closed"])      # a closed one shows the translated line, not the kit's English reason
        self.assertIn("hub.reply_yes|", out["issue"])

    def test_the_proposers_words_name_no_github_mechanics(self):
        # a proposer is told "proposal", never the mechanics; GitHub is named only as the place of the link
        banned = re.compile(r"pull request|\bPR\b|\bissue|\bfork|\bpush|\bbranch|\bcommit|Pull Request|ブランチ|プッシュ"
                            r"|Branch|Commit|Fork|Zweig|Ticket", re.IGNORECASE)
        for lang in ("en", "ja", "de"):
            catalog = json.loads((REPO_ROOT / "tools/i18n/catalogs/hub" / f"{lang}.json").read_text(encoding="utf-8"))
            for key in ("hub.pill_wait", "hub.pill_again", "hub.pill_done", "hub.line_sending", "hub.line_checking", "hub.line_screening", "hub.line_public",
                        "hub.line_merged", "hub.line_stalled", "hub.line_failed", "hub.line_returned", "hub.line_closed", "hub.proposal_copy", "hub.proposal_result",
                        "hub.proposal_again", "hub.line_nothing_sent", "hub.line_may_not_have_arrived", "hub.line_not_kept"):
                with self.subTest(lang=lang, key=key):
                    self.assertIsNone(banned.search(catalog[key]))
            for key in ("hub.retry_ci", "hub.retry_confirm", "hub.retry_requesting", "hub.retry_accepted",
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


class TestAttributeEditorFirstUse(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (
            REPO_ROOT / "tools" / "attr_editor" / "index.html"
        ).read_text(encoding="utf-8")

    def test_welcome_query_opens_beginner_guide(self):
        self.assertIn('id="firstGuide"', self.html)
        self.assertIn("query.get('welcome') !== '1'", self.html)
        self.assertIn("Getting started", self.html)
        self.assertIn("Start with the map", self.html)

    def test_guide_explains_two_stage_selection_and_safe_editing(self):
        self.assertIn("blue square", self.html)
        self.assertIn("light-blue building", self.html)
        self.assertIn("Wait until the buildings finish loading.", self.html)
        self.assertIn("does not send anything by itself", self.html)
        self.assertIn('press "Send changes"', self.html)

    def test_guide_can_be_closed_without_returning_on_refresh(self):
        self.assertIn("query.delete('welcome')", self.html)
        self.assertIn("history.replaceState", self.html)
        self.assertIn("guide.hidden = true", self.html)

    def test_two_stage_hint_remains_after_guide(self):
        hint_en = "1. Click a blue square on the map in the top left → 2. Click one of the light-blue buildings that appear"
        self.assertIn(hint_en, self.html)                    # static display (English base)
        self.assertIn("t('editor.cards_empty'", self.html)   # dynamic side re-renders with the same key

    def test_each_state_shows_one_next_action(self):
        self.assertIn("Next: click one light-blue building on the map", self.html)
        self.assertIn("Next: click a value on the right that you want to change", self.html)
        self.assertIn('Next: press "Send changes" at the bottom right', self.html)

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

    def test_pr_preview_is_server_rendered(self):
        # The preview is fetched from /api/pr-preview (same code path as the
        # posted PR body), so the client no longer duplicates the sentences.
        self.assertIn('id="prPreview"', self.html)
        self.assertIn("loadPrPreview", self.html)
        self.assertIn("/api/pr-preview", self.html)
        self.assertNotIn("automaticSummary", self.html)
        self.assertIn("editor.pr_lang_note", self.html)  # repo-language mismatch note
        self.assertIn("Reason and supporting evidence (required)", self.html)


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
        cls.attr_index = (
            REPO_ROOT / "tools" / "attr_editor" / "index.html"
        ).read_text(encoding="utf-8")
        cls.viewer = (
            REPO_ROOT / "tools" / "attr_editor" / "viewer.html"
        ).read_text(encoding="utf-8")
        cls.tex_index = (
            REPO_ROOT / "tools" / "tex_editor" / "index.html"
        ).read_text(encoding="utf-8")

    def test_attribute_editor_labels_3d_preview_and_disables_missing_lod2(self):
        self.assertIn("3D preview | LOD1 / LOD2", self.attr_index)
        self.assertIn("b.disabled = !hasLod2", self.viewer)
        self.assertIn("aria-disabled", self.viewer)
        self.assertIn("This building has no LOD2 (detailed shape)", self.viewer)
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
        self.assertIn("function buildingCartesianPoints()", self.viewer)
        self.assertIn("Cesium.BoundingSphere.fromPoints(points)", self.viewer)
        self.assertIn("viewer.camera.flyToBoundingSphere", self.viewer)
        self.assertIn("await flyToBuilding(1.0)", self.viewer)
        self.assertNotIn("viewer.flyTo(viewer.entities", self.viewer)

    def test_texture_comparison_renders_before_and_after_flat_canvases(self):
        self.assertIn("function renderFlatComparisons()", self.tex_index)
        self.assertIn("wallThumb(wall, 260, 130, 'before')", self.tex_index)
        self.assertIn("wallThumb(wall, 260, 130, 'after')", self.tex_index)
        self.assertIn("version === 'before' ? atlas.image", self.tex_index)

    def test_flat_comparison_has_independent_display_tone_sliders(self):
        self.assertIn("const flatTones = new Map()", self.tex_index)   # T0: one map per slider (shown, committed, pids)
        self.assertIn("toneInput.type = 'range'", self.tex_index)
        self.assertIn("? t('tex.tone_display', 'Display tone') : t('tex.tone_submit', 'Tone to send')", self.tex_index)
        self.assertIn("canvas.style.filter = `brightness(", self.tex_index)
        self.assertIn("the After tone is also applied to the sent data and the 3D preview", self.tex_index)
        self.assertIn("function applySubmittedTone(pids, value)", self.tex_index)
        self.assertIn("workCanvas(face.img).getContext('2d').drawImage(adjusted", self.tex_index)
        self.assertIn("syncComparisonViewer('after')", self.tex_index)
        self.assertIn("function restoreFlatToneBases(pids)", self.tex_index)
        self.assertIn("function reapplyCommittedTones(pids)", self.tex_index)

    def test_camera_alignment_replays_vertex_mode_and_marks_selection_orange(self):
        self.assertIn("let vertexModeRequested = false", self.viewer)
        self.assertIn("if (vertexModeRequested) setVertexMode(true)", self.viewer)
        self.assertIn("? Cesium.Color.ORANGE", self.viewer)
        self.assertIn("marker.point.pixelSize = selected ? 18", self.viewer)
        self.assertIn("ev.source === $('viewerFrame').contentWindow", self.tex_index)

    def test_camera_alignment_numbers_matched_points_in_both_views(self):
        self.assertIn("m.type === 'setMatchedPoints'", self.viewer)
        self.assertIn("function circledPointNumber", self.viewer)
        self.assertIn("`${index + 1}`", self.viewer)
        self.assertIn("marker.label.text = matchedIndex", self.viewer)
        self.assertIn("function syncCameraMarkers()", self.tex_index)
        self.assertIn("pt: camPendingPoint && camPendingPoint.slice()", self.tex_index)
        self.assertIn("syncCameraMarkers();", self.tex_index)


class TestAttributeEditorSourceAndPrBody(_EnglishEnv):
    def setUp(self):
        super().setUp()
        self.changes = [{
            "key": "storeysAboveGround#0",
            "tag": "storeysAboveGround",
            "index": 0,
            "old": "2",
            "new": "3",
            "label": "地上階数",
        }]
        self.codes = {"201": "都市計画基礎調査", "801": "現地調査",
                      "898": "不明", "999": "未作成"}

    def test_server_rejects_value_change_without_source(self):
        with self.assertRaisesRegex(ValueError, "地上階数"):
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
            {"code": "801", "label": "現地調査"},
        )

    def test_pr_body_is_plain_english_and_includes_source_column(self):
        body = attr.build_pr_body(
            "13101-bldg-1",
            "bldg-1",
            self.changes,
            {"storeysAboveGround#0": {"code": "801", "label": "現地調査"}},
        )
        reason = attr.reason_text(self.changes, {"storeysAboveGround#0": {"code": "801", "label": "現地調査"}}, [], "写真: https://example.test/evidence")
        self.assertEqual(reason, 'Checked "現地調査" and corrected "Storeys Above Ground" from "2" to "3".\n\n写真: https://example.test/evidence')
        self.assertNotIn("Checked", body)             # the sentence stands once, in the reason
        self.assertIn("| Item | Before | After | Confirmed source |", body)
        self.assertIn("現地調査 (801)", body)
        self.assertNotIn("storeysAboveGround", body)
        self.assertNotIn("<!--sec:reason-->", body)   # the reason is a field of the proposal: the kit writes its section

    def test_pr_body_follows_repo_language_not_ui_language(self):
        # Repo-facing text follows the repository language (lang param from
        # 4dcitygml.json), NOT the user's UI language: even with an English UI,
        # lang="ja" yields Japanese prose and Japanese attribute labels.
        self.assertEqual(os.environ.get("CITYGML_LANG"), "en")  # UI stays en
        body = attr.build_pr_body(
            "13101-bldg-1",
            "bldg-1",
            self.changes,
            {"storeysAboveGround#0": {"code": "801", "label": "現地調査"}},
            lang="ja",
        )
        self.assertEqual(attr.reason_text(self.changes, {"storeysAboveGround#0": {"code": "801", "label": "現地調査"}}, [], "", "ja"),
                         "「現地調査」を確認し、「地上階数」を「2」から「3」へ修正しました。")
        self.assertIn("| 項目 | 変更前 | 変更後 | 確認した出典 |", body)
        self.assertIn("現地調査（801）", body)
        self.assertNotIn("(please fill in)", body)   # no placeholder is written: the editors refuse an empty reason before they send

    def test_pr_body_groups_multiple_changes_using_same_source(self):
        changes = self.changes + [{
            "key": "usage#0", "tag": "usage", "index": 0,
            "old": "401", "new": "402", "label": "用途",
        }]
        sources = {
            "storeysAboveGround#0": {"code": "201", "label": "都市計画基礎調査"},
            "usage#0": {"code": "201", "label": "都市計画基礎調査"},
        }
        body = attr.reason_text(changes, sources, [], "")
        self.assertEqual(body.count('Checked "都市計画基礎調査"'), 1)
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
    def test_a_failed_send_is_retryable_in_both_editors(self):
        # S10: both editors send through the attribute editor's send_proposal
        attr_src = (REPO_ROOT / "tools" / "attr_editor" / "app.py").read_text(encoding="utf-8")
        tex_src = (REPO_ROOT / "tools" / "tex_editor" / "app.py").read_text(encoding="utf-8")
        send = attr_src[attr_src.index("    def send_proposal("):attr_src.index("    def create_pr(")]
        self.assertIn("Your edits remain on this screen", send)
        self.assertNotIn('"branch", "-D"', send)          # the branch is the proposal's copy: it stays after any send (BC6)
        self.assertIn('return self.send_proposal("attribute", code, gid, rel, apply, body)', attr_src)
        self.assertIn('return self.send_proposal("texture", code, gid, rel, apply, body)', tex_src)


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
            '<gml:name>801</gml:name><gml:description>現地調査</gml:description>'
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
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        subprocess.run(["git", "-C", str(root), "add", "."], check=True)
        subprocess.run(
            ["git", "-C", str(root), "-c", "user.name=Test", "-c",
             "user.email=test@example.com", "commit", "-q", "-m", "initial"],
            check=True,
        )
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
        subprocess.run(["git", "-C", str(root), "add", "."], check=True)
        subprocess.run(["git", "-C", str(root), "-c", "user.name=Test", "-c", "user.email=test@example.com",
                        "commit", "-q", "-m", "gen id"], check=True)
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
            "index": 0, "old": "2", "new": "3", "label": "地上階数",
        }]
        self.codes = {"801": "現地調査", "898": "不明", "999": "未作成"}

    def test_unknown_code_message_matches_legacy_japanese(self):
        with self.assertRaises(ValueError) as ctx:
            attr.validate_source_selections(
                self.changes,
                [{"key": "storeysAboveGround#0", "code": "898"}],
                self.codes, PLATEAU_NOT_SOURCES,
            )
        self.assertEqual(
            str(ctx.exception),
            "「不明」または「未作成」は、変更した属性の出典には選べません",
        )

    def test_missing_source_message_matches_legacy_japanese(self):
        with self.assertRaises(ValueError) as ctx:
            attr.validate_source_selections(self.changes, [], self.codes)
        self.assertEqual(
            str(ctx.exception),
            "変更した属性の出典を選んでください：地上階数",
        )

    def test_pretest_note_matches_legacy_japanese(self):
        self.assertEqual(
            attr.tr("editor.pretest_server_note",
                    "Detailed schema checks and more run again in the automated"
                    " checks after you send"),
            "詳細なスキーマチェックなどは送信後の自動チェックでもう一度確認します",
        )


class TestTexServerMessagesJapanese(_EnglishEnv):
    """Wave 3b regression: with CITYGML_LANG=ja, tex_editor server-generated messages keep returning the original Japanese."""

    def setUp(self):
        super().setUp()
        os.environ["CITYGML_LANG"] = "ja"

    def test_server_messages_match_legacy_japanese(self):
        self.assertEqual(
            tex.attr.tr("editor.err_push_failed",   # the shared send (S10) speaks from the attribute catalog
                   "Could not send to GitHub; nothing was sent. Your edits remain on this screen. Send again in a moment; if it keeps failing, tell the city. (Detail: {stderr})",
                   stderr="x"),
            "GitHub へ送信できませんでした。何も送られていません。編集内容はこの画面に残っています。しばらくしてからもう一度送ってください。続くときは都市に知らせてください。（詳細：x）",
        )
        # list values in params are filled with the same repr as the original f-string
        self.assertEqual(
            tex.tr("tex.err_shared_atlas",
                   "{orig} cannot be replaced because it is shared by multiple"
                   " buildings (owners: {owners})",
                   orig="a.jpg", owners=["b1"]),
            "a.jpg は複数の建物で共有されているため置き換えできません（対象：['b1']）",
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
        self.assertIn("runtime.SHARED_DIR / rel", hub_src)   # the editors are found next to the hub, never in a clone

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
                runtime.reset_caches()
                self.assertEqual(Path(runtime.git_exe()), bundled)
                self.assertTrue(runtime.git_bundled())
            runtime.reset_caches()

    def test_bundled_git_is_preferred_when_present(self):
        # hub-v1.2.1 writes the identity into the clone and hands credentials over per command,
        # so the computer's git configuration no longer decides which git runs: the bundle first.
        with tempfile.TemporaryDirectory() as d:
            bundled = Path(d) / "PortableGit" / "cmd" / ("git.exe" if runtime.WINDOWS else "git")
            bundled.parent.mkdir(parents=True)
            bundled.touch()
            system = str(Path(d) / "system" / "git")
            with patch.object(runtime, "SHARED_DIR", Path(d)), patch.object(runtime.shutil, "which", lambda _n: system):
                runtime.reset_caches()
                self.assertEqual(runtime.git_exe(), str(bundled))
                self.assertTrue(runtime.git_bundled())
            runtime.reset_caches()

    def test_path_git_is_used_without_a_bundle(self):
        with tempfile.TemporaryDirectory() as d:
            system = str(Path(d) / "system" / "git")
            with patch.object(runtime, "SHARED_DIR", Path(d)), patch.object(runtime.shutil, "which", lambda _n: system):
                runtime.reset_caches()
                self.assertEqual(runtime.git_exe(), system)
                self.assertFalse(runtime.git_bundled())
            runtime.reset_caches()

    def test_without_an_account_the_computers_credentials_are_never_used(self):
        # hub-v1.2.1: no account → helpers reset (anonymous fetch works, a push fails plainly);
        # the keychain / manager / global store of the computer is never consulted.
        for exe, bundled in (("C:/Program Files/Git/cmd/git.exe", False), ("C:/bundle/git.exe", True)):
            with fake_git(exe, bundled):
                self.assertEqual(runtime.git_args(net=True, store=accounts.store_for(None)), [exe, "-c", "credential.helper="])
                self.assertEqual(runtime.git_args(net=False), [exe])
                self.assertNotIn("manager", " ".join(runtime.git_args(net=True)))

    def test_a_v2_clone_gets_the_city_as_origin_and_nothing_else_changes(self):
        # v2 cloned from the person's fork and kept origin there; v3 sends to the city and has no
        # fork, so the hub makes origin the city when it opens the clone. Branches, unsent work,
        # the working tree and every other setting stay as they are.
        git = shutil.which("git")
        if not git:
            self.skipTest("git is not installed")

        def run(*args):
            return subprocess.run([git, "-C", d, *args], check=True, capture_output=True, text=True).stdout.strip()

        def local_config():
            return set(run("config", "--local", "--list").splitlines())
        with tempfile.TemporaryDirectory() as d, TempHome():
            root = Path(d)
            (root / "4dcitygml.json").write_text(json.dumps({"repo": "4dcitygml/sample-munich-station", "data_dirs": ["x"]}))
            (root / "x").mkdir(); (root / "x" / "a.gml").write_text("<x/>")
            run("init", "-q", "-b", "main")
            accounts.apply_clone_identity(root, "tester", 1)          # as the hub of v2 wrote it
            run("add", "."); run("commit", "-qm", "city")
            run("remote", "add", "origin", "https://github.com/tester/sample-munich-station-1.git")   # a renamed fork
            run("update-ref", "refs/remotes/origin/main", "HEAD")
            run("branch", "--set-upstream-to=origin/main", "main")
            run("switch", "-qc", "edit/b1-20260101"); (root / "x" / "a.gml").write_text("<y/>")
            run("commit", "-qam", "unsent"); run("switch", "-q", "main")
            (root / "x" / "a.gml").write_text("<dirty/>")                                       # work in progress
            refs, config = run("for-each-ref", "--format=%(refname) %(objectname)"), local_config()
            session = hub.Session()
            session.open_clone(root)
            self.assertEqual(run("remote", "get-url", "origin"), "https://github.com/4dcitygml/sample-munich-station.git")
            self.assertEqual(session.hub.nwo(), "4dcitygml/sample-munich-station")
            self.assertEqual(config ^ local_config(), {                                       # the one setting
                "remote.origin.url=https://github.com/tester/sample-munich-station-1.git",
                "remote.origin.url=https://github.com/4dcitygml/sample-munich-station.git"})
            self.assertEqual(run("for-each-ref", "--format=%(refname) %(objectname)"), refs)  # every branch as it was
            self.assertEqual((root / "x" / "a.gml").read_text(), "<dirty/>")
            # opened again: nothing to do; the city over SSH, a remote not on GitHub, no city: left alone
            self.assertFalse(hub.session.git_sync.origin_to_city(root, runtime.upstream_url(root)))
            for url in ("git@github.com:4dcitygml/sample-munich-station.git", "git@github.com-alias:tester/x.git", "/srv/mirror"):
                run("remote", "set-url", "origin", url)
                self.assertFalse(hub.session.git_sync.origin_to_city(root, runtime.upstream_url(root)))
                self.assertEqual(run("remote", "get-url", "origin"), url)
            run("remote", "set-url", "origin", "https://github.com/tester/sample-munich-station.git")
            self.assertFalse(hub.session.git_sync.origin_to_city(root, None))
            with patch.object(runtime, "git_exe", lambda: None):
                self.assertFalse(hub.session.git_sync.origin_to_city(root, runtime.upstream_url(root)))
            self.assertEqual(run("remote", "get-url", "origin"), "https://github.com/tester/sample-munich-station.git")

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

    def test_hub_repo_commands_use_resolved_git(self):
        seen = []
        fake_run = lambda args, **kwargs: seen.append(args) or SimpleNamespace(returncode=0, stdout="true\n")
        with fake_git("/bundle/PortableGit/cmd/git.exe", True), patch.object(runtime.subprocess, "run", fake_run):
            with tempfile.TemporaryDirectory() as d:
                self.assertEqual(hub.Hub(Path(d), hub.SESSION)._git("status"), "true")
        self.assertEqual(seen[0][0], "/bundle/PortableGit/cmd/git.exe")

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
        other.start(None, "4dcitygml/sample-tokyo-station")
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

    def test_disconnect_clears_the_clone_identity(self):
        git = shutil.which("git")
        if not git:
            self.skipTest("git is not installed")
        with tempfile.TemporaryDirectory() as d:
            subprocess.run([git, "-C", d, "init", "-q"], check=True)
            self.acc.save_account("tester", "saved-token", 1)
            with fake_git(git):
                self.session.start(d, "4dcitygml/sample-munich-station", sync=False)
                self.mgr.use_saved("tester")
                self.assertEqual(self.acc.clone_identity(d)["name"], "tester")
                self.mgr.disconnect()
                self.assertEqual(self.acc.clone_identity(d), {"name": "", "email": ""})

    def test_legacy_review_removes_only_on_request(self):
        legacy = runtime.legacy_credentials_path()
        legacy.write_text(accounts.store_line("y"))
        st = self.mgr.state()
        self.assertTrue(st["legacy"]["plainStore"])
        self.assertFalse(st["legacyReviewed"])
        self.assertEqual(self.mgr.review_legacy(False), [])
        self.assertTrue(legacy.exists())
        self.assertTrue(self.mgr.state()["legacyReviewed"])
        self.assertEqual(self.mgr.review_legacy(True), ["plainStore"])
        self.assertFalse(legacy.exists())

    def test_sign_in_offline_is_a_plain_sentence(self):
        def fake(url, f, timeout=15):
            raise hub.urllib.error.URLError("no network")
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
                if path.suffix not in (".py", ".js", ".html") or "tests" in path.parts:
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
        city = patch.dict(os.environ, {"CITYGML_UPSTREAM": "4dcitygml/sample-munich-station"})   # as the launcher names it
        city.start()
        self.addCleanup(city.stop)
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
        self.assertNotIn("クローンが見つかりません", text)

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
        self.assertIn("状態：初回セットアップ中（正常です。停止していません）", text)
        self.assertIn("この都市に記録されたアカウントを使います。アカウント画面は省略されることがあります", text)
        self.assertIn("ブラウザの案内を進めてください", text)


class TestDest(unittest.TestCase):
    def test_default_dest_is_not_asked(self):
        d = Path(hub.Session().default_dest())
        self.assertEqual(d.parent.name, "Documents")
        self.assertTrue(d.name.startswith("CityGML Data"))

    def test_partial_clone_is_preserved_and_next_empty_dest_is_selected(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d) / "CityGML Data"
            base.mkdir()
            (base / "途中データ").write_text("keep", encoding="utf-8")
            self.assertEqual(hub.session.next_available_dest(base), Path(d) / "CityGML Data2")
            self.assertTrue((base / "途中データ").is_file())

    def test_file_at_default_path_is_also_avoided(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d) / "CityGML Data"
            base.write_text("do not overwrite", encoding="utf-8")
            self.assertEqual(hub.session.next_available_dest(base), Path(d) / "CityGML Data2")


class TestGitConfig(unittest.TestCase):
    def test_hub_has_no_global_git_writer(self):
        # hub-v1.2.1: the commit identity is written into the clone's own config by
        # accounts.apply_clone_identity; nothing writes `git config --global` any more.
        for name in ("git_config_set", "apply_git_identity", "write_git_credentials", "save_token", "load_token"):
            self.assertFalse(any(hasattr(m, name) for m in (hub, hub.city_screen, hub.session)), name)
        src = "".join((REPO_ROOT / "tools" / "hub" / f).read_text(encoding="utf-8") for f in ("app.py", "city_screen.py", "session.py"))
        self.assertNotIn('"config", "--global", key, val', src)
        self.assertNotIn("gh\", \"auth\", \"token", src)

    def test_git_choice_ignores_the_computers_git_configuration(self):
        # hub-v1.2.1: identity lives in the clone, credentials are handed over per command,
        # so whether the person configured git globally does not decide which git runs.
        exe = shutil.which("git")
        if not exe:
            self.skipTest("git is not installed")
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": str(Path(d) / "gitconfig")}):
            runtime.reset_caches()
            self.assertEqual(runtime.git_exe(), exe)
        runtime.reset_caches()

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
        self.hub_obj.kit_github = client
        self.hub_obj._kept_copies = lambda nwo: []      # the copies of this computer's own files are not read here

    def tearDown(self):
        hub.SESSION.account = self._auth
        self._clone.cleanup()
        super().tearDown()

    def _write(self, token, path, payload, method="POST"):
        status, data, _ = self.gh.call(f"/repos/{self.CITY}{path}", token, method, payload)
        assert status in (200, 201), data
        return data

    def _proposal(self, title):
        """An issue as the kit sends it: opened with the mark, then its data out of sight."""
        from interfaces import handover_issue
        made = self._write("tok", "/issues", {"title": title, "body": "about\n\n" + handover_issue.MARK + "\n"})
        self._write("tok", f"/issues/{made['number']}", {"body": "about\n\n" + handover_issue.PLACEHOLDER}, "PATCH")
        return made["number"]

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
        self._write("bot-token", f"/issues/{number}/comments", {"body": handover_run.comment(head if len(head) == 40 else head * 40, "b" * 40, found)})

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
        self.assertTrue(all(rows[number]["copy"] is None and rows[number]["open"] is None for number in rows))
        self.assertEqual([i["number"] for i in r["issues"]], [opinion])
        self.assertEqual((r["merged"], r["badge"]), (2, hub.badge_for(2)))  # whoever opened the pull request
        self.assertEqual(len(self.asked), 3)                                 # two searches and one read of who may write (asked once for the one login), and nothing of the city's copies

    def test_a_proposal_to_be_sent_again_opens_on_its_copy_and_a_copy_without_a_row_is_listed(self):
        # the copies this computer kept (one per send): a row is matched to its copy by receipt, then by the commit the checks judged;
        # a copy no row has is listed at once; a copy a later copy names leaves the list with its row
        hub.SESSION.account = _FakeAuth(token="tok", login="tester")
        failed, replaced = self._proposal("failed"), self._proposal("replaced")
        self._result(failed, "f", [("CityGML format", True, ["x"])])
        self._result(replaced, "e", [("CityGML format", True, ["x"])])
        copies = [{"commit": "f" * 40, "time": "2026-11-29T09:00:00+00:00", "kind": "attribute", "tile": "T1", "building": "G1"},          # matched by commit
                  {"commit": "1" * 40, "time": "2026-11-29T09:10:00+00:00", "kind": "texture", "tile": "T2", "building": "G2", "receipt": replaced},
                  {"commit": "2" * 40, "time": "2026-11-29T09:20:00+00:00", "kind": "attribute", "tile": "T3", "building": "G3", "earlier": "1" * 40, "receipt": 77},   # arrived (a receipt), so it takes its place
                  {"commit": "3" * 40, "time": "2026-11-29T09:30:00+00:00", "kind": "attribute", "tile": "T4", "building": "G4", "stopped": True}]
        self.hub_obj._kept_copies = lambda nwo: copies
        rows = self.hub_obj._fetch_contributions()["proposals"]
        by = {p["number"]: p for p in rows}
        self.assertEqual(by[failed]["open"], {"tool": "attr_editor", "tile": "T1", "bid": "G1", "copy": "f" * 40})
        self.assertNotIn(replaced, by)                                                  # a later copy names the copy of this row
        self.assertEqual([(p["status"], p["number"], p["next"], p["title"]) for p in rows if p["number"] is None],
                         [("nothing_sent", None, "again", "G4 T4")])                      # the copy with a receipt but no row is not told here
        self.assertEqual([p["open"]["copy"] for p in rows if p["number"] is None], ["3" * 40])
        self.assertEqual([p["updated"] for p in rows], sorted((p["updated"] for p in rows), reverse=True))
        # a texture copy opens only where this clone still holds its commit (the editor reads the sent images from it)
        self.hub_obj._kept_copies = lambda nwo: [{**copies[1], "receipt": failed}]
        opens = lambda: next(p for p in self.hub_obj._fetch_contributions()["proposals"] if p["number"] == failed)["open"]      # noqa: E731
        self.assertIsNone(opens())                                                              # a folder that is no clone
        put = lambda *args, data=b"": subprocess.run(["git", "-C", self._clone.name, *args], input=data, capture_output=True, check=True).stdout.decode().strip()   # noqa: E731
        put("init", "-q")
        who = "A <1+a@users.noreply.github.com> 1764288000 +0000"
        held = put("hash-object", "-t", "commit", "-w", "--stdin", data=f"tree {put('mktree')}\nauthor {who}\ncommitter {who}\n\nUpdate\n".encode())
        self.hub_obj._kept_copies = lambda nwo: [{**copies[1], "receipt": failed, "commit": held}]
        self.assertEqual(opens(), {"tool": "tex_editor", "tile": "T2", "bid": "G2", "copy": held})

    def test_the_copies_this_computer_kept_are_read_from_its_file_of_the_city(self):
        with tempfile.TemporaryDirectory() as home:
            where = Path(home) / ".citygml" / "copies"
            where.mkdir(parents=True)
            (where / "4dcitygml__sample-munich-station.json").write_text(json.dumps({"copies": {"c" * 40: {"kind": "attribute", "receipt": 3}, "d": "broken", "--batch": {"kind": "texture"}, "e" * 39: {}, "F" * 40: {}}}), encoding="utf-8")
            with patch.object(hub.runtime, "home", lambda: Path(home)):
                kept = lambda nwo: hub.Hub._kept_copies(self.hub_obj, nwo)      # noqa: E731  (the test's setUp stands the method in)
                self.assertEqual(kept(self.CITY), [{"kind": "attribute", "receipt": 3, "commit": "c" * 40}])
                self.assertEqual(kept("4dcitygml/other"), [])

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
