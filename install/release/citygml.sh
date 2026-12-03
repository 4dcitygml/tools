#!/bin/bash
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
#
# 4dcitygml — install / launch the building data editing tools (macOS).
#
#   First time (from the city's README): the one-line command runs install/citygml.sh of the
#   install-v1 tag, a bootstrap that fetches this file from the latest hub release (it is attached
#   to every one as citygml.sh) and runs it with the same arguments.
#   Afterwards the hub keeps a copy of this file in ~/Documents/citygml-tools/citygml.sh (written when it differs
#   from the version's own; the hub then starts once more through the copy) and the city's app the hub registers
#   (in ~/Applications) runs it. Running the one-line command again is
#   always safe: it installs the newest release if there is one, then starts the tools.
#
# What it does, in order:
#   1. Decides the city: the argument, else a practice city chosen by your language.
#   2. The one-line command (this script arriving from the network, not from a file)
#      asks GitHub for the latest release of 4dcitygml/tools (the hub series is the only
#      one marked latest; a prerelease never is) and installs it when it is
#      newer than what is installed, verifying the download against the SHA-256 digest
#      GitHub publishes for the asset. Nothing runs unless the digest matches. When the
#      lookup fails (offline) and a version is installed, that one starts. The city's
#      app (this file run from ~/Documents/citygml-tools/) starts the newest installed
#      hub of this generation (hub-v1.2.0 or newer: the versions that fetch updates from
#      their own screen) and downloads only when there is none.
#      Older installations (hub-v1.0.x, flat or in a version folder) are never started by
#      it; the hub moves older version folders to the trash once a newer one serves (tools/hub/older.py).
#   3. Hands over to the hub, which keeps your city's data up to date and offers
#      newer tool versions inside its own screen. When the hub ends with exit code 75 (its
#      "Restart"), the newest installed version is started again in the same window; any
#      other code ends this launcher with that code.
#
# `citygml.sh --fetch-latest` is that "Get it now": it installs the newest release
# next to the running one (same download and digest check as step 2) and prints its
# tag. This file is the one place that downloads, verifies and unpacks a release.
#
# Cities distribute no code: everything that runs on your computer comes from
# 4dcitygml/tools releases. Environment overrides used by tests: CITYGML_TOOLS_DIR,
# CITYGML_RELEASES_JSON (file instead of the API), CITYGML_ASSET_FILE (zip instead
# of the download); CITYGML_RELEASES_API names another release (for example a test build).
set -euo pipefail

TOOLS_REPO="${CITYGML_TOOLS_REPO:-4dcitygml/tools}"   # the repository that publishes the releases and this script
TOOLS_DIR="${CITYGML_TOOLS_DIR:-$HOME/Documents/citygml-tools}"
HUBS="$TOOLS_DIR/citygml-hub"
RELEASES_API="${CITYGML_RELEASES_API:-https://api.github.com/repos/${TOOLS_REPO}/releases/latest}"

msg() { printf '%s\n' "$*"; }
fail() { printf '%s\n' "$*" >&2; exit 1; }

# a Mac without Command Line Tools has /usr/bin/python3 too: a stub that only offers to install them, so it is run
{ command -v python3 && python3 -c pass; } >/dev/null 2>&1 || fail "python3 was not found. Install Apple's Command Line Tools (xcode-select --install) and run this again."

FETCH_ONLY=0
if [ "${1:-}" = "--fetch-latest" ]; then FETCH_ONLY=1; shift; fi

# 1. City: argument, else a practice city by language (ja → Tokyo, de → Munich, else New York).
CITY="${1:-}"
if [ -z "$CITY" ] && [ "$FETCH_ONLY" = 0 ]; then
  lang="${LANG:-}"
  if [ -z "$lang" ] && command -v defaults >/dev/null 2>&1; then
    lang="$(defaults read -g AppleLocale 2>/dev/null || true)"
  fi
  case "$lang" in
    ja*) CITY="4dcitygml/sample-tokyo-station" ;;
    de*) CITY="4dcitygml/sample-munich-station" ;;
    *)   CITY="4dcitygml/sample-newyork-station" ;;
  esac
  msg "No city given: connecting to the practice city $CITY (nothing you do there can break anything)."
fi
case "$CITY" in
  */*) ;;
  "") [ "$FETCH_ONLY" = 1 ] || fail "The city must be given as owner/repo (for example example-owner/example-city)." ;;
  *) fail "The city must be given as owner/repo (for example example-owner/example-city)." ;;
esac

ONE_LINE=0
[ -n "${BASH_SOURCE[0]:-}" ] || ONE_LINE=1   # no file behind this run: the one-line command from the README

# 2. Newest installed version of this generation (semantic order), or install the latest release.
newest_installed() {
  python3 - "$HUBS" <<'PY'
import pathlib, re, sys
root = pathlib.Path(sys.argv[1])
GENERATION = (1, 2, 0)   # hub-v1.2.0: the first version with its own update screen
def key(p):
    m = re.fullmatch(r"hub-v(\d+)\.(\d+)\.(\d+)(?:-[A-Za-z0-9.-]+)?", p.name)   # scripts/release_tags.py's hub form
    return tuple(int(x) for x in m.groups()) if m else None
found = [p for p in root.glob("hub-v*") if key(p) and key(p) >= GENERATION and (p / "program" / "hub.py").is_file()] if root.is_dir() else []
print(max(found, key=key).name if found else "")
PY
}

# GitHub's limit on requests without an account (403/429 with its rate-limit headers) is no connection failure:
# print what to say instead, with the reset time when GitHub gives it; nothing for any other answer.
rate_limited() {
  [ -s "$1" ] || return 0
  python3 - "$1" <<'PY'
import sys, time
blocks = [b for b in open(sys.argv[1], encoding="latin-1").read().replace("\r", "").split("\n\n") if b.strip()]
lines = blocks[-1].splitlines() if blocks else [""]   # -L: the last answer's headers
status = (lines[0].split() + ["", ""])[1]
head = {k.strip().lower(): v.strip() for k, _, v in (ln.partition(":") for ln in lines[1:])}
if status in ("403", "429") and (head.get("x-ratelimit-remaining") == "0" or head.get("retry-after")):
    reset = head.get("x-ratelimit-reset", "")
    when = "after " + time.strftime("%H:%M", time.localtime(int(reset))) if reset.isdigit() else "later"
    print(f"GitHub limits how often it answers requests without an account. Try again {when}.")
PY
}

install_latest() {   # run in a subshell (its callers pipe it): the EXIT trap removes its temporary files on every path
  local code limit
  json="$(mktemp "${TMPDIR:-/tmp}/citygml-releases.XXXXXX")"; tmp=""; stage=""
  trap 'rm -rf "$json" "$json.head" "$tmp" "$stage"' EXIT
  if [ -n "${CITYGML_RELEASES_JSON:-}" ]; then cp "$CITYGML_RELEASES_JSON" "$json" 2>/dev/null
  else code="$(curl -sSL -D "$json.head" -o "$json" -w '%{http_code}' "$RELEASES_API")" \
         && case "$code" in 2??|000) ;; *) false ;; esac   # 000: no HTTP behind it (a file:// answer), curl itself succeeded
  fi || { limit="$(rate_limited "$json.head" || true)"
          fail "${limit:-Could not reach GitHub to look up the latest version. Check the internet connection and try again.}"; }
  # tag, download url, expected sha256 of the macOS asset of the latest release
  read -r TAG URL SHA <<EOF
$(python3 - "$json" <<'PY'
import json, re, sys
try:
    best = json.load(open(sys.argv[1], encoding="utf-8"))
except Exception:
    raise SystemExit("the latest version could not be read")
if (not isinstance(best, dict) or best.get("draft")
        or not re.fullmatch(r"hub-v(\d+)\.(\d+)\.(\d+)(?:-[A-Za-z0-9.-]+)?", str(best.get("tag_name") or ""))):
    raise SystemExit("the latest release is not a hub-v release")
tag = best["tag_name"]; want = f"citygml-hub-{tag.removeprefix('hub-')}-macos.zip"
asset = next((a for a in best.get("assets", []) if a.get("name") == want), None)
if not asset: raise SystemExit(f"asset {want} missing in {tag}")
digest = str(asset.get("digest") or "")
if not digest.startswith("sha256:"): raise SystemExit(f"{want}: GitHub published no sha256 digest")
print(tag, asset["browser_download_url"], digest.split(":", 1)[1])
PY
)
EOF
  [ -n "${TAG:-}" ] || fail "Could not determine the latest version. Check the internet connection and try again."
  if [ -f "$HUBS/$TAG/program/hub.py" ]; then echo "$TAG"; return 0; fi   # already installed: nothing to download
  msg "Downloading the editing tools ($TAG) …" >&2   # progress on stderr: stdout carries the tag
  tmp="$(mktemp "${TMPDIR:-/tmp}/citygml-hub.XXXXXX")"
  if [ -n "${CITYGML_ASSET_FILE:-}" ]; then cp "$CITYGML_ASSET_FILE" "$tmp"; else curl -fL "$URL" -o "$tmp"; fi \
    || fail "The download of $TAG failed. Check the internet connection and try again."
  actual="$(shasum -a 256 "$tmp" | cut -d' ' -f1)"
  if [ "$actual" != "$SHA" ]; then fail "The download does not match the SHA-256 GitHub published (expected ${SHA} / actual ${actual}). Nothing was installed."; fi
  stage="$(mktemp -d "${TMPDIR:-/tmp}/citygml-hub-stage.XXXXXX")"
  unzip -oq "$tmp" -d "$stage"
  [ -f "$stage/citygml-hub/program/hub.py" ] || fail "The downloaded archive has an unexpected layout."
  mkdir -p "$HUBS"
  if [ ! -d "$HUBS/$TAG" ]; then mv "$stage/citygml-hub" "$HUBS/$TAG"; fi
  echo "$TAG"
}

if [ "$FETCH_ONLY" = 1 ]; then
  TAG="$(install_latest | tail -n 1)"   # install_latest has said why when it fails (set -e ends here)
  echo "$TAG"
  exit 0
fi

TAG="$(newest_installed)"
if [ "$ONE_LINE" = 1 ] || [ -z "$TAG" ]; then
  # The one-line command installs the newest release (an update when one is already
  # installed); a launcher run from a file starts what is installed (the hub offers
  # newer versions on its own screen). Without network, an installed version still starts.
  if NEW="$(install_latest | tail -n 1)"; then
    if [ -n "$TAG" ] && [ "$NEW" = "$TAG" ]; then msg "The editing tools are up to date ($TAG)."; fi
    if [ -n "$TAG" ] && [ "$NEW" != "$TAG" ]; then msg "Updated the editing tools: $NEW installed next to $TAG."; fi
    TAG="$(newest_installed)"
  elif [ -n "$TAG" ]; then
    msg "Could not check for a newer version; starting the installed $TAG."
  else
    exit 1   # nothing installed and nothing new: install_latest has said why (offline, GitHub's limit, a bad download)
  fi
fi

# 3. Hand over to the hub; its exit code 75 ("Restart") starts the newest installed version again. Every exit after
# the first start is inside this one compound command: bash has read it whole, so a launcher file replaced meanwhile
# changes nothing in this run.
while :; do
  APP="$HUBS/$TAG/program/hub.py"
  [ -n "$TAG" ] && [ -f "$APP" ] || fail "The latest version could not be installed. Check the internet connection and try again."
  export CITYGML_UPSTREAM="$CITY" CITYGML_HUB_TAG="$TAG"
  code=0; python3 "$APP" --city "$CITY" || code=$?   # the city on the command line: how a later start finds this one
  [ "$code" = 75 ] || exit "$code"
  TAG="$(newest_installed)"
done
