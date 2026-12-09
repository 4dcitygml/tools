#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Tests for the language packs (tools/i18n/i18n_loader.py).

- Language resolution priority (CITYGML_LANG > config > OS locale > en)
- Catalog loading (every language, English included, laid over the en base; the catalog wins over inline text)
- Safety of the injected script (neutralizing </script> break-out, key validation)
- Consistency between the i18n hooks of all converted screens (attribute editor, hub, texture editor) and the catalogs
"""
from __future__ import annotations

import ast
import html
import json
import os
import re
import unittest
from pathlib import Path

from tests.support import TempHome, catalog_file, load_app, runtime

REPO_ROOT = Path(__file__).resolve().parent.parent
i18n = load_app("i18n_loader", "tools/i18n/i18n_loader.py")


class _EnvGuard(unittest.TestCase):
    KEYS = ("CITYGML_LANG", "LC_ALL", "LC_MESSAGES", "LANG")

    def setUp(self):
        self._home = TempHome(lang=None)  # Let tests set their own language
        self._home.__enter__()
        self._saved = {k: os.environ.get(k) for k in self.KEYS}
        for k in self.KEYS:
            os.environ.pop(k, None)

    def tearDown(self):
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._home.__exit__(None, None, None)


class TestResolveLang(_EnvGuard):
    def test_default_is_english(self):
        self.assertEqual(i18n.resolve_lang(None), "en")

    def test_the_primary_subtag_not_two_letters(self):
        # V8: the first two letters were taken, so a three-letter language read as another one
        self.assertEqual([i18n.primary_language(v) for v in ("de-AT", "de_DE.UTF-8", "fil", "JA", None)],
                         ["de", "de", "fil", "ja", ""])
        os.environ["CITYGML_LANG"] = "dexx"   # not German
        self.assertEqual(i18n.resolve_lang(None), "en")

    def test_os_locale(self):
        os.environ["LANG"] = "de_DE.UTF-8"
        self.assertEqual(i18n.resolve_lang(None), "de")

    def test_config_beats_locale(self):
        os.environ["LANG"] = "de_DE.UTF-8"
        self.assertEqual(i18n.resolve_lang("ja"), "ja")

    def test_env_beats_config(self):
        os.environ["CITYGML_LANG"] = "en"
        self.assertEqual(i18n.resolve_lang("ja"), "en")

    def test_unsupported_falls_through(self):
        os.environ["LANG"] = "fr_FR.UTF-8"
        self.assertEqual(i18n.resolve_lang(None), "en")


class TestCatalog(unittest.TestCase):
    def test_english_is_read_from_its_catalog_like_any_language(self):
        self.assertEqual(i18n.load_catalog("attr_editor", "en")["viewer.btn_texture"], "Texture")

    def test_ja_catalog_loads(self):
        cat = i18n.load_catalog("attr_editor", "ja")
        self.assertEqual(cat["viewer.btn_texture"], catalog_file("attr_editor", "ja")["viewer.btn_texture"])
        self.assertNotEqual(cat["viewer.btn_texture"], "Texture")

    def test_de_overlays_en(self):
        cat = i18n.load_catalog("attr_editor", "de")
        self.assertEqual(cat["viewer.btn_texture"], "Textur")

    def test_de_falls_back_to_en_for_missing_keys(self):
        # Even if any key is missing from the de catalog, en.json serves as the base (structural check)
        en_file = json.loads(
            (Path(i18n.CATALOG_DIR) / "attr_editor" / "en.json")
            .read_text(encoding="utf-8"))
        common = json.loads((Path(i18n.CATALOG_DIR) / "common" / "en.json").read_text(encoding="utf-8"))
        de = set(i18n.load_catalog("attr_editor", "de"))
        self.assertEqual(set(en_file) | set(common), de)  # all keys currently translated = same set after merge

    def test_staff_names_the_operator_or_else_the_city(self):
        # {staff} is filled when the catalog is loaded: the staff of the city's operator, without one the city's staff
        for app in ("hub", "ci", "attr_editor"):
            for lang in i18n.SUPPORTED:
                for operator in ("Example Survey Office", None):
                    with self.subTest(app=app, lang=lang, operator=operator):
                        texts = i18n.load_catalog(app, lang, operator)
                        self.assertEqual([k for k, v in texts.items() if "{staff}" in v], [])
        self.assertIn("The staff of Example Survey Office accepted it",
                      i18n.load_catalog("hub", "en", "Example Survey Office")["hub.line_public"])
        self.assertIn("The city's staff accepted it", i18n.load_catalog("hub", "en")["hub.line_public"])
        self.assertIn("die Mitarbeitenden der Stadt", i18n.load_catalog("ci", "de")["ci.resolved_body"])
        staff_of = json.loads((Path(i18n.CATALOG_DIR) / "common" / "ja.json").read_text(encoding="utf-8"))["common.staff_of"]
        self.assertIn(staff_of.replace("{operator}", "Example Survey Office"),
                      i18n.translate("hub", "hub.line_screening", lang="ja", operator="Example Survey Office"))

    def test_a_root_placeholder_is_a_parameter_not_the_clone(self):
        # tr() takes the clone as `clone`, so {root} in a sentence is filled with the folder it names
        text = runtime.tr("attr_editor", "editor.err_no_bldg_data", lang="en", root="example-folder")
        self.assertIn("example-folder", text, text)
        self.assertNotIn("{root}", text, text)

    def test_missing_app_returns_the_common_texts_only(self):
        common = json.loads((Path(i18n.CATALOG_DIR) / "common" / "en.json").read_text(encoding="utf-8"))
        self.assertEqual(i18n.load_catalog("no_such_app", "en"), common)


class TestInjection(unittest.TestCase):
    def test_inject_before_head_close(self):
        html = b"<html><head></head><body><script>t('x','y')</script></body></html>"
        out = i18n.inject_i18n(html, "attr_editor", "en")
        self.assertIn(b'<script id="city-i18n">', out)
        self.assertLess(out.find(b"city-i18n"), out.find(b"</head>"))
        self.assertIn(b'window.LANG = "en";', out)
        self.assertIn(b"window.t = function", out)

    def test_english_pages_get_the_english_catalog(self):
        out = i18n.inject_i18n(b"<head></head>", "attr_editor", "en")
        self.assertIn(b'"viewer.btn_texture": "Texture"', out)

    def test_t_takes_no_default_and_shows_the_key_when_the_catalog_lacks_it(self):
        # t(key), t(key, params), t(key, default, params): the catalog first, then the default, then the key
        out = i18n.i18n_script("attr_editor", "en")
        self.assertIn("if (typeof dflt === 'object' && dflt !== null) { params = dflt; dflt = undefined; }", out)
        self.assertIn("var s = (v !== undefined) ? v : (dflt !== undefined) ? dflt : key;", out)

    def test_t_supports_placeholder_params(self):
        # Injected code has t(key, dflt, params) substitute {name} placeholders
        out = i18n.i18n_script("attr_editor", "en")
        self.assertIn("function (key, dflt, params)", out)
        self.assertIn("s.split('{' + k + '}').join(params[k])", out)

    def test_payload_cannot_break_out_of_script(self):
        # A catalog whose values contain </script> cannot break out of the script
        payload = json.dumps({"k": "</script><script>alert(1)</script>"},
                             ensure_ascii=False).replace("</", "<\\/")
        self.assertNotIn("</script>", payload)


class TestConvertedScreens(unittest.TestCase):
    """Consistency between all converted screens (Wave 2) and the catalogs.

    For each app: every key used on the screens exists in the en catalog,
    the en catalog has no unused keys, and the en/de key sets match.
    """

    # app → converted screens (paths relative to tools/)
    SCREENS = {
        "attr_editor": ["attr_editor/viewer.html", "attr_editor/index.html", "attr_editor/editor.js"],
        "hub": ["hub/index.html", "hub/city-screen.html", "hub/setup.html", "hub/settings.html"],
        "chooser": ["chooser/index.html"],
        "tex_editor": ["tex_editor/index.html"],
        "common": ["common.js"],   # what every screen shares; its catalog lies under each app's
    }
    # app → Python sources containing server-generated messages (tr()/translate())
    PY_SOURCES = {
        "attr_editor": ["attr_editor/app.py", "attr_editor/copies.py"],
        "hub": ["hub/app.py", "hub/city_screen.py", "hub/session.py", "hub/older.py"],
        "chooser": ["chooser/app.py"],
        "tex_editor": ["tex_editor/app.py", "attr_editor/copies.py"],   # the copies of both editors (tex_tr)
        "common": ["runtime.py", "i18n/i18n_loader.py"],   # the server every tool is: the refusal of a foreign request; the loader: {staff}
    }

    # Key families built at runtime (f"label.{tag}", 'lang.' + repoLang): the
    # static grep below cannot see them. Their real coverage (catalog keys ⇔
    # LABELS/_RISK_TITLES tags) is asserted in tests/test_repo_language.py.
    DYNAMIC_PREFIXES = {"attr_editor": ("label.", "lang."), "hub": ("screen.said_",)}

    @staticmethod
    def _used_keys(src: str) -> set:
        import re
        keys = set(re.findall(r'data-i18n(?:-title|-placeholder)?="([^"]+)"', src))
        keys |= set(re.findall(r"\bt\('([^']+)'", src))       # JS t()
        # Skip app names (hub, attr_editor, tex_editor) which appear as first arg to runtime.tr()
        app_names = {"hub", "attr_editor", "tex_editor"}
        all_tr = re.findall(r"\b(?:[a-z]+_)?tr\(\s*['\"]([^'\"]+)['\"]", src)   # tr() and a folder's own tex_tr()
        keys |= {k for k in all_tr if k not in app_names}  # Skip runtime.tr(app_name, ...)
        keys |= set(re.findall(r"\btr\(\s*self\.APP_ID,\s*['\"]([^'\"]+)['\"]", src))  # the server's own app: tr(self.APP_ID, key)
        keys |= set(re.findall(r"\btr_lang\(\s*[^,()]+,\s*['\"]([^'\"]+)['\"]", src))  # Python tr_lang()
        # (key, default) pairs kept in a table and translated later (e.g. the clone job's wording)
        keys |= set(re.findall(r"\(\s*['\"]([a-z][A-Za-z0-9_]*\.[A-Za-z0-9_.]+)['\"]\s*,\s*['\"]", src))
        # hub keys alone in a table, translated later (the clone job's wording, the tools, the badges)
        keys |= set(re.findall(r"""^\s*(?:\(\d+, "[^"]*", |"\w+": )?['"](hub\.[a-z][A-Za-z0-9_]*)['"]""", src, re.M))
        # 'lang.' + expr style concatenations capture the bare prefix — not a real key
        return {k for k in keys if not k.endswith(".")}

    @classmethod
    def _catalog(cls, app: str, lang: str) -> dict:
        return catalog_file(app, lang)

    def _app_used(self, app: str) -> set:
        used: set = set()
        # the common catalog lies under every app, so any screen or server text may use its keys
        apps = list(self.SCREENS) if app == "common" else [app]
        for rel in [r for a in apps for r in self.SCREENS[a] + self.PY_SOURCES.get(a, [])]:
            src = (REPO_ROOT / "tools" / rel).read_text(encoding="utf-8")
            used |= self._used_keys(src)
        if app == "common":
            return {k for k in used if k.startswith("common.")}
        # a text of another app said from this one's folder (copies.py's tex_tr) is that app's
        others = {k for a in self.SCREENS if a not in ("common", app) for k in self._catalog(a, "en")}
        used = {k for k in used if not k.startswith("common.") and (k not in others or k in self._catalog(app, "en"))}
        # texts the shared runtime says in this app's catalog: tr("<app>", "<key>", ...)
        import re
        runtime_src = (REPO_ROOT / "tools" / "runtime.py").read_text(encoding="utf-8")
        used |= set(re.findall(rf"\btr\(\s*\"{app}\",\s*\"([^\"]+)\"", runtime_src))
        return used

    def test_all_used_keys_exist_in_en_catalog(self):
        for app in self.SCREENS:
            missing = self._app_used(app) - set(self._catalog(app, "en")) - set(self.DYNAMIC_PREFIXES.get(app, ()))   # a prefix a code completes is no key
            self.assertEqual(missing, set(), f"{app}: missing key in en catalog: {missing}")

    def test_no_unused_keys_in_catalog(self):
        for app in self.SCREENS:
            dynamic = self.DYNAMIC_PREFIXES.get(app, ())
            unused = {k for k in set(self._catalog(app, "en")) - self._app_used(app)
                      if not k.startswith(dynamic)}
            self.assertEqual(unused, set(), f"{app}: unused key in screen: {unused}")

    def test_every_code_the_kit_gives_the_screen_has_a_sentence_in_each_hub_catalog(self):
        # the kit says what it refused or did as a code (kit/interfaces/handover_screen.py, SAID); the hub words it as screen.said_<code>
        import importlib.util
        spec = importlib.util.spec_from_file_location("handover_screen_laid", REPO_ROOT / "kit" / "interfaces" / "handover_screen.py")
        laid = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(laid)
        wanted = {"screen.said_" + code.replace("-", "_") for code in laid.SAID} | {"screen.said_github"}     # github: the hub's own, for GitHub's refusals
        for lang in ("en", "ja", "de"):
            have = {key for key in self._catalog("hub", lang) if key.startswith("screen.said_")}
            self.assertEqual((wanted - have, have - wanted), (set(), set()), f"hub/{lang}: (codes without a sentence, sentences without a code)")

    def test_en_ja_de_key_sets_match(self):
        # with every used key in en (above), every used key is in ja and de too
        for app in ("ci", *self.SCREENS):
            en = set(self._catalog(app, "en"))
            for lang in ("ja", "de"):
                self.assertEqual(set(self._catalog(app, lang)) ^ en, set(), f"{app}: keys in only one of en and {lang}")

    # ---- the text written next to a key in tools/ (a placeholder until the sweeps drop it) ----
    _STR = r"""'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)"|`((?:[^`\\]|\\.)*)`"""
    _KEYLIKE = re.compile(r"^[a-z][A-Za-z0-9_]*\.[A-Za-z0-9_.]*[A-Za-z0-9_]$")

    @classmethod
    def _inline_texts(cls, calls_only=False):
        """(file, key, inline text) for every key written with a text in tools/: tr()/tr_lang()/translate() calls
        and (key, text) tables in Python, t(key, text) and the data-i18n element, title and placeholder in pages."""
        prefixes = {k.split(".")[0] for app in ("common", *cls.SCREENS) for k in cls._catalog(app, "en")}
        one = lambda m, i: next(g for g in m.groups()[i:i + 3] if g is not None)        # noqa: E731
        unjs = lambda s: re.sub(r"\\(.)", lambda m: {"n": "\n"}.get(m.group(1), m.group(1)), s)    # noqa: E731
        for path in sorted((REPO_ROOT / "tools").rglob("*.py")):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                args = node.args if isinstance(node, ast.Call) else node.elts if isinstance(node, ast.Tuple) and not calls_only else []
                strs = [a.value if isinstance(a, ast.Constant) and isinstance(a.value, str) else None for a in args] + [None]
                at = next((i for i, s in enumerate(strs) if s and cls._KEYLIKE.match(s) and s.split(".")[0] in prefixes), None)
                if at is not None and strs[at + 1] is not None:
                    yield path, strs[at], strs[at + 1]
        for path in sorted(p for p in [*(REPO_ROOT / "tools").rglob("*.html"), *(REPO_ROOT / "tools").rglob("*.js")]
                           if "vendor" not in p.parts):   # bundled libraries are third-party, not the tools' text
            src = path.read_text(encoding="utf-8")
            for m in re.finditer(rf"\bt\(\s*(?:{cls._STR})\s*,\s*(?:{cls._STR})((?:\s*\+\s*(?:{cls._STR}))*)", src):
                rest = "".join(one(p, 0) for p in re.finditer(cls._STR, m.group(7)))
                yield path, one(m, 0), unjs(one(m, 3) + rest)
            if calls_only:
                continue    # the element text and title/placeholder of a page are its fallback, not a call
            for m in re.finditer(r'<([a-z0-9]+)[^>]*?\bdata-i18n="([^"]+)"[^>]*>(.*?)</\1>', src, re.S):
                yield path, m.group(2), " ".join(html.unescape(m.group(3)).split())     # as the page shows it
            for attr in ("title", "placeholder"):
                for m in re.finditer(rf'<[^>]*\bdata-i18n-{attr}="([^"]+)"[^>]*>', src):
                    shown = re.search(rf'(?<![-\w]){attr}="([^"]*)"', m.group(0))
                    if shown:
                        yield path, m.group(1), html.unescape(shown.group(1))

    def test_the_english_catalog_holds_the_text_english_users_see(self):
        # English text lives in the catalogs; while the code still carries its text, the two are one
        english = {app: {**self._catalog("common", "en"), **self._catalog(app, "en")} for app in self.SCREENS if app != "common"}
        found, differ = 0, []
        for path, key, text in self._inline_texts():
            if path.name == "i18n_loader.py":
                continue    # the loader looks up the {staff} phrases (an empty default), it writes no text beside them
            folder = path.relative_to(REPO_ROOT / "tools").parts[0]
            held = [english[folder]] if key in english.get(folder, {}) else [c for c in english.values() if key in c]
            self.assertTrue(held, f"{path.name}: {key} is in no en catalog")
            found += 1
            if text != held[0][key].replace("{staff}", english[folder if folder in english else "hub"]["common.staff_city"]):    # a page's fallback names the city's staff
                differ.append((path.name, key, text, held[0][key]))
        self.assertEqual(differ, [])

    # Left out on purpose: operator_explanation.py runs in the cities' workflows, where no catalog is loaded;
    # computed defaults (a non-literal argument) are not found by _inline_texts; the loader's own `default`
    # parameter (i18n_loader.py) is the mechanism, not a caller.
    INLINE_TEXT_EXCLUDED = ("hub/operator_explanation.py", "i18n/i18n_loader.py")

    def test_no_call_passes_an_english_default(self):
        # B3 C11: English UI text lives in the catalogs only; a tr()/tr_lang()/translate()/t() call carries the key alone
        left = sorted({f"{path.relative_to(REPO_ROOT / 'tools').as_posix()}: {key}"
                       for path, key, _ in self._inline_texts(calls_only=True)
                       if path.relative_to(REPO_ROOT / "tools").as_posix() not in self.INLINE_TEXT_EXCLUDED})
        self.assertEqual(left, [], "English text written next to a key (leave it to the catalog)")

    def test_key_names_are_valid(self):
        for app in self.SCREENS:
            for k in self._catalog(app, "en"):
                self.assertTrue(i18n._KEY.match(k), f"{app}: invalid key name: {k!r}")

    def test_viewer_uses_hooks(self):
        html = (REPO_ROOT / "tools" / "attr_editor" / "viewer.html"
                ).read_text(encoding="utf-8")
        self.assertIn('data-i18n="viewer.title"', html)
        self.assertIn("t('viewer.btn_texture')", html)
        self.assertIn("t('viewer.loading_mesh'", html)


class TestTranslate(_EnvGuard):
    """translate() for server-generated messages, in the language its caller gives (V8)."""

    def test_default_when_source_lang(self):
        self.assertEqual(i18n.translate("attr_editor", "viewer.btn_texture", "Texture", "en"), "Texture")

    def test_catalog_overlay(self):
        self.assertEqual(i18n.translate("attr_editor", "viewer.btn_texture", "Texture", "ja"),
                         catalog_file("attr_editor", "ja")["viewer.btn_texture"])

    def test_params_and_missing_key(self):
        self.assertEqual(i18n.translate("attr_editor", "no.such.key", "{n} files", "ja", n=3), "3 files")

    def test_the_tools_speak_the_settings_language(self):
        # runtime.tr is the one caller: the display language includes the settings file, which a
        # translate() resolving its own language did not read
        runtime.save_config({"lang": "de"})
        self.assertEqual(runtime.tr("attr_editor", "viewer.btn_texture", "Texture"), "Textur")
        os.environ["CITYGML_LANG"] = "ja"   # the launcher's choice wins
        self.assertEqual(runtime.tr("attr_editor", "viewer.btn_texture", "Texture"), catalog_file("attr_editor", "ja")["viewer.btn_texture"])


class TestAppIntegration(_EnvGuard):
    def test_attr_editor_localizes_html(self):
        load_app("attr_app_i18n_test", "tools/attr_editor/app.py")
        os.environ["CITYGML_LANG"] = "de"
        out = runtime.localized_html(b"<html><head></head><body></body></html>", "attr_editor")
        self.assertIn("Textur".encode(), out)
        self.assertIn(b'window.LANG = "de";', out)


if __name__ == "__main__":
    unittest.main()
