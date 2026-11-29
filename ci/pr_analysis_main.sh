#!/usr/bin/env bash
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
#
# CityGML PR analysis driver (main part) — shared CI logic, plan C.
#
# This script contains the analysis logic that used to live inline in the city
# repository's pr-analysis.yml. City repositories now carry only a thin wrapper
# workflow (from city-template) that checks out 4dcitygml/tools at a pinned
# major tag (v1) and runs this script, so fixes here reach every city repo
# without touching their workflow files (policy §4 plan C / §4b).
#
# Contract with the wrapper (.github/workflows/pr-analysis.yml in city repos):
#   - cwd = the city repository checkout (full history, base fetched)
#   - TOOLS_DIR = absolute path of the tools checkout (this repo, pinned tag)
#   - PREVIEW_BASE_URL = where the Cesium preview viewer is served; unset = no preview link
#   - Python 3.12 with lxml + xmlschema installed (pinned by the wrapper)
#   - writes step outputs (run for the val3dity toolchain steps) to
#     $GITHUB_OUTPUT, and every row's result to $CITYGML_RUN/gates/<key>.json (the only state)
#   - the per-check texts are collected under out/ (uploaded by the wrapper as the
#     "pr-comments" artifact; written into the ci-report check by the trusted pr-comment.yml)
#
# Which rows apply to the change and how each is judged lives in scripts/judge_change.py, the
# owner the proposer's tools use before they send (#106); this driver adds what only the pull
# request has: its live read, the bulk reproduction (the network) and the comments of the change.
# Each row is isolated (a failure is recorded in its row, the analysis continues) and the final
# verdict is assembled by ci/inspection_summary.sh. This script itself exits non-zero only on
# infrastructure errors.

set -euo pipefail

: "${TOOLS_DIR:?TOOLS_DIR must point at the 4dcitygml/tools checkout}"
export PYTHONPATH="${TOOLS_DIR}${PYTHONPATH:+:$PYTHONPATH}"
PY="$(command -v python || command -v python3)"   # setup-python provides `python` on runners; python3 is the local fallback

# U3: one folder holds this run's own files, made afresh as a whole (nothing of an earlier run counts,
# A12; nothing lands in the city checkout, D-a8); the later steps of the job get it as CITYGML_RUN.
RUN="${RUNNER_TEMP:-/tmp}/citygml"
rm -rf "$RUN"; mkdir -p "$RUN/scratch"
export CITYGML_RUN="$RUN"
[ -n "${GITHUB_ENV:-}" ] && echo "CITYGML_RUN=$RUN" >> "$GITHUB_ENV"

# D23: one live read of the PR feeds every gate and the report's context (scripts/pr_event.py);
# the later steps of the job read the same file (CITYGML_EVENT).
EVENT="$("$PY" "$TOOLS_DIR/scripts/pr_event.py" "${GITHUB_EVENT_PATH:?}")"
[ -n "${GITHUB_ENV:-}" ] && echo "CITYGML_EVENT=$EVENT" >> "$GITHUB_ENV"
PR_NUMBER="$(jq -r '.pull_request.number' "$EVENT")"
BASE_SHA="$(jq -r '.pull_request.base.sha' "$EVENT")"
HEAD_SHA="$(jq -r '.pull_request.head.sha' "$EVENT")"
PR_BRANCH="$(jq -r '.pull_request.head.ref // ""' "$EVENT")"
WORKSPACE="${GITHUB_WORKSPACE:-$(pwd)}"
# The live base may be newer than the one the workflow fetched from the payload.
git cat-file -e "${BASE_SHA}^{commit}" 2>/dev/null || git fetch --no-tags --quiet origin "$BASE_SHA" || true

SCRATCH="$RUN/scratch"
# gate KEY EXIT_CODE [extra gate_result args]: the row's result in its one form, $RUN/gates/KEY.json
# (S17; exit codes: 0 pass, 1 finding, >=2 error). A write that fails leaves no file, and the
# summary then shows the row as not run (it blocks), never as passed. The driver alone decides
# whether a row applies (through scripts/judge_change.py): every row gets a result or is not applicable (U2);
# the rows are the only state.
gate() {
  local key="$1" code="$2"; shift 2
  "$PY" "$TOOLS_DIR/scripts/gate_result.py" write --key "$key" --exit-code "$code" --out "$RUN" "$@" > /dev/null || true
}

# --- Prepare output dir + carry PR number (hard step) ---
# Pass the PR number to the posting side via the artifact (workflow_run.pull_requests is empty for forks).
mkdir -p out
# An empty comment file is never posted: whichever step stops (a step's subshell exits on its
# first error, before any cleanup of its own), the driver removes empty files when it ends.
trap 'find out -maxdepth 1 -name "*.md" -empty -delete 2>/dev/null || true' EXIT
echo "$PR_NUMBER" > out/pr.txt

# --- The rows judged from the commit, its base, the title and the text (hard step) ---
# One owner of which rows apply to a change and how each is judged, for this analysis and for the
# proposer's tools before they send (scripts/judge_change.py, #106). It writes every row but
# the reproduction of a bulk change (below) and a topology that runs (ci/topology_gate.sh), decides
# whether topology runs (the step output run), and leaves the facts the steps below read
# in the run folder.
"$PY" "$TOOLS_DIR/scripts/judge_change.py" --event "$EVENT" --repo "$WORKSPACE" --run "$RUN" --facts "$SCRATCH/facts.env"
. "$SCRATCH/facts.env"   # GML_COUNT SCOPE_ENABLED BULK_ENABLED MANIFEST_REF PREVIEW_URL

# --- Bulk (manifest-backed) submissions: identity-baseline / identity-correction / source-update ---
# Accepted by reproduction (docs/bulk-submission-provenance.md): the commit scope
# gate has already checked every commit against the provenance manifest; here the
# manifest's materials are re-fetched and the manifest regenerated and compared.
if [ "$BULK_ENABLED" = "true" ]; then
  set +e
  (
    set -euo pipefail
    ref="$MANIFEST_REF"
    manifest="${ref%%@sha256:*}"
    [ -f "$manifest" ] || { echo "::error::Provenance manifest not found at PR head: $manifest"; exit 1; }
    kind="$(jq -r '.kind // ""' "$manifest")"
    # the tool that reproduces this kind: generic for the identity kinds, else the city's dialect pack's
    tool="$(PYTHONPATH="$TOOLS_DIR" "$PY" -m scripts --manifest-tool "$kind")" \
      || { echo "::error::No reproduction tool for manifest kind '$kind'"; exit 1; }
    if [ "$kind" = "semantic-correction" ]; then
      # Validate paths, material names and recipe before fetching any input.
      # The recipe must run at the trusted tooling commit that generated it.
      actual="$(git -C "$TOOLS_DIR" rev-parse HEAD)"
      "$PY" "$tool" check --manifest "$manifest" --ci --tools-commit "$actual"
    fi
    materials="$RUN/citygml-materials"
    rm -rf "$materials"; mkdir -p "$materials"
    "$PY" "$TOOLS_DIR/scripts/fetch_materials.py" --manifest "$manifest" --outdir "$materials"
    "$PY" "$tool" verify --manifest "$manifest" --materials-dir "$materials"
  ) > "$SCRATCH/bulk-reproduction.txt" 2>&1
  rc=$?
  set -e
  "$PY" "$TOOLS_DIR/scripts/md_report.py" log --marker BULK_REPRODUCTION --rc "$rc" --tail 4000 \
    --log "$SCRATCH/bulk-reproduction.txt" --title "🔁 Bulk conversion reproduction" \
    --ok "The provenance manifest regenerates identically from its declared materials." \
    --fail "The conversion could not be reproduced from the declared materials." > out/reproduction.md
  gate reproduction "$rc"
fi

# --- Generate change summary (W2) (continue-on-error, untracked) ---
if [ "$GML_COUNT" != "0" ] && [ "$SCOPE_ENABLED" != "true" ] && [ "$BULK_ENABLED" != "true" ]; then
  set +e
  (
    set -euo pipefail
    "$PY" "$TOOLS_DIR/scripts/ci_change_summary.py" \
      --repo "$WORKSPACE" \
      --base-sha "$BASE_SHA" \
      --head-sha "$HEAD_SHA" \
      --file-list "$RUN/changed_gml.txt" \
      --preview-url "$PREVIEW_URL" \
      > out/summary.md
  )
  set -e
fi

echo "Analysis main driver complete. Rows:"
jq -r '"\(.key): \(.status)"' "$RUN"/gates/*.json
