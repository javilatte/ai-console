"""Portal and runner as two roles of the same code (see _meta/portal.md).

PORTAL (portal-host): login, sessions, the web page. It has no `claude`, no accounts, no repositories. For everything
that touches the workspace or the consoles it asks the runner over the link (link.py).
RUNNER (runner-host): owns Optimia, the repositories, the accounts, the sandbox and the consoles. It CONNECTS OUT to
the portal and opens no port.

The runner does not trust the portal. It only does what is in OPS below, and every operation goes through the
same checks as on a single computer: a project must be in _local/rutas.toml, an account must exist, the sandbox
must be there, the editor refuses code and third-party folders. A portal that is taken over can open the consoles
and edit the files that you could, and nothing else. It cannot make the runner run an arbitrary command.
"""
import base64
import os
import queue
import secrets
import select
import signal
import socket
import struct
import threading
import time
from types import SimpleNamespace

import artifacts as artifacts_mod
import consoles as consoles_mod
import link as link_mod

OPS = {"options", "list", "create", "close", "new_account", "login_start", "login_state", "login_code", "art_state", "art_files", "art_read", "check", "api", "attach", "detach", "ping"}
MAX_CHANNELS = 16
HEARTBEAT = 15
DEAD_AFTER = 60


class ApiFailure(Exception):
    def __init__(self, status, message, extra=None):
        super().__init__(message)
        self.status, self.message, self.extra = status, message, extra or {}


# ------------------------------------------------------------------ portal side
class Channel:
    """The output of one console on its way to a browser. Select-able through `rfd`."""

    def __init__(self):
        self.q = queue.Queue()
        self.rfd, self.wfd = os.pipe()
        self.closed = False

    def put(self, item):
        self.q.put(item)
        try:
            os.write(self.wfd, b"x")
        except OSError:
            pass

    def get(self):
        try:
            os.read(self.rfd, 1)
            return self.q.get_nowait()
        except (OSError, queue.Empty):
            return None

    def close(self):
        for fd in (self.rfd, self.wfd):
            try:
                os.close(fd)
            except OSError:
                pass


class Hub:
    """Accepts the runner's connection and sends it requests."""

    def __init__(self, host, port, key, insecure=False, log=print):
        link_mod.check_address(host, insecure)
        self.key, self.log = key, log
        self.listener = socket.create_server((host, port), reuse_port=False)
        self.address = self.listener.getsockname()
        self.link = None
        self.on_event = None  # set by the portal: what to do with "something happened" from the runner
        self.on_connect = None  # set by the portal: what to do each time a runner connects (it runs on its own thread)
        self.lock = threading.Lock()
        self.pending = {}
        self.channels = {}
        self.next_id = 1
        self.last_seen = 0.0
        self.failures = 0
        threading.Thread(target=self._accept, daemon=True).start()
        threading.Thread(target=self._watchdog, daemon=True).start()

    # -- connection
    def connected(self):
        return self.link is not None

    def close(self):
        try:
            self.listener.close()
        except OSError:
            pass
        self._drop(self.link)

    def _accept(self):
        while True:
            try:
                sock, peer = self.listener.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(sock, peer), daemon=True).start()

    def _serve(self, sock, peer):
        try:
            lk = link_mod.handshake(sock, self.key, server=True)
        except link_mod.LinkError as e:
            self.failures += 1
            self.log(f"runner link refused from {peer[0]}: {e}")
            time.sleep(min(self.failures, 5))  # a wrong key costs the guesser time
            sock.close()
            return
        self.failures = 0
        with self.lock:
            old, self.link = self.link, lk
            self.last_seen = time.time()
        self._drop(old)
        self.log(f"runner connected from {peer[0]}")
        if self.on_connect:
            threading.Thread(target=self.on_connect, daemon=True).start()
        try:
            while True:
                msg = lk.recv()
                self.last_seen = time.time()
                self._handle(msg)
        except link_mod.LinkError:
            pass
        finally:
            with self.lock:
                current = self.link is lk
                if current:
                    self.link = None
            self._drop(lk)
            if current:  # a runner that was replaced by a newer connection must not cancel the new one's requests
                self._fail_everything("el ejecutor se ha desconectado")
                self.log("runner disconnected")

    def _drop(self, lk):
        if lk:
            lk.close()

    def _watchdog(self):
        while True:
            time.sleep(HEARTBEAT)
            lk = self.link
            if lk and time.time() - self.last_seen > DEAD_AFTER:
                self._drop(lk)
            elif lk:
                try:
                    lk.send({"k": "ping"})
                except (link_mod.LinkError, OSError):
                    self._drop(lk)

    def _fail_everything(self, why):
        with self.lock:
            pending, self.pending = self.pending, {}
            channels, self.channels = self.channels, {}
        for ev, box in pending.values():
            box["error"] = (503, why)
            ev.set()
        for ch in channels.values():
            ch.put(("end", why))

    def _handle(self, msg):
        kind = msg.get("k")
        if kind == "res":
            with self.lock:
                slot = self.pending.pop(msg.get("id"), None)
            if slot:
                ev, box = slot
                if msg.get("ok"):
                    box["result"] = msg.get("r")
                else:
                    e = msg.get("e") or {}
                    box["error"] = (int(e.get("status", 500)), str(e.get("message", "error")), e.get("extra") or {})
                ev.set()
        elif kind == "event":
            if self.on_event:
                self.on_event(msg.get("e"))
        elif kind in ("out", "end"):
            with self.lock:
                ch = self.channels.get(msg.get("ch"))
            if ch:
                ch.put(("out", base64.b64decode(msg.get("d", ""))) if kind == "out" else ("end", str(msg.get("why", ""))))

    # -- requests
    def request(self, op, args=None, timeout=60):
        lk = self.link
        if not lk:
            raise ApiFailure(503, "el ejecutor no está conectado (¿está runner-host encendido y con el ejecutor en marcha?)")
        ev, box = threading.Event(), {}
        with self.lock:
            rid = self.next_id
            self.next_id += 1
            self.pending[rid] = (ev, box)
        try:
            lk.send({"k": "req", "id": rid, "op": op, "a": args or {}})
        except (link_mod.LinkError, OSError):
            with self.lock:
                self.pending.pop(rid, None)
            raise ApiFailure(503, "el ejecutor se ha desconectado")
        if not ev.wait(timeout):
            with self.lock:
                self.pending.pop(rid, None)
            raise ApiFailure(504, "el ejecutor no ha respondido")
        if "error" in box:
            raise ApiFailure(*box["error"])
        return box["result"]

    def send(self, msg):
        lk = self.link
        if not lk:
            raise ApiFailure(503, "el ejecutor no está conectado")
        try:
            lk.send(msg)
        except (link_mod.LinkError, OSError):
            raise ApiFailure(503, "el ejecutor se ha desconectado")

    def open_channel(self):
        ch = Channel()
        cid = secrets.token_hex(8)
        with self.lock:
            self.channels[cid] = ch
        return cid, ch

    def close_channel(self, chid, ch):
        with self.lock:
            self.channels.pop(chid, None)
        ch.close()


class RemoteConsoles:
    """Looks like consoles.Consoles to the web server, but the consoles live on the runner."""

    sandbox = SimpleNamespace(remote=True)  # the runner refuses to start a console without isolation

    def __init__(self, hub):
        self.hub = hub
        self.tickets = {}
        self.lock = threading.Lock()

    def _ask(self, op, args=None, timeout=60):
        try:
            return self.hub.request(op, args, timeout)
        except ApiFailure as e:
            raise consoles_mod.ConsoleError(e.status, e.message)

    def options(self):
        return self._ask("options")

    def list(self):
        return self._ask("list")["consoles"]

    def create(self, project, engine, title="", account="default", model="", cols=120, rows=32, guide="", topic=""):
        return self._ask("create", {"project": project, "engine": engine, "title": title, "account": account, "model": model, "cols": cols, "rows": rows, "guide": guide, "topic": topic})["id"]

    def close(self, cid):
        self._ask("close", {"cid": cid})

    def new_account(self, name):
        return self._ask("new_account", {"name": name})["name"]

    def login_start(self, account):
        return self._ask("login_start", {"account": account})["id"]

    def login_state(self, cid):
        return self._ask("login_state", {"cid": cid})

    def login_code(self, cid, code):
        self._ask("login_code", {"cid": cid, "code": code})

    def _check(self, cid):
        if not consoles_mod.ID_RE.match(cid or ""):
            raise consoles_mod.ConsoleError(400, "id de consola no válido")
        self._ask("check", {"cid": cid})

    # tickets belong to the portal: sessions are here
    def issue_ticket(self, cid, user):
        self._check(cid)
        ticket = secrets.token_urlsafe(24)
        with self.lock:
            now = time.time()
            self.tickets = {t: v for t, v in self.tickets.items() if v[2] > now}
            self.tickets[ticket] = (cid, user, now + consoles_mod.TICKET_SECONDS)
        return ticket

    def redeem_ticket(self, ticket, cid, user):
        with self.lock:
            v = self.tickets.pop(ticket or "", None)
        return bool(v and v[0] == cid and v[1] == user and v[2] > time.time())

    def bridge(self, sock, cid, cols, rows, still_valid):
        """Copy between the browser's WebSocket and the runner's channel."""
        chid, ch = self.hub.open_channel()
        try:
            self._ask("attach", {"ch": chid, "cid": cid, "cols": cols, "rows": rows})
        except consoles_mod.ConsoleError:
            self.hub.close_channel(chid, ch)
            raise
        parser = consoles_mod.Parser()
        sock.settimeout(30)
        last_ping = time.time()
        try:
            while True:
                ready, _, _ = select.select([sock, ch.rfd], [], [], 5)
                now = time.time()
                if not still_valid():
                    sock.sendall(consoles_mod.frame(8, struct.pack(">H", 4401) + b"session ended"))
                    return
                if now - last_ping > 25:
                    sock.sendall(consoles_mod.frame(9))
                    last_ping = now
                if sock in ready:
                    data = sock.recv(65536)
                    if not data:
                        return
                    for opcode, payload in parser.feed(data):
                        if opcode == 8:
                            sock.sendall(consoles_mod.frame(8, payload[:2]))
                            return
                        if opcode == 9:
                            sock.sendall(consoles_mod.frame(10, payload))
                        elif opcode == 1:
                            self.hub.send({"k": "in", "ch": chid, "d": payload.decode("utf-8", "replace")})
                if ch.rfd in ready:
                    item = ch.get()
                    if item is None:
                        continue
                    if item[0] == "end":
                        sock.sendall(consoles_mod.frame(8, struct.pack(">H", 1000) + b"console closed"))
                        return
                    sock.sendall(consoles_mod.frame(2, item[1]))
        except (consoles_mod.ProtocolError, OSError, ApiFailure):
            return
        finally:
            try:
                self.hub.send({"k": "end", "ch": chid})
            except ApiFailure:
                pass
            self.hub.close_channel(chid, ch)

    def api(self, method, path, q, body):
        """An editor call, answered by the runner. Returns (status, data) like server.editor_route."""
        try:
            r = self.hub.request("api", {"method": method, "path": path, "q": q, "body": body}, timeout=200)
        except ApiFailure as e:
            return e.status, {"error": e.message}
        return r["status"], r["data"]


# ------------------------------------------------------------------ runner side
class RemoteArtifacts:
    """What the portal reads from the runner's artifact store (the same three calls as Artifacts itself)."""

    def __init__(self, hub):
        self.hub = hub

    def state(self):
        return self.hub.request("art_state")["artifacts"]

    def published_files(self, slug):
        return self.hub.request("art_files", {"slug": slug})

    def read_chunk(self, slug, n, rel, offset=0):
        return self.hub.request("art_read", {"slug": slug, "n": n, "path": rel, "offset": offset}, timeout=120)


class Runner:
    """Connects out to the portal and answers its requests."""

    def __init__(self, mgr, editor, log=print, artifacts=None):
        self.mgr, self.editor, self.log, self.artifacts = mgr, editor, log, artifacts
        self.channels = {}
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.link = None

    def emit(self, kind, title, body, url, tag=""):
        """Tells the portal something happened (it sends the push). Lost if the link is down: it is only a nudge."""
        lk = self.link
        if lk:
            try:
                lk.send({"k": "event", "e": {"kind": kind, "title": title, "body": body, "url": url, "tag": tag}})
            except (link_mod.LinkError, OSError):
                pass

    def nudge_artifacts(self):
        """Tells the portal the artifacts changed so it syncs. Lost if the link is down: it syncs again on connect."""
        lk = self.link
        if lk:
            try:
                lk.send({"k": "event", "e": {"kind": "artifacts"}})
            except (link_mod.LinkError, OSError):
                pass

    def run(self, host, port, key, retry_max=30):
        delay = 1
        while not self.stop.is_set():
            try:
                sock = socket.create_connection((host, port), timeout=10)
                lk = link_mod.handshake(sock, key, server=False)
            except (OSError, link_mod.LinkError) as e:
                self.log(f"cannot reach the portal at {host}:{port}: {e}; retrying in {delay} s")
                self.stop.wait(delay)
                delay = min(delay * 2, retry_max)
                continue
            delay = 1
            self.log(f"connected to the portal at {host}:{port}")
            self.serve(lk)
            self.log("disconnected from the portal")
            self.stop.wait(1)

    def serve(self, lk):
        self.link = lk
        try:
            while not self.stop.is_set():
                msg = lk.recv()
                kind = msg.get("k")
                if kind == "req":
                    threading.Thread(target=self._request, args=(lk, msg), daemon=True).start()
                elif kind == "in":
                    self._input(msg)
                elif kind == "end":
                    self._detach(msg.get("ch"))
                elif kind == "ping":
                    lk.send({"k": "pong"})
        except (link_mod.LinkError, OSError):
            pass
        finally:
            if self.link is lk:
                self.link = None
            for chid in list(self.channels):
                self._detach(chid)
            lk.close()

    def _request(self, lk, msg):
        rid = msg.get("id")
        try:
            op = msg.get("op")
            if op not in OPS:
                raise consoles_mod.ConsoleError(400, "operación no permitida")
            result = self._do(op, msg.get("a") if isinstance(msg.get("a"), dict) else {}, lk)
            reply = {"k": "res", "id": rid, "ok": True, "r": result}
        except consoles_mod.ConsoleError as e:
            reply = {"k": "res", "id": rid, "ok": False, "e": {"status": e.status, "message": e.message}}
        except Exception as e:  # never send a traceback over the link
            self.log(f"error in {msg.get('op')}: {e!r}")
            reply = {"k": "res", "id": rid, "ok": False, "e": {"status": 500, "message": "error interno del ejecutor"}}
        try:
            lk.send(reply)
        except (link_mod.LinkError, OSError):
            pass

    def _do(self, op, a, lk):
        m = self.mgr
        if op == "ping":
            return {"ok": True}
        if op.startswith("art_"):
            return self._artifact_op(op, a)
        if m is None and op not in ("api",):
            raise consoles_mod.ConsoleError(409, "las consolas están desactivadas en el ejecutor (¿no hay bwrap?)")
        if op == "options":
            return m.options()
        if op == "list":
            return {"consoles": m.list()}
        if op == "create":
            return {"id": m.create(str(a.get("project", "")), str(a.get("engine", "")), str(a.get("title", "")), str(a.get("account") or "default"), str(a.get("model", "")), a.get("cols", 120), a.get("rows", 32), str(a.get("guide") or ""), str(a.get("topic") or ""))}
        if op == "close":
            m.close(str(a.get("cid", "")))
            return {"ok": True}
        if op == "new_account":
            return {"name": m.new_account(str(a.get("name", "")))}
        if op == "login_start":
            return {"id": m.login_start(str(a.get("account", "")))}
        if op == "login_state":
            return m.login_state(str(a.get("cid", "")))
        if op == "login_code":
            m.login_code(str(a.get("cid", "")), str(a.get("code", "")))
            return {"ok": True}
        if op == "check":
            m._check(str(a.get("cid", "")))
            return {"ok": True}
        if op == "api":
            method, path = str(a.get("method", "")), str(a.get("path", ""))
            if method not in ("GET", "PUT", "POST") or not path.startswith("/api/"):
                raise consoles_mod.ConsoleError(400, "ruta no permitida")
            q = {str(k): str(v) for k, v in (a.get("q") or {}).items()} if isinstance(a.get("q"), dict) else {}
            body = a.get("body") if isinstance(a.get("body"), dict) else {}
            status, data = self.editor(method, path, q, body)
            return {"status": status, "data": data}
        if op == "attach":
            return self._attach(a, lk)
        raise consoles_mod.ConsoleError(400, "operación no permitida")

    def _artifact_op(self, op, a):
        if self.artifacts is None:
            raise consoles_mod.ConsoleError(409, "los artifacts no están activados en el ejecutor")
        try:
            if op == "art_state":
                return {"artifacts": self.artifacts.state()}
            if op == "art_files":
                return self.artifacts.published_files(str(a.get("slug", "")))
            if op == "art_read":
                return self.artifacts.read_chunk(str(a.get("slug", "")), a.get("n"), str(a.get("path", "")), a.get("offset", 0))
        except artifacts_mod.ArtifactError as e:
            raise consoles_mod.ConsoleError(e.status, e.message)
        raise consoles_mod.ConsoleError(400, "operación no permitida")

    # -- terminals
    def _attach(self, a, lk):
        chid = str(a.get("ch", ""))
        if not chid.isalnum() or len(chid) > 32:
            raise consoles_mod.ConsoleError(400, "canal no válido")
        with self.lock:
            if len(self.channels) >= MAX_CHANNELS or chid in self.channels:
                raise consoles_mod.ConsoleError(429, "demasiados terminales abiertos")
        try:
            cols, rows = int(a.get("cols", 100)), int(a.get("rows", 30))
        except (TypeError, ValueError):
            cols, rows = 100, 30
        proc, master = self.mgr.attach(str(a.get("cid", "")), cols, rows)
        with self.lock:
            self.channels[chid] = (proc, master)
        threading.Thread(target=self._pump, args=(lk, chid, master), daemon=True).start()
        return {"ok": True}

    def _pump(self, lk, chid, master):
        why = "console closed"
        try:
            while True:
                try:
                    ready, _, _ = select.select([master], [], [], 1)
                except (OSError, ValueError):
                    break
                with self.lock:
                    if chid not in self.channels:
                        return
                if not ready:
                    continue
                try:
                    out = os.read(master, 32768)
                except OSError:
                    out = b""
                if not out:
                    break
                lk.send({"k": "out", "ch": chid, "d": base64.b64encode(out).decode()})
        except (link_mod.LinkError, OSError):
            return
        try:
            lk.send({"k": "end", "ch": chid, "why": why})
        except (link_mod.LinkError, OSError):
            pass
        self._detach(chid)

    def _input(self, msg):
        with self.lock:
            entry = self.channels.get(msg.get("ch"))
        if entry and isinstance(msg.get("d"), str):
            try:
                self.mgr._client_message(entry[1], msg["d"].encode("utf-8", "replace")[:70000], entry[0])
            except OSError:
                pass

    def _detach(self, chid):
        with self.lock:
            entry = self.channels.pop(chid, None)
        if not entry:
            return
        proc, master = entry
        try:
            proc.send_signal(signal.SIGHUP)  # detaches; the console itself keeps running
            proc.wait(timeout=3)
        except Exception:
            proc.kill()
        try:
            os.close(master)
        except OSError:
            pass
