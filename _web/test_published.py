#!/usr/bin/env python3
"""Tests for the portal's copy of the published artifacts (published.py) and the three reads that feed it.
Run: python3 -I -m unittest discover -s _web -p 'test_*.py'"""
import base64
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import artifacts as art  # noqa: E402
import link  # noqa: E402
import published as pub  # noqa: E402
import runner  # noqa: E402
import server  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name).resolve()
        (base / "ws" / "_local").mkdir(parents=True)
        self.store = art.Artifacts(base / "ws")
        self.copy = pub.Published(base / "portal")
        self.src = base / "src"
        self.src.mkdir()
        (self.src / "index.html").write_text("<h1>uno</h1>")
        (self.src / "app.js").write_text("1")

    def tearDown(self):
        self.tmp.cleanup()

    def publish(self, slug="informe", **kw):
        self.store.create(slug, "Informe", **kw)
        self.store.add_version(slug, self.src, publish=True)

    def site(self, slug="informe", rel="index.html"):
        return (self.copy.dir / slug / "site" / rel).read_text()


class Local(Base):
    def test_a_published_artifact_is_copied_and_nothing_else(self):
        self.publish()
        self.store.create("borrador", "Aún no", "publico")
        self.store.add_version("borrador", self.src)  # stored, not published
        r = self.copy.sync(self.store)
        self.assertEqual((r["updated"], r["failed"]), (["informe"], {}))
        self.assertEqual(self.site(), "<h1>uno</h1>")
        self.assertEqual(self.copy.slugs(), ["informe"])
        self.assertEqual(self.copy.meta("informe")["visibility"], "login")

    def test_nothing_is_copied_again_when_nothing_changed(self):
        self.publish()
        self.copy.sync(self.store)
        self.assertEqual(self.copy.sync(self.store)["updated"], [])

    def test_a_new_version_replaces_the_files(self):
        self.publish()
        self.copy.sync(self.store)
        (self.src / "index.html").write_text("<h1>dos</h1>")
        (self.src / "app.js").unlink()
        self.store.add_version("informe", self.src, publish=True)
        self.assertEqual(self.copy.sync(self.store)["updated"], ["informe"])
        self.assertEqual(self.site(), "<h1>dos</h1>")
        self.assertFalse((self.copy.dir / "informe" / "site" / "app.js").exists())  # a file that left does not stay behind
        self.assertEqual([p.name for p in self.copy.dir.iterdir()], ["informe"])  # no stage or old folders

    def test_changing_only_the_visibility_does_not_copy_the_files_again(self):
        self.publish(visibility="publico")
        self.copy.sync(self.store)
        marker = self.copy.dir / "informe" / "site" / "marker"
        marker.write_text("x")  # would vanish if the files were copied again
        self.store.set("informe", visibility="enlace", title="Nuevo título")
        self.assertEqual(self.copy.sync(self.store)["updated"], ["informe"])
        self.assertTrue(marker.exists())
        m = self.copy.meta("informe")
        self.assertEqual((m["visibility"], m["title"]), ("enlace", "Nuevo título"))
        self.assertGreaterEqual(len(m["token"]), 30)
        self.store.set("informe", visibility="publico")
        self.copy.sync(self.store)
        self.assertEqual(self.copy.meta("informe")["token"], "")  # the old link is gone from the portal too

    def test_unpublishing_and_removing_delete_the_copy(self):
        self.publish()
        self.publish("otro")
        self.copy.sync(self.store)
        self.store.unpublish("informe")
        self.assertEqual(self.copy.sync(self.store)["removed"], ["informe"])
        self.store.remove("otro")
        self.assertEqual(self.copy.sync(self.store)["removed"], ["otro"])
        self.assertEqual(self.copy.slugs(), [])

    def test_a_file_bigger_than_one_chunk_arrives_whole(self):
        big = os.urandom(art.CHUNK * 2 + 123)
        (self.src / "data.json").write_bytes(big)
        self.publish()
        self.assertEqual(self.copy.sync(self.store)["failed"], {})
        self.assertEqual((self.copy.dir / "informe" / "site" / "data.json").read_bytes(), big)

    def test_the_store_only_lets_the_published_version_be_read(self):
        self.publish()
        (self.src / "index.html").write_text("<h1>borrador</h1>")
        n2 = self.store.add_version("informe", self.src)  # v2 stored, v1 still published
        with self.assertRaises(art.ArtifactError):
            self.store.read_chunk("informe", n2, "index.html")
        self.store.set("informe", visibility="login")
        for bad in ("../../artifacts.json", "/etc/passwd", "nope.html"):
            with self.assertRaises(art.ArtifactError, msg=bad):
                self.store.read_chunk("informe", 1, bad)
        with self.assertRaises(art.ArtifactError):
            self.store.published_files("nadie")


class Hostile(Base):
    """A source that lies: the portal must refuse and keep what it had."""

    class Liar:
        def __init__(self, files, data=b"x", visibility="publico", token="", n=1):
            self.files, self.data, self.vis, self.token, self.n = files, data, visibility, token, n

        def state(self):
            return [{"slug": "web", "title": "T", "visibility": self.vis, "token": self.token, "published": self.n, "updated": 1}]

        def published_files(self, slug):
            return {"n": self.n, "files": self.files}

        def read_chunk(self, slug, n, rel, offset=0):
            return {"d": base64.b64encode(self.data).decode(), "eof": True}

    def refused(self, source):
        r = self.copy.sync(source)
        self.assertIn("web", r["failed"], r)
        self.assertEqual(self.copy.slugs(), [])
        self.assertEqual([p.name for p in self.copy.dir.iterdir()] if self.copy.dir.exists() else [], [])  # nothing left behind

    def test_bad_lists_are_refused(self):
        ok = ["index.html", 1]
        for files in ([["../x.html", 1], ok], [["/etc/passwd", 1], ok], [[".env", 1], ok], [["a/../b.js", 1], ok], [["run.php", 1], ok], [["x.js", 1]], [ok, ok],
                      [["big.json", art.MAX_FILE + 1], ok], [["a.js", -1], ok], "no", [], [["a.js"]], [[1, 2]], [["a b.js", 1], ok]):
            with self.subTest(files=files):
                self.refused(self.Liar(files))

    def test_sizes_must_match_what_was_announced(self):
        self.refused(self.Liar([["index.html", 10]], data=b"short"))
        self.refused(self.Liar([["index.html", 2]], data=b"toolong"))
        self.refused(self.Liar([["index.html", 1]], data=b"x", n=1, visibility="otra"))
        self.refused(self.Liar([["index.html", 1]], visibility="enlace", token="corto"))

    def test_a_failed_update_keeps_the_previous_copy(self):
        self.publish()
        self.copy.sync(self.store)
        before = self.site()
        bad = self.Liar([["../x.html", 1], ["index.html", 1]], n=2)
        bad.state = lambda: [{"slug": "informe", "title": "T", "visibility": "publico", "token": "", "published": 2, "updated": 1}]
        r = self.copy.sync(bad)
        self.assertIn("informe", r["failed"])
        self.assertEqual(self.site(), before)
        self.assertEqual(self.copy.meta("informe")["n"], 1)

    def test_garbage_slugs_from_the_source_are_ignored(self):
        liar = self.Liar([["index.html", 1]])
        liar.state = lambda: [{"slug": s, "title": "T", "visibility": "publico", "token": "", "published": 1} for s in ("../x", "A", "api", "p", "ok")] + ["nada", 3]
        r = self.copy.sync(liar)
        self.assertEqual(r["updated"], ["ok"])
        self.assertEqual(self.copy.slugs(), ["ok"])


class OverTheLink(Base):
    def setUp(self):
        super().setUp()
        self.key = bytes.fromhex(link.new_key())
        self.hub = runner.Hub("127.0.0.1", 0, self.key, log=lambda *a: None)
        self.runner = runner.Runner(None, server.editor_call, log=lambda *a: None, artifacts=self.store)
        self.connected = threading.Event()
        self.hub.on_connect = self.connected.set
        threading.Thread(target=self.runner.run, args=("127.0.0.1", self.hub.address[1], self.key), daemon=True).start()
        self.assertTrue(self.connected.wait(10), "the runner did not connect")
        self.remote = runner.RemoteArtifacts(self.hub)

    def tearDown(self):
        self.runner.stop.set()
        self.hub.close()
        super().tearDown()

    def test_the_portal_copies_through_the_link(self):
        (self.src / "data.json").write_bytes(os.urandom(art.CHUNK + 5))
        self.publish(visibility="enlace")
        r = self.copy.sync(self.remote)
        self.assertEqual((r["updated"], r["failed"]), (["informe"], {}))
        self.assertEqual((self.copy.dir / "informe" / "site" / "data.json").read_bytes(), (self.src / "data.json").read_bytes())
        self.assertGreaterEqual(len(self.copy.meta("informe")["token"]), 30)

    def test_the_runner_nudges_and_a_reconnect_triggers_the_sync_hook(self):
        got = threading.Event()
        self.hub.on_event = lambda e: got.set() if e == {"kind": "artifacts"} else None
        self.runner.nudge_artifacts()
        self.assertTrue(got.wait(5))

    def test_the_closed_list_refuses_other_art_operations_and_a_runner_without_a_store(self):
        with self.assertRaises(runner.ApiFailure) as e:
            self.hub.request("art_write", {"slug": "x"})
        self.assertEqual(e.exception.status, 400)
        self.runner.artifacts = None
        with self.assertRaises(runner.ApiFailure) as e:
            self.remote.state()
        self.assertEqual(e.exception.status, 409)

    def test_errors_of_the_store_reach_the_portal_as_errors(self):
        with self.assertRaises(runner.ApiFailure) as e:
            self.remote.published_files("nadie")
        self.assertEqual(e.exception.status, 404)


if __name__ == "__main__":
    unittest.main()
