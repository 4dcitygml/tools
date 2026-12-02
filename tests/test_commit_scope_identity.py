# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""identity-baseline / identity-correction commits in the commit scope gate:
trailers, byte-preserving replacement, manifest reference, tier rule, and the
repository-wide collision check."""
from __future__ import annotations

import json
import os
import unittest
from unittest import mock

from scripts.commit_building_scope import inspect_range
from scripts.provenance_manifest import manifest_ref
from tests.citygml import PLATEAU_CITY, building, city_model, plateau_tile
from tests.repos import temp_repo
from tests.test_bulk_manifest import EXAMPLE

MANIFEST_PATH = "provenance/identity-baseline/53394611-2020-2025.json"


def _tile(members, gml_ids=("g1", "g2")) -> str:
    """A PLATEAU tile whose gml:id is fixed per place: an identity commit changes only the buildingID value."""
    return plateau_tile(members, gml_ids)


def _bin_tile(bins: list) -> str:
    """A CityGML 1.0 tile whose stable ID is the BIN generic attribute (New York's rule)."""
    return city_model(*(building(f"gml_{i}", generic={"BIN": b}, version="1.0") for i, b in enumerate(bins)), version="1.0")


def _manifest(links: list[tuple[str, str, str]]) -> dict:
    m = json.loads(json.dumps(EXAMPLE))
    m["repository"] = "example/13101-example"
    m["evidence"]["links"] = [
        {"from": f, "to": t, "tier": tier, "method": "mutual_best_iou", "iou": 0.97, "centroid_m": 0.2,
         "hausdorff_m": 0.9, "area_ratio": 1.0, "competitor_iou": 0.0, "chain": ["2020", "2025"]}
        for f, t, tier in links]
    m["evidence"]["unlinked"] = []
    return m


class IdentityCommitScopeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = temp_repo(self, city=PLATEAU_CITY)
        self.repo.commit_text(_tile([("13101-bldg-1", "13101", 3), ("13101-bldg-2", "13101", 4)]), "baseline")
        self.base = self.repo.commit("second tile", {"other/far.gml": _tile([("13101-bldg-9", "13101", 1)], ("g9",))})

    def _bin_city(self) -> None:
        """A gen:BIN city instead (the identity checks knew only uro:buildingID: every identity commit of a gml:id
        or gen:BIN city failed as 'bytes changed beyond the buildingID')."""
        self.repo = temp_repo(self, city={"building_id": {"type": "gen:BIN"}})
        self.repo.commit_text(_bin_tile(["101", "102"]), "baseline")
        self.base = self.repo.commit("second tile", {"other/far.gml": _bin_tile(["109"])})

    def _write_manifest(self, links) -> bytes:
        data = (json.dumps(_manifest(links), ensure_ascii=False, indent=1) + "\n").encode("utf-8")
        self.repo.write({MANIFEST_PATH: data})
        return data

    def _identity_commit(self, source: str, target: str, manifest_bytes: bytes, content: str | None = None,
                         kind: str = "identity-baseline", extra: str = "", ref: str | None = None) -> str:
        content = content or _tile([(target if source == "13101-bldg-1" else "13101-bldg-1", "13101", 3),
                                    (target if source == "13101-bldg-2" else "13101-bldg-2", "13101", 4)])
        ref = ref or manifest_ref(MANIFEST_PATH, manifest_bytes)
        message = (f"Unify buildingID {source} -> {target} (2025 edition)\n\nChange-Type: {kind}\n"
                   f"Building-ID-From: {source}\nBuilding-ID-To: {target}\n"
                   f"Identity-Evidence: tier=B;method=mutual_best_iou;iou=0.97;centroid_m=0.2;chain=2020>2025\n"
                   f"Provenance-Manifest: {ref}\n{extra}")
        return self.repo.commit(message, {"tile.gml": content})

    def test_valid_identity_commit_passes(self) -> None:
        data = self._write_manifest([("13101-bldg-1", "13101-bldg-21", "B")])
        head = self._identity_commit("13101-bldg-1", "13101-bldg-21", data)
        results = inspect_range(self.repo.root, self.base, head)
        self.assertEqual([r.errors for r in results], [[]])
        self.assertEqual((results[0].identity_from, results[0].identity_to), ("13101-bldg-1", "13101-bldg-21"))

    def test_target_colliding_with_another_file_is_rejected(self) -> None:
        data = self._write_manifest([("13101-bldg-1", "13101-bldg-9", "B")])
        head = self._identity_commit("13101-bldg-1", "13101-bldg-9", data)
        errors = inspect_range(self.repo.root, self.base, head)[0].errors
        self.assertTrue(any("already exists in the repository (other/far.gml)" in e for e in errors), errors)

    def test_target_freed_by_earlier_commit_is_accepted(self) -> None:
        # 2 -> 22 first frees "2"; then 1 -> 2 may reuse it (dependency-ordered chain).
        data = self._write_manifest([("13101-bldg-2", "13101-bldg-22", "B"), ("13101-bldg-1", "13101-bldg-2", "B")])
        self._identity_commit("13101-bldg-2", "13101-bldg-22", data,
                              content=_tile([("13101-bldg-1", "13101", 3), ("13101-bldg-22", "13101", 4)]))
        head = self._identity_commit("13101-bldg-1", "13101-bldg-2", data,
                                     content=_tile([("13101-bldg-2", "13101", 3), ("13101-bldg-22", "13101", 4)]))
        results = inspect_range(self.repo.root, self.base, head)
        self.assertEqual([r.errors for r in results], [[], []])

    def test_pair_not_in_manifest_or_tier_c_is_rejected(self) -> None:
        data = self._write_manifest([("13101-bldg-1", "13101-bldg-21", "C")])
        head = self._identity_commit("13101-bldg-1", "13101-bldg-21", data)
        errors = inspect_range(self.repo.root, self.base, head)[0].errors
        self.assertTrue(any("tier C" in e for e in errors), errors)
        with mock.patch.dict(os.environ, {"CITYGML_IDENTITY_REVIEW": "true"}):
            self.assertEqual(inspect_range(self.repo.root, self.base, head)[0].errors, [])

    def test_pair_missing_from_manifest_is_rejected(self) -> None:
        data = self._write_manifest([("13101-bldg-1", "13101-bldg-99", "B")])
        head = self._identity_commit("13101-bldg-1", "13101-bldg-21", data)
        errors = inspect_range(self.repo.root, self.base, head)[0].errors
        self.assertTrue(any("not listed in the manifest" in e for e in errors), errors)

    def test_identity_commit_without_gml_change_is_rejected(self) -> None:
        data = self._write_manifest([("13101-bldg-1", "13101-bldg-21", "B")])
        head = self.repo.commit("Add manifest only\n\nChange-Type: identity-baseline\n"
                                "Building-ID-From: 13101-bldg-1\nBuilding-ID-To: 13101-bldg-21\n"
                                f"Provenance-Manifest: {manifest_ref(MANIFEST_PATH, data)}\n")
        errors = inspect_range(self.repo.root, self.base, head)[0].errors
        self.assertTrue(any("no CityGML change" in e for e in errors), errors)

    def test_manifest_digest_is_enforced(self) -> None:
        data = self._write_manifest([("13101-bldg-1", "13101-bldg-21", "B")])
        head = self._identity_commit("13101-bldg-1", "13101-bldg-21", data, ref=f"{MANIFEST_PATH}@sha256:{'0' * 64}")
        errors = inspect_range(self.repo.root, self.base, head)[0].errors
        self.assertTrue(any("does not match the digest" in e for e in errors), errors)

    def test_byte_preservation_is_enforced(self) -> None:
        # in a PLATEAU city: a value changed beside the buildingID
        data = self._write_manifest([("13101-bldg-1", "13101-bldg-21", "B")])
        head = self._identity_commit("13101-bldg-1", "13101-bldg-21", data,
                                     content=_tile([("13101-bldg-21", "13101", 7), ("13101-bldg-2", "13101", 4)]))
        errors = inspect_range(self.repo.root, self.base, head)[0].errors
        self.assertTrue(any("byte-preserving" in e for e in errors), errors)
        # in a gen:BIN city: the gml:id changed beside the BIN (the bulk manifest schema still names PLATEAU IDs;
        # the commit is checked up to the byte rule, which runs before the manifest's own checks)
        self._bin_city()
        data = self._write_manifest([("101", "121", "B")])
        changed = _bin_tile(["121", "102"]).replace('gml:id="gml_0"', 'gml:id="gml_X"')
        head = self._identity_commit("101", "121", data, content=changed)
        errors = inspect_range(self.repo.root, self.base, head)[0].errors
        self.assertTrue(any("bytes changed beyond" in e for e in errors), errors)

    def test_identity_correction_requires_corrects_trailer(self) -> None:
        data = self._write_manifest([("13101-bldg-1", "13101-bldg-21", "B")])
        manifest = json.loads(data); manifest["kind"] = "identity-correction"
        data = (json.dumps(manifest) + "\n").encode("utf-8")
        self.repo.write({MANIFEST_PATH: data})
        head = self._identity_commit("13101-bldg-1", "13101-bldg-21", data, kind="identity-correction")
        errors = inspect_range(self.repo.root, self.base, head)[0].errors
        self.assertTrue(any("Corrects:" in e for e in errors), errors)
        head = self._identity_commit("13101-bldg-2", "13101-bldg-22", data, kind="identity-correction",
                                     extra=f"Corrects: {self.base}\n")
        results = inspect_range(self.repo.root, self.base, head)
        self.assertTrue(any("not listed in the manifest" in e for r in results for e in r.errors))

    def test_manifest_changed_after_the_commits_is_rejected(self) -> None:
        data = self._write_manifest([("13101-bldg-1", "13101-bldg-21", "B")])
        self._identity_commit("13101-bldg-1", "13101-bldg-21", data)
        # a later commit rewrites the manifest (same path) -> head digest no longer matches the trailers
        head = self.repo.commit("Touch manifest",
                                {MANIFEST_PATH: json.dumps(_manifest([("13101-bldg-1", "13101-bldg-21", "A")])) + "\n"})
        errors = [e for r in inspect_range(self.repo.root, self.base, head) for e in r.errors]
        self.assertTrue(any("changed after the commits" in e for e in errors), errors)

    def test_foreign_commit_is_flagged_on_itself(self) -> None:
        data = self._write_manifest([("13101-bldg-1", "13101-bldg-21", "B")])
        self._identity_commit("13101-bldg-1", "13101-bldg-21", data)
        head = self.repo.commit_text(_tile([("13101-bldg-21", "13101", 3), ("13101-bldg-2", "13101", 9)]),
                                     "Sneak a value change\n\nBuilding: 13101-bldg-2\n")
        results = inspect_range(self.repo.root, self.base, head)
        self.assertEqual(results[0].errors, [])  # the identity commit itself is fine
        self.assertTrue(any("does not belong in an identity PR" in e for e in results[-1].errors), results[-1].errors)

    def test_repository_ids_are_the_citys_own(self) -> None:
        # lifecycle and identity uniqueness read these: a gen:BIN city had none, so every lifecycle commit failed
        from scripts.building_identity import IdentityRule
        from scripts.commit_building_scope import _repository_building_ids
        self._bin_city()
        ids = _repository_building_ids(self.repo.root, self.base, IdentityRule("gen:BIN"))
        self.assertEqual(ids, {"101": ["tile.gml"], "102": ["tile.gml"], "109": ["other/far.gml"]})


if __name__ == "__main__":
    unittest.main()
