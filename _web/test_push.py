import base64
import json
import tempfile
import threading
import unittest
from pathlib import Path

import push



def decrypt(body, ua_private, auth):
    """What a browser does with a push body (RFC 8291), to prove ours can be read."""
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    salt, idlen = body[:16], body[20]
    as_public, sealed = body[21:21 + idlen], body[21 + idlen:]
    ua_public = ua_private.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    secret = ua_private.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_public))
    prk = HKDF(hashes.SHA256(), 32, auth, b"WebPush: info\0" + ua_public + as_public).derive(secret)
    key = HKDF(hashes.SHA256(), 16, salt, b"Content-Encoding: aes128gcm\0").derive(prk)
    nonce = HKDF(hashes.SHA256(), 12, salt, b"Content-Encoding: nonce\0").derive(prk)
    plain = AESGCM(key).decrypt(nonce, sealed, None)
    assert plain.endswith(b"\x02")
    return plain[:-1]


@unittest.skipUnless(push.AVAILABLE, "needs python3-cryptography")
class Webpush(unittest.TestCase):
    def setUp(self):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.sent, self.status = [], 201
        self.done = threading.Semaphore(0)

        def post(endpoint, headers, body):
            self.sent.append((endpoint, headers, body))
            self.done.release()
            return self.status

        self.push = push.Push(self.tmp.name, "https://example.test", log=lambda m: None, post=post)
        self.ua = ec.generate_private_key(ec.SECP256R1())
        self.auth = b"0123456789abcdef"
        self.sub = {"endpoint": "https://fcm.googleapis.com/fcm/send/abc", "keys": {
            "p256dh": push.b64e(self.ua.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)),
            "auth": push.b64e(self.auth)}}

    def wait(self, n=1):
        for _ in range(n):
            self.assertTrue(self.done.acquire(timeout=5))

    def test_the_message_is_readable_by_the_subscriber_only(self):
        self.push.subscribe("ana", self.sub)
        self.assertEqual(self.push.notify("attention", "Consola", "te espera", "/?open=cons:abc"), 1)
        self.wait()
        endpoint, headers, body = self.sent[0]
        self.assertEqual(endpoint, self.sub["endpoint"])
        data = json.loads(decrypt(body, self.ua, self.auth))
        self.assertEqual((data["title"], data["url"]), ("Consola", "/?open=cons:abc"))
        self.assertNotIn(b"Consola", body)
        self.assertEqual(headers["Content-Encoding"], "aes128gcm")

    def test_the_vapid_signature_verifies_against_the_public_key(self):
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
        self.push.subscribe("ana", self.sub)
        self.push.notify("test", "x")
        self.wait()
        auth = self.sent[0][1]["Authorization"]
        jwt = auth.split("t=")[1].split(",")[0]
        head, claims, sig = jwt.split(".")
        pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), push.b64d(self.push.public_key()))
        raw = push.b64d(sig)
        pub.verify(encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")), f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))
        c = json.loads(push.b64d(claims))
        self.assertEqual((c["aud"], c["sub"]), ("https://fcm.googleapis.com", "https://example.test"))
        self.assertTrue(auth.endswith(f"k={self.push.public_key()}"))

    def test_the_key_is_created_once_and_kept_private(self):
        first = self.push.public_key()
        again = push.Push(self.tmp.name, post=lambda *a: 201)
        self.assertEqual(first, again.public_key())
        self.assertEqual((Path(self.tmp.name) / "vapid.json").stat().st_mode & 0o777, 0o600)

    def test_only_real_push_services_and_valid_keys_are_accepted(self):
        for endpoint in ("http://fcm.googleapis.com/x", "https://evil.example/x", "https://fcm.googleapis.com.evil.example/x", "https://169.254.169.254/x", "https://fcm.googleapis.com:8443/x"):
            with self.assertRaises(push.PushError, msg=endpoint):
                self.push.subscribe("ana", {**self.sub, "endpoint": endpoint})
        with self.assertRaises(push.PushError):
            self.push.subscribe("ana", {**self.sub, "keys": {"p256dh": "AAAA", "auth": self.sub["keys"]["auth"]}})
        with self.assertRaises(push.PushError):
            self.push.subscribe("ana", {**self.sub, "keys": {**self.sub["keys"], "auth": "AAAA"}})

    def test_preferences_filter_what_each_device_gets(self):
        self.push.subscribe("ana", self.sub, {"attention": False, "tasks": True})
        self.assertEqual(self.push.notify("attention", "x"), 0)
        self.assertEqual(self.push.notify("tasks", "x"), 1)
        self.wait()
        self.push.set_prefs("ana", self.sub["endpoint"], {"attention": True, "tasks": False})
        self.assertEqual((self.push.notify("attention", "x"), self.push.notify("tasks", "x")), (1, 0))
        self.wait()
        self.assertEqual(self.push.status("ana", self.sub["endpoint"])["prefs"], {"attention": True, "tasks": False})
        self.assertFalse(self.push.status("otro", self.sub["endpoint"])["subscribed"])

    def test_the_test_button_reports_what_the_service_said(self):
        self.push.subscribe("ana", self.sub)
        self.assertIn("aceptó el aviso (201)", self.push.notify("test", "x", user="ana", wait=True)[0])
        self.status = 403
        self.assertIn("rechazó el aviso (403)", self.push.notify("test", "x", user="ana", wait=True)[0])
        self.status = 410
        self.assertIn("ya no está suscrito", self.push.notify("test", "x", user="ana", wait=True)[0])
        self.assertEqual(self.push.notify("test", "x", user="otro", wait=True), [])

    def test_generic_mode_hides_the_names(self):
        self.push.generic = True
        self.push.subscribe("ana", self.sub)
        self.push.notify("tasks", "Cuentas de la empresa", "Tarea lista: ya puedes ver los archivos", "/?open=sched")
        self.wait()
        data = json.loads(decrypt(self.sent[0][2], self.ua, self.auth))
        self.assertEqual((data["title"], data["body"], data["url"]), ("AI Console", "Una tarea programada ha cambiado de estado", "/?open=sched"))

    def test_a_subscription_the_browser_dropped_is_forgotten(self):
        self.push.subscribe("ana", self.sub)
        self.status = 410
        self.push.notify("test", "x")
        self.wait()
        for _ in range(50):
            if not self.push.status("ana", self.sub["endpoint"])["subscribed"]:
                break
            threading.Event().wait(0.05)
        self.assertFalse(self.push.status("ana", self.sub["endpoint"])["subscribed"])

    def test_unsubscribing_only_removes_your_own(self):
        self.push.subscribe("ana", self.sub)
        self.push.unsubscribe("otro", self.sub["endpoint"])
        self.assertTrue(self.push.status("ana", self.sub["endpoint"])["subscribed"])
        self.push.unsubscribe("ana", self.sub["endpoint"])
        self.assertFalse(self.push.status("ana", self.sub["endpoint"])["subscribed"])


class Watching(unittest.TestCase):
    def test_a_console_that_starts_waiting_is_announced_once(self):
        import watch
        state = {"consoles": [{"id": "a1", "title": "Mi consola", "waiting": False}]}
        sent = []

        class Mgr:
            def list(self):
                return state["consoles"]

        w = watch.Attention(Mgr(), lambda *a: sent.append(a))
        w.tick()
        state["consoles"] = [{"id": "a1", "title": "Mi consola", "waiting": True}]
        w.tick()
        w.tick()  # still waiting: no second notice
        self.assertEqual([(a[0], a[1], a[3]) for a in sent], [("attention", "Mi consola", "/?open=cons:a1")])
        state["consoles"][0]["waiting"] = False
        w.tick()
        state["consoles"][0]["waiting"] = True
        w.tick()  # waiting again after being answered: a new notice
        self.assertEqual(len(sent), 2)

    def test_what_was_already_waiting_at_startup_is_not_news(self):
        import watch
        sent = []

        class Mgr:
            def list(self):
                return [{"id": "a1", "title": "x", "waiting": True}]

        w = watch.Attention(Mgr(), lambda *a: sent.append(a))
        w.tick()
        w.tick()
        self.assertEqual(sent, [])


class RunnerEvents(unittest.TestCase):
    def test_events_from_the_runner_are_checked_before_they_become_pushes(self):
        import server
        got = []

        class P:
            def notify(self, *a):
                got.append(a)

        server.runner_event(P(), {"kind": "attention", "title": "T" * 500, "body": "b", "url": "/?open=cons:0123456789ab", "tag": "x"})
        server.runner_event(P(), {"kind": "attention", "title": "t", "body": "b", "url": "https://evil.example/", "tag": "x"})
        server.runner_event(P(), {"kind": "test", "title": "t"})   # only the runner's own kinds
        server.runner_event(P(), "nonsense")
        self.assertEqual(len(got), 2)
        self.assertEqual((len(got[0][1]), got[0][3]), (80, "/?open=cons:0123456789ab"))
        self.assertEqual(got[1][3], "/")  # a link out of the app is replaced


if __name__ == "__main__":
    unittest.main()
