# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""A stand-in for program/hub.py: the launchers' loop runs it instead of the hub (tests/test_install_launcher.py,
.github/workflows/release-hub.yml). It prints one line, STAND-IN <CITYGML_HUB_TAG> <its arguments>, and ends with 0.
When <citygml-hub>/restart-once exists (text: "<newer tag> <exit code>"), it removes that file, copies its own version
folder to <citygml-hub>/<newer tag> and ends with that code: with 75 the launcher starts the newer copy, which ends with 0.

`stand_in_hub.py --make-zip <built zip> <new zip>` writes a copy of a built release zip whose program/hub.py is this file
(the release workflow installs that copy, so no hub starts there)."""
import os
import shutil
import sys
import zipfile
from pathlib import Path

if sys.argv[1:2] == ["--make-zip"]:
    with zipfile.ZipFile(sys.argv[2]) as built, zipfile.ZipFile(sys.argv[3], "w", zipfile.ZIP_DEFLATED) as copy:
        for item in built.infolist():
            copy.writestr(item, Path(__file__).read_bytes() if item.filename == "citygml-hub/program/hub.py" else built.read(item))
    sys.exit(0)
print("STAND-IN", os.environ.get("CITYGML_HUB_TAG", ""), *sys.argv[1:], flush=True)
version = Path(__file__).resolve().parent.parent
marker = version.parent / "restart-once"
if marker.is_file():
    newer, code = marker.read_text(encoding="utf-8").split()
    marker.unlink()
    shutil.copytree(version, version.parent / newer)
    sys.exit(int(code))
