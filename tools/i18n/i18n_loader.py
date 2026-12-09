#!/usr/bin/env python3
# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""Language pack loading and HTML injection (shared by hub, attribute editor, and texture editor).

Design:
- The catalogs hold every text, English included: `catalogs/<app>/<lang>.json`, a flat dict of
  key -> display string, each language laid over en (and the app's over common). A text written
  next to its key in the code is a placeholder the catalog always wins over; a key missing from
  the catalogs is an error tests/test_i18n.py finds, shown as the key, never blocking display
- Replacement targets are (1) elements with `data-i18n` / `data-i18n-title` /
  `data-i18n-placeholder` attributes, (2) `t(key[, default text][, params])` calls in JS.
  params is a substitution dict for `{name}` placeholders (e.g. t('x.files', {n: 3})).
  Plural inflection is not handled (single form only; adjust wording in the catalog)
- Language resolution: env var CITYGML_LANG -> config file "lang" -> OS locale -> en
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

CATALOG_DIR = Path(__file__).resolve().parent / "catalogs"
SUPPORTED = ("en", "ja", "de")   # the one list of the languages the tools speak (build_bundle and tests read it)

# Keys start lowercase; camelCase is allowed after that because label.* keys
# embed CityGML localnames verbatim (e.g. label.storeysAboveGround).
_KEY = re.compile(r"^[a-z][A-Za-z0-9_.]{0,63}$")


def primary_language(value) -> str:
    """The language of a tag or locale: its primary subtag, lower case ("de-AT", "de_DE.UTF-8" →
    "de"), as the declaration reader takes a city's `lang` (V8: the first two letters were taken)."""
    return re.split(r"[-_.@]", value if isinstance(value, str) else "")[0].strip().lower()


def resolve_lang(config_lang: str | None = None) -> str:
    """Decide the display language. Priority: CITYGML_LANG > config > OS locale > en."""
    candidates = [os.environ.get("CITYGML_LANG"), config_lang]
    candidates += [os.environ.get(env) for env in ("LC_ALL", "LC_MESSAGES", "LANG")]
    for cand in candidates:
        if primary_language(cand) in SUPPORTED:
            return primary_language(cand)
    # Environments without env vars (e.g. Windows .bat launch) try the OS region setting
    try:
        import locale as _locale
        v = primary_language(_locale.getlocale()[0])
        if v in SUPPORTED:
            return v
    except Exception:
        pass
    return "en"


def load_catalog(app: str, lang: str, operator: "str | None" = None) -> dict:
    """Return the catalog for the given language, laid over en, the app's own catalog over the texts every screen shares
    (catalogs/common: tools/common.js). `{staff}` is filled in every text: the staff of the city's `operator` (the
    declaration's, in this language) when there is one, else the city's staff."""
    merged: dict = {}
    for name, layer in [(n, l) for n in ("common", app) for l in dict.fromkeys(("en", lang))]:
        p = CATALOG_DIR / name / f"{layer}.json"
        if not p.is_file():
            continue
        data = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError(f"catalog must be specified as an object: {p}")
        for k, v in data.items():
            if not (_KEY.match(k) and isinstance(v, str)):
                raise ValueError(f"invalid catalog key/value: {p}: {k!r}")
            merged[k] = v
    staff = merged.get("common.staff_of", "").replace("{operator}", operator) if operator else merged.get("common.staff_city", "")
    return {k: v.replace("{staff}", staff) for k, v in merged.items()}


def translate(app: str, key: str, default: "str | None" = None, lang: str = "en", operator: "str | None" = None,
              **params) -> str:
    """Translate server-generated (Python) text: the catalog's, else `default` (a placeholder while the code still
    carries one), else the key itself.

    - lang: the caller's (runtime.tr: the display language, ui_lang(), or the city's for repository
      text; V8: translate resolved one of its own, without the settings file)
    - {name} placeholders are substituted from params (same convention as JS t()); {staff} from operator (load_catalog)
    - Fail-open: catalog problems never block text display
    """
    try:
        s = load_catalog(app, lang, operator).get(key)
    except (ValueError, OSError):       # json.JSONDecodeError is a ValueError
        s = None
    s = s if s is not None else default if default is not None else key
    for k, v in params.items():
        s = s.replace("{" + k + "}", str(v))
    return s


# Injected apply script. Pages only need to use data-i18n attributes or t().
_APPLY_JS = """
window.t = function (key, dflt, params) {
  if (typeof dflt === 'object' && dflt !== null) { params = dflt; dflt = undefined; }
  var v = (window.I18N || {})[key];
  var s = (v !== undefined) ? v : (dflt !== undefined) ? dflt : key;
  if (params) {
    for (var k in params) s = s.split('{' + k + '}').join(params[k]);
  }
  return s;
};
document.addEventListener('DOMContentLoaded', function () {
  if (window.LANG) document.documentElement.lang = window.LANG;
  if (!window.I18N) return;
  document.querySelectorAll('[data-i18n]').forEach(function (el) {
    var v = window.I18N[el.getAttribute('data-i18n')];
    if (v !== undefined) el.textContent = v;
  });
  document.querySelectorAll('[data-i18n-title]').forEach(function (el) {
    var v = window.I18N[el.getAttribute('data-i18n-title')];
    if (v !== undefined) el.title = v;
  });
  document.querySelectorAll('[data-i18n-placeholder]').forEach(function (el) {
    var v = window.I18N[el.getAttribute('data-i18n-placeholder')];
    if (v !== undefined) el.placeholder = v;
  });
});
"""


def i18n_script(app: str, lang: str, operator: "str | None" = None) -> str:
    """Return the <script> block (LANG, I18N, apply function)."""
    catalog = load_catalog(app, lang, operator)
    payload = json.dumps(catalog, ensure_ascii=False).replace("</", "<\\/")
    return (f'<script id="city-i18n">\nwindow.LANG = "{lang}";\n'
            f"window.I18N = {payload};\n{_APPLY_JS}</script>\n")


def inject_i18n(html: bytes, app: str, lang: str, operator: "str | None" = None) -> bytes:
    """Inject the language pack into the HTML just before serving (right before </head>; at the top if absent)."""
    block = i18n_script(app, lang, operator).encode("utf-8")
    marker = b"</head>"
    i = html.find(marker)
    if i >= 0:
        return html[:i] + block + html[i:]
    return block + html
