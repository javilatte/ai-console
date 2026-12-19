#!/usr/bin/env python3
"""Tests for Git in the editor: pull before editing, commit and push on saving, stop on a clash.
Two clones of one bare remote play two computers. Run: python3 -I -m unittest discover -s _web -p 'test_*.py'"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import server  # noqa: E402


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


class GitSync(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name).resolve()
        self.remote = base / "remote.git"
        git(base, "init", "-q", "--bare", "-b", "main", str(self.remote))
        seed = base / "seed"
        git(base, "clone", "-q", str(self.remote), str(seed))
        self.configure(seed)
        (seed / "memoria").mkdir()
        (seed / "memoria" / "a.md").write_text("# A\n\nuno\n")
        (seed / ".gitignore").write_text("_local/\n_propuestas/\n")
        git(seed, "add", "-A")
        git(seed, "commit", "-qm", "chore(test): init")
        git(seed, "push", "-q", "origin", "main")
        self.here, self.other = base / "here", base / "other"
        for d in (self.here, self.other):
            git(base, "clone", "-q", str(self.remote), str(d))
            self.configure(d)
        self.saved_root, self.saved_env = server.ROOT, server.GIT_ENV
        server.ROOT = self.here
        server.GIT_ENV = {**server.GIT_ENV, "GIT_ALLOW_PROTOCOL": "file"}  # the test remote is a local folder

    def tearDown(self):
        server.ROOT, server.GIT_ENV = self.saved_root, self.saved_env
        self.tmp.cleanup()

    @staticmethod
    def configure(d):
        git(d, "config", "user.email", "t@example.com")
        git(d, "config", "user.name", "t")

    def api(self, method, path, q=None, body=None):
        return server.editor_call(method, path, q or {}, body or {})

    def save(self, rel, content):
        _, f = self.api("GET", "/api/file", {"path": rel})
        return self.api("PUT", "/api/file", body={"path": rel, "content": content, "base": f["sha"]})

    def other_commits(self, rel, content, message="docs(memoria): edit elsewhere"):
        (self.other / rel).write_text(content)
        git(self.other, "commit", "-qam", message)
        git(self.other, "push", "-q", "origin", "main")

    def test_saving_commits_only_that_file_and_pushes_it(self):
        (self.here / "memoria" / "b.md").write_text("lying around\n")
        s, r = self.save("memoria/a.md", "# A\n\ndos\n")
        self.assertEqual(s, 200, r)
        self.assertTrue(r["committed"])
        self.assertTrue(r["git"]["pushed"])
        self.assertEqual(git(self.here, "log", "-1", "--format=%s"), "docs(memoria): update a.md")
        self.assertEqual(git(self.here, "show", "--name-only", "--format=", "HEAD"), "memoria/a.md")
        self.assertIn("memoria/b.md", git(self.here, "status", "--porcelain"))  # untouched, not committed
        git(self.other, "pull", "-q")
        self.assertEqual((self.other / "memoria" / "a.md").read_text(), "# A\n\ndos\n")

    def test_saving_the_same_content_makes_no_commit(self):
        head = git(self.here, "rev-parse", "HEAD")
        s, r = self.save("memoria/a.md", "# A\n\nuno\n")
        self.assertEqual((s, r["committed"]), (200, False))
        self.assertEqual(git(self.here, "rev-parse", "HEAD"), head)

    def test_pull_brings_what_another_computer_saved(self):
        self.other_commits("memoria/a.md", "# A\n\ndesde el otro\n")
        s, r = self.api("POST", "/api/git/pull")
        self.assertEqual((s, r["behind"], r["offline"]), (200, 0, False))
        self.assertEqual((self.here / "memoria" / "a.md").read_text(), "# A\n\ndesde el otro\n")

    def test_a_save_on_an_old_copy_stops_instead_of_overwriting(self):
        _, f = self.api("GET", "/api/file", {"path": "memoria/a.md"})
        self.other_commits("memoria/a.md", "# A\n\ndesde el otro\n")
        s, r = self.api("PUT", "/api/file", body={"path": "memoria/a.md", "content": "# A\n\nmío\n", "base": f["sha"]})
        self.assertEqual(s, 409, r)  # the pull changed the file under the open editor: its hash no longer matches
        self.assertEqual((self.here / "memoria" / "a.md").read_text(), "# A\n\ndesde el otro\n")
        git(self.other, "pull", "-q")
        self.assertEqual((self.other / "memoria" / "a.md").read_text(), "# A\n\ndesde el otro\n")

    def test_a_clash_of_commits_is_reported_and_undone_never_resolved(self):
        (self.here / "memoria" / "a.md").write_text("# A\n\naquí\n")
        git(self.here, "commit", "-qam", "docs(memoria): edit here")
        mine = git(self.here, "rev-parse", "HEAD")
        self.other_commits("memoria/a.md", "# A\n\nallí\n")
        s, r = self.api("POST", "/api/git/pull")
        self.assertEqual(s, 409, r)
        self.assertTrue(r["conflict"])
        self.assertEqual(r["files"], ["memoria/a.md"])
        self.assertEqual(git(self.here, "rev-parse", "HEAD"), mine)  # the rebase was undone
        self.assertEqual((self.here / "memoria" / "a.md").read_text(), "# A\n\naquí\n")
        self.assertFalse(server.git_status()["stuck"])
        s, r = self.save("memoria/a.md", "# A\n\notra vez\n")
        self.assertEqual(s, 409, r)  # saving also stops while the clash is there
        self.assertEqual((self.here / "memoria" / "a.md").read_text(), "# A\n\naquí\n")

    def test_uncommitted_changes_and_incoming_ones_are_not_mixed(self):
        (self.here / "memoria" / "a.md").write_text("# A\n\na medias\n")
        self.other_commits("memoria/a.md", "# A\n\nallí\n")
        s, r = self.api("POST", "/api/git/pull")
        self.assertEqual(s, 409, r)
        self.assertEqual(r["files"], ["memoria/a.md"])
        self.assertEqual((self.here / "memoria" / "a.md").read_text(), "# A\n\na medias\n")

    def test_without_a_connection_the_save_stays_here_and_says_so(self):
        git(self.here, "remote", "set-url", "origin", str(Path(self.tmp.name) / "gone.git"))
        s, r = self.save("memoria/a.md", "# A\n\nsin red\n")
        self.assertEqual(s, 200, r)
        self.assertTrue(r["committed"])
        self.assertFalse(r["git"]["pushed"])
        self.assertTrue(r["git"]["pushError"])
        self.assertEqual((self.here / "memoria" / "a.md").read_text(), "# A\n\nsin red\n")

    def test_create_delete_and_proposals_are_committed_too(self):
        s, r = self.api("POST", "/api/new", body={"path": "memoria/nueva.md", "content": "# N\n"})
        self.assertEqual((s, r["committed"]), (201, True), r)
        self.assertEqual(git(self.here, "log", "-1", "--format=%s"), "docs(memoria): add nueva.md")
        s, r = self.api("POST", "/api/delete", body={"path": "memoria/nueva.md"})
        self.assertEqual((s, r["committed"]), (200, True), r)
        self.assertEqual(git(self.here, "log", "-1", "--format=%s"), "docs(memoria): remove nueva.md")
        prop = self.here / "_propuestas" / "idea" / "proyectos" / "x" / "PROYECTO.md"
        prop.parent.mkdir(parents=True)
        prop.write_text("# X\n")
        _, listed = self.api("GET", "/api/proposals")
        digest = listed["sets"][0]["digest"]
        s, r = self.api("POST", "/api/proposals/apply", body={"name": "idea", "digest": digest})
        self.assertEqual((s, r["committed"]), (200, True), r)
        self.assertEqual(git(self.here, "log", "-1", "--format=%s"), "docs(proyectos): apply PROYECTO.md")
        git(self.other, "pull", "-q")
        self.assertEqual((self.other / "proyectos" / "x" / "PROYECTO.md").read_text(), "# X\n")

    def test_commit_messages_follow_the_rules(self):
        for paths, verb in ((["memoria/a.md"], "update"), (["AGENTS.md"], "update"), (["proyectos/x/a.md", "memoria/b.md"], "apply"), (["_x/Ñ.md"], "add")):
            msg = server.commit_message(paths, verb)
            self.assertRegex(msg, server.COMMIT_RE, msg)
            self.assertNotRegex(msg, server.AI_TRAILER_RE)


if __name__ == "__main__":
    unittest.main()
