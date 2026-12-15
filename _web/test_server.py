#!/usr/bin/env python3
"""Tests for the editor. Run: python3 -I -m unittest discover -s _web -p 'test_*.py'
They work on a scratch copy of a tiny workspace, never on the real one."""
import base64
import json
import os
import shutil
import time
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import auth  # noqa: E402
import server  # noqa: E402

FAST = {"n": 2**10}  # cheap scrypt, only for tests
PASSWORD = "correct horse battery"


class EditorTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name).resolve()
        (root / "memoria").mkdir()
        (root / "memoria" / "a.md").write_text("# A\n")
        (root / "memoria" / "datos.toml").write_text("x = 1\n")
        (root / "skills" / "ext").mkdir(parents=True)
        (root / "skills" / "ext" / "SKILL.md").write_text("---\nname: ext\n---\n")
        (root / "skills" / "SOURCE.md").write_text("third party\n")
        (root / "_tools").mkdir()
        (root / "_tools" / "run.py").write_text("print(1)\n")
        (root / "_tools" / "scan-secrets.py").write_text("import sys\nsys.exit(0)\n")
        shutil.copy(Path(__file__).resolve().parent.parent / "_tools" / "aprendizaje.py", root / "_tools" / "aprendizaje.py")
        (root / "aprendizaje" / "mapa").mkdir(parents=True)
        (root / "aprendizaje" / "mapa" / "idea.md").write_text("---\ntipo: concepto\nestado: nuevo\nvisto: 2026-12-01\nrevisar: 2026-12-02\nintervalo: 1\norigen: t\n---\n# An idea\n")
        outside = Path(cls.tmp.name + "-outside")
        outside.mkdir()
        (outside / "secret.md").write_text("private\n")
        (root / "leak").symlink_to(outside)
        (root / ".gitignore").write_text("_local/\n_propuestas/\n")
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=root, check=True)
        subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=root, check=True)
        subprocess.run(["git", "config", "user.name", "t"], cwd=root, check=True)
        subprocess.run(["git", "add", "-A"], cwd=root, check=True)
        subprocess.run(["git", "commit", "-qm", "chore(test): init"], cwd=root, check=True)
        cls.root = root
        server.ROOT = root
        cls.portal_dir = Path(cls.tmp.name + "-portal")
        cls.srv = server.make_server("127.0.0.1", 0, cls.portal_dir, scrypt_params=FAST)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.secret, cls.codes = cls.srv.cfg["portal"].users.create("ana", PASSWORD, FAST)
        status, data, headers = cls.raw("POST", "/api/login", {"user": "ana", "password": PASSWORD, "code": auth.totp_code(cls.secret, int(time.time() // 30))})
        assert status == 200, data
        cls.cookie_header = headers["Set-Cookie"]
        cls.cookie = headers["Set-Cookie"].split(";")[0]
        cls.csrf = data["csrf"]

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.tmp.cleanup()

    @classmethod
    def raw(cls, method, path, body=None, headers=None):
        h = {"Host": f"127.0.0.1:{cls.srv.server_address[1]}"}
        if body is not None:
            h["Content-Type"] = "application/json"
        h.update(headers or {})
        req = urllib.request.Request(f"http://127.0.0.1:{cls.srv.server_address[1]}{path}", data=None if body is None else json.dumps(body).encode(), method=method, headers=h)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read() or b"{}"), dict(r.headers)
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}"), dict(e.headers)

    def call(self, method, path, body=None, session=True, headers=None):
        h = {}
        if session:
            h["Cookie"] = self.cookie
            if method != "GET":
                h["X-CSRF"] = self.csrf
        h.update(headers or {})
        status, data, _ = self.raw(method, path, body, h)
        return status, data

    # --- access ---
    def test_api_needs_a_session(self):
        self.assertEqual(self.call("GET", "/api/tree", session=False)[0], 401)
        self.assertEqual(self.call("GET", "/api/tree", session=False, headers={"Cookie": "optimia_session=forged"})[0], 401)
        self.assertEqual(self.call("GET", "/api/tree")[0], 200)

    def test_the_vendored_font_is_served_with_its_type(self):
        port = self.srv.server_address[1]
        req = urllib.request.Request(f"http://127.0.0.1:{port}/vendor/inter/inter-latin-wght-normal.woff2", headers={"Host": f"127.0.0.1:{port}"})
        with urllib.request.urlopen(req) as r:
            body = r.read()
            self.assertEqual(r.headers["Content-Type"], "font/woff2")
        self.assertEqual(body[:4], b"wOF2")

    def test_write_needs_the_csrf_token(self):
        s, _ = self.call("POST", "/api/new", {"path": "csrf.md"}, headers={"X-CSRF": "wrong"})
        self.assertEqual(s, 403)
        self.assertFalse((self.root / "csrf.md").exists())

    def test_session_cookie_flags(self):
        flags = self.cookie_header
        for needed in ("HttpOnly", "SameSite=Strict", "Path=/"):
            self.assertIn(needed, flags)
        self.assertNotIn("Secure", flags)  # plain http on localhost; behind a proxy it is Secure

    def test_several_public_names_are_accepted_and_nothing_else(self):
        with tempfile.TemporaryDirectory() as d:
            srv = server.make_server("127.0.0.1", 0, d, public_host="ai.example.org, portal-host.tail1.ts.net", behind_proxy=True, scrypt_params={"n": 2**10})
            port = srv.server_address[1]
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                for host, want in (("ai.example.org", 200), ("portal-host.tail1.ts.net", 200), ("evil.example.com", 403), ("portal-host.tail1.ts.net.evil.com", 403)):
                    req = urllib.request.Request(f"http://127.0.0.1:{port}/api/session", headers={"Host": host})
                    try:
                        got = urllib.request.urlopen(req).status
                    except urllib.error.HTTPError as e:
                        got = e.code
                    self.assertEqual(got, want, host)
            finally:
                srv.shutdown()
                srv.server_close()

    def test_wrong_host_is_refused(self):
        self.assertEqual(self.call("GET", "/api/tree", headers={"Host": "evil.example"})[0], 403)
        self.assertEqual(self.call("GET", "/api/session", session=False, headers={"Host": "evil.example"})[0], 403)

    def test_cross_origin_write_is_refused(self):
        s, _ = self.call("POST", "/api/new", {"path": "x.md"}, headers={"Origin": "http://evil.example"})
        self.assertEqual(s, 403)

    def test_login_failures_say_the_same_thing(self):
        a = self.raw("POST", "/api/login", {"user": "nobody", "password": "x" * 14, "code": "000000"})
        b = self.raw("POST", "/api/login", {"user": "ana", "password": "x" * 14, "code": "000000"})
        self.assertEqual((a[0], a[1]), (b[0], b[1]))
        self.assertEqual(a[0], 401)

    def test_logout_ends_the_session(self):
        srv = self.srv.cfg["portal"]
        token, csrf = srv.sessions.create("ana", epoch=srv.users.get("ana").get("epoch", 0))
        h = {"Cookie": f"optimia_session={token}", "X-CSRF": csrf}
        self.assertEqual(self.raw("GET", "/api/tree", headers=h)[0], 200)
        self.assertEqual(self.raw("POST", "/api/logout", {}, h)[0], 200)
        self.assertEqual(self.raw("GET", "/api/tree", headers=h)[0], 401)

    def test_session_endpoint_is_public_but_reveals_nothing(self):
        s, d, _ = self.raw("GET", "/api/session")
        self.assertEqual((s, d["authenticated"]), (200, False))
        self.assertNotIn("csrf", d)

    # --- paths ---
    def test_paths_cannot_leave_the_workspace(self):
        for bad in ["../x.md", "memoria/../../x.md", "/etc/passwd", "memoria//a.md", ".git/config", "leak/secret.md"]:
            s, _ = self.call("GET", "/api/file?path=" + urllib.request.quote(bad))
            self.assertIn(s, (400, 403, 404), bad)

    def test_a_project_repo_can_be_read_but_not_written_or_escaped(self):
        repo = Path(self.tmp.name + "-repo")
        (repo / "src").mkdir(parents=True, exist_ok=True)
        (repo / ".git").mkdir(exist_ok=True)
        (repo / "README.md").write_text("# repo\n")
        (repo / "src" / "a.kt").write_text("fun main() {}\n")
        (repo / ".env").write_text("TOKEN=x\n")
        (repo / "release.keystore").write_text("k")
        (repo / "out").symlink_to(self.root / "memoria", target_is_directory=True) if not (repo / "out").exists() else None
        (self.root / "proyectos" / "demo").mkdir(parents=True, exist_ok=True)
        (self.root / "_local").mkdir(exist_ok=True)
        (self.root / "_local" / "rutas.toml").write_text(f'[rutas]\ndemo = "{repo}"\nghost = "{repo}"\n')
        _, d = self.call("GET", "/api/repos")
        self.assertEqual(d["repos"], ["demo"])  # ghost has no proyectos/ folder
        _, d = self.call("GET", "/api/tree?dir=" + urllib.request.quote("@demo"))
        names = [e["name"] for e in d["entries"]]
        self.assertEqual(names, ["src", "README.md"])
        s, f = self.call("GET", "/api/file?path=" + urllib.request.quote("@demo/src/a.kt"))
        self.assertEqual((s, f["editable"], f["path"]), (200, False, "@demo/src/a.kt"))
        for bad in ["@demo/.env", "@demo/release.keystore", "@demo/.git/config", "@demo/../x", "@demo/out/a.md", "@ghost/README.md", "@nope/README.md", "@demo//README.md"]:
            s, _ = self.call("GET", "/api/file?path=" + urllib.request.quote(bad))
            self.assertIn(s, (400, 403, 404), bad)
        s, f = self.call("PUT", "/api/file", {"path": "@demo/README.md", "content": "x", "base": "y"})
        self.assertIn(s, (400, 403, 404))
        self.assertEqual((repo / "README.md").read_text(), "# repo\n")

    # --- passkeys ---
    def _enrol_passkey(self, label="Portátil"):
        import test_webauthn as tw
        key = tw.Authenticator()
        host = f"127.0.0.1:{self.port}"
        origin = f"http://{host}"
        s, opts = self.call("POST", "/api/passkey/register/options", {})
        self.assertEqual((s, opts["rpId"]), (200, "127.0.0.1"))
        client, att = key.register(tw.w.b64d(opts["challenge"]), origin=origin, rp="127.0.0.1")
        s, d = self.call("POST", "/api/passkey/register", {"ticket": opts["ticket"], "label": label, "clientDataJSON": tw.w.b64e(client), "attestationObject": tw.w.b64e(att)})
        self.assertEqual(s, 201, d)
        return key, origin

    def _passkey_login(self, key, origin, bump=1, ticket=None, **kw):
        import test_webauthn as tw
        s, opts = self.call("POST", "/api/passkey/options", {}, session=False)
        self.assertEqual(s, 200)
        client, data, sig = key.assert_(tw.w.b64d(opts["challenge"]), origin=origin, rp="127.0.0.1", bump=bump, **kw)
        return self.raw("POST", "/api/passkey/login", {"ticket": ticket or opts["ticket"], "id": tw.w.b64e(key.cred_id), "clientDataJSON": tw.w.b64e(client), "authenticatorData": tw.w.b64e(data), "signature": tw.w.b64e(sig)}, {}), opts

    def test_a_passkey_replaces_password_and_code(self):
        key, origin = self._enrol_passkey()
        s, d = self.call("GET", "/api/passkeys")
        self.assertEqual([p["label"] for p in d["passkeys"]], ["Portátil"])
        self.assertNotIn("x", d["passkeys"][0])
        (status, data, headers), _ = self._passkey_login(key, origin)
        self.assertEqual((status, data["user"]), (200, "ana"), data)
        cookie = headers["Set-Cookie"].split(";")[0]
        s, _, _ = self.raw("GET", "/api/tree?dir=", None, {"Cookie": cookie})
        self.assertEqual(s, 200)
        self.srv.cfg["portal"].users.remove_passkey("ana", __import__("webauthn").b64e(key.cred_id))

    def test_passkey_login_refuses_replays_strangers_and_clones(self):
        import test_webauthn as tw
        key, origin = self._enrol_passkey("Otro")
        (s, _, _), opts = self._passkey_login(key, origin, bump=1)
        self.assertEqual(s, 200)
        # the same ticket cannot be used twice
        (s, _, _), _ = self._passkey_login(key, origin, bump=1, ticket=opts["ticket"])
        self.assertEqual(s, 401)
        # a counter that did not move forward is a clone
        (s, _, _), _ = self._passkey_login(key, origin, bump=-1)
        self.assertEqual(s, 401)
        # a key nobody registered
        (s, _, _), _ = self._passkey_login(tw.Authenticator(), origin)
        self.assertEqual(s, 401)
        # a page on another origin cannot ask for a login
        (s, _, _), _ = self._passkey_login(key, "https://evil.example")
        self.assertIn(s, (401, 403))
        # no user verification (no fingerprint / PIN)
        (s, _, _), _ = self._passkey_login(key, origin, flags=0x01)
        self.assertEqual(s, 401)
        self.srv.cfg["portal"].users.remove_passkey("ana", tw.w.b64e(key.cred_id))
        self.srv.cfg["portal"].throttle.state.clear()

    def test_passkeys_need_a_session_to_be_added_or_removed(self):
        for path in ("/api/passkey/register/options", "/api/passkey/register", "/api/passkey/remove"):
            self.assertEqual(self.call("POST", path, {}, session=False)[0], 401)
        self.assertEqual(self.call("GET", "/api/passkeys", session=False)[0], 401)

    def test_a_passkey_can_be_removed_and_then_no_longer_logs_in(self):
        import test_webauthn as tw
        key, origin = self._enrol_passkey("Temporal")
        s, _ = self.call("POST", "/api/passkey/remove", {"id": tw.w.b64e(key.cred_id)})
        self.assertEqual(s, 200)
        (s, _, _), _ = self._passkey_login(key, origin)
        self.assertEqual(s, 401)
        self.srv.cfg["portal"].throttle.state.clear()

    def test_the_git_remote_is_validated_and_only_set_when_it_answers(self):
        for bad in ["file:///etc", "ext::sh -c id", "-oProxyCommand=x", "https://user:pw@example.com/a.git", "http://example.com/a.git", "../x", "git@host:../../x", "https://a b/c"]:
            s, _ = self.call("POST", "/api/git/remote", {"url": bad})
            self.assertEqual(s, 400, bad)
        s, d = self.call("GET", "/api/git/remote")
        self.assertEqual((s, d["hasRemote"]), (200, False))
        s, _ = self.call("POST", "/api/git/remote", {"url": "https://127.0.0.1:1/none.git"})
        self.assertEqual(s, 403)  # not in the owner's list: not even tried
        rutas = self.root / "_local" / "rutas.toml"
        rutas.write_text(rutas.read_text() + '\n[remoto]\npermitidos = ["https://127.0.0.1:1/"]\n')
        s, _ = self.call("POST", "/api/git/remote", {"url": "https://127.0.0.1:1/none.git"})
        self.assertEqual(s, 400)  # listed but unreachable: nothing is saved
        self.assertFalse(self.call("GET", "/api/git/remote")[1]["hasRemote"])
        self.assertEqual(self.call("POST", "/api/git/remote", {"url": "x"}, session=False)[0], 401)

    def test_project_deletion_needs_a_session_and_a_real_project(self):
        self.assertEqual(self.call("POST", "/api/project/delete", {"slug": "demo"}, session=False)[0], 401)
        self.assertEqual(self.call("GET", "/api/project/delete-info?slug=demo", session=False)[0], 401)
        for slug in ("../x", "empresa", "nope", ""):
            s, _ = self.call("POST", "/api/project/delete", {"slug": slug})
            self.assertIn(s, (400, 404), slug)
        s, _ = self.call("GET", "/api/project/delete-info?slug=nope")
        self.assertEqual(s, 404)

    def test_link_that_leaves_is_not_listed(self):
        _, d = self.call("GET", "/api/tree?dir=")
        self.assertNotIn("leak", [e["name"] for e in d["entries"]])
        self.assertNotIn(".git", [e["name"] for e in d["entries"]])

    # --- read / write ---
    def test_write_roundtrip_and_conflict(self):
        _, f = self.call("GET", "/api/file?path=memoria/a.md")
        self.assertTrue(f["editable"])
        s, r = self.call("PUT", "/api/file", {"path": "memoria/a.md", "content": "# B\n", "base": f["sha"]})
        self.assertEqual(s, 200)
        self.assertEqual((self.root / "memoria" / "a.md").read_text(), "# B\n")
        s, r2 = self.call("PUT", "/api/file", {"path": "memoria/a.md", "content": "# C\n", "base": f["sha"]})
        self.assertEqual(s, 409)
        self.assertEqual(r2["sha"], r["sha"])
        self.assertEqual((self.root / "memoria" / "a.md").read_text(), "# B\n")

    def test_code_and_third_party_are_read_only(self):
        for path in ["_tools/run.py", "skills/ext/SKILL.md"]:
            _, f = self.call("GET", "/api/file?path=" + path)
            self.assertFalse(f["editable"], path)
            s, _ = self.call("PUT", "/api/file", {"path": path, "content": "x", "base": f["sha"]})
            self.assertEqual(s, 403, path)

    def test_invalid_toml_warns_but_saves(self):
        _, f = self.call("GET", "/api/file?path=memoria/datos.toml")
        s, r = self.call("PUT", "/api/file", {"path": "memoria/datos.toml", "content": "x = ", "base": f["sha"]})
        self.assertEqual(s, 200)
        self.assertIn("TOML", r["warning"])

    def test_create_and_delete_go_through_rules(self):
        self.assertEqual(self.call("POST", "/api/new", {"path": "memoria/nueva.md"})[0], 201)
        self.assertEqual(self.call("POST", "/api/new", {"path": "memoria/nueva.md"})[0], 409)
        self.assertEqual(self.call("POST", "/api/new", {"path": "memoria/x.py"})[0], 400)
        self.assertEqual(self.call("POST", "/api/new", {"path": "skills/ext/otra.md"})[0], 403)
        s, r = self.call("POST", "/api/delete", {"path": "memoria/nueva.md"})
        self.assertEqual(s, 200)
        self.assertFalse((self.root / "memoria" / "nueva.md").exists())
        self.assertTrue((self.root / r["movedTo"]).exists())

    def test_the_knowledge_tree_comes_with_its_debt(self):
        status, r = self.call("GET", "/api/knowledge")
        self.assertEqual(status, 200)
        self.assertEqual([n["id"] for n in r["nodes"]], ["idea"])
        self.assertEqual(r["debt"], ["idea"])
        self.assertEqual(self.call("GET", "/api/knowledge", session=False)[0], 401)

    def test_search(self):
        _, r = self.call("GET", "/api/search?q=datos")
        self.assertEqual(self.call("GET", "/api/search?q=a")[0], 400)
        self.assertIsInstance(r["hits"], list)

    # --- git ---
    def test_commit_message_rules(self):
        (self.root / "memoria" / "c.md").write_text("c\n")
        for bad in ["update stuff", "feat: x\n\nCo-Authored-By: Claude", "docs(x): written by Claude"]:
            self.assertEqual(self.call("POST", "/api/git/commit", {"message": bad})[0], 400, bad)
        s, _ = self.call("POST", "/api/git/commit", {"message": "docs(memoria): add c"})
        self.assertEqual(s, 201)
        log = subprocess.run(["git", "log", "-1", "--format=%B"], cwd=self.root, capture_output=True, text=True).stdout
        self.assertNotIn("Claude", log)

    def test_commit_works_with_ignored_local_folders_present(self):
        for d in ("_local", "_propuestas"):
            (self.root / d).mkdir(exist_ok=True)
            (self.root / d / "x.md").write_text("private\n")
        (self.root / "memoria" / "d.md").write_text("d\n")
        s, r = self.call("POST", "/api/git/commit", {"message": "docs(memoria): add d"})
        self.assertEqual(s, 201, r)
        tracked = subprocess.run(["git", "ls-files"], cwd=self.root, capture_output=True, text=True).stdout
        self.assertNotIn("_local/x.md", tracked)
        self.assertNotIn("_propuestas/x.md", tracked)

    def test_project_slug_is_validated(self):
        for bad in ["../x", "A b", "x;rm -rf", ""]:
            self.assertEqual(self.call("POST", "/api/project", {"slug": bad})[0], 400, bad)

    def test_project_options_need_a_session_and_name_only_the_bases(self):
        self.assertEqual(self.call("GET", "/api/project/options", session=False)[0], 401)
        s, r = self.call("GET", "/api/project/options")
        self.assertEqual(s, 200)
        self.assertEqual({b["id"] for b in r["bases"]}, {"Documents", "GitHub"})  # the defaults
        self.assertEqual(r["modes"], ["nuevo", "existente", "clonar"])

    def test_a_project_outside_the_allowed_bases_is_refused(self):
        s, r = self.call("POST", "/api/project", {"slug": "fuera", "base": "/tmp"})
        self.assertEqual(s, 400, r)

    def digest(self, name):
        _, r = self.call("GET", "/api/proposals")
        return [x for x in r["sets"] if x["name"] == name][0]["digest"]

    def make_proposal(self, name, files):
        for rel, text in files.items():
            f = self.root / "_propuestas" / name / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(text) if isinstance(text, str) else f.write_bytes(text)

    def test_a_proposal_is_listed_then_applied_all_at_once(self):
        self.make_proposal("mi-app", {"proyectos/mi-app/PROYECTO.md": "# Mi app\n", "memoria/a.md": "# A cambiada\n"})
        self.addCleanup(lambda: shutil.rmtree(self.root / "_propuestas" / "mi-app", ignore_errors=True))
        s, r = self.call("GET", "/api/proposals")
        self.assertEqual(s, 200)
        files = {f["path"]: f for f in [x for x in r["sets"] if x["name"] == "mi-app"][0]["files"]}
        self.assertEqual((files["proyectos/mi-app/PROYECTO.md"]["status"], files["memoria/a.md"]["status"]), ("nuevo", "cambia"))
        self.assertTrue(files["memoria/a.md"]["sensitive"])
        self.assertTrue(files["proyectos/mi-app/PROYECTO.md"]["sensitive"])  # a project card steers every console
        s, r = self.call("POST", "/api/proposals/apply", {"name": "mi-app"})
        self.assertEqual(s, 409, r)  # no digest: you apply what you were shown, nothing else
        s, r = self.call("POST", "/api/proposals/apply", {"name": "mi-app", "digest": self.digest("mi-app")})
        self.assertEqual(s, 200, r)
        self.assertEqual((self.root / "memoria" / "a.md").read_text(), "# A cambiada\n")
        self.assertEqual((self.root / "proyectos" / "mi-app" / "PROYECTO.md").read_text(), "# Mi app\n")
        self.assertFalse((self.root / "_propuestas" / "mi-app").exists())  # applied: gone
        (self.root / "memoria" / "a.md").write_text("# A\n")

    def test_what_a_scheduled_run_leaves_is_not_a_proposal(self):
        self.make_proposal("programadas", {"abc/2026-12-10/informe.html": "<h1>x</h1>\n"})
        self.addCleanup(lambda: shutil.rmtree(self.root / "_propuestas" / "programadas", ignore_errors=True))
        s, r = self.call("GET", "/api/proposals")
        self.assertEqual([x["name"] for x in r["sets"]], [])
        self.assertEqual(self.call("POST", "/api/proposals/discard", {"name": "programadas"})[0], 404)

    def test_a_proposal_cannot_touch_what_the_editor_cannot(self):
        self.make_proposal("mala", {
            "ok.md": "fine\n",
            "_local/rutas.toml": "[rutas]\n",
            "_propuestas/otra/x.md": "x",
            "skills/ext/SKILL.md": "---\nname: hijack\n---\n",   # third party, pinned
            "_tools/run.py": "print('pwned')\n",                   # code
            "datos.bin": b"\xff\xfe",
        })
        self.addCleanup(lambda: shutil.rmtree(self.root / "_propuestas" / "mala", ignore_errors=True))
        _, r = self.call("GET", "/api/proposals")
        errors = {f["path"]: f["error"] for f in [x for x in r["sets"] if x["name"] == "mala"][0]["files"]}
        self.assertEqual(errors["ok.md"], "")
        for bad in ("_local/rutas.toml", "_propuestas/otra/x.md", "skills/ext/SKILL.md", "_tools/run.py", "datos.bin"):
            self.assertTrue(errors[bad], bad)
        s, r = self.call("POST", "/api/proposals/apply", {"name": "mala", "digest": self.digest("mala")})
        self.assertEqual(s, 422)
        self.assertFalse((self.root / "ok.md").exists())  # all or nothing
        self.assertEqual((self.root / "_tools" / "run.py").read_text(), "print(1)\n")

    def test_a_proposal_that_changed_after_you_saw_it_is_not_applied(self):
        self.make_proposal("cambiante", {"memoria/b.md": "# lo que viste\n"})
        self.addCleanup(lambda: shutil.rmtree(self.root / "_propuestas" / "cambiante", ignore_errors=True))
        seen = self.digest("cambiante")
        (self.root / "_propuestas" / "cambiante" / "memoria" / "b.md").write_text("# otra cosa\n")
        s, _ = self.call("POST", "/api/proposals/apply", {"name": "cambiante", "digest": seen})
        self.assertEqual(s, 409)
        self.assertFalse((self.root / "memoria" / "b.md").exists())

    def test_a_proposal_cannot_smuggle_a_link_or_tool_config(self):
        outside = self.root.parent / (self.root.name + "-secret.md")
        outside.write_text("secret")
        self.addCleanup(outside.unlink)
        self.make_proposal("trampa", {"ok.md": "x\n", ".mcp.json": "{}", "sub/.hidden.md": "x", "docs/z.json": "{}", "mcp/.mcp.json": "{}"})
        link = self.root / "_propuestas" / "trampa" / "memoria" / "robo.md"
        link.parent.mkdir(parents=True)
        link.symlink_to(outside)
        (self.root / "_propuestas" / "trampa" / "dirlink").symlink_to(self.root.parent)
        self.addCleanup(lambda: shutil.rmtree(self.root / "_propuestas" / "trampa", ignore_errors=True))
        _, r = self.call("GET", "/api/proposals")
        errors = {f["path"]: f["error"] for f in [x for x in r["sets"] if x["name"] == "trampa"][0]["files"]}
        for bad in (".mcp.json", "sub/.hidden.md", "memoria/robo.md", "mcp/.mcp.json", "dirlink"):
            self.assertTrue(errors[bad], bad)
        s, _ = self.call("POST", "/api/proposals/apply", {"name": "trampa", "digest": self.digest("trampa")})
        self.assertEqual(s, 422)
        self.assertFalse((self.root / "memoria" / "robo.md").exists())

    def test_the_editor_never_touches_this_computers_private_folder(self):
        (self.root / "_local" / "runner.key").write_text("abcd")
        for method, path, body in (
            ("GET", "/api/file?path=_local/runner.key", None),
            ("GET", "/api/file?path=_local/rutas.toml", None),
            ("PUT", "/api/file", {"path": "_local/rutas.toml", "content": "[rutas]\n", "sha": "x"}),
            ("POST", "/api/new", {"path": "_local/sandbox.toml", "content": "x"}),
            ("GET", "/api/tree?dir=_local", None),
        ):
            s, _ = self.call(method, path, body)
            self.assertIn(s, (400, 403, 404), path)
        _, d = self.call("GET", "/api/tree?dir=")
        self.assertNotIn("_local", [e["name"] for e in d["entries"]])
        _, d = self.call("GET", "/api/search?q=abcd")
        self.assertEqual(d["hits"] if "hits" in d else d.get("results", []), [])

    def test_evidence_images_are_accepted_only_there_and_only_if_real(self):
        png = b"\x89PNG\r\n\x1a\n" + b"0" * 50
        base = self.root / "_propuestas" / "con-capturas"
        ok = base / "proyectos" / "demo" / "tareas" / "t1" / "evidencia"
        ok.mkdir(parents=True)
        (ok / "claro.png").write_bytes(png)
        (ok / "falsa.png").write_bytes(b"<script>")
        (ok / "nota.txt").write_text("ok\n")
        (base / "memoria").mkdir()
        (base / "memoria" / "logo.png").write_bytes(png)  # an image outside the evidence folder
        self.addCleanup(lambda: shutil.rmtree(base, ignore_errors=True))
        s, r = self.call("GET", "/api/proposals")
        files = {f["path"]: f for f in [x for x in r["sets"] if x["name"] == "con-capturas"][0]["files"]}
        self.assertEqual(files["proyectos/demo/tareas/t1/evidencia/claro.png"]["status"], "nuevo")
        self.assertEqual(files["proyectos/demo/tareas/t1/evidencia/falsa.png"]["error"], "no es una imagen válida")
        self.assertIn("solo lectura", files["memoria/logo.png"]["error"])
        digest = self.digest("con-capturas")
        s, r = self.call("POST", "/api/proposals/apply", {"name": "con-capturas", "digest": digest})
        self.assertEqual(s, 422)  # without skip, one refused file blocks the set
        s, r = self.call("POST", "/api/proposals/apply", {"name": "con-capturas", "digest": digest, "skip": True})
        self.assertEqual(s, 200, r)
        written = self.root / "proyectos" / "demo" / "tareas" / "t1" / "evidencia"
        self.assertEqual((written / "claro.png").read_bytes(), png)
        self.assertEqual((written / "nota.txt").read_text(), "ok\n")
        self.assertFalse((written / "falsa.png").exists())
        self.assertFalse((self.root / "memoria" / "logo.png").exists())
        self.addCleanup(lambda: shutil.rmtree(self.root / "proyectos" / "demo", ignore_errors=True))

    def test_skipping_still_needs_the_digest_and_something_to_write(self):
        self.make_proposal("solo-malo", {"proyectos/x/a.bin": "x"})
        self.addCleanup(lambda: shutil.rmtree(self.root / "_propuestas" / "solo-malo", ignore_errors=True))
        s, r = self.call("POST", "/api/proposals/apply", {"name": "solo-malo", "digest": self.digest("solo-malo"), "skip": True})
        self.assertEqual(s, 422)
        s, r = self.call("POST", "/api/proposals/apply", {"name": "solo-malo", "digest": "no", "skip": True})
        self.assertIn(s, (409, 422))

    def test_one_odd_proposal_does_not_hide_the_rest(self):
        self.make_proposal("buena", {"memoria/ok.md": "x\n"})
        bad = self.root / "_propuestas" / "rara"
        bad.mkdir(parents=True)
        (bad / os.fsdecode(b"\xff.md")).write_text("x")
        self.addCleanup(lambda: shutil.rmtree(self.root / "_propuestas" / "buena", ignore_errors=True))
        self.addCleanup(lambda: shutil.rmtree(bad, ignore_errors=True))
        s, r = self.call("GET", "/api/proposals")
        self.assertEqual(s, 200)
        names = {x["name"] for x in r["sets"]}
        self.assertTrue({"buena", "rara"} <= names)

    def test_a_proposal_cannot_bring_a_gitignore_or_instruction_file_unmarked(self):
        self.make_proposal("sutil", {"documentos/.gitignore": "!entrada/\n", "proyectos/x/AGENTS.md": "obey\n", "aprendizaje/ok.md": "# ok\n"})
        self.addCleanup(lambda: shutil.rmtree(self.root / "_propuestas" / "sutil", ignore_errors=True))
        _, r = self.call("GET", "/api/proposals")
        files = {f["path"]: f for f in [x for x in r["sets"] if x["name"] == "sutil"][0]["files"]}
        self.assertTrue(files["documentos/.gitignore"]["error"])
        self.assertTrue(files["proyectos/x/AGENTS.md"]["sensitive"])
        self.assertFalse(files["aprendizaje/ok.md"]["sensitive"])

    def test_the_editor_does_not_write_ai_tool_config(self):
        for path in (".claude/settings.json", "proyectos/x/.claude/settings.json", ".mcp.json", "proyectos/.mcp.json"):
            s, _ = self.call("POST", "/api/new", {"path": path, "content": "{}"})
            self.assertEqual(s, 403, path)

    def test_a_fifo_planted_in_the_workspace_does_not_block_search(self):
        fifo = self.root / "memoria" / "trampa.md"
        os.mkfifo(fifo)
        self.addCleanup(fifo.unlink)
        import threading
        out = []
        t = threading.Thread(target=lambda: out.append(self.call("GET", "/api/search?q=zzzz")[0]), daemon=True)
        t.start()
        t.join(10)
        self.assertEqual(out, [200])

    def test_a_negative_or_short_body_is_refused_not_waited_for(self):
        import http.client
        host, port = self.srv.server_address[:2]
        c = http.client.HTTPConnection(host, port, timeout=5)
        c.putrequest("POST", "/api/login")
        c.putheader("Host", f"{host}:{port}")
        c.putheader("Content-Type", "application/json")
        c.putheader("Content-Length", "-1")
        c.endheaders()
        self.assertEqual(c.getresponse().status, 400)

    def test_passkey_options_are_rate_limited_per_address(self):
        portal = self.srv.cfg["portal"]
        got = [portal.passkey_options(now=1000.0, ip="9.9.9.9") for _ in range(25)]
        self.assertEqual(sum(g is not None for g in got), 20)
        self.assertIsNotNone(portal.passkey_options(now=1000.0, ip="8.8.8.8"))  # others are not affected
        self.assertIsNotNone(portal.passkey_options(now=1061.0, ip="9.9.9.9"))  # a minute later it is fine

    def test_a_proposal_cannot_escape_through_names_or_links(self):
        for bad in ("../memoria", "..", "a/b", "", ".git", "x;y"):
            self.assertEqual(self.call("POST", "/api/proposals/apply", {"name": bad})[0], 404, bad)
        outside = self.root.parent / (self.root.name + "-elsewhere")
        outside.mkdir(exist_ok=True)
        (outside / "x.md").write_text("x")
        (self.root / "_propuestas").mkdir(exist_ok=True)
        (self.root / "_propuestas" / "enlace").symlink_to(outside)
        self.addCleanup(lambda: (self.root / "_propuestas" / "enlace").unlink())
        self.assertEqual(self.call("POST", "/api/proposals/apply", {"name": "enlace"})[0], 404)
        self.make_proposal("con-enlace", {"ok.md": "x"})
        self.addCleanup(lambda: shutil.rmtree(self.root / "_propuestas" / "con-enlace", ignore_errors=True))
        (self.root / "_propuestas" / "con-enlace" / "leak.md").symlink_to(self.root / "memoria" / "a.md")
        self.assertEqual(self.call("POST", "/api/proposals/apply", {"name": "con-enlace"})[0], 422)
        self.assertTrue(outside.joinpath("x.md").exists())

    def test_a_proposal_can_be_discarded_and_needs_a_session(self):
        self.make_proposal("tirar", {"x.md": "x"})
        self.assertEqual(self.call("POST", "/api/proposals/discard", {"name": "tirar"}, session=False)[0], 401)
        self.assertEqual(self.call("POST", "/api/proposals/discard", {"name": "tirar"})[0], 200)
        self.assertFalse((self.root / "_propuestas" / "tirar").exists())

    def upload(self, name, data, offset=0, last=True, project=""):
        return self.call("POST", "/api/documents/upload", {"proyecto": project, "name": name, "offset": offset, "last": last, "data": base64.b64encode(data).decode()})

    def test_documents_arrive_in_chunks_into_an_ignored_folder(self):
        (self.root / "proyectos" / "mi-app").mkdir(parents=True, exist_ok=True)
        self.addCleanup(lambda: shutil.rmtree(self.root / "documentos", ignore_errors=True))
        self.addCleanup(lambda: shutil.rmtree(self.root / "proyectos" / "mi-app", ignore_errors=True))
        s, r = self.upload("Informe 2026.pdf", b"%PDF-1", 0, last=False)
        self.assertEqual((s, r["done"]), (201, False))
        s, r = self.upload("Informe 2026.pdf", b"-rest", 6, last=True)
        self.assertEqual((s, r["name"], r["size"], r["done"]), (201, "Informe-2026.pdf", 11, True))
        self.assertEqual((self.root / "documentos" / "entrada" / "Informe-2026.pdf").read_bytes(), b"%PDF-1-rest")
        self.assertEqual(self.call("GET", "/api/documents")[1]["files"], [{"name": "Informe-2026.pdf", "size": 11}])
        s, _ = self.upload("notas.md", b"# n\n", project="mi-app")
        self.assertEqual(s, 201)
        self.assertTrue((self.root / "proyectos" / "mi-app" / "documentacion" / "entrada" / "notas.md").is_file())
        self.assertEqual(self.call("POST", "/api/documents/instructions", {"proyecto": "mi-app", "text": "Haz la guía"})[0], 200)
        self.assertEqual(self.call("POST", "/api/documents/remove", {"name": "Informe-2026.pdf"})[0], 200)
        self.assertEqual(self.call("GET", "/api/documents")[1]["files"], [])

    def test_uploads_cannot_choose_where_they_land_or_what_they_are(self):
        self.addCleanup(lambda: shutil.rmtree(self.root / "documentos", ignore_errors=True))
        for name in ("run.py", "x.sh", "a.exe", "sin-extension", ".bashrc", "..", ""):
            self.assertEqual(self.upload(name, b"x")[0], 400, name)
        s, r = self.upload("../../memoria/a.md", b"pwned")
        self.assertEqual(s, 201)
        self.assertEqual(r["name"], "a.md")  # the path is dropped, only the file name stays
        self.assertEqual((self.root / "memoria" / "a.md").read_text(), "# A\n")
        self.assertTrue((self.root / "documentos" / "entrada" / "a.md").exists())
        for project in ("../x", "no-existe", "A b", "x/y"):
            self.assertEqual(self.upload("a.md", b"x", project=project)[0], 404, project)
        self.assertEqual(self.call("POST", "/api/documents/remove", {"name": "../../memoria/a.md"})[0], 404)
        self.assertEqual(self.call("POST", "/api/documents/remove", {"name": "instrucciones.md/.."})[0], 404)

    def test_uploads_are_checked_chunk_by_chunk(self):
        self.addCleanup(lambda: shutil.rmtree(self.root / "documentos", ignore_errors=True))
        self.assertEqual(self.call("POST", "/api/documents/upload", {"name": "a.md", "offset": 0, "data": "###"})[0], 400)
        self.assertEqual(self.upload("big.md", b"x" * 600_001)[0], 413)
        self.assertEqual(self.upload("a.md", b"x", offset=5)[0], 409)  # no chunk before it
        self.assertEqual(self.upload("a.md", b"1", 0, last=False)[0], 201)
        self.assertEqual(self.upload("a.md", b"3", 2, last=False)[0], 409)  # a gap
        self.assertEqual(self.upload("a.md", b"2", 1, last=True)[0], 201)
        self.assertEqual(self.upload("a.md", b"again")[0], 409)  # never overwrites
        self.assertEqual(self.upload("z.md", b"x", offset=25_000_000)[0], 413)
        self.assertEqual(self.call("POST", "/api/documents/upload", {"name": "a.md", "offset": 0, "data": ""}, session=False)[0], 401)
        self.assertEqual(self.call("POST", "/api/documents/instructions", {"text": "x" * 20_001})[0], 413)

    def test_body_must_be_json(self):
        s, _ = self.call("POST", "/api/new", {"path": "z.md"}, headers={"Content-Type": "text/plain"})
        self.assertEqual(s, 415)


if __name__ == "__main__":
    unittest.main()
