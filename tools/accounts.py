# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""GitHub accounts of the editing tools, one file per account (hub-v1.2.1).

A city clone uses exactly one account: the one recorded for that city in the
shared settings (`cities[<owner/repo>].login`). Everything that needs GitHub —
the REST calls, the send of a proposal, the identity of the proposal's commit —
comes from that account. Nothing is read from, or written to, the computer's own
Git configuration, its credential helpers or the GitHub CLI unless the person
explicitly picks "use this computer's GitHub" on the account screen.

Files (readable by the owner only; locations in runtime.py):
  ~/.citygml/auth/<login>.json             id, display name, when it was saved
  ~/.citygml/auth/<login>.git-credentials  the token, its one copy, in git-credential-store
                                           format: handed to git with -c for network
                                           commands (never in argv) and read here for the
                                           REST calls (V2: the token was stored twice)

Standard library only; shared by the hub and the editors.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from pathlib import Path

import runtime

_LOGIN_RE = re.compile(r"[A-Za-z0-9](?:-?[A-Za-z0-9])*(?:_[A-Za-z0-9]{3,8})?(?:\[bot\])?")      # the kit's rule (handover_pull_request.is_login); a test holds the two equal


# ---- account files ----

def safe_login(login) -> str:
    """A GitHub login usable as a file name; ValueError otherwise (never trust input)."""
    value = str(login or "").strip()
    if not _LOGIN_RE.fullmatch(value) or len(value.removesuffix("[bot]")) > 39:
        raise ValueError(f"not a GitHub login: {login!r}")
    return value


def account_path(login: str) -> Path:
    return runtime.auth_dir() / f"{safe_login(login)}.json"


def credentials_path(login: str) -> Path:
    return runtime.auth_dir() / f"{safe_login(login)}.git-credentials"


def store_line(token: str) -> str:
    """The one line of an account's credential store, in git-credential-store format."""
    return f"https://x-access-token:{token}@github.com\n"


_STORE_TOKEN = re.compile(r"([^@\s]+)".join(re.escape(part) for part in store_line("\0").strip().split("\0")))


def _stored_token(path: Path) -> str:
    """The token of a credential store, or "" (no file, no line of our form)."""
    try:
        m = _STORE_TOKEN.search(path.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return ""
    return m.group(1) if m else ""


def store_for(login) -> "Path | None":
    """The credential store git gets for this account's network commands, or None
    (no account, or its store is gone): see runtime.git_args."""
    if not login:
        return None
    try:
        path = credentials_path(login)
    except ValueError:
        return None
    return path if path.is_file() else None


def _write_private(path: Path, text: str) -> None:
    """Write text as UTF-8 with the line endings it carries (LF on every platform: a
    text-mode write would turn them into CR LF on Windows, which git's credential
    store rejects), readable by the owner only, replaced atomically."""
    path.parent.mkdir(parents=True, exist_ok=True)
    runtime._private(path.parent)
    runtime._private(path.parent.parent)      # ~/.citygml
    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    tmp.write_bytes(text.encode("utf-8"))
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def save_account(login: str, token: str, user_id, name: str = "") -> dict:
    """Store (or refresh) an account. Returns the stored record without the token."""
    login = safe_login(login)
    record = {"login": login, "id": int(user_id or 0), "name": str(name or ""),
              "savedAt": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    _write_private(credentials_path(login), store_line(token))   # the token's one copy (V2)
    _write_private(account_path(login), json.dumps(record))
    return record


def load_account(login) -> "dict | None":
    """The stored record with its token (from the credential store), or None when either is missing."""
    try:
        data = runtime.read_json(account_path(login), default=None)
        token = _stored_token(credentials_path(login))
    except ValueError:
        return None
    return {**data, "token": token} if isinstance(data, dict) and token else None


def token_for(login) -> str:
    return str((load_account(login) or {}).get("token") or "")


def public_record(login) -> "dict | None":
    """The stored record without the token (for screens and status payloads)."""
    data = load_account(login)
    return {k: v for k, v in data.items() if k != "token"} if data else None


def list_accounts() -> list:
    """Stored accounts (no tokens), oldest first."""
    folder = runtime.auth_dir()
    if not folder.is_dir():
        return []
    found = []
    for path in folder.glob("*.json"):
        try:
            login = safe_login(path.stem)
        except ValueError:
            continue
        rec = public_record(login)
        if rec:
            found.append(rec)
    return sorted(found, key=lambda r: str(r.get("savedAt") or ""))


def delete_account(login) -> bool:
    removed = False
    for path in (account_path(login), credentials_path(login)):
        try:
            path.unlink()
            removed = True
        except OSError:
            pass
    return removed


# ---- identity: given to the commit only (never written into a configuration) ----

def noreply_email(login: str, user_id) -> str:
    """GitHub's noreply address: the one address that is safe to publish in commits."""
    login = safe_login(login)
    return f"{int(user_id)}+{login}@users.noreply.github.com" if user_id else f"{login}@users.noreply.github.com"


def commit_identity(login) -> dict:
    """The name and noreply address a commit of the account carries (empty strings without an account):
    given to the one git command that writes the commit (the editors' _write_commit), never written into
    a configuration. Entries an earlier version wrote into a clone's own config are left there; the
    commit's identity does not read them."""
    if not login:
        return {"name": "", "email": ""}
    return {"name": safe_login(login), "email": noreply_email(login, (load_account(login) or {}).get("id"))}


# ---- the city ↔ account binding (shared settings file, runtime.py) ----

def city_login(city) -> "str | None":
    """The account recorded for a city (only when its account file still exists)."""
    if not city:
        return None
    cities = runtime.read_config().get("cities")
    entry = cities.get(runtime.settings_key(cities, city)) if isinstance(cities, dict) else None
    login = (entry or {}).get("login") if isinstance(entry, dict) else None
    try:
        return safe_login(login) if login and load_account(login) else None
    except ValueError:
        return None


def bind_city_login(city, login) -> None:
    """Record that this city uses this account (login=None forgets the binding)."""
    runtime.city_entry(city, login=safe_login(login) if login else None)


def login_for_clone(root) -> "str | None":
    """The account an editor works as for this clone: the binding of the clone's city in
    the shared settings, read fresh on every call (when the hub rebinds the city while the
    editor is open, the editor follows at once). A clone that names no city has no account
    (V1: the CITYGML_ACCOUNT hand-over at launch goes; the settings file is the one owner)."""
    city = runtime.clone_city(root) if root is not None else None
    return (city_login(city) or None) if city else None



def machine_identity() -> dict:
    """The computer's global Git identity (shown on the settings screen, never changed)."""
    return {key: runtime.git_output(None, "config", "--global", "--get", f"user.{key}", timeout=10)
            for key in ("name", "email")}


# ---- this computer's GitHub (the CLI's sign-in), only on explicit request ----

def gh_hosts_file() -> Path:
    base = os.environ.get("GH_CONFIG_DIR")
    if base:
        return Path(base) / "hosts.yml"
    if os.name == "nt" and os.environ.get("APPDATA"):
        return Path(os.environ["APPDATA"]) / "GitHub CLI" / "hosts.yml"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    return (Path(xdg) if xdg else runtime.home() / ".config") / "gh" / "hosts.yml"


def machine_login_from_config() -> str:
    """The login the GitHub CLI is signed in with, read from its hosts file only.

    Nothing is sent anywhere: this labels the "use this computer's GitHub" button;
    the token is read (machine_token) only after that button is pressed."""
    if os.environ.get("CITYGML_HUB_NO_GH") == "1":
        return ""
    try:
        lines = gh_hosts_file().read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    in_github = False
    for raw in lines:
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip())
        if indent == 0:
            in_github = raw.strip().rstrip(":") == "github.com"
            continue
        if in_github:
            m = re.match(r"^\s*user:\s*(\S+)\s*$", raw)
            if m:
                try:
                    return safe_login(m.group(1))
                except ValueError:
                    return ""
    return ""


def machine_token(run=subprocess.run) -> str:
    """The token of the GitHub CLI's current sign-in, or '' (no CLI, not signed in)."""
    import shutil
    if os.environ.get("CITYGML_HUB_NO_GH") == "1" or not shutil.which("gh"):
        return ""
    try:
        r = run(["gh", "auth", "token"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""
