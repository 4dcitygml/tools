# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The building chooser (NOTES-v3.2.0 item 38, shape B): one page with the map, opened from the hub; its one output is
a building reference handed to a tool as `<tool url>?tile=<code>&bid=<gml:id>`. It knows no tool: the hub hands it the
tools and the data owner, so the map side can be changed alone."""
from __future__ import annotations

import ast
import json
import re
import subprocess
import unittest
from types import SimpleNamespace

from tests.machine import require
from tests.support import REPO_ROOT, load_app, route

CHOOSER = REPO_ROOT / "tools" / "chooser"


class TestTheChooserKnowsNoTool(unittest.TestCase):
    def test_its_module_imports_nothing_from_the_editors(self):
        tree = ast.parse((CHOOSER / "app.py").read_text(encoding="utf-8"))
        imported = {n.name for node in ast.walk(tree) if isinstance(node, ast.Import) for n in node.names}
        imported |= {node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
        self.assertEqual({m for m in imported if "editor" in m}, set(), imported)

    def test_its_files_name_no_tool(self):
        for path in sorted(CHOOSER.iterdir()):
            if path.is_file():
                src = path.read_text(encoding="utf-8")
                for name in ("attr_editor", "tex_editor", "/attr/", "/tex/"):
                    self.assertNotIn(name, src, f"{path.name} names {name}")


class TestTheChooserOffersTheHubsTools(unittest.TestCase):
    def test_the_page_gets_the_tools_and_the_map_the_hub_hands_it(self):
        chooser = load_app("chooser_app", "tools/chooser/app.py")
        tools = [{"key": "a", "label": "A", "desc": "d", "icon": "i", "url": "/a/"}]
        repo = SimpleNamespace(map_config=lambda: {"basemaps": {}})
        served = []
        stub = SimpleNamespace(serve_file=lambda path, values, app: served.append((path.name, values, app)))
        route(chooser.routes(lambda: repo, lambda: tools), chooser.PAGE)(stub, None)
        self.assertEqual(served, [("index.html", {"hub": "/", "map": {"basemaps": {}}, "tools": tools}, "chooser")])

    def test_the_hub_hands_it_its_tool_table(self):
        hub = load_app("hub_chooser", "tools/hub/app.py")
        route(hub.ROUTES, hub.chooser.PAGE, "GET")                    # one page route
        self.assertEqual({t["url"] for t in hub.TOOLS.values()}, {"/attr/", "/tex/"})

    def test_a_chosen_building_opens_each_tool_on_tile_and_bid_and_the_address_keeps_them(self):
        # the page's own choose() and remember(), run in Node with stand-ins for the map and the document
        page = (CHOOSER / "index.html").read_text(encoding="utf-8")
        code = "".join(re.search(rf"\nfunction {name}\(.*?\n}}\n", page, re.S)[0] for name in ("remember", "choose"))
        stand_in = """
            const els = {}; const $ = id => (els[id] ||= {children: [], appendChild(c) { this.children.push(c); }});
            const document = {createElement: () => ({})};
            const window = {CITYGML: {tools: [{url: '/a/', label: 'A', desc: 'd', icon: 'i'}, {url: '/b/', label: 'B', desc: 'd', icon: 'i'}]}};
            const location = {pathname: '/choose/', href: ''}; const addresses = [];
            const history = {replaceState: (_s, _t, url) => addresses.push(url)};
            const esc = s => s, t = k => k; const footprints = new Map(); let tile = {code: '5339 46&x'};
        """
        cases = """
            choose({gid: 'gml 1', buildingID: 'B-1'});
            const opened = els.toolList.children.map(btn => { btn.onclick(); return location.href; });
            const shown = [els.chosenTitle.textContent, els.chosenSub.textContent];
            choose(null);
            console.log(JSON.stringify({opened, shown, addresses, empty: els.toolList.textContent}));
        """
        done = subprocess.run([require("node"), "-e", stand_in + code + cases], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        got = json.loads(done.stdout)
        self.assertEqual(got["opened"], ["/a/?tile=5339%2046%26x&bid=gml%201", "/b/?tile=5339%2046%26x&bid=gml%201"])
        self.assertEqual(got["shown"], ["B-1", "gml 1"])
        self.assertEqual(got["addresses"], ["/choose/?tile=5339+46%26x&bid=gml+1", "/choose/?tile=5339+46%26x"])
        self.assertEqual(got["empty"], "chooser.side_empty")

    def test_the_hub_shows_one_entry_that_opens_the_chooser(self):
        page = (REPO_ROOT / "tools" / "hub" / "index.html").read_text(encoding="utf-8")
        self.assertIn('data-i18n="hub.chooser_label"', page)

if __name__ == "__main__":
    unittest.main()
