# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""One owner of how a change is judged (scripts/judge_change.py, #106): the analysis of a pull
request (ci/pr_analysis_main.sh) and a proposal before it is sent get the same rows. The run on
an issue is the gate and judges every row (#115); a person's computer judges the light ones."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import gate_result, judge_change
from tests.machine import require
from tests.repos import git
from tests.support import REPO_ROOT, accounts, clone_author

GML = ('<?xml version="1.0" encoding="UTF-8"?>\n<core:CityModel xmlns:core="http://www.opengis.net/citygml/2.0" '
       'xmlns:bldg="http://www.opengis.net/citygml/building/2.0" xmlns:gml="http://www.opengis.net/gml" '
       'xmlns:app="http://www.opengis.net/citygml/appearance/2.0">\n'
       '<core:cityObjectMember><bldg:Building gml:id="b1"><bldg:storeysAboveGround>{n}</bldg:storeysAboveGround>'
       '</bldg:Building></core:cityObjectMember>\n'
       '<core:cityObjectMember><bldg:Building gml:id="b2"><bldg:storeysAboveGround>{m}</bldg:storeysAboveGround>'
       '</bldg:Building></core:cityObjectMember>\n</core:CityModel>\n')
SHAPE = ('<bldg:lod2Solid><gml:Solid><gml:exterior><gml:CompositeSurface><gml:surfaceMember><gml:Polygon gml:id="p1"><gml:exterior>'
         '<gml:LinearRing><gml:posList>0 0 {z} 1 0 {z} 1 1 {z} 0 0 {z}</gml:posList></gml:LinearRing></gml:exterior></gml:Polygon>'
         '</gml:surfaceMember></gml:CompositeSurface></gml:exterior></gml:Solid></bldg:lod2Solid>')
# a second tile of the city, which refers to an image by its imageURI as the tiles of one folder of images do
TEXTURED = ('<?xml version="1.0" encoding="UTF-8"?>\n<core:CityModel xmlns:core="http://www.opengis.net/citygml/2.0" '
            'xmlns:app="http://www.opengis.net/citygml/appearance/2.0">\n<app:appearanceMember><app:Appearance><app:surfaceDataMember>'
            '<app:ParameterizedTexture><app:imageURI>{image}</app:imageURI></app:ParameterizedTexture></app:surfaceDataMember>'
            '</app:Appearance></app:appearanceMember>\n</core:CityModel>\n')
REASON = "## Reason and supporting evidence <!--sec:reason-->\n\nCounted the storeys on site.\n"
TITLE = "Update building info: Storeys"


class _City(unittest.TestCase):
    """A city repository with one tile of two buildings and an image; each case is one commit on its base."""
    DECLARATION = '{"data_dirs": ["data"], "lang": "en"}'

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.city = Path(self.temp.name) / "city"
        (self.city / "data" / "tile_appearance").mkdir(parents=True)
        (self.city / "4dcitygml.json").write_text(self.DECLARATION, encoding="utf-8")
        (self.city / "data" / "tile.gml").write_text(GML.format(n=2, m=5), encoding="utf-8")
        (self.city / "data" / "tile_appearance" / "a.jpg").write_bytes(b"\xff\xd8\xff" + b"0" * 64)
        self.git("init", "-q", "-b", "main")
        self.assertTrue(clone_author(self.city, "tester", 1))
        self.git("add", ".")
        self.git("commit", "-qm", "initial")
        self.base = self.git("rev-parse", "HEAD")

    def tearDown(self):
        self.temp.cleanup()

    def git(self, *args: str) -> str:
        return git(self.city, *args)

    def commit(self, files: dict, message: str) -> str:
        self.git("checkout", "-q", "--detach", self.base)
        for rel, data in files.items():
            if data is None:                                  # the commit removes the file
                (self.city / rel).unlink()
            else:
                (self.city / rel).parent.mkdir(parents=True, exist_ok=True)
                (self.city / rel).write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
        self.git("add", "-A")
        self.git("commit", "-qm", message)
        return self.git("rev-parse", "HEAD")

    def analysis(self, head: str, title: str, body: str, toolchain: "dict | None" = None) -> dict:
        """The rows as the pull request's analysis records them (the driver, run as pr-analysis.yml runs it: with a
        toolchain, the topology step too when the driver's step output says that it runs), with "comments": the
        files it would post."""
        rt = Path(self.temp.name) / "rt"
        shutil.rmtree(rt, ignore_errors=True)
        rt.mkdir()
        event = rt / "payload.json"
        event.write_text(json.dumps({"pull_request": {"number": 1, "title": title, "body": body, "labels": [],
                                                      "head": {"ref": "intake/1-x", "sha": head}, "base": {"sha": self.base}}}),
                         encoding="utf-8")
        # the scripts start `python` (else `python3`) from PATH: here that is the interpreter running the tests, with its
        # packages, not whichever python this computer has first on PATH (whose packages may live under HOME)
        interpreter = Path(self.temp.name) / "interpreter"
        interpreter.mkdir(exist_ok=True)
        (interpreter / "python").write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n', encoding="utf-8")
        (interpreter / "python").chmod(0o755)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GITHUB_", "CITYGML_"))}
        env.update(TOOLS_DIR=str(REPO_ROOT), GITHUB_EVENT_PATH=str(event), RUNNER_TEMP=str(rt), GITHUB_OUTPUT=str(rt / "output"),
                   PATH=str(interpreter) + os.pathsep + os.environ.get("PATH", ""))
        done = subprocess.run(["bash", str(REPO_ROOT / "ci" / "pr_analysis_main.sh")], cwd=self.city, env=env,
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        if toolchain is not None and "run=true\n" in (rt / "output").read_text(encoding="utf-8"):
            step = subprocess.run(["bash", str(REPO_ROOT / "ci" / "topology_gate.sh")], cwd=self.city, capture_output=True, text=True,
                                  env={**env, **toolchain, "CITYGML_RUN": str(rt / "citygml"), "CITYGML_EVENT": str(rt / "citygml" / "event.json")})
            self.assertEqual(step.returncode, 0, step.stderr[-2000:])
        comments = sorted(p.name for p in (self.city / "out").glob("*.md"))
        shutil.rmtree(self.city / "out")
        return {**{row.key: (gate_result.read(rt / "citygml", row.key) or {}).get("status", "pending") for row in gate_result.ROWS},
                "comments": comments}


class TestTheAnalysisAndTheProposerJudgeAlike(_City):
    def cases(self):
        one = GML.format(n=3, m=5)
        yield "one building", self.commit({"data/tile.gml": one}, "Update attributes (Storeys): 2 → 3\n\nBuilding: b1"), TITLE, REASON
        yield "no reason", self.commit({"data/tile.gml": one}, "Update attributes (Storeys): 2 → 3\n\nBuilding: b1"), TITLE, "## Update\n"
        yield "a placeholder word as the reason", self.commit({"data/tile.gml": one}, "Update attributes (Storeys): 2 → 3\n\nBuilding: b1"), TITLE, \
            "## Reason <!--sec:reason-->\n\nTODO\n"                   # a reason of one word passes: only emptiness is judged
        yield "an old heading without the anchor", self.commit({"data/tile.gml": one}, "Update attributes (Storeys): 2 → 3\n\nBuilding: b1"), TITLE, \
            "## Summary of changes\n\nCounted the storeys on site.\n"   # not found: only the anchored section is read
        yield "free title", self.commit({"data/tile.gml": one}, "Storeys\n\nBuilding: b1"), "A small change", REASON
        yield "two buildings", self.commit({"data/tile.gml": GML.format(n=3, m=6)}, "Storeys of two\n\nBuilding: b1"), TITLE, REASON
        yield "malformed", self.commit({"data/tile.gml": one[:-20]}, "Update attributes (Storeys)\n\nBuilding: b1"), TITLE, REASON
        yield "image overwritten", self.commit({"data/tile_appearance/a.jpg": b"\xff\xd8\xff" + b"1" * 64},
                                               "Update textures: b1\n\nBuilding: b1"), "Update textures (1 faces): b1", REASON
        yield "not an image", self.commit({"data/tile_appearance/b.jpg": b"text"}, "Add textures: b1\n\nBuilding: b1"), \
            "Add textures (1 faces): b1", REASON
        yield "code", self.commit({"tools.py": "print(1)\n"}, "A script"), "A script", REASON

    def test_every_row_judged_from_the_commit_alone_is_the_same(self):
        require("jq")       # the driver needs it (the runner has it)
        # the format row: well-formedness before sending, XSD too on the pull request, so it is
        # compared where the file is not well-formed
        seen = set()
        for name, head, title, body in self.cases():
            with self.subTest(name):
                before = {r["key"]: r["status"] for r in judge_change.judge(self.city, self.base, head, title, body)}
                pr = self.analysis(head, title, body)
                keys = [k for k in judge_change.JUDGED if k != "schema" or name == "malformed"]
                self.assertEqual({k: before[k] for k in keys}, {k: pr[k] for k in keys})
                seen |= {(k, v) for k, v in before.items()}
        # the cases reach a finding in the rows a proposal is mostly stopped by
        for row in ("reason", "commit-scope", "file-scope", "schema", "texture"):
            self.assertTrue({("fail", row), ("error", row)} & {(v, k) for k, v in seen}, row)
        # thirteen rows in all, none about the change's kind: a data change under a free title is judged as under any other
        self.assertEqual(len(gate_result.ROWS), 13)
        self.assertNotIn("classification", {k for k, _ in seen})


# What stands in for the val3dity toolchain, which no test computer has: citygml-tools writes what it read of the
# buildings (id, storeys) in place of CityJSON, and val3dity finds a ring that crosses itself (104) in a building
# of thirteen storeys. Both are commands of their own, as the real ones.
STAND_INS = {"CITYGML_TOOLS": """import json, pathlib, re, sys
out = next(a for a in sys.argv if a.startswith("--output=")).split("=", 1)[1]
read = re.findall(r'id="(\\w+)".*?storeysAboveGround>(\\w+)<', pathlib.Path(sys.argv[-1]).read_text(encoding="utf-8"), re.S)
pathlib.Path(out, "subset.json").write_text(json.dumps(read))
""", "VAL3DITY_CMD": """import json, pathlib, sys
read = json.loads(pathlib.Path(sys.argv[1]).read_text())
pathlib.Path(sys.argv[sys.argv.index("--report") + 1]).write_text(json.dumps({"features": [
    {"id": name, "validity": storeys != "13", "errors": [{"code": 104}] * (storeys == "13")} for name, storeys in read]}))
"""}
MESSAGE = "Update attributes (Storeys)\n\nBuilding: b1"


class _CityWithAToolchain(_City):
    DECLARATION = '{"data_dirs": ["data"], "lang": "en", "crs": "EPSG:25832"}'      # metres already: nothing to project

    def setUp(self):
        require("pyproj")       # the topology check reads the CRS with it (requirements-ci.txt)
        super().setUp()
        self.toolchain = {}
        for name, code in STAND_INS.items():
            command = Path(self.temp.name) / name.lower()
            command.write_text(f"#!{sys.executable}\n{code}", encoding="utf-8")
            command.chmod(0o755)
            self.toolchain[name] = str(command)
        self.absent = {name: str(Path(self.temp.name) / "absent" / name.lower()) for name in STAND_INS}

    def both(self, head: str, title: str = TITLE, toolchain: "dict | None" = None) -> tuple:
        """The rows by key as a person's computer judges the commit, and as the run on its issue does."""
        here = judge_change.judge(self.city, self.base, head, title, REASON)
        run = judge_change.judge(self.city, self.base, head, title, REASON, toolchain=self.toolchain if toolchain is None else toolchain)
        return {r["key"]: r for r in here}, {r["key"]: r for r in run}


class TestTheRunOnTheIssueJudgesEveryRow(_CityWithAToolchain):
    def test_the_run_judges_every_row_and_a_persons_computer_the_light_ones(self):
        head = self.commit({"data/tile.gml": GML.format(n=3, m=5)}, MESSAGE)
        here, run = self.both(head)
        self.assertEqual(list(here), list(judge_change.JUDGED))
        self.assertEqual(list(run), [row.key for row in gate_result.ROWS])
        self.assertEqual(sorted(set(run) - set(here)), ["reproduction", "topology"])
        self.assertEqual({key: row["status"] for key, row in run.items() if key in here}, {key: row["status"] for key, row in here.items()})
        # topology ran (the building's first change in the city's history) and found nothing; no bulk, no reproduction
        self.assertEqual((run["topology"]["status"], run["topology"]["comment"], run["reproduction"]["status"]), ("pass", "", "na"))
        self.assertEqual(judge_change.blocking(list(run.values())), [])
        self.assertEqual(self.git("status", "--porcelain", "--ignored"), "")          # nothing is written into the tree

    def test_the_format_is_validated_against_the_schemas_in_the_run_only(self):
        # well-formed, and no CityGML: the number of storeys is a word
        head = self.commit({"data/tile.gml": GML.format(n="three", m=5)}, MESSAGE)
        here, run = self.both(head)
        self.assertEqual((here["schema"]["status"], here["schema"]["messages"]), ("pass", []))
        self.assertEqual(run["schema"]["status"], "fail")
        self.assertTrue(run["schema"]["messages"] and all(m.startswith("data/tile.gml: ") for m in run["schema"]["messages"]), run["schema"])
        self.assertIn(run["schema"], judge_change.blocking(list(run.values())))

    def test_a_format_check_that_cannot_run_is_no_pass(self):
        # the run without its package: the row is an error, which refuses, and says that the data is not the reason
        stub = Path(self.temp.name) / "no-package"
        stub.mkdir()
        (stub / "xmlschema.py").write_text('raise ImportError("No module named \'xmlschema\'")\n', encoding="utf-8")
        head = self.commit({"data/tile.gml": GML.format(n=3, m=5)}, MESSAGE)
        with mock.patch.dict(os.environ, {"PYTHONPATH": str(stub)}):
            here, run = self.both(head)
        self.assertEqual(here["schema"]["status"], "pass")                              # a person's computer needs no package
        self.assertEqual((run["schema"]["status"], run["schema"]["messages"]), ("error", [judge_change.COULD_NOT_RUN]))
        self.assertIn(run["schema"], judge_change.blocking(list(run.values())))

    def test_new_topology_errors_are_a_note_of_the_run(self):
        head = self.commit({"data/tile.gml": GML.format(n=13, m=5)}, MESSAGE)
        here, run = self.both(head)
        self.assertNotIn("topology", here)
        self.assertEqual((run["topology"]["status"], run["topology"]["severity"]), ("warn", "advisory"))
        self.assertIn("- `b1` (`data/tile.gml`, valid in base): 104 ring self-intersection", judge_change.findings(run["topology"]))
        self.assertIn(run["topology"], judge_change.noted(list(run.values())))
        self.assertNotIn(run["topology"], judge_change.blocking(list(run.values())))

    def test_whether_topology_runs_is_decided_as_on_the_pull_request(self):
        # scripts/topology_scope.py: a building the city's history names already is checked again only when its
        # geometry changes; thirteen storeys would be found if it ran
        self.base = self.commit({"data/tile.gml": GML.format(n=3, m=5)}, MESSAGE)
        head = self.commit({"data/tile.gml": GML.format(n=13, m=5)}, MESSAGE)
        self.assertEqual(self.both(head)[1]["topology"]["status"], "na")
        self.assertEqual(self.both(head, "Rebuild: building shape of b1")[1]["topology"]["status"], "na")   # a title decides nothing (R7)

    def test_topology_follows_the_change_not_the_title(self):
        # the kind is read from the change (R7, BC5): coordinates that change run topology under any title, a title that
        # says "geometry" over a change of storeys does not
        shaped = GML.replace("</bldg:storeysAboveGround>", "</bldg:storeysAboveGround>" + SHAPE, 1)
        self.base = self.commit({"data/tile.gml": shaped.format(n=3, m=5, z=0)}, MESSAGE)
        moved = self.commit({"data/tile.gml": shaped.format(n=3, m=5, z=2)}, MESSAGE)
        for title in ("Update building info: Storeys", "Rebuild: building shape of b1", "A small change"):
            with self.subTest(title):
                self.assertEqual(self.both(moved, title)[1]["topology"]["status"], "pass")
        counted = self.commit({"data/tile.gml": shaped.format(n=4, m=5, z=0)}, MESSAGE)
        self.assertEqual(self.both(counted, "Rebuild: building shape of b1")[1]["topology"]["status"], "na")

    def kinds(self, head: str, images=(), whole: bool = False, files=("data/tile.gml",)) -> set:
        with tempfile.TemporaryDirectory() as tmp:
            pr = {"pull_request": {"head": {"sha": head}, "base": {"sha": self.base}}}
            analysis = judge_change.Analysis(self.city, Path(tmp) / "run", Path(tmp) / "out", pr, echo=False)
            return analysis.kinds(list(files), list(images), whole)

    def test_the_kinds_of_a_change_are_read_from_it_as_a_set(self):
        shaped = GML.replace("</bldg:storeysAboveGround>", "</bldg:storeysAboveGround>" + SHAPE, 1)
        self.base = self.commit({"data/tile.gml": shaped.format(n=3, m=5, z=0)}, MESSAGE)
        member = '<core:cityObjectMember><bldg:Building gml:id="b3"><bldg:storeysAboveGround>1</bldg:storeysAboveGround></bldg:Building></core:cityObjectMember>\n'
        base_text = shaped.format(n=3, m=5, z=0)
        for name, text, expected in (
                ("storeys", shaped.format(n=4, m=5, z=0), {"attribute"}),
                ("coordinates", shaped.format(n=3, m=5, z=2), {"geometry"}),
                ("both", shaped.format(n=4, m=5, z=2), {"attribute", "geometry"}),
                ("a building added", base_text.replace("</core:CityModel>", member + "</core:CityModel>"), {"geometry"}),
                ("a building deleted", base_text.replace(base_text[base_text.index('<core:cityObjectMember><bldg:Building gml:id="b2"'):
                                                                  base_text.index("</core:CityModel>")], ""), {"geometry"}),
                ("formatting only", base_text.replace("</bldg:Building>", "</bldg:Building>\n  "), {"geometry"})):   # differs, no kind found: unsure, so geometry
            with self.subTest(name):
                self.assertEqual(self.kinds(self.commit({"data/tile.gml": text}, MESSAGE)), expected)
        head = self.commit({"data/tile.gml": shaped.format(n=4, m=5, z=2)}, MESSAGE)
        self.assertEqual(self.kinds(head, images=["data/tile_appearance/b.jpg"]), {"attribute", "geometry", "texture"})
        self.assertEqual(self.kinds(head, images=["data/tile_appearance/b.jpg"], whole=True), {"texture"})   # a whole-dataset change is not diffed
        self.assertEqual(self.kinds(self.commit({"data/tile.gml": "<not xml"}, MESSAGE)), {"geometry"})   # unreadable: unsure (the schema row says why)
        self.assertEqual(self.kinds(self.commit({"data/tile.gml": "<not xml"}, MESSAGE), whole=True), set())   # a whole-dataset change is not read
        self.assertEqual(self.kinds(head, files=[]), set())                      # no .gml and no image: another change

    def test_a_change_the_reading_cannot_name_is_geometry_and_a_file_that_fails_does_not_end_the_reading(self):
        # W5: srsName and gml:coordinates are read; a file that raises counts as geometry and the next one is still read
        shaped = GML.replace("</bldg:storeysAboveGround>", "</bldg:storeysAboveGround>" + SHAPE, 1).format(n=3, m=5, z=0)
        self.base = self.commit({"data/tile.gml": shaped, "data/tile2.gml": GML.format(n=3, m=5)}, MESSAGE)
        for name, text in (("srsName on a posList", shaped.replace("<gml:posList>", '<gml:posList srsName="EPSG:4326">')),
                           ("srsDimension", shaped.replace("<gml:posList>", '<gml:posList srsDimension="2">')),
                           ("an envelope's srsName", shaped.replace("<core:cityObjectMember>", '<gml:boundedBy><gml:Envelope srsName="EPSG:25832"/></gml:boundedBy><core:cityObjectMember>', 1))):
            with self.subTest(name):
                self.assertEqual(self.kinds(self.commit({"data/tile.gml": text}, MESSAGE)), {"geometry"})
        coordinates = shaped.replace("<gml:posList>0 0 0 1 0 0 1 1 0 0 0 0</gml:posList>", "<gml:coordinates>0,0,0 1,0,0 1,1,0 0,0,0</gml:coordinates>")
        self.base = self.commit({"data/tile.gml": coordinates}, MESSAGE)
        self.assertEqual(self.kinds(self.commit({"data/tile.gml": coordinates.replace("1,1,0", "1,1,5")}, MESSAGE)), {"geometry"})
        self.assertEqual(self.kinds(self.commit({"data/tile.gml": coordinates.replace("0,0,0 1,0,0", "0.0,0,0 1.0,0,0")}, MESSAGE)), {"geometry"})   # text as written: unsure
        # the first file cannot be read, the second changes a value: both are told
        head = self.commit({"data/tile.gml": "<not xml", "data/tile2.gml": GML.format(n=4, m=5)}, MESSAGE)
        self.assertEqual(self.kinds(head, files=["data/tile.gml", "data/tile2.gml"]), {"geometry", "attribute"})
        self.assertEqual(self.kinds(head, files=["data/tile2.gml"]), {"attribute"})

    def test_a_topology_check_that_cannot_run_is_no_pass(self):
        head = self.commit({"data/tile.gml": GML.format(n=3, m=5)}, MESSAGE)
        for name, toolchain in (("no command there", self.absent), ("only one of the two", {**self.toolchain, "VAL3DITY_CMD": self.absent["VAL3DITY_CMD"]})):
            with self.subTest(name):
                here, run = self.both(head, toolchain=toolchain)
                self.assertNotIn("topology", here)
                self.assertEqual((run["topology"]["status"], run["topology"]["messages"]), ("error", [judge_change.COULD_NOT_RUN]))
                self.assertIn(run["topology"], judge_change.blocking(list(run.values())))

    def test_a_topology_check_that_could_not_judge_a_building_is_no_pass_and_says_why(self):
        # val3dity runs and writes no report: the building was not judged, which the row's findings say
        silent = Path(self.temp.name) / "silent"
        silent.write_text(f"#!{sys.executable}\n", encoding="utf-8")
        silent.chmod(0o755)
        head = self.commit({"data/tile.gml": GML.format(n=3, m=5)}, MESSAGE)
        _here, run = self.both(head, toolchain={**self.toolchain, "VAL3DITY_CMD": str(silent)})
        self.assertEqual((run["topology"]["status"], judge_change.findings(run["topology"])),
                         ("error", ["The geometry check could not judge data/tile.gml (b1): val3dity wrote no report"]))
        self.assertIn(run["topology"], judge_change.blocking(list(run.values())))

    def test_a_bulk_change_is_not_reproduced_on_an_issue(self):
        # one rule for every place: no manifest named, no reproduction (above); a commit that names one is a bulk change,
        # which only a pull request the city opens reproduces
        head = self.commit({"data/tile.gml": GML.format(n=3, m=5)},
                           f"Update attributes (Storeys)\n\nBuilding: b1\nProvenance-Manifest: provenance/m.json@sha256:{'0' * 64}")
        here, run = self.both(head)
        self.assertNotIn("reproduction", here)
        self.assertEqual(run["reproduction"]["status"], "fail")
        self.assertEqual(run["reproduction"]["messages"], ["A bulk change with a provenance manifest is reproduced on a pull request "
                                                           "the city opens; it cannot be judged on an issue."])
        self.assertIn(run["reproduction"], judge_change.blocking(list(run.values())))


class TestACityThatNamesNoCrs(_CityWithAToolchain):
    """Neither the declaration nor the files name a CRS: the topology row cannot judge, and its findings say who puts that right."""
    DECLARATION = _City.DECLARATION

    def test_the_row_is_an_error_whose_findings_name_the_declaration(self):
        head = self.commit({"data/tile.gml": GML.format(n=3, m=5)}, MESSAGE)
        _here, run = self.both(head)
        self.assertEqual((run["topology"]["status"], judge_change.findings(run["topology"])),
                         ("error", ["The geometry check could not judge data/tile.gml (b1): no coordinate reference system is known: "
                                    "the city's declaration names none and the file names none that is known. "
                                    'The city declares it as "crs" in its 4dcitygml.json']))


class TestAPullRequestOpenedByHandKeepsItsAnalysis(_CityWithAToolchain):
    """The driver and its topology step, run as pr-analysis.yml runs them: the rows the run on an issue now judges
    as well come out there as before."""

    def setUp(self):
        require("jq")       # the driver needs it (the runner has it)
        super().setUp()

    def test_the_topology_step_writes_its_row_and_keeps_a_comment_only_for_new_errors(self):
        clean = self.commit({"data/tile.gml": GML.format(n=3, m=5)}, MESSAGE)
        broken = self.commit({"data/tile.gml": GML.format(n=13, m=5)}, MESSAGE)
        for name, head, toolchain, status, comment in (("clean", clean, self.toolchain, "pass", False), ("new errors", broken, self.toolchain, "warn", True),
                                                       ("no toolchain", clean, self.absent, "error", False)):
            with self.subTest(name):
                rows = self.analysis(head, TITLE, REASON, toolchain)
                self.assertEqual((rows["topology"], "val3dity.md" in rows["comments"]), (status, comment))
                self.assertEqual(rows["reproduction"], "na")
                run = {r["key"]: r["status"] for r in judge_change.judge(self.city, self.base, head, TITLE, REASON, toolchain=toolchain)}
                self.assertEqual(run, {key: rows[key] for key in run})               # the run on an issue: every row the same

    def test_until_its_step_ran_the_topology_row_is_open_and_out_of_scope_it_is_not_applicable(self):
        head = self.commit({"data/tile.gml": GML.format(n=3, m=5)}, MESSAGE)
        self.assertEqual(self.analysis(head, TITLE, REASON)["topology"], "pending")      # the wrapper starts the step (run=true)
        self.base = head
        again = self.commit({"data/tile.gml": GML.format(n=4, m=5)}, MESSAGE)
        self.assertEqual(self.analysis(again, TITLE, REASON, self.toolchain)["topology"], "na")

    def test_a_bulk_change_is_reproduced_by_the_driver(self):
        head = self.commit({"data/tile.gml": GML.format(n=3, m=5)},
                           f"Update attributes (Storeys)\n\nBuilding: b1\nProvenance-Manifest: provenance/m.json@sha256:{'0' * 64}")
        rows = self.analysis(head, TITLE, REASON)
        self.assertEqual((rows["reproduction"], "reproduction.md" in rows["comments"]), ("fail", True))    # no such manifest at the head


class TestBeforeSending(_City):
    def test_nothing_is_written_into_the_tree(self):
        head = self.commit({"data/tile.gml": GML.format(n=3, m=5)}, "Update attributes (Storeys): 2 → 3\n\nBuilding: b1")
        rows = judge_change.judge(self.city, self.base, head, TITLE, REASON)
        self.assertEqual([r["key"] for r in rows], list(judge_change.JUDGED))
        self.assertEqual(judge_change.blocking(rows), [])
        self.assertEqual(self.git("status", "--porcelain", "--ignored"), "")

    def test_a_commit_of_a_clone_is_judged_in_a_worktree_of_its_own(self):
        head = self.commit({"data/tile.gml": GML.format(n=3, m=5)[:-20]}, "Update attributes (Storeys)\n\nBuilding: b1")
        self.git("checkout", "-q", "main")
        rows = judge_change.judge_commit(self.city, head, self.base, TITLE, REASON)
        schema = next(r for r in rows if r["key"] == "schema")
        self.assertEqual((schema["status"], schema["severity"], schema["label"]), ("fail", "blocking", "CityGML format"))
        self.assertTrue(any("not well-formed" in m for m in schema["messages"]), schema)
        self.assertEqual((self.git("rev-parse", "--abbrev-ref", "HEAD"), self.git("status", "--porcelain")), ("main", ""))
        self.assertEqual(len(self.git("worktree", "list").splitlines()), 1)

    def test_a_check_killed_by_a_signal_is_an_error_row_not_a_pass(self):
        # W2: subprocess reports a killed process as a negative code; file-scope folds two checks and read it as passed
        head = self.commit({"data/tile.gml": GML.format(n=3, m=5)}, "Update attributes (Storeys): 2 \u2192 3\n\nBuilding: b1")
        original = judge_change.Analysis.script
        for killed in ("repo_scope.py", "reconstruct_minimal.py"):
            with self.subTest(killed):
                script = lambda analysis, name, *args, **where: -9 if name == killed else original(analysis, name, *args, **where)
                with mock.patch.object(judge_change.Analysis, "script", script):
                    rows = {r["key"]: r for r in judge_change.judge(self.city, self.base, head, TITLE, REASON)}
                self.assertEqual(rows["file-scope"]["status"], "error")
                self.assertIn(rows["file-scope"], judge_change.blocking(list(rows.values())))
        rows = {r["key"]: r for r in judge_change.judge(self.city, self.base, head, TITLE, REASON)}
        self.assertEqual(rows["file-scope"]["status"], "pass")

    def test_a_proposal_sent_as_an_issue_carries_no_change_type_of_the_citys_own_work(self):
        # W1: practice-reset (any commit of the city's history as Reset-To) rolled the data back and switched rules off; every
        # Change-Type is the city's own work, which the editors and the connector never write
        older = self.commit({"data/tile.gml": GML.format(n=9, m=5)}, "Another state\n\nBuilding: b1")
        self.base = older
        reset = self.commit({"data/tile.gml": GML.format(n=2, m=5)}, f"Reset\n\nChange-Type: practice-reset\nReset-To: {self.city_first()}")
        sentence = ("A change of the kind practice-reset is made by the city itself, not sent as a proposal. "
                    "If you think this one is needed, tell the city on the issue page.")
        refused = {r["key"]: r for r in judge_change.judge(self.city, older, reset, TITLE, REASON, as_proposal=True)}
        self.assertEqual((refused["commit-scope"]["status"], refused["commit-scope"]["messages"][:1]), ("fail", [sentence]))
        self.assertIn(refused["commit-scope"], judge_change.blocking(list(refused.values())))
        for kind in ("source-baseline", "scope-extract", "lifecycle", "schema-update", "layout"):
            with self.subTest(kind):
                head = self.commit({"data/tile.gml": GML.format(n=3, m=5)}, f"Change\n\nBuilding: b1\nChange-Type: {kind}")
                rows = {r["key"]: r for r in judge_change.judge(self.city, older, head, TITLE, REASON, as_proposal=True)}
                self.assertEqual(rows["commit-scope"]["status"], "fail")
                self.assertIn(f"A change of the kind {kind} is made by the city itself", rows["commit-scope"]["messages"][0])
        # the same commit judged for a pull request the city opens, or on a person's computer for one, is as it was
        accepted = {r["key"]: r for r in judge_change.judge(self.city, older, reset, TITLE, REASON)}
        self.assertEqual(accepted["commit-scope"]["status"], "pass")
        self.assertNotIn(sentence, accepted["commit-scope"]["messages"])
        # the run on an issue says that it is one by its toolchain; an ordinary proposal is judged as before
        with tempfile.TemporaryDirectory() as tmp:
            pr = {"pull_request": {"head": {"sha": reset}, "base": {"sha": older}}}
            run = judge_change.Analysis(self.city, Path(tmp) / "run", Path(tmp) / "out", pr, echo=False, toolchain={})
            self.assertTrue(run.as_proposal)
            self.assertFalse(judge_change.Analysis(self.city, Path(tmp) / "run", Path(tmp) / "out", pr, echo=False).as_proposal)
        plain = self.commit({"data/tile.gml": GML.format(n=3, m=5)}, "Update attributes (Storeys): 2 \u2192 3\n\nBuilding: b1")
        self.assertEqual({r["key"]: r["status"] for r in judge_change.judge(self.city, older, plain, TITLE, REASON, as_proposal=True)}["commit-scope"], "pass")

    def city_first(self) -> str:
        return self.git("rev-list", "--max-parents=0", "HEAD")

    def test_a_title_decides_nothing_about_how_a_change_is_judged(self):
        # R7: no title form is asked; a data change under a free title is never "unclassified"
        head = self.commit({"data/tile.gml": GML.format(n=3, m=5)}, "Update attributes (Storeys): 2 → 3\n\nBuilding: b1")
        by_title = [{r["key"]: (r["status"], r["messages"]) for r in judge_change.judge(self.city, self.base, head, title, REASON)}
                    for title in (TITLE, "A small change", "")]
        self.assertEqual(by_title[0], by_title[1])
        self.assertEqual(by_title[0], by_title[2])
        self.assertEqual(len(by_title[0]), 11)       # the thirteen rows less topology and reproduction, which need a toolchain
        self.assertEqual(self.git("status", "--porcelain", "--ignored"), "")

    def rows(self, head: str, title: str = "Remove an image") -> dict:
        return {r["key"]: r for r in judge_change.judge(self.city, self.base, head, title, REASON)}

    def test_an_image_removed_while_an_unchanged_file_refers_to_it_fails_the_texture_row(self):
        # BC19: the dangling check reads only the files the change rewrites; the tiles of a city share their images
        self.base = self.commit({"data/tile2.gml": TEXTURED.format(image="tile_appearance/a.jpg")}, "Add a second tile")
        rows = self.rows(self.commit({"data/tile_appearance/a.jpg": None}, "Remove an image"))
        self.assertEqual(rows["texture"]["status"], "fail")
        self.assertEqual(rows["texture"]["messages"], ["Images are removed that a .gml still refers to, so its reference would break. Keep the image, "
                                                       "or change the reference in the same proposal. Files: data/tile_appearance/a.jpg "
                                                       "(referred to by data/tile2.gml)"])
        self.assertIn(rows["texture"], judge_change.blocking(list(rows.values())))
        # the removal is named all the same, and the machine has not judged it
        self.assertEqual((rows["file-scope"]["status"], rows["file-scope"]["messages"]), ("warn", ["data/tile_appearance/a.jpg: removed"]))

    def test_an_image_nothing_refers_to_may_be_removed_and_the_removal_is_said(self):
        # BC21: every removal is a warning that does not block; for an image the machine judged it says so
        head = self.commit({"data/tile_appearance/a.jpg": None}, "Remove an image")
        rows = self.rows(head)
        self.assertEqual(rows["texture"]["status"], "pass")
        self.assertEqual((rows["file-scope"]["status"], rows["file-scope"]["messages"]),
                         ("warn", ["data/tile_appearance/a.jpg: removed (nothing refers to it)"]))
        self.assertEqual(judge_change.blocking(list(rows.values())), [])
        self.assertEqual(judge_change.noted(list(rows.values())), [rows["file-scope"]])
        self.assertIn("data/tile_appearance/a.jpg: removed (nothing refers to it)", judge_change.findings(rows["file-scope"]))

    def test_a_replacement_adds_the_new_image_and_removes_the_old_one_that_nothing_refers_to_any_more(self):
        self.base = self.commit({"data/tile2.gml": TEXTURED.format(image="tile_appearance/a.jpg")}, "Add a second tile")
        head = self.commit({"data/tile2.gml": TEXTURED.format(image="tile_appearance/b.jpg"), "data/tile_appearance/b.jpg": b"\xff\xd8\xff" + b"2" * 64,
                            "data/tile_appearance/a.jpg": None}, "Replace an image")
        rows = self.rows(head, "Update textures (1 faces): b1")
        self.assertEqual((rows["texture"]["status"], rows["file-scope"]["status"]), ("pass", "warn"))
        self.assertIn("data/tile_appearance/a.jpg: removed (nothing refers to it)", rows["file-scope"]["messages"])

    def test_every_file_a_change_removes_is_said_whatever_the_file(self):
        self.base = self.commit({"codelists/usage.xml": "<x/>\n", "README.md": "# city\n"}, "Add files")
        rows = self.rows(self.commit({"codelists/usage.xml": None, "README.md": None}, "Remove files"), "Remove files")
        self.assertEqual((rows["file-scope"]["status"], rows["file-scope"]["messages"]),
                         ("warn", ["README.md: removed", "codelists/usage.xml: removed"]))
        self.assertEqual(judge_change.blocking(list(rows.values())), [])

    def test_a_reference_is_found_by_its_value_in_any_form_the_file_reads_it(self):
        # relative to the file that refers (a folder below, "./", an entity), and nothing but the whole value counts
        self.base = self.commit({"data/sub/t.gml": TEXTURED.format(image="../tile_appearance/a.jpg"),
                                 "data/tile_appearance/b.jpg": b"\xff\xd8\xff", "data/tile_appearance/c.jpg": b"\xff\xd8\xff",
                                 "data/tile2.gml": TEXTURED.format(image="./tile_appearance/b.jpg&amp;") + "<!-- tile_appearance/c.jpg -->\n"},
                                "Add tiles")
        head = self.commit({"data/tile_appearance/a.jpg": None, "data/tile_appearance/b.jpg": None, "data/tile_appearance/c.jpg": None}, "Remove images")
        with tempfile.TemporaryDirectory() as tmp:
            analysis = judge_change.Analysis(self.city, Path(tmp) / "run", Path(tmp) / "out", {"pull_request": {"head": {"sha": head}, "base": {"sha": self.base}}},
                                             echo=False)
            self.git("checkout", "-q", "--detach", head)
            found = analysis.referrers(["data/tile_appearance/a.jpg", "data/tile_appearance/b.jpg", "data/tile_appearance/c.jpg"])
        self.assertEqual(found, {"data/tile_appearance/a.jpg": ["data/sub/t.gml"], "data/tile_appearance/b.jpg": [], "data/tile_appearance/c.jpg": []})

    def test_a_name_with_non_ascii_letters_is_the_name_in_every_row(self):
        # W3: git prints such a name quoted unless it is asked with -z; the quoted form is no data path and ends in no ".gml"
        self.base = self.commit({"data/é.gml": GML.format(n=2, m=5), "data/tile_appearance/é.jpg": b"\xff\xd8\xff",
                                 "data/tile2.gml": TEXTURED.format(image="tile_appearance/é.jpg")}, "Add files")
        added = self.rows(self.commit({"data/ü.gml": GML.format(n=2, m=5)}, "Add a tile\n\nBuilding-Added: b1\nBuilding-Added: b2"), "Add a tile")
        self.assertEqual(added["file-scope"]["status"], "pass")
        deleted = self.rows(self.commit({"data/é.gml": None}, "Remove a tile"), "Remove a tile")
        self.assertEqual(deleted["commit-scope"]["status"], "fail")           # its buildings are gone: trailers are wanted
        self.assertIn("data/é.gml: removed", deleted["file-scope"]["messages"])
        image = self.rows(self.commit({"data/tile_appearance/é.jpg": None}, "Remove an image"), "Remove an image")
        self.assertEqual(image["texture"]["status"], "fail")                   # data/tile2.gml still refers to it
        self.assertIn("data/tile_appearance/é.jpg", image["texture"]["messages"][0])

    def test_an_image_is_an_image_in_any_case_of_its_extension(self):
        # W4: `A.PNG` and `b.JPG` escaped R1 (immutable), R26 (removal) and the magic-byte check
        self.base = self.commit({"data/tile_appearance/B.JPG": b"\xff\xd8\xff" + b"1" * 8, "data/tile_appearance/C.Png": b"\x89PNG\r\n\x1a\n",
                                 "data/tile2.gml": TEXTURED.format(image="tile_appearance/C.Png")}, "Add images")
        overwritten = self.rows(self.commit({"data/tile_appearance/B.JPG": b"\xff\xd8\xff" + b"2" * 8}, "Overwrite"), "Overwrite")
        self.assertEqual(overwritten["texture"]["status"], "fail")
        self.assertIn("overwritten", overwritten["texture"]["messages"][0])
        removed = self.rows(self.commit({"data/tile_appearance/C.Png": None}, "Remove"), "Remove")
        self.assertEqual(removed["texture"]["status"], "fail")                  # data/tile2.gml still refers to it
        fake = self.rows(self.commit({"data/tile_appearance/D.PNG": b"not an image at all"}, "Add"), "Add")
        self.assertEqual(fake["texture"]["status"], "error")                    # the magic-byte check ran on it (123: its finding)
        with tempfile.TemporaryDirectory() as tmp:
            head = self.commit({"data/tile_appearance/E.JPEG": b"\xff\xd8\xff"}, "Add one")
            analysis = judge_change.Analysis(self.city, Path(tmp) / "run", Path(tmp) / "out", {"pull_request": {"head": {"sha": head}, "base": {"sha": self.base}}}, echo=False)
            self.assertEqual(analysis.kinds([], ["data/tile_appearance/E.JPEG"], False), {"texture"})
        from scripts import texture_check
        self.assertEqual([texture_check.is_image(p) for p in ("a.png", "A.PNG", "x/b.JPG", "c.Tiff", "d.gml", "png")], [True, True, True, False, False, False])

    def test_a_reference_in_cdata_or_a_character_reference_is_found(self):
        # W8: the search read the raw bytes; a value written as XML allows it was missed
        def tile(value: str) -> str:
            return TEXTURED.format(image=value)
        for name, value in (("cdata", "<![CDATA[tile_appearance/a.jpg]]>"), ("cdata with spaces", " <![CDATA[ tile_appearance/a.jpg ]]> "),
                            ("decimal", "tile_appearance/&#97;.jpg"), ("hex", "tile_appearance/&#x61;.jpg"), ("mixed", "tile_&#97;ppearance/<![CDATA[a.jpg]]>")):
            with self.subTest(name):
                found = judge_change.image_references(f"<a:imageURI>{value}</a:imageURI>".encode())
                self.assertEqual(found, {"tile_appearance/a.jpg"})
        # a reference inside an XML comment is still found: the image is kept (the safe side), a removal refused
        self.assertEqual(judge_change.image_references(b"<!-- <a:imageURI>tile_appearance/a.jpg</a:imageURI> -->"), {"tile_appearance/a.jpg"})
        self.base = self.commit({"data/tile2.gml": TEXTURED.format(image="<![CDATA[tile_appearance/a.jpg]]>"),
                                 "data/tile3.gml": TEXTURED.format(image="tile_appearance/&#97;.jpg")}, "Add tiles")
        rows = self.rows(self.commit({"data/tile_appearance/a.jpg": None}, "Remove"), "Remove")
        self.assertEqual(rows["texture"]["status"], "fail")
        self.assertIn("data/tile2.gml, data/tile3.gml", rows["texture"]["messages"][0])

    def test_every_gml_is_read_once_whatever_the_number_of_images(self):
        images = {f"data/tile_appearance/i{n}.jpg": b"\xff\xd8\xff" + str(n).encode() for n in range(300)}
        refs = "".join(f"<app:imageURI>tile_appearance/i{n}.jpg</app:imageURI>" for n in range(300))
        self.base = self.commit({**images, "data/tile2.gml": TEXTURED.format(image="x").replace("<app:imageURI>x</app:imageURI>", refs)}, "Add images")
        head = self.commit({name: None for name in images}, "Remove images")
        self.git("checkout", "-q", "--detach", head)
        with tempfile.TemporaryDirectory() as tmp:
            analysis = judge_change.Analysis(self.city, Path(tmp) / "run", Path(tmp) / "out", {"pull_request": {"head": {"sha": head}, "base": {"sha": self.base}}},
                                             echo=False)
            reads = []
            original = Path.read_bytes
            with mock.patch.object(Path, "read_bytes", lambda path: reads.append(path.name) or original(path)):
                found = analysis.referrers(list(images))
        self.assertEqual(sorted(reads), ["tile.gml", "tile2.gml"])
        self.assertTrue(all(files == ["data/tile2.gml"] for files in found.values()) and len(found) == 300)

    def test_no_label_is_there_before_publication(self):
        # texture-override is a maintainer's label on the pull request: before it, an overwritten image fails
        head = self.commit({"data/tile_appearance/a.jpg": b"\xff\xd8\xff" + b"1" * 64}, "Update textures: b1\n\nBuilding: b1")
        rows = {r["key"]: r for r in judge_change.judge(self.city, self.base, head, "Update textures (1 faces): b1", REASON)}
        self.assertEqual(rows["texture"]["status"], "fail")
        self.assertIn("Existing texture images are overwritten", rows["texture"]["messages"][0])

    def test_what_a_person_is_told(self):
        rows = [{"key": "structure", "label": "Geometric structure", "labelKey": "ci.check_structure", "status": "fail",
                 "severity": "blocking", "messages": ["defects detected"],
                 "comment": "<!-- citygml-quality-lint -->\n## 🧪 heading\n\n- ❌ **Unclosed ring** (`b1`)\n"}]
        self.assertEqual(judge_change.explain(judge_change.NOT_SENT, rows).splitlines(),
                         [judge_change.NOT_SENT, "• Geometric structure", "  defects detected", "  - ❌ **Unclosed ring** (`b1`)"])
        self.assertEqual(judge_change.explain("x", rows, lambda row: row["labelKey"]).splitlines()[1], "• ci.check_structure")


if __name__ == "__main__":
    unittest.main()
