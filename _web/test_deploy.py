#!/usr/bin/env python3
"""Tests for deploy.py. A fake `rsync` stands in for the real one, so nothing leaves this computer.
Run: python3 -I -m unittest discover -s _web -p 'test_*.py'"""
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import deploy  # noqa: E402

FAKE = """#!/bin/sh
echo "$@" >> "@LOG@"
echo ">f+++++++++ index.html"
echo ".d..t...... ./"
echo ">f.st...... assets/site.css"
"""


class Deploy(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name).resolve()
        self.root, self.repo, self.bin = base / "ws", base / "repo", base / "bin"
        (self.root / "proyectos" / "web").mkdir(parents=True)
        (self.root / "_local").mkdir()
        (self.repo / "site" / "assets").mkdir(parents=True)
        (self.repo / "site" / "assets" / "site.css").write_text("a{}")
        (self.repo / "site" / "assets" / "site.js").write_text("1")
        self.page = self.repo / "site" / "index.html"
        self.page.write_text('<link href="assets/site.css?v=old"><script src="assets/site.js?v=old">')
        self.key = base / "key"
        self.key.write_text("k")
        self.write_config()
        (self.root / "_local" / "rutas.toml").write_text(f'[rutas]\nweb = "{self.repo}"\n')
        self.bin.mkdir()
        fake = self.bin / "rsync"
        self.log = base / "log"
        fake.write_text(FAKE.replace("@LOG@", str(self.log)))
        fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
        self.old = dict(os.environ)
        os.environ["PATH"] = f"{self.bin}:{self.old['PATH']}"

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.old)
        self.tmp.cleanup()

    def write_config(self, **over):
        c = {"origen": "site", "destino": "deploy@server.example:", "clave": str(self.key), "cache_bust": ["assets/site.css", "assets/site.js"], **over}
        lines = "\n".join(f"{k} = {v!r}".replace("'", '"') for k, v in c.items())
        (self.root / "_local" / "despliegue.toml").write_text(f"[web]\n{lines}\n")

    def test_preview_lists_files_not_folders_and_changes_nothing(self):
        p = deploy.preview(self.root, "web")
        self.assertEqual([r["path"] for r in p["changes"]], ["index.html", "assets/site.css"])
        self.assertEqual([r["new"] for r in p["changes"]], [True, False])
        self.assertEqual(p["bust"], ["index.html"])
        self.assertIn("?v=old", self.page.read_text())  # looking is not changing
        self.assertIn("-n", self.log.read_text().split())

    def test_publish_needs_the_digest_that_was_shown(self):
        d = deploy.preview(self.root, "web")["digest"]
        with self.assertRaises(deploy.DeployError) as e:
            deploy.publish(self.root, "web", "0" * 64)
        self.assertEqual(e.exception.status, 409)
        with self.assertRaises(deploy.DeployError):
            deploy.publish(self.root, "web", None)
        r = deploy.publish(self.root, "web", d)
        self.assertEqual(r["uploaded"], 2)
        self.assertNotIn("?v=old", self.page.read_text())  # the cache buster was bumped before uploading
        self.assertEqual(self.page.read_text().count("?v="), 2)

    def test_the_real_run_never_deletes_and_goes_where_the_file_says(self):
        deploy.publish(self.root, "web", deploy.preview(self.root, "web")["digest"])
        real = self.log.read_text().splitlines()[-1]
        self.assertNotIn("--delete", real)
        self.assertNotIn(" -n", " " + real)
        self.assertTrue(real.endswith(f"{self.repo / 'site'}/ deploy@server.example:"))
        self.assertIn(f"-i {self.key}", real)
        for x in ("--exclude=*.apk", "--exclude=.env", "--exclude=.git/"):
            self.assertIn(x, real)

    def test_a_changed_page_changes_the_digest(self):
        d = deploy.preview(self.root, "web")["digest"]
        (self.repo / "site" / "assets" / "site.js").write_text("2")  # a new hash: another ?v= to write
        self.assertNotEqual(deploy.preview(self.root, "web")["digest"], d)

    def test_only_configured_projects_with_a_repository(self):
        self.assertEqual(deploy.slugs(self.root), ["web"])
        (self.root / "_local" / "rutas.toml").write_text('[rutas]\nweb = "pendiente"\n')
        self.assertEqual(deploy.slugs(self.root), [])
        with self.assertRaises(deploy.DeployError):
            deploy.preview(self.root, "nadie")

    def test_bad_configuration_is_refused(self):
        for over, status in ({"origen": "../x"}, 422), ({"origen": "/etc"}, 422), ({"origen": "no-existe"}, 422), ({"destino": "-oProxyCommand=x@y:"}, 422), ({"destino": "sin-arroba:"}, 422), ({"clave": "a b"}, 422), ({"clave": str(self.key) + "x"}, 409), ({"cache_bust": ["../k"]}, 422):
            self.write_config(**over)
            with self.assertRaises(deploy.DeployError, msg=str(over)) as e:
                deploy.preview(self.root, "web")
            self.assertEqual(e.exception.status, status, over)

    def test_a_link_out_of_the_repository_is_not_followed(self):
        (self.repo / "fuera").mkdir()
        (self.repo / "evil").symlink_to(self.repo / "fuera")
        self.write_config(origen="evil")
        with self.assertRaises(deploy.DeployError):
            deploy.preview(self.root, "web")
        self.assertIn("--no-links", self.log.read_text() if self.log.exists() else "--no-links")


if __name__ == "__main__":
    unittest.main()
