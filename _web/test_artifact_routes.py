#!/usr/bin/env python3
"""Tests for the Artifacts tab's routes (server.artifacts_route): create from a prepared folder, change, publish.
Run: python3 -I -m unittest discover -s _web -p 'test_*.py'"""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import artifacts as art  # noqa: E402
import server  # noqa: E402


class Routes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "_local").mkdir()
        self.old = (server.ROOT, server.ARTIFACTS, server.ART_NUDGE)
        server.ROOT, server.ARTIFACTS = self.root, art.Artifacts(self.root)
        self.nudges = []
        server.ART_NUDGE = lambda: self.nudges.append(1)
        page = self.root / "_propuestas" / "artifacts" / "informe"
        page.mkdir(parents=True)
        (page / "index.html").write_text("<h1>x</h1>")
        (self.root / "_propuestas" / "artifacts" / "sin-indice").mkdir()

    def tearDown(self):
        server.ROOT, server.ARTIFACTS, server.ART_NUDGE = self.old
        self.tmp.cleanup()

    def post(self, path, **body):
        return server.editor_call("POST", "/api/artifacts" + path, {}, body)

    def test_list_offers_only_folders_with_an_index(self):
        st, d = server.editor_call("GET", "/api/artifacts", {}, {})
        self.assertEqual((st, d["items"], d["sources"]), (200, [], ["informe"]))

    def test_a_folder_is_pending_until_it_is_published_and_again_when_it_changes(self):
        import os
        import time
        self.assertEqual(server.editor_call("GET", "/api/artifacts", {}, {})[1]["pending"], ["informe"])
        self.post("", slug="informe", title="I", source="informe")
        self.assertEqual(server.editor_call("GET", "/api/artifacts", {}, {})[1]["pending"], [])
        page = self.root / "_propuestas" / "artifacts" / "informe" / "index.html"
        page.write_text("<h1>nuevo</h1>")
        os.utime(page, (time.time() + 60,) * 2)
        self.assertEqual(server.editor_call("GET", "/api/artifacts", {}, {})[1]["pending"], ["informe"])

    def test_create_from_a_prepared_folder_publishes_and_tells_the_portal(self):
        st, d = self.post("", slug="informe", title="Informe", visibility="enlace", source="informe")
        self.assertEqual((st, d["published"], bool(d["token"])), (200, 1, True))
        self.assertEqual(self.nudges, [1])

    def test_a_refused_folder_leaves_nothing_behind(self):
        st, d = self.post("", slug="vacio", title="V", source="sin-indice")
        self.assertEqual(st, 422)
        self.assertEqual(server.ARTIFACTS.list(), [])
        self.assertEqual(self.nudges, [])

    def test_source_cannot_leave_the_prepared_folders(self):
        for src in ("..", "../..", "a/b", ".", "no-existe", "/etc"):
            self.assertEqual(self.post("", slug="x", title="x", source=src)[0], 404, src)
        outside = Path(self.tmp.name) / "out"
        outside.mkdir()
        (outside / "index.html").write_text("x")
        (self.root / "_propuestas" / "artifacts" / "enlace").symlink_to(outside)
        self.assertEqual(self.post("", slug="x", title="x", source="enlace")[0], 404)

    def test_visibility_token_publish_unpublish_delete(self):
        self.post("", slug="informe", title="I", visibility="login", source="informe")
        st, d = self.post("/update", slug="informe", visibility="enlace")
        old = d["token"]
        self.assertTrue(old)
        self.assertNotEqual(self.post("/token", slug="informe")[1]["token"], old)
        self.assertEqual(self.post("/update", slug="informe", visibility="publico")[1]["token"], "")
        self.assertEqual(self.post("/unpublish", slug="informe")[1]["published"], 0)
        self.assertEqual(self.post("/publish", slug="informe", n=1)[1]["published"], 1)
        self.assertEqual(self.post("/publish", slug="informe", n="1")[0], 400)
        self.assertEqual(self.post("/publish", slug="informe", n=9)[0], 404)
        self.assertEqual(self.post("/delete", slug="informe")[0], 200)
        self.assertEqual(server.ARTIFACTS.list(), [])

    def test_new_version_from_a_folder(self):
        self.post("", slug="informe", title="I", source="informe")
        st, d = self.post("/version", slug="informe", source="informe", publish=False)
        self.assertEqual((st, d["published"], len(d["versions"])), (200, 1, 2))

    def test_prepared_folders_are_not_listed_as_proposals(self):
        self.assertEqual([x["name"] for x in server.proposals_list()["sets"]], [])


if __name__ == "__main__":
    unittest.main()
