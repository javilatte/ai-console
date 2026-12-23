#!/usr/bin/env python3
"""AI Console: a small web page to read and edit your knowledge folder, see its map and its Git state.

    python3 -I _web/server.py [--port 4747] [--host 127.0.0.1]

It edits the files of the folder and nothing else. It starts no agent, runs no model and opens no console.
Standard library only. See _web/CONTEXT.md for what it can and cannot do.

Safety rules (each one has a test in test_server.py):
  - Every request to /api (except login) needs a session: user, password and a TOTP code (see auth.py).
    Writes also need the session's CSRF token, a matching Origin and application/json.
  - It listens on 127.0.0.1 unless you pass --host. The Host header must be one of the known names, so
    a web page on another site (DNS rebinding) cannot talk to it.
  - A path must stay inside the workspace after links are resolved.
  - Only text files of known kinds can be written. Code (.py, .sh, services) can be read, never written.
  - Folders with a SOURCE.md (third-party skills, principles) are read-only.
  - A write needs the hash of the version that was loaded. If the file changed meanwhile: 409.
  - Git and the checks run with fixed argument lists. User text is never put in a shell.
"""
import unicodedata
import argparse
import fcntl
import http.cookies
import hashlib
import hmac
import json
import os
import stat
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import tomllib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import auth  # noqa: E402
import layers  # noqa: E402
import sync as syncmod  # noqa: E402
import webauthn  # noqa: E402

def ascii_fold(text):
    """Lowercase without accents, so a name from «Genérica» reads generica, not gen-rica."""
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()


PRODUCT = layers.PRODUCT  # this repo: flows, agents, skills, assistants, tools
ROOT = layers.home()  # the owner's folder (the same folder unless AICONSOLE_HOME says otherwise)
KNOWLEDGE_LAYER = PRODUCT  # where a device gets flows, agents and commands the owner's folder lacks
STATIC = Path(__file__).resolve().parent / "static"

COOKIE = "optimia_session"
SECURE_COOKIE = "__Host-optimia"
MAX_FILE = 1_000_000
MAX_BODY = 2_000_000
EDIT_SUFFIXES = {".md", ".toml", ".txt", ".json", ".yaml", ".yml"}
EDIT_NAMES = {".gitignore", ".gitattributes", "ACTIVAS"}
GENERATED = {"aprendizaje/mapa/_index.md", "aprendizaje/repaso/cola.md", "aprendizaje/deuda.md"}
# This computer's own state (users, keys, accounts, routes, sandbox rules): decides what runs here, so the
# editor (which a stolen session or a compromised portal can drive) never reads or writes it.
PRIVATE_TOP = {"_local"}
HIDDEN_DIRS = {".git", "__pycache__", "node_modules", ".pytest_cache", ".venv", ".mypy_cache", ".ruff_cache", ".tox"}
COMMIT_RE = re.compile(r"^(feat|fix|docs|chore|refactor|test|style|perf|build|ci|revert)(\([a-z0-9][a-z0-9-]*\))?!?: \S.{0,71}$")
AI_TRAILER_RE = re.compile(r"co-authored-by|claude|anthropic|generated with|🤖", re.I)

STATIC_TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png", ".webmanifest": "application/manifest+json", ".woff2": "font/woff2"}


PAGE_CSP = "default-src 'self'; style-src 'self'; script-src 'self'; connect-src 'self'; font-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"


class ApiError(Exception):
    def __init__(self, status, message, **extra):
        super().__init__(message)
        self.status, self.message, self.extra = status, message, extra


# ----- paths -----

def resolve(rel, must_exist=True):
    """Turn a workspace-relative path into a safe absolute one, or raise."""
    if not isinstance(rel, str) or not rel or "\0" in rel or rel.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", rel):
        raise ApiError(400, "invalid path")
    parts = rel.replace("\\", "/").split("/")
    if any(p in ("", ".", "..") for p in parts) or any(p in HIDDEN_DIRS for p in parts):
        raise ApiError(400, "invalid path")
    if parts[0] in PRIVATE_TOP:
        raise ApiError(403, "esa carpeta es de este equipo y no se edita desde aquí")
    target = (ROOT / "/".join(parts)).resolve()
    if target != ROOT and ROOT not in target.parents:
        raise ApiError(403, "path leaves the workspace")
    if target != ROOT and target.relative_to(ROOT).parts[0] in PRIVATE_TOP:
        raise ApiError(403, "esa carpeta es de este equipo y no se edita desde aquí")
    if must_exist and not target.exists():
        raise ApiError(404, "not found")
    return target


def rel_of(path):
    return path.relative_to(ROOT).as_posix()


def is_third_party(path):
    """True if the file sits under a folder that carries a SOURCE.md: pinned, read-only."""
    for parent in path.parents:
        if parent == ROOT or ROOT not in parent.parents:
            break
        if (parent / "SOURCE.md").exists():
            return True
    return False


def is_editable(path):
    rel = rel_of(path)
    if rel in GENERATED or is_third_party(path):
        return False
    return path.suffix in EDIT_SUFFIXES or path.name in EDIT_NAMES


def sha(data):
    return hashlib.sha256(data).hexdigest()


# ----- files -----

def list_dir(rel):
    base = ROOT if rel in ("", ".") else resolve(rel)
    if not base.is_dir():
        raise ApiError(400, "not a folder")
    entries = []
    for p in sorted(base.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
        if p.name in HIDDEN_DIRS or (base == ROOT and p.name in PRIVATE_TOP):
            continue
        try:
            real = p.resolve()
            if real != ROOT and ROOT not in real.parents:
                continue  # a link that leaves the workspace is not shown
        except OSError:
            continue
        entries.append({
            "name": p.name,
            "path": rel_of(p),
            "type": "dir" if p.is_dir() else "file",
            "editable": p.is_file() and is_editable(p),
            "third": is_third_party(p) if p.is_file() else (p / "SOURCE.md").exists(),
        })
    return entries


def read_file(rel):
    p = resolve(rel)
    if not p.is_file():
        raise ApiError(400, "not a file")
    if p.stat().st_size > MAX_FILE:
        raise ApiError(413, "file too large to edit here")
    data = p.read_bytes()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise ApiError(415, "not a text file")
    return {"path": rel_of(p), "content": text, "sha": sha(data), "editable": is_editable(p), "third": is_third_party(p), "generated": rel_of(p) in GENERATED}


def warning_for(path, text):
    if path.suffix == ".toml":
        try:
            tomllib.loads(text)
        except tomllib.TOMLDecodeError as e:
            return f"TOML no válido: {e}"
    if path.suffix == ".json":
        try:
            json.loads(text)
        except ValueError as e:
            return f"JSON no válido: {e}"
    return None


def _tool_config(rel):
    """Files that make an AI tool run commands or load servers (.claude/, .mcp.json): never written from the editor."""
    parts = str(rel).replace("\\", "/").split("/")
    return ".claude" in parts or parts[-1] == ".mcp.json"


def write_file(rel, content, base):
    if _tool_config(rel):
        raise ApiError(403, "this file is read-only here")
    p = resolve(rel)
    if not p.is_file():
        raise ApiError(400, "not a file")
    if not is_editable(p):
        raise ApiError(403, "this file is read-only here")
    if not isinstance(content, str) or len(content.encode("utf-8")) > MAX_FILE:
        raise ApiError(413, "content too large")
    current = sha(p.read_bytes())
    if base != current:
        raise ApiError(409, "the file changed on disk after you opened it", sha=current)
    data = content.encode("utf-8")
    tmp = p.with_name(f".{p.name}.{secrets.token_hex(4)}.tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, p)
    finally:
        tmp.unlink(missing_ok=True)
    return {"sha": sha(data), "warning": warning_for(p, content)}


def create_file(rel, content=""):
    if _tool_config(rel):
        raise ApiError(403, "this file is read-only here")
    p = resolve(rel, must_exist=False)
    if p.exists():
        raise ApiError(409, "already exists")
    if p.suffix not in EDIT_SUFFIXES and p.name not in EDIT_NAMES:
        raise ApiError(400, "only .md, .toml, .txt, .json and .yaml files can be created here")
    if is_third_party(p) or rel_of(p) in GENERATED:
        raise ApiError(403, "this folder is read-only here")
    if len(content.encode("utf-8")) > MAX_FILE:
        raise ApiError(413, "content too large")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    return {"path": rel_of(p), "sha": sha(content.encode("utf-8"))}


def delete_file(rel):
    """Move to _local/papelera/ instead of deleting for good."""
    p = resolve(rel)
    if not p.is_file() or not is_editable(p):
        raise ApiError(403, "this file cannot be deleted here")
    trash = ROOT / "_local" / "papelera"
    trash.mkdir(parents=True, exist_ok=True)
    dest = trash / f"{time.strftime('%Y%m%d-%H%M%S')}-{rel_of(p).replace('/', '__')}"
    path = rel_of(p)
    shutil.move(str(p), dest)
    return {"movedTo": rel_of(dest), "path": path}


def search(query, include_ecc=False):
    query = (query or "").strip()
    if len(query) < 2:
        raise ApiError(400, "type at least 2 characters")
    needle = query.lower()
    hits = []
    for dirpath, dirs, files in os.walk(ROOT):
        if Path(dirpath) == ROOT:
            dirs[:] = [d for d in dirs if d not in PRIVATE_TOP]
        dirs[:] = sorted(d for d in dirs if d not in HIDDEN_DIRS and not (not include_ecc and Path(dirpath, d) == ROOT / "skills" / "ecc"))
        for name in sorted(files):
            p = Path(dirpath, name)
            if p.suffix not in EDIT_SUFFIXES and p.name not in EDIT_NAMES:
                continue
            try:
                st = os.lstat(p)
            except OSError:
                continue
            if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_FILE:  # a FIFO planted by a console would block the read forever
                continue
            try:
                lines = p.read_text(encoding="utf-8").splitlines()
            except (UnicodeDecodeError, OSError):
                continue
            for i, line in enumerate(lines, 1):
                if needle in line.lower():
                    hits.append({"path": rel_of(p), "line": i, "text": line.strip()[:160]})
                    if len(hits) >= 200:
                        return hits
    return hits


# ----- tools (fixed argument lists) -----

def run(args, timeout=120, env=None, strip=True):
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C.UTF-8", "AICONSOLE_HOME": str(ROOT), **(env or {})}
    try:
        r = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return 124, "timed out"
    out = r.stdout + r.stderr
    return r.returncode, out.strip() if strip else out


# ----- Git: the folder is the source of truth, Git carries it between computers -----
# Pull before editing, commit and push on saving. On a clash the web stops and says so: it never resolves anything
# by itself and never overwrites a change. The lock is the one _tools/sync.sh takes, so the two never run at once.

GIT_ENV = {"GIT_ALLOW_PROTOCOL": "https:ssh", "GIT_TERMINAL_PROMPT": "0", "GIT_SSH_COMMAND": "ssh -o BatchMode=yes -o ConnectTimeout=15"}
GIT_LOCK = Path(os.environ.get("TMPDIR") or "/tmp") / "optimia-sync.lock"
GIT_LOCK_WAIT = 30
_git_thread_lock = threading.Lock()


class git_lock:
    """Holds the sync lock (threads of this server and other processes alike)."""

    def __enter__(self):
        if not _git_thread_lock.acquire(timeout=GIT_LOCK_WAIT):
            raise ApiError(503, "Git está ocupado; reintenta en unos segundos")
        self.f = open(GIT_LOCK, "a")
        end = time.time() + GIT_LOCK_WAIT
        while True:
            try:
                fcntl.flock(self.f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except BlockingIOError:
                if time.time() > end:
                    self.f.close()
                    _git_thread_lock.release()
                    raise ApiError(503, "una sincronización está en marcha; reintenta en unos segundos")
                time.sleep(0.2)

    def __exit__(self, *exc):
        self.f.close()
        _git_thread_lock.release()


def _git_dir_has(name):
    code, out = run(["git", "rev-parse", "--git-path", name])
    return code == 0 and (ROOT / out).exists()


def _upstream():
    code, up = run(["git", "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"])
    if code == 0 and up:
        return up
    _, branch = run(["git", "rev-parse", "--abbrev-ref", "HEAD"])
    code, _ = run(["git", "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{branch}"])
    return f"origin/{branch}" if code == 0 else ""


def git_status():
    """Where this copy stands, from what is already known (no network)."""
    code, out = run(["git", "status", "--porcelain", "-uall"], strip=False)  # the first column may be a space
    if code != 0:
        raise ApiError(500, out.strip() or "git failed")
    changes = [{"state": line[:2].strip() or "?", "path": line[3:].strip().strip('"')} for line in out.splitlines() if line.strip()]
    _, branch = run(["git", "rev-parse", "--abbrev-ref", "HEAD"])
    _, remotes = run(["git", "remote"])
    up = _upstream() if remotes.strip() else ""
    ahead = behind = 0
    if up:
        code, counts = run(["git", "rev-list", "--left-right", "--count", f"HEAD...{up}"])
        if code == 0 and len(counts.split()) == 2:
            ahead, behind = (int(n) for n in counts.split())
    stuck = _git_dir_has("rebase-merge") or _git_dir_has("rebase-apply") or _git_dir_has("MERGE_HEAD")
    return {"branch": branch, "hasRemote": bool(remotes.strip()), "upstream": up, "ahead": ahead, "behind": behind, "changes": changes, "stuck": stuck}


def _pull_locked():
    state = git_status()
    if state["stuck"]:
        raise ApiError(409, "Git está a medio fusionar en este ordenador. Resuélvelo a mano (git status) antes de editar desde aquí.", conflict=True, git=state)
    if not state["hasRemote"]:
        return {**state, "offline": False}
    code, out = run(["git", "fetch", "--quiet", "origin"], timeout=60, env=GIT_ENV)
    if code != 0:
        return {**git_status(), "offline": True}
    state = git_status()
    if not state["behind"]:
        return {**state, "offline": False}
    tracked = [c["path"] for c in state["changes"] if c["state"] != "??"]
    if tracked:
        raise ApiError(409, "Hay cambios sin guardar en este ordenador y llegan cambios de otro. No mezclo nada: guarda o deshaz esos cambios a mano.", conflict=True, files=tracked[:20], git=state)
    code, out = run(["git", "rebase", "--quiet", state["upstream"]], timeout=60)
    if code != 0:
        _, clash = run(["git", "diff", "--name-only", "--diff-filter=U"])
        run(["git", "rebase", "--abort"])
        raise ApiError(409, "Tus cambios chocan con los de otro ordenador. No he tocado nada: resuélvelo a mano (git pull --rebase).", conflict=True, files=clash.splitlines()[:20], git=git_status())
    return {**git_status(), "offline": False}


def git_pull():
    """Brings what the other computers saved. Stops on a clash; never resolves it."""
    with git_lock():
        return _pull_locked()


def _push_locked():
    state = git_status()
    if not state["hasRemote"] or not state["ahead"] and state["upstream"]:
        return {**state, "pushed": False, "pushError": ""}
    code, out = run(["git", "push", "--quiet", "origin", "HEAD"], timeout=120, env=GIT_ENV)
    if code != 0:
        line = out.splitlines()[-1][:200] if out else "sin detalle"
        return {**git_status(), "pushed": False, "pushError": line}
    return {**git_status(), "pushed": True, "pushError": ""}


def git_push():
    with git_lock():
        return _push_locked()


def commit_message(paths, verb):
    first = paths[0]
    top = first.split("/")[0] if "/" in first else "workspace"
    scope = re.sub(r"[^a-z0-9-]", "", top.lower()).strip("-") or "workspace"
    name = first.rsplit("/", 1)[-1] if len(paths) == 1 else f"{len(paths)} files"
    return f"docs({scope}): {verb} {name}"[:80]


def _commit_locked(paths, message):
    """Commits exactly these paths (nothing else that is lying around). Returns False if they did not change."""
    if not COMMIT_RE.match(message) or AI_TRAILER_RE.search(message):
        raise ApiError(500, "mensaje de commit no válido")
    code, out = run([sys.executable, "-I", str(PRODUCT / "_tools" / "scan-secrets.py")])
    if code != 0:
        raise ApiError(422, "posible secreto en la carpeta; no se hace el commit", output=out[-400:])
    code, out = run(["git", "add", "-A", "--", *paths])
    if code != 0:
        raise ApiError(500, out or "git add failed")
    code, _ = run(["git", "diff", "--cached", "--quiet", "--", *paths])
    if code == 0:
        return False
    code, out = run(["git", "commit", "--quiet", "-m", message, "--", *paths])
    if code != 0:
        raise ApiError(500, out or "git commit failed")
    return True


def saved(change, paths, verb):
    """Pull, apply the change, commit those paths and push, all under the sync lock. `change()` does the writing."""
    with git_lock():
        _pull_locked()
        result = change()
        written = [p for p in (paths(result) if callable(paths) else paths) if p]
        committed = _commit_locked(written, commit_message(written, verb)) if written else False
        state = _push_locked() if committed else {**git_status(), "pushed": False, "pushError": ""}
    return {**result, "committed": committed, "git": state}


def git_diff(rel, commit=None):
    """Working-tree diff of a path, or the diff one accepted sync batch made to it."""
    if commit:
        if not re.fullmatch(r"[0-9a-f]{7,64}", str(commit)):
            raise ApiError(400, "commit no válido")
        p = resolve(rel, must_exist=False)
        code, out = run(["git", "show", "--format=", "--no-ext-diff", str(commit), "--", rel_of(p)])
        if code != 0:
            raise ApiError(404, "ese commit no está en este servidor")
        return {"diff": (out or "(sin cambios en ese lote)")[:60_000], "commit": str(commit), "path": rel_of(p)}
    p = resolve(rel)
    code, out = run(["git", "diff", "HEAD", "--", rel_of(p)])
    if not out:
        out = "(archivo nuevo o sin cambios)"
    return {"diff": out[:60_000]}


PROPOSAL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
PROPOSAL_REFUSED = {"_propuestas", "_local", ".claude", ".git"}
# Everything is a change of rules except plain data folders: a proposal is written by a console that may be
# following a hostile repo, and what lands in instructions or tool config steers every later console.
DATA_PREFIXES = ("aprendizaje/", "documentos/", "proyectos/")
MAX_PROPOSAL_FILES = 100
# A task's evidence may include screenshots: images are accepted only there, small, and only if they really start like one.
def proposal_sensitive(rel):
    if rel.rsplit("/", 1)[-1] in ("AGENTS.md", "CLAUDE.md", "GEMINI.md", "SKILL.md"):
        return True
    if rel.startswith("proyectos/_plantilla") or rel.endswith("PROYECTO.md") or rel.endswith("CONTEXT.md"):
        return True
    return not rel.startswith(DATA_PREFIXES)


def proposal_dir(name):
    base = ROOT / "_propuestas" / str(name)
    if not PROPOSAL_RE.match(str(name)) or base.is_symlink() or not base.is_dir():
        raise ApiError(404, "esa propuesta no existe")
    return base


def _proposal_paths(base):
    """Every file or link in the set, without following links and without walking an unbounded tree."""
    found, seen = [], 0
    for dirpath, dirs, files in os.walk(base):
        for d in list(dirs):
            if (Path(dirpath) / d).is_symlink():
                found.append(Path(dirpath) / d)
                dirs.remove(d)
        found += [Path(dirpath) / f for f in files]
        seen += len(dirs) + len(files)
        if seen > MAX_PROPOSAL_FILES * 4 or len(found) > MAX_PROPOSAL_FILES:
            raise ApiError(413, "la propuesta tiene demasiados archivos")
    return sorted(found)


def _read_without_links(base, rel, limit=None):
    """The bytes of base/rel, opened one step at a time so no step can be a link, as a regular file within MAX_FILE.
    Checking and reading are the same act: a console swapping the file in between gains nothing."""
    fds = []
    try:
        fds.append(os.open(base, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW))
        parts = rel.split("/")
        for part in parts[:-1]:
            fds.append(os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fds[-1]))
        fds.append(os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fds[-1]))
        st = os.fstat(fds[-1])
        if not stat.S_ISREG(st.st_mode):
            raise ApiError(400, "no es un archivo normal (¿enlace?)")
        limit = limit or MAX_FILE
        if st.st_size > limit:
            raise ApiError(413, "demasiado grande")
        chunks, left = [], limit + 1
        while left > 0:
            chunk = os.read(fds[-1], min(65536, left))
            if not chunk:
                break
            chunks.append(chunk)
            left -= len(chunk)
        data = b"".join(chunks)
        if len(data) > limit:
            raise ApiError(413, "demasiado grande")
        return data
    except OSError:
        raise ApiError(400, "es un enlace simbólico o no se puede leer")
    finally:
        for fd in fds:
            os.close(fd)


def proposal_files(name):
    """The files of a set, checked. Each item keeps the exact bytes it checked in `_data`; callers write those, never re-read."""
    base = proposal_dir(name)
    out = []
    for f in _proposal_paths(base):
        rel = f.relative_to(base).as_posix()
        try:
            rel.encode("utf-8")
            clean = not any(ord(c) < 32 for c in rel)
        except UnicodeEncodeError:
            clean = False
        if not clean:  # a name that can't travel as JSON (or hides control characters) is shown escaped and refused
            out.append({"path": rel.encode("utf-8", "backslashreplace").decode("ascii", "replace").replace("\n", "?"), "status": "", "error": "el nombre del archivo no es válido", "sensitive": True, "sha": ""})
            continue
        item = {"path": rel, "status": "", "error": "", "sensitive": proposal_sensitive(rel), "sha": ""}
        try:
            if any(part.startswith(".") for part in rel.split("/")) or rel.endswith(".mcp.json"):
                raise ApiError(403, "los archivos ocultos y de configuración de herramientas no se cambian desde una propuesta")
            dest = resolve(rel, must_exist=False)
            if rel.split("/")[0] in PROPOSAL_REFUSED:
                raise ApiError(403, "esa ruta no se puede cambiar desde una propuesta")
            if not (dest.suffix in EDIT_SUFFIXES or dest.name in EDIT_NAMES) or is_third_party(dest) or rel in GENERATED:
                raise ApiError(403, "ese archivo es de solo lectura aquí")
            if dest.exists() and not dest.is_file():
                raise ApiError(409, "el destino no es un archivo")
            data = _read_without_links(base, rel)
            data.decode("utf-8")
            item["_data"] = data
            item["sha"] = sha(data)
            item["status"] = "nuevo" if not dest.exists() else ("igual" if dest.read_bytes() == data else "cambia")
        except ApiError as e:
            item["error"] = e.message
        except UnicodeDecodeError:
            item["error"] = "no es texto"
        out.append(item)
    return out


def proposal_digest(files):
    """One fingerprint of what the owner is shown: apply only goes ahead if the set is still exactly this."""
    return sha("\n".join(f"{f['path']}\0{f['sha']}\0{f['error']}" for f in files).encode("utf-8", "surrogateescape"))


PROPOSAL_STALE_DAYS = 14  # captured but never reviewed is another way of losing it


def proposal_meta(state):
    """Origin metadata the sync API kept apart from the sets, newest entry per name."""
    if state is None:
        return {}
    try:
        entries = json.loads((state.portal_dir / "propuestas.json").read_text())
    except (OSError, ValueError):
        return {}
    return {e["name"]: e for e in entries if isinstance(e, dict) and e.get("name")}


def _proposal_meta_write(state, entries):
    state.portal_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = state.portal_dir / f".propuestas.{secrets.token_hex(4)}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as fh:
        json.dump(entries[-200:], fh, ensure_ascii=False)
    os.replace(tmp, state.portal_dir / "propuestas.json")


def proposal_meta_add(state, entry):
    try:
        entries = json.loads((state.portal_dir / "propuestas.json").read_text())
    except (OSError, ValueError):
        entries = []
    entries.append(entry)
    _proposal_meta_write(state, entries)


def proposal_meta_drop(state, name):
    if state is None:
        return
    try:
        entries = json.loads((state.portal_dir / "propuestas.json").read_text())
    except (OSError, ValueError):
        return
    _proposal_meta_write(state, [e for e in entries if e.get("name") != name])


def proposals_list(state=None, now=None):
    root = ROOT / "_propuestas"
    meta = proposal_meta(state)
    now = int(time.time() if now is None else now)
    sets, notes = [], []
    if root.is_dir():
        for p in sorted(root.iterdir())[:200]:
            if p.name.startswith("."):
                continue
            if p.is_dir() and not p.is_symlink() and PROPOSAL_RE.match(p.name):
                if len(sets) >= 50:
                    continue
                try:
                    files = proposal_files(p.name)
                    if not files:  # only empty folders: nothing to review
                        continue
                    origin = meta.get(p.name, {})
                    born = int(origin.get("t") or p.stat().st_mtime)
                    age_days = max(0, (now - born) // 86400)
                    entry = {"name": p.name, "files": [{k: v for k, v in f.items() if k != "_data"} for f in files],
                             "digest": proposal_digest(files), "origin": origin or None,
                             "age_days": age_days, "stale": age_days >= PROPOSAL_STALE_DAYS}
                except Exception as e:  # one broken set (odd file names, ...) must not hide the others
                    msg = e.message if isinstance(e, ApiError) else "no se puede leer esta propuesta"
                    origin = meta.get(p.name, {})
                    born = int(origin.get("t") or p.stat().st_mtime)
                    age_days = max(0, (now - born) // 86400)
                    entry = {"name": p.name, "files": [{"path": "(propuesta)", "status": "", "error": msg, "sensitive": False, "sha": ""}],
                             "digest": "", "origin": origin or None, "age_days": age_days,
                             "stale": age_days >= PROPOSAL_STALE_DAYS}
                sets.append(entry)
            elif p.is_file() and p.suffix == ".md" and p.name != "CONTEXT.md":
                notes.append(p.name)
    return {"sets": sets, "notes": notes[:50]}


def proposal_apply(name, digest, skip=False):
    """Writes the whole set. With `skip`, files that cannot be applied are left out (and go with the set when it is removed)."""
    every = proposal_files(name)
    bad = [f"{f['path']}: {f['error']}" for f in every if f["error"]]
    files = [f for f in every if not f["error"]] if skip else every
    if (bad and not skip) or not files:
        raise ApiError(422, "no se puede aplicar: " + ("; ".join(bad) if bad else "la propuesta está vacía"))
    if not isinstance(digest, str) or digest != proposal_digest(every):
        raise ApiError(409, "la propuesta ha cambiado desde que la abriste; vuelve a revisarla")
    base = proposal_dir(name)
    staged = []
    try:
        for f in files:  # stage everything first, so a failure leaves the workspace untouched
            dest = resolve(f["path"], must_exist=False)
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_name(f".{dest.name}.{secrets.token_hex(4)}.tmp")
            tmp.write_bytes(f["_data"])
            staged.append((tmp, dest))
        for tmp, dest in staged:
            os.replace(tmp, dest)
    finally:
        for tmp, _ in staged:
            tmp.unlink(missing_ok=True)
    shutil.rmtree(base)
    return {"applied": [f["path"] for f in files if f["status"] != "igual"]}


def proposal_discard(name):
    shutil.rmtree(proposal_dir(name))
    return {"ok": True}


def knowledge():
    """The concept tree and the knowledge debt, as the owner's own script computes them."""
    code, out = run([sys.executable, "-I", str(PRODUCT / "_tools" / "aprendizaje.py"), "graph"], timeout=30)
    if code != 0:
        raise ApiError(500, "no se pudo leer el mapa de conceptos", output=out[-400:])
    try:
        return json.loads(out)
    except ValueError:
        raise ApiError(500, "el mapa de conceptos no es válido", output=out[-400:])


# ----- ideas: captured in conversation, incorporated only as a reviewable proposal -----

IDEA_STATES = ("nueva", "en-revision", "aceptada", "descartada", "incorporada")


def _idea_slug(title):
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_fold(title)).strip("-")[:48] or "idea"
    return slug


def _frontmatter(text):
    """Flat key: value fields of a leading --- block, plus the body after it."""
    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---\n", 4)
    if end < 0:
        return {}, text
    fields = {}
    for line in text[4:end].splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            fields[key.strip()] = value.strip()
    return fields, text[end + 5:]


def _idea_text(title, text, project, origin, scope):
    lines = ["---", f"titulo: {title}", "estado: nueva", f"ambito: {scope}"]
    if project:
        lines.append(f"proyecto: {project}")
    lines += [f"origen: {origin}", f"fecha: {time.strftime('%Y-%m-%d')}", "---", "", f"# {title}", "", text.strip(), ""]
    return "\n".join(lines)


def ideas_list():
    base = ROOT / "ideas"
    out = []
    if base.is_dir() and not base.is_symlink():
        for p in sorted(base.glob("*.md"), reverse=True)[:200]:
            if p.is_symlink() or not p.is_file():
                continue
            try:
                fields, body = _frontmatter(p.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError):
                continue
            out.append({"path": rel_of(p), "title": fields.get("titulo") or p.stem,
                        "estado": fields.get("estado") if fields.get("estado") in IDEA_STATES else "nueva",
                        "proyecto": fields.get("proyecto", ""), "origen": fields.get("origen", ""),
                        "ambito": fields.get("ambito", "personal"), "fecha": fields.get("fecha", ""),
                        "text": body.strip()[:2000]})
    return {"ideas": out, "states": list(IDEA_STATES)}


def _set_idea_state(rel, estado):
    if estado not in IDEA_STATES:
        raise ApiError(400, "estado de idea no válido")
    p = resolve(rel)
    if rel_of(p).split("/")[0] != "ideas" or p.suffix != ".md" or not p.is_file():
        raise ApiError(400, "esa ruta no es una idea")
    fields, body = _frontmatter(p.read_text(encoding="utf-8"))
    fields["estado"] = estado
    order = ["titulo", "estado", "ambito", "proyecto", "origen", "fecha"]
    head = ["---"] + [f"{k}: {fields[k]}" for k in order if fields.get(k)] + \
           [f"{k}: {v}" for k, v in fields.items() if k not in order] + ["---", ""]
    p.write_text("\n".join(head) + body.lstrip("\n"), encoding="utf-8")
    return {"path": rel_of(p), "estado": estado}


def idea_incorporate(state, rel, target):
    """An accepted idea becomes a proposal over the project plan. The plan is never edited here."""
    p = resolve(rel)
    if rel_of(p).split("/")[0] != "ideas" or not p.is_file():
        raise ApiError(400, "esa ruta no es una idea")
    fields, body = _frontmatter(p.read_text(encoding="utf-8"))
    if fields.get("estado") not in ("aceptada", "en-revision", "nueva"):
        raise ApiError(409, "solo una idea aceptada (o en revisión) se incorpora a un plan")
    if not isinstance(target, str) or not target:
        raise ApiError(400, "di a qué plan va la idea (ruta destino)")
    dest = resolve(target, must_exist=False)
    target_rel = rel_of(dest)
    if target_rel.split("/")[0] in PROPOSAL_REFUSED or _tool_config(target_rel) or is_third_party(dest):
        raise ApiError(403, "ese destino no se puede cambiar desde una propuesta")
    if dest.suffix not in EDIT_SUFFIXES:
        raise ApiError(400, "el plan destino tiene que ser un archivo de conocimiento")
    title = fields.get("titulo") or p.stem
    current = dest.read_text(encoding="utf-8") if dest.is_file() else f"# {dest.stem}\n"
    addition = f"\n\n## Idea incorporada: {title}\n\n{body.strip()}\n\n_Idea original: `{rel_of(p)}`._\n"
    if title in current:
        raise ApiError(409, "ese plan ya menciona esta idea")
    slug = _idea_slug(title)
    name, base, suffix = f"idea-{slug}", ROOT / "_propuestas" / f"idea-{slug}", 2
    while base.exists():
        name = f"idea-{slug}-{suffix}"
        base = ROOT / "_propuestas" / name
        suffix += 1
    staged = base / target_rel
    staged.parent.mkdir(parents=True, exist_ok=True)
    staged.write_text(current.rstrip("\n") + addition, encoding="utf-8")
    if state is not None:
        proposal_meta_add(state, {"name": name, "device": "consola", "profile": "propio",
                                  "title": f"Idea: {title}", "reason": "incorporar al plan como propuesta revisable",
                                  "scopes": ["personal"], "files": [target_rel], "idea": rel_of(p),
                                  "t": int(time.time())})
    return {"proposal": name, "target": target_rel, "idea": rel_of(p)}


def apply_proposal(state, name, digest, skip=False):
    """Apply a set; an idea proposal marks its idea incorporated in the same commit."""
    result = proposal_apply(name, digest, skip)
    origin = proposal_meta(state).get(name, {})
    idea = origin.get("idea")
    if idea and (ROOT / idea).is_file():
        _set_idea_state(idea, "incorporada")
        result["applied"] = result["applied"] + [idea]
        result["idea"] = idea
    proposal_meta_drop(state, name)
    return result


# ----- device panel: the owner controls every client from the console -----

def devices_panel(state):
    if state is None:
        raise ApiError(503, "sincronización no disponible")
    now = time.time()
    sessions = []
    for sid, s in list(state.sessions.items()):
        if s["expires"] < now:
            state.sessions.pop(sid, None)
            continue
        device = state.devices.get(s["device"]) or {}
        sessions.append({"device": device.get("name", "?"), "profile": device.get("profile", ""),
                         "created": int(s["created"]), "last": int(s["last"]),
                         "expires": int(s["expires"]), "client": s.get("client", "")})
    activity = list(reversed(state.activity.read(200)))
    return {"devices": state.devices.list(), "sessions": sessions, "activity": activity,
            "projects": {"personal": state.registry.personal(), "empresa": state.registry.empresa(),
                         "pending": state.registry.pending()},
            "profiles": list(syncmod.PROFILES)}


def _device_action(state, body, action):
    if state is None:
        raise ApiError(503, "sincronización no disponible")
    name = str(body.get("name") or "").strip().lower()
    try:
        if action == "create":
            profile = body.get("profile")
            if profile not in syncmod.PROFILES:
                raise ApiError(400, "el perfil es obligatorio: propio o empresa, sin defecto")
            ttl = body.get("ttl_days")
            if ttl is None:
                ttl = 30 if profile == "empresa" else 90
            if not isinstance(ttl, int) or not 1 <= ttl <= 3650:
                raise ApiError(400, "la caducidad va en días, de 1 a 3650")
            record, token = state.devices.create(name, profile, ttl_days=ttl)
            return 201, {"device": record, "token": token,
                         "aviso": "Este token se enseña una sola vez. Tecéalo en el equipo; en el servidor solo queda su hash."}
        if action == "rotate":
            record, token = state.devices.rotate(name)
            _kill_sessions(state, record["id"])
            return 200, {"device": record, "token": token,
                         "aviso": "Token nuevo, enseñado una sola vez. El anterior y las sesiones abiertas han muerto."}
        if action == "revoke":
            record = state.devices.revoke(name)
            _kill_sessions(state, record["id"])
            return 200, {"device": record}
        if action == "disable":
            record = state.devices.set_disabled(name, body.get("disabled") is True)
            if record["disabled"]:
                _kill_sessions(state, record["id"])
            return 200, {"device": record}
        if action == "expiry":
            ttl = body.get("ttl_days")
            if ttl is not None and (not isinstance(ttl, int) or not 1 <= ttl <= 3650):
                raise ApiError(400, "la caducidad va en días, de 1 a 3650, o null para nunca")
            return 200, {"device": state.devices.set_expiry(name, ttl)}
    except KeyError:
        raise ApiError(404, "ese dispositivo no existe")
    except ValueError as e:
        raise ApiError(400, str(e))
    raise ApiError(404, "unknown route")


def _kill_sessions(state, device_id):
    for sid in [sid for sid, s in state.sessions.items() if s["device"] == device_id]:
        state.sessions.pop(sid, None)



def editor_route(method, path, q, body, state=None):
    """The routes that read and change the folder."""
    route = (method, path)
    if route == ("GET", "/api/tree"):
        return 200, {"entries": list_dir(q.get("dir", ""))}
    if route == ("GET", "/api/file"):
        return 200, read_file(q.get("path", ""))
    if route == ("GET", "/api/search"):
        return 200, {"hits": search(q.get("q"), q.get("ecc") == "1")}
    if route == ("GET", "/api/knowledge"):
        return 200, knowledge()
    if route == ("GET", "/api/proposals"):
        return 200, proposals_list(state)
    if route == ("GET", "/api/devices"):
        return 200, devices_panel(state)
    if route == ("GET", "/api/devices/client"):
        data = (PRODUCT / "_tools" / "cliente.py").read_bytes()
        return 200, {"name": "cliente.py", "content": data.decode("utf-8"), "sha256": sha(data)}
    if route == ("GET", "/api/devices/diff"):
        return 200, git_diff(q.get("path", ""), q.get("commit"))
    if route == ("GET", "/api/ideas"):
        return 200, ideas_list()
    if route == ("GET", "/api/git/status"):
        return 200, git_status()
    if route == ("GET", "/api/git/diff"):
        return 200, git_diff(q.get("path", ""))
    if route == ("POST", "/api/git/pull"):
        return 200, git_pull()
    if route == ("POST", "/api/git/push"):
        return 200, git_push()
    if route == ("PUT", "/api/file"):
        rel = body.get("path")
        return 200, saved(lambda: write_file(rel, body.get("content"), body.get("base")), lambda r: [rel_of(resolve(rel))], "update")
    if route == ("POST", "/api/new"):
        return 201, saved(lambda: create_file(body.get("path"), body.get("content") or ""), lambda r: [r["path"]], "add")
    if route == ("POST", "/api/delete"):
        rel = body.get("path")
        return 200, saved(lambda: delete_file(rel), lambda r: [r["path"]], "remove")
    if route == ("POST", "/api/proposals/apply"):
        return 200, saved(lambda: apply_proposal(state, body.get("name"), body.get("digest"), body.get("skip") is True), lambda r: r["applied"], "apply")
    if route == ("POST", "/api/proposals/discard"):
        result = proposal_discard(body.get("name"))
        proposal_meta_drop(state, body.get("name"))
        return 200, result
    if route and route[0] == "POST" and route[1] in ("/api/devices/create", "/api/devices/rotate",
                                                     "/api/devices/revoke", "/api/devices/disable", "/api/devices/expiry"):
        return _device_action(state, body, route[1].rsplit("/", 1)[1])
    if route == ("POST", "/api/projects/decide"):
        if state is None:
            raise ApiError(503, "sincronización no disponible")
        try:
            slug = state.registry.decide(str(body.get("slug") or ""), body.get("scope"))
        except ValueError as e:
            raise ApiError(400, str(e))
        return 200, {"slug": slug, "scope": body.get("scope"), "projects": devices_panel(state)["projects"]}
    if route == ("POST", "/api/projects/remove"):
        if state is None:
            raise ApiError(503, "sincronización no disponible")
        try:
            state.registry.remove(str(body.get("slug") or "").strip().lower())
        except KeyError:
            raise ApiError(404, "ese proyecto no está registrado")
        return 200, {"projects": devices_panel(state)["projects"]}
    if route == ("POST", "/api/ideas/state"):
        rel = body.get("path")
        return 200, saved(lambda: _set_idea_state(rel, body.get("estado")), lambda r: [r["path"]], "update")
    if route == ("POST", "/api/ideas/incorporate"):
        return 201, idea_incorporate(state, body.get("path"), body.get("target"))
    raise ApiError(404, "unknown route")


def editor_call(method, path, q, body, state=None):
    """editor_route with its errors turned into (status, data)."""
    try:
        return editor_route(method, path, q, body, state)
    except ApiError as e:
        return e.status, {"error": e.message, **e.extra}
    except Exception as e:
        sys.stderr.write(f"error: {e!r}\n")
        return 500, {"error": "internal error"}


# ----- sync API: devices talk HTTPS, Git stays on this server -----
# Token of a device (Authorization: Bearer), no cookie and no CSRF: a client is not a browser.
# A company device reads comun and personal and writes nothing back; only an explicitly
# approved generic proposal crosses, by the proposals route. Nothing of empresa ever syncs,
# and only knowledge travels, never project code (see sync.py for the scope rules).

SYNC_SESSION_TTL = 15 * 60  # sliding: each call extends it; an unclosed session simply expires
MAX_BATCH_FILES = 200
MAX_BATCH_BYTES = 8_000_000  # one answer; the client asks again for what is left
MAX_CHANGES = 100
MAX_IDEMPOTENCY = 500


class SyncState:
    """Everything the sync API keeps: devices, project decisions, activity, live sessions."""

    def __init__(self, portal_dir):
        self.portal_dir = Path(portal_dir)
        self.devices = syncmod.Devices(self.portal_dir)
        self.registry = syncmod.ProjectRegistry(self.portal_dir)
        self.activity = syncmod.ActivityLog(self.portal_dir)
        self.throttle = auth.Throttle()
        self.sessions = {}
        self.lock = threading.Lock()  # one batch at a time: idempotency and commits stay simple

    # idempotency: a retried batch gets its first answer back, never a second commit
    @property
    def _idem_path(self):
        return self.portal_dir / "idempotencia.json"

    def idem_get(self, key):
        try:
            return json.loads(self._idem_path.read_text()).get(key)
        except (OSError, ValueError):
            return None

    def idem_put(self, key, fingerprint, status, data):
        try:
            store = json.loads(self._idem_path.read_text())
        except (OSError, ValueError):
            store = {}
        store[key] = {"fingerprint": fingerprint, "status": status, "data": data}
        while len(store) > MAX_IDEMPOTENCY:
            store.pop(next(iter(store)))
        self.portal_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = self.portal_dir / f".idempotencia.{secrets.token_hex(4)}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as fh:
            json.dump(store, fh)
        os.replace(tmp, self._idem_path)


_secret_patterns = None


def _looks_secret(text):
    """The scan-secrets patterns, reused as-is, applied before anything is written."""
    global _secret_patterns
    if _secret_patterns is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location("scan_secrets", PRODUCT / "_tools" / "scan-secrets.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _secret_patterns = module.PATTERNS
    for line in text.splitlines():
        if "secret-scan: ok" in line:
            continue
        for label, pattern in _secret_patterns:
            if pattern.search(line):
                return label
    return None


def _sync_auth(state, token, ip):
    """The device record for a Bearer token, or raise. Failures are throttled per address and device."""
    ipkey = f"sync-ip:{auth._net(ip)}"
    prefix = token.split(".", 1)[0][:32] if isinstance(token, str) else ""
    devkey = f"sync-dev:{prefix}"
    wait = max(state.throttle.wait(ipkey), state.throttle.wait(devkey) if prefix else 0)
    if wait:
        raise ApiError(429, "demasiados intentos; espera un poco", retry_after=wait)
    device = state.devices.authenticate(token) if token else None
    if not device:
        state.throttle.fail(ipkey)
        if prefix:
            state.throttle.fail(devkey)
        raise ApiError(401, "token de dispositivo no válido")
    state.throttle.ok(devkey)
    return device


def _sync_session(state, device, session_id):
    """Every call but opening one belongs to a live session; a revoked device loses it at once."""
    if not session_id:
        raise ApiError(401, "abre una sesión de sincronización primero")
    session = state.sessions.get(session_id)
    if (not session or session["device"] != device["id"] or session["expires"] < time.time()
            or session["epoch"] != state.devices.epoch_of(device["id"])):
        state.sessions.pop(session_id, None)
        raise ApiError(401, "la sesión de sincronización ha caducado")
    session["last"] = time.time()
    session["expires"] = session["last"] + SYNC_SESSION_TTL
    return session


def _manifest_entry(rel, base=None):
    p = (base or ROOT) / rel
    data = p.read_bytes()
    entry = {"path": rel, "sha": sha(data), "size": len(data),
             "mtime": int(p.stat().st_mtime),
             "scope": syncmod.scope_of(rel)}
    if base is not None and base != ROOT:
        entry["layer"] = "producto"  # read-only on the device: a change to it is proposed, not pushed
    return entry


def _product_file(rel):
    """The product's own copy of a comun knowledge file the owner's folder does not have, or None.

    With the product and the owner's folder kept apart (ADR 0001), flows, agents and commands live
    in the product. A device gets them like layers.find does: the owner's file wins, then the product's."""
    if KNOWLEDGE_LAYER == ROOT or not isinstance(rel, str) or os.path.lexists(ROOT / rel):
        return None
    if syncmod.classify_path(KNOWLEDGE_LAYER, rel) != "comun" or rel.split("/")[0] == "skills":
        return None
    p = KNOWLEDGE_LAYER / rel
    return p if p.is_file() else None


def _skills_catalog():
    """Product skills with the owner's own on top (same id wins), one light line each."""
    merged = {s["id"]: s for s in syncmod.skill_catalog(PRODUCT)}
    if ROOT != PRODUCT:
        merged.update({s["id"]: s for s in syncmod.skill_catalog(ROOT)})
    return [merged[k] for k in sorted(merged)]


def _sync_manifest(state, device):
    paths = syncmod.manifest_paths(ROOT, device, state.registry)
    files = [_manifest_entry(rel) for rel in paths]
    if KNOWLEDGE_LAYER != ROOT and "comun" in device["scopes"]:
        files += [_manifest_entry(rel, KNOWLEDGE_LAYER) for rel in syncmod.manifest_paths(KNOWLEDGE_LAYER, device, state.registry)
                  if _product_file(rel)]
    return {"files": sorted(files, key=lambda f: f["path"]),
            "skills": _skills_catalog() if "comun" in device["scopes"] else []}


def _sync_file(state, device, rel):
    product = _product_file(rel)
    if product is not None and "comun" in device["scopes"]:
        data = product.read_bytes()
        if len(data) > MAX_FILE:
            raise ApiError(413, "file too large")
        try:
            return {"path": rel, "content": data.decode("utf-8"), "sha": sha(data), "scope": "comun", "layer": "producto"}
        except UnicodeDecodeError:
            raise ApiError(415, "not a text file")
    scope = syncmod.classify_path(ROOT, rel, device["profile"],
                                  state.registry.personal(), state.registry.empresa())
    if scope not in syncmod.SYNCABLE:
        raise ApiError(403, "esa ruta no se sincroniza")
    if scope not in device["scopes"]:
        raise ApiError(404, "not found")  # never confirm what this device may not see
    p = ROOT / rel
    if not p.is_file():
        raise ApiError(404, "not found")
    if p.stat().st_size > MAX_FILE:
        raise ApiError(413, "file too large")
    data = p.read_bytes()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise ApiError(415, "not a text file")
    return {"path": rel, "content": text, "sha": sha(data), "scope": scope}


def _sync_files(state, device, body):
    """Many files in one answer, so a first pull is a handful of calls, not hundreds.

    Each path goes through the same checks as one file; what this device may not see is
    reported as missing, like a file that does not exist. 'more' lists what did not fit."""
    paths = body.get("paths")
    if not isinstance(paths, list) or not paths or len(paths) > MAX_BATCH_FILES \
            or not all(isinstance(p, str) for p in paths):
        raise ApiError(400, f"paths es una lista de 1 a {MAX_BATCH_FILES} rutas")
    files, missing, more, total = [], [], [], 0
    for i, rel in enumerate(paths):
        try:
            entry = _sync_file(state, device, rel)
        except ApiError:
            missing.append(rel)
            continue
        size = len(entry["content"].encode("utf-8"))
        if files and total + size > MAX_BATCH_BYTES:
            more = paths[i:]
            break
        total += size
        files.append(entry)
    return {"files": files, "missing": missing, "more": more}


def _sync_skill(state, device, skill_id):
    """One skill whole, on demand: the catalogue is what travels by default, this is the exception."""
    if "comun" not in device["scopes"]:
        raise ApiError(404, "not found")
    for base in (ROOT, PRODUCT):
        rels = syncmod.skill_files(base, skill_id)
        if rels:
            files, total = [], 0
            for rel in rels:
                data = (base / rel).read_bytes()
                total += len(data)
                if total > MAX_FILE:
                    raise ApiError(413, "la skill es demasiado grande para bajarla entera")
                files.append({"path": rel, "content": data.decode("utf-8", errors="replace"),
                              "sha": sha(data)})
            return {"id": skill_id, "files": files}
    raise ApiError(404, "esa skill no existe")


def _validate_change(state, device, change):
    """(rel, content or None for delete, base_sha) checked, or raise before anything is written."""
    if not isinstance(change, dict):
        raise ApiError(400, "cada cambio es un objeto con path, base_sha y content")
    rel, content, base = change.get("path"), change.get("content"), change.get("base_sha")
    if content is not None and not isinstance(content, str):
        raise ApiError(400, "content es texto, o null para borrar")
    if content is not None and len(content.encode("utf-8")) > MAX_FILE:
        raise ApiError(413, "archivo demasiado grande")
    if _product_file(rel) is not None:
        raise ApiError(403, "ese archivo es del producto: propón el cambio y, al aplicarlo, quedará tu versión", path=rel)
    decision = syncmod.upload_decision(rel, device, state.registry) if isinstance(rel, str) else {"action": "deny"}
    if decision["action"] == "ask":
        return rel, content, base, decision
    if decision["action"] != "allow":
        raise ApiError(403, "esa ruta no se puede subir desde este dispositivo", path=rel)
    # The disk too: a link on this server must not carry the write to another file or scope.
    on_disk = syncmod.classify_path(ROOT, rel, device["profile"], state.registry.personal(), state.registry.empresa())
    if on_disk != decision["scope"]:
        raise ApiError(403, "esa ruta no se puede subir desde este dispositivo", path=rel)
    dest = resolve(rel, must_exist=False)
    if _tool_config(rel) or is_third_party(dest) or rel_of(dest) in GENERATED:
        raise ApiError(403, "ese archivo es de solo lectura aquí", path=rel)
    if content is not None:
        label = _looks_secret(content)
        if label:
            raise ApiError(422, f"posible secreto ({label}); no se ha subido nada", path=rel)
    return rel, content, base, decision


def _apply_changes(state, device, changes):
    """Write the batch under the sync lock; a stale base_sha is a conflict, never an overwrite."""
    results, written = [], []

    def change():
        for rel, content, base, decision in changes:
            if decision["action"] == "ask":
                results.append({"path": rel, "result": "ask", "project": decision["project"],
                                "question": "¿Este proyecto es personal o de empresa?"})
                continue
            p = ROOT / rel
            current = sha(p.read_bytes()) if p.is_file() else None
            if (base or None) != current:
                results.append({"path": rel, "result": "conflict", "sha": current})
                continue
            if content is None:
                if current is not None:
                    delete_file(rel)
                    written.append(rel)
                results.append({"path": rel, "result": "deleted", "sha": None})
            elif current is None:
                create_file(rel, content)
                written.append(rel)
                results.append({"path": rel, "result": "created", "sha": sha(content.encode("utf-8"))})
            else:
                write_file(rel, content, base)
                written.append(rel)
                results.append({"path": rel, "result": "updated", "sha": sha(content.encode("utf-8"))})
        return {}

    outcome = saved(change, lambda r: written, "sync")
    commit = None
    if outcome["committed"]:
        _, commit = run(["git", "rev-parse", "HEAD"])
    touched = []
    for r in results:
        if r["result"] in ("created", "updated"):
            touched.append(_manifest_entry(r["path"]))
        elif r["result"] == "deleted":
            touched.append({"path": r["path"], "sha": None, "size": 0, "deleted": True})
    return results, commit, touched, outcome


def _sync_changes(state, device, body):
    changes = body.get("changes")
    if not isinstance(changes, list) or not changes or len(changes) > MAX_CHANGES:
        raise ApiError(400, f"changes es una lista de 1 a {MAX_CHANGES} cambios")
    paths = [c.get("path") if isinstance(c, dict) else None for c in changes]
    if len(set(paths)) != len(paths):
        raise ApiError(400, "una ruta no puede venir dos veces en el mismo lote")
    checked = [_validate_change(state, device, c) for c in changes]
    results, commit, touched, outcome = _apply_changes(state, device, checked)
    status = 409 if any(r["result"] in ("conflict", "ask") for r in results) else 200
    return status, {"results": results, "commit": commit, "files": touched,
                    "committed": outcome["committed"], "git": outcome["git"]}


def _company_target(rel):
    """What a company device may propose: comun knowledge, or one new idea at ideas/<name>.md."""
    if not isinstance(rel, str):
        return False
    parts = rel.split("/")
    if len(parts) == 2 and parts[0] == "ideas" and syncmod.scope_of(rel) is not None:
        return True
    return syncmod.scope_of(rel, "empresa") == "comun"


def _mark_pending(state, slug, rel):
    try:
        state.registry.mark_pending(slug)
    except ValueError:
        raise ApiError(400, "ese nombre de proyecto no es válido", path=rel)


def _sync_proposals(state, device, body):
    """A proposal set into the review tray. From a company device: comun or a new idea, only, and
    only what the owner approved locally; the server still treats it as unreviewed until he applies it."""
    files = body.get("files")
    title = str(body.get("title") or "propuesta")[:80]
    reason = str(body.get("reason") or "")[:500]
    if not isinstance(files, list) or not files or len(files) > MAX_PROPOSAL_FILES:
        raise ApiError(400, f"files es una lista de 1 a {MAX_PROPOSAL_FILES} archivos")
    label = _looks_secret(title) or _looks_secret(reason)
    if label:
        raise ApiError(422, f"posible secreto ({label}) en el título o el motivo; no se ha subido nada")
    checked = []
    for item in files:
        if not isinstance(item, dict) or not isinstance(item.get("content"), str):
            raise ApiError(400, "cada archivo de la propuesta lleva path y content")
        rel, content = item.get("path"), item["content"]
        if len(content.encode("utf-8")) > MAX_FILE:
            raise ApiError(413, "archivo demasiado grande", path=rel)
        if device["profile"] == "empresa" and not _company_target(rel):
            # Refused before the registry is read: a work project's name never becomes a question here.
            raise ApiError(403, "desde la empresa solo se propone conocimiento común o una idea genérica aprobada", path=rel)
        scope = syncmod.scope_of(rel, device["profile"], state.registry.personal(), state.registry.empresa()) \
            if isinstance(rel, str) else None
        slug = syncmod.project_slug(rel.lower().split("/")) if isinstance(rel, str) else None
        if slug and state.registry.known(slug) in (None, "pending") and scope == "personal":
            _mark_pending(state, slug, rel)
            raise ApiError(409, "¿Este proyecto es personal o de empresa?", project=slug, path=rel)
        if scope not in syncmod.SYNCABLE or scope not in device["scopes"]:
            raise ApiError(403, "ese destino no se puede proponer desde este dispositivo", path=rel)
        dest = resolve(rel, must_exist=False)
        if _tool_config(rel) or is_third_party(dest) or rel_of(dest) in GENERATED:
            raise ApiError(403, "ese archivo es de solo lectura aquí", path=rel)
        label = _looks_secret(content)
        if label:
            raise ApiError(422, f"posible secreto ({label}); no se ha subido nada", path=rel)
        checked.append((rel, content, scope))
    return _store_proposal(state, device, title, reason, checked)


def _store_proposal(state, device, title, reason, checked):
    """Write a checked set [(path, content, scope)] into the review tray, its origin kept apart."""
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_fold(title)).strip("-")[:40] or "propuesta"
    name = f"{device['name']}-{slug}"
    base = ROOT / "_propuestas" / name
    suffix = 2
    while base.exists():
        name = f"{device['name']}-{slug}-{suffix}"
        base = ROOT / "_propuestas" / name
        suffix += 1
    for rel, content, _scope in checked:
        target = base / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    proposal_meta_add(state, {"name": name, "device": device["name"], "profile": device["profile"],
                              "title": title, "reason": reason, "scopes": sorted({s for _, _, s in checked}),
                              "files": [rel for rel, _, _ in checked],
                              "projects": sorted({syncmod.project_slug(rel.split("/")) for rel, _, _ in checked} - {None}),
                              "t": int(time.time())})
    return 201, {"name": name, "files": [rel for rel, _, _ in checked]}


def _sync_ideas(state, device, body):
    """Capture an idea. Company material stays local: from a company device only a generic
    idea the owner explicitly approved crosses, and it crosses as a proposal (cliente.py approve),
    never here: this route writes and commits at once, so a company device is refused outright."""
    if device["profile"] == "empresa":
        raise ApiError(403, "desde la empresa una idea va como candidata: apruébala con cliente.py approve")
    title = " ".join(str(body.get("title") or "").split())[:120]
    text = str(body.get("text") or "").strip()
    project = str(body.get("project") or "").strip().lower() or None
    if not title or not text:
        raise ApiError(400, "una idea lleva título y texto")
    if len(text.encode("utf-8")) > MAX_FILE:
        raise ApiError(413, "idea demasiado grande")
    if project:
        known = state.registry.known(project)
        if known == "empresa":
            raise ApiError(403, "una idea de empresa se queda en el equipo de trabajo", project=project)
        if known in (None, "pending"):
            if device["profile"] != "propio":  # an outside assistant does not get to put questions here
                raise ApiError(400, "ese proyecto no está registrado como personal; manda la idea sin proyecto", project=project)
            _mark_pending(state, project, project)
            raise ApiError(409, "¿Este proyecto es personal o de empresa?", project=project)
    scope = "personal" if project else "comun"
    label = _looks_secret(text) or _looks_secret(title)
    if label:
        raise ApiError(422, f"posible secreto ({label}); no se ha guardado nada")
    origin = f"{device['name']} ({device['profile']})"
    content = _idea_text(title, text, project, origin, scope)
    if device["profile"] == "ideas":
        # An outside assistant (Muse, say) runs on someone else's machines: its ideas wait in the
        # review tray and enter the folder only when the owner applies them.
        rel = f"ideas/{time.strftime('%Y-%m-%d')}-{_idea_slug(title)}.md"
        status, data = _store_proposal(state, device, f"Idea: {title}", "idea de un asistente de fuera",
                                       [(rel, content, scope)])
        return status, {"path": rel, "estado": "propuesta", "ambito": scope, "proyecto": project or "",
                        "proposal": data["name"], "commit": None}

    def change():
        base = ROOT / "ideas"
        base.mkdir(parents=True, exist_ok=True)
        stem = f"{time.strftime('%Y-%m-%d')}-{_idea_slug(title)}"
        rel, suffix = f"ideas/{stem}.md", 2
        while (ROOT / rel).exists():
            rel = f"ideas/{stem}-{suffix}.md"
            suffix += 1
        (ROOT / rel).write_text(content, encoding="utf-8")
        return {"path": rel, "estado": "nueva", "ambito": scope, "proyecto": project or ""}

    outcome = saved(change, lambda r: [r["path"]], "add")
    commit = None
    if outcome["committed"]:
        _, commit = run(["git", "rev-parse", "HEAD"])
    return 201, {k: outcome[k] for k in ("path", "estado", "ambito", "proyecto")} | {"commit": commit}



def sync_route(state, method, path, q, body, token, ip):
    device = _sync_auth(state, token, ip)
    route = (method, path)
    session_id = (body or {}).get("session_id") or q.get("session_id")
    if route == ("POST", "/api/sync/session"):
        requested = body.get("scopes") or device["scopes"]
        granted = [s for s in device["scopes"] if s in requested]
        session_id = secrets.token_urlsafe(24)
        state.sessions[session_id] = {"device": device["id"], "epoch": device["epoch"],
                                      "created": time.time(), "last": time.time(),
                                      "expires": time.time() + SYNC_SESSION_TTL,
                                      "client": str(body.get("client_version") or "")[:40]}
        return 200, {"session_id": session_id, "device": device["name"], "profile": device["profile"],
                     "scopes": granted, "expires_in": SYNC_SESSION_TTL}, device, {}
    _sync_session(state, device, session_id)
    if device["profile"] == "ideas" and route not in (("POST", "/api/sync/ideas"), ("POST", "/api/sync/session/end")):
        raise ApiError(403, "este dispositivo solo puede crear ideas")
    if route == ("POST", "/api/sync/projects/decide"):
        # The first-upload question, answered on an own device and recorded on the server.
        # A company device never decides: unknown there stays empresa/local by default.
        if device["profile"] != "propio":
            raise ApiError(403, "desde la empresa no se decide de quién es un proyecto")
        try:
            slug = state.registry.decide(str(body.get("slug") or ""), body.get("scope"))
        except ValueError as e:
            raise ApiError(400, str(e))
        return 200, {"slug": slug, "scope": body.get("scope")}, device, {"project": slug}
    if route == ("POST", "/api/sync/session/end"):
        session = state.sessions.pop(session_id, None) if session_id else None
        return 200, {"ok": True, "closed": bool(session)}, device, {"summary": str(body.get("summary") or "")[:200]}
    if route == ("GET", "/api/sync/manifest"):
        data = _sync_manifest(state, device)
        return 200, data, device, {"files": len(data["files"]), "skills": len(data["skills"])}
    if route == ("GET", "/api/sync/file"):
        data = _sync_file(state, device, q.get("path", ""))
        return 200, data, device, {"paths": [data["path"]], "bytes": len(data["content"].encode("utf-8"))}
    if route == ("POST", "/api/sync/files"):
        data = _sync_files(state, device, body)
        return 200, data, device, {"paths": [f["path"] for f in data["files"]],
                                   "bytes": sum(len(f["content"].encode("utf-8")) for f in data["files"])}
    if route == ("GET", "/api/sync/skill"):
        data = _sync_skill(state, device, q.get("id", ""))
        return 200, data, device, {"skill": data["id"], "paths": [f["path"] for f in data["files"]]}
    if route in (("POST", "/api/sync/changes"), ("POST", "/api/sync/proposals"), ("POST", "/api/sync/ideas")):
        key = body.get("idempotency_key")
        if not isinstance(key, str) or not key or len(key) > 128:
            raise ApiError(400, "falta idempotency_key: un reintento no debe duplicar el lote")
        fingerprint = sha(json.dumps(body, sort_keys=True, ensure_ascii=False).encode("utf-8"))
        store_key = f"{device['id']}:{path}:{key}"
        with state.lock:
            seen = state.idem_get(store_key)
            if seen:
                if seen["fingerprint"] != fingerprint:
                    raise ApiError(409, "esa idempotency_key ya se usó con otro contenido")
                return seen["status"], seen["data"], device, {"idempotent_replay": True}
            if route[1].endswith("ideas"):
                status, data = _sync_ideas(state, device, body)
                extra = {"paths": [data["path"]], "commit": data["commit"]}
            elif route[1].endswith("changes"):
                status, data = _sync_changes(state, device, body)
                extra = {"paths": [r["path"] for r in data["results"]],
                         "results": {r["path"]: r["result"] for r in data["results"]},
                         "commit": data["commit"]}
            else:
                status, data = _sync_proposals(state, device, body)
                extra = {"proposal": data["name"], "paths": data["files"]}
            # An "ask" answer is not cached: after the owner decides, the same batch must be rejudged.
            if not (isinstance(data, dict) and any(r.get("result") == "ask" for r in data.get("results", []))):
                state.idem_put(store_key, fingerprint, status, data)
            return status, data, device, extra
    raise ApiError(404, "unknown route")


def sync_call(state, method, path, q, body, token, ip="127.0.0.1"):
    """sync_route with errors as (status, data), and every call in the activity log."""
    device_name, extra = "", {}
    try:
        status, data, device, extra = sync_route(state, method, path, q or {}, body or {}, token, ip)
        device_name = device["name"]
        return status, data
    except ApiError as e:
        status, data = e.status, {"error": e.message, **e.extra}
        extra = {"error": e.message[:120]}
        return status, data
    except Exception as e:
        sys.stderr.write(f"error: {e!r}\n")
        status, data = 500, {"error": "internal error"}
        return status, data
    finally:
        try:
            state.activity.write(f"{method} {path}", device_name, ip, status=status, **extra)
        except Exception:
            pass



class Handler(BaseHTTPRequestHandler):
    server_version = "AIConsole"
    sys_version = ""
    timeout = 30  # a client that stalls mid-request frees its thread

    def log_message(self, fmt, *args):
        pass

    def _send(self, status, body, ctype="application/json; charset=utf-8", headers=None):
        raw = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
        head = {"Content-Type": ctype, "Content-Length": str(len(raw)), "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
                "Content-Security-Policy": PAGE_CSP, "X-Frame-Options": "DENY"}
        if self.server.cfg["secure"]:
            head["Strict-Transport-Security"] = "max-age=31536000"
        head.update(headers or {})  # a route can replace a default, never repeat it
        self.send_response(status)
        for k, v in head.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def _host_ok(self):
        if (self.headers.get("Host") or "").lower() not in self.server.cfg["hosts"]:
            raise ApiError(403, "unexpected Host header")

    def _ip(self):
        peer = self.client_address[0]
        if self.server.cfg["behind_proxy"] and peer in ("127.0.0.1", "::1"):  # the tunnel runs on this computer
            # Only the header Cloudflare sets itself: X-Forwarded-For is whatever the sender wrote.
            return (self.headers.get("CF-Connecting-IP") or peer).strip()[:64]
        return peer

    def _passkey_site(self, client_b64):
        """(origin, rp id) this request may be a WebAuthn ceremony for: the Host it came to, nothing else."""
        host = (self.headers.get("Host") or "").lower()
        name = host.rsplit(":", 1)[0] if not host.startswith("[") else host.split("]")[0] + "]"
        if not name or name.startswith("["):
            raise ApiError(400, "las passkeys no funcionan con esta dirección")
        try:
            claimed = json.loads(webauthn.b64d(client_b64)).get("origin")
        except (ValueError, AttributeError, webauthn.WebAuthnError):
            raise ApiError(400, "datos de passkey no válidos")
        allowed = [f"https://{host}"] + ([f"http://{host}"] if name in ("localhost", "127.0.0.1") else [])
        if claimed not in allowed:
            raise ApiError(403, "las passkeys solo funcionan por https (o localhost)")
        return claimed, name

    def _passkey_fields(self, body, *names):
        try:
            return [webauthn.b64d(body.get(n)) for n in names]
        except webauthn.WebAuthnError:
            raise ApiError(400, "datos de passkey no válidos")

    def _token(self):
        try:
            jar = http.cookies.SimpleCookie(self.headers.get("Cookie") or "")
        except http.cookies.CookieError:
            return ""
        m = jar.get(self._cookie_name())
        return m.value if m else ""

    def _cookie_name(self):
        return SECURE_COOKIE if self.server.cfg["secure"] else COOKIE

    def _cookie(self, value, max_age):
        flags = f"{self._cookie_name()}={value}; Path=/; HttpOnly; SameSite=Strict; Max-Age={max_age}"
        return flags + ("; Secure" if self.server.cfg["secure"] else "")

    def _session(self):
        s = self.server.cfg["portal"].session(self._token())
        if not s:
            raise ApiError(401, "login required")
        return s

    def _body(self):
        if (self.headers.get("Content-Type") or "").split(";")[0].strip() != "application/json":
            raise ApiError(415, "send application/json")
        origin = self.headers.get("Origin")
        if origin and urlparse(origin).netloc.lower() != (self.headers.get("Host") or "").lower():
            raise ApiError(403, "cross-origin request")
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise ApiError(400, "bad length")
        if n < 0 or n > MAX_BODY:
            raise ApiError(413 if n > 0 else 400, "body too large" if n > 0 else "bad length")
        raw = self.rfile.read(n)
        if len(raw) != n:
            raise ApiError(400, "incomplete body")
        try:
            data = json.loads(raw or b"{}")
        except ValueError:
            raise ApiError(400, "bad JSON")
        if not isinstance(data, dict):
            raise ApiError(400, "bad JSON")
        return data

    def _passkeys(self, method, url, session):
        portal, user = self.server.cfg["portal"], session["user"]
        route = (method, url.path)
        body = self._json_body if method != "GET" else {}
        if route == ("GET", "/api/passkeys"):
            return self._send(200, {"passkeys": [{k: p.get(k) for k in ("id", "label", "created", "last_used")} for p in portal.users.passkeys(user)]})
        if route == ("POST", "/api/passkey/register/options"):
            ticket, challenge, existing = portal.passkey_register_options(user)
            host = (self.headers.get("Host") or "").lower()
            return self._send(200, {"ticket": ticket, "challenge": webauthn.b64e(challenge), "rpId": host.rsplit(":", 1)[0], "user": {"id": webauthn.b64e(hashlib.sha256(user.encode()).digest()), "name": user}, "exclude": existing})
        if route == ("POST", "/api/passkey/register"):
            client, att = self._passkey_fields(body, "clientDataJSON", "attestationObject")
            origin, rp = self._passkey_site(body.get("clientDataJSON"))
            try:
                label = portal.passkey_register(user, body.get("ticket"), client, att, origin, rp, str(body.get("label") or ""), self._ip())
            except ValueError as e:
                raise ApiError(400, str(e))
            return self._send(201, {"label": label})
        if route == ("POST", "/api/passkey/remove"):
            try:
                portal.users.remove_passkey(user, str(body.get("id") or ""))
            except KeyError:
                raise ApiError(404, "esa passkey no existe")
            portal.audit.write("passkey_removed", user, self._ip())
            return self._send(200, {"ok": True})
        raise ApiError(404, "unknown route")

    def _static(self, path):
        name = "index.html" if path in ("/", "") else path.lstrip("/")
        f = (STATIC / name).resolve()
        if STATIC not in f.parents or not f.is_file() or f.suffix not in STATIC_TYPES:
            raise ApiError(404, "not found")
        self._send(200, f.read_bytes(), STATIC_TYPES[f.suffix])

    def _redirect(self, where):
        self._send(302, b"", "text/plain; charset=utf-8", {"Location": where})

    def _dispatch(self, method):
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            if not url.path.startswith("/api/"):
                if method != "GET":
                    raise ApiError(405, "method not allowed")
                self._host_ok()
                return self._static(url.path)
            self._host_ok()
            portal = self.server.cfg["portal"]
            route = (method, url.path)
            if url.path.startswith("/api/sync/"):  # devices: Bearer token, no cookie, no CSRF
                body = self._body() if method != "GET" else {}
                header = self.headers.get("Authorization") or ""
                token = header[7:].strip() if header.lower().startswith("bearer ") else ""
                if self.headers.get("X-Sync-Session"):
                    q = {**q, "session_id": self.headers["X-Sync-Session"]}
                status, data = sync_call(self.server.cfg["sync"], method, url.path, q, body, token, self._ip())
                return self._send(status, data)
            if route == ("GET", "/api/session"):
                s = portal.session(self._token())
                return self._send(200, {"authenticated": True, "user": s["user"], "csrf": s["csrf"]} if s else {"authenticated": False, "setup": not portal.users.any()})
            if route == ("POST", "/api/login"):
                body = self._body()
                r = portal.login(str(body.get("user", "")), str(body.get("password", "")), str(body.get("code", "")), self._ip())
                if r[0] == "ok":
                    return self._send(200, {"user": r[3], "csrf": r[2]}, headers={"Set-Cookie": self._cookie(r[1], auth.ABSOLUTE_SECONDS)})
                if r[0] == "setup":
                    raise ApiError(503, "no hay usuarios: ejecuta  python3 -I _tools/portal-user.py add <usuario>")
                if r[0] == "wait":
                    raise ApiError(429, f"demasiados intentos; espera {r[1]} s", retry_after=r[1])
                if r[0] == "busy":
                    raise ApiError(503, "el servidor está ocupado; reintenta en unos segundos", retry_after=3)
                raise ApiError(401, "credenciales incorrectas")
            if route == ("POST", "/api/passkey/options"):
                self._body()
                made = portal.passkey_options(ip=self._ip())
                if made is None:
                    raise ApiError(429, "demasiadas peticiones; espera un minuto", retry_after=60)
                ticket, challenge = made
                host = (self.headers.get("Host") or "").lower()
                return self._send(200, {"ticket": ticket, "challenge": webauthn.b64e(challenge), "rpId": host.rsplit(":", 1)[0]})
            if route == ("POST", "/api/passkey/login"):
                body = self._body()
                client, data, sig = self._passkey_fields(body, "clientDataJSON", "authenticatorData", "signature")
                origin, rp = self._passkey_site(body.get("clientDataJSON"))
                r = portal.passkey_login(body.get("ticket"), body.get("id"), client, data, sig, origin, rp, self._ip())
                if r[0] == "ok":
                    return self._send(200, {"user": r[3], "csrf": r[2]}, headers={"Set-Cookie": self._cookie(r[1], auth.ABSOLUTE_SECONDS)})
                if r[0] == "wait":
                    raise ApiError(429, f"demasiados intentos; espera {r[1]} s", retry_after=r[1])
                raise ApiError(401, "esa passkey no vale")
            session = self._session()
            if method != "GET":
                body = self._json_body = self._body()
                if not hmac.compare_digest((self.headers.get("X-CSRF") or "").encode(), session["csrf"].encode()):
                    raise ApiError(403, "bad CSRF token")
            if url.path.startswith("/api/passkey"):
                return self._passkeys(method, url, session)
            if route == ("POST", "/api/logout"):
                portal.sessions.destroy(self._token())
                portal.audit.write("logout", session["user"], self._ip())
                return self._send(200, {"ok": True}, headers={"Set-Cookie": self._cookie("", 0)})
            status, data = editor_call(method, url.path, q, body if method != "GET" else {}, self.server.cfg["sync"])
            if method != "GET" and status < 400:
                portal.audit.write("edit", session["user"], self._ip(), route=url.path[:40], path=str(body.get("path") or body.get("name") or "")[:120])
            return self._send(status, data)
        except ApiError as e:
            self._send(e.status, {"error": e.message, **e.extra})
        except Exception as e:  # never leak a traceback to the page
            sys.stderr.write(f"error: {e!r}\n")
            self._send(500, {"error": "internal error"})

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_PUT(self):
        self._dispatch("PUT")


def make_server(host, port, portal_dir, public_host=None, behind_proxy=False, scrypt_params=None):
    loopback = host in ("127.0.0.1", "localhost", "::1")
    srv = ThreadingHTTPServer((host, port), Handler)
    real_port = srv.server_address[1]
    hosts = {f"127.0.0.1:{real_port}", f"localhost:{real_port}", f"[::1]:{real_port}"}
    if not loopback:
        hosts.add(f"{host}:{real_port}")
    for name in [n.strip().lower() for n in (public_host or "").split(",") if n.strip()]:  # several names: the tunnel's and Tailscale's
        hosts |= {name, f"{name}:{real_port}"}
    srv.cfg = {"portal": auth.Portal(portal_dir, scrypt_params), "sync": SyncState(portal_dir), "loopback": loopback, "hosts": hosts, "behind_proxy": behind_proxy, "secure": behind_proxy}
    return srv


def main():
    ap = argparse.ArgumentParser(description="AI Console: read and edit your knowledge folder, see its map and its Git state")
    ap.add_argument("--port", type=int, default=4747)
    ap.add_argument("--host", default="127.0.0.1", help="use another address only on a network you trust (e.g. Tailscale)")
    ap.add_argument("--public-host", help="the name people type, e.g. ai.example.com (needs --behind-proxy). Several names with commas")
    ap.add_argument("--behind-proxy", action="store_true", help="a tunnel or proxy on this computer gives HTTPS: Secure cookies, real client address from its headers")
    args = ap.parse_args()
    portal_dir = Path(os.environ.get("OPTIMIA_PORTAL_DIR") or ROOT / "_local" / "portal")
    srv = make_server(args.host, args.port, portal_dir, args.public_host, args.behind_proxy)
    shown = f"https://{args.public_host.split(',')[0]}" if args.public_host else f"http://{'127.0.0.1' if srv.cfg['loopback'] else args.host}:{srv.server_address[1]}"
    print(f"AI Console: {shown}/   (users and log: {portal_dir})")
    if not srv.cfg["portal"].users.any():
        print("There are no users yet. Create one (you type the password):  python3 -I _tools/portal-user.py add <user>")
    if args.public_host and not args.behind_proxy:
        print("warning: --public-host without --behind-proxy: cookies would travel without Secure.")
    if args.behind_proxy and not srv.cfg["loopback"]:
        sys.exit("--behind-proxy trusts the proxy's headers and marks cookies Secure: it only makes sense with the default --host 127.0.0.1 and the proxy on this computer.")
    if not srv.cfg["loopback"] and not args.behind_proxy:
        print("warning: listening beyond this computer without HTTPS. Passwords would travel in clear text. Use it only inside Tailscale.")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
