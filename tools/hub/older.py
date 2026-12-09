# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""What a start tidies. Before it takes a port (tidy): older versions of the tools are closed, the sign-in files of
earlier versions and the icons earlier hubs made (macOS) go to the trash, and a hub of this version already serving this
city is opened instead of a second one. After it serves (remove_older_folders): the folders of older versions go.

Only the operating system is asked (ps / lsof, on Windows Win32_Process / Get-NetTCPConnection); nothing else is
contacted. A process is ours when its command line runs a Python program of an installed version in the person's tools
folder (<tools>/citygml-hub/<tag>/program/: the hub, and the editors older hubs started on their own); its version is
the folder's tag. A hub run from source (no tag) tidies nothing. The folders go only once the new hub serves, so a
version that fails to start leaves the older ones in place. Nothing is deleted: what goes is moved to the trash by
to_trash, and only what it recognises as ours.
"""
from __future__ import annotations

import base64
import json
import os
import plistlib
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

import accounts
import runtime
import shortcuts

tr = runtime.translator("hub")   # server-generated text of the hub in the display language

PROGRAM = r"/([^/\"']+)/program/(?:hub\.py|(?:attr_editor|tex_editor)/app\.py)(?=[\"' ]|$)"
CITY = re.compile(r"(?:^|\s)--city[ =][\"']?([^\s\"']+)")

def _run(cmd: list) -> "str | None":
    """The command's output; None when it failed or timed out (an answer that cannot be read is no "nothing runs")."""
    try:
        r = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace", timeout=15)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout or "" if r.returncode == 0 else None


def processes_command() -> list:
    """The command that prints this user's processes, one per line: the PID, the parent's PID and the command line
    (Windows: base64 of its UTF-8 bytes, ASCII whatever code page the console uses; another user's reads empty)."""
    if runtime.WINDOWS:
        return ["powershell", "-NoProfile", "-Command", "Get-CimInstance Win32_Process | ForEach-Object { "
                "\"$($_.ProcessId) $($_.ParentProcessId) \" + "
                "[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes([string]$_.CommandLine)) }"]
    return ["ps", "-ww", "-U", str(os.getuid()), "-o", "pid=,ppid=,command="]


def processes(run=_run) -> "list | None":
    """[(pid, parent pid, command line)] of this user's processes; an unreadable line is left out. None when failed."""
    listing = run(processes_command())
    if listing is None:
        return None
    found = []
    for line in listing.splitlines():
        pid, ppid, command = (line.split(None, 2) + ["", "", ""])[:3]   # a blank line: no fields, left out
        if not (pid.isdigit() and ppid.isdigit()):
            continue
        if runtime.WINDOWS:
            try:
                command = base64.b64decode(command.strip(), validate=True).decode("utf-8")
            except ValueError:
                continue
        found.append((int(pid), int(ppid), command.strip()))
    return found


def version_of(command_line: str) -> "str | None":
    """The tag of the installed version whose program the command line runs, else None. Both sides are compared
    resolved: a symbolic link (a moved Documents, /var -> /private/var) names the same folder."""
    def same(path: str) -> str:
        return str(Path(path).resolve()).casefold() if runtime.WINDOWS else str(Path(path).resolve())
    line, hubs = command_line.replace("\\", "/"), same(runtime.hubs_dir())
    for found in re.finditer(PROGRAM, line):
        starts = [m.end() for m in re.finditer(r"^|[\"' ]", line[:found.start()])]
        if runtime.version_tuple(found[1]) and any(
                Path(line[s:found.start()]).is_absolute() and same(line[s:found.start()]) == hubs for s in starts):
            return found[1]
    return None


def port_command(pid: int) -> list:
    """The command that prints the TCP ports one process listens on."""
    if runtime.WINDOWS:
        return ["powershell", "-NoProfile", "-Command", f"(Get-NetTCPConnection -OwningProcess {int(pid)} -State Listen).LocalPort"]
    return ["lsof", "-a", "-p", str(int(pid)), "-iTCP", "-sTCP:LISTEN", "-nP", "-Fn"]


def port_of(pid: int, run=_run) -> "int | None":
    """The one port the process listens on, else None (none, several, or the answer unreadable)."""
    ports = {int(m[1]) for m in re.finditer(r"(?:^|:)(\d+)\s*$", run(port_command(pid)) or "", re.M)}
    return ports.pop() if len(ports) == 1 else None


def alive(pid: int, run=_run, kill=os.kill) -> bool:
    if runtime.WINDOWS:
        listing = run(["tasklist", "/FI", f"PID eq {int(pid)}", "/FO", "CSV", "/NH"])
        return listing is None or f'"{int(pid)}"' in listing   # unreadable: counted as still running
    try:
        kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def end(pids: dict, run=_run, kill=os.kill, wait=time.sleep) -> list:
    """End the processes {pid: tag} (SIGTERM; Windows taskkill) and wait for them to end, five seconds in all however
    long each look takes, so one that cannot be ended never holds the start; the PIDs that ended."""
    for pid in pids:
        if runtime.WINDOWS:
            run(["taskkill", "/PID", str(int(pid)), "/F"])
            continue
        try:
            kill(pid, signal.SIGTERM)
        except OSError:
            pass
    until = time.monotonic() + 5   # a process takes a moment to end
    while (left := [pid for pid in pids if alive(pid, run, kill)]) and time.monotonic() < until:
        wait(0.2)
    return [pid for pid in pids if pid not in left]


# Windows: the shell's own move to the Recycle Bin (SHFileOperation, FO_DELETE = 3; flags 0x0454 = FOF_ALLOWUNDO |
# FOF_NOCONFIRMATION | FOF_NOERRORUI | FOF_SILENT; pFrom ends in two NULs): an item in use or not movable fails, no dialog.
RECYCLE = ("using System; using System.Runtime.InteropServices; public static class CitygmlRecycle { "
           "[StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)] struct Op { public IntPtr hwnd; public uint wFunc; "
           "public string pFrom; public string pTo; public ushort fFlags; public bool fAnyOperationsAborted; "
           "public IntPtr hNameMappings; public string lpszProgressTitle; } "
           "[DllImport(\"shell32.dll\", CharSet = CharSet.Unicode)] static extern int SHFileOperation(ref Op op); "
           "public static int Move(string path) { Op op = new Op(); op.wFunc = 3; op.pFrom = path + \"\\0\\0\"; op.fFlags = 0x0454; "
           "return SHFileOperation(ref op) != 0 || op.fAnyOperationsAborted ? 1 : 0; } }")


def to_trash(path: Path, run=_run) -> bool:
    """Move one item of ours to the trash, tried once and silently (macOS /usr/bin/trash; Windows the Recycle Bin);
    True when moved. Ours: in citygml-hub a version tag folder (never the running version's) or the flat layout's
    program/.release-tag, in the tools folder an .app/.lnk, a token_leftovers file, or an icon Spotlight finds. Windows:
    the shell moves it (RECYCLE); an item in use or not movable stays, silently."""
    path = Path(path)
    place, name, tools, hubs = path.parent.resolve(), path.name, runtime.tools_dir().resolve(), runtime.hubs_dir().resolve()
    running = (runtime.running_hub_tag() or "").casefold()
    if not ((place == hubs and ((runtime.version_tuple(name) and name.casefold() != running)
                                or name in ("program", ".release-tag")))
            or (place == tools and path.suffix in (".app", ".lnk"))
            or (place, name) in {(p.parent.resolve(), p.name) for p in token_leftovers()}
            or (sys.platform == "darwin" and path.suffix == ".app" and path in spotlight(run))):
        return False
    if runtime.WINDOWS:
        return run(["powershell", "-NoProfile", "-Command", f"$ErrorActionPreference = 'Stop'; Add-Type -TypeDefinition '{RECYCLE}'; "
                    f"exit ([CitygmlRecycle]::Move({shortcuts.ps_quote(path)}))"]) is not None
    return run(["/usr/bin/trash", str(path)]) is not None


def tidy(city: "str | None", run=_run, kill=os.kill, wait=time.sleep) -> "str | None":
    """Called once at start, before the port is taken. Ours from another version folder (the launcher starts the newest:
    an older one), any city, are closed (a line each); this process's ancestors are left alone; the sign-in files of
    older generations go to the trash, and so do the macOS icons hubs made before (remove_old_icons). Returns the address of a hub of this version
    already serving this city, else None. Nothing is done when the process listing failed."""
    running = runtime.running_hub_tag()
    listed = processes(run) if running else None
    if listed is None:
        return None
    older, same, parent, mine, pid = {}, None, {p: pp for p, pp, _ in listed}, {os.getpid()}, os.getppid()
    while pid and pid not in mine:   # this process's ancestors (on Windows the older python waiting for its child
        mine.add(pid)                # after a 3.2.0 restart) are never closed: they hold no port and end by themselves
        pid = parent.get(pid)
    for pid, _, line in listed:
        tag = version_of(line)
        if pid in mine or not tag:
            continue
        if tag != running:   # the launcher starts the newest: another folder is an older one
            older[pid] = tag
        elif city and (m := CITY.search(line)) and runtime.city_key(m[1]) == runtime.city_key(city):
            same = pid
    for pid in end(older, run, kill, wait):
        print(tr("hub.console_closed_older", tag=older[pid]))
    remove_token_leftovers(run)
    remove_old_icons(run)
    port = port_of(same, run) if same else None
    return f"http://localhost:{port}/" if port else None


def remove_older_folders(run=_run) -> list:
    """Called once the new hub serves (the port is bound; a thread of its own), so a new version that fails to start
    leaves the older ones in place. The folders of older versions go to the trash (to_trash): every tag folder older
    than the running one and the flat layout before hub-v1.2.0 (citygml-hub/program with .release-tag); a newer one
    (another city's "Get it now") and one whose program still runs stay. Returns the names moved; none when the
    process listing failed."""
    running, hubs = runtime.running_hub_tag(), runtime.hubs_dir()
    mine = runtime.version_tuple(running)
    listed = processes(run) if running and hubs.is_dir() else None
    if listed is None:
        return []
    lines = [line.replace("\\", "/") for _, _, line in listed]
    kept = {version_of(line) for line in lines} | {running, "program"}
    flat = (hubs / ".release-tag").is_file() and not any(f"/{hubs.name}/program/" in line for line in lines)
    gone = [f.name for f in sorted(hubs.iterdir()) if f.is_dir() and ((flat and f.name == "program") or (
            f.name not in kept and (runtime.version_tuple(f.name) or mine) < mine)) and to_trash(f, run)]
    if "program" in gone:
        to_trash(hubs / ".release-tag", run)
    return gone


def token_leftovers() -> tuple:
    """The sign-in files older generations left: the whole computer's token, the plain-text credential store, the
    settings backup, and a per-login credential store with a CR (hub 1.3.0/1.3.1 on Windows; git rejects it silently,
    so the person signs in again instead)."""
    home, config, folder = runtime.home(), runtime.config_path(), runtime.auth_dir()
    stores = sorted(folder.glob("*.git-credentials")) if folder.is_dir() else []
    return (home / ".citygml_auth.json", home / ".citygml_git_credentials", config.with_name(config.name + ".v1.bak"),
            *(p for p in stores if _crlf(p)))


def _crlf(path: Path) -> bool:
    try:
        return b"\r" in path.read_bytes()
    except OSError:
        return False


def remove_token_leftovers(run=_run) -> None:
    """The token_leftovers go to the trash (to_trash), and the token field in the account files of hub-v1.3 to v1.5
    is removed (the field only; the file stays). The computer's global git configuration is never touched."""
    [to_trash(path, run) for path in token_leftovers() if path.exists()]
    folder = runtime.auth_dir()
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        data = runtime.read_json(path, default=None)
        if isinstance(data, dict) and "token" in data:
            data.pop("token")
            try:
                accounts._write_private(path, json.dumps(data))
            except OSError:
                pass


def remove_old_icons(run=_run) -> list:
    """macOS: the icons every hub made before (bundle id shortcuts.APP_ID..., version "1.0" / "1") go to the trash
    (to_trash). Spotlight selects them by bundle id and version, so one outside the tools folder is moved without being
    read; the tools folder's own are found by reading their Info.plist. Returns the apps moved."""
    if sys.platform != "darwin":
        return []
    ours = sorted(runtime.tools_dir().glob("*.app"))
    old = sorted(spotlight(run) - set(ours))
    for app in ours:
        try:
            info = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
        except (OSError, ValueError):
            continue
        if str(info.get("CFBundleIdentifier", "")).startswith(shortcuts.APP_ID) and info.get("CFBundleVersion") == "1":
            old.append(app)
    return [app for app in old if to_trash(app, run)]


def spotlight(run=_run) -> set:
    """The icons Spotlight finds in the person's home folder (no other volume) by our bundle id and the old version
    ("1.0"); none when mdfind failed."""
    listing = run(["mdfind", "-onlyin", str(runtime.home()), f"kMDItemCFBundleIdentifier == '{shortcuts.APP_ID}*' && kMDItemVersion == '1.0'"])
    return {Path(p) for p in (listing or "").splitlines() if p.strip()}
