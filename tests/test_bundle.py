# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The distribution zip is built and verified by scripts/build_bundle.py and
scripts/verify_bundle.py — the same two scripts the release workflow calls. Running them
here against the source tree means a rename in the code that would break the release is
caught by pytest, not by a red release job."""
from __future__ import annotations

import importlib.util
import re
import tempfile
import unittest
import zipfile
from pathlib import Path

from tests.support import REPO_ROOT

WORKFLOW = REPO_ROOT / ".github" / "workflows" / "release-hub.yml"


def unpacked(tmp) -> Path:
    """What the manifest ships, laid out under tmp as the zip holds it; returns program/."""
    for src, arc, _ in build_bundle.manifest(REPO_ROOT, "macos"):
        Path(tmp, arc).parent.mkdir(parents=True, exist_ok=True)
        Path(tmp, arc).write_bytes(src.read_bytes())
    return Path(tmp, build_bundle.LIB)


def load(name):
    spec = importlib.util.spec_from_file_location(name, REPO_ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


build_bundle = load("build_bundle")
verify_bundle = load("verify_bundle")


def stub_portable(folder: Path) -> Path:
    """Stand-ins for the pinned MinGit and PythonPortable the workflow downloads."""
    for rel in ("PortableGit/cmd/git.exe", "PortableGit/LICENSE.txt", "PythonPortable/python.exe",
                "PythonPortable/LICENSE.txt", "PythonPortable/python314._pth"):
        (folder / rel).parent.mkdir(parents=True, exist_ok=True)
        (folder / rel).write_text("stub", encoding="utf-8")
    return folder


class TestBuildAndVerify(unittest.TestCase):
    def test_macos_zip_from_the_source_tree_verifies(self):
        with tempfile.TemporaryDirectory() as tmp:
            zip_path = build_bundle.build(REPO_ROOT, "macos", "v9.9.9", tmp)
            self.assertEqual(zip_path.name, "citygml-hub-v9.9.9-macos.zip")
            digest = verify_bundle.verify(zip_path, "macos")
            self.assertEqual(len(digest), 64)
            names = set(zipfile.ZipFile(zip_path).namelist())
            self.assertTrue(names.issuperset(build_bundle.required("macos")))
            self.assertFalse(any("__pycache__" in n or n.endswith(".pyc") for n in names))
            self.assertFalse(any(n.startswith(f"{build_bundle.ROOT}/") and n.count("/") == 1 for n in names))  # only program/ at the top

    def test_windows_zip_with_stub_runtimes_verifies(self):
        with tempfile.TemporaryDirectory() as tmp:
            portable = stub_portable(Path(tmp) / "dist")
            zip_path = build_bundle.build(REPO_ROOT, "windows", "dev", tmp, portable_dir=portable)
            self.assertEqual(zip_path.name, "citygml-hub-dev-windows-full.zip")
            verify_bundle.verify(zip_path, "windows")
            names = set(zipfile.ZipFile(zip_path).namelist())
            for n in (f"{build_bundle.LIB}/PortableGit/cmd/git.exe", f"{build_bundle.LIB}/PythonPortable/python.exe"):
                self.assertIn(n, names)
            self.assertNotIn(f"{build_bundle.LIB}/start-windows.bat", names)   # citygml.ps1 starts hub.py (#59)

    def test_windows_flavor_needs_the_portable_runtimes(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                build_bundle.build(REPO_ROOT, "windows", "dev", tmp)

    def test_verify_rejects_a_zip_missing_a_required_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            zip_path = build_bundle.build(REPO_ROOT, "macos", "dev", tmp)
            broken = Path(tmp) / "broken.zip"
            with zipfile.ZipFile(zip_path) as src, zipfile.ZipFile(broken, "w") as dst:
                for info in src.infolist():
                    if info.filename != f"{build_bundle.LIB}/runtime.py":
                        dst.writestr(info, src.read(info))
            with self.assertRaisesRegex(RuntimeError, "runtime.py"):
                verify_bundle.verify(broken, "macos")

    def test_version_comes_from_the_release_tag_only(self):
        self.assertEqual(build_bundle.version_from_tag("hub-v1.3.0"), "v1.3.0")
        self.assertEqual(build_bundle.version_from_tag("hub-v1.4.0-rc1"), "v1.4.0-rc1")   # same form as validate-release
        for other in ("", "refs/heads/main", "tools-v1.2.2", "hub-v1.3", "hub-v1.3.0;x"):
            self.assertEqual(build_bundle.version_from_tag(other), "dev")


class TestManifest(unittest.TestCase):
    def test_every_manifest_source_exists_and_the_required_names_come_from_it(self):
        for flavor in ("macos", "windows"):
            entries = build_bundle.manifest(REPO_ROOT, flavor)
            for src, arc, mode in entries:
                self.assertTrue(src.is_file(), src)
                self.assertTrue(arc.startswith(f"{build_bundle.LIB}/"), arc)
            archive_names = {arc for _, arc, _ in entries}
            from_tree = [n for n in build_bundle.required(flavor) if "PortableGit" not in n and "PythonPortable" not in n]
            self.assertTrue(set(from_tree).issubset(archive_names), set(from_tree) - archive_names)
        self.assertEqual(next(m for s, a, m in build_bundle.manifest(REPO_ROOT, "macos") if a.endswith("/citygml.sh")), 0o755)

    def test_every_hub_screen_and_every_pack_travels(self):
        archive_names = {arc for _, arc, _ in build_bundle.manifest(REPO_ROOT, "macos")}
        for page in (REPO_ROOT / "tools" / "hub").glob("*.html"):
            self.assertIn(f"{build_bundle.LIB}/{page.name}", archive_names)
        for rel in ("hub.py", "city_screen.py", "session.py", "preset.json", "operator_explanation.py", "runtime.py", "common.js", "accounts.py",
                    "git_sync.py", "shortcuts.py", "scripts/__init__.py", "scripts/pr_markers.py",
                    "scripts/pr_reason.py", "scripts/building_identity.py", "scripts/citygml_dialect.py", "scripts/citygml_faces.py",
                    "scripts/codelists.py", "scripts/safe_xml.py", "scripts/citygml_xml.py", "scripts/city_declaration.py",
                    "scripts/judge_change.py", "dialects/__init__.py", "dialects/plateau/pack.py", "citygml.sh", "citygml.ps1",
                    "LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md", "attr_editor/app.py", "attr_editor/index.html",
                    "attr_editor/viewer.html", "tex_editor/app.py", "tex_editor/index.html",
                    "i18n/i18n_loader.py", "themes/theme_loader.py", "kit/shared/__init__.py", "kit/shared/gh_client.py",
                    "kit/proposer/propose.py", "kit/interfaces/handover_app.py", "scripts/intake.py", "kit/issue_stage/city_intake.py",
                    "kit/issue_stage/issue_screen.py", "kit/interfaces/handover_screen.py"):
            self.assertIn(f"{build_bundle.LIB}/{rel}", archive_names)
        for app in ("common", "hub", "attr_editor", "tex_editor"):   # every catalog, every language
            for lang in build_bundle.supported_languages(REPO_ROOT):
                self.assertIn(f"{build_bundle.LIB}/i18n/catalogs/{app}/{lang}.json", archive_names)

    def test_a_shipped_file_finds_the_scripts_it_calls(self):
        # D9: tex_editor/tone_battle.py shipped but called scripts/retone_textures.py, which did not
        entries = build_bundle.manifest(REPO_ROOT, "macos")
        shipped = {Path(arc).name for _, arc, _ in entries}
        missing = {}
        for src, arc, _ in entries:
            if src.suffix == ".py":
                for name in re.findall(r'"scripts"\s*/\s*"(\w+\.py)"', src.read_text(encoding="utf-8")):
                    if name not in shipped:
                        missing.setdefault(arc, []).append(name)
        self.assertEqual(missing, {})
        self.assertNotIn(f"{build_bundle.LIB}/tex_editor/tone_battle.py", {arc for _, arc, _ in entries})


    def test_the_kit_travels_with_what_its_send_imports(self):
        # step 3 of #85: the editors send through the kit (proposer/propose.py); in the bundle the kit is
        # program/kit/, put on sys.path by runtime.py. Only what the manifest ships is there.
        import subprocess, sys, tempfile
        with tempfile.TemporaryDirectory() as tmp:
            for src, arc, _ in build_bundle.manifest(REPO_ROOT, "macos"):
                if arc.startswith(f"{build_bundle.LIB}/kit/"):
                    target = Path(tmp, arc)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(src.read_bytes())
            kit = Path(tmp, build_bundle.LIB, "kit")
            done = subprocess.run([sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, {str(kit)!r}); "
                                   "from proposer import propose; from interfaces import handover_app; from shared.gh_client import GitHub; "
                                   "from shared import image_head"],
                                  capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)


class TestWorkflowUsesTheScripts(unittest.TestCase):
    def test_the_code_list_reader_imports_from_the_bundle_layout(self):
        # the editors read code lists with scripts/codelists.py; in the bundle it is program/scripts/, which
        # runtime.py puts on sys.path beside program/
        import subprocess, sys, tempfile
        with tempfile.TemporaryDirectory() as tmp:
            program = unpacked(tmp)
            done = subprocess.run([sys.executable, "-I", "-c", f"import sys; sys.path[:0] = [{str(program / 'scripts')!r}, "
                                   f"{str(program)!r}]; import codelists, judge_change"], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_proposal_is_judged_from_the_bundle_alone(self):
        # #106: the editors judge a proposal's commit before they send, with the rows of the city's analysis; the
        # bundle carries what that needs (the standard library only, no XSD files): a change of one building
        # passes, one that leaves the file malformed fails the format row
        import json, subprocess, sys, tempfile
        from tests.support import accounts
        gml = ('<?xml version="1.0" encoding="UTF-8"?><core:CityModel xmlns:core="http://www.opengis.net/citygml/2.0" '
               'xmlns:bldg="http://www.opengis.net/citygml/building/2.0" xmlns:gml="http://www.opengis.net/gml">'
               '<core:cityObjectMember><bldg:Building gml:id="b1"><bldg:storeysAboveGround>{n}</bldg:storeysAboveGround>'
               '</bldg:Building></core:cityObjectMember></core:CityModel>')
        with tempfile.TemporaryDirectory() as tmp:
            program = unpacked(tmp)
            city = Path(tmp, "city")
            (city / "data").mkdir(parents=True)
            (city / "4dcitygml.json").write_text('{"data_dirs": ["data"]}', encoding="utf-8")
            (city / "data" / "t.gml").write_text(gml.format(n=2), encoding="utf-8")
            git = lambda *args: subprocess.run(["git", "-C", str(city), *args], capture_output=True, text=True, check=True).stdout.strip()
            git("init", "-q")
            self.assertTrue(accounts.apply_clone_identity(city, "tester", 1))   # as the editors' clones have it
            git("add", ".")
            git("commit", "-qm", "initial")
            base = git("rev-parse", "HEAD")
            verdicts = {}
            for name, text in (("good", gml.format(n=3)), ("malformed", gml.format(n=3)[:-5])):
                (city / "data" / "t.gml").write_text(text, encoding="utf-8")
                git("commit", "-qam", "Update attributes (Storeys): 2 → 3\n\nBuilding: b1")
                code = (f"import sys, json; sys.modules['lxml'] = sys.modules['xmlschema'] = None; "
                        f"sys.path[:0] = [{str(program / 'scripts')!r}, {str(program)!r}]; import judge_change; "
                        f"rows = judge_change.judge({str(city)!r}, {base!r}, 'HEAD', 'Update building info: Storeys', "
                        "'## Reason and supporting evidence <!--sec:reason-->\\n\\nCounted on site.'); "
                        "print(json.dumps({r['key']: r['status'] for r in rows}))")
                done = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, cwd=tmp)
                self.assertEqual(done.returncode, 0, done.stderr[-2000:])
                verdicts[name] = json.loads(done.stdout)
                git("reset", "-q", "--hard", base)
        self.assertEqual({k: v for k, v in verdicts["good"].items() if v not in ("pass", "na")}, {}, verdicts["good"])
        self.assertEqual(verdicts["malformed"]["schema"], "fail")

    def test_no_inline_zip_logic_remains(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertNotIn("zipfile", text)
        self.assertNotIn("required = [", text)
        self.assertEqual(text.count("scripts/build_bundle.py --flavor windows"), 1)
        self.assertEqual(text.count("scripts/build_bundle.py --flavor macos"), 1)
        self.assertEqual(text.count('"${{ steps.build.outputs.path }}" --flavor windows'), 1)
        self.assertEqual(text.count('"${{ steps.build.outputs.path }}" --flavor macos'), 1)
        self.assertNotIn("citygml-hub-*", text)   # the asset's name comes from build_bundle (its step outputs)
        self.assertIn("--git-smoke", text)                   # the bundled python.exe runs the verifier too

    def test_release_inputs_stay_pinned(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        for marker in ("MINGIT_URL:", "MINGIT_SHA256:", "PYEMBED_URL:", "PYEMBED_SHA256:", "Fetch-Verified"):
            self.assertIn(marker, text)
        self.assertNotIn("releases/latest", text)
        self.assertNotIn("pip install pyinstaller", text)
        self.assertIn("needs: [windows, macos-zip]", text)


if __name__ == "__main__":
    unittest.main()
