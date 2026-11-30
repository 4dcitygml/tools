# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""D-4a4: a bulk manifest's material name and archive member paths stay inside the materials
folder, and every manifest is checked against the schema before anything is fetched. Before the
fix, a data-only PR could name a material `../x` and write a file of its choosing outside the
folder (over the tools checkout's scripts, say) from its own commits."""
from __future__ import annotations

import hashlib
import json
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import fetch_materials, provenance_manifest


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()


class FetchStaysInsideTheFolder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.repo, self.out = root / "city", root / "materials"
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        git(self.repo, "config", "user.email", "t@example.com")
        git(self.repo, "config", "user.name", "t")
        self.payload = b"print('forged analysis')\n"
        (self.repo / "data.gml").write_bytes(self.payload)
        git(self.repo, "add", "data.gml")
        git(self.repo, "commit", "-qm", "one")
        self.sha = git(self.repo, "rev-parse", "HEAD")

    def tearDown(self):
        self.tmp.cleanup()

    def material(self, name: str) -> dict:
        return {"name": name, "uri": f"git:{self.sha}:data.gml", "sha256": hashlib.sha256(self.payload).hexdigest(),
                "bytes": len(self.payload)}

    def test_a_name_that_leaves_the_folder_is_refused(self):
        escape = Path(self.tmp.name) / "escaped.py"
        for name in ("../escaped.py", "sub/../../escaped.py", str(escape), ".."):
            with self.subTest(name=name), self.assertRaises(SystemExit):
                fetch_materials.fetch_material(self.material(name), self.out, self.repo)
        self.assertFalse(escape.exists())
        self.assertEqual(fetch_materials.fetch_material(self.material("data.gml"), self.out, self.repo),
                         (self.out / "data.gml").resolve())

    def test_the_schema_refuses_such_names_and_member_paths(self):
        schema = provenance_manifest.load_schema()
        material = schema["properties"]["materials"]["items"]["properties"]
        for bad in ("../x.zip", "a/b.zip", "a\\b.zip", ".."):
            self.assertTrue(provenance_manifest.validate(bad, material["name"]), bad)
        self.assertEqual(provenance_manifest.validate("13100_tokyo23-ku_2020_citygml_4_2_op.zip", material["name"]), [])
        member = material["members"]["items"]["properties"]["path"]
        for bad in ("../x.gml", "a/../../x.gml", "/etc/x", "a\\b.gml", "C:x.gml"):
            self.assertTrue(provenance_manifest.validate(bad, member), bad)
        self.assertEqual(provenance_manifest.validate("13100_tokyo23-ku_2020_citygml_4_2_op/udx/bldg/a_op.gml", member), [])

    def test_every_manifest_is_checked_before_anything_is_fetched(self):
        # before: only semantic-correction validated first; fetch_materials took any JSON
        manifest = Path(self.tmp.name) / "m.json"
        manifest.write_text(json.dumps({"materials": [self.material("../escaped.py")]}), encoding="utf-8")
        with self.assertRaises(SystemExit) as refused:
            fetch_materials.main(["--manifest", str(manifest), "--outdir", str(self.out), "--repo", str(self.repo)])
        self.assertIn("schema", str(refused.exception))
        self.assertFalse((Path(self.tmp.name) / "escaped.py").exists())
        self.assertFalse(self.out.exists() and any(self.out.iterdir()))


class WhatAManifestMayNameAsAUri(unittest.TestCase):
    """F1 (#115): a manifest's `uri` is a stranger's text. It was split and handed to git as an
    option (`git show --output=...` wrote a file of the stranger's choosing), `file:` read any
    file of the runner and any URL was fetched."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name) / "materials"
        self.digest = hashlib.sha256(b"x").hexdigest()

    def tearDown(self):
        self.tmp.cleanup()

    def refused(self, uri):
        with self.assertRaises(SystemExit) as why:
            fetch_materials.fetch_material({"name": "a", "uri": uri, "sha256": self.digest, "bytes": 1}, self.out, Path(self.tmp.name))
        return str(why.exception)

    def test_a_git_uri_is_a_full_commit_id_and_a_plain_relative_path(self):
        target = Path(self.tmp.name) / "written-by-git"
        for uri in (f"git:--output={target}:y", "git:HEAD:data.gml", f"git:{'a' * 40}:../x", f"git:{'a' * 40}:/etc/passwd",
                    f"git:{'a' * 40}:", f"git:{'a' * 40}:a/./b", "git:abc:x"):
            with self.subTest(uri=uri):
                self.assertIn("git:", self.refused(uri))
        self.assertFalse(target.exists())

    def test_nothing_taken_from_a_manifest_reaches_git_as_an_option(self):
        seen = []
        with mock.patch.object(fetch_materials.repo_git, "git", side_effect=lambda *a, **k: seen.append(a) or b"x"):
            fetch_materials.fetch_material({"name": "a", "uri": f"git:{'a' * 40}:data.gml", "sha256": self.digest, "bytes": 1},
                                           self.out, Path(self.tmp.name))
        self.assertEqual(seen[0][1:3], ("show", "--end-of-options"))

    def test_the_analysis_reads_no_local_file(self):
        local = Path(self.tmp.name) / "local.gml"
        local.write_bytes(b"x")
        uri = local.as_uri()
        self.assertIn("file:", self.refused(uri))
        # an operator's own run may name its local files; the pull request analysis never says so
        self.assertEqual(fetch_materials.fetch_material({"name": "a", "uri": uri, "sha256": self.digest, "bytes": 1}, self.out,
                                                        allow_local=True).resolve(), local.resolve())

    def test_only_https_to_a_public_host_is_fetched(self):
        for uri in ("http://example.com/a.zip", "https://127.0.0.1/a.zip", "https://localhost/a.zip", "https://169.254.169.254/a",
                    "https://[::1]/a", "https://10.0.0.5/a", "ftp://example.com/a", "https:///a"):
            with self.subTest(uri=uri):
                self.assertTrue(self.refused(uri))

    def test_a_download_larger_than_the_declared_size_is_refused(self):
        class Reply:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self, n=-1): return b"x" * (n if n >= 0 else 10)
        # the host check still runs, against a resolver that answers this one name with a public address
        lookup = fetch_materials.socket.getaddrinfo
        def resolve(host, *args, **kwargs):
            if host == "example.com":
                return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
            return lookup(host, *args, **kwargs)
        with mock.patch.object(fetch_materials.socket, "getaddrinfo", side_effect=resolve) as resolver, \
                mock.patch.object(fetch_materials, "_open", return_value=Reply()):
            self.assertIn("size", self.refused("https://example.com/a.bin"))
        self.assertIn("example.com", [c.args[0] for c in resolver.call_args_list])


if __name__ == "__main__":
    unittest.main()
