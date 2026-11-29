# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""What the editors send, recorded (v1.5.0 safety net for the client batch).

Both editors create a proposal the same way in outline (fresh base, branch, commit with the
Building trailer, then the kit's send: an issue with the proposal's title and text that carries
the commit). v1.5.0 merged the two pipelines into one; this test pins what each sends so that a
change of it is decided on purpose, never a side effect. The texture editor's image baking is
stubbed: only the proposal it builds is compared.

Refresh the recording deliberately with UPDATE_SNAPSHOT=1.
"""
from __future__ import annotations

import json
import os
import re
import unittest
from pathlib import Path
from unittest.mock import patch

from tests import test_editor_push_paths as pp
from interfaces import handover_issue as fmt
from tests.support import REPO_ROOT, TOKYO, load_app, ready_to_send

GOLDEN = REPO_ROOT / "tests" / "fixtures" / "editor_pr_snapshot.json"
git = pp.git


def normalized(text: str) -> str:
    """Timestamps in branch names and trailers vary per run."""
    return re.sub(r"\d{8}-\d{6}", "<time>", text)


class TestEditorPrSnapshot(pp._PushFixture):
    def setUp(self):   # as TestPushWithAccount, without inheriting its tests
        super().setUp()
        ready_to_send(self.repo)

    def tearDown(self):
        super().tearDown()

    def capture(self, send) -> dict:
        result = send()
        branch, issue = result["branch"], self.hub.nodes[result["receipt"]]
        return {
            "resultKeys": sorted(result),
            "branch": normalized(branch),
            "commitMessage": normalized(git(self.clone, "log", "-1", "--format=%B", branch)),
            "changedFiles": git(self.clone, "diff", "--name-only", f"{branch}~1", branch).splitlines(),
            "issue": {"title": issue["title"], "text": fmt.human_part(issue["versions"][0][1]),
                      "about": fmt.parse([issue["versions"][1][1]])["meta"]["about"]},
        }

    def send_attribute(self) -> dict:
        return self.capture(lambda: self.repo.create_pr(self.payload))

    def send_texture(self) -> dict:
        tex = load_app("tex_pr_snapshot", "tools/tex_editor/app.py")
        repo = tex.TexRepo(self.clone)
        ready_to_send(repo)
        gml = self.clone / "city/udx/bldg/53394611_bldg_6697_op.gml"
        image = "53394611_bldg_6697_appearance/tex_snapshot.jpg"

        def apply_textures(self, code, gid, images):   # the baking itself is not under test
            gml.write_text(pp.in_building(gml.read_text(encoding="utf-8"), "<!-- textured -->"), encoding="utf-8")
            target = self.bldg_dir / image
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"\xff\xd8\xff\xd9")
            return {"added": [image], "replaced": [{"orig": "(none)", "new": image}], "new": True}
        head = git(self.clone, "rev-parse", "HEAD")
        with patch.object(tex.TexRepo, "_fresh_pr_base", lambda self, rel: head), \
                patch.object(tex.TexRepo, "apply_textures", apply_textures):
            return self.capture(lambda: repo.create_pr({
                "tile": "53394611", "gid": "gml-bldg-1", "images": [], "faceCount": 1,
                "consentCC0": True, "reason": "Photographed from the street on 2026-09-01."}))

    def test_what_the_editors_send_is_unchanged(self):
        got = {"attribute": self.send_attribute()}
        git(self.clone, "checkout", "-q", "main")
        got["texture"] = self.send_texture()
        if os.environ.get("UPDATE_SNAPSHOT") == "1":
            GOLDEN.write_text(json.dumps(got, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        self.assertEqual(got, json.loads(GOLDEN.read_text(encoding="utf-8")))

    def test_both_editors_write_the_rights_text_trailer_and_no_footer(self):
        from scripts import building_identity as bi
        self.assertEqual(fmt.RIGHTS_TRAILER, bi.rights_text_trailer("x").partition(":")[0])    # the kit reads the key its owner writes
        sent = self.send_attribute()
        git(self.clone, "checkout", "-q", "main")
        for editor, got in (("attribute", sent), ("texture", self.send_texture())):
            with self.subTest(editor=editor):
                self.assertEqual(bi.trailers(got["commitMessage"])["Rights-Text"], ["2026-11-29"])   # the version the fixture city's policy names
        self.assertNotIn("Data Contribution Policy", sent["issue"]["text"])


    def test_a_send_commits_only_its_own_files(self):
        # D18/S10: the attribute editor committed without a pathspec, so a file another editor had
        # staged in the same clone went into the proposal; the shared send is path-limited
        other = self.clone / "README-draft.md"
        other.write_text("staged by someone else\n", encoding="utf-8")
        git(self.clone, "add", "README-draft.md")
        got = self.send_attribute()
        self.assertEqual(got["changedFiles"], ["city/udx/bldg/53394611_bldg_6697_op.gml"])
        self.assertIn("README-draft.md", git(self.clone, "diff", "--cached", "--name-only"))   # left as it was


    def test_no_send_without_the_clones_own_author(self):
        # git would take the computer's global name and e-mail into a public commit
        git(self.clone, "config", "--local", "--unset", "user.email")
        head = git(self.clone, "rev-parse", "HEAD")
        with self.assertRaisesRegex(RuntimeError, "choose the GitHub account"):
            self.send_attribute()
        self.assertEqual(git(self.clone, "rev-parse", "HEAD"), head)
        self.assertEqual(git(self.clone, "status", "--porcelain", "--untracked-files=no"), "")


if __name__ == "__main__":
    unittest.main()
