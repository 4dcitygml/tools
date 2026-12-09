# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""What a start tidies (tools/hub/older.py): every other version folder's processes are closed (the launcher starts the
newest), and a hub of this version already serving this city is opened instead; what goes is moved to the trash, ours only. Every process
lookup, every ending and every move to the trash goes through fakes: no process is ended, no port is opened and the real
trash is never used here. Removing is silent: no test expects a line for it."""
from __future__ import annotations

import base64
import io
import json
import os
import plistlib
import re
import shutil
import signal
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tests.machine import only_on
from tests.support import TempHome, load_app, runtime

REPO_ROOT = Path(__file__).resolve().parent.parent
hub = load_app("hub_older_app", "tools/hub/app.py")
older = hub.older
RUNNING = "hub-v3.3.0"


class FakeSystem:
    """The operating system as the module sees it: this user's processes, who listens where, what ends."""

    def __init__(self, lines: dict, ports: dict, ends: bool = True, parents: "dict | None" = None):
        self.lines, self.ports, self.ends = dict(lines), ports, ends   # pid -> command line; pid -> ports
        self.parents = parents or {}   # pid -> parent pid (1 when not given)
        self.ran, self.killed = [], []
        self.mdfind = ""   # what Spotlight finds of our icons (None: mdfind failed)
        self.trashed, self.trash_fails = [], set()   # paths asked to go to the trash; names the trash refuses
        self.in_use = set()   # Windows: names the shell's move to the Recycle Bin refuses (in use: a non-zero exit)

    def trash(self, path: Path) -> "str | None":
        self.trashed.append(path)
        if path.name in self.trash_fails:
            return None
        shutil.rmtree(path) if path.is_dir() else path.unlink()   # a fake trash: the item leaves its place
        return ""

    def run(self, cmd: list) -> str:
        self.ran.append(cmd)
        if cmd[0] == "ps":
            return "".join(f"{pid:>6} {self.parents.get(pid, 1):>6} {line}\n" for pid, line in self.lines.items())
        if cmd[0] == "mdfind":
            return self.mdfind
        if cmd[0] == "/usr/bin/trash":
            return self.trash(Path(cmd[1]))
        if cmd[0] == "lsof":
            return "".join(f"p{cmd[3]}\nf5\nn127.0.0.1:{port}\n" for port in self.ports.get(int(cmd[3]), ()))
        if cmd[0] == "taskkill":
            self._end(int(cmd[2]))
            return ""
        if cmd[0] == "tasklist":
            pid = int(cmd[2].split()[-1])
            return f'"python.exe","{pid}","Console","1","10,000 K"\r\n' if pid in self.lines else "INFO: No tasks\r\n"
        script = cmd[-1]
        if "SHFileOperation" in script:   # the path as ps_quote wrote it
            path = Path(re.search(r"::Move\('((?:[^']|'')*)'\)\)$", script)[1].replace("''", "'"))
            return None if path.name in self.in_use else self.trash(path)
        if "Win32_Process" in script:   # base64 of the UTF-8 bytes, as the command asks PowerShell for
            return "".join(f"{pid} {self.parents.get(pid, 1)} {base64.b64encode(line.encode('utf-8')).decode('ascii')}\r\n"
                           for pid, line in self.lines.items())
        if "Get-NetTCPConnection" in script:
            pid = int(script.split("-OwningProcess ")[1].split()[0])
            return "".join(f"{port}\r\n" for port in self.ports.get(pid, ()))
        raise AssertionError(f"unexpected command {cmd}")

    def kill(self, pid: int, sig) -> None:
        if sig == 0:
            if pid not in self.lines:
                raise ProcessLookupError(pid)
            return
        self.killed.append((pid, sig))
        self._end(pid)

    def _end(self, pid: int) -> None:
        if self.ends:
            self.lines.pop(pid, None)


class Base(unittest.TestCase):
    def setUp(self):
        self._home = TempHome()
        self.home = self._home.__enter__()
        self.addCleanup(self._home.__exit__, None, None, None)
        env = patch.dict(os.environ, {"CITYGML_HUB_TAG": RUNNING})
        env.start()
        self.addCleanup(env.stop)
        self.parent = 900001   # this process's parent as tidy sees it: no fake PID below can be it by chance
        parent = patch.object(older.os, "getppid", return_value=self.parent)
        parent.start()
        self.addCleanup(parent.stop)
        self.hubs = runtime.hubs_dir()

    def line(self, tag: str, rel: str = "hub.py", city: "str | None" = None) -> str:
        return f"/usr/bin/python3 {self.hubs / tag / 'program' / rel}" + (f" --city {city}" if city else "")

    def tidy(self, system: FakeSystem, city="4dcitygml/sample-city", windows=False):
        out = io.StringIO()
        with patch.object(runtime, "WINDOWS", windows), redirect_stdout(out):
            url = older.tidy(city, run=system.run, kill=system.kill, wait=lambda s: None)
        return url, out.getvalue().splitlines()


class TestCommands(Base):
    """The operating system's standard means, as the exact command lines built."""

    def test_macos_and_linux(self):
        with patch.object(runtime, "WINDOWS", False):
            self.assertEqual(older.processes_command(), ["ps", "-ww", "-U", str(os.getuid()), "-o", "pid=,ppid=,command="])
            self.assertEqual(older.port_command(4321), ["lsof", "-a", "-p", "4321", "-iTCP", "-sTCP:LISTEN", "-nP", "-Fn"])

    def test_windows(self):
        with patch.object(runtime, "WINDOWS", True):
            self.assertEqual(older.processes_command(), [
                "powershell", "-NoProfile", "-Command", "Get-CimInstance Win32_Process | ForEach-Object { "
                "\"$($_.ProcessId) $($_.ParentProcessId) \" + "
                "[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes([string]$_.CommandLine)) }"])
            self.assertEqual(older.port_command(4321), ["powershell", "-NoProfile", "-Command",
                                                        "(Get-NetTCPConnection -OwningProcess 4321 -State Listen).LocalPort"])

    def test_windows_reads_the_command_lines_as_utf8_and_leaves_out_the_unreadable(self):
        """Another user's command line reads empty (kept: a link of the parent chain, never ours); a profile such as
        C:\\Users\\José still matches."""
        line = '"C:\\Users\\José\\py.exe" C:\\Users\\José\\Documents\\Δεδομένα\\hub.py'
        readable, no_utf8 = (base64.b64encode(raw).decode("ascii") for raw in (line.encode("utf-8"), b"\xff\xfe"))
        answer = f"7 3 {readable}\r\n8 3 \r\n9 3 not base64!\r\n10 3 {no_utf8}\r\nnoise\r\n11 {readable}\r\n"
        with patch.object(runtime, "WINDOWS", True):
            self.assertEqual(older.processes(run=lambda cmd: answer), [(7, 3, line), (8, 3, "")])
        with patch.object(runtime, "WINDOWS", False):
            self.assertEqual(older.processes(run=lambda cmd: "  12     5 /usr/bin/python3 hub.py\n  13     5 \n"),
                             [(12, 5, "/usr/bin/python3 hub.py"), (13, 5, "")])

    def test_a_blank_line_in_the_listing_is_left_out(self):
        """A listing with an empty or all-blank line among good ones still gives the good ones (both platforms)."""
        command = "/usr/bin/python3 hub.py"
        encoded = base64.b64encode(command.encode("utf-8")).decode("ascii")
        for windows, answer in ((False, f"\n  12     5 {command}\n\n   \n  13     5 {command}\n"),
                                (True, f"\r\n12 5 {encoded}\r\n\r\n   \r\n13 5 {encoded}\r\n")):
            with self.subTest(windows=windows), patch.object(runtime, "WINDOWS", windows):
                self.assertEqual(older.processes(run=lambda cmd: answer), [(12, 5, command), (13, 5, command)])

    def test_one_port_or_none(self):
        self.assertEqual(older.port_of(1, run=lambda cmd: "p1\nf5\nn127.0.0.1:8762\nf6\nn[::1]:8762\n"), 8762)
        self.assertEqual(older.port_of(1, run=lambda cmd: "8762\r\n"), 8762)
        for answer in ("", "p1\nf5\nn127.0.0.1:8762\nf6\nn127.0.0.1:8765\n", "lsof: not found"):
            self.assertIsNone(older.port_of(1, run=lambda cmd, a=answer: a), answer)


class TestOurs(Base):
    def test_a_program_of_an_installed_version_in_the_tools_folder(self):
        self.assertEqual(older.version_of(self.line("hub-v3.1.0")), "hub-v3.1.0")
        self.assertEqual(older.version_of(self.line("hub-v3.1.0", "tex_editor/app.py")), "hub-v3.1.0")
        self.assertEqual(older.version_of(self.line("hub-v3.1.0", "attr_editor/app.py")), "hub-v3.1.0")
        self.assertIsNone(older.version_of(self.line("not-a-version")))
        self.assertIsNone(older.version_of(self.line("hub-v3.1.0", "other/app.py")))
        self.assertIsNone(older.version_of("/usr/bin/python3 /elsewhere/citygml-hub/hub-v3.1.0/program/hub.py"))
        self.assertIsNone(older.version_of("python3 -m http.server 8760"))
        with patch.object(runtime, "WINDOWS", True):   # backslashes, quotes and another case of the same folder
            shown = '"C:\\Py\\python.exe" "' + str(self.hubs).replace("/", "\\").upper() + '\\hub-v3.1.0\\program\\hub.py"'
            self.assertEqual(older.version_of(shown), "hub-v3.1.0")

    @only_on("not-windows", "a symbolic link needs a privilege on Windows")
    def test_a_linked_folder_names_the_same_tools_folder_on_either_side(self):
        """The tools folder reached through a link (a moved Documents) and the other process's command line naming
        the real folder, or the reverse, with a space in the path: the same program of the same tools folder."""
        real = self.home / "real docs" / "citygml-tools"
        (real / "citygml-hub" / "hub-v3.1.0" / "program").mkdir(parents=True)
        link = self.home / "linked docs"
        link.symlink_to(real.parent, target_is_directory=True)
        linked = link / "citygml-tools"
        for here, there in ((linked, real), (real, linked)):
            with patch.dict(os.environ, {"CITYGML_TOOLS_DIR": str(here)}):
                line = f"/usr/bin/python3 {there / 'citygml-hub' / 'hub-v3.1.0' / 'program' / 'hub.py'} --city o/r"
                self.assertEqual(older.version_of(line), "hub-v3.1.0", (runtime.hubs_dir(), line))
                self.assertIsNone(older.version_of(line.replace("hub-v3.1.0/", "hub-v3.1.0/x/")), line)


class TestTidy(Base):
    CITY = "4dcitygml/sample-city"

    def test_other_version_folders_close_foreign_stays_and_this_city_is_opened(self):
        system = FakeSystem({
            11: self.line("hub-v3.1.0"),                                   # older, no city on its line
            12: self.line("hub-v3.1.0", "attr_editor/app.py"),             # an editor an older hub started
            13: self.line("hub-v3.2.0", city="4dcitygml/sample-munich-station"),   # older, another city
            20: self.line("hub-v9.0.0", city=self.CITY),                   # another folder, whatever its tag: closed
            21: self.line(RUNNING, city="4dcitygml/sample-newyork-station"),       # this version, another city
            22: self.line(RUNNING, city=self.CITY),                        # this version, this city
            23: "/usr/bin/python3 /elsewhere/citygml-hub/hub-v3.1.0/program/hub.py",   # not the tools folder's
        }, {22: [8762], 21: [8760]})
        url, printed = self.tidy(system)
        self.assertEqual(system.killed, [(pid, signal.SIGTERM) for pid in (11, 12, 13, 20)])
        self.assertEqual(printed, [runtime.tr("hub", "hub.console_closed_older", tag=tag)
                                   for tag in ("hub-v3.1.0", "hub-v3.1.0", "hub-v3.2.0", "hub-v9.0.0")])
        self.assertEqual(url, "http://localhost:8762/")

    def test_by_folder_without_comparing_versions(self):
        """Every tag reads as the same version: another folder still closes, the running folder's other city stays,
        its own city is opened."""
        system = FakeSystem({11: self.line("hub-v3.1.0"), 21: self.line(RUNNING, city="o/other"), 22: self.line(RUNNING, city=self.CITY)},
                            {22: [8762]})
        with patch.object(runtime, "version_tuple", lambda tag: (1, 0, 0) if str(tag).startswith("hub-v") else None):
            url, printed = self.tidy(system)
        self.assertEqual((system.killed, url), ([(11, signal.SIGTERM)], "http://localhost:8762/"))

    def test_nothing_of_this_city_starts_as_usual(self):
        system = FakeSystem({21: self.line(RUNNING, city="4dcitygml/sample-newyork-station")}, {21: [8760]})
        self.assertEqual(self.tidy(system), (None, []))
        self.assertEqual(self.tidy(system, city=None), (None, []))     # started by hand: no city to find
        self.assertEqual(system.killed, [])

    def test_this_process_is_never_ended_nor_opened(self):
        me = os.getpid()
        system = FakeSystem({me: self.line("hub-v3.1.0", city=self.CITY)}, {me: [8760]})
        self.assertEqual(self.tidy(system), (None, []))
        system = FakeSystem({me: self.line(RUNNING, city=self.CITY)}, {me: [8760]})
        self.assertEqual(self.tidy(system), (None, []))
        self.assertEqual(system.killed, [])

    def test_the_ancestors_of_this_process_are_never_ended(self):
        """The parent chain (on Windows the older python waiting for its child after a 3.2.0 restart) is left alone;
        an older version outside the chain still closes."""
        me, parent = os.getpid(), self.parent
        system = FakeSystem({parent: self.line("hub-v3.1.0", city=self.CITY), 900040: self.line("hub-v3.2.0"),
                             900041: self.line("hub-v3.2.0")}, {}, parents={me: parent, parent: 900040, 900040: 1, 900041: 1})
        url, printed = self.tidy(system)
        self.assertEqual((system.killed, printed), ([(900041, signal.SIGTERM)], [runtime.tr("hub", "hub.console_closed_older", tag="hub-v3.2.0")]))

    def test_a_process_that_does_not_end_is_not_said_to_be_closed(self):
        system = FakeSystem({11: self.line("hub-v3.1.0")}, {}, ends=False)
        waited = []   # the fake clock: each wait counts as one second
        with patch.object(runtime, "WINDOWS", False), patch.object(older, "time", SimpleNamespace(monotonic=lambda: len(waited))), \
                redirect_stdout(io.StringIO()) as out:
            older.tidy(self.CITY, run=system.run, kill=system.kill, wait=waited.append)
        self.assertEqual((out.getvalue(), len(waited)), ("", 5))

    def test_the_wait_for_processes_to_end_is_five_seconds_in_all_however_long_a_look_takes(self):
        for look, waits in ((0, 5), (2, 1), (30, 0)):   # seconds one look at a process takes; the waits that fit
            clock, waited = [0], []
            system = FakeSystem({11: self.line("hub-v3.1.0"), 12: self.line("hub-v3.2.0")}, {}, ends=False)

            def kill(pid, sig):
                if sig == 0:
                    clock[0] += look
                system.kill(pid, sig)

            def wait(seconds):
                waited.append(seconds)
                clock[0] += 1
            with patch.object(runtime, "WINDOWS", False), patch.object(older, "time", SimpleNamespace(monotonic=lambda: clock[0])):
                ended = older.end({11: "hub-v3.1.0", 12: "hub-v3.2.0"}, run=system.run, kill=kill, wait=wait)
            self.assertEqual((ended, len(waited)), ([], waits), f"one look takes {look} s")
            self.assertLessEqual(clock[0], 5 + 1 + 2 * look, f"one look takes {look} s: the start was held past the cap")

    def test_windows_ends_by_taskkill(self):
        system = FakeSystem({11: self.line("hub-v3.1.0").replace("/", "\\"), 22: self.line(RUNNING, city=self.CITY)}, {22: [8764]})
        url, printed = self.tidy(system, windows=True)
        self.assertIn(["taskkill", "/PID", "11", "/F"], system.ran)
        self.assertEqual((system.killed, url, len(printed)), ([], "http://localhost:8764/", 1))

    def test_a_hub_run_from_source_tidies_nothing(self):
        with patch.dict(os.environ, {"CITYGML_HUB_TAG": ""}), patch.object(runtime, "running_hub_tag", return_value=None):
            self.assertIsNone(older.tidy(self.CITY, run=lambda cmd: self.fail(f"asked {cmd}")))

    def test_every_new_sentence_is_in_every_language(self):
        for lang in ("en", "ja", "de"):
            self.assertIn("hub-v3.1.0", runtime.tr("hub", "hub.console_closed_older", lang=lang, tag="hub-v3.1.0"), lang)


class TestOlderFolders(Base):
    def folders(self, *names: str) -> None:
        for name in names:
            (self.hubs / name / "program").mkdir(parents=True)

    def remove(self, system: FakeSystem, **kw) -> list:
        with patch.object(runtime, "WINDOWS", False):
            return older.remove_older_folders(run=system.run, **kw)

    def test_older_tag_folders_and_the_flat_layout_go_the_running_newer_and_busy_stay(self):
        self.folders("hub-v1.0.3", "hub-v1.1.0", "hub-v3.1.0", "hub-v3.2.0", RUNNING, "hub-v9.0.0")
        (self.hubs / "program").mkdir()
        (self.hubs / ".release-tag").write_text("hub-v1.0.0", encoding="utf-8")
        (self.hubs / "notes").mkdir()                                  # not a version: stays
        system = FakeSystem({13: self.line("hub-v3.2.0")}, {})        # an older version that did not end
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(self.remove(system), ["hub-v1.0.3", "hub-v1.1.0", "hub-v3.1.0", "program"])
        self.assertEqual(out.getvalue(), "", "removing says nothing")
        self.assertEqual(sorted(p.name for p in self.hubs.iterdir()), ["hub-v3.2.0", RUNNING, "hub-v9.0.0", "notes"])
        self.assertEqual([p.name for p in system.trashed], ["hub-v1.0.3", "hub-v1.1.0", "hub-v3.1.0", "program", ".release-tag"],
                         "what was handed to the trash (nothing deleted otherwise)")

    def test_a_newer_folder_or_one_of_the_same_version_never_goes(self):
        """A newer version another city's "Get it now" fetched meanwhile, or a prerelease of this version, stays."""
        self.folders("hub-v3.2.9", RUNNING, RUNNING + "-rc.1", "hub-v3.3.1", "hub-v3.10.0", "hub-v4.0.0")
        self.assertEqual(self.remove(FakeSystem({}, {})), ["hub-v3.2.9"])
        self.assertEqual(sorted(p.name for p in self.hubs.iterdir()),
                         ["hub-v3.10.0", RUNNING, RUNNING + "-rc.1", "hub-v3.3.1", "hub-v4.0.0"])

    def test_the_flat_layout_still_running_stays(self):
        (self.hubs / "program").mkdir(parents=True)
        (self.hubs / ".release-tag").write_text("hub-v1.0.0", encoding="utf-8")
        system = FakeSystem({11: f"/usr/bin/python3 {self.hubs / 'program' / 'hub.py'}"}, {})
        self.assertEqual(self.remove(system), [])
        self.assertEqual(sorted(p.name for p in self.hubs.iterdir()), [".release-tag", "program"])

    def test_a_folder_in_use_on_windows_stays_for_the_next_start_without_a_line(self):
        self.folders("hub-v3.1.0")
        system = FakeSystem({}, {})
        system.trash_fails = {"hub-v3.1.0"}
        with patch.object(runtime, "WINDOWS", True), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(older.remove_older_folders(run=system.run), [])
        self.assertEqual(([p.name for p in system.trashed], out.getvalue()), (["hub-v3.1.0"], ""))
        self.assertTrue((self.hubs / "hub-v3.1.0" / "program").is_dir())

    def test_a_folder_the_macos_trash_refuses_stays_without_a_line(self):
        self.folders("hub-v3.1.0")
        system = FakeSystem({}, {})
        system.trash_fails = {"hub-v3.1.0"}   # also what a Mac without /usr/bin/trash (before macOS 14) answers
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(self.remove(system), [])
        self.assertEqual(out.getvalue(), "")
        self.assertTrue((self.hubs / "hub-v3.1.0" / "program").is_dir())

    def test_a_hub_run_from_source_removes_nothing(self):
        self.folders("hub-v3.1.0")
        with patch.object(runtime, "running_hub_tag", return_value=None):
            self.assertEqual(older.remove_older_folders(run=lambda cmd: self.fail(f"asked {cmd}")), [])
        self.assertTrue((self.hubs / "hub-v3.1.0").is_dir())

    def test_the_folders_go_only_once_the_new_hub_serves(self):
        events = []

        def serve(*a, started=None, **k):
            events.append("serving")
            started()
        with patch.object(hub.sys, "argv", ["hub", "--city", "o/r", "--no-browser"]), patch.object(hub.older, "tidy", return_value=None), \
                patch.object(hub.runtime, "detect_repo", return_value=None), patch.object(hub.runtime, "saved_clone_for", return_value=None), \
                patch.object(hub, "SESSION", SimpleNamespace(start=lambda root, city: None, hub=None, city="o/r", token=lambda: None)), \
                patch.object(hub.runtime, "free_port", side_effect=lambda port: port), patch.object(hub.runtime, "serve", serve), \
                patch.object(hub.older, "remove_older_folders", lambda: events.append("removed")), \
                patch.object(hub.threading, "Thread", lambda target, args=(), **k: SimpleNamespace(start=lambda: target(*args))), \
                redirect_stdout(io.StringIO()):
            hub.main()
        self.assertEqual(events, ["serving", "removed"])


class TestTokenLeftovers(Base):
    def test_the_sign_in_files_of_older_generations_go_without_a_line(self):
        home, config = runtime.home(), runtime.config_path()
        for path in (home / ".citygml_auth.json", home / ".citygml_git_credentials", config.with_name(config.name + ".v1.bak")):
            path.write_text("{}", encoding="utf-8")
        accounts = hub.accounts
        accounts.save_account("tester", "tok-new", 7)
        old = accounts.account_path("tester")
        old.write_text(json.dumps({"login": "tester", "id": 7, "token": "tok-old"}), encoding="utf-8")   # hub-v1.3 to v1.5's form
        system = FakeSystem({}, {})
        url, printed = self.tidy(system)
        self.assertEqual(printed, [])
        self.assertEqual(system.trashed, [home / ".citygml_auth.json", home / ".citygml_git_credentials",
                                          config.with_name(config.name + ".v1.bak")], "moved to the trash, not deleted")
        for path in (home / ".citygml_auth.json", home / ".citygml_git_credentials", config.with_name(config.name + ".v1.bak")):
            self.assertFalse(path.exists(), path.name)
        self.assertEqual(json.loads(old.read_text(encoding="utf-8")), {"login": "tester", "id": 7})   # the field only
        self.assertEqual(accounts.token_for("tester"), "tok-new")                                    # the store untouched
        self.assertEqual(self.tidy(FakeSystem({}, {})), (None, []))                                  # once
        old.write_text(json.dumps({"login": "tester", "id": 7, "token": "tok-old"}), encoding="utf-8")
        self.assertEqual(self.tidy(FakeSystem({}, {})), (None, []), "a field removed is no file moved to the trash: no line")
        self.assertEqual(json.loads(old.read_text(encoding="utf-8")), {"login": "tester", "id": 7})

    def test_a_credential_store_written_with_cr_lf_goes_a_clean_one_stays(self):
        """hub 1.3.0/1.3.1 on Windows wrote the per-login store with CR LF, which git rejects without a word: it goes to
        the trash like the other leftovers (the person signs in again); nothing repairs it."""
        accounts = hub.accounts
        accounts.save_account("crlf", "tok-a", 7)
        accounts.save_account("clean", "tok-b", 8)
        broken = accounts.credentials_path("crlf")
        broken.write_bytes(accounts.store_line("tok-a").replace("\n", "\r\n").encode("ascii"))
        system = FakeSystem({}, {})
        self.assertEqual(self.tidy(system), (None, []))
        self.assertEqual((system.trashed, broken.exists()), ([broken], False))
        self.assertIsNone(accounts.load_account("crlf"), "the account reads as signed out")
        self.assertEqual(accounts.token_for("clean"), "tok-b")

    def test_the_global_git_configuration_is_never_asked(self):
        with patch.object(runtime, "git", side_effect=AssertionError("git asked")), \
                patch.object(runtime, "git_output", side_effect=AssertionError("git asked")):
            self.assertEqual(self.tidy(FakeSystem({}, {})), (None, []))


class TestOldIcons(Base):
    def icon(self, folder: Path, name: str, version: str, ident: "str | None" = None) -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        app = hub.shortcuts.create_mac_app(folder, name, "4dcitygml/sample-city", sign=False)
        plist = app / "Contents" / "Info.plist"
        info = plistlib.loads(plist.read_bytes())
        info["CFBundleVersion"] = version
        info["CFBundleIdentifier"] = ident or info["CFBundleIdentifier"]
        plist.write_bytes(plistlib.dumps(info))
        return app

    def test_the_icons_hubs_made_before_are_deleted_ours_only(self):
        tools, desk, apps = runtime.tools_dir(), self.home / "Desktop", self.home / "Applications"
        in_tools = self.icon(tools, "Old", "1")                      # found in the tools folder, not by Spotlight
        on_desk = self.icon(desk, "Old", "1")
        new = self.icon(apps, "Sample City", "2")                     # this version's: stays
        foreign = self.icon(tools, "Foreign", "1", ident="com.example.other")
        new_in_tools = self.icon(tools, "Sample City", "2")
        system = FakeSystem({}, {})
        system.mdfind = f"{on_desk}\n{new_in_tools}\n"   # Spotlight's answer to the query: old ones by id and version
        with patch.object(older.sys, "platform", "darwin"):
            url, printed = self.tidy(system)
        self.assertEqual(printed, [], "removing says nothing")
        self.assertEqual(system.trashed, [on_desk, in_tools])
        self.assertEqual([p.exists() for p in (in_tools, on_desk, new, foreign, new_in_tools)], [False, False, True, True, True],
                         "in_tools, on_desk, new, foreign, new_in_tools (a tools folder hit is read, not trusted)")
        self.assertIn(["mdfind", "-onlyin", str(runtime.home()), "kMDItemCFBundleIdentifier == 'org.4dcitygml.launcher.*' && kMDItemVersion == '1.0'"], system.ran)

    def test_a_spotlight_hit_outside_the_tools_folder_is_not_read(self):
        desk = self.home / "Desktop"
        on_desk = self.icon(desk, "Old", "1")
        events = []
        plist = on_desk / "Contents" / "Info.plist"
        real_read = Path.read_bytes
        def read_bytes(path):
            if path == plist:
                events.append("read")
            return real_read(path)
        system = FakeSystem({}, {})
        system.mdfind = f"{on_desk}\n"
        with patch.object(older.sys, "platform", "darwin"), patch.object(Path, "read_bytes", read_bytes):
            gone = older.remove_old_icons(run=system.run)
        self.assertEqual(events, [], "the Desktop icon's Info.plist was read (macOS's access question)")
        self.assertEqual((gone, on_desk.exists()), ([on_desk], False))

    def test_nothing_is_looked_for_outside_macos(self):
        system = FakeSystem({}, {})
        with patch.object(older.sys, "platform", "win32"):
            self.assertEqual(older.remove_old_icons(run=system.run), [])
        self.assertEqual(system.ran, [])


class TestTheStart(Base):
    def test_main_opens_the_running_hub_and_serves_nothing(self):
        opened = []
        with patch.object(hub.sys, "argv", ["hub", "--city", "o/r"]), patch.object(hub.older, "tidy", return_value="http://localhost:8762/"), \
                patch.object(hub.webbrowser, "open", opened.append), \
                patch.object(hub.runtime, "serve", lambda *a, **k: self.fail("served")), redirect_stdout(io.StringIO()):
            hub.main()
        self.assertEqual(opened, ["http://localhost:8762/"])

    def test_old_things_never_stop_the_start(self):
        """tidy and the removal once serving may fail in any way: the start goes on, without a word."""
        events = []

        def serve(*a, started=None, **k):
            events.append("serving")
            started()

        def broken(*a, **k):
            events.append("tried")
            raise RuntimeError("an old thing failed")
        with patch.object(hub.sys, "argv", ["hub", "--city", "o/r", "--no-browser"]), patch.object(hub.older, "tidy", broken), \
                patch.object(hub.runtime, "detect_repo", return_value=None), patch.object(hub.runtime, "saved_clone_for", return_value=None), \
                patch.object(hub, "SESSION", SimpleNamespace(start=lambda root, city: None, hub=None, city="o/r", token=lambda: None)), \
                patch.object(hub.runtime, "free_port", side_effect=lambda port: port), patch.object(hub.runtime, "serve", serve), \
                patch.object(hub.older, "remove_older_folders", broken), \
                patch.object(hub.threading, "Thread", lambda target, args=(), **k: SimpleNamespace(start=lambda: target(*args))), \
                redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            hub.main()
        self.assertEqual((events, out.getvalue(), err.getvalue()), (["tried", "serving", "tried"], "", ""))

    class Exec(BaseException):
        """os.execv never returns: the fake ends main() here."""

    def start(self, rewritten=None, city="o/r", windows=False, run=None):
        """main() up to tidy; rewritten: what ensure_launcher answers (or raises), None for the real one. The os.execv
        calls asked."""
        asked, ensure = [], ({} if rewritten is None else {"side_effect": rewritten} if isinstance(rewritten, BaseException)
                             else {"return_value": rewritten})

        def execv(path, args):
            asked.append((path, args))
            raise self.Exec()
        real = hub.shortcuts.ensure_launcher
        with patch.object(hub.sys, "argv", ["hub", "--no-browser"]), patch.object(hub.runtime, "requested_city", return_value=city), \
                patch.object(hub.shortcuts, "ensure_launcher", **(ensure or {"side_effect": real})), patch.object(hub.os, "execv", execv), \
                patch.object(hub.runtime, "WINDOWS", windows), patch.object(hub.subprocess, "run", run or (lambda cmd: self.fail(cmd))), \
                patch.object(hub.older, "tidy", return_value="http://localhost:8762/"), redirect_stdout(io.StringIO()):
            try:
                hub.main()
            except self.Exec:
                pass
        return asked

    def test_a_rewritten_launcher_starts_the_hub_again_once(self):
        """The real launcher copy: the first start writes it and starts again through it; the second finds it equal."""
        launcher = runtime.launcher_path()
        self.assertEqual(self.start(), [("/bin/bash", ["bash", str(launcher), "o/r"])])
        self.assertTrue(launcher.is_file())
        self.assertEqual(self.start(), [], "equal: no second start")

    def test_on_windows_the_start_command_runs_and_its_code_ends_the_start(self):
        ran = []
        with self.assertRaises(SystemExit) as ended:
            self.start(True, windows=True, run=lambda cmd: ran.append(cmd) or SimpleNamespace(returncode=3))
        with patch.object(hub.runtime, "WINDOWS", True):
            self.assertEqual((ran, ended.exception.code), ([hub.shortcuts.hand_over_command("o/r")], 3))

    def test_on_windows_ctrl_c_while_the_launcher_runs_ends_quietly(self):
        def interrupted(cmd):
            raise KeyboardInterrupt
        with self.assertRaises(SystemExit) as ended, redirect_stderr(io.StringIO()) as err:
            self.start(True, windows=True, run=interrupted)
        self.assertEqual((ended.exception.code, err.getvalue()), (130, ""), "Ctrl+C: exit 130, nothing printed")

    def test_no_new_start_when_equal_without_city_from_source_or_on_oserror(self):
        self.assertEqual(self.start(False), [])
        self.assertEqual(self.start(True, city=None), [])
        self.assertEqual(self.start(OSError("disk full")), [])
        with patch.object(hub.runtime, "running_hub_tag", return_value=None):
            self.assertEqual(self.start(True), [])

    def test_the_launchers_put_the_city_on_the_command_line(self):
        for name, want in (("citygml.sh", 'python3 "$APP" --city "$CITY"'), ("citygml.ps1", "& $py $app --city $City")):
            self.assertIn(want, (REPO_ROOT / "install" / "release" / name).read_text(encoding="utf-8"), name)


class TestAFailedListing(Base):
    """A listing that failed or timed out is no "nothing runs": the start tidies, removes and deletes nothing."""

    def test_a_failed_or_timed_out_command_reads_as_none(self):
        import subprocess
        for outcome in (SimpleNamespace(returncode=1, stdout="12 x\n"), subprocess.TimeoutExpired(["ps"], 15), OSError("no ps")):
            def run(*a, outcome=outcome, **k):
                if isinstance(outcome, BaseException):
                    raise outcome
                return outcome
            with patch.object(older.subprocess, "run", run):
                self.assertIsNone(older._run(["ps"]), outcome)
                self.assertIsNone(older.processes(), outcome)
        with patch.object(older.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=0, stdout=None)):
            self.assertEqual(older._run(["ps"]), "")

    def test_tidy_closes_nothing_and_deletes_no_icon(self):
        tools = runtime.tools_dir()
        icon = tools / "Old.app" / "Contents"
        icon.mkdir(parents=True)
        (icon / "Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": "org.4dcitygml.launcher.x", "CFBundleVersion": "1"}))
        ran = []
        with patch.object(older.sys, "platform", "darwin"), redirect_stdout(io.StringIO()) as out:
            url = older.tidy("4dcitygml/sample-city", run=lambda cmd: ran.append(cmd),
                             kill=lambda *a: self.fail("ended a process"), wait=lambda s: None)
        self.assertEqual((url, out.getvalue(), [c[0] for c in ran]), (None, "", ["ps"]))
        self.assertTrue(icon.is_dir(), "the icon stays")

    def test_no_folder_is_removed(self):
        (self.hubs / "hub-v1.1.0" / "program").mkdir(parents=True)
        self.assertEqual(older.remove_older_folders(run=lambda cmd: None), [])
        self.assertTrue((self.hubs / "hub-v1.1.0").is_dir())

    def test_without_spotlight_only_the_tools_folders_icons_go_silently(self):
        app = runtime.tools_dir() / "Old.app" / "Contents"
        app.mkdir(parents=True)
        (app / "Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": "org.4dcitygml.launcher.x", "CFBundleVersion": "1"}))
        system = FakeSystem({}, {})
        system.mdfind = None   # mdfind failed
        with patch.object(older.sys, "platform", "darwin"), redirect_stdout(io.StringIO()) as out:
            gone = older.remove_old_icons(run=system.run)
        self.assertEqual((out.getvalue(), gone), ("", [app.parent]))
        self.assertNotIn("mdutil", [c[0] for c in system.ran], "Spotlight's state is not asked")


class TestToTrash(Base):
    """One function moves to the trash, and only what is ours (the guard); nothing is deleted."""

    def test_the_commands_macos_and_windows(self):
        folder, lnk, ran = self.hubs / "hub-v3.1.0", runtime.tools_dir() / "it's.lnk", []
        folder.mkdir(parents=True)
        def run(cmd):
            ran.append(cmd)
            return ""
        with patch.object(runtime, "WINDOWS", False):
            self.assertTrue(older.to_trash(folder, run=run))
        with patch.object(runtime, "WINDOWS", True):
            self.assertTrue(older.to_trash(folder, run=run))
            self.assertTrue(older.to_trash(lnk, run=run))
        def windows(quoted):   # the shell's move to the Recycle Bin, declared and called in one script
            return ["powershell", "-NoProfile", "-Command", f"$ErrorActionPreference = 'Stop'; Add-Type -TypeDefinition '{older.RECYCLE}'; "
                    f"exit ([CitygmlRecycle]::Move({quoted}))"]
        self.assertEqual(ran, [["/usr/bin/trash", str(folder)], windows(f"'{folder}'"), windows("'" + str(lnk).replace("'", "''") + "'")])
        for part in ("SHFileOperation(ref Op op)", "op.wFunc = 3;", 'op.pFrom = path + "\\0\\0";', "op.fFlags = 0x0454;",
                     "!= 0 || op.fAnyOperationsAborted ? 1 : 0"):
            self.assertIn(part, older.RECYCLE)   # FO_DELETE; ALLOWUNDO|NOCONFIRMATION|NOERRORUI|SILENT; double-NUL list; failed: 1
        self.assertNotIn("'", older.RECYCLE, "the declaration sits inside a single-quoted PowerShell string")
        self.assertNotIn("~check", "".join(ran[1]))
        self.assertTrue(all(c.isascii() for cmd in ran for c in "".join(cmd).replace(str(folder), "").replace(str(lnk), "")))

    def test_windows_in_use_stays_without_a_line(self):
        folder, lnk = self.hubs / "hub-v3.1.0", runtime.tools_dir() / "Sample City.lnk"
        folder.mkdir(parents=True)
        lnk.write_text("x", encoding="utf-8")
        system = FakeSystem({}, {})
        system.in_use = {folder.name, lnk.name}
        with patch.object(runtime, "WINDOWS", True), redirect_stdout(io.StringIO()) as out:
            moved = [older.to_trash(path, run=system.run) for path in (folder, lnk)]
        self.assertEqual((moved, out.getvalue(), system.trashed), ([False, False], "", []), "in use: refused silently")
        self.assertTrue(folder.is_dir() and lnk.is_file(), "an item in use stays where it was")

    def test_the_running_version_is_refused_whatever_the_caller_passes(self):
        system = FakeSystem({}, {})
        for tag in (RUNNING, RUNNING.upper()):
            mine = self.hubs / tag
            mine.mkdir(parents=True, exist_ok=True)
            for windows in (False, True):
                with patch.object(runtime, "WINDOWS", windows), redirect_stdout(io.StringIO()) as out:
                    self.assertFalse(older.to_trash(mine, run=system.run), (tag, windows))
                self.assertEqual(out.getvalue(), "", (tag, windows))
            shutil.rmtree(mine)
        self.assertEqual((system.ran, system.trashed), ([], []), "the running version was handed to the trash")

    def test_what_is_ours_goes(self):
        tools, home, config = runtime.tools_dir(), runtime.home(), runtime.config_path()
        desk = home / "Desktop" / "Old.app"
        items = [self.hubs / "hub-v1.0.3", self.hubs / "program", self.hubs / ".release-tag", tools / "Old.app",
                 tools / "Sample City.lnk", home / ".citygml_auth.json", home / ".citygml_git_credentials",
                 config.with_name(config.name + ".v1.bak"), desk]
        for path in items:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.mkdir() if path.suffix in ("", ".app") and not path.name.startswith(".") else path.write_text("x", encoding="utf-8")
        system = FakeSystem({}, {})
        system.mdfind = f"{desk}\n"
        with patch.object(older.sys, "platform", "darwin"), patch.object(runtime, "WINDOWS", False), \
                redirect_stdout(io.StringIO()) as out:
            moved = [older.to_trash(path, run=system.run) for path in items]
        self.assertEqual((moved, system.trashed), ([True] * len(items), items))
        self.assertEqual(out.getvalue(), "", "removing says nothing")
        self.assertEqual([p for p in items if p.exists()], [])

    def test_a_path_outside_the_rules_is_refused_even_when_a_caller_passes_it(self):
        tools, home = runtime.tools_dir(), runtime.home()
        self.hubs.mkdir(parents=True, exist_ok=True)
        refused = [home / "Documents" / "notes.txt",          # anywhere else
                   self.hubs / "notes",                        # in citygml-hub, not a version
                   tools / "citygml.sh",                       # in the tools folder, not an icon
                   tools / "sub" / "Old.app",                  # an icon one level down
                   self.hubs / ".." / ".." / "Old.app",        # the tools folder's parent, written to look like it
                   home / ".citygml_auth.json.keep",           # near a fixed name
                   home / "Desktop" / "Other.app"]             # an icon Spotlight did not find
        for path in refused:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x", encoding="utf-8")
        system = FakeSystem({}, {})
        system.mdfind = f"{home / 'Desktop' / 'Old.app'}\n"
        for windows in (False, True):
            with patch.object(older.sys, "platform", "darwin"), patch.object(runtime, "WINDOWS", windows), \
                    redirect_stdout(io.StringIO()) as out:
                moved = [older.to_trash(path, run=system.run) for path in refused]
            self.assertEqual(moved, [False] * len(refused), windows)
            self.assertEqual(out.getvalue(), "", (windows, "the guard refuses without a line"))
        self.assertEqual((system.trashed, [p for p in refused if not p.exists()]), ([], []), "handed to the trash or gone")

    def test_the_removal_sentences_are_gone_from_every_language(self):
        for lang in ("en", "ja", "de"):
            catalog = json.loads((REPO_ROOT / "tools" / "i18n" / "catalogs" / "hub" / f"{lang}.json").read_text(encoding="utf-8"))
            gone = {"hub.console_moved_to_trash", "hub.console_delete_by_hand", "hub.console_icons_not_searched"} & set(catalog)
            self.assertEqual(gone, set(), lang)
