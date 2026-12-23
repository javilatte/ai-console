#!/usr/bin/env python3
"""Integration tests for the sync API: a temp folder with a bare remote plays the server,
device tokens play home and work. Run: python3 -I -m unittest discover -s _web -p 'test_*.py'"""
import json
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import server  # noqa: E402
import sync  # noqa: E402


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


class SyncApi(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name).resolve()
        self.remote = base / "remote.git"
        git(base, "init", "-q", "--bare", "-b", "main", str(self.remote))
        seed = base / "seed"
        git(base, "clone", "-q", str(self.remote), str(seed))
        git(seed, "config", "user.email", "t@example.com")
        git(seed, "config", "user.name", "t")
        files = {
            ".gitignore": "_local/\n_propuestas/\n",
            "AGENTS.md": "# Reglas\n",
            "memoria/trabajo/commits.md": "# Commits\n\nuno\n",
            "proyectos/optimia/PROYECTO.md": "# Optimia\n",
            "proyectos/optimia/notas.md": "nota personal\n",
            "proyectos/empresa/secreto.md": "interno\n",
            "skills/diseno/SKILL.md": "---\nname: diseno\ndescription: Design things well. Use when building an interface.\n---\n\n# Diseño\n\nCuerpo entero de la skill.\n",
            "skills/diseno/referencia.md": "referencia\n",
            "skills/diseno/run.py": "print('code')\n",
            "skills/ecc/SOURCE.md": "third party\n",
            "skills/ecc/ACTIVAS": "ajena\n",
            "skills/ecc/ajena/SKILL.md": "---\nname: ajena\ndescription: A third-party skill. Use when testing.\n---\n\nAjena entera.\n",
            "skills/ecc/otra/SKILL.md": "---\nname: otra\ndescription: Another third-party skill.\n---\n\nOtra entera.\n",
        }
        for rel, content in files.items():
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
        _, self.home = self.state.devices.create("portatil", "propio")
        _, self.work = self.state.devices.create("oficina", "empresa")

    def tearDown(self):
        server.ROOT, server.GIT_ENV = self.saved_root, self.saved_env
        server.KNOWLEDGE_LAYER = self.saved_layer
        self.tmp.cleanup()

    def api(self, method, path, token, q=None, body=None, ip="127.0.0.1"):
        return with_session(self.state, method, path, q, body, token, ip)

    def manifest(self, token):
        status, data = self.api("GET", "/api/sync/manifest", token)
        self.assertEqual(status, 200, data)
        return data

    def test_session_manifest_and_download(self):
        status, session = self.api("POST", "/api/sync/session", self.home,
                                   body={"client_version": "test/1", "scopes": ["comun", "personal"]})
        self.assertEqual(status, 200, session)
        self.assertEqual(session["profile"], "propio")
        self.assertEqual(session["scopes"], ["comun", "personal"])
        data = self.manifest(self.home)
        paths = [f["path"] for f in data["files"]]
        self.assertIn("memoria/trabajo/commits.md", paths)
        self.assertIn("proyectos/optimia/notas.md", paths)
        self.assertNotIn("proyectos/empresa/secreto.md", paths)
        entry = next(f for f in data["files"] if f["path"] == "memoria/trabajo/commits.md")
        self.assertEqual(entry["scope"], "comun")
        status, got = self.api("GET", "/api/sync/file", self.home,
                               q={"path": "memoria/trabajo/commits.md", "session_id": session["session_id"]})
        self.assertEqual((status, got["content"], got["sha"]), (200, "# Commits\n\nuno\n", entry["sha"]))
        status, ended = self.api("POST", "/api/sync/session/end", self.home,
                                 body={"session_id": session["session_id"], "summary": "ok"})
        self.assertEqual((status, ended["closed"]), (200, True))

    def test_skills_catalogue_is_light_and_the_skill_loads_on_demand(self):
        data = self.manifest(self.work)
        paths = [f["path"] for f in data["files"]]
        self.assertFalse(any(p.startswith("skills/") for p in paths), paths)  # no flood of SKILL.md
        catalogue = {s["id"]: s for s in data["skills"]}
        self.assertIn("diseno", catalogue)
        self.assertIn("ecc/ajena", catalogue)
        self.assertIn("ecc/otra", catalogue)
        self.assertTrue(catalogue["ecc/ajena"]["third_party"])
        self.assertTrue(catalogue["ecc/ajena"]["active"])
        self.assertFalse(catalogue["ecc/otra"]["active"])
        self.assertIn("Use when building an interface", catalogue["diseno"]["when"])
        self.assertNotIn("Cuerpo entero", json.dumps(data))  # known, not loaded
        status, skill = self.api("GET", "/api/sync/skill", self.work, q={"id": "diseno"})
        self.assertEqual(status, 200, skill)
        self.assertEqual([f["path"] for f in skill["files"]],
                         ["skills/diseno/SKILL.md", "skills/diseno/referencia.md"])
        self.assertIn("Cuerpo entero", skill["files"][0]["content"])
        self.assertNotIn("run.py", json.dumps(skill))  # a skill's scripts are code; code does not travel
        status, _ = self.api("GET", "/api/sync/skill", self.work, q={"id": "../_web"})
        self.assertEqual(status, 404)

    def test_company_reads_personal_but_writes_nothing(self):
        data = self.manifest(self.work)
        self.assertIn("proyectos/optimia/notas.md", [f["path"] for f in data["files"]])
        status, got = self.api("GET", "/api/sync/file", self.work, q={"path": "proyectos/optimia/notas.md"})
        self.assertEqual((status, got["content"]), (200, "nota personal\n"))
        _, entry = self.api("GET", "/api/sync/file", self.home, q={"path": "proyectos/optimia/notas.md"})
        status, denied = self.api("POST", "/api/sync/changes", self.work, body={
            "idempotency_key": "w1",
            "changes": [{"path": "proyectos/optimia/notas.md", "base_sha": entry["sha"], "content": "desde empresa\n"}]})
        self.assertEqual(status, 403, denied)
        self.assertEqual((self.here / "proyectos/optimia/notas.md").read_text(), "nota personal\n")

    def test_upload_commits_once_and_retry_is_idempotent(self):
        _, entry = self.api("GET", "/api/sync/file", self.home, q={"path": "memoria/trabajo/commits.md"})
        body = {"idempotency_key": "lote-1", "changes": [
            {"path": "memoria/trabajo/commits.md", "base_sha": entry["sha"], "content": "# Commits\n\ndos\n"},
            {"path": "memoria/trabajo/nueva.md", "base_sha": None, "content": "# Nueva\n"}]}
        status, data = self.api("POST", "/api/sync/changes", self.home, body=body)
        self.assertEqual(status, 200, data)
        self.assertTrue(data["committed"])
        self.assertEqual([r["result"] for r in data["results"]], ["updated", "created"])
        head = git(self.here, "rev-parse", "HEAD")
        self.assertEqual(data["commit"], head)
        self.assertEqual(git(self.here, "show", "--name-only", "--format=", "HEAD").splitlines(),
                         ["memoria/trabajo/commits.md", "memoria/trabajo/nueva.md"])
        status, again = self.api("POST", "/api/sync/changes", self.home, body=body)
        self.assertEqual((status, again), (200, data))
        self.assertEqual(git(self.here, "rev-parse", "HEAD"), head)  # no second commit
        changed = {**body, "changes": [dict(body["changes"][0], content="otro\n")]}
        status, _ = self.api("POST", "/api/sync/changes", self.home, body=changed)
        self.assertEqual(status, 409)  # same key, different batch

    def test_conflict_never_overwrites_and_unknown_project_asks(self):
        _, entry = self.api("GET", "/api/sync/file", self.home, q={"path": "memoria/trabajo/commits.md"})
        (self.here / "memoria/trabajo/commits.md").write_text("# Commits\n\nen el servidor\n")
        git(self.here, "commit", "-qam", "docs(memoria): edit on the server")
        status, data = self.api("POST", "/api/sync/changes", self.home, body={
            "idempotency_key": "conflicto",
            "changes": [{"path": "memoria/trabajo/commits.md", "base_sha": entry["sha"], "content": "mío\n"}]})
        self.assertEqual(status, 409, data)
        self.assertEqual(data["results"][0]["result"], "conflict")
        self.assertEqual((self.here / "memoria/trabajo/commits.md").read_text(), "# Commits\n\nen el servidor\n")
        status, data = self.api("POST", "/api/sync/changes", self.home, body={
            "idempotency_key": "nuevo-proyecto",
            "changes": [{"path": "proyectos/inventado/notas.md", "base_sha": None, "content": "x\n"}]})
        self.assertEqual(status, 409, data)
        self.assertEqual(data["results"][0]["result"], "ask")
        self.assertFalse((self.here / "proyectos/inventado/notas.md").exists())
        self.assertEqual(self.state.registry.pending(), ["inventado"])

    def test_empresa_secret_and_code_are_refused_before_writing(self):
        for key, change, want in (
                ("e1", {"path": "proyectos/empresa/secreto.md", "base_sha": None, "content": "x\n"}, 403),
                ("e2", {"path": "proyectos/optimia/main.py", "base_sha": None, "content": "x\n"}, 403),
                ("e3", {"path": "memoria/trabajo/clave.md", "base_sha": None,
                        "content": "to" + "ken = " + "a" * 16 + "\n"}, 422)):
            status, data = self.api("POST", "/api/sync/changes", self.home,
                                    body={"idempotency_key": key, "changes": [change]})
            self.assertEqual(status, want, data)
        self.assertFalse((self.here / "memoria/trabajo/clave.md").exists())
        status, _ = self.api("GET", "/api/sync/file", self.home, q={"path": "proyectos/empresa/secreto.md"})
        self.assertEqual(status, 403)
        # A scope the device does not hold answers like a file that does not exist.
        _, comun_only = self.state.devices.create("solo-comun", "propio", scopes=["comun"])
        for rel in ("proyectos/optimia/notas.md", "proyectos/optimia/no-esta.md"):
            status, _ = self.api("GET", "/api/sync/file", comun_only, q={"path": rel})
            self.assertEqual(status, 404, rel)

    def test_company_device_never_names_a_work_project_here(self):
        for route, body in (
                ("/api/sync/changes", {"changes": [{"path": "proyectos/cliente-acme/notas.md", "base_sha": None, "content": "x\n"}]}),
                ("/api/sync/ideas", {"title": "t", "text": "x", "project": "cliente-beta"}),
                ("/api/sync/proposals", {"title": "t", "files": [{"path": "proyectos/cliente-gamma/x.md", "content": "x\n"}]})):
            status, data = self.api("POST", route, self.work, body={"idempotency_key": route, **body})
            self.assertEqual(status, 403, (route, data))
        self.assertEqual(self.state.registry.pending(), [])

    def test_company_idea_is_not_committed_even_when_flagged_approved(self):
        status, _ = self.api("POST", "/api/sync/ideas", self.work, body={
            "idempotency_key": "i", "title": "Precio Acme", "text": "Acme paga 40k.", "approved_generic": True})
        self.assertEqual(status, 403)
        self.assertNotIn("Precio Acme", git(self.remote, "log", "--all", "-p"))

    def test_a_link_on_the_server_does_not_carry_a_write_to_another_file(self):
        (self.here / "memoria/enlace.md").symlink_to(self.here / "AGENTS.md")
        current = server.sha((self.here / "AGENTS.md").read_bytes())
        status, data = self.api("POST", "/api/sync/changes", self.home, body={"idempotency_key": "l", "changes": [
            {"path": "memoria/enlace.md", "base_sha": current, "content": "pisado\n"}]})
        self.assertEqual(status, 403, data)
        self.assertEqual((self.here / "AGENTS.md").read_text(), "# Reglas\n")

    def test_capitalised_empresa_is_refused_not_a_crash(self):
        status, data = self.api("POST", "/api/sync/changes", self.home, body={"idempotency_key": "c", "changes": [
            {"path": "proyectos/Empresa/acme.md", "base_sha": None, "content": "x\n"}]})
        self.assertEqual(status, 403, data)

    def test_proposal_title_and_reason_are_scanned_for_secrets(self):
        status, data = self.api("POST", "/api/sync/proposals", self.home, body={
            "idempotency_key": "s", "title": "t", "reason": "ghp_" + "a" * 36,
            "files": [{"path": "memoria/trabajo/r.md", "content": "ok\n"}]})
        self.assertEqual(status, 422, data)
        self.assertFalse((self.state.portal_dir / "propuestas.json").exists())

    def test_every_call_needs_a_live_session(self):
        status, data = server.sync_call(self.state, "GET", "/api/sync/manifest", {}, {}, self.home)
        self.assertEqual(status, 401, data)
        status, data = server.sync_call(self.state, "GET", "/api/sync/manifest", {"session_id": "inventada"}, {}, self.home)
        self.assertEqual(status, 401, data)
        _, opened = server.sync_call(self.state, "POST", "/api/sync/session", {}, {}, self.home)
        sid = {"session_id": opened["session_id"]}
        self.assertEqual(server.sync_call(self.state, "GET", "/api/sync/manifest", sid, {}, self.home)[0], 200)
        # another device cannot ride on it
        self.assertEqual(server.sync_call(self.state, "GET", "/api/sync/manifest", sid, {}, self.work)[0], 401)
        server.sync_call(self.state, "POST", "/api/sync/session/end", {}, sid, self.home)
        self.assertEqual(server.sync_call(self.state, "GET", "/api/sync/manifest", sid, {}, self.home)[0], 401)

    def test_files_come_in_batches_and_hidden_ones_are_just_missing(self):
        status, data = self.api("POST", "/api/sync/files", self.work, body={"paths": [
            "AGENTS.md", "proyectos/optimia/notas.md", "proyectos/empresa/secreto.md", "no/esta.md", "../x.md"]})
        self.assertEqual(status, 200, data)
        self.assertEqual([f["path"] for f in data["files"]], ["AGENTS.md", "proyectos/optimia/notas.md"])
        self.assertEqual(data["missing"], ["proyectos/empresa/secreto.md", "no/esta.md", "../x.md"])
        self.assertEqual(data["more"], [])
        with mock.patch.object(server, "MAX_BATCH_BYTES", 12):
            _, data = self.api("POST", "/api/sync/files", self.home, body={"paths": ["AGENTS.md", "memoria/trabajo/commits.md"]})
        self.assertEqual(([f["path"] for f in data["files"]], data["more"]), (["AGENTS.md"], ["memoria/trabajo/commits.md"]))
        status, _ = self.api("POST", "/api/sync/files", self.home, body={"paths": ["a.md"] * 201})
        self.assertEqual(status, 400)

    def product(self):
        """A product folder apart from the owner's, as in ADR 0001."""
        product = Path(self.tmp.name) / "product"
        for rel, text in {"flujos/tarea/CONTEXT.md": "# Tarea\n", "AGENTS.md": "# Del producto\n",
                          "comandos/atajo.md": "# Atajo\n", "comandos/atajo.py": "print()\n",
                          "proyectos/_plantilla/PROYECTO.md": "# Plantilla\n",
                          "skills/otra/SKILL.md": "---\nname: otra\ndescription: x\n---\n"}.items():
            (product / rel).parent.mkdir(parents=True, exist_ok=True)
            (product / rel).write_text(text)
        server.KNOWLEDGE_LAYER = product
        return product

    def test_product_knowledge_is_served_read_only_and_the_owner_wins(self):
        self.product()
        files = {f["path"]: f for f in self.manifest(self.work)["files"]}
        self.assertEqual(files["flujos/tarea/CONTEXT.md"].get("layer"), "producto")
        self.assertEqual(files["comandos/atajo.md"].get("layer"), "producto")
        self.assertNotIn("layer", files["AGENTS.md"])  # the owner's own file wins
        for rel in ("comandos/atajo.py", "proyectos/_plantilla/PROYECTO.md", "skills/otra/SKILL.md"):
            self.assertNotIn(rel, files)
        _, got = self.api("POST", "/api/sync/files", self.work, body={"paths": ["flujos/tarea/CONTEXT.md", "AGENTS.md"]})
        self.assertEqual([f["content"] for f in got["files"]], ["# Tarea\n", "# Reglas\n"])
        status, data = self.api("POST", "/api/sync/changes", self.home, body={"idempotency_key": "pr", "changes": [
            {"path": "flujos/tarea/CONTEXT.md", "base_sha": files["flujos/tarea/CONTEXT.md"]["sha"], "content": "mío\n"}]})
        self.assertEqual(status, 403, data)
        self.assertFalse((self.here / "flujos").exists())
        status, data = self.api("POST", "/api/sync/proposals", self.home, body={"idempotency_key": "pp", "title": "Mi flujo",
            "files": [{"path": "flujos/tarea/CONTEXT.md", "content": "mío\n"}]})
        self.assertEqual(status, 201, data)  # changing it is a proposal; applied, the owner's copy wins

    def test_an_ideas_only_device_reads_nothing_and_its_ideas_wait_for_review(self):
        _, muse = self.state.devices.create("muse", "ideas", scopes=["comun", "personal"])
        self.assertEqual(self.state.devices.get("muse")["scopes"], [])
        for method, path, q, body in (("GET", "/api/sync/manifest", None, None),
                                      ("GET", "/api/sync/file", {"path": "AGENTS.md"}, None),
                                      ("POST", "/api/sync/files", None, {"paths": ["AGENTS.md"]}),
                                      ("GET", "/api/sync/skill", {"id": "diseno"}, None),
                                      ("POST", "/api/sync/changes", None, {"idempotency_key": "c", "changes": [
                                          {"path": "memoria/x.md", "base_sha": None, "content": "x\n"}]}),
                                      ("POST", "/api/sync/proposals", None, {"idempotency_key": "p", "title": "t", "files": [
                                          {"path": "memoria/x.md", "content": "x\n"}]}),
                                      ("POST", "/api/sync/projects/decide", None, {"slug": "otro", "scope": "personal"})):
            status, data = self.api(method, path, muse, q=q, body=body)
            self.assertEqual(status, 403, (path, data))
        status, data = self.api("POST", "/api/sync/ideas", muse, body={
            "idempotency_key": "i1", "title": "Mapa de deuda ¿pública?", "text": "Enseñarlo al abrir."})
        self.assertEqual(status, 201, data)
        self.assertTrue(data["path"].endswith("-mapa-de-deuda-publica.md"), data["path"])
        self.assertEqual(data["proposal"], "muse-idea-mapa-de-deuda-publica")
        self.assertFalse((self.here / "ideas").exists())  # nothing enters the folder unreviewed
        landed = self.here / "_propuestas" / data["proposal"] / data["path"]
        self.assertIn("origen: muse (ideas)", landed.read_text())
        meta = json.loads((self.state.portal_dir / "propuestas.json").read_text())
        self.assertEqual((meta[-1]["device"], meta[-1]["profile"]), ("muse", "ideas"))
        # a registered personal project is fine; an unknown one is refused, never a question here
        status, _ = self.api("POST", "/api/sync/ideas", muse, body={
            "idempotency_key": "i2", "title": "De optimia", "text": "x", "project": "optimia"})
        self.assertEqual(status, 201)
        status, _ = self.api("POST", "/api/sync/ideas", muse, body={
            "idempotency_key": "i3", "title": "De otro", "text": "x", "project": "cliente-x"})
        self.assertEqual(status, 400)
        self.assertEqual(self.state.registry.pending(), [])
        status, _ = self.api("POST", "/api/sync/ideas", muse, body={
            "idempotency_key": "i4", "title": "Clave", "text": "ghp_" + "a" * 36})
        self.assertEqual(status, 422)

    def test_revoked_token_and_throttle(self):
        _, token = self.state.devices.create("temporal", "propio")
        status, _ = self.api("GET", "/api/sync/manifest", token)
        self.assertEqual(status, 200)
        self.state.devices.revoke("temporal")
        status, _ = self.api("GET", "/api/sync/manifest", token)
        self.assertEqual(status, 401)
        for _ in range(6):
            status, _ = self.api("GET", "/api/sync/manifest", "malo.token", ip="9.9.9.9")
        self.assertEqual(status, 429)

    def test_proposals_from_work_only_comun_and_metadata_kept_apart(self):
        status, data = self.api("POST", "/api/sync/proposals", self.work, body={
            "idempotency_key": "p1", "title": "Lección genérica", "reason": "aprobada en el equipo",
            "files": [{"path": "memoria/trabajo/leccion.md", "content": "# Lección\n"}]})
        self.assertEqual(status, 201, data)
        landed = self.here / "_propuestas" / data["name"] / "memoria/trabajo/leccion.md"
        self.assertEqual(landed.read_text(), "# Lección\n")
        meta = json.loads((self.state.portal_dir / "propuestas.json").read_text())
        self.assertEqual((meta[-1]["device"], meta[-1]["scopes"]), ("oficina", ["comun"]))
        listed = server.proposals_list()
        self.assertIn(data["name"], [s["name"] for s in listed["sets"]])  # the review tray still works
        status, _ = self.api("POST", "/api/sync/proposals", self.work, body={
            "idempotency_key": "p2", "title": "Personal no",
            "files": [{"path": "proyectos/optimia/notas.md", "content": "x\n"}]})
        self.assertEqual(status, 403)
        status, _ = self.api("POST", "/api/sync/proposals", self.home, body={
            "idempotency_key": "p3", "title": "Empresa no",
            "files": [{"path": "proyectos/empresa/x.md", "content": "x\n"}]})
        self.assertEqual(status, 403)

    def test_activity_log_records_without_contents_or_tokens(self):
        self.manifest(self.home)
        self.api("GET", "/api/sync/manifest", "malo.token", ip="8.8.8.8")
        log = self.state.activity.path
        self.assertEqual(stat.S_IMODE(log.stat().st_mode), 0o600)
        raw = log.read_text()
        self.assertNotIn(self.home, raw)
        self.assertNotIn("nota personal", raw)
        entries = self.state.activity.read()
        self.assertEqual(entries[0]["device"], "portatil")
        self.assertEqual(entries[-1]["status"], 401)
        small = sync.ActivityLog(Path(self.tmp.name) / "rot", max_bytes=200)
        for i in range(10):
            small.write("GET /api/sync/manifest", "portatil", "127.0.0.1", status=200, n=i)
        self.assertTrue((Path(self.tmp.name) / "rot" / "actividad.log.1").exists())


    def test_http_route_needs_the_bearer_token_and_no_cookie(self):
        portal = Path(self.tmp.name) / "http-portal"
        _, token = sync.Devices(portal).create("portatil", "propio")
        srv = server.make_server("127.0.0.1", 0, portal, scrypt_params={"n": 2**10})
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{srv.server_address[1]}/api/sync/manifest"
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(url, timeout=5)
            self.assertEqual(caught.exception.code, 401)
            request = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(request, timeout=5)
            self.assertEqual(caught.exception.code, 401)  # a valid token still needs a session
            opening = urllib.request.Request(url.replace("manifest", "session"), data=b"{}", method="POST",
                                             headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
            with urllib.request.urlopen(opening, timeout=5) as response:
                session = json.loads(response.read())["session_id"]
            request = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}", "X-Sync-Session": session})
            with urllib.request.urlopen(request, timeout=5) as response:
                data = json.loads(response.read())
            self.assertIn("AGENTS.md", [f["path"] for f in data["files"]])
        finally:
            srv.shutdown()
            srv.server_close()


    def test_delete_goes_to_the_trash_and_oversize_is_413(self):
        _, entry = self.api("GET", "/api/sync/file", self.home, q={"path": "proyectos/optimia/notas.md"})
        status, data = self.api("POST", "/api/sync/changes", self.home, body={
            "idempotency_key": "borra",
            "changes": [{"path": "proyectos/optimia/notas.md", "base_sha": entry["sha"], "content": None}]})
        self.assertEqual((status, data["results"][0]["result"]), (200, "deleted"), data)
        self.assertFalse((self.here / "proyectos/optimia/notas.md").exists())
        self.assertTrue(list((self.here / "_local/papelera").glob("*notas.md")))
        status, _ = self.api("POST", "/api/sync/changes", self.home, body={
            "idempotency_key": "grande",
            "changes": [{"path": "memoria/trabajo/grande.md", "base_sha": None,
                         "content": "x" * (server.MAX_FILE + 1)}]})
        self.assertEqual(status, 413)


if __name__ == "__main__":
    unittest.main()
