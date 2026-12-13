#!/usr/bin/env python3
"""Tests for the console sandbox, run against the real bwrap (skipped if it cannot run here).
Run: python3 -I -m unittest discover -s _web -p 'test_*.py'"""
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import consoles  # noqa: E402
import sandbox  # noqa: E402

CAN_RUN = sandbox.Sandbox.available()


class FirstRun(unittest.TestCase):
    def test_a_project_folder_is_never_pre_trusted(self):
        import json
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            (base / "ws" / "_local").mkdir(parents=True)
            proj = base / "proj"
            proj.mkdir()
            sb = sandbox.Sandbox(base / "ws", base / "portal", bwrap="/bin/true", home=base / "home", identity={})
            sb.wrap(["true"], "demo", proj, [])
            got = json.loads((base / "portal" / "cuentas" / "default" / ".claude.json").read_text()) if (base / "portal" / "cuentas" / "default" / ".claude.json").exists() else None
            self.assertIsNotNone(got)
            self.assertTrue(got["projects"]["/optimia"]["hasTrustDialogAccepted"])
            self.assertNotIn("/work/demo", got["projects"])  # hooks and env in a cloned repo's .claude/ need the owner's yes

    def test_a_new_account_opens_without_questions_and_keeps_what_it_had(self):
        import json
        with tempfile.TemporaryDirectory() as d:
            sb = sandbox.Sandbox(Path(d) / "root", Path(d) / "portal")
            sb.seed_account("equipo", ["/optimia", "/work/demo"])
            f = Path(d) / "portal" / "cuentas" / "equipo" / ".claude.json"
            got = json.loads(f.read_text())
            self.assertTrue(got["hasCompletedOnboarding"])
            self.assertTrue(got["projects"]["/work/demo"]["hasTrustDialogAccepted"])
            self.assertEqual(oct(f.stat().st_mode & 0o777), "0o600")
            # what Claude already stored (or the owner answered) is never overwritten
            got["projects"]["/optimia"]["hasTrustDialogAccepted"] = False
            got["userID"] = "keep"
            f.write_text(json.dumps(got))
            sb.seed_account("equipo", ["/optimia", "/work/other"])
            again = json.loads(f.read_text())
            self.assertFalse(again["projects"]["/optimia"]["hasTrustDialogAccepted"])
            self.assertEqual(again["userID"], "keep")
            self.assertIn("/work/other", again["projects"])
            f.write_text("not json")  # a broken file is left alone, not clobbered
            sb.seed_account("equipo", ["/optimia"])
            self.assertEqual(f.read_text(), "not json")


class SkillsView(unittest.TestCase):
    def test_skills_are_linked_read_only_for_the_console(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            ws = base / "ws"
            for n in ("tarea", "ecc/api-design", "ecc/not-active"):
                (ws / "skills" / n).mkdir(parents=True)
                (ws / "skills" / n / "SKILL.md").write_text("x")
            (ws / "skills" / "ecc" / "ACTIVAS").write_text("api-design\n../../etc\n")
            (ws / "skills" / "notaskill").mkdir()
            sb = sandbox.Sandbox(ws, base / "portal", bwrap="/bin/true", home=base / "home", identity={})
            view = sb.skills_view()
            self.assertEqual(sorted(p.name for p in view.iterdir()), ["api-design", "tarea"])
            self.assertEqual(os.readlink(view / "tarea"), "/optimia/skills/tarea")
            (ws / "skills" / "ecc" / "ACTIVAS").write_text("")
            self.assertEqual(sorted(p.name for p in sb.skills_view().iterdir()), ["tarea"])
            proj = base / "proj"
            proj.mkdir()
            argv = sb.wrap(["true"], "demo", proj, [])
            self.assertIn("/acct/skills", argv)
            self.assertEqual(argv[argv.index("/acct/skills") - 2], "--ro-bind")


class SplitFolders(unittest.TestCase):
    """The owner's folder and the product are two folders: defaults come from the product, the owner's files win."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.owner, self.product = base / "owner", base / "product"
        for ws, names in ((self.owner, ("mine", "shared")), (self.product, ("shared", "default"))):
            for n in names:
                (ws / "skills" / n).mkdir(parents=True)
                (ws / "skills" / n / "SKILL.md").write_text("x")
        (self.product / "_local").mkdir()
        (self.product / "_local" / "secret").write_text("nope")
        self.sb = sandbox.Sandbox(self.owner, base / "portal", bwrap="/bin/true", home=base / "home", identity={}, product=self.product)

    def test_the_view_tells_the_console_where_the_product_is(self):
        self.assertTrue(self.sb.split)
        self.assertEqual((self.sb.view().optimia, self.sb.view().product), ("/optimia", "/aiconsole"))
        same = sandbox.Sandbox(self.owner, Path(self.tmp.name) / "p2", bwrap="/bin/true", home=Path(self.tmp.name) / "home", identity={})
        self.assertFalse(same.split)
        self.assertEqual(same.view().product, "/optimia")

    def test_skills_of_both_folders_are_linked_and_the_owners_wins(self):
        view = self.sb.skills_view()
        self.assertEqual(sorted(p.name for p in view.iterdir()), ["default", "mine", "shared"])
        self.assertEqual(os.readlink(view / "default"), "/aiconsole/skills/default")
        self.assertEqual(os.readlink(view / "shared"), "/optimia/skills/shared")

    def test_the_product_is_mounted_read_only_with_its_secrets_hidden(self):
        proj = Path(self.tmp.name) / "proj"
        proj.mkdir()
        argv = self.sb.wrap(["true"], "demo", proj, [])
        at = argv.index("/aiconsole")
        self.assertEqual(argv[at - 2:at + 1], ["--ro-bind", str(self.product.resolve()), "/aiconsole"])
        self.assertIn("/aiconsole/_local", argv)
        self.assertEqual(argv[argv.index("/aiconsole/_local") - 1], "--tmpfs")


class Refusals(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name).resolve()
        self.home = self.base / "home"
        (self.home / ".ssh" / "keys").mkdir(parents=True)
        (self.home / "code").mkdir()
        self.root = self.base / "ws"
        (self.root / "_local" / "portal").mkdir(parents=True)
        self.args = {"root": self.root, "portal_dir": self.root / "_local" / "portal", "home": self.home}

    def tearDown(self):
        self.tmp.cleanup()

    def test_secret_folders_are_refused_however_they_are_reached(self):
        for bad in [self.home, self.home / ".ssh", self.home / ".ssh" / "keys", "/", "/etc/ssh", self.base, self.root, self.root / "_local", self.root / "_local" / "portal", "/run", "/proc"]:
            self.assertIsNotNone(sandbox.refused(bad, **self.args), bad)

    def test_a_link_to_a_secret_is_refused(self):
        (self.home / "code" / "ssh-link").symlink_to(self.home / ".ssh")
        self.assertIsNotNone(sandbox.refused(self.home / "code" / "ssh-link", **self.args))

    def test_ordinary_folders_are_fine(self):
        self.assertIsNone(sandbox.refused(self.home / "code", **self.args))

    def test_settings_file_cannot_open_a_secret(self):
        cfg = self.base / "sandbox.toml"
        cfg.write_text(f'[proyectos.demo]\nro = ["{self.home / ".ssh"}"]\n')
        sb = sandbox.Sandbox(self.root, self.root / "_local" / "portal", bwrap="/bin/true", home=self.home, config_path=cfg, identity={})
        with self.assertRaises(sandbox.SandboxError):
            sb.project_extras("demo")
        cfg.write_text(f'[proyectos.demo]\nrw = ["{self.home / "missing"}"]\n')
        with self.assertRaises(sandbox.SandboxError):
            sb.project_extras("demo")

    def test_project_in_the_home_folder_itself_is_refused(self):
        sb = sandbox.Sandbox(self.root, self.root / "_local" / "portal", bwrap="/bin/true", home=self.home, identity={})
        with self.assertRaises(sandbox.SandboxError):
            sb.wrap(["true"], "demo", self.home, [])


@unittest.skipUnless(CAN_RUN, "bwrap cannot run here")
class Inside(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        base = Path(cls.tmp.name).resolve()
        cls.home = base / "home"
        (cls.home / ".ssh").mkdir(parents=True)
        (cls.home / ".ssh" / "id").write_text("PRIVATE KEY")
        cls.root = base / "ws"
        (cls.root / "_local" / "portal").mkdir(parents=True)
        (cls.root / "_local" / "portal" / "usuarios.json").write_text("TOTP SECRETS")
        (cls.root / "_propuestas").mkdir()
        (cls.root / "proyectos" / "empresa").mkdir(parents=True)
        (cls.root / "proyectos" / "empresa" / "secret.md").write_text("confidential")
        (cls.root / "AGENTS.md").write_text("rules")
        cls.repo = base / "repo"
        (cls.repo / ".git" / "hooks").mkdir(parents=True)
        (cls.repo / ".git" / "config").write_text("[core]\n")
        (cls.repo / "a.txt").write_text("a")
        cls.extra = base / "sdk"
        cls.extra.mkdir()
        (cls.extra / "tool").write_text("sdk")
        (cls.root / "_local" / "sandbox.toml").write_text(f'[proyectos.demo]\nro = ["{cls.extra}"]\n')
        cls.portal = cls.root / "_local" / "portal"
        cls.sb = sandbox.Sandbox(cls.root, cls.portal, home=cls.home, identity={"GIT_AUTHOR_NAME": "Test Person"})
        cls.base = base

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_in(self, script, slug="demo", project=None, **env):
        cmd = self.sb.wrap(["bash", "-c", script], slug, project or (self.repo if slug else None), [])
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=30, env={**os.environ, **env})
        return r.stdout.strip(), r.stderr.strip(), r.returncode

    def probes(self, script, **kw):
        out, err, code = self.run_in(script, **kw)
        self.assertEqual(code, 0, err)
        return dict(line.split("=", 1) for line in out.splitlines() if "=" in line)

    def test_the_host_is_not_there(self):
        r = self.probes(f'''
            [ -e "{self.home}/.ssh/id" ] && echo ssh=VISIBLE || echo ssh=hidden
            [ -e "{self.home}" ] && echo home=VISIBLE || echo home=hidden
            [ -e /optimia/_local/portal/usuarios.json ] && echo users=VISIBLE || echo users=hidden
            echo local_entries=$(ls -A /optimia/_local | wc -l)
            echo empresa_entries=$(ls -A /optimia/proyectos/empresa | wc -l)
            [ -e /etc/shadow ] && echo shadow=VISIBLE || echo shadow=hidden
            echo pids=$(ls /proc | grep -c '^[0-9]')
        ''')
        self.assertEqual((r["ssh"], r["home"], r["users"], r["shadow"]), ("hidden",) * 4)
        self.assertEqual((r["local_entries"], r["empresa_entries"]), ("0", "0"))
        self.assertLess(int(r["pids"]), 12)  # its own process space

    def test_what_is_read_only_and_what_is_writable(self):
        r = self.probes('''
            echo x > /optimia/AGENTS.md 2>/dev/null && echo opt_write=WRITABLE || echo opt_write=ro
            echo x > /optimia/_propuestas/idea.md 2>/dev/null && echo proposals=writable || echo proposals=BLOCKED
            echo x > /work/demo/new.txt 2>/dev/null && echo project=writable || echo project=BLOCKED
            echo x > /work/demo/.git/hooks/pre-commit 2>/dev/null && echo hooks=WRITABLE || echo hooks=ro
            echo x >> /work/demo/.git/config 2>/dev/null && echo gitconfig=WRITABLE || echo gitconfig=ro
            echo x > /work/demo/.git/HEAD 2>/dev/null && echo head=writable || echo head=BLOCKED
            echo x > /opt-extra 2>/dev/null; echo x > ''' + str(self.extra) + '''/tool 2>/dev/null && echo extra=WRITABLE || echo extra=ro
            echo x > /usr/bin/evil 2>/dev/null && echo usr=WRITABLE || echo usr=ro
            echo cwd=$PWD
        ''')
        self.assertEqual((r["opt_write"], r["hooks"], r["gitconfig"], r["extra"], r["usr"]), ("ro",) * 5)
        self.assertEqual((r["proposals"], r["project"], r["head"]), ("writable",) * 3)
        self.assertEqual(r["cwd"], "/work/demo")
        self.assertTrue((self.root / "_propuestas" / "idea.md").exists())  # the proposal reached the host
        self.assertTrue((self.repo / "new.txt").exists())
        self.assertEqual((self.repo / ".git" / "config").read_text(), "[core]\n")
        self.assertFalse((self.repo / ".git" / "hooks" / "pre-commit").exists())
        self.assertFalse((self.root / "AGENTS.md").read_text() != "rules")

    def test_environment_is_clean(self):
        r = self.probes('''
            echo leak=$(env | grep -c HOST_SECRET_TOKEN)
            echo home=$HOME
            echo cfg=$CLAUDE_CONFIG_DIR
            echo opt=$OPTIMIA_HOME
            echo git=$GIT_AUTHOR_NAME
            echo portal=$(env | grep -c OPTIMIA_PORTAL_DIR)
        ''', HOST_SECRET_TOKEN="hunter2-hunter2", OPTIMIA_PORTAL_DIR=str(self.portal))
        self.assertEqual((r["leak"], r["portal"]), ("0", "0"))
        self.assertEqual((r["home"], r["cfg"], r["opt"], r["git"]), ("/home/sandbox", "/acct", "/optimia", "Test Person"))

    def test_the_account_folder_is_its_own_and_nothing_else_of_the_portal_is_there(self):
        r = self.probes('''
            echo x > /acct/login.json
            echo entries=$(ls -A /acct | tr '\\n' ' ')
        ''')
        self.assertEqual(r["entries"].split(), [".claude.json", "login.json"])  # the seeded first-run answers and the login
        self.assertTrue((self.portal / "cuentas" / "default" / "login.json").exists())

    def test_the_computer_login_is_shared_as_the_same_file(self):
        login = self.home / ".claude" / ".credentials.json"
        self.assertIsNone(self.sb.host_login())
        with self.assertRaises(sandbox.SandboxError):
            self.sb.wrap(["true"], "", None, [], account="equipo")
        login.parent.mkdir()
        login.write_text("one")
        self.addCleanup(lambda: (login.unlink(), login.parent.rmdir()))
        out, err, code = self.run_account("equipo", "cat /acct/.credentials.json; echo two > /acct/.credentials.json; ls -A /acct | tr '\\n' ' '")
        self.assertEqual(code, 0, err)
        self.assertTrue(out.startswith("one"), out)
        self.assertEqual(login.read_text().strip(), "two")  # written inside, visible outside: no second copy to go stale
        out, _, _ = self.run_account("default", "ls -A /acct | grep -c credentials")
        self.assertEqual(out, "0")  # the other accounts never see it

    def run_account(self, account, script):
        cmd = self.sb.wrap(["bash", "-c", script], "", None, [], account=account)
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        return r.stdout.strip(), r.stderr.strip(), r.returncode

    def test_cannot_open_new_user_namespaces_or_gain_capabilities(self):
        r = self.probes('''
            unshare -U true 2>/dev/null && echo userns=ALLOWED || echo userns=blocked
            echo caps=$(grep CapEff /proc/self/status | awk '{print $2}')
        ''')
        self.assertEqual(r["userns"], "blocked")
        self.assertEqual(r["caps"].strip("0"), "")

    def test_the_network_is_shared_on_purpose(self):
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]
        threading.Thread(target=lambda: srv.accept()[0].close(), daemon=True).start()
        r = self.probes(f"exec 3<>/dev/tcp/127.0.0.1/{port} && echo net=open || echo net=closed")
        srv.close()
        self.assertEqual(r["net"], "open")

    def test_extra_folders_from_the_settings_file_are_mounted(self):
        r = self.probes(f"cat {self.extra}/tool | sed 's/^/sdk=/'")
        self.assertEqual(r["sdk"], "sdk")

    def test_without_a_project_it_starts_in_optimia(self):
        r = self.probes("echo cwd=$PWD; [ -e /work ] && echo work=VISIBLE || echo work=none", slug="")
        self.assertEqual(r["cwd"], "/optimia")


@unittest.skipUnless(CAN_RUN and shutil.which("tmux"), "needs bwrap and tmux")
class AsAConsole(unittest.TestCase):
    def test_a_sandboxed_console_works_through_tmux(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d).resolve()
            (base / "ws" / "proyectos" / "demo").mkdir(parents=True)
            (base / "ws" / "_local").mkdir()
            (base / "repo").mkdir()
            (base / "ws" / "_local" / "rutas.toml").write_text(f'[rutas]\ndemo = "{base / "repo"}"\n')
            sock = f"optimia-sbx-{secrets.token_hex(3)}"
            tmux = ["tmux", "-L", sock, "-f", "/dev/null"]
            sb = sandbox.Sandbox(base / "ws", base / "ws" / "_local" / "portal", home=base / "home", identity={})
            script = "echo AT:$PWD; read -p '> ' x; echo GOT:$x; sleep 30"
            mgr = consoles.Consoles(base / "ws", base / "ws" / "_local" / "portal", {"demo": ("Demo", lambda view, slug, **o: (["bash", "-c", script], []))}, tmux, sandbox=sb)
            try:
                cid = mgr.create("demo", "demo")
                target = f"={mgr._name(cid)}:"
                for _ in range(40):
                    time.sleep(0.25)
                    screen = subprocess.run([*tmux, "capture-pane", "-p", "-t", target], capture_output=True, text=True).stdout
                    if "AT:/work/demo" in screen:
                        break
                self.assertIn("AT:/work/demo", screen)
                subprocess.run([*tmux, "send-keys", "-t", target, "hola", "Enter"])
                for _ in range(40):
                    time.sleep(0.25)
                    screen = subprocess.run([*tmux, "capture-pane", "-p", "-t", target], capture_output=True, text=True).stdout
                    if "GOT:hola" in screen:
                        break
                self.assertIn("GOT:hola", screen)  # a keyboard reaches the program inside
            finally:
                subprocess.run([*tmux, "kill-server"], capture_output=True)
                Path(f"/tmp/tmux-{os.getuid()}/{sock}").unlink(missing_ok=True)

    def test_consoles_are_allowed_behind_a_proxy_only_with_a_sandbox(self):
        self.assertTrue(consoles.Consoles.allowed(loopback=True, behind_proxy=True, sandboxed=True))
        self.assertTrue(consoles.Consoles.allowed(loopback=False, behind_proxy=False, sandboxed=True))
        self.assertFalse(consoles.Consoles.allowed(loopback=True, behind_proxy=True, sandboxed=False))



class ToolsFound(unittest.TestCase):
    """The tools a project needs are found by what the project contains, and only the tool folders are mounted."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name).resolve()
        self.home = self.base / "home"
        node = self.home / ".nvm" / "versions" / "node"
        for v in ("v18.1.0", "v22.4.0", "v22.10.0"):
            (node / v / "bin").mkdir(parents=True)
            (node / v / "bin" / "node").write_text("#!/bin/sh\necho " + v + "\n")
            (node / v / "bin" / "node").chmod(0o755)
        (self.home / "Android" / "jdk" / "bin").mkdir(parents=True)
        (self.home / "Android" / "Sdk" / "platform-tools").mkdir(parents=True)
        (self.home / "Android" / "keys").mkdir()
        (self.home / "Android" / "keys" / "release.jks").write_text("KEY")
        (self.home / ".npmrc").write_text("//registry:_authToken=SECRET")
        self.root = self.base / "ws"
        (self.root / "_local" / "portal").mkdir(parents=True)
        self.proj = self.base / "proj"
        self.proj.mkdir()
        self.cfg = self.base / "sandbox.toml"
        self.sb = sandbox.Sandbox(self.root, self.root / "_local" / "portal", bwrap="/bin/true", home=self.home, config_path=self.cfg, identity={})

    def tearDown(self):
        self.tmp.cleanup()

    def cmd(self, slug="demo"):
        return self.sb.wrap(["true"], slug, self.proj, [])

    def binds(self, cmd):
        return {cmd[i + 2] for i, a in enumerate(cmd) if a == "--ro-bind"}

    def test_nothing_is_added_for_a_project_that_needs_nothing(self):
        self.assertEqual(self.sb.tools_for("demo", self.proj), {"found": [], "missing": [], "labels": {}})

    def test_node_is_found_and_the_newest_version_wins(self):
        (self.proj / "package.json").write_text("{}")
        cmd = self.cmd()
        self.assertIn(str(self.home / ".nvm/versions/node/v22.10.0"), self.binds(cmd))
        self.assertNotIn(str(self.home / ".nvm/versions/node/v18.1.0"), self.binds(cmd))
        self.assertIn(str(self.home / ".nvm/versions/node/v22.10.0/bin"), " ".join(cmd))

    def test_nvmrc_picks_the_version_the_project_asks_for(self):
        (self.proj / "package.json").write_text("{}")
        (self.proj / ".nvmrc").write_text("v18\n")
        self.assertIn(str(self.home / ".nvm/versions/node/v18.1.0"), self.binds(self.cmd()))

    def test_android_gets_the_sdk_and_the_jdk_but_never_the_folder_with_the_keys(self):
        (self.proj / "build.gradle.kts").write_text('plugins { id("com.android.application") }')
        cmd = self.cmd()
        self.assertIn(str(self.home / "Android/Sdk"), self.binds(cmd))
        self.assertIn(str(self.home / "Android/jdk"), self.binds(cmd))
        self.assertNotIn(str(self.home / "Android"), self.binds(cmd))
        self.assertFalse(any("keys" in a for a in cmd if "Android" in a))
        env = dict(zip(cmd[cmd.index("--setenv"):][1::3], cmd[cmd.index("--setenv"):][2::3]))
        self.assertEqual(env["ANDROID_HOME"], str(self.home / "Android/Sdk"))
        self.assertEqual(env["GRADLE_USER_HOME"], "/cache/gradle")

    def test_sdk_path_in_local_properties_only_counts_if_it_is_this_computers_sdk(self):
        # local.properties comes from the repo: it must not be a way to mount any folder into the console
        elsewhere = self.base / "other-project"
        elsewhere.mkdir()
        (elsewhere / ".env").write_text("TOKEN=1")
        (self.proj / "build.gradle").write_text("apply plugin: 'com.android.application'")
        (self.proj / "local.properties").write_text(f"sdk.dir={elsewhere}\n")
        self.assertNotIn(str(elsewhere), self.binds(self.cmd()))
        self.assertIn(str(self.home / "Android/Sdk"), self.binds(self.cmd()))
        (self.proj / "local.properties").write_text(f"sdk.dir={self.home}/Android/Sdk\n")
        self.assertIn(str(self.home / "Android/Sdk"), self.binds(self.cmd()))

    def test_caches_are_private_to_the_project_not_taken_from_home(self):
        (self.home / ".gradle").mkdir()
        (self.proj / "build.gradle").write_text("")
        cmd = self.cmd()
        self.assertNotIn(str(self.home / ".gradle"), " ".join(cmd))
        cache = self.root / "_local" / "portal" / "cache" / "demo"
        self.assertTrue(cache.is_dir())
        self.assertEqual(cmd[cmd.index(str(cache)) - 1], "--bind")

    def test_the_settings_file_can_turn_it_off_or_skip_one_tool(self):
        (self.proj / "package.json").write_text("{}")
        self.cfg.write_text('[proyectos.demo]\nherramientas = false\n')
        self.assertEqual(self.sb.tools_for("demo", self.proj)["found"], [])
        self.cfg.write_text('[proyectos.demo]\nsin = ["node"]\n')
        self.assertEqual(self.sb.tools_for("demo", self.proj)["found"], [])

    def test_a_tool_that_is_not_installed_is_reported_not_hidden(self):
        (self.proj / "Cargo.toml").write_text("")
        self.assertEqual(self.sb.tools_for("demo", self.proj)["missing"], ["rust"])

    def test_extra_path_entries_come_from_the_settings_file(self):
        tool = self.base / "mytool"
        (tool / "bin").mkdir(parents=True)
        self.cfg.write_text(f'[proyectos.demo]\nro = ["{tool}"]\npath = ["{tool}/bin"]\n')
        cmd = self.cmd()
        self.assertIn(f"{tool}/bin:", cmd[cmd.index("PATH") + 1])

    def test_frameworks_are_named_from_package_json(self):
        (self.proj / "package.json").write_text('{"dependencies": {"vue": "^3", "react": "^18"}, "devDependencies": {"vite": "5", "typescript": "5", "vitest": "1"}}')
        label = self.sb.tools_for("demo", self.proj)["labels"]["node"]
        for name in ("Node", "Vue", "React", "Vite", "TypeScript", "Vitest"):
            self.assertIn(name, label)

    def test_a_typescript_project_without_package_json_is_still_node(self):
        (self.proj / "tsconfig.json").write_text("{}")
        self.assertEqual(self.sb.tools_for("demo", self.proj)["found"], ["node"])

    def test_the_projects_own_binaries_and_global_installs_are_on_the_path(self):
        (self.proj / "package.json").write_text("{}")
        cmd = self.cmd()
        path = cmd[cmd.index("PATH") + 1].split(":")
        self.assertIn("/work/demo/node_modules/.bin", path)
        self.assertIn("/cache/npm-global/bin", path)
        self.assertLess(path.index("/work/demo/node_modules/.bin"), path.index("/usr/bin"))

    def test_c_projects_use_the_compiler_of_the_system(self):
        if not (sandbox.toolchains_mod.shutil_which("gcc") and sandbox.toolchains_mod.shutil_which("make")):
            self.skipTest("no gcc/make here")
        (self.proj / "Makefile").write_text("all:\n")
        t = self.sb.tools_for("demo", self.proj)
        self.assertEqual(t["found"], ["c"])
        self.assertIn("gcc", t["labels"]["c"])

    def test_a_c_project_that_needs_a_tool_the_system_lacks_says_so(self):
        if sandbox.toolchains_mod.shutil_which("cmake"):
            self.skipTest("cmake is installed here")
        (self.proj / "CMakeLists.txt").write_text("")
        self.assertEqual(self.sb.tools_for("demo", self.proj)["missing"], ["c"])

    def test_other_ecosystems_are_detected_when_their_tools_exist(self):
        (self.home / ".deno" / "bin").mkdir(parents=True)
        (self.proj / "deno.json").write_text("{}")
        self.assertEqual(self.sb.tools_for("demo", self.proj)["found"], ["deno"])
        (self.home / ".dotnet").mkdir()
        (self.proj / "app.csproj").write_text("")
        self.assertIn("dotnet", self.sb.tools_for("demo", self.proj)["found"])

    def test_the_console_options_tell_which_tools_each_project_gets(self):
        (self.proj / "package.json").write_text("{}")
        (self.root / "proyectos" / "demo").mkdir(parents=True)
        (self.root / "_local" / "rutas.toml").write_text(f'[rutas]\ndemo = "{self.proj}"\n')
        mgr = consoles.Consoles(self.root, self.root / "_local" / "portal", engines={"x": ("X", lambda v, s, **o: (["true"], []))}, sandbox=self.sb)
        self.assertEqual(mgr.options()["tools"]["demo"]["found"], ["node"])

    def test_secret_names_of_the_toolchains_are_refused(self):
        for bad in (self.home / "Android" / "keys", self.home / ".gradle" / "gradle.properties", self.home / ".npmrc"):
            self.assertIsNotNone(sandbox.refused(bad, root=self.root, home=self.home), bad)


@unittest.skipUnless(CAN_RUN, "needs a working bwrap")
class ToolsInside(unittest.TestCase):
    def test_node_really_runs_inside_and_the_keys_are_not_there(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        home = base / "home"
        (home / ".nvm/versions/node/v22.1.0/bin").mkdir(parents=True)
        node = home / ".nvm/versions/node/v22.1.0/bin/node"
        node.write_text("#!/bin/sh\necho node-ok\n")
        node.chmod(0o755)
        (home / "Android/keys").mkdir(parents=True)
        (home / "Android/keys/release.jks").write_text("KEY")
        root = base / "ws"
        (root / "_local/portal").mkdir(parents=True)
        proj = base / "proj"
        proj.mkdir()
        (proj / "package.json").write_text("{}")
        sb = sandbox.Sandbox(root, root / "_local/portal", home=home, identity={})
        script = "node; touch /cache/x && echo cache=rw; touch /work/demo/y && echo proj=rw; ls " + str(home / "Android") + " 2>&1 | head -1; echo $npm_config_cache"
        r = subprocess.run(sb.wrap(["bash", "-c", script], "demo", proj, []), capture_output=True, text=True, timeout=30)
        self.assertIn("node-ok", r.stdout, r.stderr)
        self.assertIn("cache=rw", r.stdout)
        self.assertIn("proj=rw", r.stdout)
        self.assertNotIn("release.jks", r.stdout)
        self.assertIn("/cache/npm", r.stdout)


if __name__ == "__main__":
    unittest.main()
