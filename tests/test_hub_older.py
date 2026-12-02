# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""An older hub of the same clone, still running when a newer one starts (G11, G12). Every process lookup and every
ending goes through fakes: no process is ended and no port is opened here."""
from __future__ import annotations

import signal
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tests.support import TempHome, load_app, runtime
from tests.test_screens_js import COMMON, DOM, page_part, run

REPO_ROOT = Path(__file__).resolve().parent.parent
hub = load_app("hub_older_app", "tools/hub/app.py")
older = hub.older_hub


class FakeSystem:
    """The operating system as the module sees it: who listens where, each process's command line, what ends."""

    def __init__(self, listening: dict, lines: dict, ends: bool = True):
        self.listening, self.lines, self.ends = dict(listening), lines, ends   # port -> pid; pid -> command line
        self.ran, self.killed = [], []

    def run(self, cmd: list) -> str:
        self.ran.append(cmd)
        if cmd[0] == "lsof":
            port = int(cmd[2].split(":")[1])
            return f"{self.listening[port]}\n" if port in self.listening else ""
        if cmd[0] == "ps":
            return self.lines.get(int(cmd[-1]), "") + "\n"
        if cmd[0] == "taskkill":
            self._end(int(cmd[2]))
            return ""
        script = cmd[-1]
        if "Get-NetTCPConnection" in script:
            port = int(script.split("-LocalPort ")[1].split()[0])
            return f"{self.listening[port]}\r\n" if port in self.listening else ""
        if "Win32_Process" in script:
            return self.lines.get(int(script.split("ProcessId=")[1].split('"')[0]), "") + "\r\n"
        raise AssertionError(f"unexpected command {cmd}")

    def kill(self, pid: int, sig) -> None:
        self.killed.append((pid, sig))
        self._end(pid)

    def _end(self, pid: int) -> None:
        if self.ends:
            self.listening = {port: p for port, p in self.listening.items() if p != pid}

    def is_open(self, port: int) -> bool:
        return port in self.listening


class TestCommands(unittest.TestCase):
    """The operating system's standard means, as the exact command lines built."""

    def test_macos_and_linux(self):
        with patch.object(runtime, "WINDOWS", False):
            self.assertEqual(older.listener_command(8760), ["lsof", "-nP", "-iTCP:8760", "-sTCP:LISTEN", "-t"])
            self.assertEqual(older.command_line_command(4321), ["ps", "-o", "command=", "-p", "4321"])

    def test_windows(self):
        with patch.object(runtime, "WINDOWS", True):
            self.assertEqual(older.listener_command(8760), ["powershell", "-NoProfile", "-Command",
                                                            "(Get-NetTCPConnection -LocalPort 8760 -State Listen).OwningProcess"])
            self.assertEqual(older.command_line_command(4321), ["powershell", "-NoProfile", "-Command",
                                                                '(Get-CimInstance Win32_Process -Filter "ProcessId=4321").CommandLine'])
        self.assertEqual(older.end_command(4321), ["taskkill", "/PID", "4321", "/F"])

    def test_one_listener_or_none(self):
        self.assertEqual(older.listener(1, run=lambda cmd: "4321\n"), 4321)
        self.assertEqual(older.listener(1, run=lambda cmd: "4321\n4321\n"), 4321)
        for answer in ("", "4321\n999\n", "lsof: not found"):
            self.assertIsNone(older.listener(1, run=lambda cmd: answer), answer)


class TestClosing(unittest.TestCase):
    def setUp(self):
        self._home = TempHome()
        self.home = self._home.__enter__()
        self.hubs = runtime.hubs_dir()
        self.root = self.home / "clone"

    def tearDown(self):
        self._home.__exit__(None, None, None)

    def line(self, rel: str) -> str:
        return f"/usr/bin/python3 {self.hubs / 'hub-v3.1.0' / 'program' / rel} --repo {self.root}"

    def test_the_command_line_must_run_the_tools_folders_program(self):
        self.assertTrue(older.runs(self.line("hub.py"), older.HUB_PROGRAM))
        self.assertTrue(older.runs(self.line("tex_editor/app.py"), older.EDITOR_PROGRAM))
        self.assertFalse(older.runs(self.line("tex_editor/app.py"), older.HUB_PROGRAM))
        self.assertFalse(older.runs("/usr/bin/python3 /elsewhere/citygml-hub/hub-v3.1.0/program/hub.py", older.HUB_PROGRAM))
        self.assertFalse(older.runs("python3 -m http.server 8760", older.HUB_PROGRAM))
        with patch.object(runtime, "WINDOWS", True):   # backslashes, quotes and another case of the same folder
            shown = '"C:\\Py\\python.exe" "' + str(self.hubs).replace("/", "\\").upper() + '\\hub-v3.1.0\\program\\hub.py"'
            self.assertTrue(older.runs(shown, older.HUB_PROGRAM))

    def test_the_hub_and_this_clones_editors_end_and_their_ports_are_free(self):
        system = FakeSystem({101: 11, 103: 13}, {11: self.line("hub.py"), 13: self.line("attr_editor/app.py")})
        with patch.object(runtime, "WINDOWS", False):
            done = older.close(101, self.root, run=system.run, kill=system.kill, is_open=system.is_open, editors=[103],
                               wait=lambda s: self.fail("no wait when the ports are free"))
        self.assertEqual(system.killed, [(11, signal.SIGTERM), (13, signal.SIGTERM)])
        self.assertEqual(done, [(101, "closed"), (103, "closed")])

    def test_a_listener_that_is_not_the_tools_folders_is_left_alone(self):
        system = FakeSystem({101: 11, 103: 13}, {11: "/usr/bin/python3 /elsewhere/program/hub.py", 13: self.line("hub.py")})
        with patch.object(runtime, "WINDOWS", False):
            done = older.close(101, self.root, run=system.run, kill=system.kill, is_open=system.is_open, editors=[103], wait=lambda s: None)
        self.assertEqual(system.killed, [])      # 103 runs the tools folder's hub, not an editor
        self.assertEqual(done, [(101, "not-ours"), (103, "not-ours")])

    def test_this_process_is_never_ended(self):
        system = FakeSystem({101: 11}, {11: self.line("hub.py")})
        with patch.object(older.os, "getpid", return_value=11):
            done = older.close(101, self.root, run=system.run, kill=system.kill, is_open=system.is_open, editors=[], wait=lambda s: None)
        self.assertEqual((system.killed, done), ([], [(101, "not-ours")]))

    def test_a_port_still_listening_after_the_wait_is_named(self):
        system = FakeSystem({101: 11}, {11: self.line("hub.py")}, ends=False)
        waited = []
        with patch.object(runtime, "WINDOWS", False):
            done = older.close(101, self.root, run=system.run, kill=system.kill, is_open=system.is_open, editors=[], wait=waited.append)
        self.assertEqual(done, [(101, "open")])
        self.assertEqual(len(waited), 25)

    def test_windows_ends_by_taskkill(self):
        system = FakeSystem({101: 11}, {11: self.line("hub.py").replace("/", "\\")})
        with patch.object(runtime, "WINDOWS", True):
            done = older.close(101, self.root, run=system.run, kill=system.kill, is_open=system.is_open, editors=[], wait=lambda s: None)
        self.assertEqual(system.killed, [])
        self.assertIn(["taskkill", "/PID", "11", "/F"], system.ran)
        self.assertEqual(done, [(101, "closed")])

    def test_editor_ports_are_the_ones_that_answer_with_this_clone(self):
        answers = {8765: self.root, 8767: self.root / "other", 8770: self.root}
        found = older.editor_ports(self.root, ask=answers.get, is_open=lambda port: port in answers)
        self.assertEqual(found, [8765, 8770])


class TestTheDashboard(unittest.TestCase):
    def setUp(self):
        self._home = TempHome()
        self.home = self._home.__enter__()
        self.root = self.home / "clone"
        self.answer = {}
        self.h = SimpleNamespace(_json=self.answer.update)
        patcher = patch.object(hub, "SESSION", SimpleNamespace(hub=SimpleNamespace(root=self.root)))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(hub.OLDER.clear)

    def tearDown(self):
        self._home.__exit__(None, None, None)

    def test_the_older_hub_is_closed_only_while_it_answers_as_this_clones_hub(self):
        hub.OLDER.update(url="http://localhost:101/", tag="hub-v3.1.0", port=101)
        closed = []
        with patch.object(hub, "running_hub_for", return_value=("http://localhost:101/", "hub-v3.1.0")), \
                patch.object(hub.older_hub, "close", lambda port, root: closed.append((port, root)) or [(port, "closed"), (103, "not-ours")]):
            hub._close_older(self.h, None)
        self.assertEqual(closed, [(101, self.root)])
        self.assertEqual(self.answer["lines"], [runtime.tr("hub", "hub.older_closed", port=101), runtime.tr("hub", "hub.older_not_ours", port=103)])
        self.assertEqual(hub.OLDER, {})

    def test_a_port_that_no_longer_answers_as_this_clones_hub_is_not_touched(self):
        hub.OLDER.update(url="http://localhost:101/", tag="hub-v3.1.0", port=101)
        with patch.object(hub, "running_hub_for", return_value=None), patch.object(hub.runtime, "port_open", return_value=True), \
                patch.object(hub.older_hub, "close", lambda *a: self.fail("nothing is ended")):
            hub._close_older(self.h, None)
        self.assertEqual(self.answer["lines"], [runtime.tr("hub", "hub.older_not_ours", port=101)])

    def test_the_status_names_the_older_hub_until_it_is_gone(self):
        hub.OLDER.update(url="http://localhost:101/", tag="hub-v3.1.0", port=101)
        with patch.object(hub.runtime, "port_open", return_value=True):
            self.assertEqual(hub._older(), {"url": "http://localhost:101/", "tag": "hub-v3.1.0", "port": 101})
        with patch.object(hub.runtime, "port_open", return_value=False):
            self.assertIsNone(hub._older())
        self.assertEqual(hub.OLDER, {})

    def test_the_page_asks_first_and_shows_every_line(self):
        # closeOlder (tools/hub/index.html), run in Node: declined, nothing is closed; accepted, every line the server
        # said, each escaped, then the status again
        out = run(DOM + COMMON + page_part("tools/hub/index.html", "async function closeOlder(", "async function stopTools(") + """
const done = []; let answer = false;
globalThis.confirm = q => { done.push('asked: ' + q); return answer; };
const loadStatus = () => { done.push('status'); };
const base = globalThis.fetch;
globalThis.fetch = (path, o) => { done.push(path); return base(path, o); };
answers['/api/status'] = reply({older: {tag: 'hub-v3.1.0', url: 'u', port: 101}});
answers['/api/older/close'] = reply({ok: true, lines: ['ended <101>', 'gone']});
els.olderResult = element('olderResult'); els.olderResult.hidden = true;
(async () => {
  await closeOlder(); const declined = done.splice(0);
  answer = true; await closeOlder();
  console.log(JSON.stringify({declined, accepted: done, shown: els.olderResult.innerHTML, hidden: els.olderResult.hidden}));
})();""")
        asked = "asked: " + runtime.tr("hub", "hub.older_confirm", lang="en", tag="hub-v3.1.0")
        self.assertEqual(out["declined"], ["/api/status", asked])
        self.assertEqual(out["accepted"], ["/api/status", asked, "/api/older/close", "status"])
        self.assertEqual((out["shown"], out["hidden"]), ("ended &lt;101&gt;<br>gone", False))
        # the status names the older hub: loadStatus's wiring, kept as text (running it needs the whole dashboard)
        self.assertIn("renderOlder(s.older)", (REPO_ROOT / "tools/hub/index.html").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
