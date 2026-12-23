#!/usr/bin/env python3
"""Tests for sync scopes and device tokens. Run: python3 -I -m unittest discover -s _web -p 'test_*.py'"""
import json
import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import server  # noqa: E402
import sync  # noqa: E402


class Scopes(unittest.TestCase):
    def test_comun_paths(self):
        for rel in ("AGENTS.md", "CLAUDE.md", "GLOSSARY.md", "CONTEXT.md", "flujos/tarea/CONTEXT.md",
                    "agentes/reviewer.md", "asistentes/x.md", "_templates/adr.md", "_meta/seguridad.md",
                    "memoria/trabajo/commits.md", "memoria/seguridad/credenciales.md",
                    "skills/capturar-idea/SKILL.md", "comandos/resumen.md"):
            self.assertEqual(sync.scope_of(rel), "comun", rel)

    def test_personal_paths_and_the_unknown(self):
        for rel in ("aprendizaje/mapa/concepto.md", "proyectos/optimia/PROYECTO.md",
                    "documentos/nota.md", "memoria/familia.md", "lo-que-sea/nuevo.md", "ideas/una.md"):
            self.assertEqual(sync.scope_of(rel), "personal", rel)

    def test_empresa_is_never_syncable(self):
        for rel in ("proyectos/empresa/PROYECTO.md", "proyectos/empresa/clientes/acme.md",
                    "documentos/entrada/factura.md", "proyectos/optimia/documentacion/entrada/acta.md"):
            self.assertEqual(sync.scope_of(rel), "empresa", rel)
            self.assertFalse(sync.is_syncable(rel), rel)
            for profile in sync.PROFILES:
                device = {"profile": profile, "scopes": ["comun", "personal"]}
                self.assertFalse(sync.allowed(device, rel), rel)
                self.assertFalse(sync.allowed(device, rel, write=True), rel)

    def test_never_synced_paths(self):
        for rel in ("_local/portal/dispositivos.json", "_local/rutas.toml", "_propuestas/x/AGENTS.md",
                    ".git/config.md", ".claude/settings.md", ".mcp.json", "memoria/.oculto.md",
                    "../fuera.md", "/etc/passwd.md", "a//b.md", "a/./b.md", "", None):
            self.assertIsNone(sync.scope_of(rel), rel)

    def test_code_does_not_sync(self):
        for rel in ("_web/server.py", "_tools/sync.sh", "skills/x/scripts/run.py",
                    "comandos/atajo.py", "flujos/x/hook.sh"):
            self.assertIsNone(sync.scope_of(rel), rel)

    def test_only_markdown_travels(self):
        # json, yaml, toml and txt configure code (package.json, docker-compose.yml, pyproject.toml).
        self.assertEqual(sync.EDIT_SUFFIXES, {".md"})
        self.assertLessEqual(sync.EDIT_SUFFIXES, server.EDIT_SUFFIXES)
        for rel in ("proyectos/optimia/package.json", "proyectos/optimia/docker-compose.yml",
                    "proyectos/optimia/pyproject.toml", "notas.txt", "skills/ecc/ACTIVAS"):
            self.assertIsNone(sync.scope_of(rel), rel)

    def test_folder_names_are_compared_without_case(self):
        # On a Mac or Windows, Empresa and empresa are the same folder.
        for rel in ("proyectos/Empresa/acme.md", "PROYECTOS/empresa/acme.md", "Documentos/Entrada/f.md",
                    "proyectos/optimia/Documentacion/ENTRADA/acta.md"):
            self.assertEqual(sync.scope_of(rel), "empresa", rel)
        for rel in ("_LOCAL/x.md", "_Propuestas/x/AGENTS.md"):
            self.assertIsNone(sync.scope_of(rel), rel)
        self.assertEqual(sync.scope_of("Proyectos/Optimia/x.md", "empresa", ("optimia",)), "personal")
        self.assertEqual(sync.scope_of("proyectos/Cliente/x.md", "propio", (), ("cliente",)), "empresa")
        self.assertEqual(sync.MAX_FILE, server.MAX_FILE)

    def test_company_device_reads_comun_and_personal_and_writes_nothing(self):
        # One-way flow: personal knowledge may be read at work, nothing flows back.
        work = {"profile": "empresa", "scopes": ["comun", "personal"]}
        self.assertTrue(sync.allowed(work, "memoria/trabajo/commits.md"))
        self.assertTrue(sync.allowed(work, "proyectos/optimia/PROYECTO.md", personal_projects=("optimia",)))
        self.assertFalse(sync.allowed(work, "memoria/trabajo/commits.md", write=True))
        self.assertFalse(sync.allowed(work, "proyectos/optimia/PROYECTO.md", write=True, personal_projects=("optimia",)))
        home = {"profile": "propio", "scopes": ["comun", "personal"]}
        self.assertTrue(sync.allowed(home, "proyectos/optimia/PROYECTO.md", write=True))


class ProjectAndDevice(unittest.TestCase):
    """The project and the device decide, not the path alone."""

    PERSONAL = ("optimia", "faradia")

    def test_known_personal_project_is_personal_everywhere_readable_at_work_not_writable(self):
        rel = "proyectos/optimia/PROYECTO.md"
        self.assertEqual(sync.scope_of(rel, "empresa", self.PERSONAL), "personal")
        self.assertEqual(sync.scope_of(rel, "propio", self.PERSONAL), "personal")
        work = {"profile": "empresa", "scopes": ["comun", "personal"]}
        self.assertTrue(sync.allowed(work, rel, personal_projects=self.PERSONAL))
        self.assertFalse(sync.allowed(work, rel, write=True, personal_projects=self.PERSONAL))
        home = {"profile": "propio", "scopes": ["comun", "personal"]}
        self.assertTrue(sync.allowed(home, rel, write=True, personal_projects=self.PERSONAL))

    def test_unknown_project_on_work_device_is_empresa_and_never_uploads(self):
        rel = "proyectos/cliente-nuevo/PROYECTO.md"
        self.assertEqual(sync.scope_of(rel, "empresa", self.PERSONAL), "empresa")
        self.assertFalse(sync.is_syncable(rel, "empresa", self.PERSONAL))
        work = {"profile": "empresa", "scopes": ["comun", "personal"]}
        self.assertFalse(sync.allowed(work, rel, personal_projects=self.PERSONAL))
        self.assertFalse(sync.allowed(work, rel, write=True, personal_projects=self.PERSONAL))

    def test_unknown_project_at_home_is_personal(self):
        rel = "proyectos/idea-nueva/PROYECTO.md"
        self.assertEqual(sync.scope_of(rel, "propio", self.PERSONAL), "personal")
        self.assertEqual(sync.scope_of(rel, None, self.PERSONAL), "personal")

    def test_path_safety_net_beats_the_registry(self):
        # Even a listed personal project cannot smuggle empresa or hidden paths out.
        for rel in ("proyectos/optimia/documentacion/entrada/acta.md",
                    "proyectos/empresa/PROYECTO.md", "_local/portal/dispositivos.json"):
            self.assertFalse(sync.is_syncable(rel, "propio", self.PERSONAL), rel)
            self.assertFalse(sync.is_syncable(rel, "empresa", self.PERSONAL), rel)

    def test_registry_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            projects = sync.ProjectRegistry(Path(tmp) / "portal")
            self.assertEqual(projects.personal(), [])
            projects.add_personal("Optimia")
            projects.add_personal("faradia")
            self.assertEqual(projects.personal(), ["faradia", "optimia"])
            self.assertEqual(stat.S_IMODE(projects.path.stat().st_mode), 0o600)
            with self.assertRaises(ValueError):
                projects.add_personal("empresa")
            projects.remove("faradia")
            self.assertEqual(projects.personal(), ["optimia"])
            with self.assertRaises(KeyError):
                projects.remove("faradia")


class FirstUploadGate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.registry = sync.ProjectRegistry(Path(self.tmp.name) / "portal")
        self.own = {"profile": "propio", "scopes": ["comun", "personal"]}
        self.company = {"profile": "empresa", "scopes": ["comun", "personal"]}

    def tearDown(self):
        self.tmp.cleanup()

    def test_unknown_project_asks_before_any_upload_and_stays_pending(self):
        rel = "proyectos/cliente-nuevo/PROYECTO.md"
        got = sync.upload_decision(rel, self.own, self.registry)
        self.assertEqual(got["action"], "ask")
        self.assertEqual(got["project"], "cliente-nuevo")
        self.assertEqual(self.registry.pending(), ["cliente-nuevo"])
        # Retrying does not slip through while unanswered.
        self.assertEqual(sync.upload_decision(rel, self.own, self.registry)["action"], "ask")

    def test_answer_personal_allows_own_device_never_company(self):
        rel = "proyectos/optimia/PROYECTO.md"
        sync.upload_decision(rel, self.own, self.registry)
        self.registry.decide("optimia", "personal")
        self.assertEqual(self.registry.pending(), [])
        self.assertEqual(sync.upload_decision(rel, self.own, self.registry)["action"], "allow")
        self.assertEqual(sync.upload_decision(rel, self.company, self.registry)["action"], "deny")

    def test_company_device_is_refused_before_the_registry_learns_a_name(self):
        # A work project's name must not reach the personal console as a question.
        got = sync.upload_decision("proyectos/cliente-acme/notas.md", self.company, self.registry)
        self.assertEqual((got["action"], got["project"]), ("deny", None))
        self.assertEqual(self.registry.pending(), [])

    def test_capitalised_empresa_is_denied_not_a_crash(self):
        got = sync.upload_decision("proyectos/Empresa/acme.md", self.own, self.registry)
        self.assertEqual(got["action"], "deny")
        self.assertEqual(self.registry.pending(), [])

    def test_answer_empresa_denies_everywhere(self):
        rel = "proyectos/cliente/PROYECTO.md"
        self.registry.decide("cliente", "empresa")
        for device in (self.own, self.company):
            self.assertEqual(sync.upload_decision(rel, device, self.registry)["action"], "deny")
        self.assertEqual(sync.scope_of(rel, "propio", [], self.registry.empresa()), "empresa")

    def test_safety_net_paths_deny_without_asking(self):
        for rel in ("proyectos/empresa/x.md", "proyectos/nuevo/documentacion/entrada/acta.md",
                    "_local/portal/dispositivos.json", ".mcp.json"):
            got = sync.upload_decision(rel, self.own, self.registry)
            self.assertEqual(got["action"], "deny", rel)
        self.assertEqual(self.registry.pending(), [])

    def test_non_project_uploads_use_plain_permissions(self):
        self.assertEqual(sync.upload_decision("memoria/trabajo/commits.md", self.own, self.registry)["action"], "allow")
        self.assertEqual(sync.upload_decision("memoria/trabajo/commits.md", self.company, self.registry)["action"], "deny")


class ClassifyOnDisk(unittest.TestCase):
    def test_links_do_not_carry_a_path_into_another_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "proyectos/empresa").mkdir(parents=True)
            (root / "proyectos/empresa/secreto.md").write_text("x")
            (root / "memoria/trabajo").mkdir(parents=True)
            (root / "memoria/trabajo/enlace.md").symlink_to(root / "proyectos/empresa/secreto.md")
            (root / "memoria/trabajo/normal.md").write_text("x")
            self.assertIsNone(sync.classify_path(root, "memoria/trabajo/enlace.md"))
            self.assertEqual(sync.classify_path(root, "memoria/trabajo/normal.md"), "comun")
            self.assertEqual(sync.classify_path(root, "proyectos/empresa/secreto.md"), "empresa")


class KnowledgeOnly(unittest.TestCase):
    """What travels is the Markdown knowledge, never a copy of a project's code."""

    def test_project_code_never_uploads_from_either_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            registry = sync.ProjectRegistry(Path(tmp) / "portal")
            registry.decide("optimia", "personal")
            for profile in sync.PROFILES:
                device = {"profile": profile, "scopes": ["comun", "personal"]}
                for rel in ("proyectos/optimia/src/main.py", "proyectos/optimia/app.js",
                            "proyectos/optimia/deploy.sh", "proyectos/optimia/package.json.lock"):
                    self.assertIsNone(sync.scope_of(rel, profile, registry.personal()), rel)
                    self.assertEqual(sync.upload_decision(rel, device, registry)["action"], "deny", rel)

    def test_manifest_holds_knowledge_files_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "carpeta"
            for rel in ("AGENTS.md", "memoria/trabajo/commits.md",
                        "proyectos/optimia/PROYECTO.md", "proyectos/optimia/src/main.py",
                        "proyectos/optimia/notas.md", "proyectos/cliente/PROYECTO.md",
                        "proyectos/cliente/codigo.py", "_local/portal/dispositivos.json",
                        ".git/config.md", "skills/x/SKILL.md", "skills/x/run.py"):
                path = root / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("x")
            registry = sync.ProjectRegistry(Path(tmp) / "portal")
            registry.decide("optimia", "personal")
            own = {"profile": "propio", "scopes": ["comun", "personal"]}
            company = {"profile": "empresa", "scopes": ["comun", "personal"]}
            mine = sync.manifest_paths(root, own, registry)
            theirs = sync.manifest_paths(root, company, registry)
            for manifest in (mine, theirs):
                self.assertIn("proyectos/optimia/notas.md", manifest)  # knowledge travels
                self.assertNotIn("proyectos/optimia/src/main.py", manifest)  # code never does
                self.assertNotIn("skills/x/run.py", manifest)
                self.assertNotIn("_local/portal/dispositivos.json", manifest)
            # Unknown project: personal at home, empresa (absent) on the company device.
            self.assertIn("proyectos/cliente/PROYECTO.md", mine)
            self.assertNotIn("proyectos/cliente/PROYECTO.md", theirs)


class Devices(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.devices = sync.Devices(Path(self.tmp.name) / "portal")

    def tearDown(self):
        self.tmp.cleanup()

    def test_create_authenticate_and_only_the_hash_is_kept(self):
        rec, token = self.devices.create("portatil", "propio", ttl_days=90, now=1000)
        self.assertEqual(rec["scopes"], ["comun", "personal"])
        self.assertEqual(rec["expires"], 1000 + 90 * 86400)
        self.assertNotIn("token_hash", rec)
        raw = self.devices.path.read_text()
        self.assertNotIn(token, raw)
        self.assertEqual(stat.S_IMODE(self.devices.path.stat().st_mode), 0o600)
        got = self.devices.authenticate(token, now=2000)
        self.assertEqual(got["name"], "portatil")
        self.assertEqual(got["last_seen"], 2000)
        self.assertIsNone(self.devices.authenticate(token + "x", now=2000))
        self.assertIsNone(self.devices.authenticate("basura", now=2000))

    def test_profile_is_mandatory_and_bound_to_the_token(self):
        with self.assertRaises(TypeError):
            self.devices.create("sin-perfil")  # no enrolment without choosing a profile
        with self.assertRaises(ValueError):
            self.devices.create("raro", "casa")  # old words are not a profile
        rec, token = self.devices.create("oficina", "empresa", now=1000)
        self.assertEqual(rec["profile"], "empresa")
        self.assertEqual(self.devices.authenticate(token, now=2000)["profile"], "empresa")

    def test_company_device_defaults_read_both_write_neither(self):
        rec, _ = self.devices.create("oficina", "empresa", now=1000)
        self.assertEqual(rec["scopes"], ["comun", "personal"])  # reads both, writes neither
        with self.assertRaises(ValueError):
            self.devices.create("oficina3", "empresa", scopes=["empresa"])
        with self.assertRaises(ValueError):
            self.devices.create("oficina", "empresa")  # duplicate name

    def test_rotate_revoke_disable_and_epoch(self):
        rec, token = self.devices.create("portatil", "propio", now=1000)
        epoch = rec["epoch"]
        _, token2 = self.devices.rotate("portatil")
        self.assertIsNone(self.devices.authenticate(token, now=2000))
        self.assertIsNotNone(self.devices.authenticate(token2, now=2000))
        self.assertGreater(self.devices.epoch_of("portatil"), epoch)
        self.devices.revoke("portatil")
        self.assertIsNone(self.devices.authenticate(token2, now=2000))
        _, token3 = self.devices.rotate("portatil")  # rotating a revoked device revives it with a fresh token
        self.devices.set_disabled("portatil", True)
        self.assertIsNone(self.devices.authenticate(token3, now=2000))
        self.devices.set_disabled("portatil", False)
        self.assertIsNotNone(self.devices.authenticate(token3, now=2000))

    def test_expiry(self):
        _, token = self.devices.create("portatil", "propio", ttl_days=1, now=1000)
        self.assertIsNotNone(self.devices.authenticate(token, now=1000 + 86399))
        self.assertIsNone(self.devices.authenticate(token, now=1000 + 86400))
        self.devices.set_expiry("portatil", None, now=2000)
        self.assertIsNotNone(self.devices.authenticate(token, now=10**10))

    def test_remove_and_unknown_names(self):
        self.devices.create("portatil", "propio", now=1000)
        self.devices.remove("portatil")
        self.assertEqual(self.devices.list(), [])
        with self.assertRaises(KeyError):
            self.devices.revoke("portatil")
        stored = json.loads(self.devices.path.read_text())
        self.assertEqual(stored, {"devices": {}})


if __name__ == "__main__":
    unittest.main()
