#!/usr/bin/env python3
"""Tests for the artifact store. Run: python3 -I -m unittest discover -s _web -p 'test_*.py'"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import artifacts  # noqa: E402
from artifacts import ArtifactError  # noqa: E402


class Store(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name).resolve()
        self.root = self.base / "ws"
        (self.root / "_local").mkdir(parents=True)
        self.store = artifacts.Artifacts(self.root)
        self.src = self.base / "src"
        self.src.mkdir()
        (self.src / "index.html").write_text("<h1>hola</h1>")
        (self.src / "app.js").write_text("1")

    def tearDown(self):
        self.tmp.cleanup()

    def new(self, slug="informe", **kw):
        return self.store.create(slug, kw.pop("title", "Informe"), **kw)

    # -- the folder
    def test_a_good_folder_is_listed(self):
        (self.src / "img").mkdir()
        (self.src / "img" / "a.png").write_bytes(b"x")
        self.assertEqual(sorted(r for r, _ in artifacts.scan_folder(self.src)), ["app.js", "img/a.png", "index.html"])

    def test_the_folder_is_checked(self):
        cases = {
            "no index": lambda: (self.src / "index.html").unlink(),
            "php": lambda: (self.src / "x.php").write_text("<?php"),
            "no extension": lambda: (self.src / "run").write_text("x"),
            "hidden": lambda: (self.src / ".env").write_text("x"),
            "space": lambda: (self.src / "a b.js").write_text("x"),
            "link": lambda: (self.src / "l.js").symlink_to("/etc/passwd"),
            "big": lambda: (self.src / "big.json").write_bytes(b"0" * (artifacts.MAX_FILE + 1)),
        }
        for name, spoil in cases.items():
            with self.subTest(name):
                spoil()
                with self.assertRaises(ArtifactError):
                    artifacts.scan_folder(self.src)
                for p in self.src.iterdir():
                    if p.name not in ("index.html", "app.js") or name == "no index":
                        p.unlink()
                (self.src / "index.html").write_text("<h1>hola</h1>")

    def test_too_many_files_and_too_deep(self):
        for i in range(artifacts.MAX_FILES + 1):
            (self.src / f"f{i}.txt").write_text("x")
        with self.assertRaises(ArtifactError):
            artifacts.scan_folder(self.src)
        deep = self.base / "deep"
        d = deep
        for i in range(artifacts.MAX_DEPTH + 1):
            d = d / f"d{i}"
        d.mkdir(parents=True)
        (deep / "index.html").write_text("x")
        with self.assertRaises(ArtifactError):
            artifacts.scan_folder(deep)

    def test_a_folder_that_is_a_link_is_refused(self):
        (self.base / "l").symlink_to(self.src)
        with self.assertRaises(ArtifactError):
            artifacts.scan_folder(self.base / "l")

    # -- records
    def test_slugs_and_titles(self):
        for bad in ("", "A", "a b", "../x", "-a", "x" * 41, "p", "api", None, 3):
            with self.assertRaises(ArtifactError, msg=str(bad)):
                self.store.create(bad, "T")
        for bad in ("", "  ", "x" * 81, None):
            with self.assertRaises(ArtifactError):
                self.store.create("ok", bad)
        self.new()
        with self.assertRaises(ArtifactError) as e:
            self.new()
        self.assertEqual(e.exception.status, 409)

    def test_visibility_and_tokens(self):
        self.assertEqual(self.new("a")["token"], "")
        link = self.new("b", visibility="enlace")
        self.assertGreaterEqual(len(link["token"]), 30)
        with self.assertRaises(ArtifactError):
            self.new("c", visibility="todos")
        again = self.store.new_token("b")
        self.assertNotEqual(again["token"], link["token"])
        with self.assertRaises(ArtifactError):
            self.store.new_token("a")  # only link artifacts have one
        self.assertEqual(self.store.set("b", visibility="publico")["token"], "")  # the old link stops working
        self.assertNotEqual(self.store.set("b", visibility="enlace")["token"], link["token"])  # and never comes back

    def test_versions_are_stored_and_published(self):
        self.new()
        self.assertEqual(self.store.get("informe")["published"], 0)
        n = self.store.add_version("informe", self.src)
        self.assertEqual(n, 1)
        self.assertEqual(self.store.get("informe")["published"], 0)  # stored is not published
        self.store.publish("informe", 1)
        self.assertEqual(self.store.read("informe", "index.html"), b"<h1>hola</h1>")
        (self.src / "index.html").write_text("<h1>dos</h1>")
        self.assertEqual(self.store.add_version("informe", self.src, publish=True), 2)
        self.assertEqual(self.store.read("informe", "index.html"), b"<h1>dos</h1>")
        self.assertEqual(self.store.read("informe", "index.html", n=1), b"<h1>hola</h1>")
        self.store.publish("informe", 1)  # restoring an old one
        self.assertEqual(self.store.read("informe", "index.html"), b"<h1>hola</h1>")
        self.assertEqual([f for f, _ in self.store.files("informe")], ["app.js", "index.html"])
        self.store.unpublish("informe")
        self.assertEqual(self.store.get("informe")["published"], 0)
        with self.assertRaises(ArtifactError):
            self.store.publish("informe", 9)

    def test_a_bad_folder_stores_nothing(self):
        self.new()
        (self.src / "x.exe").write_text("x")
        with self.assertRaises(ArtifactError):
            self.store.add_version("informe", self.src)
        self.assertEqual(self.store.get("informe")["versions"], [])
        self.assertFalse((self.store.dir / "informe").exists() and any((self.store.dir / "informe").iterdir()))

    def test_only_the_newest_versions_and_the_published_one_are_kept(self):
        self.new()
        self.store.add_version("informe", self.src, publish=True)  # v1, published
        for _ in range(artifacts.KEEP_VERSIONS + 2):
            self.store.add_version("informe", self.src)
        kept = [v["n"] for v in self.store.get("informe")["versions"]]
        self.assertIn(1, kept)
        self.assertEqual(len(kept), artifacts.KEEP_VERSIONS + 1)
        self.assertTrue((self.store.dir / "informe" / "v1").is_dir())
        self.assertFalse((self.store.dir / "informe" / "v2").exists())

    def test_nothing_reads_outside_a_version(self):
        self.new()
        self.store.add_version("informe", self.src, publish=True)
        (self.root / "_local" / "secreto.txt").write_text("S")
        for rel in ("../../../secreto.txt", "/etc/passwd", "../v1/../../../artifacts.json", "nope.html"):
            with self.assertRaises(ArtifactError, msg=rel):
                self.store.read("informe", rel)

    def test_auto_republish_only_for_what_is_already_published_and_marked(self):
        self.new()
        with self.assertRaises(ArtifactError):
            self.store.republish("informe", self.src)  # not marked, nothing published
        self.store.add_version("informe", self.src, publish=True)
        with self.assertRaises(ArtifactError):
            self.store.republish("informe", self.src)  # published, not marked
        self.store.set("informe", auto=True)
        (self.src / "index.html").write_text("<h1>nuevo</h1>")
        n = self.store.republish("informe", self.src)
        self.assertEqual(self.store.get("informe")["published"], n)
        self.assertEqual(self.store.read("informe", "index.html"), b"<h1>nuevo</h1>")
        self.assertEqual(self.store.get("informe")["visibility"], "login")  # republishing never changes who can see it
        with self.assertRaises(ArtifactError):
            self.store.republish("nunca-creado", self.src)  # and never creates one
        self.store.unpublish("informe")
        with self.assertRaises(ArtifactError):
            self.store.republish("informe", self.src)  # an unpublished one stays unpublished

    def test_removing_deletes_the_copies(self):
        self.new()
        self.store.add_version("informe", self.src, publish=True)
        self.store.remove("informe")
        self.assertEqual(self.store.list(), [])
        self.assertFalse((self.store.dir / "informe").exists())
        with self.assertRaises(ArtifactError):
            self.store.get("informe")

    def test_the_list_file_is_private_and_survives_garbage(self):
        self.new()
        self.assertEqual(oct(self.store.path.stat().st_mode & 0o777), "0o600")
        self.store.path.write_text("not json")
        self.assertEqual(self.store.list(), [])
        self.store.path.write_text(json.dumps([1]))
        self.assertEqual(self.store.list(), [])


if __name__ == "__main__":
    unittest.main()
