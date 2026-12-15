"""Interactive consoles for the Optimia portal (phase 2).

A console is a tmux session on a private tmux server (`tmux -L optimia`, no user config) that runs one
engine (Claude Code) inside a project folder. The browser shows it through a WebSocket that talks to a
`tmux attach` running in a pty. Closing the tab only detaches: the console keeps running and can be
opened again from another device.

With a sandbox (phase 3, _web/sandbox.py) the console sees only its project, Optimia read-only and its
own account folder. Without one it runs as the user that started the server, with all their files, so
it is only offered on a loopback address and never behind a proxy (see Consoles.allowed).

Standard library only (the WebSocket protocol, RFC 6455, is written here).
"""
import base64
import fcntl
import hashlib
import json
import os
import pty
import re
import secrets
import select
import shutil
import signal
import struct
import subprocess
import termios
import threading
import time
import tomllib
from pathlib import Path
from types import SimpleNamespace

import deploy as deploy_mod
import sandbox as sandbox_mod

ID_RE = re.compile(r"^[a-f0-9]{12}$")
SLUG_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_CONSOLES = 12
MAX_MESSAGE = 1_000_000
TICKET_SECONDS = 30
TMUX = ["tmux", "-L", "optimia", "-f", "/dev/null"]


# prompts that stop a console until the owner answers (Claude Code permission and choice menus, y/n questions)
# A "[y/N]" only counts while it is the last thing on its line: once answered ("[y/N] s") it stays on screen but waits for nothing.
WAITING_RE = re.compile(r"Esc to cancel|Enter to confirm|Do you want to |(?:\(y/n\)|\[y/N\]|\[Y/n\])[ \t]*$|❯ ?1\. ", re.I | re.M)


class ConsoleError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


# ----- WebSocket (RFC 6455), just what a terminal needs -----

def accept_key(key):
    return base64.b64encode(hashlib.sha1((key + WS_GUID).encode()).digest()).decode()


def frame(opcode, payload=b""):
    head = bytes([0x80 | opcode])
    n = len(payload)
    if n < 126:
        head += bytes([n])
    elif n < 65536:
        head += bytes([126]) + struct.pack(">H", n)
    else:
        head += bytes([127]) + struct.pack(">Q", n)
    return head + payload


class ProtocolError(Exception):
    pass


class Parser:
    """Turns the bytes a browser sends into whole messages: (opcode, payload). Client frames must be masked."""

    def __init__(self):
        self.buf = b""
        self.parts = []
        self.first_opcode = None

    def feed(self, data):
        self.buf += data
        out = []
        while True:
            if len(self.buf) < 2:
                return out
            b0, b1 = self.buf[0], self.buf[1]
            fin, opcode, masked, n = b0 & 0x80, b0 & 0x0F, b1 & 0x80, b1 & 0x7F
            if b0 & 0x70:
                raise ProtocolError("reserved bits set")
            if not masked:
                raise ProtocolError("client frames must be masked")
            pos = 2
            if n == 126:
                if len(self.buf) < 4:
                    return out
                n, pos = struct.unpack(">H", self.buf[2:4])[0], 4
            elif n == 127:
                if len(self.buf) < 10:
                    return out
                n, pos = struct.unpack(">Q", self.buf[2:10])[0], 10
            if n > MAX_MESSAGE:
                raise ProtocolError("frame too large")
            if len(self.buf) < pos + 4 + n:
                return out
            mask = self.buf[pos : pos + 4]
            payload = bytes(b ^ mask[i % 4] for i, b in enumerate(self.buf[pos + 4 : pos + 4 + n]))
            self.buf = self.buf[pos + 4 + n :]
            if opcode >= 8:  # control frames: never fragmented, at most 125 bytes
                if not fin or n > 125:
                    raise ProtocolError("bad control frame")
                out.append((opcode, payload))
                continue
            if opcode in (1, 2):
                if self.parts:
                    raise ProtocolError("new message inside a fragmented one")
                self.first_opcode = opcode
            elif opcode == 0:
                if not self.parts and self.first_opcode is None:
                    raise ProtocolError("unexpected continuation")
            else:
                raise ProtocolError("unknown opcode")
            self.parts.append(payload)
            if sum(map(len, self.parts)) > MAX_MESSAGE:
                raise ProtocolError("message too large")
            if fin:
                out.append((self.first_opcode, b"".join(self.parts)))
                self.parts, self.first_opcode = [], None


def set_size(fd, cols, rows):
    cols, rows = max(10, min(int(cols), 500)), max(3, min(int(rows), 200))
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))


# ----- the manager -----

LOGIN_ENGINE = "claude-login"  # not offered in the new-console dialog: it is started by login_start
MODELS = ["", "opus", "sonnet", "haiku"]  # "" = whatever the account uses by default


# A guide is a fixed opening for a console: the text comes from here and from files in Optimia, never
# from the browser. `topic` is checked before it goes in (a project is the console's own; a concept must exist).
GUIDES = {
    "proyecto": ("asistentes/nuevo-proyecto.md", "Ayúdame a configurar este proyecto."),
    "preferencias": ("asistentes/mi-forma-de-trabajar.md", "Ayúdame a definir cómo trabajo."),
    "ensename": ("asistentes/ensename.md", "Enséñame un concepto."),
    "documentar": ("asistentes/documentar.md", "Ayúdame a documentar."),
    "artifact": ("asistentes/artifact.md", "Ayúdame a crear una página para publicar."),
}


def claude_engine(view, slug, model="", guide="", unattended=False, **_):
    """Returns (argv, files to mount read-only as [(host, inside)])."""
    host = shutil.which("claude")
    if not host:
        raise ConsoleError(409, "no encuentro `claude` en el PATH de este equipo")
    host = os.path.realpath(host)
    if view.sandboxed:
        exe, mounts = "/opt/claude/claude", [(host, "/opt/claude/claude")]
    else:
        exe, mounts = host, []
    argv = [exe, "--add-dir", view.optimia]
    shared = view.product != view.optimia
    if shared:
        argv += ["--add-dir", view.product]
    if model:
        argv += ["--model", model]
    if unattended:  # a scheduled run: nobody can answer a permission question; Bash is allowed because the sandbox is the boundary
        argv += ["--permission-mode", "acceptEdits", "--allowedTools", "WebSearch,WebFetch,Read,Write,Edit,Glob,Grep,Bash"]
    opening = f"Estás en el proyecto «{slug}». Antes de nada lee {view.optimia}/AGENTS.md y {view.optimia}/proyectos/{slug}/PROYECTO.md. Habla en español. {view.optimia} es de solo lectura salvo {view.optimia}/_propuestas/: lo que el flujo deba guardar en proyectos/, aprendizaje/ o memoria/ (ficha de la tarea, conceptos de deuda, ficha del proyecto) déjalo como propuesta en {view.optimia}/_propuestas/<nombre>/<ruta final dentro de Optimia>; la web la aplica cuando el dueño la acepta. Puedes publicar páginas en ai.jagoan.es/artifacts: si un resultado queda mejor como página (informe, panel, resumen visual) o el dueño te lo pide, prepárala en {view.optimia}/_propuestas/artifacts/<nombre>/ siguiendo asistentes/artifact.md y dile que la publique desde la pestaña Artifacts (tú no publicas). Proponlo cuando encaje, sin insistir." if slug else ""
    if opening and shared:
        opening += f" Lo de serie (flujos, agentes, skills, asistentes, plantillas; también asistentes/artifact.md) está en {view.product}, de solo lectura; si el dueño tiene su propia versión en {view.optimia}, manda la suya."
    if guide:
        opening = f"{opening} {guide}".strip()
    if opening:
        argv += ["--", opening]  # --add-dir takes several values: without `--` it would swallow the prompt
    return argv, mounts


def claude_login_engine(view, slug, **_):
    """`claude auth login` and nothing else: the console that signs an account in (see Consoles.login_start)."""
    host = shutil.which("claude")
    if not host:
        raise ConsoleError(409, "no encuentro `claude` en el PATH de este equipo")
    host = os.path.realpath(host)
    exe, mounts = ("/opt/claude/claude", [(host, "/opt/claude/claude")]) if view.sandboxed else (host, [])
    return [exe, "auth", "login", "--claudeai"], mounts


def local_engine(view, slug, path="", local=None, **_):
    """The local model (tools/ia.py chat). Runs the same inside the sandbox or on this computer."""
    if not local:
        raise ConsoleError(409, "configura [local] url y model en _local/motores.toml")
    repo = f"/work/{slug}" if view.sandboxed and slug else (path or view.optimia) if slug else view.optimia
    argv = ["python3", f"{view.product}/_tools/ia.py", "chat", "--repo", repo, "--edit"] + ([slug] if slug else [])
    return argv, [], local


ENGINES = {"claude": ("Claude Code", claude_engine), "local": ("Modelo local", local_engine), LOGIN_ENGINE: ("Iniciar sesión", claude_login_engine)}
LOGIN_URL_RE = re.compile(r"https://(?:claude\.ai|claude\.com|console\.anthropic\.com|platform\.claude\.com)/[^\s\x00-\x1f\x7f]+")
LOGIN_CODE_RE = re.compile(r"^[A-Za-z0-9_#.~=+/-]{8,400}$")  # what an authorization code looks like: nothing a shell or tmux could read as more
ACCOUNT_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,23}$")


class Consoles:
    def __init__(self, root, portal_dir, engines=None, tmux=None, sandbox=None, product=None):
        self.sandbox = sandbox
        self.root = Path(root)
        self.product = Path(product) if product else self.root  # the product's folder; the same one unless the owner keeps theirs apart
        self.meta_path = Path(portal_dir) / "consolas.json"
        self.accounts_dir = Path(portal_dir) / "cuentas"
        self.engines = engines or ENGINES
        self.tmux = tmux or TMUX
        self.tickets = {}
        self.lock = threading.Lock()

    # -- where it may run
    @staticmethod
    def allowed(loopback, behind_proxy, sandboxed=False):
        """With a sandbox, anywhere the portal runs. Without one, only on this computer and never through a proxy."""
        if not shutil.which("tmux"):
            return False
        return bool(sandboxed or (loopback and not behind_proxy))

    # -- projects
    def projects(self):
        path = self.root / "_local" / "rutas.toml"
        found = {}
        if path.exists():
            for slug, value in tomllib.loads(path.read_text()).get("rutas", {}).items():
                p = Path(str(value)).expanduser()
                if SLUG_RE.match(slug) and p.is_dir() and (self.root / "proyectos" / slug).is_dir():
                    found[slug] = p
        return found

    def options(self):
        projects = self.projects()
        tools = {}
        if self.sandbox:
            for slug, path in projects.items():
                try:
                    tools[slug] = self.sandbox.tools_for(slug, path)
                except (OSError, ValueError, sandbox_mod.SandboxError):
                    tools[slug] = {"found": [], "missing": []}
        engines = [{"id": k, "label": v[0]} for k, v in self.engines.items() if k != LOGIN_ENGINE and (k != "local" or self._local_settings())]
        return {"projects": sorted(projects), "tools": tools, "engines": engines, "accounts": self.accounts(), "models": MODELS, "deploy": deploy_mod.slugs(self.root)}

    # -- accounts (a Claude login lives in its own folder; the owner types it inside a console)
    def accounts(self):
        base = self.accounts_dir
        names = {"default"} | ({d.name for d in base.iterdir() if d.is_dir() and ACCOUNT_RE.match(d.name)} if base.is_dir() else set())
        out = []
        if self.sandbox and self.sandbox.host_login():
            out.append({"name": sandbox_mod.HOST_LOGIN, "logged_in": True, "label": "Este equipo"})
            names.discard(sandbox_mod.HOST_LOGIN)
        for n in sorted(names, key=lambda n: (n != "default", n)):
            d = base / n
            out.append({"name": n, "logged_in": (d / ".credentials.json").exists() or (d / ".claude.json").exists()})  # existence only, never the content
        return out

    def new_account(self, name):
        name = (name or "").strip().lower()
        if not ACCOUNT_RE.match(name):
            raise ConsoleError(400, "nombre de cuenta no válido (letras minúsculas, números, - y _; hasta 24)")
        if name == sandbox_mod.HOST_LOGIN or any(a["name"] == name for a in self.accounts()):
            raise ConsoleError(409, "esa cuenta ya existe")
        (self.accounts_dir / name).mkdir(parents=True, mode=0o700)
        return name

    # -- signing an account in from the web: a hidden console runs `claude auth login`; its screen is read
    # (joined lines, so a long URL comes whole) and the code the owner pastes is typed into it. The code is
    # never logged or stored here.
    def login_start(self, account):
        accounts = {a["name"]: a for a in self.accounts()}
        if account not in accounts:
            raise ConsoleError(400, "cuenta desconocida")
        if account == sandbox_mod.HOST_LOGIN:
            raise ConsoleError(409, "«Este equipo» usa el inicio de sesión del propio equipo: se inicia allí")
        for c in self.list():  # one login at a time per account
            if c.get("engine") == LOGIN_ENGINE and c.get("account") == account:
                self.close(c["id"])
        return self.create("", LOGIN_ENGINE, title=f"Iniciar sesión · {account}"[:60], account=account, cols=200, rows=24)

    def _login_console(self, cid):
        self._check(cid)
        if self._meta().get(cid, {}).get("engine") != LOGIN_ENGINE:
            raise ConsoleError(400, "esa consola no es un inicio de sesión")

    def login_state(self, cid):
        self._login_console(cid)
        meta = self._meta()[cid]
        r = self._tmux("capture-pane", "-p", "-J", "-t", self._name(cid))
        screen = r.stdout
        m = LOGIN_URL_RE.search(screen)
        done = bool(next((a["logged_in"] for a in self.accounts() if a["name"] == meta.get("account")), False))
        dead = self._tmux("list-panes", "-t", self._name(cid), "-F", "#{pane_dead}").stdout.strip() == "1"
        return {"url": m.group(0) if m else "", "logged_in": done, "ended": dead, "failed": dead and not done}

    def login_code(self, cid, code):
        self._login_console(cid)
        code = (code or "").strip()
        if not LOGIN_CODE_RE.match(code):
            raise ConsoleError(400, "ese código no tiene el formato esperado: cópialo entero, sin espacios")
        self._tmux("send-keys", "-t", self._name(cid), "-l", "--", code, check=True)
        self._tmux("send-keys", "-t", self._name(cid), "Enter", check=True)

    def _local_settings(self):
        cfg = self.root / "_local" / "motores.toml"
        try:
            data = tomllib.loads(cfg.read_text()).get("local", {}) if cfg.exists() else {}
        except (tomllib.TOMLDecodeError, OSError):
            return None
        if not data.get("url") or not data.get("model"):
            return None
        env = {"OPTIMIA_LOCAL_URL": str(data["url"]), "OPTIMIA_LOCAL_MODEL": str(data["model"])}
        if data.get("allow_remote"):
            env["OPTIMIA_LOCAL_ALLOW_REMOTE"] = "1"
        return env

    # -- tmux
    def _tmux(self, *args, check=False):
        r = subprocess.run([*self.tmux, *args], capture_output=True, text=True, timeout=20, env=self._env())
        if check and r.returncode != 0:
            raise ConsoleError(500, (r.stderr or r.stdout).strip() or "tmux failed")
        return r

    def _env(self):
        keep = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "USER", "LOGNAME", "SHELL") if k in os.environ}
        keep.update({"TERM": "xterm-256color", "COLORTERM": "truecolor", "OPTIMIA_HOME": str(self.root)})
        keep.setdefault("LANG", "C.UTF-8")
        return keep

    def _meta(self):
        try:
            return json.loads(self.meta_path.read_text())
        except (OSError, ValueError):
            return {}

    def _save_meta(self, meta):
        self.meta_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = self.meta_path.with_name(f".consolas.{secrets.token_hex(4)}.tmp")
        tmp.write_text(json.dumps(meta, indent=1))
        os.replace(tmp, self.meta_path)

    def list(self):
        r = self._tmux("list-panes", "-a", "-F", "#{session_name} #{pane_dead}")
        live = {}
        for line in r.stdout.splitlines():
            name, _, dead = line.partition(" ")
            if name.startswith("optimia-"):
                live[name[8:]] = dead.strip() == "1"
        with self.lock:
            meta = self._meta()
            gone = [i for i in meta if i not in live]
            for i in gone:
                del meta[i]
            if gone:
                self._save_meta(meta)
        return [{"id": i, "alive": not live[i], "waiting": not live[i] and self._waiting(i), **meta.get(i, {"title": i, "project": "", "engine": ""})} for i in sorted(live, key=lambda i: meta.get(i, {}).get("created", 0))]

    def _waiting(self, cid):
        """True when the bottom of the screen shows a question or permission prompt that needs the owner."""
        try:
            r = self._tmux("capture-pane", "-p", "-t", f"optimia-{cid}")
        except (OSError, subprocess.SubprocessError):
            return False
        tail = "\n".join([l for l in r.stdout.splitlines() if l.strip()][-14:])
        return bool(WAITING_RE.search(tail))

    def create(self, project, engine, title="", account="default", model="", cols=120, rows=32, guide="", topic="", prompt="", unattended=False):
        if engine not in self.engines:
            raise ConsoleError(400, "motor desconocido")
        slug = (project or "").strip()
        if slug:
            projects = self.projects()
            if slug not in projects:
                raise ConsoleError(400, "proyecto desconocido o sin ruta en _local/rutas.toml")
            cwd = projects[slug]
        else:
            cwd = self.root
        if len(self.list()) >= MAX_CONSOLES:
            raise ConsoleError(409, f"ya hay {MAX_CONSOLES} consolas; cierra alguna")
        view = self.sandbox.view() if self.sandbox else SimpleNamespace(optimia=str(self.root), product=str(self.product), sandboxed=False)
        if account not in {a["name"] for a in self.accounts()}:
            raise ConsoleError(400, "cuenta desconocida")
        if model not in MODELS:
            raise ConsoleError(400, "modelo no permitido")
        opening = self._guide_text(view, guide, slug, topic, engine)
        if prompt:  # only the scheduler passes this (never an operation of the link): the text was stored by the owner
            opening = prompt.replace("{optimia}", view.optimia)
        title = title or (GUIDES[guide][1].rstrip(".") if guide else "")
        built = self.engines[engine][1](view, slug, model=model, path=str(cwd), local=self._local_settings(), guide=opening, unattended=unattended)
        argv, mounts = built[0], built[1]
        engine_env = dict(built[2]) if len(built) > 2 else {}
        if not self.sandbox and account != "default" and engine == "claude":
            engine_env["CLAUDE_CONFIG_DIR"] = str(self.accounts_dir / account)
        if self.sandbox:
            try:
                argv = self.sandbox.wrap(argv, slug, cwd if slug else None, mounts, account=account, extra_env=engine_env)
            except sandbox_mod.SandboxError as e:
                raise ConsoleError(409, f"aislamiento: {e}")
            cwd = self.root
        if any(a.endswith(";") for a in argv):
            raise ConsoleError(400, "argumento no permitido")  # tmux would read it as a command separator
        cid = secrets.token_hex(6)
        env = self._env()
        setup = [
            "start-server", ";",
            "set-option", "-g", "remain-on-exit", "on", ";",
            "set-option", "-g", "status", "off", ";",
            "set-option", "-g", "mouse", "on", ";",
            "set-option", "-g", "history-limit", "20000", ";",
            "set-option", "-g", "escape-time", "10", ";",
            "set-option", "-g", "window-size", "latest", ";",
        ]
        if not self.sandbox:
            env.update(engine_env)
        envs = [x for k, v in env.items() for x in ("-e", f"{k}={v}")]
        self._tmux(*setup, "new-session", "-d", "-s", f"optimia-{cid}", "-c", str(cwd), "-x", str(self._clamp(cols, 20, 300, 120)), "-y", str(self._clamp(rows, 5, 100, 32)), *envs, *argv, check=True)
        with self.lock:
            meta = self._meta()
            meta[cid] = {"title": (title or slug or "Optimia")[:60], "project": slug, "engine": engine, "account": account, "model": model, "created": int(time.time())}
            self._save_meta(meta)
        return cid

    def close(self, cid):
        self._check(cid)
        self._tmux("kill-session", "-t", f"={self._name(cid)}")
        with self.lock:
            meta = self._meta()
            meta.pop(cid, None)
            self._save_meta(meta)

    def _guide_text(self, view, guide, slug, topic, engine):
        if not guide:
            return ""
        if guide not in GUIDES:
            raise ConsoleError(400, "guion desconocido")
        if engine != "claude":
            raise ConsoleError(400, "los guiones solo funcionan con Claude")
        script, ask = GUIDES[guide]
        if guide == "proyecto" and not slug:
            raise ConsoleError(400, "este guion necesita un proyecto")
        where = view.optimia if (self.root / script).is_file() else view.product  # the owner's script wins over the default
        text = f"{ask} Sigue las instrucciones de {where}/{script}."
        if guide == "ensename":
            if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", topic or ""):
                raise ConsoleError(400, "concepto no válido")
            if not (self.root / "aprendizaje" / "mapa" / f"{topic}.md").is_file():
                raise ConsoleError(404, "ese concepto no existe")
            text += f" El concepto es {view.optimia}/aprendizaje/mapa/{topic}.md."
        if guide == "documentar":
            entrada = f"proyectos/{slug}/documentacion/entrada" if slug else "documentos/entrada"
            if not (self.root / entrada / "instrucciones.md").is_file():
                raise ConsoleError(409, "primero sube los documentos y escribe las instrucciones")
            text += f" La entrada está en {view.optimia}/{entrada}/ (instrucciones.md y los documentos)."
        return text

    @staticmethod
    def _clamp(value, low, high, default):
        try:
            return max(low, min(int(value), high))
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _name(cid):
        return f"optimia-{cid}"

    def _check(self, cid):
        if not ID_RE.match(cid or ""):
            raise ConsoleError(400, "id de consola no válido")
        if self._tmux("has-session", "-t", f"={self._name(cid)}").returncode != 0:
            raise ConsoleError(404, "esa consola ya no existe")

    # -- one-time tickets for the WebSocket (a browser cannot add headers to it)
    def issue_ticket(self, cid, user):
        self._check(cid)
        ticket = secrets.token_urlsafe(24)
        with self.lock:
            now = time.time()
            self.tickets = {t: v for t, v in self.tickets.items() if v[2] > now}
            self.tickets[ticket] = (cid, user, now + TICKET_SECONDS)
        return ticket

    def redeem_ticket(self, ticket, cid, user):
        with self.lock:
            v = self.tickets.pop(ticket or "", None)
        return bool(v and v[0] == cid and v[1] == user and v[2] > time.time())

    # -- attach
    def attach(self, cid, cols, rows):
        self._check(cid)
        master, slave = pty.openpty()
        set_size(master, cols, rows)
        proc = subprocess.Popen([*self.tmux, "attach-session", "-t", f"={self._name(cid)}"], stdin=slave, stdout=slave, stderr=slave, close_fds=True, start_new_session=True, env=self._env())
        os.close(slave)
        return proc, master

    def bridge(self, sock, cid, cols, rows, still_valid):
        """Copy bytes between the browser and the console until either side ends."""
        proc, master = self.attach(cid, cols, rows)
        parser = Parser()
        sock.settimeout(30)
        last_ping = time.time()
        try:
            while True:
                ready, _, _ = select.select([sock, master], [], [], 5)
                now = time.time()
                if not still_valid():
                    sock.sendall(frame(8, struct.pack(">H", 4401) + b"session ended"))
                    return
                if now - last_ping > 25:
                    sock.sendall(frame(9))
                    last_ping = now
                if sock in ready:
                    data = sock.recv(65536)
                    if not data:
                        return
                    for opcode, payload in parser.feed(data):
                        if opcode == 8:
                            sock.sendall(frame(8, payload[:2]))
                            return
                        if opcode == 9:
                            sock.sendall(frame(10, payload))
                        elif opcode == 1:
                            self._client_message(master, payload, proc)
                if master in ready:
                    try:
                        out = os.read(master, 65536)
                    except OSError:
                        out = b""
                    if not out:
                        sock.sendall(frame(8, struct.pack(">H", 1000) + b"console closed"))
                        return
                    sock.sendall(frame(2, out))
        except (ProtocolError, OSError):
            return
        finally:
            try:
                proc.send_signal(signal.SIGHUP)  # detaches; the console itself keeps running
                proc.wait(timeout=3)
            except Exception:
                proc.kill()
            try:
                os.close(master)
            except OSError:
                pass

    @staticmethod
    def _client_message(master, payload, proc=None):
        try:
            msg = json.loads(payload)
        except ValueError:
            return
        if not isinstance(msg, dict):
            return
        if msg.get("t") == "i" and isinstance(msg.get("d"), str):
            os.write(master, msg["d"].encode("utf-8", "replace")[:65536])
        elif msg.get("t") == "r":
            try:
                set_size(master, msg.get("c", 80), msg.get("r", 24))
            except (TypeError, ValueError, OverflowError, OSError):
                return
            # The pty is not tmux's controlling terminal (it was handed over as stdin, not opened by
            # a session leader), so the kernel never raises SIGWINCH: without this tmux keeps the
            # size the console had when it attached.
            if proc is not None:
                try:
                    proc.send_signal(signal.SIGWINCH)
                except OSError:
                    pass
