# Hub

> The app presents itself to users as **"Building Data Editing Tools"** (screen titles).
> The distribution zip and its top folder are named **`citygml-hub`**; in code and issues it
> is called "hub".

The hub is **one local server per city clone**. It serves the dashboard, the setup and account
screens, the settings page, the screen of the city's staff, and both editors (the attribute
editor under `/attr/`, the texture editor under `/tex/`). It keeps the clone's `main` in line
with the city repository, holds the GitHub account the city is bound to, lists the person's
proposals and issues, and announces newer versions of the tools.

## Start

```bash
python3 tools/hub/app.py [--city <owner/repo>] [--repo <clone>] [--port 8760] [--no-browser]
```

The launcher (`citygml.sh` / `citygml.ps1`, or the city's app that runs it) runs `program/hub.py --city
<owner/repo>`; the environment variable `CITYGML_UPSTREAM` selects the clone, and `--city` is how a later
start finds this hub in the process list. Port 8760, or the next free one (+2) when another city's hub
holds it. The only dependency is the Python 3.9+ standard library.

An installed version starts in this order (`main()`):

1. **Hand-over**, once: the launcher copy in the tools folder is written when it differs from the
   version's own; when it was rewritten, the hub starts again through it and ends (`hand_over`).
2. **Tidy** (`older.tidy`), before the port is taken: our older versions (any city) are closed
   without asking; the sign-in files of earlier versions and the icons earlier hubs made (macOS) go
   to the trash. A hub of the same version already serving the same city is opened instead of
   starting a second one.
3. **Serve**: the clone opens (the city's app is registered when it is missing, `shortcuts.register`);
   once the port is bound, the folders of older versions go to the trash
   (`older.remove_older_folders`), so a new version that fails to start leaves them in place.

**Stop:** the dashboard's "Stop the tools" ends the server after its answer (`POST /api/stop`);
closing the terminal window does the same. The open pages then say that the tool has stopped.

**Restart:** once a newer version is installed, the update band (dashboard and Settings) says it is ready and offers
"Restart" (`POST /api/restart`). The server answers, waits for a running send (the clone's lock), ends, and the process
exits with code 75. The launcher (`citygml.sh` / `citygml.ps1`) runs the hub in a loop: on 75 it starts the newest
installed version again in the same terminal, on any other code it ends with that code. The new version opens a new
tab as any start does; the old page says so once, with the start command for when none opens, and follows nothing.

## First start and the account

Without a clone, every page is the **setup screen** (`setup.html`): connect to GitHub, import the
data (`git clone` of the city's repository, with a progress log), start. There are no input
fields; the save location defaults to the Documents folder and can be changed under "Advanced
settings". Approval and the clone's end are detected by polling every 2 seconds.

With a clone but no account chosen for the city, the start page is the **account screen**. It
offers three ways in, each one explicit click: this computer's GitHub CLI sign-in (when `gh` is
signed in; `CITYGML_HUB_NO_GH=1` hides it), an account connected before on this computer, or a
new sign-in with the 8-digit code (OAuth device flow, standard library only). The choice is
recorded per city (`cities[<owner/repo>].login` in the shared settings) and never inherited by
another city. On later starts the recorded account is used without a screen.

- The OAuth App's `client_id` is public: `oauthClientId` in `preset.json` or
  `CITYGML_OAUTH_CLIENT_ID`. Register the app once (GitHub Settings -> Developer settings -> OAuth
  Apps, **Enable Device Flow**); no client secret is used.
- The scope is `public_repo` (enough to send a proposal, an issue, to a public city repository);
  the screen states it before authorization (`hub.setup_connect_scope`).
- Each account is stored in `~/.citygml/auth/<login>.json` (0600) with `<login>.git-credentials`.
  Network git commands pass `-c credential.helper=` and that file as their only store: the
  computer's keychain or global store is never asked, and the token never appears on a command
  line. A commit's identity is always the account's name and noreply address
  (`<id>+<login>@users.noreply.github.com`), given to the one git command that writes the commit;
  it is not written into the clone's git config.
- A token GitHub rejects (401) unbinds the account and says so. Settings -> "Disconnect" / "Delete"
  remove the files on this computer.
- An organization with OAuth App access restrictions may answer 403 until an owner grants the
  app access; GitHub's own message is shown.

## What the dashboard shows

| Part | What it does |
|---|---|
| Tools | "Open" links to `/attr/` and `/tex/` on the same server. |
| Account and copy | Branch, git user, GitHub connection, the city data's sync line, version, "Stop the tools", the link to Settings. |
| Your proposals and issues | The proposals as the kit reads them (`propose.mine`) and the account's other issues. A proposal is its issue: the row leads there; one taken in also leads to its published copy. One to be sent again opens in its editor on the copy of what was sent ("Open again"); a copy no row has is listed at once. Cached 30 s; "Refresh" reads again. |
| Badge | A rank by the number of proposals taken in, and how many to the next. |
| Updates | The newest release is looked for at start and again when the dashboard is opened or reloaded more than six hours after the last check. "Get it now" downloads it; "Restart" then starts it (**Restart** above). |
| Screen of the city's staff | Shown only to an account of the city (write or admin, the intake's own test); `/?admin=off` hides it. |
| Problems and suggestions | A link to the city's own "new issue" page on GitHub. |

## The screen of the city's staff

`city-screen.html` with `city_screen.py`: the proposals that wait for the city's staff, and for
one of them what its commit brings (before and after, images, the questions to judge), the result
of the run on the issue, the 3D view of the building, and its earlier changes (the `Building:`
trailers). The actions are the kit's reviewer commands (OK, merge, return, close, dismiss, and the
maintenance of copies that cannot go on: left open on a closed issue, check failed, closed while the
issue is open, open on an issue handed back). The last OK publishes the pull request and never merges
it; a person takes it in on the final look. The proposal is received in the
intake's own bare clone under `~/.citygml/intake/`, with the account's token. When an action's
answer is lost, the page reads the proposal again and says that the outcome is not known. The
city's own pull requests are a plain list that links to GitHub.

## Routes

One owner per route; a POST needs the page's own Host and Origin and a JSON body.

| Route | Owner |
|---|---|
| `GET /`, `/index.html`, `/settings.html`, `/city-screen.html`, `/city-logo` | hub pages (the setup or account screen while there is no clone or no account) |
| `GET /api/setup/status`, `/api/status`, `/api/settings`, `/api/contributions` | hub |
| `GET /api/update`, `/api/update/opened` (the dashboard opened: checks again when old); `POST /api/update/fetch` | updates |
| `POST /api/auth/start`, `/api/auth/use`, `/api/auth/machine`, `/api/auth/disconnect`, `/api/accounts/delete`, `/api/settings/forget`, `/api/setup/clone` | setup and account |
| `POST /api/stop`, `/api/restart`, `/api/refresh` | dashboard |
| `GET /api/screen`, `/api/screen/permission`, `/api/screen/<n>` and its `content`, `views`, `history`, `before`/`after` models and textures; `POST /api/screen/<n>/<action>`, `/api/screen/<n>/maintain` | screen of the city's staff |
| `GET /choose/`, `/api/tiles`, `/api/tile/<c>` | the building chooser (`chooser/app.py`, handed the data owner and the tools by `app.py`) |
| `GET /attr/`, `/tex/`, `/viewer.html`, `/api/building/<c>/<g>`, `/textures/<p>`, `/raw/<p>`, `/api/codelists`, `/api/submission`, `/api/copy/attr/<c>`, `/api/copy/tex/<c>`, `/api/copy/tex/<c>/image`; `POST /api/pretest`, `/api/tonestandard`, `/api/faces/<c>/<g>`, `/api/send-preview`, `/api/send/attr`, `/api/send/tex` | editors (`attr_editor/app.py`, `tex_editor/app.py`, mounted by `app.py`) |

## Files

| File | Role |
|---|---|
| `app.py` | The server: the route table of the hub and the city screen, with the editors' routes mounted; the dashboard (`Hub`). In the zip: `program/hub.py`. |
| `session.py` | The account side (device flow, the account chosen for the city) and the state of one city (clone, sync, setup, update check). |
| `older.py` | What a start tidies: before the port (`tidy`) this user's processes are read from the operating system, our older versions (any city) are closed, the sign-in files of earlier versions and old icons go to the trash, and a hub of this version for the same city (its `--city`) is opened instead of a second one; after serving (`remove_older_folders`) the folders of older versions go to the trash. Nothing is deleted. |
| `sender.py` | The one sender: every proposal an editor made a branch for is sent in the background, one at a time, and again when a send was cut: at the next start, and whenever the list of proposals is read while it holds one. |
| `city_screen.py` | The screen of the city's staff: it calls the kit's issue stage and keeps the 3D view and the building's history. |
| `index.html`, `setup.html`, `settings.html`, `city-screen.html` | The pages. |
| `preset.json` | The OAuth App's `client_id`. |
| `operator_explanation.py` | Not used by the hub (CI side). |

## Installed layout

```
citygml-tools/
├─ citygml.sh | citygml.ps1        per-user launcher (the hub writes it when it differs; the city's app runs it)
└─ citygml-hub/<hub-vX.Y.Z>/program/
      hub.py, the pages, session.py, city_screen.py, older.py, sender.py
      runtime.py, accounts.py, git_sync.py, shortcuts.py
      scripts/, kit/, attr_editor/, tex_editor/, i18n/, themes/, licenses
      PortableGit/ and PythonPortable/ (Windows only)
```

`runtime.py` is the one place that knows this layout, the person's files (all under HOME), and
which git and python run. On Windows the zip bundles the python.org embeddable package
(`PythonPortable/`) and MinGit (`PortableGit/`); macOS uses `python3` and `git` from Apple's
Command Line Tools. `/api/status` shows which are used (`runtime`).

Text on screen is in the display language (`CITYGML_LANG` > settings > OS locale > en), from
`tools/i18n/catalogs/hub/`; what a proposal says on GitHub is in the city's language
(`4dcitygml.json` `lang`), and the editors' preview is made by the same code as the send
(`/api/send-preview`).
