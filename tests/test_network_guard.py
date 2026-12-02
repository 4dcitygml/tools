# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The suite's own guard (conftest.py): a refused lookup is reported with the thread and the code that made it, and a
thread a test leaves running is named. No network: the guard refuses the lookup before anything leaves this computer."""
from __future__ import annotations

import socket
import threading

import conftest as guard


def _a_helper_that_looks_up_a_host():
    try:
        socket.getaddrinfo("nowhere.invalid", 443)
    except guard.NetworkReached:
        pass                                            # swallowed, as code that treats a refusal as "offline" does


def test_a_lookup_from_a_helper_thread_is_reported_with_that_thread_and_its_stack():
    helper = threading.Thread(target=_a_helper_that_looks_up_a_host, name="the-helper-that-looks-up")
    helper.start()
    helper.join()
    report = guard._network_report()                   # read and forgotten here, so this test's own teardown passes
    assert "lookup of nowhere.invalid, from the thread the-helper-that-looks-up (daemon=False)" in report, report
    assert "_a_helper_that_looks_up_a_host" in report, report    # the stack names the code that looked up
    assert guard._network_report() == ""


def test_a_thread_left_running_is_named_with_what_it_runs(monkeypatch):
    before = set(threading.enumerate())
    release = threading.Event()
    stray = threading.Thread(target=release.wait, name="the-stray-thread")
    stray.start()
    try:
        monkeypatch.setattr(guard, "LEFT_BEHIND_WAIT", 0)
        report = guard._left_behind_report(before)
    finally:
        release.set()
        stray.join()
    assert "the test left threads running" in report and "the-stray-thread (daemon=False, runs Event.wait)" in report, report
    assert guard._left_behind_report(before) == ""
