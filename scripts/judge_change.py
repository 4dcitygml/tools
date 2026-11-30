#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""How a change is judged: which rows apply to it, and how each is judged (#106).

The one owner for every place that judges a proposal: the run on its issue, which is the gate
(#115; scripts/intake.py `run judge` hands `judge()` into the kit's run), the proposer's tools
before they send (the editors' send_proposal, the 3DCityDB connector: `judge()`), the city's
intake when a person takes a proposal up (scripts/intake.py), and the analysis of a pull request
the city opens by hand (ci/pr_analysis_main.sh and ci/topology_gate.sh call the commands below).
It judges a checked-out tree of a commit against its base commit, with the proposal's title and
text, and records every row in the report's own form (scripts/gate_result.py: one result per
row, the comments under out/).

Every place judges by the same rules; the place decides what it can run:

  a person's computer   the rows of JUDGED, from the commit alone: reason, commit-scope,
                        scope-reproducibility, file-scope, schema (well-formedness only),
                        minimal-diff, texture, structure, code-list, plausibility, model.
                        Not judged there, to keep the checks light: the XSD part of schema (a
                        package), topology (the val3dity toolchain) and reproduction.
  the run on an issue   every row: the place says so by handing in its toolchain (TOOLCHAIN).
                        The XSD part and topology run; a row that should run and cannot is an
                        error, which refuses as a failed row does (gate_result.BLOCKS), never a
                        pass. reproduction is not applicable unless the change is a
                        manifest-backed bulk (one rule for every place, in `analyse`); such a change
                        is reproduced only on a pull request the city opens, so on an issue its
                        row is an error.
  a pull request        every row, with what only a pull request has (below); the wrapper sets
                        the toolchain up between the two commands, and the driver reproduces a
                        bulk change (the network).

What the pull request knows and a proposal before it is published does not:
  labels        texture-override (texture: an overwritten image passes), identity-review
                (commit-scope: identity kinds), tooling (file-scope: .github changes). Before
                publication there are none: each row judges as if its label were absent.
  live base     the pull request is judged against the base GitHub holds when the analysis runs
                (main at that moment); before publication, against the commit the proposal was
                built on. The verdicts agree while main has not moved in the files concerned.
  pin check     a change of the declaration's `tools` pin is checked against the tools tags with
                `git ls-remote` (the network), at both places.
  preview link  model: PREVIEW_BASE_URL only names where the preview is served.

    python3 scripts/judge_change.py --event EVENT --repo . --run "$CITYGML_RUN" --facts FILE   # the analysis
    python3 scripts/judge_change.py --event EVENT --repo . --topology                          # its topology step

Standard library only; the rows' scripts run as the analysis runs them, each in a process of
its own, in the tree (several read files of the working tree, not only git).
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import posixpath
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import city_declaration, diff_citygml, gate_result, pr_markers, repo_git  # noqa: E402
from scripts.commit_building_scope import BASE_UPDATE  # noqa: E402
from scripts.texture_check import is_image  # noqa: E402

SCRIPTS = ROOT / "scripts"
# The rows judged at every place, in the report's order; the others need the run on an issue or a pull request.
JUDGED = tuple(row.key for row in gate_result.ROWS if row.key not in ("reproduction", "topology"))
# The commands of the val3dity toolchain, by the names scripts/val3dity_gate.py reads them under.
TOOLCHAIN = ("CITYGML_TOOLS", "VAL3DITY_CMD")
# The comment a row's findings are shown in (out/<file>), as the analysis posts it.
COMMENTS = {"commit-scope": "commit-scope.md", "minimal-diff": "lint.md", "structure": "citygml_lint.md",
            "code-list": "plausibility_lint.md", "plausibility": "plausibility_lint.md", "topology": "val3dity.md"}
# What a proposal sent as an issue is told when a commit of it carries a Change-Type: those kinds are the city's own work.
OWN_WORK = ("::error::A change of the kind {kinds} is made by the city itself, not sent as a proposal. "
            "If you think this one is needed, tell the city on the issue page.")
# What the run on an issue says under a row that could not be judged and gave no reason of its own.
COULD_NOT_RUN = "This check could not be run; that is not a problem in the data."
ANNOTATION = re.compile(r"^::(error|warning|notice)::(.*)$")
# The content of an imageURI element, found in the bytes of a .gml (no XML is parsed: the tiles of a city are large):
# text and CDATA sections up to the next tag. A reference inside an XML comment is found too, which errs on the safe
# side: an image is kept, its removal is refused.
IMAGE_URI = re.compile(rb"imageURI>((?:[^<]|<!\[CDATA\[.*?\]\]>)*)<", re.DOTALL)
_CONTENT = re.compile(r"<!\[CDATA\[(.*?)\]\]>|([^<]+)", re.DOTALL)
_ENTITY = re.compile(r"&(?:#x([0-9a-fA-F]{1,6})|#([0-9]{1,7})|(amp|lt|gt|quot|apos));")
_NAMED = {"amp": "&", "lt": "<", "gt": ">", "quot": '"', "apos": "'"}


def image_references(data: bytes) -> set:
    """The values of the imageURI elements of a .gml's bytes, as an XML reader would read them: character
    references (`&#97;`, `&#x61;`) and the predefined entities are decoded, a CDATA section is taken as it stands."""
    def decoded(entity) -> str:
        hexed, number, named = entity.groups()
        try:
            return _NAMED[named] if named else chr(int(hexed, 16) if hexed else int(number))
        except (ValueError, OverflowError):
            return entity.group(0)
    found = set()
    for content in IMAGE_URI.findall(data):
        parts = _CONTENT.findall(content.decode("utf-8", "replace"))
        found.add("".join(cdata if cdata else _ENTITY.sub(decoded, text) for cdata, text in parts).strip())
    return found


class Stop(Exception):
    """A step the analysis cannot go on without failed (the driver's hard steps): its exit code."""

    def __init__(self, code: int):
        super().__init__(code)
        self.code = code or 1


def _jq_raw(value) -> str:
    """A value as `jq -r` prints it."""
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    return json.dumps(value, ensure_ascii=False, indent=2 if isinstance(value, (dict, list)) else None)


def _jq_text(value) -> str:
    """A value as jq's string interpolation writes it."""
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _jq_length(value) -> int:
    if value is None:
        return 0
    if isinstance(value, bool):
        raise ValueError("boolean has no length")
    if isinstance(value, (int, float)):
        return abs(int(value))
    return len(value)


class Analysis:
    """One judging of a commit: the rows' results under run/gates, their comments under out/.

    tree: the folder that holds the commit's files, where the rows run; workspace: the repository the scripts
    and the analysis' own git calls are given (the analysis' GITHUB_WORKSPACE, the city's intake: its bare
    clone), else the tree; echo: the rows' output goes to this
    process' stdout and stderr, as in the analysis log (else it is only kept for the messages);
    toolchain: the commands of the run on an issue (TOOLCHAIN), which make every row judged
    here; None at every other place. as_proposal: the commit is a proposal sent as an issue (the
    run, which says so by its toolchain, and the city's intake, which asks): a Change-Type is the
    city's own work and refuses it."""

    def __init__(self, tree, run, out, pr: dict, *, workspace=None, preview_base: str = "",
                 github_output: "str | None" = None, echo: bool = True, toolchain: "dict | None" = None,
                 as_proposal: bool = False):
        self.tree, self.run, self.out = Path(tree), Path(run), Path(out)
        self.workspace = str(workspace or tree)
        self.event = self.run / "event.json" if "event" not in pr else Path(pr["event"])
        self.pr = pr["pull_request"]
        self.base = _jq_raw((self.pr.get("base") or {}).get("sha"))
        self.head = _jq_raw((self.pr.get("head") or {}).get("sha"))
        self.labels = {str(x.get("name")) for x in self.pr.get("labels") or [] if isinstance(x, dict)}
        self.preview_base, self.echo = preview_base, echo
        self.github_output = github_output or os.devnull
        self.scratch = self.run / "scratch"
        self.env = {**os.environ, "CITYGML_RUN": str(self.run),
                    # identity-review: tier-C identity links only under explicit human review (commit scope)
                    "CITYGML_IDENTITY_REVIEW": "true" if pr_markers.IDENTITY_REVIEW_LABEL in self.labels else "false",
                    **(toolchain or {})}
        self.toolchain = toolchain
        self.as_proposal = as_proposal or toolchain is not None    # a proposal sent as an issue: the run on it, and the city's intake
        self.judged = JUDGED if toolchain is None else tuple(row.key for row in gate_result.ROWS)
        self.messages: dict = {key: [] for key in self.judged}
        self.row = "reason"
        self.schema_report = b""
        self.git_exe = repo_git.EXE   # the analysis' own git calls (the rows' scripts find git on PATH)

    # ---- the analysis log, and what a row said in it ----
    def _emit(self, data: bytes, err: bool = False) -> None:
        for line in data.decode("utf-8", errors="replace").splitlines():
            found = ANNOTATION.match(line)
            if found and self.row in self.messages:
                self.messages[self.row].append(found.group(2))
        if self.echo and data:
            stream = sys.stderr if err else sys.stdout
            stream.flush()
            stream.buffer.write(data)
            stream.buffer.flush()

    def say(self, line: str, err: bool = False) -> None:
        self._emit((line + "\n").encode("utf-8", errors="surrogateescape"), err)

    def call(self, args: list, stdout="log", stderr="log", cwd=None) -> int:
        """Run one command in the tree (`cwd`: elsewhere). stdout / stderr: "log" (the analysis log), a Path (that
        file, written afresh; for stderr also "stdout": into the same file), or None (discarded)."""
        with contextlib.ExitStack() as stack:
            def target(where):
                if where == "log":
                    return subprocess.PIPE
                if where is None:
                    return subprocess.DEVNULL
                if where == "stdout":
                    return subprocess.STDOUT
                return stack.enter_context(open(where, "wb"))
            done = subprocess.run([str(a) for a in args], cwd=cwd or self.tree, env=self.env,
                                  stdout=target(stdout), stderr=target(stderr))
        if stdout == "log":
            self._emit(done.stdout or b"")
        if stderr == "log":
            self._emit(done.stderr or b"", err=True)
        return done.returncode

    def script(self, name: str, *args, **where) -> int:
        return self.call([sys.executable, SCRIPTS / name, *args], **where)

    def git(self, *args, **where) -> int:
        return self.call([self.git_exe, *args], cwd=self.workspace, **where)      # git asks the repository, which holds no files of its own for the intake

    def gate(self, key: str, code: "int | None", *extra: str) -> None:
        """The row's result in its one form (gate_result write; a write that fails leaves no file,
        and the report shows the row as not run, never as passed)."""
        args = ["write", "--key", key, "--out", str(self.run)]
        args += ["--not-applicable"] if code is None else ["--exit-code", str(code)]
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                gate_result.main(args + list(extra))
        except (Exception, SystemExit):  # noqa: BLE001
            pass

    def output(self, line: str) -> None:
        """One step output of the analysis job (GITHUB_OUTPUT)."""
        with open(self.github_output, "a", encoding="utf-8") as output:
            output.write(line + "\n")

    def cat(self, path: Path) -> None:
        self._emit(path.read_bytes() if path.is_file() else b"")

    def facts(self) -> dict:
        """The PR's trailers as the commit scope gate parsed them (commit_building_scope.pr_facts);
        a missing or broken file reads as empty."""
        try:
            data = json.loads((self.run / "citygml_commit_scope.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def fact(self, key: str) -> str:
        value = self.facts().get(key)
        if value is None or value is False:   # jq's `// ""`
            return ""
        if isinstance(value, list):
            return "\n".join(_jq_raw(v) for v in value).rstrip("\n")
        return _jq_raw(value).rstrip("\n")

    def flag(self, key: str) -> bool:
        return self.fact(key) == "true"

    def lines_of(self, command: str, *args) -> list:
        """git's list of names (a failure stops the analysis). Asked with -z, as repo_git.paths does: a name is
        the name itself, never git's quoted form."""
        done = subprocess.run([self.git_exe, command, "-z", *args], cwd=self.workspace, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self._emit(done.stderr, err=True)
        if done.returncode != 0:
            raise Stop(done.returncode)
        return [name.decode("utf-8", errors="surrogateescape") for name in done.stdout.split(b"\0") if name]

    # ---- the rows ----
    def analyse(self, pr_stage: bool) -> dict:
        """Judge every row this place can (the module's text); on the pull request, decide whether
        topology runs and leave a bulk change's reproduction to the driver. Returns the facts the
        later steps of the analysis read."""
        self.scratch.mkdir(parents=True, exist_ok=True)
        self.out.mkdir(parents=True, exist_ok=True)
        run, scratch = self.run, self.scratch

        # --- Required explanation and evidence ---
        self.row = "reason"
        self.gate("reason", self.script("pr_reason.py", self.event))   # one rule with the hub and the editors (S5)

        # --- Commit scope inspection (1 commit = 1 building ID) ---
        self.row = "commit-scope"
        rc = self.script("commit_building_scope.py", "--repo", self.workspace, "--base-sha", self.base,
                         "--head-sha", self.head, "--json-output", run / "citygml_commit_scope.json",
                         stdout=scratch / "commit-scope.txt", stderr="stdout")
        own = sorted({str(kind) for kind in self.facts().get("changeTypes") or [] if kind and kind != BASE_UPDATE}) if self.as_proposal else []
        if own:
            with open(scratch / "commit-scope.txt", "a", encoding="utf-8") as log:
                log.write(OWN_WORK.format(kinds=", ".join(own)) + "\n")
            rc = rc or 1
        self.script("md_report.py", "log", "--marker", "COMMIT_SCOPE", "--rc", rc, "--log", scratch / "commit-scope.txt",
                    "--title", "🧱 Building / lifecycle event scope check", "--ok", "All commits in this PR passed.",
                    "--fail", "Some commits need attention. The details follow.",
                    stdout=self.out / "commit-scope.md")
        self.cat(scratch / "commit-scope.txt")
        self.gate("commit-scope", rc)
        # A PR made only of accepted practice-reset commits (verified against Reset-To) returns many
        # buildings at once; the one-building rule below does not apply to it.
        reset_only = self.flag("practiceResetOnly")

        # --- Changed files ---
        all_changed = self.lines_of("diff", "--name-only", "--diff-filter=AMR", self.base, self.head)
        (run / "all_changed.txt").write_bytes("".join(f + "\n" for f in all_changed).encode("utf-8", "surrogateescape"))
        gml = [f for f in all_changed if f.endswith(".gml")]
        (run / "changed_gml.txt").write_bytes("".join(f + "\n" for f in gml).encode("utf-8", "surrogateescape"))
        # Texture images are the image files inside the city's data directories (data_dirs, read at
        # the base); a city that declares none treats every image as data.
        try:
            dirs = city_declaration.read(self.workspace, self.base).data_dirs
        except Exception as exc:  # noqa: BLE001 - the analysis cannot go on without it
            self.say(f"error: {type(exc).__name__}: {exc}", err=True)
            raise Stop(1) from exc
        under = tuple(d + "/" for d in dirs)
        images = lambda path: is_image(path) and (not dirs or path.startswith(under))   # noqa: E731 - a texture: an image of a data directory
        removed = self.lines_of("diff", "--name-only", "--no-renames", "--diff-filter=D", self.base, self.head)
        still = self.referrers([f for f in removed if images(f)])   # for every image the change removes: who still refers to it

        # --- What kind of PR it is, from the trailers ---
        # A scope-extract PR is one whatever its trailers say (D-a4). A source baseline, a practice
        # reset and a manifest-backed bulk PR are whole-dataset PRs: per-building rows do not apply.
        scope = self.flag("scopeExtract")
        municipality = self.fact("scopeMunicipalities")
        bulk = self.flag("bulk")
        per_file = bool(gml) and not scope
        whole = bulk or self.flag("sourceBaseline") or self.flag("practiceReset")
        per_building = per_file and not whole

        # --- Repository scope (Exchange Contract A11): folds into the file-scope row ---
        self.row = "file-scope"
        repo_scope_rc = self.script("repo_scope.py", "--repo", self.workspace, "--base-sha", self.base,
                                    "--head-sha", self.head, "--event", self.event,
                                    "--json-output", run / "citygml_repo_scope.json",
                                    stdout=scratch / "repo-scope.txt", stderr="stdout")
        self.cat(scratch / "repo-scope.txt")

        # --- Whether topology runs, where it can: on the pull request ci/topology_gate.sh starts it
        # once the wrapper has set the toolchain up; the run on an issue has it already ---
        if pr_stage or self.toolchain is not None:
            self.row = "topology"
            topology = "false"
            if gml:
                # the kind of change is read from the change, never declared (R7): topology runs whenever coordinates change
                kinds = self.kinds(gml, [f for f in all_changed + removed if images(f)], scope or whole)
                self.say("Kind of change (read from the change): " + (", ".join(sorted(kinds)) or "another change"))
                # the tool writes its step outputs (run, reason, building_ids) itself, once (S4, U3)
                done = subprocess.run([sys.executable, str(SCRIPTS / "topology_scope.py"), "--repo", self.workspace,
                                       "--base-sha", self.base, "--head-sha", self.head, *(["--geometry-changed"] * ("geometry" in kinds)),
                                       "--github-output", self.github_output],
                                      cwd=self.tree, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                self._emit(done.stderr, err=True)
                if done.returncode != 0:
                    raise Stop(done.returncode)
                found = re.findall(rb"^run=(.*)$", done.stdout, re.MULTILINE)
                topology = b"\n".join(found).decode("utf-8", errors="replace") or "false"
            else:
                self.output("run=false")
            if topology != "true":
                self.gate("topology", None)
            elif not pr_stage:
                self.topology()

        # --- Bulk conversion reproduction (a manifest-backed bulk change only) ---
        # The manifest's materials are fetched again and the manifest is regenerated: the pull
        # request's driver does that. A proposal sent as an issue holds data files only, so it
        # brings no manifest; one that names a manifest all the same cannot be reproduced there.
        self.row = "reproduction"
        if not bulk:
            self.gate("reproduction", None)
        elif self.toolchain is not None:
            self.say("::error::A bulk change with a provenance manifest is reproduced on a pull request the city opens; "
                     "it cannot be judged on an issue.")
            self.gate("reproduction", 1)

        # --- Scope extraction reproducibility (scope-extract only) ---
        self.row = "scope-reproducibility"
        if scope and gml:
            self.gate("scope-reproducibility", self.scope_reproducibility(gml, municipality))
        else:
            self.gate("scope-reproducibility", None)

        # --- Texture immutability (R1) + image content (magic bytes) ---
        self.row = "texture"
        self.gate("texture", self.texture(images, still))

        # --- Validate changed .gml (well-formed; against the schemas where the place has the package) ---
        self.row = "schema"
        if gml:
            cmd = [sys.executable, SCRIPTS / "validate_citygml.py", "--file-list", run / "changed_gml.txt"]
            done = subprocess.run([str(a) for a in cmd + ([] if pr_stage or self.toolchain is not None else ["--well-formed-only"])],
                                  cwd=self.tree, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.schema_report = done.stdout
            self._emit(done.stdout)
            self._emit(done.stderr, err=True)
            self.gate("schema", done.returncode)
        else:
            self.gate("schema", None)

        # --- Quality gate (minimal diff, building scope, dangling images): folds into file-scope ---
        self.row = "file-scope"
        quality_rc = self.quality(gml, reset_only, bulk) if per_file else 0
        for name in removed:   # every removal is told to people, whatever the file; it does not hold the change up (R26)
            self.say(f"::warning::{name}: removed" + " (nothing refers to it)" * (name in still and not still[name]))
        # file-scope folds repository scope and the quality step (A11): an error of either is an
        # error, a finding of either is a finding
        warned = ["--warnings", str(len(removed))]
        # (a check killed by a signal ends with a negative code: it did not finish, as every other row reads it)
        if repo_scope_rc not in (0, 1) or quality_rc not in (0, 1):
            self.gate("file-scope", 2, *warned)
        elif repo_scope_rc == 1 or quality_rc == 1:
            self.gate("file-scope", 1, *warned)
        else:
            self.gate("file-scope", 0, *warned)

        # --- 3D view (preview of the changed buildings) ---
        self.row = "model"
        preview_url = ""
        if per_building:
            rc = self.script("extract_building_preview.py", "--repo", self.workspace, "--base-sha", self.base,
                             "--head-sha", self.head, "--file-list", run / "changed_gml.txt",
                             "--base-url", self.preview_base, "--comment", self.out / "preview.md",
                             stdout=run / "preview_url.txt")
            if rc == 0 and not self.preview_base:   # the link only where a viewer is served
                (run / "preview_url.txt").write_bytes(b"")
            self.gate("model", rc)
            if rc == 0:
                preview_url = (run / "preview_url.txt").read_text(encoding="utf-8", errors="replace").rstrip("\n")
        else:
            self.gate("model", None)

        # --- Reviewability lint (minimal diff) ---
        self.row = "minimal-diff"
        if per_building:
            self.gate("minimal-diff", self.script("reviewability_lint.py", "--repo", self.workspace, "--base-sha", self.base,
                                                  "--head-sha", self.head, "--file-list", run / "changed_gml.txt",
                                                  stdout=self.out / "lint.md"))
        else:
            self.gate("minimal-diff", None)

        # Data-quality lint in two layers (#13), on the changed buildings only (pre-existing defects
        # must not fail unrelated PRs): citygml_lint, structural breakage that never appears in
        # correct data; plausibility_lint, the conventions (a pack's unknown-value sentinels excluded).
        # --- CityGML quality lint (structure) ---
        self.row = "structure"
        if per_file:
            rc = self.script("citygml_lint.py", "--repo", self.workspace, "--tree", self.tree, "--base-sha", self.base, "--head-sha", self.head,
                             "--file-list", run / "changed_gml.txt", "--counts-json", run / "citygml_lint_counts.json",
                             stdout=self.out / "citygml_lint.md")
            self.gate("structure", rc, "--counts-json", str(run / "citygml_lint_counts.json"))
            if rc == 1:
                self.say("::error::CityGML geometric structure defects detected (inconsistencies that never appear in "
                         "correct data). See the PR comment '🧪 CityGML data quality check' for details.")
            elif rc != 0:   # D-a3: a crash (exit >= 2) is no finding in the data
                self.say(f"::error::The structure check could not run (exit {rc}); this is not a problem in the data, "
                         "a re-run may help.")
        else:
            self.gate("structure", None)

        # --- Data-convention lint: one run, two rows ---
        # exit 1 is an invalid code this PR wrote (code-list, blocking); the warnings (implausible
        # values, invalid codes base already had) are the plausibility row, which never blocks.
        self.row = "code-list"
        if per_file:
            rc = self.script("plausibility_lint.py", "--repo", self.workspace, "--tree", self.tree, "--base-sha", self.base, "--head-sha", self.head,
                             "--file-list", run / "changed_gml.txt", "--counts-json", run / "plausibility_lint_counts.json",
                             stdout=self.out / "plausibility_lint.md")
            self.gate("code-list", rc)
            self.gate("plausibility", 0 if rc == 1 else rc, "--counts-json", str(run / "plausibility_lint_counts.json"))
        else:
            self.gate("code-list", None)
            self.gate("plausibility", None)
        return {"GML_COUNT": str(len(gml)), "SCOPE_ENABLED": str(scope).lower(), "BULK_ENABLED": str(bulk).lower(),
                "MANIFEST_REF": self.fact("manifestRef"), "PREVIEW_URL": preview_url}

    def kinds(self, gml: list, images: list, whole: bool) -> set:
        """The kinds of change the change itself shows, a set of attribute, texture and geometry (R7): an image
        added, changed or removed is texture; of the buildings (scripts/diff_citygml.py), values that differ are
        attribute, coordinates that differ and a building added or deleted are geometry. When the reading cannot
        say what a changed .gml changed (it cannot be read, or it differs and no kind is found: a reading that
        sees coordinates, a building's values and its presence only), the change counts as geometry, so that
        topology runs when unsure. Not read for a change of the whole dataset (bulk, scope extraction, reset,
        baseline: diffing it costs too much)."""
        found = {"texture"} if images else set()
        saved, os.environ["CITYGML_RUN"] = os.environ.get("CITYGML_RUN"), str(self.run)   # the blobs read here are kept for the rows after
        try:
            for name in [] if whole else gml:
                try:
                    old, new = (diff_citygml.buildings_at(self.workspace, rev, name) for rev in (self.base, self.head))
                    named = set()
                    for entry in diff_citygml.diff_maps(old, new)["buildings"]:
                        if entry["status"] in ("added", "deleted"):
                            named.add("geometry")
                        if entry.get("attribute_diffs"):
                            named.add("attribute")
                        if entry.get("geometry_changed"):
                            named.add("geometry")
                except Exception:  # noqa: BLE001 - a file that cannot be read says nothing: the next one is read all the same
                    named = set()
                found |= named or {"geometry"}
        finally:
            if saved is None:
                os.environ.pop("CITYGML_RUN")
            else:
                os.environ["CITYGML_RUN"] = saved
        return found

    def topology(self) -> None:
        """The topology row: new val3dity errors of the changed buildings (scripts/val3dity_gate.py,
        differential). New invalids are a finding of this advisory row, shown as a warning, and stay
        as its comment; a clean check writes none. Missing tools or a crash are an error."""
        self.row = "topology"
        comment = self.out / COMMENTS["topology"]
        rc = self.script("val3dity_gate.py", "--repo", self.workspace, "--base-sha", self.base, "--head-sha", self.head,
                         "--file-list", self.run / "changed_gml.txt", "--enforce", stdout=comment)
        self.gate("topology", rc if rc >= 0 else 128 - rc)   # a signal, as a shell reports it
        if not comment.stat().st_size:
            comment.unlink()

    def scope_reproducibility(self, gml: list, municipality: str) -> int:
        if len([ln for ln in municipality.split("\n") if ln]) != 1:
            self.say("::error::Scope-Municipality for scope-extract cannot be determined uniquely.")
            return 1
        for f in gml:
            if self.git("cat-file", "-e", f"{self.base}:{f}", stdout=None, stderr=None) != 0:
                self.say(f"::error::scope-extract cannot add new GML files: {f}")
                return 1
            rc = self.git("show", f"{self.base}:{f}", stdout=self.scratch / "scope-source.gml")
            if rc:
                return rc
            rc = self.script("extract_municipality.py", "--municipality", municipality, "--input",
                             self.scratch / "scope-source.gml", "--output", self.scratch / "scope-expected.gml")
            if rc:
                return rc
            if not _same(self.scratch / "scope-expected.gml", self.tree / f):
                self.say(f"::error::Re-running the extraction does not reproduce the GML in the commit: {f}")
                return 1
            rc = self.script("texture_check.py", "--dangling", f)
            if rc:
                return rc
        self.say("scope-extract reproducibility: OK")
        return 0

    def referrers(self, gone: list) -> dict:
        """For every image the change removes: the .gml files of the head that still refer to it, by an imageURI
        that names it (relative to the file, as the dangling check reads it). Each .gml is read once, as bytes,
        whatever the number of images: the tiles of a city share one folder of thousands of images."""
        found: dict = {image: [] for image in gone}
        for name in self.lines_of("ls-tree", "-r", "--name-only", self.head) if gone else []:
            if not name.endswith(".gml") or not (self.tree / name).is_file():
                continue
            for value in image_references((self.tree / name).read_bytes()):
                image = posixpath.normpath(posixpath.join(posixpath.dirname(name), value))
                if image in found:
                    found[image].append(name)
        return found

    def texture(self, images, still: dict) -> int:
        # R1 (immutable): an existing texture image is never overwritten under its name (M); a
        # texture changes by a new image and its imageURI (a shared image would change other buildings).
        # git first, on its own: a git failure is an error row, never "OK" (D-a6)
        try:
            modified = [f for f in self.lines_of("diff", "--name-only", "--diff-filter=M", self.base, self.head) if images(f)]
        except Stop as stop:
            return stop.code
        files = "\n".join(modified)
        if not modified:
            self.say("R1 OK: no existing texture overwritten")
        elif pr_markers.TEXTURE_OVERRIDE_LABEL in self.labels:
            self.say(f"::notice::Existing textures are overwritten, but allowed as an approved exception via "
                     f"'texture-override'. Files:{files}")
        else:
            self.say("::error::Existing texture images are overwritten (immutable violation). Change textures by adding new "
                     "images and updating imageURI (overwriting existing images affects other buildings). A maintainer can "
                     f"allow legitimate shared/atlas changes with 'texture-override'. Files:{files}")
            return 1
        # R26: an image the change removes must not be referred to by any .gml of the head (the dangling check below reads the
        # files the change rewrites only; the tiles of a city share their images)
        held = {image: files for image, files in still.items() if files}
        if held:
            self.say("::error::Images are removed that a .gml still refers to, so its reference would break. Keep the image, or "
                     "change the reference in the same proposal. Files: " + "; ".join(
                         f"{image} (referred to by {', '.join(files[:3])}{', ...' * (len(files) > 3)})" for image, files in held.items()))
        # Magic bytes: added/renamed images must be the image type their extension claims
        try:
            added = [f for f in self.lines_of("diff", "--name-only", "--diff-filter=AR", self.base, self.head) if images(f)]
        except Stop as stop:
            return stop.code
        (self.scratch / "new_images.txt").write_bytes("".join(f + "\n" for f in added).encode("utf-8", "surrogateescape"))
        if added:
            rc = self.script("texture_check.py", "--verify-images", *added)
            # as the runner's xargs (GNU) reports its command: any other exit than 0 is 123 (255: 124,
            # a signal: 125), which the row shows as an error; kept as it was (#106)
            if rc:
                return 125 if rc < 0 else 124 if rc == 255 else 123
        return 1 if held else 0

    def quality(self, gml: list, reset_only: bool, bulk: bool) -> int:
        # Triage (meaning = submitter / mechanical adjustments = system): A. machine-fixable churn,
        # notice only; B. machine-detectable but not fixable (scope), the checks say so; C. semantic
        # judgment (values, geometry, merge reasons), human review, not decided here.
        churn, manual, dangling = "", "", ""
        for f in gml:
            # R3 (no dangling): does every imageURI in head point to an existing image?
            if self.script("texture_check.py", "--dangling", f, stdout=None) != 0:
                dangling += f" {f}"
            if self.git("cat-file", "-e", f"{self.base}:{f}", stdout=None, stderr=None) != 0:
                continue   # a new file has no minimal diff to check
            rc = self.git("show", f"{self.base}:{f}", stdout=self.scratch / "w6_base.gml")
            if rc:
                return rc
            # the minimal-diff check only: its per-file building counts are not used (the scope comes below)
            rc = self.script("reconstruct_minimal.py", self.scratch / "w6_base.gml", f, "--check", stdout=None)
            if rc == 1:
                churn += f" {f}"
            elif rc == 2:
                manual += f" {f}"
            elif rc != 0:
                self.say(f"::error::The minimal-diff check could not process {f} (exit {rc}); see the log above.")
                return rc

        # Building scope: counted once, by the commit scope gate (commit_building_scope.pr_scope):
        # stable IDs under the city's rule, compared by meaning over the whole PR (S1). Without that
        # result the step fails, not counts nothing.
        facts, scope_json = self.facts(), self.run / "citygml_commit_scope.json"
        try:
            counted = facts.get("scope")
            if counted is None or counted is False:
                raise LookupError
            m, a, d, r = (_jq_length(counted.get(k)) for k in ("modified", "added", "deleted", "renamed"))
            cls = _jq_text(counted.get("class"))
        except (LookupError, AttributeError, TypeError, ValueError):
            error = facts.get("scopeError")
            shown = "no result" if error is None or error is False else _jq_raw(error).rstrip("\n")
            self.say(f"building scope unavailable: {shown}", err=True)
            if facts.get("scopeMalformed") is True or facts.get("scopeMalformed") == "true":
                self.say("::error::A changed file is not well-formed XML, so its buildings cannot be read (see the CityGML "
                         "format check).")
                return 1
            self.say("::error::The building scope of this proposal could not be determined (see the commit scope step).")
            return 2
        self.say(f"PR scope: modified={m} added={a} deleted={d} renamed={r} -> {cls}")
        # rename (id-only change): content unchanged, a notice only (intent confirmation)
        if r > 0:
            self.say(f"::notice::{r} building(s) changed only in gml:id with identical content (rename). Confirm the id "
                     "change is intentional (content-based detection, gml:id-independent).")
        # W7: the recommended message (building-ID trailer) for single-building or lifecycle commits;
        # suggest_commit names the stable IDs of the scope above, the ones this gate expects (U4)
        if cls != "multi-modified":
            self.script("suggest_commit.py", "--scope-json", scope_json, stdout=self.out / "commit.md")
        # R3: dangling references are machine-rejected (e.g. a deletion broke an unchanged building)
        if dangling:
            self.say("::error::imageURI points to images that do not exist (dangling). Check for references to deleted "
                     f"images. Files:{dangling}")
            return 1
        # C: files that cannot self-verify go to human review (the system does not guess)
        if manual:
            self.say(f"::notice::Files whose change pattern cannot be diff-minimized (manual review recommended):{manual}")
        # A: churn is not rejected; notified as advisory
        if churn:
            self.say("::notice::Formatting-only diff (churn) detected. Current CI only notifies; it neither auto-applies "
                     "nor blocks. Apply the minimal-diff version manually with reconstruct_minimal.py. "
                     f"Files:{churn}")
        if cls == "multi-modified" and reset_only:
            self.say(f"::notice::A practice reset returns {m} buildings to the baseline; the commit scope check verified "
                     "it against Reset-To.")
        elif cls == "multi-modified" and not bulk:
            self.say(f"::error::This proposal changes {m} buildings. A proposal covers one building: "
                     "send one proposal for each.")
            return 1
        # C: lifecycle changes require a stated reason and human review
        if cls == "lifecycle":
            self.say("::notice::CI checks the declared old/new IDs and event record. The city must judge the real-world "
                     "relationship and supporting evidence.")
        return 0

    def rows(self) -> list:
        """The judged rows in the report's vocabulary: key, English label (and its catalog key),
        status, severity, the findings' messages, and the comment the analysis posts for the row."""
        found = []
        for row in gate_result.ROWS:
            if row.key not in self.judged:
                continue
            entry = gate_result.read(self.run, row.key)
            messages = list(self.messages[row.key])
            if row.key == "schema":
                messages += _schema_messages(self.schema_report)
            if self.toolchain is not None and entry and entry["status"] == "error" and not messages:
                messages.append(COULD_NOT_RUN)
            comment = self.out / COMMENTS[row.key] if row.key in COMMENTS else None
            found.append({"key": row.key, "label": row.label, "labelKey": row.label_key,
                          "status": entry["status"] if entry else "pending", "severity": row.severity,
                          "messages": messages,
                          "comment": comment.read_text(encoding="utf-8", errors="replace") if comment and comment.is_file() else ""})
        return found


def _same(a: Path, b: Path) -> bool:
    try:
        return a.read_bytes() == b.read_bytes()
    except OSError:
        return False


def _schema_messages(report: bytes) -> list:
    try:
        files = json.loads(report.decode("utf-8"))
    except ValueError:
        return []
    return [f"{name}: {error}" for name, entry in files.items() if isinstance(entry, dict) and not entry.get("valid")
            for error in entry.get("errors") or []]


def judge(tree, base: str, head: str = "HEAD", title: str = "", text: str = "", git: "str | None" = None,
          toolchain: "dict | None" = None, as_proposal: bool = False, repo=None) -> list:
    """Judge a commit whose files are in a folder (tree: a checkout, or what git_client.materialise wrote; repo: the repository that holds
    base and the commit when the folder has none of its own, the intake's bare clone; else the tree is it) against its base with the proposal's title and text, as
    the pull request's analysis does but before it exists: no labels, no live base, no network
    unless the declaration's tools pin changed. git: the git to use instead of repo_git.EXE (the one the host
    set with repo_git.use: the tools' own, e.g. a bundled one, else PATH's). toolchain: where this is. None, a person's computer: the XSD
    part of schema, topology and reproduction are not judged. The commands of the val3dity
    toolchain ({name of TOOLCHAIN: command}; a name left out is looked for on PATH), the run on an
    issue: every row is judged. as_proposal: the commit is a proposal sent as an issue (always so with a
    toolchain): a commit that carries a Change-Type is refused as the city's own work. Returns the rows (Analysis.rows); nothing is written into the tree."""
    tree = Path(tree)
    git = git or repo_git.EXE
    head = subprocess.run([git, "rev-parse", head], cwd=repo or tree, capture_output=True, text=True,
                          check=True).stdout.strip()
    with tempfile.TemporaryDirectory(prefix="citygml-judge-") as tmp:
        run, out = Path(tmp) / "run", Path(tmp) / "out"
        run.mkdir()
        # what the pull request will say: its branch (intake/<n>-<sha>) carries no kind, so the title decides
        pr = {"pull_request": {"title": title, "body": text, "head": {"ref": "", "sha": head}, "base": {"sha": base}, "labels": []}}
        (run / "event.json").write_text(json.dumps(pr, ensure_ascii=False), encoding="utf-8")
        analysis = Analysis(tree, run, out, pr, workspace=repo, echo=False, toolchain=toolchain, as_proposal=as_proposal)
        if git != "git":   # every row's script runs `git` by name
            analysis.env["PATH"] = str(Path(git).parent) + os.pathsep + analysis.env.get("PATH", "")
            analysis.git_exe = git
        analysis.analyse(pr_stage=False)
        return analysis.rows()


def judge_commit(repo, commit: str, base: str, title: str = "", text: str = "", git: "str | None" = None,
                 as_proposal: bool = False) -> list:
    """judge() on a commit of a clone, checked out in a worktree of its own for the time it takes
    (the clone's working tree, branch and index are not touched)."""
    exe = git = git or repo_git.EXE
    with tempfile.TemporaryDirectory(prefix="citygml-tree-") as tmp:
        tree = Path(tmp) / "tree"
        subprocess.run([exe, "-C", str(repo), "worktree", "add", "--detach", "--quiet", str(tree), commit],
                       capture_output=True, check=True)
        try:
            return judge(tree, base, commit, title, text, git=git, as_proposal=as_proposal)
        finally:
            subprocess.run([exe, "-C", str(repo), "worktree", "remove", "--force", str(tree)], capture_output=True)
            subprocess.run([exe, "-C", str(repo), "worktree", "prune"], capture_output=True)


def blocking(rows: list) -> list:
    """The rows that stop a send: what the pull request's merge gate refuses (fail, error, pending)."""
    return [r for r in rows if r["status"] in gate_result.BLOCKS]


def noted(rows: list) -> list:
    """The rows with a note that does not stop a send (warn)."""
    return [r for r in rows if r["status"] == "warn"]


# What a person who sends is told (defaults in English; the editors look these up in their catalog).
NOT_SENT = "Your proposal was not sent: the check before sending found something to put right. Put it right and send again."
NOTES = "Sent. The check before sending noted the following; it does not hold your proposal up:"
NOT_RUN = "Your proposal was not sent: the check before sending could not be run on this computer.\n{error}"


def findings(row: dict) -> list:
    """A row's findings as the checks give them (English), at most 40 lines: its messages and its
    comment without the marker and the heading."""
    return (list(row["messages"]) + [ln for ln in row["comment"].splitlines()
                                     if ln.strip() and not ln.startswith(("<!--", "## "))])[:40]


def explain(lead: str, rows: list, label=lambda row: row["label"]) -> str:
    """The lead line, then each row's name (label(row): e.g. in the display language) and its
    findings (`findings`)."""
    lines = [lead]
    for row in rows:
        lines.append("• " + label(row))
        lines += [f"  {ln}" for ln in findings(row)]
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--event", required=True, help="the PR the analysis judges (scripts/pr_event.py)")
    ap.add_argument("--repo", default=".", help="the repository the scripts are given (GITHUB_WORKSPACE)")
    ap.add_argument("--run", type=Path, default=None, help="the run folder (default: $CITYGML_RUN)")
    ap.add_argument("--facts", type=Path, help="where the later steps' facts are written (shell)")
    ap.add_argument("--topology", action="store_true", help="the topology step alone, after the analysis decided that it runs")
    args = ap.parse_args(argv)
    if (args.facts is None) != args.topology:
        ap.error("one of --facts (the analysis) and --topology (its topology step)")
    event = json.loads(Path(args.event).read_text(encoding="utf-8"))
    analysis = Analysis(Path("."), args.run or gate_result.run_folder(), Path("out"),
                        {"pull_request": event.get("pull_request") or {}, "event": args.event},
                        workspace=args.repo,
                        preview_base=os.environ.get("PREVIEW_BASE_URL", ""), github_output=os.environ.get("GITHUB_OUTPUT"))
    if args.topology:
        analysis.topology()
        return 0
    try:
        facts = analysis.analyse(pr_stage=True)
    except Stop as stop:
        return stop.code
    args.facts.write_text("".join(f"{k}={shlex.quote(v)}\n" for k, v in facts.items()), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
