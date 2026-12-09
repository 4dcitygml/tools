# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Windows commands a person types read the same in cmd.exe and in PowerShell (the city's Start menu entry runs
hand_over_command, not the shown command: tests/test_shortcuts.py),
and the shipped Windows scripts are ASCII (Windows PowerShell 5.1 reads a BOM-less .ps1 in the ANSI
code page: on a Windows whose ANSI code page is not UTF-8, a UTF-8 "..." character printed as mojibake). Read-only: no command runs but `git ls-files`."""
from __future__ import annotations

import re
import unittest
from pathlib import PureWindowsPath
from unittest.mock import patch

from tests.repos import git
from tests.support import REPO_ROOT, load_app

sc = load_app("shortcuts_windows_commands", "tools/shortcuts.py")

PREFIX = "powershell -NoProfile -ExecutionPolicy Bypass "
EVERYWHERE = "$`%!^"   # PowerShell expands $ and ` even inside "..."; cmd expands %VAR% (and !VAR!), ^ escapes
OUTSIDE_QUOTES = "&|<>(){};@,'\u2018\u2019\u201a\u201b"   # cmd operators and PowerShell syntax


def differences(command: str) -> list:
    """What cmd.exe and PowerShell would read differently in a command line, as readable problems."""
    line = re.sub(r"<Documents>", r"C:\\Users\\a b\\Documents", command)
    line = re.sub(r"<[^<>]+>", "x", line)   # placeholders such as <owner>/<repo>
    problems = [] if line.startswith(PREFIX) else [f"does not start with {PREFIX!r}"]
    problems += [f"{c!r} anywhere" for c in EVERYWHERE if c in line]
    if line.count('"') % 2:
        problems.append("an unpaired double quote")
    outside = "".join(line.split('"')[0::2])
    problems += [f"{c!r} outside double quotes" for c in OUTSIDE_QUOTES if c in outside]
    return problems


class TestCommandsReadTheSameInBothShells(unittest.TestCase):
    def test_the_checker_catches_the_old_one_line_command(self):
        old = "& ([scriptblock]::Create((irm https://example.invalid/citygml.ps1))) <owner/repo>"
        self.assertTrue(differences(old))
        self.assertIn("'$' anywhere", differences(PREFIX + '-File "$env:USERPROFILE\\x.ps1" o/r'))

    def test_the_readme_start_command(self):
        text = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        found = re.findall(r"`(powershell [^`]+)`", text)
        self.assertTrue(found, "README.md shows no Windows start command")
        for command in found:
            self.assertEqual(differences(command), [], command)

    def test_the_one_line_command_in_the_bootstrap_header(self):
        text = (REPO_ROOT / "install" / "citygml.ps1").read_text(encoding="utf-8")
        found = re.findall(r"^#\s+(powershell .+)$", text, re.M)
        self.assertEqual(len(found), 1, "install/citygml.ps1 names the one-line command once")
        self.assertEqual(differences(found[0]), [], found[0])
        self.assertIn("install-v1/install/citygml.ps1", found[0])

    def test_the_release_build_runs_the_one_line_command_as_documented_in_both_shells(self):
        # .github/workflows/release-hub.yml runs the one-line command from cmd.exe (the line alone in a
        # .cmd file, written from a PowerShell here-string) and from Windows PowerShell, in one step. Each
        # line must be the documented one with only the URL ($base: the step's loopback server, no request
        # to GitHub) and the city put in.
        header = re.findall(r"^#\s+(powershell .+)$", (REPO_ROOT / "install" / "citygml.ps1").read_text(encoding="utf-8"), re.M)[0]
        documented_url = re.search(r"\(irm ([^)]+)\)", header).group(1)
        workflow = (REPO_ROOT / ".github" / "workflows" / "release-hub.yml").read_text(encoding="utf-8")
        steps = [s for s in workflow.split("\n      - ") if "cmd.exe /d /c" in s]
        self.assertEqual(len(steps), 1, "release-hub.yml: one step runs the one-line command through cmd.exe /d /c")
        step = steps[0]
        self.assertRegex(step, r"(?m)^\s+shell: powershell$", "the one-line command step must be shell: powershell")
        cmd_text = re.search(r'@"\n(.*?)\n\s*"@', step, re.S)
        self.assertIsNotNone(cmd_text, "no @\"...\"@ here-string with the .cmd file's text in the one-line command step")
        cmd_lines = cmd_text.group(1).strip().splitlines()
        self.assertEqual(len(cmd_lines), 1, f"the .cmd file must hold the command line alone, not {cmd_lines}")
        run_lines = re.findall(r'^\s+\$\w+ = (powershell -NoProfile .*)$', step, re.M)
        self.assertEqual(len(run_lines), 1, "one line runs the one-line command in Windows PowerShell")
        for shell, line in (("cmd.exe", cmd_lines[0].strip()), ("Windows PowerShell", run_lines[0])):
            command = re.match(r'powershell [^"]*"[^"]*"', line)
            self.assertIsNotNone(command, f"{shell}: no quoted -Command in the workflow's line: {line}")
            command = command.group(0)
            url = re.search(r"\(irm ([^)]+)\)", command)
            self.assertIsNotNone(url, f"{shell}: no (irm <url>) in the workflow's line: {command}")
            self.assertEqual(url.group(1), "$base/citygml.ps1", f"{shell}: irm must read the step's loopback server")
            city = re.search(r'\)\)\) (\S+)"$', command)
            self.assertIsNotNone(city, f"{shell}: no city after the scriptblock in: {command}")
            restored = command.replace(url.group(1), documented_url).replace(city.group(1), "<owner/repo>")
            self.assertEqual(restored, header, f"{shell}: the workflow's one-line command differs from install/citygml.ps1's header")
        expanded = cmd_lines[0].replace("$base", "http://127.0.0.1:1")
        self.assertEqual([c for c in "%!^" if c in expanded], [],
                         "the .cmd line holds % ! or ^: a batch file and an interactive prompt would read it differently")

    def test_the_start_command_the_hub_shows(self):
        launcher = PureWindowsPath("C:\\Users\\Jos\u00e9 O'Brien\\Documents\\citygml-tools\\citygml.ps1")
        with patch.object(sc.runtime, "WINDOWS", True), patch.object(sc.runtime, "launcher_path", lambda: launcher):
            command = sc.start_command("4dcitygml/sample-city")
            ran = sc.hand_over_command("4dcitygml/sample-city")
        self.assertEqual(command, PREFIX + f'-File "{launcher}" "4dcitygml/sample-city"')
        self.assertEqual(differences(command), [], command)
        self.assertEqual(ran[:4], PREFIX.split(), "the command the hub runs starts as the shown one")
        self.assertIn(sc.ps_quote(launcher), ran[-1], "and runs the same launcher")
        self.assertIn("'4dcitygml/sample-city' -FromCopy", ran[-1], "for the same city, as a start from the file")


class TestFetchModeFailure(unittest.TestCase):
    def test_a_failed_fetch_ends_with_1_and_the_sentence_on_stderr(self):
        # runtime.fetch_latest_hub shows stderr's last line: the sentence, not PowerShell's error record around a throw
        text = (REPO_ROOT / "install" / "release" / "citygml.ps1").read_text(encoding="utf-8")
        block = re.search(r"(?ms)^if \(\$FetchLatest\) \{\n(.*?)^\}", text)
        self.assertIsNotNone(block, "install/release/citygml.ps1: no 'if ($FetchLatest) {' block at the line start")
        self.assertIn("try { $tag = Install-Latest } catch { [Console]::Error.WriteLine($_.Exception.Message); exit 1 }",
                      block.group(1), "fetch mode must catch Install-Latest's throw, write its message to stderr, exit 1")


class TestWindowsScriptsAreAscii(unittest.TestCase):
    def test_no_byte_outside_ascii(self):
        # the repository's own files only: a local copy git does not track is not shipped
        scripts = sorted(REPO_ROOT / rel for rel in git(REPO_ROOT, "ls-files", "--", "*.ps1", "*.cmd", "*.bat").splitlines())
        self.assertIn(REPO_ROOT / "install" / "release" / "citygml.ps1", scripts)
        for path in scripts:
            for number, line in enumerate(path.read_bytes().splitlines(), 1):
                column = next((i for i, b in enumerate(line, 1) if b > 0x7F), None)
                self.assertIsNone(column, f"{path.relative_to(REPO_ROOT)}:{number}:{column}: a non-ASCII byte; "
                                          "Windows PowerShell 5.1 reads a BOM-less script in the ANSI code page")


if __name__ == "__main__":
    unittest.main()
