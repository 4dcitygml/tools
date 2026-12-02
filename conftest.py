# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Guards: the test suite must never change the developer's own files, and never reach the network.

Files: snapshots the real settings, account and git files under HOME before the session
and compares them afterwards. A change is reported as a failure and the originals
are put back, so a test that forgot to redirect a path cannot leave a trace on
the computer that runs the tests.

Network: what a test shows must come from its own fixtures, never from a city, a release
list or any other host as it happens to be that day. In this process a name lookup or a
connection that is not to this computer itself (127.0.0.1, ::1, localhost) is refused and
fails the test that made it, even when the code under test swallows the refusal as "offline".
The failure prints the thread and the stack of each refused attempt, so a thread left behind by an
earlier test is named by its own code, not charged silently to the test running at that moment; and
a test that leaves a non-daemon thread or a poller running fails itself, naming the thread.
Children the tests start: every git may use local paths only (GIT_ALLOW_PROTOCOL=file) and never
asks on the terminal (GIT_TERMINAL_PROMPT=0, askpass programs that answer nothing), and every
program that honours the proxy variables (git over http, curl, python's urllib) is sent to a proxy
on this computer that does not exist (127.0.0.1:9), so a child's attempt fails at once instead of
reaching a host. Node children and raw sockets in a python child are not covered by this. In this
process the proxy variables are ignored (urllib.request.getproxies), so the socket guard above
still sees and names every attempt. Local HTTP servers on 127.0.0.1 keep working.

Git configuration: every git the tests start reads no system file (GIT_CONFIG_NOSYSTEM) and, as its
global file, an empty file of the session's own (GIT_CONFIG_GLOBAL), so nothing of this computer's
git configuration (hooks, hooksPath, credential helpers, url rewrites, signing, templates) reaches a
test. A test that needs a global setting points GIT_CONFIG_GLOBAL at a file of its own for its scope;
the session's file must stay empty, and a test that wrote to it fails.
"""
from __future__ import annotations

import hashlib
import ipaddress
import os
import shutil
import socket
import tempfile
import threading
import traceback
import urllib.request
from pathlib import Path

import pytest

# ---- the tests' own git configuration ----
GIT_SESSION_DIR = Path(tempfile.mkdtemp(prefix="tests-git-config-")).resolve()
GIT_SESSION_GLOBAL = GIT_SESSION_DIR / "global-gitconfig"
GIT_SESSION_GLOBAL.write_bytes(b"")


def _isolate_git_config() -> None:
    os.environ["GIT_CONFIG_NOSYSTEM"] = "1"                       # no system file
    os.environ.setdefault("GIT_CONFIG_GLOBAL", str(GIT_SESSION_GLOBAL))   # not HOME's file


os.environ.pop("GIT_CONFIG_GLOBAL", None)   # whatever the shell named, the session's empty file is the global one
_isolate_git_config()


@pytest.fixture(scope="session", autouse=True)
def git_session_dir():
    yield GIT_SESSION_DIR
    shutil.rmtree(GIT_SESSION_DIR, ignore_errors=True)


@pytest.fixture(autouse=True)
def git_config_isolated():
    """Before each test the isolation is in place again (a test may have scrubbed the git variables
    from os.environ); after it, the session's global file must still be empty."""
    _isolate_git_config()
    yield
    _isolate_git_config()
    if GIT_SESSION_GLOBAL.read_bytes():
        GIT_SESSION_GLOBAL.write_bytes(b"")
        pytest.fail("the test wrote a global git setting into the session's shared file; "
                    "point GIT_CONFIG_GLOBAL at a file of the test's own", pytrace=False)


# ---- no network ----
NOWHERE = "http://127.0.0.1:9"              # the discard port: nothing listens, a connection is refused at once
CHILD_ENV = {
    "GIT_ALLOW_PROTOCOL": "file",           # https, ssh and git transports are refused
    "GIT_TERMINAL_PROMPT": "0",             # git never waits for an answer on the terminal
    "GIT_ASKPASS": "false", "SSH_ASKPASS": "false", "GCM_INTERACTIVE": "never",
    "NO_PROXY": "127.0.0.1,localhost,::1", "no_proxy": "127.0.0.1,localhost,::1",
    **{name: NOWHERE for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy")},
}
os.environ.update(CHILD_ENV)                # inherited by every child the tests start
urllib.request.getproxies = lambda: {}      # this process connects directly, where the socket guard sees it
_REACHED: list = []                         # (what, thread, stack) of each refused attempt
_real_connect, _real_connect_ex, _real_getaddrinfo = socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo


class NetworkReached(OSError):
    """A test tried to reach a host other than this computer."""


def _local(host) -> bool:
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    if host in ("", "localhost"):
        return True
    try:
        return ipaddress.ip_address(str(host).split("%")[0]).is_loopback
    except ValueError:
        return False


def _refuse(what: str):
    thread = threading.current_thread()
    _REACHED.append((what, f"{thread.name} (daemon={thread.daemon})", "".join(traceback.format_stack(limit=25)[:-2])))
    raise NetworkReached(f"the test suite must not reach the network: {what}")


def _checked(address) -> None:
    """Only (host, port, ...) addresses are judged: a Unix socket's path is this computer."""
    if isinstance(address, tuple) and address and not _local(address[0]):
        _refuse(f"connection to {address[0]}:{address[1] if len(address) > 1 else ''}")


def _connect(self, address):
    _checked(address)
    return _real_connect(self, address)


def _connect_ex(self, address):
    _checked(address)
    return _real_connect_ex(self, address)


def _getaddrinfo(host, *args, **kwargs):
    """A name is looked up on the network; an address written out is not (its connection is judged)."""
    name = host.decode("ascii", "replace") if isinstance(host, bytes) else host
    if name is not None and not _local(name):
        try:
            ipaddress.ip_address(str(name).split("%")[0])
        except ValueError:
            _refuse(f"lookup of {name}")
    return _real_getaddrinfo(host, *args, **kwargs)


socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo = _connect, _connect_ex, _getaddrinfo

LEFT_BEHIND_WAIT = 5.0      # seconds a thread the test started may take to end after it (a bound, not a pause)


def _poller(thread: threading.Thread) -> bool:
    target = getattr(thread, "_target", None)
    return "poll" in (getattr(target, "__qualname__", "") + " " + thread.name).lower()


def _left_behind(before: set) -> list:
    """The non-daemon threads and pollers the test started that are still running once each was given
    LEFT_BEHIND_WAIT seconds to end."""
    started = [t for t in threading.enumerate() if t not in before and (not t.daemon or _poller(t))]
    for t in started:
        t.join(LEFT_BEHIND_WAIT)
    return [t for t in started if t.is_alive()]


def _thread_name(thread: threading.Thread) -> str:
    target = getattr(thread, "_target", None)
    where = getattr(target, "__qualname__", None) or type(thread).__name__
    return f"{thread.name} ({'poller, ' if _poller(thread) else ''}daemon={thread.daemon}, runs {where})"


def _network_report() -> str:
    """The refused attempts recorded since the last report, each with its thread and stack, once each; and forgets them.
    Empty when there were none."""
    if not _REACHED:
        return ""
    seen = {}
    for what, thread, stack in _REACHED:
        seen.setdefault((what, thread, stack), None)
    _REACHED.clear()
    return "the test reached for the network (refused):\n" + "\n".join(
        f"- {what}, from the thread {thread}:\n{stack}" for what, thread, stack in seen)


def _left_behind_report(before: set) -> str:
    left = _left_behind(before)
    return (f"the test left threads running ({LEFT_BEHIND_WAIT:g} s after its end): "
            + "; ".join(_thread_name(t) for t in left)) if left else ""


@pytest.fixture(autouse=True)
def no_network():
    """Fails the test that reached for the network, whatever its code made of the refusal, with the thread
    and stack of each attempt (one made between two tests is shown at the next, with its own stack); and the test that leaves a non-daemon thread or a poller running."""
    before = set(threading.enumerate())
    yield
    problems = [text for text in (_network_report(), _left_behind_report(before)) if text]
    if problems:
        pytest.fail("\n".join(problems), pytrace=False)


# ---- the developer's own files ----

GUARDED = [
    Path.home() / ".citygml_attr_editor.json",
    Path.home() / ".citygml_attr_editor.json.lock",
    Path.home() / ".citygml_attr_editor.json.v1.bak",   # the settings migration's backup (S18)
    Path.home() / ".citygml_auth.json",
    Path.home() / ".citygml_git_credentials",
    Path.home() / ".gitconfig",
]
GUARDED_DIRS = [Path.home() / ".citygml"]


def _snapshot() -> dict:
    snap = {}
    for p in GUARDED:
        snap[str(p)] = p.read_bytes() if p.is_file() else None
    for d in GUARDED_DIRS:
        if d.is_dir():
            for p in sorted(d.rglob("*")):
                if p.is_file():
                    snap[str(p)] = p.read_bytes()
        else:
            snap[str(d)] = None
    return snap


def _digest(snap: dict) -> dict:
    return {k: (hashlib.sha256(v).hexdigest() if v is not None else None) for k, v in snap.items()}


@pytest.fixture(scope="session", autouse=True)
def home_files_untouched():
    before = _snapshot()
    yield
    after = _snapshot()
    was, now = _digest(before), _digest(after)     # once each: hashing every file per key took seconds at the session's end
    changed = sorted(k for k in set(was) | set(now) if was.get(k) != now.get(k))
    if not changed:
        return
    # put the originals back, then fail loudly
    for k in changed:
        p = Path(k)
        original = before.get(k)
        try:
            if original is None:
                if p.is_file():
                    p.unlink()
                elif p.is_dir() and not any(p.iterdir()):
                    p.rmdir()
            else:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(original)
        except OSError:
            pass
    pytest.fail("the test session changed files under HOME (restored): " + ", ".join(changed))
