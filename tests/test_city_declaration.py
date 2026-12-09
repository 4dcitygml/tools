# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The city declaration (4dcitygml.json): one schema, one reader (scripts/city_declaration.py),
and no other module opening the file (v2.0.0 phase 1, F1)."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scripts import city_declaration as cd
from scripts.building_identity import rule_from_config
from scripts.provenance_manifest import validate
from tests.repos import GitRepo, temp_repo

REPO_ROOT = Path(__file__).resolve().parent.parent
SCHEMA = json.loads(cd.SCHEMA.read_text(encoding="utf-8"))

SAMPLE = {"id": "sample-station", "name": {"en": "Sample Station demo", "de": "Demo Beispiel"}, "repo": "o/sample",
         "country": "JP", "lang": "ja", "dialect": "plateau", "crs": "EPSG:6697",
         "building_id": {"type": "uro:buildingID"}, "data_dirs": ["13101_chiyoda-ku_pref_2023_citygml_1_op"],
         "map": {"tiles": "gsi", "center": [35.6812, 139.7671], "zoom": 16}, "logo": "logo.png",
         "attribution": "PLATEAU", "license": "CC-BY-4.0", "tools": "a" * 40, "min_hub": "hub-v1.5.0",
         "proposal_reviewers": 2}


class TestReader(unittest.TestCase):
    def test_working_tree_and_revision(self):
        made = temp_repo(self)
        repo = made.root
        first = made.commit("one", {cd.FILE: {"repo": "o/r", "lang": "de"}})
        (repo / cd.FILE).write_text(json.dumps({"repo": "o/r", "lang": "ja-JP"}), encoding="utf-8")
        self.assertEqual(cd.read(repo).language, "ja")              # the working tree
        self.assertEqual(cd.read(repo, first).language, "de")       # as committed at a revision
        self.assertEqual(cd.read(repo, "0" * 40).raw, {})           # an unknown revision reads as empty

    def test_missing_broken_or_not_an_object_reads_as_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            self.assertEqual(cd.read(repo).raw, {})
            for text in ("{not json", "[1, 2]", '"a string"'):
                (repo / cd.FILE).write_text(text, encoding="utf-8")
                self.assertEqual(cd.read(repo).raw, {}, text)

    def test_a_city_has_moved_to_v3_when_its_min_hub_names_v3_or_later(self):
        # B1 (#99): the series is the major version of min_hub, read by the release tag grammar
        for min_hub, tag, moved in (("hub-v3.0.0", "hub-v3.0.0", True), ("hub-v3.0.0-rc.2", "hub-v3.0.0-rc.2", True),
                                    ("hub-v3.0.0-rc.1", "hub-v3.0.0-rc.1", True), ("hub-v12.0.1", "hub-v12.0.1", True),
                                    ("hub-v2.0.0", "hub-v2.0.0", False), ("hub-v2.0.0-rc.2", "hub-v2.0.0-rc.2", False),
                                    ("hub-v1.5.0", "hub-v1.5.0", False), (" hub-v3.0.0 ", "hub-v3.0.0", True),
                                    ("tools-v3.0.0", None, False), ("3.0.0", None, False), (3, None, False),
                                    (None, None, False)):
            with self.subTest(min_hub=min_hub):
                declared = cd.Declaration({"repo": "o/r", **({} if min_hub is None else {"min_hub": min_hub})})
                self.assertEqual((declared.min_hub, declared.takes_issues), (tag, moved))

    def test_the_operator_is_read_per_language_as_the_name(self):
        # the organisation that runs the city's repository: the screen's language, else English, else the first
        declared = cd.Declaration({"repo": "o/r", "operator": {"en": "Example Survey Office", "de": "Beispielamt"}})
        self.assertEqual(declared.operator("de"), "Beispielamt")
        self.assertEqual(declared.operator("ja"), "Example Survey Office")
        self.assertEqual(cd.Declaration({"operator": {"de": "Beispielamt"}}).operator("en"), "Beispielamt")
        self.assertEqual(cd.Declaration({"operator": "Example Survey Office"}).operator("en"), "Example Survey Office")
        # absent, empty, of another shape, or with markup: no operator (the screens say the city's staff)
        for value in (None, {}, {"en": ""}, {"en": "  "}, ["Example"], 3, {"en": 3},
                      {"en": "<b>Example</b>"}, {"en": "Example {staff}"}):
            with self.subTest(value=value):
                self.assertIsNone(cd.Declaration({"repo": "o/r", **({} if value is None else {"operator": value})}).operator("en"))
        self.assertIsNone(cd.parse(b"not json").operator("en"))

    def test_how_many_people_look_is_read_strictly(self):
        # v3: the intake asks so many of the city's people for their OK; absent: the intake's default.
        # A value that is no number of people is not read as absent (that could ask fewer than meant)
        for value in (1, 2, 7):
            self.assertEqual(cd.Declaration({"proposal_reviewers": value}).proposal_reviewers, value)
        self.assertIsNone(cd.Declaration({"repo": "o/r"}).proposal_reviewers)
        self.assertIsNone(cd.Declaration({"proposal_reviewers": None}).proposal_reviewers)
        self.assertIsNone(cd.parse(b"not json").proposal_reviewers)
        for wrong in (0, -1, "2", True, 1.5, [2]):
            with self.subTest(wrong=wrong), self.assertRaisesRegex(
                    ValueError, r"^gives 'proposal_reviewers' as .*, which is not a number of people \(1 or more\)$"):
                cd.Declaration({"proposal_reviewers": wrong}).proposal_reviewers

    def test_the_accessors_are_tolerant(self):
        empty = cd.Declaration()
        self.assertEqual((empty.repo, empty.data_dirs, empty.language, empty.dialect, empty.crs, empty.logo),
                         ("", [], "en", None, None, None))
        odd = cd.Declaration({"data_dirs": ["/lod2_citygml/", "", 3, "x"], "lang": 5, "logo": 1, "dialect": 3})
        self.assertEqual(odd.data_dirs, ["lod2_citygml", "x"])
        self.assertEqual(cd.Declaration({"data_dirs": "lod2_citygml"}).data_dirs, [])   # not a list
        self.assertEqual((odd.language, odd.logo, odd.dialect), ("en", None, None))

    def test_the_pack_brings_defaults_the_city_may_override(self):
        # X1 Q2/Q3: building_id and crs from the dialect pack when the city declares none
        plateau = cd.Declaration({"repo": "o/r", "dialect": "plateau"})
        self.assertEqual((plateau.crs, rule_from_config(plateau.resolved).type), ("EPSG:6697", "uro:buildingID"))
        own = cd.Declaration({"dialect": "plateau", "crs": "EPSG:6668", "building_id": {"type": "gml:id"}})
        self.assertEqual((own.crs, rule_from_config(own.resolved).type), ("EPSG:6668", "gml:id"))
        plain = cd.Declaration({"repo": "o/r"})
        self.assertEqual((plain.crs, rule_from_config(plain.resolved).type), (None, "gml:id"))
        # the pack interface (dialects/): the reader asks dialect(name) once; no name, an unknown one or
        # one that is no module name is plain CityGML, which has no answers
        import dialects
        self.assertIs(plain.pack, dialects.PLAIN)
        for name in (None, "", "alkis", "../x", "Plateau", 3):
            self.assertIs(dialects.dialect(name), dialects.PLAIN, name)
        self.assertEqual((plateau.pack.name, bool(plateau.pack.bulk_kinds), sorted(plateau.pack.kinds)),
                         ("plateau", True, ["schema-update", "scope-extract"]))
        self.assertEqual(plateau.pack.municipality(b"<uro:city>13101</uro:city>"), "13101")
        self.assertIsNone(plain.pack.municipality)
        for value, lang in (("ja", "ja"), ("ja-JP", "ja"), ("DE", "de"), (None, "en"), ("", "en")):
            self.assertEqual(cd.language(value), lang, value)

    def test_the_rule_comes_from_the_declaration(self):
        declaration = cd.Declaration({"building_id": {"type": "gen:BIN", "invalid_values": ["1000000"]}})
        rule = rule_from_config(declaration.raw)
        self.assertEqual((rule.type, rule.invalid_values), ("gen:BIN", frozenset({"1000000"})))

    def test_command_line(self):
        # ci/city_checkouts.sh pipes a declaration in and reads the data folders, one per line
        script = REPO_ROOT / "scripts" / "city_declaration.py"

        def run(stdin):
            return subprocess.run([sys.executable, str(script)], input=stdin, capture_output=True).stdout
        self.assertEqual(run(json.dumps({"data_dirs": ["a/", "b"]}).encode()).decode().split(), ["a", "b"])
        self.assertEqual(run(b""), b"")                                    # nothing declared, no line
        self.assertEqual(run(b"not json"), b"")

    def test_city_checkouts_stops_when_the_reader_fails(self):
        # ci/city_checkouts.sh read the data folders in a command substitution that ended with `echo`: a failing
        # city_declaration.py went unnoticed. A local repository stands in for github.com (git's url.insteadOf).
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        city = GitRepo(tmp / "gh" / "o" / "r.git", city={"data_dirs": ["data"]}, files={"data/x.gml": "x", "README.md": "r"})
        refs = tmp / "refs.json"
        refs.write_text(json.dumps({"repositories": {"r": {"repository": "o/r", "ref": city.head()}}}), encoding="utf-8")
        (tmp / "tools" / "ci").mkdir(parents=True)
        (tmp / "tools" / "scripts").mkdir()
        script = tmp / "tools" / "ci" / "city_checkouts.sh"
        script.write_bytes((REPO_ROOT / "ci" / "city_checkouts.sh").read_bytes())
        env = {k: v for k, v in os.environ.items() if k != "CITY_READ_TOKEN" and not k.startswith("GIT_")}
        env.update(HOME=str(tmp), GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_COUNT="1",
                   GIT_CONFIG_KEY_0=f"url.{tmp / 'gh'}/.insteadOf", GIT_CONFIG_VALUE_0="https://github.com/")
        for reader, ok in (("print('data')", True), ("import sys; sys.exit('the reader failed')", False)):
            with self.subTest(ok=ok):
                (tmp / "tools" / "scripts" / "city_declaration.py").write_text(reader, encoding="utf-8")
                dest = tmp / ("ok" if ok else "failed")
                dest.mkdir()
                r = subprocess.run(["bash", str(script), str(refs), str(dest)], capture_output=True, text=True, env=env)
                if ok:
                    self.assertEqual(r.returncode, 0, r.stderr)
                    self.assertTrue((dest / "r" / "README.md").is_file())
                    self.assertFalse((dest / "r" / "data").exists(), "the declared data folder is left out")
                else:
                    self.assertNotEqual(r.returncode, 0, "a failing city_declaration.py must stop the checkouts")
                    self.assertIn("the reader failed", r.stderr)
                    self.assertNotIn("tracked files", r.stdout)


class TestSchema(unittest.TestCase):
    def errors(self, data):
        return validate(data, SCHEMA)

    def test_a_full_declaration_conforms(self):
        self.assertEqual(self.errors(SAMPLE), [])
        self.assertEqual(self.errors({"repo": "o/r"}), [])                           # repo is the one required key

    def test_the_operator_is_text_per_language_without_markup(self):
        self.assertEqual(self.errors({"repo": "o/r", "operator": {"en": "Example Survey Office", "de": "Beispielamt"}}), [])
        for wrong in ("Example Survey Office", {"en": 3}, {"en": "<i>Example</i>"}, {"en": "{operator}"}, {"en": ""}):
            with self.subTest(wrong=wrong):
                self.assertNotEqual(self.errors({"repo": "o/r", "operator": wrong}), [])

    def test_min_hub_is_the_hub_release_tag_grammar(self):
        # the schema carries the pattern text; scripts/release_tags.py is the grammar: they agree
        from scripts import release_tags
        pattern = SCHEMA["properties"]["min_hub"]["pattern"]
        for tag in ("hub-v2.0.0", "hub-v2.0.0-beta.3", "hub-v2.0.0-rc.1", "hub-v10.20.30", "hub-v2.0", "hub-2.0.0",
                    "tools-v2.0.0", "hub-v2.0.0-", "hub-v2.0.0-a_b", "v2.0.0", "hub-v2.0.0 "):
            hub = (release_tags.parse(tag) or ("",))[0] == "hub"
            self.assertEqual(self.errors({"repo": "o/r", "min_hub": tag}) == [], hub, tag)
        self.assertIn("(-[A-Za-z0-9.-]+)?", pattern)

    def test_the_declarations_of_the_city_checkouts_conform(self):
        # the lab cities declared a min_hub the schema refused and nothing noticed; CI checks the cities out
        from tests import city_checkouts
        refs = json.loads((REPO_ROOT / "ci" / "city-refs.json").read_text(encoding="utf-8"))["repositories"]
        found = 0
        for folder in refs:
            path = REPO_ROOT.parent / folder / "4dcitygml.json"
            if not path.is_file():
                if folder != "city-template":      # the template ships the declaration only as .example
                    city_checkouts.missing(f"{folder}/4dcitygml.json is not checked out next to the tools")
                continue
            found += 1
            self.assertEqual(self.errors(json.loads(path.read_text(encoding="utf-8"))), [], folder)
        if not found:
            city_checkouts.missing("no city checkout next to the tools")

    def test_what_the_schema_refuses(self):
        for change, needle in (
                ({"repo": None}, "string expected"), ({"units": "m"}, "unexpected property units"),
                ({"building_id": {"type": "uro:buildingID", "official": "ALKIS"}}, "unexpected property official"),
                ({"building_id": {"type": "my:id"}}, "does not match"), ({"dialect": "alkis"}, "not in"), ({"edition": "iur-3.0"}, "unexpected property edition"),
                ({"crs": "6697"}, "does not match"), ({"data_dirs": ["../x"]}, "does not match"),
                ({"data_dirs": []}, "at least 1"), ({"map": {"center": [1.0, 2.0, 3.0]}}, "at most 2"),
                ({"map": {"zoom": 30}}, "above maximum"), ({"tools": "tools-v2.0.0"}, "does not match"),
                ({"min_hub": "2.0.0"}, "does not match"), ({"logo": "logo.svg"}, "does not match"),
                ({"oauthClientId": ""}, "unexpected property oauthClientId"),
                ({"proposal_reviewers": 0}, "below minimum 1"), ({"proposal_reviewers": "2"}, "integer expected"),
                ({"proposal_reviewers": True}, "integer expected"), ({"proposal_reviewers": 1.5}, "integer expected")):
            with self.subTest(change=change):
                self.assertTrue(any(needle in e for e in self.errors({**SAMPLE, **change})), self.errors({**SAMPLE, **change}))
        missing = dict(SAMPLE)
        del missing["repo"]
        self.assertIn("$: missing required repo", self.errors(missing))

    def test_the_logo_types_are_the_theme_loaders(self):
        loader = (REPO_ROOT / "tools" / "themes" / "theme_loader.py").read_text(encoding="utf-8")
        allowed = set(re.findall(r'"\.(\w+)": "image/', loader))
        pattern = SCHEMA["properties"]["logo"]["pattern"]
        self.assertEqual(set(re.search(r"\\\.\(([\w|]+)\)\$", pattern).group(1).split("|")), allowed)


class TestOneReader(unittest.TestCase):
    def test_no_other_module_opens_the_declaration(self):
        # F1: every tool asks scripts/city_declaration.py; the shell that has no Python reader of its
        # own pipes the bytes into it (ci/city_checkouts.sh)
        opening = re.compile(r'/ *"4dcitygml\.json"|:4dcitygml\.json|4dcitygml\.json"\)\.(read|is_file|exists)'
                             r'|open\([^)]*4dcitygml')
        offenders = []
        for path in [*(REPO_ROOT / "scripts").glob("*.py"), *(REPO_ROOT / "tools").rglob("*.py"), *(REPO_ROOT / "kit").rglob("*.py"),
                     *(REPO_ROOT / "ci").glob("*.sh")]:
            if path.name == "city_declaration.py":
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if opening.search(line):
                    offenders.append(f"{path.relative_to(REPO_ROOT)}:{number}")
        # ci/city_checkouts.sh pipes the bytes in. The two kit files are a finding of this guard, not a
        # rule: the kit reads the declaration's data folders itself (kit/issue_stage/issue_receiving.py,
        # which the receiving's real-git tests repeat) instead of asking scripts/city_declaration.py;
        # the list shrinks when the kit gets its reader handed in like the reviewers.
        self.assertEqual(sorted({o.split(":")[0] for o in offenders}),
                         ["ci/city_checkouts.sh", "kit/issue_stage/issue_receiving.py"])
        checkouts = (REPO_ROOT / "ci" / "city_checkouts.sh").read_text(encoding="utf-8")
        self.assertIn('python3 "$TOOLS/scripts/city_declaration.py"', checkouts)

    def test_the_hub_bundle_ships_the_reader(self):
        bundle = (REPO_ROOT / "scripts" / "build_bundle.py").read_text(encoding="utf-8")
        self.assertEqual(bundle.count('"city_declaration.py"'), 1)   # in manifest(); required() derives from it (V8)
        workflow = (REPO_ROOT / ".github" / "workflows" / "release-hub.yml").read_text(encoding="utf-8")
        self.assertEqual(workflow.count("scripts/city_declaration.py"), workflow.count("scripts/citygml_faces.py"))



class TestTiles(unittest.TestCase):
    """The tiles of a buildings folder (runtime.tile_files): the pack's tile names and frames.
    The editors and the hub shared the rule as two copies, and the PLATEAU names were in both (V7)."""

    def test_the_packs_names_and_frames(self):
        import dialects
        from tests.support import runtime
        plateau = dialects.dialect("plateau")
        with tempfile.TemporaryDirectory() as d:
            for name in ("53394611_bldg_6697_op.gml", "690_5335_1.gml"):
                (Path(d) / name).write_text("<x/>", encoding="utf-8")
            self.assertEqual(list(runtime.tile_files(d, plateau)), ["53394611"])   # its names only, once it has some
            self.assertEqual(sorted(runtime.tile_files(d, dialects.PLAIN)), ["53394611_bldg_6697_op", "690_5335_1"])
            (Path(d) / "53394611_bldg_6697_op.gml").unlink()
            self.assertEqual(list(runtime.tile_files(d, plateau)), ["690_5335_1"])   # a folder without them: every file
        south, west, north, east = plateau.tile_frame("53394611")
        self.assertAlmostEqual(south, 35.675, places=3)
        self.assertAlmostEqual(west, 139.7625, places=4)
        self.assertIsNone(dialects.PLAIN.tile_frame)

if __name__ == "__main__":
    unittest.main()
