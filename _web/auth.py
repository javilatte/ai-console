"""Access control for the Optimia portal: password (scrypt), TOTP (RFC 6238), recovery codes,
sessions, brute-force limits and an access log. Standard library only.

The same code runs on the home server and on a single work computer. Each instance has its own
folder (default _local/portal, or $OPTIMIA_PORTAL_DIR) with its own users, so nothing is shared.

What is stored: only a scrypt hash of each password, the TOTP secret (it has to be readable to check
codes, so the file is 0600 and never synced), and hashes of the recovery codes. Passwords and codes
are never written to the log.
"""
import base64
import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import struct
import threading
import time
from pathlib import Path

import webauthn

SCRYPT = {"n": 2**15, "r": 8, "p": 1}  # about 32 MB and a fraction of a second per check
TOTP_STEP = 30
TOTP_DIGITS = 6
RECOVERY_CODES = 8
MIN_PASSWORD = 12
MAX_FIELD = 256
IDLE_SECONDS = 2 * 3600
ABSOLUTE_SECONDS = 12 * 3600
USER_RE = "abcdefghijklmnopqrstuvwxyz0123456789-_."


# ----- passwords -----

def hash_password(password, params=None):
    p = {**SCRYPT, **(params or {})}
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=p["n"], r=p["r"], p=p["p"], maxmem=256 * 1024 * 1024, dklen=32)
    return {"n": p["n"], "r": p["r"], "p": p["p"], "salt": salt.hex(), "hash": digest.hex()}


def verify_password(password, record):
    digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(record["salt"]), n=record["n"], r=record["r"], p=record["p"], maxmem=256 * 1024 * 1024, dklen=32)
    return hmac.compare_digest(digest.hex(), record["hash"])


def check_password_strength(password):
    if len(password) < MIN_PASSWORD:
        return f"use at least {MIN_PASSWORD} characters"
    if len(set(password)) < 5:
        return "too repetitive"
    return None


# ----- TOTP -----

def new_totp_secret():
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _key(secret):
    return base64.b32decode(secret + "=" * (-len(secret) % 8), casefold=True)


def totp_code(secret, counter, digits=TOTP_DIGITS):
    mac = hmac.new(_key(secret), struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = mac[-1] & 0x0F
    value = struct.unpack(">I", mac[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(value % 10**digits).zfill(digits)


def verify_totp(secret, code, last_counter, now=None):
    """Return the matching counter, or None. A counter that was already used is refused (replay)."""
    now = time.time() if now is None else now
    code = (code or "").strip().replace(" ", "")
    if not (code.isdigit() and len(code) == TOTP_DIGITS):
        return None
    current = int(now // TOTP_STEP)
    found = None
    for counter in (current - 1, current, current + 1):  # one step of clock drift each way
        if hmac.compare_digest(totp_code(secret, counter), code) and counter > last_counter:
            found = counter
    return found


def otpauth_uri(user, secret, issuer="Optimia"):
    from urllib.parse import quote

    return f"otpauth://totp/{quote(issuer)}:{quote(user)}?secret={secret}&issuer={quote(issuer)}&digits={TOTP_DIGITS}&period={TOTP_STEP}"


# ----- recovery codes -----

def new_recovery_codes(count=RECOVERY_CODES):
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"
    codes = ["".join(secrets.choice(alphabet) for _ in range(10)) for _ in range(count)]
    return [f"{c[:5]}-{c[5:]}" for c in codes]


def _recovery_hash(code):
    return hashlib.sha256(code.strip().lower().replace("-", "").replace(" ", "").encode()).hexdigest()


# ----- users file -----

class Users:
    def __init__(self, folder):
        self.path = Path(folder) / "usuarios.json"
        self.lock = threading.Lock()

    def _load(self):
        if not self.path.exists():
            return {}
        return json.loads(self.path.read_text()).get("users", {})

    def _save(self, users):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = self.path.with_name(f".usuarios.{secrets.token_hex(4)}.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as fh:
            json.dump({"users": users}, fh, indent=1)
        os.replace(tmp, self.path)

    def names(self):
        return sorted(self._load())

    def get(self, name):
        return self._load().get(name)

    def any(self):
        return bool(self._load())

    def create(self, name, password, params=None):
        """Create or replace a user. Returns (totp secret, recovery codes in clear, shown once)."""
        if not name or any(ch not in USER_RE for ch in name) or len(name) > 64:
            raise ValueError("user name: lowercase letters, digits, - _ . (max 64)")
        problem = check_password_strength(password)
        if problem:
            raise ValueError(problem)
        secret, codes = new_totp_secret(), new_recovery_codes()
        with self.lock:
            users = self._load()
            users[name] = {"scrypt": hash_password(password, params), "totp": secret, "last_counter": 0, "recovery": [_recovery_hash(c) for c in codes], "created": int(time.time()), "epoch": 0}
            self._save(users)
        return secret, codes

    def remove(self, name):
        with self.lock:
            users = self._load()
            if name not in users:
                raise KeyError(name)
            del users[name]
            self._save(users)

    def set_password(self, name, password, params=None):
        problem = check_password_strength(password)
        if problem:
            raise ValueError(problem)
        with self.lock:
            users = self._load()
            users[name]["scrypt"] = hash_password(password, params)
            users[name]["epoch"] = users[name].get("epoch", 0) + 1  # closes the sessions that were open
            self._save(users)

    def reset_totp(self, name):
        secret, codes = new_totp_secret(), new_recovery_codes()
        with self.lock:
            users = self._load()
            users[name].pop("passkeys", None)  # recovering from a lost or leaked device: start from zero
            users[name].update({"totp": secret, "last_counter": 0, "recovery": [_recovery_hash(c) for c in codes], "epoch": users[name].get("epoch", 0) + 1})
            self._save(users)
        return secret, codes

    def accept_counter(self, name, counter):
        with self.lock:
            users = self._load()
            if counter <= users[name]["last_counter"]:
                return False
            users[name]["last_counter"] = counter
            self._save(users)
            return True

    def use_recovery(self, name, code):
        digest = _recovery_hash(code)
        with self.lock:
            users = self._load()
            hit = [h for h in users[name]["recovery"] if hmac.compare_digest(h, digest)]
            if not hit:
                return False
            users[name]["recovery"].remove(hit[0])
            self._save(users)
            return True

    # -- passkeys (WebAuthn): public keys only, nothing secret is stored
    MAX_PASSKEYS = 10

    def passkeys(self, name):
        rec = self.get(name)
        return list(rec.get("passkeys", [])) if rec else []

    def find_passkey(self, cred_id):
        """(user name, passkey) for a credential id, or (None, None)."""
        for name, rec in self._load().items():
            for pk in rec.get("passkeys", []):
                if hmac.compare_digest(pk["id"], cred_id):
                    return name, pk
        return None, None

    def add_passkey(self, name, passkey):
        with self.lock:
            users = self._load()
            keys = users[name].setdefault("passkeys", [])
            if len(keys) >= self.MAX_PASSKEYS:
                raise ValueError(f"at most {self.MAX_PASSKEYS} passkeys per user")
            if any(k["id"] == passkey["id"] for u in users.values() for k in u.get("passkeys", [])):
                raise ValueError("that passkey is already registered")
            keys.append(passkey)
            self._save(users)

    def set_passkey_count(self, name, cred_id, count):
        with self.lock:
            users = self._load()
            for pk in users[name].get("passkeys", []):
                if pk["id"] == cred_id:
                    pk["count"], pk["last_used"] = count, int(time.time())
            self._save(users)

    def remove_passkey(self, name, cred_id):
        with self.lock:
            users = self._load()
            keys = users[name].get("passkeys", [])
            kept = [k for k in keys if k["id"] != cred_id]
            if len(kept) == len(keys):
                raise KeyError(cred_id)
            users[name]["passkeys"] = kept
            self._save(users)

    def recovery_left(self, name):
        return len(self._load()[name]["recovery"])


# ----- brute-force limits -----

def _net(ip):
    """The key an address is limited under: an IPv6 /64 is one household, not 2^64 free addresses."""
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return str(ip)[:64]
    if addr.version == 6:
        return str(ipaddress.ip_network(f"{addr}/64", strict=False))
    return str(addr)


class Throttle:
    """After 5 failures a key waits 30 s, then 60 s, 120 s... up to an hour. A success clears it."""

    FREE = 5
    MAX_KEYS = 20_000

    def __init__(self):
        self.state = {}
        self.lock = threading.Lock()

    def wait(self, key, now=None):
        now = time.time() if now is None else now
        with self.lock:
            until = self.state.get(key, (0, 0))[1]
            return max(0, int(until - now + 0.999))

    def fail(self, key, now=None):
        now = time.time() if now is None else now
        with self.lock:
            if len(self.state) >= self.MAX_KEYS and key not in self.state:
                self.state.pop(next(iter(self.state)))
            count = self.state.get(key, (0, 0))[0] + 1
            until = now + min(3600, 30 * 2 ** (count - self.FREE)) if count >= self.FREE else 0
            self.state[key] = (count, until)

    def ok(self, key):
        with self.lock:
            self.state.pop(key, None)


# ----- sessions (in memory: a restart asks everyone to log in again) -----

class Sessions:
    def __init__(self, idle=IDLE_SECONDS, absolute=ABSOLUTE_SECONDS):
        self.idle, self.absolute = idle, absolute
        self.items = {}
        self.lock = threading.Lock()

    @staticmethod
    def _id(token):
        return hashlib.sha256(token.encode()).hexdigest()

    def create(self, user, now=None, epoch=0):
        now = time.time() if now is None else now
        token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(24)
        with self.lock:
            self.items[self._id(token)] = {"user": user, "created": now, "last": now, "csrf": csrf, "epoch": epoch}
        return token, csrf

    def get(self, token, now=None):
        if not token:
            return None
        now = time.time() if now is None else now
        with self.lock:
            s = self.items.get(self._id(token))
            if not s:
                return None
            if now - s["last"] > self.idle or now - s["created"] > self.absolute:
                del self.items[self._id(token)]
                return None
            s["last"] = now
            return dict(s)

    def destroy(self, token):
        with self.lock:
            self.items.pop(self._id(token or ""), None)

    def destroy_user(self, user):
        with self.lock:
            for k in [k for k, s in self.items.items() if s["user"] == user]:
                del self.items[k]


# ----- access log -----

class AuditLog:
    def __init__(self, folder):
        self.path = Path(folder) / "acceso.log"
        self.lock = threading.Lock()

    def write(self, event, user="", ip="", **extra):
        line = json.dumps({"t": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "event": event, "user": user[:64], "ip": ip[:64], **extra}, ensure_ascii=False)
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "a") as fh:
                fh.write(line + "\n")


# ----- the whole login decision -----

class Challenges:
    """One-time WebAuthn challenges, in memory, valid for five minutes."""

    TTL, MAX = 300, 2000

    def __init__(self):
        self.items = {}
        self.lock = threading.Lock()

    def new(self, kind, user="", now=None):
        now = time.time() if now is None else now
        ticket, challenge = secrets.token_urlsafe(24), secrets.token_bytes(32)
        with self.lock:
            for k in [k for k, v in self.items.items() if v[3] < now]:
                del self.items[k]
            if len(self.items) >= self.MAX:
                self.items.pop(next(iter(self.items)))
            self.items[ticket] = (kind, challenge, user, now + self.TTL)
        return ticket, challenge

    def take(self, ticket, kind, user="", now=None):
        """The challenge for a ticket, once. None if unknown, used, expired or for something else."""
        now = time.time() if now is None else now
        with self.lock:
            item = self.items.pop(ticket, None) if isinstance(ticket, str) else None
        if not item or item[3] < now or item[0] != kind or item[2] != user:
            return None
        return item[1]


class Portal:
    """Ties the pieces together. `login` is the only way to get a session."""

    def __init__(self, folder, scrypt_params=None, idle=IDLE_SECONDS, absolute=ABSOLUTE_SECONDS):
        self.folder = Path(folder)
        self.users = Users(self.folder)
        self.sessions = Sessions(idle, absolute)
        self.throttle = Throttle()
        self.challenges = Challenges()
        self.audit = AuditLog(self.folder)
        self.params = scrypt_params
        # A fake record, so an unknown user costs the same time as a wrong password.
        self.dummy = hash_password(secrets.token_hex(8), scrypt_params)
        self.user_throttle = Throttle()
        self.scrypt_slots = threading.BoundedSemaphore(4)
        self.slot_wait = 2
        self.options_seen = {}
        self.options_lock = threading.Lock()

    def login(self, name, password, code, ip, now=None):
        """Return ("ok", token, csrf, user) or (reason, retry_after). Reasons: setup, wait, denied."""
        name = (name or "")[:64].strip().lower()
        password = (password or "")[:MAX_FIELD]
        code = (code or "")[:32]
        if not self.users.any():
            return ("setup", 0)
        ipkey = f"ip:{_net(ip)}"
        wait = self.throttle.wait(ipkey, now)
        if wait:
            self.audit.write("login_blocked", name, ip, wait=wait)
            return ("wait", wait)
        if not self.scrypt_slots.acquire(timeout=self.slot_wait):  # each check takes 32 MB: never more than a few at once
            return ("busy", 0)
        try:
            # count the try BEFORE the slow check, so a burst of parallel requests can't all slip through
            self.throttle.fail(ipkey, now)
            rec = self.users.get(name)
            pw_ok = verify_password(password, rec["scrypt"] if rec else self.dummy)
        finally:
            self.scrypt_slots.release()
        ok = False
        ukey = f"u:{name}"
        if rec and pw_ok:
            # Only someone who already has the password reaches the per-user lock (it limits guessing the code), so a
            # stranger who merely knows the username can never lock the owner out.
            uwait = self.user_throttle.wait(ukey, now)
            if uwait:
                self.audit.write("login_blocked", name, ip, wait=uwait, how="code")
                return ("wait", uwait)
            self.user_throttle.fail(ukey, now)
            counter = verify_totp(rec["totp"], code, rec["last_counter"], now)
            if counter is not None:
                ok = self.users.accept_counter(name, counter)
            elif code and not code.strip().isdigit():
                ok = self.users.use_recovery(name, code)
                if ok:
                    self.audit.write("recovery_code_used", name, ip, left=self.users.recovery_left(name))
        if not ok:
            self.audit.write("login_failed", name, ip)
            return ("denied", 0)
        self.throttle.ok(ipkey)
        self.user_throttle.ok(ukey)
        token, csrf = self.sessions.create(name, now, rec.get("epoch", 0))
        self.audit.write("login_ok", name, ip)
        return ("ok", token, csrf, name)

    def session(self, token, now=None):
        """The live session for a cookie, or None. A removed user or a changed password or TOTP ends it."""
        s = self.sessions.get(token, now)
        if not s:
            return None
        rec = self.users.get(s["user"])
        if not rec or rec.get("epoch", 0) != s["epoch"]:
            self.sessions.destroy(token)
            return None
        return s


    # ----- passkeys -----

    def passkey_options(self, now=None, ip=""):
        """A challenge for a login, or None if this address is asking too often (20 a minute). Passkeys are
        discoverable: the browser offers the right one."""
        now = time.time() if now is None else now
        with self.options_lock:
            if len(self.options_seen) > 10_000:
                self.options_seen.clear()
            ip = _net(ip)
            recent = [t for t in self.options_seen.get(ip, []) if t > now - 60]
            if len(recent) >= 20:
                self.options_seen[ip] = recent
                return None
            self.options_seen[ip] = recent + [now]
        return self.challenges.new("login", now=now)

    def passkey_login(self, ticket, cred_id, client, auth_data, signature, origin, rp_id, ip, now=None):
        """Return ("ok", token, csrf, user), ("wait", seconds) or ("denied", 0). A passkey replaces password and code."""
        key = f"ip:{_net(ip)}"
        wait = self.throttle.wait(key, now)
        if wait:
            self.audit.write("login_blocked", "", ip, wait=wait, how="passkey")
            return ("wait", wait)
        challenge = self.challenges.take(ticket, "login", now=now)
        name, pk = self.users.find_passkey(cred_id) if isinstance(cred_id, str) else (None, None)
        try:
            if challenge is None or pk is None:
                raise webauthn.WebAuthnError("unknown passkey or challenge")
            count = webauthn.verify_assertion(client, auth_data, signature, challenge, origin, rp_id, pk, pk["count"])
        except webauthn.WebAuthnError as e:
            self.throttle.fail(key, now)
            self.audit.write("login_failed", name or "", ip, how="passkey", why=str(e)[:80])
            return ("denied", 0)
        self.users.set_passkey_count(name, pk["id"], count)
        self.throttle.ok(key)
        token, csrf = self.sessions.create(name, now, self.users.get(name).get("epoch", 0))
        self.audit.write("login_ok", name, ip, how="passkey")
        return ("ok", token, csrf, name)

    def passkey_register_options(self, user, now=None):
        ticket, challenge = self.challenges.new("register", user, now)
        return ticket, challenge, [k["id"] for k in self.users.passkeys(user)]

    def passkey_register(self, user, ticket, client, attestation, origin, rp_id, label, ip, now=None):
        """Store a new passkey for a logged-in user. Raises ValueError with a message the user can read."""
        challenge = self.challenges.take(ticket, "register", user, now)
        if challenge is None:
            raise ValueError("el intento caducó; vuelve a empezar")
        try:
            got = webauthn.verify_registration(client, attestation, challenge, origin, rp_id)
        except webauthn.WebAuthnError as e:
            raise ValueError(str(e))
        label = "".join(ch for ch in (label or "") if ch.isprintable())[:40].strip() or "Passkey"
        self.users.add_passkey(user, {"id": got["id"], "x": got["x"], "y": got["y"], "count": got["count"], "label": label, "created": int(time.time()), "last_used": 0})
        self.audit.write("passkey_added", user, ip, label=label)
        return label
