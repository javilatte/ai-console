"""The link between the portal (portal-host) and the runner (runner-host): one TCP connection that the RUNNER opens.

Runner-host opens no port. It connects out to the portal, proves it knows the shared key, and the portal proves it
too, so a fake portal cannot give orders to the runner either. After that every message is a frame:

    length (4) | counter (8) | JSON | HMAC-SHA256 tag (32)

The tag covers the direction, the counter and the message: nobody can change, reorder, repeat or reflect a
frame without the key. The key never travels.

What this does NOT do: encrypt. Terminal output and file contents cross in clear text. The link is meant to
run inside Tailscale (WireGuard encrypts it) or on localhost, and `check_address()` refuses anything else.
"""
import hashlib
import hmac
import ipaddress
import json
import os
import socket
import struct
import threading

MAGIC = b"OPTIMIA-LINK-1"
MAX_FRAME = 1 << 20
KEY_BYTES = 32


class LinkError(Exception):
    pass


def new_key():
    return os.urandom(KEY_BYTES).hex()


def load_key(path):
    """The key file holds 64 hex characters. It must not be readable by others."""
    st = os.stat(path)
    if st.st_mode & 0o077:
        raise LinkError(f"{path} is readable by others; run: chmod 600 {path}")
    try:
        with open(path) as f:
            key = bytes.fromhex(f.read().strip())
    except ValueError:
        raise LinkError(f"{path} is not a key file")
    if len(key) < KEY_BYTES:
        raise LinkError(f"{path} holds a key that is too short")
    return key


def write_key(path):
    """Create a key file (refuses to overwrite) and return nothing: the key is never printed."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(new_key() + "\n")


def check_address(host, insecure=False):
    """The link is not encrypted by itself: only loopback, private networks and Tailscale (100.64.0.0/10)."""
    if insecure:
        return
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        raise LinkError(f"{host} must be an IP address (use the Tailscale one)")
    if ip.is_unspecified:
        raise LinkError("0.0.0.0 listens on every network, public ones included. Use the Tailscale address.")
    if ip.is_loopback or ip.is_private or ip in ipaddress.ip_network("100.64.0.0/10"):
        return
    raise LinkError(f"{host} is a public address and the link is not encrypted. Use the Tailscale address, or --link-insecure if you accept it.")


def _recvn(sock, n):
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise LinkError("closed")
        buf += chunk
    return buf


def _mac(key, *parts):
    return hmac.new(key, b"".join(parts), hashlib.sha256).digest()


class Link:
    def __init__(self, sock, send_key, recv_key, send_dir, recv_dir):
        self.sock = sock
        self._sk, self._rk, self._sd, self._rd = send_key, recv_key, send_dir, recv_dir
        self._sctr = self._rctr = 0
        self._wlock = threading.Lock()

    def send(self, obj):
        data = json.dumps(obj, separators=(",", ":")).encode()
        if len(data) > MAX_FRAME:
            raise LinkError("message too large")
        with self._wlock:
            head = struct.pack(">IQ", len(data), self._sctr)
            tag = _mac(self._sk, self._sd, head, data)
            self.sock.sendall(head + data + tag)
            self._sctr += 1

    def recv(self):
        head = _recvn(self.sock, 12)
        length, counter = struct.unpack(">IQ", head)
        if length > MAX_FRAME:
            raise LinkError("frame too large")
        data, tag = _recvn(self.sock, length), _recvn(self.sock, 32)
        if not hmac.compare_digest(tag, _mac(self._rk, self._rd, head, data)):
            raise LinkError("bad tag")
        if counter != self._rctr:
            raise LinkError("frame out of order or repeated")
        self._rctr += 1
        try:
            obj = json.loads(data)
        except ValueError:
            raise LinkError("bad message")
        if not isinstance(obj, dict):
            raise LinkError("bad message")
        return obj

    def close(self):
        try:
            self.sock.shutdown(socket.SHUT_RDWR)  # wakes a thread that is blocked reading; close() alone does not
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass


def handshake(sock, key, server, timeout=10):
    """Mutual proof of the key. Returns a Link or raises LinkError."""
    sock.settimeout(timeout)
    mine = os.urandom(32)
    try:
        sock.sendall(MAGIC + mine)
        head = _recvn(sock, len(MAGIC) + 32)
        if head[: len(MAGIC)] != MAGIC:
            raise LinkError("not an Optimia link")
        theirs = head[len(MAGIC):]
        ns, nc = (mine, theirs) if server else (theirs, mine)
        proof_client, proof_server = _mac(key, b"client", ns, nc), _mac(key, b"server", ns, nc)
        if server:
            if not hmac.compare_digest(_recvn(sock, 32), proof_client):
                raise LinkError("wrong key")
            sock.sendall(proof_server)  # only revealed to someone who has shown the key
        else:
            sock.sendall(proof_client)
            if not hmac.compare_digest(_recvn(sock, 32), proof_server):
                raise LinkError("the portal does not know the key")
    except OSError as e:
        raise LinkError(str(e))
    c2s, s2c = _mac(key, b"c2s", ns, nc), _mac(key, b"s2c", ns, nc)
    sock.settimeout(None)
    if server:
        return Link(sock, s2c, c2s, b"S", b"C")
    return Link(sock, c2s, s2c, b"C", b"S")
