# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""One knob for the tools' tests: a temporary HOME.

Every file the tools read or write on a computer is derived from HOME by
tools/runtime.py (settings file, account files, tools folder, legacy files), so a
test isolates itself completely by entering TempHome. GitHub is replaced at the
single seam runtime.github_api (github(): the kit's in-memory GitHub), git by runtime.git_exe.
Nothing in a test needs to know which module holds which path.

Also here: load_app (a module by its path) and on_path (folders whose modules are imported by name),
catalog / english / english_t (the language catalogs) and route (one of an app's routes). The
other helpers: tests/repos.py (git), tests/citygml.py (CityGML, PNG), tests/machine.py (what a test
needs of the computer).
"""
from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[1]
KIT = REPO_ROOT / "kit"


def on_path(*folders) -> None:
    """Make the modules of these folders (absolute, or relative to the repository) importable by name, once:
    the tools ("tools"), the kit ("kit") and its test helpers ("kit/tests"), the repository itself (".")."""
    for folder in folders:
        name = str(REPO_ROOT / folder)
        if name not in sys.path:
            sys.path.insert(0, name)


on_path("tools")

import runtime  # noqa: E402
from i18n.i18n_loader import SUPPORTED  # noqa: E402,F401  (the one list of languages)
from i18n import i18n_loader  # noqa: E402
import accounts  # noqa: E402
from tests.repos import git  # noqa: E402


def catalog(app: str, lang: str = "en") -> dict:
    """The catalog a page of `app` is given in `lang`: its own with the common one (as the server loads it)."""
    return i18n_loader.load_catalog(app, lang)


def catalog_file(app: str, lang: str = "en") -> dict:
    """The catalog file of `app` in `lang` as it is written (tools/i18n/catalogs/<app>/<lang>.json), without the common one."""
    return json.loads((REPO_ROOT / "tools" / "i18n" / "catalogs" / app / f"{lang}.json").read_text(encoding="utf-8"))


def english(app: str) -> dict:
    """The English a page of `app` is given: its catalog with the common one (the pages name keys only)."""
    return catalog(app, "en")


def english_t(app: str) -> str:
    """JavaScript for a Node harness: the English catalog of `app` and the t() the server injects into its pages
    (i18n_loader), so a harness reads what a person reads. Needs `window` defined first."""
    return ("window.I18N = " + json.dumps(english(app), ensure_ascii=False) + ";\n"
            + i18n_loader._APPLY_JS.split("document.addEventListener")[0])

# No test keeps the computer awake: a send in a test never starts caffeinate (the real one is
# kept for the tests of it, which replace what it calls)
REAL_HOLD_AWAKE = runtime._hold_awake
runtime._hold_awake = lambda: lambda: None

SAMPLE_CITY = "4dcitygml/sample-city"
MUNICH = "4dcitygml/sample-munich-station"

# Everything the tools read from the environment, cleared for the duration of a test.
ENV_KEYS = ("HOME", "USERPROFILE", "CITYGML_TOOLS_DIR", "CITYGML_UPSTREAM", "CITYGML_ACCOUNT",
            "CITYGML_HUB_TAG", "CITYGML_HUB_NO_GH", "CITYGML_LANG", "CITYGML_OAUTH_CLIENT_ID",
            "LC_ALL", "LC_MESSAGES", "LANG", "GH_CONFIG_DIR")


def load_app(name: str, path, *, siblings=(), env: "dict | None" = None, register: bool = False):
    """Load a module by its path (absolute, or relative to the repository) under the module name `name`, as the
    launchers and the workflows run them. siblings: folders whose modules it imports by name, on sys.path while it
    loads (absolute, or relative to the repository); env: environment variables set while it loads; register: also put it in sys.modules under `name`
    (dataclasses and pickling look the module up there)."""
    spec = importlib.util.spec_from_file_location(name, REPO_ROOT / path)
    mod = importlib.util.module_from_spec(spec)
    if register:
        sys.modules[name] = mod
    with patch.object(sys, "path", [*(str(REPO_ROOT / f) for f in siblings), *sys.path]), patch.dict(os.environ, env or {}):
        spec.loader.exec_module(mod)
    return mod


def route(rows, pattern: str, method: "str | None" = None):
    """The handler of one route of an app's route list (rows of (method, compiled pattern, handler), as an app's
    routes(...) or ROUTES give them) whose pattern is `pattern`: route(app.routes(repo, nav), app.PAGE)(stub, None)."""
    found = [row[2] for row in rows if row[1].pattern == pattern and method in (None, row[0])]
    if len(found) != 1:
        raise AssertionError(f"{len(found)} routes for {method or 'any method'} {pattern}, expected one")
    return found[0]


class EnglishEnv(unittest.TestCase):
    """Pins the display language to en for one test, so tr() output is deterministic
    whatever the environment says (save, remove, restore CITYGML_LANG and the locale
    variables). Subclasses that also need a temporary HOME set `home = True`."""

    _ENV_KEYS = ("CITYGML_LANG", "LC_ALL", "LC_MESSAGES", "LANG")
    home = False

    def setUp(self):
        self._home = TempHome(lang=None) if self.home else None
        if self._home:
            self._home.__enter__()
        self._saved_env = {k: os.environ.get(k) for k in self._ENV_KEYS}
        for k in self._ENV_KEYS:
            os.environ.pop(k, None)
        os.environ["CITYGML_LANG"] = "en"

    def tearDown(self):
        for k, v in self._saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        if self._home:
            self._home.__exit__(None, None, None)


class TempHome:
    """A temporary HOME for one test (English UI, no GitHub CLI, no city unless given).

        with TempHome() as home: ...
    or in unittest: self.home = self.enterContext(TempHome())  (3.11+), else
        self._home = TempHome(); self.home = self._home.__enter__()  /  self._home.__exit__()
    """

    def __init__(self, *, lang: "str | None" = "en", city: "str | None" = None):
        self._lang, self._city = lang, city
        self._tmp = None
        self._saved: dict = {}

    def __enter__(self) -> Path:
        self._tmp = tempfile.TemporaryDirectory()
        home = Path(self._tmp.name).resolve()
        self._saved = {k: os.environ.get(k) for k in ENV_KEYS}
        for k in ENV_KEYS:
            os.environ.pop(k, None)
        os.environ["HOME"] = os.environ["USERPROFILE"] = str(home)
        os.environ["CITYGML_HUB_NO_GH"] = "1"
        if self._lang:
            os.environ["CITYGML_LANG"] = self._lang
        if self._city:
            os.environ["CITYGML_UPSTREAM"] = self._city
        reset_git(runtime)
        return home

    def __exit__(self, *exc):
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        reset_git(runtime)
        self._tmp.cleanup()
        return False


def make_clone(root: Path, city: str = SAMPLE_CITY, origin: "str | None" = None) -> Path:
    """A minimal clone: 4dcitygml.json naming the city and one building file; a git
    repository with the given origin when origin is not None (git must be installed). The city has
    moved to v3, so the editors send to it (#99)."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "4dcitygml.json").write_text(json.dumps({"repo": city, "data_dirs": ["d"], "min_hub": "hub-v3.0.0"}),
                                         encoding="utf-8")
    (root / "d").mkdir(exist_ok=True)
    (root / "d" / "a.gml").write_text("<x/>", encoding="utf-8")
    if origin is not None:
        git(root, "init", "-q")
        git(root, "remote", "add", "origin", origin)
    return root


USERS = (("tok-a", "alice", 1), ("tok-b", "bob", 2), ("tok-m", "mach", 3))


def github(city: str = SAMPLE_CITY, users=USERS):
    """The kit's in-memory GitHub (kit/tests/fake_github.py, the one fake GitHub of all the tests) holding the
    repository `city`, whose accounts are `users` (token, login, id). Its `calls` record each request as
    (method, path), `down = True` takes the connection away, a token removed from `users` is refused.
    serve(hub) puts it behind runtime.github_api."""
    on_path("kit", "kit/tests")
    from fake_github import FakeGitHub
    hub = FakeGitHub(city)
    for token, login, user_id in users:
        hub.add_user(token, login, user_id)
    return hub


def serve(hub):
    """runtime.github_api answered by `hub` through the tools' own client (gh_client), with no waits: a context
    manager."""
    from shared import gh_client
    real_api, real_client = runtime.github_api, gh_client.GitHub

    def client(token, **kw):
        return real_client(token, **{**kw, "call": hub.call, "pause": 0, "sleep": lambda _s: None})

    def api(path, token, method="GET", payload=None):
        with patch.object(gh_client, "GitHub", client):
            return real_api(path, token, method, payload)
    return patch.object(runtime, "github_api", api)


@contextlib.contextmanager
def no_git():
    """As if git were not installed."""
    with patch.object(runtime, "git_exe", lambda: None):
        yield


@contextlib.contextmanager
def fake_git(exe: "str | None", bundled: bool = False):
    """A specific git executable (and whether it counts as the bundled one)."""
    with patch.object(runtime, "git_exe", lambda: exe), patch.object(runtime, "git_bundled", lambda: bundled):
        yield


def fresh_hub(hub):
    """A clean hub process state (one Session) for a test; returns it."""
    hub.SESSION = hub.Session()
    return hub.SESSION


def kit_fake(city: str = SAMPLE_CITY, users=(("tok-a", "alice", 1),)):
    """github() for `city` with `users`, and a client of the kit's for a token on it: (FakeGitHub, client(token))."""
    hub = github(city, users)
    from shared.gh_client import GitHub
    return hub, lambda token: GitHub(token, call=hub.call, pause=0, sleep=lambda _s: None)


@contextlib.contextmanager
def kit_github(*repo_classes, city: str = SAMPLE_CITY, users=(("tok-a", "alice", 1),)):
    """The editors' send (Repo.kit_send) against the kit's in-memory GitHub (kit_fake) for each of
    `repo_classes`; the kit's wait before the data goes in is recorded in `hub.waits`, not slept.
    Yields the FakeGitHub."""
    hub, client = kit_fake(city, users)
    from proposer import propose
    hub.waits = []

    def kit_send(_repo, request, token, say):
        propose.run(request, client(token), say, sleep=hub.waits.append)
    with contextlib.ExitStack() as stack:
        for cls in repo_classes:
            stack.enter_context(patch.object(cls, "kit_send", kit_send))
        yield hub


def bind_account(city: str, login: str, token: str, user_id: int) -> None:
    """A stored account bound to a city (what the account screen does)."""
    accounts.save_account(login, token, user_id)
    accounts.bind_city_login(city, login)


def ready_to_send(repo, city: str = SAMPLE_CITY, login: str = "alice", token: str = "tok-a", user_id: int = 1) -> None:
    """What the send asks for (Repo._send_blocked): the account bound to the city (its commit is given
    the account's name and noreply address; where the clone was cloned from plays no part)."""
    bind_account(city, login, token, user_id)


def reset_git(runtime_module) -> None:
    """Resolve git again: runtime keeps the program it found for the process."""
    runtime_module._git_exe_cache = None
    runtime_module.git_exe()


def clone_author(root, login: str, user_id: int) -> bool:
    """A test repository's own author in its local config, the account's noreply address: for the commits
    a test makes itself with `git commit`, and for tools that commit with the repository's identity."""
    for key, value in (("user.name", login), ("user.email", accounts.noreply_email(login, user_id))):
        git(root, "config", "--local", key, value)
    return True
