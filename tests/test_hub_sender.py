#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The hub's one sender (tools/hub/sender.py): a round sends every order of the clone, oldest first and one at a time;
an order GitHub did not take stays and is sent by the next round; the worker runs a round when it is woken and at no
other time. No thread, no clock and no GitHub here: each test runs the rounds itself against orders it wrote."""
from __future__ import annotations

import contextlib
import inspect
import io
import unittest

from tests.support import load_app

sender = load_app("hub_sender", "tools/hub/sender.py")


class World:
    """A clone's orders as the editors' Repo.orders gives them, and a send that ends as the test says (`stays`: the
    commits GitHub does not take; `breaks`: the commits whose send raises): as Repo.send_order does, an order that is
    fulfilled is none any more."""

    def __init__(self, *commits: str):
        self.orders = [{"commit": commit} for commit in commits]
        self.stays: set = set()
        self.breaks: set = set()
        self.seen: list = []        # what happened, in order: "awake", a commit whose send ran, "released"

    def send(self, order: dict) -> bool:
        self.seen.append(order["commit"])
        if order["commit"] in self.breaks:
            raise OSError("no room left")
        if order["commit"] in self.stays:
            return False
        self.orders.remove(order)
        return True

    @contextlib.contextmanager
    def awake(self):
        self.seen.append("awake")
        try:
            yield
        finally:
            self.seen.append("released")

    def sent(self) -> list:
        return [what for what in self.seen if what not in ("awake", "released")]

    def sender(self):
        """A sender over these orders whose rounds the test runs itself (no thread is started)."""
        made = sender.Sender(lambda: list(self.orders), self.send, awake=self.awake)
        made._start = lambda: None
        return made

    def round(self) -> None:
        """One round of a sender over these orders, what it prints kept out of the test's output."""
        with contextlib.redirect_stdout(io.StringIO()):
            self.sender().step()

    def left(self) -> list:
        """The commits of the orders that are still orders."""
        return [order["commit"] for order in self.orders]


class TestARound(unittest.TestCase):
    def test_every_order_of_the_clone_is_sent_oldest_first(self):
        w = World("a", "b", "c")
        w.round()
        self.assertEqual(w.sent(), ["a", "b", "c"])

    def test_a_round_that_sent_every_order_left_none(self):
        w = World("a", "b")
        w.round()
        self.assertEqual(w.left(), [])

    def test_the_computer_is_kept_awake_for_each_send_and_released_after_it(self):
        w = World("a", "b")
        w.round()
        self.assertEqual(w.seen, ["awake", "a", "released", "awake", "b", "released"])

    def test_nothing_is_held_when_there_is_nothing_to_send(self):
        w = World()
        w.round()
        self.assertEqual(w.seen, [])


class TestAnOrderGitHubDidNotTake(unittest.TestCase):
    def test_it_does_not_hold_up_the_order_behind_it(self):
        w = World("a", "b")
        w.stays = {"a"}
        w.round()
        self.assertEqual(w.sent(), ["a", "b"])

    def test_it_stays_an_order_after_the_round(self):
        w = World("a", "b")
        w.stays = {"a"}
        w.round()
        self.assertEqual(w.left(), ["a"])

    def test_the_next_round_sends_it_again(self):
        w = World("a")
        w.stays = {"a"}
        w.round()
        w.stays = set()
        w.round()
        self.assertEqual((w.sent(), w.orders), (["a", "a"], []))

    def test_a_send_that_raises_leaves_its_order_and_the_one_behind_it_is_sent(self):
        w = World("a", "b")
        w.breaks = {"a"}
        w.round()
        self.assertEqual((w.sent(), w.left()), (["a", "b"], ["a"]))

    def test_a_send_that_raises_releases_the_computer(self):
        w = World("a")
        w.breaks = {"a"}
        w.round()
        self.assertEqual(w.seen, ["awake", "a", "released"])


class Wakes:
    """The worker's wake-up, stood in for: it is woken `times` times, each at once, and the test ends at the wait after
    the last. `waited` holds what each wait was called with (nothing: there is no limit of time)."""

    class Enough(Exception):
        pass

    def __init__(self, times: int):
        self.times, self.waited = times, []

    def wait(self, *limit) -> bool:
        self.waited.append(limit)
        if len(self.waited) > self.times:
            raise self.Enough
        return True

    def clear(self) -> None:
        pass


class TestTheWorker(unittest.TestCase):
    def worked(self, made, times: int) -> list:
        """The worker of `made`, run here and woken `times` times: what each of its waits was called with."""
        made._wake = wakes = Wakes(times)
        with self.assertRaises(Wakes.Enough), contextlib.redirect_stdout(io.StringIO()):
            made._run()
        return wakes.waited

    def test_it_waits_to_be_woken_with_no_limit_of_time_also_after_a_round_that_left_an_order(self):
        w = World("a")
        w.stays = {"a"}
        self.assertEqual(self.worked(w.sender(), 2), [(), (), ()])

    def test_it_sends_nothing_before_it_is_woken(self):
        w = World("a")
        self.worked(w.sender(), 0)
        self.assertEqual(w.sent(), [])

    def test_it_runs_one_round_for_each_wake(self):
        w = World("a")
        w.stays = {"a"}
        self.worked(w.sender(), 3)
        self.assertEqual(w.sent(), ["a", "a", "a"])

    def test_it_outlives_a_round_that_could_not_read_the_orders_and_tries_again_at_the_next_wake(self):
        w, rounds = World(), []

        def unreadable():
            rounds.append(1)
            raise OSError("no clone")
        self.worked(sender.Sender(unreadable, w.send, awake=w.awake), 2)
        self.assertEqual(len(rounds), 2)

    def test_the_sender_takes_no_wait_and_names_no_time(self):
        self.assertEqual(list(inspect.signature(sender.Sender).parameters), ["orders", "send", "awake"])
        self.assertNotIn("time", vars(sender))

    def test_a_wake_starts_the_one_worker(self):
        started = []
        s = World("a").sender()
        s._start = lambda: started.append(1)
        s.wake()
        self.assertEqual((started, s._wake.is_set()), ([1], True))


if __name__ == "__main__":
    unittest.main()
