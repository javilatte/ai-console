#!/usr/bin/env python3
"""Tests for creating projects from the web: where a folder may go, and nothing else."""
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import projects  # noqa: E402

TEMPLATE = Path(__file__).resolve().parent.parent / "proyectos" / "_plantilla"


def real_run(args, env=None, timeout=120):
    r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    return r.returncode, (r.stdout + r.stderr).strip()


class Create(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name).resolve()
        self.home = base / "home"
        self.docs = self.home / "Documents"
        (self.docs / "GitHub").mkdir(parents=True)
        self.root = base / "optimia"
        (self.root / "proyectos").mkdir(parents=True)
        subprocess.run(["cp", "-r", str(TEMPLATE), str(self.root / "proyectos" / "_plantilla")], check=True)
        (self.root / "_local").mkdir()
        (self.root / "_local" / "rutas.toml").write_text(f'[rutas]\nviejo = "{self.docs / "viejo"}"\n\n[bases]\nDocuments = "{self.docs}"\nGitHub = "{self.docs / "GitHub"}"\n')
        self.calls = []

    def make(self, body, run=real_run):
        def spy(args, env=None, timeout=120):
            self.calls.append((args, env))
            return run(args, env=env, timeout=timeout)

        return projects.create(self.root, body, spy, home=self.home)

    def refused(self, body, status=400, run=real_run):
        with self.assertRaises(projects.ProjectError) as cm:
            self.make(body, run)
        self.assertEqual(cm.exception.status, status, cm.exception.message)
        return cm.exception.message

    def test_a_new_project_gets_a_repo_a_card_and_a_route(self):
        r = self.make({"slug": "mi-app", "nombre": "Mi app", "descripcion": "Una prueba", "base": "GitHub", "tipo": "personal", "aprendizaje": "estricto"})
        folder = self.docs / "GitHub" / "mi-app"
        self.assertEqual(r["folder"], str(folder))
        self.assertTrue((folder / ".git").is_dir())
        self.assertIn("Una prueba", (folder / "README.md").read_text())
        card = (self.root / "proyectos" / "mi-app" / "PROYECTO.md").read_text()
        for expected in ("slug: mi-app", "nombre: Mi app", "tipo: personal", "estado: en-curso", "aprendizaje: estricto", "remoto: ninguno", "Una prueba"):
            self.assertIn(expected, card)
        self.assertNotIn("{", card.split("---")[1])
        rutas = tomllib.loads((self.root / "_local" / "rutas.toml").read_text())
        self.assertEqual(rutas["rutas"]["mi-app"], str(folder))
        self.assertIn("bases", rutas)  # the other section survived

    def test_the_folder_name_can_differ_from_the_identifier(self):
        self.make({"slug": "app", "base": "Documents", "carpeta": "Mi-App"})
        self.assertTrue((self.docs / "Mi-App" / ".git").is_dir())

    def test_a_company_project_is_confidential(self):
        self.make({"slug": "interno", "base": "Documents", "tipo": "empresa"})
        self.assertIn("clasificacion: confidencial", (self.root / "proyectos" / "interno" / "PROYECTO.md").read_text())

    def test_an_existing_folder_is_registered_and_left_alone(self):
        (self.docs / "GitHub" / "ya").mkdir()
        (self.docs / "GitHub" / "ya" / "main.c").write_text("int main(){}\n")
        self.make({"slug": "ya", "base": "GitHub", "modo": "existente"})
        self.assertEqual((self.docs / "GitHub" / "ya" / "main.c").read_text(), "int main(){}\n")
        self.assertFalse((self.docs / "GitHub" / "ya" / ".git").exists())  # we do not turn someone's folder into a repo
        self.refused({"slug": "nada", "base": "GitHub", "modo": "existente"}, 404)

    def test_folders_outside_the_bases_are_refused(self):
        outside = self.home / "secreto"
        outside.mkdir()
        for folder in ("../secreto", "a/b", "/etc", "..", ".", ".ssh/x", "a b", "-rf", ""):
            self.refused({"slug": "x", "base": "GitHub", "carpeta": folder or None, "modo": "existente"}, 400) if folder else None
        self.refused({"slug": "x", "base": "Documents", "carpeta": "../secreto"})
        self.refused({"slug": "x", "base": "NoExiste"})
        self.refused({"slug": "x", "base": "../.."})
        self.assertEqual(list(outside.iterdir()), [])

    def test_a_link_cannot_lead_out_of_a_base(self):
        outside = self.home / "otro"
        outside.mkdir()
        (self.docs / "GitHub" / "atajo").symlink_to(outside)
        self.refused({"slug": "x", "base": "GitHub", "carpeta": "atajo", "modo": "existente"})
        self.refused({"slug": "y", "base": "GitHub", "carpeta": "atajo"})
        self.assertEqual(list(outside.iterdir()), [])

    def test_it_never_overwrites(self):
        (self.docs / "GitHub" / "lleno").mkdir()
        (self.docs / "GitHub" / "lleno" / "a.txt").write_text("a")
        self.refused({"slug": "lleno", "base": "GitHub"}, 409)
        self.make({"slug": "uno", "base": "GitHub"})
        self.refused({"slug": "uno", "base": "Documents", "carpeta": "otro"}, 409)  # same identifier
        self.refused({"slug": "viejo", "base": "Documents", "carpeta": "otro"}, 409)  # already in rutas.toml
        self.assertEqual((self.docs / "GitHub" / "lleno" / "a.txt").read_text(), "a")

    def test_bad_identifiers_and_choices_are_refused(self):
        for slug in ("../x", "A b", "x;rm", "", None, 5, "-x"):
            self.refused({"slug": slug, "base": "GitHub"})
        self.refused({"slug": "x", "base": "GitHub", "modo": "borrar"})
        self.refused({"slug": "x", "base": "GitHub", "tipo": "otro"})
        self.refused({"slug": "x", "base": "GitHub", "aprendizaje": "nunca"})
        self.refused({"slug": "x", "base": "GitHub", "nombre": "a\nb: c"})

    def test_nothing_is_left_behind_when_the_card_fails(self):
        (self.root / "proyectos" / "_plantilla" / "PROYECTO.md").unlink()
        with self.assertRaises(OSError):
            self.make({"slug": "roto", "base": "GitHub"})
        self.assertFalse((self.docs / "GitHub" / "roto").exists())
        self.assertFalse((self.root / "proyectos" / "roto").exists())
        self.assertNotIn("roto", (self.root / "_local" / "rutas.toml").read_text())

    def test_clone_accepts_only_https_and_ssh_and_limits_protocols(self):
        for url in ("file:///etc", "/etc/passwd", "ext::sh -c id", "http://x.com/a.git", "--upload-pack=x", "https://", "git@host", "ssh://x"):
            self.refused({"slug": "c", "base": "GitHub", "modo": "clonar", "url": url})
        self.assertEqual(self.calls, [])

        def fake_clone(args, env=None, timeout=0):
            Path(args[-1]).mkdir()
            (Path(args[-1]) / "README.md").write_text("x")
            return 0, ""

        self.make({"slug": "c", "base": "GitHub", "modo": "clonar", "url": "https://github.com/a/b.git"}, fake_clone)
        args, env = self.calls[-1]
        self.assertEqual(args[:5], ["git", "-c", "protocol.file.allow=never", "clone", "--no-recurse-submodules"])
        self.assertEqual(args[5:7], ["--", "https://github.com/a/b.git"])
        self.assertEqual(env["GIT_ALLOW_PROTOCOL"], "https:ssh")
        self.assertIn("remoto: https://github.com/a/b.git", (self.root / "proyectos" / "c" / "PROYECTO.md").read_text())
        self.make({"slug": "d", "base": "GitHub", "modo": "clonar", "url": "git@github.com:a/b.git"}, fake_clone)

    def test_a_failed_clone_is_reported_and_leaves_no_project(self):
        self.refused({"slug": "c", "base": "GitHub", "modo": "clonar", "url": "https://github.com/a/b.git"}, 422, run=lambda a, env=None, timeout=0: (128, "not found"))
        self.assertFalse((self.root / "proyectos" / "c").exists())

    def test_options_list_bases_and_free_folders_only(self):
        (self.docs / "GitHub" / "libre").mkdir()
        (self.docs / "GitHub" / ".oculta").mkdir()
        (self.docs / "viejo").mkdir()
        (self.docs / "GitHub" / "x y").mkdir()
        opts = projects.options(self.root, self.home)
        by = {b["id"]: b for b in opts["bases"]}
        self.assertEqual(by["GitHub"]["folders"], ["libre"])
        self.assertNotIn("viejo", by["Documents"]["folders"])  # already a project
        self.assertNotIn("GitHub", [b for b in by["Documents"]["folders"] if b != "GitHub"])

    def test_default_bases_and_dangerous_ones(self):
        (self.root / "_local" / "rutas.toml").write_text(f'[bases]\nCasa = "{self.home}"\nRaiz = "/"\nRel = "relativa"\nOk = "{self.docs}"\n')
        self.assertEqual(list(projects.bases(self.root, self.home)), ["Ok"])
        (self.root / "_local" / "rutas.toml").write_text("")
        self.assertEqual(list(projects.bases(self.root, self.home)), ["Documents", "GitHub"])



class RemoteAndRoutes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "_local").mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def rutas(self, text):
        (self.root / "_local" / "rutas.toml").write_text(text)

    def test_the_remote_must_start_with_something_the_owner_listed_by_hand(self):
        self.assertFalse(projects.remote_allowed(self.root, "https://github.com/me/x.git"))  # no file, no list
        self.rutas('[remoto]\npermitidos = ["https://github.com/me/", "git@github.com:me/"]\n')
        for ok in ("https://github.com/me/x.git", "git@github.com:me/x.git"):
            self.assertTrue(projects.remote_allowed(self.root, ok), ok)
        for bad in ("https://github.com/mee/x.git", "https://evil.example/me/x.git", "https://github.com.evil.example/me/", "https://github.com/me"):
            self.assertFalse(projects.remote_allowed(self.root, bad), bad)

    def test_dot_segments_and_encodings_cannot_walk_out_of_the_prefix(self):
        self.rutas('[remoto]\npermitidos = ["https://github.com/me/", "git@github.com:me/"]\n')
        for bad in ("https://github.com/me/../evil/x.git", "https://github.com/me/./../evil/x", "https://github.com/me/%2e%2e/evil/x",
                    "https://github.com/me/a\\..\\b", "https://github.com/me/x.git?x=1", "https://github.com/me/x.git#f",
                    "git@github.com:me/../evil/x.git", "https://github.com/me/x y"):
            self.assertFalse(projects.remote_allowed(self.root, bad), bad)
        self.assertTrue(projects.remote_allowed(self.root, "https://github.com/me/some.repo.git"))

    def test_a_too_short_or_odd_list_allows_nothing(self):
        for text in ('[remoto]\npermitidos = ["https://"]\n', '[remoto]\npermitidos = "https://github.com/me/"\n', '[remoto]\npermitidos = [1, 2]\n', "[remoto\n"):
            self.rutas(text)
            self.assertFalse(projects.remote_allowed(self.root, "https://github.com/me/x.git"), text)

    def test_git_run_on_a_project_ignores_what_its_own_config_wants_to_run(self):
        import subprocess
        repo = self.root / "repo"
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        marker = self.root / "pwned"
        (repo / ".git" / "config").write_text(f"[core]\n\tfsmonitor = touch {marker}; echo\n")
        (repo / "a.txt").write_text("x")

        def real(args, env=None, timeout=60):
            r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
            return r.returncode, (r.stdout + r.stderr).strip()

        dirty, _ = projects._repo_state(repo, real)
        self.assertEqual(dirty, 1)
        self.assertFalse(marker.exists())


class Delete(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name).resolve()
        self.home = base / "home"
        self.gh = self.home / "Documents" / "GitHub"
        self.gh.mkdir(parents=True)
        self.root = base / "optimia"
        (self.root / "proyectos" / "demo" / "tareas").mkdir(parents=True)
        (self.root / "proyectos" / "demo" / "PROYECTO.md").write_text("---\nslug: demo\n---\n")
        (self.root / "proyectos" / "empresa").mkdir()
        (self.root / "_local").mkdir()
        self.repo = self.gh / "demo"
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.repo)], check=True)
        (self.repo / "a.txt").write_text("x")
        self.rutas = self.root / "_local" / "rutas.toml"
        self.rutas.write_text(f'[rutas]\nother = "/elsewhere"\ndemo = "{self.repo}"\n\n[bases]\nGitHub = "{self.gh}"\n')

    def info(self, slug="demo"):
        return projects.delete_info(self.root, slug, real_run, home=self.home)

    def test_a_repo_whose_config_could_run_something_is_not_opened(self):
        marker = self.root / "pwned"
        with open(self.repo / ".git" / "config", "a") as f:
            f.write(f'[filter "x"]\n\tclean = touch {marker}; cat\n')
        (self.repo / ".gitattributes").write_text("* filter=x\n")
        info = self.info()
        self.assertTrue(info["unsure"])
        self.assertEqual((info["dirty"], info["unpushed"]), (0, 0))
        self.assertFalse(marker.exists())

    def test_a_git_file_instead_of_a_directory_is_not_opened_either(self):
        import shutil
        shutil.rmtree(self.repo / ".git")
        (self.repo / ".git").write_text("gitdir: /elsewhere\n")
        self.assertTrue(self.info()["unsure"])

    def test_the_dialog_is_told_what_would_be_lost(self):
        info = self.info()
        self.assertTrue(info["canMoveRepo"])
        self.assertEqual(info["dirty"], 1)  # a.txt is not committed
        subprocess.run(["git", "-C", str(self.repo), "-c", "user.email=t@e.x", "-c", "user.name=t", "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "-c", "user.email=t@e.x", "-c", "user.name=t", "commit", "-qm", "x"], check=True)
        info = self.info()
        self.assertEqual((info["dirty"], info["unpushed"]), (0, 1))  # committed, but in no remote

    def test_deleting_moves_things_to_the_trash_and_forgets_the_route(self):
        r = projects.delete(self.root, "demo", False, real_run, home=self.home, system_trash=False)
        self.assertFalse((self.root / "proyectos" / "demo").exists())
        self.assertTrue(any(Path(m).name.startswith("proyecto-demo-") and (Path(m) / "PROYECTO.md").exists() for m in r["moved"]))
        self.assertTrue(self.repo.exists())  # the repo stays unless asked
        rutas = tomllib.loads(self.rutas.read_text())
        self.assertNotIn("demo", rutas["rutas"])
        self.assertIn("other", rutas["rutas"])
        self.assertIn("bases", rutas)

    def test_the_repo_folder_can_go_to_the_trash_too(self):
        r = projects.delete(self.root, "demo", True, real_run, home=self.home, system_trash=False)
        self.assertFalse(self.repo.exists())
        self.assertEqual(len(r["moved"]), 2)
        self.assertTrue(any((Path(m) / "a.txt").exists() for m in r["moved"]))

    def test_the_repo_goes_to_the_system_trash_when_there_is_one(self):
        calls = []

        def fake(args, env=None, timeout=120):
            if args[0] == "gio":
                calls.append(args)
                self.repo.rename(self.repo.parent / "gone")  # what gio would do: the folder leaves
                return 0, ""
            return real_run(args, env=env, timeout=timeout)

        import shutil
        if not shutil.which("gio"):
            self.skipTest("no gio here")
        r = projects.delete(self.root, "demo", True, fake, home=self.home)
        self.assertEqual(calls, [["gio", "trash", "--", str(self.repo.resolve())]])
        self.assertTrue(r["moved"][0].startswith("papelera del sistema"))

    def test_without_a_system_trash_it_falls_back_to_the_local_one(self):
        def failing(args, env=None, timeout=120):
            return (1, "no trash") if args[0] == "gio" else real_run(args, env=env, timeout=timeout)

        r = projects.delete(self.root, "demo", True, failing, home=self.home)
        self.assertFalse(self.repo.exists())
        self.assertTrue(any("papelera/repo-demo-" in m for m in r["moved"]))

    def test_a_folder_outside_the_bases_is_never_moved(self):
        outside = Path(self.tmp.name) / "elsewhere"
        outside.mkdir()
        self.rutas.write_text(f'[rutas]\ndemo = "{outside}"\n\n[bases]\nGitHub = "{self.gh}"\n')
        with self.assertRaises(projects.ProjectError) as cm:
            projects.delete(self.root, "demo", True, real_run, home=self.home, system_trash=False)
        self.assertEqual(cm.exception.status, 400)
        self.assertTrue(outside.exists())
        self.assertTrue((self.root / "proyectos" / "demo").exists())  # nothing was half done

    def test_bad_names_and_special_projects_are_refused(self):
        for slug in ("../x", "empresa", "", "Demo", "a/b", None, "nope"):
            with self.assertRaises(projects.ProjectError, msg=str(slug)):
                projects.delete_info(self.root, slug, real_run, home=self.home)
        self.assertTrue((self.root / "proyectos" / "empresa").exists())


if __name__ == "__main__":
    unittest.main()
