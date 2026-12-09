#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The city's intake of proposals sent through issues, with the city's checks (#106).

    GH_TOKEN=... REPO=owner/name python3 scripts/intake.py list
    GH_TOKEN=... REPO=owner/name python3 scripts/intake.py show    <number> --out out --clone <intake's clone>
    GH_TOKEN=... REPO=owner/name python3 scripts/intake.py publish <number> --reviewed <commit id> --clone <intake's clone>
    (and return, delete, delete-comment: the commands of kit/issue_stage/city_intake.py)
    python3 scripts/intake.py run read | run judge      (the city's workflow: kit/workflow/issue_run.py)

This entry puts three things together and does nothing else: the kit's intake
(kit/issue_stage/city_intake.py), the rows that judge a commit by itself
(scripts/judge_change.py, the one owner of which rows apply and how each is judged), and the
declaration's one reader (scripts/city_declaration.py), which says how many of the city's
people look before a proposal is published. When one
of the city's staff takes a proposal up (`show`, `publish`), its commit is judged with the
rows the proposer's tool ran before sending; a row that its pull request would fail refuses
it (no OK, not published), a row's note is put before the person with the rest.

The kit is the lower layer and reads nothing of scripts/ or tools/: the checks and the reader are
handed into it here, in the forms the kit lays down (issue_receiving.CHECKS, REVIEWERS). The kit's own entry runs
without them, for its tests and for a city that has no checks.

The same checks judge a proposal on its issue, in a workflow run of the city's repository (`run`): the
run's steps are the kit's (kit/workflow/issue_run.py), and what they need of the issue stage and of the
checks is handed in here, since a folder of the kit reads no other. That run is the gate (#115), so it
judges every row: this entry tells the checks that they are in the run by handing them the run's
toolchain (judge_change.TOOLCHAIN, from the variables the workflow sets, as the pull request's analysis
reads them). On a person's computer nothing is handed in, and the rows that need the toolchain or a
package are not judged there.
"""
from __future__ import annotations

import functools
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _folder in (ROOT, ROOT / "kit"):          # the tools checkout, and the kit's packages
    if str(_folder) not in sys.path:
        sys.path.insert(0, str(_folder))

from issue_stage import issue_intake, issue_receiving  # noqa: E402
from scripts import city_declaration, judge_change  # noqa: E402
from shared import git_client  # noqa: E402

NOT_RUN = ("the city's checks could not be run on this computer ({error}): no proposal is refused for it, "
           "and none gets an OK until they run")
NOT_JUDGED = "the run could not judge every row ({rows}): that is no refusal, and nothing is decided"


def checks(repo, tree, base: str, head: str, title: str, text: str, toolchain: "dict | None" = None) -> list:
    """The city's checks in the kit's form (issue_receiving.CHECKS; `repo` holds base and head, `tree` is the folder with the head's files): every row that refuses (what
    the pull request's merge gate refuses: a failed row, and one that could not be judged) or
    notes, with its name and its findings. toolchain: as judge_change.judge takes it (None on a
    person's computer; the run's commands in the run on an issue). In the run a row that could not
    be judged (status `error`: a toolchain or package missing) is no finding about the proposal: the
    judging did not finish (ValueError, so the result is an `error` and closes nothing; the rows' findings
    are printed as the run's annotations, on stderr), where on a
    person's computer such a row refuses. A row that fails is a finding all the same: with one the
    checks are given, the row that could not run among them, and the proposal is refused."""
    try:
        rows = judge_change.judge(tree, base, head, title, text, toolchain=toolchain, as_proposal=True, repo=repo)   # a proposal sent as an issue
    except Exception as exc:  # noqa: BLE001 - not judged: the kit gives no OK
        raise ValueError(NOT_RUN.format(error=f"{type(exc).__name__}: {exc}")) from exc
    not_judged = [row for row in rows if row["status"] == "error"]
    if toolchain is not None and not_judged and not any(row["status"] == "fail" for row in rows):
        for row in not_judged:      # why, on the run's page: the result on the issue names the rows only
            for finding in judge_change.findings(row):
                print(annotation(f"{row['label']}: {finding}"), file=sys.stderr)
        raise ValueError(NOT_JUDGED.format(rows=", ".join(row["label"] for row in not_judged)))
    refusing, noted = judge_change.blocking(rows), judge_change.noted(rows)
    return [(row["label"], row in refusing, judge_change.findings(row)) for row in rows if row in refusing or row in noted]


def annotation(line: str) -> str:
    """A line as an error annotation of the workflow run (GitHub's workflow command, with the escaping its
    data needs: %, CR, LF); outside GitHub Actions the line as it is."""
    if not os.environ.get("GITHUB_ACTIONS"):
        return line
    return "::error::" + line.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def as_the_api_account() -> list:
    """The leading arguments of git's calls that talk to GitHub: the push goes out as the account whose token the API calls use
    (GH_TOKEN), not as whoever the computer's own helpers know. The helper is a line of shell that reads GH_TOKEN where git runs
    it: the token is on no command line and is handed over by nobody here."""
    helper = '!f() { echo username=x-access-token; echo "password=$GH_TOKEN"; }; f'
    return ["-c", "credential.helper=", "-c", f"credential.https://github.com.helper={helper}"]


reviewers = city_declaration.reviewers      # how many people the declaration asks for, in the kit's form (issue_receiving.REVIEWERS)


def main(argv=None, **given) -> None:
    """The kit's command line, handed the city's checks and the declaration's reader; `given` as
    city_intake.main takes it (tests). `run <step>` is a step of the workflow run that judges a
    proposal on its issue, handed the issue stage's reading and receiving and the same checks,
    which are told there that they are in the run (its toolchain)."""
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["run"]:
        from workflow import issue_run      # the run's steps: not needed (and not shipped) where only `checks` is used, as in the hub
        toolchain = {name: os.environ[name] for name in judge_change.TOOLCHAIN if os.environ.get(name)}
        return issue_run.main(argv[1:], load=issue_intake.load, received=issue_receiving.received,
                              refused=issue_receiving.REFUSED, checks=functools.partial(checks, toolchain=toolchain))
    from issue_stage import city_intake     # the city people's command line: not shipped with the hub, which uses `checks` only
    with git_client.credentials(as_the_api_account):
        city_intake.main(argv, checks=checks, reviewers=reviewers, **given)


if __name__ == "__main__":
    main()
