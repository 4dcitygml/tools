# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The hub's one sender. An order to send is a branch an editor made for a proposal its checks passed; the one worker
here repeats the kit's send for every order of the clone, oldest first, one at a time for the whole hub: a send closes
what it replaces among the account's open issues, so two at once would close each other's in transit.

Nothing is remembered here, not even within the process, and there is no clock: whether a proposal is there is asked of
GitHub by each send, and an order that is still a branch after a round is sent again by the round of the next wake."""
from __future__ import annotations

import threading

import runtime


class Sender:
    """`orders()` gives the clone's orders, oldest first; `send(order)` repeats the send of one (an order GitHub does not
    hold yet stays an order). `awake` is held while a send runs (the computer does not idle-sleep). A test runs
    `step()` itself."""

    def __init__(self, orders, send, awake=runtime.keep_awake):
        self._orders, self._send, self._awake = orders, send, awake
        self._wake = threading.Event()
        self._starting = threading.Lock()
        self._thread = None

    def wake(self) -> None:
        """There may be an order to send (an editor made one, the hub started, the account was chosen, the list of the
        account's proposals was read and holds one). Returns at once."""
        self._wake.set()
        self._start()

    def _start(self) -> None:
        """The one worker thread, started at the first wake; it ends with the hub, and a send it was cut in is repeated at the next start."""
        with self._starting:
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="citygml-sender", daemon=True)
                self._thread.start()

    def _run(self) -> None:
        """A round for each wake (one for the wakes that came while a round ran), and nothing between them."""
        while self._wake.wait():
            self._wake.clear()
            try:
                self.step()
            except Exception as exc:  # noqa: BLE001 - the sender outlives a round that could not read the orders
                print(f"  the proposals were not sent this time ({type(exc).__name__})")

    def step(self) -> None:
        """One round: every order of the clone, oldest first, each sent once. What it leaves, the next round sends."""
        for order in self._orders():
            try:
                with self._awake():
                    self._send(order)
            except Exception as exc:  # noqa: BLE001 - a send that broke is repeated: the order stays
                print(f"  a proposal was not sent this time ({type(exc).__name__})")
