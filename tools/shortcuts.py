# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The city's app: a macOS .app bundle in ~/Applications or a Windows .lnk in the Start menu,
registered by the hub by itself when it is missing (register); no screen has a button that makes one.

The launcher never embeds the clone's path. It embeds only the city id
(owner/repo) and points at the per-user launcher script in the tools folder
(~/Documents/citygml-tools/citygml.sh|.ps1), which resolves the clone from the
shared config at run time. So the icon keeps working wherever it is moved and
even after the clone is moved and re-registered. On Windows it runs the launcher's text as a scriptblock
(hand_over_command), so a machine policy on script files does not block it.

Locally created files carry no quarantine attribute (macOS) / mark-of-the-web
(Windows), so the icon opens without a security warning. The bundle is ad-hoc
signed when codesign is available; that is optional.

Standard-library only; macOS uses sips / iconutil / codesign / open from the
OS, Windows uses PowerShell (WScript.Shell COM, System.Drawing) — all present by default.
"""
from __future__ import annotations

import contextlib
import os
import plistlib
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import runtime


def safe_name(name: str, fallback: str = "CityGML") -> str:
    """A file-name-safe display name (keeps letters of any script, drops path separators etc.)."""
    cleaned = re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", str(name or "")).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned[:60] or fallback


def ensure_launcher() -> bool:
    """Make sure the per-user launcher exists and, when this program runs as an installed
    version, matches the copy shipped with it (the launcher is the program's, never edited
    by hand; a stale copy would lack newer modes such as --fetch-latest). In a source tree
    an existing launcher is left alone. True when the copy had to be (re)written."""
    target, source = runtime.launcher_path(), runtime.launcher_source()
    if not source.is_file() or target.is_file() and (
            not runtime.running_hub_tag() or target.read_bytes() == source.read_bytes()):
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f"{target.name}.tmp{os.getpid()}")   # replaced whole: a running launcher reads on in the old file
    try:
        shutil.copyfile(source, tmp)
        if not runtime.WINDOWS:
            tmp.chmod(0o755)
        os.replace(tmp, target)
    except OSError:
        with contextlib.suppress(OSError):   # what the failed write left goes, best effort and silently
            tmp.unlink(missing_ok=True)
        raise
    return True


def start_command(city: str) -> str:
    """What a person types to start the tools for this city again (Terminal / PowerShell); the
    city's app runs the same launcher with the same city (on Windows as hand_over_command does)."""
    if runtime.WINDOWS:
        return f'powershell -NoProfile -ExecutionPolicy Bypass -File "{runtime.launcher_path()}" "{city}"'
    launcher, home = runtime.launcher_path(), runtime.home()
    shown = ("~/" + shlex.quote(launcher.relative_to(home).as_posix()) if launcher.is_relative_to(home)
             else shlex.quote(str(launcher)))
    return f"{shown} {shlex.quote(city)}"


def hand_over_command(city: str) -> list:
    """Windows: the command that runs the launcher copy for city as the one-line command runs the installer, its text
    as a scriptblock (a machine policy for script files, AllSigned or AppLocker, does not refuse it); -FromCopy: it
    runs as a start from the file, what is installed starts and a download happens only when nothing is. Its exit code
    is the launcher's. The hub's hand-over and the city's Start menu entry both run it."""
    text = f"Get-Content -Raw -LiteralPath {ps_quote(runtime.launcher_path())}"
    return ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
            f"& ([scriptblock]::Create(({text}))) {ps_quote(city)} -FromCopy; exit $LASTEXITCODE"]


# ---- macOS ----

def _iconset(logo: Path, work: Path) -> "Path | None":
    """PNG logo → .icns via sips + iconutil (both ship with macOS). None when unavailable."""
    if not (logo and logo.is_file()) or not shutil.which("sips") or not shutil.which("iconutil"):
        return None
    iconset = work / "icon.iconset"
    iconset.mkdir(parents=True, exist_ok=True)
    try:
        for size in (16, 32, 128, 256, 512):
            for scale in (1, 2):
                px = size * scale
                name = f"icon_{size}x{size}{'@2x' if scale == 2 else ''}.png"
                subprocess.run(["sips", "-z", str(px), str(px), str(logo), "--out", str(iconset / name)],
                               capture_output=True, check=True, timeout=60)
        icns = work / "icon.icns"
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(icns)],
                       capture_output=True, check=True, timeout=60)
        return icns if icns.is_file() else None
    except (OSError, subprocess.SubprocessError):
        return None


APP_ID = "org.4dcitygml.launcher."


START = "start.command"   # in Contents/Resources: what Terminal runs


def _write_launch(exe: Path, city: str) -> None:
    """The bundle's executable hands Contents/Resources/start.command to Terminal through LaunchServices
    (`open -a Terminal`): no Apple Events, so no Automation permission, and no text through the person's login
    shell. Terminal runs the file itself (its #!/bin/bash line) in a visible, closable window. Only the city id is
    embedded; the launcher path is derived from $HOME at run time."""
    tools_dir, home = runtime.tools_dir(), runtime.home()
    launcher = (f'"$HOME"/{shlex.quote((tools_dir.relative_to(home) / "citygml.sh").as_posix())}'
                if tools_dir.is_relative_to(home) else shlex.quote(str(tools_dir / "citygml.sh")))
    head = "#!/bin/bash\n# Copyright (c) 2026 4dcitygml — desktop launcher (generated by the hub)\n"
    start = exe.parent.parent / "Resources" / START
    start.parent.mkdir(parents=True, exist_ok=True)
    start.write_text(f"{head}exec {launcher} {shlex.quote(city)}\n", encoding="utf-8")
    exe.write_text(f'{head}exec open -a Terminal "${{0%/MacOS/*}}/Resources/{START}"\n', encoding="utf-8")
    for script in (start, exe):
        script.chmod(0o755)


def _sign(app: Path) -> None:
    if shutil.which("codesign"):
        r = subprocess.run(["codesign", "--force", "-s", "-", str(app)], capture_output=True, timeout=60)
        if r.returncode:
            print(f"codesign {app.name} returned {r.returncode}: {r.stderr.decode('utf-8', 'replace').strip()}", file=sys.stderr)


def create_mac_app(dest_dir: Path, display_name: str, city: str,
                   logo: "Path | None" = None, sign: bool = True) -> Path:
    """Create <dest_dir>/<display_name>.app that opens Terminal and runs the per-user launcher."""
    name = safe_name(display_name)
    app = dest_dir / f"{name}.app"
    contents = app / "Contents"
    resources = contents / "Resources"
    if app.exists():
        shutil.rmtree(app)
    (contents / "MacOS").mkdir(parents=True)
    resources.mkdir(parents=True)
    _write_launch(contents / "MacOS" / "launch", city)
    info = {
        "CFBundleName": name,
        "CFBundleDisplayName": name,
        "CFBundleIdentifier": APP_ID + re.sub(r"[^A-Za-z0-9]+", "-", city).strip("-").lower(),
        "CFBundleVersion": "2",   # "1" / "1.0": every icon hubs made before; older.remove_old_icons moves those to the trash
        "CFBundleShortVersionString": "2.0",   # Spotlight's kMDItemVersion
        "CFBundlePackageType": "APPL",
        "CFBundleExecutable": "launch",
        "LSMinimumSystemVersion": "12.0",
    }
    icns = _iconset(logo, resources) if logo else None
    if icns:
        info["CFBundleIconFile"] = "icon"
        shutil.rmtree(resources / "icon.iconset", ignore_errors=True)
    with open(contents / "Info.plist", "wb") as fh:
        plistlib.dump(info, fh)
    if sign:
        _sign(app)
    return app


# ---- Windows ----

def ps_quote(value) -> str:
    """A value as a PowerShell single-quoted string: a quote inside is doubled, PowerShell's own
    escape, so no value becomes code. PowerShell reads U+2018..U+201B as single quotes too."""
    return "'" + re.sub("(['\u2018\u2019\u201a\u201b])", r"\1\1", str(value)) + "'"


def create_windows_shortcut(dest_dir: Path, display_name: str, city: str,
                            logo: "Path | None" = None) -> Path:
    """Create <dest_dir>/<display_name>.lnk that runs the per-user launcher with the city id: powershell.exe with
    hand_over_command's arguments, as the Windows command line subprocess gives the hand-over."""
    name = safe_name(display_name)
    lnk = dest_dir / f"{name}.lnk"
    tools_dir = runtime.tools_dir()
    icon = ""
    if logo and logo.is_file():
        ico = tools_dir / f"{re.sub(r'[^A-Za-z0-9]+', '-', city)}.ico"
        ps_icon = (
            "Add-Type -AssemblyName System.Drawing; "
            f"$bmp = [System.Drawing.Bitmap]::FromFile({ps_quote(logo)}); "
            "$sq = New-Object System.Drawing.Bitmap 256,256; $g = [System.Drawing.Graphics]::FromImage($sq); "
            "$g.DrawImage($bmp, 0, 0, 256, 256); $g.Dispose(); "
            "$icon = [System.Drawing.Icon]::FromHandle($sq.GetHicon()); "
            f"$fs = [System.IO.File]::Create({ps_quote(ico)}); $icon.Save($fs); $fs.Close()"
        )
        try:
            subprocess.run(["powershell", "-NoProfile", "-Command", ps_icon], capture_output=True, timeout=60)
            if ico.is_file():
                icon = str(ico)
        except (OSError, subprocess.SubprocessError):
            icon = ""
    args = subprocess.list2cmdline(hand_over_command(city)[1:])
    ps = (
        "$ws = New-Object -ComObject WScript.Shell; "
        f"$s = $ws.CreateShortcut({ps_quote(lnk)}); "
        "$s.TargetPath = 'powershell.exe'; "
        f"$s.Arguments = {ps_quote(args)}; "
        f"$s.WorkingDirectory = {ps_quote(tools_dir)}; "
        + (f"$s.IconLocation = {ps_quote(icon)}; " if icon else "")
        + "$s.Save()"
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, check=True, timeout=60)
    return lnk


def app_folder() -> Path:
    """Where the city's app is registered: ~/Applications (macOS), the Start menu's Programs folder (Windows)."""
    if runtime.WINDOWS:
        return Path(os.environ.get("APPDATA") or runtime.home() / "AppData" / "Roaming") / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    return runtime.home() / "Applications"


def register(clone_root) -> "Path | None":
    """Make the app of the clone's city in app_folder() when none of its name is there (macOS, Windows); nothing when it
    exists. Returns the app made, else None; a failure is logged, never raised (called at hub start)."""
    city = runtime.clone_city(clone_root)
    if not city or not (sys.platform == "darwin" or runtime.WINDOWS):
        return None
    cfg = runtime.city_meta(clone_root)
    name, lang = cfg.get("name"), runtime.norm_lang(cfg.get("lang"))
    display = str((name.get(lang) or name.get("en") or next(iter(name.values()), city)) if isinstance(name, dict)
                  else (name or city.split("/")[-1]))
    folder = app_folder()
    if (folder / (safe_name(display) + (".lnk" if runtime.WINDOWS else ".app"))).exists():
        return None
    try:
        folder.mkdir(parents=True, exist_ok=True)
        ensure_launcher()
        logo = runtime.city_logo(clone_root)   # validated: inside the clone, an image
        make = create_windows_shortcut if runtime.WINDOWS else create_mac_app
        return make(folder, display, city, logo[0] if logo else None)
    except (OSError, subprocess.SubprocessError) as e:
        print(f"The app of {city} was not made: {e}", file=sys.stderr)
        return None
