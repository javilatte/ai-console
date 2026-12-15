#!/usr/bin/env python3
"""Tests for the consoles: the WebSocket code, and a real tmux session driven through the real server.
Run: python3 -I -m unittest discover -s _web -p 'test_*.py'   (needs tmux; skipped without it)"""
import base64
import json
import os
import secrets
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import auth  # noqa: E402
import consoles  # noqa: E402
import link  # noqa: E402
import runner  # noqa: E402
import server  # noqa: E402

FAST = {"n": 2**10}
PW = "correct horse battery"


def masked(opcode, payload, fin=True):
    key = os.urandom(4)
    body = bytes(b ^ key[i % 4] for i, b in enumerate(payload))
    n = len(payload)
    head = bytes([(0x80 if fin else 0) | opcode])
    head += bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + struct.pack(">H", n)
    return head + key + body


class Protocol(unittest.TestCase):
    def test_rfc_handshake_example(self):
        self.assertEqual(consoles.accept_key("dGhlIHNhbXBsZSBub25jZQ=="), "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=")

    def test_whole_fragmented_and_partial_messages(self):
        p = consoles.Parser()
        data = masked(1, b"hello")
        self.assertEqual(p.feed(data[:3]), [])
        self.assertEqual(p.feed(data[3:]), [(1, b"hello")])
        self.assertEqual(p.feed(masked(1, b"ab", fin=False) + masked(0, b"cd")), [(1, b"abcd")])
        self.assertEqual(p.feed(masked(9, b"x") + masked(1, b"y")), [(9, b"x"), (1, b"y")])

    def test_bad_frames_are_refused(self):
        with self.assertRaises(consoles.ProtocolError):
            consoles.Parser().feed(b"\x81\x05hello")  # not masked
        with self.assertRaises(consoles.ProtocolError):
            consoles.Parser().feed(bytes([0x81, 0x80 | 127]) + struct.pack(">Q", 10_000_000) + b"\0" * 4)  # too large
        with self.assertRaises(consoles.ProtocolError):
            consoles.Parser().feed(masked(0, b"x"))  # continuation with nothing before it
        with self.assertRaises(consoles.ProtocolError):
            consoles.Parser().feed(masked(9, b"x", fin=False))  # fragmented control frame

    def test_server_frame_lengths(self):
        self.assertEqual(consoles.frame(2, b"a"), b"\x82\x01a")
        self.assertEqual(consoles.frame(2, b"a" * 200)[:4], b"\x82\x7e\x00\xc8")


@unittest.skipUnless(shutil.which("tmux"), "tmux is not installed")
class Live(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        base = Path(cls.tmp.name).resolve()
        cls.root = base / "ws"
        (cls.root / "proyectos" / "demo").mkdir(parents=True)
        (cls.root / "_local").mkdir()
        (base / "repo").mkdir()
        (cls.root / "_local" / "rutas.toml").write_text(f'[rutas]\ndemo = "{base / "repo"}"\nsin-ruta = "pendiente"\n')
        server.ROOT = cls.root
        cls.socket = f"optimia-test-{secrets.token_hex(3)}"
        script = "echo READY:$(basename $PWD); read x; echo GOT:$x; sleep 60"
        cls.openings = []

        def fake_claude(view, slug, **o):
            cls.openings.append(o.get("guide", ""))
            return ["bash", "-c", script], []

        cls.login_url = "https://claude.ai/oauth/authorize?code=true&state=" + "a" * 260  # longer than the screen: it wraps
        login_script = f"echo 'If the browser did not open, visit:'; echo '{cls.login_url}'; echo -n 'Paste code here > '; read c; echo; echo GOT:$c; sleep 60"
        engines = {"demo": ("Demo", lambda view, slug, **o: (["bash", "-c", script], [])), "claude": ("Claude", fake_claude),
                   consoles.LOGIN_ENGINE: ("Login", lambda view, slug, **o: (["bash", "-c", login_script], []))}
        mgr = cls.local_mgr = consoles.Consoles(cls.root, base / "portal", engines, ["tmux", "-L", cls.socket, "-f", "/dev/null"])
        cls.srv = cls.start_server(base, mgr)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        secret, _ = cls.srv.cfg["portal"].users.create("ana", PW, FAST)
        s, d, h = cls.http("POST", "/api/login", {"user": "ana", "password": PW, "code": auth.totp_code(secret, int(time.time() // 30))})
        cls.cookie, cls.csrf = h["Set-Cookie"].split(";")[0], d["csrf"]

    @classmethod
    def start_server(cls, base, mgr):
        """One computer: the web server owns the consoles. RemoteLive overrides this with portal + runner."""
        return server.make_server("127.0.0.1", 0, base / "portal", scrypt_params=FAST, consoles_manager=mgr)

    @classmethod
    def stop_extra(cls):
        pass

    @classmethod
    def tearDownClass(cls):
        cls.stop_extra()
        subprocess.run(["tmux", "-L", cls.socket, "kill-server"], capture_output=True)
        Path(f"/tmp/tmux-{os.getuid()}/{cls.socket}").unlink(missing_ok=True)  # tmux leaves its socket file behind
        cls.srv.shutdown()
        cls.tmp.cleanup()

    @classmethod
    def http(cls, method, path, body=None, auth_on=False, headers=None):
        h = {"Host": f"127.0.0.1:{cls.port}"}
        if auth_on:
            h["Cookie"] = cls.cookie
            if method != "GET":
                h["X-CSRF"] = cls.csrf
        if body is not None:
            h["Content-Type"] = "application/json"
        h.update(headers or {})
        req = urllib.request.Request(f"http://127.0.0.1:{cls.port}{path}", None if body is None else json.dumps(body).encode(), h, method=method)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read() or b"{}"), dict(r.headers)
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}"), dict(e.headers)

    def api(self, method, path, body=None):
        s, d, _ = self.http(method, path, body, auth_on=True)
        return s, d

    def ws(self, cid, ticket, origin=True, cookie=True):
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        key = base64.b64encode(os.urandom(16)).decode()
        lines = [f"GET /api/consoles/{cid}/ws?ticket={ticket}&cols=100&rows=30 HTTP/1.1", f"Host: 127.0.0.1:{self.port}", "Upgrade: websocket", "Connection: Upgrade", f"Sec-WebSocket-Key: {key}", "Sec-WebSocket-Version: 13"]
        if origin:
            lines.append(f"Origin: http://127.0.0.1:{self.port}")
        if cookie:
            lines.append(f"Cookie: {self.cookie}")
        sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
        head = b""
        while b"\r\n\r\n" not in head:
            head += sock.recv(1)
        return sock, head.decode()

    @staticmethod
    def read_until(sock, text, seconds=10):
        parser_buf, out, end = b"", b"", time.time() + seconds
        sock.settimeout(1)
        while time.time() < end and text.encode() not in out:
            try:
                chunk = sock.recv(65536)
            except socket.timeout:
                continue
            if not chunk:
                break
            parser_buf += chunk
            while len(parser_buf) >= 2:
                n = parser_buf[1] & 0x7F
                pos = 2
                if n == 126:
                    if len(parser_buf) < 4:
                        break
                    n, pos = struct.unpack(">H", parser_buf[2:4])[0], 4
                if len(parser_buf) < pos + n:
                    break
                if parser_buf[0] & 0x0F == 2:
                    out += parser_buf[pos : pos + n]
                parser_buf = parser_buf[pos + n :]
        return out.decode(errors="replace")

    def test_a_console_runs_in_the_project_and_answers(self):
        s, d = self.api("POST", "/api/consoles", {"project": "demo", "engine": "demo", "title": "mi consola"})
        self.assertEqual(s, 201, d)
        cid = d["id"]
        listed = self.api("GET", "/api/consoles")[1]["consoles"]
        self.assertIn(cid, [c["id"] for c in listed])
        ticket = self.api("POST", f"/api/consoles/{cid}/ticket", {})[1]["ticket"]
        sock, head = self.ws(cid, ticket)
        self.assertIn("101", head.split("\r\n")[0])
        out = self.read_until(sock, "READY:repo")
        self.assertIn("READY:repo", out)  # it started inside the project folder
        sock.sendall(masked(1, json.dumps({"t": "i", "d": "hola\r"}).encode()))
        self.assertIn("GOT:hola", self.read_until(sock, "GOT:hola"))
        sock.close()
        time.sleep(0.5)
        # closing the tab only detaches: the console is still there and can be opened again
        self.assertIn(cid, [c["id"] for c in self.api("GET", "/api/consoles")[1]["consoles"]])
        ticket = self.api("POST", f"/api/consoles/{cid}/ticket", {})[1]["ticket"]
        sock, _ = self.ws(cid, ticket)
        self.assertIn("GOT:hola", self.read_until(sock, "GOT:hola"))  # the screen is redrawn
        sock.close()
        self.assertEqual(self.api("POST", f"/api/consoles/{cid}/close", {})[0], 200)
        self.assertNotIn(cid, [c["id"] for c in self.api("GET", "/api/consoles")[1]["consoles"]])

    def test_a_console_starts_at_the_size_of_the_viewer(self):
        s, d = self.api("POST", "/api/consoles", {"project": "", "engine": "demo", "cols": 44, "rows": 20})
        self.assertEqual(s, 201, d)
        cid = d["id"]
        self.addCleanup(lambda: self.api("POST", f"/api/consoles/{cid}/close", {}))
        size = subprocess.run(["tmux", "-L", self.socket, "-f", "/dev/null", "list-windows", "-t", f"=optimia-{cid}", "-F", "#{window_width}x#{window_height}"], capture_output=True, text=True).stdout.strip()
        self.assertEqual(size, "44x20")
        s, d = self.api("POST", "/api/consoles", {"project": "", "engine": "demo", "cols": "x", "rows": {"a": 1}})
        self.assertEqual(s, 201, d)  # nonsense falls back to the default size
        self.api("POST", f"/api/consoles/{d['id']}/close", {})

    def test_resizing_the_viewer_resizes_the_console(self):
        s, d = self.api("POST", "/api/consoles", {"project": "", "engine": "demo", "cols": 60, "rows": 30})
        cid = d["id"]
        self.addCleanup(lambda: self.api("POST", f"/api/consoles/{cid}/close", {}))
        ticket = self.api("POST", f"/api/consoles/{cid}/ticket", {})[1]["ticket"]
        sock, _ = self.ws(cid, ticket)
        self.addCleanup(sock.close)
        self.read_until(sock, "READY")
        sock.sendall(masked(1, json.dumps({"t": "r", "c": 40, "r": 12}).encode()))
        size = ""
        for _ in range(40):
            size = subprocess.run(["tmux", "-L", self.socket, "-f", "/dev/null", "list-windows", "-t", f"=optimia-{cid}", "-F", "#{window_width}x#{window_height}"], capture_output=True, text=True).stdout.strip()
            if size == "40x12":
                break
            time.sleep(0.1)
        self.assertEqual(size, "40x12")

    def test_a_console_showing_a_question_is_flagged_as_waiting(self):
        cid = self.api("POST", "/api/consoles", {"project": "", "engine": "demo"})[1]["id"]
        self.addCleanup(lambda: self.api("POST", f"/api/consoles/{cid}/close", {}))

        def waiting():
            return next(c for c in self.api("GET", "/api/consoles")[1]["consoles"] if c["id"] == cid)["waiting"]

        for _ in range(40):  # let the script print its first line
            if "READY" in subprocess.run(["tmux", "-L", self.socket, "-f", "/dev/null", "capture-pane", "-p", "-t", f"optimia-{cid}"], capture_output=True, text=True).stdout:
                break
            time.sleep(0.1)
        self.assertFalse(waiting())
        subprocess.run(["tmux", "-L", self.socket, "-f", "/dev/null", "send-keys", "-t", f"optimia-{cid}", "Do you want to proceed?", "Enter"], check=True)
        for _ in range(40):
            if waiting():
                break
            time.sleep(0.1)
        self.assertTrue(waiting())

    def test_an_answered_yes_no_prompt_is_not_waiting_any_more(self):
        import consoles
        self.assertTrue(consoles.WAITING_RE.search("write 'a.txt' (4 chars)? [y/N] "))
        self.assertTrue(consoles.WAITING_RE.search("run ls? [y/N]"))
        self.assertTrue(consoles.WAITING_RE.search("text before\ncontinue? (y/n)\n"))
        self.assertFalse(consoles.WAITING_RE.search("write 'a.txt' (4 chars)? [y/N] s\nDone.\n"))
        self.assertTrue(consoles.WAITING_RE.search("Do you want to proceed?"))

    @unittest.skipUnless(__import__("push").AVAILABLE, "needs python3-cryptography")
    def test_push_routes_need_a_session_and_validate_the_subscription(self):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        import push
        self.assertEqual(self.http("GET", "/api/push")[0], 401)
        s, d = self.api("GET", "/api/push")
        self.assertEqual((s, d["available"], len(push.b64d(d["key"]))), (200, True, 65))
        key = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        sub = {"endpoint": "https://fcm.googleapis.com/fcm/send/xyz", "keys": {"p256dh": push.b64e(key), "auth": push.b64e(b"0123456789abcdef")}}
        self.assertEqual(self.api("POST", "/api/push/subscribe", {"subscription": {**sub, "endpoint": "https://evil.example/x"}})[0], 400)
        sent = []
        self.srv.cfg["push"].post = lambda endpoint, headers, body: sent.append(endpoint) or 201
        self.addCleanup(lambda: self.api("POST", "/api/push/unsubscribe", {"endpoint": sub["endpoint"]}))
        self.assertEqual(self.api("POST", "/api/push/subscribe", {"subscription": sub, "prefs": {"attention": False}})[0], 200)
        s, d = self.api("GET", "/api/push?endpoint=" + urllib.parse.quote(sub["endpoint"]))
        self.assertEqual((d["subscribed"], d["prefs"]), (True, {"attention": False, "tasks": True}))
        s, d = self.api("POST", "/api/push/test", {})
        self.assertEqual((d["sent"], "aceptó" in d["results"][0]), (1, True))
        for _ in range(50):
            if sent:
                break
            time.sleep(0.05)
        self.assertEqual(sent, [sub["endpoint"]])

    def test_websocket_refuses_strangers(self):
        cid = self.api("POST", "/api/consoles", {"project": "", "engine": "demo"})[1]["id"]
        self.addCleanup(lambda: self.api("POST", f"/api/consoles/{cid}/close", {}))
        t = lambda: self.api("POST", f"/api/consoles/{cid}/ticket", {})[1]["ticket"]  # noqa: E731
        for kwargs, why in (({"origin": False}, "no Origin"), ({"cookie": False}, "no session")):
            sock, head = self.ws(cid, t(), **kwargs)
            self.assertNotIn("101", head.split("\r\n")[0], why)
            sock.close()
        sock, head = self.ws(cid, "forged")
        self.assertNotIn("101", head.split("\r\n")[0])
        sock.close()
        ticket = t()
        sock, head = self.ws(cid, ticket)
        self.assertIn("101", head.split("\r\n")[0])
        sock.close()
        sock, head = self.ws(cid, ticket)  # the same ticket twice
        self.assertNotIn("101", head.split("\r\n")[0])
        sock.close()

    def test_a_ticket_only_opens_its_own_console(self):
        a = self.api("POST", "/api/consoles", {"project": "", "engine": "demo"})[1]["id"]
        b = self.api("POST", "/api/consoles", {"project": "", "engine": "demo"})[1]["id"]
        for c in (a, b):
            self.addCleanup(lambda c=c: self.api("POST", f"/api/consoles/{c}/close", {}))
        sock, head = self.ws(b, self.api("POST", f"/api/consoles/{a}/ticket", {})[1]["ticket"])
        self.assertNotIn("101", head.split("\r\n")[0])
        sock.close()

    def test_inputs_are_validated(self):
        self.assertEqual(self.api("POST", "/api/consoles", {"project": "../x", "engine": "demo"})[0], 400)
        self.assertEqual(self.api("POST", "/api/consoles", {"project": "sin-ruta", "engine": "demo"})[0], 400)
        self.assertEqual(self.api("POST", "/api/consoles", {"project": "", "engine": "rm -rf"})[0], 400)
        self.assertEqual(self.api("POST", "/api/consoles/not-an-id/ticket", {})[0], 400)
        self.assertEqual(self.api("POST", "/api/consoles/aaaaaaaaaaaa/ticket", {})[0], 404)

    def test_needs_login_and_csrf(self):
        self.assertEqual(self.http("GET", "/api/consoles")[0], 401)
        s, _, _ = self.http("POST", "/api/consoles", {"project": "", "engine": "demo"}, headers={"Cookie": self.cookie})  # no CSRF header
        self.assertEqual(s, 403)

    def test_accounts_can_be_created_and_listed(self):
        self.assertEqual(self.api("GET", "/api/consoles/options")[1]["accounts"], [{"name": "default", "logged_in": False}])
        self.assertEqual(self.api("POST", "/api/accounts", {"name": "Trabajo"})[0], 201)  # stored in lower case
        names = [a["name"] for a in self.api("GET", "/api/consoles/options")[1]["accounts"]]
        self.assertEqual(names, ["default", "trabajo"])
        self.assertEqual(self.api("POST", "/api/accounts", {"name": "trabajo"})[0], 409)
        for bad in ("", "../x", "a b", "x" * 30, "-a"):
            self.assertEqual(self.api("POST", "/api/accounts", {"name": bad})[0], 400, bad)
        self.assertEqual(self.http("POST", "/api/accounts", {"name": "z"})[0], 401)  # needs a session

    def test_logged_in_only_looks_at_whether_the_login_file_exists(self):
        self.api("POST", "/api/accounts", {"name": "casa"})
        (self.local_mgr.accounts_dir / "casa" / ".credentials.json").write_text("SECRET")
        acc = {a["name"]: a["logged_in"] for a in self.api("GET", "/api/consoles/options")[1]["accounts"]}
        self.assertTrue(acc["casa"])
        self.assertNotIn("SECRET", json.dumps(self.api("GET", "/api/consoles/options")[1]))

    def test_login_shows_the_whole_link_and_types_the_code(self):
        s, d = self.api("POST", "/api/accounts/login", {"account": "default"})
        self.assertEqual(s, 201, d)
        cid = d["id"]
        self.addCleanup(lambda: self.api("POST", f"/api/consoles/{cid}/close", {}))
        state = {}
        for _ in range(40):
            state = self.api("GET", f"/api/consoles/{cid}/login")[1]
            if state.get("url"):
                break
            time.sleep(0.15)
        self.assertEqual(state["url"], self.login_url)  # one piece, although the screen cut it into rows
        self.assertFalse(state["logged_in"])
        for bad in ("", "short", "abc def ghi jkl", "x;kill-server;y12345", "$(reboot)12345"):
            self.assertEqual(self.api("POST", f"/api/consoles/{cid}/code", {"code": bad})[0], 400, bad)
        self.assertEqual(self.api("POST", f"/api/consoles/{cid}/code", {"code": "abcd1234#wxyz"})[0], 200)
        out = ""
        for _ in range(40):
            out = subprocess.run(["tmux", "-L", self.socket, "capture-pane", "-p", "-J", "-t", f"optimia-{cid}"], capture_output=True, text=True).stdout
            if "GOT:abcd1234#wxyz" in out:
                break
            time.sleep(0.15)
        self.assertIn("GOT:abcd1234#wxyz", out)

    def test_login_only_works_on_login_consoles_and_known_accounts(self):
        self.assertEqual(self.api("POST", "/api/accounts/login", {"account": "nadie"})[0], 400)
        s, d = self.api("POST", "/api/consoles", {"project": "demo", "engine": "demo"})
        self.addCleanup(lambda: self.api("POST", f"/api/consoles/{d['id']}/close", {}))
        self.assertEqual(self.api("GET", f"/api/consoles/{d['id']}/login")[0], 400)
        self.assertEqual(self.api("POST", f"/api/consoles/{d['id']}/code", {"code": "abcd1234efgh"})[0], 400)  # never into an ordinary console
        self.assertEqual(self.http("POST", "/api/accounts/login", {"account": "default"})[0], 401)  # needs a session
        self.assertNotIn(consoles.LOGIN_ENGINE, [e["id"] for e in self.api("GET", "/api/consoles/options")[1]["engines"]])

    def test_unknown_account_or_model_is_refused(self):
        self.assertEqual(self.api("POST", "/api/consoles", {"project": "demo", "engine": "demo", "account": "nadie"})[0], 400)
        self.assertEqual(self.api("POST", "/api/consoles", {"project": "demo", "engine": "demo", "model": "--dangerously-skip-permissions"})[0], 400)

    def test_the_account_and_model_are_remembered_by_the_console(self):
        self.api("POST", "/api/accounts", {"name": "otra"})
        s, d = self.api("POST", "/api/consoles", {"project": "demo", "engine": "demo", "account": "otra", "model": "haiku"})
        self.assertEqual(s, 201, d)
        self.addCleanup(lambda: self.api("POST", f"/api/consoles/{d['id']}/close", {}))
        row = [c for c in self.api("GET", "/api/consoles")[1]["consoles"] if c["id"] == d["id"]][0]
        self.assertEqual((row["account"], row["model"]), ("otra", "haiku"))

    def test_a_guide_opens_the_console_with_fixed_text_only(self):
        (self.root / "aprendizaje" / "mapa").mkdir(parents=True, exist_ok=True)
        (self.root / "aprendizaje" / "mapa" / "idea.md").write_text("---\nestado: nuevo\n---\n# Una idea\n")
        s, d = self.api("POST", "/api/consoles", {"project": "demo", "engine": "claude", "guide": "proyecto"})
        self.assertEqual(s, 201, d)
        self.addCleanup(lambda: self.api("POST", f"/api/consoles/{d['id']}/close", {}))
        self.assertIn("asistentes/nuevo-proyecto.md", self.openings[-1])
        listed = [c for c in self.api("GET", "/api/consoles")[1]["consoles"] if c["id"] == d["id"]][0]
        self.assertEqual(listed["title"], "Ayúdame a configurar este proyecto")
        s, e = self.api("POST", "/api/consoles", {"project": "", "engine": "claude", "guide": "ensename", "topic": "idea"})
        self.assertEqual(s, 201, e)
        self.addCleanup(lambda: self.api("POST", f"/api/consoles/{e['id']}/close", {}))
        self.assertIn("aprendizaje/mapa/idea.md", self.openings[-1])

    def test_documentar_needs_the_dropped_files_first(self):
        s, _ = self.api("POST", "/api/consoles", {"project": "demo", "engine": "claude", "guide": "documentar"})
        self.assertEqual(s, 409)
        entrada = self.root / "proyectos" / "demo" / "documentacion" / "entrada"
        entrada.mkdir(parents=True)
        (entrada / "instrucciones.md").write_text("Haz un README\n")
        self.addCleanup(lambda: shutil.rmtree(self.root / "proyectos" / "demo" / "documentacion"))
        s, d = self.api("POST", "/api/consoles", {"project": "demo", "engine": "claude", "guide": "documentar"})
        self.assertEqual(s, 201, d)
        self.addCleanup(lambda: self.api("POST", f"/api/consoles/{d['id']}/close", {}))
        self.assertIn("proyectos/demo/documentacion/entrada/", self.openings[-1])
        self.assertIn("asistentes/documentar.md", self.openings[-1])

    def test_a_project_console_knows_it_can_prepare_pages_to_publish(self):
        from types import SimpleNamespace
        from unittest import mock
        view = SimpleNamespace(sandboxed=False, optimia="/optimia", product="/product")
        with mock.patch("shutil.which", return_value="/bin/true"):
            argv, _ = consoles.claude_engine(view, "demo")
            opening = argv[-1]
            self.assertIn("/optimia/_propuestas/artifacts/<nombre>/", opening)
            self.assertIn("tú no publicas", opening)
            self.assertIn("asistentes/artifact.md", opening)
            self.assertNotIn("_propuestas/artifacts", consoles.claude_engine(view, "")[0][-1])  # no project: no opening at all

    def test_the_artifact_guide_needs_no_project(self):
        s, d = self.api("POST", "/api/consoles", {"project": "", "engine": "claude", "guide": "artifact"})
        self.assertEqual(s, 201, d)
        self.addCleanup(lambda: self.api("POST", f"/api/consoles/{d['id']}/close", {}))
        self.assertIn("asistentes/artifact.md", self.openings[-1])

    def test_a_guide_refuses_what_it_does_not_know(self):
        before = len(self.openings)
        for body in (
            {"project": "demo", "engine": "claude", "guide": "rm -rf"},                       # not in the closed list
            {"project": "", "engine": "claude", "guide": "proyecto"},                          # needs a project
            {"project": "demo", "engine": "demo", "guide": "proyecto"},                        # only Claude has guides
            {"project": "", "engine": "claude", "guide": "ensename", "topic": "../../etc/passwd"},
            {"project": "", "engine": "claude", "guide": "ensename", "topic": "no-existe"},
            {"project": "", "engine": "claude", "guide": "ensename"},
        ):
            self.assertGreaterEqual(self.api("POST", "/api/consoles", body)[0], 400, body)
        self.assertEqual(len(self.openings), before)  # nothing was started

    def test_the_local_model_is_offered_only_when_it_is_configured(self):
        mgr = consoles.Consoles(self.root, self.local_mgr.accounts_dir.parent)  # the real engines
        self.assertNotIn("local", [e["id"] for e in mgr.options()["engines"]])
        (self.root / "_local" / "motores.toml").write_text('[local]\nurl = "http://127.0.0.1:11434/v1"\nmodel = "m"\n')
        self.addCleanup((self.root / "_local" / "motores.toml").unlink)
        self.assertIn("local", [e["id"] for e in mgr.options()["engines"]])
        argv, mounts, env = consoles.local_engine(SimpleNamespace(optimia="/optimia", product="/optimia", sandboxed=True), "demo", local=mgr._local_settings())
        self.assertEqual(argv[:4], ["python3", "/optimia/_tools/ia.py", "chat", "--repo"])
        self.assertEqual(argv[4], "/work/demo")
        self.assertEqual(env["OPTIMIA_LOCAL_MODEL"], "m")
        with self.assertRaises(consoles.ConsoleError):
            consoles.local_engine(SimpleNamespace(optimia="/optimia", product="/optimia", sandboxed=True), "demo", local=None)

    def test_claude_gets_the_model_only_from_the_allowed_list(self):
        if not shutil.which("claude"):
            self.skipTest("no claude here")
        argv = consoles.claude_engine(SimpleNamespace(optimia="/optimia", product="/optimia", sandboxed=True), "demo", model="opus")[0]
        self.assertEqual(argv[argv.index("--model") + 1], "opus")
        self.assertNotIn("--model", consoles.claude_engine(SimpleNamespace(optimia="/optimia", product="/optimia", sandboxed=True), "demo")[0])

    def test_a_console_is_told_where_the_product_defaults_are(self):
        if not shutil.which("claude"):
            self.skipTest("no claude here")
        split = SimpleNamespace(optimia="/optimia", product="/aiconsole", sandboxed=True)
        argv = consoles.claude_engine(split, "demo")[0]
        self.assertEqual([argv[i + 1] for i, a in enumerate(argv) if a == "--add-dir"], ["/optimia", "/aiconsole"])
        self.assertIn("/aiconsole", argv[-1])
        same = SimpleNamespace(optimia="/optimia", product="/optimia", sandboxed=True)
        self.assertEqual(consoles.claude_engine(same, "demo")[0].count("--add-dir"), 1)

    def test_a_guide_script_comes_from_the_owner_or_else_the_product(self):
        with tempfile.TemporaryDirectory() as d:
            owner, product = Path(d, "owner"), Path(d, "product")
            for ws in (owner, product):
                (ws / "asistentes").mkdir(parents=True)
            (owner / "asistentes" / "mi-forma-de-trabajar.md").write_text("mine")
            (product / "asistentes" / "mi-forma-de-trabajar.md").write_text("default")
            (product / "asistentes" / "nuevo-proyecto.md").write_text("default")
            mgr = consoles.Consoles(owner, Path(d, "portal"), product=product)
            view = SimpleNamespace(optimia="/optimia", product="/aiconsole", sandboxed=True)
            self.assertIn("/optimia/asistentes/mi-forma-de-trabajar.md", mgr._guide_text(view, "preferencias", "", "", "claude"))
            self.assertIn("/aiconsole/asistentes/nuevo-proyecto.md", mgr._guide_text(view, "proyecto", "demo", "", "claude"))

    def test_the_opening_prompt_comes_after_a_double_dash(self):
        if not shutil.which("claude"):
            self.skipTest("no claude here")
        view = SimpleNamespace(optimia="/optimia", product="/optimia", sandboxed=True)
        argv = consoles.claude_engine(view, "demo", model="opus", guide="Haz esto.")[0]
        self.assertEqual(argv[-2], "--")
        self.assertIn("Haz esto.", argv[-1])
        self.assertLess(argv.index("--add-dir"), argv.index("--"))  # the variadic option cannot reach the prompt
        self.assertLess(argv.index("--model"), argv.index("--"))
        self.assertNotIn("--", consoles.claude_engine(view, "")[0])  # no prompt, no separator

    def test_the_editor_reads_and_writes_the_workspace(self):
        s, d = self.api("POST", "/api/new", {"path": "proyectos/demo/notas.md", "content": "uno\n"})
        self.assertEqual(s, 201, d)
        self.addCleanup(lambda: self.api("POST", "/api/delete", {"path": "proyectos/demo/notas.md"}))
        s, f = self.api("GET", "/api/file?path=proyectos/demo/notas.md")
        self.assertEqual((s, f["content"]), (200, "uno\n"))
        s, w = self.api("PUT", "/api/file", {"path": "proyectos/demo/notas.md", "content": "dos\n", "base": f["sha"]})
        self.assertEqual(s, 200, w)
        self.assertEqual((self.root / "proyectos" / "demo" / "notas.md").read_text(), "dos\n")  # it landed in the workspace
        self.assertEqual(self.api("PUT", "/api/file", {"path": "proyectos/demo/notas.md", "content": "tres\n", "base": f["sha"]})[0], 409)  # stale base
        self.assertEqual(self.api("GET", "/api/file?path=../etc/passwd")[0], 400)
        self.assertEqual(self.api("GET", "/api/nada")[0], 404)

    def test_options_list_only_projects_with_a_real_folder(self):
        opts = self.api("GET", "/api/consoles/options")[1]
        self.assertEqual(opts["projects"], ["demo"])

    def test_consoles_are_off_behind_a_proxy_or_off_localhost(self):
        self.assertFalse(consoles.Consoles.allowed(loopback=True, behind_proxy=True))
        self.assertFalse(consoles.Consoles.allowed(loopback=False, behind_proxy=False))
        with tempfile.TemporaryDirectory() as d:
            srv = server.make_server("127.0.0.1", 0, d, public_host="ai.example.org", behind_proxy=True, scrypt_params=FAST, consoles_manager=object())
            self.assertIsNone(srv.cfg["consoles"])  # even an injected manager is ignored
            srv.server_close()



@unittest.skipUnless(shutil.which("tmux"), "tmux is not installed")
class RemoteLive(Live):
    """The same tests again, but through a portal and a runner that are connected by the link."""

    @classmethod
    def start_server(cls, base, mgr):
        cls.key = bytes.fromhex(link.new_key())
        cls.hub = runner.Hub("127.0.0.1", 0, cls.key, log=lambda *a: None)
        cls.runner = runner.Runner(mgr, server.editor_call, log=lambda *a: None)
        threading.Thread(target=cls.runner.run, args=("127.0.0.1", cls.hub.address[1], cls.key), daemon=True).start()
        end = time.time() + 10
        while not cls.hub.connected() and time.time() < end:
            time.sleep(0.05)
        assert cls.hub.connected(), "the runner did not connect"
        return server.make_server("127.0.0.1", 0, base / "portal-web", scrypt_params=FAST, consoles_manager=runner.RemoteConsoles(cls.hub))

    @classmethod
    def stop_extra(cls):
        cls.runner.stop.set()
        cls.hub.close()

    def test_the_portal_has_no_consoles_of_its_own(self):
        self.assertIsInstance(self.srv.cfg["consoles"], runner.RemoteConsoles)
        self.assertFalse(hasattr(self.srv.cfg["consoles"], "tmux"))

    def test_when_the_runner_is_away_the_portal_says_so_instead_of_hanging(self):
        saved = self.hub.link
        self.hub.link = None
        try:
            s, d = self.api("GET", "/api/consoles")
            self.assertEqual(s, 503)
            self.assertIn("ejecutor", d["error"])
            self.assertEqual(self.api("GET", "/api/tree")[0], 503)
        finally:
            self.hub.link = saved


if __name__ == "__main__":
    unittest.main()
