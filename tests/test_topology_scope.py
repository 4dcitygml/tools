#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Tests for the per-building first-time topology check decision."""
from __future__ import annotations

import unittest

from scripts.topology_scope import decide
from tests.repos import temp_repo


class TestTopologyScope(unittest.TestCase):
    def setUp(self):
        self.repo = temp_repo(self)
        self.initial = self.commit("initial")

    def commit(self, subject: str, trailer: str = "") -> str:
        """An empty commit: the decision reads the messages only."""
        return self.repo.commit(subject + (f"\n\n{trailer}" if trailer else ""))

    def test_first_attribute_change_runs_baseline_inspection(self):
        head = self.commit("attribute", "Building: bldg-1")
        result = decide(self.repo.root, self.initial, head, False)
        self.assertTrue(result.run)
        self.assertIn("First occurrence", result.reason)

    def test_later_attribute_change_is_not_applicable(self):
        baseline = self.commit("first", "Building: bldg-1")
        head = self.commit("second", "Building: bldg-1")
        result = decide(self.repo.root, baseline, head, False)
        self.assertFalse(result.run)
        self.assertIn("out of scope", result.reason)

    def test_a_change_of_coordinates_always_runs(self):
        baseline = self.commit("first", "Building: bldg-1")
        head = self.commit("geometry", "Building: bldg-1")
        self.assertTrue(decide(self.repo.root, baseline, head, True).run)

    def test_missing_building_trailer_fails_safe(self):
        head = self.commit("no trailer")
        result = decide(self.repo.root, self.initial, head, False)
        self.assertTrue(result.run)
        self.assertIn("safety", result.reason)

    def test_each_building_must_have_prior_baseline(self):
        baseline = self.commit("first", "Building: bldg-1")
        head = self.commit("two buildings", "Building: bldg-1\nBuilding: bldg-2")
        result = decide(self.repo.root, baseline, head, False)
        self.assertTrue(result.run)
        self.assertIn("bldg-2", result.reason)


if __name__ == "__main__":
    unittest.main()
