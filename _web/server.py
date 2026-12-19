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
import webauthn  # noqa: E402

PRODUCT = layers.PRODUCT  # this repo: flows, agents, skills, assistants, tools
ROOT = layers.home()  # the owner's folder (the same folder unless AICONSOLE_HOME says otherwise)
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


PAGE_CSP = "default-src 'self'; style-src 'self'; style-src-elem 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; font-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
# Artifacts are pages written by an AI. `sandbox` without allow-same-origin gives each one an opaque origin: its scripts can
# run, but cannot read this site's cookies or call its API, and cannot open forms, popups or other sites' resources.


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


def git_diff(rel):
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


def proposals_list():
    root = ROOT / "_propuestas"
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
                    entry = {"name": p.name, "files": [{k: v for k, v in f.items() if k != "_data"} for f in files], "digest": proposal_digest(files)}
                except Exception as e:  # one broken set (odd file names, ...) must not hide the others
                    msg = e.message if isinstance(e, ApiError) else "no se puede leer esta propuesta"
                    entry = {"name": p.name, "files": [{"path": "(propuesta)", "status": "", "error": msg, "sensitive": False, "sha": ""}], "digest": ""}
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


def editor_route(method, path, q, body):
    """The routes that read and change the folder. Runs where the folder is: here, or on the runner."""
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
        return 200, proposals_list()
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
        return 200, saved(lambda: proposal_apply(body.get("name"), body.get("digest"), body.get("skip") is True), lambda r: r["applied"], "apply")
    if route == ("POST", "/api/proposals/discard"):
        return 200, proposal_discard(body.get("name"))
    raise ApiError(404, "unknown route")


def editor_call(method, path, q, body):
    """editor_route with its errors turned into (status, data), so it can also answer over the link."""
    try:
        return editor_route(method, path, q, body)
    except ApiError as e:
        return e.status, {"error": e.message, **e.extra}
    except Exception as e:
        sys.stderr.write(f"error: {e!r}\n")
        return 500, {"error": "internal error"}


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
            remote = self.server.cfg.get("remote")
            args = (method, url.path, q, body if method != "GET" else {})
            # portal role: the editor works on the runner's copy of the folder (one single copy)
            status, data = remote.api(*args) if remote else editor_call(*args)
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


def make_server(host, port, portal_dir, public_host=None, behind_proxy=False, scrypt_params=None, remote=None):
    loopback = host in ("127.0.0.1", "localhost", "::1")
    srv = ThreadingHTTPServer((host, port), Handler)
    real_port = srv.server_address[1]
    hosts = {f"127.0.0.1:{real_port}", f"localhost:{real_port}", f"[::1]:{real_port}"}
    if not loopback:
        hosts.add(f"{host}:{real_port}")
    for name in [n.strip().lower() for n in (public_host or "").split(",") if n.strip()]:  # several names: the tunnel's and Tailscale's
        hosts |= {name, f"{name}:{real_port}"}
    srv.cfg = {"remote": remote, "portal": auth.Portal(portal_dir, scrypt_params), "loopback": loopback, "hosts": hosts, "behind_proxy": behind_proxy, "secure": behind_proxy}
    return srv


def parse_hostport(value, what):
    host, _, port = (value or "").rpartition(":")
    if not host or not port.isdigit():
        raise SystemExit(f"{what} must look like 100.x.y.z:4749")
    return host.strip("[]"), int(port)


def read_link_key(path):
    import link as link_mod
    try:
        return link_mod.load_key(path)
    except (OSError, link_mod.LinkError) as e:
        raise SystemExit(f"key file: {e}\nCreate it on the runner with: python3 -I _tools/runner-key.py")


def run_runner(args):
    """The runner: owns the folder, connects OUT to the portal, opens no port."""
    import runner as runner_mod
    host, port = parse_hostport(args.portal, "--portal")
    key = read_link_key(args.key_file or ROOT / "_local" / "runner.key")
    runner = runner_mod.Runner(editor_call)
    print(f"AI Console runner -> portal {host}:{port}   (folder: {ROOT})")
    print("Runner: read, edit, knowledge map and Git only. It runs nothing for the portal.")
    try:
        runner.run(host, port, key)
    except KeyboardInterrupt:
        pass


def main():
    ap = argparse.ArgumentParser(description="AI Console: read and edit your knowledge folder, see its map and its Git state")
    ap.add_argument("--role", choices=["both", "portal", "runner"], default="both", help="both: everything on this computer (default). portal: login and web page; the folder is on a runner. runner: owns the folder and connects out to the portal.")
    ap.add_argument("--link-listen", help="portal: where the runner connects, e.g. 100.64.0.10:4749 (a Tailscale or private address)")
    ap.add_argument("--link-insecure", action="store_true", help="portal: allow a public address for the link (it is not encrypted)")
    ap.add_argument("--portal", help="runner: the portal's link address, e.g. 100.64.0.10:4749")
    ap.add_argument("--key-file", help="the key shared by portal and runner (default: _local/portal/runner.key on the portal, _local/runner.key on the runner)")
    ap.add_argument("--port", type=int, default=4747)
    ap.add_argument("--host", default="127.0.0.1", help="use another address only on a network you trust (e.g. Tailscale)")
    ap.add_argument("--public-host", help="the name people type, e.g. ai.example.com (needs --behind-proxy). Several names with commas")
    ap.add_argument("--behind-proxy", action="store_true", help="a tunnel or proxy on this computer gives HTTPS: Secure cookies, real client address from its headers")
    args = ap.parse_args()
    if args.role == "runner":
        return run_runner(args)
    portal_dir = Path(os.environ.get("OPTIMIA_PORTAL_DIR") or ROOT / "_local" / "portal")
    remote = None
    if args.role == "portal":
        import link as link_mod
        import runner as runner_mod
        host, port = parse_hostport(args.link_listen, "--link-listen")
        key = read_link_key(args.key_file or portal_dir / "runner.key")
        try:
            hub = runner_mod.Hub(host, port, key, args.link_insecure, log=lambda m: print(f"link: {m}", flush=True))
        except (link_mod.LinkError, OSError) as e:
            raise SystemExit(f"link: {e}")
        remote = runner_mod.RemoteEditor(hub)
        print(f"Portal role: waiting for the runner on {host}:{hub.address[1]} (it connects out; nothing here holds your files).")
    srv = make_server(args.host, args.port, portal_dir, args.public_host, args.behind_proxy, remote=remote)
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
