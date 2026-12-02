# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The git program, as the kit calls it. Standard library only.

Whatever goes wrong ends as a ValueError with a sentence: git that cannot be started, a
command that fails, an object that is no file. What git says is read as UTF-8; bytes that
are not (a path, a name, a message of a sender) become U+FFFD, so that they can be shown
and judged like any other text.
"""
from __future__ import annotations

import contextlib
import contextvars
import os
import re
import subprocess
import threading
import unicodedata

TIMEOUT = 600          # seconds a git call may take before it is stopped: generous, a clone of a city is slow on a bad line
EXE = "git"            # the git program: the one place it is named; whoever hosts the kit may set it with `use`
_credentials = contextvars.ContextVar("git_credentials", default=None)


class GitFault(ValueError):
    """Git itself failed to work (it cannot be started, it gives no answer in time): not a finding about what it was asked
    to look at, so it is no reason to refuse a proposal."""


def use(exe: str) -> None:
    """Name the git program (the tools of a Windows computer ship their own; a bare `git` is not on its PATH)."""
    global EXE
    EXE = exe or "git"


@contextlib.contextmanager
def credentials(provider):
    """For the calls of this context (this thread, nothing global, nothing in the environment) that talk to GitHub (`net=True`):
    `provider()` gives the leading `-c` arguments that reach the account's credentials. Every other call has none."""
    token = _credentials.set(provider)
    try:
        yield
    finally:
        _credentials.reset(token)


def _prefix(repo: str, net: bool) -> list:
    """The program and its arguments before the command: no stored credential reaches any call but a network one, and that one
    gets only what the provider hands over."""
    provider = _credentials.get() if net else None
    return [EXE, *(provider() if provider else ["-c", "credential.helper="]), "-C", str(repo)]


def _run(repo: str, args: tuple, net: bool = False, **how) -> subprocess.CompletedProcess:
    try:
        return subprocess.run([*_prefix(repo, net), *args], capture_output=True, timeout=TIMEOUT, **how)
    except OSError as exc:
        raise GitFault(f"git could not be started: {exc}") from exc
    except subprocess.TimeoutExpired:
        raise GitFault(f"git {args[0]}: no answer in time") from None


def git(repo: str, *args: str, check: bool = True, net: bool = False) -> subprocess.CompletedProcess:
    done = _run(repo, args, net, encoding="utf-8", errors="replace")
    if check and done.returncode != 0:
        raise ValueError(f"git {args[0]}: {done.stderr.strip() or done.stdout.strip()}")
    return done


def _object(repo: str, kind: str, name: str) -> bytes:
    done = _run(repo, ("cat-file", kind, name))
    if done.returncode != 0:
        raise ValueError(f"git cat-file: {done.stderr.decode('utf-8', 'replace').strip()}")
    return done.stdout


def measure(repo: str, names: list) -> list:
    """[(type, size)] of the objects with these names, in the order given, asked of git in one go and without reading any of
    them: `blob` and the number of bytes it holds. ("", 0) for a name git holds no object for (a link to another repository)."""
    if not names:
        return []
    done = _run(repo, ("cat-file", "--batch-check=%(objecttype) %(objectsize)"), input="".join(f"{name}\n" for name in names).encode("ascii"))
    lines = done.stdout.decode("ascii", "replace").splitlines()
    if done.returncode != 0 or len(lines) != len(names):
        raise ValueError(f"git cat-file: {done.stderr.decode('utf-8', 'replace').strip() or 'no answer for every object'}")
    return [("", 0) if line.endswith("missing") else (line.split()[0], int(line.split()[1])) for line in lines]


def changes(repo: str, old: str, new: str, most: int) -> list:
    """What differs between two trees, as `git diff-tree` says it, in bytes and not changed at all (-z, no renames): the first `most`
    of [(mode, old object, new object, status, path)], the mode that of the new side, the path as bytes. A path is the sender's;
    whoever shows it decides how a byte that is no UTF-8 is shown, and nothing asks git for a path by a changed text again. Git's
    answer is read only as far as `most` changes (and 4 MiB): a tree of millions of entries is no reason to read them all."""
    command = [*_prefix(repo, False), "diff-tree", "-r", "--raw", "-z", "--no-renames", old, new]
    try:
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError as exc:
        raise GitFault(f"git could not be started: {exc}") from exc
    timed_out = []
    late = threading.Timer(TIMEOUT, lambda: (timed_out.append(1), process.kill()))
    late.start()
    with process:
        text = b""
        while text.count(b"\0") < 2 * most and len(text) <= 4 * 2**20:
            chunk = process.stdout.read(65536)
            if not chunk:
                break
            text += chunk
        else:
            process.kill()                                  # enough was read: the rest of the answer is not asked for
        process.stdout.close()
        error = process.stderr.read().decode("utf-8", "replace").strip()
        code = process.wait()
        late.cancel()
        if timed_out:
            raise GitFault("git diff-tree: no answer in time")
        if code > 0:
            raise ValueError(f"git diff-tree: {error}")
    parts = text.split(b"\0")
    if len(text) > 4 * 2**20 and len(parts) < 2 * most:
        raise ValueError("git diff-tree: the changes name paths that no proposal has")
    found = []
    for meta, path in list(zip(parts[0::2], parts[1::2]))[:most]:
        _old_mode, mode, old_name, name, status = meta.decode("ascii").lstrip(":").split()
        found.append((mode, old_name, name, status, path))
    return found


def blob(repo: str, name: str) -> bytes:
    """A file's content by its object name, as bytes. ValueError for what is no file's content."""
    return _object(repo, "blob", name)


def joined(places: list, mark="\u2026\n") -> tuple:
    """(was, now) of changed_lines' places as one text each: the places of a side that hold something, one set off from the next
    by the line `mark` (the same type as the places: str, or bytes with mark b"\xe2\x80\xa6\n"). What the city's check prints."""
    return tuple(mark.join(filter(None, side)) for side in zip(*places)) if places else (mark[:0], mark[:0])


def changed_lines(repo: str, old: str, new: str) -> list:
    """[(was, now)]: the lines git's diff removes and adds between two files' contents, by object name, one pair for each place
    (a side with nothing at that place is ""), so that the n-th place before stands beside the n-th after; no unchanged line.
    The content is a stranger's: no external diff, no conversion, and read as text whatever it holds. The CR of a CRLF end is
    left out, unless the two sides would then read alike (as `joined`)."""
    done = _run(repo, ("diff", "--no-ext-diff", "--no-textconv", "--no-color", "--text", "--unified=0", "--inter-hunk-context=0", old, new))
    if done.returncode != 0:
        raise ValueError(f"git diff: {done.stderr.decode('utf-8', 'replace').strip()}")
    places: list = []
    for line in done.stdout.split(b"\n"):
        if line.startswith(b"@@"):
            places.append(([], []))
        elif places and line[:1] in (b"-", b"+"):               # before the first place stand git's headers
            places[-1][line[:1] == b"+"].append(line[1:] + b"\n")
    sides = [(b"".join(was), b"".join(now)) for was, now in places]
    plain = [(was.replace(b"\r\n", b"\n"), now.replace(b"\r\n", b"\n")) for was, now in sides]
    alike = len(set(joined(plain, b"\xe2\x80\xa6\n"))) == 1
    return [(was.decode("utf-8", "replace"), now.decode("utf-8", "replace")) for was, now in (sides if alike else plain)]


def commit(repo: str, name: str) -> bytes:
    """A commit object as git holds it, every byte of it: its headers, an empty line, its
    message. ValueError for what is no commit."""
    return _object(repo, "commit", name)


def trailer(repo: str, rev: str, key: str) -> str:
    """The value of the trailer `key` of a commit's message, as git reads trailers (`git interpret-trailers`: the last
    paragraph, `Key: value` lines, the key in any case); the first value when there are several, "" when there is none."""
    values = git(repo, "log", "-1", f"--format=%(trailers:key={key},valueonly,unfold)", rev).stdout.split("\n")
    return next((value.strip() for value in values if value.strip()), "")


_KEPT_MODES = ("100644", "100755")
_UNSAFE_NAME = re.compile(r"[\\:\x00-\x1f\x7f]")      # a backslash, a colon, a control character (NUL included)


def materialise(repo: str, commit: str, into: str) -> int:
    """Write the files of a commit's tree into the existing, empty folder `into`, from git's OBJECTS: `ls-tree` for the names and one
    `cat-file --batch` for the bytes, so that they are the bytes git holds. No checkout, no archive, no index: none of them is free of
    the computer's own hooks, filters and end-of-line conversion, and a stranger's `.gitattributes` steers them. Everything is
    checked before anything is written (ValueError, with a sentence, and the folder left empty): only regular files (a link, a link
    to another repository and anything else is refused), names of plain UTF-8 with no empty, `.` or `..` part, no leading `/`, no
    backslash, colon or control character, no part that is git's own folder (`.git` in any case, `git~1`), and no two names that
    one disk that does not tell case and Unicode form apart would make one file. A file is created exclusively (never over another)
    and its folder must lie inside `into` when its links are resolved. Returns the number of files written."""
    listing = _run(repo, ("ls-tree", "-r", "-z", "--full-tree", commit)).stdout
    entries, seen = [], {}
    for entry in listing.split(b"\0"):
        if not entry:
            continue
        meta, _, raw = entry.partition(b"\t")
        mode, kind, oid = meta.decode("ascii").split()
        try:
            path = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise ValueError("git materialise: a name that is not UTF-8") from None
        if kind != "blob" or mode not in _KEPT_MODES:
            raise ValueError(f"git materialise: not a plain file: {path!r}")
        parts = path.split("/")
        if (path.startswith("/") or _UNSAFE_NAME.search(path) or any(part in ("", ".", "..") or part.rstrip(". ").lower() in (".git", "git~1") for part in parts)):
            raise ValueError(f"git materialise: a name that is not plain: {path!r}")
        key = unicodedata.normalize("NFC", unicodedata.normalize("NFC", path).casefold())
        if seen.setdefault(key, path) != path:
            raise ValueError(f"git materialise: two names one disk would make one file: {seen[key]!r} and {path!r}")
        entries.append((oid, path))
    root = os.path.realpath(into)
    if os.listdir(root):
        raise ValueError("git materialise: the folder is not empty")
    command = [*_prefix(repo, False), "cat-file", "--batch"]
    try:
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError as exc:
        raise GitFault(f"git could not be started: {exc}") from exc
    timed_out = []
    late = threading.Timer(TIMEOUT, lambda: (timed_out.append(1), process.kill()))
    late.start()

    def ask() -> None:
        try:
            for oid, _path in entries:
                process.stdin.write(oid.encode("ascii") + b"\n")
            process.stdin.close()
        except OSError:
            pass                                                     # the process ended: what it said is read below
    asker = threading.Thread(target=ask, daemon=True)
    asker.start()
    try:
        with process:
            for oid, path in entries:
                head = process.stdout.readline().split()
                if len(head) != 3 or head[1] != b"blob":
                    raise ValueError(f"git materialise: no content for {path!r}")
                left = int(head[2])
                target = os.path.join(root, *path.split("/"))
                folder = os.path.dirname(target)
                os.makedirs(folder, exist_ok=True)
                if os.path.commonpath([os.path.realpath(folder), root]) != root:
                    raise ValueError(f"git materialise: {path!r} would lie outside the folder")
                with open(target, "xb") as out:
                    while left:
                        chunk = process.stdout.read(min(left, 1 << 20))
                        if not chunk:
                            raise ValueError(f"git materialise: the content of {path!r} ends early")
                        out.write(chunk)
                        left -= len(chunk)
                process.stdout.read(1)                               # the newline after an object
            process.kill()
    except ValueError:
        if timed_out:
            raise GitFault("git cat-file: no answer in time") from None
        raise
    finally:
        late.cancel()
    return len(entries)
