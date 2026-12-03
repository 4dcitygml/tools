# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The settings file and the file of copies (runtime.update_json, copies.update): an unreadable or malformed file is never
silently replaced, a wrong shape is not an untyped error, a write is atomic and leaves nothing behind, two writers
lose nothing, and the copies are private to the person (#122, review F3 F5 F7 F15)."""
from __future__ import annotations

import os
import stat
import threading
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from tests.machine import only_on
from tests.support import SAMPLE_CITY, TempHome, runtime
from attr_editor import copies  # noqa: E402


class _Home(unittest.TestCase):
    def setUp(self):
        self.home = self.enterContext(TempHome())
        self.path = copies.path(SAMPLE_CITY)

    def aside(self) -> list:
        return sorted(p.name for p in self.path.parent.iterdir() if ".bad-" in p.name)

    def leftovers(self) -> list:
        return sorted(p.name for p in self.path.parent.iterdir() if ".tmp" in p.name)


class TestABrokenFileIsKeptAside(_Home):
    def test_a_file_that_does_not_parse_is_kept_under_a_name_with_the_time_and_said(self):
        copies.update(SAMPLE_CITY, "a" * 40, kind="attribute")
        text = self.path.read_text(encoding="utf-8")
        self.path.write_text(text.replace("}\n", "},\n").rstrip() + ",", encoding="utf-8")    # a trailing comma of a hand edit
        broken = self.path.read_bytes()
        said = StringIO()
        with redirect_stderr(said):
            copies.update(SAMPLE_CITY, "b" * 40, kind="attribute")
        self.assertEqual(list(copies.read(SAMPLE_CITY)), ["b" * 40])
        kept = self.aside()
        self.assertEqual(len(kept), 1)
        self.assertEqual((self.path.parent / kept[0]).read_bytes(), broken)
        self.assertIn(kept[0], said.getvalue())

    def test_a_file_with_a_byte_order_mark_is_read_and_loses_nothing(self):
        copies.update(SAMPLE_CITY, "a" * 40, kind="attribute")
        self.path.write_bytes(b"\xef\xbb\xbf" + self.path.read_bytes())
        copies.update(SAMPLE_CITY, "b" * 40, kind="attribute")
        self.assertEqual(sorted(copies.read(SAMPLE_CITY)), ["a" * 40, "b" * 40])
        self.assertEqual(self.aside(), [])

    def test_a_file_that_cannot_be_read_is_not_replaced(self):
        copies.update(SAMPLE_CITY, "a" * 40, kind="attribute")
        before = self.path.read_bytes()
        real = Path.read_text

        def refused(path, *a, **k):
            if path == self.path:
                raise PermissionError("denied")
            return real(path, *a, **k)
        with patch.object(Path, "read_text", refused), self.assertRaises(OSError):
            copies.update(SAMPLE_CITY, "b" * 40, kind="attribute")
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.aside(), [])

    def test_a_wrong_shape_is_set_aside_and_is_no_untyped_error(self):
        self.path.parent.mkdir(parents=True)
        for wrong in ('{"copies": []}', '{"copies": "x"}', '[1, 2]'):
            self.path.write_text(wrong, encoding="utf-8")
            with redirect_stderr(StringIO()):
                copies.update(SAMPLE_CITY, "c" * 40, kind="attribute")
            self.assertEqual(list(copies.read(SAMPLE_CITY)), ["c" * 40], wrong)
        self.assertEqual(len(self.aside()), 3)

    def test_the_settings_file_is_set_aside_the_same_way(self):
        runtime.config_path().write_text("{not json", encoding="utf-8")
        with redirect_stderr(StringIO()):
            runtime.update_config(lambda data: data.update(x=1))
        self.assertEqual(runtime.read_config(), {"x": 1})
        self.assertEqual(len([p for p in self.home.iterdir() if ".bad-" in p.name]), 1)


class TestTheWriteIsAtomicAndAlone(_Home):
    def test_a_failed_write_leaves_the_old_file_and_no_temporary_file(self):
        copies.update(SAMPLE_CITY, "a" * 40, kind="attribute")
        before = self.path.read_bytes()
        with patch.object(os, "replace", side_effect=OSError("disk full")), self.assertRaises(OSError):
            copies.update(SAMPLE_CITY, "b" * 40, kind="attribute")
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.leftovers(), [])

    def test_two_writers_at_once_lose_no_record(self):
        names = [f"{i:040x}" for i in range(12)]
        threads = [threading.Thread(target=copies.update, args=(SAMPLE_CITY, n), kwargs={"kind": "attribute"}) for n in names]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(copies.read(SAMPLE_CITY)), names)
        self.assertEqual(self.leftovers(), [])


@only_on("not-windows", "Windows keeps its default access rules: the files of the person's profile folder")
class TestTheCopiesArePrivate(_Home):
    def test_the_folder_is_the_persons_alone_and_so_is_the_file(self):
        old = os.umask(0o022)
        try:
            copies.update(SAMPLE_CITY, "a" * 40, kind="attribute")
        finally:
            os.umask(old)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.path.parent.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(self.path.parent.parent.stat().st_mode) & 0o077, 0)

    def test_a_file_an_older_version_made_open_to_others_is_closed(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text('{"copies": {}}', encoding="utf-8")
        self.path.chmod(0o644)
        self.path.parent.chmod(0o755)
        copies.update(SAMPLE_CITY, "a" * 40, kind="attribute")
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.path.parent.stat().st_mode), 0o700)


if __name__ == "__main__":
    unittest.main()
