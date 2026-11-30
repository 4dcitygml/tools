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
Every git the tests start may use local paths only (GIT_ALLOW_PROTOCOL=file), so a clone or
fetch of a real repository stops at once. Local HTTP servers on 127.0.0.1 keep working.
"""
from __future__ import annotations

import hashlib
import ipaddress
import os
import socket
from pathlib import Path

import pytest

# ---- no network ----
os.environ["GIT_ALLOW_PROTOCOL"] = "file"   # inherited by every git child: https, ssh and git transports are refused
_REACHED: list = []                         # what the running test tried to reach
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
    _REACHED.append(what)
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


@pytest.fixture(autouse=True)
def no_network():
    """Fails the test that reached for the network, whatever its code made of the refusal."""
    yield
    if _REACHED:
        reached = sorted(set(_REACHED))
        _REACHED.clear()
        pytest.fail("the test reached for the network (refused): " + "; ".join(reached), pytrace=False)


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
    changed = sorted(set(k for k in set(before) | set(after) if _digest(before).get(k) != _digest(after).get(k)))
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
