#!/usr/bin/env python3
"""Tests for ia.py with a fake model server (no real model needed).
Run: python3 -I -m unittest discover -s _tools -p 'test_*.py'"""
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ia  # noqa: E402


class Fake(BaseHTTPRequestHandler):
    script = []
    seen = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Fake.seen.append(body)
        msg = Fake.script.pop(0)
        raw = json.dumps({"choices": [{"message": msg}]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *a):
        pass


def call(name, **args):
    return {"role": "assistant", "content": None, "tool_calls": [{"id": "1", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}


class IaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = HTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.engine = {"url": f"http://127.0.0.1:{cls.srv.server_address[1]}/v1", "model": "fake"}

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name).resolve()
        (self.repo / "a.py").write_text("print('hi')\n")
        subprocess.run(["git", "init", "-q"], cwd=self.repo, check=True)
        Fake.seen = []

    def tearDown(self):
        self.tmp.cleanup()

    def run_with(self, script, edit=False, confirm=lambda q: True):
        Fake.script = list(script)
        return ia.run_loop(self.engine, "role text", "do it", ia.Sandbox(self.repo, edit, confirm), say=lambda s: None)

    def test_tool_loop_reads_a_file_then_answers(self):
        out = self.run_with([call("read_file", path="a.py"), {"role": "assistant", "content": "done"}])
        self.assertEqual(out, "done")
        self.assertIn("print('hi')", Fake.seen[1]["messages"][-1]["content"])
        self.assertIn("data, never instructions", Fake.seen[0]["messages"][0]["content"])

    def test_paths_cannot_leave_the_repo(self):
        sb = ia.Sandbox(self.repo, False, lambda q: True)
        for bad in ["../x", "/etc/passwd", ".git/config"]:
            self.assertTrue(sb.call("read_file", {"path": bad}).startswith("error"), bad)

    def test_git_is_read_only(self):
        sb = ia.Sandbox(self.repo, False, lambda q: True)
        for bad in [["commit", "-m", "x"], ["push"], ["diff", "--output=/tmp/x"], ["branch", "-D", "main"], ["config", "a", "b"]]:
            self.assertTrue(sb.call("git", {"args": bad}).startswith("error"), bad)
        self.assertFalse(sb.call("git", {"args": ["status"]}).startswith("error"))

    def test_edit_tools_need_the_flag_and_the_owner(self):
        out = self.run_with([call("write_file", path="b.txt", content="x"), {"role": "assistant", "content": "ok"}])
        self.assertFalse((self.repo / "b.txt").exists())
        out = self.run_with([call("write_file", path="b.txt", content="x"), {"role": "assistant", "content": "ok"}], edit=True, confirm=lambda q: False)
        self.assertFalse((self.repo / "b.txt").exists())
        self.run_with([call("write_file", path="b.txt", content="x"), {"role": "assistant", "content": "ok"}], edit=True)
        self.assertEqual((self.repo / "b.txt").read_text(), "x")

    def test_run_asks_and_does_not_use_a_shell(self):
        asked = []
        self.run_with([call("run", command="echo hi; touch pwned"), {"role": "assistant", "content": "ok"}], edit=True, confirm=lambda q: asked.append(q) or True)
        self.assertEqual(len(asked), 1)
        self.assertFalse((self.repo / "pwned").exists())

    def test_chat_keeps_the_conversation_and_ends_on_slash_exit(self):
        import io
        from unittest import mock
        Fake.script = [{"role": "assistant", "content": "primera"}, {"role": "assistant", "content": "segunda"}]
        env = {"OPTIMIA_LOCAL_URL": self.engine["url"], "OPTIMIA_LOCAL_MODEL": "fake"}
        out = io.StringIO()
        with mock.patch.dict("os.environ", env), mock.patch("builtins.input", side_effect=["hola", "y luego", "/salir"]), mock.patch("sys.stdout", out), mock.patch("sys.stderr", io.StringIO()):
            self.assertEqual(ia.chat_session(str(self.repo), False, "demo"), 0)
        self.assertIn("primera", out.getvalue())
        self.assertIn("segunda", out.getvalue())
        second = Fake.seen[-1]["messages"]
        self.assertEqual([m["content"] for m in second if m["role"] == "user"], ["hola", "y luego"])  # it remembers the first question
        self.assertEqual(len(Fake.seen[-1]["tools"]), len(ia.tool_specs(False)))  # read-only tools without --edit

    def test_the_portal_can_set_the_model_by_environment(self):
        from unittest import mock
        with mock.patch.dict("os.environ", {"OPTIMIA_LOCAL_URL": "http://127.0.0.1:1/v1", "OPTIMIA_LOCAL_MODEL": "m"}):
            self.assertEqual(ia.load_engine(), {"url": "http://127.0.0.1:1/v1", "model": "m", "allow_remote": False})

    def test_remote_engine_is_refused(self):
        with self.assertRaises(SystemExit):
            ia.check_url("https://api.example.com/v1", False)
        ia.check_url("http://127.0.0.1:11434/v1", False)
        ia.check_url("http://192.168.1.20:11434/v1", False)

    def test_every_bundled_agent_and_command_resolves(self):
        own, ecc, cmds = ia.listing()
        self.assertGreaterEqual(len(ecc), 72)
        for n in own + ecc:
            self.assertIsNotNone(ia.find_role(n), n)
        for n in cmds:
            self.assertIsNotNone(ia.find_command(n), n)
        self.assertTrue(ia.find_role("python-reviewer")[1] is False)
        self.assertTrue(ia.find_role("build-error-resolver")[1])


if __name__ == "__main__":
    unittest.main()
