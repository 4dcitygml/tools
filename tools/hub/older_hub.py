# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Closing an older hub that still serves the same clone, and the editors such a hub started.

Hub 3.1.0 and earlier have no stop route, and hubs up to 3.1.0 started each editor as its own process
(on 8765 / 8766, stepping by 2). Nothing is asked of the old program: the process listening on its port
is found and ended by the operating system's standard means (lsof and SIGTERM; on Windows
Get-NetTCPConnection and taskkill), only after its command line shows it is a hub or an editor of
the person's tools folder. Afterwards the port is read again.
"""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import time
import urllib.request
from pathlib import Path

import runtime

EDITOR_PORTS = (8765, 8766)   # where hub 3.1.0 and earlier started the attribute and texture editors
HUB_PROGRAM = r"program/hub\.py"
EDITOR_PROGRAM = r"program/(attr_editor|tex_editor)/app\.py"


def _run(cmd: list) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=15).stdout or ""
    except (OSError, subprocess.SubprocessError):
        return ""


def listener_command(port: int) -> list:
    """The command that prints the PID of the process listening on the port."""
    if runtime.WINDOWS:
        return ["powershell", "-NoProfile", "-Command",
                f"(Get-NetTCPConnection -LocalPort {int(port)} -State Listen).OwningProcess"]
    return ["lsof", "-nP", f"-iTCP:{int(port)}", "-sTCP:LISTEN", "-t"]


def command_line_command(pid: int) -> list:
    """The command that prints a process's command line."""
    if runtime.WINDOWS:
        return ["powershell", "-NoProfile", "-Command",
                f'(Get-CimInstance Win32_Process -Filter "ProcessId={int(pid)}").CommandLine']
    return ["ps", "-o", "command=", "-p", str(int(pid))]


def end_command(pid: int) -> list:
    """Windows: the command that ends the process (a console program has no window to close)."""
    return ["taskkill", "/PID", str(int(pid)), "/F"]


def listener(port: int, run=_run) -> "int | None":
    """The one process listening on the port, else None (none, several, or the answer unreadable)."""
    pids = {int(word) for word in run(listener_command(port)).split() if word.isdigit()}
    return pids.pop() if len(pids) == 1 else None


def runs(command_line: str, program: str) -> bool:
    """Whether a command line runs the program from an installed version in the person's tools folder."""
    line, hubs = command_line.replace("\\", "/"), runtime.hubs_dir().as_posix()
    return re.search(re.escape(hubs) + r"/[^/\"']+/" + program, line, re.IGNORECASE if runtime.WINDOWS else 0) is not None


def ours(port: int, program: str, run=_run) -> "int | None":
    """The PID listening on the port when its command line runs that program of the tools folder (never this process)."""
    pid = listener(port, run)
    if pid is None or pid == os.getpid():
        return None
    return pid if runs(run(command_line_command(pid)), program) else None


def _editor_root(port: int) -> "Path | None":
    """The clone an editor of hub 3.1.0 and earlier serves (it answers /api/repo), else None."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/repo", timeout=1) as r:
            return Path(str(json.loads(r.read().decode("utf-8")).get("root") or "")).resolve()
    except Exception:
        return None


def editor_ports(root, ask=_editor_root, is_open=runtime.port_open, tries: int = 20) -> list:
    """The ports where an editor of this clone still listens (the editors' port search: from each first port, by 2)."""
    root = Path(root).resolve()
    return [port for first in EDITOR_PORTS for port in range(first, first + 2 * tries, 2) if is_open(port) and ask(port) == root]


def close(hub_port: int, root, run=_run, kill=os.kill, is_open=runtime.port_open, editors=None, wait=time.sleep) -> list:
    """End the older hub on hub_port and the editors of this clone, each only when its command line is ours.
    Returns (port, outcome) per port: "closed" (the port is free again), "open" (still listening), "not-ours" (left alone)."""
    found = [(hub_port, HUB_PROGRAM)] + [(port, EDITOR_PROGRAM) for port in (editor_ports(root) if editors is None else editors)]
    ended, outcome = [], []
    for port, program in found:
        pid = ours(port, program, run)
        if pid is None:
            outcome.append((port, "not-ours"))
            continue
        if runtime.WINDOWS:
            run(end_command(pid))
        else:
            try:
                kill(pid, signal.SIGTERM)
            except OSError:
                pass
        ended.append(port)
    for _ in range(25):     # a process takes a moment to end and give its port back
        if not any(is_open(port) for port in ended):
            break
        wait(0.2)
    return outcome + [(port, "open" if is_open(port) else "closed") for port in ended]
