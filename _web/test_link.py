#!/usr/bin/env python3
"""Tests for the portal <-> runner link. Run: python3 -I -m unittest discover -s _web -p 'test_*.py'"""
import os
import socket
import struct
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import consoles  # noqa: E402
import link  # noqa: E402
import runner  # noqa: E402

KEY = bytes.fromhex(link.new_key())


def pair(key_server=KEY, key_client=KEY):
    """A connected server link and client link over a real TCP socket."""
    listener = socket.create_server(("127.0.0.1", 0))
    out = {}

    def accept():
        sock, _ = listener.accept()
        try:
            out["server"] = link.handshake(sock, key_server, server=True, timeout=3)
        except link.LinkError as e:
            out["server_error"] = e

    t = threading.Thread(target=accept)
    t.start()
    sock = socket.create_connection(listener.getsockname())
    try:
        client = link.handshake(sock, key_client, server=False, timeout=3)
    except link.LinkError as e:
        client = e
    t.join()
    listener.close()
    return out.get("server"), client, out.get("server_error")


class Handshake(unittest.TestCase):
    def test_same_key_talks_both_ways(self):
        s, c, err = pair()
        self.assertIsNone(err)
        c.send({"hello": 1})
        self.assertEqual(s.recv(), {"hello": 1})
        s.send({"back": 2})
        self.assertEqual(c.recv(), {"back": 2})

    def test_a_wrong_key_is_refused_on_both_sides(self):
        s, c, err = pair(key_client=bytes.fromhex(link.new_key()))
        self.assertIsNone(s)
        self.assertIsInstance(err, link.LinkError)
        self.assertIsInstance(c, link.LinkError)

    def test_a_fake_portal_cannot_give_orders(self):
        # the runner checks the portal too: a server that does not know the key fails the client
        s, c, err = pair(key_server=bytes.fromhex(link.new_key()))
        self.assertIsInstance(c, link.LinkError)

    def test_someone_who_does_not_speak_the_protocol_is_dropped(self):
        listener = socket.create_server(("127.0.0.1", 0))
        res = {}
        threading.Thread(target=lambda: res.update(e=self._try(listener)), daemon=True).start()
        sock = socket.create_connection(listener.getsockname())
        sock.sendall(b"GET / HTTP/1.1\r\nHost: x\r\n\r\n" + b"x" * 40)
        time.sleep(0.5)
        self.assertIsInstance(res.get("e"), link.LinkError)
        listener.close()

    @staticmethod
    def _try(listener):
        sock, _ = listener.accept()
        try:
            link.handshake(sock, KEY, server=True, timeout=2)
        except link.LinkError as e:
            return e


class Frames(unittest.TestCase):
    def setUp(self):
        self.s, self.c, _ = pair()

    def raw(self, link_obj, obj):
        """The bytes a link would send, without sending them."""
        sent = []
        link_obj.sock = type("S", (), {"sendall": lambda _, b: sent.append(b), "close": lambda _: None})()
        link_obj.send(obj)
        return sent[0]

    def test_a_changed_byte_is_detected(self):
        frame = bytearray(self.raw(self.c, {"op": "create"}))
        frame[14] ^= 1
        self.s.sock = _Feed(bytes(frame))
        with self.assertRaises(link.LinkError):
            self.s.recv()

    def test_a_repeated_frame_is_detected(self):
        frame = self.raw(self.c, {"n": 1})
        self.s.sock = _Feed(frame + frame)
        self.assertEqual(self.s.recv(), {"n": 1})
        with self.assertRaises(link.LinkError):
            self.s.recv()

    def test_a_frame_cannot_be_bounced_back_to_its_sender(self):
        frame = self.raw(self.c, {"n": 1})
        self.c.sock = _Feed(frame)
        with self.assertRaises(link.LinkError):
            self.c.recv()  # same key, but the direction is part of the tag

    def test_oversized_frames_are_refused_before_reading_them(self):
        self.s.sock = _Feed(struct.pack(">IQ", link.MAX_FRAME + 1, 0))
        with self.assertRaises(link.LinkError):
            self.s.recv()


class _Feed:
    def __init__(self, data):
        self.data = data

    def recv(self, n):
        chunk, self.data = self.data[:n], self.data[n:]
        return chunk


class Keys(unittest.TestCase):
    def test_key_file_must_be_private_and_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "runner.key")
            link.write_key(path)
            self.assertEqual(oct(os.stat(path).st_mode & 0o777), "0o600")
            self.assertEqual(len(link.load_key(path)), 32)
            with self.assertRaises(FileExistsError):
                link.write_key(path)
            os.chmod(path, 0o644)
            with self.assertRaises(link.LinkError):
                link.load_key(path)
            os.chmod(path, 0o600)
            with open(path, "w") as f:
                f.write("zz\n")
            with self.assertRaises(link.LinkError):
                link.load_key(path)

    def test_only_private_addresses_are_allowed_without_the_flag(self):
        for ok in ("127.0.0.1", "100.64.0.11", "100.64.0.10", "192.168.1.5", "10.0.0.2"):
            link.check_address(ok)
        for bad in ("8.8.8.8", "0.0.0.0", "example.org", "93.184.216.34"):
            with self.assertRaises(link.LinkError, msg=bad):
                link.check_address(bad)
        link.check_address("8.8.8.8", insecure=True)


class RunnerRules(unittest.TestCase):
    """The runner does only what its allowlist says, whatever the portal asks."""

    def setUp(self):
        self.hub = runner.Hub("127.0.0.1", 0, KEY, log=lambda *a: None)
        self.calls = []

        class Mgr:
            def create(_, *a):
                self.calls.append(a)
                return "abc123abc123"

            def options(_):
                return {"projects": []}

        self.r = runner.Runner(Mgr(), lambda m, p, q, b: (200, {"echo": [m, p, q, b]}), log=lambda *a: None)
        threading.Thread(target=self.r.run, args=("127.0.0.1", self.hub.address[1], KEY), daemon=True).start()
        end = time.time() + 5
        while not self.hub.connected() and time.time() < end:
            time.sleep(0.05)

    def tearDown(self):
        self.r.stop.set()
        self.hub.close()

    def test_an_operation_that_is_not_listed_is_refused(self):
        for op in ("exec", "shell", "run", "eval", "__import__", "close_all"):
            with self.assertRaises(runner.ApiFailure) as cm:
                self.hub.request(op, {"cmd": "id"})
            self.assertEqual(cm.exception.status, 400, op)

    def test_consoles_accounts_and_artifacts_are_refused_even_with_a_manager(self):
        for op in ("options", "list", "create", "close", "attach", "new_account", "login_start", "login_code", "check", "art_state", "art_read"):
            with self.assertRaises(runner.ApiFailure) as cm:
                self.hub.request(op, {"project": "x", "account": "default"})
            self.assertEqual(cm.exception.status, 400, op)
        self.assertEqual(self.calls, [])

    def test_the_editor_call_only_accepts_the_listed_routes(self):
        refused = (("DELETE", "/api/file"), ("GET", "/etc/passwd"), ("GET", "../api/x"), ("GET", "/api/check"),
                   ("POST", "/api/lock"), ("POST", "/api/deploy"), ("POST", "/api/project"), ("POST", "/api/project/delete"),
                   ("POST", "/api/git/remote"), ("POST", "/api/schedules"), ("POST", "/api/schedules/run"),
                   ("POST", "/api/artifacts/publish"), ("POST", "/api/documents/upload"))
        for method, path in refused:
            with self.assertRaises(runner.ApiFailure, msg=path):
                self.hub.request("api", {"method": method, "path": path})
        for method, path in sorted(runner.EDITOR_ROUTES):
            self.assertEqual(self.hub.request("api", {"method": method, "path": path})["status"], 200, path)

    def test_the_runner_survives_a_dropped_link_and_reconnects(self):
        self.hub._drop(self.hub.link)
        end = time.time() + 15
        time.sleep(0.3)
        while time.time() < end:
            try:
                self.assertEqual(self.hub.request("ping")["ok"], True)
                return
            except runner.ApiFailure:
                time.sleep(0.2)
        self.fail("the runner did not reconnect")

    def test_one_runner_at_a_time_and_the_newer_wins(self):
        r2 = runner.Runner(None, lambda *a: (200, {}), log=lambda *a: None)
        t = threading.Thread(target=r2.run, args=("127.0.0.1", self.hub.address[1], KEY), daemon=True)
        t.start()
        time.sleep(1.5)
        self.assertTrue(self.hub.connected())
        r2.stop.set()


if __name__ == "__main__":
    unittest.main()
