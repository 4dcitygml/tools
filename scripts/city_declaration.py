#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The city declaration, 4dcitygml.json: the one reader (v2.0.0, F1).

Its shape has one owner, schemas/city/4dcitygml.schema.json; every tool asks this module instead of
opening the file. read(repo) reads the working tree, read(repo, rev) the file as committed at a
revision (the analysis reads it at the PR's base). A missing, unreadable or non-object file reads
as the empty declaration; a malformed value reads as absent.

    git show REV:4dcitygml.json | python3 scripts/city_declaration.py   # the data folders, one per line

Standard library and the release tag grammar only: the hub bundle ships both next to the hub
(program/scripts/); the connector reads it from scripts/.
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

FILE = "4dcitygml.json"
SCHEMA = Path(__file__).resolve().parents[1] / "schemas" / "city" / "4dcitygml.schema.json"


def language(value) -> str:
    """A declared `lang` (BCP 47) as a catalog language: its primary subtag, en when there is none."""
    return (value if isinstance(value, str) else "").split("-")[0].strip().lower() or "en"


def localized(value, lang: str) -> "str | None":
    """A per-language value as `name` gives it ({"en": ..., "de": ...}, or one string): the text in lang, else
    the English one, else the first; None when there is none."""
    if isinstance(value, dict):
        value = value.get(lang) or value.get("en") or next(iter(value.values()), None)
    return value if isinstance(value, str) and value.strip() else None


@dataclass(frozen=True)
class Declaration:
    raw: dict = field(default_factory=dict)

    @property
    def repo(self) -> str:
        return str(self.raw.get("repo") or "")

    @property
    def data_dirs(self) -> "list[str]":
        """The declared data folders, relative to the repository root (no leading or trailing /)."""
        dirs = self.raw.get("data_dirs")
        return [d.strip("/") for d in dirs if isinstance(d, str) and d.strip("/")] if isinstance(dirs, list) else []

    @property
    def language(self) -> str:
        return language(self.raw.get("lang"))

    def operator(self, lang: str) -> "str | None":
        """The organisation that runs the city's repository (`operator`, per language as `name`), in lang; None
        when the city does not say or says it in a form that is not read (a text with < > { }: the screens
        put it into their pages and texts as it is)."""
        value = localized(self.raw.get("operator"), lang)
        return value if value and not set(value) & set("<>{}") else None

    @property
    def dialect(self) -> "str | None":
        """The dialect pack the data follows (a folder under dialects/); None for plain CityGML (no pack features)."""
        value = self.raw.get("dialect")
        return value if isinstance(value, str) and value else None

    @property
    def pack(self):
        """The city's dialect pack (dialects/): the one place generic code asks (PLAIN without one)."""
        from dialects import dialect   # the source tree's root; next to the hub in the bundle
        return dialect(self.dialect)

    @property
    def resolved(self) -> dict:
        """The declaration over its pack's defaults: what the city declares wins (X1, Q2/Q3)."""
        pack = self.pack
        return {**{k: v for k, v in (("building_id", pack.building_id), ("crs", pack.crs)) if v}, **self.raw}

    @property
    def crs(self) -> "str | None":
        value = self.resolved.get("crs")
        return str(value) if value else None

    @property
    def logo(self) -> "str | None":
        value = self.raw.get("logo")
        return value if isinstance(value, str) and value else None

    @property
    def min_hub(self) -> "str | None":
        """The oldest hub the city accepts proposals from, as a hub release tag (a prerelease
        too: scripts/release_tags.py), or None."""
        value = str(self.raw.get("min_hub") or "").strip()
        return value if _release_tags().version_key(value, "hub") else None

    @property
    def takes_issues(self) -> bool:
        """Whether the city has moved to the series whose tools send a proposal as an issue
        (ISSUES_FROM): its `min_hub` names that major version or a later one. A city names its
        series by the major version of its `min_hub`; one without names none and is taken for
        the oldest, as every hub takes it (no lower bound), so it has not moved (B1)."""
        required = self.min_hub
        return bool(required) and _release_tags().version_key(required, "hub")[0] >= ISSUES_FROM

    @property
    def proposal_reviewers(self) -> "int | None":
        """How many of the city's staff give their OK before a proposal sent as an issue is
        published; None when the city does not say (the intake's default holds). The one
        value read strictly: ValueError for one that is no number of people, because reading
        it as absent could ask fewer people than the city meant."""
        value = self.raw.get("proposal_reviewers")
        if value is not None and (type(value) is not int or value < 1):
            raise ValueError(f"gives 'proposal_reviewers' as {value!r}, which is not a number of people (1 or more)")
        return value


# The first hub series whose editors and connectors send a proposal as an issue that the city's
# intake takes in; a city of an older series has no intake, and an issue sent there lies unseen.
ISSUES_FROM = 3


def _release_tags():
    try:
        from scripts import release_tags
    except ImportError:   # the hub's source tree puts scripts/ itself on sys.path
        import release_tags
    return release_tags


def parse(raw: "bytes | str | None") -> Declaration:
    try:
        data = json.loads(raw) if raw else {}
    except ValueError:
        data = {}
    return Declaration(data if isinstance(data, dict) else {})


def reviewers(declaration: str) -> "int | None":
    """How many people the city's declaration asks for, in the kit's form (issue_receiving.REVIEWERS): the one
    reader of the entry for the intake's command line and the hub's screen."""
    return parse(declaration).proposal_reviewers


def read(repo=".", rev: "str | None" = None) -> Declaration:
    """The declaration of the working tree, or as committed at rev."""
    if rev:
        try:
            from scripts.repo_git import blob
        except ImportError:   # the hub's source tree puts scripts/ itself on sys.path
            from repo_git import blob
        return parse(blob(repo, rev, FILE))
    try:
        return parse((Path(repo) / FILE).read_bytes())
    except OSError:
        return Declaration()


if __name__ == "__main__":   # ci/city_checkouts.sh: the data folders of the declaration on stdin
    for folder in parse(sys.stdin.buffer.read()).data_dirs:
        print(folder)
