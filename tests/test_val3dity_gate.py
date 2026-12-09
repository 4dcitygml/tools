#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Unit tests for the val3dity topology gate (diff-based): regression detection and output.

Only exercises the pure logic (find_regressions / render) that has no dependency on
external tools (val3dity/citygml-tools/pyproj). E2E with the tools is separate (local manual; CI live in #20).
"""
from __future__ import annotations

import unittest
from pathlib import Path


from scripts.val3dity_gate import find_regressions, render  # noqa: E402
from scripts.citygml_constants import VAL3DITY_MARKER  # noqa: E402
from tests.machine import require


def V(valid, codes=()):
    return {"valid": valid, "codes": list(codes)}


class TestFindRegressions(unittest.TestCase):
    def test_new_invalid_building_is_regression(self):
        # A building absent from base was added as invalid = regression.
        regs = find_regressions({"b1": V(False, ["104"])}, {}, "f.gml")
        self.assertEqual(len(regs), 1)
        self.assertEqual(regs[0]["id"], "b1")
        self.assertEqual(regs[0]["was"], "new")
        self.assertEqual(regs[0]["codes"], ["104"])

    def test_valid_to_invalid_is_regression(self):
        # A building valid in base became invalid = regression.
        regs = find_regressions({"b1": V(False, ["306"])}, {"b1": V(True)}, "f.gml")
        self.assertEqual([r["id"] for r in regs], ["b1"])
        self.assertEqual(regs[0]["was"], "valid in base")

    def test_preexisting_defect_is_not_regression(self):
        # A building already invalid in base (pre-existing PLATEAU defect) is not a regression = the core of the diff-based approach.
        regs = find_regressions({"b1": V(False, ["104"])}, {"b1": V(False, ["104"])}, "f.gml")
        self.assertEqual(regs, [])

    def test_valid_change_is_not_regression(self):
        regs = find_regressions({"b1": V(True)}, {"b1": V(True)}, "f.gml")
        self.assertEqual(regs, [])

    def test_fix_invalid_to_valid_is_not_regression(self):
        # Fixing an existing invalid to valid is not a regression (a welcome change).
        regs = find_regressions({"b1": V(True)}, {"b1": V(False, ["104"])}, "f.gml")
        self.assertEqual(regs, [])

    def test_mixed_only_flags_regressions(self):
        head = {"ok": V(True), "new_bad": V(False, ["204"]),
                "old_bad": V(False, ["104"]), "broke": V(False, ["306"])}
        base = {"ok": V(True), "old_bad": V(False, ["104"]), "broke": V(True)}
        ids = sorted(r["id"] for r in find_regressions(head, base, "f.gml"))
        self.assertEqual(ids, ["broke", "new_bad"])


class TestRender(unittest.TestCase):
    def test_a_clean_check_posts_nothing(self):
        # U2/U3: topology_gate.sh grepped the clean text to drop the comment
        self.assertEqual(render({"regressions": [], "checked": 3, "skipped": 0}), "")

    def test_regression_lists_building_and_code(self):
        out = render({"regressions": [
            {"file": "f.gml", "id": "bldg_x", "codes": ["104"], "was": "valid in base"}],
            "checked": 1, "skipped": 0})
        self.assertTrue(out.startswith(VAL3DITY_MARKER))
        self.assertIn("bldg_x", out)
        self.assertIn("104", out)
        self.assertIn("ring self-intersection", out)



GML = (b'<core:CityModel xmlns:core="http://www.opengis.net/citygml/2.0" '
       b'xmlns:bldg="http://www.opengis.net/citygml/building/2.0" xmlns:gml="http://www.opengis.net/gml">'
       b'<core:cityObjectMember><bldg:Building gml:id="b"><bldg:lod1Solid><gml:Solid srsName="EPSG:6677">'
       b'<gml:posList>0 0 0 1 0 0 1 1 0 0 0 0</gml:posList></gml:Solid></bldg:lod1Solid></bldg:Building>'
       b'</core:cityObjectMember></core:CityModel>')


class TestEachCallStandsAlone(unittest.TestCase):
    """D-c3: every call wrote subset.json and report.json in one folder, so a val3dity run that
    wrote no report read the previous call's (a failed base run read the head's, hiding the
    regression). D-c4: a base that could not be validated read as {} and every invalid head
    building as new; such a file is undecidable now and skipped."""

    def test_a_failed_run_never_reads_another_calls_report(self):
        import json
        import tempfile
        from unittest.mock import patch
        from scripts import val3dity_gate as g
        calls = []

        def run(cmd, **_kw):
            calls.append(cmd)
            if "to-cityjson" in cmd:
                out = Path(next(a for a in cmd if a.startswith("--output=")).split("=", 1)[1])
                (out / "subset.json").write_text("{}")
            elif len(calls) == 2:   # the first val3dity run writes its report; the second fails
                rep = Path(cmd[cmd.index("--report") + 1])
                rep.write_text(json.dumps({"features": [{"id": "b", "validity": False, "errors": [{"code": 203}]}]}))
            return type("R", (), {"returncode": 0})()
        with tempfile.TemporaryDirectory() as td, patch.object(g, "_target_crs", return_value=None), \
                patch.object(g.subprocess, "run", side_effect=run):
            self.assertEqual(g._validate_ids(GML, {"b"}, Path(td), "EPSG:6677"), {"b": {"valid": False, "codes": ["203"]}})
            with self.assertRaises(g.Unjudged):   # no report: not judged, never the previous call's report
                g._validate_ids(GML, {"b"}, Path(td), "EPSG:6677")

    def test_an_undecidable_base_skips_the_file(self):
        from unittest.mock import patch
        from scripts import val3dity_gate as g
        maps = {b"base": {"b": ({"/h": "1"}, "g")}, b"head": {"b": ({"/h": "2"}, "g")}}
        with patch("scripts.repo_git.blob", side_effect=lambda repo, sha, rel: sha.encode()), \
                patch.object(g, "buildings_at", side_effect=lambda repo, sha, rel: maps[sha.encode()]), \
                patch.object(g, "_city_crs", return_value=None), \
                patch.object(g, "_validate_ids", side_effect=[{"b": V(False, ["203"])}, None]):
            result = g.gate_ci(Path("."), "base", "head", ["t.gml"])
        self.assertEqual((result["regressions"], result["skipped"]), ([], 1))

def _run_with(returncodes, report=None, convert=True):
    """A stand-in for subprocess.run: citygml-tools (writes subset.json when `convert`) and val3dity (writes `report` text when given)."""
    def run(cmd, **_kw):
        if "to-cityjson" in cmd:
            if convert:
                out = Path(next(a for a in cmd if a.startswith("--output=")).split("=", 1)[1])
                (out / "subset.json").write_text("{}")
            return type("R", (), {"returncode": returncodes})()
        if report is not None:
            Path(cmd[cmd.index("--report") + 1]).write_text(report)
        return type("R", (), {"returncode": 0})()
    return run


class TestWhatCouldNotBeJudgedIsNoPass(unittest.TestCase):
    """A building that val3dity could not judge is not a pass: it raises Unjudged (the gate exits 2, the row is
    an error). Nothing to judge (no such building in the data) stays a skip."""

    def _validate(self, run, **kw):
        import tempfile
        from unittest.mock import patch
        from scripts import val3dity_gate as g
        with tempfile.TemporaryDirectory() as td, patch.object(g, "_target_crs", return_value=None), \
                patch.object(g.subprocess, "run", side_effect=run):
            return g._validate_ids(GML, kw.get("ids", {"b"}), Path(td), "EPSG:32631")   # a CRS given: none is looked up

    def test_a_converter_that_fails_is_unjudged(self):
        from scripts import val3dity_gate as g
        with self.assertRaisesRegex(g.Unjudged, "citygml-tools could not convert it .exit 1"):
            self._validate(_run_with(1, convert=False))

    def test_a_converter_that_writes_nothing_is_unjudged(self):
        from scripts import val3dity_gate as g
        with self.assertRaises(g.Unjudged):
            self._validate(_run_with(0, convert=False))

    def test_a_val3dity_that_writes_no_report_is_unjudged(self):
        from scripts import val3dity_gate as g
        with self.assertRaisesRegex(g.Unjudged, "wrote no report"):
            self._validate(_run_with(0))

    def test_a_report_that_cannot_be_read_is_unjudged(self):
        from scripts import val3dity_gate as g
        with self.assertRaisesRegex(g.Unjudged, "cannot be read"):
            self._validate(_run_with(0, report="{not json"))

    def test_a_report_that_is_no_object_is_unjudged(self):
        from scripts import val3dity_gate as g
        with self.assertRaisesRegex(g.Unjudged, "cannot be read .it is not a JSON object"):
            self._validate(_run_with(0, report="[]"))

    def test_data_without_a_known_crs_is_unjudged_and_says_where_the_city_declares_it(self):
        import tempfile
        from unittest.mock import patch
        from scripts import val3dity_gate as g
        with tempfile.TemporaryDirectory() as td, patch.object(g, "_file_crs", return_value=None):
            with self.assertRaises(g.Unjudged) as raised:
                g._validate_ids(GML, {"b"}, Path(td), None, None)
        self.assertEqual(str(raised.exception),
                         "no coordinate reference system is known: the city's declaration names none and the file names "
                         'none that is known. The city declares it as "crs" in its 4dcitygml.json')

    def test_a_declared_crs_is_enough_when_the_file_names_none(self):
        import tempfile
        from unittest.mock import patch
        from scripts import val3dity_gate as g
        report = '{"features": [{"id": "b", "validity": true, "errors": []}]}'
        with tempfile.TemporaryDirectory() as td, patch.object(g, "_file_crs", return_value=None), \
                patch.object(g, "_target_crs", return_value=None), \
                patch.object(g.subprocess, "run", side_effect=_run_with(0, report=report)):
            self.assertEqual(g._validate_ids(GML, {"b"}, Path(td), None, "EPSG:32631"), {"b": {"valid": True, "codes": []}})

    def test_no_such_building_in_the_data_stays_a_skip(self):
        self.assertIsNone(self._validate(_run_with(0), ids={"not-there"}))

    def test_a_judged_building_is_not_unjudged(self):
        report = '{"features": [{"id": "b", "validity": true, "errors": []}]}'
        self.assertEqual(self._validate(_run_with(0, report=report)), {"b": {"valid": True, "codes": []}})

    def _ci(self, head_result):
        from unittest.mock import patch
        from scripts import val3dity_gate as g
        maps = {b"base": {}, b"head": {"b": ({"/h": "2"}, "g")}}
        with patch("scripts.repo_git.blob", side_effect=lambda repo, sha, rel: sha.encode()), \
                patch.object(g, "buildings_at", side_effect=lambda repo, sha, rel: maps[sha.encode()]), \
                patch.object(g, "_city_crs", return_value=None), \
                patch.object(g, "_validate_ids", side_effect=head_result):
            return g.gate_ci(Path("."), "base", "head", ["t.gml", "u.gml"])

    def test_gate_ci_collects_every_file_it_could_not_judge_and_goes_on(self):
        from scripts import val3dity_gate as g
        result = self._ci([g.Unjudged("val3dity wrote no report"), {"b": V(False, ["203"])}])
        self.assertEqual(result["unjudged"], [{"file": "t.gml", "ids": ["b"], "why": "val3dity wrote no report"}])
        self.assertEqual((result["skipped"], result["checked"], [r["file"] for r in result["regressions"]]), (0, 1, ["u.gml"]))

    def test_gate_ci_counts_nothing_to_judge_as_skipped_only(self):
        result = self._ci([None, None])
        self.assertEqual((result["skipped"], result["unjudged"]), (2, []))

    def test_the_line_names_the_buildings_and_why(self):
        from scripts.val3dity_gate import unjudged_line
        self.assertEqual(unjudged_line("t.gml", ["b1", "b2"], "val3dity wrote no report"),
                         "The geometry check could not judge t.gml (b1, b2): val3dity wrote no report")
        self.assertEqual(unjudged_line("t.gml", [f"b{i}" for i in range(7)], "x"),
                         "The geometry check could not judge t.gml (b0, b1, b2, b3, b4 and 2 more): x")


class TestTheExitCode(unittest.TestCase):
    """main: 2 (the row's error) when something could not be judged, in CI and on local files; a clean or skipped run stays 0."""

    def _main(self, argv, **patches):
        import contextlib
        import io
        from unittest.mock import patch
        from scripts import val3dity_gate as g
        out, err = io.StringIO(), io.StringIO()
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.object(g, "_tools_available", return_value=None))
            for name, value in patches.items():
                stack.enter_context(patch.object(g, name, **value))
            stack.enter_context(contextlib.redirect_stdout(out))
            stack.enter_context(contextlib.redirect_stderr(err))
            code = g.main(argv)
        return code, out.getvalue(), err.getvalue()

    CI = ["--file-list", "list.txt", "--base-sha", "b", "--head-sha", "h", "--enforce"]

    def test_ci_with_an_unjudged_file_exits_2_and_says_why_as_an_annotation(self):
        result = {"regressions": [], "checked": 0, "skipped": 0,
                  "unjudged": [{"file": "t.gml", "ids": ["b1"], "why": "val3dity wrote no report"}]}
        code, out, err = self._main(self.CI, changed_list={"return_value": ["t.gml"]}, gate_ci={"return_value": result})
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, "::error::The geometry check could not judge t.gml (b1): val3dity wrote no report\n")

    def test_ci_exits_2_also_without_enforce(self):
        result = {"regressions": [], "checked": 0, "skipped": 0, "unjudged": [{"file": "t.gml", "ids": ["b1"], "why": "x"}]}
        code, _, _ = self._main(self.CI[:-1], changed_list={"return_value": ["t.gml"]}, gate_ci={"return_value": result})
        self.assertEqual(code, 2)

    def test_ci_with_only_skips_still_exits_0(self):
        result = {"regressions": [], "checked": 0, "skipped": 1, "unjudged": []}
        code, out, err = self._main(self.CI, changed_list={"return_value": ["t.gml"]}, gate_ci={"return_value": result})
        self.assertEqual((code, out, err), (0, "", ""))

    def test_local_file_that_could_not_be_judged_exits_2(self):
        import tempfile
        from scripts import val3dity_gate as g
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "t.gml"
            f.write_bytes(GML)
            code, out, _ = self._main([str(f)], _city_crs={"return_value": None}, load_buildings={"return_value": {"b": 1}},
                                      _validate_ids={"side_effect": g.Unjudged("val3dity wrote no report")})
        self.assertEqual(code, 2)
        self.assertIn(f"The geometry check could not judge {f} (b): val3dity wrote no report", out)

    def test_local_file_with_no_building_to_judge_is_a_skip_and_exits_0(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "t.gml"
            f.write_bytes(GML)
            code, out, _ = self._main([str(f)], _city_crs={"return_value": None}, load_buildings={"return_value": {}},
                                      _validate_ids={"return_value": None})
        self.assertEqual(code, 0)
        self.assertIn(f"{f}: Skipped (no building to judge)", out)


if __name__ == "__main__":
    unittest.main()



class TestCityCrs(unittest.TestCase):
    """The gate projects to meters only when the city's CRS is not already a metric projection."""

    def setUp(self):
        require("pyproj")

    @staticmethod
    def _root(corner: str):
        from scripts.safe_xml import safe_fromstring
        return safe_fromstring((
            '<core:CityModel xmlns:core="http://www.opengis.net/citygml/2.0" xmlns:gml="http://www.opengis.net/gml">'
            f'<gml:boundedBy><gml:Envelope srsName="x"><gml:lowerCorner>{corner}</gml:lowerCorner></gml:Envelope>'
            '</gml:boundedBy></core:CityModel>').encode())

    def test_metric_projection_is_used_as_is(self):
        from scripts.val3dity_gate import _target_crs
        self.assertIsNone(_target_crs("EPSG:25832", self._root("691004.92 5334557.80 518.7")))   # Munich, UTM 32N

    def test_geographic_and_foot_projections_go_to_utm(self):
        from scripts.val3dity_gate import _target_crs
        self.assertEqual(_target_crs("EPSG:6697", self._root("35.68 139.77 10")), "EPSG:32654")       # UTM zone 54, lat lon h
        self.assertEqual(_target_crs("EPSG:2263", self._root("988847.9 211227.4 8.6")), "EPSG:32618")  # New York, ftUS

    def test_reprojection_respects_axis_order_and_names_the_target(self):
        from scripts.val3dity_gate import _reproject
        root = self._root("988847.9 211227.4 8.6")
        _reproject(root, "EPSG:2263", "EPSG:32618")
        x, y, z = (float(v) for v in root.find(".//{http://www.opengis.net/gml}lowerCorner").text.split())
        self.assertTrue(580000 < x < 590000 and 4505000 < y < 4515000, (x, y))   # Manhattan in UTM 18N meters
        self.assertAlmostEqual(z, 8.6 * 1200 / 3937, places=3)   # US feet heights become metres too
        self.assertEqual(root.find(".//{http://www.opengis.net/gml}Envelope").get("srsName"), "EPSG:32618")

    def test_the_files_own_crs_comes_before_the_declared_one(self):
        # D-c8: an explicit --crs first (CI ignored it), then the file's srsName, then the declaration
        from lxml import etree
        from scripts.val3dity_gate import _source_crs
        named = etree.fromstring(b'<CityModel xmlns:gml="http://www.opengis.net/gml"><gml:boundedBy>'
                                 b'<gml:Envelope srsName="EPSG:25832"/></gml:boundedBy></CityModel>')
        bare = etree.fromstring(b"<CityModel/>")
        self.assertEqual(_source_crs(named, None, "EPSG:2263"), "EPSG:25832")
        self.assertEqual(_source_crs(bare, None, "EPSG:2263"), "EPSG:2263")
        self.assertEqual(_source_crs(named, "EPSG:6697", "EPSG:2263"), "EPSG:6697")
        self.assertIsNone(_source_crs(bare))

    def test_city_crs_is_never_guessed(self):
        import tempfile
        from pathlib import Path
        from scripts.val3dity_gate import _city_crs
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(_city_crs(Path(d)))   # not Japanese lat/lon by default
            (Path(d) / "4dcitygml.json").write_text('{"crs": "EPSG:2263"}', encoding="utf-8")
            self.assertEqual(_city_crs(Path(d)), "EPSG:2263")
