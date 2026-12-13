#!/usr/bin/env python3
"""Tests for aprendizaje.py: the concept tree and the knowledge debt.
Run: python3 -I -m unittest discover -s _tools -p 'test_*.py'"""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import aprendizaje  # noqa: E402


class Tree(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        (root / "aprendizaje" / "mapa").mkdir(parents=True)
        (root / "aprendizaje" / "repaso").mkdir()
        self.root = root
        old = (aprendizaje.ROOT, aprendizaje.MAP)
        aprendizaje.ROOT, aprendizaje.MAP = root, root / "aprendizaje" / "mapa"
        self.addCleanup(lambda: setattr(aprendizaje, "ROOT", old[0]) or setattr(aprendizaje, "MAP", old[1]))

    def run_cmd(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = aprendizaje.main_with(list(args))
        return code, out.getvalue()

    def graph(self, *extra):
        code, out = self.run_cmd("graph", *extra)
        self.assertEqual(code, 0)
        return json.loads(out)

    def test_premises_make_levels_and_edges(self):
        self.run_cmd("add", "http", "HTTP is request and response", "--estado", "comprendido", "--today", "2026-12-01")
        self.run_cmd("add", "cookies", "A cookie is state the browser sends back", "--estado", "nuevo", "--premisas", "http", "--origen", "proyectos/x/tareas/t1")
        self.run_cmd("add", "sessions", "A session is a cookie that names server state", "--estado", "visto", "--premisas", "http,cookies")
        g = self.graph("--today", "2026-12-08")
        levels = {n["id"]: n["nivel"] for n in g["nodes"]}
        self.assertEqual(levels, {"http": 0, "cookies": 1, "sessions": 2})
        self.assertIn({"from": "cookies", "to": "sessions"}, g["edges"])
        self.assertEqual(g["due"], ["http"])  # understood a week ago, review was due the next day
        self.assertEqual(sorted(g["debt"]), ["cookies", "sessions"])

    def test_unknown_premises_are_refused_and_ignored(self):
        code, out = self.run_cmd("add", "a", "A claim", "--premisas", "ghost")
        self.assertEqual(code, 2)
        self.assertIn("ghost", out)
        self.run_cmd("add", "a", "A claim")
        (self.root / "aprendizaje" / "mapa" / "a.md").write_text(
            "---\ntipo: concepto\nestado: nuevo\nvisto: 2026-12-01\nrevisar: 2026-12-02\nintervalo: 1\norigen: x\npremisas: ghost, a\n---\n# A claim\n")
        node = self.graph()["nodes"][0]
        self.assertEqual(node["premisas"], [])  # a missing note and itself are dropped

    def test_a_cycle_does_not_hang(self):
        self.run_cmd("add", "a", "A")
        self.run_cmd("add", "b", "B", "--premisas", "a")
        path = self.root / "aprendizaje" / "mapa" / "a.md"
        path.write_text(path.read_text().replace("origen: sesion", "origen: sesion\npremisas: b"))
        self.assertEqual(len(self.graph()["nodes"]), 2)

    def test_debt_file_lists_what_is_pending_oldest_first_and_clears_when_learned(self):
        self.run_cmd("add", "old", "Old idea", "--estado", "nuevo", "--today", "2026-11-01", "--origen", "t-old")
        self.run_cmd("add", "newer", "Newer idea", "--estado", "visto", "--today", "2026-12-01")
        self.run_cmd("add", "known", "Known idea", "--estado", "comprendido")
        self.assertEqual(self.run_cmd("debt")[1].strip(), "2 pending concept(s)")
        text = (self.root / "aprendizaje" / "deuda.md").read_text()
        self.assertLess(text.index("Old idea"), text.index("Newer idea"))
        self.assertNotIn("Known idea", text)
        self.run_cmd("grade", "old", "ok")
        self.run_cmd("grade", "newer", "ok")
        self.run_cmd("debt")
        self.assertIn("Sin deuda.", (self.root / "aprendizaje" / "deuda.md").read_text())

    def test_bad_state_is_refused(self):
        self.assertEqual(self.run_cmd("add", "a", "A", "--estado", "listo")[0], 2)


if __name__ == "__main__":
    unittest.main()
