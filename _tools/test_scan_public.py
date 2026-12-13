import importlib.util
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("scan_public", Path(__file__).with_name("scan-public.py"))
sp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sp)


class ScanPublicTest(unittest.TestCase):
    def run_scan(self, files, deny=None):
        with tempfile.TemporaryDirectory() as d:
            for name, text in files.items():
                p = Path(d, name)
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(text)
            rules = {}
            if deny:
                f = Path(d, "deny.txt")
                f.write_text(deny)
                rules = sp.load_deny(f)
                f.unlink()
            return [(n, rule) for n, _, rule, _ in sp.scan(d, rules)]

    def test_a_real_email_is_found_but_examples_and_clone_addresses_are_not(self):
        hits = self.run_scan({"a.md": "write to ana@empresa.es\nmail you@example.com\ngit clone git@github.com:x/y.git\n"})
        self.assertEqual(hits, [("a.md", "email")])

    def test_private_tailscale_and_home_addresses_are_found(self):
        hits = self.run_scan({"a.txt": "ssh 192.168.7.5\nlisten 100.100.7.7\ncd /home/maria/work\n8.8.8.8\n"})
        self.assertEqual(sorted(r for _, r in hits), ["home-folder", "lan-ip", "tailscale-ip"])

    def test_example_addresses_and_placeholder_users_are_allowed(self):
        hits = self.run_scan({"a.md": "100.64.0.10 192.168.1.20 10.0.0.2 /home/you/x /home/ana/x"})
        self.assertEqual(hits, [])

    def test_the_owners_words_come_from_the_deny_list_not_from_the_tool(self):
        self.assertEqual(self.run_scan({"a.md": "hola Zorgon"}), [])
        self.assertEqual(self.run_scan({"a.md": "hola Zorgon"}, deny="# mine\nzorgon\n"), [("a.md", "deny:zorgon")])

    def test_binaries_and_git_are_not_read(self):
        self.assertEqual(self.run_scan({"x.png": "ana@empresa.es", ".git/config": "ana@empresa.es"}), [])

    def test_ignored_paths_are_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "third").mkdir()
            Path(d, "third", "a.md").write_text("ana@empresa.es")
            self.assertEqual(sp.scan(d, {}, ["third/*"]), [])
            self.assertEqual(len(sp.scan(d, {})), 1)

    def test_the_exit_code_tells_whether_something_was_found(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "a.md").write_text("fine")
            self.assertEqual(sp.main([d, "--deny", str(Path(d, "none"))]), 0)
            Path(d, "a.md").write_text("ana@empresa.es")
            self.assertEqual(sp.main([d, "--deny", str(Path(d, "none"))]), 1)


if __name__ == "__main__":
    unittest.main()
