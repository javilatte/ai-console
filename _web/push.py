"""Web Push: notifications that reach the phone even when the app is closed.

Lives on the portal (the machine the browser talks to). The runner tells the portal what happened (a console needs
you, a scheduled task ran) over the link, and the portal sends the push to the subscriptions you registered.

Needs the `cryptography` package (the system one: python3-cryptography). Without it the feature reports itself as
unavailable and everything else works. The payload is end-to-end encrypted (RFC 8291) for the browser, so the push
service (Google, Mozilla, Apple) only sees that something was sent, not the text. The sender is identified with a
VAPID key (RFC 8292) that is created on first use and never leaves the portal's folder.
"""
import base64
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

try:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    AVAILABLE = True
except ImportError:  # the feature is off, nothing else is affected
    AVAILABLE = False

KINDS = ("attention", "tasks")
# a subscription can only point at a real push service: never at an address chosen by whoever sent it
PUSH_HOSTS = ("fcm.googleapis.com", "updates.push.services.mozilla.com", "push.apple.com", "notify.windows.com", "push.services.mozilla.com")
MAX_SUBS = 20
RECORD_SIZE = 4096
TTL = 3600


class PushError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


def b64e(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def b64d(text):
    text = str(text or "")
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def endpoint_ok(endpoint):
    u = urlparse(str(endpoint or ""))
    host = (u.hostname or "").lower()
    return u.scheme == "https" and not u.port and not u.username and len(str(endpoint)) <= 600 and any(host == h or host.endswith("." + h) for h in PUSH_HOSTS)


def encrypt(payload, p256dh, auth):
    """RFC 8291 aes128gcm: the body of a push message for one subscription."""
    ua_public = b64d(p256dh)
    salt = os.urandom(16)
    ephemeral = ec.generate_private_key(ec.SECP256R1())
    as_public = ephemeral.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    secret = ephemeral.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public))
    prk = HKDF(hashes.SHA256(), 32, b64d(auth), b"WebPush: info\0" + ua_public + as_public).derive(secret)
    key = HKDF(hashes.SHA256(), 16, salt, b"Content-Encoding: aes128gcm\0").derive(prk)
    nonce = HKDF(hashes.SHA256(), 12, salt, b"Content-Encoding: nonce\0").derive(prk)
    sealed = AESGCM(key).encrypt(nonce, payload + b"\x02", None)  # 0x02: last record
    return salt + RECORD_SIZE.to_bytes(4, "big") + bytes([len(as_public)]) + as_public + sealed


class Push:
    GENERIC = {"attention": "Una consola necesita tu atención", "tasks": "Una tarea programada ha cambiado de estado"}

    def __init__(self, folder, contact="https://localhost", log=print, post=None, generic=False):
        # generic: the text of a notification never names your consoles or tasks (for a work computer: that text
        # would otherwise cross the push service, even if encrypted)
        self.generic = generic
        self.dir, self.contact, self.log = Path(folder), contact, log
        self.post = post or self._post
        self.lock = threading.Lock()
        self._key = None

    # -- keys and storage
    def _vapid(self):
        if self._key is None:
            path = self.dir / "vapid.json"
            try:
                raw = b64d(json.loads(path.read_text())["private"])
                self._key = ec.derive_private_key(int.from_bytes(raw, "big"), ec.SECP256R1())
            except (OSError, ValueError, KeyError):
                self._key = ec.generate_private_key(ec.SECP256R1())
                self.dir.mkdir(parents=True, exist_ok=True, mode=0o700)
                tmp = path.with_name(f".vapid.{secrets.token_hex(4)}.tmp")
                fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "w") as f:
                    f.write(json.dumps({"private": b64e(self._key.private_numbers().private_value.to_bytes(32, "big"))}))
                os.replace(tmp, path)
        return self._key

    def public_key(self):
        if not AVAILABLE:
            raise PushError(501, "las notificaciones necesitan el paquete python3-cryptography en este equipo")
        return b64e(self._vapid().public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))

    def _load(self):
        try:
            data = json.loads((self.dir / "push.json").read_text())
            return data["subs"] if isinstance(data.get("subs"), list) else []
        except (OSError, ValueError, KeyError, AttributeError):
            return []

    def _save(self, subs):
        self.dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = self.dir / f".push.{secrets.token_hex(4)}.tmp"
        tmp.write_text(json.dumps({"subs": subs}, indent=1))
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.dir / "push.json")

    # -- subscriptions (one per browser and user)
    @staticmethod
    def _prefs(prefs):
        prefs = prefs if isinstance(prefs, dict) else {}
        return {k: bool(prefs.get(k, True)) for k in KINDS}

    def subscribe(self, user, sub, prefs=None):
        if not AVAILABLE:
            raise PushError(501, "las notificaciones necesitan el paquete python3-cryptography en este equipo")
        sub = sub if isinstance(sub, dict) else {}
        keys = sub.get("keys") if isinstance(sub.get("keys"), dict) else {}
        endpoint = str(sub.get("endpoint") or "")
        if not endpoint_ok(endpoint):
            raise PushError(400, "ese servicio de notificaciones no es válido")
        try:
            p256dh, auth = b64d(keys.get("p256dh")), b64d(keys.get("auth"))
            ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), p256dh)
        except (ValueError, TypeError):
            raise PushError(400, "claves de suscripción no válidas")
        if len(p256dh) != 65 or len(auth) != 16:
            raise PushError(400, "claves de suscripción no válidas")
        with self.lock:
            subs = [s for s in self._load() if s["endpoint"] != endpoint]
            if len(subs) >= MAX_SUBS:
                raise PushError(409, "demasiados dispositivos con notificaciones")
            subs.append({"user": user, "endpoint": endpoint, "p256dh": b64e(p256dh), "auth": b64e(auth), "prefs": self._prefs(prefs), "created": int(time.time())})
            self._save(subs)
        return {"ok": True}

    def unsubscribe(self, user, endpoint):
        with self.lock:
            subs = self._load()
            self._save([s for s in subs if not (s["endpoint"] == endpoint and s["user"] == user)])
        return {"ok": True}

    def set_prefs(self, user, endpoint, prefs):
        with self.lock:
            subs = self._load()
            for s in subs:
                if s["endpoint"] == endpoint and s["user"] == user:
                    s["prefs"] = self._prefs(prefs)
                    self._save(subs)
                    return {"ok": True, "prefs": s["prefs"]}
        raise PushError(404, "este dispositivo no tiene notificaciones activadas")

    def status(self, user, endpoint):
        for s in self._load():
            if s["endpoint"] == endpoint and s["user"] == user:
                return {"subscribed": True, "prefs": s["prefs"]}
        return {"subscribed": False, "prefs": self._prefs(None)}

    # -- sending
    def notify(self, kind, title, body="", url="/", tag="", user=None, wait=False):
        """Queues one push per matching subscription; returns how many. Never raises: a failed push is only logged."""
        if not AVAILABLE or kind not in KINDS + ("test",):
            return 0
        targets = [s for s in self._load() if (user is None or s["user"] == user) and (kind == "test" or s["prefs"].get(kind, True))]
        if self.generic and kind in self.GENERIC:
            title, body = "AI Console", self.GENERIC[kind]
        payload = json.dumps({"kind": kind, "title": str(title)[:80], "body": str(body)[:160], "url": url, "tag": str(tag)[:60] or kind}, ensure_ascii=False).encode()
        if wait:  # the test button: answer with what the push service said, per device
            return [self._deliver(s, payload) for s in targets]
        for s in targets:
            threading.Thread(target=self._deliver, args=(s, payload), daemon=True).start()
        return len(targets)

    def _jwt(self, endpoint):
        u = urlparse(endpoint)
        head = b64e(json.dumps({"typ": "JWT", "alg": "ES256"}).encode())
        claims = b64e(json.dumps({"aud": f"{u.scheme}://{u.netloc}", "exp": int(time.time()) + 12 * 3600, "sub": self.contact}).encode())
        r, s = decode_dss_signature(self._vapid().sign(f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256())))
        return f"{head}.{claims}.{b64e(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"

    def _post(self, endpoint, headers, body):
        req = urllib.request.Request(endpoint, body, headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code

    def _deliver(self, sub, payload):
        """Sends one push; returns what happened as a short text (the test button shows it)."""
        host = urlparse(sub["endpoint"]).hostname or "?"
        try:
            body = encrypt(payload, sub["p256dh"], sub["auth"])
            headers = {"Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream", "TTL": str(TTL), "Urgency": "high",
                       "Authorization": f"vapid t={self._jwt(sub['endpoint'])}, k={self.public_key()}"}
            status = self.post(sub["endpoint"], headers, body)
        except Exception as e:  # one broken subscription must not stop the others
            self.log(f"push: {e!r}")
            return f"no se pudo enviar a {host}: {type(e).__name__}"
        if status in (404, 410):  # the browser dropped it: forget it
            with self.lock:
                self._save([s for s in self._load() if s["endpoint"] != sub["endpoint"]])
            return f"{host} dice que este dispositivo ya no está suscrito ({status}): se ha olvidado, activa los avisos otra vez"
        if status >= 300:
            self.log(f"push: the service answered {status}")
            return f"{host} rechazó el aviso ({status})"
        return f"{host} aceptó el aviso ({status})"
