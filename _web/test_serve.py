#!/usr/bin/env python3
"""Tests for serving published artifacts at /artifacts: the three visibilities, the isolation headers and path safety.
Run: python3 -I -m unittest discover -s _web -p 'test_*.py'"""
import http.client
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import artifacts as art  # noqa: E402
import auth  # noqa: E402
import server  # noqa: E402

FAST = {"n": 2**10}
PW = "correct horse battery"


class Serve(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        base = Path(cls.tmp.name).resolve()
        (base / "ws" / "_local").mkdir(parents=True)
        cls.store = art.Artifacts(base / "ws")
        src = base / "src"
        (src / "sub").mkdir(parents=True)
        (src / "index.html").write_text("<h1>hola</h1><script src='app.js'></script>")
        (src / "app.js").write_text("1")
        (src / "doc.pdf").write_bytes(b"%PDF-1.4")
        (src / "sub" / "index.html").write_text("sub")
        cls.tokens = {}
        for slug, vis in (("abierto", "publico"), ("cerrado", "login"), ("secreto", "enlace")):
            cls.store.create(slug, slug, vis)
            cls.store.add_version(slug, src, publish=True)
        cls.store.create("borrador", "b", "publico")
        cls.store.add_version("borrador", src)  # never published
        cls.srv = server.make_server("127.0.0.1", 0, str(base / "portal"), scrypt_params=FAST)
        cls.port = cls.srv.server_address[1]
        cls.srv.cfg["published"].sync(cls.store)
        cls.link = next(r["token"] for r in cls.store.state() if r["slug"] == "secreto")
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        secret, _ = cls.srv.cfg["portal"].users.create("ana", PW, FAST)
        r = cls.srv.cfg["portal"].login("ana", PW, auth.totp_code(secret, int(time.time() // 30)), "127.0.0.1")
        cls.cookie = f"{server.COOKIE}={r[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.tmp.cleanup()

    def get(self, path, cookie=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port)
        c.request("GET", path, headers={"Host": f"127.0.0.1:{self.port}", **({"Cookie": cookie} if cookie else {})})
        r = c.getresponse()
        body = r.read()
        return r.status, {k.lower(): v for k, v in r.getheaders()}, body

    def test_public_needs_no_session_and_is_sandboxed(self):
        st, h, body = self.get("/artifacts/abierto/")
        self.assertEqual((st, body[:8]), (200, b"<h1>hola"))
        csp = h["content-security-policy"]
        self.assertIn("sandbox allow-scripts", csp)
        self.assertNotIn("allow-same-origin", csp)
        self.assertEqual(h["content-type"], "text/html; charset=utf-8")
        self.assertEqual(h["x-content-type-options"], "nosniff")
        self.assertEqual(h["referrer-policy"], "no-referrer")
        self.assertEqual(len([k for k in h if k == "content-security-policy"]), 1)
        self.assertEqual(self.get("/artifacts/abierto/app.js")[0], 200)
        self.assertEqual(self.get("/artifacts/abierto/sub/")[2], b"sub")

    def test_no_slash_redirects_so_relative_files_resolve(self):
        st, h, _ = self.get("/artifacts/abierto")
        self.assertEqual((st, h["location"]), (302, "/artifacts/abierto/"))

    def test_login_artifact_sends_a_visitor_without_session_to_the_login(self):
        st, h, body = self.get("/artifacts/cerrado/")
        self.assertEqual((st, h["location"]), (302, "/?next=/artifacts/cerrado/"))
        self.assertNotIn(b"hola", body)

    def test_login_artifact_with_session_goes_to_a_signed_address_that_loads_its_files_without_cookie(self):
        st, h, _ = self.get("/artifacts/cerrado/", self.cookie)
        self.assertEqual(st, 302)
        where = h["location"]
        self.assertRegex(where, r"^/artifacts/s/\d+\.[0-9a-f]{32}/cerrado/$")
        st, h, body = self.get(where)  # no cookie: this is what the sandboxed page's own requests look like
        self.assertEqual((st, body[:8]), (200, b"<h1>hola"))
        self.assertEqual(h["cache-control"], "no-store")
        self.assertEqual(self.get(where + "app.js")[0], 200)

    def test_a_signature_is_bound_to_its_artifact_and_expires(self):
        pub = self.srv.cfg["published"]
        sig = pub.sign("cerrado")
        self.assertEqual(self.get(f"/artifacts/s/{sig}/cerrado/")[0], 200)
        self.assertEqual(self.get(f"/artifacts/s/{sig}/abierto/")[0], 404)  # another artifact
        self.assertEqual(self.get(f"/artifacts/s/{sig}x/cerrado/")[0], 404)
        self.assertEqual(self.get("/artifacts/s/1.abc/cerrado/")[0], 404)
        old = pub.sign("cerrado", now=time.time() - 7200)
        self.assertEqual(self.get(f"/artifacts/s/{old}/cerrado/")[0], 404)

    def test_a_signature_does_not_open_artifacts_that_are_not_login_ones(self):
        sig = self.srv.cfg["published"].sign("secreto")
        self.assertEqual(self.get(f"/artifacts/s/{sig}/secreto/")[0], 404)

    def test_private_link_works_by_token_and_never_by_name(self):
        self.assertEqual(self.get("/artifacts/secreto/")[0], 404)
        self.assertEqual(self.get("/artifacts/secreto/", self.cookie)[0], 404)
        st, h, body = self.get(f"/artifacts/p/{self.link}/")
        self.assertEqual((st, body[:8]), (200, b"<h1>hola"))
        self.assertEqual(h["cache-control"], "no-store")
        self.assertEqual(self.get(f"/artifacts/p/{self.link}/app.js")[0], 200)
        self.assertEqual(self.get(f"/artifacts/p/{self.link}")[0], 302)
        wrong = self.link[:-1] + ("a" if self.link[-1] != "a" else "b")  # always a different token
        self.assertEqual(self.get(f"/artifacts/p/{wrong}/")[0], 404)
        self.assertEqual(self.get("/artifacts/p/corto/")[0], 404)

    def test_a_token_does_not_open_public_or_login_artifacts(self):
        self.assertEqual(self.get("/artifacts/p/abierto/")[0], 404)

    def test_unpublished_and_unknown_are_the_same_404(self):
        a, b = self.get("/artifacts/borrador/"), self.get("/artifacts/no-existe/")
        self.assertEqual((a[0], a[2]), (b[0], b[2]))
        self.assertEqual(a[0], 404)

    def test_paths_cannot_leave_the_site(self):
        for p in ("/artifacts/abierto/../cerrado/index.html", "/artifacts/abierto/%2e%2e/meta.json", "/artifacts/abierto/..%2fmeta.json", "/artifacts/abierto/..%5cmeta.json",
                  "/artifacts/abierto//index.html", "/artifacts/abierto/.hidden", "/artifacts/abierto/%00", "/artifacts/../api/session", "/artifacts/abierto/site/index.html"):
            self.assertEqual(self.get(p)[0], 404, p)

    def test_pdf_is_not_sandboxed_because_the_viewer_cannot_run_in_one(self):
        st, h, _ = self.get("/artifacts/abierto/doc.pdf")
        self.assertEqual((st, h["content-type"]), (200, "application/pdf"))
        self.assertNotIn("sandbox", h["content-security-policy"])
        self.assertIn("default-src 'none'", h["content-security-policy"])

    def test_the_app_itself_keeps_its_strict_headers(self):
        _, h, _ = self.get("/")
        self.assertNotIn("sandbox", h["content-security-policy"])
        self.assertEqual(h["x-frame-options"], "DENY")

    def test_the_bare_address_opens_the_app_on_the_artifacts_tab(self):
        for p in ("/artifacts", "/artifacts/"):
            st, h, _ = self.get(p)
            self.assertEqual((st, h["location"]), (302, "/?open=art"))

    def test_only_get(self):
        c = http.client.HTTPConnection("127.0.0.1", self.port)
        c.request("POST", "/artifacts/abierto/", body=b"{}", headers={"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json"})
        self.assertEqual(c.getresponse().status, 405)

    def test_changes_reach_the_served_copy_after_the_next_sync(self):
        pub = self.srv.cfg["published"]
        self.store.set("abierto", visibility="login")
        pub.sync(self.store)
        self.assertEqual(self.get("/artifacts/abierto/")[0], 302)  # no longer public
        self.store.set("abierto", visibility="publico")
        pub.sync(self.store)
        self.assertEqual(self.get("/artifacts/abierto/")[0], 200)
        self.store.unpublish("abierto")
        pub.sync(self.store)
        self.assertEqual(self.get("/artifacts/abierto/")[0], 404)
        self.store.publish("abierto", 1)
        pub.sync(self.store)
        self.assertEqual(self.get("/artifacts/abierto/")[0], 200)


if __name__ == "__main__":
    unittest.main()
