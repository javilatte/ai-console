"""Artifacts: self-contained pages (HTML, CSS, JS, images, PDF) that the owner publishes under /artifacts.

This module is the STORE, and it lives where the workspace lives (the runner, or the single computer). The original
of every artifact and its versions stay here, in _local/artifacts/<slug>/v<n>/, and the list in
_local/artifacts.json (per computer, never synced and never visible from a console). Sending a version to the
portal that serves it, and serving it, are other steps; nothing here talks to the network.

An artifact is static: no server code. Its folder is checked before it is stored (allowed file types, sizes,
no links, no hidden or odd names, an index.html), because it is code written by an AI and will be shown to people.
Visibility: `publico` (anyone with the URL), `login` (needs a session) or `enlace` (a long secret in the URL).
"""
import base64
import json
import os
import re
import secrets
import shutil
import threading
import time
from pathlib import Path

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
RESERVED = {"p", "s", "api", "static", "new", "assets", "admin", "login"}  # /artifacts/p/<token> is the private-link route, /artifacts/s/<signature> the signed one
PART_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
VISIBILITY = ("publico", "login", "enlace")
ALLOWED = {".html", ".htm", ".css", ".js", ".mjs", ".json", ".txt", ".csv", ".svg", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".ico", ".pdf", ".woff", ".woff2", ".ttf", ".otf", ".webmanifest"}
MAX_FILES = 200
MAX_FILE = 10_000_000
MAX_TOTAL = 50_000_000
MAX_DEPTH = 6
MAX_ARTIFACTS = 100
KEEP_VERSIONS = 10
MAX_TITLE = 80
INDEX = "index.html"
CHUNK = 600_000  # the runner link carries 1 MiB per message


class ArtifactError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


def check_slug(slug):
    if not isinstance(slug, str) or not SLUG_RE.match(slug) or slug in RESERVED:
        raise ArtifactError(400, "slug no válido (minúsculas, números y guiones; hasta 40; hay nombres reservados)")
    return slug


def scan_folder(src):
    """The files of an artifact folder, checked: [(relative path, size)]. Raises ArtifactError with the first problem."""
    src = Path(src)
    if src.is_symlink() or not src.is_dir():
        raise ArtifactError(400, "la carpeta del artifact no existe")
    found, total = [], 0
    for dirpath, dirnames, filenames in os.walk(src, followlinks=False):
        rel_dir = Path(dirpath).relative_to(src)
        if len(rel_dir.parts) >= MAX_DEPTH:
            raise ArtifactError(422, f"carpetas demasiado profundas (máximo {MAX_DEPTH})")
        for name in sorted(dirnames + filenames):
            p = Path(dirpath) / name
            rel = (rel_dir / name).as_posix() if rel_dir.parts else name
            if not PART_RE.match(name):
                raise ArtifactError(422, f"nombre no permitido: {rel} (letras, números, punto, guion y guion bajo; no puede empezar por punto)")
            if p.is_symlink():
                raise ArtifactError(422, f"no se admiten enlaces simbólicos: {rel}")
            if p.is_dir():
                continue
            if not p.is_file():
                raise ArtifactError(422, f"no es un archivo normal: {rel}")
            if p.suffix.lower() not in ALLOWED:
                raise ArtifactError(422, f"tipo de archivo no permitido: {rel}")
            size = p.stat().st_size
            if size > MAX_FILE:
                raise ArtifactError(413, f"{rel} pesa más de {MAX_FILE // 1_000_000} MB")
            total += size
            found.append((rel, size))
            if len(found) > MAX_FILES:
                raise ArtifactError(413, f"más de {MAX_FILES} archivos")
    if total > MAX_TOTAL:
        raise ArtifactError(413, f"pesa más de {MAX_TOTAL // 1_000_000} MB en total")
    if not any(rel == INDEX for rel, _ in found):
        raise ArtifactError(422, "falta index.html en la raíz")
    return found


def _copy_file(src, dst):
    """Copy without following a link that appeared after the scan."""
    fd = os.open(src, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as r, open(dst, "wb") as w:
        shutil.copyfileobj(r, w)
    os.chmod(dst, 0o640)


class Artifacts:
    def __init__(self, root):
        self.dir = Path(root) / "_local" / "artifacts"
        self.path = Path(root) / "_local" / "artifacts.json"
        self.lock = threading.RLock()

    # -- the list
    def _load(self):
        try:
            data = json.loads(self.path.read_text())
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _save(self, items):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = self.path.with_name(f".artifacts.{secrets.token_hex(4)}.tmp")
        tmp.write_text(json.dumps(items, indent=1, ensure_ascii=False))
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)

    def list(self):
        with self.lock:
            return [self._view(s, r) for s, r in sorted(self._load().items(), key=lambda kv: kv[1].get("created", 0))]

    def get(self, slug):
        with self.lock:
            items = self._load()
            if slug not in items:
                raise ArtifactError(404, "ese artifact no existe")
            return self._view(slug, items[slug])

    @staticmethod
    def _view(slug, r):
        return {"slug": slug, **r}

    # -- changes
    def create(self, slug, title, visibility="login", auto=False):
        check_slug(slug)
        title = self._title(title)
        self._visibility(visibility)
        with self.lock:
            items = self._load()
            if slug in items:
                raise ArtifactError(409, "ya hay un artifact con ese nombre")
            if len(items) >= MAX_ARTIFACTS:
                raise ArtifactError(409, f"ya hay {MAX_ARTIFACTS} artifacts")
            now = int(time.time())
            items[slug] = {"title": title, "visibility": visibility, "token": secrets.token_urlsafe(24) if visibility == "enlace" else "", "auto": bool(auto), "published": 0, "versions": [], "created": now, "updated": now}
            self._save(items)
            return self._view(slug, items[slug])

    def set(self, slug, title=None, visibility=None, auto=None):
        with self.lock:
            items = self._load()
            r = self._record(items, slug)
            if title is not None:
                r["title"] = self._title(title)
            if visibility is not None:
                self._visibility(visibility)
                if visibility == "enlace" and not r["token"]:
                    r["token"] = secrets.token_urlsafe(24)
                if visibility != "enlace":
                    r["token"] = ""  # a link that is no longer shared must stop working
                r["visibility"] = visibility
            if auto is not None:
                r["auto"] = bool(auto)
            r["updated"] = int(time.time())
            self._save(items)
            return self._view(slug, r)

    def new_token(self, slug):
        with self.lock:
            items = self._load()
            r = self._record(items, slug)
            if r["visibility"] != "enlace":
                raise ArtifactError(409, "este artifact no es de enlace privado")
            r["token"] = secrets.token_urlsafe(24)
            r["updated"] = int(time.time())
            self._save(items)
            return self._view(slug, r)

    def add_version(self, slug, src, source="manual", publish=False):
        """Check the folder and store it as the next version. Returns the version number."""
        files = scan_folder(src)
        with self.lock:
            items = self._load()
            r = self._record(items, slug)
            n = max([v["n"] for v in r["versions"]] + [0]) + 1
            dest, tmp = self.dir / slug / f"v{n}", self.dir / slug / f".v{n}.tmp"
            shutil.rmtree(tmp, ignore_errors=True)
            try:
                for rel, _ in files:
                    (tmp / rel).parent.mkdir(parents=True, exist_ok=True, mode=0o750)
                    _copy_file(Path(src) / rel, tmp / rel)
                os.replace(tmp, dest)
            except OSError as e:
                shutil.rmtree(tmp, ignore_errors=True)
                raise ArtifactError(500, f"no he podido guardar la versión: {e.strerror or e}")
            r["versions"].append({"n": n, "created": int(time.time()), "files": len(files), "bytes": sum(s for _, s in files), "source": str(source)[:40]})
            if publish:
                r["published"] = n
            self._prune(slug, r)
            r["updated"] = int(time.time())
            self._save(items)
            return n

    def publish(self, slug, n):
        with self.lock:
            items = self._load()
            r = self._record(items, slug)
            if not any(v["n"] == n for v in r["versions"]):
                raise ArtifactError(404, "esa versión no existe")
            r["published"] = n
            r["updated"] = int(time.time())
            self._save(items)
            return self._view(slug, r)

    def unpublish(self, slug):
        with self.lock:
            items = self._load()
            r = self._record(items, slug)
            r["published"] = 0
            r["updated"] = int(time.time())
            self._save(items)
            return self._view(slug, r)

    def republish(self, slug, src, source="auto"):
        """The unattended path (a scheduled run): only an artifact that exists, is marked `auto` and already
        has a published version; it keeps its name and visibility. Returns the new version number."""
        with self.lock:
            r = self._record(self._load(), slug)
            if not r["auto"] or not r["published"]:
                raise ArtifactError(409, "este artifact no está marcado para republicarse solo")
            return self.add_version(slug, src, source=source, publish=True)

    def remove(self, slug):
        with self.lock:
            items = self._load()
            self._record(items, slug)
            del items[slug]
            self._save(items)
            shutil.rmtree(self.dir / slug, ignore_errors=True)

    # -- reading what is stored
    def files(self, slug, n=None):
        """[(relative path, size)] of a version (the published one by default)."""
        with self.lock:
            r = self._record(self._load(), slug)
        n = n or r["published"]
        if not any(v["n"] == n for v in r["versions"]):
            raise ArtifactError(404, "esa versión no existe")
        base = self.dir / slug / f"v{n}"
        return sorted((p.relative_to(base).as_posix(), p.stat().st_size) for p in base.rglob("*") if p.is_file() and not p.is_symlink())

    def read(self, slug, rel, n=None):
        with self.lock:
            r = self._record(self._load(), slug)
        n = n or r["published"]
        base = (self.dir / slug / f"v{n}").resolve()
        target = (base / rel).resolve()
        if base not in target.parents or not target.is_file():
            raise ArtifactError(404, "ese archivo no existe")
        return target.read_bytes()

    # -- what the portal that serves the artifacts may read (it asks; nothing here is pushed). Only PUBLISHED versions.
    def state(self):
        with self.lock:
            return [{"slug": s, "title": r["title"], "visibility": r["visibility"], "token": r["token"], "published": r["published"], "updated": r["updated"]}
                    for s, r in sorted(self._load().items()) if r["published"]]

    def published_files(self, slug):
        with self.lock:
            r = self._record(self._load(), slug)
        if not r["published"]:
            raise ArtifactError(404, "ese artifact no está publicado")
        return {"n": r["published"], "files": [[rel, size] for rel, size in self.files(slug, r["published"])]}

    def read_chunk(self, slug, n, rel, offset=0):
        with self.lock:
            r = self._record(self._load(), slug)
        if not r["published"] or n != r["published"]:
            raise ArtifactError(409, "esa versión ya no es la publicada")
        try:
            offset = max(0, int(offset))
        except (TypeError, ValueError):
            offset = 0
        base = (self.dir / slug / f"v{n}").resolve()
        target = (base / str(rel)).resolve()
        if base not in target.parents or not target.is_file():
            raise ArtifactError(404, "ese archivo no existe")
        with open(target, "rb") as f:
            f.seek(offset)
            data = f.read(CHUNK + 1)
        return {"d": base64.b64encode(data[:CHUNK]).decode(), "eof": len(data) <= CHUNK}

    # -- helpers
    @staticmethod
    def _record(items, slug):
        if slug not in items:
            raise ArtifactError(404, "ese artifact no existe")
        return items[slug]

    @staticmethod
    def _title(title):
        title = " ".join(str(title or "").split())
        if not title or len(title) > MAX_TITLE:
            raise ArtifactError(400, f"el título es obligatorio (hasta {MAX_TITLE} caracteres)")
        return title

    @staticmethod
    def _visibility(v):
        if v not in VISIBILITY:
            raise ArtifactError(400, "visibilidad no válida (publico, login o enlace)")

    def _prune(self, slug, r):
        """Keep the newest KEEP_VERSIONS and always the published one."""
        keep = {v["n"] for v in sorted(r["versions"], key=lambda v: v["n"])[-KEEP_VERSIONS:]} | {r["published"]}
        for v in [v for v in r["versions"] if v["n"] not in keep]:
            shutil.rmtree(self.dir / slug / f"v{v['n']}", ignore_errors=True)
            r["versions"].remove(v)
