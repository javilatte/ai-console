#!/usr/bin/env python3
"""AI Console: a small local web page to edit this workspace.

    python3 -I _web/server.py [--port 4747] [--host 127.0.0.1]

It edits the files of the workspace and nothing else. It starts no agent and runs no model.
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
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import artifacts as artifacts_mod  # noqa: E402
import auth  # noqa: E402
import consoles  # noqa: E402
import deploy  # noqa: E402
import layers  # noqa: E402
import projects  # noqa: E402
import published as published_mod  # noqa: E402
import push as push_mod  # noqa: E402
import watch  # noqa: E402
import schedules as schedules_mod  # noqa: E402
import webauthn  # noqa: E402
import sandbox as sandbox_mod  # noqa: E402

PRODUCT = layers.PRODUCT  # this repo: flows, agents, skills, assistants, tools
ROOT = layers.home()  # the owner's folder (the same folder unless AICONSOLE_HOME says otherwise)
SCHEDULES = None  # the scheduler, set where the consoles run (see main and run_runner)
ARTIFACTS = artifacts_mod.Artifacts(ROOT)  # the artifact store: where the workspace is (a portal never reads it)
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
SLUG_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")

STATIC_TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png", ".webmanifest": "application/manifest+json", ".woff2": "font/woff2"}


PAGE_CSP = "default-src 'self'; style-src 'self'; style-src-elem 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; frame-src blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
# Artifacts are pages written by an AI. `sandbox` without allow-same-origin gives each one an opaque origin: its scripts can
# run, but cannot read this site's cookies or call its API, and cannot open forms, popups or other sites' resources.
ARTIFACT_CSP = ("sandbox allow-scripts; default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; "
                "media-src 'self' data:; connect-src 'self'; worker-src 'none'; frame-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'self'")
PDF_CSP = "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'self'"  # the browser's PDF viewer does not run inside a sandbox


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


# ----- project repositories (read-only view, outside the workspace) -----
# Paths look like "@<slug>/<inside the repo>". Only projects listed in _local/rutas.toml, never
# secrets-looking files, never anything that resolves outside the repo, never written to.
SECRET_NAME_RE = re.compile(r"(^\.env|\.pem$|\.key$|\.p12$|\.pfx$|\.keystore$|\.jks$|^id_(rsa|ed25519|ecdsa)|credential|secret|\.npmrc$|\.netrc$)", re.I)


def project_roots():
    path = ROOT / "_local" / "rutas.toml"
    found = {}
    if path.exists():
        try:
            table = tomllib.loads(path.read_text()).get("rutas", {})
        except tomllib.TOMLDecodeError:
            return found
        for slug, value in table.items():
            p = Path(str(value)).expanduser()
            if SLUG_RE.match(slug) and p.is_dir() and (ROOT / "proyectos" / slug).is_dir():
                real = p.resolve()
                if real in (Path("/"), Path.home().resolve()) or real == ROOT or ROOT in real.parents:
                    continue  # a route can name a project folder, never the whole disk, the home or the workspace
                found[slug] = real
    return found


def repo_resolve(rel):
    """"@slug/a/b" -> (repo root, absolute path inside it). Raises ApiError."""
    slug, _, inner = rel[1:].partition("/")
    root = project_roots().get(slug)
    if root is None:
        raise ApiError(404, "unknown project")
    parts = inner.split("/") if inner else []
    if "\0" in rel or any(p in ("", ".", "..") or p in HIDDEN_DIRS or SECRET_NAME_RE.search(p) for p in parts):
        raise ApiError(400, "invalid path")
    target = root.joinpath(*parts).resolve()
    if target != root and root not in target.parents:
        raise ApiError(403, "path leaves the project")
    if not target.exists():
        raise ApiError(404, "not found")
    return slug, root, target


def repo_list(rel):
    slug, root, base = repo_resolve(rel)
    if not base.is_dir():
        raise ApiError(400, "not a folder")
    entries = []
    for p in sorted(base.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
        if p.name in HIDDEN_DIRS or SECRET_NAME_RE.search(p.name):
            continue
        try:
            real = p.resolve()
            if real != root and root not in real.parents:
                continue
        except OSError:
            continue
        entries.append({"name": p.name, "path": f"@{slug}/{p.relative_to(root).as_posix()}", "type": "dir" if p.is_dir() else "file", "editable": False, "third": False})
    return entries


def repo_read(rel):
    slug, root, p = repo_resolve(rel)
    if not p.is_file():
        raise ApiError(400, "not a file")
    if p.stat().st_size > MAX_FILE:
        raise ApiError(413, "file too large to open here")
    data = p.read_bytes()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise ApiError(415, "not a text file")
    return {"path": f"@{slug}/{p.relative_to(root).as_posix()}", "content": text, "sha": sha(data), "editable": False, "third": False, "generated": False, "repo": True}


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
    if rel.startswith("@"):
        return repo_list(rel)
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
    if rel.startswith("@"):
        return repo_read(rel)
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
    shutil.move(str(p), dest)
    return {"movedTo": rel_of(dest)}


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

def run(args, timeout=120, env=None):
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C.UTF-8", "AICONSOLE_HOME": str(ROOT), **(env or {})}
    try:
        r = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return 124, "timed out"
    return r.returncode, (r.stdout + r.stderr).strip()


def git_status():
    code, out = run(["git", "status", "--porcelain", "-uall"])
    if code != 0:
        raise ApiError(500, out or "git failed")
    items = [{"state": line[:2].strip() or "?", "path": line[3:].strip().strip('"')} for line in out.splitlines() if line.strip()]
    _, branch = run(["git", "rev-parse", "--abbrev-ref", "HEAD"])
    _, remotes = run(["git", "remote"])
    return {"branch": branch, "hasRemote": bool(remotes.strip()), "changes": items}


GIT_ENV = {"GIT_ALLOW_PROTOCOL": "https:ssh", "GIT_TERMINAL_PROMPT": "0", "GIT_SSH_COMMAND": "ssh -o BatchMode=yes -o ConnectTimeout=15"}


def git_remote():
    code, url = run(["git", "remote", "get-url", "origin"])
    return {"url": re.sub(r"//[^/@]*@", "//", url) if code == 0 else "", "hasRemote": code == 0}


def set_git_remote(url):
    """Point `origin` at a Git address, after proving it answers. https:// or git@host:path only, no credentials in it."""
    url = (url or "").strip() if isinstance(url, str) else ""
    if not url:
        run(["git", "remote", "remove", "origin"])
        return {**git_remote(), "ok": True, "message": "Remoto quitado."}
    if not projects.URL_RE.match(url) or (url.startswith("https://") and "@" in url.split("/")[2]):
        raise ApiError(400, "la dirección tiene que ser https://… o git@host:ruta, sin usuario ni contraseña dentro")
    if not projects.remote_allowed(ROOT, url):
        raise ApiError(403, "esa dirección no está en tu lista. Añádela tú, a mano, en _local/rutas.toml: [remoto] permitidos = [\"https://github.com/tu-usuario/\"] (la web no puede escribir ese archivo, a propósito)")
    code, out = run(["git", "ls-remote", "--", url], timeout=40, env={**os.environ, **GIT_ENV})
    if code != 0:
        detail = out.splitlines()[-1][:200] if out else "no responde"
        raise ApiError(400, f"no puedo llegar a ese repositorio (¿existe y este equipo tiene acceso?): {detail}")
    code, out = run([sys.executable, "-I", str(PRODUCT / "_tools" / "scan-secrets.py")])
    if code != 0:
        raise ApiError(409, "hay algo que parece un secreto en el espacio de trabajo; no lo envío (python3 -I _tools/scan-secrets.py)")
    if git_remote()["hasRemote"]:
        run(["git", "remote", "set-url", "origin", url])
    else:
        run(["git", "remote", "add", "origin", url])
    code, out = run(["git", "push", "-u", "origin", "HEAD"], timeout=180, env=GIT_ENV)
    msg = "Remoto guardado y enviado." if code == 0 else "Remoto guardado, pero el primer envío falló: " + (out.splitlines()[-1][:200] if out else "sin detalle")
    return {**git_remote(), "ok": code == 0, "message": msg}


def git_diff(rel):
    p = resolve(rel)
    code, out = run(["git", "diff", "HEAD", "--", rel_of(p)])
    if not out:
        out = "(archivo nuevo o sin cambios)"
    return {"diff": out[:60_000]}


def git_commit(message):
    message = (message or "").strip()
    if not COMMIT_RE.match(message):
        raise ApiError(400, "usa Conventional Commits con ámbito en inglés, p. ej. docs(memoria): refine commit rules")
    if AI_TRAILER_RE.search(message):
        raise ApiError(400, "el mensaje no puede mencionar a ninguna IA")
    code, out = run([sys.executable, "-I", str(PRODUCT / "_tools" / "scan-secrets.py")])
    if code != 0:
        raise ApiError(422, "posible secreto en los cambios; no se hace el commit", output=out)
    # _local/ and _propuestas/ stay out through .gitignore (an :(exclude) pathspec on ignored paths makes git exit 1)
    if any(run(["git", "check-ignore", "-q", f"{d}/x"])[0] != 0 for d in ("_local", "_propuestas")):
        raise ApiError(500, "_local/ y _propuestas/ deben estar en .gitignore")
    code, out = run(["git", "add", "-A"])
    if code != 0:
        raise ApiError(500, out or "git add failed")
    code, out = run(["git", "commit", "-m", message])
    if code != 0:
        raise ApiError(422, out or "nothing to commit")
    return {"output": out}


# ----- documents to write about: dropped in, then a console follows flujos/documentacion -----
# They live in `documentos/entrada/` (personal) or `proyectos/<slug>/documentacion/entrada/` (a project), both
# ignored by git so they never sync. The upload comes in chunks because the runner link carries 1 MiB per message.

UPLOAD_EXTS = {".md", ".txt", ".csv", ".json", ".pdf", ".docx", ".odt", ".png", ".jpg", ".jpeg"}
MAX_UPLOAD = 25_000_000
MAX_CHUNK = 600_000
MAX_INSTRUCTIONS = 20_000
STALE_PART = 3600


def entrada_dir(project, create=False):
    if project:
        card = ROOT / "proyectos" / str(project)
        if not SLUG_RE.match(str(project)) or not card.is_dir():
            raise ApiError(404, "ese proyecto no existe")
        chain = [card, card / "documentacion", card / "documentacion" / "entrada"]
    else:
        chain = [ROOT / "documentos", ROOT / "documentos" / "entrada"]
    if any(p.is_symlink() for p in chain):
        raise ApiError(400, "la carpeta de entrada no es válida")
    if create:
        chain[-1].mkdir(parents=True, exist_ok=True)
    return chain[-1]


def upload_name(raw):
    name = re.sub(r"[^A-Za-z0-9._-]", "-", Path(str(raw or "")).name).lstrip(".-")[:80]
    if not name or Path(name).suffix.lower() not in UPLOAD_EXTS:
        raise ApiError(400, "ese tipo de archivo no se admite (md, txt, csv, json, pdf, docx, odt, png, jpg)")
    return name


def document_upload(body):
    import base64
    import binascii

    folder = entrada_dir(body.get("proyecto") or "", create=True)
    name = upload_name(body.get("name"))
    try:
        chunk = base64.b64decode(str(body.get("data") or ""), validate=True)
        offset = int(body.get("offset", 0))
    except (binascii.Error, ValueError, TypeError):
        raise ApiError(400, "trozo no válido")
    if len(chunk) > MAX_CHUNK or offset < 0 or offset + len(chunk) > MAX_UPLOAD:
        raise ApiError(413, "el archivo es demasiado grande (máximo 25 MB)")
    final, part = folder / name, folder / f".{name}.part"
    now = time.time()
    for old in folder.glob(".*.part"):
        if now - old.stat().st_mtime > STALE_PART:
            old.unlink(missing_ok=True)
    if offset == 0:
        if final.exists():
            raise ApiError(409, f"ya hay un archivo «{name}»; bórralo antes si quieres sustituirlo")
        part.unlink(missing_ok=True)
        part.write_bytes(b"")
    elif not part.is_file() or part.stat().st_size != offset:
        raise ApiError(409, "los trozos llegaron desordenados; vuelve a subir el archivo")
    with open(part, "ab") as f:
        f.write(chunk)
    size = part.stat().st_size
    if body.get("last"):
        os.replace(part, final)
    return {"name": name, "size": size, "done": bool(body.get("last"))}


def document_instructions(body):
    text = body.get("text")
    if not isinstance(text, str) or len(text.encode("utf-8")) > MAX_INSTRUCTIONS:
        raise ApiError(413, "las instrucciones son demasiado largas")
    folder = entrada_dir(body.get("proyecto") or "", create=True)
    (folder / "instrucciones.md").write_text(text.strip() + "\n", encoding="utf-8")
    return {"ok": True}


def documents_list(project):
    folder = entrada_dir(project)
    if not folder.is_dir():
        return {"files": []}
    return {"files": [{"name": f.name, "size": f.stat().st_size} for f in sorted(folder.iterdir()) if f.is_file() and not f.name.startswith(".")]}


def document_remove(body):
    folder = entrada_dir(body.get("proyecto") or "")
    name = str(body.get("name") or "")
    target = folder / name
    if not name or "/" in name or name.startswith(".") or not target.is_file() or target.is_symlink():
        raise ApiError(404, "ese archivo no está")
    target.unlink()
    return {"ok": True}


# ----- proposals: what a console leaves for the owner to review -----
# A console only sees Optimia read-only, so it writes `_propuestas/<name>/<path of the file it wants>`.
# Nothing happens until the owner applies the set from the web; the checks below run again then.

PROPOSAL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
# what the scheduler leaves under _propuestas/ is its own output, not a change waiting for approval
NOT_PROPOSALS = {"programadas", "artifacts"}  # artifacts/<name>/ are pages waiting to be published from the Artifacts tab
PROPOSAL_REFUSED = {"_propuestas", "_local", ".claude", ".git"}
# Everything is a change of rules except plain data folders: a proposal is written by a console that may be
# following a hostile repo, and what lands in instructions or tool config steers every later console.
DATA_PREFIXES = ("aprendizaje/", "documentos/", "proyectos/")
MAX_PROPOSAL_FILES = 100
# A task's evidence may include screenshots: images are accepted only there, small, and only if they really start like one.
EVIDENCE_IMAGE_RE = re.compile(r"^proyectos/[a-z0-9][a-z0-9-]*/tareas/[A-Za-z0-9][A-Za-z0-9._-]*/evidencia/[A-Za-z0-9][A-Za-z0-9._-]*\.(png|jpe?g|webp)$")
MAX_EVIDENCE_IMAGE = 5_000_000
IMAGE_MAGIC = {".png": b"\x89PNG\r\n\x1a\n", ".jpg": b"\xff\xd8\xff", ".jpeg": b"\xff\xd8\xff", ".webp": b"RIFF"}


def proposal_sensitive(rel):
    if rel.rsplit("/", 1)[-1] in ("AGENTS.md", "CLAUDE.md", "GEMINI.md", "SKILL.md"):
        return True
    if rel.startswith("proyectos/_plantilla") or rel.endswith("PROYECTO.md") or rel.endswith("CONTEXT.md"):
        return True
    return not rel.startswith(DATA_PREFIXES)


def proposal_dir(name):
    base = ROOT / "_propuestas" / str(name)
    if not PROPOSAL_RE.match(str(name)) or str(name) in NOT_PROPOSALS or base.is_symlink() or not base.is_dir():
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
            image = bool(EVIDENCE_IMAGE_RE.match(rel))
            if not (image or dest.suffix in EDIT_SUFFIXES or dest.name in EDIT_NAMES) or is_third_party(dest) or rel in GENERATED:
                raise ApiError(403, "ese archivo es de solo lectura aquí")
            if dest.exists() and not dest.is_file():
                raise ApiError(409, "el destino no es un archivo")
            data = _read_without_links(base, rel, MAX_EVIDENCE_IMAGE if image else None)
            if image:
                ext = dest.suffix.lower()
                if not data.startswith(IMAGE_MAGIC[ext]) or (ext == ".webp" and data[8:12] != b"WEBP"):
                    raise ApiError(422, "no es una imagen válida")
            else:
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
            if p.name.startswith(".") or p.name in NOT_PROPOSALS:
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


def make_project(body):
    try:
        return projects.create(ROOT, body, lambda args, env=None, timeout=120: run(args, timeout=timeout, env=env))
    except projects.ProjectError as e:
        raise ApiError(e.status, e.message)


def _project_run(args, env=None, timeout=120):
    return run(args, timeout=timeout, env=env)


def project_delete_info(slug):
    try:
        return projects.delete_info(ROOT, slug, _project_run)
    except projects.ProjectError as e:
        raise ApiError(e.status, e.message)


def project_delete(body):
    try:
        return projects.delete(ROOT, body.get("slug"), body.get("folder") is True, _project_run)
    except projects.ProjectError as e:
        raise ApiError(e.status, e.message)


def project_options():
    try:
        return projects.options(ROOT)
    except projects.ProjectError as e:
        raise ApiError(e.status, e.message)


# ----- HTTP -----

EVENT_URL_RE = re.compile(r"^/(\?open=(cons:[a-f0-9]{12}|sched))?$")


def sync_published(published, source, log=print):
    """Make the portal's copy of the published artifacts equal to the source's. Errors are logged, never raised."""
    try:
        r = published.sync(source)
    except Exception as e:  # the runner is away, the link dropped...: it will sync again on the next connect or nudge
        log(f"artifacts: not synced ({e})")
        return None
    for slug, why in r["failed"].items():
        log(f"artifacts: {slug} not updated: {why}")
    return r


def runner_event(push, e):
    """Something the runner reports (a console needs you, a task ran) becomes a push. The runner is trusted only
    as far as the link key: the text is cut and the address inside the app is checked."""
    if not isinstance(e, dict) or e.get("kind") not in push_mod.KINDS:
        return
    url = str(e.get("url") or "/")
    push.notify(e["kind"], str(e.get("title") or "AI Console")[:80], str(e.get("body") or "")[:160], url if EVENT_URL_RE.match(url) else "/", str(e.get("tag") or "")[:60])


def schedules_route(method, path, q, body):
    if SCHEDULES is None:
        raise ApiError(409, "las programaciones necesitan consolas con aislamiento en este equipo")
    try:
        if method == "GET":
            if path == "/api/schedules":
                return 200, SCHEDULES.listing()
            if path == "/api/schedules/files":
                return 200, SCHEDULES.files(q.get("id"), q.get("date"))
            if path == "/api/schedules/file":
                return 200, SCHEDULES.read(q.get("id"), q.get("date"), q.get("name"), q.get("offset"))
        else:
            if path == "/api/schedules":
                return 200, SCHEDULES.save(body)
            if path == "/api/schedules/delete":
                return 200, SCHEDULES.delete(body.get("id"))
            if path == "/api/schedules/run":
                return 200, SCHEDULES.run_now(body.get("id"))
    except schedules_mod.ScheduleError as e:
        raise ApiError(e.status, e.message)
    raise ApiError(404, "unknown route")


ART_SOURCES = "_propuestas/artifacts"  # a console writes a page here; the owner publishes it from the Artifacts tab
ART_NUDGE = None  # called after a change so the portal copies it (set where the store lives, see the mains)


def art_source(name):
    """The folder of a page a console prepared, as a path scan_folder will check; never a link, never outside _propuestas/artifacts."""
    base = ROOT / "_propuestas" / "artifacts"
    d = base / str(name or "")
    if not isinstance(name, str) or not artifacts_mod.PART_RE.match(name) or d.is_symlink() or base.is_symlink() or not d.is_dir():
        raise ApiError(404, "no encuentro esa carpeta en _propuestas/artifacts")
    return d


def art_sources():
    """(names of the folders a console prepared, and which of them are new or changed since they were last published)."""
    base = ROOT / "_propuestas" / "artifacts"
    if base.is_symlink() or not base.is_dir():
        return [], []
    names = sorted(p.name for p in base.iterdir() if p.is_dir() and not p.is_symlink() and artifacts_mod.PART_RE.match(p.name) and (p / artifacts_mod.INDEX).is_file())
    last = {}  # folder name -> when it was last turned into a version
    for r in ARTIFACTS.list():
        for v in r["versions"]:
            if str(v.get("source", "")).startswith("carpeta "):
                last[v["source"][8:]] = max(last.get(v["source"][8:], 0), v["created"])
    pending = []
    for n in names:
        newest = max((f.stat().st_mtime for f in (base / n).rglob("*") if f.is_file() and not f.is_symlink()), default=0)
        key = n[:32]  # the label kept with a version is cut at 40 characters
        if key not in last or newest > last[key] + 1:
            pending.append(n)
    return names, pending


def artifacts_route(method, path, q, body):
    try:
        if method == "GET" and path == "/api/artifacts":
            names, pending = art_sources()
            return 200, {"items": ARTIFACTS.list(), "sources": names, "pending": pending, "visibility": list(artifacts_mod.VISIBILITY)}
        if method != "POST":
            raise ApiError(404, "unknown route")
        slug = body.get("slug")
        if path == "/api/artifacts":  # create, optionally with its first version from a prepared folder
            src = art_source(body["source"]) if body.get("source") else None
            ARTIFACTS.create(slug, body.get("title"), body.get("visibility", "login"), bool(body.get("auto")))
            if src:
                try:
                    ARTIFACTS.add_version(slug, src, source=f"carpeta {body['source']}"[:40], publish=bool(body.get("publish", True)))
                except artifacts_mod.ArtifactError:
                    ARTIFACTS.remove(slug)  # do not leave an empty artifact behind a refused folder
                    raise
            out = ARTIFACTS.get(slug)
        elif path == "/api/artifacts/update":
            out = ARTIFACTS.set(slug, body.get("title"), body.get("visibility"), body.get("auto") if "auto" in body else None)
        elif path == "/api/artifacts/token":
            out = ARTIFACTS.new_token(slug)
        elif path == "/api/artifacts/version":  # a new version from a prepared folder
            artifacts_mod.check_slug(slug)
            ARTIFACTS.add_version(slug, art_source(body.get("source")), source=f"carpeta {body.get('source')}"[:40], publish=bool(body.get("publish", True)))
            out = ARTIFACTS.get(slug)
        elif path == "/api/artifacts/publish":
            n = body.get("n")
            if not isinstance(n, int) or isinstance(n, bool):
                raise ApiError(400, "versión no válida")
            out = ARTIFACTS.publish(slug, n)
        elif path == "/api/artifacts/unpublish":
            out = ARTIFACTS.unpublish(slug)
        elif path == "/api/artifacts/delete":
            ARTIFACTS.remove(slug)
            out = {"ok": True}
        else:
            raise ApiError(404, "unknown route")
    except artifacts_mod.ArtifactError as e:
        raise ApiError(e.status, e.message)
    if ART_NUDGE:
        ART_NUDGE()
    return 200, out


def deploy_call(fn, *args):
    try:
        return fn(ROOT, *args)
    except (deploy.DeployError, projects.ProjectError) as e:
        raise ApiError(e.status, e.message)


def editor_route(method, path, q, body):
    """The routes that read and change the workspace. Runs where the workspace is: here, or on the runner."""
    route = (method, path)
    if path.startswith("/api/schedules"):
        return schedules_route(method, path, q, body)
    if path.startswith("/api/artifacts"):
        return artifacts_route(method, path, q, body)
    if method == "GET":
        if route == ("GET", "/api/tree"):
            return 200, {"entries": list_dir(q.get("dir", ""))}
        if route == ("GET", "/api/file"):
            return 200, read_file(q.get("path", ""))
        if route == ("GET", "/api/search"):
            return 200, {"hits": search(q.get("q"), q.get("ecc") == "1")}
        if route == ("GET", "/api/repos"):
            return 200, {"repos": sorted(project_roots())}
        if route == ("GET", "/api/project/delete-info"):
            return 200, project_delete_info(q.get("slug", ""))
        if route == ("GET", "/api/project/options"):
            return 200, project_options()
        if route == ("GET", "/api/documents"):
            return 200, documents_list(q.get("proyecto", ""))
        if route == ("GET", "/api/proposals"):
            return 200, proposals_list()
        if route == ("GET", "/api/deploy"):
            return 200, deploy_call(deploy.preview, q.get("slug", ""))
        if route == ("GET", "/api/knowledge"):
            return 200, knowledge()
        if route == ("GET", "/api/git/status"):
            return 200, git_status()
        if route == ("GET", "/api/git/remote"):
            return 200, git_remote()
        if route == ("GET", "/api/git/diff"):
            return 200, git_diff(q.get("path", ""))
        if route == ("GET", "/api/check"):
            code, out = run([sys.executable, "-I", str(PRODUCT / "_tools" / "check.py")])
            return 200, {"ok": code == 0, "output": out}
    else:
        if route == ("PUT", "/api/file"):
            return 200, write_file(body.get("path"), body.get("content"), body.get("base"))
        if route == ("POST", "/api/new"):
            return 201, create_file(body.get("path"), body.get("content") or "")
        if route == ("POST", "/api/delete"):
            return 200, delete_file(body.get("path"))
        if route == ("POST", "/api/deploy"):
            return 200, deploy_call(deploy.publish, body.get("slug", ""), body.get("digest"))
        if route == ("POST", "/api/project"):
            return 201, make_project(body)
        if route == ("POST", "/api/documents/upload"):
            return 201, document_upload(body)
        if route == ("POST", "/api/documents/instructions"):
            return 200, document_instructions(body)
        if route == ("POST", "/api/documents/remove"):
            return 200, document_remove(body)
        if route == ("POST", "/api/proposals/apply"):
            return 200, proposal_apply(body.get("name"), body.get("digest"), body.get("skip") is True)
        if route == ("POST", "/api/proposals/discard"):
            return 200, proposal_discard(body.get("name"))
        if route == ("POST", "/api/lock"):
            code, out = run([sys.executable, "-I", str(PRODUCT / "_tools" / "lock-skills.py"), "--update"])
            return (200 if code == 0 else 500), {"ok": code == 0, "output": out}
        if route == ("POST", "/api/git/commit"):
            return 201, git_commit(body.get("message"))
        if route == ("POST", "/api/project/delete"):
            return 200, project_delete(body)
        if route == ("POST", "/api/git/remote"):
            return 200, set_git_remote(body.get("url"))
        if route == ("POST", "/api/git/sync"):
            code, out = run(["bash", str(PRODUCT / "_tools" / "sync.sh")], timeout=180)
            return 200, {"ok": code == 0, "output": out}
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
    timeout = 30  # a client that stalls mid-request frees its thread; the console bridge sets its own timeouts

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

    def _consoles(self, method, url, q, session):
        cfg = self.server.cfg
        mgr = cfg["consoles"]
        if not mgr:
            raise ApiError(403, "las consolas están desactivadas: en esta fase solo funcionan en localhost, sin proxy y con tmux instalado")
        parts = url.path.strip("/").split("/")  # api consoles [id [action]]
        try:
            if parts == ["api", "consoles"]:
                if method == "GET":
                    return self._send(200, {"consoles": mgr.list()})
                if method == "POST":
                    body = self._json_body
                    account, model = str(body.get("account") or "default"), str(body.get("model", ""))
                    cid = mgr.create(str(body.get("project", "")), str(body.get("engine", "")), str(body.get("title", "")), account, model, body.get("cols", 120), body.get("rows", 32), str(body.get("guide") or ""), str(body.get("topic") or ""))
                    cfg["portal"].audit.write("console_opened", session["user"], self._ip(), console=cid, project=str(body.get("project", ""))[:64], engine=str(body.get("engine", ""))[:16], account=account[:24], model=model[:16], guide=str(body.get("guide") or "")[:16])
                    return self._send(201, {"id": cid})
            if parts == ["api", "accounts"] and method == "POST":
                name = mgr.new_account(str(self._json_body.get("name", "")))
                cfg["portal"].audit.write("account_created", session["user"], self._ip(), account=name)
                return self._send(201, {"name": name})
            if parts == ["api", "accounts", "login"] and method == "POST":
                account = str(self._json_body.get("account", ""))
                cid = mgr.login_start(account)
                cfg["portal"].audit.write("account_login_started", session["user"], self._ip(), account=account[:24], console=cid)
                return self._send(201, {"id": cid})
            if parts == ["api", "consoles", "options"] and method == "GET":
                return self._send(200, mgr.options())
            if len(parts) == 4 and parts[1] == "consoles":
                cid, action = parts[2], parts[3]
                if action == "ticket" and method == "POST":
                    return self._send(200, {"ticket": mgr.issue_ticket(cid, session["user"])})
                if action == "login" and method == "GET":
                    return self._send(200, mgr.login_state(cid))
                if action == "code" and method == "POST":
                    mgr.login_code(cid, str(self._json_body.get("code", "")))  # the code itself is never written to the audit log
                    cfg["portal"].audit.write("account_login_code_sent", session["user"], self._ip(), console=cid)
                    return self._send(200, {"ok": True})
                if action == "close" and method == "POST":
                    mgr.close(cid)
                    cfg["portal"].audit.write("console_closed", session["user"], self._ip(), console=cid)
                    return self._send(200, {"ok": True})
                if action == "ws" and method == "GET":
                    return self._websocket(mgr, cid, q, session)
        except consoles.ConsoleError as e:
            raise ApiError(e.status, e.message)
        raise ApiError(404, "unknown route")

    def _push(self, method, url, q, session):
        push, user = self.server.cfg["push"], session["user"]
        route = (method, url.path)
        body = self._json_body if method != "GET" else {}
        try:
            if route == ("GET", "/api/push"):
                state = push.status(user, q.get("endpoint", "")) if q.get("endpoint") else {"subscribed": False, "prefs": {"attention": True, "tasks": True}}
                return self._send(200, {"available": push_mod.AVAILABLE, "key": push.public_key() if push_mod.AVAILABLE else "", **state})
            if route == ("POST", "/api/push/subscribe"):
                return self._send(200, push.subscribe(user, body.get("subscription"), body.get("prefs")))
            if route == ("POST", "/api/push/prefs"):
                return self._send(200, push.set_prefs(user, str(body.get("endpoint") or ""), body.get("prefs")))
            if route == ("POST", "/api/push/unsubscribe"):
                return self._send(200, push.unsubscribe(user, str(body.get("endpoint") or "")))
            if route == ("POST", "/api/push/test"):
                results = push.notify("test", "AI Console", "Así llegan los avisos a este dispositivo", "/", "test", user=user, wait=True)
                return self._send(200, {"sent": len(results), "results": results})
        except push_mod.PushError as e:
            raise ApiError(e.status, e.message)
        raise ApiError(404, "unknown route")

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

    def _websocket(self, mgr, cid, q, session):
        h = self.headers
        origin = h.get("Origin") or ""
        if urlparse(origin).netloc.lower() != (h.get("Host") or "").lower() or not origin:
            raise ApiError(403, "cross-origin WebSocket")
        if "websocket" not in (h.get("Upgrade") or "").lower() or "upgrade" not in (h.get("Connection") or "").lower() or h.get("Sec-WebSocket-Version") != "13" or not h.get("Sec-WebSocket-Key"):
            raise ApiError(400, "not a WebSocket request")
        if not consoles.ID_RE.match(cid) or not mgr.redeem_ticket(q.get("ticket"), cid, session["user"]):
            raise ApiError(403, "bad or used ticket")
        mgr._check(cid)
        try:
            cols, rows = int(q.get("cols", 100)), int(q.get("rows", 30))
        except ValueError:
            cols, rows = 100, 30
        self.send_response(101)
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", consoles.accept_key(h["Sec-WebSocket-Key"]))
        self.end_headers()
        self.wfile.flush()
        self.close_connection = True
        token, portal = self._token(), self.server.cfg["portal"]
        mgr.bridge(self.connection, cid, cols, rows, lambda: portal.session(token) is not None)

    def _static(self, path):
        name = "index.html" if path in ("/", "") else path.lstrip("/")
        f = (STATIC / name).resolve()
        if STATIC not in f.parents or not f.is_file() or f.suffix not in STATIC_TYPES:
            raise ApiError(404, "not found")
        self._send(200, f.read_bytes(), STATIC_TYPES[f.suffix])

    def _artifact(self, path):
        """Serve a published artifact: /artifacts/<slug>/..., /artifacts/p/<token>/... or /artifacts/s/<signature>/<slug>/..."""
        pub = self.server.cfg["published"]
        raw = unquote(path[len("/artifacts/"):])
        if "\\" in raw or "\0" in raw or "//" in raw:
            raise ApiError(404, "not found")
        parts = raw.split("/")
        slug = rel = None
        if parts[0] == "p" and len(parts) >= 2:
            slug, rel = pub.by_token(parts[1]), "/".join(parts[2:])
            if slug and len(parts) == 2:
                return self._redirect(f"/artifacts/p/{parts[1]}/")
        elif parts[0] == "s" and len(parts) >= 3:
            slug, rel = parts[2], "/".join(parts[3:])
            meta = pub.meta(slug)
            if not (meta and meta.get("visibility") == "login" and pub.check_signature(slug, parts[1])):
                slug = None
            elif len(parts) == 3:
                return self._redirect(f"/artifacts/s/{parts[1]}/{slug}/")
        elif parts[0] not in ("p", "s"):
            slug, rel = parts[0], "/".join(parts[1:])
            meta = pub.meta(slug)
            vis = meta.get("visibility") if meta else None
            if vis == "publico":
                if len(parts) == 1:
                    return self._redirect(f"/artifacts/{slug}/")
            elif vis == "login":
                if not self.server.cfg["portal"].session(self._token()):
                    return self._redirect("/?next=" + quote(path, safe="/"))
                return self._redirect(f"/artifacts/s/{pub.sign(slug)}/{slug}/{rel}")
            else:
                slug = None  # a private link never works by name
        found = pub.find_file(slug, rel) if slug else None
        if not found:
            raise ApiError(404, "not found")
        f, ctype = found
        meta = pub.meta(slug)
        shared = meta.get("visibility") == "publico"
        headers = {"Content-Security-Policy": PDF_CSP if ctype == "application/pdf" else ARTIFACT_CSP, "X-Frame-Options": "SAMEORIGIN",
                   "Access-Control-Allow-Origin": "*",  # the page's own scripts load from an opaque origin; each address is its own permission
                   "Cache-Control": "public, max-age=60" if shared else "no-store"}
        self._send(200, f.read_bytes(), ctype, headers)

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
                if url.path in ("/artifacts", "/artifacts/"):
                    return self._redirect("/?open=art")  # the list of artifacts is a tab of the app
                if url.path.startswith("/artifacts/"):
                    return self._artifact(url.path)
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
            if method != "GET" and not url.path.endswith("/ws"):
                body = self._json_body = self._body()
                if not hmac.compare_digest((self.headers.get("X-CSRF") or "").encode(), session["csrf"].encode()):
                    raise ApiError(403, "bad CSRF token")
            if url.path.startswith("/api/passkey"):
                return self._passkeys(method, url, session)
            if url.path.startswith("/api/push"):
                return self._push(method, url, q, session)
            if url.path in ("/api/consoles", "/api/accounts") or url.path.startswith(("/api/consoles/", "/api/accounts/")):
                return self._consoles(method, url, q, session)
            if route == ("POST", "/api/logout"):
                portal.sessions.destroy(self._token())
                portal.audit.write("logout", session["user"], self._ip())
                return self._send(200, {"ok": True}, headers={"Set-Cookie": self._cookie("", 0)})
            remote = self.server.cfg.get("remote")
            args = (method, url.path, q, body if method != "GET" else {})
            # portal role: the editor works on the runner's copy of the workspace (one single copy)
            status, data = remote.api(*args) if remote else editor_call(*args)
            if method == "POST" and url.path.startswith("/api/artifacts"):
                portal.audit.write("artifact", session["user"], self._ip(), action=url.path.rsplit("/", 1)[-1][:16], slug=str(body.get("slug", ""))[:40], status=status)
            if method == "POST" and url.path == "/api/deploy":
                portal.audit.write("deploy", session["user"], self._ip(), project=str(body.get("slug", ""))[:64], status=status)
            return self._send(status, data)
            raise ApiError(404, "unknown route")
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


def make_server(host, port, portal_dir, public_host=None, behind_proxy=False, scrypt_params=None, consoles_manager=None, sandbox=True):
    loopback = host in ("127.0.0.1", "localhost", "::1")
    srv = ThreadingHTTPServer((host, port), Handler)
    real_port = srv.server_address[1]
    hosts = {f"127.0.0.1:{real_port}", f"localhost:{real_port}", f"[::1]:{real_port}"}
    if not loopback:
        hosts.add(f"{host}:{real_port}")
    for name in [n.strip().lower() for n in (public_host or "").split(",") if n.strip()]:  # several names: the tunnel's and Tailscale's
        hosts |= {name, f"{name}:{real_port}"}
    mgr = None
    if consoles_manager is not None:  # the same rule applies to an injected manager
        if consoles.Consoles.allowed(loopback, behind_proxy, getattr(consoles_manager, "sandbox", None) is not None):
            mgr = consoles_manager
    else:
        sb = sandbox_mod.Sandbox(ROOT, portal_dir, product=PRODUCT) if (sandbox and sandbox_mod.Sandbox.available()) else None
        if consoles.Consoles.allowed(loopback, behind_proxy, sb is not None):
            mgr = consoles.Consoles(ROOT, portal_dir, sandbox=sb, product=PRODUCT)
    remote = consoles_manager if (mgr is not None and hasattr(mgr, "api")) else None
    contact = f"https://{public_host.split(',')[0].strip()}" if public_host else "https://localhost"
    push = push_mod.Push(portal_dir, contact, log=lambda m: print(m, flush=True))
    srv.cfg = {"push": push, "remote": remote, "portal": auth.Portal(portal_dir, scrypt_params), "loopback": loopback, "hosts": hosts, "behind_proxy": behind_proxy, "secure": behind_proxy, "consoles": mgr, "published": published_mod.Published(portal_dir)}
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
        raise SystemExit(f"key file: {e}\nCreate it on runner-host with: python3 -I _tools/runner-key.py")


def run_runner(args):
    """The runner: owns the workspace and the consoles, connects OUT to the portal, opens no port."""
    import runner as runner_mod
    host, port = parse_hostport(args.portal, "--portal")
    key = read_link_key(args.key_file or ROOT / "_local" / "runner.key")
    data_dir = Path(os.environ.get("OPTIMIA_PORTAL_DIR") or ROOT / "_local" / "runner")
    data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    sb = sandbox_mod.Sandbox(ROOT, data_dir, product=PRODUCT) if sandbox_mod.Sandbox.available() else None
    mgr = consoles.Consoles(ROOT, data_dir, sandbox=sb, product=PRODUCT) if (sb and consoles.Consoles.allowed(False, True, True)) else None
    runner = runner_mod.Runner(mgr, editor_call, artifacts=ARTIFACTS)
    global ART_NUDGE
    ART_NUDGE = runner.nudge_artifacts
    if mgr:
        global SCHEDULES
        SCHEDULES = schedules_mod.Schedules(ROOT, mgr, log=lambda m: print(f"schedules: {m}", flush=True), emit=runner.emit, artifacts=ARTIFACTS, on_artifacts=runner.nudge_artifacts)
        SCHEDULES.start()
        watch.Attention(mgr, runner.emit, log=lambda m: print(m, flush=True)).start()
    print(f"AI Console runner -> portal {host}:{port}   (data: {data_dir})")
    print("Consoles: isolated with bwrap." if mgr else "Consoles: OFF here (they need bwrap and tmux). The editor still works.")
    try:
        runner.run(host, port, key)
    except KeyboardInterrupt:
        pass


def main():
    ap = argparse.ArgumentParser(description="AI Console")
    ap.add_argument("--role", choices=["both", "portal", "runner"], default="both", help="both: everything on this computer (default, also for the work computer). portal: login and web page; the consoles and the files are on a runner. runner: owns the files and the consoles and connects out to the portal.")
    ap.add_argument("--link-listen", help="portal: where the runner connects, e.g. 100.64.0.10:4749 (a Tailscale or private address)")
    ap.add_argument("--link-insecure", action="store_true", help="portal: allow a public address for the link (it is not encrypted)")
    ap.add_argument("--portal", help="runner: the portal's link address, e.g. 100.64.0.10:4749")
    ap.add_argument("--key-file", help="the key shared by portal and runner (default: _local/portal/runner.key on the portal, _local/runner.key on the runner)")
    ap.add_argument("--port", type=int, default=4747)
    ap.add_argument("--host", default="127.0.0.1", help="use another address only on a network you trust (e.g. Tailscale)")
    ap.add_argument("--public-host", help="the name people type, e.g. ai.example.com (needs --behind-proxy). Several names with commas, e.g. ai.example.com,portal-host.tailnet.ts.net")
    ap.add_argument("--generic-notifications", action="store_true", help="notifications never name your consoles or tasks (use it on a work computer)")
    ap.add_argument("--no-sandbox", action="store_true", help="consoles without isolation (only on localhost, never behind a proxy): for projects whose tools live in your home")
    ap.add_argument("--behind-proxy", action="store_true", help="a tunnel or proxy on this computer gives HTTPS: Secure cookies, real client address from its headers")
    args = ap.parse_args()
    if args.role == "runner":
        return run_runner(args)
    portal_dir = Path(os.environ.get("OPTIMIA_PORTAL_DIR") or ROOT / "_local" / "portal")
    manager = None
    if args.role == "portal":
        import link as link_mod
        import runner as runner_mod
        host, port = parse_hostport(args.link_listen, "--link-listen")
        key = read_link_key(args.key_file or portal_dir / "runner.key")
        try:
            hub = runner_mod.Hub(host, port, key, args.link_insecure, log=lambda m: print(f"link: {m}", flush=True))
        except (link_mod.LinkError, OSError) as e:
            raise SystemExit(f"link: {e}")
        manager = runner_mod.RemoteConsoles(hub)
        pending_hub = hub
        print(f"Portal role: waiting for the runner on {host}:{hub.address[1]} (it connects out; nothing here runs your consoles or holds your files).")
    srv = make_server(args.host, args.port, portal_dir, args.public_host, args.behind_proxy, sandbox=not args.no_sandbox, consoles_manager=manager)
    srv.cfg["push"].generic = args.generic_notifications
    shown = f"https://{args.public_host.split(',')[0]}" if args.public_host else f"http://{'127.0.0.1' if srv.cfg['loopback'] else args.host}:{srv.server_address[1]}"
    print(f"AI Console: {shown}/   (users and log: {portal_dir})")
    if not srv.cfg["portal"].users.any():
        print("There are no users yet. Create one (you type the password):  python3 -I _tools/portal-user.py add <user>")
    mgr = srv.cfg["consoles"]
    if args.role == "portal":
        import runner as runner_mod
        remote_art = runner_mod.RemoteArtifacts(pending_hub)
        resync = lambda: sync_published(srv.cfg["published"], remote_art, log=lambda m: print(m, flush=True))  # noqa: E731
        pending_hub.on_event = lambda e: threading.Thread(target=resync, daemon=True).start() if isinstance(e, dict) and e.get("kind") == "artifacts" else runner_event(srv.cfg["push"], e)
        pending_hub.on_connect = resync
    if args.role != "portal":
        sync_published(srv.cfg["published"], ARTIFACTS, log=lambda m: print(m, flush=True))  # one computer: the store is right here
        global ART_NUDGE
        ART_NUDGE = lambda: sync_published(srv.cfg["published"], ARTIFACTS, log=lambda m: print(m, flush=True))  # noqa: E731
    if args.role != "portal" and mgr:
        global SCHEDULES
        local_push = lambda kind, title, body, url, tag="": runner_event(srv.cfg["push"], {"kind": kind, "title": title, "body": body, "url": url, "tag": tag})  # noqa: E731
        SCHEDULES = schedules_mod.Schedules(ROOT, mgr, log=lambda m: print(f"schedules: {m}", flush=True), emit=local_push, artifacts=ARTIFACTS, on_artifacts=lambda: ART_NUDGE and ART_NUDGE())
        SCHEDULES.start()
        watch.Attention(mgr, local_push, log=lambda m: print(m, flush=True)).start()
    if args.role == "portal":
        print("Consoles and files: on the runner.")
    elif mgr and mgr.sandbox:
        print("Consoles: isolated with bwrap (they see their project, Optimia read-only and their account folder).")
    elif mgr:
        print("Consoles: NO isolation. They run as you and see all your files. Only on this computer.")
    else:
        why = "bwrap does not work here" if not sandbox_mod.Sandbox.available() else "disabled"
        print(f"Consoles: off ({why}; without isolation they are only allowed on localhost with --no-sandbox).")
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
