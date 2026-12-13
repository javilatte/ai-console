"""Sandbox for the consoles (phase 3): every console runs inside bubblewrap (`bwrap`).

What a console sees, and nothing else:
  /usr and the system libraries, read-only            (git, bash, python... come from the system)
  /optimia   this workspace, read-only, except _propuestas/ (writable); _local/ and proyectos/empresa
             are hidden (users, TOTP secrets, sessions, confidential projects)
  /work/<project>  the project folder, writable, except .git/hooks and .git/config (read-only)
  /acct      the Claude account folder (its login lives here), writable
  /opt/claude/claude  the claude binary, read-only
  /home/sandbox, /tmp  empty, in memory
It does NOT see your home, ~/.ssh, ~/.npmrc, other projects, other accounts, Docker, or the portal's data.

Also: its own process, IPC and user namespaces, no capabilities, no new user namespaces inside, a new
terminal session, killed if the portal dies, and a clean environment.

What stays open, on purpose: the network (Claude needs it). Anything inside the console, including the
account's login, can be sent out by a program that is told to. That is why nothing else secret is mounted.

Extra folders a project needs (an SDK, a toolchain) are listed per project in _local/sandbox.toml:
    [proyectos.my-app]
    ro = ["~/Android/Sdk"]
    rw = []
Folders that hold secrets can never be mounted, however they are listed (see refused()).
"""
import copy
import json
import os
import secrets
import shutil
import subprocess
import tomllib
from pathlib import Path
from types import SimpleNamespace

import toolchains as toolchains_mod

SANDBOX_HOME = "/home/sandbox"
HOST_LOGIN = "equipo"  # the account that shares this computer's own Claude login
SECRET_NAMES = [
    ".ssh", ".gnupg", ".aws", ".azure", ".kube", ".docker", ".netrc", ".npmrc", ".pypirc", ".git-credentials",
    ".config/gh", ".config/gcloud", ".config/git", ".config/rclone", ".claude", ".claude.json", ".password-store",
    ".local/share/keyrings", "Android/keys", ".android/adbkey", ".emulator_console_auth_token", ".gradle/gradle.properties", ".cargo/credentials.toml", ".cargo/credentials", ".config/pip", ".pypirc", ".mozilla", ".config/google-chrome", ".config/chromium", ".config/BraveSoftware",
    ".bash_history", ".zsh_history", ".config/Bitwarden", ".config/1Password", ".local/share/claude",
]
SECRET_ABSOLUTE = ["/etc/shadow", "/etc/sudoers", "/etc/ssh", "/root", "/run", "/var/run", "/var/lib/docker", "/proc", "/sys", "/dev", "/boot"]
ETC_FILES = ["hosts", "nsswitch.conf", "ssl", "ca-certificates", "localtime", "ld.so.cache", "ld.so.conf", "ld.so.conf.d", "alternatives", "passwd", "group", "os-release", "terminfo", "ca-certificates.conf", "timezone"]


class SandboxError(Exception):
    pass


def refused(path, root=None, portal_dir=None, home=None):
    """Why a folder must never be mounted into a console, or None if it may be."""
    home = Path(home or Path.home())
    p = Path(os.path.realpath(os.path.expanduser(str(path))))
    forbidden = [home / n for n in SECRET_NAMES] + [Path(a) for a in SECRET_ABSOLUTE]
    if root:
        forbidden += [Path(root) / "_local", Path(root) / "proyectos" / "empresa"]
    if portal_dir:
        forbidden.append(Path(portal_dir))
    if p == Path("/"):
        return "the whole disk"
    if p == home:
        return "your whole home folder"
    for f in forbidden:
        f = Path(os.path.realpath(f))
        if p == f or f in p.parents:
            return f"{f} holds secrets or system state"
        if p in f.parents:
            return f"it contains {f}, which holds secrets"  # mounting a parent would expose it
    return None


class Sandbox:
    def __init__(self, root, portal_dir, bwrap=None, home=None, config_path=None, identity=None, product=None):
        self.root = Path(root).resolve()
        self.product = Path(product).resolve() if product else self.root  # the product's folder; the same one unless the owner keeps theirs apart
        self.portal_dir = Path(portal_dir).resolve()
        self.bwrap = bwrap or shutil.which("bwrap")
        self.home = Path(home or Path.home())
        self.config_path = Path(config_path) if config_path else self.root / "_local" / "sandbox.toml"
        self.identity = identity if identity is not None else self._git_identity()
        self.tools = toolchains_mod.Toolchains(self.home, self.config_path)

    @staticmethod
    def available():
        """True if bwrap exists and really works here (some systems forbid user namespaces)."""
        exe = shutil.which("bwrap")
        if not exe:
            return False
        try:
            r = subprocess.run([exe, "--unshare-all", "--ro-bind", "/", "/", "--", "/usr/bin/true"], capture_output=True, timeout=15)
        except (OSError, subprocess.TimeoutExpired):
            return False
        return r.returncode == 0

    @property
    def split(self):
        """True when the owner's folder and the product are two folders."""
        return self.root != self.product

    def view(self):
        """How a console sees the world: where the owner's folder and the product are, and whether it is isolated."""
        return SimpleNamespace(optimia="/optimia", product="/aiconsole" if self.split else "/optimia", sandboxed=True)

    # -- settings
    def project_extras(self, slug):
        if not self.config_path.exists() or not slug:
            return [], [], []
        cfg = tomllib.loads(self.config_path.read_text()).get("proyectos", {}).get(slug, {})
        out = {}
        for mode in ("ro", "rw"):
            paths = []
            for raw in cfg.get(mode, []):
                p = Path(os.path.expanduser(str(raw)))
                why = refused(p, self.root, self.portal_dir, self.home)
                if why:
                    raise SandboxError(f"sandbox.toml: {raw} cannot be mounted: {why}")
                if not p.exists():
                    raise SandboxError(f"sandbox.toml: {raw} does not exist")
                paths.append(p.resolve())
            out[mode] = paths
        return out["ro"], out["rw"], [str(Path(os.path.expanduser(str(x)))) for x in cfg.get("path", [])]

    def _git_identity(self):
        env = {}
        for key, var in (("user.name", "NAME"), ("user.email", "EMAIL")):
            r = subprocess.run(["git", "config", "--global", key], capture_output=True, text=True)
            if r.returncode == 0 and r.stdout.strip():
                env[f"GIT_AUTHOR_{var}"] = env[f"GIT_COMMITTER_{var}"] = r.stdout.strip()
        return env

    def host_login(self):
        """The computer's own Claude login file, if there is one (only its path; never its content)."""
        f = self.home / ".claude" / ".credentials.json"
        return f if f.is_file() and not f.is_symlink() else None

    def account_dir(self, account="default"):
        if not account.replace("-", "").replace("_", "").isalnum():
            raise SandboxError("bad account name")
        d = self.portal_dir / "cuentas" / account
        d.mkdir(parents=True, exist_ok=True, mode=0o700)
        return d

    def seed_account(self, account, folders):
        """First-run answers for a fresh account folder, so a console opens straight into Claude.

        Without them every new account asks about theme, security notes and "do you trust this folder?"
        (whose default is "No, exit"). Only /optimia is pre-trusted (the owner's own folder). A project folder may hold
        a repo someone else wrote, and trust is what lets its .claude/settings.json hooks, env and MCP servers run,
        so the owner answers that one. Existing answers are kept."""
        f = self.account_dir(account) / ".claude.json"
        try:
            data = json.loads(f.read_text()) if f.exists() else {}
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        want = copy.deepcopy(data)
        want.setdefault("hasCompletedOnboarding", True)
        projects = want.get("projects") if isinstance(want.get("projects"), dict) else {}
        for folder in folders:
            entry = projects.get(folder) if isinstance(projects.get(folder), dict) else {}
            entry.setdefault("hasTrustDialogAccepted", True)
            projects[folder] = entry
        want["projects"] = projects
        if want == data:
            return
        tmp = f.with_name(f".claude.json.{secrets.token_hex(4)}.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as fh:
            json.dump(want, fh, indent=1)
        os.replace(tmp, f)

    def skills_view(self):
        """A folder of links to the owner's skills (all of skills/ plus those listed in skills/ecc/ACTIVAS).

        The links point at /optimia/skills/..., which only exists inside the sandbox; the folder itself is
        mounted read-only, so Claude loads the skills but nothing in a console can change them."""
        want = {}
        for base, prefix in ((self.product, "/aiconsole" if self.split else "/optimia"), (self.root, "/optimia")):
            src = base / "skills"
            if not src.is_dir():
                continue
            for d in sorted(src.iterdir()):
                if d.name != "ecc" and (d / "SKILL.md").is_file():
                    want[d.name] = f"{prefix}/skills/{d.name}"  # the owner's folder comes last, so its skill replaces the default
            try:
                for line in (src / "ecc" / "ACTIVAS").read_text().split():
                    if line.replace("-", "").replace("_", "").isalnum() and (src / "ecc" / line / "SKILL.md").is_file():
                        want.setdefault(line, f"{prefix}/skills/ecc/{line}")
            except OSError:
                pass
        if not want:
            return None
        d = self.portal_dir / "skills-view"
        d.mkdir(parents=True, exist_ok=True, mode=0o700)
        for old in d.iterdir():
            if old.name not in want or not old.is_symlink() or os.readlink(old) != want[old.name]:
                old.unlink()
        for name, target in want.items():
            if not (d / name).is_symlink():
                os.symlink(target, d / name)
        return d

    def cache_dir(self, slug):
        """A writable cache just for this project (downloads, build output); never your home's caches."""
        d = self.portal_dir / "cache" / (slug or "optimia")
        d.mkdir(parents=True, exist_ok=True, mode=0o700)
        return d

    def tools_for(self, slug, project_path):
        """What a console of this project will get, for showing to the owner."""
        plan = self.tools.plan(project_path, slug)
        return {"found": plan.found, "missing": plan.missing, "labels": plan.labels}

    # -- the command
    def wrap(self, argv, slug, project_path, extra_ro=(), account="default", term="xterm-256color", extra_env=None):
        """The full bwrap command that runs `argv` (paths as seen inside) in the sandbox."""
        if not self.bwrap:
            raise SandboxError("bwrap is not installed")
        b = [self.bwrap, "--unshare-user", "--unshare-all", "--share-net", "--die-with-parent", "--new-session", "--cap-drop", "ALL", "--disable-userns", "--clearenv"]

        # system, read-only
        b += ["--ro-bind", "/usr", "/usr"]
        for d in ("bin", "sbin", "lib", "lib32", "lib64"):
            host = Path("/") / d
            if host.is_symlink():
                b += ["--symlink", os.readlink(host), f"/{d}"]
            elif host.is_dir():
                b += ["--ro-bind", str(host), f"/{d}"]
        for name in ETC_FILES:
            f = Path("/etc") / name
            if f.exists():
                b += ["--ro-bind", str(f.resolve()), f"/etc/{name}"]
        resolv = Path("/etc/resolv.conf")
        if resolv.exists():
            b += ["--ro-bind", str(resolv.resolve()), "/etc/resolv.conf"]
        b += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--tmpfs", SANDBOX_HOME]

        # Optimia: read-only; secrets hidden; proposals writable
        b += ["--ro-bind", str(self.root), "/optimia"]
        for hidden in ("_local", "proyectos/empresa"):
            if (self.root / hidden).is_dir():
                b += ["--tmpfs", f"/optimia/{hidden}"]
        proposals = self.root / "_propuestas"
        proposals.mkdir(exist_ok=True)
        b += ["--bind", str(proposals), "/optimia/_propuestas"]
        if self.split:  # the product's defaults (flows, agents, skills, assistants, tools), read-only
            b += ["--ro-bind", str(self.product), "/aiconsole"]
            for hidden in ("_local", "proyectos/empresa"):
                if (self.product / hidden).is_dir():
                    b += ["--tmpfs", f"/aiconsole/{hidden}"]

        # account (the login lives here)
        b += ["--bind", str(self.account_dir(account)), "/acct"]
        self.seed_account(account, ["/optimia"])
        view = self.skills_view()
        if view:
            b += ["--ro-bind", str(view), "/acct/skills"]  # read-only: a console cannot plant a skill for the next one
        if account == HOST_LOGIN:
            login = self.host_login()
            if not login:
                raise SandboxError("este equipo no tiene sesión de Claude iniciada")
            b += ["--bind", str(login), "/acct/.credentials.json"]  # the very same file, so a refreshed token is never lost

        # the project
        cwd = "/optimia"
        tool_path, tool_env = [], {}
        if slug:
            proj = Path(project_path).resolve()
            why = refused(proj, self.root, self.portal_dir, self.home)
            if why:
                raise SandboxError(f"the project folder cannot be mounted: {why}")
            cwd = f"/work/{slug}"
            b += ["--bind", str(proj), cwd]
            git = proj / ".git"
            if git.is_dir():  # a trap in the repo would run on the host the next time you use git there
                for protected in ("hooks", "config"):
                    if (git / protected).exists():
                        b += ["--ro-bind", str(git / protected), f"{cwd}/.git/{protected}"]
            ro, rw, extra_path = self.project_extras(slug)
            plan = self.tools.plan(proj, slug)
            tool_ro = []
            for p in plan.ro:
                if refused(p, self.root, self.portal_dir, self.home) is None and Path(p).exists():
                    tool_ro.append(Path(p).resolve())
            mounted = set()
            for p in [*tool_ro, *ro]:
                if p not in mounted:
                    mounted.add(p)
                    b += ["--ro-bind", str(p), str(p)]
            for p in rw:
                b += ["--bind", str(p), str(p)]
            cache = self.cache_dir(slug)
            b += ["--bind", str(cache), toolchains_mod.CACHE]
            tool_env = dict(plan.env)
            tool_path = [str(x) for x in plan.path if str(x).startswith(toolchains_mod.CACHE) or any(Path(x).resolve().is_relative_to(m) for m in mounted)]
            tool_path += [f"{cwd}/{rel}" for rel in plan.rel_path]  # node_modules/.bin, .venv/bin: the project's own tools
            tool_path += extra_path

        # what the engine needs (e.g. the claude binary)
        for host, inside in extra_ro:
            b += ["--ro-bind", str(host), inside]

        env = {"PATH": ":".join([*tool_path, "/opt/claude", "/usr/local/bin", "/usr/bin", "/bin"]), **tool_env, "HOME": SANDBOX_HOME, "LANG": os.environ.get("LANG", "C.UTF-8"), "TERM": term, "COLORTERM": "truecolor", "CLAUDE_CONFIG_DIR": "/acct", "OPTIMIA_HOME": "/optimia", "USER": "sandbox", **self.identity, **(extra_env or {})}
        for k, v in env.items():
            b += ["--setenv", k, v]
        b += ["--chdir", cwd, "--", *argv]
        return b
