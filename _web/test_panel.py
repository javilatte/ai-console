#!/usr/bin/env python3
"""Tests for phase 3: device panel, proposal origin/staleness, ideas. Local temp folder only."""
import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import server  # noqa: E402


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


def with_session(state, method, path, q, body, token, ip):
    """A call as a client makes it: inside a sync session, opened here unless the test brings one."""
    q, body = dict(q or {}), dict(body or {})
    if not path.startswith("/api/sync/session") and not q.get("session_id") and not body.get("session_id"):
        status, opened = server.sync_call(state, "POST", "/api/sync/session", {}, {}, token, ip)
        if status != 200:
            return status, opened
        q["session_id"] = opened["session_id"]
    return server.sync_call(state, method, path, q, body, token, ip)


class Panel(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name).resolve()
        self.remote = base / "remote.git"
        git(base, "init", "-q", "--bare", "-b", "main", str(self.remote))
        seed = base / "seed"
        git(base, "clone", "-q", str(self.remote), str(seed))
        git(seed, "config", "user.email", "t@example.com")
        git(seed, "config", "user.name", "t")
        for rel, content in {".gitignore": "_local/\n_propuestas/\n",
                             "memoria/trabajo/commits.md": "# Commits\n",
                             "proyectos/optimia/plan.md": "# Plan\n\nPaso uno.\n"}.items():
            path = seed / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        git(seed, "add", "-A")
        git(seed, "commit", "-qm", "chore(test): init")
        git(seed, "push", "-q", "origin", "main")
        self.here = base / "here"
        git(base, "clone", "-q", str(self.remote), str(self.here))
        git(self.here, "config", "user.email", "t@example.com")
        git(self.here, "config", "user.name", "t")
        self.saved_root, self.saved_env = server.ROOT, server.GIT_ENV
        server.ROOT = self.here
        self.saved_layer, server.KNOWLEDGE_LAYER = server.KNOWLEDGE_LAYER, self.here  # no product layer unless a test adds one
        server.GIT_ENV = {**server.GIT_ENV, "GIT_ALLOW_PROTOCOL": "file"}
        self.state = server.SyncState(base / "portal")
        self.state.registry.decide("optimia", "personal")
        self.state.registry.decide("interna", "empresa")

    def tearDown(self):
        server.ROOT, server.GIT_ENV = self.saved_root, self.saved_env
        server.KNOWLEDGE_LAYER = self.saved_layer
        self.tmp.cleanup()

    def web(self, method, path, body=None, q=None):
        return server.editor_call(method, path, q or {}, body or {}, self.state)

    def sync(self, method, path, token, body=None):
        return with_session(self.state, method, path, {}, body, token, "127.0.0.1")

    def test_create_device_needs_a_profile_and_shows_the_token_once(self):
        status, data = self.web("POST", "/api/devices/create", {"name": "portatil"})
        self.assertEqual(status, 400, data)  # no silent default
        status, data = self.web("POST", "/api/devices/create", {"name": "portatil", "profile": "propio"})
        self.assertEqual(status, 201, data)
        token = data["token"]
        status, panel = self.web("GET", "/api/devices")
        self.assertEqual(status, 200)
        self.assertNotIn(token, json.dumps(panel))  # shown once, never listed again
        self.assertEqual(panel["devices"][0]["profile"], "propio")
        status, _ = self.sync("GET", "/api/sync/manifest", token)
        self.assertEqual(status, 200)
        # rotate kills the old token and the open session at once
        _, session = self.sync("POST", "/api/sync/session", token, {})
        status, rotated = self.web("POST", "/api/devices/rotate", {"name": "portatil"})
        self.assertEqual(status, 200, rotated)
        status, _ = self.sync("GET", "/api/sync/manifest", token)
        self.assertEqual(status, 401)
        status, _ = server.sync_call(self.state, "GET", "/api/sync/manifest",
                                     {"session_id": session["session_id"]}, {}, rotated["token"], "127.0.0.1")
        self.assertEqual(status, 401)  # the old session is dead too
        # revoke and disable are immediate
        self.web("POST", "/api/devices/revoke", {"name": "portatil"})
        status, _ = self.sync("GET", "/api/sync/manifest", rotated["token"])
        self.assertEqual(status, 401)
        status, panel = self.web("GET", "/api/devices")
        self.assertTrue(panel["devices"][0]["revoked"])
        self.assertTrue(panel["activity"])  # what each device did is visible
        self.assertEqual(panel["projects"]["personal"], ["optimia"])

    def test_the_owner_downloads_the_client_from_the_panel(self):
        status, data = self.web("GET", "/api/devices/client")
        self.assertEqual(status, 200)
        self.assertEqual(data["name"], "cliente.py")
        self.assertIn("class Client", data["content"])
        self.assertEqual(data["sha256"], server.sha(data["content"].encode("utf-8")))

    def test_an_outside_assistants_idea_enters_only_when_applied(self):
        status, made = self.web("POST", "/api/devices/create", {"name": "muse", "profile": "ideas"})
        self.assertEqual((status, made["device"]["scopes"]), (201, []))
        status, idea = self.sync("POST", "/api/sync/ideas", made["token"], {
            "idempotency_key": "m1", "title": "Resumen semanal", "text": "Un correo cada lunes."})
        self.assertEqual(status, 201, idea)
        self.assertEqual(self.web("GET", "/api/ideas")[1]["ideas"], [])
        sets = server.proposals_list(self.state)["sets"]
        self.assertEqual(sets[0]["origin"]["profile"], "ideas")
        status, applied = self.web("POST", "/api/proposals/apply", {"name": sets[0]["name"], "digest": sets[0]["digest"]})
        self.assertEqual(status, 200, applied)
        ideas = self.web("GET", "/api/ideas")[1]["ideas"]
        self.assertEqual((ideas[0]["title"], ideas[0]["origen"]), ("Resumen semanal", "muse (ideas)"))

    def test_project_registry_is_editable_from_the_panel(self):
        status, data = self.web("POST", "/api/projects/decide", {"slug": "nuevo", "scope": "empresa"})
        self.assertEqual((status, data["projects"]["empresa"]), (200, ["interna", "nuevo"]))
        status, data = self.web("POST", "/api/projects/remove", {"slug": "nuevo"})
        self.assertEqual(data["projects"]["empresa"], ["interna"])
        status, _ = self.web("POST", "/api/projects/decide", {"slug": "x", "scope": "comun"})
        self.assertEqual(status, 400)

    def test_proposals_carry_origin_and_stale_warning(self):
        _, work = self.state.devices.create("oficina", "empresa")
        status, data = self.sync("POST", "/api/sync/proposals", work, {
            "idempotency_key": "p1", "title": "Lección", "reason": "aprobada a mano",
            "files": [{"path": "memoria/trabajo/leccion.md", "content": "# Lección\n"}]})
        self.assertEqual(status, 201, data)
        listed = server.proposals_list(self.state)
        entry = listed["sets"][0]
        self.assertEqual((entry["origin"]["device"], entry["origin"]["profile"]), ("oficina", "empresa"))
        self.assertFalse(entry["stale"])
        old = server.proposals_list(self.state, now=int(time.time()) + 15 * 86400)
        self.assertTrue(old["sets"][0]["stale"])
        self.assertGreaterEqual(old["sets"][0]["age_days"], 14)
        status, _ = self.web("POST", "/api/proposals/discard", {"name": data["name"]})
        self.assertEqual(status, 200)
        self.assertEqual(server.proposals_list(self.state)["sets"], [])
        self.assertEqual(server.proposal_meta(self.state), {})

    def test_idea_lifecycle_and_incorporation_is_a_proposal(self):
        _, home = self.state.devices.create("portatil", "propio")
        _, work = self.state.devices.create("oficina", "empresa")
        # company material and unapproved ideas never cross from work
        status, _ = self.sync("POST", "/api/sync/ideas", work, {
            "idempotency_key": "i0", "title": "Interna", "text": "x", "project": "interna"})
        self.assertEqual(status, 403)
        # not even with the old approval flag: that route commits at once, so work goes by proposal
        status, _ = self.sync("POST", "/api/sync/ideas", work, {
            "idempotency_key": "i0c", "title": "Genérica aprobada", "text": "vale en cualquier sitio",
            "approved_generic": True})
        self.assertEqual(status, 403)
        self.assertEqual(self.state.registry.pending(), [])  # "interna" never became a question here
        self.assertFalse((self.here / "ideas").exists())
        status, crossed = self.sync("POST", "/api/sync/proposals", work, {
            "idempotency_key": "i0d", "title": "Idea: Genérica", "files": [
                {"path": "ideas/2026-12-23-generica.md", "content": "---\ntitulo: Genérica\n---\n\nvale\n"}]})
        self.assertEqual(status, 201, crossed)
        self.assertFalse((self.here / "ideas").exists())  # a proposal, unreviewed, not committed
        # unknown project asks before anything is stored
        status, ask = self.sync("POST", "/api/sync/ideas", home, {
            "idempotency_key": "i1", "title": "De un proyecto nuevo", "text": "x", "project": "inventado"})
        self.assertEqual((status, ask["project"]), (409, "inventado"))
        status, idea = self.sync("POST", "/api/sync/ideas", home, {
            "idempotency_key": "i2", "title": "Mapa de deuda visible", "text": "Enseñar la deuda al abrir.",
            "project": "optimia"})
        self.assertEqual(status, 201, idea)
        again_status, again = self.sync("POST", "/api/sync/ideas", home, {
            "idempotency_key": "i2", "title": "Mapa de deuda visible", "text": "Enseñar la deuda al abrir.",
            "project": "optimia"})
        self.assertEqual((again_status, again["path"]), (201, idea["path"]))  # idempotent
        status, listed = self.web("GET", "/api/ideas")
        mine = next(i for i in listed["ideas"] if i["path"] == idea["path"])
        self.assertEqual((mine["estado"], mine["proyecto"]), ("nueva", "optimia"))
        self.web("POST", "/api/ideas/state", {"path": idea["path"], "estado": "aceptada"})
        plan_before = (self.here / "proyectos/optimia/plan.md").read_text()
        status, made = self.web("POST", "/api/ideas/incorporate",
                                {"path": idea["path"], "target": "proyectos/optimia/plan.md"})
        self.assertEqual(status, 201, made)
        self.assertEqual((self.here / "proyectos/optimia/plan.md").read_text(), plan_before)  # untouched
        sets = server.proposals_list(self.state)["sets"]
        self.assertEqual(sets[0]["name"], made["proposal"])
        status, applied = self.web("POST", "/api/proposals/apply",
                                   {"name": made["proposal"], "digest": sets[0]["digest"]})
        self.assertEqual(status, 200, applied)
        self.assertIn("Mapa de deuda visible", (self.here / "proyectos/optimia/plan.md").read_text())
        _, listed = self.web("GET", "/api/ideas")
        mine = next(i for i in listed["ideas"] if i["path"] == idea["path"])
        self.assertEqual(mine["estado"], "incorporada")

    def test_activity_diff_shows_the_batch(self):
        _, home = self.state.devices.create("portatil", "propio")
        _, entry = with_session(self.state, "GET", "/api/sync/file",
                                {"path": "memoria/trabajo/commits.md"}, {}, home, "127.0.0.1")
        status, data = self.sync("POST", "/api/sync/changes", home, {
            "idempotency_key": "c1", "changes": [
                {"path": "memoria/trabajo/commits.md", "base_sha": entry["sha"], "content": "# Commits\n\ndos\n"}]})
        self.assertEqual(status, 200, data)
        status, diff = self.web("GET", "/api/devices/diff",
                                q={"path": "memoria/trabajo/commits.md", "commit": data["commit"]})
        self.assertEqual(status, 200, diff)
        self.assertIn("+dos", diff["diff"])
        status, _ = self.web("GET", "/api/devices/diff", q={"path": "memoria/trabajo/commits.md", "commit": "zz"})
        self.assertEqual(status, 400)


if __name__ == "__main__":
    unittest.main()
