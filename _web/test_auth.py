#!/usr/bin/env python3
"""Tests for the portal's access control. Run: python3 -I -m unittest discover -s _web -p 'test_*.py'"""
import json
import stat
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

FAST = {"n": 2**10}
PW = "correct horse battery"
RFC_SECRET = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"  # "12345678901234567890", the RFC 6238 test key


def code_at(secret, now):
    return auth.totp_code(secret, int(now // 30))


class Totp(unittest.TestCase):
    def test_rfc6238_vector(self):
        self.assertEqual(auth.totp_code(RFC_SECRET, 1, digits=8), "94287082")
        self.assertEqual(auth.totp_code(RFC_SECRET, 37037036, digits=8), "07081804")

    def test_one_step_of_drift_is_accepted_two_are_not(self):
        now = 1_700_000_000
        for shift, ok in ((0, True), (-30, True), (30, True), (-60, False), (60, False)):
            got = auth.verify_totp(RFC_SECRET, code_at(RFC_SECRET, now + shift), 0, now)
            self.assertEqual(got is not None, ok, shift)

    def test_a_used_code_cannot_be_used_again(self):
        now = 1_700_000_000
        counter = auth.verify_totp(RFC_SECRET, code_at(RFC_SECRET, now), 0, now)
        self.assertIsNotNone(counter)
        self.assertIsNone(auth.verify_totp(RFC_SECRET, code_at(RFC_SECRET, now), counter, now))

    def test_garbage_codes_are_refused(self):
        for bad in ["", "12345", "1234567", "abcdef", None]:
            self.assertIsNone(auth.verify_totp(RFC_SECRET, bad, 0, 1_700_000_000))


class Passwords(unittest.TestCase):
    def test_hash_roundtrip_and_salt(self):
        a, b = auth.hash_password(PW, FAST), auth.hash_password(PW, FAST)
        self.assertNotEqual(a["hash"], b["hash"])
        self.assertTrue(auth.verify_password(PW, a))
        self.assertFalse(auth.verify_password(PW + "x", a))

    def test_weak_passwords_are_refused(self):
        self.assertIsNotNone(auth.check_password_strength("short"))
        self.assertIsNotNone(auth.check_password_strength("aaaaaaaaaaaaaaaa"))
        self.assertIsNone(auth.check_password_strength(PW))


class Store(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.users = auth.Users(Path(self.tmp.name) / "portal")

    def tearDown(self):
        self.tmp.cleanup()

    def test_file_is_private_and_holds_no_clear_password(self):
        secret, codes = self.users.create("ana", PW, FAST)
        mode = stat.S_IMODE(self.users.path.stat().st_mode)
        self.assertEqual(mode, 0o600)
        text = self.users.path.read_text()
        self.assertNotIn(PW, text)
        for c in codes:
            self.assertNotIn(c, text)

    def test_recovery_code_works_once(self):
        _, codes = self.users.create("ana", PW, FAST)
        self.assertTrue(self.users.use_recovery("ana", codes[0]))
        self.assertFalse(self.users.use_recovery("ana", codes[0]))
        self.assertEqual(self.users.recovery_left("ana"), len(codes) - 1)

    def test_bad_names_are_refused(self):
        for bad in ["", "A B", "../x", "x" * 65]:
            with self.assertRaises(ValueError):
                self.users.create(bad, PW, FAST)


class Limits(unittest.TestCase):
    def test_backoff_grows_and_a_success_clears_it(self):
        t = auth.Throttle()
        for _ in range(4):
            t.fail("k", 1000)
        self.assertEqual(t.wait("k", 1000), 0)
        t.fail("k", 1000)
        self.assertEqual(t.wait("k", 1000), 30)
        t.fail("k", 1100)
        self.assertEqual(t.wait("k", 1100), 60)
        for _ in range(20):
            t.fail("k", 2000)
        self.assertEqual(t.wait("k", 2000), 3600)
        t.ok("k")
        self.assertEqual(t.wait("k", 2000), 0)

    def test_sessions_expire(self):
        s = auth.Sessions(idle=100, absolute=1000)
        tok, _ = s.create("u", now=0)
        self.assertIsNotNone(s.get(tok, now=50))
        self.assertIsNone(s.get(tok, now=50 + 101))
        tok, _ = s.create("u", now=0)
        for t in range(90, 1000, 90):
            self.assertIsNotNone(s.get(tok, now=t))
        self.assertIsNone(s.get(tok, now=1001))


class Login(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.portal = auth.Portal(Path(self.tmp.name), FAST)
        self.secret, self.codes = self.portal.users.create("ana", PW, FAST)
        self.now = 1_700_000_000

    def tearDown(self):
        self.tmp.cleanup()

    def login(self, user="ana", pw=PW, code=None, ip="1.2.3.4", at=None):
        at = self.now if at is None else at
        return self.portal.login(user, pw, code_at(self.secret, at) if code is None else code, ip, at)

    def test_good_login(self):
        self.assertEqual(self.login()[0], "ok")

    def test_wrong_password_or_code_or_user(self):
        self.assertEqual(self.login(pw="wrong password here")[0], "denied")
        self.assertEqual(self.login(code="000000")[0], "denied")
        self.assertEqual(self.login(user="nobody")[0], "denied")

    def test_same_code_twice_is_a_replay(self):
        self.assertEqual(self.login(ip="1.1.1.1")[0], "ok")
        self.assertEqual(self.login(ip="2.2.2.2")[0], "denied")

    def test_lockout_blocks_even_the_right_credentials(self):
        for _ in range(5):
            self.login(pw="wrong password here")
        r = self.login()
        self.assertEqual(r[0], "wait")
        self.assertGreater(r[1], 0)
        self.assertEqual(self.login(at=self.now + 40)[0], "ok")  # after the wait

    def test_a_stranger_who_only_knows_the_username_cannot_lock_the_owner_out(self):
        for i in range(60):  # wrong passwords from many addresses
            self.login(pw="wrong password here", ip=f"7.7.{i}.1", at=self.now)
        self.assertEqual(self.login(ip="1.2.3.4", at=self.now + 1)[0], "ok")

    def test_guessing_the_code_with_a_known_password_is_limited_across_addresses(self):
        for i in range(5):
            self.assertEqual(self.login(code="000000", ip=f"5.5.{i}.1", at=self.now)[0], "denied")
        r = self.login(ip="9.9.9.9", at=self.now + 1)
        self.assertEqual(r[0], "wait")
        self.assertEqual(self.login(ip="9.9.9.9", at=self.now + 3700)[0], "ok")

    def test_an_ipv6_block_is_one_address_for_the_limits(self):
        for i in range(5):
            self.login(user=f"guess{i}", ip=f"2001:db8:1:2::{i + 1}", at=self.now)
        self.assertEqual(self.login(ip="2001:db8:1:2:ffff::9", at=self.now)[0], "wait")
        self.assertEqual(self.login(ip="2001:db8:1:3::1", at=self.now)[0], "ok")

    def test_parallel_tries_are_counted_before_the_slow_check(self):
        import threading
        seen = []
        real = auth.verify_password

        def slow(pw, rec):
            seen.append(self.portal.throttle.state.get("ip:6.6.6.6", (0, 0))[0])  # already counted while checking
            return real(pw, rec)

        auth.verify_password = slow
        try:
            self.login(pw="wrong password here", ip="6.6.6.6")
        finally:
            auth.verify_password = real
        self.assertEqual(seen, [1])

    def test_only_a_few_password_checks_run_at_once(self):
        self.portal.slot_wait = 0.05
        for _ in range(4):
            self.assertTrue(self.portal.scrypt_slots.acquire(blocking=False))
        self.assertEqual(self.login()[0], "busy")  # refused, not queued: 32 MB each
        for _ in range(4):
            self.portal.scrypt_slots.release()
        self.assertEqual(self.login()[0], "ok")

    def test_lockout_follows_the_address_too(self):
        for i in range(5):
            self.login(user=f"guess{i}", ip="9.9.9.9")
        self.assertEqual(self.login(ip="9.9.9.9")[0], "wait")
        self.assertEqual(self.login(ip="8.8.8.8", at=self.now + 31)[0], "ok")

    def test_recovery_code_logs_in_once(self):
        self.assertEqual(self.login(code=self.codes[0])[0], "ok")
        self.assertEqual(self.login(code=self.codes[0])[0], "denied")

    def test_no_users_means_setup(self):
        empty = auth.Portal(Path(self.tmp.name) / "other", FAST)
        self.assertEqual(empty.login("a", "b", "c", "ip")[0], "setup")

    def test_changing_the_password_ends_open_sessions(self):
        _, _, _, _ = r = self.login()
        token = r[1]
        self.assertIsNotNone(self.portal.session(token, self.now))
        self.portal.users.set_password("ana", "another long password", FAST)
        self.assertIsNone(self.portal.session(token, self.now))

    def test_log_never_holds_secrets(self):
        self.login(pw="wrong password here", code="123456")
        self.login()
        text = (Path(self.tmp.name) / "acceso.log").read_text()
        for secret in ("wrong password here", PW, "123456", self.secret):
            self.assertNotIn(secret, text)
        self.assertIn("login_failed", text)
        self.assertIn("login_ok", text)


class BehindAProxy(unittest.TestCase):
    """The home server: cloudflared on the same computer gives HTTPS and the real client address."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.srv = server.make_server("127.0.0.1", 0, cls.tmp.name, public_host="ai.example.org", behind_proxy=True, scrypt_params=FAST)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.secret, _ = cls.srv.cfg["portal"].users.create("ana", PW, FAST)

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.tmp.cleanup()

    def post(self, body, ip):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/login", json.dumps(body).encode(), {"Host": "ai.example.org", "Content-Type": "application/json", "CF-Connecting-IP": ip}, method="POST")
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, dict(r.headers)
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers)

    def test_cookie_is_secure_and_prefixed_and_hsts_is_sent(self):
        import time

        status, headers = self.post({"user": "ana", "password": PW, "code": auth.totp_code(self.secret, int(time.time() // 30))}, "203.0.113.5")
        self.assertEqual(status, 200)
        cookie = headers["Set-Cookie"]
        self.assertTrue(cookie.startswith("__Host-optimia="))
        for needed in ("Secure", "HttpOnly", "SameSite=Strict", "Path=/"):
            self.assertIn(needed, cookie)
        self.assertNotIn("Domain", cookie)
        self.assertIn("Strict-Transport-Security", headers)

    def test_limits_follow_the_client_address_from_the_tunnel(self):
        for _ in range(5):
            self.post({"user": "x", "password": "wrong password here", "code": "000000"}, "198.51.100.7")
        self.assertEqual(self.post({"user": "y", "password": "wrong password here", "code": "000000"}, "198.51.100.7")[0], 429)
        self.assertEqual(self.post({"user": "z", "password": "wrong password here", "code": "000000"}, "198.51.100.8")[0], 401)


if __name__ == "__main__":
    unittest.main()
