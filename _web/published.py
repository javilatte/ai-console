"""The portal's copy of the artifacts that are published, and how it keeps it equal to the owner's store.

The portal (a public server) has no workspace. The artifact store lives with the owner's files (artifacts.py, on the
runner). This module keeps, in the portal's own data folder, a copy of each PUBLISHED artifact:

    <portal data>/artifacts/<slug>/meta.json   title, visibility, token, version
    <portal data>/artifacts/<slug>/site/...    the files of the published version

`sync(source)` makes the copy equal to what the source says is published. The source is anything with the three
reads of Artifacts (state, published_files, read_chunk): the store itself on a single computer, or the runner over
the link. The portal ASKS; the runner never writes here. Everything received is checked again before it is stored
(names, types, sizes, index.html), so a wrong answer cannot plant a file outside the folder or a script that is not
an allowed type. A failed update leaves the previous copy as it was.
"""
import base64
import binascii
import hashlib
import hmac
import json
import os
import secrets
import shutil
import threading
import time
from pathlib import Path

import artifacts as art


class SyncError(Exception):
    pass


TYPES = {".html": "text/html; charset=utf-8", ".htm": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".mjs": "text/javascript; charset=utf-8",
         ".json": "application/json", ".txt": "text/plain; charset=utf-8", ".csv": "text/csv; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
         ".gif": "image/gif", ".webp": "image/webp", ".avif": "image/avif", ".ico": "image/x-icon", ".pdf": "application/pdf", ".woff": "font/woff", ".woff2": "font/woff2", ".ttf": "font/ttf",
         ".otf": "font/otf", ".webmanifest": "application/manifest+json"}
SIGNED_SECONDS = 3600  # how long the address a signed-in visitor is sent to keeps working


class Published:
    def __init__(self, portal_dir):
        self.dir = Path(portal_dir) / "artifacts"
        self.lock = threading.Lock()
        self._key = secrets.token_bytes(32)  # per run: a restart ends every signed address, which is fine

    # -- finding what to serve
    def find_file(self, slug, rel):
        """(path, content type) of a file of a published artifact, or None. `rel` is the URL path inside it; a folder or
        an empty path means its index.html. Only names the store itself allows can match, and the result is checked to be
        a regular file inside the site folder."""
        try:
            art.check_slug(slug)
        except art.ArtifactError:
            return None
        parts = [x for x in rel.split("/")] if rel else []
        if parts and parts[-1] == "":
            parts[-1] = art.INDEX
        elif not parts:
            parts = [art.INDEX]
        if len(parts) > art.MAX_DEPTH or not all(art.PART_RE.match(x) for x in parts):
            return None
        site = (self.dir / slug / "site").resolve()
        f = (site / "/".join(parts)).resolve()
        ctype = TYPES.get(f.suffix.lower())
        if site not in f.parents or f.is_symlink() or not f.is_file() or not ctype:
            return None
        return f, ctype

    def by_token(self, token):
        """The slug whose private link this is, comparing every token in constant time, or None."""
        if not isinstance(token, str) or len(token) < 20:
            return None
        found = None
        for slug in self.slugs():
            m = self.meta(slug)
            if m and m.get("visibility") == "enlace" and m.get("token") and hmac.compare_digest(str(m["token"]).encode(), token.encode()):
                found = slug
        return found

    def sign(self, slug, now=None):
        """The address component that lets a signed-in visitor's page load its own files: `<expiry>.<mac>`."""
        exp = int((time.time() if now is None else now) + SIGNED_SECONDS)
        return f"{exp}.{self._mac(slug, exp)}"

    def check_signature(self, slug, sig, now=None):
        try:
            exp_s, mac = sig.split(".", 1)
            exp = int(exp_s)
        except (ValueError, AttributeError):
            return False
        return exp > (time.time() if now is None else now) and hmac.compare_digest(self._mac(slug, exp), mac)

    def _mac(self, slug, exp):
        return hmac.new(self._key, f"{slug}\0{exp}".encode(), hashlib.sha256).hexdigest()[:32]

    # -- what is stored here
    def meta(self, slug):
        try:
            art.check_slug(slug)
            data = json.loads((self.dir / slug / "meta.json").read_text())
        except (art.ArtifactError, OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def slugs(self):
        if not self.dir.is_dir():
            return []
        return sorted(p.name for p in self.dir.iterdir() if p.is_dir() and not p.name.startswith(".") and art.SLUG_RE.match(p.name))

    # -- keeping it equal to the source
    def sync(self, source):
        """Returns {"updated": [...], "removed": [...], "failed": {slug: why}}. Never raises for one bad artifact."""
        out = {"updated": [], "removed": [], "failed": {}}
        with self.lock:
            wanted = {r["slug"]: r for r in source.state() if isinstance(r, dict) and art.SLUG_RE.match(str(r.get("slug", ""))) and r.get("slug") not in art.RESERVED}
            for slug in self.slugs():
                if slug not in wanted:
                    shutil.rmtree(self.dir / slug, ignore_errors=True)
                    out["removed"].append(slug)
            self._clear_leftovers()
            for slug, r in sorted(wanted.items()):
                try:
                    if self._one(source, slug, r):
                        out["updated"].append(slug)
                except (SyncError, art.ArtifactError, OSError, ValueError, KeyError, TypeError) as e:
                    out["failed"][slug] = str(e)[:200]
        return out

    def _one(self, source, slug, r):
        meta = {"slug": slug, "title": str(r.get("title", ""))[:art.MAX_TITLE], "visibility": r.get("visibility"), "token": str(r.get("token") or ""), "n": r.get("published")}
        if meta["visibility"] not in art.VISIBILITY or not isinstance(meta["n"], int) or meta["n"] < 1:
            raise SyncError("datos de publicación no válidos")
        if meta["visibility"] == "enlace" and len(meta["token"]) < 20:
            raise SyncError("el enlace privado no tiene un token válido")
        if meta["visibility"] != "enlace":
            meta["token"] = ""
        have = self.meta(slug)
        if have and have.get("n") == meta["n"] and (self.dir / slug / "site" / art.INDEX).is_file():
            if have == meta:
                return False
            self._write_meta(self.dir / slug, meta)  # only the title, visibility or token changed
            return True
        listing = source.published_files(slug)
        if listing.get("n") != meta["n"]:
            raise SyncError("la versión cambió mientras se copiaba; se reintentará")
        files = self._checked(listing.get("files"))
        stage = self.dir / f".{slug}.stage-{secrets.token_hex(4)}"
        try:
            for rel, size in files:
                self._pull(source, slug, meta["n"], rel, size, stage / "site" / rel)
            art.scan_folder(stage / "site")  # the same check the owner's store makes
            self._write_meta(stage, meta)
            final = self.dir / slug
            if final.exists():
                old = self.dir / f".{slug}.old-{secrets.token_hex(4)}"
                os.replace(final, old)
                os.replace(stage, final)
                shutil.rmtree(old, ignore_errors=True)
            else:
                os.replace(stage, final)
        finally:
            shutil.rmtree(stage, ignore_errors=True)
        return True

    @staticmethod
    def _checked(files):
        """The file list the source sent, validated BEFORE anything is written: [(rel, size)]."""
        if not isinstance(files, list) or not files or len(files) > art.MAX_FILES:
            raise SyncError("lista de archivos no válida")
        out, total = [], 0
        for item in files:
            if not (isinstance(item, (list, tuple)) and len(item) == 2 and isinstance(item[0], str) and isinstance(item[1], int)):
                raise SyncError("lista de archivos no válida")
            rel, size = item
            parts = rel.split("/")
            if len(parts) > art.MAX_DEPTH or not all(art.PART_RE.match(x) for x in parts):
                raise SyncError(f"nombre no permitido: {rel[:60]}")
            if Path(rel).suffix.lower() not in art.ALLOWED:
                raise SyncError(f"tipo de archivo no permitido: {rel[:60]}")
            if not 0 <= size <= art.MAX_FILE:
                raise SyncError(f"tamaño no válido: {rel[:60]}")
            total += size
            out.append((rel, size))
        if total > art.MAX_TOTAL or len({r for r, _ in out}) != len(out) or art.INDEX not in {r for r, _ in out}:
            raise SyncError("la lista de archivos no es válida (tamaño, duplicados o falta index.html)")
        return out

    @staticmethod
    def _pull(source, slug, n, rel, size, dest):
        dest.parent.mkdir(parents=True, exist_ok=True, mode=0o750)
        got, offset = 0, 0
        with open(dest, "wb") as f:
            for _ in range(size // art.CHUNK + 3):
                piece = source.read_chunk(slug, n, rel, offset)
                try:
                    data = base64.b64decode(str(piece.get("d", "")), validate=True)
                except (binascii.Error, ValueError):
                    raise SyncError(f"datos dañados en {rel[:60]}")
                got += len(data)
                if got > size:
                    raise SyncError(f"{rel[:60]} pesa más de lo anunciado")
                f.write(data)
                offset += len(data)
                if piece.get("eof"):
                    break
            else:
                raise SyncError(f"{rel[:60]} no termina")
        if got != size:
            raise SyncError(f"{rel[:60]} llegó incompleto")
        os.chmod(dest, 0o640)

    @staticmethod
    def _write_meta(folder, meta):
        folder.mkdir(parents=True, exist_ok=True, mode=0o750)
        tmp = folder / f".meta.{secrets.token_hex(4)}.tmp"
        tmp.write_text(json.dumps(meta, indent=1, ensure_ascii=False))
        os.chmod(tmp, 0o600)  # holds the private-link token
        os.replace(tmp, folder / "meta.json")

    def _clear_leftovers(self):
        if self.dir.is_dir():
            for p in self.dir.iterdir():
                if p.name.startswith(".") and p.is_dir():
                    shutil.rmtree(p, ignore_errors=True)
