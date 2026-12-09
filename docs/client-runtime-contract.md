<!-- Copyright (c) 2026 4dcitygml -->
<!-- SPDX-License-Identifier: Apache-2.0 -->

# Client runtime contract (runtime-v1)

The [PR Exchange Contract](exchange-contract.md) governs what a submission
must look like. This document governs the other side: how the tools that run
on a contributor's computer are installed, started, kept up to date and kept
apart per city. It is the **internal contract of 4dcitygml's own clients** — the hub, the
editors and the launchers — and of any future version of them built from
shared modules. Third-party tools are not expected to follow it: the shared
core offered to them covers the contract-facing and GitHub-facing parts only
(submission format, CI output, GitHub API), not this runtime, so they keep
their own settings, clones and ports and nothing here can collide with them.

Rules of change: additive only within runtime-v1 (new keys, new endpoints,
new files). Renaming or removing anything here is runtime-v2 and needs a
migration in the hub, which writes the launcher copy and tidies what older
versions left (sections 3 and 4).

## 1. One process per clone

- A tool process is bound to exactly one city clone for its whole life. It
  reads the city (theme, logo, language, data, sync target, where proposals go) from
  that clone's `4dcitygml.json`, never from the environment after start-up.
- Several cities are several processes of the same installed code, on
  different ports. A process never serves two clones.
- The city identity is `owner/repo` in lower case (the `repo` field of
  `4dcitygml.json`, normalised from `owner/repo`, `https://github.com/…` or
  `git@github.com:…` forms).

## 2. How a process is started

| Channel | Meaning |
|---|---|
| `CITYGML_UPSTREAM=<owner/repo>` | Which city's clone to use. Selects the clone only; a clone whose `4dcitygml.json` names another city is not adopted (the process opens its setup screen instead). |
| `CITYGML_HUB_TAG=<hub-vX.Y.Z>` | The version being started (the launcher passes the folder name). Used for the update banner and `min_hub`. |
| `--city <owner/repo>` | The city the launcher started (the launchers pass it). A later start finds this hub by it in the process list (section 4). |
| `--repo <path>` | Explicit clone (developers). Wins over the environment. |
| `--port <n>` | Preferred port. If taken by another city's process, the next free port (+2 steps) is used. |
| `--no-browser` | Do not open the browser. |
| `CITYGML_LANG` | UI language of the process (repository-facing text follows the clone's `lang`). |
| `CITYGML_ACCOUNT` | Set by the hub for the editors it launches: the login the city is bound to. The editors re-read the city's binding from the settings file on every use and fall back to this value only for a clone without `4dcitygml.json`. |
| `CITYGML_HUB_NO_GH` | `1` hides the "use this computer's GitHub" choice (the GitHub CLI's sign-in) on the account screen. The label of that choice is read from the CLI's own config file; the CLI's token is read only when the choice is pressed. |

Every client scrubs the shell's git overrides from its own environment at start
(`GIT_AUTHOR_*`, `GIT_COMMITTER_*`, `EMAIL`, `GIT_ASKPASS`, `SSH_ASKPASS`, `GIT_SSH*`,
`GIT_PROXY_COMMAND`, `GIT_DIR`, `GIT_WORK_TREE`, `GIT_CONFIG*`) and sets
`GIT_TERMINAL_PROMPT=0`, so a commit or push can only use the clone's config,
the account's store and the identity the client gives the commit command. Proposals are opened with the account's token or on GitHub's
own screen — never through the GitHub CLI.

Test hooks (never set by launchers in normal use): `CITYGML_TOOLS_DIR`,
`CITYGML_RELEASES_JSON`, `CITYGML_RELEASES_API`, `CITYGML_ASSET_FILE`,
`CITYGML_INSTALLER_URL` (the installer the bootstrap runs), `CITYGML_TOOLS_REPO` (the repository
that publishes the releases and the launcher, default `4dcitygml/tools`; the
same name the city workflows and the manifest scripts read);
`CITYGML_OAUTH_CLIENT_ID` (development).

## 3. Files on the computer

```
~/Documents/citygml-tools/                     (Windows: %USERPROFILE%\Documents\citygml-tools\)
  citygml.sh | citygml.ps1                     per-user launcher, written by the hub from its own copy when it differs
  citygml-hub/<hub-vX.Y.Z>/program/hub.py      one folder per installed version; the newest is started,
                                               older ones go to the trash once a newer one serves
  <temp>/citygml-hub-stage*                    transient, one per run (D-5-3), while the launcher verifies a download
~/Documents/CityGML Data (<repo name>)/        the city clone (one per city)
~/.citygml_attr_editor.json                    shared settings (below)
~/.citygml/auth/<login>.json                   one GitHub connection per account (token, id; 0600)
~/.citygml/auth/<login>.git-credentials        the same token in git-credential-store format (0600)
~/.citygml_auth.json, ~/.citygml_git_credentials   earlier versions only; moved to the trash by the hub at start
~/Applications/<City name>.app                 the city's app (Windows: <City name>.lnk in the Start menu's
                                               Programs folder), registered by the hub when missing; embeds the city id only
```

Nothing is deleted: what the hub tidies (older version folders, the sign-in files of
earlier versions, the icons earlier hubs made on macOS) is moved to the trash.

Shared settings file (`~/.citygml_attr_editor.json`):

```json
{
  "lang": "ja",
  "cities": {
    "4dcitygml/sample-munich-station": {"repo": "/…/CityGML Data (sample-munich-station)", "last_used": "2026-09-06T…", "login": "example-user"}
  }
}
```

- `cities[<owner/repo>].repo` is the clone of that city; the last used clone is
  the entry with the newest `last_used`; `lang` is the UI language.
- `cities[<owner/repo>].login` is the GitHub account that city uses (hub-v1.3):
  its token comes from `~/.citygml/auth/<login>.json` (no fork: proposals go to the city itself),
  and its name and noreply address are given to the one git command that writes a
  commit (never written into the clone's git config). A
  client never reads the computer's global git identity, credential helpers or
  the GitHub CLI on its own; `login` is set only by an explicit choice on the
  account screen and is never inherited by another city. A `login` without an
  account file is treated as unset.
- Network git commands pass `-c credential.helper=` and
  `-c credential.https://github.com.helper=store --file=<the account's .git-credentials>`;
  the token is never placed in the command line.
- **Writers merge; they never replace the file.** Keys they do not own must survive.
  Writes are atomic (temporary file in the same folder, then rename), so a
  concurrent writer never sees a torn file. Two writers racing on the *same*
  key still last-write-wins; keep writes rare (after setup, after a version change).
- A clone is used only after its `4dcitygml.json` confirms the city.

## 4. Ports and discovery

- One local server per city clone: the hub, on `8760`, then `+2` while taken
  by another city. The editors are pages of the same server (`/attr/`, `/tex/`);
  they have no port of their own.
- Before starting on a port, the hub asks the port's owner which clone it
  serves and reuses it when it is the same clone:
  `GET /api/status` → `{"repo": "<clone path>", "hubTag": …, "sync": …}`. This
  response is part of the contract.
- Before that, a start reads this user's processes from the operating system
  (`older.tidy`). Ours from another version folder (the launcher starts the
  newest, so an older one), for any city, are closed without asking, a line each
  on the console; the start's own ancestors are never closed. A hub of the same
  version already serving the same city (its `--city`) is opened instead of
  starting a second one.

## 5. Installed code and updates

- Everything executable comes from `4dcitygml/tools` releases `hub-v*`:
  assets `citygml-hub-<ver>-macos.zip` and `citygml-hub-<ver>-windows-full.zip`,
  each with the SHA-256 digest GitHub publishes for it. The zip contains one
  top-level folder `citygml-hub/program/` with the hub, the editors, the
  language and theme packs, the shared modules (`runtime.py`, `accounts.py`,
  `git_sync.py`, `shortcuts.py`; `common.js`, what every screen shares, put into
  each by `runtime.page`), the modules shared with CI in `program/scripts/`
  (`pr_classification.py`, `pr_markers.py`, `building_identity.py`, the declaration
  reader and the rest of what CI and the program share), the kit's packages in
  `program/kit/` and the launchers (`citygml.sh`, `citygml.ps1`). `runtime.py` is
  the one place that knows the files, folders, executables, settings file and city
  resolution described here, and it asks the kit's GitHub client
  (`kit/shared/gh_client.py`, `https_context`) how a connection to GitHub is
  verified; the hub and the editors import it and the other shared modules by name
  (the program's own folder, `scripts/` and `kit/` are put on `sys.path`). What the zip contains is
  listed in one place, `scripts/build_bundle.py`, and checked by
  `scripts/verify_bundle.py`; the release workflow and the tests run those two.
- Installation = unpack into `citygml-hub/<tag>/` after the digest matched;
  staging first, rename last; an existing `<tag>` folder is never touched.
- The launcher always starts the newest installed version. Nothing is
  downloaded unless the user asks: the one-line command (the script arriving
  from the network, not from a file) installs the newest release when it is
  newer than what is installed, and starts what is installed when the lookup
  fails; the launcher copy in the tools folder (what the city's app runs) never
  looks for updates, later versions come by the hub's *Get it now* (`POST /api/update/fetch`)
  after the automatic check (`GET /api/update`). A new version is used after
  *Restart* (`POST /api/restart`: the hub ends with exit code 75, the launcher's
  loop starts the newest installed version, which opens a new tab) or from the
  next start.
  The launcher is the one place that downloads, verifies and unpacks a release:
  *Get it now* runs its fetch mode (`citygml.sh --fetch-latest` /
  `citygml.ps1 -FetchLatest`), which prints the installed tag.
- City repositories carry no code and no client pin (Exchange Contract A11).
  A city may declare `min_hub` in `4dcitygml.json`. From hub-v1.5.0 on, an older
  hub and its editors can view but not send a proposal or request a retry
  (`runtime.require_min_hub`); the banner says why and stays. It is judged when
  the clone opens and again after the city sync. Hubs before v1.5.0 treat it as
  advice and read it before the sync (the banner shows from the second start).
- The city clone's `main` is kept in line with the city repository by the
  shared `git_sync` module (ls-remote first, fetch with git's low-speed abort,
  fast-forward or reset, never over unsaved changes). It never touches edit branches.

## 6. HTTP endpoints other processes may rely on

| Endpoint | Owner | Stable fields |
|---|---|---|
| `GET /api/status` | hub | `repo`, `branch`, `nwo`, `hubTag`, `sync.state`, `github.login` |
| `GET /api/update` | hub | `running`, `latest`, `available`, `minHub`, `minHubOk`, `fetch.state` |
| `POST /api/update/fetch` | hub | starts the verified download; `fetch.state` reports progress |
| `POST /api/restart` | hub | ends the hub with exit code 75 (after a running send); the launcher starts the newest installed version |
| `POST /api/stop` | hub | ends the hub after its answer |

## 6b. Sharing a clone between tools

Several tools may work on the same city clone at once (the hub and the editors
already do). The rules that make this safe: local `main` is machine-managed and
is only moved by `git_sync` (fast-forward / reset, never over unsaved changes);
a tool's own work lives on branches it created (`edit/…`, `tex/…`) and no tool
touches another tool's branches; tools read data files, they never rewrite
`4dcitygml.json`, `theme.json` or the logo. What remains is git's own
`index.lock`: two git commands on one clone at the same instant fail for one of
them — treat that as a retry, not an error. The city's app is named after the
city; a tool that is not the hub must use its own name for its app.

## 7. What a new core module must not do

- Keep its own registry of clones or its own settings file for the same facts.
- Read code from a city clone, or accept a client pin from a city repository.
- Download or replace installed versions on its own, or modify the running version's folder.
- Assume a fixed port, or start a second process for a clone that is already served.
- Derive the city from anything but the clone's `4dcitygml.json` once started.
