<!-- Copyright (c) 2026 4dcitygml -->
<!-- SPDX-License-Identifier: Apache-2.0 -->

# 4D-CityGML PR Exchange Contract v5.4.0

This document is the **machine contract** between the city data repositories
and *any* client that sends them proposals — the official editors, your own
scripts, a company product, a CAD add-in, or an automated agent. A proposal is
sent as an issue that carries its commit; the city's checks judge it there, and
the city publishes it as a pull request of its own, its fair copy (A12). What
is not sent in that form, such as an image or a change described in an
ordinary issue, is taken up by hand by the city's staff, if at all.
Everything the automated review enforces is specified here;
**a proposal that satisfies this contract is treated identically regardless
of which tool produced it**. We actively welcome third-party clients: Part C
lists the resources provided to client developers.

- **This contract is the highest authority for proposals.** Where a tool, a
  guide, or a CI implementation disagrees with this document, the document is
  right and the implementation is the defect. The official hub and editors are
  reference clients of this contract, nothing more; using them is never
  required.
- **Rules are applied strictly, and replies are helpful.** A proposal that
  violates Part A is not taken up. The checks say, in the result on the
  proposal's issue, what to change and how, so that a first-time contributor can
  put the proposal right and send it again (A12) without asking anyone. Being
  strict and being kind are both requirements.
- The key words MUST, MUST NOT, SHOULD, and MAY are to be interpreted as
  described in [RFC 2119](https://www.rfc-editor.org/rfc/rfc2119).
- The contract is versioned with [Semantic Versioning](https://semver.org/)
  (this is v5.4.0; v2.0.0 was the formalization of the previously internal
  "exchange format v2"). A breaking change bumps the major version and is
  announced in the release notes of `4dcitygml/tools`; while cities are in
  production use it also gets a transition in which a city moves when it
  chooses (A11, the changelog).
- **What is breaking.** For a proposal: a change of this contract's rules
  after which a proposal that satisfied them is rejected although the city's
  data and lists are the same. For a reader: a change after which a part of
  the report's core (A10) or of what an application reads of a proposal's state
  (A12) is gone or means something else. An addition is not breaking and is a
  minor version: a new gate, status, `state`, `reason`, report field, marker,
  trailer, label, declaration key, field of the application interface or
  dialect pack.
- **A city's lists are data, not contract.** Code lists, the editions of a
  dialect pack, the values of the city declaration and any other list a city or
  its publisher maintains change when their owner changes them. A proposal
  is judged against the lists the city holds when it is inspected. What such a
  change newly accepts or rejects is never a change of this contract.
- **Readers tolerate what they do not know.** A client MUST ignore a report
  field, a gate key, a marker, a field of the application interface and a
  declaration key it does not know; it MUST treat a status, a `state`, a
  `reason` or a proposal's state it does not know as not passed and not taken
  in; and it MUST NOT depend on a particular gate being present.
- Part A is machine-enforced (the city's checks reject violations). Part B is
  convention (reviewers expect it; violations are handled by human review, not
  by the checks).
- Everything the checks accept or read is listed here. If they accept something
  this document does not list, that is a documentation defect to be fixed by
  adding it here or removing it from the checks — never by leaving it
  undocumented.
- In what a proposer reads, the word is "proposal". "Pull request" (PR) is the
  city's fair copy of a proposal and the city's own pull requests, opened by
  its people.

## Part A — machine-enforced (MUST)

### A1. The reason in a proposal's text

A proposal's text MUST contain a level-2 heading line carrying exactly the
string `<!--sec:reason-->`, followed by the reason and supporting evidence:

```markdown
## Reason and supporting evidence <!--sec:reason-->

Checked the field survey sheet and corrected the storey count from 2 to 3.
```

- The section runs from that heading line to the next `## ` heading. The
  heading's words are free (they are for people); only the string counts.
- The section MUST hold something once HTML comments are taken out. Nothing
  else is judged: no minimum length, no list of words. There are no fallback
  headings: a text without the string has no reason section.
- The section holds the proposer's own reason; a client MUST NOT fill it with a
  generated sentence (a generated summary goes under another heading). There is
  deliberately no "intentionally empty" sentinel: a reason is always required.
- In the application interface (A12) the reason is its own **required** field,
  `reason`. The kit writes the section as the last section of the text, so a
  client MUST NOT write the section into `text`: the kit refuses a `text` that
  holds the string.
- The same rule judges the text of a pull request the city opens by hand.
- Gate: `reason`.

### A2. Commits: one change = one building, declared by git trailers

Trailers follow the standard
[git trailer format](https://git-scm.com/docs/git-interpret-trailers)
and are read as git reads them (`git interpret-trailers --parse`), so any
language can read and write them with stock git tooling: the `Token: value`
lines of the message's **last paragraph**, never the first (the subject), and
only when every line of that paragraph is a trailer (a line starting with white
space continues the one before). Keys are matched regardless of case.

- A proposal's commit is the proposer's, and the city publishes it unchanged
  (A12); a commit the city's staff add on a branch of their own is theirs.
  Both are judged by these rules. A proposal carries no `Change-Type:` at all:
  every kind below is the city's own work, made in a pull request of the city's
  people, and the `commit-scope` row refuses a proposal that names one.
- A normal data commit MUST change exactly **one** building and MUST carry
  exactly one matching identity trailer:
  - `Building: <id>` — modification
  - `Building-Added: <id>` — addition
  - `Building-Deleted: <id>` — deletion

  `<id>` is the repository's stable building ID, the one its
  `4dcitygml.json` names in `building_id` (`uro:buildingID` in i-UR data, e.g.
  `13101-bldg-3728`; `gml:id`; or a generic attribute such as New York's BIN);
  a city that declares none identifies a building by its `gml:id`. The checks
  cross-check the trailer against the building actually changed in that
  commit's diff.
- What counts as a change of a building: any attribute, the feature's
  `gml:name` and `gml:description`, a value's `uom` or `codeSpace`, its
  geometry, its appearance. Numbers compare by value (`13.80` equals `13.8`),
  and formatting is no change. A building that leaves under one ID and comes
  with equal content under another is a rename (the ID changed), when the
  pair is unambiguous: one each; identical twins are an addition and a
  deletion.
- Each commit of a pull request the city opens is inspected on its own, so its
  history is linear, with one exception: a merge commit that brings in nothing
  of its own. It carries no trailer and is no data commit. The checks accept it
  when it has two parents, one of them is in the base's history and
  `git show --remerge-diff` of it is empty (no change of its own, no hand-made
  conflict resolution). Any other merge commit is refused. A proposal is one
  commit (A12) and has no merge.
- Multi-building operations MUST declare exactly one `Change-Type:` trailer
  instead. The accepted values are exactly: `lifecycle` (merge/split/rebuild),
  `layout` (mesh subdivision with an unchanged ID set), `source-baseline`
  (initial source recording), `scope-extract` (removing non-target
  municipalities), `practice-reset` (a practice repository returning to its
  baseline), `schema-update` (an edition's code lists, schema profile and
  provenance; no GML), `identity-baseline` and `identity-correction` (see
  below). Any other value is rejected by the commit scope gate. `scope-extract`, `schema-update` and the
  attribute manifests of A7 (`source-update`, `carry-forward`, the semantic
  correction) work on i-UR data: they apply only in a city whose
  `4dcitygml.json` declares the `plateau` dialect (`"dialect": "plateau"`).
  The identity kinds apply in every city.
  - `lifecycle` commits MUST also carry exactly one
    `Lifecycle-Manifest: provenance/lifecycle/<event>.json@sha256:<hex>`
    trailer; the manifest lists the old→new IDs, the reason, and the evidence
    (see [Building lifecycle events](lifecycle-events.md)). `Lifecycle-Manifest:`
    on any other change type is rejected.
  - `scope-extract` commits MUST carry exactly one
    `Scope-Municipality: <municipality code>` trailer naming the municipality
    being kept, and MUST NOT list per-building trailers.
  - `practice-reset` commits MUST carry exactly one `Reset-To: <commit>`
    trailer, MUST NOT list per-building trailers, MUST leave the repository's
    data (the directories in `data_dirs` of `4dcitygml.json`, else its `.gml`
    files; and `provenance/`) exactly as that commit holds them (the gate
    compares blob ids), and MUST NOT change anything outside them. History is
    never rewritten: a reset is an ordinary pull request that a person merges.
    A pull request made only of accepted `practice-reset` commits returns every
    building changed since the baseline at once; the one-building rule does not
    apply to it (this gate is its check).
- `identity-baseline` and `identity-correction` (replacing a building's
  `uro:buildingID`, one building per commit, with `Building-ID-From:` /
  `Building-ID-To:` / `Identity-Evidence:` trailers) are used by bulk
  submissions (A7): the commit scope gate checks the trailers, the
  byte-preserving replacement, the manifest reference and tier, and
  repository-wide ID uniqueness, and the `reproduction` gate re-executes the
  manifest from its declared materials.
- Commits that touch no CityGML data (docs, code) MUST NOT carry building
  trailers.
- A client that makes a proposal's commit MUST write one `Rights-Text: <version>`
  trailer: the version of the data contribution policy the user agreed to, which
  is the date written in the policy's text. The kit's sender refuses a commit
  without it. The record is the trailer alone: no check of the city judges it
  and nothing compares it with the policy's text.
- The commit subject line and the trailers MUST be English (the history is a
  language-independent, greppable record). Free text in the commit body, such
  as the proposer's reason, MAY be in the proposer's language.
- The complete list of trailers the commit scope gate reads: `Building:`,
  `Building-Added:`, `Building-Deleted:`, `Change-Type:`, `Scope-Municipality:`,
  `Lifecycle-Manifest:`, `Provenance-Manifest:`, `Building-ID-From:`,
  `Building-ID-To:`, `Corrects:`, `Reset-To:`, `Rights-Text:` (the trailer above; the
  gate reads it back and compares it with nothing). `Identity-Evidence:` is read from the
  provenance manifest, not from the commit. `Created-By:` (Part B) is written
  by the official tools for people and read by no gate. Any other trailer is
  ignored: what people read about a change is generated from the history (the
  building history page, `git log`), not written beside it.
- Gate: `commit-scope`.

Example commit message:

```text
Update attributes (Storeys Above Ground): 2 → 3

Checked the field survey sheet.

Building: 13101-bldg-3728
Rights-Text: 2026-11-29
Created-By: my-city-editor/1.4 (https://example.com/contact)
```

### A3. Editing style (moved to Part B in v3.3.0)

Byte-preserving edits are a convention (Part B, "Byte-preserving edits"): the
`minimal-diff` row that reports a re-serialized file is advisory (A6) and does
not block.

### A4. Textures

- Existing images MUST NOT be overwritten under the same name. Texture changes
  are made by **adding new image files and updating the `imageURI`** values
  (a shared image may be referenced by other buildings). The only exception is
  the maintainer-applied `texture-override` label on a pull request the city
  opens (A9); a proposal is judged as if no label were set.
- A replacement MAY remove the image it replaces. An image that a `.gml` still
  refers to MUST NOT be removed: the `texture` row fails when an image the
  change removes is still named by an `imageURI` of any `.gml` of the head, not
  only of the files the change rewrites. An image nothing refers to may go.
- An image the change adds MUST be the kind of image its name says (it begins
  as a file of that kind).
- Gate: `texture`. The rights confirmation for photos is a convention the
  city's staff review (Part B, "Photo rights"); no check judges it.

### A5. The kind of a change is read from the change

A change has one or more kinds: `attribute`, `texture`, `geometry`. The kind is
**read from the change and never declared**: a branch name or a title carries no
meaning for the checks, and nothing has to be classified. The kinds are:

- values of buildings that differ: `attribute`;
- coordinates that differ, or a building added or deleted: `geometry`;
- an image added, changed or removed: `texture`.

The kind decides which checks apply (for example `topology` runs when
coordinates change). A change that shows no difference of these kinds is another
change, such as documentation or configuration, and does not fail for that
reason. The administrative changes are declared by trailers instead
(`Change-Type:`, A2; `Provenance-Manifest:`, A7) and are not read for a kind.
Review clients MUST show every open PR whatever it changes; a client that
hides a PR because it cannot say what it is violates this contract.

### A6. What the checks do (the thirteen gates)

Each judging of a change gives one row per check, in this order: `reason`,
`commit-scope`, `scope-reproducibility`, `reproduction`, `file-scope`, `schema`,
`minimal-diff`, `texture`, `structure`, `code-list`, `plausibility`, `topology`,
`model` (`reproduction` = re-execution of a manifest-backed bulk conversion, A7;
not applicable to ordinary changes; `code-list` = a value this change wrote into a coded
attribute is in the code list its `codeSpace` names, below). Display names follow the repository language.

Every row has one status, shown by a machine-stable sign:

| Status | Sign | Meaning | Blocks |
|---|---|---|---|
| `pass` | ✅ | the check ran and found nothing | no |
| `warn` | ⚠️ | an advisory finding, or warnings of a clean run; it may be acted on | no |
| `fail` | ❌ | a finding in the submitted data; the change must be put right (A12) | yes |
| `error` | ⚙️ | the check could not reach a result (a tool, git or the network failed); not the proposer's data — CI or a maintainer repeats it | yes |
| `na` | − | the check does not apply to this change | no |
| `pending` | … | the check applies but recorded no result | yes |

The `file-scope` row carries two checks: the files a city accepts (A11) and the
quality step over the changed data — an existing image overwritten (A4), an
`imageURI` that points at no image, a changed file that is not well-formed XML,
and an ordinary change of more than one building (A2). Every file a change
removes is shown as a warning of this row, whatever the file; for an image that
nothing refers to, the warning says so. A removal does not hold the change up
(an image that is still referred to fails `texture`, A4). The findings are in
the per-check texts of the report (A10) and in the result on the issue (A12).

The `code-list` row is blocking: it fails when a value that the change wrote (a
building's element name, `codeSpace` and value that the same building at the base
does not have; every coded value of a new building) is written directly into an
attribute with a relative `codeSpace` whose list resolves in the repository and is
not in that list. External or unresolvable lists are not checked, and a value the
base already had stays a warning of the `plausibility` row.

Four rows are advisory: a finding there is `warn`, never `fail` — `minimal-diff`,
`plausibility`, `topology` and `model` (a 3D preview that could not be made).
Every other row is blocking. In the practice repositories a blocking status
fails the merge (strict gate).

**Where the rows are judged.** The run of the city's workflow on a proposal's
issue judges every row, once: it is the gate (A12). A row that should run and
cannot is an `error`, never a pass: the geometry check (`topology`) that lacks
its tool, or cannot judge a building, is such a row. In the run, when no
other row fails, a row that is an `error` makes the result of the run an `error`
(nothing is closed and nothing is decided, A12), and why it could not judge
stands on the run's page; when another row fails, the proposal is refused
as a `fail` refuses it. A change
that names a provenance manifest is refused there as a finding of `reproduction`,
because a manifest is reproduced only on a pull request the city opens. A pull
request the city opens by hand is judged by every row on the pull request. A
pull request made for a proposal is not judged again (A10, A12).

**Before sending.** A client SHOULD judge its commit against its base with the
rows that need no pull request: all but `topology`, `reproduction` and the XSD
part of `schema`, judged as if no label were set. The reference clients do
(`scripts/judge_change.py`) and do not send when a row would block the proposal
(`fail`, `error` or `pending`). This keeps the loop short; it passes nothing by
itself.

The same rows travel in machine form: the analysis artifact's `inspection.json`
has one `checks[]` entry per row with `key`, `status`, `severity`
(`blocking` / `advisory`) and `ran` (the check reached a result: `pass`,
`warn` or `fail`); the `ci-report` check run carries them to clients (A10).
Clients MUST read row states from it; the signs are for people.
The hub
review screen is the reference implementation. Review clients MUST take a
gate's result from CI; they MUST NOT re-implement a gate with their own rules
and show a different verdict.

### A7. Bulk submissions: provenance manifest (verify by reproduction)

A pull request whose data commits were generated by a program of one of the manifest
kinds — `source-update`, `carry-forward`, `identity-baseline`,
`identity-correction`, `semantic-correction` — MUST ship the provenance of that
generation so CI can **reproduce** it instead of anyone reading thousands of
commits. (`layout`, `schema-update`, `source-baseline` and `scope-extract` are
checked structurally by their own gates, A2, without a manifest.)

- a manifest file `provenance/<kind>/<mesh>-<from>-<to>.json` conforming to
  [`schemas/provenance/bulk-manifest.schema.json`](../schemas/provenance/bulk-manifest.schema.json)
  (materials with digests, builder = immutable `4dcitygml/tools` commit SHA,
  exact invocation, products with digests, per-building evidence, sample
  audit);
- `Provenance-Manifest: <path>@sha256:<hex>` on every data commit, in
  addition to A2's trailers.

A proposal (A12) cannot carry this: it is one commit of data files, and one
that names a manifest is refused. Such a pull request is opened by the city's
people from the city's own branch; the one who asks for the change sends a
plan, not data (Part B, "Bulk submissions"). CI re-fetches the materials,
re-runs the invocation and byte-compares the result with the pull request. For
`semantic-correction` it runs at the tools commit the manifest names; for the
other kinds it runs with the tools the city's CI pin provides. Humans review the
plan, the manifest, and a random sample — never individual buildings. The full
policy, the submitter's checklist, and the gate status are in
[Bulk submissions: provenance, verification, and merge policy](bulk-submission-provenance.md).
Reserved trailers for the identity kinds: `Building-ID-From:`,
`Building-ID-To:`, `Corrects:` (with `Identity-Evidence:` recorded in the
manifest). Gates: `scope-reproducibility`,
`reproduction`.

### A8. No request for a re-inspection

Withdrawn. A pull request's conversation is locked to the city's staff, so a
request by a comment cannot reach CI, and a proposal's checks are not run again:
they ran on its issue. A proposal whose checks did not finish is sent again as
a new proposal (A12). A client MUST NOT offer a way to ask for a re-inspection
and MUST NOT write a comment to ask for one.

### A9. Labels CI reads

CI reads exactly three labels, on a pull request the city opens by hand. All are
applied by maintainers; a contributor MUST NOT rely on them and cannot apply them.
A proposal carries none (A12).

| Label | Effect |
|---|---|
| `texture-override` | Permits replacing an existing image under the same name (A4). |
| `identity-review` | Permits tier-C identity links in an `identity-correction` submission (A7, commit scope gate). |
| `tooling` | Accepts a CI maintenance change under `.github/**` that is more than a pin update (A11); the report records it. |

No other label has any effect on CI: adding or removing any other label
neither runs the analysis again nor makes the machine report stale (the
report's context, A10, holds only these three).

### A10. Machine-readable outputs

**The verdict and the report travel in one check run.** CI writes no comment on
a pull request. The machine report of a pull request's latest analysis is the
`ci-report` check run on the PR's head commit. It is written only by the city's
trusted workflows, which run from the default branch (app `github-actions`):
there is one per head, edited in place, and a client reads the latest by `id`
from that app.

| Field | Content |
|---|---|
| `conclusion` | `success` when the attached report is current and its `state` is `pass`; `failure` otherwise. While the trusted side evaluates, `status` is `in_progress`. |
| `external_id` | The attached report's `reportId`, or `none`. |
| `output.title` | A short verdict in the city's language. |
| `output.summary` | The report for people (Markdown, the city's language): the report, then the run's per-check texts (below), each shortened to its share of the room when the room is short, with the cut stated at its end, then the result line. MUST NOT be parsed. |
| `output.text` | Exactly one JSON object, the machine form (below); at most 65,535 characters. |

The machine form, version 2:

```json
{"version": 2, "reason": "current", "report": {
  "version": 2, "repo": "owner/city", "pr": 7,
  "context": {"head": "<sha>", "base": "<sha>", "title": "...", "body": "...", "labels": []},
  "runId": 123, "runAttempt": 1, "runUrl": "https://github.com/...",
  "toolsRef": "<sha>", "state": "pass", "lang": "en",
  "checks": [{"key": "schema", "label": "...", "status": "pass", "severity": "blocking", "ran": true}],
  "lifecycle": [], "heading": "...", "labels": {"change": "..."}, "fields": {"change": "..."},
  "reportId": "<sha256>"}}
```

- `reason` is the trusted side's verdict on the report: `current`,
  `report-pending` (no report of the latest analysis yet), `report-stale` (the
  PR changed since its analysis), `duplicate-head`, `workflow-change` (A11,
  waiting for the `tooling` label), `head-changed`, `not-the-fair-copy` (below)
  or `unavailable`. `report` is `null` when no report is attached.
- `state` is `pass`, `fix` (a blocking row has a finding: the change must be put right, A12) or
  `system` (a check could not reach a result, or the run failed). `checks` are
  the A6 rows.
- `context` is the PR the analysis judged: head, base, title, body and the A9
  labels (sorted). One live read of the PR feeds both the gates and this
  context. A report is **current** when its `context` equals the PR as GitHub
  holds it now, it comes from the latest completed analysis of the head
  (`runId`, `runAttempt`), and no other open PR shares the head. The contract
  master's currency function (`operator_explanation.currency`) is the one
  judgement; clients that cannot call it MUST at least compare `context`.
- `reportId` is the SHA-256 of the report's canonical JSON without `reportId`
  (sorted keys, no spaces, UTF-8). It names the report; it is not a signature.
  Authenticity is GitHub's: only a workflow of the repository can write a check
  run as `github-actions`, and a PR that changes workflows needs the
  maintainer's `tooling` label first (A11).

**A pull request made for a proposal** (branch `intake/<issue>-<commit>`, A12)
has no analysis and no report: it has **one** check, `ci-report`, whose
`conclusion` is `success` when its head is the commit the run on the issue
judged and passed, and `failure` otherwise (`reason` `not-the-fair-copy`). Its
`external_id` is `fair-copy`, its `report` is `null`, and its summary says in
words why.

**The core.** A client may rely on the check run's `conclusion` and, in the
machine form, on `version`, `reason` and, of the report, `version`, `repo`,
`pr`, `context`, `state`, `reportId` and each check's `key` and `status`.
Everything else is information for people and tools; it may grow without a new
`version`. `version` changes only when the core does.

**The report is the current verdict, not the record.** It describes an open PR
as GitHub holds it now, and its form may change with the contract's major
version. The record is what git and GitHub keep: the commits and their
trailers, the proposal's text, its merge. A client reads no report for a merged
or closed PR.

**The per-check texts are for people.** The run's findings are written as
texts, one for each check that has something to say, each beginning with a
marker line, and stand in the check's `output.summary` after the report. They
are no comments. The surrounding text is localized and MUST NOT be parsed; no
text carries machine data.

| Marker | Meaning |
|---|---|
| `<!-- citygml-automatic-inspection -->` | Inspection summary, one row per gate (A6). |
| `<!-- citygml-change-summary -->` | Table of changed values derived from the diff (tool-independent). |
| `<!-- citygml-commit-scope -->`, `<!-- citygml-reviewability-lint -->`, `<!-- citygml-quality-lint -->` | Detailed findings of the `commit-scope`, `minimal-diff` and `structure` gates (the quality text also explains a `file-scope` failure of the quality step, A6). |
| `<!-- plausibility-lint -->`, `<!-- val3dity-topology-gate -->` | Detailed findings of the `code-list` and `plausibility` gates (one text), and of the `topology` gate. |
| `<!-- cesium-building-preview -->` | The 3D preview link of the changed buildings (`model` gate); written only when the city sets `PREVIEW_BASE_URL` to where a viewer is served. |
| `<!-- citygml-suggested-commit -->` | A commit message CI suggests when the trailers are missing or wrong (`commit-scope` gate). |
| `<!-- citygml-bulk-reproduction -->` | The result of re-executing a bulk submission's manifest (`reproduction` gate, A7). |
| `<!-- citygml-auto-resubmission -->` | CI's request to put the change right (A12); the machine form of the same fact is the report's `state`. |

A pull request made for a proposal is never updated: its head stays the commit
the run passed (A12).

The result of the run on a proposal's issue (A12) is the one place where CI
writes a comment: one comment of the Actions bot on the issue, with a hidden
mark line that names the outcome, the commit judged and the main it was judged
against; the outcomes are `success`, `failure` and `error`.

Check runs on the head commit of a pull request the city opens by hand:
`analyze` (the inspection run; "still running" while it is not completed) and
`ci-report` (the verdict, above). GitHub's required-checks setting on `main`
is the authoritative list; this contract does not add to it.

### A11. What a city repository accepts

A city repository holds **data, documents and configuration**. Every line of
code that runs on a contributor's or a resident's computer — the hub, the
editors, the launcher — comes from `4dcitygml/tools` releases, verified against
the SHA-256 digest GitHub publishes for each asset. Cities neither distribute
code nor pin a client version.

A city repository takes proposals from anyone as issues (A12) and pull
requests from its own people only. It says that it does so in its declaration:
a city whose `min_hub` (below) names a hub of `hub-v3.0.0` or later takes
proposals as issues. A client MUST NOT send a proposal to a city whose
`min_hub` names an older hub, or none: nobody there would read it. A city whose
declaration names no `data_dirs` cannot take proposals yet: nothing is refused
for it and nothing is published (the run on the issue writes an `error`, A12).

The `file-scope` gate accepts a change only when every changed file is:

- **data**: under a directory named in `data_dirs` of `4dcitygml.json` (a city
  that declares none: its `.gml` files), or under `provenance/`;
- **schema**: an edition's artifacts (code lists, schema profile) in the
  folders the city's dialect pack names (PLATEAU: `codelists/`, `schemas/`),
  the files a `schema-update` commit may change (A2); a city without a pack
  has none;
- **documents**: under `docs/`, or README / LICENSE / NOTICE / CONTRIBUTING /
  SUPPORT / CHANGELOG / SECURITY and other `*.md` files at the root;
- **configuration**: `4dcitygml.json`, `theme.json` (and their `.example`
  templates), the logo image, `.gitignore`, `.gitattributes`,
  `.github/CODEOWNERS`, `.github/PULL_REQUEST_TEMPLATE.md`, `.github/ISSUE_TEMPLATE/**`;
- **a removed file**, whatever it was: a deleted file cannot run, so retiring
  scripts or workflows needs no label (A6 shows every removal as a warning);
- **the CI tools pin**: the `tools` key of `4dcitygml.json`, a commit that a
  `tools-v*` tag of `4dcitygml/tools` points to; a change of it is
  checked against the tags (CI reads them with git, `git ls-remote`, and shows
  the tag; the declaration stores the commit only; a city
  that names its own mirror in `CITYGML_TOOLS_REPO` is checked against that
  mirror's tags, read with the optional secret `CITYGML_TOOLS_TOKEN` when the
  mirror is private);
- **CI maintenance under the `tooling` label** (A9): any other change under
  `.github/**`, accepted only when a maintainer applied the label.

The city declaration `4dcitygml.json` names the city and, optionally, its
`operator`: the organisation that runs the city's repository, per language as
`name` gives the city's name (for example
`{"en": "Example City Survey Office", "de": "Vermessungsamt Beispielstadt"}`;
a text with `<`, `>`, `{` or `}` is not read). The hub's screens and the check
reports on pull requests name its staff where they say who looks at a proposal, in their language as
the name is picked (else English, else the first); without one they say the
city's staff. The key is read at the city's tools pin: a city adds it once its
pin is at this contract version or later (an earlier pin refuses a declaration
that holds a key it does not know), and the check reports are written by the
pinned tools, so they name the staff from that pin on. The declaration also names its dialect (the
dialect pack, building ID, data folders, CRS), its presentation, its versions
(`tools`, the CI tools pin above; `min_hub`, the oldest hub release the city
takes proposals from, a hub release tag) and its intake: `proposal_reviewers`,
a whole number of 1 or more, says how many of the city's staff must give
their OK before a proposal is published (A12); the proposer's own OK never
counts, and a city that does not say gets 2. A value that is no whole number of
1 or more is for the city to put right: until then nothing is published and
nothing is refused. Its
shape has one owner, the JSON Schema
[`schemas/city/4dcitygml.schema.json`](../schemas/city/4dcitygml.schema.json),
and the tools read it through one reader (`scripts/city_declaration.py`). The
readers ignore keys they do not know; the `file-scope` gate does not: a change that
changes `4dcitygml.json` fails when the new file breaks the schema in a way the
base's file did not (the messages name the key), while a declaration the change leaves
alone, and `4dcitygml.json.example`, are not judged.

Everything else is rejected — in particular executable files anywhere
(`.py .sh .command .ps1 .bat .js …`), `install/**`, `tools/**` — with a text
that names the files and says where such a change belongs (`4dcitygml/tools`).
This is what lets a city's approvers review data and never read code.

### A12. Proposals: sent as an issue, judged there, published by the city

A contributor does not open a pull request. A proposal is sent as an **issue**
that carries the proposer's own commit. The issue is where a proposal is sorted
out: a run of the city's workflow judges the commit there with the rows of A6 and
writes its result on the issue; that run is the gate. When it finds something to
put right, the proposer puts it right and sends the proposal again, as a new
issue. When it finds nothing, the city's staff look at the proposal there, and
the city **publishes** it as a pull request of its own: the fair copy of what
was settled on the issue. The city's staff are the accounts that may write to
the city repository.

The kit (`kit/` in `4dcitygml/tools`, Part C) is the reference implementation
of both sides. The layout in detail is the one
`kit/interfaces/handover_issue.py` writes and reads. The tables of this
section are written from the kit's definitions, which own them; a test fails
when one differs.

**The commit.**

- Exactly one new commit on a commit of the city's `main`, changing data files
  only: `.gml` files and images in the folders `data_dirs` names (A11). A2
  applies to it unchanged, including its `Rights-Text:` trailer.
- Author and committer are both the GitHub noreply address of the account that
  sends the issue, `<id>+<login>@users.noreply.github.com`, each with a name of
  one short plain line (1 to 60 characters, no control character, no `<` or
  `>`). The message has no co-author line, and the commit no signature and no
  header besides `tree`, `parent`, `author` and `committer`.
- The city takes the message unchanged, so it holds nothing that GitHub would act
  on when the city merges it: no closing keyword with an issue after it (as in
  `fixes #12`), no `@` that names an account, and no line that reads as someone's
  review (`Reviewed-by:`, `Signed-off-by:` and their kin); it is UTF-8 and holds
  no NUL byte.
- File names are of plain characters (letters, digits, `.`, `_`, `-`, space and
  `/`), with no empty part, no part of dots and spaces alone, and no part that is
  git's own folder. Every file is a plain file: no link, nothing executable.
- A proposal is one building's change and a few images: at most 50 changed
  files; no image above 30 MB and no data file above 512 MB; the changed files
  together at most 1024 MB (a modified file counts in both its versions); the
  commit object at most 256 KiB. The sizes are asked of git before any content is
  read.
- The city publishes the commit unchanged: its id, its author and its message
  stay the proposer's.

**The text of a proposal.** The issue's title is the proposal's title and
becomes the pull request's title. The text for people in its body is the
proposal's text and becomes the pull request's text; A1 applies to it, and it
MUST NOT hold either mark below. The pull request holds both as plain words
that GitHub makes nothing of: the title as one line (in a code span when it
holds an `@`, a `#`, an `&`, a link, a bracket or a tag; at most 256 characters,
the span included), the text in code blocks (the
kit's own heading of the reason section stands between them), and the space
after a closing keyword in the text is written as an entity (the table below).
A text that would pass what a pull request holds once it is made so is cut, and
`(Part of the text above is cut to fit what a pull request holds; the whole of
it is in issue #{number}.)` follows it.
The text of the issue and each text of the proposer's own comments are read in
their current form, and count only when the last one who edited the text is the
proposer, or nobody (GitHub names no editor of a text that was never edited), or
the city's Actions bot (which only takes image data out of sight): an issue
whose text, or one of whose data comments of the proposer's, someone else edited
last is read as kind `text` (below) and is no proposal, and the proposer's next
edit of it makes it the proposer's again. A version of a text that another
account wrote in its history is passed over.

**The issue.** Its body holds, in this order: the text for people; the mark of a
proposal; a JSON block with the entries below; the data blocks. The data is a
git bundle of the commit over its base (`git bundle create`), written as text in
the named encoding and cut into parts, each in a code fence after its data mark.
Parts that do not fit the body go into comments of the sender's own. A proposal
whose bundle needs more texts than the limit is refused by the kit before
anything is written (the error `refused`, with `size` and `limit`).

<!-- from handover_issue: entries -->
| JSON entry | Meaning |
|---|---|
| `encoding` | How the bundle became text. Today `base64`; a later name is an addition |
| `about` | What the proposal says it is about (`tile`, `gid`; both empty when it does not say); used to show the proposals for one building together |
| `head` | The id of the commit the bundle holds |
| `sha256` | Of the bundle's bytes |
| `parts` | How many data blocks there are |
<!-- end -->

<!-- from handover_issue: limits -->
| Fixed thing | Value |
|---|---|
| Characters in one body or comment (GitHub) | 65536 |
| Characters this layout fills | 65000 |
| Texts of one proposal at most (body and comments) | 10 |
| What stands on the page once the data is out of sight | `received (pending review)` |
| The mark of a proposal | `<!-- proposal v1 -->` |
| The mark of data block i | `<!-- data i -->` |
<!-- end -->

**Sending.** A client that does not use the kit does what the kit does:

1. Create the issue with its title and the text for people followed by the
   mark, without data; then add one comment
   `data part i/n (to follow)` for each further text.
2. Wait at least 120 seconds (the kit waits 120). GitHub writes its notification mail from a text as it was
   created, so the mails hold no data. The city cannot check this; it is what
   keeps the data out of the mails.
3. Then, text by text, put the data in and take it out of sight again at once:
   edit the text to hold its data, then to what stands once the data is out of
   sight, the text for people followed by the placeholder (in a comment, the
   placeholder alone). The data stays in the text's edit history,
   where the city reads it, every page of it: the version with the data may
   stand on any page. The kit makes both edits in one request, so that a
   broken connection cannot leave the data in sight. The city's workflow takes
   out of sight any body or comment that still shows image data.

The run on the issue (below) starts from these edits: a send that did not put
its data in by an edit of its own text starts no run.

The issue's number is the proposal's receipt. The city reads what an issue
holds as follows:

<!-- from handover_issue: kinds -->
| Kind | Meaning |
|---|---|
| `proposal` | Mark, JSON and every data block are there, and the SHA-256 matches. Shown, checked, can be published |
| `incomplete` | Parts are missing: a send that stopped half way. On no list of the city's tools while it is open; closed without having been taken up, it is on the clean-up list until an admin deletes it |
| `mismatch` | The data is not what the proposal declares. Listed, not published |
| `unknown-format` | The mark is there, but this reader does not know its version, content or encoding. Listed with the reason, never decoded by guess |
| `off-format` | No mark, but image data: posted without the tool. For a person; taken up by hand if of use |
| `text` | No mark and no image data: an ordinary issue. Left alone, not listed |
<!-- end -->

Only an issue of kind `proposal` is a proposal. One that was opened as a
proposal and is not whole (what a send that was cut left) is nowhere in the
city's tools while it is open: it is on no list, nobody decides on it, no later
send is counted from it, and it has no state (below). Closed and never taken
up, it is on the clean-up list until an admin deletes it, as every such issue
that holds data in its edit history is.

A proposal is its author's own texts and nothing else: the issue's text and the
author's comments on the first page of the issue's comments, where a send
writes them, each with its edit history. The conversation is no part of it: no
comment of anyone else changes what the proposal is or whether it is whole. An
issue is too costly to read only when the edit histories of the proposal's own
texts need more than 40 further requests: the city's tools do not read it, its
number is named beside the city's list, the run writes an `error` for the commit
its text names, and a person looks at it on GitHub. The conversation is read
for what the city's staff decided, for the run's result and for the clean-up.
An issue with more than 1,000 comments, or one on which more than 25 accounts
besides the proposer wrote a line that reads as an OK or a return, stays the
proposal it is: it is judged and listed, its OKs and returns are not counted
here, the tools do not publish or merge it, and a person looks at it on GitHub.
A comment of anyone else whose edit history is not read to its end with the
requests that are left is named among the comments an admin removes, since it
may hold image data.

**The run on the issue.** A run of the city's workflow starts when the issue's
author edits the issue's text or one of the author's own comments; nothing else
starts it (not a new comment, not a line of the city's staff, not the run's own
result). A newer edit of the author's cancels the run of that issue that is still
going, so that the edit that takes the data out of sight, a moment after the edit
that put it in, leaves one run and one result. A run judges nothing on an issue
that is closed or holds no complete proposal (the mark is not there, or the data
is not all in: the edit that puts the last data in starts another run) or that has
a pull request already. Otherwise it takes the commit out of the bundle, judges it
beside the city's `main` with the thirteen rows (A6) as if no label were set, and
writes one comment on the issue: the comment of the Actions bot whose first line
is the mark below. It is done in three jobs: `read` takes the proposal out of the
issue and names the commit of the city's `main` it checked out, `judge` judges
the proposal's commit on that commit (it holds no token, fetches nothing and
pushes nothing), `write`
makes the comment of what the other two handed on (two commit ids and the rows as
text) and reads it back before it writes it. All three work on the commit of
`main` that `read` named: a `main` that moves while the run goes changes nothing
of it. `write` asks how the issue stands right before it writes: on an issue
that is closed by then, or has its pull request, it writes nothing and closes
nothing. What a job that did not succeed
handed on is not relied on: when `judge` does not succeed, the result says that the
judging did not finish (`error`).

Only a comment of the Actions bot counts (an account of kind `Bot` named
`github-actions[bot]`); a person's comment that begins with the mark is a comment
and nothing more. The run never edits a result; the newest result for the commit
the proposal holds counts, and a result for another commit says nothing about this
one. A result counts in the latest version its writer made: one that anyone else
edited last is passed over. A mark that a reader cannot read (another version of
the mark, or damaged) is read as an `error` that is about every commit: no older
result counts after it, and it is never read as a pass.

<!-- from handover_run: outcomes -->
| Outcome | Meaning | The comment's first line |
|---|---|---|
| `success` | The checks judged the commit and found nothing that has to be put right. The city's staff look at the proposal next | `<!-- result v1 success <the 40 characters of the commit id> <the 40 characters of main's commit id> -->` |
| `failure` | The checks found something that has to be put right. The run closes the issue as not planned; the proposer proposes again | `<!-- result v1 failure <the 40 characters of the commit id> <the 40 characters of main's commit id> -->` |
| `error` | The run could not finish judging. Nothing is closed and nothing is decided, and nothing follows by itself: the proposer sends the proposal again | `<!-- result v1 error <the 40 characters of the commit id> <the 40 characters of main's commit id> -->` |
<!-- end -->

With `failure` the run closes the issue as not planned: the proposer puts the
proposal right and sends it again. With `error` the run could not finish judging:
nothing is closed and nothing is decided, and nothing follows by itself. A row
that fails closes the issue also when another row could not run; the run is an
`error` only when no row fails. Why a row could not judge stands on the page of
the run, as its annotations, and not in the result.

The text for people in the comment (it MUST NOT be parsed) is a sentence for the
outcome and, when the checks said something, their findings as lines `row:
finding` in code blocks, so that nothing a proposal says in them acts: those that
refuse after `What the checks found:`, those that only note after `The checks
noted the following; it does not hold the proposal up:`. Each finding is cut to
one line of at most 300 characters; of each kind at most 20 lines are shown, and
the rest as `(and n more)`; a finding that would count as image data or as the
proposal's mark is shown as `(not shown here)`. When the findings are too many to
reach the job that writes, they are cut the same way before they cross, never
dropped, and the verdict of every row stays. A proposal whose checks did not finish (an
`error`, or no result two hours after the issue was made) is
sent again as a new proposal; nothing is run again, by nobody, and no client
may promise it. A closed issue is never published, whoever closed it.

**What the city does.** A proposal is published only when the newest result for
its commit is `success` and as many of the city's staff as `proposal_reviewers`
asks (A11; 2 when the city does not say) have given their OK, and the issue is
open; the proposer's OK never counts, and each person counts once. The city's
people are the accounts that may write to the city repository (GitHub's
permission `admin`, `maintain` or `write`), asked of GitHub once for each
account that wrote an OK or a return; an OK of anyone else counts for
nothing, whatever its comment says of its writer. The city's intake judges the commit again before an OK, and a row that
would block refuses it (`checks`). The machine refuses:

<!-- from issue_publishable: refusals -->
| Name | Asked before publication | Because | Said when refused |
|---|---|---|---|
| `bundle` | The bundle is whole and builds on a commit of the city's main (asked of git, when the bundle is taken in) | What is published must be what people looked at | the proposal's data is damaged, or it builds on data that is not in the city's current data: send the proposal again from the editing tool after reloading it |
| `named-commit` | The bundle holds the commit the issue names (asked when the bundle is taken in) | What is published must be what people looked at | the proposal's data is not whole: send the proposal again |
| `commit-size` | The commit object is at most 256 KiB (asked of git before it is read) | What is published must be what people looked at | the proposal's commit is <n> bytes: more than a commit of a proposal is, at most 262144 bytes |
| `one-commit` | Exactly one new commit, on a commit of the city's main | What is published must be what people looked at | not one new commit on a commit of the city's main |
| `workflows` | The city's workflows are the ones the commit was made on (an old base would bring old workflows back) | The publication itself would do harm | the city's workflows have changed since the proposal was made: it has to be sent again |
| `data-only` | Every changed file lies in a data folder and is `.gml` or an image (a workflow file would run with the city's secrets) | The publication itself would do harm | changes a file that is not data: '<file>' |
| `plain-name` | File names of plain characters | The publication itself would do harm | a file name with unusual characters: '<file>' |
| `same-name` | No file name differs only in case or in Unicode form from another file of the change or of the city (a checkout on a computer that does not tell them apart would let one overwrite the other) | What is published must be what people looked at | a file name that differs only in case or in form from another file of the city or of this proposal: '<file>'; on a computer that does not tell them apart one would overwrite the other |
| `active-content` | A data file names no web page namespace (XHTML, SVG) as a quoted value: the city's Pages site serves a tile as `application/gml+xml`, a browser takes the elements of such a namespace in it as live, and a script could run on the city's own site | The publication itself would do harm | the data names a web page namespace (XHTML or SVG): a city's data is published as it is, so such content could act in a reader's browser; take it out and send the proposal again: <file> |
| `plain-file` | Plain files: no link, nothing executable | The publication itself would do harm | makes something that is not a plain file: <file> |
| `size` | No image above 30 MB, no data file above 512 MB | The publication itself would do harm | a file of <n> bytes is too large: <file> |
| `many-files` | No more than 50 changed files (a proposal is one building's change and a few images) | The publication itself would do harm | changes more than 50 files: a proposal is one building's change and a few images |
| `total-size` | The changed files together are no more than 1024 MB (a modified file counts in both its versions) | The publication itself would do harm | the changed files are <n> bytes together: more than a proposal is, at most 1073741824 bytes |
| `image-kind` | An image begins as its name says | It could not be taken back after publication | is not the kind of image its name says: <file> |
| `image-extras` | An image carries nothing besides its picture (no Exif, XMP, comment, thumbnail, nothing after its end; no part of another size than its format lays down, no part of a PNG whose CRC is not its own) | It could not be taken back after publication | the image carries more than its picture (<what>): <file> |
| `image-readable` | An image can be read to its end | It could not be taken back after publication | an image with a structure that cannot be read: <file> |
| `sender` | Author and committer are the noreply address of the account that sent the issue | It could not be taken back after publication | author or committer is not the noreply address of the account that sent the issue |
| `names` | The author's and the committer's name are one short plain line | It could not be taken back after publication | the author's or committer's name is not one short plain line |
| `co-author` | No co-author line in the message | It could not be taken back after publication | the message carries a co-author line |
| `message-closes` | The commit's message holds no closing keyword with an issue after it (the commit is taken unchanged, and GitHub closes that issue when the city merges it) | The publication itself would do harm | the reason or a value you entered holds a closing keyword with an issue after it (as in `fixes #12`): GitHub would close that issue when the proposal is taken in; take it out and send the proposal again |
| `message-mention` | The commit's message names no account with an @ (GitHub notifies it when the city merges the commit) | The publication itself would do harm | the reason or a value you entered names an account with an @: GitHub would send it a notification when the proposal is taken in; take the @ and the name out and send the proposal again |
| `message-look` | The commit's message holds no line that reads as someone's review (Reviewed-by, Signed-off-by, ...) | The publication itself would do harm | a line in the reason or a value you entered reads as someone's review (Reviewed-by, Signed-off-by, ...): take it out and send the proposal again |
| `message-text` | The commit's message is text that can be read (UTF-8) | What is published must be what people looked at | the proposal's message is not text that can be read (UTF-8) |
| `message-nul` | The commit's message holds no NUL byte (git and GitHub show a message up to the first one only) | It could not be taken back after publication | the proposal's message holds a NUL byte: what follows it would not be shown |
| `signature` | The commit carries no signature (people cannot judge what a signature holds) | It could not be taken back after publication | the proposal carries a signature (<header>) |
| `other-header` | The commit object has no header besides tree, parent, author and committer, each as git writes it (an `encoding` header is one besides them) | It could not be taken back after publication | the proposal holds data besides the change itself, or in the wrong place: '<header>' |
| `checks` | The city's checks find nothing in the commit that its pull request would fail (asked when the city's entry hands them in, of a commit the machine does not refuse already) | It could not be put right after publication: the proposer cannot change a published pull request | the city's checks found something that has to be put right: <rows> |
<!-- end -->

The city's staff write their decisions as comments, and count only as their
author wrote them:

<!-- from handover_reply: decisions -->
| Decision | The comment |
|---|---|
| OK, for the commit and the words that were looked at | `` Screening: OK `<the 40 characters of the commit id>` for the words `<the 40 characters of the digest of the commit, the title and the text>` `` |
| Return | `` Screening: returned - reason: <reason>. A proposal handed back is not taken up as it is; send it again. `` |
| Before a deletion | `` This issue will be removed - reason: <reason>. `` |
| Published, then closed without being taken in | `` Screening: closed - the published copy of this proposal was closed without being taken into the city's data. The proposal is not taken up as it is; it can be sent again. `` |
<!-- end -->

<!-- from handover_reply: reasons -->
| Reason | Its words |
|---|---|
| `personal-data` | an image or a text may show a person or personal information |
| `rights` | the rights to an image are not clear |
| `target` | the change does not fit the building it names |
| `quality` | an image cannot be used as it is |
| `not-with-the-tool` | it was sent in another way than with the editing tools: please send it with the Attribute Editor or the Texture Editor |
| `not-acceptable` | the proposal does not keep the rules (one building, data files only, sent from your own account) |
<!-- end -->

- An OK counts for the commit it names and for the words it names, and for
  nothing else. The words are the issue's title and its text for people (what
  stands before the mark of the proposal, without trailing white space, and one
  line break); the digest is the first 40 hexadecimal characters of the SHA-256
  of the JSON array of three strings, the commit's id, the title and the text
  (`json.dumps([id, title, text], ensure_ascii=False)` as UTF-8). An OK counts
  only while the issue's title and text give that digest: a proposal whose
  words change after an OK needs the OK again, and an OK that names no digest
  counts for nothing. A line counts in the latest version its writer made; one
  that anyone else edited last decides nothing.
- A return names one or several of the reasons, separated by `; `. A returned
  proposal is not published; it stays open, and the proposer may send it again,
  as a new issue. A proposal that already has a pull request is not returned.
  When a copy was made while the return was being written, the city closes
  it; when it cannot (the copy is being taken in already), nothing is written.
  A copy still open on a returned issue is let go by the city's staff later
  (closed, its branch deleted; the issue stays as the return left it).
- An issue that a later issue of the same sender follows is closed as not
  planned, with no comment. A published copy that was closed without a merge, or
  that cannot be taken in (its check failed, or it conflicts: the copy is closed
  first), is told by the line `Screening: closed` and its issue is closed as not
  planned. After a return and each of these closings the branch the
  copy was pushed to is deleted, when there is one.
- A published copy that is still open on an issue that was closed is closed by
  the city and its branch is deleted; nothing is written on the issue. When the copy is being taken in already, it stays.
- An admin of the city may delete the issue, for good. With a reason, the
  notice above is written first and the issue is deleted after the wait, so
  that its mail goes out. An admin never edits a proposal.
- A proposal is taken in through two stages, each ended by one of the city's
  people. The run on the issue comes first: only a proposal whose result is
  `success` is looked at by people; any other result is answered by the
  machine (the outcomes above), and the proposer sends the proposal again.
- Stage 1, the OKs. With the last OK the city pushes the commit, unchanged, to
  a branch of its own and opens the pull request on `main` (or finds the one
  another of its people opened for that commit). It does not merge it, and it
  asks GitHub for no auto-merge. When the pull request could not be made after
  the last OK, the next OK makes it and writes no second line.
- Stage 2, the final look. Once the pull request's one check has passed, one
  of the city's staff takes it in: a merge commit, written with the noreply
  address of that person's account. The merge is refused while OKs are
  missing, while the check has not passed, when the copy conflicts or GitHub has not
  yet said whether it can be merged, or when the
  head is not the commit the run passed; whatever else holds it back is GitHub's to say. A copy that
  GitHub can merge is taken in even when `main` has moved; only one that
  conflicts is closed and the proposer is told (above). The pull
  request:

<!-- from handover_pull_request: fair-copy -->
| Part | Value |
|---|---|
| Branch in the city repository, holding the proposer's commit unchanged | `intake/12-0123456789` (the issue, then the commit's first ten characters) |
| Title | The issue's title as one line (line breaks as spaces, a backtick as `'`), in a code span when it holds an `@`, a `#`, an `&`, a `<` or `>`, a bracket or a link; at most 256 characters, the span included, a longer one cut and ended with `...` |
| Body, line 1 | `Closes #12` |
| Body, after an empty line | The proposer's text in code blocks (the reason section's heading between them); the space after a closing keyword is written as an entity, e.g. `` Closes&nbsp;#7 ``; a text too long for a pull request is cut and followed by the note on the cut |
| The one check | The head is the commit the issue's run judged and passed |
| Merge commit, first line | `Merge pull request #34 from <owner>/intake/12-0123456789` (GitHub's own, for pull request 34) |
| Merge commit, a trailer for each whose OK counted | `Reviewed-by: reviewer` |
<!-- end -->

The closing line ties the pull request to the issue, which is then taken up,
and the merge closes the issue. The proposer is the commit's author; the pull
request's author is the one of the city's staff who published it. A pull
request's conversation is locked to the city's staff, and the tools write
nothing into it: what a proposer is told is on the issue. What lasts in git is
the proposer (the author of the unchanged commit), the version of the rights
text (A2), those whose OK counted (the merge commit's `Reviewed-by:` trailers)
and the issue's number (the merge commit's first line).

**What an application hands the kit and gets back (interface A).** An
application knows proposals, receipts and states, and does not know how a
proposal travels. It speaks requests and replies as JSON, one object each, as
`kit/interfaces/handover_app.py` defines (the kit's `propose.py` reads and
writes them as lines). A reader does not pass on a field it does not know, and
refuses an operation, a kind or a fixed name it does not know. The rights text's
version is no field: it is the commit's `Rights-Text:` trailer (A2). Requests:

<!-- from handover_app: send -->
Make GitHub hold a prepared proposal: the kit asks whether the account's open issues hold the proposal of this commit, sends it when they do not, and then closes what the send replaces (the account's other open proposals about the same tile and building that the city has not taken up, and the issues that sends which were cut left behind) (written by the app).

| Field | Type | Required | Meaning |
|---|---|---|---|
| `op` | text | yes | The operation: `"send"` |
| `id` | text | yes | Chosen by the application; every reply carries it |
| `repository` | text | yes | The city repository, as owner/name |
| `proposal` | proposal | yes | The prepared proposal |
<!-- end -->

<!-- from handover_app: proposal -->
A prepared proposal, as the kit saves it (written by the app).

| Field | Type | Required | Meaning |
|---|---|---|---|
| `clone` | text | yes | The kit's copy of the city repository that holds the proposal's commit |
| `branch` | text | yes | The branch of that copy whose one new commit is the proposal |
| `base` | text | no | The commit of the city's main it builds on (default: origin/main) |
| `tile` | text | no | The data file or tile the proposal is about |
| `building` | text | no | The building the proposal is about |
| `title` | text | yes | The proposal's title; it becomes the pull request's title |
| `text` | text | yes | What the user proposes; it becomes the pull request's text. The reason is not in it: the kit adds it as the last section |
| `reason` | text | yes | Why the user proposes it and what was checked; the kit writes it into the text as the section the city's checks read for a reason. Empty is refused |
<!-- end -->

<!-- from handover_app: status -->
Ask how a submission stands (written by the app).

| Field | Type | Required | Meaning |
|---|---|---|---|
| `op` | text | yes | The operation: `"status"` |
| `id` | text | yes | Chosen by the application; the reply carries it |
| `repository` | text | yes | The city repository, as owner/name |
| `receipt` | number | yes | The receipt a send returned |
<!-- end -->

Replies:

<!-- from handover_app: sent -->
GitHub holds the proposal: it was sent now, or it was there already (written by the kit).

| Field | Type | Required | Meaning |
|---|---|---|---|
| `kind` | text | yes | The kind of reply: `"sent"` |
| `id` | text | yes | The request's id |
| `receipt` | number | yes | The receipt, the issue that holds the proposal: ask for the state with it |
| `commit` | text | yes | The id of the proposal's commit |
<!-- end -->

<!-- from handover_app: state -->
How a submission stands (written by the kit).

| Field | Type | Required | Meaning |
|---|---|---|---|
| `kind` | text | yes | The kind of reply: `"state"` |
| `id` | text | yes | The request's id |
| `receipt` | number | yes | The receipt asked about |
| `status` | text | yes | One of the states below |
| `reason` | text | no | With returned: the city's reason, in its words. With failed: the checks' result, as the run wrote it for people |
| `pull_request` | text | no | With public, merged, closed: the pull request's address |
| `commit` | text | no | Once the checks have answered: the id of the commit they judged, which is the commit that was sent |
| `next` | text | no | What comes next for this state, one of the names below: the application shows it and keeps no table of its own |
<!-- end -->

<!-- from handover_app: error -->
A request failed (written by the kit).

| Field | Type | Required | Meaning |
|---|---|---|---|
| `kind` | text | yes | The kind of reply: `"error"` |
| `id` | text | yes | The request's id (empty when the request had none) |
| `code` | text | yes | One of the codes below; act on the code, not on the message |
| `message` | text | yes | What happened, in plain English, to show or to log |
| `status` | number | no | With github: the HTTP status GitHub answered (401 and 403 mean the account is the step; none when GitHub gave no status: it was not reached, its answer lacked what it must hold, or git on this computer did not work) |
| `size` | number | no | With refused, when the proposal is too large: the size of its bundle in bytes |
| `limit` | number | no | With size: how many bytes of bundle a proposal with this text can carry |
<!-- end -->

<!-- from handover_app: errors -->
| Code | Meaning |
|---|---|
| `invalid-request` | The request does not keep this definition. Nothing was sent; correct the request |
| `refused` | The kit refuses the proposal (for example too large, or no commit to send). Nothing was sent; show the reason |
| `github` | GitHub refused a request, could not be reached, or answered what it must not, or git on this computer did not work. Of a send, wherever it broke: the proposal is not there yet. The same send can be repeated: it asks first whether GitHub holds the commit's proposal and, when it does not, sends it from the beginning |
<!-- end -->

**A send, and sending again.** A proposal is named by its commit: the same
commit sent again is the same proposal. Whether GitHub holds it is asked of
GitHub each time; the computer keeps the commit and nothing else of a send. A
send is one act that can be repeated, "make GitHub hold this commit's
proposal", in three steps. It asks first whether one of the account's open
issues in the repository is the whole proposal of the commit (the issue carries
the commit as its `head` and all its data is there): then nothing is sent. Else
it sends the proposal from the beginning, as a new issue (above). Last, whether
the proposal was sent now or was there already, it closes what the send
replaces, as not planned and with no comment: the account's other open
proposals about the same tile and building that the city has not taken up (no
pull request of the city's for it and no return, whatever the checks say; a
proposal that does not say both its tile and its building replaces nothing),
and the account's open issues that were opened as a proposal and are not whole,
which sends that were cut left. The reply is one, `sent`, with the receipt and
the commit; nothing is said before it. A send that breaks, wherever, ends in
the error `github`: the proposal is not there yet, nothing of the send is taken
up again, and the same send is repeated. A closing that could not be made is
such a break too: the same send repeated finds the proposal there and makes it.

**The state of a proposal.** A client reads it from GitHub by its receipt, or
asks the kit; nothing else is kept. Only a whole proposal has a state: an issue
that was opened as a proposal and is not whole has no state name and is in no
list of its sender's. The names, and what comes next for each
(`next`: `wait` nothing to do, `again` the one action is to send the proposal
again, `done` nothing more to do), are these, in the kit's one definition:

<!-- from handover_app: statuses -->
| Status | Next | Meaning |
|---|---|---|
| `checking` | `wait` | The data is in; the checks on the issue have not given a result yet |
| `screening` | `wait` | The checks found nothing to put right; waiting for the city's staff |
| `stalled` | `again` | The checks did not finish (they said so, or gave no result two hours after the issue was made). Nothing follows by itself: it can be sent again |
| `failed` | `again` | The checks found something to put right; what they found is included. It will not be taken up as it is; it can be sent again |
| `returned` | `again` | The city handed it back; the reason is included. It will not be published; it can be sent again |
| `public` | `wait` | The city opened the pull request, the published copy; its address is included |
| `merged` | `done` | The pull request was merged: the proposal is taken in. Its address is included, the way to the published copy |
| `closed` | `again` | The pull request was closed without a merge. The proposal is not taken up as it is; it can be sent again |
| `dropped` | `again` | Closed without being taken in: the issue was closed with no pull request, no return and no failure. It can be sent again |
| `removed` | `done` | The city deleted the issue; if it gave a reason, GitHub has mailed it to the user |
<!-- end -->

What GitHub holds for each, in the order a pull request outranks a return and a
return the rest. The proposer's side does not read the commit back: it takes the
newest result of the run on the issue, whatever commit it is about, and says that
commit as `commit`; a comment that someone other than its writer edited last
counts for nothing:

| Status | What GitHub holds |
|---|---|
| `checking` | The run has written no result yet, and less than two hours have passed since the issue was made |
| `screening` | The newest result is `success` |
| `stalled` | The newest result is `error` (a result whose mark cannot be read is one), or two hours have passed since the issue was made and there is no result |
| `failed` | The newest result is `failure`; `reason` is the text for people of that result |
| `returned` | A comment of the city's staff (below), not the proposer's, that begins `Screening: returned`; its reason is given when it is one of the fixed ones |
| `public` | An open pull request that GitHub ties to the issue, from the city's own branch `intake/<issue>-...` (not from a fork) |
| `merged` | That pull request, merged |
| `closed` | That pull request, closed without a merge; `reason` is the city's fixed sentence of the line `Screening: closed` |
| `dropped` | The issue is closed, with no pull request, no return and a newest result that is not `failure` (closed by the city, by its sender, or when it was sent again) |
| `removed` | The issue is gone |

A return counts when GitHub names its writer as `OWNER`, `MEMBER` or
`COLLABORATOR` of the repository and, where GitHub lets the reader's token ask
for an account's permission (it refuses one that may not push, with 403; the
comment's own word is the test then), the writer may write to the city
repository. The city's intake counts by permission to write alone, asked of
GitHub once for each account that wrote an OK or a return, and reads no word of
a comment on its writer, so the two can differ for a member who may not write
and for one whose membership is not public. A pull request of anyone else's that says it closes the issue takes
nothing up: only one from the city's own branch `intake/<issue>-...` counts.

**After publication.** The pull request is the city's record of a change it
has already looked at; the run on the issue was its check, and it is not judged
again. A proposer cannot change a published proposal, for its branch is the
city's: a correction is a new proposal (a new issue, published as a new pull
request) or a change of the city's own, made after the merge. A published copy
that cannot be merged (its check failed, or it conflicts because `main` moved)
is closed, the issue says so, and the proposal is sent again. One that does not
conflict is taken in though `main` moved.

## Part B — conventions (SHOULD / MAY)

- **Language**: a proposal's title and text (A12), which become the PR's title
  and body, SHOULD be written in the repository's
  working language (`lang` in `4dcitygml.json`; the readers are that city's
  reviewers). The checks are language-independent, so other languages do not
  fail them. Commit subject lines and trailers stay English (A2).
- **Byte-preserving edits** (was A3): clients SHOULD NOT re-serialize whole
  CityGML files. Edit only the byte span of the target building (or the
  specific leaf values), preserving the original bytes everywhere else —
  whitespace, attribute order, encoding, newlines. A naive "parse → modify →
  write the whole DOM" implementation rewrites every line: the `minimal-diff`
  row warns, and reviewers cannot see the real change.
- **Photo rights** (was A4): sending a proposal is agreeing to the
  [Data Contribution Policy](https://github.com/4dcitygml/city-template/blob/main/docs/data-contribution-policy.md)
  (own photo, lawful location, privacy masking, CC0 1.0); the version agreed to
  is the `Rights-Text:` trailer of the commit (A2). The city's staff look at
  the rights of each image before their OK; no check judges it.
- **Client identification**: every commit created by a tool SHOULD carry a
  trailer `Created-By: <app>/<version> (<contact URL or email>)` — version and
  contact are optional but a reachable contact is strongly recommended.
  Clients MUST NOT impersonate another client's name. This is not (currently)
  machine-enforced; it exists so that a change can be traced to the app that
  produced it, a faulty app can be stopped, and maintainers can reach the right
  author when a pattern of submissions needs discussion. The official editors emit it themselves.
- **Automated and AI-assisted submissions** are welcome under the same rules
  as any client. In addition they SHOULD: name the automation in
  `Created-By:` (for example `Created-By: acme-agent/2.0 (automated;
  https://example.com/contact)`) so reviewers know no person checked the
  change before submission; state in the reason what evidence the
  change is based on; open a plan issue before sending more than a few
  proposals (rate, scope, source); and stop sending when a maintainer asks in
  that issue. A human is accountable for every account that sends.
- **Start in the sandbox**: a new client SHOULD send its first proposals
  to a practice repository (see Part C) rather than a production city.
- **Bulk submissions** (A7) follow the practice of data imports elsewhere: a
  plan first, revertible chunks, tagged changes. The one who wants a generated
  change opens a plan issue stating what its manifest will hold: scope
  (meshes, editions), the sources with their digests, the tool and its version
  (a `4dcitygml/tools` commit), the invocation, the order of the pull requests
  and the expected counts. That person needs no write permission and sends no
  data. Since acceptance rests on reproduction, the city's staff run the
  declared tool on the declared sources themselves, or have the city's
  automation run it, and open one pull request a mesh from the city's own
  branch, with the manifest in it and the plan issue linked (GitHub's issue
  reference, for example `Refs #12`); the commits name the generator in
  `Created-By:`, and an account kept for conversions keeps them apart from
  hand edits. People review the plan, the manifest and a sample; the one who
  opens a pull request does not approve it. One pull request is one mesh, the
  unit a revert restores.

## Part C — resources for client developers

- **Sandbox**: the practice repositories (e.g. `sample-munich-station`,
  `sample-newyork-station`, `sample-tokyo-station`) run the **full real
  pipeline** — all gates and the strict gate, and the same intake (A12). A
  proposal that adds or changes a texture image waits for the city's staff to
  look at its rights (an image, once merged, stays in the public history). A
  maintainer resets the data to its baseline when needed, by pull request,
  keeping the history. A practice repository takes proposals as A11 says for
  every city (its `min_hub`). Sending practice proposals there is the intended
  way to develop and test a client; you cannot damage anything.
- **The kit** (`kit/` in this repository): the reference implementation of
  A12. `kit/proposer/propose.py` sends a proposal and reads its state; it
  speaks interface A, requests and replies as JSON lines defined in
  `kit/interfaces/handover_app.py`, so an application can use it without
  knowing the issue's layout. `kit/issue_stage/city_intake.py` is the city's
  side and `kit/workflow/` the city's workflow that judges a proposal and takes
  data out of sight. The agreements of A12 are defined in `kit/interfaces/`
  (`handover_issue.py`, the issue; `handover_run.py`, the run's result;
  `handover_reply.py`, the city's comments; `handover_pull_request.py`, the
  publication; `handover_app.py`, the application interface) and the machine's
  refusals in `kit/issue_stage/issue_publishable.py`. A12's tables are written
  from these files by `python3 tests/test_exchange_contract.py --write-kit-tables`,
  and the same test fails when they differ.
- **Local validators (identical to CI)** — run from a city-repo clone with
  this repository checked out:

  ```bash
  python3 scripts/commit_building_scope.py --repo . --base-sha <BASE> --head-sha <HEAD>
  python3 scripts/citygml_lint.py <changed.gml>      # geometric structure
  python3 scripts/plausibility_lint.py <changed.gml>      # attribute plausibility
  python3 scripts/reviewability_lint.py …            # minimal diff
  python3 scripts/validate_citygml.py <changed.gml>  # schema
  ```

  The attribute editor's pre-send check ("pretest") runs the same suite; CI
  runs the same scripts with the same versions.
- **Machine-readable feedback**: a proposal's state is read through interface A
  or from GitHub (A12); a pull request the city opens by hand has its report in
  the `ci-report` check (A10). Never parse display names or the summary, which
  are localized.
- **Reference clients**: the hub (review screen, the state of a proposal), the
  attribute/texture editors and the 3DCityDB connector (sending, through the
  kit) in this repository implement this contract and nothing beyond it. Where
  their behavior and this document differ, file an issue: the document wins.
- **Contact**: open an issue in `4dcitygml/tools` (for private matters, use the
  report form linked from the organization's `SUPPORT.md`). A "known clients" page will list published clients
  after launch — send yours.

## Examples

A complete attribute proposal (A12):

- One commit as in A2's example, its author and committer the sender's
  noreply address.
- The issue's title: `Attribut korrigieren: Geschosszahl` (a city repository in another language — repo
  language; English also works). It becomes the pull request's title.
- The text: what the proposer wrote, and in the `reason` field the reason, which the
  kit writes as the last section under the `<!--sec:reason-->` heading.
- Once judged and looked at: a pull request from `intake/<issue>-<commit>` whose
  text begins `Closes #<issue>`, merged by the city.

A documentation-only pull request, opened by one of the city's staff: branch
name free, no building trailers, the reason section still filled in (A1
applies to every text).

## Contract changelog

- **v5.4.0** (2026-12) — every v5.3.0 client stays valid: a proposal is sent
  as the same issue and read as before; only the city's side changed. One
  line each:
  - A12: a proposal is taken in through two stages, each ended by one of the
    city's staff: the last OK makes the pull request and never merges it, and
    a person takes the copy in, once its check has passed, with the merge
    commit as before. The city asks GitHub for no auto-merge.
  - A12: only a copy that conflicts is closed and sent back to the proposer; a
    copy that GitHub can merge is taken in even when `main` has moved.
  - A12 (goes): a published copy left without auto-merge, and publishing again
    from it. A copy that still carries auto-merge from an earlier version has
    it taken off before it is closed.
  - A12: a copy still open on a returned issue is let go (closed, its branch
    deleted), as one still open on a closed issue is.
  - Additive: the optional declaration key `operator`, the organisation that
    runs the city's repository; the hub's screens and the check reports on
    pull requests name its staff.
- **v5.3.0** (2026-12) — every v5.2.0 client stays valid: a proposal is sent
  in the same form (the issue and its steps are unchanged, the hubs from
  `hub-v3.0.0` to `hub-v3.2.1` send as before and are read as before, and no
  city has to raise `min_hub`); what goes is no longer said and no longer
  read. One line each:
  - A12: a proposal is named by its commit, and whether GitHub holds it is
    asked of GitHub. A send is one act that can be repeated: it asks first,
    sends from the beginning, and closes last what it replaces; its one reply
    is `sent`.
  - A12 (goes): of a `send`, `earlier`, `earlier_receipt` and `earlier_time`
    (passed over when given); of `sent`, `earlier_receipt`, `arrived`,
    `closed` and `not_closed`; the reply `progress` and its stages; the error
    `outcome-unknown` and the `receipt` of an error; the 30 requests of the
    look.
  - A12 (goes): the state `sending`. Only an issue whose data is all there is
    a proposal; one that is not whole has no state and is on no list while it
    is open. `stalled` no longer says that data is missing.
  - A12: a proposal is read from its author's own texts alone; only their edit
    histories make an issue too costly to read. An issue with more than 1,000
    comments, or with an OK or a return of more than 25 accounts, stays a
    proposal: it is judged and listed, its OKs and returns are not counted,
    and the tools do not publish or merge it.
  - A12: who is of the city is asked of GitHub by permission to write, for
    each account that wrote an OK or a return.
  - A12: the jobs of the run judge and write on the commit of `main` that its
    first job read; nothing is written on an issue that is closed or has its
    pull request by then.
  - A6: a geometry check that cannot judge a building is an `error`, never a
    pass; why a run could not judge stands on the run's page.
  - A10: the texts of the checks tell the proposer to send the proposal again;
    they no longer speak of a pull request that is changed.
- **v5.2.0** (2026-12, with the rebuilt hub) — additive; every v5.1.0 client
  stays valid. One line each:
  - A12 (addition): the state `dropped` (next: `again`): an issue closed with
    no pull request, no return and no failure is not shown as waiting.
  - A12 (correction): a copy completed by publishing again carries the
    issue's current title and text, as a fresh copy does.
- **v5.1.0** (2026-12, with hub v3.1.0) — additive; every v5.0.0 client
  stays valid. One line each:
  - A12 (addition): the send's reply carries `earlier_receipt`, the number of
    the earlier issue, beside `not_closed` when that issue was left open.
  - A12: the fair copy's title and text are stated as the tools write them:
    the title as one line, in a code span when needed, at most 256 characters;
    a text too long for a pull request is cut and followed by a note.
  - A12: the edit histories that make an issue too costly to read are those of
    the proposal's own texts and its author's comments; a comment not read to
    its end is named among those an admin removes.
  - A12: a published copy left without auto-merge can be published again,
    which asks GitHub again.
  - A12: `earlier` is a send of the same building; "arrived" means an issue
    that holds all its data, and a send that was cut short has not arrived.
  - A12: a published copy still open on an issue that was closed is closed by
    the city and its branch deleted; nothing is written on the issue.

- **v5.0.0** (2026-11, with tools v3.0.0) — **breaking** for clients that
  send proposals. Every breaking change, one line each:
  - A12 (new): a contributor sends a proposal as an issue that carries the
    proposer's own commit as a git bundle written as text, and no longer opens a pull request.
  - A11: a city that names a hub of `hub-v3.0.0` or later in `min_hub` takes
    proposals as issues and pull requests from its own people only; a client
    sends no issue to a city that has not moved.
  - A12, A6: the run of the city's workflow judges the commit on the issue with
    all thirteen rows and is the gate; a defect closes the issue as not planned
    and the proposal is sent again as a new issue.
  - A12: the city publishes a proposal as a pull request from its own branch
    `intake/<issue>-<commit>` after the OK of `proposal_reviewers` of its people
    (the proposer's never counts; 2 when the city does not say), the commit
    unchanged; nothing else is written in its locked conversation.
  - A10: CI writes no comment on a pull request; the report for people is the
    `ci-report` check's `output.summary` (the report, then the per-check texts,
    each cut with the cut stated); `output.text` stays JSON version 2 and clients
    MUST NOT parse the summary.
  - A10: a pull request made for a proposal has one check, `ci-report`, whose
    head is the commit the issue's run judged and passed (`external_id`
    `fair-copy`, `report` null, `reason` `not-the-fair-copy` when it is not).
  - A10: the result of the run on the issue is one comment of the Actions bot
    with a hidden mark line; the outcomes are `success`, `failure`, `error`.
  - A10: the markers `citygml-review-report`, `citygml-metadata` and
    `citygml-ci-retry-request` go, and so do the `<!--cp:key-->` anchors of the
    inspection text; the markers that remain head the per-check texts.
  - A8: withdrawn: a re-inspection is not requested by a comment (a pull
    request's conversation is locked, a proposal's checks are not run again,
    a proposal whose checks did not finish is sent again).
  - A5: the kind of a change is read from the change (`attribute`, `texture`,
    `geometry`) and never declared; the branch prefixes, the title prefixes
    and keywords, the class `unclassified` and the clients' duty to show
    unclassified pull requests as such go.
  - A6: thirteen rows; the `classification` gate goes.
  - A6: every file a change removes is a warning of `file-scope`.
  - A4: a replacement MAY remove the image it replaces; `texture` fails when a
    removed image is still referred to by an `imageURI` of any `.gml` of the head.
  - A1: the reason section is found by the exact string `<!--sec:reason-->`
    alone; the fallback headings, the placeholder words and the minimum length go.
  - A1, A12: in the application interface the reason is the required field
    `reason`, the kit writes the section last, and a `text` that holds the
    string is refused.
  - A2, A12: the `Rights-Text: <version>` trailer of the proposer's commit is
    the one record of the rights text agreed; a sender refuses a commit without
    it; the application interface and the issue have no `consent`.
  - A12: the application interface (interface A) is defined: its states
    (`sending`, `checking`, `screening`, `stalled`, `failed`, `returned`,
    `public`, `merged`, `closed`, `removed`), the optional `next` of a state and
    the optional `status`, `size` and `limit` of an error are what an application
    may rely on.
  - A12: a text counts as the proposer's only when its last editor is the
    proposer, nobody, or the city's Actions bot.
  - A12: an OK of the city's staff names the commit and a digest of the issue's
    title and text, and counts only while the issue's words give that digest.
  - A12: a proposal's commit holds no closing keyword with an issue after it, no
    `@` that names an account and no line that reads as someone's review, has at
    most 50 changed files, and carries no `Change-Type:`.
  - A7, Part B: a bulk submission is a plan issue; the city's staff run the
    declared tool and open one pull request a mesh; a proposal that names a
    manifest is refused.
  Additive: the declaration key `proposal_reviewers`; the trailer `Reviewed-by:`
  on the merge commit of a proposal; the optional `earlier`, `earlier_receipt`
  and `earlier_time` of a `send` and `arrived`, `closed` and `not_closed` of
  `sent`, which let a send follow an earlier one without sending the same commit
  twice. Transition: a city moves by naming a hub
  of v3 or later in `min_hub`; until then it takes pull requests as under
  v4.0.0, and the tools of v3 send it nothing. The report's form (version 2)
  and its core are unchanged.

- **v4.0.0** (2026-11, with tools v2.0.0) — **breaking** for clients.
  A9: a report's context holds only the three labels CI reads; any other
  label (the former `city-review` exception included) neither reruns the
  analysis nor makes the report stale. A8: the request options
  `citygml-retry-workflow:pr-comment.yml` and `:review-report.yml` go (no
  client wrote them; a re-run re-publishes and re-verifies anyway); CI's rule
  is the only authorization of a re-inspection. A6: the
  `freshness` row goes: a PR that is behind its base no longer fails the
  analysis. A6: a new blocking row `code-list` (fourteen
  gates) fails a PR that writes a changed value into a coded attribute when it
  is not in the local code list; unchanged values stay `plausibility` warnings. A2: a merge commit that brings in nothing of its
  own (two parents, one in the base's history, an empty `--remerge-diff`) is
  accepted; before, every merge commit was refused. A11: the city declaration
  `4dcitygml.json` has a schema (`schemas/city/4dcitygml.schema.json`), the one
  owner of its keys; `units` is not among them (the CRS and `uom` give it). A
  city names its dialect pack (`"dialect": "plateau"`), which brings the
  default `building_id` and `crs` (the city may override both) and its own
  kinds. A city that declares nothing has no dialect: its building ID is the
  `gml:id` (A2), its data are its `.gml` files (A11), and the i-UR kinds do not apply;
  the PLATEAU layout and `uro:buildingID` are no longer defaults. A PR that
  changes the declaration must conform to the schema (`file-scope`); `min_hub`
  accepts a prerelease tag (`hub-v2.0.0-rc.1`) as the release tag grammar does. The
  declaration is read at the PR's base, and a PR that changes the dialect is
  configuration only. A2: trailers are read as git reads them (the last
  paragraph, never the subject, keys regardless of case); before, a
  `Building:` anywhere in the message counted, so a subject `Building: X fix`
  and the trailer `Building: X` failed "exactly one". A2: what counts as a change is stated, and one rule
  holds for every comment and gate (before, `gml:name` / `gml:description`, `uom`
  and `codeSpace` changes read as unchanged, and the rename verdict differed
  between the reviewability and the change-summary comments). A11: the `schema` category (a dialect pack's
  edition artifacts, PLATEAU's `codelists/` and `schemas/`) is accepted;
  before, `schema-update` passed the commit gate while this gate refused its
  files. A2: a `Scope-Municipality` value has the pack's form (PLATEAU: five
  digits), and a building's municipality is only a value of that form. A11: the CI tools pin is the declaration's `tools` key
  (the commit only; its tag is resolved when shown); the `CITYGML_TOOLS_REF:`
  lines in the city workflows go, and every workflow change needs the `tooling`
  label. A file's coordinates are read in its own `srsName`, else
  the declared `crs`; a missing or unknown CRS gives no map and no 3D preview,
  never a reading as latitude and longitude. A2/A7: the
  informational trailers `Carry-Forward-From:`, `Source-To:` and
  `Attribute-Family:` and the PR template's "Source / manifest" fields go;
  what people read is generated from the history, and the provenance manifest
  (`Provenance-Manifest:`) carries the rest. A10: the freshness comment
  `citygml-base-freshness` goes. The
  resubmission comment's states are documented.
  A10: the machine report moves into the `ci-report` check run
  (`output.text`, JSON version 2, with the trusted side's `reason`;
  `output.summary` for people; `external_id` the `reportId`). The report
  comment stays as one comment per PR for people, edited in place, without a
  payload; the per-run report comments, the `citygml-report:` payload and the
  `citygml-report-run:` key go. Clients read the verdict and the A6 rows from
  the check run only; the resubmission comment's status lines go (its machine
  form is the report's `state`). One live read of the PR feeds the gates and
  the report's context, and currency is one function of the contract master.
  Compatibility is stated: what counts as breaking, that a city's lists are
  data and not contract, that readers tolerate what they do not know, and the
  report's core (A10).
  A10: the report is the current verdict of an open PR, not the record: the
  record is git and the PR, a client reads no report for a merged or closed
  PR, and a PR open across a contract version is inspected again.
  Removed as announced: the `citygml-ci-context` stamp (deprecated in v3.3.0)
  and the plausibility comment's former marker `plateau-quality-lint`
  (deprecated in v3.4.0).

- **v3.4.0** (2026-10) — the rules hold for every city's data, whatever its CityGML
  version and building ID rule. A10: the plausibility gate's marker is
  `<!-- plausibility-lint -->`; its former name `plateau-quality-lint`
  is deprecated and written beside it until v4.0.0 (clients SHOULD read the new
  name). The tool is `scripts/plausibility_lint.py`.

- **v3.3.0** (2026-10) — no rule gets stricter; what nothing enforced moves to
  Part B. A1 names the German headings and placeholders the check knows, and
  says the reason section holds the proposer's own words. A2: only the subject
  line and trailers must be English. A3 (byte-preserving edits) and A4's photo
  rights move to Part B. A6 says which checks share the `file-scope` row. A7
  lists only the manifest kinds (adding `semantic-correction`, dropping
  `schema-migration`, which A2 does not accept), says which tools re-run a
  manifest, and moves the plan issue and the dedicated account to Part B. A10:
  the `citygml-ci-context` stamp is deprecated (written until v4.0.0); clients
  read the report payload instead. The contract's lists are kept equal to the
  code by tests.

- **v3.2.0** (2026-10) — A6 gains two row statuses: `warn` (⚠️, advisory,
  does not block) and `error` (⚙️, the check could not reach a result; blocks,
  but is not the proposer's data). `minimal-diff`, `plausibility`, `topology`
  and `model` are advisory: their findings no longer block (before, a warning
  of `plausibility` could show ❌). A crashed check was shown as ❌ and read as a
  finding; it is now ⚙️. `inspection.json` rows carry `severity` and `ran`, and
  A10 lists the machine report. For submitters nothing gets stricter; clients
  that parse the signs must treat an unknown sign as not passed.

- **v3.1.0** (2026-09) — adds A11 (what a city repository accepts: data,
  documents, configuration, the verified CI tools pin; code is rejected with
  guidance) folded into the `file-scope` gate, and the maintainer label
  `tooling` (A9). Clarifies that `other` covers documentation and
  configuration, not code. Additive for every data submission; a code change
  proposed to a city repository was never part of the contract.

- **v3.0.0** (2026-09) — **breaking**: A5 makes classification mandatory for
  data PRs and adds the `classification` gate (fourteen gates, A6). Until now
  CI silently treated an unclassified data PR as `attribute`; from v3.0.0 it
  is rejected with guidance. Transition: CI releases that implement v3.0.0
  block by default; a city may set the repository variable
  `CITYGML_CLASSIFICATION_WARN_ONLY=true` for its first release under v3.0.0,
  which posts the same guidance as an advisory instead of blocking. No
  third-party client had been published under v2, so no longer window is
  needed. Also: the contract is declared the highest
  authority and the official tools reference clients; review clients must
  show every PR and must not re-implement gates (A5, A6); the `geometry`
  class and its prefixes/keywords, which CI already accepted, are documented;
  `Lifecycle-Manifest:`, `Scope-Municipality:` and the complete list of
  trailers the gates read are documented (A2, A7); the re-inspection request interface (A8), the
  labels CI reads (A9), and the comment markers (A10) are documented; Part B
  covers automated and AI-assisted clients. Every v2.1.0 submission that was
  classifiable remains valid.

- **v2.1.0** (2026-09) — adds A7 (bulk submissions: provenance manifest,
  `Provenance-Manifest:` trailer, verify-by-reproduction), the
  `identity-baseline` / `identity-correction` change types with their
  trailers, and the thirteenth gate `reproduction` (A6). Additive: every v2.0.0
  submission remains valid.

- **v2.0.0** (2026-09) — first published version. Formalizes: sec:reason
  anchor, building trailers + Change-Type exceptions, byte-preserving edits,
  texture R1, branch/title classification, cp:key inspection comments,
  repo-language convention, `Created-By:` client identification.
