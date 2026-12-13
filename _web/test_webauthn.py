#!/usr/bin/env python3
"""Tests for webauthn.py. A small fake authenticator makes real keys and signatures; one test checks the
verifier against OpenSSL, which knows nothing about our code."""
import hashlib
import json
import secrets
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import webauthn as w  # noqa: E402

ORIGIN, RP = "https://consola.example.net", "consola.example.net"


def cbor(value):
    def head(major, n):
        if n < 24:
            return bytes([major << 5 | n])
        for size, info in ((1, 24), (2, 25), (4, 26), (8, 27)):
            if n < 1 << (8 * size):
                return bytes([major << 5 | info]) + n.to_bytes(size, "big")

    if value is None:
        return b"\xf6"
    if isinstance(value, bool):
        return bytes([0xF5 if value else 0xF4])
    if isinstance(value, int):
        return head(0, value) if value >= 0 else head(1, -1 - value)
    if isinstance(value, bytes):
        return head(2, len(value)) + value
    if isinstance(value, str):
        return head(3, len(value.encode())) + value.encode()
    if isinstance(value, list):
        return head(4, len(value)) + b"".join(cbor(v) for v in value)
    return head(5, len(value)) + b"".join(cbor(k) + cbor(v) for k, v in value.items())


def der(r, s):
    def integer(n):
        raw = n.to_bytes((n.bit_length() + 8) // 8, "big")
        return b"\x02" + bytes([len(raw)]) + raw

    body = integer(r) + integer(s)
    return b"\x30" + bytes([len(body)]) + body


class Authenticator:
    """Just enough of a passkey: a P-256 key, a credential id, a counter."""

    def __init__(self):
        self.d = secrets.randbelow(w.N - 1) + 1
        self.pub = w._mul(self.d, w.G)
        self.cred_id = secrets.token_bytes(32)
        self.count = 0

    def sign(self, message):
        z = int.from_bytes(hashlib.sha256(message).digest(), "big")
        while True:
            k = secrets.randbelow(w.N - 1) + 1
            r = w._mul(k, w.G)[0] % w.N
            s = pow(k, -1, w.N) * (z + r * self.d) % w.N
            if r and s:
                return der(r, s)

    def cose(self, alg=-7):
        return cbor({1: 2, 3: alg, -1: 1, -2: self.pub[0].to_bytes(32, "big"), -3: self.pub[1].to_bytes(32, "big")})

    def client(self, kind, challenge, origin=ORIGIN):
        return json.dumps({"type": kind, "challenge": w.b64e(challenge), "origin": origin, "crossOrigin": False}).encode()

    def auth_data(self, rp=RP, flags=0x45, with_key=True, alg=-7):
        data = hashlib.sha256(rp.encode()).digest() + bytes([flags]) + struct.pack(">I", self.count)
        if with_key:
            data += bytes(16) + struct.pack(">H", len(self.cred_id)) + self.cred_id + self.cose(alg)
        return data

    def register(self, challenge, **kw):
        origin, rp, flags, alg = kw.get("origin", ORIGIN), kw.get("rp", RP), kw.get("flags", 0x45), kw.get("alg", -7)
        return self.client("webauthn.create", challenge, origin), cbor({"fmt": "none", "attStmt": {}, "authData": self.auth_data(rp, flags, True, alg)})

    def assert_(self, challenge, **kw):
        self.count += kw.get("bump", 1)
        data = self.auth_data(kw.get("rp", RP), kw.get("flags", 0x05), with_key=False)
        client = self.client(kw.get("kind", "webauthn.get"), challenge, kw.get("origin", ORIGIN))
        return client, data, self.sign(data + hashlib.sha256(client).digest())


class Registration(unittest.TestCase):
    def setUp(self):
        self.key, self.challenge = Authenticator(), secrets.token_bytes(32)

    def verify(self, client, attestation):
        return w.verify_registration(client, attestation, self.challenge, ORIGIN, RP)

    def test_a_good_registration_returns_the_credential(self):
        got = self.verify(*self.key.register(self.challenge))
        self.assertEqual(got["id"], w.b64e(self.key.cred_id))
        self.assertEqual((int(got["x"], 16), int(got["y"], 16)), self.key.pub)

    def test_everything_that_could_be_wrong_is_refused(self):
        other = secrets.token_bytes(32)
        cases = {
            "wrong challenge": self.key.register(other),
            "wrong origin": self.key.register(self.challenge, origin="https://evil.example"),
            "wrong site hash": self.key.register(self.challenge, rp="evil.example"),
            "no user verification": self.key.register(self.challenge, flags=0x41),
            "no user presence": self.key.register(self.challenge, flags=0x44),
            "no credential data": self.key.register(self.challenge, flags=0x05),
            "not ES256": self.key.register(self.challenge, alg=-257),
        }
        for why, args in cases.items():
            with self.assertRaises(w.WebAuthnError, msg=why):
                self.verify(*args)
        client, att = self.key.register(self.challenge)
        for bad in (client.replace(b"webauthn.create", b"webauthn.get"), client.replace(b'"crossOrigin": false', b'"crossOrigin": true'), b"not json", b"[]"):
            with self.assertRaises(w.WebAuthnError):
                self.verify(bad, att)

    def test_a_point_off_the_curve_is_refused(self):
        self.key.pub = (self.key.pub[0], (self.key.pub[1] + 1) % w.P)
        with self.assertRaises(w.WebAuthnError):
            self.verify(*self.key.register(self.challenge))

    def test_cut_or_padded_data_is_refused(self):
        client, att = self.key.register(self.challenge)
        for bad in (att[:-5], att + b"\x00", b"", b"\xa0"):
            with self.assertRaises(w.WebAuthnError):
                self.verify(client, bad)


class Login(unittest.TestCase):
    def setUp(self):
        self.key, self.challenge = Authenticator(), secrets.token_bytes(32)
        self.stored = {"x": f"{self.key.pub[0]:064x}", "y": f"{self.key.pub[1]:064x}"}

    def verify(self, parts, count=0, key=None):
        return w.verify_assertion(*parts[:3], self.challenge, ORIGIN, RP, key or self.stored, count)

    def test_a_good_login_returns_the_new_counter(self):
        self.assertEqual(self.verify(self.key.assert_(self.challenge), 0), 1)

    def test_a_wrong_signature_or_key_is_refused(self):
        client, data, sig = self.key.assert_(self.challenge)
        for bad in (sig[:-1] + bytes([sig[-1] ^ 1]), sig[:-2], b"", der(1, 1), der(w.N, 5), der(0, 5)):
            with self.assertRaises(w.WebAuthnError):
                self.verify((client, data, bad))
        stranger = Authenticator()
        with self.assertRaises(w.WebAuthnError):
            self.verify((client, data, sig), key={"x": f"{stranger.pub[0]:064x}", "y": f"{stranger.pub[1]:064x}"})
        with self.assertRaises(w.WebAuthnError):
            self.verify((client + b" ", data, sig))  # the signature covers the client data

    def test_the_ceremony_details_are_checked(self):
        for why, kw in {"origin": {"origin": "https://evil.example"}, "type": {"kind": "webauthn.create"}, "site": {"rp": "evil.example"}, "no UV": {"flags": 0x01}, "no UP": {"flags": 0x04}, "key data": {"flags": 0x45}}.items():
            with self.assertRaises(w.WebAuthnError, msg=why):
                self.verify(self.key.assert_(self.challenge, **kw))
        with self.assertRaises(w.WebAuthnError):
            w.verify_assertion(*self.key.assert_(self.challenge)[:3], secrets.token_bytes(32), ORIGIN, RP, self.stored, 0)

    def test_a_counter_that_goes_back_means_a_clone(self):
        parts = self.key.assert_(self.challenge, bump=5)
        self.assertEqual(self.verify(parts, 4), 5)
        with self.assertRaises(w.WebAuthnError):
            self.verify(self.key.assert_(self.challenge, bump=0), 5)  # same value again
        with self.assertRaises(w.WebAuthnError):
            self.key.count = 2
            self.verify(self.key.assert_(self.challenge, bump=0), 9)  # lower than stored

    def test_passkeys_that_never_count_are_fine(self):
        self.key.count = 0
        self.assertEqual(self.verify(self.key.assert_(self.challenge, bump=0), 0), 0)  # Apple's do this


class Primitives(unittest.TestCase):
    def test_cbor_round_trip_and_limits(self):
        value = {"a": [1, -5, 300, b"xy", True, None], 7: {"n": "é"}}
        self.assertEqual(w.cbor_decode(cbor(value))[0], value)
        for bad in (b"\x5f\x41a\xff", b"\x9f\x01\xff", bytes([0x81] * 20) + b"\x00", b"\x59\xff\xff", b"\xa2\x01\x01\x01\x02", b"\xc1\x01", b"\xfb" + bytes(8)):
            with self.assertRaises(w.WebAuthnError):
                w.cbor_decode(bad)

    def test_it_agrees_with_openssl(self):
        if not shutil.which("openssl"):
            self.skipTest("no openssl here")
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            run = lambda *a, **k: subprocess.run(a, check=True, capture_output=True, **k).stdout  # noqa: E731
            run("openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", str(d / "k.pem"))
            pub = run("openssl", "ec", "-in", str(d / "k.pem"), "-pubout", "-outform", "DER")[-65:]
            self.assertEqual(pub[0], 4)
            point = (int.from_bytes(pub[1:33], "big"), int.from_bytes(pub[33:], "big"))
            for message in (b"", b"hola", secrets.token_bytes(500)):
                (d / "m").write_bytes(message)
                sig = run("openssl", "dgst", "-sha256", "-sign", str(d / "k.pem"), str(d / "m"))
                self.assertTrue(w.ecdsa_verify(point, message, sig))
                self.assertFalse(w.ecdsa_verify(point, message + b"!", sig))
            self.assertFalse(w.ecdsa_verify(w.G, b"hola", sig))  # someone else's key


if __name__ == "__main__":
    unittest.main()
