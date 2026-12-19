"""Portal and runner as two roles of the same code (see _meta/portal.md).

PORTAL: login, sessions and the web page. It holds no files. For everything that reads or changes the folder it
asks the runner over the link (link.py).
RUNNER: owns the folder and its Git copy. It CONNECTS OUT to the portal and opens no port.

The runner does not trust the portal. It only does what is in OPS below: read and edit the folder, see the knowledge
map and sync it with Git, through the routes in EDITOR_ROUTES and the same checks as on a single computer (the
editor refuses code and third-party folders). A portal that is taken over can edit the files that you could, and
nothing else. It cannot make the runner run a command.
"""
import socket
import threading
import time

import link as link_mod

OPS = {"api", "ping"}
EDITOR_ROUTES = {
    ("GET", "/api/tree"), ("GET", "/api/file"), ("GET", "/api/search"), ("GET", "/api/knowledge"),
    ("GET", "/api/proposals"), ("GET", "/api/git/status"), ("GET", "/api/git/diff"),
    ("PUT", "/api/file"), ("POST", "/api/new"), ("POST", "/api/delete"),
    ("POST", "/api/proposals/apply"), ("POST", "/api/proposals/discard"),
    ("POST", "/api/git/pull"), ("POST", "/api/git/push"),
}
HEARTBEAT = 15
DEAD_AFTER = 60


class ApiFailure(Exception):
    def __init__(self, status, message, extra=None):
        super().__init__(message)
        self.status, self.message, self.extra = status, message, extra or {}


# ------------------------------------------------------------------ portal side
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
        for ev, box in pending.values():
            box["error"] = (503, why)
            ev.set()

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


class RemoteEditor:
    """The portal's way to the folder: every editor call is answered by the runner."""

    def __init__(self, hub):
        self.hub = hub

    def api(self, method, path, q, body):
        """Returns (status, data) like server.editor_call."""
        try:
            r = self.hub.request("api", {"method": method, "path": path, "q": q, "body": body}, timeout=200)
        except ApiFailure as e:
            return e.status, {"error": e.message, **e.extra}
        return r["status"], r["data"]


# ------------------------------------------------------------------ runner side
class Runner:
    """Connects out to the portal and answers its requests."""

    def __init__(self, editor, log=print):
        self.editor, self.log = editor, log
        self.stop = threading.Event()
        self.link = None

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
                elif kind == "ping":
                    lk.send({"k": "pong"})
        except (link_mod.LinkError, OSError):
            pass
        finally:
            if self.link is lk:
                self.link = None
            lk.close()

    def _request(self, lk, msg):
        rid = msg.get("id")
        try:
            result = self._do(msg.get("op"), msg.get("a") if isinstance(msg.get("a"), dict) else {})
            reply = {"k": "res", "id": rid, "ok": True, "r": result}
        except ApiFailure as e:
            reply = {"k": "res", "id": rid, "ok": False, "e": {"status": e.status, "message": e.message}}
        except Exception as e:  # never send a traceback over the link
            self.log(f"error in {msg.get('op')}: {e!r}")
            reply = {"k": "res", "id": rid, "ok": False, "e": {"status": 500, "message": "error interno del ejecutor"}}
        try:
            lk.send(reply)
        except (link_mod.LinkError, OSError):
            pass

    def _do(self, op, a):
        if op not in OPS:
            raise ApiFailure(400, "operación no permitida")
        if op == "ping":
            return {"ok": True}
        method, path = str(a.get("method", "")), str(a.get("path", ""))
        if (method, path) not in EDITOR_ROUTES:
            raise ApiFailure(400, "ruta no permitida")
        q = {str(k): str(v) for k, v in (a.get("q") or {}).items()} if isinstance(a.get("q"), dict) else {}
        body = a.get("body") if isinstance(a.get("body"), dict) else {}
        status, data = self.editor(method, path, q, body)
        return {"status": status, "data": data}
