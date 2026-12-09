# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Static checks for every GitHub Actions workflow in tools and the city repositories.

These catch the mistakes that only surface after a push (a workflow file that GitHub
refuses to start, an unpinned action, a missing permission block) without needing
PyYAML: the checks are line-based on purpose so they run in any environment.
"""

import re
import unittest
from pathlib import Path

from tests import city_checkouts

ROOT = Path(__file__).resolve().parent.parent.parent
TOOLS = Path(__file__).resolve().parent.parent
# The city checkouts next to this one carry the same suffix (tools -> city-template; a development
# copy tools<suffix> -> city-template<suffix>), as tests/test_operator_explanation.py resolves them.
# Without the suffix the city workflows of the development copies were never linted.
SUFFIX = TOOLS.name.removeprefix("tools")
CITY_REPOS = [p for p in [ROOT / f"city-template{SUFFIX}", *sorted(ROOT.glob(f"sample-*-station{SUFFIX}"))]
              if p.is_dir()]
# The city's intake workflow, held here and taken over by the city template (v3): linted as a city's.
TEMPLATE = ROOT / f"city-template{SUFFIX}"
INTAKE = TOOLS / "kit" / "workflow" / "intake.yml"
# The run that judges a proposal on its issue (#115), held and taken over in the same way.
CHECKS = TOOLS / "kit" / "workflow" / "proposal-checks.yml"
PIN_STEP = re.compile(r"      - name: Read the tools pin \(tools in 4dcitygml\.json\)\n.*?>> \"\$GITHUB_ENV\"\n", re.S)
# The trusted side: workflows that run .github/scripts from the default branch with a write token.
TRUSTED_WORKFLOWS = ("pr-comment.yml", "review-report.yml")   # v2.0.0 T5: no freshness workflow; v3: no re-check workflow

SHA_PIN = re.compile(r"^\s*-?\s*uses:\s*([^\s@#]+)@([0-9a-f]{40})\b")
USES = re.compile(r"^\s*-?\s*uses:\s*(\S+)")


def workflows() -> list[Path]:
    files: list[Path] = []
    for repo in [TOOLS, *CITY_REPOS]:
        files.extend(sorted((repo / ".github" / "workflows").glob("*.yml")))
    return files + sorted((TOOLS / "kit" / "workflow").glob("*.yml"))


def job_level_ifs(text: str) -> list[str]:
    """`if:` lines indented exactly one level under `jobs:` (4 spaces) = job conditions."""
    out, in_jobs = [], False
    for line in text.splitlines():
        if re.match(r"^jobs:\s*$", line):
            in_jobs = True
            continue
        if in_jobs and re.match(r"^\S", line):
            in_jobs = False
        if in_jobs and re.match(r"^    if:", line):
            out.append(line.strip())
    return out


def trusted_setup_block(text: str) -> str:
    """A trusted workflow's first two steps (checkout, setup-python), without comment lines."""
    lines = [line for line in text.splitlines() if not line.strip().startswith("#")]
    start = next(i for i, line in enumerate(lines) if re.match(r"^\s*- uses: actions/checkout@", line))
    end = next(i for i, line in enumerate(lines) if i > start and "python-version:" in line)
    return "\n".join(lines[start:end + 1])


class WorkflowLintTest(unittest.TestCase):
    def test_workflows_exist(self) -> None:
        # the tools repository ships one release workflow (hub-v1.2: the hub zip is the only
        # distribution); city repositories add theirs when checked out next to it
        self.assertGreaterEqual(len(workflows()), 1)

    def test_every_action_is_pinned_to_a_commit_sha(self) -> None:
        # A5: moving tags (v4, main, latest) are not allowed in any workflow.
        bad = []
        for wf in workflows():
            for line in wf.read_text(encoding="utf-8").splitlines():
                m = USES.match(line)
                if m and not m.group(1).startswith("./") and not SHA_PIN.match(line):
                    bad.append(f"{wf.parent.parent.parent.name}/{wf.name}: {line.strip()}")
        self.assertEqual(bad, [], "unpinned actions:\n" + "\n".join(bad))

    def test_no_runner_only_functions_in_job_conditions(self) -> None:
        # hashFiles() is evaluated on the runner and is unavailable in job-level `if:`;
        # GitHub then refuses to start the workflow at all (0 jobs, conclusion failure).
        bad = []
        for wf in workflows():
            for cond in job_level_ifs(wf.read_text(encoding="utf-8")):
                if "hashFiles(" in cond:
                    bad.append(f"{wf.parent.parent.parent.name}/{wf.name}: {cond}")
        self.assertEqual(bad, [], "hashFiles in job-level if:\n" + "\n".join(bad))

    def test_every_workflow_declares_permissions(self) -> None:
        # Least privilege: the token scope must be explicit (top-level or per job).
        bad = []
        for wf in workflows():
            text = wf.read_text(encoding="utf-8")
            if not re.search(r"^\s*permissions:", text, re.M):
                bad.append(f"{wf.parent.parent.parent.name}/{wf.name}")
        self.assertEqual(bad, [], "workflows without a permissions block:\n" + "\n".join(bad))

    def test_no_moving_tools_reference(self) -> None:
        # City workflows fetch shared logic at an immutable commit SHA, never a branch.
        bad = []
        for wf in workflows():
            for line in wf.read_text(encoding="utf-8").splitlines():
                m = re.match(r"^\s*CITYGML_TOOLS_REF:\s*(\S+)", line)
                if m and not re.fullmatch(r"[0-9a-f]{40}", m.group(1)):
                    bad.append(f"{wf.parent.parent.parent.name}/{wf.name}: {line.strip()}")
        self.assertEqual(bad, [], "\n".join(bad))

    def test_pull_request_target_checkouts_do_not_keep_credentials(self) -> None:
        # A1: a workflow triggered by pull_request_target must not leave a writable token in
        # a checkout of untrusted code.
        bad = []
        for wf in workflows():
            text = wf.read_text(encoding="utf-8")
            if "pull_request_target" not in text:
                continue
            for m in re.finditer(r"uses:\s*actions/checkout@[0-9a-f]{40}[^\n]*\n((?:\s{8,}[^\n]*\n)*)", text):
                block = m.group(1)
                if "persist-credentials: false" not in block:
                    bad.append(f"{wf.parent.parent.parent.name}/{wf.name}")
                    break
        self.assertEqual(bad, [], "pull_request_target checkout keeps credentials:\n" + "\n".join(bad))

    def test_pull_request_target_never_checks_out_the_head(self) -> None:
        # A pwn request: a base-context write token with the pull request's code. No workflow that
        # pull_request_target starts names the head anywhere (ref, sha, branch or repository).
        bad = []
        for wf in workflows():
            text = wf.read_text(encoding="utf-8")
            if "pull_request_target" not in text:
                continue
            for line in text.splitlines():
                if not line.strip().startswith("#") and re.search(r"github\.event\.pull_request\.head|github\.head_ref", line):
                    bad.append(f"{wf.parent.parent.parent.name}/{wf.name}: {line.strip()}")
        self.assertEqual(bad, [], "pull_request_target names the head:\n" + "\n".join(bad))

    def test_the_intake_workflow_runs_the_pinned_tools_and_nothing_else(self) -> None:
        # v3: the city's intake takes its scripts from the tools at the declaration's pin, as the
        # analysis does; it is not switched off by CITYGML_CI (it keeps image data from being
        # published), and only its job holds a token that may write
        text = INTAKE.read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"^  (\w+):", text.split("\non:\n", 1)[1].split("\n\n", 1)[0], re.M),
                         ["issues", "issue_comment", "pull_request_target"])
        body = text.split("\non:\n", 1)[1]                                  # the workflow below its header's comments
        self.assertNotIn("CITYGML_CI", body)
        self.assertNotIn("workflow_dispatch", body)
        self.assertIn("\npermissions: {}\n", text)
        self.assertEqual(re.findall(r"^      (\S+): (\w+)", text.split("    permissions:\n", 1)[1].split("    steps:", 1)[0], re.M),
                         [("contents", "read"), ("issues", "write"), ("pull-requests", "write")])
        self.assertIn("ref: ${{ github.event.repository.default_branch }}", text)
        self.assertIn("ref: ${{ env.CITYGML_TOOLS_REF }}", text)
        self.assertEqual(text.count("persist-credentials: false"), text.count("uses: actions/checkout@"))
        scripts = re.findall(r"run: python3 \.citygml-ci/(\S+)", text)
        self.assertEqual(scripts, ["kit/workflow/pull_request_lock.py", "kit/workflow/issue_out_of_sight.py"])
        self.assertTrue(all((TOOLS / script).is_file() for script in scripts), scripts)
        lock = text[text.index("- name: Lock"):text.index("run: python3 .citygml-ci/kit/workflow/pull_request_lock.py")]
        self.assertIn("if: github.event_name == 'pull_request_target' && github.event.action == 'opened'", lock)

    def test_the_proposal_checks_judge_without_a_token_that_writes_and_write_without_the_proposal(self) -> None:
        # #115: the run on the issue. `issues` and `issue_comment` start the default branch's workflow for anyone who can
        # write an issue, so the proposer's commit is data: the job that touches it may only read, the step that judges it
        # holds no token, and the job that writes fetches the kit alone and is handed two commit ids and rows of text
        text = CHECKS.read_text(encoding="utf-8")
        body = text.split("\non:\n", 1)[1]                                 # the workflow below its header's comments
        self.assertEqual(re.findall(r"^  (\w+):\n    types: \[(.*)\]$", body.split("\n\n", 1)[0], re.M),
                         [("issues", "edited"), ("issue_comment", "edited")])
        for absent in ("pull_request_target", "github.event.pull_request", "head_ref", "workflow_dispatch", "workflow_run", "CITYGML_CI"):
            self.assertNotIn(absent, body, absent)
        self.assertIn("\npermissions: {}\n", text)
        self.assertEqual(re.findall(r"^  (\w+):$", body.split("\njobs:\n", 1)[1], re.M), ["read", "judge", "write"])
        read, rest = body.split("\n  read:\n", 1)[1].split("\n  judge:\n", 1)
        judge, write = rest.split("\n  write:\n", 1)
        allowed = lambda job: re.findall(r"^      (\S+): (\w+)", job.split("    permissions:\n", 1)[1].split("    outputs:", 1)[0].split("    steps:", 1)[0], re.M)   # noqa: E731
        self.assertEqual(allowed(read), [("contents", "read"), ("issues", "read"), ("pull-requests", "read")])
        self.assertEqual(allowed(judge), [("contents", "read"), ("issues", "read"), ("pull-requests", "read")])
        self.assertEqual(allowed(write), [("contents", "read"), ("issues", "write"), ("pull-requests", "read")])      # the last: nothing is written beside a pull request
        self.assertEqual(text.count("persist-credentials: false"), text.count("uses: actions/checkout@"))
        # one commit of the city's main for the whole run: `read` checks out the default branch and names the commit,
        # `judge` and `write` check out that commit, so a main that moves while the run goes is not a second base
        self.assertEqual(text.count("ref: ${{ github.event.repository.default_branch }}"), 1)
        self.assertEqual(text.count("ref: ${{ needs.read.outputs.base }}"), 2)
        self.assertEqual(text.count("ref: ${{ env.CITYGML_TOOLS_REF }}"), 3)
        self.assertEqual(re.findall(r"^\s+ref: (.*)$", body, re.M), ["${{ github.event.repository.default_branch }}", "${{ env.CITYGML_TOOLS_REF }}"] + ["${{ needs.read.outputs.base }}", "${{ env.CITYGML_TOOLS_REF }}"] * 2)
        self.assertIn("ref: ${{ github.event.repository.default_branch }}", read)
        # one run an issue, cancelled only by the proposer's newer event; the job starts for the proposer's edit of an own text
        self.assertIn("\nconcurrency:\n  group: proposal-checks-${{ github.event.issue.number }}-${{ github.event.sender.login == "
                      "github.event.issue.user.login && 'proposer' || github.run_id }}\n  cancel-in-progress: true\n", body)
        self.assertIn("    if: >-\n      !github.event.issue.pull_request && github.event.issue.state == 'open'\n"
                      "      && github.event.sender.login == github.event.issue.user.login\n"
                      "      && (github.event_name == 'issues' || github.event.comment.user.login == github.event.issue.user.login)\n", read)
        self.assertNotIn("\n    needs:", read)
        self.assertIn("    needs: read\n    if: needs.read.outputs.head != ''\n", judge)
        self.assertIn("    needs: [read, judge]\n    if: ${{ !cancelled() && needs.read.result == 'success' && needs.read.outputs.head != '' }}\n", write)
        # the steps that run the tools, in their order, and which of them holds a token
        self.assertEqual(re.findall(r"run: python3? \.citygml-ci/(.+)", read), ["scripts/intake.py run read"])
        self.assertEqual(re.findall(r"run: python3? \.citygml-ci/(.+)", judge), ["scripts/intake.py run read", "scripts/intake.py run judge"])
        self.assertEqual(re.findall(r"run: python3? \.citygml-ci/(.+)", write), ["kit/workflow/issue_run.py write"])
        self.assertTrue((TOOLS / "scripts" / "intake.py").is_file() and (TOOLS / "kit" / "workflow" / "issue_run.py").is_file())
        reading, judging = judge[judge.index("- name: Read the proposal out of the issue"):].split("- name: Judge the proposal's commit", 1)
        self.assertIn("GH_TOKEN: ${{ github.token }}", reading.split("\n\n", 1)[0])
        for held in ("github.token", "secrets.", "GH_TOKEN", "GITHUB_TOKEN"):
            self.assertNotIn(held, reading.split("\n\n", 1)[1] + judging, held)        # from the reading on, no step of `judge` holds a token
        self.assertEqual(body.count("GH_TOKEN: ${{ github.token }}"), 3)                # the reading (twice: a job's files do not reach another job), and the writing
        self.assertIn("GH_TOKEN: ${{ github.token }}", read)
        self.assertNotIn("        env:\n          CITYGML_TOOLS:", reading)
        # the judging step is told one thing, where the toolchain is: by that the checks know that they are in the run
        # and judge every row there (scripts/judge_change.py TOOLCHAIN, read by scripts/intake.py `run`)
        from scripts import judge_change
        self.assertEqual(tuple(re.findall(r"^          (\w+): /home/runner/tools/\S+$", judging, re.M)), judge_change.TOOLCHAIN)
        self.assertEqual(re.findall(r"^          (\w+):", judging.split("        env:\n", 1)[1], re.M), list(judge_change.TOOLCHAIN))
        self.assertIn("for name in judge_change.TOOLCHAIN", (TOOLS / "scripts" / "intake.py").read_text(encoding="utf-8"))
        header = text.split("\nname: ", 1)[0]
        for said in ("judges every row", "val3dity toolchain", "read the proposal's files as data", "never passes"):
            self.assertIn(said, header, said)
        self.assertNotIn("steps.read.outputs.head", judge.split("- name: Check that it is the proposal the first read named", 1)[1].split("run: |", 1)[1].split("- uses:", 1)[1])   # the job's own `if` says that there is a proposal
        for needed in ('if [ -z "$HEAD" ]', '"$HEAD" != "$NAMED_HEAD"', '"$BASE" != "$NAMED_BASE"', "exit 1"):
            self.assertIn(needed, judge, needed)                                        # what is judged is what `write` will name
        self.assertLess(judge.index("- name: Check that it is the proposal"), judge.index("uses: actions/setup-python@"))
        for job in (read, judge):
            self.assertIn("fetch-depth: 0", job)
            self.assertNotIn("sparse-checkout", job)
        self.assertEqual(re.findall(r"^      (\w+): \$\{\{ steps\.(\w+)\.outputs\.(\w+) \}\}", read.split("    outputs:\n", 1)[1], re.M),
                         [("head", "read", "head"), ("base", "read", "base")])
        self.assertEqual(re.findall(r"^      (\w+): \$\{\{ steps\.(\w+)\.outputs\.(\w+) \}\}", judge.split("    outputs:\n", 1)[1], re.M),
                         [("found", "judge", "found")])
        for absent in ("fetch-depth", "setup-python", "actions/cache", "pip install", "scripts/"):
            self.assertNotIn(absent, write, absent)                                     # the kit alone, on the runner's own Python
        self.assertIn("sparse-checkout: kit\n", write)
        self.assertEqual(re.findall(r"^          (HEAD|BASE): \$\{\{ needs\.read\.outputs\.(\w+) \}\}$", write, re.M), [("HEAD", "head"), ("BASE", "base")])
        self.assertIn("          FOUND: ${{ needs.judge.result == 'success' && needs.judge.outputs.found || '' }}\n", write)
        self.assertNotIn("needs.", write.split("        env:\n", 1)[1].split("        run:", 1)[1])   # handed as data, never written into a command
        # GitHub's documentation does not say what a job that failed hands on: an output is read only from a job whose
        # result is checked to be success, in the same condition (`read`, in the job's `if`) or the same expression (`judge`)
        for job_name in ("read", "judge"):
            for line in write.splitlines():
                if f"needs.{job_name}.outputs" in line:
                    self.assertIn(f"needs.{job_name}.result == 'success'", line if job_name == "judge" else write.split("    steps:", 1)[0], line)
        self.assertEqual(sorted(set(re.findall(r"needs\.(\w+)\.outputs", write))), ["judge", "read"])
        # the job that holds `issues: write` neither checks out nor runs what the proposer sent: no pull request's or issue's
        # ref, no setup of a toolchain, no bundle; it takes only the default branch's declaration and the tools' kit
        for absent in ("issue.number", "bundle", "unzip", "pip install", "java", "val3dity", "intake.py", "run judge", "github.event.issue.body"):
            self.assertNotIn(absent, write.split("    steps:", 1)[1].replace("github.event.issue.number", ""), absent)
        for job in (read, judge):
            self.assertNotIn("issues: write", job)
        # intended duplicates, proven equal: the pin is read as intake.yml reads it, in all three jobs, and in the template's
        # review-report.yml, which fetches the kit for the pull request's one check
        review = TEMPLATE / ".github" / "workflows" / "review-report.yml"
        if not review.is_file():
            city_checkouts.missing("no city-template checkout next to tools")
        pins = PIN_STEP.findall(text) + PIN_STEP.findall(INTAKE.read_text(encoding="utf-8")) + PIN_STEP.findall(review.read_text(encoding="utf-8"))
        self.assertEqual((len(pins), len(set(pins))), (5, 1))

    def test_the_city_template_holds_the_kit_workflows_byte_for_byte(self) -> None:
        # the two workflows are written here and taken over by the template (and, byte for byte, by the practice cities)
        if not TEMPLATE.is_dir():
            city_checkouts.missing("no city-template checkout next to tools")
        for source in (INTAKE, CHECKS):
            self.assertEqual((TEMPLATE / ".github" / "workflows" / source.name).read_bytes(), source.read_bytes(), source.name)

    def test_the_proposal_checks_set_the_toolchain_up_as_the_analysis_does(self) -> None:
        # the same steps and the same cache key as pr-analysis.yml of the template: a cache saved by a run on the
        # default branch (as every run on an issue is) is the one the pull requests' runs read too
        if not CITY_REPOS:
            city_checkouts.missing("no city repository checked out next to tools")
        analysis = (CITY_REPOS[0] / ".github" / "workflows" / "pr-analysis.yml").read_text(encoding="utf-8")
        text = CHECKS.read_text(encoding="utf-8")

        def step(workflow: str, begins: str) -> str:
            """A step of a workflow, from the line it begins with, without its `if:` and comment lines."""
            lines = workflow[workflow.index(begins):].split("\n\n", 1)[0].splitlines()
            return "\n".join(line for line in lines if not line.strip().startswith(("if:", "#")))
        for begins in ("- uses: actions/setup-python@", "- name: Install dependencies", "- name: Set up Java", "- name: Restore val3dity toolchain",
                       "- name: Build val3dity + fetch citygml-tools", "- name: Save val3dity toolchain"):
            self.assertEqual(step(text, begins), step(analysis, begins), begins)
        for begins in ("- name: Install dependencies", "- name: Build val3dity + fetch citygml-tools"):
            self.assertIn("retry ", step(text, begins), begins)         # a fetch that fails for a moment is tried again inside the step (#115, list I19)
        self.assertIn("runs-on: ubuntu-24.04", text)
        # S3: the cache is saved right after the toolchain was built and before any step reads a proposer's data, never at the
        # job's end (a plain actions/cache would save there, after the programs of the toolchain judged strangers' files)
        for name, workflow, reads in (("proposal-checks.yml", text, "- name: Judge the proposal's commit"),
                                      ("pr-analysis.yml", analysis, '- name: "Topology gate')):
            self.assertNotRegex(workflow, r"actions/cache@", name)
            pins = set(re.findall(r"uses: actions/cache/(?:restore|save)@([0-9a-f]{40}) # (v[\d.]+)", workflow))
            self.assertEqual(len(pins), 1, name)                                       # one commit, one release, for both
            self.assertEqual(len(re.findall(r"uses: actions/cache/(?:restore|save)@", workflow)), 2, name)
            self.assertLess(workflow.index("- name: Restore val3dity toolchain"), workflow.index("- name: Build val3dity"), name)
            built = workflow.index("- name: Build val3dity")
            saved = workflow.index("- name: Save val3dity toolchain")
            self.assertLess(built, saved, name)
            self.assertLess(saved, workflow.index(reads), name)
            self.assertEqual(workflow[built:saved].count("- name:"), 1, name)           # the save step directly follows the build step
            self.assertIn("steps.v3dcache.outputs.cache-hit != 'true'", workflow[saved:].split("\n\n", 1)[0], name)    # on a miss only
        for name in ("CITYGML_TOOLS", "VAL3DITY_CMD"):
            line = re.search(rf"^\s+{name}: \S+$", text, re.M)
            self.assertTrue(line and line.group(0).strip() in analysis, name)

    def test_step_names_and_run_lines_do_not_break_yaml(self) -> None:
        # A plain scalar ends at ": " — a step name like "Build (x: y)" makes GitHub refuse the
        # file. Line-based on purpose (no PyYAML in CI), so it runs everywhere.
        bad = []
        for wf in workflows():
            for line in wf.read_text(encoding="utf-8").splitlines():
                m = re.match(r"^\s*-?\s*(name|run):\s*(?![|>'\"])(.*)$", line)
                if m and ": " in m.group(2):
                    bad.append(f"{wf.parent.parent.parent.name}/{wf.name}: {line.strip()}")
        self.assertEqual(bad, [], "': ' inside a plain scalar:\n" + "\n".join(bad))

    def test_the_issue_forms_keep_the_organisation_defaults(self) -> None:
        # D-5-4: with templates of its own, tools did not inherit the organisation's config.yml
        text = (TOOLS / ".github" / "ISSUE_TEMPLATE" / "config.yml").read_text(encoding="utf-8")
        self.assertIn("\nblank_issues_enabled: true\n", text)
        self.assertEqual(re.findall(r"^\s+url: (\S+)$", text, re.M), ["https://github.com/4dcitygml/.github/security/advisories/new"])

    def test_every_tools_workflow_carries_the_copy_switch(self) -> None:
        # A development copy sets CITYGML_CI=off to skip every automatic run; the entry job of
        # each workflow carries the condition, and a manual run is always allowed.
        switch = "if: vars.CITYGML_CI != 'off' || github.event_name == 'workflow_dispatch'"
        for wf in sorted((TOOLS / ".github" / "workflows").glob("*.yml")):
            text = wf.read_text(encoding="utf-8")
            if "\n  workflow_call:\n" in text and "\n  push:\n" not in text:
                continue   # a called workflow (release-publish.yml) runs only when a switched one calls it
            self.assertIn(switch, text, wf.name)
            self.assertIn("workflow_dispatch:", text, wf.name)

    def test_the_windows_build_is_the_only_job_no_windows_skips(self) -> None:
        # CITYGML_CI=no-windows (a development copy) skips the Windows runner, the costliest,
        # and nothing else; a manual run still builds it. Production sets nothing.
        condition = "if: vars.CITYGML_CI != 'no-windows' || github.event_name == 'workflow_dispatch'"
        text = (TOOLS / ".github" / "workflows" / "release-hub.yml").read_text(encoding="utf-8")
        job = text[text.index("\n  windows:\n"):]
        job = job.split("\n    steps:", 1)[0]
        self.assertIn(condition, job)
        self.assertIn("runs-on: windows-latest", job)
        for wf in sorted((TOOLS / ".github" / "workflows").glob("*.yml")):
            self.assertEqual(wf.read_text(encoding="utf-8").count("no-windows'"), 1 if wf.name == "release-hub.yml" else 0, wf.name)
            if wf.name != "release-hub.yml":
                self.assertNotIn("runs-on: windows", wf.read_text(encoding="utf-8"), wf.name)

    def test_trusted_workflows_share_one_setup_block(self) -> None:
        # S7 (maintainer, 2026-09-30): no composite action and no merged workflow; instead the
        # four trusted workflows of every city start with the same two steps, so none of them can
        # drift to checking out PR code, keeping a token or running another Python. The pins move
        # together: the blocks must equal each other, whatever version they pin.
        blocks, missing = {}, []
        for repo in CITY_REPOS:
            for name in TRUSTED_WORKFLOWS:
                wf = repo / ".github" / "workflows" / name
                if wf.is_file():
                    blocks[f"{repo.name}/{name}"] = trusted_setup_block(wf.read_text(encoding="utf-8"))
                else:
                    missing.append(f"{repo.name}/{name}")
        if not CITY_REPOS:
            city_checkouts.missing("no city repository checked out next to tools")
        self.assertEqual(missing, [], "trusted workflows missing")
        first = next(iter(blocks.values()))
        for line in ("ref: ${{ github.event.repository.default_branch }}", "persist-credentials: false",
                     "sparse-checkout: .github/scripts", "- uses: actions/setup-python@", "python-version: '3.12'"):
            self.assertIn(line, first)
        differ = [name for name, block in blocks.items() if block != first]
        self.assertEqual(differ, [], f"setup block differs from {next(iter(blocks))}:\n" + "\n".join(differ))

    def test_release_workflows_smoke_test_their_archives(self) -> None:
        # The distribution must be exercised (extracted and imported) before it is uploaded:
        # both build jobs run scripts/verify_bundle.py (the Windows job twice, once under the
        # bundled python.exe), and the same script runs in tests/test_bundle.py.
        text = (TOOLS / ".github" / "workflows" / "release-hub.yml").read_text(encoding="utf-8")
        self.assertEqual(text.count("run: python3 scripts/verify_bundle.py") + text.count("run: python scripts/verify_bundle.py"), 2)
        self.assertIn("verify_bundle.py $zip --flavor windows --git-smoke", text)

    def test_release_builds_run_on_every_pull_request_that_changes_what_they_pack(self) -> None:
        # A path the archive carries but the pull_request filter leaves out (dialects/, schemas/, LICENSE, NOTICE
        # before 2026-12-02) let a change to it reach a release without a PR build of the archive.
        from scripts import build_bundle, build_common_tools
        hub = {src.relative_to(TOOLS).as_posix() for flavor in build_bundle.FLAVORS
               for src, _, _ in build_bundle.manifest(TOOLS, flavor)}
        tools = set(build_common_tools.source_files(TOOLS))
        for workflow, packed in (("release-hub.yml", hub | {"scripts/build_bundle.py", "scripts/verify_bundle.py"}),
                                 ("release-tools.yml", tools | {"scripts/build_common_tools.py"})):
            filters = pull_request_paths((TOOLS / ".github" / "workflows" / workflow).read_text(encoding="utf-8"))
            self.assertTrue(filters, workflow)
            missed = sorted(p for p in packed | {f".github/workflows/{workflow}"} if not any(f.fullmatch(p) for f in filters))
            self.assertEqual(missed, [], f"{workflow}: on.pull_request.paths leaves out what the archive carries")


def pull_request_paths(text: str) -> "list[re.Pattern]":
    """The globs under on.pull_request.paths, as patterns (GitHub's glob: ** any path, * one name)."""
    block = re.search(r"^  pull_request:\n    paths:\n((?:      (?:- .*|#.*)\n)+)", text, re.M)
    globs = re.findall(r"^      - '([^']+)'", block.group(1), re.M) if block else []
    return [re.compile(".*".join("[^/]*".join(map(re.escape, part.split("*"))) for part in g.split("**"))) for g in globs]


if __name__ == "__main__":
    unittest.main()
