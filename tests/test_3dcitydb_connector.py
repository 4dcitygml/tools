#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import base64
import importlib.util
import os
import io
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from lxml import etree

TOOLS_ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = TOOLS_ROOT / "connectors" / "3dcitydb" / "connector.py"
SPEC = importlib.util.spec_from_file_location("citydb_sync_connector", MODULE_PATH)
assert SPEC and SPEC.loader
connector = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = connector
SPEC.loader.exec_module(connector)
GH_ACCOUNT = connector.gh_account   # the real one; the send tests put a fixed account in its place

from tests.support import accounts  # noqa: E402  (the hub's helper that gives a clone an account's identity)


class _RepoFixture(unittest.TestCase):
    """A city repository with one committed CityGML; no gh login."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.repo = Path(self.temp.name)
        # Keep the test independent of the developer's gh login: an empty gh config directory
        # makes `gh auth status` answer "not logged in" at once, with no keychain or network.
        self._gh_env = {k: os.environ.get(k) for k in ("GH_CONFIG_DIR", "GH_TOKEN", "GITHUB_TOKEN")}
        os.environ["GH_CONFIG_DIR"] = str(self.repo / ".gh-config")
        os.environ.pop("GH_TOKEN", None)
        os.environ.pop("GITHUB_TOKEN", None)
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=self.repo, check=True)
        subprocess.run(["git", "config", "user.name", "Test"], cwd=self.repo, check=True)
        subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=self.repo, check=True)
        self.base = TOOLS_ROOT / "tests" / "fixtures" / "base.gml"
        self.head = TOOLS_ROOT / "tests" / "fixtures" / "prA_attr.gml"
        (self.repo / "city.gml").write_bytes(self.base.read_bytes())
        subprocess.run(["git", "add", "city.gml"], cwd=self.repo, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "base"], cwd=self.repo, check=True)

    def tearDown(self) -> None:
        for key, value in self._gh_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.temp.cleanup()

    def config(self, export: Path) -> object:
        return connector.SyncConfig.load(
            self.repo,
            citygml=Path("city.gml"),
            export_file=export,
        )


class ConnectorTests(_RepoFixture):
    def test_noop_plan_has_no_changes(self) -> None:
        plan = connector.plan_sync(self.config(self.base))
        self.assertEqual(plan.classification, "none")
        self.assertTrue(plan.verified)
        self.assertEqual(plan.output, plan.base)

    def test_attribute_plan_is_single_and_minimal(self) -> None:
        plan = connector.plan_sync(self.config(self.head))
        self.assertEqual(plan.classification, "single")
        self.assertTrue(plan.verified)
        self.assertEqual(len(plan.modified), 1)
        self.assertEqual(plan.methods[plan.modified[0]], "leaf")
        self.assertNotEqual(plan.output, plan.base)

    def test_dirty_repository_fails_closed(self) -> None:
        (self.repo / "notes.txt").write_text("untracked", encoding="utf-8")
        with self.assertRaises(connector.SyncError):
            connector.plan_sync(self.config(self.base))

    def test_stale_local_base_fails_closed(self) -> None:
        old_head = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=self.repo, check=True, text=True, capture_output=True
        ).stdout.strip()
        subprocess.run(
            ["git", "update-ref", "refs/remotes/origin/main", old_head], cwd=self.repo, check=True
        )
        subprocess.run(
            ["git", "commit", "-q", "--allow-empty", "-m", "local only"], cwd=self.repo, check=True
        )
        with self.assertRaises(connector.SyncError):
            connector.plan_sync(self.config(self.base))

    def test_citygml_must_be_inside_repository(self) -> None:
        with self.assertRaises(connector.SyncError):
            connector.SyncConfig.load(self.repo, citygml=self.base, export_file=self.base)

    def test_pr_body_prefills_public_fields_and_anchor(self) -> None:
        plan = connector.plan_sync(self.config(self.head))
        building_id = plan.modified[0]
        proposal = connector.ProposalInput(
            building_id=building_id,
            reason="現地確認による修正",
            source="2026年度調査",
            public_author="example-user",
        )
        body = connector.render_pr_body(plan, proposal)
        self.assertNotIn("<!--sec:reason-->", body)           # the reason is a field of the proposal: the kit writes its section
        self.assertNotIn("現地確認による修正", body)
        self.assertIn(building_id, body)
        self.assertIn("example-user", body)
        self.assertIn("2026年度調査", body)

    def test_normalize_default_core_namespace(self) -> None:
        raw = b'<CityModel xmlns="http://www.opengis.net/citygml/2.0"><cityObjectMember></cityObjectMember></CityModel>'
        normalized = connector.normalize_citydb_export(raw)
        self.assertIn(b"<core:CityModel", normalized)
        self.assertIn(b"<core:cityObjectMember>", normalized)
        self.assertIn(b"</core:CityModel>", normalized)

    def test_restores_encoded_uro_attributes(self) -> None:
        raw = b'''<core:CityModel xmlns:core="http://www.opengis.net/citygml/2.0"
          xmlns:bldg="http://www.opengis.net/citygml/building/2.0"
          xmlns:gen="http://www.opengis.net/citygml/generics/2.0"
          xmlns:gml="http://www.opengis.net/gml"><core:cityObjectMember>
          <bldg:Building gml:id="b1"><gen:genericAttributeSet name="uro:buildingDataQualityAttribute#0">
          <gen:stringAttribute name="lodType"><gen:value>2</gen:value></gen:stringAttribute>
          <gen:stringAttribute name="lodType@codeSpace"><gen:value>codes.xml</gen:value></gen:stringAttribute>
          </gen:genericAttributeSet></bldg:Building></core:cityObjectMember></core:CityModel>'''
        output, count = connector.restore_generic_uro(
            raw, uro_namespace="https://www.geospatial.jp/iur/uro/3.0"
        )
        self.assertEqual(count, 1)
        self.assertIn(b"buildingDataQualityAttribute", output)
        self.assertIn(b'codeSpace="codes.xml"', output)
        self.assertNotIn(b"genericAttributeSet", output)

    def test_uro3_round_trip_is_semantically_identical(self) -> None:
        stylesheet = etree.parse(
            str(TOOLS_ROOT / "connectors" / "3dcitydb" / "xslt" / "uro_to_generic.xsl")
        )
        transformed = etree.XSLT(stylesheet)(etree.parse(io.BytesIO(self.base.read_bytes())))
        restored, count = connector.restore_generic_uro(
            bytes(transformed), uro_namespace=connector.detect_uro_namespace(self.base.read_bytes())
        )
        self.assertGreater(count, 0)
        diff = connector.diff_sources(self.base.read_bytes(), restored, "base", "roundtrip")
        self.assertEqual(diff["summary"]["modified"], 0)
        self.assertEqual(diff["summary"]["added"], 0)
        self.assertEqual(diff["summary"]["deleted"], 0)

    def test_geometry_proposal_is_not_published(self) -> None:
        geometry = TOOLS_ROOT / "tests" / "fixtures" / "prB_geom.gml"
        plan = connector.plan_sync(self.config(geometry))
        proposal = connector.ProposalInput(
            building_id=plan.modified[0],
            reason="geometry correction",
            source="survey",
            public_author="example-user",
        )
        with self.assertRaises(connector.SyncError):
            connector.create_proposal(self.config(geometry), plan, proposal)

    def test_selected_building_output_excludes_other_changes(self) -> None:
        namespaces = (
            'xmlns:core="http://www.opengis.net/citygml/2.0" '
            'xmlns:bldg="http://www.opengis.net/citygml/building/2.0" '
            'xmlns:gml="http://www.opengis.net/gml"'
        )
        def model(a: str, b: str) -> bytes:
            return (
                f'<core:CityModel {namespaces}>'
                '<core:cityObjectMember><bldg:Building gml:id="A">'
                f'<bldg:storeysAboveGround>{a}</bldg:storeysAboveGround>'
                '</bldg:Building></core:cityObjectMember>'
                '<core:cityObjectMember><bldg:Building gml:id="B">'
                f'<bldg:storeysAboveGround>{b}</bldg:storeysAboveGround>'
                '</bldg:Building></core:cityObjectMember></core:CityModel>'
            ).encode()

        base = model("3", "3")
        result = connector.reconstruct(base, model("5", "6"))
        plan = connector.SyncPlan(
            base_sha="test",
            original_branch="main",
            classification=result.classification,
            verified=result.verified,
            modified=result.modified,
            added=result.added,
            deleted=result.deleted,
            renamed=result.renamed,
            methods=result.methods,
            warnings=result.warnings,
            changes=connector.diff_sources(base, result.output, "base", "head")["buildings"],
            versioning={},
            output=result.output,
            base=base,
        )
        selected = connector.output_for_building(plan, "A")
        diff = connector.diff_sources(base, selected, "base", "selected")
        self.assertEqual([change["id"] for change in diff["buildings"]], ["A"])

    def test_prepare_fetches_official_and_detects_same_building_conflict(self) -> None:
        with tempfile.TemporaryDirectory() as remote_temp, tempfile.TemporaryDirectory() as checkout_temp:
            remote = Path(remote_temp) / "official.git"
            subprocess.run(["git", "init", "-q", "--bare", remote], check=True)
            subprocess.run(["git", "remote", "add", "origin", remote], cwd=self.repo, check=True)
            subprocess.run(["git", "push", "-q", "-u", "origin", "main"], cwd=self.repo, check=True)

            plan = connector.plan_sync(self.config(self.head))
            building_id = plan.modified[0]
            ready = connector.check_pr_readiness(self.config(self.head), plan, building_id)
            self.assertTrue(ready.ready)

            official = Path(checkout_temp) / "official"
            subprocess.run(["git", "clone", "-q", "-b", "main", remote, official], check=True)
            subprocess.run(["git", "config", "user.name", "Official"], cwd=official, check=True)
            subprocess.run(
                ["git", "config", "user.email", "official@example.invalid"],
                cwd=official,
                check=True,
            )
            (official / "city.gml").write_bytes(
                (TOOLS_ROOT / "tests" / "fixtures" / "prB_geom.gml").read_bytes()
            )
            subprocess.run(["git", "add", "city.gml"], cwd=official, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "official update"], cwd=official, check=True)
            subprocess.run(["git", "push", "-q", "origin", "main"], cwd=official, check=True)

            conflict = connector.check_pr_readiness(self.config(self.head), plan, building_id)
            self.assertFalse(conflict.ready)
            self.assertTrue(conflict.conflict)
            self.assertIn(building_id, conflict.official_changed_buildings)

    def test_ui_documents_versioning_field_mapping(self) -> None:
        html = (TOOLS_ROOT / "connectors" / "3dcitydb" / "web" / "index.html").read_text()
        self.assertIn("FEATURE.updating_person", html)
        self.assertIn("FEATURE.reason_for_update", html)
        self.assertIn("FEATURE.lineage", html)
        self.assertIn("Send a proposal to the official repository", html)
        self.assertIn(">Send proposal</button>", html)
        javascript = (TOOLS_ROOT / "connectors" / "3dcitydb" / "web" / "app.js").read_text()
        self.assertIn("/api/prepare", javascript)
        # the approved texts of the send (maintainer, 2026-11-28)
        for text in ("Sending. This takes about two minutes. Please keep this window open.",
                     "Your proposal has been received${number}. It will be published after the city's staff have looked at it.",
                     "The connection was lost while sending. Your proposal may have arrived${number}. "
                     "Please do not send it again; check its state in the hub."):
            self.assertIn(text, javascript)
        self.assertNotRegex(html + javascript, r"pull request|\bPR\b")


CITY = "example-city/sample-city"


class SendThroughTheKitTests(_RepoFixture):
    """Step 4 of #85: after the commit, the kit sends the proposal to the city as an issue that
    carries the commit as a git bundle (interface A); nothing is pushed and no real gh runs."""

    def setUp(self) -> None:
        super().setUp()
        for folder in (TOOLS_ROOT / "kit", TOOLS_ROOT / "kit" / "tests"):
            if str(folder) not in sys.path:
                sys.path.insert(0, str(folder))
        from fake_github import FakeGitHub
        from shared.gh_client import GitHub
        (self.repo / "4dcitygml.json").write_text('{"repo": "%s", "min_hub": "hub-v3.0.0"}\n' % CITY, encoding="utf-8")
        (self.repo / "docs").mkdir()
        (self.repo / "docs/data-contribution-policy.md").write_text("# Policy\n\nversion: 2026-11-29\n", encoding="utf-8")   # names the version the commit records
        subprocess.run(["git", "add", "4dcitygml.json", "docs"], cwd=self.repo, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "declaration"], cwd=self.repo, check=True)
        self.remote = tempfile.TemporaryDirectory()
        official = Path(self.remote.name) / "official.git"
        subprocess.run(["git", "init", "-q", "--bare", official], check=True)
        subprocess.run(["git", "remote", "add", "origin", official], cwd=self.repo, check=True)
        subprocess.run(["git", "push", "-q", "-u", "origin", "main"], cwd=self.repo, check=True)
        self.hub = FakeGitHub(CITY)
        self.hub.waits = []
        self.hub.add_user("tok-a", "alice", 1)

        def kit_send(request, token, say):
            connector.propose.run(request, GitHub(token, call=self.hub.call, pause=0, sleep=lambda _s: None), say,
                                  sleep=self.hub.waits.append)
        # the account that sends (alice, id 1) and the repository's identity agree (#99, B11): the
        # scratch repository gets the account's noreply address by the hub's own helper
        self.assertTrue(accounts.apply_clone_identity(self.repo, "alice", 1))
        for name, value in (("kit_send", kit_send), ("gh_token", lambda _config: "tok-a"),
                            ("gh_account", lambda _config: ("alice", 1))):
            patcher = unittest.mock.patch.object(connector, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.head_before = self.git("rev-parse", "HEAD")
        self.plan = connector.plan_sync(self.config(self.head))
        self.proposal = connector.ProposalInput(building_id=self.plan.modified[0], reason="Checked on site.",
                                                source="Survey 2026", public_author="example-user")

    def tearDown(self) -> None:
        self.remote.cleanup()
        super().tearDown()

    def git(self, *args: str) -> str:
        return subprocess.run(["git", *args], cwd=self.repo, check=True, text=True, capture_output=True).stdout.strip()

    def send(self) -> dict:
        return connector.create_proposal(self.config(self.head), self.plan, self.proposal)

    def sent_bundle(self, number: int = 1) -> bytes:
        from interfaces import handover_issue as fmt
        node = self.hub.nodes[number]
        texts = [node["versions"][1][1]] + [c["versions"][1][1] for _, c in sorted(self.hub.comments.items()) if c["number"] == number]
        got = fmt.parse(texts)
        self.assertEqual(got["kind"], "proposal", got)
        return got["cargo"]

    def as_before(self, branches: int) -> None:
        """The repository as before the send: on main at the same commit, clean, no worktree left,
        and `branches` proposal branches; nothing pushed to the official repository."""
        self.assertEqual((self.git("branch", "--show-current"), self.git("rev-parse", "HEAD")), ("main", self.head_before))
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual(len(self.git("worktree", "list").splitlines()), 1)
        self.assertEqual(len(self.git("branch", "--list", "citydb/*").splitlines()), branches)
        self.assertEqual(self.git("ls-remote", "--heads", "origin").count("refs/heads/"), 1)

    def test_a_send_is_received_with_its_number_and_the_bundle_holds_one_commit(self) -> None:
        from interfaces import handover_issue as fmt
        result = self.send()
        self.assertEqual(result, {"receipt": 1, "url": f"https://github.com/{CITY}/issues/1"})
        self.assertEqual(self.hub.waits, [120])                         # the kit's wait, not slept here
        self.assertEqual(self.hub.nodes[1]["title"], f"Update attributes from 3DCityDB: {self.proposal.building_id}")
        text = fmt.human_part(self.hub.nodes[1]["versions"][0][1])
        self.assertTrue(text.rstrip().endswith("## Reason and supporting evidence <!--sec:reason-->\n\nChecked on site."), text)
        self.assertEqual(text.count("<!--sec:reason-->"), 1)             # the kit is the one writer of the section
        branch = self.git("branch", "--list", "citydb/*").strip()
        header = self.sent_bundle().split(b"\n\n", 1)[0].decode()
        self.assertEqual([line.split()[0] for line in header.splitlines() if line.startswith("-")], [f"-{self.plan.base_sha}"])
        self.assertIn(self.git("rev-parse", branch).encode(), header.encode())
        self.assertEqual(self.git("rev-list", "--count", f"{self.plan.base_sha}..{branch}"), "1")
        self.as_before(branches=1)                                      # the proposal's branch stays

    def test_a_proposal_too_large_is_refused_with_nothing_written(self) -> None:
        real = connector.output_for_building

        def big(plan, building_id):   # the building's change and a note git cannot make much smaller, inside the building
            out = real(plan, building_id)
            start = out.index(b">", connector.building_spans(out)[building_id][0]) + 1
            return out[:start] + b"<!-- " + base64.b64encode(os.urandom(600_000)) + b" -->" + out[start:]
        with unittest.mock.patch.object(connector, "output_for_building", big), self.assertRaises(connector.SyncError) as ctx:
            self.send()
        self.assertRegex(str(ctx.exception), r"^This proposal is too large to send \(6\d\d KB; at most 4\d\d KB can be sent\)\.$")
        self.assertEqual((self.hub.nodes, self.hub.writes), ({}, 0))
        self.as_before(branches=0)

    def test_a_check_that_fails_stops_the_send_with_nothing_written(self) -> None:
        # #106: the city's checks judge the commit before the kit sends it; a row the pull request would fail
        # (here the format: the file is left malformed) stops the send, and the repository is as before
        real = connector.output_for_building
        broken = lambda plan, building_id: real(plan, building_id).replace(b"</bldg:Building>", b"</bldg:Buildin>", 1)  # noqa: E731
        with unittest.mock.patch.object(connector, "output_for_building", broken), self.assertRaises(connector.SyncError) as ctx:
            self.send()
        said = str(ctx.exception).splitlines()
        self.assertEqual(said[0], "Your proposal was not sent: the check before sending found something to put right. Put it right and send again.")
        self.assertIn("• CityGML format", said)
        self.assertEqual((self.hub.nodes, self.hub.writes), ({}, 0))
        self.as_before(branches=0)

    def test_a_check_with_a_note_is_shown_and_the_send_goes_on(self) -> None:
        # #106: an advisory row (here: 250 storeys, above what the plausibility check expects) is shown, the send goes on
        real = connector.output_for_building
        tall = lambda plan, building_id: real(plan, building_id).replace(b">4</bldg:storeysAboveGround>",  # noqa: E731
                                                                         b">250</bldg:storeysAboveGround>", 1)
        with unittest.mock.patch.object(connector, "output_for_building", tall):
            result = self.send()
        self.assertEqual(result["receipt"], 1)
        said = result["checks"].splitlines()
        self.assertEqual(said[0], "Sent. The check before sending noted the following; it does not hold your proposal up:")
        self.assertIn("• Attribute value plausibility", said)
        self.as_before(branches=1)

    def test_a_lost_connection_after_the_issue_exists_says_it_may_have_arrived(self) -> None:
        self.hub.writes_left = 1                                        # the issue is created, then the line breaks
        self.assertEqual(self.send(), {"receipt": 1, "url": f"https://github.com/{CITY}/issues/1", "unknown": True})
        self.as_before(branches=1)                                      # it may have arrived: kept

    def test_no_answer_to_the_creating_request_says_it_may_have_arrived_without_a_number(self) -> None:
        self.hub.down = True
        self.assertEqual(self.send(), {"unknown": True})
        self.as_before(branches=1)

    def test_a_failed_send_leaves_the_repository_as_before(self) -> None:
        self.hub.users.pop("tok-a")                                     # GitHub refuses: nothing was sent
        with self.assertRaises(connector.SyncError) as ctx:
            self.send()
        self.assertIn("The proposal could not be sent to GitHub. Nothing was sent.", str(ctx.exception))
        self.assertIn("Bad credentials", str(ctx.exception))
        self.assertEqual(self.hub.nodes, {})
        self.as_before(branches=0)

    def test_a_repository_that_names_no_city_sends_nothing(self) -> None:
        (self.repo / "4dcitygml.json").write_text("{}\n", encoding="utf-8")
        subprocess.run(["git", "commit", "-q", "-am", "no city"], cwd=self.repo, check=True)
        subprocess.run(["git", "push", "-q", "origin", "main"], cwd=self.repo, check=True)
        self.head_before = self.git("rev-parse", "HEAD")
        self.plan = connector.plan_sync(self.config(self.head))
        with self.assertRaises(connector.SyncError) as ctx:
            self.send()
        self.assertIn("does not name its city", str(ctx.exception))
        self.assertEqual(self.hub.writes, 0)
        self.as_before(branches=0)

    def declare(self, text: str) -> None:
        """The city's declaration as `text`, committed and published, and Sync run again."""
        (self.repo / "4dcitygml.json").write_text(text, encoding="utf-8")
        subprocess.run(["git", "commit", "-q", "-am", "declaration"], cwd=self.repo, check=True)
        subprocess.run(["git", "push", "-q", "origin", "main"], cwd=self.repo, check=True)
        self.head_before = self.git("rev-parse", "HEAD")
        self.plan = connector.plan_sync(self.config(self.head))

    # B1 (#99): a city that has not moved to v3 has no intake; an issue sent there would lie unseen

    def test_a_city_that_has_not_moved_to_v3_is_sent_nothing(self) -> None:
        for declared in (', "min_hub": "hub-v2.0.0"', ', "min_hub": "hub-v2.9.9-rc.2"', ""):
            with self.subTest(declared=declared):
                self.declare('{"repo": "%s"%s}\n' % (CITY, declared))
                with unittest.mock.patch.object(connector, "check_pr_readiness") as fetch, \
                        unittest.mock.patch.object(connector, "check_author") as author, \
                        self.assertRaises(connector.SyncError) as ctx:
                    self.send()
                self.assertEqual(str(ctx.exception), "This city does not take proposals from this version of the tool "
                                 "yet. You can view and edit; sending will work once the city has moved to version 3.")
                fetch.assert_not_called()                               # refused before anything is fetched
                author.assert_not_called()
                self.assertEqual((self.hub.nodes, self.hub.writes), ({}, 0))
                self.as_before(branches=0)

    def test_a_prerelease_of_v3_counts_as_v3(self) -> None:
        self.declare('{"repo": "%s", "min_hub": "hub-v3.0.0-rc.2"}\n' % CITY)
        self.assertEqual(self.send()["receipt"], 1)

    # B11 (#99): the commit carries the noreply address of the account that sends

    def test_an_author_that_is_not_the_sending_account_stops_before_the_commit(self) -> None:
        with unittest.mock.patch.object(connector, "gh_account", lambda _config: ("bob", 2)), \
                self.assertRaises(connector.SyncError) as ctx:
            self.send()
        self.assertEqual(str(ctx.exception),
                         "This repository's git address is 1+alice@users.noreply.github.com, but GitHub CLI is signed "
                         "in as bob, whose proposals must carry 2+bob@users.noreply.github.com. Nothing was sent. To "
                         "put it right, set this repository's git address to 2+bob@users.noreply.github.com (git config "
                         "user.email 2+bob@users.noreply.github.com), or sign in to GitHub CLI as the account of "
                         "1+alice@users.noreply.github.com; then try again.")
        self.assertEqual((self.hub.nodes, self.hub.writes), ({}, 0))
        self.as_before(branches=0)
        self.assertEqual(accounts.clone_identity(self.repo)["email"], "1+alice@users.noreply.github.com")   # read, not written

    def test_the_identity_is_what_git_will_use_author_and_committer(self) -> None:
        # read with git var (the repository's configuration and the environment, as git commits);
        # here a fake answer: a committer that is not the author, or no identity at all
        real = connector.run

        def answers(author: str, committer: str):
            def run(args, **how):
                if list(args[:2]) == ["git", "var"]:
                    ident = {"GIT_AUTHOR_IDENT": author, "GIT_COMMITTER_IDENT": committer}[args[2]]
                    return subprocess.CompletedProcess(args, 0 if ident else 128, stdout=ident, stderr="")
                return real(args, **how)
            return run
        config = self.config(self.head)
        with unittest.mock.patch.object(connector, "run", answers("alice <1+alice@users.noreply.github.com> 1 +0000",
                                                                  "alice <1+alice@users.noreply.github.com> 1 +0000")):
            connector.check_author(config)                              # agrees: nothing said
        with unittest.mock.patch.object(connector, "run", answers("alice <1+alice@users.noreply.github.com> 1 +0000",
                                                                  "ci <ci@example.invalid> 1 +0000")), \
                self.assertRaises(connector.SyncError) as ctx:
            connector.check_author(config)
        self.assertIn("git address is 1+alice@users.noreply.github.com and ci@example.invalid,", str(ctx.exception))
        with unittest.mock.patch.object(connector, "run", answers("", "")), self.assertRaises(connector.SyncError) as ctx:
            connector.check_author(config)
        self.assertTrue(str(ctx.exception).startswith("This repository has no git address, and GitHub CLI is signed "
                                                      "in as alice, whose proposals must carry "
                                                      "1+alice@users.noreply.github.com. Nothing was sent."))

    def test_the_account_is_read_from_gh_api_user(self) -> None:
        calls = []

        def answer(stdout: str, code: int = 0):
            def run(args, **how):
                calls.append(list(args))
                return subprocess.CompletedProcess(args, code, stdout=stdout, stderr="")
            return run
        with unittest.mock.patch.object(connector, "run", answer('{"login": "alice", "id": 1, "name": "A"}')):
            self.assertEqual(GH_ACCOUNT(self.config(self.head)), ("alice", 1))
        self.assertEqual(calls[-1], ["gh", "api", "user"])
        for stdout, code in (("", 1), ("[]", 0), ('{"login": "alice"}', 0), ("not json", 0)):
            with unittest.mock.patch.object(connector, "run", answer(stdout, code)), \
                    self.assertRaises(connector.SyncError):
                GH_ACCOUNT(self.config(self.head))

    # the title is wording (R7): the kind of change is read from the change, so nothing judges by it

    def test_the_title_is_wording_and_the_commit_says_the_same(self) -> None:
        self.send()
        title = self.hub.nodes[1]["title"]
        self.assertEqual(title, "Update attributes from 3DCityDB: " + title.rsplit(": ", 1)[1])
        branch = self.git("branch", "--list", "citydb/*").strip()
        self.assertEqual(self.git("log", "-1", "--format=%s", branch), title)   # the commit says the same


if __name__ == "__main__":
    unittest.main()
