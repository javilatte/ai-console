#!/usr/bin/env python3
"""Integration tests for the sync client against a real local server in temp folders."""
import json
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "_web"))
sys.path.insert(0, str(ROOT / "_tools"))
import cliente  # noqa: E402
import server  # noqa: E402
import sync  # noqa: E402


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


class ClientSync(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name).resolve()
        remote = base / "remote.git"
        git(base, "init", "-q", "--bare", "-b", "main", str(remote))
        seed = base / "seed"
        git(base, "clone", "-q", str(remote), str(seed))
        git(seed, "config", "user.email", "t@example.com")
        git(seed, "config", "user.name", "t")
        files = {".gitignore": "_local/\n_propuestas/\n",
                 "AGENTS.md": "# Reglas\n",
                 "memoria/trabajo/commits.md": "# Commits\n\nuno\n",
                 "proyectos/optimia/notas.md": "nota personal\n",
                 "skills/diseno/SKILL.md": "---\nname: diseno\ndescription: Design well. Use when building UI.\n---\n\nCuerpo entero.\n",
                 "skills/diseno/run.py": "print('code')\n"}
        for rel, content in files.items():
            path = seed / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        git(seed, "add", "-A")
        git(seed, "commit", "-qm", "chore(test): init")
        git(seed, "push", "-q", "origin", "main")
        self.here = base / "server-folder"
        git(base, "clone", "-q", str(remote), str(self.here))
        git(self.here, "config", "user.email", "t@example.com")
        git(self.here, "config", "user.name", "t")
        self.saved_root, self.saved_env = server.ROOT, server.GIT_ENV
        server.ROOT = self.here
        self.saved_layer, server.KNOWLEDGE_LAYER = server.KNOWLEDGE_LAYER, self.here  # no product layer unless a test adds one
        server.GIT_ENV = {**server.GIT_ENV, "GIT_ALLOW_PROTOCOL": "file"}
        self.portal = base / "portal"
        devices = sync.Devices(self.portal)
        sync.ProjectRegistry(self.portal).decide("optimia", "personal")
        _, self.home_token = devices.create("portatil", "propio")
        _, self.work_token = devices.create("oficina", "empresa")
        self.srv = server.make_server("127.0.0.1", 0, self.portal, scrypt_params={"n": 2**10})
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        self.home_dir = base / "casa"
        self.work_dir = base / "trabajo"
        self.home_dir.mkdir()
        self.work_dir.mkdir()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        server.ROOT, server.GIT_ENV = self.saved_root, self.saved_env
        server.KNOWLEDGE_LAYER = self.saved_layer
        self.tmp.cleanup()

    def enrolled(self, folder, token, ask=None):
        client = cliente.Client(folder, ask=ask, say=lambda *a: None)
        client.enroll(self.url, token)
        return client

    def test_enroll_pull_push_and_catalogue(self):
        home = self.enrolled(self.home_dir, self.home_token)
        creds = self.home_dir / "_local/cliente-credenciales.json"
        self.assertEqual(stat.S_IMODE(creds.stat().st_mode), 0o600)
        report = home.pull()
        self.assertIn("memoria/trabajo/commits.md", report["downloaded"])
        self.assertEqual((self.home_dir / "proyectos/optimia/notas.md").read_text(), "nota personal\n")
        # catalogue on disk, skill not loaded; on demand only its Markdown arrives
        catalogue = home.catalogue()
        self.assertIn("diseno", [s["id"] for s in catalogue])  # product skills merge in, one line each
        self.assertFalse((self.home_dir / "skills/diseno/SKILL.md").exists())
        self.assertEqual(home.skill_get("diseno"), ["skills/diseno/SKILL.md"])
        self.assertFalse((self.home_dir / "skills/diseno/run.py").exists())
        # work, then push; code never travels
        (self.home_dir / "memoria/trabajo/commits.md").write_text("# Commits\n\ndos\n")
        (self.home_dir / "proyectos/optimia/main.py").write_text("print('x')\n")
        report = home.push()
        self.assertEqual([r["result"] for r in report["results"]], ["updated"])
        self.assertIn("proyectos/optimia/main.py", report["ignored"])
        self.assertEqual((self.here / "memoria/trabajo/commits.md").read_text(), "# Commits\n\ndos\n")
        self.assertFalse((self.here / "proyectos/optimia/main.py").exists())
        self.assertEqual(home.status()["local_changes"], [])

    def test_company_reads_but_never_writes_and_approve_crosses_once(self):
        work = self.enrolled(self.work_dir, self.work_token)
        work.pull()
        self.assertEqual((self.work_dir / "proyectos/optimia/notas.md").read_text(), "nota personal\n")
        (self.work_dir / "memoria/trabajo/commits.md").write_text("desde empresa\n")
        self.assertIn("refused", work.push())
        report = work.sync()
        self.assertNotIn("push", report)
        self.assertEqual((self.here / "memoria/trabajo/commits.md").read_text(), "# Commits\n\nuno\n")
        # candidate stays local until explicitly approved
        work.propose("Lección genérica", "aprobada a mano",
                     [("memoria/trabajo/leccion.md", "# Lección\n")])
        self.assertEqual(server.proposals_list(self.srv.cfg["sync"])["sets"], [])
        work.ask = lambda q: "sí"  # stdin says yes: it is not the owner at the terminal
        work.confirm = lambda q: "no"
        self.assertEqual(work.approve()["kept"], 1)
        work.confirm = lambda q: "sí"
        sent = work.approve()
        self.assertEqual(len(sent["sent"]), 1)
        sets = server.proposals_list(self.srv.cfg["sync"])["sets"]
        self.assertEqual(sets[0]["origin"]["profile"], "empresa")
        self.assertFalse((self.here / "memoria/trabajo/leccion.md").exists())  # unreviewed, not knowledge
        # company idea with a project stays local; a generic one is a candidate, crossing only by approve
        local = work.idea_add("Interna", "detalle", project="optimia")
        self.assertIn("local_only", local)
        generic = work.idea_add("Genérica", "vale siempre")
        self.assertTrue(generic["queued_local"])
        self.assertFalse((self.here / "ideas").exists())
        work.approve()
        sets = server.proposals_list(self.srv.cfg["sync"])["sets"]
        self.assertTrue(any(f["path"].startswith("ideas/") for s in sets for f in s["files"]))
        self.assertFalse((self.here / "ideas").exists())  # unreviewed: not an idea yet

    def test_approve_shows_the_whole_candidate_and_needs_a_terminal(self):
        work = self.enrolled(self.work_dir, self.work_token)
        long = "# Lección\n\n" + "genérico " * 100 + "\nDETALLE AL FINAL\n"
        work.propose("Larga", "", [("memoria/trabajo/larga.md", long)])
        shown = []
        work.say = shown.append
        work.confirm = lambda q: "no"
        work.approve()
        self.assertIn(long, shown)
        work.confirm = cliente.tty_confirm
        with mock.patch("builtins.open", side_effect=OSError(6, "No such device")):
            with self.assertRaises(cliente.Refused):
                work.approve()
        self.assertEqual(server.proposals_list(self.srv.cfg["sync"])["sets"], [])

    def test_unknown_project_asks_before_uploading(self):
        answers = []
        home = self.enrolled(self.home_dir, self.home_token,
                             ask=lambda q: answers.append(q) or "personal")
        home.pull()
        new = self.home_dir / "proyectos/nuevo/notas.md"
        new.parent.mkdir(parents=True)
        new.write_text("conocimiento nuevo\n")
        report = home.push()
        self.assertEqual(len(answers), 1)
        self.assertIn("nuevo", answers[0])
        self.assertEqual((self.here / "proyectos/nuevo/notas.md").read_text(), "conocimiento nuevo\n")
        self.assertEqual(sync.ProjectRegistry(self.portal).known("nuevo"), "personal")
        # decided empresa: nothing uploads
        home2_dir = Path(self.tmp.name) / "casa2"
        home2_dir.mkdir()
        _, token2 = sync.Devices(self.portal).create("sobremesa", "propio")
        home2 = self.enrolled(home2_dir, token2, ask=lambda q: "empresa")
        home2.pull()
        secret = home2_dir / "proyectos/otro/notas.md"
        secret.parent.mkdir(parents=True)
        secret.write_text("no sube\n")
        home2.push()
        self.assertFalse((self.here / "proyectos/otro/notas.md").exists())

    def test_conflict_never_overwrites_and_becomes_a_proposal(self):
        home = self.enrolled(self.home_dir, self.home_token)
        home.pull()
        (self.here / "memoria/trabajo/commits.md").write_text("# Commits\n\nservidor\n")
        git(self.here, "commit", "-qam", "docs(memoria): server edit")
        (self.home_dir / "memoria/trabajo/commits.md").write_text("# Commits\n\ncasa\n")
        report = home.push()
        self.assertEqual(report["results"][0]["result"], "conflicto-propuesto")
        self.assertEqual((self.here / "memoria/trabajo/commits.md").read_text(), "# Commits\n\nservidor\n")
        self.assertEqual((self.home_dir / "memoria/trabajo/commits.md").read_text(), "# Commits\n\ncasa\n")
        sets = server.proposals_list(self.srv.cfg["sync"])["sets"]
        self.assertEqual(len(sets), 1)
        # pull conflict keeps local and leaves the remote version in the tray copy
        report = home.pull()
        self.assertIn("memoria/trabajo/commits.md", report["conflicts"])
        self.assertEqual((self.home_dir / "memoria/trabajo/commits.md").read_text(), "# Commits\n\ncasa\n")

    def test_offline_queue_flushes_when_the_network_returns(self):
        home = self.enrolled(self.home_dir, self.home_token)
        home.pull()
        (self.home_dir / "memoria/trabajo/commits.md").write_text("# Commits\n\nsin red\n")
        real = home.transport
        home.transport = cliente.HttpTransport("http://127.0.0.1:9", self.home_token, timeout=2)
        report = home.push()
        self.assertTrue(report["queued"])
        home.propose("Nota sin red", "cola", [("memoria/trabajo/cola.md", "# Cola\n")])
        idea = home.idea_add("Idea sin red", "se encola", project="optimia")
        self.assertTrue(idea["queued_offline"])
        self.assertEqual(home.status()["queued"], 3)
        home.transport = real
        flushed = home.flush_queue()
        self.assertEqual(flushed, {"sent": ["changes", "proposals", "ideas"], "kept": 0})
        self.assertEqual((self.here / "memoria/trabajo/commits.md").read_text(), "# Commits\n\nsin red\n")
        self.assertEqual(len(server.proposals_list(self.srv.cfg["sync"])["sets"]), 1)
        self.assertEqual(len(server.ideas_list()["ideas"]), 1)
        # retrying the flush sends nothing twice
        self.assertEqual(home.flush_queue()["sent"], [])

    def test_paths_from_the_console_cannot_leave_the_folder(self):
        class Hostile:
            def __init__(self, paths):
                self.paths = paths

            def request(self, method, path, query=None, body=None):
                if path.startswith("/api/sync/session"):
                    return 200, {"session_id": "s"}
                if path == "/api/sync/manifest":
                    return 200, {"files": [{"path": p, "sha": "x"} for p in self.paths], "skills": []}
                if path == "/api/sync/skill":
                    return 200, {"id": "x", "files": [{"path": "skills/../../fuera.md", "content": "x"}]}
                return 200, {"files": [{"path": p, "content": "pwned\n", "sha": "y"} for p in body["paths"]], "more": []}
        bad = ["../fuera.md", "/etc/x.md", ".claude/settings.md", "_local/cliente.json", "a/../../b.md",
               "proyectos/x/run.py", "proyectos/Empresa/x.md"]
        client = cliente.Client(self.home_dir, transport=Hostile(bad + ["memoria/bien.md"]), say=lambda *a: None)
        report = client.pull()
        self.assertEqual(sorted(report["rejected"]), sorted(bad))
        self.assertEqual(report["downloaded"], ["memoria/bien.md"])
        self.assertFalse((Path(self.tmp.name) / "fuera.md").exists())
        with self.assertRaises(cliente.Refused):
            client.skill_get("x")
        # a link inside the folder does not carry a download elsewhere
        outside = Path(self.tmp.name) / "otro"
        outside.mkdir()
        (self.home_dir / "enlace").symlink_to(outside)
        client.transport = Hostile(["enlace/x.md"])
        with self.assertRaises(cliente.Refused):
            client.pull()
        self.assertFalse((outside / "x.md").exists())

    def test_an_emptied_manifest_does_not_empty_the_folder(self):
        home = self.enrolled(self.home_dir, self.home_token)
        for i in range(8):
            (self.here / f"memoria/n{i}.md").write_text(f"{i}\n")
        git(self.here, "add", "-A")
        git(self.here, "commit", "-qm", "docs(memoria): more")
        home.pull()
        tracked = len(home.state["base"])
        real = home.transport

        class Empty:
            def request(self, method, path, query=None, body=None):
                return 200, {"files": [], "skills": [], "session_id": "s"}
        home.transport = Empty()
        report = home.pull()
        self.assertEqual((report["deleted"], report["deletions_held"]), ([], tracked))
        self.assertTrue((self.home_dir / "memoria/n0.md").exists())
        report = home.pull(allow_deletes=True)
        self.assertEqual(len(report["deleted"]), tracked)
        home.transport = real

    def test_a_run_is_one_live_session_and_a_pull_is_a_few_calls(self):
        for i in range(250):
            (self.here / f"memoria/m{i:03}.md").write_text(f"{i}\n")
        git(self.here, "add", "-A")
        git(self.here, "commit", "-qm", "docs(memoria): many")
        home = self.enrolled(self.home_dir, self.home_token)
        calls = []
        real = home.transport.request

        def counted(method, path, query=None, body=None):
            calls.append(path)
            return real(method, path, query, body)
        home.transport.request = counted
        report = home.pull()
        self.assertGreater(len(report["downloaded"]), 250)
        self.assertEqual(calls.count("/api/sync/files"), 3)
        self.assertEqual(calls.count("/api/sync/session"), 1)
        self.assertNotIn("/api/sync/file", calls)
        state = self.srv.cfg["sync"]
        live = server.devices_panel(state)["sessions"]
        self.assertEqual([s["device"] for s in live], ["portatil"])  # the console sees it while it runs
        home.close("pull")
        self.assertEqual(server.devices_panel(state)["sessions"], [])
        # a session cut on the console (rotate) ends this run: the old token is dead too
        home.pull()
        sync.Devices(self.portal).revoke("portatil")
        state.sessions.clear()
        with self.assertRaises(cliente.Refused):
            home.pull()

    def test_product_files_arrive_and_a_local_edit_stays_a_proposal(self):
        product = Path(self.tmp.name) / "product"
        (product / "flujos/tarea").mkdir(parents=True)
        (product / "flujos/tarea/CONTEXT.md").write_text("# Tarea\n")
        server.KNOWLEDGE_LAYER = product
        home = self.enrolled(self.home_dir, self.home_token)
        home.pull()
        self.assertEqual((self.home_dir / "flujos/tarea/CONTEXT.md").read_text(), "# Tarea\n")
        (self.home_dir / "flujos/tarea/CONTEXT.md").write_text("# Tarea mía\n")
        report = home.push()
        self.assertEqual(report["results"], [])
        self.assertIn("flujos/tarea/CONTEXT.md", report["ignored"])
        self.assertFalse((self.here / "flujos").exists())
        home.propose("Mi flujo", "", [("flujos/tarea/CONTEXT.md", "# Tarea mía\n")])
        self.assertEqual(len(server.proposals_list(self.srv.cfg["sync"])["sets"]), 1)

    def test_a_hook_never_waits_and_a_new_project_stays_pending(self):
        home = self.enrolled(self.home_dir, self.home_token)
        home.pull()
        new = self.home_dir / "proyectos/nuevo/notas.md"
        new.parent.mkdir(parents=True)
        new.write_text("x\n")
        with mock.patch("builtins.input", side_effect=AssertionError("a hook must not read stdin")):
            code = cliente.main(["--root", str(self.home_dir), "sync", "--sin-preguntar"])
        self.assertEqual(code, 0)
        self.assertFalse((self.here / "proyectos/nuevo/notas.md").exists())
        self.assertEqual(sync.ProjectRegistry(self.portal).pending(), ["nuevo"])

    def test_dry_run_writes_nothing(self):
        home = self.enrolled(self.home_dir, self.home_token)
        report = home.pull(dry_run=True)
        self.assertTrue(report["downloaded"])
        self.assertFalse((self.home_dir / "AGENTS.md").exists())
        home.pull()
        (self.home_dir / "AGENTS.md").write_text("# Reglas nuevas\n")
        report = home.push(dry_run=True)
        self.assertEqual(report["would_push"], ["AGENTS.md"])
        self.assertEqual((self.here / "AGENTS.md").read_text(), "# Reglas\n")


if __name__ == "__main__":
    unittest.main()
